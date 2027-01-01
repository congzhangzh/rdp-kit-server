"""The server never listens wider than the person said (2027-01-01): `install --port` keeps the address and
`--bind` the port; `rollback` says where the server will listen again, and asks when more could reach it then."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest
from test_safe_update import newer, old_bundle, snapshot, win  # noqa: F401  (win: a fixture)

from rdp_kit_server import cli, previous
from rdp_kit_server import listen as lis
from rdp_kit_server import record as rec

linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")
MESH = lis.Listen("192.0.2.10", 3400)
TWO = "127.0.0.1,192.0.2.10"


# --- install: --bind and --port -----------------------------------------------------------------


@pytest.mark.parametrize("bind, port, had, want", [
    (None, 3401, MESH, lis.Listen("192.0.2.10", 3401)),
    ("127.0.0.1", None, MESH, lis.Listen("127.0.0.1", 3400)),
    (None, 3401, lis.Listen(TWO, 3400), lis.Listen(TWO, 3401)),
    ("192.0.2.20", 3402, MESH, lis.Listen("192.0.2.20", 3402)),
    # a first install, and a server on a socket, which has neither: the defaults
    (None, 3401, None, lis.Listen("127.0.0.1", 3401)),
    ("192.0.2.10", None, None, lis.Listen("192.0.2.10", 3388)),
    (None, 3401, lis.Listen(socket=lis.DEFAULT_SOCKET), lis.Listen("127.0.0.1", 3401)),
    ("192.0.2.10", None, lis.Listen(socket=lis.DEFAULT_SOCKET), lis.Listen("192.0.2.10", 3388))])
def test_each_keeps_the_others_present_value(bind, port, had, want):
    assert lis.from_options(bind, port, None, None, had) == want


def test_a_socket_and_no_option_are_as_before():
    assert lis.from_options(None, None, None, None, MESH) is None
    assert lis.from_options(None, None, lis.DEFAULT_SOCKET, None, MESH) == lis.Listen(socket=lis.DEFAULT_SOCKET)


@linux_only
@pytest.mark.parametrize("argv, now", [(["--port", "3401"], "192.0.2.10:3401"),
                                       (["--bind", "127.0.0.1"], "127.0.0.1:3400"),
                                       (["--bind", "192.0.2.20", "--port", "3402"], "192.0.2.20:3402")])
def test_the_command_hands_both_on(box, monkeypatch, capsys, argv, now):
    """The whole command, for the user's own desktop: what install was told, and what it had."""
    monkeypatch.setattr(cli, "need_server", lambda: box.server)
    monkeypatch.setattr(box.linux, "connect_lines", lambda record: [])
    monkeypatch.setattr(box.linux, "install_hints", lambda record: [])
    box.linux.install("user-unit", None, box.server, listen=MESH)
    assert cli.main(["install", "--mode", "user-unit", *argv]) == 0
    assert lis.of(rec.load(box.tmp / "user")).text() == now
    assert f"== it listened on 192.0.2.10:3400, now on {now}" in capsys.readouterr().out


@linux_only
def test_from_the_socket_install_says_both(box, capsys):
    box.linux.install("sesman", None, box.server, listen=lis.Listen(socket=lis.DEFAULT_SOCKET))
    had = lis.of(rec.load(box.tmp / "system"))
    box.linux.install("sesman", None, box.server, listen=lis.from_options(None, 3401, None, None, had))
    assert f"== it listened on {lis.DEFAULT_SOCKET}, now on 127.0.0.1:3401" in capsys.readouterr().out


# --- rollback: who could reach it ---------------------------------------------------------------


def record(bind="127.0.0.1", port=3388, socket="", udp=False, quic=0) -> rec.Record:
    return rec.Record("sesman", port, "1", "k", bind=bind, socket=socket, udp=udp, quic=quic)


@pytest.mark.parametrize("live, kept, wider", [
    (record(), record("192.0.2.10"), True),
    (record("192.0.2.10"), record("192.0.2.10,192.0.2.20"), True),
    (record("192.0.2.10"), record("192.0.2.20"), True),
    (record("192.0.2.10"), record("0.0.0.0"), True),
    (record("192.0.2.10"), record("::"), True),
    (record("0.0.0.0"), record("2001:db8::5"), True),
    (record(), record(udp=True), True),
    (record(), record(quic=3388), True),
    (record(socket="/run/x.socket"), record(), True),
    (record(), record(), False),
    (record("192.0.2.10"), record(), False),
    (record("0.0.0.0"), record("192.0.2.10"), False),
    (record("::"), record("2001:db8::5"), False),
    (record(TWO), record("192.0.2.10"), False),
    (record(port=3400), record(), False),
    (record(udp=True, quic=3388), record(), False),
    (record(udp=True, quic=3388), record(udp=True, quic=4433), False),
    (record(), record(socket="/run/x.socket"), False)])
def test_who_could_reach_it_then(live, kept, wider):
    assert previous.reached_by_more(live, kept) is wider


def test_what_changes_is_said_from_and_to():
    assert previous.reach_changes(record(port=3400), record("192.0.2.10", udp=True, quic=3388)) == [
        "   address: from 127.0.0.1 to 192.0.2.10", "   port: from 3400 to 3388", "   UDP: from off to on",
        "   QUIC: from off to on (UDP 3388)"]
    assert previous.reach_changes(record(socket="/run/x.socket"), record()) == [
        "   address: from the socket /run/x.socket to 127.0.0.1", "   port: from none to 3388"]
    assert previous.reach_changes(record(), record()) == []


# --- rollback: the command ----------------------------------------------------------------------


def terminal(monkeypatch, answer: str | None) -> list[str]:
    """A terminal that answers so, or none. What was asked."""
    asked: list[str] = []
    monkeypatch.setattr(sys.stdin, "isatty", lambda: answer is not None, raising=False)

    def typed(prompt):
        asked.append(prompt)
        if answer == "EOF":
            raise EOFError
        return answer

    monkeypatch.setattr("builtins.input", typed)
    return asked


@pytest.fixture
def narrowed(box):
    """The finder's case: on the network with UDP, then `install --bind 127.0.0.1 --disable-udp`."""
    box.linux.install("user-unit", None, old_bundle(box), listen=lis.Listen("192.0.2.10"), udp=True)
    box.linux.install("user-unit", None, box.server, listen=lis.Listen("127.0.0.1"), udp=False)
    box.ran.clear()
    return box


QUESTION = ("The server will listen on 192.0.2.10:3388 (with UDP) again; now it listens on 127.0.0.1:3388. Go back all "
            "the same? [y/N] ")


@linux_only
@pytest.mark.parametrize("answer", ["", "n", "EOF", "what"])
def test_at_a_terminal_it_asks_and_the_default_is_no(narrowed, monkeypatch, capsys, answer):
    asked, before = terminal(monkeypatch, answer), snapshot(narrowed.tmp)
    assert cli.main(["rollback"]) == 2
    out = capsys.readouterr().out
    assert asked == [QUESTION]
    assert "   address: from 127.0.0.1 to 192.0.2.10\n   UDP: from off to on\n" in out
    assert "Not going back.\nNothing was changed." in out
    assert snapshot(narrowed.tmp) == before and not [c for c in narrowed.ran if "stop" in c]


@linux_only
def test_a_yes_goes_back(narrowed, monkeypatch):
    asked = terminal(monkeypatch, "y")
    assert cli.main(["rollback"]) == 0
    assert asked == [QUESTION] and lis.of(rec.load(narrowed.tmp / "user")).text() == "192.0.2.10:3388"


@linux_only
def test_without_a_terminal_it_stops_with_its_own_code(narrowed, monkeypatch, capsys):
    asked, before = terminal(monkeypatch, None), snapshot(narrowed.tmp)
    assert cli.main(["rollback"]) == previous.WIDER == 5
    out = capsys.readouterr().out
    assert asked == [] and "rdp-kit-server rollback --wider\nNothing was changed." in out
    assert snapshot(narrowed.tmp) == before and not [c for c in narrowed.ran if "stop" in c]
    # the part with the rights never goes wider unasked either
    assert cli._do(cli._inner_parser().parse_args(["rollback", "--mode", "user-unit"])) == 5
    assert snapshot(narrowed.tmp) == before
    # and the command it printed does it
    assert cli.main(["rollback", "--wider"]) == 0
    assert asked == [] and lis.of(rec.load(narrowed.tmp / "user")).text() == "192.0.2.10:3388"


@linux_only
def test_a_unit_changed_by_hand_counts_as_what_it_starts(box, monkeypatch, capsys):
    """It comes back byte for byte: its record says 127.0.0.1, its own line every address."""
    box.linux.install("user-unit", None, old_bundle(box), listen=None)
    unit = box.unit.read_text(encoding="utf-8")
    box.unit.write_text(unit.replace("/bind-address:127.0.0.1", "/bind-address:0.0.0.0"), encoding="utf-8")
    box.linux.install("user-unit", None, newer(box), listen=None)
    terminal(monkeypatch, None)
    assert cli.main(["rollback"]) == 5
    assert "   address: from 127.0.0.1 to 0.0.0.0" in capsys.readouterr().out


@linux_only
def test_the_way_to_narrower_settings_asks_nothing(box, monkeypatch, capsys):
    box.linux.install("user-unit", None, old_bundle(box), listen=None)
    box.linux.install("user-unit", None, newer(box), listen=lis.Listen("192.0.2.10"), udp=True)
    asked = terminal(monkeypatch, None)
    assert cli.main(["rollback"]) == 0
    out = capsys.readouterr().out
    assert asked == [] and out.index("   address: from 192.0.2.10 to 127.0.0.1") < out.index("== Stopping the server")


@linux_only
def test_the_dry_run_shows_the_same_lines(narrowed, monkeypatch, capsys):
    asked, before = terminal(monkeypatch, "y"), snapshot(narrowed.tmp)
    assert cli.main(["rollback", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert asked == [] and snapshot(narrowed.tmp) == before
    assert "   address: from 127.0.0.1 to 192.0.2.10\n   UDP: from off to on\n" in out and "rollback asks first" in out


@linux_only
def test_the_yes_goes_to_the_part_with_the_rights(box, monkeypatch):
    linux = box.linux
    linux.install("sesman", None, old_bundle(box), listen=lis.Listen("192.0.2.10"))
    linux.install("sesman", None, box.server, listen=lis.Listen("127.0.0.1"))
    got = []
    monkeypatch.setattr(cli, "is_admin", lambda: False)
    monkeypatch.setattr(cli, "run_as_admin", lambda inner, why: got.append(inner) or 0)
    terminal(monkeypatch, None)
    assert cli.main(["rollback"]) == 5 and got == []  # before any password is asked
    assert cli.main(["rollback", "--wider"]) == 0
    assert got == [["_do", "rollback", "--mode", "sesman", "--wider"]]


def test_windows_asks_the_same(win, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setattr(cli, "plat", lambda: win.w)
    w = win.w
    w.install("service", 3388, win.bundle("20261130.6", "k7"), video={}, listen=lis.Listen("192.0.2.10"), udp=True)
    w.install("service", 3388, win.bundle("20261202.9", "x"), video={}, listen=lis.Listen("127.0.0.1"), udp=False)
    assert "   address: from 127.0.0.1 to 192.0.2.10" in w.describe_back(w.back_plan("service"))
    terminal(monkeypatch, None)
    win.state["ran"].clear()
    args = ["rollback", "--mode", "service"]
    assert cli._do(cli._inner_parser().parse_args(args)) == 5
    assert win.state["ran"] == []
    no_hub = type("Hub", (), {name: staticmethod(lambda mode: None) for name in ("follow", "service_follows")})
    monkeypatch.setattr(cli, "_hub", lambda: no_hub)
    assert cli._do(cli._inner_parser().parse_args([*args, "--wider"])) == 0
    assert w.options_of(win.state["command"])[0] == "/bind-address:192.0.2.10"


# --- what the help says ---------------------------------------------------------------------------


def test_the_help_says_10_bit_by_name():
    wide = {**os.environ, "PYTHONUTF8": "1", "COLUMNS": "400"}
    out = subprocess.run([sys.executable, "-m", "rdp_kit_server", "install", "--help"], capture_output=True,
                         encoding="utf-8", errors="replace", env=wide).stdout
    av1 = next(line for line in out.splitlines() if "offer AV1" in line)
    assert "10-bit when the app asks for it by name" in av1 and "8-bit only" not in av1
