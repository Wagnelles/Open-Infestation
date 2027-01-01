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

import assets_core
import assets_float
import assets_thread
import assets_core
from typing import NamedTuple


def parse_cbmp(payload: bytes) -> Cbmp:
    if len(payload) < assets_engine.CBMP_HDR.size:
        raise assets_engine.AssetsError(f"cbmp payload too short: {len(payload)} bytes")
    magic, inner, w, h, f12, f14, f16, f20 = assets_engine.CBMP_HDR.unpack_from(payload, 0)
    if magic != b"cbmp":
        raise assets_engine.AssetsError(f"bad cbmp magic {magic!r}")
    if len(payload) != assets_engine.CBMP_HDR.size + inner:
        raise assets_engine.AssetsError(f"cbmp inner size {inner} != payload-24 ({len(payload) - 24})")
    if w == 0 or h == 0:
        raise assets_engine.AssetsError(f"cbmp with zero dimension {w}x{h}")
    c = assets_engine.Cbmp(w, h, f12, f14, f16, f20, inner, "")
    if f14 == 8:
        if inner != w * h:
            raise assets_engine.AssetsError(f"plain cbmp inner {inner} != {w}x{h}={w * h}")
        c.variant = "plain"
        c.pixels = payload[assets_engine.CBMP_HDR.size:]
        return c
    if f14 != 776:
        raise assets_engine.AssetsError(f"cbmp with unknown field14={f14} (expected 8=plain or 776=rowtable)")
    # Row-table variant.
    if len(payload) < assets_engine.CBMP_HDR.size + 4 * h:
        raise assets_engine.AssetsError(f"rowtable cbmp {w}x{h} truncated offset table")
    offs = [struct.unpack_from("<I", payload, assets_engine.CBMP_HDR.size + i * 4)[0] for i in range(h)]
    if offs and (offs[0] != 4 * h or any(b < a for a, b in zip(offs, offs[1:])) or offs[-1] > inner):
        raise assets_engine.AssetsError(f"rowtable cbmp {w}x{h}: offset table does not validate "
                          f"(first={offs[0] if offs else None}, last={offs[-1] if offs else None}, inner={inner})")
    c.variant = "rowtable"
    c.row_offsets = offs
    c.rows = []
    pixels = bytearray()
    for i, start in enumerate(offs):
        end = offs[i + 1] if i + 1 < len(offs) else inner
        row = payload[assets_engine.CBMP_HDR.size + start:assets_engine.CBMP_HDR.size + end]
        c.rows.append(row)
        pixels += assets_engine._decode_rle_row(row, w, f"row {i} of {w}x{h} cbmp")
    c.pixels = bytes(pixels)
    return c
def parse_palette(payload: bytes) -> bytes:
    if len(payload) != 768:
        raise assets_engine.AssetsError(f"pal0 payload must be 768 bytes, got {len(payload)}")
    return payload
def parse_scen(payload: bytes) -> Scen:
    if len(payload) != assets_engine.SCEN_LEN:
        raise assets_engine.AssetsError(f"scen payload must be {assets_engine.SCEN_LEN} bytes, got {len(payload)}")
    kind = struct.unpack_from("<I", payload, 0)[0]
    title = payload[4:44].split(b"\0", 1)[0].decode("ascii", errors="strict")
    version = payload[44:44 + 32].split(b"\0", 1)[0].decode("ascii", errors="strict")
    return assets_engine.Scen(kind=kind, title=title, version=version, payload_len=len(payload))
def parse_snd8(p: bytes) -> bytes:
    """snd8 payload is raw 8-bit unsigned PCM samples at 22050 Hz mono
    (format built in Ei.exe at 0x45064b: tag=1, ch=1, rate=22050, bits=8)."""
    if not p:
        raise assets_engine.AssetsError("snd8 payload is empty")
    return p
def parse_font(p: bytes) -> Font:
    """Header 4 bytes, then 10-byte records from +4:
    [char+style u16][xoff u16][yoff u16][width u16][height u16].
    Records run until a record with char byte 0; rest is zero padding."""
    if len(p) < 14 or (len(p) - 4) % 10 != 0:
        raise assets_engine.AssetsError(f"font payload size {len(p)} is not 4 + 10*k")
    sheet_id, tracking = struct.unpack_from("<HH", p, 0)
    glyphs: list[assets_engine.Glyph] = []
    off = 4
    terminated = False
    while off + 10 <= len(p):
        packed, xoff, yoff, w, h = struct.unpack_from("<5H", p, off)
        if packed & 0xFF == 0:
            off += 10  # skip terminator record (residual fields may be nonzero)
            terminated = True
            break
        glyphs.append(assets_engine.Glyph(char=chr(packed & 0xFF), advance_override=packed >> 8,
                             width=w, height=h, x_offset=xoff, y_offset=yoff))
        off += 10
    if not terminated:
        raise assets_engine.AssetsError("font glyph table has no terminator record")
    if any(p[off:]):
        raise assets_engine.AssetsError("font payload has nonzero bytes after glyph table terminator record")
    return assets_engine.Font(sheet_id=sheet_id, tracking=tracking, glyphs=glyphs)
def parse_sggm(p: bytes) -> Sggm:
    if len(p) != 5836:
        raise assets_engine.AssetsError(f"sggm payload must be 5836 bytes, got {len(p)}")
    tick = struct.unpack_from("<I", p, 0)[0]
    title = assets_engine._cstr(p[206:286], "sggm title")
    comms = []
    for m in re.finditer(rb"\[\d\d:\d\d\][^\x00]{0,90}", p):
        comms.append(m.group().decode("ascii", errors="replace").rstrip())
    return assets_engine.Sggm(tick_ms=tick, title=title, comms=comms)
def parse_sgpl(p: bytes) -> Sgpl:
    if len(p) != 254:
        raise assets_engine.AssetsError(f"sgpl payload must be 254 bytes, got {len(p)}")
    u = lambda off: struct.unpack_from("<H", p, off)[0]  # noqa: E731
    return assets_engine.Sgpl(name=assets_engine._cstr(p[0:32], "sgpl name"), tag=assets_engine._ascii_str(p[32:36], "sgpl tag"),
                tag2=assets_engine._ascii_str(p[36:40], "sgpl tag2"),
                weapon_ref=struct.unpack_from("<i", p, 44)[0],
                grid_x=u(64), grid_y=u(66), sprite_a=u(68), sprite_b=u(70),
                f76=u(76), role=u(78), f80=struct.unpack_from("<h", p, 80)[0],
                health=u(82), f84=u(84), job=assets_engine._cstr(p[92:124], "sgpl job"), rest=p[124:])
def parse_sgwp(p: bytes) -> Sgwp:
    if len(p) != 62:
        raise assets_engine.AssetsError(f"sgwp payload must be 62 bytes, got {len(p)}")
    u = lambda off: struct.unpack_from("<H", p, off)[0]  # noqa: E731
    return assets_engine.Sgwp(wid=assets_engine._ascii_str(p[0:4], "sgwp id"), room=assets_engine._ascii_str(p[4:8], "sgwp room"),
                grid_x=u(8), grid_y=u(10), type_idx=u(12), template=assets_engine._ascii_str(p[14:18], "sgwp template"),
                holder=assets_engine._cstr(p[22:26], "sgwp holder"),
                fields=(u(18), u(20), u(26), u(28), u(30), u(32), u(34)), rest=p[36:])
def parse_sgpo(p: bytes) -> Sgpo:
    if len(p) != 442:
        raise assets_engine.AssetsError(f"sgpo payload must be 442 bytes, got {len(p)}")
    return assets_engine.Sgpo(oid=assets_engine._ascii_str(p[0:4], "sgpo id"), f4=struct.unpack_from("<H", p, 4)[0],
                x=struct.unpack_from("<H", p, 426)[0], y=struct.unpack_from("<H", p, 428)[0],
                rest=p[6:426])
def parse_sgex(p: bytes) -> Sgex:
    if len(p) != 10:
        raise assets_engine.AssetsError(f"sgex payload must be 10 bytes, got {len(p)}")
    return assets_engine.Sgex(name=assets_engine._ascii_str(p[0:4], "sgex name"), fields=struct.unpack_from("<3H", p, 4))
def parse_sgrm(p: bytes) -> Sgrm:
    if len(p) != 18:
        raise assets_engine.AssetsError(f"sgrm payload must be 18 bytes, got {len(p)}")
    return assets_engine.Sgrm(room=assets_engine._ascii_str(p[0:4], "sgrm room"), fields=struct.unpack_from("<7H", p, 4))
def parse_sggl(p: bytes) -> Sggl:
    if len(p) != 332:
        raise assets_engine.AssetsError(f"sggl payload must be 332 bytes, got {len(p)}")
    return assets_engine.Sggl(gid=struct.unpack_from("<H", p, 0)[0],
                state=struct.unpack_from("<H", p, 2)[0], rest=p[4:])
def parse_sgmd(p: bytes) -> Sgmd:
    if len(p) != 606:
        raise assets_engine.AssetsError(f"sgmd payload must be 606 bytes, got {len(p)}")
    def _ref(raw: bytes) -> str:
        if raw == b"\xff\xff\xff\xff" or not any(raw):
            return ""
        return raw.decode("ascii") if all(32 <= b < 127 for b in raw) else ""

    slots = []
    for i in range(20):
        s = p[6 + i * 30:6 + (i + 1) * 30]
        slots.append(assets_engine.SgmdSlot(name=assets_engine._ascii_str(s[0:4], f"sgmd slot {i} name"),
                              timer=struct.unpack_from("<i", s, 4)[0],
                              target=assets_engine._cstr(s[8:12], f"sgmd slot {i} target"),
                              ref2=_ref(s[12:16]),
                              f16=struct.unpack_from("<I", s, 16)[0],
                              ref3=_ref(s[20:24]), byte26=s[26], rest=s[12:]))
    return assets_engine.Sgmd(alien_id=assets_engine._ascii_str(p[0:4], "sgmd alien id"),
                f4=struct.unpack_from("<H", p, 4)[0], slots=slots)
def parse_sseq(p: bytes) -> Sseq:
    if len(p) < 24 or (len(p) - 14) % 10 != 0:
        raise assets_engine.AssetsError(f"sseq payload size {len(p)} is not 24 + 10*k")
    sheet_id, f2, delay, f6, f8, w, h, ax, ay, f18, f20 = struct.unpack_from("<11H", p, 0)
    fd = p[22:]
    end = fd.find(b"\xff")
    if end < 0:
        raise assets_engine.AssetsError("sseq frame program has no 0xFF terminator")
    if any(fd[end + 1:]):
        raise assets_engine.AssetsError("sseq bytes after 0xFF terminator are nonzero (padding must be zero)")
    return assets_engine.Sseq(sheet_id=sheet_id, f2=f2, delay=delay, f6=f6, f8=f8, width=w, height=h,
                anchor_x=ax - 65536 if ax > 32767 else ax,
                anchor_y=ay - 65536 if ay > 32767 else ay,
                f18=f18, f20=f20, program=fd[:end], events=assets_engine.decode_program(fd[:end]))
def rle_decode_44f7cc(src: bytes) -> bytes:
    """FUN_44f7cc RLE decode (slice 263): end =
    src+len (@0x44f7da-44f7ef); loop while src<end:
    byte<0xc0 -> literal copy 1 (@0x44f7f7-44f802);
    byte>=0xc0 -> run of (byte-0xc0) copies of next
    byte, src+=2 (@0x44f804-44f813 rep stosb)."""
    out = bytearray()
    i = 0
    while i < len(src):
        b = src[i]
        if b < 0xC0:
            out.append(b)
            i += 1
        else:
            count = (b - 0xC0) & 0xFF
            val = src[i + 1] if i + 1 < len(src) else 0
            out.extend(bytes([val]) * count)
            i += 2
    return bytes(out)
def lz_decode_44f9c4(src: bytes) -> bytes:
    """FUN_44f9c4 LZ decode (slice 263): end =
    src+len (@0x44f9ce-44f9d0); loop while src<end
    (@0x44fa36-44fa39 unsigned jb): byte==0xef ->
    literal escape, copy src[1], src+=2
    (@0x44f9d3-44f9e4); byte<0xef -> literal,
    src+=1 (@0x44f9e6-44f9ed); else packet: d =
    u32le(src), count = ((b&0xf)<<8)|((d>>4)&0xf0),
    offset = (d>>12)&0xfff from sliding dst base;
    copy count bytes (count 0 = none, edx==-1
    shortcut @0x44fa12-44fa16); src+=3
    (@0x44fa21). After each token, if
    produced-base >= 0x1000 (signed), base +=
    0x1000 (@0x44fa24-44fa30)."""
    out = bytearray()
    i = 0
    base = 0
    while i < len(src):
        b = src[i]
        if b == 0xEF:
            out.append(src[i + 1] if i + 1 < len(src) else 0)
            i += 2
        elif b < 0xEF:
            out.append(b)
            i += 1
        else:
            d = int.from_bytes(src[i:i + 4].ljust(4, b"\0"), "little")
            count = ((b & 0xF) << 8) | ((d >> 4) & 0xF0)
            offset = (d >> 12) & 0xFFF
            pos = base + offset
            for k in range(count):
                out.append(out[pos + k] if pos + k < len(out) else 0)
            i += 3
        if len(out) - base >= 0x1000:
            base += 0x1000
    return bytes(out)
def skipcopy_decode_44f6c4(src: bytes, dst_len: int,
                           limit: int,
                           len_budget: int) -> tuple:
    """FUN_44f6c4 skip-copy decode (slice 263):
    dst zero-filled dst_len via FUN_44fa50
    (@0x44f6d9-44f6df); len_budget==0 -> exit at
    once (@0x44f6e9). Per token: b=src[i], skip =
    b>>1 (sar1 @0x44f702), budget-=1 (dec %ebx
    @0x44f704), pos+=skip (@0x44f705); pos>limit
    unsigned -> report(0x271e) exit (@0x44f70f-
    44f727). Odd b: copy skip bytes from src+i+1,
    budget-=skip more, i+=1+skip (@0x44f72c-
    44f752). Even b: skip only (@0x44f754). Loop
    while budget!=0 (@0x44f756). Returns
    (dst_bytes, overrun, pos). Src exhaustion
    breaks loop (binary would over-read — seam)."""
    dst = bytearray(dst_len & 0xFFFFFFFF)
    remaining = len_budget & 0xFFFFFFFF
    if remaining == 0:
        return (bytes(dst), False, 0)
    pos = 0
    i = 0
    while remaining != 0:
        if i >= len(src):
            break
        b = src[i]
        i += 1
        skip = b >> 1
        remaining = (remaining - 1) & 0xFFFFFFFF
        pos += skip
        if pos > (limit & 0xFFFFFFFF):
            return (bytes(dst), True, pos)
        if b & 1:
            chunk = src[i:i + skip]
            start = pos - skip
            end = min(start + len(chunk), len(dst))
            if start < end:
                dst[start:end] = chunk[:end - start]
            remaining = (remaining - skip) & 0xFFFFFFFF
            i += skip
    return (bytes(dst), False, pos)
def codec_lazy_init_44f1e0(cached_nonzero: bool,
                           init_result: int) -> dict:
    """Codec lazy-init @44f1e0
    (slice 683): push ebx,edx;
    cmp [4623a4],0 jne 44f229
    eax=0 ret (@44f1e2-e9/229);
    edx=45d9b0 "codec", eax=
    46239c desc, call 44ab90
    SEAM -> [4726a0]=eax handle
    (@44f1eb-fa); eax=[4623a8]
    call 44dc20 SEAM; [4623a4]=
    eax cached (@44f1ff-209);
    eax==0: reporter 44abe0
    (2710h,[4726a0]) SEAM ret
    (@44f20e-28); else eax=0
    ret (@44f229)."""
    steps = ["cached_test"]
    if cached_nonzero:
        steps.append("cached_ret0")
        return {"steps": steps, "branch": "cached_ret0",
                "ret_eax": 0, "cached_store": None}
    steps.append("lookup_44ab90_seam_store_handle")
    steps.append("init_44dc20_seam_store_cached")
    if (init_result & 0xFFFFFFFF) == 0:
        steps.append("init_null_reporter_seam")
        return {"steps": steps, "branch": "init_fail_reporter_seam",
                "ret_eax": None, "cached_store": 0,
                "reporter_arg": 0x2710}
    steps.append("init_ok_ret0")
    return {"steps": steps, "branch": "init_ok_ret0", "ret_eax": 0,
            "cached_store": init_result & 0xFFFFFFFF}
def codec_dispatch_44f230() -> dict:
    """Codec dispatch @44f230
    (slice 683): push edx;
    eax=[4623a4] cached codec;
    edx=0; call 44dc8c SEAM;
    [4623a4]=edx post-call
    store; pop edx; ret
    (@44f230-44)."""
    return {"steps": ["push_edx_save", "load_cached_4623a4",
                     "call_44dc8c_seam"],
            "branch": "dispatch_seam", "edx_arg": 0,
            "desc": 0x4623A4}
def codec_surface_44f25a(w_dword: int, h_dword: int,
                         mode14: int, cached_area: int,
                         f20_field: int, reinit_result: int,
                         codec_cached_after: int) -> dict:
    """Codec surface @44f25a
    (slice 684): edx=eax desc;
    eax=sar([desc+2],10h)
    ebx=sar([desc+4],10h)
    ebx*=eax imul (@44f260-6c).
    [desc+14h]==0 je dispatch;
    prod<=[4623a8] unsigned jbe
    je dispatch (@44f26f-7b).
    Else reinit: eax=[4623a4]
    44dc8c SEAM; eax=ebx prod;
    [4623a8]=ebx; 44dc20 SEAM;
    [4623a4]=eax; ==0 reporter
    44abe0(2710h,[4726a0]) SEAM
    eax=0 epilogue (@44f27d-b3).
    Dispatch: mode=[desc+14h]
    cmp 3 ja reporter 2711h eax0
    (@44f2b8-be/319-35); jmp
    [mode*4+44f248] JT (0 ->
    44f2c8 eax=[desc+20h] ret;
    1 -> 44f9c4 SEAM; 2 ->
    44f7cc SEAM; 3 -> 44f6c4
    SEAM; all -> eax=[4623a4]
    ret @44f336)."""
    def sar16(v):
        v &= 0xFFFFFFFF
        return (v >> 16) - 0x10000 if v & 0x80000000 else v >> 16
    steps = ["prod_sar16_imul"]
    prod = (sar16(w_dword) * sar16(h_dword)) & 0xFFFFFFFF
    mode = mode14 & 0xFFFFFFFF
    area = cached_area & 0xFFFFFFFF
    if mode != 0 and prod > area:
        steps.append("reinit_dispatch_seam")
        steps.append("reinit_init_store_seam")
        if (reinit_result & 0xFFFFFFFF) == 0:
            steps.append("reinit_null_reporter2710_seam")
            return {"steps": steps, "branch": "reinit_fail_reporter",
                    "ret_eax": 0, "prod": prod, "reporter_arg": 0x2710,
                    "cached_after": codec_cached_after & 0xFFFFFFFF}
        steps.append("reinit_ok_dispatch")
    if mode > 3:
        steps.append("bad_mode_reporter2711_seam")
        return {"steps": steps, "branch": "bad_mode_reporter",
                "ret_eax": 0, "prod": prod, "reporter_arg": 0x2711,
                "cached_after": codec_cached_after & 0xFFFFFFFF}
    if mode == 0:
        steps.append("mode0_ret_f20")
        return {"steps": steps, "branch": "mode0_ret_f20",
                "ret_eax": f20_field & 0xFFFFFFFF, "prod": prod,
                "reporter_arg": None,
                "cached_after": codec_cached_after & 0xFFFFFFFF}
    steps.append(f"mode{mode}_call_seam")
    return {"steps": steps, "branch": f"mode{mode}_seam",
            "ret_eax": codec_cached_after & 0xFFFFFFFF,
            "prod": prod, "reporter_arg": None,
            "cached_after": codec_cached_after & 0xFFFFFFFF}
def decoder_fn_44f258(case) -> str:
    """FUN_44f258 decoder select (slice 292): JT
    @0x44f248 entries case0=0x44f2c8 direct,
    case1=0x44f2d2 lz, case2=0x44f2e4 rle,
    case3=0x44f2f6 skipcopy; case None (>3)
    -> report 0x2711 ret 0 (@0x44f319-447335).
    Census: these are the ONLY call sites of
    FUN_44f9c4/44f7cc/44f6c4 in Ei.exe
    (objdump linear sweep: 0x44f2dd, 0x44f2ef,
    0x44f312)."""
    return {0: "direct_44f2c8", 1: "lz_44f9c4",
            2: "rle_44f7cc", 3: "skipcopy_44f6c4"}.get(
                case, "report_2711")
def decoder_call_args_44f258(case, node8: int,
                             node20: int,
                             src_first_dword: int,
                             cached_size: int,
                             scratch: int) -> dict:
    """FUN_44f258 decoder call args (slice 292):
    cases1/2: eax=[0x4623a4] scratch dst,
    ebx=dword[node+8], edx=dword[node+0x20] src
    (@0x44f2d2-44f2dd lz, @0x44f2e4-44f2ef rle).
    case3: eax=dword[node+0x20], push 0,
    ecx=[0x4623a8], ebx=dword[eax] first dword,
    edx=dword[node+8]-ebx budget, eax+=ebx src,
    ebx=[0x4623a4] dst, call FUN_44f6c4
    (@0x44f2f6-44f312). Cases 0/None: no call.
    Returns register-value dict (all u32)."""
    out = {"fn": decoder_fn_44f258(case)}
    if case in (1, 2):
        out.update({"eax_dst": scratch & 0xFFFFFFFF,
                    "ebx": node8 & 0xFFFFFFFF,
                    "edx_src": node20 & 0xFFFFFFFF})
    elif case == 3:
        out.update({
            "eax_src": (node20 + src_first_dword) & 0xFFFFFFFF,
            "ebx_dst": scratch & 0xFFFFFFFF,
            "ecx_size": cached_size & 0xFFFFFFFF,
            "edx_budget": (node8 - src_first_dword) & 0xFFFFFFFF,
            "stack_args": [0]})
    return out
def parse_sgpl_tail(p: bytes) -> dict:
    """sgpl tail fields (payload[124:], slice-124 corpus census over
    all 713 shipped sgpl in 20 saves). p = full 254B sgpl payload.
    Returns dict of u16 fields at absolute offsets:
    - w124: patr template id (corpus: 5 Cocoon,6 Grub,7 Warrior,
      8 Thinker,9 Hunter,11 Queen,20/21 Trooper,22 Physicist,
      24 Technician,25 Medical Officer,26 Commander,27
      Janitor/Mechanic/Cook,28 Barman,33 Biologist,34 Cleaner
      Robot,35 Service Robot,36 Spy Camera).
    - b126/b127: packed bytes (UNVERIFIED split).
    - w128: 0 or 8 (20/713). w130: enum {0,1,2,3}.
    - w132/w134: UNVERIFIED packed pairs.
    - w136: {0,15,30,60,90}. w138: {0,23,24}. w140: {0,50,90,95}.
    - w142..w152 (six): 0 or 100..117 by offset parity (even
      offsets even values 100..116, odd offsets odd 101..117).
    - w154: multiples of 1000 in 1000..21000 excl 20000.
    - w160/w162: small ints. w164 flag: 1 iff w166/w168/w170 block
      nonzero (50/713; corpus-perfect correlation).
    - room178: bytes[178:182] ascii 'RM##' (all 713).
    - w182/w184: varying small ints. w186/w222: 0/1 flags.
    - w192: {0,256,257}. w194: {0,1,256}. Rare block w212..w220
      (<=3/713). Bytes 196..211 all zero in corpus."""
    def u(off):
        return struct.unpack_from("<H", p, off)[0]
    return {
        'w124_template': u(124),
        'b126': p[126], 'b127': p[127],
        'w128': u(128), 'w130': u(130),
        'w132': u(132), 'w134': u(134),
        'w136': u(136), 'w138': u(138), 'w140': u(140),
        'w142_152': tuple(u(o) for o in (142, 144, 146, 148, 150, 152)),
        'w154': u(154), 'w160': u(160), 'w162': u(162),
        'w164_flag': u(164),
        'w166': u(166), 'w168': u(168), 'w170': u(170),
        'room178': p[178:182].decode("ascii", "replace"),
        'w182': u(182), 'w184': u(184),
        'w186': u(186), 'w192': u(192), 'w194': u(194),
        'w212': u(212), 'w214': u(214), 'w216': u(216),
        'w218': u(218), 'w220': u(220), 'w222': u(222),
    }
