"""The hub's helper on Windows, and the hub itself when it is installed: each a service with an account of its own
(hub.py and hub_service.py have the commands). A function here takes the service's name; without one it is the
helper's.

The folder is under %ProgramFiles%, where only an administrator makes anything: under %ProgramData% every
user may, and a folder put there before ours would stay that user's. The service gets its own copy of the
program, so an update of the server never meets a running one.

| What                     | Where                                                              |
|--------------------------|--------------------------------------------------------------------|
| the program              | %ProgramFiles%\\rdp-kit-server\\hub\\                                 |
| the helper's key and log | data\\ in it: for the service's account and administrators only      |
| the same of the hub      | %ProgramFiles%\\rdp-kit-session-hub\\, and data\\ in it              |
"""

from __future__ import annotations

import hashlib
import shutil
import struct
import subprocess
import time
from pathlib import Path

from rdp_kit_server import bundle, windows
from rdp_kit_server.util import Stop, run, when_free

PROGRAM = "freerdp-session-hub.exe"
SERVICE = "rdp-kit-hub"
HUB = "rdp-kit-session-hub"
NAME = f"the service {SERVICE}"
ABOUT = {SERVICE: ("RDP Kit session hub helper",
                   "Keeps this computer reachable through its session hub (rdp-kit-server hub join)"),
         HUB: ("RDP Kit session hub",
               "Session hub: lets its devices reach each other by an ID (rdp-kit-server hub install)")}
ADMINS = ("*S-1-5-18", "*S-1-5-32-544")  # SYSTEM and Administrators, whatever they are called here
RESTART = f"sc.exe start {SERVICE} (as administrator)"


def bundled() -> Path:
    return bundle.SERVER / PROGRAM


def installed() -> Path:
    """The program that came with the server that is installed here."""
    return windows.server_dir() / PROGRAM


def top() -> Path:
    return windows.program_dir() / "hub"


def folder() -> Path:
    return top() / "data"


def _root(*service: str) -> Path:
    from rdp_kit_server import hub_service

    return hub_service.OPT if service else top()


def _data(*service: str) -> Path:
    from rdp_kit_server import hub_service

    return hub_service.STATE if service else folder()


def _log(*service: str) -> Path:
    return _data(*service) / "log.txt"


def _sid(service: str = SERVICE) -> str:
    """The account's number: Windows makes it from the service's name."""
    parts = struct.unpack("<5L", hashlib.sha1(service.upper().encode("utf-16-le")).digest())
    return "*S-1-5-80-" + "-".join(map(str, parts))


def make_folder() -> None:
    top().mkdir(parents=True, exist_ok=True)
    folder().mkdir(exist_ok=True)
    close(folder())


def close(path: Path, *more: str) -> None:
    """Only administrators get into this folder, and who is named here."""
    run(["icacls.exe", str(path), "/inheritance:r", "/grant:r", *(f"{who}:(OI)(CI)F" for who in (*ADMINS, *more))],
        quiet=True)


def me() -> str:
    """The number of the person who runs this."""
    return "*" + run(["whoami.exe", "/user", "/fo", "csv", "/nh"], quiet=True).stdout.split('"')[3]


def caller(*service: str) -> dict:
    """For subprocess: the program's own commands run as the administrator who asks."""
    return {}


def _sc(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return run(["sc.exe", *args], check=check, quiet=True)


def _state(*service: str) -> str:
    """"4": it runs, "1": it is stopped, "": there is none. By its place: Windows translates the names."""
    done = _sc("query", *(service or (SERVICE,)), check=False)
    values = [line.partition(":")[2].split() for line in done.stdout.splitlines() if ":" in line]
    return values[2][0] if done.returncode == 0 and len(values) > 2 and values[2] else ""


def active(*service: str) -> bool:
    return _state(*service) == "4"


def _command(service: str = SERVICE) -> str:
    """The service's command line, "": there is none."""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"SYSTEM\CurrentControlSet\Services\{service}") as key:
            return winreg.QueryValueEx(key, "ImagePath")[0]
    except OSError:
        return ""


def _ours(*service: str) -> bool:
    """Is there a service of that name, and is it this one? Somebody else's stays as it is."""
    return _command(*service).lower().lstrip('"').startswith(str(_root(*service) / PROGRAM).lower())


def name(*service: str) -> str:
    """For people."""
    return f"the service {service[0]}" if service else NAME


def check(*service: str) -> None:
    """Before a join or an install: may the service have its name?"""
    if _command(*service) and not _ours(*service):
        raise Stop(f"there is {name(*service)} already, but not rdp-kit-server's ({_command(*service)}). "
                   "Remove it first.")


def _wait(state: str, seconds: float, *service: str) -> bool:
    end = time.monotonic() + seconds
    while _state(*service) != state:
        if time.monotonic() > end:
            return False
        time.sleep(0.2)
    return True


def stop(*service: str) -> None:
    _sc("stop", *(service or (SERVICE,)), check=False)
    _wait("1", 15, *service)


def written(words: list[str], *service: str) -> str:
    """How Windows is told to start it; words: the program's own, without the program."""
    return subprocess.list2cmdline([str(_root(*service) / PROGRAM), "--service", str(_log(*service)), *words])


def now(*service: str) -> str:
    return _command(*service)


def start(words: list[str], *service: str) -> None:
    """The helper's program is brought along from the server that is installed; the hub's is there already."""
    check(*service)
    there, its = _ours(*service), service[0] if service else SERVICE
    if there:
        stop(*service)
    if not service:
        when_free(lambda: shutil.copyfile(installed(), top() / PROGRAM))
    # the account: Windows makes it with the service, and it goes with it
    _sc("config" if there else "create", its, "binPath=", written(words, *service), "start=", "auto", "obj=",
        rf"NT SERVICE\{its}", "DisplayName=", ABOUT[its][0])
    _sc("description", its, ABOUT[its][1], check=False)
    # as systemd's Restart=always: also when it ended by itself
    _sc("failure", its, "reset=", "86400", "actions=", "restart/5000/restart/5000/restart/5000")
    _sc("failureflag", its, "1", check=False)  # Wine has none
    run(["icacls.exe", str(_data(*service)), "/grant:r", f"{_sid(its)}:(OI)(CI)M"], quiet=True)
    _sc("start", its)
    if not _wait("4", 15, *service):
        raise Stop(f"{name(*service)} does not start: see {_log(*service)}")


def pause() -> None:
    """It stays as it is, and doesn't run: the server here has no hub."""
    if _ours():
        stop()
        _sc("config", SERVICE, "start=", "disabled", check=False)


def remove(*service: str) -> None:
    if _ours(*service):
        stop(*service)
        _sc("delete", *(service or (SERVICE,)), check=False)
    when_free(lambda: (_root(*service) / PROGRAM).unlink(missing_ok=True))


def clear() -> None:
    """After remove(): the key too."""
    if top().exists():
        when_free(lambda: shutil.rmtree(top()))


def log(*service: str, lines: int = 50) -> str:
    """What it said last; "" for somebody who may not look into its folder."""
    try:
        return "\n".join(_log(*service).read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
    except OSError:
        return ""


def restart(*service: str) -> str:
    """What starts it again, for people."""
    return f"sc.exe start {service[0]} (as administrator)" if service else RESTART


# --- the hub's port in Windows' firewall -------------------------------------------------------------


OPEN = "uvx rdp-kit-server hub install --open-firewall"


def firewall(port: int) -> list[list[str]]:
    """It lets other computers reach the installed hub, and nothing else. Never run without the person's yes."""
    return [["netsh", "advfirewall", "firewall", "add", "rule", f"name={HUB}", "dir=in", "action=allow",
             f"program={_root(HUB) / PROGRAM}", f"protocol={kind}", f"localport={port}", "profile=private,domain"]
            for kind in ("UDP", "TCP")]


def firewall_open(port: int) -> None:
    firewall_close()
    for command in firewall(port):
        run(command, quiet=True)


def firewall_close() -> None:
    run(["netsh", "advfirewall", "firewall", "delete", "rule", f"name={HUB}"], check=False, quiet=True)


def _rule_there() -> bool:
    """--open-firewall's, or the one a person made with our lines: it has the same name."""
    return run(["netsh", "advfirewall", "firewall", "show", "rule", f"name={HUB}"], check=False,
               quiet=True).returncode == 0


PROFILES = {"DomainAuthenticated": "Domain", "Private": "Private"}  # every other network counts as a public one


def _off() -> set[str]:
    """The kinds of network in which Windows' firewall is off; none of them when Windows doesn't say."""
    done = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                "Get-NetFirewallProfile -PolicyStore ActiveStore | Where-Object { \"$($_.Enabled)\" -eq 'False' } | "
                "ForEach-Object { $_.Name }"], check=False, quiet=True, timeout=30)
    return set((done.stdout or "").split())


def firewall_shut(port: int) -> list[tuple[str, str]]:
    """Why nobody reaches the hub from outside, each with what to do; the words are the product owner's."""
    here = windows.networks("::")
    off = _off() if here else set()
    guarded = [(where, kind) for where, kind in here if PROFILES.get(kind, "Public") not in off]
    if here and not guarded:
        return []  # Windows' firewall is off in every network this computer is in
    shut = [] if _rule_there() else [
        ("The other devices can't reach this hub yet: Windows' firewall keeps them out, and no rule was made.", OPEN)]
    public = [where for where, kind in guarded if kind == "Public"]
    return shut + [(f'The network "{where}" is a public one for Windows, so nobody reaches this hub now.',
                    "If it is your own network, set it to private in Windows' settings.") for where in public]


def firewall_words(port: int) -> list[str]:
    """What install says at its end."""
    shut = firewall_shut(port)
    if shut and shut[0][1] == OPEN:
        lines = [f"{shut[0][0]} To let them in:", f"    {OPEN}", "Or by hand, as administrator:",
                 *(f"    {subprocess.list2cmdline(command)}" for command in firewall(port))]
        shut = shut[1:]
    elif not _rule_there():
        return []
    else:
        lines = [f"Windows' firewall now lets other devices in to port {port}, UDP and TCP (rule {HUB})."]
    lines.append("This works in networks that Windows calls private or domain. In a public one the port stays closed.")
    return lines + [f"{what} {fix}" for what, fix in shut]
