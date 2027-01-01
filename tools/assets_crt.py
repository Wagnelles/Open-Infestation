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
import assets_engine

import assets_codecs
import assets_core
import assets_float
import assets_heap
import assets_thread
import assets_core
from typing import NamedTuple


def crt_initial_cb_452a56(global_4726e4: int) -> dict:
    """Initial callback @452a56 (slice 466):
    mov eax,[0x4726e4]; ret (@0x452a56-5b)
    — returns thread-data base global;
    RNG state = that +0xc via s465 getter.
    Adjacent stubs: 452a5b ret, 452a5c jmp
    45760b, 452a61 jmp 457720."""
    return {"ret": global_4726e4 & 0xFFFFFFFF}
def crt_runtime_cb_4578d0(ret_45b454: int, ret_45963c: int) -> dict:
    """Runtime callback @4578d0 (slice 466):
    push edx=[0x4626b0]; call 45b454;
    result!=0 -> ret it (@0x4578d9-e2,eb);
    result==0 -> call 45963c fallback ret
    (@0x4578e4-e9). Slot rewritten to this
    VA by imm store @457b47 (s465)."""
    if (ret_45b454 & 0xFFFFFFFF) != 0:
        return {"ret": ret_45b454 & 0xFFFFFFFF,
                "src": "lookup45b454"}
    return {"ret": ret_45963c & 0xFFFFFFFF,
            "src": "fallback45963c"}
def callback_slots_4626b4() -> dict:
    """Slot dwords @4626b0 (slice 466):
    [4626b0]=0xffffffff (runtime-cb arg
    source), [4626b4]=0x452a56 initial,
    [4626b8]=[4626bc]=0x452a5b (ret stub),
    [4626c0]=0x452a5c — image bytes."""
    return {"slots": {0x4626B0: 0xFFFFFFFF, 0x4626B4: 0x452A56,
                      0x4626B8: 0x452A5B, 0x4626BC: 0x452A5B,
                      0x4626C0: 0x452A5C}}
def iat_slot_45b454() -> dict:
    """IAT thunk @45b454 (slice 467):
    jmp [0x473554] (@0x45b454-59) — PE
    import slot 1473554 = KERNEL32
    TlsGetValue (objdump -x imports).
    Called by runtime cb @4578d0 with
    arg [0x4626b0] (initial 0xffffffff)."""
    return {"slot": 0x473554, "import": "TlsGetValue"}
def tls_fallback_45963c(init_ret: int, tls_ret: int) -> dict:
    """TLS fallback @45963c (slice 467):
    call 45797b init ([4626b0]==-1 -> 0);
    init==0 -> ret eax=ebx=0 (@0x459641-6a);
    else ebx=TlsGetValue([4626b0]) via
    45b454 (@0x45964c-58); ebx==0 ->
    edx=1,eax=$45dd54 call 45a0cb (alloc,
    ebx preserved) then eax=ebx STILL 0
    (@0x45965e-6d); ebx!=0 -> ret ebx."""
    if (init_ret & 0xFFFFFFFF) == 0:
        return {"ret": 0, "branch": "ret0_noinit"}
    if (tls_ret & 0xFFFFFFFF) != 0:
        return {"ret": tls_ret & 0xFFFFFFFF,
                "branch": "tls_hit"}
    return {"ret": 0, "branch": "ret0_alloc45a0cb"}
def memcpy4_44ae08(dst_eax: int, src_edx: int) -> dict:
    """Memcpy-4 @44ae08 (slice 479):
    ecx=4 forced (@44ae0e); 1 dword +
    0 byte rep movs (@44ae17-24); ret
    eax=dst (@44ae26-27). 42 E8 callers."""
    return {"ret": dst_eax & 0xFFFFFFFF,
            "steps": ["copy4bytes_44ae08"],
            "src": src_edx & 0xFFFFFFFF}
def iat_setfilepointer_45b4b4(ret_iat: int) -> dict:
    """SetFilePointer thunk @45b4b4
    (slice 585): single jmp
    [473544] (@45b4b4). PE import
    parse: KERNEL32.SetFilePointer
    at IAT slot 0x473544 (args from
    455d47/458ff4: handle,offset-lo,
    NULL high-ptr,whence). Ret =
    new position low dword."""
    return {"steps": ["jmp_iat473544_setfilepointer"],
            "iat_slot": 0x473544, "import": "KERNEL32.SetFilePointer",
            "ret": ret_iat & 0xFFFFFFFF}
def memset_fill_44fa50(dst_eax: int, count_ebx: int,
                       byte_dl: int) -> dict:
    """Memset fill @44fa50 (slice
    630): push eax,ecx; dh=dl; shl
    edx,8 dl=dh; shl edx,8 dl=dh
    (@44fa50-5c) byte replicated x4
    into edx fill dword; ecx=ebx
    count (@44fa5e); call 452730
    memset core SEAM (@44fa60);
    pop ecx,eax ret (@44fa65-67) —
    eax restored = dst returned.
    Watcom reg-arg memset wrapper:
    eax=dst ebx=count dl=byte."""
    b = byte_dl & 0xFF
    fill = b | (b << 8) | (b << 16) | (b << 24)
    return {"steps": ["push_regs", "replicate_byte_x4", "mov_ecx_ebx_count",
                      "call452730_memset_seam", "pop_ret"],
            "fill_dword": fill, "count": count_ebx & 0xFFFFFFFF,
            "dst": dst_eax & 0xFFFFFFFF, "ret_eax": dst_eax & 0xFFFFFFFF,
            "callee": 0x452730}
def memset_core_452730(mem: bytearray, mem_base: int, dst: int,
                       count: int, fill_dword: int) -> dict:
    """Memset core @452730 (slice
    638): eax=dst ecx=count edx=
    fill dword. ecx==0 ret
    (@452730-32). CMP [eax],dl dead
    (@452734 flags overwritten).
    Align4 head @452736-41: while
    eax&3: [eax]=dl eax++ ror edx,8
    ecx-- jne. Dword phase: push
    ecx; ecx>>=2; call 452767;
    pop; tail ecx&3: [eax]=dl je;
    [eax+1]=dh je; [eax+2]=dl
    (@452743-5d; third tail byte is
    dl AGAIN). 452767: ecx==0 ret;
    align32 single-dword loop
    @45276b-75; blocks=ecx>>2:
    0 -> rem-tail @4527b7 store
    n&3 dwords singly; dec==1 ->
    store4 @4527a9; unrolled loop
    @452780: 2 stores dec je-end,
    2 stores, cmp BYTE[eax+20h]
    vs dl (flags CLOBBERED by dec
    @452797 — dead compare, NO
    early-out), 2 stores dec,
    2 stores +20h, jne loop while
    blocks!=0 else fallthrough
    store4. Sim on bytearray mem
    (abs addr-base)."""
    M = 0xFFFFFFFF
    steps = ["count0_check"]
    eax = dst & M
    ecx = count & M
    edx = fill_dword & M
    def rd8(a):
        return mem[a - mem_base]
    def wr8(a, v):
        mem[a - mem_base] = v & 0xFF
    def wr32(a, v):
        for i in range(4):
            wr8(a + i, (v >> (8 * i)) & 0xFF)
    def ror8(v):
        return ((v >> 8) | ((v & 0xFF) << 24)) & M
    if ecx == 0:
        steps.append("zero_count_ret")
        return {"steps": steps, "eax_final": eax, "ecx_final": 0}
    steps.append("cmp_first_byte_dead")
    steps.append("align4_head_loop")
    while (eax & 3) != 0:
        wr8(eax, edx & 0xFF)
        eax = (eax + 1) & M
        edx = ror8(edx)
        ecx -= 1
        if ecx == 0:
            break
    steps.append("dword_phase_452767")
    saved_ecx = ecx
    n = ecx >> 2
    # --- 452767 dword fill ---
    if n != 0:
        steps.append("align32_loop")
        while (eax & 0x1F) != 0:
            wr32(eax, edx)
            eax = (eax + 4) & M
            n -= 1
            if n == 0:
                break
        steps.append("blocks_check")
        blocks = n >> 2
        if blocks == 0:
            steps.append("rem_dwords_tail")
            rem = n & 3
            for _ in range(rem):
                wr32(eax, edx)
                eax = (eax + 4) & M
        else:
            blocks -= 1
            if blocks == 0:
                steps.append("one_block_store4")
                for i in range(4):
                    wr32(eax + 4 * i, edx)
                eax = (eax + 0x10) & M
            else:
                steps.append("unrolled_loop")
                while True:
                    wr32(eax, edx)
                    wr32(eax + 4, edx)
                    blocks -= 1
                    wr32(eax + 8, edx)
                    wr32(eax + 12, edx)
                    if blocks == 0:
                        eax = (eax + 0x10) & M
                        steps.append("blocks_done_store4")
                        for i in range(4):
                            wr32(eax + 4 * i, edx)
                        eax = (eax + 0x10) & M
                        break
                    _look = rd8(eax + 0x20)  # cmp flags clobbered by dec: dead
                    wr32(eax + 0x10, edx)
                    wr32(eax + 0x14, edx)
                    blocks -= 1
                    wr32(eax + 0x18, edx)
                    wr32(eax + 0x1C, edx)
                    eax = (eax + 0x20) & M
                    if blocks != 0:
                        continue
                    steps.append("blocks_done_fallthrough_store4")
                    for i in range(4):
                        wr32(eax + 4 * i, edx)
                    eax = (eax + 0x10) & M
                    break
            steps.append("rem_dwords_tail")
            for _ in range(n & 3):
                wr32(eax, edx)
                eax = (eax + 4) & M
    steps.append("tail_bytes_dl_dh_dl")
    ecx = saved_ecx & 3
    if ecx == 0:
        steps.append("tail_none_done")
        return {"steps": steps, "eax_final": eax, "ecx_final": 0}
    wr8(eax, edx & 0xFF)
    ecx -= 1
    if ecx == 0:
        return {"steps": steps, "eax_final": eax, "ecx_final": ecx}
    wr8(eax + 1, (edx >> 8) & 0xFF)
    ecx -= 1
    if ecx == 0:
        return {"steps": steps, "eax_final": eax, "ecx_final": ecx}
    wr8(eax + 2, edx & 0xFF)
    return {"steps": steps, "eax_final": eax, "ecx_final": 0}
def iat_findfirstfilea_45b5a4(ret_iat: int) -> dict:
    """FindFirstFileA thunk
    @45b5a4 (slice 724): single
    jmp [4734d8] (@45b5a4).
    PE import parse: KERNEL32
    .FindFirstFileA at IAT slot
    0x4734D8. Open call of
    44dd09 stream-open. Ret
    HANDLE passthrough (INVALID
    HANDLE_VALUE=-1 on fail)."""
    return {"steps": ["jmp_iat4734d8_findfirstfilea"],
            "iat_slot": 0x4734D8,
            "import": "KERNEL32.FindFirstFileA",
            "ret": ret_iat & 0xFFFFFFFF}
def iat_findclose_45b59e(ret_iat: int) -> dict:
    """FindClose thunk @45b59e
    (slice 724): single jmp
    [4734d4] (@45b59e). PE
    import parse: KERNEL32
    .FindClose at IAT slot
    0x4734D4. Close call of
    44dd09 mode-fail path.
    Ret BOOL passthrough."""
    return {"steps": ["jmp_iat4734d4_findclose"],
            "iat_slot": 0x4734D4,
            "import": "KERNEL32.FindClose",
            "ret": ret_iat & 0xFFFFFFFF}
def vsprintf_head_4443d0(arg1_present: bool,
                          arg2_present: bool, fmt0: int,
                          buf0: int, count_result: int) -> dict:
    """Vsprintf head @4443d0
    (slice 748): pushes sub
    esp,104h; [esp+100h]=0
    countslot (@4443e3-e5);
    edx=arg1 [esp+120h] test
    je fail0 (@4443ec-ee/fb);
    ecx=arg2 [esp+124h] test
    jne body else fail0
    (@4443f0-f9/fb xor eax
    jmp epilogue @4444df).
    cl=[ecx] fmt0 test je
    countret (@444402-0d/d8);
    BYTE[edx]==0 je countret
    (@444413-16). Else copy/
    format loop SEAM @44441c+.
    Countret @4444d8: eax=
    [esp+100h] count; epilogue
    pops ret (@4444d8-eb)."""
    steps = ["frame_setup_count0"]
    if (not arg1_present) or (not arg2_present):
        steps.append("null_arg_ret0")
        return {"steps": steps, "branch": "null_arg",
                "ret_eax": 0}
    steps.append("first_byte_checks")
    if (fmt0 & 0xFF) == 0 or (buf0 & 0xFF) == 0:
        steps.append("empty_first_ret_count")
        return {"steps": steps, "branch": "empty_first",
                "ret_eax": count_result & 0xFFFFFFFF}
    steps.append("copy_format_loop_seam")
    return {"steps": steps, "branch": "loop_seam",
            "ret_eax": count_result & 0xFFFFFFFF}
def vsprintf_dispatch_44444c(cl: int) -> dict:
    """Vsprintf dispatch
    @44444c (slice 749):
    [eax]=0 tmp term; cmp
    cl,53h 'S' jb sub /
    jbe S-handler (@44444f-54);
    cmp cl,64h 'd' jb other /
    jbe d-handler; cmp cl,73h
    's' je S-handler; else
    other (@444456-66). Sub
    @444468: cmp 20h jb other;
    jbe other; cmp 44h 'D' je
    d-handler; else other.
    S/s -> 444476 string-copy
    handler; d/D -> 4444a9
    int-format handler; other
    -> 4444c7 reload cl loop."""
    c = cl & 0xFF
    steps = ["dispatch_cmp"]
    if c == 0x53 or c == 0x73:
        steps.append("handler_string_444476_seam")
        return {"steps": steps, "branch": "string_handler",
                "ret_eax": None}
    if c == 0x64 or c == 0x44:
        steps.append("handler_dword_4444a9_seam")
        return {"steps": steps, "branch": "dword_handler",
                "ret_eax": None}
    steps.append("reload_loop_4444c7_seam")
    return {"steps": steps, "branch": "reload_loop",
            "ret_eax": None}
def vsprintf_literal_444426(buf: bytes, fmt: bytes,
                            cl: int) -> dict:
    """Vsprintf literal run
    @444426 (slice 749):
    entry bl=buf[0] test je
    dispatch-skip (@44441c-24/
    44c); cmp cl,fmt[j] je
    copy: bl=buf[i] tmp+=bl;
    fmt++ buf++ bh=buf[i]
    bh==0 -> dispatch
    (@444426-3f); loop cmp.
    fmt[j]!=cl -> dispatch
    (@444441-4a/44c tmp NUL).
    Returns tmp prefix +
    indices + exit reason."""
    steps = ["entry_buf0_check"]
    clb = cl & 0xFF
    def byte_at(bs, idx):
        return bs[idx] if idx < len(bs) else 0
    tmp = bytearray()
    i = 0
    j = 0
    if byte_at(buf, 0) == 0:
        steps.append("empty_buf_dispatch")
        return {"steps": steps, "branch": "dispatch",
                "tmp": bytes(tmp), "buf_index": i,
                "fmt_index": j, "exit_reason": "buf0_empty"}
    while True:
        steps.append("cmp_fmt_cl")
        if byte_at(fmt, j) != clb:
            steps.append("fmt_mismatch_dispatch")
            return {"steps": steps, "branch": "dispatch",
                    "tmp": bytes(tmp), "buf_index": i,
                    "fmt_index": j, "exit_reason": "fmt_mismatch"}
        steps.append("copy_byte")
        tmp.append(byte_at(buf, i))
        i += 1
        j += 1
        if byte_at(buf, i) == 0:
            steps.append("buf_exhausted_dispatch")
            return {"steps": steps, "branch": "dispatch",
                    "tmp": bytes(tmp), "buf_index": i,
                    "fmt_index": j, "exit_reason": "buf_exhausted"}
def vsprintf_string_handler_444476(tmp: bytes,
                                   count: int) -> dict:
    """Vsprintf string handler
    @444476 (slice 751): esi=esp
    tmp buf; edi=[ebp+0] vararg
    out ptr; push edi save; loop
    copies [esi]/[esi+1] pairs to
    [edi]/[edi+1] until copied
    byte==0 incl (@44447c-92);
    pop edi; count[esp+100h]++;
    ebp+=4 vararg adv; jmp reload
    @4444c7 (@444494-a7). Past-end
    byte_at depiction = 0."""
    steps = ["handler_string_copy"]
    out = bytearray()
    i = 0
    while True:
        b = tmp[i] if i < len(tmp) else 0
        out.append(b)
        i += 1
        if b == 0:
            break
    steps.append("count_inc_vararg_adv4")
    steps.append("reload_4444c7_seam")
    return {"steps": steps, "branch": "reload",
            "out": bytes(out), "copied": i,
            "ret_count": (count + 1) & 0xFFFFFFFF,
            "vararg_advance": 4}
def vsprintf_dword_handler_4444a9(tmp: bytes, table: list,
                                  count: int) -> dict:
    """Vsprintf dword handler
    @4444a9 (slice 751): eax=esp
    tmp; call atoi 4523db (s750
    composed); ebx=[ebp+0] vararg
    out ptr; [ebx]=eax dword store;
    count[esp+100h]++; ebp+=4;
    fallthrough reload @4444c7
    (@4444a9-c7)."""
    steps = ["handler_dword_call_atoi_4523db"]
    r = assets_engine.atoi_4523db(tmp, table)
    steps.append("store_dword_inc_count_vararg4")
    steps.append("reload_4444c7_seam")
    return {"steps": steps, "branch": "reload",
            "stored_dword": r["ret_eax"],
            "atoi_index": r["index"],
            "ret_count": (count + 1) & 0xFFFFFFFF,
            "vararg_advance": 4}
def vsprintf_reload_4444c7(fmt_byte: int, buf_byte: int,
                           count: int) -> dict:
    """Vsprintf reload @4444c7
    (slice 751): ecx=[esp+124h]
    fmt ptr; cl=[ecx]; test cl
    jne 444413; else countret
    @4444d8 eax=count (@4444c7-d8).
    @444413 cmp [edx] buf byte,0
    je countret; else loop head
    @44441c SEAM (@444413-22)."""
    steps = ["reload_fmt_byte"]
    if (fmt_byte & 0xFF) == 0:
        steps.append("fmt_end_countret")
        return {"steps": steps, "branch": "countret",
                "ret_eax": count & 0xFFFFFFFF}
    steps.append("buf_byte_check_444413")
    if (buf_byte & 0xFF) == 0:
        steps.append("buf_empty_countret")
        return {"steps": steps, "branch": "countret",
                "ret_eax": count & 0xFFFFFFFF}
    steps.append("loop_head_seam")
    return {"steps": steps, "branch": "loop_head",
            "ret_eax": None}
def sprite_fn45b05c(entry_eax: int, entry_edx: int,
                      entry_ebx: int,
                      seam_45b066_ret: int) -> dict:
    """Wrap45b05c fn
    @45b05c (slice 1647;
    after fn45afed ret;
    bare ret; from
    fn45af98): push ebx;
    ebx=edx; call
    45b066 SEAM (1648);
    pop ebx; ret eax
    kept (@45b05c-
    45b065)."""

    M = 0xFFFFFFFF
    steps = ["push_ebx_mov_ebx_edx", "call45b066_seam",
             "pop_ebx_ret"]
    return {"steps": steps, "branch": "wrapped",
            "ret_eax": seam_45b066_ret & M,
            "ebx_after": entry_ebx & M,
            "ebx_at_call": entry_edx & M}
def sprite_fn45b066(entry_eax: int, entry_esi: int,
                      a_lo: int, a_hi: int, b_lo: int,
                      b_hi: int, seam_fmt_table: list,
                      seam_45b18f_ret: int) -> dict:
    """FloatCore45b066 fn
    @45b066 (slice 1648;
    after fn45b05c ret;
    bare ret; eax=flags,
    edx=tblA*, ebx=tblB*):
    push ebp/ecx/esi sub
    20h; ecx=eax; copy
    [edx]/[edx+4] ->
    [ebp-20h], [ebx]/
    [ebx+4] -> [ebp-18h].
    esi kind by flags
    priority: cl&40h=1,
    cl&80h=2, ch&1=3,
    ch&8=4, ch&2=6,
    ch&4=5 else entry
    esi kept. eax=
    table462a14[flags&
    1Fh] SEAM list ->
    [ebp-24h]; [ebp-28h]
    =esi. Value [ebp-
    10h]: ch&10h ->
    -inf ([45e01c] fchs);
    ch&20h -> 0.0;
    ch&40h -> 1.0;
    ch&80h -> +inf bits
    ([45e01c]lo/[45e020]
    lo); else tblB
    double copy. lea
    eax,[ebp-28h]; call
    45b18f SEAM; ret its
    eax (@45b066-
    45b140)."""

    import struct as _st
    M = 0xFFFFFFFF
    steps = ["push_frame_copies"]
    flags = entry_eax & M
    cl = flags & 0xFF
    ch = (flags >> 8) & 0xFF
    esi = entry_esi & M
    steps.append("kind_select")
    if cl & 0x40:
        esi = 1
    elif cl & 0x80:
        esi = 2
    elif ch & 0x01:
        esi = 3
    elif ch & 0x08:
        esi = 4
    elif ch & 0x02:
        esi = 6
    elif ch & 0x04:
        esi = 5
    fmt_ptr = seam_fmt_table[flags & 0x1F] & M
    steps.append("value_select")
    if ch & 0x10:
        vbits = 0xFFF0000000000000
        branch = "neginf"
    elif ch & 0x20:
        vbits = 0
        branch = "zero"
    elif ch & 0x40:
        vbits = 0x3FF0000000000000
        branch = "one"
    elif ch & 0x80:
        vbits = 0x7FF0000000000000
        branch = "posinf"
    else:
        vbits = (b_lo & M) | ((b_hi & M) << 32)
        branch = "copy_b"
    steps.append("call45b18f_seam")
    return {"steps": steps, "branch": branch,
            "ret_eax": seam_45b18f_ret & M,
            "kind_esi": esi, "fmt_ptr": fmt_ptr,
            "value_bytes": _st.pack("<Q", vbits),
            "argA_bytes": _st.pack("<II", a_lo & M, a_hi & M),
            "argB_bytes": _st.pack("<II", b_lo & M, b_hi & M)}
def sprite_fn45b141(entry_eax: int) -> dict:
    """SetHook45b141 fn
    @45b141 (slice 1649;
    after fn45b066 ret;
    bare ret): mov
    [462a74h],eax; ret
    eax kept (@45b141-
    45b146)."""

    M = 0xFFFFFFFF
    return {"steps": ["store_462a74"], "branch": "stored",
            "ret_eax": entry_eax & M,
            "mem": {0x462A74: entry_eax & M}}
def sprite_fn45b147(entry_eax: int, entry_edx: int,
                      seam_table45e094: list,
                      seam_45b1c3_ret: int,
                      seam_4562e1_ret: int) -> dict:
    """KindMsg45b147 fn
    @45b147 (slice 1650;
    after fn45b141 ret;
    bare ret; eax=kind,
    edx=buf*): push
    ebx/ecx/esi; esi=eax;
    ecx=edx; eax=2; call
    45b1c3 SEAM (1652)
    -> ebx base. eax=esi;
    edx=ebx; eax=[eax*4
    +45e094h] table SEAM;
    call 45b1e2 SEAM
    disc. eax=45de91h
    (' in'); call 45b1e2.
    eax=ecx; call 45b1e2.
    eax=0Ah; edx=ebx;
    call 4562e1 SEAM
    (1401); pops; ret its
    eax (@45b147-
    45b18e)."""

    M = 0xFFFFFFFF
    steps = ["push_regs_setup", "call45b1c3_seam"]
    base = seam_45b1c3_ret & M
    steps.append("call45b1e2_kind_str")
    first = seam_table45e094[entry_eax & M] & M
    steps.append("call45b1e2_in_str")
    steps.append("call45b1e2_buf")
    steps.append("call4562e1_newline")
    return {"steps": steps, "branch": "done",
            "ret_eax": seam_4562e1_ret & M, "base_ebx": base,
            "calls45b1e2": [first, 0x45DE91,
                            entry_edx & M]}
def sprite_fn45b18f(kind: int, fmt_ptr: int,
                      value_bits: int, seam_hook_ret: int,
                      seam_tab45e094: list,
                      seam_45b1c3_ret: int,
                      seam_4562e1_ret: int,
                      seam_455148_ret: int,
                      seam_45515b_ret: int) -> dict:
    """HookDispatch45b18f fn
    @45b18f (slice 1651;
    after fn45b147 ret;
    bare ret; eax=&struct
    from fn45b066):
    push ebx/edx; ebx=
    eax; call [462a74h]
    hook SEAM (1649
    setter); eax!=0 ->
    fld [ebx+18h] value
    ret hook eax. ==0:
    edx=[ebx+4] fmt;
    eax=[ebx] kind; call
    45b147 (1650 model)
    disc; [ebx]==1 ->
    call 455148 (model)
    else 45515b (model);
    fld value; pops; ret
    callee eax (@45b18f-
    45b1bd)."""

    M = 0xFFFFFFFF
    steps = ["push_regs", "call_hook_seam"]
    if (seam_hook_ret & M) != 0:
        steps.append("fld_value_hook_ret")
        return {"steps": steps, "branch": "hook_ret",
                "ret_eax": seam_hook_ret & M,
                "fpu_top_bits": value_bits
                & 0xFFFFFFFFFFFFFFFF}
    steps.append("call45b147_msg")
    sprite_fn45b147(kind & M, fmt_ptr & M, seam_tab45e094,
                    seam_45b1c3_ret & M, seam_4562e1_ret & M)
    if (kind & M) == 1:
        steps.append("call455148")
        assets_engine.sprite_fn455148(0)
        ret = seam_455148_ret & M
    else:
        steps.append("call45515b")
        assets_engine.sprite_fn45515b(0)
        ret = seam_45515b_ret & M
    steps.append("fld_value_ret")
    return {"steps": steps, "branch": "msg_ret",
            "ret_eax": ret,
            "fpu_top_bits": value_bits
            & 0xFFFFFFFFFFFFFFFF}
def sprite_fn45b1c3(entry_eax: int) -> dict:
    """TablePtr45b1c3 fn
    @45b1c3 (slice 1652;
    after fn45b18f ret
    + jmp 45b26f tail;
    bare ret): push edx;
    cmp eax,3; jbe
    UNSIGNED ok; else
    eax=0 ret. edx=eax;
    eax<<=2; eax-=edx;
    eax<<=2; eax+=edx;
    eax+=eax (=26*eax);
    eax+=462430h; pop
    edx; ret (@45b1c3-
    45b1e1)."""

    M = 0xFFFFFFFF
    eax = entry_eax & M
    if eax > 3:
        return {"steps": ["push_edx_cmp3ja"], 
                "branch": "out_of_range", "ret_eax": 0}
    ret = (26 * eax + 0x462430) & M
    return {"steps": ["push_edx_cmp3jbe", "scale26_add_base"],
            "branch": "in_range", "ret_eax": ret}
def sprite_fn45b1e2(entry_eax: int, entry_edx: int,
                      str_bytes: bytes, file_dword8: int,
                      file_byte_d: int,
                      seam_fputc_rets: list,
                      seam_455c0c_ret: int) -> dict:
    """Fputs45b1e2 fn
    @45b1e2 (slice 1653;
    after fn45b1c3 ret;
    bare ret; eax=str*,
    edx=FILE*): push 5
    regs; ecx=eax
    ebx=edx; eax=
    [edx+10h]; call
    [4626b8h] lock SEAM;
    [edx+8]==0 ->
    eax=ebx call 4560a6
    SEAM disc. ah=
    BYTE[ebx+0Dh];
    edi=0; ah&4!=0:
    dl=ah&F9h dh=dl|2;
    edi=1; [ebx+0Dh]=dh.
    ebp=ecx esi=0; loop:
    al=[ecx]==0 done;
    edx=ebx ecx++; call
    4562e1 SEAM fputc
    list; ==-1 esi=-1
    done; loop. edi!=0:
    al=[ebx+0Dh]&F9h;
    ah=al|4; [ebx+0Dh]=
    ah; esi==0 ->
    eax=ebx call 455c0c
    SEAM esi=eax. esi==0
    -> esi=ecx-ebp
    (count). eax=
    [ebx+10h]; call
    [4626bch] unlock
    SEAM; eax=esi ret
    (@45b1e2-45b26e)."""

    M = 0xFFFFFFFF
    steps = ["push_regs_lock"]
    mem = {}
    stores = []
    if (file_dword8 & M) == 0:
        steps.append("call4560a6_init")
    edi = 0
    ah = file_byte_d & 0xFF
    cur = ah
    if ah & 0x04:
        steps.append("flag_clear_set_store")
        dh = ((ah & 0xF9) | 0x02) & 0xFF
        edi = 1
        addr = (entry_edx + 0xD) & M
        mem[addr] = dh
        stores.append((addr, dh))
        cur = dh
    steps.append("loop_fputc")
    esi = 0
    it = iter(seam_fputc_rets)
    pos = 0
    src = bytes(str_bytes)
    while True:
        ch = src[pos] if pos < len(src) else 0
        if ch == 0:
            break
        pos += 1
        r = next(it) & M
        if r == 0xFFFFFFFF:
            esi = 0xFFFFFFFF
            break
    if edi != 0:
        steps.append("flag_restore_store")
        ah2 = ((cur & 0xF9) | 0x04) & 0xFF
        addr = (entry_edx + 0xD) & M
        mem[addr] = ah2
        stores.append((addr, ah2))
        if esi == 0:
            steps.append("call455c0c_flush")
            esi = seam_455c0c_ret & M
    if esi == 0:
        steps.append("count_chars")
        esi = pos
    steps.append("unlock_ret")
    return {"steps": steps, "branch": "done",
            "ret_eax": esi & M, "mem": mem, "stores": stores,
            "chars_written": pos}
def sprite_fn45b26f() -> dict:
    """RetZero45b26f fn
    @45b26f (slice 1654;
    after fn45b1e2 ret;
    jmp target from
    fn45b1be): xor
    eax,eax; ret (trailing
    00 00 pad bytes
    @45b272 data)
    (@45b26f-45b271)."""

    return {"steps": ["xor_eax_ret"], "branch": "ret0",
            "ret_eax": 0}
def sprite_fn45b274(seam_ret: int) -> dict:
    """IatJmp45b274 fn
    @45b274 (slice 1655):
    jmp DWORD PTR
    [4731d4h] tail-jump
    (@45b274-45b279)."""

    return {"steps": ["jmp_iat_4731d4"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b27a(seam_ret: int) -> dict:
    """IatJmp45b27a fn
    @45b27a (slice 1656):
    jmp DWORD PTR
    [4731e0h] tail-jump
    (@45b27a-45b27f)."""

    return {"steps": ["jmp_iat_4731e0"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b280(seam_ret: int) -> dict:
    """IatJmp45b280 fn
    @45b280 (slice 1657):
    jmp DWORD PTR
    [473134h] tail-jump
    (@45b280-45b285)."""

    return {"steps": ["jmp_iat_473134"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b286(seam_ret: int) -> dict:
    """IatJmp45b286 fn
    @45b286 (slice 1658):
    jmp DWORD PTR
    [473114h] tail-jump
    (@45b286-45b28b)."""

    return {"steps": ["jmp_iat_473114"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b28c(seam_ret: int) -> dict:
    """IatJmp45b28c fn
    @45b28c (slice 1659):
    jmp DWORD PTR
    [473124h] tail-jump
    (@45b28c-45b291)."""

    return {"steps": ["jmp_iat_473124"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b292(seam_ret: int) -> dict:
    """IatJmp45b292 fn
    @45b292 (slice 1660):
    jmp DWORD PTR
    [473118h] tail-jump
    (@45b292-45b297)."""

    return {"steps": ["jmp_iat_473118"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b298(seam_ret: int) -> dict:
    """IatJmp45b298 fn
    @45b298 (slice 1661):
    jmp DWORD PTR
    [47312ch] tail-jump
    (@45b298-45b29d)."""

    return {"steps": ["jmp_iat_47312c"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b29e(seam_ret: int) -> dict:
    """IatJmp45b29e fn
    @45b29e (slice 1662):
    jmp DWORD PTR
    [473128h] tail-jump
    (@45b29e-45b2a3)."""

    return {"steps": ["jmp_iat_473128"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b2a4(seam_ret: int) -> dict:
    """IatJmp45b2a4 fn
    @45b2a4 (slice 1663):
    jmp DWORD PTR
    [473120h] tail-jump
    (@45b2a4-45b2a9)."""

    return {"steps": ["jmp_iat_473120"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b2aa(seam_ret: int) -> dict:
    """IatJmp45b2aa fn
    @45b2aa (slice 1664):
    jmp DWORD PTR
    [473130h] tail-jump
    (@45b2aa-45b2af)."""

    return {"steps": ["jmp_iat_473130"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b2b0(seam_ret: int) -> dict:
    """IatJmp45b2b0 fn
    @45b2b0 (slice 1665):
    jmp DWORD PTR
    [47311ch] tail-jump
    (@45b2b0-45b2b5)."""

    return {"steps": ["jmp_iat_47311c"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b2b6(seam_ret: int) -> dict:
    """IatJmp45b2b6 fn
    @45b2b6 (slice 1666):
    jmp DWORD PTR
    [473200h] tail-jump
    (@45b2b6-45b2bb)."""

    return {"steps": ["jmp_iat_473200"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b2bc(seam_ret: int) -> dict:
    """IatJmp45b2bc fn
    @45b2bc (slice 1667):
    jmp DWORD PTR
    [4731c8h] tail-jump
    (@45b2bc-45b2c1)."""

    return {"steps": ["jmp_iat_4731c8"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b2c2(seam_ret: int) -> dict:
    """IatJmp45b2c2 fn
    @45b2c2 (slice 1668):
    jmp DWORD PTR
    [4731bch] tail-jump
    (@45b2c2-45b2c7)."""

    return {"steps": ["jmp_iat_4731bc"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b2c8(seam_ret: int) -> dict:
    """IatJmp45b2c8 fn
    @45b2c8 (slice 1669):
    jmp DWORD PTR
    [47321ch] tail-jump
    (@45b2c8-45b2cd)."""

    return {"steps": ["jmp_iat_47321c"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b2ce(seam_ret: int) -> dict:
    """IatJmp45b2ce fn
    @45b2ce (slice 1670):
    jmp DWORD PTR
    [473214h] tail-jump
    (@45b2ce-45b2d3)."""

    return {"steps": ["jmp_iat_473214"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b2d4(seam_ret: int) -> dict:
    """IatJmp45b2d4 fn
    @45b2d4 (slice 1671):
    jmp DWORD PTR
    [4731c4h] tail-jump
    (@45b2d4-45b2d9)."""

    return {"steps": ["jmp_iat_4731c4"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b2da(seam_ret: int) -> dict:
    """IatJmp45b2da fn
    @45b2da (slice 1672):
    jmp DWORD PTR
    [4731c0h] tail-jump
    (@45b2da-45b2df)."""

    return {"steps": ["jmp_iat_4731c0"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b2e0(seam_ret: int) -> dict:
    """IatJmp45b2e0 fn
    @45b2e0 (slice 1673):
    jmp DWORD PTR
    [473208h] tail-jump
    (@45b2e0-45b2e5)."""

    return {"steps": ["jmp_iat_473208"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b2e6(seam_ret: int) -> dict:
    """IatJmp45b2e6 fn
    @45b2e6 (slice 1674):
    jmp DWORD PTR
    [473220h] tail-jump
    (@45b2e6-45b2eb)."""

    return {"steps": ["jmp_iat_473220"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b2ec(seam_ret: int) -> dict:
    """IatJmp45b2ec fn
    @45b2ec (slice 1675):
    jmp DWORD PTR
    [4731d8h] tail-jump
    (@45b2ec-45b2f1)."""

    return {"steps": ["jmp_iat_4731d8"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b2f2(seam_ret: int) -> dict:
    """IatJmp45b2f2 fn
    @45b2f2 (slice 1676):
    jmp DWORD PTR
    [473224h] tail-jump
    (@45b2f2-45b2f7)."""

    return {"steps": ["jmp_iat_473224"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b2f8(seam_ret: int) -> dict:
    """IatJmp45b2f8 fn
    @45b2f8 (slice 1677):
    jmp DWORD PTR
    [4731f8h] tail-jump
    (@45b2f8-45b2fd)."""

    return {"steps": ["jmp_iat_4731f8"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b2fe(seam_ret: int) -> dict:
    """IatJmp45b2fe fn
    @45b2fe (slice 1678):
    jmp DWORD PTR
    [4731ech] tail-jump
    (@45b2fe-45b303)."""

    return {"steps": ["jmp_iat_4731ec"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b304(seam_ret: int) -> dict:
    """IatJmp45b304 fn
    @45b304 (slice 1679):
    jmp DWORD PTR
    [4731d0h] tail-jump
    (@45b304-45b309)."""

    return {"steps": ["jmp_iat_4731d0"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b30a(seam_ret: int) -> dict:
    """IatJmp45b30a fn
    @45b30a (slice 1680):
    jmp DWORD PTR
    [473218h] tail-jump
    (@45b30a-45b30f)."""

    return {"steps": ["jmp_iat_473218"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b310(seam_ret: int) -> dict:
    """IatJmp45b310 fn
    @45b310 (slice 1681):
    jmp DWORD PTR
    [473304h] tail-jump
    (@45b310-45b315)."""

    return {"steps": ["jmp_iat_473304"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b316(seam_ret: int) -> dict:
    """IatJmp45b316 fn
    @45b316 (slice 1682):
    jmp DWORD PTR
    [4731f0h] tail-jump
    (@45b316-45b31b)."""

    return {"steps": ["jmp_iat_4731f0"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b31c(seam_ret: int) -> dict:
    """IatJmp45b31c fn
    @45b31c (slice 1683):
    jmp DWORD PTR
    [473204h] tail-jump
    (@45b31c-45b321)."""

    return {"steps": ["jmp_iat_473204"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b322(seam_ret: int) -> dict:
    """IatJmp45b322 fn
    @45b322 (slice 1684):
    jmp DWORD PTR
    [4731f4h] tail-jump
    (@45b322-45b327)."""

    return {"steps": ["jmp_iat_4731f4"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b328(seam_ret: int) -> dict:
    """IatJmp45b328 fn
    @45b328 (slice 1685):
    jmp DWORD PTR
    [47320ch] tail-jump
    (@45b328-45b32d)."""

    return {"steps": ["jmp_iat_47320c"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b32e(seam_ret: int) -> dict:
    """IatJmp45b32e fn
    @45b32e (slice 1686):
    jmp DWORD PTR
    [4731cch] tail-jump
    (@45b32e-45b333)."""

    return {"steps": ["jmp_iat_4731cc"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b334(seam_ret: int) -> dict:
    """IatJmp45b334 fn
    @45b334 (slice 1687):
    jmp DWORD PTR
    [4732a4h] tail-jump
    (@45b334-45b339)."""

    return {"steps": ["jmp_iat_4732a4"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b33a(seam_ret: int) -> dict:
    """IatJmp45b33a fn
    @45b33a (slice 1688):
    jmp DWORD PTR
    [4732b0h] tail-jump
    (@45b33a-45b33f)."""

    return {"steps": ["jmp_iat_4732b0"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b340(seam_ret: int) -> dict:
    """IatJmp45b340 fn
    @45b340 (slice 1689):
    jmp DWORD PTR
    [4731dch] tail-jump
    (@45b340-45b345)."""

    return {"steps": ["jmp_iat_4731dc"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b346(seam_ret: int) -> dict:
    """IatJmp45b346 fn
    @45b346 (slice 1690):
    jmp DWORD PTR
    [4731e8h] tail-jump
    (@45b346-45b34b)."""

    return {"steps": ["jmp_iat_4731e8"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b34c(seam_ret: int) -> dict:
    """IatJmp45b34c fn
    @45b34c (slice 1691):
    jmp DWORD PTR
    [4732a8h] tail-jump
    (@45b34c-45b351)."""

    return {"steps": ["jmp_iat_4732a8"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b352(seam_ret: int) -> dict:
    """IatJmp45b352 fn
    @45b352 (slice 1692):
    jmp DWORD PTR
    [47329ch] tail-jump
    (@45b352-45b357)."""

    return {"steps": ["jmp_iat_47329c"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b358(seam_ret: int) -> dict:
    """IatJmp45b358 fn
    @45b358 (slice 1693):
    jmp DWORD PTR
    [4732e4h] tail-jump
    (@45b358-45b35d)."""

    return {"steps": ["jmp_iat_4732e4"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b35e(seam_ret: int) -> dict:
    """IatJmp45b35e fn
    @45b35e (slice 1694):
    jmp DWORD PTR
    [4732c8h] tail-jump
    (@45b35e-45b363)."""

    return {"steps": ["jmp_iat_4732c8"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b364(seam_ret: int) -> dict:
    """IatJmp45b364 fn
    @45b364 (slice 1695):
    jmp DWORD PTR
    [4732dch] tail-jump
    (@45b364-45b369)."""

    return {"steps": ["jmp_iat_4732dc"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b36a(seam_ret: int) -> dict:
    """IatJmp45b36a fn
    @45b36a (slice 1696):
    jmp DWORD PTR
    [47310ch] tail-jump
    (@45b36a-45b36f)."""

    return {"steps": ["jmp_iat_47310c"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b370(seam_ret: int) -> dict:
    """IatJmp45b370 fn
    @45b370 (slice 1697):
    jmp DWORD PTR
    [473110h] tail-jump
    (@45b370-45b375)."""

    return {"steps": ["jmp_iat_473110"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b376(seam_ret: int) -> dict:
    """IatJmp45b376 fn
    @45b376 (slice 1698):
    jmp DWORD PTR
    [473210h] tail-jump
    (@45b376-45b37b)."""

    return {"steps": ["jmp_iat_473210"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b37c(seam_ret: int) -> dict:
    """IatJmp45b37c fn
    @45b37c (slice 1699):
    jmp DWORD PTR
    [4732ech] tail-jump
    (@45b37c-45b381)."""

    return {"steps": ["jmp_iat_4732ec"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b382(seam_ret: int) -> dict:
    """IatJmp45b382 fn
    @45b382 (slice 1700):
    jmp DWORD PTR
    [4732d8h] tail-jump
    (@45b382-45b387)."""

    return {"steps": ["jmp_iat_4732d8"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b388(seam_ret: int) -> dict:
    """IatJmp45b388 fn
    @45b388 (slice 1701):
    jmp DWORD PTR
    [47330ch] tail-jump
    (@45b388-45b38d)."""

    return {"steps": ["jmp_iat_47330c"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b38e(seam_ret: int) -> dict:
    """IatJmp45b38e fn
    @45b38e (slice 1702):
    jmp DWORD PTR
    [4731fch] tail-jump
    (@45b38e-45b393)."""

    return {"steps": ["jmp_iat_4731fc"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b394(seam_ret: int) -> dict:
    """IatJmp45b394 fn
    @45b394 (slice 1703):
    jmp DWORD PTR
    [4732cch] tail-jump
    (@45b394-45b399)."""

    return {"steps": ["jmp_iat_4732cc"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b39a(seam_ret: int) -> dict:
    """IatJmp45b39a fn
    @45b39a (slice 1704):
    jmp DWORD PTR
    [4732a0h] tail-jump
    (@45b39a-45b39f)."""

    return {"steps": ["jmp_iat_4732a0"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b3a0(seam_ret: int) -> dict:
    """IatJmp45b3a0 fn
    @45b3a0 (slice 1705):
    jmp DWORD PTR
    [473290h] tail-jump
    (@45b3a0-45b3a5)."""

    return {"steps": ["jmp_iat_473290"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b3a6(seam_ret: int) -> dict:
    """IatJmp45b3a6 fn
    @45b3a6 (slice 1706):
    jmp DWORD PTR
    [4732ach] tail-jump
    (@45b3a6-45b3ab)."""

    return {"steps": ["jmp_iat_4732ac"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b3ac(seam_ret: int) -> dict:
    """IatJmp45b3ac fn
    @45b3ac (slice 1707):
    jmp DWORD PTR
    [4732b4h] tail-jump
    (@45b3ac-45b3b1)."""

    return {"steps": ["jmp_iat_4732b4"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b3b2(seam_ret: int) -> dict:
    """IatJmp45b3b2 fn
    @45b3b2 (slice 1708):
    jmp DWORD PTR
    [4732b8h] tail-jump
    (@45b3b2-45b3b7)."""

    return {"steps": ["jmp_iat_4732b8"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b3b8(seam_ret: int) -> dict:
    """IatJmp45b3b8 fn
    @45b3b8 (slice 1709):
    jmp DWORD PTR
    [473298h] tail-jump
    (@45b3b8-45b3bd)."""

    return {"steps": ["jmp_iat_473298"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b3be(seam_ret: int) -> dict:
    """IatJmp45b3be fn
    @45b3be (slice 1710):
    jmp DWORD PTR
    [4732d4h] tail-jump
    (@45b3be-45b3c3)."""

    return {"steps": ["jmp_iat_4732d4"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b3c4(seam_ret: int) -> dict:
    """IatJmp45b3c4 fn
    @45b3c4 (slice 1711):
    jmp DWORD PTR
    [4732e8h] tail-jump
    (@45b3c4-45b3c9)."""

    return {"steps": ["jmp_iat_4732e8"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b3ca(seam_ret: int) -> dict:
    """IatJmp45b3ca fn
    @45b3ca (slice 1712):
    jmp DWORD PTR
    [4732e0h] tail-jump
    (@45b3ca-45b3cf)."""

    return {"steps": ["jmp_iat_4732e0"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b3d0(seam_ret: int) -> dict:
    """IatJmp45b3d0 fn
    @45b3d0 (slice 1713):
    jmp DWORD PTR
    [473294h] tail-jump
    (@45b3d0-45b3d5)."""

    return {"steps": ["jmp_iat_473294"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b3d6(seam_ret: int) -> dict:
    """IatJmp45b3d6 fn
    @45b3d6 (slice 1714):
    jmp DWORD PTR
    [4732d0h] tail-jump
    (@45b3d6-45b3db)."""

    return {"steps": ["jmp_iat_4732d0"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b3dc(seam_ret: int) -> dict:
    """IatJmp45b3dc fn
    @45b3dc (slice 1715):
    jmp DWORD PTR
    [473144h] tail-jump
    (@45b3dc-45b3e1)."""

    return {"steps": ["jmp_iat_473144"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b3e2(seam_ret: int) -> dict:
    """IatJmp45b3e2 fn
    @45b3e2 (slice 1716):
    jmp DWORD PTR
    [4732bch] tail-jump
    (@45b3e2-45b3e7)."""

    return {"steps": ["jmp_iat_4732bc"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b3e8(seam_ret: int) -> dict:
    """IatJmp45b3e8 fn
    @45b3e8 (slice 1717):
    jmp DWORD PTR
    [4732c0h] tail-jump
    (@45b3e8-45b3ed)."""

    return {"steps": ["jmp_iat_4732c0"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b3ee(seam_ret: int) -> dict:
    """IatJmp45b3ee fn
    @45b3ee (slice 1718):
    jmp DWORD PTR
    [4731e4h] tail-jump
    (@45b3ee-45b3f3)."""

    return {"steps": ["jmp_iat_4731e4"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b3f4(seam_ret: int) -> dict:
    """IatJmp45b3f4 fn
    @45b3f4 (slice 1719):
    jmp DWORD PTR
    [4732c4h] tail-jump
    (@45b3f4-45b3f9)."""

    return {"steps": ["jmp_iat_4732c4"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b3fa(seam_ret: int) -> dict:
    """IatJmp45b3fa fn
    @45b3fa (slice 1720):
    jmp DWORD PTR
    [473308h] tail-jump
    (@45b3fa-45b3ff)."""

    return {"steps": ["jmp_iat_473308"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b400(seam_ret: int) -> dict:
    """IatJmp45b400 fn
    @45b400 (slice 1721):
    jmp DWORD PTR
    [4734c8h] tail-jump
    (@45b400-45b405)."""

    return {"steps": ["jmp_iat_4734c8"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b406(seam_ret: int) -> dict:
    """IatJmp45b406 fn
    @45b406 (slice 1722):
    jmp DWORD PTR
    [4734b8h] tail-jump
    (@45b406-45b40b)."""

    return {"steps": ["jmp_iat_4734b8"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b40c(seam_ret: int) -> dict:
    """IatJmp45b40c fn
    @45b40c (slice 1723):
    jmp DWORD PTR
    [4734ach] tail-jump
    (@45b40c-45b411)."""

    return {"steps": ["jmp_iat_4734ac"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b412(seam_ret: int) -> dict:
    """IatJmp45b412 fn
    @45b412 (slice 1724):
    jmp DWORD PTR
    [4734f4h] tail-jump
    (@45b412-45b417)."""

    return {"steps": ["jmp_iat_4734f4"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b418(seam_ret: int) -> dict:
    """IatJmp45b418 fn
    @45b418 (slice 1725):
    jmp DWORD PTR
    [473540h] tail-jump
    (@45b418-45b41d)."""

    return {"steps": ["jmp_iat_473540"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b41e(seam_ret: int) -> dict:
    """IatJmp45b41e fn
    @45b41e (slice 1726):
    jmp DWORD PTR
    [473560h] tail-jump
    (@45b41e-45b423)."""

    return {"steps": ["jmp_iat_473560"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b424(seam_ret: int) -> dict:
    """IatJmp45b424 fn
    @45b424 (slice 1727):
    jmp DWORD PTR
    [473568h] tail-jump
    (@45b424-45b429)."""

    return {"steps": ["jmp_iat_473568"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b42a(seam_ret: int) -> dict:
    """IatJmp45b42a fn
    @45b42a (slice 1728):
    jmp DWORD PTR
    [473538h] tail-jump
    (@45b42a-45b42f)."""

    return {"steps": ["jmp_iat_473538"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b430(seam_ret: int) -> dict:
    """IatJmp45b430 fn
    @45b430 (slice 1729):
    jmp DWORD PTR
    [4734e4h] tail-jump
    (@45b430-45b435)."""

    return {"steps": ["jmp_iat_4734e4"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b436(seam_ret: int) -> dict:
    """IatJmp45b436 fn
    @45b436 (slice 1730):
    jmp DWORD PTR
    [473528h] tail-jump
    (@45b436-45b43b)."""

    return {"steps": ["jmp_iat_473528"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b43c(seam_ret: int) -> dict:
    """IatJmp45b43c fn
    @45b43c (slice 1731):
    jmp DWORD PTR
    [47355ch] tail-jump
    (@45b43c-45b441)."""

    return {"steps": ["jmp_iat_47355c"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b442(seam_ret: int) -> dict:
    """IatJmp45b442 fn
    @45b442 (slice 1732):
    jmp DWORD PTR
    [473550h] tail-jump
    (@45b442-45b447)."""

    return {"steps": ["jmp_iat_473550"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b448(seam_ret: int) -> dict:
    """IatJmp45b448 fn
    @45b448 (slice 1733):
    jmp DWORD PTR
    [473558h] tail-jump
    (@45b448-45b44d)."""

    return {"steps": ["jmp_iat_473558"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b44e(seam_ret: int) -> dict:
    """IatJmp45b44e fn
    @45b44e (slice 1734):
    jmp DWORD PTR
    [47354ch] tail-jump
    (@45b44e-45b453)."""

    return {"steps": ["jmp_iat_47354c"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b454(seam_ret: int) -> dict:
    """IatJmp45b454 fn
    @45b454 (slice 1735):
    jmp DWORD PTR
    [473554h] tail-jump
    (@45b454-45b459)."""

    return {"steps": ["jmp_iat_473554"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b45a(seam_ret: int) -> dict:
    """IatJmp45b45a fn
    @45b45a (slice 1736):
    jmp DWORD PTR
    [473530h] tail-jump
    (@45b45a-45b45f)."""

    return {"steps": ["jmp_iat_473530"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b460(seam_ret: int) -> dict:
    """IatJmp45b460 fn
    @45b460 (slice 1737):
    jmp DWORD PTR
    [473564h] tail-jump
    (@45b460-45b465)."""

    return {"steps": ["jmp_iat_473564"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b466(seam_ret: int) -> dict:
    """IatJmp45b466 fn
    @45b466 (slice 1738):
    jmp DWORD PTR
    [4734b4h] tail-jump
    (@45b466-45b46b)."""

    return {"steps": ["jmp_iat_4734b4"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b46c(seam_ret: int) -> dict:
    """IatJmp45b46c fn
    @45b46c (slice 1739):
    jmp DWORD PTR
    [4734f0h] tail-jump
    (@45b46c-45b471)."""

    return {"steps": ["jmp_iat_4734f0"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b472(seam_ret: int) -> dict:
    """IatJmp45b472 fn
    @45b472 (slice 1740):
    jmp DWORD PTR
    [473514h] tail-jump
    (@45b472-45b477)."""

    return {"steps": ["jmp_iat_473514"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b478(seam_ret: int) -> dict:
    """IatJmp45b478 fn
    @45b478 (slice 1741):
    jmp DWORD PTR
    [473548h] tail-jump
    (@45b478-45b47d)."""

    return {"steps": ["jmp_iat_473548"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b47e(seam_ret: int) -> dict:
    """IatJmp45b47e fn
    @45b47e (slice 1742):
    jmp DWORD PTR
    [473510h] tail-jump
    (@45b47e-45b483)."""

    return {"steps": ["jmp_iat_473510"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b484(seam_ret: int) -> dict:
    """IatJmp45b484 fn
    @45b484 (slice 1743):
    jmp DWORD PTR
    [473520h] tail-jump
    (@45b484-45b489)."""

    return {"steps": ["jmp_iat_473520"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b48a(seam_ret: int) -> dict:
    """IatJmp45b48a fn
    @45b48a (slice 1744):
    jmp DWORD PTR
    [473320h] tail-jump
    (@45b48a-45b48f)."""

    return {"steps": ["jmp_iat_473320"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b490(seam_ret: int) -> dict:
    """IatJmp45b490 fn
    @45b490 (slice 1745):
    jmp DWORD PTR
    [473324h] tail-jump
    (@45b490-45b495)."""

    return {"steps": ["jmp_iat_473324"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b496(seam_ret: int) -> dict:
    """IatJmp45b496 fn
    @45b496 (slice 1746):
    jmp DWORD PTR
    [473534h] tail-jump
    (@45b496-45b49b)."""

    return {"steps": ["jmp_iat_473534"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b49c(seam_ret: int) -> dict:
    """IatJmp45b49c fn
    @45b49c (slice 1747):
    jmp DWORD PTR
    [473518h] tail-jump
    (@45b49c-45b4a1)."""

    return {"steps": ["jmp_iat_473518"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b4a2(seam_ret: int) -> dict:
    """IatJmp45b4a2 fn
    @45b4a2 (slice 1748):
    jmp DWORD PTR
    [47356ch] tail-jump
    (@45b4a2-45b4a7)."""

    return {"steps": ["jmp_iat_47356c"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b4a8(seam_ret: int) -> dict:
    """IatJmp45b4a8 fn
    @45b4a8 (slice 1749):
    jmp DWORD PTR
    [47352ch] tail-jump
    (@45b4a8-45b4ad)."""

    return {"steps": ["jmp_iat_47352c"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b4ae(seam_ret: int) -> dict:
    """IatJmp45b4ae fn
    @45b4ae (slice 1750):
    jmp DWORD PTR
    [47353ch] tail-jump
    (@45b4ae-45b4b3)."""

    return {"steps": ["jmp_iat_47353c"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b4b4(seam_ret: int) -> dict:
    """IatJmp45b4b4 fn
    @45b4b4 (slice 1751):
    jmp DWORD PTR
    [473544h] tail-jump
    (@45b4b4-45b4b9)."""

    return {"steps": ["jmp_iat_473544"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b4ba(seam_ret: int) -> dict:
    """IatJmp45b4ba fn
    @45b4ba (slice 1752):
    jmp DWORD PTR
    [4734ech] tail-jump
    (@45b4ba-45b4bf)."""

    return {"steps": ["jmp_iat_4734ec"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b4c0(seam_ret: int) -> dict:
    """IatJmp45b4c0 fn
    @45b4c0 (slice 1753):
    jmp DWORD PTR
    [473524h] tail-jump
    (@45b4c0-45b4c5)."""

    return {"steps": ["jmp_iat_473524"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b4c6(seam_ret: int) -> dict:
    """IatJmp45b4c6 fn
    @45b4c6 (slice 1754):
    jmp DWORD PTR
    [4734c0h] tail-jump
    (@45b4c6-45b4cb)."""

    return {"steps": ["jmp_iat_4734c0"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b4cc(seam_ret: int) -> dict:
    """IatJmp45b4cc fn
    @45b4cc (slice 1755):
    jmp DWORD PTR
    [4734cch] tail-jump
    (@45b4cc-45b4d1)."""

    return {"steps": ["jmp_iat_4734cc"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b4d2(seam_ret: int) -> dict:
    """IatJmp45b4d2 fn
    @45b4d2 (slice 1756):
    jmp DWORD PTR
    [4734d0h] tail-jump
    (@45b4d2-45b4d7)."""

    return {"steps": ["jmp_iat_4734d0"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b4d8(seam_ret: int) -> dict:
    """IatJmp45b4d8 fn
    @45b4d8 (slice 1757):
    jmp DWORD PTR
    [473500h] tail-jump
    (@45b4d8-45b4dd)."""

    return {"steps": ["jmp_iat_473500"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b4de(seam_ret: int) -> dict:
    """IatJmp45b4de fn
    @45b4de (slice 1758):
    jmp DWORD PTR
    [47350ch] tail-jump
    (@45b4de-45b4e3)."""

    return {"steps": ["jmp_iat_47350c"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b4e4(seam_ret: int) -> dict:
    """IatJmp45b4e4 fn
    @45b4e4 (slice 1759):
    jmp DWORD PTR
    [47351ch] tail-jump
    (@45b4e4-45b4e9)."""

    return {"steps": ["jmp_iat_47351c"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b4ea(seam_ret: int) -> dict:
    """IatJmp45b4ea fn
    @45b4ea (slice 1760):
    jmp DWORD PTR
    [4734e0h] tail-jump
    (@45b4ea-45b4ef)."""

    return {"steps": ["jmp_iat_4734e0"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b4f0(seam_ret: int) -> dict:
    """IatJmp45b4f0 fn
    @45b4f0 (slice 1761):
    jmp DWORD PTR
    [473508h] tail-jump
    (@45b4f0-45b4f5)."""

    return {"steps": ["jmp_iat_473508"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b4f6(seam_ret: int) -> dict:
    """IatJmp45b4f6 fn
    @45b4f6 (slice 1762):
    jmp DWORD PTR
    [4734f8h] tail-jump
    (@45b4f6-45b4fb)."""

    return {"steps": ["jmp_iat_4734f8"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b4fc(seam_ret: int) -> dict:
    """IatJmp45b4fc fn
    @45b4fc (slice 1763):
    jmp DWORD PTR
    [4734c4h] tail-jump
    (@45b4fc-45b501)."""

    return {"steps": ["jmp_iat_4734c4"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b502(seam_ret: int) -> dict:
    """IatJmp45b502 fn
    @45b502 (slice 1764):
    jmp DWORD PTR
    [473504h] tail-jump
    (@45b502-45b507)."""

    return {"steps": ["jmp_iat_473504"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b508(seam_ret: int) -> dict:
    """IatJmp45b508 fn
    @45b508 (slice 1765):
    jmp DWORD PTR
    [4733a4h] tail-jump
    (@45b508-45b50d)."""

    return {"steps": ["jmp_iat_4733a4"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b50e(seam_ret: int) -> dict:
    """IatJmp45b50e fn
    @45b50e (slice 1766):
    jmp DWORD PTR
    [4733b8h] tail-jump
    (@45b50e-45b513)."""

    return {"steps": ["jmp_iat_4733b8"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b514(seam_ret: int) -> dict:
    """IatJmp45b514 fn
    @45b514 (slice 1767):
    jmp DWORD PTR
    [4733a0h] tail-jump
    (@45b514-45b519)."""

    return {"steps": ["jmp_iat_4733a0"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b51a(seam_ret: int) -> dict:
    """IatJmp45b51a fn
    @45b51a (slice 1768):
    jmp DWORD PTR
    [473390h] tail-jump
    (@45b51a-45b51f)."""

    return {"steps": ["jmp_iat_473390"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b520(seam_ret: int) -> dict:
    """IatJmp45b520 fn
    @45b520 (slice 1769):
    jmp DWORD PTR
    [4733ach] tail-jump
    (@45b520-45b525)."""

    return {"steps": ["jmp_iat_4733ac"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b526(seam_ret: int) -> dict:
    """IatJmp45b526 fn
    @45b526 (slice 1770):
    jmp DWORD PTR
    [47337ch] tail-jump
    (@45b526-45b52b)."""

    return {"steps": ["jmp_iat_47337c"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b52c(seam_ret: int) -> dict:
    """IatJmp45b52c fn
    @45b52c (slice 1771):
    jmp DWORD PTR
    [473380h] tail-jump
    (@45b52c-45b531)."""

    return {"steps": ["jmp_iat_473380"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b532(seam_ret: int) -> dict:
    """IatJmp45b532 fn
    @45b532 (slice 1772):
    jmp DWORD PTR
    [473394h] tail-jump
    (@45b532-45b537)."""

    return {"steps": ["jmp_iat_473394"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b538(seam_ret: int) -> dict:
    """IatJmp45b538 fn
    @45b538 (slice 1773):
    jmp DWORD PTR
    [473384h] tail-jump
    (@45b538-45b53d)."""

    return {"steps": ["jmp_iat_473384"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b53e(seam_ret: int) -> dict:
    """IatJmp45b53e fn
    @45b53e (slice 1774):
    jmp DWORD PTR
    [473398h] tail-jump
    (@45b53e-45b543)."""

    return {"steps": ["jmp_iat_473398"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b544(seam_ret: int) -> dict:
    """IatJmp45b544 fn
    @45b544 (slice 1775):
    jmp DWORD PTR
    [4733c0h] tail-jump
    (@45b544-45b549)."""

    return {"steps": ["jmp_iat_4733c0"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b54a(seam_ret: int) -> dict:
    """IatJmp45b54a fn
    @45b54a (slice 1776):
    jmp DWORD PTR
    [47338ch] tail-jump
    (@45b54a-45b54f)."""

    return {"steps": ["jmp_iat_47338c"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b550(seam_ret: int) -> dict:
    """IatJmp45b550 fn
    @45b550 (slice 1777):
    jmp DWORD PTR
    [47339ch] tail-jump
    (@45b550-45b555)."""

    return {"steps": ["jmp_iat_47339c"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b556(seam_ret: int) -> dict:
    """IatJmp45b556 fn
    @45b556 (slice 1778):
    jmp DWORD PTR
    [473388h] tail-jump
    (@45b556-45b55b)."""

    return {"steps": ["jmp_iat_473388"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b55c(seam_ret: int) -> dict:
    """IatJmp45b55c fn
    @45b55c (slice 1779):
    jmp DWORD PTR
    [4733b4h] tail-jump
    (@45b55c-45b561)."""

    return {"steps": ["jmp_iat_4733b4"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b562(seam_ret: int) -> dict:
    """IatJmp45b562 fn
    @45b562 (slice 1780):
    jmp DWORD PTR
    [4733c4h] tail-jump
    (@45b562-45b567)."""

    return {"steps": ["jmp_iat_4733c4"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b568(seam_ret: int) -> dict:
    """IatJmp45b568 fn
    @45b568 (slice 1781):
    jmp DWORD PTR
    [4733a8h] tail-jump
    (@45b568-45b56d)."""

    return {"steps": ["jmp_iat_4733a8"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b56e(seam_ret: int) -> dict:
    """IatJmp45b56e fn
    @45b56e (slice 1782):
    jmp DWORD PTR
    [4733b0h] tail-jump
    (@45b56e-45b573)."""

    return {"steps": ["jmp_iat_4733b0"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b574(seam_ret: int) -> dict:
    """IatJmp45b574 fn
    @45b574 (slice 1783):
    jmp DWORD PTR
    [4733bch] tail-jump
    (@45b574-45b579)."""

    return {"steps": ["jmp_iat_4733bc"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b57a(seam_ret: int) -> dict:
    """IatJmp45b57a fn
    @45b57a (slice 1784):
    jmp DWORD PTR
    [4734e8h] tail-jump
    (@45b57a-45b57f)."""

    return {"steps": ["jmp_iat_4734e8"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b580(seam_ret: int) -> dict:
    """IatJmp45b580 fn
    @45b580 (slice 1785):
    jmp DWORD PTR
    [4733d4h] tail-jump
    (@45b580-45b585)."""

    return {"steps": ["jmp_iat_4733d4"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b586(seam_ret: int) -> dict:
    """IatJmp45b586 fn
    @45b586 (slice 1786):
    jmp DWORD PTR
    [4734a8h] tail-jump
    (@45b586-45b58b)."""

    return {"steps": ["jmp_iat_4734a8"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b58c(seam_ret: int) -> dict:
    """IatJmp45b58c fn
    @45b58c (slice 1787):
    jmp DWORD PTR
    [4734fch] tail-jump
    (@45b58c-45b591)."""

    return {"steps": ["jmp_iat_4734fc"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b592(seam_ret: int) -> dict:
    """IatJmp45b592 fn
    @45b592 (slice 1788):
    jmp DWORD PTR
    [4734b0h] tail-jump
    (@45b592-45b597)."""

    return {"steps": ["jmp_iat_4734b0"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b598(seam_ret: int) -> dict:
    """IatJmp45b598 fn
    @45b598 (slice 1789):
    jmp DWORD PTR
    [4734dch] tail-jump
    (@45b598-45b59d)."""

    return {"steps": ["jmp_iat_4734dc"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b59e(seam_ret: int) -> dict:
    """IatJmp45b59e fn
    @45b59e (slice 1790):
    jmp DWORD PTR
    [4734d4h] tail-jump
    (@45b59e-45b5a3)."""

    return {"steps": ["jmp_iat_4734d4"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b5a4(seam_ret: int) -> dict:
    """IatJmp45b5a4 fn
    @45b5a4 (slice 1791):
    jmp DWORD PTR
    [4734d8h] tail-jump
    (@45b5a4-45b5a9)."""

    return {"steps": ["jmp_iat_4734d8"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b5aa(seam_ret: int) -> dict:
    """IatJmp45b5aa fn
    @45b5aa (slice 1792):
    jmp DWORD PTR
    [4734bch] tail-jump
    (@45b5aa-45b5af)."""

    return {"steps": ["jmp_iat_4734bc"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
def sprite_fn45b5b0(seam_ret: int) -> dict:
    """IatJmp45b5b0 fn
    @45b5b0 (slice 1793):
    jmp DWORD PTR
    [47357ch] tail-jump
    (@45b5b0-45b5b5)."""

    return {"steps": ["jmp_iat_47357c"],
            "branch": "iat_tail_ret",
            "ret_eax": seam_ret & 0xFFFFFFFF}
