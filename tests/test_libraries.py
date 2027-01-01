"""The libraries a small Debian lacks, named with the command (doctor and install)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from rdp_kit_server import libraries
from rdp_kit_server.checks import FIX
from rdp_kit_server.util import Stop

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

LDD = """\tlinux-vdso.so.1 (0x00007ffc)
\tlibXtst.so.6 => not found
\tlibm.so.6 => /lib/x86_64-linux-gnu/libm.so.6 (0x00007f)
\tlibpipewire-0.3.so.0 => not found
"""


def _opt(tmp_path: Path) -> Path:
    (tmp_path / "bin").mkdir()
    for name in libraries.PROGRAMS:
        (tmp_path / "bin" / name).write_bytes(b"x")
    return tmp_path


def _ldd(monkeypatch, text: str) -> None:
    monkeypatch.setattr(libraries, "run", lambda cmd, **_: subprocess.CompletedProcess(cmd, 0, text, ""))


def test_each_missing_library_once_with_one_command(tmp_path, monkeypatch):
    _ldd(monkeypatch, LDD)
    found = libraries.check(_opt(tmp_path), "apt")
    assert found and found.status == FIX
    assert found.text.endswith("can't start a desktop: libXtst.so.6, libpipewire-0.3.so.0")
    assert found.fix == "sudo apt install libxtst6 pipewire wireplumber"
    assert libraries.check(tmp_path, "dnf").fix == "sudo dnf install libXtst pipewire wireplumber"


def test_nothing_is_said_when_all_are_there(tmp_path, monkeypatch):
    _ldd(monkeypatch, "\tlibm.so.6 => /lib/libm.so.6 (0x00007f)\n")
    assert libraries.check(_opt(tmp_path), "apt") is None


def test_nothing_is_said_without_a_server_or_without_ldd(tmp_path, monkeypatch):
    assert libraries.check(tmp_path / "nowhere", "apt") is None
    _ldd(monkeypatch, "")
    assert libraries.check(_opt(tmp_path), "apt") is None


@pytest.mark.parametrize("tool, command", [
    ("zypper", "sudo zypper install libXtst6 pipewire wireplumber libwayland-client0"),
    ("pacman", "sudo pacman -S libxtst pipewire wireplumber wayland")])
def test_opensuse_and_arch_get_their_own_names(tool, command):
    names = ["libXtst.so.6", "libpipewire-0.3.so.0", "libwayland-client.so.0"]
    assert libraries.install_command(names, tool) == command


def test_every_library_has_a_package_for_every_tool():
    assert all(len(packages) == len(libraries.TOOLS) for packages in libraries.PACKAGES.values())


@pytest.mark.parametrize("names, tool", [(["libXtst.so.6"], ""), (["libnew.so.1", "libXtst.so.6"], "apt")])
def test_unknown_packages_are_named_by_library(names, tool):
    assert libraries.install_command(names, tool) == f"install the packages that have {', '.join(names)}"


def test_install_stops_before_it_asks_the_server_anything(tmp_path, monkeypatch):
    _ldd(monkeypatch, LDD)
    with pytest.raises(Stop) as stop:
        libraries.stop_install(_opt(tmp_path), "apt")
    said = str(stop.value)
    assert "lacks 2 system libraries" in said and "sudo apt install libxtst6 pipewire wireplumber\n" in said
    assert said.endswith("Then run the same command again. Nothing was changed.")
    _ldd(monkeypatch, "")
    libraries.stop_install(tmp_path, "apt")
