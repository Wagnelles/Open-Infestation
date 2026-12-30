#!/usr/bin/env bash
# Parallel suite runner (optimization item 2): the five test suites
# CONCURRENTLY (separate processes, per-invocation mktemp logs).
# The original sequential runner tools/run_suites.sh is preserved
# unchanged and remains the falsifier/mutant-protocol runner.
# Usage: tools/run_suites_parallel.sh [suite ...]
# Suites: assets engine sdl viewer blk0 (default: all five)
# All suites run to completion (no fail-fast); exit code is nonzero
# if any suite fails. Duplicate suite args are ignored (warning).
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

SUITES=""
for arg in "$@"; do
    case "$arg" in
        assets|engine|sdl|viewer|blk0)
            case " $SUITES " in
                *" $arg "*) echo "warning: duplicate suite ignored: $arg" >&2 ;;
                *) SUITES="$SUITES $arg" ;;
            esac
            ;;
        *) echo "unknown arg: $arg" >&2; exit 2 ;;
    esac
done
[ -z "$SUITES" ] && SUITES=" assets engine sdl viewer blk0"

declare -A LOGS PIDS
cleanup_logs() {
    local s
    for s in "${!LOGS[@]}"; do rm -f "${LOGS[$s]}"; done
}
trap cleanup_logs EXIT

for s in $SUITES; do
    f="$(suite_file "$s")"
    log="$(mktemp "${TMPDIR:-/tmp}/suites_${s}.XXXXXX.log")" || {
        echo "mktemp failed for suite $s" >&2; exit 2; }
    LOGS[$s]="$log"
    python3 -B "$f" > "$log" 2>&1 &
    PIDS[$s]=$!
    echo "=== SUITE: $s ($f) pid $! ==="
done

fail=0
for s in $SUITES; do
    wait "${PIDS[$s]}"; rc=$?
    if [ $rc -ne 0 ]; then
        echo "SUITE $s FAILED rc=$rc"
        fail=$((fail + 1))
    else
        echo "SUITE $s OK"
    fi
    grep -E "Ran [0-9]+ tests|^OK$|FAILED" "${LOGS[$s]}" | tail -3
done
cleanup_logs
trap - EXIT
if [ $fail -ne 0 ]; then
    echo "PARALLEL SUITES: $fail FAILED"
    exit 1
fi
echo "ALL SUITES OK"
exit 0
