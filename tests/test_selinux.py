"""SELinux: install copies the server without the uv cache's labels and relabels it; doctor
says when the session manager still carries a home folder's label (Fedora: "Failed at step
EXEC spawning /opt/freerdp-host/bin/freerdp-shadow-sesman: Permission denied")."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from rdp_kit_server import util
from rdp_kit_server.checks import FIX, OK

linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

# POSIX modes and the Linux installer (it imports grp): Windows has neither; its copy is the
# same copy_plain, without SELinux.
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX only")


def _tree(source: Path) -> None:
    (source / "bin").mkdir(parents=True)
    (source / "bin" / "freerdp-shadow-sesman").write_text("#!/bin/sh\n", encoding="utf-8")
    os.chmod(source / "bin" / "freerdp-shadow-sesman", 0o755)
    (source / "share").mkdir()
    (source / "share" / "x.txt").write_text("x", encoding="utf-8")
    (source / "lib" / "__pycache__").mkdir(parents=True)
    (source / "lib" / "__pycache__" / "a.pyc").write_bytes(b"")


def test_the_copy_takes_no_extended_attributes(monkeypatch, tmp_path):
    """copytree's copystat copies every xattr, security.selinux too when run as root: the copy
    never calls it, on a file or on a folder."""
    def copied(*a, **k):
        raise AssertionError("copied extended attributes")

    monkeypatch.setattr(shutil, "_copyxattr", copied, raising=False)
    monkeypatch.setattr(shutil, "copystat", copied)
    monkeypatch.setattr(shutil, "copy2", copied)
    source = tmp_path / "bundle"
    _tree(source)
    os.chmod(source / "share", 0o555)  # a read-only folder gets its mode once it is filled
    target = tmp_path / "opt" / "freerdp-host"
    target.parent.mkdir()
    util.copy_server(source, target)
    sesman = target / "bin" / "freerdp-shadow-sesman"
    assert sesman.read_text(encoding="utf-8") == "#!/bin/sh\n"
    assert stat.S_IMODE(sesman.stat().st_mode) == 0o755  # modes kept
    assert stat.S_IMODE((target / "share").stat().st_mode) == 0o555
    assert (target / "share" / "x.txt").exists() and not (target / "lib" / "__pycache__").exists()
    assert (target / util.MARKER).exists()
    os.chmod(source / "share", 0o755)
    os.chmod(target / "share", 0o755)


@linux_only
def test_a_real_extended_attribute_stays_behind(tmp_path):
    source = tmp_path / "bundle"
    _tree(source)
    sesman = source / "bin" / "freerdp-shadow-sesman"
    try:
        os.setxattr(sesman, "user.rdp-kit-server-test", b"cache_home_t")
    except OSError as e:
        pytest.skip(f"this file system keeps no user xattrs: {e}")
    target = tmp_path / "opt" / "freerdp-host"
    target.parent.mkdir()
    util.copy_server(source, target)
    assert os.listxattr(target / "bin" / "freerdp-shadow-sesman") == []


@pytest.fixture
def linux():
    from rdp_kit_server import linux
    return linux


def _commands(monkeypatch, linux, have: set[str], enabled: bool) -> list[list[str]]:
    ran: list[list[str]] = []

    def run(cmd, check=True, timeout=120, quiet=False):
        ran.append(cmd)
        code = 0 if cmd[0] != "selinuxenabled" or enabled else 1
        return subprocess.CompletedProcess(cmd, code, "", "")

    monkeypatch.setattr(linux, "run", run)
    monkeypatch.setattr(linux.shutil, "which", lambda name: f"/usr/sbin/{name}" if name in have else None)
    return ran


def test_relabel_runs_restorecon_where_selinux_is_on(monkeypatch, linux, tmp_path):
    ran = _commands(monkeypatch, linux, {"selinuxenabled", "restorecon"}, enabled=True)
    linux.relabel(tmp_path / "opt")
    assert ran == [["selinuxenabled"], ["restorecon", "-R", str(tmp_path / "opt")]]


@pytest.mark.parametrize("have, enabled", [
    (set(), True),                                 # no SELinux tools (Debian, Ubuntu)
    ({"selinuxenabled", "restorecon"}, False),     # installed, but off
    ({"selinuxenabled"}, True),                    # on, but no restorecon
])
def test_relabel_is_quiet_without_selinux(monkeypatch, capsys, linux, tmp_path, have, enabled):
    ran = _commands(monkeypatch, linux, have, enabled)
    linux.relabel(tmp_path / "opt")
    assert not any(cmd[0] == "restorecon" for cmd in ran)
    assert capsys.readouterr().out == ""


def _labelled(monkeypatch, linux, label: bytes | None, enabled: bool = True) -> None:
    def getxattr(path, name):
        assert name == "security.selinux"
        if label is None:
            raise OSError(61, "No data available")
        return label

    monkeypatch.setattr(linux.os, "getxattr", getxattr, raising=False)
    monkeypatch.setattr(linux, "selinux_enabled", lambda: enabled)


@pytest.mark.parametrize("label", [b"unconfined_u:object_r:cache_home_t:s0\0",
                                   b"unconfined_u:object_r:user_home_t:s0",
                                   b"unconfined_u:object_r:admin_home_t:s0\0"])
def test_doctor_says_a_home_label_keeps_systemd_out(monkeypatch, linux, label):
    _labelled(monkeypatch, linux, label)
    check = linux._selinux(Path("/opt/freerdp-host/bin/freerdp-shadow-sesman"))
    kind = label.split(b":")[2].decode()
    assert check.id == "selinux" and check.status == FIX
    assert check.text == (f"/opt/freerdp-host/bin/freerdp-shadow-sesman carries the SELinux label {kind} "
                             "(copied from a home folder): systemd may not run it")
    assert check.fix == "sudo restorecon -R /opt/freerdp-host"


def test_doctor_accepts_the_policys_label(monkeypatch, linux):
    _labelled(monkeypatch, linux, b"system_u:object_r:bin_t:s0\0")
    check = linux._selinux(Path("/opt/freerdp-host/bin/freerdp-shadow-sesman"))
    assert (check.status, check.text) == (OK, "SELinux: the server is labelled bin_t")


@pytest.mark.parametrize("label, enabled", [(b"x:object_r:cache_home_t:s0", False), (None, True)])
def test_doctor_says_nothing_without_selinux(monkeypatch, linux, label, enabled):
    _labelled(monkeypatch, linux, label, enabled)
    assert linux._selinux(Path("/opt/freerdp-host/bin/freerdp-shadow-sesman")) is None
