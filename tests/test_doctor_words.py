"""Item 9: doctor says the server's start line in words (the product owner's words,
rdp-product-plan drafts/item9-doctor-words.v1.md). Boss Cong pasted the line Windows' Services showed
and couldn't read it (`-gfx-avc444` with a minus): doctor and status now say it, `doctor --raw` gives
it as it is, an option doctor doesn't know is listed as is; the installed and running lines use
status's words; the encoder line names every codec."""

from __future__ import annotations

import subprocess
import types

import pytest
from test_no_op import up  # noqa: F401 - the fixture
from test_status_restart import linux_cli  # noqa: F401 - the fixture
from test_udp import box, linux_only  # noqa: F401 - the fixture

from rdp_kit_server import cli, settings, windows
from rdp_kit_server.checks import FIX, OK, WARN

TX = [r"C:\Program Files\rdp-kit-server\server\freerdp-shadow-service.exe", "run", "--log", r"C:\ProgramData\l", "--",
      "/bind-address:0.0.0.0", "/port:3388", "/gfx-av1:profile:high", "/gfx-av2:profile:high", "/gfx-hevc:i444",
      "/gfx-avc420", "-gfx-avc444", "/multitransport"]


def test_his_windows_line_in_the_product_owners_words():
    assert settings.line(TX) == ("settings: listens on every network address, port 3388 (TCP and UDP); video: AV1 "
                                 "(high profile), AV2 (high profile), HEVC up to 4:4:4, H.264 4:2:0; H.264 4:4:4: off")


@pytest.mark.parametrize("argv, said", [
    ("/opt/freerdp-host/bin/freerdp-shadow-sesman --bind 127.0.0.1 --port 3388 --headless-group freerdp-headless "
     "--shadow /opt/freerdp-host/bin/freerdp-shadow-cli -- /gfx-av1:profile:low /gfx-av2:off /gfx-hevc:on "
     "/gfx-avc420 -gfx-avc444",
     "settings: listens on this computer only (127.0.0.1), port 3388; video: AV1, HEVC up to 4:4:4, H.264 4:2:0; "
     "AV2: off; H.264 4:4:4: off"),
    ("/opt/freerdp-host/bin/freerdp-shadow-sesman --udp --tcp-congestion bbr --bind 192.0.2.5 --port 4000 -- "
     "/gfx-hevc:i420 /codec:hevc:bit-depth:8 -gfx-avc420 -gfx-avc444",
     "settings: listens on 192.0.2.5, port 4000 (TCP and UDP); video: HEVC 4:2:0 only (8-bit only); H.264: off"),
    ("/opt/freerdp-host/bin/freerdp-shadow-sesman --socket /run/freerdp-sesman/sesman.sock --socket-group g -- "
     "/gfx-av1",
     "settings: listens on the socket /run/freerdp-sesman/sesman.sock (this computer only); video: AV1"),
    ("%h/.local/opt/freerdp-host/bin/freerdp-shadow-cli /bind-address:::1 /port:3388 /multitransport /sec:tls "
     "-multitransport /gfx-av1 /gfx-hevc:off",
     "settings: listens on this computer only (::1), port 3388; video: AV1; HEVC: off; " + settings.TLS_ONLY),
    ("/Applications/FreeRDP-Shadow.app/Contents/MacOS/freerdp-shadow-cli /bind-address:127.0.0.1 /port:3388 /sec:tls "
     "/gfx-av1 /gfx-av2 -gfx-avc444 /gfx-hevc:i420",  # the kit's daemon plist (rdp-release-kit build/macos)
     "settings: listens on this computer only (127.0.0.1), port 3388; video: AV1, AV2, HEVC 4:2:0 only; "
     "H.264 4:4:4: off; " + settings.TLS_ONLY),
    ("x/freerdp-shadow-cli /port:3388 /sec:tls -auth /gfx-av2:profile:high /foo:bar",  # a hand edit
     "settings: listens on every network address, port 3388; video: AV2 (high profile); " + settings.NO_LOGIN +
     "; other options: /foo:bar"),
])
def test_each_form_the_kit_and_install_write(argv, said):
    """The session manager's own options before "--"; the last /multitransport counts; no
    /bind-address is every address (shadow_server.c); an option doctor doesn't know is listed."""
    assert settings.line(argv.split()) == said


@pytest.mark.parametrize("line, said", [
    ("[INFO] AV1 encoder: Media Foundation 0 NVIDIA AV1 Encoder MFT (hardware, 6000 kbit/s), libaom as fallback",
     "video encoders: HEVC in software, AV1 on NVIDIA AV1 Encoder MFT (hardware), AV2 in software"),
    ("AV1 encoder: VA-API 1 Intel iHD (hardware, qindex 128 for cq-level 32), libaom as fallback",
     "video encoders: HEVC in software, AV1 on Intel iHD (hardware), AV2 in software"),
    ("AV1 encoder: libaom (software; no hardware encoder)",
     "video encoders: HEVC in software, AV1 in software, AV2 in software"),
    ("AV1 encoder: something new", None)])
def test_the_servers_log_line_in_the_same_words(line, said):
    """av1.c's three log forms; anything else isn't guessed at."""
    assert settings.from_log(line) == said


def test_windows_encoder_line_from_the_log_or_where_to_read_it(monkeypatch, tmp_path):
    monkeypatch.setattr(windows, "logs_dir", lambda: tmp_path)
    log = tmp_path / "shadow-1.log"
    log.write_text("x\n[INFO] AV1 encoder: libaom (software; no device)\n", encoding="utf-8")
    assert windows._encoder().text == "video encoders: HEVC in software, AV1 in software, AV2 in software"
    log.write_text("AV1 encoder: a form not seen before\n", encoding="utf-8")
    assert windows._encoder().text == f"video encoders: see the server's log, {log}"  # never the raw text alone


def test_codec_list_names_the_av1_hardware():
    assert settings.codec_list_name("0 Media Foundation NVIDIA AV1 Encoder MFT (AV1 4:2:0 encode)\n") == \
        "Media Foundation NVIDIA AV1 Encoder MFT (AV1 4:2:0 encode)"
    assert settings.codec_list_name("no hardware video encoder\n") is None
    assert settings.codec_list_name("") is None


HEVC_LINE = "0 VA-API Intel iHD driver for Intel(R) Gen Graphics - 26.2.4 () (/dev/dri/renderD128) (HEVC 4:2:0 encode)"


def test_codec_list_never_takes_an_hevc_line_for_av1():
    """FreeRDP release-20261203.11 lists the HEVC 4:2:0 encoders after the AV1 ones: a GPU with
    HEVC and no AV1 (Intel's before Arc, the NUC's HD 500) lists only HEVC."""
    assert settings.codec_list_name(HEVC_LINE + "\n") is None
    both = "0 VA-API Intel iHD driver (/dev/dri/renderD128) (AV1 4:2:0 encode)\n" + HEVC_LINE + "\n"
    assert settings.codec_list_name(both) == "VA-API Intel iHD driver (/dev/dri/renderD128) (AV1 4:2:0 encode)"
    assert settings.codec_list_hevc(both) == \
        "VA-API Intel iHD driver for Intel(R) Gen Graphics - 26.2.4 () (/dev/dri/renderD128)"
    assert settings.codec_list_hevc("0 Media Foundation NVIDIA AV1 Encoder MFT (AV1 4:2:0 encode)\n") is None
    assert settings.codec_list_hevc("no hardware video encoder\n") is None


@linux_only
@pytest.mark.parametrize("listed, said", [
    (HEVC_LINE, "video encoders: HEVC 4:2:0 on VA-API Intel iHD driver for Intel(R) Gen Graphics - 26.2.4 () "
                "(/dev/dri/renderD128) (hardware), HEVC 4:4:4 and 10-bit in software, AV1 in software, "
                "AV2 in software"),
    ("no hardware video encoder", "video encoders: HEVC in software, AV1 in software, AV2 in software")])
def test_linux_doctor_names_hevc_on_the_gpu(listed, said, monkeypatch, tmp_path):
    from rdp_kit_server import linux

    cli = tmp_path / "freerdp-shadow-cli"
    cli.write_text("", encoding="utf-8")
    listing = subprocess.CompletedProcess([], 0, listed + "\n", "")
    monkeypatch.setattr(linux, "run", lambda cmd, **k: listing)
    assert linux._encoder(cli).text == said


@pytest.mark.parametrize("state, start, status, text, fix", [
    ("running", "AUTO_START", OK, "the server is running as a Windows service, and starts with Windows", ""),
    ("running", "DEMAND_START", WARN, "the server is running, but won't start with Windows",
     "uvx rdp-kit-server install"),
    ("stopped", "AUTO_START", FIX, "the server is stopped", "uvx rdp-kit-server restart   (why it stopped: ")])
def test_windows_running_line_in_words(state, start, status, text, fix, monkeypatch, tmp_path):
    monkeypatch.setattr(windows, "logs_dir", lambda: tmp_path)
    c = windows.running_check(state, start)
    assert (c.status, c.text) == (status, text) and c.fix.startswith(fix) and "FreeRDPShadow" not in c.text


def test_windows_start_type_from_sc_qc():
    qc = ("SERVICE_NAME: FreeRDPShadow\n        TYPE               : 10  WIN32_OWN_PROCESS\n"
          "        START_TYPE         : 2   AUTO_START\n")
    assert windows.start_type(qc) == "AUTO_START" and windows.start_type("") == ""


@linux_only
@pytest.mark.parametrize("mode, active, enabled, status, text, fix", [
    ("sesman", "active", "enabled", OK, "the server is running under the session manager, and starts with the "
                                        "computer", ""),
    ("sesman", "active", "disabled", WARN, "the server is running, but won't start with the computer",
     "uvx rdp-kit-server install"),
    ("user-unit", "active", "enabled", OK, "the server is running for your own desktop, and starts when you sign in",
     ""),
    ("user-unit", "active", "disabled", WARN, "the server is running, but won't start when you sign in",
     "uvx rdp-kit-server install"),
    ("sesman", "inactive", "enabled", FIX, "the server is stopped",
     "uvx rdp-kit-server restart   (why it stopped: sudo journalctl -u freerdp-shadow-sesman -n 50)"),
    ("user-unit", "failed", "enabled", FIX, "the server is stopped",
     "uvx rdp-kit-server restart   (why it stopped: journalctl --user -u freerdp-shadow -n 50)")])
def test_linux_running_line_in_words(mode, active, enabled, status, text, fix):
    from rdp_kit_server import linux
    from rdp_kit_server import record as rec

    c = linux.running_check(rec.Record(mode=mode, port=3388, server_version="1", kit_release="k"), active, enabled)
    assert (c.status, c.text, c.fix) == (status, text, fix)


@linux_only
def test_linux_reads_the_line_systemd_starts(linux_cli, monkeypatch):  # noqa: F811
    """systemd's own ExecStart= (a drop-in's included) first; the unit file's when it can't say."""
    u = linux_cli
    u.linux.install("sesman", None, u.server, for_user="alice")
    from rdp_kit_server import record as rec

    record = rec.load(u.tmp / "system")
    raw, argv = u.linux.start_line(record)  # the fake systemctl says nothing: the unit file
    assert raw.startswith("/opt/freerdp-host/bin/freerdp-shadow-sesman ") and argv[0].endswith("freerdp-shadow-sesman")
    shown = ("{ path=/x/freerdp-shadow-sesman ; argv[]=/x/freerdp-shadow-sesman --bind 127.0.0.1 --port 3390 -- "
             "/gfx-av1 ; ignore_errors=no ; start_time=[n/a] }\n")
    monkeypatch.setattr(u.linux, "run", lambda cmd, **k: subprocess.CompletedProcess(
        cmd, 0, shown if "show" in cmd else "", ""))
    raw, argv = u.linux.start_line(record)
    assert raw == "/x/freerdp-shadow-sesman --bind 127.0.0.1 --port 3390 -- /gfx-av1" and "3390" in argv


@linux_only
def test_doctor_says_the_line_in_words_and_raw_gives_it_as_it_is(linux_cli, monkeypatch, capsys):  # noqa: F811
    u = linux_cli
    u.linux.install("sesman", None, u.server, for_user="alice")
    monkeypatch.setattr(cli.bundle, "bundled", lambda: u.server)
    checks = {c.id: c for c in cli.doctor_checks()[0]}
    assert checks["installed"].text.startswith("installed: FreeRDP 20261130.6 (kit k7), under the session manager, "
                                               "by rdp-kit-server ")
    assert checks["settings"].text.startswith("settings: listens on this computer only (127.0.0.1), port 3388; video: ")
    assert checks["settings"].note == "the exact start line: uvx rdp-kit-server doctor --raw"
    capsys.readouterr()
    assert cli.main(["doctor", "--raw"]) == 0
    raw = capsys.readouterr().out.strip()
    assert raw.startswith("/opt/freerdp-host/bin/freerdp-shadow-sesman ") and " -- " in raw
    cli.main(["doctor"])
    out = capsys.readouterr().out
    assert "\n        the exact start line: uvx rdp-kit-server doctor --raw\n" in out
    cli.main(["status"])
    assert "\nsettings: listens on this computer only (127.0.0.1), port 3388; video: " in capsys.readouterr().out


def test_doctor_raw_with_nothing_installed(monkeypatch, capsys):
    monkeypatch.setattr(cli.rec, "find", lambda: [])
    assert cli.main(["doctor", "--raw"]) == 2
    assert "hasn't installed a server here" in capsys.readouterr().out


def test_the_words_the_product_owner_gave_for_safety():
    assert settings.TLS_ONLY == ("security: TLS; the password is checked against this computer's own accounts once "
                                 "the encrypted connection is set up, before the screen is shown")
    assert settings.NO_LOGIN == ("login: off (anyone who reaches the port sees the screen; keep it on 127.0.0.1 and "
                                 "come in over SSH)")


@pytest.mark.parametrize("argv, risky", [
    ("x/freerdp-shadow-cli /port:3388 -auth", True),  # no /bind-address: every address
    ("x/freerdp-shadow-cli /bind-address:192.0.2.5 /port:3388 -auth", True),
    ("x/freerdp-shadow-cli /bind-address:127.0.0.1 /port:3388 -auth", False),
    ("x/freerdp-shadow-cli /bind-address:192.0.2.5 /port:3388 /sec:tls", False)])
def test_no_login_where_other_computers_reach_it_is_warned(argv, risky):
    assert settings.open_without_login(settings.parse(argv.split())) is risky


def test_linux_says_its_missing_h264_encoder():
    """Linux's only H.264 encoder is the GPU's (VA-API, kit 20261205.3): said missing only when the
    server said so (h264_here False), never on a GPU that encodes it, nothing when not asked."""
    argv = "x/freerdp-shadow-cli /bind-address:127.0.0.1 /port:3388 /gfx-av1 /gfx-avc420 -gfx-avc444".split()
    assert settings.line(argv, "linux", h264_here=False) == (
        "settings: listens on this computer only (127.0.0.1), port 3388; video: AV1, H.264 4:2:0 (but this server "
        "has no H.264 encoder: a client that offers only H.264 is refused); H.264 4:4:4: off")
    for here in (True, None):
        assert settings.line(argv, "linux", h264_here=here) == (
            "settings: listens on this computer only (127.0.0.1), port 3388; video: AV1, H.264 4:2:0; H.264 4:4:4: off")
    assert "no H.264 encoder" not in settings.line(argv, "windows", h264_here=False)


# kit 20261205.3 (FreeRDP 20261205.2), /encode-floor's lines word for word, log prefixes cut: no libva
# (a container), /dev/dri/renderD128 not ours (the NUC, a user outside render), no render node (a box
# without one), a driver that takes nothing (the NUC, LIBVA_DRIVER_NAME=nosuchdriver), the NUC's GPU
FLOOR_HEAD = "[av1_vaapi_enc_start]: AV1 encoder: libaom (software; no GPU with a VA-API AV1 encoder takes it)\n"
SW_H264 = "libavcodec (no software h264 encoder in this FFmpeg (h264_vaapi needs its GPU))"


def floor_text(why: str, h264_why: str | None = None) -> str:
    h264_why = h264_why or why
    return (FLOOR_HEAD + f"[vaapi_declined]: HEVC 4:2:0 encoder: VA-API not used ({why}), the next encoder takes it\n"
            f"[h264_encoder_order_log]: HEVC 4:2:0 8-bit encoder order: Kvazaar; passed: VA-API ({why})\n"
            "[libavcodec_init_ex]: av_hwdevice_ctx_create((null)) failed\n"
            "[h264_encoder_order_log]: H.264 encoder order: no encoder takes it; passed: VA-API (FFmpeg) "
            f"({h264_why}), {SW_H264}\n")


GPU_FLOOR = (FLOOR_HEAD + "[h264_encoder_order_log]: HEVC 4:2:0 8-bit encoder order: VA-API\n"
             "[h264_encoder_order_log]: HEVC 4:2:0 10-bit encoder order: Kvazaar; passed: VA-API (4:2:0 8-bit only)\n"
             "[h264_encoder_order_log]: H.264 encoder order: VA-API (FFmpeg)\n"
             "[h264_encoder_order_log]: H.264 encoder order: no encoder takes it; passed: VA-API (FFmpeg) (hardware "
             f"not asked for this stream), {SW_H264}\n"
             "[floor_measure_form]: quality floor: H.264 4:2:0: VA-API (FFmpeg) 31.51 dB, 5.60 ms/picture, 838 kbit/s; "
             "no software reference (no H.264 encoder in this build): used as it is\n")
DENIED = "/dev/dri/renderD128: Permission denied (is the user in the group render?)"
NO_DRIVER = "no GPU with a VA-API {} encoder (1 render node, vainfo shows what each driver can)"


@pytest.mark.parametrize("text, said", [
    (floor_text("no libva.so.2 / libva-drm.so.2"), [
        "H.264 on the graphics card needs the VA-API library, which this computer doesn't have, so this server "
        "doesn't offer H.264. Install it: `sudo apt install libva2 libva-drm2` (Fedora: `sudo dnf install libva`), "
        "then restart the server.",
        "HEVC on the graphics card needs the VA-API library, which this computer doesn't have, so HEVC is encoded "
        "in software. Install it: `sudo apt install libva2 libva-drm2` (Fedora: `sudo dnf install libva`), then "
        "restart the server."]),
    (floor_text(DENIED), [
        "The server can't open the graphics card (/dev/dri/renderD128: Permission denied), so this server doesn't "
        "offer H.264. Add the user to the render group: `sudo usermod -aG render alice`, then sign out and in again.",
        "The server can't open the graphics card (/dev/dri/renderD128: Permission denied), so HEVC is encoded in "
        "software. Add the user to the render group: `sudo usermod -aG render alice`, then sign out and in again."]),
    (floor_text("no GPU render node (/dev/dri/renderD*)"), [
        "No graphics card was found that programs can use (nothing in /dev/dri/renderD*), so this server doesn't "
        "offer H.264. On a virtual machine this is expected.",
        "No graphics card was found that programs can use (nothing in /dev/dri/renderD*), so HEVC is encoded in "
        "software. On a virtual machine this is expected."]),
    (floor_text(NO_DRIVER.format("HEVC Main"), NO_DRIVER.format("H.264")), [
        "This graphics card can't encode H.264 (its VA-API driver has no H.264 encoder: 1 render node, vainfo "
        "shows what each driver can), so this server doesn't offer H.264.",
        "This graphics card can't encode HEVC (its VA-API driver has no HEVC encoder: 1 render node, vainfo shows "
        "what each driver can), so HEVC is encoded in software."]),
    (GPU_FLOOR, []),  # both on the GPU: nothing to say
    ("", [])])  # an older server, or none: nothing said
def test_doctor_says_why_the_gpu_takes_no_h264_or_hevc(text, said):
    """The product owner's words (h264-vaapi-words v1, 1): one line for each codec the GPU didn't take,
    H.264's first, from the server's own reason."""
    assert settings.gpu_hints(text, "alice").splitlines() == said


def test_the_gpu_reasons_word_for_word():
    assert settings.gpu_reasons(GPU_FLOOR) == {"H.264": None, "HEVC": None}
    assert settings.gpu_reasons(floor_text(DENIED)) == {"H.264": DENIED, "HEVC": DENIED}
    # another errno: the reason, and no group to join
    assert settings.gpu_hint("H.264", "/dev/dri/renderD129: No such device or address") == (
        "The server can't open the graphics card (/dev/dri/renderD129: No such device or address), so this server "
        "doesn't offer H.264.")
    assert settings.gpu_hint("HEVC", "something new") == (
        "HEVC isn't encoded on the graphics card (something new), so HEVC is encoded in software.")
    assert "`sudo usermod -aG render $USER`" in settings.gpu_hint("H.264", DENIED)  # no name known


def test_encode_floor_runs_in_a_throwaway_home(monkeypatch, tmp_path):
    """/encode-floor writes encode-floor.txt into its config folder: never the user's own."""
    seen = {}

    def fake(cmd, **k):
        seen.update(cmd=cmd, env=k["env"])
        return subprocess.CompletedProcess(cmd, 47, GPU_FLOOR, "")

    monkeypatch.setattr(settings, "run", fake)
    assert settings.encode_floor(tmp_path / "none") == ""  # no server: not asked
    assert seen == {}
    cli = tmp_path / "freerdp-shadow-cli"
    cli.write_text("", encoding="utf-8")
    assert settings.h264_on_gpu(cli) is True
    assert seen["cmd"] == [str(cli), "/encode-floor"]
    home = seen["env"]["HOME"]
    assert seen["env"]["XDG_CONFIG_HOME"].startswith(home) and not __import__("os").path.exists(home)  # gone after


@linux_only
def test_linux_doctor_puts_the_reasons_under_the_encoder_line(monkeypatch, tmp_path):
    from rdp_kit_server import linux

    cli_path = tmp_path / "freerdp-shadow-cli"
    cli_path.write_text("", encoding="utf-8")
    monkeypatch.setattr(linux, "run", lambda cmd, **k: subprocess.CompletedProcess(
        cmd, 47, "no hardware video encoder\n", ""))
    monkeypatch.setattr(settings, "run", lambda cmd, **k: subprocess.CompletedProcess(
        cmd, 47, floor_text("no GPU render node (/dev/dri/renderD*)"), ""))
    check = linux._encoder(cli_path, "alice")
    assert check.text == "video encoders: HEVC in software, AV1 in software, AV2 in software"
    assert check.note.splitlines()[0].endswith("so this server doesn't offer H.264. On a virtual machine this is "
                                               "expected.")
    assert linux.h264_here(types.SimpleNamespace(mode="sesman")) is not True  # its own folder, not this one


# TX (RTX 5070 Laptop + AMD 610M), rdp-kit-server 20261204.3: its /codec-list and its log, word for word
TX_CODEC_LIST = """0 Media Foundation NVIDIA AV1 Encoder MFT (AV1 4:2:0 encode)
0 D3D12VA NVIDIA GeForce RTX 5070 Laptop GPU (HEVC 4:2:0 encode)
1 Media Foundation AMDh265Encoder (HEVC 4:2:0 encode)
2 Media Foundation AMDh265Encoder (HEVC 4:2:0 encode)
3 Media Foundation NVIDIA HEVC Encoder MFT (HEVC 4:2:0 encode)
"""
TX_LOG = ("[23:27:05:282] [41448:00004dc0] [INFO][com.freerdp.codec] - [d3d12va_compress]: HEVC 4:2:0 encoder: "
          "D3D12VA NVIDIA GeForce RTX 5070 Laptop GPU (hardware)\n"
          "[23:27:05:504] [41448:00004dc0] [INFO][com.freerdp.codec] - [d3d12va_compress]: HEVC 4:4:4 encoder: "
          "D3D12VA NVIDIA GeForce RTX 5070 Laptop GPU (hardware)\n")
TX_GPU = "D3D12VA NVIDIA GeForce RTX 5070 Laptop GPU"


def _windows_server(monkeypatch, tmp_path, listed):
    """A Windows server folder whose freerdp-shadow-cli.exe /codec-list prints `listed`."""
    server = tmp_path / "server"
    server.mkdir()
    (server / "freerdp-shadow-cli.exe").write_bytes(b"")
    logs = tmp_path / "logs"
    logs.mkdir()
    monkeypatch.setattr(windows, "server_dir", lambda: server)
    monkeypatch.setattr(windows, "logs_dir", lambda: logs)
    monkeypatch.setattr(windows, "run", lambda *a, **k: types.SimpleNamespace(stdout=listed, stderr=""))
    return logs


def test_windows_doctor_names_hevc_on_the_gpu_from_codec_list(monkeypatch, tmp_path):
    """The PO's finding on 20261204.3: TX encodes HEVC on D3D12VA, the doctor said 'HEVC in software'."""
    _windows_server(monkeypatch, tmp_path, TX_CODEC_LIST)
    assert windows._encoder().text == (
        f"video encoders: HEVC 4:2:0 on {TX_GPU} (hardware), HEVC 4:4:4 8-bit on it where the driver can "
        "(the server's log says after the first session), HEVC 10-bit in software, "
        "AV1 on Media Foundation NVIDIA AV1 Encoder MFT (AV1 4:2:0 encode) (hardware), AV2 in software")


def test_windows_doctor_names_hevc_444_on_the_gpu_only_from_the_log(monkeypatch, tmp_path):
    logs = _windows_server(monkeypatch, tmp_path, TX_CODEC_LIST)
    (logs / "shadow-1-20261204-232703.log").write_text(TX_LOG, encoding="utf-8")
    assert windows._encoder().text.startswith(
        f"video encoders: HEVC 4:2:0 and 4:4:4 8-bit on {TX_GPU} (hardware), HEVC 10-bit in software, AV1 on ")


def test_windows_doctor_keeps_hevc_words_beside_the_av1_log_line(monkeypatch, tmp_path):
    logs = _windows_server(monkeypatch, tmp_path, TX_CODEC_LIST)
    (logs / "shadow-1.log").write_text(
        TX_LOG + "[INFO] AV1 encoder: Media Foundation 0 NVIDIA AV1 Encoder MFT (hardware, 6000 kbit/s)\n",
        encoding="utf-8")
    assert windows._encoder().text == (
        f"video encoders: HEVC 4:2:0 and 4:4:4 8-bit on {TX_GPU} (hardware), HEVC 10-bit in software, "
        "AV1 on NVIDIA AV1 Encoder MFT (hardware), AV2 in software")


@pytest.mark.parametrize("name, name444, said", [
    (None, None, "in software"),
    ("GPU A", None, "4:2:0 on GPU A (hardware), HEVC 4:4:4 and 10-bit in software"),
    ("GPU A", "GPU A", "4:2:0 and 4:4:4 8-bit on GPU A (hardware), HEVC 10-bit in software"),
    ("GPU A", "GPU B", "4:2:0 on GPU A (hardware), HEVC 4:4:4 8-bit on GPU B (hardware), HEVC 10-bit in software"),
    (None, "GPU B", "4:4:4 8-bit on GPU B (hardware), HEVC 4:2:0 and 10-bit in software")])
def test_hevc_words_never_claim_the_gpu_without_a_source(name, name444, said):
    assert settings.hevc_words(name, name444) == said


def test_windows_doctor_on_a_media_foundation_only_gpu_says_4_4_4_in_software(monkeypatch, tmp_path):
    """A GPU without D3D12 Video Encode (TX's AMD 610M alone) has no 4:4:4 path: no 'where the driver can'."""
    _windows_server(monkeypatch, tmp_path, "1 Media Foundation AMDh265Encoder (HEVC 4:2:0 encode)\n")
    assert windows._encoder().text == ("video encoders: HEVC 4:2:0 on Media Foundation AMDh265Encoder (hardware), "
                                       "HEVC 4:4:4 and 10-bit in software, AV1 in software, AV2 in software")


def test_log_hevc_444_reads_only_a_hardware_line():
    assert settings.log_hevc_444(TX_LOG) == TX_GPU
    assert settings.log_hevc_444("HEVC 4:4:4 encoder: Kvazaar (software)\n") is None
    assert settings.log_hevc_444("") is None
