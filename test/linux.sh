#!/bin/bash
# rdp-kit-server on Linux, in a throwaway container with systemd (never on this machine):
#
#   [OLD_WHEELS=<released wheels>] test/linux.sh <wheels folder> <kit Linux client .tar.xz> [out dir]
#
# Builds test/linux/Dockerfile and runs test/linux/inside.sh in it. Rootless podman here;
# PODMAN=<command> runs another (CI: a rootful one), RUN_OPTS=<options> adds options.
# BASE=<image>: another Debian in place of testing (debian:13; Ubuntu's image has a user 1000 already).
# The container has its own network namespace: its 127.0.0.1:3388 is not this machine's.
set -uo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
WHEELS=$(realpath "${1:?usage: $0 <wheels folder> <client .tar.xz> [out dir]}")
CLIENT=$(realpath "${2:?usage: $0 <wheels folder> <client .tar.xz> [out dir]}")
OUT=${3:-$HOME/tmp/rdp-kit-server-test/linux-$(date +%Y%m%d-%H%M%S)}
mkdir -p "$OUT"
OUT=$(realpath "$OUT")
PODMAN=${PODMAN:-podman}
read -r -a RUN_OPTS <<< "${RUN_OPTS:-}"
IMAGE=rdp-kit-server-linux-test
BUILD=()
if [ -n "${BASE:-}" ]; then
    BUILD=(--build-arg "BASE=$BASE")
    IMAGE=$IMAGE-$(basename "$BASE" | tr ':' '-')
fi
# OLD_WHEELS=<folder>: the released rdp-kit-server's wheels, for the safe update's rollback checks
OLD=()
[ -n "${OLD_WHEELS:-}" ] && OLD=(-v "$(realpath "$OLD_WHEELS")":/wheels-old:ro)
NAME=rdp-kit-server-linux-$$

echo "== test bed (test/linux/Dockerfile)"
$PODMAN build -q -t "$IMAGE" "${BUILD[@]}" "$HERE/linux" > "$OUT/image-build.log" 2>&1 ||
    { tail -20 "$OUT/image-build.log"; exit 1; }
# SYS_ADMIN, in the container's own namespaces: systemd gives the web gateway a user of its own (DynamicUser), which
# a container may not do without it ("Failed at step NAMESPACE"); a real computer may
$PODMAN run -d --name "$NAME" --hostname rdp-kit-server-test --systemd=always --cap-add SYS_ADMIN "${RUN_OPTS[@]}" \
    -v "$WHEELS":/wheels:ro -v "$CLIENT":/client.tar.xz:ro -v "$OUT":/out -v "$HERE/linux":/t:ro \
    "${OLD[@]}" "$IMAGE" > /dev/null || exit 1
$PODMAN exec "$NAME" bash /t/inside.sh
status=$?
$PODMAN rm -f "$NAME" > /dev/null 2>&1
echo "(logs in $OUT)"
exit $status
