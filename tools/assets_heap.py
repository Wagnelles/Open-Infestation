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

import assets_codecs
import assets_core
import assets_float
import assets_thread
import assets_core
from typing import NamedTuple


def pool_insert_44e3b0(head_first: int, head_last: int,
                       pool_enabled: bool, alloc_ptr: int,
                       size_arg: int, head_flags: int,
                       buf_ptr: int) -> dict:
    """FUN_44e3b0 list-pool insert (slice 225): head struct
    {+0 flags byte, +4 elem size, +8 first, +0xc last,
    +0x10 count}; node 12B {+0 buf, +4 next, +8 prev}.
    Node source: pool_enabled ([0x472690] != 0) -> unlink
    recycled node [0x472688] from pool head 0x472680 via
    FUN_44e640 (@0x44e3c7-44e3d2 / @0x44e406-44e411);
    else FUN_44dc20(0xc) (@0x44e3d9-44e3de / @0x44e418-
    44e41d). Empty list: head_first := node, node+8 := 0
    (@0x44e3e3-44e3f0); else tail+4 := node,
    node+8 := old tail (@0x44e422-44e42e). Link: head_last
    := node, node+4 := 0, count++ (@0x44e431-44e43b).
    alloc_ptr == 0 -> fail return 0 (@0x44e427 je).
    size_arg != 0: head+4 := size_arg (@0x44e444); buf =
    FUN_44eb8c(size) if head_flags&1 else FUN_44dc6c(1,
    size) (@0x44e447-44e45c) — buf_ptr seam input;
    node+0 := buf (@0x44e461); buf == 0 -> unlink node
    via FUN_44e5a4, return 0 (@0x44e467-44e476).
    size_arg == 0: node+0 := 0 (@0x44e477). Returns field
    assignments dict (count_delta net of unlink)."""
    src = "pool" if pool_enabled else "fresh"
    if (alloc_ptr & 0xFFFFFFFF) == 0:
        return {"alloc_source": src, "node": 0,
                "head_first": head_first, "head_last": head_last,
                "node_next": None, "node_prev": None,
                "count_delta": 0, "buf_at_node0": None,
                "elem_size": None, "success": False}
    node = alloc_ptr & 0xFFFFFFFF
    if (head_first & 0xFFFFFFFF) == 0:
        new_first, prev = node, 0
    else:
        new_first, prev = head_first & 0xFFFFFFFF, head_last & 0xFFFFFFFF
    elem_size = None
    buf0 = 0
    if size_arg != 0:
        elem_size = size_arg & 0xFFFFFFFF
        buf0 = buf_ptr & 0xFFFFFFFF
        if buf0 == 0:
            # 44e5a4 unlink proceeds for sole node (jbe @44e5c4 to
            # unlink): heads restored, count net 0 (re-verified s502)
            return {"alloc_source": src, "node": node,
                    "head_first": head_first & 0xFFFFFFFF,
                    "head_last": head_last & 0xFFFFFFFF,
                    "node_next": 0, "node_prev": prev,
                    "count_delta": 0, "buf_at_node0": 0,
                    "elem_size": elem_size, "success": False}
    return {"alloc_source": src, "node": node,
            "head_first": new_first, "head_last": node,
            "node_next": 0, "node_prev": prev,
            "count_delta": 1, "buf_at_node0": buf0,
            "elem_size": elem_size, "success": True}
def pool_unlink_44e640(head_first: int, head_last: int,
                       node_prev: int, node_next: int) -> dict:
    """FUN_44e640 list unlink (slice 225): ecx = node+8
    (prev), edx = node+4 (next); prev==0 -> head_first :=
    next (@0x44e64c-44e650) else prev+4 := next
    (@0x44e655); next==0 -> head_last := prev (@0x44e658-
    44e65c) else next+8 := prev (@0x44e661); count--.
    Returns new head_first/head_last/count_delta -1."""
    if (node_prev & 0xFFFFFFFF) == 0:
        new_first = node_next & 0xFFFFFFFF
    else:
        new_first = head_first & 0xFFFFFFFF
    if (node_next & 0xFFFFFFFF) == 0:
        new_last = node_prev & 0xFFFFFFFF
    else:
        new_last = head_last & 0xFFFFFFFF
    return {"head_first": new_first, "head_last": new_last,
            "count_delta": -1}
def pool_insert_at_44e480(head_first: int, anchor_node: int,
                          anchor_off8: int, pool_enabled: bool,
                          alloc_ptr: int) -> dict:
    """FUN_44e480 positioned insert (slice 226), link
    fields only (buf/size tail shared with 44e3b0,
    @0x44e52d-44e568): head_first==0 -> delegate tail
    insert FUN_44e3b0 (@0x44e48a-44e492, kind
    'delegate_tail'). anchor==0 -> head insert: node+4 :=
    old first, old first+8 := node, head_first := node,
    node+8 := 0 (@0x44e4cf-44e4de; alloc fail je before
    stores @0x44e4c9). anchor!=0 -> after insert: node+4
    := anchor, node+8 := old anchor+8, anchor+8 := node,
    old+4 := node or head_first := node if old == 0
    (@0x44e4e7-44e527; anchor+8 store precedes alloc test
    @0x44e511-44e516 — alloc fail corrupts anchor+8 to
    0). Node source pool ([0x472690]) vs fresh 0xc as in
    FUN_44e3b0. Returns assignment dict."""
    src = "pool" if pool_enabled else "fresh"
    base = {"alloc_source": src, "kind": None, "node": None,
            "head_first": head_first & 0xFFFFFFFF,
            "node_f4": None, "node_f8": None,
            "anchor_f8_new": None, "other_link_new": None,
            "success": False}
    if (head_first & 0xFFFFFFFF) == 0:
        base["kind"] = "delegate_tail"
        return base
    node = alloc_ptr & 0xFFFFFFFF
    if (anchor_node & 0xFFFFFFFF) == 0:
        base["kind"] = "head_insert"
        if node == 0:
            return base
        base.update({"node": node, "head_first": node,
                     "node_f4": head_first & 0xFFFFFFFF,
                     "node_f8": 0,
                     "other_link_new": node, "success": True})
        return base
    base["kind"] = "after_insert"
    base["anchor_f8_new"] = node   # stored pre-test @0x44e511
    if node == 0:
        return base
    old8 = anchor_off8 & 0xFFFFFFFF
    base.update({"node": node, "node_f4": anchor_node & 0xFFFFFFFF,
                 "node_f8": old8, "success": True})
    if old8 != 0:
        base["other_link_new"] = node
    else:
        base["head_first"] = node
    return base
def pool_recycle_44e570(head_first: int, head_last: int,
                        node: int) -> dict:
    """FUN_44e570 pool recycle append (slice 228):
    ecx=[head+8] first; ==0 -> head_first := node,
    node+8 := 0 (@0x44e57b-44e580); else last+4 := node,
    node+8 := old last (@0x44e585-44e590). Always:
    head_last := node, node+4 := 0, count++ (@0x44e593-
    44e59d). Pool head here is global 0x472680 (first
    [0x472688], last [0x47268c], count [0x472690] — the
    slice-225 'pool_enabled' tests are count!=0).
    Returns assignment dict."""
    if (head_first & 0xFFFFFFFF) == 0:
        new_first, prev, other = node & 0xFFFFFFFF, 0, None
    else:
        new_first = head_first & 0xFFFFFFFF
        prev = head_last & 0xFFFFFFFF
        other = node & 0xFFFFFFFF   # old last +4 := node
    return {"head_first": new_first,
            "head_last": node & 0xFFFFFFFF,
            "node_f4": 0, "node_f8": prev,
            "other_link_new": other, "count_delta": 1}
def pool_candidate_44ead0(first: int, last: int, node: int) -> dict:
    """FUN_44ead0 pool append via globals (slice 228):
    ecx=[0x472688] first; ==0 -> [0x472688] := node,
    node+8 := ecx @0x44eae4-44eae9; else [0x47268c] last
    +4 := node, node+8 := last @0x44eaee-44eafe. Always
    [0x47268c] := node, node+4 := 0, count[0x472690]++
    (@0x44eb01-44eb0b). Field assignments identical to
    FUN_44e570 — delegates to pool_recycle_44e570."""
    return pool_recycle_44e570(first, last, node)
def pool_pop_first_44eb14(head_count: int, first_next4: int,
                          first_prev8: int,
                          head_first: int, head_last: int) -> dict:
    """FUN_44eb14 pool pop-first (slice 228): count
    [0x472690]==0 -> fresh alloc path (@0x44eb17-44eb1e
    je 0x44eb55 FUN_44dc20(0xc)). Else eax=[0x472688]
    first; edx=[first+8] prev, eax=[first+4] next
    (@0x44eb20-44eb2f); prev==0 -> [0x472688] := next
    (@0x44eb36) else prev+4 := next (@0x44eb3d); next==0
    -> head_last := prev (@0x44eb44) else next+8 := prev
    (@0x44eb49); count-- (@0x44eb4e); return node.
    Returns {source, head_first, head_last, count_delta}."""
    if (head_count & 0xFFFFFFFF) == 0:
        return {"source": "fresh",
                "head_first": head_first & 0xFFFFFFFF,
                "head_last": head_last & 0xFFFFFFFF,
                "count_delta": 0}
    new_first = (first_next4 & 0xFFFFFFFF
                 if (first_prev8 & 0xFFFFFFFF) == 0
                 else head_first & 0xFFFFFFFF)
    new_last = (first_prev8 & 0xFFFFFFFF
                if (first_next4 & 0xFFFFFFFF) == 0
                else head_last & 0xFFFFFFFF)
    return {"source": "pool", "head_first": new_first,
            "head_last": new_last, "count_delta": -1}
DIRTY_POOL_LO = 0x4697B0
DIRTY_POOL_HI = 0x4714B0
def alloc4206d0_case(alloc_eax: int) -> dict:
    """FUN_4206d0 alloc (slice 405):
    ebx=[465d54] saved; eax=0x100 call
    44dc20 (@0x4206d2-dd); ebx=eax;
    [465d54]=eax; !=0 -> [465d4c]=eax
    + ramp fill + rng fill, eax=0
    (@0x42072e); ==0 -> assert 44abe0
    (0x2710) jmp 420730. Census: 1 E8
    caller @0x401bff; free FUN_42073c
    (s404) 1 caller @0x401e66."""
    if (alloc_eax & 0xFFFFFFFF) != 0:
        return {"branch": "stored", "size": 0x100,
                "fill": "identity_ramp",
                "rng_bytes": 256, "ret0": True}
    return {"branch": "assert2710",
            "calls": "call44abe0_2710"}
def ramp_byte_420702(idx: int) -> int:
    """Ramp fill byte (slice 405):
    loop edx=0: byte[buf+edx]=dl;
    edx++ cmp $0x100 jl (@0x420702-10):
    buf[i]=i&0xff for i in 0..255
    (identity ramp, NOT zero-fill)."""
    return idx & 0xFF
def rng_table_addr_42071a(edx: int) -> int:
    """RNG table store (slice 405):
    edx=0; loop: edx++ call 43fa07;
    byte al -> [0x465c2f+edx]; cmp
    $0x100 jl (@0x42071a-2c): stores at
    edx=1..256 -> addrs 0x465c30..
    0x465d2f (256 rng bytes)."""
    return (0x465C2F + edx) & 0xFFFFFFFF
def getter_4206c0(ret_446738: int) -> int:
    """FUN_4206c0 getter (slice 405):
    eax=[0x465c20] call 446738;
    eax&=0xffff ret (@0x4206c0-cf).
    0 E8 callers (indirect)."""
    return ret_446738 & 0xFFFF
def pool_insert_find_44671c(key_word14: int,
                            chain_a: list,
                            chain_b: list) -> dict:
    """FUN_44671c insert find (slice 409):
    unsigned word+0x14 compares (AT&T
    cmp dst,src: ja/jb on reg-mem).
    Chain A (next@+4, edi flag):
    advance while word<key (edi=1,
    holder=that node); stop -> edi!=0
    insert_a via pool 0x471670 call
    44ea14 (@0x4467db-f5/833-36, R1 s409
    proved operand order); edi==0 ->
    chain B (next@+8 @0x446803-29):
    advance while word>key (esi=1);
    esi!=0 insert_b (same 44ea14),
    else none ret (@0x44683b)."""
    key = key_word14 & 0xFFFF
    edi = 0
    holder_a = -1
    for i, w in enumerate(chain_a):
        if (w & 0xFFFF) < key:
            holder_a = i
            edi = 1
            continue
        break
    if edi:
        return {"branch": "insert_a", "holder": holder_a}
    holder_b = -1
    esi = 0
    for j, w in enumerate(chain_b):
        if (w & 0xFFFF) > key:
            holder_b = j
            esi = 1
            continue
        break
    if esi:
        return {"branch": "insert_b", "holder": holder_b}
    return {"branch": "none", "holder": -1}
def pool_insert_44ea14(holder_none: bool,
                       node_prev_none: bool,
                       node_next_none: bool,
                       holder_next_none: bool) -> dict:
    """FUN_44ea14 insert (slice 410):
    edi=head esi=[node+8] prev ecx=
    [node+4] next; unlink: prev==0 ->
    [head+8]=next else [prev+4]=next;
    next==0 -> [head+0xc]=prev else
    [next+8]=prev; count-- (@0x44ea19-
    37, links +4=next +8=prev). Insert:
    holder==0 -> head insert (@0x44ea3e-
    54); else after holder: next=holder
    +4 splice (@0x44ea56-73); count++
    both paths (net delta 0)."""
    steps = []
    steps.append("unlink_headfirst" if node_prev_none
                 else "unlink_prev_next")
    steps.append("unlink_headlast" if node_next_none
                 else "unlink_next_prev")
    steps.append("count_dec")
    if holder_none:
        steps.append("insert_head")
    else:
        steps.append("insert_after")
        steps.append("set_headlast" if holder_next_none
                     else "link_next_prev")
    steps.append("count_inc")
    return {"steps": steps, "count_delta": 0}
def pool_head_refs_471670() -> dict:
    """Pool head refs (slice 411):
    imm32 0x471670 x8 @444f85/444fb6/
    444fca/4450b9/445363/4467fb/44682f/
    446a20 (objdump grep count 8) —
    4467fb/44682f are the s409 insert
    eax loads inside FUN_44671c."""
    return {"imm_refs": [0x444F85, 0x444FB6,
                         0x444FCA, 0x4450B9,
                         0x445363, 0x4467FB,
                         0x44682F, 0x446A20],
            "count": 8}
def pool_append_wrap_44e2d8(node_none: bool) -> dict:
    """FUN_44e2d8 append wrap (slice 420):
    ebx=edx(val); edx=0; call 44e3b0
    (pool insert s225, eax=head)
    (@0x44e2d8-e2); eax==0 -> xor eax
    ret0 (@0x44e2ef-f2); else [eax]=ebx
    datum store eax=1 ret (@0x44e2e6-e8)."""
    if node_none:
        return {"branch": "ret0",
                "steps": ["call44e3b0_mode0"]}
    return {"branch": "stored_ret1",
            "steps": ["call44e3b0_mode0", "store_datum",
                      "ret1"]}
def pool_append_at_44e2f4(node_none: bool) -> dict:
    """FUN_44e2f4 append-at (slice 420):
    ecx=edx; edx=0; call 44e480 (insert
    at s225 delegate); node==0 -> ret0
    (@0x44e2f4-300); else [eax]=ecx
    eax=1 ret (@0x44e302-0a)."""
    if node_none:
        return {"branch": "ret0",
                "steps": ["call44e480_mode0"]}
    return {"branch": "stored_ret1",
            "steps": ["call44e480_mode0", "store_datum",
                      "ret1"]}
def pool_copyin_44e310(node_none: bool) -> dict:
    """FUN_44e310 copy-in (slice 420):
    esi=edx src; edx=ebx size; call
    44e3b0 (@0x44e310-1c); node==0 ->
    je 44e33d (probe tail); else copy
    size bytes src->node: dword phase
    rep movsl shr2 + byte phase rep
    movsb and3 (@0x44e320-31); ret1."""
    if node_none:
        return {"branch": "skip_copy",
                "steps": ["call44e3b0_size"]}
    return {"branch": "copied_ret1",
            "steps": ["call44e3b0_size", "copy_dwords",
                      "copy_bytes", "ret1"]}
def pool_pick_44e37c(index_edx: int, count_head10: int,
                     bufs: list) -> dict:
    """Indexed pick @44e37c (slice 500):
    cmp edx,[head+0x10] jb walk else
    eax^edx=0 ret0 (@44e381-388,a5-ab);
    walk first=[head+8] via next[+4],
    dec index per step (@44e38a-a3);
    null mid-walk -> ret0 (@44e39f,a5);
    found -> eax=[node+0] buf ret
    (@44e3a9). Unsigned compare."""
    idx = index_edx & 0xFFFFFFFF
    if idx >= (count_head10 & 0xFFFFFFFF):
        return {"branch": "index_oob_ret0", "ret": 0}
    if idx < len(bufs):
        return {"branch": "picked_buf",
                "ret": bufs[idx] & 0xFFFFFFFF}
    return {"branch": "walk_null_ret0", "ret": 0}
def pool_copyin_twin_44e344(node_none: bool) -> dict:
    """Copy-in twin @44e344 (slice 500):
    edi=edx src, esi=ebx size, ebx=ecx;
    edx=esi call 44e480 positioned
    insert (@44e346-4e); node==0 ->
    ret0 (@44e355,377); else copy size
    bytes src->node[0] dword+byte phases
    (@44e357-36e); ret1. Twin of s420
    pool_copyin_44e310 via 44e480."""
    if node_none:
        return {"branch": "skip_copy_ret0",
                "steps": ["call44e480_insert"]}
    return {"branch": "copied_ret1",
            "steps": ["call44e480_insert", "copy_dwords",
                      "copy_bytes", "ret1"]}
def pool_alloc_recheck_44e3b0() -> dict:
    """Pool alloc re-verify (slice 500):
    fresh disasm @44e3b0-47f matches
    pool_insert_44e3b0 (s225) exactly:
    empty [head+8]==0 -> node+8=0 pool
    [472690]/44e640 or fresh 44dc20(0xc)
    (@44e3b8-e3); nonempty tail link
    (@44e3f9-42e); count++ (@44e43b);
    size!=0 -> head+4=size, buf via
    44eb8c if flags&1 else 44dc6c(1,size)
    (@44e43e-461); buf==0 -> 44e5a4
    unlink ret0 (@44e467-476)."""
    return {"matches_slice225": True, "empty_site": 0x44E3B8,
            "pool_enabled_global": 0x472690,
            "fresh_alloc": "44dc20_0c", "buf_flag_bit": 0x1,
            "unlink_site": 0x44E467}
def pool_insert_at_full_44e480(head_first: int, head_last: int,
                                anchor_node: int, anchor_off8: int,
                                pool_enabled: bool, alloc_ptr: int,
                                size_arg: int, head_flags: int,
                                buf_ptr: int) -> dict:
    """Positioned insert full @44e480 (slice 501):
    merges s226 link fields with s225 buf
    tail (@44e52d-568): head_first==0 ->
    delegate 44e3b0 tail insert
    (@44e48a-492); anchor==0 head insert
    (@44e4cf-de); else after anchor
    (@44e4e7-527, anchor+8 pre-test store
    corrupts to 0 on alloc fail @44e511);
    count++ @44e52a then size==0 ->
    node0=0 (@44e566), else buf via
    44eb8c flags&1 / 44dc6c(1,size)
    (@44e531-550); buf==0 -> 44e5a4
    unlink ret0 (@44e556-565)."""
    src = "pool" if pool_enabled else "fresh"
    out = {"kind": None, "alloc_source": src, "success": False,
           "ret_node": 0, "node": 0,
           "head_first": head_first & 0xFFFFFFFF,
           "head_last": head_last & 0xFFFFFFFF,
           "node_f4": None, "node_f8": None, "anchor_f8_new": None,
           "other_link_new": None, "count_delta": 0,
           "buf_at_node0": None, "elem_size": None, "steps": []}
    if (head_first & 0xFFFFFFFF) == 0:
        inner = pool_insert_44e3b0(head_first, head_last,
                                   pool_enabled, alloc_ptr, size_arg,
                                   head_flags, buf_ptr)
        out.update({"kind": "delegate_tail", "node": inner["node"],
                    "head_first": inner["head_first"],
                    "head_last": inner["head_last"],
                    "node_f4": inner["node_next"],
                    "node_f8": inner["node_prev"],
                    "count_delta": inner["count_delta"],
                    "buf_at_node0": inner["buf_at_node0"],
                    "elem_size": inner["elem_size"],
                    "success": inner["success"],
                    "ret_node": inner["node"] if inner["success"] else 0,
                    "steps": ["call44e3b0_tail"]})
        return out
    node = alloc_ptr & 0xFFFFFFFF
    link_step = "head_insert_link" if (anchor_node & 0xFFFFFFFF) == 0 \
        else "after_insert_link"
    out["kind"] = "head_insert" if link_step == "head_insert_link" \
        else "after_insert"
    out["steps"] = ["alloc_node_pool" if pool_enabled
                    else "alloc_node_fresh", link_step]
    if link_step == "after_insert_link":
        out["anchor_f8_new"] = node
    if node == 0:
        return out
    out["node"] = node
    if link_step == "head_insert_link":
        out.update({"head_first": node,
                    "node_f4": head_first & 0xFFFFFFFF, "node_f8": 0,
                    "other_link_new": node})
    else:
        old8 = anchor_off8 & 0xFFFFFFFF
        out.update({"node_f4": anchor_node & 0xFFFFFFFF,
                    "node_f8": old8})
        if old8 != 0:
            out["other_link_new"] = node
        else:
            out["head_first"] = node
    out["steps"].append("inc_count")
    if (size_arg & 0xFFFFFFFF) == 0:
        out.update({"buf_at_node0": 0, "count_delta": 1,
                    "success": True, "ret_node": node})
        out["steps"].append("node0_zero")
        return out
    out["elem_size"] = size_arg & 0xFFFFFFFF
    out["steps"].append("buf44eb8c" if (head_flags & 1)
                        else "buf44dc6c1")
    if (buf_ptr & 0xFFFFFFFF) == 0:
        out["buf_at_node0"] = 0
        out["steps"].append("unlink44e5a4")
        # 44e5a4 unlink restores pre-insert links (@44e5cd-e2)
        out["head_first"] = head_first & 0xFFFFFFFF
        out["other_link_new"] = None
        if link_step == "after_insert_link":
            out["anchor_f8_new"] = anchor_off8 & 0xFFFFFFFF
        return out
    out.update({"buf_at_node0": buf_ptr & 0xFFFFFFFF, "count_delta": 1,
                "success": True, "ret_node": node})
    out["steps"].append("store_buf")
    return out
def pool_unlink44_44e5a4(head_first: int, head_last: int,
                          count: int, node_prev: int, node_next: int,
                          head_flags: int, buf_ptr: int) -> dict:
    """Unlink+free @44e5a4 (slice 502):
    eax=[node+8] prev, esi=[head+0x10]
    count, edx=[node+4] next (@44e5ac-b2);
    count==0 -> ret0 (@44e5b5-c6);
    prev==0,next==0,count>1 -> ret0
    (jbe @44e5c4 jumps TO unlink for
    count<=1: sole node proceeds); else
    prev!=0->[prev+4]=next else
    [head+8]=next (@44e5cd-d6), next!=0->
    [next+8]=prev else [head+0xc]=prev
    (@44e5d9-e2); buf=[node+0]: flags&1 ->
    cache return 44e3b0(462354,0) chunk
    (@44e5e7-603), elif flags&4 keep
    (@44e609-615), else 44dc8c free
    (@44e60e-610); node zeroed+recycled
    44e570 (@44e615-62a); count-- ret1
    (@44e632-638)."""
    hf = head_first & 0xFFFFFFFF
    hl = head_last & 0xFFFFFFFF
    cnt = count & 0xFFFFFFFF
    prev = node_prev & 0xFFFFFFFF
    nxt = node_next & 0xFFFFFFFF
    if cnt == 0 or (prev == 0 and nxt == 0 and cnt > 1):
        return {"branch": "guard_noop_ret0", "ret": 0,
                "head_first": hf, "head_last": hl, "count_delta": 0,
                "prev_f4_new": None, "next_f8_new": None,
                "buf_step": None, "steps": []}
    if head_flags & 1:
        buf_step = "cache_return_462354"
    elif head_flags & 4:
        buf_step = "keep_buf"
    else:
        buf_step = "free44dc8c_buf"
    return {"branch": "unlinked_ret1", "ret": 1,
            "head_first": nxt if prev == 0 else hf,
            "head_last": prev if nxt == 0 else hl,
            "count_delta": -1,
            "prev_f4_new": nxt if prev != 0 else None,
            "next_f8_new": prev if nxt != 0 else None,
            "buf_step": buf_step,
            "steps": ["unlink_links", buf_step, "zero_node_recycle",
                      "count_dec"]}
def pool_dispose_all_44e688(node_count: int, head_flags: int,
                            use_callback: bool) -> dict:
    """Dispose all @44e688 (slice 503):
    ebx=[head+8] first (@44e694); loop:
    ecx=[node+4] next saved (@44e69e);
    cb=[esp]!=0 -> call cb([node+0] buf)
    (@44e6a1-a7); cb==0: flags&1 ->
    cache 44e3b0(462354,size0) chunk=buf-4
    (@44e6ac-c6) else 44dc8c free
    (@44e6cc-ce); recycle node via
    44e570 pool 472680 (@44e6d3-da);
    ebx=next loop (@44e6df-e3). Done:
    [head+0xc]=[head+0x10]=[head+8]=0,
    ret 1 always (@44e6e5-f9)."""
    n = node_count & 0xFFFFFFFF
    if n == 0:
        return {"branch": "disposed_ret1", "ret": 1,
                "nodes_processed": 0, "buf_step": None,
                "head_first": 0, "head_last": 0, "count": 0,
                "steps": ["clear_head_fields"]}
    if use_callback:
        buf_step = "callback_buf"
    elif head_flags & 1:
        buf_step = "cache_return_or_free"
    else:
        buf_step = "free44dc8c"
    return {"branch": "disposed_ret1", "ret": 1,
            "nodes_processed": n, "buf_step": buf_step,
            "head_first": 0, "head_last": 0, "count": 0,
            "steps": ["loop_nodes", buf_step, "recycle44e570_each",
                      "clear_head_fields"]}
def pool_dispose_wrap_44e670(head_flags: int) -> dict:
    """Dispose wrapper @44e670 (slice 503):
    test byte[head],4 (@44e671); set ->
    edx=0x44e66c stub cb (lea eax,[eax]
    ret no-op @44e66c), clear -> edx=0;
    call 44e688 (@44e67f)."""
    cb = 0x44E66C if (head_flags & 0xFF) & 4 else 0
    return {"callback": cb,
            "steps": ["test_head_flags4", "call44e688"]}
def pool_recycle_recheck_44e570_640() -> dict:
    """Recycle/unlink recheck (slice 503):
    44e570 matches pool_recycle_44e570
    (s228) exactly (@44e570-5a2: empty
    first==0 -> head_first=node node+8=0;
    else last+4=node node+8=old last;
    always head_last=node node+4=0
    count++ ret node). 44e640 matches
    pool_unlink_44e640 (s225) links
    (@44e640-669) plus ret=node (eax
    saved @44e644, not in s225 dict)."""
    return {"recycle_matches_slice228": True,
            "unlink_matches_slice225": True,
            "recycle_ret": "node", "unlink640_ret": "node",
            "dispose_site": 0x44E688, "wrap_site": 0x44E670}
def strdup_454472(str_len: int, alloc_ptr: int) -> dict:
    """Strdup @454472 (slice 512): esi=edi=
    eax src; scasb strlen ecx=-1-count
    -> not/dec/inc = len+1 (@45447f-48b);
    eax=size call 4563a4 alloc (@45448d);
    edx=eax; ==0 -> ret edx=0 (@454494-96,
    4b0); else copy size bytes src->new
    dword+byte phases (@454498-ac),
    ret new ptr (@4544b0)."""
    steps = ["strlen_scasb", "alloc4563a4_size_len1"]
    size = (str_len + 1) & 0xFFFFFFFF
    if (alloc_ptr & 0xFFFFFFFF) == 0:
        return {"branch": "alloc_fail_ret0", "ret": 0,
                "alloc_size": size, "steps": steps}
    return {"branch": "copied_ret_newptr",
            "ret": alloc_ptr & 0xFFFFFFFF, "alloc_size": size,
            "steps": steps + ["copy_len1"]}
def heap_free_4543e4(ptr: int, unlock_ret: int) -> dict:
    """Heap free @4543e4 front/tail (slice 512):
    esi=eax; ==0 -> ret0 noop (@4543eb-ed
    to 45446c epilogue); else lock call
    [4626d0] (@4543f3), cache-tree walk
    from [4728ec] (@4543f9-426), insert
    via 458c90 (@454437), unlock call
    [4626d8] tail ret passthrough
    (@454466-471). Interior coalesce
    UNVERIFIED (see TRIAGE)."""
    steps = []
    if (ptr & 0xFFFFFFFF) == 0:
        return {"branch": "null_noop_ret0", "ret": 0, "steps": steps}
    steps = ["lock4626d0", "walk_cache_tree", "insert_cache458c90",
             "unlock4626d8"]
    return {"branch": "cached_free_ret_unlock",
            "ret": unlock_ret & 0xFFFFFFFF, "steps": steps}
def heap_insert_front_458c90(ptr: int, size_word: int,
                             next_size_word: int,
                             next_is_tail: bool) -> dict:
    """Heap insert front @458c90 (slice 513):
    eax==0 -> shared ret (@458c96-98);
    esi=ptr-4, eax=[esi] size; al&1==0
    -> ret (@458c9f-a3); al&=0xfe clear
    (@458ca5); edi=esi+eax end;
    test [edi],1 (@458cab): ==0 coalesce
    next free block: edi==[ebx+0xc] ->
    [ebx+0xc]=esi (@458cb3-b8), eax+=
    [edi], [esi]=eax merged (@458cbb-bd),
    unlink next (prev+8/next+4 fixups
    @458cc0-c9), count[ebx+0x1c]--,
    jmp continue insert @458d4e;
    !=0 -> [esi]=eax cleared size store
    (@458cd2), insert position search."""
    if (ptr & 0xFFFFFFFF) == 0:
        return {"branch": "null_ret", "steps": []}
    sw = size_word & 0xFFFFFFFF
    if (sw & 1) == 0:
        return {"branch": "inuse_ret", "steps": ["test_size_bit0"]}
    cleared = sw & 0xFFFFFFFE
    if (next_size_word & 1) == 0:
        return {"branch": "coalesce_next",
                "merged_size": (cleared + (next_size_word & 0xFFFFFFFF)) & 0xFFFFFFFF,
                "tail_updated": bool(next_is_tail),
                "count_delta": -1,
                "steps": ["clear_size_flag", "coalesce_next",
                          "unlink_next_freelist", "count_dec_1c",
                          "continue_insert_458d4e"]}
    return {"branch": "insert_separate", "store_size": cleared,
            "steps": ["clear_size_flag", "store_size",
                      "insert_position_search"]}
def heap_range_gate_458cd2(esi: int, tail_c: int, tail_f4: int,
                           head28: int, tail_f8: int,
                           bin24: int) -> dict:
    """Heap range gates @458cd2 (slice 514):
    edi=[ebx+0xc] tail (@458cd4);
    esi>=tail unsigned (@458cd9 jae):
    edi=[edi+8] (@458ce9); esi<edi jb ->
    pred=edi-node (@458cee); esi>bin24
    [ebx+0x24] ja -> pred=ebx+0x20
    (@458cf0-f6); else bin index.
    esi<tail: esi>[tail+4] ja -> pred
    tail (@458cdb-de); esi<head28
    [ebx+0x28] jb -> pred=head28
    (@458ce0-e5); else bin index."""
    e = esi & 0xFFFFFFFF
    steps = ["cmp_esi_tail"]
    if e >= (tail_c & 0xFFFFFFFF):
        steps.append("cmp_esi_tailf8")
        if e < (tail_f8 & 0xFFFFFFFF):
            return {"branch": "pred_tail_f8", "steps": steps}
        steps.append("cmp_esi_bin24")
        if e > (bin24 & 0xFFFFFFFF):
            return {"branch": "pred_bin20", "steps": steps}
        return {"branch": "to_bin_index", "steps": steps}
    steps.append("cmp_esi_tailf4")
    if e > (tail_f4 & 0xFFFFFFFF):
        return {"branch": "pred_tail", "steps": steps}
    steps.append("cmp_esi_head28")
    if e < (head28 & 0xFFFFFFFF):
        return {"branch": "pred_head28", "steps": steps}
    return {"branch": "to_bin_index", "steps": steps}
def heap_bin_index_458cf8(total18: int, count1c: int) -> dict:
    """Heap bin index @458cf8 (slice 514):
    edx=0; eax=[ebx+0x18] total; ecx=
    [ebx+0x1c] count inc'd (@458cf8-d01);
    eax=total/(count+1) unsigned div;
    ecx=count (dec @458d03); avg>=count
    unsigned jae -> bin search directly
    (@458d06 to 458d2d); else edx=total-
    count; eax*=2; edx>count ja ->
    skip-walk bin=2*avg (@458d08-d15);
    else eax=0 bin0 (@458d13)."""
    total = total18 & 0xFFFFFFFF
    cnt = count1c & 0xFFFFFFFF
    avg = total // ((cnt + 1) & 0xFFFFFFFF)
    steps = ["bin_index_math"]
    if (avg & 0xFFFFFFFF) >= cnt:
        return {"branch": "avg_ge_count", "bin_index": avg,
                "avg": avg, "steps": steps}
    if ((total - cnt) & 0xFFFFFFFF) > cnt:
        return {"branch": "skip_walk", "bin_index": (2 * avg) & 0xFFFFFFFF,
                "avg": avg, "steps": steps}
    return {"branch": "bin0", "bin_index": 0, "avg": avg,
            "steps": steps}
def heap_insert_splice_458d4e(adjacent: bool, size: int,
                              pred_size: int, esi_is_tail: bool,
                              esi_ptr: int, tail_c: int,
                              max10: int, max14: int) -> dict:
    """Heap splice @458d4e (slice 514):
    ecx=[esi] size (@458d51); eax=pred+
    [pred] end cmp esi (@458d57-5b);
    adjacent: ecx+=[pred] merged store
    [pred]=ecx (@458d5d-5f), tail update
    if esi==[ebx+0xc] (@458d61-66), no
    count inc; else inc count[+0x1c] +
    splice links (@458d6d-7b). Common:
    dec [ebx+0x18] (@458d7e); esi<
    [ebx+0xc] and size>max[+0x10] ->
    max10=size (@458d81-8b); size>
    max[+0x14] -> max14=size (@458d8e-93)."""
    eff = size & 0xFFFFFFFF
    steps = []
    if adjacent:
        eff = (eff + (pred_size & 0xFFFFFFFF)) & 0xFFFFFFFF
        steps = ["coalesce_prev", "store_merged_size"]
        if esi_is_tail:
            steps.append("tail_update")
        count_delta = 0
    else:
        steps = ["inc_count_1c", "splice_links"]
        count_delta = 1
    steps += ["dec_total18", "max_bookkeeping"]
    new_max10 = max10 & 0xFFFFFFFF
    if (esi_ptr & 0xFFFFFFFF) < (tail_c & 0xFFFFFFFF) \
            and eff > new_max10:
        new_max10 = eff
    new_max14 = max14 & 0xFFFFFFFF
    if eff > new_max14:
        new_max14 = eff
    return {"effective_size": eff, "count_delta": count_delta,
            "total18_delta": -1, "max10": new_max10,
            "max14": new_max14, "steps": steps}
def heap_skipwalk_458d15(skip_count: int, next_sizes: list) -> dict:
    """Skip-walk @458d15 (slice 515):
    edi=esi+[esi] end (@458d15-19);
    loop: edx=[edi] next size word;
    dl&1==0 -> insert point @458d4e
    (@458d1b-1e je); edx==-1 (0xFFFFFFFF)
    -> fallback @458d2d (@458d20-23 je);
    dl&=0xfe; edi+=edx skip block
    (@458d25-28); dec eax jne loop
    (@458d2a-2b); exhausted -> fallback
    @458d2d. next_sizes beyond list
    precondition: walk finds insert or
    sentinel within supplied sizes."""
    eax = skip_count & 0xFFFFFFFF
    steps = []
    for i, w in enumerate(next_sizes):
        wv = w & 0xFFFFFFFF
        if (wv & 1) == 0:
            return {"branch": "insert_point_found",
                    "blocks_skipped": i, "steps": steps}
        if wv == 0xFFFFFFFF:
            return {"branch": "fallback_sentinel",
                    "blocks_skipped": i, "steps": steps}
        steps.append("skip_block")
        eax = (eax - 1) & 0xFFFFFFFF
        if eax == 0:
            return {"branch": "fallback_count_exhausted",
                    "blocks_skipped": i + 1, "steps": steps}
    return {"branch": "fallback_count_exhausted",
            "blocks_skipped": len(next_sizes), "steps": steps}
def heap_fallback_start_458d2d(esi: int, tail_c: int) -> str:
    """Fallback start @458d2d (slice 515):
    edi=[ebx+0xc] tail; cmp esi,edi
    jae 458d37 keep tail; else
    edi=[ebx+0x28] head28 (@458d30-34)."""
    if (esi & 0xFFFFFFFF) < (tail_c & 0xFFFFFFFF):
        return "head28"
    return "tail"
def heap_fallback_walk_458d37(start_addr: int, chain_addrs: list,
                              esi: int) -> dict:
    """Fallback walk @458d37 (slice 515):
    loop: cmp esi,edi jb insert @458d4e
    (@458d37-39); edi=[edi+0x8] next
    (@458d3b); repeat (@458d42-4c jmp
    458d37). chain_addrs[0] should be
    start_addr, then +8 successors.
    Exhausted chain = hardware fault
    precondition (UNVERIFIED)."""
    steps = []
    e = esi & 0xFFFFFFFF
    for i, node in enumerate(chain_addrs):
        steps.append("cmp_esi_node")
        if e < (node & 0xFFFFFFFF):
            return {"branch": "insert_pred", "pred_index": i,
                    "pred": node & 0xFFFFFFFF, "steps": steps}
        steps.append("advance_next8")
    return {"branch": "walk_exhausted_precondition", "pred": None,
            "steps": steps}
def heap_cache_walk_4543f9(ptr: int, last_node: int,
                           last_end: int, root_chain: list) -> dict:
    """Cache walk @4543f9 (slice 516):
    ecx=[4728ec] last; ==0 -> root
    [462844] (@454401-40c); ecx>esi
    unsigned ja -> root (@454403-05);
    esi<[ecx+8] jb -> found last
    (@454407-0a to 454426). Root loop:
    ebx=[ecx+8]; ecx>esi ja advance
    (@454414-1c); esi<ebx jb found
    (@454418-1a); ecx=[ecx+8] advance,
    ebx=[ecx+8] refresh loop while
    ebx!=0 (@45441c-24); null end ->
    found last node fallthrough
    (@454426). root_chain: (addr,end)
    following +8 links from root."""
    p = ptr & 0xFFFFFFFF
    steps = ["cmp_last_ptr"]
    last = last_node & 0xFFFFFFFF
    if last != 0 and last <= p:
        steps.append("cmp_ptr_lastend")
        if p < (last_end & 0xFFFFFFFF):
            return {"branch": "found_last", "found_node": last,
                    "steps": steps}
    steps.append("start_root_walk")
    found = 0
    for addr, end in root_chain:
        a = addr & 0xFFFFFFFF
        e = end & 0xFFFFFFFF
        steps.append("cmp_node_ptr")
        if a > p:
            steps.append("advance_next8")
            found = a
            continue
        steps.append("cmp_ptr_end")
        if p < e:
            found = a
            break
        steps.append("advance_next8")
        found = a
        if e == 0:
            break
    return {"branch": "found_root_walk", "found_node": found,
            "steps": steps}
def heap_cache_end_update_45444c(found_node: int, found_field14: int,
                                 global_462848: int,
                                 global_46284c: int) -> dict:
    """Cache end update @45444c (slice 516):
    after insert call: [4728ec]=found
    (@454442); cmp ecx,[462848] jae skip
    (@454448-4a); eax=[46284c]; edx=
    [ecx+0x14]; cmp edx,eax jbe skip
    (@454454-56); [46284c]=edx update
    (@454458). All unsigned."""
    steps = ["store_last_4728ec"]
    if (found_node & 0xFFFFFFFF) >= (global_462848 & 0xFFFFFFFF):
        return {"branch": "skip_ge_462848", "updated": False,
                "store_46284C": global_46284c & 0xFFFFFFFF,
                "steps": steps}
    steps.append("cmp_field14_max")
    if (found_field14 & 0xFFFFFFFF) <= (global_46284c & 0xFFFFFFFF):
        return {"branch": "skip_le_max", "updated": False,
                "store_46284C": global_46284c & 0xFFFFFFFF,
                "steps": steps}
    return {"branch": "updated", "updated": True,
            "store_46284C": found_field14 & 0xFFFFFFFF,
            "steps": steps}
def node_caller403d08(count_sub4: int, ret403ce0: int,
                        chain_keys: list, ecx_key: int,
                        ret40f698: int) -> dict:
    """Caller @403d08 (slice 553):
    esi=eax ecx=edx edi=ebx; eax+=4
    call 44e708 (@403d0e-17); cmp
    eax,2 jne 403d4b xor ret0
    (@403d1c-1f); ==2: ebx=esp
    eax=esi call 403ce0 (@403d21-25);
    test eax je 403d4d epilogue ret
    (=403ce0 ret 0) (@403d2a-2c);
    eax=[esi+c] test je 403d4b xor
    (@403d2e-33); loop 403d35:
    edx=[eax] cmp ecx,[edx] je
    403d44 advance (@403d35-39);
    !=: eax=edi call 40f698
    (@403d3b-3d) jmp epilogue ret;
    403d44: eax=[eax+4] test jne
    loop (@403d44-49); fallthrough
    403d4b xor eax epilogue ret.
    chain_keys abstracts [data+0]
    dwords of [esi+c] chain."""
    steps = ["call44e708_sub4", "cmp_count_2_jne"]
    if (count_sub4 & 0xFFFFFFFF) != 2:
        return {"branch": "count_ne2_ret0", "steps": steps, "ret": 0}
    steps += ["call403ce0_find", "test_eax_je"]
    if (ret403ce0 & 0xFFFFFFFF) == 0:
        return {"branch": "find403ce0_zero_ret0", "steps": steps,
                "ret": 0}
    steps += ["load_head_field_c", "test_head_je"]
    if len(chain_keys) == 0:
        return {"branch": "head_null_ret0", "steps": steps, "ret": 0}
    for i, k in enumerate(chain_keys):
        steps.append("cmp_ecx_data0")
        if (k & 0xFFFFFFFF) != (ecx_key & 0xFFFFFFFF):
            steps.append("call40f698_mismatch")
            return {"branch": "walk_mismatch_call40f698",
                    "steps": steps, "ret": ret40f698 & 0xFFFFFFFF,
                    "index": i}
        steps.append("advance_node_field4")
    return {"branch": "walk_exhaust_ret0", "steps": steps, "ret": 0,
            "index": None}
def node_alloc14_403d54(ret44dc6c: int, eax_in: int, edx_in: int,
                          ecx_in: int, ebx_in: int, stack_c: int,
                          glob463918: int) -> dict:
    """Alloc14 @403d54 (slice 553):
    esi=eax edi=edx; edx=0x14 eax=1
    call 44dc6c (@403d54-64); test
    eax jne 403d88 (@403d69-6b);
    ==0: push 0x2710; edx=[463918]
    push edx; call 44abe0 (@403d6d-79);
    add esp,8 xor eax pop ret 4
    (@403d7e-85); !=0 @403d88:
    [eax]=esi [eax+4]=edi [eax+c]=ecx
    [eax+8]=ebx (@403d88-90); ecx=
    [esp+c] [eax+10]=ecx (@403d93-97)
    pop ret 4 (@403d9a-9c), ret=alloc."""
    steps = ["call44dc6c_alloc14", "test_eax_jne"]
    if (ret44dc6c & 0xFFFFFFFF) == 0:
        return {"branch": "alloc_fail_error_ret0",
                "steps": steps + ["call44abe0_error"],
                "error_args": {"pushed1": 0x2710,
                               "pushed2_glob463918": glob463918 & 0xFFFFFFFF},
                "stores": None, "ret": 0}
    return {"branch": "alloc_ok_store_fields",
            "steps": steps + ["store_fields_0_4_8_c_10"],
            "stores": {0x0: eax_in & 0xFFFFFFFF,
                       0x4: edx_in & 0xFFFFFFFF,
                       0x8: ebx_in & 0xFFFFFFFF,
                       0xC: ecx_in & 0xFFFFFFFF,
                       0x10: stack_c & 0xFFFFFFFF},
            "error_args": None, "ret": ret44dc6c & 0xFFFFFFFF}
def node_alloc20_head_403da0(ret44dc20: int) -> dict:
    """Alloc20 head @403da0 (slice 553,
    seam at copy): push ecx/esi/edi;
    esi=eax; eax=0x14 call 44dc20
    (@403da0-aa); test eax je 403dcc
    (@403daf-b1); !=0: ecx=0x14
    edi=eax push edi eax=ecx shr
    ecx,2 (@403db3-bd) rep-movs copy
    follows (past seam)."""
    steps = ["call44dc20_size14"]
    if (ret44dc20 & 0xFFFFFFFF) == 0:
        return {"branch": "alloc_null_403dcc", "steps": steps + [
            "test_eax_je"], "ret": 0}
    return {"branch": "alloc_ok_copy_head",
            "steps": steps + ["test_eax_jne", "push_alloc_ptr"],
            "ret": ret44dc20 & 0xFFFFFFFF}
def node_alloc20_full_403da0(ret44dc20: int) -> dict:
    """Alloc20 full @403da0 (slice 554):
    esi=eax; eax=0x14 call 44dc20
    (@403da0-aa); test eax je 403dcc
    pops ret eax=0 (@403daf-d2);
    !=0: ecx=0x14 edi=eax push edi
    (@403db3-ba); eax=ecx shr ecx,2
    repnz movsd 5 dwords (@403dbb-c0);
    cl=al&3=0 repnz movsb 0 bytes
    (@403dc2-c7); pop edi eax=edi
    (@403dc9-ca) pops ret. Ret =
    alloc ptr (20 bytes copied)."""
    steps = ["call44dc20_size14", "test_eax_je"]
    if (ret44dc20 & 0xFFFFFFFF) == 0:
        return {"branch": "alloc_null_ret0", "steps": steps,
                "copied_bytes": 0, "ret": 0}
    steps += ["rep_movsd_5", "rep_movsb_0", "mov_eax_alloc"]
    return {"branch": "alloc_ok_copied20_retalloc", "steps": steps,
            "copied_bytes": 20, "ret": ret44dc20 & 0xFFFFFFFF}
def node_copy8_40f698(dst_ptr: int, src0: int, src1: int) -> dict:
    """Copy8 @40f698 (slice 554):
    ebx=eax ecx=8 esi=edx edi=eax
    push edi (@40f698-a7); eax=ecx
    shr ecx,2 repnz movsd 2 dwords
    (@40f6a8-ad); cl=al&3=0 repnz
    movsb 0 bytes (@40f6af-b4);
    pop edi eax=ebx pops ret
    (@40f6b6-bd). Ret = dst ptr."""
    return {"steps": ["rep_movsd_2", "rep_movsb_0", "mov_eax_dst"],
            "copied_bytes": 8,
            "dst_dwords": [src0 & 0xFFFFFFFF, src1 & 0xFFFFFFFF],
            "ret": dst_ptr & 0xFFFFFFFF}
def node_point_eq_40f6c0(a_word4: int, a_word6: int,
                           b_word4: int, b_word6: int) -> dict:
    """Point eq @40f6c0 (slice 554):
    bx=word[eax+4] eax+=4 (@40f6c2-c6);
    cx=word[edx+4] edx+=4 (@40f6c9-cd);
    cmp bx,cx jne 40f6e7 xor ret
    (@40f6d0-d3); ax=word[eax+2] (orig
    eax+6) cmp ax,word[edx+2] (orig
    edx+6) jne xor ret (@40f6d5-dd);
    eax=1 pops ret (@40f6df-e6)."""
    steps = ["load_word4_pair", "cmp_word4_jne"]
    if (a_word4 & 0xFFFF) != (b_word4 & 0xFFFF):
        return {"branch": "word4_mismatch_ret0", "steps": steps, "ret": 0}
    steps.append("load_word6_pair")
    if (a_word6 & 0xFFFF) != (b_word6 & 0xFFFF):
        return {"branch": "word6_mismatch_ret0", "steps": steps, "ret": 0}
    return {"branch": "both_match_ret1",
            "steps": steps + ["mov_eax_1"], "ret": 1}
def node_vec_word1c_403dd0(word1c: int, eax_in: int) -> dict:
    """Word1c getter @403dd0 (slice 554):
    ax=word[eax+0x1c] ret (@403dd0-d4):
    upper eax bits passthrough."""
    return {"ret": (eax_in & 0xFFFF0000) | (word1c & 0xFFFF),
            "ax": word1c & 0xFFFF}
def node_const_46391c_403dd8() -> dict:
    """Const getter @403dd8 (slice 554):
    eax=0x46391c ret (@403dd8-dd)."""
    return {"ret": 0x46391C}
def node_add26_403de0(eax_in: int) -> dict:
    """Add26 @403de0 (slice 554):
    eax+=0x26 ret (@403de0-e3)."""
    return {"ret": (eax_in + 0x26) & 0xFFFFFFFF}
def heap_free_poison_44dc8c(ptr: int, ret_call: int) -> dict:
    """Heap free @44dc8c (slice 561):
    push ecx/edx/eax; byte[eax]=0x55
    poison (@44dc8c-8f); call
    [0x4731f0] IAT free (@44dc92);
    pops ret (ret = IAT call result
    passthrough)."""
    return {"steps": ["poison_byte_55", "call_iat4731f0_free"],
            "poison_addr": ptr & 0xFFFFFFFF,
            "ret": ret_call & 0xFFFFFFFF}
def error_gate_453ff7(eax_in: int, ecx_in: int, ebx_in: int,
                      edx_in: int) -> dict:
    """Error gate @453ff7 (slice 566,
    9 callers census): test eax,eax
    jne 454015 plain ret (@453ff7-f9,
    eax!=0 passthrough); eax==0:
    push ecx,ebx,edx,45dac0,462464
    (@453ffb-003); call 452daf
    (@454008); add esp,14 (@45400d);
    jmp 458bd0 (@454010) NO return."""
    steps = ["test_eax_jne"]
    if (eax_in & 0xFFFFFFFF) != 0:
        return {"branch": "eax_nonzero_ret", "steps": steps,
                "ret": eax_in & 0xFFFFFFFF}
    return {"branch": "eax_zero_call452daf_jmp458bd0",
            "steps": steps + ["push_args_5", "call452daf",
                               "add_esp_14", "jmp458bd0"],
            "pushed_consts": [0x45DAC0, 0x462464],
            "regs": {"ecx": ecx_in & 0xFFFFFFFF,
                     "ebx": ebx_in & 0xFFFFFFFF,
                     "edx": edx_in & 0xFFFFFFFF},
            "ret": None}
def pool_init_454020(ret44ab90: int) -> dict:
    """Pool init @454020 (slice 566,
    sole caller @454052): push edx;
    edx=45daec eax=4627f4 call 44ab90
    (@454020-2b); edx=1 [4728e8]=eax
    (@454030-35); word[4627f0]=dx=1
    (@45403a); pop edx ret (@454041-
    42). Ret = 44ab90 result."""
    return {"steps": ["push_edx", "call44ab90_consts", "store_4728e8",
                      "store_word4627f0_1", "pop_edx_ret"],
            "store4728e8": ret44ab90 & 0xFFFFFFFF, "word4627f0": 1,
            "ret": ret44ab90 & 0xFFFFFFFF}
def pool_alloc_454044(size_in: int, word4627f0: int,
                      ret44dc20: int) -> dict:
    """Pool alloc @454044 (slice 566,
    3 callers census): push ebx,edx;
    edx=eax size (@454046); cmp word
    [4627f0],0 jne 454057 else call
    454020 init (@454048-52); cmp
    edx,32 jae 454061 UNSIGNED else
    edx=32 (@454057-5c); lea eax,
    [edx+19] call 44dc20 (@454061-64);
    test eax jne 454086; null: push
    2710, push [4728e8] call 44abe0
    (@45406d-79) add esp,8 xor eax
    pops ret0 (@45407e-85). Layout
    @454086: [eax+10]=0; ebx=eax+18;
    [eax+c]=edx; [eax+4]=ebx; [eax]=
    ebx; [eax+8]=edx; ebx+=edx dec;
    [eax+14]=ebx; pops ret=eax."""
    steps = ["push_ebx_edx", "mov_edx_eax_size"]
    if (word4627f0 & 0xFFFF) == 0:
        steps.append("call454020_init")
    size = size_in & 0xFFFFFFFF
    steps.append("cmp_size_32_jae")
    if size < 0x32:
        steps.append("clamp_size_32")
        size = 0x32
    alloc_size = (size + 0x19) & 0xFFFFFFFF
    steps.append("alloc44dc20_size_plus19")
    if (ret44dc20 & 0xFFFFFFFF) == 0:
        return {"branch": "alloc_null_error_ret0",
                "steps": steps + ["test_alloc_jne", "call44abe0_err2710"],
                "alloc_size": alloc_size, "error_code": 0x2710,
                "ret": 0}
    base = ret44dc20 & 0xFFFFFFFF
    buf = (base + 0x18) & 0xFFFFFFFF
    fields = {0x10: 0, 0x0C: size, 0x04: buf, 0x00: buf, 0x08: size,
              0x14: (buf + size - 1) & 0xFFFFFFFF}
    return {"branch": "alloc_ok_layout",
            "steps": steps + ["test_alloc_jne", "layout_fields"],
            "alloc_size": alloc_size, "fields": fields, "ret": base}
def pool_free_stub_4540a4(tail_ret: int) -> dict:
    """Free stub @4540a4 (slice 566):
    jmp 44dc8c (@4540a4) eax
    passthrough like s560 deref
    tail but without the load."""
    return {"steps": ["jmp44dc8c"], "ret": tail_ret & 0xFFFFFFFF}
def rollback_454374(glob4728e4: int, glob4728e0: int, free0c: int,
                    cursor_off: int, size: int, eax_in: int) -> dict:
    """Rollback @454374 (slice 574):
    push ebx,ecx,edx,esi (@454374-77);
    edx=[4728e0] (@454378); cmp
    [4728e4],0 je 4543b0 (@45437e-85
    skip: [4728e0]=edx unchanged, ret
    eax passthrough). Else edx+=2
    (@454387); loop @45438d: dec edx
    cmp -1 je 4543a8; body: [eax+c]++
    (@454393-9a), ebx=[eax]cursor dec
    cmp buf jae else ebx=end14
    (@454396-a4) [eax]=ebx jmp loop.
    Bodies = glob+2 (dec to -1);
    4543a8: [4728e4]=0; 4543b0:
    [4728e0]=edx (=-1 loop path);
    pops ret eax untouched. Cursor
    rewind = (off-iters) mod size."""
    steps = ["push_regs", "load_glob4728e0", "cmp_glob4728e4_je"]
    if (glob4728e4 & 0xFFFFFFFF) == 0:
        return {"branch": "no_pending_skip_store",
                "steps": steps + ["store_glob4728e0"],
                "glob4728e0_new": glob4728e0 & 0xFFFFFFFF,
                "free_new": free0c & 0xFFFFFFFF,
                "cursor_new": cursor_off, "ret": eax_in & 0xFFFFFFFF}
    steps.append("add_edx_2")
    iters = ((glob4728e0 & 0xFFFFFFFF) + 2) & 0xFFFFFFFF
    for _ in range(iters):
        steps.append("rewind_step_free_inc_cursor_dec")
    steps += ["clear_glob4728e4_zero", "store_glob4728e0_ff"]
    return {"branch": "rollback_done_ret_eax",
            "steps": steps, "iterations": iters,
            "glob4728e4_new": 0, "glob4728e0_new": 0xFFFFFFFF,
            "free_new": (free0c + iters) & 0xFFFFFFFF,
            "cursor_new": (cursor_off - iters) % size if size > 0
            else cursor_off,
            "ret": eax_in & 0xFFFFFFFF}
def pool_free_get_4543bc(field8: int, field0c: int) -> dict:
    """Free getter @4543bc (slice
    574): push edx; edx=eax;
    eax=[eax+8]; sub eax,[edx+c]
    (@4543bc-c2); pop edx; ret.
    Ret = field8-field0c wrapped."""
    return {"steps": ["push_edx", "mov_edx_eax", "sub_fieldc_from_field8",
                      "pop_edx_ret"],
            "ret": (field8 - field0c) & 0xFFFFFFFF}
def pool_count_get_4543c8(field10: int) -> dict:
    """Count getter @4543c8 (slice
    574): mov eax,[eax+10]; ret
    (@4543c8-cb). Ret = field10."""
    return {"steps": ["mov_eax_field10_ret"],
            "ret": field10 & 0xFFFFFFFF}
def pool_reset_4543cc(field8: int) -> dict:
    """Pool reset @4543cc (slice
    574): push edx; edx=eax+18 buf
    (@4543cc-d7); [eax+10]=0 (@4543d0);
    [eax+4]=edx (@4543d7); [eax]=edx
    (@4543da); edx=[eax+8] (@4543dc);
    [eax+c]=edx (@4543df); pop; ret
    (@4543e2-83) eax=size8 value.
    Offsets buf-rel here: cursors 0."""
    return {"steps": ["lea_edx_buf", "store_count10_zero",
                      "store_cursor4_buf", "store_cursor0_buf",
                      "store_free0c_field8"],
            "fields": {0x10: 0, 0x04: 0, 0x00: 0,
                       0x0C: field8 & 0xFFFFFFFF},
            "ret": field8 & 0xFFFFFFFF}
def heap_free_insert_4543e4(ptr: int, chain: list, cached_index: int,
                            ends14: list, glob462848: int,
                            glob46284c: int, ret458c90: int) -> dict:
    """Heap free insert @4543e4 (slice
    575): push regs esi=eax test je
    pops ret (@4543e4-ed null). call
    [4626d0] (@4543f3 lock). ecx=
    [4728ec] cached test je 45440c
    (@4543f9-401); cmp ecx,esi ja
    45440c (@454403-05); cmp esi,
    [ecx+8] jb 454426 found cached
    (@454407-0a). Head ecx=[462844]
    jmp 45441f (@45440c-12): loop
    ebx=[ecx+8]next test jne 454414
    (@45441f-24); next==0 fallthrough
    found=ecx tail (@454426). 454414:
    cmp ecx,esi ja advance (@454414-
    1c: node>ptr skips found test);
    cmp esi,ebx jb found (@454418-1a);
    ecx=[ecx+8] (@45441c). Insert:
    call 458c90(found,esi) (@454426-
    37); [4728ec]=ecx cache (@454442);
    ebp=[462848] cmp ecx,ebp jae skip
    (@45443c-4a); eax=[46284c] edx=
    [ecx+14] cmp edx,eax jbe skip
    else [46284c]=edx (@45444c-58)
    (ret = old [46284c] eax load);
    byte[472a64]=0 (@45445e-60);
    call [4626d8] unlock (@454466);
    pops ret. Chain = node addrs in
    order, ends14 parallel [node+14];
    next(i)=chain[i+1] or 0."""
    steps = ["push_regs", "mov_esi_eax", "test_eax_je"]
    p = ptr & 0xFFFFFFFF
    if p == 0:
        return {"branch": "null_ptr_ret", "steps": steps + ["pops_ret"],
                "ret": 0}
    steps += ["call_glob4626d0_lock", "load_cached4728ec"]
    if not chain:
        return {"branch": "no_nodes_head_null", "steps": steps,
                "ret": None}
    found = None
    steps.append("test_cached_je")
    if 0 <= cached_index < len(chain):
        cnode = chain[cached_index] & 0xFFFFFFFF
        cnext = (chain[cached_index + 1] & 0xFFFFFFFF
                 if cached_index + 1 < len(chain) else 0)
        steps.append("cmp_cached_ptr_ja")
        if not (cnode > p) and p < cnext:
            steps.append("cmp_ptr_cachednext_jb_found")
            found = cached_index
    if found is None:
        steps.append("load_head462844")
        i = 0
        while True:
            steps.append("scan_node")
            nxt = (chain[i + 1] & 0xFFFFFFFF if i + 1 < len(chain) else 0)
            node = chain[i] & 0xFFFFFFFF
            if nxt == 0:
                found = i
                break
            if node > p:
                i += 1
                continue
            if p < nxt:
                found = i
                break
            i += 1
    steps += ["call458c90_insert_found", "store_cache4728ec_found",
              "cmp_found_462848_jae"]
    fnode = chain[found] & 0xFFFFFFFF
    ret = ret458c90 & 0xFFFFFFFF
    glob_new = glob46284c & 0xFFFFFFFF
    if fnode < (glob462848 & 0xFFFFFFFF):
        steps.append("cmp_end14_46284c_jbe")
        end14 = ends14[found] & 0xFFFFFFFF
        if end14 > glob_new:
            steps.append("store_glob46284c_max")
            ret = glob_new
            glob_new = end14
    steps += ["clear_byte472a64", "call_glob4626d8_unlock"]
    return {"branch": "insert_done", "steps": steps,
            "found_index": found, "found_node": fnode,
            "cache4728ec_new": fnode, "glob46284c_new": glob_new,
            "ret": ret}
def heap_free_gates_458c90(ptr: int, size_raw: int, next_word: int,
                           head_c: int, next_prev: int,
                           next_next: int, f1c: int) -> dict:
    """Heap free gates @458c90 (slice
    576): push esi,edi,ecx,ds; mov
    ds,edx (@458c90-94); or eax,eax
    je 458c8b epilogue (@458c96-98);
    esi=eax-4 blk; eax=[esi] size;
    test al,1 je exit (@458c9a-a3
    bit0=0 already-free double-free
    no-op); and al,fe (@458ca5 size
    bit0 cleared); edi=blk+size;
    test [edi],1 jne 458cd2 (@458ca7-
    b1 next bit0=1 in-use -> walk
    seam). Next free: cmp edi,
    [ebx+c]head jne skip else
    [ebx+c]=esi (@458cb3-b8);
    eax+=[edi] merged size [esi]=eax
    (@458cbb-bd); unlink next:
    [prev+8]=nextnext [nextnext+4]=
    prev (@458cc0-c9); [ebx+1c]--
    (@458ccd); jmp 458d4e tail.
    Walk path @458cd2: [esi]=eax
    store size seam. Early exits jmp
    458c8b -> 458d96 pops ret."""
    steps = ["push_regs_mov_ds_edx", "or_eax_je_exit"]
    p = ptr & 0xFFFFFFFF
    if p == 0:
        return {"branch": "exit_null_ptr", "steps": steps}
    steps += ["mov_esi_ptr_minus4", "test_size_al1_je_exit"]
    if (size_raw & 1) == 0:
        return {"branch": "exit_not_inuse", "steps": steps}
    size = size_raw & 0xFFFFFFFE
    steps.append("test_next_word1_jne_walk")
    if (next_word & 1) != 0:
        return {"branch": "next_inuse_walk_seam_458cd2",
                "steps": steps + ["store_blk_size"],
                "blk_size_stored": size}
    blk = (p - 4) & 0xFFFFFFFF
    nxtblk = (blk + size) & 0xFFFFFFFF
    steps.append("cmp_nextblk_head_c")
    head_new = head_c & 0xFFFFFFFF
    if nxtblk == head_new:
        steps.append("store_head_c_blk")
        head_new = blk
    steps += ["merge_next_size", "unlink_next_block", "dec_f1c"]
    return {"branch": "forward_coalesce_to_tail_458d4e",
            "steps": steps, "blk_size_new": (size + next_word) & 0xFFFFFFFF,
            "head_c_new": head_new, "f1c_new": (f1c - 1) & 0xFFFFFFFF,
            "unlink": {"prev_plus8": next_next & 0xFFFFFFFF,
                       "nextnext_plus4": next_prev & 0xFFFFFFFF}}
def heap_link_tail_458d4e(blk: int, blk_size: int, n_node: int,
                          n_size: int, p_node: int, head_c: int,
                          f10: int, f14: int, f18: int,
                          f1c: int) -> dict:
    """Heap link tail @458d4e (slice
    576): edx=[edi+4] ecx=[esi]blk
    size xchg edx,edi eax=edi(new
    node N) add eax,[edi] (@458d4e-59);
    cmp eax,esi(blk) jne 458d6d
    (@458d59-5b): MERGE: ecx+=[edi]
    [edi]=ecx cmp esi,[ebx+c]head
    jne skip else [ebx+c]=edi
    (@458d5d-69) esi=edi jmp tail.
    LINK @458d6d: [ebx+1c]++; [blk+8]=
    edx(P) [blk+4]=edi(N) [N+8]=blk
    edi=edx [edi+4]=blk (@458d6d-7b).
    Tail @458d7e: [ebx+18]--; cmp esi,
    [ebx+c] jae skip; cmp ecx,[ebx+10]
    jbe skip else [ebx+10]=ecx
    (@458d7e-8b); cmp ecx,[ebx+14] jbe
    skip else [ebx+14]=ecx (@458d8e-93);
    pops ret @458d96. Head compare
    uses CURRENT [ebx+c] (post-merge
    update)."""
    steps = ["load_links_xchg", "cmp_n_end_blk_jne"]
    blk_u = blk & 0xFFFFFFFF
    n_u = n_node & 0xFFFFFFFF
    head_new = head_c & 0xFFFFFFFF
    if ((n_u + n_size) & 0xFFFFFFFF) == blk_u:
        steps += ["merge_size_into_n", "store_n_size_new"]
        size_new = (blk_size + n_size) & 0xFFFFFFFF
        if blk_u == head_new:
            steps.append("store_head_c_n")
            head_new = n_u
        esi = n_u
        branch = "merge_prev_done"
        f1c_new = f1c & 0xFFFFFFFF
    else:
        steps += ["inc_f1c", "link_blk_between_p_n"]
        size_new = blk_size & 0xFFFFFFFF
        esi = blk_u
        branch = "link_insert_done"
        f1c_new = (f1c + 1) & 0xFFFFFFFF
    steps.append("dec_f18")
    f10_new = f10 & 0xFFFFFFFF
    f14_new = f14 & 0xFFFFFFFF
    if esi < head_new:
        steps.append("cmp_size_f10_jbe")
        if size_new > f10_new:
            steps.append("store_f10_size")
            f10_new = size_new
    steps.append("cmp_size_f14_jbe")
    if size_new > f14_new:
        steps.append("store_f14_size")
        f14_new = size_new
    return {"branch": branch, "steps": steps, "blk_size_new": size_new,
            "head_c_new": head_new, "f1c_new": f1c_new,
            "f18_new": (f18 - 1) & 0xFFFFFFFF, "f10_new": f10_new,
            "f14_new": f14_new, "ret": None}
def malloc_458be8(size_in: int, head_c: int, f10: int, f14: int,
                  f28: int, f18: int, f1c: int, chain_addrs: list,
                  chain_sizes: list, sentinel_addr: int) -> dict:
    """Malloc core @458be8 (slice 577):
    push esi,edi,ecx,ds mov ds,edx
    (@458be8-ec); size0 je 458c37
    xor ret0 (@458bee-f0,458c37);
    eax+=0xb jb fail carry overflow
    (@458bf2-f5); and al,f8 align8;
    edx=10 sub eax,edx cmc sbb ecx
    and add edx: req=max(16,aligned)
    (@458bf7-05); cmp eax,[ebx+14]
    ja fail (@458c07-0a). esi=[ebx+c]
    edi=[ebx+10]; cmp eax,edi ja
    458c1b (@458c0c-14 unsigned);
    else esi=[ebx+28] edi=0
    (@458c16-19). Loop @458c1b:
    edx=[esi] cmp eax,edx jbe found
    (@458c1d-1f); edi=max(edi,edx)
    via sub/cmc/sbb/and/add (@458c21-
    28); esi=[esi+8] cmp sentinel
    (ebx+20) jne loop (@458c2a-32);
    exhaust: [ebx+14]=edi (@458c34)
    fail ret0. Found @458c3b:
    edx-=eax remainder; [ebx+10]=edi
    (@458c3d); [ebx+18]++ (@458c40);
    ecx=[esi+8]next; cmp edx,10 jb
    whole (@458c46-49). Split:
    edi=esi+eax [ebx+c]=edi [edi]=edx
    [esi]=eax link remainder between
    prev/next (@458c4b-67). Whole:
    [ebx+1c]-- unlink [ebx+c]=prev
    (@458c69-79). Common [esi]|=1
    eax=esi+4 ret (@458c7e-8a).
    Chain in list order from head;
    sentinel=desc+20; f28 start node
    must be in chain (guard)."""
    steps = ["push_regs_mov_ds", "test_size_je_ret0"]
    sz = size_in & 0xFFFFFFFF
    if sz == 0:
        return {"branch": "size_zero_ret0", "steps": steps, "ret": 0}
    steps.append("add_size_11_jb_overflow")
    if sz > 0xFFFFFFF4:
        return {"branch": "size_overflow_ret0", "steps": steps, "ret": 0}
    req = max(0x10, ((sz + 0xB) & 0xFFFFFFFF) & 0xFFFFFFF8)
    steps += ["align8_min16", "cmp_req_f14_ja"]
    if req > (f14 & 0xFFFFFFFF):
        return {"branch": "too_big_ret0", "steps": steps, "ret": 0,
                "request": req}
    steps.append("cmp_req_f10_ja")
    if req > (f10 & 0xFFFFFFFF):
        steps.append("load_head_c_keep_edi")
        start = 0
        edi = f10 & 0xFFFFFFFF
    else:
        steps.append("load_f28_zero_edi")
        if (f28 & 0xFFFFFFFF) not in [a & 0xFFFFFFFF for a in chain_addrs]:
            return {"branch": "f28_not_in_chain", "steps": steps,
                    "request": req, "ret": None}
        start = [a & 0xFFFFFFFF for a in chain_addrs].index(
            f28 & 0xFFFFFFFF)
        edi = 0
    sent = sentinel_addr & 0xFFFFFFFF
    found = None
    for i in range(start, len(chain_addrs)):
        steps.append("scan_block_cmp_jbe")
        bsz = chain_sizes[i] & 0xFFFFFFFF
        if req <= bsz:
            found = i
            break
        steps.append("edi_max_update")
        if bsz > edi:
            edi = bsz
    if found is None:
        steps.append("store_f14_edi_exhaust")
        return {"branch": "no_fit_ret0", "steps": steps, "request": req,
                "f14_new": edi, "ret": 0}
    addr = chain_addrs[found] & 0xFFFFFFFF
    bsz = chain_sizes[found] & 0xFFFFFFFF
    remainder = (bsz - req) & 0xFFFFFFFF
    steps += ["store_f10_edi", "inc_f18"]
    prev_node = (chain_addrs[found - 1] & 0xFFFFFFFF if found > 0
                 else sent)
    next_node = (chain_addrs[found + 1] & 0xFFFFFFFF
                 if found + 1 < len(chain_addrs) else sent)
    if remainder < 0x10:
        steps += ["dec_f1c", "unlink_whole_block"]
        return {"branch": "alloc_whole_ret", "steps": steps,
                "request": req, "found_addr": addr, "ret": (addr + 4) & 0xFFFFFFFF,
                "f10_new": edi, "f18_new": (f18 + 1) & 0xFFFFFFFF,
                "f1c_new": (f1c - 1) & 0xFFFFFFFF,
                "head_c_new": prev_node,
                "unlink": {"prev_plus8": next_node,
                           "next_plus4": prev_node}}
    rem_addr = (addr + req) & 0xFFFFFFFF
    steps += ["split_links_remainder"]
    return {"branch": "alloc_split_ret", "steps": steps, "request": req,
            "found_addr": addr, "ret": (addr + 4) & 0xFFFFFFFF,
            "f10_new": edi, "f18_new": (f18 + 1) & 0xFFFFFFFF,
            "f1c_new": f1c & 0xFFFFFFFF, "head_c_new": rem_addr,
            "remainder": {"addr": rem_addr, "size": remainder,
                          "prev": prev_node, "next": next_node},
            "alloc_size_stored": req}
def heap_walk_458cd2(blk: int, blk_size: int, head: int, chain: list,
                     f18: int, f1c: int, sentinel_addr: int,
                     layout_addrs: list, layout_sizes: list) -> dict:
    """Position walk @458cd2 (slice
    578, desc s577: sentinel=desc+20,
    [+4]=prev/last, [+8]=next/head;
    chain free addrs in order):
    [esi]=eax store (@458cd2).
    edi=[ebx+c]head cmp esi,edi jae
    458ce9 (@458cd4-d9). blk<head:
    cmp esi,[edi+4]prev ja 458d4e
    (@458cdb-de: prev=sentinel);
    edi=[ebx+28] cmp esi,edi jb
    458d4e (@458ce0-e5) -> stop head.
    blk>=head @458ce9: edi=[edi+8]
    headnext cmp esi,edi jb 458d4e
    (@458ce9-ee) stop headnext;
    edi=ebx+20 cmp esi,[ebx+24]last
    ja 458d4e (@458cf0-f6) stop
    sentinel. Else avg @458cf8:
    eax=[ebx+18] ecx=[ebx+1c]+1 div
    ecx dec ecx cmp eax,ecx jae
    458d2d (@458cf8-06 UNSIGNED);
    else skip=2*avg if (f18-cnt)>cnt
    else 0 (@458d08-13); phys-step
    loop @458d19: edi+=size_at(edi)
    (first from blk) test [edi],1 je
    458d4e stop phys block; =-1 ->
    458d2d; else step&=~1 dec skip
    jne loop. Proper @458d2d:
    edi=head; stride loop @458d37
    cmp esi,edi jb 458d4e stop first
    node>blk (sentinel in cycle).
    All compares unsigned."""
    steps = ["store_blk_size_458cd2"]
    sent = sentinel_addr & 0xFFFFFFFF
    hd = head & 0xFFFFFFFF
    b = blk & 0xFFFFFFFF
    layout = {a & 0xFFFFFFFF: s & 0xFFFFFFFF
              for a, s in zip(layout_addrs, layout_sizes)}

    def proper_walk():
        cyc = [a & 0xFFFFFFFF for a in chain] + [sent]
        if not cyc:
            return None
        i = 0
        checked = 0
        while checked <= len(cyc):
            node = cyc[i % len(cyc)]
            steps.append("proper_scan_node_jb")
            if b < node:
                return node
            i += 1
            checked += 1
        return "cycle"

    if b < hd:
        steps.append("cmp_blk_head_jae_fall")
        if b > sent:
            steps.append("cmp_blk_headprev_ja_stop_head")
        else:
            steps.append("cmp_blk_f28_jb_stop_head")
        return {"branch": "walk_done_458d4e", "steps": steps,
                "insert_after": hd}
    steps.append("cmp_blk_head_jae_taken")
    head_next = (chain[1] & 0xFFFFFFFF if len(chain) > 1 else sent)
    steps.append("cmp_blk_headnext_jb")
    if b < head_next:
        return {"branch": "walk_done_458d4e", "steps": steps,
                "insert_after": head_next}
    last = chain[-1] & 0xFFFFFFFF if chain else sent
    steps.append("cmp_blk_last_ja")
    if b > last:
        return {"branch": "walk_done_458d4e", "steps": steps,
                "insert_after": sent}
    cnt = f1c & 0xFFFFFFFF
    steps.append("avg_div_f1c_plus1")
    if ((cnt + 1) & 0xFFFFFFFF) == 0:
        return {"branch": "div_zero_undefined", "steps": steps,
                "ret": None}
    avg = (f18 & 0xFFFFFFFF) // ((cnt + 1) & 0xFFFFFFFF)
    steps.append("cmp_avg_cnt_jae_proper")
    if avg < cnt:
        steps.append("compute_skip_2avg_or_0")
        if ((f18 - cnt) & 0xFFFFFFFF) > cnt:
            skip = (2 * avg) & 0xFFFFFFFF
        else:
            skip = 0
        steps.append("phys_step_loop")
        cur = b
        step = blk_size & 0xFFFFFFFF
        guard = 0
        while True:
            guard += 1
            if guard > len(layout) + 2:
                return {"branch": "walk_exhausted_guard",
                        "steps": steps, "ret": None}
            cur = (cur + step) & 0xFFFFFFFF
            if cur not in layout:
                return {"branch": "layout_miss_undefined",
                        "steps": steps, "ret": None}
            w = layout[cur]
            steps.append("phys_block_flag_check")
            if (w & 1) == 0:
                return {"branch": "walk_done_458d4e", "steps": steps,
                        "insert_after": cur, "avg_skip": skip}
            if w == 0xFFFFFFFF:
                break
            step = w & 0xFFFFFFFE
            skip = (skip - 1) & 0xFFFFFFFF
            if skip == 0:
                break
    steps.append("proper_walk_458d2d")
    res = proper_walk()
    if res == "cycle":
        return {"branch": "walk_cycle_guard", "steps": steps,
                "ret": None}
    if res is None:
        return {"branch": "walk_empty_chain", "steps": steps,
                "ret": None}
    return {"branch": "walk_done_458d4e", "steps": steps,
            "insert_after": res}
def pool_lookup_44e7e4(idx_edx: int, count_10: int,
                       first_nonnull: bool,
                       links_ok_steps: int) -> dict:
    """Pool lookup @44e7e4 (slice
    658): cmp edx,[eax+10h] jb ok
    else eax=0 ret (@44e7e4-e9);
    eax=[eax+8] first; test eax je
    ret eax=0 (@44e7ec-f3); loop
    @44e7fc-fe test edx jne walk:
    eax=[eax+4] dec edx test eax
    je ret (@44e7f4-fa). Returns
    elem ptr (modelled as index)
    or 0. links_ok_steps = max
    non-null +4 hops available."""
    steps = ["count_check_jb"]
    idx = idx_edx & 0xFFFFFFFF
    if idx >= (count_10 & 0xFFFFFFFF):
        steps.append("idx_ge_count_ret0")
        return {"steps": steps, "ret_elem": None, "branch": "idx_oob"}
    steps.append("load_first_link")
    if not first_nonnull:
        steps.append("first_null_ret0")
        return {"steps": steps, "ret_elem": None, "branch": "first_null"}
    steps.append("walk_links")
    remaining = idx
    taken = 0
    while remaining != 0:
        if taken >= links_ok_steps:
            steps.append("link_null_ret0")
            return {"steps": steps, "ret_elem": None,
                    "branch": "link_null"}
        taken += 1
        remaining -= 1
    steps.append("found_ret_elem")
    return {"steps": steps, "ret_elem": idx, "branch": "found"}
def pool_find_44e804(key_edx: int, elem_keys: list) -> dict:
    """Pool find @44e804 (slice
    660): ebx=eax table, eax=edx
    key; edx=[ebx+8] first test
    je 44e829 eax=0 ret (@44e804-
    0e). Loop cmp eax,[edx] jne
    next+4 (@44e810-27); equal:
    eax=ebx call 44e5a4 unlink
    s502 SEAM, eax=1 pop ret
    (@44e814-21). Exhausted:
    eax=0 ret. elem_keys = head
    dwords in chain order."""
    steps = ["load_first"]
    key = key_edx & 0xFFFFFFFF
    if len(elem_keys) == 0:
        steps.append("empty_ret0")
        return {"steps": steps, "branch": "empty_ret0", "ret_eax": 0,
                "found_index": None}
    steps.append("walk_compare")
    for i, k in enumerate(elem_keys):
        if (k & 0xFFFFFFFF) == key:
            steps.append("match_unlink_44e5a4_seam")
            return {"steps": steps, "branch": "found_unlink_seam",
                    "ret_eax": 1, "found_index": i}
        steps.append("next_link")
    steps.append("exhausted_ret0")
    return {"steps": steps, "branch": "not_found_ret0", "ret_eax": 0,
            "found_index": None}
def pool_transfer_44e830(src_nodes: list, dst_nodes: list) -> dict:
    """Pool transfer @44e830
    (slice 661): ebx=eax src-list,
    ecx=edx dst-list; fields +8
    first +c last +10h count.
    Entry edx=[dst+10h] test je
    44e89f pops ret (@44e834-3d).
    Loop while [dst+10h]!=0
    (@44e899-9d jne 44e83f):
    unlink dst head node edi
    (first/prev/next fixups,
    [dst+10h]--) then append to
    src tail (empty: src.first=
    edi, edi.prev=0; else
    last.next=edi, edi.prev=last;
    src.last=edi, edi.next=0,
    [src+10h]++). Drains dst
    head-first into src tail,
    order preserved."""
    steps = ["dst_count_entry_test"]
    src = list(src_nodes)
    dst = list(dst_nodes)
    if len(dst) == 0:
        steps.append("dst_empty_immediate_ret")
        return {"steps": steps, "branch": "dst_empty_immediate",
                "src_out": src, "dst_out": dst,
                "src_count": len(src), "dst_count": 0}
    steps.append("transfer_loop")
    while dst:
        node = dst.pop(0)
        steps.append("unlink_dst_head")
        src.append(node)
        steps.append("append_src_tail")
    return {"steps": steps, "branch": "transferred",
            "src_out": src, "dst_out": dst,
            "src_count": len(src), "dst_count": 0}
def pool_replace_44e8a4(other_flags: int, node_flags: int,
                        size_match: bool,
                        chain_insert_ok: list) -> dict:
    """Node replace @44e8a4
    (slice 662): ebp=eax node,
    ebx=edx other. test BYTE
    [edx],6 jne 44e8c0 eax=0
    (@44e8ad-b0); test BYTE
    [ebp],6 jne eax=0
    (@44e8b2-b6); cmp [ebx+4]
    [ebp+4] je 44e8c4 else
    eax=0 (@44e8b8-be/c0-c2).
    dh=[ebp] byte; test dh,4:
    set edx=44e66c clear edx=0;
    call 44e688 dispose s503
    SEAM (@44e8c4-d7). Walk
    [ebx+8] chain: ecx=[ebp+4]
    size, esi=[src] payload,
    call 44e3b0 insert s500
    SEAM; ok -> memcpy size
    bytes dword+tail SEAM;
    next [ebx+4] (@44e8dc-0c).
    End eax=1 (@44e90e) pops."""
    steps = ["flags_gate_other"]
    of = other_flags & 0xFF
    nf = node_flags & 0xFF
    if of & 0x6:
        steps.append("other_flags_reject0")
        return {"steps": steps, "branch": "rejected_other_flags",
                "ret_eax": 0, "dispose_mode": None, "copies": 0}
    steps.append("flags_gate_node")
    if nf & 0x6:
        steps.append("node_flags_reject0")
        return {"steps": steps, "branch": "rejected_node_flags",
                "ret_eax": 0, "dispose_mode": None, "copies": 0}
    steps.append("size_cmp")
    if not size_match:
        steps.append("size_reject0")
        return {"steps": steps, "branch": "rejected_size",
                "ret_eax": 0, "dispose_mode": None, "copies": 0}
    dispose_mode = 0x44E66C if (nf & 0x4) else 0
    steps.append("dispose_44e688_seam")
    steps.append("walk_chain_insert_copy_seams")
    copies = sum(1 for ok in chain_insert_ok if ok)
    return {"steps": steps, "branch": "replaced", "ret_eax": 1,
            "dispose_mode": dispose_mode, "copies": copies}
def pool_cb_find_payload_44e91c(payloads: list,
                                cb_results: list) -> dict:
    """Callback find-payload
    @44e91c (slice 663): ecx=ebx
    saved arg, ebx=[eax+8] first,
    [esp]=edx callback. Loop:
    edx=ecx, eax=[ebx] payload,
    call [esp] cb SEAM eax=payload
    edx=saved; eax==0 -> eax=ebx
    node jmp done; else ebx=
    [ebx+4] next (@44e92c-40).
    Done: eax!=0 -> eax=[eax]
    payload (@44e944-48); ret
    payload or 0 (empty/exhaust)."""
    steps = ["load_first_cb_seam"]
    if len(payloads) == 0:
        steps.append("empty_ret0")
        return {"steps": steps, "branch": "empty_ret0", "ret": 0,
                "found_index": None}
    steps.append("walk_cb_seam")
    for i, cbr in enumerate(cb_results):
        if (cbr & 0xFFFFFFFF) == 0:
            steps.append("cb_zero_match_deref")
            return {"steps": steps, "branch": "found_payload",
                    "ret": payloads[i] & 0xFFFFFFFF, "found_index": i}
    steps.append("exhausted_ret0")
    return {"steps": steps, "branch": "not_found_ret0", "ret": 0,
            "found_index": None}
def pool_cb_find_node_44e950(node_ids: list,
                             cb_results: list) -> dict:
    """Callback find-node
    @44e950 (slice 663): twin of
    44e91c but returns node ptr:
    [esp]=edx cb, ecx=ebx saved,
    ebx=[eax+8]; loop edx=ecx
    eax=[ebx] call [esp] SEAM;
    eax==0 -> eax=ebx node ret
    (@44e960-71); exhaust/empty
    eax=0 ret (@44e972-7f)."""
    steps = ["load_first_cb_seam"]
    if len(node_ids) == 0:
        steps.append("empty_ret0")
        return {"steps": steps, "branch": "empty_ret0", "ret": 0,
                "found_index": None}
    steps.append("walk_cb_seam")
    for i, cbr in enumerate(cb_results):
        if (cbr & 0xFFFFFFFF) == 0:
            steps.append("cb_zero_match_node")
            return {"steps": steps, "branch": "found_node",
                    "ret": node_ids[i] & 0xFFFFFFFF, "found_index": i}
    steps.append("exhausted_ret0")
    return {"steps": steps, "branch": "not_found_ret0", "ret": 0,
            "found_index": None}
def pool_contains_node_44e980(node_ids: list,
                              target_id: int) -> dict:
    """Contains-node @44e980
    (slice 664): eax=[eax+8]
    first test je 44e998 eax=0;
    loop cmp eax,edx jne next
    [eax+4] (@44e987-96); equal
    eax=1 ret. Node-pointer
    identity compare (dword)."""
    steps = ["load_first"]
    if len(node_ids) == 0:
        steps.append("empty_ret0")
        return {"steps": steps, "branch": "empty_ret0", "ret_eax": 0,
                "found_index": None}
    steps.append("walk_cmp_node")
    tgt = target_id & 0xFFFFFFFF
    for i, n in enumerate(node_ids):
        if (n & 0xFFFFFFFF) == tgt:
            steps.append("match_ret1")
            return {"steps": steps, "branch": "found_ret1",
                    "ret_eax": 1, "found_index": i}
    steps.append("exhausted_ret0")
    return {"steps": steps, "branch": "not_found_ret0", "ret_eax": 0,
            "found_index": None}
def pool_contains_key_44e99c(elem_keys: list, key_edx: int) -> dict:
    """Contains-key @44e99c
    (slice 664): eax=[eax+8]
    first test je 44e9b5 eax=0;
    loop cmp edx,[eax] jne next
    [eax+4] (@44e9a3-b3); equal
    eax=1 ret (@44e9a7-a8).
    Head-dword key compare."""
    steps = ["load_first"]
    if len(elem_keys) == 0:
        steps.append("empty_ret0")
        return {"steps": steps, "branch": "empty_ret0", "ret_eax": 0,
                "found_index": None}
    steps.append("walk_cmp_key")
    key = key_edx & 0xFFFFFFFF
    for i, k in enumerate(elem_keys):
        if (k & 0xFFFFFFFF) == key:
            steps.append("match_ret1")
            return {"steps": steps, "branch": "found_ret1",
                    "ret_eax": 1, "found_index": i}
    steps.append("exhausted_ret0")
    return {"steps": steps, "branch": "not_found_ret0", "ret_eax": 0,
            "found_index": None}
def pool_move_to_tail_44e9b8(nodes: list, node_id: int) -> dict:
    """Move-to-tail @44e9b8
    (slice 665): ecx=eax list,
    esi=edx node. Unlink node:
    prev=[node+8] next=[node+4];
    prev==0 -> [list+8]=next else
    [prev+4]=next; next==0 ->
    [list+c]=prev else
    [next+8]=prev; dec
    [list+10h] (@44e9bb-df).
    Append same list tail: first
    ==0 -> [list+8]=node prev=0
    else last.next=node,
    node.prev=last; [list+c]=
    node, node.next=0, inc count
    (@44e9e2-0d). Count net same.
    Node-absent is caller-guaranteed
    in binary (no check) -> seam."""
    steps = ["unlink_node_fixups"]
    out = list(nodes)
    nid = node_id & 0xFFFFFFFF
    idx = None
    for i, n in enumerate(out):
        if (n & 0xFFFFFFFF) == nid:
            idx = i
            break
    if idx is None:
        steps.append("node_absent_seam")
        return {"steps": steps, "branch": "node_absent_seam",
                "out": out, "count": len(out)}
    node = out.pop(idx)
    steps.append("append_tail_fixups")
    out.append(node)
    return {"steps": steps, "branch": "moved_to_tail",
            "out": out, "count": len(out)}
def pool_move_after_44ea14(nodes: list, node_id: int,
                           after_id) -> dict:
    """Move-after @44ea14
    (slice 666): edi=eax list,
    edx=node, ebx=after-node
    (0=head). Unlink node from
    list first: prev/next/first/
    last fixups, count--
    (@44ea19-37). ebx==0: insert
    head: node.prev=0, node.next=
    oldfirst, oldfirst.prev=node,
    first=node (@44ea3e-54).
    Else: node.next=[after+4],
    after.next=node, node.prev=
    after; next==0 -> last=node
    (@44ea56-6f) else next.prev=
    node (@44ea73). inc count.
    Same list both halves. Absent
    node/after -> seam (binary
    unchecked)."""
    steps = ["unlink_node_fixups"]
    out = list(nodes)
    nid = node_id & 0xFFFFFFFF
    idx = None
    for i, n in enumerate(out):
        if (n & 0xFFFFFFFF) == nid:
            idx = i
            break
    if idx is None:
        steps.append("node_absent_seam")
        return {"steps": steps, "branch": "node_absent_seam",
                "out": out, "count": len(out)}
    node = out.pop(idx)
    if after_id is None:
        steps.append("insert_head")
        out.insert(0, node)
        return {"steps": steps, "branch": "moved_to_head",
                "out": out, "count": len(out)}
    steps.append("insert_after")
    aid = after_id & 0xFFFFFFFF
    aidx = None
    for i, n in enumerate(out):
        if (n & 0xFFFFFFFF) == aid:
            aidx = i
            break
    if aidx is None:
        steps.append("after_absent_seam")
        out.append(node)
        return {"steps": steps, "branch": "after_absent_seam",
                "out": out, "count": len(out)}
    out.insert(aidx + 1, node)
    return {"steps": steps, "branch": "moved_after",
            "out": out, "count": len(out)}
def pool_cb_iterate_44ea80(list_id: int, payloads: list,
                           cb_nonnull: bool) -> dict:
    """Callback iterate @44ea80
    (slice 667): [esp]=edx cb,
    ecx=ebx saved; cb==0 je
    44eaa4 ret eax=list-ptr
    untouched (@44ea89-8b);
    eax=[eax+8] first test je
    ret eax=0 (@44ea8d-92). Loop:
    edx=ecx saved, ebx=[node+4]
    next preloaded, eax=[node]
    payload, call cb SEAM
    (eax=payload, edx=saved-ebx);
    eax=ebx next test jne loop;
    end eax=0 ret (@44ea94-a8)."""
    steps = ["cb_null_test"]
    lid = list_id & 0xFFFFFFFF
    if not cb_nonnull:
        steps.append("cb_null_ret_listptr")
        return {"steps": steps, "branch": "cb_null_ret_listptr",
                "ret_eax": lid, "calls": 0, "cb_arg2": "saved_ebx"}
    if len(payloads) == 0:
        steps.append("empty_ret0")
        return {"steps": steps, "branch": "empty_ret0", "ret_eax": 0,
                "calls": 0, "cb_arg2": "saved_ebx"}
    steps.append("walk_cb_saved_arg_seam")
    return {"steps": steps, "branch": "iterated_ret0", "ret_eax": 0,
            "calls": len(payloads), "cb_arg2": "saved_ebx"}
def pool_cb_iterate_next_44eaac(list_id: int, payloads: list,
                                cb_nonnull: bool) -> dict:
    """Callback iterate-next
    @44eaac (slice 667): twin of
    44ea80 minus saved register:
    [esp]=edx cb test je ret
    eax=listptr (@44eab2-b4);
    first test je eax=0; loop:
    edx=[node+4] NEXT preloaded,
    eax=[node] payload, call cb
    SEAM (eax=payload, edx=next);
    eax=edx next, test jne;
    end eax=0 (@44eabd-cb+)."""
    steps = ["cb_null_test"]
    lid = list_id & 0xFFFFFFFF
    if not cb_nonnull:
        steps.append("cb_null_ret_listptr")
        return {"steps": steps, "branch": "cb_null_ret_listptr",
                "ret_eax": lid, "calls": 0, "cb_arg2": "next_node"}
    if len(payloads) == 0:
        steps.append("empty_ret0")
        return {"steps": steps, "branch": "empty_ret0", "ret_eax": 0,
                "calls": 0, "cb_arg2": "next_node"}
    steps.append("walk_cb_next_arg_seam")
    return {"steps": steps, "branch": "iterated_ret0", "ret_eax": 0,
            "calls": len(payloads), "cb_arg2": "next_node"}
def heap_bestfit_44eb8c(request_ecx: int, block_sizes: list,
                        alloc_ok: bool) -> dict:
    """Best-fit alloc @44eb8c
    (slice 670): ecx=eax request;
    eax=[46235c] desc+8 first
    free node; esi=best-node=0
    ebx=best-size=0 (@44eb92-9d).
    Walk: edx=[[node]] block-size
    head dword; cmp edx,ecx jb
    next (unsigned < request
    skip); ebx(best-size)==0 or
    edx<ebx (jae skip) -> ebx=edx,
    esi=node (@44eba1-b5); next
    [node+4]. NOTE zero-size
    take leaves ebx=0 sentinel,
    so next qualifying block
    takes unconditionally. Fit: unlink node
    from 462354 list, count--,
    44e570 global-insert SEAM,
    zero-fill 44fa50 SEAM
    (ptr=payload+4, size=req),
    ret payload+4 (@44ebc0-0d).
    No fit: alloc 44dc6c(1,
    req+4) SEAM; null ret0;
    else ret block+4 with
    [block]=req stored
    (@44ec0f-26)."""
    steps = ["walk_bestfit_unsigned"]
    req = request_ecx & 0xFFFFFFFF
    best_idx = None
    best_size = 0
    for i, s in enumerate(block_sizes):
        sz = s & 0xFFFFFFFF
        if sz < req:
            steps.append("skip_below_request")
            continue
        if best_size == 0 or sz < best_size:
            best_idx = i
            best_size = sz
            steps.append("new_best")
        else:
            steps.append("keep_best")
    if best_idx is not None:
        steps.append("unlink_insert_zero_seams")
        return {"steps": steps, "branch": "fit_found_seam",
                "best_index": best_idx, "best_size": best_size,
                "req_stored": None, "alloc_null": False}
    steps.append("no_fit_alloc_seam")
    if not alloc_ok:
        steps.append("alloc_null_ret0")
        return {"steps": steps, "branch": "alloc_null_ret0",
                "best_index": None, "best_size": 0,
                "req_stored": None, "alloc_null": True}
    steps.append("alloc_store_size_ret")
    return {"steps": steps, "branch": "no_fit_alloc_stored",
            "best_index": None, "best_size": 0,
            "req_stored": req, "alloc_null": False}
def pool_check_44ec30(header_first: int, header_last: int,
                      header_count: int, links: dict) -> dict:
    """List check @44ec30
    (slice 671): ecx=eax desc;
    eax=[desc+8] first, edx=prev
    0, ebx=count 0. Empty je
    44ec64. Loop: ebx++; prev==0
    skip to prev-cmp; cmp cur,
    [prev+4] jne ret0; cmp prev,
    [cur+8] jne ret0; prev=cur,
    cur=[cur+4] test jne loop
    (@44ec40-62). End: cmp prev,
    [desc+c] last je else ret0;
    cmp ebx,[desc+10h] count je
    eax=1 else ret0 (@44ec64-7a).
    links maps node-id ->
    (prev_id, next_id), 0=None."""
    steps = ["walk_links"]
    walked = 0
    prev = 0
    cur = header_first & 0xFFFFFFFF
    while cur != 0:
        if cur not in links:
            steps.append("missing_node_seam")
            return {"steps": steps, "branch": "missing_node_seam",
                    "ret_eax": 0, "walked": walked}
        pv, nx = links[cur]
        pv &= 0xFFFFFFFF
        nx &= 0xFFFFFFFF
        walked += 1
        if prev != 0:
            if (links.get(prev, (0, 0xFFFFFFFF))[1] & 0xFFFFFFFF) != cur:
                steps.append("prev_next_mismatch")
                return {"steps": steps, "branch": "prev_next_mismatch",
                        "ret_eax": 0, "walked": walked}
        if pv != prev:
            steps.append("cur_prev_mismatch")
            return {"steps": steps, "branch": "cur_prev_mismatch",
                    "ret_eax": 0, "walked": walked}
        prev = cur
        cur = nx
    steps.append("last_cmp")
    if prev != (header_last & 0xFFFFFFFF):
        steps.append("last_mismatch")
        return {"steps": steps, "branch": "last_mismatch",
                "ret_eax": 0, "walked": walked}
    steps.append("count_cmp")
    if walked != (header_count & 0xFFFFFFFF):
        steps.append("count_mismatch")
        return {"steps": steps, "branch": "count_mismatch",
                "ret_eax": 0, "walked": walked}
    steps.append("ok_ret1")
    return {"steps": steps, "branch": "ok_ret1", "ret_eax": 1,
            "walked": walked}
def pool_first_44ec88(first_id: int) -> dict:
    """First getter @44ec88
    (slice 672): eax=[eax+8]
    ret (@44ec88-8b)."""
    return {"steps": ["load_first"], "ret_eax": first_id & 0xFFFFFFFF}
def pool_next_44ec8c(next_id: int) -> dict:
    """Next getter @44ec8c
    (slice 672): eax=[eax+4]
    ret (@44ec8c-8f)."""
    return {"steps": ["load_next"], "ret_eax": next_id & 0xFFFFFFFF}
def heap_size_adjust_458be8(size_eax: int, largest_14: int) -> dict:
    """Heap size adjust head
    @458be8 (slice 705): push
    esi,edi,ecx,ds; ds=edx.
    eax==0 je zero-ret
    (@458bee-f0); eax+=0bh jb
    zero-ret overflow (@458bf2-
    f5); al&=f8h align8;
    edx=10h; eax-=edx; cmc;
    sbb ecx,ecx mask=-CF;
    eax&=ecx; eax+=edx ->
    adj = max(a,10h) (a>=10h keeps
    a-10h then +10h back = a)
    (@458bf7-c05); cmp eax,
    [ebx+14h] ja zero-ret
    (@458c07-0a). Else walk
    free list SEAM (@458c0c+)."""
    steps = ["size_zero_test"]
    size = size_eax & 0xFFFFFFFF
    if size == 0:
        steps.append("zero_ret0")
        return {"steps": steps, "branch": "fail_zero",
                "ret_eax": 0, "adjusted": None}
    steps.append("align8_add11_test")
    t = size + 0xB
    if t > 0xFFFFFFFF:
        steps.append("overflow_ret0")
        return {"steps": steps, "branch": "fail_zero",
                "ret_eax": 0, "adjusted": None}
    a = t & 0xFFFFFFF8
    adj = a if a >= 0x10 else 0x10
    steps.append("adj_vs_largest_test")
    if adj > (largest_14 & 0xFFFFFFFF):
        steps.append("too_big_ret0")
        return {"steps": steps, "branch": "fail_zero",
                "ret_eax": 0, "adjusted": adj}
    steps.append("walk_freelist_seam")
    return {"steps": steps, "branch": "adjusted_ready",
            "ret_eax": None, "adjusted": adj}
def heap_walk_split_458c0c(adj: int, block_sizes: list) -> dict:
    """Heap walk/split @458c0c
    (slice 706): esi=[desc+ch]
    first free, edi=[desc+10h]
    largest-ptr override if
    adj<=edi size (@458c0c-19).
    Loop: edx=[esi] size;
    adj<=edx unsigned jbe fit
    (@458c1b-1f); else edi-=edx
    (cmc mask), next=[esi+8]
    cmp sentinel [desc+20h]
    jne loop (@458c21-34);
    exhausted: [desc+14h]=edi
    recompute-largest, ret0
    (@458c34-39). Fit: rem=
    size-adj; [desc+10h]=edi;
    inc [desc+18h] allocs;
    rem<10h jb whole: unlink
    block, dec [desc+1ch]
    frees (@458c69-79); else
    split: newblk=esi+adj,
    head=newblk, [newblk]=rem,
    [esi]=adj, prev/next links
    (@458c4b-67). Common:
    [esi]|=1 used, ret esi+4
    (@458c7e-8a)."""
    steps = ["walk_freelist_seam"]
    a = adj & 0xFFFFFFFF
    for i, sz in enumerate(block_sizes):
        blk = sz & 0xFFFFFFFF
        if a <= blk:
            rem = blk - a
            steps.append("fit_found")
            if rem < 0x10:
                steps.append("whole_unlink_seam")
                return {"steps": steps, "branch": "whole_seam",
                        "ret_offset": 4, "block_index": i,
                        "remainder": rem}
            steps.append("split_remainder_seam")
            return {"steps": steps, "branch": "split_seam",
                    "ret_offset": 4, "block_index": i,
                    "remainder": rem}
        steps.append("next_block_seam")
    steps.append("exhausted_ret0_seam")
    return {"steps": steps, "branch": "fail_zero",
            "ret_offset": None, "block_index": None,
            "remainder": None}
def heap_bin_walk_458d15(attempts: int, size_words: list) -> dict:
    """Heap bin walk @458d15
    (slice 707): edi=esi+[esi]
    next block; loop edx=[edi]:
    test dl,1 je 458d4e insert
    if free (@458d19-1e);
    cmp edx,ffffffffh je recheck
    (@458d20-23); dl&=feh;
    edi+=edx skip used block;
    dec eax attempts jne loop
    (@458d25-2b); exhausted ->
    recheck @458d2d. attempts=0
    wraps to ffffffffh on first
    dec (bin0 path walks on).
    size_words = successive block
    size words after the freed
    block, address order."""
    steps = ["setup_next_block"]
    eax = attempts & 0xFFFFFFFF
    for i, w in enumerate(size_words):
        w &= 0xFFFFFFFF
        if (w & 1) == 0:
            steps.append("free_found_insert_seam")
            return {"steps": steps, "branch": "free_found",
                    "block_index": i, "attempts_left": eax}
        if w == 0xFFFFFFFF:
            steps.append("sentinel_recheck_seam")
            return {"steps": steps, "branch": "recheck",
                    "block_index": None, "attempts_left": eax}
        eax = (eax - 1) & 0xFFFFFFFF
        steps.append("skip_used_dec_attempts")
        if eax == 0:
            steps.append("exhausted_recheck_seam")
            return {"steps": steps, "branch": "recheck",
                    "block_index": None, "attempts_left": eax}
    steps.append("list_end_recheck_seam")
    return {"steps": steps, "branch": "recheck",
            "block_index": None, "attempts_left": eax}
def heap_recheck_walk_458d2d(esi: int, head_c: int, head28: int,
                             walk_addrs: list) -> dict:
    """Heap recheck walk @458d2d
    (slice 708): edi=[ebx+ch]
    head; cmp esi,edi jae skip
    (@458d2d-32) else edi=
    [ebx+28h] (@458d34). Loop
    @458d37: cmp esi,edi jb
    458d4e insert pred (@458d39);
    edi=[edi+8] next, cmp jb
    insert; 3-hop unroll then
    jmp 458d37 (@458d3b-4c) --
    behavior = plain loop.
    walk_addrs = link-order
    addrs from the start node;
    pred = first addr > esi
    unsigned; walk end ->
    sentinel pred (desc+20h)."""
    steps = ["start_head_test"]
    e = esi & 0xFFFFFFFF
    if e >= (head_c & 0xFFFFFFFF):
        steps.append("start_head")
        start = "head"
    else:
        steps.append("start_head28")
        start = "head28"
    for i, a in enumerate(walk_addrs):
        av = a & 0xFFFFFFFF
        if e < av:
            steps.append("pred_found_insert_seam")
            return {"steps": steps, "branch": "pred_found",
                    "start": start, "pred_index": i,
                    "pred_addr": av}
        steps.append("next_link")
    steps.append("sentinel_pred_seam")
    return {"steps": steps, "branch": "pred_sentinel",
            "start": start, "pred_index": None, "pred_addr": None}
def heap_alloc_44dc20(size_eax: int, ga1_ptr: int,
                      commit1_result: int, ga2_ptr: int,
                      ga3_ptr: int) -> dict:
    """Heap alloc @44dc20
    (slice 713): ebx=eax size;
    push size,0 call [4731ec]
    GlobalAlloc SEAM !=0 ->
    ret ptr (@44dc66 shared).
    Fail: eax=size call 443718
    commit SEAM; cmp eax,ebx
    jae retry (@44dc3a-44) else
    xor eax ret0 (@44dc3e-43).
    Retry: GlobalAlloc(0,size)
    !=0 -> ret (@44dc47-66);
    fail: eax=7fffffffh call
    443718 SEAM; GlobalAlloc
    (0,size) ret whatever
    (@44dc52-66). unsigned
    compares. commit2 result
    discarded (no cmp)."""
    steps = ["globalalloc1_seam"]
    size = size_eax & 0xFFFFFFFF
    if (ga1_ptr & 0xFFFFFFFF) != 0:
        steps.append("ret_ga1")
        return {"steps": steps, "branch": "tier1",
                "tier": 1, "ret_eax": ga1_ptr & 0xFFFFFFFF}
    steps.append("commit1_443718_seam")
    if (commit1_result & 0xFFFFFFFF) < size:
        steps.append("commit_short_ret0")
        return {"steps": steps, "branch": "commit_short_ret0",
                "tier": 0, "ret_eax": 0}
    steps.append("globalalloc2_seam")
    if (ga2_ptr & 0xFFFFFFFF) != 0:
        steps.append("ret_ga2")
        return {"steps": steps, "branch": "tier2",
                "tier": 2, "ret_eax": ga2_ptr & 0xFFFFFFFF}
    steps.append("commit2_443718_seam")
    steps.append("globalalloc3_seam")
    return {"steps": steps, "branch": "tier3",
            "tier": 3, "ret_eax": ga3_ptr & 0xFFFFFFFF}
def heap_calloc_44dc6c(count_eax: int, size_edx: int,
                       ga1_ptr: int, commit1_result: int,
                       ga2_ptr: int, ga3_ptr: int) -> dict:
    """Heap calloc @44dc6c
    (slice 714): ebx=edx;
    imul ebx,eax total=
    size*count 32-bit wrap
    (@44dc6e-73); eax=total
    call 44dc20 alloc s713
    SEAM-composed (@44dc75);
    ecx=eax; test eax je
    ret0-ish exit (@44dc7a-7e);
    xor edx,edx call 44fa50
    memset-zero s630 SEAM
    (eax=ptr ebx=total)
    (@44dc80-82); eax=ecx
    pops ret (@44dc87-8b)."""
    steps = ["imul_total"]
    total = ((count_eax & 0xFFFFFFFF) *
             (size_edx & 0xFFFFFFFF)) & 0xFFFFFFFF
    steps.append("alloc_44dc20_seam")
    alloc = heap_alloc_44dc20(total, ga1_ptr, commit1_result,
                              ga2_ptr, ga3_ptr)
    ptr = alloc["ret_eax"]
    if ptr == 0:
        steps.append("null_skip_memset")
        return {"steps": steps, "branch": "null_ret0",
                "total": total, "ret_eax": 0}
    steps.append("memset_zero_44fa50_seam")
    return {"steps": steps, "branch": "zeroed",
            "total": total, "ret_eax": ptr}
def heap_strdup_44dc9c(data: bytes, ga1_ptr: int,
                       commit1_result: int, ga2_ptr: int,
                       ga3_ptr: int) -> dict:
    """Heap strdup @44dc9c
    (slice 715): esi=edi=eax;
    ecx=ffffffffh eax=0 repnz
    scasb to NUL (@44dc9f-a8);
    not ecx dec ecx lea
    eax,[ecx+1] size=len+1
    (@44dcaa-ad); call 44dc20
    s713 alloc; ecx=ptr test
    je ret0 exit (@44dcb0-b9);
    copy 2 bytes/iter incl NUL
    (@44dcbe-d4); pop edi;
    eax=ecx ret (@44dcd6-db).
    Depiction end w/o NUL maps
    to NUL (seam)."""
    steps = ["strlen_scasb"]
    nul = data.find(0)
    content = data if nul < 0 else data[:nul]
    length = len(content)
    size = length + 1
    steps.append("alloc_44dc20_seam")
    alloc = heap_alloc_44dc20(size, ga1_ptr, commit1_result,
                              ga2_ptr, ga3_ptr)
    ptr = alloc["ret_eax"]
    if ptr == 0:
        steps.append("null_skip_copy")
        return {"steps": steps, "branch": "null_ret0",
                "alloc_size": size, "copied": 0, "ret_eax": 0}
    steps.append("copy_loop_incl_nul")
    return {"steps": steps, "branch": "copied",
            "alloc_size": size, "copied": size, "ret_eax": ptr}
def heap_free_44dc8c(ptr_eax: int, gf_result: int) -> dict:
    """Heap free @44dc8c
    (slice 716): push ecx;
    push edx; push eax;
    BYTE[eax]=55h poison
    (@44dc8f, no null check);
    call [4731f0] GlobalFree
    SEAM (@44dc92); pop edx;
    pop ecx; ret (@44dc99-9b).
    eax after = GlobalFree
    result (discarded by
    callers as seam)."""
    steps = ["push_saves", "poison_byte_55_store",
             "globalfree_seam", "pop_ret"]
    return {"steps": steps, "branch": "freed",
            "poisoned_byte": 0x55,
            "ret_eax": gf_result & 0xFFFFFFFF}
def heap_realloc_44dce0(ptr_eax: int, newsize_edx: int,
                        gr_result: int) -> dict:
    """Heap realloc @44dce0
    (slice 717): push ecx;
    push 2; push edx;
    push eax; call [473200]
    GlobalReAlloc SEAM
    (ptr,size,flags=2)
    (@44dce0-ec); pop ecx;
    ret (@44dcec-ed). eax =
    GlobalReAlloc result."""
    steps = ["push_ecx_save", "push_args_flags2",
             "globalrealloc_seam", "pop_ret"]
    return {"steps": steps, "branch": "realloced",
            "flags_arg": 2,
            "ret_eax": gr_result & 0xFFFFFFFF}
def sprite_link_alloc_445dfc(ff_len: int, arg1_bytes: bytes,
                             arg2: int, arg3: int,
                             entry_ebx_local: int,
                             entry_ecx_ebx: int,
                             alloc_result: int,
                             reporter_result: int,
                             ebxptr_word4: int,
                             ebxptr_word6: int) -> dict:
    """Sprite link alloc @445dfc
    (slice 791): edx=1 eax=[esp]
    len23 local; call 44dc6c calloc
    SEAM (s714); test jne ok; else
    push 2710h push [47166ch] call
    44abe0 reporter SEAM jmp
    epilogue @445f2f ret-result
    (@445dfc-e21). Ok: [a2h]=[a6h]=
    [b6h]=0 [aah]=eax [ba]=0
    [aeh]=[aa]+16h [c2h]=ecx-1 len
    word[c6]=0 alloc words [0]=ffff
    [2]=arg2w [4]=arg3w; eax=[aa]+6
    edx=stored ebx call 44b0c8 SEAM;
    edx = ebx(entry_ecx) ? ebx :
    stored-ebx-local; eax=[aa]+0eh
    call 44b0c8 SEAM; copy len+1
    bytes arg1 -> [aa]+16h movs;
    word[4]=word[storedebxptr+4]
    word[6]=word[storedebxptr+6]
    (@445e26-efd). Next lea seam."""
    steps = ["calloc_44dc6c_seam"]
    alloc = alloc_result & 0xFFFFFFFF
    len23 = (ff_len + 0x17) & 0xFFFFFFFF
    if alloc == 0:
        steps.append("reporter_2710_seam_epilogue_ret")
        return {"steps": steps, "branch": "alloc_fail",
                "ret_eax": reporter_result & 0xFFFFFFFF,
                "calloc_size": len23, "alloc_ptr": None,
                "zero_stores": None, "header_words": None,
                "init1_edx_stored_ebx": None,
                "init2_edx": None, "copied_bytes": None,
                "store4w": None, "store6w": None}
    steps.append("zero_stores_header_words")
    copied = bytes(arg1_bytes[:ff_len + 1]).ljust(ff_len + 1,
                                                  bytes([0]))
    steps.append("init_copies_seam")
    return {"steps": steps, "branch": "alloc_ok_seam",
            "ret_eax": None, "calloc_size": len23,
            "alloc_ptr": alloc,
            "zero_stores": {"a2": 0, "a6": 0, "b6": 0, "ba": 0,
                            "ae": (alloc + 0x16) & 0xFFFFFFFF,
                            "c2_len": ff_len, "c6_word": 0},
            "header_words": [0xFFFF, arg2 & 0xFFFF, arg3 & 0xFFFF],
            "init1_edx_stored_ebx": entry_ebx_local & 0xFFFFFFFF,
            "init2_edx": (entry_ecx_ebx if (entry_ecx_ebx & 0xFFFFFFFF) != 0
                          else entry_ebx_local) & 0xFFFFFFFF,
            "copied_bytes": copied,
            "store4w": ebxptr_word4 & 0xFFFF,
            "store6w": ebxptr_word6 & 0xFFFF}
def sprite_fn447e9c_447e9c(eax_in: int, edx_in: int,
                           g47173c: int,
                           reg447fbc_result: int,
                           reporter1_result: int,
                           alloc_result: int,
                           reporter2_result: int) -> dict:
    """Sprite fn447e9c @447e9c
    (slice 873): push ebx/ecx/esi/
    edi; ecx=eax edi=edx; eax=ecx
    call447fbc SEAM (edx=edx_in);
    eax!=0 -> push ecx push 3 push
    [47173ch] call44abe0 SEAM add
    esp,0ch pops ret=reporter1
    threaded; eax==0 -> edx=24h
    eax=471744h call44e3b0 SEAM;
    eax!=0 -> ebx=20h esi=[eax]
    edx=ecx eax=esi call444b74
    SEAM byte[esi+1fh]=0 eax=0
    [esi+20h]=edi pops ret0;
    eax==0 -> push 2710h push
    [47173ch] call44abe0 SEAM add
    esp,8 pops ret=reporter2
    threaded (@447e9c-447f0c)."""
    steps = ["call447fbc_gate"]
    out = {"steps": steps, "branch": None, "ret_eax": None,
           "reporter_pushes": None, "store20_edi": None,
           "store_byte1f_zero": False}
    if (reg447fbc_result & 0xFFFFFFFF) != 0:
        steps.append("reg_nonzero_reporter1_ret_threaded")
        out["branch"] = "reporter1_ret"
        out["ret_eax"] = reporter1_result & 0xFFFFFFFF
        out["reporter_pushes"] = [g47173c & 0xFFFFFFFF, 3,
                                  eax_in & 0xFFFFFFFF]
        return out
    steps.append("alloc44e3b0_seam_471744_size24")
    if (alloc_result & 0xFFFFFFFF) == 0:
        steps.append("alloc_zero_reporter2_ret_threaded")
        out["branch"] = "reporter2_ret"
        out["ret_eax"] = reporter2_result & 0xFFFFFFFF
        out["reporter_pushes"] = [g47173c & 0xFFFFFFFF, 0x2710]
        return out
    steps.append("call444b74_seam_byte1f0_store20_ret0")
    out["branch"] = "alloc_done_ret0"
    out["ret_eax"] = 0
    out["store20_edi"] = edx_in & 0xFFFFFFFF
    out["store_byte1f_zero"] = True
    return out
def dirty_pool_range_440a85() -> dict:
    """Dirty pool init range (slice 297): loop
    from 0x4697b0 stride 8 linking [node]=node+8
    while count<0xf9f (@0x440a85-440a9a);
    [0x461d8c]=0x4697b0 (@0x440aad). Pool span
    [0x4697b0,0x4714b0) (size/recycle checks
    @0x442061-442068). Returns range facts."""
    return {"base": 0x4697B0, "end": 0x4714B0,
            "nodes": (0x4714B0 - 0x4697B0) // 8,
            "links": 0xF9F, "head_global": 0x461D8C}
