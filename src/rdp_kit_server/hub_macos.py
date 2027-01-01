"""The hub's helper on macOS: a LaunchDaemon with an account of its own (hub.py has the commands).

| What                     | Where                                                                       |
|--------------------------|-----------------------------------------------------------------------------|
| the program              | in the server's app, /Applications/FreeRDP-Shadow.app, which is root's       |
| the helper's key         | /Library/Application Support/rdp-kit-server/hub/data/, for its account only  |
| its log                  | log.txt beside data/, where only root makes files: no link can be put there  |
| what join made           | made.json beside data/: the account and the addresses; only those go again   |
| the daemons              | /Library/LaunchDaemons/io.github.congzhangzh.rdp-kit-hub*.plist              |

The helper calls the desktop server from an address made of the calling device's key, never from 127.0.0.1.
macOS has only that one, so a second daemon, root's, adds 127.77.0.1 to .8 to this Mac's own lo0 at each start
of the computer and ends. Until then, and without them, the helper lets nobody in.
"""

from __future__ import annotations

import json
import os
import plistlib
import shutil
import stat
import time
from pathlib import Path

from rdp_kit_server import bundle
from rdp_kit_server import record as rec
from rdp_kit_server.util import Stop, run

PROGRAM = "freerdp-session-hub"
LABEL = "io.github.congzhangzh.rdp-kit-hub"
ADDRESSES_LABEL = f"{LABEL}.addresses"
DAEMONS = Path("/Library/LaunchDaemons")
ACCOUNT = "_rdpkithub"
NAME = f"the LaunchDaemon {LABEL}"
# the first where it was taken out of launchd, the second where it is in it and hangs
RESTART = (f"sudo launchctl bootstrap system /Library/LaunchDaemons/{LABEL}.plist; "
           f"sudo launchctl kickstart -k system/{LABEL}")
ADDRESSES = [f"127.77.0.{n}" for n in range(1, 9)]  # freerdp-session-hub.c, own_address()
NUMBERS = range(450, 500)  # macOS: for role accounts (sysadminctl -roleAccount)
KEY = ("line.key", "line.crt")  # the key and its certificate: one without the other is no key


def bundled() -> Path:
    return bundle.SERVER / "FreeRDP-Shadow.app" / "Contents" / "MacOS" / PROGRAM


def installed() -> Path:
    from rdp_kit_server import macos

    return macos.APP / "Contents" / "MacOS" / PROGRAM


def top() -> Path:
    return rec.system_dir() / "hub"


def folder() -> Path:
    return top() / "data"


def _log() -> Path:
    return top() / "log.txt"


def _plist(label: str) -> Path:
    return DAEMONS / f"{label}.plist"


# --- what join made here -----------------------------------------------------------------------


def _made() -> dict:
    try:
        return json.loads((top() / "made.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_made(made: dict) -> None:
    (top() / "made.json").write_text(json.dumps(made, indent=1) + "\n", encoding="utf-8")


def _dscl(*args: str, check: bool = True) -> str:
    done = run(["dscl", ".", *args], check=check, quiet=True)
    return done.stdout if done.returncode == 0 else ""


def _identity() -> str:
    """The account's own number for life; "": there is no such account."""
    return _dscl("-read", f"/Users/{ACCOUNT}", "GeneratedUID", check=False).partition(":")[2].strip()


def _ours() -> bool:
    """Is the account there, and the one that join made?"""
    return bool(_identity()) and _made().get("identity") == _identity()


def _addresses() -> list[str]:
    said = run(["ifconfig", "lo0"], check=False, quiet=True).stdout.split()
    return [b for a, b in zip(said, said[1:]) if a == "inet"]


def check() -> None:
    """Before a join: is a name of ours taken by somebody else?"""
    if _identity() and not _ours():
        raise Stop(f"there is an account {ACCOUNT} on this Mac already, and rdp-kit-server didn't make it. "
                   "Nothing was changed.")
    group = _dscl("-read", f"/Groups/{ACCOUNT}", "PrimaryGroupID", check=False)
    if group and not _ours():
        raise Stop(f"there is a group {ACCOUNT} on this Mac already, and rdp-kit-server didn't make it. "
                   "Nothing was changed.")


def _free_number() -> int:
    used = {int(line.split()[-1]) for what, key in (("/Users", "UniqueID"), ("/Groups", "PrimaryGroupID"))
            for line in _dscl("-list", what, key).splitlines() if line.split()[-1].lstrip("-").isdigit()}
    for number in NUMBERS:
        if number not in used:
            return number
    raise Stop(f"this Mac has no free number for an account from {NUMBERS[0]} to {NUMBERS[-1]}. Nothing was changed.")


def _make_account() -> int:
    """Its number. Hidden, no password, no shell, no home."""
    check()
    if _ours():
        return _made()["number"]
    number = _free_number()
    # the user first, and written down at once: whatever stops us after it, leave finds and removes it
    _dscl("-create", f"/Users/{ACCOUNT}")
    if not _identity():
        raise Stop(f"macOS did not make the account {ACCOUNT}")
    _write_made({**_made(), "identity": _identity(), "number": number})
    for key, value in (("UniqueID", number), ("PrimaryGroupID", number), ("IsHidden", 1), ("Password", "*"),
                       ("RealName", "RDP Kit session hub helper"), ("UserShell", "/usr/bin/false"),
                       ("NFSHomeDirectory", "/var/empty")):
        _dscl("-create", f"/Users/{ACCOUNT}", key, str(value))
    _dscl("-create", f"/Groups/{ACCOUNT}")
    _dscl("-create", f"/Groups/{ACCOUNT}", "PrimaryGroupID", str(number))
    _dscl("-create", f"/Groups/{ACCOUNT}", "Password", "*")
    return number


def _give(number: int) -> None:
    """The folder and the key are the account's. Only these: nothing else is there before the helper's first
    start (remove() leaves nothing but the key), so no file the helper could have put there is given away."""
    for path in (folder(), *(folder() / name for name in KEY)):
        if os.path.lexists(path):
            os.chown(path, number, number, follow_symlinks=False)


def make_folder() -> None:
    top().mkdir(parents=True, exist_ok=True)
    top().chmod(0o755)
    folder().mkdir(mode=0o700, exist_ok=True)
    try:
        _give(_make_account())
    except Stop:
        remove()
        raise


def caller() -> dict:
    """For subprocess: the program's own commands run as its account too, so root writes nothing in its folder."""
    number = _made()["number"]
    return {"user": number, "group": number, "extra_groups": [], "cwd": "/"}


# --- launchd ---------------------------------------------------------------------------------------


def _loaded(label: str) -> bool:
    return run(["launchctl", "print", f"system/{label}"], check=False, quiet=True).returncode == 0


def _unload(label: str) -> None:
    run(["launchctl", "bootout", f"system/{label}"], check=False, quiet=True)
    end = time.monotonic() + 15
    while _loaded(label) and time.monotonic() < end:  # bootout returns before the program has ended
        time.sleep(0.2)


def _load(label: str, what: dict) -> None:
    path = _plist(label)
    path.write_bytes(plistlib.dumps({"Label": label, **what}))
    path.chmod(0o644)
    run(["launchctl", "bootstrap", "system", str(path)], quiet=True)


def _pid() -> str:
    """The helper's process, "": it doesn't run. Everybody may ask this, launchctl answers only root."""
    for line in run(["ps", "-axww", "-o", "pid=,command="], check=False, quiet=True).stdout.splitlines():
        pid, _, command = line.strip().partition(" ")
        if command.strip().startswith(str(installed())) and f" computer {folder()} " in command:
            return pid
    return ""


def active() -> bool:
    return bool(_pid())


def start(words: list[str]) -> None:
    """words: the program's own, without the program."""
    for label in (LABEL, ADDRESSES_LABEL):
        _unload(label)
    made = _made()
    # one that was there before join is somebody else's: used, never removed
    here = _addresses()
    made.setdefault("addresses", [a for a in ADDRESSES if a not in here])
    _write_made(made)
    add = "; ".join(f"/sbin/ifconfig lo0 alias {a} netmask 255.255.255.255" for a in made["addresses"]) or ":"
    _load(ADDRESSES_LABEL, {"ProgramArguments": ["/bin/sh", "-c", add], "RunAtLoad": True})
    log = _log()
    if log.exists() and log.stat().st_size > 1_000_000:
        os.replace(log, log.with_suffix(".old"))
    # made here and given to the account: launchd opens it again at each start, as whom doesn't matter then
    os.close(os.open(log, os.O_WRONLY | os.O_CREAT, 0o600))
    os.chown(log, made["number"], made["number"], follow_symlinks=False)
    _load(LABEL, {"ProgramArguments": [str(installed()), *words], "UserName": ACCOUNT, "GroupName": ACCOUNT,
                  "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 5, "Umask": 0o077,
                  "WorkingDirectory": "/", "StandardOutPath": str(log), "StandardErrorPath": str(log)})
    end = time.monotonic() + 15
    while not active() or not set(ADDRESSES) <= set(_addresses()):
        if time.monotonic() > end:
            raise Stop(f"{NAME} does not start: see {log} (sudo)")
        time.sleep(0.2)


def pause() -> None:
    """It doesn't run: the server here has no hub. start() makes it again."""
    _unload(LABEL)
    _plist(LABEL).unlink(missing_ok=True)


def _read_plain(path: Path) -> bytes:
    """A file of the key, and only if it is a plain file of its own: root reads it where the helper could write."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return b""
    with os.fdopen(fd, "rb") as f:
        what = os.fstat(fd)
        return f.read() if stat.S_ISREG(what.st_mode) and what.st_nlink == 1 and what.st_size < 65536 else b""


def remove() -> None:
    """Everything but the key, which is root's from now on."""
    for label in (LABEL, ADDRESSES_LABEL):
        _unload(label)
        _plist(label).unlink(missing_ok=True)
    made = _made()
    for address in made.get("addresses", []):
        run(["ifconfig", "lo0", "-alias", address], check=False, quiet=True)
    if _ours():
        _dscl("-delete", f"/Users/{ACCOUNT}", check=False)
        _dscl("-delete", f"/Groups/{ACCOUNT}", check=False)
    if folder().is_dir():
        key = {name: _read_plain(folder() / name) for name in KEY}
        shutil.rmtree(folder())
        folder().mkdir(mode=0o700)
        for name in KEY if all(key.values()) else ():
            fd = os.open(folder() / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(key[name])
    for path in (top() / "made.json", _log(), _log().with_suffix(".old")):
        path.unlink(missing_ok=True)


def clear() -> None:
    """After remove(): the key too."""
    if top().exists():
        remove()
        shutil.rmtree(top())


def log() -> str:
    """What it said last; "" for somebody who may not look into its folder."""
    try:
        return "\n".join(_log().read_text(encoding="utf-8", errors="replace").splitlines()[-50:])
    except OSError:
        return ""
