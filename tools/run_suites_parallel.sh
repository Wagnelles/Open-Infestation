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

# Phase 1 precondition (INTEGRATION_PLAN_DRAFT.md Phase 1): exact
# Ran-count assertions per requested suite. Exit 0 alone is NOT
# sufficient (fake-runner mutant: Ran=2 x5 exited 0 pre-hardening).
expected_count() {
    case "$1" in
        assets) echo 1717 ;;
        engine) echo 67 ;;
        sdl)    echo 19 ;;
        viewer) echo 6 ;;
        blk0)   echo 17 ;;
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

# Any tools/test_*.py NOT in the suite_file map FAILS the gate
# (split-off test files must never be silently excluded).
REG=" tools/test_assets.py tools/test_engine.py tools/test_sdl.py tools/test_viewer.py tools/test_blk0.py "
for tf in tools/test_*.py; do
    case "$REG" in
        *" $tf "*) ;;
        *) echo "UNREGISTERED test file: $tf (not in suite_file map)" >&2; exit 1 ;;
    esac
done

declare -A LOGS ELOGS PIDS
cleanup_logs() {
    local s
    for s in "${!LOGS[@]}"; do rm -f "${LOGS[$s]}"; done
    for s in "${!ELOGS[@]}"; do rm -f "${ELOGS[$s]}"; done
}
trap cleanup_logs EXIT

for s in $SUITES; do
    f="$(suite_file "$s")"
    log="$(mktemp "${TMPDIR:-/tmp}/suites_${s}.XXXXXX.log")" || {
        echo "mktemp failed for suite $s" >&2; exit 2; }
    LOGS[$s]="$log"
    elog="$(mktemp "${TMPDIR:-/tmp}/suites_${s}.XXXXXX.elog")" || {
        echo "mktemp failed for suite $s" >&2; exit 2; }
    ELOGS[$s]="$elog"
    python3 -B "$f" > "$log" 2> "$elog" &
    PIDS[$s]=$!
    echo "=== SUITE: $s ($f) pid $! ==="
done

fail=0
for s in $SUITES; do
    wait "${PIDS[$s]}"; rc=$?
    exp="$(expected_count "$s")"
    # Count parse: stderr ONLY (unbuffered unittest summary; buffered
    # stdout prints can spoof a trailing Ran line — falsifier mutant),
    # anchored, exactly ONE Ran line required.
    nran=$(grep -c -E '^Ran [0-9]+ tests?( |$)' "${ELOGS[$s]}" || true)
    ran=$(grep -E '^Ran [0-9]+ tests?( |$)' "${ELOGS[$s]}" | sed -E 's/^Ran ([0-9]+) tests?.*/\1/' | tail -1)
    if [ $rc -ne 0 ]; then
        echo "SUITE $s FAILED rc=$rc"
        fail=$((fail + 1))
    elif [ "$nran" != "1" ] || [ -z "$ran" ] || [ "$ran" != "$exp" ]; then
        echo "SUITE $s COUNT MISMATCH ran=${ran:-none} expected=$exp"
        fail=$((fail + 1))
    else
        echo "SUITE $s OK"
    fi
    grep -h -E "Ran [0-9]+ tests|^OK$|FAILED" "${LOGS[$s]}" "${ELOGS[$s]}" | tail -3
done
cleanup_logs
trap - EXIT
if [ $fail -ne 0 ]; then
    echo "PARALLEL SUITES: $fail FAILED"
    exit 1
fi
echo "ALL SUITES OK"
exit 0
