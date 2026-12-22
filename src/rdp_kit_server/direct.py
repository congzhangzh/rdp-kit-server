"""Windows and macOS: QUIC and WebTransport (install --enable-quic, --web-origins, --web-host), where the
service's command line is a list of options, not a unit file (Boss Cong, 2026-12-22: "implement quic for
windows and mac, so all support connect from web directly").

The same switches, defaults and words as on Linux (quic.py, webtransport.py). What differs here:
- one server for everybody, started with the service, so it takes QUIC from its start: no session
  manager, no pre-start list, no first connection over TCP;
- the service runs as SYSTEM (Windows) or root (macOS) and keeps its certificates in that account's
  folder, which only administrators can read: `link` needs those rights and says so.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from rdp_kit_server import TOOL
from rdp_kit_server import listen as lis
from rdp_kit_server import quic as qc
from rdp_kit_server import webtransport as wt
from rdp_kit_server.checks import INFO, Check
from rdp_kit_server.util import Stop, is_admin, run


@dataclass(frozen=True)
class Direct:
    """How the server takes QUIC: its UDP port (0: not at all), the pages let in, the address browsers reach."""
    port: int = 0
    origins: str = ""
    host: str = ""

    def args(self, tcp_port: int) -> list[str]:
        """The server's options; on the TCP port the bare /quic, the one port."""
        if not self.port:
            return []
        web = [f"/quic-web:{self.origins}"] if self.origins else []
        named = [f"/quic-web-host:{self.host}"] if self.origins and self.host else []
        return ["/quic" if self.port == tcp_port else f"/quic:{self.port}", *web, *named]


OFF = Direct()


def _line(options: list[str] | None) -> str:
    """The options as quic.py and webtransport.py read them: the text of a start line."""
    return "ExecStart=server " + " ".join(options or [])


def of(options: list[str] | None) -> Direct:
    """What the service on this computer runs with."""
    text = _line(options)
    return Direct(qc.port_of(text), wt.origins_of(text), wt.host_of(text))


def choose(old, options_now: list[str] | None, listen: lis.Listen, cli: Path, quic: int | None,
           web_origins: str | None, web_host: str | None) -> Direct:
    """The switches with what an update keeps (None: not given), as linux.plan decides them. Every refusal
    comes from here, before anything changes: a server program without QUIC, a page or an address without it."""
    port = (old.quic if old else 0) if quic is None else quic
    if quic is None and old and port == old.port:
        port = qc.ONE_PORT  # the one port follows the TCP port
    port = qc.resolve(port, listen.port)
    for flag, value in (("--web-origins", web_origins), ("--web-host", web_host)):
        if value is not None and not port:
            raise Stop(f"{flag}: WebTransport rides on QUIC: add --enable-quic")
    if not port:
        return OFF
    out = run([str(cli), "/help"], check=False, quiet=True, timeout=20)
    helped = out.stdout + out.stderr
    if not qc.server_has(helped, False):
        raise Stop(qc.MISSING)
    if not wt.server_has(helped):
        raise Stop("--enable-quic: this host's server has no WebTransport (/quic-web): install a newer kit host")
    had = _line(options_now) if old else None
    origins = web_origins or wt.origins_of(had) or wt.DEFAULT_ORIGINS
    binds = lis.of(old).binds if old else ()
    return Direct(port, origins, wt.chosen_host(web_host, had, binds, listen.binds))


def store(record, now: Direct) -> None:
    record.quic = now.port


def changed_line(old_port: int, port: int, tcp_port: int) -> str:
    if not port:
        return "== QUIC: off now"
    return f"== QUIC: on UDP {port} now" + (", the one port with TCP" if port == tcp_port else "")


# the exit code of install's part with the rights: all went well, and it printed the ready link. The part
# without them ends with NEXT then (the product owner, 2026-12-22), so a newcomer doesn't stop at "Installed"
LINK_SHOWN = 10
NEXT = "Next: open the ready link above in a browser."
ADMIN_WINDOWS = "in an administrator's PowerShell (right-click Start > Terminal (Admin))"


def link_command(system: str) -> str:
    """The exact command that shows the link, with the rights it needs."""
    return f"{TOOL} link" if system == "windows" else f"sudo {TOOL} link"


def needs_rights(system: str) -> str:
    """`link` without administrator rights (the product owner, 2026-12-22: the certificates stay as closed
    as they are, and link says plainly what it needs)."""
    how = f"{ADMIN_WINDOWS}, run" if system == "windows" else "run"
    return ("link: the server keeps its certificates where only administrators can read them. "
            f"For the link, {how}:\n  {link_command(system)}")


def link(options: list[str] | None, shadow: Path, user: str, system: str) -> tuple[list[str], int]:
    """`link`: Linux's text (webtransport.link_lines), from the service's options and its account's folder."""
    now = of(options)
    if not (now.port and now.origins):
        return ["link: QUIC is off on this server, so a browser reaches it only through a gateway. To turn it on:",
                f"  {TOOL} install --bind <an address browsers reach> --enable-quic"], 1
    if not is_admin():
        return [needs_rights(system)], 1
    return wt.link_lines(now.host, now.port, shadow / "webtransport" / "hashes.json",
                         shadow / "shadow.crt", user)


def link_after_install(options: list[str] | None, shadow: Path, user: str, system: str,
                       wait: float = 10.0) -> tuple[list[str], bool]:
    """The end of the part of install that has the rights: the ready link itself, once the server has made its
    certificates (at its start), so a newcomer needs no second command. Nothing without WebTransport or
    without an address browsers reach. -> (the lines, whether the link is in them)"""
    now = of(options)
    if not (now.port and now.origins and now.host):
        return [], False
    deadline = time.monotonic() + wait
    while True:
        lines, code = wt.link_lines(now.host, now.port, shadow / "webtransport" / "hashes.json",
                                    shadow / "shadow.crt", user)
        if code == 0:
            return ["", "== The link for a browser on another computer (no gateway needed):", lines[-1]], True
        if time.monotonic() >= deadline:
            return ["", "== The link for a browser isn't ready yet: the server makes its certificates when it starts. "
                    f"Once it runs, {ADMIN_WINDOWS + ': ' if system == 'windows' else ''}{link_command(system)}"], False
        time.sleep(0.5)


def doctor_checks(where: lis.Listen, options: list[str] | None, shadow: Path, system: str) -> list[Check]:
    """doctor's QUIC and WebTransport lines, Linux's words; the certificates only with the rights to read them."""
    now = of(options)
    checks = qc.doctor_checks(where, now.port, first=qc.FIRST_NOW)
    admin = is_admin()
    checks += [c for c in wt.doctor_checks(now.port, now.origins, [shadow / "webtransport" / "hashes.json"],
                                                 host=now.host, per_user=False)
               if admin or c.id != "webtransport-certs"]
    if now.port and now.origins and not admin:
        checks.append(Check("webtransport-certs", INFO, "WebTransport: only administrators can read the server's "
                            "certificates, so they weren't checked", f"{link_command(system)}"
                            + (f"   ({ADMIN_WINDOWS})" if system == "windows" else "")))
    return checks
