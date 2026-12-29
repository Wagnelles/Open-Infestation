# CHECKPOINT — Enemy Infestation decompilation status

Written at **slice 533 closed** (goal round ~538/1024) as a safe return point.
If anything goes wrong, start here, then read the tail of `TRIAGE.md` (§5g349 onward).

## The project in one paragraph

Decompiling the legally-owned abandonware game **Enemy Infestation** (Micro Forté /
Ripcord Games, 1998) toward running on modern systems. Inputs: the original `Ei.exe`
(426,498 bytes, PE32 i386, Watcom C) and its BLK0 `.res` asset files, kept read-only
in `Jogo original/` (gitignored, never modified, never committed). Public repo:
**Wagnelles/Open-Infestation** on GitHub. Never push to the older
`Wagnelles/enemy-infestation` repo.

## Exactly where we are right now

- **Slices 1–533 are closed and verified.** Each slice models a few functions from
  the original binary as small Python helpers in `tools/assets.py`, with tests in
  `tools/test_assets.py`, an independent adversarial audit, and a TRIAGE.md entry.
- **Git:** last checkpoint pushed is `2333781` (slices 521–530, pushed to
  `origin/master`). Slices 531–533 are in the working tree, **not yet committed**
  (3 files modified: `TRIAGE.md`, `tools/assets.py`, `tools/test_assets.py`).
  Next checkpoint commit is at slice 540.
- **Tests (685 total, all passing at slice 533 close):**
  assets 577 · engine 66 · sdl 19 · viewer 6 · blk0 17.
- **TRIAGE.md** is authoritative through §5g349; next section is §5g350.
- **Rough completion:** understanding of the game ~90%+ (low-90s); headless engine
  logic ~80%; fully playable version with proven window/graphics/sound ~55–60%.
  Literal 100% of every byte is unreachable (compiler padding, C-runtime interiors,
  dead code) — the target is 100% of gameplay-relevant behavior.

## What was done (by phase)

1. **Triage & assets** — all 70 `.res` files / 17,049 entries verified: sprites
   (plain + row-table), 22050 Hz mono sound, scenarios/entities, maps
   (grid→pixel gx*16, gy*8), cutscene scripts, fonts, templates
   (sprt/weft/mind/view/pobj/wtyp/patr), savegames. Code: `tools/blk0.py`.
2. **Game logic** — Goal.c condition/action evaluator + executor; MIND.C loader,
   dispatcher, and all 16 creature behaviors; orders, player click/pick,
   pathfinding, graph, checker, grid flags, rectangle geometry.
3. **Loader chain** — resource loader `FUN_4045f4` fully modelled end-to-end
   (entry, validation, open blocks, alloc/copy, snapshot pack/find, file layer).
4. **Low-level systems** — pool list machinery (insert/pick/unlink/dispose/
   list-to-array), heap internals (insert/search/splice/walks/cache), string/heap
   CRT helpers, timer registry + callbacks, RNG (LCG) + TLS, charge/direction/spawn
   chains, device palette/init result codes, computer-name/session prep, creator
   chain (gate word, mode, builder, finish), attach/decoders/blits, fullscreen gate.
5. **Current frontier (slices 521–533)** — timer callbacks, search dispatch, and
   now the **node/wake plumbing**: node getters, eligibility predicate `415284`,
   check74 `417268`, flags mask `416cd4`, setter tail `40bdf0`, kind checks
   `415338`/`415380`, notify gate `42f030`, charge word `42f06c`, wake head/gate2,
   and the wake dispatcher `40bf70` head + case-index table (20 entries decoded
   from the binary) + case-5 head.

## What remains

**Mapping tail (current stage):**
- Rest of the `40bf70` wake body: cases other than case 5, plus bodies of
  `40c878` / `40e4d4` / `40c904` and the far exit at `40c7de`.
- Session-name struct readers (device struct base `4720d8`, name field at +0x30).
- Table-entry semantics beyond the two known words; remaining TRIAGE §6
  UNVERIFIED items; CRT/heap interiors at decision level.

**After mapping (not yet started in earnest):**
- **Integration:** assemble everything into one playable build (visible window,
  graphics, sound). The SDL visible-window screenshot proof is still UNVERIFIED —
  the headless FIFO path is proven, the on-screen path is not.
- **Playtesting:** full missions side by side against the original; fix differences.
- Stopping point is usefulness (mapping diminishing returns + playable parity),
  not the round cap (1024).

## The per-slice workflow (do not improvise)

1. Probe the original binary (bounded `objdump`; counts via `len()`).
2. Model helpers in `tools/assets.py` + tests in `tools/test_assets.py`
   (class `TestPathfind410a08`), using the safe-splice pattern (read block and
   target fully, assert anchor count == 1 and length, then write).
3. Run targeted test, then full suites **sequentially, one at a time, never in
   parallel** (assets → engine → sdl → viewer → blk0).
   **RAM guard (added slice 545):** full suites run via
   **`tools/run_suites.sh`** (targeted single-test runs stay manual, first).
   The script itself does a `free -h` check **before the engine suite** and
   **after all suites**, and refuses engine/sdl below 1 GiB available
   (machine: 16 GiB; ≥2 GiB OK, 1–2 GiB WARN). Mechanical, not memory-based.
   `--check-only` mode prints both checks without running suites.
   **RAM-critical action (owner rule, slice 551):** if available RAM falls
   below 1 GiB (or the guard trips), do not just skip suites — **pause the
   ongoing goal itself** (`update_goal` pause where the tool allows a direct
   human turn; otherwise stop all work, honor the pause across auto-rounds,
   and leave a clear report for the owner). Never keep working a goal whose
   machine is out of memory.
4. Add TRIAGE.md section (§5gNNN) before `## 6. Open questions / UNVERIFIED`.
5. Dispatch a fresh read-only falsifier subagent (`diff-falsifier-s<N>-max`,
   opencode-go / muse-ember-1.1, effort max) with an acceptance spec and required
   mutants. Fix only proved blocking defects / pin gaps (exact-value pins,
   including equality and word-vs-dword discriminators), then a delta re-audit.
   Clean first-round verdict = close immediately, no edits for observations.
6. Close with the 4-gate footer (TECHNICAL / INTEGRATION / SEMANTIC /
   FALSIFICATION) + subagent receipt table naming the actual agent.
   Every TRIAGE slice entry must include a **RAM receipt line**
   (`RAM before engine: X GiB avail · after: Y GiB avail ✓`) copied from
   `tools/run_suites.sh` output — a missing line is a visible gap the
   falsifier should flag.
7. **Commit+push every 10 slices** to `Wagnelles/Open-Infestation` only.
   Verify `git ls-files | grep -c ghidra-project` == 0 before pushing.

Hard rules: never commit `tools/ghidra-project/` (scrubbed from all history,
gitignored) or anything from `Jogo original/`; never write into `Jogo original/`;
goal stays ACTIVE — never mark it complete.

## How to resume if something goes wrong

1. Read this file, then `TRIAGE.md` from §5g349.
2. `git status --short` and `git log --oneline -3` in the repo root
   (`/home/wagnelles/Documentos/Project Enemy Infestation 2` — note the spaces).
3. Run `tools/run_suites.sh` to confirm the test baseline (counts grow
   with slices; last known at slice 545: 589 / 66 / 19 / 6 / 17 = 697).
4. Continue at **slice 534** (§5g350): candidates are the remaining `40bf70`
   cases, `40c878`/`40e4d4`/`40c904` bodies, then session-name readers.
   Next checkpoint commit+push at slice 540.

## Key files

- `TRIAGE.md` — master report, §1–§5g349 (next §5g350)
- `README.md` — public overview + credits + LLM-usage note
- `LLM_USAGE.md` — standalone usage note
- `tools/blk0.py` + test (17) · `tools/assets.py` + test (577) · `tools/engine.py`
  + test (66) · `tools/engine_sdl.c` + `tools/test_sdl.py` (19) ·
  `tools/viewer.py` + test (6)
- `tools/ghidra-project/` — local only, gitignored, **never commit**
