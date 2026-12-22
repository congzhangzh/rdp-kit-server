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
        monkeypatch.setattr(cli.rec, "find", lambda: [SimpleNamespace(mode=m) for m in installed])
        monkeypatch.setattr(cli.shutil, "which", lambda name: "/usr/bin/gnome-shell" if gnome_shell else None)

    return set_up


@pytest.mark.parametrize("desktop, version, word", [
    ("KDE", (6, 8), "plasma"), ("KDE", (7, 0), "plasma"), ("sway", (1, 12), "sway"), ("sway:wlroots", (1, 13), "sway")])
def test_plasma_and_sway_new_enough_get_the_session_manager(here, desktop, version, word):
    here(desktop, version=version)
    mode, headless, why = cli.pick_mode(None)
    assert (mode, headless) == ("sesman", False)
    assert choice.NAMES[word] in why and f"desktop {word}" in why and "GNOME only" not in why


@pytest.mark.parametrize("desktop, version, words", [
    ("KDE", (6, 7), ("KDE Plasma here is KWin 6.7", "KWin 6.8 or newer")),
    ("sway", (1, 11), ("sway here is sway 1.11", "sway 1.12 or newer"))])
def test_an_older_one_on_wayland_stops_and_says_the_version(here, desktop, version, words):
    here(desktop, version=version)
    with pytest.raises(Stop) as stop:
        cli.pick_mode(None)
    assert all(w in str(stop.value) for w in (*words, "Nothing was changed."))


@pytest.mark.parametrize("desktop", ["KDE", "sway", "ubuntu:GNOME"])
def test_x11_gets_its_own_desktops_server(here, desktop):
    here(desktop, session="x11", version=(1, 0))
    mode, _, why = cli.pick_mode(None)
    assert mode == "user-unit" and "X11" in why


def test_gnome_is_as_before(here):
    for desktop, shell in (("GNOME", False), ("ubuntu:GNOME", False), ("", True)):
        here(desktop, session="wayland" if desktop else "tty", gnome_shell=shell)
        assert cli.pick_mode(None) == (
            "sesman", False, "mode: session manager (GNOME sessions, also before anyone logs in)")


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
