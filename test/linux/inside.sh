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
        find /opt /etc /usr/local /var/lib/rdp-kit-server /var/lib/freerdp-shadow-sesman /run/freerdp-sesman /home/tester/.config/freerdp \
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

# the web gateway: on this computer's own addresses only, as a user of its own, for the web client's page only
web_ports() { awk '$4 == "0A" && $2 ~ /:0D3E$/ { print $2 }' /proc/net/tcp /proc/net/tcp6 | sort | tr '\n' ' '; }
WEB_PORTS="00000000000000000000000001000000:0D3E 0100007F:0D3E "
web_answer() {  # web_answer <origin>: the status the gateway gives a page
    python3 - "$1" << 'EOF'
import socket, sys
with socket.create_connection(("127.0.0.1", 3390), 10) as s:
    s.sendall(("GET / HTTP/1.1\r\nHost: 127.0.0.1:3390\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n"
               f"Sec-WebSocket-Protocol: binary\r\nOrigin: {sys.argv[1]}\r\n\r\n").encode("ascii"))
    print(s.recv(100).split()[1].decode("ascii"))
EOF
}
check "web gateway: on 127.0.0.1:3390 and [::1]:3390 only" '[ "$(web_ports)" = "$WEB_PORTS" ]' "$(web_ports)"
own=$(web_answer https://congzhangzh.github.io)
foreign=$(web_answer https://page.example)
check "web gateway: the web client's page is let in, another page isn't" '[ "$own" = 101 ] && [ "$foreign" = 403 ]' "$own, $foreign"
gateway_user=$(ps -C freerdp-web-gate -o uid= | tr -d ' ')
check "web gateway: it runs as a user of its own" '[ "${gateway_user:-0}" -ge 61184 ]' "uid $gateway_user"
check "web gateway: doctor ok" '[ "$(status web-gateway)" = ok ]'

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
shadow() { journalctl _UID=1000 _SYSTEMD_USER_UNIT=freerdp-sesman-shadow-gnome.service -o cat --no-pager 2> /dev/null; }
for _ in $(seq 150); do shadow | grep -q "is activated" && break; sleep 1; done
# something that changes on the screen, so frames keep coming
as "WAYLAND_DISPLAY=wayland-0 DBUS_SESSION_BUS_ADDRESS=unix:path=$RUN/bus nohup foot sh -c 'while :; do date +%T.%N; sleep 0.2; done' > /tmp/foot.log 2>&1 &"
sleep 25
frames=$(grep -c "Got GFX RDPGFX_CODECID_HEVC" "$OUT/session.wlog" 2> /dev/null || true)
# the idle test of install's update (C8) counts the accepted ends on the user's shadow socket:
# one per client while it is connected, and none once it has gone (the session manager keeps no
# lasting connection of its own); the captures are kept for the unit test
SHADOW_SOCK=$RUN/freerdp-sesman-shadow-gnome.sock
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
shadow_up=$(systemctl --user -M tester@ is-active freerdp-sesman-shadow-gnome 2> /dev/null)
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
     [ "$(systemctl --user -M tester@ is-active freerdp-sesman-shadow-gnome 2> /dev/null)" != active ]' \
    "$(grep "shadow server" "$OUT/install-again.log")"
check "install again: it says what changed since 20261130.13, from the release notes (C12)" \
    'grep -q "^What changed for you since 20261130.13:" "$OUT/install-again.log" &&
     grep -q -- "^  - --udp is now --enable-udp" "$OUT/install-again.log" && grep -q "^  - Our clients now get HEVC instead of AV1" "$OUT/install-again.log"' \
    "$(grep -A1 "What changed" "$OUT/install-again.log" | tail -1 | cut -c1-80)"

# the switches (the product owner's codec-switch-values v2): per codec, a ceiling, in the unit, kept
# by an update; --udp, --max-chroma and --max-bit-depth are gone
UNIT=/etc/systemd/system/freerdp-shadow-sesman.service
check "switches: HEVC offered by default, plain (the server's choice, 4:4:4 where it can), AV1 and AV2 at 4:4:4" \
    'grep -q "^ExecStart=.* -- /gfx-av1:profile:high /gfx-av2:profile:high /gfx-hevc:on " $UNIT' \
    "$(grep -o -- '-- .*' $UNIT | head -1)"
for gone in "--max-chroma 420" "--enable-av1=10" "--enable-hevc=420:10"; do
    as "$TOOL install --mode headless $gone" > "$OUT/install-refused.log" 2>&1
    code=$?
    check "switches: install $gone stops before anything, with the form that works" \
        '[ $code = 2 ] && grep -q -- "--enable-" "$OUT/install-refused.log" && ! grep -q "the FreeRDP shadow server" "$OUT/install-refused.log" && [ "$(listeners)" = "0100007F:0D3C" ]' \
        "exit $code: $(tail -1 "$OUT/install-refused.log")"
done
as "$TOOL install --mode headless --disable-hevc --enable-av1=420 --enable-av2=8:420" > "$OUT/install-switches.log" 2>&1
code=$?
check "switches: --disable-hevc --enable-av1=420 --enable-av2=8:420 reach the unit, and it listens again" \
    '[ $code = 0 ] && grep -q "^ExecStart=.* -- /gfx-av1:profile:low /gfx-av2:profile:low /gfx-hevc:off /gfx-avc420 -gfx-avc444" $UNIT && [ "$(listeners)" = "0100007F:0D3C" ]' \
    "exit $code"
as "$TOOL install --mode headless" > "$OUT/install-keeps.log" 2>&1
code=$?
check "switches: an install without them keeps them; nothing to change, so nothing restarted" \
    '[ $code = 0 ] && grep -q "/gfx-hevc:off" $UNIT && [ "$(listeners)" = "0100007F:0D3C" ] &&
     grep -q "Nothing to change: this server is already FreeRDP" "$OUT/install-keeps.log" &&
     ! grep -q updating "$OUT/install-keeps.log"' "exit $code"
as "$TOOL install --mode headless --enable-hevc=8:444" > "$OUT/install-hevc-back.log" 2>&1
check "switches: --enable-hevc=8:444 puts HEVC back, up to 4:4:4 and 8-bit; AV1 and AV2 keep 4:2:0" \
    'grep -q "/gfx-av1:profile:low /gfx-av2:profile:low /gfx-hevc:on /gfx-avc420 -gfx-avc444 /codec:hevc:bit-depth:8" $UNIT'
as "$TOOL install --mode headless --udp" > "$OUT/install-old-udp.log" 2>&1
code=$?
check "switches: the old --udp is refused, nothing done (renamed --enable-udp)" \
    '[ $code = 2 ] && grep -q "unrecognized arguments: --udp" "$OUT/install-old-udp.log" && [ "$(listeners)" = "0100007F:0D3C" ]' \
    "exit $code"
as "$TOOL doctor" > "$OUT/doctor-switches.txt" 2>&1
check "switches: doctor's Video line, each codec in words" \
    'grep -q "Video: HEVC up to 4:4:4, 8-bit; AV1 up to 4:2:0 (8-bit, or 10-bit when the app asks for it by name); AV2 up to 4:2:0 (8-bit, or 10-bit when the app asks for it by name)" "$OUT/doctor-switches.txt"' \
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

# --tcp-congestion (Linux session manager), BBR by default since 20261203: with a session manager that
# knows --tcp-congestion (the kit's next90 on) and tcp_bbr loaded on the runner (test.yml), the unit
# asks for bbr with nothing asked and the session manager logs bbr for a connection
if /opt/freerdp-host/bin/freerdp-shadow-sesman --help 2>&1 | grep -q -- "--tcp-congestion"; then
    as "$TOOL install --mode headless" > "$OUT/install-bbr.log" 2>&1
    code=$?
    since=$(date +%s)
    DISPLAY=:99 timeout 30 "$CLIENT" /v:127.0.0.1:3388 /u:tester /p:"$PW" /cert:ignore /sec:tls /auth-only \
        > "$OUT/bbr-auth.out" 2>&1
    sleep 2
    journalctl -u freerdp-shadow-sesman --since "@$since" -o cat --no-pager > "$OUT/sesman-bbr.log" 2>&1
    check "bbr: by default the unit has --tcp-congestion bbr, and the session manager logs bbr for a connection" \
        '[ $code = 0 ] && grep -q "freerdp-shadow-sesman --tcp-congestion bbr " $UNIT &&
         grep -q "TCP congestion control bbr (asked for bbr)" "$OUT/sesman-bbr.log"' \
        "exit $code; $(grep "TCP congestion" "$OUT/sesman-bbr.log" | tail -1)"
    as "$TOOL install --mode headless --tcp-congestion system" > "$OUT/install-bbr-off.log" 2>&1
    code=$?
    check "bbr: --tcp-congestion system takes it out of the unit" '[ $code = 0 ] && ! grep -q -- "--tcp-congestion" $UNIT'
    as "$TOOL install --mode headless --enable-bbr" > "$OUT/install-bbr-gone.log" 2>&1
    code=$?
    check "bbr: --enable-bbr is refused with the new form, the unit untouched" \
        '[ $code = 2 ] && grep -q -- "--enable-bbr is now --tcp-congestion bbr" "$OUT/install-bbr-gone.log" &&
         ! grep -q -- "--tcp-congestion" $UNIT' "exit $code"
    as "$TOOL install --mode headless --tcp-congestion bbr" > "$OUT/install-bbr-back.log" 2>&1  # as the checks below expect
else
    echo "INFO  bbr: this kit's session manager has no --tcp-congestion yet; the check runs from the next90 pin"
fi

# --enable-quic, and a browser is the first to connect (the product owner, 2026-12-22): UDP comes on with it, the
# session manager starts tester's server ahead of time (its GNOME runs since the session above), so install and link
# show the ready link although nobody has connected over TCP since; the kit's client then goes over QUIC at once
ip addr add 192.0.2.10/32 dev lo 2> /dev/null
ADDR=$(ip -4 -o addr show to 192.0.2.10 | grep -o 192.0.2.10 | head -1)
[ -n "$ADDR" ] || ADDR=$(ip -4 -o addr show scope global | awk '{sub("/.*", "", $4); print $4; exit}')
as "$TOOL install --mode headless --bind $ADDR --enable-quic" > "$OUT/install-first.log" 2>&1
code=$?
check "quic first: --enable-quic turns UDP on with it, and says so in one line" \
    '[ $code = 0 ] && [ "$(grep -c "QUIC shares UDP port 3388 with RDP.s own UDP, so that is on too" "$OUT/install-first.log")" = 1 ] &&
     grep -qE "freerdp-shadow-sesman .*--udp.* -- " $UNIT' "exit $code"
check "quic first: nobody has connected, and install ends with the ready link" \
    'grep -q "#wt=$ADDR:3388&hashes=" "$OUT/install-first.log" && [ "$(tail -1 "$OUT/install-first.log")" = "Next: open the ready link above in a browser." ]' \
    "$(tail -1 "$OUT/install-first.log" | cut -c1-120)"
as "$TOOL link" > "$OUT/link-first.log" 2>&1
code=$?
check "quic first: link shows it again" '[ $code = 0 ] && grep -q "#wt=$ADDR:3388&hashes=" "$OUT/link-first.log"' "exit $code"
WLOG_LEVEL=DEBUG WLOG_APPENDER=FILE WLOG_FILEAPPENDER_OUTPUT_FILE_PATH="$OUT" \
    WLOG_FILEAPPENDER_OUTPUT_FILE_NAME=quic-first.wlog DISPLAY=:99 timeout 20 \
    "$CLIENT" /v:"$ADDR":3388 /quic /u:tester /p:"$PW" /cert:ignore /sec:tls /size:1280x800 > "$OUT/quic-first-client.out" 2>&1
check "quic first: the first connection of all goes over QUIC, with a picture" \
    'grep -q "got QUIC" "$OUT/quic-first.wlog" && ! grep -q "got TCP" "$OUT/quic-first.wlog" && grep -q "Got GFX" "$OUT/quic-first.wlog"' \
    "$(grep -o "transport: asked.*" "$OUT/quic-first.wlog" | head -1); $(grep -c "Got GFX" "$OUT/quic-first.wlog") frames"
as "$TOOL install --mode headless --disable-udp" > "$OUT/install-tcp-first.log" 2>&1
check "quic first: with --disable-udp install says that TCP comes first, and the one command" \
    'grep -q "has to come over TCP; after it, the link works" "$OUT/install-tcp-first.log" &&
     [ "$(tail -1 "$OUT/install-tcp-first.log")" = "  uvx rdp-kit-server install --enable-udp" ]' \
    "$(tail -1 "$OUT/install-tcp-first.log" | cut -c1-120)"
as "$TOOL install --mode headless --enable-quic" > "$OUT/install-first-again.log" 2>&1
check "quic first: and a later --enable-quic leaves UDP off" '! grep -qE "freerdp-shadow-sesman .*--udp.* -- " $UNIT'
as "$TOOL install --mode headless --bind 127.0.0.1 --enable-quic=off" > "$OUT/install-first-off.log" 2>&1  # as before
check "quic first: =off takes it back" '! grep -q -- "--quic" $UNIT && [ "$(listeners)" = "0100007F:0D3C" ]'

# --enable-camera: the container has no v4l2loopback, so it stops before the session manager does
as "$TOOL install --mode headless --enable-camera" > "$OUT/install-camera.log" 2>&1
code=$?
check "camera: --enable-camera without the module stops at once: nothing written, still listening" \
    '[ $code = 2 ] && grep -q "needs the v4l2loopback module" "$OUT/install-camera.log" && [ ! -e /etc/modprobe.d/freerdp-camera.conf ] &&
     [ "$(systemctl is-active freerdp-shadow-sesman)" = active ] && [ "$(listeners)" = "0100007F:0D3C" ]' "exit $code"

# --enable-usb (the kit README's USB steps, done by the tool): a list is needed (no "all"); with
# vhci-hcd loaded on the runner (the job loads it; the container shares the kernel and can't load
# modules itself) the group, the member, the udev rule, the boot file and the unit's environment,
# and --disable-usb takes them back; without it, a refusal that changes nothing
as "$TOOL install --mode headless --enable-usb" > "$OUT/install-usb-bare.log" 2>&1
code=$?
check "usb: --enable-usb without a list stops (exit 2), says how to find vid:pid, nothing written" \
    '[ $code = 2 ] && grep -q "\`lsusb\` (Linux) or \`usbipd list\` (Windows) shows them" "$OUT/install-usb-bare.log" && [ ! -e /etc/udev/rules.d/70-freerdp-usb-host.rules ] &&
     ! grep -q FREERDP_SHADOW_USB $UNIT' "exit $code"
if [ -d /sys/module/vhci_hcd ]; then
    as "$TOOL install --mode headless --enable-usb=1D6B:0104,0781:5581" > "$OUT/install-usb.log" 2>&1
    code=$?
    check "usb: --enable-usb does the README's steps: group, member, rule, boot file, the unit's environment, recorded" \
        '[ $code = 0 ] && getent group freerdp-usb > /dev/null && id -nG tester | grep -qw freerdp-usb &&
         grep -q "chgrp freerdp-usb /sys%p/attach" /etc/udev/rules.d/70-freerdp-usb-host.rules &&
         grep -qx vhci-hcd /etc/modules-load.d/freerdp-usb.conf &&
         [ -x /usr/local/libexec/rdp-kit-server-usb-owner ] &&
         grep -q "rdp-kit-server-usb-owner" /etc/polkit-1/rules.d/49-rdp-kit-server-usb.rules &&
         grep -qx "Environment=FREERDP_SHADOW_USB=on" $UNIT && grep -qx "Environment=FREERDP_SHADOW_USB_ALLOW=1d6b:0104,0781:5581" $UNIT &&
         python3 -c "import json,sys; sys.exit(json.load(open(\"/var/lib/rdp-kit-server/install.json\"))[\"usb\"] != [\"1d6b:0104\", \"0781:5581\"])" &&
         [ "$(listeners)" = "0100007F:0D3C" ]' "exit $code"
    if /opt/freerdp-host/bin/freerdp-shadow-sesman --help 2>&1 | grep -q -- --usb-polkit-rule; then
        check "usb: the session manager is given the polkit rule and the exact fix (it tells a client once when a disk will ask for a password)" \
            'grep "^ExecStart=" $UNIT | grep -q -- "--usb-polkit-rule /etc/polkit-1/rules.d/49-rdp-kit-server-usb.rules --usb-polkit-fix \"[^\"]*install --enable-usb=1d6b:0104,0781:5581\""' \
            "$(grep "^ExecStart=" $UNIT)"
        rm /etc/polkit-1/rules.d/49-rdp-kit-server-usb.rules
        as "$TOOL install --mode headless --enable-usb=1d6b:0104,0781:5581" > "$OUT/install-usb-rule-back.log" 2>&1
        code=$?
        check "usb: the fix the server names puts a deleted polkit rule back" \
            '[ $code = 0 ] && [ -e /etc/polkit-1/rules.d/49-rdp-kit-server-usb.rules ]' "exit $code"
    fi
    as "$TOOL doctor" > "$OUT/doctor-usb.log" 2>&1
    check "usb: doctor names the list" 'grep -q "1d6b:0104, 0781:5581" "$OUT/doctor-usb.log"' \
        "$(grep -i usb "$OUT/doctor-usb.log" | head -2)"
    as "$TOOL install --mode headless" > "$OUT/install-usb-keeps.log" 2>&1
    check "usb: an install without the switch keeps it (nothing to change)" \
        'grep -qx "Environment=FREERDP_SHADOW_USB_ALLOW=1d6b:0104,0781:5581" $UNIT &&
         grep -q "Nothing to change" "$OUT/install-usb-keeps.log"' "$(tail -1 "$OUT/install-usb-keeps.log")"
    as "$TOOL install --mode headless --disable-usb" > "$OUT/install-usb-off.log" 2>&1
    code=$?
    check "usb: --disable-usb takes it all back: rule, boot file, polkit rule + helper, member, group, the unit's environment" \
        '[ $code = 0 ] && [ ! -e /etc/udev/rules.d/70-freerdp-usb-host.rules ] && [ ! -e /etc/modules-load.d/freerdp-usb.conf ] &&
         [ ! -e /etc/polkit-1/rules.d/49-rdp-kit-server-usb.rules ] && [ ! -e /usr/local/libexec/rdp-kit-server-usb-owner ] &&
         ! getent group freerdp-usb > /dev/null && ! grep -q FREERDP_SHADOW_USB $UNIT && [ "$(listeners)" = "0100007F:0D3C" ]' "exit $code"
else
    as "$TOOL install --mode headless --enable-usb=1d6b:0104" > "$OUT/install-usb.log" 2>&1
    code=$?
    check "usb: without vhci-hcd, --enable-usb stops at once: nothing written, still listening" \
        '[ $code = 2 ] && grep -q "needs the kernel module vhci-hcd" "$OUT/install-usb.log" &&
         [ ! -e /etc/udev/rules.d/70-freerdp-usb-host.rules ] && ! getent group freerdp-usb > /dev/null &&
         [ "$(listeners)" = "0100007F:0D3C" ]' "exit $code"
fi

# status and restart (Boss Cong, 2026-12-02): status read-only, exit 0 while it runs; restart starts the
# session manager again (a new MainPID), listening again
as "$TOOL status" > "$OUT/status.log" 2>&1
code=$?
check "status: exit 0, running, where it listens" \
    '[ $code = 0 ] && grep -q "session manager: running" "$OUT/status.log" && grep -q "listening on 127.0.0.1:3388" "$OUT/status.log"' \
    "exit $code; $(head -1 "$OUT/status.log")"
# item 9: doctor says the start line in words, --raw gives systemd's own ExecStart (the session manager)
as "$TOOL doctor --raw" > "$OUT/doctor-raw.log" 2>&1
as "$TOOL doctor" > "$OUT/doctor-words.log" 2>&1
check "doctor: the start line in words, --raw the session manager's own line" \
    'grep -q "freerdp-shadow-sesman .*--bind 127.0.0.1 --port 3388" "$OUT/doctor-raw.log" &&
     grep -q "settings: listens on this computer only (127.0.0.1), port 3388; video: " "$OUT/doctor-words.log" &&
     grep -q "the server is running under the session manager, and starts with the computer" "$OUT/doctor-words.log"' \
    "$(head -1 "$OUT/doctor-raw.log")"
pid_before=$(systemctl show -p MainPID --value freerdp-shadow-sesman)
as "$TOOL restart" > "$OUT/restart.log" 2>&1
code=$?
pid_after=$(systemctl show -p MainPID --value freerdp-shadow-sesman)
check "restart: exit 0, a new session manager process, listening again" \
    '[ $code = 0 ] && [ "$pid_before" != "$pid_after" ] && [ "$pid_after" != 0 ] && [ "$(listeners)" = "0100007F:0D3C" ] &&
     grep -q "Restarted: the server is running again" "$OUT/restart.log"' "exit $code; MainPID $pid_before -> $pid_after"

# several addresses (plan-sesman-multi-bind step c): the session manager listens on 127.0.0.1 and ::1, and
# waits for 192.0.2.99 (not on this host: --missing-address retry, its default); doctor and status say so
# from its journal (tester may read it here, as the first user of a desktop may: the group adm/systemd-journal)
usermod -aG systemd-journal tester 2> /dev/null
as "$TOOL install --mode sesman --bind 127.0.0.1,::1,192.0.2.99" > "$OUT/install-list.log" 2>&1
code=$?
sleep 7  # one retry of the session manager (every 5 s)
as "$TOOL doctor" > "$OUT/doctor-list.log" 2>&1
as "$TOOL status" > "$OUT/status-list.log" 2>&1
journalctl -u freerdp-shadow-sesman -n 40 -o cat --no-pager > "$OUT/sesman-list.log" 2>&1
check "several addresses: listening on 127.0.0.1 and ::1, waiting for 192.0.2.99; doctor and status say it" \
    '[ $code = 0 ] && [ "$(listeners | sort | tr "\n" " ")" = "00000000000000000000000001000000:0D3C 0100007F:0D3C " ] &&
     grep -q "freerdp-shadow-sesman --tcp-congestion bbr --bind 127.0.0.1,\[::1\],192.0.2.99 --port 3388 " /etc/systemd/system/freerdp-shadow-sesman.service &&
     grep -q "settings: listens on 127.0.0.1, \[::1\] and 192.0.2.99, port 3388" "$OUT/doctor-list.log" &&
     grep -q "192.0.2.99: waiting for the address to appear (the server retries every 5 s; the others already listen)" "$OUT/doctor-list.log" &&
     grep -q "is the network that owns 192.0.2.99 up? (ip -brief address)" "$OUT/doctor-list.log" &&
     grep -q "192.0.2.99: waiting for the address to appear" "$OUT/status-list.log" &&
     grep -q "listening on 127.0.0.1:3388, \[::1\]:3388 and 192.0.2.99:3388" "$OUT/status-list.log"' \
    "exit $code; $(listeners | tr '\n' ' '); $(grep -m1 waiting "$OUT/sesman-list.log")"
as "$TOOL install --mode sesman --bind 127.0.0.1" > "$OUT/install-list-back.log" 2>&1
code=$?
check "several addresses: back on 127.0.0.1 alone, the unit's line as before" \
    '[ $code = 0 ] && [ "$(listeners)" = "0100007F:0D3C" ] &&
     grep -q "freerdp-shadow-sesman --tcp-congestion bbr --bind 127.0.0.1 --port 3388 --headless-group" /etc/systemd/system/freerdp-shadow-sesman.service' \
    "exit $code; $(listeners | tr '\n' ' ')"
# the group was this test's own (install never adds it): out again, or the snapshots see it as left behind
gpasswd -d tester systemd-journal > /dev/null 2>&1

# RDP over QUIC (install --enable-quic; a kit whose session manager has --quic, 20261203.8 on), one port
# for all: bare --quic, the TCP port's UDP; without UDP (--disable-udp above, which is kept) the session
# manager starts each user's shadow server with /quic:3388 /quic-address:<its --bind>; a first TCP connection starts that server,
# then a client given only QUIC (nothing listens on TCP 3399) logs in and holds a session;
# --enable-quic=off takes it back
udp_on() { awk '$2 ~ /:0D3C$/ { print $2 }' /proc/net/udp /proc/net/udp6; }  # who holds UDP 3388
if /opt/freerdp-host/bin/freerdp-shadow-sesman --help 2>&1 | grep -q -- "--quic"; then
    as "$TOOL install --mode sesman --enable-quic" > "$OUT/install-quic.log" 2>&1
    code=$?
    as "$TOOL doctor" > "$OUT/doctor-quic.log" 2>&1
    as "$TOOL doctor --json" > "$OUT/doctor-quic.json" 2> /dev/null
    check "quic: install puts bare --quic (the one port) in the session manager's line and says so; the record keeps 3388" \
        '[ $code = 0 ] && grep -q "^ExecStart=.*freerdp-shadow-sesman .*--quic " $UNIT &&
         grep -q "It takes RDP over QUIC on UDP 3388 too, on 127.0.0.1, the one port with TCP" "$OUT/install-quic.log" &&
         grep -q "\"quic\": 3388" /var/lib/rdp-kit-server/install.json' \
        "exit $code; $(grep -o "freerdp-shadow-sesman .*" $UNIT | cut -c1-90)"
    check "quic: doctor says QUIC on UDP 3388 on 127.0.0.1, the one port, and warns that an SSH tunnel can't carry it" \
        '[ "$(status quic "$OUT/doctor-quic.json")" = ok ] && [ "$(status quic-tunnel "$OUT/doctor-quic.json")" = warn ] &&
         grep -q "QUIC on UDP 3388, on 127.0.0.1, the one port with TCP" "$OUT/doctor-quic.log"'
    # the user's server takes --quic when it starts again (the update stops an idle one, C8)
    systemctl --user -M tester@ stop freerdp-sesman-shadow-gnome 2> /dev/null
    DISPLAY=:99 timeout 30 "$CLIENT" /v:127.0.0.1:3388 /u:tester /p:"$PW" /cert:ignore /sec:tls /auth-only \
        > "$OUT/quic-first.out" 2>&1
    for _ in $(seq 30); do [ -n "$(udp_on)" ] && break; sleep 1; done
    qpid=$(systemctl --user -M tester@ show -p MainPID --value freerdp-sesman-shadow-gnome 2> /dev/null)
    check "quic: a first TCP connection starts tester's server with /quic:3388 /quic-address:127.0.0.1; it holds UDP 127.0.0.1:3388 only" \
        'tr "\0" " " < /proc/$qpid/cmdline | grep -q -- "/quic:3388 /quic-address:127.0.0.1" &&
         [ "$(udp_on | sort -u | tr "\n" " ")" = "0100007F:0D3C " ]' \
        "pid $qpid; $(udp_on | tr '\n' ' ')"
    as "WAYLAND_DISPLAY=wayland-0 DBUS_SESSION_BUS_ADDRESS=unix:path=$RUN/bus nohup foot sh -c 'while :; do date +%T.%N; sleep 0.2; done' > /tmp/foot-quic.log 2>&1 &"
    WLOG_LEVEL=DEBUG WLOG_APPENDER=FILE WLOG_FILEAPPENDER_OUTPUT_FILE_PATH="$OUT" \
        WLOG_FILEAPPENDER_OUTPUT_FILE_NAME=session-quic.wlog DISPLAY=:99 \
        "$CLIENT" /v:127.0.0.1:3399 /quic:3388 /u:tester /p:"$PW" /cert:ignore /sec:tls /size:1280x800 /gfx:AV2:off \
        > "$OUT/session-quic.out" 2>&1 &
    QPID=$!
    sleep 25
    qframes=$(grep -c "Got GFX RDPGFX_CODECID_HEVC" "$OUT/session-quic.wlog" 2> /dev/null || true)
    shadow > "$OUT/shadow-quic.log"
    check "quic: a client with QUIC alone (TCP 3399 dead) logs in and holds, at least 20 HEVC frames; the server logs RDP over QUIC" \
        'kill -0 $QPID && [ "${qframes:-0}" -ge 20 ] && grep -q "RDP over QUIC from 127.0.0.1" "$OUT/shadow-quic.log" &&
         grep -q "QUIC connection to 127.0.0.1:3388" "$OUT/session-quic.wlog"' \
        "$qframes frames; $(grep -o "QUIC connection to 127.0.0.1:3388[^,]*" "$OUT/session-quic.wlog" 2> /dev/null | head -1)"
    kill $QPID 2> /dev/null
    pkill -u tester -x foot 2> /dev/null
    sleep 5
    as "$TOOL install --mode sesman --enable-quic=off" > "$OUT/install-quic-off.log" 2>&1
    code=$?
    as "$TOOL doctor" > "$OUT/doctor-quic-off.log" 2>&1
    for _ in $(seq 10); do [ -z "$(udp_on)" ] && break; sleep 1; done
    check "quic: --enable-quic=off takes it out of the line and says so; doctor says QUIC: off; UDP 3388 is free once the idle server stopped" \
        '[ $code = 0 ] && ! grep -q -- "--quic" $UNIT && grep -q "== QUIC: off now" "$OUT/install-quic-off.log" &&
         grep -q "QUIC: off" "$OUT/doctor-quic-off.log" && [ -z "$(udp_on)" ]' \
        "exit $code; $(udp_on | tr '\n' ' ')"
else
    echo "INFO  quic: this kit's session manager has no --quic yet; the checks run from kit 20261203.8"
fi

# the administrator's own settings beside the server's certificate (the USB switch lives there):
# uninstall takes the certificate and keeps them
SHADOW_DIR=/home/tester/.config/freerdp/shadow
had_cert=$(ls "$SHADOW_DIR"/shadow.crt "$SHADOW_DIR"/shadow.key 2> /dev/null | wc -l)
as "mkdir -p $SHADOW_DIR && printf 'FREERDP_SHADOW_USB=off\n' > $SHADOW_DIR/shadow.conf"

# the folder systemd makes for the session manager's unit (StateDirectory=, its QUIC key) and never removes itself
STATE=/var/lib/freerdp-shadow-sesman
declares_state=$(grep -c "^StateDirectory=" $UNIT)
had_state=$(find $STATE -maxdepth 0 2> /dev/null | wc -l)

# uninstall: everything it put here, the headless session too
as "$TOOL uninstall --end-sessions" > "$OUT/uninstall.log" 2>&1
code=$?
as "$TOOL status" > "$OUT/status-none.log" 2>&1
status_none=$?
cat "$OUT/uninstall.log"
check "uninstall: exit 0" '[ $code = 0 ]' "exit $code"
if [ "$declares_state" -gt 0 ]; then
    check "uninstall: the session manager's folder in /var/lib was there before, and is gone" \
        '[ "$had_state" = 1 ] && [ ! -e $STATE ]' "there before: $had_state"
else
    echo "INFO  uninstall: this kit's session manager unit has no StateDirectory yet, so no folder to remove"
fi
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
check "status after uninstall: exit 4, nothing installed here" '[ $status_none = 4 ]' "exit $status_none"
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
    shadow_now() { journalctl _UID=1000 _SYSTEMD_USER_UNIT=freerdp-sesman-shadow-gnome.service --since "$since" -o cat --no-pager 2> /dev/null; }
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
own=$(web_answer https://congzhangzh.github.io)
foreign=$(web_answer https://page.example)
check "user unit: the web gateway runs as tester, for the web client's page only" \
    '[ "$(ps -C freerdp-web-gate -o uid= | tr -d " ")" = 1000 ] && [ "$(web_ports)" = "$WEB_PORTS" ] && [ "$own" = 101 ] && [ "$foreign" = 403 ]' \
    "$own, $foreign"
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
    as "$TOOL install --mode sesman --bind 127.0.0.1,$IP --open-firewall" > "$OUT/install-ufw.log" 2>&1
    code=$?
    ufw status > "$OUT/ufw-after-install.txt" 2>&1
    as "$TOOL uninstall" > "$OUT/uninstall-ufw.log" 2>&1
    ucode=$?
    ufw status > "$OUT/ufw-after-uninstall.txt" 2>&1
    check "firewall: --bind 127.0.0.1,$IP --open-firewall lets port 3388 in on $IP only (ufw); uninstall takes it out (C9)" \
        '[ $code = 0 ] && grep -q "ufw: letting port 3388 in" "$OUT/install-ufw.log" &&
         grep -q "^$IP 3388/tcp .*ALLOW" "$OUT/ufw-after-install.txt" && ! grep -q "^127.0.0.1 3388" "$OUT/ufw-after-install.txt" &&
         [ $ucode = 0 ] &&
         ! grep -q "3388" "$OUT/ufw-after-uninstall.txt"' "exit $code, uninstall $ucode"
    ufw --force disable > /dev/null 2>&1
else
    echo "INFO  firewall: ufw can't run in this container, the C9 check is skipped ($(tail -1 "$OUT/ufw-enable.log"))"
fi

# ---- the safe update (the release manager, 2026-12-02; Boss Cong: "I worry you will break it"): the
# released rdp-kit-server from PyPI (/wheels-old, test.yml downloads it) installs; this one's install
# --dry-run changes nothing (every path install touches, the groups, the server's PID and start time);
# the update keeps the old version; rollback --dry-run changes nothing; rollback brings the old one back,
# its unit and its record byte for byte, running and listening; rollback again goes forward; what the
# update (or a deny) took away comes back (a socket member, a firewall rule); with nothing kept, rollback
# refuses and changes nothing; uninstall leaves nothing, the kept version included
fingerprint() {  # fingerprint <file>: everything install may touch, and whether the server restarted
    {
        find /opt/freerdp-host /opt/freerdp-host.previous /etc/systemd/system/freerdp-shadow-sesman.service \
            /etc/systemd/system/freerdp-shadow-sesman.service.d /var/lib/rdp-kit-server /etc/modules-load.d \
            /etc/modprobe.d -xdev 2> /dev/null | sort | while read -r f; do
            if [ -f "$f" ]; then echo "$(stat -c '%a %U' "$f") $(sha256sum < "$f" | cut -c1-16) $f"
            else echo "$(stat -c '%a %U' "$f") dir $f"; fi
        done
        cat /etc/group /etc/gshadow
        systemctl show -p MainPID,ActiveEnterTimestamp,ExecMainStartTimestamp freerdp-shadow-sesman
        ufw status 2> /dev/null
    } > "$1"
}
sha() { sha256sum < "$1" | cut -d' ' -f1; }
manifest() { head -1 "$1/MANIFEST" | grep -oE '[0-9]{8}\.[0-9]+' | head -1; }
waitlisten() { for _ in $(seq 20); do [ -n "$(listeners)" ] && break; sleep 1; done; }
if ls /wheels-old/*.whl > /dev/null 2>&1; then
    snapshot > "$OUT/before-safe.txt"
    su - tester -c "python3 -m venv ~/venv-old && ~/venv-old/bin/pip install -q --no-index --find-links /wheels-old rdp-kit-server" \
        > "$OUT/pip-old.log" 2>&1
    OLD=/home/tester/venv-old/bin/rdp-kit-server
    OLDV=$(as "$OLD --version" | awk '{print $2}')
    # --max-chroma 420: the released version's switch, gone in this one; the update carries it per codec
    as "$OLD install --mode sesman --disable-av2 --max-chroma 420" > "$OUT/safe-install-old.log" 2>&1
    code=$?
    waitlisten
    OLD_FREERDP=$(manifest /opt/freerdp-host)
    cp /var/lib/rdp-kit-server/install.json "$OUT/safe-record-old.json"
    cp $UNIT "$OUT/safe-unit-old.service"
    check "safe update: the released rdp-kit-server $OLDV (PyPI) installs FreeRDP $OLD_FREERDP" \
        '[ $code = 0 ] && [ "$(systemctl is-active freerdp-shadow-sesman)" = active ]' "exit $code"

    fingerprint "$OUT/fp-1.txt"
    as "$TOOL install --mode sesman --disable-hevc --enable-av2 --dry-run" > "$OUT/safe-dry-run.log" 2>&1
    code=$?
    fingerprint "$OUT/fp-2.txt"
    cat "$OUT/safe-dry-run.log"
    check "safe update: install --dry-run (no root) changes nothing at all, the server not even restarted" \
        '[ $code = 0 ] && diff -q "$OUT/fp-1.txt" "$OUT/fp-2.txt" > /dev/null' "exit $code; $(diff "$OUT/fp-1.txt" "$OUT/fp-2.txt" | head -3 | tr '\n' ' ')"
    check "safe update: the dry run says the server, the unit's new line, the kept version and the way back" \
        'grep -q "^Dry run: nothing has been changed. This is what .install. would do:" "$OUT/safe-dry-run.log" &&
         grep -q "^1. Server: FreeRDP $OLD_FREERDP " "$OUT/safe-dry-run.log" && grep -q "^   +ExecStart=.*/gfx-hevc:off" "$OUT/safe-dry-run.log" &&
         grep -q "The version you have now is kept: .* rollback. brings it back." "$OUT/safe-dry-run.log" &&
         grep -q "^To do it, run the same command without --dry-run." "$OUT/safe-dry-run.log"'

    as "$TOOL install --mode sesman --disable-hevc --enable-av2" > "$OUT/safe-update.log" 2>&1
    code=$?
    waitlisten
    NEW_FREERDP=$(manifest /opt/freerdp-host)
    cp /var/lib/rdp-kit-server/install.json "$OUT/safe-record-new.json"
    check "safe update: the update keeps $OLD_FREERDP beside it, its unit and record byte for byte, and says so" \
        '[ $code = 0 ] && [ "$(manifest /opt/freerdp-host.previous)" = "$OLD_FREERDP" ] &&
         [ "$(sha /var/lib/rdp-kit-server/previous/install.json)" = "$(sha "$OUT/safe-record-old.json")" ] &&
         [ "$(sha /var/lib/rdp-kit-server/previous/freerdp-shadow-sesman.service)" = "$(sha "$OUT/safe-unit-old.service")" ] &&
         grep -q "The previous version (FreeRDP $OLD_FREERDP) is kept: .* rollback. brings it back." "$OUT/safe-update.log"' \
        "exit $code, now $NEW_FREERDP"
    # the bare --enable-av2 of this update puts AV2's ceiling back to its default (the product owner, (a))
    check "safe update: the released --max-chroma 420 is carried per codec (AV1 4:2:0), and said once" \
        'grep -q "^== Your --max-chroma 420 is now set per codec: --enable-hevc=420 --enable-av1=420 --enable-av2=420 (H.264 is 4:2:0 already)$" "$OUT/safe-update.log" &&
         grep -q "^ExecStart=.* -- /gfx-av1:profile:low /gfx-av2:profile:high /gfx-hevc:off /gfx-avc420 -gfx-avc444" $UNIT &&
         ! grep -q max_chroma /var/lib/rdp-kit-server/install.json' \
        "$(grep -o -- '-- .*' $UNIT | head -1)"
    as "$TOOL doctor --json" > "$OUT/safe-doctor.json" 2> /dev/null
    check "safe update: doctor names the version kept for the way back" '[ "$(status previous "$OUT/safe-doctor.json")" = info ]'

    fingerprint "$OUT/fp-3.txt"
    as "$TOOL rollback --dry-run" > "$OUT/safe-rollback-dry.log" 2>&1
    code=$?
    fingerprint "$OUT/fp-4.txt"
    check "safe update: rollback --dry-run changes nothing" \
        '[ $code = 0 ] && diff -q "$OUT/fp-3.txt" "$OUT/fp-4.txt" > /dev/null &&
         grep -q "^1. Server: FreeRDP $NEW_FREERDP .* → $OLD_FREERDP " "$OUT/safe-rollback-dry.log"' "exit $code"

    as "$TOOL rollback" > "$OUT/safe-rollback.log" 2>&1
    code=$?
    cat "$OUT/safe-rollback.log"
    waitlisten
    as "$TOOL doctor --json" > "$OUT/safe-doctor-back.json" 2> /dev/null
    check "safe update: rollback brings $OLD_FREERDP back, running and listening, its unit and its record byte for byte" \
        '[ $code = 0 ] && [ "$(manifest /opt/freerdp-host)" = "$OLD_FREERDP" ] &&
         [ "$(sha /var/lib/rdp-kit-server/install.json)" = "$(sha "$OUT/safe-record-old.json")" ] &&
         [ "$(sha $UNIT)" = "$(sha "$OUT/safe-unit-old.service")" ] &&
         [ "$(systemctl is-active freerdp-shadow-sesman)" = active ] && [ "$(listeners)" = "0100007F:0D3C" ] &&
         [ "$(status running "$OUT/safe-doctor-back.json")" = ok ] && [ "$(status port "$OUT/safe-doctor-back.json")" = ok ]' \
        "exit $code"
    as "$TOOL rollback" > "$OUT/safe-forward.log" 2>&1
    code=$?
    waitlisten
    check "safe update: rollback again goes forward to $NEW_FREERDP, exactly as the update left it" \
        '[ $code = 0 ] && [ "$(manifest /opt/freerdp-host)" = "$NEW_FREERDP" ] &&
         [ "$(sha /var/lib/rdp-kit-server/install.json)" = "$(sha "$OUT/safe-record-new.json")" ] &&
         [ "$(systemctl is-active freerdp-shadow-sesman)" = active ] && [ "$(listeners)" = "0100007F:0D3C" ]' \
        "exit $code"

    # a socket member taken away after the update (deny) comes back with the old version
    as "$TOOL uninstall" > "$OUT/safe-uninstall-1.log" 2>&1
    as "$OLD install --mode sesman --socket" > "$OUT/safe-install-old-socket.log" 2>&1
    as "$TOOL install --mode sesman" > "$OUT/safe-update-socket.log" 2>&1
    as "$TOOL deny tester" > "$OUT/safe-deny.log" 2>&1
    denied=$(id -nG tester | grep -cw freerdp-sesman)
    as "$TOOL rollback" > "$OUT/safe-rollback-socket.log" 2>&1
    code=$?
    check "safe update: a member the update side took away (deny tester) is back after rollback" \
        '[ $code = 0 ] && [ "$denied" = 0 ] && id -nG tester | grep -qw freerdp-sesman &&
         grep -q "Putting back what the update had turned off: tester in the group freerdp-sesman" "$OUT/safe-rollback-socket.log"' \
        "exit $code"
    as "$TOOL uninstall" > "$OUT/safe-uninstall-2.log" 2>&1

    # a firewall rule the update closed (it moved to 127.0.0.1) is opened again for the old address
    if ufw --force enable > /dev/null 2>&1; then
        IP=$(hostname -I | awk '{print $1}')
        as "$OLD install --mode sesman --bind $IP --open-firewall" > "$OUT/safe-install-old-ufw.log" 2>&1
        as "$TOOL install --mode sesman --bind 127.0.0.1" > "$OUT/safe-update-ufw.log" 2>&1
        ufw status > "$OUT/safe-ufw-updated.txt" 2>&1
        # more computers reach the old address: without a terminal to ask at, rollback stops and names --wider
        as "$TOOL rollback" > "$OUT/safe-rollback-asks.log" 2>&1
        code=$?
        ufw status > "$OUT/safe-ufw-asks.txt" 2>&1
        check "safe update: rollback to an address more computers reach stops without a yes (exit 5), and changes nothing" \
            '[ $code = 5 ] && grep -q -e "--wider" "$OUT/safe-rollback-asks.log" && cmp -s "$OUT/safe-ufw-updated.txt" "$OUT/safe-ufw-asks.txt"' \
            "exit $code"
        as "$TOOL rollback --wider" > "$OUT/safe-rollback-ufw.log" 2>&1
        code=$?
        ufw status > "$OUT/safe-ufw-back.txt" 2>&1
        check "safe update: the firewall rule the update closed is open again after rollback ($IP)" \
            '[ $code = 0 ] && ! grep -q "3388" "$OUT/safe-ufw-updated.txt" && grep -q "^$IP 3388/tcp .*ALLOW" "$OUT/safe-ufw-back.txt"' \
            "exit $code"
        as "$TOOL uninstall" > "$OUT/safe-uninstall-3.log" 2>&1
        ufw --force disable > /dev/null 2>&1
    else
        echo "INFO  safe update: ufw can't run in this container, the firewall re-apply check is skipped"
    fi

    # nothing kept: rollback refuses and changes nothing
    as "$TOOL install --mode sesman" > "$OUT/safe-install-fresh.log" 2>&1
    waitlisten
    fingerprint "$OUT/fp-5.txt"
    as "$TOOL rollback" > "$OUT/safe-rollback-none.log" 2>&1
    code=$?
    fingerprint "$OUT/fp-6.txt"
    check "safe update: with nothing kept, rollback refuses (exit 2) and changes nothing" \
        '[ $code = 2 ] && grep -q "There.s no previous version to go back to" "$OUT/safe-rollback-none.log" &&
         grep -q "Nothing was changed." "$OUT/safe-rollback-none.log" && diff -q "$OUT/fp-5.txt" "$OUT/fp-6.txt" > /dev/null' "exit $code"
    as "$TOOL install --mode sesman" > "$OUT/safe-update-again.log" 2>&1
    as "$TOOL uninstall" > "$OUT/safe-uninstall-4.log" 2>&1
    code=$?
    rm -rf /home/tester/venv-old
    snapshot > "$OUT/after-safe.txt"
    diff "$OUT/before-safe.txt" "$OUT/after-safe.txt" > "$OUT/left-safe.diff"
    check "safe update: uninstall leaves nothing, the kept version included" \
        '[ $code = 0 ] && [ ! -e /opt/freerdp-host.previous ] && [ ! -s "$OUT/left-safe.diff" ]' \
        "exit $code; $(grep -c '^[<>]' "$OUT/left-safe.diff") lines differ"
    cat "$OUT/left-safe.diff"
else
    echo "INFO  safe update: no /wheels-old (the released rdp-kit-server), the rollback checks are skipped"
fi

echo "== $pass passed, $fail failed"
[ $fail = 0 ]
