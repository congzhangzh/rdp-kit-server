"""macOS: the move of the ids (org.freerdp.shadow -> io.github.congzhangzh.freerdp-shadow).

doctor's "running" check and install's precheck must know an install of either id. Runs on
any OS: launchctl/pgrep are stubbed, the plist paths point into a temporary folder.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from rdp_kit_server import macos
from rdp_kit_server import record as rec
from rdp_kit_server.util import Stop


def test_the_ids():
    assert macos.DAEMON == "io.github.congzhangzh.freerdp-shadow.daemon"
    assert macos.AGENT == "io.github.congzhangzh.freerdp-shadow.agent"
    assert macos.LEGACY_DAEMON == "org.freerdp.shadow.daemon"
    assert macos.AGENT in macos.GRANTS and "org.freerdp" not in macos.GRANTS


def _doctor(monkeypatch, tmp_path: Path, *, loaded: set[str], root_server: bool, legacy_plist: bool):
    legacy = tmp_path / "org.freerdp.shadow.daemon.plist"
    if legacy_plist:
        legacy.write_text("<plist/>", encoding="utf-8")
    monkeypatch.setattr(macos, "LEGACY_DAEMON_PLIST", legacy)
    monkeypatch.setattr(macos, "_loaded", lambda target: target in loaded)

    def run(cmd, check=True, quiet=False, timeout=None):
        code = 0 if (cmd[0] == "pgrep" and root_server) else 1
        return subprocess.CompletedProcess(cmd, code, "", "")

    monkeypatch.setattr(macos, "run", run)
    monkeypatch.setattr(macos, "listens", lambda port, host="127.0.0.1": False)
    record = rec.Record(mode="daemon", port=3388, server_version="1", kit_release="k", path=tmp_path / "r.json")
    return {c.id: c for c in macos.doctor(record, None)}


def test_doctor_new_install_runs(monkeypatch, tmp_path):
    checks = _doctor(monkeypatch, tmp_path, loaded={f"system/{macos.DAEMON}"}, root_server=True, legacy_plist=False)
    assert checks["running"].status == "ok"
    assert checks["running"].text == "the server is running as a LaunchDaemon, and starts with the Mac"


def test_doctor_new_install_seen_without_root(monkeypatch, tmp_path):
    # launchctl print system may want root; the root server process is enough
    checks = _doctor(monkeypatch, tmp_path, loaded=set(), root_server=True, legacy_plist=False)
    assert checks["running"].status == "ok"


def test_doctor_names_an_older_install(monkeypatch, tmp_path):
    for loaded in ({f"system/{macos.LEGACY_DAEMON}"}, set()):
        checks = _doctor(monkeypatch, tmp_path, loaded=loaded, root_server=True, legacy_plist=True)
        assert checks["running"].status == "fix"
        assert "an older install (org.freerdp.shadow)" in checks["running"].text
        assert "uvx rdp-kit-server install" in checks["running"].text


def test_doctor_nothing_running(monkeypatch, tmp_path):
    checks = _doctor(monkeypatch, tmp_path, loaded=set(), root_server=False, legacy_plist=False)
    assert checks["running"].status == "fix"
    assert checks["running"].text == "the server isn't loaded, so nothing listens"
    assert checks["running"].fix.startswith("uvx rdp-kit-server restart   (why it stopped: ")


def test_install_takes_over_a_hand_install_of_the_kits_ids_unless_a_client_is_on(monkeypatch, tmp_path, capsys):
    """The kit's own daemon mode, installed by hand (here the old id's agent): the kit's
    install-daemon.sh replaces it; install only checks no client is connected (the release
    manager, 2026-12-01). An app that isn't the kit's is refused with the commands."""
    old = tmp_path / "org.freerdp.shadow.agent.plist"
    old.write_text("<plist/>", encoding="utf-8")
    for name in ("APP", "DAEMON_PLIST", "AGENT_PLIST", "LEGACY_DAEMON_PLIST"):
        monkeypatch.setattr(macos, name, tmp_path / f"absent-{name}")
    monkeypatch.setattr(macos, "LEGACY_AGENT_PLIST", old)
    netstat = ["tcp4  0  0  127.0.0.1.3388  127.0.0.1.50123  ESTABLISHED\n"]
    monkeypatch.setattr(macos, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, netstat[0], ""))
    with pytest.raises(Stop, match="has a client connected on port 3388: disconnect, then run install again"):
        macos.take_over([old])
    netstat[0] = "tcp4  0  0  127.0.0.1.3388  *.*  LISTEN\n"
    assert macos.take_over([old]) == [old]  # the line comes after install-daemon.sh replaced it
    app = tmp_path / "Other.app"
    app.mkdir()
    monkeypatch.setattr(macos, "APP", app)
    monkeypatch.setattr(macos, "_bundle_id", lambda path: "com.example.other")
    with pytest.raises(Stop, match="did not install it"):
        macos.take_over([app])


def test_macos_netstat_parse():
    assert macos.established_on(3388, "tcp4  0  0  127.0.0.1.3388  127.0.0.1.50123  ESTABLISHED\n")
    assert not macos.established_on(3388, "tcp4  0  0  127.0.0.1.3388  *.*  LISTEN\n")
    assert not macos.established_on(3388, "tcp4  0  0  127.0.0.1.50123  127.0.0.1.3388  ESTABLISHED\n")
