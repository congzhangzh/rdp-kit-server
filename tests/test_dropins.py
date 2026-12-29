"""A drop-in beside the unit that sets ExecStart= itself pins the server's arguments: install's
switches have no effect. install never moves it (the release manager, 2026-12-01); it and doctor
say so, with the command to retire it. A drop-in that only sets the environment is fine."""

from __future__ import annotations

import subprocess

from test_udp import linux_only

from rdp_kit_server import record as rec
from rdp_kit_server.checks import WARN

# the shapes seen on a real host: a hand-written ExecStart override, an environment-only one,
# and a retired copy (not *.conf: systemd doesn't read it)
PINNING = """[Service]
# HEVC 4:4:4
ExecStart=
ExecStart=/opt/freerdp-host/bin/freerdp-shadow-sesman --bind 127.0.0.1 --port 3388 -- /gfx-av1 /gfx-av2 /gfx-hevc:i444
"""
ENVIRONMENT = """[Service]
Environment=FREERDP_SHADOW_CODEC=av1:rate-control:cq,av1:cq-level:26
"""


def _dropins(folder, opt=None):
    """opt: the test's own server folder for the pinning one's program (must-fix A refuses a drop-in whose
    program isn't there, and this host's real /opt/freerdp-host must never decide a test)."""
    folder.mkdir(parents=True)
    (folder / "hevc.conf").write_text(_pinning(opt), encoding="utf-8")
    (folder / "encoder.conf").write_text(ENVIRONMENT, encoding="utf-8")
    (folder / "old.conf.retired-20261130-1301").write_text(PINNING, encoding="utf-8")
    return folder / "hevc.conf"


def _pinning(opt) -> str:
    return PINNING.replace("/opt/freerdp-host", str(opt)) if opt else PINNING


@linux_only
def test_only_an_execstart_override_pins(box):
    linux = box.linux
    pin = _dropins(box.tmp / "units" / f"{linux.SESMAN}.d")
    assert linux.pinning_dropins(box.tmp / "units", linux.SESMAN) == [pin]
    assert linux.pinning_dropins(box.tmp / "nowhere", linux.SESMAN) == []


@linux_only
def test_the_retire_command_renames_beside_and_restarts(box):
    linux = box.linux
    path = box.tmp / "units" / f"{linux.SESMAN}.d" / "hevc.conf"
    assert linux.retire_command(path, linux.SESMAN, True) == (
        f"sudo mv '{path}' '{path}.retired-'$(date +%Y%m%d-%H%M) && sudo systemctl daemon-reload && "
        "sudo systemctl restart freerdp-shadow-sesman")
    assert linux.retire_command(path, linux.USER_UNIT, False).endswith(
        "&& systemctl --user daemon-reload && systemctl --user restart freerdp-shadow")


@linux_only
def test_install_says_it_and_leaves_the_file_alone(box, capsys):
    linux = box.linux
    pin = _dropins(box.tmp / "units" / f"{linux.SESMAN}.d", linux.OPT)
    record = linux.install("sesman", None, box.server, video={"hevc": False})
    out = capsys.readouterr().out
    assert (f"!! {pin} sets ExecStart= itself: it pins the server's arguments, so install's --enable-/--disable- "
            "switches, --bind and --port have no effect. To retire it by hand, "
            "when no one is connected: sudo mv") in out
    assert "encoder.conf" not in out and "retired-2026" not in out
    assert pin.read_text(encoding="utf-8") == _pinning(linux.OPT)  # never moved, never changed
    assert not any(str(pin) in str(i) for i in record.items)  # and not recorded


@linux_only
def test_doctor_warns(box, monkeypatch):
    linux = box.linux
    pin = _dropins(box.tmp / "units" / f"{linux.SESMAN}.d", linux.OPT)
    (linux.OPT / "bin").mkdir(parents=True)  # the program it starts is there now
    (linux.OPT / "bin" / "freerdp-shadow-sesman").write_text("", encoding="utf-8")
    record = rec.new(box.tmp / "system", mode="sesman", port=3388, server_version="1", kit_release="k")
    monkeypatch.setattr(linux, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, "", ""))
    found = [c for c in linux.doctor(record, None) if c.id == "dropin"]
    assert [(c.status, c.text) for c in found] == [(WARN, linux.pinning_text(pin))]
    first, manual = found[0].fix.split("\n")
    assert first.startswith("uvx rdp-kit-server install (it asks before moving it aside; like any update it restarts "
                            "the session manager, which disconnects connected clients for a moment")
    assert manual.strip() == "or by hand, when no one is connected: " + linux.retire_command(pin, linux.SESMAN, True)


# --- must-fix A (the product owner's brief, 2026-12-03): a kept pinning drop-in whose program the
# update removes. Decided at the plan, before anything changes: no terminal, or "n" -> refused;
# "y" -> moved aside (uninstall puts it back); a program that stays -> today's way.

def _x_old(box, monkeypatch, stays=False):
    """A first install whose server has bin/x-old, a drop-in that starts it, then a new server
    without it (or with it, stays=True)."""
    linux = box.linux
    monkeypatch.setattr(linux, "asks", lambda: False)
    old = box.server.path / "bin" / "x-old"
    old.write_text("#!/bin/sh\n", encoding="utf-8")
    linux.install("sesman", None, box.server, video={"hevc": False})
    if not stays:
        old.unlink()
    pin = box.tmp / "units" / f"{linux.SESMAN}.d" / "pin.conf"
    pin.parent.mkdir(parents=True)
    program = linux.OPT / "bin" / "x-old"
    pin.write_text(f"[Service]\nExecStart=\nExecStart=-{program} --bind 192.0.2.5 --port 3388 -- /gfx-av1\n",
                   encoding="utf-8")
    box.ran.clear()
    return pin, program


def _sums(box) -> dict[str, str]:
    """sha256 of the unit, every file of the server's folders and the record."""
    import hashlib

    linux = box.linux
    files = [box.sesman_unit, rec.path_in(box.tmp / "system")]
    for tree in (linux.OPT, linux.OPT.with_name(linux.OPT.name + ".previous")):
        files += sorted(p for p in tree.rglob("*") if p.is_file()) if tree.exists() else []
    return {str(f): hashlib.sha256(f.read_bytes()).hexdigest() for f in files}


def _refused(box, pin, program, excinfo):
    text = str(excinfo.value)
    assert text.startswith(f"{pin} starts {program}, which this update removes, so the server could not start "
                           "after this install. Nothing has been changed. Retire it by hand, when no one is "
                           f"connected: sudo mv '{pin}' ")
    assert text.endswith("; then: uvx rdp-kit-server install --bind 192.0.2.5 --port 3388")
    assert not [c for c in box.ran if "stop" in c or "enable" in c]  # the server never stopped


@linux_only
def test_a_removed_program_without_a_terminal_is_refused_before_any_change(box, monkeypatch):
    import pytest

    from rdp_kit_server.util import Stop
    pin, program = _x_old(box, monkeypatch)
    before = _sums(box)
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("never asked without a terminal"))
    with pytest.raises(Stop) as excinfo:
        box.linux.install("sesman", None, box.server, video={"hevc": False})
    _refused(box, pin, program, excinfo)
    assert _sums(box) == before and pin.read_text(encoding="utf-8").endswith("/gfx-av1\n")


@linux_only
def test_a_removed_program_in_a_terminal_n_is_refused_too(box, monkeypatch):
    import pytest

    from rdp_kit_server.util import Stop
    linux = box.linux
    pin, program = _x_old(box, monkeypatch)
    before = _sums(box)
    monkeypatch.setattr(linux, "asks", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    with pytest.raises(Stop) as excinfo:
        linux.install("sesman", None, box.server, video={"hevc": False})
    _refused(box, pin, program, excinfo)
    assert _sums(box) == before and pin.exists()


@linux_only
def test_a_removed_program_in_a_terminal_y_is_moved_aside_and_put_back(box, monkeypatch, capsys):
    linux = box.linux
    pin, program = _x_old(box, monkeypatch)
    monkeypatch.setattr(linux, "asks", lambda: True)
    asked = []

    def answer(prompt):  # asked before anything changes: the old server is still in its place
        asked.append((prompt, (linux.OPT / "bin" / "x-old").exists(), [c for c in box.ran if "stop" in c]))
        return "y"

    monkeypatch.setattr("builtins.input", answer)
    record = linux.install("sesman", None, box.server, video={"hevc": False})
    aside = pin.with_name("pin.conf" + linux.DISABLED)
    assert asked == [(f"Move it aside to {aside}? [Y/n] ", True, [])]
    out = capsys.readouterr().out
    assert f"A drop-in {pin} starts {program}, which this update removes: the server could not start with it." in out
    assert not pin.exists() and aside.exists() and not program.exists()  # installed
    item = {"kind": "dropin-moved", "path": str(pin), "aside": str(aside)}
    assert item in record.items and item in rec.load(box.tmp / "system").items  # recorded
    assert len(asked) == 1  # not asked a second time where install moves drop-ins
    linux.undo(item, record, False)  # uninstall puts it back
    assert pin.exists() and not aside.exists()


@linux_only
def test_a_program_that_stays_keeps_todays_way(box, monkeypatch, capsys):
    pin, program = _x_old(box, monkeypatch, stays=True)
    record = box.linux.install("sesman", None, box.server, video={"hevc": False})
    assert f"!! {box.linux.pinning_text(pin)}. To retire it by hand" in capsys.readouterr().out
    assert pin.exists() and program.exists() and not any(i["kind"] == "dropin-moved" for i in record.items)


@linux_only
def test_the_dry_run_says_it_would_refuse(box, monkeypatch):
    from rdp_kit_server import previous
    linux = box.linux
    pin, program = _x_old(box, monkeypatch)
    before = _sums(box)
    plan = linux.plan("sesman", None, box.server, video={"hevc": False})
    lines = linux.describe(plan)
    assert f"   !! would refuse: {pin} starts {program}, which this update removes" in lines
    assert lines[-1].startswith(previous.DRY_REFUSED + f"{pin} starts {program}, which this update removes")
    assert linux.would_refuse(plan) and _sums(box) == before
    monkeypatch.setattr(linux, "asks", lambda: True)  # in a terminal install would ask
    lines = linux.describe(plan)
    assert (f"   {pin} starts {program}, which this update removes: install would ask before moving it aside, "
            "and refuse on \"n\".") in lines
    assert not linux.would_refuse(plan) and lines[-1] == previous.DRY_LAST


@linux_only
def test_doctor_names_a_program_that_is_missing_now(box, monkeypatch):
    from rdp_kit_server.checks import FIX
    linux = box.linux
    pin, program = _x_old(box, monkeypatch, stays=True)
    record = rec.load(box.tmp / "system")
    found = [c for c in linux.doctor(record, None) if c.id == "dropin"]
    assert [c.status for c in found] == [WARN]  # there: today's warning
    (linux.OPT / "bin" / "x-old").unlink()
    found = [c for c in linux.doctor(record, None) if c.id == "dropin"]
    assert [(c.status, c.text) for c in found] == [
        (FIX, f"{pin} starts {program}, which isn't there: the server can't start with it")]
    assert linux.retire_command(pin, linux.SESMAN, True) in found[0].fix


@linux_only
def test_where_a_program_is_after_the_install(box, tmp_path):
    linux = box.linux
    opt, new = tmp_path / "opt" / "freerdp-host", tmp_path / "new"
    (new / "bin").mkdir(parents=True)
    (new / "bin" / "stays").write_text("", encoding="utf-8")
    (opt / "bin").mkdir(parents=True)
    (opt / "bin" / "now").write_text("", encoding="utf-8")
    (tmp_path / "elsewhere").write_text("", encoding="utf-8")
    kept = opt.with_name(opt.name + ".previous")
    assert linux.program_after(str(opt / "bin" / "stays"), opt, new, True) == (True, True)
    assert linux.program_after(str(opt / "bin" / "now"), opt, new, True) == (False, True)
    # the kept version's folder gets the server that is there now, when the update keeps one
    assert linux.program_after(str(kept / "bin" / "now"), opt, new, True) == (True, True)
    assert linux.program_after(str(kept / "bin" / "stays"), opt, new, True) == (False, True)
    assert linux.program_after(str(tmp_path / "elsewhere"), opt, new, True) == (True, False)
    assert linux.program_after(str(tmp_path / "gone"), opt, new, True) == (False, False)


@linux_only
def test_the_program_a_drop_in_starts(tmp_path, box):
    linux = box.linux
    pin = tmp_path / "x.conf"
    for text, want in (("[Service]\nExecStart=\nExecStart=/a/b --x\n", "/a/b"),
                       ("ExecStart=/first\nExecStart=\nExecStart=@-/opt/../opt/p argv0 \\\n  --y\n", "/opt/p"),
                       ("ExecStart=\"/with space/p\" -x\n", "/with space/p"),
                       ("ExecStart=bare-name\n", None), ("ExecStart=%h/p\n", None), ("ExecStart=\n", None)):
        pin.write_text(text, encoding="utf-8")
        assert linux.dropin_program(pin) == want, text


@linux_only
def test_install_by_hand_asks_before_it_stops_the_server(box, monkeypatch):
    """A question while the server is stopped locks out who can't answer it: the terminal may be gone."""
    linux = box.linux
    pin, _ = _x_old(box, monkeypatch, stays=True)
    monkeypatch.setattr(linux, "asks", lambda: True)
    asked = []
    monkeypatch.setattr("builtins.input", lambda prompt: asked.append([c for c in box.ran if "stop" in c]) or "y")
    record = linux.install("sesman", None, box.server, video={"hevc": False})
    assert asked == [[]] and [c for c in box.ran if "stop" in c]
    assert not pin.exists() and [i for i in record.items if i["kind"] == "dropin-moved"]


@linux_only
def test_the_address_in_a_drop_in_is_waited_for_after_the_start(box, monkeypatch):
    """At the record's address nobody listens then, and a good install or rollback ended as a failed one."""
    linux = box.linux
    pin, _ = _x_old(box, monkeypatch, stays=True)  # 192.0.2.5
    monkeypatch.setattr(linux, "_wait_listen", lambda listen, seconds: listen.text() == "192.0.2.5:3388")
    linux.install("sesman", None, box.server, video={"hevc": False})
    linux.rollback(linux.back_plan("sesman"))
    assert pin.exists()
