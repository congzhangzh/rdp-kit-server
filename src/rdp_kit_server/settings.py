"""The server's start line in words: doctor's and status's settings line (item 9; the product
owner's words, rdp-product-plan drafts/item9-doctor-words.v1.md).

Boss Cong pasted the line Windows' Services showed for FreeRDPShadow (`… -- /bind-address:0.0.0.0
/port:3388 /gfx-av1:profile:high … /gfx-avc420 -gfx-avc444 /multitransport`) and couldn't read it.
This says that line in words, read from the line the service really starts with (the systemd
unit's ExecStart=, the service's command line, the LaunchDaemon's ProgramArguments): where it
listens, TCP and UDP, each codec in its form. `doctor --raw` prints the line as it is, and an
option this doesn't know is listed as it is, never hidden.

What the options mean (FreeRDP release-20261202.9):
- no /bind-address: TCP on every address (shadow_server.c: "empty ... bind TCP all");
- /gfx-av1, /gfx-av2: profile:high (4:4:4) or profile:low (4:2:0), low when none is given (the
  setting's default, 0); :off;
- /gfx-hevc (:on, :i444): HEVC up to 4:4:4; :i420: 4:2:0 only; :off;
- /gfx-avc420, /gfx-avc444: H.264 4:2:0 and 4:4:4, each turned off by a minus (-gfx-avc444) or :off;
- /multitransport: UDP too (+, /, :on; - or :off turns it off; the last one counts);
- the session manager's own options before "--": --bind, --port, --socket, --udp; the plumbing it
  needs (--shadow, --headless-group, --socket-group) and --tcp-congestion (doctor's BBR line says
  it) are known and not repeated here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

OPTION = re.compile(r"([/+-])([A-Za-z0-9-]+)(?::(.*))?")
# the session manager's options that take a value, and the ones doctor says elsewhere or that
# are its plumbing (not repeated in the settings line)
SESMAN_VALUED = ("--bind", "--port", "--socket", "--socket-group", "--headless-group", "--shadow",
                 "--tcp-congestion")
SESMAN_QUIET = ("--socket-group", "--headless-group", "--shadow", "--tcp-congestion")
EVERY = ("0.0.0.0", "::", "[::]", "*")
HERE = ("127.0.0.1", "::1", "[::1]")


@dataclass
class Start:
    """What a start line says, in the order the server reads it."""
    bind: str | None = None
    port: str | None = None
    socket: str | None = None
    udp: bool = False
    codecs: dict[str, str] = field(default_factory=dict)  # key -> form; insertion order = the line's
    hevc_bits: str | None = None
    other: list[str] = field(default_factory=list)


def _program(word: str) -> str:
    return re.split(r"[\\/]", word)[-1].lower().removesuffix(".exe")


def parse(argv: list[str]) -> Start:
    """A start line, program first: the session manager (its options, then the shadow server's
    after "--"), the Windows service (`run --log <dir> -- <options>`) or the shadow server itself."""
    s = Start()
    if not argv:
        return s
    program, rest = _program(argv[0]), list(argv[1:])
    if program == "freerdp-shadow-sesman":
        head, shadow = (rest[:rest.index("--")], rest[rest.index("--") + 1:]) if "--" in rest else (rest, [])
        i = 0
        while i < len(head):
            word = head[i]
            if word in SESMAN_VALUED and i + 1 < len(head):
                value = head[i + 1]
                if word == "--bind":
                    s.bind = value
                elif word == "--port":
                    s.port = value
                elif word == "--socket":
                    s.socket = value
                i += 2
                continue
            if word == "--udp":
                s.udp = True
            elif word not in SESMAN_QUIET:
                s.other.append(word)
            i += 1
        _shadow(s, shadow, listen=False)
        return s
    if program == "freerdp-shadow-service":
        rest = rest[rest.index("--") + 1:] if "--" in rest else []
    _shadow(s, rest, listen=True)
    return s


def _shadow(s: Start, options: list[str], listen: bool) -> None:
    for word in options:
        m = OPTION.fullmatch(word)
        if not m:
            s.other.append(word)
            continue
        sign, name, value = m[1], m[2], m[3]
        off = sign == "-" or value == "off"
        if name == "bind-address" and listen and value:
            s.bind = value
        elif name == "port" and listen and value:
            s.port = value
        elif name == "multitransport":
            s.udp = not off
        elif name == "gfx-hevc" and value in (None, "on", "i444", "i420", "off"):
            s.codecs["hevc"] = "off" if off else ("420" if value == "i420" else "444")
        elif name in ("gfx-av1", "gfx-av2") and value in (None, "off", "profile:high", "profile:low"):
            s.codecs[name[4:]] = "off" if off else ("high" if value == "profile:high" else "low")
        elif name in ("gfx-avc420", "gfx-avc444") and value in (None, "on", "off"):
            s.codecs[name[4:]] = "off" if off else "on"
        elif name == "codec" and value and value.startswith("hevc:bit-depth:"):
            s.hevc_bits = value.rsplit(":", 1)[1]
        else:
            s.other.append(word)


def _where(s: Start) -> str:
    if s.socket:
        return f"listens on {s.socket}"  # ⚠️ words to come from the product owner (a socket)
    if s.bind is None or s.bind in EVERY:
        where = "every network address"
    elif s.bind in HERE:
        where = f"this computer only ({s.bind.strip('[]')})"
    else:
        where = s.bind
    return f"listens on {where}" + (f", port {s.port}" if s.port else "") + (" (TCP and UDP)" if s.udp else "")


def _codec(key: str, form: str, bits: str | None) -> str:
    if key == "hevc":
        text = "HEVC 4:2:0 only" if form == "420" else "HEVC up to 4:4:4"
        return text + (f" ({bits}-bit)" if bits else "")  # ⚠️ the bit depth: words to come from the product owner
    if key in ("av1", "av2"):
        return key.upper() + (" (high profile)" if form == "high" else "")
    return "H.264 4:2:0" if key == "avc420" else "H.264 4:4:4"


OFF_NAMES = {"hevc": "HEVC", "av1": "AV1", "av2": "AV2", "avc420": "H.264 4:2:0", "avc444": "H.264 4:4:4"}


def words(s: Start) -> str:
    """`settings: listens on …, port …[ (TCP and UDP)]; video: <on>[; <codec>: off …][; other options: …]`"""
    on = [_codec(k, f, s.hevc_bits) for k, f in s.codecs.items() if f != "off"]
    off = [k for k, f in s.codecs.items() if f == "off"]
    if "avc420" in off and "avc444" in off:  # both halves of H.264 off: H.264 is off
        off = [k for k in off if k != "avc444"]
        names = {**OFF_NAMES, "avc420": "H.264"}
    else:
        names = OFF_NAMES
    text = f"settings: {_where(s)}"
    if on or off:
        text += "; video: " + (", ".join(on) if on else "none")
        text += "".join(f"; {names[k]}: off" for k in off)
    if s.other:
        text += f"; other options: {' '.join(s.other)}"
    return text


def line(argv: list[str] | None) -> str | None:
    """The settings line for this start line, or None when there is none to read."""
    return words(parse(argv)) if argv else None


RAW_HINT = "the exact start line: {tool} doctor --raw"


# --- the encoder line (R5, R6): every codec named, in the server's order -------------------------

def encoders(av1: str | None = None, hevc: str = "in software") -> str:
    """`video encoders: HEVC in software, AV1 on <GPU> (hardware), AV2 in software`; HEVC is Kvazaar
    in software on Linux and Windows, VideoToolbox in hardware on an Apple Silicon Mac."""
    return f"video encoders: HEVC {hevc}, " + (f"AV1 on {av1} (hardware)" if av1 else "AV1 in software") + \
        ", AV2 in software"


def codec_list_name(text: str) -> str | None:
    """The AV1 hardware encoder /codec-list names first (`0 Media Foundation NVIDIA AV1 Encoder MFT
    (AV1 4:2:0 encode)`, shadow_server.c), or None when it names none."""
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    if not lines or "no hardware video encoder" in text:
        return None
    return re.sub(r"^\d+\s+", "", lines[0])


# av1.c's log lines: "AV1 encoder: Media Foundation <n> <name> (hardware, …)", "… VA-API <n> <name>
# (hardware, …)", "AV1 encoder: libaom (software; <why>)"
LOG_HARDWARE = re.compile(r"AV1 encoder: (?:Media Foundation|VA-API) -?\d+ (.+?) \(hardware")
LOG_SOFTWARE = re.compile(r"AV1 encoder: libaom \(software")


def from_log(line: str) -> str | None:
    """The encoder line from the server's own log line, or None when it can't be read."""
    if m := LOG_HARDWARE.search(line):
        return encoders(av1=m[1])
    if LOG_SOFTWARE.search(line):
        return encoders()
    return None
