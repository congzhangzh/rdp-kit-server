# rdp-kit-server release notes

Each release tag (yyyymmdd.N) needs its own section here, `## <tag>`: release.yml publishes
only a tag that has one, and that section becomes the GitHub release.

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
