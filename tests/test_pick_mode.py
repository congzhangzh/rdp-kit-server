"""Which server a new install on Linux gets (the product owner's rule of 2026-12-22), and that an
update keeps the one that is there."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from rdp_kit_server import cli
from rdp_kit_server import desktop as choice
from rdp_kit_server.util import Stop


@pytest.fixture
def here(monkeypatch):
    """A Linux desktop: here(XDG_CURRENT_DESKTOP, XDG_SESSION_TYPE, version, installed modes)."""

    def set_up(desktop="", session="wayland", version=None, installed=(), gnome_shell=False):
        monkeypatch.setattr(cli.sys, "platform", "linux")
        for name, value in (("XDG_CURRENT_DESKTOP", desktop), ("XDG_SESSION_TYPE", session)):
            monkeypatch.setenv(name, value) if value else monkeypatch.delenv(name, raising=False)
        monkeypatch.setattr(choice, "version_of", lambda word: version)
        monkeypatch.setattr("rdp_kit_server.linux._group_members", lambda group: [])
        monkeypatch.setattr(cli.rec, "find", lambda: [SimpleNamespace(mode=m) for m in installed])
        monkeypatch.setattr(cli.shutil, "which", lambda name: "/usr/bin/gnome-shell" if gnome_shell else None)

    return set_up


@pytest.mark.parametrize("desktop, version, word", [
    ("KDE", (6, 8), "plasma"), ("KDE", (7, 0), "plasma"), ("sway", (1, 12), "sway"), ("sway:wlroots", (1, 13), "sway")])
def test_plasma_and_sway_new_enough_get_the_session_manager(here, desktop, version, word):
    here(desktop, version=version)
    mode, headless, why = cli.pick_mode(None)
    assert (mode, headless) == ("sesman", False)
    assert why == cli.shared_line(choice.NAMES[word])


@pytest.mark.parametrize("desktop, version, words", [
    ("KDE", (6, 7), ("KDE Plasma here is KWin 6.7", "KWin 6.8 or newer")),
    ("sway", (1, 11), ("sway here is sway 1.11", "sway 1.12 or newer"))])
def test_an_older_one_on_wayland_stops_and_says_the_version(here, desktop, version, words):
    here(desktop, version=version)
    with pytest.raises(Stop) as stop:
        cli.pick_mode(None)
    assert all(w in str(stop.value) for w in (*words, "Nothing was changed."))


@pytest.mark.parametrize("desktop", ["KDE", "XFCE", "MATE"])
def test_x11_gets_its_own_desktops_server(here, desktop):
    here(desktop, session="x11", version=(1, 0))
    mode, _, why = cli.pick_mode(None)
    assert mode == "user-unit" and ("X11" in why or f"this desktop is {desktop}" in why)


def test_gnome_is_as_before(here):
    for desktop, session, shell in (("GNOME", "wayland", False), ("ubuntu:GNOME", "x11", False), ("", "tty", True)):
        here(desktop, session=session, gnome_shell=shell)
        assert cli.pick_mode(None) == (
            "sesman", False, cli.shared_line("GNOME"))


def test_another_desktop_a_console_and_a_version_nobody_can_read(here):
    here("XFCE", session="x11")
    mode, _, why = cli.pick_mode(None)
    assert mode == "user-unit" and "this desktop is XFCE" in why and "GNOME, KDE Plasma and sway" in why
    here("", session="tty")
    assert cli.pick_mode(None)[0] == "user-unit"
    here("KDE", version=None)
    mode, _, why = cli.pick_mode(None)
    assert mode == "user-unit" and "can't be read" in why and "--mode sesman" in why


@pytest.mark.parametrize("installed, version", [("user-unit", (6, 8)), ("sesman", (6, 8)), ("user-unit", (6, 0))])
def test_an_update_keeps_what_is_installed(here, installed, version):
    here("KDE", version=version, installed=[installed])
    mode, headless, why = cli.pick_mode(None)
    assert (mode, headless) == (installed, False) and "as installed here" in why


def test_gnome_keeps_an_installed_user_unit_too(here):
    here("GNOME", installed=["user-unit"])
    assert cli.pick_mode(None)[0] == "user-unit"


def test_with_both_installed_the_desktop_picks(here):
    here("KDE", version=(6, 8), installed=["user-unit", "sesman"])
    assert cli.pick_mode(None)[0] == "sesman"


@pytest.mark.parametrize("asked, want", [
    ("user-unit", ("user-unit", False)), ("sesman", ("sesman", False)), ("headless", ("sesman", True))])
def test_mode_wins(here, asked, want):
    here("KDE", version=(6, 0), installed=["sesman" if asked == "user-unit" else "user-unit"])
    assert cli.pick_mode(asked)[:2] == want


# --- the desktop of a new session: install sets it on Plasma and sway when there is no choice ---------


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.setattr(cli, "is_admin", lambda: False)
    return tmp_path


def test_install_sets_it_for_a_first_install_only(here, home):
    here("KDE", version=(6, 8))
    ask = cli.desktop_to_set
    assert ask("sesman", False, None, "mia") == "plasma"
    assert ask("sesman", False, SimpleNamespace(mode="sesman"), "mia") is None  # an update
    assert ask("user-unit", False, None, "mia") is None
    assert ask("sesman", False, None, "root") is None
    here("KDE", version=(6, 7))
    assert ask("sesman", False, None, "mia") is None  # too old for a session
    here("GNOME", version=(48, 0))
    assert ask("sesman", False, None, "mia") is None  # the default already


def test_the_first_time_a_person_gets_sessions_sets_it_at_an_update_too(here, home, monkeypatch):
    here("KDE", version=(6, 8))
    ask, installed = cli.desktop_to_set, SimpleNamespace(mode="sesman")
    assert ask("sesman", True, installed, "mia") == "plasma"  # plain install, now --mode headless
    choice.choose(home, "gnome")
    assert ask("sesman", True, installed, "mia") is None  # a choice wins
    choice.path(home).unlink()
    monkeypatch.setattr("rdp_kit_server.linux._group_members", lambda group: ["mia"])
    assert ask("sesman", True, installed, "mia") is None  # has such sessions already


def test_root_for_somebody_else_writes_nothing(here, home, monkeypatch):
    here("KDE", version=(6, 8))
    monkeypatch.setattr(cli, "is_admin", lambda: True)
    assert cli.desktop_to_set("sesman", False, None, "mia") is None


@pytest.mark.parametrize("word", ["gnome\n", "sway\n", ""])
def test_a_choice_that_is_there_stays(here, home, word):
    here("KDE", version=(6, 8))
    choice.path(home).parent.mkdir(parents=True)
    choice.path(home).write_text(word, encoding="utf-8")
    assert cli.desktop_to_set("sesman", False, None, "mia") is None


def test_uninstall_takes_back_only_what_install_wrote(home):
    choice.choose_by_install(home, "plasma")
    assert choice.chosen(home) == "plasma"
    assert choice.undo_install(home) == choice.path(home)
    assert not choice.path(home).exists() and not choice.note(home).exists()
    assert choice.undo_install(home) is None  # nothing left to take back


def test_uninstall_leaves_a_choice_changed_since(home):
    choice.choose_by_install(home, "plasma")
    choice.path(home).write_text("gnome\n", encoding="utf-8")  # by hand
    assert choice.undo_install(home) is None
    assert choice.chosen(home) == "gnome" and not choice.note(home).exists()


def test_the_users_own_command_makes_it_theirs(here, home, capsys):
    here("KDE", version=(6, 8))
    choice.choose_by_install(home, "plasma")
    assert cli.main(["desktop", "plasma"]) == 0  # the same word, but chosen
    assert choice.undo_install(home) is None and choice.chosen(home) == "plasma"


@pytest.mark.parametrize("dry_run", [True, False])
def test_the_whole_install_and_uninstall(here, home, monkeypatch, capsys, dry_run):
    """cmd_install and cmd_uninstall themselves, with the part that needs root played."""
    here("KDE", version=(6, 8))
    records = []
    made = cli.rec.Record(mode="sesman", port=3388, server_version="1", kit_release="k1",
                          path=home / "sys" / "install.json")
    monkeypatch.setattr(cli.rec, "find", lambda: list(records))
    monkeypatch.setattr(cli.rec, "load", lambda folder: records[0] if records else None)
    monkeypatch.setattr(cli, "need_server", lambda: SimpleNamespace(path=home, version="1", kit_release="k1"))
    monkeypatch.setattr(cli, "installing_user", lambda: "mia")
    monkeypatch.setattr(cli, "run_as_admin", lambda inner, why: records.append(made) or 0)
    monkeypatch.setattr(cli, "dry_run", lambda *a: 0)
    p = SimpleNamespace(record_dir=lambda mode: home / "sys", needs_admin=lambda mode: True,
                        why_admin=lambda *a: ["", ""], connect_lines=lambda record: [])
    monkeypatch.setattr(cli, "plat", lambda: p)
    assert cli.main(["install", *(["--dry-run"] if dry_run else [])]) == 0
    said = capsys.readouterr().out
    assert "while you're logged in to KDE Plasma" in said and "desktop gnome|sway" in said
    assert choice.path(home).exists() is not dry_run
    if dry_run:
        assert "It would also make your new sessions start KDE Plasma" in said
        return
    assert "Your new sessions start KDE Plasma" in said
    monkeypatch.setattr(cli, "_do", lambda args: 0)
    assert cli.main(["uninstall"]) == 0
    assert "install had chosen your desktop there" in capsys.readouterr().out
    assert not choice.path(home).exists()
