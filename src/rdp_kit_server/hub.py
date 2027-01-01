"""The session hub: reach a computer by its ID or its name (a preview).

`rdp-kit-server hub` runs a hub on this computer, `hub install` keeps one running (hub_service.py); `hub join`
puts this computer into one. The work is
freerdp-session-hub's, which the kit's archive carries beside the server: here are only the commands, the
folders and the unit of the helper that keeps this computer's line to the hub. Nothing of it exists or
runs before one of these commands.

| What                      | Where                                                                   |
|---------------------------|-------------------------------------------------------------------------|
| a hub's key and register  | hub/ in the user's own state folder (record.user_dir)                   |
| the helper's key and hub  | system unit: /var/lib/rdp-kit-hub; user unit: hub-computer/ beside hub/ |
| what `join` put here      | hub.json beside install's record; everybody may read it (doctor)        |

The helper follows the server: beside the session manager it is a system unit (somebody may connect before
anybody is logged in), beside a user-unit server a user unit, which needs no root. On Windows it is a
service (hub_windows.py), on macOS a LaunchDaemon (hub_macos.py).
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path

from rdp_kit_server import TOOL, bundle
from rdp_kit_server import listen as lis
from rdp_kit_server import record as rec
from rdp_kit_server import webtransport as web
from rdp_kit_server.checks import FIX, OFF, OK, Check
from rdp_kit_server.util import Stop, is_admin, run, run_as_admin, say

NAME = "freerdp-session-hub"
UNIT = "rdp-kit-hub.service"
# UDP and TCP; 3390 is the web gateway's (webgateway.py), 3388 is the server's and 3389 the system's own RDP server's
PORT = 3395
OURS = f"{TOOL} hub"
STATE = Path("/var/lib/rdp-kit-hub")  # StateDirectory= of the system unit
NONE_HERE = "this version of rdp-kit-server has no session hub for this computer."
TOO_OLD = "This server version has no session hub"  # after a rollback to one from before it
TRUST = ("Whoever uses this code sees the names of all computers of this hub. Give it only to people you trust: "
         "they reach the login of every computer, and your password is the lock there.")

SERVICE = """\
[Unit]
Description=Keeps this computer reachable through its session hub (rdp-kit-server hub join)
{after}
[Service]
ExecStart={command}
Restart=always
RestartSec=5
{user}
[Install]
WantedBy={target}
"""


# --- where things are ------------------------------------------------------------------------


def _keeper():
    """What keeps the helper running where there is no systemd; None: systemd does."""
    if sys.platform == "win32":
        from rdp_kit_server import hub_windows

        return hub_windows
    if sys.platform == "darwin":
        from rdp_kit_server import hub_macos

        return hub_macos
    return None


def _bundled() -> Path:
    """The program in this package; never one from PATH."""
    keeper = _keeper()
    program = keeper.bundled() if keeper else bundle.SERVER / "bin" / NAME
    if not program.exists():
        raise Stop(NONE_HERE)
    return program


def _scope(mode: str) -> str:
    return "system" if mode == "sesman" or _keeper() else "user"


def _base(scope: str) -> Path:
    return rec.system_dir() if scope == "system" else rec.user_dir()


def _folder(scope: str) -> Path:
    if keeper := _keeper():
        return keeper.folder()
    return STATE if scope == "system" else rec.user_dir() / "hub-computer"


def _register() -> Path:
    return rec.user_dir() / "hub"


def _unit(scope: str) -> Path:
    from rdp_kit_server import linux

    return (linux.SYSTEM_UNITS if scope == "system" else linux.user_units()) / UNIT


def _kept_by(scope: str) -> str:
    """What starts the helper, for people."""
    keeper = _keeper()
    return keeper.NAME if keeper else str(_unit(scope))


def _installed(scope: str) -> Path:
    if keeper := _keeper():
        return keeper.installed()
    from rdp_kit_server import linux

    return (linux.OPT if scope == "system" else linux.user_opt()) / "bin" / NAME


def _systemctl(scope: str, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return run(["systemctl", *(["--user"] if scope == "user" else []), *args], check=check, quiet=True)


def joined(scope: str) -> dict | None:
    """What `hub join` wrote down here, None: this computer is in no hub."""
    try:
        return json.loads((_base(scope) / "hub.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_down(scope: str, info: dict) -> None:
    path = _base(scope) / "hub.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if not _keeper():
        path.chmod(0o644)


def _here() -> tuple[str, dict] | None:
    return next(((s, info) for s in ("system", "user") if (info := joined(s))), None)


def place(text: str, usual: int = PORT) -> tuple[str, int]:
    """`hub.example`, `192.0.2.7:3391`, `[2001:db8::7]:3395`, `2001:db8::7`: (host, port)."""
    match = re.fullmatch(r"\[([^\]]+)\](?::(\d+))?|([^:\s]+)(?::(\d+))?|([0-9a-fA-F:.%\w]+)", text)
    if not match or text.startswith("-"):
        raise Stop(f"'{text}' is no address of a hub: a name or an address, with :<port> when it isn't {usual}")
    host, port = match[1] or match[3] or match[5], int(match[2] or match[4] or usual)
    if not 0 < port < 65536:
        raise Stop(f"'{text}': a port is a number up to 65535")
    return host, port


# --- the hub itself ----------------------------------------------------------------------------


def _lock(folder: Path) -> int | None:
    """Held by the running hub, also after it became the C program; None: one runs already."""
    fd = os.open(folder / "running", os.O_CREAT | os.O_RDWR, 0o600)  # no child gets it unless told so
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def _service():
    from rdp_kit_server import hub_service

    return hub_service


def default_bind() -> str:
    if sys.platform.startswith("linux"):
        return "::" if Path("/proc/net/if_inet6").exists() else "0.0.0.0"
    return "::" if socket.has_dualstack_ipv6() else "0.0.0.0"


def _runs_already() -> int | None:
    """An installed hub is shown, and no second one starts beside it."""
    service = _service()
    if not service.info():
        return None
    say("The session hub is installed on this computer as a service, so no second one starts here.")
    return 0 if service.head() else 3


def cmd_start(args) -> int:
    program, folder = _bundled(), _register()
    if (code := _runs_already()) is not None:
        return code
    port = PORT if args.port is None else args.port
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    if sys.platform == "win32":  # chmod says nothing there
        _keeper().close(folder, _keeper().me())
    if not (folder / "line.key").exists():
        run([str(program), "key", str(folder)], quiet=True)
    lock = _lock(folder)
    if lock is None:
        raise Stop("your hub runs already on this computer")
    if (code := _runs_already()) is not None:  # installed while this one waited
        os.close(lock)
        return code
    os.set_inheritable(lock, True)
    _service().kept_words()
    say(f"The hub takes port {port}, and runs until you close it (Ctrl-C). The other computers must be able "
        "to reach that port: behind a router at home, open this one port there, for UDP and for TCP. (UDP alone "
        "works too, except for a device in a network that lets no UDP through.)")
    say(f"To keep it running, also after a restart of this computer: {OURS} install")
    say(f"To let a device in, in another window: {OURS} invite computer")
    say(f"                                   or: {OURS} invite app")
    say(f"             or a browser, with a link: {OURS} invite web <this computer's address>")
    sys.stdout.flush()
    words = [str(program), "--ours", OURS, "hub", str(folder), args.bind or default_bind(), str(port)]
    if sys.platform != "win32":
        os.execv(program, words)
        return 1  # not reached
    child = subprocess.Popen(words)  # Windows has no exec: the terminal would take this hub for ended
    while True:
        try:
            return child.wait()
        except KeyboardInterrupt:  # the hub got the same Ctrl-C
            pass


READS = "read the hub's key and list, which only its service and administrators may"


def _at_hub(what: str, *more: str) -> subprocess.CompletedProcess:
    """A command on the hub that is here: the installed one, or this user's own."""
    if _service().info():
        return _service().call(what, *more)
    return run([str(_bundled()), what, str(_own_hub()), *more], check=False)


def _own_hub() -> Path:
    if not (_register() / "line.key").exists():
        raise Stop(f"there is no hub of yours on this computer. To start one: {OURS}, or to keep it running: "
                   f"{OURS} install")
    return _register()


def cmd_invite(args) -> int:
    _bundled()
    installed = _service().info()
    if not installed:
        _own_hub()
    if not args.kind:
        say("Is the code for a computer that is to be reached, or for an app that connects? No code was made.")
        say(f"    {OURS} invite computer")
        say(f"    {OURS} invite app")
        say(f"    {OURS} invite web <this computer's address>    (a link for a browser)")
        return 2
    if args.kind == "web":
        return _invite_web(args)
    if args.address:
        raise Stop(f"only a link for a browser needs the hub's address: {OURS} invite {args.kind}")
    if installed and (code := _service().as_root(["invite", args.kind], READS)) is not None:
        return code
    done = _at_hub("invite", args.kind)
    if done.returncode != 0:
        say(done.stderr.strip())
        return done.returncode
    code = done.stdout.strip()
    say(code)
    say()
    tool = "uvx rdp-kit-server" if args.kind == "computer" else "uvx rdp-kit-client"
    at = _service().address()
    say(f"This code lets one {args.kind} in, once, within 10 minutes. On that device"
        + (":" if at else ", with this computer's address for <hub>:"))
    say(f"    {tool} hub join {at or '<hub>'} {code}")
    if not at:
        say(("To have the address in that line from now on" if installed else
             "A hub that is installed knows its address, and that line is then whole")
            + f": {OURS} install --address hub.example.org")
    say(TRUST)
    return 0


def _invite_web(args) -> int:
    address = args.address or _service().address()
    if not address:  # never a guess: a wrong one makes a link that leads nowhere
        say("At which address do other devices reach this computer? The link must say it. No link was made.")
        say(f"    {OURS} invite web hub.example.org    (a name or an IP address; :<port> when it isn't {PORT})")
        return 2
    host, port = place(address)
    if _service().info() and (code := _service().as_root(["invite", "web", address, "--page", args.page],
                                                         READS)) is not None:
        return code
    at = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    done = _at_hub("invite", "web", at, args.page)
    if done.returncode != 0:
        old = "freerdp-session-hub key" in done.stderr  # its usage: it doesn't know the word
        say("The hub of this server version lets no browsers in yet." if old else done.stderr.strip())
        return done.returncode
    say(done.stdout.strip())
    say()
    say("This link lets one browser in, once, within 10 minutes. Open it there while the hub runs; afterwards the "
        f"page knows this hub without a link. The browser must reach {at} over UDP.")
    say(TRUST.replace("this code", "this link", 1))
    return 0


def cmd_list(args) -> int:
    program = _bundled()
    if not _service().info():
        return subprocess.call([str(program), "devices", str(_own_hub())])
    if (code := _service().as_root(["list"], READS)) is not None:
        return code
    done = _at_hub("devices")
    say((done.stdout + done.stderr).rstrip())
    return done.returncode


def cmd_remove(args) -> int:
    what = " ".join(args.device)
    program = _bundled()
    if _service().info():
        if (code := _service().as_root(["remove", *args.device], "take that device off the hub's list")) is not None:
            return code
        done = _at_hub("remove", what)
        code = done.returncode
        if code:
            say(done.stderr.strip())
    else:
        code = subprocess.call([str(program), "remove", str(_own_hub()), what])
    if code == 0:
        say(f"Removed: {what}. Its sessions through this hub end now.")
    return code


# --- this computer in a hub ----------------------------------------------------------------------


def _record(scope: str) -> rec.Record | None:
    return rec.load(_base(scope))


def _target(record: rec.Record) -> tuple[str, int]:
    """Where the helper finds the desktop server on this computer."""
    where = lis.of(record)
    host = "" if where.socket else where.probe_host().split(",")[0]
    if not host or host == "::1":  # a caller from ::1 counts as somebody at the computer itself
        raise Stop(f"the hub needs the server on 127.0.0.1, and it listens on {where.text()} only: "
                   f"{TOOL} install --bind 127.0.0.1")
    return host, where.port


def _open(info: dict) -> list[str]:
    """For the direct line: the port that somebody opened for this computer, and where the others reach it."""
    words = ["--port", str(info["own_port"])] if info.get("own_port") else []
    return words + (["--known-as", *map(str, info["known_as"])] if info.get("known_as") else [])


def _open_words(args) -> tuple[int | None, list | None]:
    """--port and --known-as of `hub join`, checked."""
    if args.own_port is not None and not 0 < args.own_port < 65536:
        raise Stop("--port: a port is a number from 1 to 65535")
    if not args.known_as:
        return args.own_port, None
    if not args.own_port:
        raise Stop("--known-as goes with --port: the port of this computer that the other one leads to")
    host, _, port = args.known_as.rpartition(":")
    host = host.removeprefix("[").removesuffix("]")
    try:
        ipaddress.ip_address(host)
        if not 0 < int(port) < 65536:
            raise ValueError
    except ValueError:
        raise Stop(f"--known-as {args.known_as}: an address and a port, as 192.0.2.7:40123") from None
    return args.own_port, [host, int(port)]


def _helper_words(scope: str, info: dict, server: tuple[str, int]) -> list[str]:
    return ["--ours", OURS, *_open(info), "computer", str(_folder(scope)), info["hub"], str(info["port"]),
            server[0], str(server[1])]


def unit_text(scope: str, info: dict, server: tuple[str, int]) -> str:
    words = [str(_installed(scope)), *_helper_words(scope, info, server)]
    # systemd's own quoting: % is a specifier, $ a variable
    command = " ".join('"' + w.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'
                       for w in words)
    if scope == "user":
        return SERVICE.format(after="", command=command, user="", target="default.target")
    return SERVICE.format(after="Wants=network-online.target\nAfter=network-online.target\n", command=command,
                          user=f"DynamicUser=yes\nStateDirectory={STATE.name}\nStateDirectoryMode=0700\n",
                          target="multi-user.target")


def _start(scope: str, info: dict, server: tuple[str, int]) -> None:
    if keeper := _keeper():
        keeper.start(_helper_words(scope, info, server))
        return
    path = _unit(scope)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(unit_text(scope, info, server), encoding="utf-8")
    _systemctl(scope, "daemon-reload")
    _systemctl(scope, "enable", UNIT)
    _systemctl(scope, "restart", UNIT)


def _call(scope: str, info: dict, what: str, *more: str) -> subprocess.CompletedProcess:
    """A command of the program for this computer's own line; its words go to the user."""
    keeper = _keeper()
    done = subprocess.run([str(_installed(scope)), "--ours", OURS, what, str(_folder(scope)), info["hub"],
                           str(info["port"]), *more], stdout=subprocess.PIPE,
                          # an elevated process on Windows has no terminal: its words go through ours
                          stderr=subprocess.PIPE if sys.platform == "win32" else None,
                          encoding="utf-8", errors="replace",
                          **(keeper.caller() if keeper else {}))
    for words in (done.stdout, done.stderr or ""):
        if words.strip():
            say(words.strip())
    return done


def _as_owner(scope: str, inner: list[str], why: str) -> int:
    inner = ["_hub", *inner, "--scope", scope]
    if scope == "system" and not is_admin():
        return run_as_admin(inner, [why])
    return run_inner(inner[1:])


def cmd_join(args) -> int:
    _bundled()
    place(args.hub)  # a mistake is said before a password is asked
    _open_words(args)
    if had := _here():
        raise Stop(f"this computer is in a hub already: {had[1]['hub']}, as {had[1]['label']}. "
                   f"To leave it: {OURS} leave")
    records = rec.find()
    if not records:
        raise Stop(f"first install the desktop server on this computer: {TOOL} install")
    scope = _scope(records[0].mode)
    if not _installed(scope).exists():
        raise Stop(f"the server installed here is from before the hub. Update it first: {TOOL} install")
    _target(records[0])
    if keeper := _keeper():
        keeper.check()
    name = ["--no-name"] if args.no_name else [f"--name={args.name}"] if args.name else []
    name += [f"--port={args.own_port}"] if args.own_port else []
    name += [f"--known-as={args.known_as}"] if args.known_as else []
    return _as_owner(scope, ["join", args.hub, args.code, *name],
                     f"join this computer to the hub and start its helper with the computer ({_kept_by(scope)})")


def _join(args) -> int:
    scope, (host, port) = args.scope, place(args.hub)
    info = {"hub": host, "port": port}
    own, known = _open_words(args)
    info |= ({"own_port": own} if own else {}) | ({"known_as": known} if known else {})
    server = _target(_record(scope))
    folder = _folder(scope)
    fresh = not folder.exists()
    if keeper := _keeper():
        keeper.make_folder()
    else:
        folder.mkdir(parents=True, exist_ok=True)
        if fresh:
            folder.chmod(0o700)
    name = ["-"] if args.no_name else [args.name] if args.name else []
    done = _call(scope, info, "join", "computer", *name, args.code)
    if done.returncode != 0:
        if keeper:
            keeper.clear() if fresh else keeper.remove()
        elif fresh:
            shutil.rmtree(folder, ignore_errors=True)
        return done.returncode
    info["label"] = next(line for line in done.stdout.splitlines() if line.startswith("joined as "))[10:]
    info["id"] = "".join(re.findall(r"\d{3}", info["label"])[-3:])
    _write_down(scope, info)
    _start(scope, info, server)
    say()
    say("The key above is this computer's own. The first time somebody connects, their terminal shows a key "
        "and asks: it must be this one. The app's window then asks about a certificate; its thumbprint is not "
        "this key.")
    say(f"A helper ({keeper.NAME if keeper else UNIT}) keeps this computer's line to the hub; it starts "
        + ("with the computer. " if scope == "system" else "when you log in. ")
        + "Nothing was opened on your router.")
    say("Where the network allows it, the other device and this computer talk straight to each other; else the hub "
        "carries it, sealed. On the straight way each of the two sees the other's network address.")
    say(f"To undo all this: {OURS} leave")
    return 0


def _joined_here() -> tuple[str, dict]:
    here = _here()
    if not here:
        raise Stop(f"This computer has not joined a hub yet. Ask whoever runs the hub for a code, then run: "
                   f"{OURS} join <hub> <code>")
    return here


def cmd_name(args) -> int:
    if bool(args.name) == args.none:
        raise Stop(f"{OURS} name <new name>, or {OURS} name --none")
    scope, _ = _joined_here()
    if not _installed(scope).exists():
        raise Stop(f"{TOO_OLD}, so the name stays as it is. Update it first: {TOOL} install")
    return _as_owner(scope, ["name", *(["--no-name"] if args.none else [f"--name={args.name}"])],
                     "change this computer's name in the hub")


def _name(args) -> int:
    info = joined(args.scope)
    done = _call(args.scope, info, "name", "-" if args.no_name else args.name)
    if done.returncode == 0:
        info["label"] = done.stdout.strip().removeprefix("this device is now ")
        _write_down(args.scope, info)
    return done.returncode


def cmd_leave(args) -> int:
    scope, _ = _joined_here()
    return _as_owner(scope, ["leave"], f"take this computer out of the hub and remove its helper ({_kept_by(scope)})")


def _leave(args) -> int:
    """The helper and its unit go, whether the hub hears it or not; the key stays, so that this computer
    gets its ID again when it comes back (uninstall takes the key too)."""
    scope, info = args.scope, joined(args.scope)
    there = _installed(scope).exists()
    if info and not there:
        say(f"{TOO_OLD}.")
    if info and (not there or _call(scope, info, "leave").returncode != 0):
        say("The hub was not told. Whoever runs it can take this computer off the list: "
            f"uvx rdp-kit-server hub remove {info['id']}")
    if keeper := _keeper():
        keeper.remove()
    else:
        _systemctl(scope, "disable", "--now", UNIT, check=False)
        _unit(scope).unlink(missing_ok=True)
        _systemctl(scope, "daemon-reload", check=False)
        _systemctl(scope, "reset-failed", UNIT, check=False)
    (_folder(scope) / "hub").unlink(missing_ok=True)
    (_base(scope) / "hub.json").unlink(missing_ok=True)
    if info:
        say(f"This computer has left the hub at {info['hub']}. Its helper is gone.")
    return 0


def _uninstall(args) -> int:
    code = _leave(args)
    if keeper := _keeper():
        keeper.clear()
        _drop_empty(_base(args.scope))
        return code
    drop_folder(_folder(args.scope))
    _drop_empty(_base(args.scope))
    return code


def drop_folder(folder: Path) -> None:
    """A service's StateDirectory=; DynamicUser= keeps it in private/, with a link to it."""
    for path in (folder.parent / "private" / folder.name, folder):
        if path.is_symlink():
            path.unlink()
        elif path.exists():
            shutil.rmtree(path)


def _drop_empty(folder: Path) -> None:
    try:
        folder.rmdir()
    except OSError:
        pass


# --- install, uninstall and doctor ask here ----------------------------------------------------------


def uninstall() -> tuple[int, bool]:
    """(exit code, there was something of the hub here): `rdp-kit-server uninstall` leaves nothing of it, except a
    hub that was installed for itself, and the folder that one came from."""
    worst, had = 0, False
    register = _register()
    if _service().info():
        say(f"The session hub on this computer stays, with its key and its list. To remove it too: {OURS} uninstall")
        had = True
    elif register.exists():
        lock = _lock(register)
        if lock is None:
            raise Stop("your hub runs on this computer: close it first (Ctrl-C in its window)")
        os.close(lock)
        shutil.rmtree(register)
        say(f"== removed {register} (your hub: its key and its list of devices)")
        _drop_empty(rec.user_dir())
        had = True
    for scope in ("system",) if _keeper() else ("system", "user"):
        if joined(scope) or os.path.lexists(_folder(scope)):  # not exists(): only root sees into it
            had = True
            worst = max(worst, _as_owner(scope, ["uninstall"], f"remove the hub's helper ({_kept_by(scope)})"))
    return worst, had


def follow(mode: str) -> None:
    """After an install, update or rollback of the server: the helper runs the program that is there now
    and finds the server where it listens now."""
    scope = _scope(mode)
    info = joined(scope)
    if not info:
        return
    if not _installed(scope).exists():
        if keeper := _keeper():
            keeper.pause()
        else:
            _systemctl(scope, "disable", "--now", UNIT, check=False)
        say(f"{TOO_OLD}: until an update, nobody reaches this computer as "
            f"{info['label']}.")
        return
    try:
        _start(scope, info, _target(_record(scope)))
    except Stop as e:
        say(f"The hub's helper: {e}")


def service_follows(mode: str) -> None:
    """After an update or a rollback, on Linux not after a plain install: an installed hub takes the version the
    server has."""
    if not _service().info():
        return
    record = _record(_scope(mode))
    _service().follow(_installed(_scope(mode)), record.tool_version if record else "?")


def breaks(server: Path | None = None) -> str:
    """What an update or a rollback (to this server) says before it: '' when no installed hub starts again."""
    keeper = _keeper()
    program = server and (server / keeper.PROGRAM if keeper else server / "bin" / NAME)
    return _service().BREAKS if _service().starts_again(program) else ""


def checks() -> list[Check]:
    return _service().checks() + _helper_checks()


def _helper_checks() -> list[Check]:
    keeper = _keeper()
    if not (keeper.bundled() if keeper else bundle.SERVER / "bin" / NAME).exists():
        return []
    here = _here()
    if not here:
        return [] if _service().info() else [Check("hub", OFF, "hub: this computer is in no session hub")]
    scope, info = here
    who = f"hub: this computer is {info['label']} at the hub {info['hub']}"
    sudo = "sudo systemctl" if scope == "system" else "systemctl --user"
    unit = keeper.NAME if keeper else UNIT
    if not (keeper.active() if keeper else
            _systemctl(scope, "is-active", UNIT, check=False).stdout.strip() == "active"):
        return [Check("hub", FIX, f"{who}, but its helper ({unit}) does not run",
                      keeper.RESTART if keeper else f"{sudo} restart {UNIT}")]
    log = keeper.log() if keeper else \
        run(["journalctl", *(["--user"] if scope == "user" else []), "-u", UNIT, "-n", "50", "-o", "cat"],
            check=False, quiet=True).stdout
    said = [line for line in log.splitlines() if "the hub knows this device" in line
            or "no longer knows this device" in line or "the line has ended" in line]
    if said and "the hub knows this device" not in said[-1]:
        if any("no longer knows" in line for line in said[-2:]):
            return [Check("hub", FIX, f"{who}, but the hub no longer knows it",
                          f"{OURS} leave, then ask whoever runs the hub for a new code")]
        return [Check("hub", FIX, f"{who}, but the hub does not answer its helper",
                      "check the network: the hub needs UDP or TCP to its port; if others can reach it, ask whoever "
                      "runs it")]
    return [Check("hub", OK, f"{who}; its helper ({unit}) runs")]


# --- the commands --------------------------------------------------------------------------------------


def word(what, name: str, does: str, example: str = "", **more) -> argparse.ArgumentParser:
    """One of `hub`'s words, for --help: what it does, its arguments, an example."""
    return what.add_parser(name, help=does, description=does[0].upper() + does[1:] + ".",
                           epilog=f"Example: {OURS} {name} {example}".rstrip(),
                           formatter_class=argparse.RawDescriptionHelpFormatter, **more)


def add_parser(sub) -> None:
    text = "reach your computers by an ID or a name, through a hub of your own (a preview)"
    h = sub.add_parser("hub", help=text, allow_abbrev=False,
                       description=f"{text}. Without a word after it, it runs a hub on this computer.")
    h.add_argument("--port", type=int, help=f"the hub's port, UDP and TCP ({PORT})")
    h.add_argument("--bind", metavar="ADDRESS",
                   help="the address it listens on (default: every address of this computer)")
    h.set_defaults(run=cmd_start)
    what = h.add_subparsers(dest="hub_command",
                             metavar="install | status | uninstall | invite | list | remove | join | name | leave")
    _service().add_parser(what)
    i = word(what, "invite", "at the hub: a code that lets one device in", "computer")
    i.add_argument("kind", nargs="?", choices=["computer", "app", "web"],
                   help="computer: one that is to be reached; app: one that connects; web: a link for a browser")
    i.add_argument("address", nargs="?", help="for web: where browsers reach this hub, a name or an address")
    i.add_argument("--page", default=web.PAGE, help="for web: the page the link opens (default: %(default)s)")
    i.set_defaults(run=cmd_invite)
    word(what, "list", "at the hub: every device that has joined").set_defaults(run=cmd_list)
    r = word(what, "remove", "at the hub: end a device's access", "office")
    r.add_argument("device", nargs="+", metavar="ID-or-name", help="as `list` shows them")
    r.set_defaults(run=cmd_remove)
    j = word(what, "join", "make this computer reachable through a hub", "hub.example.org <code>", allow_abbrev=False)
    j.add_argument("hub", help=f"the hub's address, with :<port> when it isn't {PORT}")
    j.add_argument("code", help="from whoever runs the hub (hub invite computer)")
    names = j.add_mutually_exclusive_group()
    names.add_argument("--name", help="the name the others see (default: this computer's host name)")
    names.add_argument("--no-name", action="store_true", help="no name, only the ID")
    j.add_argument("--port", type=int, dest="own_port", metavar="PORT",
                   help="a port of this computer that you opened for it at the router, UDP and TCP: the others then "
                   "reach it straight, without the hub (not needed: most find each other)")
    j.add_argument("--known-as", metavar="ADDRESS:PORT",
                   help="where the others reach that port, when the provider gave you another one")
    j.set_defaults(run=cmd_join)
    n = word(what, "name", "give this computer another name in the hub", "office", allow_abbrev=False)
    n.add_argument("name", nargs="?", help="the new name")
    n.add_argument("--none", action="store_true", help="take the name away")
    n.set_defaults(run=cmd_name)
    word(what, "leave", "take this computer out of the hub").set_defaults(run=cmd_leave)


def run_inner(argv: list[str]) -> int:
    """The part that may need root: the helper's folder and unit."""
    if argv[:1] == ["service"]:
        return _service().run_inner(argv[1:])
    p = argparse.ArgumentParser(prog="rdp-kit-server _hub", allow_abbrev=False)
    p.add_argument("action", choices=["join", "name", "leave", "uninstall"])
    p.add_argument("hub", nargs="?")
    p.add_argument("code", nargs="?")
    p.add_argument("--scope", choices=["system", "user"], required=True)
    p.add_argument("--name")
    p.add_argument("--no-name", action="store_true")
    p.add_argument("--port", type=int, dest="own_port")
    p.add_argument("--known-as")
    p.add_argument("--log-to")
    args = p.parse_args(argv)
    if args.log_to:  # Windows' elevated process: its output goes back through this file
        sys.stdout = sys.stderr = open(args.log_to, "a", encoding="utf-8", buffering=1)  # noqa: SIM115
    return {"join": _join, "name": _name, "leave": _leave, "uninstall": _uninstall}[args.action](args)
