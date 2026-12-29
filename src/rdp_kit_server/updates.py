"""Is there a newer version? Asked only when somebody asks, or turned the looking on.

One look is one request: the public list of this program's releases on GitHub, read over https. It
carries nothing about the person or the computer (the User-Agent is this program's name, without
its version); GitHub sees the internet address, as with any page. Nobody is asked anything while
the switch is off and no button is pressed: this module does nothing when it is imported.

What the list says is somebody else's text: a version counts only when it is a number of ours
(20261229.10: the date, then the number that day, compared as numbers) and newer than this one, a
release counts only when it carries a file for this system, and a line that is shown has lost
everything but its words.

Standard library only, and no Tk. rdp-kit-client and rdp-kit-server have the same file, but for
the two names below.
"""

from __future__ import annotations

import json
import os
import platform
import re
import sys
import sysconfig
import time
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

NAME = "rdp-kit-server"
OWNER = "congzhangzh"
CARRIED = Path(__file__).with_name("server")  # what a wheel for one system carries, and the plain one doesn't

RELEASES = f"https://api.github.com/repos/{OWNER}/{NAME}/releases?per_page=30"
PAGE = f"https://github.com/{OWNER}/{NAME}/releases"
TIMEOUT = 10.0  # seconds a connection may be silent
LONGEST = 30.0  # seconds one answer may take in all
MOST = 8 << 20  # bytes: a list of 30 releases is about 0.4 MB
NUMBER = re.compile(r"(\d{8})\.(\d{1,6})", re.ASCII)


class Failed(Exception):
    """No answer, or none that can be used: the message says which, in plain words."""


@dataclass(frozen=True)
class Newer:
    version: str
    what: str = ""  # one line of what is new
    security: bool = False  # it, or a release between, repairs a security hole
    file: str = ""  # its file for this system
    sha256: str = ""  # that file's, as GitHub gives it


def key(version: str) -> tuple[int, int] | None:
    """20261229.10 -> (20261229, 10); None for anything that is no release of ours."""
    m = NUMBER.fullmatch(version or "")
    return (int(m[1]), int(m[2])) if m else None


def at_least(version: str) -> tuple[int, int]:
    """The release this version counts as, so nothing older is ever offered to it: a build after or
    before a release (20261229.3.dev2) counts as that release; a source folder's 0.0.0 as none."""
    m = NUMBER.match(version or "")
    return (int(m[1]), int(m[2])) if m else (0, 0)


# --- the one request ------------------------------------------------------------------------


def _opener() -> urllib.request.OpenerDirector:
    """https and nothing else: no http, no file, and no redirect to another place."""
    opener = urllib.request.OpenerDirector()
    for handler in (urllib.request.ProxyHandler(), urllib.request.HTTPSHandler(),
                    urllib.request.HTTPErrorProcessor(), urllib.request.HTTPDefaultErrorHandler(),
                    urllib.request.UnknownHandler()):
        opener.add_handler(handler)
    opener.addheaders = [("User-Agent", NAME)]
    return opener


def fetch(url: str, accept: str = "application/json"):
    """The JSON at url; Failed with the reason for everything else."""
    host = url.split("/")[2]
    try:
        request = urllib.request.Request(url, headers={"Accept": accept})
        end = time.monotonic() + LONGEST
        with _opener().open(request, timeout=TIMEOUT) as reply:
            data = bytearray()
            while piece := reply.read(1 << 16):
                data += piece
                if len(data) > MOST:
                    raise Failed(f"{host} sent far more than a list of releases")
                if time.monotonic() > end:
                    raise Failed(f"{host} is too slow now")
            missing = getattr(reply, "length", 0)
        if missing:  # http.client gives a short answer without a word
            raise Failed(f"the answer of {host} was cut off")
        return json.loads(data.decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise Failed(f"{host} answered {e.code}"
                     + (": it was asked too often from this address, try again in an hour"
                        if e.code in (403, 429) else "")) from e
    except urllib.error.URLError as e:
        raise Failed(f"no answer from {host}: {plain(str(e.reason))}") from e
    except (OSError, ValueError, RecursionError) as e:  # a closed connection, no JSON
        raise Failed(f"no answer from {host} that can be read: {plain(str(e))}") from e
    except Exception as e:  # http.client's own (a broken answer): still only "no answer"
        if isinstance(e, Failed):
            raise
        raise Failed(f"no answer from {host} that can be read") from e


# --- what it says ---------------------------------------------------------------------------


def plain(text: str, most: int = 200) -> str:
    """One line of words: no Markdown, no control character (a terminal obeys those), no
    character that turns the writing direction around, not longer than most."""
    text = re.sub(r"<!--.*?(-->|$)", "", text[:2000], flags=re.S)  # cut first: a long row of [ takes seconds
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text).replace("**", "").replace("`", "")
    text = " ".join("".join(" " if c.isspace() else c for c in text
                            if c.isspace() or unicodedata.category(c)[0] != "C").split())
    return text if len(text) <= most else text[:most - 1].rsplit(" ", 1)[0] + "…"


def bullets(body: str) -> list[str]:
    """The points of a release's notes, each on one line."""
    found: list[str] = []
    for line in body.splitlines():
        if line.startswith(("- ", "* ")):
            found.append(line[2:])
        elif line.startswith("  ") and found:
            found[-1] += " " + line.strip()
    return found


def is_security(bullet: str) -> bool:
    """A security repair, as our release notes name one: the point begins with the word."""
    return re.match(r"[*\s]*Security\b", bullet) is not None


def fits(name: str) -> int:
    """How well a file of a release fits this system: 2 made for it, 1 the plain one without the
    program it carries (only where this copy is a plain one too), 0 not at all."""
    prefix = f"{NAME.replace('-', '_')}-"
    if not (name.startswith(prefix) and name.endswith(".whl")):
        return 0
    tag = name[:-4].rsplit("-", 1)[-1]
    if tag == "any":
        return 0 if CARRIED.is_dir() else 1
    here = sysconfig.get_platform().replace("-", "_").replace(".", "_")
    if sys.platform == "win32":
        return 2 if tag == here else 0
    if sys.platform == "darwin":
        m, ours = re.fullmatch(r"macosx_(\d+)_(\d+)_(\w+)", tag), platform.mac_ver()[0].split(".")
        return 2 if m and m[3] in (platform.machine(), "universal2") and ours[0].isdigit() \
            and int(ours[0]) >= int(m[1]) else 0
    m, (kind, libc) = re.fullmatch(r"manylinux_(\d+)_(\d+)_(\w+)", tag), platform.libc_ver()
    have = re.match(r"(\d+)\.(\d+)", libc)
    return 2 if m and kind == "glibc" and have and here == f"linux_{m[3]}" \
        and (int(have[1]), int(have[2])) >= (int(m[1]), int(m[2])) else 0


def _file(release: dict) -> tuple[str, str] | None:
    """(name, SHA-256) of the release's file for this system."""
    best = max((a for a in release.get("assets") or [] if fits(str(a.get("name", "")))),
               key=lambda a: fits(a["name"]), default=None)
    if best is None:
        return None
    m = re.fullmatch(r"sha256:([0-9a-f]{64})", str(best.get("digest") or ""))
    return best["name"], m[1] if m else ""


def newest(releases, have: str) -> Newer | None:
    """The newest release with a file for this system, when it is newer than have."""
    if not isinstance(releases, list):
        raise Failed("the answer is no list of releases")
    mine, best, repairs, notes = at_least(have), None, None, ""
    try:
        for release in releases:
            number = key(release["tag_name"])
            if not number or number <= mine or release.get("draft") or release.get("prerelease"):
                continue
            file = _file(release)
            if not file:
                continue
            points = bullets(release.get("body") or "")
            repair = next((p for p in points if is_security(p)), None)
            if repair and (repairs is None or number > repairs[0]):
                repairs = number, repair
            if best is None or number > best[0]:
                best, notes = (number, release["tag_name"], file), points[0] if points else ""
    except (AttributeError, KeyError, TypeError) as e:
        raise Failed("the answer is no list of releases") from e
    if best is None:
        return None
    return Newer(best[1], plain(repairs[1] if repairs else notes), repairs is not None, *best[2])


def look(have: str) -> Newer | None:
    """One look, one request: the newer version, None when have is the newest one. Failed says
    why there is no answer."""
    return newest(fetch(RELEASES, "application/vnd.github+json"), have)


# --- how this copy was installed ----------------------------------------------------------------

TOOL, UVX, OTHER = "uv tool install", "uvx", "another way"


def way() -> tuple[str, str]:
    """(how this copy came here, the command that brings the newest version the same way; "" when
    only the place it came from can: a distribution, a source folder)."""
    prefix = Path(sys.prefix)
    try:
        here = metadata.distribution(NAME)
        source = here.read_text("direct_url.json")  # a folder, a file or a git address, not the public list
        installer = (here.read_text("INSTALLER") or "").strip()
    except metadata.PackageNotFoundError:
        return OTHER, ""
    if source:
        return OTHER, ""
    if (prefix / "uv-receipt.toml").is_file():
        return TOOL, f"uv tool install {NAME}@latest"
    if any(part.startswith("archive-v") for part in prefix.parts):
        return UVX, f"uvx {NAME}@latest"
    if (prefix / "pipx_metadata.json").is_file():
        return OTHER, f"pipx upgrade {NAME}"
    if installer == "pip":
        python = f'"{sys.executable}"' if " " in sys.executable else sys.executable
        return OTHER, f"{'& ' if python[0] == chr(34) and os.name == 'nt' else ''}{python} -m pip install " \
                      f"--upgrade {NAME}"
    if installer == "uv":
        return OTHER, f"uv pip install --upgrade {NAME}"
    return OTHER, ""


# --- the terminal ---------------------------------------------------------------------------


def said(newer: Newer, have: str) -> str:
    """The line at a terminal: what is here, and what is new in it."""
    return (f"Version {newer.version} is here{', with a security repair' if newer.security else ''} "
            f"(you have {have})." + (f"\nWhat is new: {newer.what}" if newer.what else ""))


def how(command: str) -> str:
    return f"To update: {command}" if command else f"To update, get it where you got this copy, or from {PAGE}"


def check(have: str) -> tuple[int, str]:
    """update --check: one look, nothing changed. 0 with an answer, newer or not; 1 without one."""
    try:
        newer = look(have)
    except Failed as e:
        return 1, f"Can't tell if there is a newer version: {e}."
    if newer:
        return 0, f"{said(newer, have)}\n{how(way()[1])}"
    if not key(have):
        return 0, f"This copy ({have}) is no release of ours, and there is no newer one for this system."
    return 0, f"You have the newest version for this system ({have})."
