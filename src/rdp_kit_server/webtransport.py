"""WebTransport for the web client, with QUIC (the product owner, 2026-12-06: it follows
--enable-quic, the same UDP port, no switch of its own; an optional list of the pages allowed).

A browser can't open a QUIC connection of its own, only WebTransport (HTTP/3) over it: FreeRDP's shadow
server takes it on its QUIC port with /quic-web:<origins>, the pages (scheme://host[:port]) whose
browsers it lets in. Only those pages are let in, and only https pages, or http on localhost, can use
WebTransport at all (a browser's rule: a secure context). The default page is the web client's own
(--web-origins). Behind the session manager each user's shadow server has /quic:sesman and doesn't
know the port the browsers reach, so it is told with /quic-web-port. The server keeps a year of
certificates in the user's FreeRDP folder (shadow/webtransport, hashes.json) and tells the page
their hashes after its first connect through the gateway; the next connects use WebTransport.
A server without /quic-web (older than FreeRDP 20261206) gets none of it: QUIC still works.

The address browsers reach (the product owner, 2026-12-06): the page keeps no WebTransport address
when it reached the gateway by a loopback name (an SSH tunnel: UDP doesn't cross it) and the server
names none, so the kit names one with /quic-web-host: a --bind address other computers reach (a mesh
or LAN address) by itself, or --web-host <name> for a path it can't know (a NAT or a port forward),
kept by an update; --web-host auto goes back to the bind address.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import ipaddress
import json
import re
import time
import urllib.parse
from pathlib import Path

from rdp_kit_server import TOOL
from rdp_kit_server.checks import OFF, OK, WARN, Check
from rdp_kit_server.util import Stop, say

DEFAULT_ORIGINS = "https://congzhangzh.github.io"
# the shadow server's options this module writes, in the session manager's part after "--" or the user
# unit's line; any earlier form is taken out first
OPTION = re.compile(r"[ \t]/quic-web(?:-port|-host)?:\S*(?=\s|$)")
SHADOW_ARGS = re.compile(r"[ \t]--(?=[ \t]|$)")
ORIGINS = re.compile(r"[ \t]/quic-web:(\S+)(?=\s|$)")
HOST_OPTION = re.compile(r"[ \t]/quic-web-host:(\S+)(?=\s|$)")
# a name as the shadow server takes it (shadow_web_host_ok): letters, digits, '-', '.', or [IPv6]; at most 63
HOST = re.compile(r"^(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]+)$")
AUTO = "auto"
# an origin as a browser sends it: scheme://host[:port], no path; host a name or [IPv6]
ORIGIN = re.compile(r"^(https?)://(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]+)(?::(\d{1,5}))?$")
LOCAL = re.compile(r"^(localhost|127\.\d+\.\d+\.\d+|\[::1\])$")
SECURE = ("only https pages, or a page on this computer (http://localhost), can use WebTransport: "
          "a browser's rule")
HOST_HELP = ("With --enable-quic: the address browsers reach this server at over UDP, for WebTransport (a name "
             "or an IP address), when no --bind address is that one (a NAT or a port forward); by default a --bind "
             f"address other computers reach. '{AUTO}' goes back to that; an update without it keeps what it has")
HELP = ("The web pages whose browsers may connect (comma separated, https://host[:port]): with --enable-quic over "
        "WebTransport, on QUIC's UDP port, and on Linux through the web gateway; the web client's own page "
        f"({DEFAULT_ORIGINS}) unless named. An update without it keeps what it has")


def parse_origins(value: str) -> str:
    """--web-origins' value, checked: origins joined by commas, each scheme://host[:port]."""
    out = []
    for part in (p.strip() for p in value.split(",")):
        if not part:
            continue
        m = ORIGIN.match(part.rstrip("/"))
        if not m or (m[3] and not 1 <= int(m[3]) <= 65535):
            raise Stop(f"--web-origins: {part!r} is not a page's origin, scheme://host[:port] "
                       "(e.g. https://rdp.example.org)")
        if m[1] == "http" and not LOCAL.match(m[2]):
            raise Stop(f"--web-origins: {part!r}: {SECURE}; use https")
        origin = f"{m[1]}://{m[2].lower()}" + (f":{m[3]}" if m[3] else "")
        if origin not in out:
            out.append(origin)
    if not out:
        raise Stop("--web-origins: name at least one page, scheme://host[:port]")
    return ",".join(out)


def parse_host(value: str) -> str:
    """--web-host's value, checked: a name or an IP address (IPv6 in brackets), or "auto"."""
    v = value.strip()
    if v.lower() == AUTO:
        return AUTO
    try:
        a = ipaddress.ip_address(v.removeprefix("[").removesuffix("]"))
        v = f"[{a}]" if a.version == 6 else str(a)
    except ValueError:
        pass
    if not HOST.match(v) or len(v) > 63 or v.startswith(("-", ".")):
        raise Stop(f"--web-host: {value!r} is not a name or an IP address (e.g. rdp.example.org or 192.0.2.5)")
    return v.lower()


def bind_host(binds: tuple[str, ...]) -> str:
    """The first --bind address other computers reach as /quic-web-host takes it ([IPv6]); "" for none.
    0.0.0.0 and :: are no address a browser can dial: then the page uses the gateway's name."""
    for b in binds:
        try:
            a = ipaddress.ip_address(b)
        except ValueError:
            continue
        if not a.is_loopback and not a.is_unspecified:
            return f"[{a}]" if a.version == 6 else str(a)
    return ""


def host_of(text: str | None) -> str:
    """The /quic-web-host the unit on disk gives its server, "" for none."""
    for line in (text or "").split("\n"):
        if line.startswith("ExecStart="):
            found = HOST_OPTION.findall(line)
            return found[-1] if found else ""
    return ""


def chosen_host(asked: str | None, unit_had: str | None, old_binds: tuple[str, ...], binds: tuple[str, ...]) -> str:
    """The host to name: --web-host's value; "auto" or none on a first install: the bind address; an
    update without it keeps a name the kit didn't derive (it was asked for), and follows the binds otherwise."""
    if asked and asked != AUTO:
        return asked
    had = host_of(unit_had)
    if asked is None and had and had not in {bind_host((b,)) for b in old_binds}:
        return had
    return bind_host(binds)


def server_has(help_text: str) -> bool:
    """The bundle's shadow server takes WebTransport: its /help lists /quic-web."""
    return re.search(r"/quic-web(?![-\w])", help_text) is not None


def origins_of(text: str | None) -> str:
    """The origins the unit on disk gives its server, "" for none."""
    for line in (text or "").split("\n"):
        if line.startswith("ExecStart="):
            found = ORIGINS.findall(line)
            return found[-1] if found else ""
    return ""


def with_web(text: str, quic_port: int, origins: str, host: str = "") -> str:
    """The kit's unit with WebTransport for origins on QUIC's port (quic_port 0 or origins "": none),
    any earlier form taken out first: after the session manager's "--" with /quic-web-port, the user
    unit's at the end of its line (its server's own QUIC port is the one browsers reach); host: the
    address browsers reach (/quic-web-host), "" for none."""
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if line.startswith("ExecStart="))
    line = OPTION.sub("", lines[start])
    on = bool(quic_port and origins)
    named = f" /quic-web-host:{host}" if host else ""
    if "freerdp-shadow-sesman" in line:
        # the shadow server's options follow the session manager's bare "--"
        m = SHADOW_ARGS.search(line)
        head, tail = (line[:m.start()], line[m.end():].strip()) if m else (line, "")
        if on:
            tail = " ".join(filter(None, [tail, f"/quic-web:{origins} /quic-web-port:{quic_port}{named}"]))
        line = f"{head} -- {tail}" if tail else (f"{head} --" if m else head)
    elif on:
        line = f"{line} /quic-web:{origins}{named}"
    lines[start] = line
    return "\n".join(lines)


def stores(config_dirs: list[Path]) -> list[Path]:
    """The certificate lists (hashes.json) in these FreeRDP config folders' shadow/webtransport."""
    return [d / "freerdp" / "shadow" / "webtransport" / "hashes.json" for d in config_dirs]


def _read(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("hashes"), list):
        return None
    return data


def doctor_checks(quic_port: int, origins: str, lists: list[Path], now: float | None = None,
                  host: str = "", per_user: bool = True) -> list[Check]:
    """doctor's WebTransport lines: off, or its port and pages, and each certificate list it can read:
    valid until when, how many hashes (the server renews them itself); the address browsers reach."""
    if not quic_port or not origins:
        why = "with QUIC" if not quic_port else "this server has no /quic-web, or none set"
        return [Check("webtransport", OFF, f"WebTransport: off ({why})")]
    reach = (f"browsers reach {host}:{quic_port}" if host else
             "browsers reach the gateway's name; through an SSH tunnel none (UDP doesn't cross it): "
             "--web-host names one")
    checks = [Check("webtransport", OK, f"WebTransport on UDP {quic_port} ({reach}), for the pages "
                    f"{origins.replace(',', ', ')}", note=SECURE)]
    now = dt.datetime.now(dt.timezone.utc).timestamp() if now is None else now
    seen = False
    for path in lists:
        data = _read(path)
        if data is None:
            continue
        seen = True
        until = data.get("validUntil")
        n = len(data["hashes"])
        if not isinstance(until, (int, float)):
            checks.append(Check("webtransport-certs", WARN, f"WebTransport: {path} has no validUntil"))
            continue
        date = dt.datetime.fromtimestamp(until, dt.timezone.utc).strftime("%Y-%m-%d")
        if until <= now:
            checks.append(Check("webtransport-certs", WARN, f"WebTransport: certificates ended {date} ({path}); "
                                "the server makes new ones at its next start"))
        else:
            checks.append(Check("webtransport-certs", OK, f"WebTransport: certificates valid until {date}, {n} hashes "
                                f"({path.parent})"))
    if not seen:
        checks.append(Check("webtransport-certs", OK, "WebTransport: no certificates yet; the server makes them "
                            "at its first start with WebTransport"
                            + (" (each user's own, behind the session manager)" if per_user else "")))
    return checks


# `rdp-kit-server link` (the owner, 2026-12-07: "the server really needs a function to dump the two SHAs the web UI
# needs"; "FreeRDP Web is another system, so it may not know the server: print the two with titles"). The page's
# ready link (freerdp-web 20261207.1, hosts.js): index.html#wt=<host:port>&hashes=<sha256,…>&pin=<sha256>[&user=<name>],
# read with URLSearchParams; the fragment never reaches a server. Nothing in it is secret: the hashes and the pin are
# what every client sees when it connects; it names the server's address, so it goes where the address may go.
PAGE = "https://congzhangzh.github.io/freerdp-web/"
SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")
PEM_CERT = re.compile(r"-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----", re.S)


def tls_sha256(pem_text: str) -> str | None:
    """The SHA-256 of a PEM certificate's DER (what FreeRDP's /cert:fingerprint:sha256: and the page's pin take),
    lower-case hex; None for no certificate in it."""
    m = PEM_CERT.search(pem_text)
    if not m:
        return None
    try:
        der = base64.b64decode("".join(m.group(1).split()), validate=True)
    except ValueError:
        return None
    return hashlib.sha256(der).hexdigest()


def live_hashes(data: dict, now: float) -> tuple[list[str], float | None]:
    """The certificate hashes not yet ended (oldest first, as the list keeps them) and the last one's end."""
    out, last = [], None
    for h in data.get("hashes", []):
        if not isinstance(h, dict) or not SHA256.match(str(h.get("sha256", ""))):
            continue
        end = h.get("notAfter")
        if isinstance(end, (int, float)) and end <= now:
            continue
        out.append(h["sha256"].lower())
        if isinstance(end, (int, float)):
            last = end if last is None else max(last, end)
    return out, last


# how long `link` and the end of install wait for a server that is starting (the product owner, 2026-12-22)
WAIT = 30.0
NOT_YET = "The server makes its certificates when it starts, and they aren't there yet. To see why:"


# the end of install, when the link works now (the product owner, 2026-12-22)
LINK_TITLE = "== The link for a browser on another computer (no gateway needed):"
NEXT = "Next: open the ready link above in a browser."


def wait_for(ready, seconds: float | None = None, what: str = "the server to start and make its certificates") -> bool:
    """Wait until ready() says yes, up to `seconds`, with a line that it waits; at once when it is ready."""
    seconds = WAIT if seconds is None else seconds
    if ready():
        return True
    if seconds > 0:
        say(f"Waiting for {what} (up to {seconds:.0f} s) ...")
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        time.sleep(0.5)
        if ready():
            return True
    return False


def made(hashes_json: Path, cert: Path) -> bool:
    """The server has made both certificates the link names."""
    return bool(live_hashes(_read(hashes_json) or {}, time.time())[0]) and cert.exists()


def link_lines(host: str, quic_port: int, hashes_json: Path, cert: Path, user: str = "",
               now: float | None = None, page: str = PAGE,
               stands: tuple[str, str] | None = None) -> tuple[list[str], int]:
    """`link`'s text: each value under its own title, then the ready link; or, without one, the reason and the one
    command that cures it, never "none" (the product owner, 2026-12-22). Exit 0, or 1 when a part is missing.
    stands: (why, command) of what stands between a browser and this server now: the reason when there is no link
    yet, a warning above the link when there is one."""
    now = dt.datetime.now(dt.timezone.utc).timestamp() if now is None else now
    day = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%d")  # noqa: E731
    parts = []
    address = f"{host}:{quic_port}" if quic_port and host else ""
    if address:
        parts += ["WebTransport address:", f"  {address}"]
    data = _read(hashes_json)
    hashes, last = live_hashes(data, now) if data else ([], None)
    if hashes:
        until = f", valid until {day(last)}" if last else ""
        parts += [f"WebTransport certificate SHA-256 ({len(hashes)}{until}; the server renews them; the page takes "
                  "them all, comma-separated):", "  " + ",".join(hashes)]
    try:
        pin = tls_sha256(cert.read_text(encoding="utf-8"))
    except OSError:
        pin = None
    if pin:
        parts += ["RDP server certificate SHA-256 (TLS; with it the page refuses any other certificate, even on the "
                  "first connection):", f"  {pin}"]
    lines = ["What a FreeRDP Web page needs to reach this server, from any computer. Nothing here is secret (every",
             "client sees these when it connects); it names the server's address, so share it where you'd share that.",
             "", *parts, ""] if parts else []
    if address and hashes:
        if not pin:
            lines += [f"The server hasn't made its TLS certificate yet ({cert}), so the link doesn't name it.", ""]
        if stands:
            lines += [stands[0], *([f"  {stands[1]}"] if stands[1] else []), ""]
        values = [("wt", address), ("hashes", ",".join(hashes))] + ([("pin", pin)] if pin else []) + \
                 ([("user", user)] if user else [])
        frag = urllib.parse.urlencode(values, safe=":,[]")
        return [*lines, "Ready link (open it in a browser: it sets the host up; the part after # never leaves the "
                        "browser):", f"  {page}#{frag}"], 0 if pin else 1
    if not quic_port:
        why, command = ("QUIC is off on this server, so a browser reaches it only through a gateway. To turn it on:",
                        f"{TOOL} install --bind <an address browsers reach> --enable-quic")
    elif not host:
        why, command = ("This server has no address browsers reach (an SSH tunnel carries no UDP). Give it one "
                        "(or --web-host <name or IP> when a NAT or a port forward leads here):",
                        f"{TOOL} install --bind <an address browsers reach>")
    else:
        why, command = stands or (NOT_YET, f"{TOOL} doctor")
    return [*lines, f"No link yet. {why}", *([f"  {command}"] if command else [])], 1
