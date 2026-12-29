# Enemy Infestation — Decompilation Project

A clean-room decompilation of **Enemy Infestation** (1998), reverse-engineered
from a legally-owned copy of the original game, with the goal of making it
runnable on modern systems.

> ⚠️ **No game assets live here.** The original `Ei.exe` and `.res` files are
> not (and will never be) in this repository — only our own code, tests, and
> notes learned from studying the binary.

## What is this game?

Enemy Infestation is a 1998 real-time tactics game by Ei Interactive
(Watcom C++). You command space marines through infested stations,
issuing orders to crew members whose behavior is driven by template-based
AI ("MIND" behaviours).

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
UNVERIFIED. If you want to follow the story, read it forwards.

Curious how a project like this is run day-to-day? See
[`LLM_USAGE.md`](LLM_USAGE.md) — how cheap models, frozen contracts, and
independent audits produce this work for about eight dollars.

## Legal note

Enemy Infestation is abandonware; this project works from a
legally-owned copy for preservation/interoperability purposes. All code
here is original work written during analysis. No assets, executables,
or extracted game data are included.
