"""--free-memory-after <minutes> (the session manager's option of the same name): off by default, kept by an
update, 0 turns it off; refused, never ignored, where the server can't do it."""

from __future__ import annotations

import shlex
import sys

import pytest
from test_udp import SESMAN_UNIT, exec_line

from rdp_kit_server import cli, settings
from rdp_kit_server import freememory as fm
from rdp_kit_server.util import Stop

linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")


def test_the_unit_gets_the_option_once_and_loses_it_again():
    on = fm.with_free(SESMAN_UNIT, 10)
    assert exec_line(on).startswith("ExecStart=/opt/freerdp-host/bin/freerdp-shadow-sesman --free-memory-after 10 ")
    again = exec_line(fm.with_free(on, 5))
    assert again.count("--free-memory-after") == 1 and "--free-memory-after 5 " in again
    assert fm.with_free(on, 0) == SESMAN_UNIT


@linux_only
def test_off_by_default_kept_and_turned_off(box, monkeypatch, capsys):
    linux = box.linux
    monkeypatch.setattr(linux, "sesman_has_free_memory", lambda path: True)

    def unit():
        return box.sesman_unit.read_text(encoding="utf-8")

    record = linux.install("sesman", None, box.server)
    assert record.free_memory_after == 0 and "--free-memory-after" not in unit()
    assert "memory is given back" not in capsys.readouterr().out
    plan = linux.plan("sesman", None, box.server, free_memory=10)
    assert ("   the picture's memory is given back: never -> after 10 minutes without a connection"
            in linux.describe(plan))
    record = linux.install("sesman", None, box.server, free_memory=10)
    assert record.free_memory_after == 10 and "--free-memory-after 10 " in unit()
    said = capsys.readouterr().out
    assert "== the picture's memory is given back: after 10 minutes without a connection (GNOME only so far)" in said
    assert fm.RUNNING in said
    assert linux.plan("sesman", None, box.server).free_memory == 10  # an update keeps it
    record = linux.install("sesman", None, box.server, free_memory=0)
    assert record.free_memory_after == 0 and "--free-memory-after" not in unit()


@linux_only
def test_refused_where_the_server_cannot(box, monkeypatch):
    linux = box.linux
    monkeypatch.setattr(linux, "sesman_has_free_memory", lambda path: False)
    with pytest.raises(Stop, match="its --help has no --free-memory-after"):
        linux.install("sesman", None, box.server, free_memory=10)
    with pytest.raises(Stop, match="for the Linux session manager"):
        linux.plan("user-unit", None, box.server, free_memory=10)
    linux.install("sesman", None, box.server, free_memory=0)  # off: nothing needed


def test_the_option_parses_and_passes_through():
    for argv, want in (([], None), (["--free-memory-after", "0"], 0), (["--free-memory-after", "10080"], 10080)):
        assert cli.parser().parse_args(["install", *argv]).free_memory_after == want
        assert cli._inner_parser().parse_args(["install", "--mode", "sesman", *argv]).free_memory_after == want
    for wrong in ("10081", "-1", "5m", "1.5", "", "٣"):
        with pytest.raises(SystemExit):
            cli.parser().parse_args(["install", f"--free-memory-after={wrong}"])


def test_status_says_it_in_words():
    line = "/opt/freerdp-host/bin/freerdp-shadow-sesman --free-memory-after 1 --port 3388 -- /gfx-av1"
    text = settings.words(settings.parse(shlex.split(line)))
    assert "the picture's memory is given back after 1 minute without a connection (GNOME)" in text
    assert "other options" not in text
    assert "memory" not in settings.words(settings.parse(shlex.split(line.replace("--free-memory-after 1 ", ""))))
