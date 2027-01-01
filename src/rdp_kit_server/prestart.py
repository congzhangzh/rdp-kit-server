"""The session manager's pre-start list (S4): the users whose shadow server it starts before their
first connection, so QUIC answers on the first connect, not only from the second one.

FreeRDP's sesman --prestart-file <path> (default /etc/freerdp/sesman/prestart): one user name per
line, read again about every 10 s (no restart needed); a missing or empty file pre-starts nobody. It
pre-starts only a listed user who has a desktop session running, and only with its --udp. The kit's
unit names no --prestart-file, so the default is the one here.

install (the session manager) puts the user who installs on it by default (--enable-prestart);
--disable-prestart takes off the line install added, and an update keeps that choice; uninstall
takes off only the line install added. Root's work: sesman installs run as root.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from rdp_kit_server import TOOL
from rdp_kit_server.checks import INFO, OK

FILE = Path("/etc/freerdp/sesman/prestart")
KIND = "prestart"
PROC = Path("/proc")
# the desktops the session manager starts a server for ahead of time (sesman.c's running_desktop)
DESKTOPS = ("gnome-shell", "kwin_wayland", "sway")
TCP_FIRST = "The first connection after a start has to come over TCP; after it, the link works."
# the record's item: {"kind": "prestart", "path": ..., "user": ..., "created": bool, "folders": [...]}, one item
# for all it made (the line, the file, its folders), so rollback undoes it whole: it leaves alone the kinds whose
# paths both versions share ("emptydir" among them), and an emptydir item of its own stayed behind after a
# rollback (CI run 48978351553: /etc/freerdp and /etc/freerdp/sesman left by an uninstall after it)
NOBODY = "pre-start: nobody: the first QUIC connect after a reboot goes over TCP"


def users(path: Path | None = None) -> list[str] | None:
    """The names on the list, in order (blank lines and # lines skipped); [] for a missing file,
    None when this user may not read it."""
    path = path or FILE
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return []
    except OSError:
        return None
    return [s for line in text.splitlines() if (s := line.strip()) and not s.startswith("#")]


def listed(user: str, path: Path | None = None) -> bool:
    return user in (users(path) or [])


def _write(path: Path, lines: list[str]) -> None:
    """The whole file, root:root 0644, replaced in one step (the session manager may read it any time)."""
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    if getattr(os, "geteuid", lambda: -1)() == 0:  # POSIX root (the module is imported on Windows too)
        os.chown(tmp, 0, 0)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def add(user: str, path: Path | None = None) -> tuple[bool, bool, list[Path]]:
    """Put `user` on the list, the other lines kept as they are. Returns (added: it was not there,
    created: the file was not there, the folders made above it, outermost first)."""
    path = path or FILE
    made = [p for p in reversed(path.parents) if not p.exists()]
    path.parent.mkdir(parents=True, exist_ok=True)
    for folder in made:
        os.chmod(folder, 0o755)
    try:
        text = path.read_text(encoding="utf-8")
        created = False
    except FileNotFoundError:
        text, created = "", True
    lines = text.splitlines()
    if user in (s.strip() for s in lines):
        return False, False, made
    _write(path, [*lines, user])
    return True, created, made


def remove(user: str, path: Path | None = None, created: bool = False) -> bool:
    """Take `user`'s line(s) off, the others kept; the file goes too when install made it and nothing
    is left in it. True when a line was taken off."""
    path = path or FILE
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return False
    kept = [line for line in lines if line.strip() != user]
    if len(kept) == len(lines):
        return False
    if created and not any(line.strip() for line in kept):
        path.unlink()
    else:
        _write(path, kept)
    return True


def undo(item: dict) -> bool:
    """Undo install's item: the user's line off, the file when install made it and nothing is left, then the
    folders it made, each only when empty. True when a line was taken off."""
    path = Path(item["path"])
    gone = remove(item["user"], path, bool(item.get("created")))
    for folder in reversed(item.get("folders", [])):  # innermost first
        try:
            Path(folder).rmdir()
        except OSError:  # not empty (someone else's file), or gone already
            break
    return gone


def doctor_line(names: list[str] | None, udp: bool, path: Path | None = None) -> tuple[str, str, str]:
    """doctor's one line: (status, text, fix). Who is on the list, and whether the session manager runs
    with --udp, which pre-start needs."""
    path = path or FILE
    if names is None:
        return INFO, f"pre-start: {path} can't be read here", f"sudo cat {path}"
    if not names:
        return INFO, NOBODY + (" (the session manager runs with --udp)" if udp else ""), \
            f"{TOOL} install --enable-prestart (it adds you)"
    who = ", ".join(names)
    if udp:
        return OK, (f"pre-start: {who} (the session manager runs with --udp: their shadow servers serve QUIC "
                    "from the first connect)"), ""
    # what a plain install leaves: on the list, and RDP's own UDP off. Nothing is wrong with it, so no warning
    return INFO, (f"pre-start: {who}, once RDP's own UDP is on (the session manager runs without --udp). Until then "
                  "the first connection starts the server, over TCP"), f"{TOOL} install --enable-udp (if you want it)"

NOT_UP = ("Your server hasn't answered yet, so the link may not work at once. To see why:", f"{TOOL} doctor")


def desktop_runs(uid: int) -> bool:
    """A desktop of this user runs, as the session manager looks for one (its has_process: name and real uid)."""
    for status in PROC.glob("[0-9]*/status"):
        try:
            text = status.read_text(encoding="utf-8", errors="replace")
        except OSError:  # it ended meanwhile
            continue
        name = re.search(r"^Name:\t(.*)$", text, re.M)
        real = re.search(r"^Uid:\t(\d+)", text, re.M)
        if name and name[1] in DESKTOPS and real and int(real[1]) == uid:
            return True
    return False


def missing_setting(names: list[str] | None, udp: bool, udp_off: bool, user: str) -> tuple[str, str] | None:
    """What install left out that the first connection of all needs to be a browser's (prestart_due in sesman.c:
    --udp, and the user on the list): (why, the one command that adds it), None when nothing is missing."""
    listed_ = names is None or user in names
    if udp and listed_:
        return None
    if udp:
        why = f"You are not on the session manager's pre-start list. {TCP_FIRST}"
    elif udp_off:
        why = f"UDP was turned off with --disable-udp. {TCP_FIRST}"
    else:
        why = f"RDP's own UDP is off, and the session manager needs it to start your server ahead of time. {TCP_FIRST}"
    options = ([] if udp else ["--enable-udp"]) + ([] if listed_ else ["--enable-prestart"])
    return f"{why} To have it work from the first one:", f"{TOOL} install {' '.join(options)}"


def missing_desktop(headless: bool, made: bool, install: list[str] | None = None) -> tuple[str, str]:
    """No desktop of the user runs, so the session manager starts nothing ahead of time (the product owner's words,
    2026-12-22). headless: in the group whose desktop the first connection starts. made: the link is there already.
    install: how to get a first desktop, when none is installed (desktop.to_install)."""
    if headless and install:
        after = "connect once with the app; after it, the link works." if made else \
            "connect once with the app and run link again."
        return "\n  ".join(["No desktop is installed on this computer, so your first connection can't start one. "
                            "Install one:", *install]) + f"\nThen {after}", "" if made else f"{TOOL} link"
    none = "No desktop of yours is running on this computer"
    if headless:
        text = f"{none}: your first connection starts it, and that one has to come over TCP. "
        text += "After it, the link works." if made else "Connect once, then run link again."
    else:
        text = f"{none}. Log in to it once, then " + ("the link works." if made else "run link again.")
    return text, "" if made else f"{TOOL} link"
