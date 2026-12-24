"""The server's certificate and its key (certpair.py): doctor says the server's own sentence, install and update
stop before anything changes, rollback stops only for a missing file. Pairs are made by openssl, in tmp_path."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from test_macos_ids import _doctor as mac_doctor
from test_no_op import up  # noqa: F401  (a fixture)
from test_safe_update import newer, old_bundle, snapshot, win  # noqa: F401  (win: a fixture)
from test_status_restart import linux_cli  # noqa: F401  (a fixture)

from rdp_kit_server import certpair as cp
from rdp_kit_server import cli
from rdp_kit_server.util import Stop

linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")
OPENSSL = shutil.which("openssl")
pytestmark = pytest.mark.skipif(not OPENSSL, reason="no openssl to make a pair with")


@pytest.fixture(scope="module")
def cert_files(tmp_path_factory) -> Path:
    """rsa and ec: a pair each; other.key: no certificate's; locked.key, locked1.key: rsa.key with a password, in
    both PEM forms. Made now: no key is ever in the repository."""
    if not OPENSSL:  # another module may use this fixture
        pytest.skip("no openssl to make a pair with")
    at = tmp_path_factory.mktemp("made")
    conf = at / "openssl.cnf"  # its own: a Windows runner's openssl may look for one that isn't there
    conf.write_text("[req]\ndistinguished_name = dn\n[dn]\n", encoding="utf-8")

    def openssl(*args: str) -> None:
        subprocess.run([OPENSSL, *args], cwd=at, check=True, capture_output=True, stdin=subprocess.DEVNULL,
                       env={**os.environ, "OPENSSL_CONF": str(conf)}, timeout=60)

    openssl("genrsa", "-out", "rsa.key", "2048")
    openssl("genrsa", "-out", "other.key", "2048")
    openssl("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", "ec.key")
    for name in ("rsa", "ec"):
        openssl("req", "-x509", "-new", "-key", f"{name}.key", "-subj", "/CN=test", "-days", "2", "-out",
                f"{name}.crt")
    openssl("pkcs8", "-topk8", "-in", "rsa.key", "-out", "locked.key", "-passout", "pass:secret", "-v2",
            "aes-256-cbc")
    openssl("ec", "-in", "ec.key", "-aes256", "-passout", "pass:secret", "-out", "locked1.key")
    (at / "empty").write_bytes(b"")
    (at / "text").write_text("hello\n", encoding="utf-8")
    return at


def put(cert_files: Path, folder: Path, crt: str | None, key: str | None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, source in ((cp.CRT, crt), (cp.KEY, key)):
        (folder / name).unlink(missing_ok=True)
        if source:
            shutil.copyfile(cert_files / source, folder / name)
    return folder


CASES = [("rsa.crt", "rsa.key", cp.GOOD), ("ec.crt", "ec.key", cp.GOOD), (None, None, cp.NONE),
         ("rsa.crt", "other.key", cp.MISMATCH), ("rsa.crt", "ec.key", cp.MISMATCH), ("ec.crt", "rsa.key", cp.MISMATCH),
         (None, "rsa.key", cp.NO_CRT), ("rsa.crt", None, cp.NO_KEY),
         ("empty", "rsa.key", cp.CRT_INVALID), ("text", "rsa.key", cp.CRT_INVALID),
         ("rsa.key", "rsa.key", cp.CRT_INVALID),
         ("rsa.crt", "empty", cp.KEY_INVALID), ("rsa.crt", "text", cp.KEY_INVALID),
         ("rsa.crt", "rsa.crt", cp.KEY_INVALID),
         ("rsa.crt", "locked.key", cp.KEY_PASSWORD), ("ec.crt", "locked1.key", cp.KEY_PASSWORD)]


@pytest.mark.parametrize(("crt", "key", "code"), CASES)
def test_every_case_is_told_apart_and_nothing_is_touched(cert_files, tmp_path, crt, key, code):
    folder = put(cert_files, tmp_path / "shadow", crt, key)
    before = snapshot(tmp_path)
    pair = cp.look(folder)
    assert pair.code == code and pair.wrong == (code not in (cp.GOOD, cp.NONE))
    lines = cp.doctor_checks(folder)
    if not pair.wrong:
        assert lines == []
        cp.stop_install(folder)
        assert cp.before_rollback(folder) == ""
    else:
        assert [(c.id, c.status, c.text) for c in lines] == [("certificate", "fix", pair.text(cp.SERVER[code]))]
        assert str(folder) in lines[0].text and "{" not in lines[0].text and "doesn't start" in lines[0].text
        with pytest.raises(Stop) as stopped:
            cp.stop_install(folder)
        said = str(stopped.value)
        assert said.startswith("Nothing was changed. ") and "so the new server would not start" in said
        assert "un the same command again." in said and "{" not in said and "start it again" not in said
        if code in cp.MISSING:
            with pytest.raises(Stop, match="so the old server would lock every app out"):
                cp.before_rollback(folder)
        else:
            assert cp.before_rollback(folder).startswith("Warning: ")
    assert snapshot(tmp_path) == before


def test_a_folder_that_is_not_there_is_a_first_install(tmp_path):
    assert cp.look(tmp_path / "none" / "shadow").code == cp.NONE


def test_a_link_to_nowhere_and_a_folder_are_there_but_closed(cert_files, tmp_path):
    folder = put(cert_files, tmp_path / "shadow", "rsa.crt", None)
    (folder / cp.KEY).mkdir()
    assert cp.look(folder).code == cp.KEY_CLOSED
    if sys.platform != "win32":  # a link needs rights there
        (folder / cp.KEY).rmdir()
        (folder / cp.KEY).symlink_to("nowhere")
        assert cp.look(folder).code == cp.KEY_CLOSED


@pytest.mark.skipif(sys.platform == "win32" or cp.is_root(), reason="a user whom chmod stops")
def test_a_file_that_cannot_be_read_is_never_called_missing(cert_files, tmp_path):
    folder = put(cert_files, tmp_path / "shadow", "rsa.crt", "rsa.key")
    (folder / cp.KEY).chmod(0)
    assert (cp.look(folder).code, cp.look(folder).why) == (cp.KEY_CLOSED, "Permission denied")
    # another user's folder: what we can't read says nothing about its server
    assert cp.look(folder, own=False).code == cp.UNSEEN
    folder.chmod(0)
    try:
        assert cp.look(folder, own=False).code == cp.UNSEEN and cp.look(folder).code == cp.CRT_CLOSED
        assert cp.doctor_checks(folder, own=False) == []
        cp.stop_install(folder, own=False)
        assert cp.before_rollback(folder, own=False) == ""
    finally:
        folder.chmod(0o700)


@linux_only
@pytest.mark.parametrize("mode", ["user-unit", "sesman"])
def test_a_wrong_pair_stops_an_update_before_anything_changes(box, cert_files, mode, monkeypatch):
    linux, folder = box.linux, box.tmp / "home" / ".config" / "freerdp" / "shadow"
    linux.install(mode, None, old_bundle(box), listen=None)
    new = newer(box)
    for crt, key in (("rsa.crt", "other.key"), ("rsa.crt", None), (None, "rsa.key"), ("rsa.crt", "locked.key")):
        put(cert_files, folder, crt, key)
        before, box.ran[:] = snapshot(box.tmp), []
        with pytest.raises(Stop, match="^Nothing was changed. "):
            linux.install(mode, None, new, listen=None)
        assert snapshot(box.tmp) == before and not [c for c in box.ran if "stop" in c]
    put(cert_files, folder, "rsa.crt", "rsa.key")
    assert linux.install(mode, None, new, listen=None).server_version == new.version


@linux_only
def test_a_rollback_stops_only_for_a_missing_file(box, cert_files, capsys):
    linux, folder = box.linux, box.tmp / "home" / ".config" / "freerdp" / "shadow"
    old, new = old_bundle(box), newer(box)
    linux.install("user-unit", None, old, listen=None)
    linux.install("user-unit", None, new, listen=None)
    for crt, key in (("rsa.crt", None), (None, "rsa.key")):
        put(cert_files, folder, crt, key)
        before = snapshot(box.tmp)
        with pytest.raises(Stop, match="so the old server would lock every app out"):
            linux.back_plan("user-unit")
        assert snapshot(box.tmp) == before
    put(cert_files, folder, "rsa.crt", "other.key")
    capsys.readouterr()
    assert linux.rollback(linux.back_plan("user-unit")).server_version == old.version
    assert capsys.readouterr().out.startswith("Warning: the certificate ")


@linux_only
def test_root_looks_at_the_installing_persons_pair_only(box, monkeypatch):
    linux = box.linux
    monkeypatch.setattr(linux.os, "geteuid", lambda: 0)
    monkeypatch.setattr(linux, "_home", lambda user: Path("/homes") / user if user else None)
    monkeypatch.setenv("SUDO_USER", "mia")
    assert linux.cert_folder("sesman", "ann") == (Path("/homes/ann/.config/freerdp/shadow"), False)
    assert linux.cert_folder("sesman") == (Path("/homes/mia/.config/freerdp/shadow"), False)
    monkeypatch.delenv("SUDO_USER")
    assert linux.cert_folder("sesman") == (None, False)


WRONG = [(crt, key) for crt, key, code in CASES if code not in (cp.GOOD, cp.NONE)]


@linux_only
@pytest.mark.parametrize("mode", ["user-unit", "sesman"])
def test_a_restart_never_stops_a_server_that_would_not_come_back(linux_cli, cert_files, mode, monkeypatch,  # noqa: F811
                                                                 capsys):
    u, folder = linux_cli, linux_cli.tmp / "home" / ".config" / "freerdp" / "shadow"
    u.linux.install(mode, None, u.server)
    clients = []
    monkeypatch.setattr(u.linux, "restart_clients", lambda record: clients.append(1) or 0)
    for crt, key in WRONG:
        put(cert_files, folder, crt, key)
        before = snapshot(u.tmp)
        u.ran.clear()
        capsys.readouterr()
        assert cli.main(["restart"]) == 2
        said = capsys.readouterr().out
        assert "Nothing was changed, and a server that is running goes on. " in said
        assert "so the server would not start again" in said
        assert "Restarted" not in said and "== restarting" not in said
        assert not u.ran and not u.asked and not clients and snapshot(u.tmp) == before
    for crt, key in (("rsa.crt", "rsa.key"), (None, None)):  # a pair, or a first start
        put(cert_files, folder, crt, key)
        assert cli.main(["restart"]) == 0
        assert "Restarted: " in capsys.readouterr().out


def test_a_windows_restart_looks_with_the_administrators_eyes(win, cert_files, monkeypatch, capsys):  # noqa: F811
    w, folder = win.w, win.tmp / "Roaming" / "FreeRDP" / "shadow"
    w.install("service", 3388, win.bundle("20261130.6", "k7"), video={}, listen=None)
    monkeypatch.setattr(cli, "plat", lambda: w)
    monkeypatch.setattr(w, "restart", lambda record: pytest.fail("the service was stopped"))
    put(cert_files, folder, "rsa.crt", None)
    capsys.readouterr()
    assert cli._do(cli._inner_parser().parse_args(["restart", "--mode", "service"])) != 0
    assert "so the server would not start again" in capsys.readouterr().out


def test_the_install_command_stops_before_a_password_is_asked(cert_files, tmp_path, monkeypatch, capsys):
    folder = put(cert_files, tmp_path / "shadow", "rsa.crt", "other.key")

    class Here:
        cert_folder = staticmethod(lambda mode, user=None: (folder, True))
        record_dir = staticmethod(lambda mode: tmp_path / "system")

    server = type("S", (), {"version": "1", "kit_release": "k", "path": tmp_path})()
    monkeypatch.setattr(cli, "plat", lambda: Here)
    monkeypatch.setattr(cli, "need_server", lambda: server)
    monkeypatch.setattr(cli, "pick_mode", lambda mode: ("service", False, ""))
    for step in ("camera_switch", "run_as_admin", "_do"):
        monkeypatch.setattr(cli, step, lambda *a, **k: pytest.fail("a step ran"))
    assert cli.main(["install"]) == 2
    out = capsys.readouterr().out
    assert "Nothing was changed. The certificate " in out and "Installed" not in out


def test_windows_update_and_rollback(win, cert_files, capsys):  # noqa: F811
    w, folder = win.w, win.tmp / "Roaming" / "FreeRDP" / "shadow"
    old, new = win.bundle("20261130.6", "k7"), win.bundle("20261202.9", "20261202.4")
    w.install("service", 3388, old, video={}, listen=None)
    put(cert_files, folder, "rsa.crt", "other.key")
    before, command = snapshot(win.tmp), win.state["command"]
    with pytest.raises(Stop, match="so the new server would not start"):
        w.install("service", 3388, new, video={}, listen=None)
    assert snapshot(win.tmp) == before and win.state["command"] == command
    put(cert_files, folder, "rsa.crt", "rsa.key")
    w.install("service", 3388, new, video={}, listen=None)
    put(cert_files, folder, "rsa.crt", None)
    with pytest.raises(Stop, match="so the old server would lock every app out"):
        w.back_plan("service")
    put(cert_files, folder, "rsa.crt", "other.key")
    capsys.readouterr()
    w.rollback(w.back_plan("service"))
    assert "Warning: the certificate " in capsys.readouterr().out


def test_macos_names_the_pair_and_not_the_permissions(cert_files, tmp_path, monkeypatch):
    from rdp_kit_server import macos

    folder = put(cert_files, tmp_path / "shadow", "rsa.crt", "other.key")

    def doctor(own: bool):
        monkeypatch.setattr(macos, "cert_folder", lambda mode, user=None: (folder, own))
        return mac_doctor(monkeypatch, tmp_path, loaded=set(), root_server=True, legacy_plist=False)

    checks = doctor(True)
    assert "don't belong together" in checks["certificate"].text and "grants" not in checks
    put(cert_files, folder, "rsa.crt", "rsa.key")
    checks = doctor(True)
    assert "certificate" not in checks and checks["grants"].note == ""
    if sys.platform != "win32" and not cp.is_root():  # without root nobody can look: the log is named
        (folder / cp.KEY).chmod(0)
        checks = doctor(False)
        assert "certificate" not in checks and macos.DAEMON_LOG in checks["grants"].note
