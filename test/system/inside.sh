#!/bin/bash
# test/system-run.sh inside the system's container, as root. The image is bare on purpose: what our packages need has to
# be named by our own hint ("rdp-kit-server install") or by the app's README, and nothing else is installed before they
# are checked. Then session.py, as an ordinary user.
set -u
export LC_ALL=C.UTF-8 DEBIAN_FRONTEND=noninteractive
export UV_PYTHON_INSTALL_DIR=/pythons UV_PYTHON=3.12 UV_PYTHON_DOWNLOADS=never UV_PYTHON_PREFERENCE=only-managed
pass=0
fail=0
check() {  # check <name> <condition> [detail]
    if eval "$2"; then
        echo "PASS  $1${3:+  ($3)}"; pass=$((pass + 1))
    else
        echo "FAIL  $1${3:+  ($3)}"; fail=$((fail + 1))
    fi
}
stop() { echo "$1"; echo "RED: $pass passed, $((fail > 0 ? fail : 1)) failed"; exit 1; }
. /etc/os-release
echo "== $PRETTY_NAME, $(uname -m), $(ldd --version 2>&1 | head -1)"

# the system's own package tool, and only to install what somebody named
if command -v apt-get > /dev/null; then
    tool=apt; add() { apt-get install -y -q "$@"; }; apt-get update -q > /out/packages.log 2>&1
elif command -v dnf > /dev/null; then
    tool=dnf; add() { dnf -y -q install "$@"; }; : > /out/packages.log
elif command -v zypper > /dev/null; then
    tool=zypper; add() { zypper -q -n install "$@"; }; zypper -q -n --gpg-auto-import-keys refresh > /out/packages.log 2>&1
elif command -v pacman > /dev/null; then
    tool=pacman; add() { pacman -S --noconfirm --needed "$@"; }
    { pacman-key --init; pacman-key --populate; pacman -Syu --noconfirm; } > /out/packages.log 2>&1
else
    stop "no package tool we know"
fi
# the test's own user
command -v useradd > /dev/null || add shadow >> /out/packages.log 2>&1
useradd -m -s /bin/bash tester && echo "tester:system-test-pw" | chpasswd || stop "no test user"
python=$(ls -d /pythons/cpython-3.12*/bin/python3.12 | head -1)
as() {  # as <command>: as tester, with a clean environment that has uv. Small images have neither su nor setpriv
    "$python" - "$*" << 'EOF'
import os, pwd, sys
me = pwd.getpwnam("tester")
os.initgroups(me.pw_name, me.pw_gid)
os.setgid(me.pw_gid)
os.setuid(me.pw_uid)
os.chdir(me.pw_dir)
uv = {k: v for k, v in os.environ.items() if k.startswith("UV_")}
os.execve("/bin/bash", ["bash", "-c", sys.argv[1]], {
    **uv, "HOME": me.pw_dir, "USER": me.pw_name, "LOGNAME": me.pw_name, "LC_ALL": "C.UTF-8",
    "PATH": f"{me.pw_dir}/.local/bin:/usr/local/bin:/usr/bin:/bin"})
EOF
}

# our two packages: a folder's wheel of this processor, else PyPI's
for package in rdp-kit-server rdp-kit-client; do
    what=$(ls /wheels/"${package//-/_}"-*manylinux*_"$(uname -m)".whl 2> /dev/null | head -1)
    as "uv tool install -q '${what:-$package${RELEASE:+==$RELEASE}}'" || stop "$package could not be installed"
done
as "uv tool list" | grep '^rdp'
tools=/home/tester/.local/share/uv/tools
server=$(ls -d $tools/rdp-kit-server/lib/python3*/site-packages/rdp_kit_server/server)
client=$(ls -d $tools/rdp-kit-client/lib/python3*/site-packages/rdp_kit_client/client)
elf() { od -An -tu2 -j18 -N2 "$1" | tr -d ' '; }  # e_machine: 62 is x86-64, 183 arm64
check "the programs in the packages are made for this processor" \
    '[ "$(elf "$server/bin/freerdp-shadow-cli")" = "$(elf "$(command -v bash)")" ] &&
     [ "$(elf "$client/sdl-freerdp")" = "$(elf "$(command -v bash)")" ]'

# a bare system: install stops and names the packages. They go in exactly as it names them
lacks() { for program in "$@"; do ldd "$program" 2>&1 | grep -E "not found|not a dynamic"; done | sort -u; }
if [ -n "$(lacks "$server"/bin/*)" ]; then
    as "rdp-kit-server install --mode user-unit" > /out/hint.log 2>&1
    hint=$(sed -n 's/^ *sudo //p' /out/hint.log | head -1)
    check "install stops before it changes anything and names the packages for $tool" \
        '[[ "$hint" == "$tool "* ]] && grep -q "Nothing was changed" /out/hint.log' "${hint:-$(tail -3 /out/hint.log | tr '\n' ' ')}"
    read -r -a words <<< "$hint"
    if [ "${#words[@]}" -gt 2 ]; then
        add "${words[@]:2}" >> /out/packages.log 2>&1
        check "the system has every package of that command" '[ $? = 0 ]'
    fi
fi
# the app's README names what every desktop has and a bare system lacks: PulseAudio's library, and fontconfig with a
# font, without which the newest Pythons' Tk (9.0) opens no window
case $tool in apt) pulse=libpulse0;; dnf) pulse=pulseaudio-libs;; zypper) pulse=libpulse0;; pacman) pulse=libpulse;; esac
case $tool in apt) font=fonts-dejavu-core;; dnf) font=dejavu-sans-fonts;; zypper) font=dejavu-fonts;; pacman) font=ttf-dejavu;; esac
add $pulse fontconfig $font >> /out/packages.log 2>&1
[ -z "$LOSE" ] || find /usr/lib /usr/lib64 /lib -name "$LOSE*" -delete 2> /dev/null
check "the server's programs find every library" '[ -z "$(lacks "$server"/bin/*)" ]' "$(lacks "$server"/bin/* | tr -s '\t\n' ' ')"
check "the app's programs find every library" '[ -z "$(lacks "$client"/{sdl-freerdp,freerdp-session-hub})" ]' \
    "$(lacks "$client"/{sdl-freerdp,freerdp-session-hub} | tr -s '\t\n' ' ')"
[ $fail = 0 ] || stop "without them there is nothing more to try"

# the login: our server asks PAM's service "login", which every computer has and a few of these images lack
[ -e /etc/pam.d/login ] || [ -e /usr/lib/pam.d/login ] || {
    echo "NOTE  this image has no PAM service login; the test installs it"
    case $tool in apt) add login;; *) add util-linux;; esac >> /out/packages.log 2>&1
}
# a screen without a monitor, the test's own need: Xvfb. Red Hat 10 has no X server left but Xwayland, so there it is
# Xwayland in a Weston without a screen (EPEL's)
case $tool in
apt) add xvfb;;
zypper) add xorg-x11-server-Xvfb;;
pacman) add xorg-server-xvfb;;
dnf) add xorg-x11-server-Xvfb || { add epel-release && crb enable && add weston xorg-x11-server-Xwayland; };;
esac >> /out/packages.log 2>&1
command -v Xvfb Xwayland > /dev/null || stop "no virtual screen on this system: $(tail -2 /out/packages.log)"
as "$tools/rdp-kit-client/bin/python -X utf8 /t/session.py '$server' '$client' /out"
code=$?
while read -r word _; do
    case $word in PASS) pass=$((pass + 1));; FAIL) fail=$((fail + 1));; esac
done < /out/session.txt
[ $code = 0 ] || [ $fail -gt 0 ] || { echo "FAIL  session.py ended with $code"; fail=1; }
echo "$([ $fail = 0 ] && echo GREEN || echo RED): $pass passed, $fail failed"
[ $fail = 0 ]
