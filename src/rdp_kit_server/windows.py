"""Windows: freerdp-shadow-service, as the kit's host README and the site do it.

The server is copied to %ProgramFiles%\\rdp-kit-server\\server first: the service runs as
SYSTEM, so its programs must not stay where a user can change them (uv's cache).
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from rdp_kit_server import codecs
from rdp_kit_server import listen as lis
from rdp_kit_server import record as rec
from rdp_kit_server.bundle import Server, manifest_version
from rdp_kit_server.checks import FIX, INFO, OFF, OK, Check
from rdp_kit_server.util import Stop, copy_server, listens, remove_tree, run, say, wait_listens

SERVICE = "FreeRDPShadow"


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
        run([exe, "uninstall"], check=False)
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
                f'first, in an administrator PowerShell:\n  & "{exe}" uninstall\nthen run: uvx rdp-kit-server install')
    return (f"a {SERVICE} service is already installed, but not by rdp-kit-server. `sc.exe qc {SERVICE}` shows "
            "where it is (BINARY_PATH_NAME); run that program with \"uninstall\" in an administrator "
            "PowerShell, then run: uvx rdp-kit-server install")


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
    return [f"/bind-address:{listen.bind}", f"/port:{listen.port}",
            *codecs.args(video or codecs.Video(), "windows"), *(["/multitransport"] if udp else [])]


def firewall_commands(listen: lis.Listen, udp: bool) -> list[list[str]]:
    local = "any" if listen.bind in ("0.0.0.0", "::") else listen.bind
    return [["netsh", "advfirewall", "firewall", "add", "rule", f"name={FIREWALL_RULE}", "dir=in",
             "action=allow", f"protocol={proto}", f"localport={listen.port}", f"localip={local}",
             "profile=private,domain"] for proto in (["TCP", "UDP"] if udp else ["TCP"])]


def firewall_delete() -> list[str]:
    return ["netsh", "advfirewall", "firewall", "delete", "rule", f"name={FIREWALL_RULE}"]


def has_firewall_rule() -> bool:
    return run(["netsh", "advfirewall", "firewall", "show", "rule", f"name={FIREWALL_RULE}"],
               check=False, quiet=True).returncode == 0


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


def system_roaming() -> Path:
    """SYSTEM's %APPDATA%, where the service's server keeps its TLS certificate."""
    windir = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
    return Path(windir) / "System32" / "config" / "systemprofile" / "AppData" / "Roaming"


def install(mode: str, port: int, server: Server, headless_user: str | None = None,
            for_user: str | None = None, video: dict | None = None, listen: lis.Listen | None = None,
            udp: bool | None = None, firewall: bool | None = None) -> rec.Record:
    """listen: --bind/--port (None: an update keeps its own; port is the old signature's);
    udp: --enable-udp/--disable-udp, None keeps; firewall: --open-firewall (True) adds the rule."""
    folder = record_dir(mode)
    old = rec.load(folder)
    chosen = codecs.merged(codecs.of(old) if old else None, video or {})
    listen = listen or (lis.of(old) if old else lis.Listen(port=port))
    port = listen.port
    udp = (old.udp if old else False) if udp is None else udp
    had_rule = bool(old) and any(i["kind"] == "firewall" for i in old.items)
    target = server_dir()
    if not old:
        if service_exists():
            take_over_service()
        if target.exists():
            raise Stop(f"{target} is there, but rdp-kit-server did not put it there: remove it first")
        if listens(port, host=listen.probe_host()):
            raise Stop(f"something already listens on {listen.text()}. Stop it, or choose another "
                       "port: rdp-kit-server install --port <port> (never 3389)")
        record = rec.new(folder, mode=mode, port=port, server_version=server.version,
                         kit_release=server.kit_release, udp=udp)
        lis.store(record, listen)
        codecs.store(record, chosen)
        record.save()
    else:
        record = old
        say(f"== updating {old.server_version} (kit {old.kit_release}) to {server.version} "
            f"(kit {server.kit_release})")
        if service_exists():
            run([str(target / "freerdp-shadow-service.exe"), "uninstall"], check=False)
        record.items = [i for i in record.items if i["kind"] != "service"]
        if codecs.of(old) != chosen:
            say(f"== {codecs.summary(chosen)} now")
        if lis.of(old) != listen:
            say(f"== it listened on {lis.of(old).text()}, now on {listen.text()}")
        if old.udp != udp:
            say("== UDP: offered now" if udp else "== UDP: off now")
        record.updating_to(server.version, server.kit_release)
        lis.store(record, listen)
        record.udp = udp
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
    for kind, path in rec.state_items(system_roaming(), system_roaming() / "FreeRDP" / "shadow"):
        done(kind, path=path)

    say(f"== the service {SERVICE}")
    record.add("service", name=SERVICE, exe=str(target / "freerdp-shadow-service.exe"))
    run([str(target / "freerdp-shadow-service.exe"), "install", "--log", str(logs_dir()),
         "--allow-sas", "--", *server_args(port, chosen, listen, udp)])
    if firewall or had_rule:  # an update keeps a rule it made, for the listener it has now
        _open_firewall(record, listen, udp)
    if not wait_listens(port, 20, host=listen.probe_host()):
        raise Stop(f"the service {SERVICE} started but does not listen on {listen.text()}: "
                   f"see {logs_dir()}")
    return record


def _open_firewall(record: rec.Record, listen: lis.Listen, udp: bool) -> None:
    run(firewall_delete(), check=False, quiet=True)  # its own rules, as they were
    record.items = [i for i in record.items if i["kind"] != "firewall"]
    if listen.local():
        say(f"== --open-firewall: nothing to open, the server listens on {listen.bind} only")
        record.save()
        return
    say(f"== Windows Firewall: {FIREWALL_RULE}, {'TCP and UDP' if udp else 'TCP'} port {listen.port} "
        f"on {listen.bind}, Private and Domain networks only")
    record.add("firewall", name=FIREWALL_RULE)
    for cmd in firewall_commands(listen, udp):
        run(cmd)


def undo(item: dict, record: rec.Record, end_sessions: bool) -> None:
    kind = item["kind"]
    if kind == "service":
        exe = Path(item["exe"])
        if service_exists():
            say(f"== removing the service {SERVICE}")
            if exe.exists():
                run([str(exe), "uninstall"], check=False)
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


def doctor(record: rec.Record | None, bundled: Server | None) -> list[Check]:
    if not record:
        return []
    checks = []
    state = service_state()
    if state == "running":
        checks.append(Check("running", OK, f"the service {SERVICE} runs"))
    else:
        checks.append(Check("running", FIX, f"the service {SERVICE} is {state}",
                            f"in an administrator's PowerShell: Start-Service {SERVICE}; logs in {logs_dir()}"))
    have = manifest_version(server_dir())
    if not have:
        checks.append(Check("version", FIX, f"{server_dir()} has no server", "rdp-kit-server install"))
    elif bundled and have != bundled.version:
        checks.append(Check("version", INFO, f"a newer server comes with this rdp-kit-server: {bundled.version} "
                     f"(kit {bundled.kit_release}), installed {have}",
                     "rdp-kit-server install (it updates in place)"))
    else:
        checks.append(Check("version", OK, f"the server is {have} (kit {record.kit_release})"))
    checks.append(_camera())
    checks.append(_encoder())
    checks.append(_ssh())
    checks.append(Check("video", INFO, codecs.summary(codecs.of(record))))
    where = lis.of(record)
    checks.extend(lis.udp_checks(where, record.udp))
    if not where.local() and not has_firewall_rule():
        checks.append(Check("firewall-rule", INFO, f"no Windows Firewall rule of rdp-kit-server lets port "
                            f"{where.port} in: other computers may be blocked",
                            f"uvx rdp-kit-server install --bind {where.bind} --open-firewall"
                            + (" --enable-udp" if record.udp else "")))
    return checks


def _camera() -> Check:
    """Windows' camera privacy switch: apps here see a client's camera only when it allows them."""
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


def _encoder() -> Check:
    logs = sorted(logs_dir().glob("shadow-*.log"), key=lambda p: p.stat().st_mtime)
    for log in reversed(logs):
        try:
            for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
                if "AV1 encoder:" in line:
                    return Check("encoder", OK, "video: " + line[line.index("AV1 encoder:"):].strip())
        except OSError:
            continue
    cli = server_dir() / "freerdp-shadow-cli.exe"
    if not cli.exists():
        return Check("encoder", OFF, "no server to ask")
    out = run([str(cli), "/codec-list"], check=False, quiet=True, timeout=20)
    text = (out.stdout + out.stderr).strip()
    if "no hardware video encoder" in text or not text:
        return Check("encoder", OK, "video: AV1 and AV2 in software (no hardware video encoder found)")
    return Check("encoder", OK, f"video: AV1 on {text.splitlines()[0]} (hardware)")


def _ssh() -> Check:
    if listens(22):
        return Check("ssh", OK, "SSH server on port 22: ok (clients reach this server through it)")
    return Check("ssh", INFO, "no SSH server: clients can't reach this computer yet",
                 "in an administrator's PowerShell: Get-WindowsCapability -Online -Name OpenSSH.Server* | "
                 "Add-WindowsCapability -Online; Start-Service sshd; Set-Service sshd -StartupType Automatic")


def connect_lines(record: rec.Record) -> list[str]:
    from rdp_kit_server import CLIENT_HINT
    return [f"To connect from another computer: ssh -L 13388:127.0.0.1:{record.port} <user>@<this PC>,",
            f"then open 127.0.0.1:13388 in a client (e.g. {CLIENT_HINT}).",
            "It shows the logon and lock screens too.",]
