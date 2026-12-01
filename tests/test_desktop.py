"""`rdp-kit-server desktop gnome|plasma|sway` (C6): the session manager's desktop for your next new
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
    assert "A session you already have keeps its desktop" in out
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


def test_kde_alias_and_unknown_words_are_not_accepted(capsys):
    for word in ("kde", "xfce"):
        with pytest.raises(SystemExit):
            cli.parser().parse_args(["desktop", word])


def test_doctor_says_the_desktop_and_what_stops_it(home, monkeypatch):
    _versions(monkeypatch, {"gnome-shell": "GNOME Shell 51.0\n"})
    checks = desktop.doctor_checks(home, "apt")
    assert [c.text for c in checks] == [
        "Desktop for a new session: GNOME (change it: uvx rdp-kit-server desktop gnome|plasma|sway)"]
    desktop.choose(home, "plasma")
    checks = desktop.doctor_checks(home, "apt")
    assert checks[0].text.startswith("Desktop for a new session: KDE Plasma")
    assert checks[1].fix == "sudo apt install kde-plasma-desktop"
    desktop.path(home).write_text("xfce\n", encoding="utf-8")
    assert "says 'xfce', which the session manager doesn't know" in desktop.doctor_checks(home, "apt")[0].text
