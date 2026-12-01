"""Which video codecs the server offers, and the ceiling for colour and bit depth.

install --enable-/--disable- hevc, av1, av2, h264 (each on by default), --max-chroma 444|420
and --max-bit-depth 10|8 (the product owner's codec switches v2, 2026-12-01). The client picks
colour and bit depth per codec; the server sends what it asks, up to this ceiling. Each choice
is recorded, so an update without the flag keeps it; a record from before them has the defaults.

What the shadow server does with its options (FreeRDP release-20261201.1, shadow_server.c):
- /gfx-av1 and /gfx-av2 are on by default at profile 1 ("high": 4:4:4); :profile:low is 4:2:0,
  :off turns it off. /gfx-hevc is off by default; :i444, :i420 or :off.
- /gfx-avc420 and /gfx-avc444 are on by default (shadow.c); -gfx-avc444 leaves H.264 at 4:2:0.
- /codec:hevc:bit-depth:8 sends 8-bit HEVC to every client; /codec goes over the server's
  FREERDP_SHADOW_CODEC key by key, so the rest of an administrator's encoder settings stay.
- A repeated option takes the later value only when that one carries a value (WinPR's
  cmdline.c), so every option here carries one: the macOS daemon's arguments come after the
  kit's own, and must win over them.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

CODECS = ("hevc", "av1", "av2", "h264")
NAMES = {"hevc": "HEVC", "av1": "AV1", "av2": "AV2", "h264": "H.264"}
CHROMAS = (444, 420)
BIT_DEPTHS = (10, 8)

NONE_LEFT = "at least one of HEVC, AV1, AV2, H.264 stays enabled"
# the product owner's words (codec switches v2): what --disable-h264 costs
H264_OFF = ("Windows' own Remote Desktop and other standard clients use H.264; without it they get "
            "slower codecs.")
# the product owner's words (switches release v1): Linux, instead of that warning
H264_NONE_HERE = "This Linux server has no H.264 encoder, so --enable-h264 and --disable-h264 change nothing here."

# a codec option in a server command line, in any form the kit's units and plists have it
OPTION = re.compile(r"(?<!\S)[/+-]gfx-(?:av1|av2|hevc|avc420|avc444)(?::\S*)?(?!\S)"
                    r"|(?<!\S)/codec:hevc:bit-depth:\S*(?!\S)")


@dataclass
class Video:
    hevc: bool = True
    av1: bool = True
    av2: bool = True
    h264: bool = True
    max_chroma: int = 444
    max_bit_depth: int = 10

    def enabled(self) -> list[str]:
        return [c for c in CODECS if getattr(self, c)]


def of(record) -> Video:
    """The choice an install recorded; the defaults for a record from before the switches."""
    saved = getattr(record, "video", None) or {}
    return Video(**{k: v for k, v in saved.items() if k in Video.__dataclass_fields__})


def store(record, video: Video) -> None:
    record.video = asdict(video)


def merged(old: Video | None, asked: dict) -> Video:
    """The old choice (or the defaults) with what this install was asked for (None: keep)."""
    video = Video(**asdict(old)) if old else Video()
    for key, value in asked.items():
        if value is not None:
            setattr(video, key, value)
    if not video.enabled():
        from rdp_kit_server.util import Stop

        raise Stop(NONE_LEFT)
    return video


def args(video: Video, system: str) -> list[str]:
    """The shadow server's codec options for this choice. system: linux, windows or macos.
    Windows and macOS keep H.264 at 4:2:0 (the kit's own choice since 2026-11-01: AVC444 from
    Media Foundation is blocky); macOS keeps HEVC at 4:2:0 too, where VideoToolbox encodes it
    in hardware (its 4:4:4 would be software)."""
    low = video.max_chroma == 420
    profile = "low" if low else "high"
    out = [f"/gfx-av1:profile:{profile}" if video.av1 else "/gfx-av1:off",
           f"/gfx-av2:profile:{profile}" if video.av2 else "/gfx-av2:off"]
    hevc420 = low or system == "macos"
    out.append(("/gfx-hevc:i420" if hevc420 else "/gfx-hevc:i444") if video.hevc else "/gfx-hevc:off")
    if not video.h264:
        out += ["-gfx-avc420", "-gfx-avc444"]
    elif low or system in ("windows", "macos"):
        out += ["/gfx-avc420", "-gfx-avc444"]
    else:
        out += ["/gfx-avc420", "/gfx-avc444"]
    if video.hevc and video.max_bit_depth == 8:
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


def summary(video: Video, udp: bool | None = None, h264: bool = True) -> str:
    """doctor's line: "Video: HEVC, AV1, AV2, H.264 enabled; up to 4:4:4, 10-bit; UDP off".
    h264=False leaves H.264 out: the Linux server has no H.264 encoder (its FFmpeg has H.264's
    decoder only, for the camera), so it never sends it, enabled or not."""
    shown = [c for c in CODECS if h264 or c != "h264"]
    on = ", ".join(NAMES[c] for c in shown if getattr(video, c)) or "none"
    off = [NAMES[c] for c in shown if not getattr(video, c)]
    text = f"Video: {on} enabled" + (f" ({', '.join(off)} off)" if off else "")
    chroma = "4:4:4" if video.max_chroma == 444 else "4:2:0"
    text += f"; up to {chroma}, {video.max_bit_depth}-bit"
    if udp is not None:
        text += "; UDP " + ("on" if udp else "off")
    return text
