#!/bin/bash
# rdp-kit-server on a macOS CI runner (thrown away afterwards; never on a Mac of yours):
#
#   test/macos.sh <folder with the macOS wheel> <the kit's client dir (holds bin/sdl-freerdp)> <out dir>
#
# The wheel into a venv, as uvx would take it; then install (through sudo, as a user runs it)
# -> doctor -> a login and a session of the kit's own client -> install again (the update) ->
# uninstall -> doctor says "not installed" -> nothing left behind: the app, the plists, the
# logs, what launchd has loaded, listening ports, processes.
# What the runner allows (the kit's test/mac-daemon.sh): Screen Recording is granted to
# /bin/bash, not to a program launchd starts, so the picture of the launchd agent is INFO
# here; the runner account's password cannot be set, so the login is a second local account
# made for the test (sysadminctl). Bash 3.2 (macOS's own) is enough.
# shellcheck disable=SC2024
set -u
WHEELS=$(cd "$1" && pwd); CLIENTDIR=$(cd "$2" && pwd); OUT=$3
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
CLIENT="$CLIENTDIR/bin/sdl-freerdp"
APP=/Applications/FreeRDP-Shadow.app
ME=$(id -u)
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
        for p in "$APP" /Library/LaunchDaemons/org.freerdp.shadow.daemon.plist \
            /Library/LaunchAgents/org.freerdp.shadow.agent.plist /var/log/freerdp-shadow \
            "/Library/Application Support/rdp-kit-server"; do
            [ -e "$p" ] && echo "path $p"
        done
        sudo find /var/root/.config /var/root/Library/Application\ Support "/Library/Application Support" \
            "$HOME/.config" "$HOME/Library/Application Support" "$HOME/Library/Preferences" \
            -maxdepth 3 -iname '*freerdp*' 2> /dev/null | sed 's/^/path /'
        # what launchd has loaded; its "enabled"/"disabled" override lines ("label" => enabled)
        # are launchd's own database, kept apart below (launchctl has no way to drop one)
        sudo launchctl print system 2> /dev/null | grep 'org\.freerdp' | grep -v '=>' |
            grep -o 'org\.freerdp[A-Za-z.]*' | sed 's/^/system /'
        launchctl print "gui/$ME" 2> /dev/null | grep 'org\.freerdp' | grep -v '=>' |
            grep -o 'org\.freerdp[A-Za-z.]*' | sed 's/^/gui /'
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
check "install: the daemon is loaded" "$(ok 'sudo launchctl print system/org.freerdp.shadow.daemon > /dev/null 2>&1')"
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
status() { python3 -c "import json; d=json.load(open('$OUT/doctor.json', encoding='utf-8')); print(*[c['status'] for c in d['checks'] if c['id']=='$1'])"; }
check "doctor: installed, running, version ok" \
    "$(ok '[ "$(status installed)" = ok ] && [ "$(status running)" = ok ] && [ "$(status version)" = ok ]')" \
    "$(status installed) $(status running) $(status version)"

if [ $have_user = 1 ] && listening 3388; then
    WLOG_LEVEL=DEBUG WLOG_APPENDER=FILE WLOG_FILEAPPENDER_OUTPUT_FILE_PATH="$OUT" \
        WLOG_FILEAPPENDER_OUTPUT_FILE_NAME=auth.wlog "$CLIENT" /v:127.0.0.1:3388 /u:kittest /p:"$PW" \
        /cert:ignore /sec:tls /auth-only > "$OUT/auth.out" 2>&1
    said=$(grep -oE "Authentication only, exit status [A-Z_]+" "$OUT/auth.wlog" 2> /dev/null | tail -1)
    check "session: kittest logs in (PAM, the Mac's own accounts)" "$(ok '[ "${said##* }" = SUCCESS ]')" "${said:-no word}"
    ( sleep 4; open -a Calculator; sleep 4; osascript -e 'quit app "Calculator"' ) > /dev/null 2>&1 &
    WLOG_LEVEL=DEBUG WLOG_APPENDER=FILE WLOG_FILEAPPENDER_OUTPUT_FILE_PATH="$OUT" \
        WLOG_FILEAPPENDER_OUTPUT_FILE_NAME=session.wlog "$CLIENT" /v:127.0.0.1:3388 /u:kittest /p:"$PW" \
        /cert:ignore /sec:tls /size:1280x720 /gfx:AV2:off > "$OUT/session.out" 2>&1 &
    c=$!
    sleep 15
    frames=$(grep -c "Got GFX RDPGFX_CODECID_AV1" "$OUT/session.wlog" 2> /dev/null)
    held=$(ok 'kill -0 $c 2> /dev/null')
    info "session through launchd's agent: held=$held, ${frames:-0} AV1 frames (its picture needs the grant)"
    kill $c 2> /dev/null; sleep 2
fi

"$TOOL" install > "$OUT/install-again.log" 2>&1
code=$?
check "install again (an update): exit 0" "$(ok '[ $code = 0 ] && grep -q updating "$OUT/install-again.log"')" "exit $code"

"$TOOL" uninstall > "$OUT/uninstall.log" 2>&1
code=$?
cat "$OUT/uninstall.log"
check "uninstall: exit 0" "$(ok '[ $code = 0 ]')" "exit $code"
sleep 5
"$TOOL" doctor --json > "$OUT/doctor-after.json" 2> /dev/null
code=$?
check "doctor after uninstall: not installed (exit 2)" \
    "$(ok '[ $code = 2 ] && grep -q "\"installed\": false" "$OUT/doctor-after.json"')" "exit $code"
snapshot > "$OUT/after.txt"
overrides() {
    { sudo launchctl print system; launchctl print "gui/$ME"; } 2> /dev/null | grep 'org\.freerdp' | grep '=>'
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
