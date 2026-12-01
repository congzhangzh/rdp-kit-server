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


def _dropins(folder):
    folder.mkdir(parents=True)
    (folder / "hevc.conf").write_text(PINNING, encoding="utf-8")
    (folder / "encoder.conf").write_text(ENVIRONMENT, encoding="utf-8")
    (folder / "old.conf.retired-20261130-1301").write_text(PINNING, encoding="utf-8")
    return folder / "hevc.conf"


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
    pin = _dropins(box.tmp / "units" / f"{linux.SESMAN}.d")
    record = linux.install("sesman", None, box.server, video={"hevc": False})
    out = capsys.readouterr().out
    assert (f"!! {pin} sets ExecStart= itself: it pins the server's arguments, so install's --enable-/--disable- "
            "switches, --max-chroma, --max-bit-depth, --bind and --port have no effect. To retire it by hand, "
            "when no one is connected: sudo mv") in out
    assert "encoder.conf" not in out and "retired-2026" not in out
    assert pin.read_text(encoding="utf-8") == PINNING  # never moved, never changed
    assert not any(str(pin) in str(i) for i in record.items)  # and not recorded


@linux_only
def test_doctor_warns(box, monkeypatch):
    linux = box.linux
    pin = _dropins(box.tmp / "units" / f"{linux.SESMAN}.d")
    record = rec.new(box.tmp / "system", mode="sesman", port=3388, server_version="1", kit_release="k")
    monkeypatch.setattr(linux, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, "", ""))
    found = [c for c in linux.doctor(record, None) if c.id == "dropin"]
    assert [(c.status, c.text) for c in found] == [(WARN, linux.pinning_text(pin))]
    first, manual = found[0].fix.split("\n")
    assert first.startswith("uvx rdp-kit-server install (it asks before moving it aside; like any update it restarts "
                            "the session manager, which disconnects connected clients for a moment")
    assert manual.strip() == "or by hand, when no one is connected: " + linux.retire_command(pin, linux.SESMAN, True)
