"""The per-codec switches (the product owner's drafts/codec-switch-values.v2, Boss Cong's go
2026-12-02): --enable-<codec>[=<bits>:<colour>] and --disable-<codec>, a ceiling ("up to"), bits
first; --max-chroma / --max-bit-depth gone (they stop with the per-codec form; a record that has
them is turned into per-codec ceilings once). UDP's pair --enable-udp/--disable-udp. Each choice is
recorded and kept by an update; the server's options carry a value each, so a later one wins
(WinPR)."""

from __future__ import annotations

import pytest
from test_udp import SESMAN_UNIT, USER_UNIT, exec_line, linux_only

from rdp_kit_server import cli, codecs, settings
from rdp_kit_server import record as rec
from rdp_kit_server.util import Stop

V = codecs.Video
LOW = {"hevc_chroma": 420, "av1_chroma": 420, "av2_chroma": 420, "h264_chroma": 420}


def test_the_defaults_offer_everything_up_to_444_but_h264_and_hevc_is_plain_everywhere():
    # H.264 stays 4:2:0 on Linux too (product plan, 2026-12-05): the GPU's VA-API encoder is 4:2:0
    assert codecs.args(V(), "linux") == ["/gfx-av1:profile:high", "/gfx-av2:profile:high", "/gfx-hevc:on",
                                         "/gfx-avc420", "-gfx-avc444"]


def test_windows_and_macos_keep_h264_at_420_and_macos_hevc_is_plain_too():
    # the Mac's 4:4:4 default (the release manager's brief, item 3): no more :i420 there
    assert codecs.args(V(), "windows")[2:] == ["/gfx-hevc:on", "/gfx-avc420", "-gfx-avc444"]
    assert codecs.args(V(), "macos")[2:] == ["/gfx-hevc:on", "/gfx-avc420", "-gfx-avc444"]


def test_each_codec_has_its_own_ceiling():
    assert codecs.args(V(**LOW, hevc_bits=8), "linux") == [
        "/gfx-av1:profile:low", "/gfx-av2:profile:low", "/gfx-hevc:i420", "/gfx-avc420", "-gfx-avc444",
        "/codec:hevc:bit-depth:8"]
    assert codecs.args(V(av1_chroma=420), "linux")[:3] == [
        "/gfx-av1:profile:low", "/gfx-av2:profile:high", "/gfx-hevc:on"]
    assert codecs.args(V(hevc_bits=8), "linux")[2:] == ["/gfx-hevc:on", "/gfx-avc420", "-gfx-avc444",
                                                        "/codec:hevc:bit-depth:8"]


def test_h264_444_only_when_asked_on_every_system():
    for system in ("linux", "windows", "macos"):
        assert codecs.args(V(h264_chroma=444), system)[3:] == ["/gfx-avc420", "/gfx-avc444"]


def test_each_codec_turns_off_on_its_own():
    assert codecs.args(V(hevc=False, av1=False, h264=False), "linux") == [
        "/gfx-av1:off", "/gfx-av2:profile:high", "/gfx-hevc:off", "-gfx-avc420", "-gfx-avc444"]
    # 8-bit is HEVC's: nothing to say when HEVC is off
    assert "/codec:hevc:bit-depth:8" not in codecs.args(V(hevc=False, hevc_bits=8), "linux")


def test_the_kits_options_are_replaced_in_place():
    line = exec_line(SESMAN_UNIT)
    assert codecs.replace_in(line, V(), "linux").endswith(
        "--shadow /opt/freerdp-host/bin/freerdp-shadow-cli -- /gfx-av1:profile:high /gfx-av2:profile:high "
        "/gfx-hevc:on /gfx-avc420 -gfx-avc444")
    user = exec_line(USER_UNIT).replace("/sec:tls", "/sec:tls /multitransport")
    new = codecs.replace_in(user, V(av2=False), "linux")
    assert "/port:3388 /sec:tls /multitransport /gfx-av1:profile:high /gfx-av2:off /gfx-hevc:on" in new
    # a line that had them in any form (a hand edit, a macOS plist's, 20261201's :i444) has each once, ours
    odd = "x /gfx-av1:profile:low  -gfx-avc444 /gfx-hevc:i444 /codec:hevc:bit-depth:8 /gfx-hevc /sec:tls"
    assert codecs.replace_in(odd, V(), "linux") == (
        "x /gfx-av1:profile:high /gfx-av2:profile:high /gfx-hevc:on /gfx-avc420 -gfx-avc444 /sec:tls")
    # and replacing twice changes nothing more
    assert codecs.replace_in(codecs.replace_in(line, V(), "linux"), V(), "linux") == \
        codecs.replace_in(line, V(), "linux")


# --- the values ------------------------------------------------------------------------------


@pytest.mark.parametrize("codec, text, chroma_bits", [
    ("hevc", "", (0, 0)), ("hevc", "420", (420, 0)), ("hevc", "444", (444, 0)), ("hevc", "8", (0, 8)),
    ("hevc", "10", (0, 10)), ("hevc", "10:420", (420, 10)), ("hevc", "8:444", (444, 8)),
    ("hevc", "default:420", (420, 0)), ("hevc", "8:default", (0, 8)), ("hevc", "default:default", (0, 0)),
    ("hevc", "default", (0, 0)),
    ("av1", "420", (420, 0)), ("av1", "8", (0, 0)), ("av1", "8:444", (444, 0)), ("av2", "default:420", (420, 0)),
    ("h264", "444", (444, 0))])
def test_the_values_a_codec_takes(codec, text, chroma_bits):
    assert codecs.parse(codec, text) == chroma_bits


def test_colour_first_is_refused_with_the_right_order():
    with pytest.raises(Stop, match=r"--enable-hevc=420:10: the bit depth comes first, then the colour: "
                                   r"--enable-hevc=10:420"):
        codecs.parse("hevc", "420:10")


@pytest.mark.parametrize("text", ["422", "12", "12:420", "10:422", "10:420:1", "high", ":"])
@pytest.mark.parametrize("codec, example", [("hevc", "10:420"), ("av1", "8:420"), ("h264", "8:420")])
def test_a_value_no_codec_takes_is_refused_with_the_form(text, codec, example):
    with pytest.raises(Stop) as e:
        codecs.parse(codec, text)
    assert str(e.value) == (f"--enable-{codec}={text}: write <bits>:<colour>, with bits 8 or 10 and colour 420 or "
                            f"444 (either may be left out or written default), for example --enable-{codec}={example}")


@pytest.mark.parametrize("codec, text", [("av1", "10:444"), ("av2", "10")])
def test_av1_and_av2_make_10_bit_by_name_and_their_switch_has_none(codec, text):
    with pytest.raises(Stop) as e:
        codecs.parse(codec, text)
    assert str(e.value) == (f"--enable-{codec} takes no bit depth of 10: {codecs.NAMES[codec]} on this server is "
                            "8-bit, or 10-bit when the app asks for it by name. Leave the bit depth out.")


@pytest.mark.parametrize("codec, text, use", [("h264", "10:420", "--enable-h264=8:420")])
def test_an_8_bit_only_codec_refuses_10_bit_in_the_product_owners_words(codec, text, use):
    name = codecs.NAMES[codec]
    with pytest.raises(Stop) as e:
        codecs.parse(codec, text)
    assert str(e.value) == f"{name} on this server is 8-bit only: use {use}, or leave the bit depth out."


def test_the_bare_switches_put_the_ceiling_back_to_the_default():
    assert codecs.asked({"hevc": "", "av1": False, "av2": None, "h264": "444"}) == {
        "hevc": True, "hevc_chroma": 0, "hevc_bits": 0, "av1": False, "av1_chroma": 0,
        "h264": True, "h264_chroma": 444}
    old = V(hevc_chroma=420, hevc_bits=8, av1_chroma=420)
    assert codecs.merged(old, codecs.asked({"hevc": ""})) == V(av1_chroma=420)


GONE = "--max-chroma and --max-bit-depth are gone: "


@pytest.mark.parametrize("max_chroma, max_bits, system, said", [
    (420, None, "windows", GONE + "use --enable-hevc=420 --enable-av1=420 --enable-av2=420 (H.264 is 4:2:0 already)"),
    (420, None, "linux", GONE + "use --enable-hevc=420 --enable-av1=420 --enable-av2=420 (H.264 is 4:2:0 already)"),
    (None, 8, "macos", GONE + "use --enable-hevc=8"),
    (420, 8, "macos", GONE + "use --enable-hevc=8:420 --enable-av1=420 --enable-av2=420 (H.264 is 4:2:0 already)"),
    (444, 10, "linux", GONE + "each codec has its own switch now, and 4:4:4 and 10-bit are already the most it "
                       "offers, so just leave them out.")])
def test_the_gone_switches_stop_with_the_per_codec_form(max_chroma, max_bits, system, said):
    assert str(codecs.gone_switch(max_chroma, max_bits, system)) == said
    assert codecs.gone_switch(None, None, system) is None


def test_the_choice_keeps_what_was_not_asked_and_never_none():
    old = V(hevc=False, av1_chroma=420)
    assert codecs.merged(old, {"hevc": None, "av1": False}) == V(hevc=False, av1=False, av1_chroma=420)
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


def test_a_record_with_the_gone_switches_turns_into_per_codec_ceilings_once(tmp_path):
    record = rec.new(tmp_path, mode="sesman", port=3388, server_version="1", kit_release="k")
    record.video = {"hevc": True, "av1": True, "av2": False, "h264": True, "max_chroma": 420, "max_bit_depth": 8}
    assert codecs.of(record) == V(av2=False, **LOW, hevc_bits=8)
    assert codecs.migrated_line(record, "windows") == (
        "Your --max-chroma 420 --max-bit-depth 8 is now set per codec: --enable-hevc=8:420 --enable-av1=420 "
        "--enable-av2=420 (H.264 is 4:2:0 already)")
    assert codecs.migrated_line(record, "linux").endswith("--enable-av2=420 (H.264 is 4:2:0 already)")  # VA-API
    codecs.store(record, codecs.of(record))
    assert "max_chroma" not in record.video and codecs.migrated_line(record, "windows") is None
    # every record from 20261130.14 on has both, chosen or not: the defaults say nothing
    record.video = {"hevc": True, "max_chroma": 444, "max_bit_depth": 10}
    assert codecs.of(record) == V() and codecs.migrated_line(record, "linux") is None
    record.video = {"max_chroma": 444, "max_bit_depth": 8}
    assert codecs.migrated_line(record, "macos") == "Your --max-bit-depth 8 is now set per codec: --enable-hevc=8"


def test_doctors_line_says_each_codec_in_words():
    # the product owner's example (codec switches v2)
    assert codecs.summary(V(av2=False), "windows", udp=True) == (
        "Video: HEVC up to 4:4:4, 10-bit; AV1 up to 4:4:4 (8-bit, or 10-bit when the app asks for it by "
        "name); AV2 off; H.264 4:2:0 only "
        "(Windows' encoder makes 4:4:4 blocky); UDP on")
    # the Mac's H.264 4:4:4 was never checked: it says so, it doesn't claim blocky
    assert codecs.summary(V(), "macos").endswith("; H.264 4:2:0 only (4:4:4 not checked on the Mac)")
    assert codecs.summary(V(hevc=False, av1_chroma=420, hevc_bits=8), "linux") == (
        "Video: HEVC off; AV1 up to 4:2:0 (8-bit, or 10-bit when the app asks for it by name); "
        "AV2 up to 4:4:4 (8-bit, or 10-bit when the app asks for it by name)")
    assert codecs.summary(V(h264_chroma=444, hevc_chroma=420, hevc_bits=8), "windows") == (
        "Video: HEVC up to 4:2:0, 8-bit; AV1 up to 4:4:4 (8-bit, or 10-bit when the app asks for it by name); "
        "AV2 up to 4:4:4 (8-bit, or 10-bit when the app asks for it by name); "
        "H.264 up to 4:4:4 (8-bit only)")


# --- the command line ------------------------------------------------------------------------


def test_the_switches_parse_and_pass_through():
    args = cli.parser().parse_args(["install", "--disable-hevc", "--enable-av1=420", "--enable-av2",
                                    "--enable-h264=8:444"])
    assert cli.video_asked(args) == {"hevc": False, "hevc_chroma": 0, "hevc_bits": 0, "av1": True,
                                     "av1_chroma": 420, "av2": True, "av2_chroma": 0, "h264": True,
                                     "h264_chroma": 444}
    inner = cli._inner_parser().parse_args(["install", "--mode", "sesman", *cli.video_inner_args(args)])
    assert cli.video_asked(inner) == cli.video_asked(args)
    assert cli.video_asked(cli.parser().parse_args(["install"])) == {}


@pytest.mark.parametrize("argv, said", [
    (["--max-chroma", "420"], "--max-chroma and --max-bit-depth are gone: use --enable-hevc=420"),
    (["--max-bit-depth", "8"], "--max-chroma and --max-bit-depth are gone: use --enable-hevc=8"),
    (["--enable-av1=10"], "--enable-av1 takes no bit depth of 10: AV1 on this server is 8-bit, or 10-bit when the app"),
    (["--enable-hevc=420:10"], "the bit depth comes first, then the colour: --enable-hevc=10:420"),
    (["--enable-hevc=420:10", "--dry-run"], "the bit depth comes first, then the colour: --enable-hevc=10:420")])
def test_install_stops_before_anything_for_a_value_or_a_gone_switch(argv, said, monkeypatch, capsys):
    monkeypatch.setattr(cli, "run_as_admin", lambda *a: pytest.fail("asked for rights"))
    monkeypatch.setattr(cli, "pick_mode", lambda asked: ("sesman", False, ""))
    assert cli.main(["install", *argv]) == 2
    captured = capsys.readouterr()
    out = captured.out + captured.err
    assert said in out
    assert "the FreeRDP shadow server" not in out  # stopped before it even said what it installs


@pytest.mark.parametrize("argv", [["--udp"], ["--no-udp"], ["--disable-hev"], ["--enable-hevc", "--disable-hevc"],
                                  ["--disable-hevc=420"]])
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
        "-- /gfx-av1:profile:high /gfx-av2:profile:high /gfx-hevc:on /gfx-avc420 -gfx-avc444")
    assert codecs.of(record) == V()

    record = linux.install("sesman", None, box.server, video={"av2": False, "hevc_chroma": 420, "av1_chroma": 420})
    line = exec_line(box.sesman_unit.read_text(encoding="utf-8"))
    assert line.endswith("-- /gfx-av1:profile:low /gfx-av2:off /gfx-hevc:i420 /gfx-avc420 -gfx-avc444")
    assert ("== Video: HEVC up to 4:2:0, 10-bit; AV1 up to 4:2:0 (8-bit, or 10-bit when the app asks for it by "
            "name); AV2 off now"
            in capsys.readouterr().out)

    # an update with no switch keeps them, in the record and the unit
    record = linux.install("sesman", None, box.server)
    assert codecs.of(rec.load(box.tmp / "system")) == V(av2=False, hevc_chroma=420, av1_chroma=420)
    assert exec_line(box.sesman_unit.read_text(encoding="utf-8")) == line
    assert "Video:" not in capsys.readouterr().out


@linux_only
def test_udp_and_codecs_together_in_the_user_unit(box):
    from rdp_kit_server import listen as lis

    box.linux.install("user-unit", None, box.server, listen=lis.Listen("192.0.2.5"), udp=True,
                      video={"hevc_bits": 8})
    assert exec_line(box.unit.read_text(encoding="utf-8")).endswith(
        "/bind-address:192.0.2.5 /port:3388 /multitransport /sec:tls /gfx-av1:profile:high "
        "/gfx-av2:profile:high /gfx-hevc:on /gfx-avc420 -gfx-avc444 /codec:hevc:bit-depth:8")


@linux_only
def test_an_update_turns_the_gone_switches_into_per_codec_ones_once(box, capsys):
    linux = box.linux
    linux.install("sesman", None, box.server)
    record = rec.load(box.tmp / "system")
    record.video = {"hevc": True, "av1": True, "av2": True, "h264": True, "max_chroma": 420, "max_bit_depth": 10}
    record.save()
    capsys.readouterr()
    linux.install("sesman", None, box.server)
    out = capsys.readouterr().out
    assert ("== Your --max-chroma 420 is now set per codec: --enable-hevc=420 --enable-av1=420 "
            "--enable-av2=420 (H.264 is 4:2:0 already)\n") in out  # Linux's H.264: the GPU's 4:2:0
    assert exec_line(box.sesman_unit.read_text(encoding="utf-8")).endswith(
        "-- /gfx-av1:profile:low /gfx-av2:profile:low /gfx-hevc:i420 /gfx-avc420 -gfx-avc444")
    saved = rec.load(box.tmp / "system").video
    assert "max_chroma" not in saved and saved["hevc_chroma"] == 420
    linux.install("sesman", None, box.server)
    assert "set per codec" not in capsys.readouterr().out  # once


@pytest.mark.parametrize("platform, flag, said", [
    ("linux", "--disable-h264", codecs.H264_NONE_HERE), ("linux", "--enable-h264", codecs.H264_NONE_HERE),
    # a GPU that encodes H.264 (VA-API, kit 20261205.3): the switches count, as on Windows
    ("linux+gpu", "--disable-h264", f"--disable-h264: {codecs.H264_OFF}"), ("linux+gpu", "--enable-h264", None),
    ("linux+gpu", "--enable-h264=444", None),
    ("win32", "--disable-h264", f"--disable-h264: {codecs.H264_OFF}"), ("darwin", "--enable-h264", None),
    ("win32", "--enable-h264=444", f"--enable-h264=444: {codecs.H264_444['windows']}"),
    ("darwin", "--enable-h264=444", "--enable-h264=444: H.264 4:4:4 from the Mac's encoder has not been checked yet "
                                    "(on Windows it comes out blocky); 4:2:0 is the default for that reason.")])
def test_what_install_says_about_h264(platform, flag, said, monkeypatch, capsys, tmp_path):
    from rdp_kit_server import bundle

    server = tmp_path / "server"
    server.mkdir()
    (server / "MANIFEST").write_text("FreeRDP's shadow server 20261201.1\n", encoding="utf-8")
    monkeypatch.setattr(bundle, "SERVER", server)
    gpu = platform.endswith("+gpu")
    monkeypatch.setattr(cli.sys, "platform", platform.removesuffix("+gpu"))
    monkeypatch.setattr(settings, "h264_on_gpu", lambda path: gpu)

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
