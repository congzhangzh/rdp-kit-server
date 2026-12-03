"""Linux: install --enable-quic[=<port>|off], RDP over QUIC (Boss Cong, 2026-12-03: "make QUIC part
of the product, so the next client and server can enable it easily").

QUIC is our own transport, FreeRDP to FreeRDP (the kit's clients ask for it with /quic, RDP Kit
Client's "Use QUIC" tick); Windows' own Remote Desktop has none. The kit's server (FreeRDP
release-20261203.8) takes it in both modes:
- the session manager: --quic=<port>. It starts each user's shadow server with /quic:<port>
  /quic-address:<its --bind addresses>, so QUIC listens where TCP does. A TCP connection starts that
  server, so a client's first connection is TCP (/quic falls back to it), the next ones may be QUIC.
  One user at a time holds the port; another user's server stays on TCP and logs who holds it.
- the user unit: /quic:<port> on its own shadow server, which listens for QUIC on each address it
  listens on for TCP.
Not with --socket (a Unix socket has no address). Off by default; the choice is recorded and kept by
an update. Like RDP's UDP, it can't cross an SSH tunnel.
"""

from __future__ import annotations

import re

from rdp_kit_server import TOOL
from rdp_kit_server import listen as lis
from rdp_kit_server.checks import OFF, OK, WARN, Check
from rdp_kit_server.util import Stop

DEFAULT_PORT = 3387
OFF_WORD = "off"
# the session manager's own option, before its "--" (what follows is the shadow server's)
SESMAN_OPTION = re.compile(r"[ \t]--quic(?:=(\S*))?(?=\s|$)")
# the shadow server's, in any form a unit could have it (+quic, -quic, /quic:off); not /quic-cc or
# /quic-address; the last one is what the server goes by
CLI_OPTION = re.compile(r"[ \t]([/+-])quic(?::(\S*))?(?=\s|$)")
SESMAN_BINARY = re.compile(r"\S*freerdp-shadow-sesman(?=\s|$)")
CLI_LISTEN = re.compile(r"/bind-address:\S+ /port:\d+")

SOCKET = ("--enable-quic needs a network address, and a socket (--socket) has none: use --bind <address> "
          "instead")
MISSING = ("this host's server has no QUIC (FreeRDP built without WITH_QUIC, or a session manager without "
           "--quic): install a newer kit host (a newer rdp-kit-server carries it), or leave --enable-quic out")
ELSEWHERE = ("--enable-quic: only the Linux server takes QUIC for now; the kit's clients (Linux, Windows, "
             "macOS) can ask for it")
NOTHING_ELSEWHERE = "--enable-quic=off: nothing to turn off: only the Linux server takes QUIC"
HELP = (f"Linux: also take RDP over QUIC, our own transport, from FreeRDP clients that tick Use QUIC "
        f"(/quic), on this UDP port ({DEFAULT_PORT} without one) and the addresses TCP listens on (not with "
        f"--socket); ={OFF_WORD} takes it back. Off by default; an update without it keeps what it has. "
        "QUIC can't cross an SSH tunnel: bind a mesh address with --bind")


def parse(value: str) -> int:
    """--enable-quic's value: the UDP port, 0 for off."""
    if value == "":
        return DEFAULT_PORT
    if value.lower() == OFF_WORD:
        return 0
    if value.isdigit() and 1 <= int(value) <= 65535:
        return int(value)
    raise Stop(f"--enable-quic={value}: a UDP port (1-65535), or {OFF_WORD}; without a value, {DEFAULT_PORT}")


def inner_arg(port: int) -> str:
    return f"--enable-quic={port or OFF_WORD}"


def with_quic(text: str, port: int) -> str:
    """The kit's unit taking QUIC on port (0: not at all), any earlier form taken out first: the
    session manager's --quic=<port> just after its path, the user unit's /quic:<port> just after
    where it listens."""
    lines = text.split("\n")
    # with_listen ran first: one ExecStart= line, with one listener in it
    start = next(i for i, line in enumerate(lines) if line.startswith("ExecStart="))
    if "freerdp-shadow-sesman" in text:
        head, sep, tail = lines[start].partition(" -- ")
        head = SESMAN_OPTION.sub("", head)
        if port:
            if re.search(r"[ \t]--socket[ \t]", head):
                raise Stop(SOCKET)
            head = SESMAN_BINARY.sub(lambda m: f"{m[0]} --quic={port}", head, count=1)
        lines[start] = head + sep + tail
        return "\n".join(lines)
    line = CLI_OPTION.sub("", lines[start])
    if port:
        line = CLI_LISTEN.sub(lambda m: f"{m[0]} /quic:{port}", line, count=1)
    lines[start] = line
    return "\n".join(lines)


def port_of(text: str) -> int:
    """The UDP port the unit on disk takes QUIC on (what the server runs with), 0 for none."""
    for line in text.split("\n"):
        if not line.startswith("ExecStart="):
            continue
        head = line.partition(" -- ")[0]
        if SESMAN_BINARY.search(head):
            m = SESMAN_OPTION.search(head)
            if not m:
                return 0
            return int(m[1]) if m[1] and m[1].isdigit() else DEFAULT_PORT
        found = CLI_OPTION.findall(line)
        if not found:
            return 0
        sign, value = found[-1]
        if sign == "-" or value.lower() in (OFF_WORD, "false", "0"):
            return 0
        return int(value) if value.isdigit() else DEFAULT_PORT
    return 0


def server_has(help_text: str, sesman: bool, sesman_help: str = "") -> bool:
    """The bundle's server takes QUIC: its shadow server lists /quic in its /help (FreeRDP built with
    WITH_QUIC), and for the session manager, its --help lists --quic too."""
    shadow = re.search(r"/quic(?![-\w])", help_text) is not None
    return shadow and (not sesman or re.search(r"(?<!\S)--quic(?![-\w])", sesman_help) is not None)


def doctor_checks(where: lis.Listen, port: int, firewall_hint: str | None = None) -> list[Check]:
    """doctor's QUIC lines: off, or the UDP port and addresses, with the firewall's commands when other
    computers reach it, and a warning when no client can (QUIC never crosses an SSH tunnel)."""
    if not port:
        return [Check("quic", OFF, "QUIC: off", note=f"to take it: {TOOL} install --enable-quic")]
    note = f"if a firewall runs, let UDP {port} in: {firewall_hint}" if firewall_hint else ""
    checks = [Check("quic", OK, f'QUIC on UDP {port}, on {where.server_list()} (for clients that tick '
                    f'"Use QUIC"; the first connection after a start may be TCP)', note=note)]
    if where.local():
        checks.append(Check("quic-tunnel", WARN, "QUIC can't cross an SSH tunnel (ssh -L), so clients on the "
                            "tunnel stay on TCP. For QUIC, bind an address they reach directly (your mesh)",
                            f"{TOOL} install --bind <mesh address>"))
    return checks
