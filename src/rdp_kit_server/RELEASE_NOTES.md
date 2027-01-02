# rdp-kit-server release notes

Each release tag (yyyymmdd.N) needs its own section here, `## <tag>`: release.yml publishes
only a tag that has one, and that section becomes the GitHub release. A bullet that changes
something for an existing install carries a short sentence for it, `<!-- on update: <text> -->`
(or `<!-- on update linux: <text> -->`, windows, macos): an update prints it (notes.py), and the
release page doesn't show it.

## 20270102.6

- The same server as 20270102.5, released together with a web page for Soul OS. If you have that one, you don't need to update.
- New to see: Soul OS, our desktop on GNU Hurd, where our shadow server runs too: https://congzhangzh.github.io/freerdp-web/soul-os.html
- Tests: none changed.

## 20270102.5

- The same server as 20270102.4, released together with the whole solution book. If you have that one, you don't need to update.
- New to read: five ways to a desktop that is somewhere else (home, a team, the family, two closed networks, the cloud), step by step: https://congzhangzh.github.io/freerdp-web/manual.html#solutions
- Tests: none changed.

## 20270102.4

- The same server as 20270102.3, released together with the solution book. If you have that one, you don't need to update.
- New to read: how to reach your own computer at home from a laptop or a phone, step by step: https://congzhangzh.github.io/freerdp-web/manual.html#solutions
- Tests: none changed.

## 20270102.3

- The same server as 20270102.2, released together with the repaired manual. If you have that one, you don't need to update.
- The manual's cover shows the release it comes with: https://congzhangzh.github.io/freerdp-web/manual.html
- Tests: none changed.

## 20270102.2

- A login is not cut off any more when the app asks for another picture size than the server has. It could happen on a slow server. <!-- on update linux: New: a login with another picture size is not cut off any more. -->
- Tests: none changed here.
- How to update to this version: `uvx rdp-kit-server update`, or `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20270102.1

- KDE, sway and Soul sessions now answer what became of the screens. Before, the app said that the server was too old when you chose "Make new screens" or "Keep the screens", and "Keep the screens" kept nothing there. <!-- on update linux: New: the app no longer calls this server too old on KDE, sway and Soul. -->
- Known limit: without a wish for the screens, the newest app still decides about their size on these desktops.
- Tests: none changed here; the server's own test has new cases.
- How to update to this version: `uvx rdp-kit-server update`, or `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20270101.7

- You can log in while a container runs a desktop. On Linux, when a container ran GNOME Shell, KWin, sway or Soul with your own user ID, the session manager took it for your desktop, and no login worked until the container stopped. Now it passes over programs in containers. <!-- on update linux: New: you can log in while a container runs a desktop. -->
- Known limit: a container started with `--pid=host` is still taken for the computer itself.
- Tests: none changed here; the session manager's own test has new cases.
- How to update to this version: `uvx rdp-kit-server update`, or `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20270101.6

- The same server as 20270101.5, released together with the repaired manual. If you have that one, you don't need to update.
- In the Japanese and Chinese manual a search finds every port and date now: https://congzhangzh.github.io/freerdp-web/manual.html
- Tests: none changed.

## 20270101.5

- The same server as 20270101.4, released together with the new manual. If you have that one, you don't need to update.
- The manual is one booklet now, in English, 中文, 日本語 and français: https://congzhangzh.github.io/freerdp-web/manual.html
- Tests: none changed.

## 20270101.4

- On Linux a browser on another computer needs one SSH line and nothing to install: the server brings a web gateway, on port 3390 of its own computer. `uvx rdp-kit-server link` prints the line, and a link that fills the web client in and names the server's certificate. It lets in the web client's page only (`--web-origins` names others) and leads to this server only. Every user and program on this computer can reach the login there, as on port 3388. With `--socket` there is none. <!-- on update linux: The web gateway is new and on: a browser on another computer reaches this server with one SSH line (`uvx rdp-kit-server link` prints it). Every user of this computer can reach the login on 127.0.0.1:3390 too. Off: `uvx rdp-kit-server install --disable-web-gateway`. -->
- `hub` and `hub install` run on Windows and on a Mac too (a preview). Nothing is opened in the computer's firewall without `--open-firewall`, and `hub uninstall` closes what it opened. `hub status` and `doctor` say when the firewall keeps the others out. Not tried: Windows 10 and 11, a restart of the whole computer, and on a Mac a device that calls from outside.
- On a Mac, `doctor` says when the firewall keeps the server closed.
- `doctor` no longer warns about pre-start after a plain `install`: with RDP's own UDP off, which is the default, it says so as information, and `install` no longer promises a pre-start then.
- The `--help` of every `hub` word says what it does and has an example.
- Tests changed, none made weaker: `conftest`, `test_hub_service`, `test_quic` and `test_udp` know the new settings, and `test_prestart` expects information where `doctor` warned. The container test checks the gateway too, and the container has one more right for it. Removed: `test_the_hub_itself_is_for_linux_for_now`, because that is no longer true. New: `test_hub_host`, `test_webgateway`.
- How to update to this version: `uvx rdp-kit-server update`, or `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20270101.3

- `hub join` works on Windows and on a Mac too (a preview): you reach that computer by its ID or a name. It calls the hub itself, and no firewall rule is made for it. Not tried: two computers over a real network, Windows 10 and 11, Windows on ARM.
- `hub install` keeps the hub running on Linux, also after a restart; `hub status` shows who is connected, `hub uninstall` takes it away and keeps its key and list unless you say otherwise. A hub that ran in the terminal keeps its IDs. The hub itself needs Linux for now.
- `install --port` keeps the address you chose, and `install --bind` keeps the port. Before, each put the other one back to its default.
- On Linux and Windows `rollback` says which of address, port, UDP and QUIC change, and asks first when more computers could reach the server than now. Without a terminal it stops and changes nothing; `rollback --wider` says yes on purpose. <!-- on update linux: New: rollback asks first when the earlier version could be reached by more computers; in a script it stops and names the switch that says yes. --> <!-- on update windows: New: rollback asks first when the earlier version could be reached by more computers; in a script it stops and names the switch that says yes. -->
- On openSUSE Leap 16.0, Leap 16.1 and Tumbleweed people can connect. Before, the server started there, but nobody could log in.
- On Linux the session manager waits at most 10 seconds for a client's whole first message.
- `status` and the help no longer say that AV1 and AV2 are 8-bit only: they make 10 bits when the app asks for it by name.
- Tests changed, none made weaker: `conftest` keeps the tests away from a real hub; `test_codecs` and `test_safe_update` expect the new sentence about 10 bits. The test on other Linux systems installs fontconfig and a font for the app's window. In the container and on Windows (`test/linux/inside.sh`, `test/windows.ps1`) `rollback` to a more open address must first stop without a yes, then work with the yes; the container's `doctor` line names 10 bits. New: `test_hub_service`, `test_hub_windows`, `test_hub_macos`, `test_narrow`.
- How to update to this version: `uvx rdp-kit-server update`, or `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20270101.2

- On Arch Linux and openSUSE, `install` and `doctor` give the command for missing libraries; before, they named only the libraries.
- README: a table of the systems it was tried on. On openSUSE the server starts, but nobody can connect yet. The app uses QUIC and UDP by itself, and which codecs have 10 bits is said as it is.
- Tests changed: `test_libraries` expects the new names; `test/linux.sh` can take another Debian. New: `test/system-run.sh`, `test_systems`.
- How to update to this version: `uvx rdp-kit-server update`, or `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20270101.1

- With several users on one computer, the app can connect over QUIC from the first connection after a logout: after a login over QUIC it holds a random ticket for the next time. The app needs this version too. A user's very first connection still goes over TCP.
- A test changed: `test/macos.sh`. Its client now has a home folder of its own, because over QUIC the app keeps its tickets there; before, the test took that folder for something the server had left behind.
- How to update to this version: `uvx rdp-kit-server update`, or `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261231.4

- `hub invite web <address>`: a link that lets one browser into your hub, once, within 10 minutes. After it, the web page shows your computers and connects to them through the hub. The hub needs this version, the computers you reach don't.
- Over TCP the server measures your line right; a small piece of data no longer waits about 44 ms.
- With HEVC, the server no longer takes a fast line for a very slow one while there is little to send.
- `status`, `restart`, updates, `rollback` and `uninstall` count clients over QUIC too, and say so when they can't tell.
- New settings reach a user at their next connection.
- On a computer without any desktop, `install` and `link` name what to install.
- How to update to this version: `uvx rdp-kit-server update`, or `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261231.3

- The same server programs as 20261231.2, built again. If you have 20261231.2, you don't need to update.
- How to update to this version: `uvx rdp-kit-server update`, or `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261231.2

- The app can change the codec, its colour and its depth in a running session. If a codec breaks down later, the server goes on with the next one that both can do. It needs the app of this version.
- `install` stops before it changes anything when the computer lacks system libraries the server needs, and gives the one command that installs them. Before, it said that the server had no QUIC, or installed a server that couldn't start.
- On a computer without any desktop, `install` and `link` show the command that lets the server start one for you (`--mode headless`).
- `install --mode headless` beside a server for your own desktop is refused with the command that removes the first one. Before, both were installed for the same port.
- `link` no longer says that no desktop of yours is running while your server is up.
- How to update to this version: `uvx rdp-kit-server update`, or `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261231.1

- The same server programs as 20261230.3, built again with a new web page. If you have 20261230.3, you don't need to update.
- How to update to this version: `uvx rdp-kit-server update`, or `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261230.3

- Logging out of Soul, our own small Linux desktop, ends the session: the app closes, and the session manager doesn't start a new desktop. Before, it looked like a broken line and the app connected again. It needs Soul 20261230.1 or newer; GNOME and KDE Plasma did this already.
- Newer parts inside: dav1d 1.6.0 and zlib 1.4, which repairs security problems of older versions.
- How to update to this version: `uvx rdp-kit-server update`, or `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261230.2

- `rdp-kit-server update` checks the signature of the new version itself: it must be the one of our own release workflow. Wrong, or no way to check it: nothing is changed, and you are told why. It counts from the update after this one.
- The check uses PyPI's and Sigstore's own code, which `uv` gets at the first update (about 14 MB). It asks `tuf-repo-cdn.sigstore.dev` for the trusted keys; where a network blocks that, the message names the command without this check. On RISC-V that code doesn't exist: only the checksum counts there, and `update` says so.
- The server itself has no change.
- How to update to this version: `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261230.1

- Linux: `uvx rdp-kit-server update` gets the newest version, checks it and puts it here; every setting stays. If the new server doesn't answer within 60 seconds, the one you had comes back by itself, also after a power cut. Nothing ever starts it but you. On Windows and Mac it shows the command.
- The checksum of the download is checked against GitHub's and PyPI's. The signature is read, but not verified by us: this program takes PyPI's word that our own release workflow made the file.
- `uninstall` beside a running update stops before it removes the server.
- How to update to this version: `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261229.4

- `rdp-kit-server update --check` says whether there is a newer version. `status` says it too, but only after you looked or turned it on with `update --auto on`. Off by default.
- A server never shows another desktop: when the desktop it is for isn't there, it stops and says so.
- How to update: `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261229.3

- The session hub (a preview for Linux): the two computers talk straight to each other where their networks allow it, over UDP or TCP; else the hub carries everything, sealed, as before. A network without UDP works too. If the hub is behind a router, open its port 3395 for TCP as well as UDP. `hub join --port <n>` uses a port you opened for this computer.
- Windows: `uvx rdp-kit-server@latest install --enable-quic` turns QUIC on, and browsers connect directly, without a gateway. Install prints a ready link. Off by default. `--open-firewall` lets other computers in. The same command is there for the Mac, not tried yet.
- How to update: `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261229.2

- Linux, GNOME: `uvx rdp-kit-server@latest install --free-memory-after 10` gives the memory of a desktop's picture back once nobody was connected for 10 minutes. The desktop and its programs go on, and the next connection gets a new picture. Off by default; `0` turns it off.
- Linux ARM64: this version has no server for it, please stay on 20261229.1.
- How to update: `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261229.1

- Linux: `uvx rdp-kit-server@latest desktop soul` chooses [Soul](https://github.com/congzhangzh/soul-desktop) for your next connection. It starts beside a desktop you already have, and that one keeps running. The command also ends a connection to the other desktop, so the next one shows your choice. Soul itself: `uv tool install soul-desktop`.
- Linux: every desktop of yours has a shadow server of its own, named after it (`freerdp-sesman-shadow-gnome`, `-plasma`, `-sway`, `-soul`). The old name `freerdp-sesman-shadow` is gone. `status` and the check for connected clients before an update look at all of them.
- How to update: `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261228.1

- Linux: the session manager can start [Soul](https://github.com/congzhangzh/soul-desktop), a small desktop written in Python, beside GNOME, KDE Plasma and sway. Install Soul for your user (`~/.local/bin/soul`), then write the word `soul` into `~/.config/freerdp/sesman/desktop`. Without that word nothing changes.
- How to update: `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261227.2

- Linux, with `--enable-quic`: a connection over QUIC can start your desktop, also after a restart or a logout. An app with Transport "QUIC only" gets in at the first try, and so does the web page without a gateway. The desktop starts only after a good login, and nobody gets a new certificate question.
- For that, your own background services (`systemctl --user`) run from the start of the computer and go on after a logout, about 30 MB of memory on GNOME. `uvx rdp-kit-server@latest install --enable-quic=off` turns QUIC off, and this with it. Without `--enable-quic` nothing changes.
- Still over TCP first, so use "Auto": the very first connection to a computer that was just set up, and the first connection after a restart or a logout when a second account uses our server on the same computer, or may use it, or when your home folder is locked until you log in.
- Mac: this version has a server for the Mac. We haven't tried it on a Mac.
- How to update: `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261227.1

- New, a preview for Linux: `rdp-kit-server hub` runs a hub of your own, and `rdp-kit-server hub join` puts this computer into one, so that you reach it by an ID or a name, without a VPN and without router settings here. Everything goes through the hub, over UDP. Tested in containers on one computer only. How: "Reach it by an ID" in the README.
- Linux, without QUIC and UDP: the desktop comes about 3 seconds sooner.
- Known, not new: when no desktop of yours is running, for example after a logout, an app with Transport "QUIC only" can't start a new one, and neither can the web page without a gateway. Connect once with "Auto", the default; after that, QUIC only works again.
- Mac: this version has a server for the Mac. We haven't tried it on a Mac.
- How to update: `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261226.5

- Linux, GNOME without a graphics card: the session manager starts the desktop so that Mesa draws in one thread. A fault in Mesa's drawing threads could crash the whole desktop; other causes are not covered. It counts from your next desktop on: log out once. In our tests the picture was as fast as before or faster.
- Known: programs in that desktop which draw 3D in software may be slower.
- The old way of drawing, without the protection: `LP_NUM_THREADS=8` in a file in `~/.config/environment.d`, then log out once. A value you have set yourself stays.
- Linux: a key no longer types on and on while the line hangs, now over TCP behind the session manager too. It stops after about half a second: one letter, or a few. Known: through an SSH tunnel and the web page's gateway it can still happen.
- Known: on a very slow line, 500 kbit a second, without a modern video codec, a key can still type on and on after a hang, as before; and a key you go on holding through a short hang can stay up afterwards: press it again. With AV1 neither happened in our test.
- Known, not new: when no desktop of yours is running, for example after a logout, an app with Transport "QUIC only" can't start a new one, and neither can the web page without a gateway. Connect once with "Auto", the default; after that, QUIC only works again.
- How to update: `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261226.4

- Linux: a key no longer types on by itself while the line hangs, when the app connects over QUIC straight to this computer. When the server hears nothing for about 0.3 seconds, it lets the key go; if you still hold it when the line is back, it goes on. Tested with GNOME.
- Known: through an SSH tunnel, through the web page's gateway, and over TCP when the session manager starts your desktop, a key can still type on. With Backspace that deletes text. We are working on it.
- Known, not new: when no desktop of yours is running, for example after a logout, an app with Transport "QUIC only" can't start a new one, and neither can the web page without a gateway. Connect once with "Auto", the default; after that, QUIC only works again.
- Tests changed, only more cases: `TestShadowAutodetect`.
- Mac: this version has a server for the Mac. We haven't tried it on a Mac.
- How to update: `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261226.3

- Linux, GNOME: the server no longer crashes when the desktop closes the connection just while you type or click. Before, since 20261224.2, the app then connected again by itself, after a logout too, and stood in a new desktop.
  <!-- on update linux: On GNOME a logout now stays a logout, also when you type at that moment. The server restarts once; clients connected now reconnect. -->
- Linux, GNOME without a screen of its own: after you click "stop sharing" in the top bar, the connected apps close within about 4 seconds and stay closed. Before, they connected again by themselves.
- Not yet on a computer with its own screen: there the apps still connect again by themselves after the click. To really stop the sharing, stop the server: `sudo systemctl stop freerdp-shadow-sesman`; `start` brings it back, and so does a restart of the computer.
- The server stays on: somebody who connects again, with the password, gets in as always, with Transport "Auto", the default. QUIC only can't start the sharing again after a click.
- As your own service (`--mode user-unit`): the click still ends the server until you start it again, and the connected apps now close too.
- Known: we haven't tried the Windows, Mac, iPhone and Android apps with this. After you click, look whether the session there has really closed.
- Known, not new: on GNOME, if the line hangs for some seconds just while you press a key, the desktop goes on typing that key by itself. With Backspace that deletes text. We are working on it.
- Known, not new: when no desktop of yours is running, for example after a logout, an app with Transport "QUIC only" can't start a new one, and neither can the web page without a gateway. Connect once with "Auto", the default; after that, QUIC only works again.
- Tests changed, only more cases: `TestShadowMutterInput`.
- Mac: this version has a server for the Mac. We haven't tried it on a Mac.
- How to update: `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261226.2

- Linux: a login right after a logout, from another device for example, now waits a few seconds until the old desktop has closed and then opens a new one. Before, it could be refused for a while, or land in the desktop that was just closing.
- Known: a desktop that needs more than 5 seconds to close takes logins again until it's gone. If you come in just then, the session ends when it closes. Log in once more.
- Known, not new: when no desktop of yours is running, for example after a logout, an app with Transport "QUIC only" can't start a new one. Connect once with "Auto", the default; after that, QUIC only works again.
- Known, not new: the same for the web page without a gateway. Connect once with the app, or through a gateway.
- Known, not new: on GNOME, if the line hangs for some seconds just while you press a key, the desktop goes on typing that key by itself, about 150 to 220 times in 5 seconds in our test. With Backspace that deletes text. We are working on it.
- Known, not new, since 20261224.2: on GNOME, if the desktop closes the connection just while you type or click, the server can crash, and the app connects again by itself. This can happen at a logout too: then the app stands in a new desktop. So don't type while you log out, and look whether the app has really closed. The repair is next on our list.
- Tests changed, both only got more cases: `TestShadowSessionEndBus` and `TestShadowSesmanQuic`.
- Tests changed: `tests/test_bundle_server.py`, two tests. Before, any missing file except the Mac's stopped this package; now only a missing Linux x86_64 file does. A system whose file is missing keeps the version before.
- Mac: this version has a server for the Mac. We haven't tried it on a Mac.
- How to update: `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261225.8

- Linux: over QUIC the server now waits until the app or the web page has read why the session ended, for a second at most after a logout. Before, the web page could miss a logout and open a new desktop of yours by itself.
  <!-- on update linux: After you log out, the web page now stays logged out too, with today's web page. The server restarts once; clients connected now reconnect. -->
- If you run your own copy of the web page, update it too: the old page can still miss a logout.
- Known: if you log in from another device or app right after a logout, wait a few seconds first; right away it can fail for a while. We are working on it.
- Known: we haven't tried the logout with the Windows, Mac, iPhone and Android apps. After you log out there, look whether the session has really closed. On a bad connection the message can still get lost on its way, in the web page and in the apps; if a desktop comes back, choose Disconnect.
- Mac: this version has a server for the Mac. We haven't tried it on a Mac.
- Known, Linux, GNOME: when your login starts a new desktop, the mouse can still do nothing for that whole session, in our tests in about 1 of 10, and what you type in its first seconds can get lost. We are working on it.
- How to update: `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261225.6

- Linux, GNOME and KDE Plasma: after you log out, the Linux app closes and stays closed. Before, it could connect again by itself, without asking for your password, and open a new desktop.
  <!-- on update linux: After you log out of GNOME or KDE Plasma, the Linux app now stays closed; before, it could open a new desktop by itself, without a password. In the web page, don't log out yet; use its Disconnect button. The server restarts once; clients connected now reconnect. -->
- In the web page, logging out isn't safe yet: it can miss the logout and open a new desktop of yours by itself within seconds, without asking for your password. That isn't new, and this version doesn't repair it yet. Until then don't log out there: use the page's own Disconnect button, which forgets your password, and log out with the Linux app. If you did log out there, stay at your screen: if a desktop comes back, choose Disconnect; if the page says that the session has ended, close its tab.
- Known: we haven't tried the new logout with the Windows, Mac, iPhone and Android apps. After you log out there, look whether the session has really closed. The Linux app can come back too if it hangs, is still logging in, or loses its connection just when you log out.
- Known, Linux, GNOME: when your login starts a new desktop, the mouse can do nothing for that whole session, in our tests in about 1 of 10. We know the cause and are working on the repair.
- Known, Linux, GNOME: what you type in the first seconds after your login started a new desktop can get lost; GNOME is still starting then, so wait until its overview has closed. If your typing does nothing after that, click into the window once, then type again.
- Known, Linux: if GNOME is very busy, a mouse click can get lost now and then. Click again.
- Linux and Windows only: GitHub had no Mac free when this version was built. On a Mac you keep getting the version before.
- How to update: `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.

## 20261225.5

- Linux, KDE Plasma: if your desktop is locked, logging in over RDP with your account's password unlocks it; it is locked again when you disconnect.
  <!-- on update linux: KDE Plasma unlocks with the RDP login, and its black picture and wrong clicks after a scale change are repaired. A locked desktop stays locked when the app reconnects. On GNOME the mouse pointer is there again after a reconnect. With the session manager, a server that fails at its start no longer leaves the app waiting for two minutes. The server restarts once; clients connected now reconnect. -->
- Linux, GNOME and KDE Plasma: if you lock the desktop in the session and the line breaks, it stays locked when the app reconnects by itself.
- Linux, GNOME: no more standstill when you lock the desktop, leave and come back at once.
- Linux, GNOME: the mouse pointer is there again after a reconnect. Since 20261224.2 it was often invisible.
- Linux: installing over SSH finds the desktop on that computer: GNOME first, then KDE Plasma, then sway.
- Linux, KDE Plasma: the picture no longer stays black after you log in when KDE had switched its screens off.
- Linux, KDE Plasma: clicks land right after you change the scale of a screen.
- Linux, KDE Plasma: mouse and keyboard go KWin's newer way (libei).
- Linux, session manager: when a user's server fails at its start, the app hears of it within seconds instead of waiting up to 120 seconds. The reason is in the server computer's journal. After failed starts the next one for that user waits 1 to 10 seconds.
- The server's certificate and key are always made together. If they don't belong together, or one of them is missing, no app could connect securely; now the server doesn't start and says what to do. `uvx rdp-kit-server doctor` says it too, and the installer and `restart` stop before they change anything. Tested on Linux.
- Known, Linux: a locked desktop can still open by itself in the web page; a line that falls silent without breaking is tested only with the Linux app over TCP. When you walk away, close the connection.
- Known, Linux, GNOME: if the line breaks while a key or a mouse button is held down, the mouse pointer can be invisible after the reconnect. Move the mouse over something where it looks different, and it comes back.
- Known, Linux: if GNOME is very busy, a mouse click can get lost now and then. Click again.
- Known, Linux, GNOME: when your login starts a new desktop, the mouse can do nothing for that whole session; picture and keyboard work. In our tests this happened in about 1 of 10 new desktops, and connecting again didn't help. A desktop that is already running isn't affected. We know the cause; the repair comes next.
- How to update: `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version before it back.
- Linux and Windows only: GitHub had no Mac free when this version was built. On a Mac you keep getting the version before.

## 20261224.3

- **Linux, QUIC: please update.** A repair for servers installed with `--enable-quic`; update those first that other computers can reach.
  <!-- on update linux: A repair for QUIC. The server restarts once; clients connected now reconnect. -->
- Linux, GNOME: a small block in the top left corner of the picture no longer turns magenta when AV1 is encoded without
  a graphics card.
- Linux, GNOME: after you connect or after a lost connection, the mouse pointer no longer jumps to the top left corner, which
  could open GNOME's overview and keep your typing from your program.
- Known, Linux, GNOME: if you lock the desktop in the session and the line breaks, the app reconnects by itself and the desktop is open
  again. When you walk away, close the connection or lock your own computer too. The repair is being built.
- How to update: `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version
  before it back.
- If you haven't installed 20261224.2 and 20261224.1 yet: this version brings their repairs too.
- Linux and Windows only: GitHub had no Mac free when this version was built. On a Mac you keep getting the version before.

## 20261224.2

- **Linux, folders shared from the app: deleting no longer takes files it shouldn't.** `rmdir` on a shared folder that isn't empty is
  refused, as on an ordinary disk; before, it deleted what was in it, on the person's own computer. **Update the app too:** the
  repair for links to other folders is there.
- **Linux, GNOME: a key or mouse button no longer stays pressed after you let go of it.** It could happen in everyday use, and only
  a restart of the server freed it. In the last test nothing stayed pressed in 24 of 24 tries, and no ordinary click or letter was
  lost. Tested on GNOME only.
  <!-- on update linux: A key or mouse button no longer stays pressed on GNOME. The server restarts once; clients connected now reconnect. -->
- New: when another device connects to the same desktop, a key or mouse button that is being held at that moment is let go, a drag
  too. Press it again.
- Known, Linux, GNOME: in some connections, 2 of 20 in our last test, a small block in the top left corner of the picture turns magenta
  and can stay for the whole connection. Connect again: most connections don't have it. Earlier versions do it too.
- How to update: `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version
  before it back.
- If you haven't installed 20261224.1 yet: this version brings its security repairs too.
- Linux and Windows only: GitHub had no Mac free when this version was built. On a Mac you keep getting the version before.

## 20261224.1

- **Security: please update the server, and our app too.** The server of rdp-release-kit 20261224.1 (FreeRDP 20261224.1) takes over
  safety repairs from the FreeRDP project, on Linux (KDE too) and Windows. Most concern the part of the
  connection before the login. They are a precaution: we know of nobody who used such a fault, and some can't be reached in a
  server as this package installs it. A server installed with this package listens only on
  the computer itself, unless you chose another address with `--bind`: then update first.
  <!-- on update: Security repairs. The server restarts once to take the new version; clients connected now reconnect. Update the app too. -->
- **Windows: no copying of files for now.** This package runs the server as a Windows service, and there copying files is
  switched off in both directions, for safety. Until now files could be copied from the Windows desktop to our Linux app. It
  comes back in a later release.
  <!-- on update windows: Copying files is switched off for now, in both directions, for safety; text can be copied both ways. -->
- Windows: text you copy on your computer now reaches the Windows desktop; since 20261110.1 it didn't. When you reconnect, the
  connection stays; it could drop once and come back by itself after 1 to 5 s. With an unusually long path of the temp folder,
  the server could delete a file there; repaired.
- Linux: an update keeps the way the server was installed. On KDE Plasma or sway with the session manager, and on GNOME with the
  desktop's own server, `install` said "already installed" and asked you to uninstall first, which lost your settings.
- **Known, Linux, folders shared from the app: files can be lost.** `rmdir` in the session on a shared folder that isn't empty
  deletes what is in it, on the person's own computer, instead of refusing. Git does this by itself, for example at a
  `git checkout`. `rm -r` also follows a link to another folder and deletes the files there, even outside the shared folder.
  Earlier releases do both as well. Until the next release, don't use Git or `rmdir` inside a shared folder, and don't delete
  folders there that contain links.
- Known, GNOME: rarely, a key or mouse button can stay pressed on the desktop after you let go of it, and connecting again doesn't
  help. `uvx rdp-kit-server restart` frees it. A repair is being tested for the next release.
- How to update: `uvx rdp-kit-server@latest install`. It keeps your settings, and `uvx rdp-kit-server rollback` brings the version
  before it back on Linux and Windows. Linux and Windows only: GitHub had no Mac free when this version was built. On a Mac you
  keep getting the version before.

## 20261223.2

- The server of rdp-release-kit 20261223.2 (FreeRDP 20261223.2). Please update if you use KDE Plasma: when nothing moved on
  the desktop, a connection could show a black picture, or one of two monitors was black, until something on the screen
  changed. Now the picture is there as soon as you connect. On other desktops and on Windows the server works as in
  20261223.1.
  <!-- on update: The server restarts once to take the new version; clients connected now reconnect. -->
- Linux and Windows only: GitHub had no Mac free when this version was built. On a Mac you keep getting 20261223.1, which has
  nothing less for a Mac.
- Known, KDE Plasma, sharing your own session: clicks can land beside the pointer after you change a monitor's scale. Restart
  the server after the change; the repair comes later.

## 20261223.1

- The server of rdp-release-kit 20261223.1 (FreeRDP 20261223.1). Please update if you share USB devices: when a connection
  broke and the app came back, a shared USB stick could be plugged in on the server while the old session still had it, and
  Linux could carry on with the old disk over the new connection. Now a device belongs to one session at a time; after a
  break it comes back once the old session has let it go. Two computers connected at once, each with a stick of the same
  model: the second one is refused after 60 s, because the server can't tell them apart.
  <!-- on update: The server restarts once to take the new version; clients connected now reconnect. Update the app too. -->
- When the server or its session manager ends, the picture is back after 1 to 10 seconds in the app and 7 to 18 seconds in a
  browser, where the app needed about 40, and a connection over QUIC goes on when the app's address changes.
- Linux: `install --enable-quic` is enough for a browser to be the first to connect. It turns UDP on with it (unless you
  chose `--disable-udp`) and ends with the ready link; if you have no desktop running, it says so. An update alone changes
  no setting: if you already use QUIC from an earlier release, run `install --enable-udp` once, so that the first connection
  after a server start uses QUIC too.
- Linux: an update or a restart no longer leaves browsers without a server for ten seconds, and the server starts again even
  if the update is interrupted. Uninstalling removes its last folder.
- Linux: the installer said that a plain install lets you connect before anyone logs in. That needs `install --mode
  headless`; it now says so.

## 20261222.1

- The server of rdp-release-kit 20261222.1 (FreeRDP 20261222.1): QUIC comes back after the session manager restarts. Until
  now, when only the session manager restarted, every client used TCP until the desktop's own server ended too.
  <!-- on update: The server restarts once to take the new version; clients connected now reconnect. -->
- Web clients are told of QUIC only while the server serves it.

## 20261218.2

- The server of rdp-release-kit 20261218.2 (FreeRDP 20261218.4): a large picture copied on the server no longer hangs the
  session: it is offered to the app and sent only when you paste it, in pieces that leave room for the picture of the desktop
  and your keys. A newer copy ends a large picture still on its way, so it arrives in 2 to 4 s on a slow link instead of
  waiting for minutes (with the app of this release too; an older app gets the picture first, as before). The session
  manager writes in its log why a connection ended. Update the app together with the server: with an older app on a slow
  link, a large copied picture may not arrive. <!-- on update: The server restarts once to take the new version; clients connected now reconnect. -->
- On a Mac, an update waits for the old server to end (15 s at most) instead of stopping with "something else listens on
  port".

## 20261217.1

- The server of rdp-release-kit 20261217.1 (FreeRDP 20261217.1): on GNOME with virtual screens, a connection can ask what
  happens to the session's screens (auto, make new ones, or keep the server's), and the server answers what it did; the
  screens belong to the device that made them, so a phone that joins no longer makes your desktop the phone's size or
  moves your windows; once the first device has left, or has been silent for 10 s, the next one may make its own; a
  view-only connection never changes them. <!-- on update: The server restarts once to take the new version; clients connected now reconnect. -->
- status, update and restart count the clients connected over QUIC too (Linux, your own user), so a restart no longer
  thinks that nobody is connected.

## 20261216.1

- The server of rdp-release-kit 20261216.1 (FreeRDP 20261216.1): changing the screen size during a session with the
  default 10-bit HEVC no longer leaves a white picture; a session's HEVC encoder ends with the session, and its freed
  memory goes back to the system; a stop request ends the server cleanly within 3 s, and two clients leaving at once no
  longer abort it; input comes back after GNOME closes its input connection; on a slow link the first detailed picture
  no longer goes out too big (not yet tried on a real slow link); a codec the server can't send ends the session once,
  with the reason. <!-- on update: The server restarts once to take the new version; clients connected now reconnect. -->

## 20261213.2

- The server of rdp-release-kit 20261213.2 (FreeRDP 20261213.3): on a slow link the picture's quality follows the
  link within the chosen form, a still screen is sharpened afterwards, and sound takes a lower rate below 1 Mbit/s, so
  a small change shows in about 2 s instead of half a minute and the picture no longer freezes; a fast local link
  keeps its full quality. When a client's decoder falls back mid-stream or asks for a refresh, the next picture is a
  full key picture, so the screen comes back instead of staying black. The end of a QUIC session now closes its
  connection, and a write no longer erases a read's retry, so a client is not left waiting on a session that is gone.
  The X11 desktop takes the horizontal wheel. <!-- on update: The server restarts once to take the new version; clients connected now reconnect. -->

## 20261213.1

- The server of rdp-release-kit 20261213.1 (FreeRDP 20261213.1): a client may ask for one transport of four (Auto,
  QUIC only, TCP + UDP, TCP only); a named one is kept, or the connection is refused with the reason, never changed in
  silence, and the log names what was asked and what the connection got. A USB device the client may not open is
  named in plain words, with how to give access. <!-- on update: The server restarts once to take the new version; clients connected now reconnect. -->

## 20261212.4

- The server of rdp-release-kit 20261212.4 (FreeRDP 20261212.7): on a slow link the graphics are paced in bytes and
  sent after sound and the acknowledgements, so sound stays steady and the picture's delay shrinks; your windows keep
  their monitors when you connect again, and a client that stays connected has its own screens followed (unplug one,
  plug one back); the TLS key is readable by you only (0600, in a 0700 folder); a never-seen certificate is called
  new and a changed one changed. <!-- on update: The server restarts once to take the new version; clients connected now reconnect. -->
- `rdp-kit-server doctor` says "QUIC from the first connect" only for a user on the pre-start list, and otherwise that
  the first connection after a start may be TCP.

## 20261212.3

- The server of rdp-release-kit 20261212.3 (FreeRDP 20261212.4): the session manager starts the shadow server of each
  user on its pre-start list who has a desktop running, so the first connect finds QUIC ready; a QUIC server other than
  the trusted one sends the client to TCP, with a notice; another user's client is sent to TCP before any password.
- `install` puts the user who installs on the pre-start list (/etc/freerdp/sesman/prestart; `--disable-prestart`
  opts out), `uninstall` takes only that line away, and `doctor` shows who is on it.
  <!-- on update linux: you are on the session manager's pre-start list now: QUIC is ready at your first connect after a boot. -->

## 20261212.1

- The server of rdp-release-kit 20261212.2 (FreeRDP 20261212.3): the microphone travels as Opus (24 kbit/s) instead
  of raw PCM (768 kbit/s), which held up QUIC on a slow uplink until the picture froze; the audio-input channel names
  the client's format by its index, as [MS-RDPEAI] says; the stats socket names each channel's bytes and QUIC's
  unacknowledged bytes. <!-- on update: the server now takes the microphone as Opus: a slow uplink no longer stalls QUIC. -->

## 20261207.3

- The server of rdp-release-kit 20261207.1 (FreeRDP 20261207.1), as in 20261207.2: this release changes only
  rdp-kit-server itself.
- New, Linux: `rdp-kit-server link` prints what a FreeRDP Web page on another computer needs to reach this server,
  each under its own title: the WebTransport address, the WebTransport certificates' SHA-256s (the server keeps a
  year of 13-day certificates, as browsers allow at most 14 days), the RDP server certificate's SHA-256 (TLS), and
  the ready link that sets the host up in the page (FreeRDP Web 20261207.1 or newer). With the certificate's
  SHA-256 the page refuses any other certificate, even on the first connection. Read-only; nothing in it is secret,
  but it names the server's address. `--user` sets the user name the page fills in.

## 20261207.2

- The server of rdp-release-kit 20261207.1 (FreeRDP 20261207.1), as in 20261207.1: this release changes only
  rdp-kit-server itself.
- Linux, Fedora (and other systems with SELinux enforcing), `--enable-usb`: a USB stick from the client now opens
  without the admin password there too. A small SELinux policy module (`rdp_kit_server_usb`) gives the USB owner
  records their own type and lets polkit read them, and nothing more. `--disable-usb` and uninstall remove it, and
  `doctor` checks it.
  <!-- on update linux: with --enable-usb on Fedora (SELinux), a client's USB stick now opens without the admin password; the update adds a small SELinux module. -->
- Linux, `--enable-usb`: updating no longer stops with "Permission denied" on `/etc/polkit-1/rules.d` (Debian and
  Fedora keep that folder for root and polkitd; Python 3.13 raised the error). `doctor` run as a user no longer calls
  the polkit rule gone when it only cannot see it; it says root's `doctor` checks it.
- Running as administrator, rdp-kit-server no longer leaves root-owned Python cache files in your own tool folder.

## 20261207.1

- The server of rdp-release-kit 20261207.1 (FreeRDP 20261207.1).
- Linux, `--enable-usb`: a USB stick from the client opens without the admin password for the user who attached it,
  and only for that user. The session manager records which user each client USB port belongs to, and a polkit rule
  (`/etc/polkit-1/rules.d/49-rdp-kit-server-usb.rules`) lets that user mount, eject and power off that stick; other
  users and the computer's own disks still ask. `--disable-usb` and uninstall remove the rule. When the password
  would still be asked (the rule is missing, or the system asks anyway), the client's statistics show one notice
  under USB, with the command that fixes it when the rule is missing. `doctor` checks the rule.
  On Fedora with SELinux enforcing, the stick still asks for the password; a policy module comes later.
  <!-- on update linux: with --enable-usb, a client's USB stick now opens without the admin password for the user who attached it; run install again to add the polkit rule. -->
- The client's channels send every queued message each time the client wakes (it was one), so a fast channel such as
  a microphone no longer holds up the USB device channel.

## 20261206.6

- The server of rdp-release-kit 20261206.6 (FreeRDP 20261206.6).
- A minus switch now always turns a thing off. Before, -microphone, -sound, -printer, -smartcard, -ssh-agent and others
  turned it ON (-ssh-agent forwarded your SSH agent). If you used one to turn something off, it was on; update. -gfx now
  turns the graphics pipeline off too, and a minus with a value (-usb:id:…, -drive:…) is refused with the reason.
  <!-- on update all: a minus switch in the client (-microphone, -sound, -ssh-agent, -gfx…) now really turns it off; before, it turned it on. -->
- A server with two bind addresses and QUIC on one port starts (before, it stopped with "Failed to start server").
- The client's statistics list every codec's hardware and software round, and why one is missing ("no GPU render node"
  on a computer without a GPU).
- Linux: the camera's install restarts WirePlumber only for people who sign in, never the login screen's.
- Linux: WebTransport's address. UDP doesn't cross an SSH tunnel, so the web page uses WebTransport only at an
  address the server names. The kit names the first `--bind` address other computers reach (a mesh or LAN address)
  by itself; `--web-host <name>` names another (a NAT or a port forward), kept by an update, and `--web-host auto` goes
  back. With only 127.0.0.1 the page stays on the gateway, with no wait. `doctor` says the address.
  <!-- on update linux: WebTransport now names a --bind address other computers reach to the web page; --web-host names another. -->
- Linux, the session manager: a full uninstall also removes what each user's server made in their home, the
  WebTransport certificates (`~/.config/freerdp/shadow/webtransport`, recognised by its `hashes.json`), the server's
  own certificate and its encoders' floor, and says each path it removed or kept. Only those files, never through a link; anything else of
  theirs stays, and a folder goes only when empty. An update keeps them, so the pages' saved hashes keep working.

## 20261206.5

- The server of rdp-release-kit 20261206.5 (FreeRDP 20261206.5).
- Linux: a server that crashes no longer holds the sign-in for 30 seconds: its clients are told at once and the next
  connect starts a fresh server.
  <!-- on update linux: a crashed server no longer holds the sign-in for 30 seconds. -->
- Linux: the session manager attaches the clients' USB devices for the servers, so a user added to freerdp-usb needs
  no new sign-in; a USB 3 device (a stick on a USB 3 port) now appears; a device the session does not show comes with
  a note on the client's screen saying why.
  <!-- on update linux: USB 3 sticks now appear, and a user new in freerdp-usb needs no new sign-in. -->
- A client that stops reading (a sleeping laptop, a dead link) is disconnected after 20 seconds with a line saying so,
  and no longer slows every other client; an idle or minimized client is never dropped.
- Linux: GNOME Camera finds the client's camera. Before, a look at the camera while no client sent one left it with
  no formats until PipeWire restarted ("No Camera Found"); the camera's WirePlumber rule now makes PipeWire ask
  again each time. The update restarts each signed-in user's WirePlumber once (sound pauses about a second) so apps
  see the camera at once; if it can't, it prints the command to run.
  <!-- on update linux: GNOME Camera now finds the client's camera; WirePlumber was restarted once for that. -->
- Linux: the web client connects over QUIC too, as WebTransport, on QUIC's UDP port, with no gateway in between. It
  comes with `--enable-quic` (no switch of its own), for the web client's page; `--web-origins` names other pages.
  Connect once through the gateway: the server tells the page its port and certificates (a year of them, renewed by
  the server itself), and the next connects use WebTransport by themselves. Only https pages, or one on the server's
  own computer (http://localhost), can use it: a browser's rule. `doctor` says the pages and until when the
  certificates last. A server older than this release has no WebTransport: QUIC works as before.
  <!-- on update linux: with QUIC on, the web client can now connect over WebTransport on the same UDP port; connect once through the gateway, then it goes by itself. -->

## 20261206.4

- The server of rdp-release-kit 20261206.4 (FreeRDP 20261206.4).
- Linux: a USB device the host refuses (or can't attach) no longer stops the server. Before, a client that redirected
  such a device (for example a USB stick, when the session server lacked the freerdp-usb group) made the server stop on
  an internal check; the client showed a frozen picture for 30 s, reconnected and stopped it again. Now the refused
  device goes away and the session goes on.
  <!-- on update linux: a refused USB device no longer stops the server; the session goes on without that device. -->

## 20261206.3

- The server of rdp-release-kit 20261206.3 (FreeRDP 20261206.3).
- Windows: AV1 is encoded on an NVIDIA RTX GPU through Direct3D 12 Video Encode, first in the AV1 encoder list. Before,
  the GPU refused it ("Invalid argument") and Media Foundation took AV1; the kit's FFmpeg now asks for the features the
  driver requires and writes the headers to match what it encodes. The AV1 quality setting (CQP) now reaches that encoder.
  <!-- on update windows: on an NVIDIA RTX GPU, AV1 is now encoded through Direct3D 12 (Media Foundation stays the next choice). -->

## 20261206.2

- The server of rdp-release-kit 20261206.2 (FreeRDP 20261206.2).
- Windows: the server tries every GPU for each video form, the high-performance one first, and `/codec-list` says
  which GPU takes each form and why the others pass. HEVC 4:4:4 is encoded on the GPU through Media Foundation too
  where the GPU takes it (NVIDIA), and AV1's GPU encoders (Direct3D 12, Media Foundation) are in the list: on a GPU
  whose Direct3D 12 refuses AV1, Media Foundation encodes it.
  <!-- on update windows: the server now picks the best GPU for each video form and says why; on NVIDIA, AV1 and HEVC 4:4:4 are encoded on the GPU through Media Foundation where Direct3D 12 can't. -->
- AV2 10-bit, 4:2:0 and 4:4:4: a client that asks for it with `/gfx:AV2:<chroma>:10` gets it, and the server sends
  10-bit AV2 to every client that decodes it when it is set to (`/codec:av2:bit-depth:10`), as for AV1. AV2 is
  software only (no GPU encodes it).

## 20261206.1

- The server of rdp-release-kit 20261206.1 (FreeRDP 20261205.10).
- A codec form a client names is sent as named or refused, never lowered: when a client asks for a form with `/gfx`
  (say HEVC 4:4:4, or 10-bit) that this server can't send or is set not to, the server refuses the session and its log
  says why ("the client named HEVC 4:4:4, this server can't send 4:4:4"); the kit's clients then say which form was
  refused and end with exit code 162, instead of running on a lower form without a word. A client that names no form
  is not affected.
  <!-- on update: a client that names a codec form this server can't send (with /gfx) is now refused with the reason, instead of getting a lower form. -->
- Camera in PipeWire apps, Linux: PipeWire looks at "FreeRDP Camera" only once, when it first sees it. If WirePlumber
  started while the camera was not ready yet (for example, the desktop session restarted a moment before the server),
  apps such as GNOME Snapshot showed no camera until WirePlumber restarted. An install or update now asks each running
  PipeWire. If one missed the camera, the install has the system announce the device again, so PipeWire looks again
  and finds the camera. WirePlumber is not restarted, so no sound stops, and a camera an app is already using is left
  alone. `doctor` names this state and gives the two commands that fix it by hand.
  <!-- on update linux: if PipeWire apps showed no "FreeRDP Camera" while the camera was on, this update makes them show it, with no WirePlumber restart. -->

## 20261205.7

- The server of rdp-release-kit 20261205.7 (FreeRDP 20261205.8).
- Camera over a long link: the server keeps enough frame requests in flight for the link's round trip and the camera's
  frame rate, so a camera from far away no longer crawls (a 236 ms link: from about 6 to about 15 frames a second).
- Camera after a reconnect: when your client reconnects while the old session still holds the camera, the new session
  gets it as soon as the old one lets go, or after 10 seconds when the old one sends no picture.
  <!-- on update: a camera that stayed with a dead session after a reconnect now comes back by itself. -->
- AV1 10-bit, 4:2:0 and 4:4:4, between this server and the kit's clients: a client asks for it with `/gfx:AV1:i420:10`
  or `/gfx:AV1:i444:10`; the server stays on 8-bit unless a client asks. Older clients are not affected.
- One port for all, Linux: with `--enable-quic` the server takes RDP over QUIC on the UDP of its TCP port (3388), beside
  RDP's own UDP, so forwarding TCP and UDP of that one port is enough. The server tells the two apart by each sender's
  first datagram. The kit's clients' "Use QUIC" now tries the connection's own port. UDP 3387, QUIC's port until now,
  is no longer used. Update the server first, then the clients: an older client's QUIC finds nothing on 3387 and
  connects over TCP, and a new client against an older server waits about 5 s, then connects over TCP.
  `--enable-quic=<port>` still puts QUIC on a port of its own. `doctor` says "the one port with TCP".
  <!-- on update linux: QUIC moves from UDP 3387 to the one port, the UDP of your TCP port (3388): forward TCP and UDP of that port, and update your clients; 3387 is no longer used. -->

## 20261205.5

- The server of rdp-release-kit 20261205.5 (FreeRDP 20261205.4). Linux with GNOME: clicks no longer stop working during a
  session. When the server asked GNOME for a whole new picture while a mouse button was down, GNOME 51 swapped the
  server's pointer and kept that button pressed, and then ignored every later click until the server restarted. The
  server now waits for the button to come up first.
  <!-- on update linux: clicks no longer stop working on GNOME during a session; if they had, this update fixes it. -->
- Windows client over QUIC (the clients of kit 20261205.5): the connection no longer ends about half an hour in.
  The client's clock ran backward once every 30.7 minutes of the computer's uptime, and the QUIC library stopped the
  client when it saw time go back.
- Camera after an update, Linux with a systemd user unit: an update now turns the camera's system part back on by
  itself when you had turned the camera on (it asks for your password once, as `install --enable-camera` does). The
  last release asked you to run `install --enable-camera` once after the update; you no longer need to. The same
  release again changes nothing.
  <!-- on update linux: with a systemd user unit and the camera on, this update turns the camera's system part on again by itself (one sudo). -->
- Camera: the README now says that an app which starts by itself when you sign in may open the camera before it is
  ready and show no picture; close it and open it again. Browsers find the camera by themselves.

## 20261205.3

- The server of rdp-release-kit 20261205.3 (FreeRDP 20261205.2). Windows: H.264 and AV1 are encoded on the graphics
  card first (Media Foundation's hardware H.264; AV1 through D3D12), each checked once against a software reference.
- Linux: H.264 4:2:0 from the graphics card through VA-API, so Windows' own Remote Desktop and Windows App, which take
  H.264 but not AV1, get video from a Linux server with such a card. Without one the server offers no H.264, as before,
  and `doctor` now says why and what to do (install libva, join the render group, no graphics card on a virtual
  machine, a card without an H.264 encoder); it says the same for HEVC. `--enable-h264` and `--disable-h264` now
  matter on Linux when the card can encode H.264.
  <!-- on update linux: H.264 now comes from the graphics card where VA-API can encode it; run doctor to see whether this computer can, and why not. -->
- Camera after a restart, now on: with `--enable-camera`, "FreeRDP Camera" is a camera from the moment it appears, so
  PipeWire apps that start before the server (after a restart, at sign-in) see it too. An update turns it on by itself
  with the session manager; with a systemd user unit, run `install --enable-camera` once (`doctor` says so).
  <!-- on update linux: the RDP camera is now a camera from the start, also after a restart; if this server runs as a systemd user unit, run install --enable-camera once. -->

## 20261205.2

- The server of rdp-release-kit 20261205.2 (FreeRDP 20261205.1). Linux: with AV1 and AV2 the server now tells the
  viewer which parts of the screen changed, instead of the whole screen every frame, so the viewer redraws less and a
  typed letter shows sooner while a video plays.
- Camera on Linux: apps that use PipeWire (GNOME Snapshot, browsers through the camera portal) now see
  "FreeRDP Camera" in an RDP session. Before, an RDP session has no seat, so WirePlumber never looked for cameras and
  the server never got a reader. `--enable-camera` now writes a WirePlumber setting for it, and `doctor` says when
  PipeWire apps can't see the camera and why.
  <!-- on update linux: the RDP camera now shows in PipeWire apps; sign out and in once (or run: systemctl --user restart wireplumber) so WirePlumber reads its new setting. -->
- Camera after a restart (prepared, not on yet): the camera device can be made a camera from the moment it appears,
  so apps that start before the server see it too. It turns on with a later kit whose server takes such a device;
  until then `doctor` says which kit brings it.
- H.264 stays 4:2:0 by default on every system, Linux included (`--enable-h264=444` still turns 4:4:4 on). Nothing
  changes today: the Linux server has no H.264 encoder yet.

## 20261205.1

- The server of rdp-release-kit 20261205.1 (FreeRDP 20261204.4). The first connection no longer waits: when the session
  manager has no session to answer a fast (QUIC) connection yet, it refuses it at once, so the viewer goes on over TCP
  in about 0.06 s instead of 5 to 20 s.
- Stuck mouse buttons fixed on GNOME: the server lets go of every pressed button when the viewer leaves and before the
  desktop changes its monitors, so a click no longer stays down after the viewer sends its screen layout.
- Windows: `doctor` now names the graphics card that encodes HEVC. Since 20261204.3 it said "HEVC in software"
  although the server encoded HEVC on the graphics card; only the words were wrong. Before the first session it says
  4:4:4 8-bit is on the card "where the driver can"; the server's log says after the first session.
  <!-- on update: the first connection no longer waits 5 to 20 s, and a click no longer stays down after a monitor change. -->

## 20261204.3

- The server of rdp-release-kit 20261204.4 (FreeRDP 20261204.2). On Windows, HEVC is encoded on the GPU: through
  Direct3D 12 video encoding first, for 4:2:0 and, where the graphics driver offers it, 4:4:4 (8-bit); through Media
  Foundation when Direct3D 12 can't (4:2:0); in software (Kvazaar) otherwise, and for 10-bit. On an RTX 5070 Laptop
  GPU a 4:4:4 frame takes about a fifth of the processor time it took in software, at a sharper picture. The log
  names the encoder ("HEVC 4:4:4 encoder: D3D12VA <GPU> (hardware)").
  <!-- on update windows: HEVC is now encoded on the GPU where the graphics driver can; the log names the encoder. -->
- 20261204.2 was tagged without its release notes and never published; this is the same server.

## 20261204.1

- The server of rdp-release-kit 20261204.3 (FreeRDP 20261204.1). On Linux, the GPU's HEVC encoder also converts the
  screen's colours itself (BGRX to NV12 on its video processor), so the processor does about half the work per
  frame for the same picture; a GPU without that converts on the processor as before, and the server says so once.
- When a client asked for QUIC and got no answer, the server's and the client's words no longer promise QUIC next
  time: the next connection can use it only if this was the first since the server started.
- `--log-filters` style settings now reach every part of the server's log, also the parts made before the settings
  were read (the connection's QUIC or TCP line showed only with the WLOG_FILTER environment variable).

## 20261203.4

- The server of rdp-release-kit 20261203.11 (FreeRDP 20261203.11): on Linux, HEVC 4:2:0 8-bit is encoded on the GPU through
  VA-API when the computer has one that can (most Intel GPUs since 2016), instead of in software. It is used when
  HEVC is 4:2:0 (`install --enable-hevc=420`, or a client that asks for 4:2:0); 4:4:4 and 10-bit stay in software.
- doctor names it ("HEVC 4:2:0 on VA-API … (hardware)"), and no longer mistakes that line for an AV1 encoder.
- Linux (session manager): install adds the headless users, and you, to the GPU's group (render), so their sessions
  can use it; uninstall takes out only whom it added. doctor names a user who isn't in it.
  <!-- on update linux: users who need the GPU's group were added to it; it counts once they sign out completely. -->

## 20261203.3

- The server of rdp-release-kit 20261203.8 (FreeRDP 20261203.8): RDP over QUIC.
- New (Linux): `install --enable-quic` takes RDP over QUIC, our own transport, from the kit's clients that tick **Use
  QUIC when the server offers it**: on UDP 3387 (`--enable-quic=<port>` for another), on the addresses the server
  listens on for TCP; the session manager passes them to each user's server. A user's first connection after their
  server starts may be TCP (it starts the server), the next ones QUIC. Like UDP, QUIC can't cross an SSH tunnel: bind a
  mesh address. `--enable-quic=off` turns it off again; an update keeps what you chose. doctor says "QUIC on UDP 3387"
  and, when a firewall runs, the command that lets that port in (`--open-firewall` does it). It needs a server built
  with QUIC (FreeRDP 20261203.8 or newer): install refuses it on an older one and says so. Under the session manager
  one user at a time takes QUIC on that port; another user's session stays on TCP and its server's log names who holds
  it. QUIC sends with BBR: smooth on a lossy link, but it takes most of a slow link shared with others' downloads; a
  client's `/quic-cc:cubic` leaves them room. <!-- on update linux: New: install --enable-quic takes RDP over QUIC from clients that tick Use QUIC (off unless you ask). -->
- Fixed: doctor dated an update by the first install's day ("by rdp-kit-server 20261203.2 on 2026-11-29", a version that
  didn't exist then). It now says both: "installed on 2026-11-29; updated on 2026-12-03 by rdp-kit-server 20261203.2
  (from 20261202.4)". An update made before this one has no date of its own recorded, so doctor names only its version.

## 20261203.2

- The server of rdp-release-kit 20261203.4 (FreeRDP 20261203.2).
- The server now tells each client what it can encode and which screens it has; a client can pick which of them it
  sees, live, each in its own window if it likes (FreeRDP's /server-screens). A pick ends when the last client leaves,
  so the next one gets the usual screens. <!-- on update linux: the server tells clients its abilities and its screens now (FreeRDP 20261203.2) -->
- Linux, session manager: `--tcp-congestion cubic` is the one that leaves others' downloads room on a slow shared link;
  `system` uses the computer's own setting (CUBIC on most Linux; `sysctl net.ipv4.tcp_congestion_control` shows it).
  doctor on a computer whose own default is already BBR says "BBR (the computer's own default)", with no hint; its hint
  elsewhere says a plain install sets BBR (or `--tcp-congestion bbr`, after you chose `system`).

## 20261203.1

- Changed (Linux, session manager): the clients' connections now use BBR by default. BBR keeps the picture smooth on a
  lossy link (Wi-Fi, mobile, long distance); on a slow link shared with others' downloads it takes most of it, there
  `install --tcp-congestion system` leaves them room (`cubic` names CUBIC itself). `--enable-bbr` and `--disable-bbr`
  are gone: install refuses them and names the new form. A session manager too old to choose keeps the system's, and
  install says so. <!-- on update linux: Changed: BBR is now the default for clients' connections; --tcp-congestion system goes back to your system's. -->
- Fixed (Linux): an update no longer leaves the server unable to start when a drop-in of yours starts a program the
  update removes. install now checks before it changes anything: in a terminal it asks to move the drop-in aside
  (uninstall puts it back); otherwise it refuses, changes nothing, and prints the command to retire the drop-in.
  `install --dry-run` says it would refuse, and doctor names a drop-in whose program is missing.

## 20261202.4

- New: `--bind` takes a list (up to 5 addresses, e.g. `127.0.0.1,192.0.2.20`), TCP and UDP on each. On the Linux session
  manager, an address that isn't there yet at start is retried every 5 seconds while the others already serve
  (`--missing-address error` refuses to start instead). doctor and status name every address and say which one is still
  waiting. <!-- on update linux, windows, macos: New: --bind takes several addresses, e.g. --bind 127.0.0.1,192.0.2.20. -->

## 20261202.3

- doctor and status now say, in words, the line the server starts with: where it listens, TCP and UDP, each video codec
  and its form (e.g. "HEVC up to 4:4:4", "H.264 4:4:4: off") and how logins are checked; `doctor --raw` prints the exact
  line. Options doctor doesn't know are listed as they are, never hidden. The installed, running and encoder lines are
  in plain words too (the unit, service or daemon name appears only in a fix), and the encoder line names every codec,
  in hardware or software. doctor warns if logins were turned off by hand (-auth) on a server other computers can reach. <!-- on update linux, windows, macos: New: doctor and status explain the server's settings in plain words; doctor --raw shows the exact start line. -->
- macOS: `restart` now also starts a server whose LaunchDaemon isn't loaded.

## 20261202.2

### USB, the camera on every system, and no needless restart

- New (Linux, preview): `install --enable-usb=<vid:pid>,…` lets connecting clients lend those USB devices to this
  server. It does the kit README's steps for you: vhci-hcd now and at every start, a udev rule, the group freerdp-usb
  with you in it. Only the devices you list (there is no "all"). Sign out and back in once afterwards. Under the session
  manager, each other user who connects needs `sudo usermod -aG freerdp-usb <user>` too. `--disable-usb` or uninstall
  takes it all back; doctor checks each part. <!-- on update linux: New: install --enable-usb=<vid:pid> lets clients lend USB devices to this server (preview). -->
- Windows: `--enable-camera` no longer stops the install: the camera is on by default on Windows 11 and Server 2025;
  `--disable-camera` turns it off, and updates and rollback keep that. On older Windows it says why there is no camera. <!-- on update windows: --enable-camera no longer stops the install; --disable-camera turns the server's camera off. -->
- An install of the same version with the same settings now changes nothing and restarts nothing: no administrator
  rights asked, no client disconnected.
- New: `status` shows the server at a glance with no administrator rights (exit 0 running, 3 stopped, 4 nothing
  installed, for scripts); `restart` makes the server read its own settings again, asking first if clients are
  connected. Under the session manager, an idle user's server restarts with it; one in use keeps its old settings until
  its user signs out.
- Fixed: a check as a normal user (`install --dry-run`, doctor) called an installed kernel module "not installed" on
  Debian and Ubuntu; "1 client" now reads in the singular; doctor names HEVC among the software encoders.
- Fixed (Windows): an update from 20261202.1 could stop halfway when the server's folder was still in use, leaving the
  service removed. An update now waits for the old server to exit; if its folder stays in use, it puts the server back
  as it was and names the program holding it.

## 20261202.1

- **The server of rdp-release-kit 20261202.4** (FreeRDP 20261202.9): HEVC's colour is decided in order: a client that
  names 4:4:4 gets it; `--enable-hevc=420` caps it at 4:2:0; when the client leaves it open, the server picks the video
  hardware first (on the Mac, 4:4:4 in hardware with VideoToolbox where the Mac can, else 4:2:0 in hardware), and where
  there is no HEVC hardware encoder (Linux and Windows today), 4:4:4 in software as before. The server writes its choice
  in its log.
- **Updating safely:** New: `install --dry-run` shows what an update would change without changing anything, and on
  Linux and Windows every update now keeps the previous version: `uvx rdp-kit-server rollback` brings it back in one
  command. <!-- on update linux, windows: This update keeps your previous version: `uvx rdp-kit-server rollback` brings it back. -->
- **Codec switches are per codec now:** `--enable-hevc=10:420`, `--enable-av1=420` and so on, each a ceiling the
  client chooses under (bits first, then colour; `=420` or `=8` alone works too). `--max-chroma` and `--max-bit-depth`
  are gone; an update carries your choice over. HEVC is offered up to 4:4:4 on every system, the Mac included: a
  client that leaves the colour open gets the server's choice, hardware first. The install record gains
  `updated_from` and per-codec video fields (older rdp-kit-server versions ignore them). <!-- on update: Codec switches are per codec now (for example `--enable-hevc=10:420`); a choice you made with --max-chroma or --max-bit-depth was carried over. -->

## 20261130.21

- **The server of rdp-release-kit 20261202.1** (FreeRDP 20261202.1): 10-bit HEVC encodes faster (the RGB to YUV
  conversion is exact by shift and has AVX2/NEON versions), an X11 desktop is captured faster (a word-at-a-time
  compare: 42 ms → about 7 ms in the test bed), and the X11 display is unlocked after a failed grab.
- **BBR, opt-in (Linux, session manager):** `install --enable-bbr` sets BBR congestion control on each client's
  connection; `--disable-bbr` takes it out. It keeps a session fluid on a lossy link, but on a link with a small
  buffer it takes most of the bandwidth from other downloads, so it stays off unless you choose it.

## 20261130.20

- **An update says before it disconnects anyone:** with the session manager an update restarts it, which disconnects
  connected clients for a moment (their sessions stay); install now counts them and asks first in a terminal, and says
  plainly which users' servers keep their old settings until they start again. The README's "Updates" note is corrected.
- `doctor`'s hint for a drop-in that pins the server's arguments points to install first; the manual way only
  when no one is connected.

## 20261130.19

- **Every command the tool prints can be pasted as it is:** `uvx rdp-kit-server …` when you ran it through uvx,
  `rdp-kit-server …` when it is a `uv tool install`.
- `doctor`'s hint for a desktop the session manager doesn't serve now names the real options,
  `install --mode user-unit` or `--mode headless`.

## 20261130.18

- **Linux: `--open-firewall`** lets the port in through the firewall that runs (firewalld in its default zone, or ufw):
  TCP, and UDP with `--enable-udp`. Opt-in, as on Windows and macOS; uninstall removes it.
- **`uvx rdp-kit-server allow <user>` / `deny <user>`** let another account use a session manager on a socket, in place
  of `usermod`.
- **macOS: at the Mac, install opens System Settings** at the permissions FreeRDP Shadow still needs (Screen & System
  Audio Recording, Accessibility).
- README, four languages: `--open-firewall` on Linux, `allow`/`deny` for the socket, and the macOS
  permissions install opens for you.

## 20261130.17

- **`uvx rdp-kit-server desktop plasma|sway|gnome`** chooses the desktop of your next new session from the session
  manager, in place of writing the file by hand. It says when that desktop is missing or too old here (or KDE without a
  GPU can't open /dev/udmabuf), with the command to fix it; `desktop` alone says which one you have.
- `doctor` says which desktop a new session gets, and what stops it here.
- README, four languages: "Choose your desktop" with the command.

## 20261130.16

- **An update tells you what changed for you:** install prints a short line for each change that matters to an existing
  install, from your old version to this one.
- **install says what's missing here, with the exact command:** the shared drives' fuse3 and /dev/fuse, a camera you
  asked for that isn't ready yet, and KDE Plasma without a GPU (/dev/udmabuf, the group kvm). It installs no packages
  itself.
- **`--enable-camera` works with `--mode user-unit` too:** install asks for sudo once, for the camera's system part
  only, and uninstall takes it back.
- README, four languages: the Camera note says install asks for sudo once for the camera, in every mode.

## 20261130.15

- **install replaces the kit's own hand install by itself:** a FreeRDP Shadow set up by hand from the kit's zip is
  replaced, unless a client is connected to it (then install stops and says so). On Linux the old files are kept under a
  `.replaced-…` name; on Windows the folder you unzipped is left as it is. Anything not from the kit still gets the
  exact commands to remove it.
- **Updates take effect sooner (session manager):** a user's server with no client connected is stopped and starts with
  the new settings at the next connection; install names the ones that keep their old settings until their client
  connects again.
- **A drop-in that pins the server's arguments:** in a terminal, install asks before moving it aside
  (`.disabled-by-rdp-kit-server`), and uninstall puts it back. Without a terminal, or if you say no, it prints the
  command as before.
- README, four languages: the tip for an earlier FreeRDP Shadow says install does it now, and a new
  "Updates" note in Notes.

## 20261130.14

- **Video codecs, one switch each:** `--enable-` / `--disable-` `hevc`, `av1`, `av2` and `h264`, each on by default, so
  the server now offers **HEVC by default** (4:4:4 on Linux and Windows; 4:2:0 from the Mac's hardware encoder on
  macOS). Your client chooses colour and bit depth per codec; `--max-chroma 444|420` and `--max-bit-depth 10|8` set the
  ceiling (bit depth: HEVC only for now). A Linux server has no H.264 encoder, so the H.264 switch changes nothing
  there; on Windows, H.264 stays 4:2:0. Each choice is kept by an update. `doctor` shows a "Video" line. Our clients ask
  for HEVC first, so they now get HEVC instead of AV1 (encoded in software on Linux and Windows); to get AV1 again, put
  it first in the client, or install with `--disable-hevc`. <!-- on update: Our clients now get HEVC instead of AV1
  (in software on Linux and Windows). For AV1 again, put it first in the client, or run install with --disable-hevc. -->
- **UDP's switch is renamed:** `--udp` / `--no-udp` are now `--enable-udp` / `--disable-udp` (the old names are
  gone). An install that offered UDP keeps it. <!-- on update: --udp is now --enable-udp (and --no-udp is
  --disable-udp); your UDP choice was kept. -->
- **Windows and macOS: `--bind` and `--enable-udp`**, as on Linux. **`--open-firewall`** lets the server through
  the firewall, never without it: on Windows one rule for the bound address, private and domain networks only; on
  macOS the application firewall allows the server. Uninstall removes it.
- **Linux: `--enable-camera`** (off by default) loads v4l2loopback as "FreeRDP Camera" now and at every start and
  adds you to the group `video`; `--disable-camera` and uninstall take it back. It needs the session manager's
  install. `doctor` names each camera state with its command.
- **Linux: a drop-in that sets `ExecStart=` beside the unit** pins the server's arguments, so the switches would do
  nothing: install says so with the command to retire it, and `doctor` warns. Install never moves it.
- **An earlier FreeRDP Shadow installed by hand from the kit** is refused with the exact commands to remove it, ready
  to paste (Windows: its own program, read from the service; macOS: the app's uninstaller, or the launchctl lines).
- README, four languages: "Video codecs", the new "Camera", "Another address or port" for Windows and macOS and the
  firewall, and the tip for an earlier FreeRDP Shadow in "Remove it".

## 20261130.13

- Carries the FreeRDP shadow server 20261201.1 from rdp-release-kit 20261201.3.
- **GNOME: after you close a full-screen video, game or window, the remote picture no longer stays frozen on it;** the
  desktop shows within a moment.
- **Typing while a video plays is faster:** the server now reads your keys while it encodes the picture, instead of
  between pictures. Measured on a test machine, a key reaches the screen in about 150 ms instead of 240 at 1080p with
  AV1 (290 instead of 440 at 1440p with AV2).
- **UDP: when the connection gets slower, the server now lowers AV1's bit rate to fit it at once,** and raises it
  again slowly once the link is steady, so the picture keeps moving instead of piling up. AV2 at its default quality
  setting and TCP connections are unchanged.
- **KDE Plasma: when you share the Plasma you're logged in to, a desktop that was locked when you connected is locked
  again when the last client leaves** (or the server stops); one that wasn't locked is left as it is. sway isn't
  locked again for you: lock it yourself before you disconnect if someone could be at the computer.
- README, four languages: "Moving from xrdp" points to "Choose your desktop" (KDE Plasma and sway are no longer
  "later"); "Choose your desktop" has sway's part; new in Notes: "Your own Plasma or sway".

## 20261130.12

- Carries the FreeRDP shadow server 20261130.12 from rdp-release-kit 20261201.2.
- **KDE Plasma: the server for your own desktop now shares it as it is** (no more resolution changes), so install
  allows it again and `doctor` no longer warns. The note at the top of Notes is gone.
- **Linux: sway as a desktop** in the session manager (`sway` in `~/.config/freerdp/sesman/desktop`, sway 1.12 or newer),
  and a Plasma or sway you're logged in to is shared as it is. "Choose your desktop" in the README, four languages.
- **A session without a sound output now gets one from the server** (FreeRDP speaker), so sound works on computers
  without a sound card too.
- **HEVC from the server** in software (Kvazaar): 4:2:0 and 4:4:4, 8 and 10-bit, for clients that ask for HEVC first.

## 20261130.11

- **Safety: on KDE Plasma (Wayland), install no longer sets up the server for your own desktop**, which could change
  your real monitor's resolution when someone connected (Display Settings puts it back). Use the session manager
  (`--mode headless`, with `plasma` in `~/.config/freerdp/sesman/desktop`). `doctor` warns about an existing one.
  Carries the same server as 20261130.10 (rdp-release-kit 20261201.1).

## 20261130.10

- Carries the FreeRDP shadow server 20261130.11 from rdp-release-kit 20261201.1.
- **Linux: KDE Plasma (KWin 6.8+) in the session manager.** Write `plasma` in `~/.config/freerdp/sesman/desktop` and
  your next new session is a KDE Plasma: picture, input, the client's size, several monitors, the clipboard with files
  from your computer, shared drives. Sound where the session has a sound output. New in the README's Notes, in the four
  languages: "Choose your desktop".
- **UDP through the session manager now proven for headless sessions too** (README, four languages). Picture frames
  now wait while the UDP link is full instead of piling up, and a client whose UDP went silent reconnects over TCP.

## 20261130.9

- Carries the FreeRDP shadow server 20261130.10 from rdp-release-kit 20261130.11, now built on upstream FreeRDP 3.34.0.
- **Linux: UDP on your own network (opt-in).** `install --mode user-unit --bind <address> --udp` offers RDP's UDP
  transport beside TCP, for clients that reach the server directly (the same network or your mesh, not SSH).
  `install --bind <address> --udp` does the same through the session manager: every user's session gets UDP. Up to 256 connections use UDP at once; more stay on TCP. Not with `--socket`. `doctor` says where UDP
  is offered and warns when the address is one an SSH tunnel can't carry UDP to.
- **AV2, used when a client asks for it first, now looks sharper by default** (Q mode at qp 120). An area that just
  changed may sharpen a few seconds later; `FREERDP_SHADOW_CODEC=av2:fixed-qp:on` in shadow.conf gives every frame the
  same quality.
- Also since 20261130.8: a client told which update rounds it missed refreshes the whole screen (no stale areas);
  a GNOME without GDM is mentioned once, not at every login; the server's frame acknowledgements fixed for 3.34.0.
- New in the README, in the four languages: UDP on your own network.

## 20261130.8

- Carries the FreeRDP shadow server 20261130.6 from rdp-release-kit 20261130.7.
- **Linux, GNOME: an RDP login now unlocks a locked GNOME desktop** (one password, not two), and locks it again when
  you disconnect. While you're connected, the computer's own screen shows the unlocked desktop too.
- New in the README's Notes, in the four languages: "A locked desktop", what that login does.

## 20261130.7

- Carries the FreeRDP shadow server 20261130.5 from rdp-release-kit 20261130.6.
- **Linux, GNOME: unplugging one monitor keeps the others.** When a client with several monitors unplugs one, only
  that monitor stops; the others keep their picture. Before, the monitors were matched by their order, and windows
  could swap screens.
- **Linux, GNOME 50 and newer: your client's display scale.** Each monitor gets the scale the client sends. On an
  older GNOME, or when GNOME refuses it, the scale stays 1.0 as before.
- **New in the README's Notes: shared drives** (Linux, preview), in the four languages: where they appear
  (`~/RemoteDrives/<name>`), how a client shares one (RDP Kit Client, FreeRDP's `/drive`, Windows Remote Desktop),
  and that they need the package `fuse3`.

## 20261130.6

- Carries the FreeRDP shadow server 20261130.4 from rdp-release-kit 20261130.5.
- **Linux: a client's shared drives (preview).** A folder or drive the client shares (FreeRDP's
  `/drive:<name>,<folder>`) appears in `~/RemoteDrives/<name>` while the client is connected, and is gone when it
  leaves. It is your own mount, as your user: no root, and nobody else on the computer sees it. It is optional and
  needs FUSE 3 (`/dev/fuse` and `fusermount3`, from the package `fuse3`); the server brings its own libfuse. Moving
  from xrdp: it was `~/thinclient_drives` there.
- **`doctor` checks what the shared drives need** on Linux: `/dev/fuse` and that your user may open it,
  `fusermount3` and its setuid bit, and a drive folder left by a server that is gone, each with the command that
  fixes it; else one line, "a client's shared drives show in ~/RemoteDrives". A missing piece is an info line
  marked "(optional)", like the camera's, and leaves doctor's exit code as it is; only a drive folder left by a
  server that is gone is a FIX.
- **Linux, GNOME: a two-monitor client gets its two monitors from the start.** The session manager could first
  give it the desktop as one monitor, before its monitors were ready.
- The README's "Moving from xrdp" names the drive folder.
- 20261130.5 was tagged and published nothing: its `doctor` said FIX for a computer without `/dev/fuse` (a
  container, for one), and the tests stopped there.

## 20261130.4

- **New in the README: "Moving from xrdp"**, in English, Chinese, Japanese and French: install this server beside
  xrdp, connect over SSH, then stop xrdp (and how to go back), and what changes for you.
- **`doctor` notices xrdp** on Linux and says where it runs (its own setting: a port, or a socket); it can stay beside
  this server.
- **`doctor` checks what shared drives need** on Linux (the FUSE device and `fusermount3`, and a drive folder left
  by a server that is gone). The server in this release has no shared drives yet, and says so.

## 20261130.3

- Carries the FreeRDP shadow server 20261130.1 from rdp-release-kit 20261130.2.
- **Linux, GNOME: two monitors work again.** A client with two monitors (not spanned) got the whole desktop on one
  of its screens, at half size, and its other screen stayed dark. The session manager made a monitor for each of the
  client's monitors, but told the client it had one. Now each screen shows its own monitor. One monitor, or one
  monitor picked, works as before. Not yet tried in a real two-monitor session.
- **Fedora and other SELinux systems: the session manager starts.** Before, it failed with "Failed at step EXEC
  spawning /opt/freerdp-host/bin/freerdp-shadow-sesman: Permission denied": install copied the server with the
  SELinux label of uv's download cache, and systemd may not run a file labelled for a home folder. Install now
  copies the files without their old labels and gives them the system's own (`restorecon`). An existing install is
  fixed by running `uvx rdp-kit-server install` again, or by `sudo restorecon -R /opt/freerdp-host`.
- **`doctor` checks the label** on SELinux systems and gives that command when it is wrong.
- `doctor` names the rdp-kit-server that made an update, not the one of the first install.
- 20261130.2 was tagged without its notes and published nothing.

## 20261130.1

- Carries the FreeRDP shadow server 20261129.5 from rdp-release-kit 20261129.10, whose Linux session manager can
  listen on a socket.
- **Choose where the server listens.** On Linux: `uvx rdp-kit-server install --bind <address> --port <n>`. On Windows
  and macOS: `--port <n>`. The default is unchanged: 127.0.0.1, port 3388, so only this computer can reach it and
  clients come in over SSH. Run the same command on an existing install to move it.
- **Updates keep your listener:** `uvx rdp-kit-server install` with no options keeps the address and port you have.
  Before, Windows and macOS went back to port 3388.
- **New: `--socket`** (Linux, session manager). `uvx rdp-kit-server install --socket` makes the server listen on
  `/run/freerdp-sesman/sesman.socket` instead of a port. Only members of the group `freerdp-sesman` can open it;
  install adds you (log in again, or run `newgrp freerdp-sesman`). Connect with `ssh -L
  13388:/run/freerdp-sesman/sesman.socket <user>@<this computer>`, then open `127.0.0.1:13388`. Uninstall takes you
  out of the group, and removes the group when no one is left in it.
- **`doctor` warns when other computers can reach the login screen directly**, without SSH, that is, when the server
  listens on an address other than 127.0.0.1 or ::1. The warning gives the command that fixes it.
- README: the macOS camera line now says what's true. The Mac build is signed, but the camera isn't there yet: it
  needs two Apple profiles and a test on a real Mac.

## 20261129.3

- Carries the FreeRDP shadow server 20261129.4 from rdp-release-kit 20261129.9. On macOS and Windows only the
  FreeRDP version changes.
- **Linux, new, a preview not yet tried on real devices: USB from the client.** A connected user can lend the server a
  USB device from their own computer, and it then appears on the server like a plugged-in one. It's off until an
  administrator turns it on, with the steps in "USB on the Linux server" in the kit's README; rdp-kit-server itself
  doesn't change any of them. Already installed? `uvx rdp-kit-server install` updates the server.
- `uvx rdp-kit-server uninstall` now keeps your own settings in `~/.config/freerdp/shadow/shadow.conf`
  (the USB switch is one of them) and removes only the server's certificate.

## 20261129.2

- Carries the FreeRDP shadow server 20261129.2 from rdp-release-kit 20261129.6, the kit's first Mac server
  signed with our Developer ID and notarized by Apple. A login the server refuses no longer ends in a bare
  transport error: the server sends the reason before it closes, and our client names what to check.
- macOS: the server's id moves from org.freerdp.shadow to io.github.congzhangzh.freerdp-shadow, with the
  signature. `uvx rdp-kit-server install` moves an older install over: it stops and removes the old daemon and
  agent, keeps their port, and installs the new ones. After this update, remove the old FreeRDP Shadow entry
  once in Privacy & Security and allow the new one, for Screen Recording and Accessibility; later updates
  should keep them. `uvx rdp-kit-server doctor` names an install still on the old id.

## 20261129.1

- The connect hint and the README name the kit's client by its new name, `uvx rdp-kit-client` (it was freerdp-tk).

## 20261128.2

- Carries the FreeRDP shadow server 20261128.7 from rdp-release-kit 20261128.6: the fixes for a client that
  disconnects early, on every platform.
- The kit's server files are now named by the kit release (freerdp-host-<kit release>-...); server.lock takes
  either form.
- Already installed? Run `uvx rdp-kit-server install` again: it updates the server in place and keeps the
  record. `uvx rdp-kit-server doctor` says when a newer server comes with rdp-kit-server.

## 20261128.1

The first release: share this computer's desktop over RDP in one command, on Windows, Linux and macOS.

```
uvx rdp-kit-server install
uvx rdp-kit-server doctor
uvx rdp-kit-server uninstall
```

- Carries the FreeRDP shadow server 20261128.6 from rdp-release-kit 20261128.4, one wheel per platform:
  Windows x64 and arm64, Linux x86_64 and aarch64, macOS arm64.
- **install** sets the server up the way each system expects: a Windows service, a systemd unit on Linux
  (the session manager on GNOME, your own desktop elsewhere; `--mode` chooses), a LaunchDaemon and its agent
  on macOS. It asks for administrator rights once and says why, and keeps a record of what it added.
- **uninstall** removes exactly what that record lists.
- **doctor** checks it, read-only, one line per check with the fix.
- The server listens on 127.0.0.1:3388 only; clients come in over SSH (`ssh -L 13388:127.0.0.1:3388 ...`) and
  open 127.0.0.1:13388, for example in `uvx freerdp-tk`.
- Tested on every platform in CI: install, doctor, a login with the kit's own client, an update, uninstall, and
  nothing left behind.

Known: on macOS allow FreeRDP Shadow once in Screen & System Audio Recording and Accessibility (this build is
not signed with a Developer ID yet, so each update asks again), and uninstall leaves one "allowed" line in
launchd's own list that starts nothing.
