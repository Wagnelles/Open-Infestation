#!/usr/bin/env python3
"""Decoders for Enemy Infestation resources (builds on tools/blk0.py).

cbmp payload (after the BLK0 4-byte prefix), 24-byte header:
  char[4] magic    b'cbmp'
  u32     inner    payload bytes after this header (== len(payload)-24)
  u16     width
  u16     height
  u16     field12  plain: 0/1/2 seen; row-table variant: 2 or 3
  u16     field14  plain: 8 (bits/pixel); row-table variant: 776
  u32     field16  plain variant-dependent, meaning UNVERIFIED
  u32     field20  plain variant-dependent, meaning UNVERIFIED

Variants (validated over every shipped cbmp, see TRIAGE.md slice 2;
the variant is discriminated by field14, not by size):
  plain     field14 == 8 and inner == width*height; pixels are 8-bit
            palette indices at offset 24, row-major, no padding.
            Pixel offset 24 (not 20) was proved by a horizontal
            seam-discontinuity test.
  rowtable  field14 == 776; at offset 24 there are `height` u32 row
            offsets relative to offset 24 (first == 4*height,
            monotonic), then per-row RLE packets (CODEC.C):
              byte even: skip byte//2 pixels (transparent, index 0)
              byte odd:  copy next byte//2 literal indices
            Validated over all 526,977 shipped rows (each decodes to
            exactly `width` pixels, segment exactly consumed).

pal0 payload: 768 bytes = 256 RGB triples (palette for cbmp indices).

scen payload (3640 bytes, all 41 scenarios):
  u32     kind     0=single-player (Scen00-27), 2=multiplayer
                   (Scen30-39), 4=NPC demo (Scen61-63) [inferred
                   from filenames/titles, titles are printed raw]
  char[40] title  null-terminated at offset 4
  char[]  version null-terminated at offset 44 (e.g. b'4.0')
  rest    UNVERIFIED (spawn/goal data mostly lives in sibling entries)

Usage:
  assets.py scen FILE...
  assets.py cbmp-info FILE...
  assets.py cbmp-png FILE OUT.png [--index N | --id ID --group G]
                                 [--palette-id ID] [--palette-group G]
"""
from __future__ import annotations

import argparse
import math
import re
import struct
import sys
import zlib
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blk0  # noqa: E402

import assets_core
import assets_float
import assets_core
from typing import NamedTuple


def thread_init_check_45797b(slot_4626b0: int, ret_4578f0: int,
                             ret_459673: int) -> dict:
    """Thread init check @45797b (slice 468):
    [0x4626b0]==-1 -> ret0 (@0x45797e-8c);
    call 4578f0 -> ebx; ==0 -> ret0
    (@0x45798d-96); edx=ebx, eax=[ebx+0xda]
    call 459673; !=0 -> TlsSetValue via
    thunk 45b448 [473558], ret1
    (@0x457998-bf); ==0 -> call 4543e4
    then xor eax ret0 (@0x4579a9-b0)."""
    if (slot_4626b0 & 0xFFFFFFFF) == 0xFFFFFFFF:
        return {"ret": 0, "branch": "no_slot"}
    if (ret_4578f0 & 0xFFFFFFFF) == 0:
        return {"ret": 0, "branch": "null_block"}
    if (ret_459673 & 0xFFFFFFFF) != 0:
        return {"ret": 1, "branch": "tls_set_done"}
    return {"ret": 0, "branch": "cleanup4543e4_ret0"}
def thread_block_4578f0(arg_eax: int, ret_459747: int) -> dict:
    """Thread block get @4578f0 (slice 468):
    ebx=eax; arg==0 -> eax=1, edx=
    [0x4629d4], call 459747 alloc; ebx=
    result; result!=0 -> byte[ebx+0x52]=1
    (@0x4578f3-913); ebx==0 -> ret0;
    else [ebx+0xc]=1, [ebx+0xda]=call
    45b46c (GetCurrentThreadId thunk
    [4734f0]), ret ebx (@0x457913-2e)."""
    if (arg_eax & 0xFFFFFFFF) != 0:
        base = arg_eax & 0xFFFFFFFF
        alloc52 = False
    else:
        base = ret_459747 & 0xFFFFFFFF
        alloc52 = base != 0
    if base == 0:
        return {"ret": 0, "branch": "null_ret0",
                "alloc52": False}
    return {"ret": base, "branch": "block_ready",
            "field_c": 1, "alloc52": alloc52}
def tls_alloc_init_45792f(first_ret: int, word_46283d: int,
                          more_rets: list) -> dict:
    """TLS alloc init @45792f (slice 468):
    [0x4626b0]=TlsAlloc (thunk 45b44e
    [47354c]) (@0x457931-36); ax=word
    [46283d] ah&=0x80: ==0 skip loop
    (@0x45793b-4b); loop while slot!=-1
    and slot<=2 unsigned: re-alloc store
    (@0x45794d-67); ret = (slot!=-1)&0xff
    (@0x457969-7a)."""
    slot = first_ret & 0xFFFFFFFF
    if (word_46283d & 0x8000) != 0:
        for nxt in more_rets:
            if slot == 0xFFFFFFFF or slot > 2:
                break
            slot = nxt & 0xFFFFFFFF
    return {"slot": slot, "ret": 0 if slot == 0xFFFFFFFF else 1}
def alloc_mul_459747(count_eax: int, size_edx: int,
                     ret_4563a4: int) -> dict:
    """Alloc-many @459747 (slice 470):
    size=eax*edx wrap, ebx=size, call
    4563a4 (@0x459747-52); ptr!=0 -> edx=0,
    call 44fa50 zero-fill (@459756-58);
    ret ptr (@45975d-5e)."""
    size = (count_eax * size_edx) & 0xFFFFFFFF
    ptr = ret_4563a4 & 0xFFFFFFFF
    return {"size": size, "ret": ptr, "zeroed_44fa50": ptr != 0}
def thread_register_459673(arg_eax: int, arg_edx_blk: int,
                           alloc_ret: int, ret_45a95a: int,
                           byte52: int, old_head: int) -> dict:
    """Thread register @459673 (slice 470):
    esi=eax key, ebx=edx blk; call lock
    [4626e0]; alloc 459747(1,0x10) (@45968a-8c);
    alloc==0 -> ecx=0 unlock ret0
    (@459691-6c6-c8); call 45a95a(blk)!=0 ->
    free 4543e4(node) ret0 (@459697-a9);
    else [node+8]=blk,[node+4]=key,
    [node+0xc]=byte[blk+0x52] (eax was 0),
    push-front [472a68] (@4596ab-c4), ret1."""
    steps = ["lock4626e0", "alloc459747_1x16"]
    if (alloc_ret & 0xFFFFFFFF) == 0:
        return {"branch": "alloc_fail_ret0", "ret": 0,
                "steps": steps + ["unlock4626e4"]}
    if (ret_45a95a & 0xFFFFFFFF) != 0:
        return {"branch": "exists_free_ret0", "ret": 0,
                "steps": steps + ["check45a95a", "free4543e4_node",
                                  "unlock4626e4"]}
    return {"branch": "registered_ret1", "ret": 1,
            "steps": steps + ["check45a95a", "store_node8_blk",
                              "store_node4_key", "store_nodec_byte52",
                              "push_head472a68", "unlock4626e4"],
            "stores": {"node8": arg_edx_blk & 0xFFFFFFFF,
                       "node4": arg_eax & 0xFFFFFFFF,
                       "nodec": byte52 & 0xFF,
                       "node0": old_head & 0xFFFFFFFF,
                       "head_after": alloc_ret & 0xFFFFFFFF}}
def thread_unregister_4596d4(found: bool, field_c_nonzero: bool,
                             unlock_ret: int, key: int,
                             removed_ptr: int, prev_ptr: int,
                             is_head: bool, next_ptr: int) -> dict:
    """Thread unregister @4596d4 (slice 470):
    ecx=eax key; lock [4626e0]; walk list
    [472a68] via +0 link, slot ptr ebx
    (@4596d9-710); match [node+4]==key:
    [+0xc]!=0 -> free 4543e4([node+8])
    (@4596f1-fa); [slot]=[node+0] unlink,
    free 4543e4(node) (@4596ff-70a); both
    paths call unlock [4626e4], ret eax
    (@459714-1d)."""
    steps = ["lock4626e0", "walk472a68"]
    if not found:
        return {"branch": "not_found",
                "ret": unlock_ret & 0xFFFFFFFF,
                "steps": steps + ["unlock4626e4"]}
    if field_c_nonzero:
        steps = steps + ["free4543e4_field8"]
    stores = {"key": key & 0xFFFFFFFF,
              "removed_ptr": removed_ptr & 0xFFFFFFFF,
              "prev_ptr": prev_ptr & 0xFFFFFFFF,
              "slot_new": next_ptr & 0xFFFFFFFF}
    if is_head:
        stores["head_after"] = next_ptr & 0xFFFFFFFF
    return {"branch": "found_unlink",
            "ret": unlock_ret & 0xFFFFFFFF,
            "steps": steps + ["unlink_headslot", "free4543e4_node",
                              "unlock4626e4"],
            "stores": stores}
def thread_callees_census_459673() -> dict:
    """Thread-list caller census (slice 470,
    E8 scan): 459673 x2, 4596d4 x1 (@4579ef),
    459747 x2 (@457904 thread-block alloc,
    @45968c register)."""
    return {"sites_459673": [0x4579A0, 0x457B30],
            "sites_4596d4": [0x4579EF],
            "sites_459747": [0x457904, 0x45968C]}
def thread_find_44ec90(tid_eax: int, chain_ids: list) -> dict:
    """Thread find @44ec90
    (slice 673): ebx=eax tid;
    call [4626c8] lock SEAM;
    eax=[4728f0] head chain
    (next@+0 id@+4). test je
    unlock [4626cc] SEAM
    eax=ffffffffh ret
    (@44ec94-a1/a3-b0). Loop
    cmp ebx,[node+4] je found;
    eax=[node] next jmp test
    (@44ecb1-b8). Found: unlock
    SEAM, edx=1, eax=ebx call
    44eccf helper SEAM (calls
    44ed55 then 455413, returns
    44ed55 result) ret
    (@44ecba-c7)."""
    steps = ["lock_4626c8_seam"]
    tid = tid_eax & 0xFFFFFFFF
    if len(chain_ids) == 0:
        steps.append("empty_unlock_ret_minus1_seam")
        return {"steps": steps, "branch": "empty_ret_minus1",
                "ret_eax": 0xFFFFFFFF, "found_index": None}
    steps.append("walk_ids")
    for i, cid in enumerate(chain_ids):
        if (cid & 0xFFFFFFFF) == tid:
            steps.append("found_unlock_helper_seams")
            return {"steps": steps, "branch": "found_helper_seam",
                    "ret_eax": None, "found_index": i}
    steps.append("exhausted_unlock_ret_minus1_seam")
    return {"steps": steps, "branch": "not_found_ret_minus1",
            "ret_eax": 0xFFFFFFFF, "found_index": None}
def sprite_thread_init_444f68(eax_in: int, edx_in: int,
                              call1_result: int) -> dict:
    """Sprite thread init @444f68
    (slice 758): push ebx/ecx;
    ecx=eax cb1; ebx=edx cb2;
    edx=45ccb8h 'sprite' eax=
    461e90h desc call 44ab90
    SEAM; [47166ch]=eax store;
    edx=0 eax=471670h call
    44e1a0 SEAM result ignored;
    test ecx jne keep else ecx=
    444f60h zero-stub (31c0 8bc0
    c3); [471684h]=ecx store;
    test ebx jne keep else ebx=
    444f64h ret-stub (c3); [471688h]
    =ebx store; xor eax ret0 pops
    (@444f68-b0)."""
    steps = ["save_cb_regs", "call_44ab90_sprite_seam"]
    steps.append("store_47166c_call44e1a0_seam")
    ecx_default = (eax_in & 0xFFFFFFFF) == 0
    ecx = 0x444F60 if ecx_default else eax_in & 0xFFFFFFFF
    steps.append("store_471684_cb1")
    ebx_default = (edx_in & 0xFFFFFFFF) == 0
    ebx = 0x444F64 if ebx_default else edx_in & 0xFFFFFFFF
    steps.append("store_471688_cb2_ret0")
    return {"steps": steps, "branch": "init_done",
            "ret_eax": 0,
            "stored_47166c": call1_result & 0xFFFFFFFF,
            "stored_471684": ecx, "ecx_default_taken": ecx_default,
            "stored_471688": ebx, "ebx_default_taken": ebx_default}
