"""doctor's lines on the shadow server's shared drives (FUSE 3 at ~/RemoteDrives/<name>)."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from rdp_kit_server import drive
from rdp_kit_server.checks import FIX, INFO, OK

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

MANIFEST = """FreeRDP's shadow server for Linux 20261201.1, x86_64, built 2026-12-01
build environment: AlmaLinux 9.9 (Chartreuse Bobcat), ldd (GNU libc) 2.34

from the host (readelf -d bin/freerdp-shadow-cli):
  libm.so.6
  libfuse3.so.3
  libsystemd.so.0
some other section:
  libnot-this.so.1
"""


def _server(tmp_path: Path, with_drive: bool, manifest: str = MANIFEST) -> Path:
    opt = tmp_path / "opt" / "freerdp-host"
    (opt / "bin").mkdir(parents=True)
    (opt / "bin" / "freerdp-shadow-cli").write_bytes(
        b"\x7fELF..." + (b"\0FREERDP_SHADOW_DRIVE\0" if with_drive else b"\0FREERDP_SHADOW_X\0"))
    (opt / "MANIFEST").write_text(manifest, encoding="utf-8")
    return opt


def test_drive_support_is_read_from_the_program(tmp_path):
    assert drive.has_drive(_server(tmp_path / "a", True) / "bin" / "freerdp-shadow-cli")
    assert not drive.has_drive(_server(tmp_path / "b", False) / "bin" / "freerdp-shadow-cli")
    (tmp_path / "empty").write_bytes(b"")
    assert not drive.has_drive(tmp_path / "empty")  # mmap refuses an empty file
    assert not drive.has_drive(tmp_path / "missing")


def test_host_libraries_are_manifests_from_the_host_list(tmp_path):
    opt = _server(tmp_path, True)
    assert drive.host_libraries(opt) == ["libm.so.6", "libfuse3.so.3", "libsystemd.so.0"]
    assert drive.host_libraries(tmp_path / "nowhere") == []


@pytest.mark.parametrize("release, tool", [
    ('ID=debian\nVERSION_ID="13"\n', "apt"),
    ("ID=ubuntu\nID_LIKE=debian\n", "apt"),
    ("ID=fedora\n", "dnf"),
    ('ID="almalinux"\nID_LIKE="rhel centos fedora"\n', "dnf"),
    ('ID="opensuse-tumbleweed"\nID_LIKE="opensuse suse"\n', "zypper"),
    ("ID=arch\n", "pacman"),
    ("ID=nixos\n", ""),
])
def test_the_package_tool_from_os_release(monkeypatch, tmp_path, release, tool):
    (tmp_path / "os-release").write_text(release, encoding="utf-8")
    real = drive.Path
    monkeypatch.setattr(drive, "Path", lambda p, *a: real(tmp_path / "os-release")
                        if p == "/etc/os-release" else real(p, *a))
    assert drive.distro() == tool


def test_fuse3_has_one_name_everywhere():
    assert drive.install_fuse3("apt") == "sudo apt install fuse3"
    assert drive.install_fuse3("dnf") == "sudo dnf install fuse3"
    assert drive.install_fuse3("") == "install the package fuse3 (it has fusermount3)"


HOME = Path("/home/alice")
MOUNTINFO = "\n".join([
    # ours: optional fields (shared:N) before the dash; a space in the name as \040
    r"101 29 0:60 / /home/alice/RemoteDrives/My\040Disk rw,nosuid,nodev,relatime shared:55 - "
    r"fuse.freerdp-shadow freerdp-shadow:4242 rw,user_id=1000,group_id=1000",
    "102 29 0:61 / /home/alice/RemoteDrives/C rw,nosuid,nodev - fuse.freerdp-shadow freerdp-shadow:77 rw",
    # not ours: another FUSE file system, ours outside ~/RemoteDrives, a pid 0, a folder that only
    # starts with the name
    "103 29 0:62 / /home/alice/RemoteDrives/box rw - fuse.sshfs alice@192.0.2.1:/ rw",
    "104 29 0:63 / /home/alice/elsewhere rw - fuse.freerdp-shadow freerdp-shadow:4242 rw",
    "105 29 0:64 / /home/alice/RemoteDrives/z rw - fuse.freerdp-shadow freerdp-shadow:0 rw",
    "106 29 0:65 / /home/alice/RemoteDrivesX/a rw - fuse freerdp-shadow:4242 rw",
    "107 1 8:1 / / rw,relatime shared:1 - ext4 /dev/sda1 rw",
])


def test_our_mounts_are_read_like_the_server_reads_them():
    assert drive.our_mounts(HOME / "RemoteDrives", MOUNTINFO) == [
        ("/home/alice/RemoteDrives/My Disk", "freerdp-shadow:4242", 4242),
        ("/home/alice/RemoteDrives/C", "freerdp-shadow:77", 77)]


@pytest.fixture
def host(monkeypatch, tmp_path):
    """A computer where everything is there: /dev/fuse 0666, a setuid fusermount3, libfuse3.so.3."""
    dev = tmp_path / "fuse"
    st = os.stat_result((stat.S_IFCHR | 0o666, 0, 0, 1, 0, 0, 0, 0, 0, 0))
    fusermount = os.stat_result((stat.S_IFREG | stat.S_ISUID | 0o755, 0, 0, 1, 0, 0, 0, 0, 0, 0))
    state = {"dev": st, "fusermount": fusermount, "which": "/usr/bin/fusermount3",
             "libs": {"libm.so.6", "libfuse3.so.3"}, "tool": "apt", "alive": {4242}}
    monkeypatch.setattr(drive, "FUSE_DEVICE", dev)
    real_stat = drive.os.stat

    def fake_stat(path, *a, **k):
        if path == "/usr/bin/fusermount3":
            return state["fusermount"]
        return real_stat(path, *a, **k)

    monkeypatch.setattr(drive.os, "stat", fake_stat)
    monkeypatch.setattr(type(dev), "stat", lambda self, *a, **k: (
        _raise(FileNotFoundError()) if state["dev"] is None else state["dev"])
        if self == dev else real_stat(self, *a, **k))
    monkeypatch.setattr(drive.os, "geteuid", lambda: 1000)
    monkeypatch.setattr(drive.os, "access", lambda p, mode: bool(state["dev"].st_mode & 0o006 == 0o006))
    monkeypatch.setattr(drive.shutil, "which", lambda name: state["which"] if name == "fusermount3" else None)
    monkeypatch.setattr(drive, "known_libraries", lambda: state["libs"])
    monkeypatch.setattr(drive, "distro", lambda: state["tool"])
    monkeypatch.setattr(drive, "alive", lambda pid: pid in state["alive"])
    return state


def _raise(e):
    raise e


def _lines(opt, mountinfo=""):
    return [(c.status, c.text, c.fix) for c in drive.checks(opt, HOME, mountinfo)]


def test_all_there_is_one_ok(host, tmp_path):
    assert _lines(_server(tmp_path, True)) == [
        (OK, "a client's shared drives show in /home/alice/RemoteDrives", "")]


def test_a_server_without_drives_is_info_only(host, tmp_path):
    host.update(dev=None, which=None)  # nothing to check for a server that can't use it
    assert _lines(_server(tmp_path, False)) == [
        (INFO, "this server can't show a client's shared drives (built without them)", "")]


def test_a_stale_mount_is_named_with_its_fix(host, tmp_path):
    lines = _lines(_server(tmp_path, True), MOUNTINFO)  # 4242 runs, 77 is gone
    assert lines == [(FIX, "/home/alice/RemoteDrives/C is a drive of a shadow server that is gone "
                      "(freerdp-shadow:77)", "fusermount3 -u -z '/home/alice/RemoteDrives/C' "
                      "(the server also does this at its next client)")]
    # also with a server without drives: a mount left from an earlier one
    assert lines[0] in _lines(_server(tmp_path / "old", False), MOUNTINFO)


def test_no_dev_fuse(host, tmp_path):
    host["dev"] = None
    assert _lines(_server(tmp_path, True)) == [
        (INFO, "no /dev/fuse: a client's shared drives can't be shown here (optional)", "sudo modprobe fuse")]


def test_no_dev_fuse_leaves_doctor_at_0(host, tmp_path, monkeypatch, capsys):
    """A container has no /dev/fuse (rdp-kit-server 20261130.5's test run 46377264024: doctor
    exited 1 there). Shared drives are optional, like the camera: one info line, exit code 0."""
    from rdp_kit_server import cli
    from rdp_kit_server.checks import Check

    host["dev"] = None
    lines = drive.checks(_server(tmp_path, True), HOME, "")
    monkeypatch.setattr(cli, "doctor_checks", lambda: (
        [Check("installed", OK, "installed (sesman)")] + lines, None))
    assert cli.main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "no /dev/fuse" in out and "(optional)" in out and "FIX" not in out


def test_dev_fuse_closed_to_the_user(host, tmp_path):
    host["dev"] = os.stat_result((stat.S_IFCHR | 0o600, 0, 0, 1, 0, 0, 0, 0, 0, 0))
    assert _lines(_server(tmp_path, True)) == [
        (INFO, "/dev/fuse is there, but the session's user may not open it: no shared drives (optional)",
         "sudo chmod 0666 /dev/fuse (its usual mode, crw-rw-rw-)")]


@pytest.mark.parametrize("tool, fix", [("apt", "sudo apt install fuse3"), ("dnf", "sudo dnf install fuse3")])
def test_no_fusermount3_per_distro(host, tmp_path, tool, fix):
    host.update(which=None, tool=tool)
    assert _lines(_server(tmp_path, True)) == [
        (INFO, "no fusermount3: a client's shared drives can't be mounted (optional)", fix)]


def test_fusermount3_without_setuid(host, tmp_path):
    host["fusermount"] = os.stat_result((stat.S_IFREG | 0o755, 0, 0, 1, 0, 0, 0, 0, 0, 0))
    assert _lines(_server(tmp_path, True)) == [
        (INFO, "/usr/bin/fusermount3 is not setuid root: the session's user can't mount the shared drives "
         "(optional)",
         "sudo chown root /usr/bin/fusermount3 && sudo chmod u+s /usr/bin/fusermount3")]


def test_the_library_the_server_was_built_with(host, tmp_path):
    """Built on AlmaLinux 9 (libfuse3.so.3), run on Debian 13 (libfuse3.so.4): the program
    does not start at all, so doctor says which one it needs and which one this computer has."""
    host.update(libs={"libm.so.6", "libfuse3.so.4", "libfuse3.so"}, tool="apt")
    assert _lines(_server(tmp_path, True)) == [
        (FIX, "the server needs libfuse3.so.3 from this computer, which has libfuse3.so.4: it can't start "
         "without it",
         "no package gives it here: this server build has to carry libfuse3 itself; report it at "
         "https://github.com/congzhangzh/rdp-kit-server/issues")]
    host.update(libs={"libm.so.6"}, tool="dnf")  # none at all: the package brings it
    assert _lines(_server(tmp_path / "c", True)) == [
        (FIX, "the server needs libfuse3.so.3 from this computer, which has no libfuse3: it can't start "
         "without it",
         "sudo dnf install fuse3")]
    host["libs"] = None  # ldconfig not there: nothing said
    assert _lines(_server(tmp_path / "b", True))[0][0] == OK


def test_alive_counts_another_users_server(monkeypatch):
    def kill(pid, sig):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(drive.os, "kill", kill)
    assert drive.alive(4242)  # another user's server runs: its mount is not stale


def test_alive_on_real_processes():
    assert drive.alive(os.getpid())
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    assert not drive.alive(gone.pid)


def test_doctor_has_the_drive_lines(monkeypatch, tmp_path):
    from rdp_kit_server import linux
    from rdp_kit_server import record as rec

    opt = _server(tmp_path, False)
    monkeypatch.setattr(linux, "OPT", opt)
    monkeypatch.setattr(linux, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, "", ""))
    monkeypatch.setattr(linux, "selinux_enabled", lambda: False)
    record = rec.new(tmp_path / "rec", mode="sesman", port=3388, server_version="20261201.1",
                     kit_release="k")
    ids = [c.id for c in linux.doctor(record, None)]
    assert "drive" in ids and ids.index("drive") < ids.index("ssh")


def test_a_server_with_its_own_libfuse_needs_none_here(host, tmp_path):
    """The kit links libfuse 3.18.3 statically (MANIFEST's "from the host" has no libfuse3):
    a computer without libfuse3 is fine, so no library line."""
    host["libs"] = {"libm.so.6"}
    opt = _server(tmp_path, True, MANIFEST.replace("  libfuse3.so.3\n", ""))
    assert _lines(opt) == [(OK, "a client's shared drives show in /home/alice/RemoteDrives", "")]
