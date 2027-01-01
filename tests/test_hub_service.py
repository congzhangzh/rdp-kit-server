"""`rdp-kit-server hub install`, `hub status`, `hub uninstall`: the hub as a service. systemctl and journalctl are
stand-ins that remember whether the unit runs; the program is test_hub.py's."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys

import pytest

if not sys.platform.startswith("linux"):
    pytest.skip("the session hub itself is Linux only for now", allow_module_level=True)

from test_hub import here, put_program  # noqa: F401  (here: a fixture)

from rdp_kit_server import bundle, cli, hub, linux
from rdp_kit_server import hub_service as svc
from rdp_kit_server import record as rec


@pytest.fixture
def box(here, monkeypatch):  # noqa: F811
    """This test is root; what would have asked for a password is noted."""
    svc.UNITS.mkdir(parents=True)
    here.on = False
    here.comes_up = True
    here.asked_root = []
    here.journal = ""
    real = svc.run

    def run(cmd, **how):
        if cmd[0] not in ("systemctl", "journalctl"):
            return real(cmd, **how)
        here.asked.append(" ".join(cmd))
        out = ""
        if cmd[1] == "restart":
            here.on = here.comes_up
        elif cmd[1] in ("stop", "disable"):
            here.on = False
        elif cmd[1] == "is-active":
            out = "active" if here.on else "inactive"
        elif cmd[1] == "show":
            out = "i1" if "--value" in cmd else \
                f"ActiveState={'active' if here.on else 'failed'}\nActiveEnterTimestamp=Thu 12:00"
        elif cmd[0] == "journalctl":
            out = here.journal
        return subprocess.CompletedProcess(cmd, 0, out, "")

    monkeypatch.setattr(svc, "run", run)
    monkeypatch.setattr(svc, "_has_systemd", lambda: True)
    monkeypatch.setattr(svc, "_as_service", dict)
    monkeypatch.setattr(svc, "is_admin", lambda: True)
    monkeypatch.setattr(svc, "_taken", lambda bind, port: None)
    monkeypatch.setattr(svc, "wait_listens", lambda port, seconds, host: here.on)
    monkeypatch.setattr(svc, "run_as_admin", lambda args, why: here.asked_root.append(args) or 0)
    return here


def keyboard(monkeypatch, answer: str | None) -> None:
    monkeypatch.setattr(sys.stdin, "isatty", lambda: answer is not None, raising=False)
    monkeypatch.setattr("builtins.input", lambda prompt: answer)


def terminal_hub(**files):
    """A hub that ran in the terminal: its folder."""
    own = rec.user_dir() / "hub"
    (own / "web").mkdir(parents=True)
    for name, text in {"line.key": "old key", "line.crt": "crt", "devices": "d", "ids": "i", "codes": "c",
                       "running": "", "lock": "", "web/pages": "p", "ids.new": "half", **files}.items():
        (own / name).write_text(text, encoding="utf-8")
    return own


def listing(folder):
    return {str(p.relative_to(folder)): p.read_text(encoding="utf-8") for p in folder.rglob("*") if p.is_file()}


def nothing_left():
    return not svc.OPT.exists() and not (svc.UNITS / svc.UNIT).exists() and not os.path.lexists(svc.STATE) \
        and not list(svc.STATE.parent.glob("*"))


def test_install_then_the_whole_line(box, capsys):
    assert cli.main(["hub", "install", "--address", "hub.example.org"]) == 0
    out = capsys.readouterr().out
    assert "port 3395, UDP and TCP" in out and "No firewall rule was made" in out
    assert box.on and f"systemctl enable {svc.UNIT}" in box.asked
    assert svc.info() == {"version": svc.__version__, "bind": hub.default_bind(), "port": 3395,
                          "address": ["hub.example.org", 3395]}
    assert cli.main(["hub", "invite", "app"]) == 0
    assert "\n    uvx rdp-kit-client hub join hub.example.org c0de\n" in capsys.readouterr().out
    assert cli.main(["hub", "invite", "computer"]) == 0
    assert "\n    uvx rdp-kit-server hub join hub.example.org c0de\n" in capsys.readouterr().out
    assert cli.main(["hub", "invite", "web"]) == 0  # the address is known
    assert (svc.OPT / "calls").read_text(encoding="utf-8").splitlines()[-1] == \
        "--ours uvx rdp-kit-server hub invite . web hub.example.org:3395 https://congzhangzh.github.io/freerdp-web/"


def test_no_address_is_ever_guessed(box, capsys):
    assert cli.main(["hub", "install"]) == 0
    assert "only you know" in capsys.readouterr().out and svc.address() is None
    assert cli.main(["hub", "invite", "app"]) == 0
    out = capsys.readouterr().out
    assert "hub join <hub> c0de" in out and "hub install --address" in out
    assert cli.main(["hub", "invite", "web"]) == 2


@pytest.mark.parametrize("typed, port, line", [
    ("hub.example", 3395, "hub.example"), ("hub.example", 4000, "hub.example:4000"),
    ("hub.example:5000", 4000, "hub.example:5000"), ("2001:db8::7", 3395, "2001:db8::7"),
    ("2001:db8::7", 4000, "[2001:db8::7]:4000")])
def test_the_address_as_the_others_type_it(box, typed, port, line):
    assert cli.main(["hub", "install", "--address", typed, "--port", str(port)]) == 0
    assert svc.address() == line and hub.place(line)[1] == svc.info()["address"][1]


@pytest.mark.parametrize("words, said", [
    (["--address", "x;reboot"], "is no address"), (["--address", "$(id)"], "is no address"),
    (["--port", "443"], "from 1024"), (["--bind", "office"], "an IP address")])
def test_what_is_refused(box, capsys, words, said):
    assert cli.main(["hub", "install", *words]) == 2
    assert said in capsys.readouterr().out and nothing_left()


def test_dry_run_changes_nothing(box, capsys):
    own = terminal_hub()
    assert cli.main(["hub", "install", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert str(own) in out and "Nothing was changed" in out and nothing_left()
    assert not any("enable" in a or "restart" in a for a in box.asked)


def test_port_and_address_stay_when_not_named(box):
    assert cli.main(["hub", "--port", "3400", "install", "--bind", "127.0.0.1", "--address", "h"]) == 0
    assert cli.main(["hub", "install"]) == 0
    assert (svc.info()["port"], svc.info()["bind"], svc.info()["address"]) == (3400, "127.0.0.1", ["h", 3400])


def test_a_new_address_alone_breaks_no_desktop_off(box, capsys):
    cli.main(["hub", "install"])
    box.asked.clear()
    capsys.readouterr()
    assert cli.main(["hub", "install", "--address", "h"]) == 0
    assert not any("restart" in a for a in box.asked) and svc.address() == "h"
    assert svc.BREAKS not in capsys.readouterr().out
    assert cli.main(["hub", "install", "--port", "3400"]) == 0
    out = capsys.readouterr().out
    assert svc.BREAKS in out and "the port was 3395" in out and any("restart" in a for a in box.asked)


def test_a_taken_port_is_said_before_anything(box, monkeypatch):
    monkeypatch.undo()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        with pytest.raises(svc.Stop, match=r"\(UDP\) is in use"):
            svc._taken("127.0.0.1", s.getsockname()[1])


# --- a hub that ran in the terminal ------------------------------------------------------------------


def test_a_hub_from_the_terminal_keeps_key_list_and_ids(box, capsys):
    own = terminal_hub()
    was = listing(own)
    assert cli.main(["hub", "install"]) == 0
    assert str(own) in capsys.readouterr().out and listing(own) == was
    assert listing(svc.STATE) == {k: v for k, v in was.items() if k not in ("running", "lock", "ids.new")}
    assert all(p.stat().st_mode & 0o077 == 0 for p in (svc.STATE, *svc.STATE.rglob("*")))


def test_a_copy_that_fails_halfway_leaves_no_half_hub(box, capsys):
    own = terminal_hub()
    (own / "zzz").symlink_to("/etc/passwd")  # after the key in the folder's order; nor is a link followed
    assert cli.main(["hub", "install"]) == 2
    assert "Nothing of it stays here" in capsys.readouterr().out and nothing_left() and not box.on


def test_one_that_does_not_start_leaves_nothing(box, capsys):
    box.comes_up = False
    assert cli.main(["hub", "install"]) == 2
    assert "did not start" in capsys.readouterr().out and nothing_left()


def test_a_change_that_does_not_start_is_taken_back(box, monkeypatch):
    cli.main(["hub", "install"])
    unit = (svc.UNITS / svc.UNIT).read_text(encoding="utf-8")
    monkeypatch.setattr(svc, "wait_listens", lambda port, seconds, host: port == 3395)
    assert cli.main(["hub", "install", "--port", "3400"]) == 2
    assert svc.info()["port"] == 3395 and (svc.UNITS / svc.UNIT).read_text(encoding="utf-8") == unit and box.on
    assert (svc.STATE / "line.key").exists()


def test_never_two_hubs_on_one_key(box, capsys, monkeypatch):
    own = terminal_hub()
    lock = hub._lock(own)  # it runs in the terminal
    assert cli.main(["hub", "install"]) == 2
    assert "runs in a terminal" in capsys.readouterr().out and nothing_left()
    os.close(lock)
    monkeypatch.setattr(hub.os, "execv", lambda *a: pytest.fail("a second hub"))
    seen = []
    real = svc.apply
    monkeypatch.setattr(svc, "apply", lambda *a: seen.append(hub._lock(own)) or real(*a))
    assert cli.main(["hub", "install"]) == 0 and seen == [None]  # held while the other one starts
    capsys.readouterr()
    assert cli.main(["hub"]) == 0
    out = capsys.readouterr().out
    assert "no second one starts" in out and "on, since Thu 12:00" in out


def test_the_terminal_hub_names_install(box, monkeypatch, capsys):
    monkeypatch.setattr(hub.os, "execv", lambda program, words: box.asked.append(words))
    cli.main(["hub", "--port", "3400"])
    assert f"{hub.OURS} install" in capsys.readouterr().out
    assert box.asked[-1][-4:] == ["hub", str(rec.user_dir() / "hub"), hub.default_bind(), "3400"]


# --- the service's account and the person's ------------------------------------------------------------


def test_the_unit_has_an_account_of_its_own_and_no_rights(box):
    cli.main(["hub", "install"])
    unit = (svc.UNITS / svc.UNIT).read_text(encoding="utf-8").splitlines()
    for line in ("DynamicUser=yes", "StateDirectory=rdp-kit-session-hub", "StateDirectoryMode=0700", "UMask=0077",
                 "CapabilityBoundingSet=", "ProtectHome=yes", "RestrictAddressFamilies=AF_INET AF_INET6",
                 "SystemCallFilter=@system-service"):
        assert line in unit
    assert svc.UNIT != hub.UNIT and svc.STATE.name != "rdp-kit-hub"  # `hub join`'s helper may stand beside it


def test_who_is_not_root_is_asked_once_and_reads_nothing(box, monkeypatch):
    cli.main(["hub", "install"])
    monkeypatch.setattr(svc, "is_admin", lambda: False)
    monkeypatch.setattr(svc, "call", lambda *a: pytest.fail("without root"))
    cli.main(["hub", "invite", "app"])
    cli.main(["hub", "invite", "web", "h"])
    cli.main(["hub", "list"])
    cli.main(["hub", "remove", "482", "913", "007"])
    assert box.asked_root == [["hub", "invite", "app"], ["hub", "invite", "web", "h", "--page", hub.web.PAGE],
                              ["hub", "list"], ["hub", "remove", "482", "913", "007"]]


def test_the_folders_owner_runs_the_program(tmp_path, monkeypatch):
    monkeypatch.setattr(svc, "STATE", tmp_path)
    assert svc._as_service() == {"user": os.getuid(), "group": tmp_path.stat().st_gid, "extra_groups": []}


# --- status, doctor -----------------------------------------------------------------------------------------


def test_status(box, capsys):
    assert cli.main(["hub", "status"]) == 4
    cli.main(["hub", "install"])
    at = "00:00:01.000Z "
    box.journal = f"{at}hub: ready, a packet waits\n{at}office (482 913 007), computer, is here, over TCP\n"
    capsys.readouterr()
    assert cli.main(["hub", "status"]) == 0
    out = capsys.readouterr().out
    assert "on, since Thu 12:00" in out and "1 device on its list" in out and out.rstrip().endswith(" connected")
    assert "not connected" not in out
    box.journal += f"{at}cellar (482 913 007): gone\n"  # it has another name now
    cli.main(["hub", "status"])
    assert "not connected" in capsys.readouterr().out
    box.on = False
    assert cli.main(["hub", "status"]) == 3
    assert "OFF" in capsys.readouterr().out


def test_doctor_has_one_line(box):
    assert [c.id for c in hub.checks()] == ["hub"]
    cli.main(["hub", "install"])
    check, = hub.checks()
    assert (check.id, check.status) == ("session-hub", "ok") and "port 3395" in check.text
    box.on = False
    check, = hub.checks()
    assert check.status == "fix" and svc.UNIT in check.fix


# --- uninstall ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("answer, kept", [(None, True), ("", True), ("n", True), ("y", False)])
def test_uninstall_keeps_key_and_list_unless_told(box, monkeypatch, capsys, answer, kept):
    cli.main(["hub", "install"])
    (svc.STATE / "devices").write_text("mine", encoding="utf-8")
    keyboard(monkeypatch, answer)
    capsys.readouterr()
    assert cli.main(["hub", "uninstall"]) == 0
    assert not box.on and not svc.OPT.exists() and not (svc.UNITS / svc.UNIT).exists()
    assert svc.STATE.exists() == kept and (str(svc.STATE) in capsys.readouterr().out) == kept
    if kept:  # and the next install goes on with them
        terminal_hub()
        assert cli.main(["hub", "install"]) == 0
        assert (svc.STATE / "devices").read_text(encoding="utf-8") == "mine"


def test_uninstall_with_nothing_here(box):
    assert cli.main(["hub", "uninstall"]) == 0 and box.asked == [] and box.asked_root == []


def test_the_servers_uninstall_names_the_hub_and_leaves_it(box, capsys):
    own = terminal_hub()
    cli.main(["hub", "install"])
    capsys.readouterr()
    assert hub.uninstall() == (0, True)
    assert "hub uninstall" in capsys.readouterr().out and box.on and svc.info() and (own / "line.key").exists()


# --- the server's update and rollback --------------------------------------------------------------------------------


def newer(box):
    """The server that is installed carries another program now."""
    box.install()
    program = linux.user_opt() / "bin" / hub.NAME
    program.write_text(program.read_text(encoding="utf-8") + "# newer\n", encoding="utf-8")
    return program


def test_update_and_rollback_take_the_hub_along(box, capsys):
    cli.main(["hub", "install"])
    program = newer(box)
    box.asked.clear()
    hub.follow("user-unit")  # all that a plain install does
    assert box.asked == []
    assert hub.breaks() == svc.BREAKS == hub.breaks(linux.user_opt())
    hub.service_follows("user-unit")
    assert (svc.OPT / hub.NAME).read_bytes() == program.read_bytes() and f"systemctl restart {svc.UNIT}" in box.asked
    assert hub.breaks(linux.user_opt()) == ""  # the same program: nothing starts again
    box.asked.clear()
    hub.service_follows("user-unit")
    assert not any("restart" in a for a in box.asked)


def test_a_hub_that_does_not_come_up_keeps_its_program_and_fails_no_update(box, monkeypatch, capsys):
    cli.main(["hub", "install"])
    newer(box)
    monkeypatch.setattr(svc, "wait_listens", lambda *a: False)
    hub.service_follows("user-unit")
    assert "stays at version" in capsys.readouterr().out
    assert (svc.OPT / hub.NAME).read_bytes() == (bundle.SERVER / "bin" / hub.NAME).read_bytes() and box.on


def test_a_hub_that_was_off_stays_off(box):
    cli.main(["hub", "install"])
    program = newer(box)
    box.on = False
    assert hub.breaks() == ""
    hub.service_follows("user-unit")
    assert not box.on and (svc.OPT / hub.NAME).read_bytes() == program.read_bytes()


def test_without_root_and_keyboard_the_update_only_says_it(box, monkeypatch, capsys):
    cli.main(["hub", "install"])
    newer(box)
    monkeypatch.setattr(svc, "is_admin", lambda: False)
    keyboard(monkeypatch, None)
    hub.service_follows("user-unit")
    assert "To bring it along" in capsys.readouterr().out and box.asked_root == []


def test_nothing_of_it_runs_where_no_hub_is_installed(box):
    newer(box)
    hub.service_follows("user-unit")
    assert box.asked == [] and hub.breaks() == "" and svc.checks() == []


def test_what_install_wrote_down_everybody_may_read(box):
    cli.main(["hub", "install"])
    assert (svc.OPT / "install.json").stat().st_mode & 0o777 == 0o644 and svc.OPT.stat().st_mode & 0o777 == 0o755
    assert "key" not in json.loads((svc.OPT / "install.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("word", ["install", "status", "uninstall", "invite", "list", "remove", "join", "name", "leave"])
def test_help_of_every_word(box, capsys, word):
    """What it does, its arguments, an example; nothing is asked or changed."""
    with pytest.raises(SystemExit) as stop:
        cli.main(["hub", word, "--help"])
    said, wrong = capsys.readouterr()
    assert stop.value.code == 0 and not wrong
    assert said.startswith("usage: ") and f"\nExample: {hub.OURS} {word}" in said
    assert not box.asked and not box.asked_root
