#!/bin/bash
# rdp-kit-server on Linux, inside its test bed (test/linux/Dockerfile, systemd as PID 1), as root:
#
#   inside.sh
#
# Mounted by test/linux.sh: /wheels (the wheels), /client.tar.xz (the kit's Linux client),
# /out (logs). The user tester installs the wheel into a venv of its own, as uvx would, and
# runs it the way a beginner would: install (sudo once), doctor, a client session through the
# session manager (a headless GNOME of tester's own), install again (the update path),
# uninstall, doctor says "not installed", and nothing it put here is left: files, units,
# users, groups, listening ports, processes.
# shellcheck disable=SC2016,SC2034
set -u
OUT=/out
PW=kit-test-pw
RUN=/run/user/1000
chmod 777 "$OUT"
pass=0
fail=0
check() {  # check <name> <condition> [detail]
    if eval "$2"; then
        echo "PASS  $1${3:+  ($3)}"; pass=$((pass + 1))
    else
        echo "FAIL  $1${3:+  ($3)}"; fail=$((fail + 1))
    fi
}
echo "tester:$PW" | chpasswd
for _ in $(seq 60); do [ "$(systemctl is-system-running 2> /dev/null)" != starting ] && break; sleep 1; done

# what rdp-kit-server could leave behind, before and after
snapshot() {
    {
        find /opt /etc /usr/local /var/lib/rdp-kit-server /run/freerdp-sesman /home/tester/.config/freerdp \
            /home/tester/.local/opt /home/tester/.local/state/rdp-kit-server /home/tester/.config/systemd 2> /dev/null |
            grep -vE '^/etc/(ld\.so\.cache|machine-id|\.pwd\.lock|shadow-|gshadow-|passwd-|group-|subuid-|subgid-)' |
            grep -vE '^/etc/colord' |  # GNOME's colour daemon, from the session the test logs in to
            sed 's/^/path /'
        # transient .scope units are the logins of the test's own su, not ours
        systemctl list-unit-files --no-legend --plain 2> /dev/null | awk '$1 !~ /\.scope$/ {print "unit-file " $1}'
        systemctl list-units --all --no-legend --plain 'freerdp*' 2> /dev/null | awk '{print "unit " $1}'
        su tester -c "XDG_RUNTIME_DIR=$RUN systemctl --user list-units --all --no-legend --plain 'freerdp*'" 2> /dev/null |
            awk '{print "user-unit " $1}'
        cut -d: -f1 /etc/passwd | sed 's/^/user /'
        cut -d: -f1,4 /etc/group | sed 's/^/group /'
        awk '$4 == "0A" { print "listen " $2 }' /proc/net/tcp /proc/net/tcp6
        pgrep -a -f 'freerdp' | grep -v pgrep | awk '{print "process " $2}'
    } | sort -u
}
listeners() { awk '$4 == "0A" && $2 ~ /:0D3C$/ { print $2 }' /proc/net/tcp /proc/net/tcp6; }

# the wheel, as uvx would take it: tester's own venv, the wheel of this platform, no network
su - tester -c "python3 -m venv ~/venv && ~/venv/bin/pip install -q --no-index --find-links /wheels rdp-kit-server" \
    > "$OUT/pip.log" 2>&1
TOOL=/home/tester/venv/bin/rdp-kit-server
check "the wheel installs, with the server inside" \
    '[ -x /home/tester/venv/lib/python3*/site-packages/rdp_kit_server/server/bin/freerdp-shadow-cli ]' \
    "$(tail -1 "$OUT/pip.log")"
as() { su - tester -c "export XDG_RUNTIME_DIR=$RUN; $*"; }

snapshot > "$OUT/before.txt"

# a hand install from the site is never overwritten
mkdir /opt/freerdp-host
as "$TOOL install" > "$OUT/install-refused.log" 2>&1
code=$?
check "install refuses a /opt/freerdp-host it did not put there, and changes nothing" \
    '[ $code = 2 ] && grep -q "did not install it" "$OUT/install-refused.log" && [ ! -e /var/lib/rdp-kit-server ] && [ -z "$(ls -A /opt/freerdp-host)" ]' \
    "exit $code"
rmdir /opt/freerdp-host

# the kit's own server installed by hand (as its README.txt says: /opt, the unit, enabled): install
# replaces it, renamed aside and kept (C1); taken out by hand afterwards, so the snapshot holds
BUNDLE=$(ls -d /home/tester/venv/lib/python3*/site-packages/rdp_kit_server/server)
cp -a "$BUNDLE" /opt/freerdp-host && chown -R root:root /opt/freerdp-host
cp /opt/freerdp-host/freerdp-shadow-sesman.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now freerdp-shadow-sesman.service > /dev/null 2>&1
for _ in $(seq 15); do [ -n "$(listeners)" ] && break; sleep 1; done
as "$TOOL install --mode sesman" > "$OUT/install-takeover.log" 2>&1
code=$?
check "takeover: the kit's hand install is replaced, kept renamed aside (C1)" \
    '[ $code = 0 ] && grep -q "replaced the kit.s own install by hand" "$OUT/install-takeover.log" &&
     ls -d /opt/freerdp-host.replaced-* > /dev/null 2>&1 && ls /etc/systemd/system/freerdp-shadow-sesman.service.replaced-* > /dev/null 2>&1 &&
     [ "$(systemctl is-active freerdp-shadow-sesman)" = active ]' "exit $code"
as "$TOOL uninstall" > "$OUT/uninstall-takeover.log" 2>&1
rm -rf /opt/freerdp-host.replaced-* /etc/systemd/system/freerdp-shadow-sesman.service.replaced-*
systemctl daemon-reload
check "takeover: uninstall then leaves nothing of either" '[ ! -e /opt/freerdp-host ] && [ ! -e /var/lib/rdp-kit-server ]'

# install: sudo once, the session manager, a headless GNOME for tester
as "$TOOL install --mode headless" > "$OUT/install.log" 2>&1
code=$?
cat "$OUT/install.log"
check "install: exit 0, and it said why it needs sudo" \
    '[ $code = 0 ] && grep -q "needs administrator rights once" "$OUT/install.log"' "exit $code"
check "install: the session manager runs, on 127.0.0.1:3388 only (0100007F:0D3C)" \
    '[ "$(systemctl is-active freerdp-shadow-sesman)" = active ] && [ "$(listeners)" = "0100007F:0D3C" ]' \
    "$(listeners | tr '\n' ' ')"
check "install: /opt/freerdp-host is root's and no one else can write it" \
    '[ "$(stat -c %U /opt/freerdp-host/bin/freerdp-shadow-cli)" = root ] && [ -z "$(find /opt/freerdp-host -perm /022)" ]'
check "install: the record is readable by everyone" \
    'su tester -c "cat /var/lib/rdp-kit-server/install.json" > "$OUT/record.json"'
check "install: tester is in freerdp-headless" 'id -nG tester | grep -qw freerdp-headless'

as "$TOOL doctor" > "$OUT/doctor.txt" 2>&1
doctor_code=$?
as "$TOOL doctor --json" > "$OUT/doctor.json" 2> /dev/null
cat "$OUT/doctor.txt"
status() {  # status <check id> [json file]: that check's status in doctor --json
    python3 -c "import json; d=json.load(open('${2:-$OUT/doctor.json}', encoding='utf-8')); print(*[c['status'] for c in d['checks'] if c['id']=='$1'])"
}
check "doctor: installed, running, port, version all ok, nothing to fix" \
    '[ "$(status installed)" = ok ] && [ "$(status running)" = ok ] && [ "$(status port)" = ok ] && [ "$(status version)" = ok ] && [ $doctor_code = 0 ]' \
    "exit $doctor_code"

# a client session through it, as the kit's own tests do: its Linux client on an Xvfb of its own
tar -xJf /client.tar.xz -C /tmp
CLIENT=$(ls /tmp/sdl3-freerdp-*/bin/sdl-freerdp)
Xvfb :99 -noreset -screen 0 1600x1000x24 > "$OUT/xvfb.log" 2>&1 &
sleep 2
WLOG_LEVEL=DEBUG WLOG_APPENDER=FILE WLOG_FILEAPPENDER_OUTPUT_FILE_PATH="$OUT" \
    WLOG_FILEAPPENDER_OUTPUT_FILE_NAME=session.wlog DISPLAY=:99 \
    "$CLIENT" /v:127.0.0.1:3388 /u:tester /p:"$PW" /cert:ignore /sec:tls /size:1280x800 /gfx:AV2:off \
    > "$OUT/session.out" 2>&1 &
CPID=$!
shadow() { journalctl _UID=1000 _SYSTEMD_USER_UNIT=freerdp-sesman-shadow.service -o cat --no-pager 2> /dev/null; }
for _ in $(seq 150); do shadow | grep -q "is activated" && break; sleep 1; done
# something that changes on the screen, so frames keep coming
as "WAYLAND_DISPLAY=wayland-0 DBUS_SESSION_BUS_ADDRESS=unix:path=$RUN/bus nohup foot sh -c 'while :; do date +%T.%N; sleep 0.2; done' > /tmp/foot.log 2>&1 &"
sleep 25
frames=$(grep -c "Got GFX RDPGFX_CODECID_HEVC" "$OUT/session.wlog" 2> /dev/null || true)
# the idle test of install's update (C8) counts the accepted ends on the user's shadow socket:
# one per client while it is connected, and none once it has gone (the session manager keeps no
# lasting connection of its own); the captures are kept for the unit test
SHADOW_SOCK=$RUN/freerdp-sesman-shadow.sock
connected_ends() { awk -v p="$SHADOW_SOCK" '$8 == p && $6 == "03"' /proc/net/unix | wc -l; }
{ head -1 /proc/net/unix; grep -F "$SHADOW_SOCK" /proc/net/unix; } > "$OUT/proc-net-unix-busy.txt"
during=$(connected_ends)
journalctl -u freerdp-shadow-sesman -o cat --no-pager > "$OUT/sesman.log" 2>&1
shadow > "$OUT/shadow.log"
check "session: tester logs in (PAM) to a headless GNOME of its own" 'grep -q "is activated" "$OUT/shadow.log"'
check "session: the client holds and gets at least 20 HEVC frames (offered by default; the client asks for it first)" 'kill -0 $CPID && [ "${frames:-0}" -ge 20 ]' \
    "$frames frames"
kill $CPID 2> /dev/null
sleep 5
{ head -1 /proc/net/unix; grep -F "$SHADOW_SOCK" /proc/net/unix; } > "$OUT/proc-net-unix-idle.txt"
after=$(connected_ends)
shadow_up=$(systemctl --user -M tester@ is-active freerdp-sesman-shadow 2> /dev/null)
check "idle test: a client shows as a connected end on the shadow socket, none once it left (sesman holds none)" \
    '[ "$during" -ge 1 ] && [ "$after" = 0 ] && [ "$shadow_up" = active ]' \
    "during $during, after $after, the shadow server $shadow_up"

# install again: the update path, the same record
# as if 20261130.13 had made the install: the update says what changed since (C12, from the
# wheel's own release notes)
python3 -c "import json, pathlib; p = pathlib.Path('/var/lib/rdp-kit-server/install.json'); d = json.loads(p.read_text(encoding='utf-8')); d['tool_version'] = '20261130.13'; p.write_text(json.dumps(d, indent=2) + '\n', encoding='utf-8')"
as "$TOOL install --mode headless" > "$OUT/install-again.log" 2>&1
code=$?
check "install again (an update): exit 0, still listening, one record" \
    '[ $code = 0 ] && [ "$(listeners)" = "0100007F:0D3C" ] && grep -q updating "$OUT/install-again.log"' "exit $code"
check "install again: the idle shadow server is stopped, to start with the new settings (C8)" \
    'grep -q "tester.s shadow server had no client: stopped" "$OUT/install-again.log" &&
     [ "$(systemctl --user -M tester@ is-active freerdp-sesman-shadow 2> /dev/null)" != active ]' \
    "$(grep "shadow server" "$OUT/install-again.log")"
check "install again: it says what changed since 20261130.13, from the release notes (C12)" \
    'grep -q "^What changed for you since 20261130.13:" "$OUT/install-again.log" &&
     grep -q -- "^  - --udp is now --enable-udp" "$OUT/install-again.log" && grep -q "^  - Our clients now get HEVC instead of AV1" "$OUT/install-again.log"' \
    "$(grep -A1 "What changed" "$OUT/install-again.log" | tail -1 | cut -c1-80)"

# the switches (the product owner's v2): the codecs in the unit, kept by an update; --udp is gone
UNIT=/etc/systemd/system/freerdp-shadow-sesman.service
check "switches: HEVC offered by default, 4:4:4, AV1 and AV2 at 4:4:4 (the unit's ExecStart)" \
    'grep -q "^ExecStart=.* -- /gfx-av1:profile:high /gfx-av2:profile:high /gfx-hevc:i444 " $UNIT' \
    "$(grep -o -- '-- .*' $UNIT | head -1)"
as "$TOOL install --mode headless --disable-hevc --max-chroma 420 --max-bit-depth 8" > "$OUT/install-switches.log" 2>&1
code=$?
check "switches: --disable-hevc --max-chroma 420 reach the unit, and it listens again" \
    '[ $code = 0 ] && grep -q "^ExecStart=.* -- /gfx-av1:profile:low /gfx-av2:profile:low /gfx-hevc:off /gfx-avc420 -gfx-avc444" $UNIT && [ "$(listeners)" = "0100007F:0D3C" ]' \
    "exit $code"
as "$TOOL install --mode headless" > "$OUT/install-keeps.log" 2>&1
code=$?
check "switches: an update without them keeps them" \
    '[ $code = 0 ] && grep -q "/gfx-hevc:off" $UNIT && [ "$(listeners)" = "0100007F:0D3C" ]' "exit $code"
as "$TOOL install --mode headless --enable-hevc --max-chroma 444" > "$OUT/install-hevc-back.log" 2>&1
check "switches: --enable-hevc --max-chroma 444 put HEVC 4:4:4 back" 'grep -q "/gfx-hevc:i444" $UNIT'
as "$TOOL install --mode headless --udp" > "$OUT/install-old-udp.log" 2>&1
code=$?
check "switches: the old --udp is refused, nothing done (renamed --enable-udp)" \
    '[ $code = 2 ] && grep -q "unrecognized arguments: --udp" "$OUT/install-old-udp.log" && [ "$(listeners)" = "0100007F:0D3C" ]' \
    "exit $code"
as "$TOOL doctor" > "$OUT/doctor-switches.txt" 2>&1
check "switches: doctor's Video line" 'grep -q "Video: HEVC, AV1, AV2 enabled; up to 4:4:4, 8-bit" "$OUT/doctor-switches.txt"' \
    "$(grep 'Video:' "$OUT/doctor-switches.txt")"

# a drop-in that sets ExecStart= pins the arguments: install names it with the retire command,
# doctor warns (nothing to fix), and the file is never moved
mkdir -p $UNIT.d
printf '[Service]\nExecStart=\nExecStart=%s\n' "$(sed -n 's/^ExecStart=//p' $UNIT)" > $UNIT.d/pin.conf
printf '[Service]\nEnvironment=FREERDP_SHADOW_CODEC=av1:cq-level:26\n' > $UNIT.d/encoder.conf
as "$TOOL install --mode headless --disable-av2" > "$OUT/install-dropin.log" 2>&1
code=$?
as "$TOOL doctor --json" > "$OUT/doctor-dropin.json" 2> /dev/null
dcode=$?
check "drop-in: install names the ExecStart one only, with the retire command; doctor warns; exit 0; files untouched" \
    '[ $code = 0 ] && grep -q "^!! $UNIT.d/pin.conf sets ExecStart= itself" "$OUT/install-dropin.log" &&
     grep -q "To retire it by hand, when no one is connected: sudo mv .$UNIT.d/pin.conf" "$OUT/install-dropin.log" && ! grep -q encoder.conf "$OUT/install-dropin.log" &&
     [ "$(status dropin "$OUT/doctor-dropin.json")" = warn ] && [ $dcode = 0 ] && [ -f $UNIT.d/pin.conf ] && [ -f $UNIT.d/encoder.conf ]' \
    "exit $code, doctor $dcode"
rm -rf $UNIT.d
systemctl daemon-reload
as "$TOOL install --mode headless --enable-av2" > "$OUT/install-after-dropin.log" 2>&1

# --enable-bbr (Linux session manager): with a session manager that knows --tcp-congestion (the kit's
# next90 on) and tcp_bbr loaded on the runner (test.yml), the unit asks for bbr and the session
# manager logs bbr for a connection
if /opt/freerdp-host/bin/freerdp-shadow-sesman --help 2>&1 | grep -q -- "--tcp-congestion"; then
    as "$TOOL install --mode headless --enable-bbr" > "$OUT/install-bbr.log" 2>&1
    code=$?
    since=$(date +%s)
    DISPLAY=:99 timeout 30 "$CLIENT" /v:127.0.0.1:3388 /u:tester /p:"$PW" /cert:ignore /sec:tls /auth-only \
        > "$OUT/bbr-auth.out" 2>&1
    sleep 2
    journalctl -u freerdp-shadow-sesman --since "@$since" -o cat --no-pager > "$OUT/sesman-bbr.log" 2>&1
    check "bbr: --enable-bbr puts --tcp-congestion bbr in the unit, and the session manager logs bbr for a connection" \
        '[ $code = 0 ] && grep -q "freerdp-shadow-sesman --tcp-congestion bbr " $UNIT &&
         grep -q "TCP congestion control bbr (asked for bbr)" "$OUT/sesman-bbr.log"' \
        "exit $code; $(grep "TCP congestion" "$OUT/sesman-bbr.log" | tail -1)"
    as "$TOOL install --mode headless --disable-bbr" > "$OUT/install-bbr-off.log" 2>&1
    check "bbr: --disable-bbr takes it out of the unit" '! grep -q -- "--tcp-congestion" $UNIT'
else
    echo "INFO  bbr: this kit's session manager has no --tcp-congestion yet; the check runs from the next90 pin"
fi

# --enable-camera: the container has no v4l2loopback, so it stops before the session manager does
as "$TOOL install --mode headless --enable-camera" > "$OUT/install-camera.log" 2>&1
code=$?
check "camera: --enable-camera without the module stops at once: nothing written, still listening" \
    '[ $code = 2 ] && grep -q "needs the v4l2loopback module" "$OUT/install-camera.log" && [ ! -e /etc/modprobe.d/freerdp-camera.conf ] &&
     [ "$(systemctl is-active freerdp-shadow-sesman)" = active ] && [ "$(listeners)" = "0100007F:0D3C" ]' "exit $code"

# the administrator's own settings beside the server's certificate (the USB switch lives there):
# uninstall takes the certificate and keeps them
SHADOW_DIR=/home/tester/.config/freerdp/shadow
had_cert=$(ls "$SHADOW_DIR"/shadow.crt "$SHADOW_DIR"/shadow.key 2> /dev/null | wc -l)
as "mkdir -p $SHADOW_DIR && printf 'FREERDP_SHADOW_USB=off\n' > $SHADOW_DIR/shadow.conf"

# uninstall: everything it put here, the headless session too
as "$TOOL uninstall --end-sessions" > "$OUT/uninstall.log" 2>&1
code=$?
cat "$OUT/uninstall.log"
check "uninstall: exit 0" '[ $code = 0 ]' "exit $code"
check "uninstall keeps the administrator's shadow.conf and removes the server's certificate" \
    '[ "$had_cert" = 2 ] && [ "$(cat $SHADOW_DIR/shadow.conf 2> /dev/null)" = FREERDP_SHADOW_USB=off ] &&
     [ ! -e $SHADOW_DIR/shadow.crt ] && [ ! -e $SHADOW_DIR/shadow.key ] && grep -q "kept $SHADOW_DIR: shadow.conf" "$OUT/uninstall.log"' \
    "certificate files before: $had_cert; left: $(ls -A $SHADOW_DIR 2> /dev/null | tr '\n' ' ')"
# then its administrator removes it by hand, so the snapshot below sees everything else
as "rm -f $SHADOW_DIR/shadow.conf && rmdir --ignore-fail-on-non-empty $SHADOW_DIR /home/tester/.config/freerdp"
sleep 3
as "$TOOL doctor --json" > "$OUT/doctor-after.json" 2> /dev/null
code=$?
check "doctor after uninstall: not installed (exit 2)" \
    '[ $code = 2 ] && [ "$(status installed "$OUT/doctor-after.json")" = off ] && grep -q "\"installed\": false" "$OUT/doctor-after.json"' "exit $code"
snapshot > "$OUT/after.txt"
diff "$OUT/before.txt" "$OUT/after.txt" > "$OUT/left.diff"
check "nothing left behind: files, units, users, groups, ports, processes" '[ ! -s "$OUT/left.diff" ]' \
    "$(grep -c '^[<>]' "$OUT/left.diff") lines differ, see left.diff"
cat "$OUT/left.diff"

# ---- the session manager on a Unix socket (install --socket): no port, root and the group
# freerdp-sesman may open it, tester (who ran install) is put in it. Only with a server whose
# session manager has --socket; an older one is refused and nothing changes.
SOCK=/run/freerdp-sesman/sesman.socket
SESMAN_BIN=$(ls /home/tester/venv/lib/python3*/site-packages/rdp_kit_server/server/bin/freerdp-shadow-sesman)
can_open() {  # can_open <user>: that user can connect to the socket
    su "$1" -s /bin/sh -c "python3 -c 'import socket, sys; socket.socket(socket.AF_UNIX).connect(sys.argv[1])' $SOCK" 2> /dev/null
}
as "$TOOL install --mode headless --socket" > "$OUT/install-socket.log" 2>&1
code=$?
cat "$OUT/install-socket.log"
if ! "$SESMAN_BIN" --help 2>&1 | grep -q -- '--socket '; then
    check "socket: a server without --socket is refused, nothing installed" \
        '[ $code = 2 ] && grep -q "can.t listen on a socket yet" "$OUT/install-socket.log" && [ ! -e /var/lib/rdp-kit-server ] && [ ! -e /opt/freerdp-host ] && ! getent group freerdp-sesman > /dev/null' \
        "exit $code"
else
    check "socket: install exits 0, said the group and the ssh line" \
        '[ $code = 0 ] && grep -q "listening on $SOCK (group freerdp-sesman)" "$OUT/install-socket.log" && grep -q "ssh -L 13388:$SOCK " "$OUT/install-socket.log"' \
        "exit $code"
    check "socket: it listens on the socket, 0660 root:freerdp-sesman, and on no port" \
        '[ -S $SOCK ] && [ "$(stat -c "%a %U %G" $SOCK)" = "660 root freerdp-sesman" ] && [ -z "$(listeners)" ]' \
        "$(stat -c '%a %U %G' $SOCK 2> /dev/null); ports: $(listeners | tr '\n' ' ')"
    check "socket: tester is in freerdp-sesman" 'id -nG tester | grep -qw freerdp-sesman'
    as "$TOOL doctor --json" > "$OUT/doctor-socket.json" 2> /dev/null
    code=$?
    check "socket: doctor ok (port on the socket, firewall ok), nothing to fix" \
        '[ $code = 0 ] && [ "$(status port "$OUT/doctor-socket.json")" = ok ] && [ "$(status firewall "$OUT/doctor-socket.json")" = ok ]' \
        "exit $code"
    # who may open it: tester (in the group), not a local user outside it
    useradd -M -s /usr/sbin/nologin outsider 2> /dev/null
    check "socket: tester can open it, a local user outside the group cannot" \
        'can_open tester && ! can_open outsider'
    userdel outsider 2> /dev/null
    # a client session through the socket (FreeRDP's client takes a path for /v:), as root as above,
    # with the same waits as the session on the port: the session manager first starts tester's
    # headless GNOME (it took 102 s on the runner in run 46328089410), then the shadow server
    since=$(date '+%Y-%m-%d %H:%M:%S')
    shadow_now() { journalctl _UID=1000 _SYSTEMD_USER_UNIT=freerdp-sesman-shadow.service --since "$since" -o cat --no-pager 2> /dev/null; }
    WLOG_LEVEL=DEBUG WLOG_APPENDER=FILE WLOG_FILEAPPENDER_OUTPUT_FILE_PATH="$OUT" \
        WLOG_FILEAPPENDER_OUTPUT_FILE_NAME=session-socket.wlog DISPLAY=:99 \
        "$CLIENT" /v:"$SOCK" /u:tester /p:"$PW" /cert:ignore /sec:tls /size:1280x800 /gfx:AV1:on \
        > "$OUT/session-socket.out" 2>&1 &
    CPID=$!
    for _ in $(seq 150); do shadow_now | grep -q "is activated" && break; sleep 1; done
    as "WAYLAND_DISPLAY=wayland-0 DBUS_SESSION_BUS_ADDRESS=unix:path=$RUN/bus nohup foot sh -c 'while :; do date +%T.%N; sleep 0.2; done' > /tmp/foot-socket.log 2>&1 &"
    sleep 25
    frames=$(grep -c "Got GFX RDPGFX_CODECID_AV1" "$OUT/session-socket.wlog" 2> /dev/null || true)
    journalctl -u freerdp-shadow-sesman --since "$since" -o cat --no-pager > "$OUT/sesman-socket.log" 2>&1
    shadow_now > "$OUT/shadow-socket.log"
    check "socket: a client session through it, asking for AV1 first, holds and gets at least 20 AV1 frames" \
        'kill -0 $CPID && [ "${frames:-0}" -ge 20 ]' "$frames frames; sesman: $(tail -1 "$OUT/sesman-socket.log")"
    kill $CPID 2> /dev/null
    sleep 2
    as "$TOOL install --mode headless" > "$OUT/install-socket-again.log" 2>&1
    code=$?
    check "socket: an update without options keeps the socket (no port opened)" \
        '[ $code = 0 ] && [ -S $SOCK ] && [ -z "$(listeners)" ]' "exit $code; ports: $(listeners | tr '\n' ' ')"
    as "$TOOL uninstall --end-sessions" > "$OUT/uninstall-socket.log" 2>&1
    code=$?
    cat "$OUT/uninstall-socket.log"
    check "socket: uninstall exits 0, the socket, tester's membership and the group are gone" \
        '[ $code = 0 ] && [ ! -e $SOCK ] && ! getent group freerdp-sesman > /dev/null && grep -q "removed the group freerdp-sesman (no members left)" "$OUT/uninstall-socket.log"' \
        "exit $code"
    as "rm -f $SHADOW_DIR/shadow.conf; rmdir --ignore-fail-on-non-empty $SHADOW_DIR /home/tester/.config/freerdp" 2> /dev/null
    sleep 3
    snapshot > "$OUT/after-socket.txt"
    diff "$OUT/before.txt" "$OUT/after-socket.txt" > "$OUT/left-socket.diff"
    check "socket: nothing left behind" '[ ! -s "$OUT/left-socket.diff" ]' \
        "$(grep -c '^[<>]' "$OUT/left-socket.diff") lines differ, see left-socket.diff"
    cat "$OUT/left-socket.diff"
fi

# ---- the user unit: tester's own desktop session, no root (what a non-GNOME desktop gets, and
# --mode user-unit). tester's GNOME as the kit's own test starts it: linger, PipeWire, a headless
# shell on a virtual monitor.
loginctl enable-linger tester
for _ in $(seq 60); do [ -S $RUN/bus ] && break; sleep 1; done
asd() { as "export DBUS_SESSION_BUS_ADDRESS=unix:path=$RUN/bus; $*"; }
asd "systemctl --user start pipewire.socket pipewire.service wireplumber.service" > "$OUT/units.log" 2>&1
asd "systemd-run --user --unit=gnome-shell-test --setenv=XDG_SESSION_TYPE=wayland \
    gnome-shell --headless --virtual-monitor 1280x800" >> "$OUT/units.log" 2>&1
has_name() {
    asd "gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
        --method org.freedesktop.DBus.NameHasOwner $1" 2> /dev/null | grep -q true
}
for _ in $(seq 90); do has_name org.gnome.Mutter.RemoteDesktop && break; sleep 1; done
check "user unit: tester's GNOME is up" 'has_name org.gnome.Mutter.RemoteDesktop'
snapshot > "$OUT/before-user.txt"
asd "$TOOL install --mode user-unit" > "$OUT/install-user.log" 2>&1
code=$?
cat "$OUT/install-user.log"
check "user unit: install exits 0 and needs no sudo" \
    '[ $code = 0 ] && ! grep -q "administrator rights" "$OUT/install-user.log"' "exit $code"
for _ in $(seq 30); do [ -n "$(listeners)" ] && break; sleep 1; done
check "user unit: it runs as tester, on 127.0.0.1:3388 only" \
    '[ "$(asd "systemctl --user is-active freerdp-shadow")" = active ] && [ "$(listeners)" = "0100007F:0D3C" ] && [ ! -e /var/lib/rdp-kit-server ]' \
    "$(listeners | tr '\n' ' ')"
asd "$TOOL doctor --json" > "$OUT/doctor-user.json" 2> /dev/null
code=$?
check "user unit: doctor all ok" \
    '[ $code = 0 ] && [ "$(status installed "$OUT/doctor-user.json")" = ok ] && [ "$(status running "$OUT/doctor-user.json")" = ok ]' "exit $code"
WLOG_LEVEL=DEBUG WLOG_APPENDER=FILE WLOG_FILEAPPENDER_OUTPUT_FILE_PATH="$OUT" \
    WLOG_FILEAPPENDER_OUTPUT_FILE_NAME=session-user.wlog DISPLAY=:99 \
    "$CLIENT" /v:127.0.0.1:3388 /u:tester /p:"$PW" /cert:ignore /sec:tls /size:1280x800 /gfx:AV2:off \
    > "$OUT/session-user.out" 2>&1 &
CPID=$!
sleep 8
asd "WAYLAND_DISPLAY=wayland-0 nohup foot sh -c 'while :; do date +%T.%N; sleep 0.2; done' > /tmp/foot2.log 2>&1 &"
sleep 20
frames=$(grep -c "Got GFX RDPGFX_CODECID_HEVC" "$OUT/session-user.wlog" 2> /dev/null || true)
check "user unit: the client holds and gets at least 20 HEVC frames" 'kill -0 $CPID && [ "${frames:-0}" -ge 20 ]' "$frames frames"
kill $CPID 2> /dev/null
sleep 2
# --enable-camera with this no-root install: one sudo for the camera's system part, first (C3);
# the container has no v4l2loopback, so it stops there and nothing changes
asd "$TOOL install --mode user-unit --enable-camera" > "$OUT/install-user-camera.log" 2>&1
code=$?
check "user unit: --enable-camera asks for sudo for the camera only; without the module it stops, nothing changed" \
    '[ $code = 2 ] && grep -q "load v4l2loopback as .FreeRDP Camera." "$OUT/install-user-camera.log" &&
     grep -q "needs the v4l2loopback module" "$OUT/install-user-camera.log" && [ ! -e /var/lib/rdp-kit-server/camera ] &&
     [ ! -e /etc/modprobe.d/freerdp-camera.conf ]' "exit $code"

asd "$TOOL uninstall" > "$OUT/uninstall-user.log" 2>&1
code=$?
cat "$OUT/uninstall-user.log"
asd "$TOOL doctor --json" > "$OUT/doctor-user-after.json" 2> /dev/null
dcode=$?
check "user unit: uninstall exits 0, doctor says not installed" '[ $code = 0 ] && [ $dcode = 2 ]' "exit $code, doctor $dcode"
snapshot > "$OUT/after-user.txt"
diff "$OUT/before-user.txt" "$OUT/after-user.txt" > "$OUT/left-user.diff"
check "user unit: nothing left behind" '[ ! -s "$OUT/left-user.diff" ]' "$(grep -c '^[<>]' "$OUT/left-user.diff") lines differ"
cat "$OUT/left-user.diff"

# ---- --open-firewall on Linux (C9): ufw switched on in this container only (its own network
# namespace, NET_ADMIN given for it: the runner's own firewall is never touched); the rule for the
# bound address is there after install and gone after uninstall
if ufw --force enable > "$OUT/ufw-enable.log" 2>&1; then
    IP=$(hostname -I | awk '{print $1}')
    as "$TOOL install --mode sesman --bind $IP --open-firewall" > "$OUT/install-ufw.log" 2>&1
    code=$?
    ufw status > "$OUT/ufw-after-install.txt" 2>&1
    as "$TOOL uninstall" > "$OUT/uninstall-ufw.log" 2>&1
    ucode=$?
    ufw status > "$OUT/ufw-after-uninstall.txt" 2>&1
    check "firewall: --open-firewall lets port 3388 in on $IP (ufw); uninstall takes it out (C9)" \
        '[ $code = 0 ] && grep -q "ufw: letting port 3388 in" "$OUT/install-ufw.log" &&
         grep -q "^$IP 3388/tcp .*ALLOW" "$OUT/ufw-after-install.txt" && [ $ucode = 0 ] &&
         ! grep -q "3388" "$OUT/ufw-after-uninstall.txt"' "exit $code, uninstall $ucode"
    ufw --force disable > /dev/null 2>&1
else
    echo "INFO  firewall: ufw can't run in this container, the C9 check is skipped ($(tail -1 "$OUT/ufw-enable.log"))"
fi

echo "== $pass passed, $fail failed"
[ $fail = 0 ]
