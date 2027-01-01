"""The web gateway: a browser without a direct way comes in with one SSH line (Linux).

    ssh -N -L 13390:127.0.0.1:3390 user@server      then the page's gateway field: 127.0.0.1:13390

The work is freerdp-web-gateway's, which the kit's archive carries beside the server: a WebSocket of a page on its
list is passed on to this computer's desktop server and to nothing else. Here are its two units and when they are
there. install turns it on by default; --disable-web-gateway turns it off, and an update keeps that.

| What                       | How                                                                                  |
|----------------------------|--------------------------------------------------------------------------------------|
| rdp-kit-web-gateway.socket | 127.0.0.1:3390 and [::1]:3390, never another address. systemd holds the port, so     |
|                            | nobody else on this computer takes it while the program isn't there                  |
| ….service                  | starts with the first page; behind the session manager under an account of its own   |

Beside the session manager both are system units, beside a user-unit server the user's own. They are items of the
record of the kinds every version knows, so an older one's uninstall removes them too.
"""

from __future__ import annotations

import errno
import ipaddress
import re
import socket
import subprocess
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from rdp_kit_server import TOOL
from rdp_kit_server import listen as lis
from rdp_kit_server import record as rec
from rdp_kit_server import webtransport as wt
from rdp_kit_server.checks import FIX, INFO, OFF, OK, WARN, Check
from rdp_kit_server.util import Stop, run, say, write_whole

NAME = "freerdp-web-gateway"
SOCKET = "rdp-kit-web-gateway.socket"
SERVICE = "rdp-kit-web-gateway.service"
PORT = 3390
THERE = 13390  # the other end of the SSH line, on the browser's computer
SSH = f"ssh -N -L {THERE}:127.0.0.1:{PORT}"
ON, OFF_WORD = f"{TOOL} install --enable-web-gateway", f"{TOOL} install --disable-web-gateway"

ENABLE_HELP = (f"Linux: let a browser reach this server through SSH: a gateway on 127.0.0.1:{PORT}, for this computer "
               "only (on by default, except with --socket); the pages it lets in: --web-origins")
DISABLE_HELP = f"no web gateway, port {PORT} stays closed; an update without either keeps what it has"
ELSEWHERE = "--enable-web-gateway is for Linux: the web gateway comes with the Linux server only"
NOTHING_ELSEWHERE = "--disable-web-gateway: nothing to turn off: the web gateway comes with the Linux server only"

SOCKET_UNIT = """\
[Unit]
Description=Port of the web gateway: a browser reaches the desktop server here, through SSH (rdp-kit-server)
ConditionFileIsExecutable={program}

[Socket]
{listen}
FreeBind=yes

[Install]
WantedBy=sockets.target
"""

SERVICE_UNIT = """\
[Unit]
Description=Web gateway: passes a browser on to this computer's desktop server (rdp-kit-server)
Requires={socket}
After={socket}
StartLimitIntervalSec=60
StartLimitBurst=10

[Service]
ExecStart={command}
Restart=on-failure
RestartSec=5
LimitNOFILE=1024
LimitCORE=0
UMask=0077
LockPersonality=yes
MemoryDenyWriteExecute=yes
NoNewPrivileges=yes
RestrictAddressFamilies=AF_INET AF_INET6
RestrictNamespaces=yes
RestrictRealtime=yes
SystemCallArchitectures=native
SystemCallErrorNumber=EPERM
SystemCallFilter=@system-service
"""

# what only the computer's own systemd can do
SYSTEM_ONLY = """\
DynamicUser=yes
CapabilityBoundingSet=
IPAddressDeny=any
IPAddressAllow=localhost
PrivateDevices=yes
ProcSubset=pid
ProtectClock=yes
ProtectControlGroups=yes
ProtectHome=yes
ProtectHostname=yes
ProtectKernelLogs=yes
ProtectKernelModules=yes
ProtectKernelTunables=yes
ProtectProc=invisible
"""


# --- the pages ---------------------------------------------------------------------------------


def as_sent(origins: str) -> str:
    """--web-origins' list, each as a browser sends it (the gateway compares letter for letter): without the port
    everybody knows, an address in its one form. Stop for one no browser ever sends."""
    out: list[str] = []
    for origin in filter(None, origins.split(",")):
        scheme, _, rest = origin.partition("://")
        m = re.fullmatch(r"(\[[^\]]*\]|[^:]*)(?::(\d+))?", rest)
        host, port = (m[1], int(m[2] or 0)) if m else ("", 0)
        try:
            if host.startswith("["):
                host = f"[{ipaddress.IPv6Address(host[1:-1])}]"
            elif re.fullmatch(r"\d+|0x[0-9a-f]*", host.removesuffix(".").rpartition(".")[2]):
                host = str(ipaddress.IPv4Address(host))
            elif not re.fullmatch(r"[a-z0-9_-]+(\.[a-z0-9_-]+)*\.?", host):
                raise ValueError
        except ValueError:
            raise Stop(f"--web-origins: {origin!r} is not how a browser writes a page's origin "
                       "(e.g. https://rdp.example.org)") from None
        text = f"{scheme}://{host}" + (f":{port}" if port not in (0, {"http": 80}.get(scheme, 443)) else "")
        if text not in out:
            out.append(text)
    return ",".join(out)


# --- what there should be ------------------------------------------------------------------------


@dataclass
class Want:
    """The gateway as install decides it."""
    on: bool  # the choice: on by default
    origins: str
    server: str = ""  # the desktop server as the gateway reaches it, 127.x.y.z:port; "": it can't
    why: str = ""  # on, and still not there: the reason


def program_of(server: Path) -> Path:
    return server / "bin" / NAME


def _reached(where: lis.Listen, mode: str) -> tuple[str, str]:
    """(where the gateway finds the server, "") or ("", why it can't). It goes to a 127.x address only."""
    if where.socket:
        return "", "the server listens on a socket, which other users of this computer can't open; a port would let them"
    hosts = ["127.0.0.1" if b == "0.0.0.0" or b == "::" and mode == "sesman" else b for b in where.binds]
    host = next((h for h in hosts if h.startswith("127.")), "")
    if not host:
        return "", (f"the server doesn't listen on 127.0.0.1, where the gateway would reach it: {TOOL} install --bind "
                    f"127.0.0.1,{where.server_list()}")
    if where.port == PORT:
        return "", f"the server itself is on port {PORT}"
    return f"{host}:{where.port}", ""


def reaches(where: lis.Listen, mode: str) -> bool:
    return bool(_reached(where, mode)[0])


def want(mode: str, where: lis.Listen, server: Path, old: rec.Record | None, asked: bool | None,
         origins: str | None, unit_origins: str) -> Want:
    """What install was asked for, checked. None keeps what there is; the first time it is on, for the pages the
    server lets in over WebTransport already, else for the web client's own page."""
    on = (not old.web_gateway_off if old else True) if asked is None else asked
    pages = old.web_gateway_origins if old else ""
    if not program_of(server).exists():
        if asked:
            raise Stop("--enable-web-gateway: this release's server has no web gateway")
        return Want(on, pages)
    if origins or not pages:
        pages = as_sent(origins or unit_origins or wt.DEFAULT_ORIGINS)
    target, why = _reached(where, mode)
    if asked and why:
        raise Stop(f"--enable-web-gateway: {why}")
    return Want(on, pages, target, why if on else "")


def _quoted(word: str) -> str:
    return '"' + word.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'


def _addresses() -> list[str]:
    return [f"127.0.0.1:{PORT}", *([f"[::1]:{PORT}"] if Path("/proc/net/if_inet6").exists() else [])]


def units(scope: str, opt: Path, w: Want) -> dict[str, str]:
    """The two units' text; {}: there are to be none."""
    if not (w.on and w.server):
        return {}
    program = program_of(opt)
    command = " ".join(map(_quoted, [str(program), "--origins", w.origins, "--server", w.server]))
    service = SERVICE_UNIT.format(socket=SOCKET, command=command) + (SYSTEM_ONLY if scope == "system" else "")
    return {SOCKET: SOCKET_UNIT.format(program=str(program).replace("%", "%%"),
                                       listen="\n".join(f"ListenStream={a}" for a in _addresses())),
            SERVICE: service}


# --- what there is -------------------------------------------------------------------------------


def _place(mode: str) -> tuple[str, Path, Path]:
    """(scope, the units' folder, the server's folder)"""
    from rdp_kit_server import linux

    return ("system", linux.SYSTEM_UNITS, linux.OPT) if mode == "sesman" else \
        ("user", linux.user_units(), linux.user_opt())


def _systemctl(scope: str, *args: str, check: bool = False) -> subprocess.CompletedProcess:
    return run(["systemctl", *(["--user"] if scope == "user" else []), *args], check=check, quiet=True)


def _there(folder: Path) -> dict[str, str]:
    out = {}
    for name in (SOCKET, SERVICE):
        try:
            out[name] = (folder / name).read_text(encoding="utf-8")
        except OSError:
            pass
    return out


def _active(scope: str, unit: str) -> str:
    return _systemctl(scope, "is-active", unit).stdout.strip()


def taken() -> bool:
    """Something has the port, on one of the two addresses."""
    for address in _addresses():
        host = address.rpartition(":")[0].strip("[]")
        with socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind((host, PORT))
            except OSError as e:
                if e.errno == errno.EADDRINUSE:
                    return True
    return False


def answers(seconds: float = 5.0) -> bool:
    """The gateway itself speaks there. systemd holds the port, so an open port says nothing about the program behind
    it, and some computers can't start that one: a container may not give a service a user of its own."""
    try:
        with socket.create_connection(("127.0.0.1", PORT), seconds) as s:
            s.sendall(f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{PORT}\r\n\r\n".encode("ascii"))
            return s.recv(5) == b"HTTP/"
    except OSError:
        return False


def holder() -> str:
    """Who has the port, as far as this user may see it."""
    import pwd

    out = run(["ss", "-Hltnpe", f"( sport = :{PORT} )"], check=False, quiet=True).stdout
    if m := re.search(r'users:\(\("([^"]+)",pid=(\d+)', out):
        return f"{m[1]} (process {m[2]})"
    try:
        who = pwd.getpwuid(int(m[1]) if (m := re.search(r"\buid:(\d+)", out)) else 0).pw_name
    except KeyError:
        who = f"number {m[1]}" if m else "root"
    return f"a program of the user {who} (its name: sudo ss -ltnp 'sport = :{PORT}')"


def present(record: rec.Record) -> bool:
    """install has put the gateway there (its record says so; an older version's has none)."""
    return any(i["kind"] == "unit" and i.get("name") == SOCKET for i in record.items)


def pending(mode: str, w: Want, old: rec.Record | None) -> bool:
    """Only the gateway, or its choice in the record, would change: no restart of the server for it."""
    if old and (old.web_gateway_off != (not w.on) or old.web_gateway_origins != w.origins):
        return True
    scope, folder, opt = _place(mode)
    texts, now = units(scope, opt, w), _there(folder)
    if texts and not (now and _active(scope, SOCKET) == "active") and taken():
        return bool(now)
    return now != texts or bool(texts) and _active(scope, SOCKET) != "active"


# --- putting it there ------------------------------------------------------------------------------


def _where() -> str:
    return " and ".join(_addresses())


def turned_on(update: bool) -> str:
    return ((f"New: the web gateway on {_where()}. " if update else f"The web gateway is on, {_where()}. ")
            + "Every user and program on this computer reaches the server's login there too, and through SSH a browser "
            f"on another computer. To turn it off: {OFF_WORD}")


def _dead() -> str:
    return f"The web gateway did not start; the server itself runs. To see why: {TOOL} doctor"


def _busy() -> str:
    return f"The web gateway is not running: {holder()} has port {PORT} here. The server itself runs."


def _forget(record: rec.Record) -> None:
    record.items = [i for i in record.items if not (i["kind"] == "unit" and i.get("name") in (SOCKET, SERVICE)
                    or i["kind"] == "file" and Path(i.get("path", "")).name in (SOCKET, SERVICE))]


def _away(scope: str, folder: Path) -> bool:
    """Both units stopped and gone, whoever's record they are in. False: there were none."""
    there = [n for n in (SOCKET, SERVICE) if (folder / n).exists()]
    if not there:
        return False
    _systemctl(scope, "disable", "--now", SOCKET)
    _systemctl(scope, "stop", SERVICE)
    for name in there:
        (folder / name).unlink(missing_ok=True)
    _systemctl(scope, "daemon-reload")
    _systemctl(scope, "reset-failed", SOCKET, SERVICE)
    return True


def sweep(mode: str) -> list[str]:
    """Uninstall's last look: units no record names (an update cut off, or gone back with an older version)."""
    if mode not in ("sesman", "user-unit"):
        return []
    scope, folder, _ = _place(mode)
    return [f"== removed the web gateway ({folder / SOCKET})"] if _away(scope, folder) else []


def put(record: rec.Record, w: Want, server_changed: bool, update: bool = False) -> None:
    """The two units as they should be, after the server was started: never a reason for an install to fail.
    server_changed: another program, or the server was started again: the next page gets a new gateway."""
    scope, folder, opt = _place(record.mode)
    texts, now = units(scope, opt, w), _there(folder)
    held = bool(now) and _active(scope, SOCKET) == "active"
    had = present(record)
    if texts and not held and taken():
        say(f"== {_busy()}")
        texts = {}
    if not texts:
        gone = _away(scope, folder)
        if had:
            _forget(record)
            record.save()
        if gone:
            say(f"== The web gateway is off: port {PORT} is closed.")
        if w.on and w.why:
            say(f"== No web gateway: {w.why}")
        return
    if now != texts or not held:
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in texts.items():
            write_whole(folder / name, text.encode("utf-8"))
        if not had:
            _forget(record)
            # undone last first: the port, then the program, then the files
            for name in (SOCKET, SERVICE):
                record.add("file", path=str(folder / name))
            for name in (SERVICE, SOCKET):
                record.add("unit", name=name, scope=scope)
        _systemctl(scope, "daemon-reload")
        _systemctl(scope, "reset-failed", SOCKET, SERVICE)
        _systemctl(scope, "enable", SOCKET)
    if server_changed or now.get(SERVICE) != texts[SERVICE]:
        _systemctl(scope, "stop", SERVICE)
    if held and now.get(SOCKET) != texts[SOCKET]:
        _systemctl(scope, "stop", SOCKET)
        held = False
    if not held:
        _systemctl(scope, "start", SOCKET)
        if _active(scope, SOCKET) != "active":
            say(f"== {_dead()}")
            return
    if not answers():
        say(f"== {_dead()}")
    elif not had:
        say(f"== {turned_on(update)}")


def follow(record: rec.Record) -> None:
    """After a rollback: as that version's record says, and none where that version has no gateway."""
    from rdp_kit_server import linux

    scope, folder, opt = _place(record.mode)
    if program_of(opt).exists() and present(record):
        where = linux.listens_at(lis.of(record), record.mode)
        target, why = _reached(where, record.mode)
        put(record, Want(not record.web_gateway_off, record.web_gateway_origins or wt.DEFAULT_ORIGINS, target, why),
            True)
    elif _away(scope, folder):
        say(f"== The web gateway is gone: port {PORT} is closed.")


# --- what is said about it ------------------------------------------------------------------------------


def ssh_line(user: str = "<user>", host: str = "<this computer>") -> str:
    return f"{SSH} {user}@{host}"


def status_line(record: rec.Record) -> list[str]:
    scope, _, opt = _place(record.mode)
    if present(record):
        on = _active(scope, SOCKET) == "active"
        return [f"web gateway: on {_where()} (this computer only)" if on else
                f"web gateway: not running ({TOOL} doctor)"]
    return ["web gateway: off"] if program_of(opt).exists() else []


def connect_lines(record: rec.Record) -> list[str]:
    """The end of an install: the browser's way."""
    if not usable(record):
        return []
    return [f"With a browser, nothing to install where you sit: {ssh_line()},",
            f"then open the link that {TOOL} link prints here."]


def usable(record: rec.Record) -> bool:
    return present(record) and _active(_place(record.mode)[0], SOCKET) == "active" and answers()


def link_lines(record: rec.Record, cert: Path, user: str) -> tuple[list[str], int]:
    """`link` for a server only its own computer reaches: the SSH line, then the page's ready link, which names the
    server's certificate, so the browser takes no other one, not even the first time."""
    try:
        pin = wt.tls_sha256(cert.read_text(encoding="utf-8"))
    except OSError:
        pin = None
    origins = (record.web_gateway_origins or wt.DEFAULT_ORIGINS).split(",")
    page = wt.PAGE if wt.DEFAULT_ORIGINS in origins else f"{origins[0]}/"
    values = [("gateway", f"127.0.0.1:{THERE}"), *([("pin", pin)] if pin else []), *([("user", user)] if user else [])]
    lines = ["This server listens on its own computer only, so a browser on another computer comes in through SSH.", "",
             "1. On that computer, in a terminal that stays open:", f"  {ssh_line(user or '<user>')}", "",
             "2. There, open this link in a browser (the part after # never leaves it):",
             f"  {page}#{urllib.parse.urlencode(values, safe=':,[]')}", ""]
    if pin:
        return [*lines, "RDP server certificate SHA-256 (it is in the link: the page takes no other one):",
                f"  {pin}"], 0
    return [*lines, f"The server hasn't made its certificate yet ({cert}), so the link can't name it, and the page would "
            f"trust the one it meets first. Connect once, with this link or from the desktop app, then run {TOOL} link "
            "again: it prints the certificate's SHA-256, and its link takes that one only."], 1


def dry_lines(mode: str, w: Want, old: rec.Record | None) -> list[str]:
    """install --dry-run."""
    scope, folder, opt = _place(mode)
    texts, now = units(scope, opt, w), _there(folder)
    if texts and not (now and _active(scope, SOCKET) == "active") and taken():
        return [f"   the web gateway would not run: {holder()} has port {PORT}"]
    if texts and not now:
        return [f"   the web gateway is turned on: {folder / SOCKET}, {SERVICE} ({_where()}: every user of this "
                "computer reaches the server's login there; --disable-web-gateway leaves it out)"]
    if texts != now:
        return [f"   the web gateway: {'changes' if texts else 'removed, port ' + str(PORT) + ' closed'}"]
    return [f"   no web gateway: {w.why}"] if w.on and w.why else []


def checks(record: rec.Record) -> list[Check]:
    from rdp_kit_server import linux

    scope, folder, opt = _place(record.mode)
    now, has = _there(folder), program_of(opt).exists()
    sudo = "sudo systemctl" if scope == "system" else "systemctl --user"
    if not has:
        return [Check("web-gateway", FIX, "web gateway: its units are still here, but this server version has none",
                      f"{sudo} disable --now {SOCKET}")] if now else []
    if record.web_gateway_off and not now:
        return [Check("web-gateway", OFF, "web gateway: off", ON)]
    log = f"{'sudo journalctl' if scope == 'system' else 'journalctl --user'} -u {SERVICE}"
    if now and _active(scope, SERVICE) == "failed":  # too often: systemd then closes the port too
        return [Check("web-gateway", FIX, "web gateway: it stopped with an error",
                      f"{sudo} reset-failed {SOCKET} {SERVICE}; {sudo} start {SOCKET}   (why: {log})")]
    if not (now and _active(scope, SOCKET) == "active"):
        why = _reached(linux.listens_at(lis.of(record), record.mode), record.mode)[1]
        if why:
            return [Check("web-gateway", INFO, f"web gateway: off, {why}")]
        if taken():
            return [Check("web-gateway", WARN, f"web gateway: not running, {holder()} has port {PORT}",
                          f"stop that one, then: {TOOL} install")]
        return [Check("web-gateway", FIX, "web gateway: not running",
                      f"{sudo} reset-failed {SOCKET} {SERVICE}; {sudo} start {SOCKET}" if now else f"{TOOL} install")]
    if not answers():
        return [Check("web-gateway", FIX, f"web gateway: nothing answers on 127.0.0.1:{PORT}",
                      f"{sudo} restart {SERVICE}   (why: {log})")]
    return [Check("web-gateway", OK, f"web gateway on {_where()} (this computer only), for the pages "
                  f"{(record.web_gateway_origins or wt.DEFAULT_ORIGINS).replace(',', ', ')}",
                  note=f"from another computer: {ssh_line()}")]
