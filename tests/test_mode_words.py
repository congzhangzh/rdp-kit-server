"""What install promises: the session manager starts a desktop only for the group --mode headless puts a person in
(sesman.c: "has no ... session: refused"), so a plain install never promises a connection before anyone is logged in."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("grp")  # Linux only: what install says there

from rdp_kit_server import cli, linux  # noqa: E402
from rdp_kit_server import record as rec  # noqa: E402

README = Path(__file__).parents[1] / "README.md"


@pytest.fixture
def gnome(monkeypatch, tmp_path):
    monkeypatch.setattr(rec, "system_dir", lambda: tmp_path / "system")
    monkeypatch.setattr(rec, "user_dir", lambda: tmp_path / "user")
    monkeypatch.setattr(cli.sys, "platform", "linux")
    monkeypatch.setattr(cli, "_desktop", lambda: "ubuntu:GNOME")
    monkeypatch.setattr(cli, "installing_user", lambda: "mia")
    monkeypatch.setattr(linux, "_group_members", lambda group: [])


def test_a_plain_install_names_the_condition_and_the_way_out(gnome):
    mode, headless, why = cli.pick_mode(None)
    assert (mode, headless) == ("sesman", False)
    assert why == ("mode: session manager. Connect while you're logged in to GNOME on this computer. To connect when nobody "
                   "is logged in, for example after a restart: uvx rdp-kit-server install --mode headless")


def test_mode_headless_says_it_starts_a_desktop(gnome):
    assert cli.pick_mode("headless") == (
        "sesman", True, "mode: session manager. When you aren't logged in on this computer, it starts a desktop for you "
        "(--mode headless)")


def test_an_update_doesnt_send_a_person_to_what_they_chose(gnome, monkeypatch):
    monkeypatch.setattr(linux, "_group_members", lambda group: ["mia"] if group == linux.HEADLESS else [])
    assert cli.pick_mode(None) == ("sesman", False, cli.HEADLESS_LINE)


@pytest.mark.parametrize("desktop, had, other", [
    ("KDE", "sesman", "user-unit"), ("sway", "sesman", "user-unit"), ("", "sesman", "user-unit"),
    ("ubuntu:GNOME", "user-unit", "sesman")])
def test_an_update_keeps_the_mode_it_finds(gnome, monkeypatch, desktop, had, other):
    """It stopped with "run uninstall first", which loses the address, UDP and QUIC (2026-12-23)."""
    monkeypatch.setattr(cli, "_desktop", lambda: desktop)
    monkeypatch.setattr(cli.shutil, "which", lambda name: None)
    assert cli.pick_mode(None)[0] == other  # a first install
    folder = {"sesman": rec.system_dir, "user-unit": rec.user_dir}
    rec.new(folder[had](), mode=had, server_version="x", kit_release="y", port=3388).save()
    assert cli.pick_mode(None) == (had, False, cli.KEPT_LINE[had])
    assert cli.pick_mode(other)[0] == other  # asked for: install stops and says what to do
    rec.new(folder[other](), mode=other, server_version="x", kit_release="y", port=3388).save()
    assert cli.pick_mode(None)[0] == other  # both: as without a record, install stops


def test_nothing_promises_a_login_before_anyone_is_there():
    old = ("before anyone logs in", "登录前也能连接", "ログイン前でも接続可能", "avant toute connexion")
    texts = [README, *(Path(cli.__file__).parent.glob("*.py"))]
    assert not [(t.name, o) for t in texts for o in old if o in " ".join(t.read_text(encoding="utf-8").split())]
    assert README.read_text(encoding="utf-8").count("install --mode headless") >= 8  # each language: Notes, Choose your desktop
