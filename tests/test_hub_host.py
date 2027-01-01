"""The hub itself on Windows and macOS: `hub install`, `status`, `uninstall`, an update, a rollback, a start that
fails, the firewall. The systems are stand-ins that remember what they were told; the program is test_hub.py's. What
they can't show (accounts, rights, launchd, Windows' service manager) GitHub's machines do."""

from __future__ import annotations

import errno
import socket
import subprocess
import sys

import pytest

if not sys.platform.startswith("linux"):
    pytest.skip("the stand-in for the program is a shell script", allow_module_level=True)

from test_hub_macos import MAC_PROGRAM, Mac

from rdp_kit_server import bundle, cli, hub, hub_macos, hub_windows, macos, windows
from rdp_kit_server import hub_service as svc
from rdp_kit_server import record as rec

# a key is two files, as the real one's
HOST_PROGRAM = MAC_PROGRAM.replace('echo k > "$2/line.key"; echo 5b3d',
                                   'echo k | tee "$2/line.key" > "$2/line.crt"; echo 5b3d')
assert HOST_PROGRAM != MAC_PROGRAM
TAKEN = svc._taken  # box puts a stand-in in its place


class Windows:
    def __init__(self):
        self.services = {}  # name: [command, state]
        self.rules = []
        self.off = []
        self.closed = []

    def run(self, cmd, check=True, quiet=False, timeout=None):
        code, out = 0, ""
        if cmd[0] == "sc.exe":
            its = self.services.get(cmd[2])
            if cmd[1] == "create":
                assert its is None
                self.services[cmd[2]] = [cmd[cmd.index("binPath=") + 1], "1"]
            elif its is None:
                code = 1060
            elif cmd[1] == "config" and "binPath=" in cmd:
                its[0] = cmd[cmd.index("binPath=") + 1]
            elif cmd[1] in ("start", "stop"):
                its[1] = {"start": "4", "stop": "1"}[cmd[1]]
            elif cmd[1] == "delete":
                del self.services[cmd[2]]
            elif cmd[1] == "query":
                out = f"\nSERVICE_NAME: {cmd[2]}\n  TYPE : 10 OWN\n  STATE : {its[1]} X\n"
        elif cmd[0] == "icacls.exe":
            self.closed.append(cmd[1:])
        elif cmd[0] == "powershell.exe":
            out = "\n".join(self.off)
        elif cmd[:3] == ["netsh", "advfirewall", "firewall"]:
            if cmd[3] == "delete":
                self.rules = []
            elif cmd[3] == "show":
                code = 0 if self.rules else 1
            else:
                self.rules.append(cmd)
        else:
            raise AssertionError(cmd)
        if code and check:
            raise hub.Stop(f"{cmd} failed")
        return subprocess.CompletedProcess(cmd, code, out, "")

    def on(self):
        return self.services.get(hub_windows.HUB, ["", ""])[1] == "4"


class AMac(Mac):
    firewall = "disabled"
    silent = 0

    def __init__(self, root):
        super().__init__(root)
        self.allowed = []

    def run(self, cmd, check=True, quiet=False):
        if cmd[0] != macos.SOCKETFILTERFW:
            return super().run(cmd, check, quiet)
        if cmd[1] == "--listapps":
            own = f"2 : {svc.OPT}/freerdp-session-hub \n             (Allow incoming connections)\n"
            return subprocess.CompletedProcess(cmd, self.silent, "" if self.silent else (
                "Total number of apps = 2 \n1 : /Applications/Other.app \n             (Allow incoming connections)\n"
                + (own if self.allowed[-1:] == ["--unblockapp"] else "")), "")
        if cmd[1] != "--getglobalstate":
            self.allowed.append(cmd[1])
        return subprocess.CompletedProcess(cmd, 0, f"Firewall is {self.firewall}.", "")

    def ps(self, *args):
        its = self.loaded.get(hub_macos.HUB)
        return 0, "".join(f"  813 {' '.join(its['ProgramArguments'])}\n" for _ in [1] if its)

    def on(self):
        return hub_macos.HUB in self.loaded


@pytest.fixture(params=["windows", "mac"])
def box(request, monkeypatch, tmp_path):
    """A computer with no desktop server: the hub stands on its own. This test is its administrator."""
    keeper = hub_windows if request.param == "windows" else hub_macos
    box = Windows() if request.param == "windows" else AMac(tmp_path)
    box.kind, box.keeper, box.comes_up, box.given = request.param, keeper, True, {}
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(bundle, "SERVER", tmp_path / "bundle")
    monkeypatch.setattr(hub, "_keeper", lambda: keeper)
    monkeypatch.setattr(keeper, "run", box.run)
    if box.kind == "windows":
        monkeypatch.setattr(hub_windows, "_command", lambda name="": box.services.get(name, [""])[0])
        monkeypatch.setattr(windows, "networks", lambda address: [("Cafe", "Public"), ("Home", "Private")])
    else:
        monkeypatch.setattr(macos, "run", box.run)
        monkeypatch.setattr(hub_macos, "DAEMONS", tmp_path / "daemons")
        (tmp_path / "daemons").mkdir()
        monkeypatch.setattr(hub_macos, "caller", lambda *label: {"cwd": "/"})
        monkeypatch.setattr(hub_macos.os, "chown",
                            lambda path, uid, gid, follow_symlinks: box.given.__setitem__(path.name, uid))
    opt = tmp_path / "Program Files" / "rdp-kit-session-hub"
    monkeypatch.setattr(svc, "OPT", opt)
    monkeypatch.setattr(svc, "STATE", opt / "data")
    monkeypatch.setattr(svc, "is_admin", lambda: True)
    monkeypatch.setattr(svc, "_taken", lambda bind, port: None)
    monkeypatch.setattr(svc, "wait_listens", lambda port, seconds, host: box.on() and box.comes_up)
    keeper.bundled().parent.mkdir(parents=True)
    box.version("")
    return box


def version(self, text):
    self.keeper.bundled().write_text(HOST_PROGRAM + text, encoding="utf-8")
    self.keeper.bundled().chmod(0o755)


Windows.version = AMac.version = version


def keyboard(monkeypatch, answer):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: answer is not None, raising=False)
    monkeypatch.setattr("builtins.input", lambda prompt: answer)


def nothing_left(box):
    if box.kind == "windows":
        return not svc.OPT.exists() and not box.services and not box.rules
    return not svc.OPT.exists() and not box.loaded and not [p for p in box.people if "rdpkit" in p] \
        and not list((box.root / "daemons").iterdir())


def test_install_invite_list_remove(box, capsys):
    assert cli.main(["hub", "install", "--address", "hub.example.org"]) == 0
    out = capsys.readouterr().out
    assert box.on() and box.keeper.HUB in out and "systemd" not in out and "sudo systemctl" not in out
    assert (svc.STATE / "line.key").is_file() and (svc.STATE / "line.crt").is_file()
    if box.kind == "windows":
        command = box.services[hub_windows.HUB][0].replace('"', "")
        assert command.startswith(f"{svc.OPT / 'freerdp-session-hub.exe'} --service {svc.STATE / 'log.txt'} --ours ")
        fresh, its = box.closed[0], box.closed[-1]
        assert fresh[0].endswith("data" + svc.NEW) and "/inheritance:r" in fresh  # closed before the key is in it
        assert its == [str(svc.STATE), "/grant:r", hub_windows._sid(hub_windows.HUB) + ":(OI)(CI)M"]
        assert hub_windows._sid(hub_windows.HUB) != hub_windows._sid()
    else:
        its = box.loaded[hub_macos.HUB]
        assert its["UserName"] == "_rdpkitsessionhub" and its["KeepAlive"] and "127.77" not in str(box.addresses)
        assert its["ProgramArguments"][0] == str(svc.OPT / "freerdp-session-hub")
        assert box.given == dict.fromkeys(["data", "line.key", "line.crt", "log.txt"], 452)
        command = " ".join(its["ProgramArguments"])
    assert command.endswith(f"hub {svc.STATE} {hub.default_bind()} 3395")
    for words, said in ((["invite", "app"], "hub join hub.example.org c0de"), (["list"], "office"),
                        (["remove", "office"], "Removed: office")):
        assert cli.main(["hub", *words]) == 0
        assert said in capsys.readouterr().out
    assert (svc.OPT / "calls").read_text(encoding="utf-8").splitlines()[-1].endswith("remove . office")


def test_status_and_doctor(box, capsys):
    assert cli.main(["hub", "status"]) == 4
    cli.main(["hub", "install"])
    at = "00:00:01.000Z "
    box.keeper._log(box.keeper.HUB).write_text(
        f"{at}hub: ready, x\n{at}cellar (482 913 007), computer, is here\n{at}hub: ended\n"
        f"{at}hub: ready, x\n{at}office (482 913 007), computer, is here\n", encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["hub", "status"]) == 0
    out = capsys.readouterr().out
    assert ": on\n" in out and out.rstrip().endswith(" connected") and "not connected" not in out
    assert [(c.id, c.status) for c in svc.checks()[:1]] == [("session-hub", "ok")]
    box.keeper.stop(box.keeper.HUB)
    assert cli.main(["hub", "status"]) == 3
    assert "OFF" in capsys.readouterr().out
    check, = svc.checks()
    assert check.status == "fix" and box.keeper.HUB in check.fix and "systemctl" not in check.fix


@pytest.mark.parametrize("answer, kept", [(None, True), ("y", False)])
def test_uninstall(box, monkeypatch, capsys, answer, kept):
    cli.main(["hub", "install"])
    (svc.STATE / "devices").write_text("mine", encoding="utf-8")
    keyboard(monkeypatch, answer)
    assert cli.main(["hub", "uninstall"]) == 0
    assert nothing_left(box) != kept and not box.on()
    if kept:
        assert [p.name for p in svc.OPT.iterdir()] == ["data"]
        if box.kind == "mac":
            assert not [p for p in box.people if "rdpkit" in p]
        assert cli.main(["hub", "install"]) == 0 and box.on()
        assert (svc.STATE / "devices").read_text(encoding="utf-8") == "mine"


def test_one_that_does_not_start_leaves_nothing_and_says_why(box, capsys):
    box.comes_up = False
    real = box.keeper.start
    box.keeper.start = lambda words, *which: (real(words, *which), box.keeper._log(*which).write_text(
        "the hub's UDP port: another program has it\n", encoding="utf-8"))
    try:
        assert cli.main(["hub", "install"]) == 2
    finally:
        box.keeper.start = real
    assert "another program has it" in capsys.readouterr().out and nothing_left(box)


def test_a_change_that_does_not_start_is_taken_back(box, monkeypatch):
    cli.main(["hub", "install"])
    was = box.keeper.now(box.keeper.HUB)
    monkeypatch.setattr(svc, "wait_listens", lambda port, seconds, host: port == 3395)
    assert cli.main(["hub", "install", "--port", "3400"]) == 2
    assert svc.info()["port"] == 3395 and box.keeper.now(box.keeper.HUB) == was and box.on()


def test_a_new_address_alone_breaks_no_desktop_off(box, monkeypatch):
    cli.main(["hub", "install"])
    monkeypatch.setattr(box.keeper, "start", lambda *a: pytest.fail("started again"))
    monkeypatch.setattr(box.keeper, "stop", lambda *a: pytest.fail("stopped"))
    assert cli.main(["hub", "install", "--address", "h"]) == 0 and svc.address() == "h"


def test_an_update_takes_it_along_and_one_that_was_off_stays_off(box, capsys):
    cli.main(["hub", "install"])
    box.version("# newer\n")
    assert svc.starts_again(box.keeper.bundled())
    svc.follow(box.keeper.bundled(), "2")
    assert svc._program().read_bytes() == box.keeper.bundled().read_bytes() and box.on()
    assert svc.info()["version"] == "2"
    box.keeper.stop(box.keeper.HUB)
    box.version("# newest\n")
    svc.follow(box.keeper.bundled(), "3")
    assert svc._program().read_bytes() == box.keeper.bundled().read_bytes() and not box.on()


def test_somebody_elses_name_stays(box, capsys):
    if box.kind == "windows":
        box.services[hub_windows.HUB] = [r"C:\other.exe", "4"]
    else:
        box.people["/Users/_rdpkitsessionhub"] = {"GeneratedUID": "theirs", "UniqueID": "460"}
    assert cli.main(["hub", "install"]) == 2
    assert "already" in capsys.readouterr().out and not svc.OPT.exists()
    assert box.services if box.kind == "windows" else box.people["/Users/_rdpkitsessionhub"]


def test_no_firewall_rule_without_a_yes(box, monkeypatch, capsys):
    if box.kind == "mac":
        cli.main(["hub", "install"])
        assert "firewall is off" in capsys.readouterr().out and not svc.checks()[1:]
        box.firewall = "enabled"
    cli.main(["hub", "install"])
    out = capsys.readouterr().out
    first, by_hand = out.index("hub install --open-firewall"), out.index("Or by hand")
    assert first < by_hand < out.index("freerdp-session-hub", by_hand)
    assert not (box.rules if box.kind == "windows" else box.allowed)
    cli.main(["hub", "status"])
    shown = capsys.readouterr().out
    told = [c.text for c in svc.checks() if c.id == "session-hub-firewall"]
    shut = "can't reach this hub yet" if box.kind == "windows" else "nothing was opened in it"
    assert shut in out and shut in shown and shut in told[0]
    if box.kind == "windows":
        assert "stays closed" in out and out.count("protocol=") == 2
        assert all('"Cafe" is a public one' in said and "Home" not in said for said in (out, shown, told[1]))
    assert cli.main(["hub", "install", "--open-firewall", "--port", "3400"]) == 0
    assert "firewall now lets other devices in" in capsys.readouterr().out
    if box.kind == "windows":
        assert {w for rule in box.rules for w in rule if w[:5] in ("local", "proto")} == \
            {"localport=3400", "protocol=UDP", "protocol=TCP"}
    else:
        assert box.allowed == ["--add", "--unblockapp"]
    assert not any(shut in c.text for c in svc.checks())
    box.silent = 1  # a Mac that doesn't show its list: what install wrote down counts
    assert not any(shut in c.text for c in svc.checks())
    keyboard(monkeypatch, "y")
    assert cli.main(["hub", "uninstall"]) == 0 and nothing_left(box)
    if box.kind == "mac":
        assert box.allowed[-1] == "--remove"


def test_windows_firewall_that_is_off_keeps_nobody_out(box, capsys):
    if box.kind == "mac":
        pytest.skip("Windows only")
    box.off = ["Domain", "Private", "Public"]
    cli.main(["hub", "install"])
    assert "Windows' firewall" not in capsys.readouterr().out and not svc.checks()[1:]
    box.off = ["Public"]  # the network at home is still guarded, the one of the cafe isn't
    shut, = svc.checks()[1:]
    assert "can't reach this hub yet" in shut.text


def test_a_port_that_is_taken_for_ipv4_only(box, monkeypatch):
    """macOS lets :: have it then; here the stand-in for the system does."""
    asked = []

    class Socket:
        def __init__(self, family, kind):
            self.kind = kind

        __enter__ = lambda self: self
        __exit__ = setsockopt = lambda self, *args: None

        def bind(self, at):
            asked.append(at[0])
            if at[0] == "0.0.0.0" and self.kind == socket.SOCK_DGRAM:
                raise OSError(errno.EADDRINUSE, "in use")

    monkeypatch.setattr(svc.socket, "socket", Socket)
    with pytest.raises(svc.Stop, match=r"\(UDP\) is in use"):
        TAKEN("::", 3395)
    assert asked == ["0.0.0.0", "0.0.0.0"]


def test_a_hub_from_the_terminal_comes_along(box):
    own = rec.user_dir() / "hub"
    own.mkdir(parents=True)
    for name, text in {"line.key": "old key", "line.crt": "crt", "devices": "d", "running": "", "lock": ""}.items():
        (own / name).write_text(text, encoding="utf-8")
    assert cli.main(["hub", "install"]) == 0
    assert (svc.STATE / "line.key").read_text(encoding="utf-8") == "old key" and (own / "line.key").exists()
    assert not (svc.STATE / "running").exists()


def test_a_link_in_the_folder_is_not_kept_on_a_mac(box, monkeypatch, capsys):
    if box.kind != "mac":
        pytest.skip("only there the account goes")
    cli.main(["hub", "install"])
    (svc.STATE / "devices").symlink_to("/etc/passwd")
    assert cli.main(["hub", "uninstall"]) == 2
    assert "is no ordinary file" in capsys.readouterr().out and not box.on()
    keyboard(monkeypatch, "y")  # and with the key and the list it goes
    assert cli.main(["hub", "uninstall"]) == 0 and nothing_left(box)


@pytest.mark.parametrize("line, blocks", [
    ("", True),
    ("2 : /Applications/FreeRDP-Shadow.app/Contents/MacOS/freerdp-shadow-cli \n             (Allow", False),
    ("2 : /Applications/FreeRDP-Shadow.app \n             (Allow", False),
    ("2 : /Applications/FreeRDP-Shadow.app/Contents/MacOS/freerdp-shadow-cli \n             (Block", True),
])
def test_the_servers_own_check_reads_the_list_too(monkeypatch, line, blocks):
    """As macOS 15 says it: a program that isn't in the list is "permitted", and kept out."""
    said = {"--getglobalstate": "Firewall is enabled. (State = 1)",
            "--getappblocked": "Incoming connection to x is permitted.",
            "--listapps": "Total number of apps = 2 \n1 : /usr/bin/ssh \n             (Allow incoming connections)\n"
            + (f"{line} incoming connections)\n" if line else "")}
    monkeypatch.setattr(macos, "run", lambda cmd, **_: subprocess.CompletedProcess(cmd, 0, said[cmd[1]], ""))
    assert macos.app_firewall_blocks() is blocks
    said["--listapps"] = ""
    assert not macos.app_firewall_blocks()  # it doesn't say
