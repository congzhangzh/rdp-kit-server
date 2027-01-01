"""Windows: freerdp-shadow-service, as the kit's host README and the site do it.

The server is copied to %ProgramFiles%\\rdp-kit-server\\server first: the service runs as
SYSTEM, so its programs must not stay where a user can change them (uv's cache).
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from rdp_kit_server import TOOL, certpair, codecs, direct, previous, settings
from rdp_kit_server import listen as lis
from rdp_kit_server import record as rec
from rdp_kit_server.bundle import Server, manifest_version
from rdp_kit_server.checks import FIX, INFO, OFF, OK, WARN, Check
from rdp_kit_server.util import Stop, copy_server, listens, remove_tree, run, say, wait_listens

SERVICE = "FreeRDPShadow"
SERVICE_KEY = rf"SYSTEM\CurrentControlSet\Services\{SERVICE}"
# the server's camera (FreeRDP server/shadow/camera): on by default on Windows, as "FreeRDP Camera"
# through MFCreateVirtualCamera, which Windows has from build 22000 (Windows 11, Windows Server
# 2025; Server 2022, build 20348, has none: camera/win/sink_win.c); off with this in its
# environment (shadow_camera.c), which the service passes on to the server it starts
# (shadow_service.c: CreateProcessAsUserW with no environment of its own, so the service's, which
# the service manager reads from the service key's Environment value)
CAMERA_MIN_BUILD = 22000
CAMERA_OFF = "FREERDP_SHADOW_CAMERA_SINK=off"


def windows_build() -> int:
    """This Windows' real build number (platform_version: not the one a program is shown)."""
    if sys.platform != "win32":
        return 0
    return sys.getwindowsversion().platform_version[2]


def camera_line(build: int) -> str:
    """What --enable-camera means here (the product owner's words, 13a, 13b): nothing to install,
    the server does it; before build 22000 install stops with this (D1)."""
    if build >= CAMERA_MIN_BUILD:
        return ('--enable-camera: the camera is already on here: a client\'s camera shows up in apps on this '
                'computer as "FreeRDP Camera"')
    return (f"--enable-camera: this Windows (build {build}) has no virtual cameras, so a client's camera can't "
            f"show up here: that needs Windows 11 or Windows Server 2025 (build {CAMERA_MIN_BUILD} or later). "
            "Leave --enable-camera out to install without it.")


def service_environment() -> list[str]:
    """The service key's Environment value (the service manager gives it to the service)."""
    if sys.platform != "win32":
        return []
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, SERVICE_KEY) as key:
            return list(winreg.QueryValueEx(key, "Environment")[0] or [])
    except OSError:
        return []


def set_camera_off(off: bool) -> None:
    """--disable-camera: CAMERA_OFF in the service's environment (or out of it), then the service
    restarted, so the server it starts has it. The value goes with the service when it is removed."""
    import winreg

    now = service_environment()
    want = [v for v in now if not v.startswith("FREERDP_SHADOW_CAMERA_SINK=")] + ([CAMERA_OFF] if off else [])
    if want == now:
        return
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, SERVICE_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if want:
            winreg.SetValueEx(key, "Environment", 0, winreg.REG_MULTI_SZ, want)
        else:
            winreg.DeleteValue(key, "Environment")
    say("== the server's camera: off" if off else "== the server's camera: on")
    run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", f"Restart-Service -Name {SERVICE} -Force"])


def service_command(qc: str | None = None) -> str:
    """The FreeRDPShadow service's command line, from `sc.exe qc` (BINARY_PATH_NAME); "" when it
    can't be read."""
    if qc is None:
        out = run(["sc.exe", "qc", SERVICE], check=False, quiet=True)
        qc = out.stdout if out.returncode == 0 else ""
    for line in qc.splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "BINARY_PATH_NAME":
            return value.strip()
    return ""


def service_binary(qc: str | None = None) -> str | None:
    """The program of the FreeRDPShadow service (quoted or not, its arguments after it); None when
    it can't be read."""
    value = service_command(qc)
    if value:
        if value.startswith('"'):
            return value[1:].split('"', 1)[0] or None
        lower = value.lower()
        return value[:lower.index(".exe") + 4] if ".exe" in lower else value.split()[0]
    return None


KIT_SERVICE_EXE = "freerdp-shadow-service.exe"


def established_on(port: int, netstat: str | None = None) -> bool:
    """A TCP connection is established on this local port (netstat -an -p TCP)."""
    if netstat is None:
        netstat = run(["netstat", "-an", "-p", "TCP"], check=False, quiet=True).stdout
    for line in netstat.splitlines():
        fields = line.split()
        if len(fields) >= 4 and fields[0] == "TCP" and fields[-1] == "ESTABLISHED" and \
                fields[1].rsplit(":", 1)[-1] == str(port):
            return True
    return False


def take_over_service(qc: str | None = None) -> None:
    """The kit's own FreeRDPShadow, installed by hand (its program is the kit's
    freerdp-shadow-service.exe): removed with its own uninstall, unless a client is connected
    (the release manager, 2026-12-01: never a live session). Anything else is refused with the
    exact command. Its folder (in Downloads, say) is left: it isn't ours."""
    command = service_command(qc)
    exe = service_binary(qc)
    if not exe or re.split(r"[\\/]", exe)[-1].lower() != KIT_SERVICE_EXE:
        raise Stop(foreign_service(exe))
    port = re.search(r"/port:(\d+)", command)
    number = int(port[1]) if port else 3388
    if established_on(number):
        raise Stop(f"the kit's own {SERVICE}, installed here by hand ({exe}), has a client connected on port "
                   f"{number}: disconnect, then run install again (it replaces that server then)")
    if Path(exe).exists():
        remove_service(exe)
    if service_exists():
        run(["sc.exe", "stop", SERVICE], check=False, quiet=True)
        run(["sc.exe", "delete", SERVICE], check=False, quiet=True)
    if service_exists():
        raise Stop(f"the kit's own {SERVICE} ({exe}) could not be removed: {foreign_service(exe)}")
    import time
    for _ in range(20):  # its server lets the port go once it has exited
        if not listens(number):
            break
        time.sleep(0.5)
    say(f"== replaced the kit's own {SERVICE}, installed here by hand ({exe}; its folder is left as it is)")


def foreign_service(exe: str | None) -> str:
    """The refusal for a FreeRDPShadow rdp-kit-server didn't install, with the exact command."""
    if exe:
        return (f"a {SERVICE} service is already installed, but not by rdp-kit-server ({exe}). Remove it "
                f'first, in an administrator PowerShell:\n  & "{exe}" uninstall\nthen run: {TOOL} install')
    return (f"a {SERVICE} service is already installed, but not by rdp-kit-server. `sc.exe qc {SERVICE}` shows "
            "where it is (BINARY_PATH_NAME); run that program with \"uninstall\" in an administrator "
            f"PowerShell, then run: {TOOL} install")


def program_dir() -> Path:
    return Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "rdp-kit-server"


def server_dir() -> Path:
    return program_dir() / "server"


def logs_dir() -> Path:
    return rec.system_dir() / "logs"


def record_dir(mode: str) -> Path:
    return rec.system_dir()


def needs_admin(mode: str) -> bool:
    return True


def why_admin(mode: str, port: int, headless_user: str | None) -> list[str]:
    return [f"copy the server to {server_dir()}",
            f"add the service {SERVICE} (it may send Ctrl+Alt+Del; uninstall puts that back)",
            "keep a record of what it added (so uninstall removes exactly that)"]

# --open-firewall (never by default; the product owner's v2, 2026-12-01): one inbound rule per
# protocol under this name, for the bound address and the Private and Domain profiles only (never
# Public: a café's Wi-Fi); uninstall deletes the rules by this name
FIREWALL_RULE = f"rdp-kit-server {SERVICE}"


def server_args(port: int, video: codecs.Video | None = None, listen: lis.Listen | None = None,
                udp: bool = False) -> list[str]:
    """The site's options (install.json "windows") with the listener, the codecs chosen (H.264
    stays at 4:2:0 here: codecs.args) and RDP's UDP transport when asked."""
    listen = listen or lis.Listen(port=port)
    return [f"/bind-address:{listen.server_list()}", f"/port:{listen.port}",
            *codecs.args(video or codecs.Video(), "windows"), *(["/multitransport"] if udp else [])]


def firewall_ports(listen: lis.Listen, udp: bool, quic: int = 0) -> list[tuple[str, int]]:
    """What the rule lets in: TCP, and the UDP of RDP's own transport and of QUIC (one port for all: once)."""
    return [("TCP", listen.port), *(("UDP", port) for port in dict.fromkeys(
        [*([listen.port] if udp else []), *([quic] if quic else [])]))]


def firewall_words(listen: lis.Listen, udp: bool, quic: int = 0) -> str:
    """`TCP port 3388`, `TCP and UDP port 3388`, `TCP port 3388 and UDP port 4433`."""
    udp_ports = [port for proto, port in firewall_ports(listen, udp, quic) if proto == "UDP"]
    if udp_ports[:1] == [listen.port]:
        return " and ".join([f"TCP and UDP port {listen.port}", *(f"UDP port {port}" for port in udp_ports[1:])])
    return " and ".join([f"TCP port {listen.port}", *(f"UDP port {port}" for port in udp_ports)])


def firewall_commands(listen: lis.Listen, udp: bool, quic: int = 0) -> list[list[str]]:
    # netsh's localip takes a comma list: the addresses other computers reach (any for 0.0.0.0, ::)
    reach = listen.reachable()
    local = "any" if any(a in lis.EVERY for a in reach) else ",".join(reach)
    return [["netsh", "advfirewall", "firewall", "add", "rule", f"name={FIREWALL_RULE}", "dir=in",
             "action=allow", f"protocol={proto}", f"localport={port}", f"localip={local}",
             "profile=private,domain"] for proto, port in firewall_ports(listen, udp, quic)]


def firewall_delete() -> list[str]:
    return ["netsh", "advfirewall", "firewall", "delete", "rule", f"name={FIREWALL_RULE}"]


def has_firewall_rule() -> bool:
    return run(["netsh", "advfirewall", "firewall", "show", "rule", f"name={FIREWALL_RULE}"],
               check=False, quiet=True).returncode == 0


def networks(address: str) -> list[tuple[str, str]]:
    """The adapters that hold this address (0.0.0.0, ::: every connected one), each with what Windows makes of
    its network: Private, DomainAuthenticated, Public, or "none" (the networks of some virtual adapters have no
    category at all). Empty when Windows doesn't say."""
    if address in lis.EVERY:
        family = " -AddressFamily IPv4" if address == "0.0.0.0" else ""
        which = (f"Get-NetIPAddress{family} -AddressState Preferred -ErrorAction SilentlyContinue | Where-Object "
                 "{ $_.IPAddress -notmatch '^(127\\.|169\\.254\\.|::1$|fe80:)' }")
    else:
        which = f"Get-NetIPAddress -IPAddress '{address}' -ErrorAction SilentlyContinue"
    ask = (which + " | ForEach-Object { $n = Get-NetConnectionProfile -InterfaceIndex $_.InterfaceIndex "
           "-ErrorAction SilentlyContinue | Select-Object -First 1; "
           "\"$(if ($n) { $n.NetworkCategory } else { 'none' })|$($_.InterfaceAlias)\" }")
    out = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ask],
              check=False, quiet=True, timeout=30)
    found = []
    for line in (out.stdout or "").splitlines():
        kind, _, name = line.strip().partition("|")
        if kind in ("Private", "DomainAuthenticated", "Public", "none") and name and (name, kind) not in found:
            found.append((name, kind))
    return found


def ps_quoted(text: str) -> str:
    """Inside a PowerShell '...': a quote is written twice (PowerShell takes the curly ones for quotes too)."""
    return re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", text)


def firewall_checks(record: rec.Record, listen: lis.Listen) -> list[Check]:
    """doctor's and install's lines about Windows Firewall (the product owner, 2026-12-22): never opened
    unasked, never a wider rule, never the network's kind changed by us."""
    if listen.local():
        return []
    quic = record.quic
    if not has_firewall_rule():
        if quic:
            return [Check("firewall-rule", WARN, f"Windows Firewall may block UDP {quic}: browsers then can't connect.",
                          f"To let it in: {TOOL} install --enable-quic{'' if quic == listen.port else f'={quic}'} "
                          "--open-firewall (as administrator)")]
        return [Check("firewall-rule", INFO, f"no Windows Firewall rule of rdp-kit-server lets port "
                      f"{listen.port} in: other computers may be blocked",
                      f"{TOOL} install --bind {listen.bind} --open-firewall"  # the record's own list
                      + (" --enable-udp" if record.udp else ""))]
    return network_checks(listen)


def network_checks(listen: lis.Listen) -> list[Check]:
    """A network the rule doesn't cover (it covers private and domain ones only), in words for a person (the
    product owner, 2026-12-22): the Settings page first, the command for an adapter that has no page there.
    Said, never changed by us."""
    checks = []
    reach = listen.reachable()
    for address in reach:
        found = networks(address)
        every = address in lis.EVERY
        # one network lets others in: a second one that doesn't may be meant so (a VPN, a virtual machine's)
        some = any(kind not in ("Public", "none") for _, kind in found)
        for name, kind in found if every else found[:1]:
            if kind == "Public":
                named = every and len(found) > 1
                network = f"the network of {name}" if named else "this network"
                there = " there" if named else ""
                at = f" at {address}" if len(reach) > 1 else ""
                checks.append(Check(
                    "firewall-public", INFO if some else WARN, f"Windows treats {network} as public, so other "
                    f"computers{there} can't reach this server{at}. If it is your own network, set it to Private: "
                    "Settings > Network & internet > (your network) > Private network.",
                    f"(or, for {name}, in an administrator's PowerShell: "
                    f"Set-NetConnectionProfile -InterfaceAlias '{ps_quoted(name)}' -NetworkCategory Private)"))
            elif kind == "none" and not some:
                where = name if every else f"{address} ({name})"
                checks.append(Check(
                    "firewall-no-category", WARN, f"Windows gives the network of {where} no category, and the "
                    "firewall rule covers private and domain networks only: other computers may not reach this "
                    f"server{f' at {address}' if len(reach) > 1 else ''}."))
    return checks


def install_hints(record: rec.Record) -> list[Check]:
    """What install says at its end: with QUIC, what may keep browsers out; without it, still a network that
    the rule asked for with --open-firewall doesn't cover."""
    listen = lis.of(record)
    if record.quic:
        return firewall_checks(record, listen)
    return network_checks(listen) if not listen.local() and has_firewall_rule() else []


def service_exists() -> bool:
    return run(["sc.exe", "query", SERVICE], check=False, quiet=True).returncode == 0


def service_state() -> str:
    out = run(["sc.exe", "query", SERVICE], check=False, quiet=True)
    if out.returncode != 0:
        return "missing"
    for line in out.stdout.splitlines():
        if "STATE" in line:
            return line.split()[-1].lower()  # RUNNING, STOPPED...
    return "unknown"


def service_pid() -> int:
    """The service's process (sc queryex: PID), 0 when it isn't running."""
    out = run(["sc.exe", "queryex", SERVICE], check=False, quiet=True)
    for line in out.stdout.splitlines():
        name, _, value = line.partition(":")
        if name.strip() == "PID":
            try:
                return int(value.strip())
            except ValueError:
                return 0
    return 0


def wait_gone(pid: int, seconds: float = 15) -> bool:
    """True once the process has exited. The service reports STOPPED from its own service_main
    (shadow_service.c), a moment before its process ends and lets go of its .exe, and
    `freerdp-shadow-service uninstall` waits only for STOPPED."""
    if not pid or sys.platform != "win32":
        return True
    import ctypes

    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:  # gone already (or never ours to see)
        return True
    try:
        return kernel32.WaitForSingleObject(ctypes.c_void_p(handle), int(seconds * 1000)) == 0  # WAIT_OBJECT_0
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def remove_service(exe: Path | str) -> None:
    """The service stopped and removed, and its process gone, so its folder can move."""
    pid = service_pid()
    run([str(exe), "uninstall"], check=False)
    wait_gone(pid)


def system_roaming() -> Path:
    """SYSTEM's %APPDATA%, where the service's server keeps its TLS certificate."""
    windir = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
    return Path(windir) / "System32" / "config" / "systemprofile" / "AppData" / "Roaming"


def shadow_dir() -> Path:
    """The server's own folder there: its TLS certificate, and its WebTransport certificates."""
    return system_roaming() / "FreeRDP" / "shadow"


def link(record: rec.Record, user: str) -> tuple[list[str], int]:
    """`link` (cli.py): what a browser needs to reach this server directly."""
    return direct.link(options_of(service_command()), shadow_dir(), user, "windows")


def link_after_install(record: rec.Record, user: str) -> tuple[list[str], bool]:
    return direct.link_after_install(options_of(service_command()), shadow_dir(), user, "windows")


def cert_folder(mode: str, user: str | None = None) -> tuple[Path | None, bool]:
    """SYSTEM's folder with the certificate and key; only an administrator can look into it."""
    return shadow_dir(), False


SERVICE_FILE = "service.txt"  # previous/: the service's command line as it was


def options_of(command: str) -> list[str] | None:
    """The shadow server's options in the service's command line (freerdp-shadow-service's
    `"<exe>" run [--log <dir>] -- <options>`, each part quoted only when it has a space: its
    append_quoted); None when the line isn't that."""
    words = _split(command)
    if "--" not in words or len(words) < 3 or words[1] != "run":
        return None
    return words[words.index("--") + 1:]


def _split(command: str) -> list[str]:
    """Windows' command-line words as the service wrote them: a part with a space is in double quotes."""
    return [m[1] if m[1] is not None else m[2] for m in re.finditer(r'"([^"]*)"|(\S+)', command)]


def connected_count(port: int, netstat: str | None = None) -> int:
    if netstat is None:
        netstat = run(["netstat", "-an", "-p", "TCP"], check=False, quiet=True).stdout
    return sum(1 for line in netstat.splitlines()
               if (f := line.split()) and len(f) >= 4 and f[0] == "TCP" and f[-1] == "ESTABLISHED"
               and f[1].rsplit(":", 1)[-1] == str(port))


@dataclass
class Plan:
    """What install would do here, decided before anything changes (see linux.Plan)."""
    mode: str
    folder: Path
    server: Server
    old: rec.Record | None
    old_bytes: bytes
    hand: bool
    listen: lis.Listen
    udp: bool
    chosen: codecs.Video
    firewall: bool | None
    had_rule: bool
    command_now: str
    options: list[str]
    clients: int
    keeps_previous: bool
    unchanged: bool = False  # nothing would change: install says so and restarts nothing
    camera_off: bool = False
    quic: int = 0  # the UDP port the server takes QUIC on (its options are in options)


def plan(mode: str, port: int, server: Server, headless_user: str | None = None,
         for_user: str | None = None, video: dict | None = None, listen: lis.Listen | None = None,
         udp: bool | None = None, firewall: bool | None = None, camera: bool | None = None,
         quic: int | None = None, web_origins: str | None = None, web_host: str | None = None) -> Plan:
    """listen: --bind/--port (None: an update keeps its own; port is the old signature's);
    udp: --enable-udp/--disable-udp, None keeps; firewall: --open-firewall (True) adds the rule;
    quic, web_origins, web_host: direct.choose.
    Read-only: every refusal comes from here."""
    folder = record_dir(mode)
    old = rec.load(folder)
    chosen = codecs.merged(codecs.of(old) if old else None, video or {})
    listen = listen or (lis.of(old) if old else lis.Listen(port=port))
    udp = (old.udp if old else False) if udp is None else udp
    certpair.stop_install(*cert_folder(mode))
    camera_off = (old.camera_off if old else False) if camera is None else not camera
    had_rule = bool(old) and any(i["kind"] == "firewall" for i in old.items)
    target = server_dir()
    hand = False
    command = service_command() if service_exists() else ""
    if not old:
        if command:
            exe = service_binary()
            if not exe or re.split(r"[\\/]", exe)[-1].lower() != KIT_SERVICE_EXE:
                raise Stop(foreign_service(exe))
            hand = True
        if target.exists():
            raise Stop(f"{target} is there, but rdp-kit-server did not put it there: remove it first")
        if not hand and listens(listen.port, host=listen.probe_host()):
            raise Stop(f"something already listens on {listen.text()}. Stop it, or choose another "
                       f"port: {TOOL} install --port <port> (never 3389)")
    kept = previous.server_of(target)
    if old and kept.exists() and not (kept / rec.MARKER).exists() and any(kept.iterdir()):
        raise Stop(f"{kept} is there, and rdp-kit-server did not put it there: move it away, then "
                   f"run {TOOL} install again")
    quic_on = direct.choose(old, options_of(command) if command else None, listen,
                            server.path / "freerdp-shadow-cli.exe", quic, web_origins, web_host)
    options = server_args(listen.port, chosen, listen, udp) + quic_on.args(listen.port)
    unchanged = bool(old) and previous.same_server(old, server, target, server.path) \
        and bool(command) and options_of(command) == options and lis.of(old) == listen and old.udp == udp \
        and old.quic == quic_on.port \
        and codecs.of(old) == chosen and not (firewall and not had_rule) and old.camera_off == camera_off \
        and (CAMERA_OFF in service_environment()) == camera_off and service_state() == "running"
    return Plan(mode, folder, server, old, old.path.read_bytes() if old and old.path else b"", hand, listen, udp,
                chosen, firewall, had_rule, command, options,
                connected_count(lis.of(old).port) if old and not unchanged else 0,
                bool(old) and (target / rec.MARKER).exists(), unchanged, camera_off, quic_on.port)


def install(mode: str, port: int, server: Server, headless_user: str | None = None,
            for_user: str | None = None, video: dict | None = None, listen: lis.Listen | None = None,
            udp: bool | None = None, firewall: bool | None = None, camera: bool | None = None,
            quic: int | None = None, web_origins: str | None = None, web_host: str | None = None) -> rec.Record:
    return apply(plan(mode, port, server, headless_user, for_user, video, listen, udp, firewall, camera,
                      quic, web_origins, web_host))


def apply(p: Plan) -> rec.Record:
    if p.unchanged and p.old:  # the same server and settings, running: no restart, nothing written
        say(previous.nothing_to_change(p.old))
        return p.old
    old, server, listen, udp, chosen = p.old, p.server, p.listen, p.udp, p.chosen
    port = listen.port
    target = server_dir()
    if not old:
        if p.hand:
            take_over_service()
        record = rec.new(p.folder, mode=p.mode, port=port, server_version=server.version,
                         kit_release=server.kit_release, udp=udp, quic=p.quic)
        lis.store(record, listen)
        codecs.store(record, chosen)
        record.save()
    else:
        record = old
        say(f"== updating {old.server_version} (kit {old.kit_release}) to {server.version} "
            f"(kit {server.kit_release})")
        if old.quic:
            say(previous.QUIC_UNCOUNTED)
        if service_exists():
            remove_service(target / "freerdp-shadow-service.exe")
        record.items = [i for i in record.items if i["kind"] != "service"]
        if codecs.of(old) != chosen:
            say(f"== {codecs.summary(chosen, 'windows')} now")
        if codecs.migrated_line(old, "windows"):  # 20261130.14's --max-chroma / --max-bit-depth, once
            say(f"== {codecs.migrated_line(old, 'windows')}")
        if lis.of(old) != listen:
            say(f"== it listened on {lis.of(old).text()}, now on {listen.text()}")
        if old.udp != udp:
            say("== UDP: offered now" if udp else "== UDP: off now")
        if old.quic != p.quic:
            say(direct.changed_line(old.quic, p.quic, listen.port))
        # the way back: the server as it is, the service's command line and the record, kept first
        try:
            previous.keep(p.folder, target, p.old_bytes, p.command_now.encode("utf-8"), SERVICE_FILE, old,
                          server.version, server.kit_release)
        except OSError as e:  # nothing of the new version is here yet: the server as it was, running again
            _service_back(target, p.command_now, old)
            raise Stop(in_use(target, e, old.server_version, holders(target))) from e
        record.updating_to(server.version, server.kit_release)
        lis.store(record, listen)
        record.udp = udp
        record.quic = p.quic
        codecs.store(record, chosen)
        record.save()

    def done(kind: str, **what) -> None:
        if not any(i["kind"] == kind and all(i.get(k) == v for k, v in what.items())
                   for i in record.items):
            record.add(kind, **what)

    if not program_dir().exists():
        program_dir().mkdir(parents=True)
        done("emptydir", path=str(program_dir()))
    say(f"== {target}")
    copy_server(server.path, target)
    done("dir", path=str(target))
    logs_dir().mkdir(parents=True, exist_ok=True)
    done("logs", path=str(logs_dir()))

    # the service runs as SYSTEM: the server makes its certificate in SYSTEM's own profile
    for kind, path in rec.state_items(system_roaming(), shadow_dir()):
        done(kind, path=path)

    say(f"== the service {SERVICE}")
    record.add("service", name=SERVICE, exe=str(target / "freerdp-shadow-service.exe"))
    run([str(target / "freerdp-shadow-service.exe"), "install", "--log", str(logs_dir()),
         "--allow-sas", "--", *p.options])
    if p.firewall or p.had_rule:  # an update keeps a rule it made, for the listener it has now
        _open_firewall(record, listen, udp, p.quic)
    if p.camera_off:  # the service was installed afresh just now: its environment is new too
        set_camera_off(True)
    if record.camera_off != p.camera_off:
        record.camera_off = p.camera_off
        record.save()
    if not wait_listens(port, 20, host=listen.probe_host()):
        raise Stop(f"the service {SERVICE} started but does not listen on {listen.text()}: "
                   f"see {logs_dir()}")
    return record


def describe(p: Plan) -> list[str]:
    """install --dry-run on Windows (the product owner's headings, A1-A7)."""
    from rdp_kit_server.previous import DRY_FIRST, DRY_LAST, DRY_NOW, UNTOUCHED

    old, target = p.old, server_dir()
    out = [DRY_FIRST, ""]
    if old:
        out.append(f"1. Server: FreeRDP {old.server_version} (kit {old.kit_release}) → {p.server.version} "
                   f"(kit {p.server.kit_release})")
    else:
        out.append(f"1. Server: FreeRDP {p.server.version} (kit {p.server.kit_release}), new here")
    out += previous.tree_lines(target, p.server.path)
    if p.keeps_previous:
        out.append(f"   The version you have now is kept: `{TOOL} rollback` brings it back.")
    out += ["", "2. The service's settings (its command line)", f"   the service {SERVICE}"]
    now = options_of(p.command_now) if p.command_now else None
    if now == p.options:
        out.append("   no change")
    else:
        if now is not None:
            out.append(f"   - {' '.join(now)}")
        out.append(f"   + {' '.join(p.options)}")
    out += ["", "3. Setting files beside the service", "   none", "",
            "4. Your saved choices",
            *previous.record_lines(old, p.server, p.listen, p.udp, p.chosen, rec.path_in(p.folder), system="windows",
                                  quic=p.quic),
            "", "5. Other changes (groups, camera, firewall)"]
    if p.hand:
        out.append(f"   the kit's own {SERVICE}, installed by hand, is removed with its own uninstall")
    if p.camera_off != bool(old and old.camera_off):  # the product owner's words (14)
        out.append(f"   the server's camera: off ({CAMERA_OFF} in the service's environment)" if p.camera_off
                   else "   the server's camera: on again (the default here)")
    if p.firewall or p.had_rule:
        if p.listen.local():
            out.append("   firewall: nothing to open (the server listens on this computer only)")
        elif not p.had_rule or (old and (lis.of(old) != p.listen or old.udp != p.udp
                                              or old.quic != p.quic)):
            out.append(f"   firewall: {FIREWALL_RULE}, {firewall_words(p.listen, p.udp, p.quic)} let in, "
                       "Private and Domain networks only")
    if out[-1].startswith("5."):
        out.append("   none")
    out += ["", "6. Connected clients and sessions"]
    if p.unchanged:
        out.append(previous.DRY_NOTHING)
    elif old:
        out.append(f"   restarts the service {SERVICE}")
        if p.clients:
            out.append(f"   {previous.clients_now(p.clients)}")
        if old.quic:
            out.append(f"   {previous.QUIC_UNCOUNTED}")
        out += [f"   {UNTOUCHED}", f"   {DRY_NOW}"]
    else:
        out.append(f"   starts the service {SERVICE}")
    out += ["", "7. The way back"]
    if p.keeps_previous and old:
        out.append(f"   `{TOOL} rollback` would bring back FreeRDP {old.server_version} (kit {old.kit_release}), "
                   "as it is now.")
    elif old:
        out.append(f"   {target} has no {rec.MARKER}: nothing whole to keep, so no way back after this update.")
    else:
        out.append(f"   a first install: `{TOOL} uninstall` removes it again.")
    return [*out, "", DRY_LAST]


# --- rollback ------------------------------------------------------------------------------


@dataclass
class Back:
    mode: str
    live: rec.Record
    live_bytes: bytes
    live_command: str
    kept: previous.Kept
    kept_options: list[str]
    rule_moves: bool  # the firewall rule: closed, or opened again for the kept listener
    clients: int
    warning: str = ""  # the certificate and its key (certpair.before_rollback)

    def reach(self) -> tuple[rec.Record, rec.Record]:
        """Where the server listens now, and where it would after going back: what the two command lines say."""
        return previous.served(self.live, _split(self.live_command)), \
            previous.served(self.kept.record, _split(self.kept.service.decode("utf-8", "replace")))


def back_plan(mode: str) -> Back:
    folder = record_dir(mode)
    live = rec.load(folder)
    if not live or not live.path:
        raise Stop(f"rdp-kit-server hasn't installed anything here, so there is nothing to go back to.\n"
                   f"{previous.NOTHING}")
    kept, why = previous.load(folder, server_dir())
    kept = previous.check(kept, why, live)
    options = options_of(kept.service.decode("utf-8", "replace"))
    if options is None:
        raise Stop(f"The kept version is incomplete (its service's command line can't be read), so going back "
                   f"could break the server. To install it fresh: {previous.older_install(kept.record.tool_version)}"
                   f"\n{previous.NOTHING}")
    live_rule = any(i["kind"] == "firewall" for i in live.items)
    kept_rule = any(i["kind"] == "firewall" for i in kept.record.items)
    moves = live_rule != kept_rule or (kept_rule and (lis.of(live) != lis.of(kept.record)
                                                       or live.udp != kept.record.udp
                                                       or live.quic != kept.record.quic))
    return Back(mode, live, live.path.read_bytes(), service_command(), kept, options, moves,
                clients(live), certpair.before_rollback(*cert_folder(mode)))


def rollback(b: Back) -> rec.Record:
    """As an administrator: the kept version back, the newer one kept in its place."""
    kept = b.kept.record
    target = server_dir()
    if b.warning:
        say(b.warning)
    if b.clients:
        previous.going_back_ok(b.clients)
    try:  # what needs room on the disk, before the stop
        notes = previous.prepare_back(b.kept, b.live_bytes, b.live_command.encode("utf-8"), b.live)
    except OSError as e:
        raise Stop(f"{e}\n{previous.NOTHING}") from e
    say(f"== Stopping the server and bringing back FreeRDP {kept.server_version} (kit {kept.kit_release})…")
    if service_exists():
        remove_service(target / "freerdp-shadow-service.exe")
    if b.rule_moves and any(i["kind"] == "firewall" for i in b.live.items):
        say(f"== Undoing what the update added: the firewall rule {FIREWALL_RULE}")
        run(firewall_delete(), check=False)
    previous.swap(target, b.kept.server)
    run([str(target / "freerdp-shadow-service.exe"), "install", "--log", str(logs_dir()), "--allow-sas", "--",
         *b.kept_options])
    if kept.camera_off:  # the service is new: its environment, as the kept version had it
        set_camera_off(True)
    if b.rule_moves and any(i["kind"] == "firewall" for i in kept.items):
        say(f"== Putting back what the update had turned off: the firewall rule {FIREWALL_RULE}")
        scratch = previous.kept_record(b.kept.record_bytes)
        scratch.path = b.kept.folder / "reapply.json"
        _open_firewall(scratch, lis.of(kept), kept.udp, kept.quic)
        scratch.path.unlink(missing_ok=True)
    since = b.kept.since.split(" ")[0] or "?"
    previous.write_back(b.kept, notes, b.live.path)
    say(f"== Your saved choices from {since} are back. FreeRDP {b.live.server_version} is kept: `{TOOL} rollback` "
        "again brings it back.")
    where = lis.of(kept)
    if not wait_listens(where.port, 20, host=where.probe_host()):
        raise Stop(f"the service {SERVICE} started but does not listen on {where.text()}: see {logs_dir()}")
    say(f"== The server is running, listening on {where.text()}.")
    restored = rec.load(record_dir(b.mode))
    assert restored
    return restored


def describe_back(b: Back) -> list[str]:
    from rdp_kit_server.previous import BACK_FIRST, DRY_LAST, DRY_NOW, UNTOUCHED

    kept = b.kept.record
    now = options_of(b.live_command)
    since = b.kept.since.split(" ")[0] or "?"
    out = [BACK_FIRST, "",
           f"1. Server: FreeRDP {b.live.server_version} (kit {b.live.kit_release}) → {kept.server_version} "
           f"(kit {kept.kit_release})", *previous.tree_lines(server_dir(), b.kept.server),
           "", "2. The service's settings (its command line)", f"   the service {SERVICE}"]
    if now == b.kept_options:
        out.append("   no change")
    else:
        out += ([f"   - {' '.join(now)}"] if now is not None else []) + [f"   + {' '.join(b.kept_options)}"]
    out += ["", "3. Setting files beside the service", "   none", "",
            "4. Your saved choices", *previous.back_choices(*b.reach(), since), "",
            "5. Other changes (groups, camera, firewall)"]
    if b.rule_moves and any(i["kind"] == "firewall" for i in b.live.items):
        out.append(f"   Undoing what the update added: the firewall rule {FIREWALL_RULE}")
    if b.rule_moves and any(i["kind"] == "firewall" for i in kept.items):
        out.append(f"   Putting back what the update had turned off: the firewall rule {FIREWALL_RULE}")
    if out[-1].startswith("5."):
        out.append("   none")
    out += ["", "6. Connected clients and sessions", f"   restarts the service {SERVICE}"]
    if b.clients:
        out.append(f"   {previous.clients_now(b.clients)}")
    out += [f"   {UNTOUCHED}", f"   {DRY_NOW}", "", "7. The way back",
            f"   FreeRDP {b.live.server_version} is kept: `{TOOL} rollback` again brings it back.", "", DRY_LAST]
    return out


def remove_previous(mode: str) -> list[str]:
    return previous.remove(record_dir(mode), server_dir())


def status(record: rec.Record) -> tuple[bool, list[str]]:
    where = lis.of(record)
    running = service_state() == "running"
    extra = ["camera: off (install --disable-camera)"] if record.camera_off else []
    return running, previous.status_lines(record, running, running and listens(where.port, host=where.probe_host()),
                                          clients(record), "windows", extra)


def clients(record: rec.Record) -> previous.Clients:
    """The clients connected now; those over QUIC can't be counted here yet."""
    return previous.Clients(connected_count(lis.of(record).port),
                            unsure=bool(record.quic) and service_state() == "running")


restart_clients = clients


def restart(record: rec.Record) -> None:
    """restart: the service again (it starts the server again, with the service's environment)."""
    where = lis.of(record)
    say(f"== restarting the service {SERVICE}")
    run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", f"Restart-Service -Name {SERVICE} -Force"])
    if not wait_listens(where.port, 20, host=where.probe_host()):
        raise Stop(f"the service {SERVICE} started but does not listen on {where.text()}: see {logs_dir()}")
    say(f"Restarted: the server is running again, listening on {where.text()}.")


def kept_check(record: rec.Record) -> Check | None:
    kept, _ = previous.load(record_dir(record.mode), server_dir())
    if not kept or (kept.live_server, kept.live_kit) != (record.server_version, record.kit_release) \
            or previous.whole(kept):
        return None
    return Check("previous", INFO, previous.doctor_text(kept))


def _open_firewall(record: rec.Record, listen: lis.Listen, udp: bool, quic: int = 0) -> None:
    run(firewall_delete(), check=False, quiet=True)  # its own rules, as they were
    record.items = [i for i in record.items if i["kind"] != "firewall"]
    if listen.local():
        say(f"== --open-firewall: nothing to open, the server listens on {listen.addresses()} only")
        record.save()
        return
    say(f"== Windows Firewall: {FIREWALL_RULE}, {firewall_words(listen, udp, quic)} "
        f"on {lis.joined(list(listen.reachable()))}, Private and Domain networks only")
    record.add("firewall", name=FIREWALL_RULE)
    for cmd in firewall_commands(listen, udp, quic):
        run(cmd)


def in_use(folder: Path, error: OSError, version: str, programs: list[str]) -> str:
    """The product owner's words (installer-g3's folder-in-use line): the programs named when
    Windows' Restart Manager can say which they are."""
    by = f", by: {', '.join(programs)}" if programs else ""
    close = "that program" if len(programs) == 1 else "what uses the folder"
    return (f"The update stopped before changing anything: {folder} is still in use ({error.strerror or error}){by}. "
            f"The server is running as before, FreeRDP {version}. Close {close}, then run the same install again.")


def holders(folder: Path) -> list[str]:
    """The programs that hold a file in this folder open, by Windows' Restart Manager (RmGetList on
    the folder's files); [] when it can't say (any failure: the line then goes without names)."""
    if sys.platform != "win32":
        return []
    try:
        return _rm_list([str(f) for f in folder.rglob("*") if f.is_file()])
    except Exception:  # only a better message is at stake
        return []


def _rm_list(files: list[str]) -> list[str]:
    import ctypes
    from ctypes import wintypes

    class UniqueProcess(ctypes.Structure):
        _fields_ = [("dwProcessId", wintypes.DWORD), ("ProcessStartTime", wintypes.FILETIME)]

    class ProcessInfo(ctypes.Structure):  # RM_PROCESS_INFO
        _fields_ = [("Process", UniqueProcess), ("strAppName", ctypes.c_wchar * 256),
                    ("strServiceShortName", ctypes.c_wchar * 64), ("ApplicationType", ctypes.c_int),
                    ("AppStatus", wintypes.ULONG), ("TSSessionId", wintypes.DWORD), ("bRestartable", wintypes.BOOL)]

    if not files:
        return []
    rm = ctypes.WinDLL("rstrtmgr")
    session, key = wintypes.DWORD(), ctypes.create_unicode_buffer(33)
    if rm.RmStartSession(ctypes.byref(session), 0, key):
        return []
    try:
        names = (wintypes.LPCWSTR * len(files))(*files)
        if rm.RmRegisterResources(session, len(files), names, 0, None, 0, None):
            return []
        needed, count, reasons = wintypes.UINT(), wintypes.UINT(0), wintypes.DWORD()
        rc = rm.RmGetList(session, ctypes.byref(needed), ctypes.byref(count), None, ctypes.byref(reasons))
        if rc not in (0, 234) or not needed.value:  # ERROR_MORE_DATA: the list's length
            return []
        found = (ProcessInfo * needed.value)()
        count = wintypes.UINT(needed.value)
        if rm.RmGetList(session, ctypes.byref(needed), ctypes.byref(count), found, ctypes.byref(reasons)):
            return []
        seen: list[str] = []
        for info in found[:count.value]:
            name = f"{info.strAppName} (PID {info.Process.dwProcessId})"
            if info.strAppName and name not in seen:
                seen.append(name)
        return seen
    finally:
        rm.RmEndSession(session)


def _service_back(target: Path, command: str, old: rec.Record) -> None:
    """The service as it was before an update that could not go on (its command line, its camera)."""
    options = options_of(command)
    if options is None:
        return
    run([str(target / "freerdp-shadow-service.exe"), "install", "--log", str(logs_dir()), "--allow-sas", "--",
         *options], check=False)
    if old.camera_off:
        set_camera_off(True)


def undo(item: dict, record: rec.Record, end_sessions: bool) -> None:
    kind = item["kind"]
    if kind == "service":
        exe = Path(item["exe"])
        if service_exists():
            say(f"== removing the service {SERVICE}")
            if exe.exists():
                remove_service(exe)
            else:  # its folder went first, by hand
                run(["sc.exe", "stop", SERVICE], check=False)
                run(["sc.exe", "delete", SERVICE], check=False)
    elif kind == "firewall":
        say(f"== removing the Windows Firewall rules {item['name']}")
        run(["netsh", "advfirewall", "firewall", "delete", "rule", f"name={item['name']}"], check=False)
    elif kind == "dir":
        if remove_tree(Path(item["path"])):
            say(f"== removed {item['path']}")
    elif kind == "logs":
        import shutil
        shutil.rmtree(item["path"], ignore_errors=True)
    elif kind in ("emptydir", "state"):
        said = rec.undo_state(kind, Path(item["path"]))
        if said:
            say(said)
    else:
        say(f"   (unknown item {kind}: left alone)")


def start_type(qc: str | None = None) -> str:
    """The service's START_TYPE from `sc.exe qc` (AUTO_START, DEMAND_START, DISABLED…), "" unknown."""
    if qc is None:
        out = run(["sc.exe", "qc", SERVICE], check=False, quiet=True)
        qc = out.stdout if out.returncode == 0 else ""
    for line in qc.splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "START_TYPE":
            return value.split()[-1] if value.split() else ""
    return ""


def running_check(state: str, start: str) -> Check:
    """R3 (the product owner's words, item 9): the server in status's words, the service only in the fix."""
    if state == "running" and start in ("AUTO_START", "(DELAYED)", ""):
        return Check("running", OK, f"the server is running {previous.MODE_NAMES['service']}, and starts with Windows")
    if state == "running":
        return Check("running", WARN, "the server is running, but won't start with Windows", f"{TOOL} install")
    return Check("running", FIX, "the server is stopped", f"{TOOL} restart   (why it stopped: {logs_dir()})")


def start_line(record: rec.Record) -> tuple[str, list[str]] | None:
    """The service's command line (sc qc): (as written, its words)."""
    command = service_command()
    return (command, _split(command)) if command else None


def doctor(record: rec.Record | None, bundled: Server | None) -> list[Check]:
    if not record:
        return []
    checks = []
    checks.append(running_check(service_state(), start_type()))
    checks.extend(certpair.doctor_checks(*cert_folder(record.mode)))
    have = manifest_version(server_dir())
    if not have:
        checks.append(Check("version", FIX, f"{server_dir()} has no server", f"{TOOL} install"))
    elif bundled and have != bundled.version:
        checks.append(Check("version", INFO, f"a newer server comes with this rdp-kit-server: {bundled.version} "
                     f"(kit {bundled.kit_release}), installed {have}",
                     f"{TOOL} install (it updates in place)"))
    else:
        checks.append(Check("version", OK, f"the server is {have} (kit {record.kit_release})"))
    if kept := kept_check(record):
        checks.append(kept)
    checks.append(_camera(record))
    checks.append(_encoder())
    checks.append(_ssh())
    checks.append(Check("video", INFO, codecs.summary(codecs.of(record), "windows")))
    where = lis.of(record)
    checks.extend(lis.udp_checks(where, record.udp))
    checks.extend(direct.doctor_checks(where, options_of(service_command()), shadow_dir(), "windows"))
    checks.extend(firewall_checks(record, where))
    return checks


def _camera(record: rec.Record) -> Check:
    """The server's camera: off by install --disable-camera, or a Windows without virtual cameras, or
    Windows' camera privacy switch: apps here see a client's camera only when it allows them (the
    product owner's words, 15)."""
    if record.camera_off:
        return Check("camera", INFO, "the server's camera is off (install --disable-camera)",
                     f"{TOOL} install --enable-camera")
    build = windows_build()
    if build and build < CAMERA_MIN_BUILD:
        return Check("camera", INFO, f"this Windows (build {build}) has no virtual cameras: a client's camera "
                     f"can't show up here (that needs Windows 11 or Windows Server 2025, build {CAMERA_MIN_BUILD} "
                     "or later)")
    import winreg
    key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\webcam"
    values = {}
    for hive, name in ((winreg.HKEY_LOCAL_MACHINE, "computer"), (winreg.HKEY_CURRENT_USER, "user")):
        try:
            with winreg.OpenKey(hive, key) as k:
                values[name] = winreg.QueryValueEx(k, "Value")[0]
        except OSError:
            pass
    if "Deny" in values.values():
        return Check("camera", INFO, "camera access is off in Windows' privacy settings: apps here "
                     "will not see a client's camera (optional)",
                     "Settings > Privacy & security > Camera: Camera access on, and Let apps access your camera on")
    return Check("camera", OK, "camera access is on in Windows' privacy settings")


def _read(log: Path) -> str | None:
    try:
        return log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _encoder() -> Check:
    logs = [(log, _read(log)) for log in reversed(sorted(logs_dir().glob("shadow-*.log"),
                                                         key=lambda p: p.stat().st_mtime))]
    cli = server_dir() / "freerdp-shadow-cli.exe"
    text = ""
    if cli.exists():  # HEVC 4:2:0 on the GPU: /codec-list names it, as on Linux
        out = run([str(cli), "/codec-list"], check=False, quiet=True, timeout=20)
        text = (out.stdout + out.stderr).strip()
    # HEVC 4:4:4 on the GPU: only the newest log that names its encoder says it (D3D12 Video Encode
    # takes 4:4:4 8-bit on some GPUs; /codec-list names no 4:4:4 encoder)
    said444 = next((settings.log_hevc_444(t) for _, t in logs if t and "HEVC 4:4:4 encoder:" in t), None)
    name = settings.codec_list_hevc(text)
    hevc = settings.hevc_words(name, said444, may444=bool(name and name.startswith("D3D12VA ")))
    for log, t in logs:
        for line in (t or "").splitlines():
            if "AV1 encoder:" in line:  # R5: the log's line in the same words, or where to read it
                said = settings.from_log(line, hevc)
                return Check("encoder", OK, said or f"video encoders: see the server's log, {log}")
    if not cli.exists():
        return Check("encoder", OFF, "no server to ask")
    return Check("encoder", OK, settings.encoders(av1=settings.codec_list_name(text), hevc=hevc))


def _ssh() -> Check:
    if listens(22):
        return Check("ssh", OK, "SSH server on port 22: ok (clients reach this server through it)")
    return Check("ssh", INFO, "no SSH server: clients can't reach this computer yet",
                 "in an administrator's PowerShell: Get-WindowsCapability -Online -Name OpenSSH.Server* | "
                 "Add-WindowsCapability -Online; Start-Service sshd; Set-Service sshd -StartupType Automatic")


def connect_lines(record: rec.Record) -> list[str]:
    from rdp_kit_server import CLIENT_HINT
    return [f"To connect from another computer: ssh -L 13388:{lis.of(record).ssh_target()} <user>@<this PC>,",
            f"then open 127.0.0.1:13388 in a client (e.g. {CLIENT_HINT}).",
            "It shows the logon and lock screens too.",]
