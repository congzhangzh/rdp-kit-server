"""What the shadow server's shared drives need on this Linux computer (doctor only).

FreeRDP's shadow server built WITH_SHADOW_DRIVE (g8's feature-shadow-drive, design v1) shows a
client's shared drives at ~/RemoteDrives/<name>: one FUSE 3 mount per drive, made by the server
itself as the session's user (never root, no allow_other) with libfuse3's fuse_session_mount,
which runs the setuid fusermount3 to mount; source "freerdp-shadow:<pid>", type
"fuse.freerdp-shadow". At its first client a server unmounts the mounts of servers that are
gone (fusermount3 -u -z) and removes the empty folders.
"""

from __future__ import annotations

import errno
import mmap
import os
import re
import shutil
import stat
from pathlib import Path

from rdp_kit_server.checks import FIX, INFO, OK, Check

DRIVES = "RemoteDrives"
SOURCE_PREFIX = "freerdp-shadow:"
FUSE_DEVICE = Path("/dev/fuse")
# the string the drive code reads (getenv), in the server's program only when it has the code
MARK = b"FREERDP_SHADOW_DRIVE"
LDCONFIG = ("/usr/sbin/ldconfig", "/sbin/ldconfig")


def has_drive(cli: Path) -> bool:
    """The server's program was built with the shared drives (the kit's is one static file)."""
    try:
        with open(cli, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
            return m.find(MARK) >= 0
    except (OSError, ValueError):  # missing, unreadable, or empty
        return False


def host_libraries(opt: Path) -> list[str]:
    """The libraries the server takes from this computer: MANIFEST's "from the host" list."""
    try:
        lines = (opt / "MANIFEST").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    found, inside = [], False
    for line in lines:
        if line.startswith("from the host"):
            inside = True
        elif inside and line.startswith("  ") and line.strip():
            found.append(line.strip())
        elif inside:
            break
    return found


def known_libraries() -> set[str] | None:
    """The sonames the dynamic linker finds (ldconfig -p), None when it can't be asked."""
    import subprocess
    for ldconfig in LDCONFIG:
        if os.path.exists(ldconfig):
            try:
                out = subprocess.run([ldconfig, "-p"], capture_output=True, encoding="utf-8",
                                     errors="replace", timeout=20).stdout
            except (OSError, subprocess.TimeoutExpired):
                return None
            return {line.split()[0] for line in out.splitlines()[1:] if line.strip()}
    return None


def distro() -> str:
    """apt, dnf, zypper or pacman: the package tool of this computer, "" when not known."""
    try:
        text = Path("/etc/os-release").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    ids = set()
    for line in text.splitlines():
        key, _, value = line.partition("=")
        if key in ("ID", "ID_LIKE"):
            ids.update(value.strip().strip('"').split())
    for tool, names in (("apt", {"debian", "ubuntu"}), ("dnf", {"fedora", "rhel", "centos"}),
                        ("zypper", {"suse", "opensuse"}), ("pacman", {"arch"})):
        if ids & names:
            return tool
    return ""


def install_fuse3(tool: str) -> str:
    """The command that installs fuse3 (fusermount3 and libfuse3): the package has that name on
    Debian, Ubuntu, Fedora, openSUSE and Arch alike."""
    return {"apt": "sudo apt install fuse3", "dnf": "sudo dnf install fuse3",
            "zypper": "sudo zypper install fuse3", "pacman": "sudo pacman -S fuse3"}.get(
        tool, "install the package fuse3 (it has fusermount3)")


def _unescape(field: str) -> str:
    """mountinfo writes space, tab, newline and backslash as \\ooo."""
    return re.sub(r"\\([0-3][0-7][0-7])", lambda m: chr(int(m[1], 8)), field)


def our_mounts(root: Path, mountinfo: str) -> list[tuple[str, str, int]]:
    """(mount point, source, pid) of each shadow server's drive mounted under root."""
    found = []
    prefix = str(root).rstrip("/") + "/"
    for line in mountinfo.splitlines():
        fields = line.split()
        if "-" not in fields[6:]:
            continue
        dash = fields.index("-", 6)
        if len(fields) < dash + 3:
            continue
        point, kind, source = _unescape(fields[4]), fields[dash + 1], _unescape(fields[dash + 2])
        if not point.startswith(prefix) or not (kind == "fuse" or kind.startswith("fuse.")):
            continue
        digits = source.removeprefix(SOURCE_PREFIX)
        if source == digits or not digits.isdigit() or digits.startswith("0"):
            continue
        found.append((point, source, int(digits)))
    return found


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError as e:
        return e.errno != errno.ESRCH
    return True


def _fuse_device() -> Check | None:
    try:
        st = FUSE_DEVICE.stat()
    except FileNotFoundError:
        return Check("drive", INFO, "no /dev/fuse: a client's shared drives can't be shown here "
                     "(optional)", "sudo modprobe fuse")
    except OSError as e:
        return Check("drive", INFO, f"/dev/fuse: {e.strerror}: no shared drives (optional)",
                     "ls -l /dev/fuse")
    if not stat.S_ISCHR(st.st_mode):
        return Check("drive", INFO, "/dev/fuse is not a device: no shared drives (optional)",
                     "ls -l /dev/fuse")
    usable = (st.st_mode & 0o006 == 0o006) if os.geteuid() == 0 else os.access(
        FUSE_DEVICE, os.R_OK | os.W_OK)
    if not usable:
        return Check("drive", INFO, "/dev/fuse is there, but the session's user may not open it: "
                     "no shared drives (optional)", "sudo chmod 0666 /dev/fuse (its usual mode, crw-rw-rw-)")
    return None


def _fusermount(tool: str) -> Check | None:
    found = shutil.which("fusermount3")
    if not found:
        return Check("drive", INFO, "no fusermount3: a client's shared drives can't be mounted "
                     "(optional)", install_fuse3(tool))
    try:
        st = os.stat(found)
    except OSError:
        return None
    if not (st.st_mode & stat.S_ISUID and st.st_uid == 0):
        return Check("drive", INFO, f"{found} is not setuid root: the session's user can't mount "
                     "the shared drives (optional)", f"sudo chown root {found} && sudo chmod u+s {found}")
    return None


def _library(opt: Path, tool: str) -> Check | None:
    wanted = [lib for lib in host_libraries(opt) if lib.startswith("libfuse3.so")]
    known = known_libraries() if wanted else None
    if known is None:
        return None
    missing = [lib for lib in wanted if lib not in known]
    if not missing:
        return None
    have = sorted(lib for lib in known if lib.startswith("libfuse3.so."))
    if not have:
        return Check("drive", FIX, f"the server needs {', '.join(missing)} from this computer, "
                     "which has no libfuse3: it can't start without it", install_fuse3(tool))
    # another major version (Debian 13 has libfuse3.so.4 only): no package brings the old one
    return Check("drive", FIX, f"the server needs {', '.join(missing)} from this computer, which has "
                 f"{', '.join(have)}: it can't start without it", "no package gives it here: this server "
                 "build has to carry libfuse3 itself; report it at "
                 "https://github.com/congzhangzh/rdp-kit-server/issues")


def checks(opt: Path, home: Path, mountinfo: str | None = None) -> list[Check]:
    """doctor's lines on the shared drives: what is missing, else one ok; info without them."""
    out = []
    root = home / DRIVES
    if mountinfo is None:
        try:
            mountinfo = Path("/proc/self/mountinfo").read_text(encoding="utf-8", errors="replace")
        except OSError:
            mountinfo = ""
    for point, source, pid in our_mounts(root, mountinfo):
        if not alive(pid):  # its server is gone: "Transport endpoint is not connected"
            out.append(Check("drive", FIX, f"{point} is a drive of a shadow server that is gone "
                             f"({source})", f"fusermount3 -u -z '{point}' (the server also does "
                             "this at its next client)"))
    if not has_drive(opt / "bin" / "freerdp-shadow-cli"):
        return out + [Check("drive", INFO, "this server can't show a client's shared drives "
                            "(built without them)")]
    tool = distro()
    # drives are optional (like the camera): what they lack is info and leaves doctor's exit code
    # alone; only a stale mount of ours (above) and a library the program can't start without are FIX
    problems = [c for c in (_fuse_device(), _fusermount(tool), _library(opt, tool)) if c]
    out += problems
    if not problems and not any(c.status == FIX for c in out):
        out.append(Check("drive", OK, f"a client's shared drives show in {root}"))
    return out
