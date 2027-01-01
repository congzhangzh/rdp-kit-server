#!/bin/bash
# One system of .github/workflows/systems.yml: a container of it, and our server and our app in there.
#
#   test/system-run.sh <image> [out dir]
#
# WHEELS=<folder>   the two packages from there (a manylinux wheel of rdp-kit-server and one of rdp-kit-client); what
#                   the folder lacks comes from PyPI
# RELEASE=<number>  that release from PyPI; empty: the newest
# ENGINE=podman     podman in place of docker
# RUN_OPTS=<options> more options for its run command, such as --cpus 2
# LOSE=<library>    the control: that library is taken away once everything is installed (libXtst.so.6). Must end red
#
# The container has a network of its own and shares nothing with this computer: no port, screen, sound or device.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
image=${1:?usage: $0 <image> [out dir]}
out=${2:-$HOME/tmp/rdp-kit-server-test/system-$(basename "$image" | tr ':' '-')}
engine=${ENGINE:-docker}
mkdir -p "$out" && out=$(realpath "$out") && chmod 777 "$out"
uv=$(realpath "$(command -v uv)") || { echo "uv is needed here: it goes into the container"; exit 1; }
# uv's own Python, fetched once for all systems: AlmaLinux 9 has 3.9, which is too old for us, and a user of uv gets this
# one there too
pythons=${PYTHONS:-$HOME/tmp/rdp-kit-server-test/pythons}
"$uv" python install -q --install-dir "$pythons" 3.12 || exit 1
read -r -a options <<< "${RUN_OPTS:-}"
wheels=()
[ -n "${WHEELS:-}" ] && wheels=(-v "$(realpath "$WHEELS")":/wheels:ro)
name=rdp-kit-system-$$
trap '"$engine" rm -f "$name" > /dev/null 2>&1' EXIT
"$engine" run --rm --init "${options[@]}" --name "$name" --hostname system-test -e RELEASE="${RELEASE:-}" -e LOSE="${LOSE:-}" \
    -v "$uv":/usr/local/bin/uv:ro -v "$pythons":/pythons:ro -v "$here/system":/t:ro -v "$out":/out "${wheels[@]}" \
    "$image" timeout -k 10 "${PATIENCE:-900}" bash /t/inside.sh 2>&1 | tee "$out/log"
exit "${PIPESTATUS[0]}"
