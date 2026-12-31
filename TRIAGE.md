# Enemy Infestation (1998) — Decompilation Triage

Status: **Slice 1 (triage + BLK0 unpacker) complete.** Originals in
`Jogo original/` are treated read-only; all new work lives in `tools/`.
Owner states the game is legally owned abandonware; nothing here
redistributes original assets beyond your own copy.

## 1. What we have

| Item | Detail |
|---|---|
| `Ei.exe` | 426,498 bytes, SHA-256 `1221aaa62d9931b7b95ebcfa19c26f153d550166995923b902ec3a7047655e1a`. PE32 i386 GUI, Watcom C/C++32 runtime (string in binary), built 1998‑11‑06, imagebase `0x400000`, entry RVA `0x4f15c`. Sections: `BEGTEXT` (code, 0x5a600 raw), `DGROUP`, `.bss`, `.idata`, `.reloc`, `.rsrc`. No exports, no PE symbols. |
| `Smackw32.dll` | 95,232 bytes, Rad Game Tools Smacker playback (19 imports used by exe). |
| `.res` archives | 70 files, 297,355,437 bytes (283.6 MiB): `Map1,2,3,5,6,7` (maps, 12–33 MB each), `Scen00–39,61–63` (41 scenarios), `Stdres.res` (shared art/templates), `Sound.res`, `Text.res`, `save0000–0018` + `SAVE9999.RES` (uppercase extension — case-sensitive globs miss it). Whole game dir incl. `.smk`/`.wav` is ~616 MB. |
| Videos | 5 `.smk` Smacker files; `ffprobe` reads them (e.g. `intro.smk` 640×340 smackvideo+smackaudio, 212.9 s). Modern ffmpeg already handles these. |
| Audio | `Track01–05.wav` (CD music rips, 2011 timestamps = user-added), `Ei.cfg` (`soundFlag = on`), `Defaults.dat` (1024 B; contains `127.0.0.1` at 0x68 — network default). |
| Not original | `GLCache/` (2025 timestamps, `CDVN` tocs) is residue of some modern GL wrapper run, not 1998 assets. Ignore for now. |

Exe imports are remarkably small for a DirectX 6 game: `DirectDrawCreate`
only from `DDRAW.dll`, `DirectSoundCreate` (ord 1) from `DSOUND.dll`,
19 `Smack*` functions, WINMM (MCI/mmio), USER32/GDI32 basics, `ole32`
`CoCreateInstance` (DirectPlay/lobby via COM — strings mention
"Play On Mplayer", lobby connection settings), and kernel threading/file
APIs. No DirectInput import: mouse/keyboard via USER32 (`GetAsyncKeyState`,
messages). Readme says Win95 + DirectX 6; `ei -k` flag disables features
for NT/older DX (and music).

## 2. The code: 61 Watcom C modules (from CVS `$Id$` tags in the binary)

Simon Hayes (`sjh`, lead), Michael Shamgar (`shams`), Carl Sandland
(`carl`, network), Matthew Cairns (`matt`) per `Credits.txt`. Tags give
module + CVS revision (e.g. `main.c 1.388`, `player.c 1.578`) and authors.

- **Core/game:** `main.c`, `GAME.C`, `Scenario.c`, `map.c`, `MAPDRAW.C`,
  `vehmap.c`, `VIEW.C`, `MINIMAP.C`, `room.c`, `DOOR.C`, `ELEVATOR.C`,
  `teleport.c`, `EXIT.C`, `FLOOD.C`
- **Actors/AI/goals:** `player.c`, `Pobj.c`, `Weapon.c`, `Goal.c`,
  `goalfn.c`, `mop.c`, `MIND.C` (alien mind), `POINTER.C`
- **UI:** `cpanel.c`, `dialogs.c`, `dlgstart.c`, `BITFONT.C`
- **Media:** `VIDEO.C` (strings `fg_vbopen()/vbdefine` suggest a
  Fastgraph-style blitter layer over DirectDraw surfaces), `BITMAP.C`,
  `SPRITE.C`, `mysprite.c`, `palette.c`, `COLORCYC.C`, `movie.c`,
  `bisnd.c`, `MFSNDW.C`, `volume.c`
- **Data:** `RESMGR.C`, `RESALLOC.C`, `CODEC.C`, `CRC16.C`, `savegame.c`,
  `CONFIG.C`, `VERSION.C`
- **Network:** `Binet.c`, `net.c`, `request.c` (DirectPlay lobby)
- **Util:** `STDUTIL.C`, `STDERROR.C`, `LLIST.C`, `ringbuf.c`, `TIMER.C`,
  `POINT.C`, `RECT.C`, `line.c`, `POLY.C`, `circle.c`, `BLOCK.C`,
  `debug.c`, `misc.c`, `pop.c`, `VEHSTD.C`

This is a straight C codebase (no C++ RTTI/classes found), ~370 KB of
x86 code. A full recompilation of decompiled output is possible in
principle but requires reconstructing every global/struct layout —
the `.res` payloads below pin many of those layouts down exactly.

## 3. Assets: the `BLK0` container (verified, tooling shipped)

Every `.res` is a `BLK0` archive (see `tools/blk0.py` docstring for the
byte layout). Facts proved by executable checks, not eyeballing:

- File header: `BLK0`, u16 version = 10, u32 offset of the `DIR` entry.
- Entries are walked sequentially: `char[4] type, u32 size, u16 id,
  u16 group, u32 reserved=0`, then `size` data bytes.
- Normal entry data starts `{u16 field_a, u16 crc}` + payload.
  **CRC is CRC‑16/ARC** (poly 0x8005 refl., init 0) over the payload:
  passes on **all 16,909 normal entries in all 70 files** (14 s).
- `field_a` is only ever 0 (14,623 entries) or 2 (2,286). Its meaning is
  **UNVERIFIED** — but it is *not* compression for `cbmp`: `field_a=2`
  Map bitmaps are stored at exactly `w*h + 28` bytes (all 197 in Map1),
  i.e. decoded size. Treat it as a resmgr flag until `RESMGR.C`/`CODEC.C`
  are decompiled. `CODEC.C` exists, so *some* codec may still lurk in
  specific payload sub-formats (e.g. `sseq`/`sprt` sprite data).
- Trailer: `IDAT` (payload = concatenated type names present),
  `DIR` (10‑byte records `{type, u16 id, u32 offset}` for every prior
  entry; group field = record count), `END` (16-byte header at EOF).
  Sequential walk and `DIR` agree on all 70 files.
- Resource types (17,049 entries excl. `END`): `cbmp` 2442, `lply` 2338,
  `sseq` 1735, `snd8` 1588, `goal` 1026, `sgex` 952, `lwea` 847,
  `text` 836, `sgrm` 776, `sgpl` 713, `sggl` 540, `lpob` 473, `sgwp` 404,
  `sgmd` 372, `sgpo` 345, `exit` 234, `door` 205, `room` 186,
  `sprt` 184, `view` 167, `roof` 160, `pobj` 72, `clut` 60, `scen` 41,
  `alie` 41, `elev` 28, `wtyp` 23, `patr` 21, `sggm` 20, `weft` 18,
  `mind` 13, `mapd` 12, `pal0` 10, `load` 10, `font` 8, `rmsk` 6,
  `digs` 3. Names are suggestive (`text`=strings, `snd8`=8-bit samples,
  `scen`=scenario header struct of 3640 payload bytes w/ title at +4,
  `sgpl`=saved player 254 B starting with the colonist's name,
  `pal0`=772 B ≈ 256-colour palette + 4, `clut`=260 B colour lookup),
  but semantics beyond `text`/`snd8`/`scen` are **inferred, not proven**.
- `cbmp` payloads carry an inner header: `cbmp`, u32 size, u16 width,
  u16 height, u16 ?, u16 8, two u32 zeros, then 8-bit indexed pixels
  (plain full-frame images; sprite variants add a frame-offset table —
  UNVERIFIED).

Tooling: `tools/blk0.py` (`list` / `verify` / `extract`, stdlib only)
and `tools/test_blk0.py` (8 unittest cases incl. CRC/DIR negative
controls and a real-`Text.res` check). Run from repo root:

```
python3 -B tools/test_blk0.py
python3 -B tools/blk0.py verify "Jogo original/Enemy Infestation/"*.res "Jogo original/Enemy Infestation/"*.RES
python3 -B tools/blk0.py extract "Jogo original/Enemy Infestation/Text.res" /tmp/ei_text
```

Environment: radare2 6.2.2 + capstone + ffmpeg + gcc/cmake/ninja +
JDK 27 are installed; Ghidra and Wine are **not** (both installable).

## 4. Roadmap options (this is the decision that matters)

- **A. Play it as-is:** install Wine, run `Ei.exe -k`, add a DirectDraw
  wrapper if needed. Fastest path to *playing*; zero decompilation.
- **B. Decompile to readable C:** Ghidra headless over `Ei.exe`, rename
  functions using `$Id$` module proximity + string xrefs, reconstruct
  structs from `.res` layouts (`scen`/`sggm`/`sgpl`/… sizes are exact).
  Best for study/modding; the result won't compile standalone without
  supplying the DirectDraw/DirectPlay layers.
- **C. Clean-room native engine (recommended end goal):** reimplement
  the loader/renderer/gameplay in portable C++/SDL reading the original
  `.res` files via a port of `tools/blk0.py`. Skeleton-first milestones:
  (1) decode `cbmp`+`pal0`/`clut` → PNG of a Map floor, (2) decode
  `mapd`/`room`/`door`/`exit` geometry + `scen` header → top-down map
  viewer, (3) `Stdres` sprites/`sseq` animation, (4) scenario entities
  (`lply`/`lwea`/`lpob`/`goal`) + savegame (`sg**`) parity, (5) gameplay.
  Multiplayer (DirectPlay lobby) is last/out of scope initially.
  (Operator decision 2026-12-27: recreate multiplayer later, once the
  single-player game is finished — as a modern replacement for the
  dead DirectPlay transport, using the already-decoded scenario/save
  formats; not cancelled, just sequenced last.)
- **D. Full-source recompilation** of decompiled B with shim DDRAW/
  DSOUND/DP layers. Hardest; only sensible after B+C asset work.

Recommended sequence regardless of choice: asset decoders (cbmp/text/
snd8/scen/map) → Ghidra dump for the loaders (`RESMGR.C`, `BITMAP.C`,
`Scenario.c`, `map.c`) to confirm every struct → then pick B/C/D with
evidence. Multiplayer and Smacker-in-engine are deferrable (ffmpeg
already plays the videos; `Smackw32.dll` exports are well known).

### Proposed acceptance examples for the next slice (asset viewer)

1. `verify` passes on all 70 `.res` (done — slice regression gate).
2. A Map `cbmp` floor (e.g. Map1 2752×1472) exported to PNG via its
   `pal0`/`clut`, visually matching in-game floor colours.
3. `Scen01.res` header parsed: title "Prologue - Alien Arrival",
   version "4.0", 26 `lply` spawns listed with positions. (Title/
   version/kind done in slice 2; spawn positions are slice 3.)
4. Negative: no tool ever writes into `Jogo original/`; a corrupted
   CRC byte makes `verify` exit 1 (covered by tests).

## 5. Slice 2 results (asset decoders, `tools/assets.py`)

- **`cbmp` decoded (plain variant).** 24-byte header `{magic, inner, w,
  h, field12, field14, field16, field20}`; `field14` discriminates the
  variants (not size equality — Stdres idx3039 has `inner == w*h` yet
  is row-table). Plain: `field14=8`, `inner == w*h`, 8-bit palette
  indices at offset 24. Pixel offset 24 vs 20 was settled by a
  seam-discontinuity measurement on the Map1 floor: slicing at 20
  produces a horizontal-discontinuity spike at the x=4 boundary
  (22.1 vs ~15.5 neighbours); at 24 there is no spike at either edge.
  Map1 entry #198 (2752×1472, group 166) exported via Map1's `pal0`
  (768 B RGB) to `samples/map1_floor.png` — visually the complete
  isometric base (biodome, landing pads), matching in-game colours.
- **`cbmp` row-table variant parsed, RLE not yet decoded.** 1,230
  entries: `field14=776`, then `height` u32 row offsets relative to
  offset 24 (first == 4·height, monotonic — validated on all 1,230),
  then RLE-coded rows (`CODEC.C`). PNG export refuses this variant
  with a clear error instead of garbling. Cracking the row codec is
  the natural next step via decompiling `BITMAP.C`/`SPRITE.C`.
  Totals across all 70 files: 2,442 `cbmp` = 1,212 plain + 1,230
  row-table. `field16`/`field20` meanings still UNVERIFIED.
- **`scen` header decoded.** 3,640-byte payload: u32 kind at +0
  (0=single-player Scen00–27 ×28, 2=multiplayer Scen30–39 ×10,
  4=NPC demo Scen61–63 ×3 — inferred from filenames, titles printed
  raw), title char[40] at +4, version string at +44. All 41 headers
  parse (`assets.py scen`): e.g. Scen01 "Prologue - Alien Arrival"
  v4.0 with 26 `lply` spawns (positions not yet decoded).
- Tests: `tools/test_assets.py` 9/9 (synthetic PNG round-trip,
  row-table incl. the `inner == w*h` coincidence case, real Map1
  floor + Map2 row-table entry, all-41 scen headers). Regression:
  `tools/test_blk0.py` still 17/17.

## 5b. Slice 3 results (row-table RLE cracked)

Row packet format, cracked from tiny-row inspection and validated
exhaustively: **even byte = skip `byte//2` pixels (transparent,
index 0); odd byte = copy next `byte//2` literal indices.** All
526,977 shipped rows decode to exactly `width` pixels with the
segment exactly consumed (0 failures). `tools/assets.py` now decodes
row-table entries in `parse_cbmp` (raising on overrun/width mismatch)
and renders them as RGBA PNGs with index 0 transparent (colorkey by
index — engine-side confirmation still pending via `BITMAP.C`).
Samples: Map2 idx86 (70×47 teal platform), Stdres idx3014 (22×14
icon), Map1 idx86 (53×975 stacked hexagonal-hatch frames) — all
coherent, in `samples/`. This supersedes the slice-2 "RLE not yet
decoded / export refuses row-table" note. Tests: 13/13 in
`tools/test_assets.py` (incl. all-2,442-cbmp sweep), blk0 17/17.

## 5c. Slice 4 results (scenario entity decoders)

Fixed-size spawn structs decoded in `tools/assets.py` (`entities` CLI),
validated over every shipped scenario (counts: `lply` 2338, `lwea` 847,
`lpob` 433, `alie` 41, `goal` 1026 in Scen files):

- **`lply` (70 B):** grid_x/grid_y u16@0/+2 (ranges 1–170 / 11–206 —
  grid units, *not* pixels; exact grid transform pending `mapd`),
  room `RM##`@+4 (all 2338 match), role u16@+8 (0–9), name char[32]@+10
  (always null-terminated, ≤17 chars), tag char[4]@+42 (e.g. `COMM`,
  `dext`, `al10` — alien spawns also use `lply`), sprite ids
  u16@+48/+50 (≈12000s/12200s — Stdres sprite-sequence range), sparse tail.
- **`lwea` (32 B):** type_idx@0, template char[4]@+2 (`wep1`, `bog1`, …),
  room@+6, grid_x/grid_y@+10/+12 (ranges match `lply` grid ranges),
  sparse fields@+14..+26, flag u16s@+28/+30.
- **`lpob` (76 B):** type_idx@0, template char[4]@+2, flag@+6, **pixel**
  x/y@+8/+10 (0–2680 / 0–1644 — fits map pixel space), flags@+12
  (power-of-two bitfield values), sparse rest kept verbatim.
- **`alie` (26 B):** alien template — f0, 8 stat u16s@+2..+16 (0–99),
  f18/f20 (20–180 / 30–120), flag bytes@+22/+23, f24. Stat semantics
  (health/speed/…) not yet assigned.
- **`goal` (1330 B):** type u16@0 (0,1,2,…,26 seen), description
  string@+2 (401/1026 empty, max 86 chars, all ASCII); the remaining
  ~1.2 KB contains condition/action reference arrays (e.g. `EX##`
  exit and `RM##` room tokens) — not yet decoded.

`assets.py entities Scen01.res` lists e.g. Dexter at grid (130,71) in
RM49, Clare Neuton (124,69) RM49, goals "Investigate the Cocoons."
(type 10) etc. Tests: `test_assets.py` 19/19, `test_blk0.py` 17/17.

## 5d. Slice 5 results (map geometry + scenario viewer)

Decoders in `tools/assets.py` (`map-overlay` CLI), validated over all
6 Map files (12 `mapd`, 186 `room`, 205 `door`, 234 `exit`, 28 `elev`,
160 `roof`):

- **`mapd` (296 B, ×2 identical per map):** width/height u16
  (2752×1472, 2304×1664, 1792×1344), grid_w/grid_h = w/16, h/8,
  title char[32]@+8 ("The greenhouse", "The lagoon", "The Ice Mine",
  "Space", "Luna", "Fora"), subtitle char[32]@+40.
- **`room` (812 B):** id `RM##`@0, name char[32]@+4, vertex count
  u16@+36, first point absolute pixel (u16,u16)@+38, then count−1
  **signed relative offsets**@+42 (absolute = first + offset).
  Confirmed visually: RM01's polygon traces the Communications
  platform edge, RM28 the reactor grate, RM53 the greenhouse.
  Outdoor planet-surface rooms legitimately span the map border.
- **`door` (16 B):** 8 u16s; x/y = fields[5]/[6] pixels (in-bounds on
  all 205 shipped doors). **`exit` (92 B):** name `EX##`, room_a +
  grid pair, room_b + grid pair, rest verbatim. **`elev` (126 B):**
  f0/elev_id/f4 + exactly 2 stops `{room RM##, u16 code, u16 id,
  u16 x, u16 y}` (the byte after the room code is numeric, not text).
  **`roof` (16 B):** 6 sprite-id u16s (`fields[i] == fields[0]+100*i`
  on all 160 shipped roofs) + x/y pixels (in-bounds 160/160).
- **Grid transform proved:** `pixel = (grid_x*16, grid_y*8)` puts
  1123/1123 spawns of uniquely-matched scenarios inside their room
  polygons (iso alternatives scored ≤11%). Scenario→map matching by
  room-reference sets uniquely resolves most scenarios (e.g. Scen02,
  05, 09 → Map1; Scen04, 10 → Map2; Scen12, 16 → Map3).
- **`map-overlay MAP OUT [--scen SCEN]`** renders floor + room
  polygons (magenta) + doors (yellow) + map `lpob` (red) + scenario
  `lply`/`lwea` spawns (green/cyan). Sample:
  `samples/map1_overlay_scen02.png`. Tests: 24/24 + blk0 17/17.

## 5e. Slice 6 results (sprite-animation headers + Stdres templates)

In `tools/assets.py` (`templates` CLI), validated over Stdres.res:

- **`sprt` (10 B):** 5 u16s; field@+6 is an `sseq` entry id (resolves
  145/145). **`sseq`:** payload = 14 + 10·nframes (sizes 24–74);
  header = first u16 (shared base/template id — *not* always the
  entry id: 95 match, others differ, e.g. entry 20022 → 11404),
  delay u16@+4, width/height@+10/+12, then raw 5-u16 frame records
  (semantics UNVERIFIED — needs `SPRITE.C`/`mysprite.c` decompile).
- **`lply` sprite_a/b are Stdres `cbmp` ids** (not sseq): Steve Hani's
  12181 = 68×100 portrait body, 12301 = 27×32 overlay. Palette rule
  is engine-side/UNVERIFIED; visually, the 12000-range character
  bitmaps need `pal0` id100 (6001/6002/20 give wrong hues) — sample
  `samples/steve_portrait.png`.
- **Templates:** `weft` (type + name: Multiply/Grow/… alien weapon
  effects), `mind` (50×6-char behaviour slots: grow/spin/nest/atck/…),
  `view` (UI panel name + layout rest; Ctrl Panel references cbmp
  11110), `pobj` (name + description "Database of (almost) all known
  facts…"), `wtyp` (name + 18 field u16s), `patr` (class name e.g.
  Trooper + field u16s).
- **Deferred:** `font` glyph pixel encoding (10-byte records
  [0, w, h, char+flags, x-offset] parsed in probes; pixel packing
  needs `BITFONT.C`), `sseq` frame-record semantics, `digs` script
  language (text ".dig" scenario scripts — parse as text for now).

Tests: `test_assets.py` 28/28, blk0 17/17.

## 5f. Slice 7 results (snd8 sample rate proved from code; WAV export)

**`snd8` = raw 8-bit unsigned PCM at 22050 Hz, mono.** Proof is in
`Ei.exe` itself (radare2 disassembly): the sound loader passes the
`'snd8'` fourcc (`mov edx,0x38646e73` at VA 0x4505f9) to the resource
manager, then builds a WAVEFORMATEX on the stack at 0x450646:
`wFormatTag=1 (PCM)`, `nChannels=1`, `nSamplesPerSec=22050 (0x5622)`,
`nAvgBytesPerSec=22050`, `nBlockAlign=1`, `wBitsPerSample=8` — i.e.
the engine plays snd8 buffers natively at 22050/8/mono. Corroboration:
the startup defaults in `.data` are (22050, 16, 2) at 0x45e108..110
(the `-m<digit>` command-line/config presets are 22050/8/1,
22050/16/1, 22050/16/2, 44100/16/2 — conversion targets, of which
preset 0 is snd8's native format), and a voiced Scen01 line's pitch
period (169 samples) implies a plausible 130 Hz adult-male F0 at
22050. (Aggregate autocorrelation statistics were ambiguous due to
octave/half-period errors; the code-built format struct is decisive.)

`tools/assets.py snd8 FILE OUTDIR` now exports every snd8 entry as a
standard WAV (RIFF/fmt/data, odd-size pad byte); `ffprobe` reads the
exports as pcm_u8/22050/mono (e.g. a 2.50 s voice line from Scen01).
Tests: `test_assets.py` 30/30, blk0 17/17. Samples in
`samples/scen01_snd8/`.

## 5g. Slice 8 results (sseq sheet/frame structure)

- **`sseq` header first u16 is a cbmp sheet id** (renamed `sheet_id`):
  the loader at 0x446aeb reads payload u16@0 and passes it to the
  cbmp loader at 0x440db8. The sheet is a vertical strip of
  equal-sized frames: `sheet_height / sseq.height` frames (e.g.
  sseq 1160: sheet cbmp 1000, 35×880, frame 35×55 → 16 frames).
  `sseq-png` renders the filmstrip (all sheet frames side by side,
  sample `samples/sseq1160_filmstrip.png` — a colonist walk cycle).
- Frame **records** (5 u16s × n, after the 14-byte header) select/
  parameterise a *subset* of sheet frames for playback (records ≤
  sheet frames, often with a zero terminator record — 1303/1668 end
  in an all-zero record); selection semantics remain UNVERIFIED
  pending deeper `SPRITE.C`/`mysprite.c` analysis. Sheet slicing
  itself is visually proved.
- Tests: `test_assets.py` 32/32 (incl. sseq1160 sheet/frame counts,
  filmstrip dims 560×55, invalid-id clean failure), blk0 17/17.

## 5h. Slice 9 results (sseq layout corrected: 22-byte header + byte program)

Deeper loader disassembly (0x445a70 spriteLoadSeq) corrected the
sseq model from §5e/§5g: header is **22 bytes** — sprite fields are
copied from payload+10 (width→sprite+4), +12 (height→sprite+6),
+2/+4 (→sprite+0x4a/+0x4e), and the frame-data pointer is set to
**payload+22** (sprite+0xae), whose first `0xFF` byte offset is
stored at sprite+0xc2. Layout: `sheet_id@0, f2@2, delay@4, f6@6,
f8@8, width@10, height@12, anchor_x i16@14 (INFERRED), anchor_y
i16@16 (INFERRED), f18@18, f20@20`, then a **byte program** at +22:
small bytes are sheet-frame indices in played order (ping-pong,
wrap, and hold-by-repetition patterns observed, e.g. sseq982:
0,1,2,3,4,5,5,4,3,2,1,1), bytes `0xF5`–`0xFE` are control opcodes
(0xFB most common, often pre-terminator; full semantics UNVERIFIED),
`0xFF` terminates, and the rest of the fixed-size payload (24+10k
bytes) is zero padding — verified on all 1,735 shipped sseq
(terminator always present, padding always zero). `parse_sseq` now
enforces exactly that; the old "5-u16 frame records from +14" model
is superseded. Tests: 32/32 + blk0 17/17 (incl. exact program bytes
for sseq1160 and terminator/padding negative controls).

## 5i. Slice 10 results (font glyphs cracked)

`font` payloads are glyph tables over a `cbmp` sheet (loader at
0x449556 loads the sheet by the payload's first u16 via the cbmp
loader at 0x440db8). Layout (from the BITFONT.C search/draw code at
0x4496c8/0x4497b4): 4-byte header `{sheet_id u16, tracking u16}`,
then 10-byte records from +4: `[char+style u16][xoff u16][yoff u16]
[width u16][height u16]`, terminated by a char-0 record, zero
padding to 4+10k bytes. Glyph search compares the char byte against
record byte 0; the draw advance is `width + tracking` (computed at
0x449704 from the width field + header tracking byte — 15001
tracking 0, 15002 tracking 1). Font 15001: sheet 147×12 (digits +
`%()+,-.`), 18 records incl. a char-1 first record. Font 15002:
sheet 622×11 (full ASCII 33–125 + space, '&' absent), 94 records.
`render_text` crops glyphs from the sheet (index 0 transparent) and
advances by width+tracking when the glyph's char-field high byte
is 0; if nonzero it is a fixed tabular advance (15001: all glyphs
9; 15002 digits: 6 — draw code at 0x449704) — sample renders read
cleanly (`samples/font_text.png`: "Enemy Infestation 1998").
Tests: 34/34 + blk0 17/17.

## 5j. Slice 11 results (savegame sg** decoders)

All 20 shipped saves parse (counts: sggm 20, sgpl 713, sgwp 404,
sgpo 345, sgex 952, sgrm 776, sggl 540, sgmd 372) via parsers in
`tools/assets.py` (`save` CLI):

- **`sggm` (5836 B):** tick_ms u32@0 (313771 in save0000 = 5:13
  matches its title clock), title char[80]@206, timestamped comms
  log lines deeper in the payload (regex-extracted, `[mm:ss] …`).
- **`sgpl` (254 B):** name@0, sprite tags@32/36, weapon_ref i32@44,
  grid_x/y@64/66, sprite_a/b@68/70, role@78, health@82 (e.g. Ray
  Griffin: Janitor, hp100, grid (27,27), sprites 12070/12270),
  job char[32]@92 ("Commander", "Medical Officer", …), raw tail.
- **`sgwp` (62 B):** id/room/grid/type/template/holder + fields.
  **`sgpo` (442 B):** oid@0, pixel x/y at +426/+428 (only other
  nonzero word is @+4). **`sgex` (10 B):** exit name + 3 u16s.
  **`sgrm` (18 B):** room + 7 u16s. **`sggl` (332 B):** goal id +
  raw rest (mostly zero in save0000).
- **`sgmd` (606 B):** alien mind runtime: alien id@0, then 20 slots
  of 30 bytes: behaviour name char[4] (grow/spin/nest/atck/…),
  binary code/timer bytes@+4/+5 (can be non-ASCII — a strict
  6-char string parse fails on real saves; caught by the sweep),
  u16@+6, target tag@+8 (alien/colonist/room refs), raw rest.

Tests: `test_assets.py` 38/38 (synthetic builders, save0000 spot
values, all-saves sweep with exact counts), blk0 17/17.

## 5k. Slice 12 results (sseq program opcodes decoded)

The interpreter at 0x446300 switches on `byte - 0xF5` via a jump
table at 0x4462d4. Decoded opcode map (arities verified per handler):
bytes `<0xF5` = display sheet frame N; `F5` apply_variant (commits
the variant set by F6/F7 via a second global function pointer);
`F6` set_variant <id>; `F7` set_variant_indirect <table-index>
(looks up sprite+0x6e table, bounded by count sprite+0x72);
`F8` jump to mark (sprite+0xcc, saved by F9; if unset it
re-dispatches itself/stalls rather than skipping);
`F9` mark (saves return pc); `FA` seek <absolute program offset>;
`FB` restart program; `FC` delay_sound <n> (timer =
(call-result mod n) ×1000 per 0x44654e — callee identity UNVERIFIED); `FD`
delay_s <seconds×1000>; `FE` delay_ms <ms>; `FF` end (stops sprite,
fires completion callback at sprite+0xb6). `decode_program` in
`tools/assets.py` produces these events with operand/seek
validation. Examples: sseq982 plays 0,1,2,3,4,5,5,4,3,2,1,1 then
restarts; sseq1160 plays 15,1,2,3,4, set_variant_indirect(0),
5..12, set_variant_indirect(1), 13,14, restart. Tests: 40/40.

## 5l. Slice 13 results (goal payload extended parse)

`parse_goal` now extracts beyond type/text: field110 u8 (98%
nonzero shipped), room_ref char[4]@+116 when printable (type-10
goals carry their room there), and reference tokens
(`EX/RM/CO/AL/WE/SC/PO/CB##`) scanned from +370 with offsets —
e.g. Scen01 goal11 refs EX68,EX18,EX12,EX07… and goal12 RM40×2+SC03.
Layout map from corpus statistics (1,026 goals): header+text
0..109, block A fields 110..199, near-empty gap 200..299, then
condition/action data 300..1319 (block B starts at +370, nonzero in
100% of goals; @370 u16 values 1..48ish are counts/kinds). Full
condition/action semantics need `Goal.c`/`goalfn.c` disassembly —
`rest` (payload[110:]) is preserved verbatim for the future engine.
`sggl` (save-goal) is just {gid u16, state u16@2 (221/540 nonzero),
zero rest} — its 332-byte size is struct padding, not data.
Tests: 40/40 + blk0 17/17.

## 5m. Slice 14 results (sgmd mind-slot layout refined)

`sgmd` is a serialized runtime mind struct (writer at 0x43c6b1
copies 606 bytes verbatim): alien id@0, then 20 slots × 30 bytes:
behaviour name char[4]@+0, **timer i32@+4**, target char[4]@+8,
ref2@+12 (char[4] when printable, else a small u32 — union),
field@+16 u32 (rarely nonzero), ref3@+20 (`0xFFFFFFFF` = empty),
byte@+26, rest verbatim. Slot indices 15–19 are always empty in
shipped saves; occupied slots permute by alien type. Timer
invariants (all 372 shipped sgmd): `null` slots always timer=80;
full-corpus i32 ranges: `grow` −6..92, `wand` 0..127, `atck`
0..220, `suck` −56..126, `grab` 0..180, `hunt` 0..220, `weap`
0..190, `nest` 0..80, `heal` always 0 (i32 vs i16+sentinel is
corpus-indistinguishable — only 7 slots differ, all negative).
`parse_sgmd` now exposes
name/timer/target/ref2/f16/ref3/byte26 per slot (superseding the
slice-11 code_byte/byte5/f6 split, which misread the timer as
string bytes and rejected real saves). Tests: 40/40 + blk0 17/17,
incl. the all-saves null-timer invariant.

## 5n. Slice 15 results (goal blocks A/B structured)

The goal constructor at 0x40702c reveals the block structure:
**Block A** = 10 records × 26 bytes from +110 (loop `imul 0x1a`,
count 10): `{u16 id, u16 f2, i16 f4a, i16 f4b, 5×u32 tail@+6}`;
zero-id records are skipped at runtime. **Block B** = 24-byte
records from +370 (`imul 0x18` at 0x407194, cap 40): zero-id
records are *skipped* (scan continues — not a terminator; one
shipped goal fills all 40 slots with no zero), each record
`{u16 id, u16 f2, payload[20]}` where payload carries the
reference tokens (e.g. goal11 records: id6→EX68…, id6→EX56…,
id4→"mt01"…, id4→SC03…). `parse_goal` now exposes
`block_a` (all 10) and `block_b` (nonzero-id records) alongside the
slice-13 refs scan; payload semantics per (id,f2) pair remain
UNVERIFIED pending deeper Goal.c analysis. Tests: 40/40.

## 5o. Slice 16 results (interactive viewer)

`tools/viewer.py` (tkinter, stdlib only): `build_scene(map, scen)`
pure-logic scene model (floor RGB rows, rooms, doors, map objects,
lply/lwea spawns via grid_to_pixel) + GUI shell (scrollable canvas,
magenta room polygons, yellow door rings, red objects, green/cyan
spawn dots, click-to-inspect status via describe_at). Verified
three ways: headless tests (`test_viewer.py` 3/3: Map1+Scen02 dims/
counts, all 27 lply spawns inside their room polygons, synthetic
describe_at), live launch on DISPLAY :0 with screenshot
(`samples/viewer_window.png` — floor + overlays rendering, spawns in
rooms), and regression suites (assets 40/40, blk0 17/17). Passing a
mismatched --scen still draws its spawns (caller choice, no pairing
validation). Launch:
`python3 tools/viewer.py "Jogo original/Enemy Infestation/Map1.res"
--scen "Jogo original/Enemy Infestation/Scen02.res"`.

## 5p. Slice 17 results (animated colonist sprites in viewer)

Viewer now animates lply spawns: each gets a SpriteAnim from the
Stdres walk sheet (sseq 1160 → cbmp 1000, 35×55 frames, delay
50 ms, anchor (5,45)) playing its decoded frame events in order
(15,1..14, restart) via a Tk `after` tick. Screenshot-verified
live (`samples/viewer_anim.png`). This mapping is a documented
PLACEHOLDER: patr template sprite fields (idx4/idx5) do not
resolve to entry ids in any shipped file (likely runtime sprite-bank
ids), so all colonists currently share the Trooper walk sheet;
correct per-class/per-direction sequence selection needs the
player.c template-assignment logic. Tests: viewer 4/4 (sprite
counts/dims/anchors/frame indices), assets 40/40, blk0 17/17.

## 5q. Slice 18 results (alien spawn portraits; patr bank ids unresolved)

Viewer now distinguishes alien `lply` spawns (tag `al<digits>`,
empty name): instead of the colonist walk sheet they get their actual
`sprite_a` portrait cbmp (12000/12001/12002, 67×99) anchored
bottom-centre at the spawn pixel, cached per sprite id. Colonists
keep the animated placeholder. Scen02 has no alien `lply` spawns
(its aliens emerge at runtime via sgmd); Scen01 has 19 (Map2
pairing verified live, `samples/viewer_alien_portraits.png`).
Patr template investigation: field15 values (1000,2000,...) match
existing sheet cbmp ids for 11/21 templates (e.g. Trooper→cbmp1000/
sseq1160 sheet, Commander→cbmp10000) but dims often disagree with
patr dims and 10 templates have no such cbmp — likely runtime
sprite-bank bases, not directly usable; correct per-class sequence
selection still needs the player.c assignment logic. Tests:
viewer 5/5 (incl. Map2+Scen01 portraits=19, sprites=7), assets
40/40, blk0 17/17.

## 5r. Slice 19 results (alien classification by sprite_a range)

Tag-pattern classification (slice 18) missed most alien spawns:
tags are designer free-form ids (al##, AL##, aln#, XT##, AA##,
COC#, BAB#…). The robust species signal is the portrait cbmp id
range, visually verified: 12000–12006 = alien heads (67×99),
≥12010 = human portraits (68×100), 0 = no portrait. Viewer now
classifies `is_alien = 12000 <= sprite_a <= 12009` (walk animation
only for sprite_a ≥ 12010). Effect: Scen02 goes from 27 "colonists"
to 7 animated colonists + 20 alien portraits (empty-name
COC/AMB/XE/BAB… spawns); Scen01 unchanged (19 aliens + 7 colonists,
same by either rule). Named robots with alien-range portraits
(ROB1 "Big Rick" 12005) classify alien by their actual bitmap.
Tests: viewer 5/5, assets 40/40, blk0 17/17; screenshot
`samples/viewer_scen02_aliens.png`.

## 5s. Slice 20 results (Ghidra decompile; Goal.c semantics cracked)

Ghidra 12.2 headless decompiled Ei.exe: 1,805 functions, 0 failures
(`tools/ghidra-project/decompiled.c`, script
`tools/ghidra-scripts/DumpAllDecompile.java`). Cross-checked against
proved ground truth (snd8 loader 0x4505f9 in FUN_0045056c, sseq interp
0x446300, font loader ~0x449530, goal loader 0x407324, spriteLoadSeq
0x445a70) — decompiler output is reliable for this binary, though
Watcom register conventions garble some tails (goal ctor shows a
spurious "does not return"; r2 used for byte-level proof).

Goal engine semantics (ctor 0x40702c, Ghidra + r2):
- Goal object is 180B (0xb4): id@0, state u16@2, gtype@0xe (payload
  +0), text@0x10 (payload+2, len limit 0x63), links at obj+0x78/0x7e
  and +0x80/0x86 from payload+102/104/106/108 (goal-id + expected
  state pairs, resolved by id in 0x4073c8/0x407408, state compared
  in 0x407654), block-A list head +0x88, block-B list head +0x9c,
  class tag 0xc0a1 @+0xb0. Text therefore effectively ends at
  payload+101; parser text slice tightened to p[2:102] (no shipped
  goal has text reaching the link bytes).
- Block A (10×26B @+110): ctor skips rid==0, allocates 32B nodes
  {fn_va@0, op@4, operand@8 (signed), params@12..31}. op = f2,
  operand = f4a, params = all of tail (record+6..25, 5 dwords;
  copy loop @0x407153 runs 5 iterations to sentinel edi+20+i*26,
  node+12..31 fills the 0x20 alloc exactly). fn_va resolved by
  rid from static table VA 0x45e318
  (stride 8 {rid, fn_va}, zero-terminated, 35 entries).
- Evaluator 0x4075ec: AND over all block-A nodes; calls
  fn(&node.params) (edx=node+12), compares signed result vs operand
  via jump table 0x4075dc: op0 ==, op1 !=, op2 > (setg), op3 <
  (setl) — r2 at 0x407617-0x407636. Empty list returns 1 (true).
  Shipped ops are exclusively {0,1,2,3} (990/121/176/43).
- Block B (40×24B @+370): ctor skips rid==0, allocates 34B nodes
  {fn_va@0, state@4=0, f2 word@8, payload@10..29, kind@0x1e}. The
  whole 20B payload is copied (loop @0x407264, 5 iterations to
  sentinel edi+20+i*24; node+10..29 + kind@30..33 fills the 0x22
  alloc exactly). fn_va + kind (∈{1,2})
  resolved by rid from static table VA 0x45e438 (stride 12
  {rid, fn_va, kind}, 59 entries). Executor 0x407764 branches on
  kind: 1 = fire fn(1) when word@8*1000==0 else arm timer at
  node+4 via tick getter 0x443c5c; 2 = same but gated on global
  DAT_00461434 (getter 0x433f38) != 1. gtype==10 tail-calls
  0x422988 after actions.
- Condition/action fn bodies themselves (0x407800+, 0x4088cc+...)
  are reachable only through these tables (Ghidra created no
  functions there) — per-rid fn semantics remain UNVERIFIED.

Implemented in tools/assets.py: GoalBlockA.op/operand/params,
GoalBlockB.copied, Goal.link_a/link_b, parse_goal_tables() (bounds-
checked Ei.exe table parser), goal_op_passes(), evaluate_block_a().
Tests: test_assets 45/45 (5 new: copy fidelity, op truth table with
signed/boundary discrimination, AND semantics, real-exe tables
35/59 + full shipped-rid resolution sweep over all 41 scenarios,
garbage rejection), blk0 17/17, viewer 5/5.

Also mined (documented, not yet implemented): patr spawn path
0x41451c/0x41aafc copies the 88B patr template into the runtime
object at +0x74 and calls ctor 0x413bd8 with patr+34 (fields[0]),
spawn x/y (+0x30/+0x32), +0x44, byte+0x42, int+0x2a, name+10,
flag byte+0x43&2 — next slice candidate for correct per-class
sprites. MIND loader at 0x437570, sgmd writer reference 0x43cba0.

## 5t. Slice 21 results (per-class spawn sprites; engine template assignment)

Player spawn path cracked (scenario loader 0x41f9d4 -> spawn
0x41451c -> ctor 0x413bd8 -> spriteLoadSeq 0x445a70):
- `lply.f46` (u16@+46) is the patr template id — spawn seeks
  'patr' id=f46 (0x414535 `mov bx,[edx+0x2e]`). Every shipped f46
  resolves to a Stdres patr (21 kinds).
- Initial sequence id (ctor 0x413ded): `1000 + 8*patr.fields[0] +
  variant`, variant = lply.role for 0..7; roles 8/9 are randomized
  by the engine via FUN_43fa07()%8 (0x414574) — viewer uses
  variant 0 deterministically. fields[0] == patr id except
  Mechanic/Cook/Janitor (37/38/39 -> shared block 27). All 2,338
  shipped spawns resolve to an existing sseq under this formula.
- Ctor switch on f46 (0x413bf2, JT 0x413ba8) forces alien portrait
  sprite_a: kind 5->12000, 6->12001, 7->12002, 8->12003,
  9->12004, 11->12006. Species classification is therefore by
  f46 kind, not sprite_a range. Cross-tab over all spawns:
  colonist-kind/human-sprite 647, colonist-kind/alien-sprite 10
  (f46=10 Robot, sprite 12005 — animated via sseq1080), alien-kind
  sprite_a=0 87 (now portrait-forced correctly), alien-kind/
  alien-sprite 1594.

Viewer: colonists/robots now animate with their true per-class,
per-variant sequences (sheet/dims/anchor from the resolved sseq;
GUI frame cache keyed by (sheet_id, frame)); aliens get the
kind-forced portrait. The shared sseq1160 placeholder is gone.
Screenshot `samples/viewer_perclass.png`. Known viewer limits:
lply byte+67 bit0 (439 spawns clear) gates spawning in the
single-player loader path (0x41f9d4 tests it) but has different
meaning in other modes — viewer still shows all spawns;
roles 8/9 variant is engine-random (viewer picks 0); aliens
could also use the same sseq formula (their blocks exist) —
portraits kept for now. Tests: assets 47/47 (2 new: helper
values + full-corpus template resolution with exact cross-tab),
viewer 5/5 (per-spawn sheet/dims/anchor/frame asserts for
Scen01+Scen02 colonists), blk0 17/17.

## 5u. Slice 22 results (animated alien sprites; per-sprite tick timing)

Alien spawns go through the same ctor path as colonists
(0x41451c -> 0x413bd8 -> 0x445a70), so they too have a true
initial animated sequence: `1000 + 8*patr.fields0 + variant`.
All 1,681 alien-kind spawns resolve (Cocoon 1040, Grub 1048,
Warrior 1056, Thinker 1064, Hunter 1072, Queen 1088 blocks).
Viewer now animates every lply spawn; the static portrait
path (and Portrait/Scene.portraits) is removed — the
kind-forced portrait ids remain documented in assets.py
(`alien_portrait_id`) as engine facts, but no longer used for
rendering. Screenshot `samples/viewer_aliens_anim.png`
(Map2+Scen01: green alien sprites clustered on the dock).

Alien-kind delays vary (50ms x1369, 60ms Thinker x148, 70ms
Hunter x164), so the GUI tick changed from one global timer
at sprites[0].delay to a 10ms loop advancing each sprite only
when its own delay elapsed (per-item frame index + accumulator).
Tests: viewer 6/6 (Scen02: 27 sprites incl. Warrior/Grub at
the shared COC5/COC1 pixel; Scen01: 26 sprites, al03 Warrior
spot-check; new delay-variance test: Scen08 Hunter AH01
sheet4800 51x67 anchor(12,52) delay70), assets 47/47,
blk0 17/17.

## 5v. Slice 23 results (alien behaviour dispatch table cracked)

MIND.C structure (Ghidra): loader 0x437570 seeks each 'mind'
template and, per 6-byte slot, calls dispatcher 0x437610 with the
slot-name fourcc in ebx. The dispatcher is a binary-search cascade
over 16 behaviour names; each leaf calls registrar 0x437ec4, which
allocates a 28B behaviour node {name@0, params@4, fn_a@8, fn_b@16,
payload@20, size@24} on the alien's behaviour list (obj+8),
rejecting duplicate names (error via 0x44abe0). Leaf payload sizes:
grow 8, spin 6, nest 8, atck 26, wand 12, buld 4, heal 12, weap 16,
lock 12, ambu 32, hunt 28, grab 28, suck 12, lure 10, expl 28,
null 0. spin/nest register ONLY when FUN_00416d0c() == 11, i.e.
word[obj+0xcc] == 11 (Queen kind f46=11) — queen-gated behaviours;
other kinds silently skip them (why templates list spin/nest for
non-queen minds without effect).

Corpus facts (all saves + Stdres): template slot names ⊆ dispatch
set (13 templates, no duplicate names within a template); sgmd
slot names ⊆ dispatch set ∪ {empty}; invariants: 'null' slots
timer==80 always (372/372 over all 20 saves incl. SAVE9999.RES),
empty slots timer==0 (3446, name is 4 NUL bytes), 'heal' timer==0
always (350/350). Per-behaviour
timer ranges vary (wand mostly 120, atck mostly 0, grow spread) —
timers are live cooldown counters saved verbatim by writer
0x43cba0, which walks the same obj+8 behaviour list.

Implemented in tools/assets.py: MIND_BEHAVIOURS table,
mind_behaviour() first-4 lookup, SgmdSlot.behaviour_size.
Tests: assets 50/50 (3 new), viewer 6/6, blk0 17/17.
Still UNVERIFIED: per-behaviour fn_a/fn_b bodies (grow/nest/atck
executor semantics), which mind template each patr kind selects,
and the sgmd load-side reconstruction of behaviour nodes.

## 5w. Slice 24 results (mind template selection at spawn)

Ctor 0x413bd8 attaches the mind after sprite setup (r2
0x4141e4-0x414226): obj+0x74 word (copied patr f0) compared to 1 —
- f0==1 (alien kinds 5,6,7,8,9,11 + Robot 10): template id =
  word[esp+0x4c] stack arg, stored obj+0x1f6, passed as edx to
  attach 0x4373d0 -> loader 0x437570 (seek 'mind' id=ecx&0xffff
  via ctx [0x4635ec]).
- f0==0 (all colonist kinds): template id = 2 (mind2 = 'null' only).
The stack arg is spawn-pushed lply word@+68 (0x4145bb push
word[esi+0x44]; arg order variant/patrptr/sprite_a/sprite_b/
word44/... by esp accounting from ctor entry). Corpus: word@68
for f0==1 spawns ∈0..13 (0 = no such template, seek misses:
693 spawns start mindless); f0==0 spawns have word68==0 except
exactly 1 (f46=33) — branch ignores it. Counts: f0==1 spawns
1691, f0==0 spawns 647. Saved sgmd behaviour sets are supersets
evolving over life (e.g. mind1 aliens save 13 behaviours =
mind1 minus queen-gated spin/nest), so spawn template ≠ saved set
in general.

Implemented: Lply.mind_template_id (tail[8] @+68),
mind_template_for(patr_f0, word68). Tests: assets 52/52
(2 new), viewer 6/6, blk0 17/17. UNVERIFIED: behaviour
acquisition over life (which fn adds behaviours), per-template
selection for dynamically spawned aliens (0x41acd8 path), and
whether word68==0 seek failure is silent in all modes.

## 5x. Slice 25 results (grow behaviour semantics)

Runtime behaviour node (registrar 0x437ec4): {name@0, timer@4,
fn_a@8, fn_b@16, payload@20, size@24}. Save writer 0x43e3e8
serializes node+0 -> slot name, node+4 -> slot timer verbatim,
then per-behaviour payload pointers dereferenced into slot
target/ref fields. Callback 0x43d428 skips aliens whose mind is
null-only (count==1 and name=='null') — mindless aliens get no
sgmd entry.

grow (init 0x435020, fn_b 0x4350b4, fn_a 0x435248; payload 8B:
+0 owner ptr, +4 progress):
- Init timer = clamp_above((80 - field24) + rand%30) at 79
  (no lower clamp; saved grow timers reach -6..92 over 20 saves,
  343 slots — re-arming via FUN_437fe4/FUN_437fe8 explains >79).
- fn_b poll: kinds other than 5 (Cocoon)/6 (Grub) -> noop; stage
  counter (obj+0x76 kind5 / +0x7a kind6) <=0 -> timer = rand%10;
  progress < field24 -> progress++; progress >= field24 ->
  timer!=0 ? timer++ : timer = 80 - rand%10.
- fn_a actuation: vtable+0x68 gate via FUN_40f2c0; Cocoon with
  counter76>0 morphs to Grub (consumes 1); Grub consumes 1 from
  counter7a (abort if <=0), scorer FUN_435160 picks 7/8/9 by
  population-weighted percentages (FUN_417934 counts living
  kind members), consumes a 2nd counter7a unit; then morph call
  chain (0x416d14/0x40bcb4), behaviour reset by name (0x414df4
  'grow'), progress=0, timer = rand%10.

Implemented as pure helpers in tools/assets.py:
grow_initial_timer, grow_progress_step, grow_actuation,
grow_rearm_timer. Tests: assets 56/56 (4 new: formula
boundaries, all five fn_b branches, double-consume actuation,
20-save grow corpus), viewer 6/6, blk0 17/17. UNVERIFIED:
scorer 0x435160 exact arithmetic (FUN_417934 population counts
and divisor fields at cur+0x10/14/18 — helper takes scorer_result
as a parameter), executor cadence (when fn_a vs fn_b fire), and
payload layouts of the other 15 behaviours.

## 5y. Slice 26 results (grow scorer arithmetic cracked)

FUN_00435160 scorer (r2 @0x435160-0x435247): for kinds 7/8/9 it
computes score = (100 * living_count) / divisor with signed idiv
(the shl/sub/shl expansion is x100), divisors = dword fields
[cur+0x10], [cur+0x14], [cur+0x18] of the current-alien global
[0x466f68]; divisor 0 -> score INT_MAX (lane excluded). Living
counts come from FUN_00417934(kind): walks alien list
DAT_004644d4 counting members with word[member+0xcc]==kind and
FUN_00415258()==0 (alive check). Selection is strict-less-than:
8 only if strictly smallest, else 9 if strictly smallest, else
7 (Warrior) — ties always fall through to Warrior.

Implemented: grow_score (trunc-toward-zero division, INT_MAX
zero-divisor lane), grow_scorer (counts+divisors -> kind).
Tests: assets 59/59 (3 new: lane values incl. negative-divisor
truncation discrimination, selection/tie matrix, actuation
integration), viewer 6/6, blk0 17/17. UNVERIFIED: semantic
identity of divisor fields (cur+0x10/14/18) and of FUN_415258's
alive predicate; scorer input plumbing at the call site beyond
the verified `call 0x435160` @0x43529a.

## 5z. Slice 27 results (mind executor architecture mapped)

Registrar FUN_00437ec4 fully decoded (r2): walks list at
head+8 comparing name dwords; duplicate -> error-log return
(FUN_44abe0 code 0) with NO registration/init. New node (28B):
{name@0, timer@4 = ebx at call (dispatcher leaves pass 0),
fn_a@8, fn_b@16 (either defaults to stub 0x437ec0 when null),
payload@20 (FUN_44dc6c(size) when size!=0), size@24}; then init
called as init(eax=node, ebx=owner, edx=payload) when non-null.
Lookup FUN_00437f7c: same walk, returns node ptr or 0.
Predicate BST @0x437c54: returns 1 iff fourcc in the 16-name
dispatch set (no queen-gating), else 0.

Gate FUN_00437bf0: kind==10 (Robot) -> 0; else needs 'expl' or
'ambu' behaviour present (lookup order expl, then ambu); then
rand%100 < dword[cur+0x7e] (signed) -> 1 else 0.

Update loop FUN_0041852c (called from alien update 0x418324):
for aliens with word[obj+0x74]==1 (f0==1 kinds) and kind match
(arg eax, 0 = any): dispatcher('hunt') via stub 0x4375f4
(ensure-register; duplicates take the registrar error-return),
obj+0xd0 byte |= 4, then FUN_414744/FUN_42a8dc/FUN_42ba24
refresh chain (identities UNVERIFIED). Stub ecx=1/0 values are
not consumed by the dispatcher BST (leaves overwrite ecx).

Implemented: mind_name_known, mind_lookup, behaviour_gate.
Tests: assets 62/62 (3 new), viewer 6/6, blk0 17/17.
UNVERIFIED: the actual fn_a/fn_b dispatch site (who calls node
fn pointers per tick and timer decrement cadence), identities
of the 41852c refresh chain, divisor-field semantics, and
per-behaviour payload layouts beyond grow.

## 5aa. Slice 28 results (hunt behaviour target lifecycle)

hunt payload (28B, init 0x435534): +0 owner, +4 snapshot of
owner[+0x68], +8 current target, +12 aux (last-target state),
+16 candidate target, +20 retry countdown, +24 wait counter;
init zeroes +8/+12/+16/+24.
fn_b (0x43555c): dead-owner check FUN_415798 -> timer=0 exit;
target validity via FUN_415258 (clears +8/+12 when target dead);
candidate validity via FUN_415240; retry countdown: Hunter
(kind 9) exempt, else 0->reload 15, >0 decrement and reaching 0
clears target+aux (@0x4355ce-0x4355ee). Candidate search via
FUN_435bc0(range 0xdc=220) into +16; adopts candidate into +8
when closer (distance via FUN_415978/FUN_40f850 in fn_a) or when
target null (fn_a head @0x435712). Movement/attack actuation
continues past 0x435793 (FUN_41672c comparison vs payload+12) —
not fully decoded this slice.
Corpus: 258 hunt slots over 20 saves, timers {0:245, 220:13};
targets are runtime alien ids (sgmd space).

Implemented: hunt_countdown_step, hunt_adopt_target,
hunt_retarget. Tests: assets 65/65 (3 new), viewer 6/6,
blk0 17/17. UNVERIFIED: fn_a tail actuation (move/attack calls
after 0x435793), FUN_435bc0 candidate search semantics,
payload+12/+24 exact roles, fn_b head branches beyond 0x4356a7.

## 5ab. Slice 29 results (hunt actuation + candidate search)

fn_a tail (0x435786-0x435803): payload+12 tracks
FUN_41672c(target) state (first call ebx=0; when the result
differs from payload+12, refresh call with ebx=2 stores the new
value — ebx=2 is the CHANGED flag tested at 0x4357c8, distinct
from the edi retarget flag tested at 0x4357d9). Then owner-state
FUN_416a58(owner): nonzero -> FUN_40bcb4(order 0x12=18,
ebx=0, ecx=0, stack 0,0) and ebx=1. Order 1 to current target
(FUN_40bcb4 edx=1, ebx=target, eax=payload+4 snapshot) issues
unless ebx==0 (unchanged and no 0x12 pre-order) AND
FUN_40be18(payload+4)!=0 AND not retargeted
(busy-and-settled suppression @0x4357c8-0x4357ee). Afterwards
FUN_414df4('hunt') resets the behaviour timer unconditionally.
FUN_40bcb4 is the shared order-issue entry (also grow morph
edx=0xc); order-code meanings beyond 1/12/18 UNVERIFIED.

Candidate search FUN_435bc0(seeker eax, range ebx=0xdc,
out edx): computes esi=FUN_416cfc(seeker) first; previous *edx
passing FUN_40be18(vtable) and FUN_415248(alive) checks is
released via FUN_40bdf0 and zeroed (je skips on either check
failing); then *edx=esi when found (0 -> return 0);
kind-based follow-up branches (kind 5/6 adjustments) continue
past 0x435c2b (not fully decoded).

Implemented: hunt_actuation(state416a58, busy40be18, retargeted,
changed=False) -> order-code list. Tests: assets 66/66 (1 new matrix test),
viewer 6/6, blk0 17/17. UNVERIFIED: FUN_41672c/FUN_416a58/
FUN_40be18/FUN_40bcb4 internal semantics (order codes treated
as opaque), FUN_435bc0 kind branches after 0x435c2b, payload+12
exact meaning.

## 5ac. Slice 30 results (atck behaviour head + effective range)

atck payload (26B, init 0x435990): +0 owner, +4 owner[+0x68]
snapshot, +8 candidate slot (search out), +12 secondary target,
+16 lastRange (init -1), +20 word counter, +22 wait.
fn_b (0x4359bc): candidate search FUN_435bc0(range 0xd2=210,
out=payload+8); on miss, secondary target via FUN_41672c +
FUN_417e3c(range 0x10) + FUN_4104b8 into +12; range refresh via
FUN_416b80 when lastRange<0. Timer re-arm @0x435a27: node timer
:= wait + effective_range, then wait-- when >0.
Candidate-search effective range (0x435c17-0x435c4c): kind 5 ->
0; kind 6 -> range_param if distance < 12 else 20; else
range_param. (Explains saved atck timers: 210..220 = 210+wait,
20 = Grub-far case.)
fn_a head (0x435a48): FUN_40f2c0(payload+4)!=0 -> immediate
return; wait==0 -> wait=10; FUN_416a58(owner)!=0 -> order 0x12
pre-order + ebp=1; then secondary-target search (same helpers
as fn_b) and range/counter gates @0x435abf+ (attack actuation
tail not fully decoded).

Implemented: atck_effective_range, atck_timer_add,
atck_actuation_head. Tests: assets 70/70 (4 new), viewer 6/6,
blk0 17/17. Corpus: 370 atck slots, timers {0:332, 20:1,
210..220:37}. UNVERIFIED: fn_a attack tail after 0x435ae3,
FUN_416b80/FUN_417e3c/FUN_4104b8 semantics, word+20 counter role.

## 5ad. Slice 31 results (atck attack/seek actuation tail)

fn_a after the secondary-target search (@0x435abf+): payload+8
candidate slot cleared; lastRange refreshed via FUN_416b80 when
negative. Attack gate @0x435ade: range(owner) != lastRange OR
word counter (payload+20) != 0 -> seek path; equal + zero ->
attack path: distance via FUN_41c9b4/FUN_40f850 to secondary
target (+12); dist < 9 (signed) fires FUN_41cef4 pulse; order 6
issued via FUN_40bcb4 (stack args: FUN_41c9b4(target2,6) result,
ebp pre-order flag; ebx=edi, the FUN_41672c(owner)=[owner+0xf2]
state value). Seek path
@0x435b2a: counter==0 arms counter=1 via iterator callback
0x435ba0 (FUN_4103b8 walk -> lookup 'atck' -> word+20=1; the
store is conditional on iterator invocation and lookup hit —
atck_seek_step takes an `armed` parameter for that outcome);
candidate FUN_416cfc -> payload+8; found -> order 1 to candidate
+ FUN_414df4('atck') reset; not found -> word+20=0. Secondary
target missing (head je) -> lastRange=-1, counter=0, seek.
All paths end with FUN_414df4('atck') behaviour reset.
Counter domain {0,1} by construction.

Implemented: atck_attack_gate, atck_attack_orders,
atck_seek_step. Tests: assets 73/73 (3 new), viewer 6/6,
blk0 17/17. atck is now modelled head-to-tail except callee
internals (FUN_416b80 range getter, FUN_41c9b4/FUN_41cef4,
FUN_4103b8 iterator semantics, FUN_40f850 distance).

## 5ae. Slice 32 results (wand behaviour timer + direction branches)

wand payload (12B): +0 owner, +4 owner[+0x68] snapshot,
+8 countdown. Init (0x435c58): countdown=0, timer = rand%40.
fn_b (0x435c84): Cocoon (kind 5) pins timer=0 (countdown
untouched); other kinds: timer+=8 while timer<120
(437fe4), then countdown>0 decrements and reaching 0 resets
timer=40. Corpus (343 slots, 20 saves) matches exactly:
170 slots at cap 120, ladder 40/48/.../120 by 8s, max 127
(119+8 overshoot), plus init rand%40 stragglers.
fn_a (0x435cd8): busy gate FUN_40be18(payload+4)!=0 -> return;
countdown==0 -> reload 15; r=rand%10 pick: r<6 near-wander
(FUN_40f7d0 blocks + FUN_410160), 6<=r<8 FUN_410218,
r>=8 FUN_410100(ebx=4); result 0 -> return; coordinate-delta
direction computation follows (past 0x435d7d, not decoded).

Implemented: wand_fn_b_step, wand_direction_branch,
wand_init_timer. Tests: assets 77/77 (4 new), viewer 6/6,
blk0 17/17. UNVERIFIED: fn_a direction tail past 0x435d7d,
FUN_410160/FUN_410218/FUN_410100 semantics, countdown reload
site interaction with executor cadence.

## 5af. Slice 33 results (heal behaviour)

heal payload (12B, init 0x436b18): +0 owner, +4 target (0 at
init), +8 owner[+0x68] snapshot.
fn_b (0x436b80): FUN_41564c(owner)==0 -> untouched.
Else pool scan (FUN_4103b8 + callback 0x436b2c: alive
FUN_415258, type FUN_415694, nearest by FUN_40f850 distance to
seeker global [0x466f38], best in [0x466f30]): nothing found ->
timer=0; found -> payload+4=target, timer=200 (0xc8), and if
dist(owner,target) < 36 (signed) timer+=60 -> 260.
fn_a (0x436c18): FUN_40f2c0(payload+8)!=0 -> return; else order
0x13 (19) to payload+4 target via FUN_40bcb4 (ecx=1), reset
'heal', timer=0. Explains corpus: all 350 saved heal timers
are 0 (fn_a always resets after issuing; saves snapshot the
idle state).

Implemented: heal_fn_b_timer, heal_actuation. Tests:
assets 80/80 (3 new), viewer 6/6, blk0 17/17. UNVERIFIED:
callback 0x436b2c candidate predicate details (FUN_415694
identity), FUN_41564c gate semantics, order-19 effect at target.

## 5ag. Slice 34 results (grab behaviour head decisions)

grab payload (28B, init 0x4363f8): +0 owner, +4..+20 zeroed,
+24 owner[+0x68] snapshot.
fn_b routing (0x4364b0): Cocoon (kind 5) or FUN_416cd4(owner,
512)==0 -> timer=0 shared tail @0x436723. Occupied
(FUN_416a58(owner)!=0): payload+4=state; if busy40be18 AND
FUN_415424(state) AND payload+8 AND FUN_425d74(payload+8) all
nonzero -> clear +4..+20, timer=0; else timer=180 (0xb4).
Scan (state==0): FUN_414e24(owner)!=0 -> clear + timer=0;
busy40be18!=0 -> ret unchanged; else rand%2 + cur+0x40/+0x3c
comparisons gate the candidate scan (callback 0x436428 tracking
best in global [0x466f44], kind-ordered via FUN_416d0c compares);
on hit stage = 3 iff cur+0x40<cur+0x3c and rand%4!=0 else 2,
timer=180, payload+4=best.
fn_a head (0x436778): busy40be18(payload+24)!=0 or
[cur+0x30]==0 -> ret; FUN_416a58(owner)==0 -> order 0x11 (17)
with payload+8/+12/+16 cleared; else FUN_415424 gate ->
stage/payload+20 machinery (stage==3 search via FUN_425f00
continues past 0x436854, not decoded).

Implemented: grab_fn_b_head, grab_clearing_path,
grab_stage_pick, grab_actuation_head. Tests: assets 85/85
(5 new), viewer 6/6, blk0 17/17. Corpus: 208 grab slots,
timers {0:206, 180:2} — exactly the fn_b outcomes.
UNVERIFIED: fn_a stage machinery past 0x436854, scan callback
0x436428 predicate details, FUN_416cd4/FUN_425d74/FUN_415424
semantics, order-17 effect.

## 5ah. Slice 35 results (buld behaviour)

buld payload is 4B (owner only). Init (0x436ed4): timer =
rand%60. Eligibility (fn_b 0x436ef4 / fn_a 0x436f6e): kind==7
(Warrior) AND cur+0x3c < cur+0x48 AND cur+0x3c < cur+0x20
(signed strict). fn_b: eligible and timer<150 -> timer+=2.
fn_a (0x436f40): busy FUN_40be18(edi)!=0 -> untouched ret;
ineligible or FUN_41163c(pos)!=3 -> timer=0; else up to 3 site
tries (FUN_40fc00/FUN_40fc78/FUN_404fe8/FUN_40511c chain):
site found -> order 0xe (14) via FUN_40bcb4 + 'buld' reset +
timer=0; no site -> timer=80 (0x50). Corpus: 343 slots,
timers 0..118 (init rand%60 +2 climbs, resets frequent).

Implemented: buld_init_timer, buld_eligible, buld_fn_b_step,
buld_actuation. Tests: assets 90/90 (5 new), viewer 6/6,
blk0 17/17. UNVERIFIED: site-search callee internals
(417e28/41163c/40fc00/40fc78/404fe8/40511c), population field
semantics at cur+0x3c/0x48/0x20, order-14 effect.

## 5ai. Slice 36 results (expl behaviour kind switch)

expl payload (28B, init 0x435eb4): +0 owner, +4 snapshot,
+8..+27 zeroed via FUN_44e1a0; timer = rand%20.
fn_b (0x435f08) is a jump-table switch on kind-5 (JT @0x435eec:
[435f2c, 435f37, 435f4c, 435f4c, 435f4c, 435f87, 435f72]):
Cocoon(5) timer:=0; Grub(6) timer<140 -> +1; Warrior/Thinker/
Hunter(7/8/9) timer<140 -> +(5 if FUN_4117a8(FUN_41672c(owner))
==0 else 1); Robot(10) and default (kind<5 or >11) -> +5 via
0x435f87; Queen(11) -> +2. Cap compare signed jge 140 on
pre-increment timer (overshoot to at most 144 observed).
fn_a head (0x435fa4): kind5 -> timer0 shared tail; kind6 ->
rand%2==0 proceed else timer=0-and-ret; other kinds:
FUN_40be18(payload+4)!=0 -> ret, else proceed to
FUN_41672c(owner, 0x4360ec) + list ops @0x4360xx (not decoded).

Implemented: expl_init_timer, expl_fn_b_step,
expl_actuation_head. Tests: assets 94/94 (4 new), viewer 6/6,
blk0 17/17. Corpus: 222 expl slots, timers 0..144.
UNVERIFIED: fn_a body past 0x436027, FUN_4117a8 semantics,
FUN_44e1a0 exact zeroing span, order codes in expl actuation.

## 5aj. Slice 37 results (ambu behaviour phase logic)

ambu payload (32B, init 0x4360fc): +0 owner, +4 snapshot,
+8 phase word, +10 flag word, +12.. zeroed (FUN_44e1a0 x4);
timer=0 at init; first init registers a global 30000ms timer
callback (0x436144 via FUN_443c5c into [0x466f4c]) driving the
global phase word [0x466f74].
fn_b (0x4361a4, JT @0x436188 [4361c8,4361d1,4361e6,4361e6,4361e6,
436200,4361c8] for kinds 5..11): Cocoon(5)/Queen(11) timer:=0;
Grub(6) <165 -> +1; Warrior/Thinker/Hunter(7/8/9) <165 -> +2;
Robot(10) and default -> phase logic only. Phase sync
@0x436200: global != payload phase -> adopt (global==0:
timer>=165 re-rolls rand%20 via 437fe8, flag word+10 cleared);
then flag!=0 and FUN_436334(payload)!=0 -> timer:=165.
fn_a (0x43626c): unconditional timer:=rand%20 at entry;
kind5/busy40be18/helper436334==0/empty list -> ret; else pick
random list element (FUN_44e37c) + FUN_410218 + order 6
(actuation tail past 0x436312 not decoded).

Implemented: ambu_fn_b_step (full phase model),
ambu_actuation_head. Tests: assets 98/98 (4 new), viewer 6/6,
blk0 17/17. Corpus: 249 slots, timers 0..166.
Callback 0x436144 (decoded in slice-37 audit): toggles global
phase word [0x466f74] 0<->1 and re-registers itself via
FUN_443c5c with period 0x7530 (30000) when phase nonzero /
0x1388 (5000) when zero.
UNVERIFIED: FUN_436334 helper,
fn_a tail past 0x436312, FUN_44e1a0 zeroing span exactness.

## 5ak. Slice 38 results (lock behaviour)

lock payload (12B, init 0x4369ec): +0 owner, +4 target,
+8 owner[+0x68] snapshot; timer = rand%20.
fn_b (0x436a14): FUN_416cd4(owner,8)==0 or target search
FUN_411014(FUN_41672c(owner))==0 -> timer=0; else payload+4 =
target, timer==0 -> rand%20, timer<160 (signed) -> timer+=2.
fn_a (0x436a9c): range==0 or busy FUN_40be18(payload+8)!=0 ->
ret untouched; else FUN_425f74(FUN_404ce4(target))!=0 issues
order 8 (edx=8, stack arg 4) + 'lock' reset; timer:=rand%20
unconditionally on the fallthrough path.
Corpus: 249 slots, timers 0..66 (239 zero — most locks idle).

Implemented: lock_init_timer, lock_fn_b_step, lock_actuation.
Tests: assets 101/101 (3 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_416cd4 range semantics, FUN_411014 target
search, FUN_404ce4/FUN_425f74 chain, order-8 effect.

## 5al. Slice 39 results (suck behaviour)

suck payload (12B, init 0x437200): +0 owner, +4 target,
+8 snapshot; timer = rand%60.
fn_b (0x43722c): Cocoon(5) timer:=0; FUN_416a58(owner)!=0 ->
rand%20; cur+0x44<=0 (signed) -> unchanged; energy
FUN_414e04(owner)!=0 -> rand%60 (plus FUN_414dfc(owner,
energy-1) side effect); energy==0 & payload+4==0 &
FUN_4370b0(owner)==0 -> rand%20 (plus FUN_414dfc(owner,60));
else drain: cur+0x44-=1, timer<145 -> +1, payload+4 adopts
global [0x466f20] search result when empty.
fn_a (0x437338): busy FUN_40be18(payload+8)!=0 -> ret; else
payload+4 searched via FUN_425f00 when empty (globals
[0x466f20] result, [0x466f24] owner, [0x466f1c]=2);
payload+4!=0 -> order 0x10 (16) + clear payload+4; 'suck'
reset; timer := -60 unconditionally (corpus negatives
-56..-1 explained: -60 then fn_b +1 climbs).

Implemented: suck_init_timer, suck_fn_b_step,
suck_actuation. Tests: assets 104/104 (3 new), viewer 6/6,
blk0 17/17. Corpus: 207 slots, timers -56..126.
UNVERIFIED: FUN_414e04/FUN_414dfc energy semantics,
FUN_4370b0 predicate, FUN_425f00 search internals, cur+0x44
field identity, order-16 effect.

## 5am. Slice 40 results (lure behaviour)

lure payload (10B, init 0x435804): +0 owner, +4 snapshot,
+8 flag word = 0; registrar timer stays 0.
fn_b (0x435814): Cocoon -> timer=0; busy40be18 -> untouched;
FUN_416510(owner)==0 -> timer=0 (+ callback registration
0x43592c 'lure' lookup side effect); dist(owner, owner+0x1fe
via FUN_416588=+0x1fa getter) < 100 -> timer=0 (FUN_416520
path); dist>=100: FUN_414e14(owner)!=0 -> timer=0 + flag
cleared (after FUN_414e0c(owner, energy-1)); else flag!=0 or
FUN_417dd0(owner, belt) -> timer=170 + flag=1; else tail
@0x435901: energy [owner+0x206] := rand%8+2 via FUN_414e0c,
timer=0 (shared tail). Distances are FUN_40f850 squared
distances (threshold 100 signed). Note FUN_416590 is a plain
[event+0x6c] getter ignoring its callback arg.
fn_a (0x43593c): busy -> ret; else order 0x14 (20) via
FUN_40bcb4 with ecx=rand%4+1, ebx=[owner+0x1fa], stack arg
owner+0x1fe; 'lure' reset; timer untouched.
Corpus: exactly 2 lure slots in all saves (save0015.res,
aliens A01;/A01=), both timer=0, target=self.

Implemented: lure_fn_b_outcome, lure_actuation. Tests:
assets 107/107 (3 new), viewer 6/6, blk0 17/17.
lure_fn_b_outcome now returns (timer, flag, energy) incl.
the tail. UNVERIFIED: FUN_416510/FUN_416520/FUN_414e14/
FUN_417dd0 semantics, callback 0x43592c role, order-20
effect. Only weap remains of the 16 behaviours.

## 5an. Slice 41 results (weap behaviour — completes the 16)

weap payload (16B, init 0x436c60): +0 owner, +4 found target,
+8 snapshot (FUN_416d14), +0xc counter=0; no timer set at init.
fn_b (0x436cdc): FUN_416cd4(owner,0x400)==0 -> untouched ret;
globals [0x466f34]/[0x466f3c] cleared; counter<8 (counter*1000
idiv 1000 cmp 8) -> counter+1 ret. Armed (counter>=8): stores
FUN_415978(owner) into [0x466f2c], registers search callback
0x436c74 via FUN_41672c + FUN_410478; current=FUN_416734(owner):
!=0 && FUN_41cca8(current)!=owner -> timer=250; [0x466f3c]==0
-> timer=0; current!=0 && FUN_41f1e4(current)>=[0x466f34] ->
timer=0; else payload+4=[0x466f3c], timer=190 (0xbe), and
sqdist(FUN_415978(owner), FUN_41c9b4(payload+4))<36 -> timer+=70.
Callback 0x436c74 accepts candidates with FUN_41cca8==0,
not(41cb70==0 && byte41cd00==0x11), 41f124==0, sqdist<=900,
41f1e4>best (writes [0x466f34]/[0x466f3c]).
fn_a (0x436df4): current=FUN_416734(owner). If current!=0 &&
41cca8(current)!=owner: order 7 to edi=FUN_41cca8(current)
when !=0 (+FUN_416a38 clear), then order 7 to snapshot;
timer=0, counter untouched. Else: busy FUN_40f2c0(snapshot)!=0
-> ret; else counter=0, order 7 if current!=0, order 5
(ebx=payload+4, stack arg 1 iff current!=0), 'weap' reset,
timer=0.
Corpus: 350 slots, timers 0..190 (349 zero, exactly one 190 =
the found-target pin; 250/260 never saved).

Implemented: weap_search_consider, weap_fn_b_step,
weap_actuation. Tests: assets 111/111 (4 new), viewer 6/6,
blk0 17/17. All 16 MIND behaviours now modelled at the
init/fn_b/fn_a-head level.
UNVERIFIED: FUN_416cd4/FUN_416734/FUN_41cca8/FUN_41cb70/
FUN_41cd00/FUN_41f124/FUN_41f1e4/FUN_41c9b4 semantics,
FUN_410478 role, order-5/7 effects, fn_a 0x416a38 clear.

## 5ao. Slice 42 results (mind dispatch cadence — fn_a/fn_b executor)

Node list at owner-event+8 (handle chain: +0 node, +4 next).
fn_b walkers: 0x438050 walks global entity list [0x466f84]
(handle+4 outer next), per entity walks its mind list calling
fn_b(node, [node+0x14] payload) for EVERY node; 0x438084 is the
per-entity variant (arg entity event). No timer check and no
central decrement — fn_b callbacks manage timers themselves
via 0x437fe4 (+=)/0x437fe8 (=)/0x437fec (get).
fn_a actuator 0x4380a4: walks one entity's nodes, keeps the
signed-max timer (first node initial best; replace iff timer
> best, ties keep earlier), calls fn_a(node, payload) once —
so only the single highest-timer behaviour actuates per call
(meaning 'null' nodes at timer 80 often win and no-op).
Per-entity wrapper @0x437434: gate FUN_41558c(entity) —
true iff dword[entity+0xe6]>0 (signed; setle path returns 0),
FUN_415248(entity)==0, and word[entity+0x116]==0 (all other
exits xor-eax return 0) — then fn_b walk
(0x438084) followed by actuate-best (0x4380a4), arg =
[field entity+0x6c].
Tick-all caller @0x4093f7 (in the loop calling 0x4103b8 with
callback 0x409408): runs 0x438050 each pass; when the loop
found nothing runnable it registers callback 0x409408 via
FUN_41729c(eax=1) first.

Implemented: mind_tick_gate, mind_best_actuation. Tests:
assets 113/113 (2 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_415248 semantics, entity+0xe6/+0x116/+0x6c
field identities, callers of wrapper 0x437434 (cadence),
FUN_4103b8/FUN_41729c roles, callback 0x409408 body.

## 5ap. Slice 43 results (wand fn_a direction tail completed)

wand fn_a @0x435cd8-0x435e85 now modelled end-to-end (busy
FUN_40be18 -> ret; countdown==0 -> 15; rand%10 branch callees
410160/410218/410100 returning 0 -> ret; found target point
in [esp]). Tail: dxh = |target_x-owner_x|>>1 (cdq abs idiom +
sar 1), clamped to 1 if <=1; dyh likewise from [esp+2] vs
word[owner+2]; m = max(dxh, dyh); order 6 via FUN_40bcb4 with
ecx = rand % m + 1 (idiv edi @0x435e23), ebx = FUN_41672c(owner)
result, eax = payload+4 snapshot; 'wand' reset; then
FUN_41725c(owner)!=0 && FUN_435e90(ebp)!=0 -> ecx = 10 *
FUN_411690(0,1) result (lea*4+add+add), order 15 (edx=0xf
still set) to snapshot.

Implemented: wand_actuation (orders, ecx6, ecx15, countdown,
branch). Tests: assets 115/115 (2 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_410160/FUN_410218/FUN_410100 target-pick
semantics, FUN_411690/FUN_435e90/FUN_41725c roles, order-6/15
effects, FUN_40f7d0 point setup in branch 0.

## 5aq. Slice 44 results (hunt/atck shared candidate search)

FUN_435bc0 (shared; hunt passes range 0xdc, atck 0xd2):
snapshot=FUN_416d14(owner); esi=FUN_416cfc(owner,...) computed
FIRST; ebp=*edx (prev candidate). Release: ebp!=0 AND
FUN_40be18(snapshot)!=0 AND FUN_415248(ebp)!=0 -> FUN_40bdf0
(snapshot) + *edx=0. esi==0 -> return 0 (slot untouched except
possible release-clear). Else *edx=esi stored BEFORE the kind
switch on FUN_416d0c(owner): kind<5 (unsigned jb) or kind>6 ->
return ebx-range (edi); kind==5 -> 0; kind==6 -> FUN_44aefc
(candidate+0xf6, owner+0xf6) distance <12 (unsigned jb) ->
range else 20. (Return-range switch itself was already
modelled as atck_effective_range in slice 24.)

Implemented: hunt_search_release, hunt_search_outcome. Tests:
assets 117/117 (2 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_416cfc finder semantics, FUN_40bdf0 release
effect, FUN_44aefc distance metric, FUN_415248 candidate test.

## 5ar. Slice 45 results (grab fn_a body completed)

grab fn_a @0x436778-0x4369ea now modelled end-to-end. Head:
st=FUN_416a58(owner) saved [esp+8]; busy FUN_40be18(payload
+0x18)!=0 or [cur+0x30]==0 -> ret untouched (timer kept).
st==0: order 0x11 (ebx=payload+4), clear +8/+0xc/+0x10,
'grab' reset, timer=0 (the +0x14 clear @0x4369cd is skipped
by the jmp to the reset call).
st!=0: FUN_415424(st)!=0 branch: stage(payload+0x14)==3 ->
FUN_425f00 search (globals [466f20]=0,[466f24]=owner,
[466f1c]=1, callback 0x4370ec, eax=0x1d) -> payload+8;
found!=0 -> order 8 (edx=8, push4/push0, ecx=owner) + reset;
stage==2 -> FUN_436734(0,10)+FUN_40f698+FUN_410160 point;
found -> order 6 (ecx=stage=2) then order 0x12 + reset.
415424==0 branch: stage==5 -> payload+0xc==0 triggers
FUN_4172cc registration (globals [466f08]=0x7fffffff,
[466f10]=0, [466f0c]=owner, ebx=0x40, edx=0x437b0c, eax=1)
-> payload+0xc=[466f10] (+0x10=FUN_41672c if !=0);
payload+0xc!=0 -> order 6 (ecx=2) + order 0x12 + reset;
stage==4 -> FUN_436734(1)+FUN_40f698 -> order 6 (ecx=2) +
order 0x12 + reset.
Tail @0x43697b (all st!=0 paths): stage==1 or
FUN_40be18(payload+0x18)==0 -> order 0x12, clear
+4/+8/+0xc/+0x10/+0x14, 'grab' reset; then timer:=0 for
every non-ret path (@0x4369d9).

Implemented: grab_fn_a_body (orders, clears, resets, timer0).
Tests: assets 121/121 (4 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_425f00/FUN_4172cc/FUN_436734/FUN_415424/
FUN_41672c semantics, callback 0x4370ec/0x437b0c roles,
order-6/8/0x11/0x12 effects in grab context.

## 5as. Slice 46 results (expl fn_a body completed)

expl fn_a proceed path @0x435ffa-0x4360e0 now modelled:
busy FUN_40be18(payload+4)!=0 -> ret. Else registers
callback 0x4360ec via FUN_41672c(owner), builds list at
payload+8 (FUN_44e670 + FUN_41056c walk), count via
FUN_44e708==0 -> ret. Picks element rand%count
(FUN_44e37c), FUN_410218(elem) writes point to [esp];
miss -> ret. Hit: order 6 (edx=6, ebx=elem, stack target
ptr, eax=payload+4 snapshot) + 'expl' reset; if
FUN_41725c(owner)!=0 and FUN_435e90(elem)!=0: order 15
(edx=0xf) with ecx=16*FUN_411690(0,1) result (shl 4).
Common tail @0x4360c8: timer := rand%20.

Implemented: expl_fn_a_body (orders, ecx15, timer). Tests:
assets 123/123 (2 new), viewer 6/6, blk0 17/17.
UNVERIFIED: callback 0x4360ec list-build semantics,
FUN_44e670/FUN_44e708/FUN_44e37c list ops, FUN_41056c,
FUN_411690/FUN_435e90/FUN_41725c roles, order-6/15 effects.

## 5at. Slice 47 results (ambu fn_a body + helper 0x436334)

ambu fn_a @0x43626c-0x436330 now modelled end-to-end.
Helper FUN_436334(payload): FUN_40be18(payload+4)!=0 -> 0;
global phase [0x466f74]==0 -> 0 (eax still 0 from busy test);
else builds list via FUN_41672c(owner) + callback 0x436394
walk (FUN_41056c) into payload+0xc; count==0 -> 0 else 1.
Body after head gates: rand%count pick (FUN_44e37c),
FUN_410218(elem) point miss -> ret; hit -> order 6
(edx=6, ebx=elem, eax=payload+4) + 'ambu' reset. Timer is
rand%20 from fn_a entry on EVERY path (incl. kind-5 ret).

Implemented: ambu_helper436334, ambu_fn_a_body. Tests:
assets 125/125 (2 new), viewer 6/6, blk0 17/17.
UNVERIFIED: callback 0x436394/FUN_4103b8 counter walk,
FUN_44e670/FUN_44e708/FUN_44e37c list internals, FUN_410218
point semantics, order-6 effect in ambu context.

## 5au. Slice 48 results (order insert FUN_40bcb4 — the order queue)

FUN_40bcb4(unit eax, order edx, param_b ebx, param_c ecx,
stack arg1 point/value, stack arg2 flags byte; ret 8):
- Dedup: queue at unit+4 nonempty (FUN_44e708>0), first node
  ([unit+0x10]->[0]) matches (order,param_b,param_c) and
  !(flags&2) and (arg1==0 or FUN_40f7ec point-equal!=0) ->
  return 0, no change.
- Else if !(flags&1): clear queue (word unit+0x66=0,
  word unit+0x6a=0, FUN_44e670 list clear, FUN_42f030 unit).
- Alloc 24B node (FUN_44e3b0(unit+4, 0x18)); fail -> ret 0
  (after any clear). Node: order@0, u16 0@4, u16 0@6,
  param_b@8, param_c@0xc, point pair@0x10 (FUN_40f7d0 copy
  from arg1, or FUN_40f7e4 zero when arg1==0),
  magic 0xFEEDC3D@0x14.
- Wake: recount; ==1 or (flags&4) -> FUN_40bf70(unit);
  FUN_42f030 always; return 1.
Used by every behaviour order issue (codes 1,5,6,7,8,0x10-
0x14...) and by player/colonist orders. Adjacent helpers:
0x40bda0 word[unit+0x6a]=1 setter; 0x40bda8 queue-clear
(word+0x66/+0x6a zero + FUN_44e804).

Implemented: order_issue, ORDER_NODE_MAGIC. Tests:
assets 127/127 (2 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44e708/FUN_44e670/FUN_44e3b0 list-pool
semantics, FUN_40f7ec/FUN_40f7d0/FUN_40f7e4 point ops,
FUN_42f030/FUN_40bf70 effects, order execution site
(queue consumer), per-code order meanings beyond callers.

## 5av. Slice 49 results (order consumer dispatch FUN_40bf70)

Consumer @0x40bf70(unit): clears list unit+0xc0 (FUN_44e670),
FUN_40ee98(unit,0); if FUN_415258(unit-obj)!=0: clear queue
(words +0x66/+0x6a, FUN_44e670, FUN_42f030) and exit via
0x40c7de. Else drains head nodes with word[node+6]!=0
(pop FUN_44e804 + FUN_42f030) until a word6==0 node or empty
queue (+0xc0 list check). Then per-unit state byte from
FUN_4188f0 (stored [unit+0xd4] if ==0xffffffff), FUN_4188f8
local struct. Prelim @0x40c04b: word[node+4]==0 ->
FUN_40c878(unit,node) + FUN_40e4d4(obj, unit+0xc0 list, 0,
ebx=1, 0) + flag=1.
Dispatch @0x40c07a: eax=order-1 dec, cmp 0x13 ja default
0x40c608; jmp [eax*4+0x40bf20]. JT (orders 1..0x14):
1:40c132 2:40c176 3:40c1bc 4:def 5:40c202 6:40c08e
7:40c2b9 8:40c3f7 9:40c257 a:40c288 b:def c:40c459
d:40c499 e:40c3ab f:40c3dc 10:40c428 11:40c4e8 12:40c53d
13:40c5d9 14:40c0d3. Handler pattern (probed 1, 6, 0x14):
init phase word[node+4]==0 (order-specific field copies /
helpers), execute phase word[node+6]==0 (order-specific
callee: 1->0x40cc1c, 6->0x40c904 probed), continuation
[ebp-0x1c]=0x40c958, jmp common tail 0x40c608 which sets
word[node+4]=1 and pops node when word6 was nonzero.

Implemented: ORDER_HANDLERS, ORDER_DEFAULT_HANDLER,
ORDER_EXECUTE_CALLEES (probed subset), order_handler,
order_phase_gates. Tests: assets 130/130 (3 new), viewer
6/6, blk0 17/17.
UNVERIFIED: handlers 2,3,5,7-0x13 bodies, FUN_40c878/
FUN_40e4d4/FUN_40ee98/FUN_415258/FUN_4188f0/FUN_4188f8
semantics, unit+0xc0 list role, continuation 0x40c958.

## 5aw. Slice 50 results (order-6 move executor + continuation head)

FUN_40c904(unit eax, node edx, state-byte ebx, struct ecx):
kind==5 -> word[node+6]=1 ret. Else ebx&=0xff;
FUN_40db98(unit)==0 -> word6=1 ret; else
FUN_40e098(unit+0x52 point, struct+4, [unit+0x5c],
[unit+0x78], state) !=0 -> word6=1; ==0 -> ret with
word6 untouched (still moving). Continuation FUN_40c958
(the [ebp-0x1c] target): snapshot=FUN_416d14(unit);
edx unsigned <=1 -> le1 @0x40c97c: word[snap+0x72]=1,
FUN_4188f8(unit, &tmp), arrived=(tmp==[snap+0x2c]);
ebx:=2 iff arrived && [snap+0x5c]==0 && [snap+0x78]<=2
(signed) else [snap+0x78]; ecx:=[snap+0x5c] if arrived
else 1. edx==2 -> @0x40c9ff; else -> @0x40ca18.

Implemented: order6_execute_done, order6_continuation_branch,
order6_continuation_le1. Tests: assets 132/132 (2 new),
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_40db98/FUN_40e098 step semantics, FUN_4188f8,
continuation eq2/other paths, unit+0x52/+0x5c/+0x78 fields,
snap+0x72/+0x2c identities.

## 5ax. Slice 51 results (order-1 handler head gates)

Handler @0x40c132 init: word[node+4]==0 -> word[unit+0x98]=
word[node+4], word[unit+0x9c]=same, FUN_40ca5c(unit,node).
Execute FUN_40cc1c head: kind==5 -> word6=1 done;
FUN_415240(target [unit+0x56])!=0 && kind!=9 -> done
(Hunter 9 falls through); FUN_415248(target)!=0 -> done.
Proceed: FUN_416734/FUN_41725c/FUN_437bf0 gate block
(41725c==0 or gate==0 -> acquire block @0x40ccdf;
else FUN_40cacc + target point copy to unit+0x52 +
list clears @+0x18/+0x30, then acquire block). Acquire
block: struct[0]==[unit+0x2c] && FUN_415258(target)!=0 ->
cooldown table [0x464410] by (41725c&0xffff) / FUN_444d10
+ FUN_414bc4(0x19) path, FUN_415424 gate -> global search
([0x464424]=target, [0x464420]=0, [0x46442c]=100,
FUN_41672c callback 0x40ebb8 + FUN_4103b8) + FUN_40bee0,
then word6=1. Mismatch/415258==0 -> proceed tail
@0x40cda4: FUN_40cacc + FUN_40db98 step: !=0 ->
word[unit+0xd8]=1 ret (executing); ==0 && word+0xd8!=0
-> [unit+0xd4]=-1, word+0xd8=0; completion checks past
@0x40cdef (struct eq, FUN_41cc90==0x19, words +0x98/+0xbe/
+0x9a, FUN_41d1b4, [unit+0x5c]<=4 signed) UNVERIFIED.

Implemented: order1_init_ran, order1_execute_gates,
order1_step_outcome. Tests: assets 134/134 (2 new),
viewer 6/6, blk0 17/17. (R1 falsifier: UNVERIFIED gap =
acquire/completion remainder; fixed below + delta.)
Acquire block now modelled (order1_acquire_outcome):
struct mismatch or 415258==0 -> proceed tail; else
cooldown update iff FUN_444d10 timer > table (unsigned,
+0x1388 store, FUN_414bc4(0x19)), then 415424/search and
word6=1 done. Completion now modelled
(order1_completion_outcome): struct mismatch -> ret;
cur==0 / 41cc90==0x19 / w98!=0 / (wbe==0 && 41d1b4==0 &&
[unit+0x5c]<=4 signed) -> FUN_40e8e4 attack path; else
FUN_40e638 path with [unit+0xd4]=-1 iff w9a!=0. Tests:
136/136 (+2). UNVERIFIED: FUN_415240/FUN_415248/FUN_415258
predicates, FUN_40ca5c/FUN_40cacc, FUN_444d10 table,
callback 0x40ebb8, FUN_40bee0/FUN_40e638/FUN_40e8e4
attack semantics.

## 5ay. Slice 52 results (order-2 handler + init words 1–3)

Order-2 handler @0x40c176: init (word[node+4]==0):
word[unit+0x98]=1, word[unit+0x9c]=0, FUN_40ca5c(unit,node);
execute phase calls FUN_40cc1c — the SAME executor as order 1
(slice 51 gates apply verbatim). Order-3 handler @0x40c1bc
(init words (0,1) + FUN_40ca5c) uses executor FUN_40cb30
(not yet decoded — next slice candidate).

Implemented: ORDER_INIT_WORDS {1:(0,0), 2:(1,0), 3:(0,1)}
(order 1 stores word[node+4] itself, =0 on the init path);
ORDER_EXECUTE_CALLEES extended {2:0x40CC1C, 3:0x40CB30}.
Tests: assets 136/136 (asserts extended), viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_40ca5c init semantics, unit+0x98/+0x9c word
meanings, FUN_40cb30 (order-3 executor), orders 5,7-0x13.

## 5az. Slice 53 results (order-3 executor FUN_40cb30)

Gate chain (@0x40cb30-0x40cc09): cx=FUN_416734(unit)==0 ->
done; kind==5 -> done; FUN_415248([unit+0x56])!=0 -> done;
FUN_415258(target)!=0 -> done; FUN_40cacc(unit,cx) then
FUN_41672c(target)!=struct[0] -> done; FUN_44fa70(
FUN_415978(unit), FUN_415978(target), ebx=0x404f04)==0 ->
ret untouched; FUN_41cc90(cx)==0x19 -> ret untouched;
word[unit+0x9c]==0 -> ret untouched; else FUN_40e638(
unit, struct, target, unit+0x4e, stack unit+0xc0+node)
attack fires, ret with word6 untouched (still executing).

Implemented: order3_execute (done, attacked). Tests:
assets 137/137 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_416734/FUN_415248/FUN_415258 predicates,
FUN_44fa70 metric, FUN_41cc90, FUN_40e638 attack semantics,
FUN_41672c(target) return identity vs struct[0].

## 5ba. Slice 54 results (order-5 handler + executor)

Handler @0x40c202 init (word4==0): ebx=[node+8] param_b;
[unit+0x5c]=3; [unit+0x4e]=FUN_41ccac(param_b);
[unit+0xa8]=param_b; point copy FUN_41c9b4(param_b) ->
unit+0x52 via FUN_40f7d0. Execute FUN_40cf1c: done iff
FUN_415430(unit)==0 or FUN_41cca8([unit+0xa8])==[unit]
(word6=1). Else step FUN_40db98 or (owner0 && struct eq &&
[unit+0x7c]==0) enters queue block @0x40cf91: two
FUN_40e4d4 ops (ebx=3 cb 0x40ced4; ebx=0x12 ecx=1 target),
then w68/w66 zero -> ret; w6c!=0 && w6a==0 -> FUN_434900
(0x1b); w6c==0 -> FUN_40e4d4 ebx=0x13 path; all converge
to FUN_40e4d4 ebx=3 cb 0x40e834 @0x40d01b, word6 untouched.
Also probed in passing: order-9 handler init FUN_40ef74 /
execute FUN_40efd0; order-0x0a init FUN_40f1c0 / execute
FUN_40f20c (callees recorded, bodies not decoded).

Implemented: order5_execute (done, route);
ORDER_EXECUTE_CALLEES += {5:0x40CF1C, 9:0x40EFD0, 0x0A:0x40F20C}.
Tests: assets 139/139 (2 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_415430/FUN_41cca8/FUN_41ccac/FUN_41c9b4,
FUN_434900, FUN_40e4d4 queue-op semantics, callbacks
0x40ced4/0x40e834, order-9/0x0a handler bodies.

## 5bb. Slice 55 results (order-7 inline handler)

Handler @0x40c2b9-0x40c3a6 has NO word4/word6 phase split and
no execute callee: FUN_416734(unit)==0 -> word6=1 done.
Else point computation (FUN_40f698 copy of obj+0x1b0;
index [obj+0xfa] into sar16-shifted tables 0x45e768/
0x45e778 -> FUN_44afe4; FUN_404d38 al&0x5f, FUN_410fe0,
FUN_40fd70(edx=2,ecx=0x5f) gates with FUN_40f7d0 copies —
every branch converges to @0x40c369); word[unit+0x6a]==0 ->
FUN_434900(obj, 0x1c, local, 0); FUN_40e4d4 queue op
(ebx=3, cb 0x40e834, node) — same tail op as order 5's
queue3; continuation [ebp-0x1c]=0x40ca20 (differs from
0x40c958); word6 untouched.
Also recorded: order-0x0e handler @0x40c3ab init
FUN_40d460 / execute FUN_40d4a8 (bodies not decoded).

Implemented: order7_handler (done, fired434900, queued3);
ORDER_EXECUTE_CALLEES += {0x0E:0x40D4A8}. Tests: assets
140/140 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_416734, tables 0x45e768/0x45e778 meaning,
FUN_44afe4/FUN_404d38/FUN_410fe0/FUN_40fd70 point gates,
FUN_434900(0x1c), continuation 0x40ca20, order-0x0e body.

## 5bc. Slice 56 results (order-8 executor + order-0x0c inline)

Order-8 handler @0x40c3f7: init FUN_40d1e8 (word4==0),
execute FUN_40d308 (word6==0). Executor: FUN_40db98!=0 ->
ret untouched; ==0 -> FUN_40e4d4 op (ebx=3, cb 0x40d2d4),
w68==0/w66==0 -> ret; w6c!=0 && w6a==0 -> FUN_434900
(unit, 0x1a, [unit+0xac], 0); FUN_40e4d4 op (ebx=3,
cb 0x40e834, node); word6 never set here.
Order-0x0c inline handler @0x40c459: w6a==0 ->
FUN_434900(unit, 0xf, [node+8], 0); queue3 op; cont
0x40ca20 (order7 shape, no cur gate).
Also recorded: order-0x10 init FUN_40d388 (itself sets
word6=1 early when FUN_426a90(param_b)!=0) / execute
FUN_40d3d0.

Implemented: order8_execute, order0c_handler;
ORDER_EXECUTE_CALLEES += {8:0x40D308, 0x10:0x40D3D0}.
Tests: assets 142/142 (2 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_40d1e8 init, FUN_40db98 step, FUN_434900
codes 0x1a/0xf, callbacks 0x40d2d4/0x40e834, orders
9/0x0a/0x0d/0x0e/0x10-0x14 bodies.

## 5bd. Slice 57 results (order-9 executor)

FUN_40efd0: word6!=0 -> immediate ret; FUN_415240(obj)!=0
-> word6=1 done. Step FUN_40db98==0: FUN_404d38(
FUN_415978(unit)) bit2 set -> queue ops (ebx=0x1d then
ebx=3 cb 0x40e834) ret word6 kept; bit2 clear -> complete.
Step!=0: FUN_404d38(unit+0x52) bit4 clear -> ret untouched;
set -> complete. Complete @0x40f05e: word6=1 + FUN_40bcb4
self-issue order 9 (edx=9, ebx=0, ecx=0, stack 0/3).

Implemented: order9_execute (done, route). Tests:
assets 143/143 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_415240 predicate, FUN_404d38 flag bits
2/4 meanings, FUN_415978 point, order-9 init FUN_40ef74,
self-reissue queue interaction. (Self-reissue stack args
are arg1=0, arg2=3 = flags byte bits 1|2: no-clear +
no-dedup, per FUN_40bcb4 [esp+0x14] tests — audit-proved.)

## 5be. Slice 58 results (order-0x0a executor + callback)

FUN_40f20c: word6!=0 -> ret; FUN_40db98!=0 -> ret untouched;
==0 -> queue pair FUN_40e4d4(ebx=3, cb 0x40f264, stack unit)
+ FUN_40e4d4(ebx=3, cb 0x40e834, stack node); word6 never set.
Callback 0x40f264: FUN_40f07c!=0 -> issue order 9 (arg2=0);
==0 -> FUN_416d28/FUN_41672c/FUN_410d98: !=0 -> issue order
0x0a (arg2=3: no-clear|no-dedup); ==0 -> plain ret. Issues
via FUN_40bcb4(unit, order, ebx=0, ecx=0, arg1=0).

Implemented: order0a_execute, order0a_callback. Tests:
assets 145/145 (2 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_40f07c/FUN_416d28/FUN_410d98/FUN_41672c
semantics, FUN_40e4d4 queue-op, order-0x0a init FUN_40f1c0.

## 5bf. Slice 59 results (order-0x0d handler + executor)

Handler @0x40c499 init (word4==0): word[unit+0x4c]=1,
[unit+0x4e]=struct[0], FUN_40d580(&struct, unit+0x52,
unit+0xb0); eax==0 -> word6=1 (done before execute).
Executor FUN_40d738: FUN_415380(obj)==0 -> word6=1 done;
FUN_40db98!=0 -> ret untouched; ==0 -> w6a==0 ->
FUN_434900(unit, 0x10, [unit+0xb0], 0), then shared
queue3 op (ebx=3 cb 0x40e834); word6 untouched on proceed.
Also recorded: order-0x11 handler @0x40c4e8 inline init
([unit+0x5c]=1, [unit+0x4e]=FUN_41672c(param_b),
[unit+0xa8]=param_b, point FUN_415978(param_b)->unit+0x52)
/ execute FUN_40d0b4.

Implemented: order0d_init_done, order0d_execute;
ORDER_EXECUTE_CALLEES += {0x0D:0x40D738, 0x11:0x40D0B4}.
Tests: assets 147/147 (2 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_415380/FUN_40d580/FUN_434900(0x10),
orders 0x0e/0x0f/0x10/0x11-0x14 bodies, unit+0xb0 field.

## 5bg. Slice 60 results (order-0x0e executor)

FUN_40d4a8: FUN_40db98!=0 -> ret untouched; else
kind=FUN_416d0c(obj)&0xffff, FUN_437054(kind)==0 ->
word6=1 done; else FUN_4050e4(unit+0xba, &struct0) +
FUN_404fe8==0 -> word6=1 done; else queue ops
FUN_40e4d4(ebx=0x11, ecx=[unit+0xba]) + (ebx=3,
cb 0x40e834, node), word6 untouched.

Implemented: order0e_execute. Tests: assets 148/148
(1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: init FUN_40d460, FUN_437054 predicate,
FUN_4050e4/FUN_404fe8, queue op 0x11 semantics,
orders 0x0f/0x10/0x11-0x14 bodies.

## 5bh. Slice 61 results (order-0x0f inline handler)

Handler @0x40c3dc-0x40c3f2: word[node+4]==0 -> FUN_40d1ac(
unit,node) init; then unconditionally word[node+6]=1,
jmp common tail. No execute phase, no ORDER_EXECUTE_CALLEES
entry (inline-only, like 7/0x0c but without queue op).

Implemented: order0f_handler (init_ran, done). Tests:
assets 149/149 (1 new), viewer 6/6, blk0 17/17. (R1
falsifier: UNVERIFIED test-pin gap for ORDER_HANDLERS[0x0F]
— implementation was correct; assert added + delta.)
UNVERIFIED: FUN_40d1ac init semantics, orders
0x10/0x11-0x14 bodies.

## 5bi. Slice 62 results (order-0x10 init + executor)

Init FUN_40d388: FUN_426a90(param_b)!=0 -> word6=1 done at
init; else word[unit+0x4c]=1, point FUN_423e88(param_b) ->
unit+0x52, [unit+0x4e]=FUN_423f60(param_b), [unit+0xac]=
param_b. Executor FUN_40d3d0: word6!=0 -> ret;
FUN_425d74([unit+0xac])==0 -> word6=1 done; FUN_40db98!=0
-> ret untouched; ==0 && word6 recheck!=0 -> FUN_414dfc
(obj, 60) ret; else w6a==0 -> FUN_434900(unit, 0x1a,
[unit+0xac], 0) + queue3 op.

Implemented: order10_init_done, order10_execute. Tests:
assets 151/151 (2 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_426a90/FUN_423e88/FUN_423f60/FUN_425d74
semantics, FUN_414dfc energy op, orders 0x11-0x14 bodies.

## 5bj. Slice 63 results (order-0x11 executor)

FUN_40d0b4: FUN_416a58==[unit+0xa8] -> word6=1 done;
FUN_41555c==0 -> done. Queue entry: FUN_40db98==0, or
(step!=0 && struct[0]==[unit+0x2c]); step!=0 mismatch ->
ret. Queue block: FUN_40e4d4(ebx=3, cb 0x40d06c) +
FUN_40e4d4(ebx=0x12, stack [unit+0xa8]); w68/w66 zero ->
ret; w6c!=0 && w6a==0 -> FUN_434900(unit, 0xc, [unit+0xa8],
0); w6c==0 -> FUN_40e4d4(ebx=0x13); shared final
FUN_40e4d4(ebx=3, cb 0x40e834, node). Handler init is
inline @0x40c4e8 (slice 59 note).

Implemented: order11_execute. Tests: assets 152/152
(1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_416a58/FUN_41555c semantics, FUN_434900
code 0xc, callback 0x40d06c, orders 0x12-0x14 bodies.

## 5bk. Slice 64 results (order-0x12 inline handler)

Handler @0x40c53d-0x40c5d7: FUN_416a58==0 -> word6=1 done.
Else point chain FUN_4466cc(state+4)/FUN_40519c/FUN_40fd70
(edx=2, ecx=0x5f; ax==0 -> FUN_40f7d0 copy from obj+0x1b4)
— all converge; word[unit+0x6a]==0 -> FUN_434900(unit,
0xd, [local], 0); queue3 op; continuation 0x40ca20.

Implemented: order12_handler. Tests: assets 153/153
(1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4466cc/FUN_40519c/FUN_40fd70 semantics,
FUN_434900 code 0xd, orders 0x13/0x14 bodies.

## 5bl. Slice 65 results (order-0x13 executor state head)

Handler @0x40c5d9: init FUN_40d7a0 (word4==0), execute
FUN_40d8e4 (word6==0), continuation 0x40c958. Executor
state head on ebp=[unit+0xb4] (unsigned): 0 or >2 ->
proceed tail @0x40d998. State1: 41564c==0 -> done;
struct[0]!=[unit+0x4e] -> proceed; 41564c(repeat)==0 ->
done; 415694(target)==0 -> done; 41672c(target)==[unit+0x4e]
-> proceed; else done. State2: 415750==0 -> done;
struct_eq && 4157e0==0 -> done; 41672c eq -> proceed;
else done. Proceed tail (FUN_40db98 step, point compare,
state re-dispatch @0x40d998+) UNVERIFIED. Init FUN_40d7a0
partially seen (415258 gate -> word[unit+0x4c], [unit+0x5c]=3,
[unit+0x56]=param_b, [unit+0x4e]=FUN_41672c, point copy).

Implemented: order13_execute (state head only);
ORDER_EXECUTE_CALLEES += {0x13:0x40D8E4}. Tests: assets
154/154 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: proceed tail past 0x40d998, FUN_40d7a0 init
full, FUN_41564c/FUN_415694/FUN_415750/FUN_4157e0
predicates, order-0x14 body.

## 5bm. Slice 66 results (order-0x14 handler)

Handler @0x40c0d3-0x40c12d: init (word4==0) inline copies
(word[unit+0x4c]=1, [unit+0x4e]=[node+8], point node+0x10 ->
unit+0x52, [unit+0x5c]=[node+0xc]); execute (word6==0)
FUN_40c904 — order 6's executor; post: cont 0x40c958,
word6!=0 -> FUN_414e0c([unit], 0x0a) energy:=10 (fires
even if execute was skipped because word6 was preset).

Implemented: order14_handler; ORDER_EXECUTE_CALLEES
+= {0x14:0x40C904}. All 20 order handlers now have
init/execute structure mapped (1-3,5-0x14; 4/0x0b default).
Tests: assets 155/155 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_414e0c energy semantics for code 0xa,
init FUN_40d7a0 (order-0x13), FUN_40d460 (0x0e init),
order-9/0x0a init bodies, consumer continuation 0x40c958.

## 5bn. Slice 67 results (order-0x13 proceed tail)

Tail @0x40d998-0x40db87: FUN_40db98!=0 -> ret; point
FUN_40f7ec(unit+0x52, FUN_415978(target))==0 -> single
queue op (ebx=3, cb 0x40e86c) ret; !=0 -> state re-dispatch
on [unit+0xb4]: 0/>2 -> ret (plain pop-ret for >2 @0x40d9e9).
State1: FUN_415694==0 -> ret; cb 0x40d80c if 415258!=0 else
0x40d89c; ops q3(cb)+q0x12(ecx=2,target). State2:
FUN_4157e0==0 -> ret; cb 0x40d854; ops q3(cb)+q0x12(ecx=3).
Shared shaping: w68/w66 zero -> ret; w6c!=0 && w6a==0 ->
FUN_434900 (0x14 state1 / 0x1f state2, target); w6c==0 ->
q0x13; final q3 (cb 0x40e834). Word6 never set in tail.

Implemented: order13_proceed_tail. Tests: assets 156/156
(1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: callbacks 0x40d80c/0x40d89c/0x40d854/0x40e86c,
FUN_415694/FUN_4157e0/FUN_415258 predicates, FUN_434900
codes 0x14/0x1f, init FUN_40d7a0 full body.

## 5bo. Slice 68 results (order-0x13 init FUN_40d7a0)

Init @0x40d7a0-0x40d7e9 (called from handler @0x40c5e4;
NOT order-0x0d's init — that is FUN_40d580, still open):
param_b=[node+8]; FUN_415258(param_b)==0 ->
word[unit+0x4c]=0; [unit+0x5c]=3; [unit+0x56]=param_b;
[unit+0x4e]=FUN_41672c(param_b); point
FUN_415978(param_b)->unit+0x52 (FUN_40f7d0);
[unit+0xb4]=[node+0xc] (executor state source).

Implemented: order13_init (word4c_cleared, state_b4).
Tests: assets 157/157 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_40d580 (order-0x0d init, table logic
@0x464418), FUN_40d460 (0x0e init), order-9/0x0a inits,
FUN_415258/FUN_41672c semantics.

## 5bp. Slice 69 results (order-0x0d init FUN_40d580)

FUN_40d580(unit struct ecx, node esi, unit+0xb0 edi):
FUN_404e5c(obj, ebx=9, edx=table 0x464418)==0 -> ret 0.
Else delta pair (word[struct+4]-word[table], word[struct+6]
-word[table+2]) as i16 -> global [0x464434];
FUN_404158([0x46443c], sar16 table dwords, callbacks
0x40d65c/0x40d6fc)==0 -> FUN_404efc + ret 0; !=0 ->
node point += table words, FUN_40f7d0 copy node->unit+0xb0,
FUN_405270(edi,-2), eax=node ret. Handler: eax==0 ->
word6=1 (order0d_init_done slice 59; note slice-69 helper
is order0d_init_table_done — name collision renamed).

Implemented: order0d_init_table_done, order0d_init_delta.
Tests: assets 159/159 (2 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_404e5c/FUN_404158/FUN_404efc/FUN_405270,
table 0x464418 layout, callbacks 0x40d65c/0x40d6fc.

## 5bq. Slice 70 results (order-0x0e init FUN_40d460)

Straight-line init @0x40d460-0x40d4a6 (no branches):
FUN_40f7d0(unit+0xba <- [node+8] point); word[unit+0x4c]=1;
FUN_4050e4(unit+0xba -> temp); FUN_40f7d0(unit+0x52 <- temp);
[unit+0x5c]=1; [unit+0x4e]=[node+0xc]. Handler ignores
return (eax=param_c).

Implemented: order0e_init (word4c, dword5c, dword4e).
Tests: assets 160/160 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4050e4 transform, order-9/0x0a inits
(FUN_40ef74/FUN_40f1c0), unit+0xba field role.

## 5br. Slice 71 results (order-9 init FUN_40ef74)

Init @0x40ef74: FUN_40f07c(obj,&local)!=0 ->
FUN_414bc4(obj,1), [unit+0x4e]=FUN_41672c(obj,&local),
point copy local->unit+0x52. ==0 -> word6=1 +
FUN_40bcb4 issue order 0x0a (arg1=0, arg2=3 flags:
no-clear|no-dedup).

Implemented: order9_init. Tests: assets 161/161
(1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_40f07c/FUN_414bc4/FUN_41672c semantics,
order-0x0a init FUN_40f1c0, colonist issuance.

## 5bs. Slice 72 results (order-0x0a init FUN_40f1c0)

Init @0x40f1c0-0x40f209: FUN_40f2e8(obj,&dword,&point)==0
-> word6=1 done; !=0 -> [unit+0x5c]=2, word[unit+0x4c]=1,
[unit+0x4e]=dword, point copy -> unit+0x52. All order
handlers now have init+execute mapped except order-9's
FUN_414bc4 mode arg semantics (recorded only).

Implemented: order0a_init. Tests: assets 162/162
(1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_40f2e8 outputs, FUN_414bc4, colonist
job issuance (player.c), engine skeleton.

## 5bt. Slice 73 results (colonist click issuer FUN_416eb0)

Player click issuer @0x416eb0: switch JT @0x416ea0 on
[unit+0xee] mode (0/>3 exit; 1->0x416fd2, 2->0x416ed3,
3->0x416f18). All issues via FUN_40bcb4 arg2 flags=4,
eax=[unit+0x68] snapshot, arg1=0, ecx=0 (ebx=[unit+0x120]
target for modes 1/3, 0 for mode 2).
mode2: w74==0 && [0xde]==0 && w10a==0 -> order 9.
mode1 (target +0x120): d6==0|41d010==0|41cc20==0 -> 2;
bx!=0 -> 1; FUN_40f850 sqdist>=49 (signed 0x31) -> 3;
else 1. (Cooldown stamp [unit+0x138] via FUN_444d10 +
FUN_414bc4(2) after issue — not modelled.)
mode3 (target): d6 && 41cc20 && 41d028 && 41d1b4 all
nonzero -> 3; elif imul dist2<9 (signed) -> 2; else none.

Implemented: colonist_click_order. Tests: assets 163/163
(1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_41d010/FUN_41cc20/FUN_41d028/FUN_41d1b4
predicates, bx semantics, mode1 cooldown tail, JT
callers of FUN_416eb0 (click routing), FUN_427af0/
428168 UI issuers.

## 5bu. Slice 74 results (movement step head FUN_40db98)

Shared step used by orders 5,6,8,9,0x0a,0x0d,0x0e,0x10,0x11,
0x13-tail. Head @0x40db98-0x40dc61: locals zeroed; target
point = unit+0x52 if word[unit+0x4c]!=0 else
FUN_415978([unit+0x56]) copied to [esp+4]. [unit+0x20]==0:
FUN_410a08(struct,unit+0x18,unit+0x4e)==0 -> word6=1 +
FUN_414e1c(obj,1) ret 0; !=0 -> clear unit+0x30 list,
recheck [0x20]==0 -> word6=1 ret 0. Identity:
word[unit+0x4c]==0 && FUN_41672c([unit+0x56])!=[unit+0x2c]
-> word6=1 ret 0. Else proceed @0x40dc61: path-node
advance (FUN_44e5a4), arrival compares vs [struct0]/
[unit+0x48], state resets ([unit+0x74/0x78]=0,
[unit+0xd4]=state byte), FUN_40e1b8/FUN_40df4c calls,
point-compare/epilogue returns 0/1 — UNVERIFIED tail.

Implemented: move_step_head (ret_or_None, word6, proceed).
Tests: assets 164/164 (1 new), viewer 6/6, blk0 17/17.
(R1 falsifier: UNVERIFIED declared tail gap; fixed below
+ delta.) Tail now modelled (move_step_tail): structency
advance/arrival @0x40dc61, mid @0x40dd10 (bx flag, list30
stats, FUN_4105ac gate, point checks), e210 block
(FUN_40e210 result 2 -> FUN_40e098 word72 path), de25
block (timer logic), dedc block (FUN_40e314/FUN_40e3f4
flag -> return [esp+0xc]). Tests: 165/165 (+1).
UNVERIFIED: FUN_410a08/FUN_44e5a4/FUN_40e1b8/FUN_40df4c/
FUN_4105ac/FUN_403ce0/FUN_40e210/FUN_40e314/FUN_40e3f4
semantics, unit+0x18/+0x20/+0x24/+0x30 path fields.

## 5bv. Slice 75 results (queue-op FUN_40e4d4)

FUN_40e4d4(list, code=ebx, cb=ecx, stack arg1/arg2; ret 8):
count=FUN_44e708(list); signed >10 -> ret drop; alloc
14B node FUN_44e3b0(list,0xe)==0 -> ret drop; else
FUN_40acf0([node], code, cb, arg2 pushed) link. Wrapper
FUN_40e510 @0x40e510: word-code==0 path re-queues with
code=1/cb=0 pushes (semantics register-garbled in dump,
UNVERIFIED).

Implemented: queue_op_insert, QUEUE_OP_NODE_SIZE/CAP.
Tests: assets 166/166 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44e708/FUN_44e3b0 pool semantics,
FUN_40acf0 link/callback invocation, wrapper 0x40e510,
queue consumer of these 14B nodes (continuation cbs).

## 5bw. Slice 76 results (party move issuer FUN_429cf4)

Issuer @0x429cf4-0x429d9b: three FUN_40bcb4 order-6 issues
to unit [0x4661b8] (eax=[unit+0x68], ebx=[0x4661c0], ecx=0,
arg1=point ptr, arg2 flags=1) with points set by
FUN_40f7e4 (x=edx, y=ebx words): (0x58,0x21), (0x5a,0x1c),
(0x59,0x1b). Then FUN_443c5c(edx=0x429da8 cb, eax=0x2710)
10000ms timer -> [0x4661a0]. (Sibling FUN_429540 is a
7-unit party spawner issuing order 6 per spawn — not
modelled beyond census; its Ghidra output is register-
garbled, needs r2-first pass.)

Implemented: party_move_sequence, PARTY_MOVE_POINTS,
PARTY_MOVE_TIMER_MS. Tests: assets 167/167 (1 new),
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_443c5c timer semantics, callback
0x429da8, FUN_429540 spawner details, [0x4661b8] unit
identity/party globals layout.

## 5bx. Slice 77 results (party spawner FUN_429540)

Spawner @0x429540-0x42984d (r2-first; Ghidra garbles):
abort iff FUN_444af8("space" @0x45c658)==0 or
FUN_44ee30("theparty" @0x45c660)!=0. Else FUN_42a71c(
"The Party..." @0x45c66c, 0x29); [0x4661c0]=FUN_410f40(
'RM37', 0x49); FUN_437940(); preamble 4x(FUN_40f7e4 point
+ FUN_41d874(0xe,0x14)): (49,29)x2,(58,1e)x2;
FUN_404ab0('EX42')/403ba0/403b90; [4661a0]=[4661a4]=0;
point (0x384,0x3c); FUN_4054fc(0,0). 5 spawns
FUN_41451c(scene, template@0x460ab4/afc/b44/b8c/bd4):
globals 4661a8/ac/b0/b4/b8; FUN_4165c0(unit,1,y):
y=1a,1e,1d,UNVERIFIED(spawn4 ebx not reloaded),1f;
order6 points: s1 (58,1a),(58,1c); s2 (58,1e); s3 (55,1d);
s4 (56,24); s5 (5d,1f) — all flags=1, ebx=[4661c0].
Tail FUN_4163f4(unit5,8) + FUN_443c5c(cb 0x429850,3000ms).

Implemented: party_spawner_sequence, PARTY_SPAWNS,
PARTY_SPAWN_PREAMBLE_POINTS, PARTY_SPAWN_TIMER_MS.
Tests: assets 169/169 (2 new), viewer 6/6, blk0 17/17.
UNVERIFIED: spawn4 FUN_4165c0 ebx, FUN_444af8/FUN_44ee30
list semantics, FUN_410f40('RM37') lookup, FUN_41d874,
FUN_4165c0(unit,1,y) effect, callback 0x429850.

## 5by. Slice 78 results (UI click handler FUN_427af0)

Handler @0x427af0-0x427e37 (primary; secondary bit1 pass
@0x427e37+ UNVERIFIED). ecx_param = flags&0xc ? 1 : 4
(@0x427b05). edi = [0x4661e0][0] if [0x4661f0]==1 else 0;
flag128 word = ([0x4661f0]==0) -> [esp+0x128]. flags bit0
==0 or mode [0x4609ac]>3 (unsigned ja @0x427b5b) -> exit.
Pick FUN_405b78(esi, esp+0x114, mask) JT @0x427ae0 masks
[0xffbf,1,0x40,0x80]; fail -> sound 0x16 (@0x427b80 mode0,
join @0x427d4e modes1-3).
mode1: f118!=0 -> FUN_428168(f118, flags); else sound.
mode2: f118!=0 -> FUN_4280dc(f118, flags); else sound.
mode3: f114!=0 -> FUN_427ee8(f114, esi, ecx); else sound.
mode0: f118!=0 -> 428168. f118==0,f11c!=0: FUN_41f348==0
-> msg 0x2aff; !=0: edi==0 -> flag128? msg 0x2afe(arg edi)
: FUN_4173a4? order5 issue (edx=5 via 416d14/40bcb4, sound5)
: msg 0x2afc; edi!=0: FUN_415430!=0 -> order5;
==0: FUN_416cd4(edi,0x400)!=0 -> msg 0x2afc else 0x2afd.
f11c==0: f120==0 -> f114? 427ee8 : exit; f120!=0: edi==0 ->
msg 0x2b00 (+sound16); FUN_425720(ebp,edi)!=0 -> order8
(edx=8, sound6); ==0 -> FUN_425730+43ef2c msgobj (+sound16).
All msg paths play sound 0x16 via FUN_422988.

Implemented: ui_click_handler, UI_PICK_MASKS, UI_SOUND_ERR.
Tests: assets 171/171 (2 new), viewer 6/6, blk0 17/17.
UNVERIFIED: secondary bit1 pass @0x427e37+ (repick
0xffbf, FUN_427368/FUN_42a868 routes), FUN_405b78 pick
fill semantics (struct @esp+0x114 fields f114/f118/f11c/
f120), FUN_41f348/FUN_415430/FUN_416cd4/FUN_4173a4/
FUN_425720/FUN_425730 predicates, FUN_428168/FUN_4280dc/
FUN_427ee8 callees, 416d14 arg marshalling (ebx from
[esp+0x120] swizzle), FUN_43f14c/FUN_43ef2c message text.

## 5bz. Slice 79 results (UI handler secondary pass FUN_427af0)

Secondary @0x427e37-0x427eca (all primary paths join here):
flags bit1==0 -> skip; mode [0x4609ac]!=0 -> skip; repick
FUN_405b78(esi, esp+0x100, 0xffbf) fail -> skip. Else
priority chain: [esp+0x104]!=0 -> FUN_427368() +
FUN_42a868(f104, edx=1, ebx=0); elif [esp+0x108]!=0 ->
FUN_427368() + FUN_42a79c(f108, edx=1) (ebx NOT set —
repick-clobbered leftover, UNVERIFIED); elif
[esp+0x10c]!=0 -> FUN_427368() + FUN_42a7d8(f10c) with NO
edx/ebx setup in-binary (both post-repick leftovers,
UNVERIFIED). Mode reset @0x427eca:
[0x4609ac]=0 if nonzero (store skipped iff already 0) —
mode_out always 0 at handler exit.

Implemented: ui_click_secondary.
Tests: assets 172/172 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_405b78 struct fill at esp+0x100 (fields
f104/f108/f10c meanings), FUN_427368/FUN_42a868/
FUN_42a79c/FUN_42a7d8 semantics, edx/ebx leftovers
passed to 42a79c/42a7d8 (FUN_405b78 clobbers both,
never restored; FUN_427368 preserves them).

## 5ca. Slice 80 results (pick helper FUN_405b78)

Helper @0x405b78-0x405dc9: eax=input point ptr, edx=out
struct (0x14B zeroed via FUN_44fa50), ebx=mask saved
[esp+0x14]; [esp+0xc]=0x7fffffff sentinel. Local point =
input + camera words [0x4635e8]/[0x4635ea] (16-bit adds).
Main chain only if mask&0x4f != 0 (ah = mask low byte
@0x405bcd/@0x405bd3; NOT high byte — R1 falsifier defect,
fixed):
FUN_4179e0(input, esp-buf, mask&0x45, mask&0x40); signed
range 0<=buf0<0x7fffffff else fail-skip; masks 0xffbf/0x40
shortcut-accept; else predicate ladder (A=415258,
B=41725c, C=415424, idealized stable): accept iff
(mask&8 && C) || (B && ((A&&mask&1) || (!A&&mask&2)))
@0x405c35-0x405cb1. Accept: edi=2, limit=buf0,
esi=FUN_41672c.
Blocks (run regardless of main chain): mask&0x20 ->
FUN_41c78c refill; 0<=buf0'<limit -> edi=1, limit=buf0',
esi=FUN_41ccac. mask&0x10 -> FUN_423c7c refill,
id10=[esp+0x18]; 0<=buf0''<limit -> edi=4,
esi=FUN_423f60 (limit unchanged).
Rejects: edi==2 && B && FUN_4112a4(esi) -> clear;
esi!=0 && FUN_4112ac(esi)==0 -> keep only if edi==4 &&
id10!=0 && FUN_4231e4!=0 else clear. field0 = esi or
FUN_40fcd8(local point); field0!=0 && edi==0 -> edi=3.
JT @0x405b64: kind0 ret0; kind1 fill +8 ([esp+4]);
kind2 fill +4 (ecx); kind3 ret struct; kind4 fill +0xc
([esp+0x18]). Note 0xffbf sets bits 0x20/0x10 too, so
blocks can override the shortcut kind2.

Implemented: pick_resolve(mask, buf0, A, B, C, hit41672c,
buf0_after20, hit20, buf0_after10, hit10, id10_nonzero,
lookup_nonzero, c4112a4, c4112ac, c4231e4).
Tests: assets 173/173 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4179e0 buf fill semantics (buf0 id +
[esp+4]/[esp+0x18] auxiliaries), FUN_415258/FUN_41725c/
FUN_415424 predicate definitions (stability assumption),
FUN_41672c/FUN_41c78c/FUN_41ccac/FUN_423c7c/FUN_423f60/
FUN_4112a4/FUN_4112ac/FUN_4231e4/FUN_40fcd8, camera
word provenance [0x4635e8]/[0x4635ea].

## 5cb. Slice 81 results (pick-fill scan FUN_4179e0)

Scan @0x4179e6-0x417b35 over list [0x4644d4] nodes
{obj@0,next@4}: per candidate ebx=obj: kind=word[+0xcc],
dx=([+0xe6]<=0 signed setle), [esp+0x10]=(word[+0x74]==1),
[esp+0xc]=(6<=kind<11 signed).
Branch1 (w74==1 && FUN_41f3c0(obj)!=0): e2[+0xe2]!=0 or
w116[+0x116]!=0 -> skip; dx==0 -> accept-check; dx!=0
requires word[esp+0x14] (edx arg = mask&0x45) !=0 (cmp
flags survive jmp to je @0x417b03).
Branch2 (else): [+0x10e]!=0/e2/w116 -> skip; dx!=0 &&
mask45==0 -> skip; w74==1 (41f3c0==0 path) && dx!=0:
[esp+0xc]==0 -> skip, [0x4609ac]!=1 -> skip. Then
@0x417af1: ebx-arg word (mask&0x40) !=0 requires
FUN_415694(obj)!=0. Branch1 bypasses 415694 gate.
Accept-check: d=FUN_417b38(obj, point); 0<=d<best
(signed) -> best=d, bestobj=obj. Exit: *ecx_arg=best
(init 0x7fffffff), ret bestobj (0 if none). In
FUN_405b78, ecx=esp local buf so buf0=best distance.

Implemented: PickCandidate, pick_fill_candidate_ok,
pick_fill_scan.
Tests: assets 174/174 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_41f3c0/FUN_415694 predicates,
FUN_417b38 distance metric (calls FUN_4466cc; /3
signed divisions on [obj+0xba]/[obj+0xb8] sar16 fields),
list [0x4644d4] membership/order, obj field semantics
(+0xcc kind, +0xe6, +0x74, +0xe2, +0x116, +0x10e).

## 5cc. Slice 82 results (pick distance core FUN_417b38)

Core @0x417b38-0x417c0f: esi=obj, edi=input point.
FUN_4466cc([obj+4], esp+0x10) fills struct; t1 =
sar16([obj+0xba]); a1 = magic lea4t/sub/sar31/shl2/sbb/
sar2 == trunc0(3*t1/4) @0x417b59-0x417b6c (t1 range
[-32768,32767] so no 32-bit overflow); bx =
movsx16(sar16(s14) - a1); s14/s12e/s10 name the dwords
actually read at the sar16 sites @0x417b6f/@0x417b8f/
@0x417be9 (post-push offsets; struct-field identity
UNVERIFIED). a2 =
trunc0(sar16([obj+0xb8])/2) via sar31/sub/sar1;
dx = movsx16(sar16(s12e) - a2) -> FUN_44b0b0(esp+4, dx,
bx) UNVERIFIED. Gates: FUN_446880([obj+4]) ax==0 or
FUN_44b1f8(esp, edi) ax==0 -> ret -1. Else two
FUN_44add0 point builds (bx2 = sar16(s10) -
trunc0(t1/2) full sub; edx2 = sar16(s12e)) and ret =
FUN_44aefc(p1, p2) — callee semantics UNVERIFIED.

Implemented: pick_distance_parts (+_sar16/_movsx16/
_trunc_div helpers).
Tests: assets 175/175 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4466cc struct fill layout,
FUN_44b0b0/FUN_44add0/FUN_44aefc geometry,
FUN_446880/FUN_44b1f8 gate predicates, edi point
word/packed inputs to second build, exact s10/s12e/
s14 field identities in the 4466cc struct (note
@0x417b6f [esp+0x14] post-push and @0x417be9 [esp+0x10]
post-ret4 read the SAME slot F+0x10; model uses one
frame10 param, R1 gap fixed).

## 5cd. Slice 83 results (point copy FUN_4466cc/FUN_44ae08)

FUN_4466cc(out=edx, src=eax) @0x4466cc: ebx=edx,
edx=src+8, eax=out, call FUN_44ae08 — memcpy of exactly
4 bytes (ecx=4: movsd 1 dword + repne movsb count 0),
ret eax=out. So FUN_417b38's frame: F+0x10 dword =
w0|w1<<16 from [src+8]; sar16(F+0x10)=sext(w1);
sar16(F+0xe dword)=sext(w0) (high half of the dword
overlapping struct start). Sibling FUN_44ae30 point
equality: word0/word1 cmp jne -> 0 else 1; null args ->
error handler FUN_453ff7 (UNVERIFIED).

Implemented: point_copy_at8, point_words_equal.
Tests: assets 177/177 (2 new), viewer 6/6, blk0 17/17.
UNVERIFIED: [obj+4]+8 word semantics in templates
(packed point origin?), FUN_453ff7 error path,
cluster neighbors @0x4466dd/@0x4466f8 (word arithmetic
helpers), FUN_44b0b0/FUN_44add0/FUN_44aefc geometry.

## 5ce. Slice 84 results (geometry word helpers FUN_44b0xx)

Cluster after FUN_44ae30: FUN_44b0b0 pack4 @0x44b0b0:
[eax]=dx, [+2]=bx, [+4]=cx, [+6]=word[esp+4] stack arg,
ret 4. FUN_44b0c8 memcpy8 idiom (ecx=8: 2 dwords + tail
0) ret dst. FUN_44b0f0 point-add: cx=word0+edx,
si=word1+ebx stored low words (wrap). FUN_44b108
rect-inset: w0+=edx, w1+=ebx, w2-=2*edx, w3-=2*ebx
(esi/edi word loads, full-reg adds/subs, word stores).

Implemented: pack4_words, copy8_words, point_add2,
rect_inset4.
Tests: assets 178/178 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: cluster consumers (which rects/points —
FUN_417b38 uses pack4 with (dx,bx,t3,pushed t1)),
FUN_44add0/FUN_44aefc (point build/distance),
FUN_446880/FUN_44b1f8 gates from slice 82.

## 5cf. Slice 85 results (point build FUN_44add0 + distance FUN_44aefc)

FUN_44add0(dst=eax, edx, ebx) @0x44add0: [dst+2]=bx low
word first, [dst]=dx low word, ret dst; dst==0 -> error
FUN_453ff7. FUN_44aefc(p=edi, q=esi) @0x44aefc: validates
all 4 words (movsx + cmp 0xffff8000/-32768 jle-err;
cmp word,0x7fff/32767 jl-ok) — valid iff
-32767<=sext(w)<=32766 else error path (modelled None;
whether FUN_453ff7 returns UNVERIFIED). dx = sext(p0) -
sext(q0); dy = sar16(p_dword) - sar16(q_dword) ==
sext(p1)-sext(q1); sum = dx*dx+dy*dy (imul 32-bit
wrap); fild dword, fsqrt, FUN_451dfa (fnstcw, CW byte
0x1f -> RC=truncate, frndint), fistp qword -> eax low:
trunc(sqrt(wrapped_sum)); wrapped-negative sum ->
fsqrt NaN -> fistp indefinite -> eax 0 (modelled).

Implemented: point_build2, point_distance.
Tests: assets 179/179 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_453ff7 error semantics (fatal vs
continue), FUN_446880/FUN_44b1f8 gates (slice 82),
whether real coords ever approach wrap zone.

## 5cg. Slice 86 results (distance gates FUN_446880/FUN_44b1f8)

FUN_446880(obj) @0x446880: 1 iff word[obj+0x48]==0 AND
word[obj+0x68]!=0 else 0. FUN_44b1f8(rect=eax,
point=edx) @0x44b1f8: strict containment on
sign-extended words: px>=x (jl fail @0x44b200),
px<x+w (movsx + sar16([rect+2]) sum, jge fail),
py>=y (jl fail), py<y+h (sar16 sums, jge fail);
else 1. In FUN_417b38 the rect is the pack4 output
(dx, bx, t3, t1) and the point is the click input.

Implemented: gate446880, point_in_rect.
Tests: assets 180/180 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: obj+0x48/+0x68 field semantics,
FUN_44b244 sibling (inclusive variant with -1 bias),
pack4 rect coordinate meanings in 417b38.

## 5ch. Slice 87 results (list-pool helpers)

List header in owner: flags byte@+0, elem-size@+4,
head@+8, tail@+0xc, count@+0x10. Node 12B {data@0,
next@4, prev@8}. FUN_44e708 count getter; FUN_44e70c
sete count==0. FUN_44e670(list): cb = flags&4 ?
0x44e66c : 0 -> FUN_44e688 walk: per node cb([node])
if cb!=0; elif flags&1: re-append to pool list
0x462354 storing [node]-4 (block-header convention),
free via FUN_44dc8c on alloc fail; else free [node]
via FUN_44dc8c; node returned via FUN_44e570(pool
0x472680, node). Epilogue tail=count=head=0, ret 1.
FUN_44e3b0(list, size): chunk 12B alloc (pool
FUN_44e640 via global [0x472690] else FUN_44dc20(0xc));
fail -> 0. Head path [chunk+8]=0; append path links
oldtail+4=chunk, chunk+8=oldtail; tail=chunk,
chunk+4=0, count++. size==0 -> [chunk]=0 ret chunk.
Else [list+4]=size; flags&1 ? FUN_44eb8c(size) :
FUN_44dc6c(1,size); fail -> FUN_44e5a4 unlink ret 0.

Implemented: list_count, list_is_empty, list_clear_cb,
list_node_alloc, list_clear_final_state, constants.
Tests: assets 181/181 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44e640/FUN_44dc20/FUN_44dc6c/
FUN_44eb8c/FUN_44dc8c/FUN_44e570 pool+alloc semantics,
FUN_44e5a4 unlink count effect, cb 0x44e66c body,
flags&1 block-header convention ([node]-4 stored),
global pool [0x472690]/[0x472680] layout.

## 5ci. Slice 88 results (node unlink FUN_44e5a4)

FUN_44e5a4(list, node) @0x44e5a4-0x44e63f: prev=
[node+8], next=[node+4], count=[list+0x10]. Guards:
count==0 -> ret 0; prev==0 && next==0 && count>1
(unsigned jbe @0x44e5c4 falls through) -> ret 0;
count==1 sole node proceeds. Relink: prev==0 ->
head=next else [prev+4]=next; next==0 -> tail=prev
else [next+8]=prev. Disposal of [node] by list flags
byte: &1 -> pool-append 0x462354 storing [node]-4
(size-0 node; alloc-fail -> free [node]-4 via
FUN_44dc8c); elif &4 -> skip; else free [node].
Node zeroed {0,0,0}, FUN_44e570 pool return, count--,
ret 1.

Implemented: list_unlink.
Tests: assets 182/182 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44dc8c free semantics, pool
0x472680/0x462354 layouts, flags&1 block-header
convention origin, callers' prev/next invariants
when guards trip.

## 5cj. Slice 89 results (pathfind FUN_410a08)

FUN_410a08(struct=eax, target=edx, list=ecx->ebp,
owner=ebx, stack arg; ret 4) @0x410a08-0x410bb6:
[struct0]==[target0] (@0x410a1d): FUN_44e670(list)
clear; FUN_44e2f4(list,[struct]) ok -> ret 1; fail ->
FUN_44abe0(0x2710, [0x46446c]) delay ret 0. Else: walk
[0x464484] clearing word[obj+0xa4]=0; edi=FUN_410670
(0,[struct],0,0,buf0): 0 -> delay ret 0. Frontier loop
@0x410aba: [esp+8]=0x7fffffff sentinel, [esp+4]=best:
FUN_41099c(edi, esp+8) -> cost [esp+8], node eax:
cost==sentinel -> FUN_4106f8(edi) cleanup ret 0;
cost>=best (signed jge) -> walk phase; node ax==0 ->
cleanup ret 0; else FUN_410754 expand loop. Walk
@0x410b2c: esi=[esp+0xc] chain via [esi+6] appends
(FUN_44e2f4) and [esi+0xe] next until ==edi; fail ->
delay ret 0. Final FUN_44e2f4(list,[struct]): fail ->
delay ret 0; ok -> FUN_4106f8(esi), ret 1.

Implemented: pathfind_410a08(first_eq, eq_append_ok,
search_ok, steps sentinel/zero/ge/ok, walk_ok,
final_ok) -> (ret, delay, cleanup).
Tests: assets 183/183 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_410670/FUN_41099c/FUN_410754/
FUN_4106f8 search internals (best-cost update in
[esp+4] provenance, frontier node fields [esi+6]/
[esi+0xe]), FUN_44e2f4 append semantics, FUN_44abe0
delay, steps-exhausted assumption.

## 5ck. Slice 90 results (head pruning FUN_40e1b8)

FUN_40e1b8(unit=eax, target=edx) @0x40e1b8-0x40e1e1:
esi=&unit+0x30 list; loop: ebx=[unit+0x38] head; ==0 ->
exit @0x40e17b; FUN_44ae30(target=ecx, [ebx] node
point) ax!=0 -> exit; ==0 -> FUN_44e5a4(list, head)
unlink, re-read head. Prunes front nodes until head
point equals target or list empties. (Sibling
FUN_40e1e4: count>1 gate then FUN_4105ac(head data...);
FUN_40e210 next — move-step e210 block, not modelled.)

Implemented: prune_head_until_match.
Tests: assets 184/184 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: node point field provenance ([node] is a
point struct ptr?), FUN_44e5a4 guard interaction when
count==1 sole node (prune of last node: unlink guard
count==1 proceeds — consistent), epilogue @0x40e17b
return value.

## 5cl. Slice 91 results (queue-scan FUN_40e314)

FUN_40e314(unit=eax, list=edx, sublist=ecx,
counterptr=[esp+0x24], outwordptr=[esp+0x28]; ret 0xc)
@0x40e314-0x40e3ef: [counter]=0, word[outword]=0,
local result=0. FUN_44e708(list)<1 signed -> ret 0.
flag_local = FUN_416734(unit)!=0 && FUN_41cf84(that)
!=0. Walk head nodes while node!=0 && counter<0x5a
(signed jl @0x40e3df): ecx=[node]; FUN_40e46c(ecx,
sublist): ax!=0 and (!flag or FUN_40cc0c(ecx,sublist)
!=0) -> word[outword]=1 @0x40e3ac, ret result_local;
else queue-op FUN_40e4d4(...) @0x40e3c7, counter++,
result_local=1, node=[node+4]. Exhaust -> ret
result_local. (Move-step dedc uses ret!=0 -> flag and
outword ([esp+8] in caller) for the FUN_40e3f4 gate.)

Implemented: scan_nodes_40e314, QUEUE_SCAN_CAP.
Tests: assets 185/185 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_416734/FUN_41cf84 predicates,
FUN_40e46c/FUN_40cc0c node checks, FUN_40e4d4 call
argument marshalling at @0x40e3b3 (register shuffle
post-push), third stack arg identity (ret 0xc),
counter-cap signedness at extremes.

## 5cm. Slice 92 results (final gate FUN_40e3f4)

FUN_40e3f4(unit=eax, list=edx, aux=ebx) @0x40e3f4-
0x40e46b: esi=unit, ecx=list, ebp=aux; lea ebx,
[unit+0x1b0] (dead after). edi = count>1 (signed jg
@0x40e411 on FUN_44e708(list)) ? FUN_4105ac([head],
[next]) : 0. Two FUN_40e4d4 queue-ops into aux
(edx=ebp): code ebx=5 then ebx=6, cb ecx=edi both,
stack args (0,0)/(0, saved-next-data). Always eax=1.

Implemented: final_gate_40e3f4(count, c4105ac) ->
(1, edi, (5,6)).
Tests: assets 186/186 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4105ac semantics, FUN_40e4d4 arg
marshalling detail (stack saved values), dead
[unit+0x1b0] lea purpose, aux list identity.

## 5cn. Slice 93 results (timer-arm FUN_40df4c)

FUN_40df4c(unit=eax, flag=dx) @0x40df4c-0x40e091+:
dx==0 or word[unit+0x4c]!=0 -> exit @0x40e03d (edi
untouched). dist=FUN_40f850(FUN_415978([unit],
unit+0x52)): <100 signed -> near: [unit+0x86]==500 ->
exit; else cancel [unit+0x82] via FUN_443d84 if
nonzero, [unit+0x86]=500, FUN_443c88(tick/500 trunc
div sar31+idiv, 500, cb 0x40bf70, unit) -> [unit+0x82],
edi=1. >=100 -> far recheck dist2: <=144 signed ->
edi=0 exit @0x40e03b; [unit+0x86]==2000 -> exit; else
same arm with 2000 (edi=0 via fallthrough xor).
Epilogue: word[unit+0x72]!=0 path clears it + tick
compare vs [unit+0x62] (unsigned jbe, +0x3e8 rearm,
[unit+0x78]+=2); word[unit+0x72]==0 path: tick>
[unit+0x62] -> word[unit+0x60]=edi low word; else
word[unit+0x60]=1.

Implemented: timer_arm_40df4c (arm decision only).
Tests: assets 187/187 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_415978/FUN_40f850 distance sources
(dist1 vs dist2 repeat-call equivalence),
FUN_443c88/FUN_443d84 timer semantics, tick source
FUN_43fa07 vs FUN_444d10 in epilogue, +0x60/+0x62/
+0x72/+0x78/+0x82/+0x86 field meanings, edi entry
value at early exits (caller edi=struct in move-step).

## 5co. Slice 94 results (node check FUN_40e46c)

FUN_40e46c(p=eax, q=edx, radius=ebx) @0x40e46c-
0x40e4d1: dx=word[p0]-word[q0], dy=word[p1]-word[q1]
(zero-extended words via xor+mov r16). radius==1
(cmp eax,1 @0x40e48e): abs idiom cdq/xor/sub; max of
|dx|,|dy| (signed jle picks larger); ret setle <=1
(Chebyshev). Else: dx²+dy² (imul 32-bit) vs radius²,
ret setl strict <. In FUN_40e314 the radius arg is
the caller ebx saved at [esp+0x20] (move-step bx flag
0/1: flag=0 -> squared vs 0 -> always 0 here... note
40e314 only reaches 40cc0c when flag set; 40e46c
failure routes to queue-op).

Implemented: node_check_40e46c.
Tests: assets 188/188 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: p/q point field provenance beyond words
0/2, radius values beyond {0,1} in shipped callers,
FUN_40cc0c (flag-path second check).

## 5cp. Slice 95 results (LOS dispatch FUN_40cc0c/FUN_44fa70)

FUN_40cc0c @0x40cc0c is a trampoline: ebx=0x404f04
(solidity handler), call FUN_44fa70, ret (args
preserved). FUN_44fa70(p=eax, q=edx->ecx,
handler=esi) head: word[p1] vs word[q1] signed jle
@0x44fa7e — if p1>q1 swap endpoints. dx = sext(q0)-
sext(p0) (movsx), dy = sar16 dwords == sext(q1)-
sext(p1) post-swap. dx>0: dx>dy (signed) ->
FUN_44fadc(ecx=1) else FUN_44fb44(ecx=1); dx<=0:
-dx>dy -> FUN_44fadc(ecx=-1) else FUN_44fb44(ecx=-1).
Walkers are Bresenham-style (44fadc copies point via
FUN_44ae08, error doubles, calls handler [esp+0x14]
per step, ax==0 abort @0x44fb09). Handler 0x404f04:
2x2 tile solidity probe over map [0x45e240] (bit0
test), grid word [0x464344]+4 stride.

Implemented: los_dispatch_44fa70 (head decision).
Tests: assets 189/189 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44fadc/FUN_44fb44 walker bodies
(error accumulation, step loops, return senses),
handler 0x404f04 grid indexing details, FUN_40cc0c
caller arg provenance (node point vs sublist point).

## 5cq. Slice 96 results (Bresenham walkers FUN_44fadc/FUN_44fb44)

FUN_44fadc(p=eax, dx=edx, dy=ebx, sign=ecx,
handler pushed) @0x44fadc: copy p local (44ae08);
ebp=2dx, ebx=2dy (add ebx,ebx); E=2dy-2dx->ebp;
err=2dy-dx->edx. Handler(local) ax==0 -> ret 0.
Loop: esi(dx) dec; ==-1 -> ret 1. err<0 (signed jl):
err+=2dy. Else: word1++ (dword [esp+2] inc, word
store), err+=E. word0 += cx sign (16-bit add).
Handler !=0 loop else ret 0. FUN_44fb44 mirror:
err=2dx-dy, E=2(dx-dy), counter=dy; err<0: err+=2dx;
else word0+=sign, err+=E; word1++ always.
Major-delta magnitude: FUN_44fa70 negates edx
@0x44faba before both walker calls, so walkers
always receive |dx| (counter/err/E use magnitude;
R1 defects fixed).

Implemented: bresenham_walk(p, dx, dy, sign,
variant, handler_seq).
Tests: assets 190/190 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: handler 0x404f04 solidity details,
handler_seq exhaustion assumption, [esp+2] unaligned
dword inc side effects beyond word1 (binary-faithful
in stores), ret eax upper bits on handler-0 exits.

## 5cr. Slice 97 results (solidity handler 0x404f04)

Handler @0x404f04-0x404f6e (point=eax): esi=[0x464344]
map header (stored back on exit); edx=sar16([eax])=
sext(y); ebx=word[esi+4]&0xffff=W; eax base idx =
(y-1)*W + (sext(x)-1) + [0x45e240]. Scan: rows
ebx=0,1 (cmp 2 jl @0x404f60); per row cols edx=0,1:
byte bit0==0 -> ret 1 @0x404f3b; else idx++ (@0x404f43
/ test second byte @0x404f49); row advance idx +=
(W-1) @0x404f59 from post-col position. Checked
offsets: idx0, idx0+1, idx0+W+1, idx0+W+2 (diagonal
band, NOT square 2x2). All bit0 set -> ret 0.

Implemented: tile_clear_404f04(map_bytes, x, y, width).
Tests: assets 191/191 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: map header layout ([0x464344], word+4=W
identity), map base [0x45e240] provenance, out-of-
bounds idx behavior (binary dereferences unchecked),
bit0 semantics in real mapdoor/room data.

## 5cs. Slice 98 results (best-score search FUN_4105ac)

FUN_4105ac(obj=eax, target=edx->ebp, aux=ebx->edi)
@0x4105ac-0x410666: best=0x7fffffff ([esp]), bestobj=0
([esp+8]). Chunk walk [obj+0x44] -> [chunk+4] next;
ecx=[chunk] obj; inner esi=[ecx+0xc] chain [+4]:
[[esi]] == target (dword cmp @0x4105e9) -> next;
FUN_403cb0(ecx) ax==0 -> next; aux==0 -> ret ecx now
(@0x410601). score = 100*FUN_403de4(ecx, edi) +
FUN_403a54(ecx, [edi]) (imul 0x64, lea sum);
FUN_403ba0(ecx)!=0 -> score += 0x186a0. score==0 ->
ret ecx now. score<best unsigned (jae skip) ->
best/bestobj update. End: ret bestobj.

Implemented: best_match_4105ac.
Tests: assets 192/192 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_403cb0/FUN_403de4/FUN_403a54/
FUN_403ba0 scorer semantics, chunk [obj+0x44] list
identity, node-id [[esi]] provenance, ecx reload
per chunk (chunk data stable across inner loop).

## 5ct. Slice 99 results (scorer callees FUN_403cb0/403de4/403a54/403ba0)

FUN_403cb0(obj, id_a=edx, id_b=ebx) @0x403cb0: walk
[obj+0xc] chain; count [[node]]==id_a or ==id_b
(full-dword cmps); ret setg count>1. In FUN_4105ac:
id_a=current node id, id_b=target — self-match makes
count>=1, so ok iff a second match exists.
FUN_403de4(obj, aux=edx) @0x403de4: first node with
[node data]==[aux] -> FUN_40f850(node+4, aux+4)
squared distance; else 0.
FUN_403a54(obj) @0x403a54: call dword[obj+0x70]
vtable slot, eax=obj in.
FUN_403ba0(obj) @0x403ba0: ret word[obj+0x22].

Implemented: scorer_ok_403cb0,
scorer_lookup_dist_403de4, scorer_vtbl70,
scorer_bonus_403ba0.
Tests: assets 193/193 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: [obj+0xc] list identity, FUN_40f850
distance definition here (point+4 fields),
vtable +0x70 slot implementations per class,
word+0x22 bonus field semantics, scorer callers'
id_a provenance (current node id at 4105ac call).

## 5cu. Slice 100 results (proximity acquisition FUN_416d30)

FUN_416d30(unit) @0x416d30-0x416e38: FUN_4155c4 gate
ax==0 -> ret. ebp=[unit+0x124]; mode=[unit+0xee];
ebx=[unit+0xd6]. mode==1: chain ebx==0|41cc20==0|
41d028==0|41d1b4==0 -> eax=1 (else 0 @0x416d99);
eax!=0 -> ebp=0x31 @0x416d9f. List head
[[unit+0xf2]+0x6c]; ==0 -> ret. Walk nodes (next
[ebx+4]): skip unless word[c+0x74]==1, FUN_415258==0,
FUN_416cd4(c,0x1000)==0, word[c+0xcc]!=5,
FUN_40f850(unit+0xf6,c+0xf6)<ebp signed. Match:
FUN_416eb0(unit,c,ebx=0) click-issue; re-dist<0x19
signed -> FUN_416e3c(unit); ret. Micro-accessors
nearby: FUN_416d14 ret [unit+0x68] queue owner;
FUN_416d18 store [unit+0x210]=edx, jmp 0x40bdf0 with
[unit+0x68]; FUN_416d28 ret [unit+0x210].

Implemented: acquire_416d30.
Tests: assets 194/194 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4155c4 gate semantics, FUN_416e3c
follow-up, list [[unit+0xf2]+0x6c] identity/order,
+0x124/+0xee/+0xd6 field meanings, 0x40bdf0 tail.

## 5cv. Slice 101 results (retaliation scan FUN_416e3c)

FUN_416e3c(unit=edi) @0x416e3c-0x416e9f: walk
[[unit+0xf2]+0x6c] list (head==0 -> ret): per node
ecx: ecx==unit -> next; word[ecx+0x74]!=0 -> next;
FUN_4155c4(ecx)==0 -> next; dist2=
FUN_40f850(unit+0xf6, ecx+0xf6) >= 0x384 signed ->
next; else ebx=1, FUN_416eb0(ecx, edx=unit, ebx=1)
issue and CONTINUE loop (all matches issue).

Implemented: retaliate_scan_416e3c, RETALIATE_RANGE2.
Tests: assets 195/195 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4155c4 gate (shared with slice 100),
FUN_416eb0 bx=1 mode1 order1 shortcut interaction
(slice 73), list identity ([[+0xf2]+0x6c] same as
slice 100 acquisition list).

## 5cw. Slice 102 results (unit gate FUN_4155c4)

FUN_4155c4(unit) @0x4155c4-0x415648 returns 1 iff all:
FUN_40be48([unit+0x68])==0; FUN_415258(unit)==0;
word[unit+0x10a]==0; FUN_41583c(unit)!=0;
FUN_415248(unit)==0; word[unit+0x116]==0;
word[unit+0x11c]==0; word[unit+0x11e]==0;
FUN_40be18([unit+0x68])==0; dword[unit+0xee]!=0.
Short-circuit order as listed; any failure ret 0.
Used by acquisition (416d30) and retaliation
(416e3c) gates.

Implemented: unit_gate_4155c4.
Tests: assets 196/196 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_40be48/FUN_40be18 queue predicates,
FUN_415258/FUN_415248 predicates (also pick ladder),
FUN_41583c semantics, word field meanings
(+0x10a/+0x116/+0x11c/+0x11e), mode +0xee values.

## 5cx. Slice 103 results (queue predicates FUN_40be48/40be18/40be28)

FUN_40be48(owner=[unit+0x68]) @0x40be48:
FUN_433f38(owner)==2 -> ret 0 else word[owner+0x80].
FUN_40be18(owner) @0x40be18: ret (FUN_44e708(owner+4)
>0 signed setg). FUN_40be28 sibling @0x40be28:
count>0 -> [[owner+0xc]] first data else 0x16.
Nearby: FUN_40be64 setter word[obj+0x80]=dx;
FUN_40be6c timer-arm-ish (word+0x94=1, tick+0x64 ->
[+0x8a] when word+0x8e!=0 && word+0x90==0) UNVERIFIED.

Implemented: queue_pred_40be48, queue_pred_40be18,
queue_first_40be28.
Tests: assets 197/197 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_433f38 state semantics (==2 case),
owner struct at [unit+0x68] layout (+4 sublist,
+0xc tail, +0x80 word), FUN_40be6c.

## 5cy. Slice 104 results (game-state flags FUN_433f38 family)

Getters @0x433f38/0x433f40/0x433f48: plain loads of
globals [0x461434]/[0x461438]/[0x46143c] (40be48's
"state" is g434, NOT per-owner). FUN_433f50
@0x433f50-0x433f96: ret 1 iff g434==2, or (g434==0 &&
g438==1), or (g434==1 && g43c==1). FUN_433f98
@0x433f98-0x433fcd: same minus the g434==2 term.

Implemented: game_flag_433f50, game_flag_433f98.
Tests: assets 198/198 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: meaning of globals 0x461434/38/3c (game
mode/state machine), writers of those globals,
callers of 433f50/433f98 (census), other getter
siblings in cluster (0x433fd0+ garbled region).

## 5cz. Slice 105 results (state global writers census)

Byte-scan census of 0x461434 (29 hits), 0x461438 (3),
0x46143c (4) in Ei.exe .text. Writers:
- Init @0x433b99-ba3: edx=2 -> all three globals.
- g434: A3 mov [g434],eax @0x433d37/@0x433ea8;
  mov [g434],edx @0x433d93; C7 imm32=1 @0x433dc9/
  @0x433de0 (state-set-to-1 sites).
- g438: setter mov [g438],ecx @0x433efb (ret-cleansed
  leaf @0x433ef0ish).
- g43c: setter mov [g43c],ecx @0x433f2d (in FUN
  @0x433f08, ecx=eax arg); mov [g43c],esi @0x4346b9.
Readers are the slice-104 getters/composites +
~20 direct A1 loads in 0x432e00-0x434e00 region
(state machine cluster) — UNVERIFIED semantics.

Implemented: game_state_initial, game_state_set.
Tests: assets 199/199 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: setter function boundaries/args
(0x433ef0/0x433f08 prologues), values' game meaning
(2=initial, 1=active?), A3 writer contexts
(@0x433d37 value from eax arg), reader cluster
semantics 0x432e00-0x434e00.

## 5da. Slice 106 results (map grid provenance)

Census: [0x464344] maphdr 65 refs (mostly readers in
0x404600-0x406f00 map-accessor cluster + store-backs
89 3d @0x404df3/@0x404e53); [0x45e240] mapbase 21 refs.
Alloc @0x40487f: ebp = word[maphdr+6] (movzx) *
word[maphdr+4] (dx, &0xffff after sar-free load);
FUN_44dc20(ebp) -> [0x45e240]; fail -> delay
FUN_44abe0(0x2710). Fill: memcpy idiom from esi
buffer @0x4048c9; then resource opens type 0x270d
(@0x4048df via FUN_4411c4/FUN_440db8) and 0x270f
(@0x404811). Loader takes &maphdr pushed @0x40463b.
Handler register save/restore @0x404f64 explains
store-back writers (esi preserved through calls).

Implemented: map_grid_alloc_size.
Tests: assets 200/200 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: loader buffer esi provenance (which .res
entry feeds the memcpy), FUN_4411c4/FUN_440db8/
FUN_443174/FUN_44f258 open/read chain, resource
types 0x270d/0x270f identities in BLK0 census,
maphdr struct fields beyond +4/+6, grid byte bit0
semantics in shipped mapd/room data.

## 5db. Slice 107 results (map loader chain provenance)

Loader function (sub esp,0x24; entry <0x4046e0):
FUN_440db8([0x46434c], edx=0) -> esi buffer (0 -> ret);
FUN_443174(esp) snapshot; maphdr[0]=u16[snap+4],
maphdr[2]=u16[snap+6] (@0x40473e-4e, unaligned);
FUN_440bb0(snap,0) -> [0x464340] (0 -> ret);
FUN_44add0 point build (esp+0x20, 0,0);
FUN_441208(esi, [0x464340]); FUN_4411c4(edx=1);
FUN_402da0(); FUN_440db8 -> esi; FUN_443174(esp+0x10);
FUN_440bb0 -> [0x464348]; FUN_441208(esi, [0x464348]);
FUN_4411c4(edx=0x270f); FUN_402da0; FUN_440db8 -> esi;
grid alloc (slice 106); memcpy esi->grid;
FUN_4411c4(edx=0x270d)... Each load failure exits
via FUN_44ad44 cleanup ret. word[maphdr] snapshot
gate @0x4046e5: word[ptr]==0 -> delay FUN_44abe0(9).

Implemented: maphdr_words_from_snapshot, MAP_LOAD_IDS.
Tests: assets 201/201 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_440db8/FUN_443174/FUN_440bb0/
FUN_441208/FUN_4411c4/FUN_402da0 resource-layer
semantics vs blk0.py types (ids 1/0x270f/0x270d),
snapshot struct layout beyond +4/+6, maphdr fields
+4/+6 (W/H) writers, second-cycle snapshot use.

## 5dc. Slice 108 results (resource helpers FUN_440db8/FUN_443174)

FUN_440db8(handle=eax, id=edx) @0x440db8: ebx=
0x706d6263 ('cbmp'), edx &= 0xffff (and edx,0xffff
@0x440dbe), call FUN_440dcc (alloc 0x30 node via
FUN_44dc6c(1,0x30), fail -> delay 0x2710/[0x4714b8]).
FUN_443174(dst=eax, src=edx) @0x443174: shuffle
then FUN_44b0c8 8-byte copy (slice 84). Sibling
getters @0x443184+: word[eax+0x1a], word[eax+0x10],
sar16([eax+4]), sar16([eax+2]) snapshot accessors.
FUN_440bb0 @0x440bb0 is the larger open/search
(0x78 frame, [0x461cc8] gate, memset 0x40) —
UNVERIFIED body.

Implemented: cbmp_resource_request, snapshot8_copy,
CBMP_TYPE.
Tests: assets 202/202 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_440dcc find semantics vs blk0.py
(type,id,group) entries, FUN_440bb0 body,
FUN_441208/FUN_4411c4 arg roles, snapshot struct
field meanings beyond +4/+6 words.

## 5dd. Slice 109 results (resource node fill FUN_440dcc)

FUN_440dcc(handle,type,id) @0x440dcc-0x440ef6: alloc
48B node FUN_44dc6c(1,0x30) (fail -> delay 0x2710/
[0x4714b8] ret 0); FUN_44334c(handle, type, idword,
out@esp): 0 -> free node ret 0. Fill: [n+8]=dword
[info+4] (sar16-pack4 @0x440e41-52 via FUN_44b0b0
into node+0? pack4 words (w0..w3) — see note);
[n+0xc]=byte[info+0xe]; [n+0x10]=trunc0((word[info+8]
&0xffff)*(byte[info+0xe]&0xff)/8) magic div8;
[n+0x14]=byte[info+0xf]; [n+0x1c]=44334c result;
[n+0x18] word=0 then |=8 if byte[info+0xc]&2, |=4
if &1 (+[n+0x1a]=word[info+0x10] iff &1 else 0);
[n+0x20]=info+0x18 payload; [n+0x2c]=0x50414d42
('BMAP'). Ret node ptr.

Implemented: resource_node_fill, RESOURCE_NODE_MAGIC.
Tests: assets 203/203 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: pack4 @0x440e52 argument provenance
(node+0..7 words from info sar16 fields — modelled
fields start at +8; node+0 pack not in dict),
FUN_44334c find semantics vs blk0 entries,
info struct layout beyond used offsets, node
consumers of f10 (size/8?) and f18 flags.

## 5de. Slice 110 results (resource find FUN_44334c)

FUN_44334c(handle=eax, type=edx, idword=ebx,
ecx=[esp+0x20] out2, stack out1; ret 4)
@0x44334c-0x44353a: handle==0 or dword[handle+0x1c]
!= 0x52474d52 ('RMGR') -> delay FUN_44abe0(0x2719,
[0x471500]) ret 0. FUN_4439dc(type)==0 -> same.
Search [handle+0x10] chain {data@0,next@8}: type
dword cmp @0x4433af, id WORD cmp @0x4433b3
(cx vs word[data+4]). Match: byte[entry+0x17] &=
0xfe, word[entry+0x18]++ (refcount), FUN_44e9b8
touch; out1=[entry+0xe]+4, out2=[entry+0x12] (each
if ptr nonnull); ret entry. Miss: memset 0x1a
local @0x4433e6 -> load-from-file path UNVERIFIED.

Implemented: resource_find_44334c,
RESOURCE_HANDLE_MAGIC.
Tests: assets 204/204 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4439dc type registry, FUN_44e9b8
touch semantics, miss/load path @0x4433e6+ (file
read into node? entry creation), entry struct
fields beyond +0xe/+0x12/+0x17/+0x18, handle
struct (+0x1c magic) provenance.

## 5df. Slice 111 results (type validator FUN_4439dc)

FUN_4439dc(type=eax) @0x4439dc-0x443a47: for each LE
byte b_i (shifts 0/8/16/24): idx=(b_i+1)&0xff (inc dl/
edx/eax + and 0xff each, starting @0x4439dd); test
byte[0x45de98+idx],8 — any clear -> ret 0; all four
set -> ret 1. Sibling FUN_443a48: copies 4 type
bytes to scratch 0x471518 + NUL terminator.

Implemented: type_valid_4439dc, type_string_443a48,
TYPE_FLAG_TABLE.
Tests: assets 205/205 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: flag table 0x45de98 initialization
(which bytes get bit3 — presumably charset-derived
init), bit3 semantics, type_string buffer
consumers, other flag bits' meanings.

## 5dg. Slice 112 results (flag table 0x45de98 shipped bytes)

Table is static .data at VA 0x45de98 (fileoff 0x5c898
via DGROUP VA 0x45c000 raw 0x5aa00): 256 bytes,
distinct values {0,1,3,10,12,56,72,88,136,152};
bit3 (0x08) set exactly for indices 33..127 (95
entries, mostly value 12; idx33=10, idx32=1,
idx128=1). Census: 42 refs to 0x45de98 (validator
+ charset-ish readers @0x44429c cluster, no clear
init writer found). Consequence: type bytes valid
iff (byte+1)&0xff in 33..127, i.e. byte in 32..126
(printable incl. space, excl. DEL+).

Implemented: flag_table_from_exe, flag_bit3_present,
FLAG_TABLE_FILEOFF.
Tests: assets 206/206 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: other flag bits' meanings (values
0/1/3/10/12/56/72/88/136/152 patterns), table
writer/init search completeness (42 refs classified
only by prefix), charset generation provenance.

## 5dh. Slice 113 results (find miss/load path FUN_44334c)

Miss path @0x4433e6-0x443515: memset local 0x1a zero
(FUN_44fa50). FUN_453410([esi] handle, type, idword
word[esp+0x2c], out esp+0x24): !=0 -> ret 0. size=
[esp+0x1c]; alloc FUN_44dc6c(1,size): fail -> delay
0x2710/[0x471500] ret 0. FUN_453448 read: ret != size
-> free ret 0. Template: [t+0]=type, word[t+4]=
idword, [t+6]=handle(esi), dword[t+0xe]=buf,
[t+0x12]=size-4, word[t+0x16]=word[buf]&3 (ah
cleared), word[t+0x18]=1. Node FUN_44e3b0(handle+4,
0x1a): fail -> FUN_443718(0x26,0x1a) retry; fail ->
delay ret 0. Store [t+0xa]=node; memcpy 0x1a
template -> node data; join success exit (outs).

Implemented: find_load_decision, find_entry_template.
Tests: assets 207/207 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_453410/FUN_453448 file-io semantics
vs blk0 entries (size source [esp+0x1c] field),
FUN_443718 retry-side-effect, overlapping template
stores byte-exactness (+0xe buf vs +0x12 size-4
overlap in success out1 computation), entry struct
consumers (node data layout = template 0x1a).

## 5di. Slice 114 results (file locate/read FUN_453410/FUN_453448)

FUN_453410(handle=esi, idword=ebx&0xffff, out_size=
ecx, stack out16) @0x453410-0x453445: FUN_4535bc(
handle,type,idword) !=0 -> FUN_44ad44 cleanup, ret
that code. ==0: [handle+0x30]=[handle+0x1c]=size,
[out16]=word[handle+0x22] (stack arg [esp+8]),
byte[handle+0x38]|=8, ret 0.
FUN_453448(handle=eax, buf=esi(edx), size=ebx)
@0x453448-0x453492: byte[handle+0x38]&8==0 -> delay
FUN_44abe0(3,[0x4726fc]) ret 0. Else remaining=
[handle+0x30]; size>remaining unsigned -> size=
remaining; [handle+0x30]=remaining-size; ==0 ->
byte+0x38 &= 0xf7 (clear bit3); FUN_451bfb(1, buf,
size, [handle]) ret.

Implemented: file_locate_453410, file_read_453448.
Tests: assets 208/208 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4535bc seek (DIR-walk vs blk0
entries?), FUN_451bfb read semantics (short reads,
return counts), handle struct fields (+0x1c size,
+0x22 word, +0x30 remaining, +0x38 flags), delay
FUN_44abe0 codes (3 vs 0x2710 family).

## 5dj. Slice 115 results (file seek FUN_4535bc + contains FUN_453674)

FUN_4535bc(handle=esi, type=ecx, idword=bx) @0x4535bc-
0x453670: gate continues iff (byte[handle+0x38]&1)
and not &0x10, else delay FUN_44abe0(3,[0x4726fc]).
Search [handle+0xc] chain {data@0,next@4}: type dword
cmp, id WORD cmp. Entries are DIR-like 10B records
{type@0,id@4,offset@6}. Miss -> delay code 2 (args
type,id via FUN_453b2c). Hit: FUN_4554ac(file=[handle],
offset=[entry+6],0) seek; FUN_451bfb(buf=handle+0x18,
count=1,size=0x10,file) fread 16B entry header into
handle+0x18 (hence [handle+0x1c]=size, word[handle+
0x22]=group in FUN_453410). items==1 -> ret 0; else
byte[handle+0x38]|=0x10 latch + delay 0x2717.
Sibling FUN_453674: same gate/search, returns 1 hit /
0 miss-or-gate, no I/O. FUN_451bfb(buf,count=ebx,
size=edx,file=ecx) returns count read (imul edx*ebx).

Implemented: file_seek_4535bc, file_contains_453674.
Tests: assets 209/209 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44abe0 return magnitude on gate/miss
paths (caller 453410 discards except zero test;
44ad44 returns [0x4620dc]), FUN_4554ac seek-fail
handling (return ignored at hit path), FUN_453b2c
miss-arg role, third sibling @0x4536c0 (bit4-only
gate), [handle+0xc] list construction vs blk0 DIR
trailer parsing.

## 5dk. Slice 116 results (Watcom fread FUN_451bfb decisions)

FUN_451bfb(buf=eax, size=edx, count=ebx, file=ecx)
@0x451bfb-0x451df9: pushes buf/size; lock via
[file+0x10] call *[0x4626b8]. [file+0xc]&1==0 ->
FUN_45514d(4), byte[file+0xc]|=0x20, unlock, ret 0.
imul size*count @0x451c37; total==0 -> unlock ret 0
(divisor never reached). Else copy loop (buffered
0x1a text-EOF stop @0x451dc6 / refill FUN_4560a6 /
direct paths UNVERIFIED depth); tail xor edx,edx;
div bytes_read/size @0x451ded-451df1 -> item count.
Confirms slice 115 arg roles (edx=size, ebx=count)
and slice 114 read ret (items, size=1).

Implemented: fread_451bfb.
Tests: assets 210/210 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: buffered vs direct copy paths, refill
FUN_4560a6/FUN_45569f internals, 0x1a EOF scope
(text mode only?), lock/unlock *[0x4626b8/bc]
semantics, short-read byte accounting (modelled as
bytes_read seam).

## 5dl. Slice 117 results (open/search FUN_440bb0)

FUN_440bb0(handle=esi, param=edi=edx or 8 if 0,
flags bx@[esp+0x74], dword[esp+0x70]=1)
@0x440bb0-0x440d8a (0x78 frame): open path iff word
[0x461cc8]==0 and flags&2. Open struct zeroed 0x40
(FUN_44fa50); fields size 0x6c, 7, bufsize 0x40 or
0x840 (high flags byte &0x80 clear), sar16([handle+2])
/ sar16([handle+4]). vtable+0x18 call on [0x469090]:
fail -> delay(2,0x45cb88) then FALLTHROUGH to alloc
path (slot70 still 1). Recheck [0x461cc8]==0 else
tail. vtable+0x7c on open struct: fail -> release
vtable+8, delay(2,0x45cb94), ret 0. FUN_440b24
(handle,edi,0,0): null -> release ret 0; ok ->
byte[node+0x18]|=2, dword[node+0x28]=struct,
[esp+0x70]=0 so tail (flags&2 && word==0) rets node.
Alloc path: size=(( sar16(w2)*sar16(w4)*edi)&0xffffffff)
>>3 (imul,imul,shr3); FUN_44dc6c(1,size) fail ->
delay 0x2710 ret 0; FUN_440b24(handle,edi,buf,size)
null -> ret 0; ok -> byte[node+0x18]|=1 ret node.

Implemented: open_search_440bb0.
Tests: assets 211/211 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: vtable+0x18/+0x7c/+0x8 method identities
and arg slots (push-shifted esp offsets around
indirect calls), FUN_440b24 node construction,
[0x461cc8]/[0x461d20]/[0x469090] global roles,
open-struct field meanings beyond size/7/bufsize,
loader callers passing flags&2 (s107 chain passes
edx=0 param -> edi=8; bx provenance at call sites
unverified).

## 5dm. Slice 118 results (node builder FUN_440b24)

FUN_440b24(handle=edi, param=esi=ebx, buf=ecx,
size=ebp=edx) @0x440b24-0x440baf: esi=param or 8 if
0. Alloc FUN_44dc6c(1,0x30) 48B; fail -> delay
0x2710/[0x4714b8] ret 0. [node+0x20]=buf;
[node+0x08]=((sar16([handle+2])*sar16([handle+4])
*esi)&0xffffffff)>>3 (imul,imul,shr3 logical);
[node+0x14]=0; [node+0x0c]=esi; copy8 handle[0..7]
-> node[0..7] (FUN_44b0c8, eax=node edx=handle);
[node+0x1c]=0; word[node+0x18]=0; [node+0x2c]=
0x50414d42 ('BMAP', same magic as slice-109
FUN_440dcc node); [node+0x10]=size arg. Ret node.
Two builders feed the same 48B node struct with
different field sources (find-info vs open-handle).

Implemented: node_build_440b24.
Tests: assets 212/212 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: node consumers reconciling the two
builders' field sources, copy8 handle[0..7] field
meanings, FUN_44dc6c alloc failure modes beyond
null, param/default-8 semantics at callers.

## 5dn. Slice 119 results (find iterators FUN_4536c0/FUN_453728)

FUN_4536c0(handle=esi, type=ecx, out_id=ebx)
@0x4536c0-0x453727: gate byte[handle+0x38]&0x10 ONLY
(no bit0 test, unlike 4535bc/453674) -> delay 3.
Search [handle+0xc] chain {data@0,next@4} by type
dword: hit -> word[out]=word[entry+4],
[handle+0x34]=node ptr cursor, ret 0. Miss/empty ->
[handle+0x34]=0, delay code 2 via FUN_453b2c(type).
FUN_453728 @0x453728-0x453782 find-next: same bit4
gate; cursor=[handle+0x34]; null cursor or null
next or exhausted scan -> delay 0x2718 (cursor
unchanged); scan from cursor.next for type: hit ->
word[out]=id, [handle+0x34]=node, ret 0. Pair
enumerates all ids of a type (e.g. all 'cbmp').

Implemented: file_find_first_4536c0, file_find_next_453728.
Tests: assets 213/213 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_453b2c(type) miss-arg role and its
return (pushed as delay arg), delay return
magnitudes (gate/next ret = FUN_44abe0 result),
callers enumerating types (cursor reset protocol),
[handle+0x34] cursor sharing with other handle
functions.

## 5do. Slice 120 results (miss type-string FUN_453b2c)

FUN_453b2c(type=eax) @0x453b2c-0x453b5e: stores eax
to stack scratch [esp], copies 4 LE bytes to buffer
0x4728d0 (edx=4 dec loop @0x453b41-4e), NUL at +4
@0x453b50, returns eax=0x4728d0 plain ret. Same
shape as FUN_443a48 (slice 111, buffer 0x471518).
Callers (FUN_4535bc miss pushes idword, FUN_4536c0
miss pushes 0) pass a stack arg the callee IGNORES
(callers clean 0x10 total incl. delay args). Result
ptr pushed as extra FUN_44abe0 code-2 arg (delay
formatter prints the type string).

Implemented: miss_type_string_453b2c, MISS_TYPE_BUFFER.
Tests: assets 214/214 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44abe0 delay formatter (code 2
printf-style with %s?), scratch buffer sharing with
other 0x4728d0 writers, neighbour FUN_453b60
wrapper (add eax,4; call 0x44e9a8; setne ret).

## 5dp. Slice 121 results (reclaim walker FUN_443718)

FUN_443718(target=eax) @0x443718-0x4437b9: ecx=
target, ebx=sum=0. target==0 -> path @0x443795:
walk [0x47150c] list (next@4) calling FUN_4437bc
(handle, edx=0), sum all frees, flag untouched.
target!=0: word[0x461dd8] toggle (sete of old==0,
store back): newflag=1 -> list [0x47150c] next@4;
newflag=0 -> list [0x471510] next@8. Each step
BEFORE the call: unsigned cmp target,sum (jbe
@0x443763/@0x44378c): sum>target stops, else
edx=target, call, sum+=eax ret. Empty list -> 0.
Caller in find-miss (slice 113): FUN_443718(0x26,
0x1a-as-edx) then ONE retry of node alloc — note
edx=0x1a is SAVED/restored around the call here
(push edx @0x44371a) so caller's edx survives;
only eax=target matters. Per-entry helper
FUN_4437bc starts with same 'RMGR' magic gate as
find ([handle+0x1c]==0x52474d52 else ret 0).

Implemented: retry_reclaim_443718.
Tests: assets 215/215 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4437bc eviction internals (what it
frees/returns per entry with edx=target vs 0),
[0x47150c]/[0x471510] list identities (two RMGR
pools?), toggle flag [0x461dd8] other readers,
negative/overflow free amounts (loop assumes
unsigned compares on wrapped sums — modelled).

## 5dq. Slice 122 results (eviction helper FUN_4437bc)

FUN_4437bc(handle=ebp, target=esi=edx)
@0x4437bc-0x4438ec: gate handle!=0 and
dword[handle+0x1c]==0x52474d52 ('RMGR', same as
find) else ret 0. Entries over [handle+0xc] chain
{data@0,next@4}; evictable iff byte[entry+0x17]&1;
evict = free [entry+0xe] via FUN_44dc8c + unlink
via FUN_44e5a4(handle+4, [entry+0xa]); gain =
([entry+0x12]+4)&0xffffffff.
- target==0: evict ALL flagged, ret sum gains.
- target!=0: scan (sum stays 0, cap check always
passes): flagged with size>=target (cmp esi,edi;
ja skip when target>size @0x443844); smallest
such size wins, ties keep first (jae @0x44384f).
One eviction, ret gain. (R1 falsifier caught an
inverted <= here; fixed + delta-verified.)
- No candidate: fallback sweep @0x4438d4 with
cap=target*8 (lea 0(,%esi,8)): BEFORE each entry
while sum<cap unsigned (jb @0x4438de) evict
flagged in order; ret sum.

Implemented: evict_4437bc.
Tests: assets 216/216 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44dc8c free / FUN_44e5a4 unlink
side effects on [handle+0xc] chain while walking
(next saved before calls in entry-local ecx —
modelled snapshot list), [entry+0xa] node backptr
role, [entry+0x12] size vs [entry+0xe] buffer
identity (gain size+4 = buffer+header?), flag
bit0 setter (find clears &0xfe on hit @0x4433cf,
slice 110 — evictable = newly loaded entries).

## 5dr. Slice 123 results (Watcom fseek FUN_4554ac)

FUN_4554ac(file=ecx, offset=esi, whence=ebx)
@0x4554ac-0x45559f: lock *[0x4626b8]([file+0x10]).
flags_c=byte[file+0xc]. flags&6!=0 path: flags_d
byte[file+0xd]&0x10 set (wide) -> FUN_455c0c:
ret==0 -> clear flags&0x14 (@0x4554fd andb 0xeb),
FUN_455d47 lseek(raw offset); ret!=0 -> -1 always
(whence!=0 @0x4554d7; whence==0&&offset>=0 jge;
whence==0&&offset<0 errno9 via FUN_45514d(9)).
Narrow: whence==1 -> offset-=[file+4] (@0x4554ee),
buffer reset ([file]=[file+8], [file+4]=0), clear
0x14, lseek. flags&6==0 path @0x455526 unsigned
whence dispatch: 0 SEEK_SET (FUN_458ff4 pos +
FUN_45546a in-buffer seam; miss -> lseek raw),
1 SEEK_CUR (FUN_45546a seam; miss -> lseek
offset-[file+4]), 2 SEEK_END (clear flag 0x10,
buffer reset, lseek raw), >2 -> errno9 ret -1.
FUN_455d47 ret -1 -> fail path; unlock
*[0x4626bc]; ret 0/-1. Sole in-game caller
FUN_4535bc (slice 115) passes whence=0, ignores ret.

Implemented: fseek_4554ac.
Tests: assets 217/217 (1 new), viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_45546a in-buffer seek internals
(SEEK_SET edi computation offset-(pos-buffered)
@0x455553-568), FUN_455d47 OS lseek wrapper,
FUN_455c0c wide-char flush, FUN_458ff4 position
query, lock/unlock *[0x4626b8/bc] semantics,
buffer-reset side effects ([file]/[file+4]/[file+8])
beyond offset adjustment.

## 5ds. Slice 124 results (sgpl tail census payload[124:])

Census over all 713 shipped sgpl (20 saves, payload
254B): u16@124 = patr template id — perfect joint
with job string (5 Cocoon,6 Grub,7 Warrior,8
Thinker,9 Hunter,11 Queen,20/21 Trooper,22
Physicist,24 Technician,25 Medical Officer,26
Commander,27 Janitor/Mechanic/Cook,28 Barman,33
Biologist,34 Cleaner Robot,35 Service Robot,36 Spy
Camera; cf. patr fields[0] exception slice on
27). Bytes 178-181 = 'RM##' room code (all 713).
w130 in {0,1,2,3}; w136 in {0,15,30,60,90}; w138 in
{0,23,24}; w140 in {0,50,90,95}; w154 multiples of
1000 (1000..19000,21000); w142-152 six u16s 0 or
100..117 with offset parity (even values at even
offsets); w164 flag==1 iff w166-171 block nonzero
(50/713, corpus-perfect); w186/w222 in {0,1}; w192
in {0,256,257}; rare w212-220 block (<=3/713);
bytes 196-211 all zero. w128 in {0,8} (20/713).
Meanings of most fields UNVERIFIED (no binary
reader traced yet for tail offsets).

Implemented: parse_sgpl_tail.
Tests: assets 218/218 (1 new corpus test), viewer
6/6, blk0 17/17.
UNVERIFIED: binary readers/writers of tail fields
(save writer FUN_43e3e8 sgpl section + load path),
w126/127 byte split, w132/w134 packing, w154
energy semantics, w164 conditional block meaning,
w180-185 post-room fields, rare-block triggers.

## 5dt. Slice 125 results (engine skeleton: save load + tick)

New tools/engine.py: load_save(path) parses a shipped
save BLK0 archive (blk0.parse_file) into Level{source,
entities, counts, tick_count}; each sgpl -> Entity
{name, job, template=parse_sgpl_tail w124, room=
room178, grid_x/y, health, behaviours=[]}.
tick(level) increments tick_count and actuates
assets.mind_best_actuation (slice 42 signed-max,
first-wins-ties) per entity, returning (name,best)
pairs. Demo main loads first of 20 saves (SAVE9999:
23 sgpl, 11 sgwp, 9 sgpo, 57 sgex, 44 sgrm, 14
sggl, 14 sgmd) and ticks x3. Host check: SDL3
lib+headers present, gcc present, no pygame/sdl2
python modules (native front-end later; tkinter
viewer interim). Saves carry NO map entries
(mapd/room from level archive at scenario load).

Implemented: tools/engine.py (load_save, tick,
Entity, Level), tools/test_engine.py (1 test).
Tests: engine 1/1, assets 218/218, viewer 6/6,
blk0 17/17.
UNVERIFIED: behaviour list population from save
(sgmd slots -> Entity.behaviours wiring next),
order-queue simulation in tick, level/scene map
loading for play (non-save archives), rendering
path choice (SDL3 native vs tkinter), main loop
timing (50/60/70ms sprite ticks vs game tick).

## 5du. Slice 126 results (sgmd behaviours wired into engine)

Join key probe: sgmd alien_id (char[4]) matches sgpl
tag (p[32:36]) — 14/14 in SAVE9999 (sample ids A011,
A00>, A01@ vs sgpl tags; name/tag2 joins 0/14).
engine.load_save now collects sgmd first:
minds[alien_id] = [(slot.name, slot.timer) for
non-empty slots via assets.parse_sgmd] (empty =
all-NUL name '\x00\x00\x00\x00' — truthy string, must
strip NULs; R1 falsifier defect, fixed + delta);
Entity
gains tag field; behaviours=minds.get(tag, []).
First tick on SAVE9999: 14 actuations over shipped
timers (wand x9 with timers 88..120, hunt 220 on
Queen A011, null@80 x4; slot0=='null' is
SAVE9999-scoped — corpus-wide null sits at slot 0
in only 165/372 sgmd, usually slot 12) — signed-max dispatch
(slice 42) over real save data. Colonists (CO##)
have no sgmd -> empty behaviours.

Implemented: engine Entity.tag + sgmd join in
load_save; test_engine updated (14 with behaviours,
slot0 ('null',80), exact first-tick counter).
Tests: engine 1/1, assets 218/218, viewer 6/6,
blk0 17/17.
UNVERIFIED: sgmd orphans across corpus (ids with
no sgpl tag — counted but unattached), slot target/
ref fields (-> behaviour payload wiring next),
duplicate tags (two sgpl sharing a tag would share
behaviours list object today), FUN_43e3e8 writer
provenance of the join (binary load path untraced).

## 5dv. Slice 127 results (behaviour slot payloads in engine)

Corpus census (3994 non-empty slots): names led by
null(372)/atck(370)/heal(350)/weap(350)/grow/wand/
buld(343)/hunt(258). target refs: '' x372 (null
slots) else own-tag/AS## asset tags (106 distinct);
ref2 mostly '' (3761) else CO##/RM## (156) plus
EX##/WE##/P9##/A###/ASS#/AT00 (77); ref3 '' x3976
else CO##; f16 = 0 x3968, rare packed values
(hunt-like slots); byte26 in 0..10; slot rest bytes
27-29 mostly zero. Engine behaviours now carry
full records (name,timer,target,ref2,f16,ref3,
byte26); tick projects (name,timer) into
mind_best_actuation. SAVE9999 Queen A011 hunt =
('hunt',220,'A011','CO03',942820690,'CO03',0) —
test-pinned. First-tick counter unchanged
(wand9/null4/hunt1).

Implemented: engine slot-record tuples + tick
projection; test pins Queen hunt payload.
Tests: engine 1/1, assets 218/218, viewer 6/6,
blk0 17/17.
UNVERIFIED: slot target/ref semantics per
behaviour (binary payload layouts from slices
23-47 map fields inside the 28B node payload —
slot rest[12:] mapping to runtime payload),
f16 packed-value meaning (942820690 on hunt:
coords?), byte26 enum (atck Queen =6), AS## target
tag family, behaviour fn_a execution in tick
(next: order queue + actuators).

## 5dw. Slice 128 results (engine order queue wiring)

engine.Entity gains orders list
[(order,param_b,param_c,point|None)]. issue_order
wraps assets.order_issue (FUN_40bcb4, slice 48):
dedup vs head (unless flags&2) leaves queue
untouched; clear unless flags&1 (applied even on
alloc failure); append on ret 1; wake iff
count_after_insert==1 or flags&4. count_after is
computed post-clear ((0 if cleared else len)+1)
matching the binary's insert-then-count sense.
process_orders reports head dispatch
(name, order, assets.order_handler) per queued
entity (order 9 -> 0x40C257, order 4 -> default
0x40C608). Per-order init/execute phase machines
(gates modelled in assets slices 50-74) are NOT
simulated in tick yet.

Implemented: engine.issue_order, process_orders,
Entity.orders.
Tests: engine 2/2 (new test_orders), assets
218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: consumer drain/phase simulation in
tick (word4/word6 node phases), point_equal via
FUN_40f7ec when points are (x,y) tuples vs raw
point structs, alloc-failure modelling seam
(always-ok in real play?), click-issuer wiring
(slice 73 colonist_click_order -> issue_order),
party-move sequence wiring (slices 76-77).

## 5dx. Slice 129 results (engine click issuance)

engine.click_issue(ent, mode, ...) wraps
assets.colonist_click_order (FUN_416eb0 decisions,
slice 73): None -> queue untouched, returns None.
Else issue_order with flags=4 (binary always;
clears queue + wakes) and param_b = target120
([unit+0x120]) for modes 1/3, 0 for mode 2.
param_c=0 / point=None verified at all four
FUN_40bcb4 call sites (ecx=0, push $0 arg1 then
push $4 arg2; mode2 xor ebx) — slice-129
falsifier objdump-checked (decisions verified
in slice 73; test pins strengthened at delta).
Tests pin: mode2 eligible -> (9,0,0,None) queued;
mode2 w74!=0 -> None; mode1 d6==0 -> order2
pb=target; mode1 dist49 -> order3; mode3 chain
-> order3; mode0 -> None.

Implemented: engine.click_issue.
Tests: engine 3/3 (new test_click_issue), assets
218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_416eb0 -> FUN_40bcb4 register
marshalling per mode (ecx/arg1 point sources,
mode2 ebx source), UI pick chain feeding mode/
target120 (FUN_427af0 slices 78-79 helpers exist),
party-wide issuance (FUN_429cf4 slice 76 points).

## 5dy. Slice 130 results (engine order phase advance)

Entity gains parallel phases list [word4,word6] per
order node (kept in sync by issue_order: cleared
resets, append pushes [0,0], dedup untouched) plus
unit98/unit9c word fields. advance_orders(level):
per queued entity, head node gates via
assets.order_phase_gates (slice 49 pattern) —
init iff word4==0: ORDER_INIT_WORDS stores for
orders 1(0,0)/2(1,0)/3(0,1) applied to unit98/9c,
word4=1 tail; execute iff word6==0: reports
ORDER_EXECUTE_CALLEES.get(order) (None for inline
orders 7/0c etc.). Completion (word6 set / node
pop) NOT simulated — per-order executors
(slices 50-74 gates modelled in assets) wire in
later slices.

Implemented: engine.advance_orders, Entity.phases/
unit98/unit9c, issue_order phase upkeep.
Tests: engine 4/4 (new test_order_phases), assets
218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: prelim FUN_40c878/FUN_40e4d4 queue-op
on init path (word4==0 gate shared), executor
completion/pop semantics per order, multi-node
drain order (only head advances per call —
binary consumer loops while word6!=0 heads),
init-word stores for orders other than 1/2/3
(handlers store unit+0x98/9c only there per
slice-49 census; others may store elsewhere).

## 5dz. Slice 131 results (engine order drain)

advance_orders now drains completed heads first
(FUN_40bf70 consumer head loop): while head
word6!=0, pop order+phase, emit ('pop',name,
order); then init/execute the new head in the
same call. word6 setting by per-order executors
still NOT simulated (white-box phase seam in
tests: ent.phases[0]=[1,1]). Queue empties cleanly
when the last head completes.

Implemented: drain loop in engine.advance_orders.
Tests: engine 5/5 (new test_order_drain), assets
218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: executor completion predicates wiring
(per-order done conditions modelled in assets
slices 50-74, e.g. order6_execute_done), consumer
re-entry/timer arming (FUN_40df4c 500/2000ms),
prelim queue-op FUN_40e4d4 on init path, popped
node release FUN_42f030 side effects.

## 5ea. Slice 132 results (engine order-6/14 completion)

advance_orders loop restructured: drain ->
init/execute head -> if execute completed, loop
(drain pops it same call, next head proceeds).
Orders 6 and 0x14 (shared FUN_40c904 callee)
complete via assets.order6_execute_done(template
as kind, move_step_ax, step_ax): kind==5 Cocoon
immediate; FUN_40db98 seam==0 done; FUN_40e098
seam!=0 done; else stays queued ([1,0] phases,
re-executes next advance). Entity gains
move_step_ax/step_ax seam fields (default 0).
sgpl w124 template ids coincide with kind enum
for aliens (5 Cocoon..11 Queen); colonist
templates >=20 never hit kind==5. Other orders'
completion still unsimulated (word6 set only by
6/14 here).

Implemented: completion branch in advance_orders,
Entity.move_step_ax/step_ax.
Tests: engine 6/6 (new test_order6_completion),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: kind-vs-template conflation for
colonists in order6 check (binary compares unit
kind word, engine passes sgpl template — equal
for aliens, unproven for colonist kinds),
FUN_40db98/FUN_40e098 seam values in real play
(movement step simulation slices 74), one-execute-
per-advance for non-completing orders vs binary
consumer loop/timer re-arm, order14 done-share
beyond callee (slice 66 modelled FUN_414e0c(10)
post-step tail).

## 5eb. Slice 133 results (engine party move)

engine.party_move(ent) issues
assets.party_move_sequence (FUN_429cf4, slice 76:
order 6 to unit [0x4661b8] at points (0x58,0x21),
(0x5a,0x1c), (0x59,0x1b), flags=1 append) to the
given entity, param_b = [0x4661c0] room-id global
(single writer @0x42959a FUN_410f40('RM37',0x49);
slice-133 census 26 refs) supplied by caller,
default 0; 10000ms timer (FUN_443c5c cb 0x429da8
-> [0x4661a0]) registered into Level.timers
(firing unsimulated). Cocoon-template
entity drains all three in one advance (pop x3 via
slice-132 completion loop).

Implemented: engine.party_move, PARTY_MOVE_TIMER_MS.
Tests: engine 7/7 (new test_party_move), assets
218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: [0x4661c0] param_b source/meaning,
10000ms timer callback 0x429da8 behaviour,
target-unit selection (binary fixed global
[0x4661b8] = 5th spawn; engine takes ent param),
party spawner wiring (slice 77 PARTY_SPAWNS ->
entities with preamble points).

## 5ec. Slice 134 results (engine party spawner)

engine.spawn_party wraps assets.party_spawner_
sequence (FUN_429540, slice 77): abort iff
!space_found||party_found. Else creates 5
entities named John/Penelope/Vincent/Darla/Wayne
(C-strings verified in Ei.exe DGROUP at
template_va+10, fileoffs 0x5f4be..0x5f5de),
issues each spawn's order-6 points (flags=1,
param_b=[0x4661c0] caller-supplied), registers
3000ms timer (cb 0x429850) into Level.timers.
Spawn grid seeded from first order target;
template/job/tag/health untraced (0/""/""/0);
preamble points (FUN_41d874) not queued (binary
sets a point, issues no order there).

Implemented: engine.spawn_party, PARTY_NAMES.
Tests: engine 8/8 (new test_spawn_party), assets
218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_41451c spawn construction
(template ids/stats/names assignment beyond the
+10 strings), FUN_4165c0 placement (edx=1,
ebx=y per spawn; spawn4 y not reloaded),
FUN_410f40('RM37') room resolution for param_b,
FUN_4163f4(unit5,8) tail call, timer firing.

## 5ed. Slice 135 results (engine level loading)

Archive census: Map*.res (6) carry mapd x2 + rooms/
doors/exits, NO lply/scen; Scen*.res (41) carry
scen x1 + lply spawns (18..133), NO mapd. Level
loader handles both kinds in one pass.
engine.load_level: mapd -> title/grid_w/grid_h
(Map1 'The greenhouse' 172x184), room entries ->
room_ids (38 in Map1), lply -> entities (template=
f46 patr id, mind_template=word@68 raw, grid,
room, name, tag; behaviours empty, health 0).
Level gains title/grid_w/grid_h/room_ids (defaults
keep load_save unaffected). Map+scen pairing
(which Scen goes with which Map) untraced —
loader is archive-generic.

Implemented: engine.load_level, Level map fields,
Entity.mind_template.
Tests: engine 9/9 (new test_load_level), assets
218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: map<->scen pairing/selection logic,
mind-template roster assignment (patr f0 via
assets.mind_template_for + mind template slots),
lply->Entity health/stats from patr templates,
door/exit/elev/roof runtime wiring, 2x mapd
entries per Map archive (which wins when both
present — loader keeps LAST parsed here).

## 5ee. Slice 136 results (mind-template rosters for spawns)

Stdres.res holds patr x21 (blk0 ids = lply.f46 seek
ids 5..36 range) + mind x13 (ids 1..13; template 2
slots == ['null']). engine.load_templates builds
both tables via assets.parse_patr/parse_mind.
assign_rosters: per entity, patr.f0==1 ->
assets.mind_template_for(f0, word@68) selects
mind template (ctor @0x4141e4), else template 2;
roster slots -> behaviour records with timer seam
('null'->80 shipped invariant, others 0 —
per-behaviour init timers from slices 23-47 NOT
wired). Scen00: all 27 spawns rostered (all
colonist templates f0==0 -> null-only rosters);
unknown-template entities would keep [].

Implemented: engine.load_templates, assign_rosters.
Tests: engine 10/10 (new test_assign_rosters),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: per-behaviour init timer computation
in roster records (grow clamp/rand, hunt 15,
weap pins... modelled formulas in assets),
alien-template roster example pin (Scen00 has no
f0==1 spawns in first-slice test; falsifier may
probe another Scen), payload field defaults in
roster records (target/refs empty), duplicate
patr seek-id collisions (fields[0]==27 shared by
3 templates vs blk0 entry ids — engine keys by
blk0 id, viewer seek uses same).

## 5ef. Slice 137 results (per-behaviour init timers)

engine.init_timer(name, rand_raw, grow_field24=0):
null->80; grow->assets.grow_initial_timer(f24,
rand%30) clamp79; wand->rand%40; buld->rand%60;
expl->rand%20; lock->rand%20; suck->rand%60 (all
via modelled helpers slices 23-47); other nine
behaviours -> 0 (init timers UNVERIFIED seams).
assign_rosters gains rand_fn (default deterministic
0) + grow_field24 seams; roster records now carry
init timers. Scen03 warrior grow with rand=39,
f24=10 -> timer 79 test-pinned.

Implemented: engine.init_timer, assign_rosters
rand plumbing.
Tests: engine 11/11 (new test_init_timers),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: grow field24 source (payload+0x18?
per-entity grow stage field), RNG sequencing
(single rand_fn stream vs per-call engine rand),
hunt/atck/heal/grab/ambu/weap/lure/nest/spin init
node-timers (helpers exist for fn_b steps, init
values untraced), payload-field defaults in
roster records beyond timer.

## 5eg. Slice 138 results (engine fn_b timer runners)

engine.run_fn_b applies modelled fn_b steps per
behaviour node before actuation (dispatch walkers
slice 42): grow (assets.grow_progress_step with
payload_state progress/stage/field24 seams, rand%10
seam), wand (wand_fn_b_step countdown state),
buld (buld_fn_b_step with pop/limit payload seams
defaulting pop3c=0 limits=+inf), expl
(expl_fn_b_step kind increments). Record timers
updated in place; Entity.payload_state holds
per-behaviour state. tick(run_behaviours=True)
runs fn_b first; default False preserves slice-126
pins. SAVE9999 with runners: counter unchanged
{wand9,null4,hunt1} (wand +8s visible, no winner
crossings); Queen wand 40->48.

Implemented: engine.run_fn_b, Entity.payload_state,
tick(run_behaviours, rand_fn).
Tests: engine 12/12 (new test_fn_b_steps), assets
218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: remaining fn_b behaviours (hunt
countdown/adopt, atck, heal timer seams, grab
stage machine, ambu phase, lock range, suck
drains, lure, weap arming — helpers modelled,
world seams needed), payload_state field
provenance (grow field24/progress storage in
runtime payload vs save slot rest), pop/limit
seam defaults for buld, fn_b runner cadence
(per-tick vs timer-gated walker FUN_438050/84
global lists), fn_a bodies beyond actuation
selection (orders issued by fn_a helpers).

## 5eh. Slice 139 results (engine heal/lock fn_b runners)

run_fn_b gains heal (assets.heal_fn_b_timer with
payload seams alive=True/found=False/dist=999
defaults: not-found -> timer 0, found dist<36 ->
260, found far -> 200, dead owner -> unchanged
(None)) and lock (assets.lock_fn_b_step with
in_range=0/target=0 defaults -> timer 0; in-range
+target: timer0 -> rand%20, <160 -> +2). SAVE9999
integration counter with runners on unchanged
{wand9,null4,hunt1} (heal/lock defaults only zero
already-losing timers).

Implemented: heal/lock branches in run_fn_b.
Tests: engine 13/13 (new test_fn_b_heal_lock),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: heal target scan/dist seams (world
state), lock range/target seams (FUN_416cd4/
411014 wiring), remaining fn_b behaviours (hunt
countdown + adopt/retarget, atck wait/range, grab
stage machine, ambu global phase, suck energy
drains, lure energy/dist, weap arming counter,
nest/spin queen-gated tables).

## 5ei. Slice 140 results (engine hunt countdown runner)

run_fn_b gains hunt: payload_state hunt
{countdown,target} advanced via
assets.hunt_countdown_step (slice 28): countdown
0 -> reload 15; >0 decrement, hitting 0 clears
target seam; Hunter kind 9 skips block entirely.
Node timer untouched by this block (saved hunt
timers up to 220 come from later fn_b parts —
search/adopt wiring future slice). Kind source =
sgpl template (9 Hunter matches).

Implemented: hunt branch in run_fn_b.
Tests: engine 14/14 (new test_fn_b_hunt), assets
218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: hunt fn_b search/adopt/retarget
rest (FUN_435bc0 search callback, candidate
seams), hunt node-timer setting within fn_b,
fn_a actuation order-0x12 issuance in tick,
remaining fn_b behaviours (atck/grab/ambu/suck/
lure/weap/nest/spin).

## 5ej. Slice 141 results (engine suck fn_b runner)

run_fn_b gains suck via assets.suck_fn_b_step
(payload seams state_nonzero/cur44/energy/
payload4/check4370b0/found, rand%20+%60 both
drawn per node — binary draws per-branch,
seam simplification documented): kind5 pin 0,
state branch rand20, cur44<=0 unchanged,
energy branch rand60, drain branch cur44-1 +
timer<145 +1 + payload4 adopt-found. cur44/
payload4 written back to payload_state. Defaults
(cur44=0) leave shipped suck timers untouched.

Implemented: suck branch in run_fn_b.
Tests: engine 15/15 (new test_fn_b_suck), assets
218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: suck side effects FUN_414dfc energy
adjustments (energy-1 / set-60 branches),
FUN_416a58/FUN_414e04/FUN_4370b0 world seams,
fn_a suck_actuation order-0x10 issuance + timer
-60 reset in tick, remaining fn_b behaviours
(atck/grab/ambu/lure/weap/nest/spin).

## 5ek. Slice 142 results (engine atck fn_b tail runner)

run_fn_b gains atck tail via
assets.atck_effective_range (kind5->0, kind6
dist<12?range:20, else range; default dist=999,
range_param=210 payload seams) +
assets.atck_timer_add (timer=wait+eff, wait-=1
if >0) with wait written back to payload_state.
fn_b head gates UNWIRED (documented). SAVE9999
integration counter with runners on changes to
{atck:12,hunt:1,null:1} (210-range timers beat
wand; Queen hunt 220 still wins hers) — test pin
updated with rationale.

Implemented: atck branch in run_fn_b.
Tests: engine 16/16 (new test_fn_b_atck), assets
218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: atck fn_b head (busy/state gates,
candidate search FUN_416cfc seams), wait/dist
payload provenance (runtime payload fields vs
save slot rest), fn_a actuation (order 0x12 +
attack/seek gates modelled in assets, not
issued in tick), remaining fn_b behaviours
(grab/ambu/lure/weap/nest/spin).

## 5el. Slice 143 results (engine lure fn_b runner)

run_fn_b gains lure via assets.lure_fn_b_outcome
(payload seams busy/check416510/dist/energy/
check417dd0/flag8; rand%8 tail recharge):
kind5 pin0, busy None-unchanged, check416510==0
->0, dist<100 ->0, far+energy -> (0, flag0,
energy-1), far no-energy charged branches ->
170/flag1, tail -> energy=rand%8+2 timer0.
flag8/energy written back to payload_state
(energy = owner+0x206 seam). Lure is the
rarest slot behaviour corpus-wide (2 slots).

Implemented: lure branch in run_fn_b.
Tests: engine 17/17 (new test_fn_b_lure), assets
218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: lure world seams (FUN_416510/
FUN_417dd0 checks, FUN_40f850 dist, FUN_414e14/
414e0c energy owner field), fn_a lure_actuation
order-0x14 issuance in tick, remaining fn_b
behaviours (grab/ambu/weap/nest/spin).

## 5em. Slice 144 results (engine weap fn_b runner)

run_fn_b gains weap via assets.weap_fn_b_step
(payload seams in_range/counter/current/owner_eq/
found/val/best/sqdist; defaults counter0/current0/
owner_eq True/found0/sqdist999): out-of-range
untouched; counter<8 increments (timer kept);
armed pins timer 250 (foreign current) / 0 (no
found or not-better) / 190 (+70 if sqdist<36) with
payload4=found on the adopt branch. counter/
payload4 written back.

Implemented: weap branch in run_fn_b.
Tests: engine 18/18 (new test_fn_b_weap), assets
218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: weap search seams (FUN_416734 current,
FUN_41cca8 owner check, FUN_41f1e4 value vs best
[0x466f34], callback 0x436c74 sqdist<=900 search),
fn_a weap_actuation orders 7/5 in tick, remaining
fn_b behaviours (grab/ambu/nest/spin).

## 5en. Slice 145 results (engine ambu fn_b runner)

run_fn_b gains ambu via assets.ambu_fn_b_step
(payload seams global_phase/payload_phase/flag10/
helper436334, rand%20): kind5/11 pin 0 (phase
untouched), kind6 +1 / kinds7-9 +2 under 165,
phase sync (global!=payload: global0+timer>=165
-> rand20 + flag10:=0; payload:=global), pin165
when flag10+helper. Defaults all-zero phases:
plain increments only.

Implemented: ambu branch in run_fn_b.
Tests: engine 19/19 (new test_fn_b_ambu), assets
218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: global phase toggle callback
0x436144 timing (30000/5000ms periods from
slice 37), FUN_436334 helper seams (busy/phase/
list), fn_a ambu_actuation_head + order issuance,
remaining fn_b behaviours (grab/nest/spin).

## 5eo. Slice 146 results (engine grab fn_b runner)

run_fn_b gains grab head routing via
assets.grab_fn_b_head (kind5/out-of-range ->
timer0; state!=0 occupied; else scan): occupied
applies assets.grab_clearing_path AND-chain
(timer0 iff all four seams nonzero else 180);
scan stores assets.grab_stage_pick (stage 3 iff
cur40<cur3c seam and rand%4!=0 else 2), timer
untouched. Route/stage recorded in payload_state.
Defaults (in_range=0) zero the timer.

Implemented: grab branch in run_fn_b.
Tests: engine 20/20 (new test_fn_b_grab), assets
218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: grab scan-path rest (candidate search
@0x436565+, stage machine timers), fn_a grab
actuation (orders 0x11/8/6/0x12 + stage resets,
helpers modelled slice 45), world seams
(FUN_416cd4 range, FUN_416a58 state, clearing
checks), remaining fn_b behaviours nest/spin
(queen-gated table entries only).

## 5ep. Slice 147 results (queen-gated nest/spin)

Dispatcher table (assets.MIND_BEHAVIOURS): spin
(6B) and nest (8B) are queen_only — registered
only when word[obj+0xcc]==11 (FUN_416d0c).
assign_rosters now skips queen-only slots for
non-queen templates (kind source = entity
template, sgpl w124/lply f46; 11=Queen) and
unknown-name slots (dispatcher cascade
fall-through @0x4376f7 pop/ret registers
nothing — falsifier gap closed by probe).
run_fn_b nest/spin branches are stubs: record
queen gate in payload_state, timer unchanged —
fn_b bodies were table-only in slice-41
analysis (never probed; registrar default stub
FUN_437ec0 suspected, UNVERIFIED). All 16
behaviours now have runner branches.

Implemented: roster queen filter + nest/spin
stub branches.
Tests: engine 21/21 (new test_queen_gated),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: nest/spin fn_b+fn_a bodies (probe
FUN_437610 spin/nest leaves), kind==template
conflation at gate (binary reads obj+0xcc kind
word; engine uses template id — equal for
shipped aliens per census), fn_a actuations
in tick for all behaviours.

## 5eq. Slice 148 results (engine fn_a actuation orders)

tick now issues orders for actuated heal/lure/
suck via modelled fn_a heads: heal_actuation
(busy seam -> order 0x13, param_c=1), lure_
actuation (busy seam, rand%4+1 -> order 0x14,
param_c=ecx), suck_actuation (busy seam,
payload4 seam -> order 0x10 + timer:=-60 reset
either way when not busy). Flags modelled 1
(append) UNVERIFIED per-fn; param_b modelled 0
(heal/lure binary ebx sources untraced here).
Other behaviours' fn_a not yet issuing (heads
modelled in assets for hunt/atck/grab/ambu/
weap — wiring next slices).

Implemented: engine._actuate wired into tick.
Tests: engine 22/22 (new test_actuation_orders),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: per-fn FUN_40bcb4 flags/ebx
marshalling, heal target (=payload+4) param_b,
lure ebx=[owner+0x1fa]/stack owner+0x1fe,
suck payload4 search FUN_425f00 seam, fn_a
wiring for remaining behaviours.

## 5er. Slice 149 results (engine hunt actuation)

_actuate gains hunt via assets.hunt_actuation
(payload seams state416a58/busy/retargeted/
changed): state!=0 pre-issues order 0x12 then
order 1; busy+unchanged+not-retargeted suppresses
order 1; changed forces order 1. param_b modelled
0 (order-1 ebx target source untraced here),
flags=1 append as slice 148. fn_a head
adopt/retarget (hunt_adopt_target/hunt_retarget
helpers) not yet wired into tick.

Implemented: hunt branch in _actuate.
Tests: engine 23/23 (new test_actuation_hunt),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: hunt fn_a head seams (FUN_41672c
changed flag, candidate search, dist compares),
order-1 param_b target marshalling, remaining
fn_a wiring (atck/grab/ambu/weap/wand/grow/
buld/expl/lock heads modelled in assets).

## 5es. Slice 150 results (engine atck actuation head)

_actuate gains atck via assets.atck_actuation_head
(payload seams busy40f2c0/state416a58/wait shared
with fn_b runner state): busy -> no orders, wait
kept; wait==0 arms to 10; state!=0 -> order 0x12.
Attack/seek body (atck_attack_gate, attack pulse
dist<9, atck_seek_step counter) NOT wired yet —
head only, documented.

Implemented: atck branch in _actuate.
Tests: engine 24/24 (new test_actuation_atck),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: atck fn_a body seams (range_now/
last_range/counter payload fields, candidate
search FUN_416cfc, arm callback 0x435ba0),
remaining fn_a wiring (grab/ambu/weap/wand/
grow/buld/expl/lock heads + bodies).

## 5et. Slice 151 results (engine atck attack/seek body)

_actuate atck continues when head flag set
(state path): assets.atck_attack_gate
(range_now/last_range/counter payload seams) ->
attack: assets.atck_attack_orders (pulse seam
dist<9 recorded, order 6 issued) — seek:
assets.atck_seek_step (candidate/armed seams,
counter written back, order 1 on found). Busy
head (flag 0) skips body entirely. Slice-150
head pins unchanged.

Implemented: atck body in _actuate.
Tests: engine 25/25 (new test_actuation_atck_body),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: range_now/last_range/counter payload
provenance (runtime payload fields; dist seam
shared with fn_b), pulse FUN_41cef4 effect,
seek arm-callback 0x435ba0 reachability,
remaining fn_a wiring (grab/ambu/weap/wand/
grow/buld/expl/lock).

## 5eu. Slice 152 results (engine weap actuation)

_actuate gains weap via assets.weap_actuation
(payload seams current/owner_eq/edi/busy40f2c0/
counter shared with fn_b runner): Path B
(foreign current) -> order 7 (param_b=edi) + order
7 (param_b=0), timer:=0, counter untouched;
Path A busy -> nothing; else counter:=0 (reset
flag), order 7 if current, order 5 with
param_c=stack_arg (1 if current else 0), timer:=0.
Path-B first-order param_b=edi modelled from
helper docstring (edi-target) — also keeps the
two order-7s from dedup-collapsing in queue.

Implemented: weap branch in _actuate.
Tests: engine 26/26 (new test_actuation_weap),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_416a38 clear side effect (path B),
FUN_414df4('weap') reset semantics, order-5
ebx=payload+4 / order-7 ebx marshalling beyond
edi-first modelling, remaining fn_a wiring
(grab/ambu/wand/grow/buld/expl/lock bodies).

## 5ev. Slice 153 results (engine ambu actuation)

_actuate gains ambu: head route via
assets.ambu_actuation_head (kind5/busy/helper0/
empty-list -> ret; else pick) with payload seams,
body via assets.ambu_fn_a_body (pick+found ->
order 6; timer unconditionally rand%20 re-armed
on actuation), timer written to ambu record.
Remaining fn_a wiring: grab/wand/grow/buld/expl/
lock heads+bodies (helpers modelled).

Implemented: ambu branch in _actuate.
Tests: engine 27/27 (new test_actuation_ambu),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: ambu pick seams (FUN_410218 point,
FUN_44e37c rand%count element pick, built-list
count via callback 0x436394), global phase
toggle timing feeding helper436334, order-6
point marshalling (point=pick result).

## 5ew. Slice 154 results (engine grab actuation)

_actuate gains grab via assets.grab_fn_a_body
(payload seams busy/cur30_zero/state/check415424/
stage/search425f00/point410160/payload_c_after/
busy_tail; stage shared with fn_b scan pick):
busy/cur30 -> untouched; state0 -> order 0x11 +
timer0; state+415424 stage3 search-hit -> order8;
stage2 point-hit -> 6,0x12; no415424 stage5/4 ->
6,0x12; tail stage1|busy_tail0 -> +0x12. Every
non-ret path zeroes timer (applied to record);
cleared payload offsets recorded
(last_cleared), field-level clears unmodelled.

Implemented: grab branch in _actuate.
Tests: engine 28/28 (new test_actuation_grab),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: cleared-offset effects on payload
seams, search/point seams (FUN_425f00/FUN_410160
world state), remaining fn_a wiring (wand/grow/
buld/expl/lock bodies).

## 5ex. Slice 155 results (engine lock actuation)

_actuate gains lock via assets.lock_actuation
(payload seams in_range/busy/action425f74 shared
with fn_b runner): out-of-range/busy -> nothing;
else timer:=rand%20 unconditionally, order 8
issued iff action425f74!=0. Flags/pc modelled
1/0 (binary stack-arg-4 reading UNVERIFIED).

Implemented: lock branch in _actuate.
Tests: engine 29/29 (new test_actuation_lock),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_425f74/FUN_404ce4 target-action
seam, order-8 stack arg semantics (arg2 flags=4
vs arg1), remaining fn_a wiring (wand/grow/
buld/expl bodies).

## 5ey. Slice 156 results (engine wand actuation)

_actuate gains wand via assets.wand_actuation
(payload seams busy/countdown shared with fn_b
runner/branch_found/dx/dy/check41725c/check435e90/
val411690; rand10=%10, rand_for_mod raw drawn
after): busy -> nothing countdown kept; cd==0
arms 15; not-found -> no orders; found -> order6
pc=rand%m+1 (m=max(|dx|,|dy|)>>1 floor1) +
optional order15 pc=10*val when both checks set.
Branch recorded in payload_state.

Implemented: wand branch in _actuate.
Tests: engine 30/30 (new test_actuation_wand),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: direction callees 410160/410218/
410100 point seams (dx/dy provenance), FUN_41725c/
435e90/411690 world checks, remaining fn_a
wiring (grow/buld/expl/lock bodies).

## 5ez. Slice 157 results (engine grow actuation)

_actuate gains grow via assets.grow_actuation
(payload seams counter76/counter7a/scorer_result):
kind5 consumes counter76 -> Grub; kind6 consumes
1+1 counter7a -> scorer kind (7 default seam);
morph applies template change + timer re-arm
rand%10 (grow_rearm_timer); no-morph paths keep
timer. Binary morph side effects (entity
replacement/spawn) UNMODELLED — kind mutation
only, documented.

Implemented: grow branch in _actuate.
Tests: engine 31/31 (new test_actuation_grow),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_435160 scorer wiring (population
counts via grow_scorer FUN_417934 census),
counter76/7a provenance (unit+0x76/0x7a stage
counters vs payload progress), morph entity
replacement semantics, remaining fn_a wiring
(buld/expl bodies).

## 5fa. Slice 158 results (engine buld actuation)

_actuate gains buld via assets.buld_actuation
(payload seams busy/pos_eq3/site_found; eligibility
via assets.buld_eligible with pop/limit seams
shared with fn_b runner): busy -> untouched;
ineligible or pos!=3 -> timer 0; pos3+site ->
order 0xe timer 0; pos3 no-site -> timer 80.

Implemented: buld branch in _actuate.
Tests: engine 32/32 (new test_actuation_buld),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_41163c pos seam + site search
(3 tries) world wiring, pop/limit global fields
([0x466f68] cur+0x3c/48/20) provenance, remaining
fn_a wiring (expl body only left).

## 5fb. Slice 159 results (engine expl actuation)

_actuate gains expl: head via
assets.expl_actuation_head (kind5 timer0; kind6
rand%2 gate; others busy->ret else proceed),
body via assets.expl_fn_a_body on proceed
(busy/empty-list/miss -> nothing timer kept;
hit -> order6 + optional order15 pc=16*val,
timer:=rand%20 tail). All 16 behaviours now
have fn_a wiring except grow morph side
effects beyond kind (slice 157) and nest/spin
stubs. Draw order: head rand%2 first, body
rand%20 second.

Implemented: expl branch in _actuate.
Tests: engine 33/33 (new test_actuation_expl),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: body list-build seams (FUN_41672c
callback list, FUN_44e37c rand%count pick,
FUN_410218 point), FUN_41725c/435e90/411690
checks, order-6 ebx/stack marshalling.

## 5fc. Slice 160 results (headless ASCII renderer)

engine.render_ascii(level): header
"{title} {grid_w}x{grid_h} entities=N rooms=M"
plus grid rows ('.' empty; entity_char markers:
alien templates 5C/6G/7W/8T/9H/10R/11Q, robots
34/35 R, colonists >=20 c, else ?; out-of-bounds
clipped, later entities overwrite). Pure/headless
stand-in ahead of the SDL3 front-end (host has
libSDL3 + headers; no python bindings — native
or ctypes path next slices). Real Map1 renders
172x184 (not test-pinned verbatim).

Implemented: engine.render_ascii, entity_char,
ENTITY_CHARS.
Tests: engine 34/34 (new test_render_ascii),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: SDL3 window/event loop + sprite
blitting from cbmp/sseq decode (viewer.py has
tkinter rendering already — reuse assets),
camera/viewport semantics, tick timing loop.

## 5fd. Slice 161 results (SDL3 front-end skeleton)

tools/engine_sdl.c: native SDL3 program (host
SDL 3.4.22 via pkg-config; no python bindings).
Window 688x736 (Map1 grid 172x184 @4x), bg
(16,16,24), warrior marker cell(1,1) (255,64,64),
colonist cell(4,2) (64,255,255) as 4x4 rects,
RenderPresent, SDL_RenderReadPixels -> surface
(SDL3 signature: returns SDL_Surface, unlike
SDL2's buffer form) converted to RGB24 via
SDL_ConvertSurface, rows copied honouring pitch
to binary PPM P6 (688x736) at argv[1] (default
engine_frame.ppm); prints "SDL3 x.y.z frame ok
688x736 -> path" (version from SDL_GetVersion
packed int via SDL_VERSIONNUM_* macros), exit 0;
init/window/renderer/readpixels/convert/file
failures exit 1. Runs headless under
SDL_VIDEODRIVER=dummy.

Implemented: tools/engine_sdl.c,
tools/test_sdl.py.
Tests: sdl 1/1 (new test_frame: compiles with
gcc + pkg-config cflags/libs in a temp dir,
runs dummy-driver, asserts rc0 + "frame ok",
PPM header P6 688 736, pixel bytes 688*736*3,
px(6,6)==(255,64,64), px(18,10)==(64,255,255),
px(0,0)==(16,16,24); skips when gcc/pkg-config
sdl3 unavailable), engine 34/34, assets 218/218,
viewer 6/6, blk0 17/17.
UNVERIFIED: real level data driving (Map1/Scen
via engine load paths into the C program),
event loop/interaction, sprite blitting from
cbmp/sseq decode, visible-window behaviour on a
real display (dummy driver only proven).

## 5fe. Slice 162 results (SDL front-end step 2: real level spec)

engine.sdl_spec(level, scale=4): text spec for
tools/engine_sdl.c — header "grid_w grid_h scale
bg_r bg_g bg_b" (bg = SDL_BG (16,16,24)) then
"grid_x grid_y r g b" per in-bounds entity in
level order (later overwrites earlier, mirroring
render_ascii; out-of-bounds clipped Python-side).
Colours via engine.entity_color: alien kinds
5..11 distinct (7 warrior keeps (255,64,64)),
robots 34/35 grey (160,160,160), colonists >=20
cyan (64,255,255), else white.

engine_sdl.c argv[2] optional spec file: parses
header (validated ranges) + marker lines into a
growing array; window = grid*scale from spec;
markers drawn in file order at cell*scale;
missing/bad spec -> exit 1 before SDL_Init.
No spec -> slice-161 synthetic scene unchanged.
Row copy now uses rgb->w*3 (slice-161 falsifier
observation applied while touching the file).

Implemented: engine.entity_color, ENTITY_COLORS,
SDL_BG, sdl_spec; engine_sdl.c spec mode.
Tests: sdl 2/2 (new test_real_spec: Map1.res
172x184 + Scen01.res 26 spawns merged (pairing
by name; general Map<->Scen pairing still
UNVERIFIED) -> spec -> dummy-driver run ->
PPM 688x736 exact bytes, pixels at entities[0]
and [5] cells == winner colours, bg corner,
tiny 2x2@2x custom spec dims/pixel, missing
spec rc1), engine 35/35 (new test_sdl_spec:
header line, order, clip, scale arg, colour
map), assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: Map<->Scen pairing rule, event
loop/interaction, sprite blitting (cbmp/sseq),
per-frame spec regeneration from tick state,
visible-window behaviour.

## 5ff. Slice 163 results (movement-step wiring)

engine.compute_move_step(ent): runs the modelled
FUN_40db98 head+tail (assets.move_step_head /
move_step_tail) over payload_state["move"] seams
(head: path20/check410a08/path20_recheck/unit_w4c/
eq41672c_2c defaults 0/0/0/0/False; tail 17 seams
(incl. check40e314_ax/check40e3f4_ax final-gate
args) defaults False/0 except
struct_eq_pathfirst=True),
writes ent.move_step_ax, records head_word6/tail,
returns (ret_ax, word6_set_by_step).
advance_orders orders 6/0x14: when a "move"
payload is present, completion = step-internal
word6 OR assets.order6_execute_done(template, ax,
step_ax) with step_ax refreshed from the seam
when present; when absent, the legacy manual
ent.move_step_ax/step_ax fields are honoured
unchanged (pre-163 tests keep passing verbatim).

Implemented: engine.compute_move_step; advance_orders
order-6/0x14 branch; Entity field comments.
Tests: engine 36/36 (new test_move_step_wiring:
A head-fail done; B tail-e210 ax1 stays then
step_ax=5 completes; C tail word6 completes on
0x14 despite ax1/step0; D legacy seams untouched,
no "move" key created), sdl 2/2, assets 218/218,
viewer 6/6, blk0 17/17.
UNVERIFIED: seam provenance (unit+0x20 path list,
FUN_410a08 pathfind result, unit+0x30 list stats,
FUN_40e210/FUN_40e314/FUN_40e3f4 callees) — world
state still supplied by callers; actual grid
position updates along paths not simulated (step
moves the entity only via these seam outcomes);
tail word6 vs execute-gate interplay beyond the
OR-completion modelled here.

## 5fg. Slice 164 results (SDL live frame loop)

engine.tick_specs(level, ticks, scale=4,
**tick_kw): tick then snapshot sdl_spec after
each tick; returns list of `ticks` specs, level
left ticked (spec colour follows template
morphs live).

engine_sdl.c argv[3] frame count (default 1,
validated strtol 1..3600 else exit 1 pre-init):
per frame — with a spec, RE-READ the spec file
(FIFO works as a live feed; window dims must not
change mid-loop else exit 1; bg/scale may), pump
SDL events (QUIT ends loop early, still exit 0
with the last presented frame in the PPM),
clear+draw markers, RenderPresent, print
"frame i/N presented WxH" flushed, 16ms delay
between frames. Final PPM + "frame ok" line
unchanged (slice 161/162 tests pass verbatim).

Implemented: engine.tick_specs; engine_sdl.c
loop mode.
Tests: sdl 4/4 (new test_frame_loop: frames=3
lines + 4x4 PPM pixel, invalid counts
0/abc/2x/-1 -> rc1; test_live_fifo: FIFO feed
swaps marker colour between frames, PPM holds
frame 2's green), engine 37/37 (new
test_tick_specs: cocoon->grub colour change
across snapshots, count/tick_count), assets
218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: input handling beyond QUIT (mouse/
keyboard -> engine clicks not wired), timing
model vs binary main loop, mid-loop spec dims
regeneration (currently rejected), visible-
window behaviour (dummy driver only).

## 5fh. Slice 165 results (SDL input events + pixel->grid)

engine_sdl.c pump now reports dequeued events
(flushed): SDL_EVENT_MOUSE_BUTTON_DOWN ->
"event mouse X Y BUTTON" (coords %.0f, button
int; SDL_BUTTON_LEFT=1), SDL_EVENT_KEY_DOWN ->
"event key KEYSYM" (int; SDLK_RETURN=13);
QUIT handling unchanged. argv[4] optional mode:
only "events" accepted (else exit 1 pre-init);
it pushes a synthetic left mouse press at window
(26,14) + RETURN key press via SDL_PushEvent
after renderer creation, so the handlers are
exercised through the real queue headlessly
(dummy driver). engine.pixel_to_grid(px, py,
scale=4): floor division inverse of the spec
draw; negatives -> negative cells; scale<=0
ValueError.

Implemented: engine_sdl.c pump branches +
selftest push; engine.pixel_to_grid.
Tests: sdl 5/5 (new test_events_selftest: rc0,
"event mouse 26 14 1" + "event key 13" lines,
regex-parsed coords -> pixel_to_grid (6,3),
PPM pixel intact, bogus argv[4] rc1), engine
38/38 (new test_pixel_to_grid: boundaries,
negatives, scale=2, scale=0 raises), assets
218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: pick-at-pixel issuance (which
entity a click selects — pick chain slices
78-86 modelled but not wired to pixels;
click_issue needs 11 world seams), real
mouse/keyboard events on a visible window
(dummy driver + synthetic pushes only),
key/mouse semantics beyond reporting.

## 5fi. Slice 166 results (pick-at-pixel click issuance)

engine.click_at_pixel(level, ent, px, py, mode,
scale=4, target120=None, seams..., dist seams):
pixel_to_grid -> cell; pick = LAST entity in
level order at that cell excluding ent itself
(render-order topmost); none -> (None, None).
Else delegate to click_issue (seams default 0
passthrough) and return (target_index, result)
where result is click_issue's issue_order tuple
(inserted, cleared, wake, point_copied) or None
when the issuer declines (mode3 dist gate).
Stand-ins, documented in the docstring:
target120 defaults to target_index+1 (binary
[unit+0x120] handle; mode1/3 pb for modes 1/3),
dist40f850/dist2_mode3 default to grid squared
distance ent->target (FUN_40f850 units
UNVERIFIED; overridable).

Implemented: engine.click_at_pixel.
Tests: engine 39/39 (new test_click_at_pixel:
mode2 order9 pb0 via pixel (26,14)->(6,3) and
margin (27,15), last-at-cell beats decoy,
mode1 default order2 pb=idx+1=3, mode1 armed
computed-dist17 order1 vs override49 order3,
mode3 decline (2,None) no queue change, miss
and self-cell (None,None)), sdl 5/5, assets
218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: full pick chain (FUN_405b78 masks/
kinds + FUN_4179e0 scan fields) vs last-at-cell
rule, [unit+0x120] real handle semantics,
FUN_40f850 distance units (grid vs pixel),
click mode source ([unit+0xee] UI mode wiring
from SDL events — C still only reports events).

## 5fj. Slice 167 results (sprite blitting from decoded assets)

engine.sprite_frame_rgba(stdres, sseq_id):
first frame event of the sseq decoded like the
viewer (Stdres pal0 id100 palette; sheet cbmp
via cbmp_to_png_bytes, plain RGB upgraded to
opaque RGBA; frames stack vertically, frame fi
= rows [fi*h,(fi+1)*h) cols [:w*4]). Returns
(w,h,cropped RGBA rows). engine.sprite_dump_bytes:
"W H\n" + RGBA bytes, shape-validated.

engine_sdl.c spec gains "sprite <dump> <px> <py>"
directives (interleaved parse; blank lines ok):
dump loaded + validated (header line read whole
so fread starts at pixel bytes — an fscanf
newline off-by-one was caught by a synthetic
2x2 probe and fixed), texture created via
SDL_CreateSurfaceFrom(SDL_PIXELFORMAT_ABGR8888)
+ SDL_CreateTextureFromSurface (ABGR8888 is the
R,G,B,A memory layout on little-endian hosts;
RGBA8888 would byte-swap), drawn AFTER markers
at window pixel (px,py) 1:1, alpha-blended
(transparent shows bg/markers beneath). Missing/
short dump -> exit 1. Per-frame re-read reloads
sprites (textures destroyed/recreated); anchor
placement is the caller's job (viewer subtracts
seq anchor at spawn pixel).

Implemented: engine.sprite_frame_rgba,
sprite_dump_bytes; C sprite directives/textures.
Tests: sdl 6/6 (new test_sprite_blit: real sseq80
18x30 frame -> dump -> spec 40x40@4 -> PPM
160x160, first opaque pixel verbatim, first
transparent pixel == bg, missing dump rc1;
synthetic 2x2 probe during development pinned
channel order/alpha/offset exactly), engine
40/40 (new test_sprite_dump_and_frame: synthetic
dump bytes + shape errors; real sseq80 dims,
transparent (0,0), opaque (5,0)==(110,86,99)),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: anchor-aware placement from level
spawns (grid->pixel + anchor subtraction per
entity), sseq animation frame selection over
ticks (only frame[0] dumped), big-endian dump
byte order, floor sprite (plain cbmp) drawing,
visible-window texture behaviour (dummy only).

## 5fk. Slice 168 results (anchor-aware sprite placement)

engine.sprite_placements(level, stdres_path):
per entity in level order — patr by template,
sseq = spawn_sseq_id(patr.fields0, variant 0)
(Entity carries no lply role; engine-random
roles 8/9 also use 0), first frame decoded once
per sseq (shared _decode_sseq_frame refactor
with sprite_frame_rgba; dump bytes cached),
dst = grid_to_pixel(ent) - (seq.anchor_x,
seq.anchor_y) in native map pixels (viewer
parity). Returns [(dst_x, dst_y, sseq_id,
dump_bytes)]; entities without patr/sseq or
with undecodable frames are skipped. Map1 +
Scen01: 26/26 spawns placed.

Implemented: engine.sprite_placements,
_decode_sseq_frame (sprite_frame_rgba refactored
onto it, behaviour unchanged).
Tests: engine 41/41 (new test_sprite_placements:
26 placements, Dexter dst (2064,530) sseq1280
60x45 dump shape, shared-template dump cache
equality, all dsts in 2752x1472 bounds), sdl 7/7
(new test_sprite_placement_real: native-size
2752x1472@1x spec, first-spawn sprite blitted
at anchor dst, opaque pixel lands verbatim),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: per-entity role variant (lply role
not carried by Entity; roles 8/9 engine-random
in binary), animation frame advance over ticks
(frame[0] only), scale<1 window placement
(non-uniform native->window mapping), floor
cbmp drawing under sprites, visible window.

## 5fl. Slice 169 results (animation frames over ticks)

_decode_sseq_frame gains frame_pos (play-order
position, modulo the frame-event count);
sprite_frame_rgba passes it through (default 0,
slice-167 behaviour verbatim).
engine.animation_frame_index(delay_ms,
elapsed_ms, n_frames) = (elapsed//delay) % n
with ValueError guards (n<=0, delay<=0,
elapsed<0); callers normalize delay via
seq.delay or 100 (viewer parity).
engine.sprite_animation_placements(level,
stdres): sprite_placements sibling carrying
EVERY frame event's dump per entity —
[(dst_x, dst_y, sseq_id, delay_ms, [dumps])]
in level order, anchor placement identical,
per-sid cache; undecodable frames dropped
from their sequence, entities with none
skipped. sseq1280: 14 events (fi 3..11,0,1,2),
delay 50.

Implemented: frame_pos plumbing,
animation_frame_index, sprite_animation_placements.
Tests: engine 42/42 (new test_animation_frames:
sseq1280 frame0!=frame1 same dims, pos14 wraps
to frame0, index table+guards, 26 animation
placements, first = (2064,530,1280,50,14 dumps),
dumps[0] == single-frame placement dump), sdl
8/8 (new test_animation_two_frames: pixel
transparent in frame0/opaque in frame1 shows
bg then sprite colour across two C runs),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: tick->elapsed-ms mapping (engine
ticks have no ms yet; viewer accumulates real
time), per-entity role variant (as §5fk),
binary sseq interpreter timing/delay_sound
events (FC/FD/FE opcodes unmodelled in
placement), visible-window animation.

## 5fm. Slice 170 results (tick->ms animation driver)

engine.animation_elapsed_ms(tick_count,
ms_per_tick) = tick_count*ms_per_tick (guards:
tick_count<0, ms_per_tick<=0 -> ValueError;
ms_per_tick is caller-supplied — the binary's
tick duration is UNVERIFIED, no constant
invented). engine.select_animation_frame(entry,
elapsed_ms): (index, dump) via
animation_frame_index(entry.delay, elapsed,
len(dumps)). engine.tick_animation_frames
(level, stdres, ticks, ms_per_tick): per tick —
tick(level), elapsed from level.tick_count
(pre-ticked levels continue their clock),
recompute sprite_animation_placements (morphs
reflected), select each entity's frame by its
own delay; returns [(elapsed_ms, [(dst_x,dst_y,
sid,dump), ...])]. ticks<0/ms<=0 ValueError.

Implemented: animation_elapsed_ms,
select_animation_frame, tick_animation_frames.
Tests: engine 43/43 (new test_animation_driver:
selector table on synthetic entry + guards,
clock guards, merged-level driver ticks=2
ms=50 -> elapsed [50,100], Dexter dumps[1]/
dumps[2] at (2064,530), arg guards), sdl 9/9
(new test_animation_driver_frame: driver-chosen
frame (idx1) blitted pixel-exact native-size),
assets 218/218, viewer 6/6, blk0 17/17.
UNVERIFIED: binary tick duration/phase
(2954Hz timer heritage not traced to engine
ticks), per-entity phase offsets (all sprites
share one virtual clock here; viewer used
per-sprite accumulated elapsed), sseq
delay_sound/delay opcodes timing in the
binary interpreter, visible-window playback.

## 5fn. Slice 171 results (level floor under sprites)

engine.floor_dump_bytes(map_path): map's own
first pal0 palette; plain cbmp matching mapd
pixel dims (largest-first, viewer parity);
cbmp_to_png_bytes RGB upgraded to opaque RGBA;
sprite_dump_bytes out. Map1: 2752x1472.

engine_sdl.c spec gains "floor <dump> <px> <py>"
directives: same dump loader as sprites, stored
in a separate list, drawn FIRST each frame
(under markers, under sprites), reloaded on
per-frame re-read with the same ownership
rules. Marker/sprite parsing and slices
161-170 behaviour unchanged.

Implemented: engine.floor_dump_bytes; C floor
directives + draw order.
Tests: engine 44/44 (new test_floor_dump:
header b"2752 1472\n", exact length, pixels
(0,0)==(93,48,37,255), (5,5)/(10,10)==
(82,57,24,255)), sdl 10/10 (new
test_floor_under_sprite: floor+marker+sprite
spec at native size — floor pixel (82,57,24),
marker (255,64,64) over floor at (5,5), sprite
opaque pixel on top), assets 218/218, viewer
6/6, blk0 17/17.
UNVERIFIED: floor placement offset semantics
(only 0,0 used; binary floor blit origin),
room/roof overlay layers (viewer draws none
either), floor for maps whose plain cbmp dims
differ from mapd (none shipped?), visible
window.

## 5fo. Slice 172 results (spin/nest behaviour bodies)

Dispatcher leaves probed by objdump: spin leaf
@0x437732 (queen gate FUN_416d0c==11) registers
init 0x4352f4 / fn_b 0x43531c / fn_a 0x4353d4,
size 6; nest leaf @0x437765 registers init
0x43545c / fn_b 0x435484 / fn_a 0x4354b4,
size 8. Bodies modelled as pure helpers:
- spin_init_timer(rand60); payload word+4:=0.
- spin_fn_b_step: FUN_415380==0 -> timer0 ret;
  hunt gate (FUN_416b98<100 unsigned and
  word4==0) -> word4:=1 + hunt registered via
  FUN_416590/dispatcher seam + FUN_4163f4(owner,
  0x40000) seam; tail: g38<1000 / 4175bc>=g+4 /
  g50>=g+8 (signed) unchanged, else timer
  pinned >=115 then +2.
- spin_fn_a_body: FUN_40f2c0(owner+0x68)!=0 ->
  nothing (timer kept); population gates fail
  -> timer0 tail; pass -> order13 (stack 0/0),
  FUN_414df4('spin') seam, g+0x38=-1000 clamped
  net 0, timer0.
- nest_init_timer(rand80); payload dword+4:=0.
- nest_fn_b_step: kind!=11 -> timer0; payload4
  !=0 -> unchanged; else timer+1.
- nest_fn_a_body: order13 iff 4175bc<g+4 and
  g50<g+8; always FUN_414df4('nest') seam,
  payload+4 := FUN_41672c(owner), FUN_41181c/
  FUN_417e28 seams, timer0.

Engine wiring: init_timer gains spin%60/
nest%80; run_fn_b replaces queen stubs with
the helpers (seam defaults 0; nest kind seam
defaults to ent.template); _actuate gains
spin/nest branches (order13 flags=0, timer
zeroing, g38/spin_reset/payload4 recorded).
test_queen_gated updated from stub pins to
modelled outcomes (nest 42->43, spin 43->0).

Implemented: assets.spin_init_timer,
spin_fn_b_step, spin_fn_a_body,
nest_init_timer, nest_fn_b_step, nest_fn_a_body;
engine init_timer/run_fn_b/_actuate wiring.
Tests: engine 46/46 (new test_actuation_spin_nest,
test_spin_nest_fn_b_and_init), assets 226/226
(new TestSpinNest 8 tests), sdl 10/10, viewer
6/6, blk0 17/17.
UNVERIFIED: FUN_416590/FUN_4163f4/FUN_414df4/
FUN_41181c/FUN_417e28/FUN_41672c internals
(hunt registration side effect recorded as
seam, not simulated as a hunt node), FUN_415380/
FUN_416b98/FUN_40f2c0 seam provenance,
g=[0x466f68] field meanings (+0x38/+4/+8/+0x50),
order13 stack-arg marshalling beyond push 0/0.

## 5fp. Slice 173 results (full pick-chain click wiring)

engine.pick_at_cell(level, gx, gy, exclude=None,
mask45_word=0, mask40_word=0, mode4609ac=0):
builds assets.PickCandidate per entity at the
cell (obj=index+1 stand-in, kind_cc=template,
dist 0 at-cell; e6/w74/e2/w116/d10e/c41f3c0_ax/
c415694_ax/dist417b38 from payload_state["pick"]
seams with documented defaults) and runs
assets.pick_fill_scan. Returns (buf0,
target_index_or_None); first-min wins ties.
engine.resolve_pick(mode, buf0, picked, **seams):
assets.pick_resolve with UI_PICK_MASKS[mode]
(mode outside 0..3 ValueError) and documented
seam defaults (preds False; hit41672c=picked;
0x20/0x10 refills default to no-override
0x7fffffff; c4112ac_nonzero=True).
engine.ui_click_at_pixel(level, ent, px, py,
flags, mode, ...): pixel_to_grid -> pick_at_cell
(self excluded by default) -> resolve_pick ->
assets.ui_click_handler with f114=f118=picked
handle (target_index+1) or 0; returns handler
tuple + target_index. click_at_pixel (slice 166
last-non-self rule) unchanged.

Implemented: engine.pick_at_cell, resolve_pick,
ui_click_at_pixel.
Tests: engine 48/48 (new test_pick_at_cell:
tie first-wins, dist seam, e2 eligibility, dx/
mask45 branch, empty cell, exclusion with
eligible decoy; test_ui_click_at_pixel: mode0
shortcut call428168 handle1, flags&1 none,
mode1 default preds -> sound 0x16, mode1
pred seams -> call428168, empty/self cell ->
sound+None, mode guard), assets 226/226,
sdl 10/10, viewer 6/6, blk0 17/17.
UNVERIFIED: candidate field provenance (obj
words +0xe6/+0x74/+0xe2/+0x116/+0x10e and
FUN_415694/FUN_41f3c0 results are caller seams;
dist417b38 distance-core fields unfilled),
picked-handle -> f114/f118 out-struct mapping,
0x20/0x10 refill-block seams, pick over
non-cell entities (binary scan is global by
distance; ours is at-cell occupants only),
C SDL event -> ui_click_at_pixel integration.

## 5fq. Slice 174 results (SDL event -> UI click integration)

engine.parse_sdl_event_line(line): slice-165
stdout formats -> ("mouse", x, y, button) /
("key", sym); everything else (frame lines,
banners, malformed) -> None.
engine.handle_sdl_event(level, ent, line,
flags=1, mode=0, scale=4, **ui_kw): left press
(button==1) -> ui_click_at_pixel result; other
buttons -> ("ignored", button); key ->
("key", sym); unparsable -> None. No C changes
(selftest push at (26,14) btn1 + RETURN already
exercises the producer).

Implemented: engine.parse_sdl_event_line,
handle_sdl_event.
Tests: engine 49/49 (new test_sdl_event_lines:
parse table incl. malformed->None; routing
left->call428168, right->ignored, key->reported,
garbage->None), sdl 11/11 (new
test_event_drives_click: real binary selftest
stdout mouse line -> handle_sdl_event ->
('call428168',1,4,0) at cell (6,3) scale4),
assets 226/226, viewer 6/6, blk0 17/17.
UNVERIFIED: live bidirectional loop (C process
consuming Python click results — events are
one-way reports; "order" handler outcomes are
not yet fed back into issuing orders in the
front-end path), real pointer/key events on a
visible window (dummy + synthetic pushes),
mode/flags selection from actual UI state
(caller-supplied here), secondary-pass events.

## 5fr. Slice 175 results (UI order outcomes feed issuance)

engine.apply_ui_order(ent, res): only
("order", code, ecx, ...) results issue, via
issue_order(ent, code, 0, 0, None,
flags=ecx_param) — the handler's modelled
ecx_param (1 if flags&0xc else 4) passed as
FUN_40bcb4 flags is a documented wiring
ASSUMPTION (order5/order8 site marshalling at
FUN_427af0 not independently probed; param_b=0
likewise). Non-order results -> None, no queue
change. engine.handle_sdl_event gains
apply_order=False: when True, an order result
is issued and returned as a fifth tuple
element (issue_order tuple or None); default
behaviour (slice 174) unchanged.

Implemented: engine.apply_ui_order;
handle_sdl_event apply_order path.
Tests: engine 50/50 (new test_apply_ui_order:
order8 path default reported-only vs applied
-> orders [(8,0,0,None)] issued (1,True,True,
False) flags4; order5 path -> [(5,0,0,None)];
ecx=1 variant flags13 -> append-issued order8;
non-order call428168 with apply -> issued None,
queue intact; direct helper sound -> None),
assets 226/226, sdl 11/11, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_40bcb4 marshalling at the
FUN_427af0 order sites (ecx/ebx/stack args),
reachability of order5/order8 f-field states
from real picks (tests use seam kwargs
lookup_nonzero/f120/f11c/edi), handle value
as param_b, C-side consumption of outcomes.

## 5fs. Slice 176 results (movement along paths)

engine.step_along_path(ent): consumes the head
node of payload_state["move"]["path"] (caller-
supplied (grid_x,grid_y) list — the FUN_410a08
pathfind result as a seam) into ent.grid_x/y,
increments st["step_count"], returns True;
empty/absent -> False unchanged; malformed head
(non-pair/non-int) -> ValueError with the list
left intact (validate before pop).
advance_orders orders 6/0x14 with a "move"
payload: after compute_move_step, when ax!=0
(still in the movement machinery) one path node
is stepped per execute call, BEFORE the
order6_execute_done completion check (so the
arrival execute both steps onto the final node
and completes). ax==0 paths (head-fail etc.)
never step. Legacy no-payload behaviour
(slice 163) unchanged.

Implemented: engine.step_along_path; advance_orders
step wiring.
Tests: engine 52/52 (new test_step_along_path:
stepwise positions, exhaustion, step_count==3,
malformed ValueError+intact; test_advance_steps_along_path:
e210 seams walk (2,2)->(3,2) stays queued ->
step_ax=5 steps (4,2) and completes same call,
head-fail ax0 completes without stepping/path
intact), assets 226/226, sdl 11/11, viewer 6/6,
blk0 17/17.
UNVERIFIED: path provenance (FUN_410a08 search
over room polygons/door graph not wired —
paths are caller seams; grid adjacency/
walkability unchecked), step timing (one node
per execute; binary FUN_40e098 internal pacing
unmodelled), diagonal/corner cutting rules,
position updates from tower/other movers.

## 5ft. Slice 177 results (grid pathfinding over rooms)

Level gains rooms (parsed assets.Room list,
retained by load_level alongside room_ids).
engine.cell_walkable(level, gx, gy): in-bounds
and centre pixel (grid_to_pixel) inside >=1
room polygon (point_in_polygon). engine.find_path:
A* 4-neighbourhood/Manhattan/deterministic
order over walkable cells; returns nodes
excluding start including goal ([] if equal,
None if unwalkable/unreachable).
engine.plan_move(level, ent, goal): stores the
path as the step_along_path seam list (True) or
leaves payload untouched (False); issues no
order itself. Binary FUN_410a08 graph search
(nodes/costs/links over [0x464484]) remains a
documented seam — only its decision core
(pathfind_410a08, slice 89) is modelled; walk-
ability here is cell-centre-in-room-union, no
door/elevator links.

Implemented: Level.rooms retention (load_level);
engine.cell_walkable, find_path, plan_move.
Tests: engine 54/54 (new test_find_path:
synthetic rooms walkability, exact straight
path, Manhattan-length adjacent walkable chain,
start==goal [], unwalkable/gap None, plan_move
store + failure-preserves; test_real_path_walk:
Map1 rooms retained 38, Scen01 Dexter->Clare
path adjacent+walkable, plan+order6 advances
one node per execute arriving at goal),
assets 226/226, sdl 11/11, viewer 6/6, blk0 17/17.
UNVERIFIED: binary graph semantics (room-graph
nodes, door/elevator edges, cost model),
centre-point vs footprint walkability, diagonal
movement rules anywhere in binary, path
smoothing/node decimation the binary applies
before FUN_40e098 stepping.

## 5fu. Slice 178 results (live session loop)

engine.session_spec(level, stdres_path,
floor_path, dump_dir, elapsed_ms): builds one
engine_sdl.c frame spec at native size —
header f"{grid_w*16} {grid_h*8} 1 <SDL_BG>",
floor directive line, then per animation
placement a sprite directive whose dump
(frame chosen by select_animation_frame at
elapsed_ms) is written to
dump_dir/sprite_<i>_<sid>.rgba. Caller drives:
tick/advance between frames, feed specs
sequentially (FIFO-safe: rewrite dumps only
after the presented line for the prior frame),
elapsed from its own clock (tick_animation_frames
parity).

Implemented: engine.session_spec.
Tests: engine 55/55 (new test_session_spec:
header/floor/sprite lines over merged Map1+
Scen01, Dexter dump == frame idx1 at elapsed50
and idx0 at elapsed0), sdl 12/12 (new
test_live_session: FIFO-driven 3-frame C run;
Dexter plans to Clare and steps 1 node/frame
via advance_orders; final PPM (frame idx3
@150ms) shows his sprite opaque pixel at the
post-walk anchor dst over the floor pixel),
assets 226/226, viewer 6/6, blk0 17/17.
UNVERIFIED: interactive bidirectional session
(C event lines consumed mid-session to steer
specs/orders — pieces exist (slices 164-175),
not yet orchestrated in one driver), visible
window playback/timing, per-frame dump-file
churn cost at 60fps scale, binary main-loop
pacing vs this driver model.

## 5fv. Slice 179 results (bidirectional session)

engine.pump_session_events(lines, level, ent,
flags=1, mode=0, scale=4, apply_order=True,
**ui_kw): skips non-event lines (presented/
banner via parse_sdl_event_line None), routes
each event line through handle_sdl_event,
collects non-None results in order. The input
half of a session driver: read stdout until
the presented marker per frame, pump the
collected lines (orders issued into the live
level), feed the next session_spec.

Implemented: engine.pump_session_events.
Tests: engine 56/56 (new test_pump_session_events:
mixed batch -> [order8-issued 5-tuple, key,
ignored] with queue [(8,0,0,None)]; apply_order
False -> plain 4-tuple, queue empty), sdl 13/13
(new test_bidirectional_session: FIFO frames=2
+ events selftest; frame-1 pump collects mouse
(26,14,1)+RETURN before presented; pumping
with apply_order issues order8 on Dexter
(flags4 clears his walk order6 — asserted);
frame 2 renders step_count==1 state, sprite
frame idx2 pixel + floor pixel exact), assets
226/226, viewer 6/6, blk0 17/17.
UNVERIFIED: visible-window interactive play
(real pointer/keyboard timing, dummy driver +
synthetic pushes only), driver pacing/frame
rate vs binary main loop, multi-click UI state
(mode/flags evolution between clicks is
caller-fed), C-side consumption of Python
state beyond per-frame spec reload.

## 5fw. Slice 180 results (door-aware walkability)

Level gains doors (parsed assets.Door list,
retained by load_level; Map1 has 52).
cell_walkable(level, gx, gy, door_radius=16):
room-union rule (slice 177) OR cell centre
within door_radius px of any door point
(squared-distance compare; <0 ValueError).
find_path/plan_move gain door_radius
passthrough (default 16). Probe context:
Map1 room-union is already one component
(22011 cells); shipped door points lie
<=8.1px from a walkable centre; three Scen01
spawn centres fall outside all Map1 rooms
(nearest door >99px — Map<->Scen pairing
remains unverified, unaffected here).

Implemented: Level.doors retention;
cell_walkable/find_path/plan_move door_radius.
Tests: engine 57/57 (new test_door_walkability:
gap rooms disconnected without doors; door at
(72,8) makes dist-8 centres walkable at
radius>=8, not at 7/0, (4,3)@~17.9px excluded
at 16, negative radius ValueError; path crosses
via a door-only cell (door_radius=0 cells),
radius0 disconnects again; Map1 doors==52),
assets 226/226, sdl 13/13, viewer 6/6, blk0 17/17.
UNVERIFIED: door record field semantics
(fields[0..4] extents/ids vs point+radius
model), binary graph door/elevator edges and
costs (FUN_410a08 search), door_radius value
against binary doorway traversal, multi-floor
elevator links.

## 5fx. Slice 181 results (room outlines on floor)

_floor_rgba_rows(map_path) refactor: shared
decode core returning (w,h,rows,rooms);
floor_dump_bytes behaviour unchanged.
engine.overlay_room_outlines(rows,w,h,rooms,
color=(255,255,0,255)): copies rows, draws
each room polygon closed (last->first edge
included) with integer Bresenham edges,
out-of-bounds points clipped (no wrap);
input not mutated; bad color arity ValueError.
engine.floor_with_rooms_dump(map_path): dump
of the outlined floor.

Implemented: _floor_rgba_rows refactor;
overlay_room_outlines/_line_points;
floor_with_rooms_dump.
Tests: engine 58/58 (new test_room_overlay:
synthetic triangle vertex/top/closing/diagonal
pixels, interior+input untouched, OOB clip
no-wrap, color arity; real Map1 dump dims +
rooms[0] vertex yellow + (10,10) floor intact),
sdl 14/14 (new test_floor_with_rooms: native
PPM vertex yellow, interior floor pixel),
assets 226/226, viewer 6/6, blk0 17/17.
UNVERIFIED: binary room-outline rendering
(viewer draws canvas polygons; original game
draws 3D-ish walls not flat outlines — this is
a debug overlay, not game visuals), roof
layers (parse_roof modelled, not drawn),
door markers on floor, label text.

## 5fy. Slice 182 results (elevator links in pathfinding)

Level gains elevators (parsed assets.Elev
list, retained by load_level; Map1 has 3).
engine.elevator_links(level): bidirectional
stop-cell dict — consecutive stops link both
ways, cell = (x//16, y//8) from each stop's
pixel point, later elevators win shared cells.
find_path expands the link edge at cost 1
(one path node: step_along_path teleports
stop-to-stop in one execute — ride timing/
door sequencing unmodelled seam). Manhattan
heuristic can overestimate across a jump, so
length-optimality is not guaranteed with
elevators present (existence/completeness of
the search is unaffected — gscore re-opens).

Implemented: Level.elevators retention
(load_level); engine.elevator_links; find_path
link expansion.
Tests: engine 59/59 (new test_elevator_links:
synthetic two-room disconnect -> elevator
connects, exactly one (3,1)->(10,1) jump in
chain, reverse jump too, links dict exact;
real Map1 3 elevators, (57,51)<->(57,25) both
ways, stop-to-stop path == [(57,25)]),
assets 226/226, sdl 14/14, viewer 6/6, blk0 17/17.
UNVERIFIED: binary elevator graph semantics
(FUN_410a08 node costs/links, elevator entity
behaviour/doors/timing between floors),
stop fields beyond room/code/id/x/y meaning,
optimality of paths using links, multi-stop
(>2) shipped data (none), Map<->Scen pairing
for the 3 unwalkable-at-centre spawns.

## 5fz. Slice 183 results (roof sprites on floor)

Level gains roofs (parsed assets.Roof list,
retained by load_level; Map1 has 32).
engine.blit_rgba(dst,w,h,src,sw,sh,dx,dy):
clipped copy, alpha-0 skipped, no blending,
inputs unmutated. engine.floor_with_roofs_dump:
floor rows (_floor_rgba_rows extended to also
return roofs/blk/data/palette; slice-171/181
behaviour unchanged) with each roof's FIRST
sprite (sprite_ids[0], Map-local cbmp decoded
with map palette, RGB->opaque RGBA) blitted at
(roof.x, roof.y) in file order; missing/
undecodable first sprites skipped. Remaining
5 ids per record (base+100k) NOT drawn —
segment semantics UNVERIFIED. Map1 roofs
overlap (later records win, as drawn).

Implemented: Level.roofs retention;
engine.blit_rgba, floor_with_roofs_dump;
_floor_rgba_rows extended return.
Tests: engine 60/60 (new test_roof_blit_and_dump:
synthetic alpha-skip + SE/NW clipping + input
immutability; real Map1 roofs==32, roof0 at
(1684,120), probe pixel == last-covering
roof's decoded pixel (roof0+roof2 overlap),
floor (10,10) intact), sdl 15/15 (new
test_floor_with_roofs: native PPM roof pixel
+ floor pixel), assets 226/226, viewer 6/6,
blk0 17/17.
UNVERIFIED: roof segment semantics (6 ids —
offsets/variants/tiling), roof draw order vs
binary (file order assumed), roof placement
origin (x,y is sprite top-left assumed),
rowtable roof variants blending, roofs vs
sprite layering in binary render order.

## 5g0. Slice 184 results (roof segment variants)

Probe: all 6 sprite ids per Map1 roof record
are same-size plain cbmps in the map archive
(e.g. roof0: 6x 457x170) with substantially
different pixels (~46k differing px seg1 vs
seg0) — variants, not tiles. floor_with_roofs_dump
gains segment=0 parameter: blits
sprite_ids[segment] per roof (skipped when the
id list is shorter); segment<0 ValueError;
segment past all lists == plain floor dump
byte-identical (pinned). Default 0 preserves
slice-183 behaviour/tests verbatim.

Implemented: floor_with_roofs_dump segment param.
Tests: engine 61/61 (new test_roof_segments:
seg1+seg5 probe pixels == last-covering
expectation computed independently per segment,
seg99 == floor_dump_bytes byte-identical,
seg-1 ValueError), sdl 16/16 (new
test_floor_with_roofs_segment1: seg1 pixel in
PPM), assets 226/226, viewer 6/6, blk0 17/17.
UNVERIFIED: which segment the binary selects
per roof (damage/integrity/orientation state —
no binary reader traced), segment count on
other maps (all Map1 records have 6), roof
record fields beyond ids/x/y interpretation.

## 5g1. Slice 185 results (door record field semantics)

Door builder FUN_411a00 (loader FUN_411988
iterating 'door' entries via file-find) traced
by objdump. Payload (16B, 8 u16s):
- fields[7] @+0xe: lookup id word passed to
  FUN_4038d4 at builder start (== BLK0 entry id
  on all shipped doors, verified).
- fields[1] @+2 / fields[3] @+6: FUN_445244
  lookup keys; results stored node+4/node+0xa.
- fields[2] @+4 / fields[4] @+8: raw words
  stored node+8/node+0xe.
- fields[5] @+0xa = x, fields[6] @+0xc = y
  (existing parse_door); main anchor point
  (x+6, y+8) via FUN_40f7e4.
- fields[0] @+0: type: 1 -> spawn sprite kind
  0x17 at (x-0x19, y+6); 2 -> kind 0x18 at
  (x+0x1b, y+7); 3/other -> no spawn.
- Node name: "DR" + decimal tens/ones chars of
  the entry id (idiv-10 construction @0x411ab4;
  >=100 rolls past '9' byte-wise).

assets helpers: door_node_name,
door_lookup_keys, door_raw_words,
door_main_point, door_spawn_point. Door
dataclass field comment updated. Census:
Map1 52 doors types {1:23, 2:22, 3:7}, ids
1..55 with fields[7]==entry id always; Map2/
Map3 types only 1/2.

Tests: assets 229/229 (new TestDoorFields:
name DR01/DR42/DR55/DR:0, synthetic points/
words per type incl. None for 0/3/4/255, Map1
census + name uniqueness), engine 61/61,
sdl 16/16, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_445244/FUN_4038d4 lookup
targets (what fields[1]/[3] keys resolve to),
spawn kinds 0x17/0x18 sprite identities,
door node runtime behaviour after build
(open/close logic in FUN_411cd8 vtable),
visible-window door rendering.

## 5g2. Slice 186 results (door spawn sprites on floor)

Kind probe: door spawn kinds 0x17/0x18 do NOT
resolve in shipped sprt tables uniformly —
Stdres sprt id 24 exists (sseq 1192, sheet
1400, frame 33x52); kind 0x17 has no sprt
template in Stdres or Map1 (FUN_423890's kind
table remains a seam).
engine.floor_with_doors_dump(map, stdres):
per type1/2 door, resolve kind through Stdres
sprt (kind -> sseq_id), decode first frame
(sprite_frame_rgba, Stdres palette), blit at
door_spawn_point (file order, clipped,
alpha-0 skipped, per-sseq cache); unresolved
kinds (all type-1/0x17 doors in shipped data)
and undecodable sprites skipped. Type-2
doors (22 on Map1) draw; type-1 areas stay
byte-identical to the plain floor (pinned).

Implemented: engine.floor_with_doors_dump.
Tests: engine 62/62 (new test_floor_with_doors:
dump shape, type2 first-opaque pixel
(25,52,12,255) at spawn+(9,0) differing from
floor, type1 point == floor pixel, (10,10)
floor intact), sdl 17/17 (new
test_floor_with_doors: native PPM same pixel),
assets 229/229, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_423890 kind->template table
(0x17 resolution, in-memory templates?),
spawned sprite animation/open-close behaviour,
door lookup fields[1]/[3] targets, spawn
point vs sprite anchor (builder passes the
point struct; frame anchor not subtracted
here — sseq1192 anchor unknown in this path).

## 5g3. Slice 187 results (combined floor composition)

_blit_roofs/_blit_doors extracted from the
slice-183/186 dumps (behaviour unchanged,
their tests pin parity).
engine.combined_floor_dump(map, stdres,
segment=0, room_color=yellow): floor ->
roofs (segment) -> doors -> room outlines
LAST (debug overlay on top). segment<0
ValueError. Probed Map1 layering: outline
vertex (1820,183) yellow over roof0's rect,
roof probe (1694,130)=(16,24,33), door probe
(663,913)=(25,52,12), floor (10,10) intact.

Implemented: _blit_roofs/_blit_doors helpers;
engine.combined_floor_dump.
Tests: engine 63/63 (new test_combined_floor:
all four layer pixels, seg1 differs at roof
probe, seg-1 ValueError; slice-183/184/186
tests unchanged green after refactor), sdl
18/18 (new test_floor_combined: same four
pixels in PPM), assets 229/229, viewer 6/6,
blk0 17/17.
UNVERIFIED: binary render order of
floor/roofs/doors/sprites (combined order is
our composition choice), roof segment choice
(slice 184 seam), door kind 0x17 resolution,
session_spec adoption of combined floor
(callers pass floor_path; live-session test
still uses plain floor dump).

## 5g4. Slice 188 results (combined floor in live sessions)

session_spec gains floor_dump=None: when given
(combined_floor_dump output), bytes are written
to dump_dir/floor.rgba and that path feeds the
floor directive; default (None) preserves the
slice-178 caller-floor_path behaviour verbatim.
Live sessions now render the composed floor
(roofs+doors+outlines under entity sprites).

Implemented: session_spec floor_dump param.
Tests: engine 64/64 (new test_session_spec_floor_dump:
default verbatim path; floor_dump written +
line uses it), sdl 19/19 (new
test_live_session_combined: 1-frame FIFO
session over combined floor — outline vertex
yellow, roof (16,24,33), door (25,52,12),
floor (82,57,24), Dexter frame-idx1 sprite at
post-step dst), assets 229/229, viewer 6/6,
blk0 17/17.
UNVERIFIED: per-frame floor regeneration cost
(combined dump rebuilt by caller per session;
16MB write per spec call when floor_dump
passed every frame), binary render order,
visible-window session pacing.

## 5g5. Slice 189 results (door kind resolution corrected)

SUPERSEDES the slice-186 resolution path
(sprt id == kind): traced FUN_423890 ->
FUN_423658 (resource find type 'pobj' by kind
id) -> FUN_423344 (spawn ctor copies the 0xac
template bytes; reads template+0x8c word as
sprt lookup key for FUN_445244).
assets.parse_pobj: 172B template, sprt_id =
word70 @+0x8c (all 72 shipped pobjs reference
existing sprt ids), words retained.
Kinds: 0x17 -> pobj23 -> sprt10030 -> sseq10031
(sheet10030, 23x65, anchor 11,65); 0x18 ->
pobj24 -> sprt10033 -> sseq10034 (sheet10033,
23x65, anchor 11,65).
_blit_doors rewritten: kind -> pobj -> sprt ->
sseq first frame, blitted at spawn point
MINUS seq anchor (viewer parity). BOTH door
types now draw (slice-186 type2 pixel was the
wrong sprite: sprt24/sseq1192 instead of
sprt10033/sseq10034; corrected expectations:
type2 first-opaque (53,52,28) at spawn-anchor
+(8,0); type1 likewise resolved and drawn).

Implemented: assets.Pobj/parse_pobj;
_blit_doors chain rewrite (floor_with_doors_dump
+ combined_floor_dump inherit).
Tests: assets 230/230 (TestDoorFields +
test_parse_pobj: sprt ids 10030/10033, 86
words, all-72 survey, length validation),
engine 64/64 (test_floor_with_doors rewritten:
dynamic chain expectations for BOTH types;
test_combined_floor door pixel updated),
sdl 19/19 (door/combined/session door pixels
updated to (651,848)==(53,52,28)), viewer 6/6,
blk0 17/17.
UNVERIFIED: spawn anchor subtraction in the
binary renderer (viewer parity assumed),
template words beyond +0x8c (names/text head,
word71/73/74 sprt-id neighbours), FUN_445244
lookup internals, door sprite animation
(frame advance for spawned door sprites).

## 5g6. Slice 190 results (roof primary sprite selection traced)

Roof binary paths located via the 'roof'
fourcc (0x666f6f72) immediates @0x4110a4/
0x4111c5 (both parse a "DR##"-style unit name
dword into a numeric roof id: 10*tens+ones,
then FUN_44334c find type 'roof'):
- Path 1 (FUN_411068): loads cbmp by
  sprite_ids[0] (word0 of the roof payload)
  via FUN_440db8 — segment 0 is the primary
  roof sprite, unconditionally on this path.
- Path 2 (FUN_411170): gated on unit word
  +0xa8 != 0; loads TWO cbmps selected by
  unit word +0x9a indexing into the id words
  (stack-offset arithmetic partly ambiguous);
  state semantics UNVERIFIED.
assets.roof_sprite_id(roof, segment=0):
segment<0 ValueError; past-end None; else
sprite_ids[segment]. _blit_roofs now resolves
through it (behaviour unchanged; slice-183/184
tests pin parity).

Implemented: assets.roof_sprite_id;
_blit_roofs uses it.
Tests: assets 231/231 (new TestRoofSpriteId:
seg0=5101/seg5=5601/seg6=None/seg-1 ValueError;
real Map1 32 roofs all 6 ids, primary 5101),
engine 64/64, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: path-2 selection arithmetic
(+0x9a state word indexing, second cbmp
choice), which path the renderer takes per
roof/unit state, segment meaning (damage/
orientation variants by pixel diff), roof
record fields beyond ids/x/y (none — 16B
fully consumed by ids+x+y).

## 5g7. Slice 191 results (roof path-2 selection arithmetic)

FUN_411170 traced: gate word[obj+0xa8]!=0;
name-id parse + 'roof' find as path 1; then
eax = dword[obj+0x9a] (unit state, compared
against 3 in neighbouring code @0x411710;
writers movw $1 @0x40eadc, movl $0 sites);
bx = word[payload + 2*state + 2] =
sprite_ids[state+1]; cx = word[payload+10] =
sprite_ids[5]; both loaded via FUN_440db8,
used via FUN_421768, obj+0xa6 := 0 on exit
(path 1 FUN_411068 sets +0xa6 := 1).
assets.roof_state_sprite_ids(roof, state):
per-slot bounds (-> None), state<0 ValueError.
Note payload+10 is sprite_ids[5], NOT x
(x/y are words 6/7 at +12/+14).

Implemented: assets.roof_state_sprite_ids.
Tests: assets 232/232 (TestRoofSpriteId gains
state pins: 0->(5201,5601), 3->(5501,5601),
4->(5601,5601), 5->(None,5601), -1 ValueError,
short-list second slot None), engine 64/64,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: which path (1 vs 2) the renderer
takes per unit state (+0xa6/+0xa8 gate
semantics), meaning of the state dword values
beyond 0..3 comparisons, the two loads'
draw compositing (FUN_421768 roles),
floor_with_roofs_dump segment choice remains
caller seam (default 0 = path-1 primary).

## 5g8. Slice 192 results (roof path gate/outcome fields)

Unit fields (getters @0x4112a4 a6, @0x4112b4 a8,
@0x4112ac aa, @0x4112bc ac; state dword +0x9a
getter @0x41163c, incremented @0x411644 while
<4 signed):
- FUN_411068 (primary): find fail @0x4110bc and
  cbmp-load fail @0x4110f6 return 0 writing
  nothing; success clears +0xac (@0x411109),
  branches on old +0xaa, sets +0xa6=1
  (@0x41115c), returns 1.
- Init caller @0x40fb21: primary ok -> +0xa8=1
  (@0x40fb2b, the path-2 gate); fail -> +0xaa=1
  (@0x40fb36).
- FUN_411170 (secondary): +0xa8==0 gate returns
  1 early writing nothing; find/load failures
  (@0x4111e5/@0x41122d/@0x411255) write nothing;
  only full success sets +0xa6=0 (@0x41128e).
  So +0xa6 toggles: 1 after primary, 0 after
  secondary — a last-loaded-path / dirty flag.
- Call sites invoking path 2 (same-object):
  @0x411631 after +0x9a store iff a6==0 (a6 read
  BEFORE the store @0x41161d); @0x410cad/
  @0x410cf7 iff a6!=0 (then +0xaa=1); branch B
  @0x43d55b iff state!=0 and aa!=0 and a6==0,
  then primary+secondary in that order.
  Cross-object branch A @0x43d537 (condition on
  one unit, loads on another) pairing UNVERIFIED.
assets.roof_primary_fields/roof_init_fields/
roof_secondary_fields return the field-write
dicts; assets.roof_path2_invoked(a6,aa,state,
site) models the three same-object sites
("state_set"/"cond"/"branch_b"), unknown site
ValueError.

Tests: assets 234/234 (TestRoofSpriteId gains
gate-field + predicate pins), engine 64/64,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: branch-A cross-object pairing,
the two loads' draw compositing (FUN_421768 /
FUN_42183c / FUN_441974 roles, old-aa branch in
FUN_411068), +0xaa/+0xac semantics beyond the
writes above, renderer path choice per frame
(which site fires when), floor_with_roofs_dump
segment choice remains caller seam.

## 5g9. Slice 193 results (FUN_445244 sprt lookup + node builder)

FUN_445244 traced: FUN_44334c find type 'sprt'
(0x74727073) by key dx; miss -> ret 0
(@0x44526e). On hit packs a header via
FUN_44b0b0 (pack4_words): source is the out
struct when ebx-entry present (@0x445278) else
the found entry (@0x44528a); dx = movswl
word0, bx = dword0 sar $16 (@0x4452a2), cx=1,
stack=1. Third builder arg = word[entry+8]
&0xffff (@0x4452ae); entry released via
FUN_443540 before return (@0x4452eb).
FUN_4450ac (0xf8 pool node, pool 0x471670):
alloc fail -> delay ret 0; +0x1a = arg2 or
0x448114; arg3 bit2 set -> +0x16=entry_word4,
+0x14=word4-packed_word1 (word[buf+2]),
else +0x16=0/+0x14=word4; +0x18=arg3 low word;
+0x34 = arg1 or 0x445234; +0x48 = arg3 bit1;
+0xf4=0x78ae; FUN_445a70 registration (only
when handle nonzero) nonzero -> ret 0;
FUN_44668c always, FUN_44671c iff bit2 clear.
assets.sprt_lookup_pack + sprt_node_fields
model these pure decisions (constants
SPRT_NODE_DEFAULT_448114/445234/MAGIC).

Tests: assets 236/236 (TestSprtLookup445244:
miss, 'sprt' pack (0x7073,0x7472,1,1), sign
extension, node defaults/bit branches/
register paths), engine 64/64, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: out_word6 source in the
out==0 branch (@0x4452d0 reads word[out+6]
via saved ebx — caller always passes out in
traced sites?), FUN_445a70 registration
internals, FUN_44668c/44671c init effects,
pool reuse/node lifecycle, copy8 target
fields beyond +0x64 link.

## 5g10. Slice 194 results (door sprite animation frames)

Door sseqs 10031/10034 programs decode to
frame0, set_variant 232, frames1-4, end
(delay 100; sheets stack 5 distinct 23x65
frames vertically, frame_pos 0..5 probed:
5 unique digests). Spawned sprites tick via
the generic sseq interpreter (@0x446300) in
the binary; our tick-rate source is the sseq
header delay (placements parity).
assets.sseq_display_frames(events): frame
indices until ("end",), variant/delay ops
skipped, seek/restart loops NOT modelled.
_blit_doors gains elapsed_ms=0: per-sseq
display frames + delay (seq.delay or 100),
frame_pos = frames[animation_frame_index(
delay, elapsed, len)] with wrap, cached per
(sseq, frame_pos); elapsed 0 reproduces the
slice-186/189 first-frame dumps byte-exact.
floor_with_doors_dump/combined_floor_dump
pass elapsed_ms through (default 0).

Tests: assets 236/236 (sseq_display_frames
pins added to synthetic sseq test), engine
65/65 (new test_door_animation_frames:
dumps differ at 100ms, wrap-equal at 500ms,
dynamic frame-1 pixel discriminates), sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: binary per-sprite tick driver
for spawned door sprites (which caller
advances their program timers, real ms per
tick), set_variant 232 effect on the
displayed sheet, seek/restart programs in
door contexts (none in shipped door sseqs).

## 5g11. Slice 195 results (role-variant sprite selection)

Binary chain traced: spawn FUN_41451c reads
lply role word @+8 (@0x414564); roles 8/9 ->
variant = FUN_43fa07() idiv 8 remainder
(C sign-of-dividend semantics, @0x414574-
0x414585), else variant = role word verbatim
(u16 mov). Variant pushed as ctor arg
(@0x4145d8), ctor stores it to unit+0xfa
(@0x413d11 mov [esp+0x3c]->0xfa(%esi)) and
fields0 to +0x10/+0x12 (@0x413d1b-413d23);
sseq key = 1000 + 8*word[+0x12] + word[+0xfa]
(@0x413ded-413e01), registered via FUN_445a70.
assets.spawn_variant(role, rand=0) models the
rule; spawn_sseq_id now uses it (roles 8/9
deterministic seam variant 0; role>=10 now
verbatim instead of flattened to 0).
engine.Entity gains role (lply @8 in
load_level, sgpl @78 in load_save);
sprite_placements/sprite_animation_placements
select sseq by ent.role instead of variant 0.

Tests: assets 236/236 (spawn_variant pins:
verbatim 3/10, idiv-8 remainders incl
negative, spawn_sseq_id role10), engine
66/66 (new test_role_variant_placements:
load_level roles match lply census; cloned
entity role3 sid = role0 sid+3; role9 seam
equals base), sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_43fa07 random source
(per-spawn fresh roll in binary; engine
placements use deterministic 0 seam for
roles 8/9), sgpl-role spawn parity (save
loader path not traced), +0xfa later
mutations (many writers — variant word
doubles as general unit state after spawn).

## 5g12. Slice 196 results (FUN_41099c frontier select + walk)

The slice-89 model covered FUN_410a08's
decision stages only; its frontier search
FUN_41099c is a recursive selector over
search nodes {+0 cost dword, +4 state word,
+6 graph-node ptr (word+0xa4 visited over the
[0x464484] walk), +0x12..+0x2e eight child
slots; node alloc 0x32 @0x41067d}:
- state==0: signed cost < *best (@0x4109ac
  jge): visited_a4 -> state:=1 (@0x4109bd),
  ret 0; else *best:=cost, ret node.
  cost>=best -> ret 0 (@0x4109d4).
- state!=0: recurse children in slot order
  (null skipped @0x4109e8), threading *best;
  LAST nonzero child result wins (esi
  overwritten @0x4109f7).
Main loop (@0x410aba): best starts
0x7fffffff; sentinel-unchanged -> cleanup
ret 0; best >= goal-cost [esp+4] (signed
jge @0x410aea) -> walk; selected==0 ->
cleanup ret 0; else expand FUN_410754, loop.
Walk (@0x410b2c): append dword[node+6], follow
dword[node+0xe] parent until root, final
append target dword (@0x410b79); any append
fail -> delay ret 0; success cleanup ret 1.
assets.frontier_select_41099c(node, best)
returns (selected|None, best_u32, marks);
assets.pathfind_walk_points(chain, target,
fail_at) returns (appended, ok).

Tests: assets 238/238 (TestPathfind410a08
gains frontier pins: sentinel beat, >=best
reject, signed-negative cost, visited mark,
slot-order/last-wins both ways, nesting,
empty; walk pins incl fail_at mid/final/
out-of-range), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_410754 expansion (child
costs/goal-cost updates, graph edges from
[0x464484] nodes +0x9a/+0xa4 semantics),
FUN_410670 initial search node creation,
goal-cost initialisation, replacing the
engine A* seam with this graph search
(needs the map graph builder traced first).

## 5g13. Slice 197 results (search-node create/cleanup; expansion traced)

FUN_410670 traced: alloc 0x32 via FUN_44dc6c
(fail -> delay ret 0 @0x410692); parent child
slot scan i=0..7 signed cmp $8 (@0x4106c1),
first empty slot stores node (@0x4106b8), all
full -> orphan still returned; cost =
cost_add + parent cost (@0x4106ce, u32 wrap);
fields +4 state=0, +0xe parent, +0xa graphnode
arg, +0 cost, +6 point/graphnode.
FUN_4106f8 traced: frees children recursively
(@0x410704), scans parent slots cmp $8
(@0x41073a): found -> slot:=0 + free
(@0x41072d/410748); not found -> NOT freed
(leak, ret @0x41074d); no parent -> free
directly (@0x410746).
FUN_410754 expansion traced (NOT modelled):
state:=1 + graphnode+0xa4:=1 (@0x41076a/73);
links list at graphnode+0x44 (null -> ret);
per neighbor: skip if == node+0xa parent
point (@0x4107ae) or FUN_403a4c relation
fails (@0x4107c5); edge cost (FUN_40f80c+1)
*100 + 0x28a + optional extra*100
(@0x410841-41091c); child via FUN_410670;
goal-child (== saved struct point @0x410957)
with signed cost < *out (@0x410963) updates
*out and stores child into current link slot
(@0x41096b). Root call @0x410a88 passes
parent=0, graphnode-arg=0, cost_add=0, point=
[target struct] graphnode ptr.
assets.search_node_create_410670 /
search_node_cleanup_4106f8 model the pure
decisions (SEARCH_NODE_SIZE=0x32).

Tests: assets 240/240 (create: alloc fail,
root, slot-with-hole + u32 wrap, full-parent
orphan; cleanup: no-parent/found/not-found),
engine 66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_410754 cost terms
(FUN_40f80c distance, FUN_403a54/FUN_403a4c
scorers/relations, the 0x28a turn/heuristic
constant, goal-slot overwrite semantics),
graph builder populating [0x464484] nodes
(+0xa4 visited, +0x44 links, +0xc edge lists),
allocator zeroing of uninitialised child
slots, engine A* seam replacement.

## 5g14. Slice 198 results (FUN_40f80c distance + expansion cost)

FUN_40f80c traced: dx = u16 word[a] -
u16 word[d], dy likewise word[+2] (zero-
extended movs @0x40f815-0x40f828); squares and
sum 32-bit wrap; fild signed / fsqrt /
fistpll (@0x40f839-0x40f844) truncates toward
zero (call FUN_451dfa between is a float
helper, semantics UNVERIFIED); wrapped-
negative sum -> NaN -> fistpll low dword 0.
Sibling FUN_40f850 returns the wrapped sum
as signed i32 (no sqrt) — previously only a
caller seam in order/retaliation helpers.
FUN_410754 child cost assembly: ebp =
(40f80c+1)*100 (@0x410849-41084a); variant A
adds FUN_403a54 scorer (@0x41088c), both add
(40f80c+1)*100 (@0x4108b9/4108ea) + 0x28a
(@0x4108f3) into ebp; optional extra
(40f80c+1)*100 when link point == saved
struct point (@0x410904). FUN_40bdc helper
in one branch UNVERIFIED.
assets.point_words_dist2_40f850 /
point_words_dist_40f80c / pathfind_expand_
child_cost model these (d1/d2/d3/scorer are
caller seams for the three distinct point
pairs + FUN_403a54).

Tests: assets 242/242 (distances: 3-4-5,
truncation, u16 masking, wrap-negative pair;
expand cost arithmetic incl optional term),
engine 66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_451dfa float helper effect
(expected no-op/rounding-mode), which point
pairs feed d1/d2/d3 in each expansion branch
(link/entry struct offsets — caller seams
here), FUN_403a54 scorer internals (s99
partial), FUN_40bdc branch, the 0x28a
constant's meaning (turn penalty?).

## 5g15. Slice 199 results (FUN_410754 neighbor decisions)

FUN_403a54 is a bare vtable dispatch
(call dword[obj+0x70] @0x403a57) — the
expansion "scorer" is per-class virtuals, no
scalar formula to model (already abstracted
as seam in slice 99).
FUN_410754 per-neighbor decision order traced
and modelled as expand_neighbor_decision:
entry sets node state=1 and graphnode+0xa4=1
(@0x41076a/73), links=dword[graphnode+0x44]
null -> return (expand_start_410754); per
neighbor: nbr==node+0xa parent-point skip
(@0x4107ae) -> relation skip unless nbr ==
saved bypass point (FUN_403a4c @0x4107b7) ->
find-in-nbr-list walk (d1 uses found/last
entry point; empty-list stale slot @0x41083a
UNVERIFIED) -> nbr+0xc null skip (@0x410858)
-> first-entry visited (+0xa4) skip
(@0x410868) -> child cost (scorer only in
target variant @0x410884; d3 extra iff link
point == goal struct point @0x410904) ->
goal update iff link==goal and signed cost
< *out (@0x410957-965), storing child into
the current link slot (@0x41096b). Two saved
struct points (relation bypass @[esp+0x4c]
frame slot vs goal @[esp+0x18]) are separate
seam params.

Tests: assets 243/243 (expand_start both
ways; decision: parent/relation/bypass/
no-list/visited skips in order, plain child
cost, target scorer, d3+goal update, goal
signed-bound reject), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_403a4c relation internals,
vtable +0x70 scorer implementations per
class, FUN_40bdc branch (@0x41080a, alternate
entry-find when node+0xa != 0), empty-list
stale found-entry slot, link-slot overwrite
consequences for later searches, graph
builder ([0x464484] nodes/links/edge lists).

## 5g16. Slice 200 results ([0x464484] master unit list queries)

[0x464484] has exactly 8 references, all
loads — no direct store exists in Ei.exe, so
the head is set through an alias/pool path
(quirk noted; FUN_410a08 walks wrappers
[wrap]=unit,[wrap+4]=next clearing word+0xa4
@0x410a5b). The list is the master UNIT list:
- FUN_40fc90 find: first unit with
  FUN_44b1f8(unit+0x2c,q)!=0 and
  FUN_4520b8(unit+0x24 field,q2)!=0.
- FUN_40fcd8 collect, two passes: pass1
  aa==0 (word+0xaa) and a8!=0 (getter
  FUN_4112b4) and FUN_40fbe0!=0 -> out=
  dword[unit+0x28]; pass2 NOT(aa==0,a8!=0)
  and FUN_40fbc0!=0 -> return, out 0.
- FUN_4117f4 count: signed dword+0x9a >=
  query (jg-skip @0x411806).
- FUN_4117c4: signed dword+0x9e > 0 units
  get FUN_4116fc(unit, -[0x464478]).
- FUN_41181c: word+0xa2 != 0 zeroed, then
  query unit +0xa2 := 1 (@0x411848).
Modelled purely: find_unit_40fc90,
collect_unit_40fcd8, count_units_state9a_ge,
units_state9e_positive, clear_a2_indices
(seam booleans/fields supplied by callers).

Tests: assets 244/244 (find first-both/empty;
collect pass1 value28, pass2 fallback order,
exhausted; signed count incl -1<0; 9e>0
selection; a2 u16-masked set), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: who writes [0x464484] (alias
store not located in 8 refs), graph-node
fields (+0x44 links, +0xc edge lists, +0x9a/
+0x9e/+0xa2 unit semantics) population —
the "graph" the search expands is this unit
list plus per-unit link lists, builder still
untraced, FUN_44b1f8/FUN_4520b8/FUN_40fbe0/
FUN_40fbc0/FUN_4116fc internals.

## 5g17. Slice 201 results (rect containment + collect predicates)

FUN_44b1f8 traced: rect {x0,y0,w,h} words vs
point words; lower bounds 16-bit jl compares
(@0x44b1fd x, @0x44b218 y — signed-16 on raw
words), upper bounds 32-bit signed via
movswl/sar16 (@0x44b205-0x44b232): inside iff
x0 <= px < x0+w and y0 <= py < y0+h in s16
arithmetic.
FUN_40fbe0: rect at unit+0x34 (@0x40fbe6);
FUN_40fbc0: rect at unit+0x2c (@0x40fbc6);
both short-circuit (ax==0 je ret @0x40fbf1/
0x40fbd1) then FUN_4520b8(dword[unit+0x28] /
+0x24, query) — head traced: polygon vertex
loop (count word@[poly], sar16 vertex words,
edge-crossing compares @0x4520e6+) =
point-in-polygon, seam here (our
point_in_polygon equivalence UNVERIFIED).
FUN_403a4c is likewise bare vtable dispatch
(call [obj+0x68] @0x403a4f): relation and
scorer are per-class virtuals — concrete
implementations live in class vtables.
assets.rect_contains_44b1f8 /
unit_query_40fbe0 model the rect + AND seams.

Tests: assets 245/245 (rect corners/edges,
negative-origin u16 words, zero-width;
unit_query AND table), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4520b8 vs point_in_polygon
equivalence (boundary rules), per-class
+0x68/+0x70 virtual implementations (vtable
owners not yet located), unit rect fields
(+0x2c/+0x34) population, graph link/edge
list builders (+0x44/+0xc).

## 5g18. Slice 202 results (FUN_4520b8 polygon containment)

FUN_4520b8 transliterated: poly header word@0
= count n (re-read each iteration @0x4521d7),
vertices (first,second) word pairs stride 4
from +2. Per edge i (a=prev vertex (last for
i=0), cur=vertex i, b=next): X1/X2 = second
coords of a/cur, Y1/Y2 = first coords, PV =
s16(point.second), PX = s16(point.first).
X1==X2 -> skip (@0x45211d). Compute iff PV in
[min(X1,X2), max(X1,X2)] inclusive — branch
lattice @0x45212a-45213d (jg X1>PV / jge
X2>=PV / jg X2>PV skip / jl X1<PV skip; X1==PV
always computes). If X2==PV: proceed only
when (X1<PV) == (PV > b.second) (setl/setg
@0x45214a-452168; cmp [esp+4],%esi setg).
Threshold = Y1 + trunc_idiv
((Y2-Y1)*(PV-X1), X2-X1) (@0x45216a-452191);
count++ iff thresh > PX (jle-skip @0x45219e).
Return count&1 (@0x4521e2). Diverges from the
float point_in_polygon on trunc cases (pin:
triangle [(5,0),(6,3),(9,0)] pt (5,1) ->
binary True, float False) and on the X2==PV
vertex gate (pins: [(0,0),(10,10),(10,0)] pt
(5,10) -> False (gate proceeds, 2 counts);
square vertex (10,10) -> False (gate blocks);
inclusive-min [(6,5),(0,10),(0,5)] pt (3,5)
-> True).
assets.polygon_contains_4520b8(poly, pt)
models it on raw word pairs (s16 via _s16).

Tests: assets 246/246 (square inside/outside/
vertex/edges, empty/singleton, trunc-divergence
vs point_in_polygon, X2==PV gate), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
OPERATOR DIRECTION (round 201): chase every
corner toward a 1:1 decomp — documented seams
are debts to retrace, not acceptable shortcuts.
UNVERIFIED: vtable +0x68/+0x70 per-class
implementations (owners unlocated), graph
link/edge builders (+0x44/+0xc population,
[0x464484] head store), FUN_4520b8 poly
struct producer (room in-memory layout vs
parse_room points), tick drivers/rates,
FUN_44b1f8 rect field population (+0x2c/+0x34).

## 5g19. Slice 203 results (graph-node builder + dispatch fields)

FUN_403a4c/FUN_403a54 are bare tails through
function-pointer FIELDS dword[node+0x68] /
dword[node+0x70] (@0x403a4f/0x403a57) — not
vtable slots. Unit ctor stores at +0x68/+0x6c
are order/mind results (FUN_40bbb4/FUN_4373d0),
a different struct sharing offsets.
Graph nodes are built by FUN_4036e0 (register
args eax/edx/ecx/ebx + 15 stack args, ret
$0x3c): pool 0x46391c alloc 0x7c (fail -> delay
@0x4036fc); sub-alloc node+0x18 via
FUN_44dc6c(1, bx word) (fail -> delay
@0x40372f); subobj list walk FUN_44e310 (fail
-> delay @0x403775); copies: +0x00=arg_eax,
+0x44=arg_ecx, +0x48..+0x64 = stack args1-8,
+0x68 = arg9 (relation fn), +0x70 = arg10
(scorer fn), +0x6c = arg11, +0x74 = arg12,
word+0x1c = arg13, word+0x42 = arg15,
+0x78 = 0xe817, +0x1e = 0 (@0x4037bb-403823).
Callers of FUN_4036e0 (map loader passing the
fn ptrs) not yet traced; tail list walk at
node+0xc (@0x40382b+) desyncs in objdump.
assets.relation_403a4c_result (ax!=0 seam),
scorer_403a54_result (eax passthrough),
graph_node_build_4036e0 (copy map + alloc
decisions) model the traced parts.

Tests: assets 247/247 (builder field map with
distinct args 101-115, zero-padding, three
alloc-fail paths; dispatch seams incl ax
word-mask), engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
UNVERIFIED: FUN_4036e0 callers (fn-ptr
provenance per node class), arg14 tail use,
node+0xc list walk semantics, concrete
relation/scorer function bodies, graph-node
registration into [0x464484] unit list,
FUN_44e310/FUN_44e1a0 helper semantics.

## 5g20. Slice 204 results (relation/scorer bodies + caller marshalling)

FUN_4036e0 has 3 callers (@0x411d2d,
@0x41313d, @0x43f842). Caller FUN_411cd8
pushes 15 stack args: 12 fn ptrs
[0x411eb8, 0x411ff8, 0x4120d0, 0x411d44,
0x412124, 0x412164, 0x4121a0, 0x4121e0,
0x412254, 0x41225c, 0x411fb8, 0x411f70],
then 3, bx word, cx&0xffff (@0x411cd8-
411d23); ebx=0x1a sub-alloc size, ecx=
0x411d64 (-> node+0x44). So arg9/arg10 fn
ptrs are FUN_412254 (relation) / FUN_41225c
(scorer) for this node class.
Relation FUN_412254 -> FUN_403e20: word
+0x22!=0 (16-bit) -> 0; dword+0x3a!=0 and
FUN_416cd4(other) ax==0 -> 0; dword+0x3e
==0 -> 1; FUN_416734(other)==0 -> 0; kind
compare vs +0x3e: f3e<0x17 unsigned ->
FUN_41cc10()&0xffff, else FUN_41cc90()
&0xffff (sete full-dword equality).
Scorer FUN_41225c: subobj = obj+0x26
(FUN_403de0 lea); 0 -> ret 0; else
200 * dword[subobj+0x10] (FUN_44e708
getter; shift/add chain wraps u32).
Modelled: graph_node_caller_411cd8_args,
relation_412254 (seams for 416cd4/416734/
41cc10/41cc90), scorer_41225c.

Tests: assets 248/248 (relation gates in
order incl 16-bit word22 test, f3a/416cd4,
f3e kinds both ranges, full-dword equality;
scorer 200x incl wrap; caller marshalling
feeds builder f68/f70), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: other two callers' fn sets
(@0x41313d unit-side, @0x43f842),
FUN_416cd4/FUN_416734/FUN_41cc10/
FUN_41cc90 kind-getter internals, remaining
10 fn ptrs of this class (0x411eb8 etc. —
node field virtuals), node+0xc tail walk,
graph registration/link population.

## 5g21. Slice 205 results (remaining builder callers)

Caller FUN_4130e8 (@0x41313d): stack args
[0x4132f0, 0x41344c, 0x413460, 0x413170,
0x412d58, 0x413550, 0x413578, 0x4135a0,
0x4137b4 (relation), 0x4137d4 (scorer),
0x413154, 0x41315c, 2, bx word, cx&0xffff];
ebx=0x48 sub-alloc size, ecx=0x413190.
Caller FUN_43f7f4 (@0x43f842): callee-saved
push ebx/ecx below the 15 args (ret $0x3c
cleans args): [0x43f914, 0x43f9b8, 0x43f9b8,
0x43f858, 0x43f9c0, 0x43f9c4, 0x43f9c4,
0x43f99c, 0x43f9c8 (relation), 0x43f9c0
(scorer), 0x43f9b4, 0x43f9a0, 3, 0, 0];
ebx=8, ecx=0x43f8e4.
Modelled: graph_node_caller_4130e8_args /
graph_node_caller_43f7f4_args (same dict
shape as slice 204's caller).

Tests: assets 249/249 (both callers feed
builder f68/f70 = per-caller relation/scorer,
arg13 = 2/3, alloc sizes 0x48/8, masking),
engine 66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: relation/scorer bodies for the
4137b4/4137d4 and 43f9c8/43f9c0 classes,
remaining ~30 fn ptrs across the three
classes (node field virtuals +0x48..+0x74),
which map/unit kinds use which caller,
node registration into the master list.

## 5g22. Slice 206 results (class-2/3 relation+scorer bodies)

Class-2 relation FUN_4137b4: jmp FUN_403e20
(@0x4137b4) — identical body to class-1
relation (slice 204).
Class-2 scorer FUN_4137d4 (@0x4137d8): base =
dword[[node+0x18]+8]; sub = FUN_403de0(base)
(base+0x26); sub==0 or dword[sub+8]==0 ->
tail(bonus only). Per list entry ([edi+4]
next): ecx=[edi] (entry obj); a1 = FUN_411060
(FUN_41672c(dword[ecx+4])) (getter
dword[obj+0x96] @0x411060); a2 = FUN_411060
(base); esi += 200 + 6*abs32(a1-a2) (cltd/xor/
sub abs @0x41380d); if dword[ecx+8] ecx2!=0:
a3 = FUN_411060(ecx2); esi += 200 +
6*abs32(a3-a2); base = ecx2 (@0x413821-413848).
Tail: kind = FUN_403c00 = dword[node+0x1e]
(@0x403c00); kind>5 unsigned (ja @0x41385b)
-> plain total; else JT @0x4137bc bonus
{0:0, 1:1000, 2:0, 3:500, 4:100, 5:100}
(@0x413865/41386d/413875).
Class-3: relation FUN_43f9c8 = mov $1,/ret
(always True); scorer FUN_43f9c0 = xor
eax/ret (always 0).
Modelled: relation_4137b4 (alias),
scorer_4137d4(items, kind) with seam values
already through FUN_411060, relation_43f9c8,
scorer_43f9c0.

Tests: assets 250/250 (alias equality on
matrix; scorer sums, bonus JT kinds 0-6 +
0xFFFFFFFF unsigned, INT_MIN abs wrap;
class-3 constants), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_41672c internals (already a
seam elsewhere), which node classes the
three callers serve (map objects vs units vs
UI), remaining fn fields (+0x48..+0x74 minus
relation/scorer) per class, graph-node
registration/linking into the master list,
FUN_403c00 kind field (+0x1e) population.

## 5g23. Slice 207 results (kind getters 416cd4/416734/41cc10/41cc90)

FUN_416cd4(obj, mask) traced: edx =
(dword[obj+0xce] | dword[obj+0x98]) &
dword[obj+0xd2] & mask (32-bit ops
@0x416cd9-416cef); sete on edx==mask
(ah cleared). Field offsets +0x98/+0xce/
+0xd2 on the other-object (template/unit
side) — mask-bits population UNVERIFIED.
FUN_416734(obj): dword[obj+0xd6] getter.
FUN_41cc10(obj): sub=dword[obj+0x24];
word[sub+0x22] (upper eax bits dirty,
caller masks &0xffff @0x403e7d).
FUN_41cc90(obj): sub=dword[obj+0x24];
word[sub+0x20] (masked @0x403e68).
Modelled: kind_mask_416cd4, kind_416734,
kind_a_41cc10, kind_b_41cc90 (word values).

Tests: assets 251/251 (mask algebra incl
high-bit and mask-0; getters masking;
relation composition through both kind
branches), engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
UNVERIFIED: field population for +0x98/
+0xce/+0xd2/+0xd6 (which template words
feed them), sub-object at +0x24 kind fields
(+0x20/+0x22) writers, relation other-arg
provenance (ecx in FUN_403e20 = expansion's
saved struct), remaining fn fields.

## 5g24. Slice 208 results (mask/kind field population)

Writers traced:
- Spawn-clone FUN_41a820: after ctor
  FUN_413bd8 marshalling from source unit,
  copies dwords src->dst at +0x1ee, +0x1e2,
  +0x1e6, +0x1ea, +0x1f2, +0xce, +0xd2
  (@0x41a87a-41a8c8), then FUN_414744(dst).
- Template spawn @0x43d995: unit+0xce =
  dword[template+0x28], unit+0xd2 =
  dword[template+0x2c]; template+0xd0 :=
  unit backlink (@0x43d998). Also unit+0xee =
  word[template+0x4e] zero-extended
  (@0x43d9af, outside slice).
- FUN_416a38: plain setter thunk mov
  %edx,0xd6(%eax) (accessor pair with getter
  FUN_416734). Other +0xd6 writers exist
  (@0x41810a, 0x418346, 0x41a016, 0x41a091,
  0x41a91b clearing-on-fail, 0x43ea3c,
  0x445ade) — callers supply values (seams).
Modelled: unit_clone_fields_41a820 (offset
dict copy, CLONE_COPY_OFFSETS), spawn_mask_
fields_43d995, kind_set_416a38.

Tests: assets 252/252 (clone map exact incl
+0x98 exclusion, spawn masks, d6 setter mask,
composed kind_mask gate), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: template struct provenance
(+0x28/+0x2c writers — graph-node builder
fields?), +0xd6 value sources at runtime
writers, +0x98 mask-field population (no
writer in census — set by ctor/template copy
blocks?), sub-object +0x20/+0x22 kind word
writers (@0x41bc51/@0x43db5c sites untraced),
clone ctor marshalling (@0x41a820 pushes).

## 5g25. Slice 209 results (+0xd6 writers, register reshuffle)

FUN_418324: if dword[obj+0xd6]!=0:
FUN_41ca94(obj+0xd6, obj+0xf2)==0 -> +0xd6:=0
(@0x418346); then FUN_41f3e8/FUN_41728c tail.
FUN_4180f8: ungated FUN_41ca94(obj+0xd6, edx)
==0 -> +0xd6:=0 (@0x41810a).
Both collapse to d6_after_check_41ca94.
FUN_445a70 (sprt register): word+0xd0!=0 ->
FUN_445c84 cleanup (@0x445a7c); find 'sseq'
by ebx&0xffff (fail -> FUN_44ad44 path);
flags byte bit1 (@0x445ab2): word+0xd0:=1,
+0xea=edi(ecx entry), shifts +0xa2->+0xd2,
+0xa6->+0xd6, +0xaa->+0xda, +0xb6->+0xde,
+0xba->+0xe2, +0xae->+0xe6, +0xee=stack arg,
word+0xf2=word[+0x6c] (@0x445abd-445b2a);
[srcs <0xba, dests >=0xd0: no aliasing].
+0x98 census: 22 refs — no DWORD register
store; word stores exist (@0x40c13d/40c1d2
mov %cx, imm movw $0/$1 @0x40c17f etc.),
population mostly still untraced.
Modelled: d6_after_check_41ca94,
sprt_register_reshuffle_445a70
(SPRT_REGISTER_SHIFTS).

Tests: assets 253/253 (d6 clear matrix incl
gated-zero; reshuffle map with distinct
values, bit-clear {}, word f2 mask),
engine 66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_41ca94 internals, FUN_445c84
cleanup, FUN_445a70 bit-clear path (@0x445b4e),
+0xd6 remaining writers' value sources,
+0x98 population, sub-object kind words
(+0x20/+0x22 writers @0x41bc51/0x43db5c).

## 5g26. Slice 210 results (FUN_41ca94 checker decision)

FUN_41ca94(x=esi, y=edi) traced: gate1 =
FUN_40fd70([y], &y+4 out, edx=2, ecx=0x5d)
ax @0x41cab1; ax==0 -> delay FUN_44abe0(1,
[0x465550]) @0x41cabb and return its result.
gate1 ok -> gate2 = FUN_41c91c(x, [y], &local,
ecx=0) eax @0x41cad9; eax!=0 -> return it
(@0x41cae0 jne exit). Else deep path:
dword[x+0x4c]!=0 -> FUN_416414([x+0x20]);
FUN_43376c(x); dword[x+0x20]:=0; FUN_445a70
re-register ([x+4], handle ebp, word[x+24sub
+0x26], [x+8], stack flags 0,0 -> reshuffle
bit clear per slice 209); FUN_446874 +
fallback FUN_44684c; FUN_41103c/411060/
4467b4; FUN_422958(9); xor eax ret 0
(@0x41cb62). So nonzero iff gate1&&gate2
(or the delay seam returns nonzero).
Modelled: check_41ca94_nonzero(gate1, gate2,
delay_ret_nonzero=False) — feeds
d6_after_check_41ca94 (slice 209).

Tests: assets 254/254 (decision matrix +
d6 composition both ways), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_40fd70/FUN_41c91c internals
(gate semantics), FUN_44abe0 delay return
value, deep-path callees (416414/43376c/
446874/44684c/41103c/422958) effects,
[y] struct layout (+0 = sprt entry?).

## 5g27. Slice 211 results (checker gates 40fd70/41c91c)

FUN_40fd70 traced: mode (edx)==1 full-register
cmp (@0x40fd7a) -> helper FUN_40fda4 with
ebx=ecx&0xff byte; else helper FUN_40fee4
with pushed 0x7fffffff limit. Checker
FUN_41ca94 passes mode=2 -> second helper
(FUN_4100a8 ax!=0 -> return 1 @0x40ff11;
else maphdr [0x464344] path).
FUN_40fda4: flags = FUN_404d38(...)&0xff &
ebx&0xff (@0x40fdb2-40fdc2); ==0 -> FUN_40f7d0
(out), return 1; else FUN_404e5c==0 -> 0;
FUN_404158 word==0 -> 0; else accumulate out
words (+0x464460/462 globals), return 1
(@0x40fe45-40fe63).
FUN_41c91c: dword[x+0xc]=ebx ([y] stored
@0x41c925); flags=FUN_404d38(y)&0x1d
(@0x41c92c); !=0 -> delay-log FUN_44abe0
ecx=result (@0x41c94f); copy tail via
FUN_404d68 (x+0x20==0 init)/40f7d0/404d08/
40514c/446740/44667c; return ecx (@0x41c9a1)
— ecx zero-init @0x41c92a, tail-clobber
UNVERIFIED.
Modelled: gate1_dispatch_40fd70 (raw
compare), gate1_mode1_40fda4,
gate2_41c91c (bool seams).

Tests: assets 255/255 (dispatch incl
over-wide mode, mode1 return matrix,
gate2 matrix, checker composition),
engine 66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_40fee4 deep path (checker
gate1 actual route — maphdr walk), FUN_404d38
flags semantics, FUN_41c91c tail ecx
clobbering, FUN_40f7d0 out-copy semantics,
globals [0x464460/462/468] population.

## 5g28. Slice 212 results (FUN_40fee4 deep scan skeleton)

FUN_40fee4 (gate1 else-branch, checker mode=2)
traced: first probe FUN_4100a8 ax!=0 -> return
1 (@0x40ff0e-40ff18). Else outer loop
@0x40ff5f: FUN_44b420 packed-rect recompute
ax!=0 -> exit 0 (@0x41009b); counter (caller
pushed 0x7fffffff) decremented, ==0xffffffff
-> exit 0 (@0x40ff73-40ff7f je);
FUN_44b108/FUN_44b2bc fill scan locals.
Inner1: ebp = sar16(word@[esp+0xe]) start;
bound = sar16([esp+0x12])+sar16([esp+0xe]);
while ebp < bound (jl @0x410013): x_limit =
sar16([esp+0x14])+sar16([esp+0x10])-1 stored
[esp+0x1c] (probe arg seam); probe1
FUN_4100a8(ebp,...) ax!=0 -> ret 1
(@0x40fff4); probe2 ax==0 -> ebp++ else
ret 1. Fallthrough: word[esp+0x16] <= 2 signed
(jle @0x410017) -> outer repeat. Inner2:
ebp = sar16([esp+0x10])+1; bound =
sar16([esp+0x10])+sar16([esp+0x14])-1 (jge
outer @0x41003e); x_limit2 =
sar16([esp+0xe])+sar16([esp+0x12])-1; two
probes per ebp (ret 1 @0x41008d on hit).
Modelled: deep_scan_40fee4(counter, y_start,
y_bound, x_start_b, x_bound_b, word16,
pack_check, probe) loop skeleton with oracle
seams for FUN_44b420/FUN_4100a8 rounds.

Tests: assets 256/256 (pack-fail exit,
counter-wrap exit, inner1 probe2 hit,
inner2 probe3/4 hits, word16 outer-repeat
termination, probe call order record),
engine 66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4100a8 cell predicate,
FUN_44b420/44b108/44b2bc packed-rect
recomputation (bounds provenance from
maphdr [0x464344]), why two probes per cell
(different x limits), FUN_404d38 flags.

## 5g29. Slice 213 results (FUN_4100a8 cell predicate)

FUN_4100a8 traced: point built via FUN_40f7e4
(@0x4100b4); flags = FUN_404d38(point) low
byte dl (@0x4100bd-4100c2); caller stack byte
(zero-extended mov al @0x4100c6 from
[esp+0x10]) & flags != 0 -> return 0
(@0x4100ca test jne @0x4100f7). Else
FUN_40511c point transform, then
FUN_40fbc0(graphnode, point) (rect@+0x2c +
polygon@+0x24 sibling of slice 201)
ax==0 -> 0 (@0x4100e5); ok -> FUN_40f7d0
(out copy), return 1 (@0x4100f0).
Modelled: cell_predicate_4100a8(stack_byte,
flags_404d38, query_40fbc0_ok).

Tests: assets 257/257 (veto on shared bit,
disjoint pass, query-fail, byte masking both
sides), engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_404d38 flag semantics (which
bits the stack byte carries from scan callers
— [esp+0x2c] byte @0x40ffc4 etc.),
FUN_40511c transform, FUN_40fbc0 rect/poly
field population, FUN_40fee4 packed-rect
recompute (44b420 family).

## 5g30. Slice 214 results (grid flag read/clear/fill)

FUN_404d38(pt): idx = word[pt+2] * stride +
word[pt] (u16 loads zero-extended, imul/add
32-bit @0x404d42-404d5b; stride = word
[maphdr [0x464344]+4]); byte = [gridbase
[0x45e240] + idx] low byte (mov %al
@0x404d62; upper eax = base residue, callers
use byte). FUN_404d68: byte &= ~dl (not/and
@0x404d93-404d95). FUN_404d9c(pt, bl bits):
rows y0..y0+h-1 (sar16 bounds @0x404de0-404def
jl), idx = stride*row + movswl x0
(@0x404dbd-404dc7); per row writes |= bits
exactly w times (jmp into dec/cmp -1 pre-test
@0x404dcf; negative w never terminates in
binary). Modelled: grid_flag_404d38,
grid_clear_bits_404d68, grid_fill_rect_404d9c
(bytearray grid + stride seams).

Tests: assets 258/258 (index math, u16 x mask,
unsigned-y pin, signed-x0 fill pin, bit clear,
fill rows/cols incl w=0 and h=0, negative-w
ValueError), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: grid allocation/stride source
(maphdr +4 writer), flag bit meanings per
consumer (cell veto byte provenance in scan
callers), FUN_404d9c pt struct producer,
negative-coordinate fill behaviour.

## 5g31. Slice 215 results (packed-rect geometry 44b420 family)

FUN_44b420(a, d) traced: 16-bit jl lower
compares word[a] vs word[d] (@0x44b429) and
word[a+2] vs word[d+2] (@0x44b432); upper
edges via movswl/sar16 sums jg (@0x44b450,
0x44b46f) — returns 1 iff a within d
(inclusive edges). Deep scan uses ax==0 as
its pack-fail exit.
FUN_44b108(rect, dx, bx): x+=dx, y+=bx,
w-=2dx, h-=2bx, low-word stores
(@0x44b10b-44b131).
FUN_44b2bc(a, b): any w/h word zero -> 0
(@0x44b2c5-44b2df); x-overlap inclusive
pixel spans [x, x+w-1] both directions
(jl @0x44b2f4, jg @0x44b301); y likewise
(jl @0x44b31a, jle pass @0x44b327); pass
also memcpy's 8 bytes (@0x44b330, side
effect documented).
Modelled: rect_within_44b420,
rect_inflate_44b108, rects_overlap_44b2bc.

Tests: assets 259/259 (within edges/fails,
inflate +/- and wrap, overlap touch/
disjoint/zero-size/negative-origin),
engine 66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: scan-local rect provenance
([esp] packed rect vs maphdr+[0x464460]
globals), FUN_44b2bc pass memcpy consumer
(ebx out), FUN_44b13c sibling (copy-if-empty
rect @0x44b154), negative-w overlap spans.

## 5g32. Slice 216 results (FUN_44b13c rect union)

FUN_44b13c(dst, src) traced: src w/h both
zero words (cmpw @0x44b142/44b149) -> dst
unchanged; dst w/h both zero -> 8-byte
memcpy src->dst (@0x44b154-44b17b). Else
union: x/y = signed-16 minima (16-bit jl
@0x44b186/44b198); right edge from the
larger-x rect (jle picks src on dst.x<=src.x
@0x44b1a9, via cwtl/movswl); bottom edge
from larger-y rect (jle src on dst.y<=src.y
@0x44b1c8); word stores x/y/w/h (@0x44b1de-
44b1ed). Equal origins therefore take SRC
edges. Modelled: rect_union_44b13c.

Tests: assets 260/260 (empty-src unchanged,
empty-dst copy, symmetric unions, equal-
origin src-edge pin, negative coords,
w=0-but-h!=0 union proceeds), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: scan-local rect provenance
([esp] packed rect in FUN_40fee4 vs
[0x464460] globals), FUN_44b2bc pass-memcpy
consumer, other 44bxxx rect helpers.

## 5g33. Slice 217 results (grid globals assignment)

Census: [0x464344] maphdr + [0x45e240] grid
base have many load sites; assignment sites
traced: grid alloc @0x40487f (size =
word[maphdr+6] * word[maphdr+4], zero-
extended, imul ebp; FUN_44dc20 alloc; store
[0x45e240] unconditional @0x404898 incl 0 on
failure, delay path after test @0x40489d);
teardown @0x404a5b stores 0 to [0x46434c] and
[0x45e240] after FUN_44dc8c frees (@0x404a60/
404a70). Maphdr restore stores
(@0x404df1/404e51/404f64 mov edi/esi ->
[0x464344]) re-store the entry-loaded value
(save/restore around callees).
[0x464460] family: only direct store is
[0x464468] = FUN_404e5c result (@0x40fde3,
slice 211 seam); words at +0/+2/+4 written
via base+offset addressing elsewhere
(static rect struct, producer untraced).
Modelled: grid_alloc_40487f (size+store+
success), grid_teardown_404a5b (zero stores).

Tests: assets 261/261 (size math incl wrap
and masks, fail-store-0, teardown zeros),
engine 66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: maphdr struct population
(+0x464344 producer, +4/+6 stride/dims
writers), [0x464460] static rect writers,
grid byte consumers beyond flag helpers,
FUN_44dc20 allocator semantics.

## 5g34. Slice 218 results (maphdr validation + snapshot)

Loader FUN_4045f4 traced: opens archive
(FUN_443208 -> [0x46434c] handle), finds
'mapd' (0x6470616d) out1 -> [0x464344]
payload pointer (@0x40463a-40464a), then
validates: word[hdr+2] vs caller arg
([esp+0x18]) mismatch -> close + delay(1)
(@0x4046b8-4046d3); word[hdr+0]==0 ->
delay(9) (@0x4046e5-4046f5); then cbmp load
FUN_440db8 + snapshot FUN_443174 overwrites
word[hdr+0]/word[hdr+2] from snapshot locals
(@0x404742/40474e), leaving gw/gh at +4/+6
(the grid stride/size words of slice 217).
Same loader then finds 'rmsk' (0x6b736d72)
-> [0x464350] (@0x404671+).
Modelled: maphdr_check_4046ad (order:
word2 check first), maphdr_snapshot_write.

Tests: assets 262/262 (check order incl
fail1-before-fail9, word masking, snapshot
write/mask), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: expected-word2 caller provenance
([esp+0x18] arg source), FUN_443174 snapshot
contents (cbmp dims?), rmsk struct use,
[0x464460] static-rect writers, maphdr
lifecycle (who resets [0x464344] on unload).

## 5g35. Slice 219 results (FUN_443174 snapshot contents)

FUN_443174 traced (@0x443174): eax=src
node, edx=dst out; ebx=edx, edx=eax,
eax=ebx, call FUN_44b0c8 (8-byte copy,
slice-193 copy8_words). In loader
FUN_4045f4 dst=esp locals (@0x404731),
so snapshot [esp+0..7] = cbmp node head.
Node head pack traced in FUN_440dcc
(FUN_440db8 cbmp-by-id: ebx='cbmp',
id=dx&0xffff; loader passes edx=0
@0x404715): at pack call @0x440e52,
dx=0 (xor @0x440e44), bx=0 (xor
@0x440e3f), cx=sar16(dword[payload+6])
(@0x440e49-440e4d) = sign-extended cbmp
width (payload+6 dword high word;
cbmp width u16@+8), pushed arg =
sar16(dword[payload+8]) (@0x440e41-
440e4c) = sign-extended height;
FUN_44b0b0 stores low words at
node+0,+2,+4,+6. So snapshot words =
(0,0,width,height); loader writes
esp+4/esp+6 -> maphdr words 0/2.
Map1 anchor: cbmp id0 grp166 2752x1472
plain == mapd 2752x1472 (gw172/gh184).
Expected-word2 provenance advanced:
ebx=[esp+0x18] is the rmsk-find out2
dword (*out2 = dword[find_copy+0x12]
@0x44352d-443530 in FUN_44334c tail;
both finds share the lea out2 local).
All 6 shipped maps: rmsk payload len
== mapd height (1472/1664/1664/1664/
1664/1344) — OBSERVED correlation.
Modelled: cbmp_node_head_words_440dcc,
snapshot_words_443174,
maphdr_floor_dims_4045f4.

Tests: assets 263/263 (head words incl
swap + masking/sign pins, snapshot copy
identity+mask, composed dims), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: find-copy struct+0x12
semantics (payload inner size vs
height — rmsk len==height on all 6
maps, mechanism unproved), FUN_44334c
local struct build (@0x4433e6+ miss
path), rmsk struct use beyond the
check, single loader caller surface
(0x41fa84) full context.

## 5g36. Slice 220 results (FUN_44334c find outs +0x12 solved)

FUN_44334c miss path traced (@0x4433e6-
4434f6): local 0x1a-byte struct at esp —
+0x0 type dword (ebp @0x443490), +0x4 id
word (saved ebx @0x443483-443487), +0x6
handle dword (esi @0x4434b0), +0xe payload
buffer ptr (alloc FUN_44dc6c @0x443425),
+0x12 dword = lea -4(%edx) (@0x44347c-
44347f) where edx = located entry TOTAL
size ([esp+0x1c]; file_read result
cmp-equal @0x443460-443466), +0x16 word =
word[buf] with ah zeroed &3 (@0x443493-
44349a), +0x18 word=1 (@0x4434a9). Insert
FUN_44e3b0 (pool) @0x4434b4; on success
node ptr stored +0xa (@0x4434fb), 0x1a
bytes memcpy local->pool buffer
(@0x443509-443510). Tail outs (both hit
path from list-walk node @0x4433ad and
miss path): *out1 = dword[struct+0xe]+4
(@0x44351d-443523; payload ptr, prefix
skipped), *out2 = dword[struct+0x12]
(@0x44352d-443530). So loader expected
word2 = rmsk entry total size - 4 =
rmsk BLK0 payload length (Map1: 1476-4
=1472 = mapd height; entry.size-4 ==
payload_len verified all entries).
Modelled: find_struct_size_44334c,
find_out1_ptr_443515,
find_out2_size_443515,
find_struct_flagword_44334c,
loader_expected_word2_4045f4.

Tests: assets 264/264 (size-4 incl wrap,
out1 +4 incl wrap, out2 identity of
size-4, flagword &3 incl ah-zero pin,
composed check ok/fail1), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44e3b0 pool insert
semantics (node+0xa meaning, buffer
ownership), FUN_44fa50 zeroing helper,
hit-path node list invariants (who
first builds pooled copies), struct
+0x6 handle field consumers, reclaim
FUN_443718 interplay with pooled
structs.

## 5g37. Slice 221 results ([0x464460] static rect writer)

Writer located: FUN_404e5c's first call
@0x404e69-404e6c — eax = unit+0x2c, edx =
edi = dst rect ptr ([0x464460] from caller
@0x40fdd7) -> FUN_4052c8 writes the grid
rect into [0x464460..467]. FUN_4052c8
traced: gx = trunc16(_s16(src.x)) (sar
div-16 idiom @0x4052cf-4052df), gy =
trunc8(_s16(src.y)) (@0x4052e2-4052f4),
right = trunc16(x+w-1), bottom =
trunc8(y+h-1) (@0x4052f8-40532d), gw =
right-gx+1, gh = bottom-gy+1, word stores
(@0x405330-405343). Pixel->cell is /16, /8
(matching gx*16/gy*8). FUN_404e5c then
allocs _s16(w)*_s16(h) bytes (@0x404e71-
404e80, fail -> 0 @0x404ef1) and fills
0xff/0x00 per cell flag&mask (rows
y0..y0+h-1 jl @0x404edd-404eec, w writes
dec pre-test @0x404ed6, idx =
stride_u16*row + movswl x0 @0x404e97-
404eb5); caller stores ptr [0x464468]
(@0x40fde3, pre-existing seam).
Modelled: grid_rect_from_pixel_rect_4052c8,
rect_flag_bitmap_404e5c (None on sign-bit
size alloc-fail seam; negative w raises),
static_rect_bitmap_404e5c.

Tests: assets 265/265 (rect conversion
incl trunc-vs-floor negative pins,
bitmap byte patterns per mask, h=0
empty, negative-w ValueError, composed
static bitmap), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44dc20 alloc(0) verdict
(size-0 bitmap modelled as empty bytes),
FUN_40fee4 scan-local [esp] rect
provenance, FUN_404158 bitmap consumer
semantics beyond gate seam, unit+0x2c
pixel-rect population (s202 query rect
producer), negative-x0 bitmap indexing
(u32 wrap into grid).

## 5g38. Slice 222 results (FUN_40fee4 scan-local rects)

Scan locals traced (@0x40fee4): caller bl
saved [esp+0x2c] (@0x40feee). Bounds rect
packed at local+8 via FUN_44b0b0
(@0x40ff1d-40ff37): cx = sar16(dword[
maphdr+2]) = _s16(gw), pushed arg =
sar16(dword[maphdr+4]) = _s16(gh), dx/bx
zeroed -> (0,0,gw,gh). Cell rect packed
at local+0 (@0x40ff3c-40ff51): dx =
movswl word[pt], bx = sar16(dword[pt]) =
_s16(y), cx=1, arg=1 -> (x,y,1,1). Within
check FUN_44b420(eax=unit+0x2c [esp+0x28]
@0x40ff56-40ff5b, edx=esp cell) @0x40ff65;
nonzero exits 0 (@0x41009b). Flag-byte
provenance RESOLVED: all five FUN_4100a8
probes push the SAME caller byte — initial
(@0x40fefa), inner1 p1 loads [esp+0x2c]
@0x40ffc4 + spill copy orig+0x24 (post-push
mov 0x28(%esp) @0x40ffcb), inner1 p2 loads
spill @0x40ffdb, inner2 p1 loads dl
[esp+0x2c] @0x41005d + spill orig+0x20
(post-push mov 0x24(%esp) @0x410064),
inner2 p2 loads spill @0x410074 —
FUN_4100a8 ret $4 (@0x4100fd) restores esp
between probes.
Modelled: scan_bounds_rect_40fee4,
scan_cell_rect_40fee4,
scan_probe_bytes_40fee4 (5-tuple),
scan_cell_within_40fee4.

Tests: assets 266/266 (bounds gw/gh pins,
cell raw-word pins incl negatives, probe
5-tuple incl byte masking, within
composition), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: caller-byte origin above
FUN_40fd70 (checker cl arg bit meanings;
gate1 mode1 masks same ebx byte
@0x40fdb2-40fdc2 — modelled s211 seam),
FUN_44b2bc out-rect (+0x10) row/col bound
arithmetic in inner loops (s212 skeleton
seams remain), counter arg [esp+0x40]
producer beyond fd70 push 0x7fffffff.

## 5g39. Slice 223 results (gate1 caller-byte census)

FUN_40fd70 takes its mask byte from low
ecx (mov %cl,%bl @0x40fd81 mode-1 arm /
@0x40fd96 deep arm). Full call-site census
(12 sites, all mode edx=2): immediates
0x1d at 0x40a476/0x40a598/0x414161/
0x41866d/0x41c88e/0x427f30/0x428051, 0x5f
at 0x40c349/0x40c582, 0x5d at checker
0x41cab1 (mov $0x5d,%ecx @0x41caa1), 0x09
at 0x42350c, 0x1d at 0x423eea (mov $0x1d,%ecx
@0x423eba with no ecx clobber to the call —
R1-proved; first census window was too
narrow).
Same bytes gate the mode-1 path (FUN_40fda4
masks ebx&0xff vs flag @0x40fdb2-40fdc2).
Modelled: GATE1_CALLER_BYTES_40FD70 (12
sites), gate1_caller_byte_40fd70 (ecx&0xff),
gate1_site_byte_40fd70 (KeyError unknown).

Tests: assets 267/267 (entry masking,
site bytes incl checker 0x5d, census size
12, KeyError pin, composed scan probes),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: per-bit
flag meanings (which grid bits 0x1d/0x5f/
0x5d/0x09 veto at which sites), FUN_40fda4
mode-1 caller sites (none found in census
— mode always 2 at shipped sites?).

## 5g40. Slice 224 results (FUN_40fee4 inner probe points)

Inflate traced (@0x40ff85-40ff8e): FUN_44b108
(edx=ebx=-1) in place on the esp cell rect
-> (x-1,y-1,w+2,h+2); overlap FUN_44b2bc
copies it to out rect [+0x10] (@0x40ff93-
40ff9d). Inner1 traced: ebp starts
_s16(out.x) (sar16 dword[esp+0xe]
@0x40ffa2), bound _s16(out.x)+_s16(out.w)
(jl @0x410003-410015); per column probes
(x, _s16(out.y)) edx @0x40ffb3->call
@0x40ffd1 and (x, y+h-1) bound [esp+0x1c]
@0x40ffab-40ffbc -> edx @0x40ffdf call
@0x40ffea. Inner2 traced: gate cmpw $2,
word[esp+0x16] (out.h) jle skip
(@0x410017-41001d); ebp = _s16(out.y)+1
(@0x410023-41002a), bound y+h-1 jge exit
(@0x41002b-41003e); per row probes (out.x,
y) eax @0x410044 @0x41006a and (x+w-1, y)
bound [esp+0x18] @0x410044-410055 eax
@0x410078 @0x410083. Counter traced:
[esp+0x40] dec/cmp $0xffffffff je exit-0
(@0x40ff73-40ff7f).
Modelled: scan_inflated_rect_40fee4,
scan_inner1_points_40fee4,
scan_inner2_points_40fee4 (h<=2 gate),
scan_counter_step_40fee4. The slice-212
deep_scan skeleton keeps its abstract
y/x naming; concrete points feed its
probe seam.

Tests: assets 268/268 (3x3 neighborhood
points in probe order, h-gate empties,
h=5 rows, negative-origin signed points,
counter steps incl exhaustion), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44b2bc pass-memcpy
consumer beyond out-rect fields used
here, outer-loop re-pack after inner2
exhaustion (pack_check seam remains),
per-bit flag meanings, FUN_44dc20
alloc(0) verdict (slice 221 seam).

## 5g41. Slice 225 results (FUN_44e3b0 pool insert)

FUN_44e3b0 traced: list head {+0 flags
byte, +4 elem size, +8 first, +0xc last,
+0x10 count}; 12B node {+0 buf, +4 next,
+8 prev}. Node source: [0x472690]!=0 ->
pooled recycle (unlink [0x472688] from
pool head 0x472680 via FUN_44e640);
else FUN_44dc20(0xc). Empty: first:=node,
prev:=0 (stores @0x44e3e3-44e3f0); else
tail+4:=node, prev:=old tail
(@0x44e422-44e42e); last:=node, next:=0,
count++ (@0x44e431-44e43b); alloc 0 ->
return 0. size!=0: elem size stored
@0x44e444; buf via FUN_44eb8c if flags&1
else FUN_44dc6c(1,size) (@0x44e447-44e45c);
node+0:=buf (@0x44e461); buf==0 -> unlink
FUN_44e5a4 + return 0 (@0x44e467-44e476).
size==0: node+0:=0 (@0x44e477). FUN_44e640
unlink traced (prev/next neighbor fixups,
count--, @0x44e646-44e664). Find miss path
consumes node buf as struct-copy dest
(slice 220).
Modelled: pool_insert_44e3b0 (field
assignments incl net unlink-on-buf-fail),
pool_unlink_44e640.

Tests: assets 269/269 (empty fresh insert,
pool append with prev link, alloc-fail,
buf-fail unlink net, size-0 path, unlink
middle/head/tail/sole), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44eb8c flagged-alloc
semantics, FUN_44e5a4 unlink variant used
on buf-fail (slice 88 modelled — cross-
check pending), pool globals lifecycle
(0x472680/88/90 writers), FUN_44e480
sibling insert path, count consumers.

## 5g42. Slice 226 results (FUN_44eb8c + FUN_44e480)

FUN_44eb8c traced: free-cache list head
[0x46235c]; block size = dword[chunk]
(chunk=[node+0]); skip size<requested
unsigned (jb @0x44eba5); best-fit take if
best==0 or size<best unsigned (jae @0x44ebad
skip) — zero-size best never sticks (best
sentinel). Hit: unlink from cache head
0x462354 (@0x44ebc0-44ebf1), FUN_44e570
recycle, memset 0 payload @0x44ec06,
return chunk+4. Miss: FUN_44dc6c(1,size+4)
(@0x44ec0f-44ec17), payload=chunk+4 with
dword[payload-4]:=size (@0x44ec20-44ec23);
alloc 0 -> return 0.
FUN_44e480 traced: head_first==0 ->
delegate FUN_44e3b0 (@0x44e492). anchor
ebx==0 -> head insert (node+4:=old first,
old+8:=node, first:=node, node+8:=0;
alloc test before stores @0x44e4c9).
anchor!=0 -> after insert (node+4:=anchor,
node+8:=old anchor+8, anchor+8:=node
STORED BEFORE alloc test @0x44e511-44e516
— alloc fail corrupts anchor+8 to 0;
old+4:=node or first:=node). Shared
count++/size-buf tail mirrors FUN_44e3b0
(@0x44e52d-44e568).
Modelled: cache_block_select_44eb8c,
flagged_alloc_fresh_44eb8c,
pool_insert_at_44e480.

Tests: assets 270/270 (best-fit incl
sentinel zero-size pins + unsigned,
fresh alloc header/payload + fail,
delegate/head/after inserts incl tail-
anchor and alloc-fail corruption pins),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_44e570 recycle semantics
in hit path, cache insertion site (who
frees blocks into [0x46235c] cache —
free-side counterpart), FUN_44dc6c
zeroing alloc details, memset call
44fa50 size arg register (ebx=ecx
assumed from @0x44ec00-44ec06 shuffle).

## 5g43. Slice 227 results (free-side cache return)

Cache globals census: [0x462354] head struct
refs only at 44e5ec/44e6b1/44eb68 (insert
calls into cache) + 44eb94/44ebc0/44ebd6
(alloc walk/unlink in FUN_44eb8c).
FUN_44eb64 traced: insert size-0 node into
cache head (@0x44eb68-44eb6f); ok ->
dword[node]:=ptr-4 (@0x44eb7d); fail ->
FUN_44dc8c(ptr-4) (@0x44eb82).
FUN_44e5a4 traced: guards count==0 -> 0
(@0x44e5b5); prev8==0 && next4==0 &&
count>1 -> 0 (jbe @0x44e5c4 jumps to unlink
for count<=1 — sole node proceeds;
R1 caught my inverted first reading);
unlink fixups
(@0x44e5cd-44e5e2); dispose by flags byte:
&1 -> cache_return(FUN_44e3b0 into
0x462354 + [node]:=buf-4; insert fail ->
free chunk) (@0x44e5e5-44e605); &4 (no &1)
-> skip free (@0x44e609-44e60c); else
FUN_44dc8c(buf) (@0x44e60e-44e610); node
zeroed + recycled FUN_44e570 pool,
count--, return 1 (@0x44e615-44e63f).
FUN_44e688 clear-walk uses same flagged
cache-return per node (@0x44e6b1-44e6ce).
Modelled: cache_return_44eb64,
list_remove_44e5a4.

Tests: assets 271/271 (cache chunk/dispose
both branches, sole-node-proceeds + isolated-
node/count-0 refusals,
middle/head/tail unlink, flagged cache vs
free-chunk, free-buf, flags&4 none),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_44e570 pool recycle link
fields (slice 225 pool head consumers),
FUN_44e688 clear-walk tail (callback
path + node recycle per node), head-flags
producers (which lists carry &1/&4),
FUN_44dc8c free semantics.

## 5g44. Slice 228 results (FUN_44e570 pool recycle)

Pool globals resolved: head struct at
0x472680 {+8 first=[0x472688], +0xc last=
[0x47268c], +0x10 count=[0x472690]} — the
slice-225 "pool_enabled" tests are count!=0
(pool nonempty), not a toggle.
FUN_44e570 traced: first==0 -> first:=node,
node+8:=0 (@0x44e57b-44e580); else
last+4:=node, node+8:=old last
(@0x44e585-44e590); last:=node, node+4:=0,
count++ (@0x44e593-44e59d). FUN_44ead0
traced: same assignments via globals
directly (@0x44ead5-44eb0b). FUN_44eb14
traced: count==0 -> fresh FUN_44dc20(0xc)
(@0x44eb17-44eb1e je 0x44eb55); else pop
first with unlink fixups + count--
(@0x44eb20-44eb4e).
Modelled: pool_recycle_44e570,
pool_candidate_44ead0 (delegates),
pool_pop_first_44eb14.

Tests: assets 272/272 (empty/nonempty
recycle, candidate equivalence, pop fresh/
pool/sole), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44e688 clear-walk tail
per-node recycle, pool head flags byte
(+0) producers, cache head 0x462354
flags/count consumers beyond census,
per-bit flag meanings (grid bits).

## 5g45. Slice 229 results (FUN_44e688 clear-walk tail)

Clear-walk traced: loop head @0x44e69b
saves next ([node+4] -> ecx @0x44e69e)
before dispose. Dispose: callback ->
call *[esp](buf) (@0x44e6a3-44e6a7);
flags&1 -> cache return chunk=buf-4
(insert fail -> free chunk @0x44e6c8-
44e6ce); else free buf. NO flags&4 skip
(unlike FUN_44e5a4). Then node recycled
via FUN_44e570(pool,node) @0x44e6d3-
44e6da with NO source-list unlink fixups
(list abandoned); loop while saved
next != 0 (@0x44e6df-44e6e3). Finish:
last:=0, count:=0, first:=[last](=0),
return 1 (@0x44e6e5-44e6f9). Empty entry
(first==0 @0x44e697 je) same finish.
Modelled: list_clear_step_44e688,
list_clear_finish_44e688.

Tests: assets 273/273 (callback/cache/
free-chunk/free-buf dispositions incl
flags&4-still-frees discriminator,
continue flag, finish zeroes),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_44e718 list-to-array
conversion (count<=1 signed gate, buf
array collect + node recycle — probed
head @0x44e718-44e78d), callback
consumers of clear-walk, head-flag
producers (&1/&4 lists), FUN_44e570
recycle when node==pool member already.

## 5g46. Slice 230 results (FUN_44e718 list-to-array)

FUN_44e718 traced: signed gate count<=1 ->
return 1 no-op (@0x44e726-44e729 jle).
Alloc count*4 (@0x44e72f-44e732), fail ->
return 0. Collect bufs walk first via +4
(@0x44e746-44e759); recycle all nodes
FUN_44e570 (@0x44e762-44e775); head
last/count/first zeroed (@0x44e777-44e78d);
FUN_4557c9(array, 4, count) adopt call
(@0x44e794, semantics UNVERIFIED); flags
|= 2 (@0x44e79b-44e7a1); rebuild loop:
FUN_44e3b0(head,0) per element, [node]:=
array[i] (@0x44e7a5-44e7c8); insert fail ->
flags restored, array freed, return 0
(@0x44e7b2-44e7c2); all ok -> flags
restored, array freed, return 1
(@0x44e7d0-44e7d9). Net effect: list
round-trips through an array into fresh
nodes (compaction/normalization).
Modelled: list_to_array_gate_44e718
(signed), list_to_array_alloc_44e718,
list_to_array_rebuild_44e718.

Tests: assets 274/274 (signed gate incl
0x80000000/0xFFFFFFFF noops, alloc size/
fail, rebuild all-ok + mid-fail +
first-fail pins, short-results
ValueError), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4557c9 adopt call
semantics (array registration?), callers
of FUN_44e718 (who triggers conversion),
flags bit1 array-mode consumers, count
mismatch walk (buffers < count reads
past list end in collect walk).

## 5g47. Slice 231 results (FUN_4557c9 = Watcom qsort)

FUN_4557c9 identified as Watcom qsort:
enter-frame library routine, comparator
saved [ebp-0x10] (@0x4557d9, from ecx),
alignment dispatch (@0x4557dc), midpoint
shr (@0x4558e2), element swaps
[edi]<->[ebx] (@0x455870-455876),
comparator call *([ebp-0x10]) (@0x45588c),
insertion thresholds 0x1d/0x2a
(@0x4558f3/455919), recursion stack frame
(@0x4558ad-4558d7). At FUN_44e718 call
site: eax=array, ebx=4 (elem size),
edx=count, ecx=44e718's edx comparator
arg (saved @0x44e71f) (@0x44e786-44e794).
So conversion SORTS collected bufs with
caller comparator between collect and
rebuild. Callers of FUN_44e718 censused:
0x4144b7 head 0x4644cc, 0x41f73e head
0x465bc8, 0x43ed16 head 0x468d9c (eax
immediates; comparator edx flows through
preceding wrapper calls).
Modelled: LIST_TO_ARRAY_CALLERS_44E718,
list_to_array_sort_4557c9,
list_to_array_convert_44e718.

Tests: assets 275/275 (sort orders incl
key comparator, empty/singleton, census
heads + size), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: per-site comparator identity
(edx through FUN_44ddc1/FUN_414744
wrappers), equal-key order (binary
unstable qsort vs Python stable),
qsort threshold paths (>0x1d/>0x2a
insertion sorts), head-global list
producers (0x4644cc/0x465bc8/0x468d9c
writers).

## 5g48. Slice 232 results (per-site comparator identity)

edx preservation proved: FUN_414744 pushes
edx @0x414746, all 6 exits pop it
(@0x41479a/4147da/414826/414846/41489b/
4148b1); FUN_44ddc1 pushes @0x44ddc2,
both exits pop (@0x44ddd9/44ddde). No edx
writes between wrapper returns and
FUN_44e718 calls. Comparators:
- site 0x4144b7 -> 0x413b28: ka/kb =
  word[obj+0xcc] zero-ext; primary u16
  table[0x464afe+2k] differ -> return
  _s16(tbl_b)-_s16(tbl_a) (sar16 dwords
  @0x413b55-413b67, descending); tie ->
  word[obj+0x11a] u16 differ -> return
  fb-fa (@0x413b80-413b91); double tie ->
  FUN_44ee30 strcmp(obj+0x24) seam.
- site 0x41f73e -> 0x41f5bc: return
  zero-ext word[a]-word[b] (@0x41f5bd-
  41f5ce), ascending first word.
- site 0x43ed16 -> 0x43eb84: return
  dword[a+0x94]-dword[b+0x94] signed
  (@0x43eb88-43eb8e), ascending field 94.
Modelled: LIST_TO_ARRAY_COMPARATORS_44E718,
cmp_first_word_41f5bc, cmp_field94_43eb84,
cmp_table_413b28 (name_cmp seam).

Tests: assets 276/276 (census, ascending
first-word, field94 wrap signed, table
descending incl _s16 pin, tie field,
strcmp seam), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: table at 0x464afe contents
(per-cc values — static data, census
pending), FUN_44ee30 strcmp semantics
(case/order), +0xcc/+0x11a/+0x94 field
producers on the sorted objects,
head-global writers (0x4644cc etc.).

## 5g49. Slice 233 results (strcmp + comparator table)

FUN_44ee30 traced: word-at-a-time strcmp —
dword compares (@0x44ee38-44ee9d), zero-byte
detect ((x-0x01010101)&~x&0x80808080) on equal
dwords -> return 0 (@0x44eea4); differing
dword -> byte scan (@0x44eea9-44eec8), first
differing byte normalized via sbb/or $1 to
-1/+1 (@0x44eeca-44eece). Standard unsigned
C strcmp semantics.
Comparator table at 0x464afc: VA RVA 0x64afc
lies in .bss (0x463000+0xfc00) — zero-init,
no file contents. Census: only 4 read sites
(all in comparator 0x413b28); no direct
writers, no pointer constants (0x00464afc/
0x00464afe byte patterns absent from file).
Contents therefore UNVERIFIED (runtime-
populated via undiscovered computed-pointer
writer, or permanently zero — primary
compare would then always tie).
Modelled: strcmp_44ee30,
cmp_table_entry_464afe (supplied-words seam).

Tests: assets 277/277 (strcmp equal/prefix/
sign/unsigned-byte/NUL-stop pins, table
entry sign pins + IndexError), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: table writers/contents
(computed-pointer store hunt continues),
+0xcc kind-word producers on sorted
objects, +0x11a tie-field producers,
FUN_44ee30 embedded-NUL dword quirk
(equal dword with zero byte after differing
prefix — byte scan order low-to-high makes
it equivalent to standard strcmp).

## 5g50. Slice 234 results (table writer hunt: census-negative)

Writer hunt exhausted for absolute refs:
whole-file byte scans for disp32/pointer
patterns fc4a4600/fe4a4600 (0x464afc/0x464afe)
hit ONLY the 4 comparator read sites (file
offsets 0x12f48-0x12f5d); arithmetic bases
0x464000/0x464800/0x464a00 absent (0 hits);
textual census: no other 0x464axx refs.
Table at 0x464afc is .bss zero-init with NO
static writer — primary compare therefore
always ties (0==0) unless a computed-pointer
runtime store exists (not excludable by
static census, UNVERIFIED remainder).
Comparator 0x413b28 in practice decides by
+0x11a word (descending) then strcmp.
Modelled: TABLE_464AFE_CENSUS,
cmp_table_413b28_bsszero.

Tests: assets 278/278 (census fields,
bsszero tie-break pins), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: computed-pointer runtime
writer (dynamic trace would be needed),
+0xcc/+0x11a field producers, head-global
list producers (0x4644cc/0x465bc8/
0x468d9c), per-bit grid-flag meanings.

## 5g51. Slice 235 results (+0xcc/+0x11a sort-key producers)

Word-store census for +0xcc: spawn ctor
@0x413d3e (eax=[esp+0x24]=saved ebx kind
arg @0x413bea, JT ebx-5<=6 @0x413bf2-
413c01) and clone @0x43d729 (ax=
word[src+0x1ee] @0x43d722); stack-local
hits @0x42b367/0x42f7a5 (esp frames) and
codec dword store @0x4463cd are different
structs (excluded). Clone source chain:
unit+0x1ee unpacked from sar16(dword
[template+0xca]) (@0x43d9e6-43d9ef).
+0x11a census: single writer @0x43da0c —
zero-extended byte[template+0xc1]
(ah=0 @0x43da04, al load @0x43da06);
+0x11c likewise byte[+0xc2].
R1 correction (2 defects): census missed
third +0xcc writer @0x41a97a (guarded:
current!=9 -> word:=si, cmpw $9 je skip)
and three movw$1 +0x11a writers @0x41412f
(cond on FUN_4112b4==0), @0x4159dc
(wrapper after FUN_431a70), @0x415b1a
(gated word==0 @0x415aed); clone pin
also lacked word-width discriminator
(0x1FF) — all fixed.
Modelled: spawn_kind_word_cc_413bd8,
clone_kind_word_cc_43d729,
template_tie_word_11a_43da0c,
kind_word_guarded_set_41a97a,
tie_word_cond_set1_41412f,
UNIT_SORTKEY_WRITERS_413B28.

Tests: assets 279/279 (kind word masking
incl >>8 discriminator value, clone word,
tie byte zero-extension), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: spawn caller ebx provenance
(lply kind word source at FUN_41451c
call sites), template struct identity
for src+0xca/0xc1 fields, +0x24 name
string producer (strcmp operand),
head-global writers (0x4644cc etc.).

## 5g52. Slice 236 results (global list-head producers)

Head init traced: FUN_44e1a0 zeroes 20
bytes (FUN_44fa50(head,0,0x14)
@0x44e1a7-44e1ae) then [head]:=edx flags
(@0x44e1b3). FUN_44e1bc alloc variant:
FUN_44dc20(0x14), fail->0, else same
zero+flags (@0x44e1c2-44e1e0). Head layout
{+0 flags,+4 elem,+8 first,+0xc last,
+0x10 count} (20B). Init sites: 0x4644cc
@0x4138a9 (edx=4 @0x41389f; paired head
0x4644e0 init @0x4138bd via edx=4
@0x4138b8), 0x465bc8 @0x41f56a (edx=4
@0x41f560; pair 0x465be0 @0x41f57e).
0x468d9c: init @0x43c3a3 flags=0 in head-row
cluster @0x43c3dc (neighbors 0x468d88/
0x468db0/0x468dc4 init'd @0x43c417-43c436 —
R1-found; first census missed it).
Flags=4 coheres with FUN_44e5a4 skip-free
dispose (owned buffers).
Modelled: list_head_init_44e1a0,
list_head_alloc_44e1bc,
LIST_HEADS_GLOBAL_44E1A0.

Tests: assets 280/280 (init fields,
alloc success/fail, census heads/pairs),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: paired-head roles
(0x4644e0/0x465be0 consumers), FUN_44e670
callback-clear arg identity (ebx=0x98
@0x43eba9), elem-size (+4) writers per
head, per-bit grid-flag meanings.

## 5g53. Slice 237 results (per-bit grid-flag census)

Fill census complete: FUN_404d9c has exactly
2 call sites (0x42386b, 0x4268e6), both
edx=8 (bit3; bits from dl @0x404da8), rect
from FUN_4267dc(unit) at esp, first site
gated testb $0x40,obj+0xda (@0x423852).
Clear census complete: FUN_404d68 exactly
7 call sites — edx=0x04 (bit2) at
0x40ddef/0x415ff8/0x4181d1/0x42446f,
edx=0x10 (bit4) at 0x41c967/0x41ca40/
0x43dc61. Bits 0/1/6: no setter/clearer in
helper census (direct grid-byte stores
elsewhere not excluded — UNVERIFIED).
Veto side (slice 223 bytes): 0x1d=(0,2,3,4)
x8 sites, 0x5f=(0,1,2,3,4,6) x2, 0x5d=
(0,2,3,4,6) checker, 0x09=(0,3) x1.
Modelled: GRID_FLAG_CENSUS_404D38,
gate1_veto_bits_40fd70.

Tests: assets 281/281 (veto bit tuples,
setter/clearer site lists, empty bits),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_4267dc rect producer
(fill rect semantics), direct grid-byte
stores for bits 0/1/5/6/7, bit semantic
names (occupancy-like roles), map-load
grid initialization (who zeroes/fills
grid at level load).

## 5g54. Slice 238 results (FUN_4267dc fill-rect producer)

FUN_4267dc(unit, out) traced: rects from
FUN_4466cc([unit+8]+8 copy -> local+0x10)
and FUN_445384([unit+8] -> local+0x08);
width = sar16(unit+0xb8) + sar16(loc10)
- sar16(loc08) (@0x426802-426817); height
= sar16(loc0e) + sar16(unit+0xb6)
- sar16(loc06) (@0x426819-426834);
FUN_44add0 packs rect2 (height@+0,
width@+2; only 2 words @0x44adf8-44adfc);
FUN_40519c transform; rect2 words +=
unit+0xbc/+0xbe (@0x42684e-426877);
second FUN_40519c; final pack
(_s16(w), _s16(h), _s16(x-w), _s16(y-h);
dx from dword reload @0x4268ae+sar — R1-found)
via
FUN_44b0b0 registers @0x426881-4268ba,
copy8 to caller out. Fill callers pass
this rect to FUN_404d9c with bits=8.
Modelled: fill_rect_dims_4267dc,
fill_rect_pack_4267dc (_sar16_hi helper).

Tests: assets 282/282 (dims arithmetic
incl negative, pack pins), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_445384 rect semantics,
FUN_40519c transform (flip/rotate by
variant?), FUN_4466cc copy source fields
(subobj+8 rect), rect2 upper words
(+4/+6 unwritten by 44add0), unit
+0xb6/+0xb8/+0xbc/+0xbe producers.

## 5g55. Slice 239 results (FUN_40519c pixel->grid point)

FUN_40519c traced: gx = trunc16(movswl
word[src] + sar16(dword[[0x4635e6]])
@0x4051a3-4051be); gy = trunc8(sar16
(dword[src]) + sar16(dword[[0x4635e8]])
@0x4051c1-4051dd) — camera offset globals.
Clamps 16-bit unsigned jb: gx>=gw(word
[maphdr+4]) -> gw-1 (@0x4051e1-4051f6);
gy>=gh(word[maphdr+6]) -> gh-1
(@0x4051f9-40520f). Negative quotients
wrap u16 and clamp high. Only src words
0/1 and dst words 0/1 touched (point
transform, not rect). Siblings FUN_40521c
(add offset, clamp [0,mapw] signed) and
FUN_405270 (add offset, clamp
[0,gw-1]/[0,gh-1]) noted, unmodelled.
Modelled: pixel_to_grid_40519c,
_sar16_hi helper.

Tests: assets 283/283 (basic conversion,
camera offsets, sign-extension pin
0xFFFF->0, high clamp, negative-wrap
clamp, trunc-vs-floor), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: camera globals [0x4635e6]/
[0x4635e8] producers (view offset writer),
siblings FUN_40521c/FUN_405270 callers,
dst w/h garbage provenance in fill
producer rect2 (44add0 writes 2 words).

## 5g56. Slice 240 results (FUN_40521c/FUN_405270 clamp siblings)

FUN_40521c traced: zero-extended src words
added to edx/ebx args (@0x40521f-40522a);
clamp signed [0, mapw] inclusive (jle keep
@0x405243-405245, word[maphdr+0]) and
[0, maph] (@0x405251-405263 jle, word+2);
in-place stores (@0x405267-40526a).
FUN_405270 traced: same adds; clamp
[0, gw-1] (jl keep @0x405298-40529c ->
gw-1, word[maphdr+4]) and [0, gh-1]
(@0x4052b7-4052bb, word+6). Boundary
difference: x==bound kept by 40521c,
forced to bound-1 by 405270.
Modelled: point_add_clamp_40521c,
point_add_clamp_405270.

Tests: assets 284/284 (negative->0,
boundary keep vs gw-1 pins, zero-extended
0xFFFF src clamps high in both), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: sibling callers (who adds
which offset), camera globals producers
([0x4635e6] writer), 40519c src rect
producers (pixel points before camera).

## 5g57. Slice 241 results (camera point + tick accumulator)

Globals layout: [0x4635e4] dword tick
accumulator (words e4/e6), camera point
[0x4635e8] (x@e8, y@ea), [0x4635ec] dword
(timer store @0x401b56), [0x4635e0] dword.
FUN_40519c offsets are _s16(word@e8)/
_s16(word@ea) via sar16 of dwords at
e6/e8 (slice 239 confusion resolved).
Writers: camera point loaded from rect
[0x46431c] when word[0x45e23a]!=0
(FUN_44ae08 copy + flag clear @0x40659f-
4065ba), zeroed via FUN_44add0 pack
(@0x401f7b). Consumers FUN_40508c (src+cam)
and FUN_4050b8 (src-cam) word adds/subs.
Tick accumulator: gated word[0x45e14c]==0,
[0x4635e4] += FUN_444d10()-[0x46339c]
(@0x4019cb-4019ea); reset to 0 @0x40218e
with [0x4633b0]:=timer.
Modelled: camera_point_add_40508c,
camera_point_sub_4050b8,
camera_load_4065ae, tick_accumulate_4019ea.

Tests: assets 285/285 (add/sub wrap pins,
load gated/ungated, accumulator gate +
wrap), engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
UNVERIFIED: [0x46431c] rect producers
(who sets camera scroll targets),
[0x46339c] last-tick update site,
FUN_444d10 timer semantics/units,
[0x45e14c]/[0x45e23a] flag producers.

## 5g58. Slice 242 results (camera rect producers)

Census complete for [0x46431c]: loader
zero-init @0x4045ff (FUN_44add0 pack
(0,0) words... @0x404608), staging writers
@0x405783 and @0x4059e4 (FUN_44ae08 copy
[0x464334]->[0x46431c] 8B, flag
[0x45e23a]:=1), consumer @0x4065a9.
Source rect [0x464334] zero-init'd by
loader @0x40460d-404616 (paired 44add0).
Modelled: camera_rect_stage_4059e4,
camera_rect_zero_init_4045ff,
CAMERA_RECT_WRITERS_46431C.

Tests: assets 286/286 (staging copy+flag,
zero init, census, composed stage+load),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: [0x464334] source-rect
writers (scroll target computation in
FUN_40534c/FUN_4059xx bodies),
FUN_444d10 timer units, [0x46339c]
last-tick update site, flag-word
producers [0x45e14c]/[0x45e23a] beyond
set/clear sites modelled.

## 5g59. Slice 243 results (FUN_40534c scroll step)

FUN_40534c traced: diffs = abs(sar16 pairs
[46432e]/[464332] and [464334]/[464330],
cltd/xor abs idiom); per-axis: diff<thresh
([46432c]/[464328] signed) -> trunc(v*80/100)
idiv; else diff>=trunc2(half [464338]/
[46433c]) -> v+=2; clamp [1,40]; diff<=1
overrides axis with diff; signs vs words
[464332]/[464336] and [464330]/[464334];
stores [464324]/[464320] then FUN_4058d0
apply (UNVERIFIED seam). Other exit
(44ae30 ax!=0 @4054c4): [464310] cleared +
callback [0x45e23c] fire/clear.
Modelled: scroll_absdiff_40534c,
_scroll_axis_40534c, scroll_step_40534c,
scroll_signs_40547f.

Tests: assets 287/287 (absdiff, 80/100
branch, +2 branch, unchanged band, clamps,
diff<=1 overrides, sign selection),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_4058d0 apply-scroll body,
FUN_44ae30 rect-op semantics (ax gate),
globals [464320..33c] producers (view
rect writers), FUN_443d84 in alt exit.

## 5g60. Slice 244 results (FUN_4058d0 apply-scroll clamps)

FUN_4058d0(step_x, step_y) traced: cam rect
[0x464334] words += steps (16-bit adds
@0x4058f7-405910); x clamp: signed16<0 -> 0
(@0x405917-40591e), else if sar16(glob332)
> mapw - sar16(rect_a) -> word = mapw -
rect_c dword (@0x405927-405950); y clamp
symmetric vs glob334/maphav (@0x405956-
405996). Then [464314]/[464318] adjusted by
sar deltas (@0x40599c-4059de), cam rect
staged to [0x46431c] + flag=1 (@0x4059e4-
4059f5, slice 242 writer2), rect refresh
FUN_448520. Locals from FUN_448520(
[0x4661ec]) UNVERIFIED seam.
Modelled: camera_apply_x_4058d0,
camera_apply_y_4058d0.

Tests: assets 288/288 (keep/negative/edge-
clamp pins both axes), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_448520 rect producer
([0x4661ec] object rect semantics),
[464314]/[464318] accumulator consumers,
FUN_442188 tail call (word[local+6]!=0),
glob332/glob334 rect producers.

## 5g61. Slice 245 results (FUN_448520 rect producer)

FUN_448520 traced: 8-byte copy obj+8 ->
out via FUN_44b0c8 (@0x448521-448528) —
the rect locals in FUN_4058d0/FUN_4267dc
come from [0x4661ec] object +8.
Sibling FUN_448530 traced: obj2 defaults
[0x461ef8] (edx==0 @0x448535-448539);
pack (word[obj+0x10]-word[obj2+0x10],
word[obj+0x12]-word[obj2+0x12],
sar16(dword[obj+0xa]), sar16(dword
[obj+0xc])) via FUN_44b0b0 (@0x44853f-
448568). Accessor tails @0x448571+ noted
(sar16 getters +0xa/+0xc, setters +0xb6).
Modelled: obj_rect_copy_448520,
obj_rect_diff_pack_448530.

Tests: assets 289/289 (copy identity/
mask, diff pack + negative wrap pin),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: [0x4661ec] object identity
(current unit global producers), obj+8
rect field semantics (x/y/w/h vs other),
FUN_448530 callers, [0x461ef8] default
object identity.

## 5g62. Slice 246 results ([0x4661ec] current-object writers)

Store census complete: exactly 2 stores to
[0x4661ec]. Init @0x426b7c: [0x4661f0]:=0
(@0x426b8e); FUN_446c40(ecx=3, edx=
0x46087c, ebx=[0x4635ec]) result stored
(@0x426b94-426b9e), test jne success-skip.
Clear @0x426c24: list 0x4661d8 cleared
(FUN_44e670), FUN_44735c([4661ec],0),
[0x4661ec]:=edx (edx xor-zeroed unless
callee clobbers — UNVERIFIED seam).
Dozens of loads feed rect producers.
Modelled: current_obj_init_426b7c,
current_obj_clear_426c24,
CURRENT_OBJ_WRITERS_4661EC.

Tests: assets 290/290 (init assignments +
success flag, clear assignments, census),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_446c40 allocation
semantics (0x46087c source), FUN_44735c
effect on edx, [0x4661c8]/[0x4661d8]/
[0x4661f0] neighbor roles, [0x4635ec]
dword identity.

## 5g63. Slice 247 results (FUN_446c40 object create)

FUN_446c40 traced: type &= 0xffff (@0x446c44);
node = FUN_446d8c(type); 0 -> return 0
(@0x446c51-446c53). Else two init blocks
via FUN_447ca0: memset 0x14 + word=4
(ebx=0xffff) then memset + word=3 (ebx=1)
(@0x446c55-446c9f); return node. Sibling
FUN_446cac: 0x128 frame zero, [frame+0xce]
=1, FUN_445374 fill, FUN_446c40 create,
node+0xb2 := FUN_4468a4(src) on success.
Modelled: object_create_446c40,
object_create_linked_446cac (allocation
result as seam input).

Tests: assets 291/291 (create success/
fail + type masking, linked b2 store/
skip), engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
UNVERIFIED: FUN_446d8c node allocator
(type tables?), FUN_447ca0 init-block
semantics (fields 4/3 meanings),
FUN_445374 frame fill, FUN_4468a4 link
result identity, [0x46087c] template
source at init call site.

## 5g64. Slice 248 results (FUN_446d8c object clone)

FUN_446d8c(src, parent, type_cx) traced:
src==0 -> [0x461ef8] default; insert node
into list at src+0x24 (elem size 0xc6) via
FUN_44e3b0, fail -> delay ret0; field
copies: +2:=src ptr, word0:=cx type,
+b0:=word[src+0xd6], +b2:=dword[src+0xb2],
+20:=dword[src+0xce], +6:=word[src+0xcc],
strcpy src+0x74 -> buf+0x54 (NUL incl),
list head buf+0x24 init flags=0.
+0x38 selection: parent+0x40 null/byte0/
byte0x2d -> 0x447570; else FUN_447fbc
lookup (0 -> fail). +0x50 := FUN_44dc9c
(parent) (0 -> fail); +0xa4 := strlen+1;
+0xa8 := sar16(parent+0xd0); +0xac :=
FUN_440db8 cbmp when word[parent+0xd4].
Modelled: clone_word38_446e6d,
clone_strlen_a4_446edd, clone_sar_a8_446eec
(field-copy arithmetic seams).

Tests: assets 292/292 (+0x38 branches
incl 0x2d default and lookup-fail, strlen
incl empty, sar pins), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_447fbc lookup (name->
fn table?), FUN_44dc9c string producer,
clone tail beyond +0xac (sprite attach),
src+0x74/+0x54 string field identity,
FUN_446cac frame-fill FUN_445374.

## 5g65. Slice 249 results (FUN_447fbc name lookup)

FUN_447fbc traced: walk registry list
[0x47174c] (@0x447fc2-447fe8); per node
entry=[node+0] (@0x447fcc); compare via
FUN_453cd7(entry_name, query) (@0x447fd0-
447fd2); equal (ax==0) -> return dword
[entry+0x20] (@0x447fdb); else next=
[node+4]; exhausted -> return 0
(@0x447fea). Registry registration
sibling FUN_448080 (free old +0xbe, call
FUN_443c5c with fn 0x447ff4/...)
noted.
Modelled: name_lookup_447fbc (first
match wins; equality via strcmp_44ee30
seam).

Tests: assets 293/293 (first/middle hits,
miss, empty registry, prefix/case
pins, duplicate first-wins), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
R1 fix: FUN_453cd7 proved case-insensitive
(A-Z fold +0x20 both sides, magnitude
return) — lookup updated to strcmpi_453cd7.
UNVERIFIED: registry [0x47174c] producers
(who registers names -> fn+0x20 entries),
FUN_443c5c registration path.

## 5g66. Slice 250 results (registry remove + batch validate)

Registry globals census: only 2 references to
[0x47174c] in the whole binary (remove
@0x447f45, lookup @0x447fc2) — producers write
via the head struct at 0x471744, not the
global directly. FUN_447f40 traced: walk
[0x47174c]; strcmpi(entry, query) @0x447f53
(case-insensitive, slice 249); hit ->
FUN_44e5a4(head=0x471744, node) remove+
dispose, return 0 (@0x447f5c-68); miss ->
FUN_44abe0 delay(0x271a) report path
(@0x447f75-82). Sibling FUN_447f10 batch
validate traced: stride-0x24 entry array;
first byte==0 stops (@0x447f12-18);
FUN_447e9c(entry, entry+0x20)!=0 -> error
exit (@0x447f1c-28); advance while
byte[entry+0x24]!=0 (@0x447f30-38).
FUN_447f90 remove-batch sibling (loops
FUN_447f40) noted. Modelled:
registry_remove_447f40 (first case-insensitive
hit removed; miss/empty unchanged),
registry_validate_447f10 (error index +
visited count). Also repaired: a prior edit
split test_name_lookup_447fbc and lost its
duplicate first-match pin — re-added.

Tests: assets 294/294 (remove hit/miss/
empty, validate all-ok/error/empty-first,
lookup dup pin restored), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: who populates registry entries
(name->fn+0x20) — FUN_443c5c registration
path and FUN_448080 batch sibling;
FUN_447f90 remove-batch semantics;
FUN_447e9c validator contract (what makes
an entry invalid).

## 5g67. Slice 251 results (registry register + batch remove)

FUN_447e9c traced (the [0x47174c] producer):
ecx=name, edi=fn; FUN_447fbc lookup first —
found !=0 -> duplicate rejected, delay-report
(3) @0x447ead-447eb7, return found. Miss ->
FUN_44e3b0 insert into head 0x471744
(elem 0x24) @0x447ec4-447ece; fail ->
delay(0x2710); success copies name (<=0x20,
byte[+0x1f]=0) and dword[+0x20]=fn, ret 0.
So FUN_447f10 batch-"validate" actually
registers each entry. FUN_447f90 remove-batch
traced: per entry FUN_447f40(name); eax==0
advance (byte[entry+0x24]!=0 loop), eax!=0 ->
FUN_44ad44 error exit; miss eax flows from
FUN_44abe0 return (callee seam). Callback
register FUN_448080 traced: free old
dword[obj+0xbe] via FUN_443d84 if nonzero,
insert (fn 0x447ff4) via FUN_443c5c wrapper,
store node at obj+0xbe; sibling @0x4480b0
(fn 0x448040 via FUN_443c6c, edx default 1).
Generic insert FUN_443cb8 noted: pool insert
(elem 0x1c, magic word 0xbaab @+0x1a) into
head 0x4715e0/0x4715f4 by word [0x47160a].
Modelled: registry_register_447e9c,
registry_remove_batch_447f90,
obj_register_callback_448080.

Tests: assets 295/295 (register insert/
dup-case/alloc-fail, batch remove ok/error,
callback free/store), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: eax after FUN_44abe0 delay calls
(dup/miss error values; modeled as found ptr
/ error-on-miss), FUN_443cb8 generic node
field semantics beyond layout, FUN_443d84
free contract, who calls FUN_447e9c/
FUN_447f10 with which static tables (the
0x24-stride name->fn tables in .data).

## 5g68. Slice 252 results (static registry tables)

Caller census (objdump): FUN_447e9c called from
0x426b4b (single) + FUN_447f10; FUN_447f10 from
0x42a2c5 (table A @0x460cec) and 0x438115
(table B @0x4614cc); FUN_447f90 from 0x42a6a3
(table A). Extracted both 0x24-stride tables
from Ei.exe DGROUP: table A has 38 entries
(vehStaticBar..vehWeapRecharge, fn VAs in
BEGTEXT, entry 38 empty-name terminator);
table B has 13 (vehStdButton..vehDialogList).
Single register @0x426b4b: name slot
[0x4609a8] -> "vehMap" string @0x45c5c4,
fn 0x426e30. These are the UI widget-class
factories (vehMain, vehMinimap, vehMenu...).
Modelled: pe_va_to_offset (Watcom sections,
VirtualSize may be 0), parse_registry_table
(stops at first-byte-0), constants
REGISTRY_TABLE_VEH_VA/REGISTRY_TABLE_VEH2_VA/
MAP_CLASS_REGISTER. Integration pin:
registering all 38 table-A entries succeeds
(no dups), batch-remove empties the registry.

Tests: assets 296/296 (counts, spot entries,
veh prefix, fn range, uniqueness, vehMap
slot/string, register+remove round-trip),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: semantics of each veh* factory fn
(38+13 widget ctors — chase as needed, e.g.
vehMain 0x42a74c), [0x47173c] report-context
global, FUN_44abe0 return values.

## 5g69. Slice 253 results (FUN_445374 frame fill + walker)

FUN_445374 traced: plain 8-byte copy src->dst
via FUN_44b0c8 (@0x445375-44537b) — the
FUN_446cac frame+0xc4 fill is exactly this.
Sibling FUN_445384: copy 8 bytes from
*(obj+0xaa)+0xe to dst (@0x445389-445392).
FUN_44539c walker traced in full: head
0x471690 init flags=4; walk [0x471678] list;
per node flag byte +0x18: bit0 -> word+0xa
+= esi(arg2), word+8 += edi(arg1), FUN_446744
(result unused), word+0x68 = FUN_44b244(node,
dword[node+0x1a]+0x10) & 0xffff, bit2 ->
word+0x14 = word+0x16 - word+0xa, word+0x1e
!=0 -> word+0x20 += edi, word+0x22 += esi;
bit0 clear + bit2 set -> unlink FUN_44e2d8;
second list [0x471698] walked with
FUN_44671c; head then cleared FUN_44e670.
Modelled: frame_fill_445374,
obj_subcopy_445384 (both copy8_words),
walker_node_44539c (per-node field updates +
unlink decision; FUN_446744/FUN_44b244 as
seam inputs).

Tests: assets 297/297 (copy identity/mask,
walker bit0 adds with distinct edi/esi,
bit2 +0x14, w1e gate, unlink branch,
untouched branch, 16-bit wrap), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_446744 effect (result
discarded in binary), FUN_44b244 lookup
contract (dword+0x1a+0x10 -> word+0x68),
FUN_44671c second-list walk, list owners
[0x471678]/[0x471698] producers, walker
callers/arg meanings (edi/esi deltas).

## 5g70. Slice 254 results (FUN_444d10 timer units)

FUN_444d10 traced: register-preserving tail
call through IAT slot [0x4731e8] (@0x444d12).
Import-table resolution (executed): slot =
KERNEL32.dll GetTickCount — milliseconds
since boot, u32 wrap ~49.7 days. [0x46339c]
store census: exactly 2 stores. Init
@0x401948: IsIconic-slot [0x4732b8] call
result !=0 gate (resolved USER32 IsIconic),
then [0x46339c] := FUN_444d10().
Reset @0x402496: [0x46339c] := FUN_444d10()
and word [0x45e14e] := 1. Delta
@0x4019d5-4019e6 is a plain 32-bit unsigned
subtract (wraps with the tick period).
Modelled: pe_import_at (generic IAT name
resolution), timer_now_444d10 (u32 seam),
tick_delta_4019d5 (wrapping subtract),
last_tick_init_401948 (wait-gated store),
last_tick_reset_402496, TIMER_IAT_4731E8,
LAST_TICK_WRITERS_46339C.

Tests: assets 298/298 (import resolution vs
real Ei.exe, tick mask, delta incl. wrap
cases, gated/ungated stores, census),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: [0x45e14e] word consumers,
FUN_444070 called after both stores,
further GetTickCount callers' units assumptions
(ms everywhere? sseq delay_ms suggests yes).

## 5g71. Slice 255 results (FUN_447ca0 init-block semantics)

FUN_447ca0 traced: ax = FUN_447bc8(node, block,
mask); ax!=0 -> flag=1; then recurse over the
child list at node+0x2c ([elem]=child obj,
[elem+4]=next) accumulating flag, never
early-exiting (@0x447ca0-447cf2). Leaf
FUN_447bc8 traced: mask==0xffff passes at
once; else flags=dword[node+0x20], bit0
cleared locally when mask&1 and FUN_4485d4
(node)==0; mask&0x8000 -> any-bit test on
(mask&0x7fff); else (flags&mask)==mask
required. Pass + word[block]==3 +
climb==0 -> byte[node+0x21] |= 2, ret 1
(word-3 fast path — this is the block-3 init
from FUN_446c40 with mask=1); other passes go
to the deep FUN_44b1f8 rect apply (seam).
FUN_4485d4 traced: climb parent chain
(dword[node+2]) while flags bit0 set, return
final node's bit0. Filtered sibling
FUN_447cf4 traced: same self gate, leaf ax!=0
-> ret 1 immediately; children recurse only
if mask==0xffff or (mask & parent.flags)!=0,
first hit ret 1. So block word 4 (mask
0xffff) applies everywhere; block word 3
(mask 1) applies only where the climb leaves
bit0 set — matching FUN_446c40's two calls.
Modelled: flags_climb_4485d4,
init_leaf_gate_447bc8, init_apply_447ca0,
init_apply_filtered_447cf4 (leaf FUN_447bc8
deep apply as seam; nodes as dicts
flags/parent/children).

Tests: assets 299/299 (climb chains, gate
truth table incl. bit0-clearing and bit15
any-bit, word3 fast vs deep, full-walk
accumulation, filtered early-exit and
child-gate skip), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_447bc8 deep apply body
(FUN_44b1f8 rect test, [0x471740] swap,
block+0x12 bit set/clear), FUN_44811c
word3-with-climb helper, node+0x2c child
list producers, block struct fields beyond
word0 (block+6 rect @0x447c4a).

## 5g72. Slice 256 results (FUN_447bc8 deep apply body)

Deep path traced (@0x447c2e-447c9c): save
global [0x471740], set := node; if block
word0==3 call FUN_44811c(node) (result
discarded); rect test FUN_44b1f8(node+0x10
rect, block+6 rect): ax!=0 -> block+0x12
bit0 set (orb $1), else cleared (andb $0xfe);
pack FUN_44add0(block+2, bx, dx) with bx =
sar16(block+6) - sar16(node+0x10), dx =
sar16(block+4) - sar16(node+0xe); then
virtual dispatch call *dword[node+0x38]
(node, block) — the clone-selected handler
(slice 248); restore [0x471740]; ret =
handler eax. Word3 fast path (climb==0)
returns 1 with byte[node+0x21] |= 2 before
any of this, global untouched. Modelled:
init_deep_rect_bit_447c50,
init_deep_pack_447c64, init_apply_full_447bc8
(gate + fast/deep branches; FUN_44811c body
and handler fn as seams; composes with the
slice-255 recursive appliers).

Tests: assets 300/300 (rect bit both ways,
sar pack incl. negatives, gate-fail no-touch,
word3 fast, deep word!=3 with masked handler
ret, deep word3 helper, applier integration),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_44811c body (sprite/rect
attach @0x448129+), FUN_44add0 pack layout
(bx/dx/cx/stack order into block+2),
handler fn semantics per node+0x38 value
(0x447570 default stub etc.), [0x471740]
global readers during handler execution.

## 5g73. Slice 257 results (FUN_44811c word3 helper body)

FUN_44811c traced in full: esi=node; flags
byte+0x20 & 0x10 -> ret skip; dword[node+0xac]
(cbmp node from clone) == 0 -> fallback path
(FUN_442600(node+0xb2, word[node+0xb0],
&node+0x10)); else snapshot dims via
FUN_443174 into locals, flag8 =
(flags&8)!=0 pushed to FUN_44add0 pack
(node dwords sar16), then two signed-16
mins (snapshot words vs node words +0xe/
+0xc, jl keeps snapshot else node; cwtl/
movswl sign-extension), rect pack
FUN_44b0b0(dx=0,bx=0,cx=min2,stack=min1),
attach call FUN_441974(ac_node, rect,
node+0xb2, add0_result). Sibling
FUN_4481e0 wrapper (climb, then call helper
on original node) and [0x471740]
accessors FUN_448218 (swap-set, returns old)/
FUN_448228 (get) traced. Modelled:
word3_helper_path_44811c,
word3_attach_mins_44811c,
word3_helper_44811c (composite; FUN_443174/
FUN_44add0/FUN_441974/FUN_442600 as seams),
global740_set_448218, global740_get_448228.

Tests: assets 301/301 (path precedence skip >
fallback > attach, signed mins incl.
negatives and ties, flag8, rect words,
740 swap/get), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_441974 attach semantics,
FUN_442600 fallback semantics, FUN_44add0
pack layout (args dx/ebx/edx/stack into
local-8 snapshot rect), snapshot local
offsets -0xa/-0xc exact fields (dims w/h
vs x/y), FUN_4481e0 wrapper callers.

## 5g74. Slice 258 results (FUN_44add0 two-word pack)

FUN_44add0 traced: esi=eax out, edi=ebx,
(esp)=edx (@0x44add6-44addb); out==0 -> assert
FUN_453ff7(line 0x2f, file 0x45d0a4, msg
0x45d0ac) then fallthrough; stores word
[out+2]=bx (@0x44adf8) and word[out]=dx
(@0x44adfc); ret eax=out. ONLY two words
written — out+4/+6 untouched (callers rely on
zeroed locals: deep-apply block memset in
FUN_446c40; word3-attach locals). This pins
the slice-256/257 pack semantics exactly:
word[block+2]=dx_val, word[block+4]=bx_val;
word[local-8]=sar(node+0xe), word[local-6]=
sar(node+0x10) (stack flag8 arg and ecx
unused by the pack itself). Sibling
FUN_44ae08 = inline 8-byte copy (copy8);
FUN_44ae30 = two-word rect compare (asserts
lines 0x43/0x44 on nulls) noted.
Modelled: rect_pack2_44add0,
rect_pack2_apply_44add0 (assert flag, w0/w2,
ret=out). Integration pin: slice-256 deep
pack (bx=15,dx=7) lands as words (7,15).

Tests: assets 302/302 (masking, zero case,
assert on null/non-null, deep-pack compose),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_44ae30 compare tail
(returns 0 path @0x44ae86), FUN_453ff7
assert contract (does it abort or continue —
fallthrough stores suggest continue/crash),
callers passing null out intentionally.

## 5g75. Slice 259 results (attach/fallback entry decisions)

FUN_441974 head traced: edi = edx rect (0 ->
eax), esi = ecx rect (0 -> static 0x461d84);
rect-overlap FUN_44b2bc ax==0 -> early exit
@0x441d9c; surface select: dword[node+0x14]
==3 -> dword[node+0x20] else FUN_44f258()
(0 -> FUN_44ad44 error exit); validate
FUN_441164(node)==0 -> error exit ret $4.
FUN_442600 head traced: overlap FUN_44b2bc
ax==0 -> exit; [0x461cbc] link compare +
word [0x461d88] clear / FUN_4421b0 branch;
validate FUN_441164(link)==0 -> exit; then
pixel-offset math (sar16 imul/add chain).
Modelled: attach_defaults_441974,
attach_overlap_gate_441974,
attach_surface_select_441974,
attach_validate_441974,
fallback_head_442600,
ATTACH_DEFAULT_RECT_461D84. Bodies (rect
pack math, FUN_44f258 lookup, FUN_441164
validator, pixel blit) remain seams.

Tests: assets 303/303 (defaults matrix,
overlap ax masking, surface select both
branches + error exits, validate, fallback
gate truth table), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_441974 body past validate
(second validate on ebx arg @0x441a63+,
stack-arg ebp role, ret $4 arg), FUN_44f258
surface lookup, FUN_441164 validator
contract, FUN_442600 pixel math tail and
[0x461cbc]/[0x461d88] globals, FUN_4421b0.

## 5g76. Slice 260 results (FUN_441164 validator contract)

FUN_441164 traced: ecx=node; dword[node+0x28]
==0 -> ret dword[node+0x20] (flags). Else
FUN_4404a4(field28, &node+0x10, &node+0x20)
(seam); eax==0 -> report(3, [0x4714b8]),
ret 0; else dword[node+8] = dword[node+0x10]
* sar16(dword[node+4]) (imul), ret flags.
So callers testing ret==0 fail a node whose
flags are zero even when the lookup succeeds
(pinned quirk). Sibling FUN_4411b0 traced:
field28!=0 -> FUN_440500(field28), ret its
result; ==0 -> ret 0. Neighbors FUN_4411c4
(resource free walk) and FUN_441208 (generic
loader with attach-style defaults) noted.
Modelled: validate_node_441164 (3 branches +
stored8 product), validate_release_4411b0.

Tests: assets 304/304 (all branches, negative
sar product wrap, flags-zero quirk, ax-width
lookup test, release both branches), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4404a4 lookup contract
(what field28 points to; why &node+0x10/+0x20
args), FUN_440500 release semantics,
[0x4714b8] report context, node+8 product
consumers, FUN_4411c4/FUN_441208 bodies.

## 5g77. Slice 261 results (FUN_4404a4 lookup contract)

FUN_4404a4 traced: esi=eax object, edi=edx
(&node+0x20 from FUN_441164); loop calls
vfunc *0x64([esi]) with stacked args (0,
0x469024, 1, 0). Unsigned result classes:
0 -> success stores [edi]:=[0x469048],
[ebx]:=[0x469034] (ebx=&node+0x10), ret
[0x469048]; 0x887601ae / 0x8876021c ->
retry loop; 0x887601c2 -> call *0x6c([esi])
then retry; anything else -> ret 0. These
are DirectDraw-style HRESULTs (0x8876xxxx).
Sibling FUN_440500: push 0 + call *0x80
([eax]) always, eax preserved.
Modelled: lookup_retry_decision_4404a4
(boundary-exact), lookup_apply_4404a4
(success stores/ret, fail ret 0, retry None),
release_dispatch_440500,
LOOKUP_HR_RETRY_CODES/LOOKUP_HR_VIA_6C.

Tests: assets 305/305 (all boundary codes,
success store quadruple, retry/fail shapes,
release mask), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: vfunc +0x64/+0x6c identities
(DirectDraw surface methods?), [0x469024]
arg block, [0x469048]/[0x469034] global
meanings (surface ptrs?), retry loop exit
guarantees (infinite on persistent code?),
FUN_440500 = release dispatch target class.

## 5g78. Slice 262 results (FUN_44f258 surface lookup)

FUN_44f258 traced: size = sar16(node+2) *
sar16(node+4) (imul); if dword[node+0x14]
!=0 and size > [0x4623a8] (unsigned): free
scratch [0x4623a4], cache size, alloc via
FUN_44dc20 (fail -> report 0x2710, ret 0,
case never dispatched). Then dword[node+0x14]
dispatches via jump table @0x44f248 (read
from binary): 0 -> ret dword[node+0x20];
1 -> FUN_44f9c4(scratch, node+8, node+0x20);
2 -> FUN_44f7cc(same args); 3 -> offset math
(node+0x20 base + [base], len diff) call
FUN_44f6c4; cases 1-3 return scratch global
[0x4623a4] via epilogue; >3 -> report 0x2711
ret 0. Modelled: surface_size_44f258,
surface_grow_44f258, surface_case_44f258,
surface_lookup_44f258, SURFACE_JUMP_TABLE_44F248.

Tests: assets 306/306 (sar product incl.
negatives, grow equality/unsigned/zero-field
pins, case boundaries, alloc-fail short
circuit, case returns, JT constants),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_44f9c4/FUN_44f7cc/FUN_44f6c4
helper bodies (scratch surface producers),
scratch global [0x4623a4]/size [0x4623a8]
lifecycle, FUN_44dc20 allocator contract,
[0x4726a0] report context, node+0x14 kind
meanings (0=direct surface ptr?).

## 5g79. Slice 263 results (surface decoders 44f9c4/44f7cc/44f6c4)

FUN_44f7cc traced: RLE decode — byte < 0xc0
literal; byte >= 0xc0 run of (byte-0xc0) copies
of next byte (rep stosb), loop while src<end.
FUN_44f9c4 traced: LZ decode — byte == 0xef
escape literal (src+=2); byte < 0xef literal;
else packet: count = ((b&0xf)<<8)|((d>>4)&0xf0)
(count in 16s), offset = (d>>12)&0xfff from
sliding dst base, copy count bytes, src+=3;
base slides +0x1000 when produced-base >=
0x1000. FUN_44f6c4 traced: zero-fill dst
(FUN_44fa50), token loop: budget -= 1 per token
(dec %ebx) plus -= skip on odd copies; skip =
byte>>1, pos>limit -> report 0x271e exit; odd
copies skip bytes, even skips; stack out-param
stores final pos. (R1 caught a missing
per-token decrement — fixed, delta-verified.)
Modelled: rle_decode_44f7cc, lz_decode_44f9c4,
skipcopy_decode_44f6c4 (pure bytes->bytes;
src-exhaustion guards are seams).

Tests: assets 307/307 (RLE literal/run/
boundary/count-0, LZ literal/escape/packet
count16 offset0+overlap/count0, skip-copy
odd/even/overrun/budget-0), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: which asset types use which
decoder in production (cbmp rows? sprites?),
FUN_44f9c4 packet src[3] read-but-not-consumed
quirk, window-slide signed/compare edges,
FUN_44f6c4 caller stack out-param consumers,
over-read behaviour on truncated streams.

## 5g80. Slice 264 results (attach body past validate)

FUN_441974 middle traced (@0x441a63-441b29):
second validate FUN_441164(ebx-arg link);
fail -> release dword[node+0x28] via
FUN_440500 when nonzero, then FUN_44ad44
error exit ret $4. Pass -> fullscreen
branch: link == [0x461cbc] packs a rect
(FUN_44b0b0 sar16 locals); word [0x461d88]
!=0 -> cleared, ==0 -> FUN_4421b0([0x4714b0],
rect). Pixel-offset math (sar16 products)
then kind gate dword[node+0x14]==3 -> row
loop @0x441b94 (counter dec to -1 exit),
else @0x441ce6 alternate blit. Modelled:
attach_second_validate_441a63,
attach_fullscreen_branch_441a90,
attach_kind3_gate_441b25.

Tests: assets 308/308 (validate branches,
release gating, fullscreen taken/word
actions incl. u16 test, kind3 exact-eq),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: kind-3 row loop body
(@0x441b94-441d78 pixel copy conditions),
alternate blit @0x441ce6, FUN_4421b0
contract, [0x461cbc] fullscreen-surface
global identity, [0x461d88] word consumers,
pixel-offset local rect field mapping.

## 5g81. Slice 265 results (kind3 row-A blit)

Kind3 entry traced: word[local+8] test
selects row-A (@0x441b94, word==0) vs row-B
(@0x441bf0, word!=0). Row-A traced: row
counter sar16(local+0xc) dec-to--1 exit
(rows_counter iterations); per row width
sar16(local+0xa) while >0: token byte,
skip = byte>>1, width -= skip, odd token
memcpy skip bytes (alignment prologue
movsb/movsl), even skips; dst row stride
local+0x30. Modelled: attach_kind3_path_441b43,
attach_row_a_token_441b94,
attach_kind3_row_a_blit (pure src->rows;
dst stride/over-read seams).

Tests: assets 309/309 (path select incl.
u16 test, token steps incl. width underflow,
2-row blit consumed count, counter-0 exit,
width-0 empty rows), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: row-B loop (@0x441bf0-441d78
compare-driven tokens), alternate blit
@0x441ce6, memcpy alignment prologue exact
split counts, dst stride [esp+0x30] producer,
which assets use kind3 path A vs B.

## 5g82. Slice 266 results (kind3 row-B loop + epilogue)

Row-B entry traced (@0x441bf0): stride local
dword[link+0x10]-sar16(local+0xa), row counter
sar16(local+0xc) dec-to--1 loop (@0x441c80);
per row src ptr += 4, token loop: skip =
byte>>1 clamped to remaining width (signed
jle), odd copies effective bytes, even
advances; ebx-carry compare paths
(@0x441c25/441cbc) noted as seam beyond the
straight token path. Epilogue @0x441d78:
release node+0x28 and link+0x28 via
FUN_440500 when nonzero, ret 0. Non-kind3
dispatch @0x441ce6: ebp==0 plain copy loop,
==1 colorkey loop, else exit. Modelled:
attach_row_b_token_441c14,
attach_row_b_clamp_441c4d,
attach_kind3_row_b_blit (width>=0 domain),
attach_epilogue_release_441d78,
attach_nonkind3_path_441ce6.

Tests: assets 310/310 (token/clamp incl.
over-width, 2-row blit + consumed count,
clamp-to-width copy, counter-0, release
order/matrix, dispatch boundaries), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: ebx-carry token paths
(@0x441c1f-441c42, @0x441cbc-441cdf),
plain copy loop body @0x441d38, colorkey
loop @0x441cf3 (bh initial 0 = transparent
color?), row stride [esp+0x2c] exact
producer, src row-ptr +4 header meaning.

## 5g83. Slice 267 results (plain + colorkey copy loops)

Plain loop @0x441d38 traced: rows dec ecx
(sar16 local+0xc) to -1; per row width
sar16(local+0xa) dec-check loop copies bytes
verbatim; src/dst advance by stride diffs
(ebp/esi = surface stride - width). Colorkey
loop @0x441cf3 traced: bh=0 key (xor bh,bh,
never updated in loop); per row examines
width src bytes, stores only bytes != key
(packed dst), src/dst stride adds at row
end; rows dec ecx. Modelled:
attach_plain_copy_441d38,
attach_colorkey_copy_441cf3 (pure streams;
stride padding/over-read seams). This
completes FUN_441974's three blit paths
(kind3 A/B, plain, colorkey) at decision
level plus epilogue releases.

Tests: assets 311/311 (verbatim rows,
counter-0 exits, width-0 rows, colorkey
drop/pack across rows, no-key identity),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: stride producers (dword[node+
0x10]-width diffs), dst surface pitch
semantics, colorkey key-byte provenance
(bh always 0?), FUN_4421b0 fullscreen
routine, attach stack-arg ebp identity.

## 5g84. Slice 268 results (FUN_4421b0 fullscreen entry)

FUN_4421b0 traced: word [0x461d88]!=0 -> clear
word, ret 0; word[rect+4]==0 or word[rect+6]
==0 -> ret 0; else alignment: x = movswl
word[rect] & 0xfffc, right-1 = ((x +
sar16(rect+2) + 3) & ~3) - 1, ebp += sar16(
rect)<<2, height sar16(rect+4) stored (esp);
per-row dirty-rect insertion loop @0x44221b
(pool [0x461d8c], 8-byte nodes FUN_44dc20,
coalescing compares) with dec-to--1 counter
@0x442356; exits via 0x442366/0x442368 ret
ebx. Modelled: fullscreen_gate_4421b0,
fullscreen_align_4421b0,
fullscreen_entry_4421b0 (insertion/coalescing
loop as seam).

Tests: assets 312/312 (gate matrix incl. u16
word test, alignment incl. negative x and
sar dx, composite insert/clear/exit shapes),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17. (Note: an edit-anchor accident
split attach_colorkey_copy_441cf3 during
insertion; repaired, parse + both tests
re-verified, no duplicate defs.)
UNVERIFIED: dirty-rect insertion/coalescing
body (@0x44221b-442356 compare tree),
[0x461d8c] pool lifecycle, surface+0 row
table meaning (ebp+=y<<2 implies 4-byte row
ptrs), exits' ebx return values on insert
path, [0x4714b0] fullscreen surface global.

## 5g85. Slice 269 results (dirty-rect insertion decisions)

FUN_4421b0 insertion walk traced
(@0x44221b-442356): per row, walk row list
(surface+0 row ptrs, ebp+=4 per row); node
classify: x_align > node_right (signed jg)
-> advance; right_minus1 >= node_x (signed
jge) -> coalesce merge checks (@0x442284-
4422fd: extend edges, splice overlapping
next nodes with recycle); else insert-before
with pool/alloc node (pool [0x461d8c] pop or
FUN_44dc20(8)). Recycle: ptr in
[0x4697b0,0x4714b0) -> pool push, else
FUN_44dc8c free (@0x4422d3-4422f2). Row end:
new-node link from prev or row head
(@0x441346-441353... @0x442346-442353).
Modelled: dirty_node_classify_442235,
dirty_node_recycle_4422d3,
dirty_node_source_442318, DIRTY_POOL_LO/HI
(merge-edge arithmetic as seam).

Tests: assets 313/313 (recycle boundaries
incl. exact range edges, classify signed/
equality matrix, pool/alloc source), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: merge edge-extend arithmetic
(@0x442284-4422fd detailed), splice loop
termination on overlapping lasts, pool node
{next,x,right} field packing (words at
+4/+6), row-head table producers (surface
+0 array), dirty consumers (present path
reading the lists).

## 5g86. Slice 270 results (dirty merge edge arithmetic)

Merge walk traced (@0x442284-4422fd): branch
on right_minus1 vs node_right (signed jge):
left sub-branch extends node x only when
rect starts left of node, else done; right
branch extends left and/or right edges
(reloaded word[node+6] movswl, jle keep).
Splice loop @0x4422b5: stop when
right_minus1 <= next_x (signed jle); extend
node right when next_right > node_right
(UNSIGNED jbe skip — mixed signedness);
splice out next + recycle per slice 269.
Modelled: dirty_merge_edges_442284,
dirty_splice_next_4422b5.

Tests: assets 314/314 (both sub-branches,
edge equalities, splice stop/extend incl.
unsigned 0xffff case), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: splice loop full traversal
(node list mutation order), pool push
ordering effects on later inserts, row-head
advance @0x442353 ebp+=4 table layout,
dirty-list consumers (present/present-rect
readers), [0x4714b0] surface global role.

## 5g87. Slice 271 results (veh* handler families census)

Handler heads sampled: vehMain @0x42a74c is a
pure gate (word[block]==3 -> ret 1 else 0,
16-bit cmp); vehCrewTab @0x42c0a0 same gate
with je+4 variant; vehMenuTab/vehHeads share
stub @0x42c0b0 (xor eax; ret 0); vehMap
@0x426e30 is a word dispatcher (gate word
[0x45e14c] + block word 0x0f sub-gate, then
word-8 jump table @0x426e10); vehStaticBar /
vehStdButton dispatch on words 4/5+ with
helper calls. Census over all 51 registry
entries (executed): gate3_a 1 (vehMain),
gate3_b 1 (vehCrewTab), stub0 3 (vehMenuTab,
vehHeads, vehScenarios), complex 46.
Modelled: veh_handler_kind (exact head byte
patterns), veh_gate3_result (u16 compare),
veh_handler_census.

Tests: assets 315/315 (census counts + name
lists vs real Ei.exe, pattern units, gate
result incl. 16-bit compare quirk), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: complex handler bodies (word
dispatch tables per widget — vehMap JT
@0x426e10 first), FUN_44858c helper (vehStd
Button path), stub0 handlers' intended
no-op role, handler invocation contexts
beyond init-block dispatch (mouse/keyboard
events?), [0x45e14c] gate word consumers.

## 5g88. Slice 272 results (vehMap dispatcher entry)

vehMap @0x426e30 traced: entry gate on word
[0x45e14c] + block words (0x0f gate with
0x1300/0x1b sub-words -> proceed, else exit0);
dispatch word = word[block]-8 (16-bit),
>7 exit, jump table @0x426e10 (8 case VAs
read from binary: words 8..15). Word-8 case
gate: state [0x4661c4]==2, call 0x4178b0 >0
(signed), block flags+0x10 & 0xc == 0 ->
full path, else alternate entries. Other
cases noted (word9 copy8 + camera point
FUN_40508c @0x426e93). Modelled:
vehmap_gate_426e3a, vehmap_dispatch_426e76,
vehmap_case8_gate_426ee9,
VEHMAP_JUMP_TABLE_426E10.

Tests: assets 316/316 (gate matrix incl. u16
tests, dispatch boundaries + wrap, JT
constants vs binary bytes, case8 chain),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: vehMap case bodies words
9-15 (map scroll/zoom/render actions?),
FUN_4178b0/FUN_41f3e8/FUN_41729c contracts,
[0x4661c4] state machine (0/1/2 meanings),
[0x45e14c] gate word producers, exit path
@0x4270b8 return values.

## 5g89. Slice 273 results (vehMap case bodies 9/10/14/15)

Word9 @0x426e93 traced: copy8 block+2 ->
[0x4661d0], camera point-add FUN_40508c,
store word[block] -> [0x4609c8]; flags+0x10
bit0==0 or state [0x4661c4]!=0 -> exit;
else state:=1, ret 0. Word10 @0x427030
traced: flags bit0 gate; state==1 ->
FUN_44aefc contains > 0xf (full-eax cmp)
sets state:=2; state!=2 -> exit; else drag
calls (FUN_41f3e8/FUN_41729c/FUN_40508c).
Word14 @0x4270e3: word[block+0xa]==0x1100 ->
word[0x4609b0]:=0 ret 1. Word15 @0x4270c5:
call 0x427124(sar16(block+8), word[block+
0x10]) ret result. Modelled:
vehmap_word9_gate_426ebe,
vehmap_word10_drag_427030,
vehmap_word14_gate_4270e3,
vehmap_word15_args_4270c5.

Tests: assets 317/317 (word9 gate matrix,
word10 state transitions incl. full-eax
compare, word14 exact, word15 sar args),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: word10 drag body
(@0x42706c+), word11/12/13 case bodies
(@0x426f8f/0x427101/0x427111), FUN_427124,
FUN_420644 (word12 call), [0x4609c8]/
[0x4609b0] consumers, exit return values
@0x4270b8/@0x4270ba (edi=1 default?).

## 5g90. Slice 274 results (vehMap cases 8-alt/11 + helper ranges)

Word8 alt @0x426f56 traced: [0x4609c8]==0xb
skips the FUN_427af0 UI-dispatch call; tail
@0x426f6d clears state [0x4661c4]:=0, stores
last word -> [0x4609c8], ret 1. Word11
@0x426f8f gate chain traced: pick
FUN_405b78(mask 0xffbf) nonzero, picked id
nonzero, FUN_41f3c0 ax nonzero, local0
nonzero; flags&0xc -> alt entry else drag
entry. Word12/13 are bare helper calls
(FUN_420644/FUN_420620) ret edi. FUN_427124
range dispatch traced: unsigned full-eax
buckets eq_9/eq_1b/digit(0x30-0x39)/
eq_1100/eq_1300/eq_7100/eq_7200/default.
Modelled: vehmap_word8_alt_426f56,
vehmap_tail_426f6d,
vehmap_word11_gate_426f8f,
vehmap_helper_range_427124.

Tests: assets 318/318 (alt full-dword cmp,
tail assignments, word11 chain incl. ax-wide
validate, range boundaries), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: word11 drag/alt bodies
(@0x426fc6+/@0x426fed), FUN_427124 bucket
bodies (@0x427199 digit path calls
FUN_429448/FUN_429494, @0x42721a etc.),
FUN_420644/FUN_420620 contracts, exit
returns @0x4270b8/@0x4270ba.

## 5g91. Slice 275 results (vehMap word11 drag/alt flow)

Word11 bodies traced (@0x426fc6-427030):
drag entry calls FUN_41f3e8 + FUN_41729c
(fn 0x41713c, cwtl result), clears list
0x4661d8 via FUN_44e670, zeroes [0x4661f0],
calls FUN_42c048, then FALLS THROUGH into
alt body @0x426fed: FUN_41728c(picked,
fn 0x426c90, 1), FUN_4103b8(local0,
movswl result), FUN_42a868(picked, 1);
shared tail @0x42701b stores word[block]
-> [0x4609c8], ret edi (all gate exits je
here too). Modelled: vehmap_word11_alt_args_426fed,
vehmap_word11_tail_42701b,
vehmap_word11_flow_426fc6.

Tests: assets 319/319 (alt arg tuples incl.
movswl signs, tail store/ret, flow sequences
for drag/alt/exit), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4103b8/FUN_41728c/FUN_42a868/
FUN_42c048/FUN_41f3e8 contracts, drag call
result usage (cwtl arg to FUN_41729c),
[0x4661d8] list consumers, edi=1 preset
lifetime across all dispatcher cases.

## 5g92. Slice 276 results (vehMap word10 drag flow)

Word10 drag body traced (@0x42706c-4270ba):
FUN_41f3e8 + FUN_41729c(0x4171b4) callback,
FUN_40508c camera add (block+2, local,
0x4660d0), FUN_44fbb4(0x4661d4, result),
FUN_44b2a4(0x4660d0) ax!=0 -> exit; ax==0 ->
second FUN_41f3e8 + FUN_41729c(0x426da4);
both exits edi=0 ret 0 @0x4270b8. Modelled:
vehmap_word10_drag_flow_42706c (sequence +
always-zero ret; callback bodies seams).

Tests: assets 320/320 (both sequences,
16-bit test quirk 0x10000, ret always 0),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_44fbb4/FUN_44b2a4 contracts
(screen rect ops?), FUN_41729c callback
dispatch (fn ptr + cwtl arg), FUN_41f3e8
return meaning, [0x4660d0]/[0x4661d4]
rect globals, word12/13 helper bodies
(FUN_420644/FUN_420620).

## 5g93. Slice 277 results (FUN_427124 bucket bodies)

Digit bucket traced (@0x427199): word
[0x45e0f8]!=0 -> default (edx=0); else
digit = eax-0x30, flags cl&0x20 selects
FUN_429448 else FUN_429494. Eq_1300 traced
(@0x42721a): FUN_434df8 ax!=0 ->
FUN_43f14c(0, 0x2af8); ax==0 -> toggle
word[0x45e14c]^1 via FUN_42728c. Eq_9
traced (@0x427249): climb ax==0 ->
FUN_427368 else FUN_4272f8+FUN_405b40.
Eq_1100/7100/7200 are single calls
(FUN_430400/FUN_4307f0 + word clear).
Epilogue @0x427276: dword[0x45e0f4]<2
signed -> FUN_4274f8(orig arg); ret edx.
Modelled: vehhelper_digit_427199,
vehhelper_eq1300_42721a,
vehhelper_eq9_427249,
vehhelper_epilogue_427276.

Tests: assets 321/321 (digit gate/call
select incl. u16 word test, eq1300/eq9
ax branches, epilogue signed gate),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: digit callee contracts
(FUN_429448/FUN_429494), FUN_42728c toggle
body (@0x42728c timer store seen),
FUN_4274f8 epilogue call, eq_1b body
(@0x4271c3 FUN_433f50/FUN_41fe7c),
[0x45e0f8]/[0x45e0f4] state producers.

## 5g94. Slice 278 results (eq_1b bucket + toggle helper)

Toggle FUN_42728c traced: edx=value; ax!=0
(on): [0x4661f4]:=GetTickCount, calls
FUN_4440c4(1)/FUN_444120(2)/FUN_422ffc;
ax==0 (off): accumulator [0x4635e4] +=
timer-[0x4661f4] (wrapping), calls
FUN_4440ec/FUN_444120(1)/FUN_42301c; tail
word[0x45e14c]:=dx. Eq_1b bucket traced
(@0x4271c3): word[0x463604]!=0 -> clear +
FUN_402f78; state [0x45e0f0]==-1 ->
FUN_433f50 ax branch (climb -> FUN_427368
or epilogue; else FUN_41fe7c), else
FUN_41fe7c. Modelled: vehhelper_toggle_42728c,
vehhelper_eq1b_4271c3.

Tests: assets 322/322 (toggle on/off incl.
16-bit test + delta wrap, eq1b full chain
incl. u16 word test), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4440c4/FUN_444120/
FUN_4440ec contracts (timer arm/disarm?),
FUN_422ffc/FUN_42301c transitions,
FUN_402f78/FUN_41fe7c/FUN_427368 bodies,
[0x463604]/[0x45e0f0] state producers,
[0x4661f4] last-toggle timestamp readers.

## 5g95. Slice 279 results (timer arm/disarm callees)

FUN_4440c4 traced: word[0x461e0e]==0 (u16)
and dword[0x461e10]==-1 -> store arg&0xffff
to [0x461e10], stamp [0x4715d4]:=GetTickCount;
else no-op. FUN_4440ec traced: [0x461e10]==-1
-> ret; else [0x461e10]:=-1, accumulator
[0x4715d8] += timer-[0x4715d4] (wrapping).
FUN_444120: word[0x471608]:=ax (getter
FUN_444128 sibling). These back the toggle
(slice 278) on/off transitions. Modelled:
timer_arm_4440c4, timer_disarm_4440ec,
timer_word_store_444120.

Tests: assets 323/323 (arm gate matrix incl.
u16 word + full-dword slot compares, disarm
accumulate + wrap + idle no-op, store mask),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: [0x461e0e] gate word producers,
[0x4715d8] accumulator consumers (pause
timer?), [0x471608] word readers
(FUN_444128 callers), FUN_422ffc/
FUN_42301c transition bodies.

## 5g96. Slice 280 results (transition gated callees)

FUN_422ffc/FUN_42301c/FUN_42303c traced:
identical gate wrappers — word[0x463602]
(u16)!=0 and dword[0x465d64]!=0 required;
422ffc calls FUN_4510c0, 42301c calls
FUN_451100, 42303c calls FUN_4511b8.
Returns: 422ffc/42301c pass through eax
(callee result when fired, incoming eax
when skipped); 42303c zero-defaults when
skipped. These back the toggle transitions
(slice 278). Modelled: transition_fire_422ffc,
transition_ret_422ffc, transition_ret_42303c.

Tests: assets 324/324 (gate matrix incl. u16
word test, passthrough vs zero returns),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_4510c0/FUN_451100/FUN_4511b8
callee contracts (sound/device ops?),
[0x463602] assembler-state word producers,
[0x465d64] device ptr identity, FUN_423060
fourth wrapper (ebx variant) callers.

## 5g97. Slice 281 results (device callee contracts)

FUN_4510c0/FUN_451100/FUN_4511b8 traced:
shared gate word[0x462414]!=0 (u16) and obj
ptr!=0; 4510c0 stores word[obj+0x5c]:=0,
451100 stores :=1 with flag arg from
word[obj+0x60]!=0 to vfunc *0x30; all wrap
vtable calls ([obj+0x40] iface) in
Enter/LeaveCriticalSection ([0x4726b0],
IAT 0x4731cc/0x47320c resolved by execution
to KERNEL32 Enter/LeaveCriticalSection);
4511b8 returns vfunc out-value or 0.
Modelled: device_gate_4510c0,
device_set_word_4510c0, device_ret_4511b8,
DEVICE_* constants.

Tests: assets 325/325 (gate matrix incl.
u16/full-dword widths, flag stores, IAT
name resolution vs real Ei.exe, ret4511b8),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: vfunc slot contracts
(+0x48/+0x30/+0x18 on [obj+0x40] iface),
[0x462414] gate word producers, [0x4726b0]
critical-section identity, FUN_4510c0/
451100 return values after LeaveCS call,
obj+0x5c/+0x60 field consumers.

## 5g98. Slice 282 results (fourth wrapper + gated search)

FUN_423060 traced: same gate (word
[0x463602] + ptr [0x465d64]); fired ->
FUN_451158(ptr, arg) with eax=ptr, edx=arg;
skipped -> incoming eax (arg value)
preserved. FUN_423084 traced: gate word,
head [0x465d60] first word==0 exit; stride-
0xe record walk comparing zero-extended
key word vs full target arg; found ->
dword[rec+0xa] into FUN_450a84; next word
at +0xe==0 terminates. Modelled:
transition4_ret_423060,
transition_search_423084.

Tests: assets 326/326 (passthrough both
ways, search gated/empty/found/not-found,
terminator unreachability, full-arg compare),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_451158 contract,
FUN_450a84 found-handler, [0x465d60]
record-list producers (0xe-stride table
identity), FUN_423084 callers, FUN_4230c8
sibling (list unlink @0x44e5a4 seen).

## 5g99. Slice 283 results (list unlink search + mode predicates)

FUN_4230c8 traced: walk list at [0x465d84]
(data ptr at node+0, next at +4) comparing
dword[data0] vs full arg register; match ->
FUN_44e5a4(head 0x465d7c, node) unlink;
head-null -> ret arg; miss -> ret last data0
(seam). Predicates traced: FUN_42310c
word[obj+0x62]==0x1e (u16 sete); FUN_423118
==0x1f or fallback ==0x1e. Modelled:
list_unlink_search_4230c8,
mode_word_is_42310c, mode_word_ok_423118.

Tests: assets 327/327 (empty/found/miss,
32-bit register compare truncation, mode
word boundaries), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: [0x465d84] list producers,
FUN_44e5a4 return value on unlink (found
ret seam), node data0 key semantics,
[0x465d60] search-table identity (slice
282), mode word +0x62 producers/consumers.

## 5g100. Slice 284 results (FUN_451158 callee contract)

FUN_451158 traced: same device gate (word
[0x462414] + obj); value clamp: signed
value>=0 -> 0, value<0 kept (jl/xor
@0x45116d-451171); bucket vs -2000 signed
(jg @0x451173-451179): far_neg (<= -2000)
-> FUN_4510c0 (flag word:=0); near ->
word[obj+0x5c]==0 -> FUN_451100 (:=1) else
skip; then CS-wrapped vfunc *0x3c on
[obj+0x40] iface with clamped value.
Modelled: device4_clamp_451158,
device4_flagpath_451158 (gate reuses
slice-281 device_gate_4510c0).

Tests: assets 328/328 (clamp incl. exact
-2000 boundary and INT_MAX, flagpath
matrix incl. u16 word test), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: vfunc *0x3c contract (volume/
pan setter?), value units (negative-only
cents?), [0x462414] gate producers,
FUN_451158 callers beyond FUN_423060,
clamped-value consumers in CS block.

## 5g101. Slice 285 results (FUN_451100 flag arg + return)

FUN_451100 middle traced (@0x451125-451154):
eax=[obj+0x40] iface, cx=word[obj+0x60],
edx=[iface] vtbl; flag = (cx!=0) via
setne/and 0xff; stack args (iface, 0, 0,
flag) pushed in that order; call *0x30
(vtbl); LeaveCriticalSection; pops ret with
eax = LeaveCS result seam. Gate-skip path
returns incoming eax unchanged (je pops).
FUN_4510c0 shares the return convention.
Modelled: device_flag_arg_451100,
device_vfunc_args_451100,
device_ret_451100.

Tests: assets 329/329 (flag u16 semantics,
vfunc arg tuple/slot, passthrough returns),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: vfunc *0x30 contract (set-flag
sink?), LeaveCS return semantics (eax
normally state?), obj+0x60 word producers,
[0x465d64] device ptr identity, FUN_4510c0
vfunc *0x48 tail return.

## 5g102. Slice 286 results (FUN_427368 bucket callback)

FUN_427368 traced: climb([0x460c9c]) ax!=0 ->
ret; else rect via FUN_447b5c + FUN_448520
obj copy + copy8 from [0x469010]; diff word
[esp+0xe] -= dword[esp+6]; block gate
word[0x469014] > dword[esp+4] low (signed
jle skip) -> centered write: sar16 diffs
halved trunc-toward-zero (sar31 adjust +
sar1 @0x4273c2-4273da) stored word[esp],
FUN_4484b4 apply; then FUN_4484b4 on current
obj + FUN_417540(0,0) + FUN_42a868(1).
Modelled: bucket427368_gate,
bucket427368_mid, bucket427368_halve,
bucket427368_block.

Tests: assets 330/330 (gate, rect diff incl.
wrap, halve trunc incl. negatives/odds,
block gate signed incl. equality), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_447b5c rect producer,
FUN_4484b4 apply semantics, FUN_417540
contract, [0x469010]/[0x469012]/[0x469014]
global rect fields, FUN_4272f8 eq9-pair
partner body.

## 5g103. Slice 287 results (FUN_447b5c rect producer)

FUN_447b5c traced: byte[obj+0x20] |= 1
(@0x447b65-447b72); memset 0x14 local,
word=6 block -> FUN_447ca0(obj, block,
mask=1) (@0x447b75-447b93); memset, word=3
block -> FUN_447ca0(obj, block, mask=1)
(@0x447b98-447bb8); ret second apply result.
Sibling of FUN_446c40 creation ((4,0xffff),
(3,1)) but word6/mask1 first block — the
bucket-callback rect refresh (slice 286
caller). Modelled: rect_producer_apply_447b5c.

Tests: assets 331/331 (flag-bit set matrix,
block pair exact, distinctness from create
blocks), engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
UNVERIFIED: word-6 block leaf semantics
(deep apply via FUN_447bc8 word!=3 path),
FUN_447b5c callers beyond FUN_427368,
byte[+0x20] flag consumers, memset fill
word (FUN_44fa50 esi=6/3 as fill vs block
word store distinction).

## 5g104. Slice 288 results (FUN_4484b4 apply semantics)

FUN_4484b4 traced: copy8 rect -> obj+8 and
obj+0x18 (FUN_44b0c8 twice @0x4484ba-4484c7);
FUN_447030(obj) refresh; walk child list at
obj+0x2c calling FUN_448500 per child;
tail FUN_447de8(dword[obj+2], 3). FUN_448500
traced: FUN_447030(self) then recursive
child walk (preorder). Modelled:
apply_rect_copies_4484b4,
apply_children_order_4484b4,
apply_preorder_448500, apply_tail_4484b4.

Tests: assets 332/332 (dual copies incl.
masking, child order, preorder nested tree,
tail args), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_447030 refresh contract,
FUN_447de8 tail semantics (mode 3?),
obj+8 vs obj+0x18 rect field roles,
child-list producers at obj+0x2c,
FUN_448500 return-value use by callers.

## 5g105. Slice 289 results (FUN_447030 refresh contract)

FUN_447030 traced: head pack to obj+0x10
(w0=word[obj+0x18]+word[par+0x10],
w1=word[obj+0x1a]+word[par+0x12],
w2=sar16(dword[obj+0x1a]),
w3=sar16(dword[obj+0x1c]); par=dword[obj+2]),
then copy8 obj+0x18 -> obj+8; mode dispatch
word[obj+6]-1 <=7 via JT @0x447010 (modes
1..8: 1 x-add par+0xc, 2 halve-x, 3 center-x,
4 both adds, 5 y-add par+0xe, 6 halve-x+y-add,
7 center-x+y-add, 8 center-x+center-y on
updated obj+0x10); tail: overlap vs par+0x10
(FUN_44b2bc) ==0 -> assert FUN_44abe0
([0x47173c],1) ret 0; else clip FUN_44b3ec
!=0 ret 0, ==0 clip-adjust obj+8/a/c/e from
esp dword loads then copy8 clip -> obj+0x10.
Modelled: refresh_head_pack_447030,
refresh_mode_447030, refresh_halve_hi_447030,
refresh_add_word_447030, refresh_halve_x_447030,
refresh_center_x_447030, refresh_case8_y_447030,
refresh_tail_decision_447030,
refresh_clip_adjust_447030.

Tests: assets 333/333 (head pack, mode
0/1/8/9/u16, trunc halve, case x/y values,
tail matrix, clip adjust), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44abe0 assert semantics,
FUN_44b3ec clip contract (out-rect fields),
obj+6 mode producers, [0x47173c] identity,
return-value callers (always 0 traced).

## 5g106. Slice 290 results (FUN_447de8 tail + FUN_447e18 walk)

FUN_447de8 traced: memset 0x14 local, word0 =
di (edx arg low16 @0x447e08), call
FUN_447ca0(eax=obj arg, ebx=mask arg,
edx=block); ret = apply result. From slice-
288 apply: (dword[obj+2], word0=3, mask=1).
Sibling FUN_447e18 traced: climb loop calling
FUN_447bc8 per obj, stop when ax==1 (16-bit)
or dword[cur+2]==0, else follow parent;
ret last result. Modelled:
tail_block_word_447de8, tail_apply_447de8,
filtered_walk_447e18.

Tests: assets 334/334 (block word trunc,
apply arg/ret seam, walk ax1/null/exhausted
incl. 0x10001 ax==1), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_447bc8 leaf return meaning
(ax==1 stop), FUN_447e18 callers, word0=3
init_apply effect on parent chain, block
fill word (memset FUN_44fa50 edx=0). 

## 5g107. Slice 291 results (FUN_447bc8 deep destinations / word-6 leaf)

Deep path destinations traced: ebx =
sar16(block+6)-sar16(node+0x10)
(@0x447c64-447c75), edx = sar16(block+4)-
sar16(node+0xe) (@0x447c77-447c82), pack via
FUN_44add0 to block+2 writes word[+2]=dx,
word[+4]=bx; block+0x12 bit set/cleared by
FUN_44b1f8 result (@0x447c4a-447c60). Word-6
leaf: FUN_447b5c block is memset-zeroed
(word0=6 only), so destinations are negated
node sar16 rect fields. Complements slice-256
args-only helpers. Modelled:
deep_dest_words_447bc8,
deep_block12_apply_447bc8,
word6_leaf_dest_447b5c.

Tests: assets 335/335 (dest incl. negative
sar16, block12 full byte incl. ax width,
word6 zero-block dest), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44b1f8 rect-test inputs for
word-6 blocks (block+6 rect zero => contains
result), handler *dword[node+0x38] semantics
for word-6 nodes, FUN_447bc8 caller census
(byte-scan false positives possible).

## 5g108. Slice 292 results (decoder usage sites)

Full objdump linear sweep: the ONLY calls to
FUN_44f9c4 (lz), FUN_44f7cc (rle) and
FUN_44f6c4 (skipcopy) in Ei.exe are inside
FUN_44f258 at 0x44f2dd / 0x44f2ef / 0x44f312,
dispatched by JT @0x44f248 on dword[node+0x14]
(0 direct, 1 lz, 2 rle, 3 skipcopy, >3 report
0x2711). Cases 1/2 share args (eax=scratch
[0x4623a4], ebx=dword[node+8], edx=
dword[node+0x20]); case3 passes src+first
dword, budget node8-first dword, ecx=cached
size [0x4623a8], stack 0. Complements slice-
262 surface_lookup seams. Modelled:
decoder_fn_44f258, decoder_call_args_44f258.

Tests: assets 336/336 (select all cases +
None, lz/rle args, skipcopy budget/src math,
no-call cases), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: which asset types set node+0x14
1/2/3 in practice, FUN_44f6c4 ecx/stack-arg
mapping to decoder params, scratch lifetime
across attach callers.

## 5g109. Slice 293 results (vehStaticBar dispatch)

vehStaticBar @0x42d454 traced: word0 dispatch
3/4/5 (cmp/jb/jbe/je), else ret 0 (edi cleared
@0x42d587); all case paths ret 1 (edi=1).
Case4: cbmp-by-id word[obj+0x3c] -> FUN_448584.
Case5: FUN_44858c gate, FUN_4411c4, clear.
Case3: gates (44858c, [0x460ca0]!=-1,
FUN_417540), kind from dword[obj+0x3c]-0x2ba2
JT (kind0 getter*10, kinds1-3 getters), clamp
esi<=100 signed, percent word trunc-div100
of sar16(esp+2)*esi; nonzero -> FUN_448614.
Modelled: staticbar_case_42d454,
staticbar_ret_42d454, staticbar_kind_42d454,
staticbar_case0_scale_42d454,
staticbar_clamp_pct_42d454,
staticbar_pct_word_42d454.

Tests: assets 337/337 (case/ret matrix, kind
unsigned bounds, scale, signed clamp, percent
incl. negative/trunc), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: kind getters FUN_416a74/416adc/
416b2c/416bd4 contracts, default-kind esi
value (ja path), FUN_448584/448614 seams,
[0x4635ec]/[0x460ca0] globals, case3 esp+2
rect source (FUN_448530 pack).

## 5g110. Slice 294 results (vehStdButton dispatch)

vehStdButton @0x43b2fc traced: word4 skips
FUN_44858c gate (gate fail ret 0); dispatch
word-3 <=15 unsigned via JT @0x43b2bc (real
cases 3,4,5,8,9,12,13,16,18; 6,7,10,11,14,
15,17 -> default ret 0; ja -> default).
Return local [esp] (init 1). Word4 init:
alloc(1,0x1e) fail ret 0; fields from
obj+0x3c word, cbmp obj+0x40/44/48 (48 also
sets word+0x1c=1), sprt obj+0x4c. Modelled:
stdbutton_gate_43b2fc, stdbutton_case_43b2fc,
stdbutton_outcome_43b2fc,
stdbutton_init_fields_43b2fc.

Tests: assets 338/338 (gate incl. word4
u16 skip, JT map/default/ja, outcome matrix,
init field presence/values), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: case bodies 3/5/8/9/12/13/16/18,
local [esp] writers inside cases (ret seam),
FUN_448584 contract in init, obj+0x40..4c
field producers.

## 5g111. Slice 295 results (vehStdButton case bodies 5/9/18 + draw)

Case5 traced: release state+6/a/e via
FUN_4411c4 (nonzero only, then zero), state+
0x12 via FUN_4452fc, free block, clear obj,
FUN_4480e0. Case9: block+0x10 bit0 sets state
words +0x16/+0x18=1 and draws via FUN_43b264;
state+4 bit0 clear ret local, set -> FUN_
43b788 + FUN_448080(obj,0xc8). Case18:
FUN_43b788(obj, dword[state]). Draw helper
FUN_43b264: source priority A (word16!=0,
ptrA; null -> no draw, no fallback), else E
(word1a!=0, ptrE), else +6 ptr, via
FUN_448614. Modelled:
stdbutton_case5_cleanup_43b2fc,
stdbutton_case9_43b2fc, stdbutton_case18_43b2fc,
draw_source_43b264.

Tests: assets 339/339 (cleanup order/zeroing,
case9 flag matrix, case18 seam, draw priority
incl. no-fallback null), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: cases 3/8/12/13/16 bodies, FUN_
43b788 contract, draw FUN_448614 arg registers
(ecx/edx flag xor), FUN_4452fc vs 4411c4
release types.

## 5g112. Slice 296 results (vehStdButton cases 3/8/12/13/16)

Case3: draw only. Case12: block+0x10 bit set ->
word18/word16 gates then set16+draw; clear ->
word1c gate, set1a, state4 bit3 sound
FUN_422988(11), draw, ptr12/FUN_446874 gates
-> FUN_44684c+FUN_446028. Case13: word16/1a
enter gate, clear both+draw, ptr12/FUN_446874
(equality) -> FUN_446844. Case8: clear16+draw,
block+0x12/word18/state4-bit0-clear -> FUN_
43b788, clear18 uncond, state4 bit0 -> FUN_
4480e0. Case16: block+0x12+word16 -> FUN_
43b788; state4 bit1 timer FUN_448080 0xc8 vs
0x46 (shared tail @0x43b4dd). Completes all
real vehStdButton cases. Modelled:
stdbutton_case3_43b2fc, stdbutton_case12_43b2fc,
stdbutton_case13_43b2fc, stdbutton_case8_43b2fc,
stdbutton_case16_43b2fc.

Tests: assets 340/340 (all case flag routes),
engine 66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_446874/44684c/446844/446028
contracts (sound? anim?), FUN_43b788 contract,
state word16/18/1a/1c producers, case12 sound
id 11 meaning (FUN_422988 gtype tail).

## 5g113. Slice 297 results (dirty word + surface globals)

Census of [0x4714b0]/[0x461d88]/[0x461d8c]:
dirty word gate repeats at attach sites
(0x441527, 0x441ac2, 0x441e19) and wrappers
(0x442111, 0x442142): word==0 -> FUN_4421b0
insert with surface [0x4714b0]; nonzero ->
word:=0 skip. Setter FUN_4420ec word:=1.
Surface swap FUN_442374 exchanges
([0x4714b0]<->[0x4714c4], [0x4714b4]<->[
0x4714f0]). Init @0x440a7a stores surfaces,
links dirty pool 0x4697b0..0x4714b0 (4000
nodes stride 8, 0xf9f links), heads
[0x461d8c]/0x4714dc/0x4714c8. Modelled:
dirty_word_gate_461d88, dirty_mark_4420ec,
surface_swap_442374, dirty_pool_range_440a85,
surface_globals_init_440a7a.

Tests: assets 341/341 (gate u16 matrix, mark,
swap, pool range, init stores), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: dirty-list drain consumer (who
walks [0x461d8c] list to blit), FUN_4420ec
callers, surface pointer producers feeding
440a7a edx/eax, list heads 0x4714dc/0x4714c8
consumers.

## 5g114. Slice 298 results (dirty drain FUN_4423a4)

FUN_4423a4 traced: validate surface
[0x461cbc] fail -> exit; rect word[edx+6]==0
-> tail @0x4424df; else per-node loop:
dwords = ((word6-word4)+1)>>2 logical, rep
movsl copy; recycle node to pool [0x461d8c]
iff 0x4697b0<=node<0x4714b0 unsigned else
free FUN_44dc8c; next=[node] until 0. Row
address math (pitch imuls @0x442403-442440)
and tail validates ([0x461cc0]) remain seams.
Modelled: drain_entry_4423a4,
drain_node_dwords_4423a4, drain_recycle_4423a4,
drain_walk_4423a4.

Tests: assets 342/342 (entry matrix, dword
count incl. wrap, recycle bounds both edges,
walk), engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: row address/pitch math body,
FUN_4423a4 callers, tail @0x4424df contract,
list-head location ([esp] edx arg source).

## 5g115. Slice 299 results (drain row-address math)

Row math traced @0x442403-442458: dst base =
dword[S+0x20]+row*dword[S+0x10] (S=[0x461cbc]);
src base = dword[T+0x20]+s16(word[rect]) +
(sar16(dword[rect])+row)*dword[T+0x10]
(T=arg surface); row ptrs add zero-extended
word[node+4]; rows loop while
sar16(dword[rect+4]) > row signed, row++
after list exhaustion, state dword zeroed per
row @0x442494-44249b. Modelled:
drain_dst_base_4423a4, drain_src_base_4423a4,
drain_row_ptrs_4423a4, drain_rows_4423a4.

Tests: assets 343/343 (bases, ptr offset u16,
row counts incl. negative height), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: rect arg layout ([esp+4] ptr
fields), state cursor [esp+0xc] consumers,
surface pitch dword+0x10 producers, drain
callers.

## 5g116. Slice 300 results (vehStdStaticText)

Handler @0x43b1f4 traced: text=FUN_448440(obj);
word dispatch 3/4 else ret 0 (edi). Case4:
font id dword[obj+0x3c] or default 0x3aa6 ->
FUN_4498ec. Case3: null/empty text ret 1;
else rect pack FUN_448530 + FUN_43af40(text,
rect, dword[obj+0x40]). Modelled:
statictext_case_43b1f4, statictext_ret_43b1f4,
statictext_fontid_43b1f4, statictext_case3_43b1f4.

Tests: assets 344/344 (case/ret matrix, font
default incl. u32 wrap to 0, case3 branches),
engine 66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_448440 text source, FUN_
4498ec font-load contract, FUN_43af40 text
draw semantics, obj+0x3c/0x40 producers.

## 5g117. Slice 301 results (vehDynamicBar)

Handler @0x430bc0 traced: word-3 <=7 JT
@0x430ba0 (3 pct, 4 load, 5 clean, 6/7 ret0,
8 state, 9/10 clamp+sound); ja ret0; ret
esi 1/0. Case3 multiplier by obj+0x3c kind
(0x2b8f FUN_42303c, 0x2b91 FUN_450afc, /20+100
trunc, else default edi). Case9: word9+bit
arm [0x466470]=1, clamp sar16 block to
[0, sar16(esp2)-1], pct=108*x/div trunc,
sound -20*(100-pct) via FUN_423060/450acc by
kind, FUN_447e64 tail. Case8 stores FUN_
447a84 dx to [0x466470]. Modelled:
dynbar_case_430bc0, dynbar_ret_430bc0,
dynbar_pct_mult_430bc0, dynbar_clamp9_430cc2,
dynbar_pct9_430cc2, dynbar_sound9_430cc2,
dynbar_case8_word_430bc0.

Tests: assets 345/345 (case/ret, mult bounds
+trunc, clamp, pct, sound labels/arg, case8
word), engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: default edi multiplier source,
FUN_42303c/450afc/450acc device contracts,
case4/5 bodies beyond dispatch (load/clean
seams from vehStaticBar siblings), case9
arm call FUN_447a7c, div-by-zero esp2.

## 5g118. Slice 302 results (absolute device get/set)

FUN_450acc traced: gate word [0x462414]==0 ->
ret value unchanged; else clamp signed to
[-10000,0] (cmp 0xffffd8f0 jge, test jle),
push clamped + iface [0x4726d4], vfunc *0x3c,
ret vfunc result. FUN_450afc traced: gate==0
-> 0; else vfunc *0x18 out-param, ret out
value (no CS). FUN_42303c already modelled
slice 280. These feed slice-301 dynbar kind
0x2b91 paths. Modelled: device_clamp_450acc,
device_set_450acc, device_get_450afc.

Tests: assets 346/346 (clamp bounds incl.
INT_MAX, gated passthrough, fired arg/ret,
get gate u16), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: vfunc *0x3c/*0x18 contracts on
[0x4726d4] absolute device, gate producers,
FUN_450afc callers beyond dynbar.

## 5g119. Slice 303 results (vehWeapCharges)

Handler @0x42d1b8 traced: word 3/4/5 dispatch
else ret0 local. Case4 loads cbmp 0x2bf5 ->
global [0x466400]; case5 releases+clears it.
Case3: gates [0x460ca8]!=-1, FUN_41f064,
FUN_41d084 nonzero else ret0 direct; pct =
trunc(w*trunc(100*(v-r1)/v3)/100) (R1 fix:
idiv remainder r1 subtrahend, x100 scale,
rem=w-pct) via FUN_41d080x2/FUN_41d058, word
adjusts, draw FUN_448614 if pct!=0 and
global!=0. Modelled: charges_case_42d1b8,
charges_global_store_42d1b8,
charges_case3_gates_42d1b8, charges_pct_42d1b8,
charges_word_adjust_42d1b8.

Tests: assets 347/347 (case matrix, global
store, gates, pct incl. negative remainder,
word adjust), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_41f064/41d084/41d080/41d058
value contracts (weapon charges/max?), div
by edi/v3 zero guards, [0x460ca8] selection
global producers.

## 5g120. Slice 304 results (unit charge getters/clamp)

FUN_41d080: eax=[unit+0x32] (preserves edx/
ecx). FUN_41d058: zeroext word[unit+0x46].
FUN_41d084: zeroext word[unit+0x48].
FUN_41f064 clamp-set: value signed-clamped
to <= zeroext word46; if != [unit+0x32]
store + FUN_42aa6c refresh, ret refresh
result; else ret unit unchanged. Modelled:
unit_charge_get_41d080, unit_word46_get_41d058,
unit_word48_get_41d084, unit_charge_clamp_41f064.

Tests: assets 348/348 (getters incl. zeroext,
clamp above/at/below, negative signed keep,
changed/ret seam), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_42aa6c refresh return value
(unit ptr preservation), word46/48 field
identity (max charge?), FUN_41f064 callers
beyond charges gate, [0x460ca8] selection.

## 5g121. Slice 305 results (FUN_41f064 unit lookup)

FUN_41f064 traced: walk list [0x46555c]
(node data@[node], next@[node+4]); qualifying
iff word[data+0x30]!=0 and word[data+0x42]==0;
counter dec per qualify, return data when
counter==-1 (full dword) else last qualifying
or 0. Sibling FUN_41f09c counts qualifying
(arg16==0 waives word30 test). This is the
charges-case3 gate lookup ([0x460ca8] index).
Also renamed slice-304 clamp helper
41f064->41d064 (its true entry; R1-s304
observation). Modelled: unit_lookup_41f064,
unit_count_41f09c.

Tests: assets 349/349 (nth/last/skip/empty/
wrap index, count arg16 matrix), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: [0x46555c] list producers
(master unit list relation), word30/42 field
identity, FUN_41f064 other callers.

## 5g122. Slice 306 results ([0x46555c] master list)

Head struct @0x465554 (flags4 init FUN_41b8f0,
siblings 46556c/46553c/465580): layout {+0
flags,+4 elemsize,+8 first,+0xc last,+0x10
count} so first field is [0x46555c] (all
walker loads; 13 loads, no direct stores).
Producers: FUN_44e2d8 tail-insert wrapper
around pool_insert (spawn @0x41c089), head
accessor FUN_41cc9c. Consumers: callback
walk FUN_41c766, best-match FUN_41c78a
(skip flag20!=0, score<0 skip, strict <),
remove-by-data FUN_44e804 (@0x41c5a7).
Modelled: master_head_info_41b8f0,
master_head_ptr_41cc9c, list_insert_tail_44e2d8,
list_remove_data_44e804, master_walk_41c766,
master_best_41c78a.

Tests: assets 350/350 (head fields, accessor,
insert ret/store, remove hit/miss, walk,
best incl. tie/flag/negative), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_446994 score contract,
spawn-path insert callers beyond @0x41c089,
sibling heads 46556c/46553c/465580 roles,
callback registrations FUN_44eaac sites.

## 5g123. Slice 307 results (vehTabButton)

Handler @0x42d6e0 traced: word dispatch
3 click (gate else ret0), 4 init (alloc(1,8)
fail ret0; kind sub-dispatch FUN_4482e4 ax:
0x21 cbmp2b6f, 0x22 cbmp2b6d, 0x23/24/25/26/
27/29/170/171/173 cases else ret1), 5 clean
(gate0 ret1), 9/18 act (sound FUN_422988(10),
gate0 ret0, selection swap [0x4662a0],
FUN_447e64 refresh, FUN_447b5c rect), other
ret0. Modelled: tabbutton_case_42d6e0,
tabbutton_outcome_42d6e0, tabinit_kind_42d761.

Tests: assets 351/351 (case map, outcome gate
matrix, kind ranges incl. gaps), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: init kind case bodies beyond
0x21/22 (cbmp ids), act-case selection logic
(FUN_41f3e8, [0x46639e] arm), click draw tail
FUN_448614 args, [0x4662a0] selection global.

## 5g124. Slice 308 results (tabinit kind bodies)

All eleven kind cases traced: uniform pattern
FUN_448114(arg) -> FUN_4482b4 -> [state+4];
cbmp kinds 21/22/23/24/25/26 load ids
2b6f/2b6d/2b71/2b73/2b75/2b77 -> [state];
zero kinds 27/171/170/173/29 store 0 ->
[state], args 18/19/1a/2a/1b. Completes
slice-307 init dispatch. Modelled:
tabinit_params_42d761, tabinit_fields_42d761.

Tests: assets 352/352 (full param table,
unmapped gaps, field stores both variants),
engine 66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_448114/4482b4 argument
contracts (sound/string ids?), cbmp asset
identity for ids 2b6d-2b77, kind word
producers (FUN_4482e4).

## 5g125. Slice 309 results (FUN_448114/4482b4/4482e4)

FUN_448114 traced: eax=[0x461ef8] default obj2
ret (edx kind arg preserved for next call).
FUN_4482e4: ax=word[obj0] ret. FUN_4482b4
traced: zeroext word[obj0] vs full edx target
je return obj; else recurse child list at
obj+0x2c (node data@[node], next@[node+4])
preorder, 0 if none. Explains tabinit state+4
values: tree search from default obj2 by kind
arg. Modelled: default_obj2_448114,
obj_word0_4482e4, tree_find_4482b4.

Tests: assets 353/353 (global passthrough,
word0 mask, preorder root/deep/sibling,
not-found, full-width target compare), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: [0x461ef8] obj2 tree producers,
child list at +0x2c builders, FUN_4482b4
callers beyond tabinit, cycle safety (none
in binary).

## 5g126. Slice 310 results (vehMinimap)

Handler @0x42dacc traced: word-3 <=7 JT
@0x42daac (3 draw FUN_431f24, 4 FUN_431b70,
5 FUN_431cb4, 6/7 ret0, 8 FUN_447a84,
9 bit->FUN_432224(block+2)+FUN_447a7c,
10 bit->FUN_432224 else ret1); ja ret0.
Modelled: minimap_case_42dacc,
minimap_ret_42dacc, minimap_bitcall_42dacc.

Tests: assets 354/354 (case map incl. ja,
ret matrix, bitcall matrix), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_431f24/431b70/431cb4 draw
contracts, FUN_432224 block+2 semantics,
case8 FUN_447a84 result use, block+0x10 bit
producers.

## 5g127. Slice 311 results (minimap callees)

FUN_431f24 draw: counter [0x461390]++ parity
gates blit (even) vs helper-only (odd); mode
[0x4664e4] JT @0x431f04 (8 cases, 3/4 end).
FUN_431b70 init: [0x4664c4]=obj, cbmp 0x1770
->[0x4664e0] (0 -> assert end), font FUN_
443c6c(0x32,str) ->[0x4664d0]. FUN_431cb4
cleanup: unconditional releases + conditional
FUN_449d6c clears [4664d4/cc/c8]. Modelled:
minimap_draw_parity_431f24,
minimap_drawcase_431f24, minimap_init_431b70,
minimap_cleanup_431cb4.

Tests: assets 355/355 (parity incl. wrap, JT,
init stores/assert branch, cleanup matrix),
engine 66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: draw case bodies @431f6a-431fb4,
FUN_431d4c helper, FUN_443c6c load contract,
cbmp 0x1770 identity, mode [0x4664e4] setter
FUN_431d38 (store triple traced).

## 5g128. Slice 312 results (minimap draw case bodies)

Draw cases traced: mode0 FUN_41729c(0,
0x432024); mode1 master walk FUN_41c768
(0x432160); mode2 41729c(1); mode5 41729c(2)
via shared @0x431fc3; mode6 41729c(0)+(1)
falling into mode1 walk; mode7 walkpair
(0x431fd8,0x431ff8)+41729c(2,0x431ff8);
modes3/4/>7 straight to tail FUN_431dfc.
Mode store FUN_431d38 writes triple
[4664e4/dc/e8]. Callback bodies @431fd8/f8
gate on FUN [4664dc] ax test. Modelled:
minimap_drawcase_calls_431f24,
minimap_mode_store_431d38.

Tests: assets 356/356 (all mode sequences
incl. fallthroughs and >7 tail), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_41729c registration
contract, callback bodies 431fd8/431ff8/
432024/432160 semantics, FUN_431dfc tail.

## 5g129. Slice 313 results (minimap callback gates)

FUN_41729c traced: walk [0x4644d4] list,
call fn(data) iff mode==2 or word[data+0x74]
==mode (16-bit compares). Callbacks @431fd8/
431ff8: call *[0x4664dc]([0x4664e8],unit),
ax==0 skip else 432160/432024(unit).
FUN_432160 gates: 41cb70 ax==0 end, 41cca8
!=0 end, 41f11c ax!=0 end, 41f124 ax!=0 end,
else draw math. Modelled: mode_walk_41729c,
minimap_cb_gate_431fd8, unit_draw_gate_432160.

Tests: assets 357/357 (walk mode2-all/match/
u16, cb gate skip/call, draw gate chain),
engine 66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 432024 draw body, 432160 draw
math tail, [4664dc] fnptr + [4664e8] arg
producers (mode store FUN_431d38), word74
field identity, 41cb70/41cca8/41f11c/41f124
predicates.

## 5g130. Slice 314 results (minimap draw math)

FUN_432024 traced: gates 4112a4/415258 ax;
scale pair trunc(sar16(g)*u16(word)/sar16(g))
packed (q1-1,q2-1,2,2); FUN_448a2c color
1/3 by FUN_41725c ax; pulse q3=trunc(
(unit+0x20c+0xbb8-tick)/200), sel match
FUN_41728c vs FUN_41f3e8 ax, strict 0<q3<20
expand rect (-q3,-q3,+2q3,+2q3) FUN_4488a4
arg 0x50. FUN_432160 tail same scale without
dec, FUN_448a2c arg2. Modelled:
minimap_scale_432024/432160 (+_mm_scale),
minimap_432024_gates, minimap_pulse_432024,
minimap_rect_expand_432024.

Tests: assets 358/358 (scale pairs both
variants, gates, pulse branches/bounds,
expand), engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_415978/40511c/41c9b4 rect
getters, globals 4664b6/b8/be/c0 identity
(surface dims?), FUN_448a2c/4488a4 draw
contracts, unit+0x20c deadline producers.

## 5g131. Slice 315 results (vehGoalDisp)

Handler @0x4311a0 traced: word 3/4/5 dispatch
else ret0. Case4: font 0x3aa6 load, globals
[0x466318]=trunc(FUN_448574(obj)/s16(FUN_
4499d0(0x41))), [0x466314]=s16(FUN_4499d0)
*[0x466318]. Cases3/5: FUN_44e670(0x460cc4)
clear first; case3 then FUN_40744c(0x43105c,
esp)+FUN_448520+FUN_431134 draw. Modelled:
goaldisp_case_4311a0, goaldisp_outcome_4311a0,
goaldisp_case4_4311a0.

Tests: assets 359/359 (case/outcome matrix,
case4 metrics incl. negative trunc), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4499d0 metric id 0x41
meaning, FUN_448574 value contract, FUN_
44e670 clear semantics on head 0x460cc4,
FUN_431134 goal draw body.

## 5g132. Slice 316 results (vehEffect)

Handler @0x431290 traced: word 3/4/5/16
dispatch else ret0. Case4 loads six cbmps
(2bc4,2bc6,2bc5,2bc8,2bc7,2bc9 -> globals
4664a0/9c/98/94/90/8c + a4=0, 88=0x11).
Case5 unconditional release+zero all six
+ a4, FUN_4480e0. Case3 gates sel/lookup
else kind&0xff JT @0x431258 source select
into [4664a4]. Case16 four ret1 gates then
draw loop. Modelled: effect_case_431290,
effect_outcome_431290, effect_loads_431290,
effect_cleanup_431290, effect_kindsrc_431290,
effect_case16_gates_431290.

Tests: assets 360/360 (case/outcome matrix,
load store order, cleanup lists, kindsrc
ranges incl. ja, case16 gate chain), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: case3 draw tail @0x431516+,
case16 draw loop body, FUN_41cd00 kind
getter, cbmp ids 2bc4-2bc9 identity.

## 5g133. Slice 317 results (vehObjPhoto + vehMultiTab)

vehObjPhoto @0x431634 traced: words 4/5
early ret0; sel [0x460cac]==-1 ret0; FUN_
4269ac gate 0 ret0; word<3 ret0, ==3 draw
FUN_448614 if FUN_426af0 ax!=0 else ret1,
==9 bit->405550 draw else ret1, other ret0.
vehMultiTab @0x43170c: word6 store dx from
FUN_43174c to word[0x45e0f8] ret edx, word7
store 0 ret1, else ret0. Modelled:
objphoto_outcome_431634, multitab_43170c.

Tests: assets 361/361 (outcome chain order,
draw branches, multitab stores/rets), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4269ac/426af0 contracts,
word[0x4663a0] key identity, FUN_405550
draw, vehMultiplayer @0x4316d4 body (word3
draw else tabbutton tailcall traced only).

## 5g134. Slice 318 results (vehMultiplayer + color)

vehMultiplayer @0x4316d4 traced: word==3 ->
rect pack + FUN_432e54 color + FUN_448a2c
draw ret1; else tailcall vehTabButton
(preserved args). FUN_432e54: state null ->
0; field+0x118 JT @0x432e40 idx0..4 ->
2c/41/50/62/85, >4 -> 0x85. Modelled:
multiplayer_outcome_4316d4, mp_color_432e54.

Tests: assets 362/362 (branch matrix incl.
u16 word, color JT + ja/null), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_432b8c state getter, FUN_
44c924 pre-call, field+0x118 identity,
FUN_448a2c draw contract (shared with
minimap tail), tabbutton ret passthrough
seam values by word.

## 5g135. Slice 319 results (vehHelp)

Handler @0x431868 traced: word-3 <=3 JT
@0x431858 (3 draw pack+FUN_431a04, 4 metrics
font 0x3aa2 -> globals 46634c/466358 +
word4664a8=0, 5 clear FUN_44e670(0x460cd8),
6 arm-once word[4664a8] -> FUN_43193c);
ja ret0, all cases ret1. Modelled:
help_case_431868, help_ret_431868,
help_metrics_431868, help_arm_431868.

Tests: assets 363/363 (case map/ja, ret,
metrics incl. negative, arm u16), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_431a04 draw body, FUN_
43193c arm body (string lookup 44e02e +
tree search 4482b4 traced head only),
[0x4664a8] word reset sites (case4 + effect
case3 shared global), help text assets.

## 5g136. Slice 320 results (vehWeapRecharge)

Handler @0x42d310 traced: word 3/4/5 else
ret0-local. Case4 cbmp 0x2bf6->[0x466404];
case5 release+clear if nonzero. Case3 gates
sel/lookup/word48!=0 else ret0 direct; pct =
trunc(ebx*mult/edi) where mult=idiv remainder
r (or edi if r==0), rem=ebx-pct; word adjust
shared with charges; draw if pct!=0 and
global!=0. Modelled: recharge_case_42d310,
recharge_global_store_42d310,
recharge_outcome_42d310, recharge_pct_42d310.

Tests: assets 364/364 (case/global/outcome
matrix, pct incl. r==0 fallback and negative
remainder), engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
UNVERIFIED: word48 field identity (max
charge divisor), FUN_41d084 callers beyond
charges/recharge, cbmp 0x2bf6 identity.

## 5g137. Slice 321 results (vehSubtitle)

Handler @0x430e9c traced: word-3 <=6 JT
@0x430e80 (3 draw gated byte[4657aa]+FUN_
44858c, 4 load cbmp 2bb4, 5 clean release
gate-result, 6/7/8 ret0, 9 toggle byte);
ja ret0. Modelled: subtitle_case_430e9c,
subtitle_ret_430e9c, subtitle_draw_gate_430e9c,
subtitle_clean_gate_430e9c,
subtitle_toggle_430e9c.

Tests: assets 365/365 (case map/ja, ret,
draw/clean gates, toggle), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: byte[0x4657aa] subtitle-enabled
flag producers, FUN_448614 draw args in
word3 (ecx/ebx/edx zeroed), cbmp 2bb4
identity, FUN_447e64 toggle refresh.

## 5g138. Slice 322 results (vehShowWeap)

Handler @0x430dc4 traced: word-3 <=6 JT
@0x430da8 (3 draw gated byte[4657a9]+gate,
4 load cbmp 2bb4, 5 clean, 6/7/8 ret0,
9 toggle byte[4657a9] with FUN_41efdc when
new==0 else FUN_41ef90, FUN_447e64 refresh);
ja ret0. Sibling of subtitle (slice 321)
with own toggle byte. Modelled:
showweap_case_430dc4, showweap_ret_430dc4,
showweap_draw_gate_430dc4,
showweap_clean_gate_430dc4,
showweap_toggle_430dc4.

Tests: assets 366/366 (case map/ja, ret,
gates, toggle branches 0/1/0xFF), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_41ef90/41efdc contracts,
byte[0x4657a9] producers, cbmp 2bb4 shared
with subtitle load, draw FUN_448614 args.

## 5g139. Slice 323 results (vehWeapRange)

Handler @0x42ceec traced: word 3/4/5 else
ret0. Case4 loads cbmp 2bc2/2bc3 ->
[4663fc/f8] + font 0x3aa2. Case5 unconditional
release+zero both. Case3 gates sel/lookup;
branch chain FUN_41cf6c -> path1 fc, FUN_
41cf9c -> path2 f8 (identical scale math:
unsigned div10 clamp9, pack (0,prod,sar172,
qx)), FUN_41cfd0 -> text FUN_402f98, else
FUN_41cfe4/FUN_41cdd8 gates -> text direct.
Modelled: range_case_42ceec,
range_outcome_42ceec, range_loads_42ceec,
range_cleanup_42ceec, range_scale_42ceec,
range_branch_42ceec.

Tests: assets 367/367 (case/outcome, loads,
cleanup, scale clamp/pack, branch chain),
engine 66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_41cf6c/41cf9c/41cfd0/41cfe4/
41cdd8 predicates, FUN_41d0d8 value getter,
snapshot rect [443174] fields, text paths
402f98/43af40 format args.

## 5g140. Slice 324 results (vehWeapPhoto)

Handler @0x42cd54 traced: words 4/5 early
ret0; sel/lookup gates ret0; JT @0x42cd28
words3..13 (3 photo: FUN_41c5f0 null ret1,
pre-draw gates, center pack trunc-halve
sar diffs -> pack2 words; 9 bit/FUN_41cca8
branches; 12/13 single calls; others ret0
local). Modelled: weapphoto_case_42cd54,
weapphoto_outcome_42cd54,
weapphoto_center_42cd54, weapphoto_word3_gates_42cd54,
weapphoto_word9_42cd54.

Tests: assets 368/368 (case map incl. early/
ja, outcome chain, center incl. negative
odd halve, word3/9 gates), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_41c5f0 photo getter, FUN_
416724/41cca8 predicates, snapshot rect
FUN_443174 fields, FUN_405550 draw (shared
minimap tail), calls 41ef50/41ef70.

## 5g141. Slice 325 results (vehCrewWeapCharges)

Handler @0x42cb90 traced: word 3/4 else
ret0-local. Case4 font 0x3aac only. Case3:
gates [460ca0]==-1 ret0, FUN_417540==0 ret0,
unit FUN_416734==0 ret1, word48<=0 ret1;
quotients max/48 + charge/48 formatted via
FUN_44de30 (fmt 0x45c700), centered text
FUN_449810, remainder percent (slice-320
form) bar rects pack2 x2, FUN_448aa4 twice
with w2 decremented between. Modelled:
crewcharges_case_42cb90,
crewcharges_outcome_42cb90,
crewcharges_quotients_42cb90,
crewcharges_center_42cb90,
crewcharges_pct_42cb90, crewcharges_rects_42cb90.

Tests: assets 369/369 (case/outcome matrix,
quotients, center trunc, pct, rects), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_416734 unit getter, format
string 0x45c700 layout, FUN_449a00/449810
text contracts, FUN_448aa4 bar draw,
[460ca0] selection identity.

## 5g142. Slice 326 results (vehCrewPhoto)

Handler @0x42c0b4 traced: outer word4 load
cbmp 2bb5/2f94 -> [4663c0/bc] ret1, word5
conditional cleanup (release+zero only
nonzero globals, in c0,bc order) ret1,
else selpath. Sel gates [460ca0]==-1/full
dword ret0, FUN_417540==0 ret0; inner
words 3 draw (416720/416be0 primary then
415238/[4663c0] alt draw, both ret1),
9 (block+0x10 bit1 -> draw 405550 else
FUN_42a868), 12/13 (FUN_417180/4171b4),
26 (FUN_416720 gate -> FUN_448754); other
inner words ret0-local. Modelled:
crewphoto_outer_42c0b4,
crewphoto_sel_gates_42c0b4,
crewphoto_inner_42c0b4,
crewphoto_loads_42c0b4,
crewphoto_cleanup_42c0b4,
crewphoto_word3_primary_42c0b4,
crewphoto_word3_alt_42c0b4,
crewphoto_word9_42c0b4,
crewphoto_word26_42c0b4,
crewphoto_outcome_42c0b4.

Tests: assets 370/370 (outer/loads, cleanup
conditional matrix (0/nz)x2, sel gates incl.
priority, inner map incl. 26, outcome
matrix, word3 primary/alt incl. ax mask,
word9 bit, word26 gate), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_417540 lookup, FUN_416720/
416be0/415238 photo getters, FUN_448754/
443174/448614 draw args, FUN_417180/4171b4
contracts, cbmp 2bb5/2f94 identities.

## 5g143. Slice 327 results (vehCrewWeapPhoto)

Handler @0x42c3cc traced: words 4/5 early
ret0; sel gate [460ca0]==-1 ret0, FUN_
417540==0 ret0, FUN_416734==0 ret0 (two-step
unit/kind chain); JT @0x42c3a0 words3..13
(3 photo: FUN_41c5f4 null ret1 else center
pack (objrect-snap halves via sarhi legs,
FUN_44add0) + FUN_448614; 9 store/find/
apply sequence FUN_41f024(0x21)->[460ca8],
FUN_4482b4([460c9c],0x21), FUN_447db8(,9),
FUN_42aa6c; 12/13 FUN_417180/4171b4 on
417540 unit; others ret0). Modelled:
crewweapphoto_case_42c3cc,
crewweapphoto_outcome_42c3cc,
crewweapphoto_center_42c3cc,
crewweapphoto_word3_42c3cc,
crewweapphoto_word9_42c3cc.

Tests: assets 371/371 (case map incl.
early/ja, outcome chain incl. 416734 gate,
center incl. negative odd halve, word3
null, word9 constant sequence), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_41c5f4 photo getter,
FUN_416734 kind getter, FUN_41f024,
FUN_447db8 apply, snapshot rect layout
(objrect esp+8 vs snap esp), FUN_448614
draw args.

## 5g144. Slice 328 results (vehButReact)

Handler @0x42c558 traced: word-3 <=6 JT
@0x42c53c (3 word3 react, 4 load cbmp
2b79->[4663cc]+FUN_448530 pack, 5 clean
unconditional release+zero, 6/7/8 ret0,
9 word9 cycle); ja ret0. Word3/9 share
signed gates ([460ca0]<0 signed jl,
[460ca4]!=0, FUN_417540==0) all jumping
to ret1 (mov edi, no xor). Word3 stores
low16(word[4663ca]*dword[unit+ee]) ->
[4663c6]. Word9: q1=trunc(sarhi([4663c6])/
3), q2=trunc(sarhi(block0)/q1), ecx=q2+1
clamped >3 ->3 (signed), toggle ecx^=ee
when equal, store [unit+ee], ==3 ->
FUN_414bc4, FUN_41883c, store cx. Modelled:
butreact_case_42c558, butreact_ret_42c558,
butreact_gates_42c558, butreact_loads_42c558,
butreact_cleanup_42c558, butreact_word3_42c558,
butreact_word9_42c558.

Tests: assets 372/372 (case map/ja, ret
matrix incl. gate-fail ret1, signed-gate
discriminators (0x80000000), loads/cleanup,
word3 product, word9 main/toggle/clamp/
negative pins), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_448530 pack args (obj,obj),
eax upper bits at word9 imul (preserved
from FUN_41883c return), FUN_414bc4/
41883c contracts, [4663c4] rect base
producers, q1==0 idiv fault domain.

## 5g145. Slice 329 results (vehBigHealth)

Handler @0x42c6e0 traced: words 3/4/5 else
ret0-local. Case4 five cbmp loads in order
2ba8->[4663d8], 2ba7->[4663dc], 2ba6->
[4663e0], 2ba9->[4663d4], 2baa->[4663d0].
Case5 conditional cleanup per global in
d8,dc,e0,d4,d0 order. Case3 gates ret1;
sprite select: special path (FUN_415424
ax!=0, FUN_417268 ax==0, valA==0) draws
[4663d4] then ecx=FUN_416be8, sprite
[4663d0]; else signed bands valA<0x19->
d8, <0x46->dc, else e0. Bar:
pct=trunc(sarhi(pack+4)*ecx/100),
remaining pack, word stores + draw gates
(pct!=0, sprite!=0). Modelled:
bighealth_case_42c6e0, bighealth_outcome_42c6e0,
bighealth_loads_42c6e0, bighealth_cleanup_42c6e0,
bighealth_draw_gates_42c6e0,
bighealth_sprite_42c6e0, bighealth_bar_42c6e0.

Tests: assets 373/373 (case/outcome, loads
order, cleanup conditional matrix, gates,
sprite special/band boundaries 0x18/19,
0x45/46 + negative, bar incl. pct0/sprite0/
negative pins), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_416ba0/416be8 value getters,
FUN_415424/417268 predicates, FUN_448530
pack layout (esp+0 pack fields at +4/+6),
FUN_448614 draw args, band sprite semantics.

## 5g146. Slice 330 results (vehECG)

Handler @0x42c94c traced: word-3 <=0xd JT
@0x42c914 words3..16 (3 noop ret1, 4 load,
5 clean, 6-11 ret0, 12/13 timer, 14/15
ret0, 16 draw); ja ret0-local. Load cbmp
2bb7->[4663f4], 2bb8->[4663f0], 2bb9->
[4663ec], 2bba->[4663e8] + FUN_4480b0.
Clean unconditional release+zero f4,f0,
ec,e8 + FUN_4480e0. Timer: FUN_422988
(0xe5)->[4663e4]; FUN_422c24(0xe5,
[4663e4]). Draw gates (FUN_4485d4 ax,
[460ca0]==-1, FUN_417540) ret0-direct;
sprite by FUN_416b98>0 unsigned branch
(FUN_417268 ax: f4/ec) else FUN_416be0
(f0/e8); blink when [461318] % FUN_44857c
==0; phase word stores from two unsigned
mods of tick, pack (rem2,1), tick++.
Modelled: ecg_case_42c94c,
ecg_outcome_42c94c, ecg_loads_42c94c,
ecg_cleanup_42c94c, ecg_timer_42c94c,
ecg_sprite_42c94c, ecg_blink_42c94c,
ecg_phase_42c94c.

Tests: assets 374/374 (case map incl.
noop/ja, outcome incl. draw gate chain +
ax mask, loads order, cleanup order,
timer dict, sprite 4-way incl. unsigned
>0 pin, blink rem, phase mods), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4480b0/4480e0 contracts,
FUN_422988/422c24 timer semantics + [4663e4]
users, FUN_416b98/417268/416be0 predicates,
FUN_44857c divisor getter, [461318] tick
writers besides this incl, snapshot layout.

## 5g147. Slice 331 results (vehHead)

Handler @0x42fafc traced (large): prelude
FUN_4485d0 x2 seam, kind13=(FUN_4482e4 ax
==0x13), small=(FUN_44857c<0x14 signed),
local ret=1. Dispatch words 3 draw, 4
load, 5 clean, 9, 11, 12/13 gate-calls,
26/27 counters; else ret0-local. Load:
arg by kind13 (44858c vs 44dc6c(1,14)),
conditional cbmp loads 2bcb->[46132c] /
305c->[461330]. Clean: kind13==0 gate
free FUN_44dc8c, conditional releases.
Word3: snap word=2 if kind13, pack1
sarhi sums -3 with small dec, fnptr
416728/416724 by small, color bands
0x4f/0x2c/0x40, bar1 pct packs + dec,
bar2 pct2 packs (0x5d). Word11/9 bit
gates; 26/27 counter dec + bit/258/1ac/
plain branches + signed tail. Modelled:
head_prelude_42fafc, head_case_42fafc,
head_outcome_42fafc, head_fnptr_42fafc,
head_load_42fafc, head_clean_42fafc,
head_word3_snapword_42fafc,
head_word3_pack1_42fafc,
head_word3_offset_42fafc,
head_gatecall_42fafc, head_word11_42fafc,
head_word9_42fafc, head_counter_42fafc,
head_color_42fafc, head_bar1_42fafc,
head_bar2_42fafc.

Tests: assets 375/375 (prelude signed/
exact pins, case map, fnptr word mask,
load conditional matrix, clean free gate,
pack1 small dec, offset, gatecall/word11/
word9 matrices, counter bit/tail incl.
wrap, color band boundaries, bar1/bar2),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_4485d0 prelude arg chain,
FUN_44dc6c alloc, FUN_44857c/44319c centering
in word3 frame2, FUN_416724/416728 getters,
FUN_415258/4151ac predicates, FUN_443c5c
tail args (0x50/0x42f178, 0xc8/0x42f18c),
bar rect esp+10 pack field identities,
[esp-2] operand in pack1 dx leg.

## 5g148. Slice 332 results (vehDebug)

Handler @0x42f06c traced (tiny): word 3/4
else ret0. Word3: FUN_44986c(eax=0xee,
edx=0x2c, ebx=0x4662b0) ret1. Word4:
FUN_4498ec(0x3aa4) font ret1. Modelled:
debug_case_42f06c, debug_outcome_42f06c,
debug_word3_42f06c.

Tests: assets 376/376 (case/outcome,
word3 constant call args incl. font seam),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_44986c contract (args
0xee/0x2c/0x4662b0), [0x4662b0] field
identity, FUN_4498ec font 0x3aa4 use.

## 5g149. Slice 333 results (vehTeamTab)

Handler @0x42f0b4 traced: word3 only else
ret0-local. Word3: [46637c]==0 ret1;
assign loop over list [4661e0] (id at +0,
next at +4): slot ebx from 0x130, FUN_
415424(id) ax gate (0 consumes no slot),
assign via FUN_4482b4/FUN_44858c store,
FUN_447b5c when FUN_4485d4==0, ebx++
signed >0x13b exits (max 12 assigns);
clear loop from current slot to 0x13b:
store 0, FUN_447a90 when FUN_4485d4!=0.
Modelled: teamtab_case_42f0b4,
teamtab_outcome_42f0b4,
teamtab_global_gate_42f0b4,
teamtab_loop1_42f0b4, teamtab_apply_gate_42f0b4,
teamtab_loop2_42f0b4.

Tests: assets 377/377 (case/outcome, global
gate, loop1 list_end/empty/no-assign and
slot_overflow at 12 assigns, apply gate
incl. ax mask, loop2 cleared/applied from
mid/overflow-start/full-start), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: [46637c] global producers,
[4661e0] list producers, FUN_415424
predicate, FUN_4482b4 tree slots 0x130+
semantics, FUN_447a90 vs 447b5c roles,
loop1 overflow-vs-list_end when list ends
exactly at slot 0x13c (binary checks
overflow right after increment).

## 5g150. Slice 334 results (vehTeamMember)

Handler @0x42f1cc traced: word-3 <=0xa JT
@0x42f1a0 words3..13 (3 draw-text: gate
FUN_44858c/dword!=0, pack via FUN_448530
then word+2+=2, FUN_416d08+FUN_43af40
ebx=2; 4 load FUN_44dc6c(1,14) alloc +
font 0x3aa2; 5 clean gate-free FUN_44dc8c
+store0; 9 block-bit/FUN_415330 draw vs
FUN_42a868 paths; 12/13 gate-calls
417180/4171b4; others ret0); ja ret0.
All gate failures ret1. Modelled:
teammember_case_42f1cc,
teammember_outcome_42f1cc,
teammember_load_42f1cc,
teammember_clean_42f1cc,
teammember_gatecall_42f1cc,
teammember_word3_42f1cc,
teammember_word9_42f1cc.

Tests: assets 378/378 (case map/ja,
outcome, load dict, clean gate, gatecall
matrix, word3 gates + word2 wrap pin,
word9 bit/415330 matrix), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44dc6c alloc contract,
FUN_416d08 text getter, FUN_43af40 args
(ebx=2 vs obj40 in s300), FUN_415330
predicate, FUN_448530 pack fields.

## 5g151. Slice 335 results (vehTeamMemberWeap)

Handler @0x42f370 traced: word-3 <=6 JT
@0x42f354 words3..9 (3 draw: 4-deep gate
chain FUN_44858c -> dword[gate] ->
FUN_416734 -> FUN_41c5f8 chained eax,
then FUN_448614 zeroed args; 4 chained
FUN_4485d0->44858c->448584; 5 FUN_448584
(obj,0) no gate/free; 6-8 ret0; 9 gate
chain then slice-327 word9 sequence
FUN_41f024->[460ca8], 4482b4, 447db8(9),
42aa6c); ja ret0. All gate failures ret1.
Modelled: teammemberweap_case_42f370,
teammemberweap_outcome_42f370,
teammemberweap_word45_42f370,
teammemberweap_word3_42f370,
teammemberweap_word9_42f370 (reuses
crewweapphoto_word9_42c3cc seq).

Tests: assets 379/379 (case map/ja,
outcome, word45 constants, word3 4-gate
matrix incl. dword mask, word9 gates +
seq equality with slice-327 dict), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4485d0 chained-eax arg,
FUN_416734/FUN_41c5f8 getters, FUN_448614
draw args, FUN_41f024 edx register at call
(unit ptr preserved?).

## 5g152. Slice 336 results (vehTeamMemberReact)

Handler @0x42f47c traced: word-3 <=6 JT
@0x42f460 words3..9 (3 draw-icon: index =
word[gate+0xc] + 2*dword[unit+0xee] into
8-slot table [466418] no bounds check,
FUN_448614; 4 load-table: 8 slots, empty
slots cbmp-loaded from word table
[46131c] ids; 5 clean-table conditional
release+zero; 8 cycle: gate word[gate+c]
nonzero, inc [unit+ee] reset >=4 signed,
clear word, FUN_414bc4 iff final==3;
9 bit-gated store word[gate+c]=1 +
refresh calls; 6/7 ret0); ja ret0.
Modelled: teamreact_case_42f47c,
teamreact_outcome_42f47c,
teamreact_load_42f47c, teamreact_clean_42f47c,
teamreact_word3_42f47c, teamreact_word9_42f47c,
teamreact_word8_42f47c.

Tests: assets 380/380 (case map/ja,
outcome, load conditional matrix over
8 slots, clean conditional, word3 index/
slot math, word9 bit/gates, word8 inc/
reset/call incl. wrap pin), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: table words [46131c] identities
(8 cbmp ids), index bounds (word3 can
overflow the 8-slot table — binary has no
check), FUN_447a84 call in word8, FUN_414bc4
args (eax=unit preserved), [unit+0xee]
field identity (reaction index).

## 5g153. Slice 337 results (vehCmdBut)

Handler @0x42b69c traced (large): pre-
dispatch gate FUN_44858c(obj)==0 -> ret0
direct xor, bypassed only by word4.
Dispatch words3..15 JT @0x42b668: 3 draw
(sprite [46632c]/[466330] by state word+c,
pack (val44857c-4,0), snap words,
FUN_44986c(3, word_c+4)); 4 load font
0x3aa3 + FUN_44dc6c(1,0x10) alloc gate;
5 clean free gate-state + store0; 8
clear-c-first then block12/10-bit gated
store [4662a8] 1/4 + single/list apply
FUN_443c5c, always clear word_e; 9 sound
11 + set words c/e; 12/13 word c/e gate
set/clear; 15 chain: [45e14c] word /
tree FUN_4485d4 -> ret0-direct, gate/
FUN_452448 tick mismatch -> ret0-local,
else store [4662a8]=4, set word_c,
single/list apply, tail calls. Modelled:
cmdbut_case_42b69c, cmdbut_outcome_42b69c,
cmdbut_load_42b69c, cmdbut_word3_42b69c,
cmdbut_word9_42b69c, cmdbut_word12_42b69c,
cmdbut_word13_42b69c, cmdbut_word8_42b69c,
cmdbut_word15_42b69c.

Tests: assets 381/381 (case map/ja,
outcome incl. pregate bypass word4 and
word15 direct/local ret0 flavors, load
alloc gate, word3 sprite/pack/snap/call
pins, word9/12/13 matrices, word8
store/apply matrix, word15 body),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_44858c pre-gate state
lifetime (esi reused by word5/8/12/13),
FUN_44dc6c(1,16) alloc, FUN_452448 tick
getter, [4662a8] consumers, FUN_443c5c
apply args, word15 ecx=4 preservation
across FUN_422988, [46638c] tree head.

## 5g154. Slice 338 results (vehCommMsgs)

Handler @0x42eb6c traced: words 3/4/5 else
ret0. Word4 load: font FUN_4498ec(0x3aa6,
0x42eac0), [466414]=FUN_443c6c(1000),
[466338]=trunc(FUN_448574(obj)/s16(FUN_
4499d0(0x41))), [466344]=that*s16(metric
again). Word5 clean: [466414]!=0 ->
FUN_443d84+zero, list clear FUN_44e670
(0x460cb0). Word3 draw: FUN_448520 pack
then callee FUN_42ec70: scroll clamp on
[466348] vs count FUN_44e708 (signed
keep/set count-1), node walk FUN_44e7e4
from scroll index, y<limit[466344] signed
loop drawing via FUN_44986c stepping
s16 metric height. Modelled:
commmsgs_case_42eb6c, commmsgs_outcome_42eb6c,
commmsgs_load_42eb6c, commmsgs_clean_42eb6c,
commmsgs_scroll_42ec70, commmsgs_drawloop_42ec70.

Tests: assets 382/382 (case/outcome, load
trunc incl. negative metric pins, clean
conditional, scroll signed matrix incl.
equal case, drawloop limit/availability
pins), engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
UNVERIFIED: FUN_443c6c(1000) font alloc,
FUN_443d84 release, list head 0x460cb0
producers (FUN_44e708/44e7e4/44e670
semantics), [466348] scroll writers
outside callee, FUN_44986c draw args,
metric 0x41 identity (line height).

## 5g155. Slice 339 results (vehFileList)

Handler @0x4308c4 traced: word-3 <=6 JT
@0x4308a8 words3..9 (3 draw via callee
FUN_430838 — identical signed scroll
clamp + y<limit loop to commmsgs callee
with globals [466334]/[466340]/[466324],
node text at +0xd; 4 load font 0x3aa6,
[46646c]=s16 metric, [466328]=trunc(
FUN_448574/metric), [466324]=*metric;
5 noop ret1; 9 click: block bit + FUN_
4485d4 gate, sel=[466340]+trunc(sarhi
(block+2)/[46646c]) signed >=count
FUN_44e708([466334]) ret1, else node
FUN_44e7e4 finds, strcpy node text to
[4663a2], field finds 0x191/0x195/0x1a1 +
formats 0x7e7/0x7e8; 6-8 ret0). Modelled:
filelist_case_4308c4, filelist_outcome_4308c4,
filelist_load_4308c4, filelist_click_4308c4,
filelist_draw_430838 (delegates to
commmsgs_scroll/drawloop helpers).

Tests: assets 383/383 (case map incl.
noop, outcome, load incl. trunc pin,
click bit/gate/range/equal pins +
negative-q trunc, draw delegation
equality), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_430488 field getter,
FUN_402f98 format buffers (0x7e7/0x7e8),
tree heads [466380]/[466360] slot ids
0x191/0x195/0x1a1, [4663a2] strcpy buffer
consumers, node==0 after range pass
(merged into select branch here).

## 5g156. Slice 340 results (vehFilesTab)

Handler @0x4305b0 traced (tiny): word7
only else ret0: eax=ebx=0, FUN_42728c(0)
toggle, word[45e0f8]:=bx(0), ret1. Neighbor
helpers traced: init FUN_4305dc (tick
[46629c]=FUN_402e50, toggle FUN_42728c
(1,1), word[45e0f8]=FUN_426cdc dx,
[466334]=FUN_43eb98, FUN_430500 buf
edx=0x81, finds 0x1a1/0x195 on [466360]
with str 0x45c698, FUN_42d594, FUN_447b5c
apply); FUN_43066c (426cdc, head store,
finds 0x191/0x195 on [466380], clear byte
[4663a2]); FUN_4306c0 (toggle1, 43066c,
42d594, tail 447b5c [466380]); tails
4306e0/4306f0 (42d594 + 447b5c [46635c]/
[46636c]). Modelled: filestab_case_4305b0,
filestab_outcome_4305b0, filestab_word7_4305b0,
filestab_init_4305dc, filestab_helper_43066c,
filestab_helper_4306c0, filestab_apply_tails_4306e0.

Tests: assets 384/384 (case/outcome,
word7 dict, init/helper/tail constant
dict pins), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_42728c toggle contract
(slice 278 model args), FUN_426cdc/43eb98
return identities, FUN_430500 buffer fn,
FUN_430700+ following helper (out of
slice scope), callers of neighbor helpers.

## 5g157. Slice 341 results (vehMenu)

Handler @0x42a760 traced (tiny): word6
only else ret0: eax=FUN_422f18() pushed,
str 0x45c6a8 pushed, find FUN_4482b4
([46636c], 0x17f) pushed, FUN_4482e8
apply, ret1. Neighbor helper FUN_42a79c:
[460ca8]=FUN_41f024(arg); dx!=0 gate ->
find 0x21 ([460c9c]) + FUN_447db8(,9);
FUN_42aa6c refresh unconditional. Modelled:
menu_case_42a760, menu_outcome_42a760,
menu_word6_42a760, menu_helper_42a79c.

Tests: assets 385/385 (case/outcome,
word6 dict, helper dx gate incl. word
mask pin), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_422f18 producer, FUN_4482e8
apply contract (3 pushed args), str
0x45c6a8 identity, neighbor FUN_42a7d8+
helpers (out of slice scope).

## 5g158. Slice 342 results (vehMain/vehCrewTab gates + stub0)

Handlers traced: vehMain @0x42a74c pattern
A (word==3 -> eax=1 else xor 0) and
vehCrewTab @0x42c0a0 pattern B (same
semantics, je +4 over mov %eax,%eax) —
both delegate to veh_gate3_result (slice
271). Shared stub0 @0x42c0b0 (vehMenuTab +
vehHeads) and byte-identical @0x43a928
(vehScenarios): xor eax ret always 0.
Modelled: vehmain_gate_42a74c,
vehcrewtab_gate_42c0a0, vehstub0_ret.

Tests: assets 386/386 (both wrappers
word==3 matrix incl. mask pin + equality
with veh_gate3_result, stub0 always 0),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17. This closes the gate3/stub0
census entries from slice 271 at handler
level (gate3 x2 + stub0 x3 fully modelled;
complex 46 classified, decision-level
bodies modelled for 25 so far, remainder
in later slices).
UNVERIFIED: none for these bodies.

## 5g159. Slice 343 results (vehStdTextEdit)

Handler @0x43bb8c traced: pre-gate FUN_
44858c (word4 bypass, else ret0-direct);
dispatch words3..17 JT @0x43bb50. Word4
init alloc 26B FUN_44dc6c(1,0x1a) (0 ->
ret0-direct), fields f0=obj+0x3c, font
obj+0x40, f8=obj+0x44 or 0xff, FUN_448444
(f8+1), f4=FUN_448440, f_c=0, word18=1,
f10=cwtl metric, f14=obj, global [461894]
load FUN_449da4 once. Word5 clean free +
FUN_449d6c global release. Word3 draw
44986c(2,0,state4)+43b7b0(word18). Words
6/7 global FUN_449d30/449d50 gates. Word9
word18 gate -> 43b900(block+2). Word15
word18==0 ret0-local, rect gates 444d9c x2
-> 43b788 ret1 / 43b97c / 43b818 ret
result. Word17 store c=0, 4=FUN_448440.
Modelled: textedit_case_43bb8c,
textedit_outcome_43bb8c, textedit_init_43bbd2,
textedit_clean_43bc88, textedit_word3_43bbd2,
textedit_global_461894_43bb8c,
textedit_word9_43bb8c, textedit_word15_43bb8c,
textedit_word17_43bb8c.

Tests: assets 387/387 (case map/ja,
outcome pregate/alloc/word15 flavors,
init fields incl. f8 default 0xff and
global-load skip, clean, word3, global
6/7, word9, word15 branches, word17),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: alloc state struct reused by
43b7b0/43b818/43b900/43b97c editors,
FUN_449da4 global font load args,
FUN_444d9c rect test (0x461870/461878),
FUN_449d30/449d50 global ops.

## 5g160. Slice 344 results (vehTextButton)

Handler @0x4382b0 traced: word9 only else
ret0: word[[4616dc]]=1, kind from FUN_
4482e4(obj,0), FUN_4485d0 + FUN_448584
(obj, kind). Neighbors: getter FUN_4382ee
returns dword[state+0x1c]; FUN_4382fc
dec [state+0x20] signed >0; FUN_43832c
inc [state+0x20] iff (state_c-state_10)
> state20 signed; FUN_438368 dec
[state+0x1c] with clamp [state+0x20] then
shared adjust (state20+state10>state1c
signed skip else state20=state1c-state10
+1); FUN_4383be inc1c mirror (state_c-1
> state1c gate); callee FUN_43841c thumb
word2 = trunc((sarhi(rect_c)-sarhi
(rect_4))*state20/(state_c-state_10)),
zero when state20<0 or range<=0, then
apply chain. Modelled: textbutton_case_4382b0,
textbutton_outcome_4382b0,
textbutton_word9_4382b0,
textbutton_getter_4382ee,
textbutton_dec20_4382fc, textbutton_inc_43832c,
textbutton_dec1c_438368, textbutton_inc1c_4383be,
textbutton_thumb_43841c (+ shared _tb_adjust).

Tests: assets 388/388 (case/outcome/word9,
dec20 signed pins, inc range pins,
dec1c/inc1c clamp+adjust pins incl.
adjusted True/False, thumb offset incl.
zero-range/negative pins), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: state struct fields (+c/+10/
+1c/+20 scrollbar semantics), FUN_4485d0
chained arg in neighbors (edx=0x43),
FUN_43841c rect copy at +0x2e, edx
preservation across FUN_4485d0 in word9.

## 5g161. Slice 345 results (vehScrollThumb)

Handler @0x4384cc traced: pre-gate FUN_
44858c (word4 bypass, else ret0-direct);
dispatch words4..15 JT @0x43849c. Word4
init alloc 62B FUN_44dc6c(1,0x3e) (0 ->
ret0-direct), BE-packed dword0 from FUN_
448440 bytes, zeroed fields, f8 find.
Word5 clean free pregate state. Word7
clear fields. Word9 press (bit1: word24=1,
anchors from sarhi rects). Word10 drag:
delta from state18-sarhi(block6), range
gate state_c<state_10 signed ret1, word28
clamp<0 ->0 then clamp2 vs rect32 total,
thumb20 trunc div by (rect32-rect2a),
state_c==0 after gate -> ret0-direct.
Word8 clear word24 + callee. Word15 keys
0x2600/0x2800 dispatch to slice-344
neighbors. Modelled: scrollthumb_case_4384cc,
scrollthumb_outcome_4384cc,
scrollthumb_init_438511, scrollthumb_clean_4385ad,
scrollthumb_clearfields_4385c4,
scrollthumb_press_4385f4, scrollthumb_word8_4386f2,
scrollthumb_drag_43862e, scrollthumb_keys_438714.

Tests: assets 389/389 (case map/ja,
outcome pregate/alloc/drag flavors,
init BE pack, press, drag delta/clamp1/
clamp2/range/thumb/ret0 pins, keys
boundaries), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: state struct (+2e rect copy
source), word28 ax upper-bits seam,
thumb divisor zero domain, FUN_447a84/
447a7c calls, keys word[block+0xa]
identity (0x2600/0x2800 scancodes?).

## 5g162. Slice 346 results (vehScrolledWindow)

Handler @0x43883c traced: pre-gate FUN_
44858c (word4 bypass, else ret0-direct);
dispatch words3..9 JT @0x438820. Word4
init alloc 32B, f0=obj, f4 find 0x43,
zeroed f8/fc/f1c, rect14. Word5 clean
free pregate state. Word3: state8==0
ret0-direct; child null or child_c>0
signed skip to frame1 (state1c gate ->
FUN_4488a4 pack frame) else clear
[state+1c] ret1-direct; frame2 pack
word0=1, word2=((state8+state_c)*
s16(child1c-child20)+4), word4=state18-2,
word6=state8+2, store sarhi result ->
[state+1c]. Word9 click: bit gate,
state8==0 ret0-direct, q=trunc((sarhi
(block+2)-5)/(state8+state_c)), range
gate q>0 && q>=child_c -> ret1, else
[child+1c]=q+child20 + FUN_43841c.
Modelled: scrolledwin_case_43883c,
scrolledwin_outcome_43883c,
scrolledwin_init_4389bd, scrolledwin_clean_438a24,
scrolledwin_word3_438885, scrolledwin_frame2_4388f8,
scrolledwin_click_438959.

Tests: assets 390/390 (case map/ja,
outcome pregate/alloc/state8 flavors,
init dict, word3 skip/clear matrix,
frame2 incl. negative diff wrap, click
matrix incl. q==child_c equality and
q<=0 range-skip pins), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4488a4 pack-the rect
contract (frame1/frame2 both call it),
child state (+4 obj) identity, chained-eax
in init find, frame2 ax upper-bits seam.

## 5g163. Slice 347 results (vehIntro)

Handler @0x43a80c traced: entry always
stores tick FUN_444d10 -> [4670a8]. Words
5 (noop ret1) / 9 / 26 else ret0. Word9:
[461728]:=0, state [46172c]==3 -> store
FUN_4482e4(obj)&ffff. Word26: font
0x3aa6, [461830]=cwtl metric, FUN_4387e0
([46177c], metric), FUN_4387ec
([46177c], [461834]), inner JT on
[46172c] unsigned <=8 -> 9 scene calls
(idx1 dx=0, idx6 noop), >8 noop. Modelled:
intro_case_43a80c, intro_outcome_43a80c,
intro_word9_43a8f6, intro_jt_43a848,
intro_word26_43a848 (+ kind_ax_4482e4).

Tests: assets 391/391 (case map, outcome
incl. unconditional tick flag, word9
store matrix incl. mask, JT all 9 entries
+ unsigned range pin, word26 fields),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_439fc8/439dd8/43a128/
43a258/43a3a0/43a758/439d54/43a574 scene
bodies, FUN_4387e0/4387ec contracts,
[46172c] state producers, [4670a8] tick
consumers.

## 5g164. Slice 348 results (vehStill)

Handler @0x43aa88 traced: entry gates on
global state [46172c]==9 and FUN_4485d4
ax!=0 (either fail -> ret1 epilogue for
ANY word), pack (0,0) at esp+8, then
word3 draw (snapshot [46174c] + FUN_
448614 pack00) / word26 load (find 0x65
on [461724] -> [46178c], FUN_41fe5c ->
[46174c], rect FUN_448520 to [467098])
else ret0. Modelled: still_case_43aa88,
still_outcome_43aa88, still_word26_43aad0,
still_word3_43ab03.

Tests: assets 392/392 (entry-skip matrix
incl. masked state/gate pins, outcome,
word26 null/nonnull, word3 gate),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: [46172c] state producers
(set to 0/9 by neighbor FUN_43ab44+
cleanup traced partially), FUN_41fe5c
still-image loader, [46174c]/[46178c]
consumers, scratch rect [467098].

## 5g165. Slice 349 results (vehMission + vehMissionText)

vehMission @0x43a92c traced: entry gate
FUN_4485d4 ax==0 -> ret1; word5 clean
([4670b0] release FUN_450744 + zero,
[46174c] release FUN_4411c4 + zero);
word26 apply (FUN_433f38==2 -> FUN_447b5c
on [461798]; word[461744]!=0 -> FUN_
447a90); else ret0. vehMissionText
@0x43a9c4: entry gates FUN_4485d4 +
state[46172c]==9 (either fail ret1);
word3 draw (word[4670a4] gate, 0x800 buf
FUN_420088, FUN_43af40 rect [4670a0]
obj+0x40); word26 load (font obj+0x3c or
0x3aa2, [4670b0]=FUN_45056c([465bf4],
0x1f5,1), null skip else FUN_4507c4);
else ret0. Modelled: mission_case_43a92c,
mission_outcome_43a92c, mission_word5_43a984,
mission_word26_43a95a, missiontext_case_43a9c4,
missiontext_outcome_43a9c4,
missiontext_word26_43aa09, missiontext_word3_43aa50.

Tests: assets 393/393 (both handlers'
entry gates, dispatch, clean/apply
matrices, load font/null pins, draw
gate), engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
UNVERIFIED: FUN_450744 release, FUN_45056c/
4507c4 audio/text loaders, [4670b0]
consumers (mission clean releases it),
FUN_420088 buffer fill, [461798] apply
target, [461744] word producers.

## 5g166. Slice 350 results (vehPlayerList)

Handler @0x43acb8 traced: entry gate FUN_
4485d4 ax==0 -> ret1; state [46172c] must
be 9 or 6 else ret0-direct xor eax. Word3
draw: state==9 path stores [461838]=10,
calls FUN_432d90(0x43ac50) iff word
[461740] or word[461742] nonzero, applies
FUN_447b5c([461798]) iff word[461740]!=0
and FUN_432d84()>1 signed; state==6 text
path formats 0x1774 into [467450] + draws
FUN_449810. Word26 load: find 0x66 ->
[461790], font 0x3aa6, [461830]=cwtl
metric. Modelled: playerlist_case_43acb8,
playerlist_outcome_43acb8,
playerlist_word26_43acfd, playerlist_word3_43ad30.

Tests: assets 394/394 (entry/state gate
matrix incl. masks, outcome flavors,
word26 dict, word3 call/apply matrix
incl. signed >1 pins), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_432d84/432d90 player-list
helpers, words [461740]/[461742] producers,
[461838] counter consumers, text format
0x1774 layout, [461790] find slot users.

## 5g167. Slice 351 results (vehDialogList)

Handler @0x43ae38 traced: word4 font then
tailcall; word3 state dispatch on
[46172c]-1 unsigned <=4 JT @0x43ae24
(states 1/5 -> caseA FUN_43adc0 + gated
seq via [461750] then tailcall, state2 ->
caseB 43adc0+439bfc, state4 -> caseC
43adc0+439c8c, state3/out-of-range ->
tailcall); all other words tailcall.
Every path ends tail-calling vehScroll-
Window FUN_43883c(obj, block) and returns
its result unchanged. Modelled:
dialoglist_case_43ae38,
dialoglist_outcome_43ae38,
dialoglist_caseA_43ae79, dialoglist_caseBC_43aec0.

Tests: assets 395/395 (case state matrix
incl. unsigned wrap pins, outcome
passthrough incl. nonzero result, caseA
gate, BC seqs), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17. Registry census:
50 of 51 handlers now modelled at
decision level (gate3 x2, stub0 x3,
complex 45 of 46; vehButThumb remains).
UNVERIFIED: FUN_43adc0/439bfc/439c8c case
bodies, FUN_4387a4/439ab0/43877c/41ffe8
caseA callees, [461750] gate producers.

## 5g168. Slice 352 results (vehButThumb — last registry handler)

Handler @0x42e550 traced: no pre-gate;
dispatch words4..10 JT @0x42e534 (4 noop,
5-7 ret0, 8 release-chain, 9 press, 10
drag). Press: block bit -> stores
[46640c]=sarhi(block+6), word[466410]=1,
[466408]=sarhi rect. Word8: FUN_447a84 +
word[466410]:=0, then first-nonzero
FUN_4485d4 gate among [466378/388/364/
384/368] calls its handler. Drag: head
delta/clamp1/clamp2 word28 math, then
branch chain A-G by FUN_4485d4 gates
([466378/388/364/384/368], F iff [466360]
or [466380], G [46635c]) sharing thumb
quotient trunc(sarhi8*mult/(sarhi4-
sarhic)) with per-branch mult sources and
D-G count>limit signed store gates.
Modelled: butthumb_case_42e550,
butthumb_outcome_42e550, butthumb_press_42e57f,
butthumb_word8_42e9d0, butthumb_drag_head_42e5c4,
butthumb_drag_branch_42e5c4,
butthumb_thumb_div_42e5c4, butthumb_drag_store_42e5c4.

Tests: assets 396/396 (case map/ja,
outcome, press, word8 chain first-wins,
drag head delta/clamp1/clamp2 pins,
branch A-G/none matrix incl. F-via-380,
thumb_div trunc pins, drag_store signed
gate incl. negative count), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
REGISTRY COMPLETE: all 51 veh* handlers
now modelled at decision level (gate3 x2,
stub0 x3, complex 46).
UNVERIFIED: branch A-G callee bodies
(41757c/417540/41f09c/41f064/4269fc/
426958/42ad10 selects), rect double-
448520 overwrite seam, word28 ax upper
bits, thumb divisor-zero domain.

## 5g169. Slice 353 results (drain FUN_4423a4 callers)

E8 rel32 census over Ei.exe BEGTEXT finds
exactly 2 drain call sites. Caller 1
@0x4028de: bracketed by FUN_445994
present begin (edx=0) / end (edx=1);
eax=[464340] value, ebx=FUN_405070()
result, edx=FUN_448530([4661ec],0)
result; drain return ignored. Caller 2
@0x438225 (in loop): eax=[461cbc] surface
value, ebx=0x4616e0 addr, edx=0x4616e4
addr after FUN_440394; return ignored,
then FUN_445994(0x469010,1). Modelled:
draincall_sites_4423a4,
draincall_frame_4028de, draincall_loop_438225.

Tests: assets 397/397 (census list,
caller1 arg provenance incl. mask pin,
caller2 constants), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_405070/FUN_445994 present
contracts, [464340] global identity,
caller1 enclosing function boundary,
caller2 loop driver (FUN_438149 region),
drain arg register semantics revisited
(eax surface / ebx / edx roles come
from slices 298-299 drain model).

## 5g170. Slice 354 results (sibling master-list heads)

VA-constant census (imm32 scan) + objdump:
FUN_41b8f0 stores FUN_44ab90(0x45c2f0,
0x45f3fc) to [465550], then FUN_44e1a0
flags=4 inits 20B heads in order 465554
(master units, s306), 46556c, 46553c,
465580 (first fields 46555c/465574/465544/
465588). 46556c is the sound-entry list:
FUN_41bdb4 rebuild loop (15 word-table
entries @465772 records @464f06 step 0x48;
word==0x10 consume via FUN_43fa07 mod
count through FUN_44e7e4/44e5a4; record
bit0 insert via FUN_44e2d8 else assert
FUN_44abe0([465550],0x2710) + exit) and
FUN_41bf67 insert loop (saved word into
46556c until signed count limit, assert+
ret on fail). 46553c: bit-gated (byte
[obj24]+0x2f bit1, double-setne chain)
insert in spawn @41c26c / remove in
FUN_41c514 (word44!=0 early-ret), walked
by FUN_41c5b4 refresh (d32:=min-clamped
d32+word4a vs word46, FUN_42aa6c on
change). 465580: insert in FUN_41c514
tail, remove-by-data + free in destroy
@41c4fb. FUN_41ba90 timer init ([465568]
=443c6c(1000,0x41c5b4), fail-ret, else
FUN_41bb50); FUN_41bac8 teardown
([465568] free, FUN_44eaac clears on
465580/465554 cb 0x41c494 and 46559c cb
0x41df2c, FUN_44e670 clears 46556c/46553c,
[4600c0]=0x63, FUN_41bfd0 memsets+clear).
Modelled: sibling_heads_info_41b8f0,
sibling_init_41ba90, sibling_teardown_41bac8,
sibling_cleanup_41bfd0, sibling53c_bitgate_41c26c,
sibling_flow_41c514, sibling580_destroy_41c4fb,
list53c_refresh_41c5b4, soundlist_rebuild_41bdb4,
soundinsert_loop_41bf67.

Tests: assets 398/398 (init order/fields,
timer init, teardown/cleanup constants,
bitgate/flow matrices, refresh clamp +
wrap + signed pins, rebuild consume/
insert/assert-break/div0-fault actions,
soundinsert limit/fail/exhausted), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44eaac callback-clear
contract, head 46559c origin/init, [465568]
timer consumer semantics, FUN_43fa07
return source, [465594] role (FUN_41bb50
builder), 46556c entry producers beyond
41bf67/41bdb4, count==0 #DE domain in
rebuild (modelled as fault marker).

## 5g171. Slice 355 results (present FUN_445994 / FUN_405070 / [464340])

FUN_405070 returns 0x464334 (camera rect
source address, drain caller1 ebx arg).
FUN_445994 traced: [47168c]:=0; walk
display list [471678] first/next+4; per
node obj=[node], byte obj+0x18 bit0x20
gate, record = obj+0x86 + 14*(mode ^
[469094] dword) with word[record+0xc]!=0
gate, FUN_44b2bc overlap vs arg rect
gate, then FUN_44add0/FUN_44b0b0 packs
from record sarhi fields and FUN_441208
(record dword0, [461cbc] surface, packs);
sole exit xor eax ret0 always. Page-flip
[469094] is a byte toggled by FUN_440394
(ah^=1 store @0x44039a-aa; readers also
@0x4403ac region and @0x4458c3). [464340]
identity: sole store FUN_440bb0 result
@0x40475b (null -> FUN_44ad44 ret);
consumers drain caller1, FUN_44284c
blits, FUN_441974 attach, FUN_42183c,
FUN_443174 snapshot (27 imm32 hits).
Modelled: present_ptr_405070,
present_flip_next_440394,
present_record_offset_445994,
present_case_445994, present_outcome_445994,
mapsurface_global_40475b.

Tests: assets 399/399 (ptr, flip toggle
pins, record offset slot matrix incl.
mask pin, case skip-chain pins, always-
ret0 outcome, [464340] store/fail pins),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_441208 present callee
body, FUN_44b0b0 pack2 call here (known
s218), display-list [471678] producers,
[47168c] consumers, [469094] upper-byte
writers (only byte store found), FUN_
44284c blit consumer semantics.

## 5g172. Slice 356 results (FUN_441208 present callee)

Traced @0x441208-4414c7: arg defaults
(rectB edx==0 -> nodeA eax; rectC ecx==0
-> static rect 0x461d84); surface==[461cbc]
fullscreen branch packs FUN_44b0b0 then
FUN_442140; surface bit2 AND nodeA bit2
(byte+0x18 &2 each) -> vfunc *0x1c call
with computed sarhi sums -> ret0 epilogue;
else validate chain FUN_441164(nodeA)
zero -> FUN_44ad44, FUN_441164(surface)
zero -> FUN_440500([nodeA+0x28]) + FUN_
44ad44; both pass -> main offsets src=
movswl(rectB w0)+[nodeA+0x20]+sarhi(rectB
d0)*[nodeA+0x10], dst analog with rectC/
surface, rows=sarhi(rectB+4 dword); three
row-copy variants by bits (nodeA bit2 set
bytewise dec-loop; surf bit2 set aligned
movsb/movsl mix; plain repnz movsl/movsb),
row exit to FUN_440500 releases + ret0.
Modelled: present441208_defaults,
present441208_case, present441208_offsets,
present441208_rows, present441208_rowcopy.

Tests: assets 400/400 (defaults, case
precedence incl. fullscreen-then-failA
steps and failS-over-bytewise, offset
arithmetic pin, rows incl. mask/nonterm,
rowcopy counts), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: vfunc *0x1c callee identity
(iface at [surface+0x28]), FUN_442140
fullscreen drain body, FUN_440500 release
contract, aligned-copy alignment math
detail (modelled as variant + plain
counts), FUN_441164 validator internals
(modelled s259 at decision level).

## 5g173. Slice 357 results (FUN_442140 fullscreen drain wrappers)

Traced @0x442140-4421ac: FUN_442140 gates
on word[461d88] (slice-297 dirty_word_gate
pattern @0x442142): nonzero -> word:=0,
ret0; zero -> FUN_4421b0([4714b0], rect)
ret eax. E8 census: 6 callers (4024d5,
420a3d, 421bfc, 4381ef, 44126d = FUN_
441208 fullscreen branch s356, 44170b).
Sibling FUN_442170 @0x442170: direct
FUN_4421b0([4714c4], rect) no gate, zero
E8 callers found. Sibling FUN_442188:
try [4714b0] then [4714c4] on full-eax
zero (5 callers @4056d7/405a0b/405b5a/
406765/40688a). Modelled: fulldrain_442140,
fulldrain_sites_442140, fulldrain_alt_442170,
fulldrain_try_442188.

Tests: assets 401/401 (gate clear/insert
incl. word mask pin, ret passthrough,
sites list, alt surface, try-both incl.
full-eax mask pin), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_442170 entry mechanism
(no E8 callers; pointer-table or dead),
[4714b0]/[4714c4] surface pair roles
beyond slice-297 swap, caller contexts
at 4024d5/420a3d/421bfc/4381ef/44170b.

## 5g174. Slice 358 results (FUN_440500 release contract completion)

Core dispatch modelled at slice 261
(release_dispatch_440500: push 0, edx=
[eax], push eax, call *0x80(%edx), ret
passthrough). Slice 358 adds the caller
census (E8 rel32: exactly 32 sites
@0x4411ba-0x443168 across attach/present/
drain families), the call shape (slot
0x80; stack top-first this,0; ecx/edx
preserved @0x440500-0f), and the FUN_
441208 cleanup gates (release of
[nodeA+0x28] and [surf+0x28] each iff
nonzero @0x44149f-ba, same gate in failS
path @0x441326-2f). Modelled:
release_sites_440500, release_callshape_440500,
release_cleanup_441208.

Tests: assets 402/402 (census length/
endpoints/membership, callshape dict,
cleanup gate matrix incl. mask pins,
s261 passthrough re-pin), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: vfunc slot-0x80 callee bodies
per interface type, FUN_440510 neighbor
init body, per-site argument provenance
beyond the 441208 cleanup pair.

## 5g175. Slice 359 results (FUN_440510 neighbor init + expand/shutdown)

Traced @0x440510-440611: FUN_440510 memsets
0x300 bytes at [4690a0] (FUN_44fa50), calls
FUN_4405bc(0, 0x100) expanding 3-byte
records at [4690a0+3*start] into 4-byte
records at [4693a0+4*i] with trailing 1
(256 iterations; signed count loop),
then calls vfunc slot 0x14@[469090] with
args (iface, 4, 0x4693a0, 0x461d20, 0):
nonzero -> FUN_44abe0 report(result, 1,
[4697a0]); zero -> retry loop on vfunc
slot 0x7c@arg-iface with [461d20] arg:
0x8876021c retries, 0 ok-ret, other ->
same report. FUN_440590 returns 0x4690a0.
FUN_440598 shutdown: [461d20]!=0 -> vfunc
slot 0x8 call, then [461d20]:=0 ret0.
Modelled: table4690a0_ptr_440590,
expand3to4_4405bc, init510_setup_440510,
init510_case_440510, shutdown_440598.

Tests: assets 403/403 (accessor, expand
records incl. start/count<=0 pins, setup
constants, case report/ok/retry/report-
err/exhausted + mask pin, shutdown gates
incl. mask pin), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: vfunc slot 0x14/0x7c/0x8
callee bodies per interface, [469090]
iface producer, [461d20] handle users,
FUN_44abe0 report formatting, FUN_440510
callers (census not taken).

## 5g176. Slice 360 results (440510-family caller census)

E8 rel32 censuses: FUN_440510 has exactly
2 callers (@0x44013e, @0x44029c in the
FUN_4400xx init region), both loading
eax=0x469018 (second also ebx=0x8002,
preserved unused). FUN_440590 (table
accessor) has 2 callers (@0x449a95,
@0x449bd1; first leaves 0x4690a0 in eax
as implicit arg). FUN_440598 (shutdown)
has exactly 1 caller @0x4402ed,
immediately after FUN_4411c4([461cbc]).
FUN_4405bc (expand) has 2 callers:
@0x44052e inside FUN_440510 with
(eax=0, edx=0x100) and @0x44065d inside
FUN_440614 with eax=ebp passthrough.
Modelled: init510_sites_440510,
init510_arg_440510, table590_sites_440590,
shutdown_sites_440598, expand_sites_4405bc.

Tests: assets 404/404 (all four census
lists exact, arg constant), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_440614 body (second
expand caller), FUN_4400xx init-region
function boundaries, [469018] interface
identity, 0x449a95 downstream callee
receiving table ptr.

## 5g177. Slice 361 results (FUN_440614 copy-expand-track + flush)

Traced @0x440614-4406f2: args eax=src,
ebx=count_A records, edx=start_B index.
Saves end=count_A+start_B-1; src==0x4690a0
skips copy, else copies 3*count_A bytes to
0x4690a0+3*start_B; FUN_4405bc(start_B,
count_A) expands; [461d24]:=1; signed
[461d28]=min(old,start_B); signed
[461d2c]=max(old,end); ret0. Neighbor
FUN_440698 flush: [461d24]==0 skip; else
vfunc slot 0x18@[461d20] with (min,
max-min+1, 0x4693a0+4*min) then resets
(0, 0x100, 0). Caller FUN_4406f4 finds
type 'pal0' (0x306c6170) via FUN_44334c
and copies (0x100, 0). Modelled:
expand614_case_440614, flush698_case_440698,
findcopy614_caller_4406f4.

Tests: assets 405/405 (copy skip/taken,
expand args, min/max signed tracking incl.
negative-start pin, flush skip/call/count/
ptr/reset + mask pin, findcopy constants),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_4406f4 tail after copy,
vfunc slot 0x18 callee body, [461d28]/
[461d2c] other writers, pal0 entry layout
(3-byte records consumed by expand).

## 5g178. Slice 362 results (FUN_4406f4 tail + FUN_4407a0 fade + siblings)

FUN_4406f4 tail: after FUN_440614 copy,
eax=ecx find result -> FUN_443540 release
-> xor eax ret0; find-null -> FUN_44ad44
ret. Sibling FUN_44073c: find 'pal0',
null fail; else memset table 0x300,
FUN_440614(table,0x100,0), FUN_4407a0(find
buf), FUN_443540, ret0. FUN_4407a0 fade:
copies 0x300 table bytes to stack, then
201 outer passes (edi 0..200, FUN_443fec
per pass) x 256 records blending each
byte: new = orig + trunc((target-orig)*
edi/200) stored byte; per pass FUN_
440614 re-expands; at edi=200 result
equals target exactly. FUN_4408d4 fades
to an all-zero stack target. Modelled:
blend4407a0_byte, fade4407a0_passes,
findcopy6f4_full_4406f4, findcopy73c_case_44073c,
fadezero_4408d4.

Tests: assets 406/406 (blend endpoints/
midpoint/negative/trunc pins, pass
constants, both findcopy cases, fadezero
dict), engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
UNVERIFIED: FUN_443fec delay contract,
FUN_443540 release internals, FUN_4407a0
callers beyond 44073c/4408d4, pal0 find
key (arg dx) meaning.

## 5g179. Slice 363 results (FUN_443fec delay + FUN_443540 release)

FUN_443fec traced: ebx=ms, deadline=
tick+ms wrapping (FUN_444d10 GetTickCount);
signed initial done-check; loop computes
unsigned remaining, exits if remaining >
ms unsigned (wrap guard), else pumps
FUN_443e70 and re-reads tick, looping
while tick < deadline signed. Sibling
FUN_444018 identical minus pump (busy).
FUN_443540 traced: null/zero-ref/still-ref
early rets (word[+0x18] decrement stored);
at zero, byte[+0x16]&2 set -> FUN_44dc8c
free of [node+0xe] + FUN_44e5a4 unlink;
clear -> orb $1 at byte[+0x17]. Modelled:
delay_deadline_443fec, delay_case_443fec,
delay_variant_444018, release_case_443540.

Tests: assets 407/407 (deadline wrap,
loop sim done/wrap-guard/initial/exhausted
+ tick-wrap pin, variant dict, release
5-branch matrix incl. u16 mask pin),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_443e70 pump body, FUN_
444018 callers census, FUN_443540 caller
census, node+0x16/+0x17 flag producers,
[461d20] vfunc slot 0x18 callee (s361).

## 5g180. Slice 364 results (FUN_443e70 pump head/exits + delay/release censuses)

Pump head traced @0x443e70-443ecc:
word[461e0e]!=0 -> early pops-ret without
clearing word[47160a]; else word[47160a]
:=1, stamp [4715d8] initialized from tick
if zero, unsigned-monotonic clamp (tick <
stamp -> stamp:=tick), delta==0 -> exit
path @0x443fd4 ([4715d8]:=edi, word
[47160a]:=0); else timer-list walk over
[4715e8]/[4715fc] heads with FUN_44e830
finish. Censuses (E8 rel32): FUN_443fec
sole caller @0x4408b2 (fade); FUN_444018
2 sites (@0x401802, @0x4032e1); FUN_443e70
3 sites (@0x4024f5, @0x43819a, @0x444005);
FUN_443540 57 sites (@0x402e41-0x450784).
Modelled: pump_head_443e70, pump_exit_443e70,
busydelay_sites_444018, delay_sites_443fec,
pump_sites_443e70, release_sites_summary_443540.

Tests: assets 408/408 (early-ret, stamp
init/clamp, delta0, process-lists pins,
exit dict, all census lists + release
summary), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: pump timer-walk middle
(@0x443eda-443f74 node processing, expiry
vs [461e10] key), FUN_44e830 finish call,
[4715e0] head role, pump callers at
4024f5/43819a contexts.

## 5g181. Slice 365 results (pump timer-walk middle)

Walk @0x443eda-443f74 traced: per node
(next saved first), skip if zero-extended
word[data+0x14] equals full dword
[461e10] or word[data+0x10]!=0; else
remaining [data+4]: delta>=u remaining
fires callback vtable+8@[data+0xc],
otherwise decrements remaining. After
fire: re-read word10==1 -> next; period
[data+0]==0 -> word10:=1; else refire
math ebx=delta-remaining: word12==0
single store (period-ebx if ebx<=u
period else 0); word12!=0 loop refiring
subtracting period while ebx>period
(word10==1 exits with wrapping store);
then count-check FUN_44e708(4715e0).
Modelled: pump_node_skip_443eda,
pump_node_remaining_443eda,
pump_refire_443f23, pump_walk_case_443eda.

Tests: assets 409/409 (skip-key full-dword
pin, word10 skip, remaining fire/decrement
incl. (0,0), refire repeat/single/word10-
wrap pins, composite actions), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: walk second phase @0x443f7e+
([4715e8] expiry sweep + FUN_44e830),
callback vtable+8 callee bodies, node
producers ([4715e0] list inserts),
[461e10] key writers.

## 5g182. Slice 366 results (pump phase-2 sweep/clear/splice)

Phase-2 @0x443f7e-443fd4 traced: sweep
list at [4715e8] (head 4715e0 first):
next saved before unlink, word==1 nodes
get word[data+0x1a]:=0 + FUN_44e5a4
unlink from head 4715e0; then list at
[4715fc]: word[data+0x10]:=0 for all;
finish FUN_44e830(4715e0, 4715f4) splices
src list [4715f4] head nodes onto dst
4715e0 tail (dec src count / inc dst
count per node @0x44e830-89d), then pump
exit tail. Modelled: pump_sweep_443f88,
pump_clear2_443fb8, list_move_all_44e830,
pump_phase2_443f7e.

Tests: assets 410/410 (sweep unlink/keep
+ u16 mask pins, clear2 actions, splice
counts incl. wrap pin, phase2 entries),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: [4715fc]/[4715f4] list head
producers (insert callers), splice order
preservation at node level beyond counts,
FUN_44e830 other callers census, pump
callers at 4024f5/43819a contexts.

## 5g183. Slice 367 results (timer producers FUN_443cb8/443d84/443de8/443d5c)

Insert FUN_443cb8 (@0x443cb8-443d58):
ebx==0 or pool-null -> FUN_44abe0 report
0x2710 ret0; head by in-pump word[47160a]
(0x4715f4 pending vs 0x4715e0 main),
FUN_44e3b0 elem 0x1c; fields d0=B,d4=A,
d8=C(ebx delay),dc=D, word10=in_pump?
2:0, word1a=0xbaab magic, d16=self node,
word12=stack arg, word14=word[471608].
Cancel-one FUN_443d84: null -> report
0x2712; word10==2 -> clear1a + unlink
pending; in_pump -> defer word10:=1;
else clear1a + unlink main. Cancel-by-key
FUN_443de8 (word14==key; main defer under
in_pump, pending unconditional unlink).
Cancel-all FUN_443d5c loops re-reading
firsts. Modelled: timer_insert_443cb8,
timer_insert_fields_443cb8,
timer_cancel_443d84, timer_cancel_key_443de8,
timer_cancel_all_443d5c.

Tests: assets 411/411 (insert report/head/
word10 gates incl. masks, field dict,
cancel-one 4-branch matrix, cancel-by-key
main/pending with in_pump flip, cancel-all
counts), engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
UNVERIFIED: FUN_443cb8 callers census,
FUN_44e3b0 pool insert internals (modelled
s225 decision level), [471608] word
producers (s278 store modelled), d8 delay
semantics at fire time ([data+4] initial
remaining source traced s365 walk only).

## 5g184. Slice 368 results (timer producer caller censuses/wrappers)

E8 censuses: FUN_443cb8 exactly 4 sites,
all wrapper thunks (@0x443c65/443c80/
443c93/443cb0): FUN_443c5c shuffles
(ebx->ecx, edx->ebx delay, B=0, stackword
0); FUN_443c6c B=eax-or-1 (A also eax);
FUN_443c88 B=edx-or-1 passthrough;
FUN_443c9c like 443c6c stackword=1.
FUN_443de8 exactly 2 sites (@0x402245/
40224f) with keys eax=1 then 2 (then
FUN_444120(0)). FUN_443d84: 103 sites
(@0x402992-0x449d87). FUN_443d5c: zero
E8 callers. Modelled: timer_insert_sites_443cb8,
timer_insert_wrapper_443c5c,
timer_insert_wrapper_443c6c,
timer_insert_wrapper_443c88,
timer_cancelkey_sites_443de8,
timer_cancelkey_keys_402245,
timer_cancel_sites_summary_443d84,
timer_cancelall_sites_443d5c.

Tests: assets 412/412 (census lists,
wrapper mappings incl. or-1 pins and
mask pin, key list, cancel summary,
cancel-all empty), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_443d5c entry mechanism
(no E8 callers), wrapper FUN_443c9c tail
(edax default), FUN_443d84 per-site arg
provenance, key 1/2 timer classes at
402245 caller context.

## 5g185. Slice 369 results (s352 branch callees)

FUN_417540: nth qualifying unit over list
[4644d4] (word+0x74==key16 and word+0x11a
!=0; index 0 returns immediately, exhaust
returns last found). FUN_41757c: count by
FUN_41728c key (key==2 bypasses fn test).
FUN_41f024: index of ptr in master list
[46555c] (word30!=0, word42==0), -1 if
null/absent. FUN_426958: index in
[465dc0] list via fnptr 426920/4268f0 by
mode dx (fn ax==0 skips without inc),
-1 early on null target. FUN_4269fc:
non-counted tally over [465dc0] with
word62 in {0x20,0x21} flag / word104==0 /
word64==0x2a counted rules. FUN_42ad10
head gates only ([460c9c]==0, [460cac]==-1,
426958 index mismatch -> ret). Modelled:
unit_nth_417540, unit_count_key_41757c,
unit_index_41f024, list_index_426958,
list_count_4269fc, adhoc_gate_42ad10.

Tests: assets 413/413 (nth immediate/
decrement/exhaust, key count incl. key2
bypass, index masks/skips, list index
fn0-skip, list count counted rules,
adhoc gate matrix), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_42ad10 body beyond head
gates, FUN_41728c key getter, fnptr
426920/4268f0 bodies, branch A-G call
site arg provenance (s352 seams reused
here as given), [465dc0] list producers.

## 5g186. Slice 370 results (key getter + list predicates)

FUN_41728c returns zero-extended
word[unit+0x74]; FUN_417294 returns
head 0x4644cc. FUN_4268f0: 0 if
word104==0 or word64==0x2a or word62
in {0x20,0x21}, else 1. FUN_426920:
same minus word62 check. FUN_42693c:
1 iff word62 in {0x20,0x21}. Fnptr
select (s369 restated): mode dx!=0 ->
426920 else 4268f0. Modelled:
unit_key74_41728c, unit_list_head_417294,
list_pred_4268f0, list_pred_426920,
list_pred_42693c, list_index_fn_select_426958.

Tests: assets 414/414 (key mask, head
const, predicate matrices incl. masks,
select incl. dx mask pin), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_42ad10 body, word62/
word64/word104 field producers, [465dc0]
list inserts, FUN_41729c neighbor walker
(seen @0x41729c, unmodelled).

## 5g187. Slice 371 results (unit walkers FUN_41729c/4172cc + find-first)

FUN_41729c: walk [4644d4], key bx==2
bypasses word74 compare else call fnptr
(eax=data, edx=node) on word74==bx match.
FUN_4172cc: same selection with key in
eax/cx and fnptr args (eax=data,
edx=ebx arg). FUN_417304: stores arg to
[4644c0], zeroes [4644c4], returns first
data with word74==0 and FUN_416cd4 ax!=0,
storing its node next to [4644c4]; exhaust
ret0. Modelled: unit_walk_call_41729c,
unit_walk_call_arg_4172cc,
unit_findfirst_417304.

Tests: assets 415/415 (both walkers'
match/bypass/mask selections, find-first
gate order + exhaust), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_417358 cursor walker
([4644c4] consumer), FUN_416cd4 mask
getter (modelled s207 kind_mask), walker
fnptr callers census, [4644c0] readers.

## 5g188. Slice 372 results (cursor-next FUN_417358 + best-match FUN_4173a4)

Cursor-next @0x417358: starts at
[4644c4] cursor (null -> zero+ret0 path
@0x417395), advances while word74!=0 or
FUN_416cd4(data,[4644c0])==0, on match
stores node next back to [4644c4] and
returns data; exhaust zeroes cursor.
Best-match FUN_4173a4: best init
0x7fffffff on stack slot, skips
word104==0 / FUN_415430==0, score via
FUN_41c9b4(arg)+FUN_40f850(data+0xf6),
unsigned jae keeps first minimum.
Modelled: cursor_next_417358,
bestmatch_4173a4.

Tests: assets 416/416 (cursor null/
immediate/skip/exhaust, best-match
gates + unsigned high-bit pin + equality
pin), engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
UNVERIFIED: FUN_415430 gate body,
FUN_41c9b4 point getter, FUN_416cd4
mask semantics beyond s207, cursor
callers census, [4644c0] arg setters.

## 5g189. Slice 373 results (unit gate FUN_415430 + point getter)

Gate @0x415430-41548d: dword+0xe6<=0
signed -> ret0; dword+0xd6!=0 -> ret0;
FUN_416cd4(unit,0x400)==0 -> ret0;
FUN_418ccc(unit,0x3e9)!=0 -> ret0;
FUN_418ccc(unit,0x3e8)!=0 -> ret0;
else ret1. Getter FUN_41c9b4:
[obj+0x20]!=0 -> FUN_415978(that ptr),
else obj+0x10 own point. Modelled:
unit_gate_415430, point_getter_41c9b4.

Tests: assets 417/417 (gate 6-branch
matrix incl. signed e6 and ax mask pins,
getter both branches + mask), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_418ccc query body
(0x3e8/0x3e9 kinds), FUN_415978 point
resolver, dword+0xe6/+0xd6 producers,
FUN_415490 neighbor (word74 sete seen).

## 5g190. Slice 374 results (FUN_418ccc query)

Params: ecx=kind, esi=0x7fffffff, edi=0,
mode=0 default; kind 0x3e8 -> ecx=0xb,
edi=1; kind 0x3e9 -> ecx=0xb, esi=7,
mode=1. Walk [unit+0x174] list: word0
matches ecx or esi; kind 0x3e8 then
requires dword+2==3; generic requires
mode==0; kind 0x3e9 sets mode=1 so its
matches always continue -> ret0 always
(dead check in s373 gate, faithfully
modelled). Modelled: query418ccc_params,
query418ccc_case.

Tests: assets 418/418 (params per kind,
3e8 match/mismatch/esi-miss, 3e9-never,
generic match index, empty), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_418ccc other callers
census (generic-kind uses), [unit+0x174]
list producers, word0 kind table.

## 5g191. Slice 375 results (FUN_415978 point resolver)

FUN_415978: eax+=0xf6 ret (@0x415978-7d)
— point field at obj+0xf6, same offset
best-match scores from (s372). Composed
getter: [obj+0x20]!=0 -> field20+0xf6
else obj+0x10. Modelled:
point_resolve_415978, getter_point_41c9b4.

Tests: assets 419/419 (offset + wrap
pins, composed branches incl. wrap),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_415988 neighbor body,
FUN_415980 frame-fill tail (s253 known),
point field +0xf6 producers.

## 5g192. Slice 376 results (FUN_42ad10 body head decisions)

Beyond s369 head gates: applies menu
selection (FUN_425fe8 -> find 0x160 on
[466364] -> FUN_4482e8 @0x42ad5e-7f),
builds wide-char buffer at ebp+0x7e by
appending FUN_425fec(obj) string then
static 0x45c6b8 (byte-pair copy loops
@0x42ad8b-d5), then branch select:
FUN_4231e4 ax!=0 -> formatA (fmt id
0x7d3 + (426b18==0), remaining 0x100-len,
FUN_402f98/FUN_44de30 @0x42ade6-41);
else FUN_4231cc ax!=0 -> formatB
(FUN_424be0(buf+len, 0x100-len)
@0x42ae43-7f); converge @0x42ae84.
Modelled: wide_cat_42ad92,
adhoc_bodycase_42ad10, adhoc_branchA_42ad10,
adhoc_branchB_42ad10.

Tests: assets 420/420 (wide cat incl.
empty-a, branch precedence + mask pin,
formatA fmt/remaining pins, formatB
skip/call), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: body tail @0x42ae84-42b219
(second append + draw calls), FUN_425fec/
425fe8/426b18/424be0 bodies, format
strings 0x7d3/0x7d4, FUN_44de30 sink.

## 5g193. Slice 377 results (FUN_42ad10 tail branches)

Tail @0x42ae84-42b219 traced: append
static wide string again; FUN_426ae8
ax!=0 -> formatC (fmt 0x7d5 via
FUN_402f98 + append again); FUN_4231c0
ax!=0 -> converge apply-exit @0x42b1f3
(find 0x161 on [466364] -> FUN_4482e8 ->
FUN_447e64); else formatD (fmt 0x7d0),
then FUN_4256dc eax==-1 (full) ->
formatE pattern else skip. Modelled:
adhoc_tailcase_42ad10, adhoc_apply_42ad10.

Tests: assets 421/421 (tail step lists
for apply/formatE/formatD_done, u16 mask
pin, apply constants), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: formatE middle
(@0x42af8e-42b1d0 appends/formats),
FUN_426ae8/4231c0/4256dc bodies, format
strings 0x7d0/0x7d5, FUN_402f98 sink
formatting (modelled s350 usage).

## 5g194. Slice 378 results (FUN_42ad10 formatE/F/G middle)

FormatE (fmt 0x7d1 + append) converges
@0x42afe9: FUN_4232e0 result stored
[ebp+0x27e]; nonzero -> formatG (fmt
0x7db, append 0x45c6c0, FUN_4162ec append,
append 0x45c6c4) then name loop over
FUN_417304/FUN_417358 cursor (mask
0x800 via FUN_416cd4, names via FUN_
44de30 with separator by counter,
counter<3 signed loops, else append
0x45c6d4 exit); loopend counter==0 ->
formatH fmt 0x7dc else append converge.
Zero -> formatF fmt 0x7d2. Modelled:
adhoc_formatE_case_42afe9,
adhoc_formatG_step_42b0f1,
adhoc_loopend_42b195.

Tests: assets 422/422 (select incl. mask
pin, G-step exit/next/append branches +
signed counter pin, loopend), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4232e0 body, FUN_4162ec
string getter, FUN_416d08 name getter,
format strings 0x7d1/0x7d2/0x7db/0x7dc,
static wide strings @0x45c6b8+.

## 5g195. Slice 379 results (static strings + e0/e4 accessors)

Wide-string units read via
pe_va_to_offset at every FUN_42ad10
append VA: 45c698=[0], 45c6b8=[10,0]
(newline), 45c6bc=[25637,10,32,0],
45c6c0=[32,0] (space), 45c6c4=[10272,0],
45c6c8=[8236,0], 45c6cc=[29477,29477,0],
45c6d4=[11822,46,2601,0]. FUN_4232e0
returns dword[obj+0xe0]; setter
FUN_4232e8 stores it; FUN_4232f0
returns zero-extended word[obj+0xe4].
Modelled: wide_strings_45c6b8,
obj_dword_e0_get_4232e0,
obj_dword_e0_set_4232e8, obj_word_e4_get_4232f0.

Tests: assets 423/423 (all 8 unit lists
exact, accessor masks), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: string decoding semantics
(mixed narrow/wide fragments in DGROUP
string pool), FUN_423300 word setter
callers, dword+0xe0 producers.

## 5g196. Slice 380 results (name getters FUN_4162ec/416d08)

FUN_416d08 returns obj+0x44. FUN_4162ec:
null arg -> default 0x46474c; else scans
12 records (stride 0xd0 @0x45e9d8) whose
dword AND arg !=0, building scratch
[464bec]: first match appends only the
record string (record+0x6c), later matches
append mid string @4647b0 first; each
append gated by byte-length total <0x80
(scasb first-zero-BYTE lengths). Returns
scratch 0x464bec. Modelled:
unit_name_ptr_416d08, wide_strlen_bytes_4162ec,
getter4162ec_build, getter4162ec_default.

Tests: assets 424/424 (name offset+wrap,
byte-len scan pins, build first/subsequent
append + skip pins, default const), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: record table @0x45e9d8
producers (12x208B), scratch [464bec]
other readers, FUN_4162ec callers census.

## 5g197. Slice 381 results (equality predicates + range + find)

FUN_4231c0/cc/d8/e4: ax=(word[obj+0x62]
==0x20/0x22/0x27/0x21); FUN_4231f0/fc:
word[obj+0x12]==0x51/0x4f; FUN_423208:
1<=eax<=6 unsigned -> 1 else 0;
FUN_426ae8 returns word[obj+0x158];
FUN_426af0 returns dword[obj+0x18];
FUN_426af4 finds first [465dc0] datum
with dword+4==target else 0. Modelled:
pred_word62_4231c0/cc/d8/e4,
pred_word12_4231f0/fc, range16_423208,
obj_word158_426ae8, obj_dword18_426af0,
list_find_data4_426af4.

Tests: assets 425/425 (each predicate
hit/miss + mask pin, range boundaries
0/1/6/7/-1, accessor masks, find
first/exhaust), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: word62 kind table producers,
[465dc0] list insert census, FUN_423208
callers, word158/word12 field meanings.

## 5g198. Slice 382 results ([465dc0] object-list init/producer)

Init FUN_423308: [465db4]=FUN_44ab90
(0x45c598, 0x460814), heads 465db8
(first [465dc0]) and 465da0 (first
[465da8]) flags=4. Producer FUN_423344:
alloc 0x188 (null -> report 0x2710),
insert into 465db8 BEFORE fills, zero
+0x10e/+0x12c, template copy 0xac bytes
to +0x42, magic dword+0x184=0xbec,
word+0xf2=stack arg; classify flag =
!(word64==0x2a || word62 in {0x20,0x21})
selects fnptr 0x412a8c/0x412a64 for the
FUN_445244 sprite lookup; lookup-null ->
FUN_423964 cleanup ret0. Modelled:
objlist_init_423308, objlist_head_fields_423308,
objlist_create_423344, objlist_create_fields_423344.

Tests: assets 426/426 (init order/pre-call,
head fields, create report/classify fnptr
matrix incl. sprt-null branch, fill
constants), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: producer tail after 4466cc
(@0x42345c-423650), FUN_431ac4/431af8
hooks, fnptr callees 412a64/412a8c,
FUN_423344 callers census, 465da0 list
role (second head inserts @4239a3+).

## 5g199. Slice 383 results (FUN_423344 producer tail)

Tail @0x42345c-423655 traced: sprt-found
path stores word+0xc from template+0x8c,
zeroes +0xe, pair-stores into saved arg
iff both its words zero; grid gate
(template +0x7e/+0x82 both zero or
FUN_404d38 flag&9==0 -> skip; FUN_40fd70
ax==0 -> ret0 cleanup); FUN_423d4c!=0 ->
FUN_423964 ret0; mark104 (word+0x104:=1
between FUN_431ac4/af8 hooks) when
word62==0x21 or unit-null-checks pass
(FUN_4112b4==0 or FUN_410d98!=0), skips
when unit null or 410d98==0; tail3 timer
source by word+0xec (FUN_443c6c cb
0x4232a0 vs FUN_422a54 path) and cbmp
load iff word+0xd2!=0. Modelled:
produce_pair_store_42345c,
produce_gridgate_4234a9,
produce_tail2_42352a, produce_tail3_42362b.

Tests: assets 427/427 (pair store, grid
gate skip/ret0/proceed, tail2 precedence
matrix, tail3 sources incl. masks),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_423100/42310c branch
pair @0x423592-a7 middle, FUN_4466cc
pair producer, FUN_423d4c/FUN_423964
bodies, timer cb 0x4232a0, FUN_40514c/
422a54 alternate timer path.

## 5g200. Slice 384 results (kind-flag pair FUN_423100/42310c/423118 + call gate)

Predicates word62==0x1f (423100) and
==0x1e (42310c); composite FUN_423118
returns 1 iff either. Producer middle:
combined ax from both predicates;
ax==0 and word64==0x2a (or byte+0xda&4
set in either arm) -> FUN_423f94(obj,0);
then word+0xea unsigned==0 skips timer
create to tail3 (s383). Modelled:
pred_word62_423100, pred_word62_42310c,
kindflag_423118, produce_call423f94_4235ae,
produce_timer_gate_4235d3.

Tests: assets 428/428 (predicates +
composite incl. mask pin, call-gate
matrix, timer gate), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_423f94 body, byte+0xda
flag producers, FUN_423118 callers
census, word62 kind table (0x1e/0x1f vs
0x20/0x21/0x22/0x27 predicates s381).

## 5g201. Slice 385 results (FUN_423f94 timer arm + producer census)

FUN_423f94: [obj+0x38]!=0 -> ret0 already;
else base = edx arg or word[obj+0xdc],
jitter dword = base + remainder(FUN_43fa07(),
word[obj+0xde]) + 1 when divisor nonzero
(idiv remainder in edx — R1 s385 proved
an initial quotient model wrong, fixed),
delay = 1000x via shift/sub/add/shl3
sequence, word[obj+0x100]:=1, arm via
FUN_443c5c (s368 wrapper) storing result
[obj+0xf4], ret0. Censuses: FUN_423344
exactly 1 caller @0x42374b; FUN_423f94
exactly 5 sites. Modelled: timer_delay_423f94,
timer_arm_case_423f94, producer_caller_423344,
timer_call_sites_423f94.

Tests: assets 429/429 (delay base/jitter/
trunc-negative/mask pins, arm gate,
censuses), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: timer callback @0x424008
body (neighbor seen @0x424008), FUN_
43fa07 rng source (s105 seam), producer
caller @0x42374b context, [obj+0x38]
timer-handle writers.

## 5g202. Slice 386 results (timer callback FUN_424008)

Callback @0x424008-b9: [obj+0xf4]:=0;
[obj+8]==0 -> ret; FUN_446860 gate ->
FUN_44684c; word[obj+0xb6]>1 unsigned
-> delay cycle: counter[obj+0xe] =
remainder(counter+1, word_b6) (idiv
remainder in edx, s385 lesson), delay
word = rem*1000+word[obj+0xc] &0xffff
registered via FUN_445a70 (zero result
skips second register); word<=1 goes
straight to second register; finally
FUN_446028 re-arms with cb 0x4240bc.
Modelled: timer_cb_delay_424008,
timer_cb_case_424008.

Tests: assets 430/430 (delay remainder
cycle incl. negative-counter pin, step
cases ret/call44684c/register232/rearm),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_445a70 register contract
(s193 reshuffle modelled), FUN_446028/
44684c/446860 bodies, callback chain
0x4240bc successor, word_b6/counter
producers.

## 5g203. Slice 387 results (successor callback FUN_4240bc)

Successor @0x4240bc-42416a: zeroes
word[obj+0x100]; byte+0xda&0x80 with
FUN_446874!=0 -> FUN_446844; word62
==0x1f (inline sete) -> FUN_424a40;
arm gate word64==0x2a or byte+0xda&4,
then dword+0xf4==0 required; rearm delay
= (word+0xdc + remainder(rng,
word+0xde)+1)*1000 via FUN_443c5c with
cb 0x424008 stored [obj+0xf4]. Modelled:
succ_case_4240bc, succ_delay_4240bc.

Tests: assets 431/431 (step sequences
incl. mask/arm pins, delay remainder
pins), engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
UNVERIFIED: FUN_424a40 body, FUN_446028/
44684c/446874 interface callees, byte
+0xda flag producers, successor caller
census (timer chain registration).

## 5g204. Slice 388 results (FUN_424a40 kind helper)

FUN_424a40 @0x424a40-424ae8: calls
FUN_446158([obj+8]); word62==0x1c ->
FUN_416788([obj+0x34]); word62==0x27 ->
FUN_41b82c pack (push 9, vtable word,
word22-1, word138, word134, word20,
word130, type 0x45c5a8); word[obj+0xd6]
!=0 -> FUN_445a70 register (cb 0x424328,
bx=word d6) else direct FUN_424328(obj).
Modelled: adhoc424a40_case,
adhoc424a40_pack.

Tests: assets 432/432 (kind branch steps,
mask pins, pack constants incl. dec wrap),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_446158/416788/41b82c
bodies, FUN_424328 successor-of-successor
body, word130-138 field meanings.

## 5g205. Slice 389 results (FUN_424328 successor-of-successor)

FUN_424328 @0x424328-42442b: [obj+0xfc]
nonzero -> FUN_443d84 cancel + zero store;
byte[obj+0xda]&4 -> FUN_423f94(obj,0) re-arm;
word62==0x20 skips, else FUN_4163f4(
[obj+0x34],[obj+0x180]) unless either zero.
Kindflag gate FUN_423100/42310c (0x1f/0x1e):
0x1e -> FUN_41d058/41d064 pairs on
[obj+0x3e]; 0x1f/other gated -> FUN_41d234
(dx=word[obj+0xe6]); w62==0x1f and
word[obj+0xe4]==0x17 -> timer-clear
FUN_422c24(0xe3,[obj+0x12c]) + zero store.
Modelled: succ2_case_424328,
succ2_kindpath_424328.

Tests: assets 433/433 (cancel/arm/4163f4
gate matrix, kind sub-paths, timer-clear
w_e4==0x17 pin incl. mask), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: exit @0x424430 body, epilogue
@0x424851, FUN_4163f4/41d234 bodies
(41d058 word46 getter s304), FUN_422c24
timer-clear contract.

## 5g206. Slice 390 results (FUN_424328 exit dispatch + epilogue)

Exit @0x424430 dispatches on word62:
0x1d (arg = [0x38] or [0x34]; 417e3c/
4168a4/4171e8, 404d68 mask4, 4241ec,
422c24 eax0xe5 + zero38, 422958 eax0xe7
+ zero12c), 0x22 (byte+0x15c==0x64 gate:
416d0c/41d39c/state->dword+0x17c map
1->3,2->2,4->4,0x12->6 else1, word164
set, zeroes; else 4171e8+zero38), 0x1c
(4241ec), 0x24 (pack if [0x130]!=0;
d8==0x274a counter clamps 0x274b/0x274e
else 0x2744/0x2747), 0x1b (42423c), 0x26
(41c514+42423c), 0x20 (415424 split:
416434/4163f4/422958 or 416a50/418070/
423f94/clear118; counters
0x2741/0x2742/0x4e43), 0x21 (404ab0/
403ba8), 0x23 (signed-count loop
41b82c type 0x45c5a0), else epilogue.
Epilogue @0x424851: w62!=0x20 ->
[0x34]:=0; [0x3e]:=0; 433888, 42ad10,
426720; [0x106] vfunc call if nonzero;
zero106/zero10a; ret. Modelled:
succ2_exit_kind_424430, succ2_k1d_424442,
succ2_k22_state_4244e9, succ2_k22_case_4244b0,
succ2_k24_counter_4245aa, succ2_k20_case_4246e1,
succ2_k23_iters_4247dc, succ2_epilogue_424851.

Tests: assets 434/434 (dispatch table,
k1d arg mask, k22 state vector, k24 clamp
pins incl. wrap, k20 branches, k23 signed
count, epilogue zero34 polarity),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: k24 pack block @0x4245aa-610
body, k23 loop body details (40f7e4/
404cc0/41b82c contracts), FUN_4241ec/
42423c/433888/426720 callees, k20
415424/416434/416a50/418070 bodies.

## 5g207. Slice 391 results (k24 pack block + FUN_4241ec/42423c/4242f8)

k24 pack @0x4245aa-610: [obj+0x130]==0
(full dword) skips to counters (s390);
else memset44fa50 0x20 stack buf,
417e3c([0x34]) -> 40f7d0 pack at esp+0xa,
word[esp+0xe]:=1, dword[esp+6]=[[ret]],
word[esp]=lo([0x130]), dword[esp+0x18]=
[0x130+4*[0xee]], 41c37c. FUN_4241ec:
param word = arg&0xffff zero-ext; [0x38]
pair 41b020/41b054 then [0x34] pair,
each gated nonzero. FUN_42423c:
[0x130]==0 -> eax=0 ret; else same
memset/417e3c/40f7d0 pack plus words
134/138/13c/140/144 at esp+e/10/14/16/12,
dword[esp+2]=[0x148], word[0x130]==0xf
(16-bit cmp — R1 s391 proved width)
-> dword[esp+0x18]=[0x14c], 41c37c.
FUN_4242f8: [0x106]!=0 -> vfunc call
*[0x106]([0x10a]); zero106/zero10a.
Modelled: succ2_k24_pack_42459a,
adhoc4241ec_case, adhoc42423c_case,
adhoc4242f8_case.

Tests: assets 435/435 (pack gate+mask,
steps exact, 4241ec pairs, 42423c cond
esi==0xf incl. wrapped pin, 4242f8),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_44fa50 memset contract
detail, FUN_40f7d0/41c37c/41b020/41b054
bodies, k23 loop body, stack-buf field
meanings at esp offsets.

## 5g208. Slice 392 results (k23 loop pack + progression)

k23 loop @0x4247dc-424851: edi=[0x140],
count=[0x130] saved; signed <=0 skips.
Per iter: 40f7e4(out=esp+0x24, edx=edi,
ebx=[0x144] dword), 404cc0([0x148], 0),
then 41b82c pack (push 9, [0x148],
out+2 word zero-ext, edi; ecx=word13c,
ebx=word138, edx=word134, type
0x45c5a0; ebp++ before call), count
reload, edi+=3, signed jl loop. Modelled:
succ2_k23_pack_4247dc, succ2_k23_loop_4247dc
(iter count agrees with s390
succ2_k23_iters_4247dc).

Tests: assets 436/436 (pack constants +
mask pins incl. dword 144, edi progression
+3 with wrap, signed-zero counts),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_40f7e4/404cc0 bodies,
out-point word (+0x24/+0x26) field
meanings, FUN_41b82c stack-arg order
beyond push sequence.

## 5g209. Slice 393 results (FUN_40f7e4 point pack + FUN_404cc0 lookup)

FUN_40f7e4 is 8 bytes, no prologue:
word[eax]=dx, word[eax+2]=bx, ret.
In k23 (s392) edx=edi ebx=[0x144], so
s392 arg_point = [0x144]&0xffff (pinned
cross-helper). Neighbour FUN_40f7ec
point-equal: both words equal -> 1
else 0. FUN_404cc0: al (arg&0xff) in
{0x41,0x50} -> direct FUN_404ab0(arg);
else FUN_404bd0 index -> table
[0x4639a0+4*idx] nonzero returns table
value, zero falls to direct. Modelled:
point_pack_40f7e4, point_eq_40f7ec,
type_lookup_404cc0.

Tests: assets 437/437 (pack masks + k23
tie, equal matrix, lookup al-gate/table/
null branches incl. 0x10041 mask pin),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_404bd0 index mapper
body, FUN_404ab0 body (k21 caller
s390), table @0x4639a0 population,
point_pack callers census.

## 5g210. Slice 394 results (FUN_404bd0 index + FUN_404ab0 dispatch)

FUN_404bd0: v=swap16(low16(arg)) unsigned
chain -> category (0x434f:0, 0x4452:4,
0x454c:5, 0x4558:3, 0x524d:2, 0x5745:1,
else incoming edx&0xffff); digits from
swap16(high16): parsed=(hi-0x30)*10+
(lo-0x30); index=cat*100+(parsed&0xffff)
(@0x404bd0-cae). FUN_404ab0: al==0x41 ->
417294, al==0x50 -> 423f8c; else same
code chain -> 4137ac/410f78/41cc9c/
403dd8/417294/41224c, each wrapped by
44e91c(edx=0x404aa0); default eax=0.
Modelled: _swap16_404bd0,
type_index_404bd0, type_dispatch_404ab0.
Neighbour FUN_404cb0 stores edx at
[0x4639a0+4*index404bd0(arg)] (writer).

Tests: assets 438/438 (swap, cat vector,
digit pins incl. negative-parsed wrap,
dispatch branches incl. al gates +
null), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44e91c wrap contract,
dispatch callees (4137ac/410f78/41cc9c/
403dd8/41224c) bodies, table
@0x4639a0 population census, real
4-char type codes per category.

## 5g211. Slice 395 results (FUN_44e91c find wrap + FUN_404aa0 cmp)

FUN_44e91c(head, key in ebx, cmp in edx):
walks nodes from [head+8] via next@+4,
calls cmp(node datum @+0, key); first
zero (match) returns node datum ([node]
deref), exhausted/head-null returns 0
(@0x44e91c-94e). Sibling FUN_44e950
same walk returns the node itself.
FUN_404aa0 cmp stub: derefs both args,
setne -> 0 iff dwords equal else 1;
passed as immediate edx=0x404aa0 (0 E8
sites). Census: 44e91c x14 sites (7 in
FUN_404ab0 s394 + 410c70/410e39/410e69/
410eb6/410ef1/41f7c0/4346fc); 44e950 x1
@0x42ba59. Modelled: cmp_dword_404aa0,
find_datum_44e91c, find_node_44e950,
wrap_call_sites_44e91c.

Tests: assets 439/439 (cmp masks, first-
match/null/empty datums, node-index vs
datum distinction, census dict),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: non-404aa0 cmp functions at
other 44e91c sites (410xxx pathfind
callers), FUN_44e950 caller @0x42ba59
context, head/node producers for the
404ab0 dispatch callees.

## 5g212. Slice 396 results (404ab0 callee heads)

All six s394 dispatch callees are 6-byte
head accessors (mov $HEAD,%eax; ret):
4137ac->0x4644ac, 410f78->0x46447c,
41cc9c->0x465554, 403dd8->0x46391c,
41224c->0x464494, 423f8c->0x465db8
(objlist head, s382); plus 417294->
0x4644cc (s370). The s395 finder walks
[head+8]. Neighbour thunks: 410f80
eax+=0x3c, 403de0 eax+=0x26 (scorer
wrapper 41225c calls it), 41cca4
[eax+0x20]=edx setter, 41cca8 get20,
41ccac getc. Modelled:
dispatch_heads_404ab0, thunk_add_410f80,
thunk_add_403de0, field20_get_41cca8,
fieldc_get_41ccac.

Tests: assets 440/440 (head VA dict,
thunk adds incl. wrap, field picks),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: head struct producers/
node contents per VA, relation thunk
target 0x403e20 body (graph s205
neighbour), scorer wrapper 41225c
body beyond 403de0 call.

## 5g213. Slice 397 results (relation FUN_403e20 + scorer/timer)

FUN_403e20 (jmp target of relation
thunks 412254/4137b4): word[A+0x22]!=0
-> 0; [A+0x3a]!=0 and 416cd4(other) ax
==0 -> passthrough eax; [A+0x3e]==0 ->
1; 416734(other)==0 -> 0; else kind
compare: f3e<0x17 -> 41cc10()&ffff ==
f3e, else 41cc90()&ffff == f3e (sete
0/1) (@0x403e20-94). FUN_41225c scorer:
adj=eax+0x26 (403de0); adj==0 -> 0 else
200*44e708(adj) (@0x41225c-7d).
FUN_4122b8 timer step: sum=[45e84c]+
[45e848]; ==0xe -> state=-2, ==0 -> 2;
unsigned div counter%0xda -> table byte
@0x45e858 -> [45e850], counter++.
Arm FUN_412280 (cb 4122b8 delay 0x21 ->
[0x4644a8]) + cancel FUN_4122a0
(443d84 + zero). Modelled:
relation_eval_403e20, scorer_wrap_41225c,
timer_cb_step_4122b8, timer412280_arm.

Tests: assets 441/441 (relation gates
incl. passthrough/mask/compares, scorer
zero/scale pins, timer sum/div steps,
arm constants), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44e708 body, table
@0x45e858 contents/divisor 0xda origin,
graph-node field meanings (+0x22/3a/3e),
FUN_412280 caller census.

## 5g214. Slice 398 results (FUN_44e708 count getter)

FUN_44e708: eax=[eax+0x10] ret (list
count at head+0x10, pool head s225).
Neighbour FUN_44e70c: count==0 -> 1
else 0 (sete). Scorer tie: FUN_41225c
(s397) calls 44e708 on (eax+0x26) then
scales x200 — composed pin 200*3=600.
Census (E8 byte scan): 44e708 x93
sites incl. 0x412267; 44e70c x12.
Modelled: list_count_44e708,
list_isempty_44e70c, count_census_44e708.

Tests: assets 442/442 (getter masks,
is-empty polarity incl. wrap pin,
census, composed scorer pin),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: individual alignment of
all 93 byte-scan sites, FUN_44e718
list_to_array body beyond s228 model,
head+0x10 writers census.

## 5g215. Slice 399 results (timer table @0x45e858)

218 bytes at DGROUP fileoff 0x5d258,
values 7..13 only: indices 0..46 are
wave16 [7,8,9,10,11,12,13,13,13,13,12,
11,10,9,8,7] repeating (idx&15), from
47 on all 7 (rule verified 218/218
against image). Counts: 7x176, 13x12,
8/9/10/11/12 x6 each; sum 1688. Init
dwords: [0x45e848]=1, [0x45e84c]=
[0x45e850]=[0x45e854]=0. This table
feeds the s397 timer step byte
([0x45e858+rem], rem=counter%0xda).
Modelled: timer_table_byte_45e858,
timer_table_45e858, timer_state_init_45e848.

Tests: assets 443/443 (wave pins incl.
peak/flat boundary 46=8/47=7/49=7,
full-table counts+sum, init globals,
s397 step tie), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: table writers (static
image only? any runtime patchers),
0x45e848-858 semantics beyond s397
step, FUN_412280 caller census.

## 5g216. Slice 400 results (timer arm census + table refs)

FUN_412280 arm: exactly 1 E8 caller
@0x4020ec (after FUN_43ed30 test);
FUN_4122a0 cancel: exactly 1 @0x4021e1
(after FUN_40bb94); cb FUN_4122b8 has
0 E8 sites (immediate load in arm).
Table @0x45e858: exactly 1 immediate
ref @0x4122fa inside the cb step — no
writers anywhere (static image table,
s399). Globals refs (objdump+imm scan
agree): 45e848 x3, 45e84c x3, 45e850
x3, 45e854 x2; extra readers shift
[45e84c]/[45e850] <<4 then call
4208fc (@0x41287d/41298f/412aaa).
Modelled: timer_arm_callers_412280,
timer_table_refs_45e858.

Tests: assets 444/444 (caller lists,
ref counts, reader sites), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_4208fc consumer body,
arm caller @0x4020ec function context,
FUN_412320 neighbour function body.

## 5g217. Slice 401 results (FUN_4208fc setter + FUN_412320 gate)

FUN_4208fc: [0x465d50]=eax; ret
(@0x4208fc-901). Timer readers load
[0x45e84c]/[0x45e850], shift <<4, call
it (s400 sites). Census: 17 E8 sites
(412320 cluster); imm refs to
0x465d50: setter + readers @420b56/
421aa2/421c4f. FUN_412320 head gate:
word[edx+0x20a]!=0 -> eax=0x12 + clear
word; ==0 and [0x4635e0]>= [edx+0x20c]
unsigned (jae) -> 41672c/4112a4 path
value=(ax==0)+5; below -> 0x12 block
(@0x412320-395). FUN_412320 itself has
0 E8 callers (indirect entry).
Modelled: global465d50_set_4208fc,
timer_reader_shift_41287d, fn412320_gate,
setter_census_4208fc.

Tests: assets 445/445 (setter mask,
shift wrap, gate branches incl.
unsigned-jae pin, census), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_412320 body beyond
head gate (large, ret $0xc @4128a3),
[0x465d50] reader bodies, FUN_4112a4/
41672c contracts, 412320 entry path.

## 5g218. Slice 402 results ([0x465d50] readers)

All three [0x465d50] readers use the
same signed sequence: edx=sar31(x)<<4;
eax=sbb(edx,x); sar4 (@0x420b55-64,
@0x421aa1-b0, @0x421c4e-5d) = trunc-
toward-zero /16 on _s32(x) — inverse
of the s401 <<4 store (roundtrip pin
3->48->3). Sibling setter FUN_4208f4
stores [0x465d4c] (@0x4208f4-f9).
Modelled: global465d50_read_420b55,
global465d4c_set_4208f4.

Tests: assets 446/446 (trunc pins incl.
negative -47->-2, extremes, roundtrip,
sibling setter), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: reader function bodies
beyond the /16 sequence (4409dc
calls with [465d40]/[465d44] before),
[0x465d4c] readers census, meaning of
the 465d40-465d50 global cluster.

## 5g219. Slice 403 results (465d40-cluster census)

[0x465d4c] x6 refs: stores @4206fd/
420749/4208e0/4208f4(setter s402),
loads @420d72/@42225c — both loads use
it as a byte-table base: byte[base+idx]
with idx a zero-extended byte, zero
flag tested (@0x420d72-7c je, @42225c-
68 store to [esp+0x64]). [0x465d40]
x10 refs (loads feed 4409dc calls in
s402 readers), [0x465d44] x6,
[0x465d50] x4 (s402). Modelled:
global_cluster_refs_465d4c,
global_byte_load_420d72.

Tests: assets 447/447 (census dict,
byte-load addr/zero pins incl. wrap),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: [465d4c] store-site bodies
(@4206fd area), byte-table contents/
producer, [465d40]/[465d44] setter
bodies @42079d/4208a2, wider
465d30-465dd0 cluster census.

## 5g220. Slice 404 results ([465d4c] writer sites)

Alloc store @4206fd: eax->[465d54]
first (@4206e4); nonzero -> [465d4c]
= eax + zero-fill; zero -> assert
44abe0(0x2710,0) (@4206e9-f8 jne).
Free-clear FUN_42073c: free [465d54]
via 44dc8c, zero [465d4c] + [465d54]
both from edx=0 (@42073d-55).
Finish store @4208e0: after 12-byte
copy loop, [465d4c]=[465d54]=edi.
Pair slot [465d54] x8 refs (4 stores
4206e4/420714/42074f/4208e6, 4 loads
4206d2/420730/42073d/4208bd).
Modelled: alloc_store_4206fd,
free_clear_42073c, finish_store_4208e0,
pair_refs_465d54.

Tests: assets 448/448 (alloc branches
incl. mask pin, free steps, finish
stores, pair census), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: alloc function @4206xx
head (size source), zero-fill loop
bounds @420702+, FUN_42073c callers,
[465d54] vs [465d4c] semantic split
(kept-buffer vs current).

## 5g221. Slice 405 results (alloc FUN_4206d0 + rng table)

FUN_4206d0: saves [465d54], alloc
0x100 via 44dc20, store pair slots
(s404); success -> ramp fill
buf[i]=i&0xff for i<0x100 (@420702-10,
NOT zero-fill: dl=index byte), then
rng fill: edx 1..256 stores of
43fa07() bytes at [0x465c2f+edx] =
0x465c30..0x465d2f (@42071a-2c);
eax=0 ret. Census: 4206d0 x1 caller
@401bff; free 42073c x1 @401e66.
Getter FUN_4206c0: 446738([465c20])
&0xffff (0 E8 callers). RNG table
readers: imm refs @4212ad+ (x8).
Modelled: alloc4206d0_case,
ramp_byte_420702, rng_table_addr_42071a,
getter_4206c0.

Tests: assets 449/449 (branches, ramp
pins, rng addr range, getter mask),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_43fa07 rng source
(s105 seam), ramp purpose (identity
permutation seed?), 446738 body,
caller @401bff context.

## 5g222. Slice 406 results (FUN_446738 word getter + rect neighbours)

FUN_446738: ax=word[eax+0x14] ret
(upper eax preserved; sole caller
4206c0 masks). Neighbours: 4467b0
get dword+0xc, 4467b4 set dword+0x10
=edx, 4467b8 get dword+0x10 (rect
field accessors); FUN_4467bc flag40:
ret_bl=(byte+0x18&0x40)==0, dx16==0
sets bit6 else clears ($0xbf), ret bl;
FUN_446744 rectfit gate: byte&8 set
AND [obj+0xaa]!=0 required else
fallthrough 4466dd. Census: 446738
x1 @4206c5, 446744 x3, 4467b0 x2.
Modelled: word14_get_446738,
dword_pair_4467b0, flag40_4467bc,
rectfit_gate_446744.

Tests: assets 450/450 (getter masks,
flag40 incl. 16-bit dx pin, gate
matrix), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: 446744 compute body
(sar16 offsets @446759+), 446740
setter fallthrough anomaly (no ret),
4467db list-walk body, rect struct
field meanings (+0xc/+0x10/+0x14).

## 5g223. Slice 407 results (FUN_446744 compute body)

Per axis (sar16 = signed hi-word):
x = sar16(obj+6) - sar16(sub+0xc)
- thalf(sar16(sub+0x10)) -> word[obj];
y = sar16(obj+8) - sar16(sub+0xe)
- thalf(sar16(sub+0x12)) -> word[obj+2]
then word[obj+2] -= word[obj+0xc]
(@0x446759-7af). thalf = bias+sar1
trunc-toward-zero /2 (@44676f-74).
Gate is s406 rectfit_gate_446744.
Modelled: rectfit_compute_446744
(+ _sar16/_thalf_446744 helpers).

Tests: assets 451/451 (compute pins
incl. negative thalf cases, final
word[c] subtraction), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: fallthrough target
4466dd body, sub-object (+0xaa)
producer/field meanings, 446740
setter fallthrough anomaly.

## 5g224. Slice 408 results (rectfit fallback @4466dd + neighbours)

Fallback @4466dd (446744 gate-fail
tail): word[obj]=word[obj+8],
word[obj+2]=word[obj+0xa] then same
word[obj+2]-=word[obj+0xc] as compute
(@0x4466dd-f7). Neighbours: FUN_4466f8
word[obj+0x16]=dx, word[obj+0x14]=
dx-word[obj+0xa] then call 44671c;
FUN_446710 get word+0x16; FUN_44671c
entry: [obj+0x64]+4 dword gate
(walk 4467e9 vs test 4467f5), with
setter prefixes 446718/446740 falling
through into following bodies (no ret).
Modelled: rectfit_fallback_4466dd,
word16_pair_4466f8, word16_get_446710,
fn44671c_gate.

Tests: assets 452/452 (fallback copy/
subtract pins, pair stores, gate),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_44671c walk body
(@4467db+ compare word+0x14 loop),
FUN_4466cc rect-copy wrapper @44ae08,
fallthrough-prefix entry callers.

## 5g225. Slice 409 results (FUN_44671c insert find)

Sorted-insert search by unsigned
word+0x14: chain A (next@+4): advance
while node_word<key (edi=1, holder=
last advanced node); edi set at exit
-> insert_a via pool 0x471670 +
44ea14 (@4467db-f5/833-36; AT&T cmp
dst,src operand order — R1 s409
proved initial reading inverted).
edi==0 -> chain B (next@+8): advance
while word>key (esi=1); esi set ->
insert_b
(same call), else none (@446803-83b).
Neighbours: 446844 incw word+0x48,
44684c dec word+0x48 + sete zero.
Modelled: pool_insert_find_44671c,
refcount48_inc_446844,
refcount48_dec_44684c.

Tests: assets 453/453 (chain A/B pins
incl. equality strictness, refcount
wrap/zero flag), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44ea14 insert body,
chain A/B list producers (pool
@0x471670 s225), word+0x48 refcount
writers census, entry gate s408
caller contexts.

## 5g226. Slice 410 results (FUN_44ea14 pool insert)

Move semantics: unlink node from its
current list (+4=next, +8=prev; head
first@+8 last@+0xc count@+0x10):
prev-null -> first=next else
prev.next=next; next-null ->
last=prev else next.prev=prev;
count-- (@0x44ea19-37). Then insert:
holder==0 -> at head (new prev-null,
next=old first, jmp count++ @44ea3e-
54); else after holder splice, tail
case sets last (@44ea56-73). Net
count delta 0 both paths. Modelled:
pool_insert_44ea14.

Tests: assets 454/454 (unlink/insert
step variants, net-zero count),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: holder==0 with empty
head ([ebx+8] store on null first —
caller guarantee?), FUN_44ea14 other
callers census, pool 0x471670 list
producers (s409 chains).

## 5g227. Slice 411 results (44ea14/44671c caller census)

FUN_44ea14: exactly 1 E8 caller
@0x446836 (inside FUN_44671c s409 —
sole insert path, objdump-confirmed).
FUN_44671c: 5 E8 callers @445193/
445452/445539/4466c3/446707.
Pool head 0x471670: 8 immediate refs
@444f85/444fb6/444fca/4450b9/445363/
4467fb/44682f/446a20 (objdump grep
count 8 agrees). Modelled:
insert_callers_44ea14,
pool_head_refs_471670.

Tests: assets 455/455 (caller lists,
pool ref census), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 44671c caller contexts
(@445193 cluster bodies), pool list
producers at 444fxx refs, holder==0
empty-head guard (s410).

## 5g228. Slice 412 results (44671c caller gates)

@445193: call 44668c then stack byte
bit2 SET skips 44671c (@44518a-93,
ret $0xc epilogue shared). @445452:
walk list [471698] calling 44671c per
node ([node+4] next), then clear
44e670(0x471690) (@445446-63). Twin
@445539/@4466c3: call 446744 rectfit
first, byte[obj+0x18]&4 set ->
word14=word16-word0xa + call 44671c
(@445518-39). Modelled:
findcall_gate_445193,
findcall_gate_445539,
findcall_loop_445452.

Tests: assets 456/456 (gate polarities
incl. inverted 445193, rectfit-first
steps, loop count+clear), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: caller function bodies
(@44517b/@4453c1/@4454xx clusters),
FUN_44668c contract, list @471698
producer, 44e670 clear (s366 modelled).

## 5g229. Slice 413 results (FUN_44668c rectset + caller head)

FUN_44668c(obj,dx,bx): word+8=dx,
word+0xa=bx, call 446744 rectfit,
44b244([obj+0x1a]+0x10) -> word+0x68,
byte+0x18&4 -> word+0x14 = word+0x16
- word+0xa + call 44671c (@44668c-c9;
this IS the s412 twin body).
Caller head: ebp!=0 -> 445a70 register
(ecx=0, pushes 0,0, ebx&ffff); nonzero
result -> early ret 0 ($0xc); zero or
ebp==0 -> 44668c(sar16/movswl of
[edi]) then s412 gate (@445156-93).
Modelled: rectset_44668c,
caller44517b_path.

Tests: assets 457/457 (store masks,
word14 subtraction pins, gate steps,
early-ret matrix), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44b244 contract,
caller function head before @445126,
445a70 register reshuffle (s193
modelled), edi source object.

## 5g230. Slice 414 results (FUN_44b244 signed overlap)

Signed overlap (@0x44b244-a0): fields
sx(word+0), sar16(dword+2)=w,
sar16(dword+0)=y, sar16(dword+4)=h.
Order: ax+aw-1<bx -> 0; ax>bx+bw-1
-> 0; ay+ah-1<by -> 0; ay>by+bh-1
-> 0; else 1 (setne). jl/jg signed
(AT&T cmp dst,src). No zero-size
rule (unlike 44b2bc s214 — zero-width
rect can still overlap). Modelled:
rects_overlap_44b244.

Tests: assets 458/458 (all four fail
branches, edge-touch inclusive,
negative-coordinate signed pin,
zero-width divergence pin), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: 44b244 caller census,
rect field producers for +0x1a
sub-objects (s413), 44b2bc vs 44b244
call-site split rationale.

## 5g231. Slice 415 results (44b244 caller census)

8 E8 sites (scan+objdump agree):
store-result @4453ee/445546/44666d/
4466a4 (ax -> word[obj+0x68], rectfit
cluster s413); branch @410372/
411498/426d76/426dea (test %ax je).
Sibling FUN_44b2bc (s214): 12 E8
sites. Modelled: overlap_census_44b244.

Tests: assets 459/459 (site lists,
usage split, sibling count), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: branch-site caller bodies
(@410372/@426d76 clusters), store-site
function heads (@4453xx/@44665x),
44b244 vs 44b2bc selection rationale.

## 5g232. Slice 416 results (branch-site caller heads)

FUN_410354 separation loop: list at
[obj+0x80] null -> ret 1; per node
4267dc pack + 44b244 vs arg rect:
ax!=0 (overlap) -> ret 0 at once;
exhausted -> ret 1 (@410354-391).
Caller @426d76 gate: stack rect vs
[0x4660d0] via 44b244; ax!=0 ->
41583c(ecx); ax!=0 -> 4171b4 +
426c90 (@426d74-95), ax tests 16-bit.
Modelled: separation_loop_410354,
overlap_gate_426d76.

Tests: assets 460/460 (empty/exhausted/
first-overlap pins, gate chain incl.
0x10000 ax-wrap pin), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_41583c/4171b4/426c90
bodies, FUN_410354 caller census,
[4660d0] rect producer, @411498 twin
context beyond test/je.

## 5g233. Slice 417 results (FUN_41583c gate + neighbours)

FUN_41583c chain: 41f3e8 ax vs word74
mismatch -> 0; word11a==0 -> 0;
432f64/4151ac both ax==0 -> 0;
word11c!=0 -> 0; second 4151ac
ax!=0 -> 0; dword+e6==0 -> 0;
word116!=0 -> 0; else 1
(@41583c-8bc, ax tests 16-bit).
FUN_4171b4 cleanup: word10c==0 ret;
[d6]!=0 -> 41ef70, zero word10c,
414744. Neighbour FUN_4171e8:
word102!=0 ret; else set 1,
44684c([obj+4]), [d6]!=0 -> 41c84c.
Modelled: unitgate2_41583c,
cleanup4171b4, activate4171e8.

Tests: assets 461/461 (all gate exits,
pass pins, cleanup/activate steps),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_41f3e8/432f64/4151ac
bodies, FUN_426c90 (s416 chain tail),
word102/10c state writers census,
41583c vs 415430 (s373) split.

## 5g234. Slice 418 results (FUN_426c90 tail chain)

Gate chain (@426c90-d8): 41583c ax==0
-> ret; 4170b0 ax==0 -> ret; member
test 44e99c(head 0x4661d8) ax!=0 ->
ret; else 44e2d8 insert + 44e708
count -> [0x4661f0]. Neighbour
@426cdc rebuild: 41f3e8, walker
41729c(cb 0x41713c, cwtl key), clear
44e670 head + zero [4661f0], 42c048.
Modelled: tailchain_426c90,
rebuild426cdc_steps.

Tests: assets 462/462 (all four exits,
ax16 mask pin, rebuild constants),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: FUN_4170b0/44e99c/44e2d8
bodies, head 0x4661d8 producers,
426c90 caller census, FUN_42c048 body.

## 5g235. Slice 419 results (gate head/second + membership)

FUN_4158c0 = s417 gate first half
(key/11a/432-or-4151ac/11c -> 1/0).
FUN_4170b0: head ax==0 -> 0; 11c!=0
-> 0; 4151ac ax!=0 -> 0; e6==0 -> 0;
116!=0 -> 0; else side effects
(word104=1, 4466cc, 44667c, 446860,
ax!=0 -> 44684c) ret 1 (@4170b0-138).
FUN_44e99c membership: walk [head+8]
via +4, full-dword datum==key -> 1
else 0 (@44e99c-b7). Modelled:
gatehead_4158c0, gate2_4170b0,
member_44e99c.

Tests: assets 463/463 (head exits,
gate2 exits+steps, membership incl.
dword-mask pin), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_44667c/446860 bodies
(446860 gate in s386 chain), gate
predicate bodies 41f3e8/432f64/4151ac,
44e99c callers census, 44e9b8 move
neighbour body.

## 5g236. Slice 420 results (FUN_44e2d8 append wrappers)

FUN_44e2d8(head,value): 44e3b0 mode0
insert (s225); node null -> ret 0;
else [node]=value ret 1 (@44e2d8-f2).
Twin FUN_44e2f4 via 44e480 delegate
(same shape). FUN_44e310 copy-in:
44e3b0 with size=ebx, then dword+byte
rep-movs copy src->node ret 1
(@44e310-39). Modelled:
pool_append_wrap_44e2d8,
pool_append_at_44e2f4, pool_copyin_44e310.

Tests: assets 464/464 (null/stored
branches, copy phases), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 44e310 null-path tail
(@44e33d), wrapper caller censuses,
44e480 delegate modes beyond 0.

## 5g237. Slice 421 results (FUN_44667c unpack + state getters)

FUN_44667c: bx=sar16([rect] dword),
edx=movswl word[rect], call 44668c
(s413 rectset) (@44667c-685).
FUN_446860: 1 iff word[obj+0x48]
!=0 (16-bit cmpw, double setne);
neighbour 446874 inverse (sete).
FUN_446880: word48!=0 -> 0;
word68==0 -> 0; else 1 (@446880-96)
— word68 is the s415 overlap store.
Neighbours 446898 ([obj+0xaa] word0),
4468a4 ([obj+0x7e]) getters.
Modelled: rectset_from_rect_44667c,
refcount48_nonzero_446860,
refcount48_zero_446874,
overlap_state_446880.

Tests: assets 465/465 (unpack fields
incl. negative sar, 16-bit state pins,
overlap state branches), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 446880/446860 caller
censuses, word+0x48 refcount writers
(s409 inc/dec modelled), rect struct
producer for 44667c arg.

## 5g238. Slice 422 results (446898/4468a4 getters + census)

FUN_446898: ax=word[[obj+0xaa]]
(no null check); sole caller
@41c202 feeds ax->dx into 440db8
cbmp-by-id (s106). FUN_4468a4:
eax=[obj+0x7e]. Census: 446898 x1,
4468a4 x4 (@42855e/@43ef8d/@43f2b8/
@446cfe), 446860 x12, 446880 x3.
Modelled: subobj_word0_get_446898,
field7e_get_4468a4, getter_census_446898.

Tests: assets 466/466 (getter masks,
census dict), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: [obj+0xaa] producer/null
guarantees at caller, field7e meaning,
446880 caller contexts (@414e6a+).

## 5g239. Slice 423 results (FUN_4468a8 timer clear + resolve)

FUN_4468a8: [obj+0x60]==0 ret; else
443d84 cancel, zero [obj+0x60], word
[obj+0x1e]=1 (@4468a8-c9; 0 E8
callers). FUN_4468cc: ax=word[obj
+0x18]. FUN_4468d4 sprite resolve:
word18 & 0x1010 mask set -> ebx=
[obj+0x7e]; clear -> 440db8([obj
+0xa2], word[[obj+0xaa]]); ebx==0 ->
al=0; else 442bc0, reload mask clear
-> 4411c4, ret al (@4468d4-930; 1 E8
@446980). Modelled: timer_clear_4468a8,
flags18_get_4468cc,
sprite_resolve_4468d4.

Tests: assets 467/467 (clear branches,
getter mask, resolve source/reload
steps + al), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: FUN_442bc0/4411c4 bodies,
word18 flag-bit meanings (0x1000/0x10),
4468a8 entry path, [obj+0x60] timer
producers.

## 5g240. Slice 424 results (FUN_442bc0 pixel + FUN_4411c4 release)

FUN_442bc0(surface,rect): validate
441164 fail -> al0; surface 44f258
fail -> optional 440500([+0x28]) al0;
else pixel byte at base + movswl(word0)
+ sar16(dword0)*pitch([+0x10]), then
optional 440500, al=pixel (@442bc0-c18).
FUN_4411c4(node): null ret; [+0x1c]
!=0 -> 443540 release (s363); else
byte+0x18 bit0 -> free [+0x20]; bit1
-> vcall [+0x28] slot8; all paths free
node 44dc8c (@4411c4-206).
Modelled: pixel_index_442bc0,
pixel_read_442bc0, node_release_4411c4.

Tests: assets 468/468 (index formula,
read branches, release matrix incl.
bit priority), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: 4411c4 caller census,
[+0x28] vtable slot8 contract,
442bc0 caller contexts, pitch field
producer ([node+0x10]).

## 5g241. Slice 425 results (4411c4/442bc0 censuses)

FUN_4411c4 (s424 release): 92 E8
sites (byte scan + objdump agree).
FUN_442bc0 (s424 pixel): exactly 1
@0x446912 inside sprite resolve
(s423). Neighbour FUN_4411b0:
[+0x28]!=0 -> 440500 release, x18
sites (@4411b0-bf). Modelled:
release_census_4411c4,
release28_4411b0.

Tests: assets 469/469 (counts, sole
pixel site, release28 steps), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: release caller contexts
sample, [+0x28] vtable slot8 targets,
4411b0 vs 4411c4 selection rationale.

## 5g242. Slice 426 results (4411c4 caller patterns sample)

Sampled contexts: @402d93 release
after 441974, result ignored;
@404798 edx=1 preset (unused by
callee), release then 402da0;
@411152 release then eax=1 +
word[esi+0xa6]=1; @41c4c5
conditional: [ebx+0x14]!=0 ->
release + zero field. Modelled:
release_call_402d93,
release_call_41c4c5,
release_call_411152.

Tests: assets 470/470 (pattern steps,
conditional zero pin), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: remaining ~88 caller
contexts, FUN_441974 contract,
word+0xa6 writer semantics.

## 5g243. Slice 427 results (441974 caller composition + census)

FUN_441974 head already modelled s259
(attach_defaults_441974 etc.); caller
@402d8c passes edx=0 so rect defaults
to the object itself, then s426
release pattern. Census: 13 E8 sites
(402d72/402d8c/402e16/402e33/41113d/
411266/4129b6/4129c2/441966/44196e/
44523c/4481b1/448748), scan+objdump
agree. Modelled: attach_call_402d8c
(composed via s259 helper),
attach_census_441974.

Tests: assets 471/471 (defaults
composition incl. static-rect pin,
census), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: 441974 body beyond s259
head (attach middle/tail modelled
s259-267), caller contexts @41113d+,
ecx arg source at @402d8c.

## 5g244. Slice 428 results (441974 call shapes sample)

@445234: push 1, ebx=[461cbc]
fullscreen (s356), call, ret $0xc —
this VA is also the stored default
fn ptr @445131 (s413 caller head).
@41113d: push 1, ecx=esp+4 out-rect,
ebx=[464340] primary surface, edx=0.
@4129b4: push-1 thunk ret $0xc.
@4481b1: register args from locals
(ecx frame, ebx=edi, esi=[esi+0xac]).
Modelled: attach_call_445234,
attach_call_41113d, attach_thunk_4129b4.

Tests: assets 472/472 (shape dicts),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: remaining caller contexts
(@402e16/@411266/@4129c2/@441966+
@448748), [461cbc] fullscreen surface
producer (s355/356), stack-arg push1
meaning in 441974 signature.

## 5g245. Slice 429 results ([461cbc] fullscreen surface)

Stores x2 only: @4401b9 after 440b24
node build (zero -> error path with
[469018]); @4402ad after 440510 init
+ 440bb0 open (zero -> assert 0x2710).
Refs x43 total: mov loads x30, cmp
fullscreen checks (s356) + others.
Modelled: fullscreen_store_4401b9,
fullscreen_refs_461cbc.

Tests: assets 473/473 (store branches,
census), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: creator function heads
(@4401xx/@4402xx), [469018] iface
role, load-site contexts sample.

## 5g246. Slice 430 results (surface creator head @44014d)

QI slot 0x7c call ([461d20] iid-ish arg,
[469020] iface — R1 s430): hr==0 ->
success:
sar16(stack arg) + movswl(di) pack via
44b0b0, build 440b24, store [461cbc]
(s429); hr!=0 -> vfunc+8 release,
assert 44abe0(msg 0x45cb28, code 2),
ret (@44014d-193). Modelled:
create_surface_44014d,
create_success_args.

Tests: assets 474/474 (success/fail
branches, pack arg signs), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: creator function entry
before @44014d, QI iid argument
identity at [461d20], assert string
@0x45cb28 text, error-path tail.

## 5g247. Slice 431 results (creator entry + assert strings)

Strings (DGROUP file): 0x45cb18
'GetAttachedSurf', 0x45cb28 'SetPal',
0x45cb30 'CreateSurf[1]' (double-null
pad after SetPal). Flow: iface
[469018] vfunc+0x30 QI into [469020];
hr!=0 -> assert GetAttachedSurf ret;
hr==0 -> word[469098]=1, 440510 init,
word[461cc8]!=0 -> skip to success
pack @440194 else QI7c create (s430)
(@4400e4-44014d). Modelled:
assert_strings_45cb18,
creator_flow_4400e4.

Tests: assets 475/475 (string VAs,
flow branches incl. 16-bit gate pin),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: creator entry before
@4400e4, [469020] copy path @44012f
entry conditions, vfunc slot30/7c
interface identities, word[461cc8]
writers.

## 5g248. Slice 432 results (gate word [461cc8] + copy path)

Setter @43ff80 cluster: esi=1;
cl&2 -> word[461cc8]=1; else word=
dx (xor-zeroed, always 0 at site);
cl&1 -> esi=2 (@43ff63-9c). Creator
pre-branch: esi<=1 signed -> copy
[469018]->[469020] + init; >1 ->
slot30 QI path (@4400df-e4, jle).
Census: stores @43ff80/@43ff8b, cmp
@43ffe9/44002e/440143/440bd1/440c72;
[469020] refs x6. Modelled:
gateword_set_43ff80, creator_pre_4400df,
gateword_census_461cc8.

Tests: assets 476/476 (setter matrix,
signed pre-branch pins, census),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: setter function entry
before @43ff63, cl flag meanings,
440510 init tail, cmp sites @440bd1+
contexts.

## 5g249. Slice 433 results (gate-word reader sites)

@43ffe9: word!=0 -> arg 8 else 0x11
(pushed to iface call @440000).
@44002e: word!=0 -> skip block to
44006d; ==0 enter. @440bd1 (440bb0
open): edi==0 -> edi=8 default first;
word!=0 -> exit 440d10; byte[esp+0x74]
&2==0 -> exit; else continue ebx=0x6c.
Twin cmp @440c72 same jne-exit shape.
Modelled: gateword_mode_43ffe9,
gateword_skip_44002e, open_gate_440bd1.

Tests: assets 477/477 (mode values,
skip/enter, open-gate branches +
edi default), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: mode-arg consumer
@440000 call target, open-path tail
@440bea+, @44002e block body.

## 5g250. Slice 434 results (mode consumer + open tail @440bea)

Mode consumer @440000: pushed mode
arg (s433) + ebp via [469090] vfunc
+0x50; hr==0 -> gateword-skip site
@44002e; !=0 -> assert SetCoopLevel
@45cafc ret. Open tail @440bea:
memset44fa50(esp,0,0x40) + slots
[esp]=0x6c/[esp+4]=7/[esp+0x68]=ecx;
byte[esp+0x75]&0x80==0 -> [esp+0x68]
=0x840; vfunc+0x18 on [469090] hr!=0
-> assert CreateSurf @45cb88 exit;
hr==0 -> twin cmp word!=0 exit else
QI7c @440c80 (hr==0 build440b24,
!=0 release+assert SetPal @45cb94,
xor eax jmp 440d83). Modelled:
assert_strings_45cb88,
mode_consumer_440000, open_tail_440bea,
open_qi7c_440c92.

INCIDENT+RECOVERY: tools/test_assets.py
truncated to 0B by a splice-script
ordering bug 2026-12-28 20:03 -03
(open-for-write before reading the
deleted /tmp block; assets.py intact).
Snapper /home snapshots predate the
project (2026-10-11). File rebuilt by
replaying all session-logged edits/
splices from the lead session log,
deduping the triple-inserted s434
test, and re-applying 4 later pin
corrections (unit_charge_clamp rename
41f064->41d064 seq36387, count_sites
97->93 seq49871, ecg cs(11) ret0,
pumpsweep 0x10001 unlink). Verified
478/478 against intact assets.py.

Tests: assets 478/478, engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 44fa50 return-ecx
provenance, post-440b24 build tail
@440cfa+, @44002e block body (s433).

## 5g251. Slice 435 results (open post-build tail @440ccd-440d83)

First build 440b24 result: node==0 ->
release vfunc+8 + ret0; !=0 ->
byte[node+0x18]|=2, [node+0x28]=iface
slot, [esp+0x70]=0 (@440cfa-d0c).
Common exit @440d10: byte74&2 set and
word[esp+0x70]==0 (16-bit) -> return
ebp @440d81 else alloc @440d1f (slot70
init 1 @440bc0). Alloc size = sar32
[dword2]>>16 * sar[dword4]>>16 * edi,
shr3 logical, call 44dc6c(1,size);
fail -> assert 2710 ret0; ok -> build2
size (sar[dword2]*edi)>>3; node2==0 ->
ret0 @440d83 else byte2|1 return node.
Modelled: open_build2_440ccd,
open_exit_decide_440d10, open_alloc_440d1f,
open_build2_result_440d77.

Tests: assets 479/479 (build branches,
exit-gate word16 pin, alloc sizes incl.
negative-sar logical-shift pin), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 440b24 build internals
(s117 node builder body), assert2710
site arg shape (2 pushes @440d42-4e),
edi provenance in open frame.

## 5g252. Slice 436 results (gate block + creator struct init)

@440038 block (word==0 entry): push $8
+ edi + arg via [469090] vfunc+0x54;
hr==0 -> continue @44006d; !=0 ->
assert SetDispMode @45cb0c ret.
Struct init @44006d: 44fa50 memset
0x469024 0x6c; stores 469024=0x6c,
469028=1, 46908c=0x200; esi>1 signed
-> 469028=0x21, 46908c=0x218,
469038=esi-1. Apply @4400c0: struct
via [469090] vfunc+0x18, hr!=0 ->
error @440238; ==0 -> s432 pre-branch
@4400df. Modelled: gateblock54_440038,
creator_struct_init_44006d,
creator_vfunc18_4400c0.

Tests: assets 480/480 (vfunc54 branches,
struct stores incl. signed-esi pins,
vfunc18 branches), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: error path @440238 body,
struct field meanings @469024 block,
vfunc54 arg semantics (edi/stack arg).

## 5g253. Slice 437 results (creator error retry @440238)

Retry restores BASE struct stores
469024=0x6c/469028=1/46908c=0x200
(extended values discarded) and
re-calls [469090] vfunc+0x18; hr==0
-> 440510 init (ebx=0x8002) + 440bb0
open, store [461cbc] (s429 twin);
node==0 -> assert 0x2710, !=0 ->
finish @44022a (440444, xor eax ret);
hr!=0 -> assert CreateSurf[1]
@45cb30 ret (@440238-4402ba window).
Modelled: error_retry_440238,
error_finish_4402ad.

Tests: assets 481/481 (base stores,
retry branches, finish jump), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 440444 finish body, second
build tail @4401d9-440237, 440510 init
tail semantics beyond call site.

## 5g254. Slice 438 results (creator second-build tail)

First build 440b24 result @4401be:
node==0 -> release [469018] vfunc+8
+ call 44ad44 ret; !=0 -> mark1
@4401d9: [node+0x28]=[469020],
byte[node+0x18]|=2, second 440b24(esp)
-> [461cc0]; node2==0 -> same release
+44ad44 ret @4401ff; !=0 -> mark2
@440218: byte|=2, [node2+0x28]=
[469018] (DIFFERENT global than mark1),
call 440444, xor eax ret.
Modelled: create_build1_result_4401be,
create_mark1_4401d9, create_build2_result_4401ff,
create_mark2_440218.

Tests: assets 482/482 (both build
branches, mark bytes/stores/steps),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: 440444 finish body, 44ad44
error-exit semantics, esp struct args
to second 440b24 call.

## 5g255. Slice 439 results (finish @440444 + census)

Branchless finish: 0x64 stack struct
memset via 44fa50, dword[0]=0x64;
two vfunc+0x14 calls with flag
0x1000400: first via [461cbc]+0x28
iface (mark1 store), second via
[469018] direct; result discarded by
callers (xor eax). Census: 4 E8 sites
@40210b/@402cd5/@4382a1/@44022a
(scan len + objdump agree).
Modelled: finish_calls_440444,
finish_census_440444. (Adjacent
FUN_4404a4 lookup already s261.)

Tests: assets 483/483 (struct/flag
pins, census), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: vfunc+0x14 callee
semantics, other caller contexts
@40210b/@402cd5/@4382a1, struct
field +0x50 zero store purpose.

## 5g256. Slice 440 results (node builder @440b24)

esi = ebx==0 ? 8 : ebx; alloc 0x30 via
44dc6c(1,0x30), fail -> assert 0x2710
ret0. Ok: [node+0x20]=ecx; size =
sar[dword2]*sar[dword4]*esi wrap >>3
logical -> [node+8]; [node+0xc]=esi;
[node+0x14]=0; copy 44b0c8(node,src);
[node+0x1c]=0, word[node+0x18]=0,
[node+0x2c]=0x50414d42 BMAP,
[node+0x10]=edx; ret node.
Modelled: nodebuild_size_440b24,
nodebuild_440b24.

Tests: assets 484/484 (esi default 8,
sizes incl. negative-sar logical pin,
fields dict, alloc fail), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 44b0c8 copy fields detail
(s220 snapshot copy8 noted), src struct
layout at [edi+2]/[edi+4] producers.

## 5g257. Slice 441 results ([4620dc] getter @44ad44)

PROVENANCE CORRECTION: FUN_44ad44 is
not an error exit (older docstrings at
assets.py ~6162/6174/6459 mislabel it):
it is `mov [0x4620dc],%eax; ret`
(@44ad44-49), a plain global getter
with 94 E8 callers (scan+objdump agree,
first @401f71 last @4538d4). Callers
that 'fail' via it (creator builds
s438, attach validate s259) simply ret
with eax=[4620dc]. Sibling @44ad4c:
full-dword cmp [4620dc]==0 -> ret
0x4620e6 else ret 0x4719e0.
Modelled: global4620dc_get_44ad44,
global_select_44ad4c, global4620dc_census.

Tests: assets 485/485 (getter mask,
select full-dword pins, census), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: [4620dc] writers, 0x4719e0/
0x4620e6 object identities, old
docstring mislabels (behavior correct,
wording debt only), @44ad64 walk fn.

## 5g258. Slice 442 results ([4620dc] writers census)

9 refs total: stores @44ac46/@44aca1
(ebp stack arg during 4621a0 list walk),
@44ad1a (restore: load @44ad14 then
store back after string loop), @44ad33
(pair-clear fn @44ad2d: zeroes 4620dc
+ 4620e0, edx preserved). Loads
@44abec/@44ac6d/@44ad14 + getter/select
(s441). Objects: 0x4719e0 x3 imm refs
(@44acdb/@44acee edi + select ret),
0x4620e6 x1 (select ret only).
Modelled: global4620dc_clear_44ad2d,
global4620dc_census_full.

Tests: assets 486/486 (clear stores,
census lists/counts), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 44ab90-area handler fn
identity (assert infra?), 4621a0 list
structure, 4719e0 object contents.

## 5g259. Slice 443 results (registry insert @44ab90)

Insert fn: alloc 16B via 44dc6c(1,0x10),
fail -> ret 0. Else walk head 0x4621a0
via +0xc links from [4621ac] counting
ebx (1-based), append at tail (or
head+0xc if empty); node [0]=pos,
[4]=edx arg, [8]=eax arg; ret pos.
Census: 27 E8 sites (scan+objdump),
first @4036ab last @45402b.
Modelled: registry_insert_44ab90,
registry_census_44ab90.

Tests: assets 487/487 (alloc fail,
positions 1 and 5, node fields,
census), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: node consumers per caller
(veh pre_call sites s32x), 4621a0 head
other fields (+0/+4/+8), assert fn
44abe0 body beyond s441/s442 stores.

## 5g260. Slice 444 results (registry lookup @44ad64)

Walk: key = arg eax, or saved
[4620e0] when arg==0 and saved!=0
(else 0). Walk starts AT head
0x4621a0 comparing its dword0 (head
itself can match), follows +0xc;
hit -> [node+4], miss -> 0x45d09c;
saved restored at out. Siblings:
word swap get/set pair on [4620e4]
@44ada4/@44adb8. Head refs x3 imm
(@44abb6/@44ac35/@44ad7b) + [4621ac]
load x1 (@44abb0).
Modelled: registry_lookup_44ad64,
global4620e4_set_44ada4,
global4620e4_get_44adb8,
registry_head_refs_4621a0.

Tests: assets 488/488 (key fallback,
head-match quirk, miss sentinel,
word pair, head census), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: lookup callers census,
head dword0/dword4 initial values,
44ad64 loop je-back compiler shape,
word-pair upper-eax semantics.

## 5g261. Slice 445 results (select caller + dead helpers)

Select 44ad4c has exactly 1 E8 caller
@40f456: edx arg (stack) tested;
nonzero -> use-arg path @40f45f;
zero -> select default object into
ecx (@40f456-5d). Lookup 44ad64 +
word pair 44ada4/44adb8 (s444): ZERO
E8 callers, zero imm refs, zero ptr
dwords in whole image — unreachable
compiled helpers (contrast getter
44ad44 x94 direct calls s441).
Modelled: select_default_40f456,
dead_helpers_census_44ad64.

Tests: assets 489/489 (default branches,
dead census zeros + select 1), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: computed-address reachability
theory for dead helpers, @40f45f arg-path
body, caller fn identity @40f440.

## 5g262. Slice 446 results (arg-path + converge tail)

Arg path @40f45f: store lea(arg area)
into stack slot +0x100, call 44de08(esp),
then clear slot+0x100=0; both branches
converge @40f484: call 450430, format
call 451bc9 with fmt "\n\n%s.\n"
@45c260 + ecx object, eax=$46244a call
451beb, call 443a7c, eax=1 call 43fa6b,
ret (@40f484-4b9). Callee identities
VA-only (unmodelled fns).
Modelled: argpath_copy_40f45f,
converge_tail_40f484.

Tests: assets 490/490 (slot final 0,
tail steps + fmt VA), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: callees 44de08/450430/
451bc9/451beb/443a7c/43fa6b identities
(stderr print family suspected), host
fn identity @40f440, next fn @40f4bc
accumulator body.

## 5g263. Slice 447 results (accumulator @40f4bc)

Flag/value accumulator ret $4: flag!=0
-> value-=delta, signed ecx<value keeps
flag else flag=0; flag==0 -> value+=
delta, signed value<stack_high keeps 0
else flag=1. 32-bit wrap throughout;
both compares SIGNED jl (Intel-confirmed
@40f4ca-cc/@40f4e0-e2).
Modelled: accumulate_40f4bc.

Tests: assets 491/491 (both arms,
boundary equalities, signed-edge pins
value=-1 in both arms), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: caller census/context for
40f4bc, next fn @40f4f0 point-compare
body, flag/value struct producers.

## 5g264. Slice 448 results (direction classifier @40f4f0)

Equal words -> 8. Else X=sx(A0)-sx(B0),
Y=sx(A1)-sx(B1), signed stage chain on
2X/2Y returns codes 4,5,6,7,0,1,2,3 in
order (@40f537-40f5b8, Intel-verified:
each stage = two jl/jg/jle/jge tests
against negated doubles). Sibling
variant @40f5bc (x4 slopes) next.
Modelled: direction_code_40f4f0.

Tests: assets 492/492 (all 9 codes
pinned: 8 equal, 6 east-ish, 0, 4, 3,
2, 1, 7, 5 + boundary 6/0 variants),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: caller census/contexts,
code-to-direction-name mapping,
sibling @40f5bc variant body.

## 5g265. Slice 449 results (slope-4 classifier @40f5bc)

Sibling of s448 with factor 4 (Y<<2)
and negated single terms: stage
conditions use -X/-4Y mixes; codes
4,5,6,7,0,1,2,3,8-equal same order
(@40f5bc-40f66f Intel-verified).
Adjacent rotate helpers @40f670
(inc &7) / @40f678 (add7 &7) modelled.
One hand pin corrected locally before
audit ((-10,-10)->3 not 1; code1
witness X=-10,Y=5).
Modelled: direction_code_slope4_40f5bc,
direction_rot_inc_40f670,
direction_rot_dec_40f678.

Tests: assets 493/493 (all codes +
factor-discriminating pins vs s448,
rotate edges), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: caller census for both
classifiers, code-name mapping,
@40f680 next fn (point copy?) body.

## 5g266. Slice 450 results (point-copy + censuses)

Copy @40f680: [dst]=edx dword, then
word[dst+4]=word[src], word[dst+6]=
word[src+2] (@40f680-95). Census:
copy x17 (first @403991 last @43f933),
slope2 classifier x11 (@40e704..
@4329da), slope4 classifier x1
(@4199a0 sole), rotates x1 each
(@432a2a inc / @432a00 dec, same fn).
Modelled: point_copy_store_40f680,
pointcopy_census_40f680,
classifier_census_40f4f0,
classifier_census_40f5bc.

Tests: assets 494/494 (store masks,
census dicts), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: sole slope4 caller
context @4199a0, rotate caller fn
@432a00 body, copy caller patterns.

## 5g267. Slice 451 results (slope4 caller + mask builder)

Sole slope4 caller fn @419974: two
4466cc rect fills (subobj [esi+0xde]
+4-field and [esi+4]), call 40f5bc;
code&0xff vs dword[edx+0xfa]: equal or
code==8 -> exit @4199f5 no store; else
store code (then word[+0x12]<<3 sprite
work, unmodelled tail). Mask builder
@4329e5: bl=1<<slope2code; loop1
(edi=sar arg) dec-rotates accumulating
bits, loop2 RESTARTS from saved orig
code inc-rotating (edi2=sar(arg-1)).
Modelled: slope4_caller_store_4199a0,
direction_mask_build_4329e5.

Tests: assets 495/495 (store/exit
decisions, mask pins incl. restart
semantics + wrap), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 4466cc fill semantics in
this caller, post-store sprite tail
@4199c3+, mask-builder host fn head
before @4329da, [esp+4] arg identity.

## 5g268. Slice 452 results (mask consumers @432a40/@432aa0)

Consumer @432a40: mask pushed (+0) to
416734 kind call (ebp/ecx arg), then
432810 lookup on saved+4: zero -> ret0
epilogue; 432408 ax WORD==0 -> 432398
join; else timer 443c5c(0x80, cb
0x432454) stored [obj+0x30]. Variant
@432aa0: push ff/0 + 40fc78 head, same
432810/432408 tail WITHOUT zero-exit.
Modelled: mask_consumer_432a40,
mask_variant_decide_432aa0.

Tests: assets 496/496 (ret0/join/timer
branches, 16-bit ax pins incl. 0x10000),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: 432810/432408/432398 fn
bodies, timer cb @432454 body, variant
epilogue after 432ae4, saved+4 field
identity at consumer entry.

## 5g269. Slice 453 results (timer callback @432454)

Self-rescheduling callback: ecx=eax
obj, call 432408; ax WORD==0 -> join
432398 ret; else re-register
443c5c(0x80, $432454 self, ecx) and
store [ecx+0x30]=result (@432454-85).
Registered by s452 consumers with
delay 0x80.
Modelled: timer_cb_432454.

Tests: assets 497/497 (join/reschedule
branches, 16-bit ax pin 0x10000),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: 432398/432408 bodies,
443c5c registration semantics beyond
wrapper model, next fn @432488
(432810 caller with +0x38/+0x3c stores).

## 5g270. Slice 454 results (spawn-link @432488)

Gate chain: 410f84 result edi==0 ->
ret0; 403a1c ax==0 -> ret@432525;
saved ebx word==0 -> early ret1;
else 40fc78 + 432810 node, stores
[node+0x38]=edi, [node+0x3c]=point
word0, [node+0x3e]=word1, then
432408 ax word gate join/timer80
(s452/s453 pattern), ret1.
Modelled: spawn_link_432488.

Tests: assets 498/498 (all four gates,
spawned fields, 16-bit ax pin), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 410f84/403a1c/40fc78/
432810 bodies, caller census for
432488, next fn @43252c body.

## 5g271. Slice 455 results (spawn attempt @43252c)

Point = pack(zword[obj+0]+sx(si),
sx(bx)+zword[obj+2], slot8=1);
4065f8 ax==0 -> ret; 404d38 flag&1
-> ret0; 40511c transform; spawn via
432488 iff flag&0x40, si WORD!=0 and
di WORD!=0 (both 66-prefix tests —
R1 s455 corrected from si-FULL),
40fbc0 ax!=0; then
[obj+0x34]+0x24==0 -> ret0 else
second 40fbc0: ax==0 ret, else ret
[esp+8]=1 (@43252c-4325e8).
Modelled: spawn_attempt_43252c.

Tests: assets 499/499 (sums incl.
zero-ext vs sign-ext mix, gate order,
si/di word pins, exits), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 4065f8/40511c bodies,
40fbc0 query semantics here (s202
unit_query), caller census @43252c,
next fn @4325ec (4664fc walk).

## 5g272. Slice 456 results (walk-append @4325ec)

Walk [0x4664fc] chain: node datum
[edx]=[eax], key dword [[edx+8]+0]
vs arg ecx full cmp; hit -> append
value via 44e2d8 into head at
datum+0x48, ret append result;
empty/miss -> ret0 (@4325ec-43261d).
Modelled: registry_append_find_4325ec.

Tests: assets 500/500 (empty, hit
index1, miss, append-fail ret0),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: [4664fc] chain producers,
datum+8/+0x48 field identities,
caller census @4325ec, next fn
@432620 body.

## 5g273. Slice 457 results (grid-bit fn @432620 tail)

Point pack sums (zero-ext words), grid
idx=gw*py+px wrap, byte_off=trunc(idx/8)
SIGNED bias, rem=idiv8 -> mask table
[4613d0+rem*4]; bit already set ->
exit @432766 NO decrement, else set
byte. Counter [obj+34]+24 rem7==0 ->
41d71c. Tail: edx_sel (f_c0 & state!=1)
| ebx_fin (f_c!=0 & 40be48ax0 & flag&4)
-> copy+find+chain-check -> append via
44e2d8 or dec counter @432760.
Modelled: grid_index_432640,
grid_bit_set_432680, f34_gate_432699,
tail_decide_4326be.

Tests: assets 501/501 (index incl.
negative-signed trunc pin, bit set/
already, rem7 signs, tail branches),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: mask table @4613d0 contents,
41d71c/434a18 bodies, host fn head
before @432620, [esp+8]=1 slot role.

## 5g274. Slice 458 results (mask table @4613d0)

Table dwords rem0..7 = 1,2,4,8,16,32,
64,128 (file bytes @4613d0); rem -1/-2
read zero dwords @4613cc/c8; rem -3..-7
read preceding string-tail dwords
(byte-exact 15-window embedded). Sole
code ref @432680 (s457 grid fn).
Modelled: mask_table_4613d0,
mask_table_refs_4613d0.

Tests: assets 502/502 (rem 0/3/7,
negative window pins, range None,
sole-ref census), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: preceding string identity
at ~4613b4, negative-rem reachability
in practice (huge gw*py wrap only).

## 5g275. Slice 459 results (node creator @432810)

Alloc 0x5e fail -> assert 2710 ret0;
append 44e2d8 into pool head 4664f4
(result IGNORED); point words copied;
stack2!=0 -> link+refcount inc,
else self-link + 41d1a8 stores
[+0x10]/[+0x24]; zero fields 28/30/38,
args to +c/+4/+8, byte stack3->+0x5c,
head48 init flags4; grid alloc
trunc8(gw*gh+7) -> [+0x40]; 41d704 ax
gate -> 4229a0 store [+0x20]; ret
node ret $8 (@432810-43291c).
Modelled: node_create_432810,
node_grid_alloc_4328c3, node_link2_4328fb.

Tests: assets 503/503 (alloc fail,
both link modes, field dict, grid
sizes, link2 gate), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 41d1a8/41d704/4229a0
bodies, pool head 4664f4 consumers,
stack-arg identities [esp+14/+18].

## 5g276. Slice 460 results (field getters + gate @41d1a8)

41d1a8: dword getter [eax+0x36] ret.
41d1ac: word getter ax [eax+0x3e] ret.
Gate @41d1b4: [obj+0x24]+0x2f byte&4
-> ret0; kind_b 41cc90 ax==0x19 -> ret0;
else signed setle (zword[obj+0x48] <=
[obj+0x32]) -> ret 0/1 (@41d1a8-41d1e5).
Modelled: field36_get_41d1a8,
field3e_get_41d1ac, gate41d1b4.

Tests: assets 504/504 (getter masks,
all three gate branches, signed setle
edge), engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
UNVERIFIED: next fn @41d1e8 walk body,
getter caller censuses, +0x36/+0x48
field producers.

## 5g277. Slice 461 results (walk-mark @41d1e8)

Walk [0x46555c] chain: per node
edx=[eax], ebx=zword[[edx+0x24]+0x22]
vs key ecx FULL cmp; hit ->
word[edx+0x3e]=1 and CONTINUE walk
(all hits marked, not first-only);
end/empty -> ret0 always
(@41d1e8-41d219). Head refs x13.
Modelled: walk_mark_41d1e8.

Tests: assets 505/505 (multi-hit
indices, empty chain, key>word miss),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: [46555c] chain producers,
+0x3e word consumers, caller census
@41d1e8, next fn @41d21c body.

## 5g278. Slice 462 results (charge dispatch @41d236 cases 0-3)

JT @41d21c entries [41d258,41d258,
41d274,41d27d,41d2db,41d285] (image
bytes). Dispatch: word[3e]!=0 exit
41d397; edx-1 unsigned >5 clamp;
else case. Case0/1 mul-add46 (low16
prod + w46, dword32=zword), case2
word4a+=ax wrap, case3 dword36+=eax.
Clamp @41d360: [36] signed-min vs
[3a], [48]/[4a] unsigned word mins,
[3e]=1. Cases 4/5 (rng/mark) next.
Modelled: charge_table_41d21c,
charge_dispatch_41d236,
charge_op_mul46_41d258,
charge_op_add4a_41d274,
charge_op_add36_41d27d, charge_clamp_41d360.

Tests: assets 506/506 (table bytes,
dispatch bounds incl. edx0 wrap,
case ops incl. mul wrap, clamp signed/
unsigned pins), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: cases 4/5 bodies next
slice, caller census @41d236, table
@4600a4 (case4 rng table) contents.

## 5g279. Slice 463 results (charge cases 4/5 @41d285/@41d2db)

Case5: word44 unsigned in [7,12] ->
walk-mark (s461 shape, key=zword
[sub+22]) + word44++; else exit360.
Case4: 0<val<15 signed -> edi=val;
else rng 43fa07 rem7 -> table4600a4
[5,9,6,3,10,12,13] (neg rem zeros);
edi==0 or >=15 -> 3; walk-mark;
word44=di. Converge: word[465772
+2*zword[sub+22]] = word44.
Modelled: charge_table_4600a4,
charge_case4_edi_41d2db,
charge_case5_gate_41d285,
charge_converge_41d34b.

Tests: assets 507/507 (table window,
case4 arg/rng/clamp pins, case5
unsigned bounds, converge store),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: 43fa07 rng semantics
(s105 seam), table @465772 writers/
readers, case4/5 caller contexts.

## 5g280. Slice 464 results (RNG @43fa07 + count table)

LCG: state = state*0x41c64e6d+0x3039
wrap, ret (state>>16)&0x7fff; state ptr
via 43f9fd = call [4626b4] + 0xc;
null -> ret0. Seed store sibling
@43fa2b (ptr-gated). Count table
@465772: 15 code refs (charge converge
@41d358 among them, list in helper).
Modelled: rng_step_43fa07,
rng_seed_store_43fa2b,
count_table_refs_465772.

Tests: assets 508/508 (LCG pins
state1->16838, seed branches, census
list), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: [4626b4] callback identity
(TLS/thread?), seed initial value
writers, count-table element reads in
41bdxx cluster bodies.

## 5g281. Slice 465 results (RNG callback/seed @4626b4)

State getter 43f9fd: call [4626b4],
eax+=0xc unconditional. Census: 46
refs = 45 indirect calls + 1 imm store
@457b47 -> 0x4578d0 (R1 corrected; reg
stores 0);
initial dword in image 0x452a56 (CRT
thread-data getter, adjacent slots
452a5b/452a5c). Seed sole caller
@40106b startup: 43f9ce(arg0) return
seeded via 43fa2b (@40105f-6b).
Modelled: rng_state_ptr_43f9fd,
seed_init_401066, callback_census_4626b4.

Tests: assets 509/509 (ptr offset incl.
zero case, seed steps, census), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: CRT callback @452a56 body,
43f9ce helpers 452891/4528f6 identities,
seed value semantics (time-based?).

## 5g282. Slice 466 results (CRT callbacks @452a56/@4578d0)

Initial cb @452a56: ret [4726e4] global.
Runtime cb @4578d0 (slot rewritten s465):
45b454([4626b0]) nonzero -> it, else
45963c fallback. Slot dwords image:
4626b0=ffffffff, b4=452a56, b8=bc=
452a5b (ret stub), c0=452a5c.
Modelled: crt_initial_cb_452a56,
crt_runtime_cb_4578d0, callback_slots_4626b4.

Tests: assets 510/510 (both cb bodies,
slot dict), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: 45b454/45963c bodies,
[4726e4] writers, adjacent stub slots
b8/bc/c0 consumers.

## 5g283. Slice 467 results (TlsGetValue thunk @45b454)

45b454 = jmp [473554] thunk; PE imports
map slot to KERNEL32 TlsGetValue
(objdump -x: RVA 73554 hint 002c).
Fallback @45963c: init 45797b
([4626b0]==-1 -> 0) gate, TlsGetValue
hit -> value, empty -> 45a0cb alloc
then ret ebx STILL 0 (binary quirk
preserved). Runtime cb s466 arg =
[4626b0] initial 0xffffffff.
Modelled: iat_slot_45b454,
tls_fallback_45963c.

Tests: assets 511/511 (import identity,
fallback 3 branches), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 45797b/4578f0 thread-init
bodies, [4626b0] TlsAlloc writers,
45a0cb alloc internals (TLS set for
next call presumably).

## 5g284. Slice 468 results (thread-init @45797b/@4578f0/@45792f)

Init check: slot==-1 ret0; block null
ret0; 459673!=0 -> TlsSetValue ret1;
else 4543e4 then xor ret0 (quirk).
Block get: arg0 -> 459747 alloc (+byte
[+0x52]=1), [blk+0xc]=1, [+0xda]=
GetCurrentThreadId (thunk 45b46c
[4734f0]). TlsAlloc init @45792f:
store slot, word[46283d]&0x8000 loop
while slot!=-1 and <=2 re-alloc.
Modelled: thread_init_check_45797b,
thread_block_4578f0, tls_alloc_init_45792f.

Tests: assets 512/512 (all branches,
alloc52 flag, loop exit slots), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 459747/459673/4543e4 bodies,
[4629d4] source, [46283d] flag writers,
CRT init caller of 45792f.

## 5g285. Slice 469 results (join @432398 + gate @432408)

Field getter 41d704: ax=word[[eax+24]+40],
upper bits of [24] dword preserved (callers
mask ffff). Join @432398: call 41d704
([8] via +20), 422c24 (discarded), [+30]
timer 443d84 clear, [[8]+50]=0; destroy
(pool 4664f4, head +48, frees +40/node)
unless self-linked [34]==node and
[field34+2c]!=0. Gate @432408: parent
[[34]+24] signed <=0 ret0; [+38]!=0 spawn
432488 ax-word0 -> ret spawn eax as-is;
else counter [28]++ (edx movsx old ax),
4327b8 zero->ret0 else ret1. Helper
4327b8: [+44]=0; dx WORD==0 -> 432620
grid-bit ret1 [+44]=1; else 44add0 +
4524b0(432770) ret [+44].
Modelled: field40_get_41d704,
join_detach_432398, gate_decide_432408,
join_helper_4327b8, join_gate_census_432398
(432398 x6, 432408 x6, 4327b8 x1 @432439,
41d704 x3, 422c24 x9).

Tests: assets 513/513 (upper-bit getter,
destroy/keep, signed parent, word-tests on
spawn ax and dx, counter sx/inc, census),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: 422c24 body semantics at this
site, 4524b0/44add0 bodies, 443d84 timer
cancel body, 44e804/44e670 pool ops.

## 5g286. Slice 470 results (thread list @459673/@4596d4/@459747)

Alloc-many 459747: size=eax*edx wrap,
4563a4 alloc, nonzero -> 44fa50 zero-fill
(edx=0). Register 459673: lock [4626e0],
alloc 1x16; fail -> ret0; 45a95a(blk)!=0
-> free node ret0; else node[8]=blk,
node[4]=key eax, node[c]=byte[blk+52],
push-front [472a68], ret1; unlock
[4626e4] all paths. Unregister 4596d4
(sole caller @4579ef): lock, walk
[472a68] by [node+4]==key; [+0xc]!=0 ->
free [node+8]; unlink via slot ptr,
free node; ret = unlock result (both
found/not-found paths).
Modelled: alloc_mul_459747,
thread_register_459673,
thread_unregister_4596d4,
thread_callees_census_459673 (459673 x2,
4596d4 x1, 459747 x2). Re-verified:
443d84 model + 103-site census (s367/368)
still exact vs fresh scan, no change.

Tests: assets 514/514 (wrap size, alloc
fail/exists/register stores, unregister
steps, census), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: 4563a4/44fa50 bodies,
45a95a lookup semantics, [4626e0]/[4626e4]
lock callback identities, [472a68] list
other readers, [4629d4] source.

## 5g287. Slice 471 results (transition apply @422c24)

Gate word [463602]==0 -> ret key1 eax.
Chain head [465d60]: word[head]==0 -> ret
head ptr. Walk 0xe-stride nodes: zx
word[node]==key1 (full-dword cmp) and
[node+0xa]!=0 -> call 4509c0 (key2==-1)
or 450b40 (eax=[+a], edx=key2); advance
while word[+0xe]!=0 else ret node+0xe
addr. Lookup stub 45a95a: call [462a10]
passthrough. Size global [4629d4]: image
0xe2 (=thread block alloc size), 7 refs
(6 loads, store @45913f).
Modelled: transition_apply_422c24,
lookup_cb_45a95a, size_global_census_4629d4.

Tests: assets 515/515 (gate off, empty
head, both found calls, field-a-zero
advance, zx-vs-dword key, exhausted
addrs, census), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: 4509c0/450b40 bodies, chain
writers for [465d60], [462a10] callback
identity, [4629d4] store @45913f context,
45a961 head-swap primitive.

## 5g288. Slice 472 results (slot release @4509c0/@450b40)

Release-all 4509c0: gate word [462414]==0
or eax==0 -> ret; else 8 slots [eax+0x20)
step 4, nonzero -> vt+0x48 call then
vt+0x34 call0. Release-one 450b40: same
gates + signed index 0..7 (jl/jge), slot
[eax+4*idx]==0 -> ret, else same pair.
Head-swap 45a961 (0 E8 callers): each
nonnull ptr (eax/edx/ebx) swaps first
dword with [462a08]/[462a0c]/[462a10];
ret = at_ebx / at_edx / ptr_eax priority.
Size-add 459133 (0 E8 callers, closes
s471 store context): [4629d4]+=arg, ret new.
Modelled: release_all_4509c0,
release_slot_450b40, head_swap_45a961,
size_global_add_459133. Census: 4509c0
x2 (@42293c, @422c64), 450b40 x1 (@422c59).

Tests: assets 516/516 (gate/null/index
bounds incl signed, offsets, swap ret
priority, add wrap), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: vt+48/vt+34 call semantics
(pair order side effects), [462414] gate
writers, 45a961/459133 pointer-entry
callers, [462a08..10] list readers.

## 5g289. Slice 473 results (gate/head/lock slot censuses)

Device gate [462414]: image 0, 21 refs =
stores @450292 (reg word) + @45041d (imm
word 1) + 19 cmpw readers (release gates
s472 among them). Head cb slots image:
[462a08]=45ae9a, [462a0c]=45af6e,
[462a10]=45a949; stubs @45a94c/53/5a
call slot+ret; slot10 initial target is
zero stub @45a949 (xor eax,eax; ret) —
explains register check initially 0.
Lock slots [4626e0]/[4626e4]: image both
452a5b (ret stub); single init stores
[4626e0]=eax (caller cb) @457ade and
[4626e4]=0x45783d imm @457af7 (unlock
entry: ctx 472a44 jmp 4578ab); calls in
register/unregister (s470).
Modelled: device_gate_census_462414,
head_cb_stubs_45a94c, lock_slot_init_457ade,
lock_cb_census_4626e0.

Tests: assets 517/517 (census dicts, stub
entries, init imm store), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: lock body @457849 decision
details (tid cmp, count [ctx+4]), ctx
structs 472a44/472a54 fields, head-slot
initial targets 45ae9a/45af6e bodies,
writer @450292 context (device init?).

## 5g290. Slice 474 results (lock body @457849 + unlock @4578ab)

Lock: tid=GetCurrentThreadId (45b46c).
owner[+8]==tid -> inc count[+c] ret
(recursive, checked FIRST). locked[+4]
!=0 -> wait existing handle (45b460),
owner=tid, inc. locked==0 -> lock global
472a34 recursively, create handle
(45b466) if still 0, [+4]=1 [+0]=handle,
unlock global, then wait path. Entries
set ctx eax=472a44 (45783d jmp tail) /
472a54 (457844 fallthrough). Unlock tail:
count==0 (unsigned jbe) ret; else dec,
!=0 ret; ==0 clear owner[+8], release
handle via 45b45a.
Modelled: lock_decide_457849,
unlock_decide_4578ab.

Tests: assets 518/518 (recursive priority
over locked==0, wait, create, wrap count;
unlock zero/dec/release), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 45b466/45b460/45b45a import
identities (thunks 4734b4/473564/473530),
ctx struct fields beyond +0/+4/+8/+c,
head-slot targets 45ae9a/45af6e bodies
(CRT thread-data inits), wait-path when
create raced (second 457886 check).

## 5g291. Slice 475 results (lock imports + head targets)

Lock thunks resolve via objdump -x:
45b466->[4734b4] CreateMutexA (0,0,0),
45b460->[473564] WaitForSingleObject
(handle,-1 infinite), 45b45a->[473530]
ReleaseMutex. Census create x2
(@457878/@457afd), wait x2, release x1.
Head target 45af6e: call [4626f8],
457577; [4726e0]==0 -> 4579c8(1); then
45b400(0). Head target 45ae9a: [4626b0]
!=-1 -> main @45aec5; ==-1 -> 45792f
tls-init, fail -> ret -1 via epilogue
@45af66, ok -> 457a3f then main.
Modelled: lock_imports_45b466,
head_target_45af6e_decide,
head_target_45ae9a_decide.

Tests: assets 519/519 (import map+sites,
init-skip branch, alloc-fail -1, main
paths), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: 45ae9a main body (template
copy 45dd94, 458e0a call), 457577 fn,
[4626f8] callback identity, 45b400 thunk
import, [462414] writer @450292 aligned
context, stub08 @45a94c pointer callers.

## 5g292. Slice 476 results (node link @4229a0 + lookup @422a54)

Wrapper 4229a0: gate [463602]==0 ret0;
else 40514c(point) then 422a54(node,edx=
40514c-ret). Lookup 422a54: gate word
test -> ret0; chain [465d60] empty ->
ret edi=0; walk: zx word==key full-dword
and [+a]!=0; match eax = 4229d0-result
(arg2!=0 and byte2&2, via 40508c) else 0;
sum=[+4]+eax signed: byte2&4==0 and sum
<=-10000 -> 450a84, ret<0x5dc unsigned
-> ret0; else byte&4 ? 4507b0 : 450834,
then 450b28 -> edi; arg2!=0 and byte&2
-> 422cd4; ret edi.
Modelled: node_link_4229a0,
transition_lookup_422a54,
link_census_4229a0 (4229a0 x3, 422a54 x7).

Tests: assets 520/520 (gate paths, match
chain variants, low-sum 450a84 gate both
sides, cd4 tail, census), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 40514c body (18 callers,
pixel/grid variant), 4229d0/422cd4
bodies, 450a84/4507b0/450834/450b28
bodies, sum boundary -10001 vs -10000
pin (jg at -10000 falls through, modelled).

## 5g293. Slice 477 results (grid->pixel @40514c)

40514c: out_x = (src_w0<<4)+8-word[4635e8],
out_y = (src_w1<<3)+4-word[4635ea], all
WORD stores (garbage upper register bits
mid-computation discarded by word stores;
bx reused for offset after src loads).
40508c (s241) is the unscaled +offset
sibling; 40514c adds tile scale 16/8 and
cell-center +8/+4. ret eax=dst ptr.
Modelled: grid_to_pixel_40514c,
gridpx_census_40514c (18 E8 sites incl
4229bb node-link call).

Tests: assets 521/521 (scale, offsets,
word wrap both axes, >16-bit inputs
masked, census), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: [4635e8]/[4635ea] offset
writers (camera scroll fn family),
40519c inverse body tail (pixel->grid
division sequence), 4050b8 sibling
already modelled s241 context check.

## 5g294. Slice 478 results (midpoint score @4229d0)

405078: ebx=eax, edx=464334, call 44ae08,
ret eax=dst. 4229d0: 405078(local); word0
+= trunc2(sar16 [469012]), word1 += trunc2
(sar16 [469014]) (sar31-bias trunc-half);
44aefc(local,src) dist signed: <=300 ret0,
<=700 ret (300-d)<<3, else ret -10000.
Modelled: copy_stub_405078,
midpoint_score_4229d0, midpoint_census_4229d0
(4229d0 x3, 405078 x3, 44aefc x7).

Tests: assets 522/522 (trunc halves incl
negative, band boundaries 300/301/700/701,
signed-negative dist, census), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 44ae08 copy semantics (fills
local from 464334?), [469012]/[469014]
packed-dword writers, 44aefc distance
metric body, 422cd4 tail fn.

## 5g295. Slice 479 results (transition insert @422cd4)

Insert: walk [465d84] cells, both keys
match -> ret cell; miss -> alloc 0x14
from pool [465d7c] (44e3b0), fail ret0;
store key1/key2/field4 (+0/+4/+8), copy
point ecx->node+0xc via 40f7d0, tag
[+0x10]=0x7370746c 'lpts'. Memcpy4
44ae08: ecx forced 4 (1 dword movs),
ret dst — 42 callers. Field20 450b28:
null eax or gate [462414]==0 -> ret0
else [eax+0x20].
Modelled: transition_insert_422cd4,
memcpy4_44ae08, field20_get_450b28,
insert_census_422cd4 (422cd4 x2,
450b28 x2, 44ae08 x42).

Tests: assets 523/523 (exists/insert/
alloc-fail, tag/size, memcpy4, field20
gates, census), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: 40f7d0 copy body, cell-list
readers of [465d84] (422d2c fn partially
seen: 450a40 filter + 4229d0 scoring),
450a84 arithmetic body (vt+0x14 out
params + div), 'lpts' tag readers.

## 5g296. Slice 480 results (list sweep @422d2c + point copy @40f7d0)

Sweep 422d2c (0 E8 callers): walk [465d84]
cells; 450a40(key1,key2) ax WORD==0 ->
unlink cell (44e5a4 pool 465d7c); else
4229d0(node+0xc) score + node[+8] ->
4509fc(key1,key2,total). Point copy
40f7d0: word[edx]->[eax], word[edx+2]->
[eax+2], ret dst; 71 E8 callers.
Modelled: list_sweep_422d2c,
point_copy_40f7d0, sweep_census_422d2c
(422d2c x0, 40f7d0 x71, 450a40 x2).

Tests: assets 524/524 (empty sweep,
mixed outcomes, ax-word discriminator
0x10000, copy masking, census), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 4509fc body (seen head:
gate [462414] + ebx vs -10000 signed),
450a40 filter body, 422d80 thunk-to-
44e708 pool-clear entry, sweep pointer
callers (vtable?).

## 5g297. Slice 481 results (apply/filter @4509fc/@450a24/@450a40)

4509fc: gate [462414]==0 -> ret base;
null base -> ret0; total signed clamp
min -10000 (jge keep), slot [base+4*idx]
vt+0x3c(total,slot). Twin 450a24 (0 E8
callers): same gates, vt+0x40, total
UNCLAMPED. Filter 450a40: gate/null/
null-slot -> ret0; vt+0x24(slot,&flags)
ret!=0 -> ret0; flags&5==0 -> ret0 else
ret1 (bits 0 and 2 keep; bit1 alone
clears). Census 4509fc x1 (@422d70),
450a24 x0, 450a40 x2.
Modelled: apply_total_4509fc,
apply_raw_450a24, filter_450a40,
apply_census_4509fc.

Tests: assets 525/525 (clamp both sides
of -10000, twin unclamped, filter flag
bits 0/1/2 discriminator, census), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: vt+3c/vt+40/vt+24 method
semantics on slot objects, [esp] flags
byte convention (callee-cleaned arg
assumed), 450a24 pointer callers.

## 5g298. Slice 482 results (slot query wrappers + scale ratio)

4507b0: ebx=edx, ecx=0, edx=1 -> 450940;
450834: ebx=edx, ecx=0, edx=0 -> 450940;
both ret passthrough. 450a84: vt+0x14
fills locals; ecx = zx word[esp+0xc] *
dword[esp+4] wrap; eax=[obj+0x28]*1000
(shl/shl chain 31x*4+x)*8; unsigned div
edx=0 quotient ret. Divisor 0 = binary
#DE fault (model branch div_zero).
Modelled: slot_query1_4507b0,
slot_query0_450834, scale_ratio_450a84,
slotquery_census_4507b0 (450a84 x11,
4507b0 x1, 450834 x2).

Tests: assets 526/526 (mode args, ratio
incl wrap case 0xFFFFFC18/0xFFFF0001=1,
div_zero branch, census), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 450940 query core body,
450844 round-robin finder body (vt+0x24
+ flags&5 pattern, seen head), vt+0x14
out-param layout (word at +0xc), anon
fns @4507c4/@4507d8 wrappers.

## 5g299. Slice 483 results (slot finder @450844 + query core @450940)

Finder: rotation from [base+0x20]+1 (wrap
>=8 -> 0): phase1 present slot with
vt+0x24 flags (ret!=0 clears) &5==0 ->
found; phase2 first present slot evicted
(vt48/vt34) known as found; tail re-query:
flags&2 -> vt+0x50 ret!=0 clear, ==0 ->
4504b4 ax==0 clear; exit stores idx to
[base+0x20] always. Core 450940: gate0
ret0; null base assert2712; finder null
or vt+0x30 ret<0 signed -> assert 45da20
path; else mode01 = (dx!=0 WORD), clamp
total min -10000, vt+0x3c, ret0.
Modelled: slot_finder_450844,
query_core_450940, finder_census_450844
(450844 x1, 450940 x5, 4507c4 x4).

Tests: assets 527/527 (rotation start,
phase1/evict/none, vt50/4504b4 clears,
mode word test, clamp, assert paths,
census), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: 4504b4 body (ax word result),
vt+0x24/vt+0x30/vt+0x50 method semantics,
4507c4 wrapper modelled (mode0 arg2=0,
in census only this slice), phase2 when
phase1 empties wrap exactly 8 (modelled
as evict-first-present; ebx counter
edges at all-present start==slot).

## 5g300. Slice 484 results (tail check @4504b4 + query wrappers)

4504b4: any of eax/edx/ebx null -> ret0
(xor @450560); vt+0x2c(6 args) ret signed
<0 -> ret0; memcpy blocks; vt+0x4c;
ret 1. Finder ax-test (s483) reads this
1/0. 4507c4: all-zero args -> 450940.
4507d8 (0 callers): null obj assert2712;
450940 ret!=0 passthrough; else poll
450a40 at idx (gate? [obj+0x20]:0) until
ax word==0 -> ret0.
Modelled: tail_check_4504b4,
query0_raw_4507c4, query_poll_4507d8,
tailcheck_census_4504b4 (4504b4 x2,
4507c4 x4, 4507d8 x0).

Tests: assets 528/528 (null-arg trio,
vt2c negative, copied ret1, poll index
gate on/off, ax-word stop, census),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: 4504b4 vt+0x2c out-param
layout + memcpy source/dest buffers,
vt+0x4c semantics, 4507d8 poll state
change mechanism (filter side effects),
anon fn @4506bf caller context.

## 5g301. Slice 485 results (count writer @41bd70)

Val full-dword in {0x10,0x11,0} ->
special: gate word [45f3f8]!=0 ret no
stores; else count[idx]=0x10 WORD.
Else count[idx]=val WORD (dx). Both:
struct word [464f06 + 72*idx] = bx
(idx*9*8 addressing). Table [465772]
is the s464 count table; gate [45f3f8]
set @41bd5f in prev fn (word=1).
Modelled: count_write_41bd70,
count_writer_census_41bd70 (x2 sites
@41bd3a/@41c423).

Tests: assets 529/529 (special set incl
0/0x11, gate skip, word truncation,
full-dword compare discriminator
0x10010, stride addr), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: remaining [465772] readers
in 41bdxx/41cxxx cluster, struct table
@464f04 (+2 offset base) identity,
fn @45056c object ctor (alloc 0x34,
tag 0x38646e73, contains 4504b4 call
@4506bf) body beyond head.

## 5g302. Slice 486 results (count sweep @41bdb4)

Early exit 433f38==1. Phase1 15 entries:
count==0x10 -> rng idiv pool pick +
store word; elif struct byte&1 ->
44e2d8 append, ax word==0 -> assert2710
jump tail; else skip. Tail 44e708!=0 ->
phase2 reroll on struct&1 then 44e670;
==0 -> 44e670 + 433f38 exit or 4349d4
table reset. Copy 41bed4: 30 bytes ->
[465772]. Census x1 each.
Modelled: count_sweep_41bdb4,
count_table_copy_41bed4,
count_sweep_census_41bdb4.

Tests: assets 530/530 (early exit,
reroll/assert-break, appended, phase2,
tail branches, copy, census), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 433f38 identity (timer?
returns 1 gate), 4349d4 table-reset
body, pool 44e708/44e7e4 index-mapping
(remainder -> element word), remaining
[465772] sites @41bf9x+ cluster fns.

## 5g303. Slice 487 results (state getters @433f38 + prefix @4349d4)

Getter 433f38: eax=[461434] (siblings
433f40->[461438], 433f48->[46143c]);
34 callers. Check 433f50: ret1 iff
d434==2, or d434==0 and d438==1, or
d434==1 and d43c==1; else ret0
(xor @433f93). Prefix 4349d4: buf =
0x1a || copy 0x1e src bytes, call
44c900(buf,0x20) — sweep tail passes
the count table as src.
Modelled: state_getter_433f38,
state_check_433f50, table_prefix_4349d4,
state_census_433f38.

Tests: assets 531/531 (all three ret1
branches, none cross-terms, prefix steps,
census 34 + x2), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: [461434..43c] triplet writers
(story/mission state?), 44c900 sink
(checksum? write?), fn @41bef8 weft
loader body (wide-copy + append loop,
sole caller @41bbf0), 433f98+ getter fn.

## 5g304. Slice 488 results (weft loader @41bef8)

Outer 15 slots: find 'weft' (44334c,
type 0x74666577, idx word bx) miss ->
44ad44 getter exit; wide byte-pair copy
find+2 -> buf 464ce0+0x20*idx until zero
byte; inner count word loop append pool
46556c (44e2d8), ax==0 assert2710 ret;
443540 next; done ret0. Clear fn 41bfd0:
memset 464ec0/0x678, 464ce0/0x1e0,
465772/0x2e + pool head clear.
Modelled: weft_load_41bef8,
weft_tables_clear_41bfd0 (sites x1 each).

Tests: assets 532/532 (miss getter exit,
append fail assert, all-15 done 45 steps,
miss-at-2 step count, clear dict), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: find 44334c entry layout
(word count at +0?), wide-copy source
anchoring ([esp] frame buffer), buffer
464ce0 (0x1e0 = 15*0x20) readers,
caller @41bbf0 context (level load?).

## 5g305. Slice 489 results (level-load preamble + triplet census)

Loader @41bbc0: memset 464ec0/0x678,
word[45f3f8]=0, weft-load(scene
[4635ec]) ret stored, counter 0, find
'type' 0x70797477 miss -> getter exit,
hit -> 0x1f copy toward 464ec0. Name
ptr @41ccdc: word[obj+0x44]==0x11 ->
0x4656aa else 464ce0 + zx(word)<<5.
Triplet [461434] 29 refs / 6 stores
(2 imm1), [461438] x3, [46143c] x4;
buffer [464ce0] x4 refs.
Modelled: level_load_preamble_41bbc0,
weft_name_ptr_41ccdc,
triplet_writer_census_461434.

Tests: assets 533/533 (preamble both
branches, name-ptr special + zx incl
0x10011 word special, census), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: loader fn body past first
'type' copy (outer loop @41bc2e+),
0x4656aa special buffer identity,
triplet writer fn contexts @433d32+
(mission state machine), [4635ec]
scene ptr writers.

## 5g306. Slice 490 results (loader loop @41bc2e)

Per entry: 0x1f copy, 17 word copies
src+0x20..0x42 (0x2e skipped) -> dst
+0x20,+0x24.. (+2 shift from +0x24),
dst+0x22=counter, dst+0x44=0x11, then
41bd70 count-write(idx, val=zx
word[src+0x2e], bx=0) + 443540 next;
counter cmp 0x17 = 23 max; done sets
word[45f3f8]=1 ret weft-ret. Special
buffer 4656aa: static wide-string data
(first dword LE 0x34653453).
Modelled: type_entry_copy_41bc2e,
loader_loop_41bc2e, special_buffer_4656aa.

Tests: assets 534/534 (dst mapping exact,
counter slot, imm 0x11, 23-cap steps,
miss-at-3, buffer dword), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: find-out struct layout
(src+0x1f copy source region), dst table
464ec0 stride-0x48 readers, gate word
[45f3f8] other readers, loader fn entry
callers above @41bbc0.

## 5g307. Slice 491 results (loader entry tail + censuses)

Entry @4049f1: 43c918 ax word!=0 ->
43ca68; 402da0 x2; loader(scene
[4635ec]); ret full-dword!=0 -> 40f440(0);
402da0; ret0 always. Gate [45f3f8]:
5 refs, stores @41ba9b(0)/@41bad5/
preamble0/done1, sole reader count-
write gate @41bd7f. Table [464ec0]:
6 refs; loader sole caller @404a0f.
Modelled: loader_entry_tail_4049f1,
gate_word_census_45f3f8,
table_census_464ec0.

Tests: assets 535/535 (ax word test
0x10000, loader ret full-dword, always
ret0, both censuses), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 43c918/43ca68/402da0 bodies,
fn @41ba90 timer-register context
(443c6c + 41bb50, stores [465568]),
464ec0 reader fns @41c046/@41ce86
bodies, gate store @41bad5 fn.

## 5g308. Slice 492 results (entry helpers + teardown)

43c918: ax=word[461928] ret (upper eax
preserved). 402da0: gate [45e11c]!=0 ->
exit ret incoming; find 'load' miss ->
ret0; hit: [463398]++ stored, cbmp
440db8 null -> 443540 next exit; else
attach 441974 x2 + 440394 + 4411c4 ->
443540 exit. Teardown 41bac8: gate=1,
449d6c([465594]), cancel timer [465568]
if set, register 44eaac x3, pool clears,
[4600c0]=0x63, tables clear 41bfd0.
Modelled: word_get_43c918,
load_next_402da0, teardown_41bac8,
entry_helpers_census (17/10/1).

Tests: assets 536/536 (getter upper bits,
load gate/miss/null/attached, teardown
both timer states, census), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 4411c4/440394 bodies (attach
neighbours modelled s259/s280 context),
449d6c/44eaac registration semantics,
[463398] counter other readers, fn
@41ba90 (443c6c timer + 41bb50) body.

## 5g309. Slice 493 results (palette @41bb50 + timer reg @443c6c)

41bb50: 5 entries {0xff, al, 0} stride 3,
al = 0x70 - 0x16*i (70,5a,44,2e,18 green
ramp; +0x70 add @41bb67, R1-corrected);
440614(buf,5,0xb,5); 449e44 ->
[465594]; nonzero -> 449d30. 443c6c:
delay eax==0 -> 1, push 0 (twin 443c9c
push 1), 443cb8 core ret. 41ba90/41bac8
already modelled s354 (re-verified
shapes, no change).
Modelled: palette_build_41bb50,
timer_reg_443c6c, timer_census_443c6c
(443c6c x17, 41ba90 x1, 41bb50 x1).

Tests: assets 537/537 (ramp exact,
device branches, delay default, push
twin flag, census), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 440614 palette-set body,
449e44/449d30 device bodies, 443cb8
timer core body, [465594] readers.

## 5g310. Slice 494 results (timer arm @449d30 + device handle)

Arm: [obj]!=0 -> ret obj; ==0 ->
443c6c(delay=[obj+4], cb=[obj+8],
arg=obj), [obj]=handle ret. Delay 0
defaults 1 inside 443c6c (s493).
[465594] device handle: 2 refs (store
palette @41bba8, load teardown
@41bad0); arm sites x6. Re-verified
no-change: timer_insert/fields/cancel
-all @443cb8/@443d5c (s367) and
expand614 @440614 (s361) match fresh
disasm exactly.
Modelled: timer_arm_449d30,
device_handle_census_465594.

Tests: assets 538/538 (armed/already,
delay default 1 + passthrough, census),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RULE (owner, 2026-12-29): commit +
push every 10 slices (checkpoint at
each multiple of 10; first at s500,
plus this s494 checkpoint).
UNVERIFIED: 449e44 device-open body
(local 0x1e struct fill continued),
449d6c release body, 443cb8 ret 4
convention callers, [465594] writer
other than palette store.

## 5g311. Slice 495 results (device open @449e44 + release @449d6c)

Open: 0x1e local struct fields (+4 arg2,
+8 fnptr 449bc4, +c arg1==2, +10 arg1,
+14 zero, +18 byte arg3, +1a arg4);
pool 471980 insert 44e310 ax==0 -> ret0
else [[47198c]] head ret. Release:
walk [471988] cells vs target ptr;
match: [target]!=0 -> 443d84 cancel,
unlink 44e5a4 pool 471980; head null
ret target; exhaust ret last node.
Modelled: device_open_449e44,
device_release_449d6c.

Tests: assets 539/539 (fields exact,
sete + byte mask, insert branches,
release cancel/skip/not-found), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: fnptr 449bc4 body (device
vtable-ish), pool 471980 insert internals
44e310, release twin @449eb8 (edx/ebx
swap variant seen), fn @449da4 body
(0x24 struct memset + fields).

## 5g312. Slice 496 results (palette callback @449bc4 + insert twin/ctor)

Palette callback: 440590 palette call
first; [desc+0xc]!=0 -> alt expand
loop; else expand from byte [+0x18]
with count [+0x1a], stride-3 copies;
both converge to 440614 expand call.
Insert twin @449eb8 (zero E8 callers):
swapped args (ebx=edx, edx=eax), pool
471980, 44e310; ax word test -> ret0
else [[47198c]] head. Constructor
@449da4 (x4 callers): 0x24 local
memset; arg1==2 -> [+0x1c]=arg2,
[+0xc]=1 else both 0; [+4]=arg3,
[+8]=0x449a88; pool insert, ret 8.
Modelled: palette_cb_449bc4,
device_insert_twin_449eb8,
device_ctor_449da4.

Tests: assets 540/540 (both callback
branches exact, twin word test with
0x10000 discriminator, ctor arg1==2
fields + word test), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: callback tail after
440614 (esi=[ecx+0xc] jne 449cec),
ctor word-copy source fields,
449a88 fnptr body, pool 44e310
internals.

## 5g313. Slice 497 results (callback tail @449ca9 + ramp @449a88)

Tail: ++[+0x14] vs [+0x1a]; incomplete
-> increment only. Complete, fc==0:
f10==0 -> c=1,f10=0; f10==1 -> keep
c=0,f10=1; else f10=0,c=1. Complete,
fc!=0: f10==0 -> c=0; f10==2 -> keep
c,f10=2; else f10=0,c=0. All complete
[+0x14]=0. Ramp fnptr: per channel
start+trunc((target-start)*[+0x1c]/
[+0x20]) idiv (b15->b18, b16->b19,
b17->b1a), 440614 count1; fc==0
++[+0x1c] vs [+0x20], fc!=0
--[+0x1c] vs 0, same f10 mode lattice
(mode2 reloads [+0x1c]=[+0x20]).
Modelled: palette_cb_tail_449ca9,
palette_ramp_449a88.

Tests: assets 541/541 (tail all modes
exact, ramp interp incl. trunc-toward
-zero discriminator -100/3, counter
branches), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: ramp den [+0x20]==0 idiv
fault path (precondition den!=0),
ctor word-copy source fields, pool
44e310 internals beyond copy-in s420.

## 5g314. Slice 498 results (ctor fields @449da4 + snd ctor @45056c)

Ctor word-copies resolved: stack args
(ret8 params) word+byte copied to
[+0x15..17] (stack1 low 3 bytes) and
[+0x18..1a] (stack2); [+0x14]=byte
arg4 cl; [+0x10]=arg1; [+0x20]=arg2
always; [+0x1c]=arg2 only if arg1==2.
Snd ctor front: word[462414]==0 ->
report 45da00 ret0; else arg3 signed
clamp [1,8], alloc 0x34 44dc6c; null ->
report 0x2710; find 44334c tag
0x38646e73 (snd8) -> [+0x2c]; null ->
free + report 0x271a.
Modelled: device_ctor_fields_449da4,
snd_ctor_45056c.

Tests: assets 542/542 (ctor fields
exact incl. 3-byte copies, snd gate/
clamp incl. signed -5->1/alloc/find
branches), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: snd ctor tail after find
(descriptor 0xe2 build + [4726d0]
vfunc+0xc + 4504b4 gate), pool 44e310
internals beyond copy-in s420, ramp
den==0 fault path.

## 5g315. Slice 499 results (snd ctor tail @45056c)

Stack desc built ([0]=0x14,[4]=0xe2,
[0x18]=[0x1c]=0x5622, words 1/1/1/8/0);
call [[4726d0]+0xc]: ret!=0 -> slot
loop; ret==0 -> 4504b4 gate (ax word):
ax!=0 -> [obj]=saved, ax==0 -> vfunc+8
call. Loop esi=1..clamped-1 calls
[[4726d0]+0x14] per slot step4 from
[obj+4]; ret!=0 zeroes slot and stops.
End: [obj+0x20]=0, ret obj,
[obj+0x30]=0x98070510.
Modelled: snd_ctor_tail_45056c.

Tests: assets 543/543 (all 3 gate
branches exact, ax word discriminator
0x10000, loop filled/early-stop),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: desc pointer arithmetic
in gate store (@4506c9-dd esp-relative
saved slot), vfunc bodies +0xc/+0x14
on [4726d0], pool 44e310 internals
beyond copy-in s420.

## 5g316. Slice 500 results (pool pick/twin + alloc recheck)

Indexed pick @44e37c: unsigned cmp
idx vs [head+0x10] jb walk else ret0
(xor eax,edx); walk next[+4] dec idx;
null mid-walk ret0; found ret [node+0]
buf. Copy-in twin @44e344: positioned
insert via 44e480 then same dword+byte
copy ret1 / null ret0 (twin of s420
44e310). Alloc @44e3b0 fresh disasm
re-verified no-change vs s225
pool_insert (pool [472690] vs fresh
44dc20(0xc) sources, buf flags&1 ->
44eb8c else 44dc6c, buf-null unlink).
Modelled: pool_pick_44e37c,
pool_copyin_twin_44e344,
pool_alloc_recheck_44e3b0.

Tests: assets 544/544 (unsigned pick
incl. 0x80000000 discriminator, walk
null, twin steps, recheck census),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17. CHECKPOINT: slices
496-500 committed+pushed (rule:
every 10 slices).
UNVERIFIED: 44e480 positioned-insert
internals beyond s226 decision shape,
44e640 pool unlink node internals,
loader entry above @41bbc0.

## 5g317. Slice 501 results (positioned insert full @44e480)

Full outcome merged: empty head_first
delegates to 44e3b0 tail insert;
anchor==0 head insert (node+8=0,
old first+8=node); else after-anchor
insert (anchor+8 pre-test store
corrupts to 0 on alloc fail). Shared
tail: count++ then size==0 ->
node0=0; else buf via 44eb8c
(flags&1) or 44dc6c(1,size); buf==0
-> 44e5a4 unlink ret0 count net 0 and
pre-insert links restored (R1 fix;
44e5a4 @44e5cd-e2 links, @44e632 count--).
Modelled: pool_insert_at_full_44e480
(reuses s225/s226 helpers).

Tests: assets 545/545 (delegate ok/
buf-fail, head insert exact, after
alloc-fail corrupt store exact, buf
tail steps), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: 44e640 pool unlink node
internals beyond s225 shape; 44e5a4
guard edge — RESOLVED s318 (jbe to
unlink; s225 correct no-change), loader
entry above @41bbc0, 44e480 caller
anchor conventions.

## 5g318. Slice 502 results (unlink @44e5a4 + s225 re-verify)

Unlink modelled: count==0 or
(prev==0,next==0,count>1) -> guard
refused ret0; jbe @44e5c4 jumps TO
unlink so sole node (count<=1)
proceeds. Else relink neighbours/
heads, buf by flags (1 -> cache
return 462354 precedence over 4 ->
keep, else free44dc8c), node
zeroed+recycled, count--. R1 caught
lead's inverted guard reading + a
wrong s225 "fix" based on it; both
reverted to binary truth (s227
oracle agrees): s225 re-verified
NO-change (empty buf-fail sole node
unlinks, heads restored, count net0).
Modelled: pool_unlink44_44e5a4.

Tests: assets 546/546 (guard refused
count0/count3-nulls, sole-node unlink,
middle/head/tail, flags5 precedence,
s225+s501 pins), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 44e570 recycle insert
internals, cache-return chunk data
(buf-4) semantics, loader entry
above @41bbc0.

## 5g319. Slice 503 results (dispose-all @44e688 + recycle recheck)

Dispose loop: per node save next,
cb!=0 -> call cb(buf); cb==0 ->
flags&1 cache-return chunk buf-4
else free44dc8c; recycle node via
44e570 to pool 472680; end clears
head fields ret1 always. Wrapper
44e670: flags&4 -> cb=0x44e66c stub
else cb=0. Recycle @44e570 s228 and
unlink @44e640 s225 links re-verified
no-change (both ret node ptr).
Modelled: pool_dispose_all_44e688,
pool_dispose_wrap_44e670,
pool_recycle_recheck_44e570_640.

Tests: assets 547/547 (dispose empty/
free/cache/callback exact, wrapper
flags 4/5/1, recheck census), engine
66/66, sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: cache-return chunk
alloc-fail sub-branch pairing in
dispose (@44e6c0-c8 je free chunk),
loader entry above @41bbc0, 44e718
indexed snapshot fn body.

## 5g320. Slice 504 results (list-to-array full @44e718)

Composed outcome over s230 pieces:
signed count<=1 -> noop ret1 (incl.
0xFFFFFFFF as -1); alloc count<<2
44dc20 null -> ret0; else collect
bufs, recycle-all, adopt 4557c9,
flags|=2, rebuild inserts; any fail
-> restore flags + free array ret0,
all ok -> converted ret1.
Modelled: list_to_array_full_44e718
(reuses gate/alloc/rebuild helpers).

Tests: assets 548/548 (signed gate
incl. -1 discriminator, alloc fail
size12, converted exact, rebuild
fail inserted=1), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 4557c9 adopt body,
loader entry above @41bbc0, triplet
writer contexts @433d32+.

## 5g321. Slice 505 results (loader mid @404912)

Lookup miss (44f258 ret0) -> 4411c4 +
4432dc/44ad44 exit ret getter. Alloc
44dc20 -> [464354] null -> 4432dc +
report 2710 exit. Copy to alloc +
4411c4 + 402da0, then chain of 4
checks on [46434c] (40f908, 411988,
412d60, 43f868): first nonzero ->
4432dc/44ad44 exit; all zero ->
tail @4049f1 (s491).
Modelled: loader_mid_404912.

Tests: assets 549/549 (lookup/alloc
exits exact, chain fail idx0+idx3,
pass-to-tail steps), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: loader fn head above
@404912 (frame 0x24 entry/args),
443174 snapshot arg semantics,
triplet writer contexts @433d32+.

## 5g322. Slice 506 results (loader open blocks @404752)

Repeated open block ([464340] code1,
[464348] code270f): 440bb0 store
pre-test; miss -> 44ad44 exit; prep
44add0/441208/4411c4(code)/402da0,
find 440db8 miss -> 4432dc+44ad44
exit; ok -> 443174 snapshot. Alloc-
copy: size=word6*word4 from [464344]
header, alloc -> [45e240] pre-test
store; fail -> 4432dc+report2710;
copy + 4411c4(270d) + find; miss ->
exit; ok -> mid @404912 (s505).
Modelled: loader_open_block_404752,
loader_alloc_copy_40487f.

Tests: assets 550/550 (open/find
exits per global, release-code step,
alloc-copy size/store/branches),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: loader fn entry above
@404752 (frame pushes/args + first
resource block @4046xx), triplet
writer contexts @433d32+.

## 5g323. Slice 507 results (loader entry @4045f4 + validate)

Entry: prep 44add0 x2, open 443208 ->
[46434c] pre-test store; miss ->
44ad44 epilogue exit. Find mapd
(0x6470616d) -> [464344], find rskm
(0x6b736d72) -> [464350]; misses ->
4432dc+44ad44 exits. Validate:
word2 vs [esp+0x18] mismatch ->
report1; word0==0 -> report9; find
440db8 miss -> 44ad44 (no 4432dc);
ok snapshot443174 stores maphdr
words from snapshot dword@+4.
Modelled: loader_entry_4045f4,
loader_validate_4046a8.

Tests: assets 551/551 (entry exits
exact, validate all branches +
snapshot word split), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: loader first resource
block @40463a-66c caller args beyond
finds, triplet writer contexts
@433d32+, 443174 snapshot struct
field semantics beyond +4/+6.

## 5g324. Slice 508 results (triplet writer @433cd0)

Writer: 433c88 index==-1 -> ret0;
pick44e37c buf; gate word[461430]==0
-> [buf+0x10] 44cc04 check (nonzero
ret0); set gate=1; 44d098 nonzero
ret0; 44d39c(ecx) nonzero ret0;
zero -> [461434]=0 cleared +
44c924/432be4, ret1. Imm1 writer
pair sites censused @433dc9/de0.
Modelled: triplet_set_433cd0,
triplet_writer_sites_461434.

Tests: assets 552/552 (index miss,
each gate fail, gate-set skip-cc04
discriminator, cleared ret1, sites),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: imm1 pair fn context
@433dc9/de0 (which triplet slots),
44cc04/44d098/44d39c bodies,
loader first block @40463a args.

## 5g325. Slice 509 results (imm1 writers @433db8/de0 + aux)

Imm1 A: eax&=0xff, 44d4d4 nonzero ->
ret0; zero -> [461434]=1 + 437940,
ret1 const. Imm1 B stub: store 1 +
jmp 437940 tail passthrough. Aux:
packet fn @433d50 (6B buf byte0=
0x12, byte1=arg, 44c900), clear fn
@433d88 ([461434]=0, code 0xc9
44c950 + 44c924/432be4).
Modelled: triplet_imm1_433db8,
triplet_imm1_stub_433de0,
triplet_aux_sites_433d50.

Tests: assets 553/553 (imm1 A fail/
ok exact, B passthrough, aux census),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: 437940 tail target body,
44d4d4 gate body, packet 44c900
protocol semantics, gate-check
helper bodies 44cc04/44d098/44d39c.

## 5g326. Slice 510 results (gate checks @44cc04/d098/d39c)

Cc04: vfunc+0x98 on [4720a8]; signed
>=0 -> ret0; 0x88770005 -> report
45d420 ret; 0x887700fa -> report
45d458 ret; other negative -> ret0.
D098 front: [4720a8]==0 -> report
45d688 ret; else init proceeds
(memset 4720d8 0x50...). D39c thunk:
edx=1 call 44d278 passthrough.
Modelled: gate_cc04_44cc04,
gate_d098_front_44d098,
gate_d39c_thunk_44d39c.

Tests: assets 554/554 (cc04 signed/
both report codes/other-neg, d098
front branches, thunk passthrough),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17. CHECKPOINT: slices
501-510 committed+pushed.
UNVERIFIED: 44d098 init body beyond
front, 44d278 body, 437940 tail
target body, packet 44c900 protocol.

## 5g327. Slice 511 results (device set @44d278 + ready @44d25c)

Set: edi flag from dx WORD test
(arg2 low word nonzero -> 0x100);
arg1!=0 convert 454472; vfunc+0x18
on [4720a8], 4543e4; signed >=0 ->
[4720b0]=out, [4720b4]=arg2 low
word, ret0; negatives report
45d738 (88770028) / 45d758 (3c) /
45d77c (aa) / 45d79c default, ret
report passthrough. Ready: both
[4720a8]/[4720b0] nonzero -> 1 else 0.
Modelled: device_set_44d278,
device_ready_44d25c.

Tests: assets 555/555 (dx-word
discriminator arg2=0x10000, low-word
store B4, all report codes, ready
pair), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: vfunc+0x18 arg layout
pushes beyond edi flag slot,
454472/4543e4 bodies, 44d098 init
body beyond front.

## 5g328. Slice 512 results (strdup @454472 + heap free @4543e4)

Strdup: scasb strlen -> alloc len+1
via 4563a4; null -> ret0; else copy
len+1 bytes ret new ptr. Heap free:
null -> ret0 noop; else lock
[4626d0], cache-tree walk from
[4728ec], insert 458c90, unlock
[4626d8] ret passthrough.
Modelled: strdup_454472,
heap_free_4543e4 (front/tail).

Tests: assets 556/556 (strdup copy/
fail/size+1, free null/passthrough),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: heap-free cache interior
(block split/coalesce in 458c90 +
tree walk @4543f9-426 loop details),
44d098 init body beyond front.

## 5g329. Slice 513 results (heap insert front @458c90)

Front decisions: ptr==0 -> ret;
size bit0 clear -> in-use ret;
clear bit0; next block bit0 clear
-> coalesce (merged size, tail
[ebx+0xc] update when next is tail,
next unlinked, count[ebx+0x1c]--)
then continue insert; next bit0 set
-> store cleared size, position
search insert.
Modelled: heap_insert_front_458c90.

Tests: assets 557/557 (null/inuse
exact, coalesce merged 0x60 both
tail variants, separate store),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: insert position search
@458cd2-ce9 range lattice + bin
index math @458cf8-d19, heap-free
cache tree walk interior loop.

## 5g330. Slice 514 results (heap search/splice @458cd2)

Range gates pick predecessor (tail /
head28 / tail+8 / bin20) or fall to
bin index: avg=total/(count+1)
unsigned div; avg>=count direct,
else skip-walk bin=2*avg or bin0.
Splice: adjacent predecessor merges
(no count inc, tail update when
esi==tail), else inc count + link
splice; common total18-- and
max10/max14 bookkeeping (max10
gated on esi<tail).
Modelled: heap_range_gate_458cd2,
heap_bin_index_458cf8,
heap_insert_splice_458d4e.

Tests: assets 558/558 (all 5 range
outcomes, bin math 3 branches,
splice adjacent exact + splice
maxes), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: skip-walk loop body
@458d15-2d block traversal details,
fallback walk @458d37-49 node
chain, heap-free cache tree walk.

## 5g331. Slice 515 results (heap walks @458d15/37)

Skip-walk: next size bit0 clear ->
insert point; ==0xFFFFFFFF ->
fallback sentinel; else skip block
dec count, exhausted -> fallback.
Fallback start: esi<tail -> head28
else tail. Fallback walk: +8 chain
until esi<node unsigned -> insert
predecessor there.
Modelled: heap_skipwalk_458d15,
heap_fallback_start_458d2d,
heap_fallback_walk_458d37.

Tests: assets 559/559 (skip found/
sentinel/exhausted exact, start
selection incl. equality, chain
pred idx0/idx1), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: skip-walk edi advance
uses cleared size only (raw next
word high bits beyond bit0 in
advance @458d28), fallback chain
exhaustion fault path, heap-free
cache tree walk.

## 5g332. Slice 516 results (heap cache walk @4543f9)

Fast path: last [4728ec] in range ->
found last. Else root walk [462844]
following +8 links: node>ptr advance,
ptr<end found, end==0 fallthrough
found last. Post-insert end update:
found<[462848] and field14>[46284c]
-> store max (unsigned jae/jbe).
Modelled: heap_cache_walk_4543f9,
heap_cache_end_update_45444c.

Tests: assets 560/560 (fast path
exact, root found idx0/1/last,
node>ptr advance, end-update 3
branches), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: root chain node field
semantics beyond +8 end links,
44d098 init body beyond front.

## 5g333. Slice 517 results (device init ladder @44d098)

Prep: memset 4720d8 0x50, fields
4720dc=0x2040/4720d8=0x50, copy 4
dwords template 44bf60->4720f0,
[472100]=4, IAT [4731d8] fail ->
report via [473220], [472108]=ptr.
Ladder on vfunc+0x60 result: signed
>=0 ok ret0 store [4720b4]=1;
0x8877015e retries call site;
specific codes report 45d69c (05) /
45d6c4 (f0) / 45d6f4 (80070057,78,
aa,118,140) / default 45d724.
Modelled: device_init_ladder_44d098,
device_init_prep_44d098.

Tests: assets 561/561 (ok/retry/
each report family/default, prep
census), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: IAT [4731d8]/[473220]
identities, retry loop bound
(15e could loop), root-chain field
semantics beyond +8 ends.

## 5g334. Slice 518 results (computer-name prep @44d114)

PE import parse: [4731d8] =
KERNEL32 GetComputerNameA,
[473220] = KERNEL32 lstrcpyA.
Prep: size local init 0xc8,
buffer global 47219c; success ->
store [472108]=47219c; fail ->
lstrcpyA default @45d694 =
"Session" then same store.
Modelled: computer_name_fallback_44d114,
iat_prep_census_44d098.

Tests: assets 562/562 (system-name
ok exact, Session fallback exact,
IAT census), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: retry-loop bound for
15e in init ladder, session-name
consumers of [472108] buffer.

## 5g335. Slice 519 results (init retry loop + name census)

Retry: 15e result loops back to
vfunc+0x60 call site @44d13a with
no counter in binary (unbounded);
first non-15e result feeds s517
ladder. Census: [472108] 1 ref
(store @44d130), 47219c 3 refs;
field +0x30 of struct base 4720d8,
consumers via struct field.
Modelled: device_init_retry_44d098,
session_name_census_472108.

Tests: assets 563/563 (retry x2 ok
steps exact, report after 0 retries,
exhausted precondition, census),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: struct-field readers of
[base+0x30] name pointer, retry
termination assumptions of vfunc.

## 5g336. Slice 520 results (timer pair @437940/437984)

Cancel pair: word[461450]=0; cancel
nonzero handles [466f6c]/[466f70]
via 443d84 + zero slots; ret = last
cancel ret or 0. Rearm: any handle ->
cancel path first (word zeroed);
word=1; timers 443c6c delay 0x3e8
cb 437454 -> [466f6c], cb 437ad4 ->
[466f70]; ret = second timer.
Modelled: timer_pair_cancel_437940,
timer_pair_rearm_437984.

Tests: assets 564/564 (cancel all
combos ret/steps exact, rearm fresh
exact, rearm cancel prefix), engine
66/66, sdl 19/19, viewer 6/6, blk0
17/17. CHECKPOINT: slices 511-520
committed+pushed.
UNVERIFIED: timer callbacks 437454/
437ad4 bodies, struct-field readers
of session-name pointer via base.

## 5g337. Slice 521 results (timer callbacks @437454/ad4)

Accum cb: field28==0 or elapsed38
signed>=5000 -> ret eax_in; else
1000/field28 trunc idiv added to
field38, ret quotient. Counter inc
@437568: [466f18]++ passthrough.
Main cb: 434fe0, 4117f4(1)->+4c,
4117f4(3)->+48, counter zero +
425f00 x2 -> +3c/+40 counts,
+44=count+3 if nonzero, 417784,
4178d8 -> +68, arith stores
+76/+7a, 41729c ret.
Modelled: timer_cb_accum_437ad4,
timer_counter_inc_437568,
timer_cb_main_437454.

Tests: assets 565/565 (accum incl.
trunc discriminator 1000/-3, counter,
main stores exact both count2 cases),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: 425f00/417784/4178d8/
41729c bodies, session-name struct
field readers via base+0x30.

## 5g338. Slice 522 results (search dispatch @425f00)

List walk [465dc0] nodes: si WORD
type match (0 wildcard), mode!=0
requires field34==0, mode1 cb on
425d74 ax==0, mode2 cb on ax!=0,
mode0 always cb; repeat WORD arg
zero stops after first processed
node else walks all. Ret = last
callback/check eax passthrough.
Modelled: search_dispatch_425f00.

Tests: assets 566/566 (mode0/1/2
fire senses exact, type word match
0x1001D discriminator, field34 skip,
repeat word 0x10000 stop), engine
66/66, sdl 19/19, viewer 6/6, blk0
17/17.
UNVERIFIED: 425d74 check body,
417784/4178d8 bodies behind main
callback, session-name field readers.

## 5g339. Slice 523 results (node getters @425d74 cluster)

Flag38: ax=([obj+38]!=0), upper eax
passthrough. Field38 raw getter.
Flag34 same shape offset 0x34.
Typecheck: word62 in {1c,21,1f,24,
26,27} -> 0; word12==0x51 -> 0;
else 1.
Modelled: node_flag38_425d74,
node_field38_425d80,
node_flag34_425d84,
node_typecheck_425d90.

Tests: assets 567/567 (upper-bits
passthrough pins, raw getter, type
set/51/pass branches), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 425dcc following fn
body, 417784/4178d8 bodies,
session-name struct readers.

## 5g340. Slice 524 results (node gate @425dcc + flagEE)

Gate: field_e0 nonzero + 416cd4 ax0
-> pathA ret0 (402fe0 side-call if
ebx!=0). Else word_e4==0 -> ret1;
416734==0 -> di0; else 41cc10/90 by
word_e4<0x17 unsigned, di=(ax==
word_e4); matched ret1; mismatch +
ebx -> 41cc5c+402fe0_1f54 report,
ret di. FlagEE: ax=(signed>0) upper
passthrough.
Modelled: node_gate_425dcc,
node_flag_ee_425e80.

Tests: assets 568/568 (pathA both,
word0 ret1, matched via 41cc10,
reported via 41cc90, no-report,
flagEE signed cases), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 416734/41cc10/41cc90
value-source bodies, 402fe0 side
effect semantics (steps only).

## 5g341. Slice 525 results (node getters @416734 cluster)

FieldD6 raw dword getter. Word22/
word20 getters via [obj+0x24] ptr:
ax replaced by word, upper eax =
ptr dword upper half passthrough.
Value-string: value==0x18 ->
0x46570e else far handler ret.
Modelled: node_field_d6_416734,
node_word22_41cc10,
node_word20_41cc90,
value_string_41cc5c.

Tests: assets 569/569 (raw get,
upper-passthrough both word
getters, value18/far branches),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: far handler @41ce5c
dispatch body, 416744 compare fn.

## 5g342. Slice 526 results (far dispatch + compare)

Far dispatch: 0x17/19/1a -> fixed
addrs 465646/4655e2/4656dc; else
scan table 464ec0 stride 0x48
idx<0x17 word22 match -> entry
addr, miss -> 45c300. Reverse:
signed >=0x17 -> value ret; scan
word22 -> word20 zero-extended;
miss -> 0. Compare: dx==0x17 +
415238 ax!=0 -> 100; pair word
a4 match -> word a6; else 0.
Modelled: value_far_dispatch_41ce5c,
value_reverse_41ceac,
node_compare_416744.

Tests: assets 570/570 (far branches
+ scan found/limit/miss, reverse
ge17/found/miss, compare 3 paths),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: table entry semantics
beyond word20/22, 415238 body.

## 5g343. Slice 527 results (word getters @415238 cluster)

Word getters at +0x118/+0x10a/+0x112/
+0x114: ax replaced, upper eax
passthrough. FlagE6le: ax=(signed
field_e6<=0) upper passthrough.
Both-nonpos: either field_e6/e_a
signed>0 -> ret0 else eax=1.
Modelled: node_word118_415238,
node_word10a_415240,
node_word112_415248,
node_word114_415250,
node_flag_e6le_415258,
node_both_nonpos_415268.

Tests: assets 571/571 (upper
passthrough all getters, signed
boundary 0/-1 cases), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 415284 following fn
body, table entry semantics.

## 5g344. Slice 528 results (node eligibility @415284)

Ten-gate predicate: field_fe==0,
415258 e6le ax!=0, field_e2==0,
field_10e==0, word_11a!=0, 417268
ax==0, field_ea signed>0, 418ccc
checks (0xf/0x21/0x14) ax==0 ->
ret1 else ret0 at first fail.
Neighbour getters word104/flag10e
upper-passthrough shape.
Modelled: node_eligible_415284,
node_word104_415318,
node_flag10e_415320.

Tests: assets 572/572 (eligible
exact steps len10, fail stages fe/
e6le/11a/ea/418ccc21, getters),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: 417268/418ccc check
bodies, table entry semantics
beyond word20/22.

## 5g345. Slice 529 results (check74 @417268 + 418ccc recheck)

Check74: word[obj+74]!=0 -> ret0;
==0 -> 416cd4(edx=0x80) ax==0 ->
ret0; ax!=0 -> ret1 const. 418ccc
fresh disasm re-verified vs s374
params/walk no-change.
Modelled: node_check74_417268,
query418ccc_recheck.

Tests: assets 573/573 (word74 fail,
check zero/pass branches incl. ax
word mask 0x10000, recheck census),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: 416cd4 body, table
entry semantics beyond word20/22.

## 5g346. Slice 530 results (flags mask @416cd4 + neighbours)

Flags mask: covered=((ce|98)&d2&
mask); ax=1 iff covered==mask
(sete, upper eax passthrough).
Neighbour getters: dword@120,
eax+0x24, eax+0x44, word@cc
(upper passthrough), dword@68,
field210 get/set (store edx,
load dword@68, jmp 40bdf0 tail).
Modelled: flags_mask_416cd4,
node_field120_416cfc,
node_add24_416d04,
node_add44_416d08,
node_wordcc_416d0c,
node_field68_416d14,
node_field210_set_416d18,
node_field210_get_416d28.

Tests: assets 574/574 (mask hit/
miss/covered exact, getters exact
incl. passthrough + setter steps),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
CHECKPOINT: slices 521-530
committed+pushed.
UNVERIFIED: 40bdf0 tail body,
table entry semantics beyond
word20/22.

## 5g347. Slice 531 results (tail @40bdf0 + kind checks)

Tail 40bdf0: clear words orig+0x66/
+0x6a, dispose 44e670(ptr+4),
42f030([ptr]), 40bf70(ptr) ret
passthrough. Busy 40be18: ax=1 iff
44e708 signed>0 (upper passthrough).
Head 40be28: 44e708<=0 signed ->
ret 0x16 else triple-deref ret.
Kind56 415338: word@cc in (5,6)
then 418ccc 0x3e9/0xf ax==0 -> ret1.
Kind11 415380: word@cc==0xb,
415258 ax==0, 418ccc 0x3e9 ax==0
-> ret1. Field4 tail 415330:
load [eax+4] jmp 446880.
Modelled: node_tail_40bdf0,
node_busy_40be18, node_head_40be28,
node_kind56_415338,
node_kind11_415380,
node_field4_tail_415330.

Tests: assets 575/575 (tail exact
dict, busy signed bounds, head
0x16/deref, kind56/11 all fail
stages incl. word mask, field4
tail), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: 40bf70/42f030/446880
tail bodies, session-name struct
readers, table entry semantics.

## 5g348. Slice 532 results (notify gate + wake head)

Notify gate 42f030: edx from
[4661f0]==1 ? [[4661e0]] : 0;
[460c9c]==0 or arg!=edx -> ret arg;
match -> 4482b4(0x18) + 447e64 ret.
Charge word 42f06c: word<3 ret0,
==3 call 44986c(ee/2c/4662b0) ret1,
==4 call 4498ec(3aa4) ret1, else 0.
Wake head 40bf70: dispose sub+c0,
40ee98, 415258 word test; nonzero
-> clear 66/6a + dispose sub+4 +
notify + jmp 40c7de; zero -> loop.
Gate2: sub+4 count!=0 proceed;
==0 sub+c0==0 exit 40c7de else
proceed 40c021. Getters 446898/
4468a4/4468cc. 446880 rechecked
(matches s421 gate, no change).
Modelled: notify_gate_42f030,
charge_word_42f06c,
node_wake_head_40bf70,
node_wake_gate2_40bf70,
node_deref_aa_word_446898,
node_field7e_4468a4,
node_word18_4468cc.

Tests: assets 576/576 (notify 3
branches exact, charge 4 cases,
wake head/gate2 branches, getters),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: 40bf70 body past
40c021 (dispatch table @40bf20),
session-name struct readers,
table entry semantics.

## 5g349. Slice 533 results (wake dispatch @40bf70)

Dispatch head: 4188f0 al saved;
field_d4==-1 -> store al&0xff;
4188f8 call; word[edi+4]==0 ->
40c878 + 40e4d4 init + local=1.
Case index: ([edi]-1) unsigned
>0x13 -> 40c608 else jump table
@40bf20 (20 entries decoded from
binary; idx3/10 entries are also
40c608). Case5 head @40c08e:
word[edi+4]==0 -> copies
(4c=1,4e,52<-edi+10 via 40f7d0,5c);
word[edi+6]!=0 -> jmp 40c601 else
40c904(saved byte) -> jmp 40c601.
Modelled: node_wake_dispatch_40bf70,
node_wake_case_40bf70,
WAKE_CASE_TABLE_40BF20,
node_wake_case5_40c08e.

Tests: assets 577/577 (dispatch
exact steps/store, case targets
idx0/5/19/gt13/idx3, case5 paths),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: 40bf70 cases other
than case5 head, 40c878/40e4d4/
40c904 bodies, session-name
readers, table entry semantics.

## 5g350. Slice 534 results (wake cases 0/1/2/19; scout pilot)

SCOUT PILOT: 3 read-only scouts in
parallel (wake cases, wake helpers
40c878/40e4d4/40c904, session
readers) returned specs; lead
re-verified against binary before
modelling. Quality gates unchanged.
Case0: w4==0 -> [98]=0,[9c]=0 +
40ca5c; Case1: [98]=1,[9c]=0;
Case2: [9c]=1,[98]=0; all secondary
w6==0 -> 40cc1c (0/1) / 40cb30 (2);
exit cont 40c958 jmp 40c608.
Case19: case5-identical primary;
w6==0 -> 40c904; w6!=0 -> trailer
414e0c(edx=0xa) after cont set.
Modelled: node_wake_case0_40c132,
node_wake_case1_40c176,
node_wake_case2_40c1bc,
node_wake_case19_40c0d3 (+shared
_wake_case98 skeleton).
SCOUT QUEUE (specs banked): 40c878
unconditional init block ret al;
40e4d4 signed>10 gate + 44e3b0 +
40acf0 chain ret8; 40c904 event
word6-set decision table; session:
NO direct reader of [472108]
(len census 1), consumption only
via vtbl calls at 44d144/44d41b/
44ca9f + bulk copy-in 44c32c.

Tests: assets 578/578 (case0 exact
dict, case1/2 stores+secondary,
case19 both trailer paths), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: wake cases idx4/6-9/
11-18 heads, scout-queue bodies
above, callee semantics
40ca5c/40cc1c/40cb30/414e0c.

## 5g351. Slice 535 results (wake helpers from scout queue)

Init 40c878: dispose obj+18, fixed
field writes (5a/5c/4c=1/56/94),
4188f0([obj]), writes (60/72/78/
74/62), ret=al stored +d4. Chain
40e4d4 (ret 8): 44e708 signed>10
-> ret it; else 44e3b0(0xe)==0 ->
ret0; else 40acf0(deref, ebx_in,
arg1, pushed arg2). Entry eax
dead. Event 40c904: 416d0c ax==5
-> set event word6=1; else 40db98
ax==0 -> set; else 40e098 ax==0 ->
NO set (only no-set path), !=0 set.
Modelled: wake_init_40c878,
wake_chain_40e4d4, wake_event_40c904.
Scout specs lead-verified exact.

Tests: assets 579/579 (init steps
exact, chain 3 branches incl.
strict >10 boundary, event 4-path
decision table + call args), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: wake cases idx4/6-9/
11-18 heads, 40db98/40e098/40acf0
bodies, session consumption paths.

## 5g352. Slice 536 results (wake cases 4/8/9)

Case4: w4==0 -> ebx=[edi+8],
[esi+5c]=3, 41ccac -> [esi+4e],
[esi+a8]=ebx, 41c9b4 -> 40f7d0
copy(esi+52, ret); w6==0 ->
40cf1c; exit jmp 40c601.
Case8: w4==0 -> 40ef74(esi,edi);
w6==0 -> 40efd0. Case9: w4==0 ->
40f1c0; w6==0 -> 40f20c. Same
two-gate skeleton, jmp 40c601 exit
(cont set at 40c601, unlike cases
0/1/2 pre-set then jmp 40c608).
Modelled: node_wake_case4_40c202,
node_wake_case8_40c257,
node_wake_case9_40c288 (+shared
_wake_case_call skeleton).

Tests: assets 580/580 (case4 exact
stores/steps, case8 exact dict,
case9 secondary both senses),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: wake cases idx6
(divergent head @40c2b9), idx7/
11-18 heads, 41ccac/41c9b4/
40ef74-family bodies.

## 5g353. Slice 537 results (wake case6 head seams)

Case6 diverges from two-gate
skeleton. Gate1: save [esi] to
local, 416734 ret==0 -> set event
word6=1 jmp 40c608; !=0 ->
40f698(sum+0x1b0). Gate2 (head
seam): 404d38 al&0x5f !=0 -> copy
chain @40c324; masked-zero ->
410fe0 ax!=0 -> 40c369, ax==0 ->
copychain fallthrough. Copy chain
(40fd70/40f7d0) + tail past
40c369 not modelled this slice.
Modelled: node_wake_case6_gate1_40c2b9,
node_wake_case6_gate2_40c308.

Tests: assets 581/581 (gate1 zero
exact/set flag, gate2 mask edges
0x01/0x5f/0xa0 + pathcheck zero/
nonzero incl. word mask), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: case6 copychain/tail,
wake cases idx7/11-18 heads,
40f698/44afe4 table semantics.

## 5g354. Slice 538 results (wake cases 13/14/7/15)

Case13: pair 40d460/40d4a8.
Case7: pair 40d1e8/40d308.
Case15: pair 40d388/40d3d0. All
standard _wake_case_call skeleton
(w4 gate primary, w6 gate
secondary, jmp 40c601 exit).
Case14 diverges: w4==0 -> 40d1ac,
then UNCONDITIONAL word[edi+6]=1
+ jmp 40c608 (no w6 gate at all).
Modelled: node_wake_case13_40c3ab,
node_wake_case14_40c3dc,
node_wake_case7_40c3f7,
node_wake_case15_40c428.

Tests: assets 582/582 (case13 exact
dict, case7/15 primaries+
secondaries, case14 both paths
exact incl. unconditional set),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: wake cases idx11
(divergent @40c459), idx12/16/17/
18 heads, case6 copychain/tail,
40d-family callee bodies.

## 5g355. Slice 539 results (wake cases 11/12/16)

Case11: gate on DST word[esi+6a]
(not edi); ==0 -> 434900(edx=0xf,
ebx=[edi+8], eax=[esi], ecx=0,
pushed 0); ALWAYS then chain
40e4d4(ecx=40e834, ebx=3, edx=
esi+c0, eax=[esi]); cont=40ca20
jmp 40c608. Case12: w4==0 ->
word[esi+4c]=1, [esi+4e]=local34,
40d580 ret==0 -> set event word6;
w6==0 -> 40d738. Case16: case4
variant ([5c]=1, 41672c->4e,
415978->40f7d0); w6==0 -> 40d0b4.
Modelled: node_wake_case11_40c459,
node_wake_case12_40c499,
node_wake_case16_40c4e8.

Tests: assets 583/583 (case11 args
exact both paths, case12 set-gate
ret senses + args, case16 stores+
secondary), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: wake cases idx17
(divergent @40c53d), idx18 head,
case6 copychain/tail, 434900/
40d580 callee bodies.

## 5g356. Slice 540 results (wake case17/18 + tail; heads complete)

Case17: 416a58 ret==0 -> set word6
jmp 40c608; !=0 -> 4466cc/40519c/
40fd70(5f) chain (ax==0 -> 40f7d0
copy 1b4), word[esi+6a]==0 ->
434900(edx=0xd), ALWAYS chain
40e4d4 cont 40ca20 jmp 40c608.
Case18: standard pair 40d7a0/
40d8e4. Common tail 40c608:
word[edi+4]=1 unconditional;
word6==0 -> exit 40c65c; !=0 ->
clear 66/6a + 44e804 + notify
42f030 + count 44e708 (head).
All 20 wake case heads now modelled
(idx3/10 = default 40c608).
Modelled: node_wake_case17_40c53d,
node_wake_case18_40c5d9,
node_wake_tail_40c608.

Tests: assets 584/584 (case17 zero
exact + chain args, case18 exact,
tail both branches exact), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
CHECKPOINT: slices 531-540
committed+pushed.
UNVERIFIED: case6 copychain/tail,
tail past 40c63f, callee bodies
(434900/4466cc/40fd70 family),
session consumption paths.

## 5g357. Slice 541 results (wake tail continuation)

Tail2: count(44e708 on esi+4)
signed<=0 -> exit 40c7de; >0 ->
443c5c(timer edx=40bf70, ebx=esi,
eax=0) + epilogue ret. Zero-word
path @40c65c: count(esi+c0)==0 ->
exit 40c7de; local[ebp-c] word==0
-> local8 stays 0; !=0 -> 40c7e8
sete into local8 (ax==0 -> 1).
Scan @40c690: chain from
[esi+c0]+8, 40ad04 type==4 ->
ret1 else walk [node+4], exhaust
ret0.
Modelled: node_wake_tail2_40c63f,
node_wake_zero_40c65c,
node_wake_scan_40c690.

Tests: assets 585/585 (signed
count bounds, timer args exact,
sete local8 both senses, scan
found-at-index/exhaust steps),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: tail @40c6b9 tick
compare onward, 40c7e8 body,
case6 copychain/tail.

## 5g358. Slice 542 results (wake tick seams @40c6b9+)

Tick gate: scan ax!=0 or field_d4
==-1 -> local20=saved byte, store
d4 if was -1; scan ax==0 + field
set -> tick compare @40c6eb.
Tick delta: edx=field-saved
signed>0x64 -> eax+=0x100; eax<=
field signed -> wrap check
(field<0x100 keep, else -0x100);
eax>field -> byte bl=saved-
fieldlow loop unlinking 44e5a4
while count>0 signed and bl!=0
unsigned, then final count gate.
Tail3 @40c764: 433f38==2 -> ax0
-> 434b9c; word80/4151ac gates
skip-or-call 434b9c (seam 40c79f).
Modelled: node_wake_tick_gate_40c6b9,
node_wake_tick_delta_40c6eb,
node_wake_tail3_40c764.

Tests: assets 586/586 (gate entries
exact, delta below100/wrap/loop
unlinks=2 bl=0x7e, tail3 4 paths),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: tail past 40c79f
(40be48 sete onward), 40c7e8 body,
case6 copychain/tail.

## 5g359. Slice 543 results (wake tail end + purges)

Tail4 @40c79f: 40be48 ax sete
pushed to 418a2c (cl=local20 low,
ebx=esi+c0); local8 word==0 ->
epilogue ret418a2c; !=0 ->
[esi+d4]=saved+1 ret. Purge1
@40c7e8: count==0/headcount<=1
signed/type!=1 -> ret0; else
44e5a4 unlink ret1. Purge loop
@40c82c: cl=dl byte budget loop:
count signed<=0 or cl unsigned
==0 exit ret=last count; else
unlink dec cl. Wake tail path
40bf70..40c7e6 now modelled end
to end at seam level.
Modelled: node_wake_tail4_40c79f,
wake_purge1_40c7e8,
wake_purge_loop_40c82c.

Tests: assets 587/587 (sete args,
store tick both paths, purge1 4
gates exact steps, loop cl budget
+ negative-count ret passthrough),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
UNVERIFIED: case6 copychain/tail
(@40c324/40c369), 40ad04/418a2c
bodies, session consumption.

## 5g360. Slice 544 results (case6 copychain @40c324)

Copychain: 40fd70(ecx=5f, edx=2,
ebx=local10+1b4, eax=[local10+1b0],
pushed local24); ax==0 -> first
40f7d0 copy from 1b4; ALWAYS second
40f7d0 copy local24->local28; dst
word[esi+6a]==0 -> 434900 kind
0x1c (ebx=local28, eax=local10);
ALWAYS chain 40e4d4 cont 40ca20
jmp 40c608. Case6 now modelled
gate1+gate2+copychain end to end.
Modelled: node_wake_case6_copy_40c324.

Tests: assets 588/588 (taken path
exact steps/args, skipped path
copy presence/absence, ax word
mask), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
UNVERIFIED: 40ad04/418a2c/40fd70
bodies, session consumption
paths, 434900 kind semantics.

## 5g361. Slice 545 results (type checks + 418a2c head)

Type word 40ad04: word zero-
extended (and 0xffff). Excluded
40ad10: words 6/e/17/18 -> ret0,
else ret1 (sequential cmp chain).
418a2c head: saved cl + byte180
locals; field_e6 setle ax!=0 ->
far 418c2d; else 44e708/418764
trace, eax=byte180-cl signed
compares vs -100/+100 adjust
locals by 0x100, equal locals ->
434df8 gate (zero -> 418ace,
nonzero -> continue 418ab6).
Modelled: node_type_word_40ad04,
node_type_excluded_40ad10,
node_a2c_head_418a2c.

Tests: assets 589/589 (zx pin,
excluded set exact branches,
a2c far/equal/unequal paths incl.
-100 boundary no-add + both
adjust directions), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
UNVERIFIED: 418a2c past 418ab6,
418ad9/418ace arms, 434900 kinds,
session consumption paths.

## 5g362. Slice 546 results (418a2c tailA/join/consume)

TailA: 40be48 ax==0 -> skip dispose
186, dispose 144 only; !=0 ->
dispose 186+144. Join: ecx<=local
signed -> 418c36; else delta=
ecx-local, sub144 count!=0 ->
418b36; ==0 -> 434df8/40be48 gates
-> 418c2d exits (dispose186 last).
Consume head: delta signed<4 ->
418b68 loop (not modelled); >=4 ->
dispose144, store byte180=local
low byte, second 41890c call.
Modelled: node_a2c_tail_a_418ab6,
node_a2c_join_418ad9,
node_a2c_consume_418b36.

Tests: assets 590/590 (dispose sets
exact, join signed branches incl.
negative ecx, consume threshold),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 9.0 GiB avail ·
after: 9.0 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 418a2c loop @418b68 +
tail @418bfb onward, 41890c body,
434900 kinds, session consumption.

## 5g363. Slice 547 results (418a2c loop/afterloop/final)

Loop @418b68: 40f698 ecx>=local_c
signed -> skip to 418ba9; else
44e708(esi) count test per round:
zero -> exit 418ba9; nonzero ->
418e08 inc ecx + 44e5a4 unlink,
ecx>=local_c signed -> exit.
Afterloop: count!=0 or 40be48
ax==0 -> dispose144 to 418bfb;
else byte180=orig_cl+1 store +
dispose144 + ret8. Final @418bfb:
44e830, store [edi+182]=[esp+28]
always; count144==0 -> ret8 ret0;
!=0 -> 443c5c(edx=4195dc) ret.
418a2c modelled head..final except
418b68 loop interior calls shared.
Modelled: node_a2c_loop_418b68,
node_a2c_afterloop_418ba9,
node_a2c_final_418bfb.

Tests: assets 591/591 (loop skip/
zero/reached iterations exact,
afterloop inc-store, final both),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 8.9 GiB avail ·
after: 9.0 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 418c36 arm (@418aa6
le path), 41890c/418e08 bodies,
434900 kinds, session consumption.

## 5g364. Slice 548 results (418a2c arm36 @418c36)

Entry (join le path): count144
first call ==0 -> store byte180=
orig cl, go final. Else sum=
res2+ret_ecx signed < local ->
dispose144 + byte180=orig-1.
Sum>=local -> delta2=local-ret:
>=4 signed -> dispose144 +
byte180=local low + 41890c call;
<4 -> unlink loop @418cab while
count144 signed > delta2.
All exits jmp 418bfb (final s547).
Modelled: node_a2c_arm36_418c36.
418a2c now modelled head..final
complete at seam level.

Tests: assets 592/592 (zero store
exact, sum-lt dec, delta-ge4,
loop unlinks=1, signed-sum edge),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 8.8 GiB avail ·
after: 9.0 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 41890c/418e08 bodies,
434900 kinds, session consumption
paths, 40ad04-adjacent @40ad44.

## 5g365. Slice 549 results (kind packet + 41890c head)

Kind packet @434900 head: kind byte
saved, 44fa50 init, 40acf0(kind),
40add0 frame, packet built (byte0
0x11, dword2=[obj], word6=kind,
frame dwords at +8/c/10); 433f38
==2 -> skip, !=2 -> 44c900 packet
(ebx=1, edx=0x14). Kind set gate:
dl in {c,1b,14,1f} -> ebx=0x64
path 4349b2. 41890c head: 434df8
ax==0 / 40be48 ax==0 -> exits
4189b0; count186 first >0x1e signed
-> loop while count>0xa signed
unlink 44e5a4, exit 418965.
Modelled: kind_packet_gate_434900,
kind_set_gate_43499e,
node_41890c_head_41890c.

Tests: assets 593/593 (packet
fields exact both branches, kind
set 4 in + fallthrough, 41890c
gates incl. count==0x1e boundary
+ signed negative), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 9.2 GiB avail ·
after: 10 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 434900 past 4349c7,
41890c past 418965 scan, 418e08
body, session consumption paths.

## 5g366. Slice 550 results (41890c scan complete)

Scan @418965: head [ecx+18e] null ->
miss path; per node cmp saved bl
vs byte[data+0], match -> 40f698(
data+2) ret, miss -> 40f698 miss
form (ebx=0xa) + 44e310 insert at
+186 ret. Gate @4189b8: 434df8/
40be48 zero exits else dispose186.
Byte scan @4189e0: same chain
walk, found ret data+2 else 0.
41890c modelled head..scan end
to end at seam level.
Modelled: node_41890c_scan_418965,
node_4189b8_gate_4189b8,
node_scan_byte_4189e0.

Tests: assets 594/594 (found exact
steps/index, miss insert ret,
gate dispositions, byte-scan
data+2 ret), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10 GiB avail ·
after: 10 GiB avail ✓ (run_suites.sh)
CHECKPOINT: slices 541-550
committed+pushed.
UNVERIFIED: 434900 past 4349c7,
418e08 body, session consumption
paths, 40ad44 neighbour getter.

## 5g367. Slice 551 results (kind submit + 418e08 dispatch)

Submit @4349c7: ebx=0x64 in-set /
0 fallthrough, edx=packet call
418db8 ret8-stack-clean ret4.
Post packet @4349d4: byte 0x1a +
rep-movs 0x1e bytes (7 dwords + 2
bytes) from entry eax, 44c900
(edx=0x20). 418e08 dispatch on
word[edx]: ==6 -> 403ce0+40f680;
==0xe -> 40f680(edx+0xa); <6 ==4
-> table adds at 45e76a/45e77a to
words +4/+6; other -> exit ret.
Modelled: kind_submit_4349c7,
kind_post_packet_4349d4,
node_418e08_dispatch_418e08.
434900 modelled head..submit.

Tests: assets 595/595 (submit ebx
both modes, post packet copy len,
dispatch all word classes incl.
mask + word-add wraps), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 9 GiB avail ·
after: 10 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 418db8 body, 403ce0/
40f680 bodies, session paths.

## 5g368. Slice 552 results (submit 418db8 + find-key)

Submit @418db8: ebx!=0 -> tick
444d10 + ebx stored [obj+19a];
always 44e310 insert at obj+16c
(ebx=0xe) + 443c5c register
(edx=4195dc, ret passthrough).
Head174 getter @418dec: [obj+174]
nonnull -> deref ret; null ->
[obj+14c] fallback, null -> 0.
Find-key @403ce0: walk [obj+c]
chain cmp key vs [data]; match ->
40f7d0(data+4) ret; null/exhaust
-> ret0.
Modelled: node_submit_418db8,
node_head174_418dec,
node_find_key_403ce0.

Tests: assets 596/596 (tick stamp
exact + skip, insert/timer args,
head fallback 3 paths, find-key
found/miss steps), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10 GiB avail ·
after: 10 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 403ce0 caller @403d08
body, 40f698/40f7d0 bodies,
session consumption paths.

## 5g369. Slice 553 results (caller 403d08 + alloc14)

Caller @403d08: sublist count !=2
-> ret0; ==2 -> 403ce0 find gate
zero -> ret0; head [esi+c] walk:
key match advances, mismatch ->
40f698(edi) ret,
exhaust/null -> ret0. Alloc14
@403d54: 44dc6c(1, 0x14) null ->
44abe0 error (0x2710, [463918])
ret0; ok -> stores at +0/+4/+8/
+c/+10 (eax,edx,ebx,ecx,stack)
ret4. Alloc20 head @403da0:
44dc20(0x14) null -> 403dcc.
Modelled: node_caller403d08,
node_alloc14_403d54,
node_alloc20_head_403da0.

Tests: assets 597/597 (caller 5
branches, alloc stores exact +
error args, alloc20 head both),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 9.1 GiB avail ·
after: 9.5 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 403da0 copy body,
40f698 body, session consumption.

## 5g370. Slice 554 results (alloc20 copy + copy8 + getters)

Alloc20 full @403da0: null ->
ret0 pops; ok -> rep movsd 5
dwords (20 bytes, movsb tail 0)
from entry obj, ret=alloc ptr.
Copy8 @40f698: rep movsd 2 dwords
(8 bytes) edx->eax frame, ret=dst.
Point-eq @40f6c0: words at +4/+6
of both points equal -> ret1 else
ret0 (word compares). Vec getters:
word@1c passthrough, const
0x46391c, add 0x26.
Modelled: node_alloc20_full_403da0,
node_copy8_40f698,
node_point_eq_40f6c0,
node_vec_word1c_403dd0,
node_const_46391c_403dd8,
node_add26_403de0.

Tests: assets 598/598 (null/ok
copy exact, copy8 dwords, point-eq
both mismatch stages + masks,
getters), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
RAM before engine: 10 GiB avail ·
after: 10 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 403de4 finder body,
40f850 body, session consumption.

## 5g371. Slice 555 results (find-chain + gates + dist2 recheck)

Find-chain @403de4: walk [obj+c]
chain, dword cmp key0 vs [data+0];
match -> 40f850 dist2 ret; null/
exhaust -> ret0. Double-deref
@403e14: [[obj+c]] then [that], no
checks. Word22 gate @403e20 seam:
word22!=0 -> ret0; field3a!=0 ->
416cd4 mask ax==0 -> exit 403e92;
else continue 403e47. Dist2
@40f850 fresh disasm re-verified
vs slice198 model, no change.
Modelled: node_find_chain_403de4,
node_double_deref_403e14,
node_word22_gate_403e20,
dist2_recheck_40f850.

Tests: assets 599/599 (find found/
miss incl. dword-vs-word-mask
discriminator, double-deref steps,
word22 gate 4 paths, dist2 zx pin
(0x10003,0)-(0,0)=9), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 9 GiB avail ·
after: 9 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 403e47 onward,
40f698-derived helpers beyond
copy8, session consumption paths.

## 5g372. Slice 556 results (word22 tail + magic gate)

Word22 tail @403e47: field3e==0 ->
ret1; 416734==0 -> ret0; field3e
unsigned<0x17 -> sete vs 41cc10
word, >=0x17 -> sete vs 41cc90
word (ax). Magic gate @403e98:
bswap16(low word)==0x4558 (input
low 0x5845) -> 404ab0 call ret;
zero/mismatch -> ret0. Fnptr walk
@403ed0: [463924] chain, call each
node fnptr, ret last (input if
glob null).
Modelled: node_word22_tail_403e47,
node_magic_gate_403e98,
node_walk_fnptr_403ed0.
403e20 function now modelled
head..tail complete.

Tests: assets 600/600 (tail 4
paths incl. 0x17 boundary source
selection, magic match/mismatch/
upper-bits, walk last-ret),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10 GiB avail ·
after: 9.6 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 403e92 arm body,
404ab0 body, session consumption.

## 5g373. Slice 557 results (epilogue + dispatch rechecks)

403e92 is just the shared pops-ret
epilogue of FUN_403e20 (entries:
mov eax,1 zero-field path and
mask-zero je), eax passthrough.
404ab0 fresh head disasm matches
slice394 type_dispatch model:
al gates 0x41/0x50, bswap16
compare chain head 454c/524d/
5745/4558/434f, 44e91c wrap.
Both census-only, no behaviour
change.
Modelled: word22_epilogue_recheck_403e92,
type_dispatch_recheck_404ab0.

Tests: assets 601/601 (census
dicts exact, dispatch probes
al_gate/code/null branches),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 9.3 GiB avail ·
after: 9.1 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 403f1c fn body,
session consumption paths,
434900-kind callees (418db8 done
s552; 44c900 packet fate open).

## 5g374. Slice 558 results (buf grow @403f1c seams)

Head: frame copy 12B, word sums
from globals 46398c/46398e (low16
merges into eax/edx), doubled into
word[obj+a] (low16 store);
alloc size = sar16([obj+8]);
44dc6c null -> clear word+a ret0,
ok -> store [obj]=alloc. Tail:
frame si word==0 -> [obj+4]=alloc,
word[obj+8]=0 ret1; !=0 -> byte-
count copy + 44dc8c grow ret1.
Modelled: node_buf_head_403f1c,
node_buf_tail_403faf.

Tests: assets 602/602 (word-a sum
0x65 exact, sar negative alloc
size -32768, null clear, tail
stores both paths), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 9.1 GiB avail ·
after: 9.3 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 403f1c copy byte-count
arithmetic detail, 44dc8c grow
body, session consumption paths.

## 5g375. Slice 559 results (globals init @403fc4)

Word-store initializer over
0x463930-0x46395e (22 words to
seam 40408e): dx from [46398c]
merged into edx low16; FFFF/0/1
constants; neg(edx) low word to
463936, neg-1 to 463930, neg+1 to
46393c, edx-1 low to 46394e.
Modelled: node_globals_init_403fc4
(words map + merged/neg values).

Tests: assets 603/603 (merged
0x12340010, neg words FFF0/FFEF/
FFF1/000F exact, zero-input edges,
22-word count), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 9.4 GiB avail ·
after: 9.2 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 403fc4 past 40408e,
44dc8c grow body, session paths.

## 5g376. Slice 560 results (globals tail + submit wraps)

Globals tail @40408e: [463956]=0,
[46395a]=(edx1+1)low ret=edx1+1
epilogue. Deref tail @4040a4:
[deref] jmp 44dc8c passthrough.
Submit wraps @4040ac/@4040f4:
byte-store 1 to stack arg, call
44add0 (first only), stacked args
-> 4041a4 ret (ret4/ret3 cleans).
Fnptr gate @404138: [463964] call
ax==0 -> passthrough ret; !=0 ->
44ae08([463960]) ret1.
Modelled: node_globals_tail_40408e,
node_deref_tail_4040a4,
node_submit_wrap_4040ac,
node_submit_wrap2_4040f4,
node_fnptr_gate_404138.

Tests: assets 604/604 (tail words/
ret exact, deref tail exact, wrap
rets+steps, fnptr gate word-mask
passthrough), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
RAM before engine: 9.0 GiB avail ·
after: 9.1 GiB avail ✓ (run_suites.sh)
CHECKPOINT: slices 551-560
committed+pushed.
UNVERIFIED: 4041a4 submit body,
44dc8c grow body, session paths.

## 5g377. Slice 561 results (submit head + poison-free + strdup)

Submit head @4041a4 to seam
404246: stores eax->463988,
dx->word46398c, arg byte->
463990, ebx->word46398e, ah bit0
setne -> byte463991; zero buffer
463970..463986; 403f1c x2 (args
463970/46397c); 403fc4 call.
Poison free @44dc8c: byte=0x55
then IAT [4731f0] call, ret
passthrough (true free, despite
older step-name 'grow' in s558).
Strdup @44dc9c: scasb len+1 alloc
44dc20, null->0, else pair-copy
until 0 byte, ret alloc.
Modelled: node_submit_head_4041a4,
heap_free_poison_44dc8c,
node_strdup_44dc9c.

Tests: assets 605/605 (submit
stores exact incl ah bit, poison
free exact, strdup sizes/null),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 8.2 GiB avail ·
after: 8.7 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 4041a4 past 404246,
session consumption paths,
44c900 packet fate.

## 5g378. Slice 562 results (submit mid + late gate)

Mid @404246: hiword sar compares
(glob976 vs glob978-1 signed) gate
403f1c grow; append node (field4
+=4, store deref, word8 inc);
byte addr = movsx(word) + sar-
product + [463988], store kind
byte. Late gate @4042cf seam
404347: edi/44ae30 may set bx=1;
buf4==buf0 or bx!=0 exits 40438f;
flag991==0 unsigned -> 404347;
kind==0xfe + stack bit1 -> store
byte990=1 -> 404347; kind fe bit
clear -> bx/local_c=1 exit.
Modelled: node_submit_mid_404246,
node_submit_gate_4042cf.

Tests: assets 606/606 (grow gate
both senses, byte addr 0xFF6 exact
incl movsx negative, gate all
exits incl fe/bit1), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 8.3 GiB avail ·
after: 8.4 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 4041a4 past 404347,
44ae30 body, session paths.

## 5g379. Slice 563 results (submit walk/final + append)

Kind add @40433d: byte990 =
kind+flag991 (byte wrap) ->
walk. Walk @404347: per node
404420 ax!=0 -> swap buffers
[46396c]<->[463968] jmp gate
4042e6; exhaust -> same swap.
Final @40438f: free both bufs
44dc8c, store kind byte via arg
ptr, ret1 iff bx word!=0 and
local_c word==0 else ret0.
Append-byte @4043d0: sar hiword
grow gate (403f1c), append node,
byte addr movsx+sar-product+
[463988], store dl.
Modelled: node_kind_add_40433d,
node_submit_walk_404347,
node_submit_final_40438f,
node_append_byte_4043d0.
4041a4 modelled head..final.

Tests: assets 607/607 (kind add
wrap, walk nonzero/exhaust,
final ret1 exact dict, append
grow boundary + addr 0xFF6),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 8.9 GiB avail ·
after: 9.6 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 404420 body, 44ae30
body, session consumption paths.

## 5g380. Slice 564 results (404420 head + point-eq)

Addr @404420: sar-hiword(deref0)
times sar-hiword([46398a]) plus
[463988] plus movsx(word0),
stored local [esp+18].
Fnptr gate @404458: ebx null ->
bounds 404473; fnptr call ax
word zero -> bounds; ax nonzero
-> ret1 (jmp 4045c3).
Bounds @404473: signed word sums
x/y vs maxes [46398c]/[46398e]
(neg or >=max -> exit 4045b4);
esi absent or x/y word mismatch
-> 40451f arm; both match ->
eax=1 ret fallthrough.
44ae30 recheck vs slice-198 model:
null-arg error callee 453ff7,
codes 0x43/0x44, compares words
0 and 2.
Modelled: node_404420_addr_404420,
node_404420_gate_404420,
node_404420_bounds_404420,
point_eq_recheck_44ae30.

Tests: assets 608/608 (addr 0xFF6
incl movsx negative, gate three
branches, bounds neg/ge-max
equality/mismatch/absent, recheck
exact dict, point-eq probes),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
RAM before engine: 9.3 GiB avail ·
after: 9.3 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 404420 past bounds
(40451f byte-check arm, 4045b4
exit arm, 4045c3 epilogue), 453ff7
error body, session consumption.

## 5g381. Slice 565 results (404420 arm + advance)

Arm @40451f: byte at movsx+head
addr ja (unsigned) -> next iter;
ecx fnptr call ax word!=0 -> next
iter; else append to [463968] buf
(grow gate sar hiwords via 403f1c,
field4+=4 store, word8 inc, byte
store kind), fallthrough advance.
Advance @4045b4: edi+=1 edx+=6
cmp 8 jl loop 40447a; else eax=0
epilogue ret0 @4045c3. Loop is
8 table entries step 6 bytes;
match/fnptr paths ret1 early.
Modelled: node_404420_arm51f_40451f,
node_404420_advance_4045b4.
404420 now modelled head..ret.

Tests: assets 609/609 (byte nonzero
exact steps, byte masked 0x100,
ecx fnptr word test incl 0x10000,
append grow boundary + addr 0xFF6,
advance next/exit ret0 exact),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 9.2 GiB avail ·
after: 9.3 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 453ff7 error body,
session consumption paths,
44c900 packet fate.

## 5g382. Slice 566 results (error gate + pool alloc)

Error gate @453ff7 (9 callers):
eax!=0 plain ret passthrough;
eax==0 push ecx/ebx/edx/45dac0/
462464 call 452daf, add esp,14,
jmp 458bd0 (no return).
Pool init @454020 (caller 454052):
44ab90(4627f4,45daec) -> [4728e8],
word[4627f0]=1, ret result.
Pool alloc @454044 (3 callers):
lazy init if word==0; size clamp
unsigned >=0x32 else 0x32; alloc
size+0x19 via 44dc20; null ->
44abe0 err 0x2710 ret0; ok layout
fields +0x10=0 +c=size +4/+0=buf
(+0x18) +8=size +0x14=buf+size-1.
Free stub @4540a4 jmp 44dc8c.
Modelled: error_gate_453ff7,
pool_init_454020, pool_alloc_454044,
pool_free_stub_4540a4.

Tests: assets 610/610 (gate both
branches exact incl consts/regs,
init exact dict, alloc clamp/
unsigned-no-clamp/layout fields
exact/null error 2710, stub exact),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 9.0 GiB avail ·
after: 9.0 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 452daf reporter body,
458bd0 landing, 4540ac reader fn,
session consumption paths.

## 5g383. Slice 567 results (reporter fwd + exit stub)

Reporter fwd @452daf: pushes +
sub4; lea va_list at entry arg3;
edx=arg2 fmt, eax=arg1 FILE; call
455fd5; plain ret passthrough.
Reporter init @452dd0: 44ab90(
462774,45dab0) -> [4726fc]; xor
eax ret0 always.
Exit stub @458bd0 (453ff7 jmp
target): call [46296c] fnptr;
45a0cb(eax=45dcd8, edx=ff); ret
passthrough.
Modelled: reporter_fwd_452daf,
reporter_init_452dd0,
exit_stub_458bd0.

Tests: assets 611/611 (fwd file/
fmt/va_list/ret exact+steps exact,
init exact dict ret0, stub exact
dict consts), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
RAM before engine: 9.0 GiB avail ·
after: 9.2 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 455fd5 print body,
45a0cb exit body, 452dec mode
dispatch fn, 4540ac reader fn.

## 5g384. Slice 568 results (mode dispatch 452dec)

Dispatch @452dec: ebx=eax filename;
word[4627a4]==0 -> store 1 THEN
call 452dd0 init. Mode byte[edx]
unsigned vs 0x72 jb/jbe: 'r' ->
452e58 ret passthrough; 'w' ->
edx flag 0x7d00 if byte1=='f' else
0, call 4530d4 passthrough; 'a'
(<0x72 ==0x61) -> ret0 NO error;
else error 0x2719 via 44abe0 ret0.
Modelled: mode_dispatch_452dec.

Tests: assets 612/612 (r/w+flag
both, a no-error pin, bad bytes
0x60/62/71/73/78/00/F2 unsigned,
init store-before-call order),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 8.7 GiB avail ·
after: 8.7 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 452e58 read-open body,
4530d4 write-open body, 4540ac
reader fn, session consumption.

## 5g385. Slice 569 results (read-open 452e58)

Read-open @452e58: alloc 453af0
null -> err1 ret0; fopen 44e02e
(45dab8) null -> err2715; buf
44dc20(0x1000) null -> err2710 +
fclose ret0. Header read16: ret!=1
or magic!=0x304b4c42 (BLK0) ->
close 453214 err2717 ret0.
Count!=0: seek + second read!=1
-> err2717; loop while field1c>0:
record read/insert 44e310 fail ->
err2717, else field1c-=0xa; done
ret FILE ptr. Count==0: scan 16B
records until dword 0x20444e45
('END ') ret FILE; read fail ->
err2717, insert ax0 -> err2710.
Modelled: read_open_452e58.

Tests: assets 613/613 (alloc/fopen/
buf nulls, fread+magic fails,
second-read fail, loop success
2 iters + zero-field1c skip,
record ax0/fread fails, exhausted,
scan END/insert-fail/read-fail),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 8.6 GiB avail ·
after: 8.8 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 4530d4 write-open body,
4540ac reader fn, 455cf6 repack
callee, session consumption.

## 5g386. Slice 570 results (write-open 4530d4)

Write-open @4530d4: ecx=eax
filename edi=edx flag; alloc
453af0 null -> err1 jmp cleanup;
fopen 44e02e (45dabc) null ->
err2715. Flag!=0: seek 457c5e
(100,flag,0) ret!=0 -> err5 ret0;
flag0 skips seek. Buf 44dc6c
(0x40,4) null -> err2710+fclose.
Byte[+38]=2, zero esp via 44fa50,
header dword 0x304b4c42 + word
0xa at +4, write16 4521f5 ret!=1
-> close err2716 ret0; ok eax=esi
cleanup ret FILE ptr.
Modelled: write_open_4530d4.

Tests: assets 614/614 (alloc/fopen
nulls, seek fail err5 + seek-ok
steps, flag0 seek-skip pin, buf
null fclose, header fail 2716,
done ret alloc), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 8.2 GiB avail ·
after: 8.7 GiB avail ✓ (run_suites.sh)
CHECKPOINT: slices 561-570
committed+pushed.
UNVERIFIED: 4540ac reader fn,
455cf6 repack callee, 457c5e seek
body, session consumption paths.

## 5g387. Slice 571 results (ring reader 4540ac)

Reader @4540ac: eax=pool ebx=
capacity ecx=out edx=dst. Cursor
== base -> err2718 ret44abe0.
Header: 2 bytes LE length (cursor
wrap-to-buf past end14), [eax+c]
+=2, optional [ecx]=len. Len>
capacity unsigned -> rewind
consumed-2 + cursor-2 (wrap to
end) err271e ret44abe0.
Copy: count10--, consumed+=len;
len0 -> ret0; else byte loop copy
with wrap, ret0. Success ret0,
errors ret 44abe0 result.
Modelled: read_buf_4540ac
(buf-relative offsets).

Tests: assets 615/615 (empty err,
copy wrap cursor/consumed/copied
exact, len0 header-out absent,
over-capacity + wrap-rewind,
src exhausted, LE b1 assembly),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 7.5 GiB avail ·
after: 7.6 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 45418c writer fn,
455cf6 repack callee, session
consumption paths, 44e310 insert.

## 5g388. Slice 572 results (ring writer + commit)

Writer @45418c: eax=pool ebx=len
edx=src. len+2 vs free[c] unsigned
jbe fit else err271e ret44abe0.
Fit: free-=len+2, count10++; header
bytes len-lo/hi to cursor field0
(adv wrap past end14); copy loop
exactly len bytes (dec-to--1 exit,
len0 copies none); xor ret0.
Commit @454224: free<2 unsigned
-> err271e ret44abe0; else
[4728e4]=cursor [4728e0]=0,
free-=2, cursor adv x2 wrap, ret0.
Modelled: write_buf_45418c,
write_commit_454224 (offsets).

Tests: assets 616/616 (over-cap,
fit exact written/free/count/cursor,
len0 header-only, wrap copy,
exhausted, hi-byte header 0x1234,
commit err/done/wrap), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 7.4 GiB avail ·
after: 5.4 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 455cf6 repack callee,
session consumption paths,
454284 next fn, 44e310 insert.

## 5g389. Slice 573 results (raw writer + hdr commit)

Raw writer @454284: len vs free[c]
unsigned jbe fit else err271e
ret44abe0. Fit: glob[4728e0]+=len,
free-=len, copy exactly len bytes
(dec-to--1; len0 none) adv wrap,
ret0. No header/count changes.
Header commit @4542e8: saved
cursor glob[4728e4]==0 -> err271c;
len glob[4728e0]==0 -> err271d
(both ret44abe0). Else write len
lo/hi at saved cursor (+1 adv
wrap), clear both globs, count10
++, ret0.
Modelled: write_raw_454284,
write_header_commit_4542e8.

Tests: assets 617/617 (raw over/
exact-fit/len0/wrap/exhausted,
commit no-cursor/no-len/done
written2+wrap+clear), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 4.9 GiB avail ·
after: 5.0 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 454374 next fn,
455cf6 repack callee, session
consumption paths, 44e310 insert.

## 5g390. Slice 574 results (rollback + pool getters)

Rollback @454374: no pending
([4728e4]==0) -> store glob0
unchanged, ret eax passthrough.
Pending: edx=glob+2, loop dec to
-1 (glob+2 bodies): free[c]++,
cursor field0 dec rewind (wrap to
end14 below buf); clear [4728e4],
[4728e0]=-1, ret eax. Lead's first
count formula was glob+3; test
caught it (expected glob+2).
Getters: free = [8]-[c] @4543bc,
count = [10] @4543c8. Reset
@4543cc: count10=0, cursors=buf,
free[c]=[8], ret=[8] value.
Modelled: rollback_454374,
pool_free_get_4543bc,
pool_count_get_4543c8,
pool_reset_4543cc.

Tests: assets 618/618 (skip-store,
rollback iters glob+2 exact incl
zero-glob wrap cursor, free getter
wrap, count exact, reset exact
dict), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
RAM before engine: 4.9 GiB avail ·
after: 5.4 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 4543e4 heap fn,
455cf6 repack callee, session
consumption paths, 44e310 insert.

## 5g391. Slice 575 results (heap free insert)

Free @4543e4: null ptr instant ret.
Lock [4626d0]. Cached node [4728ec]
hit when cached<=ptr<next (jb);
else head scan [462844]: node>ptr
skips found-test, ptr<next found,
next==0 tail found. Insert via
458c90, cache=found; if found<
[462848] and end[found+14]>
[46284c]: max-store (ret becomes
old [46284c] via eax load); clear
byte[472a64]; unlock [4626d8].
Modelled: heap_free_insert_4543e4.

Tests: assets 619/619 (null ret,
cached hit + max-update ret-old,
tail stop, mid found, node>ptr
skip, end-smaller skip ret458c90,
empty-chain guard), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 5.3 GiB avail ·
after: 5.4 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 458c90 insert body,
455cf6 repack callee, 454472 next
fn, session consumption paths.

## 5g392. Slice 576 results (heap free gates + link tail)

Insert @458c90 (seam at walk):
ptr0 -> exit; blk=ptr-4 size bit0
0 -> exit (double-free no-op);
next word bit0=1 (in-use) -> walk
seam 458cd2 (position finding,
UNVERIFIED debt). Next free:
coalesce size+=next, head[c]
update if next==head, unlink
next (prev+8/next+4 stores),
count1c--, to tail 458d4e.
Link tail: N-end==blk -> merge
into N (+head update), else
link blk between P/N count1c++;
tail: count18--, if blk<head[c]
and size>[10] store, if size>14
store. Ret eax incidental (None).
Modelled: heap_free_gates_458c90,
heap_link_tail_458d4e.

Tests: assets 620/620 (null/not-
inuse exits, walk seam branch,
coalesce merged/head/unlink exact,
merge head vs non-head, link
count/tail max stores), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 5.0 GiB avail ·
after: 5.5 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 458cd2-458d4e walk
(position finding), 455cf6 repack,
454472 next fn, session paths.

## 5g393. Slice 577 results (malloc core 458be8)

Desc layout grounded: [c]=head,
[10]=largest-track, [14]=max-track
cap, [18]=alloc count, [1c]=free
count, sentinel desc+20 ([28]=its
next). Malloc @458be8: size0 ->
ret0; +11 carry -> ret0; req=
max(16,(size+11)&~7); req>[14] ->
ret0. Scan from head (edi=[10])
or [28] (edi=0) when req<=[10]:
first block >=req (jbe); edi=max
track (sub/cmc trick); exhaust ->
[14]=edi ret0. Found: [10]=edi,
[18]++; remainder>=16 split (head=
remainder, links spliced) else
whole ([1c]--, unlink, head=prev);
mark bit0, ret blk+4.
Modelled: malloc_458be8.

Tests: assets 621/621 (zero/
overflow/too-big gates, no-fit
f14=max exact, split remainder/
links exact, whole unlink/head,
min16 request), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 5.3 GiB avail ·
after: 5.4 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 458cd2-458d4e walk,
455cf6 repack, 454472 next fn,
session consumption paths.

## 5g394. Slice 578 results (heap walk 458cd2)

Walk @458cd2 (desc s577): blk<head
-> stop head (prev-ja or f28-jb
check). blk>=head: blk<head.next
-> stop head.next; blk>last([24])
-> stop sentinel. Else avg =
[18]/([1c]+1) unsigned div; avg>=
[1c] -> proper scan. Else skip =
2avg if [18]-[1c]>[1c] else 0;
physical-step loop over layout
headers: free phys block (bit0=0)
stops, -1 header -> proper scan,
else step masked size, dec skip
jne. Proper scan @458d2d: first
node (head-cyclic incl sentinel)
with addr>blk (stride-3 jb checks
= sequential). Divisor wrap0 ->
undefined guard. Closes s576 seam:
458c90 now modelled gates..tail.
Modelled: heap_walk_458cd2.

Tests: assets 622/622 (head stops
both checks, headnext, last->
sentinel, avg-proper, skip0 phys
stop, multi-step phys, -1->proper,
div-zero guard), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 5.2 GiB avail ·
after: 5.2 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 455cf6 repack callee,
454472 next fn, session paths.

## 5g395. Slice 579 results (strdup2 454472)

Strdup2 @454472: strlen via repnz
scasb (ecx len+1 after not/dec/inc
idiom); alloc 4563a4(len+1); null
-> ret0. Copy: (len+1)>>2 dwords
rep movs + (len+1)&3 bytes rep
movs; ret alloc ptr. Distinct from
s561 44dc9c pair-copy variant by
allocator + movs shape.
Modelled: node_strdup2_454472.

Tests: assets 623/623 (sizes 3/1/5/8
with dword+byte splits exact, null
ret0, no-NUL guard), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 5.1 GiB avail ·
after: 5.3 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 455cf6 repack callee,
4544b7/4544d9 io thunks, session
consumption paths.

## 5g396. Slice 580 results (file tell 455cf6)

Tell @455cf6 (read-open scan
callee): lseek 458ff4(handle
[+10]) -> -1 je ret -1 (no unlock).
Lock [4626b8]; flush 451beb only if
byte[+c]&0x80 AND byte[+d]&0x10.
Buffer adjust when [+4]!=0: +[+4]
if [+d]&0x10 else -[+4]. Unlock
[4626bc], ret position.
Modelled: file_tell_455cf6.

Tests: assets 624/624 (lseek fail
exact steps/no-unlock, flush+add,
sub path, flush-needs-both pin,
zero-buffer skip), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 5.3 GiB avail ·
after: 5.4 GiB avail ✓ (run_suites.sh)
CHECKPOINT: slices 571-580
committed+pushed.
UNVERIFIED: 458ff4 lseek body,
451beb flush body, 4544b7/4544d9
io thunks, session consumption.

## 5g397. Slice 581 results (lseek wrapper 458ff4)

Lseek @458ff4: fd index -> handle
via table [472900]+idx*4; lock
[4626b8]; call 45b4b4(handle,0,0,
SEEK_CUR=1); ret -1 -> errno call
453fe8; unlock [4626bc] both paths;
ret result. Tell chain now fully
modelled 455cf6 -> 458ff4 -> 45b4b4
seam.
Modelled: lseek_cur_458ff4.

Tests: assets 625/625 (fail errno
step + ret -1, done exact steps,
handle passthrough), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 1.5 GiB avail ·
after: 1.5 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 45b4b4 syscall body,
451beb flush body, 453fe8 errno
body, session consumption paths.

## 5g398. Slice 582 results (flush 451beb + 455c0c)

Gate @451beb: eax==0 -> flush-all
456066 ret0; else jmp 455c0c.
Proper @455c0c: lock; flag[d] bit4
set = write mode: clear bit4,
flag[c] bit1 clear or buf8 null ->
done tail. Write loop 45623b:
ret-1 -> flag[c]|0x20 ebp=-1 done;
ret0 -> 45514d(0xc) same error;
ret>0 advance pending/cursor loop.
Read mode: buf8 null -> done;
flag[c]&=~0x10; flag[d] bit5 set ->
done; pending==0 -> done ret0;
seekback 455d47(-pending): -1 ->
flag error ebp=-1 else done.
Done tail: cursor0=buf8, bufcount4
=0, unlock, ret ebp (0/-1).
Modelled: fflush_gate_451beb,
fflush_455c0c. Tell chain flush
callee closed.

Tests: assets 626/626 (gate null/
nonnull exact, write done/partial/
-1/zero-errno/early-done pins,
read seekback ok/fail/bit5/bufnull/
pending0), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
RAM before engine: 11.5 GiB avail ·
after: 11.7 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 45623b write body,
455d47 seekback body, 45b4b4
syscall body, session paths.

## 5g399. Slice 583 results (low write 45623b)

Low write @45623b: fd-idx -> handle
via [472900] table; lock [4626b8];
flags 458f8a bit7 set -> lseek END
45b4b4(handle,0,0,2), -1 -> unlock +
453fe8 errno ret=eax. Hook [462728]
nonnull + query [4626fc]!=0 -> hook
write ret passthrough. Direct:
45b4a2(handle,buf,count,&written):
ret0 -> unlock+errno path; count==
written -> unlock ret written;
else 45514d(0xc) ret written.
Callee cleans 5 args ([esp]=written).
Modelled: write_low_45623b.

Tests: assets 627/627 (direct full,
lseek-ok full, lseek-fail errno,
hook passthrough, hook-query0
direct, write-zero errno, partial
errno12), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
RAM before engine: 10.9 GiB avail ·
after: 11.0 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 458f8a flags body,
45b4a2 write syscall body, 455d47
seekback body, session paths.

## 5g400. Slice 584 results (lseek rel 455d47)

Lseek rel @455d47: fd idx -> handle
via [472900] table; lock [4626b8];
call 45b4b4(handle,offset,0,whence)
(4 pushes: whence,0,offset,handle);
result kept in ebx/edx; unlock
[4626bc] BEFORE cmp; -1 -> 453fe8
errno; ret ebx passthrough (=-1 or
position). Generic sibling of s581
seek-cur (hardcoded 0/SEEK_CUR).
Modelled: lseek_rel_455d47.

Tests: assets 628/628 (done exact
steps + offset -5 masked/whence,
fail errno ret -1, ok no-errno,
zero-position ret), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10.9 GiB avail ·
after: 11.0 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 45b4b4 syscall body,
45b4a2 write syscall body, 458f8a
flags body, session paths.

## 5g401. Slice 585 results (IAT thunks resolved)

Thunks @45b4a2/@45b4b4 are single
jmp [IAT] stubs (6-byte stride
table @45b490+). PE import parse
(own scanner, sections verified):
45b4a2 -> [47356c] KERNEL32.
WriteFile (5-arg form from s583:
handle,buf,count,&written,NULL);
45b4b4 -> [473544] KERNEL32.
SetFilePointer (handle,offset-lo,
NULL high,whence). Both ret
passthrough. Bonus census: s561
poison-free slot [4731f0] resolves
KERNEL32.GlobalFree (step name
'free' in s561 model retained,
behavior identical).
Modelled: iat_writefile_45b4a2,
iat_setfilepointer_45b4b4.

Tests: assets 629/629 (both exact
dicts slot/import/steps/ret),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.7 GiB avail ·
after: 10.7 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 458f8a flags body,
4544b7/4544d9 io thunks, session
consumption paths.

## 5g402. Slice 586 results (stream flags 458f8a)

Flags getter @458f8a: fd>=count
[46297c] unsigned -> ret0. fd>3
signed -> table dword direct.
fd<=3: entry byte[+1] bit6 set ->
return as-is; else set bit6, call
458f49 init(fd): ret0 -> return
flags|0x4000; ret!=0 -> also bit5
(flags|0x6000). Table [4629d0].
Setter @458fdf: store value|0x4000
at table[fd], ret table base.
Modelled: stream_flags_458f8a,
stream_flags_set_458fdf.

Tests: assets 630/630 (oor incl
fd==count, direct fd4, already-
init, init-ok byte|0x40, init-fail
byte|0x60 exact rets, setter exact),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.9 GiB avail ·
after: 11.0 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 458f49 init body,
4544b7/4544d9 io thunks, 454501 fn,
session consumption paths.

## 5g403. Slice 587 results (stream init 458f49)

Init @458f49: fd -> handle via
[472900] table; lock [4626b8];
push handle call 45b58c; cmp eax,2
(FILE_TYPE_CHAR) je: unlock ret1;
else unlock xor ret0. Thunk
@45b58c jmp [4734fc] = KERNEL32.
GetFileType (own PE parse).
s586 caller semantics retained:
ret0 -> flags plain, ret1 ->
flags error bit (char-device
streams get the bit5 mark).
Modelled: stream_init_458f49,
iat_getfiletype_45b58c.

Tests: assets 631/631 (char ret1
steps tail, disk-1/pipe-3/-1 ret0,
thunk exact slot/import), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.6 GiB avail ·
after: 10.5 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 4544b7/4544d9 io
thunks, 454501 fn, session
consumption paths.

## 5g404. Slice 588 results (FILETIME fwd pair)

Fwd1 @4544b7: stack local8;
FileTimeToLocalFileTime [4734d0]
-> local (result discarded);
FileTimeToDosDateTime [4734cc]
(ebx,edx-arg,&local) ret eax.
Fwd2 @4544d9: DosDateTimeToFile
Time [4734c0] (ax-word,dx-word
zero-extended,&local) discarded;
LocalFileTimeToFileTime [473524]
(&local) ret eax. Slots resolved
by own PE parse (KERNEL32 x4).
Modelled: io_local_dos_4544b7,
io_dos_local_4544d9.

Tests: assets 632/632 (both exact
dicts incl word masks 0x5678/
0xEF01 + passthroughs), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.0 GiB avail ·
after: 9.9 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 454501 fn, session
consumption paths, 4543e4-adjacent
heap neighbours.

## 5g405. Slice 589 results (stat fill 454501)

Fill @454501 (straightline): dst
ecx=eax src esi=edx; time/date out
ptrs dst+16/+18, src FT at src+14
call 4544b7 (result discarded);
byte [src] -> [dst+15]; ebx=ff;
dword [src+20] -> [dst+1a];
call 444b74(dst+1e, edx=src+2c,
ebx=ff, eax=src+20 val); byte
[dst+11d]=0; ret 444b74 result.
Modelled: stat_fill_454501.

Tests: assets 633/633 (exact dict
stores/ptrs/ret, byte mask 0x1FF->
0xFF, ret passthrough), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.2 GiB avail ·
after: 10.3 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 444b74 callee body,
45453c lock fn, session paths.

## 5g406. Slice 590 results (acquire loop 45453c)

Acquire @45453c: loop cmp [ebx],0
jne test else [ebx]=0x80 store;
test [ebx],edi(edx mask) jne ret1
(eax=1); else call 45b598
FindNextFileA(esi,ebx): ret0 ->
pops ret0; ret!=0 -> loop (re-store
80 if cleared, retest same pass).
Lead pin initially expected 2 waits
on reinit path; binary acquires on
1st wait (store then test same
iteration) — pin corrected.
Thunk @45b598 jmp [4734dc] =
KERNEL32.FindNextFileA (own parse).
Modelled: lock_acquire_45453c,
iat_findnextfilea_45b598.

Tests: assets 634/634 (existing/
after-init held, after-wait
acquired incl reinit waits=1,
gave-up ret0, exhausted, thunk
exact), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
RAM before engine: 10.2 GiB avail ·
after: 10.2 GiB avail ✓ (run_suites.sh)
CHECKPOINT: slices 581-590
committed+pushed.
UNVERIFIED: 444b74 callee body,
45456a next fn, session paths.

## 5g407. Slice 591 results (bounded copy 444b74)

Copy @444b74 (s589 callee): eax=dst,
edx=src, ebx=count. Loop: dec ebx
je done; byte=[edx] test je done;
copy byte, inc dst/src. End stores
NUL at current dst, ret=dst. Copies
min(srclen,count-1) for count>=1;
count==0 wraps dec-first to copies-
until-NUL (faithful trap pinned).
s589 stat-fill passes ebx=0xff so
dst+1e gets <=254 bytes + NUL.
Modelled: strncpy_444b74.

Tests: assets 635/635 (count3 AB,
count5 src-NUL AB, count1 empty+0,
count4 ABC, count0 wrap AB, empty
src, mid-NUL trunc), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10.3 GiB avail ·
after: 10.4 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 45456a formatter body
(%n handler + conversion tail +
454909 parse), session paths,
44fa50 zero-fill callee.

## 5g408. Slice 592 results (formatter head 45456a)

Formatter @45456a (printf-style):
frame sub124; esi=ebx out-cell,
[esp+11c]=ecx emit callback,
[esp+100]=eax, zeroes [+114]/[+120],
edi=edx fmt, [+110]=0 count, ebp=4.
Scan @45463c: byte0 -> exit ret
[+110]; '%' (0x25) -> call 454909
parse (spec byte saved [+115]):
byte0 -> exit; 'n' (0x6e) -> %n
handler @4545dd (SEAM); else ->
conversion @454706 (SEAM). Ordinary
char: callback(&buf,char) per char.
Head-only slice; %n/conversion/
454909/454c47 bodies next slices.
Modelled: formatter_head_45456a.

Tests: assets 636/636 (empty ret7,
AB ordinary+end, %-empty end,
%-n seam, %-x conversion seam,
A%-n prefix chars), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10.1 GiB avail ·
after: 10.1 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 4545dd %n handler,
454706 conversion tail, 454909
parse, 454c47 helper, session paths.

## 5g409. Slice 593 results (%n handler 4545dd)

%n @4545dd: A=flags&20, C=&40,
D=&80 (ah), B=&10 @454673. Stores
count[+110] via out-cell [esi]:
A&D far dword (cell+8, les, es:
dword); A&~D near dword (cell+ebp,
target [cell-4]); ~A&B&D far WORD
ax; ~A&B&~D near word ax (C irrel
both paths); ~A~B&D far dword;
~A~B&~D near dword. Rule: word iff
B set and A clear; far iff D.
All paths jmp scan @45463c.
Modelled: percent_n_4545dd.

Tests: assets 637/637 (all 6 combos
exact cell/width/value incl C-
irrelevance discriminators 0x60/
0x50/0x40), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
RAM before engine: 10.3 GiB avail ·
after: 10.3 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 454706 conversion tail,
454909 parse, 454c47 helper,
session consumption paths.

## 5g410. Slice 594 results (spec parser 454909)

Parser @454909: pad defaults
[buf+16]=space [buf+17]=0; call
454a47 flags (SEAM). Width[+4]=0:
digits base10 accum; '*' takes arg
(cell+4): neg -> width=-v, flag|=8.
Prec[+8]=-1; '.' -> 0, then digits
accum or '*' arg (neg -> -1).
Length dispatch range tree:
'l'/'w' flag|=0x20 ret+1; 'h' |=0x10;
'L' |=0x40; 'F' |=0x80; 'N' |=0x40;
else ret as-is. Lead pin ret_index
for ".25hd" initially 3 (h consumed
-> index of d =4); test caught,
pin corrected vs binary. R1 audit
found REAL defect: '*' width test
only on FIRST byte (@45492f jl ->
454957; digit recheck @45494e jl ->
454982 skips star) — "5*d" keeps
width5, cell untouched, ret at '*'.
Model+pin fixed vs binary, delta
re-audit dispatched.
Modelled: spec_parse_454909.

Tests: assets 638/638 (width5,
12.3, star-neg width7+flag8+cell,
star-pos, prec star neg/pos, .25h
prec25 flag10 ret4, .d prec0, l/w
20, F 80, N/L 40, bare d, 5*d trap),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.2 GiB avail ·
after: 10.3 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 454a47 flags sub-parser,
454706 conversion tail, 454c47
helper, session consumption paths.

## 5g411. Slice 595 results (flags 454a47)

Flags @454a47: flags[buf+14]=0;
loop per char: '-' -> |=8; '#' ->
|=1; '+' -> (flags|4)&~2 (plus
clears space-flag); ' ' -> |=2
unless bit2 set (plus suppresses
space); '0' -> pad[buf+16]='0'
(replaces caller space default);
else ret ptr. Closes s594 seam:
spec parser now fully modelled
head..ret via this + s594.
Modelled: flags_parse_454a47.

Tests: assets 639/639 (- 8, # 1,
+ 4, "+ " suppressed 4, " +" 4,
" -#0" 0x0B pad30 idx4, 0-pad, bare,
"+-" 0x0C, double-space 2), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 9.9 GiB avail ·
after: 10.3 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 454706 conversion tail,
454c47 helper, session paths.

## 5g412. Slice 596 results (conversion head)

Conversion head @454706: call
454c47 (SEAM, ebx=ret); flag8
[+114]&8 jne 454769 skip pads;
pad[+116]!=20 jne skip. Pad loop:
width[+104] dec/store, signed jl
exit — emits width times (0 emits
0 after dec to -1). Prefix loop
@454769 emits [+117] bytes to NUL
via callback. Zero loop @45478b:
[+10c] dec-store, test old je
4547b5 (SEAM) else emit '0' — emits
initial count, field ends -1.
Modelled: conversion_head_454706.

Tests: assets 640/640 (flag8 skip
pads prefix ab zeros2, pad-x skip,
pad-space width3 pads3, width0,
width-1, prefix NUL trunc), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.2 GiB avail ·
after: 10.2 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 454c47 body, 4547b5
tail, session consumption paths.

## 5g413. Slice 597 results (convert dispatch head)

Dispatcher head @454c47: frame/regs
setup, conv=[buf+15], [buf+0c]=0.
Unsigned rb-tree jb/jbe groups:
fetch {X,u,x} @454c9e (long flag20
dword / short flag10 word /
plain dword; cell+4; flags&=0xf9);
signed {d,i} -> prec gate direct
(no fetch); all else (incl 'o'
range trap via cmp78 fail) skip
both. Prec gate @454ce1: prec!=-1
-> pad[+16]=space. Then second
dispatch @454ceb SEAM.
Modelled: convert_dispatch_head_454c47.

Tests: assets 641/641 (x long
fetch flags&f9, u short prec5 pad
reset, X plain, d signed nofetch,
i signed prec9, o/s/q skip, flags
0x26->0x20 + 0x06->0x00 f9 pins), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.5 GiB avail ·
after: 10.6 GiB avail ✓ (run_suites.sh)
R1 audit: pin-gap BLOCKING (flags&f9
exists no fixture set bits 0x06);
pins added, delta re-audit sent.
UNVERIFIED: 454ceb second dispatch
bodies, 4547b5 tail, session paths.

## 5g414. Slice 598 results (conversion tail)

Tail @4547b5: flag8 or pad==space
skips right-pad loop (width dec/
store signed jl, emits width pads;
field ends -1). Emit @4547fd:
's'/'S' string (wide step2 if
flags&20 else step1) or generic
step1 — [+108] dec-store test-old
loops emit initial count bytes,
field ends -1. Left-adjust tail
@4548a7: flag8 + width>0 signed
gate, space loop emits width
spaces (ends -1); else jmp scan.
Formatter conversion path now
modelled head..scan except 454c47
second-dispatch bodies.
Modelled: conversion_tail_4547b5.

Tests: assets 642/642 (rightpad2
generic ABC, wide-s step2 AB +
left2, plain-S, width0/-1 left-gate,
left3 spaces), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10.2 GiB avail ·
after: 10.5 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 454ceb second dispatch
bodies, session consumption paths.

## 5g415. Slice 599 results (second dispatch)

Dispatch @454ceb (ebx=10 radix
preset): unsigned jb/jbe tree on
conv byte routes: e/G/g->454dd8
float-exp; f/F->454da6 float;
o->454dee; p/P->454f92 pointer;
s/S->454e83 string; u->454f6f;
x/X->454f4c hex; d/i->454e32
signed; c->455029 char; default
455055. Trap: 'E' (0x45) falls
through cmp47-fail to DEFAULT
(not float) — pinned. Bodies
remain seams.
Modelled: second_dispatch_454ceb.

Tests: assets 643/643 (all 16
mapped chars exact body + E/h/t/q/
Q/a defaults), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10.5 GiB avail ·
after: 10.7 GiB avail ✓ (run_suites.sh)
UNVERIFIED: dispatch bodies
(454dd8/454da6/454dee/454f92/
454e83/454f6f/454f4c/454e32/
455029/455055), session paths.

## 5g416. Slice 600 results (signed body)

Signed @454e32: flags&20 tested
first: long -> cell+4 dword arg,
call 458ea6 (shared long/short
converter), jmp 454e0c common tail.
flags&10 short: cell+4, arg =
movsx WORD (sign-extended eax),
same 458ea6. Plain: cell+4 dword,
call 458e0a. Long wins when both
bits set. Converter bodies +
454e0c tail are seams.
Modelled: signed_body_454e32.

Tests: assets 644/644 (long dword
ea6, short sx 0x8000->0xFFFF8000,
short 0x7FFF, plain e0a, both-bits
long wins), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
RAM before engine: 10.5 GiB avail ·
after: 10.4 GiB avail ✓ (run_suites.sh)
CHECKPOINT: slices 591-600
committed+pushed.
UNVERIFIED: 458ea6/458e0a converters,
454e0c common tail, other dispatch
bodies, session consumption paths.

## 5g417. Slice 601 results (common tail)

Tail @454e0c: prec[+8]!=0 jne skip;
prec==0: first output byte [edi]
cmp '0' jne skip; =='0' -> [es:ecx]
=0 NUL store (zero value suppressed
to empty at prec0). Then ebx=-1,
call 454aa6 strlen, jmp 45507e
post SEAM. Ret passthrough.
Modelled: common_tail_454e0c.

Tests: assets 645/645 (prec0+'0'
suppressed ret, prec0+'5' skip,
prec5 skip, prec-1 skip, prec0+0
skip), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
RAM before engine: 10.3 GiB avail ·
after: 10.5 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 45507e post tail,
458ea6/458e0a converters, octal
body 454dee, session paths.

## 5g418. Slice 602 results (octal body)

Octal @454dee: ebx=8 radix;
flags&1 ('#') -> [edi]='0' inc edi
(leading zero); then edx=edi'
eax=ebp call 458ea6; fallthrough
common tail @454e0c (s601). ebp arg
register at entry is a seam (fetch
stage modelled s597 for fetch
group; octal entry value param).
Modelled: octal_body_454dee.

Tests: assets 646/646 (# prefix
edi+1 radix8 ret, no-# unchanged,
0xFE no-prefix, 0x03 prefix),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
RAM before engine: 10.4 GiB avail ·
after: 10.5 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 45507e post tail,
458ea6 converter body, remaining
dispatch bodies, session paths.

## 5g419. Slice 603 results (post tail)

Post @45507e: [esp]==0 je skip
sign block. Else first char '-':
prefix[buf+17]='-', len--; flags&2
space prefix; flags&4 plus prefix;
prefix path zeroes [buf+18]. Len
vs [+8] signed: len>field ->
[+8]=len; else [+c]=field-len.
Pad '*' [+16]: prefix cleared,
flags&=f9. Len adjust: [+8]==-1
or len<field (conv!='c') ->
[+8]=len. Then prefix strlen +
[+8] + [+c] sum SEAM (width tail).
Modelled: post_tail_45507e.

Tests: assets 647/647 (esp0 skip,
minus prefix len3, space prefix
fc3, plus prefix, no-prefix, pad-
star clear+total6, lenfield-1
signed-gt store), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10.3 GiB avail ·
after: 10.5 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 45511f width tail,
458ea6/458e0a converters, hex/
unsigned/pointer/char/string/
float bodies, session paths.

## 5g420. Slice 604 results (width tail)

Width tail @45511f: total =
prefixlen + [+8] + [+c] (each add
wraps 32-bit); remaining = [+4]
width - total; [+4]=remaining
store; eax=ecx converted-string
ptr; frame teardown ret. Closes
454c47 frame (dispatch head s597,
routing s599, signed s600, octal
s602, tails s601/s603; other
bodies + converters seams).
Modelled: width_tail_45511f.

Tests: assets 648/648 (total6
remain4 ret ptr, negative remain
0xFFFFFFFD, zero, wrap total1),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
RAM before engine: 9.3 GiB avail ·
after: 9.6 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 458ea6/458e0a converter
bodies, hex/unsigned/pointer/char/
string/float bodies, session paths.

## 5g421. Slice 605 results (char/default)

Char @455029: cell+4 fetch arg byte;
[edi]=byte [edi+1]=0; len[+8]=1;
flags&=f9; [esp]=0; eax=1; jmp post.
Default @455055: width[+4]=0;
[edi]=conv[+15] char; [edi+1]=0;
len=1; flags&=f9; [esp]=0; eax=1;
fallthrough post. Both skip sign
block ([esp]=0). Probe evidence
from s603 disasm @455029-7e.
Modelled: char_default_bodies_455029.

Tests: assets 649/649 (char A cell+4
width kept flags F9, default % width
0 cell kept, byte mask, flags06->0),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 9.6 GiB avail ·
after: 9.4 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 458ea6/458e0a converters,
hex/unsigned/pointer/string/float
bodies, session consumption paths.

## 5g422. Slice 606 results (hex/unsigned)

Hex @454f4c: '#' flag + value!=0 ->
prefix [buf+17]='0' [buf+18]=conv
[buf+19]=0; ebx=0x10 radix. Shared
unsigned @454f6f: call 458e5c
(unsigned converter SEAM) with
ebp value; conv=='X' -> uppercase
pass 455130 SEAM; jmp common tail.
Unsigned radix = dispatch preset
ebx=10 @454cee.
Modelled: hex_unsigned_head_454f4c.

Tests: assets 650/650 (x # nonzero
prefix 0x radix16, X prefix+upper,
zero no-prefix, no-# no-prefix,
unsigned radix10), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 9.1 GiB avail ·
after: 9.2 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 458e5c converter body,
455130 uppercase body, pointer/
string/float bodies, session paths.

## 5g423. Slice 607 results (pointer body)

Pointer @454f92: width[+4]==0 ->
default 13 far (flags&80) / 8 near;
flags&=f9. Fetch arg1 dword (cell+4).
Far: fetch arg2 word seg (&FFFF),
call 454aed seg at edi width4, then
[edi+4]=':' and call 454aed offset
ebp at edi+5 width8. Near: single
call offset width8. Conv 'P' (0x50)
-> uppercase 455130 SEAM; jmp post
sign block 454e1f (skips prec0
suppress). RAM watch: slab checked
s607 (767MB total healthy).
Modelled: pointer_body_454f92.

Tests: assets 651/651 (near w8 1call,
far w13 seg mask colon 2calls upper,
width keep5, flags86->80), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 8.5 GiB avail ·
after: 8.4 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 454aed hexword body,
455130 uppercase, string/float
bodies, converters, session paths.

## 5g424. Slice 608 results (string body)

String @454e83: far flag80 fetch8
(off,seg word); both-zero -> ds +
default buffer [esp+4]; else es=seg.
Near (40 or plain): cell+4 ptr;
null -> ds/default. flags&=f9,
[esp]=0. 'S': wide (flags20) first
word char ecx+=2 / plain first byte
ecx+=1 -> post. 's': wide len via
454aca; narrow strlen prec-limit
via 454e28. 454aca body SEAM.
Modelled: string_body_454e83.

Tests: assets 652/652 (far wide
seg+off cell+8 flagsA0 len7, far
null default narrow len5, near40
ptr, plain null default, S wide
firstchar+2, S plain +1 eax, far
off-only/seg-only, flagsA6->A0),
engine 66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 8.9 GiB avail ·
after: 9.2 GiB avail ✓ (run_suites.sh)
R1 audit: 2 pin-gaps BLOCKING (far
off!=0/seg==0 unpinned; flags bits
0x06 unset); pins added, delta sent.
UNVERIFIED: 454aca wide-len body,
454aed/455130 helpers, float
bodies, converters, session paths.

## 5g425. Slice 609 results (wide-len/hexword)

Widelen @454aca: loop word load,
ptr+=2; word0 -> done ret count;
count==limit (cmp je) -> done;
else count++. Ret min(wcslen,
limit) (-1 limit never equal).
Hexword @454aed: call 458e0a hex
SEAM digits, strlen, copy-back
right-justify into width field,
leading-zero fill, NUL at width.
Assumes len<=width (seg4/off8
call sites; longer overflows in
binary — declared out of scope).
Modelled: widelen_454aca,
hexword_454aed.

Tests: assets 653/653 (wlen2,
limit1, limit0, empty, exact2;
00AB, full8, full4, empty0000),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
RAM before engine: 8.8 GiB avail ·
after: 10.2 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 455130 uppercase body,
float bodies, 458e5c/458ea6/458e0a
converter bodies, session paths.

## 5g426. Slice 610 results (uppercase pass)

Uppercase @455130: edx=eax buf;
loop byte==0 done; al=byte call
453d1e (toupper SEAM) store result
byte back; edx++ loop. In-place
until NUL. Callers: %X hex (s606),
%P pointer (s607).
Modelled: uppercase_pass_455130.

Tests: assets 654/654 (ab->AB stop
at NUL count2, empty, unterminated
list, result mask 0x141->A), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.4 GiB avail ·
after: 10.4 GiB avail ✓ (run_suites.sh)
CHECKPOINT: slices 601-610
committed+pushed.
UNVERIFIED: 453d1e toupper body,
float bodies, converter bodies
458e5c/458ea6/458e0a, session paths.

## 5g427. Slice 611 results (toupper)

Toupper @453d1e: cmp eax,0x61 jl
ret; cmp eax,0x7a jg ret; sub eax,
0x20; ret. Signed compares on full
eax (negatives passthrough). Closes
s610 seam: uppercase pass now fully
modelled (455130 + 453d1e).
Modelled: toupper_453d1e.

Tests: assets 655/655 (a->A, z->Z,
0x60/0x7B passthrough bounds, A/0
passthrough, -1 passthrough),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
RAM before engine: 10.5 GiB avail ·
after: 10.5 GiB avail ✓ (run_suites.sh)
UNVERIFIED: float bodies, converter
bodies 458e5c/458ea6/458e0a,
session consumption paths.

## 5g428. Slice 612 results (plain converter)

Plain @458e0a: ecx=edx buf save;
ebx==10 AND eax<0 signed (test/jge):
neg eax, [edx]='-' edx++ (sign in
buf). Call 458dc0 digit-gen SEAM
(mag, radix, buf+sign); eax=ecx buf
base ret. INT_MIN neg wraps mag =
0x80000000. Non-10 radix: no sign.
Modelled: plain_convert_458e0a.

Tests: assets 656/656 (-42 r10 sign
mag42, +42, -42 r16 no-sign masked,
INT_MIN wrap, 0), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10.4 GiB avail ·
after: 10.4 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 458dc0 digit generator,
458ea6/458e5c converters, float
bodies, session consumption paths.

## 5g429. Slice 613 results (digit generator)

Digitgen @458dc0: temp buf [esp]=0
NUL seed; loop edx=0 div radix
(unsigned: quotient eax, remainder
edx) store quotient back, digit =
table[rem] @458d9b (0-9a-z read
from binary), append temp; until
quotient 0 (value 0 -> one '0').
Reverse-copy to out buf until NUL
seed; ret buf. Closes s612 seam.
Modelled: digitgen_458dc0.

Tests: assets 657/657 (0, 42, ff16,
10 octal, z radix36, u32max dec,
NUL-term, reversed-temp pin),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
RAM before engine: 10.4 GiB avail ·
after: 10.5 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 458ea6/458e5c converters,
float bodies, session paths.

## 5g430. Slice 614 results (long/unsigned conv)

Twin digitgen @458e5c: loop re-
stores radix each iteration, div
stores remainder EDX to slot then
reloads for table2 @458e37 lookup
(bytes identical lowercase to
table1 — read from binary), exit
tests quotient eax directly.
Output identical to 458dc0.
Long conv @458ea6: identical sign
wrapper to 458e0a (radix10 neg ->
'-' store), calls 458e5c instead.
Closes s600 long/short seam +
s606 unsigned converter seam.
Modelled: digitgen2_458e5c,
long_convert_458ea6.

Tests: assets 658/658 (42, ff, 0,
u32max, twin==plain cross-check,
-7 sign r10, -7 r16 no-sign,
INT_MIN mag), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10.7 GiB avail ·
after: 10.8 GiB avail ✓ (run_suites.sh)
UNVERIFIED: float bodies (454dd8/
454da6), session consumption paths.

## 5g431. Slice 615 results (float heads)

Float heads: f/F @454da6 flags&10
je=jump-if-ZERO: CLEAR -> exp path
454dd8 (no fetch); SET -> fetch arg
cell+4, call 454b4b fixed SEAM.
Exp @454dd8
(e/g/G entry too): ebx=esi desc,
edx=eax cell, eax=edi buf, call
454c40 exp SEAM. Both: ebx=-1,
jmp 454e28 strlen -> post tail.
Formatter dispatch bodies now all
routed (float formatter bodies
454b4b/454c40 remain seams).
R1 audit found REAL polarity defect
(lead gloss inverted je): code+test
+prose fixed vs binary, delta sent.
Modelled: float_heads_454da6.

Tests: assets 659/659 (f flag10 set
fixed cell+4, f clear exp nofetch,
f 0x1F fixed, exp direct both flag
states), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
RAM before engine: 10.6 GiB avail ·
after: 10.9 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 454b4b/454c40 float
formatters, session paths.

## 5g432. Slice 616 results (float fixed head)

Fixed @454b4b (16.16 fixed arg in
edx): signed neg -> '-' store mag.
prec[+8]==-1 -> 4. Int part =
hiword via 458e0a SEAM (digits
param). prec0 -> skip dot/frac.
Else '.' + frac loop prec times
signed jl: zero hiword, edi=f&FFFF,
f=edi*10 store, digit=(f>>16&FF)
+0x30. NUL. Round gate: final f
bit15 (ah&80) -> carry loop seam
@454c18 next slice; else done.
Modelled: float_fixed_head_454b4b.

Tests: assets 660/660 (3.0 prec4
0000, -1.5 prec2 50 no-round,
0x19999 prec2 59 round-seam,
prec0 round, 0.5 prec4), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.7 GiB avail ·
after: 10.8 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 454c18 rounding carry,
454c40 exp formatter, 454aa6
strlen body, session paths.

## 5g433. Slice 617 results (rounding carry)

Carry @454c18: walk back from end:
'.' skipped; '9'->'0' continue
carry; else digit++ done. Gate
ecx==start (all carried) -> B
@454bdb: [start]='1', skip zeros,
dot-shift right (write '0' at dot,
'.' one right), skip frac zeros,
tail '0'+NUL. Byte-op simulation
on mutable buffer. Closes s616
rounding seam: fixed formatter
now modelled head..ret (modulo
458e0a intpart seam s612 done).
Modelled: rounding_carry_454c18.

Tests: assets 661/661 (1.59->1.60,
1.99->2.00, 9.99->10.00 prepend,
-1.99->-2.00 start1, 0.95->0.96,
9->10 prepend, 129->130), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.7 GiB avail ·
after: 10.8 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 454c40 exp formatter,
454aa6 strlen body, session paths.

## 5g434. Slice 618 results (exp thunk)

Thunk @454c40: call [462970] ret —
runtime fnptr. Init @456191 stores
459182 -> [462970], 4592cb ->
[462974] (census: only refs are
thunk call + init store). Resolved
exp formatter 459182 has own
dispatch head (e/E @4591de, f @4591e3,
g/G @4591ce... SEAM next slices).
Modelled: exp_thunk_454c40.

Tests: assets 662/662 (exact dict
slot/target/sibling/init/ret),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
RAM before engine: 10.7 GiB avail ·
after: 10.7 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 459182 exp formatter
core, 4592cb sibling, 454aa6
strlen body, session paths.

## 5g435. Slice 619 results (bounded strlen)

Strlen @454aa6: seg from edx ptr
eax, limit edi=ebx; loop load byte
advance, NUL je done BEFORE limit
cmp; count==limit je done (equality
only); else count++. Ret count.
Used by post tail (limit -1) and
string narrow (limit=prec).
Modelled: strlen_454aa6.

Tests: assets 663/663 (abc lim-1=3,
lim2=2, lim0=0, empty0, unterminated
list-end=2), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
RAM before engine: 10.6 GiB avail ·
after: 11.0 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 459182 exp formatter
core, 4592cb sibling, session paths.

## 5g436. Slice 620 results (exp core head)

Exp core @459182: frame desc[+c]=0;
jb/jbe dispatch on conv[+15]:
'g'/'G' @4591ce prec0->1, dl-=2,
ebp=1; 'e'/'E' ebp=1; 'f'/'F' ebp=0
direct fetch; else default 459260
SEAM. Fetch cell+8 (double lo/hi),
prec==-1 -> 6; call 45a448 core
SEAM (conv&5F norm pushed). Post:
'*' pad star, space-skip, 45926c
tail SEAM. Closes s618 seam head.
Modelled: exp_core_head_459182.

Tests: assets 664/664 (g prec0->1
dl65, G prec5 dl45, e prec-1->6
ebp1 norm45, E, f ebp0, F, x
default), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
RAM before engine: 10.6 GiB avail ·
after: 11.1 GiB avail ✓ (run_suites.sh)
CHECKPOINT: slices 611-620
committed+pushed.
UNVERIFIED: 45a448 float core,
45926c tail, 459260 default,
4592cb sibling, session paths.

## 5g437. Slice 621 results (exp tail trim)

G-tail @45926c: '#' flag&1 keep
zeros done. Else scan to 'e'/'E'/
NUL end; conv g/G: strip trailing
'0's back from end-1 to first
non-'0'; write pos = dot position
if s[trim-1]=='.' (dot overwritten)
else trim end; copy exp suffix
(or NUL) over strip zone. Lead
preview caught dot off-by-one
(1.000e05 -> 1.e05 wrong; fixed
write_pos=dot index). Default
@459260 is shared epilogue.
Modelled: exp_tail_trim_45926c.

Tests: assets 665/665 (g 1.2300e05
->1.23e05, 1.000e05->1e05 dot-
overwrite, 100e5->1e5, e no-trim,
# keep, E uppercase no-trim),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
RAM before engine: 10.6 GiB avail ·
after: 11.1 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 45a448 float core,
4592cb sibling, session paths.

## 5g438. Slice 622 results (sibling store)

Sibling @4592cb (slot [462974]
init s618): push ebx; ebx=edx out;
edx=0 call arg; call 453d99
convert SEAM; fstp QWORD [ebx]
double store; pop ret. Tiny FPU
store wrapper; 453d99 body SEAM.
Modelled: sibling_store_4592cb.

Tests: assets 666/666 (call arg0
callee453d99 ptr kept width8
stored1.0bits, qword mask),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
RAM before engine: 10.9 GiB avail ·
after: 10.9 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 453d99 converter body,
45a448 float core, session paths.

## 5g439. Slice 623 results (strtod parse head)

Strtod @453d99 (2 callers: 44aa8f,
4592d0): WS skip {9-13,32}; sign
('+', '-'=flag1); scan: dot first
sets flag8 (2nd dot breaks), digit
after dot frac[ebp-1c]++, dh=0x30|
digit leading-zero skip, store to
buf[ebp-38] while ebx<0x11 but ebx
counts past cap, flag4 seen. Exit:
no digit -> 453ebc endptr local
UNCHANGED. Exp (last e/E only):
epos backup, sign flag2, digits
esi*10+d while esi<0x3e8; neg-exp
negate; seen-exp endptr=eax else
epos; non-e endptr=eax-1. Scaling
@453ebc SEAM. Closes s622 seam head.
Modelled: strtod_parse_head_453d99.

Tests: assets 667/667 (-12.340e2xyz
buf12340 frac3 exp2 end11,
0.00123e-2 frac5 exp-2, .5e end=epos,
abc/-abc unchanged, 42x end4, 1e+
end1, exp cap 1234, 23-digit buf17/
count23, 1.2.3 end3), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10.9 GiB avail ·
after: 11.0 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 453ebc scaling + 4589d6
convert, 45a448 float core, session
paths.

## 5g440. Slice 624 results (strtod scale tail)

Tail @453ebc: esi=exp-frac; ebx>17
esi+=ebx-17, ebx=17; strip trailing
'0's (esi++/ebx--); cnt0 -> +0.0
result (neg ignored) jmp end. Else
NUL buf, call 4589d6 SEAM convert
stripped digits. range=esi+ebx-1:
>308 overflow call 45515b SEAM
(eax=14 ERANGE @45515b) result
QWORD[45e01c]=+inf (bytes read
7ff0..), neg fchs; <-308 underflow
errno + zero. In-range: esi!=0 call
458ab3 SEAM scale; neg fchs. End:
endptr written iff arg nonnull.
Closes s623 scaling seam (4589d6/
458ab3 bodies SEAM).
Modelled: strtod_scale_tail_453ebc.

Tests: assets 668/668 (12340 strip
exp0 converted, neg flip, plain1,
overflow +-inf errno, +308 scaled
boundary, underflow zero, -308
scaled boundary, zero branch +0.0,
cap23 exp6/cnt17/range22), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.8 GiB avail ·
after: 11.0 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 4589d6 convert body,
458ab3 scale body, 45a448 float
core, session paths.

## 5g441. Slice 625 results (digit convert)

Convert @4589d6: esi=str, 64-bit acc
edx:ecx=0; loop byte 0 done else
acc=acc*10+(byte&0xf) via shifts/
adds (@4589ea-fe: <<1,<<2,+old,*2
with adc chain, digit add adc hi);
NO digit range check. Done eax=lo
edi=0x43300000 call 458a21 SEAM
uint64->double; pop ebp loads out
ptr from pushed-edx slot, stores
result [ebp]/[ebp+4]. Closes s624
convert seam head.
Modelled: digit_convert_4589d6.

Tests: assets 669/669 (1234 lo/hi,
empty0, 17x9 hi1634578, NUL stop,
0xff&f=15 quirk ->25, 20x9 wrap
7766279631452241919), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10.5 GiB avail ·
after: 10.9 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 458a21 u64->double body,
458ab3 scale body, 45a448 float
core, session paths.

## 5g442. Slice 626 results (u64->double)

U64->double @458a21 bit-exact sim:
esi=lo|hi zero -> ret +0.0 (edi
ignored). hi&fff00000==0 small path:
edi-=100000 per shl64 until hi bits
20+ set, pack no rounding. Big:
hi&ffe00000==0 direct pack; else
shr/rcr loop (edi+=100000, sticky
esi via rcr) then adc esi,esi /
adc eax / adc edx round-half-UP;
pack edx=(hi&fffff)|edi. Lead sim
carry bug caught+fixed pre-audit.
Quirks vs float(): 2^53+1 rounds UP
(4340..0001), 2^64-1 loses mantissa
overflow -> 43e0.. (unreachable via
4589d6 <=17 digits). Closes s625
seam fully.
Modelled: u64_double_458a21.

Tests: assets 670/670 (0 zero, 1,
1234, 2^52 big_direct, 2^53+1 half-
up, 10^17-1, 2^64-1 overflow quirk),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
RAM before engine: 10.8 GiB avail ·
after: 10.8 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 458ab3 scale body,
45a448 float core, session paths.

## 5g443. Slice 627 results (pow10 scale)

Scale @458ab3 (ret 12): value==+inf
[45e024] -> DBL_MAX [45e034]; -inf
-> -DBL_MAX; still scales after.
|exp|>308 chunk x//=1e216 [45e046]
rem-=216 (neg+flag[4629ec]&1 ext
call 459fb0 SEAM). Table @45e044
stride a read from binary: steps
216/108/54/27/14/8/4/1 factors
1e216/1e108/1e54/1e27/1e14/1e8/1e4/
10; acc greedy while rem>=step.
Final exp<0 value/=acc else *=acc.
Closes s624 scale seam; strtod
453d99 now modelled head..ret
modulo 459fb0 ext seam.
Modelled: pow10_scale_458ab3.

Tests: assets 671/671 (1e0=1, 1e2,
2.5e2=250, 1e-2 bits, +inf->DBL_MAX
step, -inf, inf exp1 -> inf, 1e400
chunk inf, 1e-400 chunk 0, 1e216
table, ext seam step, 0e5), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.6 GiB avail ·
after: 11.0 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 459fb0 ext divide body,
45a448 float core, session paths.

## 5g444. Slice 628 results (float core head)

Float core @45a448: frame sub38,
edi=width[ebp+8], out=eax[ebp-c];
pushes scratch[ebp-40] + double
[edx] call 45aa1b SEAM convert.
eax!=0 error: copy loop dh to out
only while esi<edi (scan to NUL
regardless) -> 45a665 epilogue
SEAM. Success: conv[ebp+18]==47h
'G' only: fabs, hi&7fffffff==0 &&
lo==0 -> zero @45a4f6 cl='F' prec0;
else exp-decide @45aaf5/45ab1d
SEAM (cl='E' if exp10<-4||prec<=exp).
Non-G -> 45a4fd SEAM.
Modelled: float_core_head_45a448.

Tests: assets 672/672 (error copy
w5 '1.234' scan10, w0 empty, NUL
stop 'ab', -0.0 g_zero conv_out F,
1.5 g_exp_decide, 'e' non_g), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.7 GiB avail ·
after: 10.8 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 45aa1b dec-convert,
45a4fd non-G body, 45a665 epilogue,
459fb0 ext divide, session paths.

## 5g445. Slice 629 results (float body decide)

Body @45a4fd: eff 'E': star-fill iff
exp<=-prec (neg cmp jge) or
exp>=prec+2 (fallthrough) signed ->
44fa50 fill SEAM '*' jmp epilogue.
Normal: esi=prec; orig 'E' adjusts
exp>0 -> prec+1, exp<0 -> exp+prec.
Scale gate: zero value / eff-E /
exp==0 skip; else 458ab3 (s627)
scale. Then 45ab59 emit call SEAM.
Closes s628 non-G seam head.
Modelled: float_body_decide_45a4fd.

Tests: assets 673/673 (E exp20 star,
exp-6 boundary star, exp-5 normal
esi1 conv-skip, exp7 esi7, exp8 star,
F exp0 skip, F exp3 scale_call, zero
skip, G-zero entry), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10.4 GiB avail ·
after: 10.8 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 45aa1b dec-convert,
45ab59 emit body, 44fa50 fill,
45a665 epilogue, session paths.

## 5g446. Slice 630 results (memset fill + epilogue)

Fill @44fa50 (Watcom reg memset):
push eax,ecx; dh=dl shl8 dl=dh
shl8 dl=dh byte replicated x4 fill
dword; ecx=ebx count; call 452730
core SEAM; pops ret eax=dst.
Epilogue @45a665: cmp esi,edi jg
45a518 star-refill (signed written>
width loops back to '*' fill); else
call 45a3d7 tail SEAM, pops ret 14h.
Closes s629 star-fill seam head.
Modelled: memset_fill_44fa50,
float_epilogue_45a665.

Tests: assets 674/674 (fill 2a2a2a2a
cnt5 ret dst callee452730, byte0,
byteAB, epi 10>5 star, 5=5 tail,
3<5 tail, signed -1/INT_MIN tail),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
RAM before engine: 10.8 GiB avail ·
after: 10.8 GiB avail ✓ (run_suites.sh)
CHECKPOINT: slices 621-630
committed+pushed.
UNVERIFIED: 452730 memset core,
45aa1b dec-convert, 45ab59 emit,
45a3d7 tail, session paths.

## 5g447. Slice 631 results (inf/nan classify)

Classify @45aa1b (ret 12): locals
lo/hi, ebx=scratch; exp word&7ff0
!=7ff0 finite -> eax=0 ret (no
scratch write). Else sign dh&80:
neg stores '-' scratch[0], dword
at +1. Mantissa OR-test (lo words,
hi&fffff incl topword&f): zero ->
[45dd84] 'inf\0'; nonzero ->
[45dd88] 'nan\0' (bytes read);
eax=1 status (-> s628 copy path).
Finite digit conversion lives in
45ab59 emit, not here.
Modelled: infnan_classify_45aa1b.

Tests: assets 675/675 (1.5 finite0,
maxfin finite, +inf inf\0 off0,
-inf -inf\0 off1, nan, -nan, snan
lo-bit nan), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10.7 GiB avail ·
after: 10.7 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 452730 memset core,
45ab59 emit body, 45a3d7 tail,
session paths.

## 5g448. Slice 632 results (float emit head)

Emit @45ab59: ebx=prec[ebp+10],
ecx=&prec-out, esi=&neg-out zeroed;
re-call 45aa1b inf/nan -> early ret.
Zero value -> 45ace7 SEAM (checked
before sign). Neg: fldz fcomp jbe
skip, else fchs fabs neg-out=-1.
Call 45afed SEAM exp10->[ecx];
|exp| digits=(3|exp|+5)/10 idiv10;
exp<0 negate; exp-out store; conv
'F' prec+=exp-out; prec<0 jl seam.
Closes s629 emit seam head.
Modelled: float_emit_head_45ab59.

Tests: assets 676/676 (-2.5 neg-1
exp0, 1.5 exp4->1, 0.0/-0.0 zero
seam, inf early, F prec7, exp-25
->-8, F prec-6 negative seam),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
RAM before engine: 10.8 GiB avail ·
after: 10.7 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 45afed exp10 body,
45ace7 zero body, emit tail,
452730 memset core, session paths.

## 5g449. Slice 633 results (emit clamps + word copy)

Continuation @45ac1b: prec<0 jl
45acb5 pack-skip; prec>16 clamp16.
Flag [ebp-18]=0; 45afd4 SEAM +
fcompp zero-adjust (ebx=exp-out
if greater, flag=1); 458a72 SEAM
x2 digit calls reclamp [1,16];
pack @45acb5 word-or test SEAMs.
Zero-emit @45ace7: clamp [1,17]
(<1->1, >17->17); 459855 SEAM
build; word-copy @45ad0e: 2-byte
stride store until NUL byte in
either position (wide stop; narrow
NUL copied as pair-low). Epilogue
ret 1ch (s632 next).
Modelled: emit_prec_clamp_45ac23,
emit_zero_clamp_45ace7,
emit_word_copy_45ad0e.

Tests: assets 677/677 (clamp20->16,
16, 5, -3 negprec_skip; zclamp
0->1, -6->1, 20->17, 17, 5; wcopy
narrow 12\0 full, wide stop 1\0,
empty [0,0]->\0), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10.6 GiB avail ·
after: 10.8 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 45afd4 body, 458a72
digit body, 459855 build body,
452730 memset core, session paths.

## 5g450. Slice 634 results (u64->dec build)

Build @459855: ecx=[src] lo eax=
[src+4] hi; end=edx+ebx, NUL stored
there first. Loop: 64/32 div 10000
then div 100 + aam x2 -> ax/dx
digits +0x3030; stores al,ah,dl,dh
at end-1..end-4 region descending,
dec ebx after EACH digit, je done;
zero value emits '0's. Fills exactly
count digits backward: zero-padded
left; wider value truncates HIGH
digits (low count digits kept).
Closes s633 build seam.
Modelled: u64_to_dec_459855.

Tests: assets 678/678 (0/1, 0/5,
12345/5, 1234567/5 ->34567 trunc,
17x9/17, 42/4 pad, 7/17 pad,
2^64-1/17 -> low17), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10.7 GiB avail ·
after: 10.8 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 45afd4 body, 458a72
digit body, 452730 memset core,
session paths.

## 5g451. Slice 635 results (digit extract)

Extract @458a72 (ret 10h): ecx=
prec[ebp+10], ebx=buf[ebp+14];
cmp eax exp,ecx je skip-scale.
Else delta=prec-exp; push delta,
hi, lo call 458ab3 (s627 model
composed, ext flag internal) fstp
value. Then 4597ea SEAM (value->
buf words) + 4597b0 SEAM (count
ret eax). Closes s633 digit seam
decision (4597ea/b0 bodies SEAM).
Modelled: digit_extract_458a72.

Tests: assets 679/679 (exp==prec
skip bits kept, 1.5 exp2->15000,
exp10->0.00015, 0.0 scale6 zero,
2.5 exp-3 prec2 ext ->250000),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
RAM before engine: 10.7 GiB avail ·
after: 10.7 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 4597ea int-extract,
4597b0 count, 45afd4 body, 452730
memset core, session paths.

## 5g452. Slice 636 results (double->u64)

Extract @4597ea: ecx=[src] lo ebx=
hi; ebp=hi&fff00000; ebx^=ebp xor
100000 implicit ALWAYS (subnormal
quirk); ebp=(expbits)-433h. ==0 no
shift; unsigned>0 left shl/rcl loop;
<433 right shr/rcr/rcr-eax sticky
esi loop, then ROUND-HALF-EVEN:
discarded<half trunc, >half up,
==half: sticky!=0 up else lsb-even.
Stores lo/hi words to buf. Prev
verified vs Fraction half-even.
Closes s635 int seam.
Modelled: double_to_u64_4597ea.

Tests: assets 680/680 (0,1,1.5->2,
2.5->2, 3.5->4, 12345.678->12346,
1e17, 2^63, subnormal->0, -1.5->0
huge-left quirk), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10.3 GiB avail ·
after: 10.7 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 4597b0 count body,
45afd4 body, 452730 memset core,
session paths.

## 5g453. Slice 637 results (digit count)

Count @4597b0: call 4598bf ->
459974 pop edi/ret trick puts
return-addr 4598c4 (table base in
.text) into edi; inc eax lea
edi,[edi+eax*8] start idx=prec+1.
Value hi/lo compares (cs:) loop1
advance while value>=T[idx]
(edi+=8 eax++), loop2 edi-=8 cmp
jae return eax else edi-=8 eax--.
Table u64s read from binary bytes
@4598c4: idx0=0, idx1..10 =
10^(i-1)<<32, idx11..20 wrapped
values, idx21=ffffffffffffffff
sentinel. Net return = eax
DISPLACEMENT from prec+1 start
(sub eax,eax @4597c0 after lea
zeros eax; lead missed it, R1
falsifier observation caught,
fixed+delta): disp = first-idx
with value<T[idx] minus (prec+1).
Closes s635 count seam.
Modelled: digit_count_4597b0.

Tests: assets 681/681 (disp pins:
0->-6, 10->-6, 2^32-1->-6, 2^32->-5,
12345 prec2->-2 prec16->-16, 1e10->-5,
1e17-1->-8, 1e17->-8), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10.6 GiB avail ·
after: 10.6 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 45afd4 body, 452730
memset core, 459855 caller buf
fill, session paths.

## 5g454. Slice 638 results (memset core)

Core @452730 sim on bytearray:
ecx0 ret; align4 head byte stores
with ror edx,8 rotation; dword
phase 452767: align32 singles,
blocks>>2 unrolled loop (lookahead
cmp BYTE[eax+20h] flags CLOBBERED
by dec — dead, NO early-out; exits
only on blocks==0), rem n&3 single
dwords (lead preview caught missing
rem tail on blocks>=1 paths, fixed
pre-audit), caller tail bytes
[dl,dh,dl]. Closes s630 fill seam.
Modelled: memset_core_452730.

Tests: assets 682/682 (cnt0/1/5,
unaligned7, 200 rem-tail, 333,
nonreplicated64, 130@1f, cnt3
ror-head, 17 pattern), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.4 GiB avail ·
after: 10.6 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 45afd4 body, 459fb0
ext divide, session paths.

## 5g455. Slice 639 results (frac split)

Split @45afd4 (ret 0ch): fld value,
fld st0 dup, call 451dfa floor
(fstcw save; CW hi-byte 1fh RC=11
round-to--inf; frndint; restore),
fsub st1,st0 -> frac in st1, fstp
[out]=FLOOR double; frac LEFT in
st0 for caller fldz/fcompp test.
-0.0 floor sign preserved (frndint).
Closes s633 45afd4 seam.
Modelled: frac_split_45afd4.

Tests: assets 683/683 (1.5->1/0.5,
-1.5->-2/0.5, 2.0 frac0, 0.25,
-0.0 sign floor + frac0, 1e17
frac0), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
RAM before engine: 10.6 GiB avail ·
after: 10.5 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 45afed exp10 body,
459fb0 ext divide, session paths.

## 5g456. Slice 640 results (exp10 estimate)

Exp10 @45afed (ret 0ch): locals
lo/hi copies; edx=0; hi&7fffffff
==0 && lo==0 -> store 0 (@45b009-
12). Else edx=word&7ff0 sar4 =
expbits (sign masked); local exp
rewritten 3fe0|sign|low-nibble;
edx-=3feh; fld scaled local
(caller fstp-discards); [out]=edx.
Out = expbits-1022 (BINARY exponent;
emit converts (3|e|+5)//10 s632).
Subnormal -> -1022. Closes s632
45afed seam.
Modelled: exp10_estimate_45afed.

Tests: assets 684/684 (1.0->1, 0/-0
->0, 1.5->1, 2.0->2, 0.5->0, 0.25
->-1, -2.5->2 sign masked, sub-
normal->-1022, 1e17->57), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.2 GiB avail ·
after: 10.3 GiB avail ✓ (run_suites.sh)
CHECKPOINT: slices 631-640
committed+pushed.
UNVERIFIED: 459fb0 ext divide,
session paths.

## 5g457. Slice 641 results (ext divide)

Ext-div @459fb0 (ret 8): divisor
hi&7ff00000==7ff00000 (inf/nan
divisor) -> plain fdiv @459ff4.
Else fnstsw &3800h TOP field:
TOP==0 -> fxch/TBYTE-temp path
@459fd7; else fld divisor direct
@459fca; both call 459f2b (fstp
TBYTE x2 -> 459978 long-double
core SEAM). Plain result exact
IEEE; ext paths Python-double
approx documented. Closes s627
ext seam dispatch (459978 SEAM).
Modelled: ext_divide_459fb0.

Tests: assets 685/685 (+inf plain
+0.0, -inf plain -0.0, direct seam
0.75, top0 temp seam 0.75/-0.75,
nan divisor plain), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10.5 GiB avail ·
after: 10.7 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 459978 long-double
core, session paths.

## 5g458. Slice 642 results (ldouble core dispatch)

Core @459978: fld TBYTE arg2/arg1;
eax=[esp+8] mantissa-top; add eax
jae 459a12 when implicit bit31
clear (subnormal/zero SEAM). xor
e000000 test bits25-27: set ->
plain fdivp. Else shr4 index into
flag table [462ab0]: 0 -> plain;
set -> exp&7fff 0/7fff -> 459a1c
SEAM; else CW ext-precision set,
divisor-exp==1 -> const[462ac4]
scale both, else [462ac0], restore
CW fdivp (SEAMs). Closes s641 core
dispatch (459a12/459a1c SEAM).
Modelled: ldouble_divide_core_459978.

Tests: assets 686/686 (subnormal
seam, 80000000 plain+0.75, 87000000
flag0 plain, flag1 ac0, exp0/7fff
edge seams, divisor-exp1 ac4),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
RAM before engine: 10.5 GiB avail ·
after: 10.5 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 459a12 subnormal path,
459a1c exp-edge path, 462ac0/ac4
scale consts, session paths.

## 5g459. Slice 643 results (ldouble subnormal)

Subnormal @459a12: mantissa lo|top
==0 -> plain fdivp @459a1c. Exp&
7fff!=0 -> plain. Else CW ext-set;
divisor exp==0: top implicit set
(jb) -> CW-restore plain @459a88,
clear -> rescale loop. Dew==7fff
-> CW plain. Normal dew: divisor
implicit clear (jae) -> CW plain,
set -> rescale: fxch/pop/dup fmul
[462ac8] fstp temp1 fld divisor
fxch CW-restore jmp 459980 LOOP.
Closes s642 subnormal seam (459a1c
is the plain entry itself).
Modelled: ldouble_subnormal_459a12.

Tests: assets 687/687 (zero-mant
plain+0.75, exp-nonzero plain,
subnormal rescale None, dew0
implicit cw-plain, dew0 clear
rescale, dew7fff cw-plain+0.75,
dew-normal clear cw-plain), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.6 GiB avail ·
after: 10.6 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 462ac8 rescale const,
462ac0/ac4 scale consts, session
paths.

## 5g460. Slice 644 results (ldouble scale consts)

Consts read from binary DGROUP
(f32 singles): [462ac0]=3f700000
0.9375 (15/16), [462ac4]=3f880000
1.0625 (17/16), [462ac8]=5f000000
2^63 exactly. Rescale @459a68:
fxch/pop/dup, fmul ac8, fstp temp1,
fld divisor, fxch, CW-restore,
jmp 459980 loop-back. Scale-both
@4599e4/fb: fmul ac0 (dew!=1) or
ac4 (dew==1) on both operands.
Closes s643 rescale const seam
(loop-back composition SEAM).
Modelled: ldouble_scale_consts,
ldouble_rescale_459a68,
ldouble_scale_both_4599e4.

Tests: assets 688/688 (consts
bits/values exact, min-subnormal
x2^63 -> 2^-1011 bits c000..., ac0
1.5/2.0 -> 1.40625/1.875, ac4 ->
1.59375/2.125), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10.6 GiB avail ·
after: 10.6 GiB avail ✓ (run_suites.sh)
UNVERIFIED: session consumption
paths (next), emit tail internals.

## 5g461. Slice 645 results (session submits)

Default build @44d0d2: zero-fill
area, [4720d8]=50h size, [4720dc]=
ecx flags, 16B template 44bf60 ->
4720f0, [472100]=4 field28;
GetComputerNameA [4731d8] into
47219c (size c8h), fail -> lstrcpyA
'Session' @45d694; [472108]=namebuf;
push 82h obj[4720a8] desc4720d8
call [vtbl+60h]; hr>=0 success
44d237 SEAM else cmp-tree SEAM
(887700aa/88770118...). Apply
@44d3d9: zero desc 50h (44fa50),
[4720d8]=50h, flags 2000h, 16B src
-> desc+8, push 81h same vtbl call;
hr>=0 or ==8877015e success 44d4b7
SEAM; ==88770005 dialog SEAM; else
other SEAM. Closes scout banked
vtbl sites heads.
Modelled: session_build_default_44d0d2,
session_apply_desc_44d3d9.

Tests: assets 689/689 (build ok
cmd82 size50 flags2040 field28=4
name getcomputername, fail ->
session_default + neg tree, apply
cmd81 flags2000 copied16, hr
8877015e success, 88770005 dialog,
-1 other), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
RAM before engine: 10.5 GiB avail ·
after: 10.6 GiB avail ✓ (run_suites.sh)
UNVERIFIED: vtbl +60 slot bodies
(consumer COM), hr error trees,
44ca9f slot7c site, 44c32c bulk
copy-in, flag RMW 44ca76.

## 5g462. Slice 646 results (session notify)

Notify @44ca60: [4720a8]==0 ret;
call 44d25c SEAM; test ax,ax
16-BIT je ret (ax=10000h also
zero); ah=BYTE[4720dc] (flags LOW
byte into AH register), ah|=1,
BYTE[4720dc]=ah — same-byte RMW:
flags |= 1 (lead byte1 misread
caught by R1 falsifier, fixed+
delta); push 0, desc;
[4720d8]=50h; call [vtbl+7ch]
SEAM; pops ret. Closes scout
44ca76/44ca9f sites.
Modelled: session_notify_44ca60.

Tests: assets 690/690 (no-obj,
query0 + ax10000h word-zero,
2040->2041, 0000->0001, ff00->
ff01, 12345678->12345679 flags|1), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
RAM before engine: 10.5 GiB avail ·
after: 10.7 GiB avail ✓ (run_suites.sh)
UNVERIFIED: vtbl slot bodies,
44d25c query body, 44c32c bulk
copy-in, emit tail internals.

## 5g463. Slice 647 results (session copy-in)

Gate @44c2e3: slot+20h call on
[4720ac] obj; hr>=0 -> copy-in
44c32c; else slot+8 release +
reporter 45d31c + [4720ac]=0.
Copy-in: src=[[472170]+8];
[src+28h]=4 preset; repnz movs
0x50 bytes -> desc 4720d8 (dword
x14 + byte x0); slot+30h call;
hr>=0 continue 44c3a5 SEAM else
release + reporter 45d350 +
[4720ac]=0. Closes scout 44c32c.
Modelled: session_copyin_gate_44c2e3,
session_copyin_44c32c.

Tests: assets 691/691 (gate0
copyin, gate-1 release+cleared,
copy range50 preset 04000000 at
+28 rest verbatim, hr30 neg
release), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
RAM before engine: 10.1 GiB avail ·
after: 10.6 GiB avail ✓ (run_suites.sh)
UNVERIFIED: vtbl slot bodies,
44d25c query body, emit tail
internals, session +30h slot body.

## 5g464. Slice 648 results (float core tail)

Tail @45a5a2: cursor=out; neg-out
test: set -> cursor+1 [out]='-';
else ch!=0 -> '+' cursor+1. Eff
conv 'E': width<prec-exp (signed
jl) -> epilogue 45a663 SEAM; else
45a374 exp-copy SEAM, suffix byte
[ebp+14] stored if nonzero &&
len<width; value nonzero ->
prec-out-=exp; 45a2d1 pad SEAM
jmp epilogue 45a665 (s630). Non-E
-> 45a63a SEAM. Closes s629 emit
tail seam head (45a374/45a2d1
bodies SEAM).
Modelled: float_core_tail_45a5a2.

Tests: assets 692/692 (- prefix
advance1 len4 prec4, + non-e seam,
width3<4 epilogue seam, width-full
no suffix store, suffix0 none,
zero value prec unchanged), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.5 GiB avail ·
after: 10.4 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 45a374 exp-copy body,
45a2d1 pad body, 45a63a non-E body,
vtbl slot bodies, 44d25c query.

## 5g465. Slice 649 results (exp copy)

Exp-copy @45a374: ecx==0 && exp<=0
(signed) -> store "0." ret+2. Else
int copy min(exp,src-len) digits,
int zero-pad to exp width, '.',
frac lead-zero loop gated esi!=0
(reachable only exp<0: emits -exp
zeros consuming frac), frac copy
min(frac,remaining src), frac zero-
pad. Ret eax=advanced cursor.
Closes s648 45a374 seam.
Modelled: exp_copy_45a374.

Tests: assets 693/693 (12345 e2f3
->12.345, e0f0 ->0., e0f2 ->.12,
12 e5f2 ->12000.00 pad, 999 e2f5
->99.90000, 5 e1f1 ->5.0, e-2f3
->.001 lead-zero quirk), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.2 GiB avail ·
after: 10.4 GiB avail ✓ (run_suites.sh)
UNVERIFIED: 45a2d1 pad body, 45a63a
non-E body, vtbl slot bodies,
44d25c query body.

## 5g466. Slice 650 results (exp suffix)

Suffix @45a2d1: sign cl ('+' exp>=0
else '-' mag=-exp); ndig/divisor
select |exp|>=100->3/100, >=10->2/10,
else 1/1; width=prec else 2 (3 if
ndig3); ebp=width+1 >remaining ->
ret ebp no-write; ndig>width ->
ret ndig+1 no-write; else store
sign, zero-pad to width, digits via
idiv chain (ebx/=10 until quot 0);
ret ebp. Closes s648 pad seam.
Modelled: exp_suffix_45a2d1.

Tests: assets 694/694 (+05/-05,
+123, no-room rem2 ret3, prec6
+000005, prec1 +5, exp0 +00,
ndig3>width2 ret4 empty), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 10.1 GiB avail ·
after: 10.0 GiB avail ✓ (run_suites.sh)
CHECKPOINT: slices 641-650
committed+pushed.
UNVERIFIED: 45a63a non-E body,
vtbl slot bodies, 44d25c query
body, emit pack internals.

## 5g467. Slice 651 results (float non-E body)

Non-E @45a63a: total=(prec-out+1)
+prec-esi+cursor-off; width<total
(signed jl) -> esi=width+1 (eax
from lea @45a5cc) epilogue star.
Else 45a374 exp-copy s649 call,
esi=copy-len, fallthrough 45a663
epilogue s630 gate (star/tail
composed via float_epilogue_45a665).
Closes s648 non-E seam.
Modelled: float_none_body_45a63a.

Tests: assets 695/695 (total7 w10
copy5 tail, w5<7 star width+1=6,
w7==7 copy8 star via epilogue,
zero-ish tail), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
RAM before engine: 9.9 GiB avail ·
after: 10.0 GiB avail ✓ (run_suites.sh)
UNVERIFIED: vtbl slot bodies,
44d25c query body, emit pack
internals, 45a3d7 tail body.

## 5g468. Slice 652 results (float tail pad)

Tail-pad @45a3d7: len==width ret;
reverse-copy len bytes to field
end; first byte '.': write '0'
before it; sign+/- followed by
'.': move sign right, '0' after
it; space-fill 44fa50 leading
ebx cells. Precondition len<=width
(epilogue s630). Closes s651 tail
seam; float core 45a448 now
modelled head..ret modulo slot
bodies in callee seams.
Modelled: float_tail_pad_45a3d7.

Tests: assets 696/696 (12.5->2sp,
.5->0.5 fix, +.5->+0.5 fix, -0.5
plain, equal ret, -.5 fix, 1e5
space pad), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
RAM before engine: 9.9 GiB avail ·
after: 9.9 GiB avail ✓ (run_suites.sh)
UNVERIFIED: vtbl slot bodies,
44d25c query body, emit pack
internals (@45acb5 region).

## 5g469. Slice 653 results (session query)

Query @44d25c: [4720a8]==0 -> eax=0
ret; [4720b0]==0 -> eax=0 ret;
else eax=1 ret. Caller s646 tests
ax word. [4720b0] = obj field +8.
Closes s646 query seam.
Modelled: session_query_44d25c.

Tests: assets 697/697 (TT->1 ready,
TF->0 b0_null, FT->0 a8_null,
FF->0 a8_null), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
RAM before engine: 10.0 GiB avail ·
after: 9.9 GiB avail ✓ (run_suites.sh)
UNVERIFIED: vtbl slot bodies,
emit pack internals (@45acb5),
44d278 next session fn.

## 5g470. Slice 654 results (session op)

Op @44d278: edi=100h iff dx word
(test dx,dx 16-bit) nonzero; ptr1
nonzero -> local zero16 44fa50 +
strdup2 454472 seam (dup stored
[esp+8]); slot+18h call SEAM
(obj [4720a8], args edi/0/0/
[4720bc]/locals), then 4543e4
free-insert SEAM cleanup. HR:
>=0 success 44d37e SEAM; ==88770028
reporter 45d738 jmp epilogue;
==8877003c reporter 45d758 ret;
==887700aa/other -> 44d35f SEAM.
Modelled: session_op_44d278.

Tests: assets 698/698 (dx1 flag100
setup success, dx10000h word0
flag0, ptr-null setup skipped +
hr28 reporter, hr3c reporter ret,
hr aa next, hr-1 next), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
RAM before engine: 9.8 GiB avail ·
after: 9.7 GiB avail ✓ (run_suites.sh)
UNVERIFIED: vtbl slot bodies,
emit pack internals (@45acb5),
44d338+ hr tree tail.

## 5g471. Slice 655 results (emit pack)

Pack @45acb5: [ebp-1c]=sar16(buf
[-2c]); OR-accumulate sar16 of
dwords at -2c/-2e/-2a/-28; acc!=0
-> zero-emit 45ace7 SEAM. Else
neg-out=0 prec-out=0 stores; conv
'F' full-dword cmp: prec-work -=
exp-out fallthrough zero-emit;
else direct zero-emit. sar16==0
iff upper 16 bits zero (low-word
buffer takes zero branch).
Closes s632 emit tail seam.
Modelled: emit_pack_45acb5.

Tests: assets 699/699 (zero buf
F: outs0 prec4, hi-word set ->
nonzero seam, low-word-only ->
zero direct prec6, sign-bit word
-> nonzero, ffff0000 prec-local
-1), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.
RAM before engine: 10.1 GiB avail ·
after: 10.7 GiB avail ✓ (run_suites.sh)
UNVERIFIED: vtbl slot bodies,
44d338+ hr tree tail, 45ace7
zero-emit internals (s633 done).

## 5g472. Slice 656 results (session op tail)

Tail @44d338: hr==887700aa ->
reporter 45d77c pops ret; else
reporter 45d79c pops ret. Success
@44d37e: [4720b0]=[esp+10h] slot18
out local; [4720b4]=dx word zero-
extended (xor+mov ax); eax=0
epilogue. Wrapper @44d39c: push
edx edx=1 call op (s654 flags
100h) pop edx ret. Closes s654
hr tree tail.
Modelled: session_op_tail_44d338,
session_op_success_44d37e,
session_op_wrap_44d39c.

Tests: assets 700/700 (aa->
reporter77c, -1/28->reporter79c,
success stores deadbeef/2345
word-trunc ret0, wrap dx1 flag100),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
RAM before engine: 10.1 GiB avail ·
after: 10.6 GiB avail ✓ (run_suites.sh)
UNVERIFIED: vtbl slot bodies,
44d3a9 next session fn (apply
variant head seen), emit pack
done.

## 5g473. Slice 657 results (session apply wrap)

Wrap @44d3a9: pushes; esi=eax
src ebp=edx saved; [4720a8]==0 ->
reporter 44abe0(45d688,1,
[472128]) jmp 44d4cc epilogue
SEAM; else fallthrough apply
entry 44d3d9 (s645). Closes s645
apply head.
Modelled: session_apply_wrap_44d3a9.

Tests: assets 701/701 (null ->
reporter45d688 seam obj4720a8,
present -> apply_entry seam),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g474. Slice 658 results (pool lookup + caller)

Lookup @44e7e4: edx>=[eax+10h]
unsigned jb else eax=0 ret; first
[eax+8]==0 ret 0; walk +4 links
dec edx until 0 ret elem, null
link ret 0. Caller @44d4d4:
ebx=edx save, edx=al zero-extended
idx, eax=472184 table, lookup,
eax=[eax] [eax] double-deref src,
edx=ebx restore, call 44d3ac
apply-wrap s657. Lookup-null
deref seam.
Modelled: pool_lookup_44e7e4,
session_apply_caller_44d4d4.

Tests: assets 702/702 (idx>=count
null, idx==count null pin,
first-null, link-null at
step1, found idx2, idx0 found,
caller idx-al-trunc7 src5000
edx1234 restored, lookup-null
seam), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g475. Slice 659 results (session register)

Register @44d4f2: desc=[esp+20h],
name=[desc+8]; strcmpi 453cd7
(case-insens s249) vs "HEAT"@45d850
je ret1; vs "Play On Mplayer"@45d858
je ret1; else alloc 44dc6c(1,18h)
null -> reporter 44abe0(2710h,
[472128]) eax1. Else GlobalAlloc
[4731ec](42h,src-len arg [esp+1ch])
+GlobalLock [4731f8] SEAMS memcpy
dword+tail -> [ebx+10h]; strdup
454472 name SEAM ->[ebx+14h]; 16B
hdr copy from [472158] SEAMs;
insert 44e2d8 SEAM; eax1 pops ret
18h. IAT PE-confirmed.
Modelled: session_register_44d4f2.

Tests: assets 703/703 (HEAT ret1,
heat case-insens, mplayer ret1,
lowercase mplayer, HEATX alloc-null
reporter2710, SessionX registered
len9 ret18h, HEAT-NUL match),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g476. Slice 660 results (pool find)

Find @44e804: ebx=eax table,
eax=edx key; first [ebx+8]==0 ->
eax0 ret; walk cmp eax,[node]
head dword, next [node+4]; match
-> unlink 44e5a4 s502 SEAM eax1
ret; exhausted eax0 ret.
Modelled: pool_find_44e804.

Tests: assets 704/704 (empty ret0,
key20 idx1 found unlink, key10
idx0, key99 not-found ret0, dword
trunc both sides match), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g477. Slice 661 results (pool transfer)

Transfer @44e830: ebx=eax src,
ecx=edx dst; entry [dst+10h]==0
-> ret immediate; loop while
[dst+10h]!=0: unlink dst head
(first/prev/next fixups, count--),
append src tail (empty-src first
case, prev fixups, count++).
Drains dst head-first into src
tail, order preserved.
Modelled: pool_transfer_44e830.

Tests: assets 705/705 ([1,2]+[3,4]
->[1,2,3,4] counts4/0, empty-src
[7], dst-empty immediate branch,
order [9,8,7,6]), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g478. Slice 662 results (pool replace)

Replace @44e8a4: ebp=eax node,
ebx=edx other; BYTE[other]&6 or
BYTE[node]&6 -> eax0 ret; size
[ebx+4] vs [ebp+4] mismatch ->
eax0. Else dispose 44e688 SEAM
(mode 44e66c iff node byte&4 —
UNREACHABLE: value4 already in
&6 gate, faithful dead branch),
walk [ebx+8] chain insert 44e3b0
SEAM + memcpy size when ok,
eax1 ret.
Modelled: pool_replace_44e8a4.

Tests: assets 706/706 (other-flag
reject, node-flag reject, size
reject, replaced copies2 mode0,
flag4 rejected-node pin,
0x106 byte-trunc other reject),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g479. Slice 663 results (callback finds)

Find-payload @44e91c: walk
[eax+8], cb([node] payload, saved
ebx arg) SEAM; eax==0 match ->
ret [node] payload deref; else
next [node+4]; empty/exhaust 0.
Find-node @44e950 twin returns
node ptr itself. cb result tested
full dword (0x100000000 truncs 0).
Modelled: pool_cb_find_payload_44e91c,
pool_cb_find_node_44e950.

Tests: assets 707/707 (payload
found idx1 0xB0, node found idx1
0x600, all-nonzero cb ret0,
empty ret0, trunc-zero cb found,
node idx0), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g480. Slice 664 results (pool contains pair)

Contains-node @44e980: walk
[eax+8], cmp node-ptr eax vs
target edx, next [node+4]; match
eax1 ret, empty/exhaust eax0.
Contains-key @44e99c twin: cmp
edx vs [node] head dword; match
eax1. Both dword compares.
Modelled: pool_contains_node_44e980,
pool_contains_key_44e99c.

Tests: assets 708/708 (node found
idx1 ret1, empty ret0, miss ret0,
key found idx1, dword-trunc key
found, empty key ret0, key miss
ret0), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g481. Slice 665 results (pool move-to-tail)

Move @44e9b8: ecx=eax list,
esi=edx node; unlink node
(prev/next/first/last fixups,
count--), append same-list tail
(empty-first case prev=0, else
last.next/prev fixups, last=node,
next=0, count++). Net count same;
node ends at tail. Absent node
unchecked in binary -> seam.
Modelled: pool_move_to_tail_44e9b8.

Tests: assets 709/709 (head->tail
[2,3,1], tail stays, sole node
stays, mid [1,3,2], absent seam
unchanged), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g482. Slice 666 results (pool move-after)

Move-after @44ea14: edi=eax list,
edx=node, ebx=after (0=head).
Unlink node same-list (fixups,
count--), then insert: ebx0 ->
head (prev0/next=oldfirst);
else after.next splice (next0 ->
last=node), count++. Absent
node/after unchecked -> seams.
Modelled: pool_move_after_44ea14.

Tests: assets 710/710 (to-head
[3,1,2], after-mid [2,1,3], head
stay, after-tail [1,3,2],
node-absent seam, after-absent
seam append), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g483. Slice 667 results (callback iterates)

Iterate @44ea80: cb==0 -> ret
eax=list-ptr untouched; empty
first -> eax0; else walk calling
cb(payload, saved-ebx) SEAM with
next preloaded, end eax0.
Iterate-next @44eaac twin: cb
arg2 = next node [node+4] instead
(no saved reg). Both ret eax0
after full walk.
Modelled: pool_cb_iterate_44ea80,
pool_cb_iterate_next_44eaac.

Tests: assets 711/711 (iterated
3 calls saved_ebx ret0, cb-null
ret listptr calls0, empty ret0,
next-arg 2 calls, next cb-null
ret listptr), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g484. Slice 668 results (global list append/pop)

Desc @472680: first [472688],
last [47268c], count [472690].
Append @44ead0: empty -> first=
node prev0; else last.next=node
prev=last; last=node next0
count++. Pop-head @44eb14:
count0 -> error 44dc20(0ch)
SEAM; else unlink head count--
ret node.
Modelled: global_append_44ead0,
global_pop_head_44eb14.

Tests: assets 712/712 (append
empty first/last same count1,
append tail count2 last222,
pop ret111 out[222] count1,
pop empty error-arg0ch retNone),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g485. Slice 669 results (global insert wrap)

Wrap @44eb64: ebx=eax input;
insert 44e3b0(desc 462354, 0)
SEAM; eax=ebx-4; result==0 ->
error 44dc8c SEAM ret; else
[node]=input-4 store ret.
Modelled: global_insert_wrap_44eb64.

Tests: assets 713/713 (stored
0xffc desc462354, null-insert
error seam storedNone, input0
dword-wrap fffffffc, input5
stored1), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g486. Slice 670 results (heap best-fit)

Bestfit @44eb8c: ecx=request,
walk desc [46235c] chain unsigned:
size=[[node]]; size<request skip
(jb); first-fit-size or strict
new-best (jae keep) -> smallest
>=request, ties keep first. Fit:
unlink, 44e570 insert SEAM,
44fa50 zero SEAM, ret ptr+4.
No-fit: 44dc6c(1,req+4) SEAM;
null ret0 else store req at
block head ret+4. Zero-size
take leaves best-size ebx=0
sentinel, next qualifying block
takes unconditionally (R1-proved).
Modelled: heap_bestfit_44eb8c.

Tests: assets 714/714 (req15 idx1
size20, exact20 idx1, tie idx0,
req31 alloc-stored31, alloc-null
ret0, empty-list alloc, req0
size0 idx0, zero-sentinel
[0,5]->idx1size5, [0,0]->idx1),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g487. Slice 671 results (pool list check)

Check @44ec30: ecx=eax desc; walk
first via next, count ebx++ per
node; prev!=0: cmp cur vs
[prev+4] ret0 mismatch (walk
tautology), cmp prev vs [cur+8]
ret0 mismatch; end cmp prev vs
[desc+c] last, cmp count vs
[desc+10h], eax1 else eax0.
Empty: prev0/count0 vs header.
Modelled: pool_check_44ec30.

Tests: assets 715/715 (good chain
ok1 walked3, empty ok1 walked0,
empty count2 mismatch, node2
prev0 cur-prev mismatch, last2
last mismatch, count2 count
mismatch, node3 prev1 mismatch),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g488. Slice 672 results (tiny getters + hexchar)

Getters @44ec88 eax=[eax+8] ret;
@44ec8c eax=[eax+4] ret. Hexchar
@44ece4: eax+=30h; signed cmp
39h jle ret else eax+=27h ret.
Digits 0-9 -> '0'..'9', 10+ ->
+57h total ('a'..). Signed jle
keeps huge wrapped values on
add30-only path.
Modelled: pool_first_44ec88,
pool_next_44ec8c, hexchar_44ece4.

Tests: assets 716/716 (getters
500/600, hex 0/9/10/35/36 ->
30/39/61/7a/7b, ffffffff ->2f,
7fffffff ->8000002f signed,
fffffff0 add30-only steps),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g489. Slice 673 results (thread find)

Find @44ec90: ebx=eax tid; lock
[4626c8] SEAM; walk [4728f0]
chain (next@0 id@+4): empty ->
unlock [4626cc] SEAM eax=-1 ret;
cmp ebx,[node+4] je found ->
unlock, helper 44eccf SEAM
(44ed55 then 455413) ret; exhaust
unlock eax=-1 ret.
Modelled: thread_find_44ec90.

Tests: assets 717/717 (found idx1
helper retNone, found idx0, miss
retffffffff, empty retffffffff),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g490. Slice 674 results (tmpname builder)

Builder @44ecf0: ecx=buf edi=seed;
rand 455c02 SEAM -> ebx; buf='t';
nibble loop buf[4..1] hexchar
44ece4 s672 of ebx&f, ebx>>=4;
seed sar4&f -> '_' buf5 hex buf6;
seed&f hex -> buf7; suffix
'.tmp' buf8-b, NUL buf12.
Output tHHHH_SS.tmp (12ch+NUL).
Modelled: tmpname_44ecf0.

Tests: assets 718/718 (1234/ab
name, len13 NUL store, zero name,
ffff/-1 seed -> tffff_ff.tmp,
abcd/05), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g491. Slice 675 results (stream close)

Close @44ed55: ecx=stream ebp=
edx arg; [stream+c]==0 -> eax-1
ret. byte[d]&10h -> esi=flush
455c0c SEAM; lock [4626b8] SEAM,
tell 455cf6 !=-1 -> seekback
455d47 SEAM; edx!=0 -> esi|=
455d81 SEAM; byte[c]&8 ->
4543e4 free-insert SEAM buf=0;
byte[d]&8 -> tmpname 44ecf0
s674 + rename 455df0 SEAMS;
unlocks SEAMS, eax=esi ret.
Modelled: stream_close_44ed55.

Tests: assets 719/719 (gate -1,
flush-only ret2a, trunc-only
ret5 seekback steps, both or
2f, byte-trunc 0x110 flush ret7),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g492. Slice 676 results (lowercase in-place)

Lower @44ee00: walk buf bytes;
NUL -> ret buf; al-=41h buf-byte
in bl (zero-extended); signed
cmp >19h skip store; else
al+=61h store a-z; next. Stops
first NUL, tail untouched.
Modelled: str_lower_inplace_44ee00.

Tests: assets 720/720 (AbC-NUL
tail kept, HELLO->hello, @`{
unchanged wrap/skip, Z[\ -> z[\,
c1 skip Z conv, empty), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g493. Slice 677 results (strcmp chunk pins)

Strcmp @44ee30 already modelled
slice 233 (dword16 walk, haszero
fefefeff tricks, byte tail sbb/or
normalized -1/+1 @44eeca). Probe
re-verified entry/tail; lead's
duplicate draft removed (name
collision caught pre-test). New
chunk-boundary pins only, no
production change.

Tests: assets 721/721 (32B equal
0, differ@20 -1, boundary@16
-1/+1, embedded-NUL@17 equal0;
s233 pins still pass), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g494. Slice 678 results (stream flags builder)

Flags @44eed1: arg byte [ebp-4],
ebx=0. arg&20h: name "con" ->
open-name "conin$" (strcmpi s249)
open 45b592 SEAM; type25..3 via
GetFileType 45b58c SEAM -> bx2000h;
close SEAM. arg&10h -> bx|=4049h.
elif bh&20h skip ext. else
bh|=80h, last-dot ext strcmp
44ee30 s677 vs "EXE" -> bl|=49h.
Common bx|=124h; arg&1==0 ->
bl|=92h; eax=ebx ret.
Modelled: stream_flags_44eed1.

Tests: assets 722/722 (plain
81b6, EXE ext 81ff, lower exe
81b6 case-sens strcmp, open-type2
21b6, arg10 41ff, con-arg21
2124 no-bl92, open-fail 81b6),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g495. Slice 679 results (path head gate)

Gate @44ef7d head: edi=name;
[name]==0 je gate; wildcard scan
455e09("*?"@45d9ab) SEAM eax!=0
-> gate: eax=1 errno 45514d SEAM
eax=-1 shared epilogue ret.
Continue body (fullpath chain)
SEAM. Head only this slice.
Modelled: path_gate_head_44ef7d.

Tests: assets 723/723 (empty -1,
wildcard-hit -1, clean continue
retNone), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g496. Slice 680 results (path drive/root)

Drive/root @44efad: fullpath
4526b0 SEAM; [name+1]==':' ->
skip drive; rest == '\\' or '/'
(root) -> 455e53 SEAMs + zero
buf 44fa50 SEAM [buf]=10h jmp
drive-char; fail -> eax-1 gate.
Else stat 45b5a4 SEAM -1 ->
453fe8 SEAM epilogue; ok ->
45b59e SEAM fallthrough.
Modelled: path_drive_segment_44efad.

Tests: assets 724/724 (C-root
seam, root-fail gate -1, stat-ok
continue, stat-fail gate seam,
bare-slash root, C: non-root),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g497. Slice 681 results (path drive-char segment)

Drive-char @44f034: [name+1]==':' ->
drive char = [name] else fullpath
buf[0]; 452448 SEAM result -61h
-1 stored out+0/out+12h (drive
index); [out+16h]=[ebp-234h];
flags 44eed1 s678 SEAM -> [out+8]
word. Time-split tail next slice.
Modelled: path_drivechar_segment_44f034.

Tests: assets 725/725 (C: drive67
index1 x2 field1234 flags81b6,
rel fullpath-drive67 fn61 index
ffffffff fieldffffffff flags masked
ffff, 1-char name fn62 index0),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g498. Slice 682 results (path time segment)

Time @44f07e: convert 4544b7 +
mktime 455e6c SEAMS -> out+1eh
m1. Two blocks: WORD compares
new pair vs cached -> reuse m1
else recompute seam; stores
out+22h/out+1ah. Zero stores
out+10h/36h words, cwde(0) ->
out+4/out+ch, out+2eh/32h, byte
38h=0; out+2ah=buf254 ptr; copy
444b74 SEAM; eax0 shared ret.
Modelled: path_time_segment_44f07e.

Tests: assets 726/726 (m1 store,
word-mask reuse 111, miss2
recompute333, both-miss 222/333,
zero fields word_a1 store2a5000
ret0), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g499. Slice 683 results (codec lazy-init)

Init @44f1e0: [4623a4]!=0 -> eax0
ret; lookup 44ab90("codec"@
45d9b0, desc 46239c) SEAM handle
->[4726a0]; init 44dc20([4623a8])
SEAM -> [4623a4] cached; result0
-> reporter 44abe0(2710h,handle)
SEAM; else eax0 ret. Dispatch
@44f230: eax=[4623a4], edx=0,
call 44dc8c SEAM, [4623a4]=edx.
Modelled: codec_lazy_init_44f1e0,
codec_dispatch_44f230.

Tests: assets 727/727 (cached ret0
storeNone, init0 reporter2710
store0, init500 ok ret0 store500,
dispatch edx0 desc4623a4), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g500. Slice 684 results (codec surface dispatch)

Surface @44f25a: prod=sar16
[desc+2]*sar16[desc+4] imul.
mode[desc+14h]!=0 && prod>
[4623a8] unsigned -> reinit:
44dc8c SEAM, store area, 44dc20
SEAM ->[4623a4]; null reporter
2710h ret0. Dispatch mode cmp3
ja -> reporter 2711h ret0; JT
[44f248]=2c8/2d2/2e4/2f6: mode0
ret [desc+20h]; modes1-3 calls
44f9c4/44f7cc/44f6c4 SEAMS ret
[4623a4].
Modelled: codec_surface_44f25a.

Tests: assets 728/728 (prod200
reinit mode1 retcafe, mode0
retf20 no-reinit, mode4 reporter
2711, small-prod mode2 seam,
reinit-null reporter2710, mode3
retbeef), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g501. Slice 685 results (LZSS decompress)

Decompress @44f9c4: edi=dst
esi=src [esp]=src-end. Token:
efh -> literal src[si+1] si+=2;
<efh unsigned literal si+=1;
else dword token: len=(b0&fh)
|((tok>>4)&f0h), off=(tok>>12)
&fffh, copy len bytes from
dst-base+off overlap bytewise,
si+=3 (len0 -> 0 copies via dec
ffffffffh). Produced>=1000h ->
base+=1000h slide; si<end loop.
Modelled: lzss_decompress_44f9c4.

Tests: assets 729/729 (ABC
literals, match3 off0 ABCABC,
escape ef literal, len0 match
0 copies A, overlap AAAA, empty),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g502. Slice 686 results (RLE decompress)

RLE @44f7cc: esi=src edi=dst
end=src+ebx. ax=WORD[esi] per
token: al<c0h unsigned literal
[edi]=al si/edi++; else count=
al-c0h, fill=ah byte, si+=2,
rep stosb count fill bytes.
Modelled: rle_decompress_44f7cc.

Tests: assets 730/730 (AB literals,
c3 run xxx, c0 run 0 copies,
mixed AyyB, ff run 63 z's, empty),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g503. Slice 687 results (LZSS compress)

Compress @44f820: entry counter
[4726a4] idiv4 table+printf SEAM.
Per pos: limit=min(dist,remaining,
ffh), early-out best>=limit,
longest match >best wins. Emit:
len>2 or len==2 both-bytes>=efh
-> match token (len&fh)|f0h,
((off&fh)<<4)|((len&f0h)>>4),
off>>4; else literal (efh escape
if >=efh). Slide base+1000h when
consumed>=1000h. Inverse s685.
Modelled: lzss_compress_44f820.

Tests: assets 731/731 (ABCABC ->
match f30000, AAAA literals,
efef escapes x2, hello tokens
f6/f5, empty, roundtrip s685),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g504. Slice 688 results (mode3 blocked decompress)

Blocked @44f6c4: memset dst
zero ecx SEAM; while remaining
edx!=0: tag=[ebp], len=tag sar1,
accum+=len, remaining--; accum>
limit unsigned -> reporter 271eh
SEAM end. tag&1: memcpy len from
src+1, remaining-=len, src+=1+len;
even: dst seek len (zero holes),
src+=1. 
Modelled: mode3_block_decompress_44f6c4.

Tests: assets 732/732 (odd copy
AB dstoff2 len16, even seek zeros
dstoff2, over-limit reporter
branch, total0 immediate done
zeros8), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g505. Slice 689 results (rect stage-A gate)

Stage-A @44fc18 head: point-eq
44ae30 SEAM ax!=0 -> contains
44b1f8 s201 SEAM jmp tail 450094.
Else right=x+w-1 bot=y+h-1;
signed16 stages ret0 @44fcb5 iff
x0 beyond both p.x, both p.x>
right, both p.y<y0, both p.y>bot.
Pass -> fcbf second series SEAM.
Modelled: rect_stagea_44fc18.

Tests: assets 733/733 (eq-path
contains ret1, x0-beyond ret0,
right-beyond ret0, below ret0,
above ret0, inside continue
right/bot29), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g506. Slice 690 results (rect stage-B gate)

Stage-B @44fcbf: signed16 series
any-fail -> clip 44fd0a SEAM;
all-pass -> success tail 45008f
SEAM. Order: p1x<rectx, rectx>
p2x, p1y<recty, recty>p2y,
p1x/p2x>right, p1y/p2y>bot.
Modelled: rect_stageb_44fcbf.

Tests: assets 734/734 (inside
success 29/29, p1x-lt clip,
rectx-gt clip, p2x-right clip,
p1y-bot clip, p1y-lt clip),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g507. Slice 691 results (rect clip-left)

Clip @44fd0a first: p1x>=rectx
(word jge) skip to fd7d. Else
interpolate: x1==x2 -> y=0
quirk; else y=y1+(rectx-x1)*
(y2-y1)/(x2-x1) idiv trunc;
store [p1+2]w=y, [p1]w=rectx.
Modelled: rect_clip_left_44fd0a.

Tests: assets 735/735 ((0,0)/
(20,10)@5 -> (5,2), neg slope
(5,8) trunc, degenerate (5,0),
no-clip inside, equality no-clip),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g508. Slice 692 results (rect clips 2+3)

Clip2 @44fd7d p2-left: p2x>=
rectx skip fde6; else y2+
trunc((rectx-x1)(y1-y2)/(x1-x2))
idiv, dx0 -> y0; store rectx.
Clip3 @44fde6 p1-right: p1x<=
right skip fe56; else y2+trunc
((right-x2)(y1-y2)/(x1-x2)),
dx0 -> y0; store right word.
Modelled: rect_clip_p2left_p1right_44fd7d.

Tests: assets 736/736 (p2 clip
(5,17) p1nc, p1 clip (29,6)
p2nc, degenerate (29,0), p2
skip unchanged, both-clip
clip3 uses ORIGINALS (29,3)/
(5,18) R1-proved, equality skip,
p2-degenerate (5,0)),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g509. Slice 693 results (rect clips 4+5)

Clip4 @44fe56 p2-right: skip test
reads p2 STRUCT (post-clip2 x)
vs right jle; interpolate from
ORIGINALS y1+trunc((right-x1)*
(y2-y1)/(x2-x1)), dx0 -> y0.
Clip5 @44fec6 p1-top: skip reads
p1 struct y vs recty jge;
x=x1+trunc((recty-y1)*(x2-x1)/
(y2-y1)), dy0 -> x0.
Modelled: rect_clip_p2right_p1top_44fe56.

Tests: assets 737/737 (both fire
np2(29,4) np1(40,10), struct-x
skip false/false, both degenerate
(29,0)/(0,10)), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g510. Slice 694 results (rect clip6 p2-top)

Clip6 @44ff3b: skip reads p2
struct y vs recty word jge;
interpolate ORIGINALS x=x2+
trunc((recty-y2)*(x1-x2)/
(y1-y2)) idiv, dy0 -> x0; store
[p2]w=x [p2+2]w=recty.
Modelled: rect_clip_p2top_44ff3b.

Tests: assets 738/738 (clip
(30,10), struct-y skip (40,15),
degenerate (0,10), equality
skip), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g511. Slice 695 results (rect bottom clips)

Clip7 @44ffad p1-bottom: struct
sar y vs bot jle skip; x=x2+
trunc((bot-y2)*(x1-x2)/(y1-y2))
from ORIGINALS, dy0 -> x0; store
bot word. Clip8 @45000b p2-
bottom twin: x=x1+trunc((bot-y1)*
(x2-x1)/(y2-y1)). Final contains
450069+ next slice.
Modelled: rect_clip_bottoms_44ffad.

Tests: assets 739/739 (clip7
(6,29) clip8skip, clip8 (14,29),
both degenerate (0,29)x2,
equality-at-bot skips),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g512. Slice 696 results (rect final + interp)

Final @450069: contains p1struct
44b1f8 SEAM ax0 -> ret0; contains
p2struct ax!=0 -> eax1 ret; else
ret0. Interp @45009c: esi=a;
b-c==0 -> ret0; else a+trunc(
(e-b)*(d-a)/(c-b)) idiv ret4.
Rect fn 44fc18 now modelled
head..ret (s689-696 segments).
Modelled: rect_final_contains_450069,
interp_45009c.

Tests: assets 740/740 (both-ok
ret1, p1-fail ret0, p2-fail ret0,
interp10, den0 ret0, trunc3),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g513. Slice 697 results (strpbrk scan)

Scan @455e09: bitmap 458908 SEAM
(esp 20h) from charset edx; per
byte c: idx=c sar3, mask table
[45e014h+c&7]; bitmap&mask!=0 ->
ret str ptr; c==0 -> eax0 ret.
Closes s679 wildcard seam.
Modelled: strpbrk_455e09.

Tests: assets 741/741 (star@4
match, none, quest@2, empty
no-match, charset-NUL truncates
set, offset0), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g514. Slice 698 results (charset bitmap builder)

Builder @458908: esi=bitmap
ecx=charset; memset 44fa50
SEAM zero 32B; per byte until
NUL: idx=c sar3, mask table
[45e014h]=(1,2,4,8,16,32,64,128)
[c&7], bitmap[idx]|=mask.
Closes s697 bitmap seam.
Modelled: charset_bitmap_458908.

Tests: assets 742/742 (*? bits
idx5=4 idx7=128 len32, empty
zeros, NUL-stop zeros, ff idx31
=128, dup idempotent), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g515. Slice 699 results (access wrap)

Wrap @455e53: push ecx,edx,eax;
call 45b4ae thunk SEAM; eax!=0 ->
eax=0 ret; eax==0 -> 453fe8
errno SEAM ret. Used by s680
root checks (inverted sense:
nonzero thunk = ok here).
Modelled: access_wrap_455e53.

Tests: assets 743/743 (nonzero
ret0, zero errno seam, -1 dword
nonzero ret0, 2^32 trunc zero
errno), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g516. Slice 700 results (DOS time unpack)

Unpack @455e6c: tm fields from
date/time words: year=((d&fe00h)
>>9)+50h [esp+14h], day=d&1fh,
mon=((d&1e0h)>>5)-1, hour=
(t&f800h)>>11, min=(t&7e0h)>>5,
sec=(t&1fh)*2, isdst=-1; mktime
4528f6 SEAM ret.
Modelled: dos_unpack_455e6c.

Tests: assets 744/744 (2024-06-15
13:45:30 fields exact ret999,
zero words year80 mon-1),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g517. Slice 701 results (ldouble round helper)

Round @458946: copy A pair to B;
expbits=hi&7ff00000h: ==0 -> zero
B; >=43300000h -> zero A (xchg
back); e=exp-3ffh jb -> zero B.
Normal: mask build (fff00000h sar
e / rcr path e>14h), B&=masks,
~masks&A -> 458a21 s626 SEAM,
sign OR from orig hi, store A.
Modelled: ldouble_round_458946.

Tests: assets 745/745 (1.0 normal
a(0,0) b(0,3ff00000), exp0 zero-b,
huge zero-a, underflow zero-b,
e21 masks b(80000000,41412345)),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g518. Slice 702 results (hex u64 accumulate)

Hexparse @4589d6: esi=str;
acc64 loop until NUL: acc=
acc*2*2+old*... x10 via adds/
adcs then acc+=(byte&0fh);
end: u64->double 458a21 s626
SEAM (edi=43300000h) store dst
pair (push-saved edx pop ebp).
digit=byte&15 (a-f -> 1-6).
Modelled: hex_u64_double_4589d6.

Tests: assets 746/746 (0 acc0
pair0, 123 acc123, ff acc66,
A acc1, NUL-stop 12, empty0),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g519. Slice 703 results (pow-scale head)

Head @458a72: ecx=[ebp+10h]
ebx=[ebp+14h]; eax==ecx je
skip-scale; else push ecx-eax,
[ebp+ch], [ebp+8] call 458ab3
pow10 s627 SEAM fstp [ebp+8].
Then 4597ea double->u64 s636
SEAM (edx=ebx), 4597b0 digit
count s637 SEAM (eax=ecx);
ret 10h eax=count result.
Modelled: pow_scale_head_458a72.

Tests: assets 747/747 (equal
skip ret42 conv777 diff0,
scaled diff7, negative diff
wrap fffffff9), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g520. Slice 704 results (abnormal termination wrap)

Wrap @458bd0: call [46296c]
exp-thunk SEAM result discarded;
push edx; edx=0ffh; eax=
"ABNORMAL TERMINATION\r\n"
@45dcd8; call 45a0cb exit-stub
SEAM; pop edx ret.
Modelled: abnormal_term_458bd0.

Tests: assets 748/748 (branch
abnormal_seam edx0xff msg45dcd8
step0 thunk), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g521. Slice 705 results (heap size-adjust head)

Adjust @458be8 head: ds=edx;
size0 -> ret0; size+0bh overflow
jb -> ret0; align8; adj=max(a,10h)
via cmc/sbb mask (a>=10h keeps
a then +10h back); adj >
[desc+14h] largest ja ->
ret0. Else free-list walk SEAM.
Modelled: heap_size_adjust_458be8.

Tests: assets 749/749 (zero fail,
size1 adj16 ready ==largest16,
size5 adj16 ready, overflow
fail, size100 adj104 ready),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g522. Slice 706 results (heap walk/split)

Walk @458c0c: esi=[desc+ch]
first free, edi=[desc+10h];
adj<=edi unsigned -> override
esi=[desc+28h], edi=0. Loop:
edx=[esi] size; adj<=edx jbe
fit; else edi running max via
cmc mask, next=[esi+8] until
sentinel [desc+20h]; exhausted
[desc+14h]=edi ret0. Fit:
rem=size-adj; [desc+10h]=edi;
inc [desc+18h]; rem<10h jb ->
whole-block unlink + dec
[desc+1ch]; else split newblk
=esi+adj head=newblk [newblk]=
rem [esi]=adj links. Common
[esi]|=1 used, ret esi+4.
Modelled: heap_walk_split_458c0c.

Tests: assets 750/750 (32/[16,64]
split idx1 rem32, 32/[40] whole
idx0 rem8, 32/[16,16] fail_zero,
32/[48] split rem16 boundary,
16/[16] whole rem0),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g523. Slice 707 results (heap bin walk)

Bin walk @458d15 (free-insert
search after s514 bin index):
edi=esi+[esi] next block; loop:
[edi] free (bit0=0) je -> insert
@458d4e; ==ffffffffh sentinel je
-> recheck @458d2d; else skip
used block edi+=size&~1h,
dec attempts eax jne loop;
exhausted -> recheck. Attempts
0 wraps to ffffffffh (bin0 path
walks on). Modelled:
heap_bin_walk_458d15.

Tests: assets 751/751 (2 attempts
2 used -> recheck0, sentinel ->
recheck4, 1 attempt boundary ->
recheck0, 0 attempts wrap ->
free_found idx1 left ffffffffh,
immediate free idx0),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g524. Slice 708 results (heap recheck walk)

Recheck @458d2d (after bin walk
s707 exhausted/sentinel): edi=
[ebx+ch] head; esi>=head jae ->
start=head else edi=[ebx+28h];
loop cmp esi,edi jb -> pred
insert @458d4e; edi=[edi+8]
next; 3-hop unroll jmp 458d37
= plain loop. Pred = first addr
> esi unsigned; walk end ->
sentinel pred. Modelled:
heap_recheck_walk_458d2d.

Tests: assets 752/752 (head start
pred idx1 1200h, head28 start
pred idx0, beyond-end sentinel,
esi==head equality start=head
pred idx1), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g525. Slice 709 results (stack probe)

Probe @459148: push edx save;
eax=fs:[8] edx=eax=F; call
[4626b4] getter SEAM -> cell;
cmp F,[cell] W jbe -> grow:
store W=F, reread cell, ret
esp-F; else fast ret esp-F
watermark untouched. entry edx
saved/restored only; ret uses
esp-4(push)-F. Modelled:
stack_probe_459148.

Tests: assets 753/753 (F800<=W1000
grow wm800 ret1f7fch restored
edx, F800>W7ff fast wm7ff,
F==W grow boundary),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g526. Slice 710 results (mktime head)

Head @4528f6: mon idiv 12
(trunc quot/rem, sar31 trick);
raw year signed < f4fb7ea1h
(-184607327) -> ret -1; year+=
quot, while rem<0 year-- rem+=12;
year<0 -> ret -1. Leap 456493
(year+1900: &3 / %100 / %400)
picks cum-days table @45dfd8 /
@45dff2 (values read from
binary). days=365y+(y+3)/4 sar
+cum[mon]+mday-1-(y!=0);
secs=(h*60+m)*60+s; while secs<0
days-- secs+=86400. Tail
4568da/456b6e/462898/46289c
tz-isdst SEAM. Modelled:
mktime_head_4528f6.

Tests: assets 754/754 (2024-06-15
13:45:30 days45456 secs49530 leap1,
mon-1 normalize 11/123 leap0
days45259, raw-bound -1 ret,
bound== -184607327 -> negyear -1,
mon-13 negyear, neg-secs
45289/86310, epoch0 days0 leap0,
year100 leap1), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g527. Slice 711 results (mktime tail)

Tail @4529b8: call 4568da/456b6e
SEAMS; esi+=[462898] tz; isdst<0
signed -> call 4565e7 auto SEAM;
isdst>0 -> esi-=[46289c] dst;
while esi<0 days-- esi+=86400;
days<63deh(25566) signed jl -> -1;
==25566: secs-86400 t, tz<=0 -> -1,
t<0 -> -1 else ret t; >25566:
ret=esi+(days-25567)*86400 via
shl/sub chain. Modelled:
mktime_tail_4529b8.

Tests: assets 755/755 (2024-06-15
13:45:30 auto-dst ret1718459130,
isdst0 no-auto same ret, isdst1
dst3600 ret1718455530, tz3600
ret1718462730, days25565 -1,
edge25566 ret3601 / tz0 -1 /
small-secs -1, neg-secs rollover
days29999 ret383011100),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g528. Slice 712 results (errno mapper)

Mapper @453f97: call 455172
TLS-store(+8) SEAM; input==7bh
-> code1; ==ceh -> 9; ==b7h ->
7; else clamp idx>13h -> 13h,
code = dword[idx+4627a5h] sar
18h (top byte signed, table
read from binary DGROUP);
call 45514d set-errno SEAM;
ret -1. Modelled: errno_map_453f97.

Tests: assets 756/756 (123->1,
206->9, 183->7, idx0->0, idx1->11,
idx3->-1 sign byte, idx5->36,
idx13h->0, 14h clamped->0,
ffffff7bh 32-bit != 7bh table),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
Falsifier note: clamp mutant
(v<=13h -> v<13h) survives but is
output-equivalent for all inputs
(v==13h gives idx13h in both
arms; binary jbe-keep likewise) --
waiver accepted per s685/s701
equivalent-mutant precedent.

## 5g529. Slice 713 results (heap alloc tiers)

Alloc @44dc20: ebx=size; GlobalAlloc
[4731ec](0,size) SEAM ok -> shared
ret @44dc66. Fail: call 443718(size)
commit SEAM; result < size unsigned
-> ret0 NO retry (@44dc3e-43); >= ->
GlobalAlloc retry ok -> ret; fail ->
443718(7fffffffh) SEAM + GlobalAlloc
ret whatever (@44dc52-66). 3 tiers.
Modelled: heap_alloc_44dc20.

Tests: assets 757/757 (tier1 ga1 ptr0
ret, commit80<100 ret0 no ga2 step,
commit==size tier2 ga2 ret boundary,
ga2 fail tier3 ga3 ret),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g530. Slice 714 results (heap calloc)

Calloc @44dc6c: ebx=edx imul
ebx,eax total=size*count wrap;
call 44dc20 s713 alloc; ptr!=0
-> xor edx call 44fa50 s630
memset-zero SEAM ret ptr; ptr==0
-> ret 0 no memset. Modelled:
heap_calloc_44dc6c (composes
heap_alloc_44dc20).

Tests: assets 758/758 (4x40=256
zeroed ga1, commit-short null
ret0 no-memset step, 10000h^2
wrap total0 zeroed, 3x7=21
tier2 zeroed), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g531. Slice 715 results (heap strdup)

Strdup @44dc9c: repnz scasb
strlen (ecx=ffffffffh..not/dec
+1 = len+1); call 44dc20 s713
alloc SEAM; ptr==0 -> ret0 exit;
else 2-byte/iter copy incl NUL
(@44dcbe-d4), ret dst. Depiction
end w/o NUL maps to NUL (seam).
Modelled: heap_strdup_44dc9c.

Tests: assets 759/759 (abc\0junk
size4 copied4 ga1, empty size1,
ab commit-short null ret0 no-copy,
abcd commit3<5 null size5,
a\0bc tier2 size2 copied),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g532. Slice 716 results (heap free wrapper)

Free @44dc8c: push ecx/edx;
push eax; BYTE[eax]=55h poison
(no null check); call [4731f0]
GlobalFree SEAM; pops ret eax=
GlobalFree result. Modelled:
heap_free_44dc8c.

Tests: assets 760/760 (freed
poison55 ret0 steps exact,
gf-result passthrough ret),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g533. Slice 717 results (heap realloc wrapper)

Realloc @44dce0: push ecx;
push 2; push edx; push eax;
call [473200] GlobalReAlloc
SEAM (ptr,size,flags=2) pop
ecx ret eax=result. Modelled:
heap_realloc_44dce0.

Tests: assets 761/761 (realloced
flags2 ret passthrough steps
exact, null-result ret0),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g534. Slice 718 results (word zero store)

Store @44dcf0: push esi;
esi=eax(out1); WORD[ecx]=0;
ax=WORD[ecx] eax&=ffffh
(zero-extend => 0); [ebx]=eax
[edx]=eax [esi]=eax; pop esi
ret. All outs store 0. Modelled:
word_zero_store_44dcf0.

Tests: assets 762/762 (stored_zero
value0 outs three ptrs steps
exact, all-zero inputs),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g535. Slice 719 results (stream open)

Open @44dd09: sub esp,140h buf;
push buf/eax call 45b5a4 open
SEAM -> handle ecx; ==-1 -> store
-1 out, call 453fe8 errno SEAM
ret -1. Else mode edi==0 ->
ffffffe7h default; call 45453c
SEAM; ==0 -> store -1, close
45b59e SEAM, eax=2 -> 453f97
s712 errno-map ret -1; else
store handle+[out+4]=mode,
call 454501 register SEAM
ret 0. Modelled: stream_open_44dd09.

Tests: assets 763/763 (opened
handle7 mode20 ret0, mode0 ->
out1 ffffffe7, open -1 fail no
setmode step, mode-fail errno
code5 via s712), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g536. Slice 720 results (stream resume)

Resume @44dd79: sub esp,140h;
esi=stream eax; push buf,
[esi] handle, call 45b598 seek
SEAM; eax==0 -> 453fe8 errno
SEAM ret -1. Else edx=[esi+4]
mode eax=[esi] call 45453c
setmode SEAM; eax==0 -> errno
ret -1; else call 454501
register SEAM ret 0. Modelled:
stream_resume_44dd79.

Tests: assets 764/764 (resumed
ret0, seek0 fail -1 no-setmode,
mode0 fail -1, seek ffffffff
nonzero resumed), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g537. Slice 721 results (segment commit walk)

Commit @443718: req==0 -> zero
path walk listA [47150c] full
(edx=0, flag untouched). Else
word [461dd8] sete-toggle store
back: was0 -> listA stride4,
was!=0 -> listB [471510] stride8.
Walk: 4437bc(node,req) SEAM
acc+=ret; next-null or acc>req
unsigned exit; ret accum.
Modelled: segment_commit_443718.

Tests: assets 765/765 (flag0 A
3x40 retc0 flag1, flag1 B acc==req
continue ret180 flag0, acc>req
early stop 1 node, req0 full walk
ret15 flag7 kept, empty A ret0,
flag5 -> B flag_out0),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g538. Slice 722 results (segment node gate/free)

Node @4437bc: seg eax==0 or
dword[eax+1ch]!=52474d52h
'RMGR' -> eax=0 exit. req!=0 ->
commit path SEAM @44382e.
req==0 free walk @4437f0:
chain [ebp+ch]; flag byte
[blk+17h]&1 -> 44dc8c free
s716 SEAM + 44e5a4 unlink
SEAM accum size+4 else skip.
Ret accum. Modelled:
segment_node_4437bc.

Tests: assets 766/766 (null seg
bad_sig 0, bad magic bad_sig 0,
req500 commit_seam None, walk
100/200skipped/40 -> 328 freed2,
empty chain 0), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g539. Slice 723 results (segment commit path)

Commit @44382e: best-fit search
smallest flagged block with
size>=req (unsigned; strictly
smaller replaces); best found ->
free it (44dc8c+44e5a4 SEAMS)
ret size+4. No best: chain==0 ->
ret0; else free-all loop frees
flagged blocks (check-first
accum<req*8 unsigned) ret accum.
Modelled: segment_commit_path_44382e.

Tests: assets 767/767 (best idx2
ret104, free-all chain-end ret308,
target req*8 ret86c freed11 of12,
empty ret0, none-flagged ret0,
size==req qualifies ret104),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g540. Slice 724 results (find thunks)

Thunks @45b5a4/@45b59e: single
jmp [4734d8]/[4734d4]. PE import
parse: KERNEL32.FindFirstFileA /
KERNEL32.FindClose. Open/close
calls of 44dd09 stream functions.
Pair with s590 FindNextFileA
thunk model. Modelled:
iat_findfirstfilea_45b5a4,
iat_findclose_45b59e.

Tests: assets 768/768 (slot+import
+ret passthrough both, steps
exact, handle passthrough),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g541. Slice 725 results (frame sequence)

Seq @4438f0 (ret8): arg1/arg2
frame loads; ebx&=ffffh; call
453898 SEAM gate!=0 -> 44ad44
reporter SEAM ret. Else pack
word buf [cx | ax<<16] via
43fa40 SEAM; call 453930 SEAM
twice (ebx=4/buf then ebx=arg2);
either !=0 -> reporter ret.
Else 4539a8 SEAM xor eax ret0.
Modelled: frame_seq_4438f0.

Tests: assets 769/769 (ok ret0
buf cx abcd ax5678 masked,
fail1/2/3 reporter branches
distinct ret7777h), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g542. Slice 726 results (micro-cluster)

Cluster @44397c-4439b7: forwarder
ebx&=ffffh eax=[eax] tail-jmp
453674 SEAM; word getter eax==0
-> ret0 else ax=[eax+4] (upper
bits kept); list find key edx vs
[+10h] chain dword + bx word@+4,
next +8, ret node/0. Modelled:
frame_fwd_44397c, get_word4_443989,
list_find_443998.

Tests: assets 770/770 (fwd masked
5678 ret passthrough, word null/head
ret aaaa1234 upper-kept, find idx0
dword+word match, idx1 word match,
miss 0, empty not_found),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g543. Slice 727 results (tag printable validator)

Validator @4439dc: per byte
idx=(byte+1)&ffh test table
[45de98h+idx] bit3 je ret0;
all 4 pass ret1. Table bit3
set idx33..127 (95 contiguous,
read from binary) = byte in
20h..7eh printable. Modelled:
tag_printable_4439dc.

Tests: assets 771/771 (ABCD ok,
byte0 1fh fail, byte3 7fh fail,
byte3 00 fail, 7eh edge ok,
20h edge ok), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g544. Slice 728 results (sig predicate + bool norm)

Sig @4439bc: eax==0 or
[eax+1ch]!=52474d52h -> ret0
else ret1. Bool @4439d4:
test/setne al, xor ah,ah --
ret=(in&ffff0000h)|(in!=0)
(bits31:16 kept, 15:8 zeroed).
Modelled: segment_sig_ok_4439bc,
bool_norm_4439d4.

Tests: assets 772/772 (sig ok1,
null0, badmagic0, bn 0->0 1->1
12345678->12340001 ffff0000->
ffff0001 100h->1), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g545. Slice 729 results (tag store)

Store @443a48: [esp]=eax local;
copy 4 bytes LE to global buf
471518h (count-down loop), NUL
at +4, ret eax=471518h buf ptr.
Pairs with s727 validator (same
tag buffer family). Modelled:
tag_to_buf_443a48.

Tests: assets 773/773 (ABCD bytes
65,66,67,68,0 ret471518h, mixed
0,33,126,127,0, zero word),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g546. Slice 730 results (segment list walkers)

Tail @443a7c: call 44e70c lock
SEAM on desc 471504h; ax!=0 ->
exit eax=lock-ret; listA null ->
exit lock-ret; else walk each
seg [+ch] chain via +4 (inner
ends eax=0), next seg +4; walked
exit ret0. Valid @443ab0: call
44e9a8 SEAM; listA null -> ret1;
per seg null or [seg+1ch] magic
!= RMGR -> ret0; all pass ->
ret1. Strides A: seg+4, chain+4.
Modelled: segment_tail_walk_443a7c,
segment_list_valid_443ab0.

Tests: assets 774/774 (lock busy
ret passthrough, empty lock-ret,
walked ret0, empty-chain walked0,
valid empty1/all-ok1/bad-idx1/
null-idx0), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g547. Slice 731 results (tag find copy)

Find @443af1: stack outslot;
edx=74786574h 'text' tag ecx=0
ebx=0 call 44334c find SEAM;
==0 -> ret0. Else ebx=63h
bounded-copy 444b74 s591 SEAM
to buf 47151dh, call 44358c
register SEAM, ret buf ptr.
Modelled: tag_find_copy_443af1.

Tests: assets 775/775 (not-found
ret0 no-copy step, found ret
47151dh count63h steps exact),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g548. Slice 732 results (ident selector)

Selector @444a8c: mode jb/jbe/je
dispatch: 0 -> sscanf fmt
'@45cbf0 $Id: %[^.].c' into
471638h; 1 -> '@45cc00 $Id: %*s
%s' into 471624h; 2 -> '@45cc0c
$Id: %*s %*s %[^ ]' into 471610h;
else ret0. Strings read from
binary. Modelled: ident_parse_444a8c.

Tests: assets 776/776 (mode0/1/2
buf+fmt exact, mode3 bad ret0,
ffffffff bad_mode), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g549. Slice 733 results (seg list format)

Format @443b40: unlock SEAM;
byte0 out=0; loop listA segs:
443af4 find-copy s731 SEAM;
present -> ident mode2+5 arg1 /
mode1 arg2 (444a8c s732 SEAMS),
absent -> empty 45cbc0 args;
sprintf 44de30 SEAM '%s: %s %s, '
(field18,arg2,arg1) to tmp;
len(tmp)+len(out)>=cap unsigned
-> exit ret out NO append; else
strcat append; next seg ret out.
Modelled: seg_list_format_443b40.

Tests: assets 777/777 (empty list,
one present seg text exact,
capacity14 boundary exit no-append
(cap15 appends; piece len14),
absent-name 'seg:  , ', two-seg
accumulate), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g550. Slice 734 results (timer init + wraps)

Init @443c40: lookup 'timer'
@45cbd0 in table 461e14h via
44ab90 SEAM -> [4715dch],
xor eax ret0. WrapA @443c5c:
push0, ecx=ebx ebx=edx edx=0
call 443cb8 core SEAM ret.
WrapB @443c6c: same shuffle
but edx = eax!=0 ? eax : 1.
Modelled: timer_init_443c40,
reg_wrap_a_443c5c, reg_wrap_b_443c6c.

Tests: assets 778/778 (init
stored/ret0/name+table vas,
wrapA shuffle core fields,
wrapB edx default1/from-eax),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g551. Slice 735 results (timer register core)

Core @443cb8: ebx==0 -> push
2710h+handle[4715dc] reporter
44abe0 SEAM ret0; else pool =
flag[47160a]==0 ? 4715e0h :
4715f4h, 44e3b0 insert s500
SEAM size1ch; alloc==0 ->
same reporter ret0; else fill
node [+0]=edx [+4]=eax [+8]=ebx
[+ch]=ecx [+10h]=flag?2:0
[+12h]=stackarg word [+14h]=
[471608h] [+16h]=node magic
[+1ah]=baabh; ret node.
Modelled: timer_register_core_443cb8.

Tests: assets 779/779 (ebx0
reporter ret0, allocfail flag1
reporter pool4715f4, success
flag0 fields exact pool
4715e0, flag1 word10=2 pool
4715f4), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g552. Slice 736 results (timer node dispatch)

Dispatch @443d84: node==0 ->
reporter 2712h/44abe0 SEAM ret
reporter eax. word[node+10h]==2
-> word1a=0, unlink pool4715f4h
SEAM ret0. Else flag[47160ah]!=0
-> word10=1 ret0 NO unlink;
flag==0 -> word1a=0 unlink
pool4715e0h SEAM ret0. Unlink
arg=[node+16h]. Modelled:
timer_node_dispatch_443d84.

Tests: assets 780/780 (null
reporter passthrough, word2
f4/word1a0, word1 flag7777h
mark word10=1 no-unlink,
word0 flag0 e0/word1a0),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g553. Slice 737 results (timer key walk)

Walk @443de8: cx=eax key word;
list [4715e8h]: word14 match ->
flag[47160ah]!=0 ? word10=1 mark
: word1a=0+unlink pool4715e0h
SEAM; continue walk. List
[4715fch]: match -> word1a=0+
unlink pool4715f4h SEAM. Ret
eax residue seam. Modelled:
timer_key_walk_443de8.

Tests: assets 781/781 (flag1
mark+fc-unlink actions, flag0
e8-unlink_e0, empty walked [],
fc-only match unlink_f4),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g554. Slice 738 results (timer tick head)

Head @443e70: word[461e0eh]!=0
-> inited-seam @443fe3. Else
flag[47160ah]=1; cached==0 ->
444d10 tick SEAM1 store cache;
444d10 SEAM2; tick2<cache
unsigned -> store min cache;
elapsed=tick2-cache; ==0 ->
zero-seam @443fd4 else
elapsed-seam @443ecc. Modelled:
timer_tick_head_443e70.

Tests: assets 782/782 (inited
seam, cache-init+min50 zero,
elapsed50 positive, equal zero,
wrap elapsed ffffffe0 unsigned),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g555. Slice 739 results (timer expiry walk)

Walk @443ecc: word14==[461e10h]
global (zero-ext cmp) skip;
word10!=0 skip; elapsed<
countdown -> partial subtract
store; else fire cb SEAM:
cb-word10==1 -> done no-store;
period==0 -> word10=1 mark THEN
lockcheck; else budget=elapsed-
rep0 budget<=period ? store
period-budget : store0; rep!=0
loop budget<=period or word10
==1 -> store period-budget else
refire budget-=period. Lockcheck
44e708 SEAM==0 -> phase2 exit
else next node. Modelled:
timer_expiry_walk_443ecc.

Tests: assets 783/783 (skip-global,
skip-word10, partial50, mark1,
once-done, reschedule80 fires3,
rep0 store0, lock0 phase2-exit
truncates walk, mark1-lock-exit,
elapsed==countdown fires),
engine 66/66, sdl 19/19, viewer 6/6, blk0 17/17.

## 5g556. Slice 740 results (timer phase2 cleanup)

Phase2 @443f7e: walk listE8
word10==1 -> word1a=0 + unlink
pool4715e0h SEAM; walk listFC
word10=0 all; call 44e830
transfer s661 SEAM (4715e0h/
4715f4h). Common tail @443fd4
(zero-elapsed entry too):
[4715d8h]=tick2 flag[47160ah]=0
ret. Timer tick fn complete
head..ret (s738+s739+s740).
Modelled: timer_phase2_443f7e.

Tests: assets 784/784 (zero-tail
ret tick2 cached flag0, phase2
unlinked marked2 fc-zeroed2
cached99 ret7777h, empty lists),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g557. Slice 741 results (busy waits)

Waits @443fec/@444018: deadline=
now+dur wrap; signed now>=deadline
exit; loop remaining=deadline-now
unsigned >dur exit; (443fec calls
443e70 tick-process s738) tick
444d10 SEAM; signed now<deadline
loop else exit ret last-now.
Modelled: busy_wait_443fec,
busy_wait_plain_444018.

Tests: assets 785/785 (dur0
exit-initial used1, [100,120,160]
deadline150 used3 tickstep only
in 443fec, backward-jump
exit-remaining used2, wrap
deadline10h exit), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g558. Slice 742 results (adjust + tick init)

Adjust @444040: tick1 SEAM,
elapsed1=now-cache, ebx=cd-
elapsed1 (DEAD, overwritten),
tick2 SEAM; ret=cd-(now2-
cache) recomputed wrap.
Init @444070: word[461e0eh]!=0
-> ret; set word=1, tick SEAM
store [4715d0h] start tick.
Modelled: remaining_adjust_444040,
tick_init_444070.

Tests: assets 786/786 (adjust
850 both signs, init stored
ret tick, already ret None,
word-mask high-bit inited),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g559. Slice 743 results (timer reset + set-global)

Reset @444090: word[461e0eh]==0
-> ret eax-preserved; else
word=0, tick SEAM, cache+=
tick-start[4715d0h] rebase store
ret elapsed. Set-global @4440c4:
word!=0 -> ret; [461e10h]!=-1 ->
ret; eax&=ffffh store global,
tick SEAM store [4715d4h] ret.
Modelled: timer_reset_444090,
timer_set_global_4440c4.

Tests: assets 787/787 (not-inited
passthrough, reset elapsed1050
cache2050, set-global ax5678h
stored tick, already-set,
inited-skip), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g560. Slice 744 results (unset-global + word io)

Unset @4440ec: [461e10h]==-1 ret
preserved; else global=-1, tick
SEAM, cache+=tick-[4715d4h]
rebase ret elapsed. Wordset
@444120: [471608h]=ax ret eax
unchanged. Wordget @444128:
ax=[471608h] ret upper-kept.
Modelled: timer_unset_global_4440ec,
word471608_set_444120,
word471608_get_444128.

Tests: assets 788/788 (already
passthrough, unset elapsed1050
cache2050 global-1, set stored
5678h ret unchanged, get ret
aaaa1234h upper-kept),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g561. Slice 745 results (word push/pop)

Push @444138: cursor[461e1ch]
>=4715d0h unsigned -> reporter
271eh ret; else old cur word to
slot[cursor], cursor+=2, cur=ax.
Pop @44417c: cursor<=471590h
unsigned -> reporter 271dh ret;
else popped=slot[cursor-2],
cursor-=2, cur=popped,
ret upper-kept eax. Modelled:
word_push_444138, word_pop_44417c.

Tests: assets 789/789 (push ok
fields+ret preserved, overflow
==end reporter, just-below-end
pushed, pop ok upper-kept ret,
underflow ==base reporter),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g562. Slice 746 results (fmt classify ladder)

Ladder @4441d5: unsigned cmp
tree on char: class arms by
range (58h->mE0, 68h->m10, 75h->
m40, 78h->mE0, 61h->mC0, 62h->
m02, 42h->m02, 48h->m10, 4ch->
m80, 55h->m40, 39h->m20, 6ch->
m80) compute ebx=table
[45de98h+(next+1)]&mask;
0 -> ret1 else consume-loop
SEAM @4443a0; '@' arm needs
next==A-char(b_next vs [edx]); 'Z'/'z' direct
consume via 444392; invalid
ret3. Modelled: fmt_classify_4441d5.

Tests: assets 790/790 (X consume
e0 / ret1 zero-bit, Q ret3, @@
consume / @x ret1, z consume,
h m10 consume, 9 m20 consume),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g563. Slice 747 results (fmt pair walk)

Walk @4441c2: A0==0 or B0==0 ->
endcheck; loop ladder s746
(B-char/A-char): ret1/ret3 exit
immediate; consume: bh=A[i+1]
adv both; bh==0 or B[j]==0 ->
endcheck: both NUL ret0 else
ret2. Modelled: fmt_pair_walk_4441c2
(composes fmt_classify_4441d5).

Tests: assets 791/791 (aa/XX
match0 iter2, empty match0,
a/empty mismatch2, Q ret3,
a/X match0, aa/X mismatch2),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g564. Slice 748 results (vsprintf head)

Head @4443d0: count slot0;
arg1/arg2 null -> xor eax
ret0; fmt[0]==0 or buf[0]==0
-> countret @4444d8 (eax=
[esp+100h] count); else
copy/format loop SEAM.
Modelled: vsprintf_head_4443d0.

Tests: assets 792/792 (null-arg
either ret0, fmt0-empty ret0,
buf0-empty ret count7,
loop-seam ret42), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.
Note: s747 audit also fixed the
s746 '@'-arm (b_next vs A-char,
delta-verified).

## 5g565. Slice 749 results (vsprintf dispatch+literal)

Dispatch @44444c: tmp NUL;
'S'/'s' -> string handler
444476 SEAM; 'd'/'D' ->
dword handler 4444a9 SEAM;
else reload-loop 4444c7.
Literal @444426: copy buf
chars to tmp while fmt==cl
and buf!=0; exits buf0-empty /
fmt-mismatch / buf-exhausted
to dispatch. Modelled:
vsprintf_dispatch_44444c,
vsprintf_literal_444426.

Tests: assets 793/793 (S/s
string, d/D dword, A reload,
hello run buf-exhausted,
fmt-mismatch tmp 'h',
empty-buf dispatch),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g566. Slice 750 results (atoi core)

Atoi @4523db: skip while table
[(b+1)&ffh]&2 (space class);
sign '+'/'-' skip one (cl saved);
digits while table&20h:
acc=acc*10+(byte-30h) wrap;
negate if cl=='-'. Callee of
vsprintf dword handler. Table
@45de98 depiction param.
Modelled: atoi_4523db.

Tests: assets 794/794 (123 idx3,
'  -45x' ffffffd3h idx5, +7,
abc 0, 9999999999 wrap
1410065407, '-' 0, INT_MIN
80000000h), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g567. Slice 751 results (vsprintf handlers + reload)

String handler @444476: copy tmp
bytes (pairs incl NUL) to vararg
out [ebp]; count++; ebp+=4; jmp
reload. Dword handler @4444a9:
call atoi 4523db (s750) on tmp,
store eax to [ebp] dword; count++;
ebp+=4; fallthrough reload.
Reload @4444c7: cl=[fmt]; 0 ->
countret eax=count; else @444413
buf[0]==0 -> countret; else loop
head @44441c. Vsprintf 4443d0 loop
now modelled head-to-ret modulo
entry/literal glue (s748/s749).
Modelled: vsprintf_string_handler_444476,
vsprintf_dword_handler_4444a9,
vsprintf_reload_4444c7.

Tests: assets 795/795 (hi+NUL
copied3 count1 adv4, empty tmp
copied1, abc past-end depiction
copied4 count wrap0, -45 stored
ffffffd3h idx3 count3, 123 count1,
reload fmt-end/buf-empty countret,
loop-head seam), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g568. Slice 752 results (ring slot store)

Store @444d1c: [461e58h] counter
inc; signed cmp 4 jl keep else
reset 0; slot=471656h+idx*5; copy
input dword 4 bytes; [slot+4]=0;
sanitize each of 4 bytes: <20h or
>7ah -> '.'; ret eax=slot.
Modelled: ring_slot_store_444d1c.
Note: tick getter 444d10 already
modelled s254 (GetTickCount IAT
[4731e8] verified); 443d5c driver
already modelled s367.

Tests: assets 796/796 (idx1 kept
slot 47165bh ABCD, idx4->reset0
slot base, bytes 41/01/7b/7a ->
A..z idx3, wrap ffffffff->kept0
bytes 20/1f/7a/7b -> ' .z.'),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g569. Slice 753 results (dword find + path bool)

Find @444d9c: [eax]==0 -> ret0;
loop cmp edx,[eax] hit -> ret
eax entry ptr; else ecx=[eax+4],
eax+=4, ecx!=0 loop else ret0.
Bool wrap @444db4: call path head
44ef7d SEAM (s679); cmp eax,-1
setne al; xor ah,ah (upper16
kept). Modelled: dword_list_find_444d9c,
path_head_bool_444db4.

Tests: assets 797/797 (20 found
idx1 ptr5004h, 30 found idx2
[last, next0], 99 not-found,
first-zero not-found, [7] idx0,
-1 bool0 ffff0000h, val bool1
12340001h), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g570. Slice 754 results (dual-open head)

Head @444dcc: saves in1/in2/ebx;
path head 44ef7d SEAM; ==-1 full32
-> xor ret0 via shared epilogue
@444f1c; else store [buf+16h]
field104c; fopen 'rb' @45cc24 SEAM
44e02e null -> ret0; fopen 'wb'
@45cc28 SEAM null -> fclose read
44ec90 SEAM ret0; else body
@444e5d. Modelled: dual_open_head_444dcc.

Tests: assets 798/798 (path-fail
ret0 field None, rb-null ret0
field stored, wb-null fclose-seam
ret0 handles pinned, both-ok body
handles, fffffffe path body),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g571. Slice 755 results (dual-open body head)

Body @444e5d: pct [esp+1054h]=0,
edi=0; read loop @444e68 call
451bfb SEAM; esi=result; 0 ->
close both 44ec90 SEAMs eax=1
ret1; write call 4521f5 SEAM;
eax!=esi -> close both, error
44ab68 SEAM eax=in2 [1048h],
xor ret0; equal -> percent
@444eca. Modelled:
dual_open_body_head_444e5d
(per-iteration depiction).

Tests: assets 799/799 (read0
done-ret1, write-mismatch ret0
error-arg in2, equal percent-seam,
read1/write0 mismatch), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g572. Slice 756 results (dual-open percent)

Percent @444eca: total+=read;
pct=total*100 div field104c
unsigned; pct==prev -> loop
@444e68; callback [1058h]==0 ->
loop no-store; else store pct,
call callback SEAM arg=pct,
loop. Divisor0 #DE depicted
seam. Dual-open fn 444dcc now
modelled head-to-ret (s754-756).
Modelled: dual_open_percent_444eca.

Tests: assets 800/800 (q6
callback stored6, unchanged6
no-call, null-callback no-store0,
divzero seam total12, wrap total0
q0 unchanged, unsigned q45776),
engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g573. Slice 757 results (disk free product)

Wrapper @444f28: 4 out slots;
GetDiskFreeSpaceA [4731dch]
KERNEL32 SEAM stdcall args
root eax, &sectors &bytes/sec
&free &total; ret = free *
sectors * bytes/sec imul wrap;
callee result/total ignored.
Modelled: disk_free_product_444f28.

Tests: assets 801/801 (1000hx8x512
=1000000h product, wrap fffffff8h,
callee-1 ignored ret1, callee0
still product), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g574. Slice 758 results (sprite thread init)

Init @444f68: ecx=eax ebx=edx
saved; call 44ab90 SEAM 'sprite'
@45ccb8 desc 461e90h; store
[47166ch]; call 44e1a0 SEAM
ignored; cb1 0 -> default zero-stub
444f60h (xor eax; ret bytes) else
keep -> [471684h]; cb2 0 -> ret-stub
444f64h else keep -> [471688h];
xor eax ret0. Modelled:
sprite_thread_init_444f68.

Tests: assets 802/802 (both kept
stores, both defaults taken 444f60/
444f64, mixed kept/default),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g575. Slice 759 results (sprite list run gate)

Gate @444fb4: call 44e70c SEAM
is-empty s398 on desc 471670h;
test ax,ax jne skip; ax==0 ->
call 44eaac SEAM cb-iterate s667
edx=4452fch fn ptr; ret callee
result kept. Modelled:
sprite_list_run_444fb4.

Tests: assets 803/803 (empty1
skip ret1, nonempty0 ran ret7777h,
ax0-upper-set ran [16-bit test],
ax1-upper-set skip ret ffff0001h),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g576. Slice 760 results (sprite obj head)

Head @444fd8: stackarg1 0 ->
default 461ec0h; eax!=0 -> body
@445040 kept; eax==0 -> init block
sar16 [esi+2]/[esi+4] signed,
calls 44b0b0/440bb0 SEAMs; result
0 -> reporter5 44abe0 SEAM handle
[47166ch] ret0; nonzero -> body
init. Modelled: sprite_obj_head_444fd8.

Tests: assets 804/804 (kept body
arg kept sar None, init body
default arg sar -1/2, null-reporter
ret0 sar 4660/-25924 handle777h),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g577. Slice 761 results (sprite obj body)

Body @445040 (esp=F; stdcall cleans
ret0ch/ret0ch/ret18h verified):
v1=(arg6&ffff)|1000h, create stack
(entry_ecx,arg5,v1) ecx=arg2word
call 4450ac SEAM; null -> ret0;
link stack (arg1,arg3,arg4) regs
ecx=entry_ebx edx=ebp ebx=entry_edx
call 445d98 SEAM; null -> ret
create; else call 4452fc SEAM
ret ecx-after. Sprite-obj fn
444fd8 modelled head-to-ret
(s760+s761). Modelled:
sprite_obj_body_445040.

Tests: assets 805/805 (create-null
v1 5678h/ecxword ef01h stack args,
link-null ret create stack+regs,
done ret ecx777h/0), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g578. Slice 762 results (sprite create head)

Head @4450ac: alloc 44e3b0 SEAM
size f8h desc 471670h; null ->
reporter1 SEAM ret0; else obj=
[alloc], backlink [obj+64h], init
44b0c8 SEAM; [obj+1ah]=arg2|null
call 448114 SEAM; flag arg3&4:
[obj+16h]=cx & [obj+14h]=cx-
word[src+2] else 0/cx; [obj+18h]
=arg3word; [obj+34h]=arg1|445234h
default; magic [obj+f4h]=78aeh;
[obj+48h]word=bool(arg3&2).
Modelled: sprite_create_head_4450ac.

Tests: assets 806/806 (alloc-fail
reporter ret0, full stores flag4
sub path store14=a, defaults path
store34=445234h store48=0),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g579. Slice 763 results (sprite create tail)

Tail @445156: ebp!=0 -> link call
445a70 SEAM (ebx&ffffh, edx=ebp,
eax=obj, ecx=0, push0 push0);
result!=0 -> xor ret0; else/common
tail: ebx=sar16[src], edx=movsx
word[src], call 44668c SEAM;
arg3&4 -> ret obj else call
44671c SEAM ret obj. Create fn
4450ac head-to-ret (s762+s763).
Modelled: sprite_create_tail_445156.

Tests: assets 807/807 (link-fail
ret0 ebxmask5678h, done-flag4 ret
obj sar-25924 movsx-32767 no 2nd
call, done-noflag ebp0 2nd call),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g580. Slice 764 results (sprite obj update head)

Head @4451a0: byte [obj+18h]&20h
==0 -> ret obj epilogue; else
sar16 pair [obj+4]/[obj+2]
unaligned, pack call 44b0b0 SEAM
words [0,0,sar2,sar4]; first slot
[obj+86h]==0 -> init-seam else
compare-seam @445206/@4451dc.
Loop body = s765. Modelled:
sprite_obj_update_head_4451a0.

Tests: assets 808/808 (flag-clear
ret obj pack None, pack ffff/2
init-branch, pack compare-branch,
pack 1234/9abc sar words), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g581. Slice 765 results (sprite obj update loop)

Loop @4451d6: 2 slots stride0eh
at obj+86h; slot0 -> initpath
440bb0 SEAM store; else compare
443174 SEAM words signed16 vs
[obj+4]/[obj+6]: either less ->
clear 4411c4 SEAM slot=0 then
initpath; both >= -> keep slot.
Update fn 4451a0 modelled
head-to-ret (s764+s765).
Modelled: sprite_obj_update_loop_4451d6.

Tests: assets 809/809 (init then
clear-init finals/zeroed/ret,
keep-keep ret cmp-res, signed
ffff<0 clear, w1<obj6 clear),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g582. Slice 766 results (node-defaults wrap + sprite find head)

Wrap @445234: push1, ebx=[461cbch],
call 441974 SEAM s259, ret0ch
result kept. Find head @445244:
saved regs, bx=entry_edx word,
edx='sprt' 74727073h, call 44334c
SEAM ret4; null -> store+ret0;
edi!=0 pack sar/movsx [edi] else
pack buf8-deref words [movsx,sar,
1,1] via 44b0b0 SEAM. Modelled:
sprite_node_defaults_445234,
sprite_find_head_445244.

Tests: assets 810/810 (wrap ret
kept push1/global, find-null ret0
bx5678h magic, pack-edi 8001/9abc,
pack-buf8 7fff/1234 ebp kept),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g583. Slice 767 results (sprite find tail)

Tail @4452aa (esp=F): v=word
[buf8ptr+8]&ffff push arg3; edx=
caller arg1 push arg2; ecx ptr
push ebp arg1; ecx=word[ptr+4]
&ffff; ebx=word[ptr+6]&ffff;
eax=packbuf edx=entry_eax call
4450ac SEAM; edx=create eax=
find-stored call 443540 SEAM;
ret create. Find fn 445244
head-to-ret (s766+s767).
Modelled: sprite_find_tail_4452aa.

Tests: assets 811/811 (create
stack ecx/a1/1234 regs 5678/9abc/
ed packbuf flag cleanup find9999
ret8000, zero-create word masks),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g584. Slice 768 results (sprite callback head)

Head @4452fc: [obj+60h]!=0 -> cancel
443d84 SEAM, clear60, word[obj+1eh]
=1; call 445f94 SEAM; byte[obj+19h]
&20h && [obj+7eh]!=0 -> free4411c4
SEAM clear7e; [obj+86h]/[obj+94h]
!=0 -> free4411c4 SEAM each (no
store); poolfind 44e804 SEAM ret.
Modelled: sprite_callback_head_4452fc.

Tests: assets 812/812 (all-zero
plain ret poolfind, cancel+word1e+
clear7e frees2, byte19-clear skips
7e frees1, 7e-zero frees2),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g585. Slice 769 results (sprite init wrappers)

Swap wrap @445374: ebx save,
eax<->edx swap via ebx, call
44b0c8 SEAM, ret result. Fieldaa
wrap @445384: ebx=eax obj,
eax=edx, edx=[obj+aah]+0eh, call
44b0c8 SEAM, ret result.
Modelled: sprite_init_swap_445374,
sprite_init_fieldaa_445384.

Tests: assets 813/813 (swap
1111/2222 -> call 2222/1111 ret
3333, fieldaa 100h -> call_edx
10eh obj kept, wrap f5+0e=3),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g586. Slice 770 results (sprite list update head)

Head @44539c: call 44e1a0 SEAM
desc 471690h size4; head [471678h]
null -> tail2 seam @445446; node
byte[obj+18h] bit1 set -> main-seam;
clear -> alt gate bit4: set call
44e2d8 SEAM else loopnext seam.
Modelled: sprite_list_update_head_44539c.

Tests: assets 814/814 (head-null
tail2, bit1 main, bit4-only alt-call,
zero alt-skip, both-bits main),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g587. Slice 771 results (sprite node main)

Main @4453cb: word adds stores
[obj+0ah]+=esi [obj+8]+=edi low16;
call 446744 SEAM; edx=[obj+1ah]
+10h call 44b244 SEAM result word
->[obj+68h]; byte18&4: [obj+14h]=
w16-new_w0ah; gate2 w1eh!=0:
[obj+20h]+=edi [obj+22h]+=esi.
Modelled: sprite_node_main_4453cb.

Tests: assets 815/815 (stores
2322/1311 dcc310 store68ef01
store14 ecde stores20/22, bit4-
clear+w1e0 skips None, bit4-clear
w1e-set store20 only), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g588. Slice 772 results (sprite list tail2)

Tail2 @445446: edx=[471698h]
chain; null -> done; loop eax=
[edx] call 44671c SEAM edx=
[edx+4] until null; done call
44e670 SEAM eax=471690h ret
result. Update fn 44539c
head-to-ret (s770-s772).
Modelled: sprite_list_tail2_445446.

Tests: assets 816/816 (empty chain
0 calls ret5555h, 3-chain 3 calls,
1-chain ret0), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g589. Slice 773 results (sprite attach wrap + attach)

Wrap @445470: push0 push0, ebx/ecx
zeroed, call 445484 SEAM ret kept.
Attach @445484: [obj+60h]!=0 cancel
443d84 SEAM clear+word1e=1; call
445638 SEAM; stores 58=ebx 50=arg1
54=arg2 5c=ecx; call 443c9c SEAM
eax=word[obj+4eh] ebx=obj edx=
4454d8h cb ecx kept; [obj+60h]=
result ret. Modelled:
sprite_attach_wrap_445470,
sprite_attach_head_445484.

Tests: assets 817/817 (wrap ret
pushed00 regs0, attach cancel
stores+callregs ret7777h, no-cancel
path), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g590. Slice 774 results (sprite callback arith)

Arith @4454d8: [obj+24h]+=f2c
[obj+28h]+=f30 full32; word8=
sar9(new24)+w20 word22 sar9^;
call 446744 SEAM; byte18&4:
[obj+14h]=w16-new_word0ah +
call 44671c SEAM. Modelled:
sprite_callback_arith_4454d8.

Tests: assets 818/818 (24/28
3000/6000 store8=124 storeA=98
store14=902 flag-set, flag-clear
None, negative sar9 store8=ffff),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
Note (s774 R1): sar9->shr9 mutant
survived but is output-equivalent
for ALL inputs (low16 = bits 9-24
either way; every sar9 consumer is
word-masked, store24/28 unaffected)
— waived with exhaustive proof
(s685/s701/s712 precedent).

## 5g591. Slice 775 results (sprite callback tail)

Tail @44553e: edx=[obj+1ah]+10h
call 44b244 SEAM store68 word;
[58h]!=0 indirect call [58h] arg
5ch; si=word[1eh] dec16 store:
!=0 done ret cur-eax; ==0 cancel
443d84 SEAM [60h]=0, [50h]==0 done
ret cancel else indirect [50h]
arg54 ret. Callback fn 4454d8
head-to-ret (s774+s775).
Modelled: sprite_callback_tail_44553e.

Tests: assets 819/819 (nonzero
ret indirect58 aaaah store68cccc,
zero-redo ret cccch, zero-done ret
cancel5555h, dec0 wrap ffff ret
44b244 full), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g592. Slice 776 results (sprite cancels + reregister)

Cancels @44558c: [obj+60h]!=0 cancel
443d84 SEAM clear60 (no word1e);
[obj+0beh]!=0 cancel clearbe +
word[obj+c6h]=0; ret last eax.
Reregister @4455d0: w1eh!=0 &&
f60==0 -> 443c9c SEAM cb4454d8h
store60; w6ch!=0 && fbeh==0 ->
443c9c SEAM cb4461c8h arg word
[aa+4] wordc6=0 storebe.
Modelled: sprite_cancels_44558c,
sprite_reregister_4455d0.

Tests: assets 820/820 (both cancels
ret4444h, be-only, neither ret
entry, gateA store60 ret7777h,
gateB-only storebe ret8888h c6
zeroed, neither ret entry),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g593. Slice 777 results (sprite dist-scale)

Fn @445638: dx=movsx w[src]-
sar16[obj+6] dy=sar16[src]-
sar16[obj+8]; sumsq wrap; FPU
sqrt*10.0/div f4a call 451dfa
SEAM fistp depiction scaled;
ax==0 -> ecx=1 divisor=cx&ffff;
idiv9 stores q1[obj+2ch] q2[obj+
30h]; [28h/24h]=0 word1eh=cx words
20/22 copies. Modelled:
sprite_dist_scale_445638.

Tests: assets 821/821 (dx95 dy8
sumsq9089 div1234 q1=10 q2=0,
div5678 q1=2, ax0 ecx1 q1=48640,
movsx-32768 idiv -512, trunc -10,
sar dy -1, ret-fix pin), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
Note (s777 R1+delta): ret_eax was
(q2-hi|fa) — binary reloads eax=0
from [28h] store before word22, so
ret=fa&ffff only; fixed + pin
q2=fffe00 ret1111h, delta-verified.

## 5g594. Slice 778 results (sprite chain find)

Fn @4456f0: [47168ch]=0; walk chain
[47167ch] stride8 next [node+8h]:
find call 445760 SEAM per node;
nonzero -> cleanup call 44ad44
SEAM ret result; exhausted xor
ret0. Modelled: sprite_chain_find_4456f0.

Tests: assets 822/822 (empty
exhausted 0 calls store-zero,
second-node found cleanup ret7777h
2 calls, zero-find exhausted,
first-node found 1 call), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g595. Slice 779 results (sprite field get/free)

Get @445720: word[obj+18h]&1010h
!=0 -> ret [obj+7eh] direct; else
call 440db8 SEAM edx=word[[obj+
0aah]]&ffff eax=[obj+0a2h]. Free
@44574c: eax=edx; word&1010h!=0 ->
skip ret edx; else call 4411c4
SEAM. Modelled: sprite_field_get_445720,
sprite_field_free_44574c.

Tests: assets 823/823 (direct
1000h/0010h ret7777h, indirect
edx5678h eax9999h ret5555h, free
skip ret edx, freed ret5555h),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g596. Slice 780 results (sprite find head)

Head @445760: [obj+40h]!=0 indirect
call [40h] arg44 SEAM; w68==0 &&
byte18&40==0 -> xor ret0; w48!=0 ->
xor ret0; get word18&1010h direct
[obj+7eh] else 440db8 SEAM; get==0
-> cleanup 44ad44 SEAM ret; else
body seam @4457ca. Modelled:
sprite_find_head_445760.

Tests: assets 824/824 (f40 called
early-exit, w48 early-exit, direct
body edi7777h, indirect-null cleanup
ret aaaah edx5678h, byte40 gate1
pass body), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g597. Slice 781 results (sprite find arith)

Arith @4457ca: ebx byte0 gate
[aa]/[ae]; call 443174 SEAM;
idiv sar16[res+2]/sar16[obj+2]
(div0 #DE seam); clamp ecx>=1;
idiv ebx/clamped x2 rem*prod1
qB*sar[obj+4] prod2. Next
unaligned [esp+1ah] seam.
Modelled: sprite_find_arith_4457ca.

Tests: assets 825/825 (200/9/3
q66 rem2 prod6/330, zero-ebx
clamp1, divzero seam, byte7
q2 rem1 prod3), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g598. Slice 782 results (sprite find mid)

Mid @44583a: pack words via 44b0b0
SEAM [sar16[esp+1ah] unaligned,
movsx prod2, cx_sar, sar_f4];
byte18&40h -> init 44b0c8 SEAM join;
else call 44b2bc SEAM ax==0 -> xor
ret0; else word stores [F+10h/12h]
adds [F+14h/16h] copies. Join
@4458b8 seam. Modelled:
sprite_find_mid_44583a.

Tests: assets 826/826 (pack
9/5678/3/5 init-seam, b2bc ax0
early-exit ret0 dcc310h, arith
words 909/24086/ef01/5678, ax-upper
early), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g599. Slice 783 results (sprite find flag20 block)

Flag20 @4458b8: byte18&20h clear ->
common seam @445923; else slot=
esi+86h+14*[469094h] stored local,
pack at slot+4 via 44b0b0 SEAM
words sar locals, call 441208 SEAM
(eax=[461cbch] edx=slot+4 ecx=0
ebx=[slot]), word[slot+0ch]=1.
Modelled: sprite_find_flag20_4458b8.

Tests: assets 827/827 (taken slot
b0h pack ffff/5/9/1234 call args
wordc1, clear common-seam None,
g0 slot86h), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g600. Slice 784 results (sprite find common tail)

Common @445923: sar locals call
44add0 SEAM; indirect [obj+34h]
stack (esi+8,f10,f82) regs edi/
[461cbch] ret12h-by-epilogue;
[47168ch]++; [obj+38h]!=0 indirect
[38h] arg3ch; word18&1010h==0 ->
free 4411c4 edi SEAM; xor ret0.
Find fn 445760 head-to-ret
(s780-s784). Modelled:
sprite_find_common_445923.

Tests: assets 828/828 (sar5/-1
ind34 args g11 called38 no-free,
free-set, f38-null skip), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g601. Slice 785 results (sprite list update2)

Fn @445994: [47168ch]=0; walk
[471678h] chain: byte[obj+18h]
&20h==0 skip; slot=node+86h+
(([469094h]^edx)*0eh); word
[slot+0ch]==0 skip; call 44b2bc
SEAM ax==0 skip; else 44add0 +
pack441208 SEAMs; exhausted xor
ret0. Modelled: sprite_list_update2_445994.

Tests: assets 829/829 (empty ret0
store-zero, processed slot2cd50h
pack 0/0/9/ffff call args, three
skip kinds then processed),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.
Note (s785 R1+delta): 441208 regs
were swapped in model (eax=g461) —
binary ebx=g461cbc eax=slot0;
fields corrected, delta-verified.

## 5g602. Slice 786 results (sprite field accessors)

Accessors @445a58-6e: set34
[obj+34h]=edx; set38/3c
[obj+38h]=edx [obj+3ch]=ebx;
get34 eax=[obj+34h]; set40/44
[obj+40h]=edx [obj+44h]=ebx;
eax preserved on setters.
Modelled: sprite_set34_445a58,
sprite_set38_3c_445a5c,
sprite_get34_445a64,
sprite_set40_44_445a68.

Tests: assets 830/830 (stores
1111/2222 ret aaaa kept, get34
ret3333h), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g603. Slice 787 results (sprite attach2 head)

Head @445a70: word[obj+0d0h]!=0 ->
call 445c84 SEAM; find 'sess'
71657373h via 44334c SEAM ebx&ffff;
null -> cleanup 44ad44 SEAM ret;
stack byte&2 clear -> call 445f94
SEAM alt; else word0d0=1 + field
copies ea/d2/d6/da/de/e2/e6/ee/f2
+ cancel be SEAM. Segment C seam.
Modelled: sprite_attach2_head_445a70.

Tests: assets 831/831 (find-fail
ret7777h bx5678h magic, alt-seam,
copies-seam word1 copies ea2222
ee/f2 pinned cancelledbe), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g604. Slice 788 results (sprite attach2 tail)

Tail @445b55: cancel be2 SEAM if
set; stores a2/a6/aa/ba/ae+16/b6
4a/4e/c2/4/6 words; ff-scan seam;
calls 44668c+4451a0 SEAMs; byte18
&10h -> get440 SEAM store7e zero->
early epilogue; regseg ch&1 push
local14 / ch&2 push esi-cb445c84h
call 446054 SEAM; xor ret0. Fn
445a70 head-to-ret (s787+s788).
Modelled: sprite_attach2_tail_445b55.

Tests: assets 832/832 (cancel+stores
ae8016h sar9/movsx5 taken440 store
7e reg-none, push-local14, push-esi
cb, get440-zero early skip), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
Note (s788 R1+delta): regseg
priority block-swap mutant survived
(no ch=3 pin); pin added (ch3 ->
push_local14), delta-verified.

## 5g605. Slice 789 results (sprite restore copies+tail)

Copies @445c84: call 445f94 SEAM;
restore [a2/a6/aa/b6/ba/ae] from
[d2/d6/da/de/e2/e6]; word0d0=0;
byte18&10h get440 SEAM store7e
zero->early ret0. Tail @445d0e:
wf2!=0 register 443c9c SEAM cb
4461c8h word6c=1 c6=0 storebe;
[ea]!=0 indirect fee; word copies
4/6; calls 44668c+4451a0 SEAMs.
Modelled: sprite_restore_copies_445c84,
sprite_restore_tail_445d0e.

Tests: assets 833/833 (copies +
get440 store7e/new-a2 arg, zero
early, ah-clear tail, register+
indirect+words ret upd, neither
movsx-1), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g606. Slice 790 results (sprite link head)

Head @445d98: edi=arg1 ebp=eax
esi=edx; call 445f94 SEAM; ff-scan
arg1 bytes until ffh (len depict);
stores [7eh]=edx [4ah]=arg2 word
[4eh]=arg3 len+1/len+23 locals;
[0beh]!=0 cancel 443d84 SEAM.
Modelled: sprite_link_head_445d98.

Tests: assets 834/834 (len2
cancel-next stores, ff-first len0
next-seam, no-ff depiction len3),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g607. Slice 791 results (sprite link alloc)

Alloc @445dfc: calloc 44dc6c SEAM
size len23 count1; null -> reporter
2710h SEAM epilogue ret result;
else zero stores a2/a6/b6/ba/c6
ae=alloc+16h c2=len alloc words
ffff/arg2/arg3; init calls 44b0c8
SEAMs edx stored-ebx/entry_ecx;
copy len+1 arg1 bytes -> alloc+16h;
word4/6 from stored-ebx ptr.
Modelled: sprite_link_alloc_445dfc.

Tests: assets 835/835 (alloc-fail
ret7777h size25, ok ae8016h c2=2
words/copy ABff init2 fallback4444h
len0 copy ff), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g608. Slice 792 results (sprite link tail)

Tail @445efd: call 44668c SEAM
ebx=sar16[obj+8] edx=movsx word;
call 4451a0 SEAM upd edx=stored
ptr; call 44668c SEAM ebx=sar16
[stored] edx=movsx word[stored];
xor ret0. Link fn 445d98
head-to-ret (s790-s792).
Modelled: sprite_link_tail_445efd.

Tests: assets 836/836 (sar9/5
second sar-1/movsx-32768 ret0,
negative sar/movsx arg pins),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g609. Slice 793 results (sprite ff-len/get-c2/copy-header)

Micro @445f38: ff-scan ret count
(first-byte ff -> 0); @445f54 ret
[obj+0c2h]; @445f5c copy words
[aa+0/2/4] + [c2] -> [edx..6]
xor ret0. Modelled:
sprite_fflen_445f38,
sprite_get_c2_445f54,
sprite_copy_header_445f5c.

Tests: assets 837/837 (fflen2/0/2
depict, getc2 passthrough, copy4
words ret0), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g610. Slice 794 results (sprite destroy)

Fn @445f94: [obj+0beh]!=0 cancel
443d84 SEAM + clear (eax=443d84
result threads into ret); word6ch
=0; [a6h]!=0 free443540 SEAM clear
else [aah]!=0 free44dc8c SEAM;
join [a6]=[aa]=[ae]=0; ah=byte
[obj+18h]; ah&10h && [7eh]!=0 ->
free4411c4 SEAM clear7e ret=free
result; else ret=eax with ah=byte18
(mov-ah composition). Callees SEAM.
Modelled: sprite_destroy_445f94.

Tests: assets 838/838 (cancel+a6
priority+free7e ret9999h, aa-free
ret155h ah-clear, neither-free
retAAAA1000h f7e-zero, a6-priority
ret12340178h, cancel-only ret from
443d84 result), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
Note (s794 R1+delta): 443d84 result
missed in ret threading (eax@445fa8)
— be_result param added, case E
pinned, delta-verified.

## 5g611. Slice 795 results (sprite wrap446054 + set-c8)

Wrap @446028: push ecx/ebx; ecx=edx
ebx=-1 edx=0; call 446054 SEAM
(stack arg=saved ebx); pop ecx ret.
Field-store @44603c: [eax+0c8h]=ebx;
ebx=arg1 push; ebx=-1; call 446054
SEAM; ret 4. Callee 446054 ret4
consumes the pushed stack slot.
Modelled: sprite_wrap446054_446028,
sprite_setc8_44603c.

Tests: assets 839/839 (wrap regs
ecx=edx edx0 ebx-1 stack4444h
ecx-restored3333h; setc8 store1111h
stack-arg4444h regs passthrough),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g612. Slice 796 results (sprite reg446054 head+body)

Head @446054: esi=obj; [esp]=ecx cb;
ecx=stack-arg; cmp edx,[c2h] jb body
else cb==0 ret-entry-eax / cb-call
eax=stack-arg ret cb-result. Body:
[ae]=[aa]+16h+edx; ebx<0(signed)->0
else [aa]+16h+ebx ->[b2h]; [ba]=stack
[b6]=cb; cancel443d84 SEAM; register
443c9c SEAM cb4461c8h wordc6=0 store
be. Modelled: sprite_reg446054_head_446054.

Tests: assets 840/840 (body ae9018h
b2-clamp0 ba/b6 cancel reg5678h,
b2-pos9116h no-cancel, edx==fc2
cb-zero ret8000h, cb-call ret8888h),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g613. Slice 797 results (sprite reg446054 tail)

Tail @4460f3: word[obj+6ch]=1; new
ae=[aa]+16h stored; cmp old/new jbe
skip-loop; loop call446300 SEAM edx0
+ inc [ae] while old>ae (count =
old-new); final call446300 SEAM edx1;
epilogue ret4 ret=final-result. Fn
446054 head-to-ret (s796+s797).
Modelled: sprite_reg446054_tail_4460f3.

Tests: assets 841/841 (old9019h 3
calls final-ae9019h, old==new 0,
old<new 0 final-new, old9026h 16
calls), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g614. Slice 798 results (sprite ae micros)

Set-ae @446144: [ae]=[aa]+16h edx
push/pop preserved ret entry-eax.
Getbyte @446180: eax=[ae] al=byte
[eax] ret keeps upper24 (mov-al).
Ae-diff @44618c: ret=[ae]-([aa]+16h)
edx preserved. Modelled:
sprite_setae_446144,
sprite_getbyteae_446180,
sprite_aediff_44618c.

Tests: assets 842/842 (ae9016h ret
8000h edx3333h, getbyte123456ABh,
diff5, diff-wrapFFFFFFEAh), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g615. Slice 799 results (sprite cancel-mini/set-ae-idx/get6c)

Cancel-mini @446158: [be]!=0 cancel
443d84 SEAM + clear (ret=be-result);
word[6c]=0; edx/ebx pops ret.
Set-ae-idx @4461a0: [b2]=0
[ae]=[aa]+16h+edx ret entry-eax.
Get6c @4461c0: ax=word[6c] ret
keeps upper16. Modelled:
sprite_cancelmini_446158,
sprite_setaeidx_4461a0,
sprite_get6c_4461c0.

Tests: assets 843/843 (cancel ret
7777h word6c0, no-cancel ret8000h,
ae-idx ae9018h b2-zero, get6c
AAAA1234h), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g616. Slice 800 results (sprite cb4461c8 head)

Head @4461c8: word[c6]!=0 -> wordc6
=0, cancel443d84 SEAM (eax=[be],
result discarded), register443c9c
SEAM cb4461c8h storebe; [c8]!=0 ->
dec-store, ==0 expire; [b2]==0 or
!=[ae] advance, equal expire.
Modelled: sprite_cb4461c8_head_4461c8.

Tests: assets 844/844 (c6-block +
b2-eq expire, c8-1->0 expire-no-
c6, c8-2+ b2-zero advance, b2-ne
advance, cancel-arg0 ran),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g617. Slice 801 results (sprite cb4461c8 tail)

Tail @446236: expire -> [be]!=0
cancel443d84 SEAM + clear, word6c
=0, [b6]==0 ret eax-threaded
(be-result or head-eax) else
indirect-[b6] eax=[ba] ret result;
advance @446273: [ae]++ edx=1 call
446300 SEAM ret result. Fn 4461c8
head-to-ret (s800+s801).
Modelled: sprite_cb4461c8_tail_446236.

Tests: assets 845/845 (expire+indirect
ret9999h arg3333h, expire b6-zero
ret7777h threaded, no-cancel ret
8000h, indirect-no-cancel, advance
ae9017h edx1 ret8888h), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g618. Slice 802 results (sprite reset-ae loop)

Fn @446294: new=[aa]+16h stored
[ae]; old=[ae]prev; cmp old/new jbe
skip ret=new-ae; loop call446300
SEAM edx0 + inc [ae] while old>ae
(count old-new); pops ret=last-call
result when loop ran. Callee seam.
Modelled: sprite_resetae_446294.

Tests: assets 846/846 (3 calls final
ae9019h ret7777h, old==new 0 ret
9016h, old<new 0 final-new), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g619. Slice 803 results (sprite op446300 dispatch head)

Head @446300: saves ecx=obj esi=edx
ebp=4461c8h edi=obj+8 local0=0;
dl=byte[[ae]]-0f5h cmp 0ah ja
default446641h; jmp table@4462d4h
11 entries f5..ff -> 446616/57f/
5c0/3ed/3c3/41e/397/51a/4be/468/
33b. Arms/default seam.
Modelled: sprite_op446300_head_446300.

Tests: assets 847/847 (ff idx10
arm44633bh esi/cb/local/edi pins,
f5 idx0 446616h, fa idx5 44641eh,
f4 wrap255 default, 00 idx11
default), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g620. Slice 804 results (sprite op446300 arm-ff)

Arm @44633b (byte ffh): test si,si
WORD je local-gate446648h seam;
[be]!=0 cancel443d84 SEAM+clear;
word[6c]=0; [ae]dec; [b6]==0 ->
epilogue ret eax-threaded else
indirect-[b6] eax=[ba] ret result.
Modelled: sprite_op446300_armff_44633b.

Tests: assets 848/848 (indirect ret
9999h ae9015h arg3333h, epilogue
ret9000h head-aeptr, epilogue ret
7777h be-threaded, edx10000h si-word
zero local-gate), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g621. Slice 805 results (sprite op446300 arm-fb)

Arm @446397 (byte fbh): test si,si
WORD je local-gate446648h seam;
[ae]=[aa]+16h; cmp WORD local,0 je
redispatch446319h seam; else pops
ret=new-ae. Modelled:
sprite_op446300_armfb_446397.

Tests: assets 849/849 (local0
redispatch ae9016h, local1 ret9016h,
edx10000h si-word local-gate, local
10000h word-zero redispatch), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g622. Slice 806 results (sprite op446300 arms f9/f8)

Arm-f9 @4463c3 (byte f9h): si-gate;
inc eax-arrival ->[cch]; inc[ae];
local-word0 redispatch else ret
ae_ptr+1. Arm-f8 @4463ed (byte
f8h): si-gate; [cc]==0 same gate;
[ae]=[cc]; local0 redispatch else
ret=ae_ptr-arrival. Modelled:
sprite_op446300_armf9_4463c3,
sprite_op446300_armf8_4463ed.

Tests: assets 850/850 (f9 cc9001h
ae-inc9017h redispatch/ret, si-word
gate; f8 aeABCDh redispatch, ret
9000h arrival, cc0 gate), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g623. Slice 807 results (sprite op446300 arm-fa)

Arm-fa @44641e (byte fah): si-word
==0 -> sub-body inc[ae] local-gate;
else [ae]=[aa]+16h+byte[ae_ptr+1];
local-word0 redispatch else ret
stored. Modelled:
sprite_op446300_armfa_44641e.

Tests: assets 851/851 (si1 byte5
ae901Bh redispatch/ret, si0 sub-body
ae9001h ret/redispatch, edx10000h
si-word sub-body), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g624. Slice 808 results (sprite op446300 arm-fe)

Arm-fe @446468 (byte feh): si-word
==0 join-only inc[ae]; else wordc6
=1 cancel443d84 SEAM unconditional,
[ae]inc byte&ff register443c5c
SEAM cb4461c8h storebe, join inc
again (si-path +2); local-word0
redispatch else ret threaded.
Modelled: sprite_op446300_armfe_446468.

Tests: assets 852/852 (si1 ae9018h
ret7777h byte7 c6-1, local0
redispatch, si0 ae9017h ret9000h
arrival, fbe0 cancel-ran arg0),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g625. Slice 809 results (sprite op446300 arm-fd)

Arm-fd @4464be (byte fdh): FE twin
with imul byte*3e8h register arg;
si-word0 join-inc only; wordc6=1
cancel443d84 SEAM unconditional;
join inc again; local-word0
redispatch else ret threaded.
Modelled: sprite_op446300_armfd_4464be.

Tests: assets 853/853 (arg7000 =
7*3e8h ae9018h ret7777h, local0
redispatch, si0 ae9017h ret9000h,
fbe0 cancel-ran), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g626. Slice 810 results (sprite op446300 arm-fc)

Arm-fc @44651a (byte fch): si-word0
join-inc only; else wordc6=1
cancel443d84 SEAM (eax=be-result
feeds call43fa07 SEAM), [ae]inc
byte divisor idiv rem*3e8h register
443c5c SEAM storebe; join inc;
local-word0 redispatch. Byte0
idiv-fault depicted divzero seam.
Modelled: sprite_op446300_armfc_44651a.

Tests: assets 854/854 (rem3*1000=
3000 ae9018h call43-arg4444h,
local0 redispatch, byte0 divzero
ae9017h, si0 ret9000h, negative
rem-3 ->FFFFF448h), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g627. Slice 811 results (sprite op446300 arm-f6)

Arm-f6 @44657f (byte f6h): si-word0
join-inc only; else ebx=byte[ae+1]
edx=edi(obj+8) eax=ebx call[471684h]
SEAM [7ah]=eax [76h]=ebx [ae]inc;
join inc again; local-word0
redispatch else ret threaded.
Modelled: sprite_op446300_armf6_44657f.

Tests: assets 855/855 (indirect ret
7777h 76=5 7a=7777h ae9018h edi-arg,
local0 redispatch, si0 ae9017h ret
9000h), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g628. Slice 812 results (sprite op446300 arm-f7)

Arm-f7 @4465c0 (byte f7h): si-word0
join-inc only; else ebx=byte[ae+1]
[6e]==0 or byte>=[72h]SIGNED skip
adjust else ebx=word[[6e]+2*byte];
edx=edi call[471684h] SEAM [76]=ebx
[7a]=eax [ae]inc; join inc; local0
redispatch else ret. Modelled:
sprite_op446300_armf7_4465c0.

Tests: assets 856/856 (adjust taken
argBEEFh ae9018h, f6e0 arg3, equal10
skip arg10, f72=-1 signed skip arg3,
si0 ae9017h ret9000h), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g629. Slice 813 results (sprite op446300 arm-f5+gate+setter)

Arm-f5 @446616 (byte f5h): si-word0
-> gate446648h seam; else edx=[7a]
eax=[76] call[471688h] SEAM inc[ae]
local0 redispatch else ret result.
Gate @446648: WORD local0 ->
redispatch446319h else epilogue;
default @446641 stores local=1 then
gate. Setter @44665c: [6e]=edx
[72]=ebx ret. Fn 446300 dispatch
complete (s803-s813). Modelled:
sprite_op446300_armf5_446616,
sprite_op446300_gate_446648,
sprite_set6e72_44665c.

Tests: assets 857/857 (f5 ret7777h
args1111/2222h ae9017h, local0
redispatch, si-word gate; default
local1 epilogue ret9000h, direct
gates; setter stores1111/2222h),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g630. Slice 814 results (sprite set1a/get1a/wrap44668c)

Set1a @446664: [1ah]=edx edx+=10h
call44b244 SEAM word[68]=ax ret
result. Get1a @446678: ret[1ah].
Wrap @44667c: ebx=sar16[edx]
edx=movsx word call44668c SEAM
ret result. Modelled:
sprite_set1a_446664,
sprite_get1a_446678,
sprite_wrap44668c_44667c.

Tests: assets 858/858 (word68=5678h
call-edx9010h ret12345678h, get
passthrough, wrap sar9/movsx5 and
negatives -1/-32768), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g631. Slice 815 results (sprite set44668c head)

Head @44668c: ecx=obj word[8]=dx
word[0a]=bx; call446744 SEAM
discarded; edx=[1a]+10h eax=obj
call44b244 SEAM word[68]=ax.
Modelled: sprite_set44668c_head_44668c.

Tests: assets 859/859 (word8=5678h
word10=DEF0h call-edx9010h word68
5678h eax-tail passthrough), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g632. Slice 816 results (sprite set44668c tail)

Tail @4466ad: byte[18]&4==0 ret
call44-result; else word[14]=
word[16]-word[0a] (low16 diff)
call44671c SEAM ret result. Fn
44668c head-to-ret (s815+s816).
Modelled: sprite_set44668c_tail_4466ad.

Tests: assets 860/860 (flag4 store
1134h ret7777h, clear ret12345678h,
borrow FFFFh), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g633. Slice 817 results (sprite fn446744 gates+tail)

Gates @446744: byte[18]&8==0 or
[aa]==0 -> shared tail @4466dd:
word[0]=word[8] word[2]=word[a]
word[2]-=word[c] pops ret (ax last
word[c], upper16 entry). Else body
seam. Modelled:
sprite_fn446744_gates_446744.

Tests: assets 861/861 (flag8-clear
tail word0=1111h word2=1EEFh ret
AAAA0333h, aa-zero tail, both-set
body-seam), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g634. Slice 818 results (sprite fn446744 body)

Body @446759: sar16 diffs of obj6/
[aa]+c and obj8/[aa]+e cells, adj
halving ((v-(v>>31))>>1 arith) of
sar16[aa]+10/[aa]+12 subtracted;
word[0]/word[2] stores, word[2]-=
word[c]; ret=adj2. Fn 446744
head-to-ret (s817+s818). Modelled:
sprite_fn446744_body_446759.

Tests: assets 862/862 (positive
w0=1 w2=3 adj2=3 ret3, negative
adj1=-1 w0=4 adj2=-2 w2=8 ret
FFFFFFFEh), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g635. Slice 819 results (sprite getc/set10/get10/flag40 micros)

Getc @4467b0/set10 @4467b4/get10
@4467b8: dword field passthroughs.
Flag40 @4467bc: bl=sete(bit40
clear) ebx-ret keeps upper16;
dx-word==0 set bit40 else clear
bit40 (and 0bfh). Modelled:
sprite_getc_4467b0,
sprite_set10_4467b4,
sprite_get10_4467b8,
sprite_flag40_4467bc.

Tests: assets 863/863 (passthroughs,
flag40 A retAAAA0001h set40h, B
clear retAAAA0000h, C set-on-set,
dx10000h word-zero set), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g636. Slice 820 results (sprite get14/setc + fn44671c walk1)

Get14 @446738 ax=word[14] keeps
upper16; setc @446740 [c]=edx
fallthrough-prefix into 446744
(no ret).
Walk1 @44671c: first=[[obj+64]+4]
edi=0; loop cmp word[obj+14] vs
word[node+14] ja advance (esi=cur
edi=1 next=[+4]); exit edi==0 ->
walk2 seam, else eax=471670h
ebx=esi tail seam. Modelled:
sprite_get14_446738,
sprite_setc_446740,
sprite_fn44671c_walk1_44671c.

Tests: assets 864/864 (get14
AAAA1234h, setc fallthrough-seam, empty
walk2, equal5 walk2, advance-stop
insert esi1000h desc471670h,
advance-null insert esi2000h,
obj3 walk2), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.
Note (s820 R1+delta): setc modelled
as ret — binary falls through into
446744 (no ret byte); corrected to
fallthrough-seam depiction, delta.

## 5g637. Slice 821 results (sprite fn44671c walk2+tail)

Walk2 @446803: first=[[obj+64]+8]
esi=0; loop cmp objword<nodeword
jb advance (ebx=[+8] esi=1);
exit si==0 epilogue ret=eax
(arrival, or mov-ax objword if
loop entered); else desc471670h
shared tail edx=[obj+64] value
call44ea14 SEAM ret result. Fn
44671c head-to-ret (s820+s821).
Modelled: sprite_fn44671c_walk2_446803.

Tests: assets 865/865 (empty ret
arrival AAAA0000h, equal5 epilogue
ret AAAA0005h mov-ax, advance-stop
call ebx2000h ret7777h, advance-null
call ebx0), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g638. Slice 822 results (sprite word48 refcount micros)

Inc48 @446844 word++ ret-entry.
Dec48 @44684c word-- sete-al ret
upper16 kept ah cleared. Flag48ne
@44685e setne/and/setne ret 0/1
zero-extended. Flag48eq @446874
sete ret upper-kept. Both-gate
@446880 ret1 iff w48==0 && w68!=0.
Modelled: sprite_inc48_446844,
sprite_dec48_44684c,
sprite_flag48ne_44685e,
sprite_flag48eq_446874,
sprite_flag48eq68ne_446880.

Tests: assets 866/866 (inc wrap0,
dec-to-zero sete1/2 sete0, ne1/0
full-zero ret, eq AAAA0001h,
both-gate 1/0/0 combos), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g639. Slice 823 results (sprite getaa00w/get7e/set60cancel/get18w)

Getaa00w @446898 ax=word[[aa]]
upper-kept. Get7e @4468a4 ret[7e].
Set60 @4468a8: [60]!=0 cancel443d84
SEAM+clear word[1e]=1 (cancel-path
only) ret threaded. Get18w @4468cc
ax=word[18] upper-kept. Modelled:
sprite_getaa00w_446898,
sprite_get7e_4468a4,
sprite_set60cancel_4468a8,
sprite_get18w_4468cc.

Tests: assets 867/867 (ABCD1234h,
7777h passthrough, cancel ret7777h
word1e1 / nocancel ret8000h word1e
none, get18w AAAA1234h), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g640. Slice 824 results (sprite fn4468d4)

Fn @4468d4: word[18]&1010h!=0 ->
ebx=[7e] else get440 SEAM ebx=
result (edx=word[[aa]] eax=[a2]);
ebx==0 xor-al ret (join-eax&~ff);
else call442bc0 SEAM dl=al, flag
clear -> free4411c4 SEAM, ret with
al=dl either way. Modelled:
sprite_fn4468d4_4468d4.

Tests: assets 868/868 (get440-zero
ret0, flag-set zero retABCD1200h,
done-call442 ret12345678h no-free,
done-free retAABBCC78h), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g641. Slice 825 results (sprite fn446934)

Fn @446934: [esp+4]=ebx fnptr local;
word[68]==0 or word[48]!=0 or
call44b1f8 ax-word==0 -> xor ret0;
else pack sar/movsx diffs via
44add0 SEAM, call4468d4 SEAM (edx=
esp pack), eax&=0ffh, call saved
fnptr ret. Modelled:
sprite_fn446934_446934.

Tests: assets 869/869 (three fail
gates ret0 incl ax10000h word-zero,
body pack7/2 masked78h ret7777h),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g642. Slice 826 results (sprite fn446994)

Fn @446994: same fail gates -> ret
-1; body pack1 sar/movsx[ebx] via
44add0 @esp+4, pack2 ebx=sar[ecx]+
div3(sar[ecx+4]) edx=movsx[ecx]+
div3(sar[ecx+2]) via 44add0 @esp,
call44aefc SEAM ret. Modelled:
sprite_fn446994_446994.

Tests: assets 870/870 (three fail
gates retFFFFFFFFh, body pack1 9/5
pack2 4/2 esp/esp+4 args ret7777h),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g643. Slice 827 results (sprite make471670/get82/set82 micros)

Make @446a1c: call44e708 SEAM
eax=471670h desc edx=out [out]=
result [out+4]=[47168ch] xor ret0.
Get82 @446a38/set82 @446a40 dword
passthroughs. Modelled:
sprite_make471670_446a1c,
sprite_get82_446a38,
sprite_set82_446a40.

Tests: assets 871/871 (pair stores
7777h/1234h desc471670h ret0,
get82 passthrough, set82 store),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g644. Slice 828 results (sprite fn446a48)

Fn @446a48: find445244 SEAM edx-mask
null -> cleanup44ad44 SEAM ret;
else escape = [7e] if word18&
1010h else get440 SEAM; escape0 ->
cleanup+cb4452fc SEAM ret cleanup;
else tail flag-clear free4411c4
SEAM + cb + xor ret0. Modelled:
sprite_fn446a48_446a48.

Tests: assets 872/872 (find-null ret
7777h edx5678h, flag-set escape1111h
no-free ret0, get440-zero cleanup
ret8888h, get440 main freed ret0),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g645. Slice 829 results (sprite fn446ac0)

Fn @446ac0: find44334c SEAM magic
sess71657373h bx=dx-word out-slot;
null -> cleanup44ad44 SEAM ret;
else get440 SEAM edx=word[out]
null -> cleanup ret; else
free4411c4 SEAM + call443540 SEAM
eax=find-result xor ret0. Modelled:
sprite_fn446ac0_446ac0.

Tests: assets 873/873 (find-null
ret7777h magic/ebx5678h, get440-null
ret8888h edx4444h, main freed ret0
443540-arg9000h), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g646. Slice 830 results (sprite ismagic + chaintail)

Ismagic @446b24: eax==0 -> 0;
DWORD[obj+0f4h]==78aeh -> 1 else 0
(full dword compare). Chaintail
@446b40: walk [471678h] via +4h
loads (eax overwritten by next);
loop exits on loaded null so ret
is ALWAYS 0. Modelled:
sprite_ismagic_446b24,
sprite_chaintail_446b40.

Tests: assets 874/874 (null0,
magic1, wrong0, high-bits0 dword
strict, empty/single/three-node
all ret0 with load counts), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.
Note (s830 R1+delta): chaintail ret
was modelled as last-node — binary
ret is loaded-null eax=0; fixed,
delta-verified.

## 5g647. Slice 831 results (sprite init head)

Head @446b62: call44ab90 SEAM
eax461efch edx45ce4ch ebx31h
[47173ch]=result; [471766h]=0;
44b0c8 SEAM x3 (469010h/447570h/
47176ch/471774h/esi45ce54h/
47177ch); [471784h]=ebx31h
call44e1a0 SEAM [47179ch]=ecx-out
[4717b4h]=esi. Next scas seam.
Modelled: sprite_inithead_446b62.

Tests: assets 875/875 (call args,
stores 7777h/0/31h/1234h/45ce54h),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g648. Slice 832 results (sprite init tail)

Tail @446bdd: repnz scasb strlen
idiom (ecx=-1, not/dec/inc ->
len+1 incl NUL) [471808h]=len+1
[471816h]=[461cbch] [471826h]=
76696577h weiv [471760h]=[471740h]
=[461ef8h] xor ret0. Init fn
head-to-ret (s831+s832). Modelled:
sprite_inittail_446bdd.

Tests: assets 876/876 (len7->8,
len0->1, stores g461cbc/g461ef8/
weiv, ret0), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g649. Slice 833 results (sprite fn446c1c drain loop)

Fn @446c1c: edx=[461ef8h] base;
loop eax=[[base+2ch]] test-null
exit, eax=[eax] call447380 SEAM
discarded (reload head each pass,
callee side-effect seam); exit
eax=471744h call44e670 SEAM ret.
Modelled: sprite_fn446c1c_446c1c.

Tests: assets 877/877 (empty 0
iterations ret7777h, three derefs
1111/2222/3333h ret7777h final-arg
471744h), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g650. Slice 834 results (sprite fn446c40)

Fn @446c40: ecx&=ffffh find446d8c
SEAM ecx=result null -> epilogue
ret0; else buf14 init44fa50 SEAM
word4 + call447ca0 SEAM ebxFFFFh,
buf0 init word3 + call447ca0 ebx1,
ret=find result (ecx preserved).
Modelled: sprite_fn446c40_446c40.

Tests: assets 878/878 (find-null
ret0 ecx5678h, body ret9000h words
4/3 ebx args FFFFh/1), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g651. Slice 835 results (sprite fn446cac)

Fn @446cac: buf128 init44fa50 SEAM
[esp+ceh]=1 call445374 SEAM
(esp+c4h), call446c40 SEAM ecx&
ffffh null -> ret0; else
get7e4468a4 SEAM [find+b2h]=ret,
ret=find (edi preserved). Modelled:
sprite_fn446cac_446cac.

Tests: assets 879/879 (find-null
ret0 ecx5678h store-ce1, found
ret9000h store-b2 7777h), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g652. Slice 836 results (sprite fn446d18)

Fn @446d18: ebx&=ffffh find4472b0
SEAM ecx=esi=result null ->
epilogue ret0; else dual-buffer
build word4/word3 + 447ca0 x2
SEAMs, ret=find (esi preserved).
Twin of fn446c40. Modelled:
sprite_fn446d18_446d18.

Tests: assets 880/880 (find-null
ret0 ebx5678h, body ret9000h words
4/3 ebx FFFFh/1), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g653. Slice 837 results (sprite ctor head)

Head @446d8c: locals save eax/edx/
ebx; eax==0 -> base=[461ef8h];
alloc44e3b0 SEAM eax=base+24h
edx=c6h; null -> reporter44abe0
SEAM code2710h esi[47173ch] xor
epilogue-seam ret0; else body
seam. Modelled: sprite_ctorhead_446d8c.

Tests: assets 881/881 (default-base
alloc-fail ret0 alloc9024h/edxC6h
reporter2710h/1111h, entry-base
body-seam alloc8024h), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g654. Slice 838 results (sprite ctor body1)

Body1 @446ddb: [obj+2]=base word
[obj]=cx word[b0]=src[d6] [b2]=
[base+b2] [20]=src[ce] word[6]=
src[cc]; pair-copy src[74] ->
obj[54] until NUL incl; call
44e1a0 SEAM eax=obj+24h ebx=src.
Next seam @446e58. Modelled:
sprite_ctorbody1_446ddb.

Tests: assets 882/882 (stores
8000h/5678h/1111h/2222h/3333h/
4444h, copy AB+NUL, empty-first
NUL copy, call-arg A024h), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g655. Slice 839 results (sprite ctor seg2)

Seg2 @446e58: ebx=src+40h wrap-zero
/ byte40==0 / byte40=='-' ->
[obj+38h]=447570h default; else
reg447fbc SEAM [38]=result nonzero
-> strdup44dc9c SEAM [50]=result;
reg0 -> reporter SEAM pushes
(src40,2,[47173ch]) xor ret0.
Modelled: sprite_ctorseg2_446e58.

Tests: assets 883/883 (wrap/zero/
dash default38 447570h, reg38
7777h strdup2222h, regfail ret0
pushes9040h/2/1111h), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g656. Slice 840 results (sprite ctor seg3 head)

Seg3 @446ece: scasb strlen dup ->
[obj+a4h]=len+1; [obj+a8h]=sar16
[src+d0h]; word[src+d4h]==0 ->
copy-seam else get440 SEAM (edx=
word, eax=saved-ebx) [obj+ach]=
result zero -> epilogue-seam.
Modelled: sprite_ctorseg3_446ece.

Tests: assets 884/884 (d4-zero
copy-seam a4=8 a8=9, get440 ac
7777h copy-seam, get440-zero
fail-epilogue-seam), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g657. Slice 841 results (sprite ctor seg4)

Seg4 @446f20: copy20 src[60]->obj
[3c]; call44b2a4 SEAM bx-word!=0 ->
44b0c8#1 edx=base+8 else edx=src+c4;
44b0c8#2 obj+18/src+c4; call447030
SEAM nonzero -> xor epilogue ret0.
Modelled: sprite_ctorseg4_446f20.

Tests: assets 885/885 (bx-word-zero
edx90C4h reg-fail ret0, bx-nonzero
edx8008h ok-seam), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g658. Slice 842 results (sprite ctor seg5+6 complete)

Seg5 @446f8c: [obj+c2]=76696577h
weiv; word[src+d2]!=0 -> reg452448
SEAM eax=[a8] + call44e310 SEAM.
Seg6 loop: entry word[d8]==0 ->
success ret-obj; else find4472b0
SEAMs per pair (bx=word[d8]) zero
-> epilogue ret0; word[da]==0 ->
success ret-obj. Ctor 446d8c
head-to-ret (s837+s840+s841+s842;
seg3-head s840). Modelled:
sprite_ctorseg56_446f8c.

Tests: assets 886/886 (d2-zero skip
entry-d8-zero success retA000h calls
0, two-pair success calls2, second
find-zero fail ret0 calls2), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g659. Slice 843 results (sprite setb2 + fn447030 head)

Setb2 @447008 [b2]=edx ret-entry.
Head @447030: push sar16[obj+1ch];
pack ebx=movsx(word1a+base12) edx=
movsx(word18+base10) ecx=sar16
[obj+1ah] call44b0b0 SEAM pack +
44b0c8 SEAM init; ax=word[6]-1
cmp7 ja default447214h else jmp
table@447010h (1..8 -> 4470fa/110/
135/16b/192/1a5/1d8/093). Modelled:
sprite_setb2_447008,
sprite_fn447030_head_447030.

Tests: assets 887/887 (setb2 store,
sar5/movsx-32767/48/sar9 idx0 arm
4470fah, idx7 arm447093h, word6 0/9
default), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g660. Slice 844 results (sprite fn447030 arm7)

Arm7 @447093 (word6=8): adj-diff
pair1 -> word[obj+10h]; pair2 ->
word[obj+12h] (sar re-read of
just-stored dword); jmp default-
epilogue447214h seam. Modelled:
sprite_fn447030_arm7_447093.

Tests: assets 888/888 (adj3/2
store10=11 adj4/1 store12=8,
negative adj-1 store10=7), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17. Audit waiver: mutant
(b) old-dword sar is provably
equivalent (sar16 discards the
just-stored low word); model
faithfully re-reads then sars.

## 5g661. Slice 845 results (sprite fn447030 arm0)

Arm0 @4470fa (word6=1): bx=word
[obj+10h] + word[[base]+0ch] ->
word[obj+10h]; jmp default-
epilogue447214h seam. Modelled:
sprite_fn447030_arm0_4470fa.

Tests: assets 889/889 (5+7=12,
FFF0h+20h wrap 0010h), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g662. Slice 846 results (sprite fn447030 arm1)

Arm1 @447110 (word6=2): adj([[base]
+0ah] sar16) + sar16[obj+0eh] ->
word[obj+10h]; jmp default-
epilogue447214h seam. Modelled:
sprite_fn447030_arm1_447110.

Tests: assets 890/890 (adj3+10=13,
negative adj-1 store10=9), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g663. Slice 847 results (sprite fn447030 arm2)

Arm2 @447135 (word6=3): (adj_a-
adj_12) + sar16[obj+0eh] ->
word[obj+10h]; jmp default-
epilogue447214h seam. Modelled:
sprite_fn447030_arm2_447135.

Tests: assets 891/891 (adj3/2
store10=11, negative adj-1
store10=7), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g664. Slice 848 results (sprite fn447030 arm3)

Arm3 @44716b (word6=4): word10+=
word[[base]+0ch]; word12+=word
[[base]+0eh]; jmp default-
epilogue447214h seam. Modelled:
sprite_fn447030_arm3_44716b.

Tests: assets 892/892 (10:5+7=12,
12:FFF0h+20h wrap 0010h), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g665. Slice 849 results (sprite fn447030 arms 4+5)

Arm4 @447192 (word6=5): word12+=
word[[base]+0eh]. Arm5 @4471a5
(word6=6): adj_a+sar_e -> word10;
word12+=word[[base]+0eh]. Both
jmp default-epilogue seam.
Modelled: sprite_fn447030_arm4_
447192, sprite_fn447030_arm5_
4471a5.

Tests: assets 893/893 (arm4 wrap
0010h; arm5 adj3 store10=13
store12=12, negative adj-1
store10=9), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g666. Slice 850 results (sprite fn447030 arm6 + tail complete)

Arm6 @4471d8 (word6=7): adj-diff+
sar_e -> word10; mem-add word12
+= base_e word; fallthrough tail.
Tail @447214: test ax word 44b2bc
SEAM zero -> reporter44abe0 SEAM
ret=reporter-eax threaded; else
44b3ec SEAM ax!=0 xor ret0; else
pack-body 4 word stores + 44b0c8
SEAM xor ret0. Fn447030 head-to-
ret (s843-s850). Modelled:
sprite_fn447030_arm6_4471d8,
sprite_fn447030_tail_447214.

Tests: assets 894/894 (arm6 adj3/2
stores11/12 neg adj-1 store7;
reporter ret7777h pushes1111h/1,
ax-word gate, packcheck ret0,
body stores16/26/36/46), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g667. Slice 851 results (sprite fn4472b0)

Fn4472b0 @4472b0: eax/g47175c/
447550-SEAM ax-word gates -> join
447314h; fallthrough prejoin
44fa50/447bc8 SEAMs + [47175c]=0;
join find44334c SEAM magic
77656976h (weiv) zero -> ret0
else ctor446d8c SEAM ret=ctor.
Modelled: sprite_fn4472b0_4472b0.

Tests: assets 895/895 (eax-zero
join ret0 axval5678h, full ctor
path retB000h args8000/9000/
1111h/2222h, ax-word gate skip,
g-zero skip), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g668. Slice 852 results (sprite wrap44735c + destroy head)

Wrap @44735c: eax==0 ret0 else
447380 SEAM ecx=[obj+2] discarded,
447de8 SEAM ret threaded. Destroy
head @447380: [obj+beh]!=0 ->
443d84 SEAM + store0; 447550 SEAM
ax-word gates prework (44fa50/
447bc8 SEAMs + g47175c=0) -> tail
seam @4473ee. Modelled:
sprite_wrap44735c_44735c,
sprite_destroy447380_head_447380.

Tests: assets 896/896 (wrap zero/
call ret7777h, be-zero/ax-word/
prework-store-g paths), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g669. Slice 853 results (sprite destroy447380 mid)

Mid @4473ee: obj==g471758 store0;
list walk val4 match -> 44e5a4
SEAM break; 447550 SEAM ax-word
-> g471760=[obj+2]; seams; child
loop recursive447380 SEAMs exit
store [obj+c2]=0 (loaded null).
Modelled: sprite_destroy447380_
mid_4473ee.

Tests: assets 897/897 (eq-store,
match idx1, g7609000h, children2;
no-match/ax-word/children0),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g670. Slice 854 results (sprite destroy447380 tail complete)

Tail @447474: 44dc8c SEAM; ac!=0
and byte21 bit2 clear -> 4411c4
SEAM free; 44e804 SEAM arg
[obj+2]+24h ret threaded.
Drain micro @4474b2: child loop
447380 SEAMs exit jmp 446c3dh
shared pop ret0. Fn447380 head-
to-ret (s852-s854). Modelled:
sprite_destroy447380_tail_447474,
sprite_drainmicro_4474b2.

Tests: assets 898/898 (ac-zero/
free/bit2-skip/ff-skip ret7777h
arg9024h; drain calls2/0 ret0),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g671. Slice 855 results (sprite fn4474cc recursive find)

Fn4474cc @4474cc: 44b1f8/4485d4
SEAM ax-word gates xor ret0;
child loop recursive SEAM first
nonzero ret threaded; else
no-child ret=self. Modelled:
sprite_fn4474cc_4474cc.

Tests: assets 899/899 (gate1
ax-word ret0, gate2 ret0, empty
self8000h, found idx1 retC000h,
miss self), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g672. Slice 856 results (sprite find447514 + member447550)

Find @447514: root chain
[[461ef8]+2c] via +4, 44b1f8 SEAM
ax-word first nonzero ret=child,
else xor ret0. Member @447550:
eax==0 ret0; cmp walk root then
children (+2c deref) equal ret1
else ret0. Modelled:
sprite_find447514_447514,
sprite_member447550_447550.

Tests: assets 900/900 (find empty/
ax-word-skip foundB000h idx1/
none; member zero-entry, root
idx0, deep idx2, absent), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g673. Slice 857 results (sprite fn4475a6 head+dispatch)

Head @4475a6: sar16 diffs vs
[471740h] fields, [47182a]=word
[obj+eh]; g471758==0 -> seam
447710h; [obj] cmp5 ja ret1 else
jmp table@447574h (DATA raw-
verified idx0..5). Arms word
8/9/10 ret1; idx3 byte40h gate
11/9; idx4/5 word14/15 ebx8081h
word@1eh. Modelled:
sprite_fn4475a6_head_4475a6.

Tests: assets 901/901 (zero-seam
diffs7/5 store7777h, default ret1,
arm0 word8, byte40h 11 vs 01h 9,
arm4 14/8081h, arm5 15), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g674. Slice 858 results (sprite fn4475a6 zero dispatch)

Zero block @447710 (g758==0,
edi=0): [obj] cmp5 ja epilogue
eax=edi ret0; jmp table2@44758c
idx0..5. Arm0 word8 447ca0 SEAM
ret threaded; arm1 447934 SEAM
edx=word[obj+eh] ret threaded;
arm4 clone45 @4478a7 (not shared
@4476d3) word14/447cf4-SEAM ret
threaded ax!=0 else tail seam;
idx2/3/5 big-arm seams. Modelled:
sprite_fn4475a6_zero_447710.
(R1 defect: idx4 entry/callee/ret
fixed vs raw table2 + binary.)

Tests: assets 902/902 (default
ret0, arm0 retAAAAh word8,
arm1 retBBBBh, clone45 retCCCCh
word14 / ax-word tail seam,
big seams idx2/5), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g675. Slice 859 results (sprite fn4475a6 zero idx3 arm)

Arm3 @447723: 4474cc SEAM found
zero -> epilogue ret0; byte40h
clear -> arm1 447934 SEAM ret;
else word11 chain loop 447bc8
SEAMs exit ax==1 or next-null
ret edi threaded. Modelled:
sprite_fn4475a6_zero3_447723.

Tests: assets 903/903 (zero ret0,
arm1 retBBBBh, loop ax1 ret1
iters2, next-null ret3333h,
ax-word ret12340001h), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g676. Slice 860 results (sprite fn4475a6 zero idx2 arm)

Arm2 @4477bb: 4474cc SEAM
([461ef8h]) found zero -> ret0;
found==g47175c skip-both; g75c
nonzero -> 447bc8 SEAM word0dh;
447bc8 SEAM word0ch + store
g75c=found; 447cf4 SEAM word0ah
discarded xor ret0. Modelled:
sprite_fn4475a6_zero2_4477bb.
(R1 defect: cf4 common-tail step
missing on same-skip path fixed.)

Tests: assets 904/904 (zero,
same-skip, g75c-zero skip-first,
full both bc8 storeA000h),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g677. Slice 861 results (sprite fn4475a6 zero idx5 head)

Arm5 head @447846: 452448 SEAM
reg from word[obj+ch]; walk
[471730h] list cmp [ecx]==reg,
gate byte80h/4485d4-SEAM ax-word;
hit -> 44fa50/447bc8 SEAMs word
12h; all exits join @4478a7 seam.
Modelled: sprite_fn4475a6_zero5_
447846.

Tests: assets 905/905 (empty join,
byte80 hit idx1, 85d4-gate hit
idx1, mismatch none), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g678. Slice 862 results (sprite fn4475a6 join+tail complete)

Join @4478a7: word14/15 sete,
ebx8081h, first 447cf4 SEAM
ax-word gates inline ret=edi
threaded; else chain tail loop
[[461ef8h]+2ch] byte2/447550
gates + 447cf4 SEAMs, exit
di-word nonzero or exhaust
ret=edi. Fn4475a6 entry-
to-ret (s857-s862). Modelled:
sprite_fn4475a6_join_4478a7.

Tests: assets 906/906 (first ret
12345678h word14, tail empty
ret12340000h word15, entry hit
ret7777h, gated exhaust ret0,
550 ax-word ret3333h), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g679. Slice 863 results (sprite fn447934 head)

Head @447934: 44b1f8 SEAM ax-word
-> join; root chain [[461ef8h]
+2ch] climb +2 while byte&1, flag
test AND 44b1f8-SEAM word; hit ->
clear g760 byte21 bit0, set ebx
byte21 bit0, [471760h]=ebx; join
seam @4479d6. Modelled:
sprite_fn447934_head_447934.
(R1 defect: hit needs res ODD
(flag AND res_word test), model
fixed; ax-gate + bit0-flag pins
added.)

Tests: assets 907/907 (first-gate
join, empty join, hit idx1
storeB000h set11h clearFEh,
flag0-advance + g760-zero hit),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g680. Slice 864 results (sprite fn447934 tail complete)

Tail @4479d6: 44b1f8 SEAM ax-word
-> ret0 (edi) else 4474cc SEAM
zero ret0; seams + saved-edx word
at 10h; 447bc8 loop exit ax==1 word
or next-null ret edi threaded.
Fn447934 head-to-ret (s863-s864).
Modelled: sprite_fn447934_tail_
4479d6.

Tests: assets 908/908 (b1f8 ax-word
ret0 word5678h, find ret0, loop
ax1 ret1 iters2, next-null ret
3333h, ax-word ret12340001h),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g681. Slice 865 results (sprite micros + fn447a90 head)

Micros: set760 @447a58 clear/set
byte21 bit0 + store ret=g760-old;
set758 @447a7c store ret=eax;
clr758 @447a84 store0 ret=eax.
Fn447a90 head @447a90: 447550
SEAM ax-word prework + g75c=0;
ecx==g758 store0; seams; byte20
bit0 clear; [obj+2] null -> tail
seam else next seam. Modelled:
sprite_set760_447a58,
sprite_set758_447a7c,
sprite_clr758_447a84,
sprite_fn447a90_head_447a90.

Tests: assets 909/909 (set760
ret9000h clearFEh set11h / zero
old; set758/clr758 ret7777h;
head ax-word skip byteFEh
next-seam, prework+stores tail),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g682. Slice 866 results (sprite fn447a90 mid complete + fn447b5c)

Mid @447b28: [obj+2]!=0 -> seams
word3 447ca0 ret mid-threaded;
null -> epilogue ret head-threaded.
Fn447a90 head-to-ret (s865-s866).
Fn447b5c @447b5c: byte20 bit0 set,
seams word6/word3, ret second
threaded. Modelled:
sprite_fn447a90_mid_447b28,
sprite_fn447b5c_447b5c.

Tests: assets 910/910 (tail ret
AAAAh, mid retBBBBh, fn447b5c
done ret7777h byte11h), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g683. Slice 867 results (sprite fn447bc8 head gates)

Head @447bc8: ebx==ffffh gatepass;
bl1+4485d4ax0 clears flags bit0;
bh80h test flags&ebx_eff (bh bit7
cleared) nonzero gatepass else
ret0; else flags&ebx==ebx gatepass
else ret0. Gatepass seam @447c0a.
Modelled: sprite_fn447bc8_head_
447bc8.

Tests: assets 911/911 (ffff gate,
dl-clear ret0, ax-nonzero pass,
bh80 ebx_eff0 ret0, 8180h eff180h
ret0/pass8100h), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g684. Slice 868 results (sprite fn447bc8 body complete)

Body @447c0a: word[esi]==3 +
4485d4 ax0 -> byte21 bit1 set
ret1; else main: 740 swap,
44811c maybe (word3), 44b1f8
byte12 gate, sar16 diffs 44add0,
indirect [ecx+38] call ret
threaded, 740 restore.
Fn447bc8 head-to-ret (s867-s868).
Modelled: sprite_fn447bc8_body_
447c0a.

Tests: assets 912/912 (word3
ret1 byte12h->12h+2, main
44811c byte20h diffs7/5 ret
7777h, word5 no-44811c byte21h
diffA-6), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g685. Slice 869 results (sprite fn447ca0 + fn447cf4 head)

Fn447ca0 @447ca0: 447bc8 SEAM
ax-word flag + recursive child
loop all-children flag, ret
flag. Fn447cf4 head @447cf4:
twin gates of 447bc8 (ffff/dl-
clear/ch80) -> gatepass seam
@447d31 else fail seam @447d80.
Modelled: sprite_fn447ca0_
447ca0, sprite_fn447cf4_head_
447cf4.

Tests: assets 913/913 (own ax-
word ret0, own-hit, child-hit,
none; cf4 ffff gate, dl-clear
fail, ch80 pass, width fail),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g686. Slice 870 results (sprite fn447cf4 body complete)

Body @447d31: 447bc8 SEAM ax-word
own hit ret1; else child loop
gate (mask ffff or flags&mask)
447cf4-recursive first ax hit
ret1; exhaust xor ret0 @447d80.
Fn447cf4 head-to-ret (s869-s870).
Modelled: sprite_fn447cf4_body_
447d31.

Tests: assets 914/914 (own ret1,
empty ret0, ffff child idx1
calls2, flags-gate skip calls0,
flags-pass child idx1), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g687. Slice 871 results (sprite fn447d88 + fn447db8)

Fn447d88 @447d88: +2 chain loop
447bc8 SEAMs exit ax==1 word or
next-null ret last threaded.
Fn447db8 @447db8: 44fa50 SEAM +
word[esp]=edx-low16 447bc8 SEAM
ret threaded. Modelled:
sprite_fn447d88_447d88,
sprite_fn447db8_447db8.

Tests: assets 915/915 (chain
ax-word ret12340001h iters1,
next-null ret2222h iters2,
wrap ret7777h word5678h),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g688. Slice 872 results (sprite fn447de8/e18/e64)

Fn447de8 @447de8: 44fa50 SEAM +
word=edx-low16 447ca0 SEAM ret
threaded. Fn447e18 @447e18:
buf word=edx-low16 +2 chain
447bc8 loop exit ax==1/next-null
ret last. Fn447e64 @447e64:
44fa50 SEAM word3 447ca0 SEAM ret
threaded. Modelled:
sprite_fn447de8_447de8,
sprite_fn447e18_447e18,
sprite_fn447e64_447e64.

Tests: assets 916/916 (de8 ret
7777h word5678h, e18 ax-word ret
12340001h iters1 / null ret2222h,
e64 ret7777h), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g689. Slice 873 results (sprite fn447e9c reg/alloc)

Fn447e9c @447e9c: 447fbc SEAM
nonzero -> reporter44abe0 SEAM
pushes [g73c,3,obj] ret threaded;
zero -> alloc44e3b0 [471744h]/24h
nonzero -> 444b74 SEAM byte1f=0
[20]=edx ret0; zero -> reporter
pushes [g73c,2710h] ret threaded.
Modelled: sprite_fn447e9c_447e9c.

Tests: assets 917/917 (reporter1
retAAAAh pushes1111h/3/8000h,
alloc-done ret0 store2222h,
reporter2 retBBBBh pushes1111h/
2710h), engine 66/66, sdl 19/19,
viewer 6/6, blk0 17/17.

## 5g690. Slice 874 results (sprite fn447f10 walk + fn447f40 find)

Fn447f10 @447f10: first byte0
ret0; stride24 walk 447e9c SEAM
nonzero -> 44ad44 SEAM ret
threaded; byte24 0 -> ret0.
Fn447f40 @447f40: [47174ch] list
453cd7 strcmp-SEAM match ->
44e5a4 SEAM xor ret0; exhaust ->
reporter pushes [g73c,271ah,name]
ret threaded. Modelled:
sprite_fn447f10_447f10,
sprite_fn447f40_447f40.

Tests: assets 918/918 (empty
ret0, found ret7777h iters2,
exhaust ret0; match idx1 ret0,
reporter retBBBBh pushes), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g691. Slice 875 results (sprite fn447f90 walk + fn447fbc find)

Fn447f90 @447f90: first byte0
ret0; stride24 walk 447f40-seam
nonzero -> 44ad44 ret threaded;
byte24 0 -> ret0. Fn447fbc
@447fbc: [47174ch] 453cd7
strcmp-seam match ret [entry+20h];
exhaust xor ret0. Modelled:
sprite_fn447f90_447f90,
sprite_fn447fbc_447fbc.

Tests: assets 919/919 (empty
ret0, found retAAAAh iters2,
exhaust ret0; none ret0, match
ret3333h idx1), engine 66/66,
sdl 19/19, viewer 6/6, blk0 17/17.

## 5g692. Slice 876 results (sprite fn447ff4/448040/448080)

Fn447ff4 @447ff4: [obj+beh]=0,
word10=[47182ah] seams 44ae08/
447bc8 ret threaded. Fn448040
twin minus be store. Fn448080:
[obj+beh] gate 443d84 SEAM,
register443c5c cb447ff4 store
be ret threaded. Modelled:
sprite_fn447ff4_447ff4,
sprite_fn448040_448040,
sprite_fn448080_448080.

Tests: assets 920/920 (ff4 ret
7777h be0 word5678h, 8040 ret
7777h, 8080 free/store9999h
cb447ff4h / nofree), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g693. Slice 877 results (sprite fn4480b0/e0/104)

Fn4480b0 @4480b0: twin of 448080
cb448040h via 443c6c. Fn4480e0
@4480e0: be gate 443d84 + store0
ret threaded / zero ret=eax-in.
Fn448104 @448104: setne flag
ret preserves eax bits16-31.
Modelled: sprite_fn4480b0_4480b0,
sprite_fn4480e0_4480e0,
sprite_fn448104_448104.

Tests: assets 921/921 (0b0 free
cb448040h store9999h / nofree,
e0 free ret7777h / zero ret8000h,
104 ret12340001h / 12340000h),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g694. Slice 878 results (sprite get461ef8 + fn44811c)

Get @448114 ret [461ef8h].
Fn44811c @44811c: byte20 bit4 ->
ret eax-in; ac==0 -> 442600 ret;
else 443174/44add0 seams, min1
cwde + min2 movsx packs, 44b0b0/
441974 ret threaded. Modelled:
sprite_get461ef8_448114,
sprite_fn44811c_44811c.
(R1 defect: min else-branches use
dx/bx-overwritten words (partial
loads @44816f/@448184), not sar
full; model+pins fixed, signed-jl
pins added.)

Tests: assets 922/922 (get ret,
flag10 ret8000h, aczero retBBBBh,
main min1=2 min2=3 flag8=1,
else-mins 4/1 flag0, signed -1/-2),
engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g695. Slice 879 results (sprite fn4481e0 + 740 micros)

Fn4481e0 @4481e0: climb +2 while
byte20&1, flag test ax-word;
flag0 ret0 else 44811c SEAM ret
threaded. Set740 @448218 swap
ret old threaded; get740 @448228
ret [471740h]. Modelled:
sprite_fn4481e0_4481e0,
sprite_set740_448218,
sprite_get740_448228.

Tests: assets 923/923 (flag0
ret0, call ret7777h, set740 ret
9000h store8000h, get ret9000h),
engine 66/66, sdl 19/19, viewer
6/6, blk0 17/17.

## 5g696. Slice 880 results (sprite fn448230 slot push)

Fn448230 @448230: cursor
[461f1ch] jb 471724h (unsigned)
slot push [cursor]=old740,
[471740h]=eax, cursor+=4 ret0;
full -> reporter271eh pushes
[g73c,271eh] ret threaded.
Modelled: sprite_fn448230_448230.

Tests: assets 924/924 (push
cursor471727h slot9000h ret0,
boundary724h reporter ret7777h,
above724h reporter), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g697. Slice 881 results (sprite fn448274 slot pop)

Fn448274 @448274: cursor
[461f1ch] ja 4716a4h (unsigned
strict) slot pop eax=[cursor-4],
[471740h]=eax, cursor-=4 ret0;
empty -> reporter271dh pushes
[g73c,271dh] ret threaded.
Modelled: sprite_fn448274_448274.

Tests: assets 925/925 (boundary
a4h reporter ret7777h, pop
cursor4716a1h store9000h ret0,
pop 4717fch storeAAAAh), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g698. Slice 882 results (sprite fn4482b4 find + getword0)

Fn4482b4 @4482b4: bx=word[eax]
zero-ext cmp full edx-target
match ret eax-in; else +2c
child loop recursive first
nonzero ret threaded; exhaust
xor ret0. Getword0 @4482e4
ax=word[eax] ret (upper kept).
Modelled: sprite_fn4482b4_4482b4,
sprite_getword0_4482e4.

Tests: assets 926/926 (self ret
8000h, child retB123h idx1,
exhaust ret0, big-target no-match,
getword ret12345678h), engine
66/66, sdl 19/19, viewer 6/6,
blk0 17/17.

## 5g699. Slice 883 results (sprite fn4482e8 complete)

Fn4482e8 @4482e8: arg2==0 ->
reporter2712h ret threaded;
44ee30 seam zero -> ret0;
strlen+1 vs cap jbe fits -> copy
seams xor ret0; else alloc44dc20
zero -> reporter2710h ret, else
free old + store new buf/cap +
copy seams xor ret0. Modelled:
sprite_fn4482e8_4482e8. NOTE:
falsifier audit VERIFIED
on resume (closed).

Tests: assets 927/927 (reporter
2712h retAAAAh, seam0 ret0, fits
done/boundary, realloc store
A000h/cap201h, reporter2710h
retBBBBh), engine 66/66, sdl
19/19, viewer 6/6, blk0 17/17.

## 5g700. Optimization step 0: baseline timings

Protocol: 1 warm-up run discarded, 3 timed runs/suite,
profiler OFF, wall-clock medians, sequential from repo
root with -B; loadavg recorded per run. Medians: assets
7.57s (7.60/7.43/7.57), engine 36.15s (36.15/46.63/35.61;
run2 load spike, median robust), sdl 27.45s
(27.92/27.45/27.30), viewer 3.53s (3.53/3.49/3.68), blk0
0.05s. Counts verified 927/66/19/6/17, rc0 all.
Loadavg-1min 0.86->2.0 during engine block, settling
~1.5. These are the BEFORE numbers for interleaved A/B
comparisons (items 1/2/5). Full plan: OPTIMIZATIONS.md.

## 5g701. Optimization item 1 results (PNG cache landed)

Domain-gated memoizer in active tools/assets.py (orig
renamed _orig at :43939, wrapper after): type-is-int
dims, str plain/rowtable, bytes/bytearray pixels+pal,
valid len; content key; 96MiB byte-cap LRU keys+
results; skip-store oversize; fresh tuple/list-copy
returns; fall-through uncached. Original moved
byte-identical to legacy/tools/assets.py (git rename,
Jogo original symlink; frozen, off import path).
Appended test_opt_pngcache. Interleaved engine A/B:
orig median 34.03s, cached 16.97s, ratio 2.005x;
single-run sdl 15.7s vs 27.45 baseline. Falsifier:
R1 pin-gaps (variant/hit-poison/cap) + delta1
(bool prime/hit oracle), delta2 VERIFIED all mutants
killed; candidate code clean (29-case parity).

Tests: assets 928/928, engine 66/66 (19.3s), sdl
19/19 (15.6s), viewer 6/6, blk0 17/17.

## 5g702. Optimization item 2 results (parallel runner)

New tools/run_suites_parallel.sh (built from copy;
tools/run_suites.sh byte-identical, diff empty):
mktemp log per invocation, suites concurrent, per-pid
rc collection, duplicate args deduped, trap cleanup.
Interleaved OLD vs NEW full runs: OLD median 42.39s
(42.25/42.39/44.0), NEW 18.74s (18.68/19.14/18.74),
ratio 2.262x (proven band). Falsifier VERIFIED: stub
fail-injection/dup/bogus-TMPDIR/SIGINT scenarios + real
concurrent run counts exact; non-blocking console line
order drift + SIGINT orphan note. Sequential runner
remains the falsifier/mutant protocol.

## 5g703. Optimization item 3 results (pins + definition)

Appended test_opt_timer_pins (lock 0/19, suck 0/59,
grow 9) + test_opt_writepng_ch4 (IHDR color_type 6 +
IDAT roundtrip). Falsifier R1: timer pins VERIFIED
(5 mutants killed, executed); found PRE-EXISTING
zero-coverage seam write_png ch4 branch (viewer-
consumed; else6->2 mutant passed full assets) —
closed in-slice by ch4 pin (delta VERIFIED).
Completeness: 29 transitive zero-ref symbols cleared
by caller-pin reasoning only (per-symbol mutants
UNVERIFIED beyond write_png) — hole class NOT claimed
closed generally; narrower claim only.
Standing workflow (hybrid cadence, owner-approved):
per slice targeted + assets; full five at checkpoints
and shared-code slices. Shared-code = any helper
referenced by engine/viewer/SDL code (consumption
graph), or any edit to an existing helper instead of
appending. Falsifier cap (item 4) rides on same
definition, effective from this slice (R1 was capped).
Residual: classification stays human judgment (no
mechanical checker); append-shadow slip paths
identified, unexecuted.

Tests: assets 930/930.

## 5g704. Optimization item 5 results (SDL build-once)

tools/test_sdl.py now builds engine_sdl once in
setUpClass (class tempdir; tearDownClass cleanup);
test_frame inline build removed, _build returns
shared EXE/ENV. Original moved byte-identical to
legacy/tools/test_sdl.py (git rename). Interleaved
SDL A/B: orig median 15.61s, build-once 13.62s,
ratio 1.146 — noise band (<25%), unproven-but-
harmless per protocol. Falsifier VERIFIED: derivation
exact (3 hunks), build-removed/early-delete/wrong-exe
mutants all fail loudly, skipUnless skips setUpClass
(host-probed), fresh-vs-shared PPM byte-identical.

Tests: sdl 19/19 (13.3s). All optimization items
0-5 landed; item 6 (wait-probing) long in practice.

## 5g705. Slice 884 results (sprite get50 + fn448444)

Get50 @448440: eax=[eax+50h] ret.
Fn448444 @448444: size=edx (0->1), cmp
size vs [obj+a4h] equal -> xor ret0; else
calloc44dc6c seam (eax=size, edx=1) null
-> reporter2710h ret threaded, else copy
444b74 seam + free44dc8c old, store
[obj+50h]=newbuf, [obj+a4h]=size, ret0.
Modelled: sprite_get50_448440,
sprite_fn448444_448444.

Tests (hybrid cadence): targeted OK, assets
931/931; full five at s890 checkpoint.

## 5g706. Slice 885 results (fn4484b4/448500/448520)

Fn4484b4 @4484b4: pack44b0c8 x2 seams
(obj+8, obj+18h), upd447030 seam, child
loop [obj+2ch] call448500 discarded,
tail 447de8 (edx=3, eax=[obj+2], ebx=1)
ret threaded. Fn448500 @448500 rec:
447030 seam, children all walked, ret
LAST (leaf ret = 447030 threaded).
Fn448520 @448520: pack seam ret threaded.
Modelled: sprite_fn4484b4_4484b4,
sprite_fn448500_448500,
sprite_fn448520_448520.
A/B tooling run (owner-ordered): same model
+tests in old tree (daad1e4 worktree) under
OLD protocol and current tree under NEW;
parity + timing in 5g707.

Tests (new tree, hybrid): targeted OK,
assets 932/932.

## 5g707. Slice 885 A/B tooling run (parity + timing)

Same model+tests in old tree (daad1e4 worktree
/tmp/old885, OLD protocol) and current tree (NEW).
Parity battery: 34 output comparisons old-vs-new
modules identical (fails=0). Falsifiers: old-tree
VERIFIED (full protocol), new-tree VERIFIED
(capped) — all 5 mutants killed both sides.
Timing (lead suite-checking): OLD targeted +
full-five sequential = 74.3s wall (engine 35.4s
uncached); NEW targeted+assets = 7.8s.
Decomposition: cadence alone (new-tree full-
sequential median 42.4s vs 7.8s) ~34.6s; cache
engine 2.005x interleaved (item 1); parallel
checkpoint 2.262x (item 2). Falsifier suites
~8s both sides (spot-assets was already
practice; cap formalized it). Headline per-
slice lead suite time: ~75s -> ~8s. Modelling
time excluded (second run reuses probe
knowledge — not comparable). Old worktree
removed after parity; new-tree 885 lands
in the s890 checkpoint.

## 5g708. Slice 886 results, NEW first (batch 885-894)

Fn448530 @448530: edx0->target
[461ef8h]; sar16 [obj+ch] pushed,
[obj+ah] sar16 ecx; diffs movsx
word12/word10 minus target+12h/10h;
call44b0b0 seam ret threaded.
Micros: getc/geta sar16 @448574/
44857c, setb6/getb6 @448584/44858c
(set ret=eax threaded), add54
@448594, getac @448598.
Modelled: sprite_fn448530_448530,
sprite_getc_sar16_448574,
sprite_geta_sar16_44857c,
sprite_setb6_448584,
sprite_getb6_44858c,
sprite_add54_448594,
sprite_getac_448598.

Tests (NEW hybrid): targeted OK,
assets 933/933. OLD run pending.

## 5g709. Slice 887 results, OLD first (batch 885-894)

Fn4485a0 @4485a0: ac0 or byte21&4 ->
skip store; else 4411c4 seam release;
store [obj+ach]=edx, edx!=0 -> byte21|=4;
ret seam if release else eax threaded.
Get2 @4485d0 micro. Fn4485d4 @4485d4:
climb +2 while byte20&1 and word2!=0,
ret 1 iff final flag1 (setne chain).
Set20w @4485fc (ret=store=dx&FFFF),
get20w @44860c (upper preserved).
Modelled: sprite_fn4485a0_4485a0,
sprite_get2_4485d0, sprite_fn4485d4_4485d4,
sprite_set20w_4485fc, sprite_get20w_44860c.

Tests: OLD full-five OK 74.0s (assets 930);
NEW targeted+assets OK 7.7s (assets 934).

## 5g710. Slice 888 results, NEW first (batch 885-894)

Fn448614 @448614 complete: head sar
diffs vs [471740h] (ebx!=0 path) or
740-fields (ebx==0), pack1 44add0,
pack2 44b0b0 (sar c pushed), esi==0
-> 443174 seam select, pack3 44b0b0,
44b2bc ax-WORD gate (0 -> xor ret0),
tail diffs movsx pack4 44b0b0,
44add0, 441974 ret threaded.
Modelled: sprite_fn448614_448614.

Tests (NEW hybrid): targeted OK,
assets 935/935. OLD run pending.

## 5g711. Slice 889 results, OLD first (batch 885-894)

Fn448754 @448754 complete (twin of
448614, shifted locals): head sar diffs,
pack1 44add0, pack2 44b0b0 (buf locals+0),
esi0->443174 (edx=&local+8), pack3
44b0b0 (buf locals+20h), 44b2bc ax gate,
tail diffs (subtrahend = stored bx at
buf+2 = sar(pack1 dword28)), pack5
44add0 (ecx=stack arg1), final 4414c8
ret threaded, ret 4. Modelled:
sprite_fn448754_448754.
Slice 888 closed both trees (new delta
VERIFIED, old VERIFIED; diff_a fix
propagated). Tests: OLD full-five OK
78.2s (assets 932); NEW targeted+assets
OK ~8s (assets 936). Falsifiers pending.

## 5g712. Slice 890 results, NEW first (batch 885-894)

Fn4488a4 @4488a4 complete: pack0
44b0b0 diffs (s16 w2+g740w12,
s16 w0+g740w10), 44b420 ax-WORD
gate -> 44284c ret threaded;
path B packs P1-P4 44add0 +
448aa4 seams, word[esi+6] cmp2
signed jle -> ret aa4#2, else
P5-P8 + aa4 ret aa4#4
(@4488a4-448a2a). Modelled:
sprite_fn4488a4_4488a4.
Slice 889 closed both trees
(VERIFIED x2, parity clean).
Tests (NEW hybrid): targeted OK,
assets 937/937. OLD run pending;
890 checkpoint timed runs next.

## 5g713. Slice 891 results, OLD first (batch 885-894)

Fn448aa4 segA @448aa4-448b8b: word2-eq
gate (neg/big exits ret objA-hi|w2),
minword pick + s16 other, belowgate
sar([esp-2]) vs sar(g740+12h)-1,
clamps, tail word adds, sum<=0 exit
(ret sar_e), else 442a74 seam ret.
Modelled: sprite_fn448aa4_segA_448aa4.
Slice 890 closed both trees (VERIFIED
x2, parity clean; checkpoint SEQ
41.33s vs PAR 18.82s ratio 2.195).
Tests: OLD full-five OK 75.3s (assets
934); NEW targeted+assets OK 8.3s
(assets 938). Falsifiers pending.

## 5g714. Slice 892 results, NEW first (batch 885-894)

Fn448aa4 segB @448b8c-448c6d: word0-eq
gate (neg/big exits ret objA-hi|w0a),
minword2 pick + sar other dword0,
gate14 sar([esp+4]dword incl pick|
low16) vs sar(g740+14h)-1 jg exit,
clamps, tail stores [esp+4]/[esp+6]
words, esi+=sar(g740+10h)-
sar(final [esp+4]dword); +1 jle exit
(ret sar final), else 442b18 ret.
Modelled: sprite_fn448aa4_segB_448aa4.
Slice 891 closed both trees (new R1
tail defects fixed, delta VERIFIED x2;
parity clean). Tests (NEW hybrid):
targeted OK, assets 939/939. OLD pending.

## 5g715. Slice 893 results, OLD first (batch 885-894)

Fn448aa4 segC @448c6e-448cf4: 44ae08
x2 seams, 44fc18 ax-WORD gate (0 ->
common epilogue ret gate threaded),
word adds w10/w12 into stack slots
[esp+ch]/[esp+8]/[esp+eh]/[esp+ah],
442cdc seam ret threaded. Modelled:
sprite_fn448aa4_segC_448aa4.
Slice 892 closed both trees (VERIFIED
x2, parity clean). Tests: OLD full-five
OK 75.0s (assets 936); NEW targeted+
assets OK 8.1s (assets 940). 893
falsifiers pending.

## 5g716. Slice 894 results, NEW first (batch 885-894)

Fn448cfc @448cfc complete: diffs
sar([eax])+sar(g740+10h), sar(g740+
eh)+movsx word[eax], pack44add0
discarded, 44b1f8 ax-WORD gate
0 -> ret gate threaded; else
442c20 seam (ebx=zero-ext cl)
ret threaded (@448cfc-448d59).
Modelled: sprite_fn448cfc_448cfc.
Slice 893 closed both trees
(VERIFIED x2, parity clean).
Tests (NEW hybrid): targeted OK,
assets 941/941. OLD run pending.

## 5g717. Benchmark batch 885-894 close-out (NO commit)

All 10 slices implemented in BOTH trees (old
worktree daad1e4 vs current), each side falsifier
VERIFIED (888 diff_a model fix + 891 tail fixes
propagated both trees, delta VERIFIED x2 each).
Parity batteries per slice: 104 output comparisons,
0 fails. Lead suite time/slice: OLD full-five
sequential 71.8-78.2s (sum ~747s/10); NEW
targeted+assets 7.7-8.3s (sum ~80s/10) = ~9.3x.
890 checkpoint (new tree): SEQ median 41.33s vs
PAR 18.82s = 2.195x; vs old-tree checkpoint
~75s = ~4x wall. Falsifier suites ~8-15s/side/
audit both sides (spot-assets practice both;
cap formalized). Modelling time excluded
(learning effect; alternation spreads it).
Batch left UNCOMMITTED per owner order: new
tree carries 885-894 (§5g705-§5g717) in working
copy; old worktree removed after parity.

## 5g718. Slice 895 + tooling decision (owner order)

OWNER DECISION: new tooling fully adopted as
the DEFAULT (hybrid cadence: targeted+assets
per slice; full five via parallel runner at
checkpoints and shared-code slices). Old
full-sequential per-slice protocol is used
ONLY when things go completely wrong /
strictly necessary. Subagents MUST be
instructed likewise (no old tooling).

Fn448d5c @448d5c: 452448 seam result ->
store0, obj -> store4, 44e310 seam ret
threaded. Fn448d88 @448d88: find key in
[471730] list (node f4): empty -> ret eax
obj; found -> 44e5a4 seam ret threaded;
exhaust -> ret LAST node obj loaded.
Fn448db4 @448db4: recursive child-tail
(first walk unused): leaf -> ret eax obj;
else ret LAST child rec ret. Micro
@448ddc: eax=[eax*4+461f20] table load.
Modelled: sprite_fn448d5c_448d5c,
sprite_fn448d88_448d88, sprite_fn448db4_448db4,
sprite_table461f20_448ddc. Tests (NEW
tooling): targeted OK, assets 942/942
(7.2s). Falsifier pending.

## 5g719. Slice 896 results (new tooling)

Slice 895 closed VERIFIED (falsifier
diff-falsifier-s895-max, 8/8 mutants
killed) and committed d52d551.
Fn448df0 @448df0: 44b480 seam; edx
FULL test 0 -> store 0x448e1c else
seam ptr into [471830]; 44b508 seam
ret threaded (its test eax is DEAD).
Jmp @448e20 -> 44b4d8 seam ret.
Fn448e28 @448e28: flag pack from
bl bits (8->20h,1->01,2->02,4->0ch)
and edx bit29 (dh&20h after shr16)
->10h; xor eax start (upper zero).
Modelled: sprite_fn448df0_448df0,
sprite_jmp44b4d8_448e20,
sprite_fn448e28_448e28. Tests (NEW):
targeted OK, assets 943/943 (7.2s).
Falsifier pending.

## 5g720. Slice 897 results (new tooling)

Slice 896 closed VERIFIED (falsifier
diff-falsifier-s896-max, 8/8 mutants
killed). Fn448e94 TRUE ENTRY @448e94
(push ebx/ecx/esi/edi/ebp hidden in
misaligned bytes after 2 tables):
cmp eax,5 UNSIGNED ja -> exit4494a6
ret0; jmp table @448e60 raw dwords
[448ec9 ret1, 4494a6 ret0, 448ed7 BIG
ARM, 4494a6 ret0, 448ead ret45ce60h,
448ebb ret47184ch]. Big arm = slice
898+ (seam here). Modelled:
sprite_fn448e94_448e94. Tests (NEW):
targeted OK, assets 944/944 (7.7s).
Falsifier pending.

## 5g721. Slice 898 results (new tooling)

Slice 897 closed VERIFIED (falsifier
diff-falsifier-s897-max, 6/6 mutants
killed). Big-arm head @448ed7: IAT
[4732c8] FULL test je exit ret0; IAT
[4732b0] je exit ret0; IAT [4732e4]
result discarded; version dword
UNSIGNED dispatch: <100h/102h<v<200h/
>206h -> 449491 short tail ret0
(calls [47329c] + [471830] then exit);
==100h -> 44907a, ==101h -> 449394,
==102h -> 44944f, ==200h -> 448f5b,
200h<v<=206h -> 448f87 (all ARM
bodies = slices 899+, seam-threaded).
Modelled: sprite_fn448e94_bigarm_448ed7.
Tests (NEW): targeted OK, assets
945/945 (7.5s). Falsifier pending.

## 5g722. Slice 899 results (new tooling)

Slice 898 closed VERIFIED (falsifier
diff-falsifier-s898-max, 6/6 mutants
killed). Arm448f87 @448f87: call
448e28 pack (inlined), word store
[47184a]=ax, edx=ver-200h cmp6
UNSIGNED ja 449019; table2 @448e78
raw: idx0=448fd3 ([47183c]=2, jmp
449019, ax untouched), idx1=448fb5
(or1,[83c]=1), idx2=448fdf (or1,
[83c]=0), idx3=448ff7 (or1,[83c]=3),
idx4=448fc4 (or2,[83c]=1),
idx5=448feb (or2,[83c]=0),
idx6=449006 (or2,[83c]=3); idx>=1
store [47184a]=ax modified @449013.
R1 defect (idx0 steps claimed the
skipped @449013 re-store ran) fixed:
idx0 returns before that step; trace
pinned both ways. Delta VERIFIED
(diff-falsifier-s899d-max); 899 CLOSED.
Modelled: sprite_fn448e94_arm448f87_448f87.
Tests (NEW): targeted OK, assets
946/946 (7.7s). Falsifier pending.

## 5g723. Slice 900 results (new tooling)

Tail449019 @449019: pack args ebx=
shr16([esp+ch]) zero-ext, edx=zero-ext
word[esp+ch]; 44add0 + 44ae08 x2 +
44b760 + [471830] seam results ALL
dead (eax overwritten); 444d10 tick
-> [471840]; jmp 44949b -> exit
ret0 ALWAYS. Modelled:
sprite_fn448e94_tail449019_449019.
Tests (NEW): targeted OK, assets
947/947 (7.5s). Falsifier VERIFIED
(agent-67); 900 CLOSED.

## 5g724. s900 checkpoint close (896-900)

Slices 896-900 all CLOSED VERIFIED
(falsifiers diff-falsifier-s896-max,
s897-max, s898-max, s899-max + delta
s899d-max idx0 trace fix, agent-67
for s900). Fn448e94 fully sliced so
far: head+table (897), big-arm head
+449491 tail (898), arm448f87 (899),
tail449019 (900); remaining fn448e94
arms: 448f5b loop (901), 44907a,
449394, 44944f bodies (902+).
Checkpoint: full five via PARALLEL
runner ALL OK, 19.2s wall. New
tooling remains default (owner);
checkpoint commit every 10 slices.
895 committed d52d551 earlier; this
checkpoint commits 896-900.

## 5g725. Slice 901 results (new tooling)

s900 checkpoint committed 5eb3865
(parallel full-five ALL OK 19.2s).
Arm448f5b @448f5b (v==200h entry):
esi=200h loop: call [4732c8] seam;
eax==0 -> exit to arm448f87 (eax=0);
else call [4732b0] seam (discarded),
jmp loop. Modelled as seam-stream
consumer: sprite_fn448e94_arm448f5b_448f5b
(c8 stream without 0 -> no_zero branch,
documented abstraction). Tests (NEW):
targeted OK, assets 948/948 (7.4s).
Falsifier pending.

## 5g726. Slice 902 results (new tooling)

Slice 901 closed VERIFIED (falsifier
diff-falsifier-s901-max, 5/5 mutants
killed). Arm44907a head @44907a:
test BYTE[esp+fh],40h (bit, not eq)
-> call 444d9c seam; setne/and/jne
nonzero -> exit ret0; else common
stores [471848]w=0 [47183c]=5 tick
->[471840], 44ae08 seam; ebp
UNSIGNED dispatch <28h/==28h/
28h<v<73h/==73h/73h<v<76h (sub
<=74h 4492d2 else 4492e0)/==76h/
==77h/==78h/==79h/>79h->449155
tail complete (byte20h gate store
[471848]w=ebp-lo, ret0 always).
Sub-bodies = slices 903+ (seam).
Modelled: sprite_fn448e94_arm44907a_44907a.
Tests (NEW): targeted OK, assets
949/949 (7.5s). Falsifier pending.

## 5g727. Slice 903 results (new tooling)

Slice 902 closed VERIFIED (falsifier
diff-falsifier-s902-max, 7/7 mutants
killed). Arm449124 @449124 (entry
28h<ebp<73h, modelled total): ==70h
->44929a, ==71h->4492a8, >=72h->
4492b6; sub44913d (<70h): <2dh->
449155 tail ret0, ==2dh->449262,
==2eh->449270, else->449155 tail.
ARM bodies = slices 904+ (seam).
Modelled: sprite_fn448e94_arm449124_449124.
Tests (NEW): targeted OK, assets
950/950 (7.5s). Falsifier pending.

## 5g728. Slice 904 results (new tooling)

Slice 903 closed VERIFIED (falsifier
diff-falsifier-s903-max, 6/6 mutants
killed). Arm44918d segment @44918d:
targets are REAL imm-store joins
(word[471848]=imm16 -> jmp449168
-> ret0): ==22h 2200h, ==23h 2300h,
==24h 2400h, ==25h 2500h, ==26h
2600h, >=27h 2700h, ==21h 2100h,
==13h 1300h (==12h is TAIL),
==8h 0008h; SPEC449326 (==10h:
[461fc0] gate, byte|=0ch, store
ebp-lo) & SPEC44935b (==11h:
[461fc2] gate, store 1100h,
byte|=20h); TAIL449155 complete.
SUPERSEDES s902 seam threading for
44918d-family targets (ret0+imm).
Modelled: sprite_fn448e94_arm44918d_44918d.
Tests (NEW): targeted OK, assets
951/951 (7.8s). Falsifier pending.

## 5g729. Slice 905 results (new tooling)

Slice 904 closed VERIFIED (falsifier
diff-falsifier-s904-max, 7/7 mutants
killed). Arm449124 REAL targets
@449124 (supersedes s903 seam
threading): ==70h imm7000h (44929a),
==71h imm7100h (4492a8), >=72h
imm7200h (4492b6); sub44913d:
<2dh TAIL449155, ==2dh imm2d00h
(449262), ==2eh imm2e00h (449270),
else TAIL. All JOIN->ret0.
Modelled: sprite_fn448e94_arm449124r_449124.
Tests (NEW): targeted OK, assets
952/952 (7.5s). Falsifier pending.

## 5g730. Slice 906 results (new tooling)

Slice 905 closed VERIFIED (falsifier
diff-falsifier-s905-max, 6/6 mutants
killed). Direct imm-arm micros
(slice-902 dispatch targets with
real values, superseding s902 seam
threading): 449200 imm2800h (==28h),
4492c4 7300h (==73h), 4492d2 7400h
(==74h sub), 4492e0 7500h (==75h),
4492ee 7600h (==76h), 4492fc 7700h
(==77h), 44930a 7800h (==78h),
449318 7900h (==79h); each mov
word[471848],imm -> jmp449168 ret0.
Modelled: sprite_imm449200_449200,
sprite_imm4492c4_4492c4,
sprite_imm4492d2_4492d2,
sprite_imm4492e0_4492e0,
sprite_imm4492ee_4492ee,
sprite_imm4492fc_4492fc,
sprite_imm44930a_44930a,
sprite_imm449318_449318. Tests
(NEW): targeted OK, assets 953/953.
Falsifier pending.

## 5g731. Slice 907 results (new tooling)

Slice 906 closed VERIFIED (falsifier
diff-falsifier-s906-max, 5/5 mutants
killed). Arm449394 body @449394
(v==101h; supersedes s902 seam):
[47183c]=4, tick->[471840], 44ae08
seam; BLOCK1 (word[461fc0]!=0 AND
stack==10h): byte&=f3h, [461fc0]=0,
[471848]=stack-lo, 44b760 disc;
BLOCK2 (word[461fc2]!=0 AND
stack==11h): byte&=dfh, [461fc2]=0,
[471848]=1100h, 44b760 disc; blocks
mutually exclusive; exit ret0.
Modelled: sprite_fn448e94_arm449394_449394.
Tests (NEW): targeted OK, assets
954/954 (7.6s). Falsifier pending.

## 5g732. Slice 908 results (new tooling)

Slice 907 closed VERIFIED (falsifier
diff-falsifier-s907-max, 6/6 mutants
killed). Arm44944f body @44944f
(v==102h; supersedes s902 seam):
[47183c]=5, word[471848]=stack-lo,
tick->[471840], 44ae08 seam disc,
44b760 seam disc, jmp44949b ret0.
Fn448e94 now FULLY sliced (head,
big-arm head, arm448f87, tail449019,
arm448f5b loop, arm44907a head,
arm449124, arm44918d, imm arms,
arm449394, arm44944f). Modelled:
sprite_fn448e94_arm44944f_44944f.
Tests (NEW): targeted OK, assets
955/955 (7.9s). Falsifier pending.

## 5g733. Slice 909 results (new tooling)

Slice 908 closed VERIFIED (falsifier
diff-falsifier-s908-max, 5/5 mutants
killed; ecx-imm doc typo fixed
doc-only + targeted rerun OK).
Fn4494b4 @4494b4: cmp eax,ffh
SIGNED jle -> arg unchanged; else
sar eax,8 (arith; reachable only
positive>ffh so sar==shr on-domain);
call [4732a4] seam; test ax WORD;
setne/and/setne chain -> ret 1 iff
seam low16!=0 (@4494b4-4494dc).
Modelled: sprite_fn4494b4_4494b4.
Tests (NEW): targeted OK, assets
956/956 (7.3s). Falsifier pending.

## 5g734. Slice 910 results (new tooling)

Slice 909 closed VERIFIED (falsifier
diff-falsifier-s909-max, 5/5 mutants
killed). Fn4494e0 @4494e0 (entry
after fn4494b4 ret + padding):
44ab90 seam result -> [471954];
obj -> [462008]; 44e1a0 seam dead;
xor eax RET0 always (@4494e0-
44950e). Modelled:
sprite_fn4494e0_4494e0. Tests
(NEW): targeted OK, assets 957/957
(7.9s). Falsifier VERIFIED
(diff-falsifier-s910-max); 910 CLOSED.

## 5g735. s910 checkpoint close (901-910)

Slices 901-910 all CLOSED VERIFIED
(falsifiers s901-max, s902-max,
s903-max, s904-max, s905-max,
s906-max, s907-max, s908-max,
s909-max, s910-max; 899-style delta
not needed this window). Fn448e94
COMPLETE (head, big-arm head, all
arms: 448f5b loop, 448f87, 44907a
head, 449124/44918d real imm arms,
direct imm micros, 449394, 44944f,
449491+tail449019 ret0 tails).
Then fn4494b4 (909) + fn4494e0
(910). Checkpoint: full five via
PARALLEL runner ALL OK, 18.5s wall.
New tooling default; commit every
10 slices. This checkpoint commits
901-910.

## 5g736. Slice 911 results (new tooling)

s910 checkpoint committed 1d702c5
(parallel full-five ALL OK 18.5s).
Fn449510 @449510: walk [471960]
list (edx=[eax+4] next, arg=
[[eax]] double-deref, call
44960c seam discarded eax=edx);
empty/final-next ret eax=0 ALWAYS
(@449510-44952d). Modelled:
sprite_fn449510_449510. Tests
(NEW): targeted OK, assets 958/958
(7.1s). Falsifier VERIFIED
(diff-falsifier-s911-max); 911 CLOSED.

## 5g737. Slice 912 results + splice recovery

Fn449530 HEAD @449530: [471740]==0
-> reporter(1,[471954]) 44abe0 seam
ret threaded via jmp449606; else
44e3b0 seam (edx=14h): ==0 ->
reporter(2710h,[471954]) ret
threaded; !=0 -> BODY @449585
(slice 913+, seam). Modelled:
sprite_fn449530_head_449530. Tests
(NEW): targeted OK, assets 959/959.
RECOVERY NOTE: a splice script
crash truncated tools/assets.py;
restored from HEAD 1d702c5 (through
910), re-spliced 911+912 from /tmp
blocks via ATOMIC temp+rename
(now standard splice method). Diff
vs HEAD clean +119. R1 pin-gap
(44e3b0 low16 mutant survived) fixed
with 0x10000 discriminator pin;
delta VERIFIED (s912d-max); 912 CLOSED.

## 5g738. Slice 913 results (new tooling)

Fn449530 BODY @449585: esi=[oid]
inner; [inner+10h]=oid, [inner]=obj;
44334c seam (font edx, [462008]
eax, ebx lo16) -> [inner+8]; ==0 ->
fail1 (44e5a4+44ad44 ret threaded);
440db8 seam (word[inner+4] arg) ->
[inner+0ch]; ==0 -> fail2 same tail;
success: [g740+0bah]=inner, RET0.
Modelled: sprite_fn449530_body_449585.
Tests (NEW): targeted OK, assets
960/960 (7.8s). Falsifier VERIFIED
(diff-falsifier-s913-max); 913 CLOSED.

## 5g739. Slice 914 results (new tooling)

Fn44960c @44960c: search [471960]
list (inner=[node], FULL cmp key
vs inner+0): FOUND -> teardown
seams 443540/4411c4/44e5a4 all
dead, xor RET0; NOTFOUND (empty/
exhausted) -> reporter271ah
44abe0 ret threaded (@44960c-
44966c). Modelled:
sprite_fn44960c_44960c. Tests
(NEW): targeted OK, assets 961/961
(7.3s). R1 pin-gaps (full-dword cmp
discriminator + first-match duplicate)
fixed test-only; delta VERIFIED
(s914d-max); 914 CLOSED.

## 5g740. Slice 915 results (new tooling)

Fn449670 @449670: walk [471960]
list calling 443540 ([inner+8]) +
4411c4 ([inner+0ch]) per node (both
discarded), final 44e670 seam ret
threaded (empty list too)
(@449670-4496a1). Modelled:
sprite_fn449670_449670. Tests
(NEW): targeted OK, assets 962/962
(7.3s). Falsifier VERIFIED
(diff-falsifier-s915-max); 915 CLOSED.

## 5g741. Slice 916 results (new tooling)

Fn4496a4 @4496a4: search [471960]
list (FULL dword cmp key vs inner+0,
first match): FOUND -> ret inner;
NOTFOUND (empty/exhausted) -> ret0
(@4496a4-4496c4). Modelled:
sprite_fn4496a4_4496a4. Tests
(NEW): targeted OK, assets 963/963
(8.0s). Falsifier VERIFIED
(diff-falsifier-s916-max); 916 CLOSED.

## 5g742. Slice 917 results (new tooling)

Fn4496c8 @4496c8: chain walk over
10-byte entries (head key byte==0
-> ret0; entry i>0 compared only
if key!=0): MATCH copies 10 bytes
to buffer [47196c]; buf+1!=0 ->
ret 47196ch; buf+1==0 -> fixup
buf+1 = buf+6 + byte[head+2],
ret 47196ch; scan exhausted -> ret0
(@4496c8-449742). Modelled:
sprite_fn4496c8_4496c8. Tests
(NEW): targeted OK, assets 964/964
(7.7s). Falsifier VERIFIED
(diff-falsifier-s917-max); 917 CLOSED.

## 5g743. Slice 918 results (new tooling)

Fn449744 @449744: [g740+0bah]==0
-> ret0; lookup1 (4496c8, real)
hit -> ret threaded; dl ranges
UNSIGNED: 61-7a lowercase ->
453d1e transform, 41-5a upper ->
452448 transform (via 44977d),
else fallback; transform&ff ->
lookup2 (4496c8) hit -> ret
threaded; miss -> fallback ret
chain+4 (@449744-4497b1).
Modelled: sprite_fn449744_449744.
Tests (NEW): targeted OK, assets
965/965 (7.3s). R1 pin-gap (dl=ffh
unsigned discriminator) fixed
test-only (+7ah inclusive); delta
VERIFIED (s918d-max); 918 CLOSED.

## 5g744. Slice 919 results (new tooling)

Fn4497b4 @4497b4: [g740+0bah]==0
-> ret0; else 449744 lookup(arb bl)
-> edi; 44add0 pack seam dead;
448614 seam (edx=edi+2) dead;
xor eax; al=byte[edi+1]; ret =
obj + buf1 (@4497b4-44980e).
Modelled: sprite_fn4497b4_4497b4.
Tests (NEW): targeted OK, assets
966/966 (7.0s). Falsifier VERIFIED
(diff-falsifier-s919-max); 919 CLOSED.

## 5g745. Slice 920 results (new tooling)

Fn449810 @449810: stack args
esi@esp+1ch edi@20h (5 pushes +
sub4); 44de08 seam setup dead;
ah=buf[471854] test je ret esi
threaded; LOOP bl=buf char,
call 4497b4 (real 919; esi=
result threaded), dl=next buf
byte test jne LOOP; exit ret
esi (@449810-44986b). Modelled:
sprite_fn449810_449810. Tests
(NEW): targeted OK, assets
967/967 (7.3s). Falsifier VERIFIED
(diff-falsifier-s920-max); 920 CLOSED.

## 5g746. s920 checkpoint close (911-920)

Slices 911-920 all CLOSED VERIFIED
(falsifiers s911-max, s912-max+delta
s912d-max, s913-max, s914-max+delta
s914d-max, s915-max, s916-max,
s917-max, s918-max+delta s918d-max,
s919-max, s920-max). Fn448e94
complete (s910); then fn4494b4,
fn4494e0, fn449510 walk, fn449530
head+body, fn44960c, fn449670,
fn4496a4, fn4496c8 lookup,
fn449744 layered lookup, fn4497b4,
fn449810 string walk. Checkpoint:
full five via PARALLEL runner ALL
OK, 17.8s wall. Splice-recovery
(atomic temp+rename) is standard
since 912. This checkpoint commits
911-920.

## 5g747. Slice 921 results (new tooling)

s920 checkpoint committed d8be2ae
(parallel full-five ALL OK 17.8s).
Fn44986c @44986c: register-arg walk
(ebx=buf, edx->esi threaded,
ecx walks): buf[0]==0/empty ->
ret eax_in threaded zero calls;
else per char call 4497b4 (real
919), dh=next-char test loop;
exit ret last result
(@44986c-44988d). Modelled:
sprite_fn44986c_44986c. Tests
(NEW): targeted OK, assets 968/968
(7.6s). Falsifier VERIFIED
(diff-falsifier-s921-max); 921 CLOSED.

## 5g748. Slice 922 results (new tooling)

Fn449890 @449890: instruction-
identical TWIN of fn449810
(slice 920; diff-verified modulo
addresses): stack-arg string walk
over 4497b4, esi threaded, empty
ret arg1 (@449890-4498eb).
Modelled: sprite_fn449890_449890.
Tests (NEW): targeted OK, assets
969/969 (7.5s). Falsifier VERIFIED
(diff-falsifier-s922-max); 922 CLOSED.

## 5g749. Slice 923 results (new tooling)

Fn4498ec @4498ec: [471740]==0 ->
reporter1 ret threaded; else search
[471960] (FULL cmp, first match):
FOUND -> [g740+0bah]=inner, RET0;
NOTFOUND -> 44de30 seam dead +
reporter271ah ret threaded
(@4498ec-449975). Modelled:
sprite_fn4498ec_4498ec. Tests
(NEW): targeted OK, assets 970/970
(7.2s). Falsifier VERIFIED
(diff-falsifier-s923-max); 923 CLOSED.

## 5g750. Slice 924 results (new tooling)

Fn449978 @449978: [471740]==0 ->
reporter ret; else ba=[g740+0bah]:
ba==0 -> xor-self RET0; else RET
[ba] threaded. Micro @4499b8:
and eax,ffh argprep, call 4496c8,
bool ret 1/0 (@449978-4499cc).
Modelled: sprite_fn449978_449978,
sprite_fn4499b8_4499b8. Tests
(NEW): targeted OK, assets 971/971
(7.5s). Falsifier VERIFIED
(diff-falsifier-s924-max); 924 CLOSED.

## 5g751. Slice 925 results (new tooling)

Fn4499d0: and-arg, 449744 lookup,
miss ret0 / hit ret sar16(entry+6).
Fn4499e8: lookup, miss ret0 / hit
ret zero-ext byte[entry+1].
Fn449a00: string walk sum of
hit entry byte1s via 449744 per
char (miss=0 contrib), ret sum
(@4499d0-449a33). Modelled:
sprite_fn4499d0_4499d0,
sprite_fn4499e8_4499e8,
sprite_fn449a00_449a00. Tests
(NEW): targeted OK, assets 972/972
(7.5s). Falsifier VERIFIED
(diff-falsifier-s925-max); 925 CLOSED.

## 5g752. Slice 926 results (new tooling)

Micro @449a40: 44e1a0 seam dead,
xor RET0. Fn449a54 @449a54:
teardown walk [471988] list:
per node 443d84 seam iff inner
d0!=0 (dead), 44e5a4 seam per
node; empty ret eax_in threaded,
else ret LAST 44e5a4 threaded
(@449a40-449a86). Modelled:
sprite_micro449a40_449a40,
sprite_fn449a54_449a54. Tests
(NEW): targeted OK, assets 973/973
(7.0s). Falsifier VERIFIED
(diff-falsifier-s926-max); 926 CLOSED.

## 5g753. Slice 927 results (new tooling)

Fn449a88 HEAD @449a88: 440590
seam buf; 3 interp comps (byte
diffs b18-b15/b19-b16/b1a-b17 x
[ecx+1ch] idiv [ecx+20h] TRUNC,
stores [esi]/[esi+1]/[esi+2]
bytes, esi+=3*b14 first); 440614
seam ret threaded (@449a88-
449b1d). Wrap logic = slice 928.
Modelled: sprite_fn449a88_head_449a88.
Tests (NEW): targeted OK, assets
974/974 (7.0s). Falsifier VERIFIED
(diff-falsifier-s927-max); 927 CLOSED.

## 5g754. Slice 928 results (new tooling)

Fn449a88 WRAP @449b1d: flag[0ch]==0
INC path (counter++ vs limit:
no-wrap ret440614 threaded; wrap
mode0 ret0/[0]=1, mode1 ret1/
[0]=0/[1c]=0, modeX ret mode/
[10]=0/[0]=1); flag!=0 DEC path
(no-wrap ret threaded; wrap
mode0 ret0/[0]=0, mode2 ret=limit/
[0]=1/[1c]=limit, modeX ret mode/
[10]=0/[0]=0) (@449b1d-449bc1).
Fn449a88 COMPLETE. Modelled:
sprite_fn449a88_wrap_449b1d. Tests
(NEW): targeted OK, assets 975/975
(7.1s). R1 defect (dec_mode2 ret=
limit via eax reload @449b9a, not
hardcoded 2) fixed model+pin+doc;
delta VERIFIED (s928d-max); 928 CLOSED.

## 5g755. Slice 929 results (new tooling)

Fn449bc4 FWD @449bc4-449ca9:
440590 seam buf; flag[0ch]!=0
forward copy-shift (3B records:
copy0 esp-local <- buf+3*b18,
loop copies buf+3*(b18+k) ->
buf+3*(b18+k+1) SIGNED jl bound
k<limit-1, final copy esp ->
buf+3*(limit+b18-1)); 440614
seam ret threaded. Flag==0
reverse = slice 930 seam.
Modelled: sprite_fn449bc4_fwd_449bc4.
Tests (NEW): targeted OK, assets
976/976 (7.0s). Falsifier VERIFIED
(diff-falsifier-s929-max); 929 CLOSED.

## 5g756. Slice 930 results (new tooling)

Fn449bc4 REV @449bdf (flag==0):
copy0 esp+4 <- buf+3*(limit+b18-1);
reverse loop (SIGNED cmp edx,1):
dst buf+3*(b18+edx) <- src
buf+3*(b18+edx-1) descending;
converge final esp+4 -> buf+3*b18;
440614 seam ret threaded
(@449bdf-449ca9). Modelled:
sprite_fn449bc4_rev_449bc4. Tests
(NEW): targeted OK, assets 977/977
(7.0s). Falsifier VERIFIED
(diff-falsifier-s930-max); 930 CLOSED.

## 5g757. Slice 931 results (new tooling)

Fn449bc4 WRAP @449ca9: flag==0
path A (counter[14h]++: no-wrap
ret NEW counter; wrap mode0
ret0/[0c]=1, mode1 ret1 (no [0c]
store), modeX ret mode/[10]=0/
[0c]=1, all [14h]=0); flag!=0
path B2 (no-wrap ret440614
threaded; wrap mode0 ret0/
[0c]=0, mode2 ret2 (no [0c]
store), modeX ret mode/[10]=0/
[0c]=0, all [14h]=0)
(@449ca9-449d2f). Fn449bc4
COMPLETE. Modelled:
sprite_fn449bc4_wrap_449ca9. Tests
(NEW): targeted OK, assets 978/978
(7.6s). Falsifier VERIFIED
(diff-falsifier-s931-max); 931 CLOSED.

## 5g758. Checkpoint close (921-931)

Slices 921-931 all CLOSED VERIFIED
(falsifiers s921-max..s931-max;
912/914/918/928 deltas in prior
windows). Fn449bc4 COMPLETE (fwd
929, rev 930, wrap 931). Checkpoint:
full five via PARALLEL runner ALL
OK, 18.5s wall. Window labelled
921-931 (931 closed before commit;
cadence every-10-verified kept in
spirit). This checkpoint commits
921-931.

## 5g759. Slice 932 results (new tooling)

Checkpoint committed f2968bb
(parallel full-five ALL OK 18.5s).
Fn449d30 @449d30: cell[0]!=0 ->
ret obj threaded; else 443c6c
seam (eax=[+4] edx=[+8]) store
[0]=result ret threaded.
Fn449d50 @449d50: cell[0]==0 ->
ret obj threaded; else 443d84
seam, [0]=0, ret seam threaded
(@449d30-449d69). Modelled:
sprite_fn449d30_449d30,
sprite_fn449d50_449d50. Tests
(NEW): targeted OK, assets 979/979
(7.6s). Falsifier VERIFIED
(diff-falsifier-s932-max); 932 CLOSED.

## 5g760. Slice 933 results (new tooling)

Fn449d6c @449d6c: find key in
[471988] list (inner cmp FULL):
empty -> ret key threaded;
FOUND -> [key]!=0 ? 443d84 seam
(*inner arg, dead) : skip; then
44e5a4 seam ret threaded;
EXHAUSTED -> ret LAST inner
threaded (@449d6c-449da2).
Modelled: sprite_fn449d6c_449d6c.
Tests (NEW): targeted OK, assets
980/980 (7.0s). Falsifier VERIFIED
(diff-falsifier-s933-max); 933 CLOSED.

## 5g761. Slice 934 results (new tooling)

Fn449da4 @449da4: 44fa50 seam
struct fill (cl byte, 3B copies
q1/q2); ebp==2 -> [0ch]=1
[1ch]=edx else both 0; 44e310
seam (callback 449a88) ax-WORD
gate: hit -> ret [[47198ch]],
miss -> ret0; ret 8
(@449da4-449e3e). Modelled:
sprite_fn449da4_449da4. Tests
(NEW): targeted OK, assets 981/981
(7.6s). R1 pin-gap (ebp low16
mutant survived; 0x10002 pin
added) fixed test-only; delta
VERIFIED (s934d-max); 934 CLOSED.

## 5g762. Slice 935 results (new tooling)

Fn449e44 @449e44 (sibling of
fn449da4): 44fa50 seam (dead
result here), stores esi/ecx/
bl-byte/0, sete flag (esi==2
FULL cmp) -> [0ch], callback
449bc4, 44e310 ax-WORD gate
hit -> ret [[47198ch]] else
ret0 (@449e44-449eb7).
Modelled: sprite_fn449e44_449e44.
Tests (NEW): targeted OK, assets
982/982 (7.2s). Falsifier VERIFIED
(diff-falsifier-s935-max); 935 CLOSED.

## 5g763. Slice 936 results (new tooling)

Micro @449eb8: 44e310 ax-WORD
gate hit -> ret [[47198ch]]
else ret0 (args eax=471980h
edx=eax ebx=edx). Fn449ee2
HEAD @449ee2: word[4620a0]==0
(WORD) -> 44ab90 seam store
[4719d4] + word=1; calloc
44dc6c seam: null -> reporter
2710 + xor ret0; else BODY
@449f3e seam (slice 937)
(@449eb8-449f3e). Modelled:
sprite_micro449eb8_449eb8,
sprite_fn449ee2_head_449ee2.
Tests (NEW): targeted OK, assets
983/983 (7.6s). Falsifier VERIFIED
(diff-falsifier-s936-max); 936 CLOSED.

## 5g764. Slice 937 results (new tooling)

Fn449ee2 TAIL @449f3e: [alloc+4]
=0xcaaf magic store; 449f60 seam
(real fn slice 938+): ==0 ->
44a6b8 seam free-call (dead),
ret ecx=0; !=0 -> ret threaded
(@449f3e-449f5e). Fn449ee2
COMPLETE. Modelled:
sprite_fn449ee2_tail_449f3e. Tests
(NEW): targeted OK, assets 984/984
(7.6s). R1 pin-gap (low16 zero-test
mutant survived; 0x10000 pin added)
fixed test-only; delta VERIFIED
(s937d-max); 937 CLOSED.

## 5g765. Slice 938 results (new tooling)

Fn449f60 HEAD @449f60: 44e02e
seam FULL gate (null ->
reporter2715 + xor ret0);
44e11a seam (null -> cleanup
44ec90 disc, ret eax_in
threaded); ws-skip {20,09,0a}
dispatch on ah: <23h (0ah
restart-seam dead-by-skip /
else mid), ==23h hash,
<3bh mid, ==3bh restart,
==5bh bracket, else mid
(@449f60-449ffa+targets).
Bodies 44a004/44a29d/44a325
= slices 939+. Modelled:
sprite_fn449f60_head_449f60.
Tests (NEW): targeted OK, assets
985/985 (7.0s). Falsifier VERIFIED
(diff-falsifier-s938-max); 938 CLOSED.

## 5g766. Slice 939 results (new tooling)

Fn449f60 HASH @44a004: token
copy max32 (lead non-ws run;
empty if first ws/NUL);
453cd7 seam gate (!=0 ->
@44a0cd next seam); word
[4620a4]==0 WORD gate else
restart; ws-skip2; ch 22h/< ->
quote scan to 22h/>/NUL,
store0 + recurse449f60 seam
(dead) -> restart; else
restart (@44a004-44a0c8).
Modelled: sprite_fn449f60_hash_44a004.
Tests (NEW): targeted OK, assets
986/986 (7.4s). R1 pin-gap ('>'
terminator mutant survived) fixed
test-only; delta VERIFIED
(s939d-max); 939 CLOSED.

## 5g767. Slice 940 results (new tooling)

Fn449f60 CHAIN @44a0cd: 453cd7
chain (45cf04/45cf08/45cf10):
any==0 -> wordgate, all!=0 ->
@44a210 next seam (941); word
[4620a4]!=0 WORD -> append
word=1 at ptr+2, restart; else
ws-skip + token scan (term at
first ws/NUL) (@44a0cd-44a172).
Modelled: sprite_fn449f60_chain_44a0cd.
Tests (NEW): targeted OK, assets
987/987 (8.0s). R1 pin-gap (0x0a
ws mutant survived) fixed test-only
(+0x0b non-ws); delta VERIFIED
(s940d-max); 940 CLOSED.

## 5g768. Slice 941 results (new tooling)

Fn449f60 POST @44a172: term0
store; 453cd7 recheck==0 ->
handlerA 44a4fc sete-word
append; !=0 -> handlerB
44a5b0 sete-word append +
453cd7(45cf10) recheck==0 ->
overwrite word (invert sete);
both: [4719d8]=new ptr,
restart (@44a172-44a20b).
Modelled: sprite_fn449f60_post_44a172.
Tests (NEW): targeted OK, assets
988/988 (7.5s). R1 pin-gaps (handlerB
WORD sete 0x10000 + B stores) fixed
test-only; delta VERIFIED
(s941d-max); 941 CLOSED.

## 5g769. Slice 942 results (new tooling)

Fn449f60 TAIL2 @44a210:
453cd7(45cf18)==0 -> cmp
[4719d8] vs [4620a4] FULL
mismatch restart / equal
sete word restart; !=0 ->
453cd7(45cf20)==0 -> ptr-=2
restart; !=0 -> 44ec90 disc
+ reporter4 xor ret0
(@44a210-44a298).
Modelled: sprite_fn449f60_tail2_44a210.
Tests (NEW): targeted OK, assets
989/989 (8.0s). Falsifier VERIFIED
(diff-falsifier-s942-max); 942 CLOSED.

## 5g770. Checkpoint 932-942 (parallel full-five)

Slices 932-942 verified & committed:
fn449d30/fn449d50 cells, fn449d6c,
fn449da4, fn449e44, micro449eb8 +
fn449ee2 head, fn449ee2 tail
(COMPLETE), fn449f60 head/hash/
chain/post/tail2 segments.
Suites (parallel, 19.0s): assets
989, engine 66, sdl 19, viewer 6,
blk0 17 (1097 total) OK.
fn449f60 bracket @44a29d + mid
@44a325 bodies pending (943+).

## 5g771. Slice 943 results (new tooling)

Fn449f60 BRACKET @44a29d: word
[4620a4]!=0 WORD -> restart;
copy loop from '[' max31 until
']' 5dh/NUL (dl==0 -> empty);
append ']' + NUL; call 44a658
ax-WORD gate (!=0 restart;
==0 -> 44ec90 disc + reporter
2710 xor ret0) (@44a29d-44a324).
Modelled: sprite_fn449f60_bracket_44a29d.
Tests (NEW): targeted OK, assets
990/990 (8.0s). Falsifier VERIFIED
(diff-falsifier-s943-max); 943 CLOSED.

## 5g772. Slice 944 results (new tooling)

Fn449f60 MID head @44a325: di
WORD [4620a4] gate; token copy
max32 stop ws/NUL/'='; scan2
ws/NUL; ws-skip; ':' flag;
'=' gate restart; value "\n"
escape loop (remaining-count
dec-before-body, collapse+
shift) + trailing-newline strip
(@44a325-44a448). Modelled:
sprite_fn449f60_mid_44a325.
Tests (NEW): targeted OK, assets
991/991 (7.9s). Falsifier VERIFIED
(diff-falsifier-s944-max); 944 CLOSED.

## 5g773. Slice 945 results (new tooling)

Fn449f60 MIDTAIL @44a44c: flag
WORD gate; colon block (strlen
scan ecx=len, ebp=1b2h-len,
44a728 seam FULL retry loop);
44a658 ax-WORD gate (restart /
44ec90 disc + reporter2710 xor
ret0) (@44a44c-44a4dc). Fn449f60
COMPLETE. Modelled:
sprite_fn449f60_midtail_44a44c.
Tests (NEW): targeted OK, assets
992/992 (8.2s). R1 defect (flag
gate WORD not dword) fixed
model+test; delta VERIFIED
(s945d-max); 945 CLOSED.

## 5g774. Slice 946 results (new tooling)

HandlerA @44a4fc: first-byte0
ret0; 453cd7(45cf28)==0 ret0;
453cd7(45cf30)==0 ret1; ctype
next-char bit20 gate clear ->
44a728 seam (FULL !=0 ret0 /
==0 recurse seam ret threaded);
set -> atoi4523db seam ret
(result!=0) (@44a4fc-44a588).
Modelled: sprite_handlera_44a4fc.
Tests (NEW): targeted OK, assets
993/993 (7.5s). Falsifier VERIFIED
(diff-falsifier-s946-max); 946 CLOSED.

## 5g775. Slice 947 results (new tooling)

Loop wrapper @44a58c: saves
regs, edi=eax esi=edx ebp=ebx;
loop call 44a728 seam (push 0/
ebp args) FULL test je retry;
nonzero ret threaded
(@44a58c-44a5ae). Modelled:
sprite_loop44a58c. Tests (NEW):
targeted OK, assets 994/994
(8.2s). Falsifier VERIFIED
(diff-falsifier-s947-max); 947 CLOSED.

## 5g776. Slice 948 results (new tooling)

HandlerB @44a5b0: frame bufs,
call 44a5e8 seam (discarded),
call 44a728 seam; test FULL
sete al ret (result==0)
(@44a5b0-44a5e7). Modelled:
sprite_handlerb_44a5b0. Tests
(NEW): targeted OK, assets
995/995 (7.5s). Falsifier VERIFIED
(diff-falsifier-s948-max); 948 CLOSED.

## 5g777. Slice 949 results (new tooling)

Sub-fn @44a5e8: zero out1/out2
first bytes; text[0]=='[' scan
for ']' (found -> temp space +
453c12 seam, restore, ret seam;
notfound/NUL -> plain); plain
copy text incl NUL to out1
(@44a5e8-44a656). Modelled:
sprite_sub44a5e8. Tests (NEW):
targeted OK, assets 996/996
(7.4s). Falsifier VERIFIED
(diff-falsifier-s949-max); 949 CLOSED.

## 5g778. Slice 950 results (new tooling)

Fn44a658 @44a658: walk [head]
list to tail cell; calloc(1,12)
seam FULL gate (null xor ret0);
link new node at tail.next or
head; strdup seam1 -> node+4;
ecx!=0 strdup seam2 -> node+8;
ret1 (@44a658-44a6b6).
Modelled: sprite_fn44a658.
Tests (NEW): targeted OK, assets
997/997 (8.0s). Falsifier VERIFIED
(diff-falsifier-s950-max); 950 CLOSED.

## 5g779. Slice 951 results (new tooling)

Fn44a6b8 @44a6b8: null obj ret;
magic [obj+4]==0xCAAF FULL gate
(mismatch ret obj kept); walk
node chain freeing s1/s2 strs
(44dc8c seams, skip nulls) +
node fill/free, head fill/free
(@44a6b8-44a727). Modelled:
sprite_fn44a6b8. Tests (NEW):
targeted OK, assets 998/998
(8.0s). Falsifier VERIFIED
(diff-falsifier-s951-max); 951 CLOSED.

## 5g780. Slice 952 results (new tooling)

Fn44a728 HEAD @44a728: stack-arg
memset gate (arg2/buf/size>1
signed); obj magic 0xCAAF FULL
gate -> reporter2711 exit ret
threaded; str-null flag (ecx)
+ 44de30 seam when nonempty;
obj retest -> reporter2712 /
next node loop (@44a728-44a7e6).
Modelled: sprite_fn44a728_head_44a728.
Tests (NEW): targeted OK, assets
999/999 (8.0s). Falsifier VERIFIED
(diff-falsifier-s952-max); 952 CLOSED.

## 5g781. Checkpoint 943-952 (parallel full-five)

Slices 943-952 verified & committed:
fn449f60 bracket/mid/midtail
(fn449f60 COMPLETE), handlerA,
loop44a58c, handlerB, sub44a5e8,
fn44a658, fn44a6b8, fn44a728 head.
Suites (parallel, 19.8s): assets
999, engine 66, sdl 19, viewer 6,
blk0 17 (1107 total) OK.
Owner direction (2026-12-30): at
slicing completion, checkpoint +
integration plan in TRIAGE here,
goal round cap set near current
round so it stops automatically;
integration phase only on owner
resume. Fn44a728 loop @44a7e6
pending (953+).

## 5g782. Slice 953 results (new tooling)

Fn44a728 LOOP @44a7e6: node walk;
cx!=0 pathA (453cd7 vs esi str,
match -> copy444b74 if buf/size
signed>1, found-word ret0);
cx==0 pathB (453cd7 vs frame str,
match sets cx=1 continue as A);
exhausted -> reporter code2
(cx!=0) / code1 (cx==0) ret
threaded (@44a7e6-44a885).
Fn44a728 COMPLETE. Modelled:
sprite_fn44a728_loop_44a7e6.
Tests (NEW): targeted OK, assets
1000/1000 (7.7s). Falsifier VERIFIED
(diff-falsifier-s953-max); 953 CLOSED.

## 5g783. Slice 954 results (new tooling)

Fn44a8aa HEAD @44a8aa: mode6
special (44a728 seam exit);
fmt 44a728 into frame buf
(!=0 fail -> 44ad44 seam ret);
ws-skip fmt buf; mode>7
unsigned -> 44aac3 ret0/mode
table @44a888 dispatch (data
targets) (@44a8aa-44a932).
Modelled: sprite_fn44a8aa_head_44a8aa.
Tests (NEW): targeted OK, assets
1001/1001 (8.1s). R1 pin-gap (mode6
FULL cmp discriminator 0x10006)
fixed test-only; delta VERIFIED
(s954d-max); 954 CLOSED.

## 5g784. Slice 955 results (new tooling)

Fn44a8aa ARM7 @44a936: 4448a4
seam disc; fmt[0]!=0 src=fmt /
==0 src=edi if edi!=0 else
45cf48 default; copy444b74 seam
term0; ret [esp+19ch]=0
(@44a936-44a983). Modelled:
sprite_fn44a8aa_arm7_44a936.
Tests (NEW): targeted OK, assets
1002/1002 (7.7s). Falsifier VERIFIED
(diff-falsifier-s955-max); 955 CLOSED.

## 5g785. Slice 956 results (new tooling)

Fn44a8aa ARM0 @44a986: fmt[0]==0
-> @44aa23 shared tail (word
[edi] store); else 44ee30 chain
(45cf28/4c/50 FULL gates) +
'0' cmp -> word0 else word1;
store word [esi]; ret0
(@44a986-44a9e7+tail). Modelled:
sprite_fn44a8aa_arm0_44a986.
Tests (NEW): targeted OK, assets
1003/1003 (8.1s). Falsifier VERIFIED
(diff-falsifier-s956-max); 956 CLOSED.

## 5g786. Slice 957 results (new tooling)

Fn44a8aa ARM1 @44a9ea: fmt[0]==0
-> movsx edx,word[edi]; else
atoi4523db seam edx=eax; store
word[esi]=dx; ret0
(@44a9ea-44aa10). Modelled:
sprite_fn44a8aa_arm1_44a9ea.
Tests (NEW): targeted OK, assets
1004/1004 (7.6s). Falsifier VERIFIED
(diff-falsifier-s957-max); 957 CLOSED.

## 5g787. Slice 958 results (new tooling)

Fn44a8aa ARM2 @44aa13: fmt[0]==0
-> xor eax + shared tail mov
ax,word[edi] (zero-extended);
else atoi4523db seam; store
word[esi]=ax; ret0
(@44aa13-44aa39). Modelled:
sprite_fn44a8aa_arm2_44aa13.
Tests (NEW): targeted OK, assets
1005/1005 (7.9s). Falsifier VERIFIED
(diff-falsifier-s958-max); 958 CLOSED.

## 5g788. Slice 959 results (new tooling)

Fn44a8aa ARM3 @44aa3c: fmt[0]==0
-> eax=dword[edi]; else call
453d2c seam; store dword[esi];
ret0 (@44aa3c-44aa5e).
Modelled: sprite_fn44a8aa_arm3_44aa3c.
Tests (NEW): targeted OK, assets
1006/1006 (7.6s). Falsifier VERIFIED
(diff-falsifier-s959-max); 959 CLOSED.

## 5g789. Slice 960 results (new tooling)

Fn44a8aa ARM4 @44aa61: twin of
arm3 (instruction-identical
modulo addresses, lead diff-
verified): fmt[0]==0 dword[edi]
else 453d2c seam; store
dword[esi]; ret0
(@44aa61-44aa83). Modelled:
sprite_fn44a8aa_arm4_44aa61.
Tests (NEW): targeted OK, assets
1007/1007 (7.4s). Falsifier VERIFIED
(diff-falsifier-s960-max); 960 CLOSED.

## 5g790. Slice 961 results (new tooling)

Fn44a8aa ARM5 @44aa86: fmt[0]==0
copy [edi]/[edi+4] pair; else
strtod453d99 seam fstp qword
frame pair; store pair
[esi]/[esi+4]; ret0
(@44aa86-44aad3). Fn44a8aa
COMPLETE. Modelled:
sprite_fn44a8aa_arm5_44aa86.
Tests (NEW): targeted OK, assets
1008/1008 (7.8s). Falsifier VERIFIED
(diff-falsifier-s961-max); 961 CLOSED.

## 5g791. Slice 962 results (new tooling)

Fn44a8aa WRAPPERS @44aad8:
modes 0-4 simple wrappers
(buf/0/ecx pushes, ecx=mode,
call 44a8a8 = push esi/edi
bytes + fn, ret4 threaded);
mode7 variant @44ab4c (arg2/
arg1/ecx pushes, ret8); no
mode5/6 wrappers
(@44aad8-44ab65). Modelled:
sprite_wrappers_44aad8. Tests
(NEW): targeted OK, assets
1009/1009 (7.7s). Falsifier VERIFIED
(diff-falsifier-s962-max); 962 CLOSED.

## 5g792. Checkpoint 953-962 (parallel full-five)

Slices 953-962 verified & committed:
fn44a728 loop (COMPLETE),
fn44a8aa head + arms 7/0/1/2/3/4/5
(COMPLETE), fn44a8aa wrappers.
Suites (parallel, 18.4s): assets
1009, engine 66, sdl 19, viewer 6,
blk0 17 (1117 total) OK.
Integration pause remains owner-
direction: draft plan in SEPARATE
file at slicing completion, audit
by owner before any integration.
Next fn @44ab68 pending (963+).

## 5g793. Slice 963 results (new tooling)

Micro @44ab68: push ecx/edx/eax
args; call 45b5aa seam FULL
test (nonzero xor ret0 / zero
call 453fe8 seam ret threaded)
(@44ab68-44ab80). Modelled:
sprite_micro44ab68. Tests (NEW):
targeted OK, assets 1010/1010
(7.7s). Falsifier VERIFIED
(diff-falsifier-s963-max); 963 CLOSED.

## 5g794. Slice 964 results (new tooling)

Fn44ab92 @44ab92: calloc(1,16)
seam FULL gate (null ret0);
walk +0ch chain from [4621ac]
(id starts 1, inc per node);
link node at tail/global+0ch,
store id/+4=edx_in/+8=eax_in,
ret id (@44ab92-44abdc).
Modelled: sprite_fn44ab92.
Tests (NEW): targeted OK, assets
1011/1011 (7.6s). Falsifier VERIFIED
(diff-falsifier-s964-max); 964 CLOSED.

## 5g795. Slice 965 results (new tooling)

Reporter44abe0 HEAD @44abe0:
stack args handle/code; handle
==0 -> copy default str
[4620fd] to frame buf, reload
code, jmp @44ad1a seam; handle
!=0 -> @44ac2e code reload
next seam (@44abe0-44ac2e).
Modelled: sprite_reporter44abe0_head_44abe0.
Tests (NEW): targeted OK, assets
1012/1012 (7.2s). Falsifier VERIFIED
(diff-falsifier-s965-max); 965 CLOSED.

## 5g796. Slice 966 results (new tooling)

Reporter WALK @44ac2e: globals
store; registry loop (id match
-> 44de30 seam disc); code>=2710
unsigned or id-match gate ->
sublist scan (first-val0-zero
skip node; match sets esi,
later matches overwrite);
@44aca1 esi==0 notfound seam /
!=0 buffer seam (@44ac2e-44aca7).
Modelled: sprite_reporter44abe0_walk_44ac2e.
Tests (NEW): targeted OK, assets
1013/1013 (7.6s). Falsifier VERIFIED
(diff-falsifier-s966-max); 966 CLOSED.

## 5g797. Slice 967 results (new tooling)

Reporter BUFFER @44acab: found
-> strlen + 44de08 seam, copy
frame to [4719e0]; notfound ->
copy msg2 [4620ef] to [4719e0];
converge eax=code ebp=global
reload @44ad1a epilogue ret;
head-default enters @44ad1a
(@44acab-44ad2c). Modelled:
sprite_reporter44abe0_buffer_44acab.
Tests (NEW): targeted OK, assets
1014/1014 (7.1s). Falsifier VERIFIED
(diff-falsifier-s967-max); 967 CLOSED.
Reporter44abe0 COMPLETE.

## 5g798. Slice 968 results (new tooling)

Reporter tail micros: clear
@44ad30 ([4620dc]=[4620e0]=0,
eax kept), getcode @44ad44
(eax=[4620dc]), getmsg
@44ad4a ([4620dc]==0 FULL ->
eax=4620e6 default else
4719e0 out buf) (@44ad30-44ad60).
Modelled: sprite_clear44ad30,
sprite_getcode44ad44,
sprite_getmsg44ad4a. Tests
(NEW): targeted OK, assets
1015/1015 (7.6s). Falsifier VERIFIED
(diff-falsifier-s968-max); 968 CLOSED.

## 5g799. Slice 969 results (new tooling)

Fn44ad64 @44ad64: key select
(eax!=0 else [4620e0] global
else 0); walk [4621a0]
registry +0ch chain (id match
-> eax=[node+4]; miss ->
45d09ch); store global back;
ret (@44ad64-44ada2).
Modelled: sprite_fn44ad64.
Tests (NEW): targeted OK, assets
1016/1016 (7.5s). Falsifier VERIFIED
(diff-falsifier-s969-max); 969 CLOSED.

## 5g800. Slice 970 results (new tooling)

Word micros: set @44ada4
(ax=[4620e4] old word kept
upper, [4620e4]=eax_in low16,
ret mixed); get @44adb8
(ax=[4620e4], upper kept)
(@44ada4-44adc0). Modelled:
sprite_setword44ada4,
sprite_getword44adb8. Tests
(NEW): targeted OK, assets
1017/1017 (7.6s). Falsifier VERIFIED
(diff-falsifier-s970-max); 970 CLOSED.

## 5g801. Slice 971 results (new tooling)

Fn44add2 @44add2: eax==0 ->
453ff7 seam disc (ecx=2fh
addrs); store word[esi]=edx_in
lo, word[esi+2]=ebx_in lo;
ret eax=esi (@44add2-44ae07).
Modelled: sprite_fn44add2.
Tests (NEW): targeted OK, assets
1018/1018 (7.1s). Falsifier VERIFIED
(diff-falsifier-s971-max); 971 CLOSED.

## 5g802. Slice 972 results (new tooling)

Fn44ae08 @44ae08: fixed 4-byte
copy dst=eax src=edx (ecx=4,
shr2 movsd x1, movsb x0);
ret eax=dst (@44ae08-44ae2d).
Modelled: sprite_fn44ae08.
Tests (NEW): targeted OK, assets
1019/1019 (7.6s). Falsifier VERIFIED
(diff-falsifier-s972-max); 972 CLOSED.

## 5g803. Checkpoint 963-972 (parallel full-five)

Slices 963-972 verified & committed:
micro44ab68, fn44ab92, reporter
44abe0 head/walk/buffer + tail
micros (COMPLETE), fn44ad64,
word set/get micros, fn44add2,
fn44ae08 memcpy4.
Suites (parallel, 18.2s): assets
1019, engine 66, sdl 19, viewer 6,
blk0 17 (1127 total) OK.
Integration pause remains owner-
direction: draft plan in SEPARATE
file at slicing completion, audit
by owner before any integration.
Next fn @44ae30 pending (973+).

## 5g804. Slice 973 results (new tooling)

Fn44ae30 @44ae30: null A/B ->
453ff7 seams disc (fallthrough,
no deref guard); word-pair cmp
[A]vs[B] + [A+2]vs[B+2] WORD
(equal -> eax=1 else 0)
(@44ae30-44ae8c). Modelled:
sprite_fn44ae30. Tests (NEW):
targeted OK, assets 1020/1020
(7.1s). Falsifier VERIFIED
(diff-falsifier-s973-max); 973 CLOSED.

## 5g805. Slice 974 results (new tooling)

Fn44ae90 @44ae90 rect union:
A.x/A.y signed16 max-edge
stores vs B.x/B.y; right/bottom
edges via sar16 dword halves
(B.x+B.w / B.y+B.h), A.x/A.y
clamped by word stores; ret A
(@44ae90-44aef9). Modelled:
sprite_fn44ae90. Tests (NEW):
targeted OK, assets 1021/1021
(7.1s). Falsifier VERIFIED
(diff-falsifier-s974-max); 974 CLOSED.

## 5g806. Slice 975 results (new tooling)

Fn44aefc @44aefc: A/B x/y
signed-boundary checks
(-32768/32767 extremes ->
453ff7 seams 61-64 disc);
dist2=(dx^2+dy^2)32 fild/
fsqrt/451dfa seam fistp ret
sqrt-lo (@44aefc-44afe3).
Modelled: sprite_fn44aefc.
Tests (NEW): targeted OK, assets
1022/1022 (7.6s). Falsifier VERIFIED
(diff-falsifier-s975-max); 975 CLOSED.

## 5g807. Slice 976 results (new tooling)

Fn44afe4 @44afe4: word[eax]+=
edx, word[eax+2]+=ebx (16-bit
stores; full32 adds mod 2^16);
ret eax kept (@44afe4-44affa).
Modelled: sprite_fn44afe4.
Tests (NEW): targeted OK, assets
1023/1023 (7.0s). Falsifier VERIFIED
(diff-falsifier-s976-max); 976 CLOSED.

## 5g808. Slice 977 results (new tooling)

Fn44affc @44affc overlap test:
null B/A 453ff7 seams disc;
A.x>=B.x signed WORD, A.x<
B.x+B.w, A.y>=B.y, A.y<
B.y+B.h (sar halves) else 0;
inside eax=1 (@44affc-44b082).
Modelled: sprite_fn44affc.
Tests (NEW): targeted OK, assets
1024/1024 (7.3s). Falsifier VERIFIED
(diff-falsifier-s977-max); 977 CLOSED.

## 5g809. Slice 978 results (new tooling)

Dist2 raw @44b084: dx=movsx
A.x-movsx B.x imul sq; dy=
sar A.y-sar B.y imul sq;
sum ret32 wrap (@44b084-
44b0a6). Modelled:
sprite_dist2_44b084. Tests
(NEW): targeted OK, assets
1025/1025 (7.6s). Falsifier VERIFIED
(diff-falsifier-s978-max); 978 CLOSED.

## 5g810. Slice 979 results (new tooling)

Rect setter @44b0b0 (after zero
pad @44b0a7-af): word[eax]=dx,
[eax+2]=bx, [eax+4]=cx,
[eax+6]=[esp+4] stack word;
ret4 eax kept (@44b0b0-44b0c3).
Modelled: sprite_rectset44b0b0.
Tests (NEW): targeted OK, assets
1026/1026 (7.5s). Falsifier VERIFIED
(diff-falsifier-s979-max); 979 CLOSED.

## 5g811. Slice 980 results (new tooling)

Fn44b0c8 @44b0c8: fixed 8-byte
copy dst=eax src=edx (twin of
44ae08, ecx imm 8 vs 4 diff-
verified); ret eax=dst
(@44b0c8-44b0ed). Modelled:
sprite_fn44b0c8. Tests (NEW):
targeted OK, assets 1027/1027
(7.1s). Falsifier VERIFIED
(diff-falsifier-s980-max); 980 CLOSED.

## 5g812. Slice 981 results (new tooling)

Fn44b0f0 @44b0f0 translate-add
twin of fn44afe4 (instruction-
identical diff-verified):
word[eax]+=edx, word[eax+2]+=
ebx 16-bit stores; ret eax kept
(@44b0f0-44b106). Modelled:
sprite_fn44b0f0. Tests (NEW):
targeted OK, assets 1028/1028
(7.5s). Falsifier VERIFIED
(diff-falsifier-s981-max); 981 CLOSED.

## 5g813. Slice 982 results (new tooling)

Fn44b108 @44b108 rect scale:
x+=edx y+=ebx w-=2*edx
h-=2*ebx word stores (full32
adds mod 2^16); ret eax kept
(@44b108-44b138). Modelled:
sprite_fn44b108. Tests (NEW):
targeted OK, assets 1029/1029
(7.6s). Falsifier VERIFIED
(diff-falsifier-s982-max); 982 CLOSED.

## 5g814. Checkpoint 973-982 (parallel full-five)

Slices 973-982 verified & committed:
fn44ae30, fn44ae90 rect union,
fn44aefc bounds+dist, fn44afe4
translate, fn44affc overlap,
dist2 raw, rect setter,
fn44b0c8 memcpy8, translate
twin, fn44b108 scale.
Suites (parallel, 18.5s): assets
1029, engine 66, sdl 19, viewer 6,
blk0 17 (1137 total) OK.
Integration pause remains owner-
direction: draft plan in SEPARATE
file at slicing completion, audit
by owner before any integration.
Next fn @44b13c pending (983+).

## 5g815. Slice 983 results (new tooling)

Fn44b13c @44b13c union-assign:
B.w/h both zero -> exit A
unchanged; A.w/h both zero ->
memcpy8 B->A exit; else union
minx/miny + selx/sely right/
bottom stores (@44b13c-44b1f1).
Modelled: sprite_fn44b13c.
Tests (NEW): targeted OK, assets
1030/1030 (7.6s). Falsifier VERIFIED
(diff-falsifier-s983-max); 983 CLOSED.

## 5g816. Slice 984 results (new tooling)

Fn44b1f8 @44b1f8 origin
containment: B.x>=A.x,
B.x<A.x+A.w, B.y>=A.y,
B.y<A.y+A.h signed16
(sar halves) else 0;
inside eax=1 (@44b1f8-
44b240). Modelled:
sprite_fn44b1f8. Tests
(NEW): targeted OK, assets
1031/1031 (7.6s). Falsifier VERIFIED
(diff-falsifier-s984-max); 984 CLOSED.

## 5g817. Slice 985 results (new tooling)

Fn44b244 @44b244 overlap-
inclusive: A.right-1>=B.x,
A.x<=B.right-1, A.bottom-1
>=B.y, A.y<=B.bottom-1
signed16 else 0; overlap
eax=1 setne ret
(@44b244-44b2a0). Modelled:
sprite_fn44b244. Tests
(NEW): targeted OK, assets
1032/1032 (7.5s). Falsifier VERIFIED
(diff-falsifier-s985-max); 985 CLOSED.

## 5g818. Slice 986 results (new tooling)

Is-empty micro @44b2a4:
word[eax+4]==0 -> eax=1;
word[eax+6]!=0 -> eax=0;
fallthrough eax=1 (w==0
or h==0 WORD) (@44b2a4-
44b2ba). Modelled:
sprite_isempty44b2a4. Tests
(NEW): targeted OK, assets
1033/1033 (7.6s). Falsifier VERIFIED
(diff-falsifier-s986-max); 986 CLOSED.

## 5g819. Slice 987 results (new tooling)

Fn44b2bc HEAD @44b2bc: zero-size
gates (A/B w/h WORD==0 -> fail
ret0); overlap-inclusive cmps
(dec -1 edges, sar/movsx) fail
ret0 / success memcpy seam
@44b330 (@44b2bc-44b330).
Modelled: sprite_fn44b2bc_head_44b2bc.
Tests (NEW): targeted OK, assets
1034/1034 (7.2s). Falsifier VERIFIED
(diff-falsifier-s987-max); 987 CLOSED.

## 5g820. Slice 988 results (new tooling)

Fn44b2bc TAIL @44b330: memcpy8
A->dest; intersection adjust
(left/right/top/bottom word
subs per signed cmps); eax=1
exit (@44b330-44b3e9).
Fn44b2bc COMPLETE. Modelled:
sprite_fn44b2bc_tail_44b330.
Tests (NEW): targeted OK, assets
1035/1035 (7.2s). Falsifier VERIFIED
(diff-falsifier-s988-max); 988 CLOSED.

## 5g821. Slice 989 results (new tooling)

Rect-equal @44b3ec: 4 WORD
cmps x/y/w/h (any differ ->
ret0; all equal eax=1)
(@44b3ec-44b41d). Modelled:
sprite_recteq44b3ec. Tests
(NEW): targeted OK, assets
1036/1036 (7.6s). Falsifier VERIFIED
(diff-falsifier-s989-max); 989 CLOSED.

## 5g822. Slice 990 results (new tooling)

Fn44b420 @44b420 full
containment: A.x>=B.x,
A.y>=B.y, A.right<=B.right,
A.bottom<=B.bottom
signed16 else 0; inside
eax=1 (@44b420-44b47f).
Modelled: sprite_fn44b420.
Tests (NEW): targeted OK, assets
1037/1037 (7.2s). Falsifier VERIFIED
(diff-falsifier-s990-max); 990 CLOSED.

## 5g823. Slice 991 results (new tooling)

Init stub @44b480: jmp loop
fill [472060] table x9 desc
(44ba8ch); 44fa50 fills x2
disc; 44ab90 load seam store
[472084] ret threaded
(@44b480-44b4d4). Modelled:
sprite_init44b480. Tests
(NEW): targeted OK, assets
1038/1038 (7.6s). Falsifier VERIFIED
(diff-falsifier-s991-max); 991 CLOSED.

## 5g824. Slice 992 results (new tooling)

Dispatch fn @44b4d8: ebx=24h
loop sub4 cmp -4: call
dword[ecx+472060h] seam
indirect (eax=1 edx=0) x9
desc offsets 20h..0; ret
last result (@44b4d8-44b506).
Modelled: sprite_fn44b4d8.
Tests (NEW): targeted OK, assets
1039/1039 (7.2s). Falsifier VERIFIED
(diff-falsifier-s992-max); 992 CLOSED.

## 5g825. Checkpoint 983-992 (parallel full-five)

Slices 983-992 verified & committed:
fn44b13c union-assign, fn44b1f8
containment, fn44b244 overlap,
isempty micro, fn44b2bc head+tail
(COMPLETE), recteq, fn44b420
contains, init stub, dispatch fn.
Suites (parallel, 18.4s): assets
1039, engine 66, sdl 19, viewer 6,
blk0 17 (1147 total) OK.
Integration pause remains owner-
direction: draft plan in SEPARATE
file at slicing completion, audit
by owner before any integration.
Next fn @44b508 pending (993+).

## 5g826. Slice 993 results (new tooling)

Fn44b508 @44b508 register:
signed jl 100h/jle 1ffh else
reporter code1 ret; scan
slots offsets 4..20h (off0
never checked) cmp 44ba8ch:
found byte[id+471960h]=counter,
slot=fnptr, indirect call
eax=edx=0: !=0 xor ret0;
==0 restore slot default,
flag 0, reporter code2 ret;
none free reporter code3 ret
(@44b508-44b5c3). Modelled:
sprite_fn44b508. Tests
(NEW): targeted OK, assets
1040/1040 (7.1s). Falsifier VERIFIED
(diff-falsifier-s993-max); 993 CLOSED.

## 5g827. Slice 994 results (new tooling)

Fn44b5c4 @44b5c4 unregister:
signed range gate else
reporter code1 ret; flag
byte[id+471960h]!=0 ->
indirect call slot flag*4
(eax=1 edx=0), slot=44ba8ch,
flag=0, xor ret0; flag==0
reporter code4 ret
(@44b5c4-44b633). Modelled:
sprite_fn44b5c4. Tests
(NEW): targeted OK, assets
1041/1041 (7.1s). Falsifier VERIFIED
(diff-falsifier-s994-max); 994 CLOSED.

## 5g828. Slice 995 results (new tooling)

Fn44b634 @44b634 reset loop:
ebx=4 loop call indirect
[ecx+472060h] (eax=1 edx=0)
disc + store 44ba8ch x8
offsets 4..20h; 44fa50
fills x2 disc; xor ret0
(@44b634-44b684). Modelled:
sprite_fn44b634. Tests
(NEW): targeted OK, assets
1042/1042 (7.6s). Falsifier VERIFIED
(diff-falsifier-s995-max); 995 CLOSED.

## 5g829. Slice 996 results (new tooling)

Fn44b688 @44b688: signed
range gate on edx else
reporter code1 ret; flag
byte[id+471960h]!=0 store
id-low byte ->[eax+471f60h]
xor ret0; ==0 reporter
code4 ret (@44b688-44b6cb).
Modelled: sprite_fn44b688.
Tests (NEW): targeted OK, assets
1043/1043 (7.2s). Falsifier VERIFIED
(diff-falsifier-s996-max); 996 CLOSED.

## 5g830. Slice 997 results (new tooling)

Fn44b6cc @44b6cc mode2 loop:
ebx=4 loop eax=2 call
indirect [ecx+472060h] x8
offsets 4..20h; ret last
result (@44b6cc-44b6ee).
Modelled: sprite_fn44b6cc.
Tests (NEW): targeted OK, assets
1044/1044 (7.7s). Falsifier VERIFIED
(diff-falsifier-s997-max); 997 CLOSED.

## 5g831. Slice 998 results (new tooling)

Fn44b6f0 @44b6f0 IAT guards:
call [4732c8h] FULL test
je exit ret0; call
[4732b0h] test je exit
ret0; call [47329ch]
ret last (@44b6f0-44b732).
Modelled: sprite_fn44b6f0.
Tests (NEW): targeted OK, assets
1045/1045 (7.6s). Falsifier VERIFIED
(diff-falsifier-s998-max); 998 CLOSED.

## 5g832. Slice 999 results (new tooling)

Fn44b734 @44b734 mode5:
scan offsets 0..20h all,
skip default 44ba8ch slots,
call indirect eax=5 disc
order; ret last called else
entry eax (@44b734-44b75f).
Modelled: sprite_fn44b734.
Tests (NEW): targeted OK, assets
1046/1046 (7.2s). Falsifier VERIFIED
(diff-falsifier-s999-max); 999 CLOSED.

## 5g833. Slice 1000 results (new tooling)

Fn44b760 HEAD @44b760: save
args; len resolve (override
stack arg else strlen seam);
signed >0ffh reporter code5
ret; pathB if edx_in==0 or
word[462220h]!=0 seam @875;
pathA buf build + indirect
eax=3 disc xor ret0
(@44b760-44b875). Modelled:
sprite_fn44b760_head. Tests
(NEW): targeted OK, assets
1047/1047 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1000-max); 1000 CLOSED.

## 5g834. Slice 1001 results (new tooling)

Fn44b760 PATHB @44b875:
need=len+5 signed cmp vs
[46221ch] remain: over ->
reporter code5 ret; else
remain-=need, ring stores
5 hdr bytes + len string
bytes (wrap >=471f60h ->
471b60h), xor ret0
(@44b875-44b95d). Fn44b760
COMPLETE. Modelled:
sprite_fn44b760_pathb.
Tests (NEW): targeted OK, assets
1048/1048 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1001-max); 1001 CLOSED.

## 5g835. Slice 1002 results (new tooling)

Fn44b960 @44b960 wrapper:
word[462220h]=1; stack arg
push; edi=0; call fn44b760
seam; word[462220h]=0;
ret4 eax kept
(@44b960-44b980). Modelled:
sprite_fn44b960. Tests
(NEW): targeted OK, assets
1049/1049 (7.1s). Falsifier VERIFIED
(diff-falsifier-s1002-max); 1002 CLOSED.

## 5g836. Checkpoint 993-1002 (parallel full-five)

Slices 993-1002 verified & committed:
fn44b508 register, fn44b5c4
unregister, fn44b634 reset,
fn44b688, fn44b6cc mode2,
fn44b6f0 IAT guards, fn44b734
mode5, fn44b760 head+pathB
(COMPLETE), fn44b960 wrapper.
Suites (parallel, 18.3s): assets
1049, engine 66, sdl 19, viewer 6,
blk0 17 (1157 total) OK.
Integration pause remains owner-
direction: draft plan in SEPARATE
file at slicing completion, audit
by owner before any integration.
Next fn @44b984 pending (1003+).

## 5g837. Slice 1003 results (new tooling)

Fn44b984 HEAD @44b984: mode2
loop x8 disc offsets 4..20h;
[462218h]==[462214h] xor
ret0; esi<5 UNSIGNED xor
ret0; else copy seam @44b9d7
(@44b984-44b9d7). Modelled:
sprite_fn44b984_head. Tests
(NEW): targeted OK, assets
1050/1050 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1003-max); 1003 CLOSED.

## 5g838. Slice 1004 results (new tooling)

Fn44b984 TAIL @44b9d7: copy
ring->dest loop1 x5, len=
byte[dest+4], remain+=len+5,
esi-=5; loop2 copy min(len,
esi); skip leftover eax
ring advance (wrap >=471f60h
->471b60h); eax=dest ret,
[462218h]=cursor
(@44b9d7-44ba5b). Fn44b984
COMPLETE. Modelled:
sprite_fn44b984_tail. Tests
(NEW): targeted OK, assets
1051/1051 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1004-max); 1004 CLOSED.

## 5g839. Slice 1005 results (new tooling)

Queue-nonempty micro
@44ba5c: eax=[462218h]
cmp [462214h] setne al,
xor ah,ah ret (upper16
preserved) (@44ba5c-
44ba6c). Modelled:
sprite_fn44ba5c. Tests
(NEW): targeted OK, assets
1052/1052. Falsifier VERIFIED
(diff-falsifier-s1005-max); 1005 CLOSED.

## 5g840. Slice 1006 results (new tooling)

Dispatcher @44ba8c: cmp eax,
6 UNSIGNED ja xor ret0;
jmp [eax*4+44ba70h] raw
table idx0..6 (9f,9f,a2,99,
b1,ab,9f): arms xor ret0 /
inc[472088h] / inc[47208ch]
xor ret0 / eax=45d1f0h /
eax=472088h (@44ba8c-
44bab6). Modelled:
sprite_fn44ba88. Tests
(NEW): targeted OK, assets
1053/1053 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1006-max); 1006 CLOSED.

## 5g841. Slice 1007 results (new tooling)

Fn44bab8 @44bab8 mode6 loop:
eax=6 calls x8 offsets
4..20h disc order; then
[462218h]=[462214h] sync;
ret last (@44bab8-44bae6).
Modelled: sprite_fn44bab8.
Tests (NEW): targeted OK, assets
1054/1054 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1007-max); 1007 CLOSED.

## 5g842. Slice 1008 results (new tooling)

Fn44bfe8 @44bfe8 (after data
tables @44bae7): obj
[4720a8h]==0 xor ret0;
fill28h disc; vmethod
[vtable+4ch] seam argflag
= (edx low16!=0 WORD test);
result signed <0 xor ret0;
byte[buf+6]&1 -> word
[47219ah]=flag ret1 else
ret result&ffff0000h
(@44bfe8-44c065). Modelled:
sprite_fn44bfe8. Tests
(NEW): targeted OK, assets
1055/1055 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1008-max); 1008 CLOSED.

## 5g843. Slice 1009 results (new tooling)

Fn44c068 HEAD @44c068:
push regs sub esp,400h;
[47212ch]==0 je exit ret
entry eax kept; else loop
seam @44c07f (@44c068-
44c07f). Modelled:
sprite_fn44c068_head.
Tests (NEW): targeted OK, assets
1056/1056 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1009-max); 1009 CLOSED.

## 5g844. Slice 1010 results (new tooling)

Fn44c068 LOOP iter @44c07f:
IAT+4540ac+IAT disc; ebx
test UNSIGNED jbe (==0):
obj[47212ch] call ax WORD
test: !=0 loop / ==0 exit
last IAT; ebx==2718h exit
IAT2 result; else cmp
esi(0) vs [472130h]: ==
44d990+43fa6b loop / !=
call[472130h] eax=3 loop
(@44c07f-44c118). Fn44c068
COMPLETE. Modelled:
sprite_fn44c068_loop.
Tests (NEW): targeted OK, assets
1057/1057 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1010-max + delta
diff-falsifier-s1010-d-max); 1010 CLOSED.

## 5g845. Slice 1011 results (new tooling)

Fn44c124 @44c124 destroy:
[obj+10h]!=0 IAT chain
[4731f4h]/[473204h]/
[4731f4h]/[4731f0h] disc;
[obj+14h]!=0 call 4543e4
disc; free 44dc8c seam
ret kept (@44c124-44c16f).
Modelled: sprite_fn44c124.
Tests (NEW): targeted OK, assets
1058/1058 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1011-max); 1011 CLOSED.

## 5g846. Slice 1012 results (new tooling)

Setter micro @44c170:
[472130h]=eax ret eax
kept (@44c170-44c175).
Modelled:
sprite_set47213044c170.
Tests (NEW): targeted OK, assets
1059/1059 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1012-max defect +
delta diff-falsifier-s1012-d-max);
1012 CLOSED.

## 5g847. Checkpoint 1003-1012 (parallel full-five)

Slices 1003-1012 verified & committed:
fn44b984 head+tail (COMPLETE),
queue micro, dispatcher44ba8c,
mode6 loop, fn44bfe8, fn44c068
head+loop (COMPLETE), fn44c124
destroy, setter44c170. Suites
(parallel, 18.3s): assets 1059,
engine 66, sdl 19, viewer 6,
blk0 17 (1167 total) OK.
Integration pause remains owner-
direction: draft plan in SEPARATE
file at slicing completion, audit
by owner before any integration.
Next fn @44c178 pending (1013+).

## 5g848. Slice 1013 results (new tooling)

Fn44c178 @44c178 destroy
twin of 1011 (field [obj]
only, no field14 leg):
[obj]!=0 IAT chain x4 disc;
free 44dc8c ret kept
(@44c178-44c1b1). Modelled:
sprite_fn44c178. Tests
(NEW): targeted OK, assets
1060/1060 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1013-max); 1013 CLOSED.

## 5g849. Slice 1014 results (new tooling)

Setter micro @44c1b4:
[47212ch]=eax ret eax
kept (@44c1b4-44c1b9).
Modelled:
sprite_set47212c44c1b4.
Tests (NEW): targeted OK, assets
1061/1061 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1014-max); 1014 CLOSED.

## 5g850. Slice 1015 results (new tooling)

Gate fn @44c1bc: [4720a8h]
&& [4720b0h] both !=0 else
xor ret0 (WORD test ax);
[4720b4h]!=0 -> eax=1 ret
else xor ret0
(@44c1bc-44c1ee). Modelled:
sprite_fn44c1bc. Tests
(NEW): targeted OK, assets
1062/1062 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1015-max); 1015 CLOSED.

## 5g851. Slice 1016 results (new tooling)

Word-getter micro @44c1f0:
mov ax,[4720b8h] WORD load
(upper16 entry eax kept)
ret (@44c1f0-44c1f6).
Modelled: sprite_getword44c1f0.
Tests (NEW): targeted OK, assets
1063/1063 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1016-max + delta
diff-falsifier-s1016-d-max); 1016 CLOSED.

## 5g852. Slice 1017 results (new tooling)

Fn44c1f8 HEAD @44c1f8: IAT
[473304h] signed <0 ->
reporter3 jmp @44c498 exit
ret kept; vmethod
[vtable+20h] cmp
8877001eh je tail seam /
8877042eh reporter code7
ret / else reporter3b ret
(@44c1f8-44c295). Modelled:
sprite_fn44c1f8_head.
Tests (NEW): targeted OK, assets
1064/1064 (7.1s). Falsifier VERIFIED
(diff-falsifier-s1017-max); 1017 CLOSED.

## 5g853. Slice 1018 results (new tooling)

Fn44c1f8 TAILHEAD @44c295:
[4720b8h]=1 dword; alloc
44dc20 seam store
[472170h]; ==0 release +
[4720ac]=0 + reporter3
(45d2e4h) ret; vmethod2
[vt+20h] signed <0 release
+[4720ac]=0+reporter3
(45d31ch) ret; else tail
seam @44c32c
(@44c295-44c32c). Modelled:
sprite_fn44c1f8_tailhead.
Tests (NEW): targeted OK, assets
1065/1065 (7.1s). Falsifier VERIFIED
(diff-falsifier-s1018-max + delta
diff-falsifier-s1018-d-max); 1018 CLOSED.

## 5g854. Slice 1019 results (new tooling)

Fn44c1f8 TAIL2 @44c32c:
session copy 50h bytes
[alloc+8]->[4720d8h],
field[+28h]=4 store;
vmethod[vt+30h] signed
<0 release+[4720ac]=0+
reporter3 (45d350h) ret;
else tail seam @44c3a5
(@44c32c-44c3a5). Modelled:
sprite_fn44c1f8_tail2.
Tests (NEW): targeted OK, assets
1066/1066 (7.1s). Falsifier VERIFIED
(diff-falsifier-s1019-max defect +
delta diff-falsifier-s1019-d-max);
1019 CLOSED.

## 5g855. Slice 1020 results (new tooling)

Fn44c1f8 TAIL3 @44c3a5:
vmethod[vt+3ch] signed
<0 release+[4720ac]=0+
reporter3 (45d374h) ret;
else tail seam @44c3f5
(@44c3a5-44c3f5). Modelled:
sprite_fn44c1f8_tail3.
Tests (NEW): targeted OK, assets
1067/1067 (7.5s). Falsifier VERIFIED
(diff-falsifier-s1020-max); 1020 CLOSED.

## 5g856. Slice 1021 results (new tooling)

Fn44c1f8 TAIL4 @44c3f5:
vmethod[vt+18h] signed
<0 double release disc,
[4720ach]=[4720a8h]=0,
reporter3 (45d388h) ret;
else tail seam @44c463
(@44c3f5-44c463). Modelled:
sprite_fn44c1f8_tail4.
Tests (NEW): targeted OK, assets
1068/1068 (7.9s). Falsifier VERIFIED
(diff-falsifier-s1021-max); 1021 CLOSED.

## 5g857. Slice 1022 results (new tooling)

Fn44c1f8 TAIL5 success
@44c463: [4720b0h]=local
dword; [4720b4h]=flag01
(byte[alloc+4]&2);
[472198h] WORD=flag
(byte[alloc+5]&20h);
xor eax ret0 (@44c463-
44c4a1). Fn44c1f8
COMPLETE. Modelled:
sprite_fn44c1f8_tail5.
Tests (NEW): targeted OK, assets
1069/1069 (7.9s). Falsifier VERIFIED
(diff-falsifier-s1022-max); 1022 CLOSED.

## 5g858. Checkpoint 1013-1022 (parallel full-five)

Slices 1013-1022 verified & committed:
fn44c178 destroy twin, setter44c1b4,
gate44c1bc, getword micro,
fn44c1f8 head+tailhead+tail2-5
(COMPLETE). Suites (parallel,
19.8s): assets 1069, engine 66,
sdl 19, viewer 6, blk0 17 (1177
total) OK. Integration pause
remains owner-direction: draft
plan in SEPARATE file at slicing
completion, audit by owner before
any integration. Next fn @44c4a4
pending (1023+).

## 5g859. Slice 1023 results (new tooling)

Fn44c4a4 @44c4a4 wait loop:
locals [[arg]+14h]+[472134h];
loop IAT[473218h] FULL
test !=0 exit / call
44c4ec test ==0 loop;
exit IAT[4731d0h] disc
xor ret4 (@44c4a4-
44c4e7). Modelled:
sprite_fn44c4a4. Tests
(NEW): targeted OK, assets
1070/1070 (8.3s). Falsifier VERIFIED
(diff-falsifier-s1023-max); 1023 CLOSED.

## 5g860. Slice 1024 results (new tooling)

Fn44c4ec HEAD @44c4ec:
prologue sub 110h; parser
44c6bc seam (buf 472265h
size 400h); result cmp
2/6/1 je exit seam @44c6aa
else dispatch seam
(@44c4ec-44c548). Modelled:
sprite_fn44c4ec_head.
Tests (NEW): targeted OK, assets
1071/1071 (8.3s). Falsifier VERIFIED
(diff-falsifier-s1024-max); 1024 CLOSED.

## 5g861. Slice 1025 results (new tooling)

Fn44c4ec DISPATCH @44c548:
[esp+108h]!=0 pathB seam;
type[ebp] UNSIGNED tree
(<5: ==3 code2 / else A;
==5 code3; <31h A; ==31h
code1; ==104h code9; else
A buf byte 0Ah); packet
stores + common seam
(@44c548-44c644). Modelled:
sprite_fn44c4ec_dispatch.
Tests (NEW): targeted OK, assets
1072/1072 (8.1s). Falsifier VERIFIED
(diff-falsifier-s1025-max); 1025 CLOSED.

## 5g862. Slice 1026 results (new tooling)

Fn44c4ec COMMON TAIL
@44c644: IAT+45418c+IAT
disc; ebx==0: parse==4
restart seam / else xor
ret0; ebx!=0: [472130h]
gate cb eax=3 / absent
44d990+43fa6b disc; call
44ad44 ret kept (skip xor)
(@44c644-44c6b8). Fn44c4ec
COMPLETE. Modelled:
sprite_fn44c4ec_tail.
Tests (NEW): targeted OK, assets
1073/1073 (8.1s). Falsifier VERIFIED
(diff-falsifier-s1026-max); 1026 CLOSED.

## 5g863. Slice 1027 results (new tooling)

Parser HEAD @44c6bc: gate
[4720a8h]/[4720b0h] WORD
test ax fail eax=2 ret;
vmethod[vt+64h] seam,
[ebx]=out0 store; result
SIGNED <0 or out0<4
UNSIGNED -> err seam
@44c74b; ok [esi]=out2,
[46228ch]+=out0, eax=4 ret
(@44c6bc-44c74b). Modelled:
sprite_fn44c6bc_head.
Tests (NEW): targeted OK, assets
1074/1074 (8.5s). Falsifier VERIFIED
(diff-falsifier-s1027-max); 1027 CLOSED.

## 5g864. Slice 1028 results (new tooling)

Parser ERR tail @44c74b:
result==8877001eh eax=2 /
==887700beh eax=6 / else
eax=1 shared ret
(@44c74b-44c77e). Parser
COMPLETE. Modelled:
sprite_fn44c6bc_err.
Tests (NEW): targeted OK, assets
1075/1075 (8.2s). Falsifier VERIFIED
(diff-falsifier-s1028-max); 1028 CLOSED.

## 5g865. Slice 1029 results (new tooling)

Tail-jump micro @44c780:
[4720a8h]!=0 jne 44c068
tail seam; else ret entry
eax kept (@44c780-44c78d).
Modelled: sprite_fn44c780.
Tests (NEW): targeted OK, assets
1076/1076 (8.1s). Falsifier VERIFIED
(diff-falsifier-s1029-max); 1029 CLOSED.

## 5g866. Slice 1030 results (new tooling)

Fn44c790 HEAD @44c790:
ebx flag=(cx WORD!=0);
gate a8/b0 fail xor ret0
@44c8c5; call 44bfe8 disc;
word[47219ah]!=0 or bh,2
-> pathA vmethod[vt+c4h]
seam else pathB [vt+68h]
seam (@44c790-44c82e).
Modelled: sprite_fn44c790_head.
Tests (NEW): targeted OK, assets
1077/1077 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1030-max); 1030 CLOSED.

## 5g867. Slice 1031 results (new tooling)

Fn44c790 TAIL @44c82e:
stats stores (sel by cx
WORD, [462288h]+=sel+ebx,
[462290h]++); vresult
UNSIGNED tree: reporter2
(45d3ach) iff in set
{80004001,80070057,
88770078,96,e6,010eh,
0168h} else xor ret0
(@44c82e-44c8cd). Fn44c790
COMPLETE. Modelled:
sprite_fn44c790_tail.
Tests (NEW): targeted OK, assets
1078/1078 (7.9s). Falsifier VERIFIED
(diff-falsifier-s1031-max); 1031 CLOSED.

## 5g868. Slice 1032 results (new tooling)

Wrapper @44c8d0: ecx&=ffffh;
call 44c790 seam; FULL test
==0 ret0; [472130h]==0 ->
44d990 disc + xor + jmp
43fa6b tail seam; else
eax=1 call [472130h] disc
ret cb result (@44c8d0-
44c8fb). Modelled:
sprite_fn44c8d0. Tests
(NEW): targeted OK, assets
1079/1079 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1032-max); 1032 CLOSED.

## 5g869. Checkpoint 1023-1032 (parallel full-five)

Slices 1023-1032 verified & committed:
wait loop44c4a4, fn44c4ec
head+dispatch+tail (COMPLETE),
parser44c6bc head+err
(COMPLETE), micro44c780,
fn44c790 head+tail (COMPLETE),
wrapper44c8d0. Suites (parallel,
20.6s): assets 1079, engine 66,
sdl 19, viewer 6, blk0 17 (1187
total) OK. Integration pause
remains owner-direction: draft
plan in SEPARATE file at slicing
completion, audit by owner before
any integration. Next fn @44c900
pending (1033+).

## 5g870. Slice 1033 results (new tooling)

Wrapper2 @44c900: ecx=
ebx low16 (xor ecx +
mov cx,bx); ebx=edx
edx=eax eax=0 call
44c790 seam; FULL test
==0 pop ret0; else eax=1
call 44bf70 seam ret
(@44c900-44c920). Modelled:
sprite_fn44c900. Tests
(NEW): targeted OK, assets
1080/1080 (7.9s). Falsifier VERIFIED
(diff-falsifier-s1033-max); 1033 CLOSED.

## 5g871. Slice 1034 results (new tooling)

Getter @44c924: gate
[4720a8h]/[4720b0h] both
!=0 else xor ret0; else
eax=[4720b0h] ret kept
(@44c924-44c94c). Modelled:
sprite_fn44c924. Tests
(NEW): targeted OK, assets
1081/1081 (8.2s). Falsifier VERIFIED
(diff-falsifier-s1034-max); 1034 CLOSED.

## 5g872. Slice 1035 results (new tooling)

Fn44c950 HEAD @44c950:
getter44c924 seam +
vmethod[vt+54h] cmp
8877001eh jne xor ret0;
IAT[4731ech]x42+[4731f8h]
seam FULL test ==0 xor
ret0; getter2+vmethod54b
SIGNED <0 IATdisc xor
ret0 else tail seam
(@44c950-44c9f0). Modelled:
sprite_fn44c950_head.
Tests (NEW): targeted OK, assets
1082/1082 (7.9s). Falsifier VERIFIED
(diff-falsifier-s1035-max + delta
diff-falsifier-s1035-d-max); 1035 CLOSED.

## 5g873. Slice 1036 results (new tooling)

Fn44c950 TAIL @44c9f0:
memcpy 444b74 disc + IAT
chain on esi disc;
eax=edi ret entry kept
(@44c9f0-44ca24). Fn44c950
COMPLETE. Modelled:
sprite_fn44c950_tail.
Tests (NEW): targeted OK, assets
1083/1083 (8.6s). Falsifier VERIFIED
(diff-falsifier-s1036-max); 1036 CLOSED.

## 5g874. Slice 1037 results (new tooling)

Callback stub @44ca28:
edx=[ebx+8]; call
dword[esp+4] stack fnptr
seam disc; eax=1 ret4
(@44ca28-44ca34). Modelled:
sprite_fn44ca28. Tests
(NEW): targeted OK, assets
1084/1084 (8.6s). Falsifier VERIFIED
(diff-falsifier-s1037-max); 1037 CLOSED.

## 5g875. Slice 1038 results (new tooling)

Register wrapper @44ca38:
edx=eax; [4720a8h]==0 ->
ret entry eax kept; else
vmethod[vt+30h] (args
0,entry,44ca28h,0,obj)
ret result (@44ca38-
44ca5c). Modelled:
sprite_fn44ca38. Tests
(NEW): targeted OK, assets
1085/1085 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1038-max); 1038 CLOSED.

## 5g876. Slice 1039 results (new tooling)

Fn @44ca60: [4720a8h]==0 ret
entry; call 44d25c seam
test ax WORD ==0 ret
result&ffff0000h; else
byte[4720dch]|=1,
[4720d8h]=50h, vmethod
[vt+7ch] ret (@44ca60-
44caaa). Modelled:
sprite_fn44ca60. Tests
(NEW): targeted OK, assets
1086/1086 (8.6s). Falsifier VERIFIED
(diff-falsifier-s1039-max); 1039 CLOSED.

## 5g877. Slice 1040 results (new tooling)

Fn @44caba: size50h local;
obj==0 out=0 xor ret0;
vmethod[vt+58h] SIGNED <0
reporter1 (45d3bch) ret;
dec eax cmp3 UNSIGNED ja
xor ret0; jmp table
@44caa8 (1c,22,28,2e):
out=local[idx] xor ret0
(@44caba-44cb3c). Modelled:
sprite_fn44caba. Tests
(NEW): targeted OK, assets
1087/1087 (8.5s). Falsifier VERIFIED
(diff-falsifier-s1040-max defect +
delta diff-falsifier-s1040-d-max);
1040 CLOSED.

## 5g878. Slice 1041 results (new tooling)

Fn @44cc04 (after data
tables @44cb40): vmethod
[vt+98h] SIGNED >=0 xor
ret0; ==88770005h
reporter1 (45d420h) ret;
==887700fah reporter1
(45d458h) ret; else xor
ret0 (@44cc04-44cc64).
Modelled: sprite_fn44cc04.
Tests (NEW): targeted OK, assets
1088/1088 (8.5s). Falsifier VERIFIED
(diff-falsifier-s1041-max defect +
delta diff-falsifier-s1041-d-max);
1041 CLOSED.

## 5g879. Slice 1042 results (new tooling)

Lookup wrapper @44cc68:
push edx; edx=eax low byte
key; eax=472158h call
44e7e4 seam; eax=
[[eax]+10h] arg; call
44cc04 seam; pop ret
(@44cc68-44cc82). Modelled:
sprite_fn44cc68. Tests
(NEW): targeted OK, assets
1089/1089 (9.0s). Falsifier VERIFIED
(diff-falsifier-s1042-max); 1042 CLOSED.

## 5g880. Checkpoint 1033-1042 (parallel full-five)

Slices 1033-1042 verified & committed:
wrapper44c900, getter44c924,
fn44c950 head+tail (COMPLETE),
stub44ca28, fn44ca38, fn44ca60,
fn44caba, fn44cc04, fn44cc68.
Suites (parallel, 20.1s): assets
1089, engine 66, sdl 19, viewer 6,
blk0 17 (1197 total) OK.
Integration pause remains owner-
direction: draft plan in SEPARATE
file at slicing completion, audit
by owner before any integration.
Next fn @44cc84 pending (1043+).

## 5g881. Slice 1043 results (new tooling)

Fn44cc84 HEAD @44cc84:
saves/key byte lookup
44e7e4 seam; repz cmpsb
vs 44bb90h equal -> tail
seam @44cda3; vs 44bb70h
equal -> body seam
@44cce4; else cmp3 seam
@44cd4c (@44cc84-44cce4).
Modelled: sprite_fn44cc84_head.
Tests (NEW): targeted OK, assets
1090/1090 (8.8s). Falsifier VERIFIED
(diff-falsifier-s1043-max); 1043 CLOSED.

## 5g882. Slice 1044 results (new tooling)

Fn44cc84 BODY @44cce4:
[esp+54h]=ebp entry ecx
FULL test ==0 default
45d498h; block0 copy16
44bc70h fields 10h/44bb70h;
block24 copy16 44bcd0h,
IAT[473224h] seam inc ->
field10, slot54 -> field14,
ebx=2; jmp tail seam
(@44cce4-44cda3). Modelled:
sprite_fn44cc84_body.
Tests (NEW): targeted OK, assets
1091/1091 (8.8s). Falsifier VERIFIED
(diff-falsifier-s1044-max); 1044 CLOSED.

## 5g883. Slice 1045 results (new tooling)

Fn44cc84 CMP3 @44cd4c:
cmpsb vs 44bb60h equal ->
block0 copy fields
10h/44bb60h ebx=1 tail;
differ -> block0 fields
10h/strptr ebx=0 tail
(@44cd4c-44cda3). Modelled:
sprite_fn44cc84_cmp3.
Tests (NEW): targeted OK, assets
1092/1092 (8.6s). Falsifier VERIFIED
(diff-falsifier-s1045-max); 1045 CLOSED.

## 5g884. Slice 1046 results (new tooling)

Fn44cc84 TAILHEAD @44cda3:
vmethod[vt+38h] cmp
8877001eh jne reporter1
(45d4a4h) epilogue ret;
IAT pair seam; vmethod38
#2 SIGNED >=0 success
seam @44ce82 else errtree
seam @44ce11 (@44cda3-
44ce82). Modelled:
sprite_fn44cc84_tailhead.
Tests (NEW): targeted OK, assets
1093/1093 (8.6s). Falsifier VERIFIED
(diff-falsifier-s1046-max); 1046 CLOSED.

## 5g885. Slice 1047 results (new tooling)

Fn44cc84 TAIL @44ce11:
v38b==8877001eh reporter1
(45d4dch) ret4 / ==78h
reporter1 (45d514h) /
==80070057h reporter1
(45d554h) / else success
stores [saved_edx]=esi,
[saved_ebx]=local48 xor
ret0 (@44ce11-44ce9a).
Fn44cc84 COMPLETE.
Modelled: sprite_fn44cc84_tailend.
Tests (NEW): targeted OK, assets
1094/1094. Falsifier VERIFIED
(diff-falsifier-s1047-max); 1047 CLOSED.

## 5g886. Slice 1048 results (new tooling)

Fn44cea0 HEAD @44cea0:
arg3 byte&1 test jne xor
ret0; calloc 44dc6c seam
(1,0dah) FULL test ==0
reporter(2710h,handle)
disc eax=1 ret10; else
alloc seam @44ceeb
(@44cea0-44ceeb). Modelled:
sprite_fn44cea0_head.
Tests (NEW): targeted OK, assets
1095/1095 (8.7s). Falsifier VERIFIED
(diff-falsifier-s1048-max + delta
diff-falsifier-s1048-d-max); 1048 CLOSED.

## 5g887. Slice 1049 results (new tooling)

Fn44cea0 BODY @44ceeb:
IAT 31ec/31f8 block seam;
copy16 [arg1+8]; alloc[0]
=block ptr; strlen
[arg1+30h] seam copy ->
alloc+4; call 44e2d8 disc;
eax=1 ret10 (@44ceeb-
44cf42). Fn44cea0
COMPLETE. Modelled:
sprite_fn44cea0_body.
Tests (NEW): targeted OK, assets
1096/1096 (9.1s). Falsifier VERIFIED
(diff-falsifier-s1049-max); 1049 CLOSED.

## 5g888. Slice 1050 results (new tooling)

Fn44cf48 HEAD @44cf48:
44e70c seam test ax WORD
==0 register 44c178 disc;
44fa50 fill disc; desc
build seam; vmethod
[vt+34h] SIGNED >=0 tail
seam; ==80004005h
reporter1 (45d594h) ret;
else cmp tree seam
(@44cf48-44d004). Modelled:
sprite_fn44cf48_head.
Tests (NEW): targeted OK, assets
1097/1097 (9.5s). Falsifier VERIFIED
(diff-falsifier-s1050-max + delta
diff-falsifier-s1050-d-max); 1050 CLOSED.

## 5g889. Slice 1051 results (new tooling)

Fn44cf48 TAIL @44d004:
SIGNED >=0 success store
[ebp]=472184h xor ret0;
==8877015eh reporter1
(45d5fch); ==887700aah
reporter1 (45d630h);
else reporter1 (45d654h)
all ret kept (@44d004-
44d084). Fn44cf48
COMPLETE. Modelled:
sprite_fn44cf48_tail.
Tests (NEW): targeted OK, assets
1098/1098 (10.5s). Falsifier VERIFIED
(diff-falsifier-s1051-max); 1051 CLOSED.

## 5g890. Slice 1052 results (new tooling)

Wrapper @44d088: push
ecx/edx; eax=[4720a8h]
push; edx=[eax] call
[edx+10h] seam (no null
gate); pops ret result
(@44d088-44d097). Modelled:
sprite_fn44d088. Tests
(NEW): targeted OK, assets
1099/1099 (8.6s). Falsifier VERIFIED
(diff-falsifier-s1052-max); 1052 CLOSED.

## 5g891. Checkpoint 1043-1052 (parallel full-five)

Slices 1043-1052 verified & committed:
fn44cc84 head+body+cmp3+tailhead+
tailend (COMPLETE), fn44c790
COMPLETE already, fn44cc04,
fn44cc68, wrapper44d088.
Suites (parallel, 24.9s): assets
1099, engine 66, sdl 19, viewer 6,
blk0 17 (1207 total) OK.
Integration pause remains owner-
direction: draft plan in SEPARATE
file at slicing completion, audit
by owner before any integration.
Next fn @44d098 pending (1053+).

## 5g892. Slice 1053 results (new tooling)

Fn44d098 HEAD @44d098:
obj==0 reporter1 jmp
epilogue @44d250; session
fill44fa50 disc + stores
2040h/50h/4/47219ch; IAT
seam pair; vmethod[vt+60h]
SIGNED >=0 tail seam else
tree seam (@44d098-
44d159). Modelled:
sprite_fn44d098_head.
Tests (NEW): targeted OK, assets
1100/1100 (9.2s). Falsifier VERIFIED
(diff-falsifier-s1053-max); 1053 CLOSED.

## 5g893. Slice 1054 results (new tooling)

Fn44d098 TAIL @44d159:
SIGNED >=0: ==15eh retry
seam @44d13a else
[4720b4h]=1 xor ret0;
UNSIGNED tree: repC set
{aa,118,140,78,80070057}
/05/f0/15e-retry/def
reporters ret kept
(@44d159-44d258). Fn44d098
COMPLETE. Modelled:
sprite_fn44d098_tail.
Tests (NEW): targeted OK, assets
1101/1101 (8.7s). Falsifier VERIFIED
(diff-falsifier-s1054-max); 1054 CLOSED.

## 5g894. Slice 1055 results (new tooling)

Gate @44d25c: [4720a8h] &&
[4720b0h] both !=0 ->
eax=1 ret else xor ret0
(@44d25c-44d276). Modelled:
sprite_fn44d25c. Tests
(NEW): targeted OK, assets
1102/1102 (8.3s). Falsifier VERIFIED
(diff-falsifier-s1055-max); 1055 CLOSED.

## 5g895. Slice 1056 results (new tooling)

Fn44d278 HEAD @44d278:
edi=100h iff dx WORD!=0;
ecx FULL!=0 fill+454472
stores local8/localc;
vmethod[vt+18h] seam +
4543e4 disc; edx SIGNED
>=0 tail seam else tree
seam (@44d278-44d2ef).
Modelled: sprite_fn44d278_head.
Tests (NEW): targeted OK, assets
1103/1103 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1056-max); 1056 CLOSED.

## 5g896. Slice 1057 results (new tooling)

Fn44d278 TAIL @44d2ef:
SIGNED >=0 success stores
[4720b0h]=local10,
[4720b4h]=entry-edx WORD
(xor/mov ax,si), xor ret0;
<0: ==28h rep1
(45d738h) epilogue / ==3ch
rep1 (45d758h) / ==aah
rep1 (45d77ch) / else
repdef (45d79ch) all ret
kept (@44d2ef-44d393).
Fn44d278 COMPLETE. Modelled:
sprite_fn44d278_tail.
Tests (NEW): targeted OK, assets
1104/1104 (9.3s). Falsifier VERIFIED
(diff-falsifier-s1057-max defects +
delta diff-falsifier-s1057-d-max);
1057 CLOSED.

## 5g897. Slice 1058 results (new tooling)

Wrapper @44d39c: push edx;
edx=1; call 44d278 seam
(entry regs pass-through);
pop edx ret result
(@44d39c-44d3a8). Modelled:
sprite_fn44d39c. Tests
(NEW): targeted OK, assets
1105/1105 (10.9s). Falsifier VERIFIED
(diff-falsifier-s1058-max); 1058 CLOSED.

## 5g898. Slice 1059 results (new tooling)

Fn44d3ac HEAD @44d3ac:
obj==0 reporter1 jmp
epilogue @44d4cc; fill
session disc + stores
50h/2000h + copy16;
vmethod[vt+60h] SIGNED
>=0 or ==15eh success
seam @44d4b7 else tree
seam (@44d3ac-44d433).
Modelled: sprite_fn44d3ac_head.
Tests (NEW): targeted OK, assets
1106/1106 (10.9s). Falsifier VERIFIED
(diff-falsifier-s1059-max); 1059 CLOSED.

## 5g899. Slice 1060 results (new tooling)

Fn44d3ac TAIL @44d433:
==15e retry seam @44d409;
SIGNED >=0 call 44d278
seam ret kept (@44d4b7);
<0 tree: ==05 rep (45d7c8)
/==f0 rep (45d7f0) /==118
rep (45d820) /else repdef
(45d724) all ret kept
(@44d433-44d4d1). Fn44d3ac
COMPLETE. Modelled:
sprite_fn44d3ac_tail.
Tests (NEW): targeted OK, assets
1107/1107 (8.3s). Falsifier VERIFIED
(diff-falsifier-s1060-max); 1060 CLOSED.

## 5g900. Slice 1061 results (new tooling)

Wrapper @44d4d4: ebx=edx
saved; edx=entry-eax low
BYTE zero-ext; lookup
44e7e4 [472184h] seam +
double deref obj; edx
restored; call 44d3ac
seam; pop ret result
(@44d4d4-44d4f1). Modelled:
sprite_fn44d4d4. Tests
(NEW): targeted OK, assets
1108/1108 (9.0s). Falsifier VERIFIED
(diff-falsifier-s1061-max); 1061 CLOSED.

## 5g901. Slice 1062 results (new tooling)

Create fn44d4f4 COMPLETE:
cmp453cd7 pair (45d850h/
45d858h vs [arg2+8]) ==0
ret1; calloc 44dc6c
(18h,1) fail reporter
2710h disc ret1; body
IAT-copy stores [blk+10h],
454472 [blk+14h], copy16+
44e2d8 disc ret1 ret18h
(@44d4f4-44d5b1). Modelled:
sprite_fn44d4f4. Tests
(NEW): targeted OK, assets
1109/1109 (10.0s). Falsifier VERIFIED
(diff-falsifier-s1062-max); 1062 CLOSED.

## 5g902. Checkpoint 1053-1062 (parallel full-five)

Slices 1053-1062 verified & committed:
fn44d098 head+tail (COMPLETE),
gate44d25c, fn44d278 head+tail
(COMPLETE; delta-fixed success
store/xor), wrapper44d39c,
fn44d3ac head+tail (COMPLETE),
wrapper44d4d4, fn44d4f4 create
(COMPLETE). Suites (parallel,
27.2s): assets 1109, engine 66,
sdl 19, viewer 6, blk0 17 (1217
total) OK. Integration pause
remains owner-direction: draft
plan in SEPARATE file at slicing
completion, audit by owner before
any integration. Next fn @44d5b4
pending (1063+).

## 5g903. Slice 1063 results (new tooling)

Register fn44d5b4 @44d5b4:
44e70c seam ax WORD==0 ->
44e688 (44c124h) register
disc; cx WORD!=0 -> arg
ebx=2 else 0; vmethod
[vt+8ch] (ebx,0,44d4f4h,
0,obj) seam SIGNED >=0
success [struct]=472158h
xor ret0 else reporter
(45d868h,1) ret kept
(@44d5b4-44d626). Modelled:
sprite_fn44d5b4. Tests
(NEW): targeted OK, assets
1110/1110 (10.8s). Falsifier VERIFIED
(diff-falsifier-s1063-max); 1063 CLOSED.

## 5g904. Slice 1064 results (new tooling)

Init-check fn44d628 @44d628:
[4720ach]!=0 test0 ret0;
44c1f8 seam !=7 -> test0
ret0 else calls 44d910/
44d998 + reporter
(45d878h,1) ret kept;
==7 IAT[473304h] seam
SIGNED >=0 xor ret0 else
calls + reporter ret kept
(@44d628-44d6a5). Modelled:
sprite_fn44d628. Tests
(NEW): targeted OK, assets
1111/1111 (8.6s). Falsifier VERIFIED
(diff-falsifier-s1064-max); 1064 CLOSED.

## 5g905. Slice 1065 results (new tooling)

Fn44d6a8 HEAD @44d6a8:
[4720bch] FULL==0 init
seam @44d6df; else
44c4ec disc + 4543cc x3
([472180h]/[472154h]/
[472138h]) disc, jmp
tail xor ret0 @44d8ac
(@44d6a8-44d6df). Modelled:
sprite_fn44d6a8_head.
Tests (NEW): targeted OK, assets
1112/1112 (8.0s). Falsifier VERIFIED
(diff-falsifier-s1065-max); 1065 CLOSED.

## 5g906. Slice 1066 results (new tooling)

Fn44d6a8 BODY1 @44d6df:
44ab90 seam store
[472128h] handle; 3x
454044(8000h) allocs ->
[472154h]/[472180h]/
[472138h] each FULL==0
reporter2710h disc
own-ret eax=0; all pass
seam @44d77a (@44d6df-
44d77a). Modelled:
sprite_fn44d6a8_body1.
Tests (NEW): targeted OK, assets
1113/1113 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1066-max); 1066 CLOSED.

## 5g907. Slice 1067 results (new tooling)

Fn44d6a8 BODY2a @44d77a:
44e1a0 disc x3 + IAT208h
disc x2; IAT[4731c0h]
(0,0,0,0) seam store
[4720bch]; FULL==0 ->
44d998 disc + reporter
2710h disc ret0; else
seam @44d7f4 (@44d77a-
44d7f4). Modelled:
sprite_fn44d6a8_body2a.
Tests (NEW): targeted OK, assets
1114/1114 (8.6s). Falsifier VERIFIED
(diff-falsifier-s1067-max); 1067 CLOSED.

## 5g908. Slice 1068 results (new tooling)

Fn44d6a8 BODY2b @44d7f4:
IAT[4731c0h] x3 stores
[472134h]/[47213c]/
[472178h]; ebx==0 or
[47213c]==0 or r3==0 ->
998+reporter2710h disc
ret eax=r3 kept; success
IAT[4731c4h] store
[47216ch] ==0 -> same
fail ret0; else tail xor
ret0 (@44d7f4-44d8b4).
Fn44d6a8 COMPLETE. Modelled:
sprite_fn44d6a8_body2b.
Tests (NEW): targeted OK, assets
1115/1115 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1068-max); 1068 CLOSED.
Fn44d6a8 COMPLETE (s1065-1068).

## 5g909. Slice 1069 results (new tooling)

Wrapper44d8b8 @44d8b8:
[4720a8h]!=0 xor ret0;
==0 store [47212ch]=0,
44d6a8 seam !=0 reporter
(45d894h,1) ret kept;
44d628 seam ==0 ret0
else reporter (45d8a8h,1)
ret kept (@44d8b8-
44d90c). Modelled:
sprite_fn44d8b8. Tests
(NEW): targeted OK, assets
1116/1116 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1069-max); 1069 CLOSED.

## 5g910. Slice 1070 results (new tooling)

Teardown44d910 @44d910
linear: [472170h] free
44dc8c seam + clear;
[4720ach] [vt+8h] seam +
clear; [4720a8h]==0 end;
[4720b0h]!=0 [vt+24h]+
[vt+10h] seams + clear
[4720b0h]; [vt+8h] +
clear [4720a8h]; ret =
last seam kept (entry
eax if none) (@44d910-
44d98e). Modelled:
sprite_fn44d910. Tests
(NEW): targeted OK, assets
1117/1117 (7.9s). Falsifier VERIFIED
(diff-falsifier-s1070-max); 1070 CLOSED.

## 5g911. Slice 1071 results (new tooling)

Stub @44d990: call
44d910 seam (eax kept
as field); lea pad;
FALLS THROUGH into
fn44d998 body (no own
ret) (@44d990-44d998).
Modelled: sprite_fn44d990.
Tests (NEW): targeted OK, assets
1118/1118 (8.1s). Falsifier VERIFIED
(diff-falsifier-s1071-max); 1071 CLOSED.

## 5g912. Slice 1072 results (new tooling)

Fn44d998 HEAD @44d998:
G1 [47216ch]!=0 IAT214h
disc + IAT21ch cmp102h
je skip else IAT1bch
close + store0; G2
[472174h] same shape;
seam @44da2b (@44d998-
44da2b). Modelled:
sprite_fn44d998_head.
Tests (NEW): targeted OK, assets
1119/1119 (7.9s). Falsifier VERIFIED
R1 pin-gap (WORD gate) test-fixed +
delta diff-falsifier-s1072-d-max;
1072 CLOSED.

## 5g913. Checkpoint 1063-1072 (parallel full-five)

Slices 1063-1072 verified & committed:
fn44d5b4 register, fn44d628
init-check, fn44d6a8 head+
body1+body2a+body2b
(COMPLETE), wrapper44d8b8,
teardown44d910, stub44d990,
fn44d998 head (G1+G2).
Suites (parallel, 19.8s):
assets 1119, engine 66, sdl 19,
viewer 6, blk0 17 (1227 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion, audit by owner
before any integration. Next:
fn44d998 body @44da2b (1073+).

## 5g914. Slice 1073 results (new tooling)

Fn44d998 BODY @44da2b:
G3-G6 IAT1bch close +
store0 ([472134h]/
[472178h]/[47213c]/
[4720bch] FULL gates);
[472180h]==0 ret thread;
else 44e688/44e670/
IAT1c8h disc, clear
[4720b4h]/[4720b8h],
4540a4 x3 disc clearing
[472154h]/[472180h]/
[472138h] ret last kept
(@44da2b-44db23).
Fn44d998 COMPLETE. Modelled:
sprite_fn44d998_body.
Tests (NEW): targeted OK, assets
1120/1120 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1073-max); 1073 CLOSED.
Fn44d998 COMPLETE (s1072-1073).

## 5g915. Slice 1074 results (new tooling)

Session-cmd fn44dbac
@44dbac: fill44fa50 disc;
local stores entry
eax/edx/ebx/ecx + stack
args + 34h + copy16
44bf60h; vmethod[vt+40h]
on [4720ach] (local,0,obj)
seam ret kept ret8
(@44dbac-44dc11). Modelled:
sprite_fn44dbac. Tests
(NEW): targeted OK, assets
1121/1121 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1074-max); 1074 CLOSED.

## 5g916. Slice 1075 results (new tooling)

Parse wrapper44dd79
@44dd79: 45b598 seam
(&local,[struct]) ==0 ->
453fe8 seam ret kept;
45453c seam ==0 -> same
fe8 path; else 454501
disc xor ret0
(@44dd79-44ddc0). Modelled:
sprite_fn44dd79. Tests
(NEW): targeted OK, assets
1122/1122 (8.2s). Falsifier VERIFIED
(diff-falsifier-s1075-max); 1075 CLOSED.

## 5g917. Slice 1076 results (new tooling)

Parse helper44ddc1
@44ddc1: [eax]==-1h xor
ret0; 45b59e seam !=0
xor ret0; else 453fe8
seam ret kept
(@44ddc1-44dde0). Modelled:
sprite_fn44ddc1. Tests
(NEW): targeted OK, assets
1123/1123 (8.4s). Falsifier VERIFIED
(diff-falsifier-s1076-max); 1076 CLOSED.

## 5g918. Slice 1077 results (new tooling)

Micros @44dde1: add4
@44dde1 / add8 @44ddeb
(IAT[4626b4h] seam +imm
ret); putc @44ddf5:
byte [cursor]=edx low
byte, cursor+1 store,
count[eax+10h] inc, ret
entry eax (@44dde1-
44de07). Modelled:
sprite_micros_44dde1.
Tests (NEW): targeted OK, assets
1124/1124 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1077-max); 1077 CLOSED.

## 5g919. Slice 1078 results (new tooling)

Putc twin @44de1d:
instruction-identical
to putc @44ddf5
(lead-diffed): byte=
edx low byte at cursor,
cursor+1 store, count
inc, ret entry eax
(@44de1d-44de2f).
Modelled: sprite_fn44de1d.
Tests (NEW): targeted OK, assets
1125/1125 (8.3s). Falsifier VERIFIED
(diff-falsifier-s1078-max); 1078 CLOSED.

## 5g920. Slice 1079 results (new tooling)

Writer44de30 @44de30:
45456a seam (struct,
44de1dh putc cb) disc
args; BYTE [struct+
ret]=0 null-term
@44de55; ret length
kept (@44de30-44de5f).
Modelled: sprite_fn44de30.
Tests (NEW): targeted OK, assets
1126/1126 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1079-max); 1079 CLOSED.

## 5g921. Slice 1080 results (new tooling)

Fn44de60 HEAD @44de60:
452448 seam classify
first byte; &ff in
{72h,77h,61h} body seam
@44de9c; else 45514d
disc xor ret0
(@44de60-44de9c).
Modelled: sprite_fn44de60_head.
Tests (NEW): targeted OK, assets
1127/1127 (8.2s). Falsifier VERIFIED
(diff-falsifier-s1080-max); 1080 CLOSED.

## 5g922. Slice 1081 results (new tooling)

Fn44de60 BODY @44de9c:
si=F|3 routes on byte1
{+|b|t|other} x byte2 x
[462639h]==200h -> edx
variants (esi/esi|40h/
eax al|40h (+|3)/F);
tail dl or by saved
class 77h->2/61h->82h/
else 1; ret edx kept
(@44de9c-44df30).
Fn44de60 COMPLETE. Modelled:
sprite_fn44de60_body.
Tests (NEW): targeted OK, assets
1128/1128 (8.3s). Falsifier VERIFIED
(c/d route mutants proved equivalent
under valid-class precondition);
1081 CLOSED. Fn44de60 COMPLETE.

## 5g923. Slice 1082 results (new tooling)

Fn44df31 HEAD @44df31:
store [obj+ch]=
(byte&fch)|ebx; 452448
seam &ff==72h rmode
eax=(bl&2?2:0)|(bl&40h?
200h:100h) push0; else
wmode eax=(bl&1)+21h
(|10h/|40h)(|200h/|100h)
push180h; seam @44df9f
(@44df31-44df9f).
Modelled: sprite_fn44df31_head.
Tests (NEW): targeted OK, assets
1129/1129 (8.1s). Falsifier VERIFIED
R1 pin-gap (store_c AND) test-fixed +
delta diff-falsifier-s1082-d-max;
1082 CLOSED.

## 5g924. Checkpoint 1073-1082 (parallel full-five)

Slices 1073-1082 verified & committed:
fn44d998 body (COMPLETE),
fn44dbac builder, fn44dd79,
fn44ddc1, micros44dde1,
putc twin44de1d, fn44de30,
fn44de60 head+body
(COMPLETE), fn44df31 head.
Suites (parallel, 19.3s):
assets 1129, engine 66, sdl 19,
viewer 6, blk0 17 (1236 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion, audit by owner
before any integration. Next:
fn44df31 body @44df9f (1083+).

## 5g925. Slice 1083 results (new tooling)

Fn44df31 BODY @44df9f:
4551a4 seam open store
[obj+10h]; ==-1h FULL
455413 disc xor ret0;
else clear +4/+8/+14,
bl&80h -> 4554ac disc,
4555a0 disc, ret eax=
obj kept ret4
(@44df9f-44dff2).
Fn44df31 COMPLETE. Modelled:
sprite_fn44df31_body.
Tests (NEW): targeted OK, assets
1130/1130 (8.0s). Falsifier VERIFIED
(diff-falsifier-s1083-max); 1083 CLOSED.
Fn44df31 COMPLETE (s1082-1083).

## 5g926. Slice 1084 results (new tooling)

Fopen44dff5 @44dff5:
44de60 seam flags==0
ret0; 45535b seam obj
==0 ret0; else dl=
[edx] byte &ffh +
44df31 seam ret kept
(@44dff5-44e02d).
Modelled: sprite_fn44dff5.
Tests (NEW): targeted OK, assets
1131/1131 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1084-max); 1084 CLOSED.

## 5g927. Slice 1085 results (new tooling)

Wrapper44e02e @44e02e:
push ebx; xor ebx;
call 44dff5 seam;
pop ebx ret kept
(@44e02e-44e037).
Modelled: sprite_fn44e02e.
Tests (NEW): targeted OK, assets
1132/1132 (8.7s). Falsifier VERIFIED
(diff-falsifier-s1085-max); 1085 CLOSED.

## 5g928. Slice 1086 results (new tooling)

List-find44e038 @44e038:
lock seam disc; list1
[4728f0h] scan [n+4]==key:
found byte[n+ch]&3!=0
-> 44ed55 disc; unlock
seam ret key; list2 via
[4726dch] found -> move
to head1 ret key; none
45514d disc xor ret0
(@44e038-44e0b1). Modelled:
sprite_fn44e038. Tests
(NEW): targeted OK, assets
1133/1133 (9.0s). Falsifier VERIFIED
(diff-falsifier-s1086-max); 1086 CLOSED.

## 5g929. Slice 1087 results (new tooling)

Reopen44e0b2 @44e0b2:
44de60 seam flags==0
ret0; lock seams disc
([4626b8h]/[462700h]
cond); 44e038 seam find
==0 unlock ret0; else
[obj+ch]&=4000h mask +
44df31 seam (dl byte)
ret kept (@44e0b2-
44e119). Modelled:
sprite_fn44e0b2. Tests
(NEW): targeted OK, assets
1134/1134 (9.7s). Falsifier VERIFIED
(diff-falsifier-s1087-max); 1087 CLOSED.

## 5g930. Slice 1088 results (new tooling)

Fgets44e11a @44e11a:
lock seam disc; byte
[ebx+ch]&=cfh (edi keep
30h bits); loop dec ecx
SIGNED<=0 exit, 4555d2
seam getc==-1 exit,
store byte, ==0ah exit;
exit: last!=-1 NUL+ret
buf; ==-1 & edx==buf
ret0 no NUL; &20h==0
NUL ret buf (CF-cleared
always); restore bits |
unlock disc ret esi
(@44e11a-44e194).
Modelled: sprite_fn44e11a.
Tests (NEW): targeted OK, assets
1135/1135 (10.5s). Falsifier VERIFIED
(diff-falsifier-s1088-max); 1088 CLOSED.

## 5g931. Slice 1089 results (new tooling)

Alloc-node44e1bc @44e1bc:
44dc20 seam alloc(14h)
==0 ret0; else fill
44fa50 disc + store
[field0]=entry eax,
ret alloc (@44e1bc-
44e1e6). Modelled:
sprite_fn44e1bc. Tests
(NEW): targeted OK, assets
1136/1136 (10.7s). Falsifier VERIFIED
(diff-falsifier-s1089-max); 1089 CLOSED.

## 5g932. Slice 1090 results (new tooling)

Free-node44e1e8 @44e1e8:
BYTE[eax]&4 -> cb
44e66ch else 0; 44e688
seam disc; 44dc8c seam
free ret kept
(@44e1e8-44e208).
Modelled: sprite_fn44e1e8.
Tests (NEW): targeted OK, assets
1137/1137 (11.1s). Falsifier VERIFIED
(diff-falsifier-s1090-max); 1090 CLOSED.

## 5g933. Slice 1091 results (new tooling)

Format-copy44e20c
@44e20c: 44de08 seam
format local buf; strlen
scasb -> len; 44e3b0
seam find/create ==0
xor ret0; else memcpy
len -> [entry] ret1
(@44e20c-44e28c). Modelled:
sprite_fn44e20c. Tests
(NEW): targeted OK, assets
1138/1138 (11.3s). Falsifier VERIFIED
(diff-falsifier-s1091-max); 1091 CLOSED.

## 5g934. Slice 1092 results (new tooling)

Str-copy44e290 @44e290:
strlen(edx) scasb idiom
-> ecx; 44e3b0 seam
find/create ==0 xor
ret0; else memcpy ecx
bytes esi->[entry] ret1
(@44e290-44e2d4).
Modelled: sprite_fn44e290.
Tests (NEW): targeted OK, assets
1139/1139 (11.1s). Falsifier VERIFIED
(diff-falsifier-s1092-max); 1092 CLOSED.

## 5g935. Checkpoint 1083-1092 (parallel full-five)

Slices 1083-1092 verified & committed:
fn44df31 body (COMPLETE),
fn44dff5, wrapper44e02e,
fn44e038, fn44e0b2, fn44e11a
fgets, fn44e1bc, fn44e1e8,
fn44e20c, fn44e290.
Suites (parallel, 22.2s):
assets 1139, engine 66, sdl 19,
viewer 6, blk0 17 (1247 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion, audit by owner
before any integration. Next:
fn44e2d8 insert @44e2d8 (1093+).

## 5g936. Slice 1093 results (new tooling)

Insert44e2d8 @44e2d8
(TWIN slice-306
list_insert_tail_44e2d8):
44e3b0 seam (edx=0)
==0 xor ret0; else
[node]=edx data ret1
(@44e2d8-44e2f2).
Modelled: sprite_fn44e2d8.
Tests (NEW): targeted OK, assets
1140/1140 (8.2s). Falsifier VERIFIED
(diff-falsifier-s1093-max, twin agree);
1093 CLOSED.

## 5g937. Slice 1094 results (new tooling)

Insert44e2f4 @44e2f4:
44e480 seam (edx=0)
==0 xor ret0; else
[node]=edx data ret1
(@44e2f4-44e30e).
Modelled: sprite_fn44e2f4.
Tests (NEW): targeted OK, assets
1141/1141 (8.8s). Falsifier VERIFIED
(diff-falsifier-s1094-max); 1094 CLOSED.

## 5g938. Slice 1095 results (new tooling)

Memcopy-insert44e310
@44e310: 44e3b0 seam
(edx=ebx size) ==0 xor
ret0; else memcpy ebx
bytes src->[entry] ret1
(@44e310-44e342).
Modelled: sprite_fn44e310.
Tests (NEW): targeted OK, assets
1142/1142 (9.2s). Falsifier VERIFIED
(diff-falsifier-s1095-max); 1095 CLOSED.

## 5g939. Slice 1096 results (new tooling)

Memcopy-insert44e344
@44e344: 44e480 seam
(edx=ebx size, ecx=ebx
anchor saved) ==0 xor
ret0; else memcpy ebx
bytes src->[entry] ret1
(@44e344-44e37b).
Modelled: sprite_fn44e344.
Tests (NEW): targeted OK, assets
1143/1143 (10.3s). Falsifier VERIFIED
(diff-falsifier-s1096-max); 1096 CLOSED.

## 5g940. Slice 1097 results (new tooling)

Nth-node44e37c @44e37c:
idx>=[head+10h] UNSIGNED
oob xor ret0; chain walk
[node+4] dec edx null
ret0; found ret [node]
kept (@44e37c-44e3ac).
Modelled: sprite_fn44e37c.
Tests (NEW): targeted OK, assets
1144/1144 (10.6s). Falsifier VERIFIED
R1 pin-gap (>= boundary) test-fixed +
delta diff-falsifier-s1097-d-max;
1097 CLOSED.

## 5g941. Slice 1098 results (new tooling)

Fn44e3b0 HEAD @44e3b0:
[head+8]==0 init alloc
seam ([472690h]==0 ->
44dc20(0ch) else 44e640)
store head8 test fail
seam @44e47b; else append
link [tail+4]=alloc test;
tail store + count inc
(@44e3b0-44e43e). Modelled:
sprite_fn44e3b0_head.
Tests (NEW): targeted OK, assets
1145/1145 (11.1s). Falsifier VERIFIED
(diff-falsifier-s1098-max); 1098 CLOSED.

## 5g942. Slice 1099 results (new tooling)

Fn44e3b0 BODY @44e43e:
size==0 store0 ret
bucket; else [head+4]=
size, ah&1 -> 44eb8c
else 44dc6c calloc seam
store [bucket]; ==0 ->
44e5a4 unlink xor ret0;
else ret bucket
(@44e43e-44e47f).
Fn44e3b0 COMPLETE. Modelled:
sprite_fn44e3b0_body.
Tests (NEW): targeted OK, assets
1146/1146 (11.5s). Falsifier VERIFIED
(diff-falsifier-s1099-max); 1099 CLOSED.
Fn44e3b0 COMPLETE (s1098-1099).

## 5g943. Slice 1100 results (new tooling)

Insert44e480 @44e480
(TWIN slice-226
pool_insert_at_44e480):
head_first==0 delegate
44e3b0; anchor==0 head
insert; else after
insert (anchor+8 store
pre-test); fields must
match twin (@44e480-
44e568). Modelled:
sprite_fn44e480. Tests
(NEW): targeted OK, assets
1147/1147 (12.1s). Falsifier VERIFIED
(diff-falsifier-s1100-max, twin 32/32);
1100 CLOSED.

## 5g944. Slice 1101 results (new tooling)

Append-node44e570
@44e570: [head+8]==0
init first=node,
node+8=0; else tail
link [tail+4]=node,
node+8=tail prev;
tail store + count
inc ret node
(@44e570-44e5a2).
Modelled: sprite_fn44e570.
Tests (NEW): targeted OK, assets
1148/1148 (11.7s). Falsifier VERIFIED
(diff-falsifier-s1101-max); 1101 CLOSED.

## 5g945. Slice 1102 results (new tooling)

Unlink44e5a4 @44e5a4:
count==0 or (count>1 &
prev==next==0) guard
xor ret0; else unlink
links, free by head
byte0 (cache chunk
44e3b0 / free 44dc8c /
skip), pool append +
count-1 ret1
(@44e5a4-44e63f).
Modelled: sprite_fn44e5a4.
Tests (NEW): targeted OK, assets
1149/1149 (10.4s). Falsifier VERIFIED
(diff-falsifier-s1102-max); 1102 CLOSED.

## 5g946. Checkpoint 1093-1102 (parallel full-five)

Slices 1093-1102 verified & committed:
fn44e2d8 twin, fn44e2f4,
fn44e310, fn44e344,
fn44e37c nth-node,
fn44e3b0 head+body
(COMPLETE), fn44e480 twin,
fn44e570, fn44e5a4 unlink.
Suites (parallel, 20.9s):
assets 1149, engine 66, sdl 19,
viewer 6, blk0 17 (1257 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion, audit by owner
before any integration. Next:
fn44e640 pool-alloc @44e640
(1103+).

## 5g947. Slice 1103 results (new tooling)

Pool-unlink44e640
@44e640 (TWIN slice-225
pool_unlink_44e640):
prev==0 first:=next else
prev+4:=next; next==0
last:=prev else
next+8:=prev; count--;
ret node (@44e640-
44e66c). Modelled:
sprite_fn44e640. Tests
(NEW): targeted OK, assets
1150/1150 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1103-max, twin 16/16);
1103 CLOSED.

## 5g948. Slice 1104 results (new tooling)

Clear-wrapper44e670
@44e670: BYTE[eax]&4 ->
cb 44e66ch else edx=0;
44e688 seam ret kept
(@44e670-44e685).
Modelled: sprite_fn44e670.
Tests (NEW): targeted OK, assets
1151/1151 (8.7s). Falsifier VERIFIED
(diff-falsifier-s1104-max); 1104 CLOSED.

## 5g949. Slice 1105 results (new tooling)

Clear-all44e688 @44e688:
walk nodes: cb!=0 cb
call disc per node;
cb==0 &head&1 cache
44e3b0 chunk-4 else
44dc8c free disc; pool
append disc; tail zero
head fields ret1
(@44e688-44e705).
Modelled: sprite_fn44e688.
Tests (NEW): targeted OK, assets
1152/1152 (8.0s). Falsifier VERIFIED
(diff-falsifier-s1105-max); 1105 CLOSED.

## 5g950. Slice 1106 results (new tooling)

Micros @44e708: count
get [eax+10h] ret;
isempty cmp==0 sete al
xor ah (upper16 of
entry eax preserved)
(@44e708-44e715).
Modelled: sprite_micros_44e708.
Tests (NEW): targeted OK, assets
1153/1153 (8.4s). Falsifier VERIFIED
(diff-falsifier-s1106-max); 1106 CLOSED.

## 5g951. Slice 1107 results (new tooling)

Fn44e718 HEAD @44e718:
count [pool+10h] SIGNED
<=1 seam @44e7d9;
alloc 44dc20(count*4)
==0 xor ret0; else copy
loop seam @44e746
(@44e718-44e746).
Modelled: sprite_fn44e718_head.
Tests (NEW): targeted OK, assets
1154/1154 (8.1s). Falsifier VERIFIED
(diff-falsifier-s1107-max); 1107 CLOSED.

## 5g952. Slice 1108 results (new tooling)

Fn44e718 BODY @44e746:
copy datas->array;
44e570 move disc; reset
head fields; 4557c9
sort disc; flags|2
store; reinsert loop
44e3b0 seam per elem:
==0 flags-restore +
44dc8c free xor ret0;
done flags-restore +
free ret1 (@44e746-
44e7e2). Fn44e718
COMPLETE. Modelled:
sprite_fn44e718_body.
Tests (NEW): targeted OK, assets
1155/1155 (8.6s). Falsifier VERIFIED
(diff-falsifier-s1108-max); 1108 CLOSED.
Fn44e718 COMPLETE (s1107-1108).

## 5g953. Slice 1109 results (new tooling)

Nth-node-ptr44e7e4
@44e7e4: idx>=[pool+10h]
UNSIGNED oob xor ret0;
walk dec edx null ret0;
found ret node ptr kept
(@44e7e4-44e800).
Modelled: sprite_fn44e7e4.
Tests (NEW): targeted OK, assets
1156/1156 (8.3s). Falsifier VERIFIED
(diff-falsifier-s1109-max); 1109 CLOSED.

## 5g954. Slice 1110 results (new tooling)

Find-unlink44e804
@44e804: scan [node]
==key FULL; found ->
44e5a4 seam unlink
ret1; exhausted xor
ret0 (@44e804-44e82c).
Modelled: sprite_fn44e804.
Tests (NEW): targeted OK, assets
1157/1157 (15.1s). Falsifier VERIFIED
(diff-falsifier-s1110-max); 1110 CLOSED.

## 5g955. Slice 1111 results (new tooling)

Move-all44e830 @44e830:
while src count!=0 take
first unlink-inline +
append-inline dst;
ret last node (dst if
empty) (@44e830-
44e8a3). Modelled:
sprite_fn44e830. Tests
(NEW): targeted OK, assets
1158/1158 (19.0s). Falsifier VERIFIED
(diff-falsifier-s1111-max); 1111 CLOSED.

## 5g956. Slice 1112 results (new tooling)

Fn44e8a4 HEAD @44e8a4:
BYTE[src]&6h or
BYTE[dst]&6h or
elemsize mismatch ->
xor ret0; else body
seam @44e8c4
(@44e8a4-44e8c4).
Modelled: sprite_fn44e8a4_head.
Tests (NEW): targeted OK, assets
1159/1159 (9.8s). Falsifier VERIFIED
(diff-falsifier-s1112-max); 1112 CLOSED.

## 5g957. Checkpoint 1103-1112 (parallel full-five)

Slices 1103-1112 verified & committed:
fn44e640 twin, fn44e670,
fn44e688, micros44e708,
fn44e718 head+body
(COMPLETE), fn44e7e4,
fn44e804, fn44e830,
fn44e8a4 head.
Suites (parallel, 25.8s):
assets 1159, engine 66, sdl 19,
viewer 6, blk0 17 (1268 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion, audit by owner
before any integration. Next:
fn44e8a4 body @44e8c4 (1113+).

## 5g958. Slice 1113 results (new tooling)

Fn44e8a4 BODY @44e8c4:
dh&4 cb select; 44e688
seam clear dst disc;
per src node 44e3b0
seam create ==0 skip
copy else memcpy
elemsize; ret1 always
(@44e8c4-44e918).
Fn44e8a4 COMPLETE. Modelled:
sprite_fn44e8a4_body.
Tests (NEW): targeted OK, assets
1160/1160 (10.5s). Falsifier VERIFIED
(diff-falsifier-s1113-max); 1113 CLOSED.
Fn44e8a4 COMPLETE (s1112-1113).

## 5g959. Slice 1114 results (new tooling)

Find-by-cb44e91c
@44e91c: scan [ebx+8h]
chain, cb([esp]=edx,
ctx ecx) eax=[node]
==0 found ret [node]
data; exhausted xor
ret0 (@44e91c-44e94e).
Modelled: sprite_fn44e91c.
Tests (NEW): targeted OK, assets
1161/1161 (10.7s). Falsifier VERIFIED
(diff-falsifier-s1114-max); 1114 CLOSED.

## 5g960. Slice 1115 results (new tooling)

Find-by-cb44e950
@44e950 (TWIN of 1114
ret node): scan chain
cb==0 found ret NODE
ptr; exhausted xor ret0
(@44e950-44e97f).
Modelled: sprite_fn44e950.
Tests (NEW): targeted OK, assets
1162/1162 (8.7s). Falsifier VERIFIED
(diff-falsifier-s1115-max); 1115 CLOSED.

## 5g961. Slice 1116 results (new tooling)

Contains44e980 @44e980:
scan node ptrs ==edx
FULL -> eax=1 ret;
exhausted xor ret0
(@44e980-44e99a).
Modelled: sprite_fn44e980.
Tests (NEW): targeted OK, assets
1163/1163 (8.6s). Falsifier VERIFIED
(diff-falsifier-s1116-max); 1116 CLOSED.

## 5g962. Slice 1117 results (new tooling)

Contains-data44e99c
@44e99c (TWIN of 1116
on data): scan [node]
==edx FULL -> eax=1
ret; exhausted xor
ret0 (@44e99c-44e9b7).
Modelled: sprite_fn44e99c.
Tests (NEW): targeted OK, assets
1164/1164 (8.5s). Falsifier VERIFIED
(diff-falsifier-s1117-max); 1117 CLOSED.

## 5g963. Slice 1118 results (new tooling)

Fn44e9b8 HEAD @44e9b8:
unlink node (edx):
prev==0 [poolA+8]=next
else [prev+4]=next;
next==0 [poolB+c]=prev
else [next+8]=prev;
dec [poolB+10h]; seam
@44e9e2 (@44e9b8-
44e9e2). Modelled:
sprite_fn44e9b8_head.
Tests (NEW): targeted OK, assets
1165/1165 (8.4s). Falsifier VERIFIED
(diff-falsifier-s1118-max); 1118 CLOSED.

## 5g964. Slice 1119 results (new tooling)

Fn44e9b8 TAIL @44e9e2:
dst first==0 init
first=node prev=0 ret
dst eax; else append
tail link prev=tail
ret old tail; tail
store + count inc
(@44e9e2-44ea13).
Fn44e9b8 COMPLETE. Modelled:
sprite_fn44e9b8_tail.
Tests (NEW): targeted OK, assets
1166/1166 (8.4s). Falsifier VERIFIED
(diff-falsifier-s1119-max); 1119 CLOSED.
Fn44e9b8 COMPLETE (s1118-1119).

## 5g965. Slice 1120 results (new tooling)

Fn44ea14 HEAD @44ea14:
unlink node: prev==0
first:=next else
prev+4:=next; next==0
tail:=prev else
next+8:=prev; count--
seam @44ea3a
(@44ea14-44ea3a).
Modelled: sprite_fn44ea14_head.
Tests (NEW): targeted OK, assets
1167/1167 (9.1s). Falsifier VERIFIED
(diff-falsifier-s1120-max); 1120 CLOSED.

## 5g966. Slice 1121 results (new tooling)

Fn44ea14 TAIL @44ea3a:
anchor==0 front insert
(node.prev=0 next=
first-after-unlink
first.prev=node
first=node); else after
insert (node.next=
anchor-next anchor.
next=node node.prev=
anchor; a-next==0 tail
store else a-next.prev
=node); count inc ret
pool (@44ea3a-44ea7c).
Fn44ea14 COMPLETE. Modelled:
sprite_fn44ea14_tail.
Tests (NEW): targeted OK, assets
1168/1168 (9.6s). Falsifier VERIFIED
(diff-falsifier-s1121-max); 1121 CLOSED.
Fn44ea14 COMPLETE (s1120-1121).

## 5g967. Slice 1122 results (new tooling)

Walk-all44ea80 @44ea80:
cb==0 ret entry pool;
empty ret0; else per
node cb([node] data,
ctx) disc loop ret0
eax=next-exit
(@44ea80-44eaa8).
Modelled: sprite_fn44ea80.
Tests (NEW): targeted OK, assets
1169/1169 (10.5s). Falsifier VERIFIED
(diff-falsifier-s1122-max); 1122 CLOSED.

## 5g968. Checkpoint 1113-1122 (parallel full-five)

Slices 1113-1122 verified & committed:
fn44e8a4 body (COMPLETE),
fn44e91c, fn44e950 twin,
fn44e980, fn44e99c,
fn44e9b8 head+tail
(COMPLETE), fn44ea14
head+tail (COMPLETE),
fn44ea80.
Suites (parallel, 28.1s):
assets 1169, engine 66, sdl 19,
viewer 6, blk0 17 (1277 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion, audit by owner
before any integration. Next:
fn44eaac walk @44eaac
(1123+).

## 5g969. Slice 1123 results (new tooling)

Walk-all44eaac @44eaac:
cb==0 ret entry pool;
empty ret0; else per
node cb([node] data)
disc loop ret eax=next
exit (@44eaac-44eace).
Modelled: sprite_fn44eaac.
Tests (NEW): targeted OK, assets
1170/1170 (11.3s). Falsifier VERIFIED
(diff-falsifier-s1123-max); 1123 CLOSED.

## 5g970. Slice 1124 results (new tooling)

Global-append44ead0
@44ead0: [472688h]==0
first:=node prev=0;
else tail link
prev=oldtail; tail
store + count inc;
ret node (@44ead0-
44eb11). Modelled:
sprite_fn44ead0. Tests
(NEW): targeted OK, assets
1171/1171 (11.5s). Falsifier VERIFIED
(diff-falsifier-s1124-max); 1124 CLOSED.

## 5g971. Slice 1125 results (new tooling)

Global-pop44eb14
@44eb14: [472690h]==0
44dc20 seam alloc(0ch)
ret kept; else unlink
first node (first/tail
fixups) count-- ret
first (@44eb14-44eb62).
Modelled: sprite_fn44eb14.
Tests (NEW): targeted OK, assets
1172/1172 (11.7s). Falsifier VERIFIED
(diff-falsifier-s1125-max); 1125 CLOSED.

## 5g972. Slice 1126 results (new tooling)

Cache-return44eb64
@44eb64 (TWIN slice-227
cache_return_44eb64):
44e3b0 seam insert
cache(462354h,0);
chunk=buf-4; node!=0
store chunk ret chunk;
==0 44dc8c seam free
chunk ret kept
(@44eb64-44eb89).
Modelled: sprite_fn44eb64.
Tests (NEW): targeted OK, assets
1173/1173 (11.4s). Falsifier VERIFIED
(diff-falsifier-s1126-max, twin grid);
1126 CLOSED.

## 5g973. Slice 1127 results (new tooling)

Cache-alloc44eb8c
@44eb8c (TWIN slice-226
cache_block_select):
best-fit scan ([46235ch]
size>=req unsigned,
first strict-best);
found unlink+fill ret
chunk+4; none calloc
44dc6c(req+4) store
size ret+4 / 0
(@44eb8c-44ec2c).
Modelled: sprite_fn44eb8c.
Tests (NEW): targeted OK, assets
1174/1174 (11.7s). Falsifier VERIFIED
R1 model bug (take-gate best_size)
+pin-gap fixed, delta
diff-falsifier-s1127-d-max; 1127 CLOSED.

## 5g974. Slice 1128 results (new tooling)

List-validator44ec30
@44ec30: walk next4
chain: count++, prev
link checks ([prev+4]
==cur, [cur+8]==prev)
fail xor ret0; exit
tail==[pool+0ch] &
count==[pool+10h] ->
eax=1 (@44ec30-44ec82).
Modelled: sprite_fn44ec30.
Tests (NEW): targeted OK, assets
1175/1175 (11.5s). Falsifier VERIFIED
(diff-falsifier-s1128-max); 1128 CLOSED.

## 5g975. Slice 1129 results (new tooling)

Getter-micros44ec88
@44ec88: mov eax,
[eax+8h] ret; @44ec8c:
mov eax,[eax+4h] ret
(@44ec88-44ec8f).
Modelled: sprite_micros_44ec88.
Tests (NEW): targeted OK, assets
1176/1176 (9.0s). Falsifier VERIFIED
(diff-falsifier-s1129-max); 1129 CLOSED.

## 5g976. Slice 1130 results (new tooling)

Find-global44ec90
@44ec90: lock seam
[4626c8h] disc; walk
[4728f0h] chain via
[node] cmp key FULL
[node+4h]; miss unlock
[4626cch] seam ret -1;
hit unlock, edx=1,
44eccf seam-helper
ret kept (@44ec90-
44ecce). Modelled:
sprite_fn44ec90.
Tests (NEW): targeted OK, assets
1177/1177 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1130-max); 1130 CLOSED.

## 5g977. Slice 1131 results (new tooling)

Release-helper44eccf
@44eccf: ebx=eax save;
44ed55 seam save edx;
eax=ebx 455413 seam
disc; eax=edx ret
(@44eccf-44ece3).
Modelled: sprite_fn44eccf.
Tests (NEW): targeted OK, assets
1178/1178 (8.0s). Falsifier VERIFIED
(diff-falsifier-s1131-max); 1131 CLOSED.

## 5g978. Slice 1132 results (new tooling)

Digit-classify44ece4
@44ece4: add eax,30h;
cmp eax,39h jle ret
(signed); else add
eax,27h ret
(@44ece4-44ecef).
Modelled: sprite_fn44ece4.
Tests (NEW): targeted OK, assets
1179/1179 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1132-max); 1132 CLOSED.

## 5g979. Checkpoint 1123-1132 (parallel full-five)

Slices 1123-1132 verified & committed:
fn44eaac, fn44ead0,
fn44eb14, fn44eb64 twin,
fn44eb8c twin (1127
take-gate delta-fixed),
fn44ec30, micros44ec88,
fn44ec90, fn44eccf,
fn44ece4 (twin
hexchar_44ece4 grid OK).
Suites (parallel, 20.0s):
assets 1179, engine 66, sdl 19,
viewer 6, blk0 17 (1287 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion, audit by owner
before any integration. Next:
fn44ecf0 tempname @44ecf0
(1133+).

## 5g980. Slice 1133 results (new tooling)

Tempname44ecf0 @44ecf0:
455c02 seam counter;
t + 4 reversed hex
digits offsets 4..1,
_ + 2 digits of edx
(sar4&f, &f), .tmp nul
13B; ret last digit
(@44ecf0-44ed54).
Modelled: sprite_fn44ecf0.
Tests (NEW): targeted OK, assets
1180/1180 (8.3s). Falsifier VERIFIED
(diff-falsifier-s1133-max); 1133 CLOSED.

## 5g981. Slice 1134 results (new tooling)

Close-file44ed55
@44ed55: [eax+0ch]==0
FULL ret -1; ah byte
[+0dh] &10h -> 455c0c
seam esi; edx!=0 ->
455d81 seam esi|=;
byte[+0ch]&8 store
[+8]=0; byte[+0dh]&8
tempname disc; ret esi
(@44ed55-44edff).
Modelled: sprite_fn44ed55.
Tests (NEW): targeted OK, assets
1181/1181 (8.2s). Falsifier VERIFIED
(diff-falsifier-s1134-max); 1134 CLOSED.

## 5g982. Slice 1135 results (new tooling)

Lowercase44ee00
@44ee00: per byte
until nul: t=byte-
41h wrap; ebx=t<=
19h signed lowered
byte+=61h store; else
keep; ret ptr
(@44ee00-44ee24).
Modelled: sprite_fn44ee00.
Tests (NEW): targeted OK, assets
1182/1182 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1135-max); 1135 CLOSED.

## 5g983. Slice 1136 results (new tooling)

Strcmp44ee30 @44ee30:
ptr-eq ret0; 16B word
blocks dword-eq +
zero-byte detect
((x+FEFEFEFF)&~x&
80808080) ret0; byte
tail al/ah/shr16
cmp; sbb+or1 ret
-1/+1 (@44ee30-
44eed0). Modelled:
sprite_fn44ee30.
Tests (NEW): targeted OK, assets
1183/1183 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1136-max); 1136 CLOSED.

## 5g984. Slice 1137 results (new tooling)

Mode-flags44eed1
@44eed1: BYTE[ebp-4]
(eax lo) &20h 453cd7
seam + 45b592 seam
(!=-1) 45b58c seam
2/3 -> ebx=2000h;
&10h or bx,4049h else
bh&20h==0 dotpath
or bh,80h 455df5 seam
(!=0) 44ee30 seam==0
or bl,49h; or bx,124h;
&01h==0 or bl,92h;
ret ebx (@44eed1-
44ef7c). Modelled:
sprite_fn44eed1.
Tests (NEW): targeted OK, assets
1184/1184 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1137-max); 1137 CLOSED.

## 5g985. Slice 1138 results (new tooling)

Stat-open HEAD44ef7d
@44ef7d: path[0]==0 or
455e09 seam!=0 -> fail
45514d disc ret -1;
colon-skip rootcheck
(eff slash & next nul)
455e53 seam first!=0
ret-1 else statbuf0=
10h root; else stat
45b5a4 seam==-1 fail
453fe8 disc ret-1 else
continue (@44ef7d-
44f034; enter 254h).
Modelled: sprite_fn44ef7d_head.
Tests (NEW): targeted OK, assets
1185/1185 (7.7s). Falsifier VERIFIED
R1 pin-gap (backslash-root) fixed
test-only, delta
diff-falsifier-s1138-d-max; 1138 CLOSED.

## 5g986. Slice 1139 results (new tooling)

Stat-open BODY44ef7d
@44f034: drive=
452448 seam-61h-1
store (+12h dup,
+16h stat234);
44eed1 seam flags
[+8]WORD; 455e6c
seam [1eh]; WORD
cmp pairs equal->
[1eh] else 455e6c
seam2 -> [22h]/[1ah];
zero/one stores;
444b74 seam disc;
ret0 (@44f034-
44f156). Fn44ef7d
COMPLETE (s1138-1139).
Modelled: sprite_fn44ef7d_body.
Tests (NEW): targeted OK, assets
1186/1186 (7.9s). Falsifier VERIFIED
(diff-falsifier-s1139-max); 1139 CLOSED.
Fn44ef7d COMPLETE (s1138-1139).

## 5g987. Slice 1140 results (new tooling)

Init-stub44f15c
@44f15c: mov
[4728f4h],401040h
store; jmp 455ed2
seam tail ret kept
(@44f15c-44f16b;
banner data after).
Modelled: sprite_fn44f15c.
Tests (NEW): targeted OK, assets
1187/1187 (7.5s). Falsifier VERIFIED
(diff-falsifier-s1140-max); 1140 CLOSED.

## 5g988. Slice 1141 results (new tooling)

Codec-init44f1e0
@44f1e0: [4623a4h]!=0
FULL ret0; 44ab90
seam store[4726a0h];
44dc20 seam alloc
store[4623a4h]; !=0
ret0; ==0 44abe0
reporter seam ret
kept (@44f1e0-
44f22d). Modelled:
sprite_fn44f1e0.
Tests (NEW): targeted OK, assets
1188/1188 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1141-max); 1141 CLOSED.

## 5g989. Slice 1142 results (new tooling)

Free-cache44f22e
@44f22e: push edx;
eax=[4623a4h]; edx=0;
44dc8c seam free;
[4623a4h]=0 store;
pop edx ret eax kept
(@44f22e-44f244).
Modelled: sprite_fn44f22e.
Tests (NEW): targeted OK, assets
1189/1189 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1142-max); 1142 CLOSED.

## 5g990. Checkpoint 1133-1142 (parallel full-five)

Slices 1133-1142 verified & committed:
fn44ecf0, fn44ed55,
fn44ee00, fn44ee30,
fn44eed1, fn44ef7d
head+body (COMPLETE;
1138 backslash pin-gap
delta-fixed), stub44f15c,
fn44f1e0, fn44f22e.
Suites (parallel, 19.4s):
assets 1189, engine 66, sdl 19,
viewer 6, blk0 17 (1297 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion, audit by owner
before any integration. Next:
fn44f258 codec dispatch
@44f258 (1143+).

## 5g991. Slice 1143 results (new tooling)

Codec-dispatch44f258
@44f258: need=sar16
[f2]*sar16[f4]; mode
[+14h]!=0 & need>size
unsigned grow (free
disc, store size,
alloc seam store
cache; ==0 reporter
2710 disc ret0);
dispatch table44f248:
>3 reporter2711 disc
ret0; 0 ret [+20h];
1/2/3 codec seams
44f9c4/44f7cc/44f6c4
disc ret cache
(@44f258-44f341).
Modelled: sprite_fn44f258.
Tests (NEW): targeted OK, assets
1190/1190 (8.3s). Falsifier VERIFIED
(diff-falsifier-s1143-max, post-pin
audited); 1143 CLOSED.

## 5g992. Slice 1144 results (new tooling)

Decode-alloc HEAD44f344
@44f344: w=sar16[edx+2]
h=sar16[edx+4]; w/h==0
FULL stores out1/out2
0 ret0; size1=2wh+4h
44dc20 seam alloc1==0
stores0 reporter disc
ret kept; size2=2w
alloc2==0 free1 disc
stores0 reporter ret
kept; else loop
(@44f344-44f414).
Modelled: sprite_fn44f344_head.
Tests (NEW): targeted OK, assets
1191/1191 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1144-max); 1144 CLOSED.

## 5g993. Slice 1145 results (new tooling)

Decode-alloc BODY44f344
@44f414: idx=0; h<=0
signed skip loop;
per-row 44f55c seam
!=0 frees disc stores
0 ret seam kept;
finish 44dc20 seam
alloc3==0 free disc
stores0 reporter disc
ret kept; else [out2]
=ebp(4h+rows*rowbytes)
[out1]=alloc3 ret0
(@44f414-44f558).
Fn44f344 COMPLETE
(s1144-1145). Modelled:
sprite_fn44f344_body.
Tests (NEW): targeted OK, assets
1192/1192 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1145-max); 1145 CLOSED.
Fn44f344 COMPLETE (s1144-1145).

## 5g994. Slice 1146 results (new tooling)

RLE-row44f55c @44f55c:
flag=byte!=0 class runs
<7fh; flush hdr=(2run|
flag) ebp++ cap checks
(unsigned jbe) -> 271eh
reporter seam ret kept
(no ctx store); flag=1
copy literal run bytes;
finish ctx store ebp;
ret4 (@44f55c-44f6be).
Modelled: sprite_fn44f55c.
Tests (NEW): targeted OK, assets
1193/1193 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1146-max); 1146 CLOSED.

## 5g995. Slice 1147 results (new tooling)

RLE-decode44f6c4
@44f6c4: 44fa50 seam
zero-fill disc; hdr
run=hdr>>1 written+=
run cap unsigned jbe
else 271eh reporter
seam ret kept (no ctx);
flag1 copy run bytes,
flag0 skip (zeros);
done ctx store written
ret4 (@44f6c4-
44f773). Modelled:
sprite_fn44f6c4.
Tests (NEW): targeted OK, assets
1194/1194 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1147-max); 1147 CLOSED.

## 5g996. Slice 1148 results (new tooling)

RLE-encode44f778
@44f778: runs same
byte cap 3fh signed;
run1 & byte<0c0h
single literal; else
[run+0c0h,byte] packet;
ret outlen (@44f778-
44f7ca). Modelled:
sprite_fn44f778.
Tests (NEW): targeted OK, assets
1195/1195 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1148-max); 1148 CLOSED.


## 5g997. Slice 1149 results (new tooling)

RLE-decode2-44f7cc
@44f7cc: WORD packet
al<0c0h literal byte;
else run=al-0c0h rep
fill ah byte; eax=
last word kept (entry
uppers) (@44f7cc-
44f81c). Modelled:
sprite_fn44f7cc.
Tests (NEW): targeted OK, assets
1196/1196 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1149-max); 1149 CLOSED.

## 5g998. Slice 1150 results (new tooling)

LZSS-search HEAD44f820
@44f820: dst/src/end
slots; per outer iter
ebx=best search=window
while search<cursor:
limit=min(cursor-search,
end-cursor) cap 0ffh;
best>=limit exit;
matchlen>best store
pos (@44f820-44f8fa).
Modelled: sprite_fn44f820_search.
Tests (NEW): targeted OK, assets
1197/1197 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1150-max; mut-b
proved equivalent); 1150 CLOSED.

## 5g999. Slice 1151 results (new tooling)

LZSS-emit BODY44f820
@44f8fa: best<=1 lit;
best==2 both<0efh lit;
else packet [0f0h|
len&0fh, lenhi/offlo,
offhi] consumed=best;
literal >=0efh escape
[0efh,byte]; slide
window+=1000h when
diff>=1000h signed
(@44f8fa-44f9c1).
Fn44f820 COMPLETE
(s1150-1151). Modelled:
sprite_fn44f820_body.
Tests (NEW): targeted OK, assets
1198/1198 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1151-max); 1151 CLOSED.
Fn44f820 COMPLETE (s1150-1151).

## 5g1000. Slice 1152 results (new tooling)

LZSS-decode44f9c4
@44f9c4: tag==0efh
escape literal; <0efh
literal; else packet
len=(tag&0fh)|((b1&
0fh)<<4) off=(b2<<4)|
(b1>>4) copy len from
window+off overlap ok;
slide window+=1000h
at diff>=1000h; ret
dst cursor (@44f9c4-
44fa41). Modelled:
sprite_fn44f9c4.
Tests (NEW): targeted OK, assets
1199/1199 (7.6s). Falsifier VERIFIED
(mut-c proved equivalent on valid
streams); 1152 CLOSED.

## 5g1001. Checkpoint 1143-1152 (parallel full-five)

Slices 1143-1152 verified &
committed: fn44f258,
fn44f344 head+body
(COMPLETE), fn44f55c,
fn44f6c4, fn44f778,
fn44f7cc, fn44f820
search+body (COMPLETE),
fn44f9c4.
Suites (parallel, 18.2s):
assets 1199, engine 66, sdl 19,
viewer 6, blk0 17 (1307 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion, audit by owner
before any integration. Next:
fn44fa50 memset @44fa50
(1153+).

## 5g1002. Slice 1153 results (new tooling)

Fill-wrap44fa50
@44fa50: dh=dl shl8
dl=dh shl8 dl=dh chain
replicates dl x4 =
pattern; ecx=ebx call
452730 seam memset
disc; ret dst kept
(@44fa50-44fa67).
Modelled: sprite_fn44fa50.
Tests (NEW): targeted OK, assets
1200/1200 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1153-max); 1153 CLOSED.

## 5g1003. Slice 1154 results (new tooling)

Compare44fa70 @44fa70:
WORD[+2] signed swap;
diff1=movsx WORD diff,
diff2=sar16 dword diff;
diff1>0 ecx=1 else
ecx=-1/neg; dominant
diff1 -> 44fadc seam,
else 44fb44 seam; ret
kept (@44fa70-44fadb).
Modelled: sprite_fn44fa70.
Tests (NEW): targeted OK, assets
1201/1201 (7.1s). Falsifier VERIFIED
(diff-falsifier-s1154-max, equality
pin audited); 1154 CLOSED.

## 5g1004. Slice 1155 results (new tooling)

Step-iter-A44fadc
@44fadc: 44ae08 seam
interp disc; callback
[esp+14h] ax==0 ret
kept; else dec esi
(count edx) -1 ret1;
slot adj disc
(@44fadc-44fb41).
Modelled: sprite_fn44fadc.
Tests (NEW): targeted OK, assets
1202/1202 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1155-max); 1155 CLOSED.

## 5g1005. Slice 1156 results (new tooling)

Step-iter-B44fb44
@44fb44 (TWIN fn44fadc
s1155, count on ebx):
44ae08 seam disc;
callback ax==0 ret
kept; else dec ebx
-1 ret1; slot adj
disc (@44fb44-44fbb0).
Modelled: sprite_fn44fb44.
Tests (NEW): targeted OK, assets
1203/1203 (7.1s). Falsifier VERIFIED
(diff-falsifier-s1156-max, twin
grid); 1156 CLOSED.

## 5g1006. Slice 1157 results (new tooling)

Rect-intersect44fbb4
@44fbb4: WORD[+2]
signed jge swap hi
dwords; sar16 diff
movsx di push; WORD[+0]
signed max/min;
span cwde s16(ax);
44b0b0 seam rectset
ret kept (@44fbb4-
44fc14). Modelled:
sprite_fn44fbb4.
Tests (NEW): targeted OK, assets
1204/1204 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1157-max, truncation
pin audited); 1157 CLOSED.

## 5g1007. Slice 1158 results (new tooling)

Line-clip HEAD44fc18
@44fc18: 44ae30 seam
ax!=0 44b1f8 seam tail
ret kept; 44ae08 seam
ctxs disc; boundx/
boundy from rect sar;
chain1 signed bounds
reject xor ret0 else
body1 (@44fc18-44fcbf).
Modelled: sprite_fn44fc18_head.
Tests (NEW): targeted OK, assets
1205/1205 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1158-max, R2 pin
audited); 1158 CLOSED.

## 5g1008. Slice 1159 results (new tooling)

Line-clip CHAIN2-44fc18
@44fcbf: 8 signed
conditions (a0/r0,
a0/boundx, a2/r2,
sar/boundy...): any
fail -> clips @44fd0a;
all pass -> deep
@45008f (@44fcbf-
44fd0a). Modelled:
sprite_fn44fc18_chain2.
Tests (NEW): targeted OK, assets
1206/1206 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1159-max, pins
audited); 1159 CLOSED.

## 5g1009. Slice 1160 results (new tooling)

Line-clip LEFT-X44fc18
@44fd0a: a0>=r0 signed
skip; ctx sar fields
A10/C2/A14; den=
A14-C2==0 -> store0;
else idiv trunc interp
result=A10+q store
a2=ax a0=r0w
(@44fd0a-44fd7d).
Modelled: sprite_fn44fc18_clip_left_x.
Tests (NEW): targeted OK, assets
1207/1207 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1160-max, equality
pin audited); 1160 CLOSED.

## 5g1010. Slice 1161 results (new tooling)

Line-clip RIGHT-X44fc18
@44fd7d (MIRROR s1160 on
esi): b0>=r0 signed skip;
den=C2-A14==0 store0;
else idiv trunc result=
B4+q store b2=ax b0=r0
(@44fd7d-44fde6).
Modelled: sprite_fn44fc18_clip_right_x.
Tests (NEW): targeted OK, assets
1208/1208 (7.1s). Falsifier VERIFIED
(diff-falsifier-s1161-max); 1161 CLOSED.

## 5g1011. Slice 1162 results (new tooling)

Line-clip TOP-X44fc18
@44fde6: a0<=boundx
signed skip; den=
C2-A14==0 store0;
else prod=(boundx-
C2)*(A10-B4) idiv
trunc result=B4+q
store a2=ax a0=boundx
(@44fde6-44fe56).
Modelled: sprite_fn44fc18_clip_top_x.
Tests (NEW): targeted OK, assets
1209/1209 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1162-max); 1162 CLOSED.

## 5g1012. Checkpoint 1153-1162 (parallel full-five)

Slices 1153-1162 verified &
committed: fn44fa50,
fn44fa70, fn44fadc,
fn44fb44 twin, fn44fbb4,
fn44fc18 head+chain2+
clip-left-x+clip-right-x
+clip-top-x (fn in
progress, body slices
1163+ remain).
Suites (parallel, 17.9s):
assets 1209, engine 66, sdl 19,
viewer 6, blk0 17 (1317 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion, audit by owner
before any integration. Next:
clip-top-x-esi @44fe56
(1163+).

## 5g1013. Slice 1163 results (new tooling)

Line-clip TOP-X-ESI44fc18
@44fe56 (MIRROR s1162 on
esi): b0<=boundx signed
skip; den=A14-C2==0
store0; else prod=
(boundx-A14)*(B4-A10)
idiv trunc result=A10+q
store b2=ax b0=boundx
(@44fe56-44fec6).
Modelled: sprite_fn44fc18_clip_top_x_esi.
Tests (NEW): targeted OK, assets
1210/1210 (7.2s). Falsifier VERIFIED
R1 model bug (prod subtrahend A14
vs C2) fixed model+test, delta
diff-falsifier-s1163-d-max; 1163
CLOSED.

## 5g1014. Slice 1164 results (new tooling)

Line-clip Y-ECX44fc18
@44fec6: a2>=r2w signed
skip; den=A10-B4==0
store0; else prod=
(R0HI-A10)*(C2-A14)
idiv trunc result=A14+q
store a0=ax a2=r2w
(@44fec6-44ff3b).
Modelled: sprite_fn44fc18_clip_y_ecx.
Tests (NEW): targeted OK, assets
1211/1211 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1164-max); 1164 CLOSED.

## 5g1015. Slice 1165 results (new tooling)

Line-clip Y-ESI44fc18
@44ff3b (MIRROR s1164 on
esi): b2>=r2w signed
skip; den=B4-A10==0
store0; else prod=
(A14-C2)*(R0HI-B4)
idiv trunc result=C2+q
store b0=ax b2=r2w
(@44ff3b-44ffad).
Modelled: sprite_fn44fc18_clip_y_esi.
Tests (NEW): targeted OK, assets
1212/1212 (7.7s). Falsifier VERIFIED
R1 pin-gap (den0 C2=0) fixed
test-only, delta
diff-falsifier-s1165-d-max; 1165
CLOSED.

## 5g1016. Slice 1166 results (new tooling)

Line-clip BOTTOM-Y44fc18
@44ffad: sarA<=boundy
signed skip; den=B4-A10
==0 store0; else prod=
(boundy-B4)*(A14-C2)
idiv trunc result=C2+q
store a0=ax a2=boundy
(@44ffad-45000b).
Modelled: sprite_fn44fc18_clip_bottom_y_ecx.
Tests (NEW): targeted OK, assets
1213/1213 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1166-max, pins
audited); 1166 CLOSED.

## 5g1017. Slice 1167 results (new tooling)

Line-clip BOTTOM-Y-ESI
44fc18 @45000b (MIRROR
s1166 on esi): sarB<=
boundy signed skip;
den=A10-B4==0 store0;
else prod=(boundy-A10)
*(C2-A14) idiv trunc
result=A14+q store
b0=ax b2=boundy
(@45000b-450069).
Modelled: sprite_fn44fc18_clip_bottom_y_esi.
Tests (NEW): targeted OK, assets
1214/1214 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1167-max); 1167 CLOSED.

## 5g1018. Slice 1168 results (new tooling)

Line-clip FINISH44fc18
@450069: 44b1f8 seam
draw1 ax==0 WORD fail0
ret0; draw2 ax==0 WORD
fail0; else ret1
(@450069-45009b).
Fn44fc18 COMPLETE
(s1158-1168). Modelled:
sprite_fn44fc18_finish.
Tests (NEW): targeted OK, assets
1215/1215 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1168-max); 1168 CLOSED.
Fn44fc18 COMPLETE (s1158-1168).

## 5g1019. Slice 1169 results (new tooling)

Interp-helper45009c
@45009c: ebx==ecx FULL
ret0; else result=esi
+trunc(((arg-ebx)*
(edx-esi))/(ecx-ebx))
idiv ret4 (@45009c-
4500be). Modelled:
sprite_fn45009c.
Tests (NEW): targeted OK, assets
1216/1216 (7.1s). Falsifier VERIFIED
(diff-falsifier-s1169-max, WORD pin
audited); 1169 CLOSED.

## 5g1020. Slice 1170 results (new tooling)

COM-init HEAD450240
@450240: 44ab90 seam
store[4726cch]; 443208
seam store[4726c8h]
==0 FULL 44ad44 seam
jmp tail ret kept;
else [4726d4h]=0
WORD[462414h]=0
45b580 seam!=0 reporter
ret kept; vt1 [ebp+18h]
seam!=0 release disc
[4726d0h]=0 reporter
ret kept (@450240-
45031a). Modelled:
sprite_fn450240_head.
Tests (NEW): targeted OK, assets
1217/1217 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1170-max, FULL pin
audited); 1170 CLOSED.

## 5g1021. Slice 1171 results (new tooling)

COM-init BODY1-450240
@45031a: 44fa50 seam
fill disc 20B; vt2
[edx+0ch] seam FULL
!=0 release disc
[4726d0h]=0 reporter
ret kept; ==0 body2
(@45031a-450382).
Modelled: sprite_fn450240_body1.
Tests (NEW): targeted OK, assets
1218/1218 (7.5s). Falsifier VERIFIED
(diff-falsifier-s1171-max); 1171 CLOSED.

## 5g1022. Slice 1172 results (new tooling)

COM-init BODY2-450240
@450382: 44fa50 seam
fill disc; struct
build disc; vt3
[esi+38h] seam FULL
==0 WORD[462414h]=1
success ret0; else
releases disc clears
[4726d4h]/[4726d0h]
reporter ret kept
(@450382-45042c).
Fn450240 COMPLETE
(s1170-1172). Modelled:
sprite_fn450240_body2.
Tests (NEW): targeted OK, assets
1219/1219 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1172-max); 1172 CLOSED.
Fn450240 COMPLETE (s1170-1172).

## 5g1023. Checkpoint 1163-1172 (parallel full-five)

Slices 1163-1172 verified &
committed: fn44fc18
clip-top-x-esi (1163
prod-subtrahend delta-
fixed), clip-y-ecx,
clip-y-esi (1165 den0
pin delta-fixed),
clip-bottom-y-ecx,
clip-bottom-y-esi,
clip finish (fn44fc18
COMPLETE s1158-1168),
fn45009c, fn450240
head+body1+body2
(COMPLETE).
Suites (parallel, 17.9s):
assets 1219, engine 66, sdl 19,
viewer 6, blk0 17 (1327 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion, audit by owner
before any integration. Next:
fn450430 shutdown
@450430 (1173+).

## 5g1024. Slice 1173 results (new tooling)

COM-shutdown450430
@450430: [4726d4h]!=0
release disc store0;
WORD[462414h]!=0 WORD
& [4726d0h]!=0 release
store0; [4726c8h]!=0
4432dc seam store0;
WORD[4726d8h]!=0 WORD
indirect seam store0;
ret last seam kept
(@450430-4504b0).
Modelled: sprite_fn450430.
Tests (NEW): targeted OK, assets
1220/1220 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1173-max); 1173 CLOSED.

## 5g1025. Slice 1174 results (new tooling)

Draw-call4504b4
@4504b4: any entry
eax/edx/ebx FULL==0
xor eax ret0 @450560;
vt1 [eax+2ch] seam
signed<0 jl xor ret0;
else copies disc;
vt2 [eax+4ch] seam
disc; ret1
(@4504b4-450569).
Modelled: sprite_fn4504b4.
Tests (NEW): targeted OK, assets
1221/1221 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1174-max); 1174 CLOSED.

## 5g1026. Slice 1175 results (new tooling)

Create-obj HEAD45056c
@45056c: 44fa50 seam
fill disc; WORD
[462414h]==0 WORD
reporter disc xor
exit ret0; else
edi clamp signed
1..8; 44dc6c seam
alloc FULL==0
reporter disc xor
ret0; else body
(@45056c-4505f9).
Modelled: sprite_fn45056c_head.
Tests (NEW): targeted OK, assets
1222/1222 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1175-max); 1175 CLOSED.

## 5g1027. Slice 1176 results (new tooling)

Create-obj BODY1-45056c
@4505f9: 44334c seam
disc args; [esi+2ch]
=eax store; FULL==0
44dc8c seam free
disc reporter disc
xor ret0; else body2
(@4505f9-450646).
Modelled: sprite_fn45056c_body1.
Tests (NEW): targeted OK, assets
1223/1223 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1176-max); 1176 CLOSED.

## 5g1028. Slice 1177 results (new tooling)

Create-obj BODY2-45056c
@450646: struct build
disc; vt-create
[edx+0ch] seam FULL
!=0 tail; else
4504b4 seam draw
WORD!=0 [esi]=stackbuf
store; WORD==0
release seam disc
(@450646-4506df).
Modelled: sprite_fn45056c_body2.
Tests (NEW): targeted OK, assets
1224/1224 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1177-max); 1177 CLOSED.

## 5g1029. Slice 1178 results (new tooling)

Create-obj TAIL-45056c
@4506df: edi<=1 signed
skip loop; link seam
[edx+14h] FULL==0
advance esi/ebx+4;
!=0 [ebx]=0 node
store; [ebp+20h]=0
[ebp+30h]=98070510h
eax=ebp ret
(@4506df-450726).
Fn45056c COMPLETE
(s1175-1178). Modelled:
sprite_fn45056c_tail.
Tests (NEW): targeted OK, assets
1225/1225 (7.2s). Falsifier R1 pin-gap
(steps link_loop unpinned; mutant
(a) edi>=1 survived on steps only,
calls/idx equivalent via while) fixed
test-only, delta VERIFIED
(diff-falsifier-s1178-d-max); 1178
CLOSED. Fn45056c COMPLETE
(s1175-1178).

## 5g1030. Slice 1179 results (new tooling)

Create-wrap450728
@450728: ecx=[4726c8h];
eax&=0xffffh zero-
extend; ebx=edx;
edx=eax; eax=ecx;
call 45056c seam;
ret create kept
(@450728-450742).
Modelled: sprite_fn450728.
Tests (NEW): targeted OK, assets
1226/1226 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1179-max); 1179 CLOSED.

## 5g1031. Slice 1180 results (new tooling)

Destroy-obj450744
@450744: eax FULL==0
exit ret0 kept;
[eax+2ch] FULL==0
exit ret=entry kept
(cmp writes no eax,
provenance delta); else
8-field loop: [edx+
48h] seam disc +
release [edx+8] seam
disc [ebx]=0 store;
443540 seam disc;
44dc8c seam free
ret kept (@450744-
450795). Modelled:
sprite_fn450744.
Tests (NEW): targeted OK, assets
1227/1227 (7.2s). Falsifier R1 VERIFIED
but Stage-3 provenance catch: zero2c
exit ret=entry_eax (cmp writes no
eax) — model+test fixed, delta
VERIFIED (diff-falsifier-s1180-d-max);
1180 CLOSED.

## 5g1032. Slice 1181 results (new tooling)

Call-wrap450798
@450798: edx=1 ecx=0
ebx=0 eax kept entry;
call 450940 seam;
ret call kept
(@450798-4507ac).
Modelled: sprite_fn450798.
Tests (NEW): targeted OK, assets
1228/1228 (7.1s). Falsifier VERIFIED
(diff-falsifier-s1181-max); 1181 CLOSED.

## 5g1033. Slice 1182 results (new tooling)

Call-wrap2-4507b0
@4507b0: ebx=edx
ecx=0 edx=1 eax kept;
call 450940 seam;
ret call kept
(@4507b0-4507c2).
Modelled: sprite_fn4507b0.
Tests (NEW): targeted OK, assets
1229/1229 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1182-max); 1182 CLOSED.

## 5g1034. Checkpoint 1173-1182 (parallel full-five)

Slices 1173-1182 verified &
committed: fn450430
shutdown, fn4504b4 draw,
fn45056c head+body1+
body2+tail (COMPLETE;
1178 steps pin delta-
fixed), fn450728 wrap,
fn450744 destroy (1180
zero2c eax-provenance
delta-fixed: cmp writes
no eax, ret=entry),
fn450798 wrap,
fn4507b0 wrap2.
Suites (parallel, 18.7s):
assets 1229, engine 66, sdl 19,
viewer 6, blk0 17 (1337 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion, audit by owner
before any integration. Next:
fn4507c4 wrap3 @4507c4
(1183+).

## 5g1035. Slice 1183 results (new tooling)

Call-wrap3-4507c4
@4507c4: ecx=0 ebx=0
edx=0 eax kept;
call 450940 seam;
ret call kept
(@4507c4-4507d5).
Modelled: sprite_fn4507c4.
Tests (NEW): targeted OK, assets
1230/1230 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1183-max); 1183 CLOSED.

## 5g1036. Slice 1184 results (new tooling)

Lookup-LOOP HEAD4507d8
@4507d8: eax FULL==0
reporter seam ret
kept; 450940 seam
FULL!=0 ret kept;
==0 WORD[462414h]
gate ebx0=f20/0;
loop-entry @45081f
(@4507d8-45081f).
Modelled: sprite_fn4507d8_head.
Tests (NEW): targeted OK, assets
1231/1231 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1184-max); 1184 CLOSED.

## 5g1037. Slice 1185 results (new tooling)

Lookup-LOOP BODY4507d8
@45081f: edx=ebx
eax=esi call 450a40
seam; ax WORD!=0
loop; ax==0 xor
ret0 (@45081f-
450833). Fn4507d8
COMPLETE (s1184-1185).
Modelled: sprite_fn4507d8_body.
Tests (NEW): targeted OK, assets
1232/1232 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1185-max); 1185 CLOSED.
Fn4507d8 COMPLETE (s1184-1185).

## 5g1038. Slice 1186 results (new tooling)

Call-wrap4-450834
@450834: ebx=edx
ecx=0 edx=0 eax kept;
call 450940 seam;
ret call kept
(@450834-450843).
Modelled: sprite_fn450834.
Tests (NEW): targeted OK, assets
1233/1233 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1186-max); 1186 CLOSED.

## 5g1039. Slice 1187 results (new tooling)

Ring-scan HEAD450844
@450844: ebx=[eax+
20h] start; 8-ring:
ebx++ wrap>=8 signed
to 0; field FULL==0
next; vt24 [eax+24h]
seam BYTE out&5!=0
next else found
store edi<8 (@450844-
450896). Modelled:
sprite_fn450844_head.
Tests (NEW): targeted OK, assets
1234/1234 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1187-max); 1187 CLOSED.

## 5g1040. Slice 1188 results (new tooling)

Ring-scan BODY450844
@450896: found!=0 skip
phase2 zero-ring scan
(f20+1 wrap, count8);
nonzero field slots
overwrite idx/ptr;
common vt24 seam
BYTE&2 je done;
vt50 seam!=0 clear;
4504b4 seam WORD==0
clear; [ebp+20h]=idx
ret=ptr (@450896-
45093d). Fn450844
COMPLETE (s1187-1188).
Modelled: sprite_fn450844_body.
Tests (NEW): targeted OK, assets
1235/1235 (7.5s). Falsifier VERIFIED
(diff-falsifier-s1188-max); 1188 CLOSED.
Fn450844 COMPLETE (s1187-1188).

## 5g1041. Slice 1189 results (new tooling)

Lookup-USE450940
@450940: WORD==0
xor ret0; eax FULL
==0 reporter seam
ret kept; 450844
seam==0 reporter2
ret kept; flag=
(edx WORD!=0);
vt30 [ecx+30h] seam
signed<0 reporter2
ret kept; ebx floor
-10000 clamp signed;
vt3c seam disc xor
ret0 (@450940-
4509be). Modelled:
sprite_fn450940.
Tests (NEW): targeted OK, assets
1236/1236 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1189-max); 1189 CLOSED.

## 5g1042. Slice 1190 results (new tooling)

Release-all4509c0
@4509c0: WORD==0 exit
ret=entry kept; eax
FULL==0 exit ret
entry; 8-field loop
vt48 seam disc +
vt34 seam disc;
ret=last vt34/entry
(@4509c0-4509fa).
Modelled: sprite_fn4509c0.
Tests (NEW): targeted OK, assets
1237/1237 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1190-max); 1190 CLOSED.

## 5g1043. Slice 1191 results (new tooling)

Field-call4509fc
@4509fc: WORD==0 exit
ret=entry kept; eax
FULL==0 exit ret0;
ebx floor -10000
clamp signed; field
[eax+edx*4] vt3c
[edx+3ch] seam ret
kept (@4509fc-
450a23). Modelled:
sprite_fn4509fc.
Tests (NEW): targeted OK, assets
1238/1238 (7.1s). Falsifier VERIFIED
(diff-falsifier-s1191-max); 1191 CLOSED.

## 5g1044. Slice 1192 results (new tooling)

Field-call2-450a24
@450a24: WORD==0 exit
ret=entry kept; eax
FULL==0 exit ret0;
field [eax+edx*4]
vt40 [edx+40h] seam
ret kept (@450a24-
450a3e). Modelled:
sprite_fn450a24.
Tests (NEW): targeted OK, assets
1239/1239 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1192-max); 1192 CLOSED.

## 5g1045. Checkpoint 1183-1192 (parallel full-five)

Slices 1183-1192 verified &
committed: fn4507c4 wrap3,
fn4507d8 head+body
(COMPLETE), fn450834
wrap4, fn450844 ring
head+body (COMPLETE),
fn450940 lookup-use,
fn4509c0 release-all,
fn4509fc field-call,
fn450a24 field-call2.
Suites (parallel, 18.0s):
assets 1239, engine 66, sdl 19,
viewer 6, blk0 17 (1347 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion, audit by owner
before any integration. Next:
fn450a40 field-test
@450a40 (1193+).

## 5g1046. Slice 1193 results (new tooling)

Field-test450a40
@450a40: WORD==0 xor
ret0; eax FULL==0
xor; field idx*4
FULL==0 xor; vt24
[edx+24h] seam
FULL!=0 xor; BYTE
&5==0 xor else
ret1 (@450a40-
450a81). Modelled:
sprite_fn450a40.
Tests (NEW): targeted OK, assets
1240/1240 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1193-max); 1193 CLOSED.

## 5g1047. Slice 1194 results (new tooling)

Scale-div450a84
@450a84: vt14 seam
disc; ecx=WORD out
zero-ext * dword out
imul divisor;
eax=1000*f28
(shl/sub/shl/add/
shl chain) div
UNSIGNED ecx;
div0=#DE trap
(@450a84-450aca).
Modelled: sprite_fn450a84.
Tests (NEW): targeted OK, assets
1241/1241 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1194-max); 1194 CLOSED.

## 5g1048. Slice 1195 results (new tooling)

Global-call450acc
@450acc: WORD==0 exit
ret=entry kept;
eax floor -10000
clamp then >0 xor0
signed; push arg;
[4726d4h] vt3c
[ebx+3ch] seam ret
kept (@450acc-
450afb). Modelled:
sprite_fn450acc.
Tests (NEW): targeted OK, assets
1242/1242 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1195-max); 1195 CLOSED.

## 5g1049. Slice 1196 results (new tooling)

Global-get450afc
@450afc: WORD==0 xor
ret0; else vt18
[ebx+18h] seam on
[4726d4h] out-slot;
ret=out dword
(@450afc-450b27).
Modelled: sprite_fn450afc.
Tests (NEW): targeted OK, assets
1243/1243 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1196-max); 1196 CLOSED.

## 5g1050. Slice 1197 results (new tooling)

F20-getter450b28
@450b28: eax FULL==0
xor ret0; WORD==0
xor ret0; else
eax=[eax+20h] ret
(@450b28-450b3c).
Modelled: sprite_fn450b28.
Tests (NEW): targeted OK, assets
1244/1244 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1197-max); 1197 CLOSED.

## 5g1051. Slice 1198 results (new tooling)

Field-release450b40
@450b40: WORD==0 exit
ret=entry; eax FULL
==0 exit; edx signed
range [0,8) checked;
field FULL==0 exit
entry; vt48 seam
disc vt34 seam ret
kept (@450b40-
450b79). Modelled:
sprite_fn450b40.
Tests (NEW): targeted OK, assets
1245/1245 (7.5s). Falsifier VERIFIED
(diff-falsifier-s1198-max); 1198 CLOSED.

## 5g1052. Slice 1199 results (new tooling)

Validate HEAD450b7c
@450b7c: eax FULL==0
xor exit; [eax+30h]
!=98070510h xor;
f20 signed>=8 xor;
f24/f2c/f28 FULL==0
xor; vt2c [edx+2ch]
seam FULL!=0 xor;
else body (@450b7c-
450c23). Modelled:
sprite_fn450b7c_head.
Tests (NEW): targeted OK, assets
1246/1246 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1199-max); 1199 CLOSED.

## 5g1053. Slice 1200 results (new tooling)

Validate BODY450b7c
@450c23: n=min_u(f28,
16); repz cmpsb
f24str vs buf;
equal eax0 hit:
vt4c [edx+4ch] seam
disc ret1; unequal
delayloop xor ret0
(@450c23-450c8e).
Fn450b7c COMPLETE
(s1199-1200). Modelled:
sprite_fn450b7c_body.
Tests (NEW): targeted OK, assets
1247/1247 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1200-max); 1200 CLOSED.
Fn450b7c COMPLETE (s1199-1200).

## 5g1054. Slice 1201 results (new tooling)

Create2 HEAD450c90
@450c90: WORD==0 xor
exit0; eax FULL==0
xor; 44dc20 seam
alloc FULL==0 exit0
kept; 44fa50 seam
fill disc; WORD
stores ebx&1/ebx&2;
4513a4 seam FULL!=0
free disc xor ret0;
else body (@450c90-
450d19). Modelled:
sprite_fn450c90_head.
Tests (NEW): targeted OK, assets
1248/1248 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1201-max); 1201 CLOSED.

## 5g1055. Slice 1202 results (new tooling)

Create2 BODY1-450c90
@450d19: WORD[obj]==1
WORD else cleanupA
seams disc frees xor
ret0; mainpath disc
calls; 473120 seam
FULL!=0 cleanupB
frees xor ret0; else
body2 (@450d19-
450dcd). Modelled:
sprite_fn450c90_body1.
Tests (NEW): targeted OK, assets
1249/1249 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1202-max); 1202 CLOSED.

## 5g1056. Checkpoint 1193-1202 (parallel full-five)

Slices 1193-1202 verified &
committed: fn450a40
field-test, fn450a84
scale-div, fn450acc
global-call, fn450afc
global-get, fn450b28
f20-getter, fn450b40
field-release, fn450b7c
validate head+body
(COMPLETE), fn450c90
create2 head+body1
(fn in progress).
Suites (parallel, 18.0s):
assets 1249, engine 66, sdl 19,
viewer 6, blk0 17 (1357 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion, audit by owner
before any integration. Next:
fn450c90 body2 @450dcd
(1203+).

## 5g1057. Slice 1203 results (new tooling)

Create2 BODY2-450c90
@450dcd: v1=3*f4*word
(lea/sub/imul);
v2=v1>>2 logical;
divisor=(v2&
FFFF0000h)|word
partial bx; div
unsigned; rem!=0
store4c=v2+(word-
rem); store48=
store4c<<2; fill/
indirect disc; vt
[edx+0ch] seam!=0
cleanupC xor ret0
(@450dcd-450eb8).
Modelled: sprite_fn450c90_body2.
Tests (NEW): targeted OK, assets
1250/1250 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1203-max, sar pin
audited); 1203 CLOSED.

## 5g1058. Slice 1204 results (new tooling)

Create2 BODY3-450c90
@450eb8: vt3c seam
disc; vt0 [ebx] seam
FULL==0 unlock disc
[edi+6ah]=98070511h
451200 seam disc
ret=obj; !=0
cleanupD frees xor
ret0 (@450eb8-
450f45). Fn450c90
COMPLETE (s1201-1204).
Modelled: sprite_fn450c90_body3.
Tests (NEW): targeted OK, assets
1251/1251 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1204-max); 1204 CLOSED.
Fn450c90 COMPLETE (s1201-1204).

## 5g1059. Slice 1205 results (new tooling)

Destroy2-450f48
@450f48: WORD==0 exit
ret=entry; eax FULL
==0 exit; [473214h]
seam disc f38;
timer [47321ch] seam
!=102h [4731bch] disc
[ebx+3ch]=0 store;
WORD f5c!=0 vt48
seam disc store0;
f66 indirect seam
disc; WORD f62==0
early exit last-seam;
else frees/releases
disc 44dc8c seam
ret kept (@450f48-
45103c). Modelled:
sprite_fn450f48.
Tests (NEW): targeted OK, assets
1252/1252 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1205-max); 1205 CLOSED.

## 5g1060. Slice 1206 results (new tooling)

Start2-451040
@451040: WORD==0 exit
ret=entry; eax FULL
==0 exit; [eax+66h]
=edx store; WORD
f5c==0 4516c0 seam
FULL!=0 exit ret seam
kept; else lock/vt34/
vt30 disc flag=f60
stores 5eh=0/5ch=1
ret unlock seam kept
(@451040-4510bc).
Modelled: sprite_fn451040.
Tests (NEW): targeted OK, assets
1253/1253 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1206-max); 1206 CLOSED.

## 5g1061. Slice 1207 results (new tooling)

Stop2-4510c0
@4510c0: WORD==0 exit
ret=entry; eax FULL
==0 exit; WORD
[eax+5ch]=0 store;
lock disc vt48 [eax
+48h] seam disc
unlock seam ret kept
(@4510c0-4510fd).
Modelled: sprite_fn4510c0.
Tests (NEW): targeted OK, assets
1254/1254 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1207-max); 1207 CLOSED.

## 5g1062. Slice 1208 results (new tooling)

Start3-451100
@451100: WORD==0 exit
ret=entry; eax FULL
==0 exit; WORD
[eax+5ch]=1 store;
lock disc flag=f60
WORD!=0 vt30 seam
disc unlock seam
ret kept (@451100-
451154). Modelled:
sprite_fn451100.
Tests (NEW): targeted OK, assets
1255/1255 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1208-max); 1208 CLOSED.

## 5g1063. Slice 1209 results (new tooling)

Dispatch451158
@451158: WORD==0 exit
ret=entry; eax FULL
==0 exit; esi=edx
signed<0 kept else
esi=0; esi<=-2000
4510c0 seam disc;
else WORD f5c==0
451100 seam disc;
tail lock/vt3c/
unlock disc ret
unlock kept
(@451158-4511b7).
Modelled: sprite_fn451158.
Tests (NEW): targeted OK, assets
1256/1256 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1209-max); 1209 CLOSED.

## 5g1064. Slice 1210 results (new tooling)

Global-get2-4511b8
@4511b8: WORD==0 xor
ret0; eax FULL==0
xor; else lock disc
vt18 [edx+18h] seam
out-slot; unlock disc
ret=out dword
(@4511b8-4511ff).
Modelled: sprite_fn4511b8.
Tests (NEW): targeted OK, assets
1257/1257 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1210-max); 1210 CLOSED.

## 5g1065. Slice 1211 results (new tooling)

Big HEAD451200
@451200: lock seam
disc; vt2c [edx+2ch]
seam FULL!=0 unlock
disc jmp tail
@45139a; ==0 body
(@451200-451251).
Modelled: sprite_fn451200_head.
Tests (NEW): targeted OK, assets
1258/1258 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1211-max); 1211 CLOSED.

## 5g1066. Slice 1212 results (new tooling)

Big BODY1A-451200
@451251: unlock disc;
451588 seam upper
outs; lo>=hi unsigned
jae tail; WORD
f60!=0 loop path;
lo<f4c unsigned
WORD[ebp+64h]=1
store; WORD f0e==8
dl80 else dl0 fill
44fa50 disc tail
(@451251-4512ca).
Modelled: sprite_fn451200_body1a.
Tests (NEW): targeted OK, assets
1259/1259 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1212-max); 1212 CLOSED.

## 5g1067. Checkpoint 1203-1212 (parallel full-five)

Slices 1203-1212 verified &
committed: fn450c90 body2+
body3 (COMPLETE), fn450f48
destroy2, fn451040 start2,
fn4510c0 stop2, fn451100
start3, fn451158 dispatch,
fn4511b8 global-get2,
fn451200 head+body1a
(fn in progress).
Suites (parallel, 18.4s):
assets 1259, engine 66, sdl 19,
viewer 6, blk0 17 (1367 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion, audit by owner
before any integration. Next:
fn451200 loop @4512ca
(1213+).

## 5g1068. Slice 1213 results (new tooling)

Big BODY1B-loop451200
@4512ca: lo>=hi unsigned
jae tail; loop:
473130h/473120h seam
disc data store;
451588 seam disc;
esi+=new_lo cmp
new_hi unsigned jb
loop (@4512ca-
451343). Modelled:
sprite_fn451200_body1b.
Tests (NEW): targeted OK, assets
1260/1260 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1213-max); 1213 CLOSED.

## 5g1069. Slice 1214 results (new tooling)

Big TAIL451200
@451343: lock/vt4c/
unlock seams disc;
esi=f50+out_hi;
[ebp+50h]=esi;
esi>=f48 unsigned
jb skip: store50=
esi-f48 wrapped;
[ebp+54h]/[58h]=0;
ret=out_hi kept
(@451343-4513a3).
Fn451200 COMPLETE
(s1211-1214). Modelled:
sprite_fn451200_tail.
Tests (NEW): targeted OK, assets
1261/1261 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1214-max); 1214 CLOSED.
Fn451200 COMPLETE (s1211-1214).

## 5g1070. Slice 1215 results (new tooling)

WAV-HEAD4513a4
@4513a4: open seam
FULL==0 esi=-1 exit;
read1 seam FULL!=0
exit ret=seam;
RIFF/WAVE magic
DWORDs mismatch
esi=-1; read2 fmt
seam FULL!=0 exit;
fmtsize<10h unsigned
esi=-1; read3 seam
!=10h esi=-1; else
body (@4513a4-
451469). Modelled:
sprite_fn4513a4_head.
Tests (NEW): targeted OK, assets
1262/1262 (7.5s). Falsifier R1 VERIFIED
but signed-fmtsize mutant survived
shipped pins (probe-killed only);
unsigned pin added test-only, delta
VERIFIED (diff-falsifier-s1215-d-max);
1215 CLOSED.

## 5g1071. Slice 1216 results (new tooling)

WAV-BODY4513a4
@451469: WORD type==1
extra=0 else read2b
seam!=2 cleanup -1;
alloc [4731ech] seam
FULL==0 cleanup -1;
WORD[esi+10h]=extra
word store; extra
WORD!=0 readextra
seam!=extra cleanup
-1; final [473118h]
seam==0 success
out1=file ret0 else
cleanup ret=seam
(@451469-451551).
Fn4513a4 COMPLETE
(s1215-1216). Modelled:
sprite_fn4513a4_body.
Tests (NEW): targeted OK, assets
1263/1263 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1216-max, WORD pin
audited); 1216 CLOSED.
Fn4513a4 COMPLETE (s1215-1216).

## 5g1072. Slice 1217 results (new tooling)

Seek-write451554
@451554: [473130h]
seam disc; [esi]=
61746164h data
store disc;
[473120h] seam
last ret kept
(@451554-451585).
Modelled: sprite_fn451554.
Tests (NEW): targeted OK, assets
1264/1264 (7.5s). Falsifier VERIFIED
(diff-falsifier-s1217-max); 1217 CLOSED.

## 5g1073. Slice 1218 results (new tooling)

Upper-fill451588
@451588: [473124h] seek
seam!=0 ret1; ebp=
min_u(arg,cursor)
store cursor-=ebp;
loop lo!=hi copy
chunk=min(hi-lo,
ebp-ebx) unsigned;
lo==hi refill
[473114h] seam!=0
ret seam; stay -1
ret4; tail final
[473134h] seam!=0
ret seam else
[out]=ebp ret0
(@451588-451682).
Modelled: sprite_fn451588.
Tests (NEW): targeted OK, assets
1265/1265 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1218-max); 1218 CLOSED.

## 5g1074. Slice 1219 results (new tooling)

Triple-create HEAD4516c0
@4516c0: create1 seam
[ebx+30h] store FULL
==0 cleanup seam disc
jmp exitbody;
create2 [ebx+34h]
FULL==0 cleanup ret
kept inline; create3
[ebx+38h] FULL==0
cleanup ret kept;
else body (@4516c0-
451734). Modelled:
sprite_fn4516c0_head.
Tests (NEW): targeted OK, assets
1266/1266 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1219-max); 1219 CLOSED.

## 5g1075. Slice 1220 results (new tooling)

Triple-create BODY4516c0
@451734: slots build
f4c/c1 multiples
slot6=4f4c-1 slot8=-1
slot9=c2; create4
seam [4731c4h]
[ebx+3ch] store FULL
==0 ret0 edi; vt
[esi+0ch] seam arg5
FULL==0 ret0 else
frees disc stores0
ret=vt; fail1 entry
ret=cleanup kept
(@451734-4517fb).
Fn4516c0 COMPLETE
(s1219-1220). Modelled:
sprite_fn4516c0_body.
Tests (NEW): targeted OK, assets
1267/1267 (7.7s). Falsifier R1 DEFECT
slots[7]=c1 not None (final-iter
write) — model+test fixed, delta
VERIFIED (diff-falsifier-s1220-d-max);
1220 CLOSED. Fn4516c0 COMPLETE
(s1219-1220).

## 5g1076. Slice 1221 results (new tooling)

Callback HEAD4517fc
@4517fc: wait seam
[473218h] FULL==2
exit early; ==-1
error seams disc
exit; else lock/vt
outs/unlock disc;
delta unsigned
out10>=f58 ? out10-
f58 : f48-f58+out10;
[54]+=delta [58]=
out10; wait0 body1
wait1 path-ada else
path-b49 (@4517fc-
4518cb). Modelled:
sprite_fn4517fc_head.
Tests (NEW): targeted OK, assets
1268/1268 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1221-max); 1221 CLOSED.

## 5g1077. Slice 1222 results (new tooling)

Callback BODY1-4517fc
@4518cb: WORD f64!=0
path64; vt2c seam
FULL!=0 unlock ret
seam exit2; upper
451588 seam outs
lo>=hi unsigned
tailpart; WORD
f60!=0 loop jb;
else WORD[64h]=1
store f0e==8 dl80
fill disc tailpart
(@4518cb-4519e8).
Modelled: sprite_fn4517fc_body1.
Tests (NEW): targeted OK, assets
1269/1269 (7.3s). Falsifier R1 DEFECT
f64 pin non-discriminating (0x10001
WORD==FULL); pins fixed test-only
(f64=0x10000, f0e=0x10008), delta
VERIFIED (diff-falsifier-s1222-d-max);
1222 CLOSED.

## 5g1078. Checkpoint 1213-1222 (parallel full-five)

Slices 1213-1222 verified &
committed: fn451200 loop+
tail (COMPLETE; 1220
slot7 delta-fixed),
fn4513a4 wav head+body
(COMPLETE; 1215 fmtsize
pin delta-fixed), fn451554
seek-write, fn451588
upper-fill, fn4516c0
head+body (COMPLETE),
fn4517fc callback head+
body1 (fn in progress;
1222 pin delta-fixed).
Suites (parallel, 18.3s):
assets 1269, engine 66, sdl 19,
viewer 6, blk0 17 (1377 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion, audit by owner
before any integration. Next:
fn4517fc tailpart @4519e8
(1223+).

## 5g1079. Slice 1223 results (new tooling)

Callback TAILPART4517fc
@4519e8: vt4c seam
disc unlock disc;
esi=f50+out_hi;
[ebp+50h]=esi;
esi>=f48 unsigned
jb done-b49:
store50=esi-f48
wrapped (@4519e8-
451a2e). Modelled:
sprite_fn4517fc_tailpart.
Tests (NEW): targeted OK, assets
1270/1270 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1223-max, high-bit pin
audited); 1223 CLOSED.

## 5g1080. Slice 1224 results (new tooling)

Callback PATH64-4517fc
@451a2e: lock/vt2c
seams disc fill dl
f0e==8; vt4c/unlock
seams disc;
f20v>f4c unsigned
&& diff<=f54
store5e; else
f54>=f20v store5e
(@451a2e-451ada).
Modelled: sprite_fn4517fc_path64.
Tests (NEW): targeted OK, assets
1271/1271 (7.3s). Falsifier R1 DEFECT
jbe boundary unpinned (jb mutant
survived shipped pins, probe-killed);
pin (100,100,50) added test-only,
delta VERIFIED
(diff-falsifier-s1224-d-max); 1224
CLOSED.

## 5g1081. Slice 1225 results (new tooling)

Callback PATHADA+EXITS
@451ada: lock disc;
WORD f5c==0 unlock;
else WORD[5eh]=1
store vt48/frees
seams disc stores0;
unlock; @451b49
WORD f5e==1
450f48 destroy seam
disc frees disc
xor ret0 else
loopback head
(@451ada-451baa).
Fn4517fc COMPLETE
(s1221-1225). Modelled:
sprite_fn4517fc_pathada.
Tests (NEW): targeted OK, assets
1272/1272 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1225-max); 1225 CLOSED.
Fn4517fc COMPLETE (s1221-1225).

## 5g1082. Slice 1226 results (new tooling)

Magic-check451bb0
@451bb0: eax FULL==0
xor ret0; [eax+6ah]
!=98070511h xor
ret0; else ret1
(@451bb0-451bc8).
Modelled: sprite_fn451bb0.
Tests (NEW): targeted OK, assets
1273/1273 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1226-max); 1226 CLOSED.

## 5g1083. Slice 1227 results (new tooling)

Global-call451bc9
@451bc9: stackarg
slot setup disc;
eax=46244ah global
call 455fd5 seam
ret call kept
(@451bc9-451bea).
Modelled: sprite_fn451bc9.
Tests (NEW): targeted OK, assets
1274/1274 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1227-max); 1227 CLOSED.

## 5g1084. Slice 1228 results (new tooling)

Gate-call451beb
@451beb: eax FULL!=0
jne far @455c0c tail;
else 456066 seam disc
xor ret0 (@451beb-
451bfb). Modelled:
sprite_fn451beb.
Tests (NEW): targeted OK, assets
1275/1275 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1228-max); 1228 CLOSED.

## 5g1085. Slice 1229 results (new tooling)

Stream HEAD451bfb
@451bfb: [4626b8h]
seam disc; BYTE
f0c&1==0 45514d seam
disc [0ch]|=20h
store [4626bch]
seam disc xor
ret0; else body
(@451bfb-451c37).
Modelled: sprite_fn451bfb_head.
Tests (NEW): targeted OK, assets
1276/1276 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1229-max); 1229 CLOSED.

## 5g1086. Slice 1230 results (new tooling)

Stream BODY1-451bfb
@451c37: prod=imul
ebx*edx FULL==0
glob2 seam disc
ret0; f8==0 4560a6
seam disc; BYTE
f0c&40h!=0 loopcopy
else direct (@451c37-
451c71). Modelled:
sprite_fn451bfb_body1.
Tests (NEW): targeted OK, assets
1277/1277 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1230-max); 1230 CLOSED.

## 5g1087. Slice 1231 results (new tooling)

Stream LOOPCOPY451bfb
@451c71: avail!=0
chunk=min unsigned;
rem==0 finish;
rem>=f14 unsigned
or f0d&4 refillblock
45611d seam -1/0
eof disc finish
else advance loop;
else 45569f seam
==0 finish else
copyhead (@451c71-
451d6b). Modelled:
sprite_fn451bfb_loopcopy.
Tests (NEW): targeted OK, assets
1278/1278 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1231-max); 1231 CLOSED.

## 5g1088. Slice 1232 results (new tooling)

Stream DIRECT+FINISH
@451d6b: ebx+=edx once
fixed endptr (delta:
not recomputed);
avail==0 45569f seam
==0 finish; consume
byte dec avail wrap;
CR avail0 seam==0
finish else peek;
byte==1Ah ctrlz
finish; store total++
edx==ebx count finish
(total==prod);
finish glob2 disc div
unsigned total/divisor
(@451d6b-451df9).
Fn451bfb COMPLETE
(s1229-1232). Modelled:
sprite_fn451bfb_directfinish.
Tests (NEW): targeted OK, assets
1279/1279 (7.2s). Falsifier R1 DEFECTS:
ebx-recompute model wrong (add once
@451d6f, back-edge @451d71) fixed
model+test; signed-div pin-gap fixed
test-only (divisor 0xFFFFFFFF pin);
delta VERIFIED (diff-falsifier-s1232-d-max);
1232 CLOSED.

## 5g1089. Slice 1233 results (new tooling)

Round-stub451dfa
@451dfa: push eax
fstcw/fwait disc;
push cw copy
BYTE[esp+1]=1fh;
fldcw/frndint/
fldcw restore disc;
ret eax=entry kept
(@451dfa-451e16).
Modelled: sprite_fn451dfa.
Tests (NEW): targeted OK, assets
1280/1280 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1233-max); 1233 CLOSED.

## 5g1090. Checkpoint 1224-1233 (parallel full-five)

Slices 1224-1233 verified &
committed: fn4517fc path64
(1224 jbe pin delta-fixed),
fn4517fc pathada+exits
(COMPLETE), fn451bb0
magic-check, fn451bc9
global-call, fn451beb
gate-call, fn451bfb
stream head+body1+
loopcopy+directfinish
(COMPLETE; 1232 ebx
endptr delta-fixed),
fn451dfa round-stub.
Suites (parallel, 18.4s):
assets 1280, engine 66, sdl 19,
viewer 6, blk0 17 (1380 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion, audit by owner
before any integration. Next:
fn451e20 clone-alloc
@451e20 (1234+).

## 5g1091. Slice 1234 results (new tooling)

Clone-alloc451e20
@451e20: cx=WORD
count zero-ext;
size=(word<<2)+2;
44dc20 seam alloc;
copy disc; ret alloc
kept (@451e20-
451e56). Modelled:
sprite_fn451e20.
Tests (NEW): targeted OK, assets
1281/1281 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1234-max); 1234 CLOSED.

## 5g1092. Slice 1235 results (new tooling)

Rect-union451e58
@451e58: 44b0b0 seam
rectset disc init;
loop count WORD
unsigned: ex<minx
signed16 expand
x1+=minx-ex;
ey<miny expand y1;
ex>=y1+x0 signed
x1=ex-x0+1 WORD;
ey>=x1f+y0 fresh
y1=ey-y0+1
(@451e58-451f1b).
Modelled: sprite_fn451e58.
Tests (NEW): targeted OK, assets
1282/1282 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1235-max); 1235 CLOSED.

## 5g1093. Slice 1236 results (new tooling)

Elem-apply451f1c
@451f1c: WORD count
unsigned<3 xor
ret0; else loop
44afe4 seam disc
per elem 1..count-1;
ret=array kept
(@451f1c-451f60).
Modelled: sprite_fn451f1c.
Tests (NEW): targeted OK, assets
1283/1283 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1236-max); 1236 CLOSED.

## 5g1094. Slice 1237 results (new tooling)

Clone-insert451f64
@451f64: size=count*
4+10 alloc seam
44dc20 FULL==0
exit ret0 kept;
else copy disc;
elem clear disc;
WORD[count]=count+1
store wrap;
ret alloc kept
(@451f64-452019).
Modelled: sprite_fn451f64.
Tests (NEW): targeted OK, assets
1284/1284 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1237-max); 1237 CLOSED.

## 5g1095. Slice 1238 results (new tooling)

Clone-remove45201c
@45201c: size=count*
4+2 alloc seam
44dc20 FULL==0
exit ret0 kept;
else copy prefix/
tail shift disc;
WORD[count]=count-1
store wrap; ret
alloc kept
(@45201c-4520b6).
Modelled: sprite_fn45201c.
Tests (NEW): targeted OK, assets
1285/1285 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1238-max); 1238 CLOSED.

## 5g1096. Slice 1239 results (new tooling)

Raster-hit4520b8
@4520b8: lap loop
count>lap signed;
idx_a sequence
count-1,0,1..;
ebx=(ebx+1)%count
idiv-rem; base+=4;
A/W/B sar loads;
eax==edx skip;
flow gates Thi;
edx==Thi flag
setl/setg equal
else skip; interp
imul/idiv trunc;
Ahi+q>Tlo hits++;
exit flag hits&1
(@4520b8-4521f4).
Modelled: sprite_fn4520b8.
Tests (NEW): targeted OK, assets
1286/1286 (7.7s). Falsifier R1 DEFECT
ebx%count rotation unpinned at flag
gate; wrapped-ebx pin added
test-only, delta VERIFIED
(diff-falsifier-s1239-d-max); 1239
CLOSED.

## 5g1097. Slice 1240 results (new tooling)

Stream2 HEAD4521f5
@4521f5: BYTE f0c&2
==0 set20 store
disc ret0; prod
imul FULL==0 ret0;
f8==0 4560a6 disc;
flags30=f0cd&30h
store f0c&CFh;
&40h loopcopy
else direct
(@4521f5-452272).
Modelled: sprite_fn4521f5_head.
Tests (NEW): targeted OK, assets
1287/1287 (7.1s). Falsifier VERIFIED
(diff-falsifier-s1240-max, neg-prod pin
audited); 1240 CLOSED.

## 5g1098. Slice 1241 results (new tooling)

Stream2 LOOPCOPY4521f5
@452272: avail==0 &&
rem>=f14 unsigned
refillblock 45623b
seam -1/0 eof set20
advance wrap;
else chunk=min
(f14-avail,rem)
unsigned copy;
advance total/rem;
rem==0 or f0c&20h
tailpart (@452272-
45234d). Modelled:
sprite_fn4521f5_loopcopy.
Tests (NEW): targeted OK, assets
1288/1288 (7.7s). Falsifier R1 DEFECT
chunk min->max mutant survived
(telescoping totals); loop_calls
asserted test-only, delta VERIFIED
(diff-falsifier-s1241-d-max); 1241
CLOSED.

## 5g1099. Slice 1242 results (new tooling)

Stream2 DIRECT+FINISH
@45234d: f0d&4 edi
flag store (f0d&FA)|1;
loop byte disc
4562e1 seam; f0c&30
exitcheck; total++
prod==total exit;
edi store (f0d&FA)|4;
f0c&20 total reset;
f0cdword|=flags30;
div unsigned
(@45234d-4523da).
Fn4521f5 COMPLETE
(s1240-1242). Modelled:
sprite_fn4521f5_directfinish.
Tests (NEW): targeted OK, assets
1289/1289 (7.6s). Falsifier VERIFIED
(reset20-drop mutant proved
EQUIVALENT: total>0 requires
f0c&30==0 throughout loop, so
f0c&20 finish-reset can only fire
at total==0 where it is a no-op —
1150/1152 precedent); 1242 CLOSED.
Fn4521f5 COMPLETE (s1240-1242).

## 5g1100. Slice 1243 results (new tooling)

Atoi4523db
@4523db: skip while
ctype[(b+1)&FF]&2;
sign +/-, digits
ctype&20: ebx=
ebx*10+b-30h;
cl==2dh neg;
ret ebx (@4523db-
452447). Modelled:
sprite_fn4523db.
Tests (NEW): targeted OK, assets
1290/1290 (7.1s). Falsifier VERIFIED
(diff-falsifier-s1243-max); 1243 CLOSED.

## 5g1101. Checkpoint 1234-1243 (parallel full-five)

Slices 1234-1243 verified &
committed: fn451e20
clone-alloc, fn451e58
rect-union, fn451f1c
elem-apply, fn451f64
clone-insert, fn45201c
clone-remove, fn4520b8
raster-hit (1239 ebxrot
pin delta-fixed), fn4521f5
stream2 head+loopcopy
(1241 chunk-pin delta-
fixed)+directfinish
(COMPLETE; 1242 reset20
equivalence noted),
fn4523db atoi.
Suites (parallel, 18.2s):
assets 1290, engine 66, sdl 19,
viewer 6, blk0 17 (1390 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion, audit by owner
before any integration. Next:
fn452448 tolower32
@452448 (1244+).

## 5g1102. Slice 1244 results (new tooling)

Tolower32-452448
@452448: eax signed
<41h or >5ah ret
entry; else +20h
(@452448-452455).
Modelled: sprite_fn452448.
Tests (NEW): targeted OK, assets
1291/1291 (7.7s). Falsifier VERIFIED
(signed/unsigned mutant proved
equivalent by exhaustive 2^32 probe);
1244 CLOSED.

## 5g1103. Slice 1245 results (new tooling)

Strnicmp452456
@452456: count==0
ret0; lower both
bytes; differ ret
zext diff; both
NUL ret0; dec count
loop (@452456-
4524a9). Modelled:
sprite_fn452456.
Tests (NEW): targeted OK, assets
1292/1292 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1245-max); 1245 CLOSED.

## 5g1104. Slice 1246 results (new tooling)

Rectclip HEAD4524b2
@4524b2: slots from
edx/x0/y1 signed32
arith (sq/-d/dx/y1
sums); flag&1
44add0+cb seam
WORD==0 exit
(@4524b2-452537).
Modelled: sprite_fn4524b2_head.
Tests (NEW): targeted OK, assets
1293/1293 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1246-max); 1246 CLOSED.

## 5g1105. Slice 1247 results (new tooling)

Rectclip BODY4524b2
@452537: flag bits
1/80/8/10/2/40/4/20
44add0+cb WORD==0
exit ret cb; slot
updates Bresenham
counter/limit signed
jle loop; exit ret1
(@452537-4526ad).
Fn4524b2 COMPLETE
(s1246-1247). Modelled:
sprite_fn4524b2_body.
Tests (NEW): targeted OK, assets
1294/1294 (7.7s). Falsifier VERIFIED
but cb WORD->FULL mutant survived
shipped pins (probe-killed); WORD
pin added test-only, delta VERIFIED
(diff-falsifier-s1247-d-max)); 1247
CLOSED. Fn4524b2 COMPLETE (s1246-1247).

## 5g1106. Slice 1248 results (new tooling)

Format-copy4526b0
@4526b0: fmt seam
45b57ah FULL==0
disc xor ret0;
dst FULL==0 key
4563a4 seam==0
disc xor ret0;
len>cap unsigned
disc xor ret0;
else copy disc
ret dst/key kept
(@4526b0-452727).
Modelled: sprite_fn4526b0.
Tests (NEW): targeted OK, assets
1295/1295 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1248-max); 1248 CLOSED.

## 5g1107. Slice 1249 results (new tooling)

Memset452730
@452730: cnt==0 ret
dst; head byte loop
cmp==dl break;
align ror stores;
dwordpart subfn
@452767 align32/
groups/early cmp
tail bytes dl/dh/dl
(@452730-452760).
Modelled: sprite_fn452730.
Tests (NEW): targeted OK, assets
1296/1296 (7.7s). Falsifier R1 DEFECTS:
head cmp REDONE delta-1: cmp is
flag-dead entirely (test overwrites
ZF) — loop is test/dec-driven only;
subfn cmp dead (dec-driven exit);
model+docstring fixed, first-equal
pin added; delta-2 VERIFIED
(diff-falsifier-s1249-d2-max); 1249
CLOSED.

## 5g1108. Slice 1250 results (new tooling)

Strstr HEAD4527d3
@4527d3: needle0==0
ret haystack;
needle1!=0 general
body; else single-
char scan found/notfound
(@4527d3-45280d).
Modelled: sprite_fn4527d3_head.
Tests (NEW): targeted OK, assets
1297/1297 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1250-max); 1250 CLOSED.

## 5g1109. Slice 1251 results (new tooling)

Strstr BODY4527d3
@45280d: haylen/
needlelen scasb;
loop rem<needlelen
unsigned jb exit0;
find cand scasb;
repz cmpsb equal
found ret cand;
else cand+1 loop
(@45280d-452889).
Fn4527d3 COMPLETE
(s1250-1251). Modelled:
sprite_fn4527d3_body.
Tests (NEW): targeted OK, assets
1298/1298 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1251-max); 1251 CLOSED.
Fn4527d3 COMPLETE (s1250-1251).

## 5g1110. Slice 1252 results (new tooling)

Datetime-unpack452891
@452891: 45b502 seam
timefill disc;
WORD stores zero-ext:
[14h]=w0-76ch,
[10h]=w2-1, [0ch]=w6,
[8]=w8 [4]=w10
[20h]=-1 [0]=w12;
ret w14 (@452891-
4528f5). Modelled:
sprite_fn452891.
Tests (NEW): targeted OK, assets
1299/1299 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1252-max); 1252 CLOSED.

## 5g1111. Slice 1253 results (new tooling)

Mktime HEAD4528f6
@4528f6: idiv12 trunc
disc first pass;
year<F4FB7EA1h signed
fail -1; year+=q;
rem<0 year-- rem+=12
loop; year<0 fail -1;
else body (@4528f6-
452949). Modelled:
sprite_fn4528f6_head.
Tests (NEW): targeted OK, assets
1300/1300 (7.2s). Falsifier VERIFIED
(floor-div mutant proved equivalent;
year_adj s32-wrap added per Stage-3
probe + extreme pin), delta VERIFIED
(diff-falsifier-s1253-d-max)); 1253
CLOSED.

## 5g1112. Slice 1254 results (new tooling)

Mktime BODY1-4528f6
@452949: leap seam
456493 table select;
days=365y+(y+3)/4
sar+cumday;
edi=f0c+days-1-(y!=0);
secs=f0+60*(f4+60*f8);
neg adjust +86400
loops; tz1 add;
f20>0 tz2 sub;
tailpart (@452949-
4529f9). Modelled:
sprite_fn4528f6_body1.
Tests (NEW): targeted OK, assets
1301/1301 (7.7s). Falsifier VERIFIED
((y+3) s32-wrap fix per Stage-3 +
extreme pin), delta VERIFIED
(diff-falsifier-s1254-d-max)); 1254
CLOSED.

## 5g1113. Slice 1255 results (new tooling)

Mktime TAILPART4528f6
@4529f9: edi<63deh
signed fail -1;
edi==63deh secs-=86400
tz1<=0 or secs<0 fail;
else ret secs;
edi>63deh secs+=
86400*(edi-63dfh)
(@4529f9-452a49).
Fn4528f6 COMPLETE
(s1253-1255). Modelled:
sprite_fn4528f6_tailpart.
Tests (NEW): targeted OK, assets
1302/1302 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1255-max); 1255 CLOSED.
Fn4528f6 COMPLETE (s1253-1255).

## 5g1114. Checkpoint 1244-1255 (parallel full-five)

Slices 1244-1255 verified &
committed: fn452448
tolower32, fn452456
strnicmp, fn4524b2
rectclip head+body
(COMPLETE), fn4526b0
format-copy, fn452730
memset (1249 cmp-dead
delta2-fixed), fn4527d3
strstr head+body
(COMPLETE), fn452891
datetime-unpack,
fn4528f6 mktime
head+body1+tailpart
(COMPLETE; 1253 s32wrap
delta-fixed, 1254 y+3
wrap delta-fixed). 12-
slice window (delta
cycles slipped cadence).
Suites (parallel, 18.3s):
assets 1302, engine 66, sdl 19,
viewer 6, blk0 17 (1402 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion, audit by owner
before any integration. Next:
fn452a4a seamtowrap
@452a4a (1256+).

## 5g1115. Slice 1256 results (new tooling)

Seamwrap452a4a
@452a4a: call
[4626b4h] seam;
add eax,0dah 218;
ret (@452a4a-
452a55). Modelled:
sprite_fn452a4a.
Tests (NEW): targeted OK, assets
1303/1303 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1256-max); 1256 CLOSED.

## 5g1116. Slice 1257 results (new tooling)

Global-get452a56
@452a56: mov eax,
[4726e4h] global;
ret (@452a56-
452a5b). Modelled:
sprite_fn452a56.
Tests (NEW): targeted OK, assets
1304/1304 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1257-max); 1257 CLOSED.

## 5g1117. Slice 1258 results (new tooling)

Init452a66
@452a66: 4578f0 seam
FULL==0 && arg0!=0
fail ret0; else
seams disc stores;
quote/ws scan disc;
[462804h]=scanend;
arg0!=0 second
454472 store;
ver unpack stores;
ret1 (@452a66-
452b8c). Modelled:
sprite_fn452a66.
Tests (NEW): targeted OK, assets
1305/1305 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1258-max); 1258 CLOSED.

## 5g1118. Slice 1259 results (new tooling)

Init2-452b8d
@452b8d: seam chain
disc (45b4de/
452a66 init/
457539/[4626f4h]);
fs:8 seam store disc;
457bc4 seam last
ret kept (@452b8d-
452bd2). Modelled:
sprite_fn452b8d.
Tests (NEW): targeted OK, assets
1306/1306 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1259-max); 1259 CLOSED.

## 5g1119. Slice 1260 results (new tooling)

Init3-452bd3
@452bd3: ebx=eax;
457577 seam disc;
edx=FFh eax=0
457c0f seam disc;
[4626f0h] seam disc;
push ebx 45b4fc
seam last; NO ret
@452bf1: FALL-THROUGH
into fn452bf2 prologue
@452bf2 (e8 5B), eax=last
kept as next input.
Modelled:
sprite_fn452bd3.
Tests (NEW): targeted OK, assets
1307/1307 (7.7s). Falsifier DEFECT
(fall-through, model bug x doc/branch);
delta VERIFIED
(diff-falsifier-s1260-d-max)); 1260
CLOSED (fall-through segment).

## 5g1120. Slice 1261 results (new tooling)

Gate452bf2
@452bf2: 456b6e seam
disc; tz1/deref args
4568da seam disc;
4565e7 seam FULL==0
skip else 4568da
disc; ret entry-edx
(@452bf2-452c42).
Fall-through entry from
fn452bd3 lands here.
Modelled: sprite_fn452bf2.
Tests (NEW): targeted OK, assets
1308/1308 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1261-max); 1261 CLOSED.

## 5g1121. Slice 1262 results (new tooling)

Wrap452c43
@452c43: ebx=eax;
[4626b4h] seam;
edx=seam+14h eax=ebx
call 452bf2 (1261)
ret=entry-edx kept
(@452c43-452c59).
Modelled: sprite_fn452c43.
Tests (NEW): targeted OK, assets
1309/1309 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1262-max); 1262 CLOSED.

## 5g1122. Slice 1263 results (new tooling)

Digits2-452c5a
@452c5a: cdq idiv 10
TRUNC signed;
q/rem bytes+30h
stores [ebx+edx],
[+1]; ret dst
(@452c5a-452c8c).
Modelled: sprite_fn452c5a.
Tests (NEW): targeted OK, assets
1310/1310 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1263-max); 1263 CLOSED.

## 5g1123. Slice 1264 results (new tooling)

Datetime-fmt452c8d
@452c8d: name bytes
45dfc0/c7/ce+f18,
45df9c/a8/b4+f10;
digits2 x4 (1263);
[8]==30h ->20h;
idiv100 f14 TRUNC,
q+13h dig2, r dig2;
[18h]=0ah ret dst
(@452c8d-452d79).
Modelled: sprite_fn452c8d.
Tests (NEW): targeted OK, assets
1311/1311 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1264-max); 1264 CLOSED.

## 5g1124. Slice 1265 results (new tooling)

Compose452d7a
@452d7a: ebx=edx;
edx=esp buf;
call 452bf2 (1261)
disc eax=buf threaded;
edx=ebx call 452c8d
(1264) ret dst kept
(@452d7a-452d92).
Modelled: sprite_fn452d7a.
Tests (NEW): targeted OK, assets
1312/1312 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1265-max); 1265 CLOSED.

## 5g1125. Checkpoint 1256-1265 (parallel full-five)

Slices 1256-1265 verified &
committed: fn452a4a
seamwrap, fn452a56
global-get, fn452a66
init (1258), fn452b8d
init2 (1259), fn452bd3
init3 FALL-THROUGH
(1260 delta-fixed: no ret
@452bf1, into fn452bf2),
fn452bf2 gate (1261),
fn452c43 wrap (1262),
fn452c5a digits2 (1263),
fn452c8d datetime-fmt
(1264), fn452d7a compose
(1265). Suites (parallel,
18.3s): assets 1312, engine 66,
sdl 19, viewer 6, blk0 17
(1420 total) OK. Integration
pause remains owner-direction:
draft plan in SEPARATE file at
slicing completion. Next:
fn452d93 wrap2 @452d93
(1266+).

## 5g1126. Slice 1266 results (new tooling)

Wrap2-452d93
@452d93: call 452c43
(1262) disc-thread;
[4626b4h] seam;
edx=seam+38h eax=ebx
call 452c8d (1264)
ret=entry-edx kept
(@452d93-452dae).
Modelled: sprite_fn452d93.
Tests (NEW): targeted OK, assets
1313/1313 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1266-max); 1266 CLOSED.

## 5g1127. Slice 1267 results (new tooling)

Stackwrap452daf
@452daf: push ebx/edx
sub4; eax=&arg2
ebx=esp edx=arg1
[esp]=&arg2 eax=arg0
call 455fd5 seam
args disc; ret seam
kept (@452daf-452dcf).
Modelled: sprite_fn452daf.
Tests (NEW): targeted OK, assets
1314/1314 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1267-max); 1267 CLOSED.

## 5g1128. Slice 1268 results (new tooling)

Regstore452dd0
@452dd0: edx=45dab0h
eax=462774h call
44ab90 seam;
[4726fch]=eax store;
xor eax ret0
(@452dd0-452de8).
Modelled: sprite_fn452dd0.
Tests (NEW): targeted OK, assets
1315/1315 (7.5s). Falsifier VERIFIED
(diff-falsifier-s1268-max); 1268 CLOSED.

## 5g1129. Slice 1269 results (new tooling)

Dispatch452de9
@452de9: WORD[4627a4h]
==0 init store+call
452dd0 disc; byte0:
'a' ret0; 'r' 452e58
seam ret; 'w'+'f'
edx7d00 else edx0
4530d4 seam ret;
else reporter44abe0
disc ret0 shared
(@452de9-452e53).
Modelled: sprite_fn452de9.
Tests (NEW): targeted OK, assets
1316/1316 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1269-max); 1269 CLOSED.

## 5g1130. Slice 1270 results (new tooling)

Zerostub452e54
@452e54: xor eax,eax;
ret; nop pad
(@452e57). Modelled:
sprite_fn452e54.
Tests (NEW): targeted OK, assets
1317/1317 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1270-max); 1270 CLOSED.

## 5g1131. Slice 1271 results (new tooling)

LoadHEAD452e58
@452e58: 453af0 seam
obj==0 reporter1
ret0; 44e02e seam
[obj]=res ==0
reporter2715 ret0;
44dc20 alloc
[obj+28h] ==0
reporter2710+44ec90
disc ret0; [obj+38h]
BYTE=1; 451bfb seam
!=1 or hdr!=BLK0
cleanup+reporter2717
ret0 else body1
(@452e58-452f3e).
Modelled: sprite_fn452e58_head.
Tests (NEW): targeted OK, assets
1318/1318 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1271-max); 1271 CLOSED.

## 5g1132. Slice 1272 results (new tooling)

LoadBODY1-452e58
@452f3e: ebx=[esp+6]
hdr6 FULL==0 je
body3 @45301d;
4554ac seam disc;
451bfb seam2 !=1
cleanup453214 +
reporter2717 ret0;
==1 je body2entry
@453004 (@452f3e-
452f9e). Modelled:
sprite_fn452e58_body1.
Tests (NEW): targeted OK, assets
1319/1319 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1272-max); 1272 CLOSED.

## 5g1133. Slice 1273 results (new tooling)

LoadBODY2-452e58
@453004: cmp [esi+1ch]
0 ja loop unsigned
else eax=esi ret;
loop 451bfb !=1
fail2; 44e310 ax==0
WORD fail2 (453214+
reporter2717 ret0);
dec [esi+1ch]-=0ah
cmp0 ja loop else
ret obj (@452f9e-
45301c loop+exits).
Modelled: sprite_fn452e58_body2.
Tests (NEW): targeted OK, assets
1320/1320 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1273-max); 1273 CLOSED.

## 5g1134. Slice 1274 results (new tooling)

LoadBODY3-452e58
@45301d loop: 451bfb
!=1 fail3 (453214+
reporter2717 ret0);
magic==20444e45h
END je done ret obj;
455cf6 seam disc;
44e310 ax==0 WORD
fail4 reporter2710
ret0; else 4554ac
disc loop (@45301d-
4530cf). Fn452e58
COMPLETE (s1271-1274).
Modelled: sprite_fn452e58_body3.
Tests (NEW): targeted OK, assets
1321/1321 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1274-max); 1274 CLOSED.
Fn452e58 COMPLETE (s1271-1274).

## 5g1135. Slice 1275 results (new tooling)

SaveHEAD4530d4
@4530d4: 453af0 seam
obj==0 reporter1
ret0; 44e02e seam
[obj]=res ==0
reporter2715 ret0;
edi(mode)!=0:
457c5e seam !=0
reporter5 ret0;
44dc6c calloc
[obj+2ch] ==0
reporter2710+44ec90
disc ret0;
[obj+38h] BYTE=2;
4521f5 stream2 !=1
cleanup453214+rep2716
ret0 else ret obj
(@4530d4-453211).
Modelled: sprite_fn4530d4.
Tests (NEW): targeted OK, assets
1322/1322 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1275-max); 1275 CLOSED.

## 5g1136. Checkpoint 1266-1275 (parallel full-five)

Slices 1266-1275 verified &
committed: fn452d93
wrap2 (1266), fn452daf
stackwrap (1267),
fn452dd0 regstore
(1268), fn452de9 dispatch
(1269), fn452e54
zerostub (1270),
fn452e58 load head+
body1+body2+body3
(1271-1274 COMPLETE),
fn4530d4 save-head
(1275). Suites (parallel,
18.5s): assets 1322, engine 66,
sdl 19, viewer 6, blk0 17
(1430 total) OK. Integration
pause remains owner-direction:
draft plan in SEPARATE file at
slicing completion. Next:
fn453214 cleanup @453214
(1276+).

## 5g1137. Slice 1276 results (new tooling)

Cleanup453214
@453214: ah=f38 test3
==0 xor ret0 early;
bit1 clear teardown;
f2c!=0 453acc ax +
453784 DATA seam
edi=(full!=0);
mid 453898 DIR seam
edi setne; node loop
453930 seam edi
setne until set/end;
4539a8 seam; END
453784 seam; tail
4521f5 !=1 edi=1;
teardown frees disc
stores28/2c/38=0;
edi==0 xor ret0 clean
else reporter2716
ret=seam dirty
(@453214-4533a5).
Modelled: sprite_fn453214.
Tests (NEW): targeted OK, assets
1323/1323 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1276-max); 1276 CLOSED.

## 5g1138. Slice 1277 results (new tooling)

Read1-4533a8
@4533a8: 4535bc seam
FULL!=0 xor ret0;
451bfb seam read
eax!=[obj+1ch] FULL
reporter2717 +
BYTE[obj+38h]|=10h
store ret0; else
out1=f1c out2w=f22w
ret f28 (@4533a8-
45340c ret4).
Modelled: sprite_fn4533a8.
Tests (NEW): targeted OK, assets
1324/1324 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1277-max); 1277 CLOSED.

## 5g1139. Slice 1278 results (new tooling)

Read2-453410
@453410: 4535bc seam
FULL==0 body else
44ad44 seam ret kept;
body [obj+30h]=f1c
[ecx]=f1c out1;
WORD out2=f22w;
BYTE[obj+38h]|=8;
xor ret0 (@453410-
453445 ret4).
Modelled: sprite_fn453410.
Tests (NEW): targeted OK, assets
1325/1325 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1278-max); 1278 CLOSED.

## 5g1140. Slice 1279 results (new tooling)

Seekread453448
@453448: f38&8==0
reporter3 ret0;
else req=min_u(ebx,
f30); [obj+30h]=
f30-req store;
new==0 BYTE[f38]
&=f7h store;
451bfb seam ret kept
(@453448-453492).
Modelled: sprite_fn453448.
Tests (NEW): targeted OK, assets
1326/1326 (7.5s). Falsifier VERIFIED
(diff-falsifier-s1279-max); 1279 CLOSED.

## 5g1141. Slice 1280 results (new tooling)

Seekadd453494
@453494: f38&8==0
reporter3 xor ret0;
else [obj+30h]=f30+
edx store; neg disc;
4554ac seam disc;
xor ret0 both paths
(@453494-4534cc).
Modelled: sprite_fn453494.
Tests (NEW): targeted OK, assets
1327/1327 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1280-max); 1280 CLOSED.

## 5g1142. Slice 1281 results (new tooling)

Flushgate4534d0
@4534d0: eax==0 or
f38&1==0 or f38&10h
!=0 or f0c==0 ->
reporter4 disc-args
ret=seam kept;
else 4554ac disc;
[obj+30h]=0 store;
xor ret0 (@4534d0-
45351b).
Modelled: sprite_fn4534d0.
Tests (NEW): targeted OK, assets
1328/1328 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1281-max); 1281 CLOSED.

## 5g1143. Slice 1282 results (new tooling)

Read3-45351c
@45351c: eax==0 or
f38&1==0 or f38&10h
!=0 -> reporter3
ret=seam kept;
f30!=0 flush disc;
451bfb !=1 readfail
BYTE[f38]|=10h store
ret=reporter seam;
else stores30/outA
outB/outC, BYTE|=8,
xor ret0 (@45351c-
4535ba). Modelled:
sprite_fn45351c.
Tests (NEW): targeted OK, assets
1329/1329 (7.5s). Falsifier VERIFIED
(diff-falsifier-s1282-max); 1282 CLOSED.

## 5g1144. Slice 1283 results (new tooling)

Findread4535bc
@4535bc: f38&1==0 or
f38&10h!=0 reporter3
ret=seam kept;
node search key FULL
+ bx WORD; miss
453b2c disc+reporter2
ret=seam kept; hit
4554ac disc; 451bfb
!=1 readfail BYTE|=10h
ret=reporter seam;
==1 xor ret0 (@4535bc-
453670). Modelled:
sprite_fn4535bc.
Tests (NEW): targeted OK, assets
1330/1330 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1283-max); 1283 CLOSED.

## 5g1145. Slice 1284 results (new tooling)

Contains453674
@453674: f38&1==0 or
f38&10h!=0 reporter3
xor ret0; else node
search key FULL +
bx WORD: hit eax=1
miss xor ret0
(@453674-4536bd).
Modelled: sprite_fn453674.
Tests (NEW): targeted OK, assets
1331/1331 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1284-max); 1284 CLOSED.

## 5g1146. Slice 1285 results (new tooling)

Findfirst4536be
@4536be: f38&10h!=0
reporter3 ret=seam;
else key-only search
FULL: hit outw=word
[obj+34h]=node ord,
xor ret0; miss
[obj+34h]=0 +
453b2c disc+reporter2
ret=seam kept
(@4536be-453727).
Modelled: sprite_fn4536be.
Tests (NEW): targeted OK, assets
1332/1332 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1285-max); 1285 CLOSED.

## 5g1147. Checkpoint 1276-1285 (parallel full-five)

Slices 1276-1285 verified &
committed: fn453214
cleanup (1276), fn4533a8
read1 (1277), fn453410
read2 (1278), fn453448
seekread (1279), fn453494
seekadd (1280), fn4534d0
flushgate (1281), fn45351c
read3 (1282), fn4535bc
findread (1283), fn453674
contains (1284), fn4536be
find-first (1285). Suites
(parallel, 18.0s): assets 1332,
engine 66, sdl 19, viewer 6,
blk0 17 (1440 total) OK.
Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion. Next: fn453728
find-next @453728 (1286+).

## 5g1148. Slice 1286 results (new tooling)

Findnext453728
@453728: f38&10h!=0
reporter3 ret=seam;
else cursor=[obj+34h]
==0 or next==0
reporter2718 ret=seam;
key FULL search from
cursor.next: hit
outw=word [obj+34h]
=node ord xor ret0;
miss reporter2718
ret=seam (@453728-
453782). Modelled:
sprite_fn453728.
Tests (NEW): targeted OK, assets
1333/1333 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1286-max); 1286 CLOSED.

## 5g1149. Slice 1287 results (new tooling)

Writechunk453784
@453784: f38&2==0 or
f38&10h!=0 reporter3
ret=seam kept;
453a40 seam FULL!=0
44ad44 seam ret kept;
hdr local stores disc;
4521f5 w1 !=1
BYTE[f38]|=10h ret=reporter
seam; 453a98 disc;
edi==0/arg2==0 xor
ret0; w2 cmp eax,edi
!= writefail2 BYTE|=10h
ret=reporter (@453784-
453895 ret8).
Modelled: sprite_fn453784.
Tests (NEW): targeted OK, assets
1334/1334 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1287-max); 1287 CLOSED.

## 5g1150. Slice 1288 results (new tooling)

Dirchunk453898
@453898: f38&2==0 or
f38&14h!=0 reporter3
ret=seam kept;
453a40 seam FULL!=0
44ad44 seam ret kept;
else 455cf6 seam store
[4726f8h]; globals:
[4726e8h]=chunkid,
[4726ech]=[4726f2h]=0,
WORD[4726f0h]=bx;
453a98 disc;
BYTE[f38]|=4 store;
xor ret0 (@453898-
45392f). Modelled:
sprite_fn453898.
Tests (NEW): targeted OK, assets
1335/1335 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1288-max); 1288 CLOSED.

## 5g1151. Slice 1289 results (new tooling)

Chunkadd453930
@453930: f38&4==0 or
f38&10h!=0 reporter3
ret=seam kept;
4521f5 seam eax!=edi
FULL: BYTE[f38]|=10h +
reporter2716 ret=seam;
==: [4726ech]+=edi,
WORD[4726f2h]++ WORD
stores; xor ret0
(@453930-4539a6).
Modelled: sprite_fn453930.
Tests (NEW): targeted OK, assets
1336/1336 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1289-max); 1289 CLOSED.

## 5g1152. Slice 1290 results (new tooling)

Dirwrite4539a8
@4539a8: f38&4==0 or
f38&10h!=0 reporter3
ret=seam kept;
455cf6/4554ac disc;
4521f5 !=1: BYTE|=10h
reporter2716 ret=seam;
==1: 4554ac disc;
BYTE[f38]&=fbh store
xor ret0 (@4539a8-
453a3f). Modelled:
sprite_fn4539a8.
Tests (NEW): targeted OK, assets
1337/1337 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1290-max); 1290 CLOSED.

## 5g1153. Slice 1291 results (new tooling)

Chunkcreate453a40
@453a40: chunk==DIR
20524944h xor ret0;
44e3b0 seam ==0:
BYTE[f38]|=10h store
reporter2710 ret=seam;
found node: node0=
chunkid, node4w=bx,
node6=455cf6 seam;
xor ret0 (@453a40-
453a95). Modelled:
sprite_fn453a40.
Tests (NEW): targeted OK, assets
1338/1338 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1291-max); 1291 CLOSED.

## 5g1154. Slice 1292 results (new tooling)

Slotfind453a98
@453a98: f2c==0 or chunk
==DATA54414449h exit
ret obj; else slot
loop64: ==chunk exit
ret buf+4i; ==0 store
slot ret buf+4i;
exhaust ret buf+256
(@453a98-453ac9).
Modelled: sprite_fn453a98.
Tests (NEW): targeted OK, assets
1339/1339 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1292-max); 1292 CLOSED.

## 5g1155. Slice 1293 results (new tooling)

Slotcount453acc
@453acc: f2c==0 xor
ret0; else count
nonempty slots until
0 slot or cap 40h:
cmp ax,40h jb loop
ret count (@453acc-
453aef). Modelled:
sprite_fn453acc.
Tests (NEW): targeted OK, assets
1340/1340 (7.7s). Falsifier DEFECT pin-gap
(cap63 boundary pin added), delta
VERIFIED (diff-falsifier-s1293-d-max));
1293 CLOSED.

## 5g1156. Slice 1294 results (new tooling)

Freeslot453af0
@453af0: dl=flag[472738h]
slot0 test3 free ->
472700h; else scan
stride 3ah cmp 1d0h
jge none xor ret0;
first (flag&3)==0
ret 472700h+off
(@453af0-453b1d).
Modelled: sprite_fn453af0.
Tests (NEW): targeted OK, assets
1341/1341 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1294-max); 1294 CLOSED.

## 5g1157. Slice 1295 results (new tooling)

Flagtest453b20
@453b20: test BYTE
[obj+38h] f38,10h;
setne al; xor ah,ah;
ret (entry&ffff0000h)
|al (@453b20-453b29).
Modelled: sprite_fn453b20.
Tests (NEW): targeted OK, assets
1342/1342 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1295-max); 1295 CLOSED.

## 5g1158. Checkpoint 1286-1295 (parallel full-five)

Slices 1286-1295 verified &
committed: fn453728
find-next (1286), fn453784
write-chunk (1287), fn453898
dirchunk-head (1288),
fn453930 chunk-add (1289),
fn4539a8 dirwrite (1290),
fn453a40 chunk-create
(1291), fn453a98 slot-find
(1292), fn453acc slotcount
(1293 cap63 pin delta-fixed),
fn453af0 freeslot (1294),
fn453b20 flagtest (1295).
Suites (parallel, 18.5s):
assets 1342, engine 66, sdl 19,
viewer 6, blk0 17 (1450 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion. Next: fn453b2c
hexname @453b2c (1296+).

## 5g1159. Slice 1296 results (new tooling)

Hexname453b2c
@453b2c: [esp]=eax val;
copy 4 LE bytes ->
[4728d0h] glob;
BYTE[4728d4h]=0;
ret 4728d0h (@453b2c-
453b5e). Modelled:
sprite_fn453b2c.
Tests (NEW): targeted OK, assets
1343/1343 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1296-max); 1296 CLOSED.

## 5g1160. Slice 1297 results (new tooling)

Findflag453b60
@453b60: eax+=4 disc;
44e9a8 seam; test ax
WORD setne al;
xor ah,ah; ret
(seam&ffff0000h)|al
(@453b60-453b70).
Modelled: sprite_fn453b60.
Tests (NEW): targeted OK, assets
1344/1344 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1297-max); 1297 CLOSED.

## 5g1161. Slice 1298 results (new tooling)

Memmove453b71
@453b71: ecx=ebx count;
cmp edx,eax je end
(dst==src no-op);
jae forward src>=dst
U; edi=edx+ebx cmp
edi,eax jbe forward
end<=dst; else
backward desc bytes
(WORD shr/adc + BYTE
tail); forward DWORD
shr2 + BYTE&3 asc;
ret dst (@453b71-
453bbd). Modelled:
sprite_fn453b71.
Tests (NEW): targeted OK, assets
1345/1345 (7.4s). Falsifier DEFECT pin-gap
(copy-path ret asserts added), delta
VERIFIED (diff-falsifier-s1298-d-max));
1298 CLOSED.

## 5g1162. Slice 1299 results (new tooling)

Getc453bbe
@453bbe: ebx=[obj+8]
cursor; edx=zx BYTE
[ebx] FULL==0 (byte
0) eof: BYTE[obj+
10h]|=2 store ret -1;
else [obj+8]=ebx+1
store ret byte zx
(@453bbe-453be6).
Modelled: sprite_fn453bbe.
Tests (NEW): targeted OK, assets
1346/1346 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1299-max); 1299 CLOSED.

## 5g1163. Slice 1300 results (new tooling)

Cursordec453be7
@453be7: dec DWORD
[edx+8] f8 store;
ret entry eax kept
(@453be7-453bea).
Modelled: sprite_fn453be7.
Tests (NEW): targeted OK, assets
1347/1347 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1300-max); 1300 CLOSED.

## 5g1164. Slice 1301 results (new tooling)

Streaminit453beb
@453beb: ecx=453bbeh
getc fnptr, esi=
453be7h dec fnptr;
[esp+8]=eax obj;
eax=esp [esp]=getc
[esp+4]=dec disc
vtable local;
call 457ce6 seam;
ret seam kept FULL
(@453beb-453c11).
Modelled: sprite_fn453beb.
Tests (NEW): targeted OK, assets
1348/1348 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1301-max); 1301 CLOSED.

## 5g1165. Slice 1302 results (new tooling)

Stackwrap2-453c12
@453c12: push ebx/edx
sub4; eax=&arg2
ebx=esp edx=arg1
[esp]=&arg2 eax=arg0
call 453beb (1301)
seam args disc;
ret seam kept FULL
(@453c12-453c32).
Modelled: sprite_fn453c12.
Tests (NEW): targeted OK, assets
1349/1349 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1302-max); 1302 CLOSED.

## 5g1166. Slice 1303 results (new tooling)

Trimscan453c33
@453c33: eax==0 ->
[4626b4h] seam f10
==0 xor ret0; else
458908 fill disc;
scan: byte==0 xor
ret0; masked test
esp[b>>3]&mask8[b&7]
==0 found; phase2:
byte0 glob10=0 ret
base; masked term
BYTE=0 glob10=ptr+1
ret base (@453c33-
453cd6). Modelled:
sprite_fn453c33.
Tests (NEW): targeted OK, assets
1350/1350 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1303-max); 1303 CLOSED.

## 5g1167. Slice 1304 results (new tooling)

Strcasecmp453cd7
@453cd7: fold A-Z +20h
both bytes (zx cmp
41h/5ah signed==U);
fold!= or both NUL
exit diff=fold1-fold2
FULL (@453cd7-
453d1d). Modelled:
sprite_fn453cd7.
Tests (NEW): targeted OK, assets
1351/1351 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1304-max); 1304 CLOSED.

## 5g1168. Slice 1305 results (new tooling)

Toupper453d1e
@453d1e: cmp eax,61h jl
ret SIGNED; cmp eax
7ah jg ret SIGNED;
eax-=20h ret
(@453d1e-453d2b).
Modelled: sprite_fn453d1e.
Tests (NEW): targeted OK, assets
1352/1352 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1305-max); 1305 CLOSED.

## 5g1169. Checkpoint 1296-1305 (parallel full-five)

Slices 1296-1305 verified &
committed: fn453b2c hexname
(1296), fn453b60 findflag
(1297), fn453b71 memmove
(1298 ret-pin delta-fixed),
fn453bbe getc (1299),
fn453be7 cursordec (1300),
fn453beb streaminit (1301),
fn453c12 stackwrap2 (1302),
fn453c33 trimscan (1303),
fn453cd7 strcasecmp (1304),
fn453d1e toupper (1305).
Suites (parallel, 18.3s):
assets 1352, engine 66, sdl 19,
viewer 6, blk0 17 (1460 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion. Next: fn453d2c
atoi2 @453d2c (1306+).

## 5g1170. Slice 1306 results (new tooling)

Atoi2-453d2c TWIN of
fn4523db (1243): streams
instruction-identical
(address-stripped diff
empty). Mask2 lead
skip, sign +/- consume,
mask32 digit loop
ebx=ebx*10+b-30h;
cl==45 neg; ret ebx
(@453d2c-453d98).
Modelled: sprite_fn453d2c.
Tests (NEW): targeted OK, assets
1353/1353 (7.5s). Falsifier VERIFIED
(diff-falsifier-s1306-max twin-grid);
1306 CLOSED.

## 5g1171. Slice 1307 results (new tooling)

StrtodHEAD453d99 TWIN
of strtod_parse_head_
453d99 (623): frame,
WS skip {9-13,32},
sign, mantissa scan
(dot/digit/dh|30h
sig buf cap 11h,
frac count), exp scan
(e/E last, 3e8 cap,
neg), endptr rules
(@453d99-453ebc).
Modelled: sprite_fn453d99_head.
Tests (NEW): targeted OK, assets
1354/1354 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1307-max twin-grid);
pin-gap discriminators added, delta
VERIFIED (diff-falsifier-s1307-d-max));
1307 CLOSED.

## 5g1172. Slice 1308 results (new tooling)

StrtodTAIL453d99 TWIN
of strtod_scale_tail_
453ebc (624): esi=
exp-frac; sigcount cap
11h adjust; strip
trailing zeros (esi++);
cnt0 zero-result;
4589d6 conv seam;
rng=esi+cnt-1 >134h
overflow inf+errno;
<-308 underflow0;
else 458ab3 scale seam,
neg fchs (@453ebc-
453f8b). Modelled:
sprite_fn453d99_tail.
Fn453d99 COMPLETE
(s1307-1308 twins).
Tests (NEW): targeted OK, assets
1355/1355 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1308-max twin-grid);
rng308/309 pins added, delta
VERIFIED (diff-falsifier-s1308-d-max));
1308 CLOSED. Fn453d99 COMPLETE
(s1307-1308 twins).

## 5g1173. Slice 1309 results (new tooling)

Fn453f8c
@453f8c: edx FULL==0
xor ret0; else dead
retest, edx=eax entry,
455172 seam disc;
edx==7bh/ceh/b7h
eax=1/9/7 jmp shared;
edx<=13h U table
[edx+4627a5h] sar18h;
shared: 45514d disc,
eax=0ffffffffh ret
(@453f8c-453fe7).
Modelled: sprite_fn453f8c.
Tests (NEW): targeted OK, assets
1356/1356 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1309-max); 1309 CLOSED.

## 5g1174. Slice 1310 results (new tooling)

Fn453fe8 wrapper
@453fe8: push ecx/edx;
45b4d8 seam eax key;
call 453f97 FALLTHRU
into fn453f8c (1309)
body skipping edx==0
test: consts/table
subpaths disc; shared
neg1 ret ALWAYS
(@453fe8-453ff6).
Modelled: sprite_fn453fe8.
Tests (NEW): targeted OK, assets
1357/1357 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1310-max); WORD-mask
pin-gap pins added, delta
VERIFIED (diff-falsifier-s1310-d-max));
1310 CLOSED.

## 5g1175. Slice 1311 results (new tooling)

Fn453ff7 tailgate
@453ff7: eax FULL!=0
ret eax KEPT; else
push 45dac0h/462464h,
452daf (1267) disc,
jmp 458bd0 TAIL:
ret seam KEPT FULL
(@453ff7-454015).
Modelled: sprite_fn453ff7.
Tests (NEW): targeted OK, assets
1358/1358 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1311-max); 1311 CLOSED.

## 5g1176. Slice 1312 results (new tooling)

Fn454020 init
@454020: edx=45daech
eax=4627f4h; 44ab90
seam KEPT; edx=1;
[4728e8h]=eax store;
WORD[4627f0h]=1 store;
ret seam FULL
(@454020-454042).
Modelled: sprite_fn454020.
Tests (NEW): targeted OK, assets
1359/1359 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1312-max); 1312 CLOSED.

## 5g1177. Slice 1313 results (new tooling)

Allocinit454044
@454044: edx=eax;
WORD[4627f0h]==0 ->
454020 (1312) disc;
edx<32h U clamp 32h;
eax=edx+19h; 44dc20
alloc FULL==0 ->
reporter2710 disc
xor ret0; else init
stores +0/+4=+18h,
+8/+ch=size, +10h=0,
+14h=alloc+18h+size-1;
ret alloc KEPT
(@454044-4540a3).
Modelled: sprite_fn454044.
Tests (NEW): targeted OK, assets
1360/1360 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1313-max); 1313 CLOSED.

## 5g1178. Slice 1314 results (new tooling)

Thunk4540a4
@4540a4: jmp 44dc8c
TAIL-CALL only (no
ret own); eax arg
through; ret seam
44dc8c KEPT FULL
(@4540a4-4540a9).
Modelled: sprite_fn4540a4.
Tests (NEW): targeted OK, assets
1361/1361 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1314-max); 1314 CLOSED.

## 5g1179. Slice 1315 results (new tooling)

Ringread4540ac
@4540ac: cursor==base
-> reporter2718 ret
seam; else read WORD
(b1|b2<<8, wrap >end
U ->base, jbe keep);
used+=2; out store
if ecx!=0; word>limit
U -> fail: used-2,
cursor dec-1 adj
(<base ->end) x2,
[eax+4] final, ret
reporter271e seam;
else copy word bytes
(f10--, used+=word,
wrap adv) ret0
(@4540ac-454188).
Modelled: sprite_fn4540ac.
Tests (NEW): targeted OK, assets
1362/1362 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1315-max); 1315 CLOSED.

## 5g1180. Checkpoint 1306-1315 (parallel full-five)

Slices 1306-1315 verified &
committed: fn453d2c atoi2
(1306 twin), fn453d99 head
(1307 twin, pin-gap delta),
fn453d99 tail (1308 twin,
rng-pin delta), fn453f8c
(1309), fn453fe8 (1310,
WORD-pin delta),
fn453ff7 (1311), fn454020
(1312), fn454044 (1313),
fn4540a4 thunk (1314),
fn4540ac ring-read (1315).
Suites (parallel, 18.4s):
assets 1362, engine 66, sdl 19,
viewer 6, blk0 17 (1470 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion. Next: fn45418c
ring-write @45418c (1316+).

## 5g1181. Slice 1316 results (new tooling)

Ringwrite45418c
@45418c: ebx+2 >used
U -> reporter271e
ret seam; else
used-=count+2,
f10++ stores; write
count lo, count hi
(shr8&ff via local),
then count payload
bytes (dec BEFORE
each copy), wrap
adv; ret0
(@45418c-454223).
Modelled: sprite_fn45418c.
Tests (NEW): targeted OK, assets
1363/1363 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1316-max; hi-byte pin
added mid-audit); 1316 CLOSED.

## 5g1182. Slice 1317 results (new tooling)

Flush454224
@454224: used<2 U ->
reporter271e ret
seam; else globals
[4728e4h]=writeptr,
[4728e0h]=0 stores;
used-=2 store; adv
writeptr x2 wrap;
ret0 (@454224-
454283). Modelled:
sprite_fn454224.
Tests (NEW): targeted OK, assets
1364/1364 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1317-max); 1317 CLOSED.

## 5g1183. Slice 1318 results (new tooling)

Rawwrite454284
@454284: count>used
U -> reporter271e
ret seam; else
[4728e0h]+=count,
used-=count stores;
count payload bytes
(dec BEFORE copy),
wrap adv; ret0
(@454284-4542e4).
Modelled: sprite_fn454284.
Tests (NEW): targeted OK, assets
1365/1365 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1318-max); 1318 CLOSED.

## 5g1184. Slice 1319 results (new tooling)

Commit4542e8
@4542e8: [4728e4h]==0
-> reporter271c ret
seam; [4728e0h]==0
-> reporter271d ret
seam; else write
glob lo+hi at g_e4
ptr (wrap), clear
both globals, f10++,
ret0 (@4542e8-
454372). Modelled:
sprite_fn4542e8.
Tests (NEW): targeted OK, assets
1366/1366 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1319-max); both-zero
gate-order pin added, delta
VERIFIED (diff-falsifier-s1319-d-max));
1319 CLOSED.

## 5g1185. Slice 1320 results (new tooling)

Rollback454374
@454374: [4728e4h]==0
-> ret entry KEPT,
[4728e0h] unchanged
store; else loop
g_e0+2: used++,
write-- wrap (<base
U ->end); clear
[4728e4h],
[4728e0h]=ffffffffh;
ret entry KEPT FULL
(@454374-4543ba).
Modelled: sprite_fn454374.
Tests (NEW): targeted OK, assets
1367/1367 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1320-max); 1320 CLOSED.

## 5g1186. Slice 1321 results (new tooling)

Free4543bc
@4543bc: eax=[eax+8h]
size; sub eax,
[edx+0ch] used; ret
eax=(size-used) FULL
(@4543bc-4543c6).
Modelled: sprite_fn4543bc.
Tests (NEW): targeted OK, assets
1368/1368 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1321-max); 1321 CLOSED.

## 5g1187. Slice 1322 results (new tooling)

Count4543c8
@4543c8: eax=[eax+10h]
ret eax=f10 KEPT
FULL (@4543c8-
4543cb). Modelled:
sprite_fn4543c8.
Tests (NEW): targeted OK, assets
1369/1369 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1322-max); 1322 CLOSED.

## 5g1188. Slice 1323 results (new tooling)

Reset4543cc
@4543cc: edx=eax+18h
base; [eax+10h]=0,
[eax+4]=base write,
[eax]=base read,
[eax+0ch]=[eax+8h]
used=size; ret entry
KEPT (@4543cc-
4543e3). Modelled:
sprite_fn4543cc.
Tests (NEW): targeted OK, assets
1370/1370 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1323-max); 1323 CLOSED.

## 5g1189. Slice 1324 results (new tooling)

Segcache4543e4
@4543e4: eax FULL==0
ret0; [4626d0h] lock
disc; cache hit
(node<=U entry<U end)
else list walk
(sentinel end==0 /
first-range-hit);
458c90 disc;
[4728ech]=node store;
node<U [462848h] &&
f14>U [46284ch] ->
store; [472a64h]=0;
[4626d8h] unlock
seam ret KEPT
(@4543e4-454471).
Modelled: sprite_fn4543e4.
Tests (NEW): targeted OK, assets
1371/1371 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1324-max; boundary pins
added mid-audit); 1324 CLOSED.

## 5g1190. Slice 1325 results (new tooling)

Strdup454472
@454472: repnz scasb
strlen+1 size;
4563a4 alloc seam;
==0 ret0; else copy
(dwords shr2 + bytes
&3); ret alloc KEPT
(@454472-4544b6).
Modelled: sprite_fn454472.
Tests (NEW): targeted OK, assets
1372/1372 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1325-max); 1325 CLOSED.

## 5g1191. Checkpoint 1316-1325 (parallel full-five)

Slices 1316-1325 verified &
committed: fn45418c
ring-write (1316), fn454224
flush (1317), fn454284
raw-write (1318), fn4542e8
commit (1319, gate-pin delta),
fn454374 rollback (1320),
fn4543bc free (1321),
fn4543c8 count (1322),
fn4543cc reset (1323),
fn4543e4 segcache (1324),
fn454472 strdup (1325).
Suites (parallel, 18.3s):
assets 1372, engine 66, sdl 19,
viewer 6, blk0 17 (1480 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion. Next: fn4544b7
stackwrap @4544b7 (1326+),
then fn45456a formatter.

## 5g1192. Slice 1326 results (new tooling)

Stackwrap4544b7
@4544b7: 45b4d2 seam
disc args; 45b4cc
seam ret KEPT FULL
(@4544b7-4544d8).
Modelled: sprite_fn4544b7.
Tests (NEW): targeted OK, assets
1373/1373 (7.6s). Falsifier VERIFIED
(diff-falsifier-s1326-max); 1326 CLOSED.

## 5g1193. Slice 1327 results (new tooling)

Stackwrap4544d9
@4544d9: cx=dx/cx=ax
WORD zx pushes,
45b4c6 disc;
45b4c0 seam ret
KEPT FULL
(@4544d9-454500).
Modelled: sprite_fn4544d9.
Tests (NEW): targeted OK, assets
1374/1374 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1327-max); 1327 CLOSED.

## 5g1194. Slice 1328 results (new tooling)

Structcopy454501
@454501: 4544b7 (1326)
disc; [dst+15h]=src
byte0, [dst+1ah]=src
dword+20h stores;
444b74 memcpy seam
(dst+1eh,src+2ch);
[dst+11dh]=0; ret
memcpy seam KEPT
(@454501-45453b).
Modelled: sprite_fn454501.
Tests (NEW): targeted OK, assets
1375/1375 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1328-max); 1328 CLOSED.

## 5g1195. Slice 1329 results (new tooling)

Flagloop45453c
@45453c: [ebx]==0 ->
store 80h; test
[ebx]&edi(mask): !=0
ret1; else 45b598
seam FULL!=0 loop,
==0 ret0
(@45453c-454569).
Modelled: sprite_fn45453c.
Tests (NEW): targeted OK, assets
1376/1376 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1329-max; seam WORD pin
added mid-audit); 1329 CLOSED.

## 5g1196. Slice 1330 results (new tooling)

FmtHEAD45456a (big)
@45456a: frame
sub124h, va/cb locals,
count=0; mainloop:
fmt==0 ret count;
plain char callback
disc (count+=1*
assumed cb-inc);
% -> 454909 parser
disc, conv byte==0
ret count else spec
entry (@45456a-
4545dd). HEAD only;
body slices next.
Modelled: sprite_fn45456a_head.
Tests (NEW): targeted OK, assets
1377/1377 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1330-max); 1330 CLOSED.

## 5g1197. Slice 1331 results (new tooling)

FmtN45456a (%n)
@4545dd: flags F1=20h
F4=10h F3=80h F2=40h;
WORD iff F4&!F1 else
DWORD count store;
va adv 8 iff F3
else 4; F2 dead (both
subpaths converge);
jmp mainloop
(@4545dd-45463c).
Modelled: sprite_fn45456a_n.
Tests (NEW): targeted OK, assets
1378/1378 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1331-max); 1331 CLOSED.

## 5g1198. Slice 1332 results (new tooling)

FmtPAD45456a
@454706: left pad iff
!F8&&fill==20h (width
dec+test jl signed,
cb disc); prefix
[esp+117h] emit;
zero pad prec dec
cb 30h disc; right
pad iff !F8&&fill!=20h;
spec dispatch @4547fd
(@454706-4547fd).
Modelled: sprite_fn45456a_pad.
Tests (NEW): targeted OK, assets
1379/1379 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1332-max; F8 pin added
mid-audit); 1332 CLOSED.

## 5g1199. Slice 1333 results (new tooling)

FmtEMIT45456a
@4547fd: spec s/S ->
string emit (stride2
iff F1 else 1), other
stride1; len loop
(test old); tail:
F8 && width>0s ->
trailing spaces;
jmp mainloop
(@4547fd-45463c).
Fn45456a COMPLETE
(1330-1333; callees
454909/454c47 seams).
Modelled: sprite_fn45456a_emit.
Tests (NEW): targeted OK, assets
1380/1380 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1333-max); 1333 CLOSED.
Fn45456a COMPLETE (s1330-1333).

## 5g1200. Slice 1334 results (new tooling)

FmtSPEC454909
@454909: 454a47 flags
seam disc; width
digits/* (neg->abs
+flags8); prec -1/
.digits/* (neg->-1);
length dispatch:
l/w->20h h->10h
L/N->40h F->80h
<46h NOT consumed,
else plain ret ptr
(@454909-454a46).
Modelled: sprite_fn454909.
Tests (NEW): targeted OK, assets
1381/1381. Falsifier DEFECT (under46
unconsumed), model+test fixed, delta
VERIFIED (diff-falsifier-s1334-d-max));
1334 CLOSED.

## 5g1201. Slice 1335 results (new tooling)

FmtFLAGS454a47
@454a47: flags[+14h]=0;
loop: - ->|8, # ->|1,
+ ->(|4)&~2, space
->|2 iff !4, 0 ->
fill[+16h]=30h; else
ret ptr (@454a47-
454aa5). Modelled:
sprite_fn454a47.
Tests (NEW): targeted OK, assets
1382/1382 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1335-max; plus-pin added
mid-audit); 1335 CLOSED.

## 5g1202. Checkpoint 1326-1335 (parallel full-five)

Slices 1326-1335 verified &
committed: fn4544b7 (1326),
fn4544d9 (1327), fn454501
(1328), fn45453c (1329),
fn45456a COMPLETE (1330
head,1331 %n,1332 pad,
1333 emit), fn454909
parser (1334, under46
DEFECT delta-fixed),
fn454a47 flags (1335).
Suites (parallel, 18.5s):
assets 1382, engine 66, sdl 19,
viewer 6, blk0 17 (1490 total)
OK. Integration pause remains
owner-direction: draft plan in
SEPARATE file at slicing
completion. Next: fn454aa6
strnlen @454aa6 (1336+),
then fn454c47 convert.

## 5g1203. Slice 1336 results (new tooling)

Strnlen454aa6
@454aa6: loop byte
es:[esi], esi++/edx++,
byte==0 done; eax==
max done (before inc);
eax++ count; ret
count (@454aa6-
454ac9). Modelled:
sprite_fn454aa6.
Tests (NEW): targeted OK, assets
1383/1383 (7.5s). Falsifier VERIFIED
(diff-falsifier-s1336-max); 1336 CLOSED.

## 5g1204. Slice 1337 results (new tooling)

WStrnlen454aca
@454aca: WORD units
step2, es: seg;
unit==0 done; eax==
max done (pre-inc);
ret count WORDs
(@454aca-454ac9
shared pops).
Modelled: sprite_fn454aca.
Tests (NEW): targeted OK, assets
1384/1384 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1337-max); hi-byte pin added, delta
VERIFIED (diff-falsifier-s1337-d-max));
1337 CLOSED.

## 5g1205. Slice 1338 results (new tooling)

Zerofill454aed
@454aed: 458e0a conv
seam disc; strlen
scasb; reverse copy
digits to buf end
(forward placement);
zero-fill 30h before;
NUL at buf[size];
ret eax=-1
(@454aed-454b4a).
Modelled: sprite_fn454aed.
Tests (NEW): targeted OK, assets
1385/1385 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1338-max); 1338 CLOSED.

## 5g1206. Slice 1339 results (new tooling)

Intconv454b4b
@454b4b: neg -> -+abs;
prec -1 -> 4 default;
458e0a seam digits;
frac loop (v&ffff)*10
hiword-clear digit;
round gate bit15;
carry inc (9->0 skip
. ; overflow 1+strip);
ret eax path-dep
(@454b4b-454c3f).
Modelled: sprite_fn454b4b.
Tests (NEW): targeted OK, assets
1386/1386. Falsifier DEFECT (overflow
ret_eax) fixed + frac pin, delta
VERIFIED (diff-falsifier-s1339-d-max));
1339 CLOSED.

## 5g1207. Slice 1340 results (new tooling)

FmtCONVHEAD454c47
@454c47: [len]=0; spec
class1: o/u/x/X pull
(20h->FULL,10h->WORD
zx,else FULL; flags
&=f9h); d/i signed
nopull; else other;
prec!=-1 -> fill=20h
(@454c47-454ceb).
Modelled: sprite_fn454c47_head.
Tests (NEW): targeted OK, assets
1387/1387 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1340-max); 1340 CLOSED.

## 5g1208. Slice 1341 results (new tooling)

FmtDISP2-454c47
@454ceb: cmp chain:
e/g/G float-double,
f/F float-short gate
(10h->454b4b else
454c40), o octal,
d/i signed, p/P ptr,
s/S string, u unsign,
x/X hex, c char,
E float via je-reuse
(@454ceb-454d9c).
Modelled: sprite_fn454c47_dispatch2.
Tests (NEW): targeted OK, assets
1388/1388. Falsifier DEFECT (E float)
fixed model+test, delta
VERIFIED (diff-falsifier-s1341-d-max));
1341 CLOSED.

## 5g1209. Slice 1342 results (new tooling)

FmtSIGNED454c47
@454e32: F1 20h pull
FULL 458ea6; F4 10h
movsx WORD 458ea6;
else FULL 458e0a;
tail: prec==0 &&
buf0==30h truncate
(@454e32-454e81).
Modelled: sprite_fn454c47_signed.
Tests (NEW): targeted OK, assets
1389/1389 (7.2s). Falsifier VERIFIED
(diff-falsifier-s1342-max; F1-dom pin
added mid-audit); 1342 CLOSED.

## 5g1210. Slice 1343 results (new tooling)

FmtOCTAL454c47
@454dee: flags&1 #
-> 30h prefix store
edi++; 458ea6 radix8
conv; shared tail
truncate prec0
(@454dee-454e32).
Modelled: sprite_fn454c47_octal.
Tests (NEW): targeted OK, assets
1390/1390 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1343-max); 1343 CLOSED.

## 5g1211. Slice 1344 results (new tooling)

FmtHEX454c47
@454f4c: # && pulled!=0
-> prefix stores
+17h=30h,+18h=spec,
+19h=0; 458e5c radix16;
X -> 455130 upcase;
tail truncate
(@454f4c-454f92).
Modelled: sprite_fn454c47_hex.
Tests (NEW): targeted OK, assets
1391/1391 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1344-max); 1344 CLOSED.

## 5g1212. Slice 1345 results (new tooling)

FmtCHARDEF454c47
@455029 c: va byte
out, prec=1, flags
&=f9h, state0, eax1;
@455055 default:
width=0, out=spec,
prec=1, flags&=f9h,
state0; jmp epilogue
(@455029-455079).
Modelled: sprite_fn454c47_chardef.
Tests (NEW): targeted OK, assets
1392/1392 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1345-max); 1345 CLOSED.

## 5g1213. Checkpoint 1336-1345 (parallel full-five)

Slices 1336-1345 verified &
committed: fn454aa6 strnlen
(1336), fn454aca wstrnlen
(1337 hi-byte pin delta),
fn454aed zerofill (1338),
fn454b4b intconv (1339,
overflow-ret DEFECT delta),
fn454c47 head (1340),
dispatch2 (1341, E-route
DEFECT delta), signed
(1342), octal (1343),
hex (1344), char/default
(1345). Suites (parallel,
18.2s): assets 1392, engine
66, sdl 19, viewer 6, blk0 17
(1500 total) OK. Integration
pause remains owner-direction:
draft plan SEPARATE file at
slicing completion. Next:
fn454c47 string @454e83
(1346), pointer/float/
epilogue after.

## 5g1214. Slice 1346 results (new tooling)

FmtSTRING454c47
@454e83: far&80h va+8
(null off+seg ->
empty fallback) /
near40h/else va+4
(null -> empty);
state0 flags&=f9h;
S first unit/byte,
s strnlen/wstrnlen
(@454e83-45507e).
Modelled: sprite_fn454c47_string.
Tests (NEW): targeted OK, assets
1393/1393. Falsifier VERIFIED
(diff-falsifier-s1346-max); S-wide pin added, delta
VERIFIED (diff-falsifier-s1346-d-max));
1346 CLOSED.

## 5g1215. Slice 1347 results (new tooling)

FmtPTR454c47
@454f92: width0 ->
far D else 8 store;
flags&=f9h; pull ptr;
far&80h: pull seg
WORD, colon store,
zerofill seg/off;
P -> upcase
(@454f92-455024).
Modelled: sprite_fn454c47_pointer.
Tests (NEW): targeted OK, assets
1394/1394 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1347-max; seg-mask pin
added mid-audit); 1347 CLOSED.

## 5g1216. Slice 1348 results (new tooling)

FmtEPI454c47
@45507e: state0 skip;
sign extract (-/ /+)
+18h=0; prec/pad
update (jle signed);
fill* clear prefix;
prec finalize (c keep);
width remaining store
(@45507e-45512f).
Modelled: sprite_fn454c47_epilogue.
Tests (NEW): targeted OK, assets
1395/1395. Falsifier DEFECT (term18 else)
fixed model+test, delta
VERIFIED (diff-falsifier-s1348-d-max));
1348 CLOSED.

## 5g1217. Slice 1349 results (new tooling)

Upcase455130
@455130: loop BYTE
==0 done; 453d1e
toupper FULL store
back; ret last conv
or entry if empty
(@455130-455147).
Modelled: sprite_fn455130.
Tests (NEW): targeted OK, assets
1396/1396 (7.5s). Falsifier VERIFIED
(diff-falsifier-s1349-max); 1349 CLOSED.

## 5g1218. Slice 1350 results (new tooling)

Errno455148+45514d
@455148: eax=0dh fall-
through core @45514d:
edx=eax; [4626b4h]
seam base; [base+4]
=code store; ret base
KEPT (@455148-45515a).
Modelled: sprite_fn455148,
sprite_fn45514d.
Tests (NEW): targeted OK, assets
1397/1397 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1350-max); 1350 CLOSED.

## 5g1219. Slice 1351 results (new tooling)

ErrnoE45515b
@45515b: eax=0eh;
jmp 45514d (1350)
core: [base+4]=0eh
store; ret base KEPT
(@45515b-455162).
Modelled: sprite_fn45515b.
Tests (NEW): targeted OK, assets
1398/1398 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1351-max); 1351 CLOSED.

## 5g1220. Slice 1352 results (new tooling)

Errno9455162
@455162: eax=9; call
45514d (1350) disc;
eax=ffffffffh ret
(@455162-455171).
Modelled: sprite_fn455162.
Tests (NEW): targeted OK, assets
1399/1399 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1352-max); 1352 CLOSED.

## 5g1221. Slice 1353 results (new tooling)

Errno455172
@455172: edx=eax;
[4626b4h] seam;
[base+8]=code store;
ret base KEPT
(@455172-45517f).
Modelled: sprite_fn455172.
Tests (NEW): targeted OK, assets
1400/1400 (7.7s). Falsifier VERIFIED
(diff-falsifier-s1353-max; mask pin added
mid-audit); 1353 CLOSED.

## 5g1222. Slice 1354 results (new tooling)

Fopenwrap455180
@455180: stack args
pushed (arg ptr,0,arg,
arg); 4551a4 fopen-
core seam; ret seam
KEPT (@455180-4551a3).
Modelled: sprite_fn455180.
Tests (NEW): targeted OK, assets
1401/1401 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1354-max); 1354 CLOSED.

## 5g1223. Slice 1355 results (new tooling)

FopenHEAD4551a4
@4551a4: 4575c6 seam
!=0 errno0bh ret-1;
mode&7 parse seams
disc; [462704h]==0
or strcmp(453cd7)!=0
-> mode23; else stdin
path calls disc
(@4551a4-455233).
Modelled: sprite_fn4551a4_head.
Tests (NEW): targeted OK, assets
1402/1402 (7.5s). Falsifier VERIFIED
(diff-falsifier-s1355-max); 1355 CLOSED.

## 5g1224. Checkpoint 1346-1355 (parallel full-five)

Slices 1346-1355 verified &
committed: fn454c47 string
(1346, S-wide pin delta),
pointer (1347), epilogue
(1348, term18 DEFECT delta),
fn455130 upcase (1349),
errno setters 455148/
45514d/45515b/455162/
455172 (1350-1353),
fn455180 wrapper (1354),
fn4551a4 fopen head
(1355). Suites (parallel,
18.3s): assets 1402, engine
66, sdl 19, viewer 6, blk0 17
(1510 total) OK. Integration
pause remains owner-direction:
draft plan SEPARATE file at
slicing completion. Next:
fn4551a4 access @455233
(1356), open/epilogue after.

## 5g1225. Slice 1356 results (new tooling)

FopenACC4551a4
@455233: ah&20h ->
arg3 local8 &=~[462978h];
bit8&!bit7 -> ebx=1
(else 80h); access:
byte1&4 ->1/1,
ah&40h ->2/5, else
4/3 (disc on 20h==0
path) (@455233-
4552a2). Modelled:
sprite_fn4551a4_access.
Tests (NEW): targeted OK, assets
1403/1403. Falsifier DEFECTS x2 (455298
entry) fixed model+test, delta
VERIFIED (diff-falsifier-s1356-d-max));
1356 CLOSED.

## 5g1226. Slice 1357 results (new tooling)

FopenOPEN4551a4
@4552a2: 45b592 open;
-1&&mode&20h retry;
still -1 -> 453fe8
disc ret-1; success:
458f49 dl base 0/2000h,time
mode7 or-bits, &10h
80h, al|=40h, ch gates
(@4552a2-45535a).
Modelled: sprite_fn4551a4_open.
Tests (NEW): targeted OK, assets
1404/1404 (7.8s). Falsifier VERIFIED
(diff-falsifier-s1357-max); 1357 CLOSED.

## 5g1227. Slice 1358 results (new tooling)

Poolget45535b
@45535b: [4626c8h] lock;
cache [4726dch]!=0 ->
reuse (flags&4003|3);
else table scan
462430h stride1ah
(flags&3==0: alloc8
node, flags3); exhausted
alloc22h heap (flags
4003h); init fill/link/
unlock ret buf;
alloc fail errno5 ret0
(@45535b-455412).
Modelled: sprite_fn45535b.
Tests (NEW): targeted OK, assets
1405/1405 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1358-max); 1358 CLOSED.

## 5g1228. Slice 1359 results (new tooling)

Poolfree455413
@455413: walk [4728f0h]
list [node] next;
data [node+4]==buf
-> flags|3 store,
unlink, push cache
[4726dc], ret node;
miss ret0
(@455413-45544b).
Modelled: sprite_fn455413.
Tests (NEW): targeted OK, assets
1406/1406 (7.4s). Falsifier VERIFIED
(diff-falsifier-s1359-max); 1359 CLOSED.

## 5g1229. Slice 1360 results (new tooling)

Drain45544c
@45544c: cache
[4726dch]==0 -> ret
entry KEPT; else loop
4543e4 segcache disc
per node, ret last
seam (@45544c-455469).
Modelled: sprite_fn45544c.
Tests (NEW): targeted OK, assets
1407/1407 (7.9s). Falsifier VERIFIED
(diff-falsifier-s1360-max); 1360 CLOSED.

## 5g1230. Slice 1361 results (new tooling)

Consume45546a
@45546a: flags[c]&=efh;
req>used jg fail;
req<span(cap-base)
jl fail (signed);
ok: base+=req,
used-=req ret0;
fail: base=cap,
used=0 ret1
(@45546a-4554ab).
Modelled: sprite_fn45546a.
Tests (NEW): targeted OK, assets
1408/1408. Falsifier VERIFIED
(diff-falsifier-s1361-max); first-cmp
signed pin added, delta
VERIFIED (diff-falsifier-s1361-d-max));
1361 CLOSED.

## 5g1231. Slice 1362 results (new tooling)

ReadHEAD4554ac
@4554ac: [4626b8h] lock;
flags&6==0 -> countmode
(0 flush/1 consume/
2 mode2/else errno9);
flags&6!=0: byteD&10h
==0 reset-write; !=0
455c0c seam gates
(ebx/esi signed);
455d47 write seam
(@4554ac-455526).
Modelled: sprite_fn4554ac_head.
Tests (NEW): targeted OK, assets
1409/1409. Falsifier VERIFIED
(diff-falsifier-s1362-max); steps pin added, delta
VERIFIED (diff-falsifier-s1362-d-max));
1362 CLOSED.

## 5g1232. Slice 1363 results (new tooling)

ReadBODY4554ac
@455553 flush: tell
458ff4 disc, adj req
consume45546a disc;
0 succ else write;
consume @45553a same;
mode2 @455573 stores
+write; write -1 fail
unlock ret-1 else
success ret0
(@45553a-45559f).
Modelled: sprite_fn4554ac_body.
Tests (NEW): targeted OK, assets
1410/1410 (7.3s). Falsifier VERIFIED
(diff-falsifier-s1363-max); 1363 CLOSED.

## 5g1233. Slice 1364 results (new tooling)

Binmode4555a0
@4555a0: flagsD&20h
!=0 ret entry;
458f49 seam==0 ret0;
else |=20h; &7==0
-> |=22h; ret seam
(@4555a0-4555d0).
Modelled: sprite_fn4555a0.
Tests (NEW): targeted OK, assets
1411/1411. Falsifier VERIFIED
(diff-falsifier-s1364-max); mask07 pin added, delta
VERIFIED (diff-falsifier-s1364-d-max));
1364 CLOSED.

## 5g1234. Slice 1365 results (new tooling)

Getc4555d1
@4555d4: [4626b8h] lock;
flags&1==0 -> errno4,
flags|=20h ret-1;
else count dec; <0
refill455670 seam;
zx char; tail: &40h
binary skip; CR ->
next char (count
dec, <0 refill2);
1ah text -> |=10h
ret-1 (@4555d4-45566f).
Modelled: sprite_fn4555d1.
Tests (NEW): targeted OK, assets
1412/1412. Falsifier R1 DEFECT
(binary skips EOF @45564d too;
EOF moved inside text block),
delta VERIFIED (diff-falsifier-s1365-d-max));
1365 CLOSED.

## 5g1235. Checkpoint slices 1356-1365 (new tooling)

Checkpoint contents:
- fn4551a4 access (1356, @455298-entry
DEFECT delta x2) + open/tail (1357)
- fn45535b pool-get (1358), fn455413
pool-release (1359)
- fn45544c drain (1360), fn45546a consume
(1361, signed-cmp pin delta)
- fn4554ac head (1362, steps-pin delta)
+ body (1363)
- fn4555a0 binmode (1364, mask07 pin delta)
- fn4555d1 getc (1365, binary-EOF DEFECT
delta)
Parallel full-five OK 18.0s: assets 1412,
engine 66, sdl 19, viewer 6, blk0 17 = 1520.
Gates: TECHNICAL PASS | INTEGRATION PASS |
SEMANTIC PASS | FALSIFICATION PASS.

## 5g1236. Slice 1366 results (new tooling)

Refill455670
@455670: call 45569f
seam; ==0 ret-1
(count kept); !=0
count-1 store FULL,
ret zx buf[0]
(@455670-45569e).
Modelled: sprite_fn455670.
Tests (NEW): targeted OK, assets
1413/1413. Falsifier VERIFIED
(diff-falsifier-s1366-max); 1366 CLOSED.

## 5g1237. Slice 1367 results (new tooling)

RefillInner45569f
@45569f: f8==0 4560a6 disc;
flagsD&20&&&6 45606b
disc; base=cap;
flagsC byte&=fbh;
&2400==2400&&f10==0
-> getch459111 (store
byte count1 / -1 eof);
else read45611d;
tail: >0 ret count,
0 flags|=10h ret0,
<0 count0 flags|=20h
ret0 (@45569f-45574a).
Modelled: sprite_fn45569f.
Tests (NEW): targeted OK, assets
1414/1414. Falsifier VERIFIED
(diff-falsifier-s1367-max); 1367 CLOSED.

## 5g1238. Slice 1368 results (new tooling)

Swap45574b
@45574b: edx=zx cl;
ecx>>2 dword loop
xchg swap dwords;
dl&=3 byte loop
swap bytes; pop es
ret eax (last unit)
(@45574b-455770).
Modelled: sprite_fn45574b.
Tests (NEW): targeted OK, assets
1415/1415. Falsifier VERIFIED
(diff-falsifier-s1368-max); 1368 CLOSED.

## 5g1239. Slice 1369 results (new tooling)

Median455771
@455771: edi=a,esi=b;
cb(a,b) r1>0 pathA
else pathB (signed);
A: cb(a,c) <=0 ret a;
>0 cb(b,c) >0 ret b
else ret c; B: cb(a,c)
>=0 ret a; <0 cb(b,c)
>0 ret c else ret b
(@455771-4557c8).
Modelled: sprite_fn455771.
Tests (NEW): targeted OK, assets
1416/1416. Falsifier VERIFIED
(diff-falsifier-s1369-max); 1369 CLOSED.

## 5g1240. Slice 1370 results (new tooling)

QsortHEAD4557c9
@4557c9: enter144h;
mode2 if (eax|ebx)&3,
else mode1 if ebx>4
U else mode0; size3/
size2 locals; depth0;
count<=1 U poppath,
>=10h U pivotpath,
else insertion setup
(@4557c9-4558ad).
Modelled: sprite_fn4557c9_head.
Tests (NEW): targeted OK, assets
1417/1417. Falsifier VERIFIED
(diff-falsifier-s1370-max); 1370 CLOSED.

## 5g1241. Slice 1371 results (new tooling)

QsortINSERT4557c9
@455829 gap loop: step
3 elems, -=2 while
>0 signed; cur<limit
U inner: cb>0 signed
swap (dword/45574b
by mode), ebx-=step
(@455829-4558ad).
Modelled: sprite_fn4557c9_insert.
Tests (NEW): targeted OK, assets
1418/1418. Falsifier VERIFIED
(diff-falsifier-s1371-max); 1371 CLOSED.

## 5g1242. Slice 1372 results (new tooling)

QsortPIVOT4557c9
@4558dc: mid=count>>1;
<=1dh U plain mid;
<=2ah U med3(0,mid,
last); else med9 via
455771 groups +
final med3 -> pivot
(@4558dc-45599c).
Modelled: sprite_fn4557c9_pivot.
Tests (NEW): targeted OK, assets
1419/1419. Falsifier VERIFIED
(diff-falsifier-s1372-max); 1372 CLOSED.

## 5g1243. Slice 1373 results (new tooling)

QsortPART4557c9
@45599c: pivot temp/base
swap; left scan cb>0
right, <0 adv, ==0
lo-swap; right scan
cb<0 final, >0 retreat,
==0 hi-swap; final
swap loop (@45599c-
455ad5).
Modelled: sprite_fn4557c9_partition.
Tests (NEW): targeted OK, assets
1420/1420. Falsifier VERIFIED
(diff-falsifier-s1373-max); 1373 CLOSED.

## 5g1244. Slice 1374 results (new tooling)

QsortFIXUP4557c9
@455ad5: n1=min signed
(lo_off,left_span);
!=0 swapmove base<->
ebx-n1; n2=min U
(right_span,end-hi8
-1); !=0 swapmove
ebx<->end-n2
(@455ad5-455b7c).
Modelled: sprite_fn4557c9_fixup.
Tests (NEW): targeted OK, assets
1421/1421. Falsifier VERIFIED
(diff-falsifier-s1374-max); 1374 CLOSED.

## 5g1245. Slice 1375 results (new tooling)

QsortPUSH4557c9
@455b7c: R=hi8-hi4,
L=ebx-lo; R<L U:
L<=size poppath else
push left cont right;
R>=L push right cont
left (@455b7c-455bfd).
Modelled: sprite_fn4557c9_pushdecide.
Tests (NEW): targeted OK, assets
1422/1422. Falsifier VERIFIED
(diff-falsifier-s1375-max); 1375 CLOSED.

## 5g1246. Checkpoint slices 1366-1375 (new tooling)

Checkpoint contents:
- fn455670 refill wrapper (1366)
- fn45569f refill inner (1367): getch/read
paths + signed tail
- fn45574b swap (1368), fn455771 median3
(1369)
- fn4557c9 generic quicksort head (1370),
insertion (1371), pivot (1372), partition
(1373), fixup (1374), pushdecide (1375);
pop slice (1376) follows next window
Parallel full-five OK: assets 1422,
engine 66, sdl 19, viewer 6, blk0 17 = 1530.
Gates: TECHNICAL PASS | INTEGRATION PASS |
SEMANTIC PASS | FALSIFICATION PASS.

## 5g1247. Slice 1376 results (new tooling)

QsortPOP4557c9
@4558ad: depth==0 ->
exit shared epilogue;
else depth--, restore
base/count arr[depth],
redispatch @45580f
(@4558ad-4558db).
Modelled: sprite_fn4557c9_pop.
Tests (NEW): targeted OK, assets
1423/1423. Falsifier VERIFIED
(diff-falsifier-s1376-max); 1376 CLOSED.

## 5g1248. Slice 1377 results (new tooling)

Wrap455c02
@455c02: push ecx/edx;
call 45b4ba seam;
pop ret seam result
(@455c02-455c0b).
Modelled: sprite_fn455c02.
Tests (NEW): targeted OK, assets
1424/1424. Falsifier VERIFIED
(diff-falsifier-s1377-max); 1377 CLOSED.

## 5g1249. Slice 1378 results (new tooling)

Flush455c0c
@455c0c: flagsD&10h pathA:
flagsD&=efh; &2/cap/
used gates; 45623b
loop progress, -1/0
err flags|20h ret-1;
pathB: cap0 kept,
flagsC&=efh; &20h/
used0 gates; 455d47
-1 err (@455c0c-455cf5).
Modelled: sprite_fn455c0c.
Tests (NEW): targeted OK, assets
1425/1425. Falsifier VERIFIED
(diff-falsifier-s1378-max); 1378 CLOSED.

## 5g1250. Slice 1379 results (new tooling)

Tell455cf6
@455cf6: tell458ff4
==-1 ret-1; lock;
&80h+&10h seek451beb
disc; used0 ret tell;
&10h add used else
sub (@455cf6-455d46).
Modelled: sprite_fn455cf6.
Tests (NEW): targeted OK, assets
1426/1426. Falsifier VERIFIED
(diff-falsifier-s1379-max); 1379 CLOSED.

## 5g1251. Slice 1380 results (new tooling)

WriteH455d47
@455d47: stream table
[472900h] by handle;
lock disc; push args
45b4b4 write seam;
unlock; -1 -> 453fe8
disc ret result
(@455d47-455d80).
Modelled: sprite_fn455d47.
Tests (NEW): targeted OK, assets
1427/1427. Falsifier VERIFIED
(diff-falsifier-s1380-max); 1380 CLOSED.

## 5g1252. Slice 1381 results (new tooling)

OpenChk455d81
@455d81: [462708h]!=0 ->
4626fc!=0 disc chain
ecx=1 ret0; else
45b586!=0 ret0 else
errno4 ret-1
(@455d81-455def).
Modelled: sprite_fn455d81.
Tests (NEW): targeted OK, assets
1428/1428. Falsifier VERIFIED
(diff-falsifier-s1381-max); 1381 CLOSED.

## 5g1253. Slice 1382 results (new tooling)

Strchr455df5
@455df5: dl char loop:
cmp byte je found
ret ptr; NUL test
after cmp (char0
matches terminator);
miss ret0
(@455df5-455e08).
Modelled: sprite_fn455df5.
Tests (NEW): targeted OK, assets
1429/1429. Falsifier VERIFIED
(diff-falsifier-s1382-max); 1382 CLOSED.

## 5g1254. Slice 1383 results (new tooling)

Strcspn455e09
@455e09: 458908 fill mask
32B; per byte: mask
[c>>3] & table[c&7]
@45e014 [1,2,4..128];
hit ret ptr, NUL ret0
(@455e09-455e52).
Modelled: sprite_fn455e09.
Tests (NEW): targeted OK, assets
1430/1430. Falsifier VERIFIED
(diff-falsifier-s1383-max); 1383 CLOSED.

## 5g1255. Slice 1384 results (new tooling)

Wrap455e53
@455e53: push regs;
45b4ae seam!=0 ->
xor ret0; ==0 453fe8
disc ret-1
(@455e53-455e6b).
Modelled: sprite_fn455e53.
Tests (NEW): targeted OK, assets
1431/1431. Falsifier VERIFIED
(diff-falsifier-s1384-max); 1384 CLOSED.

## 5g1256. Slice 1385 results (new tooling)

Unpack455e6c
@455e6c: eax/word bits:
+14h=((a&fe00)>>9)+50h,
+0ch=a&1f,+10h=
((a&1e0)>>5)-1,+8h=
(d&f800)>>11,+4h=
(d&7e0)>>5,+0h=
(d&1f)*2,+20h=-1;
4528f6 mktime seam
(@455e6c-455ed1).
Modelled: sprite_fn455e6c.
Tests (NEW): targeted OK, assets
1432/1432. Falsifier VERIFIED
(diff-falsifier-s1385-max); 1385 CLOSED.

## 5g1257. Checkpoint slices 1376-1385 (new tooling)

Checkpoint contents:
- fn4557c9 qsort pop (1376) — fn4557c9
COMPLETE (1370-1376)
- fn455c02 wrap (1377), fn455c0c flush
(1378), fn455cf6 tell (1379), fn455d47
writeH (1380), fn455d81 openchk (1381)
- fn455df5 strchr (1382), fn455e09 strcspn
(1383), fn455e53 wrap (1384), fn455e6c
datetime unpack (1385)
Parallel full-five OK: assets 1432,
engine 66, sdl 19, viewer 6, blk0 17 = 1540.
Gates: TECHNICAL PASS | INTEGRATION PASS |
SEMANTIC PASS | FALSIFICATION PASS.

## 6. Open questions / UNVERIVED

- `field_a` semantics. (Row-table RLE cracked in slice 3 below.)
- `snd8` rate proved 22050/8/mono (slice 7); which DirectSound buffer
  conversion the `-m` presets 1–3 trigger per group remains open.
- `scen` payload beyond +52; grid→pixel transform for `lply`/`lwea`
  (needs `mapd`); `goal` condition/action arrays; `alie` stat meanings.
- `clut` role (lengths 256–4352 B; not a plain palette); which palette
  Stdres `cbmp` groups use by default (tool takes explicit pal0 id).
- `sseq`/`sprt`/`view` formats; `mapd` geometry encoding
  (rooms/doors/exits/elevators/roofs per map).
- Whether `Ei.exe` runs under modern Wine at all (untested — no Wine).
- GLCache provenance (assumed modern-wrapper residue; untouched).
