"""The codec switches (the product owner's v2, 2026-12-01): --enable-/--disable- hevc, av1, av2,
h264 (each on by default), --max-chroma 444|420, --max-bit-depth 10|8, and UDP's pair
--enable-udp/--disable-udp (renamed from --udp/--no-udp, no alias). Each choice is recorded and
kept by an update; the server's options carry a value each, so a later one wins (WinPR)."""

from __future__ import annotations

import pytest
from test_udp import SESMAN_UNIT, USER_UNIT, box, exec_line, linux_only  # noqa: F401  (box: a fixture)

from rdp_kit_server import cli, codecs
from rdp_kit_server import record as rec
from rdp_kit_server.util import Stop

V = codecs.Video


def test_the_defaults_offer_everything_at_444_and_10_bit():
    assert codecs.args(V(), "linux") == ["/gfx-av1:profile:high", "/gfx-av2:profile:high", "/gfx-hevc:i444",
                                         "/gfx-avc420", "/gfx-avc444"]


def test_windows_and_macos_keep_h264_at_420_and_macos_hevc_too():
    assert codecs.args(V(), "windows")[2:] == ["/gfx-hevc:i444", "/gfx-avc420", "-gfx-avc444"]
    assert codecs.args(V(), "macos")[2:] == ["/gfx-hevc:i420", "/gfx-avc420", "-gfx-avc444"]


def test_420_and_8_bit_are_a_ceiling_for_every_codec():
    assert codecs.args(V(max_chroma=420, max_bit_depth=8), "linux") == [
        "/gfx-av1:profile:low", "/gfx-av2:profile:low", "/gfx-hevc:i420", "/gfx-avc420", "-gfx-avc444",
        "/codec:hevc:bit-depth:8"]


def test_each_codec_turns_off_on_its_own():
    assert codecs.args(V(hevc=False, av1=False, h264=False), "linux") == [
        "/gfx-av1:off", "/gfx-av2:profile:high", "/gfx-hevc:off", "-gfx-avc420", "-gfx-avc444"]
    # 8-bit is HEVC's: nothing to say when HEVC is off
    assert "/codec:hevc:bit-depth:8" not in codecs.args(V(hevc=False, max_bit_depth=8), "linux")


def test_the_kits_options_are_replaced_in_place():
    line = exec_line(SESMAN_UNIT)
    assert codecs.replace_in(line, V(), "linux").endswith(
        "--shadow /opt/freerdp-host/bin/freerdp-shadow-cli -- /gfx-av1:profile:high /gfx-av2:profile:high "
        "/gfx-hevc:i444 /gfx-avc420 /gfx-avc444")
    user = exec_line(USER_UNIT).replace("/sec:tls", "/sec:tls /multitransport")
    new = codecs.replace_in(user, V(av2=False), "linux")
    assert "/port:3388 /sec:tls /multitransport /gfx-av1:profile:high /gfx-av2:off /gfx-hevc:i444" in new
    # a line that had them in any form (a hand edit, a macOS plist's) has each once, ours
    odd = "x /gfx-av1:profile:low  -gfx-avc444 /gfx-hevc:i420 /codec:hevc:bit-depth:8 /sec:tls"
    assert codecs.replace_in(odd, V(), "linux") == (
        "x /gfx-av1:profile:high /gfx-av2:profile:high /gfx-hevc:i444 /gfx-avc420 /gfx-avc444 /sec:tls")
    # and replacing twice changes nothing more
    assert codecs.replace_in(codecs.replace_in(line, V(), "linux"), V(), "linux") == \
        codecs.replace_in(line, V(), "linux")


def test_the_choice_keeps_what_was_not_asked_and_never_none():
    old = V(hevc=False, max_chroma=420)
    assert codecs.merged(old, {"hevc": None, "av1": False, "max_chroma": None}) == V(
        hevc=False, av1=False, max_chroma=420)
    assert codecs.merged(None, {}) == V()
    with pytest.raises(Stop, match="at least one of HEVC, AV1, AV2, H.264 stays enabled"):
        codecs.merged(None, {"hevc": False, "av1": False, "av2": False, "h264": False})


def test_a_record_from_before_the_switches_has_the_defaults(tmp_path):
    record = rec.new(tmp_path, mode="sesman", port=3388, server_version="1", kit_release="k")
    record.save()
    assert codecs.of(rec.load(tmp_path)) == V()  # so its next update offers HEVC too
    codecs.store(record, V(hevc=False))
    record.save()
    assert codecs.of(rec.load(tmp_path)) == V(hevc=False)


def test_doctors_line():
    assert codecs.summary(V(), udp=False) == "Video: HEVC, AV1, AV2, H.264 enabled; up to 4:4:4, 10-bit; UDP off"
    assert codecs.summary(V(hevc=False, max_chroma=420, max_bit_depth=8), h264=False) == (
        "Video: AV1, AV2 enabled (HEVC off); up to 4:2:0, 8-bit")


# --- the command line ------------------------------------------------------------------------


def test_the_flags_parse_and_pass_through():
    args = cli.parser().parse_args(["install", "--disable-hevc", "--enable-av1", "--max-chroma", "420",
                                    "--max-bit-depth", "8"])
    assert cli.video_asked(args) == {"hevc": False, "av1": True, "av2": None, "h264": None,
                                     "max_chroma": 420, "max_bit_depth": 8}
    inner = cli._inner_parser().parse_args(["install", "--mode", "sesman", *cli.video_inner_args(args)])
    assert cli.video_asked(inner) == cli.video_asked(args)
    assert cli.video_asked(cli.parser().parse_args(["install"])) == dict.fromkeys(
        [*codecs.CODECS, "max_chroma", "max_bit_depth"])


@pytest.mark.parametrize("argv", [["--udp"], ["--no-udp"], ["--disable-hev"], ["--enable-hevc", "--disable-hevc"],
                                  ["--max-chroma", "422"], ["--max-bit-depth", "12"]])
def test_old_names_short_forms_and_wrong_values_are_refused(argv, capsys):
    with pytest.raises(SystemExit) as e:
        cli.parser().parse_args(["install", *argv])
    assert e.value.code == 2


# --- install: the unit, an update, the record (Linux, systemd stubbed) -------------------------


@linux_only
def test_install_writes_the_choice_and_an_update_keeps_it(box, capsys):
    linux = box.linux
    record = linux.install("sesman", None, box.server, video={"hevc": None})
    assert exec_line(box.sesman_unit.read_text(encoding="utf-8")).endswith(
        "-- /gfx-av1:profile:high /gfx-av2:profile:high /gfx-hevc:i444 /gfx-avc420 /gfx-avc444")
    assert codecs.of(record) == V()

    record = linux.install("sesman", None, box.server, video={"av2": False, "max_chroma": 420})
    line = exec_line(box.sesman_unit.read_text(encoding="utf-8"))
    assert line.endswith("-- /gfx-av1:profile:low /gfx-av2:off /gfx-hevc:i420 /gfx-avc420 -gfx-avc444")
    assert "== Video: HEVC, AV1, H.264 enabled (AV2 off); up to 4:2:0, 10-bit now" in capsys.readouterr().out

    # an update with no switch keeps them, in the record and the unit
    record = linux.install("sesman", None, box.server)
    assert codecs.of(rec.load(box.tmp / "system")) == V(av2=False, max_chroma=420)
    assert exec_line(box.sesman_unit.read_text(encoding="utf-8")) == line
    assert "Video:" not in capsys.readouterr().out


@linux_only
def test_udp_and_codecs_together_in_the_user_unit(box):
    from rdp_kit_server import listen as lis

    box.linux.install("user-unit", None, box.server, listen=lis.Listen("192.0.2.5"), udp=True,
                      video={"max_bit_depth": 8})
    assert exec_line(box.unit.read_text(encoding="utf-8")).endswith(
        "/bind-address:192.0.2.5 /port:3388 /multitransport /sec:tls /gfx-av1:profile:high "
        "/gfx-av2:profile:high /gfx-hevc:i444 /gfx-avc420 /gfx-avc444 /codec:hevc:bit-depth:8")


@pytest.mark.parametrize("platform, flag, said", [
    ("linux", "--disable-h264", codecs.H264_NONE_HERE), ("linux", "--enable-h264", codecs.H264_NONE_HERE),
    ("win32", "--disable-h264", f"--disable-h264: {codecs.H264_OFF}"), ("darwin", "--enable-h264", None)])
def test_what_install_says_about_h264(platform, flag, said, monkeypatch, capsys, tmp_path):
    from rdp_kit_server import bundle

    server = tmp_path / "server"
    server.mkdir()
    (server / "MANIFEST").write_text("FreeRDP's shadow server 20261201.1\n", encoding="utf-8")
    monkeypatch.setattr(bundle, "SERVER", server)
    monkeypatch.setattr(cli.sys, "platform", platform)

    class Elsewhere:
        needs_admin = staticmethod(lambda mode: True)
        why_admin = staticmethod(lambda mode, port, headless_user: [])
        record_dir = staticmethod(lambda mode: tmp_path / "system")
        connect_lines = staticmethod(lambda record: [])

    monkeypatch.setattr(cli, "plat", lambda: Elsewhere)
    monkeypatch.setattr(cli, "is_admin", lambda: False)
    monkeypatch.setattr(cli, "run_as_admin", lambda inner, why: 0)
    monkeypatch.setattr(cli, "pick_mode", lambda asked: ("sesman", False, ""))
    assert cli.main(["install", flag]) == 0
    out = capsys.readouterr().out
    if said:
        assert said in out
    assert "H.264" not in out.replace(said or "", "")
