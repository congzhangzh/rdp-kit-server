"""camera_prime: the ioctls the udev rule's primer sends (no device needed). These run on every
system: the package must import where there is no fcntl (Windows; server CI run 47483728702)."""

from __future__ import annotations

import os
import struct
import subprocess
import sys

import pytest

from rdp_kit_server import camera_prime as cp


@pytest.mark.skipif(struct.calcsize("P") != 8, reason="the numbers of a 64-bit kernel ABI")
def test_the_ioctl_numbers_are_the_kernels():
    # _IOWR('V', nr, size) of linux/videodev2.h on x86_64 and aarch64
    assert (cp.VIDIOC_S_FMT, cp.VIDIOC_S_PARM) == (0xC0D05605, 0xC0CC5616)
    assert (cp.VIDIOC_G_CTRL, cp.VIDIOC_S_CTRL) == (0xC008561B, 0xC008561C)
    assert cp.CID_KEEP_FORMAT == 0x0098F900  # v4l2loopback.c:260-261 of 0.15.4
    assert cp.YUYV == 0x56595559


def test_it_says_how_to_use_it_and_never_raises(tmp_path, capsys):
    assert cp.main(["camera-prime.py"]) == 2
    assert "<device> <width> <height> <fps>" in capsys.readouterr().err
    missing = str(tmp_path / "video9")
    assert cp.main(["camera-prime.py", missing, "1280", "720", "30"]) == 1
    assert cp.main(["camera-prime.py", missing, "off"]) == 1
    assert cp.main(["camera-prime.py", missing, "wide", "720", "30"]) == 1
    assert capsys.readouterr().err.count(f"camera-prime: {missing}: ") == 3
    assert cp.primed(missing) is None


def test_the_package_imports_where_there_is_no_fcntl():
    """Windows has no fcntl: the camera module (and what imports it) must load there all the same."""
    # rdp_kit_server.linux (and camera, which it uses) are Linux-only by design (grp, pwd):
    # elsewhere only what the package itself imports there
    mods = "rdp_kit_server.camera_prime, rdp_kit_server.cli"
    if sys.platform.startswith("linux"):
        mods += ", rdp_kit_server.camera, rdp_kit_server.linux"
    code = ("import sys; sys.modules['fcntl'] = None\n"
            f"import {mods}\n"
            "from rdp_kit_server import camera_prime as cp\n"
            "assert cp.main(['camera-prime.py', '/nonexistent/video9', 'off']) == 1\n")
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, encoding="utf-8",
                       errors="replace", env={**os.environ, "PYTHONUTF8": "1"}, check=False)
    assert r.returncode == 0, r.stderr
