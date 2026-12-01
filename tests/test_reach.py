"""Batch C9-C11 (the release manager's go with its four points, 2026-12-01):
- C9, Linux --open-firewall: the running firewall only (firewalld in its default zone, or ufw), recorded
  and closed by uninstall; a user-unit install takes one sudo for it, and prints the commands on a refusal;
- C10, allow / deny <user> for a socket install;
- C11, macOS opens System Settings at the two panes only for a person at that Mac."""

from __future__ import annotations

import subprocess

import pytest
from test_udp import linux_only

from rdp_kit_server import firewall as fw
from rdp_kit_server import listen as lis
from rdp_kit_server import macos
from rdp_kit_server import record as rec
from rdp_kit_server.util import Stop

MESH = lis.Listen("192.0.2.5", 3388)


def test_firewalld_in_its_zone_and_ufw_for_the_address():
    opens, closes = fw.commands("firewalld", MESH, udp=True, zone="home")
    assert opens == [["firewall-cmd", "--zone=home", "--permanent", "--add-port=3388/tcp"],
                     ["firewall-cmd", "--zone=home", "--add-port=3388/tcp"],
                     ["firewall-cmd", "--zone=home", "--permanent", "--add-port=3388/udp"],
                     ["firewall-cmd", "--zone=home", "--add-port=3388/udp"]]
    assert closes[0] == ["firewall-cmd", "--zone=home", "--permanent", "--remove-port=3388/tcp"]
    opens, closes = fw.commands("ufw", MESH, udp=False)
    assert opens == [["ufw", "allow", "proto", "tcp", "to", "192.0.2.5", "port", "3388"]]
    assert closes == [["ufw", "delete", "allow", "proto", "tcp", "to", "192.0.2.5", "port", "3388"]]
    assert fw.commands("ufw", lis.Listen("0.0.0.0"), False)[0][0][5] == "any"


@pytest.fixture
def firewall(monkeypatch):
    state = {"kind": "firewalld", "ran": []}

    def run(cmd, check=True, quiet=False, timeout=120):
        state["ran"].append(cmd)
        if cmd[:2] == ["firewall-cmd", "--state"]:
            return subprocess.CompletedProcess(cmd, 0 if state["kind"] == "firewalld" else 252,
                                               "running\n" if state["kind"] == "firewalld" else "not running\n", "")
        if cmd[:2] == ["ufw", "status"]:
            return subprocess.CompletedProcess(cmd, 0, "Status: active\n" if state["kind"] == "ufw" else
                                               "Status: inactive\n", "")
        if cmd[:2] == ["firewall-cmd", "--get-default-zone"]:
            return subprocess.CompletedProcess(cmd, 0, "home\n", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(fw, "run", run)
    return state


def test_open_records_how_to_close_and_never_touches_a_stopped_firewall(firewall, tmp_path, capsys):
    record = rec.new(tmp_path, mode="sesman", port=3388, server_version="1", kit_release="k")
    fw.open_port(record, MESH, udp=False)
    item = record.items[-1]
    assert (item["tool"], item["zone"]) == ("firewalld", "home")
    assert ["firewall-cmd", "--zone=home", "--permanent", "--add-port=3388/tcp"] in firewall["ran"]
    assert "== firewalld: letting port 3388 in in its zone home (TCP)" in capsys.readouterr().out
    firewall["ran"].clear()
    fw.close_recorded(record)
    assert not record.items and ["firewall-cmd", "--zone=home", "--remove-port=3388/tcp"] in firewall["ran"]
    firewall["kind"] = None
    fw.open_port(record, MESH, udp=False)
    assert not record.items and not any("--add-port" in " ".join(c) or c[1:2] == ["allow"] for c in firewall["ran"])
    assert "no firewall runs here (firewalld, ufw): nothing to open" in capsys.readouterr().out
    firewall["kind"] = "ufw"
    fw.open_port(record, lis.Listen(), udp=False)
    assert not record.items and "nothing to open, the server listens on 127.0.0.1:3388 only" in capsys.readouterr().out


@linux_only
def test_the_session_manager_opens_it_keeps_it_on_update_and_closes_it(box, firewall):
    linux = box.linux
    record = linux.install("sesman", None, box.server, listen=MESH, firewall=True)
    assert [i["kind"] for i in record.items].count(fw.KIND) == 1
    firewall["ran"].clear()
    record = linux.install("sesman", None, box.server)  # an update keeps it, made again for its listener
    assert [i["kind"] for i in record.items].count(fw.KIND) == 1
    assert ["firewall-cmd", "--zone=home", "--add-port=3388/tcp"] in firewall["ran"]
    firewall["ran"].clear()
    linux.undo(next(i for i in record.items if i["kind"] == fw.KIND), record, False)
    assert ["firewall-cmd", "--zone=home", "--permanent", "--remove-port=3388/tcp"] in firewall["ran"]


@linux_only
def test_a_user_unit_takes_one_sudo_for_it_and_prints_the_commands_on_a_refusal(box, firewall, monkeypatch, capsys):
    from rdp_kit_server import bundle, cli

    monkeypatch.setattr(bundle, "SERVER", box.server.path)
    monkeypatch.setattr(cli, "is_admin", lambda: False)
    monkeypatch.setattr(cli, "pick_mode", lambda asked: ("user-unit", False, ""))
    monkeypatch.setattr(box.linux, "connect_lines", lambda record: [])
    monkeypatch.setattr(box.linux, "install_hints", lambda record: [])
    asked = []

    def run_as_admin(inner, why):
        asked.append(inner)
        return cli._do(cli._inner_parser().parse_args(inner[1:]))

    monkeypatch.setattr(cli, "run_as_admin", run_as_admin)
    assert cli.main(["install", "--bind", "192.0.2.5", "--open-firewall"]) == 0
    assert asked[-1][:4] == ["_do", "firewall", "--mode", "firewall"] and "192.0.2.5" in asked[-1]
    step = rec.load(box.linux.record_dir(box.linux.FIREWALL))
    assert [i["kind"] for i in step.items] == [fw.KIND]
    # a refusal (the user said no to sudo): the commands to run by hand, nothing else changed
    monkeypatch.setattr(cli, "run_as_admin", lambda inner, why: 1)
    assert cli.main(["install", "--open-firewall"]) == 1
    assert ("To let the port in by hand: sudo firewall-cmd --zone=home --permanent --add-port=3388/tcp && "
            "sudo firewall-cmd --zone=home --add-port=3388/tcp") in capsys.readouterr().out


@linux_only
def test_the_firewall_step_leaves_no_record_when_nothing_was_opened(box, firewall):
    firewall["kind"] = None
    box.linux.firewall_step(MESH, udp=False)
    assert rec.load(box.linux.record_dir(box.linux.FIREWALL)) is None


# --- C10 ------------------------------------------------------------------------------------


@linux_only
def test_allow_and_deny(box, monkeypatch, tmp_path, capsys):
    linux = box.linux
    members = {"alice"}
    monkeypatch.setattr(linux, "_group_members", lambda name: sorted(members))
    monkeypatch.setattr(linux.pwd, "getpwnam", lambda name: name if name in ("alice", "bob") else
                        (_ for _ in ()).throw(KeyError(name)))

    def run(cmd, check=True, timeout=120, quiet=False):
        if cmd[0] == "usermod":
            members.add(cmd[-1])
        if cmd[0] == "gpasswd":
            members.discard(cmd[2])
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(linux, "run", run)
    record = rec.new(tmp_path / "system", mode="sesman", port=3388, server_version="1", kit_release="k")
    record.save()
    with pytest.raises(Stop, match="there's no user 'carol' on this computer"):
        linux.allow(record, "carol")
    linux.allow(record, "bob")
    assert "bob" in members and {"kind": "member", "group": "freerdp-sesman", "user": "bob"} in record.items
    assert "bob must log out and in again first" in capsys.readouterr().out
    linux.allow(record, "bob")
    assert "bob is allowed already" in capsys.readouterr().out
    linux.deny(record, "bob")
    assert "bob" not in members and not any(i.get("user") == "bob" for i in record.items)
    linux.deny(record, "bob")
    assert "bob isn't allowed now (not in the group freerdp-sesman): nothing to do." in capsys.readouterr().out


@linux_only
def test_allow_without_a_socket_says_why_it_isnt_needed(monkeypatch, tmp_path, capsys):
    from rdp_kit_server import cli

    monkeypatch.setattr(rec, "system_dir", lambda: tmp_path / "system")
    monkeypatch.setattr(rec, "user_dir", lambda: tmp_path / "user")
    rec.new(tmp_path / "system", mode="sesman", port=3388, server_version="1", kit_release="k").save()
    monkeypatch.setattr(cli, "run_as_admin", lambda inner, why: pytest.fail("no sudo for nothing"))
    assert cli.main(["allow", "bob"]) == 0
    assert "Here any account logs in with its own password over 127.0.0.1:3388" in capsys.readouterr().out


# --- C11 ------------------------------------------------------------------------------------


@pytest.mark.parametrize("env, owner, me, want", [
    ({}, "alice", "alice", True),
    ({"SSH_CONNECTION": "192.0.2.1 5 192.0.2.2 22"}, "alice", "alice", False),
    ({"SSH_TTY": "/dev/ttys001"}, "alice", "alice", False),
    ({"CI": "true"}, "alice", "alice", False),
    ({}, "root", "alice", False),  # the login window, or someone else's screen
    ({}, "", "alice", False),
])
def test_only_a_person_at_this_mac_gets_system_settings(env, owner, me, want):
    assert macos.at_this_mac(env, owner, me) is want


def test_after_install_opens_each_pane_once_or_prints_the_steps(monkeypatch, tmp_path, capsys):
    record = rec.new(tmp_path, mode="daemon", port=3388, server_version="1", kit_release="k")
    opened = []
    monkeypatch.setattr(macos, "run",
                        lambda cmd, **k: opened.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    monkeypatch.setattr(macos, "listens", lambda port, host="127.0.0.1": True)
    macos.after_install(record, wait=0.5)
    assert opened == [] and capsys.readouterr().out == ""  # it listens: the grants are there
    monkeypatch.setattr(macos, "listens", lambda port, host="127.0.0.1": False)
    monkeypatch.setattr(macos, "at_this_mac", lambda: True)
    macos.after_install(record, wait=0)
    assert [c[1] for c in opened] == [url for _, url in macos.PANES]
    opened.clear()
    monkeypatch.setattr(macos, "at_this_mac", lambda: False)
    macos.after_install(record, wait=0)
    assert opened == [] and f"At this Mac: {macos.GRANTS}" in capsys.readouterr().out
