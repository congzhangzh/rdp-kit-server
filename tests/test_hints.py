"""install gives the hint when it matters (C2, C4, C5; Boss Cong's rule 2026-12-01): after an
install, what isn't ready yet on this computer for the shared drives, KDE Plasma's /dev/udmabuf
and an asked-for camera, each with its exact command."""

from __future__ import annotations

import sys

import pytest

from rdp_kit_server import record as rec
from rdp_kit_server.checks import INFO, OK, Check

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")


@pytest.fixture
def linux(monkeypatch, tmp_path):
    from rdp_kit_server import linux as lx

    dev = tmp_path / "udmabuf"
    dev.write_text("", encoding="utf-8")
    monkeypatch.setattr(lx, "UDMABUF", dev)
    monkeypatch.setattr(lx.os, "access", lambda path, mode: False)
    monkeypatch.delenv("XDG_CURRENT_DESKTOP", raising=False)
    return lx


def _choose(home, word):
    (home / ".config" / "freerdp" / "sesman").mkdir(parents=True)
    (home / ".config" / "freerdp" / "sesman" / "desktop").write_text(word + "\n", encoding="utf-8")


def test_udmabuf_is_said_only_for_plasma(linux, tmp_path, monkeypatch):
    assert linux._udmabuf(tmp_path, "alice") is None  # GNOME: nothing to say
    _choose(tmp_path, "plasma")
    c = linux._udmabuf(tmp_path, "alice")
    assert c.status == INFO and "KDE Plasma without a GPU draws through" in c.text and "alice can't open" in c.text
    assert c.fix.startswith("sudo usermod -aG ") and c.fix.endswith('"$USER", then sign out completely and in again')
    monkeypatch.setattr(linux.os, "access", lambda path, mode: True)
    assert linux._udmabuf(tmp_path, "alice") is None  # it can open it


def test_udmabuf_on_a_kde_desktop_without_a_choice(linux, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    assert linux._udmabuf(tmp_path, "alice") is not None


def test_install_hints_pick_what_isnt_ready(linux, tmp_path, monkeypatch):
    record = rec.new(tmp_path / "r", mode="sesman", port=3388, server_version="1", kit_release="k")
    monkeypatch.setattr(linux.drive, "checks", lambda opt, home: [
        Check("drive", OK, "fine"), Check("drive", INFO, "no /dev/fuse", "sudo modprobe fuse"),
        Check("drive", INFO, "built without them")])
    monkeypatch.setattr(linux, "_group_members", lambda group: [])  # not this computer's own
    monkeypatch.setattr(linux.Path, "home", staticmethod(lambda: tmp_path))
    monkeypatch.setattr(linux.cam, "check",
                        lambda me, tool, kit="": Check("camera", INFO, "closed", "sudo usermod -aG video"))
    assert [c.fix for c in linux.install_hints(record)] == ["sudo modprobe fuse"]
    record.camera = True
    _choose(tmp_path, "plasma")
    fixes = [c.fix for c in linux.install_hints(record)]
    assert fixes[0] == "sudo modprobe fuse" and fixes[2] == "sudo usermod -aG video"
    assert fixes[1].startswith("sudo usermod -aG ")  # the udmabuf group


def test_install_ends_with_the_way_to_a_first_desktop(linux, tmp_path, monkeypatch):
    from rdp_kit_server import desktop

    record = rec.new(tmp_path / "r", mode="sesman", port=3388, server_version="1", kit_release="k")
    monkeypatch.setattr(linux.drive, "checks", lambda opt, home: [])
    monkeypatch.setattr(linux.drive, "distro", lambda: "apt")
    monkeypatch.setattr(linux.Path, "home", staticmethod(lambda: tmp_path))
    monkeypatch.setenv("USER", "mia")
    monkeypatch.setattr(linux, "_group_members", lambda group: ["mia"])
    monkeypatch.setattr(desktop, "version_of", lambda word: None)
    first = linux.install_hints(record)[0]
    assert "no desktop is installed here" in first.text
    assert "uv tool install soul-desktop" in first.fix and "sudo apt install gnome-shell" in first.fix
    monkeypatch.setattr(linux, "_group_members", lambda group: [])  # nobody's desktop is started for them
    assert linux.install_hints(record) == []
