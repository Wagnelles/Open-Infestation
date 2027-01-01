# Phase 0 Catalogue — Enemy Infestation (1998) decompilation

Execution output of INTEGRATION_PLAN_DRAFT.md Phase 0 (inventory, no model code changed).
Extractors: A = tools/phase0_extract_a.py (lead, AST); B = tools/phase0_extract_b.py
(blind fresh subagent extract-b-phase0, never read A's script or output; only the
pinned Phase 0 spec in the draft). Outputs: catalogue_a.json / catalogue_b.json.

## Gated totals (A and B agree exactly unless noted)

| Artefact | Count |
|---|---|
| Tier A seam params (distinct/decl) | 574 / 1003 (seam_-prefixed 839 decl) |
| Tier A ann baseline int/list/bytes/bool/noann | 924/15/3/13/48 = 1003 |
| Suffix carriers (_result/_results/_ret/_rets) | 258 / 437 |
| Int-bits (*_bits ann=int) | 14 / 265 |
| record_bits (list-ann _bits) | 1 / 1 |
| Dict-ann carriers | 5 / 6 (heap_in x2, slots_in, fields, links, src) |
| Usage-dict NOANN (.get/.items) | 2 / 9 (nodes_in 5, node 4) |
| Usage-called | 3 / 4 (probe, pack_check, leaf_fn) |
| Name-tier union (disjoint, excl seam) | 283 / 722 |
| Twins (maximal-run-last6, per-run deduped) | 493 groups >1 def (40fee4=9) |
| IAT thunks in [0x45b274,0x45b5b5) | 139 |
| Test-side seam decls / kwargs | 0 / 4 distinct, 5 total |
| Return sites (dict carriers) | 29 sites, 15 carrier functions |
| VMA index size (TRIAGE 3771 UNION objdump 126192) | 126,808; twin coverage 493/493; examples 427368/44c1f8/4620dc/4620e4/465d50/471608 present |

## Dual-extractor diff and adjudications

- Six name tiers: member-for-member identical (0 diffs both directions). Twins identical. Test-side identical.
- Return sites: identical after key-format normalization (A quoted keys vs B bare keys — same sets; canonical catalogue uses B's bare-key format in catalogue_b.json, A in catalogue_a.json).
- Op inventory (1,280 shared decls normalized): 1 disagreement — sprite_fn4524b2_body:slots_in@58691 dict-use: A=true, B=false. Adjudicated A CORRECT by byte-trace: sole use is dict(slots_in) copy-construction at tools/assets.py:58762, which counts as dict-use under the pinned ops (B pinned .get/.items only in its blind reading). Final catalogue adopts A on this decl.
- Objdump index: A initially over-included (all 0x tokens on branch lines + continuation lines without mnemonic segment). Adjudicated B's reading correct (instruction = leading-VMA lines with tab/mnemonic segment; branch = first bare 0x operand of call/j*/loop*, indirect * excluded). A fixed to that reading; sizes converge exactly (126,192).
- TRIAGE index: A initially missed 3 keys (0x447574/0x44758c/0x45716a, @<hex6>h forms after 'table' — A's @ lookbehind rejected them, and FUN_/Fn lacked tail guards). Adjudicated B's reading correct (@ is the delimiter; tail guards everywhere). A fixed; TRIAGE sets converge (3,771).
- Priority classifier + list/bytes usage counts are DESCRIPTIVE outputs only (A: list 598 decl class incl conversions; B list tier 269/599 with its op choices) — never gated, per plan. Phase 1+ planning must pin adapter classes against this catalogue + op inventories, not against counts.

## Provenance

- Extractor A script sha256: see git (tools/phase0_extract_a.py at checkpoint commit).
- Extractor B script sha256: ade7c85d148ad36042c2db5066261ee0666483ace104c04932b24961009b7aa8 (blind subagent extract-b-phase0).
- Catalogue A sha256 (field): e8c6af3fbb2ca66124c2175d5814672f6eefb0e58886b734357010cac798685a
- Catalogue B output-without-sha-field sha256: b470f30e8c85f8fa0c45827f5ad4e5a037d8e20c07a563a78339af57cb9c5c4c
- Threat model (per plan): accidental correlated error, not malicious forgery by the lead.
- Provenance appendix (added at checkpoint, per execution falsifier-p0exec-max):
  A author = lead (tools/phase0_extract_a.py sha256 43328ebe16f3fd31d7084e252b48227cbaa048d266bc254bdb58dbc54402329f);
  B author = blind subagent extract-b-phase0 (script ade7c85d... above), forbidden A's script/output by prompt;
  token-kind similarity A-vs-B = 0.3397, char = 0.271 (computed by falsifier-p0exec-max, < 0.9 PASS);
  op-inventory raw diff 220 = 219 definitional listuse (A ann-inclusive vs B usage-only; identity A.listuse = B.listuse OR ann in {list,bytes} holds for all 1280) + 1 slots_in dictuse adjudicated A-correct above.

## Next gate (per plan REMINDER GATE)

Phase 0 execution is complete when its falsifier verifies these artefacts. Then STOP and
remind the owner to falsify Phase 1 planning against this catalogue before Phase 1 executes.
Phases 1-4 in the draft remain provisional until re-derived from these outputs in sequence.
