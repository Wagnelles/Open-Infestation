# Integration Plan Draft — Enemy Infestation (1998) decompilation

Status: DRAFT for owner audit. No integration work has started.
Slicing phase COMPLETE: BEGTEXT code section exhausted at VA 0x45b600
(last instruction @45b5b0 `jmp [47357c]`, trailing 74 bytes verified
zero padding). Slices 1–1793 modelled and falsifier-verified.
Final checkpoint: parallel full-five assets 1717, engine 66, sdl 19,
viewer 6, blk0 17 = 1825 green (~20 s).

## What exists now (verified ground truth)

- `tools/assets.py` (~85k lines, append-only by design): 1,793 slice
  models. Each model is a Python function replicating one machine-code
  function/region of Ei.exe, with explicit seam parameters where the
  original calls outside itself (Win32 IAT, TLS/heap/thread globals,
  unmodelled callees at time of slicing). Duplicate "twin" models of
  the same address exist from different eras of the project.
- `tools/test_assets.py` (~36k lines, 1,717 tests): one or more
  executable pins per slice; every slice passed a fresh read-only
  falsifier subagent (own byte trace + scoped mutant must fail).
- Asset layer COMPLETE (banked): all 70 BLK0 `.res` files, 17,049
  entries verified; decoders for cbmp, snd8, scen/entities, maps,
  sseq, fonts, templates, savegames.
- Engine layer MODELLED headless: save/load/tick/order/spawn/level,
  SDL headless FIFO proven (`tools/engine_sdl.c` tests green).
  Visible-window SDL screenshot proof remains UNVERIFIED.
- Supporting systems modelled: session/codec cache, segment heap +
  tiered alloc, pools/COM init+shutdown, printf family, float core
  (incl. the two formatter families), qsort, mktime, thread
  create/exit wrappers, 64-entry FPU dispatch table (1534–1597),
  and the final 139-entry IAT jmp-thunk table (@45b274–45b5b5).

## Known debts / risks (from TRIAGE banked lessons)

1. Append-only monolith: `tools/assets.py` accumulated every slice in
   file order. Subsystem split was deliberately deferred (atomic
   splice protects verified path:line receipts). Twins of the same
   VMA exist; some older models were superseded by later re-models
   (e.g. float helpers) — a twin audit must pick canonical models.
2. Seam contracts are inventions where the binary calls out: each
   seam parameter is documented in its slice's TRIAGE section, but
   integration must map every seam to a real modern equivalent
   (Win32 IAT thunks → SDL2/OS calls or stubs; TLS slots; SEH
   handlers; heap globals; FPU stack effects — note the 1645 lesson:
   `fstp` stores ST0, residual stays on stack; CW RC=11 truncation).
3. x87 semantics: several models use Python floats as the seam
   convention (slice 1531). Final runtime must decide: emulate x87
   (80-bit intermediates, rounding modes) or accept double-precision
   divergence where the original game was insensitive.
4. No runnable game yet: models are specifications with tests, not a
   linked executable. `Jogo original/` assets are read-only inputs.

## Proposed phases (for owner approval / reordering)

Phase 0 — Inventory (no code change):
- Generate a seam catalogue: every `seam_*` parameter and IAT thunk
  address across models, grouped by target system (Win32 user/kernel,
  CRT, heap/thread, FPU).
- Twin audit: list duplicated VMAs, pick canonical model per VMA,
  mark superseded models (keep tests green by re-pointing pins).

Phase 1 — Subsystem split of `tools/assets.py`:
- Split by banked subsystems (assets/codecs, engine, CRT/format,
  heap/pool, thread/SEH, float) into modules, preserving every test.
  Gate: full 1825-test suite green after each module move.

Phase 2 — Runtime harness:
- Decide target: (a) Python-first playable prototype driving the
  existing SDL viewer/engine models, or (b) native C rewrite using
  models as spec. Recommendation: (a) first — models already execute;
  wire asset decoders → scene/entity state → SDL window.
- First visible proof: boot to a rendered frame from real `.res`
  data and screenshot it (closes the long-standing UNVERIFIED gate).

Phase 3 — Seam resolution:
- Map IAT thunks to real calls (window, input, sound via SDL;
  file I/O via host FS restricted to a data directory).
- Implement heap/thread/TLS globals as one coherent runtime state
  replacing per-slice seam parameters; keep slice tests as the
  regression oracle (seams become injectable fixtures).

Phase 4 — Playable milestone:
- Title/menu → load level from original data → move a unit →
  save/load round-trip. Each step gated by screenshot + tests.

## Non-goals / constraints

- Originals in `Jogo original/` stay read-only and gitignored.
- `legacy/` frozen. Public repo only: Wagnelles/Open-Infestation.
- Every integration slice keeps the per-slice protocol: targeted
  test, assets suite, fresh read-only falsifier, checkpoint every
  10 slices with parallel full-five.

## Owner decisions needed before Phase 0

1. Approve/reorder phases; pick Phase 2 target (Python-first vs native).
2. Confirm x87 emulation strictness (exact 80-bit vs double seams).
3. Confirm IAT replacement policy (real SDL/OS calls vs stubs first).
