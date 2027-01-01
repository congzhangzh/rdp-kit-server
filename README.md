## English

# rdp-kit-server

Share this computer's desktop with a remote desktop client in one command, on Windows, Linux and macOS. It installs
FreeRDP's server (AV1 video, sound, camera) the way each system expects, checks it, and removes it cleanly.

## Quick start

1. Install uv (once): https://docs.astral.sh/uv/getting-started/installation/
2. Install the server:

   ```
   uvx rdp-kit-server install
   ```

   It asks for administrator rights once, and says what it will add and why.
3. Check it:

   ```
   uvx rdp-kit-server doctor
   ```

   One line per check; a problem comes with the fix.

   - `uvx rdp-kit-server status`: the server at a glance (running or not, where it listens, how many clients are
     connected), with no administrator rights. `doctor` stays the deep check.
   - `uvx rdp-kit-server restart`: after you change the server's own settings (such as
     ~/.config/freerdp/shadow/shadow.conf, which install doesn't touch), the server reads them again. It asks first
     if clients are connected; their sessions stay.

## Where it runs

Tested on 2027-01-01 (Windows and macOS on 2026-12-31) with the server and the app
([RDP Kit Client](https://github.com/congzhangzh/rdp-kit-client)) of release 20261231.4:

| System | x86_64 | arm64 | Remarks |
|---|:-:|:-:|---|
| Debian 13 | ✅ | – | GNOME and the session manager too |
| Debian testing | ✅ | ✅ | Also the whole install with GNOME and the session manager |
| Debian 12 | ✅ | – | Its own GNOME, 43, is too old: you would see the picture, but couldn't type or click. GNOME 45 or newer is needed |
| Ubuntu 24.04, Ubuntu 26.04, Ubuntu 26.10 | ✅ | – | |
| Ubuntu 22.04 | ✅ | – | Its own GNOME, 42, is too old: you would see the picture, but couldn't type or click. GNOME 45 or newer is needed |
| Fedora 44, Fedora 45, Fedora Rawhide | ✅ | – | |
| AlmaLinux 10, CentOS Stream 10 | ✅ | – | |
| AlmaLinux 9 | ✅ | – | Its own GNOME, 40, is too old: you would see the picture, but couldn't type or click. GNOME 45 or newer is needed |
| Arch Linux | ✅ | – | From 20270101.2: before it, `install` doesn't name the packages for Arch. Arch is made for x86_64 only |
| openSUSE Leap 16.0, openSUSE Leap 16.1, openSUSE Tumbleweed | ✅ | – | From 20270101.3: with an older server nobody can connect |
| Windows Server 2025 | ✅ | – | Install, login, a session and removal, on GitHub's machines. Not on a PC with a screen of its own |
| Windows 11 | – | ✅ | Install, login, a session and removal, on GitHub's machines. Not on a PC with a screen of its own |
| macOS 15 | ⛔ | ✅ | Apple silicon only: there is no server for Intel Macs. On GitHub's machines: install, removal, another user refused, and a session with the login off. Not tested: the owner's own login, and a Mac with a screen of its own |

✅ tested · ⛔ unsupported, for the reason named · – not tested

- **Linux** was tested in a container of each system, with a virtual screen (X11): the packages that `install` names, then
  the server, the app's window, a login with the app's client, the picture and typing. Without a real screen, a graphics
  card or sound.
- **GNOME and the session manager** (a login starts a desktop of your own) were tested on Debian testing and Debian 13
  only, in a container too. Which desktops each way needs: see "Notes".
- **RISC-V:** unsupported, there is no server for it in our releases.

## Connect from another computer

The server listens on this computer only (127.0.0.1, port 3388); clients come in over SSH:

```
ssh -L 13388:127.0.0.1:3388 <user>@<this computer>
```

then open `127.0.0.1:13388` in a client, for example `uvx rdp-kit-client`.

**Linux: with a browser, and nothing to install where you sit.** The server brings a web gateway, on port 3390 of its own
computer. One SSH line leads a browser on another computer to it:

```
ssh -N -L 13390:127.0.0.1:3390 <user>@<this computer>
```

Chrome, Edge and Firefox; Safari doesn't let the page open such a connection. Then open the link that
`uvx rdp-kit-server link` prints on this computer. It fills the
[web client](https://congzhangzh.github.io/freerdp-web/) in and names the server's certificate, so the browser takes no
other one. (Without the link: Advanced, the gateway `127.0.0.1:13390`. The browser then trusts the certificate it meets
first.)

The gateway listens on 127.0.0.1 and ::1 only, lets in the web client's page only (`--web-origins
https://rdp.example.org` names others, comma separated), and leads to this server and nowhere else. What it opens: every
user and program on this computer reaches the login screen there, as on port 3388. `install` turns it on, and so does the first
update from a version without it; `uvx rdp-kit-server install --disable-web-gateway` turns it off and an update keeps that
(`--enable-web-gateway` turns it on again). With `--socket` there is none. If something else has port 3390, the server
runs without it, and `doctor` says who has the port.

**Linux, session manager: a socket instead of a port.** `uvx rdp-kit-server install --socket` makes the server listen on
a file, `/run/freerdp-sesman/sesman.socket`, instead of port 3388. Only members of the group `freerdp-sesman` can open
it; install adds you (log in again, or run `newgrp freerdp-sesman`, to use it in a terminal that was already open).
Clients come in over SSH the same way, to the socket:

```
ssh -L 13388:/run/freerdp-sesman/sesman.socket <user>@<this computer>
```

then open `127.0.0.1:13388` in a client. `<user>` must be allowed: `uvx rdp-kit-server allow <user>` (and `deny <user>`
to take it back); that user then logs out and in again once.

**Linux: UDP on your own network.** RDP can also carry the session over UDP, which can be smoother on a long or lossy
link. UDP can't go through an SSH tunnel, so the client must reach this computer directly: on the same network, or over
your own mesh. Install the server on this computer's address in that network, with UDP:

```
uvx rdp-kit-server install --bind <this computer's address on that network> --enable-udp
```

On GNOME that's the session manager, and every user's session gets UDP, headless sessions too. RDP Kit Client then uses UDP by
itself (Advanced tab, **Transport**: Auto, its default); with TCP only it doesn't. If UDP drops
during a session, the client reconnects over TCP by itself, and your desktop stays as it was. If a firewall runs on this
computer, add `--open-firewall` to let both TCP and UDP in on that port. Bind only an address that can't be reached from
the internet. A session that was already running gets UDP once its server starts again (after you sign out, or after an
update). `uvx rdp-kit-server install --disable-udp` turns UDP off again. With `--socket` there's no UDP: a socket has no
network address.

QUIC is our own transport between the kit's server and clients (Windows' own Remote Desktop doesn't have it). Like UDP it
can be smoother on a lossy link, and it needs the same direct connection:

```
uvx rdp-kit-server install --bind <this computer's address on that network> --enable-quic
```

One port for all: the server takes QUIC on the UDP of its TCP port (3388), beside RDP's own UDP, on the addresses it
listens on for TCP, so forwarding TCP and UDP of that one port is enough. An update moves an install that had UDP
3387, QUIC's port before, to the one port by itself. Update the server first, then the clients: older clients that
still dial 3387 connect over TCP, and a new client against an older server waits about 5 s, then connects over TCP
(`--enable-quic=<port>` puts QUIC on another port). RDP Kit Client tries QUIC by itself
(Advanced tab, **Transport**: Auto, its default), on the connection's own port, and when nothing answers there it
connects over TCP. With the session manager, a connection over QUIC can start your desktop too, also after a restart or a
logout: a small server without a desktop waits for you, and the desktop starts only after a good login. For that,
your own background services (`systemctl --user`) run from the start of the computer and go on after a logout;
`--enable-quic=off` ends that too. The very first connection to a computer that was just set up goes over TCP (use
"Auto"). So does the first one after a restart or a logout when your home folder is locked until you log in. When a
second account uses our server on this computer, or may use it, that first one goes over QUIC only from the app, and
only if you have logged in over QUIC before, in the last 30 days: the app then holds a random one-time ticket that
tells the server whose desktop is meant. It logs nobody in. The browser and older apps go over TCP there. The session
manager's install puts you on its pre-start list (`/etc/freerdp/sesman/prestart`, one user name per line), so it
starts your server while your desktop session runs and your first connection after a reboot goes over QUIC too (it
needs RDP's own UDP, which `--enable-quic` turns on with it unless you chose `--disable-udp`; `--disable-prestart`
leaves you off, uninstall takes off only your line; `doctor` shows who is on it). `doctor` shows "QUIC on UDP 3388,
..., the one port with TCP" and, when a firewall runs, the command that lets it in (`--open-firewall` does it for
you). With the session manager, one user at a time takes QUIC: another user's session stays on TCP. QUIC sends with
BBR, which keeps the picture smooth on a lossy link but takes most of a slow link shared with others' downloads; a
client's `/quic-cc:cubic` leaves them room. `--enable-quic=off` turns it off again. With `--socket` there's no QUIC.

The web client connects over QUIC too, as WebTransport, on the same UDP port: no gateway in between. It comes with
`--enable-quic` (no switch of its own), for the web client's own page; `--web-origins https://rdp.example.org` names
other pages (comma separated). Only https pages, or a page on this computer (http://localhost), can use it: a
browser's rule. Your browser may ask whether the page may reach your local network. Choose Allow: your server is
there. While your desktop session runs, install ends with a ready link: open it in a browser on the other
computer, and it connects directly from the first time (`uvx rdp-kit-server link` shows it again, or says what is
missing). A connection through the gateway does it too: the server tells the page its port and certificates, and the
next connects use WebTransport by themselves (Automatic, in the page's Advanced settings, falls back to the gateway
and says why). The server keeps a year of certificates and renews them itself; `doctor` says until when.

UDP doesn't cross an SSH tunnel, so the page uses WebTransport only at an address browsers reach over UDP. The kit
names it to the server by itself: the first `--bind` address other computers reach (a mesh or LAN address).
`--web-host <name>` names another one, for a path the kit can't see (a NAT or a port forward); an update keeps
it, and `--web-host auto` goes back to the `--bind` address. With only 127.0.0.1 (the SSH way) the page stays on the
gateway, with no wait. `doctor` says the address.

On **Windows and macOS** the same command turns QUIC on, and browsers connect directly from the first time. The session
manager, the pre-start list and the first connection through TCP or the gateway described above are for Linux only. Install
prints a ready link near its end: open it in a browser on the other computer. To see it again, run
`uvx rdp-kit-server link` in an administrator's PowerShell on Windows, or `sudo uvx rdp-kit-server link` on a Mac: only
administrators can read the server's certificates. Windows Firewall usually keeps other computers out: add
`--open-firewall` to the install command and it lets TCP and UDP in on that port, on private and domain networks only. If
Windows treats your network as public, install and `doctor` say so, and how to change it. If the Mac's own firewall
is on, the same switch lets the server in. *On the Mac we haven't tried this yet.*

## Reach it by an ID, through a hub of your own (a preview)

No VPN, no address to remember and no router settings at the computer you reach. One of your
computers runs the hub; the others must be able to reach its port 3395 (behind a router at home,
open that one port there, for UDP and TCP). Where their networks allow it, the two computers then talk
straight to each other; where not, the hub carries everything, sealed. A network that lets no UDP
through works too, over TCP.

```
uvx rdp-kit-server hub                         # on the hub's computer: runs the hub until you close it
uvx rdp-kit-server hub invite computer         # there, in a second window: a code for one computer
uvx rdp-kit-server hub invite app              # and a code for the place where you sit
uvx rdp-kit-server hub invite web <hub>        # or a link for a browser: nothing to install where you sit
uvx rdp-kit-server hub join <hub> <code>       # on the computer to be reached, after install
uvx rdp-kit-client hub join <hub> <code>       # where you sit, once
uvx rdp-kit-client hub connect <ID or name>
```

The computer you reach can run Linux, Windows or macOS. `join`
makes no firewall rule: when the direct way is blocked, the hub carries the connection, encrypted from
end to end. Where you sit, it can be Linux, a Mac or Windows. On Windows, type the commands with `uvx`
as they stand here, in Windows Terminal or PowerShell.

`<hub>` is the address of the hub's computer. Each code lets one device in, once, within 10 minutes.
Every device gets an ID of nine digits that stays the same; a name is optional (`hub name`). `hub list`
and `hub remove <ID or name>` at the hub show the devices and end one's access. On the computer to be
reached, `join` adds one service, `rdp-kit-hub`, that keeps its line to the hub; `hub leave` takes it
away again, and so does `uninstall`. Give a code only to people you trust: whoever has joined sees the
names of all computers of the hub and reaches their login, and your password is the lock there.

**Keep the hub running:** a hub must always be on: a computer that sleeps takes it away from everybody.
On the hub's computer (Linux with systemd, Windows or macOS), `uvx rdp-kit-server hub install
--address <hub>` makes it a service, now and after every restart; `--dry-run` only shows what it would
do. It asks for administrator rights once and runs under an account of its own. It opens nothing
in this computer's firewall by itself: on Windows and a Mac add `--open-firewall`, on Linux open port 3395
yourself, for UDP and TCP. With the address, every line that `hub invite` prints is
ready to paste. A hub that ran in the terminal keeps its key, its list and the IDs: close it first; they
are copied, the old folder stays, and no device has to join again. `hub status` shows whether the hub
runs and which devices are connected. `invite`, `list` and `remove` then need administrator rights.
`update` and `rollback` of the server bring the hub along; open desktops that go through it break off for
a moment. `hub uninstall` takes the service away and asks whether the key and the list go too (they stay
unless you say yes); the server's own `uninstall` leaves this service alone. A Mac that is both
the hub and a computer behind it needs `--open-firewall` too, while its firewall is on.

**In a browser:** `hub invite web <hub>` prints a link. Open it once in the browser you want to use,
press Join, and pick your computer from the list; after that, [the
page](https://congzhangzh.github.io/freerdp-web/) knows your hub. The browser must reach the hub over
UDP, and everything goes through the hub, sealed all the way to the computer. The browser keeps its own
key: whoever uses that browser profile sees the names of your computers, and your password is the lock
there. Tried in Chromium. Firefox 153 passed a shorter test without a real desktop; Safari isn't tried
yet. That key belongs to the whole site address, `congzhangzh.github.io`: our other pages there could
read it too, and so could anyone who got control of one of them. Only this project's GitHub account
publishes there. If you don't want to rely on that, run your own copy of the page (over https) and name
it with `--page`. The hub answers browsers only while at least one is on its list, and for up to a day
after the last link was made; otherwise that door is closed.

## Moving from xrdp

Our server can run beside xrdp, so you can try it and keep xrdp as the way back.

1. Install it: `uvx rdp-kit-server install`. On GNOME it takes the session manager mode; xrdp keeps running on its own
   port (3389 by default).
2. Connect over SSH as in "Connect from another computer". Our server listens on this computer only (127.0.0.1:3388),
   not on the network as xrdp does by default.
3. When you're happy, stop xrdp: `sudo systemctl disable --now xrdp xrdp-sesman`. To go back:
   `sudo systemctl enable --now xrdp`.

What changes:

- **Your desktop:** you log in straight into your own GNOME session. You must be logged in to it on this computer; to
  have one started for you, as xrdp does, install with `--mode headless`. There's no xrdp login screen; to start KDE Plasma
  or sway instead of GNOME, see "Choose your desktop". On an X11 desktop (Xfce, MATE…), install shares the desktop
  you're logged in to; it doesn't start X11 sessions of its own.
- **Files:** copy and paste files and pictures both ways, in GNOME too (xrdp does that only in Xorg sessions).
- **Your drives:** a drive the client shares appears in `~/RemoteDrives/<name>` (xrdp: `~/thinclient_drives`).
- **The same session again:** a reconnect takes you back to the session you left, as with xrdp.
- `uvx rdp-kit-server doctor` tells you when xrdp is still running, and that the two can run side by side.

## Remove it

```
uvx rdp-kit-server uninstall
```

It removes exactly what install added (it kept a record), nothing else.

- **Linux, session manager:** headless GNOME sessions it started keep running (they may hold someone's work), and
  uninstall says so; add `--end-sessions` to end them too.
- **macOS:** a line stays in launchd's own list, saying the FreeRDP Shadow service was allowed (two, if you updated
  from an older, unsigned version); it starts nothing (macOS has no command to remove it).
- **An earlier FreeRDP Shadow on this computer:** install replaces the kit's own server, installed by hand from its zip,
  by itself (on Linux the old files are kept, renamed). If a client is still connected to it, install stops and asks you
  to disconnect first. For anything it doesn't recognise as the kit's, install changes nothing and prints the exact
  commands to remove it (on Windows, in an administrator PowerShell); run them, then run install again.

## Notes

- **Linux:** install picks the mode itself. On GNOME, and on Wayland with KDE Plasma (KWin 6.8 or newer) or sway (1.12 or
  newer), that's the session manager: you can connect while you're logged in to your desktop on this computer. To connect
  when nobody is logged in, for example after a restart, run `uvx rdp-kit-server install --mode headless` once; the server
  then starts a desktop for you. On another desktop, or KDE Plasma on X11, install shares your own desktop.
  An update keeps the mode you have. `--mode sesman|user-unit|headless` chooses it yourself.
- **macOS:** FreeRDP Shadow needs two permissions, Screen & System Audio Recording and Accessibility; when they're
  missing and you're at the Mac, install opens System Settings at both for you: allow FreeRDP Shadow there. `doctor`
  says when one is still missing. Signed with a Developer ID: later updates should keep the permissions. The first
  update from an older, unsigned version asks once more: remove the old FreeRDP Shadow entry (−), then allow the new
  one.
- **Updates:** running install again updates in place and keeps your choices. With the session manager, an update
  briefly disconnects connected clients; their sessions stay, and they can reconnect at once. install asks first when
  clients are connected. New settings reach a user's session at the next connection. If an older setting file of yours would stop the
  new options from working, install asks before moving it aside, and uninstall puts it back; `update` leaves it.
- **Updating safely.** To see what an update would change, without changing anything:
  `uvx rdp-kit-server install --dry-run` (no administrator rights needed). On Linux and Windows every update keeps the
  version before it; on macOS not yet: there `rollback` prints the command that installs the earlier version.
  `uvx rdp-kit-server rollback` brings it back, with the settings it had (`rollback --dry-run` shows what it would do;
  `rollback` again returns to the newer one). Where the server could then be reached by more than now (another address,
  UDP, QUIC), it asks first; without a terminal it stops, and `rollback --wider` says yes. Your desktop choice and your
  sessions are never touched; connected clients are disconnected for a moment.
- **Is there a newer version?** `uvx rdp-kit-server update --check` looks once and changes nothing. Nobody is asked
  otherwise: `uvx rdp-kit-server update --auto on` lets `status` look too, once a day and only at a terminal (off as it
  comes; `--auto off` again). What is asked, and of whom: one request over https to GitHub (`api.github.com`) for the
  public list of our releases. It carries no version, no name and nothing about you or your computer; GitHub sees your
  internet address, as with any web page.
- **Update.** `uvx rdp-kit-server update` gets the newest version, checks it and puts it here; nothing ever starts it but
  you. Your connection drops for a few seconds and every setting stays. If the new server doesn't answer within 60
  seconds, at every address where the old one did, the one you had comes back by itself, also when the update is cut off
  (a full disk, a power cut: at the next start); `rollback` goes back by hand. Before anything is replaced,
  GitHub's and PyPI's SHA-256 of the file must be the same, PyPI's provenance must say that our own release workflow made
  it, the signature under that must be good and really that workflow's, and what `uv` downloaded must have that SHA-256.
  Any doubt changes nothing and is said; a check that can't run is a doubt too, and the message then names
  the command that installs without it. The signature is checked with
  PyPI's and Sigstore's own code ([pypi-attestations](https://pypi.org/project/pypi-attestations/)), which is no part of this program:
  `uv` gets it from PyPI at the first update (about 14 MB, 50 MB on the disk, kept in `uv`'s cache), every file held
  against a SHA-256 that is in this program, and each check asks Sigstore (`tuf-repo-cdn.sigstore.dev`) for its list of trusted keys. That code
  doesn't exist for RISC-V: there `update` works with the other checks and says that the signature is not checked. The
  downloads are `uv`'s, from PyPI, which is told `uv`'s version and the kind of your system, as at every install.
  On a Mac, on Windows, and when it came another way than `uvx` or `uv tool install`, it only shows the command.
- **Camera:** clients can share their camera into this desktop: Windows 11 and Windows Server 2025, and Linux with
  v4l2loopback. On Linux, `uvx rdp-kit-server install --enable-camera` sets it up (off by default): it loads
  v4l2loopback as "FreeRDP Camera", now and at every start, and adds you to the group `video`; then sign out completely
  (or restart) once. An app that starts by itself when you sign in may open the camera before it is ready and show no
  picture; close it and open it again. Browsers find the camera by themselves. `--disable-camera` takes it back, and
  uninstall removes it. It changes the system, so install asks for your password once (sudo) for that part, in every
  mode. If the v4l2loopback package isn't installed, install prints the command for your distribution. On macOS: not
  yet (it needs two Apple profiles and a test on a real Mac).
- **USB from clients (Linux, preview):** `uvx rdp-kit-server install --enable-usb=0781:5581,046d:c52b`: list each device
  as vid:pid (`lsusb` on a Linux client or `usbipd list` on a Windows client shows them). Sign out and back in once.
  `--disable-usb` takes it back.
- **Shared drives (Linux, preview):** a folder or drive the client shares appears in `~/RemoteDrives/<name>` while it's
  connected, and is gone when it leaves. It's your own mount, so nobody else on the computer sees it. To share one, use
  RDP Kit Client's Devices tab → Shared folders; FreeRDP's `/drive:<name>,<folder>`; or Windows Remote Desktop's Local
  Resources → More… → Drives. It needs the package `fuse3`; `doctor` says when it's missing.
- **A locked desktop:** if your GNOME or KDE Plasma desktop is locked, logging in over RDP with your account's password unlocks it, so
  you type your password only once. The computer's own screen then shows the unlocked desktop too: anyone sitting at it
  can see and use it. It locks again when you disconnect.
- **GNOME 51: typing does nothing after you log in to a locked desktop.** Click into the window once before you type; if the overview opens, click again. This is a known fault in GNOME 51.
- **Video codecs:** the server offers HEVC, AV1 and AV2, and also H.264 4:2:0 (which Windows' own Remote Desktop uses):
  on Windows and macOS always, on Linux when the graphics card can encode it (VA-API; `doctor` says why not). Each codec
  has its own switch: `--disable-hevc` turns it off, `--enable-hevc` back on, and a value sets a ceiling, bit depth
  first, then colour: `--enable-hevc=10:420`, `--enable-hevc=420` or `--enable-hevc=8`. Your client chooses colour
  (4:4:4 for sharp text, 4:2:0 smaller) and bit depth for each codec, up to that ceiling. By default HEVC goes up to
  4:4:4 and 10-bit on every system, the Mac included; when the client leaves the colour open, the server chooses,
  hardware first. H.264 is always 8-bit. AV1 and AV2 are 8-bit too, unless the app asks for 10-bit by name; the server
  then encodes it in software. H.264 is 4:2:0 by default (on Windows its 4:4:4 is blocky);
  `--enable-h264=444` turns 4:4:4 on. UDP: `--enable-udp` / `--disable-udp` (off by default). On Linux, HEVC 4:2:0 8-bit
  is encoded on the GPU when it can (VA-API), with far less CPU; its other forms stay in software. The session manager's
  install adds you and each headless user to the GPU's group (`render`) for that, and uninstall takes out only those it
  added; `doctor` names anyone who can't use the GPU.
- **Another address or port:** `--bind <address> --port <n>` (by default 127.0.0.1 and 3388). An address other than
  127.0.0.1 or ::1 lets other computers reach this server directly, without SSH; the password is then the only lock;
  `doctor` warns about it. The same on Windows and macOS, with `--enable-udp` for RDP's UDP. Bind your mesh or VPN
  address, not `0.0.0.0`, which opens it on every network the computer is on, café Wi-Fi included. The firewall is never
  touched unless you add `--open-firewall` (Windows: one rule for that address, private and domain networks only; macOS:
  the application firewall lets the server in), and uninstall removes it again. On Linux, `--open-firewall` lets the
  port in through the firewall that runs (firewalld or ufw).
- **Several addresses:** `uvx rdp-kit-server install --bind 127.0.0.1,192.0.2.20` listens on both (up to 5), TCP and
  UDP. If an address isn't there yet when the server starts (a VPN or mesh that comes up later), the server serves the
  others and keeps trying it every 5 seconds; `--missing-address error` makes it refuse to start instead.
- **BBR (Linux, session manager):** the clients' connections use BBR by default, a congestion control that keeps the
  picture smooth on a lossy link (Wi-Fi, mobile, long distance; in our test at 1 % loss: 27-30 frames/s instead of 13).
  On a slow link shared with others' downloads it takes most of it (in our test, on a link with a small router buffer,
  other downloads kept less than a third of the bandwidth): there `uvx rdp-kit-server install --tcp-congestion cubic`
  leaves them room; `system` uses the computer's own setting (CUBIC on most Linux;
  `sysctl net.ipv4.tcp_congestion_control` shows it), and `bbr` goes back. The server of your own desktop
  (`--mode user-unit`) can't choose it per connection: `--tcp-congestion bbr` there prints the command to set it for the
  whole computer.
- **Memory of an unused desktop (Linux, session manager, GNOME; off by default):**
  `uvx rdp-kit-server install --free-memory-after 10` gives the memory of the picture back once nobody was connected for
  10 minutes. Your desktop and its programs go on, and the next connection gets a new picture. `0` turns it off.
- **Choose your desktop:** a session the session manager starts for you (after `install --mode headless`) is GNOME unless you choose another: `uvx rdp-kit-server desktop plasma` (or `sway`, `soul`, `gnome`), and your next new session uses it; a session you already have keeps its desktop until you sign out of it. If that desktop is missing or too old here, the command says so, with the command to fix it; `uvx rdp-kit-server desktop` alone says which one you have. **KDE Plasma** (KWin 6.8 or newer) has the picture, keys and pointer, resizing and several monitors, the clipboard (text both ways; with our Linux app also files both ways, and pictures you copy in the session), sound, your shared drives, and reconnecting to the same session. With KDE, the main monitor's desktop can come out a little smaller than your window: up to 7 pixels narrower and 1 pixel shorter, and that thin edge stays black. Without a GPU, KWin draws in software through `/dev/udmabuf`, and your account must be able to open it: `ls -l /dev/udmabuf` shows its group (often `kvm`); add yourself with `sudo usermod -aG kvm $USER` (that group's name), then sign out and in again. **sway** (1.12 or newer): `uvx rdp-kit-server desktop sway`. It has the picture, keys and pointer, resizing and several monitors, the clipboard (text both ways; with our Linux app also files both ways, and pictures you copy in the session), sound, your shared drives, and reconnecting to the same session. Your own computer draws the mouse pointer, as on GNOME and KDE, so it stays sharp and follows your hand; with an older sway it can be part of the picture. Other compositors built on wlroots may work too, with one monitor, but only sway is tested. Not yet: unlocking a locked desktop with your RDP login.
- **Your own Plasma or sway:** if you're already logged in to KDE Plasma or sway on this computer, the session manager
  shares that desktop as it is: its own monitors, which your client scales. The computer's own screen shows everything
  you do, so anyone sitting at it can see and use it. If that desktop is locked, the RDP login unlocks Plasma; on sway you see its lock screen and type your password there. When you disconnect, a KDE desktop that was locked when you
  connected is locked again. A sway desktop isn't locked for you, so lock it yourself before you disconnect if someone
  could be at the computer.

---

## 中文

# rdp-kit-server

一条命令，把这台电脑的桌面共享给远程桌面客户端，支持 Windows、Linux 和 macOS。它按各系统的方式安装 FreeRDP 服务器（AV1 视频、声音、摄像头），检查它，并干净地卸载。

## 快速开始

1. 安装 uv（一次）：https://docs.astral.sh/uv/getting-started/installation/
2. 安装服务器：

   ```
   uvx rdp-kit-server install
   ```

   它只请求一次管理员权限，并说明要添加什么、为什么。
3. 检查：

   ```
   uvx rdp-kit-server doctor
   ```

   每项检查一行；有问题时附带修复方法。

   - `uvx rdp-kit-server status`：一眼看清服务器（是否在运行、监听在哪里、连着几个客户端），不需要管理员权限。`doctor` 仍是深入检查。
   - `uvx rdp-kit-server restart`：你改了服务器自己的设置后（比如 ~/.config/freerdp/shadow/shadow.conf，安装程序不会碰它），让服务器重新读取。如果有客户端连着，会先问你；它们的会话保留。

## 支持的系统

2027-01-01（Windows 和 macOS 是 2026-12-31）用 20261231.4 版的服务器和客户端应用（[RDP Kit Client](https://github.com/congzhangzh/rdp-kit-client)）测试：

| 系统 | x86_64 | arm64 | 说明 |
|---|:-:|:-:|---|
| Debian 13 | ✅ | – | GNOME 和会话管理器也测试过 |
| Debian testing | ✅ | ✅ | 还测试了带 GNOME 和会话管理器的完整安装 |
| Debian 12 | ✅ | – | 系统自带的 GNOME 43 太旧：能看到画面，但不能打字和点击。需要 GNOME 45 或更新 |
| Ubuntu 24.04, Ubuntu 26.04, Ubuntu 26.10 | ✅ | – | |
| Ubuntu 22.04 | ✅ | – | 系统自带的 GNOME 42 太旧：能看到画面，但不能打字和点击。需要 GNOME 45 或更新 |
| Fedora 44, Fedora 45, Fedora Rawhide | ✅ | – | |
| AlmaLinux 10, CentOS Stream 10 | ✅ | – | |
| AlmaLinux 9 | ✅ | – | 系统自带的 GNOME 40 太旧：能看到画面，但不能打字和点击。需要 GNOME 45 或更新 |
| Arch Linux | ✅ | – | 从 20270101.2 起：更早的版本里，`install` 不会列出 Arch 的软件包。Arch 只有 x86_64 版 |
| openSUSE Leap 16.0, openSUSE Leap 16.1, openSUSE Tumbleweed | ✅ | – | 从 20270101.3 起：用更早的服务器，没有人能连上 |
| Windows Server 2025 | ✅ | – | 在 GitHub 的机器上测试了安装、登录、会话和卸载。没有在带显示器的真实电脑上测试 |
| Windows 11 | – | ✅ | 在 GitHub 的机器上测试了安装、登录、会话和卸载。没有在带显示器的真实电脑上测试 |
| macOS 15 | ⛔ | ✅ | 只支持 Apple 芯片：没有给 Intel Mac 的服务器。在 GitHub 的机器上测试了安装、卸载、拒绝其他用户，以及关闭登录验证的会话。没有测试：主人自己的登录，以及带显示器的真实 Mac |

✅ 已测试 · ⛔ 不支持，原因见说明 · – 未测试

- **Linux** 是在每个系统的容器里、用虚拟屏幕（X11）测试的：先装上 `install` 列出的软件包，然后测试服务器、应用的窗口、用应用的客户端登录、画面和打字。没有真实的屏幕、显卡和声音。
- **GNOME 和会话管理器**（登录后为你启动自己的桌面）只在 Debian testing 和 Debian 13 上测试过，也是在容器里。每种方式需要什么桌面，见“说明”一节。
- **RISC-V：** 不支持，我们的发布里没有给它的服务器。

## 从另一台电脑连接

服务器只在本机监听（127.0.0.1，端口 3388）；客户端通过 SSH 连接：

```
ssh -L 13388:127.0.0.1:3388 <用户>@<这台电脑>
```

然后在客户端中打开 `127.0.0.1:13388`，例如 `uvx rdp-kit-client`。

**Linux：用浏览器连接，你手边的电脑上什么都不用装。** 服务器自带一个网页网关，在服务器那台电脑的 3390 端口上。另一台电脑上的浏览器，用一行 SSH 就能到达：

```
ssh -N -L 13390:127.0.0.1:3390 <用户>@<这台电脑>
```

可以用 Chrome、Edge 和 Firefox；Safari 不允许页面打开这样的连接。然后打开 `uvx rdp-kit-server link` 在这台电脑上给出的链接。它会填好[网页客户端](https://congzhangzh.github.io/freerdp-web/)，并写明服务器的证书，所以浏览器不接受别的证书。（不用链接时：在“高级”里把网关填成 `127.0.0.1:13390`；这时浏览器会信任它第一次遇到的证书。）

网关只监听 127.0.0.1 和 ::1，只让网页客户端自己的页面进来（`--web-origins https://rdp.example.org` 可以指定其他页面，用逗号分隔），并且只通向这个服务器。它开放了什么：这台电脑上的每个用户和程序都能从那里到达登录界面，和 3388 端口一样。`install` 会打开它，从没有它的版本第一次更新时也会打开；`uvx rdp-kit-server install --disable-web-gateway` 关闭它，以后的更新会保持关闭（`--enable-web-gateway` 重新打开）。使用 `--socket` 时没有网关。如果 3390 端口已被别的程序占用，服务器照常运行，只是没有网关，`doctor` 会说明是谁占用了端口。

**Linux 会话管理器：用套接字代替端口。** `uvx rdp-kit-server install --socket` 让服务器在一个文件 `/run/freerdp-sesman/sesman.socket` 上监听，而不是端口 3388。只有 `freerdp-sesman` 组的成员能打开它；安装时会把你加入这个组（重新登录，或运行 `newgrp freerdp-sesman`，才能在已经打开的终端里使用）。客户端同样通过 SSH 连接，只是连到这个套接字：

```
ssh -L 13388:/run/freerdp-sesman/sesman.socket <用户>@<这台电脑>
```

然后在客户端中打开 `127.0.0.1:13388`。`<用户>` 必须被允许：`uvx rdp-kit-server allow <用户>`（撤销用 `deny <用户>`）；之后那个用户要注销再登录一次。

**Linux：在你自己的网络上用 UDP。** RDP 也可以通过 UDP 传输会话，在距离远或丢包的线路上可能更流畅。UDP 不能经过 SSH 隧道，所以客户端必须能直接到达这台电脑：在同一个网络里，或者通过你自己的网状网络。在这台电脑在那个网络里的地址上安装服务器，并打开 UDP：

```
uvx rdp-kit-server install --bind <这台电脑在那个网络里的地址> --enable-udp
```

在 GNOME 上这就是会话管理器，每个用户的会话都能用 UDP，无头会话也一样。RDP Kit Client 会自己使用 UDP（“高级”页的**传输方式**：自动，这是默认值）；选“仅 TCP”时不用。如果会话中 UDP
断了，客户端会自动改用 TCP 重新连接，你的桌面保持原样。如果这台电脑上运行着防火墙，加上 `--open-firewall`，就会在那个端口上同时放行 TCP 和 UDP。只绑定互联网上到达不了的地址。已经在运行的会话，要等它的服务器重新启动后（你注销之后，或者更新之后）才会用上
UDP。`uvx rdp-kit-server install --disable-udp` 可以再关掉 UDP。使用 `--socket` 时没有 UDP：套接字没有网络地址。

QUIC 是我们自己的传输方式，用在本套件的服务器和客户端之间（Windows 自带的远程桌面没有它）。和 UDP 一样，它在有丢包的线路上可能更流畅，也同样需要直接连接：

```
uvx rdp-kit-server install --bind <这台电脑在那个网络里的地址> --enable-quic
```

一个端口通用：服务器在它的 TCP 端口（3388）的 UDP 上接收 QUIC，和 RDP 自己的 UDP 共用，地址就是它监听 TCP 的那些地址，所以只要转发这一个端口的 TCP 和 UDP 就够了。以前装在 UDP 3387（QUIC 以前的端口）上的，更新时会自动移到这个统一的端口；还在连 3387 的旧版客户端会改用 TCP 连接，所以客户端也请一起更新（用 `--enable-quic=<端口>` 可以让 QUIC 用另一个端口）。RDP Kit Client 会自己尝试 QUIC（“高级”页的**传输方式**：自动，这是默认值），用的是连接本身的端口；那里没有回应时用 TCP 连接。使用会话管理器时，QUIC 连接也能启动你的桌面，重启或注销之后也一样：一个不带桌面的小服务器在等你，登录成功后才启动桌面。为此，你自己的后台服务（`systemctl --user`）从电脑启动时就开始运行，注销后也继续运行；`--enable-quic=off` 会把这一点也关掉。刚装好的电脑，最初的第一次连接走 TCP（请用“自动”）；你的主目录在登录之前是锁着的时候，重启或注销后的第一次连接也走 TCP。同一台电脑上还有别的账户使用或可以使用我们的服务器时，这第一次连接只有从应用连接、并且你在最近 30 天内通过 QUIC 登录过，才走 QUIC：这时应用持有一张随机的一次性票据，告诉服务器要连的是谁的桌面。票据不能用来登录。浏览器和旧版应用在这种情况下走 TCP。会话管理器的安装会把你加入它的预启动名单（`/etc/freerdp/sesman/prestart`，每行一个用户名），这样在你的桌面会话运行时它就先启动你的服务器，重启后的第一次连接也走 QUIC（需要 RDP 自己的 UDP：`--enable-quic` 会一起打开它，除非你用过 `--disable-udp`；`--disable-prestart` 不加入，卸载只删掉你那一行；`doctor` 显示名单上有谁）。`doctor` 会显示 “QUIC on UDP 3388, ..., the one port with TCP”，有防火墙运行时还会给出放行的命令（`--open-firewall` 会替你做）。使用会话管理器时，同一时间只有一个用户能用 QUIC：其他用户的会话照旧用 TCP。QUIC 用 BBR 发送：在有丢包的线路上画面保持流畅，但在和别人的下载共用的慢速线路上会占去大部分带宽；客户端加上 `/quic-cc:cubic` 就会给它们留出余地。`--enable-quic=off` 可以再关掉它。使用 `--socket` 时没有 QUIC。

网页客户端也通过 QUIC 连接，用的是 WebTransport，在同一个 UDP 端口上，中间不经过网关。它随 `--enable-quic` 一起打开（没有单独的开关），供网页客户端自己的页面使用；`--web-origins https://rdp.example.org` 可以指定其他页面（用逗号分隔）。只有 https 页面，或这台电脑上的页面（http://localhost），才能使用它：这是浏览器的规定。浏览器可能会问是否允许这个网页访问你的本地网络。请选“允许”：你的服务器就在那里。在你的桌面会话运行时，install 最后会给出一个现成的链接：在另一台电脑的浏览器里打开它，从第一次起就直接连接（`uvx rdp-kit-server link` 会再显示一次，或者说明还缺什么）。通过网关连接一次也可以：服务器会把它的端口和证书告诉页面，之后的连接就会自己使用 WebTransport（页面“高级”设置里的“自动”在失败时退回网关，并说明原因）。服务器保存一年的证书，并自己更新；`doctor` 会显示证书的有效期。

UDP 不能穿过 SSH 隧道，所以网页只在浏览器能通过 UDP 到达的地址上使用 WebTransport。这个地址由工具自己告诉服务器：取 `--bind` 里第一个其他电脑能到达的地址（mesh 或局域网地址）。`--web-host <名称>` 可以指定另一个地址，用于工具看不到的路径（NAT 或端口转发）；更新时会保留它，`--web-host auto` 则改回 `--bind` 的地址。只有 127.0.0.1 时（SSH 的用法），网页一直走网关，不会等待。`doctor` 会显示这个地址。

在 **Windows 和 macOS** 上，用同一条命令打开 QUIC，浏览器从第一次起就能直接连接。上面说的会话管理器、预启动名单，以及第一次连接要走 TCP 或网关，都只适用于 Linux。install 快结束时会打印一个现成的链接：在另一台电脑的浏览器里打开它就行。想再看一次：Windows 上在管理员 PowerShell 里运行 `uvx rdp-kit-server link`，Mac 上运行 `sudo uvx rdp-kit-server link`，因为只有管理员能读取服务器的证书。Windows 防火墙通常会挡住其他电脑：在 install 命令后加上 `--open-firewall`，它就会在那个端口上放行 TCP 和 UDP，只限专用网络和域网络。如果 Windows 把你的网络当作公用网络，install 和 `doctor` 会指出来，并说明怎样更改。如果 Mac 自带的防火墙开着，同一个开关会让它放行服务器。*在 Mac 上我们还没有试过。*

## 用 ID 连接，通过你自己的 hub（预览版）

不需要 VPN，不用记地址，被连接的电脑也不用改路由器设置。你的一台电脑运行 hub（中转站），其他设备必须能访问它的端口 3395（如果它在家用路由器后面，请在那里开放这一个端口，UDP 和 TCP 都要）。网络允许时，两台电脑直接相连；不允许时，由 hub 转发，内容全程加密。不允许 UDP 的网络也可以用，走 TCP。

```
uvx rdp-kit-server hub                         # 在 hub 电脑上：运行 hub，直到你关闭它
uvx rdp-kit-server hub invite computer         # 同一台电脑，另开一个窗口：给一台电脑的邀请码
uvx rdp-kit-server hub invite app              # 再给你使用的那台设备一个邀请码
uvx rdp-kit-server hub invite web <hub>        # 或者给浏览器一个链接：你使用的设备上什么都不用安装
uvx rdp-kit-server hub join <hub> <code>       # 在被连接的电脑上，先完成 install
uvx rdp-kit-client hub join <hub> <code>       # 在你使用的电脑上，只需一次
uvx rdp-kit-client hub connect <ID or name>
```

被连接的电脑可以是 Linux、Windows 或 macOS。`join` 不会添加防火墙规则：直接的路不通时，由 hub 转发连接，内容全程加密。你使用的电脑可以是 Linux、Mac 或 Windows。在 Windows 上，请在 Windows Terminal 或 PowerShell 中照这里的写法输入命令，带上 `uvx`。

`<hub>` 是 hub 电脑的地址。每个邀请码只能让一台设备加入一次，10 分钟内有效。每台设备得到一个固定不变的九位数字 ID；名称可有可无（`hub name`）。在 hub 电脑上，`hub list` 列出所有设备，`hub remove <ID or name>` 取消一台设备的访问权。在被连接的电脑上，`join` 会添加一个服务 `rdp-kit-hub`，由它保持与 hub 的连接；`hub leave` 会把它删除，`uninstall` 也会。邀请码只给你信任的人：加入的人能看到这个 hub 里所有电脑的名称，也能到达它们的登录界面，那里的锁就是你的密码。

**让 hub 一直运行：** hub 必须一直开着：运行它的电脑一休眠，大家就都用不了它。在 hub 电脑上（使用 systemd 的 Linux、Windows 或 macOS），`uvx rdp-kit-server hub install --address <hub>` 把它装成一个服务，现在就运行，以后每次重启也会运行；加 `--dry-run` 只显示它会做什么。它只要求一次管理员权限，并用一个专用的账户运行。它不会自己在这台电脑的防火墙里开放任何东西：在 Windows 和 Mac 上请加上 `--open-firewall`；在 Linux 上请自己开放端口 3395，UDP 和 TCP 都要。给了地址之后，`hub invite` 显示的每一行都可以直接粘贴使用。在终端里运行过的 hub 会保留它的密钥、设备列表和 ID：先把它关闭；这些内容会被复制过去，旧文件夹保持原样，任何设备都不用重新加入。`hub status` 显示 hub 是否在运行、哪些设备已连接。之后 `invite`、`list` 和 `remove` 需要管理员权限。服务器的 `update` 和 `rollback` 会让 hub 一起换版本；经过它的已打开的桌面会断开片刻。`hub uninstall` 删除这个服务，并询问是否连密钥和列表一起删除（除非你回答是，否则保留）；服务器自己的 `uninstall` 不会动这个服务。如果一台 Mac 既是 hub 又是 hub 后面的电脑，那么它的防火墙打开时也需要 `--open-firewall`。

**在浏览器里：** `hub invite web <hub>` 会显示一个链接。在你想用的浏览器里打开一次，点“加入”，再从列表中选择你的电脑；以后[这个网页](https://congzhangzh.github.io/freerdp-web/)就认识你的 hub 了。浏览器必须能通过 UDP 访问 hub；所有内容都经过 hub，一直加密到那台电脑。密钥保存在浏览器里：使用同一个浏览器配置文件的人能看到你的电脑名称，那里的锁就是你的密码。已在 Chromium 中试过。Firefox 153 只通过了较短的测试，没有连接真实桌面；Safari 还没有试过。这个密钥属于整个网站地址 `congzhangzh.github.io`：我们在那里的其他网页也能读取它，控制了其中某个网页的人也能读取。只有本项目的 GitHub 账号能在那里发布网页。如果你不想依赖这一点，请运行你自己的网页副本（通过 https），并用 `--page` 指定它。只有列表中至少有一个浏览器时，以及最后一个链接生成后的一天之内，hub 才会回应浏览器；其他时候这扇门是关着的。

## 从 xrdp 迁移

我们的服务器可以和 xrdp 同时运行，你可以先试用，xrdp 留作退路。

1. 安装：`uvx rdp-kit-server install`。在 GNOME 上它使用会话管理器模式；xrdp 继续在它自己的端口（默认 3389）上运行。
2. 按“从另一台电脑连接”通过 SSH 连接。我们的服务器只在本机监听（127.0.0.1:3388），不像 xrdp 默认那样在网络上监听。
3. 满意之后，停用 xrdp：`sudo systemctl disable --now xrdp xrdp-sesman`。想回去：`sudo systemctl enable --now xrdp`。

有什么不同：

- **你的桌面：** 直接登录进你自己的 GNOME 会话。你需要先在这台电脑上登录它；如果想像 xrdp 那样由服务器为你启动，请用 `--mode headless` 安装。没有 xrdp 的登录界面；想启动 KDE Plasma 或 sway 而不是 GNOME，请看“选择你的桌面”。在 X11 桌面（Xfce、MATE 等）上，install 会共享你已经登录的桌面，但不会自己启动 X11 会话。
- **文件：** 文件和图片可以双向复制粘贴，GNOME 里也可以（xrdp 只在 Xorg 会话里可以）。
- **你的驱动器：** 客户端共享的驱动器出现在 `~/RemoteDrives/<名字>`（xrdp 是 `~/thinclient_drives`）。
- **回到同一个会话：** 重新连接会回到你离开的会话，和 xrdp 一样。
- `uvx rdp-kit-server doctor` 会告诉你 xrdp 是否还在运行，并说明两者可以同时运行。

## 卸载

```
uvx rdp-kit-server uninstall
```

它只移除安装时添加的内容（安装时留有记录），不动其他东西。

- **Linux，会话管理器：** 它启动的无头 GNOME 会话会继续运行（里面可能有别人的工作），卸载时会提示；加上 `--end-sessions` 可一并结束。
- **macOS：** launchd 自己的列表里会留下一行，记录 FreeRDP Shadow 服务曾被允许（如果你是从较早的未签名版本更新的，会有两行）；它不会启动任何东西（macOS 没有删除它的命令）。
- **这台电脑上已有早先的 FreeRDP Shadow：** 如果是从 kit 压缩包手动安装的我们自己的服务器，install 会自己替换它（在 Linux 上，旧文件会改名保留）。如果还有客户端连着它，install 会停下，请你先断开连接。对于认不出是 kit 的东西，install 不做任何改动，并打印删除它的确切命令（Windows 上在管理员 PowerShell 里运行）；运行这些命令后，再运行一次 install。

## 说明

- **Linux：** 安装时自动选择模式。GNOME，以及 Wayland 上的 KDE Plasma（KWin 6.8 或更新）和 sway（1.12 或更新）用会话管理器：你在这台电脑上登录了桌面时，就可以连接。如果想在没有人登录时也能连接（例如重启之后），请运行一次 `uvx rdp-kit-server install --mode headless`，服务器就会为你启动一个桌面。其他桌面或 X11 上的 KDE Plasma 则共享你自己的桌面。更新时保留已有的模式。用 `--mode sesman|user-unit|headless` 可自行指定。
- **macOS：** FreeRDP Shadow 需要两项权限：“录屏与系统录音”和“辅助功能”。缺少时，如果你就在这台 Mac 前，install 会替你打开“系统设置”里的这两处，在那里允许 FreeRDP Shadow 即可。尚未允许时 `doctor` 会提示。已使用 Developer ID 签名：之后的更新应当会保留权限。从较早的未签名版本第一次更新时会再询问一次：先删除旧的 FreeRDP Shadow 条目（−），再允许新的。
- **更新：** 再次运行 install 会就地更新，并保留你的选择。使用会话管理器时，更新会让已连接的客户端短暂断开；会话本身还在，可以马上重新连接。有客户端连接时，install 会先问你。新设置会在用户下次连接时生效。如果你以前的某个设置文件会让新选项不起作用，install 会先问你，再把它移到一边；uninstall 会把它放回去。
- **安全地更新。** 想先看看更新会改什么、又不做任何改动：`uvx rdp-kit-server install --dry-run`（不需要管理员权限）。在 Linux 和 Windows 上，每次更新都会保留之前的版本；macOS 上暂时还不会：在那里 `rollback` 会打印出安装之前版本的命令。`uvx rdp-kit-server rollback` 会换回那个版本和它当时的设置（`rollback --dry-run` 显示它会做什么；再运行一次 `rollback` 就回到较新的版本）。如果换回后能连到服务器的范围会比现在大（别的地址、UDP、QUIC），它会先问你；没有终端时它会停下，`rollback --wider` 表示同意。你的桌面选择和会话永远不会被动；已连接的客户端会断开片刻。
- **有没有新版本？** `uvx rdp-kit-server update --check` 查一次，不做任何改动。除此之外不会向任何人查询：`uvx rdp-kit-server update --auto on` 让 `status` 也去查，每天一次，而且只在终端里（默认关闭；`--auto off` 再关掉）。查什么、向谁查：通过 https 向 GitHub（`api.github.com`）发一次请求，读取我们公开的版本列表。请求里没有版本号、没有名字，也没有任何关于你或你电脑的信息；和访问任何网页一样，GitHub 会看到你的网络地址。
- **更新。** `uvx rdp-kit-server update` 获取最新版本，检查后装到这里；除了你自己，没有任何东西会启动它。连接会断开几秒，所有设置保持不变。如果新服务器在 60 秒内没有在原来能连上的每个地址上应答，原来的版本会自动恢复；更新中途被打断时也一样（磁盘已满；断电则在下次开机时恢复）。`rollback` 可以手动退回。替换之前会检查：GitHub 和 PyPI 上该文件的 SHA-256 必须相同，PyPI 的来源证明必须写明它出自我们自己的发布流程，证明上的签名必须有效，而且确实是这个流程签的，`uv` 下载到的文件也必须是这个 SHA-256。只要有疑问，就什么都不改，并说明原因；检查本身无法进行，也算有疑问，这时会写明不做这项检查的安装命令。签名用 PyPI 和 Sigstore 自己的代码（[pypi-attestations](https://pypi.org/project/pypi-attestations/)）检查，它不是本程序的一部分：第一次更新时由 `uv` 从 PyPI 下载（约 14 MB，占磁盘约 50 MB，留在 `uv` 的缓存里），每个文件都要与本程序里写明的 SHA-256 一致；每次检查都会向 Sigstore（`tuf-repo-cdn.sigstore.dev`）获取它信任的密钥列表。RISC-V 上没有这份代码：在那里 `update` 只做其他检查，并说明没有检查签名。下载由 `uv` 从 PyPI 完成，和每次安装一样，PyPI 会得知 `uv` 的版本和你的系统类型。在 Mac 和 Windows 上，或者不是用 `uvx`、`uv tool install` 安装的，只显示命令。
- **摄像头：** 客户端可以把摄像头共享到这个桌面：Windows 11 和 Windows Server 2025，以及装有 v4l2loopback 的 Linux。在 Linux 上，`uvx rdp-kit-server install --enable-camera` 会把它设置好（默认关闭）：以“FreeRDP Camera”的名字加载 v4l2loopback，现在和以后每次开机都会加载，并把你加入 `video` 组；之后请完全注销一次（或重启）。登录时自动启动的应用可能在摄像头准备好之前就打开它，结果没有画面；关掉再打开即可。浏览器会自己找到摄像头。`--disable-camera` 撤销它，uninstall 会把它删掉。它会改动系统，所以在任何模式下，install 都会为这一步向你要一次密码（sudo）。如果没有装 v4l2loopback 软件包，install 会打印适合你的发行版的安装命令。macOS：暂不支持（需要两个 Apple 描述文件，并在真实的 Mac 上测试）。
- **客户端 USB（Linux，预览）：** `uvx rdp-kit-server install --enable-usb=0781:5581,046d:c52b`：每个设备写成 vid:pid（在 Linux 客户端用 `lsusb`、在 Windows 客户端用 `usbipd list` 查看）。之后注销再登录一次。`--disable-usb` 可以撤销。
- **共享驱动器（Linux，预览）：** 客户端共享的文件夹或驱动器在连接期间会出现在 `~/RemoteDrives/<名字>`，断开后就消失。它是你自己的挂载，这台电脑上的其他人看不到。要共享，可以用 RDP Kit Client 的“设备”页 → “共享文件夹”；或者 FreeRDP 的 `/drive:<名字>,<文件夹>`；或者 Windows 远程桌面的“本地资源 → 详细信息… → 驱动器”。它需要软件包 `fuse3`；缺少时 `doctor` 会告诉你。
- **已锁定的桌面：** 如果你的 GNOME 或 KDE Plasma 桌面已锁定，用你账户的密码通过 RDP 登录会把它解锁，你只需要输入一次密码。这时这台电脑自己的屏幕也会显示解锁后的桌面：坐在它前面的任何人都能看到并使用它。断开连接后它会重新锁定。
- **GNOME 51：登录到已锁定的桌面后，打字没有反应。** 打字前先在窗口里点一下；如果“活动概览”打开了，再点一下。这是 GNOME 51 的已知问题。
- **视频编解码器：** 服务器提供 HEVC、AV1 和 AV2，还提供 H.264 4:2:0（Windows 自带的远程桌面用它）：在 Windows 和 macOS 上始终提供，在 Linux 上由能编码它的显卡提供（VA-API；不能时 `doctor` 会说明原因）。每个编解码器有自己的开关：`--disable-hevc` 关闭，`--enable-hevc` 重新打开，加上值就是上限，先写位深，再写色彩：`--enable-hevc=10:420`、`--enable-hevc=420` 或 `--enable-hevc=8`。你的客户端为每个编解码器选择色彩（4:4:4 文字清晰，4:2:0 更小）和位深，最高到这个上限。默认情况下，HEVC 在所有系统上（包括 Mac）最高到 4:4:4 和 10 位；客户端不指定色彩时由服务器选择，硬件优先。H.264 始终是 8 位。AV1 和 AV2 也是 8 位，除非应用点名要 10 位；那时服务器用软件编码。H.264 默认是 4:2:0（在 Windows 上它的 4:4:4 有块状）；`--enable-h264=444` 可打开 4:4:4。UDP：`--enable-udp` / `--disable-udp`（默认关闭）。在 Linux 上，HEVC 4:2:0 8 位能用 GPU 时就在 GPU 上编码（VA-API），CPU 用得少得多；它的其他形式仍用软件。会话管理器的安装为此把你和每个无头会话的用户加入 GPU 的用户组（`render`），卸载只移除它加入的那些人；`doctor` 会指出不能使用 GPU 的用户。
- **其他地址或端口：** `--bind <地址> --port <端口>`（默认 127.0.0.1 和 3388）。如果地址不是 127.0.0.1 或 ::1，其他电脑可以不经 SSH 直接连到这台服务器；这时密码是唯一的锁；`doctor` 会对此发出警告。Windows 和 macOS 上也一样，加 `--enable-udp` 可使用 RDP 的 UDP。请绑定你的组网或 VPN 地址，而不是 `0.0.0.0`：那会在这台电脑所在的每个网络上打开它，包括咖啡馆的 Wi-Fi。除非你加上 `--open-firewall`，否则不会改动防火墙（Windows：为这个地址加一条规则，只用于专用网络和域网络；macOS：让应用程序防火墙放行服务器），uninstall 会再把它删掉。在 Linux 上，`--open-firewall` 会在正在运行的防火墙（firewalld 或 ufw）里放行这个端口。
- **多个地址：** `uvx rdp-kit-server install --bind 127.0.0.1,192.0.2.20` 同时在两个地址上监听（最多 5 个），TCP 和 UDP 都有。如果服务器启动时某个地址还不存在（比如之后才连上的 VPN 或 mesh 网络），服务器会先服务其他地址，并每 5 秒重试一次；加 `--missing-address error` 则改为拒绝启动。
- **BBR（Linux，会话管理器）：** 客户端的连接默认使用 BBR，这是一种拥塞控制，在有丢包的线路上（Wi-Fi、移动网络、远距离）能让画面保持流畅（我们的测试中，1% 丢包时每秒 27-30 帧，而不是 13 帧）。在与别人的下载共用的慢速线路上，它会占去大部分带宽（我们的测试中，当路由器缓冲区较小时，其他下载只剩下不到三分之一的带宽）：这时用 `uvx rdp-kit-server install --tcp-congestion cubic` 给它们留出空间；`system` 使用这台电脑自己的设置（大多数 Linux 上是 CUBIC；`sysctl net.ipv4.tcp_congestion_control` 可以查看），`bbr` 改回来。共享你自己桌面的服务器（`--mode user-unit`）不能为每个连接单独选择它：在那里 `--tcp-congestion bbr` 会打印为整台电脑设置它的命令。
- **没人使用的桌面的内存（Linux，会话管理器，GNOME；默认关闭）：** `uvx rdp-kit-server install --free-memory-after 10` 会在 10 分钟没有人连接后，把画面占用的内存还给系统。你的桌面和其中的程序继续运行，下次连接时会得到新的画面。`0` 表示关闭。
- **选择你的桌面：** 会话管理器为你启动的会话（需先运行 `install --mode headless`）默认是 GNOME，除非你选择别的：`uvx rdp-kit-server desktop plasma`（或 `sway`、`soul`、`gnome`），你的下一个新会话就会使用它；已经有的会话会保留它的桌面，直到你注销它。如果这台电脑上没有那个桌面或版本太旧，这个命令会告诉你，并给出修好它的命令；只运行 `uvx rdp-kit-server desktop` 会告诉你现在选的是哪一个。**KDE Plasma**（KWin 6.8 或更新）支持画面、键盘和鼠标、调整大小和多个显示器、剪贴板（双向文字；用我们的 Linux 客户端还可以双向复制文件，以及复制会话里的图片）、声音、你共享的驱动器，以及重新连接到同一个会话。使用 KDE 时，主显示器的桌面可能比你的窗口略小：最多窄 7 个像素、矮 1 个像素，那条细边保持黑色。没有 GPU 时，KWin 通过 `/dev/udmabuf` 用软件绘制，你的账户必须能打开它：`ls -l /dev/udmabuf` 会显示它的用户组（通常是 `kvm`）；用 `sudo usermod -aG kvm $USER`（换成那个组的名字）把自己加进去，然后注销再重新登录。 **sway**（1.12 或更新）：`uvx rdp-kit-server desktop sway`。它支持画面、键盘和鼠标、调整大小和多个显示器、剪贴板（双向文字；用我们的 Linux 客户端还可以双向复制文件，以及复制会话里的图片）、声音、你共享的驱动器，以及重新连接到同一个会话。鼠标指针由你自己的电脑来画，和 GNOME、KDE 上一样，所以它清晰、跟手；用较旧的 sway 时，它可能是画面的一部分。其他基于 wlroots 的合成器也许也能用，但只有一个显示器，而且只有 sway 经过测试。暂时还不支持：用 RDP 登录解锁已锁定的桌面。
- **你自己的 Plasma 或 sway：** 如果你已经在这台电脑上登录了 KDE Plasma 或 sway，会话管理器会按原样共享那个桌面：用它自己的显示器，由你的客户端缩放。这台电脑自己的屏幕会显示你做的一切，坐在它前面的任何人都能看到并使用。如果那个桌面已锁定，RDP 登录会解锁 Plasma；在 sway 上，你会看到它的锁屏，并在那里输入密码。断开连接时，连接时已锁定的 KDE 桌面会重新锁定。sway 桌面不会替你锁定，所以如果可能有人在那台电脑前，请在断开之前自己锁定它。

---

## 日本語

# rdp-kit-server

コマンド一つで、このコンピューターのデスクトップをリモートデスクトップクライアントと共有します。Windows、Linux、macOS に対応。FreeRDP のサーバー（AV1 映像、音声、カメラ）を各システムのやり方でインストールし、チェックし、きれいに削除します。

## クイックスタート

1. uv をインストール（一度だけ）：https://docs.astral.sh/uv/getting-started/installation/
2. サーバーをインストール：

   ```
   uvx rdp-kit-server install
   ```

   管理者権限を一度だけ求め、何を追加するか、なぜかを表示します。
3. チェック：

   ```
   uvx rdp-kit-server doctor
   ```

   チェックごとに一行。問題があれば直し方も表示します。

   - `uvx rdp-kit-server status`：サーバーの状態がひと目でわかります（動いているか、どこで待ち受けているか、何台のクライアントが接続中か）。管理者権限は不要です。詳しい確認は引き続き `doctor` です。
   - `uvx rdp-kit-server restart`：サーバー自身の設定（インストーラーが触らない ~/.config/freerdp/shadow/shadow.conf など）を変えた後、サーバーに読み直させます。クライアントが接続中なら先に確認し、セッションは残ります。

## 動作するシステム

2027-01-01（Windows と macOS は 2026-12-31）に、リリース 20261231.4 のサーバーとアプリ（[RDP Kit Client](https://github.com/congzhangzh/rdp-kit-client)）でテストしました：

| システム | x86_64 | arm64 | 備考 |
|---|:-:|:-:|---|
| Debian 13 | ✅ | – | GNOME とセッションマネージャーもテスト済み |
| Debian testing | ✅ | ✅ | GNOME とセッションマネージャーを含むインストール全体もテスト済み |
| Debian 12 | ✅ | – | 標準の GNOME 43 は古すぎます：画面は見えますが、入力もクリックもできません。GNOME 45 以降が必要です |
| Ubuntu 24.04, Ubuntu 26.04, Ubuntu 26.10 | ✅ | – | |
| Ubuntu 22.04 | ✅ | – | 標準の GNOME 42 は古すぎます：画面は見えますが、入力もクリックもできません。GNOME 45 以降が必要です |
| Fedora 44, Fedora 45, Fedora Rawhide | ✅ | – | |
| AlmaLinux 10, CentOS Stream 10 | ✅ | – | |
| AlmaLinux 9 | ✅ | – | 標準の GNOME 40 は古すぎます：画面は見えますが、入力もクリックもできません。GNOME 45 以降が必要です |
| Arch Linux | ✅ | – | 20270101.2 から：それより前の `install` は Arch のパッケージ名を示しません。Arch は x86_64 版だけです |
| openSUSE Leap 16.0, openSUSE Leap 16.1, openSUSE Tumbleweed | ✅ | – | 20270101.3 から：それより前のサーバーには、だれも接続できません |
| Windows Server 2025 | ✅ | – | GitHub のマシンで、インストール、ログイン、セッション、削除をテスト。画面のある実際の PC では未テスト |
| Windows 11 | – | ✅ | GitHub のマシンで、インストール、ログイン、セッション、削除をテスト。画面のある実際の PC では未テスト |
| macOS 15 | ⛔ | ✅ | Apple シリコンのみ：Intel Mac 用のサーバーはありません。GitHub のマシンで、インストール、削除、ほかのユーザーの拒否と、ログインなしのセッションをテスト。未テスト：持ち主自身のログインと、画面のある実際の Mac |

✅ テスト済み · ⛔ 非対応（理由は備考） · – 未テスト

- **Linux** は、各システムのコンテナの中で、仮想画面（X11）を使ってテストしました。`install` が示すパッケージを入れ、サーバー、アプリのウィンドウ、アプリのクライアントでのログイン、画面、文字入力を確かめました。実際の画面、グラフィックカード、音声は使っていません。
- **GNOME とセッションマネージャー**（ログインすると自分のデスクトップが始まります）は、Debian testing と Debian 13 だけで、これもコンテナの中でテストしました。それぞれの方法に必要なデスクトップは「注意」をご覧ください。
- **RISC-V：** 非対応です。私たちのリリースには RISC-V 用のサーバーがありません。

## 別のコンピューターから接続

サーバーはこのコンピューター上だけで待ち受けます（127.0.0.1、ポート 3388）。クライアントは SSH 経由で接続します：

```
ssh -L 13388:127.0.0.1:3388 <ユーザー>@<このコンピューター>
```

その後、クライアントで `127.0.0.1:13388` を開きます（例：`uvx rdp-kit-client`）。

**Linux：ブラウザーで。手元のコンピューターには何もインストールしません。** サーバーには Web ゲートウェイが付いていて、そのコンピューター自身のポート 3390 で待ち受けます。別のコンピューターのブラウザーは、SSH の 1 行でそこに届きます。

```
ssh -N -L 13390:127.0.0.1:3390 <ユーザー>@<このコンピューター>
```

使えるのは Chrome、Edge、Firefox です。Safari では、ページがこのような接続を開けません。その後、このコンピューターで `uvx rdp-kit-server link` が表示するリンクを開きます。リンクは [Web クライアント](https://congzhangzh.github.io/freerdp-web/)の入力を済ませ、サーバーの証明書も指定するので、ブラウザーはほかの証明書を受け付けません。（リンクを使わない場合：「詳細」のゲートウェイに `127.0.0.1:13390` を入れます。このときブラウザーは、最初に出会った証明書を信頼します。）

ゲートウェイは 127.0.0.1 と ::1 だけで待ち受け、Web クライアント自身のページだけを通し（`--web-origins https://rdp.example.org` でほかのページを指定、カンマ区切り）、このサーバーにだけつなぎます。これで開くもの：このコンピューターのすべてのユーザーとプログラムが、ポート 3388 と同じように、そこからログイン画面に到達できます。`install` で有効になり、ゲートウェイのないバージョンからの最初の更新でも有効になります。`uvx rdp-kit-server install --disable-web-gateway` で無効になり、更新してもそのままです（`--enable-web-gateway` で再び有効）。`--socket` のときはありません。ポート 3390 をほかのものが使っている場合、サーバーはゲートウェイなしで動き、`doctor` が誰が使っているかを示します。

**Linux のセッションマネージャー：ポートの代わりにソケット。** `uvx rdp-kit-server install --socket` で、サーバーはポート 3388 ではなく、ファイル `/run/freerdp-sesman/sesman.socket` で待ち受けます。開けるのは `freerdp-sesman` グループのメンバーだけです。インストール時にあなたが追加されます（すでに開いているターミナルで使うには、ログインし直すか `newgrp freerdp-sesman` を実行します）。クライアントは同じように SSH 経由で、このソケットに接続します：

```
ssh -L 13388:/run/freerdp-sesman/sesman.socket <ユーザー>@<このコンピューター>
```

その後、クライアントで `127.0.0.1:13388` を開きます。`<ユーザー>` はこのグループに入っている必要があります。ほかのユーザーは `uvx rdp-kit-server allow <ユーザー>` で許可します（取り消しは `deny <ユーザー>`）。そのユーザーは一度ログアウトして、ログインし直してください。

**Linux：自分のネットワークでUDP。** RDPはセッションをUDPで運ぶこともでき、遠い回線や損失のある回線で、より滑らかになることがあります。UDPはSSHトンネルを通れないので、クライアントはこのコンピューターに直接届く必要があります(同じネットワーク、または自分のメッシュ経由)。そのネットワークでのこのコンピューターのアドレスで、UDP付きでサーバーをインストールします：

```
uvx rdp-kit-server install --bind <そのネットワークでのこのコンピューターのアドレス> --enable-udp
```

GNOMEではこれがセッションマネージャーで、すべてのユーザーのセッションがUDPを使えます。ヘッドレスのセッションも同じです。次に、RDP Kit
ClientはUDPを自分で使います(「詳細」タブの**転送方式**：自動、これが既定です)。「TCPのみ」では使いません。セッション中にUDPが切れると、クライアントは自分でTCPで再接続し、デスクトップはそのまま残ります。このコンピューターでファイアウォールが動いている場合は、`--open-firewall` を付けると、そのポートのTCPとUDPの両方を通します。インターネットから届かないアドレスだけにバインドしてください。すでに動いているセッションは、そのサーバーが次に起動したとき(サインアウトの後や更新の後)からUDPを使います。`uvx
rdp-kit-server install --disable-udp`でUDPを再びオフにできます。`--socket`ではUDPは使えません。ソケットにはネットワークのアドレスがないからです。

QUICは、このキットのサーバーとクライアントの間で使う私たち独自の通信方式です(Windows自身のリモートデスクトップにはありません)。UDPと同じく、パケットが失われる回線でより滑らかになることがあり、同じく直接の接続が必要です:

```
uvx rdp-kit-server install --bind <そのネットワークでのこのコンピューターのアドレス> --enable-quic
```

ひとつのポートですべて:サーバーはTCPポート(3388)のUDPでQUICを受け、RDP自身のUDPと共有します。アドレスはTCPで待ち受けているものと同じなので、そのひとつのポートのTCPとUDPを転送すれば十分です。以前のQUICのポートUDP 3387で入れていたものは、更新するとひとつのポートに自動で移ります。まだ3387につなぐ古いクライアントはTCPで接続するので、クライアントも更新してください(`--enable-quic=<ポート>`でQUICを別のポートにできます)。RDP Kit ClientはQUICを自分で試します(「詳細」タブの**転送方式**：自動、これが既定です)。使うのは接続そのもののポートで、応答がなければTCPで接続します。セッションマネージャーでは、QUICの接続でもデスクトップを起動できます。再起動やログアウトの後も同じです。デスクトップなしの小さなサーバーが待っていて、ログインに成功してからデスクトップを起動します。そのため、あなた自身のバックグラウンドサービス(`systemctl --user`)がコンピューターの起動時から動き、ログアウトの後も動き続けます。`--enable-quic=off`でこれも止まります。設定したばかりのコンピューターへの最初の接続はTCPです(「自動」を使ってください)。ホームフォルダーがログインするまでロックされている場合は、再起動やログアウトの後の最初の接続もTCPです。同じコンピューターで別のアカウントも私たちのサーバーを使う(または使える)場合、この最初の接続がQUICになるのは、アプリからの接続で、過去30日以内にQUICでログインしたことがあるときだけです。そのときアプリは、誰のデスクトップかをサーバーに伝えるランダムな一回限りのチケットを持っています。チケットだけではログインできません。この場合、ブラウザーと古いアプリはTCPで接続します。セッションマネージャーのインストールは、あなたを事前起動リスト(`/etc/freerdp/sesman/prestart`、1行に1ユーザー名)に加えます。デスクトップセッションが動いている間にサーバーを先に起動するので、再起動後の最初の接続からQUICになります(RDP自身のUDPが必要ですが、`--disable-udp`を選んでいなければ`--enable-quic`が一緒にオンにします。`--disable-prestart`で加えません。アンインストールはあなたの行だけを消します。`doctor`がリストにいる人を表示します)。`doctor`は「QUIC on UDP 3388, ..., the one port with TCP」と表示し、ファイアウォールが動いていれば、通すコマンドも示します(`--open-firewall`を付ければ代わりに行います)。セッションマネージャーでは、QUICを使えるのは一度に一人のユーザーだけです。ほかのユーザーのセッションはTCPのままです。QUICはBBRで送ります。パケットが失われる回線でも映像は滑らかですが、ほかの人のダウンロードと共有する遅い回線では帯域の大半を使います。クライアントに`/quic-cc:cubic`を付ければ、ほかの通信に余地を残せます。`--enable-quic=off`で再びオフにできます。`--socket`ではQUICは使えません。

Webクライアントも、WebTransportとして同じUDPポートでQUICでつながります。間にゲートウェイは入りません。`--enable-quic`と一緒に有効になり(専用のスイッチはありません)、Webクライアント自身のページで使えます。`--web-origins https://rdp.example.org`でほかのページを指定できます(カンマ区切り)。使えるのはhttpsのページか、このコンピューター上のページ(http://localhost)だけです。ブラウザーの決まりです。ブラウザーが、このページにローカルネットワークへのアクセスを許可するか尋ねることがあります。「許可」を選んでください。サーバーはそこにあります。デスクトップセッションが動いていれば、installは最後にそのまま使えるリンクを表示します。別のコンピューターのブラウザーで開くと、最初から直接つながります(`uvx rdp-kit-server link`でもう一度表示するか、足りないものを示します)。ゲートウェイ経由で一度接続しても同じです。サーバーがポートと証明書をページに伝え、次の接続からは自動でWebTransportを使います(ページの詳細設定の「自動」は、失敗するとゲートウェイに戻り、理由を表示します)。サーバーは一年分の証明書を持ち、自分で更新します。`doctor`が有効期限を表示します。

UDPはSSHトンネルを通らないので、ページがWebTransportを使うのは、ブラウザーがUDPで届くアドレスだけです。このアドレスはツールが自分でサーバーに伝えます。`--bind`のうち、ほかのコンピューターから届く最初のアドレス(メッシュやLANのアドレス)です。`--web-host <名前>`で別のアドレスを指定できます。ツールから見えない経路(NATやポート転送)のためです。更新しても保たれ、`--web-host auto`で`--bind`のアドレスに戻ります。127.0.0.1だけのとき(SSHの使い方)は、ページはゲートウェイのままで、待ち時間はありません。`doctor`がアドレスを表示します。

**WindowsとmacOS**でも同じコマンドでQUICが有効になり、ブラウザーは最初から直接つながります。上で説明したセッションマネージャー、事前起動の一覧、最初の接続がTCPやゲートウェイを通ることは、Linuxだけの話です。installは終わり近くに、そのまま使えるリンクを表示します。別のコンピューターのブラウザーで開いてください。もう一度見るには、Windowsでは管理者のPowerShellで`uvx rdp-kit-server link`を、Macでは`sudo uvx rdp-kit-server link`を実行します。サーバーの証明書を読めるのは管理者だけだからです。Windowsファイアウォールは、ふつうほかのコンピューターからの接続を止めます。installのコマンドに`--open-firewall`を付けると、そのポートのTCPとUDPを、プライベートネットワークとドメインネットワークに限って通します。Windowsがネットワークをパブリックとして扱っている場合は、installと`doctor`がそれを知らせ、変更のしかたを示します。Mac自身のファイアウォールがオンのときは、同じスイッチでサーバーが許可されます。*Macではまだ試していません。*

## ID で接続する：自分のハブを通して（プレビュー版）

VPN も、アドレスを覚えることも、接続先のコンピューター側でのルーター設定も要りません。自分のコンピューターの 1 台でハブを動かします。ほかの機器から、そのポート 3395 に届く必要があります（家庭用ルーターの内側にある場合は、そこでこのポートを 1 つだけ、UDP と TCP の両方で開けます）。ネットワークが許せば 2 台は直接つながり、許さなければハブが中継します。中身はずっと暗号化されたままです。UDP を通さないネットワークでも、TCP で使えます。

```
uvx rdp-kit-server hub                         # ハブのコンピューターで：閉じるまでハブを動かす
uvx rdp-kit-server hub invite computer         # 同じコンピューターの別のウィンドウで：コンピューター 1 台分の招待コード
uvx rdp-kit-server hub invite app              # 手元の機器のための招待コード
uvx rdp-kit-server hub invite web <hub>        # またはブラウザー用のリンク：手元の機器には何も入れなくてよい
uvx rdp-kit-server hub join <hub> <code>       # 接続先のコンピューターで、install の後に
uvx rdp-kit-client hub join <hub> <code>       # 手元のコンピューターで、1 回だけ
uvx rdp-kit-client hub connect <ID or name>
```

接続先のコンピューターは Linux、Windows、macOS のどれでもかまいません。`join` はファイアウォールの規則を作りません。直接つながらないときは、ハブが接続を中継します。内容は端から端まで暗号化されています。手元のコンピューターは Linux、Mac、Windows のどれでもかまいません。Windows では、Windows Terminal か PowerShell で、ここに書かれているとおり `uvx` を付けて入力してください。

`<hub>` はハブのコンピューターのアドレスです。招待コード 1 つで参加できるのは 1 台、1 回だけで、有効時間は 10 分です。各機器には変わらない 9 桁の ID が付きます。名前は任意です（`hub name`）。ハブのコンピューターでは、`hub list` で機器の一覧を表示し、`hub remove <ID or name>` で 1 台のアクセスを終わらせます。接続先のコンピューターでは、`join` がサービス `rdp-kit-hub` を 1 つ追加し、ハブとの接続を保ちます。`hub leave` で取り除かれ、`uninstall` でも取り除かれます。招待コードは信頼できる人にだけ渡してください。参加した人には、このハブのすべてのコンピューターの名前が見え、そのログイン画面まで届きます。そこを守るのはあなたのパスワードです。

**ハブを動かし続ける：** ハブはいつも動いている必要があります。そのコンピューターがスリープすると、誰もハブを使えなくなります。ハブのコンピューター（systemd を使う Linux、Windows、macOS）で `uvx rdp-kit-server hub install --address <hub>` を実行すると、ハブがサービスになり、すぐに、そして再起動のたびに動きます。`--dry-run` を付けると、何をするかを表示するだけです。管理者権限は一度だけ求められ、専用のアカウントで動きます。このコンピューターのファイアウォールは、指示しないかぎり何も開けません。Windows と Mac では `--open-firewall` を付けてください。Linux では、ポート 3395 を UDP と TCP の両方で自分で開けてください。アドレスを指定しておくと、`hub invite` が表示する行はどれもそのまま貼り付けて使えます。ターミナルで動かしていたハブの鍵、一覧、ID は引き継がれます。先にそのハブを閉じてください。中身はコピーされ、元のフォルダーはそのまま残り、どの機器も参加し直す必要はありません。`hub status` は、ハブが動いているか、どの機器がつながっているかを表示します。その後、`invite`、`list`、`remove` には管理者権限が必要です。サーバーの `update` と `rollback` では、ハブも同じバージョンになります。ハブを通して開いているデスクトップは一瞬切れます。`hub uninstall` はサービスを取り除き、鍵と一覧も消すかを尋ねます（「はい」と答えないかぎり残ります）。サーバー自体の `uninstall` は、このサービスには触れません。ハブであり、同時にハブの先のコンピューターでもある Mac では、ファイアウォールがオンなら `--open-firewall` が必要です。

**ブラウザーで：** `hub invite web <hub>` を実行するとリンクが表示されます。使いたいブラウザーで一度だけ開き、「参加する」を押して、一覧からコンピューターを選びます。その後は[このページ](https://congzhangzh.github.io/freerdp-web/)があなたのハブを覚えています。ブラウザーからハブへ UDP で届く必要があります。通信はすべてハブを通り、接続先のコンピューターまで暗号化されたままです。鍵はブラウザーに保存されます。同じブラウザー プロファイルを使う人にはコンピューターの名前が見えますが、そこを守るのはあなたのパスワードです。Chromium で試しました。Firefox 153 は、実際のデスクトップを使わない短いテストだけです。Safari ではまだ試していません。この鍵はサイトのアドレス `congzhangzh.github.io` 全体に属します。そこにある私たちのほかのページからも読み取れます。そのどれかを乗っ取った人にも読み取れます。そこに公開できるのは、このプロジェクトの GitHub アカウントだけです。それに頼りたくない場合は、ページのコピーを自分で（https で）動かし、`--page` で指定してください。ハブがブラウザーに応答するのは、一覧にブラウザーが 1 つ以上ある間と、最後のリンクを作ってから最長 1 日の間だけです。それ以外のとき、この入口は閉じています。

## xrdp からの移行

私たちのサーバーは xrdp と並べて動かせるので、試しながら xrdp を戻り道として残せます。

1. インストール：`uvx rdp-kit-server install`。GNOME ではセッションマネージャーのモードになり、xrdp は自分のポート（既定は 3389）で動き続けます。
2. 「別のコンピューターから接続」のとおり SSH で接続します。私たちのサーバーはこのコンピューター上だけ（127.0.0.1:3388）で待ち受け、xrdp の既定のようにネットワークには出ません。
3. 問題なければ xrdp を止めます：`sudo systemctl disable --now xrdp xrdp-sesman`。戻すには：`sudo systemctl enable --now xrdp`。

変わること：

- **デスクトップ：** 自分の GNOME セッションに直接ログインします。このコンピューターでログインしている必要があります。xrdp のようにサーバーに起動させるには、`--mode headless` でインストールしてください。xrdp のログイン画面はありません。GNOME の代わりに KDE Plasma や sway を始めるには、「デスクトップを選ぶ」を見てください。X11 のデスクトップ（Xfce、MATE など）では、install はログイン中のデスクトップを共有しますが、X11 のセッションを自分で起動することはありません。
- **ファイル：** ファイルや画像を双方向にコピー＆ペーストでき、GNOME でも使えます（xrdp は Xorg のセッションだけ）。
- **ドライブ：** クライアントが共有したドライブは `~/RemoteDrives/<名前>` に現れます（xrdp は `~/thinclient_drives`）。
- **同じセッションに戻る：** 再接続すると、xrdp と同じく、離れたセッションに戻ります。
- `uvx rdp-kit-server doctor` は、xrdp がまだ動いているかどうかと、両方を並べて動かせることを教えてくれます。

## 削除

```
uvx rdp-kit-server uninstall
```

インストール時に追加したもの（記録してあります）だけを削除し、それ以外には触れません。

- **Linux、セッションマネージャー：** 起動したヘッドレス GNOME セッションは動き続けます（誰かの作業が残っているかもしれません）。アンインストール時にそう表示します。`--end-sessions` を付けると、それらも終了します。
- **macOS：** launchd 自身の一覧に、FreeRDP Shadow サービスが許可されたという一行が残ります（署名のない以前の版から更新した場合は二行）。何も起動しません（macOS にはそれを消すコマンドがありません）。
- **このコンピューターに以前の FreeRDP Shadow がある場合：** キットの zip から手で入れた私たち自身のサーバーなら、install が自分で置き換えます（Linux では、古いファイルは名前を変えて残します）。まだクライアントが接続している場合、install は止まり、先に切断するよう求めます。キットのものと判断できないものについては、install は何も変えず、削除用のコマンドをそのまま表示します（Windows では管理者の PowerShell で）。それを実行してから、もう一度 install を実行してください。

## 注意

- **Linux：** モードは自動で選びます。GNOME と、Wayland の KDE Plasma（KWin 6.8 以降）、sway（1.12 以降）ではセッションマネージャーになり、このコンピューターで自分のデスクトップにログインしている間、接続できます。誰もログインしていないとき（再起動の後など）にも接続するには、`uvx rdp-kit-server install --mode headless` を一度実行してください。サーバーがデスクトップを起動します。ほかのデスクトップや X11 の KDE Plasma では、自分のデスクトップを共有します。更新では今のモードを保ちます。`--mode sesman|user-unit|headless` で自分で選べます。
- **macOS：** FreeRDP Shadow には二つの許可が必要です：画面収録とシステムオーディオ録音、およびアクセシビリティ。足りないときに Mac の前にいれば、install がシステム設定の両方の画面を開くので、そこで FreeRDP Shadow を許可してください。未許可なら `doctor` が知らせます。Developer ID で署名済み：以降の更新では許可が保持されるはずです。署名のない以前の版からの最初の更新では、もう一度確認されます。古い FreeRDP Shadow の項目を削除し（−）、新しいものを許可してください。
- **更新：** install をもう一度実行すると、その場で更新され、選んだ設定は保たれます。セッションマネージャーでは、更新すると接続中のクライアントが一瞬切断されます。セッションはそのまま残り、すぐに接続し直せます。クライアントが接続しているときは、install が先に確認します。新しい設定は、そのユーザーの次の接続から反映されます。以前の設定ファイルのせいで新しいオプションが効かない場合、install は確認してからそれを脇へ移し、uninstall で元に戻します。
- **安全に更新する。** 何も変えずに、更新で何が変わるかを見るには：`uvx rdp-kit-server install --dry-run`（管理者権限は不要）。Linux と Windows では、更新のたびに前のバージョンが保存されます。macOS ではまだです。macOS の `rollback` は、前のバージョンを入れるコマンドを表示します。`uvx rdp-kit-server rollback` で、当時の設定ごと戻ります（`rollback --dry-run` で何をするかを表示、もう一度 `rollback` で新しい方に戻ります）。戻すとサーバーに届く範囲が今より広がる場合（別のアドレス、UDP、QUIC）は、先に確認します。端末がなければ止まり、`rollback --wider` で同意できます。デスクトップの選択とセッションには一切触れません。接続中のクライアントは一瞬切断されます。
- **新しいバージョンはあるか。** `uvx rdp-kit-server update --check` は一回だけ調べ、何も変えません。それ以外は誰にも問い合わせません。`uvx rdp-kit-server update --auto on` で `status` も調べるようになります（一日一回、端末でだけ。最初はオフ、`--auto off` で戻せます）。何を誰に聞くか：GitHub（`api.github.com`）に https で一回、公開されている私たちのリリース一覧を聞くだけです。バージョンも名前も、あなたやコンピューターの情報も送りません。どのウェブページとも同じく、GitHub にはインターネットのアドレスが見えます。
- **更新。** `uvx rdp-kit-server update` は最新版を取得し、確かめてからここに入れます。始めるのはあなただけで、勝手に始まることはありません。接続は数秒切れますが、設定はすべてそのままです。新しいサーバーが、前に応答していたすべてのアドレスで 60 秒以内に応答しなければ、前の版が自動で戻ります。更新が途中で切れたときも同じです（ディスクがいっぱいのとき。停電なら次の起動時）。手で戻すには `rollback` です。置き換える前に、GitHub と PyPI のファイルの SHA-256 が同じこと、PyPI の来歴証明に私たちのリリース手順で作られたと書かれていること、その署名が正しく、本当にその手順のものであること、`uv` がダウンロードしたものがその SHA-256 であることを確かめます。少しでも疑いがあれば何も変えず、そう伝えます。確認そのものができないときも同じで、この確認なしで入れるコマンドを表示します。署名は PyPI と Sigstore 自身のコード（[pypi-attestations](https://pypi.org/project/pypi-attestations/)）で確かめます。これはこのプログラムの一部ではなく、最初の更新のときに `uv` が PyPI から取得します（約 14 MB、ディスク上で約 50 MB、`uv` のキャッシュに残ります）。どのファイルも、このプログラムに書かれた SHA-256 と一致しなければなりません。確認のたびに、信頼する鍵の一覧を Sigstore（`tuf-repo-cdn.sigstore.dev`）から取得します。RISC-V 用のコードはないため、そこでは `update` はほかの確認だけを行い、署名を確かめていないと伝えます。ダウンロードは `uv` が PyPI から行い、インストールのときと同じく `uv` のバージョンとシステムの種類が PyPI に伝わります。Mac と Windows の場合と、`uvx` や `uv tool install` 以外で入れた場合は、コマンドを表示するだけです。
- **カメラ：** クライアントのカメラをこのデスクトップで使えます：Windows 11 と Windows Server 2025、v4l2loopback を入れた Linux。Linux では `uvx rdp-kit-server install --enable-camera` で準備できます（既定はオフ）。v4l2loopback を「FreeRDP Camera」として今すぐと起動のたびに読み込み、あなたをグループ `video` に加えます。そのあと一度、完全にサインアウト（または再起動）してください。サインイン時に自動で起動するアプリは、カメラの準備ができる前に開いて映像が出ないことがあります。その場合は閉じて開き直してください。ブラウザーは自分でカメラを見つけます。`--disable-camera` で元に戻り、uninstall で取り除かれます。システムを変更するので、どのモードでも install はその部分のために一度だけパスワード（sudo）を求めます。v4l2loopback のパッケージが入っていない場合は、install がお使いのディストリビューション用のコマンドを表示します。macOS：まだ未対応です（Apple のプロファイル2つと、実機の Mac でのテストが必要です）。
- **クライアントからの USB（Linux、プレビュー）：** `uvx rdp-kit-server install --enable-usb=0781:5581,046d:c52b`：各機器を vid:pid で指定します（Linux クライアントでは `lsusb`、Windows クライアントでは `usbipd list` で表示されます）。その後、一度サインアウトしてサインインし直してください。`--disable-usb` で元に戻ります。
- **共有ドライブ（Linux、プレビュー）：** クライアントが共有したフォルダーやドライブは、接続中は `~/RemoteDrives/<名前>` に現れ、切断すると消えます。あなた自身のマウントなので、このコンピューターのほかの人には見えません。共有するには、RDP Kit Client の「デバイス」タブ →「共有フォルダー」、FreeRDP の `/drive:<名前>,<フォルダー>`、または Windows のリモート デスクトップの「ローカル リソース → 詳細 → ドライブ」を使います。パッケージ `fuse3` が必要で、ないときは `doctor` が教えてくれます。
- **ロックされたデスクトップ：** GNOME または KDE Plasma のデスクトップがロックされていても、自分のアカウントのパスワードで RDP からログインするとロックが解除されるので、パスワードは一度だけ入力すれば済みます。このとき、このコンピューター自体の画面にもロック解除されたデスクトップが表示されます。その前にいる人は誰でも見たり操作したりできます。切断すると再びロックされます。
- **GNOME 51：ロックされたデスクトップにログインしたあと、文字が入力できない。** 入力する前にウィンドウを一度クリックしてください。アクティビティ画面が開いたら、もう一度クリックします。GNOME 51 の既知の不具合です。
- **映像コーデック：** サーバーは HEVC、AV1、AV2 に加えて H.264 4:2:0 も提供します（Windows 自身のリモートデスクトップが使います）。Windows と macOS では常に、Linux ではグラフィックカードがエンコードできるときに提供します（VA-API。できない場合は `doctor` が理由を表示します）。コーデックごとにスイッチがあります。`--disable-hevc` でオフ、`--enable-hevc` で再びオン、値を付けると上限になり、ビット深度、次に色形式の順です：`--enable-hevc=10:420`、`--enable-hevc=420`、`--enable-hevc=8`。クライアントがコーデックごとに色形式（4:4:4 は文字がくっきり、4:2:0 は小さい）とビット深度を、その上限まで選びます。既定では、HEVC は Mac を含むすべてのシステムで 4:4:4・10 ビットまでです。クライアントが色形式を指定しないときはサーバーが選び、ハードウェアが優先です。H.264 は常に 8 ビットです。AV1 と AV2 も 8 ビットですが、アプリが 10 ビットを名指しで求めると、サーバーはソフトウェアでエンコードします。H.264 の既定は 4:2:0 です（Windows では 4:4:4 がブロック状になります）。`--enable-h264=444` で 4:4:4 を有効にできます。UDP：`--enable-udp` / `--disable-udp`（既定はオフ）。Linux では、HEVC 4:2:0・8 ビットは GPU が使えるときは GPU で符号化し（VA-API）、CPU をずっと少なく使います。ほかの形式はソフトウェアのままです。そのため、セッションマネージャーのインストールはあなたと各ヘッドレスのユーザーを GPU のグループ（`render`）に加え、アンインストールは自分が加えた人だけを外します。`doctor` は GPU を使えないユーザーを示します。
- **別のアドレスやポート：** `--bind <アドレス> --port <番号>`（既定は 127.0.0.1 と 3388）。127.0.0.1 や ::1 以外のアドレスにすると、他のコンピューターが SSH を通さずに直接このサーバーに接続できます。その場合、パスワードが唯一の鍵です。`doctor` が警告します。Windows と macOS でも同じで、`--enable-udp` で RDP の UDP を使えます。`0.0.0.0` ではなく、メッシュや VPN のアドレスを指定してください。`0.0.0.0` だと、カフェの Wi-Fi も含め、このコンピューターがつながっているすべてのネットワークに開きます。ファイアウォールは `--open-firewall` を付けない限り変更しません（Windows：そのアドレスに規則を1つ、プライベートとドメインのネットワークだけ。macOS：アプリケーションファイアウォールがサーバーを通します）。uninstall でまた取り除かれます。Linux では、`--open-firewall` が、動いているファイアウォール（firewalld か ufw）でポートを開けます。
- **複数のアドレス：** `uvx rdp-kit-server install --bind 127.0.0.1,192.0.2.20` で両方のアドレス（最大 5 つ）で、TCP と UDP の両方を待ち受けます。サーバーの起動時にまだないアドレス（後からつながる VPN やメッシュなど）があれば、ほかのアドレスで先に動き、そのアドレスを 5 秒ごとに再試行します。`--missing-address error` を付けると、代わりに起動を拒否します。
- **BBR（Linux、セッションマネージャー）：** クライアントの接続は既定で BBR を使います。BBR は、損失のある回線（Wi-Fi、モバイル、長距離）でも画面をなめらかに保つ輻輳制御です（私たちのテストでは、1% の損失で毎秒 13 フレームではなく 27〜30 フレーム）。ほかの人のダウンロードと共有する遅い回線では、帯域の大半を使います（私たちのテストでは、ルーターのバッファーが小さい回線で、ほかのダウンロードに残ったのは帯域の 3 分の 1 未満でした）。そこでは `uvx rdp-kit-server install --tcp-congestion cubic` で、ほかのダウンロードに帯域を残せます。`system` はコンピューター自身の設定を使います（たいていの Linux では CUBIC で、`sysctl net.ipv4.tcp_congestion_control` で確認できます）。`bbr` で戻せます。自分のデスクトップのサーバー（`--mode user-unit`）は接続ごとには選べないので、そこで `--tcp-congestion bbr` を指定すると、install がコンピューター全体に設定するコマンドを表示します。
- **使われていないデスクトップのメモリ（Linux、セッションマネージャー、GNOME。既定はオフ）：** `uvx rdp-kit-server install --free-memory-after 10` とすると、だれも接続していない状態が 10 分続いたとき、画面が使っているメモリを解放します。デスクトップとその中のプログラムは動き続け、次の接続では新しい画面が作られます。`0` でオフに戻ります。
- **デスクトップを選ぶ：** セッションマネージャーが始めるセッション（`install --mode headless` を実行した場合）は、別のものを選ばない限り GNOME です。`uvx rdp-kit-server desktop plasma`（または `sway`、`soul`、`gnome`）を実行すると、次の新しいセッションから使われます。すでにあるセッションは、サインアウトするまで今のデスクトップのままです。そのデスクトップがこのコンピューターにないか古すぎる場合は、直すためのコマンドと一緒にそう表示します。`uvx rdp-kit-server desktop` だけを実行すると、今どれを選んでいるかを表示します。**KDE Plasma**（KWin 6.8以降）では、画面、キーとポインター、サイズ変更と複数のモニター、クリップボード（双方向のテキスト。Linux 版クライアントなら、双方向のファイルと、セッションでコピーした画像も）、音、共有したドライブ、同じセッションへの再接続が使えます。KDE では、メインのモニターのデスクトップがウィンドウより少し小さくなることがあり（幅が最大7ピクセル、高さが1ピクセル）、その細い縁は黒いままです。GPU がない場合、KWin は `/dev/udmabuf` を使ってソフトウェアで描画するため、自分のアカウントがそれを開ける必要があります。`ls -l /dev/udmabuf` でグループ（多くは `kvm`）を確認し、`sudo usermod -aG kvm $USER`（そのグループ名で）で自分を加えてから、サインアウトしてもう一度サインインしてください。 **sway**（1.12以降）：`uvx rdp-kit-server desktop sway` を実行します。画面、キーとポインター、サイズ変更と複数のモニター、クリップボード（双方向のテキスト。Linux 版クライアントなら、双方向のファイルと、セッションでコピーした画像も）、音、共有したドライブ、同じセッションへの再接続が使えます。マウスポインターは、GNOME や KDE と同じように自分のコンピューターが描くので、くっきり見え、手の動きにぴったりついてきます。古い sway では画面の一部になることがあります。wlroots を使うほかのコンポジターでも動くかもしれませんが、モニターは1つだけで、テストしているのは sway だけです。まだできないこと：RDP のログインでロックされたデスクトップを解除すること。
- **自分の Plasma または sway：** このコンピューターで KDE Plasma または sway にすでにログインしている場合、セッションマネージャーはそのデスクトップをそのまま共有します。そのデスクトップ自身のモニターを使い、クライアントが拡大縮小します。このコンピューター自体の画面には操作がすべて表示されるので、その前にいる人は誰でも見たり操作したりできます。そのデスクトップがロックされている場合、Plasma は RDP のログインでロックが解除されます。sway ではロック画面が表示されるので、そこでパスワードを入力します。切断すると、接続したときにロックされていた KDE のデスクトップは再びロックされます。sway のデスクトップは自動ではロックされないので、コンピューターの前に誰かがいるかもしれない場合は、切断する前に自分でロックしてください。

---

## Français

# rdp-kit-server

Partagez le bureau de cet ordinateur avec un client de bureau à distance en une commande, sous Windows, Linux et
macOS. Il installe le serveur de FreeRDP (vidéo AV1, son, caméra) comme chaque système l’attend, le vérifie et le
retire proprement.

## Démarrage rapide

1. Installez uv (une fois) : https://docs.astral.sh/uv/getting-started/installation/
2. Installez le serveur :

   ```
   uvx rdp-kit-server install
   ```

   Il demande les droits d’administrateur une seule fois et dit ce qu’il va ajouter, et pourquoi.
3. Vérifiez-le :

   ```
   uvx rdp-kit-server doctor
   ```

   Une ligne par vérification ; un problème vient avec sa solution.

   - `uvx rdp-kit-server status` : le serveur en un coup d’œil (en marche ou non, où il écoute, combien de clients
     sont connectés), sans droits d’administrateur. `doctor` reste la vérification approfondie.
   - `uvx rdp-kit-server restart` : après avoir changé les réglages propres du serveur (par ex.
     ~/.config/freerdp/shadow/shadow.conf, que l’installation ne touche pas), le serveur les relit. Il demande
     d’abord si des clients sont connectés ; leurs sessions restent.

## Où il fonctionne

Testé le 2027-01-01 (Windows et macOS le 2026-12-31) avec le serveur et l’application
([RDP Kit Client](https://github.com/congzhangzh/rdp-kit-client)) de la version 20261231.4 :

| Système | x86_64 | arm64 | Remarques |
|---|:-:|:-:|---|
| Debian 13 | ✅ | – | GNOME et le gestionnaire de sessions aussi |
| Debian testing | ✅ | ✅ | Et toute l’installation avec GNOME et le gestionnaire de sessions |
| Debian 12 | ✅ | – | Son propre GNOME, 43, est trop ancien : vous verriez l’image, sans pouvoir taper ni cliquer. Il faut GNOME 45 ou plus récent |
| Ubuntu 24.04, Ubuntu 26.04, Ubuntu 26.10 | ✅ | – | |
| Ubuntu 22.04 | ✅ | – | Son propre GNOME, 42, est trop ancien : vous verriez l’image, sans pouvoir taper ni cliquer. Il faut GNOME 45 ou plus récent |
| Fedora 44, Fedora 45, Fedora Rawhide | ✅ | – | |
| AlmaLinux 10, CentOS Stream 10 | ✅ | – | |
| AlmaLinux 9 | ✅ | – | Son propre GNOME, 40, est trop ancien : vous verriez l’image, sans pouvoir taper ni cliquer. Il faut GNOME 45 ou plus récent |
| Arch Linux | ✅ | – | À partir de 20270101.2 : avant, `install` ne nomme pas les paquets pour Arch. Arch n’existe que pour x86_64 |
| openSUSE Leap 16.0, openSUSE Leap 16.1, openSUSE Tumbleweed | ✅ | – | À partir de 20270101.3 : avec un serveur plus ancien, personne ne peut se connecter |
| Windows Server 2025 | ✅ | – | Installation, connexion, session et retrait, sur les machines de GitHub. Pas sur un PC avec son propre écran |
| Windows 11 | – | ✅ | Installation, connexion, session et retrait, sur les machines de GitHub. Pas sur un PC avec son propre écran |
| macOS 15 | ⛔ | ✅ | Puces Apple seulement : il n’y a pas de serveur pour les Mac Intel. Sur les machines de GitHub : installation, retrait, refus d’un autre utilisateur, et une session sans mot de passe. Non testé : la connexion du propriétaire lui-même, et un Mac avec son propre écran |

✅ testé · ⛔ non pris en charge, pour la raison indiquée · – non testé

- **Linux** a été testé dans un conteneur de chaque système, avec un écran virtuel (X11) : les paquets que `install`
  nomme, puis le serveur, la fenêtre de l’application, une connexion avec le client de l’application, l’image et la
  frappe. Sans vrai écran, ni carte graphique, ni son.
- **GNOME et le gestionnaire de sessions** (une connexion démarre un bureau à vous) n’ont été testés que sur Debian
  testing et Debian 13, dans un conteneur aussi. Les bureaux qu’il faut pour chaque manière : voir « Remarques ».
- **RISC-V :** non pris en charge, nos versions n’ont pas de serveur pour lui.

## Se connecter depuis un autre ordinateur

Le serveur n’écoute que sur cet ordinateur (127.0.0.1, port 3388) ; les clients passent par SSH :

```
ssh -L 13388:127.0.0.1:3388 <utilisateur>@<cet ordinateur>
```

puis ouvrez `127.0.0.1:13388` dans un client, par exemple `uvx rdp-kit-client`.

**Linux : avec un navigateur, sans rien installer là où vous êtes.** Le serveur apporte une passerelle web, sur le port
3390 de son propre ordinateur. Une ligne SSH y mène un navigateur d’un autre ordinateur :

```
ssh -N -L 13390:127.0.0.1:3390 <utilisateur>@<cet ordinateur>
```

Chrome, Edge et Firefox ; Safari ne laisse pas la page ouvrir une telle connexion. Ouvrez ensuite le lien que
`uvx rdp-kit-server link` affiche sur cet ordinateur. Il remplit le
[client web](https://congzhangzh.github.io/freerdp-web/) et désigne le certificat du serveur : le navigateur n’en accepte
aucun autre. (Sans le lien : Avancé, la passerelle `127.0.0.1:13390`. Le navigateur fait alors confiance au premier
certificat qu’il rencontre.)

La passerelle n’écoute que sur 127.0.0.1 et ::1, ne laisse entrer que la page du client web (`--web-origins
https://rdp.example.org` en nomme d’autres, séparées par des virgules) et ne mène qu’à ce serveur. Ce qu’elle ouvre : chaque
utilisateur et chaque programme de cet ordinateur y atteint l’écran de connexion, comme sur le port 3388. `install` l’active, et
aussi la première mise à jour depuis une version qui ne l’avait pas ; `uvx rdp-kit-server install --disable-web-gateway` la
coupe, et une mise à jour garde ce choix (`--enable-web-gateway` la remet). Avec `--socket`, il n’y en a pas. Si autre
chose occupe le port 3390, le serveur tourne sans elle, et `doctor` dit qui occupe le port.

**Linux, gestionnaire de sessions : un socket au lieu d’un port.** `uvx rdp-kit-server install --socket` fait écouter le
serveur sur un fichier, `/run/freerdp-sesman/sesman.socket`, au lieu du port 3388. Seuls les membres du groupe
`freerdp-sesman` peuvent l’ouvrir ; l’installation vous y ajoute (reconnectez-vous, ou lancez `newgrp freerdp-sesman`,
pour l’utiliser dans un terminal déjà ouvert). Les clients passent par SSH de la même façon, vers le socket :

```
ssh -L 13388:/run/freerdp-sesman/sesman.socket <utilisateur>@<cet ordinateur>
```

puis ouvrez `127.0.0.1:13388` dans un client. Pour autoriser un autre utilisateur : `uvx rdp-kit-server allow
<utilisateur>` (et `deny <utilisateur>` pour le retirer) ; cet utilisateur se déconnecte puis se reconnecte une fois.

**Linux : l’UDP sur votre propre réseau.** RDP peut aussi transporter la session en UDP, ce qui peut être plus fluide
sur une liaison longue ou avec des pertes. L’UDP ne passe pas par un tunnel SSH : le client doit donc atteindre cet
ordinateur directement, sur le même réseau ou par votre propre maillage. Installez le serveur sur l’adresse de cet
ordinateur dans ce réseau, avec l’UDP :

```
uvx rdp-kit-server install --bind <adresse de cet ordinateur dans ce réseau> --enable-udp
```

Sous GNOME, c’est le gestionnaire de sessions : la session de chaque utilisateur a l’UDP, les sessions sans écran aussi.
RDP Kit Client utilise alors l’UDP de lui-même (onglet Avancé, **Transport** : Auto, son réglage par défaut) ; avec
TCP seulement, non. Si l’UDP tombe pendant une session, le client se reconnecte en TCP de lui-même, et
votre bureau reste tel quel. Si un pare-feu tourne sur cet ordinateur, ajoutez `--open-firewall` pour laisser passer le
TCP et l’UDP sur ce port. Ne liez qu’une adresse injoignable depuis Internet. Une session déjà en cours a l’UDP au
prochain démarrage de son serveur (après une déconnexion de votre compte, ou une mise à jour). `uvx rdp-kit-server
install --disable-udp` désactive à nouveau l’UDP. Avec `--socket`, pas d’UDP : un socket n’a pas d’adresse réseau.

QUIC est notre propre transport entre le serveur et les clients du kit (le Bureau à distance de Windows ne l’a pas).
Comme l’UDP, il peut être plus fluide sur une liaison qui perd des paquets, et il demande la même connexion directe :

```
uvx rdp-kit-server install --bind <adresse de cet ordinateur dans ce réseau> --enable-quic
```

Un seul port pour tout : le serveur prend QUIC sur l’UDP de son port TCP (3388), à côté de l’UDP de RDP, sur les
adresses où il écoute en TCP ; rediriger TCP et UDP de ce seul port suffit donc. Une mise à jour déplace d’elle-même
une installation sur l’UDP 3387, l’ancien port de QUIC, vers le port unique ; un client plus ancien qui appelle encore
3387 se connecte en TCP, mettez donc aussi les clients à jour (`--enable-quic=<port>` met QUIC sur un autre port). RDP Kit Client essaie QUIC de
lui-même (onglet Avancé, **Transport** : Auto, son réglage par défaut), sur le port même de la connexion ; si rien n’y
répond, il se connecte en TCP. Avec le gestionnaire de sessions, une connexion en QUIC peut aussi démarrer votre bureau, même après un redémarrage ou une fermeture de session : un petit serveur sans bureau vous attend, et le bureau ne démarre qu’après une connexion réussie avec votre mot de passe. Pour cela, vos propres services d’arrière-plan (`systemctl --user`) tournent dès le démarrage de l’ordinateur et continuent après la fermeture de session ; `--enable-quic=off` arrête cela aussi. La toute première connexion à un ordinateur qui vient d’être installé passe en TCP (choisissez « Auto »). C’est aussi le cas de la première après un redémarrage ou une fermeture de session quand votre dossier personnel est verrouillé jusqu’à votre connexion. Quand un autre compte utilise notre serveur sur cet ordinateur, ou peut l’utiliser, cette première connexion ne passe en QUIC que depuis l’application, et seulement si vous vous êtes déjà connecté en QUIC au cours des 30 derniers jours : l’application détient alors un ticket aléatoire à usage unique, qui indique au serveur de quel bureau il s’agit. Il ne permet à personne d’ouvrir une session. Le navigateur et les anciennes applications passent alors en TCP. L’installation du gestionnaire de sessions vous inscrit sur sa liste de
pré-démarrage (`/etc/freerdp/sesman/prestart`, un nom d’utilisateur par ligne) : il démarre votre serveur pendant que
votre session de bureau tourne, et votre première connexion après un redémarrage passe aussi en QUIC (il faut
l’UDP de RDP, que `--enable-quic` active en même temps, sauf si vous avez choisi `--disable-udp` ; `--disable-prestart` ne vous inscrit pas, la désinstallation n’enlève que votre ligne ; `doctor`
montre qui y figure). `doctor` affiche
« QUIC on UDP 3388, ..., the one port with TCP » et, si un pare-feu tourne, la commande qui l’ouvre (`--open-firewall`
le fait pour vous). Avec le gestionnaire de sessions, un seul utilisateur à la fois a QUIC : la session
d’un autre reste en TCP. QUIC envoie avec BBR, qui garde l’image fluide sur une
liaison qui perd des paquets, mais prend l’essentiel d’une liaison lente partagée avec les téléchargements des
autres ; `/quic-cc:cubic` côté client leur laisse de la place. `--enable-quic=off` le désactive à nouveau. Avec
`--socket`, pas de QUIC.

Le client web se connecte aussi en QUIC, en WebTransport, sur le même port UDP : sans passerelle. Il vient avec
`--enable-quic` (pas d’interrupteur à lui), pour la page du client web ; `--web-origins https://rdp.example.org` nomme
d’autres pages (séparées par des virgules). Seules les pages https, ou une page sur cet ordinateur
(http://localhost), peuvent l’utiliser : c’est une règle des navigateurs. Votre navigateur peut
demander si la page peut accéder à votre réseau local. Choisissez « Autoriser » : votre serveur s’y trouve. Quand votre session de bureau
tourne, install se termine par un lien prêt à l’emploi : ouvrez-le dans un navigateur sur l’autre ordinateur, et il se
connecte directement dès la première fois (`uvx rdp-kit-server link` le montre à nouveau, ou dit ce qui manque). Une
connexion par la passerelle convient aussi : le serveur donne à la page son port et ses certificats, et les connexions suivantes passent en WebTransport d’elles-mêmes
(« Automatique », dans les réglages avancés de la page, revient à la passerelle et dit pourquoi). Le serveur garde
un an de certificats et les renouvelle lui-même ; `doctor` dit jusqu’à quand.

L’UDP ne traverse pas un tunnel SSH : la page n’utilise WebTransport qu’à une adresse que les navigateurs atteignent
en UDP. L’outil la donne lui-même au serveur : la première adresse de `--bind` que les autres ordinateurs atteignent
(une adresse du maillage ou du réseau local). `--web-host <nom>` en nomme une autre, pour un chemin que l’outil ne voit
pas (un NAT ou une redirection de port) ; une mise à jour la garde, et `--web-host auto` revient à l’adresse de
`--bind`. Avec seulement 127.0.0.1 (la façon SSH), la page reste sur la passerelle, sans attente. `doctor` dit
l’adresse.

Sous **Windows et macOS**, la même commande active QUIC, et les navigateurs se connectent directement dès la première
fois. Le gestionnaire de sessions, la liste de prédémarrage et la première connexion en TCP ou par la passerelle, décrits
plus haut, ne concernent que Linux. Vers la fin, install affiche un lien prêt à l’emploi : ouvrez-le dans un navigateur
sur l’autre ordinateur. Pour le revoir, lancez `uvx rdp-kit-server link` dans un PowerShell administrateur sous Windows,
ou `sudo uvx rdp-kit-server link` sur un Mac : seuls les administrateurs peuvent lire les certificats du serveur. Le
pare-feu de Windows bloque en général les autres ordinateurs : ajoutez `--open-firewall` à la commande d’installation, et
il laisse entrer TCP et UDP sur ce port, sur les réseaux privés et de domaine seulement. Si Windows considère votre réseau
comme public, install et `doctor` le signalent et disent comment le changer. Si le pare-feu du Mac est actif, la même option
laisse entrer le serveur. *Sur Mac, nous ne l'avons pas encore essayé.*

## S'y connecter par un ID, à travers votre propre hub (version préliminaire)

Pas de VPN, pas d'adresse à retenir, aucun réglage de routeur du côté de l'ordinateur à joindre. Un de vos ordinateurs fait tourner le hub ; les autres doivent pouvoir atteindre son port 3395 (derrière un routeur à la maison, ouvrez-y ce seul port, en UDP et en TCP). Quand leurs réseaux le permettent, les deux ordinateurs se parlent directement ; sinon le hub transporte tout, chiffré de bout en bout. Un réseau qui bloque l'UDP convient aussi, en TCP.

```
uvx rdp-kit-server hub                         # sur l'ordinateur du hub : le hub tourne jusqu'à ce que vous le fermiez
uvx rdp-kit-server hub invite computer         # au même endroit, dans une deuxième fenêtre : un code pour un ordinateur
uvx rdp-kit-server hub invite app              # et un code pour l'appareil que vous utilisez
uvx rdp-kit-server hub invite web <hub>        # ou un lien pour un navigateur : rien à installer là où vous êtes
uvx rdp-kit-server hub join <hub> <code>       # sur l'ordinateur à joindre, après install
uvx rdp-kit-client hub join <hub> <code>       # là où vous êtes, une seule fois
uvx rdp-kit-client hub connect <ID or name>
```

L'ordinateur à joindre peut être sous Linux, Windows ou macOS. `join` n'ajoute aucune règle de pare-feu : quand la voie directe est bloquée, le hub relaie la connexion, chiffrée de bout en bout. Là où vous êtes, ce peut être Linux, un Mac ou Windows. Sous Windows, tapez les commandes telles quelles, avec `uvx`, dans Windows Terminal ou PowerShell.

`<hub>` est l'adresse de l'ordinateur du hub. Chaque code fait entrer un seul appareil, une seule fois, dans les 10 minutes. Chaque appareil reçoit un ID de neuf chiffres qui ne change pas ; le nom est facultatif (`hub name`). Sur l'ordinateur du hub, `hub list` montre les appareils et `hub remove <ID or name>` met fin à l'accès de l'un d'eux. Sur l'ordinateur à joindre, `join` ajoute un seul service, `rdp-kit-hub`, qui garde la liaison avec le hub ; `hub leave` le retire, et `uninstall` aussi. Ne donnez un code qu'à des personnes de confiance : qui est entré voit les noms de tous les ordinateurs du hub et arrive jusqu'à leur écran de connexion, où votre mot de passe est le verrou.

**Garder le hub en marche :** un hub doit toujours être allumé : un ordinateur qui se met en veille en prive tout le monde. Sur l'ordinateur du hub (Linux avec systemd, Windows ou macOS), `uvx rdp-kit-server hub install --address <hub>` en fait un service, dès maintenant et après chaque redémarrage ; `--dry-run` montre seulement ce qu'il ferait. Il demande les droits d'administrateur une seule fois et tourne sous un compte à lui. Il n'ouvre rien de lui-même dans le pare-feu de cet ordinateur : sous Windows et sur un Mac, ajoutez `--open-firewall` ; sous Linux, ouvrez vous-même le port 3395, en UDP et en TCP. Avec l'adresse, chaque ligne affichée par `hub invite` est prête à coller. Un hub qui tournait dans le terminal garde sa clé, sa liste et les ID : fermez-le d'abord ; ils sont copiés, l'ancien dossier reste, et aucun appareil n'a à rejoindre de nouveau. `hub status` montre si le hub tourne et quels appareils sont connectés. Ensuite, `invite`, `list` et `remove` demandent les droits d'administrateur. `update` et `rollback` du serveur emmènent le hub avec eux ; les bureaux ouverts qui passent par lui sont coupés un instant. `hub uninstall` retire le service et demande si la clé et la liste partent aussi (elles restent, sauf si vous dites oui) ; le `uninstall` du serveur lui-même ne touche pas à ce service. Un Mac qui est à la fois le hub et un ordinateur derrière lui a aussi besoin de `--open-firewall`, tant que son pare-feu est actif.

**Dans un navigateur :** `hub invite web <hub>` affiche un lien. Ouvrez-le une fois dans le navigateur de votre choix, cliquez sur Rejoindre et choisissez votre ordinateur dans la liste ; ensuite, [la page](https://congzhangzh.github.io/freerdp-web/) connaît votre hub. Le navigateur doit pouvoir atteindre le hub en UDP, et tout passe par le hub, chiffré jusqu'à l'ordinateur. Le navigateur garde sa propre clé : qui utilise ce profil de navigateur voit les noms de vos ordinateurs, et votre mot de passe y est le verrou. Essayé dans Chromium. Firefox 153 a réussi un test plus court, sans vrai bureau ; Safari n'a pas encore été essayé. Cette clé appartient à toute l'adresse du site, `congzhangzh.github.io` : nos autres pages à cette adresse pourraient la lire aussi, de même que quiconque prendrait le contrôle de l'une d'elles. Seul le compte GitHub de ce projet y publie. Si vous ne voulez pas dépendre de cela, utilisez votre propre copie de la page (en https) et indiquez-la avec `--page`. Le hub ne répond aux navigateurs que tant qu'il y en a au moins un dans sa liste, et jusqu'à un jour après la création du dernier lien ; sinon, cette porte est fermée.

## Passer de xrdp à notre serveur

Notre serveur peut tourner à côté de xrdp : essayez-le, et gardez xrdp comme retour en arrière.

1. Installez-le : `uvx rdp-kit-server install`. Sous GNOME, il prend le mode gestionnaire de sessions ; xrdp continue
   sur son propre port (3389 par défaut).
2. Connectez-vous par SSH comme dans « Se connecter depuis un autre ordinateur ». Notre serveur n’écoute que sur cet
   ordinateur (127.0.0.1:3388), pas sur le réseau comme xrdp par défaut.
3. Quand tout va bien, arrêtez xrdp : `sudo systemctl disable --now xrdp xrdp-sesman`. Pour revenir :
   `sudo systemctl enable --now xrdp`.

Ce qui change :

- **Votre bureau :** vous entrez directement dans votre propre session GNOME. Elle doit être ouverte sur cet
  ordinateur ; pour qu’elle soit lancée pour vous, comme avec xrdp, installez avec `--mode headless`. Pas d’écran de
  connexion xrdp ; pour lancer KDE Plasma ou sway au lieu de GNOME, voir « Choisir votre bureau ». Sur un bureau X11
  (Xfce, MATE…), install partage le bureau sur lequel vous êtes connecté ; il ne lance pas de session X11 lui-même.
- **Les fichiers :** copiez-collez fichiers et images dans les deux sens, sous GNOME aussi (xrdp ne le fait que dans
  les sessions Xorg).
- **Vos lecteurs :** un lecteur partagé par le client apparaît dans `~/RemoteDrives/<nom>` (xrdp :
  `~/thinclient_drives`).
- **La même session :** une reconnexion vous ramène à la session quittée, comme avec xrdp.
- `uvx rdp-kit-server doctor` vous dit si xrdp tourne encore, et que les deux peuvent cohabiter.

## Le retirer

```
uvx rdp-kit-server uninstall
```

Il retire exactement ce que l’installation a ajouté (il en garde la liste), rien d’autre.

- **Linux, gestionnaire de sessions :** les sessions GNOME sans écran qu’il a lancées continuent (elles peuvent
  contenir le travail de quelqu’un), et la désinstallation le signale ; ajoutez `--end-sessions` pour les fermer aussi.
- **macOS :** une ligne reste dans la liste de launchd, indiquant que le service FreeRDP Shadow a été autorisé (deux,
  si vous avez mis à jour depuis une ancienne version non signée) ; elle ne lance rien (macOS n’a pas de commande pour
  la retirer).
- **Un ancien FreeRDP Shadow sur cet ordinateur :** install remplace de lui-même le serveur du kit installé à la main
  depuis son zip (sous Linux, les anciens fichiers sont gardés, renommés). Si un client y est encore connecté, install
  s’arrête et vous demande de le déconnecter d’abord. Pour ce qu’il ne reconnaît pas comme venant du kit, install ne
  change rien et affiche les commandes exactes pour le retirer (sous Windows, dans un PowerShell administrateur) ;
  lancez-les, puis relancez install.

## Remarques

- **Linux :** l’installation choisit le mode elle-même. Sous GNOME, et sous Wayland avec KDE Plasma (KWin 6.8 ou plus
  récent) ou sway (1.12 ou plus récent), c’est le gestionnaire de sessions : vous pouvez vous connecter tant que votre
  session est ouverte sur cet ordinateur. Pour vous connecter quand personne n’a ouvert de session, par exemple après un
  redémarrage, lancez une fois `uvx rdp-kit-server install --mode headless` ; le serveur démarre alors un bureau pour
  vous. Sur un autre bureau, ou KDE Plasma sous X11, l’installation partage votre propre bureau. Une mise à jour garde
  le mode en place. `--mode sesman|user-unit|headless` le choisit à votre place.
- **macOS :** FreeRDP Shadow a besoin de deux autorisations, Enregistrement de l’écran et de l’audio système, et
  Accessibilité ; quand elles manquent et que vous êtes devant le Mac, install ouvre pour vous Réglages Système à ces
  deux endroits : autorisez-y FreeRDP Shadow. `doctor` signale ce qui manque encore. Signée avec un Developer ID : les
  mises à jour suivantes devraient conserver les autorisations. La première mise à jour depuis une ancienne version non
  signée les redemande une fois : retirez l’ancienne entrée FreeRDP Shadow (−), puis autorisez la nouvelle.
- **Mises à jour :** relancer install met à jour sur place et garde vos choix. Avec le gestionnaire de sessions, une
  mise à jour déconnecte un instant les clients connectés ; leurs sessions restent, et ils peuvent se reconnecter
  aussitôt. install demande d’abord quand des clients sont connectés. Les nouveaux réglages arrivent dans la session
  d’un utilisateur à sa connexion suivante. Si un ancien fichier de réglages à vous empêche les
  nouvelles options d’agir, install demande avant de le mettre de côté, et uninstall le remet en place.
- **Mettre à jour sans risque.** Pour voir ce qu’une mise à jour changerait, sans rien changer :
  `uvx rdp-kit-server install --dry-run` (sans droits d’administrateur). Sous Linux et Windows, chaque mise à jour garde
  la version d’avant ; sous macOS, pas encore : `rollback` y affiche la commande qui installe la version précédente.
  `uvx rdp-kit-server rollback` la ramène, avec les réglages qu’elle avait (`rollback --dry-run` montre ce qu’il ferait ;
  `rollback` à nouveau revient à la plus récente). Si le serveur devient alors joignable plus largement qu’à présent (une
  autre adresse, UDP, QUIC), il demande d’abord ; sans terminal il s’arrête, et `rollback --wider` dit oui. Votre choix
  de bureau et vos sessions ne sont jamais touchés ; les clients connectés sont déconnectés un instant.
- **Y a-t-il une nouvelle version ?** `uvx rdp-kit-server update --check` regarde une fois et ne change rien. Sinon,
  personne n’est interrogé : `uvx rdp-kit-server update --auto on` laisse aussi `status` regarder, une fois par jour et
  seulement dans un terminal (désactivé au départ ; `--auto off` pour revenir). Ce qui est demandé, et à qui : une seule
  requête en https à GitHub (`api.github.com`) pour la liste publique de nos versions. Elle ne porte ni version, ni nom,
  ni rien sur vous ou votre ordinateur ; GitHub voit votre adresse internet, comme pour toute page web.
- **Mettre à jour.** `uvx rdp-kit-server update` prend la dernière version, la vérifie et l’installe ici ; rien d’autre
  que vous ne le lance. La connexion se coupe quelques secondes et tous les réglages restent. Si le nouveau serveur
  ne répond pas en 60 secondes, à chaque adresse où l’ancien répondait, l’ancien revient tout seul, même si la mise à jour
  est interrompue (disque plein ; coupure de courant : au prochain démarrage) ; `rollback` revient en arrière à la main. Avant
  tout remplacement, le SHA-256 du fichier doit être le même chez GitHub et chez PyPI, la provenance de PyPI doit dire que
  notre propre procédure de publication l’a fait, la signature qui l’atteste doit être bonne et venir vraiment de cette
  procédure, et ce que `uv` a téléchargé doit avoir ce SHA-256. Au moindre doute, rien ne change et c’est dit ; une
  vérification qui ne peut pas se faire est un doute aussi, et le message donne alors la commande qui installe sans elle. La signature est vérifiée avec
  le code de PyPI et de Sigstore ([pypi-attestations](https://pypi.org/project/pypi-attestations/)), qui ne fait pas partie de ce
  programme : `uv` le prend sur PyPI à la première mise à jour (environ 14 Mo, 50 Mo sur le disque, gardés dans le cache de `uv`), chaque fichier
  devant avoir le SHA-256 inscrit dans ce programme, et chaque vérification demande à Sigstore
  (`tuf-repo-cdn.sigstore.dev`) sa liste de clés de confiance. Ce code n’existe pas pour RISC-V : là, `update` fait les
  autres vérifications et dit que la signature n’est pas vérifiée. Les téléchargements sont faits par `uv` depuis PyPI, qui
  apprend la version de `uv` et le type de votre système, comme à chaque installation. Sur un Mac, sous
  Windows, ou si le serveur n’est pas venu par `uvx` ou `uv tool install`, seule la commande est affichée.
- **Caméra :** les clients peuvent partager leur caméra dans ce bureau : Windows 11 et Windows Server 2025, et Linux
  avec v4l2loopback. Sous Linux, `uvx rdp-kit-server install --enable-camera` la prépare (désactivé par défaut) : il
  charge v4l2loopback sous le nom « FreeRDP Camera », maintenant et à chaque démarrage, et vous ajoute au groupe
  `video` ; déconnectez-vous ensuite complètement une fois (ou redémarrez). Une application lancée automatiquement à
  l’ouverture de session peut ouvrir la caméra avant qu’elle soit prête et n’afficher aucune image. Fermez-la puis
  rouvrez-la. Les navigateurs retrouvent la caméra d’eux-mêmes. `--disable-camera` l’annule, et uninstall le retire.
  Comme cela modifie le système, install vous demande une fois votre mot de passe (sudo) pour cette partie, quel que
  soit le mode. Si le paquet v4l2loopback n’est pas installé, install affiche la commande pour votre distribution.
  Sous macOS : pas encore (il faut deux profils Apple et un test sur un vrai Mac).
- **USB des clients (Linux, préversion) :** `uvx rdp-kit-server install --enable-usb=0781:5581,046d:c52b` : indiquez
  chaque périphérique en vid:pid (`lsusb` sur un client Linux ou `usbipd list` sur un client Windows les affiche).
  Déconnectez-vous puis reconnectez-vous une fois. `--disable-usb` annule cela.
- **Lecteurs partagés (Linux, aperçu) :** un dossier ou un lecteur partagé par le client apparaît dans
  `~/RemoteDrives/<nom>` pendant la connexion, et disparaît à son départ. C’est votre propre montage : personne d’autre
  sur l’ordinateur ne le voit. Pour en partager un : l’onglet Périphériques → Dossiers partagés de RDP Kit Client,
  `/drive:<nom>,<dossier>` de FreeRDP, ou Ressources locales → Plus… → Lecteurs du Bureau à distance de Windows. Il faut
  le paquet `fuse3` ; `doctor` le signale s’il manque.
- **Un bureau verrouillé :** si votre bureau GNOME ou KDE Plasma est verrouillé, la connexion RDP avec le mot de passe de votre compte
  le déverrouille : vous ne tapez votre mot de passe qu’une fois. L’écran de l’ordinateur lui-même affiche alors aussi
  le bureau déverrouillé : toute personne devant lui peut le voir et s’en servir. Il se reverrouille à la déconnexion.
- **GNOME 51 : après la connexion à un bureau verrouillé, le clavier ne répond pas.** Cliquez une fois dans la fenêtre avant de taper ; si la vue d’ensemble s’ouvre, cliquez encore une fois. C’est un défaut connu de GNOME 51.
- **Codecs vidéo :** le serveur propose HEVC, AV1 et AV2, et aussi le H.264 4:2:0 (qu’utilise le Bureau à distance de
  Windows) : sous Windows et macOS toujours, sous Linux quand la carte graphique sait l’encoder (VA-API ; sinon,
  `doctor` en donne la raison). Chaque codec a son option : `--disable-hevc` le désactive, `--enable-hevc` le réactive,
  et une valeur fixe un plafond, la profondeur de bits d’abord, puis la couleur : `--enable-hevc=10:420`,
  `--enable-hevc=420` ou `--enable-hevc=8`. Votre client choisit la couleur (4:4:4 pour un texte net, 4:2:0 plus léger)
  et la profondeur de bits de chaque codec, jusqu’à ce plafond. Par défaut, le HEVC va jusqu’au 4:4:4 et 10 bits sur
  tous les systèmes, Mac compris ; quand le client laisse la couleur ouverte, le serveur choisit, le matériel d’abord.
  Le H.264 est toujours en 8 bits. L’AV1 et l’AV2 aussi, sauf si l’application demande le 10 bits par son nom ; le serveur
  l’encode alors en logiciel. Le H.264 est en 4:2:0 par défaut (sous Windows son 4:4:4 sort en blocs) ;
  `--enable-h264=444` active le 4:4:4. UDP : `--enable-udp` / `--disable-udp` (désactivé par défaut). Sous Linux, le
  HEVC 4:2:0 8 bits est encodé sur le GPU quand il le peut (VA-API), avec bien moins de CPU ; ses autres formes restent
  en logiciel. L’installation du gestionnaire de sessions vous ajoute, vous et chaque utilisateur sans écran, au groupe
  du GPU (`render`) pour cela, et la désinstallation ne retire que ceux qu’elle a ajoutés ; `doctor` nomme quiconque ne
  peut pas utiliser le GPU.
- **Une autre adresse ou un autre port :** `--bind <adresse> --port <n>` (par défaut 127.0.0.1 et 3388). Une adresse
  autre que 127.0.0.1 ou ::1 permet à d’autres ordinateurs de joindre ce serveur directement, sans SSH ; le mot de passe
  est alors le seul verrou ; `doctor` le signale. Pareil sous Windows et macOS, avec `--enable-udp` pour l’UDP de RDP.
  Liez l’adresse de votre réseau maillé ou de votre VPN, pas `0.0.0.0`, qui l’ouvre sur tous les réseaux où se trouve
  l’ordinateur, Wi-Fi de café compris. Le pare-feu n’est jamais modifié sans `--open-firewall` (Windows : une règle pour
  cette adresse, réseaux privés et de domaine seulement ; macOS : le pare-feu d’applications laisse entrer le serveur),
  et uninstall la retire. Sous Linux, `--open-firewall` ouvre le port dans le pare-feu actif (firewalld ou ufw).
- **Plusieurs adresses :** `uvx rdp-kit-server install --bind 127.0.0.1,192.0.2.20` écoute sur les deux (jusqu'à 5), en
  TCP et en UDP. Si une adresse n'existe pas encore au démarrage du serveur (un VPN ou un maillage qui arrive plus
  tard), le serveur sert les autres et la réessaie toutes les 5 secondes ; `--missing-address error` le fait plutôt
  refuser de démarrer.
- **BBR (Linux, gestionnaire de sessions) :** les connexions des clients utilisent BBR par défaut, un contrôle de
  congestion qui garde l’image fluide sur un lien avec des pertes (Wi-Fi, mobile, longue distance ; dans notre test à
  1 % de pertes : 27 à 30 images/s au lieu de 13). Sur un lien lent partagé avec les téléchargements d’autres
  personnes, il en prend la plus grande part (dans notre test, sur un lien dont le routeur a un petit tampon, les
  autres téléchargements ont gardé moins d’un tiers du débit) : là, `uvx rdp-kit-server install --tcp-congestion cubic`
  leur laisse de la place ; `system` utilise le réglage propre à l’ordinateur (CUBIC sur la plupart des Linux ;
  `sysctl net.ipv4.tcp_congestion_control` l’affiche), et `bbr` revient en arrière. Le serveur de votre propre bureau
  (`--mode user-unit`) ne peut pas le choisir par connexion : là, `--tcp-congestion bbr` affiche la commande pour le
  régler sur tout l’ordinateur.
- **Mémoire d’un bureau inutilisé (Linux, gestionnaire de sessions, GNOME ; désactivé par défaut) :**
  `uvx rdp-kit-server install --free-memory-after 10` libère la mémoire de l’image quand personne n’est connecté depuis
  10 minutes. Votre bureau et ses programmes continuent, et la connexion suivante reçoit une nouvelle image. `0` le
  désactive.
- **Choisir votre bureau :** une session que le gestionnaire de sessions lance pour vous (après `install --mode headless`) est GNOME, sauf si vous en choisissez un autre : `uvx rdp-kit-server desktop plasma` (ou `sway`, `soul`, `gnome`), et votre prochaine nouvelle session l’utilise ; une session que vous avez déjà garde son bureau jusqu’à ce que vous vous en déconnectiez. Si ce bureau manque ou est trop ancien ici, la commande le dit, avec la commande pour y remédier ; `uvx rdp-kit-server desktop` seul indique celui que vous avez. **KDE Plasma** (KWin 6.8 ou plus récent) a l’image, le clavier et le pointeur, le redimensionnement et plusieurs écrans, le presse-papiers (le texte dans les deux sens ; avec notre application Linux, aussi les fichiers dans les deux sens et les images copiées dans la session), le son, vos lecteurs partagés et la reconnexion à la même session. Avec KDE, le bureau de l’écran principal peut être un peu plus petit que votre fenêtre : jusqu’à 7 pixels plus étroit et 1 pixel moins haut, et ce fin bord reste noir. Sans GPU, KWin dessine en logiciel grâce à `/dev/udmabuf`, et votre compte doit pouvoir l’ouvrir : `ls -l /dev/udmabuf` montre son groupe (souvent `kvm`) ; ajoutez-vous avec `sudo usermod -aG kvm $USER` (le nom de ce groupe), puis déconnectez-vous et reconnectez-vous. **sway** (1.12 ou plus récent) : `uvx rdp-kit-server desktop sway`. Il a l’image, le clavier et le pointeur, le redimensionnement et plusieurs écrans, le presse-papiers (le texte dans les deux sens ; avec notre application Linux, aussi les fichiers dans les deux sens et les images copiées dans la session), le son, vos lecteurs partagés et la reconnexion à la même session. Votre propre ordinateur dessine le pointeur de la souris, comme avec GNOME et KDE : il reste net et suit votre main ; avec un sway plus ancien, il peut faire partie de l’image. D’autres compositeurs basés sur wlroots peuvent aussi marcher, avec un seul écran, mais seul sway est testé. Pas encore : le déverrouillage d’un bureau verrouillé par votre connexion RDP.
- **Votre propre Plasma ou sway :** si vous êtes déjà connecté à KDE Plasma ou sway sur cet ordinateur, le gestionnaire
  de sessions partage ce bureau tel quel : avec ses propres écrans, que votre client met à l’échelle. L’écran de
  l’ordinateur lui-même montre tout ce que vous faites : toute personne devant lui peut le voir et s’en servir. Si ce bureau est verrouillé, la connexion RDP déverrouille Plasma ; avec sway, vous voyez son écran de verrouillage et y tapez votre mot de passe. À la déconnexion, un bureau KDE qui était verrouillé quand vous vous êtes connecté est
  verrouillé de nouveau. Un bureau sway n’est pas verrouillé pour vous : verrouillez-le vous-même avant de vous
  déconnecter si quelqu’un peut se trouver devant l’ordinateur.

