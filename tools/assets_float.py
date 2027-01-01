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
import assets_core
from typing import NamedTuple


def node_double_deref_403e14(final_val: int) -> dict:
    """Double deref @403e14 (slice 555):
    eax=[eax+c]; eax=[eax]; lea eax,
    [eax+0] (@403e14-19); eax=[eax]
    ret (@403e1c-1e): no null checks,
    ret = final deref value."""
    return {"steps": ["load_field_c", "deref1", "deref2"],
            "ret": final_val & 0xFFFFFFFF}
def float_heads_454da6(kind: str, flags14: int, cell_val: int) -> dict:
    """Float heads @454da6/dd8
    (slice 615): f/F body @454da6:
    dl=flags&10 and ff je 454dd8
    exp (@454da6-b2, je=CLEAR->exp).
    Set: fetch
    ebx=[eax]+4 store eax=edi buf
    edx=[ebx-4] arg ebx=esi desc
    call 454b4b float-fixed SEAM
    (@454db4-c2); ebx=-1 es=ds
    eax=edi ecx=edi jmp 454e28
    strlen (-1) (@454dc7-d6).
    Exp @454dd8 (e/g/G + f-flag10-clear):
    ebx=esi edx=eax cell eax=edi
    call 454c40 float-exp SEAM
    (@454dd8-de); ebx=-1 es=edx
    ecx=eax fallthrough 454dec jmp
    454e28 (@454de3-ec)."""
    steps = []
    cell = cell_val & 0xFFFFFFFF
    if kind == "exp":
        steps.append("exp_entry_454dd8")
        branch = "exp_call454c40"
        callee = 0x454C40
    elif kind == "f":
        if not (flags14 & 0x10):
            steps.append("f_flag10_clear_je_exp454dd8")
            branch = "exp_call454c40"
            callee = 0x454C40
        else:
            steps.append("f_fetch_arg_cell4")
            cell = (cell + 4) & 0xFFFFFFFF
            steps.append("call454b4b_fixed_seam")
            branch = "fixed_call454b4b"
            callee = 0x454B4B
    else:
        raise ValueError(kind)
    steps.append("ebx_minus1_jmp_strlen454e28")
    return {"steps": steps, "kind": kind, "branch": branch,
            "callee": callee, "cell_new": cell,
            "then_common": "strlen454e28_minus1_to_post"}
def float_fixed_head_454b4b(arg_edx: int, prec8: int,
                             int_digits: bytes) -> dict:
    """Float fixed head @454b4b
    (slice 616): ecx=eax buf esi=ebx
    desc [esp]=edx arg (@454b4b-55);
    test edx jge (@454b58-5a) SIGNED;
    neg [eax]='-' ecx=eax+1 store mag
    (@454b5c-64). prec[+8]==-1 ->
    prec=4 store (@454b67-6d). ebx=10
    ax=WORD[esp+2] intpart hiword
    call 458e0a (@454b74-82) digits
    SEAM param int_digits. Scan buf
    end ecx (@454b87-94). prec==0 je
    454bc8 rounding (@454b96-9a).
    '.' store (@454b9c). Frac loop
    @454ba5-c3: zero [esp+2]word;
    edi=[esp] f&FFFF; edx=edi*10
    store [esp]; dl=byte[esp+2]
    (f>>16&ff)+30 digit store;
    eax++ cmp eax,prec jl loop
    (@454bc0-c3 SIGNED). NUL
    (@454bc5). Round gate @454bc8:
    eax=[esp] ah&=80 eax&=ffff je
    done; bit15 set -> carry loop
    454c18 SEAM next slice."""
    steps = ["push_regs_save_arg"]
    v = arg_edx & 0xFFFFFFFF
    sign = False
    mag = v
    if assets_core._s32(v) < 0:
        steps.append("neg_store_minus_sign")
        mag = (-assets_core._s32(v)) & 0xFFFFFFFF
        sign = True
    else:
        steps.append("nonneg_skip_sign")
    prec = prec8 & 0xFFFFFFFF
    if prec == 0xFFFFFFFF:
        prec = 4
        steps.append("prec_minus1_default4")
    steps.append("call458e0a_intpart_seam")
    frac = bytearray()
    f = mag
    steps.append("scan_end_dot_prec0_check")
    if assets_core._s32(prec) == 0:
        steps.append("prec0_skip_frac_to_rounding")
    else:
        steps.append("store_dot_frac_loop")
        count = 0
        while assets_core._s32(count) < assets_core._s32(prec):
            steps.append("zero_hiword_mul10_digit")
            f = ((f & 0xFFFF) * 10) & 0xFFFFFFFF
            frac.append((((f >> 16) & 0xFF) + 0x30) & 0xFF)
            count += 1
        steps.append("store_nul_end")
    final_f = f if assets_core._s32(prec) != 0 else mag
    rounding = (final_f & 0x8000) != 0
    steps.append("round_gate_bit15_" +
                 ("carry_seam" if rounding else "je_done"))
    out = (b"-" if sign else b"") + bytes(int_digits)
    if assets_core._s32(prec) != 0:
        out += b"." + bytes(frac)
    return {"steps": steps, "sign_written": sign, "magnitude": mag,
            "prec_new": prec, "frac_digits": bytes(frac),
            "rounding_needed": rounding, "out_bytes_preround": out,
            "branch": ("rounding_carry_seam" if rounding else "done")}
def u64_double_458a21(lo: int, hi: int, edi_init: int) -> dict:
    """U64->double @458a21 (slice
    626): esi=lo|hi je ret zero
    (@458a21-27, returns 0/0 +0.0,
    edi ignored). test edx,fff00000
    jne bigpath (@458a29-2f). Small:
    loop1 @458a31-41 edi-=100000,
    shl64 edx:eax, while hi&fff00000
    ==0; jmp pack (no rounding).
    Big @458a45: hi&ffe00000==0 ->
    pack direct (@458a4b). Else
    loop2 @458a4d-5f edi+=100000,
    shr edx rcr eax rcr esi (sticky
    tracker), while hi&ffe00000!=0.
    Round @458a61-66: adc esi,esi
    adc eax,0 adc edx,0 (half-up via
    round bit in esi bit31). Pack
    @458a69-6f: edx=(hi&fffff)|edi.
    Ret eax=lo edx=hi double bits.
    Bit-exact register simulation."""
    M = 0xFFFFFFFF
    eax = lo & M
    edx = hi & M
    edi = edi_init & M
    steps = ["zero_check"]
    esi = eax | edx
    if esi == 0:
        steps.append("zero_ret")
        return {"steps": steps, "eax": eax, "edx": edx,
                "edi_final": edi, "branch": "zero"}
    steps.append("hi_test_fff00000")
    if (edx & 0xFFF00000) == 0:
        steps.append("small_shift_left_loop")
        while (edx & 0xFFF00000) == 0:
            edi = (edi - 0x100000) & M
            carry = (eax >> 31) & 1
            eax = (eax << 1) & M
            edx = ((edx << 1) | carry) & M
        branch = "small_shifted"
    else:
        steps.append("big_path_test_ffe00000")
        if (edx & 0xFFE00000) == 0:
            steps.append("already_normalized_pack")
            branch = "big_direct"
        else:
            steps.append("shift_right_sticky_loop")
            while (edx & 0xFFE00000) != 0:
                edi = (edi + 0x100000) & M
                carry = edx & 1
                edx = edx >> 1
                new_carry = eax & 1
                eax = (eax >> 1) | (carry << 31)
                carry = new_carry
                new_carry = esi & 1
                esi = (esi >> 1) | (carry << 31)
                carry = new_carry
            steps.append("round_half_up_adc")
            cf_out = (esi >> 31) & 1
            esi = ((esi << 1) + carry) & M
            new_eax = eax + cf_out
            eax = new_eax & M
            edx = (edx + (new_eax >> 32)) & M
            branch = "big_shifted_rounded"
    steps.append("pack_exp_mantissa")
    edx = (edx & 0xFFFFF) | edi
    return {"steps": steps, "eax": eax, "edx": edx,
            "edi_final": edi, "branch": branch}
def float_core_head_45a448(status_eax: int, scratch_bytes: list,
                           width_edi: int, conv_arg: int,
                           value_bits: int) -> dict:
    """Float core head @45a448
    (slice 628): frame sub38;
    edi=[ebp+8] width, [ebp-c]=eax
    out buf, ch=cl (@45a448-56).
    Pushes scratch buf[ebp-40],
    [edx+4] hi, [edx] lo; call
    45aa1b SEAM dec-convert
    (@45a458-63). eax!=0 error:
    copy loop @45a473-81 dh=
    scratch[esi] until 0: store
    [eax]=dh only if esi<edi
    (jge skip), eax++/esi++ always;
    jmp 45a665 epilogue SEAM.
    eax==0 success: cl=[ebp+18h]
    conv; cmp 47h 'G' jne 45a4fd
    SEAM (@45a488-96). G path:
    fabs value [ebp-2c]; hi&
    7fffffff==0 && lo==0 -> zero
    @45a4f6: cl='F'(46h) [ebp+c]=0
    (fallthrough SEAM); else
    45aaf5/45ab1d exp-decide SEAM
    (@45a4af-d9, cl='E' if int-exp
    <-4 or prec<=exp)."""
    steps = ["frame_setup", "call45aa1b_convert_seam"]
    width = width_edi & 0xFFFFFFFF
    if width >= 0x80000000:
        width -= 0x100000000  # cmp esi,edi; jge is SIGNED (@45a473)
    if status_eax & 0xFFFFFFFF:
        steps.append("error_copy_loop")
        copied = []
        esi = 0
        while True:
            dh = scratch_bytes[esi] & 0xFF if esi < len(scratch_bytes) else 0
            if dh == 0:
                break
            if esi < width:
                copied.append(dh)
            esi += 1
        steps.append("copy_done_epilogue_seam")
        return {"steps": steps, "branch": "error_copy",
                "copied_bytes": bytes(copied), "scan_len": esi}
    steps.append("success_conv_check")
    vb = value_bits & 0xFFFFFFFFFFFFFFFF
    lo = vb & 0xFFFFFFFF
    hi = (vb >> 32) & 0x7FFFFFFF
    if (conv_arg & 0xFF) == 0x47:
        steps.append("g_fabs_zero_check")
        if hi == 0 and lo == 0:
            steps.append("g_zero_fixed")
            return {"steps": steps, "branch": "g_zero",
                    "conv_out": 0x46, "copied_bytes": b"", "scan_len": 0}
        steps.append("g_exp_decide_seam")
        return {"steps": steps, "branch": "g_exp_decide_seam",
                "conv_out": None, "copied_bytes": b"", "scan_len": 0}
    steps.append("non_g_45a4fd_seam")
    return {"steps": steps, "branch": "non_g_seam",
            "conv_out": None, "copied_bytes": b"", "scan_len": 0}
def float_body_decide_45a4fd(conv_eff: int, conv_orig: int,
                             prec_ebx: int, exp_arg: int,
                             value_bits: int) -> dict:
    """Float body decide @45a4fd
    (slice 629): eax=zx cl eff-conv;
    cmp 45h 'E' jne 45a52c (@45a4fd-
    04). E-star @45a506-22: eax=-ebx
    prec neg; cmp eax,[ebp+c] exp
    jge star; eax=ebx+2 prec+2 cmp
    exp jg normal 45a52c; else star:
    edx=2ah '*' eax=out ebx=edi call
    44fa50 zero-fill SEAM jmp 45a679
    epilogue SEAM. Star iff exp<=-prec
    or exp>=prec+2 (signed). Normal
    @45a52c-49: esi=ebx prec; orig
    [ebp+18]=='E': exp>0 esi=prec+1,
    exp<0 esi=exp+prec. Value locals
    [ebp-24/20]=[edx] (@45a549-54).
    Scale skip: value zero (hi&
    7fffffff==0&&lo==0) -> 45a583;
    eff 'E' -> 45a583; exp==0 ->
    45a583; else push exp,hi,lo call
    458ab3 (s627) fstp (@45a557-80).
    Then call 45ab59 SEAM emit
    (scratch,eff,&neg,&prec,esi,hi,
    lo pushed) @45a583-9d."""
    steps = ["eff_conv_check_e"]
    eff = conv_eff & 0xFF
    orig = conv_orig & 0xFF
    prec = prec_ebx
    expv = exp_arg
    if eff == 0x45:
        steps.append("e_star_check")
        if expv <= -prec or expv >= prec + 2:
            steps.append("star_fill_44fa50_seam")
            return {"steps": steps, "branch": "star_fill",
                    "esi_prec": None, "scale_call": False,
                    "scale_skip_reason": "star_fill"}
        steps.append("e_normal_in_range")
    steps.append("prec_adjust_orig_e")
    esi = prec
    if orig == 0x45:
        if expv > 0:
            esi = prec + 1
        elif expv < 0:
            esi = expv + prec
    steps.append("value_zero_check")
    vb = value_bits & 0xFFFFFFFFFFFFFFFF
    lo = vb & 0xFFFFFFFF
    hi = (vb >> 32) & 0x7FFFFFFF
    scale = False
    reason = None
    if hi == 0 and lo == 0:
        reason = "zero"
        steps.append("scale_skip_zero")
    elif eff == 0x45:
        reason = "exp_conv"
        steps.append("scale_skip_exp_char")
    elif expv == 0:
        reason = "exp_zero"
        steps.append("scale_skip_exp0")
    else:
        scale = True
        steps.append("scale_458ab3_call")
    steps.append("emit45ab59_seam")
    return {"steps": steps, "branch": "normal",
            "esi_prec": esi, "scale_call": scale,
            "scale_skip_reason": reason}
def float_epilogue_45a665(written_esi: int, width_edi: int) -> dict:
    """Float epilogue gate @45a665
    (slice 630): cmp esi,edi;
    jg 0x45a518 star-refill SEAM
    (signed written>width loops
    back to '*' fill) (@45a665-67).
    Else eax=[ebp-c] out ebx=edi
    edx=esi call 45a3d7 SEAM tail
    (@45a66d-74); fallthrough
    45a679: lea esp,[ebp-8] pop
    edi,esi,ebp ret 14h (5 args)."""
    def s32(v):
        v &= 0xFFFFFFFF
        return v - 0x100000000 if v >= 0x80000000 else v
    if s32(written_esi) > s32(width_edi):
        return {"steps": ["cmp_written_width_jg", "star_refill_45a518_seam"],
                "branch": "star_refill", "callee": None}
    return {"steps": ["cmp_written_width_jg", "call45a3d7_tail_seam",
                     "pop_ret14"],
            "branch": "tail_call", "callee": 0x45A3D7}
def float_emit_head_45ab59(value_bits: int, prec_arg: int,
                           conv_cl: int, exp10_raw: int) -> dict:
    """Float emit head @45ab59
    (slice 632): frame sub2c;
    ebx=[ebp+10] prec, ecx=&prec-out
    [ebp+14], esi=&neg-out [ebp+18],
    conv [ebp+1c], scratch [ebp+20]
    (@45ab59-6d). [esi]=0 [ecx]=0
    (@45ab78-7f); call 45aa1b
    (s631) test eax jne 45ad2a
    infnan early eax=edx scratch.
    Finite: zero words [ebp-2c..]
    (@45ab95-a5); hi&7fffffff==0 &&
    lo==0 -> 45ace7 zero SEAM
    (@45aba9-b9). Sign: fldz fcomp
    value jbe skip (@45abbf-c7);
    neg: fchs fabs, [esi]=-1 neg-out
    (@45abc9-d4). Call 45afed SEAM
    exp10 ->[ecx] (@45abd7-e7);
    |exp|; edx=3|exp|+5 idiv 10
    trunc (@45abe9-03); exp<0 ->
    edx=-edx; [ecx]=edx exp-out
    (@45ac05-12); conv=='F' ebx+=edx
    prec work (@45ac14-19); ebx<0
    jl seam (@45ac1b+). exp10_raw
    param = 45afed out."""
    steps = ["frame_setup", "zero_outs", "call45aa1b_seam_s631"]
    vb = value_bits & 0xFFFFFFFFFFFFFFFF
    lo = vb & 0xFFFFFFFF
    hi = (vb >> 32) & 0xFFFFFFFF
    top = (hi >> 16) & 0xFFFF
    if (top & 0x7FF0) == 0x7FF0:
        steps.append("infnan_early_ret")
        return {"steps": steps, "branch": "infnan_early",
                "neg_out": 0, "exp_out": 0, "prec_work": prec_arg}
    steps.append("finite_zero_words")
    if (hi & 0x7FFFFFFF) == 0 and lo == 0:
        steps.append("zero_value_45ace7_seam")
        return {"steps": steps, "branch": "zero_seam",
                "neg_out": 0, "exp_out": 0, "prec_work": prec_arg}
    steps.append("sign_fcomp_check")
    neg_out = 0
    if hi & 0x80000000:
        neg_out = -1
        steps.append("neg_fabs_flag")
    steps.append("call45afed_exp_seam")
    mag = exp10_raw if exp10_raw >= 0 else -exp10_raw
    q = (3 * mag + 5) // 10
    exp_out = -q if exp10_raw < 0 else q
    steps.append("exp_out_adjust")
    prec_work = prec_arg
    if (conv_cl & 0xFF) == 0x46:
        prec_work = prec_arg + exp_out
        steps.append("f_conv_prec_add")
    if prec_work < 0:
        steps.append("prec_negative_jl_seam")
        branch = "prec_negative_seam"
    else:
        steps.append("emit_continue_seam")
        branch = "emit_continue_seam"
    return {"steps": steps, "branch": branch,
            "neg_out": neg_out, "exp_out": exp_out,
            "prec_work": prec_work}
def double_to_u64_4597ea(value_bits: int) -> dict:
    """Double->u64 @4597ea (slice
    636): ebp=eax src; ecx=[ebp]
    lo ebx=[ebp+4] hi; ebp=ebx&
    fff00000; ebx^=ebp then xor
    100000 implicit (@4597f2-802 —
    ALWAYS set, even subnormal);
    ebp>>=14h; ebp-=433h (@459808-
    0b). ebp==0 je done (@459811).
    Unsigned ebp>0 (exp>433):
    shl ecx/rcl ebx dec loop left
    (@459815-1a). ebp<433 right:
    shr ebx/rcr ecx/rcr eax sticky
    esi adc loop inc ebp (@45981e-
    2b), then round-half-EVEN:
    eax<80000000 trunc; ==80000000:
    esi!=0 up, ecx&1==0 trunc else
    up (@45982d-42). Stores ecx,
    ebx to [buf] via pushed edx
    (@459848-4c). Arithmetic model:
    mantissa64=(hi&fffff|100000)<<32
    |lo shifted by expbits-433h."""
    steps = ["setup_shift_amount"]
    vb = value_bits & 0xFFFFFFFFFFFFFFFF
    lo = vb & 0xFFFFFFFF
    hi = (vb >> 32) & 0xFFFFFFFF
    expbits = (hi >> 20) & 0xFFF
    mant = (((hi & 0x000FFFFF) | 0x100000) << 32) | lo
    diff = expbits - 0x433
    if diff == 0:
        steps.append("exp52_no_shift")
        result = mant
        branch = "no_shift"
    elif diff < 0:
        steps.append("shift_right_sticky_loop")
        shift = -diff
        if shift >= 64:
            result = 0
            steps.append("shift_ge64_trunc_zero")
        else:
            discarded = mant & ((1 << shift) - 1)
            result = mant >> shift
            half = 1 << (shift - 1)
            steps.append("round_half_even_check")
            if discarded > half or (discarded == half and (result & 1)):
                result += 1
                steps.append("round_up")
            else:
                steps.append("truncate")
        branch = "shift_right"
    else:
        steps.append("shift_left_loop")
        if diff >= 64:
            result = 0
            steps.append("shift_ge64_zero")
        else:
            result = (mant << diff) & 0xFFFFFFFFFFFFFFFF
        branch = "shift_left"
    result &= 0xFFFFFFFFFFFFFFFF
    steps.append("store_buf_words")
    return {"steps": steps, "branch": branch,
            "lo": result & 0xFFFFFFFF, "hi": (result >> 32) & 0xFFFFFFFF}
def ldouble_divide_core_459978(top_dword: int, exp_word: int,
                               divisor_exp_word: int,
                               flag_nonzero: bool,
                               dividend_bits: int,
                               divisor_bits: int) -> dict:
    """Ldouble divide core @459978
    (slice 642): fld TBYTE arg2,
    fld TBYTE arg1 (@459978-7c)
    temps from 459f2b fstp x2.
    eax=[esp+8] arg1 mantissa-top
    dword; add eax,eax jae 459a12
    (@459980-86 CF=bit31 implicit:
    clear -> subnormal/zero path
    SEAM). xor eax,0xe000000 test
    je 45999b (@45998c-96): nonzero
    -> fdivp plain ret (@459998).
    Shr path: eax>>1ch index cmp
    BYTE[eax+462ab0],0 (@45999b-a5)
    flag0 -> fdivp plain. Flag set:
    eax=[esp+c] exp&7fff je / ==
    7fff je 459a1c SEAM (@4599aa-b5);
    CW save, PC=11/RC=00 fldcw
    (@4599bc-d2); divisor exp
    [esp+18]&7fff==1 -> fmul const
    [462ac4] both @4599fb else
    [462ac0] @4599e4; restore CW
    fdivp (@4599f4-fa). Result via
    Python double division (80-bit
    core SEAM documented)."""
    import struct as _st
    steps = ["fld_temps"]
    top = top_dword & 0xFFFFFFFF
    if (top >> 31) == 0:
        steps.append("subnormal_459a12_seam")
        return {"steps": steps, "branch": "subnormal_seam",
                "result_bits": None}
    steps.append("xor_test_e000000")
    eax2 = ((top << 1) & 0xFFFFFFFF) ^ 0x0E000000
    v = _st.unpack("<d", _st.pack("<Q", dividend_bits & 0xFFFFFFFFFFFFFFFF))[0]
    d = _st.unpack("<d", _st.pack("<Q", divisor_bits & 0xFFFFFFFFFFFFFFFF))[0]
    result_bits = _st.unpack("<Q", _st.pack("<d", v / d))[0]
    if eax2 & 0x0E000000:
        steps.append("plain_fdivp")
        return {"steps": steps, "branch": "plain_fdivp",
                "result_bits": result_bits}
    steps.append("shr_index_flag_test")
    if not flag_nonzero:
        steps.append("flag0_plain_fdivp")
        return {"steps": steps, "branch": "plain_fdivp",
                "result_bits": result_bits}
    steps.append("expword_check")
    ew = exp_word & 0x7FFF
    if ew == 0 or ew == 0x7FFF:
        steps.append("exp_edge_459a1c_seam")
        return {"steps": steps, "branch": "exp_edge_seam",
                "result_bits": None}
    steps.append("cw_ext_precision_set")
    dew = divisor_exp_word & 0x7FFF
    if dew == 1:
        steps.append("scale_462ac4_both_seam")
        branch = "scaled_462ac4_seam"
    else:
        steps.append("scale_462ac0_both_seam")
        branch = "scaled_462ac0_seam"
    steps.append("restore_cw_fdivp_seam")
    return {"steps": steps, "branch": branch,
            "result_bits": result_bits}
def ldouble_subnormal_459a12(mant_lo: int, mant_top: int,
                             exp_word: int, divisor_exp: int,
                             divisor_top: int,
                             dividend_bits: int,
                             divisor_bits: int) -> dict:
    """Subnormal divide @459a12
    (slice 643): eax=[esp+4] lo OR
    [esp+8] top jne 459a1f; zero
    mantissa -> fdivp @459a1c
    (@459a12-1e). @459a1f: eax=
    [esp+c] exp&7fff jne 459a1c
    plain (@459a1f-28). Exp==0
    subnormal: CW ext-set 33f/f3ff
    (@459a2a-40); dew=[esp+18]&7fff:
    dew==0 -> @459a60: eax=[esp+14]
    divisor-top add jb 459a88
    (implicit set -> CW-restore
    plain fdivp @459a88-8e) else
    fallthrough; dew==7fff je
    459a88 (@459a4f-54); else eax=
    divisor-top add jae 459a88
    (implicit clear) (@459a56-5c).
    Survivors @459a68: fxch pop
    dup fmul [462ac8] fstp TBYTE
    [esp+4] fld divisor fxch CW
    restore jmp 459980 LOOP-BACK
    core SEAM. Plain results via
    Python double division."""
    import struct as _st
    steps = ["mantissa_zero_test"]
    if (mant_lo | mant_top) & 0xFFFFFFFF == 0:
        steps.append("zero_mantissa_plain_fdivp")
        branch = "plain_fdivp"
    elif (exp_word & 0x7FFF) != 0:
        steps.append("exp_nonzero_plain_fdivp")
        branch = "plain_fdivp"
    else:
        steps.append("subnormal_cw_ext_set")
        dew = divisor_exp & 0x7FFF
        dtop31 = (divisor_top >> 31) & 1
        if dew == 0:
            steps.append("divisor_exp0_test")
            branch = ("cw_plain_fdivp_459a88" if dtop31
                      else "rescale_loop_459a68_seam")
        elif dew == 0x7FFF:
            steps.append("divisor_exp7fff_cw_plain")
            branch = "cw_plain_fdivp_459a88"
        else:
            steps.append("divisor_top_add_test")
            branch = ("cw_plain_fdivp_459a88" if not dtop31
                      else "rescale_loop_459a68_seam")
    if branch == "rescale_loop_459a68_seam":
        steps.append("rescale_mul_462ac8_loopback_seam")
        return {"steps": steps, "branch": branch, "result_bits": None}
    v = _st.unpack("<d", _st.pack("<Q", dividend_bits & 0xFFFFFFFFFFFFFFFF))[0]
    d = _st.unpack("<d", _st.pack("<Q", divisor_bits & 0xFFFFFFFFFFFFFFFF))[0]
    return {"steps": steps, "branch": branch,
            "result_bits": _st.unpack("<Q", _st.pack("<d", v / d))[0]}
def ldouble_scale_consts() -> dict:
    """Ldouble scale consts (slice
    644) read from binary DGROUP
    (@462ac0/ac4/ac8 f32 singles,
    fileoff 5aa00+va-45c000):
    [462ac0]=3f700000 0.9375 (15/16)
    [462ac4]=3f880000 1.0625 (17/16)
    [462ac8]=5f000000 2^63 exactly.
    @4599e4/fb fmul both operands by
    ac0 (dew!=1) or ac4 (dew==1) in
    s642 scaled paths; @459a6e fmul
    dividend by ac8 in rescale loop
    @459a68 then jmp 459980."""
    return {"ac0_bits": 0x3F700000, "ac0_value": 0.9375,
            "ac4_bits": 0x3F880000, "ac4_value": 1.0625,
            "ac8_bits": 0x5F000000, "ac8_value": 9223372036854775808.0}
def ldouble_rescale_459a68(dividend_bits: int,
                           divisor_bits: int) -> dict:
    """Rescale loop @459a68-83
    (slice 644): fxch st1; fstp st0
    (drop divisor dup); fld st0;
    fmul DWORD[462ac8] (2^63);
    fstp TBYTE[esp+4] temp1 := scaled
    dividend (@459a68-74); fld TBYTE
    [esp+10] divisor; fxch; fldcw
    restore; jmp 459980 LOOP-BACK to
    core head with new temp1 words.
    Scaling by 2^63 exact in binary
    (power of two); modelled on
    double values (temp1 derives
    from a double-widened TBYTE)."""
    import struct as _st
    steps = ["fxch_pop_dup", "fmul_ac8_2pow63", "fstp_temp1", "jmp459980_seam"]
    x = _st.unpack("<d", _st.pack(
        "<Q", dividend_bits & 0xFFFFFFFFFFFFFFFF))[0]
    scaled = x * 9223372036854775808.0
    return {"steps": steps,
            "scaled_bits": _st.unpack("<Q", _st.pack("<d", scaled))[0],
            "ac8_bits": 0x5F000000}
def ldouble_scale_both_4599e4(value_bits: int, divisor_bits: int,
                              use_ac4: bool) -> dict:
    """Scale both @4599e4-fb (slice
    644): dew==1 -> fmul [462ac4]
    (17/16) st0, fxch, fmul [462ac4],
    fxch; else [462ac0] (15/16) same
    dance (@4599e4-f8 / @4599fb-11).
    Then CW restore + fdivp (s642).
    Both operands scaled identically
    (ratio unchanged barring range);
    modelled with Python doubles."""
    import struct as _st
    c = 1.0625 if use_ac4 else 0.9375
    v = _st.unpack("<d", _st.pack(
        "<Q", value_bits & 0xFFFFFFFFFFFFFFFF))[0] * c
    d = _st.unpack("<d", _st.pack(
        "<Q", divisor_bits & 0xFFFFFFFFFFFFFFFF))[0] * c
    return {"steps": ["fmul_both_" + ("ac4" if use_ac4 else "ac0")],
            "value_bits": _st.unpack("<Q", _st.pack("<d", v))[0],
            "divisor_bits": _st.unpack("<Q", _st.pack("<d", d))[0],
            "const_bits": 0x3F880000 if use_ac4 else 0x3F700000}
def float_core_tail_45a5a2(neg_out: int, ch_flag: int,
                           conv_eff: int, width_edi: int,
                           prec_esi: int, exp_arg: int,
                           prec_out_in: int, suffix_dl: int,
                           value_bits: int, copy_len: int) -> dict:
    """Float core tail @45a5a2
    (slice 648): eax=[ebp-c] out
    edx=[ebp-18] neg-out [ebp-10]=
    eax cursor eax++ (@45a5a2-ab);
    neg!=0: cursor=eax(out+1)
    [out]=2dh '-' jmp 45a5c8
    (@45a5ac-b9); else test ch je
    skip; ch!=0: cursor=out+1
    [out]=2bh '+' (@45a5bb-c5).
    edx=cl eff-conv; eax=edi+1;
    cmp 45h jne 45a63a SEAM
    (@45a5c8-d2). E: edx=[ebp+c]
    exp ecx=esi prec-exp; cmp
    edi,ecx jl 45a663 epilogue
    SEAM (@45a5d4-dd); eax=cursor
    ebx=exp edx=scratch call
    45a374 SEAM exp-copy (@45a5e3-
    eb); dl=[ebp+14] suffix;
    esi=eax-out len; dl!=0 &&
    esi<edi: [eax]=dl eax++ esi++
    (@45a5f3-609). Value zero test
    [ebp-20/24]: nonzero ->
    [ebp-1c] prec-out -= exp
    (@45a60c-21). ebx=[ebp+10]
    edx=prec-out ecx=edi-esi
    eax=cursor call 45a2d1 SEAM
    pad; esi+=eax jmp 45a665
    epilogue (s630)."""
    steps = ["cursor_setup"]
    prefix = 0
    advance = 0
    if neg_out & 0xFFFFFFFF:
        prefix = 0x2D
        advance = 1
        steps.append("minus_prefix_store")
    elif ch_flag & 0xFF:
        prefix = 0x2B
        advance = 1
        steps.append("plus_prefix_store")
    else:
        steps.append("no_prefix")
    if (conv_eff & 0xFF) != 0x45:
        steps.append("non_e_45a63a_seam")
        return {"steps": steps, "branch": "non_e_seam",
                "prefix_char": prefix, "cursor_advance": advance,
                "len_after": advance, "prec_out_adj": prec_out_in}
    steps.append("e_width_gate")
    if width_edi < prec_esi - exp_arg:
        steps.append("width_lt_epilogue_seam")
        return {"steps": steps, "branch": "epilogue_45a663_seam",
                "prefix_char": prefix, "cursor_advance": advance,
                "len_after": advance, "prec_out_adj": prec_out_in}
    steps.append("exp_copy_45a374_seam")
    length = copy_len
    if (suffix_dl & 0xFF) != 0 and length < width_edi:
        steps.append("suffix_byte_store")
        length += 1
    vb = value_bits & 0xFFFFFFFFFFFFFFFF
    lo = vb & 0xFFFFFFFF
    hi = (vb >> 32) & 0x7FFFFFFF
    prec_adj = prec_out_in
    if hi != 0 or lo != 0:
        prec_adj = prec_out_in - exp_arg
        steps.append("prec_out_minus_exp")
    else:
        steps.append("value_zero_prec_unchanged")
    steps.append("pad_45a2d1_seam_epilogue")
    return {"steps": steps, "branch": "e_continue_seam",
            "prefix_char": prefix, "cursor_advance": advance,
            "len_after": length, "prec_out_adj": prec_adj}
def float_none_body_45a63a(cursor_off: int, prec_out: int,
                           prec_esi: int, width: int,
                           copy_len: int) -> dict:
    """Float non-E body @45a63a
    (slice 651): ebx=[ebp-10]
    cursor edx=[ebp-1c] prec-out
    ecx=[ebp-c] out; edx++ ebx-=
    ecx (cursor-out len) edx+=esi
    prec edx+=ebx (@45a63a-48);
    cmp edi,edx jl 45a663 (width<
    total -> esi=eax=width+1 from
    lea @45a5cc, epilogue star).
    Else ebx=prec-out edx=scratch
    eax=cursor ecx=esi prec esi=
    out call 45a374 exp-copy s649
    (@45a64e-5c); eax-=esi copy-len
    fallthrough 45a663 esi=eax.
    Epilogue @45a665 s630: esi>edi
    jg star-refill 45a518 else
    45a3d7 tail SEAM. Composes
    float_epilogue_45a665 verdict."""
    steps = ["total_len_compute"]
    total = (prec_out + 1) + prec_esi + cursor_off
    if width < total:
        steps.append("width_lt_total_epilogue")
        epi = float_epilogue_45a665(width + 1, width)
        steps.append("epilogue_gate_s630")
        return {"steps": steps, "branch": epi["branch"],
                "total_cmp": total, "esi_out": width + 1,
                "via": "width_gate"}
    steps.append("exp_copy_45a374_call_s649")
    epi = float_epilogue_45a665(copy_len, width)
    steps.append("epilogue_gate_s630")
    return {"steps": steps, "branch": epi["branch"],
            "total_cmp": total, "esi_out": copy_len,
            "via": "copy_path"}
def float_tail_pad_45a3d7(content: bytes, width: int) -> dict:
    """Float tail pad @45a3d7
    (slice 652): edi=eax out esi=
    edx len ebx=width; cmp edx,ebx
    je ret (@45a3e4-6). Save
    [edi+1] byte2. Reverse-copy len
    bytes to [edi+width-len..]
    (@45a3ee-04 loop eax from end
    dec). al=[edi] now (orig first
    byte at out base): cmp '.' ->
    ebx-- [edi+ebx]='0' (@45a40a-
    14; ".5"->"0.5"). Sign '+/-':
    byte2=='.' -> [edi+ebx]='0'
    (over sign slot) ebx-- dl=[edi]
    sign [edi+ebx]=dl (@45a420-31;
    "+.5"->"+0.5"). Fill: edx=20h
    eax=edi call 44fa50 spaces into
    [edi..edi+ebx) (@45a434-3b).
    Precondition len<=width (caller
    epilogue s630); final buffer =
    spaces + adjusted content."""
    steps = ["len_eq_width_check"]
    data = bytes(content)
    ln = len(data)
    if ln == width:
        steps.append("equal_ret")
        return {"steps": steps, "out_bytes": data, "branch": "equal"}
    steps.append("reverse_copy_right_align")
    buf = bytearray(width)
    buf[width - ln:] = data
    fill = width - ln
    steps.append("first_byte_dot_check")
    first = data[0] if ln > 0 else 0
    if first == 0x2E:
        buf[width - ln - 1] = 0x30
        fill -= 1
        steps.append("leading_zero_before_dot")
    elif first in (0x2B, 0x2D) and ln > 1 and data[1] == 0x2E:
        buf[width - ln] = 0x30
        buf[width - ln - 1] = first
        fill -= 1
        steps.append("sign_then_zero_before_dot")
    steps.append("space_fill_44fa50")
    for i in range(fill):
        buf[i] = 0x20
    return {"steps": steps, "out_bytes": bytes(buf),
            "branch": "padded"}
def ldouble_round_458946(a_lo: int, a_hi: int) -> dict:
    """Ldouble round @458946
    (slice 701): esi=edx B,
    ebp=eax A; load A pair,
    xchg, store copy to B
    (@45894b-5a). ecx=hi&
    7ff00000h expbits:
    ==0 -> zero [B] ret
    (@45895f-65/71-79);
    >=43300000h -> xchg back,
    zero [A] ret (@458967-71);
    bx=(ecx>>14h)-3ffh jb ->
    zero [B] (@45897f-89/71).
    Normal: mask build
    edx=fff00000h sar e (>14h:
    sar15h+rcr eax,1+sar e-15h;
    else sar cl, eax=0); [B+4]&
    =edx,[B]&=eax; ~masks &
    [A] -> 458a21 u64->double
    s626 SEAM (edi=expbits);
    res_hi!=0 -> edx|=sign
    (orig hi&80000000h popped);
    store [A]=res pair
    (@45898b-9cd)."""
    def sar32(v, n):
        v &= 0xFFFFFFFF
        s = v - 0x100000000 if v & 0x80000000 else v
        return (s >> n) & 0xFFFFFFFF
    steps = ["copy_a_to_b"]
    alo = a_lo & 0xFFFFFFFF
    ahi = a_hi & 0xFFFFFFFF
    ecx = ahi & 0x7FF00000
    b_pair = (alo, ahi)
    a_pair = (alo, ahi)
    if ecx == 0:
        steps.append("exp0_zero_b")
        return {"steps": steps, "branch": "exp0_zero_b",
                "a_pair": a_pair, "b_pair": (0, 0)}
    if ecx >= 0x43300000:
        steps.append("huge_zero_a")
        return {"steps": steps, "branch": "huge_zero_a",
                "a_pair": (0, 0), "b_pair": b_pair}
    e = ((ecx >> 20) - 0x3FF) & 0xFFFF
    if e & 0x8000 or ((ecx >> 20) - 0x3FF) < 0:
        steps.append("underflow_zero_b")
        return {"steps": steps, "branch": "underflow_zero_b",
                "a_pair": a_pair, "b_pair": (0, 0)}
    steps.append("mask_build")
    if e > 0x14:
        edx_m = sar32(0xFFF00000, 0x15)
        eax_m = sar32(0x80000000, e - 0x15)
    else:
        edx_m = sar32(0xFFF00000, e)
        eax_m = 0
    b_pair = (alo & eax_m, ahi & edx_m)
    steps.append("mask_b_and_convert_rem_seam")
    rem = u64_double_458a21(alo & (~eax_m & 0xFFFFFFFF),
                            ahi & (~edx_m & 0xFFFFFFFF), ecx)
    res_hi = rem["edx"]
    if res_hi != 0:
        res_hi |= ahi & 0x80000000
    a_pair = (rem["eax"], res_hi)
    return {"steps": steps, "branch": "normal",
            "a_pair": a_pair, "b_pair": b_pair}
def hex_u64_double_4589d6(digits: bytes) -> dict:
    """Hex to double @4589d6
    (slice 702): esi=eax str,
    pushes save dst edx; acc
    edx:ecx:eax=0. Loop al=
    [esi] je end (@4589e4-e8);
    edi=edx ebx=ecx; ecx*=2
    adc; ecx*=2 adc; ecx+=ebx
    adc edi (*5); ecx*=2 adc
    (*10); al&=0fh; ecx+=eax
    adc edx,0; esi++ (@4589ea-
    a06). End: eax=ecx, edi=
    43300000h, call 458a21 s626
    SEAM; [dst]=eax/edx pair
    (@458a08-20). digit=byte&f
    (0-9 exact, a-f -> 1-6)."""
    steps = ["acc_loop_x10_add"]
    acc = 0
    for b in digits.split(b"\x00", 1)[0]:
        acc = (acc * 10 + (b & 0xF)) & 0xFFFFFFFFFFFFFFFF
    steps.append("convert_458a21_seam")
    res = u64_double_458a21(acc & 0xFFFFFFFF,
                            (acc >> 32) & 0xFFFFFFFF, 0x43300000)
    return {"steps": steps, "branch": "done", "acc": acc,
            "ret_pair": (res["eax"], res["edx"])}
