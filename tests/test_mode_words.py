"""What install promises: the session manager starts a desktop only for the group --mode headless puts a person in
(sesman.c: "has no ... session: refused"), so a plain install never promises a connection before anyone is logged in."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("grp")  # Linux only: what install says there

from rdp_kit_server import cli, desktop, drive, linux, prestart  # noqa: E402

README = Path(__file__).parents[1] / "README.md"


@pytest.fixture
def gnome(monkeypatch, tmp_path):
    monkeypatch.setattr(cli.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "ubuntu:GNOME")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(cli, "is_admin", lambda: False)
    monkeypatch.setattr(cli.rec, "find", lambda: [])
    monkeypatch.setattr(cli.rec, "system_dir", lambda: tmp_path / "system")  # installed_mode() reads these; isolate
    monkeypatch.setattr(cli.rec, "user_dir", lambda: tmp_path / "user")
    monkeypatch.setattr(desktop, "version_of", lambda word: (99, 0))
    monkeypatch.setattr(prestart, "desktop_runs", lambda uid: False)
    monkeypatch.setattr(cli, "installing_user", lambda: "mia")
    monkeypatch.setattr(linux, "_group_members", lambda group: [])


def test_a_plain_install_names_the_condition_and_the_way_out(gnome):
    mode, headless, why = cli.pick_mode(None)
    assert (mode, headless) == ("sesman", False)
    assert why == ("mode: session manager. Connect while you're logged in to GNOME on this computer. To connect when nobody "
                   "is logged in, for example after a restart: uvx rdp-kit-server install --mode headless")


def headless(name):
    return ("mode: session manager. When you aren't logged in on this computer, it starts a desktop for you "
            f"(--mode headless); it is {name}, change it with uvx rdp-kit-server desktop")


def test_mode_headless_says_it_starts_a_desktop_and_which(gnome, monkeypatch, tmp_path):
    assert cli.pick_mode("headless") == ("sesman", True, headless("GNOME"))
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")  # install sets it for the new sessions
    assert cli.pick_mode("headless")[2] == headless("KDE Plasma")
    monkeypatch.setattr(cli.rec, "find", lambda: [SimpleNamespace(mode="sesman")])
    assert cli.pick_mode("headless")[2] == headless("KDE Plasma")  # after a plain install, the same
    monkeypatch.setattr(linux, "_group_members", lambda group: ["mia"])
    monkeypatch.setattr(desktop, "_gnome_default_works", lambda: True)  # GNOME is installed, whatever this computer has
    assert cli.pick_mode("headless")[2] == headless("GNOME")  # has sessions already: they stay the default's
    desktop.choose(tmp_path, "sway")
    assert cli.pick_mode("headless")[2] == headless("sway")
    monkeypatch.setattr(cli, "is_admin", lambda: True)  # sudo: root's home doesn't hold the user's choice
    assert cli.pick_mode("headless")[2].endswith("(--mode headless); choose which with uvx rdp-kit-server desktop")


@pytest.mark.parametrize("admin", [False, True])
def test_a_desktop_that_cant_start_here_is_never_promised(gnome, monkeypatch, admin):
    monkeypatch.delenv("XDG_CURRENT_DESKTOP")  # over SSH or with sudo, no desktop in the login
    monkeypatch.setattr(cli, "is_admin", lambda: admin)
    monkeypatch.setattr(drive, "distro", lambda: "apt")
    have = {"plasma": (6, 8)}  # only KDE Plasma installed, new enough; no GNOME
    monkeypatch.setattr(desktop, "version_of", have.get)
    why = cli.pick_mode("headless")[2]
    if admin:  # sudo can't read the user's choice, so it points the way instead of picking for them
        assert why.endswith("; GNOME isn't installed here; choose a desktop with uvx rdp-kit-server desktop plasma")
    else:  # no desktop in the login: it picks the one that is installed and can start, never GNOME
        assert why.endswith("; it is KDE Plasma, change it with uvx rdp-kit-server desktop")
        assert "GNOME" not in why
    have.clear()  # nothing installed: it never promises a desktop that can't start
    why = cli.pick_mode("headless")[2]
    if admin:  # sudo can't see a Soul in the user's own home
        assert why.endswith("; GNOME isn't installed here: sudo apt install gnome-shell")
    else:  # both ways to a first desktop, Soul beside GNOME
        assert why.split("\n") == [why.split("\n")[0],
                                   "  Soul, a small one:  uv tool install soul-desktop, then uvx rdp-kit-server "
                                   "desktop soul",
                                   "  or GNOME:  sudo apt install gnome-shell"]
        assert why.split("\n")[0].endswith("; no desktop is installed here yet. Install one before you connect:")


def test_link_without_any_desktop_says_how_to_get_one(monkeypatch):
    monkeypatch.setattr(desktop, "version_of", lambda word: None)
    text, command = prestart.missing_desktop(True, False, desktop.to_install("apt"))
    assert text.startswith("No desktop is installed on this computer, so your first connection can't start one.")
    assert "uv tool install soul-desktop" in text and "sudo apt install gnome-shell" in text
    assert text.endswith("Then connect once with the app and run link again.") and command.endswith(" link")
    monkeypatch.setattr(desktop, "version_of", lambda word: (0, 0) if word == "soul" else None)
    assert desktop.to_install("apt") == []  # Soul is there: the words of before
    assert "your first connection starts it" in prestart.missing_desktop(True, False, [])[0]


@pytest.mark.parametrize("word, name", [("KDE", "KDE Plasma"), ("sway:wlroots", "sway")])
def test_plasma_and_sway_name_the_condition_too(gnome, monkeypatch, word, name):
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", word)
    assert cli.pick_mode(None)[2].startswith(f"mode: session manager. Connect while you're logged in to {name} on this")


def test_doctor_says_whether_you_can_connect_now(gnome, monkeypatch):
    ask = linux._session_check
    assert ask("plasma", "KDE", "mia").text == "KDE Plasma session: the session manager hands you yours"
    other = ask(None, "XFCE", "mia")
    assert other.text == "the session manager shares GNOME, KDE Plasma and sway on Wayland (this desktop: XFCE)"
    assert other.fix == ("share this desktop: uvx rdp-kit-server uninstall, then uvx rdp-kit-server install "
                         "--mode user-unit")
    none = ask(None, "", "mia")
    assert none.text == "no desktop of yours is running, so you can't connect now"
    assert none.fix == ("log in on this computer, or let the server start a desktop for you: uvx rdp-kit-server install "
                        "--mode headless")
    monkeypatch.setattr(prestart, "desktop_runs", lambda uid: True)  # doctor over SSH, the desktop on the screen
    assert ask(None, "", "mia").status == linux.OK
    monkeypatch.setattr(prestart, "desktop_runs", lambda uid: False)
    monkeypatch.setattr(linux, "_group_members", lambda group: ["mia"])
    assert ask(None, "", "mia").status == linux.OK
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    assert "this desktop: KDE on X11" in ask("plasma", "KDE", "mia").text


def test_an_update_doesnt_send_a_person_to_what_they_chose(gnome, monkeypatch):
    monkeypatch.setattr(linux, "_group_members", lambda group: ["mia"] if group == linux.HEADLESS else [])
    assert cli.pick_mode(None) == ("sesman", False, headless("GNOME"))


def test_nothing_promises_a_login_before_anyone_is_there():
    old = ("before anyone logs in", "登录前也能连接", "ログイン前でも接続可能", "avant toute connexion",
           "serves GNOME only", "serves GNOME sessions only")
    texts = [README, *(Path(cli.__file__).parent.glob("*.py"))]
    assert not [(t.name, o) for t in texts for o in old if o in " ".join(t.read_text(encoding="utf-8").split())]
    assert README.read_text(encoding="utf-8").count("install --mode headless") >= 8  # each language: Notes, Choose your desktop
