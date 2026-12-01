"""Windows: freerdp-shadow-service, as the kit's host README and the site do it.

The server is copied to %ProgramFiles%\\rdp-kit-server\\server first: the service runs as
SYSTEM, so its programs must not stay where a user can change them (uv's cache).
"""

from __future__ import annotations

import os
from pathlib import Path

from rdp_kit_server import codecs
from rdp_kit_server import record as rec
from rdp_kit_server.bundle import Server, manifest_version
from rdp_kit_server.checks import FIX, INFO, OFF, OK, Check
from rdp_kit_server.util import Stop, copy_server, listens, remove_tree, run, say, wait_listens

SERVICE = "FreeRDPShadow"
SITE_REMOVE = r".\freerdp-shadow-service.exe uninstall (in the folder you installed it from)"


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

def server_args(port: int, video: codecs.Video | None = None) -> list[str]:
    """The site's options (install.json "windows"), the port aside, with the codecs chosen
    (H.264 stays at 4:2:0 here: codecs.args)."""
    return ["/bind-address:127.0.0.1", f"/port:{port}", *codecs.args(video or codecs.Video(), "windows")]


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
            for_user: str | None = None, video: dict | None = None) -> rec.Record:
    folder = record_dir(mode)
    old = rec.load(folder)
    chosen = codecs.merged(codecs.of(old) if old else None, video or {})
    target = server_dir()
    if not old:
        if service_exists():
            raise Stop(f"the service {SERVICE} is there, but rdp-kit-server did not install it. "
                       f"Remove that one first: {SITE_REMOVE}")
        if target.exists():
            raise Stop(f"{target} is there, but rdp-kit-server did not put it there: remove it first")
        if listens(port):
            raise Stop(f"something already listens on 127.0.0.1:{port}. Stop it, or choose another "
                       "port: rdp-kit-server install --port <port> (never 3389)")
        record = rec.new(folder, mode=mode, port=port, server_version=server.version,
                         kit_release=server.kit_release)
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
        record.updating_to(server.version, server.kit_release)
        record.port = port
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
         "--allow-sas", "--", *server_args(port, chosen)])
    if not wait_listens(port, 20):
        raise Stop(f"the service {SERVICE} started but does not listen on 127.0.0.1:{port}: "
                   f"see {logs_dir()}")
    return record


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
