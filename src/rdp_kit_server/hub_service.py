"""The session hub as a service: `rdp-kit-server hub install`, `hub status`, `hub uninstall`.

It stands on its own: no desktop server is needed here, and neither one's install brings the other. It has its own
copy of the program, so the server may be updated or removed beside it.

| What                            | Where                                                                   |
|---------------------------------|-------------------------------------------------------------------------|
| the program, what was chosen    | /opt/rdp-kit-session-hub (everybody may read it: status, doctor)        |
| the unit                        | rdp-kit-session-hub.service; rdp-kit-hub.service is `hub join`'s helper |
| the hub's key and its list      | /var/lib/rdp-kit-session-hub, for the service and administrators only   |

That is Linux. On Windows (hub_windows.py) and macOS (hub_macos.py) program and folder are in one place, and a service
or a LaunchDaemon takes the unit's part.

Other networks reach this service, so it runs under an account that exists for it alone (DynamicUser=) and may do
next to nothing. Nothing of ours writes into its folder as root once it has run: invite, list and remove give up
root's rights for the service's own account first.
"""

from __future__ import annotations

import argparse
import errno
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
from pathlib import Path

from rdp_kit_server import __version__, hub
from rdp_kit_server.checks import FIX, OK, WARN, Check
from rdp_kit_server.util import (NEW, Stop, is_admin, replace, run, run_as_admin, say, wait_listens, when_free,
                                 write_whole)

UNIT = "rdp-kit-session-hub.service"
if sys.platform == "win32":
    # where only an administrator makes anything; not in the server's own folder, whose uninstall takes that whole
    OPT = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "rdp-kit-session-hub"
    STATE = OPT / "data"
elif sys.platform == "darwin":
    OPT = Path("/Library/Application Support/rdp-kit-session-hub")
    STATE = OPT / "data"
else:
    OPT = Path("/opt/rdp-kit-session-hub")
    STATE = Path("/var/lib/rdp-kit-session-hub")
UNITS = Path("/etc/systemd/system")
LOG_LINES = 20000
STARTS_IN = 10.0  # seconds
NOTHING = "Nothing was changed."
BREAKS = "Open desktops that go through your session hub break off for a moment: the hub starts again."
EVERYWHERE = ("::", "0.0.0.0")
# a folder for its owner only. Python gives such a one rights of its own on Windows, and nothing of host.close()'s
# would reach into it; there every folder in the closed one is closed already
OWN = 0o777 if sys.platform == "win32" else 0o700
NO_LINK = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)

SERVICE = """\
[Unit]
Description=Session hub: lets its devices reach each other by an ID (rdp-kit-server hub install)
Wants=network-online.target
After=network-online.target

[Service]
ExecStart={command}
Restart=always
RestartSec=5
DynamicUser=yes
StateDirectory={state}
StateDirectoryMode=0700
UMask=0077
CapabilityBoundingSet=
LimitCORE=0
LockPersonality=yes
MemoryDenyWriteExecute=yes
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
RestrictAddressFamilies=AF_INET AF_INET6
RestrictNamespaces=yes
RestrictRealtime=yes
SystemCallArchitectures=native
SystemCallErrorNumber=EPERM
SystemCallFilter=@system-service

[Install]
WantedBy=multi-user.target
"""


# --- what is here ----------------------------------------------------------------------------


def _host():
    """What keeps the hub running where there is no systemd (hub_windows, hub_macos); None: systemd does."""
    return hub._keeper()


def _program() -> Path:
    host = _host()
    return OPT / (host.PROGRAM if host else hub.NAME)


def _service_name() -> str:
    host = _host()
    return host.name(host.HUB) if host else UNIT


def _restart_words() -> str:
    host = _host()
    return host.restart(host.HUB) if host else f"sudo systemctl restart {UNIT}"


def _log_words() -> str:
    host = _host()
    return f"{host._log(host.HUB)} (for an administrator)" if host else f"sudo journalctl -u {UNIT}"


def info() -> dict | None:
    """What `hub install` wrote down; None: no hub is installed on this computer."""
    try:
        return json.loads((OPT / "install.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _has_systemd() -> bool:
    return Path("/run/systemd/system").is_dir()


def _systemctl(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return run(["systemctl", *args], check=check, quiet=True)


def active() -> bool:
    if host := _host():
        return host.active(host.HUB)
    return _systemctl("is-active", UNIT, check=False).stdout.strip() == "active"


def _probe(bind: str) -> str:
    return {"::": "::1", "0.0.0.0": "127.0.0.1"}.get(bind, bind)


def _port_words(had: dict) -> str:
    where = "every address of this computer" if had["bind"] in EVERYWHERE else had["bind"]
    return f"port {had['port']}, UDP and TCP, on {where}"


def written(host: str, port: int) -> str:
    """An address as one types it after `join`: the port only when it isn't the usual one."""
    host = f"[{host}]" if ":" in host and port != hub.PORT else host
    return host if port == hub.PORT else f"{host}:{port}"


def address() -> str | None:
    """Where the other devices reach this hub, in the words of whoever installed it. Never a guess."""
    had = info()
    return written(*had["address"]) if had and had.get("address") else None


# --- its own account -------------------------------------------------------------------------


def _as_service() -> dict:
    """The account that owns the hub's folder. The folder is entered as root, before root's rights are given up:
    /var/lib/private lets nobody else through. No terminal of the person's goes along."""
    if host := _host():
        return host.caller(host.HUB)
    owner = os.stat(STATE)
    return {"user": owner.st_uid, "group": owner.st_gid, "extra_groups": []}


def call(what: str, *more: str) -> subprocess.CompletedProcess:
    """A command of the program on the installed hub's folder; the caller is root."""
    clean = None if sys.platform == "win32" else {"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"}
    return subprocess.run([str(_program()), "--ours", hub.OURS, what, ".", *more], stdin=subprocess.DEVNULL,
                          capture_output=True, encoding="utf-8", errors="replace", env=clean,
                          start_new_session=True, check=False, **{**_as_service(), "cwd": STATE})


def as_root(words: list[str], why: str) -> int | None:
    """invite, list and remove at an installed hub: the same command with root's rights. None: it has them."""
    if is_admin():
        return None
    # Windows' elevated process says what it has to say through a file, which only _hub knows
    return run_as_admin([*(["_hub", "service", "words"] if sys.platform == "win32" else ["hub"]), *words], [why])


# --- putting it there ------------------------------------------------------------------------


def _quoted(word: str) -> str:
    return '"' + word.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'


def _words(had: dict) -> list[str]:
    return ["--ours", hub.OURS, "hub", str(STATE), had["bind"], str(had["port"])]


def unit_text(had: dict) -> str:
    return SERVICE.format(command=" ".join(map(_quoted, [str(_program()), *_words(had)])), state=STATE.name)


def _unit(want: dict):
    """What tells the system how to start it; _unit_now(): the same as it is there now."""
    host = _host()
    return host.written(_words(want), host.HUB) if host else unit_text(want).encode("utf-8")


def _unit_now():
    if host := _host():
        return host.now(host.HUB)
    return (UNITS / UNIT).read_bytes() if (UNITS / UNIT).is_file() else None


def _put_program(data: bytes) -> None:
    OPT.mkdir(parents=True, exist_ok=True)
    OPT.chmod(0o755)
    fresh = OPT / (_program().name + NEW)
    fresh.write_bytes(data)
    fresh.chmod(0o755)
    replace(fresh, _program())  # a running one keeps the file it has; on Windows it was stopped


def _copy(source: Path, target: Path) -> None:
    """A hub's folder, file by file, for root only. No link is followed: root reads here what somebody else owns."""
    for name in sorted(os.listdir(source)):
        if name in ("running", "lock", "log.txt", "log.txt.old") or name.endswith(".new"):
            continue
        if stat.S_ISDIR(os.lstat(source / name).st_mode):
            (target / name).mkdir(mode=OWN)
            _copy(source / name, target / name)
            continue
        if os.path.islink(source / name):  # Windows opens what it leads to
            raise OSError(errno.ELOOP, "is no ordinary file", str(source / name))
        fd = os.open(source / name, os.O_RDONLY | NO_LINK)
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise Stop(f"{source / name} is no ordinary file")
            to = os.open(target / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(to, "wb") as out:
                shutil.copyfileobj(f, out)
                out.flush()
                os.fsync(out.fileno())


def _bring(source: Path | None) -> None:
    """The hub's folder: a copy of the one that ran in the terminal, or a new key. Whole, or not there at all."""
    fresh = STATE.with_name(STATE.name + NEW)
    if os.path.lexists(fresh):  # of an install that was cut off
        shutil.rmtree(fresh)
    STATE.parent.mkdir(parents=True, exist_ok=True)
    fresh.mkdir(mode=OWN)
    try:
        if host := _host():
            host.close(fresh)
        if source:
            _copy(source, fresh)
        else:
            run([str(_program()), "key", str(fresh)], quiet=True)
        if not (fresh / "line.key").is_file():
            raise Stop("the hub's key could not be made")
        replace(fresh, STATE)
    except BaseException:
        shutil.rmtree(fresh, ignore_errors=True)
        raise


def take_back() -> None:
    """macOS, before the service's account goes: the folder is root's again, and nothing but plain files."""
    fresh = STATE.with_name(STATE.name + NEW)
    if os.path.lexists(fresh):
        shutil.rmtree(fresh)
    fresh.mkdir(mode=OWN)
    try:
        _copy(STATE, fresh)
    except BaseException as e:
        shutil.rmtree(fresh, ignore_errors=True)
        if isinstance(e, OSError):
            raise Stop(f"the hub is stopped, but its key and its list could not be kept: {e}") from None
        raise
    shutil.rmtree(STATE)
    os.rename(fresh, STATE)


def _whole_state() -> bool:
    if (STATE / "line.key").is_file():
        return True
    if os.path.lexists(STATE):
        raise Stop(f"{STATE} is there and holds no hub's key. Look at it and move it away first.")
    return False


def drop_state() -> None:
    when_free(lambda: hub.drop_folder(STATE))
    if _host():
        hub._drop_empty(OPT)


def _files() -> tuple[Path, ...]:
    return _program(), OPT / "install.json"


def apply(program: Path, want: dict, source: Path | None, start: bool) -> bool:
    """The program, what was chosen, the folder and the unit; then the start. If the new one doesn't come up, what
    was here before is back, and of a first install nothing stays. -> whether the service was started again."""
    host = _host()
    if host:
        host.check(host.HUB)
    had, on = info(), active()
    before = {p: p.read_bytes() if p.is_file() else None for p in _files()} | {"unit": _unit_now()}
    whole = _whole_state()
    made = False
    data = program.read_bytes()
    unit = _unit(want)
    again = not on or before[_program()] != data or before["unit"] != unit
    try:
        if host and on and again:
            host.stop(host.HUB)
        if before[_program()] != data:
            _put_program(data)
        write_whole(OPT / "install.json", (json.dumps(want, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        if not whole:
            _bring(source)
            made = True
        if not host and before["unit"] != unit:
            write_whole(UNITS / UNIT, unit)
            _systemctl("daemon-reload")
        if not start:
            return False
        if not host:
            _systemctl("enable", UNIT)
        if again:
            said = _starts(want)
            if said is not None:
                raise Stop(f"the hub did not start. {said}\n"
                           + ("What was here before is back." if had else "Nothing of it stays here."))
        return again
    except BaseException:
        _put_back(had, before, made, on)
        raise


def _starts(want: dict) -> str | None:
    """None: it runs; else where or what it said."""
    host = _host()
    if not host:
        _systemctl("restart", UNIT)
    else:
        try:
            host.start(_words(want), host.HUB)
        except Stop as e:
            return f"{e}\nIt said last:\n{host.log(host.HUB, lines=5)}"
    if wait_listens(want["port"], STARTS_IN, _probe(want["bind"])) and active():
        return None
    # the log in a file goes with the rest
    return f"It said last:\n{host.log(host.HUB, lines=5)}" if host else f"Its log: {_log_words()}"


def _put_back(had: dict | None, before: dict, made: bool, on: bool) -> None:
    host = _host()
    if had and host:
        host.stop(host.HUB)
    if not had:
        _away()
        if made:
            drop_state()
        return
    if before[_program()] is not None:
        _put_program(before[_program()])
    if before[OPT / "install.json"] is not None:
        write_whole(OPT / "install.json", before[OPT / "install.json"])
    if host:
        if on:
            host.start(_words(had), host.HUB)
        return
    if before["unit"] is not None:
        write_whole(UNITS / UNIT, before["unit"])
    _systemctl("daemon-reload", check=False)
    _systemctl("restart" if on else "stop", UNIT, check=False)


def _away() -> None:
    if host := _host():
        host.remove(host.HUB)
        if (info() or {}).get("firewall"):
            host.firewall_close()
        for path in OPT.iterdir() if OPT.exists() else ():
            if path != STATE:  # the key and the list are in there too, and stay
                when_free(lambda path=path: shutil.rmtree(path) if path.is_dir() else path.unlink())
        hub._drop_empty(OPT)
        return
    _systemctl("disable", "--now", UNIT, check=False)
    (UNITS / UNIT).unlink(missing_ok=True)
    _systemctl("daemon-reload", check=False)
    _systemctl("reset-failed", UNIT, check=False)
    if OPT.exists():
        shutil.rmtree(OPT)


# --- hub install -----------------------------------------------------------------------------


def _taken(bind: str, port: int) -> None:
    """Stops when something else has the port, or this computer doesn't have the address."""
    # macOS gives :: away while another program has the port for IPv4, so that one is asked for by itself
    for at in (["0.0.0.0", bind] if bind == "::" and _host() else [bind]):
        family = socket.AF_INET6 if ":" in at else socket.AF_INET
        for kind, word in ((socket.SOCK_STREAM, "TCP"), (socket.SOCK_DGRAM, "UDP")):
            with socket.socket(family, kind) as s:
                if sys.platform == "win32":  # there SO_REUSEADDR takes a port that somebody has
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                elif kind == socket.SOCK_STREAM:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                if family == socket.AF_INET6:
                    s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
                try:
                    s.bind((at, port))
                except OSError as e:
                    if e.errno == errno.EADDRINUSE or getattr(e, "winerror", 0) in (10013, 10048):
                        raise Stop(f"port {port} ({word}) is in use on this computer already. Another one: "
                                   f"{hub.OURS} install --port {port + 1}\n{NOTHING}") from None
                    raise Stop(f"the hub can't listen on {at}: {e.strerror}.\n{NOTHING}") from None


def _wanted(args, had: dict | None) -> dict:
    """What was typed; what was not stays as it is."""
    had = had or {}
    port = args.port if args.port is not None else had.get("port", hub.PORT)
    if not 1024 <= port < 65536:  # below that a service needs a right of root's
        raise Stop(f"--port {port}: a port for the installed hub is a number from 1024 to 65535")
    bind = args.bind or had.get("bind") or hub.default_bind()
    try:
        socket.inet_pton(socket.AF_INET6 if ":" in bind else socket.AF_INET, bind)
    except OSError:
        raise Stop(f"--bind {bind}: an IP address of this computer") from None
    at = had.get("address")
    if args.address:
        host, typed = hub.place(args.address, port)
        if not re.fullmatch(r"[\w.-]+|[0-9a-fA-F:.]+", host):  # it is printed to be pasted into a terminal
            raise Stop(f"'{args.address}' is no address of a hub: a name or an address, with :<port> when the other "
                       f"devices reach it on another one than {port}")
        at = [host, typed]
    want = {"version": __version__, "bind": bind, "port": port, "address": at}
    if getattr(args, "open_firewall", False) or had.get("firewall"):
        if not _host():
            raise Stop("--open-firewall is for Windows and macOS. Here, open the port in the firewall yourself: "
                       f"{port}, UDP and TCP")
        want["firewall"] = True
    return want


def _same(had: dict | None, want: dict, program: Path) -> bool:
    try:
        return bool(had) and _unit_now() == _unit(want) \
            and _program().read_bytes() == program.read_bytes() and active()
    except OSError:
        return False


def _plan(had: dict | None, want: dict, source: Path | None, kept: bool, same: bool) -> list[str]:
    at = written(*want["address"]) if want["address"] else None
    lines = [f"the session hub, version {want['version']}: " + (
        f"installed already (version {had['version']})" if had else "a service of its own on this computer, now and "
        "after every restart"),
        f"program: {OPT}",
        f"service: {_service_name() if _host() else UNITS / UNIT}, with an account of its own and no right to "
        "anybody's files",
        f"listens on {_port_words(want)}"]
    if source:
        lines.append(f"key, list and IDs: copied from {source} to {STATE}; the old folder stays as it is, and no "
                     "device has to join again")
    elif kept:
        lines.append(f"key, list and IDs: the ones in {STATE} stay")
    else:
        lines.append(f"key and list: new, in {STATE}")
    lines.append(f"address in the lines for the other devices: {at}" if at else
                 f"address for the other devices: not known ({hub.OURS} install --address hub.example.org)")
    if want.get("firewall"):
        lines.append(f"firewall: this computer's own one lets other computers in to port {want['port']}, UDP and TCP, "
                     "until the hub is uninstalled")
    if had and had["port"] != want["port"]:
        lines.append(f"the port was {had['port']}: the devices that have joined look for the hub there and don't find "
                     "it any more, unless your router leads that port to the new one")
    if had:
        lines.append("nothing has to start again" if same else BREAKS)
    return lines


def cmd_install(args) -> int:
    program = hub._bundled()
    host = _host()
    if host:
        host.check(host.HUB)
    elif not _has_systemd():
        raise Stop(f"the hub as a service needs systemd, which doesn't run here. In the terminal: {hub.OURS}")
    had = info()
    want = _wanted(args, had)
    own, kept, lock, source = hub._register(), os.path.lexists(STATE), None, None
    try:
        if (own / "line.key").exists():
            lock = hub._lock(own)  # held until the service runs: one key is never at work twice
            if lock is None:
                raise Stop("your hub runs in a terminal on this computer. Close it there first (Ctrl-C), then type "
                           f"this again. {NOTHING}")
            source = None if kept else own
        if not had or (had["port"], had["bind"]) != (want["port"], want["bind"]):
            if not had or had["port"] != want["port"]:  # else it is our own hub that has the port
                _taken(want["bind"], want["port"])
        for line in _plan(had, want, source, kept, _same(had, want, program)):
            say(f"== {line}")
        if kept and lock is not None:
            say(f"== not used: {own}, the hub that ran in the terminal")
        if args.dry_run:
            say(f"That is all it would do. {NOTHING}")
            return 0
        inner = ["_hub", "service", "install", "--program", str(program), "--want", json.dumps(want)]
        inner += ["--source", str(source)] if source else []
        if not is_admin():
            return run_as_admin(inner, ["put the session hub's program and service there and start it"])
        return run_inner(inner[2:])
    finally:
        if lock is not None:
            os.close(lock)


def _install(args) -> int:
    want = json.loads(args.want)
    first = info() is None
    try:
        started = apply(Path(args.program), want, Path(args.source) if args.source else None, True)
        host = _host()
        if host and want.get("firewall"):
            host.firewall_open(want["port"])
    except OSError as e:  # a full disk, a link in the old folder
        raise Stop(f"the hub was not installed: {e}\n" + ("Nothing of it stays here." if first else
                                                          "What was here before is back.")) from None
    say()
    say(f"The session hub {'runs now, and' if started else 'runs on, and it runs'} after every restart of this "
        f"computer ({_service_name()}).")
    if host:
        say(f"The other devices must be able to reach its port {want['port']}, UDP and TCP: behind a router at home, "
            "open that one port on the router.")
        for line in host.firewall_words(want["port"]):
            say(line)
    else:
        say(f"The other devices must be able to reach its port {want['port']}, UDP and TCP. No firewall rule was made: "
            "if this computer has a firewall, open that one port there, and behind a router at home on the router too.")
    if args.source:
        say(f"Its key, its list and the IDs came from {args.source}. That folder stays as it was and isn't used any "
            "more; it still holds the key.")
    if not want["address"]:
        say("At which address the other devices reach this computer, only you know. Say it once, and every line for "
            f"them is ready to paste: {hub.OURS} install --address hub.example.org")
    if first:
        say(f"Next, a code for each device: {hub.OURS} invite computer")
        say(f"                          or: {hub.OURS} invite app")
        say(f"            or for a browser: {hub.OURS} invite web" + ("" if want["address"] else " <its address>"))
    return 0


# --- hub status ------------------------------------------------------------------------------


def _here_now() -> tuple[set[str], bool]:
    """The IDs that are connected, from the hub's own log since it started; and whether that log is whole."""
    if host := _host():
        text = host.log(host.HUB, lines=LOG_LINES)
        _, began, text = text.rpartition("Z hub: ready")
        return _connected(text.splitlines()), bool(began)
    run_id = _systemctl("show", UNIT, "-p", "InvocationID", "--value", check=False).stdout.strip()
    if not run_id:
        return set(), True
    lines = run(["journalctl", f"_SYSTEMD_INVOCATION_ID={run_id}", "-n", str(LOG_LINES), "-o", "cat"], check=False,
                quiet=True).stdout.splitlines()
    return _connected(lines), bool(lines) and len(lines) < LOG_LINES


def _connected(lines: list[str]) -> set[str]:
    count: dict[str, int] = {}
    for line in lines:
        found = re.fullmatch(r"\S+Z (?:[\w.-]+ \()?(\d{3} \d{3} \d{3})\)?(?:, (?:app|computer), (is here).*"
                             r"|: (?:gone|silent, a new line took its place|is not on the list any more))", line)
        if found:
            count[found[1]] = max(0, count.get(found[1], 0) + (1 if found[2] else -1))
    return {i for i, n in count.items() if n}


def _devices() -> int:
    done = call("devices")
    if done.returncode != 0:
        say(done.stderr.strip())
        return done.returncode
    on, whole = _here_now() if active() else (set(), True)
    lines = done.stdout.splitlines()
    say(f"{len(lines)} device{'' if len(lines) == 1 else 's'} on its list" + (":" if lines else ""))
    for line in lines:
        state = "connected" if line[:11] in on else "not connected" if whole else "no word of it in the newest log"
        say(f"  {line}  {state}")
    return 0


def _shut(had: dict) -> list[tuple[str, str]]:
    """Why this computer's own firewall lets nobody in to the hub, as far as it says."""
    return _host().firewall_shut(had["port"]) if _host() else []


def head() -> bool:
    """What everybody may see. -> whether it runs."""
    had = info()
    shown = {"ActiveState": "active" if active() else ""} if _host() else dict(
        line.partition("=")[::2] for line in _systemctl("show", UNIT, "-p", "ActiveState", "-p", "ActiveEnterTimestamp",
                                                        check=False).stdout.splitlines())
    on = shown.get("ActiveState") == "active"
    since = shown.get("ActiveEnterTimestamp")
    say(f"Session hub {had['version']}, installed as a service: " + (
        "on" + (f", since {since}" if since else "") if on else
        f"OFF. To start it: {_restart_words()}; its log: {_log_words()}"))
    say(_port_words(had))
    for what, fix in _shut(had):
        say(f"{what} {fix if fix.endswith('.') else f'To let them in: {fix}'}")
    say(f"address for the other devices: {address()}" if address() else
        f"address for the other devices: not known ({hub.OURS} install --address hub.example.org)")
    return on


def _terminal() -> bool:
    try:
        return sys.stdin.isatty()
    except (AttributeError, ValueError):
        return False


def cmd_status(args) -> int:
    """0: it runs, 3: it doesn't, 4: none is installed (as systemctl status)."""
    hub._bundled()
    if not info():
        say(f"No session hub is installed on this computer. {hub.OURS} install keeps one running; {hub.OURS} alone "
            "runs one until you close it.")
        kept_words()
        return 4
    on = head()
    if is_admin():
        _devices()
    elif _terminal():
        run_as_admin(["_hub", "service", "devices"], ["read the hub's list, which only its service and "
                                                      "administrators may"])
    else:
        say("its devices: only an administrator sees them, and there is no terminal here to ask for a password at")
    return 0 if on else 3


# --- hub uninstall ---------------------------------------------------------------------------


def kept_words() -> None:
    if not info() and os.path.lexists(STATE):
        say(f"The key and the list of the hub that was installed here are still in {STATE}: {hub.OURS} install goes on "
            f"with them, {hub.OURS} uninstall asks whether they go too.")


def cmd_uninstall(args) -> int:
    had, kept = info(), os.path.lexists(STATE)
    there = bool(_unit_now()) if not _host() else False
    if not had and not kept and not there:
        say("No session hub is installed on this computer: nothing to remove.")
        return 0
    drop = False
    if kept and _terminal():
        try:
            drop = input("Delete the hub's key and its list of devices too? Every device then has to join again. "
                         "[y/N] ").strip().lower() in ("y", "yes")
        except EOFError:
            pass
    if had or drop or there:
        inner = ["_hub", "service", "uninstall", *(["--drop"] if drop else [])]
        why = "remove the session hub's service and program" + (", its key and its list" if drop else "")
        code = run_inner(inner[2:]) if is_admin() else run_as_admin(inner, [why])
        if code:
            return code
    if kept and not drop:
        say(f"Its key and its list stay in {STATE}: {hub.OURS} install goes on with them, and no device has to join "
            "again.")
    if drop and (hub._register() / "line.key").exists():
        say(f"The folder of the hub that ran in the terminal is still there, with its key: {hub._register()}")
    return 0


def _uninstall(args) -> int:
    had, host = info(), _host()
    if args.drop and host:
        host.stop(host.HUB)
        drop_state()  # before the account goes: nothing of the folder is kept then
    _away()
    if args.drop:
        drop_state()
    if had:
        say(f"Removed: the session hub's service and program. Port {had['port']} is closed here; a rule you made for "
            "it in a firewall or on a router is still there.")
    if args.drop:
        say("Removed: the hub's key and its list.")
    return 0


# --- the server's update and rollback, uninstall and doctor ----------------------------------


def starts_again(program: Path | None) -> bool:
    """Would follow() start the hub again? None: the program isn't here yet, so say yes."""
    if not info() or not active():
        return False
    return not program or (program.is_file() and _program().read_bytes() != program.read_bytes())


def follow(program: Path, version: str) -> None:
    """After an update or a rollback of the server: the hub runs the same version. It never makes that one fail."""
    had = info()
    if not had:
        return
    later = f"The session hub here stays at version {had['version']}"
    try:
        if not program.is_file():
            say(f"{later}: server version {version} has none.")
            return
        if _program().read_bytes() == program.read_bytes():
            return
        if not is_admin():
            if not _terminal():
                say(f"{later}. To bring it along: {hub.OURS} install")
            elif run_as_admin(["_hub", "service", "follow", "--program", str(program), "--version", version],
                              [f"bring the session hub to version {version} too and start it again"]):
                say(f"{later}. To bring it along: {hub.OURS} install")
            return
        on = active()
        apply(program, had | {"version": version}, None, on)
        say(f"== the session hub: version {version}" + (", started again" if on else "; it was off and stays off"))
    except (Stop, OSError, subprocess.SubprocessError) as e:
        say(f"{later}: {e}")


def checks() -> list[Check]:
    had = info()
    if not had:
        return []
    text = f"session hub {had['version']} on this computer ({_service_name()}): "
    if active() and wait_listens(had["port"], 0, _probe(had["bind"])):
        return [Check("session-hub", OK, f"{text}runs, {_port_words(had)}"),
                *(Check("session-hub-firewall", WARN, what, fix) for what, fix in _shut(had))]
    return [Check("session-hub", FIX, f"{text}does not run",
                  f"{_restart_words()}; its log: {_log_words()}")]


# --- the commands ----------------------------------------------------------------------------


def add_parser(what) -> None:
    """Into `hub`'s own commands. --port and --bind stand before or after the word: a default here would win."""
    i = what.add_parser("install", help="at the hub: keep it running as a service, also after a restart",
                        allow_abbrev=False)
    i.add_argument("--address", metavar="ADDRESS", help="where the other devices reach this computer, a name or an IP "
                   "address (:<port> when it is another one there): the lines for them are then ready to paste")
    i.add_argument("--port", type=int, default=argparse.SUPPRESS, help=f"the hub's port, UDP and TCP ({hub.PORT})")
    i.add_argument("--bind", default=argparse.SUPPRESS, metavar="ADDRESS",
                   help="the address it listens on (default: every address of this computer)")
    i.add_argument("--open-firewall", action="store_true", help="Windows and macOS: let the other devices in through "
                   "this computer's own firewall, to this one port; it stays so at later installs, and "
                   "uninstall closes it")
    i.add_argument("--dry-run", action="store_true", help="show what install would do, and change nothing")
    i.set_defaults(run=cmd_install)
    what.add_parser("status", help="at the hub: whether the installed one runs, and which devices are connected"
                    ).set_defaults(run=cmd_status)
    what.add_parser("uninstall", help="at the hub: take the service away (asks whether key and list go too)"
                    ).set_defaults(run=cmd_uninstall)


def run_inner(argv: list[str]) -> int:
    """The part that needs root."""
    if argv[-2:-1] == ["--log-to"]:  # Windows' elevated process: its output goes back through this file
        sys.stdout = sys.stderr = open(argv[-1], "a", encoding="utf-8", buffering=1)  # noqa: SIM115
        argv = argv[:-2]
    if argv[:1] == ["words"]:  # invite, list and remove, as they were typed
        from rdp_kit_server import cli

        return cli.main(["hub", *argv[1:]])
    p = argparse.ArgumentParser(prog="rdp-kit-server _hub service", allow_abbrev=False)
    p.add_argument("action", choices=["install", "uninstall", "devices", "follow"])
    p.add_argument("--program")
    p.add_argument("--want")
    p.add_argument("--source")
    p.add_argument("--version")
    p.add_argument("--drop", action="store_true")
    args = p.parse_args(argv)
    if args.action == "devices":
        return _devices()
    if args.action == "follow":
        follow(Path(args.program), args.version)
        return 0
    return (_install if args.action == "install" else _uninstall)(args)
