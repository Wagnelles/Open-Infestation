#!/usr/bin/env bash
# Suite runner with RAM guard (added slice 545, owner-approved).
# Runs the five test suites SEQUENTIALLY (never parallel), with a
# `free -h` check before the engine suite and after all suites.
# Thresholds (16 GiB machine, MemAvailable in kB):
#   >= 2097152 (2 GiB)  -> proceed
#   >= 1048576 (1 GiB)  -> proceed, WARN
#   <  1048576          -> refuse heavy suites (engine/sdl), exit 3
# Usage: tools/run_suites.sh [--check-only] [suite ...]
# Suites: assets engine sdl viewer blk0 (default: all five, in order)
# Targeted single-test runs stay manual (protocol: targeted first),
# then run this script for the full sequence.
set -u
cd "$(dirname "$0")/.." || exit 2
export PYTHONDONTWRITEBYTECODE=1

ram_avail_kb() { awk '/^MemAvailable:/{print $2}' /proc/meminfo; }

ram_check() {
    local label="$1" avail_kb
    avail_kb="$(ram_avail_kb)"
    echo "--- RAM CHECK ($label): MemAvailable ${avail_kb} kB ---"
    free -h
    if [ "${avail_kb:-0}" -lt 1048576 ]; then
        echo "RAM GUARD: <1GiB available — refusing heavy suites (engine/sdl)"
        return 1
    elif [ "${avail_kb:-0}" -lt 2097152 ]; then
        echo "RAM GUARD: <2GiB available — WARN, proceeding"
        return 0
    fi
    echo "RAM GUARD: OK (>=2GiB available)"
    return 0
}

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

MODE="run"
SUITES=""
for arg in "$@"; do
    case "$arg" in
        --check-only) MODE="check" ;;
        assets|engine|sdl|viewer|blk0) SUITES="$SUITES $arg" ;;
        *) echo "unknown arg: $arg" >&2; exit 2 ;;
    esac
done
[ -z "$SUITES" ] && SUITES=" assets engine sdl viewer blk0"

if [ "$MODE" = "check" ]; then
    ram_check "before-engine (check-only)" || exit 3
    ram_check "after-suites (check-only)" || exit 3
    echo "RAM CHECK-ONLY: done"
    exit 0
fi

# shellcheck disable=SC2086
for s in $SUITES; do
    if [ "$s" = "engine" ] || [ "$s" = "sdl" ]; then
        # one guard check before the first heavy suite only
        if [ -z "${RAM_CHECKED:-}" ]; then
            RAM_CHECKED=1
            ram_check "before-engine" || exit 3
        fi
    fi
    run_suite "$s" || { rc=$?; ram_check "after-suites (early exit)" || true; exit $rc; }
done
ram_check "after-suites" || exit 3
echo "ALL SUITES OK"
exit 0
