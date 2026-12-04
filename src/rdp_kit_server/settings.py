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

from rdp_kit_server import listen as lis

OPTION = re.compile(r"([/+-])([A-Za-z0-9-]+)(?::(.*))?")
# the session manager's options that take a value, and the ones doctor says elsewhere or that
# are its plumbing (not repeated in the settings line)
SESMAN_VALUED = ("--bind", "--port", "--socket", "--socket-group", "--headless-group", "--shadow",
                 "--tcp-congestion", "--missing-address")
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
    tls_only: bool = False  # /sec:tls
    no_login: bool = False  # -auth
    refuse_missing: bool = False  # the session manager's --missing-address error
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
                elif word == "--missing-address" and value == "error":  # retry is its default: not said
                    s.refuse_missing = True
                elif word == "--missing-address" and value != "retry":
                    s.other += [word, value]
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
        elif name == "sec" and value == "tls" and sign == "/":
            s.tls_only = True
        elif name == "auth" and value is None:  # -auth off, /auth or +auth on (shadow_server.c:770)
            s.no_login = sign == "-"
        else:
            s.other.append(word)


def _binds(s: Start) -> list[str]:
    """The addresses of a list (`a,b,[v6]`: the session manager's --bind, the shadow's /bind-address)."""
    return [b.strip().removeprefix("[").removesuffix("]") for b in (s.bind or "").split(",") if b.strip()]


def _where(s: Start) -> str:
    if s.socket:
        return f"listens on the socket {s.socket} (this computer only)"
    if len(binds := _binds(s)) > 1:  # the product owner's joining: A and B; A, B and C; IPv6 in brackets
        where = lis.joined([lis.bracketed(b) for b in binds])
    elif s.bind is None or s.bind in EVERY:
        where = "every network address"
    elif s.bind in HERE:
        where = f"this computer only ({s.bind.strip('[]')})"
    else:
        where = s.bind
    return f"listens on {where}" + (f", port {s.port}" if s.port else "") + (" (TCP and UDP)" if s.udp else "")


def _codec(key: str, form: str, bits: str | None) -> str:
    if key == "hevc":
        text = "HEVC 4:2:0 only" if form == "420" else "HEVC up to 4:4:4"
        return text + (f" ({bits}-bit only)" if bits else "")
    if key in ("av1", "av2"):
        return key.upper() + (" (high profile)" if form == "high" else "")
    return "H.264 4:2:0" if key == "avc420" else "H.264 4:4:4"


OFF_NAMES = {"hevc": "HEVC", "av1": "AV1", "av2": "AV2", "avc420": "H.264 4:2:0", "avc444": "H.264 4:4:4"}


# the product owner's words (item 9): the two options that matter for safety, in words. With TLS and
# authentication on (the default), shadow_client_post_connect checks the logon info's user and
# password (PAM: the system's accounts) once TLS is up, before ClientConnect shares the screen; a
# wrong one gets ERRINFO_SERVER_INSUFFICIENT_PRIVILEGES and the connection closes. The kit uses
# TLS because with NLA the server would check a SAM file instead. -auth turns that check off.
TLS_ONLY = ("security: TLS; the password is checked against this computer's own accounts once the encrypted "
            "connection is set up, before the screen is shown")
NO_LOGIN = "login: off (anyone who reaches the port sees the screen; keep it on 127.0.0.1 and come in over SSH)"
REFUSE_MISSING = "a missing address at start: refuse to start"
NO_H264 = " (but this server has no H.264 encoder: a client that offers only H.264 is refused)"


def open_without_login(s: Start) -> bool:
    """-auth on a listener other computers reach: doctor warns (the product owner, item 9)."""
    return s.no_login and not s.socket and (s.bind is None or any(b not in HERE for b in _binds(s)))


def words(s: Start, system: str = "") -> str:
    """`settings: listens on …, port …[ (TCP and UDP)]; video: <on>[; <codec>: off …][; security: …]
    [; login: …][; other options: …]`. system linux: H.264 is said with its missing encoder."""
    on = [_codec(k, f, s.hevc_bits) for k, f in s.codecs.items() if f != "off"]
    h264 = [i for i, (k, f) in enumerate((k, f) for k, f in s.codecs.items() if f != "off") if k.startswith("avc")]
    if system == "linux" and h264:  # the Linux server has no H.264 encoder (the product owner: say the truth)
        on[h264[-1]] += NO_H264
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
    if s.refuse_missing:
        text += f"; {REFUSE_MISSING}"
    if s.tls_only and not s.no_login:  # its sentence holds only while the password is checked
        text += f"; {TLS_ONLY}"
    if s.no_login:
        text += f"; {NO_LOGIN}"
    if s.other:
        text += f"; other options: {' '.join(s.other)}"
    return text


def line(argv: list[str] | None, system: str = "") -> str | None:
    """The settings line for this start line, or None when there is none to read."""
    return words(parse(argv), system) if argv else None


def system_name(platform: str) -> str:
    return "windows" if platform == "win32" else "macos" if platform == "darwin" else "linux"


RAW_HINT = "the exact start line: {tool} doctor --raw"


# --- the encoder line (R5, R6): every codec named, in the server's order -------------------------

def encoders(av1: str | None = None, hevc: str = "in software") -> str:
    """`video encoders: HEVC in software, AV1 on <GPU> (hardware), AV2 in software`; HEVC is Kvazaar
    in software on Linux and Windows, VideoToolbox in hardware on an Apple Silicon Mac."""
    return f"video encoders: HEVC {hevc}, " + (f"AV1 on {av1} (hardware)" if av1 else "AV1 in software") + \
        ", AV2 in software"


AV1_LISTED = "(AV1 4:2:0 encode)"
HEVC_LISTED = "(HEVC 4:2:0 encode)"


def _codec_listed(text: str, form: str) -> str | None:
    """The first /codec-list line of this form, without its id (shadow_server.c: the AV1 lines,
    then since FreeRDP release-20261203.11 the HEVC 4:2:0 ones)."""
    for line in text.splitlines():
        line = line.strip()
        if line.endswith(form):
            return re.sub(r"^\d+\s+", "", line)
    return None


def codec_list_name(text: str) -> str | None:
    """The AV1 hardware encoder /codec-list names first (`0 Media Foundation NVIDIA AV1 Encoder MFT
    (AV1 4:2:0 encode)`), or None when it names none: never an HEVC line (a GPU that encodes HEVC
    and not AV1, Intel's before Arc, lists only that)."""
    return _codec_listed(text, AV1_LISTED)


def codec_list_hevc(text: str) -> str | None:
    """The HEVC 4:2:0 hardware encoder /codec-list names first (`0 VA-API Intel iHD driver …
    (/dev/dri/renderD128) (HEVC 4:2:0 encode)`), without its form, or None."""
    name = _codec_listed(text, HEVC_LISTED)
    return name[:-len(HEVC_LISTED)].rstrip() if name else None


def hevc_words(name: str | None, name444: str | None = None, may444: bool = False) -> str:
    """HEVC in encoders(): 4:2:0 8-bit on the GPU when /codec-list names one (FreeRDP takes it first
    for that form); 4:4:4 8-bit on the GPU only when the server's own log said so (Windows' D3D12
    Video Encode on a GPU that takes it; /codec-list names no 4:4:4 encoder); the rest in software
    (Kvazaar)."""
    if name and name444 == name:
        return f"4:2:0 and 4:4:4 8-bit on {name} (hardware), HEVC 10-bit in software"
    if name and name444:
        return f"4:2:0 on {name} (hardware), HEVC 4:4:4 8-bit on {name444} (hardware), HEVC 10-bit in software"
    if name444:
        return f"4:4:4 8-bit on {name444} (hardware), HEVC 4:2:0 and 10-bit in software"
    if name and may444:  # Windows' D3D12 Video Encode: 4:4:4 8-bit where the driver takes it, known after a session
        return (f"4:2:0 on {name} (hardware), HEVC 4:4:4 8-bit on it where the driver can "
                "(the server's log says after the first session), HEVC 10-bit in software")
    return f"4:2:0 on {name} (hardware), HEVC 4:4:4 and 10-bit in software" if name else "in software"


# the HEVC encoder's log line at the first picture of its form (FreeRDP release-20261204.2,
# d3d12va_compress): "HEVC 4:4:4 encoder: D3D12VA <GPU> (hardware)"
LOG_HEVC_444 = re.compile(r"HEVC 4:4:4 encoder: (.+?) \(hardware\)")


def log_hevc_444(text: str) -> str | None:
    """The GPU the server's log says encoded HEVC 4:4:4 last, or None (software, or never said)."""
    found = LOG_HEVC_444.findall(text)
    return found[-1].strip() if found else None


# av1.c's log lines: "AV1 encoder: Media Foundation <n> <name> (hardware, …)", "… VA-API <n> <name>
# (hardware, …)", "AV1 encoder: libaom (software; <why>)"
LOG_HARDWARE = re.compile(r"AV1 encoder: (?:Media Foundation|VA-API) -?\d+ (.+?) \(hardware")
LOG_SOFTWARE = re.compile(r"AV1 encoder: libaom \(software")


def from_log(line: str, hevc: str = "in software") -> str | None:
    """The encoder line from the server's own log line, or None when it can't be read."""
    if m := LOG_HARDWARE.search(line):
        return encoders(av1=m[1], hevc=hevc)
    if LOG_SOFTWARE.search(line):
        return encoders(hevc=hevc)
    return None
