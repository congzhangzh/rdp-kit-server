"""The session manager's StateDirectory= (kit commit d163184bdd): systemd makes /var/lib/freerdp-shadow-sesman for
the key of its QUIC resets and never removes it, so uninstall does; update and rollback leave it."""

from __future__ import annotations

import pytest
from test_safe_update import newer, old_bundle
from test_udp import SESMAN_UNIT, box, linux_only  # noqa: F401 - the fixture

from rdp_kit_server import cli
from rdp_kit_server import listen as lis

LINES = ["RuntimeDirectory=freerdp-sesman", "RuntimeDirectoryMode=0755",
         "StateDirectory=freerdp-shadow-sesman", "StateDirectoryMode=0700"]


@pytest.fixture
def key(box):  # noqa: F811
    """What systemd and the session manager made there."""
    path = box.linux.SESMAN_STATE / "quic-reset.key"
    path.parent.mkdir(parents=True)
    path.write_bytes(bytes(32))
    return path


def _uninstall(mode):
    return cli._do(cli._inner_parser().parse_args(["uninstall", "--mode", mode]))


@linux_only
def test_uninstall_removes_the_session_managers_key(box, key, capsys):  # noqa: F811
    record = box.linux.install("sesman", None, box.server, listen=None)
    assert not any("freerdp-shadow-sesman" in str(i.get("path")) and "var-lib" in str(i.get("path"))
                   for i in record.items)  # as in a record from before: nothing in it names the folder
    assert _uninstall("sesman") == 0
    assert not key.parent.exists() and key.parent.parent.exists()
    out = capsys.readouterr().out
    assert out.index("== stopping freerdp-shadow-sesman.service") < out.index(f"== removed {key.parent} (the session")


@linux_only
def test_the_users_own_desktops_uninstall_leaves_it(box, key):  # noqa: F811
    box.linux.install("user-unit", None, box.server, listen=None)
    assert _uninstall("user-unit") == 0
    assert key.exists()


@linux_only
def test_update_and_rollback_leave_it(box, key):  # noqa: F811
    linux = box.linux
    linux.install("sesman", None, old_bundle(box), listen=None)
    linux.install("sesman", None, newer(box), listen=None)
    linux.rollback(linux.back_plan("sesman"))
    assert key.exists()
    assert _uninstall("sesman") == 0 and not key.parent.exists()  # after it, uninstall takes it all the same


@linux_only
def test_a_link_there_is_left_alone(box):  # noqa: F811
    other = box.tmp / "other"
    other.mkdir()
    (other / "file").write_text("x", encoding="utf-8")
    box.linux.SESMAN_STATE.parent.mkdir()
    box.linux.SESMAN_STATE.symlink_to(other)
    assert box.linux.sweep_sesman_state() == [] and (other / "file").exists()


@linux_only
@pytest.mark.parametrize("listen", [None, lis.Listen("192.0.2.5"), lis.Listen(socket=lis.DEFAULT_SOCKET)])
def test_every_change_to_the_unit_keeps_its_folders(box, monkeypatch, listen):  # noqa: F811
    linux = box.linux
    monkeypatch.setattr(linux, "sesman_has_tcp_congestion", lambda path: True)
    monkeypatch.setattr(linux, "server_has_quic", lambda path, sesman: True)
    unit = SESMAN_UNIT.replace("[Service]\n", "[Unit]\nDescription=x\n\n[Service]\n") + "\n".join(LINES) + "\n"
    (box.server.path / linux.SESMAN).write_text(unit, encoding="utf-8")
    on = {"udp": True, "quic": 3388} if not (listen and listen.socket) else {}
    linux.install("sesman", None, box.server, listen=listen, tcp_congestion="system", video={"av2": False}, **on)
    text = linux.with_usb(box.sesman_unit.read_text(encoding="utf-8"), ["0781:5581"], polkit=True)
    assert text != unit and "FREERDP_SHADOW_USB_ALLOW" in text and ("--quic" in text or listen and listen.socket)
    assert [line for line in text.splitlines() if "Directory" in line] == LINES
