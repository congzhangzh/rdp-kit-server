"""The GPU's video encoders need its render node (the release manager, 2026-12-03, with FreeRDP
release-20261203.11's HEVC 4:2:0 on VA-API): the session manager's install adds each
freerdp-headless member and the user who ran it to the node's group (render), recorded so uninstall
takes out only those; the dry run lists them; doctor names a user who isn't in it. No node, or one
every user may open: nothing at all."""

from __future__ import annotations

import os
import subprocess

import pytest
from test_udp import box, linux_only  # noqa: F401 (box: the fixture)

from rdp_kit_server.checks import INFO

pytestmark = linux_only
grp = pytest.importorskip("grp")  # Linux only: Windows has no grp module


@pytest.fixture
def gpu(box, monkeypatch, tmp_path):  # noqa: F811
    """A render node in tmp_path, mode 0660, its group the test's own; members kept here."""
    linux = box.linux
    node = tmp_path / "dev" / "dri" / "renderD128"
    node.parent.mkdir(parents=True)
    node.write_text("", encoding="utf-8")
    os.chmod(node, 0o660)
    monkeypatch.setattr(linux, "RENDER_NODE", node)
    group = grp.getgrgid(node.stat().st_gid).gr_name
    members = {group: ["bob"], linux.HEADLESS: ["bob", "dave"]}
    monkeypatch.setattr(linux, "_group_members", lambda name: list(members.get(name, [])))
    # the groups this test makes up (freerdp-headless) exist only here, not on the machine running it
    real_getgrnam = grp.getgrnam

    def getgrnam(name):
        if name in members:
            return grp.struct_group((name, "x", 4242, list(members[name])))
        return real_getgrnam(name)

    monkeypatch.setattr(linux.grp, "getgrnam", getgrnam)

    def run(cmd, check=True, timeout=120, quiet=False):
        box.ran.append(cmd)
        if cmd[:2] == ["usermod", "-aG"]:
            members.setdefault(cmd[2], []).append(cmd[3])
        if cmd[:2] == ["gpasswd", "-d"] and cmd[2] in members.get(cmd[3], []):
            members[cmd[3]].remove(cmd[2])
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(linux, "run", run)
    return type("Gpu", (), {"box": box, "node": node, "group": group, "members": members})


def test_install_adds_the_headless_members_and_the_installer_and_uninstall_takes_out_only_those(gpu, capsys):
    kit = gpu.box
    linux = kit.linux
    record = linux.install("sesman", None, kit.server, headless_user="carol", for_user="alice")
    # bob was in it already: neither added nor recorded; dave (freerdp-headless), carol (joins it now), alice
    added = [i for i in record.items if i["kind"] == "member" and i.get("gpu")]
    assert [(i["user"], i["group"]) for i in added] == [("dave", gpu.group), ("carol", gpu.group),
                                                        ("alice", gpu.group)]
    assert all(i["gpu"] == str(gpu.node) for i in added)
    assert gpu.members[gpu.group] == ["bob", "dave", "carol", "alice"]
    out = capsys.readouterr().out
    assert (f"== added dave to the group {gpu.group}, for the GPU's video encoders ({gpu.node}): it counts once "
            "dave signs out completely (or at the next restart)") in out
    # the same install again: nothing to add, nothing changes
    assert linux.plan("sesman", None, kit.server, headless_user="carol", for_user="alice").render_users == []
    # uninstall (cli: every item, last first): the three go, bob stays, the group is the system's
    for item in reversed(record.items):
        linux.undo(item, record, False)
    assert gpu.members[gpu.group] == ["bob"]
    assert not any(cmd[0] == "groupdel" and cmd[1] == gpu.group for cmd in kit.ran)


def test_the_dry_run_lists_who_joins(gpu):
    kit = gpu.box
    linux = kit.linux
    p = linux.plan("sesman", None, kit.server, headless_user="carol", for_user="alice")
    assert not p.unchanged
    lines = linux.other_changes(p)
    for user in ("dave", "carol", "alice"):
        assert f"   {user} joins the group {gpu.group} (the GPU's video encoders, {gpu.node})" in lines
    assert not any(line.startswith("   bob ") for line in lines)
    assert not any(cmd[:1] == ["usermod"] for cmd in kit.ran)  # only looked


def test_root_and_the_user_unit_never_join(gpu):
    kit = gpu.box
    linux = kit.linux
    assert linux.render_joins(None, "root") == (gpu.group, ["dave"])
    assert linux.plan("user-unit", None, kit.server).render_users == []


@pytest.mark.parametrize("mode", [0o666, None])
def test_no_node_or_an_open_one_changes_nothing(gpu, mode):
    kit = gpu.box
    linux = kit.linux
    if mode is None:
        gpu.node.unlink()
    else:
        os.chmod(gpu.node, mode)
    assert linux.render_joins("carol", "alice") == (None, [])
    assert linux.render_checks("alice", True) == []


def test_doctor_names_who_cant_use_the_gpu(gpu, monkeypatch):
    kit = gpu.box
    linux = kit.linux
    monkeypatch.setattr(linux.os, "access", lambda path, how: False)
    checks = linux.render_checks("alice", True)
    assert [(c.id, c.status) for c in checks] == [("gpu", INFO), ("gpu", INFO)]
    assert checks[0].text == f"alice can't open {gpu.node} (its group: {gpu.group}): video is encoded in software, " \
        "not on the GPU"
    assert checks[0].fix == f'sudo usermod -aG {gpu.group} "$USER", then sign out completely and in again'
    assert checks[1].text == f"not in the group {gpu.group}: dave (freerdp-headless); their headless sessions " \
        "encode video in software, not on the GPU"
    assert checks[1].fix == f"sudo usermod -aG {gpu.group} dave"
    # added, but this login is older than that
    gpu.members[gpu.group].append("alice")
    assert linux.render_checks("alice", False)[0].text == \
        f"you were added to the group {gpu.group}; this login doesn't have it yet: video is encoded in software " \
        "until then"
    # all in, and the node opens: nothing to say
    gpu.members[gpu.group].append("dave")
    monkeypatch.setattr(linux.os, "access", lambda path, how: True)
    assert linux.render_checks("alice", True) == []
