# Enemy Infestation — Decompilation Project

A clean-room decompilation of **Enemy Infestation** (1998), reverse-engineered
from a legally-owned copy of the original game, with the goal to eventually
build a decompiler that enables countless quality of life improvements, mods,
online play and whenever the fanbase (there are dozens of us! dozens!) wants.
check out the reddit: https://www.reddit.com/r/enemyinfestation/

> ⚠️ **No game assets live here.** The original `Ei.exe` and `.res` files are
> not (and will never be) in this repository — only our own code, tests, and
> notes learned from studying the binary.

## What is this game?

Enemy Infestation is a 1998 real-time tactics game developed by
**Micro Forté** (Canberra, Australia) and published by **Ripcord Games**
(Panasonic), released October 30, 1998. It runs on Micro Forté's own
in-house isometric engine — custom Watcom C++ with DirectDraw, no licensed
middleware (the studio's later BigWorld technology came after this game).
You command space marines through infested stations, issuing orders to
crew members whose behavior is driven by template-based AI
("MIND" behaviours).

### How this project is operated (LLM usage note)

This work is a fun project for my Software Engineering bachelor studies. It is being produced as proof of concept for weeks worth of orchestration research for ultra low-cost LLM agents, making them abide by frozen contracts and independent verification built into every step, with the goal of proving that such models can already perform real, long-time engineering work with the same, or very close, reliability than bigger, expensive models. At a fraction of their price. If you put in the time to make them behave, that is 😅

As of the time I'm writing this, this project has consumed roughly 3 billion tokens at the cost of $7.96.

This is how much it would cost on frontier models:

| Model | Input | Cached input | Output | No caching | With 80% cache hits* |
|---|---|---|---|---|---|
| Claude Sonnet 5.6 | $2 | $0.10 | $10 | ≈ $10,800 | ≈ $7,200 |
| Claude Opus 5.6 | $4 | $0.20 | $20 | ≈ $21,600 | ≈ $14,300 |
| GPT-5.6 Sol | $5 | $0.50 | $30 | ≈ $30,000 | ≈ $21,400 |
| Claude Fable 5.2 (top tier) | $8 | $0.20 | $40 | ≈ $43,200 | ≈ $28,200 |

<small>*Per million tokens, current official list prices (Anthropic pricing page; OpenAI GPT-5.6 Sol page, checked Dec 2026). Estimates assume an 80/20 input/output split over 3B tokens — typical for tool-heavy agent work like this. The cached column assumes 80% of input tokens are cache reads (Anthropic charges 0.025×–0.05× base input for reads on current models; OpenAI charges $0.50/MTok cached input for GPT-5.6 Sol), with cache-write premiums amortized over the long session. Even at 95% cache hits the totals only fall a further ~10%, because output tokens — the majority of the cost at frontier prices — cannot be cached. (The 50% Batch API discount doesn't apply: interactive agent loops can't wait for batches.)*</small>

Safety rules are part of the method, because each was paid for by a real incident: files are spliced only after reading both block and target fully into memory, with size assertions afterwards (a past splice ordering bug truncated a 600 KB test file to zero bytes, and it was recovered by replaying the session's edit log); experiment copies in `/tmp` contain only seven named files, never a wholesale tree copy; the original game files are read-only and guarded by before/after timestamp markers.

Continuity is externalized rather than assumed: every slice ends with a four-gate verdict (technical / integration / semantic / falsification) and a per-subagent receipt table (who audited, by which route and effort, with what verdict), and `TRIAGE.md` accumulates the full history in numbered sections. When a session's context is compacted, a handoff note carries the state forward and is deleted once recovered — the workspace stays clean and nothing depends on any single conversation's memory.

That is why, 493 slices in, every claim in `TRIAGE.md` can be pointed back to a disassembly address, a passing test, and an independent auditor's signature. The experiment's wager is simple: the bottleneck in serious software work was never raw model size — it was the discipline around the model. This project is the evidence.

## Where we are

| Area | Status |
|---|---|
| Asset formats (BLK0 containers, sprites, sounds, maps, scripts, fonts, templates, savegames) | ✅ Fully decoded & verified |
| Headless engine reimplementation | ✅ Working |
| SDL front-end | ✅ Headless sessions proven (visible window still to verify) |
| Function-by-function decompilation | 🔄 In progress — **493 audited slices** |

**645 automated tests, all passing** (assets 537 · engine 66 · blk0 17 ·
sdl 19 · viewer 6).

Every slice follows the same discipline: probe the binary, model the
behaviour in code, pin it with tests, then send it to an independent
read-only auditor whose job is to *break* it. Defects found that way
(real ones included) get fixed and re-audited before the slice closes.

## Roadmap

- [x] **1. Triage** — identify the binary (`Ei.exe`, PE32, Watcom),
      the BLK0 resource format (70 archives, 17,049 entries), and every
      asset type inside them.
- [x] **2. Asset unpackers** — sprites (plain + RLE row-table), 8-bit
      sounds, scenario/entities, maps, script sequences, fonts, AI
      templates, and savegames — all byte-verified against the originals.
- [x] **3. Engine models** — orders, movement, pathfinding (A\* over the
      room graph), doors/pobj/roofs, camera scrolling, pick/click
      dispatch, timers, RNG — modelled at decision level.
- [x] **4. Headless engine** — load a save/level, tick the simulation,
      issue orders — verified against known-good saves.
- [ ] **5. Finish the map** — keep decompiling the remaining corners
      (CRT internals, slot/timer machinery, loader tails) until no
      documented seam remains unverified.
- [ ] **6. Integration** — wire every modelled decision into
      `engine.py` / the SDL front-end; prove the visible-window build.
- [ ] **7. Playtest & polish** — play the game end-to-end, compare
      against the original behaviour, and hunt divergences until it
      *feels* seamless. This is where "modelled correctly" becomes
      "plays correctly."

Progress so far: **knowledge ≈ 90% mapped · headless engine ≈ 80% ·
playable ≈ 55–60%** (honest estimates; step 7 is where the rest is earned).

## Repository layout

| Path | What it is |
|---|---|
| `tools/blk0.py` | BLK0 archive reader (all 70 `.res` files verified) |
| `tools/assets.py` | Asset decoders + hundreds of decompiled decision helpers |
| `tools/engine.py` | Portable headless engine reimplementation |
| `tools/engine_sdl.c` | SDL front-end (headless FIFO sessions proven) |
| `tools/viewer.py` | Tkinter asset viewer |
| `tools/test_*.py` | Test suites (645 tests) |
| `tools/ghidra-project/` | Ghidra project used during analysis (objdump is the authority) |
| `TRIAGE.md` | The master lab notebook: every slice, finding, and open question |

## Running the tests

From the repository root (needs the original game files only for the
asset-verification tests, which read — never modify — `Jogo original/`):

```bash
python3 -B tools/test_blk0.py      # 17 tests — archive reader
python3 -B tools/test_assets.py    # 537 tests — decoders + decompiled helpers
python3 -B tools/test_engine.py    # 66 tests — headless engine
python3 -B tools/test_sdl.py       # 19 tests — SDL front-end
python3 -B tools/test_viewer.py    # 6 tests — viewer
```

## How to read the work

`TRIAGE.md` is the heart of the project — organized as numbered sections
(§1 … §5g309), one per investigation slice, each ending with what remains
UNVERIFIED. If you want to follow the story, read it forwards. (This note
also lives standalone as [`LLM_USAGE.md`](LLM_USAGE.md).)

## Legal note

Enemy Infestation is abandonware; this project works from a
legally-owned copy for preservation/interoperability purposes. All code
here is original work written during analysis. No assets, executables,
or extracted game data are included.
