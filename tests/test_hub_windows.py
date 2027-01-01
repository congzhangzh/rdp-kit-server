"""`rdp-kit-server hub join` on Windows: the service, its account and folder, and what is left after leave and
uninstall. sc.exe and icacls.exe are stand-ins that note how they were called; the program is test_hub.py's."""

from __future__ import annotations

import subprocess
import sys

import pytest

if not sys.platform.startswith("linux"):
    pytest.skip("the stand-in for the program is a shell script", allow_module_level=True)

from test_hub import PROGRAM

from rdp_kit_server import bundle, cli, hub, hub_windows
from rdp_kit_server import record as rec


def put_program(folder):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / hub_windows.PROGRAM).write_text(PROGRAM, encoding="utf-8")
    (folder / hub_windows.PROGRAM).chmod(0o755)
    return folder / "calls"


@pytest.fixture
def here(monkeypatch, tmp_path):
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "pf"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(rec, "system_dir", lambda: hub._base("system"))  # conftest.py's, never a real one
    monkeypatch.setattr(bundle, "SERVER", tmp_path / "bundle")
    monkeypatch.setattr(hub, "_keeper", lambda: hub_windows)
    monkeypatch.setattr(hub, "is_admin", lambda: True)
    put_program(tmp_path / "bundle")
    rec.new(rec.system_dir(), mode="service", port=3388, server_version="1", kit_release="k").save()

    class Here:
        command = ""  # the service's
        state = "1"
        asked: list = []
        root = tmp_path
        calls = put_program(tmp_path / "pf" / "rdp-kit-server" / "server")

    box = Here()
    box.asked = []

    def run(cmd, check=True, quiet=False):
        box.asked.append(cmd)
        out, code = "", 0
        if cmd[0] == "sc.exe":
            if cmd[1] in ("create", "config") and "binPath=" in cmd:
                box.command = cmd[cmd.index("binPath=") + 1]
            box.state = {"start": "4", "stop": "1"}.get(cmd[1], box.state)
            if cmd[1] == "delete":
                box.command = ""
            if cmd[1] == "query":  # a German Windows: other names, the same places
                code = 0 if box.command else 1060
                out = (f"\nSERVICE_NAME: rdp-kit-hub \n        TYP                : 10  WIN32_OWN_PROCESS  \n"
                       f"        STATUS             : {box.state}  RUNNING \n")
        return subprocess.CompletedProcess(cmd, code, out, "")

    monkeypatch.setattr(hub_windows, "run", run)
    monkeypatch.setattr(hub_windows, "_command", lambda: box.command)
    return box


def files(root):
    return sorted(p.name for p in (root / "pf" / "rdp-kit-server" / "hub").rglob("*") if p.is_file())


def test_the_accounts_number_is_windows_own():
    # a service everybody knows, and its number on every Windows
    assert hub_windows._sid("TrustedInstaller") == \
        "*S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464"


def test_join(here, capsys):
    assert cli.main(["hub", "join", "hub.example", "c0de", "--name", "office"]) == 0
    top = here.root / "pf" / "rdp-kit-server" / "hub"
    for part in (f"{top / 'freerdp-session-hub.exe'} --service {top / 'data' / 'log.txt'}",
                 f"computer {top / 'data'} hub.example 3395 127.0.0.1 3388"):
        assert part in here.command.replace('"', "")
    (made,) = [c for c in here.asked if c[:2] == ["sc.exe", "create"]]
    assert made[made.index("obj=") + 1] == r"NT SERVICE\rdp-kit-hub" and made[made.index("start=") + 1] == "auto"
    closed, opened = [c for c in here.asked if c[0] == "icacls.exe"]
    assert "/inheritance:r" in closed and not any("S-1-1-0" in w or "S-1-5-32-545" in w for w in closed + opened)
    assert here.asked.index(closed) < here.asked.index(made)  # before the key is written
    assert opened[-1] == hub_windows._sid() + ":(OI)(CI)M"
    assert hub.joined("system")["label"] == "office (482 913 007)"
    assert "the service rdp-kit-hub" in capsys.readouterr().out
    assert [c.status for c in hub.checks()] == ["ok"]
    here.state = "1"
    assert hub.checks()[0].status == "fix" and "sc.exe start" in hub.checks()[0].fix


def test_leave_keeps_the_key_and_uninstall_nothing(here, capsys):
    assert cli.main(["hub", "join", "hub.example", "c0de"]) == 0
    assert cli.main(["hub", "leave"]) == 0
    assert here.command == "" and files(here.root) == ["line.key"]
    assert hub.uninstall() == (0, True)
    assert not (here.root / "pf" / "rdp-kit-server" / "hub").exists()
    assert hub.uninstall() == (0, False)


def test_a_hub_that_says_no_leaves_nothing(here, capfd):
    assert cli.main(["hub", "join", "hub.example:3399", "c0de"]) == 1
    assert "The hub's list is full." in "".join(capfd.readouterr())
    assert here.command == "" and not (here.root / "pf" / "rdp-kit-server" / "hub").exists()


def test_somebody_elses_service_stays(here, capsys):
    here.command = r"C:\other.exe"
    assert cli.main(["hub", "join", "hub.example", "c0de"]) == 2
    assert "not rdp-kit-server's" in capsys.readouterr().out
    assert not here.calls.exists() and hub.joined("system") is None  # the hub was not asked
    hub_windows.remove()
    assert here.command == r"C:\other.exe"


def test_an_update_restarts_it_and_a_version_without_a_hub_stops_it(here, capsys):
    assert cli.main(["hub", "join", "hub.example", "c0de"]) == 0
    here.asked.clear()
    hub.follow("service")
    words = [c[1] for c in here.asked if c[0] == "sc.exe" and c[1] != "query"]
    assert words == ["stop", "config", "description", "failure", "failureflag", "start"] and here.state == "4"
    program = here.calls.parent / hub_windows.PROGRAM
    program.unlink()
    hub.follow("service")
    assert here.state == "1" and ["sc.exe", "config", "rdp-kit-hub", "start=", "disabled"] in here.asked
    put_program(here.calls.parent)
    hub.follow("service")
    assert here.state == "4"


def test_the_hub_itself_is_for_linux_for_now(here, capsys):
    for words in (["hub"], ["hub", "invite", "app"], ["hub", "list"], ["hub", "remove", "x"]):
        assert cli.main(words) == 2
        assert "runs on a Linux computer for now" in capsys.readouterr().out
