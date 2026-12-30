# Tool-time optimizations — final list (hostile-tested)

Status: every item below was attacked by fresh read-only falsifier subagents
(17 audits total across the optimization claims, the fixes, and the C/Rust
question). Items marked *survived* have a proved-safe specification; items
marked *dropped* are settled as not worth it. Nothing here is implemented
yet — implementation happens only on owner order, one item per slice, each
with its own falsifier audit.

Baseline facts (measured): 52h of tool time over ~880 slices; per-slice tool
time ~150–180s (lead full suites ~75s + falsifier runs/wait ~45–70s +
probes ~20s). Suites today: assets ~7s (927 tests), engine ~35s (66), SDL
~28s (19), viewer ~3s (6), blk0 ~0.01s (17); full run ~75–90s on this
20-thread machine, effectively ~1 core busy (sequential by design).

## 1. Cache the PNG sprite encodes — SURVIVED (4 falsifier rounds)

Memoize `cbmp_to_png_bytes` (`tools/assets.py:43939`) with a **domain-gated**
design:

- Fast path only when ALL hold: `type(width) is int`, `type(height) is int`,
  `type(variant) is str` and variant in `("plain", "rowtable")`,
  `type(pixels) in (bytes, bytearray)`, `type(palette) in (bytes, bytearray)`,
  and `len(pixels) == width * height`.
- Key = `(bytes(pixels), width, height, variant, bytes(palette))`.
- Returns are always fresh `(w, h, list(rows), ch)` copies — never the
  cached tuple or rows list. (Row elements are always immutable `bytes`:
  the body appends `bytes(row)` at `tools/assets.py:43952,43961`.)
- Cache byte-capped at ≥96MiB counting keys+results, LRU eviction; an entry
  that alone exceeds the cap is never stored. Exceptions are never cached.
- Everything outside the gate falls through to the original uncached body,
  so exotic-input behavior (float dims, list pixels, subclasses, …) is
  identical by construction.

Why: the encoder is pure, and 1,370 calls per engine-suite run hit only
~110 unique sprites (92% repeats). Expected: engine ~35s → ~12–15s; the SDL
suite is PNG-heavy too and gains as well. Cache hit measured ~1.4µs vs
~11ms compute at 256².

Rounds survived: naive memo (falsified) → validate-then-key (falsified:
float dims coalesce with int keys) → domain gate (mechanism survived;
pseudocode return-shape defects corrected) → final spec (VERIFIED, 59
executed parity checks, 0 fails).

## 2. Run the five suites in parallel — SURVIVED

At checkpoints, run the five suites concurrently (separate processes,
tempdir-isolated) instead of sequentially (`tools/run_suites.sh`, currently
sequential-only). Requirements folded in from falsification:

- Per-invocation unique log file (`mktemp`), replacing the fixed
  `/tmp/suites_<name>.log` (`tools/run_suites.sh:28,30,31`) — two concurrent
  runner invocations otherwise clobber each other's evidence (proved).
- Per-suite exit-code collection: a naive parallel `wait` hides failures
  (proved); any suite failure must make the runner exit nonzero.
- Falsifier/mutant protocol stays sequential (copy isolation).
- No intra-suite test sharding (shared class state risk, little gain).

Evidence: all five suites concurrently green, 42s wall under load vs ~75s
sequential. Combined with item 1, checkpoint full run ≈15s wall.

## 3. Hybrid suite cadence — SURVIVED AS FIXED (adopted)

Per ordinary slice: targeted test + assets suite (~7s). The full five suites
run at checkpoints (every 10 slices, pre-commit) and on shared-code slices.

Sharpened definition of *shared-code slice* (the fix): any slice editing a
symbol referenced (directly or transitively) by another suite's code —
i.e. **any helper the engine/viewer/SDL code calls**, regardless of which
file it lives in — or **any edit to an existing helper** instead of
appending a new one.

Why the fix: the original wording ("append-only + whole-module import is
safe") was falsified with an executed mutant — `lock_init_timer`
(`tools/assets.py:1944`, consumed at `tools/engine.py:175`, pinned only in
engine tests) passes all 927 assets tests while failing the engine suite.
The consumption-graph definition plus the pins in item 4 close that hole
(both historical mutants executed-dead against the fix). Residual: the
classification is still human judgment (no mechanical checker exists);
credible slip paths were identified but not executed — a mechanical
diff-symbol ∩ cross-suite-reference checker is optional future hardening.

## 4. Build the SDL binary once per suite run — SURVIVED

Build `tools/engine_sdl` once per SDL suite run (`setUpClass`, class-scoped
tempdir) instead of recompiling per test (19 × ~0.106s ≈ 2s). Verified:
exactly two build sites exist (`tools/test_sdl.py:37-43` inline and
`:63-69` helper), byte-identical flags; one binary serves all argv modes;
shared-vs-fresh builds produce byte-identical output (executed probe).
Minor gain; optional polish. Note: build-failure reporting becomes one
class-level error instead of 19 per-test failures.

## 5. Cap falsifier suite runs — SURVIVED AS FIXED

Falsifier audits run targeted + assets spot-check by default, widening to
full suites exactly when the slice meets item 3's sharpened shared-code
definition. (As originally worded — "shared code" by touched files — it was
falsified by the same `lock_init_timer` mutant class; the consumption-graph
definition is the fix, shared with item 3.)

## 6. Measure before/after interleaved — SURVIVED AS REFINED

For every optimization above, prove the gain by measurement:

- Keep both versions runnable (pre-change copies by the named-files
  technique under `/tmp`, run by path from repo root).
- Profiler OFF while timing (cProfile inflates the engine suite ~30% —
  profile separately, never for timing).
- Discard 1 warm-up run; then alternate old/new runs (A/B/A/B…, ≥3 samples
  per side) back-to-back in one session; compare per-side **medians**.
- Report bands: <25% difference = noise/unproven; 1.25–2× = likely, not
  proven; ≥2× = proven.

Why interleaved: plain one-time baselines were falsified — same-code
medians drifted +5.6% between blocks under load while recorded load/RAM
fields showed nothing (thermal zone sat at 96–97°C). Interleaving makes
drift hit both sides symmetrically: live null experiment (same suite as
A and B) agreed within 0.4%; worst-case hostile confound stack measured
1.73×, below the 2× bar. Profiler-off remains discipline-only (the runner
records no timings), quantitatively bounded by that stack.

## 7. Drop `-B` for lead runs — DROPPED

Letting Python write `__pycache__` for lead runs was falsified: timestamp
validation is mtime(seconds)+size (`tools/assets.py` header proof), so an
equal-size edit within the same mtime-second silently serves stale bytecode
(executed playground reproducer). Real edits minutes apart are safe, but
"our splices always change size" is unenforced hope, and silent old-code
runs are the worst failure mode (tests pass on code you didn't test).
Gain is only ~0.3–0.5s per targeted run. Keep `-B` everywhere.

## 8. Overlap probing during falsifier waits — SURVIVED AS REWORDED

While `wait_agent` blocks on a falsifier, do the next slice's read-only
probing (bounded objdump/grep/read to stdout). The honest claim:
probing writes no repo artifacts, and its only risk is bounded rework if a
probe is misread — caught by the mandatory post-model falsifier + delta
loop before any slice closes. Evidence: across 52 commits / ~880 slices,
every caught defect was fixed intra-slice pre-commit (git shows exactly one
commit per fixed subject); zero closure escapes. (The stronger original
wording — "no risk / protected before modelling" — was falsified: the audit
runs after modelling, so misreads cost rework, never wrong closures.
Unaudited slices may sit in a checkpoint commit only when explicitly flagged
"audit pending", as slice 883 was.)

## Settled non-items

- **C/Rust rewrite — no.** Hostile measurement: hot loops really are
  100–300× faster natively, but 92% of PNG work is repeats (cache captures
  it) and small Python fixes (precomputed-table joins ~7.7×, slice-insert
  ~35× vs genexpr) capture ~85–95% of the remaining native win. Residual
  ≈4–5% per slice (≤~2.2h per 1,000 slices vs the plan) cannot repay
  ≥100h to port ~46k lines + 1,034 tests into a second implementation that
  drifts while formats still change. (Optional micro-win if ever wanted:
  a ~20-line C helper for crc16 via ctypes — not a harness rewrite.)
- **Intra-suite test sharding — no.** Parallel suites (item 2) only.

## Forecast

Items 1+2+3+5+6+8 together: per-slice tool time ~150–180s → ~65–80s
(≈50–60% saving); checkpoint full run ~75s → ~15s wall. Item 3 dominates
ordinary slices; items 1+2 mostly shrink the checkpoint run. LLM time and
falsifier reasoning time are untouched by all of the above.

## Implementation order (when ordered)

1. Item 6 protocol applies to every following item (interleaved
   before/after measurement is how each gain gets proved).
2. Item 1 (PNG cache, final spec above) + item 2 (parallel runner with
   mktemp logs and per-pid exit collection) — each its own slice with
   falsifier audit.
3. Item 3's definition recorded in TRIAGE (cadence already adopted
   behaviorally); item 4's pins (`lock_init_timer`/`suck_init_timer` in
   test_assets at post-reduction domain 0–19 / 0–59, plus
   `grow_rearm_timer` boundary pin (9)=9 — found missing in both suites);
   item 5 folded into the falsifier prompt template.
4. Item 4 (SDL build-once) opportunistically. Item 8 continues as practice.
