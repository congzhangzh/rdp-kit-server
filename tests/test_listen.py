"""Where the server listens: --bind/--port (127.0.0.1:3388 by default) or --socket (Linux session
manager); doctor accepts any and warns only when the listener is not local (Boss Cong, 2026-11-29)."""

# ruff: noqa: E501  (the kit's unit lines below are copied as they are)
from __future__ import annotations

import socket
import subprocess
import sys
from pathlib import Path

import pytest

from rdp_kit_server import cli
from rdp_kit_server import listen as lis
from rdp_kit_server import record as rec
from rdp_kit_server.checks import FIX, INFO, OK, WARN

linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")

# the kit's units as build/linux/ has them (20261129.9), the lines install rewrites
SESMAN_UNIT = """[Unit]
Description=FreeRDP session manager, on 127.0.0.1:3388

[Service]
# after "--": the shadow server's own options
ExecStart=/opt/freerdp-host/bin/freerdp-shadow-sesman --bind 127.0.0.1 --port 3388 --headless-group freerdp-headless --shadow /opt/freerdp-host/bin/freerdp-shadow-cli -- /gfx-av1 /gfx-av2
Restart=on-failure
"""
USER_UNIT = """[Service]
ExecStart=%h/.local/opt/freerdp-host/bin/freerdp-shadow-cli /bind-address:127.0.0.1 /port:3388 /sec:tls /gfx-av1 /gfx-av2
"""


# --- the options ---------------------------------------------------------------------------


def test_no_options_ask_for_nothing_and_the_default_is_local():
    assert lis.from_options(None, None, None) is None
    default = lis.Listen()
    assert default.text() == "127.0.0.1:3388" and default.local()


def test_bind_and_port():
    assert lis.from_options(None, 4000, None) == lis.Listen("127.0.0.1", 4000)
    assert lis.from_options("0.0.0.0", None, None) == lis.Listen("0.0.0.0", 3388)
    six = lis.from_options("[::1]", 4000, None)
    assert six.bind == "::1" and six.text() == "[::1]:4000" and six.ssh_target() == "[::1]:4000"
    with pytest.raises(lis.ListenError, match="3389 stays free"):
        lis.from_options(None, 3389, None)
    with pytest.raises(lis.ListenError, match="is not an IP address"):
        lis.from_options("localhost", None, None)


def test_socket_excludes_bind_and_port():
    assert lis.from_options(None, None, lis.DEFAULT_SOCKET) == lis.Listen(socket=lis.DEFAULT_SOCKET)
    for bind, port in (("127.0.0.1", None), (None, 3388)):
        with pytest.raises(lis.ListenError, match="not both"):
            lis.from_options(bind, port, "/run/x.socket")


def test_socket_paths():
    with pytest.raises(lis.ListenError, match="a full path"):
        lis.check_socket_path("sesman.socket")
    with pytest.raises(lis.ListenError, match="no spaces"):
        lis.check_socket_path("/run/my sock")
    with pytest.raises(lis.ListenError, match="longer than"):
        lis.check_socket_path("/run/" + "x" * 120)
    assert lis.check_socket_path("/run//freerdp-sesman/./sesman.socket") == lis.DEFAULT_SOCKET


def test_local_means_loopback_or_a_socket():
    for bind in ("127.0.0.1", "127.0.0.2", "::1"):
        assert lis.Listen(bind).local(), bind
    for bind in ("0.0.0.0", "::", "192.0.2.5"):
        assert not lis.Listen(bind).local(), bind
    assert lis.Listen(socket="/run/x.socket").local()
    assert lis.Listen("0.0.0.0").probe_host() == "127.0.0.1" and lis.Listen("::").probe_host() == "::1"
    assert lis.Listen("0.0.0.0", 4000).ssh_target() == "127.0.0.1:4000"


def test_cli_refuses_socket_with_bind(capsys, monkeypatch, tmp_path):
    server = tmp_path / "server"
    server.mkdir()
    (server / "MANIFEST").write_text("FreeRDP's shadow server for Linux 20261129.4\n", encoding="utf-8")
    from rdp_kit_server import bundle

    monkeypatch.setattr(bundle, "SERVER", server)
    if not sys.platform.startswith(("linux", "win32", "darwin")):
        pytest.skip("no platform module")
    assert cli.main(["install", "--socket", "--bind", "127.0.0.1"]) == 2
    assert "not both" in capsys.readouterr().out
    if not sys.platform.startswith("linux"):
        assert cli.main(["install", "--socket"]) == 2
        assert "--socket is for Linux's session manager" in capsys.readouterr().out


def test_socket_takes_its_default_path():
    args = cli.parser().parse_args(["install", "--socket"])
    assert args.socket == lis.DEFAULT_SOCKET and args.bind is None and args.port is None
    args = cli.parser().parse_args(["install", "--socket", "/run/x/s.socket", "--mode", "sesman"])
    assert args.socket == "/run/x/s.socket"


# --- the record ----------------------------------------------------------------------------


def test_an_older_record_listens_on_127_0_0_1(tmp_path):
    (tmp_path / "install.json").write_text(
        '{"mode": "sesman", "port": 4000, "server_version": "1", "kit_release": "k", "items": []}',
        encoding="utf-8")
    old = rec.load(tmp_path)
    assert lis.of(old) == lis.Listen("127.0.0.1", 4000)
    lis.store(old, lis.Listen(socket=lis.DEFAULT_SOCKET))
    old.save()
    back = rec.load(tmp_path)
    assert lis.of(back) == lis.Listen(socket=lis.DEFAULT_SOCKET) and back.port == 3388


# --- the units -----------------------------------------------------------------------------


@linux_only
def test_the_units_take_another_address_and_port():
    from rdp_kit_server.linux import with_listen

    text = with_listen(SESMAN_UNIT, lis.Listen("::1", 4000))
    assert "freerdp-shadow-sesman --bind ::1 --port 4000 --headless-group" in text
    assert "/port:4000 " in with_listen(USER_UNIT, lis.Listen("127.0.0.1", 4000))
    assert "/bind-address:0.0.0.0 /port:3388 " in with_listen(USER_UNIT, lis.Listen("0.0.0.0"))


@linux_only
def test_the_session_manager_unit_takes_a_socket():
    from rdp_kit_server.linux import with_listen
    from rdp_kit_server.util import Stop

    text = with_listen(SESMAN_UNIT, lis.Listen(socket=lis.DEFAULT_SOCKET))
    assert (f"freerdp-shadow-sesman --socket {lis.DEFAULT_SOCKET} --socket-group freerdp-sesman "
            "--headless-group") in text
    assert "--bind" not in text and "--port" not in text
    assert text.count("RuntimeDirectory=freerdp-sesman\n") == 1
    assert "[Service]\nRuntimeDirectory=freerdp-sesman\n" in text
    # the kit's unit with it already (part 2): not twice
    assert with_listen(text.replace(f"--socket {lis.DEFAULT_SOCKET} --socket-group freerdp-sesman",
                                    "--bind 127.0.0.1 --port 3388"),
                       lis.Listen(socket=lis.DEFAULT_SOCKET)).count("RuntimeDirectory=") == 1
    # another folder: no RuntimeDirectory for it
    assert "RuntimeDirectory" not in with_listen(SESMAN_UNIT, lis.Listen(socket="/srv/rdp/s.socket"))
    with pytest.raises(Stop, match="session manager"):
        with_listen(USER_UNIT, lis.Listen(socket=lis.DEFAULT_SOCKET))
    with pytest.raises(Stop, match="does not fit"):
        with_listen(SESMAN_UNIT.replace("--bind 127.0.0.1 ", ""), lis.Listen())


# --- is anything there ---------------------------------------------------------------------


@linux_only
def test_probe_socket(tmp_path):
    path = str(tmp_path / "s.socket")
    assert lis.probe_socket(path) == lis.MISSING
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(path)
    server.listen(1)
    try:
        assert lis.probe_socket(path) == lis.ANSWERS
    finally:
        server.close()
    assert lis.probe_socket(path) == lis.REFUSED  # stale: the file stays, nobody serves it
    (tmp_path / "f").write_text("x", encoding="utf-8")
    assert lis.probe_socket(str(tmp_path / "f")) == lis.NOT_A_SOCKET


# --- doctor --------------------------------------------------------------------------------


class FakePlatform:
    @staticmethod
    def doctor(record, server):
        return []


def _doctor(monkeypatch, tmp_path, **listen):
    monkeypatch.setattr(rec, "system_dir", lambda: tmp_path / "system")
    monkeypatch.setattr(rec, "user_dir", lambda: tmp_path / "user")
    monkeypatch.setattr(cli, "plat", lambda: FakePlatform)
    record = rec.new(tmp_path / "system", mode="sesman", port=3388, server_version="1", kit_release="k")
    lis.store(record, lis.Listen(**listen))
    record.save()
    return {c.id: c for c in cli.doctor_checks()[0]}


def test_doctor_local_port_is_ok(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "listens", lambda port, host="127.0.0.1": (port, host) == (3388, "::1"))
    checks = _doctor(monkeypatch, tmp_path, bind="::1")
    assert checks["port"].status == OK and checks["port"].text == "listening on [::1]:3388 (this computer only)"
    assert checks["firewall"].status == OK


def test_doctor_warns_when_other_computers_reach_it(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "listens", lambda port, host="127.0.0.1": host == "127.0.0.1")
    checks = _doctor(monkeypatch, tmp_path, bind="0.0.0.0")
    assert checks["port"].status == OK and checks["port"].text == "listening on 0.0.0.0:3388"
    warn = checks["firewall"]
    assert warn.status == WARN
    assert warn.text == ("listening on 0.0.0.0:3388: other computers can reach this server directly, without "
                         "SSH; the password is the only lock")
    assert warn.fix == "uvx rdp-kit-server install --bind 127.0.0.1 (or --socket), then connect over SSH"
    # a warning is not a failure: doctor's code stays 0 when nothing else needs a fix
    monkeypatch.setattr(cli, "doctor_checks", lambda: ([c for c in checks.values()], None))
    assert cli.cmd_doctor(type("A", (), {"json": False})()) == 0
    assert "WARN  listening on 0.0.0.0:3388" in capsys.readouterr().out


def test_doctor_nothing_listens(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "listens", lambda port, host="127.0.0.1": False)
    assert _doctor(monkeypatch, tmp_path, port=4000)["port"].status == FIX


@linux_only
def test_doctor_on_a_socket(monkeypatch, tmp_path):
    path = str(tmp_path / "s.socket")
    checks = _doctor(monkeypatch, tmp_path, socket=path)
    assert checks["port"].status == FIX and checks["port"].text == f"nothing listens on {path}"
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(path)
    server.listen(1)
    try:
        checks = _doctor(monkeypatch, tmp_path, socket=path)
    finally:
        server.close()
    assert checks["port"].status == OK
    assert checks["port"].text == f"listening on {path} (group freerdp-sesman)"
    assert checks["firewall"].status == OK and "socket only" in checks["firewall"].text


@linux_only
def test_doctor_on_a_socket_it_may_not_open(monkeypatch, tmp_path):
    monkeypatch.setattr(lis, "probe_socket", lambda path, timeout=1.0: lis.DENIED)
    monkeypatch.setattr(cli, "_in_group", lambda name: (True, False))
    check = _doctor(monkeypatch, tmp_path, socket="/run/x.socket")["port"]
    assert check.status == INFO
    assert check.text == "you were added to freerdp-sesman; this login doesn't have it yet"
    assert check.fix == 'log in again or run "newgrp freerdp-sesman"'
    monkeypatch.setattr(cli, "_in_group", lambda name: (False, False))
    check = _doctor(monkeypatch, tmp_path, socket="/run/x.socket")["port"]
    assert check.status == INFO and "you are not in it" in check.text and "usermod -aG freerdp-sesman" in check.fix


# --- install, update and uninstall on Linux, systemd and the groups stubbed ------------------


@pytest.fixture
def box(monkeypatch, tmp_path):
    """linux.install against folders in tmp_path: systemctl, groupadd, usermod recorded, not run."""
    from rdp_kit_server import linux
    from rdp_kit_server.bundle import Server

    server = tmp_path / "bundle"
    (server / "bin").mkdir(parents=True)
    (server / "MANIFEST").write_text("FreeRDP's shadow server for Linux 20261129.5\n", encoding="utf-8")
    (server / "freerdp-shadow-sesman.service").write_text(SESMAN_UNIT, encoding="utf-8")
    monkeypatch.setattr(rec, "system_dir", lambda: tmp_path / "system")
    monkeypatch.setattr(rec, "user_dir", lambda: tmp_path / "user")
    monkeypatch.setattr(linux, "OPT", tmp_path / "opt" / "freerdp-host")
    monkeypatch.setattr(linux, "SYSTEM_UNITS", tmp_path / "units")
    monkeypatch.setattr(linux, "SESMAN_RUN", tmp_path / "run" / "freerdp-sesman")
    monkeypatch.setattr(linux, "_has_systemd", lambda: True)
    monkeypatch.setattr(linux, "_home", lambda user: None)
    monkeypatch.setattr(linux.os, "chown", lambda *a, **k: None)
    monkeypatch.setattr(linux, "_wait_listen", lambda listen, seconds: True)
    monkeypatch.setattr(linux, "listens", lambda port, host="127.0.0.1": False)
    monkeypatch.setattr(linux, "sesman_has_socket", lambda path: True)
    groups: dict[str, list[str]] = {}
    ran: list[list[str]] = []

    def run(cmd, check=True, timeout=120, quiet=False):
        ran.append(cmd)
        if cmd[0] == "groupadd":
            groups[cmd[1]] = []
        elif cmd[0] == "usermod":
            groups[cmd[2]].append(cmd[3])
        elif cmd[0] == "gpasswd":
            groups[cmd[3]].remove(cmd[2])
        elif cmd[0] == "groupdel":
            del groups[cmd[1]]
        return subprocess.CompletedProcess(cmd, 0, "", "")

    class Grp:
        @staticmethod
        def getgrnam(name):
            if name not in groups:
                raise KeyError(name)
            return type("G", (), {"gr_mem": list(groups[name]), "gr_gid": 1234})()

    monkeypatch.setattr(linux, "run", run)
    monkeypatch.setattr(linux, "grp", Grp)
    monkeypatch.setattr(linux, "_stop_sesman_children", lambda end_sessions: None)
    removed: list[str] = []  # never the host's /run/freerdp-sesman: the real one is tested below
    real_probe = lis.probe_socket

    def probe(path, timeout=1.0):  # blind to the host's /run (this box may run a session manager)
        return real_probe(path, timeout) if path.startswith(str(tmp_path)) else lis.MISSING

    monkeypatch.setattr(lis, "probe_socket", probe)
    real_isdir = linux.os.path.isdir
    monkeypatch.setattr(linux.os.path, "isdir",
                        lambda p: real_isdir(p) if str(p).startswith(str(tmp_path)) else False)
    monkeypatch.setattr(linux, "_remove_socket", lambda path: removed.append(path))
    return type("Box", (), {"linux": linux, "server": Server(server, "20261129.5", "k9", "a"),
                            "groups": groups, "ran": ran, "unit": tmp_path / "units" / linux.SESMAN,
                            "tmp": tmp_path, "removed": removed})


@linux_only
def test_socket_install_update_and_uninstall(box, capsys):
    linux = box.linux
    sock = lis.Listen(socket=lis.DEFAULT_SOCKET)
    record = linux.install("sesman", None, box.server, for_user="alice", listen=sock)
    unit = box.unit.read_text(encoding="utf-8")
    assert "--socket /run/freerdp-sesman/sesman.socket --socket-group freerdp-sesman" in unit
    assert "[Service]\nRuntimeDirectory=freerdp-sesman\n" in unit  # systemd makes the folder
    assert box.groups == {"freerdp-sesman": ["alice"]}
    assert {"kind": "group", "name": "freerdp-sesman"} in record.items
    assert {"kind": "member", "group": "freerdp-sesman", "user": "alice"} in record.items
    out = capsys.readouterr().out
    assert ('Added alice to the group freerdp-sesman: log in again (or run "newgrp freerdp-sesman") '
            "to use it in this terminal; a new SSH login has it already.") in out
    assert lis.of(rec.load(box.tmp / "system")) == sock
    assert linux.connect_lines(record)[0] == ("To connect from another computer: ssh -L "
                                              "13388:/run/freerdp-sesman/sesman.socket <user>@<this computer>,")

    # an update without a listener option keeps the socket (never back on a port by itself)
    record = linux.install("sesman", None, box.server, for_user="alice", listen=None)
    assert "--socket " in box.unit.read_text(encoding="utf-8") and lis.of(record) == sock
    assert sum(i["kind"] == "member" for i in record.items) == 1  # not added twice

    # an update asked for an address moves it there: the fix line doctor gives works as typed
    record = linux.install("sesman", None, box.server, for_user="alice", listen=lis.Listen("127.0.0.1"))
    text = box.unit.read_text(encoding="utf-8")
    assert "--bind 127.0.0.1 --port 3388 " in text and "--socket" not in text
    assert "now on 127.0.0.1:3388" in capsys.readouterr().out

    for item in reversed(record.items):
        linux.undo(item, record, end_sessions=False)
    out = capsys.readouterr().out
    assert box.groups == {} and not box.unit.exists()
    assert "== removed alice from the group freerdp-sesman" in out
    assert "== removed the group freerdp-sesman (no members left)" in out


@linux_only
def test_a_group_with_other_members_is_kept(box, capsys):
    linux = box.linux
    record = linux.install("sesman", None, box.server, for_user="alice",
                           listen=lis.Listen(socket=lis.DEFAULT_SOCKET))
    box.groups["freerdp-sesman"].append("bob")
    for item in reversed(record.items):
        linux.undo(item, record, end_sessions=False)
    assert box.groups == {"freerdp-sesman": ["bob"]}
    assert box.removed == [lis.DEFAULT_SOCKET]  # after the unit stopped
    assert "kept the group freerdp-sesman: other users are still in it (bob)" in capsys.readouterr().out


@linux_only
def test_a_group_that_was_there_is_not_ours(box):
    box.groups["freerdp-sesman"] = ["alice"]
    record = box.linux.install("sesman", None, box.server, for_user="alice",
                               listen=lis.Listen(socket=lis.DEFAULT_SOCKET))
    assert not any(i["kind"] in ("group", "member") for i in record.items)


@linux_only
def test_root_is_never_added(box):
    record = box.linux.install("sesman", None, box.server, for_user="root",
                               listen=lis.Listen(socket=lis.DEFAULT_SOCKET))
    assert box.groups == {"freerdp-sesman": []}
    assert not any(i["kind"] == "member" for i in record.items)


@linux_only
def test_a_server_without_socket_is_refused(box, monkeypatch):
    from rdp_kit_server.util import Stop

    monkeypatch.setattr(box.linux, "sesman_has_socket", lambda path: False)
    with pytest.raises(Stop, match="can't listen on a socket yet; use --bind/--port"):
        box.linux.install("sesman", None, box.server, for_user="alice",
                          listen=lis.Listen(socket=lis.DEFAULT_SOCKET))
    assert not box.unit.exists() and box.groups == {}


@linux_only
def test_a_file_at_the_socket_path_is_never_replaced(box, tmp_path):
    from rdp_kit_server.util import Stop

    there = tmp_path / "srv"
    there.mkdir()
    (there / "s.socket").write_text("mine", encoding="utf-8")
    with pytest.raises(Stop, match="is not a socket"):
        box.linux.install("sesman", None, box.server, for_user="alice",
                          listen=lis.Listen(socket=str(there / "s.socket")))
    assert (there / "s.socket").read_text(encoding="utf-8") == "mine"
    with pytest.raises(Stop, match="is not there"):
        box.linux.install("sesman", None, box.server, for_user="alice",
                          listen=lis.Listen(socket=str(tmp_path / "nope" / "s.socket")))


@linux_only
def test_a_plain_install_stays_on_127_0_0_1(box):
    record = box.linux.install("sesman", None, box.server, for_user="alice", listen=None)
    assert "--bind 127.0.0.1 --port 3388 " in box.unit.read_text(encoding="utf-8")
    assert lis.of(record) == lis.Listen() and box.groups == {}


@linux_only
def test_sesman_has_socket_reads_help_on_stderr(monkeypatch, tmp_path):
    from rdp_kit_server import linux

    for err, want in (("  --socket <path>  listen on ...\n", True), ("  --bind <addr>\n", False)):
        monkeypatch.setattr(linux, "run", lambda cmd, err=err, **k: subprocess.CompletedProcess(cmd, 0, "", err))
        assert linux.sesman_has_socket(Path(tmp_path)) is want


@linux_only
def test_remove_socket_removes_only_a_socket(tmp_path, capsys, monkeypatch):
    from rdp_kit_server import linux

    path = tmp_path / "s.socket"
    monkeypatch.chdir(tmp_path)  # bound by a short relative name: a deep tmp_path passes AF_UNIX's 108 bytes
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.bind(path.name)
    s.close()
    linux._remove_socket(str(path))
    assert not path.exists() and f"== removed the socket {path}" in capsys.readouterr().out
    path.write_text("mine", encoding="utf-8")
    linux._remove_socket(str(path))
    linux._remove_socket(str(tmp_path / "none"))
    assert path.read_text(encoding="utf-8") == "mine"


def test_an_update_elsewhere_keeps_its_port(monkeypatch, tmp_path):
    """Windows and macOS: install with no --port over an install keeps the port it has."""
    from rdp_kit_server import bundle

    server = tmp_path / "server"
    server.mkdir()
    (server / "MANIFEST").write_text("FreeRDP's shadow server 20261129.5\n", encoding="utf-8")
    monkeypatch.setattr(bundle, "SERVER", server)
    monkeypatch.setattr(cli.sys, "platform", "win32")
    got = []

    class Elsewhere:
        @staticmethod
        def record_dir(mode):
            return tmp_path / "system"

        @staticmethod
        def install(mode, port, server, headless_user=None, for_user=None, video=None, listen=None,
                    udp=None, firewall=None, camera=None, **switches):
            got.append(port)

    monkeypatch.setattr(cli, "plat", lambda: Elsewhere)
    base = ["install", "--mode", "service", "--bundle", str(server)]
    assert cli._do(cli._inner_parser().parse_args(base)) == 0
    record = rec.new(tmp_path / "system", mode="service", port=4000, server_version="1", kit_release="k")
    record.save()
    assert cli._do(cli._inner_parser().parse_args(base)) == 0
    assert cli._do(cli._inner_parser().parse_args([*base, "--port", "5000"])) == 0
    assert got == [3388, 4000, 5000]


def test_install_is_for_the_sudo_user_not_root(monkeypatch):
    monkeypatch.setattr(cli.sys, "platform", "linux")
    for me, sudo_user, want in (("alice", "", "alice"), ("root", "alice", "alice"), ("root", "", "root"),
                                ("root", "root", "root"), ("alice", "bob", "alice")):
        monkeypatch.setattr(cli.getpass, "getuser", lambda me=me: me)
        monkeypatch.setenv("SUDO_USER", sudo_user)
        assert cli.installing_user() == want, (me, sudo_user)


# the kit's unit from 20261129.10 on: its comments quote the options install rewrites
SESMAN_UNIT_10 = """[Service]
ExecStart=/opt/freerdp-host/bin/freerdp-shadow-sesman --bind 127.0.0.1 --port 3388 --headless-group freerdp-headless --shadow /opt/freerdp-host/bin/freerdp-shadow-cli -- /gfx-av1 /gfx-av2
# A Unix socket instead of 127.0.0.1:3388 (only root and one group may connect):
# replace "--bind 127.0.0.1 --port 3388" with "--socket
# /run/freerdp-sesman/sesman.socket --socket-group freerdp-sesman" (rdp-kit-server
# install --socket does it), then a client comes in with
RuntimeDirectory=freerdp-sesman
RuntimeDirectoryMode=0755
Restart=on-failure
"""


@linux_only
def test_only_the_exec_line_is_rewritten_not_the_comments():
    from rdp_kit_server.linux import with_listen

    for listen in (lis.Listen(socket=lis.DEFAULT_SOCKET), lis.Listen("::1", 4000), lis.Listen()):
        text = with_listen(SESMAN_UNIT_10, listen)
        assert '# replace "--bind 127.0.0.1 --port 3388" with "--socket' in text  # the comment as it was
        assert text.count("RuntimeDirectory=") == 1  # the kit's own, not a second one
        start = [line for line in text.splitlines() if line.startswith("ExecStart=")][0]
        assert " ".join(listen.inner_args()) in start or "--socket-group freerdp-sesman" in start
    start = [ln for ln in with_listen(SESMAN_UNIT_10, lis.Listen(socket=lis.DEFAULT_SOCKET)).splitlines()
             if ln.startswith("ExecStart=")][0]
    assert f"--socket {lis.DEFAULT_SOCKET} --socket-group freerdp-sesman --headless-group" in start
    assert "--bind" not in start


@linux_only
def test_install_relabels_the_server_where_selinux_is_on(box, monkeypatch):
    linux = box.linux
    monkeypatch.setattr(linux, "selinux_enabled", lambda: True)
    monkeypatch.setattr(linux.shutil, "which", lambda name: f"/usr/sbin/{name}")
    linux.install("sesman", None, box.server, for_user="alice", listen=lis.Listen())
    relabel = box.ran.index(["restorecon", "-R", str(linux.OPT)])
    assert relabel < box.ran.index(["systemctl", "daemon-reload"])  # before systemd runs it


@pytest.mark.parametrize("system", ["windows", "macos"])
def test_the_tunnel_ends_where_the_server_listens(system, tmp_path):
    """Seen on the CI's Windows (2026-12-22): bound to another address alone, install still said 127.0.0.1."""
    import importlib

    module = importlib.import_module(f"rdp_kit_server.{system}")
    record = rec.new(tmp_path, mode="service", port=3388, server_version="1", kit_release="1")
    assert "ssh -L 13388:127.0.0.1:3388 " in module.connect_lines(record)[0]
    lis.store(record, lis.Listen("192.0.2.5"))
    assert "ssh -L 13388:192.0.2.5:3388 " in module.connect_lines(record)[0]
    lis.store(record, lis.Listen("192.0.2.5,127.0.0.1"))
    assert "ssh -L 13388:127.0.0.1:3388 " in module.connect_lines(record)[0]
