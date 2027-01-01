"""S4, the session manager's pre-start list (FreeRDP sesman's --prestart-file, default
/etc/freerdp/sesman/prestart, one user name per line, read again every ~10 s): install puts the user who
installs on it by default, so that user's shadow server is up before the first connection and QUIC answers
on the first connect after a reboot; --disable-prestart takes off the line install added and an update keeps
that; uninstall takes off only that line. The other lines are never touched; no restart is needed for it.
doctor says who is on it, and whether the session manager runs with --udp (pre-start needs it). The file is
a folder of its own per test (conftest.no_real_prestart_list), never the host's /etc."""

from __future__ import annotations

import os
import stat
import sys
from types import SimpleNamespace

import pytest
from test_no_op import restarted, up  # noqa: F401 - the fixture
from test_safe_update import newer, old_bundle
from test_udp import SESMAN_UNIT, box, bundled, linux_only  # noqa: F401 - the fixtures

from rdp_kit_server import cli
from rdp_kit_server import listen as lis
from rdp_kit_server import prestart as pre
from rdp_kit_server import record as rec
from rdp_kit_server.checks import INFO, OK

# the file's own tests: POSIX modes and owners (the list is the Linux session manager's; Windows imports the module)
posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")


def text() -> str:
    return pre.FILE.read_text(encoding="utf-8")


# --- the file ------------------------------------------------------------------------------


@posix_only
def test_add_makes_the_file_and_its_folders_and_keeps_other_lines():
    assert not pre.FILE.parent.parent.exists()
    added, created, made = pre.add("alice")
    assert (added, created) == (True, True) and made == [pre.FILE.parent.parent, pre.FILE.parent]
    assert text() == "alice\n" and stat.S_IMODE(pre.FILE.stat().st_mode) == 0o644
    assert pre.add("alice") == (False, False, [])  # never twice
    pre.FILE.write_text("# the admin's own\nbob\n\ncarol", encoding="utf-8")  # no newline at the end
    assert pre.add("alice") == (True, False, [])
    assert text() == "# the admin's own\nbob\n\ncarol\nalice\n"
    assert pre.users() == ["bob", "carol", "alice"] and pre.listed("carol") and not pre.listed("dave")


@posix_only
def test_remove_takes_off_only_that_users_line():
    pre.add("alice")
    pre.FILE.write_text("bob\nalice\n  alice  \ncarol\n", encoding="utf-8")
    assert pre.remove("alice", created=True) and text() == "bob\ncarol\n"
    assert not pre.remove("alice") and text() == "bob\ncarol\n"  # not there: nothing written
    # the file install made goes once nothing is left in it; one that was there stays, empty
    pre.FILE.write_text("alice\n", encoding="utf-8")
    assert pre.remove("alice", created=False) and pre.FILE.exists() and text() == ""
    pre.FILE.write_text("alice\n\n", encoding="utf-8")
    assert pre.remove("alice", created=True) and not pre.FILE.exists()
    assert not pre.remove("alice")  # no file: nothing to do


@posix_only
@pytest.mark.skipif(getattr(os, "geteuid", lambda: 0)() == 0, reason="root reads any file")
def test_users_of_a_missing_or_unreadable_file():
    assert pre.users() == []
    pre.add("alice")
    os.chmod(pre.FILE, 0)
    try:
        assert pre.users() is None and not pre.listed("alice")
    finally:
        os.chmod(pre.FILE, 0o644)


# --- install, update, uninstall: the session manager, systemd stubbed ----------------------


@linux_only
def test_install_puts_the_installer_on_and_uninstall_takes_only_that_line(box, capsys):  # noqa: F811
    linux = box.linux
    record = linux.install("sesman", None, box.server, for_user="alice")
    assert text() == "alice\n" and not record.prestart_off
    items = [i for i in record.items if i["kind"] == pre.KIND]
    # one item for all it made, the folders too: rollback undoes it whole (it leaves "emptydir" items alone)
    assert items == [{"kind": pre.KIND, "path": str(pre.FILE), "user": "alice", "created": True,
                      "folders": [str(pre.FILE.parent.parent), str(pre.FILE.parent)]}]
    assert not any(i["kind"] == "emptydir" and "sesman" in i["path"] for i in record.items)
    # a plain install leaves RDP's own UDP off, and without it nobody is pre-started: the words don't promise it
    assert f"== {pre.FILE}: alice is on the list; the pre-start begins once" in capsys.readouterr().out
    # the kit's unit names no --prestart-file: the session manager's default is the file here
    assert "--prestart" not in box.sesman_unit.read_text(encoding="utf-8")
    # someone else's line, added by hand meanwhile, stays through the uninstall, and the file with it
    pre.FILE.write_text("alice\nbob\n", encoding="utf-8")
    for item in reversed(record.items):  # cli's uninstall: every item, last first
        linux.undo(item, record, False)
    assert text() == "bob\n"
    assert "== alice taken off the pre-start list" in capsys.readouterr().out


@linux_only
def test_with_udp_the_installer_is_pre_started_at_once(box, capsys):  # noqa: F811
    box.linux.install("sesman", None, box.server, for_user="alice", udp=True)
    assert f"== {pre.FILE}: alice is pre-started (QUIC from the first connect" in capsys.readouterr().out


@linux_only
def test_uninstall_removes_the_file_and_folders_it_made_when_empty(box):  # noqa: F811
    record = box.linux.install("sesman", None, box.server, for_user="alice")
    for item in reversed(record.items):
        box.linux.undo(item, record, False)
    assert not pre.FILE.exists() and not pre.FILE.parent.parent.exists()


@linux_only
def test_a_user_listed_already_is_neither_added_nor_recorded(box):  # noqa: F811
    pre.add("alice")
    pre.FILE.write_text("bob\nalice\n", encoding="utf-8")
    record = box.linux.install("sesman", None, box.server, for_user="alice")
    assert text() == "bob\nalice\n" and not any(i["kind"] == pre.KIND for i in record.items)
    for item in reversed(record.items):  # not install's line: uninstall leaves it
        box.linux.undo(item, record, False)
    assert text() == "bob\nalice\n"


@linux_only
def test_root_or_no_known_user_is_never_listed(box):  # noqa: F811
    box.linux.install("sesman", None, box.server, for_user="root")
    assert not pre.FILE.exists()
    box.linux.install("sesman", None, box.server)  # no user known
    assert not pre.FILE.exists()


@linux_only
def test_the_user_unit_never_touches_it(box):  # noqa: F811
    record = box.linux.install("user-unit", None, box.server, for_user="alice")
    assert not pre.FILE.exists() and not any(i["kind"] == pre.KIND for i in record.items)


@linux_only
def test_disable_takes_it_off_without_a_restart_and_an_update_keeps_that(up, capsys):  # noqa: F811
    linux = up.linux
    linux.install("sesman", None, up.server, for_user="alice")
    up.ran.clear()
    capsys.readouterr()
    plan = linux.plan("sesman", None, up.server, for_user="alice", prestart=False)
    assert plan.unchanged and plan.prestart_pending and plan.prestart_change == "remove"
    assert f"   pre-start: alice comes off {pre.FILE}" in linux.other_changes(plan)
    record = linux.install("sesman", None, up.server, for_user="alice", prestart=False)
    assert not restarted(up.ran) and not pre.FILE.exists()  # install made it, nothing is left: gone
    assert record.prestart_off and rec.load(up.tmp / "system").prestart_off
    assert not any(i["kind"] == pre.KIND for i in record.items)
    assert f"== {pre.FILE}: alice is no longer pre-started" in capsys.readouterr().out
    # an update without either keeps it off: nothing to do at all
    plan = linux.plan("sesman", None, up.server, for_user="alice")
    assert plan.unchanged and not plan.prestart_pending and not plan.prestart_on
    # --enable-prestart: back on, still no restart
    record = linux.install("sesman", None, up.server, for_user="alice", prestart=True)
    assert not restarted(up.ran) and text() == "alice\n" and not record.prestart_off


@linux_only
def test_disable_leaves_a_line_put_there_by_hand(box):  # noqa: F811
    box.linux.install("sesman", None, box.server, for_user="alice", prestart=False)
    assert not pre.FILE.exists()
    pre.add("alice")
    record = box.linux.install("sesman", None, box.server, for_user="alice")  # kept off: the hand's line stays
    assert text() == "alice\n" and record.prestart_off


@linux_only
def test_an_older_install_gets_the_line_at_its_next_update_without_a_restart(up):  # noqa: F811
    linux = up.linux
    linux.install("sesman", None, up.server, for_user="alice", prestart=False)
    record = rec.load(up.tmp / "system")
    record.prestart_off = False  # a record from before pre-start: on by default, and nobody listed
    record.save()
    up.ran.clear()
    plan = linux.plan("sesman", None, up.server, for_user="alice")
    assert plan.unchanged and plan.prestart_change == "add"
    assert f"   pre-start: alice goes on {pre.FILE} (QUIC from the first connect after a reboot)" in \
        linux.other_changes(plan)
    linux.install("sesman", None, up.server, for_user="alice")
    assert text() == "alice\n" and not restarted(up.ran)


@linux_only
def test_an_uninstall_after_a_rollback_leaves_nothing(box, capsys):  # noqa: F811
    """CI run 48978351553 (the container's safe update): an install by a tool without pre-start, the update
    puts alice on the list, rollback, uninstall: /etc/freerdp and /etc/freerdp/sesman were left behind."""
    linux = box.linux
    linux.install("sesman", None, old_bundle(box), listen=None)  # no user known: nothing listed, as before S4
    linux.install("sesman", None, newer(box), for_user="alice", listen=None)
    assert text() == "alice\n"
    back = linux.back_plan("sesman")
    assert [i["kind"] for i in back.added] == [pre.KIND]
    assert f"   Undoing what the update added: alice on the pre-start list {pre.FILE}" in linux.describe_back(back)
    linux.rollback(back)
    assert not pre.FILE.parent.parent.exists()  # the line, the file and both folders: what the update made
    # rollback again, forward: the line is back, as the update left it
    linux.rollback(linux.back_plan("sesman"))
    assert text() == "alice\n"
    assert "== Putting back what the update had turned off: alice on the pre-start list" in capsys.readouterr().out
    # and back once more, then uninstall: nothing left
    linux.rollback(linux.back_plan("sesman"))
    assert cli._do(cli._inner_parser().parse_args(["uninstall", "--mode", "sesman"])) == 0
    assert not pre.FILE.parent.parent.exists() and not (box.tmp / "system").exists()


@linux_only
def test_an_item_from_before_folders_were_in_it_is_still_undone(box):  # noqa: F811
    """rdp-kit-server a8827a9 recorded the folders as emptydir items of their own: its item has no "folders"."""
    pre.add("alice")
    record = rec.new(box.tmp / "r", mode="sesman", port=3388, server_version="1", kit_release="k")
    box.linux.undo({"kind": pre.KIND, "path": str(pre.FILE), "user": "alice", "created": True}, record, False)
    assert not pre.FILE.exists() and pre.FILE.parent.exists()  # the folders: its emptydir items' to remove


# --- the command line ----------------------------------------------------------------------


@linux_only
def test_the_switches_go_through_and_the_rights_say_why(bundled, monkeypatch, capsys):  # noqa: F811
    from rdp_kit_server import linux

    asked = []
    monkeypatch.setattr(cli, "is_admin", lambda: False)
    monkeypatch.setattr(cli, "installing_user", lambda: "alice")
    monkeypatch.setattr(cli, "run_as_admin", lambda inner, why: asked.append((inner, why)) or 0)
    monkeypatch.setattr(linux, "connect_lines", lambda record: [])
    for argv, want in (([], None), (["--enable-prestart"], True), (["--disable-prestart"], False)):
        assert cli.main(["install", "--mode", "sesman", *argv]) == 0
        inner, why = asked[-1]
        assert cli._inner_parser().parse_args(inner[1:]).prestart is want
        assert any("pre-start list" in w for w in why) is (want is not False)


@linux_only
def test_the_user_unit_refuses_enable_and_says_disable(bundled, monkeypatch, capsys):  # noqa: F811
    from rdp_kit_server import linux

    got = []
    monkeypatch.setattr(cli, "_do", lambda args: got.append(args) or 0)
    monkeypatch.setattr(linux, "connect_lines", lambda record: [])
    assert cli.main(["install", "--mode", "user-unit", "--enable-prestart"]) == 2
    assert cli.PRESTART_NOT_HERE in capsys.readouterr().out and got == []
    assert cli.main(["install", "--mode", "user-unit", "--disable-prestart"]) == 0
    assert cli.NOTHING_TO_DISABLE["prestart"] in capsys.readouterr().out and got[-1].prestart is None


def test_the_uninstall_words():
    assert cli._item_text({"kind": pre.KIND, "path": "/x/prestart", "user": "alice", "created": True}) == \
        "alice on the pre-start list /x/prestart"


# --- doctor --------------------------------------------------------------------------------


def test_doctor_line():
    assert pre.doctor_line([], False) == (INFO, pre.NOBODY,
                                          "uvx rdp-kit-server install --enable-prestart (it adds you)")
    assert pre.NOBODY == "pre-start: nobody: the first QUIC connect after a reboot goes over TCP"
    assert pre.doctor_line(["alice", "bob"], True) == (
        OK, "pre-start: alice, bob (the session manager runs with --udp: their shadow servers serve QUIC from the "
            "first connect)", "")
    status, words, fix = pre.doctor_line(["alice"], False)
    assert status == INFO and "runs without --udp" in words and "--enable-udp" in fix
    assert pre.doctor_line(None, True)[1] == f"pre-start: {pre.FILE} can't be read here"


@linux_only
@pytest.mark.parametrize("headless", ["alice", None])
def test_a_plain_install_gives_no_warning_about_pre_start(box, headless, monkeypatch):  # noqa: F811
    """install [--mode headless] lists the user and leaves UDP off: our own default, so a word and no warning."""
    # the group exists only here: a fresh machine has none, and groupadd doesn't really run
    monkeypatch.setattr(box.linux.grp, "getgrnam", lambda name: SimpleNamespace(gr_name=name, gr_mem=[]))
    record = box.linux.install("sesman", None, box.server, headless_user=headless, for_user="alice")
    check = box.linux.prestart_check(record, box.sesman_unit.read_text(encoding="utf-8"))
    assert text() == "alice\n" and not record.udp
    assert check.status == INFO
    assert check.text == ("pre-start: alice, once RDP's own UDP is on (the session manager runs without --udp). Until "
                          "then the first connection starts the server, over TCP")


@linux_only
def test_linux_doctor_reads_the_list_and_the_units_udp(box, monkeypatch):  # noqa: F811
    linux = box.linux
    record = linux.install("sesman", None, box.server, for_user="alice", listen=lis.Listen("192.0.2.5"), udp=True)
    unit = box.sesman_unit.read_text(encoding="utf-8")
    assert linux.prestart_check(record, unit).status == OK
    assert linux.prestart_check(record, SESMAN_UNIT).status == INFO  # --udp taken out by hand: the unit wins
    assert linux.prestart_check(record, None).status == OK  # no unit to read: the record
    pre.FILE.write_text("", encoding="utf-8")
    assert linux.prestart_check(record, unit).text.startswith(pre.NOBODY)
    for name in ("_encoder", "_ssh", "_xrdp"):
        monkeypatch.setattr(linux, name, lambda *a, **k: None)
    monkeypatch.setattr(linux.cam, "check", lambda me, tool, kit="": None)
    monkeypatch.setattr(linux.drive, "checks", lambda opt, home: [])
    ids = [c.id for c in linux.doctor(record, None) if c]
    assert ids.count("prestart") == 1
