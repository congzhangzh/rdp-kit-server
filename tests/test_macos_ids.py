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
    assert "is not loaded" in checks["running"].text


def test_install_refuses_a_hand_install_of_the_old_id(monkeypatch, tmp_path):
    old = tmp_path / "org.freerdp.shadow.agent.plist"
    old.write_text("<plist/>", encoding="utf-8")
    for name in ("APP", "DAEMON_PLIST", "AGENT_PLIST", "LEGACY_DAEMON_PLIST"):
        monkeypatch.setattr(macos, name, tmp_path / f"absent-{name}")
    monkeypatch.setattr(macos, "LEGACY_AGENT_PLIST", old)
    monkeypatch.setattr(macos, "record_dir", lambda mode: tmp_path / "rec")
    with pytest.raises(Stop, match="org.freerdp.shadow.agent.plist is there"):
        macos.install("daemon", 3388, server=None)  # type: ignore[arg-type]
