#!/usr/bin/env sh
# Builds the USUM follower plugin.
#
#   ./build.sh             host unit tests, then the .3gx if devkitARM is installed
#   ./build.sh --host-only host unit tests only
set -eu
cd "$(dirname "$0")"

make host-test

if [ "${1:-}" = "--host-only" ]; then
    exit 0
fi
if [ -z "${DEVKITARM:-}" ]; then
    echo "warning: DEVKITARM is not set: skipped the .3gx build (host tests passed)." >&2
    exit 0
fi
make
ls -l USUMFollower.3gx
