"""What install promises: the session manager starts a desktop only for the group --mode headless puts a person in
(sesman.c: "has no ... session: refused"), so a plain install never promises a connection before anyone is logged in."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("grp")  # Linux only: what install says there

from rdp_kit_server import cli, linux  # noqa: E402

README = Path(__file__).parents[1] / "README.md"


@pytest.fixture
def gnome(monkeypatch):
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


def test_nothing_promises_a_login_before_anyone_is_there():
    old = ("before anyone logs in", "登录前也能连接", "ログイン前でも接続可能", "avant toute connexion")
    texts = [README, *(Path(cli.__file__).parent.glob("*.py"))]
    assert not [(t.name, o) for t in texts for o in old if o in " ".join(t.read_text(encoding="utf-8").split())]
    assert README.read_text(encoding="utf-8").count("install --mode headless") >= 8  # each language: Notes, Choose your desktop
