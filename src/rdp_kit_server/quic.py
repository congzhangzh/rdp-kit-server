"""install --enable-quic[=<port>|off], RDP over QUIC (Boss Cong, 2026-12-03: "make QUIC part
of the product, so the next client and server can enable it easily").

QUIC is our own transport, FreeRDP to FreeRDP (the kit's clients ask for it with /quic, RDP Kit
Client's "Use QUIC" tick); Windows' own Remote Desktop has none. One port for all (Boss Cong,
2026-12-05: "one port to fit all, /quic just for enable quic on the udp"): the server takes QUIC on
the UDP of its TCP port, with RDP's UDP, so forwarding TCP and UDP of one port is enough, and a
client's /quic dials the connection's own port. The server tells the two apart by each sender's first
datagram. No other port (Boss Cong: "no need care about old clients"). Both modes:
- the session manager: bare --quic (the UDP of its --port, relayed to the user's shadow server with
  --udp). It pre-starts the shadow servers of the users on its pre-start list (prestart.py), so theirs
  serve QUIC from the first connect; for anyone else a TCP connection starts that server, so a client's
  first connection is TCP (/quic falls back to it), the next ones may be QUIC. One user at a time holds
  QUIC.
- the user unit: bare /quic on its own shadow server (the UDP of its /port).
--enable-quic=<port> still puts QUIC on another UDP port. Not with --socket (a
Unix socket has no address). Off by default; the choice is recorded and kept by an update, which moves
the old default, 3387, to the one port. Like RDP's UDP, it can't cross an SSH tunnel.
On Windows and macOS the service's one server takes it, from its start: direct.py.
"""

from __future__ import annotations

import re

from rdp_kit_server import DEFAULT_PORT as DEFAULT_TCP_PORT
from rdp_kit_server import TOOL
from rdp_kit_server import listen as lis
from rdp_kit_server.checks import OFF, OK, WARN, Check
from rdp_kit_server.util import Stop

# --enable-quic without a port: the TCP port's UDP (plan() resolves it with resolve())
ONE_PORT = -1
# QUIC's port before one port served all: the old default, which an update moves to the one port
OLD_PORT = 3387
OFF_WORD = "off"
# the session manager's own option, before its "--" (what follows is the shadow server's)
SESMAN_OPTION = re.compile(r"[ \t]--quic(?:=(\S*))?(?=\s|$)")
# the shadow server's, in any form a unit could have it (+quic, -quic, /quic:off); not /quic-cc or
# /quic-address; the last one is what the server goes by
CLI_OPTION = re.compile(r"[ \t]([/+-])quic(?::(\S*))?(?=\s|$)")
SESMAN_BINARY = re.compile(r"\S*freerdp-shadow-sesman(?=\s|$)")
CLI_LISTEN = re.compile(r"/bind-address:\S+ /port:\d+")
SESMAN_PORT = re.compile(r"[ \t]--port[ =](\d+)(?=\s|$)")
CLI_PORT = re.compile(r"[ \t]/port:(\d+)(?=\s|$)")

SOCKET = ("--enable-quic needs a network address, and a socket (--socket) has none: use --bind <address> "
          "instead")
MISSING = ("this host's server has no QUIC (FreeRDP built without WITH_QUIC, or a session manager without "
           "--quic): install a newer kit host (a newer rdp-kit-server carries it), or leave --enable-quic out")
# the first connection, where one server serves everybody from the service's start (Windows, macOS)
FIRST_NOW = "from the first connect"
HELP = ("Also take RDP over QUIC, our own transport, from FreeRDP clients that tick Use QUIC "
        "(/quic), on the UDP of the TCP port, one port for all, and the addresses TCP listens on (not with "
        f"--socket). =<port>: on that UDP port instead; ={OFF_WORD} "
        "takes it back. On Linux's session manager it turns RDP's UDP on that port on too, unless you turned it off "
        "with --disable-udp. Off by default; an update without it keeps what it has. QUIC can't cross an SSH "
        "tunnel: bind a mesh address with --bind")


def parse(value: str) -> int:
    """--enable-quic's value: the UDP port, ONE_PORT for none (the TCP port's), 0 for off."""
    if value == "":
        return ONE_PORT
    if value.lower() == OFF_WORD:
        return 0
    if value.isdigit() and 1 <= int(value) <= 65535:
        return int(value)
    raise Stop(f"--enable-quic={value}: a UDP port (1-65535), or {OFF_WORD}; without a value, the TCP port's UDP")


def resolve(port: int, tcp_port: int) -> int:
    """The UDP port QUIC is on: ONE_PORT is the TCP port's."""
    return tcp_port if port == ONE_PORT else port


def inner_arg(port: int) -> str:
    return "--enable-quic" if port == ONE_PORT else f"--enable-quic={port or OFF_WORD}"


def _tcp_port(line: str, sesman: bool) -> int:
    """The TCP port an ExecStart= line listens on (the kit's default when it names none)."""
    m = (SESMAN_PORT if sesman else CLI_PORT).search(line.partition(" -- ")[0] if sesman else line)
    return int(m[1]) if m else DEFAULT_TCP_PORT


def with_quic(text: str, port: int) -> str:
    """The kit's unit taking QUIC on port (0: not at all), any earlier form taken out first: the
    session manager's --quic=<port> just after its path, the user unit's /quic:<port> just after
    where it listens. On the TCP port it is the bare form (--quic, /quic): the one port."""
    lines = text.split("\n")
    # with_listen ran first: one ExecStart= line, with one listener in it
    start = next(i for i, line in enumerate(lines) if line.startswith("ExecStart="))
    if "freerdp-shadow-sesman" in text:
        head, sep, tail = lines[start].partition(" -- ")
        head = SESMAN_OPTION.sub("", head)
        if port:
            if re.search(r"[ \t]--socket[ \t]", head):
                raise Stop(SOCKET)
            option = " --quic" if port in (ONE_PORT, _tcp_port(head, True)) else f" --quic={port}"
            head = SESMAN_BINARY.sub(lambda m: m[0] + option, head, count=1)
        lines[start] = head + sep + tail
        return "\n".join(lines)
    line = CLI_OPTION.sub("", lines[start])
    if port:
        option = " /quic" if port in (ONE_PORT, _tcp_port(line, False)) else f" /quic:{port}"
        line = CLI_LISTEN.sub(lambda m: m[0] + option, line, count=1)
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
            return int(m[1]) if m[1] and m[1].isdigit() else _tcp_port(head, True)
        found = CLI_OPTION.findall(line)
        if not found:
            return 0
        sign, value = found[-1]
        if sign == "-" or value.lower() in (OFF_WORD, "false", "0"):
            return 0
        return int(value) if value.isdigit() else _tcp_port(line, False)
    return 0


def server_has(help_text: str, sesman: bool, sesman_help: str = "") -> bool:
    """The bundle's server takes QUIC: its shadow server lists /quic in its /help (FreeRDP built with
    WITH_QUIC), and for the session manager, its --help lists --quic too."""
    shadow = re.search(r"/quic(?![-\w])", help_text) is not None
    return shadow and (not sesman or re.search(r"(?<!\S)--quic(?![-\w])", sesman_help) is not None)


def doctor_checks(where: lis.Listen, port: int, firewall_hint: str | None = None,
                  prestarted: bool | None = None, first: str = "") -> list[Check]:
    """doctor's QUIC lines: off, or the UDP port and addresses, with the firewall's commands when other
    computers reach it, and a warning when no client can (QUIC never crosses an SSH tunnel).
    prestarted: the session manager pre-starts this user's shadow server (it is on the pre-start list
    and the session manager runs with --udp), so QUIC works from the first connect; False: the session
    manager doesn't, so the first connection after a start may be TCP; None: not the session manager.
    first: these words instead (Windows and macOS: the server takes QUIC from its start)."""
    if not port:
        return [Check("quic", OFF, "QUIC: off", note=f"to take it: {TOOL} install --enable-quic")]
    note = f"if a firewall runs, let UDP {port} in: {firewall_hint}" if firewall_hint else ""
    one = port == where.port
    how = (f"the one port with TCP: forward TCP and UDP {port}"
           if one else f"its own port, not the TCP one: clients ask with /quic:{port}")
    if first:
        pass
    elif prestarted:
        first = "pre-started, so QUIC from the first connect"
    elif prestarted is False:
        first = "until the server is pre-started, the first connection after a start may be TCP"
    else:
        first = "the first connection after a start may be TCP"
    checks = [Check("quic", OK, f'QUIC on UDP {port}, on {where.addresses()}, {how} (for clients that tick '
                    f'"Use QUIC"; {first})', note=note)]
    if where.local():
        checks.append(Check("quic-tunnel", WARN, "QUIC can't cross an SSH tunnel (ssh -L), so clients on the "
                            "tunnel stay on TCP. For QUIC, bind an address they reach directly (your mesh)",
                            f"{TOOL} install --bind <mesh address>"))
    return checks
