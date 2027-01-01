"""The hub's helper on Windows: a service with an account of its own (hub.py has the commands).

The folder is under %ProgramFiles%, where only an administrator makes anything: under %ProgramData% every
user may, and a folder put there before ours would stay that user's. The service gets its own copy of the
program, so an update of the server never meets a running one.

| What                     | Where                                                              |
|--------------------------|--------------------------------------------------------------------|
| the program              | %ProgramFiles%\\rdp-kit-server\\hub\\                                 |
| the helper's key and log | data\\ in it: for the service's account and administrators only      |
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
ACCOUNT = rf"NT SERVICE\{SERVICE}"  # Windows makes it with the service, and it goes with it
NAME = f"the service {SERVICE}"
ABOUT = "Keeps this computer reachable through its session hub (rdp-kit-server hub join)"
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


def _log() -> Path:
    return folder() / "log.txt"


def _sid(service: str = SERVICE) -> str:
    """The account's number: Windows makes it from the service's name."""
    parts = struct.unpack("<5L", hashlib.sha1(service.upper().encode("utf-16-le")).digest())
    return "*S-1-5-80-" + "-".join(map(str, parts))


def make_folder() -> None:
    top().mkdir(parents=True, exist_ok=True)
    folder().mkdir(exist_ok=True)
    run(["icacls.exe", str(folder()), "/inheritance:r", "/grant:r", *(f"{who}:(OI)(CI)F" for who in ADMINS)],
        quiet=True)


def caller() -> dict:
    """For subprocess: the program's own commands run as the administrator who asks."""
    return {}


def _sc(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return run(["sc.exe", *args], check=check, quiet=True)


def _state() -> str:
    """"4": it runs, "1": it is stopped, "": there is none. By its place: Windows translates the names."""
    done = _sc("query", SERVICE, check=False)
    values = [line.partition(":")[2].split() for line in done.stdout.splitlines() if ":" in line]
    return values[2][0] if done.returncode == 0 and len(values) > 2 and values[2] else ""


def active() -> bool:
    return _state() == "4"


def _command() -> str:
    """The service's command line, "": there is none."""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"SYSTEM\CurrentControlSet\Services\{SERVICE}") as key:
            return winreg.QueryValueEx(key, "ImagePath")[0]
    except OSError:
        return ""


def _ours() -> bool:
    """Is there a service of that name, and is it this one? Somebody else's stays as it is."""
    return _command().lower().lstrip('"').startswith(str(top() / PROGRAM).lower())


def check() -> None:
    """Before a join: may the service have its name?"""
    if _command() and not _ours():
        raise Stop(f"there is {NAME} already, but not rdp-kit-server's ({_command()}). Remove it first.")


def _wait(state: str, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while _state() != state:
        if time.monotonic() > end:
            return False
        time.sleep(0.2)
    return True


def _stop() -> None:
    _sc("stop", SERVICE, check=False)
    _wait("1", 15)


def start(words: list[str]) -> None:
    """words: the program's own, without the program."""
    check()
    there = _ours()
    if there:
        _stop()
    when_free(lambda: shutil.copyfile(installed(), top() / PROGRAM))
    command = subprocess.list2cmdline([str(top() / PROGRAM), "--service", str(_log()), *words])
    _sc("config" if there else "create", SERVICE, "binPath=", command, "start=", "auto", "obj=", ACCOUNT,
        "DisplayName=", "RDP Kit session hub helper")
    _sc("description", SERVICE, ABOUT, check=False)
    # as systemd's Restart=always: also when it ended by itself
    _sc("failure", SERVICE, "reset=", "86400", "actions=", "restart/5000/restart/5000/restart/5000")
    _sc("failureflag", SERVICE, "1", check=False)  # Wine has none
    run(["icacls.exe", str(folder()), "/grant:r", f"{_sid()}:(OI)(CI)M"], quiet=True)
    _sc("start", SERVICE)
    if not _wait("4", 15):
        raise Stop(f"{NAME} does not start: see {_log()}")


def pause() -> None:
    """It stays as it is, and doesn't run: the server here has no hub."""
    if _ours():
        _stop()
        _sc("config", SERVICE, "start=", "disabled", check=False)


def remove() -> None:
    if _ours():
        _stop()
        _sc("delete", SERVICE, check=False)
    when_free(lambda: (top() / PROGRAM).unlink(missing_ok=True))


def clear() -> None:
    """After remove(): the key too."""
    if top().exists():
        when_free(lambda: shutil.rmtree(top()))


def log() -> str:
    """What it said last; "" for somebody who may not look into its folder."""
    try:
        return "\n".join(_log().read_text(encoding="utf-8", errors="replace").splitlines()[-50:])
    except OSError:
        return ""
