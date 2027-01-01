# Integration Plan Draft — Enemy Infestation (1998) decompilation

Status: DRAFT for owner audit. No integration work has started.
Slicing phase COMPLETE: BEGTEXT code section exhausted at VA 0x45b600
(last instruction @45b5b0 `jmp [47357c]`, trailing 74 bytes verified
zero padding). Slices 1–1793 modelled and falsifier-verified.
Final checkpoint: parallel full-five assets 1717, engine 66, sdl 19,
viewer 6, blk0 17 = 1825 green (~20 s).
Revision: falsifier-audited per phase by fresh read-only falsifiers;
blocking defects found in Phases 0/2/3/4 are fixed in the text below;
Phase 1 was VERIFIED as written. Delta re-audit follows each fix.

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
   VMA exist in two kinds (falsifier-proved): true whole-function
   duplicates (rare; superseded float helpers) and complementary
   PARTIAL models of one VMA (e.g. 40fd70: gate1_dispatch slice 211,
   gate1_caller_byte + gate1_site_byte slice 223, gate1_veto_bits
   slice 237) which must be composed, not picked one-of. The twin
   audit must classify per VMA before any canonical choice.
2. Seam contracts are inventions where the binary calls out: each
   seam parameter is documented in its slice's TRIAGE section, but
   integration must map every seam to a real modern equivalent
   (Win32 IAT thunks → SDL2/OS calls or stubs; TLS slots; SEH
   handlers; heap globals; FPU stack effects — note the 1645 lesson:
   `fstp` stores ST0, residual stays on stack; CW RC=11 truncation).
   Implicit seams also exist beyond `seam_*` names (`*_result`/`_ret`
   carriers, callable probe/check params, int64 `*_bits` params), and
   conventions are heterogeneous (single-int value, multi-effect
   FUNCTION dict returns, int64-bits floats, arg-dependent callables, list
   queues) — Phase 3 needs a per-convention adapter map, not one
   uniform adapter (uniform-int adapter falsified: losses A-D).
3. x87 semantics: several models use Python floats as the seam
   convention (slice 1531 — corrected: its float operands are int64
   bit patterns, `dividend_bits`/`divisor_bits`; zero float-annotated
   seam params exist in the file). Final runtime must decide: emulate x87
   (80-bit intermediates, rounding modes) or accept double-precision
   divergence where the original game was insensitive.
4. No runnable game yet: models are specifications with tests, not a
   linked executable. `Jogo original/` assets are read-only inputs.

## Proposed phases (for owner approval / reordering)

PROVISIONAL STATUS: Phase 0 is the only section being falsified
to survival now. Every later phase (Phases 1-4 in this numbering)
is PROVISIONAL and subject to change according to outputs from
its previous phase: Phase 1 planning will be rewritten and
falsified against the real Phase 0 catalogue, Phase 2 against
the real Phase 1 split, Phase 3 against the real catalogue +
state map, Phase 4 against real harness behaviour and owner
decisions. Do not treat provisional text below as commitments —
mechanisms there are placeholders until re-derived and falsified
in sequence (see REMINDER GATE in Phase 0).

Phase 0 — Inventory (no code change):
- Seam catalogue by AST extraction (not grep): universe = parameters
  whose names contain `seam` (audit baseline: 574 distinct / 1003
  declarations; only 456/839 are `seam_`-prefixed — a `seam_`-only
  catalogue silently drops 118 distinct params) PLUS implicit seams
  as tiers (excl. seam-named; the six NAME tiers are pairwise
  disjoint excl. seam and union-gated, while list/priority
  membership overlaps name tiers by design — see totals gate;
  AST walk over
  ALL FunctionDefs incl. nested — top-level-only scope forbidden:
  carriers are 257/436 top-only vs 258/437 all-walk): suffix carriers
  `_result`/`_results`/`_ret`/`_rets` 258/437; int-annotated
  `*_bits` ONLY 14/265; list-annotated
  `record_bits` 1/1 explicitly in the LIST subclass; dict tier by
  annotation=dict (5/6: `heap_in`, `slots_in`, `fields`, `links`,
  `src`) PLUS usage-dict NOANN copy-on-entry carriers (`nodes_in`
  5 decl, `node` 4 decl — detected by .items()/.get() usage, not
  annotation) 2 distinct/9 decl; usage-called params (AST Call by
  name — name-match `check` is forbidden) `probe`/`pack_check`/
  `leaf_fn` 3/4; list-usage tier PINNED operational variant V1
  (definition pins the inventory, counts are outputs; inventory
  MEMBERSHIP is diff-gated below, counts never gate): excl.
  seam-named
  params classified list iff ann not in {dict, str} (annotation
  short-circuits first, ann extracted as BASE NAME for subscripted annotations
  (list[tuple] -> list, dict[...] -> dict, str[...] -> str;
  BinOp ann -> base of LEFT operand (list[str]|None -> list,
  argv:86882) — strict Name-id reading loses assets.py:1156
  events + :2162 nodes decls (and argv under BinOp-exclusion),
  falsified): str params are value/str class, never
  list by subscript-Load — falsified on mind_name_known name:str)
  AND (annotation in {list, bytes} OR body usage is iter()/next()/
  list()/tuple() conversion/subscript-Load/comprehension-
  iteration (comprehension counts ONLY when generator iterable is
  bare Name(param) exactly — Attribute/Call iterables like
  font.glyphs / nodes_in.items() do NOT count as list usage, Δ9;
  For-loop iteration
  EXCLUDED — 17 direct-For decls swing membership if included, Δ9 census)
  on the param, usage walk
  = ALL-WALK incl. nested closures attributed to the boundary
  param unless shadowed by a nested param of the same name
  (pruned own-body readings lose 10 genuine closure-capture decls
  and are WRONG by definition; all-walk V1 membership (no numeric baseline gated):
  counts are OUTPUTS not gates (Δ6: defensible readings span
  255/571..270/598 decl and no single classifier reproduces both
  published pairs — usage-class counts are definition-sensitive)), EXCLUDING params with
  subscript-Store usage
  anywhere in the incl-closure walk of their boundary function
  (workspace tier: boundary decls grid_clear_bits_404d68.grid,
  grid_fill_rect_404d9c.grid, memset_core_452730.mem — grid stores are direct AugAssign
  (:4200/:4221), mem store via nested wr8 closure (:27689 store; wr8 def :27688) —
  closure count by incl-closure attribution; nested-helper params
  like _dig2.buf are NOT boundary decls). No hardcoded V1 count is
  trusted (Δ2: 222/498 matched no natural reading and a tuned
  catalogue hit it exactly — count gates alone are gameable);
  gate = dual-extractor MEMBERSHIP diff (below) over the six NAME
  tiers + op inventories + return-site inventory; the priority
  classifier is descriptive output for Phase 3 sourcing, never a
  Phase 0 gate (Phase 3 planning pins adapter classes against
  the real catalogue later). Usage
  tiers count PER DECLARATION with the
  usage predicate (name-level forbidden: `node` 9 decls, dict-use
  in only 4).
  Prefix-named params (`result_*`, `results*`) are NOT a tier:
  they classify by annotation/usage like any other param (the
  105/142 prefix counts were irreproducible — withdrawn).
  Tier-B NAME-union baseline excl. list-usage tier: 283 distinct /
  722 decl (verified exact at Δ2; descriptive cross-check ONLY —
  gated membership is the six NAME tiers (pairwise disjoint excl.
  seam, union 283/722 verified exact Δ4-Δ6); priority-classifier
  output is descriptive only (its list class spans 255/571..
  270/598 across defensible readings, Δ6 — count-gating it would
  gate a definition choice, not the catalogue); priority
  disjointness is a classifier-internal property (one class per
  decl by construction), NOT a catalogue FAIL condition — name
  tiers overlap by design and the same catalogue cannot both
  pass and fail it. Grand total incl. list tier + workspace is
  published by the Phase 0 scripts as descriptive output — gate
  compares per-tier MEMBERSHIP lists (six name tiers + op
  inventories + return-site inventory) between extractors, never
  counts or script-vs-script agreement alone; omitting op
  inventories FAILS (defined below). Tier disjointness is by
  classifier PRIORITY (one convention class per decl), not by
  name sets (name tiers overlap by design: e.g. suffix carriers
  also list-classified 39 decl under all-walk V1 reading). Per-convention counts are
  published by the pinned classifier (priority: ann=dict/str
  short-circuit > usage-called > dict-usage > subscript-store
  (workspace) > list/bytes-usage > int-bits > value, ann=bool ->
  bool passthrough class before int-bits; annotation baseline
  Tier A: int 924, list 15,
  bytes 3, bool 13, noann 48 = 1003) descriptive output only (must-match applies to the Tier A
  annotation baseline + name-tier memberships, never to usage-
  class counts). Catalogue output ALSO
  includes, per dict-carrier function, the enumerated return
  sites with present/absent carrier-state keys (site inventory
  is a gated artefact: dual-extractor membership diff covers
  sites+keys; omitted sites FAIL — prose examples are not the map). PINNED
  definition: dict-carrier function = function with >= 1 dict-
  classified param (classifier above); return site = every Return
  statement (own body + nested closures attributed to the
  boundary function) whose value is a dict literal, a dict
  comprehension, or a variable assigned a dict literal/dict
  comprehension in that function (DictComp sites count —
  unit_clone_fields_41a820 sole return is a DictComp :4016,
  literal-only readings omit it, falsified); keys recorded per
  site = literal keys present PLUS literal subscript-store keys
  assigned to THE RETURNED VARIABLE before that return (Name
  sites only; Dict/DictComp literal sites have no stores —
  unscoped any-store readings add stores to OTHER variables
  (slots[...] stores preceding a Dict-literal return, falsified);
  sprt_register_reshuffle_445a70 out[dst]= loop adds shift dsts
  to returned var out before return :4065 — literal-only
  readings miss runtime-present keys, falsified), non-literal/
  dynamic keys recorded as a dynamic-keys flag for that site; absent carrier-state keys = expected
  state keys (from the function's other sites / carrier
  inventory) not in present+dynamic sets;
  inventory tuples (function, return-line, sorted-present-keys,
  dynamic-keys-flag) are diffed between extractors (no hardcoded
  site count — published by script, Δ5 found prose-only
  enumeration unverifiable). OP INVENTORY pinned definition:
  per-declaration op set {ann_base, called, dict-use, store,
  list-use, int-bits-name = name endswith '_bits' name-only
  (record_bits op=true while its class is list by annotation
  precedence)} recorded for every catalogue param
  (six name tiers + list tier + workspace); dual-extractor diff
  covers op inventories; omitting op inventories FAILS Phase 0
  (undefined-term gate hole, falsified).
  String literals/docstrings excluded.
  Scope: models in `tools/assets.py`; test-side seam usages counted
  separately, never merged into model totals. Grouped by target
  system (Win32 user/kernel, CRT, heap/pool, thread/TLS/SEH, FPU —
  TLS/SEH is its own group) AND by convention class (value /
  bits-float / callable / list-bytes carrier / dict carrier
  (read-only or state) / value. Multi-effect is FUNCTION-level
  (dict returns), not a param class — see Phase 3).
- IAT thunks: 139 distinct `sprite_fn45b*` models in
  [0x45b274, 0x45b5b5) — last thunk 0x45b5b0; 0x45b5b5 is the
  merely the exclusive interval end containing exactly 139
  stride-6 thunks (stride boundary would be 0x45b5b6).
- Totals gate (Phase 0 completion criterion): DISTINCT
  reconciliation is by UNION over shards per tier (never sum of
  per-shard distinct counts — complete quarters sum to 575 !=
  574 union); DECLARATION reconciliation is by sum. Both equal
  per-tier universe totals (Tier A 574/1003; Tier B NAME-tier
  union 283/722 gated by membership lists; priority-classifier
  counts descriptive only, never gated). DUAL-EXTRACTOR RULE (auditable):
  extractor A (AST) and extractor B (regex/grep) are separate
  committed files written from the pinned spec; B is written by a
  fresh subagent that has NOT seen A's output NOR A's script
  (blind protocol); PROCESS artifacts recorded in appendix:
  session/agent ids for A and B authors (must differ), B script
  sha256 recorded by the harness BEFORE A's output is disclosed
  to B's author, A/B token-similarity measured and recorded
  ((token-kind = CPython tokenize type sequence, content ignored;
  char = difflib ratio autojunk=False) similarity >= 0.9, or
  byte-copy, = FAIL — renamed copies evade char-only metrics at
  0.9867 while token-kind catches them at 1.0, executed); git commit hashes are
  weak order evidence only (author dates are settable —
  falsified in /tmp git mutant). Threat model stated: accidental
  correlated error, not a malicious lead forging process records
  (lead is trusted author; falsifier audits artifacts). Both
  outputs + sha256 recorded BEFORE diffing; disagreements
  adjudicated by byte-trace with recorded rationale. Missing
  artifact/hash/order proof = FAIL (independence
  without artifacts is unenforceable — falsified; copied-extractor
  mutant passes agreement-only gates). Test-side gate:
  0 seam param declarations and 4 distinct/5 seam call-kwargs in
  `tools/test_assets.py` (all subset of model names) — omitting
  the test-side section FAILS. Thunk count = 139; shard ranges
  [start, end), no gaps/overlaps at edges. Twin gate (ONE pinned
  extractor): maximal hex runs (len>=6) anywhere in def names,
  group key = last 6 chars of EACH run, per-run multi-membership
  deduped by distinct def name (a def with multiple runs joins
  EACH run's group; concat-key joining =439 and first-run-only
  483 / last-run 472 variants are wrong by definition); twin universe = maximal-run groups with >1 def
  (493 baseline, recomputed — trailing-
  6-hex 408 is a subset, not a separate gate; the old trailing/
  anywhere split missed 82 of 85 delta groups and is WITHDRAWN,
  as is the 483 count). Disposition: a candidate is coincidental
  ONLY with evidence = lookup in the PINNED VMA INDEX showing
  no modelled function at that address PLUS a syntax citation.
  Index source PINNED: TRIAGE.md modelled-function records UNION
  bounded objdump BEGTEXT instruction addresses. TRIAGE parse
  PINNED (regex union): @0x[0-9a-f]{6} UNION @[0-9a-f]{6} UNION
  FUN_([0-9a-f]{6}) UNION Fn([0-9a-f]{6}) UNION bare *_<hex6>
  def-name tokens UNION bare \[(?:0x)?([0-9a-f]{6})\] bracket
  tokens UNION bare 0x[0-9a-f]{6} tokens UNION heading addresses
  (heading = #-line containing any hex6/0x token, any-token
  reading pinned) —
  any single class alone misses modelled groups (427368 is
  FUN_/bare/heading, never @; 44c1f8 is @+Fn-only; 4620e4/
  471608 appears as bracket+bare0x ([0x471608] word[...] forms),
  4620dc/465d50 as bracket+bare0x+heading — all MUST be in the
  built index (4620e4 is bracket-ONLY and load-bearing: dropping the
  bracket class loses exactly that twin key; data VAs beyond
  BEGTEXT are absent from objdump) —
  built index, and ALL 493 twin keys MUST be present
  (completeness gate, not examples only)). Objdump extraction
  PINNED: ALL instruction addresses UNION direct branch targets
  (`objdump -d` on the read-only original, BEGTEXT range; parse
  leading VMA column + branch operands — section-bounds-only
  and call-targets-only variants FORBIDDEN — variant-dependent
  dispositions (Δ4 measured 0 multi-group flips vs full index
  under executed readings; singleton keys may vary)). Index =
  TRIAGE-parse UNION
  objdump set. Index count+sha256 published AND index membership itself is
  dual-extractor diffed (TRIAGE-only index FAILS — executed:
  TRIAGE alone covers examples+493 today yet omits the pinned
  objdump half); token boundaries PINNED (hex tokens must not
  be adjacent to further hex digits — substring readings drift
  by 33 keys, executed); lookup
  misses against trailingonly-derived unions are the known
  failure this pin exists to prevent. Trailing-derived
  indexes (miss 42 maximal-only modelled groups, e.g.
  sprite_fn44c1f8_* family, FUN_427368) and maximal-derived
  indexes (tautological) are FORBIDDEN as the lookup source.
  Glued-run syntax alone never suffices (`alloc4206d0_case`
  last-6 4206d0 IS modelled per TRIAGE); bare labels FAIL. Same-name duplicate top-level defs
  (`_trunc_div`/`_s32`/`_s16` x2) listed separately. An
  incomplete shard FAILS Phase 0 even though suites stay green.
  REMINDER GATE: when Phase 0 EXECUTION completes (not planning),
  stop and remind the owner to run falsification on Phase 1
  planning before any Phase 1 work — and repeat per phase: each
  phase's planning must survive falsification before that phase
  executes, in order 0 -> 1 -> 2 -> 3 -> 4.
- Twin audit: classify each multi-model VMA as true duplicate vs
  complementary partials (maximal-run extractor: 493 groups >1
  def name, mostly partials; 40fee4 has 9; trailing-6hex 408
  is a subset).
  Canonical pick ONLY for true
  whole-function duplicates, by byte-trace / latest falsified
  model; partials are composed/preserved as a group. Re-pointing
  pins requires a per-VMA semantic-loss check (e.g. dropping
  `gate1_veto_bits_40fd70` must fail a pin).
- Parallelism: read-only shards (subsystem / address ranges) in
  parallel; lead sole writer merging catalogue + TRIAGE.

Phase 1 — Subsystem split of `tools/assets.py`:
- Pre-step (re-derived from Phase 0 catalogue, falsified before
  moves): consumer/global/subsystem inventory extending
  phase0_catalogue (catalogue has seam/name-tier/twin/op data only
  — no consumer/subsystem keys): per-consumer assets.* sets,
  shared globals + callers, duplicate-def sites, test-file map.
  Phase 1 text below is provisional until that inventory exists
  and survives falsification.
- Split by banked subsystems (assets/codecs, engine, CRT/format,
   heap/pool, thread/SEH, float) into modules, preserving every test
   (count-checked: 1717 assets tests before/after; exit 0 alone is
   not sufficient — runner hardening is a PRECONDITION slice
   before any move: tools/run_suites_parallel.sh asserts exact
   Ran counts (1717/66/19/6/17) parsed from suite logs, nonzero
   exit on mismatch/missing suite; any tools/test_*.py not in the
   runner suite_file map FAILS the gate (split-off files silently
   excluded — fake-runner mutant executed exit 0 with Ran=2x5).
   Lead comparison of printed Ran lines is the interim gate until
   hardening lands.
 - Gate per move: `tools/run_suites_parallel.sh` (all five suites;
   any suite failure = nonzero exit) — full 1825 green after EACH
   module move, not assets-only. Shared-code definition (OPTIMIZATIONS
   item 3): any helper consumed by another suite (engine consumes 93
   `assets.*` symbols, viewer 21, test_sdl 5 via engine, test_engine
   15 via engine.assets, test_viewer 2 direct) gets the
   full-five check on the move that touches it (`lock_init_timer`
   precedent; pins now at `tools/test_assets.py:18827-18833`).
 - Facade: keep `import assets` working via a LIVE delegating
   facade (ModuleType subclass, registered in sys.modules['assets']
   at import so `import assets` returns the facade and
   engine.assets identity holds): `__getattribute__` resolves
   exported names from defining submodules AT ACCESS TIME
   (defining-side writes and shared-global mutations — e.g.
   `_png_cache_bytes +=` in defining code — are visible through
   the facade immediately; eager-copy facades go stale in this
   direction, falsified). NO materialization on read: a facade
   `__dict__` shadow entry makes mock take its local path and
   ROLL BACK defining-side writes on patch exit (executed:
   access -> defining-write -> patch(facade) -> exit lost the
   write 14->7). `__setattr__` for provider-mapped names writes
   the DEFINING module ONLY (never facade `__dict__` — shadow
   entries roll back defining writes on REPEAT patch, executed
   21->14 in miniature; providerless names (create=True) live in
   facade `__dict__` only and consumer assignments to unprovided
   names = AST gate FAIL); `__delattr__` for mapped names deletes
   defining only (mock non-local rescue-setattr restores). Reads
   always delegate live with LIVE provider discovery at access
   time (defining-first search of defining modules — defining-
   side NEW names visible immediately; frozen init maps FAIL):
   never consult facade `__dict__` shadows for provided names.
   Provider map (name->defining module) is a cached setattr-
   routing hint refreshed on miss, accessed via
   object.__getattribute__ bypass. `__dir__` returns union of
   defining provided names + facade locals + dunders. ALL dunder
   names (any __x__ name) are served by the facade module itself,
   never delegated (four-name exempt lists delegate
   __spec__/__cached__/__loader__/__all__ wrongly — falsified).
   Identity pins BOTH directions per move INCLUDING
   the sequence access -> defining-write -> patch(facade) ->
   exit preserves the defining write: facade-assignment visible
   in defining module AND defining-module write/mutation visible
   via facade.
   (Star/copy facades falsified: underscore symbols no-op/vanish;
   single-alias loses other submodules.) NO bare from-import
   bindings for ANY split-module symbol in consumer files: the AST
   check enumerates every `from <splitmod> import ...` in tools/*.py
   over splitmods = {assets} UNION split submodule names (the
   facade module name `assets` itself included — enumerating only
   submodules misses from-facade imports, falsified) and ANY hit =
   Phase 1 gate FAIL (a prose ban without a FAIL
   trigger is passable — falsified). Cross-module calls go through
   the defining module object (`mod.X(...)`); spy pins enumerate
   caller paths defining-bare / cross-module-attr / engine-attr /
   from-import (from-import path must be EMPTY by the ban — the
   check proves it). ALIAS RULE: module-level or long-lived
   assignment-alias bindings (`x = assets.helper`, incl. chained
   engine.assets) in consumers or split submodules = AST gate
   FAIL (alias callers bypass patching in both directions —
   falsified; test_assets house style has 2043 function-LOCAL
   single-target aliases (Name=Attribute, recheck3 census) + 1
   tuple-unpack line (2 targets, :35303): ban scopes to
   CALLABLE RHS only (RHS name is a FunctionDef or ClassDef in
   some defining submodule, or a top-level Assign/AnnAssign to a
   Lambda or inventoried callable — pre-step callable inventory;
   class callables included, corpus PickCandidate
   test_assets.py:2637 = ClassDef tools/assets.py:3082) at
   module level or long-lived/stored binding; function-local
   callable aliases allowed ONLY if every later load is (i) a
   direct Call in the same function, (ii) loaded ONLY in
   direct-Call func position inside a nested FunctionDef or
   Lambda defined in the same function (Lambda treated exactly
   as nested FunctionDef for (ii); a Name bound to such a Lambda
   is subject to the same later-use restrictions; alias captured
   as a Lambda default arg = FAIL; an ANONYMOUS capturing
   Lambda/ClassDef node (no bound Name) is itself position-
   restricted: allowed only as immediate direct-Call func
   `(lambda...)()` (alias in Call-func position) or as argument
   to an allowlisted pair — Return/store/container/default/
   other-arg = FAIL, anonymous captures escape untracked,
   falsified), where that nested name is
   used later in the same function ONLY as a direct Call or as
   an argument to a NON-RETAINING allowlisted facade/split
   callee (`assets.X(...)` form; allowlist = pre-step inventory
   of (function, formal-param) PAIRS by least fixpoint over
   defining submodules: seed S = {(F,p): p has >=1 direct-Call-
   func load in F}; repeatedly remove (F,p) if ANY load of p in
   F is not direct-Call-func position or an argument bound
   (position/kwarg at call site) to formal q of G with (G,q) in
   S (G=F recursion allowed), where nested FunctionDef/Lambda/
   Class nodes in F capturing p are subject to the same
   later-use restrictions (never returned/stored/default-bound/
   passed on except direct-Call/allowlisted-arg, and their CALL
   RESULTS likewise only locally consumed as defined in (ii) —
   closure-capture/class-instance/generator callees FAIL,
   falsified; dynamic forms (eval/exec/setattr/vars/__dict__)
   in F disqualify the pair (split submodules are consumer
   files for the dynamic FAIL list)); fixpoint S = allowlist and
   a consumer arg-pass qualifies only via its bound pair;
   corpus pairs (init_apply_447ca0,leaf_fn)
   tools/assets.py:5913-5930 + (init_apply_filtered_447cf4,
   leaf_fn) :5933-5959 qualify, any other facade-arg pair =
   FAIL — storing/returning/passing-on callees escape the
   callback, falsified), and CALL RESULTS of a capturing nested
   node are likewise only LOCALLY CONSUMED (Compare/BoolOp/
   BinOp/UnaryOp operand, If/While test, Assert test, subscript
   value, argument to an `assert*` method call, or RHS of a
   plain local-Name assignment whose loads are all in those
   positions), never Return/store-to-attr/subscript/container/
   global/argument to any other call (class-instance K() stored
   and generator inner() stored escapes FAIL, falsified), never
   returned/stored/default-bound or passed to any other callee
   (distance irrelevant; escapes
   `return f` / `box.append(f)` / `def inner(g=f)` FAIL — alias
   load not in Call-func position or nested name escapes; 4 corpus
   FunctionDef-closure loads test_assets.py:4362/4383-4384,
   13786-13787,14005-14007,14037-14038 + 2 Lambda-capture loads
   :14125/14127,:14149/14151), or (iii) loop-iteration: alias appears only as
   an element of a literal tuple/list iterated by a For in the
   same function and every load of the loop variable in the loop
   body is a direct Call (corpus gm/gc test_assets.py:5974-5978);
   DATA/scalar RHS (module constants/tables, e.g. *_CENSUS,
   *_WRITERS, LIST_HEADS_*, _PNG_CACHE_CAP) exempt iff every
   later load is a pinned safe form: subscript-Load whose result
   is NOT the func of a Call (`tab[k]()` = FAIL), len()/sorted()
   argument, or scalar save/restore (load used only as
   RHS of an assignment back to the same facade attribute,
   corpus old_cap test_assets.py:18811/18819-18825) — 9 data-table
   sites (3849,3857,3902,3923,4003,4085,4280,35005,35022) verified
   safe-form-only; any other load form of a data alias = FAIL;
   assignment of `tab[k]` to a Name creates a subscript-derived
   alias site: every later load must be a data form (subscript/
   compare/assert-argument/len/sorted) and a direct-Call load =
   FAIL always (no (i) allowance for subscript-derived sites
   regardless of element type; `fn=tab[k]; fn()` FAILS —
   recheck3/4 mutants).
   Callable aliases never stored/returned/default-bound
   (AST-verifiable); default-arg bindings, class attributes,
   container stores (except pinned loop-iteration form iii)
   = FAIL; tuple-unpack targets holding split-module CALLABLE
   attributes are alias sites allowed ONLY if every target var
   satisfies (i)-(iii) (corpus f50,f98 test_assets.py:35303, all
   loads direct Calls :35304-35314); untouched corpus must pass
   literally — recheck5 segmented census (latest-site
   attribution, method stated): 2043 single-target sites
   (2032 callable + 11 data), 8769 direct-call loads (incl. 24
   PickCandidate class-call loads), 11 capture-direct loads
   (6 closure/lambda alias loads + 5 in-comprehension), 11
   tuple-target loads, 2 loop-elem + 7 loopvar-direct loads,
   42 nestedcap-direct + 1 allowlisted-arg loads, data loads
   27 subscript-safe + 8 len/sorted + 2 restore, 0 loads
   outside forms (i)-(iii)/data-safe as pinned above; direct
   alias arg-pass to ANY callee (incl. allowlisted) intentionally
   FAILS (only nested-name arg-pass under (ii) allowed; corpus
   0 such loads); checker resolves facade Names by scope
   resolution to import bindings (locally shadowed `assets` is
   not a facade ref); executed bypass mutants
   for each banned form FAIL the checker. Dynamic FAIL list extended: __import__,
   sys.modules access, delattr() on facade/split modules,
   getattr with non-literal name (literal-name immediate-call
   allowed only; EXEMPTION: variable getattr(assets, fn) looping
   over a literal ROWS table in the same function — corpus
   test_assets.py:33896-33909 +9 sites, AST-resolvable via table
   enumeration in completeness check; all other non-literal
   getattr FAILS). `del <facade>.<name>` / delattr(facade, ...)
   in consumers = FAIL (dual-delete kills defining for all).
   Symbols with shared mutable globals (`_PNG_CACHE_CAP`,
   `_png_cache`) stay in ONE core submodule with their internal
   bare-name callers. Completeness: AST superset check over ALL
   tools/*.py (engine, viewer, test_engine, test_sdl, test_viewer,
   test_assets, split submodules) covering direct `assets.*`,
   chained `engine.assets.*`, `getattr(assets, "...")`/ROWS names,
   from-imports, assignment targets — rerun PER MOVE. Unresolvable
   dynamic forms in consumer files (`setattr`/`vars`/`__dict__`/
   exec/eval/importlib/string-built getattr) = gate FAIL, never
   silently skipped (corpus is clean of them today — verified).
   COLLISION RULE: names defined more than once at top level
   (`_s32`, `_s16`, `_trunc_div` x2 — monolith last-wins for ALL
   callers) must stay co-located in ONE submodule or be renamed
   with per-caller pins proving identical behavior (rename path
   FORBIDDEN for _trunc_div by default: bodies DIVERGE for
   negative denominators, executed (3,-2): -2 vs -1 — co-location
   is the default; rename only with per-caller reachable-domain
   pins proving divergence unreachable); collection PINNED:
   collision = same name in DEFINED-name sets of >= 2 submodules
   (AST FunctionDef/ClassDef names + all Name ids under
   Assign/AnnAssign targets incl. Tuple/list elements and For
   targets, incl. alias assignments `_s32 = _s32_impl`),
   EXCLUDING imported
   names (Import/ImportFrom aliases — shared imports and defining-
   module bindings intersect by construction; literal runtime-
   __dict__ intersection FAILS every correct split, falsified)
   and dunders; runtime check intersects (module.__dict__ ∩
   AST-defined-names) per submodule per move (def-only AST
   checkers pass assignment collisions — falsified):
   no exported name provided by two submodules — collision = gate
   FAIL (facade exporting one copy silently changes per-submodule
   semantics, falsified).
 - Layout guard: the originals write-refusal (`_refuse_originals`,
   `Path(__file__).parent.parent`) is depth-sensitive. DECISION:
   flat sibling modules ONLY (depth unchanged, guard untouched),
   unless packaging is separately approved with BOTH a named
   COMMITTED marker (repo-root `TRIAGE.md` — never a gitignored
   path like `Jogo original/`, absent in fresh clones) AND
   fail-closed no-marker behavior (refuse all writes when no marker
   is found — a walk-to-marker guard that fails OPEN in tarball/
   zip copies is falsified). Refusal pin required either way for
   the assets guard (zero pins today; blk0's guard has one at
   `tools/test_blk0.py:170-173` — do not conflate them).
 - Parallelism: serial single-writer moves; parallel only for
   move-map preparation and checks.

Phase 2 — Runtime harness:
- Decide target: (a) Python-first playable prototype driving the
   existing engine models, or (b) native C rewrite using models as
   spec. Recommendation: (a) first — models already execute; wire
   asset decoders → scene/entity state → SDL window. Note:
   `tools/viewer.py` is a tkinter shell over headless `build_scene`,
   NOT an SDL viewer — the viewer→SDL bridge is new Phase 2 work.
   Headless real-.res frames already exist (engine `sdl_spec` PPM
   pins `tools/test_sdl.py:74-88`; session/combined-floor PPM pins
   `tools/test_sdl.py:888-971` — session_spec + combined_floor_dump,
   floor 2752x1472 + Dexter sprite pixel asserts);
   visible-window rendering does not.
 - Visible-window screenshot mechanism must be probed/built FIRST
   (today no mapped-window capture exists; this host's
   compositor-capture feasibility is UNVERIFIED). Phase 2 also
   delivers the title/menu screen render (blind-derived named
   .res entry; see menu sub-gate) under
   the gate below — Phase 4's menu step reuses it.
 - First visible proof gate (load-bearing, serialised on the single
   display):
   * MECHANISM (redesigned twice — CaptureArea+hash falsified;
     native full-entry frame 2752x1472 CANNOT fit the 1440-high
     output: executed oversize probe bottom=1572>1440, legit
     frame false-fails): proof run under NATIVE WAYLAND driver
     (`SDL_VIDEODRIVER=wayland`; X11 driver hangs in
     SDL_CreateWindow ONLY while the output is DPMS-blanked
     (executed stage-trace, synthetic+proof, window IsUnMapped;
     after pointer-nudge wake X11 presents normally — falsifier-
     executed 1920x1080 mapped window — so the earlier unqualified
     X11 rejection was WRONG and is corrected here; tkinter X11
     maps throughout). Wayland is pinned because its
     capture+bracket path executed PASS deterministically (3/3
     probe reruns) without XWayland map-state dependence)
     with a
     1920x1080 client window displaying a VIEWPORT SUBRECT of
     the floor entry at 1:1 (spec offset PINNED in WINDOW-PIXEL
     DST coordinates: floor directive (-832,-392) — negative dst
     clipped by renderer = src subrect [832:2752,392:1472] fills
     the client (executed headless probe: floor px,py are window-
     pixel destination with src=NULL, tools/engine_sdl.c:53,144,
     367; literal +832,+392 shifts floor down-right and can never
     produce the crop, falsified; (0,0) crop also executed
     sprite-outside: Dexter dst (2048,530) 60x45 zero overlap with
     [0:1920,0:1080)), sprite/marker directives likewise in CLIENT
     coords (Dexter client (1216,138) = (2048,530)-(832,392)),
     marker scale PINNED 1 in the proof spec; the proof spec is
     HANDCRAFTED in the harness (neither session_spec nor sdl_spec
     emitter produces a 1920x1080 header/offset; engine_sdl.c spec
     parser accepts the 6-int header form (1920 1080 1 + bg) +
     floor/sprite/marker lines with %d dst coords, no C change,
     executed spec-format audit); full-entry coverage is proven
     headlessly by test_sdl PPM pins — the visible proof pins
     visibility + pixel values on the subrect).
     VISIBILITY EVIDENCE (bracketed, Wayland-native): binary
     stdout frame-presented log sampled IMMEDIATELY BEFORE and
     AFTER the capture invocation (timestamps + frame counters;
     spectacle portal capture takes ~11-12s executed, window
     presents continuously ~60fps throughout, same PID alive both
     samples — bracket = capture interval, frame counter advances
     (executed ~100 frames over ~12s portal capture; a stall
     spanning either sample FAILS, a freeze strictly between
     samples resuming with identical static content is
     content-equivalent). Native Wayland toplevels are invisible to the X
     tree (xwininfo has no window to sample — executed): residual
     occlusion/minimize risk is closed by pixel content — pixels
     within budgets over the FULL client rect cannot be produced
     by a substantially occluded/minimized/blanked window
     (executed black/desktop negatives; quantified epsilon:
     46x46 occluder fails floor budget, 45x45 passes within the
     0.1% tolerance); an adversarial painter
     reproducing the oracle pattern is OUT OF THREAT MODEL
     (accidental occlusion/minimize is the threat — stated).
     Output wake FIRST (xdotool pointer nudge, no clicks/keys —
     executed: DPMS-blanked output captures all-black, falsified
     without wake).
     Capture: `spectacle -b -f` full-screen grab (interactive -r
     FORBIDDEN), client rect REGISTERED by template-matching the
     expected crop in the capture (coarse-to-fine search, sampled
     wrong==0 required at registered origin — executed origin
     (760,194) on DP-2; registration aligns origin only, budgets/
     regions remain oracle+spec-derived, never capture-derived).
     Output pinned: capture dims == scale-1.0 output rect
     (3440x1440 DP-2 recorded in probe log) AND registered rect
     (origin + 1920x1080) lies FULLY within capture — executed
     true. On this host only one ENABLED output exists (DP-2
     3440x1440 scale 1.0; eDP-1 connected-disabled 1536x864 scale
     1.25) — the 1.25 premise is unprobed here and the
     rect-in-capture check is what generalizes (multi-enabled
     hosts UNVERIFIED). In-process readback and `CaptureWindow`
     are NOT proof. Real driver (NOT dummy/offscreen);
     `SDL_RENDER_DRIVER=software` set in the proof-run env
     (renderer creation NULL does not pin it — env pin req'd).
     Executable probe: tools/phase2_probe.py (executed PASS:
     presenting throughout, registered origin (760,194) sampled
     0 wrong, floor wrong 18/2073, sprite 0, markers 0/26).
   * CONTENT PROOF (independent oracle, no same-spec hash):
     expected pixels computed DIRECTLY from the named .res entry
     via a STANDALONE decoder in the proof harness (raw struct-
     unpack of cbmp/palette bytes, NOT importing assets transforms
     NOR any split submodule (`assets`, `assets_codecs`,
     `assets_engine`, `assets_core`, `assets_float`, `assets_heap`,
     `assets_crt`, `assets_thread` — importing assets_codecs alone
     loads the whole provider graph while leaving the facade absent
     from sys.modules, falsified) — shared-palette mutants pass
     with 57% pixels wrong, falsified), cross-checked against
     byte-level fixtures (assets pins must agree with standalone
     decode on fixture entries; disagreement adjudicated by raw
     bytes). PINNED ADJUDICATOR (honest lineage): banked visual
     fixture — standalone decode of the Map1 floor entry must
     match samples/map1_floor.png BEFORE any proof run (fixture
     is assets-decode lineage: regenerated pixel-exact via
     cbmp-png --index 198 (PINNED sha256
     bddf45a1b10a101058d7471b09e14771003aea6e7e87a85994ef2344349db3ff,
     2752x1472, executed regen byte-identical); samples/ is
     gitignored so regenerate-if-missing + verify pinned hash). It catches ONE-SIDED palette
     swaps (executed: 81.48% fixture pixels differ); shared-
     lineage RGB-order ground truth is ONLY the human visual
     verdict banked at TRIAGE:140-141/158-160 — state this
     residual, do not claim decoder independence beyond the
     standalone-vs-assets divergence check. Else shared palette-order
     misunderstandings pass fixture agreement tautologically
     (R/B-swap mutant: 69.87% pixels differ, falsified). Compared
     to captured client area with REGION budgets DERIVED FROM
     ORACLE+SPEC (never from capture): floor region = decoded
     entry dims cropped to the pinned viewport subrect (floor
     dst (-832,-392) = src [832:2752,392:1472])
     (0.1% denominator = crop area 1920x1080), sprite bbox =
     decoded dims of the PINNED sprite (Dexter Stdres.res id 1280
     frame 1 at his post-step anchor dst (2048,530) 60x45 inside
     the pinned crop, tools/test_sdl.py:957-971) at CLIENT spec
     position (1216,138), marker quads = marker lines derived by
     sdl_spec logic (tools/engine.py:1690-1693 in-bounds entities
     + entity_color) on the combined level at proof-spec scale 1
     in client (gx,gy) coords (26 markers executed; spec marker
     count asserted == derivation count — a 0-marker spec FAILS);
     area asserts (VIEWPORT subrect area == oracle crop area,
     sprite bbox == decoded dims at client spec position — shrunk-region
     painters FAIL area, falsified; full-entry area assert is
     impossible on this host, executed). Budgets within those
     regions (global 99%
     swallows whole sprites — falsified): floor wrong <= 0.1%,
     sprite bbox wrong <= 10 px, marker quads wrong = 0 px/quad
     at scale 1 (1x1 quads: a <=2px budget passes omitting all
     markers arithmetically, falsified);
     per-channel
     |diff| <= 1 counts as correct (exact/full hash falsified by
     compositor scaling/blending/decorations).
     Sanity floors: unique colors >= 4, per-channel variance > 0.
     Menu: same gate vs the menu .res entry decoded directly,
     BUT entry identity is established by BLIND RE-DERIVATION
     (non-picker falsifier given only Ei.exe + bundle entry
     listing must derive the same entry id from binary xrefs/name
     semantics; picker-recorded rationale alone is self-certifying
     — wrong-entry mutant passes same-entry comparison by
     construction, falsified; same rule as the Phase 4 milestone).
     ESTABLISHED (executed, two independent derivations converged
     after picker concession): Stdres.res DIR idx3501 cbmp id16010
     group21 800x600, runtime palette pal0 id100 group2 (idx3500) —
     title-draw FUN_402cb8 loader immediates (pal100 @402ce4,
     cbmp16010 @402cf3) in main loop before menu handling, every
     title-state iteration; picker candidate 11300 (StartDlg
     inferred field) CONCEDED WRONG on traced-consumption check.
     Menu gate EXECUTED PASS (tools/phase2_menu_probe.py: standalone
     raw decode == CLI fixture RGB == assets indices exact,
     pal100 exact; live Wayland window 800x600 registered origin
     (1320,434) sampled 0 wrong, full-compare wrong 17/480 budget,
     presenting throughout ~12s bracket). 'Delivers title/menu
     render' claim satisfied for this established entry; Phase 4
     menu step reuses this identity+gate (no longer blocked).
   Blank frames fail as before. This closes the floor/sprite
   visible-window gate AND the menu sub-gate (entry established
   above, live PASS executed).

Phase 3 — Seam resolution:
- Convention map FIRST (sourced from the Phase 0 catalogue grouped
  by convention; line refs below are pre-split monolith numbers,
  current split locations per phase1_inventory/subsystem_map.json
  + tools/assets_engine.py etc.): per-convention adapters — single-int value;
  multi-effect FUNCTION dict returns passed through as-is
  (e.g. `sprite_fn45afd4` returns a dict — function-level, not
  a param class);
  int64-bits floats (slice 1531); arg-dependent callables
  (`deep_scan_40fee4` probe/pack_check tables); list/bytes carriers
  (`tls_alloc_init_45792f` `more_rets` lists; `seam_local_str`/
  `seam_temp_bytes` bytes — lossless as bytes/list, falsified as
  single-int); dict carriers SPLIT: (i) state-carriers (`heap_in`/
  `slots_in`/`nodes_in` — decision rule is PER-RETURN-SITE key
  presence: state extraction ONLY at sites whose wrapper contains
  the carrier-state key (heap_after all sprite_fn45a7ab sites;
   slots at :58781/:58813); sites without it (sprite_fn458be8
   early returns :73690/:73697 + walk_exhausted third site,
   sprite_fn4590b4 sole return) — dynamic-flag sites
   (sprt_register out[dst] loop, unit_clone DictComp) are class
   (ii) read-only carriers: return-as-is, no state extraction at
   dynamic sites (catalogue dynamic keys list initial literal
   keys only; loop-added keys are runtime-present, never
   extracted by default)
   passthrough unchanged, NO key injection/defaults (per-function
   maps KeyError, seed-injection changes pinned key sets —
   falsified). `links` (pool_check_44ec30) has NO links-state key
   at any of its 6 return sites => FUNCTION passthrough (read-
   only dict input), never state-carrier: wrapper-return alone
   decides nothing, key presence decides. Bodies
  copy-on-entry internally and
  return a wrapper dict; adapter =
  pass dict, return wrapper passthrough, per-return-site key map
  function (absent key => no state op, never defaults); caller
   dict NOT mutated by bodies) vs (ii) read-only
  dict inputs (`node`/`fields`/`src` — .get-only traversal;
  adapter = pass reference read-only, return body result as-is;
  a copy-in/return-copy adapter here LOSES pinned int/list returns
  — falsified). List/bytes-usage pinned ops (SUBTREE rule, not a
  finite enum): a param load counts iff it occurs in subscript
  read/store; iter()/next()/len(); slice; sequence methods on the
  param (append/extend/insert/pop/remove/sort/reverse/count/
  index/join); statement-For or comprehension iteration over
  the param INCLUDING wrapped iter expressions (enumerate(param),
  zip(param,...)) anywhere in the iter subtree — but Attribute-
  root loads (param.attr) do NOT count (object reads, not
  sequence consumption of the param itself); membership test
  (`x in param`); tuple-unpacking FROM the param (for-target or
  assignment unpack); or param as DIRECT argument to a sequence-
  consuming builtin (list/tuple/bytes/bytearray/enumerate/zip/
  reversed/sorted/sum/min/max/any/all — direct argument of that
  call itself only; param nested inside another call's arguments
  e.g. sorted(key=cmp_to_key(comparator)) is NOT sorted() list
  usage, falsified). FORWARDING clause: a param whose only uses
  are forwarding as argument to user/nested calls INHERITS the
  callee param's tier (transitive fixpoint over the call graph;
  unresolvable/cyclic forwarding -> value, censused — executed:
  static_rect_bitmap grid -> rect_flag_bitmap subscript param,
  comparator -> cmp_to_key called param, sprite_fn456a78
  str*_words -> nested _copy_words for-iterated param; sole-use
  forwarding without inheritance routes all 5 to value and the
  adapter loses the carrier, falsified). ALIAS clause: simple
  local alias loads count as param loads (x = param, incl.
  fallback-rebind forms x = <default> if ... else param; later
  loads of x in the same function resolve as param loads for
  tier purposes — sole-alias decls executed: flags_climb node
  via cur=node, sprite_fn452a66 scan_buf via buf=, src_bytes
  via src=; without the clause all route value, falsified).
  STRING-KEY discrimination: subscript with constant STRING key
  or .get(stringConst) counts DICT usage, not list subscript
  (int-key subscript -> list): flags_climb node (cur['flags'] +
  cur.get via alias) -> dict class-(ii) read-only carrier;
  naive alias propagation without key discrimination misroutes
  it to list, falsified. VARIABLE-KEY adjudication: subscript
  with non-constant key is statically ambiguous (list index vs
  dict key): re-derived inventory resolves sole-variable-key
  decls by (1) body dict signals (.get(stringConst) on param/
  alias, KeyError guard, docstring map semantics) -> dict, else
  (2) test call-site evidence (dict literal at call sites ->
  dict class-(ii); list/bytes/bytearray literal -> list), else
  (3) default list with decl censused. Executed census: 68
  sole-variable-key decls, 67 test-evidence list/bytes vs
  exactly 1 dict — evaluate_block_a.values (values[rec.rid],
  docstring 'maps rid -> int; missing rid raises KeyError',
  tests pass {10:0} dicts asserting KeyError): a list-copy
  adapter turns {10:0} into [10], destroying mapping+KeyError
  semantics, falsified. Constant INT-key subscript -> list
  unchanged. (Residual sole-shape
  NOANN carriers executed: enumerate x6, membership x5, zip x2,
  unpack x2 = 15 decls fall to value under any finite enum
  omitting them, falsified; conversion/for-only shapes x16/x3/
  x5/x17 likewise. Phase 0 extractors counted list()/tuple() but
  omitted bytes()/for/enumerate/membership/zip/unpack/forwarding,
  so Phase 3 re-derives the op inventory with this subtree+
  forwarding rule BEFORE adapters and censuses sole-shape
  residuals to zero.)
  Iter-only NOANN decls: 31 total (23 seam-named / 29 seam-union,
  executed census) are list carriers by this rule.  Convention precedence: annotation=dict short-circuits to dict
  tier and annotation=str short-circuits to str passthrough tier
  (both before usage priority; omitting str flips 4 listuse decls
  — mind_behaviour name, mind_name_known, mind_lookup target,
  render_text text — to a list-copy adapter breaking .strip()/
  dict-key use, falsified; ~25 other str-ann decls passthrough)
  > usage-called >
  dict-usage (incl. `dict(param)`/`.copy()` copy-construction —
  `slots_in` sole use is dict() copy :58762) >
  subscript-STORE usage (= workspace tier, see below)
  > list/bytes-usage (incl. comprehension iteration —
  `seam_results` x5 decl comprehension-only) > int-bits > value
  (`seam_result_bits` is bits, never single-int). Per-DECLARATION
  classification everywhere (name-level grouping forbidden:
  `fields` decls split .get-readonly x1 vs subscript-list x6
  (sprite_fn450744:54290 + 5 more, pins pass lists);
  `node` 9 decls split dict-use x4). WORKSPACE tier identified by rule, not
  fiat: params with subscript-store/in-place mutation usage
  (grid bytearrays, `memset_core` mem — attribution walk INCLUDES
  nested closures of boundary functions: mem stores only via
  nested wr8, own-body walks misclassify it to list/bytes,
  falsified; nested-helper params excluded as non-boundary) are
  explicit mutable workspace inputs — NOT seams, retained
  in-place, caller-visible
  pinned; list-copy adapters on them are falsified. Bool params:
  value class with bool passthrough. A uniform single-int
  adapter is falsified
  (losses A-D executed).
- Global-address→state-field + call-order map BEFORE the coherent
  state (TLS slot [4626b0] shared across callback/TlsGetValue/
  TlsAlloc/TlsSetValue; `sprite_fn45adee` ThreadWrap mixes
  lock/tls/seh/thunk seams in one 20-int signature). Coupled
  slices have ONE integrator — no disjoint-group writers splitting
  shared state. Parallelism: independent dual derivations only,
  and only after the shared-state map exists. Dual derivations
  are READ-ONLY; only the lead integrator writes runtime-state code.
- Map IAT thunks to real calls (window, input, sound via SDL;
  file I/O via host FS restricted to a data directory — this needs
  a path-aware callable convention, since today's fopen seams
  carry no path; the closest existing guard, `tools/blk0.py`
  refusing writes INTO `Jogo original/`, is the reverse direction).
  Builds on Phase 2 (engine_sdl.c already provides the real SDL
  window/render/event path and the live Wayland probe + menu
  gate executed through it — reuse that path for IAT window/
  input/sound mapping, do not duplicate it).
- Implement heap/thread/TLS/SEH globals as one coherent runtime
  state, retaining old slice signatures via the per-convention
  adapters so slice tests remain the regression oracle (seams
  become injectable fixtures per convention, not one fixture type).

Phase 4 — Playable milestone:
- Title/menu → load level from original data → move a unit →
  (Menu ownership is ASSIGNED to Phase 2 above: menu screen render
  from a named .res entry under the Phase 2 Wayland/independent-
  oracle gate, asserted by entry IDENTITY (entry id +
  standalone-decoder sha256 + decoded dims AND ground-truth
  rationale recorded by the Phase 2 probe, BLIND-RE-DERIVED: a
  non-picker falsifier given only Ei.exe + the bundle entry
  listing must independently derive the same entry id and find
  its binary xref (pinned extraction: objdump BEGTEXT reference
  to the derived entry) and confirm the
  content description against its own standalone decode —
  picker-recorded rationale alone is self-certifying (wrong-
  entry mutant passes by construction, falsified); hash alone
  proves consistency, not correctness); no menu
  model or .res pixel oracle exists today. If Phase 2
  descopes menu, this step is descoped in the same revision —
  never silently deferred.)
  save/load round-trip. Each step gated by screenshot PIXEL/content
  asserts (not file-exists) + tests. Step specs PINNED: menu =
  Phase 2 800x600 established entry; load/move steps = Phase 2
  1920x1080 handcrafted spec (plain floor dump dst (-832,-392),
  markers sdl_spec-logic, Dexter sprite client (1216,138) at
  post-one-step anchor (129,71) pre-move / (1136,122) at (124,69)
  post-move), pixels vs standalone oracle per Phase 2 budgets.
- Pinned round-trip recipe: combined Map1+Scen01 level (Map1 alone
  has entities=[]; Scen alone has no map), named unit Dexter
  (130,71) → (124,69) via `plan_move` + `issue_order(6)` +
  `advance_orders` WITH payload_state move seeding (full recipe
  `tools/test_engine.py:1736-1771`, seeding `:1761-1768`; the
  3-call shorthand alone does not move the unit — executed).
  BEFORE save: preset EVERY entity (all 26) with DISTINCT
  health > 255 (e.g. 1000+i, u16 — 100+i lets u8-truncating
  writers pass, falsified), DISTINCT role (1000+i, u16 — role>255
  likewise), DISTINCT job strings incl. ONE exactly-32-char job
  (sgpl job[92:124] width 32; short jobs let truncating writers
  pass), and >= 3 DISTINCT behaviour tuples per entity occupying
  slots 0, 1 AND 2 (slot0-only and slot-trunc-2 writers pass
  shallower presets — falsified), values non-default in EVERY
  sgmd element at FULL-WIDTH magnitudes with PER-ELEMENT
  distinctness formulas (element-wise broadcast must fail;
  i = entity index 0..25 for sgpl fields, j = entity*3+slot
  flattened element counter 0..77 for sgmd elements):
  timer = 100000+j*7919 distinct per element, incl. entity0
  slot0 timer -123456 (< -32768, i16-trunc must fail; parseable
  executed) and all others > 32767; f16 = 70000+j*131 distinct
  (> 65535); byte26 = (37*j+200)%256 distinct incl. 255 at
  j=43 (entity-only i maxes 246, never 255, falsified; u8
  truncation/clamp must fail); name/ref2/ref3 = f'{j:04d}'
  EXACTLY-4 printable distinct per (entity,slot) (slot-only
  %04d counter collides across entities, falsified), target =
  f'T{j}' distinct <=4 chars via _cstr (stops at NUL only).
  name/ref2/ref3 EXACTLY-4 printable ASCII (round-trip only at
  exactly 4 — _ref/_ascii_str semantics; short presets break
  CORRECT writers, falsified). Uniform presets let broadcast writers
  pass
  (falsified); the Scen01 fixture is health=0 / behaviours=[] /
  role=0 / job='' everywhere, so uniformity is the fixture shape
  the preset must break. Expected snapshot =
  INDEPENDENT deep copy from the live post-move Level (never
  extracted from save() output). Save FIRST, then disturb EVERY
  pinned field on EVERY live entity INCLUDING in-place
  `behaviours.append`/`clear`; assert snapshot unchanged;
  loaded entities AND their behaviours lists must be `is not`
  the live objects AND the snapshot/save-buffer objects (buffer-
  aliasing loads pass identity-vs-live only — falsified);
  mutate-loaded-then-reload probe: corrupting the loaded copy
  must not affect a second load from the same save. Load into a
  FRESH Level; assert count == 26 (absolute), ALL-entity equality
  TO SNAPSHOT over pinned fields (name/tag/grid_x/grid_y/role/job/
  room/template/health/behaviours — role and job are PINNED:
  writers dropping either pass their exclusion, falsified),
  Dexter absolute grid (124,69).
  {}-defaults, discard-25, broadcast, and buffer-alias mutants
  must FAIL (executed).
- Format DECISION (recorded 2027-01-01, falsifier-forced): (a)
  PINNED — new BLK0 sg* WRITER with
  coverage SUPERSET of the pinned equality fields — sgpl: name,
  tag, grid_x/y, role, health, job, template, room; sgmd: all 7
  behaviour elements (name/timer/target/ref2/f16/ref3/byte26) per
  slot — presets pinned WITHIN real widths (sgpl name32/tag4/
  role u16@78/health u16@82/job[92:124]/template/room;
  sgmd slots <=20/entity,
   name/ref2/ref3 exactly-4 printable (round-trip only at exactly
   4 — _ref/_ascii_str semantics), target <=4 via _cstr,
  timer i32 (signed, per parse_sgmd `<i`),
  f16 u32, byte26 u8; non-default in EVERY element,
  distinct per entity — timer-only writers pass roster-default
  shapes, falsified) (no save writer exists today — decoders
  only). (b) in-memory-only deepcopy is NOT acceptable delivery
  (passes equality/alias asserts by construction while implying
  shipped-save compatibility, falsified): gate requires written
  save bytes loadable via engine.load_save into a FRESH Level
  with pinned equality. CRC GATE: written container MUST pass
  blk0.parse_file(verify_crc=True) with verify()==[] (every
  CRC-bearing non-SPECIAL entry crc_ok; IDAT/DIR crc_ok=None by
  design) AND field_a in {0,2} on every non-SPECIAL entry
  (writer pins field_a=0): CRC=0 mutants pass default parse AND
  load_save byte-identically, falsified — verify gate is
  load-bearing; field_a=99 with correct CRCs ALSO passes
  verify_crc+load_save (field_a is not validated by the CRC
  check, tools/blk0.py:155-158, falsified) — the {0,2} assert is
  separately required; DIR+END records required (DIR omission
  fails always-on parse, executed).


## Phase 5 — Exact internals: TLS per-thread, SEH chain, x87 80-bit, thread-head fix

Addresses the four documented shortcuts from Phases 3-4 (owner
request 2027-01-01). No gameplay/render/save behaviour changes;
each slice is falsifier-gated like previous phases. Execution
order S1 TLS -> S2 SEH -> S3 x87 -> S4 thread-head. Durable-test
count changes are NOT pre-approved: probes first (phase3_verify
extensions + new probes); any count change updates
tools/run_suites_parallel.sh in the same commit.
Oracle limitation (observed 2027-01-01): Ei.exe under Wine exits
immediately (exit 0, no window within 25s) — binary traces use
objdump/Ghidra slice docstrings, never live original execution.

### S1 TLS per-thread values (tools/runtime_state.py)

Census first (probe output table): every TlsGetValue/SetValue
consumer in the models — iat thunks 45b454/45b44e (assets_crt.py,
PE slots TlsGetValue 0x473554/TlsAlloc 0x47354c), tls_alloc_init_
45792f (index stored to cell [0x4626b0], loop while -1/<=2),
crt_runtime_cb_4578d0 (ret=TlsGetValue([4626b0]) or fallback),
tls_fallback_45963c (init gate; zero-value alloc path returns 0
— quirk preserved), TlsSetValue thunk 45b448 setters:
sprite_fn45797b (push ebx,[4626b0] call 45b448 disc; returns
ret1, value is seam param), sprite_fn457a3f, thread_init_check
tls_set_done branch, release-caller CLEAR (push 0,[4626b0]
call 45b448 @4579f4); engine twins sprite_fn45792f (stores
{0x4626B0:g}) and sprite_fn4578d0 (ret_eax/branch, no src);
ThreadWrap tls1/tls2_store are [4626b4]-base MEM stores, NOT
TlsSetValue index stores (census relabelled). PINNED DESIGN:
RuntimeState gains tls_values: dict[(slot_index, tid)] -> int
plus current_tid (set at thread_register extraction from
stores.node4 key, or explicit set_current_thread(tid) call).
tls_get_value(index, tid=None)->int returns 0 when unset
(Windows TlsGetValue NULL-on-unset; GetLastError distinction is
NOT modelled — slice returns carry values only). tls_set_value
(index, tid, value) is the ONLY setter entry (clear = value 0).
tls_slots (cell address -> allocated index) semantics UNCHANGED
(Phase 3 pins keep passing); extract() additionally maps
numeric stores key 0x4626B0 (engine twin sprite_fn45792f) into
tls_slots. Registry (build_thread_registry extension): crt
adapter records tls_values[(cell_index,current_tid)]=ret iff
src=='lookup45b454'; engine-twin adapter records iff branch
is the primary-lookup branch (literal pinned at execution
census); setter adapters (45797b/457a3f/thread_init_check)
record tls_set_value incl release-caller clear-to-0.
sprite_fn457a3f gains NEW seam param base_4726e4 (binary:
mov 0x4726e4,%ebp; push %ebp; call 45b448 — the pushed
value is the [4726e4] base ptr itself, neither param nor
store in the current model; field_da_4726e4 is the DIFFERENT
[[4726e4]+0xda] contents) — adapter records value=base_4726e4.
current_tid set ONLY on registered_ret1 (stores.node4;
alloc-fail/exists paths have no stores). tid identity =
register key space; thread_find_44ec90 walks a DIFFERENT
list ([0x4728f0]) — same-space claim UNVERIFIED, TLS keys
never sourced from find. No real OS threads are spawned
(modelled tids only,
honestly labelled). GATE probe: alloc index 7; tid=11 set 111,
tid=22 set 222 same index; interleaved gets isolated; unset
(index,tid) reads 0; setter clear-to-0 then get reads 0;
register extraction sets current_tid; engine-twin
stores{0x4626B0} populates tls_slots; Phase 3 verify PASS.

### S2 SEH chain (fs:[0] install/uninstall)

Census: sprite_fn457539 install (stores base54=rec, rec0=old
fs0, rec4=handler 0x457186, fs0_new=rec; assets_engine.py:60932),
sprite_fn457577 uninstall (restores fs0_new=rec0 when rec!=0,
clears base54, disc stores [base+78]=2/[base+90]=2), internal
callers sprite_fn45adee (install, return discarded) and the
ThreadWrap exit fn (uninstall). PINNED DESIGN: RuntimeState
gains fs0_head (int, mirrors stores.fs0_new; INITIAL := 0) and
seh_records: rec -> {'prev': rec0, 'handler': 0x457186};
extract_seh(wrapper, args) applies iff 'stores' contains
fs0_new OR base54 (rec=0 uninstall stores carry NO fs0_new —
fs0_new-only trigger would miss disc routing entirely):
install pushes record (head=rec). Uninstall stores carry NO
rec — derivation PINNED: LIFO head-pop (popped := fs0_head);
stores.fs0_new is AUTHORITATIVE for the new head even if it
diverges from the recorded prev (divergence counted, probe
asserts the count). LIFO-only contract: out-of-order
uninstall is the divergence probe case. Disc stores
(base78/base90=2, only when gate456f2f!=0) are on the
[4626b4] SEAM BASE, not the popped rec: adapter forwards
the seam_base arg and routes disc into state.seh_disc
[seam_base] (independent of seh_records; popped-record
disc routing REMOVED as unattainable). Registry gains signature-retained extraction adapters
for sprite_fn457539/457577 (build_thread_registry extension
or new build_seh_registry). seams [4626b4] base getter stays a
param (modelled, documented). ThreadWrap INTERNAL install/
uninstall calls are NOT extracted (their wrappers return steps
only, no stores) — documented fragment, not silently claimed.
GATE probe: install A over old=0xOLD -> head A, record prev OLD;
install B -> head B prev A; uninstall B -> head A; uninstall A
-> head OLD, records empty; uninstall rec=0 with gate==0 leaves
head unchanged, only base54 cleared; rec=0 with gate!=0 also
asserts disc routing; one out-of-order uninstall asserts
head follows stores.fs0_new and divergence count == 1.

### S3 x87 exact 80-bit (new tools/x87.py)

Census first: assets_float.py 19 defs (ldouble CRT cores:
ldouble_divide_core_459978, ldouble_subnormal_459a12,
ldouble_scale_consts/rescale/scale_both, ldouble_round_458946,
double_to_u64_4597ea, u64_double_458a21, hex_u64_double_4589d6)
plus every bits->float conversion consumer in engine/models
(grep struct '<d' census in probe). Control-word census
(executed facts): NO single global mode — ldouble divide_core
temporarily sets PC=11/RC=00, sprite_fn451dfa forces rounding
bits + frndint, sprite_fn4592da finit+fldcw entry,
sprite_fn4594c4 merges caller CW via fldcw. PIN: every x87 op
takes EXPLICIT (pc_bits, rounding) params; convenience
defaults (64-bit, nearest-even) are API defaults only, NOT a
claimed original global mode. IMPLEMENT: X87Float80 (sign,
exp bias 16383, explicit integer bit + 63 fraction bits),
encode/decode 10-byte, exact to_fraction(), from_fraction()
with rounding modes {nearest-even, toward-zero, toward-+inf,
toward--inf}, add/sub/mul/div/sqrt, conversions int32/uint32/
int64/uint64/double<->ldouble, compare; specials zero/inf/NaN/
subnormal per IEEE-extended; invalid-operation result = x87
indefinite QNaN pattern (sign=1, exp=all-ones, mantissa
0xC000...0) — ARCHITECTURAL pin, UNVERIFIED by slice models
(ldouble models carry Python-double v/d; exp-edge seam
returns None; no invalid-op pattern exists in models).
INTEGRATION PIN: slice models in assets_float.py are NOT
rewritten (their pins encode field-level slice semantics);
x87 module serves runtime consumers. AGREEMENT GATE
REDEFINED (ldouble_round_458946 works on DOUBLE bits: b_pair
= truncation masks, a_pair = remainder via u64_double; it is
not an 80-bit rounder): GATE = (b) only — exact Fraction
remainder == a_pair semantics on the normal branch. Clause
(a) pc53-toward-zero==b_pair is DROPPED as false-or-vacuous
(x87 pc53 toward-zero on a widened double is identity;
b_pair differs on normal-branch inputs, coincides only on
huge/integer cases). No b_pair or nearest-rounding agreement
is claimed or gated against ldouble_round. ORACLE:
independent Fraction-exact probe implementation (no shared
code path): vectors incl 1/3, 2/3, sqrt(2), tie-to-even halfway
cases built via Fraction, max-finite/subnormal-min boundaries,
double 0.1 exact widening, overflow-to-inf per mode.

### S4 thread-head stale fix (unregister [slot] store)

Step 1 (trace before code): objdump Ei.exe @4596d4-45971d plus
release caller sprite_fn4579c8 (unregister site @4579ef) —
confirm slot semantics: slot=&(prev->[+0]) or &head[0x472a68],
[slot]=[node+0], node fields +0 next/+4 key/+8 blk/+0xc flag.
The model docstring (assets_thread.py:157) already states this;
trace wins over docstring on conflict. PINNED MECHANISM
(falsifier may force redesign): extend thread_unregister_
4596d4 with (key, removed_ptr, prev_ptr, is_head, next_ptr)
params — deliberate documented signature change — where
next_ptr := [removed node+0] (the value the binary stores
through [slot]); found_unlink stores ECHO {'key',
'removed_ptr','prev_ptr','slot_new': next_ptr} plus
'head_after': next_ptr ONLY when is_head (absent = no head
change, extractor honours per-key presence). PINNED CALLER
DERIVATION: release caller sprite_fn4579c8 gains NEW seam
params (seam_key_da=[block+0xda] contents binary @4579e9,
seam_removed_ptr, seam_prev_ptr, seam_is_head, seam_next_ptr)
— the chain walk result enters as caller-side SEAMS (the
slice model abstracts its walk exactly as other slices
abstract walks via seam params; derivation ownership
explicit, walk itself not re-modelled). Blast radius
pinned: test_sprite1448 + internal ThreadWrap-exit caller
(assets_engine.py:71227) updated to supply the seams. TWIN: sprite_fn4596d4
(assets_engine.py) gets the IDENTICAL extension; the splat
test (test_sprite1521) passes new args to both twins.
Nullary/optional backward compat explicitly REJECTED. Update
the 2 existing test pins; suite count unchanged. RuntimeState
tracks thread_nodes: ptr -> {'key','next'} from register
stores (node4 key, node0=old_head ptr, head_after=new ptr)
and applies unregister stores by ptr identity: delete
thread_nodes[removed_ptr]; if prev_ptr, its 'next'=slot_new;
if is_head, thread_head=slot_new via head_after key. NOTE
thread_find_44ec90 walks a DIFFERENT head [0x4728f0] — not
conflated with [0x472a68]. GATE probe: register A,B,C (head=C);
unregister B (middle, prev_ptr=C): slot_new stored, NO
head_after key, chain C->A patched by ptr; unregister C
(head): head_after=A; unregister A: head=0; not_found path: no
stores, state untouched. Falsifier MUST re-derive slot semantics
from binary independently.

### Phase 5 finish

Probe extensions PASS (TLS/SEH/x87/head), agreement gates green,
full five via run_suites_parallel.sh (1826 unless a count change
was pinned+updated same-commit), fresh final falsifier VERIFIED,
TRIAGE entry (supersedes §6 Wine-untested line with the observed
immediate-exit evidence). Non-goals deferred to Phase 6+: sound,
playable executable, host_fs callables, save byte-fidelity,
field_a semantics, remaining §6 format unknowns.

## Phase 6 — Actual playable game executable (1:1 behaviour shell)

Owner definition (2027-01-01): ONE executable launches the
decompiled game behaving like the original — title/main menu
with selectable options, New Game starts a scenario, Load
loads a save, gameplay loop with input. Foundations proven in
Phases 2–4 are reused (live SDL window + event lines, menu
backdrop identity, floor/markers/sprites rendering, orders/
advance simulation, sg_writer saves). The original binary is
NOT the oracle (Wine: Ei.exe exits immediately, observed) —
behaviour oracle = slice models + objdump traces + decoders.
Execution order: Phase 5 first, then S0→S5 below.

### S0 Trace-before-code (deliverable: phase6_inventory/FLOW_MAP.md)

Trace in Ei.exe (objdump) + existing slice models, with
path:line/address receipts for every behaviour S1+ pins:
- Title state @402cb8 (pal100/cbmp16010 loaders + centred
  blit only, gated word45e11c — NO options inside it) and the
  SEPARATE menu input fn @4029ac (arrow-key polls 0x25–0x28,
  mouse rects from cells 45e15c/15e/160, returns 0..7):
  option list + labels, option rects/hit tests, keyboard
  selection, title state vars. The main-loop link
  (4016db->402cb8 title draw, then 43c918/401f3c path to
  4029ac) is UNVERIFIED until receipted here — S0 must
  receipt it, not assume adjacency.
- vehMenu construction (slice 341 models exist) — 'StartDlg'
  in GLOBAL_MAP.md is an unsupported Phase-3 assertion
  (binary strings show vehMenu/vehMenuTab, no StartDlg);
  S0 targets the vehMenu/4029ac path, StartDlg dropped.
- New Game flow: scenario selection semantics — Scen00–63
  vs Map1/2/3/5/6/7 pairing (scen header kind/title/version
  via load_level), any difficulty/option choices.
- Load flow: save enumeration (shipped save0000–0018 +
  SAVE9999 observed), slot selection UI, and load semantics:
  entry-type census of a shipped save (mapd present?) and
  WHICH map combines with load_save entities (sgpl room178
  RM## segment mapping), missing/corrupt slot behaviour.
- Display creation: original window/surface modes for title
  (800x600 established) and gameplay (traced, not assumed —
  Phase 2/4 used a probe-chosen 1920x1080 viewport).
- In-game flows: save trigger, exit-to-title, orders input
  mapping already modelled (engine.py ui_click_at_pixel
  modes) confirmed against traces where feasible.
- Tick rate: binary tick duration (animation_elapsed_ms
  states it NOT modelled/UNVERIFIED, ms_per_tick
  caller-supplied today; C SDL_Delay(16) is renderer
  pacing, NOT the binary tick). S0 either receipts a tick
  duration from timer/main-loop models or pins the rate
  UNVERIFIED caller-supplied — 'traced rate' may not be
  claimed without the receipt.
- PAIRING RECEIPTS (gate for S2/S3 floors): independent
  evidence for Map<->Scen pairing (new game) and save->map
  pairing (load), e.g. binary loader xref/order or exact
  spawn-in-room-POLYGON proof (Rooms carry polygons;
  cell_walkable spawns CONTRADICT — Map1 23/26 vs Map2 26/26
  walkable — so walkability is not the proof). Known census:
  SAVE9999 has NO mapd/scen entries (sgex57 sgrm44 sgpl23
  sggl14 sgmd14 sgwp11 sgpo9 sggm1); sggm title='03 - Search
  and Rescue' (tick_ms/title/comms only); Scen01 title
  'Prologue - Alien Arrival' vs Map1 'The greenhouse'.
  If S0 cannot receipt pairing, S2/S3 floors are labelled
  UNVERIFIED (entity equality gates still count).
GATE: FLOW_MAP.md exists; every S1+ behaviour below cites an
S0 receipt. Anything S0 cannot establish is pinned UNVERIFIED
— menu behaviours must NOT be invented silently (S0 falsifier).

### S1 Executable shell + title screen

NEW tools/ei_game.py driver: spawns tools/engine_sdl.c binary
with a FIFO spec (spec re-read every frame — C header design
for a bidirectional session driver), following the proven
test_sdl.py:157-188 pattern: open/write/close spec per frame
(C reads spec to EOF; a persistent-open writer would
deadlock), readline stdout until 'presented'. C events poll
BEFORE present and flush all lines; SDL_QUIT handled.
C CHANGES PINNED: (i) argv[3] frame count 0 = unbounded until
window close (current parser rejects >3600 — observed
'bad frame count'; 1..3600 semantics unchanged); (ii) NEW
argv[4]='live' mode = events printing WITHOUT the synthetic
selftest push (argv[4]='events' pushes synthetic mouse
(26,14)+RETURN before the loop — polluting as a driver
mode; real events print in ANY mode). Driver uses 'live'
only. (iii) RESPAWN ON DIMS CHANGE: window is sized from
the FIRST spec and mid-loop re-read exits 1 if gw*scale/
gh*scale changes — single-process TITLE(800x600)->GAME is
therefore IMPOSSIBLE as drawn; driver terminates and
respawns engine_sdl with the new initial spec on every
TITLE<->GAME transition, resyncing on the presented marker.
Loop per frame: write spec -> read stdout until
'presented' -> pump events through engine.
pump_session_events/handle_sdl_event (engine.py:799,824;
menu state routes clicks/keys to menu logic, game state
to orders) -> advance simulation -> write next spec.
Test-mode injection PINNED: fabricated event lines fed
through pump_session_events (its docstring designs
exactly this bidirectional driver) — NOT SDL-queue
injection in live mode (no C push mode pinned). Title spec: 800x600, menu
backdrop dump (cbmp16010 decoded with pal100 via assets
parse_cbmp — Phase 2 menu probe pattern) as floor at 0,0,
option labels drawn per S0 trace via render_text
(assets_engine.py:601-635 -> sprite_dump_bytes-compatible
RGB rows; FUN_402f98 is the text-resource LOADER, not the
renderer). GATE (live Wayland): title capture vs standalone
oracle WITH LABELS COMPOSITED IN (backdrop-only oracle
would false-fail the label pixels) within Phase 2 menu
budgets (wrong <=480 @ tol1, register sampled == 0),
presenting bracket distinct frames, clean kill on close.

### S2 Menu behaviour + New Game

Option selection from S0 receipts ONLY: mouse hit rects and
keyboard keys as traced; selection visual state as traced
(if untraced, pinned minimal cursor and marked UNVERIFIED).
New Game (pairing receipt per S0 required before the
floor gate counts): S0-traced scenario start — combined
Level via load_level(map)+load_level(scen) with the
RECEIPTED pairing (spawn-in-own-room-polygon proof is
discriminating: Scen01->Map2 26/26 vs Map1 0/26 own-room,
cf. TRIAGE Map2 pairing — S2 follows the S0 receipt, NOT
the Phase 4 Map1 recipe map choice, which was movement-
mechanics evidence only; entities == scen snapshot pinned), state
TITLE -> GAME, gameplay spec from the live level (floor
dump + markers + sprite placements via engine.sdl_spec /
sprite_placements). Window size follows S0-traced original
gameplay mode; if S0 leaves it untraced, 800x600 window with
the traced-mode question explicitly UNVERIFIED (falsifier
judges). GATE: driver test-mode event injection (menu New
Game selection through the same event-line path) -> GAME
state, entity pinned equality vs scen snapshot, live frame
pixel gate vs oracle (floor crop + markers + sprites,
Phase 4 budgets).

### S3 Load Game flow

Slot enumeration: shipped saves in the game dir (READ-ONLY)
plus the user save dir from S4. Selection -> engine.load_save
+ map combine per S0 semantics (pinned equality vs the
load_save snapshot over name/tag/grid/health/role/job/
template/room/behaviours; floor from the combined map).
Missing/corrupt slot: traced behaviour if S0 establishes it,
else pinned stay-in-menu/no-crash marked UNVERIFIED.
GATE: test-mode Load of a shipped save (SAVE9999 class) ->
GAME with pinned equality + live frame pixel gate vs oracle
built from that loaded level. The floor half of the gate
counts ONLY with an S0 pairing receipt (B5); without one
it is labelled UNVERIFIED and entity equality alone gates.

### S4 Interactive gameplay loop + in-game save

Unit pick + goal cell from REAL SDL event lines via the
modelled click pipeline (engine.pick_at_cell/
ui_click_at_pixel, engine.py:620–768). RE-PINNED ORDER
DERIVATION (falsifier-forced): ui_click_handler can ONLY
return order 5/8, never 6, and apply_ui_order issues
point=None with UNVERIFIED marshalling — so the click
pipeline does NOT issue the move. The DRIVER derives the
order itself: plan_move(level, ent, goal) +
issue_order(ent, 6, point=goal). MOVE SEAMS (falsifier-
forced honesty): census proves NO derivation exists —
compute_move_step/move_step_head take path20/unit_w4c/
struct_eq_pathfirst/list30stat1_nonzero/struct_eq_2c_mid/
point_eq_dd93_ax/e210_result/check40e098_ax/step_ax as
SEAM inputs (Entity has no unit+0x20/0x4c/0x30/0x2c/0x7c
fields; e210_result/check40e098_ax/list30stat1 have no
stored-state source; run_fn_b has NO move handling).
PINNED: driver seam function make_move_seams(level, ent,
goal, node_index, enabled=True) returns the Phase-4-
executed constant values (step_ax flips on the last path
node, computable from path length) — DRIVER-SEAM-SUPPLIED
constants, labelled seams exactly like the pick seams
(engine.py:689-701), NOT claimed derivations. GATE:
(enabled) arrival at goal with orders cleared; (negative
control, enabled=False -> {}) advance pops the order and
position is UNCHANGED — both asserted. Embedding the
constants under a derivation claim is explicitly rejected.
Mind tick via engine.tick at the S0-receipted rate, or
UNVERIFIED caller-supplied ms_per_tick if S0 finds none
(never claim 'traced' without the receipt); sprite
animation frames via tick_animation_frames/
animation_elapsed_ms. Save: S0-traced trigger ->
sg_writer.write_save into the USER save dir ONLY
(sg_writer itself has NO originals guard — the DRIVER
refuses any save path under 'Jogo original/' itself;
_refuse_originals covers assets loaders only); slot naming per S0 trace or
pinned save-family names in the user dir), readable back by
S3 Load. GATE (test-mode scripted session): TITLE -> New
Game -> click Dexter -> click goal cell -> advance to
arrival (124,69), orders cleared -> Save -> title -> Load
slot -> pinned equality vs pre-save snapshot; one live
mid-move capture pixel gate (Phase 4 oracle pattern).

### S5 Sound (snd8 -> SDL audio)

Census first: parse_snd8 raw PCM (22050 Hz, 8-bit unsigned,
mono; assets_codecs.py:114, SND8_RATE assets_engine.py:581,
WAVEFORMATEX @45064b) and every sound-trigger model
(real modelled triggers: ui_click_handler sound returns
assets_engine.py:2259,2269-2275; find44334c_snd8
@15342 is a snd_ctor FIND step, not a trigger — do not
cite it as one). PINNED
MECHANISM: engine_sdl.c gains optional SDL audio (argv/env
flag): SDL_Init(SDL_INIT_AUDIO), device spec 22050/U8/mono
as shipped buffers are built, spec line 'sound <dump>'
(driver writes dump from parse_snd8 payload; format pinned
in C+driver same commit) queues playback — sound line
included for ONE frame only (spec is re-read every frame;
a persistent sound line would replay the clip each frame). Trigger pin:
ONLY triggers S5 census traces in the original (menu select
/ order ack candidates) — mechanism proven on traced
triggers; all other triggers explicitly deferred. The -m
preset conversion semantics (TRIAGE §6) stay UNVERIFIED and
out of scope: native 22050/U8 playback as built. GATE:
dummy-audio test (SDL_AUDIODRIVER=dummy) queued bytes ==
parse_snd8 payload of the chosen shipped entry; live run
opens a real device (honestly labelled: audibility itself
is operator-verified, not probe-verified).

### Phase 6 finish

ei_game executable demonstrably: launches to title, menu
options selectable, New Game and Load both enter GAME,
click-to-move gameplay advances, in-game save loads back.
Plus ONE live-input gate: a real pointer/keyboard event
reaches the SDL window and drives a menu selection
(transport as available at execution; if no live transport
reaches the Wayland window, the gate downgrades to
test-mode with live-input marked UNVERIFIED — stated, not
hidden). Live + test-mode evidence, full five green (count policy as
Phase 5), fresh final falsifier VERIFIED, TRIAGE entry.
Non-goals: pixel-perfect original UI beyond traced
behaviour, multiplayer, §6 unknowns not needed by these
flows (field_a semantics, clut role, goal arrays beyond
traced use), Wine/original-binary parity claims.

## Non-goals / constraints

- Originals in `Jogo original/` stay read-only and gitignored.
- `legacy/` frozen. Public repo only: Wagnelles/Open-Infestation.
- Every integration slice keeps the per-slice protocol: targeted
  test, assets suite, fresh read-only falsifier, checkpoint every
  10 slices with parallel full-five.
- Subagents read TRIAGE/code/binary in parallel (reads never block);
  only the lead writes TRIAGE, commits, and pushes. Falsifier
  batches (up to 20 parallel) for independent slices/stubs;
  mutants only on isolated /tmp named-files copies.

## Owner decisions (RESOLVED by execution)

1. Phases executed in order 0-3; Phase 2 target = Python-first (a),
   executed (engine models + SDL window via engine_sdl.c).
2. x87: int64-bits float seams retained as modelled (slice 1531
   convention, Phase 3 intbits tier) — no exact-80-bit emulation.
   SUPERSEDED 2027-01-01 by owner request (Phase 5 S3 exact
   80-bit addressing; slice models retained, x87 module +
   agreement gates). See Phase 5 section.
3. IAT policy: real SDL/OS calls where mapped (Phase 3 IAT map:
   window/input via SDL path, TLS/lock via RuntimeState, file via
   existing loaders); stubs/models elsewhere, honestly labelled.
