"""Linux: install --open-firewall lets the server's port in through the firewall that is running
(firewalld or ufw), opt-in only, as on Windows and macOS (C9; Boss Cong: "do not auto enable it").

firewalld: the port in its default zone, permanent and now. ufw: an allow rule for each bound
address other computers reach (any for 0.0.0.0 or ::; a loopback one in a list needs none). TCP, and
UDP with --enable-udp. Each command that opens has its closing command recorded, so uninstall
removes exactly what install added. A loopback address or a socket has nothing to open. Root is
needed: the session manager's install has it; a user-unit install (no root) prints the commands
instead.
"""

from __future__ import annotations

from rdp_kit_server import listen as lis
from rdp_kit_server import quic as qc
from rdp_kit_server.util import run, say

KIND = "firewall-linux"


def active() -> str | None:
    """firewalld or ufw, the one that is running; None for neither (or no tool to ask)."""
    out = run(["firewall-cmd", "--state"], check=False, quiet=True)
    if out.returncode == 0 and out.stdout.strip() == "running":
        return "firewalld"
    out = run(["ufw", "status"], check=False, quiet=True)
    if out.returncode == 0 and "Status: active" in out.stdout:
        return "ufw"
    return None


def default_zone() -> str:
    out = run(["firewall-cmd", "--get-default-zone"], check=False, quiet=True)
    return out.stdout.strip() or "public"


def commands(kind: str, listen: lis.Listen, udp: bool, zone: str = "",
             quic: int = 0) -> tuple[list[list[str]], list[list[str]]]:
    """(the commands that open, the commands that close) for this listener, and QUIC's UDP port
    (install --enable-quic); firewalld's in the zone named (its default zone, so uninstall closes it
    in the same one)."""
    ports = [("tcp", listen.port)] + ([("udp", listen.port)] if udp else []) + ([("udp", quic)] if quic else [])
    if quic and quic == listen.port:  # the one port (quic.py): older clients still dial OLD_PORT
        ports.append(("udp", qc.OLD_PORT))
    ports = list(dict.fromkeys(ports))  # RDP's UDP and QUIC on one port: once
    return _port_commands(kind, listen, ports, zone)


def _port_commands(kind: str, listen: lis.Listen, ports: list[tuple[str, int]],
                   zone: str) -> tuple[list[list[str]], list[list[str]]]:
    opens, closes = [], []
    for proto, number in ports:
        if kind == "firewalld":
            port, z = f"{number}/{proto}", f"--zone={zone or 'public'}"
            opens += [["firewall-cmd", z, "--permanent", f"--add-port={port}"],
                      ["firewall-cmd", z, f"--add-port={port}"]]
            closes += [["firewall-cmd", z, "--permanent", f"--remove-port={port}"],
                       ["firewall-cmd", z, f"--remove-port={port}"]]
        else:  # one rule per address other computers reach (a loopback one needs none)
            for address in listen.reachable():
                to = "any" if address in lis.EVERY else address
                rule = ["proto", proto, "to", to, "port", str(number)]
                opens.append(["ufw", "allow", *rule])
                closes.append(["ufw", "delete", "allow", *rule])
    return opens, closes


def hint(listen: lis.Listen, udp: bool, kind: str | None = None, quic: int = 0) -> str | None:
    """The commands to run by hand (with sudo), for an install that has no root; None when there's
    nothing to open."""
    kind = kind or active()
    if not kind or listen.local():
        return None
    opens, _ = commands(kind, listen, udp, default_zone() if kind == "firewalld" else "", quic)
    return " && ".join("sudo " + " ".join(c) for c in opens)


def quic_hint(listen: lis.Listen, port: int, kind: str | None = None) -> str | None:
    """QUIC's UDP port alone, as hint() says it (doctor's QUIC line); None when there's nothing to open."""
    kind = kind or active()
    if not kind or listen.local():
        return None
    ports = [("udp", port)] + ([("udp", qc.OLD_PORT)] if port == listen.port else [])  # older clients
    opens, _ = _port_commands(kind, listen, ports, default_zone() if kind == "firewalld" else "")
    return " && ".join("sudo " + " ".join(c) for c in opens)


def quic_words(listen: lis.Listen, udp: bool, quic: int) -> str:
    """What the firewall lets in for QUIC, after the port's own words."""
    if not quic:
        return ""
    if quic != listen.port:
        return f", and UDP {quic} for QUIC"
    return (", QUIC on that UDP too" if udp else f", and UDP {quic} for QUIC") + \
        f", and UDP {qc.OLD_PORT} for older clients' QUIC"


def open_port(record, listen: lis.Listen, udp: bool, quic: int = 0) -> None:
    """As root: open the port in the firewall that runs, and record how to close it. Whatever an
    earlier install opened is closed first (the listener may have moved)."""
    close_recorded(record)
    if listen.local():
        say(f"== --open-firewall: nothing to open, the server listens on {listen.text()} only")
        return
    kind = active()
    if not kind:  # a firewall that isn't running is never touched
        say("== --open-firewall: no firewall runs here (firewalld, ufw): nothing to open")
        return
    zone = default_zone() if kind == "firewalld" else ""
    opens, closes = commands(kind, listen, udp, zone, quic)
    where = f" in its zone {zone}" if zone else ""
    say(f"== {kind}: letting port {listen.port} in{where} ({'TCP and UDP' if udp else 'TCP'})"
        + quic_words(listen, udp, quic))
    record.add(KIND, tool=kind, zone=zone, close=closes)
    for cmd in opens:
        run(cmd)


def close_recorded(record) -> None:
    for item in [i for i in record.items if i["kind"] == KIND]:
        undo(item)
        record.items.remove(item)
    record.save()


def undo(item: dict) -> None:
    say(f"== {item['tool']}: closing what install opened")
    for cmd in item["close"]:
        run(cmd, check=False, quiet=True)
