# Phase 3 global-address -> state-field + call-order map

Authored by lead from verified sources (Phase 1 inventory shared
globals, Phase 3 S1/S2/S3 falsifier-verified artifacts). Line refs
are current split files.

## Shared-state cells

| Cell (VA / name) | RuntimeState field | Writers / readers (verified) |
|---|---|---|
| TLS slot cell [0x4626b0] | tls_slots[0x4626B0] (allocated slot index) | tls_alloc_init_45792f stores TlsAlloc result (assets_thread.py:101-125); runtime cb reads via iat_slot_45b454 TlsGetValue (assets_crt.py:97-104); fallback tls_fallback_45963c |
| Lock word [0x4626e0] / unlock [0x4626e4] | lock_words[0x4626E0] (0 after completed register/unregister calls) | thread_register_459673 steps lock->alloc->check->store->push->unlock (assets_thread.py:128-155); thread_unregister_4596d4 lock->walk->unlink->unlock |
| Thread list head [0x472a68] | thread_head | register stores.head_after on registered_ret1 only; unregister does not return new head (stale-head caveat, S3 falsifier) |
| Heap carrier dict (heap_in param) | state.heap via heap_after key | sprite_fn45a7ab/sprite_fn45a961 bodies copy-on-entry; extraction iff wrapper contains heap_after (all 8 sites) |
| Slots carrier dict (slots_in param) | state.slots via slots key | sprite_fn4524b2_body dict(slots_in) copy (assets_engine.py:49859); both sites carry slots |
| Nodes carrier dict (nodes_in param) | state.nodes via nodes_final key | sprite_fn458be8/458c90/459301; extraction only at sites carrying nodes_final (early/no-fit sites: no state op) |
| PNG cache globals (_png_cache/_png_cache_bytes/_PNG_CACHE_CAP) | stay in assets_core (plan core rule) | cbmp_to_png_bytes only; tests patch via facade (defining-only setattr) |

## Call-order (coupled slices, ONE integrator = lead)

- thread_register_459673: lock4626e0 -> alloc459747(1,0x10) ->
  check45a95a -> store node fields -> push_head472a68 -> unlock4626e4.
  Alloc-fail and exists paths also unlock before return.
- tls_alloc_init_45792f: TlsAlloc store [4626b0]; while slot==-1 or
  slot<=2 (unsigned) re-alloc; ret=(slot!=-1)&0xff.
- sprite_fn45adee (ThreadWrap, 20 params, assets_engine.py): mixes
  lock (45797b), TLS seams, SEH seams and thunk seams in one signature
  — coupled slice, single integrator (lead), no disjoint writers.
- Main loop (Phase 2): title draw 402cb8 (pal100+cbmp16010) before
  menu handling each title-state iteration; StartDlg UI second.

## IAT / host mapping

See IAT_MAP.md (151 thunks: 139 import slots exact vs objdump).
host_tls_lock -> RuntimeState; sdl_window_input/sound -> engine_sdl.c
path (Phase 2 live); host_fs -> existing path-aware loaders
(blk0/assets open caller-chosen paths; writes into originals refused
by _refuse_originals in assets_core) — no new callable implemented
in S3 (map-only for host_fs, honestly labelled HOST_FS_PATHAWARE as
convention, not implementation). host_other -> UNMAPPED_HOST.

Field semantics caveat: tls_slots is keyed by CELL address holding
the allocated slot index; per-thread values at that index are not
modelled (no consumer wired) — latent, not a corruption path.
