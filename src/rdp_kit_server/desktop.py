"""Linux: `rdp-kit-server desktop gnome|plasma|sway|soul`, the desktop of the next session the session
manager starts for you (C6 of the product owner's "the tools do it": no mkdir/echo by hand).

The session manager (FreeRDP release-20261201.1, sesman.c desktop_parse) reads the first word of
~/.config/freerdp/sesman/desktop, as the user, when it starts a NEW session: `gnome`, `plasma`
(`kde` means the same; one name here), `sway` or `soul`; no file means GNOME. A desktop the user is
already running is shared as it is; Soul starts beside it. It needs Mutter 45, KWin 6.8 or sway 1.12 or newer.
The file is the user's own setting, written as the user. A first install on KDE Plasma or sway writes
it when there is none (the product owner, 2026-12-22), with a note beside the user's state: uninstall
removes the choice only with that note, and only while it still says what install wrote.
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from rdp_kit_server import TOOL
from rdp_kit_server.checks import INFO, Check
from rdp_kit_server.util import run

CHOICE = Path(".config") / "freerdp" / "sesman" / "desktop"
WORDS = ("gnome", "plasma", "sway", "soul")
SESSIONS = tuple(Path(base) / kind for base in ("/usr/share", "/usr/local/share")
                 for kind in ("wayland-sessions", "xsessions"))
BY_INSTALL = WORDS[:3]  # Soul is never chosen for a user: only by the word
NAMES = {"gnome": "GNOME", "plasma": "KDE Plasma", "sway": "sway", "soul": "Soul"}
SOUL = Path(".local") / "bin" / "soul"  # in the user's home, where the session manager starts it
# the program, how it says its version, the oldest that works, what it is called there
NEEDS = {
    "gnome": ("gnome-shell", r"GNOME Shell (\d+)(?:\.(\d+))?", (45, 0), "GNOME 45"),
    "plasma": ("kwin_wayland", r"kwin(?:_wayland)? (\d+)\.(\d+)", (6, 8), "KWin 6.8"),
    "sway": ("sway", r"sway version (\d+)\.(\d+)", (1, 12), "sway 1.12"),
    "soul": ("soul", "", (0, 0), "Soul"),
}


def path(home: Path) -> Path:
    return home / CHOICE


def chosen(home: Path) -> str | None:
    """The first word of the file, as the session manager reads it (kde → plasma); None without one."""
    try:
        words = path(home).read_text(encoding="utf-8", errors="replace").split()
    except OSError:
        return None
    if not words:
        return None
    word = words[0].lower()
    return "plasma" if word == "kde" else word


def choose(home: Path, word: str) -> Path:
    target = path(home)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(word + "\n", encoding="utf-8")
    return target


def note(home: Path) -> Path:
    """What install wrote into the choice, for uninstall; gone once the user chooses."""
    from rdp_kit_server import record

    return record.user_dir() / "desktop-by-install"


def none_installed() -> bool:
    """No desktop at all on this computer: no session a login screen could offer (a server without a desktop)."""
    return not any(any(folder.glob("*.desktop")) for folder in SESSIONS)


def running() -> str | None:
    """The desktop of this login (XDG_CURRENT_DESKTOP) as one of WORDS, None for any other or none."""
    names = os.environ.get("XDG_CURRENT_DESKTOP", "").upper().split(":")
    for key, word in (("GNOME", "gnome"), ("KDE", "plasma"), ("SWAY", "sway")):
        if any(key in name for name in names):
            return word
    return None


def installed_ready() -> tuple[str | None, str | None]:
    """For an install with no desktop in the login (e.g. over ssh): which desktop a new session should
    start, chosen GNOME first, then KDE Plasma, then sway -- the first one installed and new enough.
    Returns (word, None) when one is found; (None, word) when the only ones installed are all too old
    (word is the first such, for the version message); (None, None) when none is installed."""
    too_old = None
    for word in BY_INSTALL:
        have = version_of(word)
        if have is None:
            continue
        if have >= NEEDS[word][2]:
            return word, None
        if too_old is None:
            too_old = word
    return None, too_old


def _gnome_default_works() -> bool:
    """GNOME is the session manager's default (no file). For keeping an update unchanged it counts as present
    when gnome-shell is installed and NOT known to be too old -- a version that can't be read (a timeout, a
    changed output) still means GNOME is there, so an update must not replace it (freerdp-rev-g16, 2026-12-24)."""
    if not shutil.which(NEEDS["gnome"][0]):
        return False
    have = version_of("gnome")
    return have is None or have >= NEEDS["gnome"][2]


def new_session_desktop(home: Path, update_keeps: bool) -> tuple[str | None, str | None, str | None]:
    """ONE decision for a session-manager install, so the choice file written and the words shown can't
    drift apart. Returns (write, name, too_old):
      write   -- the desktop to write to the choice file now (plasma|sway), or None to write nothing (the
                 GNOME default, a choice already made, or nothing that can start);
      name    -- the desktop a new session will actually start (gnome|plasma|sway), or None when none can;
      too_old -- the installed desktop too old to start, when that is why name is None.
    update_keeps: this is an update that already gives the user working sessions, so keep them -- but only
    when the GNOME default is really installed; when it is not, the user gets no desktop today, so the
    installed one is written even on an update (freerdp-rev-g16 + the product owner, 2026-12-24)."""
    if path(home).exists():  # a choice file is there (even empty or hand-edited): leave it, write nothing new
        now = chosen(home)
        return None, (now if now in WORDS else None), None
    if update_keeps and _gnome_default_works():  # already has working sessions and the default works: unchanged
        return None, "gnome", None
    word = running()  # the desktop a new session gets: this login's own when it is new enough
    if word in ("plasma", "sway"):
        have = version_of(word)
        if have and have >= NEEDS[word][2]:
            return word, word, None
        return None, None, None  # logged in to a known desktop too old: the install stops elsewhere, write nothing
    if word == "gnome":
        return None, "gnome", None
    best, too_old = installed_ready()  # no desktop the three words name in this login (e.g. over ssh): by what is installed
    if best is None:
        return None, None, too_old
    if best == "gnome":  # the default: no file needed
        return None, "gnome", None
    return best, best, too_old


def choose_by_install(home: Path, word: str) -> Path:
    target = choose(home, word)
    mark = note(home)
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.write_text(word + "\n", encoding="utf-8")
    return target


def forget_note(home: Path) -> None:
    """The user chose: the file is theirs from now on, also when it says the same."""
    note(home).unlink(missing_ok=True)


def undo_install(home: Path) -> Path | None:
    """uninstall: the choice install made, removed when nobody changed it since; the path removed."""
    mark = note(home)
    try:
        wrote = mark.read_text(encoding="utf-8")
    except OSError:
        return None
    removed = None
    try:
        if path(home).read_text(encoding="utf-8", errors="replace") == wrote:
            path(home).unlink()
            removed = path(home)
    except OSError:
        pass
    mark.unlink(missing_ok=True)
    try:
        mark.parent.rmdir()
    except OSError:
        pass
    return removed


def install_command(word: str, tool: str) -> str:
    """The distribution's command for a desktop that isn't installed."""
    if word == "soul":
        return "uv tool install soul-desktop"
    if word == "sway":
        return {"apt": "sudo apt install sway", "dnf": "sudo dnf install sway",
                "zypper": "sudo zypper install sway", "pacman": "sudo pacman -S sway"}.get(
            tool, "install sway from your distribution")
    if word == "plasma":
        return {"apt": "sudo apt install kde-plasma-desktop", "dnf": "sudo dnf install @kde-desktop",
                "zypper": "sudo zypper install -t pattern kde_plasma", "pacman": "sudo pacman -S plasma"}.get(
            tool, "install KDE Plasma from your distribution")
    return {"apt": "sudo apt install gnome-shell", "dnf": "sudo dnf install gnome-shell"}.get(
        tool, "install GNOME from your distribution")


def version_of(word: str) -> tuple[int, int] | None:
    """The installed version of the desktop's program, None when it isn't there (or says no version)."""
    if word == "soul":  # any version
        return (0, 0) if os.access(Path.home() / SOUL, os.X_OK) else None
    program, pattern, _, _ = NEEDS[word]
    if not shutil.which(program):
        return None
    out = run([program, "--version"], check=False, quiet=True, timeout=20)
    m = re.search(pattern, out.stdout + out.stderr)
    if not m:
        return None
    return int(m[1]), int(m[2] or 0)


def to_install(tool: str) -> list[str]:
    """The ways to a first desktop, for a computer that has none a session manager could start; [] when one is there."""
    if any(version_of(word) is not None for word in WORDS):
        return []
    return [f"Soul, a small one:  {install_command('soul', tool)}, then {TOOL} desktop soul",
            f"or GNOME:  {install_command('gnome', tool)}"]


def readiness(word: str, tool: str) -> Check | None:
    """What stops that desktop here, with the command; None when it's ready."""
    _, _, oldest, label = NEEDS[word]
    have = version_of(word)
    if have is None:
        return Check("desktop", INFO, f"{NAMES[word]} isn't installed here: a new session can't start it",
                     install_command(word, tool))
    if have < oldest:
        return Check("desktop", INFO, f"{NAMES[word]} here is {have[0]}.{have[1]}; a session needs {label} or newer",
                     "update it from your distribution (or choose another desktop)")
    return None


def doctor_checks(home: Path, tool: str) -> list[Check]:
    """doctor's lines where a session manager is installed: which desktop a new session gets (the
    product owner's words), and what stops it here, with the command."""
    now = chosen(home)
    word = now if now in WORDS else "gnome"
    text = f"Desktop for a new session: {NAMES[word]} (change it: {TOOL} desktop {'|'.join(WORDS)})"
    if now and now not in WORDS:
        text += f"; {path(home)} says {now!r}, which the session manager doesn't know"
    checks = [Check("desktop", INFO, text)]
    ready = readiness(word, tool)
    if ready:
        checks.append(ready)
    return checks
