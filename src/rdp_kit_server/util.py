"""Small helpers: commands, ports, folders, administrator rights."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from rdp_kit_server.record import MARKER


class Stop(Exception):
    """Install or uninstall cannot go on: the message says why and what to do."""
    code = 2  # the exit code


def say(line: str = "") -> None:
    print(line, flush=True)


# where the system's own tools live (modinfo, modprobe, groupadd, usermod, ufw, firewall-cmd,
# selinuxenabled…): on Debian and Ubuntu a user's PATH has none of these folders, so a check run as
# the user (install --dry-run, doctor) would not find them and take an installed module for a
# missing one (the product owner's live check of 20261202.1, 2026-12-02)
SBIN = ("/usr/local/sbin", "/usr/sbin", "/sbin")


def which(name: str) -> str | None:
    """A program's path: on PATH, or else in the system's sbin folders (Unix)."""
    found = shutil.which(name)
    if found or os.sep in name or sys.platform == "win32":
        return found
    return shutil.which(name, path=os.pathsep.join(SBIN))


def run(cmd: list[str], check: bool = True, timeout: float | None = 120,
        quiet: bool = False, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """A command, its output as text (UTF-8 whatever the system's code page). A bare name is
    looked up on PATH, then in the sbin folders (which). env: variables set on top of ours."""
    env = {**os.environ, "PYTHONUTF8": "1", **(env or {})}
    cmd = [which(cmd[0]) or cmd[0], *cmd[1:]] if cmd else cmd
    try:
        done = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace",
                              timeout=timeout, env=env)
    except FileNotFoundError as e:
        if check:
            raise Stop(f"{cmd[0]} is not on this computer") from e
        return subprocess.CompletedProcess(cmd, 127, "", str(e))
    except subprocess.TimeoutExpired as e:
        if check:
            raise Stop(f"{' '.join(cmd)} did not finish in {timeout} s") from e
        return subprocess.CompletedProcess(cmd, 124, "", "timeout")
    if check and done.returncode != 0:
        out = (done.stdout + done.stderr).strip()
        raise Stop(f"{' '.join(cmd)} failed ({done.returncode}){': ' + out if out else ''}")
    if not quiet and check:
        out = (done.stdout + done.stderr).strip()
        if out:
            for line in out.splitlines():
                say(f"   {line}")
    return done


def listens(port: int, host: str = "127.0.0.1", timeout: float = 1.0) -> bool:
    """Something accepts TCP connections on host:port; host may be several addresses joined by
    commas (listen.Listen.probe_host): any one that answers."""
    for one in host.split(","):
        try:
            with socket.create_connection((one, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def wait_listens(port: int, seconds: float, host: str = "127.0.0.1") -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if listens(port, host):
            return True
        time.sleep(0.5)
    return listens(port, host)


NEW = ".rdp-kit-server-new"


def write_whole(path: Path, data: bytes) -> None:
    """path with this content, or as it was: never half a file, on a full disk or at a power cut."""
    fresh = path.with_name(path.name + NEW)
    try:
        with fresh.open("wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if sys.platform != "win32":
            os.chmod(fresh, 0o644)
        os.replace(fresh, path)
    except BaseException:
        fresh.unlink(missing_ok=True)
        raise


def copy_beside(source: Path, target: Path) -> Path:
    """The server's folder copied beside target, with install's marker in it: what takes room and time,
    done while the old server still runs. Nothing is left of a copy that fails (a full disk)."""
    if target.exists() and not (target / MARKER).exists():
        raise Stop(f"{target} is there and rdp-kit-server did not put it there")
    fresh = target.with_name(target.name + NEW)
    if fresh.exists():
        shutil.rmtree(fresh)
    try:
        copy_plain(source, fresh)
        (fresh / MARKER).write_text("installed by rdp-kit-server; its uninstall removes this folder\n",
                                    encoding="utf-8")
    except BaseException:
        shutil.rmtree(fresh, ignore_errors=True)
        raise
    return fresh


def copy_server(source: Path, target: Path) -> None:
    """The server's folder copied to target (replacing it if install made it)."""
    put_in_place(copy_beside(source, target), target)


def put_in_place(fresh: Path, target: Path) -> None:
    if target.exists():
        remove_tree(target)
    os.replace(fresh, target)


def copy_plain(source: Path, target: Path) -> None:
    """source's files copied to a new folder target: their contents and modes only, no owners,
    times or extended attributes. shutil.copytree copies every extended attribute (copystat,
    on each file and folder), and run as root that includes security.selinux: the server kept
    the uv cache's label (cache_home_t) in /opt, and systemd may not run a file labelled for a
    home folder ("Failed at step EXEC ...: Permission denied"). New files take the label
    their folder gives them instead, and linux.relabel then sets the policy's own."""
    folders = []
    for root, dirs, files in os.walk(source, followlinks=True):  # copytree followed them too
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        here = Path(root)
        there = target / here.relative_to(source)
        there.mkdir(parents=here == source)
        folders.append((here, there))
        for name in files:
            shutil.copy(here / name, there / name)  # copyfile + copymode: no xattrs
    for here, there in reversed(folders):  # a read-only folder's mode only once it is filled
        shutil.copymode(here, there)


# Windows refuses to rename or delete a folder while a file in it is open (ERROR_ACCESS_DENIED):
# a server process still exiting, or a virus scanner reading the files install copied a moment
# ago. Those handles close by themselves, so such a step is tried again for a while; any other
# error, or one that outlasts this, is raised as it is.
FREE_SECONDS = 30.0


def when_free(step, seconds: float = FREE_SECONDS):
    """step(), tried again while Windows says a file in it is in use (PermissionError)."""
    end = time.monotonic() + seconds
    while True:
        try:
            return step()
        except PermissionError:
            if sys.platform != "win32" or time.monotonic() >= end:
                raise
            time.sleep(0.5)


def replace(source: Path, target: Path) -> None:
    """os.replace, once nothing holds a file in it open (when_free)."""
    when_free(lambda: os.replace(source, target))


def remove_tree(path: Path) -> bool:
    """A folder install made (it holds the marker); anything else is left alone. The marker goes last: what
    a cut off command left of it is still known as ours, and the next one can clear it away."""
    if not path.exists():
        return False
    if not (path / MARKER).exists():
        say(f"   kept {path}: it has no {MARKER}, so rdp-kit-server did not make it")
        return False

    def clear() -> None:
        if not path.exists():
            return
        for entry in [] if path.is_symlink() else list(path.iterdir()):
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry)
            elif entry.name != MARKER:
                entry.unlink()
        shutil.rmtree(path)

    when_free(clear)
    return True


def is_admin() -> bool:
    if sys.platform == "win32":
        import ctypes
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except OSError:
            return False
    return os.geteuid() == 0


def self_command(args: list[str]) -> list[str]:
    """This same program, run again: the same Python, the same package. -B: run as administrator, it
    must not write bytecode into the user's own tool folder, files of root's that the user can't replace"""
    return [sys.executable, "-I", "-B", "-X", "utf8", "-m", "rdp_kit_server", *args]


def run_as_admin(args: list[str], why: list[str]) -> int:
    """Run `rdp-kit-server <args>` with administrator rights, once, after saying why."""
    say("rdp-kit-server needs administrator rights once, to: " + "; ".join(why) + ".")
    if sys.platform == "win32":
        say("Windows asks for them now (User Account Control).")
        return _windows_runas(args)
    sudo = shutil.which("sudo")
    if not sudo:
        raise Stop("sudo is not on this computer: run this command as root")
    say("sudo asks for your password now.")
    say()
    return subprocess.call([sudo, "--", *self_command(args)])


def _windows_runas(args: list[str]) -> int:
    """The same command in an elevated process; its output comes back through a file."""
    import ctypes
    import tempfile
    from ctypes import wintypes

    log = Path(tempfile.mkdtemp(prefix="rdp-kit-server-")) / "elevated.log"
    log.write_text("", encoding="utf-8")
    cmd = self_command([*args, "--log-to", str(log)])

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong),
                    ("hwnd", wintypes.HWND), ("lpVerb", wintypes.LPCWSTR),
                    ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                    ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int),
                    ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
                    ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                    ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE),
                    ("hProcess", wintypes.HANDLE)]

    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
    info.lpVerb = "runas"
    info.lpFile = cmd[0]
    info.lpParameters = subprocess.list2cmdline(cmd[1:])
    info.nShow = 0  # SW_HIDE: its output comes here
    shell32 = ctypes.windll.shell32
    kernel32 = ctypes.windll.kernel32
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFOW)]
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        if ctypes.GetLastError() == 1223:  # ERROR_CANCELLED
            raise Stop("administrator rights were not given (User Account Control said no)")
        raise Stop(f"could not start an elevated process: {ctypes.FormatError()}")
    seen = 0
    while True:
        finished = kernel32.WaitForSingleObject(info.hProcess, 300) == 0
        text = log.read_text(encoding="utf-8", errors="replace")
        if len(text) > seen:
            print(text[seen:], end="", flush=True)
            seen = len(text)
        if finished:
            break
    code = wintypes.DWORD()
    kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
    kernel32.CloseHandle(info.hProcess)
    shutil.rmtree(log.parent, ignore_errors=True)
    return code.value
