"""An update prints what changed for this computer (C12, Boss Cong's rule 2026-12-01): the marked
bullets of the release notes after the version it had, up to this one."""

from __future__ import annotations

from rdp_kit_server import cli, notes
from rdp_kit_server import record as rec

TEXT = """# notes

## 20261201.3

- **New thing for Linux:** a long line
  that goes on. <!-- on update: linux -->
- **Not for an update:** nothing to say.

## 20261201.2

- **Windows and macOS changed:** this. <!-- on update: windows, macos -->

## 20261201.1

- **Everyone:** that. <!-- on update -->

## 20261130.9

- **Old:** before. <!-- on update -->
"""


def test_the_marked_bullets_after_the_old_version_up_to_the_new():
    assert notes.update_lines("20261130.9", "20261201.3", "linux", TEXT) == [
        "Everyone: that.", "New thing for Linux: a long line that goes on."]
    assert notes.update_lines("20261130.9", "20261201.3", "macos", TEXT) == [
        "Everyone: that.", "Windows and macOS changed: this."]
    assert notes.update_lines("20261201.1", "20261201.2", "windows", TEXT) == ["Windows and macOS changed: this."]
    assert notes.update_lines("20261201.3", "20261201.3", "linux", TEXT) == []


def test_a_dev_build_takes_every_later_section_and_an_unknown_old_version_none():
    assert notes.update_lines("20261201.1", "0.0.1.dev4+g92076f808", "linux", TEXT) == [
        "New thing for Linux: a long line that goes on."]
    assert notes.update_lines("20261201.1.dev2+gabc", "20261201.3", "linux", TEXT) == [
        "New thing for Linux: a long line that goes on."]
    assert notes.update_lines("0.0.1.dev4", "20261201.3", "linux", TEXT) == []


def test_the_shipped_notes_parse_and_their_marks_stay_off_the_page():
    text = notes.NOTES.read_text(encoding="utf-8")
    assert notes.update_lines("20261130.13", "20261130.15", "linux")
    for line in notes.update_lines("20261130.1", "29991231.1", "linux", text):
        assert "<!--" not in line and "**" not in line


def test_install_prints_them_after_an_update(monkeypatch, capsys, tmp_path):
    from rdp_kit_server import bundle

    server = tmp_path / "server"
    server.mkdir()
    (server / "MANIFEST").write_text("FreeRDP's shadow server 20261201.1\n", encoding="utf-8")
    monkeypatch.setattr(bundle, "SERVER", server)
    monkeypatch.setattr(cli.sys, "platform", "win32")
    old = rec.new(tmp_path / "system", mode="service", port=3388, server_version="1", kit_release="k",
                  tool_version="20261130.9")
    old.save()

    class Elsewhere:
        needs_admin = staticmethod(lambda mode: True)
        why_admin = staticmethod(lambda mode, port, headless_user: [])
        record_dir = staticmethod(lambda mode: tmp_path / "system")
        connect_lines = staticmethod(lambda record: [])

    monkeypatch.setattr(cli, "plat", lambda: Elsewhere)
    monkeypatch.setattr(cli, "is_admin", lambda: False)
    monkeypatch.setattr(cli, "run_as_admin", lambda inner, why: 0)
    monkeypatch.setattr(cli, "__version__", "20261201.3")
    monkeypatch.setattr(notes, "NOTES", tmp_path / "notes.md")
    (tmp_path / "notes.md").write_text(TEXT, encoding="utf-8")
    assert cli.main(["install"]) == 0
    out = capsys.readouterr().out
    assert "What changed for you since 20261130.9:\n  - Everyone: that.\n  - Windows and macOS changed: this.\n" in out
    # a first install says nothing of the kind
    (tmp_path / "system" / "install.json").unlink()
    assert cli.main(["install"]) == 0
    assert "What changed" not in capsys.readouterr().out
