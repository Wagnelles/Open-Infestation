# Phase 6 S0 FLOW_MAP — title/menu/new/load/display/tick receipts

Authored by lead from objdump traces of Ei.exe + executed
censuses (tools/phase6_pairing.py). Anything not receipted is
labelled UNVERIFIED — S1+ must not invent it silently.

## Title draw (@402cb8)

- Gate word [0x45e11c] (@402cbf). Loaders: pal100 (@402cda),
  cbmp16010 (@402ce9), centred blit (@402d61). Backdrop is
  pure artwork (800x600, Stdres DIR idx3501 cbmp id16010
  group21 + pal0 id100 group2 — Phase 2 established,
  re-rendered and viewed in S0: NO baked text/options).
- Options are drawn at runtime (vehMenu framework).

## Menu input (@4029ac, caller @402473)

- Gate word [0x45e0f8] (@4029b0); nonzero -> mouse path
  @402b1d. Keyboard branch: polls fn 4494b4 with codes
  0x2500/0x2600/0x2700/0x2800 (VK_LEFT/UP/RIGHT/DOWN <<8)
  @4029be–402aab, returns distinct codes 0..6 per arrow
  combination (mov eax,imm seen 0,1,2,3,4,5,6), one branch
  returns word [0x45e118] (@402a67). Confirm/other key path
  @402abc polls code 0x2100 then continues past @402b61
  region (semantics UNVERIFIED).
- Mouse branch @402b61: rect/threshold cells [0x45e15c],
  [0x45e15e], [0x45e160] vs mouse word [0x469014] (sar 16,
  -12 bias @402b7f–402bac); returns 5/7 and rect-hit codes.
  Rect cell CONTENTS are runtime-populated (vehMenu
  construction) — values UNVERIFIED from static trace.
- Caller @402473 sits in a per-frame UI pump fn
  (@4023f0–: polls 440350/44031c, timer 444d10 +1000ms
  throttle @40240b). Return-code -> action mapping is NOT
  receipted (no simple switch at caller). S2 driver mapping
  must be labelled ASSUMED where used.
- Main loop link RECEIPTED: @4016db call 402cb8 (title
  draw); @4016e0 call 43c918 (stub: mov [0x461928],%ax; ret)
  -> store [0x45e124]; @4016eb call 401f3c (title-state
  dispatcher: calls 444120/426b7c/4227b0/43293c/433c04,
  error path 44ad44 -> @4021d2, state var [0x45e148]);
  eax!=0 -> @40182c (leave title iteration).

## vehMenu / UI strings (Stdres.res strings receipts)

- Binary strings: vehMain, vehMenuTab, vehMenu,
  vehMultiplayer, vehMultiTab, vehHelp, vehMissionText,
  vehIntro, vehScenarios, vehMission (Ei.exe .rdata).
  'StartDlg' does NOT exist (Phase 3 GLOBAL_MAP assertion
  was wrong; dropped).
- Stdres UI texts (strings): in-game Menu tab items with
  hotkeys — 'Save: save the current game (QuickSave=F2)',
  'Load: load a saved game (QuickLoad=F3)', 'Help: get some
  help (Hotkey=F1)', 'Quit: terminate the game'; Load dialog:
  'Load a saved game', 'Saved Game Info', 'The game to be
  loaded', 'List of all saved games', 'Load the selected
  saved game', 'Delete the the selected saved game'; Save
  dialog: 'Save a saved game', 'Save Game', 'The title of
  the game to be saved', 'Save the game'; 'Left click to
  view Menu tab (Save/Load/Quit etc)'.
- Title-screen option LABELS (which texts appear on the
  title menu, and their rects/order) are UNVERIFIED — no
  receipt found. S2 labels are driver-assumed from the
  veh item names + in-game menu strings, labelled as such.

## New Game pairing (receipt: tools/phase6_pairing.py PASS)

Spawn-in-own-room-polygon proof (grid_to_pixel /
point_in_polygon over load_level Room polygons): every
shipped Scen has EXACTLY ONE map at 100% own-room spawns
(1123 spawns total; walkability contradicted this method’s
cross-checks and is NOT the proof). Table:

Scen00->Map7 Scen01->Map2 Scen02->Map1 Scen03->Map3
Scen04->Map2 Scen05->Map1 Scen06->Map6 Scen07->Map5
Scen08->Map3 Scen09->Map1 Scen10->Map2 Scen11->Map5
Scen12->Map3 Scen13->Map2 Scen14->Map5 Scen15->Map1
Scen16->Map3 Scen17->Map5 Scen18->Map2 Scen19->Map1
Scen20->Map3 Scen21->Map5 Scen22->Map2 Scen23->Map6
Scen24->Map3 Scen25->Map1 Scen26->Map2 Scen27->Map5
Scen30->Map5 Scen31->Map5 Scen32->Map3 Scen33->Map3
Scen34->Map5 Scen35->Map1 Scen36->Map2 Scen37->Map1
Scen38->Map6 Scen39->Map5 Scen61->Map5 Scen62->Map1
Scen63->Map3.

Scenario titles (scen entry): Scen00 'Introductory
Tutorial', Scen01 'Prologue - Alien Arrival', Scen02–27
'Episode NN - ...' kind0, Scen30–39 'Multiplayer NN -
...' kind2, Scen61–63 kind4 demos. New Game scenario
SELECTION UI (which list/order original presents) is
UNVERIFIED beyond vehScenarios/'LScenarioList' strings;
S2 driver lists scen titles from the scen entries.

## Load pairing (receipt: title-normalised, same probe PASS)

- Shipped save census: NO mapd/scen entries (SAVE9999:
  sgex57 sgrm44 sgpl23 sggl14 sgmd14 sgwp11 sgpo9 sggm1).
- sggm title -> scen title (strip trailing ' (HH:MM)';
  strip scen 'Episode ' prefix) matches EXACTLY ONE scen
  for all 20 shipped saves (SAVE9999 '03 - Search and
  Rescue (19:55)' -> Scen04 -> Map2; multiplayer saves ->
  Scen30–39 -> their polygon maps). Table in probe output.
- Own-room polygon proof for saves is unattainable
  (SAVE9999 0/23 own-room on every map; entities moved).
  Title receipt is THE load-pairing evidence; no title
  match -> pairing UNVERIFIED (S3 fallback).
- Save grid ranges are small (early-game positions);
  load combines load_save entities with the receipted map.

## Display modes

- Title: 800x600 RECEIPTED (cbmp16010 dims + Phase 2 live
  probe). Gameplay surface mode: UNVERIFIED — no
  SetDisplayMode receipt in slice models; DirectDraw
  creation not traced in S0. S1/S2 driver uses spec-driven
  window dims (title 800x600; gameplay = sdl_spec dims for
  the receipted map) with respawn on change.

## Tick rate

- UNVERIFIED caller-supplied (animation_elapsed_ms /
  tick_animation_frames take ms_per_tick as a parameter;
  binary tick duration not receipted in models or S0
  traces; C SDL_Delay(16) is renderer pacing only).
  S4 driver pins an explicit ms_per_tick parameter,
  labelled UNVERIFIED.

## In-game flows

- Save/Load/Help/Quit menu items + F1/F2/F3 hotkeys
  receipted from Stdres strings above. Save dialog lists
  saved games + title entry (strings above). Scenario
  list UI receipted only as vehScenarios/'LScenarioList'.
  Exit-to-title path: UNVERIFIED beyond Quit semantics.
