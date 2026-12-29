"""update --check, update --auto and the line in status: nobody is asked until somebody wants it."""

from __future__ import annotations

import json
import socket
import time

import pytest
from fake_releases import HAVE, NEW, fake, release  # noqa: F401  (fake: a fixture)

from rdp_kit_server import cli, update, updates
from rdp_kit_server import record as rec


@pytest.fixture
def here(monkeypatch, tmp_path):
    """A server of release HAVE, installed for this user in a folder of the test."""
    monkeypatch.setattr(rec, "system_dir", lambda: tmp_path / "system")
    monkeypatch.setattr(rec, "user_dir", lambda: tmp_path / "user")
    record = rec.new(tmp_path / "user", mode="user-unit", port=3388, server_version="20261229.1", kit_release=HAVE)
    record.tool_version = HAVE
    record.save()

    class Platform:
        @staticmethod
        def status(record):
            return True, ["the server: running"]

    monkeypatch.setattr(cli, "plat", lambda: Platform)
    monkeypatch.setattr(updates, "way", lambda: (updates.UVX, f"uvx {updates.NAME}@latest"))
    monkeypatch.setattr(update, "_terminal", lambda: True)
    return tmp_path / "user"


def status(capsys) -> str:
    capsys.readouterr()
    assert cli.main(["status"]) == 0
    return capsys.readouterr().out


def test_as_it_comes_status_asks_nobody(fake, here, capsys, monkeypatch):  # noqa: F811
    tried = []
    for name in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(socket.socket, name, lambda *a: tried.append(a))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: tried.append(a))
    assert status(capsys) == "the server: running\n"
    assert fake.requests == [] and tried == [] and not (here / "updates.json").exists()


def test_a_check_is_one_request_and_status_remembers_it(fake, here, capsys):  # noqa: F811
    assert cli.main(["update", "--check"]) == 0
    out = capsys.readouterr().out
    assert out == (f"Version {NEW} is here (you have {HAVE}).\nWhat is new: Something is better.\n"
                   f"To update: uvx {updates.NAME}@latest install\n")
    assert fake.requests == ["/releases"]
    assert f"Version {NEW} is here: " in status(capsys)
    assert fake.requests == ["/releases"]  # said again, asked nobody
    record = rec.load(here)
    record.tool_version = NEW  # updated since
    record.save()
    assert status(capsys) == "the server: running\n"


def test_no_newer_version_and_no_network(fake, here, capsys):  # noqa: F811
    fake.answers["/releases"] = [release(updates.NAME, HAVE)]
    assert cli.main(["update", "--check"]) == 0
    assert capsys.readouterr().out == f"You have the newest version for this system ({HAVE}).\n"
    fake.close()
    assert cli.main(["update", "--check"]) == 1
    assert capsys.readouterr().out.startswith("Can't tell if there is a newer version: no answer from 127.0.0.1")


def test_turned_on_status_looks_once_a_day_at_a_terminal_only(fake, here, capsys, monkeypatch):  # noqa: F811
    assert cli.main(["update", "--auto", "on"]) == 0
    assert "asks" not in capsys.readouterr().err and fake.requests == []
    monkeypatch.setattr(update, "_terminal", lambda: False)
    assert status(capsys) == "the server: running\n" and fake.requests == []
    monkeypatch.setattr(update, "_terminal", lambda: True)
    assert f"Version {NEW} is here" in status(capsys)
    assert f"Version {NEW} is here" in status(capsys)
    assert len(fake.requests) == 1
    state = json.loads((here / "updates.json").read_text(encoding="utf-8"))
    (here / "updates.json").write_text(json.dumps(state | {"next": time.time() - 1}), encoding="utf-8")
    status(capsys)
    assert len(fake.requests) == 2
    monkeypatch.setattr(update, "_terminal", lambda: False)  # a script reads what it always read
    assert status(capsys) == "the server: running\n"
    assert cli.main(["update", "--auto", "off"]) == 0
    state = json.loads((here / "updates.json").read_text(encoding="utf-8"))
    (here / "updates.json").write_text(json.dumps(state | {"next": 0}), encoding="utf-8")
    monkeypatch.setattr(update, "_terminal", lambda: True)
    status(capsys)
    assert len(fake.requests) == 2


def test_turned_on_without_a_network_status_is_silent_and_quick(here, capsys, monkeypatch):
    def slow(*_):
        time.sleep(5)
        raise updates.Failed("no answer")

    monkeypatch.setattr(updates, "fetch", slow)
    monkeypatch.setattr(update, "PATIENCE", 0.3)
    cli.main(["update", "--auto", "on"])
    begin = time.monotonic()
    assert status(capsys) == "the server: running\n"
    assert status(capsys) == "the server: running\n"  # and not again at once
    assert time.monotonic() - begin < 2


@pytest.mark.parametrize("text", ["", "[]", "{", '{"newest": 3}', '{"newest": {"version": "x"}}',
                                  '{"newest": {"version": "20261229.1"}}', '{"next": "x", "look": "yes"}'])
def test_a_spoilt_file_is_no_reason_to_fail(here, capsys, text, monkeypatch):
    monkeypatch.setattr(updates, "fetch", lambda *a: pytest.fail("asked"))
    (here / "updates.json").write_text(text, encoding="utf-8")
    assert status(capsys) == "the server: running\n"


def test_uninstall_leaves_nothing_of_it(here):
    update.auto(True)
    rec.load(here).path.unlink()
    update.forget()
    assert not here.exists()
