"""Is there a newer version? Asked only when somebody asks, or turned the looking on. And the
part of an update that is the same for the app and the server: is it genuine, and uv's work.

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

import base64
import filecmp
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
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
    own = f"{NAME.replace('-', '_')}-{release['tag_name']}-"  # never an older file in a newer release
    best = max((a for a in release.get("assets") or [] if str(a.get("name", "")).startswith(own) and fits(a["name"])),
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
        if set(re.findall(r'\bname = "([^"]+)"', receipt(prefix).split("entrypoints")[0])) - {NAME}:
            return OTHER, f"uv tool upgrade {NAME}"  # with packages of the user's own beside it (--with)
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


# --- genuine? -------------------------------------------------------------------------------

PYPI = "https://pypi.org/simple/"
INDEX = f"{PYPI}{NAME}/"
PROVENANCE = f"https://pypi.org/integrity/{NAME}/"
WORKFLOW = "release.yml"


def genuine(newer: Newer, folder: Path) -> None:
    """Failed unless two places agree on the file, and a signature says who made it:
    - GitHub's SHA-256 of the file in our release is the SHA-256 PyPI has for the same name;
    - PyPI's provenance says that this very file, by name and SHA-256, was published by the workflow
      release.yml of our repository;
    - the signature under that is good, and the signer was that workflow (signed). Only on the kinds of computer
      in SIGNED_ON; on the others PyPI's word for it is all there is, and whoever asks for an update is told.
    What is signed is the name and the SHA-256, and uv refuses every byte that has not that SHA-256 (fetched). So
    this comes first, and a file that nobody of ours signed is never even downloaded."""
    if not newer.sha256:
        raise Failed(f"GitHub gives no SHA-256 for {newer.file}")
    listed = fetch(INDEX, "application/vnd.pypi.simple.v1+json")
    try:
        entry = next((f for f in listed["files"] if f["filename"] == newer.file), None)
        if entry is None:
            raise Failed(f"PyPI doesn't have {newer.file} (yet)")
        if entry.get("yanked"):
            raise Failed(f"version {newer.version} was withdrawn")
        if entry["hashes"].get("sha256") != newer.sha256:
            raise Failed(f"wrong checksum: GitHub and PyPI don't have the same {newer.file}")
        provenance = fetch(f"{PROVENANCE}{newer.version}/{newer.file}/provenance",
                           "application/vnd.pypi.integrity.v1+json")
        for bundle in provenance["attestation_bundles"]:
            by = bundle["publisher"]
            if (by.get("kind"), by.get("repository"), by.get("workflow")) != ("GitHub", f"{OWNER}/{NAME}", WORKFLOW):
                continue
            for one in bundle["attestations"]:
                about = json.loads(base64.b64decode(one["envelope"]["statement"], validate=True))["subject"]
                if any(s["name"] == newer.file and s["digest"]["sha256"] == newer.sha256 for s in about):
                    return signed(newer, provenance, folder) if signature_checked_here() else None
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError) as e:
        raise Failed("the answer of PyPI can't be read") from e
    raise Failed(f"wrong signature: nothing says that our own release made {newer.file}")


# --- its signature ----------------------------------------------------------------------------

# Where every package of signature_check.txt has a ready-made file (scripts/signature_pins.py asks). rfc3161-client
# has none for Windows on ARM and for RISC-V, cryptography none for a Mac with an Intel processor.
SIGNED_ON = ("linux-x86_64", "linux-aarch64", "macosx-arm64", "win-amd64")
UNSIGNED = "On this kind of computer the signature of a new version can't be checked, only its checksum."
CHECKER, CHECKER_PINS = (Path(__file__).with_name(f"signature_check.{kind}") for kind in ("py", "txt"))
CHECKER_PYTHONS = (3, 11), (3, 15)  # the first and the last one with files of every package
CHECK_SECONDS = 120.0
WITHOUT = f"uvx {NAME}@latest install"  # for a network that blocks Sigstore
# the user's settings for uv that count here: where things are and how to get through, not what is taken
UV_KEEPS = ("UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR", "UV_PYTHON_DOWNLOADS", "UV_SYSTEM_CERTS", "UV_NATIVE_TLS",
            "UV_HTTP_TIMEOUT")


def signature_checked_here() -> bool:
    """By the kind of computer alone, before anything is tried: a check that fails is never a reason to do
    without it."""
    return (f"macosx-{platform.machine()}" if sys.platform == "darwin" else sysconfig.get_platform()) in SIGNED_ON


def _checkers_python() -> str:
    """This Python; for one the packages have no files for, any other that uv finds or brings."""
    (first, last), here = CHECKER_PYTHONS, sys.version_info
    if first <= here[:2] <= last and here.releaselevel == "final" and sys.implementation.name == "cpython" \
            and not sysconfig.get_config_var("Py_GIL_DISABLED"):
        return _python()
    return f">={first[0]}.{first[1]},<{last[0]}.{last[1] + 1}"


def _cant(why: str) -> Failed:
    """No answer is no update; the way without this check is the person's to choose, so it is named. A signature
    that is wrong names none."""
    return Failed(f"the signature can't be checked: {why} (`{WITHOUT}` gets the new version without this check)")


def signed(newer: Newer, provenance: dict, folder: Path) -> None:
    """Failed unless signature_check.py says that the workflow release.yml of our repository signed this name
    and SHA-256. What it needs is Sigstore's own code, and not among what this program needs: uv gets it from PyPI
    the first time (about 14 MB, 50 on the disk; uv's cache keeps it), each file held against a SHA-256 that is in
    this package, and puts it into an environment that is gone again afterwards. No answer, or one that isn't
    understood, is a no."""
    room = folder / "checker"
    env = {k: v for k, v in os.environ.items()
           if k in UV_KEEPS or not k.upper().startswith(("UV_", "PYTHON", "PIP_", "VIRTUAL_ENV"))}
    python = room / "env" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    given = {"file": newer.file, "sha256": newer.sha256, "repository": f"{OWNER}/{NAME}", "workflow": WORKFLOW,
             "provenance": provenance}
    try:
        run_uv("venv", "--no-config", "--no-project", "--python", _checkers_python(), room / "env", env=env)
        run_uv("pip", "install", "--no-config", "--default-index", PYPI, "--require-hashes", "--no-build", "--no-deps",
               "--python", python, "-r", CHECKER_PINS, env=env)
        done = subprocess.run([str(python), "-I", "-B", str(CHECKER), str(room / "keys")], input=json.dumps(given),
                              capture_output=True, encoding="utf-8", errors="replace", timeout=CHECK_SECONDS, env=env,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as e:
        raise _cant(f"no answer in {CHECK_SECONDS:.0f} seconds") from e
    except (Failed, OSError) as e:
        raise _cant(plain(str(e))) from e
    finally:
        shutil.rmtree(room, ignore_errors=True)
    if done.returncode == 0 and done.stdout == f"signed {newer.sha256}\n":
        return
    word, _, why = done.stdout.partition(" ")
    if done.returncode == 0 and word == "refused":
        raise Failed(f"wrong signature: our own release did not sign {newer.file} ({plain(why)})")
    raise _cant(plain(why if done.returncode == 0 and word == "unknown" else
                      (done.stderr.strip().splitlines() or ["no answer that can be understood"])[-1]))


# --- uv does the work -------------------------------------------------------------------------

MODULE = NAME.replace("-", "_")
# starts for good only with this module: the one that does the work
START = f"import {MODULE}, {MODULE}.cli; print({NAME!r}, {MODULE}.__version__)"
COPY = ("--link-mode", "copy")  # links (a user's setting) would point into a folder that goes at the end


def uv() -> str | None:
    """The uv that is here: the one that started this, on PATH, or in its usual places. Never one
    in the current folder (Windows looks there first)."""
    home, name = Path.home(), "uv.exe" if os.name == "nt" else "uv"
    try:
        here = Path.cwd()
    except OSError:  # started in a folder that is gone since
        here = None
    for one in (os.environ.get("UV"), shutil.which("uv"), home / ".local" / "bin" / name,
                home / ".cargo" / "bin" / name, "/opt/homebrew/bin/uv", "/usr/local/bin/uv"):
        if one and Path(one).is_absolute() and Path(one).is_file() and Path(one).parent != here:
            return str(one)
    return None


def run_uv(*args, env: dict | None = None) -> str:
    """uv's output; Failed with its last words when it could not."""
    program = uv()
    if not program:
        raise Failed("uv is not found here")
    try:
        done = subprocess.run([program, *map(str, args)], stdin=subprocess.DEVNULL, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=900, env=env,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as e:
        raise Failed(f"uv did not run: {plain(str(e))}") from e
    if done.returncode:
        words = done.stderr
        if "Traceback (most" in words:  # not uv's: the program it started; what went wrong is the last line
            words = words.strip().splitlines()[-1]
        words = plain(re.sub("[├╰│─▶╵╷]+", " ", words), 2000)
        words = plain(re.split("× |error: ", words, maxsplit=1)[-1], 2000)
        first, *causes = words.split(" Caused by: ")  # the last one says why: No space left on device
        words = plain(first + (f": {causes[-1].rsplit(': ', 1)[-1]}" if causes else ""), 300).rstrip(".")
        raise Failed("wrong checksum: what was downloaded is not our file" if "Hash mismatch" in words
                     else f"uv could not do it: {words}")
    return done.stdout


def fetched(newer: Newer, folder: Path, cache: Path | None = None) -> None:
    """The file downloaded by uv, which refuses every byte that has not this SHA-256. (Without being
    told, uv doesn't look: it installs a file whose SHA-256 is not the one its index names, and it
    keeps a refused one in its cache. So it is told, and the first download has a cache of its own.)"""
    wanted = folder / "wanted.txt"
    wanted.write_text(f"{NAME}=={newer.version} --hash=sha256:{newer.sha256}\n", encoding="utf-8")
    target = folder / "file"
    shutil.rmtree(target, ignore_errors=True)
    run_uv("pip", "install", *(["--cache-dir", cache] if cache else ["--refresh-package", NAME]), "--no-deps",
           "--no-build", "--require-hashes", *COPY, "--target", target, "--python", _python(), "-r", wanted)


def _python() -> str:
    """This very Python, for uv: what is fetched for another one is of no use to this installation."""
    python = Path(sys.executable)
    return str(python.with_name("python.exe") if python.name.lower() == "pythonw.exe" else python)


def new_version(newer: Newer, folder: Path, *args) -> list[str]:
    """The command that runs the new version out of folder, without touching what is installed."""
    return ["tool", "run", "--offline", *COPY, "--python", _python(), "--cache-dir", str(folder / "cache"),
            "--from", f"{NAME}=={newer.version}", "python", "-I", "-B", "-X", "utf8", "-m", MODULE, *args]


def checked(folder: Path, place: Path) -> bool:
    """The package in place is the one fetched checked, file by file."""
    def files(root: Path) -> dict:
        return {p.relative_to(root).as_posix(): p for p in root.rglob("*")
                if p.is_file() and "__pycache__" not in p.parts}

    want, have = files(folder / "file" / MODULE), files(place)
    return bool(want) and want.keys() == have.keys() and all(
        filecmp.cmp(want[name], have[name], shallow=False) for name in want)


WHERE = f"import importlib.util as u; print(u.find_spec({MODULE!r}).submodule_search_locations[0])"


def get(newer: Newer, folder: Path) -> None:
    """The new version, checked, downloaded into folder and started once from there. Nothing that is
    installed has changed, whatever happens here."""
    genuine(newer, folder)
    fetched(newer, folder, folder / "cache")
    # online once more, for what it needs besides itself; before any of it runs, it is held against the
    # checked files (this python only says where they are)
    command = new_version(newer, folder)
    where = run_uv(*[a for a in command[:command.index("-m")] if a != "--offline"], "-c", WHERE).strip()
    if not checked(folder, Path(where)):
        raise Failed("wrong checksum: uv unpacked another file than the one that was checked")
    if f"{NAME} {newer.version}" not in run_uv(*command[:command.index("-m")], "-c", START).splitlines():
        raise Failed(f"version {newer.version} doesn't start here")


def receipt(prefix: Path, name: str = "uv-receipt.toml") -> str:
    try:
        return (prefix / name).read_text(encoding="utf-8")
    except OSError:
        return ""


def _starts(prefix: Path, version: str) -> bool:
    python = prefix / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    try:
        done = subprocess.run([str(python), "-I", "-c", START], stdin=subprocess.DEVNULL,
                              capture_output=True, encoding="utf-8", errors="replace", timeout=120,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0 and f"{NAME} {version}" in done.stdout.splitlines()


def _aside(prefix: Path) -> Path:
    """Where the old version of the tool in prefix waits: beside uv's folder of tools (a folder more in
    there makes uv's own commands complain), or in it when that is another disk."""
    above = prefix.parent.parent
    if above.stat().st_dev == prefix.parent.stat().st_dev and os.access(above, os.W_OK):
        return above / f".{prefix.name}-before"
    return prefix.parent / f"{prefix.name}-before"


RECEIPT, KEPT_RECEIPT = "uv-receipt.toml", "receipt.kept"  # another name: this is no tool of uv's


def _keep(prefix: Path, kept: Path) -> None:
    """prefix once more at kept. The big files as hard links: no room, no time, and uv removes a file
    before it writes a new one, so the old bytes stay. The small ones are copied."""
    shutil.rmtree(kept, ignore_errors=True)

    def copy(source: str, target: str) -> str:
        if os.path.getsize(source) > 1 << 16:
            try:
                os.link(source, target)
                return target
            except OSError:  # a file system without them
                pass
        return shutil.copy2(source, target)

    try:
        shutil.copytree(prefix, kept, symlinks=True, copy_function=copy)
        os.replace(kept / RECEIPT, kept / KEPT_RECEIPT)
    except (OSError, shutil.Error):
        shutil.rmtree(kept, ignore_errors=True)
        raise


def _back(prefix: Path, kept: Path, folder: Path, launchers: list[Path]) -> None:
    """The old version where it was: renames, which need no room and no network."""
    os.replace(kept / KEPT_RECEIPT, kept / RECEIPT)
    if prefix.exists():
        os.replace(prefix, folder / "failed" if folder.stat().st_dev == prefix.stat().st_dev else
                   prefix.with_name(f"{prefix.name}-failed"))
    os.replace(kept, prefix)
    shutil.rmtree(prefix.with_name(f"{prefix.name}-failed"), ignore_errors=True)
    for number, launcher in enumerate(launchers):  # what ~/.local/bin has: a link, a small program on Windows
        saved = folder / f"launcher{number}"
        if os.path.lexists(saved) and not launcher.exists():
            launcher.unlink(missing_ok=True)
            shutil.copy2(saved, launcher, follow_symlinks=False)


def settled(prefix: Path) -> None:
    """The new version runs here: the old one that waited beside it goes."""
    if (prefix / RECEIPT).is_file():
        kept = _aside(prefix)
        gone = kept.with_name(f"{kept.name}-gone")
        shutil.rmtree(gone, ignore_errors=True)
        try:
            os.replace(kept, gone)  # at once: half an old version must never be put back
        except OSError:
            return  # none waits
        shutil.rmtree(gone, ignore_errors=True)


def waits(prefix: Path) -> bool:
    return _aside(prefix).is_dir()


def put(newer: Newer, folder: Path, prefix: Path, have: str) -> None:
    """`uv tool install <name>@latest` for the installation in prefix, out of what get checked and
    with no network, so it can be no other file. The old one stays beside it until the new one has run
    (settled), and is put back when it doesn't start here."""
    text = receipt(prefix)
    env = os.environ | {"UV_TOOL_DIR": str(prefix.parent)}
    launchers = [Path(p) for p in re.findall(r'install-path = "([^"]+)"', text)]
    if launchers:
        env["UV_TOOL_BIN_DIR"] = str(launchers[0].parent)
    python = re.search(r'(?m)^python = "([^"]+)"', text)  # the Python the user chose for it
    kept = _aside(prefix)
    try:
        for number, launcher in enumerate(launchers):
            if os.path.lexists(launcher):
                shutil.copy2(launcher, folder / f"launcher{number}", follow_symlinks=False)
        _keep(prefix, kept)
    except (OSError, shutil.Error) as e:
        raise Failed(f"{plain(str(e))}. Version {have} is still here") from e
    try:
        run_uv("tool", "install", "--offline", *COPY, "--cache-dir", folder / "cache",
               *(["--python", python[1]] if python else []), f"{NAME}@latest", env=env)
        there = prefix / "Lib" if os.name == "nt" else next((prefix / "lib").glob("python*"), prefix)
        problem = "wrong checksum: another file was put in place" \
            if not checked(folder, there / "site-packages" / MODULE) else "" if _starts(prefix, newer.version) \
            else f"version {newer.version} doesn't start"
    except (Failed, OSError) as e:
        problem = str(e)
    if problem:
        undo(folder, prefix, have, problem)


def undo(folder: Path, prefix: Path, have: str, problem: str) -> None:
    """The old version back; always Failed, with what is there now."""
    kept = _aside(prefix)
    launchers = [Path(p) for p in re.findall(r'install-path = "([^"]+)"', receipt(kept, KEPT_RECEIPT))]
    try:
        _back(prefix, kept, folder, launchers)
    except OSError as e:
        problem += f"; {plain(str(e))}"
    if not _starts(prefix, have):
        raise Failed(f"{problem}. The old version doesn't start either; this repairs it: "
                     f"uv tool install --force {NAME}@latest")
    raise Failed(f"{problem}. Version {have} is still here")


def new_folder(base: Path) -> Path:
    """A folder of this update's own, for this user only; those of earlier ones go."""
    base.mkdir(parents=True, exist_ok=True)
    for old in base.glob("update-*"):
        try:
            if old.is_dir() and not old.is_symlink() and old.stat().st_mtime < time.time() - 3600:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass
    return Path(tempfile.mkdtemp(prefix="update-", dir=base))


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
