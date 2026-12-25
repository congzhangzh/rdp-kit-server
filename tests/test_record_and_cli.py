"""The record, and the commands when nothing is installed (no system changes)."""

import json
import sys
from pathlib import Path

import pytest

from rdp_kit_server import bundle, cli
from rdp_kit_server import record as rec
from rdp_kit_server.util import MARKER, Stop, copy_server, remove_tree


@pytest.fixture
def nowhere(tmp_path, monkeypatch):
    """Both record folders in tmp_path: nothing is installed."""
    monkeypatch.setattr(rec, "system_dir", lambda: tmp_path / "system")
    monkeypatch.setattr(rec, "user_dir", lambda: tmp_path / "user")
    return tmp_path


def test_the_record_is_saved_at_each_step_and_read_back(nowhere):
    r = rec.new(nowhere / "system", mode="sesman", port=3388, server_version="20261128.2",
                kit_release="20261128.1")
    r.save()
    r.add("dir", path="/opt/freerdp-host")
    r.add("unit", name="freerdp-shadow-sesman.service", scope="system")
    back = rec.load(nowhere / "system")
    assert back.items == r.items and back.mode == "sesman" and back.port == 3388
    assert json.loads((nowhere / "system" / "install.json").read_text(encoding="utf-8"))["kit_release"] == "20261128.1"
    assert [x.mode for x in rec.find()] == ["sesman"]
    rec.remove(back)
    assert not (nowhere / "system").exists() and rec.find() == []


def test_a_broken_record_says_where_it_is(nowhere):
    (nowhere / "system").mkdir()
    (nowhere / "system" / "install.json").write_text("{", encoding="utf-8")
    with pytest.raises(SystemExit, match="install.json"):
        rec.load(nowhere / "system")


def test_doctor_says_not_installed(nowhere, capsys):
    assert cli.main(["doctor"]) == 2
    assert "not installed" in capsys.readouterr().out
    assert cli.main(["doctor", "--json"]) == 2
    data = json.loads(capsys.readouterr().out)
    assert data["installed"] is False and data["checks"][0]["status"] == "off"


def test_uninstall_with_nothing_installed_changes_nothing(nowhere, capsys):
    assert cli.main(["uninstall"]) == 0
    assert "installed nothing" in capsys.readouterr().out


def test_install_refuses_3389(nowhere, capsys, tmp_path, monkeypatch):
    server = tmp_path / "server"
    server.mkdir()
    (server / "MANIFEST").write_text("FreeRDP's shadow server for Linux 20261128.2\n", encoding="utf-8")
    monkeypatch.setattr(bundle, "SERVER", server)
    if not sys.platform.startswith(("linux", "win32", "darwin")):
        pytest.skip("no platform module")
    assert cli.main(["install", "--port", "3389"]) == 2
    assert "3389 stays free" in capsys.readouterr().out


def test_the_plain_wheel_says_it_has_no_server(nowhere, capsys, tmp_path, monkeypatch):
    monkeypatch.setattr(bundle, "SERVER", tmp_path / "none")
    assert cli.main(["install"]) == 2
    assert "carries no server" in capsys.readouterr().out


def test_a_folder_is_removed_only_with_the_marker(tmp_path):
    source = tmp_path / "src"
    (source / "bin").mkdir(parents=True)
    (source / "bin" / "x").write_text("x", encoding="utf-8")
    target = tmp_path / "opt" / "freerdp-host"
    target.parent.mkdir()
    copy_server(source, target)
    assert (target / MARKER).exists() and (target / "bin" / "x").exists()
    copy_server(source, target)  # again: an update replaces it
    assert remove_tree(target) and not target.exists()
    hand = tmp_path / "hand"
    hand.mkdir()
    assert not remove_tree(hand) and hand.exists()
    with pytest.raises(Stop, match="did not put it there"):
        copy_server(source, hand)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux units")
def test_the_units_take_another_port():
    from rdp_kit_server.linux import with_listen
    from rdp_kit_server.listen import Listen
    unit = "ExecStart=freerdp-shadow-sesman --bind 127.0.0.1 --port 3388 --headless"
    assert "--port 4000 " in with_listen(unit, Listen(port=4000))
    assert "/port:4000 " in with_listen("ExecStart=cli /bind-address:127.0.0.1 /port:3388 /sec:tls",
                                        Listen(port=4000))


def test_state_items_and_their_removal(tmp_path):
    from rdp_kit_server import record as rec

    home = tmp_path / "home"
    home.mkdir()
    state = home / ".config" / "freerdp" / "shadow"
    items = rec.state_items(home, state)
    assert items == [("emptydir", str(home / ".config")), ("emptydir", str(home / ".config" / "freerdp")),
                     ("state", str(state))]
    state.mkdir(parents=True)
    (state / "shadow.key").write_text("k", encoding="utf-8")
    assert rec.state_items(home, state) == []  # there already: not ours
    (home / ".config" / "other").mkdir()  # something else of the user's beside it
    for kind, path in reversed(items):
        rec.remove_state(kind, Path(path))
    assert not state.exists() and not (home / ".config" / "freerdp").exists()
    assert (home / ".config" / "other").exists()


def test_uninstall_keeps_the_administrators_shadow_conf(tmp_path):
    """The server makes only its certificate in its folder; shadow.conf (the USB switch, the
    camera) is its administrator's: uninstall removes the certificate and keeps the rest."""
    from rdp_kit_server import record as rec

    home = tmp_path / "home"
    home.mkdir()
    state = home / ".config" / "freerdp" / "shadow"
    items = rec.state_items(home, state)
    state.mkdir(parents=True)  # the server's first start; encode-floor.txt: kit 20261205.3's floor verdicts
    for name in ("shadow.crt", "shadow.key", "encode-floor.txt"):
        (state / name).write_text("x", encoding="utf-8")
    (state / "shadow.conf").write_text("FREERDP_SHADOW_USB=on\n", encoding="utf-8")  # the admin's
    said = [rec.undo_state(kind, Path(path)) for kind, path in reversed(items)]
    assert (state / "shadow.conf").read_text(encoding="utf-8") == "FREERDP_SHADOW_USB=on\n"
    assert sorted(p.name for p in state.iterdir()) == ["shadow.conf"]  # CI run 47502135693 left encode-floor.txt
    assert said[0] == f"   kept {state}: shadow.conf (yours; the server's certificate removed)"
    assert said[1:] == [None, None]  # ~/.config/freerdp and ~/.config stay, not empty

    # without it, the folder and the parents it made go, as before
    for name in ("shadow.crt", "shadow.key", "encode-floor.txt"):
        (state / name).write_text("x", encoding="utf-8")
    (state / "webtransport").mkdir()  # FreeRDP 20261206.5's WebTransport certificates (CI run 47685787353 left them)
    for name in ("hashes.json", "wt-1796582115.pem"):
        (state / "webtransport" / name).write_text("x", encoding="utf-8")
    (state / "shadow.conf").unlink()
    said = [rec.undo_state(kind, Path(path)) for kind, path in reversed(items)]
    assert said == [f"== removed {state} (the server's own certificate)", None, None]
    assert not (home / ".config").exists()


def test_uninstall_takes_the_servers_lock_file_too(tmp_path):
    """The server's .lock beside its certificate (kit 20261225.3) kept the folder after uninstall, as the owner's own;
    the next install then found it there and left the certificate too (CI run 51797937794)."""
    from rdp_kit_server import record as rec

    home = tmp_path / "home"
    home.mkdir()
    state = home / ".config" / "freerdp" / "shadow"
    items = rec.state_items(home, state)
    state.mkdir(parents=True)
    for name in ("shadow.crt", "shadow.key", "encode-floor.txt", ".lock"):
        (state / name).write_text("", encoding="utf-8")
    (state / "shadow.conf").write_text("FREERDP_SHADOW_USB=on\n", encoding="utf-8")
    said = [rec.undo_state(kind, Path(path)) for kind, path in reversed(items)]
    assert said[0] == f"   kept {state}: shadow.conf (yours; the server's certificate removed)"
    (state / "shadow.conf").unlink()
    (state / ".lock").touch()
    for kind, path in reversed(items):
        rec.undo_state(kind, Path(path))
    assert not (home / ".config").exists()


def test_the_readme_names_the_same_client_as_the_hint():
    """B4b: the client is rdp-kit-client (once freerdp-tk); the hint and the README name it
    together, and the old name is gone from both."""
    from rdp_kit_server import CLIENT_HINT

    readme = (Path(__file__).parent.parent / "README.md").read_text(encoding="utf-8")
    assert CLIENT_HINT == "uvx rdp-kit-client"
    assert readme.count(f"`{CLIENT_HINT}`") == 4  # once per language
    assert "freerdp-tk" not in readme


def test_an_update_records_the_rdp_kit_server_that_made_it(nowhere, monkeypatch):
    r = rec.new(nowhere / "system", mode="sesman", port=3388, server_version="1", kit_release="k1")
    r.tool_version = "20261129.3"  # the one that installed it
    r.save()
    back = rec.load(nowhere / "system")
    back.updating_to("2", "k2")
    back.save()
    again = rec.load(nowhere / "system")
    assert (again.server_version, again.kit_release, again.tool_version) == ("2", "k2", rec.__version__)
    assert again.installed == r.installed  # when it was first installed stays



@pytest.mark.skipif(sys.platform == "win32", reason="Unix's sbin folders")
def test_run_finds_the_systems_tools_off_a_users_path(monkeypatch, tmp_path):
    """Debian and Ubuntu keep modinfo, modprobe, groupadd, usermod, ufw… in /usr/sbin, which a user's
    PATH doesn't have: install --dry-run and doctor run as the user (the product owner's live check of
    20261202.1: "--enable-camera needs the v4l2loopback module, which isn't installed" while it was)."""
    from rdp_kit_server import util

    sbin = tmp_path / "sbin"
    sbin.mkdir()
    tool = sbin / "rdpkit-sbin-only"
    tool.write_text("#!/bin/sh\necho found \"$@\"\n", encoding="utf-8")
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))  # no sbin, nothing at all
    monkeypatch.setattr(util, "SBIN", (str(sbin),))
    assert util.which("rdpkit-sbin-only") == str(tool)
    done = util.run(["rdpkit-sbin-only", "x"], quiet=True)
    assert done.returncode == 0 and done.stdout == "found x\n"
    assert util.which("no-such-tool-anywhere") is None
    assert util.run(["no-such-tool-anywhere"], check=False).returncode == 127


def test_doctor_dates_an_update_by_its_own_day_not_the_first_installs(nowhere, monkeypatch):
    """The product owner, 2026-12-03: doctor said "by rdp-kit-server 20261203.2 on 2026-11-29", the first
    install's date beside the update's version (20261203.2 didn't exist on 11-29)."""
    r = rec.new(nowhere / "system", mode="sesman", port=3388, server_version="1", kit_release="k1",
                tool_version="20261202.4", installed="2026-11-29 10:00:00 +0000")
    assert r.history() == "by rdp-kit-server 20261202.4 on 2026-11-29"  # a first install: as before
    r.save()
    back = rec.load(nowhere / "system")
    monkeypatch.setattr(rec, "__version__", "20261203.2")
    monkeypatch.setattr(rec.time, "strftime", lambda fmt, *a: "2026-12-03 09:00:00 +0000")
    back.updating_to("2", "k2")
    back.save()
    again = rec.load(nowhere / "system")
    assert again.updated == "2026-12-03 09:00:00 +0000" and again.installed == "2026-11-29 10:00:00 +0000"
    assert again.history() == ("installed on 2026-11-29; updated on 2026-12-03 by rdp-kit-server 20261203.2 "
                               "(from 20261202.4)")
    # an update made before records kept its date: its version and where it came from, no date
    again.updated = ""
    assert again.history() == "installed on 2026-11-29; updated by rdp-kit-server 20261203.2 (from 20261202.4)"
    # the same rdp-kit-server again (a new option): its own day, nothing to come from
    plain = rec.Record(mode="sesman", port=3388, server_version="1", kit_release="k", tool_version="20261203.2",
                       installed="2026-11-29 10:00:00 +0000", updated="2026-12-03 09:00:00 +0000")
    assert plain.history() == "installed on 2026-11-29; updated on 2026-12-03 by rdp-kit-server 20261203.2"
    # a record older than this field loads without an update date
    (nowhere / "old").mkdir()
    (nowhere / "old" / "install.json").write_text(json.dumps(
        {"mode": "sesman", "port": 3388, "server_version": "1", "kit_release": "k", "tool_version": "20261203.2",
         "updated_from": "20261202.4", "installed": "2026-11-29 10:00:00 +0000", "items": []}), encoding="utf-8")
    assert rec.load(nowhere / "old").history() == ("installed on 2026-11-29; updated by rdp-kit-server 20261203.2 "
                                                  "(from 20261202.4)")
