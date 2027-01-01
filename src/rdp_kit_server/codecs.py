"""Which video codecs the server offers, and each one's ceiling for colour and bit depth.

install --enable-<codec>[=<bits>:<chroma>] and --disable-<codec>, codec = hevc, av1, av2, h264
(the product owner's drafts/codec-switch-values.v2, the owner's go 2026-12-02). Level 2 of his
codec model: the server's config bounds what a client may ask for; what is still open is the
server's own choice at run time. The value is a ceiling ("up to"), not an exact form: bits first,
then colour (`=10:420`); one part alone is never ambiguous (`=420` is a colour, `=8` a bit depth);
`default` (or leaving a part out) is the kit's choice for this system. Each choice is recorded,
so an update without the switch keeps it. --max-chroma and --max-bit-depth (20261201) are gone:
given, install stops with the per-codec form; a record that has them is turned into per-codec
ceilings once (of()).

What the shadow server does with its options (FreeRDP release-20261202.9, shadow_server.c):
- /gfx-hevc:on is plain /gfx-hevc: HEVC with 4:4:4 where the server can (its choice: hardware
  first, said in its log); :i444 names 4:4:4 (the server refuses to start without a 4:4:4
  encoder: never written here, a ceiling is not a demand); :i420; :off.
- /gfx-av1 and /gfx-av2: :profile:high (4:4:4), :profile:low (4:2:0) or :off; 8-bit, and
  10-bit for a client that asks for it by name (/gfx:AV1:i444:10).
- /gfx-avc420 and /gfx-avc444 (shadow.c): -gfx-avc444 keeps H.264 at 4:2:0; 8-bit only.
- /codec:hevc:bit-depth:8 sends 8-bit HEVC to every client; /codec goes over the server's
  FREERDP_SHADOW_CODEC key by key, so the rest of an administrator's encoder settings stay.
- A repeated option takes the later value only when that one carries a value (WinPR's
  cmdline.c), so every option here carries one (hence /gfx-hevc:on, not a bare /gfx-hevc): the
  macOS daemon's arguments come after the kit's own, and must win over them.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from rdp_kit_server import TOOL
from rdp_kit_server.util import Stop

CODECS = ("hevc", "av1", "av2", "h264")
NAMES = {"hevc": "HEVC", "av1": "AV1", "av2": "AV2", "h264": "H.264"}
CHROMAS = (444, 420)
BIT_DEPTHS = (10, 8)
# the codecs that have a bit depth to choose
DEEP = ("hevc",)
# 8-bit, and 10-bit only for a client that asks for it by name: no switch of the server's (av1.c, av2.c)
BY_NAME = ("av1", "av2")
BY_NAME_BITS = "8-bit, or 10-bit when the app asks for it by name"

NONE_LEFT = "at least one of HEVC, AV1, AV2, H.264 stays enabled"
# the product owner's words (codec switches v2): what --disable-h264 costs
H264_OFF = ("Windows' own Remote Desktop and other standard clients use H.264; without it they get "
            "slower codecs.")
# the product owner's words (h264-vaapi-words v1, 2): Linux, instead of that warning, when the bundled
# server can't do H.264 here (its only H.264 encoder is the GPU's, VA-API)
H264_NONE_HERE = (f"This Linux server sends H.264 only from a graphics card that can encode it (VA-API), and this one "
                  f"can't (see `{TOOL} doctor`), so --enable-h264 and --disable-h264 change nothing here.")
# the product owner's words (codec-switch-words v1, 3w and 3m): H.264 4:4:4 asked for on Windows or
# macOS; only Windows' was measured blocky, the Mac's was never checked
H264_444 = {"windows": "Windows' H.264 encoder makes 4:4:4 blocky (FreeRDP's 4:4:4 needs an encoder that looks two "
                       "pictures back); 4:2:0 is the default for that reason.",
            "macos": "H.264 4:4:4 from the Mac's encoder has not been checked yet (on Windows it comes out blocky); "
                     "4:2:0 is the default for that reason."}
# doctor's piece for H.264 left at its default there (codec-switch-words v1, 4)
H264_DEFAULT = {"windows": "H.264 4:2:0 only (Windows' encoder makes 4:4:4 blocky)",
                "macos": "H.264 4:2:0 only (4:4:4 not checked on the Mac)"}
H264_ALREADY = " (H.264 is 4:2:0 already)"  # every system: Linux's H.264 is the GPU's 4:2:0 (VA-API)

# a codec option in a server command line, in any form the kit's units and plists have it
OPTION = re.compile(r"(?<!\S)[/+-]gfx-(?:av1|av2|hevc|avc420|avc444)(?::\S*)?(?!\S)"
                    r"|(?<!\S)/codec:hevc:bit-depth:\S*(?!\S)")


@dataclass
class Video:
    """On or off per codec, and per codec its ceiling: 0 is the default (the kit's choice for the
    system: default_chroma, 10-bit HEVC)."""
    hevc: bool = True
    av1: bool = True
    av2: bool = True
    h264: bool = True
    hevc_chroma: int = 0
    hevc_bits: int = 0
    av1_chroma: int = 0
    av2_chroma: int = 0
    h264_chroma: int = 0

    def enabled(self) -> list[str]:
        return [c for c in CODECS if getattr(self, c)]


def default_chroma(codec: str, system: str) -> int:
    """The kit's choice: the most the build can do, except H.264, which stays 4:2:0 on every system:
    on Windows and macOS their encoders make 4:4:4 blocky (the kit's CHANGELOG, 2026-11-01); on Linux
    the host's H.264 is the GPU's 4:2:0 encoder (VA-API), and 4:4:4 waits for its own decision with
    numbers (product plan, 2026-12-05). --enable-h264=444 still asks for it."""
    return 420 if codec == "h264" else 444


def chroma(video: Video, codec: str, system: str) -> int:
    return getattr(video, f"{codec}_chroma") or default_chroma(codec, system)


def bits(video: Video, codec: str) -> int:
    return (video.hevc_bits or 10) if codec in DEEP else 8


def of(record) -> Video:
    """The choice an install recorded; the defaults for a record from before the switches. A record
    from 20261201 to this one has max_chroma / max_bit_depth: turned into per-codec ceilings (420:
    every codec 4:2:0; 8: HEVC 8-bit), and store() writes them back the new way."""
    saved = dict(getattr(record, "video", None) or {})
    if saved.pop("max_chroma", 444) == 420:
        for c in CODECS:
            saved.setdefault(f"{c}_chroma", 420)
    if saved.pop("max_bit_depth", 10) == 8:
        saved.setdefault("hevc_bits", 8)
    return Video(**{k: v for k, v in saved.items() if k in Video.__dataclass_fields__})


def migrated_line(record, system: str) -> str | None:
    """Said once, by the update that turns a record's old switches into per-codec ones (the product
    owner's words, codec-switch-words v1, 8)."""
    saved = getattr(record, "video", None) or {}
    chosen = {k: saved[k] for k, default in (("max_chroma", 444), ("max_bit_depth", 10))
              if saved.get(k, default) != default}  # 20261130.14 on recorded both, chosen or not
    if not chosen:
        return None
    old = " ".join(f"--{k.replace('_', '-')} {v}" for k, v in chosen.items())
    now = per_codec(chosen.get("max_chroma"), chosen.get("max_bit_depth"), system)
    return f"Your {old} is now set per codec: {now}"


def store(record, video: Video) -> None:
    record.video = asdict(video)


# --- the switches' values ------------------------------------------------------------------

def form_error(codec: str, text: str) -> Stop:
    """The product owner's words (codec-switch-words v1, 6), the example following the codec."""
    example = "10:420" if codec in DEEP else "8:420"
    return Stop(f"--enable-{codec}={text}: write <bits>:<colour>, with bits 8 or 10 and colour 420 or 444 "
                f"(either may be left out or written default), for example --enable-{codec}={example}")


def parse(codec: str, text: str) -> tuple[int, int]:
    """--enable-<codec>'s value as (chroma, bits), 0 for the default; Stop with the form that works.
    "" (the bare switch) is the default for both."""
    parts = text.split(":") if text else []
    if len(parts) > 2:
        raise form_error(codec, text)
    if len(parts) == 1:  # one part alone: its value says which it is
        word = parts[0]
        parts = [word, "default"] if word in ("8", "10") else ["default", word]
    b, c = parts or ["default", "default"]
    if b in ("420", "444") and c in ("8", "10"):  # colour first: the order is bits, then colour
        # the product owner's words (codec-switch-words v1, 5)
        raise Stop(f"--enable-{codec}={text}: the bit depth comes first, then the colour: --enable-{codec}={c}:{b}")
    if b not in ("8", "10", "default") or c not in ("420", "444", "default"):
        raise form_error(codec, text)
    chroma_ = 0 if c == "default" else int(c)
    bits_ = 0 if b == "default" else int(b)
    if bits_ == 10 and codec not in DEEP:
        keep = f"8:{chroma_}" if chroma_ else "8"
        if codec in BY_NAME:
            raise Stop(f"--enable-{codec} takes no bit depth of 10: {NAMES[codec]} on this server is {BY_NAME_BITS}. "
                       "Leave the bit depth out.")
        # the product owner's words (codec switches v2; codec-switch-words v1, 1), the 8-bit-only codec
        raise Stop(f"{NAMES[codec]} on this server is 8-bit only: use --enable-{codec}={keep}, or leave the "
                   "bit depth out.")
    return chroma_, (bits_ if codec in DEEP else 0)


def asked(switches: dict) -> dict:
    """What install was asked for, as Video's fields (None: keep what it has). switches: codec ->
    None (neither switch), False (--disable-), or --enable-'s value ("" for the bare switch). The
    bare --enable- and --disable- both put the ceiling back to the default."""
    out: dict = {}
    for codec in CODECS:
        value = switches.get(codec)
        if value is None:
            continue
        c, b = (0, 0) if value is False else parse(codec, value)
        out[codec] = value is not False
        out[f"{codec}_chroma"] = c
        if codec in DEEP:
            out[f"{codec}_bits"] = b
    return out


def per_codec(max_chroma: int | None, max_bit_depth: int | None, system: str) -> str:
    """The per-codec switches that mean what --max-chroma / --max-bit-depth meant ("" for the
    defaults); the H.264 bracket on every system (Linux's H.264 is the GPU's, VA-API, 4:2:0)."""
    low, shallow = max_chroma == 420, max_bit_depth == 8
    hevc = ":".join(v for v, on in (("8", shallow), ("420", low)) if on)
    same = ([f"--enable-hevc={hevc}"] if hevc else []) + (["--enable-av1=420", "--enable-av2=420"] if low else [])
    return " ".join(same) + (H264_ALREADY if low else "")


def gone_switch(max_chroma: int | None, max_bit_depth: int | None, system: str) -> Stop | None:
    """--max-chroma / --max-bit-depth (20261130.14): gone, one name per thing; the per-codec form that
    means the same (the product owner's words, codec-switch-words v1, 2 and 7)."""
    if max_chroma is None and max_bit_depth is None:
        return None
    same = per_codec(max_chroma, max_bit_depth, system)
    if not same:  # 444 / 10: the defaults
        return Stop("--max-chroma and --max-bit-depth are gone: each codec has its own switch now, and 4:4:4 "
                    "and 10-bit are already the most it offers, so just leave them out.")
    return Stop(f"--max-chroma and --max-bit-depth are gone: use {same}")


def inner_args(video_switches: dict) -> list[str]:
    """The switches again, as the administrator's half (_do install) parses them."""
    out = []
    for codec in CODECS:
        value = video_switches.get(codec)
        if value is False:
            out.append(f"--disable-{codec}")
        elif value is not None:
            out.append(f"--enable-{codec}" + (f"={value}" if value else ""))
    return out


def merged(old: Video | None, asked_: dict) -> Video:
    """The old choice (or the defaults) with what this install was asked for (None: keep)."""
    video = Video(**asdict(old)) if old else Video()
    for key, value in asked_.items():
        if value is not None:
            setattr(video, key, value)
    if not video.enabled():
        raise Stop(NONE_LEFT)
    return video


# --- the server's options ------------------------------------------------------------------

def args(video: Video, system: str) -> list[str]:
    """The shadow server's codec options for this choice. system: linux, windows or macos. HEVC up
    to 4:4:4 is /gfx-hevc:on (plain /gfx-hevc) on every system: the server picks 4:4:4 where an
    encoder can, hardware first (the Mac's VideoToolbox included since FreeRDP 20261202.8)."""
    out = []
    for codec in ("av1", "av2"):
        if getattr(video, codec):
            out.append(f"/gfx-{codec}:profile:{'low' if chroma(video, codec, system) == 420 else 'high'}")
        else:
            out.append(f"/gfx-{codec}:off")
    if video.hevc:
        out.append("/gfx-hevc:i420" if chroma(video, "hevc", system) == 420 else "/gfx-hevc:on")
    else:
        out.append("/gfx-hevc:off")
    if not video.h264:
        out += ["-gfx-avc420", "-gfx-avc444"]
    else:
        out += ["/gfx-avc420", "/gfx-avc444" if chroma(video, "h264", system) == 444 else "-gfx-avc444"]
    if video.hevc and bits(video, "hevc") == 8:
        out.append("/codec:hevc:bit-depth:8")
    return out


def replace_in(line: str, video: Video, system: str) -> str:
    """A server command line with its codec options taken out and this choice's put where the
    first of them was (at the end when it had none)."""
    found = OPTION.search(line)
    at = found.start() if found else len(line.rstrip())
    head, tail = line[:at], line[at:]
    tail = re.sub(r"[ \t]{2,}", " ", OPTION.sub("", tail)).strip()
    new = " ".join(args(video, system))
    return (head.rstrip() + " " + new + (" " + tail if tail else "")).rstrip()


def _form(c: int) -> str:
    return "4:4:4" if c == 444 else "4:2:0"


def summary(video: Video, system: str, udp: bool | None = None) -> str:
    """doctor's line, each codec in words (the product owner's example, codec switches v2):
    "Video: HEVC up to 4:4:4, 10-bit; AV1 up to 4:4:4 (8-bit, or 10-bit when the app asks for it by name);
    AV2 off; H.264 4:2:0 only
    (Windows' encoder makes 4:4:4 blocky); UDP on". Linux leaves H.264 out: its only H.264 encoder is
    the GPU's (VA-API), and whether it has one, the encoder line's hint says."""
    parts = []
    for codec in CODECS:
        name = NAMES[codec]
        if codec == "h264" and system == "linux":
            continue
        if not getattr(video, codec):
            parts.append(f"{name} off")
        elif codec in DEEP:
            parts.append(f"{name} up to {_form(chroma(video, codec, system))}, {bits(video, codec)}-bit")
        elif codec == "h264" and not video.h264_chroma and default_chroma(codec, system) == 420:
            parts.append(H264_DEFAULT[system])
        else:
            depth = BY_NAME_BITS if codec in BY_NAME else "8-bit only"
            parts.append(f"{name} up to {_form(chroma(video, codec, system))} ({depth})")
    text = "Video: " + "; ".join(parts)
    if not video.enabled():
        text = "Video: none"
    if udp is not None:
        text += "; UDP " + ("on" if udp else "off")
    return text
