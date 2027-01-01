#!/bin/bash
# rdp-kit-server on a macOS CI runner (thrown away afterwards; never on a Mac of yours):
#
#   test/macos.sh <folder with the macOS wheel> <the kit's client dir (holds bin/sdl-freerdp)> <out dir>
#
# The wheel into a venv, as uvx would take it; then install (through sudo, as a user runs it)
# -> doctor -> a login and a session of the kit's own client -> install again (the update) ->
# uninstall -> doctor says "not installed". Then the update from an install of the old id
# (org.freerdp.shadow): rdp-kit-server $OLD_VERSION from PyPI installs, this wheel's doctor
# names it, this wheel's install moves it to the new id (only the new daemon and agent are
# left), uninstall. Last, nothing left behind: the app, the plists, the logs, what launchd has
# loaded, listening ports, processes. The move is tested only once the bundled server has the
# new id (the kit's B5a): before that it is INFO.
# What the runner allows (the kit's test/mac-daemon.sh): Screen Recording is granted to
# /bin/bash, not to a program launchd starts, so the picture of the launchd agent is INFO
# here; the runner account's password cannot be set, so its own login is not tested: a second
# local account made for the test (sysadminctl) is refused with its right password, because the
# screen is the runner account's. Bash 3.2 (macOS's own) is enough.
# shellcheck disable=SC2024
set -u
WHEELS=$(cd "$1" && pwd); CLIENTDIR=$(cd "$2" && pwd); OUT=$3
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
CLIENT="$CLIENTDIR/bin/sdl-freerdp"
APP=/Applications/FreeRDP-Shadow.app
ME=$(id -u)
LEGACY=org.freerdp.shadow
OLD_VERSION=${OLD_VERSION:-20261129.1}  # the last rdp-kit-server with the old id
export PYTHONUTF8=1
fails=0
check() {  # check <name> <0|1> [detail]
    if [ "$2" = 1 ]; then echo "PASS  $1${3:+  ($3)}"; else echo "FAIL  $1${3:+  ($3)}"; fails=$((fails + 1)); fi
}
info() { echo "INFO  $1${2:+  ($2)}"; }
ok() { if eval "$1"; then echo 1; else echo 0; fi; }
listening() { nc -z 127.0.0.1 "$1" 2> /dev/null; }
snapshot() {
    {
        for p in "$APP" /Library/LaunchDaemons/$LEGACY.daemon.plist /Library/LaunchAgents/$LEGACY.agent.plist \
            "/Library/LaunchDaemons/$ID.daemon.plist" "/Library/LaunchAgents/$ID.agent.plist" \
            /var/log/freerdp-shadow "/Library/Application Support/rdp-kit-server"; do
            [ -e "$p" ] && echo "path $p"
        done
        sudo find /var/root/.config /var/root/Library/Application\ Support "/Library/Application Support" \
            "$HOME/.config" "$HOME/Library/Application Support" "$HOME/Library/Preferences" \
            -maxdepth 3 -iname '*freerdp*' 2> /dev/null | sed 's/^/path /'
        # what launchd has loaded; its "enabled"/"disabled" override lines ("label" => enabled)
        # are launchd's own database, kept apart below (launchctl has no way to drop one)
        sudo launchctl print system 2> /dev/null | grep -E "$LABELS" | grep -v '=>' |
            grep -oE "($LABELS)[A-Za-z.-]*" | sed 's/^/system /'
        launchctl print "gui/$ME" 2> /dev/null | grep -E "$LABELS" | grep -v '=>' |
            grep -oE "($LABELS)[A-Za-z.-]*" | sed 's/^/gui /'
        lsof -nP -iTCP:3388 -sTCP:LISTEN 2> /dev/null | awk 'NR > 1 {print "listen " $9}'
        pgrep -fl 'FreeRDP-Shadow|freerdp-shadow' 2> /dev/null | awk '{print "process " $2}'
        dscl . -list /Users | grep -v '^_' | sed 's/^/user /'
    } | sort -u
}

# the wheel, as uvx takes it
uv venv "$OUT/venv" > "$OUT/pip.log" 2>&1
uv pip install --python "$OUT/venv" --no-index --find-links "$WHEELS" rdp-kit-server >> "$OUT/pip.log" 2>&1
TOOL=$OUT/venv/bin/rdp-kit-server
check "the wheel installs, with the server inside" \
    "$(ok '[ -x "$(echo "$OUT"/venv/lib/python3*/site-packages/rdp_kit_server/server/FreeRDP-Shadow.app/Contents/MacOS/freerdp-shadow-cli)" ]')" \
    "$(tail -1 "$OUT/pip.log")"
# the bundled server's id: the labels are <id>.daemon and <id>.agent
ID=$(/usr/libexec/PlistBuddy -c "Print :CFBundleIdentifier" \
    "$(echo "$OUT"/venv/lib/python3*/site-packages/rdp_kit_server/server/FreeRDP-Shadow.app/Contents/Info.plist)")
echo "the bundled server's id: $ID"
LABELS="org\\.freerdp|$(echo "$ID" | sed 's/\./\\./g')"

# a second local account for the login (the runner's own has a password no one knows)
PW="kit-$(openssl rand -hex 8)"
if sudo sysadminctl -addUser kittest -fullName kittest -password "$PW" > "$OUT/adduser.log" 2>&1 &&
    id kittest > /dev/null 2>&1; then
    have_user=1
else
    have_user=0
    info "no second account on this runner: the login is not checked" "$(tail -1 "$OUT/adduser.log")"
fi

snapshot > "$OUT/before.txt"

"$TOOL" install > "$OUT/install.log" 2>&1
code=$?
cat "$OUT/install.log"
check "install: exit 0, and it said why it needs sudo" \
    "$(ok '[ $code = 0 ] && grep -q "needs administrator rights once" "$OUT/install.log"')" "exit $code"
check "install: the daemon is loaded" "$(ok 'sudo launchctl print system/$ID.daemon > /dev/null 2>&1')"
check "install: the app is root's and verifies" \
    "$(ok '[ "$(stat -f %Su "$APP/Contents/MacOS/freerdp-shadow-cli")" = root ] && codesign --verify --strict "$APP"')"
for _ in $(seq 30); do listening 3388 && break; sleep 1; done
if listening 3388; then
    check "install: it listens on 127.0.0.1:3388 only" \
        "$(ok '! lsof -nP -iTCP:3388 -sTCP:LISTEN | awk "NR > 1" | grep -qv "127.0.0.1:3388"')"
else
    info "the daemon does not listen: launchd's agent got no grant on this runner (the kit's mac-daemon.sh sees the same)"
fi

"$TOOL" doctor > "$OUT/doctor.txt" 2>&1
"$TOOL" doctor --json > "$OUT/doctor.json" 2> /dev/null
cat "$OUT/doctor.txt"
status() {  # status <check id> [doctor --json file]
    python3 -c "import json, sys; d = json.load(open(sys.argv[2], encoding='utf-8')); print(*[c['status'] for c in d['checks'] if c['id'] == sys.argv[1]])" \
        "$1" "${2:-$OUT/doctor.json}"
}
check "doctor: installed, running, version ok" \
    "$(ok '[ "$(status installed)" = ok ] && [ "$(status running)" = ok ] && [ "$(status version)" = ok ]')" \
    "$(status installed) $(status running) $(status version)"

# another local user, with the right password of their own account: refused, the screen is not theirs.
# Not /auth-only: over TLS that ends before the server has checked any password, so it passes with a wrong one
other_user() {  # other_user <tcp|quic> <address>
    [ $have_user = 1 ] || return
    local want log before after c told
    mkdir -p "$OUT/client-home"
    want="login as 'kittest' refused: this screen belongs to '$(id -un)'"
    log=$OUT/other-user-$1.wlog
    before=$(sudo grep -cF "$want" /var/log/freerdp-shadow/daemon.log)
    # a home of its own: over QUIC the client keeps its tickets in ~/.config/freerdp, which is not the server's to remove
    HOME="$OUT/client-home" XDG_CONFIG_HOME="$OUT/client-home/.config" \
        WLOG_LEVEL=DEBUG WLOG_APPENDER=FILE WLOG_FILEAPPENDER_OUTPUT_FILE_PATH="$OUT" \
        WLOG_FILEAPPENDER_OUTPUT_FILE_NAME="other-user-$1.wlog" "$CLIENT" "/v:$2:3388" /u:kittest "/p:$PW" \
        /cert:ignore /sec:tls /size:1280x720 "/transport:$1" > "$OUT/other-user-$1.out" 2>&1 &
    c=$!
    for _ in $(seq 20); do
        grep -q ERRINFO_SERVER_INSUFFICIENT_PRIVILEGES "$log" 2> /dev/null && break
        sleep 1
    done
    kill $c 2> /dev/null; wait $c 2> /dev/null
    after=$(sudo grep -cF "$want" /var/log/freerdp-shadow/daemon.log)
    told=$(grep -oE 'ERR(INFO|CONNECT)_[A-Z_]+' "$log" 2> /dev/null | sort -u | tr '\n' ' ')
    check "login over $1: another user is refused with their own right password, and told so" \
        "$(ok '[ "${after:-0}" -gt "${before:-0}" ] && ! grep -q "Got GFX" "$log" &&
               echo "$told" | grep -q ERRINFO_SERVER_INSUFFICIENT_PRIVILEGES')" "server's log: ${before:-0} -> ${after:-0}; client: ${told:-no word}"
}
if listening 3388; then other_user tcp 127.0.0.1; fi
info "NOT TESTED: the login of the screen's own user, over TCP and over QUIC: no one knows this runner account's password"

# install again, nothing to change: said so, the daemon's server left running (no restart; the
# product owner's live check of 20261202.1)
before_pid=$(pgrep -U 0 -f "^$APP/Contents/MacOS/freerdp-shadow-cli" | head -1)
"$TOOL" install > "$OUT/install-again.log" 2>&1
code=$?
after_pid=$(pgrep -U 0 -f "^$APP/Contents/MacOS/freerdp-shadow-cli" | head -1)
check "install again, nothing to change: exit 0, said so, the same server process" \
    "$(ok '[ $code = 0 ] && grep -q "Nothing to change: this server is already FreeRDP" "$OUT/install-again.log" &&
          ! grep -q updating "$OUT/install-again.log" && [ -n "$before_pid" ] && [ "$before_pid" = "$after_pid" ]')" \
    "exit $code; server process $before_pid -> $after_pid"

# item 9: doctor says the daemon's arguments in words; --raw gives its ProgramArguments
"$TOOL" doctor --raw > "$OUT/doctor-raw.log" 2>&1
"$TOOL" doctor > "$OUT/doctor-words.log" 2>&1
check "doctor: the start line in words, --raw the daemon's own arguments" \
    "$(ok 'grep -q "freerdp-shadow-cli.*/port:3388" "$OUT/doctor-raw.log" &&
           grep -q "settings: listens on this computer only (127.0.0.1), port 3388" "$OUT/doctor-words.log"')" \
    "$(head -1 "$OUT/doctor-raw.log")"

# status and restart (Boss Cong, 2026-12-02): status exit 0 while it runs; restart (launchctl kickstart -k)
# gives the daemon's server a new process, listening again
"$TOOL" status > "$OUT/status.log" 2>&1
code=$?
check "status: exit 0, running" "$(ok '[ $code = 0 ] && grep -q "a LaunchDaemon: running" "$OUT/status.log"')" "exit $code"
before_pid=$(pgrep -U 0 -f "^$APP/Contents/MacOS/freerdp-shadow-cli" | head -1)
"$TOOL" restart > "$OUT/restart.log" 2>&1
code=$?
after_pid=$(pgrep -U 0 -f "^$APP/Contents/MacOS/freerdp-shadow-cli" | head -1)
check "restart: exit 0, a new server process, listening again" \
    "$(ok '[ $code = 0 ] && [ -n "$after_pid" ] && [ "$before_pid" != "$after_pid" ] && listening 3388')" \
    "exit $code; server process $before_pid -> $after_pid"

# the switches (the product owner's v2): the daemon's arguments after the kit's own; --bind,
# --enable-udp, --open-firewall (the Application Firewall allows the server), then back
PLIST=/Library/LaunchDaemons/$ID.daemon.plist
daemon_args() {  # the daemon's arguments on one line, space-separated
    /usr/libexec/PlistBuddy -c "Print :ProgramArguments" "$PLIST" 2> /dev/null | sed -n 's/^ *//; /^[^{}]/p' | grep -v '^Array' | tr '\n' ' '
}
check "switches: HEVC offered plain (4:4:4 where the Mac can), after the kit's own options" \
    "$(ok 'daemon_args | grep -q -- "/gfx-hevc:on /gfx-avc420 -gfx-avc444"')" "$(daemon_args)"
IP=$(ipconfig getifaddr en0 || ipconfig getifaddr en1)
FW=/usr/libexec/ApplicationFirewall/socketfilterfw
"$TOOL" install --bind "127.0.0.1,$IP" --enable-udp --open-firewall > "$OUT/install-bind.log" 2>&1
code=$?
cat "$OUT/install-bind.log"
sleep 3
check "switches: --bind 127.0.0.1,$IP --enable-udp reach the daemon's arguments, listening on both" \
    "$(ok '[ $code = 0 ] && daemon_args | grep -q "/bind-address:127.0.0.1,$IP " && daemon_args | grep -q /multitransport &&
           netstat -anp tcp | grep LISTEN | grep -q "127.0.0.1.3388 " && netstat -anp tcp | grep LISTEN | grep -qF "$IP.3388 "')" \
    "exit $code; $(daemon_args)"
check "switches: --open-firewall: the Application Firewall lists the server" \
    "$(ok 'sudo $FW --listapps | grep -q "$APP/Contents/MacOS/freerdp-shadow-cli"')"
"$TOOL" install --bind 127.0.0.1 --disable-udp > "$OUT/install-back.log" 2>&1
code=$?
check "switches: back on 127.0.0.1 without UDP" \
    "$(ok '[ $code = 0 ] && ! daemon_args | grep -q "/bind-address:$IP" && ! daemon_args | grep -q /multitransport')" \
    "exit $code; $(daemon_args)"
# QUIC and WebTransport, for browsers with no gateway: one port with TCP, the pages, the address, the ready link
# at the end of install (its part under sudo reads root's certificates); an update keeps it; off takes it back
if "$APP/Contents/MacOS/freerdp-shadow-cli" /help 2>&1 | grep -q /quic-web; then
    "$TOOL" install --bind "$IP" --enable-quic > "$OUT/install-quic.log" 2>&1
    code=$?
    cat "$OUT/install-quic.log"
    check "quic: --enable-quic: the daemon's arguments" \
        "$(ok '[ $code = 0 ] && daemon_args | grep -qE " /quic /quic-web:https://[^ ]+ /quic-web-host:$IP "')" "exit $code; $(daemon_args)"
    if netstat -anp tcp | grep LISTEN | grep -qF "$IP.3388 "; then
        check "quic: its UDP socket on $IP:3388" "$(ok 'netstat -anp udp | grep -qF "$IP.3388 "')"
        check "quic: install prints the ready link, and its last line points to it" \
            "$(ok 'grep -qE "#wt=$IP:3388&hashes=[0-9a-f]{64}" "$OUT/install-quic.log" &&
                   [ "$(tail -1 "$OUT/install-quic.log")" = "Next: open the ready link above in a browser." ]')" "$(tail -1 "$OUT/install-quic.log")"
        sudo "$TOOL" link > "$OUT/link-sudo.log" 2>&1
        code=$?
        check "quic: sudo link prints it again" "$(ok '[ $code = 0 ] && grep -qE "#wt=$IP:3388&hashes=" "$OUT/link-sudo.log"')" "exit $code"
        other_user quic "$IP"
    else
        info "quic: the daemon does not listen on this runner: its socket and the link are not checked"
    fi
    "$TOOL" link > "$OUT/link.log" 2>&1
    code=$?
    check "quic: link without the rights says the exact command, and shows nothing of the certificates" \
        "$(ok '[ $code = 1 ] && grep -q "sudo .* link" "$OUT/link.log" && ! grep -qE "[0-9a-f]{64}" "$OUT/link.log"')" "exit $code"
    "$TOOL" doctor > "$OUT/doctor-quic.txt" 2>&1
    "$TOOL" install --disable-hevc > "$OUT/install-quic-kept.log" 2>&1
    code=$?
    check "quic: an update without the switch keeps it, and says first that it can't count these clients" \
        "$(ok '[ $code = 0 ] && daemon_args | grep -q " /quic /quic-web:https://" &&
               grep -q "Clients connected over QUIC can.t be counted here." "$OUT/install-quic-kept.log"')" "exit $code; $(daemon_args)"
    "$TOOL" install --bind 127.0.0.1 --enable-quic=off --enable-hevc > "$OUT/install-quic-off.log" 2>&1
    code=$?
    check "quic: off: out of the arguments, no UDP socket left" \
        "$(ok '[ $code = 0 ] && ! daemon_args | grep -q /quic && ! netstat -anp udp | grep -q "[.]3388 "')" "exit $code; $(daemon_args)"
else
    info "quic: the bundled server has no WebTransport, not checked"
fi
"$TOOL" install --udp > "$OUT/install-old-udp.log" 2>&1
code=$?
check "switches: the old --udp is refused (renamed --enable-udp)" \
    "$(ok '[ $code = 2 ] && grep -q "unrecognized arguments: --udp" "$OUT/install-old-udp.log"')" "exit $code"

"$TOOL" uninstall > "$OUT/uninstall.log" 2>&1
code=$?
cat "$OUT/uninstall.log"
check "uninstall: exit 0" "$(ok '[ $code = 0 ]')" "exit $code"
sleep 5
"$TOOL" doctor --json > "$OUT/doctor-after.json" 2> /dev/null
code=$?
check "doctor after uninstall: not installed (exit 2)" \
    "$(ok '[ $code = 2 ] && grep -q "\"installed\": false" "$OUT/doctor-after.json"')" "exit $code"

check "uninstall: the Application Firewall no longer lists the server" \
    "$(ok '! sudo $FW --listapps | grep -q "$APP/Contents/MacOS/freerdp-shadow-cli"')"

# the update from an install of the old id, by rdp-kit-server $OLD_VERSION from PyPI
if [ "$ID" = "$LEGACY" ]; then
    info "the bundled server still has the old id $LEGACY: the move is not tested (it comes with the kit's B5a)"
else
    uv venv "$OUT/venv-old" > "$OUT/pip-old.log" 2>&1
    uv pip install --python "$OUT/venv-old" "rdp-kit-server==$OLD_VERSION" >> "$OUT/pip-old.log" 2>&1
    "$OUT/venv-old/bin/rdp-kit-server" install > "$OUT/old-install.log" 2>&1
    code=$?
    check "move: rdp-kit-server $OLD_VERSION (PyPI) installs the old id" \
        "$(ok '[ $code = 0 ] && sudo launchctl print system/$LEGACY.daemon > /dev/null 2>&1')" "exit $code"
    "$TOOL" doctor --json > "$OUT/doctor-old.json" 2> /dev/null
    "$TOOL" doctor > "$OUT/doctor-old.txt" 2>&1
    check "move: this doctor names the older install" \
        "$(ok '[ "$(status running "$OUT/doctor-old.json")" = fix ] && grep -q "an older install ($LEGACY)" "$OUT/doctor-old.json"')" \
        "running $(status running "$OUT/doctor-old.json"): $(grep -m1 'older install' "$OUT/doctor-old.txt")"
    "$TOOL" install > "$OUT/move-install.log" 2>&1
    code=$?
    cat "$OUT/move-install.log"
    check "move: this install updates it (exit 0)" "$(ok '[ $code = 0 ] && grep -q updating "$OUT/move-install.log"')" "exit $code"
    check "move: the new daemon $ID.daemon is loaded" "$(ok 'sudo launchctl print system/$ID.daemon > /dev/null 2>&1')"
    check "move: no old daemon or agent loaded, their plists gone" \
        "$(ok '! sudo launchctl print system/$LEGACY.daemon > /dev/null 2>&1 &&
               ! launchctl print gui/$ME/$LEGACY.agent > /dev/null 2>&1 &&
               [ ! -e /Library/LaunchDaemons/$LEGACY.daemon.plist ] && [ ! -e /Library/LaunchAgents/$LEGACY.agent.plist ]')"
    for _ in $(seq 30); do listening 3388 && break; sleep 1; done
    "$TOOL" doctor --json > "$OUT/doctor-moved.json" 2> /dev/null
    check "move: doctor says running and the version ok" \
        "$(ok '[ "$(status running "$OUT/doctor-moved.json")" = ok ] && [ "$(status version "$OUT/doctor-moved.json")" = ok ]')" \
        "$(status running "$OUT/doctor-moved.json") $(status version "$OUT/doctor-moved.json")"
    "$TOOL" uninstall > "$OUT/move-uninstall.log" 2>&1
    code=$?
    check "move: uninstall (exit 0)" "$(ok '[ $code = 0 ]')" "exit $code"
    sleep 5
fi

snapshot > "$OUT/after.txt"
overrides() {
    { sudo launchctl print system; launchctl print "gui/$ME"; } 2> /dev/null | grep -E "$LABELS" | grep '=>'
}
overrides > "$OUT/launchd-overrides.txt"
[ -s "$OUT/launchd-overrides.txt" ] &&
    info "launchd keeps its override lines (the kit's install-daemon.sh runs launchctl enable; nothing loaded)" \
        "$(tr -s ' \t' ' ' < "$OUT/launchd-overrides.txt" | paste -sd ';' -)"
diff "$OUT/before.txt" "$OUT/after.txt" > "$OUT/left.diff"
check "nothing left behind: app, plists, logs, launchd, ports, processes" "$(ok '[ ! -s "$OUT/left.diff" ]')" \
    "$(grep -c '^[<>]' "$OUT/left.diff") lines differ"
cat "$OUT/left.diff"

[ $have_user = 1 ] && sudo sysadminctl -deleteUser kittest > /dev/null 2>&1
echo "== $fails failed"
[ $fails = 0 ]
