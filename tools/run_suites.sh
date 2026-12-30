#!/usr/bin/env bash
# Suite runner: the five test suites SEQUENTIALLY (never parallel).
# (RAM guard removed by owner direction, slice 656: the nvidia-drm
# slab leak is fixed and RAM has stayed healthy for many hours.)
# Usage: tools/run_suites.sh [suite ...]
# Suites: assets engine sdl viewer blk0 (default: all five, in order)
# Targeted single-test runs stay manual (protocol: targeted first),
# then run this script for the full sequence.
set -u
cd "$(dirname "$0")/.." || exit 2
export PYTHONDONTWRITEBYTECODE=1

suite_file() {
    case "$1" in
        assets) echo tools/test_assets.py ;;
        engine) echo tools/test_engine.py ;;
        sdl)    echo tools/test_sdl.py ;;
        viewer) echo tools/test_viewer.py ;;
        blk0)   echo tools/test_blk0.py ;;
        *) echo "" ;;
    esac
}

run_suite() {
    local name="$1" f rc
    f="$(suite_file "$name")"
    echo "=== SUITE: $name ($f) ==="
    python3 -B "$f" > "/tmp/suites_${name}.log" 2>&1
    rc=$?
    grep -E "Ran [0-9]+ tests|^OK$|FAILED" "/tmp/suites_${name}.log" | tail -3
    rm -f "/tmp/suites_${name}.log"
    if [ $rc -ne 0 ]; then
        echo "SUITE $name FAILED rc=$rc"
        return $rc
    fi
    echo "SUITE $name OK"
    return 0
}

SUITES=""
for arg in "$@"; do
    case "$arg" in
        assets|engine|sdl|viewer|blk0) SUITES="$SUITES $arg" ;;
        *) echo "unknown arg: $arg" >&2; exit 2 ;;
    esac
done
[ -z "$SUITES" ] && SUITES=" assets engine sdl viewer blk0"

# shellcheck disable=SC2086
for s in $SUITES; do
    run_suite "$s" || exit $?
done
echo "ALL SUITES OK"
exit 0
