"""`rdp-kit-server desktop gnome|plasma|sway|soul` (C6): the session manager's desktop for your next new
session, written where it reads it (~/.config/freerdp/sesman/desktop, as you), with a hint when
that desktop can't start here."""

from __future__ import annotations

import subprocess
import sys

import pytest

from rdp_kit_server import cli, desktop
from rdp_kit_server import record as rec

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")


@pytest.fixture
def home(monkeypatch, tmp_path):
    import pathlib

    monkeypatch.setattr(pathlib.Path, "home", staticmethod(lambda: tmp_path))
    monkeypatch.setattr(rec, "system_dir", lambda: tmp_path / "system")
    monkeypatch.setattr(rec, "user_dir", lambda: tmp_path / "user")
    return tmp_path


def _versions(monkeypatch, outputs: dict[str, str]):
    monkeypatch.setattr(desktop.shutil, "which", lambda name: name if name in outputs else None)
    monkeypatch.setattr(desktop, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, outputs[cmd[0]], ""))


@pytest.mark.parametrize("word, out, want", [
    ("gnome", "GNOME Shell 51.0\n", (51, 0)),
    ("plasma", "kwin 6.8.1\n", (6, 8)),
    ("plasma", "kwin_wayland 6.9.0\n", (6, 9)),  # both forms: which one KWin prints wasn't seen here
    ("sway", "sway version 1.12\n", (1, 12)),
    ("sway", "sway version 1.10.1\n", (1, 10)),
])
def test_versions_are_read(monkeypatch, word, out, want):
    _versions(monkeypatch, {desktop.NEEDS[word][0]: out})
    assert desktop.version_of(word) == want


def test_readiness_names_what_stops_it(monkeypatch):
    _versions(monkeypatch, {"sway": "sway version 1.10.1\n"})
    old = desktop.readiness("sway", "apt")
    assert old.text == "sway here is 1.10; a session needs sway 1.12 or newer"
    missing = desktop.readiness("plasma", "dnf")
    assert missing.text == "KDE Plasma isn't installed here: a new session can't start it"
    assert missing.fix == "sudo dnf install @kde-desktop"
    _versions(monkeypatch, {"sway": "sway version 1.12.0\n"})
    assert desktop.readiness("sway", "apt") is None


def test_the_choice_as_the_session_manager_reads_it(tmp_path):
    assert desktop.chosen(tmp_path) is None
    desktop.choose(tmp_path, "sway")
    assert desktop.path(tmp_path).read_text(encoding="utf-8") == "sway\n" and desktop.chosen(tmp_path) == "sway"
    desktop.path(tmp_path).write_text("KDE  # mine\n", encoding="utf-8")
    assert desktop.chosen(tmp_path) == "plasma"


def test_the_command(home, monkeypatch, capsys):
    _versions(monkeypatch, {"sway": "sway version 1.12\n"})
    assert cli.main(["desktop"]) == 0
    assert "GNOME (the default)" in capsys.readouterr().out
    assert cli.main(["desktop", "sway"]) == 0
    out = capsys.readouterr().out
    assert f"Your next new session from the session manager: sway (written to {desktop.path(home)})." in out
    assert "It starts beside a desktop you already have" in out
    assert "the session manager isn't installed here" in out  # no record of one
    assert desktop.chosen(home) == "sway"
    assert cli.main(["desktop"]) == 0
    assert "Your next new session from the session manager: sway" in capsys.readouterr().out
    # plasma, not installed: the command for it
    monkeypatch.setattr(desktop, "readiness", lambda word, tool: None)
    record = rec.new(home / "system", mode="sesman", port=3388, server_version="1", kit_release="k")
    record.save()
    assert cli.main(["desktop", "gnome"]) == 0
    assert "Note:" not in capsys.readouterr().out


def test_soul_is_the_users_own_program(home, monkeypatch, capsys):
    assert cli.main(["desktop", "soul"]) == 0
    out = capsys.readouterr().out
    assert "uv tool install soul-desktop" in out and desktop.chosen(home) == "soul"
    program = home / desktop.SOUL
    program.parent.mkdir(parents=True)
    program.write_text("#!/bin/sh\n", encoding="utf-8")
    program.chmod(0o755)
    assert desktop.readiness("soul", "apt") is None
    assert "soul" not in desktop.BY_INSTALL


def test_kde_alias_and_unknown_words_are_not_accepted(capsys):
    for word in ("kde", "xfce"):
        with pytest.raises(SystemExit):
            cli.parser().parse_args(["desktop", word])


def test_doctor_says_the_desktop_and_what_stops_it(home, monkeypatch):
    _versions(monkeypatch, {"gnome-shell": "GNOME Shell 51.0\n"})
    checks = desktop.doctor_checks(home, "apt")
    assert [c.text for c in checks] == [
        "Desktop for a new session: GNOME (change it: uvx rdp-kit-server desktop gnome|plasma|sway|soul)"]
    desktop.choose(home, "plasma")
    checks = desktop.doctor_checks(home, "apt")
    assert checks[0].text.startswith("Desktop for a new session: KDE Plasma")
    assert checks[1].fix == "sudo apt install kde-plasma-desktop"
    desktop.path(home).write_text("xfce\n", encoding="utf-8")
    assert "says 'xfce', which the session manager doesn't know" in desktop.doctor_checks(home, "apt")[0].text


def test_installed_ready_picks_gnome_then_plasma_then_sway(monkeypatch):
    # GNOME first when it is installed
    _versions(monkeypatch, {"gnome-shell": "GNOME Shell 49.2\n", "kwin_wayland": "kwin_wayland 6.9\n",
                            "sway": "sway version 1.13\n"})
    assert desktop.installed_ready() == ("gnome", None)
    # no GNOME: Plasma before sway
    _versions(monkeypatch, {"kwin_wayland": "kwin_wayland 6.9\n", "sway": "sway version 1.13\n"})
    assert desktop.installed_ready() == ("plasma", None)
    # only sway
    _versions(monkeypatch, {"sway": "sway version 1.12\n"})
    assert desktop.installed_ready() == ("sway", None)


def test_installed_ready_reports_a_too_old_only_desktop_and_none(monkeypatch):
    _versions(monkeypatch, {"kwin_wayland": "kwin 6.3.4\n"})  # the only one installed is too old
    assert desktop.installed_ready() == (None, "plasma")
    _versions(monkeypatch, {})  # nothing installed
    assert desktop.installed_ready() == (None, None)


def test_new_session_desktop_without_a_login_desktop_uses_what_is_installed(home, monkeypatch):
    monkeypatch.delenv("XDG_CURRENT_DESKTOP", raising=False)  # no desktop in this login (e.g. ssh)
    _versions(monkeypatch, {"kwin_wayland": "kwin_wayland 6.9\n"})
    assert desktop.new_session_desktop(home, update_keeps=False) == ("plasma", "plasma", None)
    _versions(monkeypatch, {"sway": "sway version 1.12\n"})
    assert desktop.new_session_desktop(home, update_keeps=False) == ("sway", "sway", None)
    # GNOME is the session manager's default: it is named but no file is written
    _versions(monkeypatch, {"gnome-shell": "GNOME Shell 49\n", "kwin_wayland": "kwin_wayland 6.9\n"})
    assert desktop.new_session_desktop(home, update_keeps=False) == (None, "gnome", None)
    # nothing installed
    _versions(monkeypatch, {})
    assert desktop.new_session_desktop(home, update_keeps=False) == (None, None, None)
    # a too-old Plasma, alone, is reported but not written
    _versions(monkeypatch, {"kwin_wayland": "kwin 6.3.4\n"})
    assert desktop.new_session_desktop(home, update_keeps=False) == (None, None, "plasma")
    # a choice already made wins over everything
    _versions(monkeypatch, {"kwin_wayland": "kwin_wayland 6.9\n"})
    desktop.choose(home, "sway")
    assert desktop.new_session_desktop(home, update_keeps=False) == (None, "sway", None)


def test_new_session_desktop_prefers_this_logins_own_desktop(home, monkeypatch):
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "sway")  # a sway login, even with Plasma installed
    _versions(monkeypatch, {"kwin_wayland": "kwin_wayland 6.9\n", "sway": "sway version 1.13\n"})
    assert desktop.new_session_desktop(home, update_keeps=False) == ("sway", "sway", None)


def test_new_session_desktop_update_keeps_a_working_default_but_sets_one_when_there_is_none(home, monkeypatch):
    monkeypatch.delenv("XDG_CURRENT_DESKTOP", raising=False)  # ssh
    # an update whose user already has sessions: GNOME is installed, so the default works -> change nothing
    _versions(monkeypatch, {"gnome-shell": "GNOME Shell 49\n", "kwin_wayland": "kwin_wayland 6.9\n"})
    assert desktop.new_session_desktop(home, update_keeps=True) == (None, "gnome", None)
    # the same update, but GNOME isn't installed: the user gets nothing today, so write the installed one
    _versions(monkeypatch, {"kwin_wayland": "kwin_wayland 6.9\n"})
    assert desktop.new_session_desktop(home, update_keeps=True) == ("plasma", "plasma", None)
    # a first install (not an update) with no GNOME writes it too
    assert desktop.new_session_desktop(home, update_keeps=False) == ("plasma", "plasma", None)


def test_new_session_desktop_keeps_an_unreadable_gnome_on_update(home, monkeypatch):
    # freerdp-rev-g16 (2026-12-24): GNOME installed but its version can't be read (a timeout, a changed
    # output), with Plasma there too. An update must KEEP GNOME -- whoever gets GNOME today keeps it --
    # not write Plasma. version_of alone can't tell "not there" from "can't be read"; which() can.
    monkeypatch.delenv("XDG_CURRENT_DESKTOP", raising=False)  # ssh
    _versions(monkeypatch, {"gnome-shell": "garbled, no version here\n", "kwin_wayland": "kwin_wayland 6.9\n"})
    assert desktop.version_of("gnome") is None  # unreadable
    assert desktop.new_session_desktop(home, update_keeps=True) == (None, "gnome", None)
    # a readable, too-old GNOME is different: it is known too old, so the installed Plasma is written
    _versions(monkeypatch, {"gnome-shell": "GNOME Shell 44.0\n", "kwin_wayland": "kwin_wayland 6.9\n"})
    assert desktop.new_session_desktop(home, update_keeps=True) == ("plasma", "plasma", None)
