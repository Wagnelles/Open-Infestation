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

CBMP_HDR = struct.Struct("<4sIHHHHII")   # 24 bytes
SCEN_LEN = 3640


class AssetsError(ValueError):
    pass


@dataclass
class Cbmp:
    width: int
    height: int
    field12: int
    field14: int
    field16: int
    field20: int
    inner: int
    variant: str                    # 'plain' | 'rowtable'
    pixels: bytes | None = None     # plain only: width*height indices
    row_offsets: list[int] | None = None  # rowtable only
    rows: list[bytes] | None = None       # rowtable only: raw RLE rows


def parse_cbmp(payload: bytes) -> Cbmp:
    if len(payload) < CBMP_HDR.size:
        raise AssetsError(f"cbmp payload too short: {len(payload)} bytes")
    magic, inner, w, h, f12, f14, f16, f20 = CBMP_HDR.unpack_from(payload, 0)
    if magic != b"cbmp":
        raise AssetsError(f"bad cbmp magic {magic!r}")
    if len(payload) != CBMP_HDR.size + inner:
        raise AssetsError(f"cbmp inner size {inner} != payload-24 ({len(payload) - 24})")
    if w == 0 or h == 0:
        raise AssetsError(f"cbmp with zero dimension {w}x{h}")
    c = Cbmp(w, h, f12, f14, f16, f20, inner, "")
    if f14 == 8:
        if inner != w * h:
            raise AssetsError(f"plain cbmp inner {inner} != {w}x{h}={w * h}")
        c.variant = "plain"
        c.pixels = payload[CBMP_HDR.size:]
        return c
    if f14 != 776:
        raise AssetsError(f"cbmp with unknown field14={f14} (expected 8=plain or 776=rowtable)")
    # Row-table variant.
    if len(payload) < CBMP_HDR.size + 4 * h:
        raise AssetsError(f"rowtable cbmp {w}x{h} truncated offset table")
    offs = [struct.unpack_from("<I", payload, CBMP_HDR.size + i * 4)[0] for i in range(h)]
    if offs and (offs[0] != 4 * h or any(b < a for a, b in zip(offs, offs[1:])) or offs[-1] > inner):
        raise AssetsError(f"rowtable cbmp {w}x{h}: offset table does not validate "
                          f"(first={offs[0] if offs else None}, last={offs[-1] if offs else None}, inner={inner})")
    c.variant = "rowtable"
    c.row_offsets = offs
    c.rows = []
    pixels = bytearray()
    for i, start in enumerate(offs):
        end = offs[i + 1] if i + 1 < len(offs) else inner
        row = payload[CBMP_HDR.size + start:CBMP_HDR.size + end]
        c.rows.append(row)
        pixels += _decode_rle_row(row, w, f"row {i} of {w}x{h} cbmp")
    c.pixels = bytes(pixels)
    return c


def _decode_rle_row(row: bytes, width: int, ctx: str) -> bytes:
    """One row-table row: even byte = skip byte//2, odd = copy byte//2 literals."""
    out = bytearray()
    i = 0
    while i < len(row):
        b = row[i]
        i += 1
        if b & 1:
            n = b // 2
            if i + n > len(row):
                raise AssetsError(f"{ctx}: literal run of {n} overruns row segment")
            out += row[i:i + n]
            i += n
        else:
            out += b"\x00" * (b // 2)
        if len(out) > width:
            raise AssetsError(f"{ctx}: decoded row exceeds width {width}")
    if len(out) != width:
        raise AssetsError(f"{ctx}: decoded {len(out)} pixels != width {width}")
    return bytes(out)


def parse_palette(payload: bytes) -> bytes:
    if len(payload) != 768:
        raise AssetsError(f"pal0 payload must be 768 bytes, got {len(payload)}")
    return payload


@dataclass
class Scen:
    kind: int
    title: str
    version: str
    payload_len: int


def parse_scen(payload: bytes) -> Scen:
    if len(payload) != SCEN_LEN:
        raise AssetsError(f"scen payload must be {SCEN_LEN} bytes, got {len(payload)}")
    kind = struct.unpack_from("<I", payload, 0)[0]
    title = payload[4:44].split(b"\0", 1)[0].decode("ascii", errors="strict")
    version = payload[44:44 + 32].split(b"\0", 1)[0].decode("ascii", errors="strict")
    return Scen(kind=kind, title=title, version=version, payload_len=len(payload))


def _ascii_str(raw: bytes, ctx: str) -> str:
    try:
        return raw.decode("ascii")
    except UnicodeDecodeError as exc:
        raise AssetsError(f"{ctx}: non-ASCII string {raw!r}") from exc


def _cstr(raw: bytes, ctx: str) -> str:
    return _ascii_str(raw.split(b"\0", 1)[0], ctx)


@dataclass
class Lply:
    grid_x: int
    grid_y: int
    room: str
    role: int
    name: str
    tag: str
    f46: int
    sprite_a: int
    sprite_b: int
    tail: tuple[int, ...]          # u16s at +52..+68

    @property
    def mind_template_id(self) -> int:
        """Mind template selector = tail word @+68 (pushed by spawn
        0x4145bb as ctor stack arg; read at ctor 0x4141e6 into obj+0x1f6).
        Used only when the patr template's f0 == 1 (see mind_template_for);
        shipped values are 0..13 (mind ids 1..13; 0 = seek misses)."""
        return self.tail[8]


def mind_template_for(patr_f0: int, lply_word68: int) -> int:
    """Mind template id selected at spawn (ctor 0x4141f5-0x41421e):
    if patr.f0 == 1 (alien kinds + Robot) use the lply word@68 value,
    else template 2 ('null' behaviour only)."""
    return lply_word68 if patr_f0 == 1 else 2


@dataclass
class Lwea:
    type_idx: int
    template: str
    room: str
    grid_x: int
    grid_y: int
    fields: tuple[int, ...]        # u16s at +14..+26
    flag28: int
    flag30: int


@dataclass
class Lpob:
    type_idx: int
    template: str
    flag6: int
    x: int
    y: int
    flags12: int
    f14: int
    f16: int
    f20: int
    f22: int
    f26: int
    f28: int
    f30: int
    rest: bytes                    # payload[32:] verbatim (mostly zero)


@dataclass
class Alie:
    f0: int
    stats: tuple[int, ...]         # 8 u16s at +2..+16
    f18: int
    f20: int
    flags: tuple[int, int]         # bytes at +22,+23
    f24: int


@dataclass
class GoalBlockA:
    rid: int                       # u16@+0 (record skipped by engine when 0)
    f2: int                        # u16@+2 == comparison OPERATOR (0..3 shipped; see GOAL_OPS)
    f4a: int                       # i16@+4
    f4b: int                       # i16@+6 == low half of tail[0] (engine copies no separate f4b; kept for readability)
    tail: tuple[int, ...]          # 5 u32s @+6..+25 verbatim

    @property
    def op(self) -> int:
        """Comparison operator == f2 (goal ctor copies it to node+4; evaluator
        at Ei.exe 0x4075ec switches on it via jump table 0x4075dc)."""
        return self.f2

    @property
    def operand(self) -> int:
        """Signed comparison operand == f4a (goal ctor sign-extends it to
        node+8; evaluator compares the condition function's signed result
        against it)."""
        return self.f4a

    @property
    def params(self) -> tuple[int, ...]:
        """Tail parameters copied to the runtime node: ctor loop at
        0x407153 runs 5 iterations (eax edi+i*26 -> sentinel edi+20+i*26,
        +4/iter), copying record+6..+25 (all 5 tail dwords) to
        node+12..+31 (alloc 0x20 exact fit). tail[4] is nonzero in
        4/1330 shipped records and IS engine-visible."""
        return self.tail[:5]


@dataclass
class GoalBlockB:
    rid: int                       # u16@+0 (engine skips zero-id records, scans all 40 slots)
    f2: int
    payload: bytes                 # 20 bytes @+4..+23 (refs/params; semantics by rid/f2 UNVERIFIED)

    @property
    def copied(self) -> bytes:
        """Payload bytes the ctor copies to the runtime node (node+10..+29):
        the loop at 0x407264 runs 5 iterations (eax edi+i*24 -> sentinel
        edi+20+i*24, +4/iter), copying record+4..+23 = the whole 20-byte
        payload. payload[16:20] (nonzero in 140/3747 shipped records)
        IS engine-visible."""
        return self.payload[:20]


@dataclass
class Goal:
    gtype: int
    text: str
    field110: int                  # u8 at +110 (98% nonzero shipped; meaning UNVERIFIED)
    room_ref: str                  # char[4] at +116 when printable (e.g. "RM40"), else ""
    refs: list[tuple[int, str]]    # (offset, token) for EX/RM/CO/AL/WE/SC/PO/CB## tokens at >=+370
    rest: bytes                    # payload[110:] verbatim (condition/action blocks; semantics UNVERIFIED)
    block_a: list[GoalBlockA]      # 10 records x 26B from +110
    block_b: list[GoalBlockB]      # 24B records from +370, zero-id slots skipped (max 40 scanned)
    link_a: tuple[int, int] = (0, 0)  # (goal_id u16@102, expected_state u16@104); ctor -> obj+0x78/0x7e, resolved by id (0x4073c8/0x407408), state compared (0x407654)
    link_b: tuple[int, int] = (0, 0)  # (goal_id u16@106, expected_state u16@108); ctor -> obj+0x80/0x86


def parse_lply(p: bytes) -> Lply:
    if len(p) != 70:
        raise AssetsError(f"lply payload must be 70 bytes, got {len(p)}")
    gx, gy, role = struct.unpack_from("<HHH", p, 0)[0], struct.unpack_from("<H", p, 2)[0], struct.unpack_from("<H", p, 8)[0]
    return Lply(grid_x=gx, grid_y=gy, room=_ascii_str(p[4:8], "lply room"),
                role=role, name=_cstr(p[10:42], "lply name"), tag=_ascii_str(p[42:46], "lply tag"),
                f46=struct.unpack_from("<H", p, 46)[0],
                sprite_a=struct.unpack_from("<H", p, 48)[0],
                sprite_b=struct.unpack_from("<H", p, 50)[0],
                tail=struct.unpack_from("<9H", p, 52))


def parse_lwea(p: bytes) -> Lwea:
    if len(p) != 32:
        raise AssetsError(f"lwea payload must be 32 bytes, got {len(p)}")
    return Lwea(type_idx=struct.unpack_from("<H", p, 0)[0],
                template=_cstr(p[2:6], "lwea template"), room=_ascii_str(p[6:10], "lwea room"),
                grid_x=struct.unpack_from("<H", p, 10)[0], grid_y=struct.unpack_from("<H", p, 12)[0],
                fields=struct.unpack_from("<7H", p, 14),
                flag28=struct.unpack_from("<H", p, 28)[0], flag30=struct.unpack_from("<H", p, 30)[0])


def parse_lpob(p: bytes) -> Lpob:
    if len(p) != 76:
        raise AssetsError(f"lpob payload must be 76 bytes, got {len(p)}")
    u = lambda off: struct.unpack_from("<H", p, off)[0]  # noqa: E731
    return Lpob(type_idx=u(0), template=_cstr(p[2:6], "lpob template"), flag6=u(6),
                x=u(8), y=u(10), flags12=u(12), f14=u(14), f16=u(16), f20=u(20),
                f22=u(22), f26=u(26), f28=u(28), f30=u(30), rest=p[32:])


def parse_alie(p: bytes) -> Alie:
    if len(p) != 26:
        raise AssetsError(f"alie payload must be 26 bytes, got {len(p)}")
    return Alie(f0=struct.unpack_from("<H", p, 0)[0],
                stats=struct.unpack_from("<8H", p, 2),
                f18=struct.unpack_from("<H", p, 18)[0], f20=struct.unpack_from("<H", p, 20)[0],
                flags=(p[22], p[23]), f24=struct.unpack_from("<H", p, 24)[0])


_REF_RE = re.compile(rb"(?:EX|RM|CO|AL|WE|SC|PO|CB)[0-9][0-9]")


def parse_goal(p: bytes) -> Goal:
    if len(p) != 1330:
        raise AssetsError(f"goal payload must be 1330 bytes, got {len(p)}")
    room_raw = p[116:120]
    room_ref = room_raw.decode("ascii") if all(32 <= b < 127 for b in room_raw) else ""
    refs = [(370 + m.start(), m.group().decode("ascii")) for m in _REF_RE.finditer(p[370:])]
    block_a = []
    for i in range(10):
        off = 110 + i * 26
        block_a.append(GoalBlockA(
            rid=struct.unpack_from("<H", p, off)[0], f2=struct.unpack_from("<H", p, off + 2)[0],
            f4a=struct.unpack_from("<h", p, off + 4)[0], f4b=struct.unpack_from("<h", p, off + 6)[0],
            tail=struct.unpack_from("<5I", p, off + 6)))
    block_b = []
    for i in range(40):
        off = 370 + i * 24
        rid = struct.unpack_from("<H", p, off)[0]
        if rid == 0:
            continue  # engine skips zero-id records and keeps scanning (0x4071a3 je -> advance)
        block_b.append(GoalBlockB(rid=rid, f2=struct.unpack_from("<H", p, off + 2)[0],
                                  payload=p[off + 4:off + 24]))
    # Text occupies payload+2..+101 (ctor copies edi+2 with length limit
    # 0x63 at 0x407067 to obj+0x10); bytes +102..+109 are the link pairs.
    link_a = struct.unpack_from("<HH", p, 102)
    link_b = struct.unpack_from("<HH", p, 106)
    return Goal(gtype=struct.unpack_from("<H", p, 0)[0], text=_cstr(p[2:102], "goal text"),
                field110=p[110], room_ref=room_ref, refs=refs, rest=p[110:],
                block_a=block_a, block_b=block_b, link_a=link_a, link_b=link_b)


# --- Goal condition/action dispatch tables (static arrays in Ei.exe) ---
# Goal ctor (0x40702c) resolves each block-A rid through the table at
# VA 0x45e318 (stride 8: {rid u32, fn_va u32}, zero-rid terminated) and
# each block-B rid through the table at VA 0x45e438 (stride 12:
# {rid u32, fn_va u32, kind u32 in {1,2}}, zero-rid terminated).
# The resolved fn_va is stored at runtime node+0; block-B kind goes to
# node+0x1e and selects the executor branch in 0x407764 (1: fire when
# delay word*1000==0 else arm timer; 2: gated on global DAT_00461434).
GOAL_TABLE_A_VA = 0x45E318
GOAL_TABLE_B_VA = 0x45E438
GOAL_OPS = {0: "==", 1: "!=", 2: ">", 3: "<"}  # jump table 0x4075dc; r2: sete/setne/setg/setl at 0x407617..0x407636 (signed)


@dataclass
class GoalFnA:
    rid: int
    fn_va: int                     # condition function VA (called with edx=&node.params, result compared vs node.operand)


@dataclass
class GoalFnB:
    rid: int
    fn_va: int                     # action function VA (called via 0x4077c4 as fn(arg) after clearing node state)
    kind: int                      # 1 or 2 (executor branch selector, stored at node+0x1e)


def _exe_va_to_offset(va: int, exe_len: int) -> int:
    """Ei.exe section mapping (TRIAGE §1): .text VA 0x401000 -> file 0x400;
    DGROUP VA 0x45c000 -> file 0x5aa00. Bounds-checked."""
    if 0x401000 <= va < 0x45C000:
        off = 0x400 + (va - 0x401000)
    elif 0x45C000 <= va < 0x470000:
        off = 0x5AA00 + (va - 0x45C000)
    else:
        raise AssetsError(f"VA {va:#x} outside Ei.exe mapped sections")
    if off >= exe_len:
        raise AssetsError(f"VA {va:#x} maps past end of Ei.exe ({exe_len} bytes)")
    return off


def parse_goal_tables(exe: bytes) -> tuple[dict[int, GoalFnA], dict[int, GoalFnB]]:
    """Parse the static goal dispatch tables from Ei.exe bytes.

    Raises AssetsError on malformed tables (unterminated, duplicate rid,
    fn_va outside .text, block-B kind not in {1,2})."""
    def _read_table(va: int, stride: int, nfields: int):
        rows = []
        off = _exe_va_to_offset(va, len(exe))
        for _ in range(512):
            if off + stride > len(exe):
                raise AssetsError(f"goal table at {va:#x} runs past Ei.exe end")
            vals = struct.unpack_from("<" + "I" * nfields, exe, off)
            off += stride
            if vals[0] == 0:
                if not rows:
                    raise AssetsError(f"goal table at {va:#x} is empty (not an Ei.exe image?)")
                return rows
            rows.append(vals)
        raise AssetsError(f"goal table at {va:#x} not zero-terminated within 512 entries")

    table_a: dict[int, GoalFnA] = {}
    for rid, fn_va in _read_table(GOAL_TABLE_A_VA, 8, 2):
        if rid in table_a:
            raise AssetsError(f"goal table A duplicate rid {rid}")
        if not 0x401000 <= fn_va < 0x45C000:
            raise AssetsError(f"goal table A rid {rid} fn_va {fn_va:#x} outside .text")
        table_a[rid] = GoalFnA(rid=rid, fn_va=fn_va)
    table_b: dict[int, GoalFnB] = {}
    for rid, fn_va, kind in _read_table(GOAL_TABLE_B_VA, 12, 3):
        if rid in table_b:
            raise AssetsError(f"goal table B duplicate rid {rid}")
        if not 0x401000 <= fn_va < 0x45C000:
            raise AssetsError(f"goal table B rid {rid} fn_va {fn_va:#x} outside .text")
        if kind not in (1, 2):
            raise AssetsError(f"goal table B rid {rid} kind {kind} not in (1, 2)")
        table_b[rid] = GoalFnB(rid=rid, fn_va=fn_va, kind=kind)
    return table_a, table_b


def goal_op_passes(op: int, value: int, operand: int) -> bool:
    """One block-A comparison (evaluator 0x4075ec, signed): op 0: value==operand,
    1: value!=operand, 2: value>operand, 3: value<operand.
    op>3 never occurs in shipped goals and the engine's default branch
    (ja to a cx test at 0x40763b) is UNVERIFIED, so this raises."""
    if op not in GOAL_OPS:
        raise AssetsError(f"goal block-A op {op} outside 0..3 (engine default UNVERIFIED)")
    if op == 0:
        return value == operand
    if op == 1:
        return value != operand
    if op == 2:
        return value > operand
    return value < operand


def evaluate_block_a(goal: Goal, values) -> bool:
    """AND of all block-A conditions, mirroring evaluator 0x4075ec:
    zero-rid records never became runtime nodes (ctor skip at 0x4070ce)
    and an empty condition list passes (0x407647 sets result 1).
    `values` maps rid -> int result of that rid's condition function;
    a missing rid raises KeyError (caller must supply every used rid)."""
    for rec in goal.block_a:
        if rec.rid == 0:
            continue
        if not goal_op_passes(rec.op, values[rec.rid], rec.operand):
            return False
    return True


@dataclass
class Mapd:
    width: int
    height: int
    grid_w: int
    grid_h: int
    title: str
    subtitle: str


@dataclass
class Room:
    room_id: str
    name: str
    points: list[tuple[int, int]]   # absolute pixel polygon (first point + signed relatives)


@dataclass
class Door:
    fields: tuple[int, ...]        # 8 u16s: [0]=type/state, [1]/[3]=lookup
                                   # keys, [2]/[4]=raw node words, [5]=x,
                                   # [6]=y, [7]=lookup id (== BLK0 entry id)
    x: int
    y: int


@dataclass
class Exit:
    name: str
    room_a: str
    grid_a: tuple[int, int]
    room_b: str
    grid_b: tuple[int, int]
    rest: bytes


@dataclass
class ElevStop:
    room: str
    code: int
    stop_id: int
    x: int
    y: int


@dataclass
class Elev:
    f0: int
    elev_id: int
    f4: int
    stops: list[ElevStop]          # exactly 2 shipped stops per elevator


@dataclass
class Roof:
    sprite_ids: tuple[int, ...]    # 6 u16s: fields[i] == fields[0] + 100*i on all shipped roofs
    x: int
    y: int


def parse_mapd(p: bytes) -> Mapd:
    if len(p) != 296:
        raise AssetsError(f"mapd payload must be 296 bytes, got {len(p)}")
    w, h, gw, gh = struct.unpack_from("<HHHH", p, 0)
    return Mapd(w, h, gw, gh, _cstr(p[8:40], "mapd title"), _cstr(p[40:72], "mapd subtitle"))


def parse_room(p: bytes) -> Room:
    if len(p) != 812:
        raise AssetsError(f"room payload must be 812 bytes, got {len(p)}")
    room_id = _ascii_str(p[0:4], "room id")
    name = _cstr(p[4:36], "room name")
    count = struct.unpack_from("<H", p, 36)[0]
    if count < 1 or 42 + 4 * (count - 1) > len(p):
        raise AssetsError(f"room {room_id}: vertex count {count} does not fit 812-byte payload")
    cx, cy = struct.unpack_from("<HH", p, 38)
    points = [(cx, cy)] + [(cx + dx, cy + dy)
                            for dx, dy in (struct.unpack_from("<hh", p, 42 + i * 4) for i in range(count - 1))]
    return Room(room_id=room_id, name=name, points=points)


def parse_door(p: bytes) -> Door:
    if len(p) != 16:
        raise AssetsError(f"door payload must be 16 bytes, got {len(p)}")
    f = struct.unpack_from("<8H", p, 0)
    return Door(fields=f, x=f[5], y=f[6])


def door_node_name(entry_id: int) -> bytes:
    """Door node 4-char name built by FUN_411a00 @0x411ab4-0x411aef:
    dword = 0x5244 ('DR' little-endian) | ((id//10 + 0x30) << 16) |
    ((id%10 + 0x30) << 24), idiv-10 signed semantics (entry ids are
    u16 >= 0 in shipped data). Bytes are the LE dword."""
    dword = (0x5244 | (((entry_id // 10) + 0x30) << 16) |
             (((entry_id % 10) + 0x30) << 24)) & 0xFFFFFFFF
    return dword.to_bytes(4, "little")


def door_lookup_keys(door: Door) -> tuple[int, int]:
    """Fields[1]/fields[3]: FUN_445244 lookup keys whose RESULTS are
    stored at node+4/node+0xa by the builder (@0x411b22/@0x411b95)."""
    return (door.fields[1], door.fields[3])


def door_raw_words(door: Door) -> tuple[int, int]:
    """Fields[2]/fields[4]: raw words stored at node+8/node+0xe by
    the builder (@0x411af2/@0x411b04)."""
    return (door.fields[2], door.fields[4])


def door_main_point(door: Door) -> tuple[int, int]:
    """Main anchor point set via FUN_40f7e4 @0x411b62-0x411b70:
    (x+6, y+8)."""
    return (door.x + 6, door.y + 8)


def door_spawn_point(door: Door):
    """Conditional sprite spawn @0x411bf9-0x411c52 on fields[0]:
    type 1 -> (0x17, x-0x19, y+6); type 2 -> (0x18, x+0x1b, y+7);
    type 3 or anything else -> None (no spawn call)."""
    t = door.fields[0]
    if t == 1:
        return (0x17, door.x - 0x19, door.y + 6)
    if t == 2:
        return (0x18, door.x + 0x1B, door.y + 7)
    return None


def parse_exit(p: bytes) -> Exit:
    if len(p) != 92:
        raise AssetsError(f"exit payload must be 92 bytes, got {len(p)}")
    return Exit(name=_ascii_str(p[0:4], "exit name"), room_a=_ascii_str(p[4:8], "exit room_a"),
                grid_a=struct.unpack_from("<HH", p, 8), room_b=_ascii_str(p[12:16], "exit room_b"),
                grid_b=struct.unpack_from("<HH", p, 16), rest=p[20:])


def parse_elev(p: bytes) -> Elev:
    if len(p) != 126:
        raise AssetsError(f"elev payload must be 126 bytes, got {len(p)}")
    f0, elev_id, f4 = struct.unpack_from("<HHH", p, 0)
    stops = []
    for i in range(2):
        off = 6 + i * 12
        room = _ascii_str(p[off:off + 4], "elev stop room")
        code, sid, x, y = struct.unpack_from("<HHHH", p, off + 4)
        stops.append(ElevStop(room=room, code=code, stop_id=sid, x=x, y=y))
    return Elev(f0=f0, elev_id=elev_id, f4=f4, stops=stops)


def parse_roof(p: bytes) -> Roof:
    if len(p) != 16:
        raise AssetsError(f"roof payload must be 16 bytes, got {len(p)}")
    ids = struct.unpack_from("<6H", p, 0)
    x, y = struct.unpack_from("<HH", p, 12)
    return Roof(sprite_ids=ids, x=x, y=y)


def roof_sprite_id(roof: Roof, segment: int = 0):
    """Sprite id for a roof segment (slice 190): the primary
    binary path (FUN_411068 @0x4110d0-0x4110e9) loads
    sprite_ids[0] via FUN_440db8 — segment 0 is the default
    roof sprite. A second path (FUN_411170) loads two cbmps
    selected by a unit state word (obj+0x9a indexing into the
    id words); that selection arithmetic is UNVERIFIED here,
    so segments beyond 0 are caller-chosen seams.
    segment<0 -> ValueError; segment past the id list -> None."""
    if segment < 0:
        raise ValueError("segment must be non-negative")
    if segment >= len(roof.sprite_ids):
        return None
    return roof.sprite_ids[segment]


def roof_state_sprite_ids(roof: Roof, state: int) -> tuple:
    """Path-2 sprite pair (slice 191, FUN_411170): the unit
    state dword at obj+0x9a indexes the roof id words —
    first load is words[state+1] (@0x4111f7: bx =
    word[payload + 2*state + 2]), second load is words[5]
    (@0x4111fd: cx = word[payload+10]) — both via FUN_440db8.
    Returns ((ids[state+1] or None), (ids[5] or None)) with
    per-slot bounds (None when out of range). state<0 ->
    ValueError (binary state is a u32 dword). Which path the
    renderer takes per unit (+0xa6/+0xa8 gates) is UNVERIFIED."""
    if state < 0:
        raise ValueError("state must be non-negative")
    first = (roof.sprite_ids[state + 1]
             if state + 1 < len(roof.sprite_ids) else None)
    second = (roof.sprite_ids[5] if len(roof.sprite_ids) > 5 else None)
    return (first, second)


def roof_primary_fields(success: bool) -> dict:
    """Unit-field writes of the primary roof load FUN_411068
    (slice 192): find fail (@0x4110bc) and cbmp-load fail
    (@0x4110f6) return 0 writing nothing; on success the tail
    clears word+0xac (@0x411109) and sets word+0xa6=1
    (@0x41115c), returning 1."""
    return {"a6": 1, "ac": 0} if success else {}


def roof_init_fields(primary_ok: bool) -> dict:
    """Unit-field writes of the init caller @0x40fb21-0x40fb3d
    (slice 192): it calls FUN_411068; on nonzero return sets
    word+0xa8=1 (@0x40fb2b) — the FUN_411170 path-2 gate — on
    zero sets word+0xaa=1 (@0x40fb36)."""
    return {"a8": 1} if primary_ok else {"aa": 1}


def roof_secondary_fields(a8_nonzero: bool, success: bool) -> dict:
    """Unit-field writes of the secondary roof load FUN_411170
    (slice 192): a8==0 gate (@0x41117b) returns 1 early writing
    nothing; find/load failures return writing nothing; only
    full success sets word+0xa6=0 (@0x41128e)."""
    if not a8_nonzero:
        return {}
    return {"a6": 0} if success else {}


def roof_path2_invoked(a6: int, aa: int, state_9a: int, site: str) -> bool:
    """Whether a call site invokes FUN_411170 (slice 192), by
    site: "state_set" @0x41161d-0x411631 (a6 read before the
    +0x9a store; calls iff a6==0); "cond" @0x410cad/@0x410cf7
    (calls iff a6!=0); "branch_b" @0x43d55b-0x43d588 (iff
    state!=0 and aa!=0 and a6==0, then primary+secondary in
    that order). The cross-object branch A @0x43d537 (condition
    on one unit, loads on another) is UNVERIFIED pairing and
    not modelled. Unknown site -> ValueError."""
    if site == "state_set":
        return a6 == 0
    if site == "cond":
        return a6 != 0
    if site == "branch_b":
        return state_9a != 0 and aa != 0 and a6 == 0
    raise ValueError(f"unknown roof path-2 site: {site!r}")


def grid_to_pixel(gx: int, gy: int) -> tuple[int, int]:
    """Entity grid coords -> map pixels. Proved: puts 1123/1123 tested
    spawns of uniquely-matched scenarios inside their room polygons."""
    return gx * 16, gy * 8


def point_in_polygon(pt: tuple[int, int], poly: list[tuple[int, int]]) -> bool:
    x, y = pt
    inside = False
    for i in range(len(poly)):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % len(poly)]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


SND8_RATE = 22050   # proved from Ei.exe: WAVEFORMATEX built at 0x45064b for snd8 buffers


def parse_snd8(p: bytes) -> bytes:
    """snd8 payload is raw 8-bit unsigned PCM samples at 22050 Hz mono
    (format built in Ei.exe at 0x45064b: tag=1, ch=1, rate=22050, bits=8)."""
    if not p:
        raise AssetsError("snd8 payload is empty")
    return p


def write_wav(path: Path, samples: bytes, rate: int = SND8_RATE) -> None:
    data_chunk = samples + (b"\x00" if len(samples) % 2 else b"")
    header = (b"RIFF" + struct.pack("<I", 36 + len(data_chunk)) + b"WAVE"
              + b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate, 1, 8)
              + b"data" + struct.pack("<I", len(samples)))
    Path(path).write_bytes(header + data_chunk)


@dataclass
class Glyph:
    char: str
    advance_override: int          # high byte of char field: if nonzero, fixed pen advance (draw code 0x449704)
    width: int
    height: int
    x_offset: int                  # glyph x within sheet cbmp (sheet is one row of glyphs)
    y_offset: int


@dataclass
class Font:
    sheet_id: int                  # u16@0: cbmp glyph-sheet id (loader passes it to cbmp loader)
    tracking: int                  # u16@2: added to glyph width for advance (draw code at 0x449704)
    glyphs: list[Glyph]


def parse_font(p: bytes) -> Font:
    """Header 4 bytes, then 10-byte records from +4:
    [char+style u16][xoff u16][yoff u16][width u16][height u16].
    Records run until a record with char byte 0; rest is zero padding."""
    if len(p) < 14 or (len(p) - 4) % 10 != 0:
        raise AssetsError(f"font payload size {len(p)} is not 4 + 10*k")
    sheet_id, tracking = struct.unpack_from("<HH", p, 0)
    glyphs: list[Glyph] = []
    off = 4
    terminated = False
    while off + 10 <= len(p):
        packed, xoff, yoff, w, h = struct.unpack_from("<5H", p, off)
        if packed & 0xFF == 0:
            off += 10  # skip terminator record (residual fields may be nonzero)
            terminated = True
            break
        glyphs.append(Glyph(char=chr(packed & 0xFF), advance_override=packed >> 8,
                             width=w, height=h, x_offset=xoff, y_offset=yoff))
        off += 10
    if not terminated:
        raise AssetsError("font glyph table has no terminator record")
    if any(p[off:]):
        raise AssetsError("font payload has nonzero bytes after glyph table terminator record")
    return Font(sheet_id=sheet_id, tracking=tracking, glyphs=glyphs)


def render_text(font: Font, sheet: Cbmp, palette: bytes, text: str) -> tuple[int, int, list[bytes]]:
    """Render text with glyphs cropped from the sheet (row 0, x_offset).
    Index 0 is transparent. Returns (width, height, RGBA rows)."""
    if sheet.pixels is None:
        raise AssetsError("font sheet pixels not decoded")
    by_char = {g.char: g for g in font.glyphs}
    height = max((g.height for g in font.glyphs), default=0)
    items = []
    for ch in text:
        g = by_char.get(ch)
        if g is None:
            raise AssetsError(f"font has no glyph for {ch!r}")
        items.append(g)
    # Engine advance (draw code 0x449704): if glyph advance_override (char-field
    # high byte) is nonzero it IS the pen advance (tabular fonts, e.g. font15001
    # all glyphs advance 9; font15002 digits advance 6); otherwise the engine
    # computes width + tracking.
    def advance(g: Glyph) -> int:
        return g.advance_override if g.advance_override else g.width + font.tracking

    width = sum(advance(g) for g in items[:-1]) + (items[-1].width if items else 0)
    rows: list[bytearray] = [bytearray(width * 4) for _ in range(height)]
    x = 0
    for g in items:
        for row in range(g.height):
            src = sheet.pixels[(g.y_offset + row) * sheet.width + g.x_offset:
                               (g.y_offset + row) * sheet.width + g.x_offset + g.width]
            for col, ix in enumerate(src):
                if ix == 0:
                    continue
                o = (x + col) * 4
                rows[row][o:o + 3] = palette[ix * 3:ix * 3 + 3]
                rows[row][o + 3] = 255
        x += advance(g)
    return width, height, [bytes(r) for r in rows]


@dataclass
class Sggm:
    tick_ms: int
    title: str
    comms: list[str]


@dataclass
class Sgpl:
    name: str
    tag: str
    tag2: str
    weapon_ref: int
    grid_x: int
    grid_y: int
    sprite_a: int
    sprite_b: int
    f76: int
    role: int
    f80: int
    health: int
    f84: int
    job: str
    rest: bytes                    # payload[124:] verbatim


@dataclass
class Sgwp:
    wid: str
    room: str
    grid_x: int
    grid_y: int
    type_idx: int
    template: str
    holder: str
    fields: tuple[int, ...]        # u16s at +18,+20,+26,+28,+30,+32,+34 (non-contiguous kept in order)
    rest: bytes


@dataclass
class Sgpo:
    oid: str
    f4: int
    x: int
    y: int
    rest: bytes


@dataclass
class Sgex:
    name: str
    fields: tuple[int, int, int]


@dataclass
class Sgrm:
    room: str
    fields: tuple[int, ...]        # u16s at +4..+16


@dataclass
class Sggl:
    gid: int
    state: int                     # u16@2 (nonzero in 221/540 shipped)
    rest: bytes


@dataclass
class SgmdSlot:
    name: str                      # char[4] behaviour name (grow/spin/nest/atck/...; all-NUL when empty)
    timer: int                     # i32@+4 per-behaviour timer/cooldown (null-named slots always 80, empty slots 0 shipped)
    target: str                    # char[4]@+8 primary target ref ("" when empty)
    ref2: str                      # char[4]@+12 secondary ref when printable, else "" (raw in rest)
    f16: int                       # u32@+16
    ref3: str                      # char[4]@+20 tertiary ref; 0xFF.. marker decodes to ""
    byte26: int                    # u8@+26
    rest: bytes                    # slot[12:] verbatim

    @property
    def behaviour_size(self) -> int | None:
        """Runtime payload size for this slot's behaviour (MIND_BEHAVIOURS),
        or None for empty/unknown names."""
        b = mind_behaviour(self.name)
        return b[0] if b else None


@dataclass
class Sgmd:
    alien_id: str
    f4: int
    slots: list[SgmdSlot]


def parse_sggm(p: bytes) -> Sggm:
    if len(p) != 5836:
        raise AssetsError(f"sggm payload must be 5836 bytes, got {len(p)}")
    tick = struct.unpack_from("<I", p, 0)[0]
    title = _cstr(p[206:286], "sggm title")
    comms = []
    for m in re.finditer(rb"\[\d\d:\d\d\][^\x00]{0,90}", p):
        comms.append(m.group().decode("ascii", errors="replace").rstrip())
    return Sggm(tick_ms=tick, title=title, comms=comms)


def parse_sgpl(p: bytes) -> Sgpl:
    if len(p) != 254:
        raise AssetsError(f"sgpl payload must be 254 bytes, got {len(p)}")
    u = lambda off: struct.unpack_from("<H", p, off)[0]  # noqa: E731
    return Sgpl(name=_cstr(p[0:32], "sgpl name"), tag=_ascii_str(p[32:36], "sgpl tag"),
                tag2=_ascii_str(p[36:40], "sgpl tag2"),
                weapon_ref=struct.unpack_from("<i", p, 44)[0],
                grid_x=u(64), grid_y=u(66), sprite_a=u(68), sprite_b=u(70),
                f76=u(76), role=u(78), f80=struct.unpack_from("<h", p, 80)[0],
                health=u(82), f84=u(84), job=_cstr(p[92:124], "sgpl job"), rest=p[124:])


def parse_sgwp(p: bytes) -> Sgwp:
    if len(p) != 62:
        raise AssetsError(f"sgwp payload must be 62 bytes, got {len(p)}")
    u = lambda off: struct.unpack_from("<H", p, off)[0]  # noqa: E731
    return Sgwp(wid=_ascii_str(p[0:4], "sgwp id"), room=_ascii_str(p[4:8], "sgwp room"),
                grid_x=u(8), grid_y=u(10), type_idx=u(12), template=_ascii_str(p[14:18], "sgwp template"),
                holder=_cstr(p[22:26], "sgwp holder"),
                fields=(u(18), u(20), u(26), u(28), u(30), u(32), u(34)), rest=p[36:])


def parse_sgpo(p: bytes) -> Sgpo:
    if len(p) != 442:
        raise AssetsError(f"sgpo payload must be 442 bytes, got {len(p)}")
    return Sgpo(oid=_ascii_str(p[0:4], "sgpo id"), f4=struct.unpack_from("<H", p, 4)[0],
                x=struct.unpack_from("<H", p, 426)[0], y=struct.unpack_from("<H", p, 428)[0],
                rest=p[6:426])


def parse_sgex(p: bytes) -> Sgex:
    if len(p) != 10:
        raise AssetsError(f"sgex payload must be 10 bytes, got {len(p)}")
    return Sgex(name=_ascii_str(p[0:4], "sgex name"), fields=struct.unpack_from("<3H", p, 4))


def parse_sgrm(p: bytes) -> Sgrm:
    if len(p) != 18:
        raise AssetsError(f"sgrm payload must be 18 bytes, got {len(p)}")
    return Sgrm(room=_ascii_str(p[0:4], "sgrm room"), fields=struct.unpack_from("<7H", p, 4))


def parse_sggl(p: bytes) -> Sggl:
    if len(p) != 332:
        raise AssetsError(f"sggl payload must be 332 bytes, got {len(p)}")
    return Sggl(gid=struct.unpack_from("<H", p, 0)[0],
                state=struct.unpack_from("<H", p, 2)[0], rest=p[4:])


def parse_sgmd(p: bytes) -> Sgmd:
    if len(p) != 606:
        raise AssetsError(f"sgmd payload must be 606 bytes, got {len(p)}")
    def _ref(raw: bytes) -> str:
        if raw == b"\xff\xff\xff\xff" or not any(raw):
            return ""
        return raw.decode("ascii") if all(32 <= b < 127 for b in raw) else ""

    slots = []
    for i in range(20):
        s = p[6 + i * 30:6 + (i + 1) * 30]
        slots.append(SgmdSlot(name=_ascii_str(s[0:4], f"sgmd slot {i} name"),
                              timer=struct.unpack_from("<i", s, 4)[0],
                              target=_cstr(s[8:12], f"sgmd slot {i} target"),
                              ref2=_ref(s[12:16]),
                              f16=struct.unpack_from("<I", s, 16)[0],
                              ref3=_ref(s[20:24]), byte26=s[26], rest=s[12:]))
    return Sgmd(alien_id=_ascii_str(p[0:4], "sgmd alien id"),
                f4=struct.unpack_from("<H", p, 4)[0], slots=slots)


@dataclass
class Sprt:
    f0: int
    f2: int
    f4: int
    sseq_id: int
    f8: int


@dataclass
class Sseq:
    sheet_id: int                  # u16@0: cbmp sheet id (loader reads it as cbmp id at 0x446aeb)
    f2: int
    delay: int
    f6: int
    f8: int
    width: int                     # u16@10 (loader: payload+10 -> sprite+4)
    height: int                    # u16@12 (loader: payload+12 -> sprite+6)
    anchor_x: int                  # i16@14 (INFERRED hotspot; loader sets frame ptr = payload+22)
    anchor_y: int                  # i16@16 (INFERRED)
    f18: int
    f20: int
    program: bytes                 # frame-index/opcode bytes @22 until 0xFF terminator
    events: list[tuple]            # decode_program(program)


@dataclass
class Weft:
    gtype: int
    name: str


@dataclass
class Mind:
    slots: list[str]               # 6-byte behaviour names from +2, trailing empties trimmed


@dataclass
class View:
    name: str
    rest: bytes


@dataclass
class PobjTemplate:
    name: str
    f32: int
    f34: int
    desc: str


@dataclass
class Wtyp:
    name: str
    fields: tuple[int, ...]        # 18 u16s at +32


@dataclass
class Patr:
    f0: int
    name: str
    fields: tuple[int, ...]        # 27 u16s at +34


def parse_sprt(p: bytes) -> Sprt:
    if len(p) != 10:
        raise AssetsError(f"sprt payload must be 10 bytes, got {len(p)}")
    f0, f2, f4, sseq_id, f8 = struct.unpack_from("<5H", p, 0)
    return Sprt(f0=f0, f2=f2, f4=f4, sseq_id=sseq_id, f8=f8)


@dataclass
class Pobj:
    sprt_id: int                 # u16 @+0x8c: sprt template id (FUN_423344
                                 # lookup key @0x423432 mov 0x8c(%eax),%dx)
    words: tuple[int, ...]       # all 86 u16s (172B payload)


def parse_pobj(p: bytes) -> Pobj:
    """pobj template (172B): spawn constructor FUN_423344 copies
    0xac bytes wholesale; word @+0x8c is the sprt lookup key."""
    if len(p) != 172:
        raise AssetsError(f"pobj payload must be 172 bytes, got {len(p)}")
    words = struct.unpack_from("<86H", p, 0)
    return Pobj(sprt_id=words[70], words=words)


def parse_sseq(p: bytes) -> Sseq:
    if len(p) < 24 or (len(p) - 14) % 10 != 0:
        raise AssetsError(f"sseq payload size {len(p)} is not 24 + 10*k")
    sheet_id, f2, delay, f6, f8, w, h, ax, ay, f18, f20 = struct.unpack_from("<11H", p, 0)
    fd = p[22:]
    end = fd.find(b"\xff")
    if end < 0:
        raise AssetsError("sseq frame program has no 0xFF terminator")
    if any(fd[end + 1:]):
        raise AssetsError("sseq bytes after 0xFF terminator are nonzero (padding must be zero)")
    return Sseq(sheet_id=sheet_id, f2=f2, delay=delay, f6=f6, f8=f8, width=w, height=h,
                anchor_x=ax - 65536 if ax > 32767 else ax,
                anchor_y=ay - 65536 if ay > 32767 else ay,
                f18=f18, f20=f20, program=fd[:end], events=decode_program(fd[:end]))


OPCODE_NAMES = {0xF5: "apply_variant", 0xF6: "set_variant", 0xF7: "set_variant_indirect",
                0xF8: "jump_mark", 0xF9: "mark", 0xFA: "seek", 0xFB: "restart",
                0xFC: "delay_sound", 0xFD: "delay_s", 0xFE: "delay_ms", 0xFF: "end"}
_OPS_WITH_OPERAND = {0xF6, 0xF7, 0xFA, 0xFC, 0xFD, 0xFE}


def decode_program(program: bytes) -> list[tuple]:
    """Decode an sseq frame program (interpreter at Ei.exe 0x446300).

    Bytes < 0xF5 are sheet-frame indices to display. Opcodes:
      F5 apply_variant            F6 set_variant <id>        F7 set_variant_indirect <index>
      F8 jump_mark                F9 mark                    FA seek <program-offset>
      FB restart                  FC delay_sound <n>         FD delay_s <seconds>
      FE delay_ms <ms>            FF end (terminator, not stored in program)
    FC timer value is (call-result mod operand) * 1000 per disassembly at
    0x44654e; the called function's identity/semantics remain UNVERIFIED.
    """
    events: list[tuple] = []
    i = 0
    while i < len(program):
        b = program[i]
        if b < 0xF5:
            events.append(("frame", b))
            i += 1
        elif b in _OPS_WITH_OPERAND:
            if i + 1 >= len(program):
                raise AssetsError(f"sseq program opcode {OPCODE_NAMES[b]} at {i} missing operand")
            events.append((OPCODE_NAMES[b], program[i + 1]))
            i += 2
        else:
            events.append((OPCODE_NAMES[b],))
            i += 1
    # validate seek targets point inside program (terminator position allowed)
    for ev in events:
        if ev[0] == "seek" and ev[1] > len(program):
            raise AssetsError(f"sseq seek target {ev[1]} beyond program length {len(program)}")
    return events


def sseq_display_frames(events: list[tuple]) -> list[int]:
    """Ordered sheet-frame indices an sseq program displays
    (slice 194): ("frame", n) events in order until ("end",)
    (inclusive stop — bytes after the terminator are never
    reached by the interpreter @0x446300). Variant/delay/jump
    ops produce no display frame themselves and are skipped;
    seek/restart loop semantics are NOT modelled here."""
    frames: list[int] = []
    for ev in events:
        if ev[0] == "end":
            break
        if ev[0] == "frame":
            frames.append(ev[1])
    return frames


def sheet_frame_count(sheet_h: int, frame_h: int) -> int:
    if frame_h <= 0 or sheet_h % frame_h != 0:
        raise AssetsError(f"sheet height {sheet_h} is not a multiple of frame height {frame_h}")
    return sheet_h // frame_h


def parse_weft(p: bytes) -> Weft:
    if len(p) != 34:
        raise AssetsError(f"weft payload must be 34 bytes, got {len(p)}")
    return Weft(gtype=struct.unpack_from("<H", p, 0)[0], name=_cstr(p[2:34], "weft name"))


def parse_mind(p: bytes) -> Mind:
    if len(p) != 302:
        raise AssetsError(f"mind payload must be 302 bytes, got {len(p)}")
    slots = [_cstr(p[2 + i * 6:2 + (i + 1) * 6], f"mind slot {i}") for i in range(50)]
    while slots and not slots[-1]:
        slots.pop()
    return Mind(slots=slots)


# --- Alien behaviour dispatch (MIND.C, Ei.exe 0x437610 registrar cascade) ---
# Mind loader 0x437570 walks a mind template's 6-byte slots and calls
# dispatcher 0x437610 with the slot name fourcc in ebx; each leaf calls
# registrar 0x437ec4 which allocates a 28B behaviour node {name@0,
# params@4, fn_a@8, fn_b@16, payload@20, size@24} on the alien's list
# (obj+8), rejecting duplicate names. The last registrar argument is
# the behaviour payload size in bytes (allocated when nonzero).
# spin/nest register ONLY when FUN_00416d0c() == 11, i.e. word[obj+0xcc]
# == 11 (Queen kind, f46=11): behaviour is queen-gated.
# name -> (payload_size, queen_only)
MIND_BEHAVIOURS: dict[str, tuple[int, bool]] = {
    "grow": (8, False), "spin": (6, True), "nest": (8, True), "atck": (26, False),
    "wand": (12, False), "buld": (4, False), "heal": (12, False), "weap": (16, False),
    "lock": (12, False), "ambu": (32, False), "hunt": (28, False), "grab": (28, False),
    "suck": (12, False), "lure": (10, False), "expl": (28, False), "null": (0, False),
}


def mind_behaviour(name: str) -> tuple[int, bool] | None:
    """Dispatcher lookup by the slot name's first 4 chars (shipped slot
    names are exactly 4 chars). Empty (all-NUL) names return None."""
    if not name.strip("\x00"):
        return None
    return MIND_BEHAVIOURS.get(name[:4])


# --- grow behaviour (MIND.C; init 0x435020, fn_b 0x4350b4, fn_a 0x435248) ---
# Runtime behaviour node: +4 = timer (saved as sgmd slot timer by writer
# 0x43e3e8: slot[1] = node[1] verbatim); payload (8B): +0 = owner alien
# ptr, +4 = progress counter (saved for grab-like payloads per-behaviour;
# grow's own payload[4] progress is NOT in the sgmd slot beyond timer).
# Kinds are obj+0xcc f46 values: 5=Cocoon, 6=Grub, 7=Warrior, 8=Thinker,
# 9=Hunter. Stage counters at obj+0x76 (kind5) / obj+0x7a (kind6).
# FUN_43fa07() is the engine random source; the helpers take the signed
# remainder (rand % k via sar/idiv) as an explicit parameter.

def grow_initial_timer(field24: int, rand30: int) -> int:
    """Init (0x435020): timer = (80 - field24) + rand30, clamped to 79
    above (no lower clamp in engine)."""
    t = (80 - field24) + rand30
    return 79 if t >= 80 else t


def grow_progress_step(kind: int, stage_counter: int, progress: int, field24: int,
                       timer: int, rand10: int) -> tuple[str, int, int]:
    """fn_b (0x4350b4) poll step. Returns (event, new_progress, new_timer):
    - kind not in {5,6}: ("noop", progress, timer)
    - stage_counter <= 0: ("cooldown_roll", progress, rand10)  [0x435143]
    - progress < field24: ("progress", progress+1, timer)
    - progress >= field24 and timer != 0: ("timer_up", progress, timer+1) [0x435133, FUN_437fe4]
    - progress >= field24 and timer == 0: ("timer_reset_long", progress, 80-rand10) [0x435117]"""
    if kind not in (5, 6):
        return ("noop", progress, timer)
    if stage_counter <= 0:
        return ("cooldown_roll", progress, rand10)
    if progress < field24:
        return ("progress", progress + 1, timer)
    if timer != 0:
        return ("timer_up", progress, timer + 1)
    return ("timer_reset_long", progress, 80 - rand10)


def grow_actuation(kind: int, counter76: int, counter7a: int, scorer_result: int = 7):
    """fn_a (0x435248) morph step. Returns (next_kind|None, counter76, counter7a):
    - kind 5 (Cocoon): needs counter76 > 0; consumes 1 -> Grub (6).
    - kind 6 (Grub): consumes 1 from counter7a; if that reaches <=0 no morph;
      else scorer chooses 7/8/9 (FUN_435160, population-weighted over kinds
      7/8/9 via FUN_417934 counts) and a SECOND counter7a unit is consumed.
    - other kinds: unreachable via fn_b gate; returns (None, ...) unchanged."""
    if kind == 5:
        if counter76 <= 0:
            return (None, counter76, counter7a)
        return (6, counter76 - 1, counter7a)
    if kind == 6:
        c = counter7a - 1
        if c <= 0:
            return (None, counter76, c)
        return (scorer_result, counter76, c - 1)
    return (None, counter76, counter7a)


def grow_rearm_timer(rand10: int) -> int:
    """fn_a tail (0x4352d7): after morph, timer = rand % 10."""
    return rand10


def grow_score(count: int, divisor: int) -> int:
    """One scorer lane (0x435170-0x435199 pattern): 100*count/divisor with
    signed truncation toward zero (idiv); divisor==0 -> INT_MAX lane."""
    if divisor == 0:
        return 0x7FFFFFFF
    n = 100 * count
    q = abs(n) // abs(divisor)  # trunc toward zero, like idiv
    return q if (n < 0) == (divisor < 0) else -q


def mind_name_known(name: str) -> bool:
    """Name predicate (BST at Ei.exe 0x437c54): returns 1 iff the fourcc
    is one of the 16 dispatcher behaviour names, else 0. No queen-gating
    here (spin/nest count as known)."""
    return name[:4] in MIND_BEHAVIOURS


def mind_lookup(names, target: str) -> int | None:
    """Behaviour-node lookup (FUN_00437f7c): walk the head+8 list comparing
    node name dwords; returns index of first node whose name fourcc equals
    target's first 4 chars, or None."""
    t = target[:4]
    for i, n in enumerate(names):
        if n[:4] == t:
            return i
    return None


def behaviour_gate(kind: int, has_expl: bool, has_ambu: bool, rand100: int, field7e: int) -> bool:
    """FUN_00437bf0 probability gate: kind==10 (Robot) -> False; needs an
    'expl' or 'ambu' behaviour present (looked up in that order); then
    signed rand%100 < field7e (dword at cur+0x7e)."""
    if kind == 10:
        return False
    if not (has_expl or has_ambu):
        return False
    return rand100 < field7e


# --- spin behaviour (MIND.C; init 0x4352f4, fn_b 0x43531c, fn_a 0x4353d4) ---
# Queen-only (dispatcher leaf gates FUN_416d0c(owner)==11 unsigned word
# compare). Payload 6B: +0 owner, +4 word latch (init movw 0).
# fn_b registers 'hunt' on the owner once (word4 latch set BEFORE the
# FUN_416590 lookup + dispatcher call @0x437610 with ebx='hunt', then
# FUN_4163f4(owner, 0x40000)); those callees' internals are seams here.

def spin_init_timer(rand60: int) -> int:
    """Init @0x4352f4-0x435318: payload word+4 := 0 (movw), owner stored
    at payload+0, timer = rand % 60 (FUN_437fe8 set)."""
    return rand60


def spin_fn_b_step(check415380_ax: int, check416b98_ax: int, word4: int,
                   g38: int, cmp4175bc_ax: int, g04: int, g50: int, g08: int,
                   timer: int) -> tuple[int, int, bool]:
    """fn_b @0x43531c-0x4353d3. Returns (new_timer, new_word4, hunt_fired):
    - FUN_415380(owner)==0 -> (0, word4, False) early ret.
    - hunt gate: FUN_416b98(owner) < 100 (unsigned jae skip) and
      word[payload+4]==0 -> word4:=1, hunt registered (seam records).
    - tail: global g=[0x466f68]; g+0x38 < 1000 (signed jl) -> unchanged;
      FUN_4175bc(1,0) result >= g+4 (signed jge) -> unchanged;
      g+0x50 >= g+8 (signed jge) -> unchanged; else timer pinned up
      to 115 if below, then timer += 2."""
    if check415380_ax == 0:
        return (0, word4, False)
    hunt = (check416b98_ax & 0xFFFFFFFF) < 100 and word4 == 0
    new_word4 = 1 if hunt else word4
    if g38 < 1000:
        return (timer, new_word4, hunt)
    if cmp4175bc_ax >= g04:
        return (timer, new_word4, hunt)
    if g50 >= g08:
        return (timer, new_word4, hunt)
    new_timer = timer if timer >= 115 else 115
    return (new_timer + 2, new_word4, hunt)


def spin_fn_a_body(check40f2c0_ax: int, cmp4175bc_ax: int, g04: int,
                   g50: int, g08: int) -> tuple[list[int], bool, int | None, bool]:
    """fn_a @0x4353d4-0x435458. Returns (orders, timer_zeroed,
    new_g38_or_None, spin_reset_called):
    - FUN_40f2c0(owner+0x68) ax != 0 -> ([], False, None, False) ret
      (timer untouched).
    - Population gates FUN_4175bc(1,0) >= g+4 or g+0x50 >= g+8 (signed
      jge) -> ([], True, None, False) via the shared timer0 tail.
    - Else order 13 issued (FUN_40bcb4 stack args 0/0), FUN_414df4
      ('spin' reset seam), g+0x38 := -1000 then clamped: stored -1000
      is < 0 so it is immediately reset to 0 -> new_g38 == 0; tail
      timer := 0 either way."""
    if check40f2c0_ax != 0:
        return ([], False, None, False)
    if cmp4175bc_ax >= g04 or g50 >= g08:
        return ([], True, None, False)
    return ([13], True, 0, True)


# --- nest behaviour (MIND.C; init 0x43545c, fn_b 0x435484, fn_a 0x4354b4) ---
# Queen-only (same FUN_416d0c==11 leaf gate). Payload 8B: +0 owner,
# +4 dword (init movl 0; fn_a stores FUN_41672c(owner) result there).

def nest_init_timer(rand80: int) -> int:
    """Init @0x43545c-0x435481: dword[payload+4] := 0, owner stored,
    timer = rand % 80."""
    return rand80


def nest_fn_b_step(kind416d0c_ax: int, payload4: int, timer: int) -> int:
    """fn_b @0x435484-0x4354b2: FUN_416d0c(owner) != 11 -> timer := 0;
    queen with dword[payload+4] != 0 -> unchanged; queen with
    payload+4 == 0 -> timer += 1 (FUN_437fe4)."""
    if kind416d0c_ax != 11:
        return 0
    if payload4 != 0:
        return timer
    return timer + 1


def nest_fn_a_body(cmp4175bc_ax: int, g04: int, g50: int, g08: int,
                   check41672c_ax: int) -> tuple[list[int], int, bool]:
    """fn_a @0x4354b4-0x435533. Returns (orders, new_payload4,
    timer_zeroed): order 13 issued (FUN_40bcb4 stack args 0/0) iff
    FUN_4175bc(1,0) < g+4 and g+0x50 < g+8 (both signed jge skip);
    unconditionally FUN_414df4('nest') seam, payload+4 :=
    FUN_41672c(owner) result, FUN_41181c/FUN_417e28 seam calls, and
    timer := 0 tail (every path)."""
    orders = [13] if (cmp4175bc_ax < g04 and g50 < g08) else []
    return (orders, check41672c_ax, True)


# --- hunt behaviour (MIND.C; init 0x435534, fn_b 0x43555c, fn_a 0x43570c) ---
# Payload (28B): +0 owner ptr, +4 owner[+0x68] snapshot at init,
# +8 current target obj ptr, +12 last-target-pos aux, +16 candidate
# target obj ptr, +20 retry countdown, +24 wait counter.
# Save writer (0x43e3e8 hunt branch) dereferences payload ptrs into
# slot target (+8) / ref2 (+12) / f16 (+16) / ref3 (+20).

def hunt_countdown_step(kind: int, countdown: int) -> tuple[int, bool]:
    """fn_b retry countdown @0x4355ce-0x4355ee. Returns (new_countdown, cleared):
    Hunter (kind 9) skips the countdown block entirely (je 0x4355f1);
    countdown==0 -> reload 15 (no clear this pass);
    countdown>0 -> countdown-1, and reaching 0 clears target+aux
    (payload+8/+12 zeroed @0x4355eb)."""
    if kind == 9:
        return (countdown, False)
    if countdown == 0:
        return (15, False)
    new = countdown - 1
    return (new, new == 0)


def hunt_adopt_target(target: int, candidate: int) -> int:
    """fn_a head @0x435712: adopt candidate when target is null."""
    return candidate if target == 0 else target


def hunt_retarget(target: int, candidate: int, dist_target: int, dist_candidate: int) -> tuple[int, bool]:
    """fn_a @0x435739-0x435786: switch to candidate only when it is
    non-null, different from target, and strictly closer (signed <)."""
    if candidate != 0 and candidate != target and dist_candidate < dist_target:
        return (candidate, True)
    return (target, False)


def hunt_actuation(state416a58: int, busy40be18: int, retargeted: bool, changed: bool = False) -> list[int]:
    """fn_a tail @0x435786-0x4357f3 order-issue decision. Returns order
    codes passed to FUN_0040bcb4 in issue order:
    - FUN_00416a58(owner) != 0 first issues order 0x12 (18) with
      ebx=0, then sets ebx=1 (@0x4357ae-0x4357c3).
    - ebx at the @0x4357c8 test is the 41672c CHANGED flag (ebx=2 set
      on the @0x435796 refresh path when FUN_41672c(target) differs
      from payload+12), NOT the retarget flag: retarget lives in edi
      and is tested separately (@0x4357d9). Order 1 (to current
      target) is issued UNLESS ebx==0 (not changed and no 0x416a58
      pre-order) and FUN_0040be18(payload+4) != 0 and not retargeted.
    FUN_00414df4('hunt') behaviour reset runs unconditionally after."""
    orders: list[int] = []
    ebx_zero = not changed
    if state416a58 != 0:
        orders.append(0x12)
        ebx_zero = False
    if ebx_zero and busy40be18 != 0 and not retargeted:
        pass  # busy, unchanged, no retarget: skip order-1 (@0x4357d9 je 0x4357f3)
    else:
        orders.append(1)
    return orders


def hunt_search_release(prev_candidate: int, busy40be18_ax: int, check415248_candidate_ax: int) -> bool:
    """Candidate release @0x435bda-0x435bfd: previous *edx candidate is
    released via FUN_40bdf0(snapshot) and slot zeroed iff prev != 0 AND
    FUN_40be18(snapshot) != 0 AND FUN_415248(prev candidate) != 0
    (both checks must pass; any zero short-circuits to keep)."""
    return prev_candidate != 0 and busy40be18_ax != 0 and check415248_candidate_ax != 0


def hunt_search_outcome(kind: int, range_param: int, new_candidate: int,
                        prev_candidate: int, busy40be18_ax: int,
                        check415248_candidate_ax: int, dist44aefc: int) -> tuple[int, bool, int]:
    """Shared candidate search FUN_435bc0 (hunt range 0xdc, atck 0xd2).
    Returns (slot_after, released, return_range):
    - Release first per hunt_search_release (slot zeroed if released).
    - new_candidate (FUN_416cfc result) == 0 -> return_range 0, slot NOT
      stored (only the possible release-clear applies).
    - else slot := new_candidate (stored BEFORE the kind switch @0x435c10),
      return_range by kind (unsigned compares: jb @0x435c1b/@0x435c43):
      kind<5 or kind>6 -> range_param; kind==5 -> 0; kind==6 ->
      range_param if (dist44aefc & 0xffffffff) < 12 else 20. dist44aefc is
      FUN_44aefc(candidate+0xf6, owner+0xf6) distance for kind 6."""
    released = hunt_search_release(prev_candidate, busy40be18_ax, check415248_candidate_ax)
    slot = 0 if released else prev_candidate
    if new_candidate == 0:
        return (slot, released, 0)
    slot = new_candidate
    if kind < 5 or kind > 6:
        ret = range_param
    elif kind == 5:
        ret = 0
    else:  # kind == 6
        ret = range_param if (dist44aefc & 0xFFFFFFFF) < 12 else 20
    return (slot, released, ret)


# --- atck behaviour (MIND.C; init 0x435990, fn_b 0x4359bc, fn_a 0x435a48) ---
# Payload (26B): +0 owner, +4 owner[+0x68] snapshot, +8 candidate slot
# (search out-param), +12 secondary target (FUN_4104b8 result),
# +16 lastRange (init -1), +20 word counter, +22 wait dword.

def atck_effective_range(kind: int, dist: int, range_param: int) -> int:
    """Candidate-search return adjustment @0x435c17-0x435c4c:
    kind 5 (Cocoon) -> 0; kind 6 (Grub) -> range_param if dist < 12
    else 20; all other kinds -> range_param (hunt passes 0xdc=220,
    atck passes 0xd2=210)."""
    if kind == 5:
        return 0
    if kind == 6:
        return range_param if dist < 12 else 20
    return range_param


def atck_timer_add(wait: int, effective_range: int) -> tuple[int, int]:
    """fn_b tail @0x435a27-0x435a3d: node timer := wait + effective_range
    (FUN_437fe8), then wait decrements by 1 when wait > 0.
    Returns (new_timer, new_wait)."""
    new_wait = wait - 1 if wait > 0 else wait
    return (wait + effective_range, new_wait)


def atck_actuation_head(busy40f2c0_ax: int, wait: int, state416a58: int) -> tuple[list[int], int, int]:
    """fn_a head @0x435a4f-0x435a94. Returns (orders, new_wait, ebp_flag):
    - FUN_40f2c0(payload+4) != 0 -> immediate return ([], wait, 0).
    - wait == 0 -> armed to 10 (@0x435a68).
    - FUN_416a58(owner) != 0 -> order 0x12 issued, ebp=1."""
    if busy40f2c0_ax != 0:
        return ([], wait, 0)
    new_wait = 10 if wait == 0 else wait
    if state416a58 != 0:
        return ([0x12], new_wait, 1)
    return ([], new_wait, 0)


def atck_attack_gate(range_now: int, last_range: int, counter_word: int) -> str:
    """fn_a @0x435ade-0x435ae8: "attack" iff current range equals the
    latched lastRange AND word counter (payload+20) is zero; else "seek"."""
    if range_now != last_range:
        return "seek"
    return "attack" if counter_word == 0 else "seek"


def atck_attack_orders(dist: int) -> tuple[bool, int]:
    """Attack path @0x435af3-0x435b28: close-range pulse FUN_0041cef4
    fires iff dist < 9 (signed jge skip @0x435b03); order code issued
    to FUN_0040bcb4 is always 6. Returns (pulse, 6)."""
    return (dist < 9, 6)


def atck_seek_step(counter_word: int, candidate_found: bool, armed: bool = True) -> tuple[list[int], int]:
    """Seek path @0x435b2a-0x435b8d. Entry counter==0 attempts to arm
    counter=1 via iterator callback 0x435ba0 (FUN_4103b8 walk ->
    lookup 'atck' -> store word+20=1 @0x435bb7); arming succeeds only
    if the iterator invokes the callback AND the lookup hits
    (`armed` parameter; in-situ reachability of arm failure depends
    on FUN_4103b8 semantics, UNVERIFIED). Candidate (FUN_416cfc)
    found -> order 1 issued, counter keeps its post-arm value;
    not found -> counter cleared to 0 (@0x435b87). Counter domain
    is {0,1} by construction (init 0, callback 1, clear 0).
    Returns (orders, new_counter)."""
    if not candidate_found:
        return ([], 0)
    if counter_word != 0:
        return ([1], counter_word)
    return ([1], 1 if armed else 0)


# --- wand behaviour (MIND.C; init 0x435c58, fn_b 0x435c84, fn_a 0x435cd8) ---
# Payload (12B): +0 owner, +4 owner[+0x68] snapshot, +8 countdown.

def wand_fn_b_step(kind: int, timer: int, countdown: int) -> tuple[int, int]:
    """fn_b @0x435c84. Returns (new_timer, new_countdown):
    - kind 5 (Cocoon): timer pinned to 0 (437fe8), countdown untouched.
    - else: if timer < 120, timer += 8 (FUN_437fe4); then if countdown>0:
      countdown-=1, and reaching 0 sets timer=40 (0x28).
    Explains saved wand timers clustering on multiples of 8 up to 120
    (max 127 = 119+8) plus init rand%40 values."""
    if kind == 5:
        return (0, countdown)
    t = timer + 8 if timer < 120 else timer
    cd = countdown
    if countdown > 0:
        cd = countdown - 1
        if cd == 0:
            t = 40
    return (t, cd)


def wand_direction_branch(rand10: int) -> int:
    """fn_a @0x435d00-0x435d5b direction-pick branch on rand%10:
    0 for r<6 (FUN_410160 near-wander via FUN_40f7d0), 1 for 6<=r<8
    (FUN_410218), 2 for r>=8 (FUN_410100 with ebx=4)."""
    if rand10 < 6:
        return 0
    if rand10 < 8:
        return 1
    return 2


def wand_init_timer(rand40: int) -> int:
    """Init @0x435c6a-0x435c7d: node timer = rand % 40."""
    return rand40


def wand_actuation(busy40be18_ax: int, countdown: int, rand10: int, branch_found: bool,
                   dx: int, dy: int, rand_for_mod: int, check41725c_ax: int,
                   check435e90_ax: int, val411690: int) -> tuple[list[int], int | None, int | None, int, int]:
    """fn_a @0x435cd8-0x435e85 (complete). Returns (orders, ecx_order6,
    ecx_order15, new_countdown, branch):
    - busy FUN_40be18(payload+4)!=0: ([], None, None, countdown, -1) ret.
    - countdown==0 -> countdown:=15 (payload+8, before the rand branch).
    - branch = wand_direction_branch(rand10); callee (410160/410218/410100)
      returning 0 -> ([], None, None, new_countdown, branch) ret.
    - found target point: dxh = |dx|>>1 (cdq abs idiom, sar 1), 1 if <=1;
      dyh likewise; m = max(dxh, dyh); ecx6 = rand_for_mod % m + 1;
      order 6 issued; 'wand' reset.
    - FUN_41725c(owner)!=0 and FUN_435e90(ebp)!=0: ecx15 = 10*val411690,
      order 15 (0xf) issued."""
    if busy40be18_ax != 0:
        return ([], None, None, countdown, -1)
    new_countdown = 15 if countdown == 0 else countdown
    branch = wand_direction_branch(rand10)
    if not branch_found:
        return ([], None, None, new_countdown, branch)
    dxh = abs(dx) >> 1
    if dxh <= 1:
        dxh = 1
    dyh = abs(dy) >> 1
    if dyh <= 1:
        dyh = 1
    m = max(dxh, dyh)
    orders = [6]
    ecx6 = rand_for_mod % m + 1
    ecx15 = None
    if check41725c_ax != 0 and check435e90_ax != 0:
        ecx15 = 10 * val411690
        orders.append(0xF)
    return (orders, ecx6, ecx15, new_countdown, branch)


# --- heal behaviour (MIND.C; init 0x436b18, fn_b 0x436b80, fn_a 0x436c18) ---
# Payload (12B): +0 owner, +4 heal target (fn_b scan result, else 0),
# +8 owner[+0x68] snapshot.

def heal_fn_b_timer(alive41564c: bool, found: bool, dist: int) -> int | None:
    """fn_b @0x436b80-0x436c0c timer outcome. Returns new node timer or
    None when unchanged:
    - FUN_41564c(owner) == 0 -> None (early ret, timer untouched).
    - scan found nothing ([0x466f30]==0) -> 0.
    - found: timer := 200 (0xc8); then if dist(owner,target) < 36
      (0x24, signed jge skip @0x436c03) timer += 60 -> 260."""
    if not alive41564c:
        return None
    if not found:
        return 0
    return 260 if dist < 36 else 200


def heal_actuation(busy40f2c0_ax: int) -> list[int]:
    """fn_a @0x436c18: FUN_40f2c0(payload+8) != 0 -> no orders;
    else order 0x13 (19) issued to payload+4 target by FUN_40bcb4
    (ecx=1), then FUN_414df4('heal') reset and timer := 0."""
    return [] if busy40f2c0_ax != 0 else [0x13]


# --- grab behaviour (MIND.C; init 0x4363f8, fn_b 0x4364b0, fn_a 0x436778) ---
# Payload (28B): +0 owner, +4 state/target, +8/+12/+16 aux, +20 stage,
# +24 owner[+0x68] snapshot (416d14 at init).

def grab_fn_b_head(kind: int, in_range416cd4_ax: int, state416a58: int) -> str:
    """fn_b routing @0x4364bb-0x4364ea: "timer0" (kind==5 Cocoon or
    FUN_416cd4(owner,512)==0 -> timer:=0 @0x436723); "occupied"
    (state416a58 != 0 -> clearing checks / timer 180); "scan"
    (state==0 -> candidate scan paths @0x436565+)."""
    if kind == 5 or in_range416cd4_ax == 0:
        return "timer0"
    return "occupied" if state416a58 != 0 else "scan"


def grab_clearing_path(busy40be18_ax: int, check415424_ax: int, slot8_nonzero: bool, check425d74_ax: int) -> bool:
    """Occupied branch @0x4364f0-0x436553: clear payload+4..+20 and
    timer:=0 iff ALL of busy40be18, check415424, slot8, check425d74
    are nonzero; otherwise timer:=180 (0xb4)."""
    return busy40be18_ax != 0 and check415424_ax != 0 and slot8_nonzero and check425d74_ax != 0


def grab_stage_pick(cur40_less_cur3c: bool, rand4: int) -> int:
    """Stage assignment @0x436612-0x436638 after scan hit:
    stage 3 iff cur+0x40 < cur+0x3c (signed) and rand%4 != 0, else 2."""
    return 3 if (cur40_less_cur3c and rand4 != 0) else 2


def grab_actuation_head(busy40be18_ax: int, cur30_zero: bool, state416a58: int) -> tuple[str, list[int]]:
    """fn_a head @0x436784-0x4367ea. Returns (route, orders):
    busy40be18!=0 or [cur+0x30]==0 -> ("ret", []);
    state416a58==0 -> ("order17", [0x11]) with payload+8/+12/+16 cleared;
    else ("proceed", []) (415424/stage machinery continues)."""
    if busy40be18_ax != 0 or cur30_zero:
        return ("ret", [])
    if state416a58 == 0:
        return ("order17", [0x11])
    return ("proceed", [])


def grab_fn_a_body(busy40be18_head_ax: int, cur30_zero: bool, state416a58: int,
                   check415424_ax: int, stage: int, search425f00_result: int,
                   point410160_found: bool, payload_c_after_search: int,
                   busy40be18_tail_ax: int) -> tuple[list[int], frozenset[int], int, bool]:
    """fn_a body @0x436778-0x4369ea (complete). Returns (orders, cleared
    payload offsets, reset_count, timer_zeroed):
    - busy head or [cur+0x30]==0: ([], {}, 0, False) untouched ret.
    - state416a58==0: order 0x11, clear {8,12,16}, 'grab' reset, timer:=0.
    - state!=0 and FUN_415424(state)!=0: stage3 -> search425f00 found!=0:
      order 8 + reset; stage2 -> point410160 found: orders 6,0x12 + reset;
      other stages: nothing.
    - state!=0 and 415424==0: stage5 with payload+0xc after the FUN_4172cc
      registration search !=0 -> orders 6,0x12 + reset; stage4 -> same;
      other stages: nothing.
    - Tail @0x43697b (all state!=0 paths): stage==1 or busy_tail==0 ->
      order 0x12, clear {4,8,12,16,20}, reset. Every non-ret path ends
      timer:=0 (@0x4369d9)."""
    if busy40be18_head_ax != 0 or cur30_zero:
        return ([], frozenset(), 0, False)
    if state416a58 == 0:
        return ([0x11], frozenset({8, 12, 16}), 1, True)
    orders: list[int] = []
    resets = 0
    if check415424_ax != 0:
        if stage == 3 and search425f00_result != 0:
            orders.append(8)
            resets += 1
        elif stage == 2 and point410160_found:
            orders += [6, 0x12]
            resets += 1
    else:
        if stage == 5 and payload_c_after_search != 0:
            orders += [6, 0x12]
            resets += 1
        elif stage == 4:
            orders += [6, 0x12]
            resets += 1
    clears: frozenset[int] = frozenset()
    if stage == 1 or busy40be18_tail_ax == 0:
        orders.append(0x12)
        clears = frozenset({4, 8, 12, 16, 20})
        resets += 1
    return (orders, clears, resets, True)


# --- buld behaviour (MIND.C; init 0x436ed4, fn_b 0x436ef4, fn_a 0x436f40) ---
# Payload (4B): +0 owner only.

def buld_init_timer(rand60: int) -> int:
    """Init @0x436ed9-0x436eec: node timer = rand % 60."""
    return rand60


def buld_eligible(kind: int, pop3c: int, limit48: int, limit20: int) -> bool:
    """Eligibility @0x436efe-0x436f16 (fn_b) / @0x436f6e-0x436f86 (fn_a):
    kind==7 (Warrior) and pop3c < limit48 and pop3c < limit20 (signed
    strict <; fields at cur+0x3c/+0x48/+0x20 of global [0x466f68])."""
    return kind == 7 and pop3c < limit48 and pop3c < limit20


def buld_fn_b_step(kind: int, pop3c: int, limit48: int, limit20: int, timer: int) -> int:
    """fn_b @0x436f1f-0x436f3d: when eligible and timer < 150 (0x96,
    signed jge skip), timer += 2 (FUN_437fe4); else timer unchanged."""
    if buld_eligible(kind, pop3c, limit48, limit20) and timer < 150:
        return timer + 2
    return timer


def buld_actuation(busy40be18_ax: int, eligible: bool, pos_eq3: bool, site_found: bool) -> tuple[list[int], int | None]:
    """fn_a outcome @0x436f40-0x437045. Returns (orders, new_timer_or_None):
    - busy40be18(edi) != 0 -> ([], None) ret untouched.
    - not eligible -> ([], 0) timer reset.
    - eligible but FUN_41163c(pos) != 3 -> ([], 0).
    - eligible, pos==3, site found within 3 tries -> ([0xe], 0) (order 14
      via FUN_40bcb4, 'buld' reset).
    - eligible, pos==3, no site in 3 tries -> ([], 80) timer=0x50."""
    if busy40be18_ax != 0:
        return ([], None)
    if not eligible:
        return ([], 0)
    if not pos_eq3:
        return ([], 0)
    if site_found:
        return ([0xE], 0)
    return ([], 80)


# --- expl behaviour (MIND.C; init 0x435eb4, fn_b 0x435f08, fn_a 0x435fa4) ---
# Payload (28B): +0 owner, +4 owner[+0x68] snapshot, +8.. zeroed by
# FUN_44e1a0 list-init (4 dwords).

def expl_init_timer(rand20: int) -> int:
    """Init @0x435ec2-0x435ed5: node timer = rand % 20."""
    return rand20


def expl_fn_b_step(kind: int, timer: int, check4117a8_ax: int = 0) -> int:
    """fn_b kind switch @0x435f08 (jump table 0x435eec). Returns new timer:
    - kind 5 (Cocoon): timer := 0.
    - kind 6 (Grub): timer<140 -> +1.
    - kinds 7/8/9: timer<140 -> +(5 if FUN_4117a8(FUN_41672c(owner))==0 else 1).
    - kind 10 and all other kinds (default 0x435f87): timer<140 -> +5.
    - kind 11 (Queen): timer<140 -> +2.
    Cap compare is signed jge 140 on the pre-increment timer."""
    if kind == 5:
        return 0
    if timer >= 140:
        return timer
    if kind == 6:
        return timer + 1
    if kind in (7, 8, 9):
        return timer + (5 if check4117a8_ax == 0 else 1)
    if kind == 11:
        return timer + 2
    return timer + 5


def expl_actuation_head(kind: int, rand2: int, busy40be18_ax: int) -> tuple[str, int | None]:
    """fn_a head @0x435fa4-0x436005. Returns (route, timer_or_None):
    - kind 5: ("timer0", 0) — timer zeroed via shared tail.
    - kind 6: rand%2==0 -> ("proceed", None); else ("timer0", 0) and ret.
    - other kinds: busy40be18(payload+4)!=0 -> ("ret", None);
      else ("proceed", None)."""
    if kind == 5:
        return ("timer0", 0)
    if kind == 6:
        return ("proceed", None) if rand2 == 0 else ("timer0", 0)
    return ("ret", None) if busy40be18_ax != 0 else ("proceed", None)


def expl_fn_a_body(busy40be18_ax: int, list_count: int, pick_found410218: bool,
                   check41725c_ax: int, check435e90_ax: int, val411690: int,
                   rand20: int) -> tuple[list[int], int | None, int | None]:
    """fn_a proceed body @0x435ffa-0x4360e0 (entered when the head routes
    "proceed"). Returns (orders, ecx_order15, new_timer):
    - busy40be18(payload+4)!=0: ([], None, None) ret.
    - Builds callback list (FUN_41672c(owner, 0x4360ec) + FUN_44e670 +
      FUN_41056c) at payload+8; FUN_44e708 count==0 -> ([], None, None).
    - Picks element rand % count (FUN_44e37c); FUN_410218(elem) point
      miss -> ([], None, None).
    - Hit: order 6 (ebx=elem, stack target ptr), 'expl' reset; then
      FUN_41725c(owner)!=0 and FUN_435e90(elem)!=0 -> order 15 with
      ecx = 16 * FUN_411690 result. Tail @0x4360c8: timer := rand%20."""
    if busy40be18_ax != 0:
        return ([], None, None)
    if list_count == 0:
        return ([], None, None)
    if not pick_found410218:
        return ([], None, None)
    orders = [6]
    ecx15 = None
    if check41725c_ax != 0 and check435e90_ax != 0:
        ecx15 = 16 * val411690
        orders.append(0xF)
    return (orders, ecx15, rand20)


# --- ambu behaviour (MIND.C; init 0x4360fc, fn_b 0x4361a4, fn_a 0x43626c) ---
# Payload (32B): +0 owner, +4 owner[+0x68] snapshot, +8 phase word,
# +10 flag word, +12.. list zeroed by FUN_44e1a0 at init.
# Global phase word [0x466f74] is driven by a one-shot 30000ms timer
# callback registered at first ambu init (0x436144 via FUN_443c5c).

def ambu_fn_b_step(kind: int, timer: int, global_phase: int, payload_phase: int,
                   flag10: int, rand20: int, helper436334_ax: int = 0) -> tuple[int, int, int]:
    """fn_b @0x4361a4 (JT @0x436188 kinds 5..11) + phase sync @0x436200.
    Returns (new_timer, new_payload_phase, new_flag10):
    - kind 5/11: timer := 0 (JT -> 0x4361c8 shared tail), phase untouched.
    - kind 6: timer<165 -> +1; kinds 7/8/9: timer<165 -> +2;
      kind 10/default: no increment. Then phase sync (all increment kinds
      fall through to 0x436200):
      * global != payload_phase: if global==0: timer>=165 -> timer=rand%20,
        flag10 := 0; payload_phase := global.
      * flag10 != 0 and FUN_436334(payload) != 0 -> timer := 165 (0xa5)."""
    if kind in (5, 11):
        return (0, payload_phase, flag10)
    t = timer
    if kind == 6:
        t = timer + 1 if timer < 165 else timer
    elif kind in (7, 8, 9):
        t = timer + 2 if timer < 165 else timer
    pp = payload_phase
    f10 = flag10
    if global_phase != payload_phase:
        if global_phase == 0:
            if t >= 165:
                t = rand20
            f10 = 0
        pp = global_phase
    if f10 != 0 and helper436334_ax != 0:
        t = 165
    return (t, pp, f10)


def ambu_actuation_head(kind: int, busy40be18_ax: int, helper436334_ax: int, list_count: int) -> str:
    """fn_a head @0x43626c-0x4362cf (timer rand%20 re-arm at entry is
    unconditional and handled by caller). Returns "ret" for kind==5,
    busy40be18!=0, helper436334==0, or empty payload list; else "pick"."""
    if kind == 5:
        return "ret"
    if busy40be18_ax != 0:
        return "ret"
    if helper436334_ax == 0:
        return "ret"
    if list_count == 0:
        return "ret"
    return "pick"


def ambu_helper436334(busy40be18_ax: int, global_phase: int, built_list_count: int) -> int:
    """FUN_436334 @0x436334-0x43638e. Returns 1 iff FUN_40be18(payload+4)==0
    AND global phase word [0x466f74] != 0 AND the callback-built list
    (FUN_41672c(owner) walk via callback 0x436394) count != 0; else 0.
    (busy!=0 -> 0 @0x436347; phase==0 -> eax=0 ret @0x43638e; count==0 -> 0.)"""
    if busy40be18_ax != 0:
        return 0
    if global_phase == 0:
        return 0
    return 1 if built_list_count != 0 else 0


def ambu_fn_a_body(head_route: str, pick_found410218: bool, rand20: int) -> tuple[list[int], int]:
    """fn_a body @0x4362d1-0x436330 given the head route. Timer is
    unconditionally rand%20 from fn_a entry (head), returned on every path.
    route "pick": rand%count element (FUN_44e37c), FUN_410218 point;
    miss -> ([], rand20); hit -> order 6 + 'ambu' reset -> ([6], rand20).
    Any other route -> ([], rand20)."""
    if head_route != "pick" or not pick_found410218:
        return ([], rand20)
    return ([6], rand20)


# --- lock behaviour (MIND.C; init 0x4369ec, fn_b 0x436a14, fn_a 0x436a9c) ---
# Payload (12B): +0 owner, +4 target (FUN_411014 result), +8 snapshot.

def lock_init_timer(rand20: int) -> int:
    """Init @0x4369f7-0x436a0a: node timer = rand % 20."""
    return rand20


def lock_fn_b_step(in_range416cd4_ax: int, target411014: int, timer: int, rand20: int) -> tuple[int, bool]:
    """fn_b @0x436a14-0x436a96. Returns (new_timer, has_target):
    - FUN_416cd4(owner,8)==0 or FUN_411014(FUN_41672c(owner))==0 -> (0, False).
    - else target stored payload+4; timer==0 -> (rand%20, True);
      timer<160 (0xa0, signed jge) -> (timer+2, True); else (timer, True)."""
    if in_range416cd4_ax == 0 or target411014 == 0:
        return (0, False)
    if timer == 0:
        return (rand20, True)
    if timer < 160:
        return (timer + 2, True)
    return (timer, True)


def lock_actuation(in_range416cd4_ax: int, busy40be18_ax: int, action425f74: int, rand20: int) -> tuple[list[int], int | None]:
    """fn_a @0x436a9c-0x436b14. Returns (orders, new_timer_or_None):
    - FUN_416cd4(owner,8)==0 or FUN_40be18(payload+8)!=0 -> ([], None) ret.
    - else FUN_425f74(FUN_404ce4(target)) != 0 issues order 8
      (FUN_40bcb4 edx=8, stack arg 4) + 'lock' reset;
      timer := rand%20 unconditionally on this path."""
    if in_range416cd4_ax == 0 or busy40be18_ax != 0:
        return ([], None)
    return ([8] if action425f74 != 0 else [], rand20)


# --- suck behaviour (MIND.C; init 0x437200, fn_b 0x43722c, fn_a 0x437338) ---
# Payload (12B): +0 owner, +4 target, +8 owner[+0x68] snapshot.

def suck_init_timer(rand60: int) -> int:
    """Init @0x43720f-0x437222: node timer = rand % 60."""
    return rand60


def suck_fn_b_step(kind: int, timer: int, state416a58_nonzero: bool, cur44: int,
                   energy414e04: int, payload4: int, rand20: int, rand60: int,
                   check4370b0_ax: int, found466f20: int = 0) -> tuple[int, int, int]:
    """fn_b @0x43722c-0x437331. Returns (new_timer, new_cur44, new_payload4):
    - kind 5 (Cocoon): (0, cur44, payload4).
    - FUN_416a58(owner) != 0: (rand%20, cur44, payload4).
    - cur+0x44 <= 0 (signed): unchanged.
    - FUN_414e04(owner) != 0: (rand%60, cur44, payload4)
      (engine also calls FUN_414dfc(owner, energy-1) — side effect).
    - energy==0 and payload4==0 and FUN_4370b0(owner)==0:
      (rand%20, cur44, payload4) (engine calls FUN_414dfc(owner,60)).
    - else: cur44 -= 1 (if cur44==0 here: unchanged ret); timer<145 -> +1;
      payload4==0 -> payload4 := found466f20 (global from fn_a search)."""
    if kind == 5:
        return (0, cur44, payload4)
    if state416a58_nonzero:
        return (rand20, cur44, payload4)
    if cur44 <= 0:
        return (timer, cur44, payload4)
    if energy414e04 != 0:
        return (rand60, cur44, payload4)
    if payload4 == 0 and check4370b0_ax == 0:
        return (rand20, cur44, payload4)
    if cur44 == 0:
        return (timer, cur44, payload4)
    new_cur44 = cur44 - 1
    new_timer = timer + 1 if timer < 145 else timer
    new_payload4 = found466f20 if payload4 == 0 else payload4
    return (new_timer, new_cur44, new_payload4)


def suck_actuation(busy40be18_ax: int, payload4_after_search: int) -> tuple[list[int], int | None]:
    """fn_a @0x437338-0x4373c8. Returns (orders, new_timer_or_None):
    busy40be18(payload+8)!=0 -> ([], None) untouched ret.
    Else (payload+4 searched via FUN_425f00 when initially 0):
    payload4!=0 -> order 0x10 (16) issued, payload4 cleared by engine;
    either way 'suck' reset + timer := -60 (0xffffffc4)."""
    if busy40be18_ax != 0:
        return ([], None)
    return ([0x10] if payload4_after_search != 0 else [], -60)


# --- lure behaviour (MIND.C; init 0x435804, fn_b 0x435814, fn_a 0x43593c) ---
# Payload (10B): +0 owner, +4 owner[+0x68] snapshot, +8 flag word.
# Init does not set the node timer (registrar leaves it 0).

def lure_fn_b_outcome(kind: int, busy40be18_ax: int, check416510_ax: int, dist: int,
                      energy414e14: int, check417dd0_ax: int, flag8: int,
                      rand8: int = 0) -> tuple[int | None, int, int]:
    """fn_b @0x435814-0x435920 outcome. Returns (new_timer_or_None, new_flag8,
    new_energy) where energy is [owner+0x206] (FUN_414e14 read / FUN_414e0c
    write) and dist is the FUN_40f850 squared distance to owner+0x1fe:
    - kind 5 (Cocoon): (0, flag8, energy).
    - busy40be18(payload+4) != 0: (None, flag8, energy) untouched ret.
    - FUN_416510(owner) == 0: (0, flag8, energy).
    - sqdist < 100 (signed jge @0x435886): (0, flag8, energy)
      (FUN_416520 path, timer zeroed).
    - sqdist>=100 and energy!=0: (0, 0, energy-1) — flag word cleared,
      energy decremented via FUN_414e0c(owner, energy-1).
    - sqdist>=100, energy==0, flag8!=0: (170, 1, energy).
    - sqdist>=100, energy==0, flag8==0, FUN_417dd0!=0: (170, 1, energy).
    - sqdist>=100, energy==0, flag8==0, FUN_417dd0==0: tail @0x435901 sets
      energy := rand%8 + 2 via FUN_414e0c, then timer := 0 (shared tail
      @0x435920): (0, 0, rand8+2)."""
    if kind == 5:
        return (0, flag8, energy414e14)
    if busy40be18_ax != 0:
        return (None, flag8, energy414e14)
    if check416510_ax == 0:
        return (0, flag8, energy414e14)
    if dist < 100:
        return (0, flag8, energy414e14)
    if energy414e14 != 0:
        return (0, 0, energy414e14 - 1)
    if flag8 != 0:
        return (170, 1, energy414e14)
    if check417dd0_ax != 0:
        return (170, 1, energy414e14)
    return (0, flag8, rand8 + 2)


def lure_actuation(busy40be18_ax: int, rand4: int) -> tuple[list[int], int | None]:
    """fn_a @0x43593c: busy40be18(payload+4)!=0 -> ([], None) ret.
    Else order 0x14 (20) via FUN_40bcb4 with ecx = rand%4 + 1,
    ebx = [owner+0x1fa] dword, stack arg = owner+0x1fe ptr;
    'lure' reset; timer untouched."""
    if busy40be18_ax != 0:
        return ([], None)
    return ([0x14], rand4 + 1)


# --- weap behaviour (MIND.C; init 0x436c60, fn_b 0x436cdc, fn_a 0x436df4) ---
# Payload (16B): +0 owner, +4 found target, +8 owner[+0x68] snapshot
# (FUN_416d14), +0xc counter (init 0). Init sets no timer (registrar 0).

def weap_search_consider(owner41cca8: int, check41cb70_ax: int, byte41cd00_al: int,
                         check41f124_ax: int, sqdist_to_466f2c: int,
                         val41f1e4: int, best466f34: int) -> tuple[bool, int]:
    """Search callback @0x436c74 (registered in fn_b via FUN_41672c): a
    candidate is accepted iff FUN_41cca8==0, FUN_41cb70!=0 or byte@0x41cd00
    !=0x11, FUN_41f124==0, sqdist<=0x384 (900, signed jg skip), and
    FUN_41f1e4(candidate) > best [0x466f34] (signed jle skip).
    Returns (accepted, new_best)."""
    if owner41cca8 != 0:
        return (False, best466f34)
    if check41cb70_ax == 0 and byte41cd00_al == 0x11:
        return (False, best466f34)
    if check41f124_ax != 0:
        return (False, best466f34)
    if sqdist_to_466f2c > 0x384:
        return (False, best466f34)
    if val41f1e4 <= best466f34:
        return (False, best466f34)
    return (True, val41f1e4)


def weap_fn_b_step(in_range416cd4_ax: int, counter: int, current416734: int,
                   owner41cca8_of_current_eq: bool, found466f3c: int,
                   val41f1e4: int, best466f34: int, sqdist36: int) -> tuple[int | None, int, int | None]:
    """fn_b @0x436cdc. Returns (new_timer_or_None, new_counter,
    new_payload4_or_None):
    - FUN_416cd4(owner,0x400)==0: (None, counter, None) untouched ret.
    - counter < 8 (counter*1000 idiv 1000 cmp 8 jge, signed): (None, counter+1, None).
    - counter>=8 armed search:
      * current=FUN_416734(owner)!=0 and FUN_41cca8(current)!=owner:
        timer:=250 (0xfa).
      * found [0x466f3c]==0: timer:=0.
      * current!=0 and FUN_41f1e4(current) >= best [0x466f34] (signed):
        timer:=0.
      * else: payload+4 := found; timer:=190 (0xbe); if sqdist<36
        (0x24, signed jge skip): timer += 70 (0x46) -> 260."""
    if in_range416cd4_ax == 0:
        return (None, counter, None)
    if counter < 8:
        return (None, counter + 1, None)
    if current416734 != 0 and not owner41cca8_of_current_eq:
        return (250, counter, None)
    if found466f3c == 0:
        return (0, counter, None)
    if current416734 != 0 and val41f1e4 >= best466f34:
        return (0, counter, None)
    timer = 190 + (70 if sqdist36 < 36 else 0)
    return (timer, counter, found466f3c)


def weap_actuation(has_current416734: bool, owner41cca8_eq: bool, edi41cca8: int,
                   busy40f2c0_ax: int) -> tuple[list[int], int | None, int | None, bool]:
    """fn_a @0x436df4. Returns (orders, order5_stack_arg, new_timer, counter_reset):
    - Path B (current!=0 and FUN_41cca8(current)!=owner): order 7 to
      edi-target when edi!=0 (+ FUN_416a38 clear), then order 7 to
      payload+8 snapshot; timer:=0; counter untouched, no 'weap' reset.
    - Path A (current==0 or ==owner): busy FUN_40f2c0(payload+8)!=0 ->
      ([], None, None, False) ret untouched. Else counter:=0, order 7 when
      current!=0, order 5 (ebx=payload+4, stack arg 1 if current!=0 else 0),
      'weap' reset, timer:=0."""
    if has_current416734 and not owner41cca8_eq:
        orders = ([7] if edi41cca8 != 0 else []) + [7]
        return (orders, None, 0, False)
    if busy40f2c0_ax != 0:
        return ([], None, None, False)
    orders = ([7] if has_current416734 else []) + [5]
    return (orders, 1 if has_current416734 else 0, 0, True)


# --- mind dispatch (MIND.C; tick walkers 0x438050/0x438084, actuate 0x4380a4) ---
# Node list lives at owner[event]+8 (handle chain: handle+0 = node,
# handle+4 = next). fn_b walker @0x438050 (all entities in global list
# [0x466f84]) and @0x438084 (one entity) call fn_b(node, payload) for EVERY
# node — callbacks manage their own timers via 0x437fe4/0x437fe8/0x437fec;
# there is no central timer decrement. Actuator @0x4380a4 fires fn_a only
# for the single node with the largest timer (signed). Per-entity wrapper
# @0x437434 runs fn_b-walk then actuate-best, gated by FUN_41558c.

def mind_tick_gate(field_e6: int, check415248_ax: int, word116: int) -> bool:
    """FUN_41558c @0x41558c: returns True iff field[e6] > 0 (signed setle
    path returns 0 otherwise) AND FUN_415248(entity)==0 AND word[entity+
    0x116]==0. All three failure exits jump to the xor-eax epilogue @0x4155bd."""
    return field_e6 > 0 and check415248_ax == 0 and word116 == 0


def mind_best_actuation(nodes: list[tuple[str, int]]) -> str | None:
    """FUN_4380a4 best-timer selection over (name, timer) nodes in list
    order: first node is always the initial best; a later node replaces it
    iff timer > best_timer (signed jle skip @0x4380bc) — ties keep the
    earlier node. Empty list -> None (fn_a not called)."""
    best_name: str | None = None
    best_timer = 0
    for name, timer in nodes:
        if best_name is None or timer > best_timer:
            best_name, best_timer = name, timer
    return best_name


ORDER_NODE_MAGIC = 0xFEEDC3D  # dword @node+0x14 written by FUN_40bcb4 (24B node)


def order_issue(list_count: int, first: tuple[int, int, int] | None, order: int,
                param_b: int, param_c: int, arg1_nonzero: bool, arg2_flags: int,
                point_equal: bool, alloc_ok: bool,
                count_after_insert: int) -> tuple[int, bool, bool, bool]:
    """Order insert FUN_40bcb4 @0x40bcb4-0x40bd9d. Args: eax=unit, edx=order,
    ebx=param_b, ecx=param_c, stack arg1 (point ptr/value), arg2 flags byte.
    Returns (result, cleared_queue, wake_started, point_copied):
    - Dedup: list_count>0 and !(flags&2) and first node (order,param_b,
      param_c) all match and (arg1==0 or FUN_40f7ec point-equal) -> (0,...) no-op.
    - Else if !(flags&1): queue cleared first (words unit+0x66/+0x6a zeroed,
      FUN_44e670 list clear, FUN_42f030) — cleared_queue=True.
    - Alloc 24B node via FUN_44e3b0(unit+4, 0x18); fail -> return 0 (queue
      already cleared if applicable). Node: order@0, word0@4, word0@6,
      param_b@8, param_c@0xc, point@0x10 (copied via FUN_40f7d0 from arg1
      or zeroed via FUN_40f7e4), magic 0xFEEDC3D@0x14.
    - Wake FUN_40bf70 iff count_after_insert==1 or (flags&4); FUN_42f030
      always; return 1."""
    if list_count > 0 and first is not None and not (arg2_flags & 2):
        if first == (order, param_b, param_c) and (not arg1_nonzero or point_equal):
            return (0, False, False, False)
    cleared = not (arg2_flags & 1)
    if not alloc_ok:
        return (0, cleared, False, False)
    wake = count_after_insert == 1 or bool(arg2_flags & 4)
    return (1, cleared, wake, arg1_nonzero)


ORDER_DEFAULT_HANDLER = 0x40C608  # JT default @0x40c608 (orders 4, 0x0b land here too)
ORDER_HANDLERS = {
    0x01: 0x40C132, 0x02: 0x40C176, 0x03: 0x40C1BC, 0x04: ORDER_DEFAULT_HANDLER,
    0x05: 0x40C202, 0x06: 0x40C08E, 0x07: 0x40C2B9, 0x08: 0x40C3F7,
    0x09: 0x40C257, 0x0A: 0x40C288, 0x0B: ORDER_DEFAULT_HANDLER, 0x0C: 0x40C459,
    0x0D: 0x40C499, 0x0E: 0x40C3AB, 0x0F: 0x40C3DC, 0x10: 0x40C428,
    0x11: 0x40C4E8, 0x12: 0x40C53D, 0x13: 0x40C5D9, 0x14: 0x40C0D3,
}
# Per-order execute callees probed so far (phase-2 call when node+6==0).
# Orders 1 and 2 share FUN_40cc1c; order 3 uses FUN_40cb30; order 5 uses
# FUN_40cf1c; order 7 is inline (no callee); order 8 uses FUN_40d308
# (init FUN_40d1e8); order 9's execute is FUN_40efd0 (init FUN_40ef74);
# order 0x0a's execute is FUN_40f20c (init FUN_40f1c0); order 0x0c is
# inline like order 7; order 0x0d's execute is FUN_40d738 (init FUN_40d580
# inline in handler); order 0x0e's execute is FUN_40d4a8 (init FUN_40d460);
# order 0x10's execute is FUN_40d3d0 (init FUN_40d388); order 0x11's execute
# is FUN_40d0b4 (inline init in handler); order 0x13's execute is
# FUN_40d8e4 (init FUN_40d7a0); order 0x14 shares order 6's FUN_40c904
# (inline init in handler).
ORDER_EXECUTE_CALLEES = {0x01: 0x40CC1C, 0x02: 0x40CC1C, 0x03: 0x40CB30, 0x05: 0x40CF1C,
                         0x06: 0x40C904, 0x08: 0x40D308, 0x09: 0x40EFD0, 0x0A: 0x40F20C,
                         0x0D: 0x40D738, 0x0E: 0x40D4A8, 0x10: 0x40D3D0, 0x11: 0x40D0B4,
                         0x13: 0x40D8E4, 0x14: 0x40C904}
# Handler init-phase word stores (unit+0x98, unit+0x9c) when word[node+4]==0,
# all followed by FUN_40ca5c(unit, node). Order 1 stores cx=word[node+4] (=0
# on this path) to both; order 2 stores (1, 0); order 3 stores (0, 1).
ORDER_INIT_WORDS = {0x01: (0, 0), 0x02: (1, 0), 0x03: (0, 1)}


def order_handler(order: int) -> int:
    """Order dispatch @0x40c07a-0x40c086: eax=order-1 (u32 dec), cmp 0x13,
    ja default; jmp [eax*4 + 0x40bf20]. Orders 1..0x14 -> ORDER_HANDLERS;
    anything else (incl. 0 and negatives-as-u32) -> 0x40c608."""
    o = order & 0xFFFFFFFF
    if o == 0 or o > 0x14:
        return ORDER_DEFAULT_HANDLER
    return ORDER_HANDLERS[o]


def order_phase_gates(node_word4: int, node_word6: int) -> tuple[bool, bool]:
    """Consumer phase gates: prelim FUN_40c878/FUN_40e4d4 run iff
    word[node+4]==0 (@0x40c04b); handler init phase iff word[node+4]==0;
    handler execute phase iff word[node+6]==0. Returns (do_init, do_execute)."""
    return (node_word4 == 0, node_word6 == 0)


def order6_execute_done(kind: int, check40db98_ax: int, check40e098_ax: int) -> bool:
    """Order-6 execute callee FUN_40c904 @0x40c904-0x40c955. Returns True iff
    node word+6 is set (order complete):
    - kind==5 (Cocoon): done immediately (@0x40c91a).
    - FUN_40db98(unit)==0: done (@0x40c94c).
    - else FUN_40e098(step toward unit+0x52 point) != 0 -> done;
      ==0 -> still executing (word+6 untouched)."""
    if kind == 5:
        return True
    if check40db98_ax == 0:
        return True
    return check40e098_ax != 0


def order6_continuation_branch(edx: int) -> str:
    """Continuation FUN_40c958 branch on edx (unsigned): <=1 -> "le1"
    (@0x40c97c), ==2 -> "eq2" (@0x40c9ff), else -> "other" (@0x40ca18)."""
    u = edx & 0xFFFFFFFF
    if u <= 1:
        return "le1"
    if u == 2:
        return "eq2"
    return "other"


def order6_continuation_le1(arrived_eq: bool, snap5c: int, snap78: int) -> tuple[int, int]:
    """Continuation le1 selection @0x40c98b-0x40c9c2 (edx<=1 path):
    arrived = ([esp] == [snap+0x2c]) via FUN_4188f8 temp;
    ebx := 2 if arrived and snap+0x5c==0 and snap+0x78<=2 (signed jg)
    else snap+0x78; ecx := snap+0x5c if arrived else 1.
    Returns (ebx, ecx)."""
    ebx = 2 if (arrived_eq and snap5c == 0 and snap78 <= 2) else snap78
    ecx = snap5c if arrived_eq else 1
    return (ebx, ecx)


def order1_init_ran(node_word4: int) -> bool:
    """Order-1 handler init phase @0x40c132: runs iff word[node+4]==0
    (then word[unit+0x98]=word4, word[unit+0x9c]=word4,
    FUN_40ca5c(unit, node))."""
    return node_word4 == 0


def order1_execute_gates(kind: int, target415240_ax: int, target415248_ax: int) -> str:
    """Order-1 execute FUN_40cc1c head gates @0x40cc2c-0x40cc76.
    Returns "done" (word[node+6] set) or "proceed":
    - kind==5: done (@0x40cc39).
    - FUN_415240(target=[unit+0x56]) != 0 and kind != 9: done (@0x40cc5e);
      Hunter (9) falls through to the next gate even then.
    - FUN_415248(target) != 0: done (@0x40cc78)."""
    if kind == 5:
        return "done"
    if target415240_ax != 0 and kind != 9:
        return "done"
    if target415248_ax != 0:
        return "done"
    return "proceed"


def order1_step_outcome(step40db98_ax: int, unit_word_d8: int) -> tuple[int, bool]:
    """Order-1 proceed-tail step @0x40cda4-0x40cde8 (after FUN_40cacc):
    FUN_40db98(unit,node,state,struct) != 0 -> word[unit+0xd8]:=1,
    still executing; ==0 -> if word[unit+0xd8]!=0: [unit+0xd4]:=-1 and
    word[unit+0xd8]:=0. Returns (new_word_d8, reset_d4). On step==0 it
    falls into the completion checks (order1_completion_outcome)."""
    if step40db98_ax != 0:
        return (1, False)
    if unit_word_d8 != 0:
        return (0, True)
    return (unit_word_d8, False)


def order1_acquire_outcome(struct_eq: bool, target415258_ax: int, cooldown_timer_val: int,
                           cooldown_table_val: int, check415424_ax: int) -> tuple[str, bool]:
    """Acquire block @0x40ccdf-0x40cd97. Returns (route, cooldown_updated):
    - struct[0] != [unit+0x2c] or FUN_415258(target)==0 -> ("proceed", False)
      (falls to the proceed tail @0x40cda4).
    - else cooldown: timer=FUN_444d10(idx*4) vs table [0x464410+idx*4];
      timer > table (unsigned jbe skip) -> FUN_414bc4(unit,0x19) and
      table := timer+0x1388 (cooldown_updated=True). Then either way the
      415424/search block runs and word[node+6]:=1 -> ("done", updated)."""
    if not struct_eq or target415258_ax == 0:
        return ("proceed", False)
    updated = (cooldown_timer_val & 0xFFFFFFFF) > (cooldown_table_val & 0xFFFFFFFF)
    return ("done", updated)


def order1_completion_outcome(struct_eq: bool, cur416734: int, check41cc90_ax: int,
                              unit_w98: int, unit_wbe: int, check41d1b4_ax: int,
                              unit_5c: int, unit_w9a: int) -> tuple[str, bool]:
    """Completion checks @0x40cdef-0x40ce7a. Returns (route, reset_d4):
    - struct[0] != [unit+0x2c]: ("ret", False) epilogue, word6 untouched.
    - cur416734==0, or FUN_41cc90==0x19, or word[unit+0x98]!=0: ("attack40e8e4", False).
    - word[unit+0xbe]==0 and FUN_41d1b4==0 and [unit+0x5c]<=4 (signed jle):
      ("attack40e8e4", False).
    - else FUN_40e638 path: ("attack40e638", word[unit+0x9a]!=0) where the
      bool is the [unit+0xd4]:=-1 reset @0x40ce43."""
    if not struct_eq:
        return ("ret", False)
    if cur416734 == 0 or check41cc90_ax == 0x19 or unit_w98 != 0:
        return ("attack40e8e4", False)
    if unit_wbe == 0 and check41d1b4_ax == 0 and unit_5c <= 4:
        return ("attack40e8e4", False)
    return ("attack40e638", unit_w9a != 0)


def order3_execute(kind: int, cur416734: int, target415248_ax: int, target415258_ax: int,
                   eq41672c_struct0: bool, check44fa70_ax: int, check41cc90_ax: int,
                   unit_w9c: int) -> tuple[bool, bool]:
    """Order-3 execute FUN_40cb30 @0x40cb30-0x40cc09. Returns (done, attacked):
    - FUN_416734(unit)==0 -> done (word[node+6]=1 @0x40cb56).
    - kind==5 -> done.
    - FUN_415248(target=[unit+0x56])!=0 -> done; FUN_415258(target)!=0 -> done.
    - FUN_41672c(target) != struct[0] -> done.
    - FUN_44fa70(...)=0 -> still executing (ret untouched @0x40cc03).
    - FUN_41cc90(cur)==0x19 -> still executing.
    - word[unit+0x9c]==0 -> still executing.
    - else FUN_40e638 attack fires -> (False, True) (word6 untouched)."""
    if cur416734 == 0 or kind == 5:
        return (True, False)
    if target415248_ax != 0 or target415258_ax != 0:
        return (True, False)
    if not eq41672c_struct0:
        return (True, False)
    if check44fa70_ax == 0 or check41cc90_ax == 0x19 or unit_w9c == 0:
        return (False, False)
    return (False, True)


def order5_execute(check415430_ax: int, owner41cca8_eq_unit: bool, step40db98_ax: int,
                   owner41cca8_nonzero: bool, struct_eq: bool, unit_7c: int,
                   w68: int, w66: int, w6c: int, w6a: int) -> tuple[bool, str]:
    """Order-5 execute FUN_40cf1c @0x40cf1c-0x40d038. Returns (done, route):
    - FUN_415430(unit)==0 -> done (word6=1 @0x40cf31).
    - FUN_41cca8([unit+0xa8]) == [unit] -> done (@0x40cf4a).
    - step FUN_40db98==0, or (step!=0 and owner41cca8==0 and struct[0]==
      [unit+0x2c] and [unit+0x7c]==0) -> queue block @0x40cf91:
      FUN_40e4d4(ebx=3,cb=0x40ced4) + FUN_40e4d4(ebx=0x12,ecx=1,target);
      w68==0 or w66==0 -> "ret_after_queue2"; w6c!=0 and w6a==0 ->
      FUN_434900(0x1b) first; then w6c!=0 -> "queue3", w6c==0 ->
      "queue13_then_queue3" (FUN_40e4d4 ebx=0x13, then FUN_40e4d4 ebx=3
      cb=0x40e834 node). done=False on all queue routes (word6 untouched).
    - step!=0 and owner41cca8!=0 -> "queue3" directly.
    - otherwise -> "ret" untouched."""
    if check415430_ax == 0 or owner41cca8_eq_unit:
        return (True, "done")
    queue_block = step40db98_ax == 0 or (not owner41cca8_nonzero and struct_eq and unit_7c == 0)
    if not queue_block:
        return (False, "queue3" if owner41cca8_nonzero else "ret")
    if w68 == 0 or w66 == 0:
        return (False, "ret_after_queue2")
    if w6c == 0:
        return (False, "queue13_then_queue3")
    return (False, "queue3")


def order7_handler(cur416734: int, unit_w6a: int) -> tuple[bool, bool, bool]:
    """Inline order-7 handler @0x40c2b9-0x40c3a6 (no separate execute callee,
    no word4/word6 phase split). Returns (done, fired434900, queued3):
    - FUN_416734(unit)==0 -> (True, False, False): word[node+6]=1.
    - else: point computation (FUN_40f698 copy, tables 0x45e768/0x45e778 by
      [obj+0xfa] sar16 -> FUN_44afe4, FUN_404d38/FUN_410fe0/FUN_40fd70 gates
      all converge to @0x40c369); word[unit+0x6a]==0 ->
      FUN_434900(unit-obj, 0x1c, local field, 0); then FUN_40e4d4 queue op
      (ebx=3, cb 0x40e834, node) and continuation [ebp-0x1c]=0x40ca20.
      Returns (False, unit_w6a==0, True); word6 untouched."""
    if cur416734 == 0:
        return (True, False, False)
    return (False, unit_w6a == 0, True)


def order8_execute(step40db98_ax: int, w68: int, w66: int, w6c: int, w6a: int) -> tuple[str, bool]:
    """Order-8 execute FUN_40d308 @0x40d308-0x40d387. Returns (route, fired434900):
    - FUN_40db98(unit,node,state&0xff,...) != 0 -> ("ret", False) untouched.
    - ==0: FUN_40e4d4 queue op (ebx=3, cb 0x40d2d4) fires; word[unit+0x68]==0
      or word[unit+0x66]==0 -> ("ret_after_first_op", False).
    - else: word+0x6c!=0 and word+0x6a==0 -> FUN_434900(unit, 0x1a,
      [unit+0xac], 0); then FUN_40e4d4 queue op (ebx=3, cb 0x40e834, node)
      -> ("queue_final", fired). Word6 is never set by this executor."""
    if step40db98_ax != 0:
        return ("ret", False)
    if w68 == 0 or w66 == 0:
        return ("ret_after_first_op", False)
    return ("queue_final", w6c != 0 and w6a == 0)


def order0c_handler(unit_w6a: int) -> tuple[bool, bool]:
    """Inline order-0x0c handler @0x40c459-0x40c494 (same tail shape as
    order 7): word[unit+0x6a]==0 -> FUN_434900(unit, 0xf, [node+8], 0);
    then FUN_40e4d4 queue op (ebx=3, cb 0x40e834, node), continuation
    0x40ca20. Returns (fired434900, queued3) = (w6a==0, True)."""
    return (unit_w6a == 0, True)


def order9_execute(node_w6: int, check415240_ax: int, step40db98_ax: int,
                     flags404d38_al: int) -> tuple[bool, str]:
    """Order-9 execute FUN_40efd0 @0x40efd0-0x40f078. Returns (done, route):
    - word[node+6]!=0: (True, "already_done") immediate ret.
    - FUN_415240(unit-obj)!=0: (True, "done415240") word6=1.
    - step FUN_40db98==0: FUN_404d38(FUN_415978(unit)) flags&2 set ->
      (False, "queue1d3") (FUN_40e4d4 ebx=0x1d + ebx=3 cb 0x40e834, word6 kept);
      bit2 clear -> complete path.
    - step!=0: FUN_404d38(unit+0x52) flags&4 clear -> (False, "ret");
      set -> complete path.
    - complete @0x40f05e: word6=1 and FUN_40bcb4 issues order 9 to self
      (edx=9, ebx=0, ecx=0, stack 0/3) -> (True, "complete_issue9")."""
    if node_w6 != 0:
        return (True, "already_done")
    if check415240_ax != 0:
        return (True, "done415240")
    if step40db98_ax == 0:
        if flags404d38_al & 2:
            return (False, "queue1d3")
        return (True, "complete_issue9")
    if not (flags404d38_al & 4):
        return (False, "ret")
    return (True, "complete_issue9")


def order0a_execute(node_w6: int, step40db98_ax: int) -> str:
    """Order-0x0a execute FUN_40f20c @0x40f20c-0x40f261. Returns route:
    word[node+6]!=0 -> "already_done" immediate ret;
    FUN_40db98(unit,node,state&0xff)!=0 -> "ret" untouched;
    ==0 -> "queue_pair": FUN_40e4d4(ebx=3, cb 0x40f264, stack unit) then
    FUN_40e4d4(ebx=3, cb 0x40e834, stack node). Word6 never set here."""
    if node_w6 != 0:
        return "already_done"
    if step40db98_ax != 0:
        return "ret"
    return "queue_pair"


def order0a_callback(check40f07c_ax: int, check410d98_eax: int) -> int | None:
    """Queue callback FUN_40f264 @0x40f264-0x40f2bc. Returns issued order
    code via FUN_40bcb4(unit=esi, ebx=0, ecx=0, arg1=0):
    - FUN_40f07c(...)!=0 -> order 9 (arg2 flags=0).
    - ==0: FUN_416d28/FUN_41672c then FUN_410d98!=0 -> order 0x0a (arg2=3:
      no-clear|no-dedup); ==0 -> None (plain ret)."""
    if check40f07c_ax != 0:
        return 9
    if check410d98_eax != 0:
        return 0x0A
    return None


def order0d_init_done(check40d580_eax: int) -> bool:
    """Order-0x0d handler init @0x40c499-0x40c4c7: word4==0 stores
    word[unit+0x4c]=1, [unit+0x4e]=struct[0], then FUN_40d580; eax==0 ->
    word[node+6]=1 (order done before execute phase)."""
    return check40d580_eax == 0


def order0d_execute(check415380_ax: int, step40db98_ax: int, unit_w6a: int) -> tuple[bool, bool, bool]:
    """Order-0x0d execute FUN_40d738 @0x40d738-0x40d79e. Returns
    (done, fired434900, queued3):
    - FUN_415380(unit-obj)==0 -> (True, False, False) word6=1.
    - FUN_40db98!=0 -> (False, False, False) ret untouched.
    - ==0: word[unit+0x6a]==0 -> FUN_434900(unit, 0x10, [unit+0xb0], 0);
      then FUN_40e4d4 queue op (ebx=3, cb 0x40e834, node) ->
      (False, w6a==0, True). Word6 untouched on proceed paths."""
    if check415380_ax == 0:
        return (True, False, False)
    if step40db98_ax != 0:
        return (False, False, False)
    return (False, unit_w6a == 0, True)


def order0e_execute(step40db98_ax: int, kind437054_ax: int, check404fe8_ax: int) -> tuple[bool, str]:
    """Order-0x0e execute FUN_40d4a8 @0x40d4a8-0x40d54e. Returns (done, route):
    - FUN_40db98(unit,node,state&0xff)!=0 -> (False, "ret") untouched.
    - FUN_437054(kind&0xffff)==0 -> word6=1 done (@0x40d4de).
    - else struct[0] via FUN_4050e4(unit+0xba) then FUN_404fe8==0 ->
      word6=1 done (@0x40d507).
    - else FUN_40e4d4 ops (ebx=0x11 ecx=[unit+0xba]; ebx=3 cb 0x40e834 node)
      -> (False, "queue11_3"), word6 untouched."""
    if step40db98_ax != 0:
        return (False, "ret")
    if kind437054_ax == 0 or check404fe8_ax == 0:
        return (True, "done")
    return (False, "queue11_3")


def order0f_handler(node_word4: int) -> tuple[bool, bool]:
    """Inline order-0x0f handler @0x40c3dc-0x40c3f7 (no execute phase).
    Returns (init_ran, done): word[node+4]==0 -> FUN_40d1ac(unit,node)
    init runs; then unconditionally word[node+6]=1 -> done=True."""
    return (node_word4 == 0, True)


def order10_init_done(check426a90_ax: int) -> bool:
    """Order-0x10 init FUN_40d388 @0x40d388-0x40d3cb: FUN_426a90([node+8])!=0
    -> word[node+6]=1 (done at init, execute skipped). ==0: word[unit+0x4c]=1,
    FUN_40f7d0(unit+0x52 <- FUN_423e88(param_b)),
    [unit+0x4e]=FUN_423f60(param_b), [unit+0xac]=param_b."""
    return check426a90_ax != 0


def order10_execute(node_w6: int, check425d74_ax: int, step40db98_ax: int,
                     node_w6_recheck: int, unit_w6a: int) -> tuple[bool, bool, bool, bool]:
    """Order-0x10 execute FUN_40d3d0 @0x40d3d0-0x40d45b. Returns
    (done, fired434900, queued3, energy60):
    - word6!=0 -> (True, F, F, F) already-done ret.
    - FUN_425d74([unit+0xac])==0 -> (True, F, F, F) word6=1.
    - FUN_40db98!=0 -> (False, F, F, F) ret untouched.
    - ==0 and word6 recheck!=0 -> FUN_414dfc(obj,60) -> (False, F, F, True).
    - else w6a==0 -> FUN_434900(unit,0x1a,[unit+0xac],0); queue3 op ->
      (False, w6a==0, True, False)."""
    if node_w6 != 0:
        return (True, False, False, False)
    if check425d74_ax == 0:
        return (True, False, False, False)
    if step40db98_ax != 0:
        return (False, False, False, False)
    if node_w6_recheck != 0:
        return (False, False, False, True)
    return (False, unit_w6a == 0, True, False)


def order11_execute(state416a58_eq_a8: bool, check41555c_ax: int, step40db98_ax: int,
                     struct_eq: bool, w68: int, w66: int, w6c: int, w6a: int) -> tuple[bool, bool, str]:
    """Order-0x11 execute FUN_40d0b4 @0x40d0b4-0x40d1a5. Returns (done, fired434900, route):
    - FUN_416a58 == [unit+0xa8] -> done (word6=1 @0x40d0da).
    - FUN_41555c(unit-obj)==0 -> done.
    - Queue entry: FUN_40db98==0, or (step!=0 and struct[0]==[unit+0x2c]);
      step!=0 and not struct_eq -> "ret" untouched.
    - Queue block: FUN_40e4d4(ebx=3,cb 0x40d06c) + FUN_40e4d4(ebx=0x12,
      stack [unit+0xa8]); w68==0 or w66==0 -> "ret_after_queue2";
      w6c!=0 and w6a==0 -> FUN_434900(unit, 0xc, [unit+0xa8], 0);
      w6c==0 -> FUN_40e4d4(ebx=0x13) first; all end with FUN_40e4d4
      (ebx=3, cb 0x40e834, node) -> "queue13_then_queue3"/"queue3"."""
    if state416a58_eq_a8 or check41555c_ax == 0:
        return (True, False, "done")
    if step40db98_ax != 0 and not struct_eq:
        return (False, False, "ret")
    if w68 == 0 or w66 == 0:
        return (False, False, "ret_after_queue2")
    route = "queue13_then_queue3" if w6c == 0 else "queue3"
    return (False, w6c != 0 and w6a == 0, route)


def order12_handler(state416a58: int, unit_w6a: int) -> tuple[bool, bool, bool]:
    """Inline order-0x12 handler @0x40c53d-0x40c5d7. Returns (done, fired434900, queued3):
    - FUN_416a58(unit-obj)==0 -> (True, False, False): word6=1.
    - else: point via FUN_4466cc/FUN_40519c/FUN_40fd70 gates (converge);
      word[unit+0x6a]==0 -> FUN_434900(unit, 0x0d, [local-0x24], 0);
      FUN_40e4d4 queue3 op; continuation 0x40ca20; word6 untouched.
      Returns (False, unit_w6a==0, True)."""
    if state416a58 == 0:
        return (True, False, False)
    return (False, unit_w6a == 0, True)


def order13_execute(state_b4: int, check41564c_ax: int, struct_eq_4e: bool,
                     check41564c2_ax: int, check415694_ax: int, eq41672c_4e: bool,
                     check415750_ax: int, check4157e0_ax: int, eq41672c_4e_s2: bool) -> tuple[bool, str]:
    """Order-0x13 execute FUN_40d8e4 state head @0x40d8e4-0x40d998 on
    ebp=[unit+0xb4] (unsigned jb/jbe/je). Returns (done, route):
    - state==0 or state>2 (unsigned) -> (False, "proceed_tail") @0x40d998.
    - state==1: FUN_41564c==0 -> done; struct[0]!=[unit+0x4e] -> proceed;
      FUN_41564c==0 (2nd) -> done; FUN_415694(target)==0 -> done;
      FUN_41672c(target)==[unit+0x4e] -> proceed; else done.
    - state==2: FUN_415750==0 -> done; struct_eq and FUN_4157e0==0 -> done;
      FUN_41672c(target)==[unit+0x4e] -> proceed; else done.
    "done" = word[node+6]=1 stores. Proceed tail (FUN_40db98 step +
    point compare + state re-dispatch @0x40d998+) UNVERIFIED."""
    s = state_b4 & 0xFFFFFFFF
    if s == 1:
        if check41564c_ax == 0:
            return (True, "done")
        if not struct_eq_4e:
            return (False, "proceed_tail")
        if check41564c2_ax == 0 or check415694_ax == 0:
            return (True, "done")
        if eq41672c_4e:
            return (False, "proceed_tail")
        return (True, "done")
    if s == 2:
        if check415750_ax == 0 or (struct_eq_4e and check4157e0_ax == 0):
            return (True, "done")
        if eq41672c_4e_s2:
            return (False, "proceed_tail")
        return (True, "done")
    return (False, "proceed_tail")


def order14_handler(node_w4: int, node_w6_before: int, node_w6_after: int) -> tuple[bool, bool, bool]:
    """Order-0x14 handler @0x40c0d3-0x40c12d. Returns (init_ran, execute_ran, energy10):
    - init (word[node+4]==0): word[unit+0x4c]=1, [unit+0x4e]=[node+8],
      FUN_40f7d0(unit+0x52 <- node+0x10), [unit+0x5c]=[node+0xc].
    - execute (word[node+6]==0 before): FUN_40c904 (order-6 executor).
    - post @0x40c116: word[node+6]!=0 (after) -> FUN_414e0c([unit], 0x0a)
      energy:=10, fires even when execute was skipped (w6 already set)."""
    return (node_w4 == 0, node_w6_before == 0, node_w6_after != 0)


def order13_proceed_tail(step40db98_ax: int, point_eq_ax: int, state_b4: int,
                          check415694_ax: int, check415258_ax: int, check4157e0_ax: int,
                          w68: int, w66: int, w6c: int, w6a: int) -> tuple[str, int | None, bool, int | None]:
    """Order-0x13 proceed tail @0x40d998-0x40db87. Returns
    (route, first_queue_cb, fired434900, fire_code):
    - FUN_40db98!=0 -> ("ret", None, False, None).
    - point FUN_40f7ec==0 -> ("queue_point_eq", 0x40E86C, False, None)
      (single FUN_40e4d4 ebx=3 op).
    - point!=0, state u32==0 or >2 -> ("ret", ...); state==1:
      FUN_415694==0 -> "ret"; cb = 0x40D80C if FUN_415258!=0 else 0x40D89C;
      ops q(3,cb)+q(0x12,ecx=2); state==2: FUN_4157e0==0 -> "ret";
      cb=0x40D854; ops q(3,cb)+q(0x12,ecx=3).
    - shared shaping: w68==0 or w66==0 -> "ret_after_queue2";
      w6c!=0 and w6a==0 -> FUN_434900 fired (code 0x14 state1 / 0x1f state2);
      w6c==0 -> q(0x13) first; final q(ebx=3, cb 0x40e834) ->
      "queue13_then_queue3"/"queue3"."""
    if step40db98_ax != 0:
        return ("ret", None, False, None)
    if point_eq_ax == 0:
        return ("queue_point_eq", 0x40E86C, False, None)
    s = state_b4 & 0xFFFFFFFF
    if s == 1:
        if check415694_ax == 0:
            return ("ret", None, False, None)
        cb = 0x40D80C if check415258_ax != 0 else 0x40D89C
        code = 0x14
    elif s == 2:
        if check4157e0_ax == 0:
            return ("ret", None, False, None)
        cb = 0x40D854
        code = 0x1F
    else:
        return ("ret", None, False, None)
    if w68 == 0 or w66 == 0:
        return ("ret_after_queue2", cb, False, None)
    fired = w6c != 0 and w6a == 0
    route = "queue13_then_queue3" if w6c == 0 else "queue3"
    return (route, cb, fired, code if fired else None)


def order13_init(check415258_ax: int, param_c: int) -> tuple[bool, int]:
    """Order-0x13 init FUN_40d7a0 @0x40d7a0-0x40d7e9 (unit,node):
    edx=[node+8] param_b; FUN_415258(param_b)==0 -> word[unit+0x4c]=0;
    [unit+0x5c]=3; [unit+0x56]=param_b; [unit+0x4e]=FUN_41672c(param_b);
    FUN_40f7d0(unit+0x52 <- FUN_415978(param_b));
    [unit+0xb4]=[node+0xc] (param_c, the executor state word).
    Returns (word4c_cleared, state_b4)."""
    return (check415258_ax == 0, param_c)


def order0d_init_table_done(map404e5c_eax: int, check404158_ax: int) -> bool:
    """Order-0x0d init FUN_40d580 @0x40d580-0x40d654 return outcome.
    FUN_404e5c(obj, ebx=9, edx=table 0x464418)==0 -> eax=0 ret (done).
    Else FUN_404158(...)==0 -> FUN_404efc + eax=0 (done); !=0 -> eax=node
    (nonzero, not done). Handler sets word6=1 iff return eax==0."""
    if map404e5c_eax == 0:
        return True
    return check404158_ax == 0


def order0d_init_delta(struct_x: int, struct_y: int, table_x: int, table_y: int) -> tuple[int, int]:
    """Init point-delta @0x40d5aa-0x40d5cb: dx = word[struct+4] -
    word[0x464418], dy = word[struct+6] - word[0x46441a], stored as
    i16 pair ([esp], [esp+2]) and copied to global [0x464434]."""
    def i16(v: int) -> int:
        v &= 0xFFFF
        return v - 0x10000 if v >= 0x8000 else v
    return (i16(struct_x - table_x), i16(struct_y - table_y))


def order0e_init(param_c: int) -> tuple[int, int, int]:
    """Order-0x0e init FUN_40d460 @0x40d460-0x40d4a6 (straight-line, no
    branches): FUN_40f7d0(unit+0xba <- [node+8]); word[unit+0x4c]=1;
    FUN_4050e4(unit+0xba -> [esp]); FUN_40f7d0(unit+0x52 <- [esp]);
    [unit+0x5c]=1; [unit+0x4e]=[node+0xc]. Returns (word4c, dword5c,
    dword4e) = (1, 1, param_c)."""
    return (1, 1, param_c)


def order9_init(check40f07c_ax: int) -> tuple[bool, bool, bool]:
    """Order-9 init FUN_40ef74 @0x40ef74-0x40ef87+. Returns
    (issued_order0a, word6_set, stored_4e_point):
    - FUN_40f07c([unit], &local)!=0: FUN_414bc4(obj,1); [unit+0x4e]=
      FUN_41672c(obj, &local); FUN_40f7d0(unit+0x52 <- local) ->
      (False, False, True).
    - ==0: word[node+6]=1; FUN_40bcb4(unit, order 0x0a, ebx=0, ecx=0,
      arg1=0, arg2=3) -> (True, True, False)."""
    if check40f07c_ax != 0:
        return (False, False, True)
    return (True, True, False)


def order0a_init(check40f2e8_ax: int) -> tuple[bool, int | None]:
    """Order-0x0a init FUN_40f1c0 @0x40f1c0-0x40f209. Returns (done_word6, mode5c):
    - FUN_40f2e8(obj, esp, esp+4)==0 -> (True, None): word[node+6]=1.
    - !=0: [unit+0x5c]=2, word[unit+0x4c]=1, [unit+0x4e]=[esp],
      FUN_40f7d0(unit+0x52 <- [esp+4]) -> (False, 2)."""
    if check40f2e8_ax == 0:
        return (True, None)
    return (False, 2)


def colonist_click_order(mode: int, target120: int, d6: int, check41d010_ax: int,
                          check41cc20_ax: int, check41d028_ax: int, check41d1b4_ax: int,
                          bx: int, dist40f850: int, dist2_mode3: int,
                          w74: int, de: int, w10a: int) -> int | None:
    """Player click issuer FUN_416eb0 @0x416eb0 (mode=[unit+0xee], JT
    @0x416ea0; mode 0 and >3 exit). Returns issued order code (always via
    FUN_40bcb4 with arg2 flags=4, ebx=[unit+0x120] for modes 1/3):
    - mode 2: order 9 iff word[unit+0x74]==0 and dword[unit+0xde]==0 and
      word[unit+0x10a]==0, else None.
    - mode 1 (needs [unit+0x120]!=0): [unit+0xd6]==0 or FUN_41d010==0 or
      FUN_41cc20==0 -> order 2; elif bx!=0 -> order 1; elif
      FUN_40f850(unit+0xf6,target+0xf6) >= 49 (signed jge 0x31) -> order 3;
      else order 1.
    - mode 3 (needs target): [0xd6]!=0 and 41cc20!=0 and 41d028!=0 and
      41d1b4!=0 -> order 3; elif dist2<9 (signed jge skip; dx=(own.x-
      tgt.x) etc. via imul sums) -> order 2; else None."""
    if mode == 2:
        return 9 if (w74 == 0 and de == 0 and w10a == 0) else None
    if mode == 1:
        if target120 == 0:
            return None
        if d6 == 0 or check41d010_ax == 0 or check41cc20_ax == 0:
            return 2
        if bx != 0:
            return 1
        return 3 if dist40f850 >= 49 else 1
    if mode == 3:
        if target120 == 0:
            return None
        if d6 != 0 and check41cc20_ax != 0 and check41d028_ax != 0 and check41d1b4_ax != 0:
            return 3
        return 2 if dist2_mode3 < 9 else None
    return None


def move_step_head(path20: int, check410a08_ax: int, path20_recheck: int,
                    unit_w4c: int, eq41672c_2c: bool) -> tuple[int | None, bool, bool]:
    """Movement-step head FUN_40db98 @0x40db98-0x40dc61. Returns
    (return_ax_or_None, word6_set, proceed):
    - Target point: word[unit+0x4c]!=0 -> unit+0x52 else FUN_415978([unit+0x56]).
    - [unit+0x20]==0: FUN_410a08(struct, unit+0x18, unit+0x4e)==0 ->
      word[node+6]=1, FUN_414e1c(obj,1), return 0. !=0: clear unit+0x30
      list; recheck [unit+0x20]==0 -> word6=1, return 0.
    - Identity: word[unit+0x4c]==0 and FUN_41672c([unit+0x56])!=[unit+0x2c]
      -> word6=1, return 0.
    - Else proceed into path-advance/arrival machinery @0x40dc61+
      (return value varies; modelled outcomes there UNVERIFIED)."""
    if path20 == 0:
        if check410a08_ax == 0:
            return (0, True, False)
        if path20_recheck == 0:
            return (0, True, False)
    if unit_w4c == 0 and not eq41672c_2c:
        return (0, True, False)
    return (None, False, True)


def move_step_tail(struct_eq_pathfirst: bool, path20_after_nonzero: bool,
                    newpath_first_eq_struct: bool, struct_eq_2c_mid: bool,
                    list30stat1_nonzero: bool, pathlist_gt1: bool, check4105ac_ax: int,
                    point_eq_dd93_ax: int, e210_result: int, check40e098_ax: int,
                    list30stat2_nonzero: bool, unit78_val: int, check40e098_2_ax: int,
                    check40e314_ax: int, check40e3f4_ax: int,
                    list30stat2b_nonzero: bool = False, e314_out_nonzero: bool = False) -> tuple[int, bool, bool]:
    """Movement-step tail FUN_40db98 @0x40dc61-0x40df2a (complete return
    contract). Returns (ret_eax, word6_set, word72_set):
    - struct0 != pathnode[0] (@0x40dc66): advance; [unit+0x20] now 0 ->
      (1,True,False); new first != struct0 -> (1,True,False); else fall
      into mid with [unit+0x74/0x78]=0, [unit+0xd4]=state byte.
    - Mid @0x40dd10: bx = (struct0==[unit+0x2c]); FUN_40df4c; list30 stat1:
      ==0 -> de25 block. !=0: bx!=0 -> point check FUN_40f7ec(struct+4,
      local target): ax!=0 -> (0,F,F); ax==0 -> e210 block. bx==0:
      pathlist count<=1 -> (1,True,False) via @0x40dcac; FUN_4105ac==0 ->
      (1,True,False); else point check as above.
    - e210 block: r=[unit+0x7c] FUN_40e210 result; r<=1 or r>2 (unsigned)
      -> de25; r==2: FUN_40e098==0 -> (1,F,True) word[unit+0x72]=1;
      !=0 -> (1,F,F).
    - de25: list stat2 !=0 -> dedc(direct); [unit+0x78]<=0 (signed) or
      FUN_40e098_2==0 -> stat2b recheck @0x40de91 (nonzero -> dedc(direct),
      zero -> e314 path); else timer logic -> (1,F,F).
    - dedc: [esp+8] flag word (init 0; set 1 on direct entry @0x40dedc or
      by FUN_40e314 out-word); FUN_40e314!=0 sets [esp+0xc]=1; final gate
      @0x40df05: bx==0 and [esp+8]!=0 and FUN_40e3f4!=0 also sets
      [esp+0xc]=1; ret [esp+0xc]."""
    def dedc(direct: bool) -> tuple[int, bool, bool]:
        flag_c = check40e314_ax != 0
        esp8 = direct or e314_out_nonzero
        if not struct_eq_2c_mid and esp8 and check40e3f4_ax != 0:
            flag_c = True
        return (1 if flag_c else 0, False, False)

    def de25() -> tuple[int, bool, bool]:
        if list30stat2_nonzero:
            return dedc(True)
        if unit78_val <= 0 or check40e098_2_ax == 0:
            return dedc(list30stat2b_nonzero)
        return (1, False, False)

    def e210_block() -> tuple[int, bool, bool]:
        if e210_result == 2:
            return (1, False, True) if check40e098_ax == 0 else (1, False, False)
        return de25()

    if not struct_eq_pathfirst:
        if not path20_after_nonzero or not newpath_first_eq_struct:
            return (1, True, False)
    if not list30stat1_nonzero:
        return de25()
    if struct_eq_2c_mid:
        if point_eq_dd93_ax != 0:
            return (0, False, False)
        return e210_block()
    if not pathlist_gt1 or check4105ac_ax == 0:
        return (1, True, False)
    if point_eq_dd93_ax != 0:
        return (0, False, False)
    return e210_block()


QUEUE_OP_NODE_SIZE = 0xE   # FUN_44e3b0 alloc size in FUN_40e4d4
QUEUE_OP_CAP = 10          # signed count > 10 -> drop


def queue_op_insert(list_count: int, alloc_ok: bool) -> bool:
    """Queue-op FUN_40e4d4 @0x40e4d4-0x40e50c. Args: eax=list?/edx=list esi,
    ebx=code edi, ecx=callback ebx, stack arg1/arg2 (ret 8). Returns True
    iff a node was inserted: FUN_44e708(list) > 10 (signed jg) -> drop;
    FUN_44e3b0(list, 0xe)==0 -> drop; else FUN_40acf0(node, code, cb, arg2)
    link runs -> True."""
    if list_count > QUEUE_OP_CAP:
        return False
    return alloc_ok


PARTY_MOVE_POINTS = [(0x58, 0x21), (0x5A, 0x1C), (0x59, 0x1B)]
PARTY_MOVE_TIMER_MS = 0x2710  # 10000; FUN_443c5c cb 0x429da8 after the issues


def party_move_sequence() -> list[tuple[int, int, int]]:
    """Party move issuer FUN_429cf4 @0x429cf4-0x429d9b: three times, set
    point via FUN_40f7e4 (x=edx word, y=ebx word) and issue order 6 to
    unit [0x4661b8] (eax=[unit+0x68], ebx=[0x4661c0], ecx=0, arg1=point,
    arg2 flags=1). Then FUN_443c5c registers a 10000ms timer (cb 0x429da8)
    into [0x4661a0]. Returns [(order, x, y), ...]."""
    return [(6, x, y) for (x, y) in PARTY_MOVE_POINTS]


PARTY_SPAWN_PREAMBLE_POINTS = [(0x49, 0x29), (0x49, 0x29), (0x58, 0x1E), (0x58, 0x1E)]
# (template string VA, unit global VA, FUN_4165c0 ebx y-or-None, order-6 points)
PARTY_SPAWNS = [
    (0x460AB4, 0x4661A8, 0x1A, [(0x58, 0x1A), (0x58, 0x1C)]),
    (0x460AFC, 0x4661AC, 0x1E, [(0x58, 0x1E)]),
    (0x460B44, 0x4661B0, 0x1D, [(0x55, 0x1D)]),
    (0x460B8C, 0x4661B4, None, [(0x56, 0x24)]),
    (0x460BD4, 0x4661B8, 0x1F, [(0x5D, 0x1F)]),
]
PARTY_SPAWN_TIMER_MS = 0xBB8  # 3000; FUN_443c5c cb 0x429850 at tail


def party_spawner_sequence(space_found: bool, party_found: bool) -> tuple[bool, list, list, int]:
    """Party spawner FUN_429540 @0x429540-0x42984d. Returns
    (aborted, preamble_points, spawns, timer_ms):
    - Gate: FUN_444af8("space" list)==0 -> abort; FUN_44ee30("theparty")
      found (nonzero) -> abort (@0x42955a/@0x429571 je/jne exit).
    - Else: FUN_42a71c("The Party...", 0x29); [0x4661c0]=FUN_410f40('RM37',0x49);
      FUN_437940(); 4x (FUN_40f7e4 point + FUN_41d874(0xe,0x14)) preamble;
      FUN_404ab0('EX42')/FUN_403ba0/FUN_403b90 optional; globals
      [0x4661a0]=[0x4661a4]=0; point (0x384,0x3c); FUN_4054fc(0,0).
    - 5 spawns via FUN_41451c(scene [0x4635ec], template, ebx=0) stored to
      globals, FUN_4165c0(unit, edx=1, ebx=y) each, then order-6 issues
      (arg1=point, arg2 flags=1, ebx=[0x4661c0]) per PARTY_SPAWNS.
      Spawn 4's FUN_4165c0 ebx is not reloaded in-binary (None/unverified).
    - Tail: FUN_4163f4(unit5, 8); FUN_443c5c(cb 0x429850, 3000ms)."""
    if not space_found or party_found:
        return (True, [], [], 0)
    return (False, list(PARTY_SPAWN_PREAMBLE_POINTS), list(PARTY_SPAWNS), PARTY_SPAWN_TIMER_MS)


UI_PICK_MASKS = [0xFFBF, 1, 0x40, 0x80]  # ebx masks per mode [0x4609ac] 0..3 (FUN_405b78)
UI_SOUND_ERR = 0x16                      # FUN_422988 error sound code used by this handler


def ui_click_handler(flags: int, sel4661f0: int, edi: int, mode: int, pick_ok: bool,
                     f114: int, f118: int, f11c: int, f120: int,
                     c41f348_ax: int, c415430_ax: int, c416cd4_ax: int,
                     c4173a4_ax: int, c425720_ax: int) -> tuple[str, int | None, int]:
    """UI click handler FUN_427af0 @0x427af0-0x427e37 (primary dispatch;
    secondary bit1 pass @0x427e37+ modelled by ui_click_secondary).
    ecx_param = 1 if flags&0xc
    else 4 (@0x427b05). flag128 word = (sel4661f0==0) stored [esp+0x128];
    edi forced 0 unless sel4661f0==1 (@0x427b1b, caller passes sel_obj).
    Returns (action, detail, ecx_param):
    - flags&1==0, or mode>3 (unsigned ja): ('none', None, ecx).
    - FUN_405b78 pick mask UI_PICK_MASKS[mode] fails -> ('sound', 0x16, ecx)
      (mode0 @0x427b80; modes1/2/3 join @0x427d4e).
    - mode1 f118!=0 -> ('call428168', f118, ecx); f118==0 -> sound.
    - mode2 f118!=0 -> ('call4280dc', f118, ecx); f118==0 -> sound.
    - mode3 f114!=0 -> ('call427ee8', f114, ecx); f114==0 -> sound.
    - mode0: f118!=0 -> call428168. f118==0,f11c!=0: FUN_41f348==0 ->
      ('msg', 0x2aff); !=0: edi==0 -> flag128? msg 0x2afe : (4173a4? order5
      : msg 0x2afc); edi!=0: FUN_415430!=0 -> ('order', 5); ==0: FUN_416cd4
      !=0 -> msg 0x2afc else msg 0x2afd. f11c==0: f120==0 -> f114? call427ee8
      : none. f120!=0: edi==0 -> msg 0x2b00; FUN_425720!=0 -> ('order', 8)
      (then sound 6); ==0 -> ('msgobj', None). Msg paths also play sound
      0x16; order paths play sound 5/6 after (documented, not in detail)."""
    ecx = 1 if (flags & 0xC) != 0 else 4
    if (flags & 1) == 0 or mode > 3:
        return ('none', None, ecx)
    if not pick_ok:
        return ('sound', UI_SOUND_ERR, ecx)
    if mode == 1:
        return ('call428168', f118, ecx) if f118 != 0 else ('sound', UI_SOUND_ERR, ecx)
    if mode == 2:
        return ('call4280dc', f118, ecx) if f118 != 0 else ('sound', UI_SOUND_ERR, ecx)
    if mode == 3:
        return ('call427ee8', f114, ecx) if f114 != 0 else ('sound', UI_SOUND_ERR, ecx)
    # mode 0
    if f118 != 0:
        return ('call428168', f118, ecx)
    if f11c != 0:
        if c41f348_ax == 0:
            return ('msg', 0x2AFF, ecx)
        if edi == 0:
            if sel4661f0 == 0:
                return ('msg', 0x2AFE, ecx)
            return ('order', 5, ecx) if c4173a4_ax != 0 else ('msg', 0x2AFC, ecx)
        if c415430_ax != 0:
            return ('order', 5, ecx)
        return ('msg', 0x2AFC, ecx) if c416cd4_ax != 0 else ('msg', 0x2AFD, ecx)
    if f120 == 0:
        return ('call427ee8', f114, ecx) if f114 != 0 else ('none', None, ecx)
    if edi == 0:
        return ('msg', 0x2B00, ecx)
    return ('order', 8, ecx) if c425720_ax != 0 else ('msgobj', None, ecx)


def ui_click_secondary(flags: int, mode: int, pick_ok: bool,
                       f104: int, f108: int, f10c: int) -> tuple[str, int | None, int]:
    """UI handler secondary pass FUN_427af0 @0x427e37-0x427eca plus mode
    reset @0x427eca. Returns (action, detail, mode_out) where mode_out is
    ALWAYS 0 (handler ends with [0x4609ac]=0 if nonzero — @0x427ed3-0x427ed5,
    store skipped only when already 0):
    - flags&2==0 (@0x427e37) -> ('none', None, 0).
    - mode!=0 (@0x427e45) -> none.
    - Repick FUN_405b78(esi, esp+0x100, mask 0xffbf) fails -> none.
    - f104!=0: FUN_427368() then FUN_42a868(f104, edx=1, ebx=0)
      -> ('call42a868', f104, 0).
    - elif f108!=0: FUN_427368() then FUN_42a79c(f108, edx=1)
      (ebx NOT set here; its value is the repick-clobbered leftover —
      FUN_405b78 writes ebx and never restores it — UNVERIFIED)
      -> ('call42a79c', f108, 0).
    - elif f10c!=0: FUN_427368() then FUN_42a7d8(f10c) with NO edx/ebx
      setup in-binary (both are post-repick leftovers — UNVERIFIED)
      -> ('call42a7d8', f10c, 0).
    - else none."""
    if (flags & 2) == 0 or mode != 0 or not pick_ok:
        return ('none', None, 0)
    if f104 != 0:
        return ('call42a868', f104, 0)
    if f108 != 0:
        return ('call42a79c', f108, 0)
    if f10c != 0:
        return ('call42a7d8', f10c, 0)
    return ('none', None, 0)


def pick_resolve(mask: int, buf0: int, pred_a: bool, pred_b: bool, pred_c: bool,
                 hit41672c_nonzero: bool, buf0_after20: int, hit20_nonzero: bool,
                 buf0_after10: int, hit10_nonzero: bool, id10_nonzero: bool,
                 lookup_nonzero: bool, c4112a4_nonzero: bool,
                 c4112ac_nonzero: bool, c4231e4_nonzero: bool) -> tuple[bool, int | None]:
    """Pick helper FUN_405b78 @0x405b78-0x405dc9 resolution. Returns
    (ret_nonzero, fill_offset_or_None) for the out-struct (0x14B, zeroed):
    - Main chain runs only if mask&0x4f != 0 (ah = low byte of mask at
      [esp+0x14], @0x405bcd mov ah,[esp+0x14] + @0x405bd3 test ah,0x4f);
      then FUN_4179e0 fills local buf (buf0=[esp]) and signed-range
      0<=buf0<0x7fffffff required (@0x405c08-0x405c16). Mask 0xffbf/0x40
      shortcut-accepts (@0x405c20). Else predicate ladder with idealized
      A=FUN_415258(ecx), B=FUN_41725c(ecx), C=FUN_415424(ecx) (each called
      repeatedly, assumed stable): accept iff
      (mask&8 and C) or (B and ((A and mask&1) or (not A and mask&2)))
      — derived branch-by-branch @0x405c35-0x405cb1.
      On accept: edi=2, limit([esp+0xc])=buf0, esi=FUN_41672c result.
    - mask&0x20 block (@0x405cc8): FUN_41c78c refills buf; if
      0<=buf0_after20<limit (signed): edi=1, limit=buf0_after20,
      esi=FUN_41ccac result.
    - mask&0x10 block (@0x405cfb): FUN_423c7c refills buf,
      id10=[esp+0x18]; if 0<=buf0_after10<limit: edi=4,
      esi=FUN_423f60 result (limit unchanged).
    - edi==2 and B and FUN_4112a4(esi)!=0 -> clear (edi=0, esi=0) @0x405d2a.
    - esi!=0 and FUN_4112ac(esi)==0: keep only if edi==4 and id10!=0 and
      FUN_4231e4!=0, else clear @0x405d4b.
    - field0 = esi if esi!=0 else FUN_40fcd8(local point) (lookup_nonzero);
      field0!=0 and edi==0 -> edi=3 (@0x405d91). JT @0x405b64:
      kind0 -> ret 0; kind1 -> fill +8; kind2 -> fill +4; kind3 -> ret
      struct (no fill); kind4 -> fill +0xc."""
    edi = 0
    esi_nz = False
    limit = 0x7FFFFFFF
    if (mask & 0x4F) != 0:
        inrange = 0 <= buf0 < 0x7FFFFFFF
        if inrange and (mask in (0xFFBF, 0x40) or
                        ((mask & 8) and pred_c) or
                        (pred_b and ((pred_a and (mask & 1)) or (not pred_a and (mask & 2))))):
            edi = 2
            limit = buf0
            esi_nz = hit41672c_nonzero
    if mask & 0x20:
        if 0 <= buf0_after20 < limit:
            edi = 1
            limit = buf0_after20
            esi_nz = hit20_nonzero
    if mask & 0x10:
        if 0 <= buf0_after10 < limit:
            edi = 4
            esi_nz = hit10_nonzero
    if edi == 2 and pred_b and c4112a4_nonzero:
        edi = 0
        esi_nz = False
    if esi_nz and not c4112ac_nonzero:
        if not (edi == 4 and id10_nonzero and c4231e4_nonzero):
            edi = 0
            esi_nz = False
    field0_nz = esi_nz or lookup_nonzero
    if field0_nz and edi == 0:
        edi = 3
    if edi == 0:
        return (False, None)
    return (True, {1: 8, 2: 4, 3: None, 4: 12}[edi])


from typing import NamedTuple


class PickCandidate(NamedTuple):
    obj: int
    kind_cc: int        # word[obj+0xcc]
    e6: int             # dword[obj+0xe6] (signed)
    w74: int            # word[obj+0x74]
    e2: int             # dword[obj+0xe2]
    w116: int           # word[obj+0x116]
    d10e: int           # dword[obj+0x10e]
    c41f3c0_ax: int     # FUN_41f3c0(obj) result word
    c415694_ax: int     # FUN_415694(obj) result word
    dist417b38: int     # FUN_417b38(obj, point) signed distance result


def pick_fill_candidate_ok(cand: PickCandidate, mask45_word: int,
                           mask40_word: int, mode4609ac: int) -> bool:
    """Per-candidate eligibility in FUN_4179e0 @0x4179e0-0x417b1b.
    dx = ([obj+0xe6] <= 0 signed, setle @0x417a22). Branch1 (w74==1 and
    FUN_41f3c0!=0): skip if e2!=0 or w116!=0; accept-check directly if
    dx==0, else requires mask45_word!=0. Branch2 (else): skip if
    d10e!=0/e2!=0/w116!=0; skip if dx!=0 and mask45_word==0; if w74==1
    (41f3c0==0 path): dx!=0 requires kind in [6,11) signed
    ([esp+0xc] @0x417a3e) and mode4609ac==1 ([0x4609ac] @0x417ae8).
    Then @0x417af1: mask40_word!=0 requires FUN_415694(obj)!=0.
    (Branch1 never reaches the 415694 gate.)"""
    dx = cand.e6 <= 0
    if cand.w74 == 1 and cand.c41f3c0_ax != 0:
        if cand.e2 != 0 or cand.w116 != 0:
            return False
        return (not dx) or mask45_word != 0
    if cand.d10e != 0 or cand.e2 != 0 or cand.w116 != 0:
        return False
    if dx and mask45_word == 0:
        return False
    if cand.w74 == 1 and dx:
        if not (6 <= cand.kind_cc < 11):
            return False
        if mode4609ac != 1:
            return False
    if mask40_word != 0 and cand.c415694_ax == 0:
        return False
    return True


def pick_fill_scan(cands: list, mask45_word: int, mask40_word: int,
                   mode4609ac: int) -> tuple[int, int]:
    """FUN_4179e0 list scan @0x417a04-0x417b2f over [0x4644d4] nodes
    {obj@0,next@4}. best_dist init 0x7fffffff; eligible candidate with
    0<=dist<best (signed jl/jge @0x417b10-0x417b14) becomes best.
    Returns (best_dist_written_to_caller_buf, best_obj_returned);
    no winner -> (0x7fffffff, 0)."""
    best, best_obj = 0x7FFFFFFF, 0
    for c in cands:
        if not pick_fill_candidate_ok(c, mask45_word, mask40_word, mode4609ac):
            continue
        d = c.dist417b38
        if d >= 0 and d < best:
            best, best_obj = d, c.obj
    return (best, best_obj)


def _sar16(v: int) -> int:
    """Arithmetic >>16 of a 32-bit value (sar edx,0x10 idioms)."""
    v &= 0xFFFFFFFF
    return (v - 0x100000000 if v >= 0x80000000 else v) >> 16


def _movsx16(v: int) -> int:
    """Sign-extend low 16 bits (movsx ebx,dx idioms)."""
    v &= 0xFFFF
    return v - 0x10000 if v >= 0x8000 else v


def _trunc_div(num: int, den: int) -> int:
    q = abs(num) // den
    return -q if num < 0 else q


def pick_distance_parts(obj_ba: int, obj_b8: int, frame10: int, frame0e: int,
                        gate446880_ax: int, gate44b1f8_ax: int, dist44aefc: int) -> tuple[int, int, int, int, int]:
    """FUN_417b38 distance core @0x417b38-0x417c0f. obj_ba/obj_b8 =
    dwords [obj+0xba]/[obj+0xb8]; frame10/frame0e = the two frame
    dwords read at the sar16 sites (effective offsets F+0x10 and
    F+0xe of the FUN_4466cc-filled local struct; the @0x417b6f
    [esp+0x14] post-push read and @0x417be9 [esp+0x10] read after
    FUN_44b0b0's ret $4 are THE SAME slot F+0x10). Returns
    (bx, dx, bx2, edx2, ret):
    - t1=sar16(ba); a1 = magic: lea 4*t1, sub t1 (3*t1), sar31/shl2/sbb
      correction, sar 2 == trunc0(3*t1/4) (@0x417b59-0x417b6c).
    - bx = movsx16(sar16(frame10) - a1) (@0x417b6f-0x417b81).
    - a2 = t3 magic: eax=sar16(b8); edx=eax>>31; eax-=edx; sar1 ==
      trunc0(sar16(b8)/2) (@0x417b84-0x417b8d).
    - dx = movsx16(sar16(frame0e) - a2) (@0x417b8f-0x417b9c); these feed
      FUN_44b0b0 (UNVERIFIED).
    - bx2 = sar16(frame10) - trunc0(sar16(ba)/2) (full dword sub
      @0x417be9-0x417bf4); edx2 = sar16(frame0e) (@0x417bf0-0x417bfa);
      these feed second FUN_44add0 (UNVERIFIED).
    - ret = -1 if FUN_446880([obj+4]) ax==0 (@0x417bac) or
      FUN_44b1f8 ax==0 (@0x417bba); else FUN_44aefc result (UNVERIFIED
      callee semantics)."""
    t1 = _sar16(obj_ba)
    a1 = _trunc_div(3 * t1, 4)
    bx = _movsx16(_sar16(frame10) - a1)
    a2 = _trunc_div(_sar16(obj_b8), 2)
    dx = _movsx16(_sar16(frame0e) - a2)
    bx2 = _sar16(frame10) - _trunc_div(t1, 2)
    ret = -1 if (gate446880_ax == 0 or gate44b1f8_ax == 0) else dist44aefc
    return (bx, dx, bx2, _sar16(frame0e), ret)


def point_copy_at8(src_w0: int, src_w1: int) -> tuple[int, int]:
    """Point copy FUN_4466cc @0x4466cc + FUN_44ae08 @0x44ae08: copies the
    4 bytes at src+8 (two words w0,w1) to out struct start via movsd
    (ecx=4 -> 1 dword + 0 tail bytes). Returns (frame10_dword,
    sar16_frame0e) as later read by FUN_417b38's distance core:
    frame10 = w0 | w1<<16 (sar16 = sext(w1)); the F+0xe dword's high
    half is w0, so sar16(frame0e) = sext(w0) regardless of the two
    preceding garbage bytes."""
    frame10 = ((src_w1 & 0xFFFF) << 16) | (src_w0 & 0xFFFF)
    return (frame10, _movsx16(src_w0))


def point_words_equal(p: tuple[int, int], q: tuple[int, int]) -> bool:
    """Point equality FUN_44ae30 @0x44ae30: word0 equal and word1 equal
    (both cmp jne -> 0; fallthrough -> 1). Null args take the
    error-handler path @0x453ff7 (UNVERIFIED, not modelled)."""
    return (p[0] & 0xFFFF) == (q[0] & 0xFFFF) and (p[1] & 0xFFFF) == (q[1] & 0xFFFF)


def pack4_words(dx: int, bx: int, cx: int, stackval: int) -> tuple[int, int, int, int]:
    """FUN_44b0b0 @0x44b0b0: stores low words in order dx,bx,cx,stack-arg
    (@0x44b0bb edx=[esp+4] stack dword, low word stored), ret 4.
    Returns the four stored words (unsigned 16-bit each)."""
    return (dx & 0xFFFF, bx & 0xFFFF, cx & 0xFFFF, stackval & 0xFFFF)


def copy8_words(src: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """FUN_44b0c8 @0x44b0c8: memcpy idiom with ecx=8 (2 dwords, tail 0).
    Returns src words unchanged (dst-ptr return not modelled)."""
    return tuple(w & 0xFFFF for w in src)


SPRT_NODE_DEFAULT_448114 = 0x448114
SPRT_NODE_DEFAULT_445234 = 0x445234
SPRT_NODE_MAGIC = 0x78AE


def sprt_lookup_pack(found: bool, out_present: bool, src_dword0: int,
                     entry_word8: int) -> dict:
    """FUN_445244 sprt lookup head (slice 193): finds type 'sprt'
    (0x74727073 @0x44525c) by key dx in FUN_44334c; miss (@0x44526e)
    returns 0. On hit, packs a header via FUN_44b0b0 from the out
    struct (ebx entry, @0x445278) when present else the found entry
    (@0x44528a): dx = movswl word0 of src dword0, bx = dword0 sar
    $16 (@0x4452a2 arithmetic), cx=1, stack=1. The third builder
    argument pushed afterwards is word[entry+8] &0xffff (@0x4452ae).
    Returns {"pack": (dx,bx,cx,stack) masked words, "pack_dx":
    sign-extended dx, "arg3": entry_word8 &0xffff} or {"pack": None}
    on miss (result 0, no pack)."""
    if not found:
        return {"pack": None}
    dword0 = src_dword0 & 0xFFFFFFFF
    word0 = dword0 & 0xFFFF
    dx_signed = word0 - 0x10000 if word0 & 0x8000 else word0
    bx_signed = ((dword0 - 0x100000000 if dword0 & 0x80000000 else dword0)
                 >> 16)
    pack = pack4_words(dx_signed, bx_signed, 1, 1)
    return {"pack": pack, "pack_dx": dx_signed,
            "arg3": entry_word8 & 0xFFFF}


def sprt_node_fields(pool_ok: bool, arg1: int, arg2: int, arg3: int,
                     entry_word4: int, packed_word1: int,
                     has_handle: bool, register_ok: bool) -> dict:
    """FUN_4450ac node-builder decisions (slice 193), a 0xf8 pool
    node (pool @0x471670 via FUN_44e3b0 @0x4450bd; alloc fail ->
    delay ret 0 @0x4450c6). Field writes on success:
    +0x1a = arg2 or 0x448114 when arg2==0 (@0x4450ec-0x4450fd);
    arg3 bit2 (@0x445100): set -> +0x16 = entry_word4 and
    +0x14 = entry_word4 - packed_word1 (word[edi+2] @0x44510b),
    clear -> +0x16 = 0 and +0x14 = entry_word4; +0x18 = arg3 low
    word (@0x44511d); +0x34 = arg1 or 0x445234 (@0x445121-0x44513a);
    +0x48 = 1 iff arg3 bit1 (@0x44513d); +0xf4 = 0x78ae
    (@0x445148). Registration FUN_445a70 runs only when the
    handle (edx->ebp) is nonzero (@0x445156); nonzero return ->
    result 0 (@0x445173). FUN_44668c always runs next; FUN_44671c
    runs iff arg3 bit2 clear (@0x44518a). Returns {"result": 0} on
    pool/register failure, else {"result": "node", "f1a", "f14",
    "f16", "f18", "f34", "f48", "f0xf4", "registered",
    "init44668c", "init44671c"} (word writes u16-masked; f34 is a
    dword pointer-or-default)."""
    if not pool_ok:
        return {"result": 0, "delay": True}
    if has_handle and not register_ok:
        return {"result": 0}
    cx = entry_word4 & 0xFFFF
    if arg3 & 0x4:
        f16 = cx
        f14 = (cx - (packed_word1 & 0xFFFF)) & 0xFFFF
    else:
        f16 = 0
        f14 = cx
    return {
        "result": "node",
        "f1a": arg2 if arg2 != 0 else SPRT_NODE_DEFAULT_448114,
        "f14": f14,
        "f16": f16,
        "f18": arg3 & 0xFFFF,
        "f34": arg1 if arg1 != 0 else SPRT_NODE_DEFAULT_445234,
        "f48": 1 if arg3 & 0x2 else 0,
        "f0xf4": SPRT_NODE_MAGIC,
        "registered": bool(has_handle),
        "init44668c": True,
        "init44671c": not (arg3 & 0x4),
    }


def point_add2(w0: int, w1: int, dx: int, bx: int) -> tuple[int, int]:
    """FUN_44b0f0 @0x44b0f0: cx=word0+edx, si=word1+ebx (32-bit adds),
    store low words back. 16-bit wrap semantics."""
    return ((w0 + dx) & 0xFFFF, (w1 + bx) & 0xFFFF)


def rect_inset4(w: tuple[int, int, int, int], dx: int, bx: int) -> tuple[int, int, int, int]:
    """FUN_44b108 @0x44b108: w0+=dx, w1+=bx, w2-=2*dx, w3-=2*bx (all
    16-bit stores; adds are full-register then truncated)."""
    return ((w[0] + dx) & 0xFFFF, (w[1] + bx) & 0xFFFF,
            (w[2] - 2 * dx) & 0xFFFF, (w[3] - 2 * bx) & 0xFFFF)


def point_build2(edx: int, ebx: int) -> tuple[int, int]:
    """FUN_44add0 @0x44add0: [dst+2]=bx low word (stored first), [dst]=
    dx low word; eax=dst returned; dst==0 -> error FUN_453ff7
    (UNVERIFIED). Returns (word0, word1) unsigned low-16 values."""
    return (edx & 0xFFFF, ebx & 0xFFFF)


def _sext16(w: int) -> int:
    w &= 0xFFFF
    return w - 0x10000 if w >= 0x8000 else w


def point_distance(p: tuple[int, int], q: tuple[int, int]) -> int | None:
    """FUN_44aefc @0x44aefc-0x44afe3: validates all four words
    (movsx/cmp 0xffff8000 jle err; cmp word,0x7fff jl ok) — valid iff
    -32767 <= sext(word) <= 32766, else error-path (FUN_453ff7,
    modelled None). dx = sext(p0)-sext(q0); dy = sext(p1)-sext(q1)
    (sar16 of packed dwords); sum = dx*dx+dy*dy wrapped to signed
    32-bit; fild/fsqrt, FUN_451dfa sets RC=truncate + frndint,
    fistp -> trunc(sqrt(sum)). Negative wrapped sum -> fsqrt NaN ->
    fistp indefinite -> low dword 0."""
    for w in (p[0], p[1], q[0], q[1]):
        if not (-32767 <= _sext16(w) <= 32766):
            return None
    dx = _sext16(p[0]) - _sext16(q[0])
    dy = _sext16(p[1]) - _sext16(q[1])
    s = (dx * dx + dy * dy) & 0xFFFFFFFF
    if s >= 0x80000000:
        return 0
    return int(math.isqrt(s))


def gate446880(w48: int, w68: int) -> int:
    """FUN_446880 @0x446680: returns 1 iff word[obj+0x48]==0 and
    word[obj+0x68]!=0 (cmp/jne + cmp/je to the 0 exit), else 0.
    (Word compares: low 16 bits.)"""
    return 1 if (w48 & 0xFFFF) == 0 and (w68 & 0xFFFF) != 0 else 0


def point_in_rect(rect: tuple[int, int, int, int], point: tuple[int, int]) -> bool:
    """FUN_44b1f8 @0x44b1f8: strict point-in-rect with signed-word
    compares. rect words (x,y,w,h): px>=x (jl fail), px<x+w
    (jge fail), py>=y (jl fail), py<y+h (jge fail), all on
    sign-extended words; sums are full-register adds of the
    sign-extended values. Returns True iff inside."""
    px, py = _sext16(point[0]), _sext16(point[1])
    x, y, w, h = (_sext16(rect[0]), _sext16(rect[1]),
                  _sext16(rect[2]), _sext16(rect[3]))
    return x <= px < x + w and y <= py < y + h


LIST_NODE_SIZE = 0xC        # chunk alloc size in FUN_44e3b0 (12B nodes)
LIST_CLEAR_CB = 0x44E66C    # callback FUN_44e670 selects when flags&4


def list_count(hdr_count: int) -> int:
    """FUN_44e708 @0x44e708: returns dword[list+0x10] (element count)."""
    return hdr_count


def list_is_empty(hdr_count: int) -> bool:
    """FUN_44e70c @0x44e70c: sete on count==0."""
    return hdr_count == 0


def list_clear_cb(flags_byte: int) -> int:
    """FUN_44e670 @0x44e670: callback = LIST_CLEAR_CB if flags&4 else 0,
    passed to the FUN_44e688 walk (per-node: cb([node]) if cb!=0)."""
    return LIST_CLEAR_CB if (flags_byte & 4) else 0


def list_node_alloc(chunk_ok: bool, size_zero: bool, data_ok: bool) -> tuple[bool, bool, bool]:
    """FUN_44e3b0 @0x44e3b0 decision core (list header: head@+8, tail@+0xc,
    count@+0x10; node 12B {data@0,next@4,prev@8}). Returns
    (ret_nonzero, count_incremented_net, removed_on_data_fail):
    - Chunk alloc (12B via pool FUN_44e640(global [0x472690]) or
      FUN_44dc20(0xc)) fails -> (False, False, False) ret 0.
    - Link (head path [chunk+8]=0 / append [oldtail+4]=chunk,
      [chunk+8]=oldtail), tail=chunk, [chunk+4]=0, count++.
    - size==0: [chunk]=0 stored, ret chunk -> (True, True, False).
    - size!=0: [list+4]=size; data alloc flags&1 ? FUN_44eb8c(size) :
      FUN_44dc6c(1,size); [chunk]=data; data==0 -> FUN_44e5a4 unlink,
      ret 0 -> (False, False, True); ok -> (True, True, False)."""
    if not chunk_ok:
        return (False, False, False)
    if size_zero:
        return (True, True, False)
    if not data_ok:
        return (False, False, True)
    return (True, True, False)


def list_clear_final_state() -> tuple[int, int, int, int]:
    """FUN_44e688 epilogue @0x44e6e5: tail=0, count=0, head=tail,
    ret 1. Returns (head, tail, count, ret)."""
    return (0, 0, 0, 1)


def list_unlink(count: int, prev_nonzero: bool, next_nonzero: bool,
                flags_byte: int) -> tuple[int, bool, bool, str, int]:
    """FUN_44e5a4 unlink @0x44e5a4-0x44e63f (list=ecx, node=ebx;
    prev=[node+8], next=[node+4]). Returns (ret, head_set_from_next,
    tail_set_from_prev, disposal, count_delta):
    - Guards: count==0 -> ret 0 no-op. prev==0 and next==0 and
      count>1 (unsigned jbe @0x44e5c1 falls through to ret0) -> ret 0.
      (count==1 sole node proceeds.)
    - Relink: prev==0 -> head=next; else [prev+4]=next. next==0 ->
      tail=prev; else [next+8]=prev.
    - Disposal of [node]: flags&1 -> pool-append to 0x462354 storing
      [node]-4 ('pool'); elif flags&4 -> skip ('skip'); else free via
      FUN_44dc8c ('free'). Node zeroed, pool-returned FUN_44e570,
      count--, ret 1."""
    if count == 0:
        return (0, False, False, 'none', 0)
    if not prev_nonzero and not next_nonzero and count > 1:
        return (0, False, False, 'none', 0)
    disposal = 'pool' if (flags_byte & 1) else ('skip' if (flags_byte & 4) else 'free')
    return (1, not prev_nonzero, not next_nonzero, disposal, -1)


def pathfind_410a08(first_eq: bool, eq_append_ok: bool, search_ok: bool,
                    steps: list, walk_ok: bool, final_ok: bool) -> tuple[int, bool, bool]:
    """Pathfind FUN_410a08 @0x410a08-0x410bb6 decision core. Returns
    (ret_eax, delay_called, cleanup4106f8_called):
    - [struct0]==[target0] (@0x410a1d): FUN_44e670 clear; FUN_44e2f4
      append: ok -> (1,F,F); fail -> FUN_44abe0(0x2710) delay, (0,T,F).
    - Else: clear word+0xa4 over [0x464484] walk; FUN_410670 search:
      fail -> delay (0,T,F).
    - Frontier loop (FUN_41099c/FUN_410754): steps items 'sentinel'
      (cost==0x7fffffff) -> FUN_4106f8 cleanup, (0,F,T); 'zero'
      (node ax==0) -> cleanup (0,F,T); 'ge' (cost>=best signed) ->
      walk phase; 'ok' -> expand, continue. Steps exhausted without
      'ge' -> cleanup (0,F,T) (assumption, see TRIAGE).
    - Walk @0x410b2c ([esi+6] appends @0x410b38, follow [esi+0xe]):
      any fail -> delay (0,T,F); reaches target -> final append:
      fail -> delay (0,T,F); ok -> FUN_4106f8(esi) cleanup, (1,F,T)."""
    if first_eq:
        return (1, False, False) if eq_append_ok else (0, True, False)
    if not search_ok:
        return (0, True, False)
    for s in steps:
        if s == 'ok':
            continue
        if s == 'ge':
            break
        return (0, False, True)   # 'sentinel' / 'zero' / unknown: cleanup-ret0
    else:
        return (0, False, True)
    if not walk_ok:
        return (0, True, False)
    if not final_ok:
        return (0, True, False)
    return (1, False, True)


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v & 0x80000000 else v


def frontier_select_41099c(node, best: int) -> tuple:
    """FUN_41099c frontier selection (slice 196). Node shape:
    (cost_u32, state_u16, visited_a4, children) with children
    the 8 slots +0x12..+0x2e (loop node+0x12..node+0x20 end at
    @0x4109e0-0x4109fe over 4-byte slots; node alloc 0x32
    @0x41067d, slot search cmp $8 @0x4106c1) — any tuple length
    is walked in order.
    Mirrors the recursion: state==0 and signed(cost) < signed
    (*best): visited_a4 -> node state := 1 (reported in marks),
    return None; else *best := cost, return node. state==0 and
    cost >= best (signed) -> None. state!=0 -> recurse children
    in slot order (None skipped), threading best; LAST nonzero
    child result wins (esi overwritten @0x4109f7). Returns
    (selected_node_or_None, new_best_u32, marks_tuple)."""
    if node is None:
        return (None, best & 0xFFFFFFFF, ())
    cost, state, visited, children = node
    best_u = best & 0xFFFFFFFF
    if state == 0:
        if _s32(cost) < _s32(best_u):
            if visited:
                return (None, best_u, (node,))
            return (node, cost & 0xFFFFFFFF, ())
        return (None, best_u, ())
    result = None
    marks: tuple = ()
    for ch in children:
        if ch is None:
            continue
        r, best_u, m = frontier_select_41099c(ch, best_u)
        marks += m
        if r is not None:
            result = r
    return (result, best_u, marks)


def pathfind_walk_points(chain: list, target_point: int,
                         fail_at=None) -> tuple[list, bool]:
    """FUN_410a08 walk phase appends @0x410b2c-0x410b83 (slice
    196): from the selected node, appends dword[node+6] then
    follows dword[node+0xe] parent until the root; then appends
    the target dword once (@0x410b71). chain = those node
    dwords in walk order (root excluded). fail_at = 0-based
    index into chain+[target] whose FUN_44e2f4 append fails:
    walk stops, (points_before_fail, False) — caller delays
    and returns 0. Success -> (all points, True)."""
    seq = list(chain) + [target_point]
    if fail_at is not None and fail_at < len(seq):
        return (seq[:fail_at], False)
    return (seq, True)


SEARCH_NODE_SIZE = 0x32


def search_node_create_410670(alloc_ok: bool, has_parent: bool,
                              parent_cost: int, parent_slots: tuple,
                              point: int, graphnode_a0: int,
                              cost_add: int) -> dict:
    """FUN_410670 search-node creation (slice 197): allocates
    0x32 bytes (fail -> delay ret 0 @0x410692). If parent:
    scans parent child slots +0x12+i*4 for i in 0..7 (signed
    cmp $8 @0x4106c1) and stores the new node in the first
    empty slot (@0x4106b8); all full -> no store (orphan node
    still returned). Cost = cost_add + (parent cost if parent
    else 0) (@0x4106ce-4106e9, 32-bit wrap). Field writes:
    +4 word state=0 (@0x4106d8), +0xe parent (@0x4106de),
    +0xa graphnode_a0 (@0x4106e3), +0 cost, +6 point.
    Returns {"ok", "delay", "slot"|None, "cost", "fields"}."""
    if not alloc_ok:
        return {"ok": False, "delay": True}
    slot = None
    if has_parent:
        for i in range(8):
            if i >= len(parent_slots) or not parent_slots[i]:
                slot = i
                break
    cost = (cost_add + (parent_cost if has_parent else 0)) & 0xFFFFFFFF
    return {"ok": True, "delay": False, "slot": slot, "cost": cost,
            "fields": {"f04_state": 0,
                       "f0e_parent": True if has_parent else None,
                       "f0a_graph": graphnode_a0,
                       "f06_point": point}}


def search_node_cleanup_4106f8(has_parent: bool, slot_of_node) -> dict:
    """FUN_4106f8 cleanup decision (slice 197): children are
    freed recursively first (@0x410704-41070d); then parent
    unlink scans parent slots i=0..7 for this node (cmp $8
    @0x41073a): found -> slot := 0 and node freed (@0x41072d-
    410748); not found in 8 -> node NOT freed (leak, ret
    @0x41074d). No parent -> freed directly (@0x410746).
    slot_of_node: index in parent slots or None when absent
    (ignored when has_parent is False)."""
    if not has_parent:
        return {"unlink_slot": None, "freed": True}
    if slot_of_node is None:
        return {"unlink_slot": None, "freed": False}
    return {"unlink_slot": slot_of_node, "freed": True}


def point_words_dist2_40f850(a: tuple, b: tuple) -> int:
    """FUN_40f850 squared point distance (slice 198): dx =
    u16(a.x)-u16(b.x), dy = u16(a.y)-u16(b.y) (zero-extended
    word loads @0x40f856-0x40f86d), sum of 32-bit wrapped
    squares returned as signed i32 (@0x40f874). a/b are
    (x, y) word pairs."""
    dx = (a[0] & 0xFFFF) - (b[0] & 0xFFFF)
    dy = (a[1] & 0xFFFF) - (b[1] & 0xFFFF)
    s = (dx * dx + dy * dy) & 0xFFFFFFFF
    return s - 0x100000000 if s & 0x80000000 else s


def point_words_dist_40f80c(a: tuple, b: tuple) -> int:
    """FUN_40f80c Euclidean point distance (slice 198): same
    wrapped sum as FUN_40f850, then fild (signed) fsqrt
    fistpll (@0x40f839-0x40f844) — trunc toward zero of the
    double sqrt; wrapped-negative sums sqrt to NaN whose
    fistpll low dword is 0. Returns truncated int sqrt."""
    dx = (a[0] & 0xFFFF) - (b[0] & 0xFFFF)
    dy = (a[1] & 0xFFFF) - (b[1] & 0xFFFF)
    s = (dx * dx + dy * dy) & 0xFFFFFFFF
    if s & 0x80000000:
        return 0
    return math.isqrt(s)


def pathfind_expand_child_cost(d1: int, scorer: int = 0, d2: int = 0,
                               d3=None) -> int:
    """FUN_410754 expansion child-cost assembly (slice 198):
    ebp = (FUN_40f80c(d1)+1)*100 (@0x410844-41084a inc/imul
    $0x64); variant A adds FUN_403a54 scorer (@0x41088c), both
    add (FUN_40f80c(d2)+1)*100 (@0x4108b9/4108ea), then
    +0x28a (@0x4108f3 add $0x28a) and ebp += eax
    (@0x4108f8); optional extra (FUN_40f80c(d3)+1)*100 when
    the link point equals the saved struct point (@0x410904-
    41091c). d1/d2/d3 are FUN_40f80c results (seams).
    32-bit wrap on the total."""
    total = (d1 + 1) * 100 + scorer + (d2 + 1) * 100 + 0x28A
    if d3 is not None:
        total += (d3 + 1) * 100
    return total & 0xFFFFFFFF


def expand_start_410754(links_present: bool) -> bool:
    """FUN_410754 expansion entry (slice 199): unconditionally
    sets node word+4 (state) := 1 (@0x41076a) and
    graphnode word+0xa4 := 1 (@0x410770-410773, graphnode =
    dword[node+6]); then links = dword[graphnode+0x44]
    (@0x410780): null -> return (@0x410789 je 0x410993).
    Returns True when the neighbor loop runs."""
    return bool(links_present)


def expand_neighbor_decision(*, nbr: int, node_a0: int,
                             relation_bypass_point: int,
                             relation_ok: bool,
                             nbr_list_empty: bool,
                             first_visited: bool,
                             first_is_target: bool,
                             link_point: int, goal_point: int,
                             d1: int, scorer: int, d2: int, d3,
                             out_best: int) -> dict:
    """One FUN_410754 neighbor iteration (slice 199), in binary
    order: parent-point skip (nbr == node+0xa @0x4107ae) ->
    relation skip (nbr != relation_bypass_point and
    FUN_403a4c == 0 @0x4107b7-4107cd) -> nbr edge-list
    dword[nbr+0xc] null skip (@0x410858) -> first-entry
    graphnode visited (+0xa4 != 0 @0x410868-410876) skip ->
    child creation. Scorer (FUN_403a54) applies only in the
    target variant (entry graphnode [node+6] == target struct
    dword @0x410884 — first_is_target is that cmp's result).
    Child cost via pathfind_expand_child_cost
    (d3 term iff link_point == goal_point @0x410904). Goal
    update iff link_point == goal_point and signed(child
    cost) < signed(out_best) (@0x410957-410965); on update the
    child is also stored into the current link slot
    (@0x41096b, documented side effect).
    Returns {"action", "reason"?,"cost"?, "goal_update",
    "new_out_best"}."""
    if nbr == node_a0:
        return {"action": "skip", "reason": "parent_point",
                "goal_update": False, "new_out_best": out_best}
    if nbr != relation_bypass_point and not relation_ok:
        return {"action": "skip", "reason": "relation",
                "goal_update": False, "new_out_best": out_best}
    if nbr_list_empty:
        return {"action": "skip", "reason": "no_list",
                "goal_update": False, "new_out_best": out_best}
    if first_visited:
        return {"action": "skip", "reason": "visited",
                "goal_update": False, "new_out_best": out_best}
    cost = pathfind_expand_child_cost(
        d1, scorer if first_is_target else 0, d2,
        d3 if link_point == goal_point else None)
    goal_update = (link_point == goal_point
                   and _s32(cost) < _s32(out_best))
    return {"action": "child", "cost": cost,
            "goal_update": goal_update,
            "new_out_best": cost if goal_update else out_best}


def find_unit_40fc90(conds: list) -> int | None:
    """FUN_40fc90 master-list find (slice 200): walks the
    [0x464484] wrapper list ([wrap]=unit, [wrap+4]=next); first
    unit where FUN_44b1f8(unit+0x2c, query) != 0 (@0x40fca7,
    je-next @0x40fcaf) AND FUN_4520b8(unit @0x24 field, query2)
    != 0 (@0x40fcb6, je-next @0x40fcbb) is returned; else 0.
    conds[i] = (c1_nonzero, c2_nonzero) seam booleans per unit
    in list order. Returns first matching index or None."""
    for i, (c1, c2) in enumerate(conds):
        if c1 and c2:
            return i
    return None


def collect_unit_40fcd8(units: list) -> tuple:
    """FUN_40fcd8 two-pass collect (slice 200). units[i] =
    (aa_word, a8_word, ok_40fbe0, ok_40fbc0, value_28) seams.
    Pass 1 (@0x40fcf0): aa==0 (cmpw @0x40fcf2) and a8!=0
    (getter FUN_4112b4 @0x40fcfe) and FUN_40fbe0 != 0
    (@0x40fd0c) -> out value_28 (@0x40fd19), return unit.
    Pass 2 (@0x40fd29): NOT (aa==0 and a8!=0) and FUN_40fbc0
    != 0 (@0x40fd4f) -> return unit, out stays 0.
    Returns ((index|None), out_value); exhausted -> (None, 0)
    (@0x40fd67 ret 0)."""
    for i, (aa, a8, ok1, _ok2, v28) in enumerate(units):
        if aa == 0 and a8 != 0 and ok1:
            return (i, v28)
    for i, (aa, a8, _ok1, ok2, _v28) in enumerate(units):
        if not (aa == 0 and a8 != 0) and ok2:
            return (i, 0)
    return (None, 0)


def count_units_state9a_ge(states9a: list, query: int) -> int:
    """FUN_4117f4 count (slice 200): counts units with signed
    dword+0x9a >= query (cmp 0x9a(%ebx),%ecx jg-skip @0x411806-
    41180c: query > state skips the increment)."""
    return sum(1 for s in states9a if _s32(query) <= _s32(s))


def units_state9e_positive(states9e: list) -> list:
    """FUN_4117c4 selection (slice 200): indices of units with
    signed dword+0x9e > 0 (cmpl $0 jle-skip @0x4117d2-4117d9);
    those units get FUN_4116fc(unit, -[0x464478]) called."""
    return [i for i, s in enumerate(states9e) if _s32(s) > 0]


def _s16(v: int) -> int:
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


def rect_contains_44b1f8(rect: tuple, pt: tuple) -> bool:
    """FUN_44b1f8 rectangle containment (slice 201): rect =
    (x0, y0, w, h) raw words, pt = (x, y) raw words. Lower
    bounds are 16-bit compares (pt word vs rect word, jl
    signed-16 @0x44b1fd/0x44b218); upper bounds are 32-bit
    signed (movswl/sar16 @0x44b205-0x44b232): fail iff
    s16(ptx) < s16(x0) or s16(ptx) >= s16(x0)+s16(w) or
    s16(pty) < s16(y0) or s16(pty) >= s16(y0)+s16(h)."""
    x0, y0, w, h = rect
    px, py = pt
    if _s16(px) < _s16(x0):
        return False
    if _s16(px) >= _s16(x0) + _s16(w):
        return False
    if _s16(py) < _s16(y0):
        return False
    if _s16(py) >= _s16(y0) + _s16(h):
        return False
    return True


def _trunc_div(a: int, b: int) -> int:
    q = abs(a) // abs(b)
    return -q if (a < 0) != (b < 0) else q


def polygon_contains_4520b8(poly: list, pt: tuple) -> bool:
    """FUN_4520b8 polygon containment (slice 202), transliterated.
    poly = [(first, second), ...] raw words (header count word
    re-read each iteration @0x4521d7; vertices follow stride 4);
    pt = (first, second) raw words. All values via signed-16.
    Per edge i (a = previous vertex (last for i=0), cur =
    vertex i, b = next vertex): X1/X2 = second coords of a/cur,
    Y1/Y2 = first coords. X1==X2 -> skip (@0x45211d je). Compute
    iff PV straddles [X1,X2] inclusive (min<=PV<=max per
    @0x45212a-45213d branch lattice). If X2==PV: proceed only when
    (X1<PV) == (PV > second of b) (@0x452148-452168 setl/setg:
    cmp [esp+4],%esi setg => PV > b.second).
    Threshold = Y1 + trunc((Y2-Y1)*(PV-X1)/(X2-X1)) (idiv
    @0x452191); count++ iff thresh > PX (@0x45219e jle-skip).
    Returns count odd (@0x4521e2 testb $1)."""
    pv = _s16(pt[1])
    px = _s16(pt[0])
    n = len(poly)
    count = 0
    for i in range(n):
        a = poly[i - 1] if i else poly[n - 1]
        cur = poly[i]
        nxt = poly[(i + 1) % n]
        x1, y1 = _s16(a[1]), _s16(a[0])
        x2, y2 = _s16(cur[1]), _s16(cur[0])
        if x1 == x2:
            continue
        if not (min(x1, x2) <= pv <= max(x1, x2)):
            continue
        if x2 == pv:
            if (x1 < pv) != (pv > _s16(nxt[1])):
                continue
        thresh = y1 + _trunc_div((y2 - y1) * (pv - x1), x2 - x1)
        if thresh > px:
            count += 1
    return bool(count & 1)


def relation_403a4c_result(result_ax: int) -> bool:
    """FUN_403a4c dispatch seam (slice 203): bare tail
    call *dword[obj+0x68] (@0x403a4f). Expansion consumes
    test %ax (@0x4107ca): ok iff low word nonzero."""
    return (result_ax & 0xFFFF) != 0


def scorer_403a54_result(result_eax: int) -> int:
    """FUN_403a54 dispatch seam (slice 203): bare tail
    call *dword[obj+0x70] (@0x403a57); full eax returned
    (added into child cost @0x4108c2)."""
    return result_eax & 0xFFFFFFFF


GRAPH_NODE_MAGIC = 0xE817


def graph_node_build_4036e0(pool_ok: bool, alloc18_ok: bool,
                            subobj_ok: bool, arg_eax: int,
                            arg_ecx: int, stack_args: list) -> dict:
    """FUN_4036e0 graph-node builder (slice 203; register args
    eax/edx/ecx/ebx + 15 stack args, ret $0x3c). Decisions:
    pool node from 0x46391c fail (@0x4036fc) -> delay ret 0;
    sub-alloc at node+0x18 via FUN_44dc6c(1, bx word) fail
    (@0x40372f) -> delay ret 0; subobj list walk FUN_44e310
    fail (@0x403775) -> delay ret 0. Field copies (@0x4037bb-
    403823): +0x00=arg_eax, +0x44=arg_ecx, +0x48..+0x64 =
    stack args 1..8, +0x68 = arg9 (relation fn ptr, consumed
    by FUN_403a4c), +0x70 = arg10 (scorer fn ptr, FUN_403a54),
    +0x6c = arg11, +0x74 = arg12, word+0x1c = arg13 low word,
    word+0x42 = arg15 low word; +0x78 = 0xe817, +0x1e = 0.
    (Arg14 tail use + node+0xc list walk @0x40382b+ are
    UNVERIFIED — desynced tail.) stack_args must hold 15
    entries (missing -> treated as 0)."""
    args = (list(stack_args) + [0] * 15)[:15]
    if not pool_ok or not alloc18_ok or not subobj_ok:
        return {"result": 0, "delay": True}
    fields = {"f00": arg_eax, "f44": arg_ecx,
              "f1c_word": args[12] & 0xFFFF,
              "f42_word": args[14] & 0xFFFF,
              "f1e": 0, "f78_magic": GRAPH_NODE_MAGIC}
    fields.update({
        "f48": args[0], "f4c": args[1], "f50": args[2],
        "f54": args[3], "f58": args[4], "f5c": args[5],
        "f60": args[6], "f64": args[7], "f68": args[8],
        "f70": args[9], "f6c": args[10], "f74": args[11]})
    return {"result": "node", "delay": False, "fields": fields}


GRAPH_NODE_RELATION_FN = 0x412254
GRAPH_NODE_SCORER_FN = 0x41225C


def graph_node_caller_411cd8_args(bx_word: int, cx_word: int) -> dict:
    """FUN_411cd8 marshalling into FUN_4036e0 (slice 204):
    pushes (reverse order) give stack args 1..15 =
    [0x411eb8, 0x411ff8, 0x4120d0, 0x411d44, 0x412124,
     0x412164, 0x4121a0, 0x4121e0, 0x412254 (relation fn),
     0x41225c (scorer fn), 0x411fb8, 0x411f70, 3,
     bx_word, cx_word & 0xffff]; register ebx = 0x1a
    (sub-alloc size), ecx = 0x411d64 (-> node+0x44).
    Returns {"stack_args", "alloc_size", "arg_ecx"}."""
    return {"stack_args": [0x411EB8, 0x411FF8, 0x4120D0, 0x411D44,
                           0x412124, 0x412164, 0x4121A0, 0x4121E0,
                           GRAPH_NODE_RELATION_FN, GRAPH_NODE_SCORER_FN,
                           0x411FB8, 0x411F70, 3,
                           bx_word & 0xFFFF, cx_word & 0xFFFF],
            "alloc_size": 0x1A, "arg_ecx": 0x411D64}


def graph_node_caller_4130e8_args(bx_word: int, cx_word: int) -> dict:
    """FUN_4130e8 marshalling into FUN_4036e0 (slice 205):
    pushes give stack args 1..15 = [0x4132f0, 0x41344c,
    0x413460, 0x413170, 0x412d58, 0x413550, 0x413578,
    0x4135a0, 0x4137b4 (relation fn), 0x4137d4 (scorer fn),
    0x413154, 0x41315c, 2, bx_word, cx_word & 0xffff];
    register ebx = 0x48 (sub-alloc size), ecx = 0x413190."""
    return {"stack_args": [0x4132F0, 0x41344C, 0x413460, 0x413170,
                           0x412D58, 0x413550, 0x413578, 0x4135A0,
                           0x4137B4, 0x4137D4, 0x413154, 0x41315C,
                           2, bx_word & 0xFFFF, cx_word & 0xFFFF],
            "alloc_size": 0x48, "arg_ecx": 0x413190}


def graph_node_caller_43f7f4_args() -> dict:
    """FUN_43f7f4 marshalling into FUN_4036e0 (slice 205):
    callee-saved push ebx/ecx sit below the 15 stack args
    (ret $0x3c cleans those 15): args 1..15 = [0x43f914,
    0x43f9b8, 0x43f9b8, 0x43f858, 0x43f9c0, 0x43f9c4,
    0x43f9c4, 0x43f99c, 0x43f9c8 (relation fn), 0x43f9c0
    (scorer fn), 0x43f9b4, 0x43f9a0, 3, 0, 0]; register
    ebx = 8 (sub-alloc size), ecx = 0x43f8e4."""
    return {"stack_args": [0x43F914, 0x43F9B8, 0x43F9B8, 0x43F858,
                           0x43F9C0, 0x43F9C4, 0x43F9C4, 0x43F99C,
                           0x43F9C8, 0x43F9C0, 0x43F9B4, 0x43F9A0,
                           3, 0, 0],
            "alloc_size": 8, "arg_ecx": 0x43F8E4}


def relation_412254(word22: int, f3a_nonzero: bool,
                    pred_416cd4_ax: int, f3e: int,
                    pred_416734_nonzero: bool, kind_a: int,
                    kind_b: int) -> bool:
    """FUN_412254 -> FUN_403e20 relation body (slice 204):
    word[obj+0x22] != 0 (16-bit test @0x403e2a) -> False.
    dword[obj+0x3a] != 0 and FUN_416cd4(other) ax == 0 ->
    False (@0x403e34-403e45). dword[obj+0x3e] == 0 -> True
    (@0x403e47-403e8d). FUN_416734(other) == 0 -> False
    (@0x403e4f-403e58). Else kind compare: f3e < 0x17
    unsigned (jb @0x403e61) -> (FUN_41cc10() & 0xffff) ==
    f3e; else (FUN_41cc90() & 0xffff) == f3e (sete
    @0x403e70/403e85). Seam ints supplied by caller."""
    if word22 & 0xFFFF:
        return False
    if f3a_nonzero and (pred_416cd4_ax & 0xFFFF) == 0:
        return False
    if (f3e & 0xFFFFFFFF) == 0:
        return True
    if not pred_416734_nonzero:
        return False
    kind = kind_a if (f3e & 0xFFFFFFFF) < 0x17 else kind_b
    return (kind & 0xFFFF) == (f3e & 0xFFFFFFFF)


def scorer_41225c(obj_nonzero: bool, field10: int) -> int:
    """FUN_41225c scorer body (slice 204): eax = FUN_403de0
    (obj + 0x26 lea getter @0x403de0); eax == 0 -> return 0
    (@0x412263-412265). Else r = dword[subobj + 0x10]
    (FUN_44e708 getter @0x44e708); return 200*r wrapping
    u32 (shl/add chain @0x412267-412278: 2r->3r, *8=24r,
    +r=25r, *8=200r)."""
    if not obj_nonzero:
        return 0
    return (200 * (field10 & 0xFFFFFFFF)) & 0xFFFFFFFF


def relation_4137b4(*args, **kwargs) -> bool:
    """Class-2 relation FUN_4137b4: jmp FUN_403e20 (@0x4137b4)
    — identical body to relation_412254 (slice 206)."""
    return relation_412254(*args, **kwargs)


def _abs_wrap32(d: int) -> int:
    d = _s32(d)
    return d if d >= 0 else _s32(-d)


SCORER_4137D4_BONUS = {0: 0, 1: 1000, 2: 0, 3: 500, 4: 100, 5: 100}


def scorer_4137d4(items: list, kind: int) -> int:
    """FUN_4137d4 class-2 scorer (slice 206). items = list of
    (v1, vbase, vnext_or_None) seam values (FUN_411060 getter
    dword[obj+0x96] @0x411060 applied by caller); per item:
    total += 200 + 6*abs_wrap32(v1-vbase) (@0x4137f3-41381f,
    abs via cltd/xor/sub), plus same for vnext when present
    (@0x413825-413848). Early exits (subobj/list null) reach
    the tail with total=0. Tail: kind = FUN_403c00 =
    dword[node+0x1e] (@0x403c00); kind>5 unsigned -> plain
    total; else jump table @0x4137bc adds bonus
    {0:0, 1:1000, 2:0, 3:500, 4:100, 5:100} (@0x413865/
    41386d/413875). U32 wrap on the total."""
    total = 0
    for v1, vb, vn in items:
        total = (total + 200 + 6 * _abs_wrap32(v1 - vb)) & 0xFFFFFFFF
        if vn is not None:
            total = (total + 200 + 6 * _abs_wrap32(vn - vb)) & 0xFFFFFFFF
    k = kind & 0xFFFFFFFF
    if k <= 5:
        total = (total + SCORER_4137D4_BONUS[k]) & 0xFFFFFFFF
    return total


def relation_43f9c8() -> bool:
    """Class-3 relation FUN_43f9c8 (slice 206): mov $1,%eax;
    ret (@0x43f9c8) — always True."""
    return True


def scorer_43f9c0() -> int:
    """Class-3 scorer FUN_43f9c0 (slice 206): xor %eax,%eax;
    ret (@0x43f9c0) — always 0."""
    return 0


def kind_mask_416cd4(f_ce: int, f_98: int, f_d2: int,
                     mask: int) -> bool:
    """FUN_416cd4(obj, mask) (slice 207): edx = (dword[obj+0xce]
    | dword[obj+0x98]) & dword[obj+0xd2] & mask (@0x416cd9-
    416cef, 32-bit ops); return edx == mask (sete, ah cleared
    @0x416cf3-416cf6)."""
    m = mask & 0xFFFFFFFF
    v = ((f_ce | f_98) & f_d2 & m) & 0xFFFFFFFF
    return v == m


def kind_416734(f_d6: int) -> int:
    """FUN_416734(obj) (slice 207): return dword[obj+0xd6]
    (@0x416734). Relation consumes full-eax nonzero test."""
    return f_d6 & 0xFFFFFFFF


def kind_a_41cc10(word22: int) -> int:
    """FUN_41cc10(obj) low word (slice 207): eax=dword[obj+0x24];
    ax=word[eax+0x22] (@0x41cc10-41cc13) — upper bits of eax
    remain from the dword load, but the relation caller masks
    &0xffff (@0x403e7d). Modelled as the word value."""
    return word22 & 0xFFFF


def kind_b_41cc90(word20: int) -> int:
    """FUN_41cc90(obj) low word (slice 207): eax=dword[obj+0x24];
    ax=word[eax+0x20] (@0x41cc90-41cc93); caller masks &0xffff
    (@0x403e68). Modelled as the word value."""
    return word20 & 0xFFFF


CLONE_COPY_OFFSETS = (0x1EE, 0x1E2, 0x1E6, 0x1EA, 0x1F2, 0xCE, 0xD2)


def unit_clone_fields_41a820(src: dict) -> dict:
    """FUN_41a820 spawn-clone field copies (slice 208): after
    ctor FUN_413bd8(dst), copies dword fields src->dst at
    offsets 0x1ee, 0x1e2, 0x1e6, 0x1ea, 0x1f2, 0xce, 0xd2
    (@0x41a87a-41a8c8, verbatim u32), then FUN_414744(dst).
    src maps offset->value (missing = 0). Returns dst dict
    keyed by offset."""
    return {off: src.get(off, 0) & 0xFFFFFFFF
            for off in CLONE_COPY_OFFSETS}


def spawn_mask_fields_43d995(t28: int, t2c: int) -> dict:
    """Template->unit mask transfer (slice 208): after ctor,
    unit+0xce = dword[template+0x28] (@0x43d995-43d99e) and
    unit+0xd2 = dword[template+0x2c] (@0x43d9a4-43d9a7);
    template+0xd0 := unit backlink (@0x43d998)."""
    return {"f_ce": t28 & 0xFFFFFFFF, "f_d2": t2c & 0xFFFFFFFF}


def kind_set_416a38(value: int) -> int:
    """FUN_416a38 setter thunk (slice 208): mov %edx,0xd6(%eax);
    ret — stores full dword to obj+0xd6 (the FUN_416734 field)."""
    return value & 0xFFFFFFFF


def d6_after_check_41ca94(f_d6: int, pred_nonzero: bool) -> int:
    """+0xd6 clear-on-check (slice 209): FUN_418324 (gated:
    dword+0xd6==0 skips the call @0x41833d) and FUN_4180f8
    (ungated call @0x418101) both store 0 to +0xd6 when
    FUN_41ca94(...) == 0 (@0x418346 / @0x41810a), else keep.
    pred_nonzero models that return value."""
    return (f_d6 & 0xFFFFFFFF) if pred_nonzero else 0


SPRT_REGISTER_SHIFTS = ((0xA2, 0xD2), (0xA6, 0xD6), (0xAA, 0xDA),
                        (0xB6, 0xDE), (0xBA, 0xE2), (0xAE, 0xE6))


def sprt_register_reshuffle_445a70(fields: dict, edi: int,
                                   stack14: int,
                                   flags_bit1: bool) -> dict:
    """FUN_445a70 reshuffle block (slice 209): only when the
    stack flags byte bit1 set (@0x445ab2 testb $2,[esp+0x18]
    je else-path @0x445b4e): word+d0 := 1, +0xea := edi,
    dword shifts +0xa2->+0xd2, +0xa6->+0xd6, +0xaa->+0xda,
    +0xb6->+0xde, +0xba->+0xe2, +0xae->+0xe6 (@0x445abd-
    445b0e), +0xee := stack arg [esp+0x14], word+0xf2 :=
    word[+0x6c] (@0x445b20-445b2a). fields maps offset->value
    (missing = 0). Returns the written fields dict ({} when
    the bit is clear)."""
    if not flags_bit1:
        return {}
    out = {0xD0: 1, 0xEA: edi & 0xFFFFFFFF, 0xEE: stack14 & 0xFFFFFFFF,
           0xF2: fields.get(0x6C, 0) & 0xFFFF}
    for src, dst in SPRT_REGISTER_SHIFTS:
        out[dst] = fields.get(src, 0) & 0xFFFFFFFF
    return out


def check_41ca94_nonzero(gate1_ax_nonzero: bool,
                         gate2_eax_nonzero: bool,
                         delay_ret_nonzero: bool = False) -> bool:
    """FUN_41ca94 result nonzero decision (slice 210): gate1 =
    FUN_40fd70(...) ax @0x41cab1; ax==0 -> delay FUN_44abe0(1,
    [0x465550]) @0x41cabb-cac4 and return its result (seam
    delay_ret_nonzero, default False). gate1 ok -> gate2 =
    FUN_41c91c(...) eax @0x41cad9; eax!=0 -> return it
    (nonzero @0x41cae0 jne exit). Else deep path @0x41cae6-
    41cb62: optional FUN_416414, FUN_43376c, clear
    dword[x+0x20], re-register via FUN_445a70 (stack flags
    0,0 -> reshuffle bit clear), FUN_446874/44684c,
    FUN_41103c/411060/4467b4, FUN_422958(9), xor eax -> 0.
    (Deep-path side effects documented; only the return
    nonzero joins the d6_after_check_41ca94 seam.)"""
    if not gate1_ax_nonzero:
        return bool(delay_ret_nonzero)
    return bool(gate2_eax_nonzero)


def gate1_dispatch_40fd70(mode: int) -> int:
    """FUN_40fd70 mode dispatch (slice 211): mode (edx) == 1 ->
    helper FUN_40fda4 (@0x40fd7a je-sense jne @0x40fd7d);
    else helper FUN_40fee4 with pushed 0x7fffffff limit
    (@0x40fd91). Checker FUN_41ca94 passes mode=2 -> 2.
    Returns 1 or 2 tagging the helper."""
    return 1 if mode == 1 else 2


def gate1_mode1_40fda4(flags_and_nonzero: bool,
                       path_404e5c_nonzero: bool,
                       word_404158_nonzero: bool) -> bool:
    """FUN_40fda4 return decision (slice 211): flags =
    FUN_404d38(...)&0xff & ebx&0xff (@0x40fdb2-40fdc2); ==0 ->
    FUN_40f7d0(out), return 1 (@0x40fdc6-40fdcd). Else
    FUN_404e5c(...) @0x40fdde: ==0 -> return 0 (@0x40fe6e);
    FUN_404158 word result @0x40fe34: test %dx je -> 0
    (@0x40fe45-40fe48); else accumulate out words, return 1
    (@0x40fe5e)."""
    if not flags_and_nonzero:
        return True
    return bool(path_404e5c_nonzero and word_404158_nonzero)


def gate2_41c91c(flags_1d_nonzero: bool,
                 delay_ret_nonzero: bool) -> bool:
    """FUN_41c91c return decision (slice 211): ecx=0
    (@0x41c92a); flags = FUN_404d38(...) al & 0x1d
    (@0x41c92c-41c931); !=0 -> delay-log FUN_44abe0(...,
    1) ecx=result (@0x41c94f-41c957); return ecx (@0x41c9a1)
    after the copy tail (@0x41c959-41c99c). Zero-flag path
    keeps ecx=0 (assuming tail callees preserve it — seam).
    Modelled bool: flags and delay_ret_nonzero."""
    return bool(flags_1d_nonzero and delay_ret_nonzero)


def deep_scan_40fee4(counter: int, y_start: int, y_bound: int,
                     x_start_b: int, x_bound_b: int, word16: int,
                     pack_check, probe) -> int:
    """FUN_40fee4 deep scan skeleton (slice 212). Outer loop
    @0x40ff5f: pack_check(i) models FUN_44b420 ax==0 (nonzero
    ax -> exit 0 @0x41009b); counter (u32, caller-pushed
    0x7fffffff limit decremented @0x40ff73) hits 0xffffffff
    -> exit 0. Inner1 @0x410003: ebp=y_start while ebp <
    y_bound (signed jl @0x410013): probe(ebp,1) (FUN_4100a8
    @0x40ffd1) nonzero -> return 1; else probe(ebp,2)
    (@0x40ffea) nonzero -> return 1; ebp+=1. Fallthrough
    @0x410017: signed word16 <= 2 (jle) -> next outer.
    Inner2: ebp=x_start_b while ebp < x_bound_b (jge exit
    outer @0x41003e): probe(ebp,3) nonzero -> 1; probe
    (ebp,4) nonzero -> 1 (@0x41008d); ebp+=1. Bounds are
    sar16 sums computed by callers (@0x410003-410055)."""
    ctr = counter & 0xFFFFFFFF
    outer = 0
    while True:
        if not pack_check(outer):
            return 0
        ctr = (ctr - 1) & 0xFFFFFFFF
        if ctr == 0xFFFFFFFF:
            return 0
        ebp = y_start
        while ebp < y_bound:
            if probe(ebp, 1):
                return 1
            if probe(ebp, 2):
                return 1
            ebp += 1
        if _s16(word16) <= 2:
            outer += 1
            continue
        ebp = x_start_b
        while ebp < x_bound_b:
            if probe(ebp, 3):
                return 1
            if probe(ebp, 4):
                return 1
            ebp += 1
        outer += 1


def cell_predicate_4100a8(stack_byte: int, flags_404d38: int,
                          query_40fbc0_ok: bool) -> bool:
    """FUN_4100a8 cell predicate (slice 213): builds the cell
    point via FUN_40f7e4, flags = FUN_404d38(point) low byte
    (@0x4100bd-4100c2); caller stack byte (mov 0x10(%esp),%al
    zero-extended @0x4100c6) & flags != 0 -> return 0
    (@0x4100ca-4100cc jne). Else FUN_40511c point transform
    then FUN_40fbc0(graphnode ecx, point) ax==0 -> 0
    (@0x4100dd-4100e5); ok -> FUN_40f7d0(out, point), return
    1 (@0x4100eb-4100f0)."""
    if (stack_byte & 0xFF) & (flags_404d38 & 0xFF):
        return False
    return bool(query_40fbc0_ok)


def grid_flag_404d38(x: int, y: int, stride: int, grid) -> int:
    """FUN_404d38 flag byte (slice 214): idx = (y&0xffff) *
    (stride&0xffff) + (x&0xffff) (imul/add 32-bit
    @0x404d42-404d5b, maphdr word+4 = stride from [0x464344]);
    return byte[grid_base + idx] low byte (al load
    @0x404d62; upper eax bits are base-pointer residue —
    callers mask/use byte). Index wraps u32."""
    idx = ((y & 0xFFFF) * (stride & 0xFFFF) + (x & 0xFFFF)) & 0xFFFFFFFF
    return grid[idx] & 0xFF


def grid_clear_bits_404d68(x: int, y: int, stride: int, grid,
                           mask: int) -> None:
    """FUN_404d68 (slice 214): same index; byte &= ~mask
    (not %dl @0x404d93; and %dl,(mem) @0x404d95). Mutates
    the bytearray grid in place."""
    idx = ((y & 0xFFFF) * (stride & 0xFFFF) + (x & 0xFFFF)) & 0xFFFFFFFF
    grid[idx] &= (~mask) & 0xFF


def grid_fill_rect_404d9c(rect: tuple, bits: int, stride: int,
                          grid) -> None:
    """FUN_404d9c rect bit-fill (slice 214): rect=(x0,y0,w,h)
    raw words, all _s16. Rows y0..y0+h-1 (bound sar sums
    @0x404de0-404def jl); per row idx = stride*row + x0
    (movswl x0 @0x404dbd); writes |= bits for exactly w
    columns (jmp into dec/cmp -1 pre-test @0x404dcf/404dd9:
    w writes for w>=0; negative w never terminates in the
    binary, here it raises ValueError). h<=0 writes nothing."""
    x0, y0, w, h = (_s16(rect[0]), _s16(rect[1]), _s16(rect[2]),
                    _s16(rect[3]))
    if w < 0:
        raise ValueError("negative width never terminates in binary")
    stride_u = stride & 0xFFFF
    row = y0
    while row < y0 + h:
        idx = (stride_u * row + x0) & 0xFFFFFFFF
        for _i in range(w):
            grid[idx] |= bits & 0xFF
            idx = (idx + 1) & 0xFFFFFFFF
        row += 1


def rect_within_44b420(a: tuple, d: tuple) -> bool:
    """FUN_44b420 rect-in-rect (slice 215): returns 1 iff a is
    within d: s16(a.x) >= s16(d.x) and s16(a.y) >= s16(d.y)
    (16-bit jl @0x44b42c/44b436) and s16(a.x)+s16(a.w) <=
    s16(d.x)+s16(d.w) and s16(a.y)+s16(a.h) <= s16(d.y)+
    s16(d.h) (jg fails @0x44b450/44b46f). Rects are raw-word
    (x,y,w,h) tuples."""
    if _s16(a[0]) < _s16(d[0]) or _s16(a[1]) < _s16(d[1]):
        return False
    if _s16(a[0]) + _s16(a[2]) > _s16(d[0]) + _s16(d[2]):
        return False
    if _s16(a[1]) + _s16(a[3]) > _s16(d[1]) + _s16(d[3]):
        return False
    return True


def rect_inflate_44b108(rect: tuple, dx: int, bx: int) -> tuple:
    """FUN_44b108 rect adjust (slice 215): x+=dx, y+=bx,
    w-=2*dx, h-=2*bx with low-word stores (@0x44b10b-
    44b131; adds on zero-extended words, stores %cx/%si/
    %di/%dx words). Returns new raw-word tuple (masked)."""
    x = (rect[0] + dx) & 0xFFFF
    y = (rect[1] + bx) & 0xFFFF
    w = (rect[2] - 2 * dx) & 0xFFFF
    h = (rect[3] - 2 * bx) & 0xFFFF
    return (x, y, w, h)


def rects_overlap_44b2bc(a: tuple, b: tuple) -> bool:
    """FUN_44b2bc rect overlap (slice 215): any zero word in
    a.w/a.h/b.w/b.h (cmpw @0x44b2c5-44b2df) -> False. X:
    fail if x_b > x_a+w_a-1 (jl @0x44b2f4) or x_a >
    x_b+w_b-1 (jg @0x44b301). Y: fail if y_b > y_a+h_a-1
    (jl @0x44b31a) or y_a > y_b+h_b-1 (jle pass otherwise
    @0x44b327). Signed _s16 coords; w/h signed via sar16.
    (Pass also memcpy's 8 bytes a->out @0x44b330 — side
    effect documented, not modelled.)"""
    if (a[2] & 0xFFFF) == 0 or (a[3] & 0xFFFF) == 0:
        return False
    if (b[2] & 0xFFFF) == 0 or (b[3] & 0xFFFF) == 0:
        return False
    ax, ay, aw, ah = _s16(a[0]), _s16(a[1]), _s16(a[2]), _s16(a[3])
    bx_, by, bw, bh = _s16(b[0]), _s16(b[1]), _s16(b[2]), _s16(b[3])
    if bx_ > ax + aw - 1 or ax > bx_ + bw - 1:
        return False
    if by > ay + ah - 1 or ay > by + bh - 1:
        return False
    return True


def rect_union_44b13c(dst: tuple, src: tuple) -> tuple:
    """FUN_44b13c rect union into dst (slice 216): src w/h
    both zero words -> dst unchanged (@0x44b142-44b14e);
    dst w/h both zero -> memcpy src (@0x44b154-44b17b).
    Else: x/y = signed-16 minima (16-bit jl compares
    @0x44b186/44b198); right edge = max-x rect's x+w
    (jle picks src branch on dst.x<=src.x @0x44b1a9);
    bottom edge = max-y rect's y+h (jle picks src on
    dst.y<=src.y @0x44b1c8); stores low words (@0x44b1de-
    44b1ed). Returns the new dst raw-word tuple."""
    if (src[2] & 0xFFFF) == 0 and (src[3] & 0xFFFF) == 0:
        return tuple(dst)
    if (dst[2] & 0xFFFF) == 0 and (dst[3] & 0xFFFF) == 0:
        return tuple(src)
    dx_, dy = _s16(dst[0]), _s16(dst[1])
    sx, sy = _s16(src[0]), _s16(src[1])
    x = dx_ if dx_ < sx else sx
    y = dy if dy < sy else sy
    if dx_ <= sx:
        right = sx + _s16(src[2])
    else:
        right = dx_ + _s16(dst[2])
    if dy <= sy:
        bottom = sy + _s16(src[3])
    else:
        bottom = dy + _s16(dst[3])
    return (x & 0xFFFF, y & 0xFFFF, (right - x) & 0xFFFF,
            (bottom - y) & 0xFFFF)


def grid_alloc_40487f(word4: int, word6: int, alloc_ptr: int) -> dict:
    """Grid allocation assignment (slice 217): size = word6 *
    word4 (both zero-extended words from maphdr [0x464344]
    @0x404884-40488e, 32-bit imul ebp); alloc via FUN_44dc20
    (@0x404893); result stored to [0x45e240] unconditionally
    (@0x404898) — 0 on failure, then delay path (@0x40489d
    test jne skip). Returns {"alloc_size", "base", "success"}.
    Teardown @0x404a5b-404a70 stores 0 to [0x45e240] (and
    [0x46434c]) after freeing — see grid_teardown_404a5b."""
    size = ((word6 & 0xFFFF) * (word4 & 0xFFFF)) & 0xFFFFFFFF
    return {"alloc_size": size, "base": alloc_ptr & 0xFFFFFFFF,
            "success": (alloc_ptr & 0xFFFFFFFF) != 0}


def grid_teardown_404a5b() -> dict:
    """Grid teardown stores (slice 217): [0x46434c] := 0 and
    [0x45e240] := 0 after FUN_44dc8c frees (@0x404a60/
    404a70, edx=0)."""
    return {0x46434C: 0, 0x45E240: 0}


def maphdr_check_4046ad(word0: int, word2: int,
                        expected_word2: int) -> str:
    """Map-header validation (slice 218): [0x464344] holds the
    'mapd' payload pointer (find out1 @0x40463a-40464a). If
    dword expected (ebx [esp+0x18], full 32-bit cmp @0x4046bc)
    != zero-extended word[hdr+2] -> fail1 (close + delay(1)
    @0x4046c0-4046d3). Else if word[hdr+0] == 0 (cmpw jne
    @0x4046e5-4046e9) -> fail9 (delay(9) @0x4046f5). Else "ok"."""
    if (expected_word2 & 0xFFFFFFFF) != (word2 & 0xFFFF):
        return "fail1"
    if (word0 & 0xFFFF) == 0:
        return "fail9"
    return "ok"


def maphdr_snapshot_write(snap0: int, snap1: int) -> dict:
    """Snapshot overwrite (slice 218): after cbmp load
    FUN_440db8 + FUN_443174 snapshot, word[hdr+0] :=
    word[esp+4] (@0x404742) and word[hdr+2] := word[esp+6]
    (@0x40474e) — replacing mapd w/h in the header struct
    (gw/gh at +4/+6 untouched)."""
    return {0: snap0 & 0xFFFF, 2: snap1 & 0xFFFF}


def cbmp_node_head_words_440dcc(width: int, height: int) -> tuple:
    """FUN_440dcc cbmp-by-id node head (slice 219): at the
    FUN_44b0b0 pack call @0x440e52, dx=0 (xor %edx @0x440e44),
    bx=0 (xor %ebx @0x440e3f), cx = sar16(dword[payload+6])
    (@0x440e49-440e4d) = sign-extended cbmp width (high word
    of the dword at payload+6), pushed stack arg =
    sar16(dword[payload+8]) (@0x440e41-440e4c) =
    sign-extended height. FUN_44b0b0 stores low words
    dx,bx,cx,arg at node+0,+2,+4,+6 (@0x44b0b0-44b0bf).
    Returns the four head words (0, 0, width, height)."""
    return pack4_words(0, 0, _s16(width & 0xFFFF),
                       _s16(height & 0xFFFF))


def snapshot_words_443174(node_head_words: tuple) -> tuple:
    """FUN_443174 snapshot (slice 219): eax=src node ptr,
    edx=dst out ptr (@0x443175-443179); calls FUN_44b0c8
    8-byte copy dst<-src (@0x44317b). In loader FUN_4045f4
    dst = esp locals (@0x404731-404733), so snapshot words
    [esp+0..7] equal the cbmp node head words. Returns the
    copied words via copy8_words."""
    return copy8_words(node_head_words)


def maphdr_floor_dims_4045f4(cbmp_width: int,
                             cbmp_height: int) -> dict:
    """Loader floor-dims overwrite composed (slice 219):
    FUN_440db8 loads cbmp id 0 (edx=0 @0x404715), FUN_443174
    snapshots its node head to esp locals, then word[esp+4]
    -> hdr+0 and word[esp+6] -> hdr+2 (@0x404742/40474e):
    maphdr words 0/2 become the floor cbmp width/height
    (Map1: cbmp id0 grp166 2752x1472 == mapd w/h)."""
    snap = snapshot_words_443174(
        cbmp_node_head_words_440dcc(cbmp_width, cbmp_height))
    return maphdr_snapshot_write(snap[2], snap[3])


def find_struct_size_44334c(entry_total_size: int) -> int:
    """Find struct +0x12 size (slice 220): FUN_44334c miss
    path stores lea -4(%edx) (@0x44347c-44347f) where edx =
    located entry total size ([esp+0x1c] from FUN_453410,
    bytes-read checked equal @0x443460-443466). So struct
    +0x12 = entry_total_size - 4 (u32 wrap) = BLK0 payload
    length (entry.size includes the 4-byte prefix)."""
    return (entry_total_size - 4) & 0xFFFFFFFF


def find_out1_ptr_443515(alloc_ptr: int) -> int:
    """Find out1 (slice 220): tail writes *out1 =
    dword[struct+0xe] + 4 (@0x44351d-443523) — the payload
    buffer pointer (struct+0xe, alloc'd @0x443425) plus 4,
    skipping the BLK0 prefix. Same field read on the hit
    path from the pooled struct copy."""
    return (alloc_ptr + 4) & 0xFFFFFFFF


def find_out2_size_443515(entry_total_size: int) -> int:
    """Find out2 (slice 220): tail writes *out2 =
    dword[struct+0x12] (@0x44352d-443530) = entry total
    size - 4 (find_struct_size_44334c). For the loader's
    rmsk find this dword is the expected word compared
    against mapd height (all 6 shipped maps: rmsk payload
    len == mapd height)."""
    return find_struct_size_44334c(entry_total_size)


def find_struct_flagword_44334c(payload_first_word: int) -> int:
    """Find struct +0x16 flag word (slice 220): ax =
    word[payload_buf] (@0x443493), xor %ah (zero high
    byte), and $3,%al (@0x443496-443498), stored word at
    struct+0x16 (@0x44349a) — i.e. first_word & 3."""
    return payload_first_word & 3


def loader_expected_word2_4045f4(rmsk_entry_total_size: int) -> int:
    """Loader expected word composed (slice 220): the
    rmsk find's out2 dword lands in the shared out2 local
    ([esp+0x18] in loader frame) read as ebx @0x4046b4 and
    full-dword compared @0x4046bc. = blk0 entry size - 4
    = rmsk payload length."""
    return find_out2_size_443515(rmsk_entry_total_size)


def grid_rect_from_pixel_rect_4052c8(src: tuple) -> tuple:
    """FUN_4052c8 pixel->grid rect (slice 221): src=(x,y,w,h)
    raw words (pixel rect, e.g. unit+0x2c), dst=edx rect.
    gx = trunc16(_s16(x)) (sar-idiom div16 @0x4052cf-4052df);
    gy = trunc8(_s16(y)) (@0x4052e2-4052f4); right =
    trunc16(_s16(x)+_s16(w)-1) (@0x4052f8-405311); bottom =
    trunc8(_s16(y)+_s16(h)-1) (@0x405313-40532d); gw =
    right-gx+1, gh = bottom-gy+1 (@0x405330-405343).
    In FUN_404e5c dst is [0x464460] static rect. Returns
    raw-word (gx,gy,gw,gh) tuple (low words stored)."""
    x, y = _s16(src[0]), _s16(src[1])
    w, h = _s16(src[2]), _s16(src[3])
    gx = _trunc_div(x, 16)
    gy = _trunc_div(y, 8)
    right = _trunc_div(x + w - 1, 16)
    bottom = _trunc_div(y + h - 1, 8)
    return (gx & 0xFFFF, gy & 0xFFFF, (right - gx + 1) & 0xFFFF,
            (bottom - gy + 1) & 0xFFFF)


def rect_flag_bitmap_404e5c(grid_rect: tuple, mask: int,
                            grid, stride: int):
    """FUN_404e5c flag bitmap (slice 221): size =
    _s16(w)*_s16(h) imul (@0x404e71-404e80); alloc fail
    (FUN_44dc20 -> 0 @0x404e88) -> None (edx=0 return
    @0x404ef1). Rows y0..y0+h-1 (jl bound @0x404edd-
    404eec); per row idx = stride_u16*row + _s16(x0)
    (@0x404e97-404eb5); w writes per row (dec pre-test
    @0x404ed6): byte = 0xff if grid[idx] & mask != 0
    else 0x00 (@0x404ec1-404ed2, mask = saved bl byte
    [esp+4]). Returns bytes of length w*h. Negative w
    raises ValueError (binary dec loop effectively
    non-terminating); h<=0 yields empty bytes (row
    bound jl fails immediately)."""
    x0, y0 = _s16(grid_rect[0]), _s16(grid_rect[1])
    w, h = _s16(grid_rect[2]), _s16(grid_rect[3])
    if w < 0:
        raise ValueError("negative width never terminates in binary")
    size = (w * h) & 0xFFFFFFFF
    if size & 0x80000000:
        return None
    stride_u = stride & 0xFFFF
    out = bytearray()
    row = y0
    while row < y0 + h:
        idx = (stride_u * row + x0) & 0xFFFFFFFF
        for _i in range(w):
            out.append(0xFF if (grid[idx] & (mask & 0xFF)) else 0x00)
            idx = (idx + 1) & 0xFFFFFFFF
        row += 1
    return bytes(out)


def static_rect_bitmap_404e5c(pixel_rect: tuple, mask: int,
                              grid, stride: int):
    """FUN_404e5c composed (slice 221): FUN_4052c8 writes
    grid rect of pixel_rect into [0x464460] (@0x404e69-
    404e6c), then flag bitmap built from it; result ptr
    stored [0x464468] by caller (@0x40fde3). Returns the
    bitmap bytes or None on alloc fail."""
    grect = grid_rect_from_pixel_rect_4052c8(pixel_rect)
    return rect_flag_bitmap_404e5c(grect, mask, grid, stride)


def scan_bounds_rect_40fee4(hdr_gw: int, hdr_gh: int) -> tuple:
    """FUN_40fee4 map-bounds rect (slice 222): pack4 into
    local+8 (@0x40ff1d-40ff37): edx = sar16(dword[maphdr+4])
    pushed stack arg (= _s16(gh), high word of dword@+4);
    ecx = sar16(dword[maphdr+2]) (= _s16(gw)); dx=0 (xor
    @0x40ff35), bx=0 (xor @0x40ff22). FUN_44b0b0 stores
    dx,bx,cx,arg at +0,+2,+4,+6 -> (0,0,gw,gh) words."""
    return pack4_words(0, 0, _s16(hdr_gw & 0xFFFF),
                       _s16(hdr_gh & 0xFFFF))


def scan_cell_rect_40fee4(pt_word0: int, pt_word2: int) -> tuple:
    """FUN_40fee4 point-cell rect (slice 222): pack4 into
    local+0 (@0x40ff3c-40ff51): push $1 (stack arg), ecx=1;
    edx = movswl word[pt] (@0x40ff4a); ebx = sar16(
    dword[pt]) (@0x40ff47-40ff4e) = _s16(pt word2). Stores
    dx,bx,cx,arg -> (pt_word0, pt_word2, 1, 1) raw words:
    the 1x1 cell rect at the probe point."""
    return pack4_words(_s16(pt_word0 & 0xFFFF),
                       _s16(pt_word2 & 0xFFFF), 1, 1)


def scan_probe_bytes_40fee4(caller_byte: int) -> tuple:
    """FUN_40fee4 probe mask bytes (slice 222): caller bl
    saved at frame [esp+0x2c] @0x40feee. All five
    FUN_4100a8 probes push that same byte: initial probe
    push eax=bl @0x40fefa-40ff09; inner1 p1 loads saved
    byte @0x40ffc4, pushes, spill copy to orig+0x24
    (mov %eax,0x28(%esp) post-push @0x40ffcb); inner1 p2
    loads spill @0x40ffdb; inner2 p1 loads saved byte dl
    @0x41005d, pushes, spill to orig+0x20 (mov
    %edx,0x24(%esp) post-push @0x410064); inner2 p2 loads
    spill @0x410074. FUN_4100a8 ret $4 @0x4100fd restores
    esp between probes. Returns (initial, in1p1, in1p2,
    in2p1, in2p2) — five copies of caller_byte & 0xff."""
    b = caller_byte & 0xFF
    return (b, b, b, b, b)


def scan_cell_within_40fee4(unit_px_rect: tuple,
                            pt_word0: int, pt_word2: int) -> bool:
    """FUN_40fee4 within check (slice 222): eax =
    unit+0x2c stored [esp+0x28] @0x40ff56-40ff5b, edx =
    esp cell rect; call FUN_44b420 @0x40ff65 (a=unit px
    rect within d=cell rect). Nonzero -> scan exits 0
    (@0x40ff6d jne 0x41009b). Returns the within result."""
    return rect_within_44b420(
        unit_px_rect, scan_cell_rect_40fee4(pt_word0, pt_word2))


GATE1_CALLER_BYTES_40FD70 = {
    0x40A476: 0x1D, 0x40A598: 0x1D, 0x40C349: 0x5F, 0x40C582: 0x5F,
    0x414161: 0x1D, 0x41866D: 0x1D, 0x41C88E: 0x1D, 0x41CAB1: 0x5D,
    0x42350C: 0x09, 0x423EEA: 0x1D, 0x427F30: 0x1D, 0x428051: 0x1D,
}
"""FUN_40fd70 call-site caller bytes (slice 223): ecx
immediates loaded before each of the 12 calls (mode
edx=2 at all sites). 0x41CAB1 is the checker FUN_41ca94
site (byte 0x5d); 0x423EEA also immediate (mov $0x1d,%ecx
@0x423eba, R1-proved). A cell whose grid flag byte
shares any bit with the caller byte is vetoed
(cell_predicate_4100a8)."""


def gate1_caller_byte_40fd70(ecx_value: int) -> int:
    """FUN_40fd70 entry byte (slice 223): ebx byte =
    mov %cl,%bl (@0x40fd81 / @0x40fd96 — low byte of ecx)
    on both dispatch arms. Returns ecx & 0xff."""
    return ecx_value & 0xFF


def gate1_site_byte_40fd70(call_site_va: int) -> int:
    """Caller byte for a censused FUN_40fd70 call site
    (slice 223): GATE1_CALLER_BYTES_40FD70 lookup; KeyError
    for uncensused VAs."""
    return GATE1_CALLER_BYTES_40FD70[call_site_va]


def scan_inflated_rect_40fee4(cell_rect: tuple) -> tuple:
    """FUN_40fee4 inflated rect (slice 224): FUN_44b108(
    eax=esp cell, edx=bx=-1, ebx=-1) @0x40ff85-40ff8e in
    place — x-1, y-1, w+2, h+2 (rect_inflate_44b108). For
    the 1x1 scan cell this is a 3x3 neighborhood. Result
    then copied to out rect [+0x10] by FUN_44b2bc overlap
    pass (@0x40ff93-40ff9d). Returns raw-word tuple."""
    return rect_inflate_44b108(cell_rect, -1, -1)


def scan_inner1_points_40fee4(inflated: tuple) -> list:
    """FUN_40fee4 inner1 probe points (slice 224): ebp
    starts _s16(out.x) (sar16 dword[esp+0xe] @0x40ffa2-
    40ffa6), bound _s16(out.x)+_s16(out.w) (jl @0x410003-
    410015). Per column x: p1 (x, _s16(out.y)) — edx =
    sar16(dword[esp+0x10]) @0x40ffb3 @0x40ffd1; p2 (x,
    y+h-1) — bound stored [esp+0x1c] @0x40ffab-40ffbc,
    loaded edx @0x40ffdf @0x40ffea. Returns [(x,y_top),
    (x,y_bottom), ...] signed points in probe order."""
    x0, y0 = _s16(inflated[0]), _s16(inflated[1])
    w, h = _s16(inflated[2]), _s16(inflated[3])
    pts = []
    for x in range(x0, x0 + w):
        pts.append((x, y0))
        pts.append((x, y0 + h - 1))
    return pts


def scan_inner2_points_40fee4(inflated: tuple) -> list:
    """FUN_40fee4 inner2 probe points (slice 224): gated
    by cmpw $2, word[esp+0x16] jle skip (@0x410017-41001d:
    _s16(out.h) <= 2 -> no inner2). ebp = _s16(out.y)+1
    (@0x410023-41002a), bound _s16(out.y)+_s16(out.h)-1
    (jge exit outer @0x41002b-41003e). Per row y: p1
    (_s16(out.x), y) — eax @0x410044-410052 @0x41006a;
    p2 (x+w-1, y) — bound stored [esp+0x18] @0x410044-
    410055, eax @0x410078 @0x410083. Returns [(x0,y),
    (x_right,y), ...]; empty when _s16(h) <= 2."""
    x0, y0 = _s16(inflated[0]), _s16(inflated[1])
    w, h = _s16(inflated[2]), _s16(inflated[3])
    if h <= 2:
        return []
    pts = []
    for y in range(y0 + 1, y0 + h - 1):
        pts.append((x0, y))
        pts.append((x0 + w - 1, y))
    return pts


def scan_counter_step_40fee4(counter: int) -> tuple:
    """FUN_40fee4 counter step (slice 224): edx =
    [esp+0x40] stack arg, dec, store, cmp $0xffffffff je
    exit-0 (@0x40ff73-40ff7f). Returns (new_counter,
    exhausted) — exhausted iff new == 0xffffffff (i.e.
    old counter was 0). Caller pushes 0x7fffffff
    (FUN_40fd70 deep arm @0x40fd91)."""
    new = (counter - 1) & 0xFFFFFFFF
    return (new, new == 0xFFFFFFFF)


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


def cache_block_select_44eb8c(block_sizes: list,
                              requested: int):
    """FUN_44eb8c free-cache best fit (slice 226): walk
    cache list [0x46235c]; block size = dword[chunk]
    (edx=[node], edx=[edx] @0x44eba1-44eba3); skip if
    size < requested unsigned (jb @0x44eba5-44eba7);
    take if best==0 or size < best unsigned (jae skip
    @0x44ebad-44ebaf). Returns index of chosen block or
    None (first strict-best wins)."""
    req = requested & 0xFFFFFFFF
    best = 0
    best_idx = None
    for i, s in enumerate(block_sizes):
        s &= 0xFFFFFFFF
        if s < req:
            continue
        if best == 0 or s < best:
            best = s
            best_idx = i
    return best_idx


def flagged_alloc_fresh_44eb8c(size: int, alloc_ptr: int) -> dict:
    """FUN_44eb8c cache-miss alloc (slice 226): chunk =
    FUN_44dc6c(1, size+4) (@0x44ec0f-44ec17 lea 0x4(%ecx));
    alloc 0 -> return 0 (@0x44ec1c-44ec1e); else payload =
    chunk+4, dword[payload-4] := size (@0x44ec20-44ec23).
    Hit path returns chunk+4 likewise (edi=[node]+4
    @0x44ebc7-44ebcf) after unlink + memset 0. Returns
    {chunk, payload, header_value, alloc_size, success}."""
    if (alloc_ptr & 0xFFFFFFFF) == 0:
        return {"chunk": 0, "payload": 0, "header_value": None,
                "alloc_size": (size + 4) & 0xFFFFFFFF,
                "success": False}
    chunk = alloc_ptr & 0xFFFFFFFF
    return {"chunk": chunk, "payload": (chunk + 4) & 0xFFFFFFFF,
            "header_value": size & 0xFFFFFFFF,
            "alloc_size": (size + 4) & 0xFFFFFFFF, "success": True}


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


def cache_return_44eb64(buf_ptr: int, cache_insert_ok: bool) -> dict:
    """FUN_44eb64 cache return (slice 227): insert node
    into cache head 0x462354 via FUN_44e3b0 size 0
    (@0x44eb68-44eb6f); chunk = buf-4 (@0x44eb76 lea
    -4(%ebx)); insert ok -> dword[cache_node] := chunk
    (@0x44eb7d); fail -> FUN_44dc8c(chunk) free path
    (@0x44eb82). Returns {chunk, disposition}. Same
    pattern in FUN_44e5a4 flagged branch and FUN_44e688
    clear-walk."""
    chunk = (buf_ptr - 4) & 0xFFFFFFFF
    return {"chunk": chunk,
            "disposition": "cache" if cache_insert_ok else "free"}


def list_remove_44e5a4(head_first: int, head_last: int,
                       head_count: int, node_prev8: int,
                       node_next4: int, head_flags: int,
                       buf_ptr: int,
                       cache_insert_ok: bool) -> dict:
    """FUN_44e5a4 list remove+dispose (slice 227):
    guards: count==0 -> return 0 (@0x44e5b5-44e5c6);
    prev8==0 and next4==0 and count>1 -> return 0
    (unsigned jbe @0x44e5c4 jumps to unlink for
    count<=1 — sole node proceeds; isolated-node
    claim with count>1 refused).
    Unlink fixups (@0x44e5cd-44e5e2). Dispose by head
    flags byte: &1 -> cache_return chunk=buf-4 (insert
    fail -> free chunk) (@0x44e5e5-44e605); &1 clear and
    &4 set -> no free (@0x44e609-44e60c jne skip); else
    FUN_44dc8c(buf) (@0x44e60e-44e610). Node fields
    zeroed + recycled to pool 0x472680 via FUN_44e570
    (@0x44e615-44e62a), count--, return 1. Returns
    {removed, head_first, head_last, count_delta,
    disposition, chunk}."""
    unchanged = {"removed": False,
                 "head_first": head_first & 0xFFFFFFFF,
                 "head_last": head_last & 0xFFFFFFFF,
                 "count_delta": 0, "disposition": None,
                 "chunk": None}
    if (head_count & 0xFFFFFFFF) == 0:
        return unchanged
    if ((node_prev8 & 0xFFFFFFFF) == 0
            and (node_next4 & 0xFFFFFFFF) == 0
            and (head_count & 0xFFFFFFFF) > 1):
        return unchanged
    new_first = (node_next4 & 0xFFFFFFFF
                 if (node_prev8 & 0xFFFFFFFF) == 0
                 else head_first & 0xFFFFFFFF)
    new_last = (node_prev8 & 0xFFFFFFFF
                if (node_next4 & 0xFFFFFFFF) == 0
                else head_last & 0xFFFFFFFF)
    flags = head_flags & 0xFF
    if flags & 1:
        ret = cache_return_44eb64(buf_ptr, cache_insert_ok)
        disposition, chunk = ret["disposition"], ret["chunk"]
        if disposition == "free":
            disposition = "free_chunk"
    elif flags & 4:
        disposition, chunk = "none", None
    else:
        disposition, chunk = "free_buf", buf_ptr & 0xFFFFFFFF
    return {"removed": True, "head_first": new_first,
            "head_last": new_last, "count_delta": -1,
            "disposition": disposition, "chunk": chunk}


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


def list_clear_step_44e688(callback_present: bool, head_flags: int,
                           buf_ptr: int, cache_insert_ok: bool,
                           node_next4: int) -> dict:
    """FUN_44e688 clear-walk node step (slice 229): loop
    head @0x44e69b: ecx = [node+4] next saved first
    (@0x44e69e). Dispose: callback!=0 -> call *cb(buf)
    (@0x44e6a3-44e6a7, no cache/free); flags&1 -> cache
    return chunk=buf-4 (insert fail -> free chunk)
    (@0x44e6ac-44e6c4 / @0x44e6c8-44e6ce); else free buf
    FUN_44dc8c (@0x44e6cc-44e6ce). NOTE: no flags&4 skip
    here (unlike FUN_44e5a4). Then recycle node via
    FUN_44e570(pool, node) (@0x44e6d3-44e6da) — no source
    unlink fixups; ebx := saved next, loop while != 0
    (@0x44e6df-44e6e3). Returns {disposition, chunk,
    recycle: True, continue}."""
    if callback_present:
        disposition, chunk = "callback", None
    elif head_flags & 1:
        ret = cache_return_44eb64(buf_ptr, cache_insert_ok)
        disposition = ("cache" if ret["disposition"] == "cache"
                       else "free_chunk")
        chunk = ret["chunk"]
    else:
        disposition, chunk = "free_buf", buf_ptr & 0xFFFFFFFF
    return {"disposition": disposition, "chunk": chunk,
            "recycle": True,
            "continue": (node_next4 & 0xFFFFFFFF) != 0}


def list_clear_finish_44e688() -> dict:
    """FUN_44e688 clear-walk finish (slice 229): head+0xc
    := 0, head+0x10 := 0 (count), head+8 := [head+0xc]
    (= 0) (@0x44e6e5-44e6f6); return 1 (@0x44e6f9).
    Empty-at-entry (first==0 @0x44e694-44e699 je) reaches
    same finish directly."""
    return {"head_first": 0, "head_last": 0, "count": 0, "ret": 1}


def list_to_array_gate_44e718(count: int) -> dict:
    """FUN_44e718 entry gate (slice 230): esi =
    [head+0x10] count; cmp $1,%eax jle return 1
    (@0x44e726-44e729, SIGNED). count<=1 signed ->
    {action:"noop", ret:1} (list untouched)."""
    if _s32(count & 0xFFFFFFFF) <= 1:
        return {"action": "noop", "ret": 1}
    return {"action": "proceed", "ret": None}


def list_to_array_alloc_44e718(count: int, alloc_ptr: int) -> dict:
    """FUN_44e718 array alloc (slice 230): size =
    count << 2 (@0x44e72f); FUN_44dc20(size)
    (@0x44e732); alloc 0 -> return 0 (@0x44e73b-44e741).
    Returns {alloc_size, success}."""
    size = (count << 2) & 0xFFFFFFFF
    return {"alloc_size": size,
            "success": (alloc_ptr & 0xFFFFFFFF) != 0}


def list_to_array_rebuild_44e718(flags_byte: int, count: int,
                                 insert_results: list) -> dict:
    """FUN_44e718 rebuild loop (slice 230): after collect
    (walk first via +4 storing [node] bufs @0x44e746-
    44e759) + recycle-all + head zero + FUN_4557c9 adopt
    (@0x44e762-44e794), head flags |= 2 (@0x44e79b-44e7a1).
    Loop esi=count dec/cmp -1 @0x44e7ca-44e7ce: FUN_44e3b0
    (head, size 0) per element (@0x44e7a5-44e7a9); ok ->
    [node] := array[i] (@0x44e7c3-44e7c8); fail -> restore
    flags [head]:=ecx, free array FUN_44dc8c, return 0
    (@0x44e7b2-44e7c2). All ok -> restore flags, free
    array, fallthrough return 1 (@0x44e7d0-44e7d9).
    insert_results: per-element insert success bools.
    Returns {ret, inserted, flags_during, flags_final,
    array_freed}."""
    if len(insert_results) < count:
        raise ValueError("insert_results shorter than count")
    flags_during = (flags_byte | 2) & 0xFF
    inserted = 0
    for ok in insert_results[:count]:
        if not ok:
            return {"ret": 0, "inserted": inserted,
                    "flags_during": flags_during,
                    "flags_final": flags_byte & 0xFF,
                    "array_freed": True}
        inserted += 1
    return {"ret": 1, "inserted": inserted,
            "flags_during": flags_during,
            "flags_final": flags_byte & 0xFF, "array_freed": True}


LIST_TO_ARRAY_CALLERS_44E718 = {
    0x4144B7: 0x4644CC, 0x41F73E: 0x465BC8, 0x43ED16: 0x468D9C,
}
"""FUN_44e718 call sites -> list head globals (slice 231):
eax = head global at each site (mov $imm,%eax before
call). Comparator (edx arg) flows through preceding
wrapper calls (FUN_44ddc1/FUN_414744) — identity at
each site UNVERIFIED."""


def list_to_array_sort_4557c9(values: list, comparator) -> list:
    """FUN_4557c9 Watcom qsort (slice 231): base=eax,
    size=ebx=4, compar=ecx saved frame [ebp-0x10]
    (@0x4557d9), num=edx. Quicksort: midpoint shr
    (@0x4558e2), element swaps [edi]<->[ebx]
    (@0x455870-455876), comparator calls via
    call *(%ebp-0x10) style dispatch (@0x45588c),
    insertion thresholds 0x1d/0x2a (@0x4558f3/455919).
    Comparator follows C convention (negative/zero/
    positive). Returns sorted copy; equal-element
    order unspecified in binary (unstable qsort) —
    Python stable sort matches on distinct keys."""
    import functools
    return sorted(values, key=functools.cmp_to_key(comparator))


def list_to_array_convert_44e718(buf_values: list,
                                 comparator) -> list:
    """FUN_44e718 conversion composed (slice 231):
    collect bufs in list order (slice 230), qsort them
    with the caller's comparator (FUN_4557c9 @0x44e794:
    eax=array, ebx=4, edx=count, ecx=comparand from
    44e718's edx arg saved @0x44e71f), rebuild nodes
    in sorted order. Caller gate (count>1 signed)
    applies before this step. Returns sorted bufs."""
    return list_to_array_sort_4557c9(buf_values, comparator)


LIST_TO_ARRAY_COMPARATORS_44E718 = {
    0x4144B7: 0x413B28, 0x41F73E: 0x41F5BC, 0x43ED16: 0x43EB84,
}
"""FUN_44e718 site -> comparator VA (slice 232): edx set
before wrapper calls and preserved to the 44e718 call —
FUN_414744 pushes edx @0x414746, all 6 exits pop it
(0x41479a/4147da/414826/414846/41489b/4148b1);
FUN_44ddc1 pushes edx @0x44ddc2, both exits pop it
(@0x44ddd9/44ddde). No edx writes between wrapper
returns and 44e718 calls at any site."""


def cmp_first_word_41f5bc(a_word: int, b_word: int) -> int:
    """Comparator 0x41f5bc (slice 232): eax=[eax] obj_a,
    bx=zero-ext word[obj_a] (@0x41f5bd-41f5c1); eax =
    zero-ext word[obj_b] (@0x41f5c4-41f5c9); return
    bx-eax (@0x41f5ce) — ascending by first word."""
    return (a_word & 0xFFFF) - (b_word & 0xFFFF)


def cmp_field94_43eb84(a_f94: int, b_f94: int) -> int:
    """Comparator 0x43eb84 (slice 232): eax=[eax] obj_a,
    edx=[edx] obj_b; eax=dword[obj_a+0x94] - dword
    [obj_b+0x94] (@0x43eb88-43eb8e), signed 32-bit
    result. Ascending by field +0x94."""
    return _s32((a_f94 - b_f94) & 0xFFFFFFFF)


def cmp_table_413b28(tbl_a: int, tbl_b: int, fa_word: int,
                     fb_word: int, name_cmp: int) -> int:
    """Comparator 0x413b28 (slice 232): a=[eax], b=[edx];
    ka=word[a+0xcc], kb=word[b+0xcc] zero-extended
    (@0x413b2b-413b3a); si=word[0x464afe+2*ka] vs
    word[0x464afe+2*kb] (@0x413b45-413b4c): differ ->
    return sar16(dword[0x464afc+2*kb]) -
    sar16(dword[0x464afc+2*ka]) (@0x413b55-413b67) —
    i.e. _s16(tbl_b)-_s16(tbl_a) (descending).
    Tie -> fa=word[a+0x11a], fb=word[b+0x11a] (16-bit
    cmp @0x413b6d-413b7b): differ -> return
    (fb&0xffff)-(fa&0xffff) (@0x413b80-413b91).
    Else strcmp(obj_a+0x24, obj_b+0x24) via FUN_44ee30
    (@0x413b97-413b9d) — name_cmp seam input."""
    if (tbl_a & 0xFFFF) != (tbl_b & 0xFFFF):
        return _s16(tbl_b & 0xFFFF) - _s16(tbl_a & 0xFFFF)
    if (fa_word & 0xFFFF) != (fb_word & 0xFFFF):
        return (fb_word & 0xFFFF) - (fa_word & 0xFFFF)
    return name_cmp


def cmp_table_entry_464afe(table_words: list, k: int) -> int:
    """Comparator table entry (slice 233): word at
    0x464afe+2*k sign-extended (sar16 dword[0x464afc+2k]
    @0x413b55-413b64 = _s16 of the u16 at +2). Table
    lives in .bss (VA 0x464afc, RVA 0x64afc in .bss
    0x463000+0xfc00): no file contents, no direct
    writers or pointer constants found by census —
    contents UNVERIFIED, supplied via seam list."""
    return _s16(table_words[k] & 0xFFFF)


def strcmp_44ee30(a: bytes, b: bytes) -> int:
    """FUN_44ee30 word-at-a-time strcmp (slice 233):
    dword compares (@0x44ee38-44ee9d) with zero-byte
    detection ((x-0x01010101)&~x&0x80808080) — equal
    dword containing NUL -> return 0 (@0x44eea4).
    Differing dword -> byte scan low-to-high
    (@0x44eea9-44eec8): first differing byte decides,
    return sbb/or normalized -1/+1 (@0x44eeca-44eece:
    CF from cmp cl,al -> -1 if a_byte<b_byte else +1).
    Standard unsigned C strcmp semantics; end of
    bytes acts as NUL terminator."""
    i = 0
    while True:
        ba = a[i] if i < len(a) else 0
        bb = b[i] if i < len(b) else 0
        if ba != bb:
            return -1 if ba < bb else 1
        if ba == 0:
            return 0
        i += 1


TABLE_464AFE_CENSUS = {
    "va": 0x464AFC, "section": ".bss", "reads": [0x413B45, 0x413B4C,
                                                 0x413B55, 0x413B5B],
    "writers_found": 0,
}
"""Comparator table census (slice 234): VA 0x464afc in
.bss (zero-init). Whole-file byte scans: disp32 patterns
fc4a4600/fe4a4600 occur ONLY at the 4 comparator read
sites (file offsets 0x12f48-0x12f5d); pointer constants
0x00464afc/0x00464afe absent; arithmetic bases
0x464000/0x464800/0x464a00 absent. No static writer
exists; computed-pointer runtime stores not excluded
(UNVERIFIED remainder)."""


def cmp_table_413b28_bsszero(fa_word: int, fb_word: int,
                             name_cmp: int) -> int:
    """Comparator 0x413b28 under BSS-zero table (slice
    234): primary table words both 0 (equal -> tie
    @0x413b53 je) so decision falls to +0x11a word
    (descending unsigned diff @0x413b80-413b91), then
    strcmp seam. Delegates to cmp_table_413b28(0,0,...)
    — valid exactly while TABLE_464AFE_CENSUS holds."""
    return cmp_table_413b28(0, 0, fa_word, fb_word, name_cmp)


GRID_FLAG_CENSUS_404D38 = {
    0: {"set": [], "clear": [], "veto_masks": [0x1D, 0x5F, 0x5D, 0x09]},
    1: {"set": [], "clear": [], "veto_masks": [0x5F]},
    2: {"set": [], "clear": [0x40DDEF, 0x415FF8, 0x4181D1, 0x42446F],
        "veto_masks": [0x1D, 0x5F, 0x5D]},
    3: {"set": [0x42386B, 0x4268E6], "clear": [],
        "veto_masks": [0x1D, 0x5F, 0x5D, 0x09]},
    4: {"set": [], "clear": [0x41C967, 0x41CA40, 0x43DC61],
        "veto_masks": [0x1D, 0x5F, 0x5D]},
    6: {"set": [], "clear": [], "veto_masks": [0x5F, 0x5D]},
}
"""Per-bit grid-flag census (slice 237): bit3 SET only by
FUN_404d9c fills (edx=8; rect from FUN_4267dc, gated
testb $0x40,obj+0xda @0x423852); bit2/bit4 CLEARED via
FUN_404d68 (edx masks 0x04/0x10 at listed sites — all
call sites census-complete for both helpers); bits
0/1/6 have no setter/clearer in census (direct grid
stores elsewhere not excluded — UNVERIFIED remainder).
Veto masks from GATE1_CALLER_BYTES_40FD70 (slice 223)."""


def gate1_veto_bits_40fd70(caller_byte: int) -> tuple:
    """Gate1 veto bits (slice 237): bit indices set in
    the caller byte (cell vetoed iff flag & byte != 0,
    cell_predicate_4100a8). 0x1d->(0,2,3,4),
    0x5f->(0,1,2,3,4,6), 0x5d->(0,2,3,4,6), 0x09->(0,3)."""
    b = caller_byte & 0xFF
    return tuple(i for i in range(8) if b & (1 << i))


def _sar16_hi(dword: int) -> int:
    """sar $0x10 of a dword = signed high word."""
    return _s16((dword >> 16) & 0xFFFF)


def fill_rect_dims_4267dc(unit_b8: int, unit_b6: int, loc10: int,
                          loc0e: int, loc08: int, loc06: int) -> tuple:
    """FUN_4267dc dimension arithmetic (slice 238): width
    ebx = sar16(dword[unit+0xb8]) + sar16(dword[local+0x10])
    - sar16(dword[local+0x08]) (@0x426802-426817); height
    eax = sar16(dword[local+0x0e]) + sar16(dword[unit+0xb6])
    - sar16(dword[local+0x06]) (@0x426819-426834). Locals:
    +0x10 rect from FUN_4466cc([unit+8] subobj+8 copy),
    +0x08 rect from FUN_445384([unit+8]) — both UNVERIFIED
    transform seams. FUN_44add0 then packs rect2 words
    (height@+0, width@+2) (@0x44adf8-44adfc). Returns
    (width, height) signed."""
    width = _sar16_hi(unit_b8) + _sar16_hi(loc10) - _sar16_hi(loc08)
    height = _sar16_hi(loc0e) + _sar16_hi(unit_b6) - _sar16_hi(loc06)
    return (width, height)


def fill_rect_pack_4267dc(out_rect: tuple) -> tuple:
    """FUN_4267dc final pack (slice 238): out_rect =
    (x,y,w,h) raw words at local+0x18 (post FUN_40519c
    transform seam). width_cx = movswl(word[x] -
    word[w]) (@0x426883-426891, movswl @0x4268a8); height
    = movswl(word[y] - word[h]) (@0x426899-4268ab);
    bx = sar16(dword[out+4]) = _s16(h) (@0x42688d-4268a3);
    dx = sar16(dword[local+0x1a]) = _s16(w) (@0x4268ae
    dword reload superseding xor @0x426893, sar @0x4268b7;
    R1-found). FUN_44b0b0 packs (dx, bx, cx, height) then
    FUN_44b0c8 copies 8B to caller out (@0x4268ba-4268c3).
    Returns pack4_words tuple."""
    x, y, w, h = (_s16(out_rect[0]), _s16(out_rect[1]),
                  _s16(out_rect[2]), _s16(out_rect[3]))
    return pack4_words(w, h, x - w, y - h)


def pixel_to_grid_40519c(src_word0: int, src_word1: int,
                         cam_dword_e6: int, cam_dword_e8: int,
                         maphdr_gw: int, maphdr_gh: int) -> tuple:
    """FUN_40519c pixel->grid point (slice 239): src=
    eax/ecx rect (only words 0/1 read), dst=edx/ebx.
    gx = trunc16(movswl word[src] + sar16([0x4635e6]))
    (@0x4051a3-4051be); gy = trunc8(sar16(dword[src]) +
    sar16([0x4635e8])) (@0x4051c1-4051dd) — camera offset
    globals [0x4635e6]/[0x4635e8]. Clamps (16-bit unsigned
    jb): gx_word >= gw (word[maphdr+4]) -> gw-1
    (@0x4051e1-4051f6); gy_word >= gh (word[maphdr+6]) ->
    gh-1 (@0x4051f9-40520f). Negative quotients wrap to
    large u16 and clamp high. Returns (gx, gy) raw words;
    dst w/h untouched."""
    gx = _trunc_div(_s16(src_word0 & 0xFFFF)
                    + _sar16_hi(cam_dword_e6), 16)
    gy = _trunc_div(_s16(src_word1 & 0xFFFF)
                    + _sar16_hi(cam_dword_e8), 8)
    gw = maphdr_gw & 0xFFFF
    gh = maphdr_gh & 0xFFFF
    if (gx & 0xFFFF) >= gw:
        gx = gw - 1
    if (gy & 0xFFFF) >= gh:
        gy = gh - 1
    return (gx & 0xFFFF, gy & 0xFFFF)


def point_add_clamp_40521c(src_w0: int, src_w1: int, add_x: int,
                           add_y: int, mapw: int,
                           maph: int) -> tuple:
    """FUN_40521c point add+clamp (slice 240): ecx =
    zero-extended word[src] (@0x40521f-405222), edx += ecx;
    ecx = zero-extended word[src+2], ebx += ecx
    (@0x405224-40522a). Clamp signed: edx<0 -> 0
    (@0x40522c-405232); edx > maphdr word0 (jle keep
    @0x40523a-405245) -> mapw. ebx<0 -> 0; ebx > maphdr
    word2 -> maph (@0x405249-405265). Stores low words
    in place (@0x405267-40526a). Returns (x, y) raw."""
    x = _s32((src_w0 & 0xFFFF) + _s32(add_x & 0xFFFFFFFF))
    y = _s32((src_w1 & 0xFFFF) + _s32(add_y & 0xFFFFFFFF))
    mw, mh = mapw & 0xFFFF, maph & 0xFFFF
    if x < 0:
        x = 0
    elif x > mw:
        x = mw
    if y < 0:
        y = 0
    elif y > mh:
        y = mh
    return (x & 0xFFFF, y & 0xFFFF)


def camera_point_add_40508c(src_w0: int, src_w1: int,
                            cam_x: int, cam_y: int) -> tuple:
    """FUN_40508c world->screen point (slice 241): dst =
    src + cam_point[0x4635e8] word-wise (@0x405093-4050af:
    cx=word[e8], dx=word[src] zero-extended adds, word
    stores). Returns (x, y) raw words."""
    return (((src_w0 & 0xFFFF) + (cam_x & 0xFFFF)) & 0xFFFF,
            ((src_w1 & 0xFFFF) + (cam_y & 0xFFFF)) & 0xFFFF)


def camera_point_sub_4050b8(src_w0: int, src_w1: int,
                            cam_x: int, cam_y: int) -> tuple:
    """FUN_4050b8 screen->world point (slice 241): dst =
    src - cam_point[0x4635e8] (@0x4050bf-4050d5 subs).
    Returns (x, y) raw words (u16 wrap)."""
    return (((src_w0 & 0xFFFF) - (cam_x & 0xFFFF)) & 0xFFFF,
            ((src_w1 & 0xFFFF) - (cam_y & 0xFFFF)) & 0xFFFF)


def camera_load_4065ae(flag_word: int, cam_pt: tuple,
                       src_pt: tuple) -> tuple:
    """FUN_4065ae camera load (slice 241): gated word
    [0x45e23a] != 0 (cmpw je skip @0x40659f-4065a7):
    FUN_44ae08(cam_pt_addr, src=[0x46431c]) 8-byte copy
    (@0x4065a9-4065b5), then word[0x45e23a] := bx (0)
    (@0x4065b3 xor ebx; @0x4065ba). Returns (new_cam_pt,
    new_flag_word)."""
    if (flag_word & 0xFFFF) == 0:
        return (tuple(cam_pt), flag_word & 0xFFFF)
    return (tuple(src_pt), 0)


def scroll_absdiff_40534c(a_sar: int, b_sar: int) -> int:
    """FUN_40534c abs diff (slice 243): eax = sar16
    ([0x46432e]) - sar16([0x464332]) (@0x405376-405387);
    cltd/xor/sub abs idiom (@0x405389-40538c) = |a-b|.
    Same for ecx with [0x464334]/[0x464330] (@0x405398-
    4053a8)."""
    return abs(a_sar - b_sar)


def _scroll_axis_40534c(value: int, diff: int, thresh: int,
                        half_src: int) -> int:
    """One scroll axis (slice 243): diff < thresh
    (signed jge else-branch @0x4053ac-4053b2) -> value =
    trunc(value*80/100) (lea 5x, shl 4, idiv 100
    @0x4053b4-4053d0); else diff >= trunc2(half_src)
    (sar31/sub/sar1 idiom @0x4053dc-4053e8, cmp jl skip
    @0x4053f6-4053f8) -> value += 2."""
    if diff < thresh:
        return _trunc_div(value * 80, 100)
    if diff >= _trunc_div(half_src, 2):
        return value + 2
    return value


def scroll_step_40534c(esi_in: int, edi_in: int, diff_b: int,
                       thresh_32c: int, half_338: int, diff_c: int,
                       thresh_328: int, half_33c: int) -> tuple:
    """FUN_40534c scroll step (slice 243): esi axis via
    _scroll_axis (thresh [0x46432c], half [0x464338]),
    edi axis likewise ([0x464328]/[0x46433c]); clamp both
    to [1,40] (@0x405436-40545e cmp $1/$0x28); overrides:
    ebp<=1 -> esi=ebp (@0x40545e-405463), ecx<=1 ->
    edi=ecx (@0x405465-40546a) where ebp=diff_b,
    ecx=diff_c copies. Stores [0x464324]:=esi,
    [0x464320]:=edi done by caller seam. Returns
    (esi_out, edi_out) signed."""
    esi = _scroll_axis_40534c(esi_in, diff_b, thresh_32c, half_338)
    edi = _scroll_axis_40534c(edi_in, diff_c, thresh_328, half_33c)
    esi = 1 if esi < 1 else (40 if esi > 40 else esi)
    edi = 1 if edi < 1 else (40 if edi > 40 else edi)
    if diff_b <= 1:
        esi = diff_b
    if diff_c <= 1:
        edi = diff_c
    return (esi, edi)


def scroll_signs_40547f(word32: int, word36: int, word30: int,
                        word34: int, esi_step: int,
                        edi_step: int) -> tuple:
    """FUN_40534c apply signs (slice 243): edx = edi_step
    negated iff _s16(word32) <= _s16(word36) (jle jumps
    to neg block @0x40547f-405481; fallthrough keeps
    @0x40547b — R1-found); eax = esi_step negated iff
    _s16(word30) <= _s16(word34) (jle @0x405483-405490 ->
    neg @0x4054b0). Returns (eax_arg, edx_arg) for
    FUN_4058d0 (stores [0x464324]/[0x464320] before call
    @0x405494-4054aa)."""
    edx = -edi_step if _s16(word32 & 0xFFFF) <= _s16(word36 & 0xFFFF) \
        else edi_step
    eax = -esi_step if _s16(word30 & 0xFFFF) <= _s16(word34 & 0xFFFF) \
        else esi_step
    return (eax, edx)


def camera_apply_x_4058d0(cam_x: int, step_x: int, mapw: int,
                          rect_dword_a: int, glob332_dword: int,
                          rect_dword_c: int) -> int:
    """FUN_4058d0 camera-x apply+clamp (slice 244): dx =
    word[cam_x]+step_x stored low word (@0x4058f7-405910);
    signed16(dx)<0 -> 0 (@0x405917-40591e). Else ebx =
    word[mapw] - sar16(rect_dword_a) (@0x405927-405938);
    edx = sar16(glob332_dword); edx<=ebx (jle skip
    @0x405943-405945) keep; else word = (mapw -
    rect_dword_c) & 0xffff (@0x405947-405950). Returns
    new cam_x word."""
    x = (cam_x + step_x) & 0xFFFF
    if _s16(x) < 0:
        return 0
    bound = (mapw & 0xFFFF) - _sar16_hi(rect_dword_a)
    if _sar16_hi(glob332_dword) <= bound:
        return x
    return (mapw - rect_dword_c) & 0xFFFF


def camera_apply_y_4058d0(cam_y: int, step_y: int, maph: int,
                          rect_dword_c: int, glob334_dword: int,
                          rect_dword_e: int) -> int:
    """FUN_4058d0 camera-y apply+clamp (slice 244): dy =
    word[cam_y]+step_y (@0x405900-405910); signed16<0 ->
    0 (@0x405956-405962). Else ebx = word[maph] -
    sar16(rect_dword_c) (@0x40596b-40597d); edx =
    sar16(glob334_dword); edx<=ebx (jle skip @0x405988-
    40598a) keep; else word = (maph - rect_dword_e) &
    0xffff (@0x40598c-405996). glob334_dword here is the
    post-x-update cam rect dword. Returns new cam_y."""
    y = (cam_y + step_y) & 0xFFFF
    if _s16(y) < 0:
        return 0
    bound = (maph & 0xFFFF) - _sar16_hi(rect_dword_c)
    if _sar16_hi(glob334_dword) <= bound:
        return y
    return (maph - rect_dword_e) & 0xFFFF


def obj_rect_copy_448520(obj_rect_words: tuple) -> tuple:
    """FUN_448520 object rect copy (slice 245): ebx=eax
    obj, eax=edx out, edx=obj+8 (@0x448521-448525); call
    FUN_44b0c8 8-byte copy (@0x448528). Rect lives at
    obj+8 (words x@+8,y@+0xa,w@+0xc,h@+0xe seam). Returns
    copied words via copy8_words."""
    return copy8_words(obj_rect_words)


def obj_rect_diff_pack_448530(obj_words: tuple,
                              obj2_words: tuple) -> tuple:
    """FUN_448530 rect difference pack (slice 245):
    obj2 defaults to [0x461ef8] when edx==0 (@0x448535-
    448539, caller seam). ebx = sar16(dword[obj+0xc])
    pushed (@0x44853f-44854c); bx = word[obj+0x12] -
    word[obj2+0x12] (@0x44854d-448555, movswl @0x448560);
    ax = word[obj+0x10] - word[obj2+0x10] (@0x448551-
    44855e, movswl @0x448563); cx = sar16(dword[obj+0xa])
    (@0x448542-44855b). FUN_44b0b0 packs (dx, bx, cx,
    stack) into out=ebx-arg (@0x448566-448568): words
    (obj[4]-obj2[4], obj[5]-obj2[5], sar_hi(obj[1]),
    sar_hi(obj[2])) with obj[i] = word at +8+2i."""
    return pack4_words(obj_words[4] - obj2_words[4],
                       obj_words[5] - obj2_words[5],
                       _sar16_hi((obj_words[1] & 0xFFFF)
                                 | ((obj_words[2] & 0xFFFF) << 16)),
                       _sar16_hi((obj_words[2] & 0xFFFF)
                                 | ((obj_words[3] & 0xFFFF) << 16)))


def current_obj_init_426b7c(alloc_result: int) -> dict:
    """Current-object init (slice 246): [0x4661f0] := 0
    (@0x426b8e); eax = FUN_446c40(ecx=3, edx=0x46087c,
    ebx=[0x4635ec]) (@0x426b7f-426b99); [0x4661ec] :=
    eax (@0x426b9e); test jne success-skip (@0x426ba3).
    Returns assignments {0x4661EC, 0x4661F0} + success."""
    r = alloc_result & 0xFFFFFFFF
    return {0x4661EC: r, 0x4661F0: 0, "success": r != 0}


def current_obj_clear_426c24(edx_value: int) -> dict:
    """Current-object clear (slice 246): list head
    0x4661d8 cleared via FUN_44e670 (@0x426c26-426c2b);
    eax=[0x4661ec], edx=0, call FUN_44735c (@0x426c30-
    426c37); eax=[0x4661c8]; [0x4661ec] := edx
    (@0x426c41) — edx is the xor-zeroed value unless
    FUN_44735c clobbers it (UNVERIFIED seam). Returns
    assignment {0x4661EC}."""
    return {0x4661EC: edx_value & 0xFFFFFFFF}


def object_create_446c40(type_word: int, node_ptr: int) -> dict:
    """FUN_446c40 object create (slice 247): ecx &= 0xffff
    type (@0x446c44); node = FUN_446d8c(type) (@0x446c4a);
    node==0 -> return 0 (@0x446c51-446c53 je). Else memset
    local 0x14, word=4 block -> FUN_447ca0(node, block,
    ebx=0xffff) (@0x446c55-446c7a); memset second block,
    word=3 -> FUN_447ca0(node, block, ebx=1)
    (@0x446c7f-446c9f); return node (@0x446ca4). node_ptr
    is the FUN_446d8c seam result. Returns {ret, success,
    init_words} (init_words None on fail)."""
    if (node_ptr & 0xFFFFFFFF) == 0:
        return {"ret": 0, "success": False, "init_words": None,
                "type_word": type_word & 0xFFFF}
    return {"ret": node_ptr & 0xFFFFFFFF, "success": True,
            "init_words": (4, 3), "type_word": type_word & 0xFFFF}


def object_create_linked_446cac(type_word: int, node_ptr: int,
                                linked_result: int) -> dict:
    """FUN_446cac linked create (slice 247): frame zeroed
    0x128 (@0x446cc4), [esp+0xce]=1 (@0x446cd0), call
    FUN_445374(src, &frame+0xc4) (@0x446cde); node =
    FUN_446c40(type&0xffff, frame) (@0x446ce5-446cef);
    node!=0 -> dword[node+0xb2] = FUN_4468a4(src)
    (@0x446cfc-446d03); return node (@0x446d09)."""
    node = node_ptr & 0xFFFFFFFF
    return {"ret": node, "success": node != 0,
            "field_b2": (linked_result & 0xFFFFFFFF
                         if node != 0 else None)}


CLONE_DEFAULT_FN_446E6D = 0x447570
"""Clone default fn ptr @0x446e6d (slice 248)."""


def clone_word38_446e6d(parent_plus40_is_null: bool,
                        parent_byte40: int,
                        lookup_result: int) -> tuple:
    """Clone +0x38 selection (slice 248): ebx =
    parent+0x40; je default when ebx==0 (@0x446e58-446e5b);
    dl = byte[parent+0x40]; dl==0 -> default (@0x446e61-
    446e66 je); dl==0x2d -> default (cmp jne lookup
    @0x446e68-446e6b); else eax = FUN_447fbc(parent+0x40)
    (@0x446e76-446e7d), eax==0 -> fail return 0
    (@0x446e80-446e98). Returns (value38, success)."""
    if parent_plus40_is_null or (parent_byte40 & 0xFF) in (0, 0x2D):
        return (CLONE_DEFAULT_FN_446E6D, True)
    r = lookup_result & 0xFFFFFFFF
    return (r, r != 0)


def clone_strlen_a4_446edd(s: bytes) -> int:
    """Clone +0xa4 length (slice 248): repnz scasb for
    NUL from FUN_44dc9c result (@0x446ece-446ed8):
    ecx = strlen+1 including terminator. Returns
    len(s)+1 (s = C string bytes without terminator)."""
    return len(s) + 1


def clone_sar_a8_446eec(dword_d0: int) -> int:
    """Clone +0xa8 (slice 248): sar16(dword
    [parent+0xd0]) (@0x446ee3-446eec)."""
    return _sar16_hi(dword_d0)


def name_lookup_447fbc(entries: list, query: bytes) -> int:
    """FUN_447fbc name lookup (slice 249): walk registry
    list [0x47174c] (@0x447fc2-447fe8): entry = [node]
    (@0x447fcc); strcmp(entry_name, query) via
    FUN_453cd7 (@0x447fd0-447fd2); equal -> return
    dword[entry+0x20] (@0x447fdb); else next=[node+4].
    List exhausted -> return 0 (@0x447fea). entries =
    [(name_bytes, fn_ptr), ...] in list order; first
    match wins. Equality via FUN_453cd7 case-insensitive
    compare == 0 (slice 249 fix, R1-proved)."""
    for name, fn in entries:
        if strcmpi_453cd7(name, query) == 0:
            return fn & 0xFFFFFFFF
    return 0


def registry_remove_447f40(entries: list, query: bytes) -> tuple:
    """FUN_447f40 registry remove (slice 250): walk list
    [0x47174c]; strcmpi(entry_name, query) (@0x447f4f-
    447f53); hit -> FUN_44e5a4(head=0x471744, node)
    remove+dispose, return 0 (@0x447f5c-447f68); miss ->
    delay(0x271a) path (@0x447f75-447f82). entries =
    [(name, fn), ...]. Returns (new_entries, removed)."""
    out = []
    removed = False
    for name, fn in entries:
        if not removed and strcmpi_453cd7(name, query) == 0:
            removed = True
            continue
        out.append((name, fn))
    return (out, removed)


def registry_validate_447f10(names: list,
                             validate_results: list) -> tuple:
    """FUN_447f10 batch validate (slice 250): stride-0x24
    entry array; per entry first byte==0 stops
    (@0x447f12-447f18 je done); FUN_447e9c(entry,
    entry+0x20) != 0 -> error exit (@0x447f1c-447f28);
    advance while byte[entry+0x24] != 0 (@0x447f30-
    447f38). names = first bytes presence list (nonzero
    name = continue), validate_results per-entry returns.
    Returns (error_index_or_None, visited_count)."""
    visited = 0
    for i, name in enumerate(names):
        if not name:
            break
        visited += 1
        if validate_results[i] != 0:
            return (i, visited)
    return (None, visited)


def registry_register_447e9c(entries: list, name: bytes,
                             fn: int, alloc_ok: bool = True) -> tuple:
    """FUN_447e9c registry register (slice 251): ecx =
    name, edi = fn (@0x447ea0-447ea2); found =
    FUN_447fbc(name) (@0x447ea4); found != 0 -> dup
    rejected: delay-report(3) (@0x447ead-447eb7),
    return found (error, nonzero) (@0x447eab je miss).
    Miss -> insert into head 0x471744 via
    FUN_44e3b0(elem 0x24) (@0x447ec4-447ece); alloc
    fail -> delay(0x2710) (@0x447ed7-447ee3); success:
    copy name (<=0x20) into entry, byte[+0x1f]=0,
    dword[+0x20]=fn (@0x447ef5-447f06), return 0.
    Returns (new_entries, ret_eax, inserted). eax after
    the delay calls is a callee seam (UNVERIFIED);
    dup error modeled as the nonzero found ptr."""
    found = name_lookup_447fbc(entries, name)
    if found != 0:
        return (list(entries), found, False)
    if not alloc_ok:
        return (list(entries), 0, False)
    return (list(entries) + [(name, fn & 0xFFFFFFFF)], 0, True)


def registry_remove_batch_447f90(entries: list,
                                 names: list) -> tuple:
    """FUN_447f90 batch remove (slice 251): stride-0x24
    array; byte[entry]==0 stops (@0x447f92-447f98);
    per entry eax=FUN_447f40(name) (@0x447f9a-447f9c);
    eax==0 (removed) -> advance while
    byte[entry+0x24]!=0 (@0x447fad-447fb5); eax!=0 ->
    error exit FUN_44ad44 (@0x447fa1-447faa). Miss eax
    flows from FUN_44abe0 return (callee seam,
    UNVERIFIED); modeled as error-on-miss. Returns
    (new_entries, error_index_or_None, visited)."""
    cur = list(entries)
    visited = 0
    for i, name in enumerate(names):
        if not name:
            break
        visited += 1
        cur, gone = registry_remove_447f40(cur, name)
        if not gone:
            return (cur, i, visited)
    return (cur, None, visited)


def obj_register_callback_448080(old_be: int,
                                 new_node: int) -> dict:
    """FUN_448080 object callback register (slice 251):
    ecx = obj, esi = name (@0x448083-448085); edx =
    dword[obj+0xbe] (@0x448087); !=0 -> FUN_443d84(old)
    free (@0x44808d-448093); edx = 0x447ff4 fn
    (@0x448098); ebx = obj, eax = name; node =
    FUN_443c5c (@0x44809d-4480a1); dword[obj+0xbe] =
    node (@0x4480a6). Returns {stored_be, freed_old}.
    Sibling @0x4480b0 uses fn 0x448040 via FUN_443c6c
    (edx default 1 when eax==0)."""
    node = new_node & 0xFFFFFFFF
    return {"stored_be": node,
            "freed_old": (old_be & 0xFFFFFFFF) != 0}


PE_IMAGE_BASE = 0x400000
REGISTRY_TABLE_VEH_VA = 0x460CEC
REGISTRY_TABLE_VEH2_VA = 0x4614CC
MAP_CLASS_REGISTER = (b"vehMap", 0x426E30, 0x4609A8, 0x45C5C4)
"""Static registry tables (slice 252): table A @0x460cec
fed to FUN_447f10 @0x42a2c5 and FUN_447f90 @0x42a6a3;
table B @0x4614cc fed to FUN_447f10 @0x438115. Single
register @0x426b4b: name ptr slot [0x4609a8] -> string
at 0x45c5c4, fn 0x426e30."""


def pe_va_to_offset(data: bytes, va: int):
    """PE VA -> file offset (slice 252): parse section
    headers (extent = max(VirtualSize, SizeOfRawData);
    Watcom VirtualSize may be 0). Returns None when the
    VA is unmapped (e.g. .bss)."""
    if len(data) < 0x40:
        return None
    (pe_off,) = struct.unpack_from("<I", data, 0x3C)
    (nsec,) = struct.unpack_from("<H", data, pe_off + 6)
    (opt_size,) = struct.unpack_from("<H", data, pe_off + 20)
    rva = va - PE_IMAGE_BASE
    for i in range(nsec):
        o = pe_off + 24 + opt_size + i * 40
        vsz, sva, rsz, rptr = struct.unpack_from("<IIII", data, o + 8)
        extent = max(vsz, rsz)
        if sva <= rva < sva + extent:
            return rptr + (rva - sva)
    return None


def parse_registry_table(data: bytes, table_va: int,
                         max_entries: int = 256) -> list:
    """Static 0x24-stride registry table (slice 252):
    entries {name char[0x20] NUL-terminated, fn u32
    @+0x20}; walks until first byte == 0 (the
    FUN_447f10/FUN_447f90 stop condition). Returns
    [(name_bytes, fn_va), ...] excluding terminator."""
    out = []
    for i in range(max_entries):
        off = pe_va_to_offset(data, table_va + i * 0x24)
        if off is None or off + 0x24 > len(data):
            break
        raw = data[off:off + 0x24]
        if raw[0] == 0:
            break
        name = raw[:0x20].split(b"\0")[0]
        (fn,) = struct.unpack_from("<I", raw, 0x20)
        out.append((name, fn))
    return out


def frame_fill_445374(src_words: tuple) -> tuple:
    """FUN_445374 frame fill (slice 253): ebx=edx dst,
    edx=eax src, eax=dst (@0x445375-445379), call
    FUN_44b0c8 (@0x44537b) — 8-byte copy src->dst.
    Used by FUN_446cac to fill frame+0xc4 from src.
    Returns copied words via copy8_words."""
    return copy8_words(src_words)


def obj_subcopy_445384(src_words_at_plus_e: tuple) -> tuple:
    """FUN_445384 object sub-copy (slice 253): ebx=eax
    obj, eax=edx dst (@0x445385-445387); edx =
    dword[obj+0xaa] + 0xe (@0x445389-44538f); call
    FUN_44b0c8 — 8-byte copy from *(obj+0xaa)+0xe to
    dst (@0x445392). src_words_at_plus_e = the 4 words
    at that buffer. Returns copied words."""
    return copy8_words(src_words_at_plus_e)


def walker_node_44539c(edi: int, esi: int, flag18: int,
                       w8: int, wa: int, w14: int, w16: int,
                       w1e: int, w20: int, w22: int,
                       lookup68: int) -> dict:
    """FUN_44539c per-node transform (slice 253): edi =
    arg1 eax, esi = arg2 edx (@0x4453a0-4453a2);
    flag byte at node+0x18, test bit0 (@0x4453c3-4453c9).
    bit0 set: word+0xa += esi, word+8 += edi (16-bit,
    @0x4453cb-4453dd); FUN_446744(node) result unused
    (@0x4453db-4453e1 seam); word+0x68 =
    FUN_44b244(node, dword[node+0x1a]+0x10) low word
    (@0x4453e6-4453f6, lookup68 seam); bit2 set ->
    word+0x14 = word+0x16 - word+0xa (@0x4453f3-445409);
    word+0x1e != 0 -> word+0x20 += edi,
    word+0x22 += esi (@0x44540d-445424).
    bit0 clear + bit2 set -> unlink FUN_44e2d8
    (@0x44542a-445436). Returns updated word dict +
    removed flag (unchanged fields echoed)."""
    out = {8: w8 & 0xFFFF, 0xA: wa & 0xFFFF, 0x14: w14 & 0xFFFF,
           0x16: w16 & 0xFFFF, 0x1E: w1e & 0xFFFF,
           0x20: w20 & 0xFFFF, 0x22: w22 & 0xFFFF,
           0x68: 0, "removed": False}
    flag = flag18 & 0xFF
    if flag & 0x01:
        out[0xA] = (wa + esi) & 0xFFFF
        out[8] = (w8 + edi) & 0xFFFF
        out[0x68] = lookup68 & 0xFFFF
        if flag & 0x04:
            out[0x14] = (w16 - out[0xA]) & 0xFFFF
        if w1e & 0xFFFF:
            out[0x20] = (w20 + edi) & 0xFFFF
            out[0x22] = (w22 + esi) & 0xFFFF
    elif flag & 0x04:
        out["removed"] = True
    return out


TIMER_IAT_4731E8 = ("KERNEL32.dll", "GetTickCount")
"""FUN_444d10 target (slice 254): IAT slot 0x4731e8
resolved via the PE import table to KERNEL32
GetTickCount — milliseconds since boot, u32 wrap
(~49.7 day period)."""


def pe_import_at(data: bytes, iat_va: int):
    """PE import name at an IAT VA (slice 254): walk the
    import directory (data dir 1), matching each thunk
    slot's FirstThunk RVA. Returns (dll, name) or None;
    ordinal imports return (dll, 'ordinal#N')."""
    if len(data) < 0x40:
        return None
    (pe_off,) = struct.unpack_from("<I", data, 0x3C)
    (opt_size,) = struct.unpack_from("<H", data, pe_off + 20)
    imp_rva = struct.unpack_from("<I", data, pe_off + 24 + 104)[0]
    base = pe_va_to_offset(data, PE_IMAGE_BASE + imp_rva)
    if base is None:
        return None
    target_rva = iat_va - PE_IMAGE_BASE
    for i in range(64):
        o = base + i * 20
        if o + 20 > len(data):
            return None
        oft, _ts, _fwd, name_rva, ft = struct.unpack_from(
            "<IIIII", data, o)
        if oft == 0 and ft == 0:
            return None
        name_off = pe_va_to_offset(data, PE_IMAGE_BASE + name_rva)
        if name_off is None:
            continue
        dll = data[name_off:].split(b"\0")[0].decode("latin1")
        src_rva = oft if oft else ft
        for j in range(4096):
            slot_off = pe_va_to_offset(data, PE_IMAGE_BASE + ft + j * 4)
            ent_off = pe_va_to_offset(data, PE_IMAGE_BASE + src_rva + j * 4)
            if slot_off is None or ent_off is None:
                return None
            if ft + j * 4 == target_rva:
                (ent,) = struct.unpack_from("<I", data, ent_off)
                if ent & 0x80000000:
                    return (dll, "ordinal#%d" % (ent & 0xFFFF))
                no = pe_va_to_offset(data, PE_IMAGE_BASE + ent)
                if no is None:
                    return None
                return (dll, data[no + 2:].split(b"\0")[0].decode("latin1"))
            (ent,) = struct.unpack_from("<I", data, ent_off)
            if ent == 0:
                break
    return None


def timer_now_444d10(tick_result: int) -> int:
    """FUN_444d10 timer read (slice 254): call *
    [0x4731e8] = GetTickCount (@0x444d12), regs saved/
    restored. Returns the millisecond tick count as
    u32 (OS seam input)."""
    return tick_result & 0xFFFFFFFF


def tick_delta_4019d5(now: int, last: int) -> int:
    """Tick delta (slice 254): eax = FUN_444d10() -
    [0x46339c] (@0x4019d5-4019e6) — 32-bit unsigned
    subtract, wraps with the GetTickCount period."""
    return (now - last) & 0xFFFFFFFF


def last_tick_init_401948(wait_result: int, now: int) -> dict:
    """Last-tick init store (slice 254): call
    *[0x4732b8] (USER32 IsIconic slot, resolved)
    test jne (@0x401935-401943); now = FUN_444d10()
    (@0x401943); [0x46339c] := eax (@0x401948). Store
    happens only when wait_result != 0. Returns
    assignment dict or {} when skipped."""
    if (wait_result & 0xFFFFFFFF) == 0:
        return {}
    return {0x46339C: now & 0xFFFFFFFF}


def last_tick_reset_402496(now: int) -> dict:
    """Last-tick reset store (slice 254): now =
    FUN_444d10() (@0x40248c); [0x46339c] := eax
    (@0x402496); word [0x45e14e] := 1 (edx=1
    @0x402491-40249b). Caller gates (@0x40247d-40248a)
    are a seam. Returns both assignments."""
    return {0x46339C: now & 0xFFFFFFFF, 0x45E14E: 1}


LAST_TICK_WRITERS_46339C = {
    0x401948: "wait_gated_init", 0x402496: "reset",
}
"""[0x46339c] writers (slice 254): complete store
census (two sites)."""


def flags_climb_4485d4(node) -> int:
    """FUN_4485d4 flags climb (slice 255): while
    byte[node+0x20]&1 and dword[node+2] (parent)
    != 0, node = parent (@0x4485d4-4485e7); return
    bit0 of the final node's flags word as 0/1
    (setne @0x4485e9-4485ed). node = dict with
    'flags' (dword@+0x20) and 'parent' keys."""
    cur = node
    while (cur["flags"] & 1) and cur.get("parent") is not None:
        cur = cur["parent"]
    return 1 if (cur["flags"] & 1) else 0


def init_leaf_gate_447bc8(mask: int, flags20: int,
                          climb_result: int,
                          block_word0: int) -> dict:
    """FUN_447bc8 leaf gate (slice 255): mask==0xffff
    -> pass (@0x447bcf-447bd5). Else flags =
    dword[node+0x20] (@0x447bd7); mask&1 and
    FUN_4485d4(node)==0 -> flags bit0 cleared
    (dl&=0xfe @0x447bdf-447be9). mask&0x8000
    (bh&0x80 @0x447bec): pass iff
    (mask&0x7fff)&flags != 0 (@0x447bf1-447bf6);
    else pass iff (flags&mask)==mask
    (@0x447bfe-447c02); fail -> ret 0. Pass +
    word[block]==3 (@0x447c0a-447c0e): climb==0 ->
    byte[node+0x21] |= 2, ret 1 (@0x447c12-447c27);
    climb!=0 -> deep apply (seam). Pass +
    word!=3 -> deep apply (FUN_44b1f8 rect path
    @0x447c2e+, seam). Returns {gate, eff_flags,
    deep, word3_fast, set_bit21}."""
    m = mask & 0xFFFF
    flags = flags20 & 0xFFFFFFFF
    eff = flags
    if m != 0xFFFF and (m & 1) and climb_result == 0:
        eff = flags & ~1
    if m == 0xFFFF:
        gate = True
    elif m & 0x8000:
        gate = ((m & 0x7FFF) & eff) != 0
    else:
        gate = (eff & m) == m
    word3_fast = False
    deep = False
    set_bit21 = False
    if gate:
        if (block_word0 & 0xFFFF) == 3 and climb_result == 0:
            word3_fast = True
            set_bit21 = True
        else:
            deep = True
    return {"gate": gate, "eff_flags": eff & 0xFFFFFFFF,
            "deep": deep, "word3_fast": word3_fast,
            "set_bit21": set_bit21}


def init_apply_447ca0(node, leaf_fn) -> int:
    """FUN_447ca0 unfiltered apply (slice 255):
    ax = FUN_447bc8(node, block, mask)
    (@0x447cb1-447cb3); ax!=0 -> flag=1
    (@0x447cb8-447cbd); then walk child list at
    node+0x2c ([elem]=child, [elem+4]=next):
    recurse per child (@0x447cc4-447ce7), any
    ax!=0 sets flag; walk never early-exits.
    Returns flag 0/1. leaf_fn(node) -> ax int is
    the FUN_447bc8 seam. Node children under
    key 'children'."""
    flag = 0
    if (leaf_fn(node) & 0xFFFF) != 0:
        flag = 1
    for child in node.get("children", []):
        if init_apply_447ca0(child, leaf_fn) != 0:
            flag = 1
    return flag


def init_apply_filtered_447cf4(node, mask: int,
                               leaf_fn) -> int:
    """FUN_447cf4 filtered apply (slice 255): self
    gate like FUN_447bc8 (mask==0xffff pass; bit0
    climb-clear; mask&0x8000 any-bit; else
    flags&mask==mask) computed from node flags
    (@0x447cfe-447d2f); gate fail -> ret 0 without
    walking children. Pass -> ax=FUN_447bc8 via
    leaf_fn; ax!=0 -> ret 1 immediately
    (@0x447d37-447d4a). Children at node+0x2c:
    recurse only if mask==0xffff or
    (mask & node.flags)!=0 (@0x447d54-447d65,
    parent flags each iteration); first child
    ax!=0 -> ret 1 (@0x447d6a-447d78). Returns
    0/1. leaf_fn(node) -> ax seam."""
    m = mask & 0xFFFF
    gate = init_leaf_gate_447bc8(
        m, node["flags"], flags_climb_4485d4(node), 0xFFFF)
    if not gate["gate"]:
        return 0
    if (leaf_fn(node) & 0xFFFF) != 0:
        return 1
    for child in node.get("children", []):
        if m == 0xFFFF or (m & (node["flags"] & 0xFFFFFFFF)) != 0:
            if init_apply_filtered_447cf4(child, m, leaf_fn) != 0:
                return 1
    return 0


def init_deep_rect_bit_447c50(rect_contains_ax: int) -> int:
    """FUN_447bc8 rect-test bit (slice 256): ax =
    FUN_44b1f8(node_rect@node+0x10, block_rect@
    block+6) (@0x447c4a-447c55); ax!=0 -> orb $1,
    block+0x12 (@0x447c5a); ax==0 -> andb $0xfe,
    block+0x12 (@0x447c60). Returns new bit0."""
    return 1 if (rect_contains_ax & 0xFFFF) != 0 else 0


def init_deep_pack_447c64(block_plus4: int,
                          block_plus6: int,
                          node_plus_e: int,
                          node_plus_10: int) -> tuple:
    """FUN_447bc8 deep pack args (slice 256): ebx =
    sar16(dword[block+6]) - sar16(dword[node+0x10])
    (@0x447c64-447c75); edx = sar16(dword[block+4])
    - sar16(dword[node+0xe]) (@0x447c77-447c82);
    eax = block+2, call FUN_44add0 (@0x447c84-447c87)
    with ecx = node (preserved). Returns (bx, dx)."""
    bx = _sar16_hi(block_plus6) - _sar16_hi(node_plus_10)
    dx = _sar16_hi(block_plus4) - _sar16_hi(node_plus_e)
    return (bx, dx)


def init_apply_full_447bc8(mask: int, flags20: int,
                           climb_result: int,
                           block_word0: int,
                           rect_contains_ax: int,
                           pack_bx: int, pack_dx: int,
                           handler_result: int) -> dict:
    """FUN_447bc8 full leaf (slice 256): gate via
    init_leaf_gate_447bc8; fail -> ret_ax 0, no
    side effects. Word3 fast path (word0==3,
    climb==0) -> byte[node+0x21] |= 2, ret_ax 1,
    global [0x471740] untouched (@0x447c0a-447c2d).
    Deep path: save [0x471740], set := node
    (@0x447c2e-447c37); word0==3 (climb!=0) ->
    FUN_44811c(node) helper, result discarded
    (@0x447c41-447c45); rect bit via
    init_deep_rect_bit_447c50 (@0x447c4a-447c60);
    pack via FUN_44add0(block+2, bx, dx)
    (pack_bx/pack_dx from init_deep_pack_447c64);
    call *dword[node+0x38](node, block)
    (@0x447c8c-447c90); restore [0x471740]
    (@0x447c93); ret_ax = handler eax & 0xffff.
    Returns decision dict."""
    gate = init_leaf_gate_447bc8(mask, flags20,
                                 climb_result, block_word0)
    out = {"ret_ax": 0, "gate": gate["gate"],
           "word3_fast": False, "set_bit21": False,
           "word3_helper": False, "rect_bit0": None,
           "pack_bx": None, "pack_dx": None,
           "global_touched": False}
    if not gate["gate"]:
        return out
    if gate["word3_fast"]:
        out.update({"ret_ax": 1, "word3_fast": True,
                    "set_bit21": True})
        return out
    out["global_touched"] = True
    out["word3_helper"] = (block_word0 & 0xFFFF) == 3
    out["rect_bit0"] = init_deep_rect_bit_447c50(rect_contains_ax)
    out["pack_bx"] = pack_bx
    out["pack_dx"] = pack_dx
    out["ret_ax"] = handler_result & 0xFFFF
    return out


def word3_helper_path_44811c(flags20: int, ac_ptr: int) -> str:
    """FUN_44811c path select (slice 257): byte
    [node+0x20]&0x10 -> 'skip' ret (@0x448129-44812d
    jne); dword[node+0xac]==0 -> 'fallback'
    (@0x448133-44813b je 0x4481bf); else 'attach'
    (snapshot path @0x448141+)."""
    if flags20 & 0x10:
        return "skip"
    if (ac_ptr & 0xFFFFFFFF) == 0:
        return "fallback"
    return "attach"


def word3_attach_mins_44811c(node_e_word: int,
                             snap_minus_a: int,
                             node_c_word: int,
                             snap_minus_c: int) -> tuple:
    """FUN_44811c attach mins (slice 257): ax =
    word[local-0xa] cmp word[node+0xe], signed jl
    keeps ax else eax = node word; cwtl
    (@0x44816f-448183). Second: eax =
    dword[local-0xc] cmp word[node+0xc] (ax vs bx
    signed jl keeps full eax else eax = ebx
    zero-extended); movswl ax -> ecx
    (@0x448184-448193). Returns (min1_cwtl,
    min2_movswl) signed values."""
    a1 = _s16(snap_minus_a & 0xFFFF)
    d1 = _s16(node_e_word & 0xFFFF)
    chosen1 = (snap_minus_a & 0xFFFF) if a1 < d1 else (node_e_word & 0xFFFF)
    min1 = _s16(chosen1)
    a2 = _s16(snap_minus_c & 0xFFFF)
    b2 = _s16(node_c_word & 0xFFFF)
    chosen2 = (snap_minus_c & 0xFFFFFFFF) if a2 < b2 else (node_c_word & 0xFFFF)
    min2 = _s16(chosen2 & 0xFFFF)
    return (min1, min2)


def word3_helper_44811c(flags20: int, ac_ptr: int,
                        snap_minus_a: int = 0,
                        snap_minus_c: int = 0,
                        node_e_word: int = 0,
                        node_c_word: int = 0) -> dict:
    """FUN_44811c composite (slice 257): path via
    word3_helper_path_44811c; 'attach' also
    computes flag8 = (flags&8)!=0 (pushed to
    FUN_44add0 @0x44814b-44815d), mins via
    word3_attach_mins_44811c, and rect words
    (0, 0, min2, min1) packed by FUN_44b0b0
    (dx=bx=0 @0x448196-44819d) passed to
    FUN_441974 seam @0x4481a2-4481b1. 'fallback'
    calls FUN_442600(node+0xb2, word+0xb0,
    &node+0x10) seam @0x4481bf-4481d1."""
    path = word3_helper_path_44811c(flags20, ac_ptr)
    out = {"path": path, "flag8": None, "mins": None,
           "rect_words": None}
    if path == "attach":
        min1, min2 = word3_attach_mins_44811c(
            node_e_word, snap_minus_a, node_c_word, snap_minus_c)
        out["flag8"] = 1 if (flags20 & 0x8) else 0
        out["mins"] = (min1, min2)
        out["rect_words"] = pack4_words(0, 0, min2, min1)
    return out


def global740_set_448218(old_value: int, new_value: int) -> tuple:
    """[0x471740] setter (slice 257): eax =
    [0x471740]; [0x471740] = edx (@0x44821b-448226).
    Returns (old_eax, stored_value)."""
    return (old_value & 0xFFFFFFFF, new_value & 0xFFFFFFFF)


def global740_get_448228(value: int) -> int:
    """[0x471740] getter (slice 257): eax =
    [0x471740] ret (@0x448228-44822d)."""
    return value & 0xFFFFFFFF


def rect_pack2_44add0(ebx: int, edx: int) -> tuple:
    """FUN_44add0 two-word pack (slice 258): esi =
    eax out, edi = ebx, (esp) = edx (@0x44add6-44addb);
    word[out+2] = bx (@0x44adf8), word[out] = dx
    (@0x44adfc); return eax = out (@0x44adff).
    Words at out+4/+6 are NOT written. Returns
    (w0, w2) = (edx&0xffff, ebx&0xffff)."""
    return (edx & 0xFFFF, ebx & 0xFFFF)


def rect_pack2_apply_44add0(out_ptr: int, ebx: int,
                            edx: int) -> dict:
    """FUN_44add0 apply (slice 258): out==0 -> assert
    FUN_453ff7(line=0x2f, file=0x45d0a4,
    msg=0x45d0ac) (@0x44addd-44adf0) then falls
    through to the stores (null-write seam).
    Returns {assert_fired, w0, w2, ret}."""
    w0, w2 = rect_pack2_44add0(ebx, edx)
    return {"assert_fired": (out_ptr & 0xFFFFFFFF) == 0,
            "w0": w0, "w2": w2,
            "ret": out_ptr & 0xFFFFFFFF}


ATTACH_DEFAULT_RECT_461D84 = 0x461D84
"""FUN_441974 default surface rect (slice 259):
static at 0x461d84 used when ecx arg == 0."""


def attach_defaults_441974(eax_ptr: int, edx_ptr: int,
                           ecx_ptr: int) -> tuple:
    """FUN_441974 arg defaults (slice 259): edi =
    edx rect; edx==0 -> edi = eax (@0x44198a-44198e);
    esi = ecx rect; ecx==0 -> esi = 0x461d84
    (@0x441990-441994). Returns (edi, esi)."""
    edi = edx_ptr & 0xFFFFFFFF
    if edi == 0:
        edi = eax_ptr & 0xFFFFFFFF
    esi = ecx_ptr & 0xFFFFFFFF
    if esi == 0:
        esi = ATTACH_DEFAULT_RECT_461D84
    return (edi, esi)


def attach_overlap_gate_441974(overlap_ax: int) -> bool:
    """FUN_441974 overlap gate (slice 259): ax =
    FUN_44b2bc(rects) @0x4419c3; ax==0 -> je
    0x441d9c early-exit (@0x4419c8-4419cb)."""
    return (overlap_ax & 0xFFFF) != 0


def attach_surface_select_441974(node_plus14: int,
                                 node_plus20: int,
                                 lookup_result: int) -> tuple:
    """FUN_441974 surface select (slice 259):
    dword[node_arg+0x14]==3 -> esi =
    dword[node+0x20] (@0x441a28-441a31); else esi
    = FUN_44f258() seam (@0x441a33-441a38);
    esi==0 -> FUN_44ad44 error exit
    (@0x441a3a-441a43). Returns (esi, error_exit)."""
    if (node_plus14 & 0xFFFFFFFF) == 3:
        esi = node_plus20 & 0xFFFFFFFF
    else:
        esi = lookup_result & 0xFFFFFFFF
    return (esi, esi == 0)


def attach_validate_441974(validate_ax: int) -> bool:
    """FUN_441974 validate gate (slice 259): ax =
    FUN_441164(node) @0x441a4c; ax==0 -> error
    exit FUN_44ad44 + ret $4 (@0x441a51-441a60).
    Returns True when the error exit fires."""
    return (validate_ax & 0xFFFFFFFF) == 0


def fallback_head_442600(overlap_ax: int,
                         validate_ax: int) -> bool:
    """FUN_442600 head gates (slice 259): ax =
    FUN_44b2bc(...) @0x442610; ax==0 -> exit
    (@0x442615-442618); ax = FUN_441164(link)
    @0x442649; ax==0 -> exit (@0x44264e-442650).
    Returns True when both pass (pixel math
    follows, seam)."""
    if (overlap_ax & 0xFFFF) == 0:
        return False
    return (validate_ax & 0xFFFFFFFF) != 0


def validate_node_441164(flags20: int, field28: int,
                         lookup_ax: int, node_plus4: int,
                         node_plus10: int) -> dict:
    """FUN_441164 node validator (slice 260): ecx =
    node (@0x441167); dword[node+0x28]==0 (@0x441169)
    -> ret dword[node+0x20] (@0x4411a7). Else
    eax=FUN_4404a4(field28, &node+0x10, &node+0x20)
    (@0x44116f-441178, seam); eax==0 -> report(3,
    [0x4714b8]) (@0x441181-44118a), ret 0. Else
    dword[node+8] = dword[node+0x10] *
    sar16(dword[node+4]) (@0x441198-4411a4 imul);
    ret dword[node+0x20]. Callers test ret==0 as
    failure — so flags20==0 fails even on the
    lookup-success path. Returns {ret, stored8,
    reported}."""
    f20 = flags20 & 0xFFFFFFFF
    if (field28 & 0xFFFFFFFF) == 0:
        return {"ret": f20, "stored8": None, "reported": False}
    if (lookup_ax & 0xFFFF) == 0:
        return {"ret": 0, "stored8": None, "reported": True}
    stored = (node_plus10 * _sar16_hi(node_plus4)) & 0xFFFFFFFF
    return {"ret": f20, "stored8": stored, "reported": False}


def validate_release_4411b0(field28: int,
                            call_result: int) -> tuple:
    """FUN_4411b0 release sibling (slice 260):
    edx=dword[node+0x28] (@0x4411b1); !=0 -> eax =
    FUN_440500(edx) (@0x4411b8-4411ba); ==0 -> ret
    eax = 0 (edx). Returns (called, ret_eax)."""
    f28 = field28 & 0xFFFFFFFF
    if f28 == 0:
        return (False, 0)
    return (True, call_result & 0xFFFFFFFF)


LOOKUP_HR_RETRY_CODES = (0x887601AE, 0x8876021C)
LOOKUP_HR_VIA_6C = 0x887601C2
"""FUN_4404a4 retry codes (slice 261): unsigned
compares @0x4404bc-4404d3 against 0x887601ae /
0x887601c2 / 0x8876021c."""


def lookup_retry_decision_4404a4(hr: int) -> str:
    """FUN_4404a4 result decision (slice 261): hr==0
    -> 'success' (@0x4404d7-4404d9); hr in
    {0x887601ae, 0x8876021c} -> 'retry' (loop
    @0x4404ab); hr==0x887601c2 -> 'retry_via_6c'
    (call *0x6c then loop @0x4404f2-4404f8);
    anything else -> 'fail' ret 0 (@0x4404fa).
    All compares unsigned (jb/jbe)."""
    h = hr & 0xFFFFFFFF
    if h == 0:
        return "success"
    if h in LOOKUP_HR_RETRY_CODES:
        return "retry"
    if h == LOOKUP_HR_VIA_6C:
        return "retry_via_6c"
    return "fail"


def lookup_apply_4404a4(hr: int, global_469048: int,
                        global_469034: int) -> dict:
    """FUN_4404a4 apply (slice 261): vfunc call
    *0x64([esi]) with stacked args (0, 0x469024, 1,
    0) @0x4404ab-4404b9 (seam). Success: [edi] :=
    [0x469048], [ebx] := [0x469034], ret [0x469048]
    (@0x4404db-4404e9; edi=&node+0x20, ebx=&node+0x10
    from FUN_441164). Fail: ret 0, no stores.
    Retry outcomes: ret None (loop continues).
    Returns {outcome, ret, stored_edi, stored_ebx}."""
    outcome = lookup_retry_decision_4404a4(hr)
    out = {"outcome": outcome, "ret": None,
           "stored_edi": None, "stored_ebx": None}
    if outcome == "success":
        out["stored_edi"] = global_469048 & 0xFFFFFFFF
        out["stored_ebx"] = global_469034 & 0xFFFFFFFF
        out["ret"] = global_469048 & 0xFFFFFFFF
    elif outcome == "fail":
        out["ret"] = 0
    return out


def release_dispatch_440500(vfunc80_result: int) -> int:
    """FUN_440500 release dispatch (slice 261):
    push 0, edx=[eax], push eax, call *0x80(%edx)
    (@0x440502-440507); eax preserved to ret.
    Always dispatches; returns vfunc result."""
    return vfunc80_result & 0xFFFFFFFF


SURFACE_JUMP_TABLE_44F248 = (0x44F2C8, 0x44F2D2, 0x44F2E4, 0x44F2F6)
"""FUN_44f258 dispatch table (slice 262): dword
[node+0x14] indexes 4 cases; >3 -> default
report(0x2711)."""


def surface_size_44f258(node_plus2: int,
                        node_plus4: int) -> int:
    """FUN_44f258 size product (slice 262): ebx =
    sar16(dword[node+4]) * sar16(dword[node+2])
    (imul @0x44f260-44f26c). Returns u32."""
    return (_sar16_hi(node_plus2)
            * _sar16_hi(node_plus4)) & 0xFFFFFFFF


def surface_grow_44f258(field14: int, size: int,
                        cached_size: int) -> bool:
    """FUN_44f258 scratch grow gate (slice 262):
    dword[node+0x14]!=0 (@0x44f26f-44f273) and
    size > [0x4623a8] unsigned (jbe skip
    @0x44f275-44f27b). Grow action: free
    [0x4623a4], cache size, alloc (seam)."""
    if (field14 & 0xFFFFFFFF) == 0:
        return False
    return (size & 0xFFFFFFFF) > (cached_size & 0xFFFFFFFF)


def surface_case_44f258(field14: int):
    """FUN_44f258 case select (slice 262): eax =
    dword[node+0x14] cmp $3 ja default-fail
    (@0x44f2b8-44f2be); else jmp *table[eax]
    (@0x44f2c0). Returns index 0..3 or None."""
    f = field14 & 0xFFFFFFFF
    return f if f <= 3 else None


def surface_lookup_44f258(field14: int, size: int,
                          cached_size: int,
                          alloc_ok: bool,
                          node_plus20: int,
                          scratch_result: int) -> dict:
    """FUN_44f258 composite (slice 262): grow gate
    first (@0x44f26f-44f2b1): grow + alloc fail
    -> report(0x2710) ret 0, case never
    dispatched. Else case dispatch: None ->
    report(0x2711) ret 0; 0 -> ret
    dword[node+0x20] (@0x44f2c8); 1/2/3 ->
    helper calls (FUN_44f9c4/44f7cc/44f6c4
    seams) then ret [0x4623a4] scratch
    (@0x44f336). Returns {grow, alloc_fail,
    case_index, ret}."""
    grow = surface_grow_44f258(field14, size, cached_size)
    out = {"grow": grow, "alloc_fail": False,
           "case_index": None, "ret": 0}
    if grow and not alloc_ok:
        out["alloc_fail"] = True
        return out
    case = surface_case_44f258(field14)
    out["case_index"] = case
    if case is None:
        return out
    if case == 0:
        out["ret"] = node_plus20 & 0xFFFFFFFF
    else:
        out["ret"] = scratch_result & 0xFFFFFFFF
    return out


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


def attach_second_validate_441a63(validate2_ax: int,
                                  node_field28: int) -> dict:
    """FUN_441974 second validate (slice 264): ax =
    FUN_441164(ebx_arg) @0x441a67; ax!=0 -> proceed
    (@0x441a6e jne 0x441a90). ax==0: edi =
    dword[node+0x28]; !=0 -> FUN_440500(edi)
    (@0x441a70-441a7d); then FUN_44ad44 error
    exit ret $4 (@0x441a82-441a8d). Returns
    {proceed, release_called, error_exit}."""
    if (validate2_ax & 0xFFFFFFFF) != 0:
        return {"proceed": True, "release_called": False,
                "error_exit": False}
    return {"proceed": False,
            "release_called": (node_field28 & 0xFFFFFFFF) != 0,
            "error_exit": True}


def attach_fullscreen_branch_441a90(link_is_461cbc: bool,
                                    word_461d88: int) -> dict:
    """FUN_441974 fullscreen branch (slice 264):
    eax=[esp+0x28] cmp [0x461cbc] jne skip
    (@0x441a90-441a9a); equal -> pack rect via
    FUN_44b0b0 (@0x441a9c-441abd); word
    [0x461d88]!=0 -> word := 0 (@0x441ac2-441ad4);
    ==0 -> FUN_4421b0([0x4714b0], rect)
    (@0x441ad6-441add). Returns {taken, action}
    with action None when skipped."""
    if not link_is_461cbc:
        return {"taken": False, "action": None}
    action = "clear_word" if (word_461d88 & 0xFFFF) != 0 else "call_4421b0"
    return {"taken": True, "action": action}


def attach_kind3_gate_441b25(node_plus14: int) -> bool:
    """FUN_441974 kind gate (slice 264): cmpl $3,
    0x14(node) jne 0x441ce6 (@0x441b25-441b29).
    True = kind-3 blit loop (row counter from
    sar16 local rect @0x441b94+)."""
    return (node_plus14 & 0xFFFFFFFF) == 3


def attach_kind3_path_441b43(local_word8: int) -> str:
    """FUN_441974 kind3 path select (slice 265):
    edx=[esp+8] test %dx,%dx jne 0x441bf0
    (@0x441b3b-441b46). word==0 -> 'row_a'
    (@0x441b94 loop); !=0 -> 'row_b'
    (@0x441bf0 loop)."""
    return "row_a" if (local_word8 & 0xFFFF) == 0 else "row_b"


def attach_row_a_token_441b94(token_byte: int,
                              width_left: int) -> tuple:
    """FUN_441974 row-A token step (slice 265):
    al=[edx] (@0x441bb3); ebx = al>>1 sar
    (@0x441bb7); edx++ (@0x441bb9); width -= ebx
    (@0x441bbd); al&1 -> memcpy ebx bytes
    (@0x441bc3-441be6), even -> dst+=ebx only
    (@0x441b8a edi=ecx=dst_old+ebx). Returns
    (skip, copy_flag, new_width_left)."""
    skip = (token_byte & 0xFF) >> 1
    return (skip, (token_byte & 1) != 0, width_left - skip)


def attach_kind3_row_a_blit(src: bytes, width: int,
                            rows_counter: int) -> tuple:
    """FUN_441974 kind3 row-A blit (slice 265):
    row counter = sar16(local+0xc) stored
    [esp+0x3c] (@0x441b70-441b82); loop dec ->
    -1 exit (@0x441b94-441ba0): exactly
    rows_counter rows when >= 0. Per row:
    width_left = sar16(local+0xa); while >0
    (@0x441bad jle next-row): token step via
    attach_row_a_token_441b94; odd tokens copy
    skip bytes from src. Returns (row_bytes
    list, src_consumed). Src exhaustion stops
    the whole blit (binary over-reads — seam)."""
    rows_out = []
    i = 0
    remaining_rows = rows_counter
    while remaining_rows > 0:
        remaining_rows -= 1
        width_left = width
        row = bytearray()
        exhausted = False
        while width_left > 0:
            if i >= len(src):
                exhausted = True
                break
            b = src[i]
            i += 1
            skip, do_copy, width_left = attach_row_a_token_441b94(
                b, width_left)
            if do_copy:
                row.extend(src[i:i + skip])
                i += skip
        rows_out.append(bytes(row))
        if exhausted:
            break
    return (rows_out, i)


def attach_row_b_token_441c14(token_byte: int) -> tuple:
    """FUN_441974 row-B token (slice 266): cl =
    byte[edx] zero-extended (@0x441c16), eax =
    cl>>1 sar (@0x441c1b), edx++ (@0x441c1a).
    Returns (skip, odd_flag)."""
    b = token_byte & 0xFF
    return (b >> 1, (b & 1) != 0)


def attach_row_b_clamp_441c4d(skip: int, width: int) -> tuple:
    """FUN_441974 row-B clamp (slice 266): esi =
    sar16(local+0xa) width (@0x441c42-441c46);
    cmp %esi,%eax jle keep else eax=esi
    (@0x441c4d-441c51); esi -= eax (@0x441c53).
    Returns (effective, remaining_width)."""
    eff = skip if skip <= width else width
    return (eff, width - eff)


def attach_kind3_row_b_blit(src: bytes, width: int,
                            rows_counter: int) -> tuple:
    """FUN_441974 kind3 row-B blit (slice 266):
    row counter [esp+0x38] dec-to--1 exit
    (@0x441c80-441c8c). Per row: src row ptr
    advances 4 (@0x441c9f-441ca6: ebx=[eax],
    eax+=4, edx=node20+ebx); token loop:
    clamp skip to remaining width (@0x441c4d);
    odd copies eff bytes (@0x441c5a-441c67),
    even advances dst (@0x441c69); while
    remaining width != 0 (@0x441c78). Domain:
    width>=0, rows>=0 (ebx carry paths and
    signed-width edges are seams). Returns
    (rows_out, src_consumed)."""
    rows_out = []
    i = 0
    remaining_rows = rows_counter
    while remaining_rows > 0:
        remaining_rows -= 1
        width_left = width
        row = bytearray()
        exhausted = False
        while width_left != 0:
            if i >= len(src):
                exhausted = True
                break
            b = src[i]
            i += 1
            skip, odd = attach_row_b_token_441c14(b)
            eff, width_left = attach_row_b_clamp_441c4d(
                skip, width_left)
            if odd:
                row.extend(src[i:i + eff])
                i += eff
        rows_out.append(bytes(row))
        if exhausted:
            break
    return (rows_out, i)


def attach_epilogue_release_441d78(node_field28: int,
                                   link_field28: int) -> list:
    """FUN_441974 epilogue releases (slice 266):
    esi=dword[node+0x28] !=0 -> FUN_440500(esi)
    (@0x441d7c-441d85); edi=dword[link+0x28] !=0
    -> FUN_440500(edi) (@0x441d8a-441d97);
    eax=0 ret (@0x441d9c). Returns released
    values in call order."""
    out = []
    if (node_field28 & 0xFFFFFFFF) != 0:
        out.append(node_field28 & 0xFFFFFFFF)
    if (link_field28 & 0xFFFFFFFF) != 0:
        out.append(link_field28 & 0xFFFFFFFF)
    return out


def attach_nonkind3_path_441ce6(ebp_value: int) -> str:
    """FUN_441974 non-kind3 dispatch (slice 266):
    test ebp jbe 0x441d38 plain copy (@0x441ce6-
    441ce8, unsigned -> ebp==0); cmp $1 jne exit
    @0x441d78 (@0x441cea-441ced); ebp==1 ->
    colorkey loop @0x441cf3. Returns 'plain',
    'colorkey', or 'exit'."""
    v = ebp_value & 0xFFFFFFFF
    if v == 0:
        return "plain"
    if v == 1:
        return "colorkey"
    return "exit"


def attach_plain_copy_441d38(src: bytes, width: int,
                             rows_counter: int) -> tuple:
    """FUN_441974 plain copy loop (slice 267):
    per row edx=sar16(local+0xa) reload
    (@0x441d58); dec-check loop copies edx
    bytes verbatim (@0x441d61-441d6c, width
    iterations when width>=0); src += stride
    ebp per row (@0x441d6e); rows dec ecx
    (sar16 local+0xc) to -1 exit (@0x441d72-
    441d76). Pure model consumes width*rows
    src bytes (stride padding is a seam).
    Returns (rows_out, consumed)."""
    rows_out = []
    i = 0
    remaining = rows_counter
    while remaining > 0:
        remaining -= 1
        w = width if width > 0 else 0
        rows_out.append(bytes(src[i:i + w]))
        i += w
        if i >= len(src) and width > 0 and len(rows_out) < rows_counter:
            # binary over-reads; stop at exhaustion (seam)
            if i >= len(src):
                break
    return (rows_out, i)


def attach_colorkey_copy_441cf3(src: bytes, width: int,
                                rows_counter: int,
                                key_byte: int = 0) -> tuple:
    """FUN_441974 colorkey copy loop (slice 267):
    bh=0 key byte (@0x441d11 xor bh,bh, never
    updated); per row examines width src bytes
    (dec-check @0x441d1f-441d23): bl=[eax];
    bl==bh -> skip store (@0x441d17-441d19);
    else [edi]=bl (@0x441d1b); src/dst advance
    (@0x441d1d-441d1e); row end src+=ebp,
    dst+=esi strides (@0x441d25-441d27); rows
    dec ecx to -1 (@0x441d29-441d2d). Pure
    model: rows of width src bytes with key
    bytes dropped (packed). Returns
    (rows_out, src_consumed)."""
    rows_out = []
    i = 0
    remaining = rows_counter
    while remaining > 0:
        remaining -= 1
        w = width if width > 0 else 0
        chunk = src[i:i + w]


        rows_out.append(bytes(b for b in chunk
                              if b != (key_byte & 0xFF)))
        i += w
        if i >= len(src) and width > 0 and len(rows_out) < rows_counter:
            break
    return (rows_out, i)


def fullscreen_gate_4421b0(word_461d88: int, rect_w4: int,
                           rect_w6: int) -> str:
    """FUN_4421b0 entry gate (slice 268): word
    [0x461d88]!=0 -> word:=0, ret 0 via
    0x442368 (@0x441ba-4421cf... 0x4421ba-4421cf);
    word[rect+4]==0 or word[rect+6]==0 -> ret 0
    via 0x442366 (@0x4421d4-4421e4). Else
    'insert'. Returns 'clear_exit'|'exit'|
    'insert'."""
    if (word_461d88 & 0xFFFF) != 0:
        return "clear_exit"
    if (rect_w4 & 0xFFFF) == 0 or (rect_w6 & 0xFFFF) == 0:
        return "exit"
    return "insert"


def fullscreen_align_4421b0(x_word: int, dx_dword: int,
                            y_dword: int) -> tuple:
    """FUN_4421b0 rect alignment (slice 268): eax =
    movswl word[rect] (@0x4421ed); ebx =
    sar16(dword[rect+2]) (@0x4421ea-4421f0);
    esi = eax & 0xfffc (@0x44220f); ecx =
    ((eax+ebx+3) & ~3) - 1 (@0x4421f5-4421fc,
    and $0xfc on al); ebp += sar16(dword[rect])
    <<2 (@0x4421ff-442207). Returns (x_align_u16,
    right_minus1, y_shift)."""
    xs = _s16(x_word & 0xFFFF)
    x_align = (xs & 0xFFFF) & 0xFFFC
    v = (xs + _sar16_hi(dx_dword) + 3) & ~3
    right_minus1 = v - 1
    y_shift = _sar16_hi(y_dword) << 2
    return (x_align, right_minus1, y_shift)


def fullscreen_entry_4421b0(word_461d88: int, rect_d0: int,
                            rect_d2: int,
                            rect_d4: int) -> dict:
    """FUN_4421b0 composite entry (slice 268):
    rect dwords at +0/+2/+4. Gate via
    fullscreen_gate_4421b0 (w4=low16(d4),
    w6=high16(d4)); 'insert' adds alignment
    (x=low16(d0), dx=d2, y=d0) and row_count =
    sar16(d4) height stored (esp)
    (@0x442209-442213). Returns {action,
    x_align, right_minus1, y_shift,
    row_count}."""
    gate = fullscreen_gate_4421b0(
        word_461d88, rect_d4 & 0xFFFF,
        (rect_d4 >> 16) & 0xFFFF)
    out = {"action": gate, "x_align": None,
           "right_minus1": None, "y_shift": None,
           "row_count": None}
    if gate == "insert":
        xa, rm1, ys = fullscreen_align_4421b0(
            rect_d0 & 0xFFFF, rect_d2, rect_d0)
        out.update({"x_align": xa, "right_minus1": rm1,
                    "y_shift": ys,
                    "row_count": _sar16_hi(rect_d4)})
    return out


DIRTY_POOL_LO = 0x4697B0
DIRTY_POOL_HI = 0x4714B0
"""FUN_4421b0 node-recycle pool range (slice 269):
nodes in [0x4697b0, 0x4714b0) return to pool
[0x461d8c]; others freed via FUN_44dc8c."""


def dirty_node_recycle_4422d3(node_ptr: int) -> str:
    """FUN_4421b0 node recycle (slice 269): cmp
    $0x4697b0,%eax jb free (@0x4422d3-4422d8);
    cmp $0x4714b0,%eax jae free (@0x4422da-
    4422df); else pool push [0x461d8c] (@0x4422e1-
    4422ec); free path FUN_44dc8c (@0x4422f0-
    4422f2). Returns 'pool' or 'free'."""
    p = node_ptr & 0xFFFFFFFF
    return "pool" if DIRTY_POOL_LO <= p < DIRTY_POOL_HI else "free"


def dirty_node_classify_442235(node_x: int, node_right: int,
                               x_align: int,
                               right_minus1: int) -> str:
    """FUN_4421b0 node classify (slice 269): edi =
    word[node+6] zero-ext (@0x442231); cmp
    %edi,%esi jg advance (@0x442235-442237,
    signed: x_align > node_right -> next node);
    eax = movswl word[node+4] (@0x44223f); cmp
    %eax,%ecx jge merge (@0x442243-442245:
    right_minus1 >= node_x -> coalesce checks
    @0x442284); else 'insert_before'
    (@0x442247 pool/alloc + link). Returns
    'advance'|'insert_before'|'merge'."""
    if x_align > node_right:
        return "advance"
    if right_minus1 >= node_x:
        return "merge"
    return "insert_before"


def dirty_node_source_442318(pool_head: int) -> str:
    """FUN_4421b0 new-node source (slice 269):
    edi=[0x461d8c]; !=0 -> pop pool node
    (@0x442318-44232c); ==0 -> FUN_44dc20(8)
    alloc (@0x44232e-442333)."""
    return "pool" if (pool_head & 0xFFFFFFFF) != 0 else "alloc8"


def dirty_merge_edges_442284(node_x: int, node_right: int,
                             x_align: int,
                             right_minus1: int) -> tuple:
    """FUN_4421b0 merge edges (slice 270): entered
    when node_x <= right_minus1 and x_align <=
    node_right. cmp %edi,%ecx jge right-branch
    (@0x442284-442286, signed right_minus1 >=
    node_right). Left sub-branch (right_minus1 <
    node_right): x_align >= node_x -> done
    unchanged (@0x442288-44228a jge 0x4422fd);
    else word[node+4]=x_align, done
    (@0x442290). Right branch (@0x442299):
    x_align < node_x -> extend left; reload
    word[node+6] zero-extended (@0x4422a3):
    right_minus1 > node_right -> extend right
    (@0x4422a7-
    4422ab). Signed compares (jge/jle). Returns
    (new_x, new_right, splices_into_next_loop)."""
    if right_minus1 < node_right:
        if x_align >= node_x:
            return (node_x, node_right, False)
        return (x_align, node_right, False)
    new_x = x_align if x_align < node_x else node_x
    new_right = right_minus1 if right_minus1 > node_right else node_right
    return (new_x, new_right, True)


def veh_handler_kind(fn_bytes: bytes) -> str:
    """Registry handler family (slice 271): exact
    head patterns over the handler entry bytes.
    'stub0': 31 c0 c3 (xor eax,eax; ret) — always
    returns 0. 'gate3_a': 66 8b 12 b8 01.. 66 83
    fa 03 74 02 31 c0 (vehMain @0x42a74c).
    'gate3_b': same with je +4 over 8b c0
    (vehCrewTab @0x42c0a0). Else 'complex'
    (word-dispatch bodies)."""
    b = fn_bytes[:16]
    if b[:3] == b"\x31\xc0\xc3":
        return "stub0"
    if len(b) < 16:
        return "complex"
    pre = b"\x66\x8b\x12\xb8\x01\x00\x00\x00\x66\x83\xfa\x03"
    if b[:12] == pre and b[12] == 0x74:
        if b[13] == 0x02 and b[14:16] == b"\x31\xc0":
            return "gate3_a"
        if b[13] == 0x04 and b[14:16] == b"\x8b\xc0":
            return "gate3_b"
    return "complex"


def veh_gate3_result(block_word0: int) -> int:
    """Gate-3 handler result (slice 271): both
    patterns return eax=1 iff word[block]==3
    (cmp $3 je ret-1 path), else xor eax ret 0
    (@0x42a74c pattern A; @0x42c0a0 pattern B)."""
    return 1 if (block_word0 & 0xFFFF) == 3 else 0


VEHMAP_JUMP_TABLE_426E10 = (0x426EE9, 0x426E93, 0x427030, 0x426F8F,
                            0x427101, 0x427111, 0x4270E3, 0x4270C5)
"""vehMap dispatch table (slice 272): words 8..15
-> case VAs read from Ei.exe bytes @0x426e10."""


def vehmap_gate_426e3a(gate_word_e14c: int, block_word0: int,
                       block_worda: int) -> str:
    """vehMap entry gate (slice 272): dx =
    word[0x45e14c] (@0x426e3a); dx==0 -> proceed
    (@0x426e46 je 0x426e76). Else word[block]
    != 0x0f -> exit0 (@0x426e4b-426e62 eax=1 ->
    xor path @0x426e6f); word[block+0xa] ==
    0x1300 or 0x1b -> proceed (@0x426e51-426e60
    je 0x426e69 eax=0); else exit0. Returns
    'proceed'|'exit0'."""
    if (gate_word_e14c & 0xFFFF) == 0:
        return "proceed"
    if (block_word0 & 0xFFFF) != 0x0F:
        return "exit0"
    if (block_worda & 0xFFFF) in (0x1300, 0x1B):
        return "proceed"
    return "exit0"


def vehmap_dispatch_426e76(block_word0: int):
    """vehMap case select (slice 272): eax =
    word[block]-8 (@0x426e76-426e79); cmp $7,%ax
    ja exit (@0x426e7c-426e80, 16-bit unsigned);
    jmp *table[eax] (@0x426e8b). Returns case
    index 0..7 (words 8..15) or None."""
    idx = ((block_word0 & 0xFFFF) - 8) & 0xFFFF
    return idx if idx <= 7 else None


def vehmap_case8_gate_426ee9(state_4661c4: int,
                             call_ax: int,
                             block_flags10: int) -> str:
    """vehMap word-8 case gate (slice 272): cmpl
    $2,[0x4661c4] jne 0x426f56 (@0x426ee9-
    426ef0); call 0x4178b0 test jle 0x426f28
    (@0x426ef2-426ef9, signed); testb $0xc,
    block+0x10 jne 0x426f28 (@0x426efb-426eff).
    Returns 'to_426f56'|'to_426f28'|'full'."""
    if (state_4661c4 & 0xFFFFFFFF) != 2:
        return "to_426f56"
    if _s32(call_ax & 0xFFFFFFFF) <= 0:
        return "to_426f28"
    if block_flags10 & 0xC:
        return "to_426f28"
    return "full"


def vehmap_word9_gate_426ebe(flags10_byte: int,
                             state_4661c4: int) -> str:
    """vehMap word-9 case gate (slice 273): dh =
    byte[block+0x10] (@0x426eb6); dh&1==0 -> exit
    (@0x426ebe-426ec1 je 0x4270ba); [0x4661c4]
    !=0 -> exit (@0x426ec7-426ece jne); else
    [0x4661c4] := 1 (@0x426ed4), ret 0. The case
    first copy8s block+2 -> 0x4661d0 and calls
    FUN_40508c (seams)."""
    if (flags10_byte & 1) == 0:
        return "exit"
    if (state_4661c4 & 0xFFFFFFFF) != 0:
        return "exit"
    return "set_state1"


def vehmap_word10_drag_427030(flags10_byte: int,
                             state_4661c4: int,
                             contains_ax: int) -> dict:
    """vehMap word-10 case (slice 273): flags&1==0
    -> exit @0x4270b8 (@0x427030-427034). state
    ==1: ax=FUN_44aefc(0x4661d0, block+2)
    (@0x427043-42704b); ax>0xf unsigned (jbe
    skip @0x427050-427053) -> [0x4661c4] := 2
    (@0x427055). Then state!=2 -> exit
    (@0x42705f-427066); else drag calls (seam).
    Returns {set_state2, proceed}."""
    out = {"set_state2": False, "proceed": False}
    if (flags10_byte & 1) == 0:
        return out
    state = state_4661c4 & 0xFFFFFFFF
    if state == 1 and (contains_ax & 0xFFFFFFFF) > 0xF:
        out["set_state2"] = True
        state = 2
    out["proceed"] = state == 2
    return out


def vehmap_word14_gate_4270e3(worda: int) -> bool:
    """vehMap word-14 case (slice 273): ax =
    word[block+0xa] cmp $0x1100 jne exit
    (@0x4270e3-4270eb); equal -> word[0x4609b0]
    := 0 (dx xor @0x4270ed-4270ef), ret edi=1.
    Returns True when the clear fires."""
    return (worda & 0xFFFF) == 0x1100


def vehmap_word15_args_4270c5(block_plus8: int,
                              block_word10: int) -> tuple:
    """vehMap word-15 case args (slice 273):
    eax = sar16(dword[block+8]) (@0x4270c5-
    4270ca); edx = word[block+0x10] zero-ext
    (@0x4270cd); call 0x427124 (seam), ret its
    eax via edi (@0x4270d6-4270d8). Returns
    (sar_arg, word_arg)."""
    return (_sar16_hi(block_plus8), block_word10 & 0xFFFF)


def vehmap_word8_alt_426f56(last_4609c8: int) -> str:
    """vehMap word-8 alt entry (slice 274): cmpl
    $0xb,[0x4609c8] je tail (@0x426f56-426f5d);
    else call FUN_427af0(block+2, word[block+
    0x10]) (@0x426f5f-426f68) then tail. Returns
    'skip_call'|'call_427af0'."""
    return ("skip_call"
            if (last_4609c8 & 0xFFFFFFFF) == 0xB else "call_427af0")


def vehmap_tail_426f6d(block_word0: int) -> dict:
    """vehMap dispatch tail (slice 274): edi=1,
    eax=0, edx=0 (@0x426f6d-426f74); ax =
    word[block] (@0x426f76); [0x4661c4] := edx=0
    (@0x426f79); [0x4609c8] := eax zero-extended
    word (@0x426f7f); ret eax=edi=1
    (@0x426f84). Returns assignments."""
    return {"state_4661c4": 0,
            "last_4609c8": block_word0 & 0xFFFF, "ret": 1}


def vehmap_word11_gate_426f8f(pick_ax: int, picked_dword: int,
                              validate_ax: int,
                              local0_dword: int,
                              flags10_byte: int) -> str:
    """vehMap word-11 gate chain (slice 274):
    ax=FUN_405b78(block+2, out, mask=0xffbf)
    (@0x426f8f-426f99); ax==0 -> exit 0x42701b
    (@0x426f9e-426fa0); edx=[esp+4] picked==0 ->
    exit (@0x426fa6-426fac); ax=FUN_41f3c0(edx)
    ax==0 -> exit (@0x426fb0-426fb8, 16-bit);
    [esp+0]==0 -> exit (@0x426fba-426fbe);
    flags&0xc -> 'alt' (@0x426fc0-426fc4 jne
    0x426fed); else 'drag'."""
    if (pick_ax & 0xFFFFFFFF) == 0:
        return "exit"
    if (picked_dword & 0xFFFFFFFF) == 0:
        return "exit"
    if (validate_ax & 0xFFFF) == 0:
        return "exit"
    if (local0_dword & 0xFFFFFFFF) == 0:
        return "exit"
    if flags10_byte & 0xC:
        return "alt"
    return "drag"


def vehmap_helper_range_427124(eax_val: int) -> str:
    """FUN_427124 range dispatch (slice 274):
    unsigned full-eax compares: <0x1100 ->
    sub-chain (<0x1b: ==9 'eq_9' @0x42717f-427182
    else default; ==0x1b 'eq_1b' @0x42716a;
    0x30..0x39 'digit' jbe @0x427175-427178;
    else default); ==0x1100 'eq_1100'
    (@0x427136 jbe 0x42718d); <0x7100 ->
    ==0x1300 'eq_1300' (@0x427155) else default;
    ==0x7100 'eq_7100' (@0x42713f jbe 0x427264);
    ==0x7200 'eq_7200' (@0x427145-42714a); else
    'default' @0x427274."""
    v = eax_val & 0xFFFFFFFF
    if v < 0x1100:
        if v < 0x1B:
            return "eq_9" if v == 9 else "default"
        if v == 0x1B:
            return "eq_1b"
        if v < 0x30:
            return "default"
        if v <= 0x39:
            return "digit"
        return "default"
    if v == 0x1100:
        return "eq_1100"
    if v < 0x7100:
        return "eq_1300" if v == 0x1300 else "default"
    if v == 0x7100:
        return "eq_7100"
    if v == 0x7200:
        return "eq_7200"
    return "default"


def vehmap_word11_alt_args_426fed(picked_dword: int,
                                  local0_dword: int,
                                  result_ax: int) -> dict:
    """vehMap word-11 alt body args (slice 275):
    eax=[esp+4] picked, ecx=0x426c90, ebx=1;
    call FUN_41728c (@0x426fed-426ffb); edx =
    movswl result ax (@0x427000); eax=[esp]
    local0; call FUN_4103b8(local0, edx)
    (@0x427003-427006, seam); ebx=1, edx=1,
    eax=picked; call FUN_42a868(picked, 1)
    (@0x42700b-427016, seam). Returns arg dict."""
    return {"call_4103b8_args": (local0_dword & 0xFFFFFFFF,
                                 _s16(result_ax & 0xFFFF)),
            "call_42a868_args": (picked_dword & 0xFFFFFFFF, 1)}


def vehmap_word11_tail_42701b(block_word0: int,
                              edi_value: int) -> dict:
    """vehMap word-11 shared tail (slice 275):
    eax=0 (@0x42701b); ax=word[block]
    (@0x42701d); [0x4609c8] := eax zero-extended
    (@0x427020); ret eax=edi (@0x427025). All
    word11 exits (gate je's @0x426fa0/426fac/
    426fb8/426fbe, drag fallthrough, alt end)
    land here. Returns assignments."""
    return {"last_4609c8": block_word0 & 0xFFFF,
            "ret": edi_value & 0xFFFFFFFF}


def vehmap_word11_flow_426fc6(gate_result: str) -> list:
    """vehMap word-11 flow (slice 275): gate
    'exit' -> tail only; 'alt' -> alt body then
    tail (@0x426fed entry); 'drag' -> drag calls
    (FUN_41f3e8/FUN_41729c, clear list 0x4661d8,
    [0x4661f0]:=0, FUN_42c048 @0x426fc6-426fe8)
    FALLING THROUGH into alt body, then tail.
    Returns label sequence."""
    if gate_result == "drag":
        return ["drag_calls", "alt_body", "tail"]
    if gate_result == "alt":
        return ["alt_body", "tail"]
    return ["tail"]


def vehmap_word10_drag_flow_42706c(rect_ax: int) -> dict:
    """vehMap word-10 drag flow (slice 276):
    call FUN_41f3e8 (cwtl) + FUN_41729c(fn
    0x4171b4) (@0x42706c-427077); FUN_40508c
    (block+2, &local, 0x4660d0) @0x42707c-
    427088; FUN_44fbb4(0x4661d4, result)
    @0x42708d-427094; FUN_44b2a4(0x4660d0)
    @0x427099-42709e; test %ax jne exit
    (@0x4270a3-4270a6, 16-bit); ax==0 ->
    FUN_41f3e8 + FUN_41729c(0x426da4)
    (@0x4270a8-4270b3); exit @0x4270b8 edi=0
    ret 0 (@0x4270b8-4270ba). Returns
    {sequence, ret} — ret always 0."""
    seq = ["call_41f3e8", "call_41729c_a", "call_40508c",
           "call_44fbb4", "call_44b2a4"]
    if (rect_ax & 0xFFFF) == 0:
        seq += ["call_41f3e8_b", "call_41729c_b"]
    seq.append("exit0")
    return {"sequence": seq, "ret": 0}


def vehhelper_digit_427199(word_45e0f8: int, eax_val: int,
                           flags_cl: int) -> dict:
    """FUN_427124 digit bucket (slice 277): word
    [0x45e0f8]!=0 -> default exit (@0x427199-
    4271a1 jne 0x427274 edx=0); eax -= 0x30
    (@0x4271a7); cl&0x20 -> FUN_429448 else
    FUN_429494 (@0x4271aa-4271be). Returns
    {exit_default, digit, call}."""
    if (word_45e0f8 & 0xFFFF) != 0:
        return {"exit_default": True, "digit": None, "call": None}
    return {"exit_default": False,
            "digit": (eax_val - 0x30) & 0xFFFFFFFF,
            "call": "429448" if (flags_cl & 0x20) else "429494"}


def vehhelper_eq1300_42721a(call_ax: int) -> str:
    """FUN_427124 eq_1300 bucket (slice 277):
    ax=FUN_434df8(); ax!=0 -> FUN_43f14c(0,
    0x2af8) (@0x42721a-427233); ax==0 -> toggle
    word[0x45e14c]^1 call FUN_42728c
    (@0x427235-427247). Returns 'call_43f14c'|
    'toggle_call'."""
    return "call_43f14c" if (call_ax & 0xFFFF) != 0 else "toggle_call"


def vehhelper_eq9_427249(climb_ax: int) -> str:
    """FUN_427124 eq_9 bucket (slice 277): ax =
    FUN_4485d4([0x460c9c]); ax==0 -> FUN_427368
    (@0x427249-427256 je 0x427213); else
    FUN_4272f8 + FUN_405b40 (@0x427258-427262).
    Returns 'call_427368'|'call_pair'."""
    return "call_427368" if (climb_ax & 0xFFFF) == 0 else "call_pair"


def vehhelper_epilogue_427276(state_45e0f4: int) -> bool:
    """FUN_427124 epilogue gate (slice 277):
    cmpl $2,[0x45e0f4] jge skip (@0x427276-
    42727d, signed); state<2 -> eax=ebx (orig
    sar arg), call FUN_4274f8 (@0x42727f-427281);
    ret eax=edx (@0x427286). Returns True when
    the epilogue call fires."""
    return _s32(state_45e0f4 & 0xFFFFFFFF) < 2


def vehhelper_toggle_42728c(value_ax: int, timer_now: int,
                            last_f4: int, accum_e4: int) -> dict:
    """FUN_42728c toggle (slice 278): edx=eax value
    (@0x42728f); test %ax (16-bit) @0x427291.
    !=0 (on): [0x4661f4]:=FUN_444d10() (@0x427296-
    42729b); calls FUN_4440c4(1)/FUN_444120(2)/
    FUN_422ffc (@0x4272a0-4272b4). ==0 (off):
    eax=timer-[0x4661f4]; [0x4635e4]+=eax
    (@0x4272bb-4272d0 wrapping); calls
    FUN_4440ec/FUN_444120(1)/FUN_42301c
    (@0x4272d6-4272e5). Tail: word[0x45e14c]:=
    dx (@0x4272ea). Returns {path, stored_f4,
    new_accum, word_45e14c}."""
    v = value_ax & 0xFFFF
    if v != 0:
        return {"path": "on", "stored_f4": timer_now & 0xFFFFFFFF,
                "new_accum": accum_e4 & 0xFFFFFFFF, "word_45e14c": v}
    delta = (timer_now - last_f4) & 0xFFFFFFFF
    return {"path": "off", "stored_f4": last_f4 & 0xFFFFFFFF,
            "new_accum": (accum_e4 + delta) & 0xFFFFFFFF,
            "word_45e14c": 0}


def vehhelper_eq1b_4271c3(word_463604: int, state_45e0f0: int,
                          call433f50_ax: int,
                          climb_ax: int) -> str:
    """FUN_427124 eq_1b bucket (slice 278): word
    [0x463604]!=0 -> word:=0, FUN_402f78
    (@0x4271c3-4271da) = 'clear_and_402f78'.
    [0x45e0f0]==-1 (cmpl @0x4271df): FUN_433f50
    ax!=0 -> climb branch (@0x427204: climb
    ax!=0 -> 'epilogue_only', ==0 -> 'call_427368'
    @0x427213); ax==0 -> FUN_41fe7c(sar16
    [0x45e0ee]) (@0x4271e8-4271ff) = 'call_41fe7c'.
    state!=-1 -> same FUN_41fe7c (@0x4271f2)."""
    if (word_463604 & 0xFFFF) != 0:
        return "clear_and_402f78"
    if (state_45e0f0 & 0xFFFFFFFF) == 0xFFFFFFFF:
        if (call433f50_ax & 0xFFFF) != 0:
            if (climb_ax & 0xFFFF) != 0:
                return "epilogue_only"
            return "call_427368"
        return "call_41fe7c"
    return "call_41fe7c"


def timer_arm_4440c4(word_e0e: int, dword_e10: int,
                     arg_ax: int, timer_now: int) -> dict:
    """FUN_4440c4 timer arm (slice 279): word
    [0x461e0e]!=0 -> ret (@0x4440c4-4440cc jne);
    dword[0x461e10]!=-1 -> ret (@0x4440ce-
    4440d5 jne); else [0x461e10] := eax&0xffff
    (@0x4440d7-4440dc), [0x4715d4] := timer
    (@0x4440e1-4440e6). Returns {armed,
    stored_e10, stored_4715d4}."""
    if (word_e0e & 0xFFFF) != 0:
        return {"armed": False, "stored_e10": None,
                "stored_4715d4": None}
    if (dword_e10 & 0xFFFFFFFF) != 0xFFFFFFFF:
        return {"armed": False, "stored_e10": None,
                "stored_4715d4": None}
    return {"armed": True, "stored_e10": arg_ax & 0xFFFF,
            "stored_4715d4": timer_now & 0xFFFFFFFF}


def timer_disarm_4440ec(dword_e10: int, timer_now: int,
                        start_4715d4: int,
                        accum_4715d8: int) -> dict:
    """FUN_4440ec timer disarm (slice 279):
    dword[0x461e10]==-1 -> ret (@0x4440ee-
    4440f5 je); else [0x461e10]:=-1 (@0x4440f7);
    eax=timer-[0x4715d4] (@0x444101-444112);
    [0x4715d8]+=eax wrapping (@0x444114-444116).
    Returns {fired, new_e10, new_accum}."""
    if (dword_e10 & 0xFFFFFFFF) == 0xFFFFFFFF:
        return {"fired": False, "new_e10": 0xFFFFFFFF,
                "new_accum": accum_4715d8 & 0xFFFFFFFF}
    delta = (timer_now - start_4715d4) & 0xFFFFFFFF
    return {"fired": True, "new_e10": 0xFFFFFFFF,
            "new_accum": (accum_4715d8 + delta) & 0xFFFFFFFF}


def timer_word_store_444120(arg_ax: int) -> int:
    """FUN_444120 word store (slice 279): word
    [0x471608] := ax (@0x444120). Getter sibling
    FUN_444128 returns word[0x471608] (@0x444128).
    Returns stored u16."""
    return arg_ax & 0xFFFF


def transition_fire_422ffc(word_463602: int,
                           ptr_465d64: int) -> bool:
    """FUN_422ffc/42301c/42303c gate (slice 280):
    cmpw $0,[0x463602] je skip (@0x422ffd-
    423005 and twins); edx=[0x465d64] test je
    skip (@0x423007-42300f). Fires iff word
    (u16) != 0 and ptr != 0."""
    return ((word_463602 & 0xFFFF) != 0
            and (ptr_465d64 & 0xFFFFFFFF) != 0)


def transition_ret_422ffc(fires: bool, incoming_eax: int,
                          callee_result: int) -> int:
    """FUN_422ffc/42301c passthrough return
    (slice 280): fired -> eax = callee result
    (@0x423013 call 0x4510c0 / @0x423033 call
    0x451100, pops preserve eax); not fired ->
    incoming eax unchanged (@0x423018 pops ret)."""
    if fires:
        return callee_result & 0xFFFFFFFF
    return incoming_eax & 0xFFFFFFFF


def transition_ret_42303c(fires: bool,
                          callee_result: int) -> int:
    """FUN_42303c zero-default return (slice 280):
    fired -> eax = FUN_4511b8 result (@0x423053);
    not fired -> eax = 0 (@0x42305a xor eax,eax)."""
    return (callee_result & 0xFFFFFFFF) if fires else 0


DEVICE_GATE_WORD_462414 = 0x462414
DEVICE_CS_ENTER_IAT = 0x4731CC
DEVICE_CS_LEAVE_IAT = 0x47320C
"""Device callee constants (slice 281): shared gate
word [0x462414]; IAT slots for Enter/Leave
CriticalSection (push 0x4726b0 critical-section
ptr in all three callees)."""


def device_gate_4510c0(word_462414: int, obj_ptr: int) -> bool:
    """FUN_4510c0/451100/4511b8 shared gate
    (slice 281): cmpw $0,[0x462414] je skip
    (@0x4510c5-4510cd / @0x451105-45110d /
    @0x4511c0-4511c8); test eax(obj) je skip.
    Fires iff word (u16) != 0 and obj != 0."""
    return ((word_462414 & 0xFFFF) != 0
            and (obj_ptr & 0xFFFFFFFF) != 0)


def device_set_word_4510c0(which: str) -> int:
    """FUN_4510c0/451100 flag store (slice 281):
    word[obj+0x5c] := 0 in FUN_4510c0 (@0x4510d8
    movw $0,0x5c(%eax)), := 1 in FUN_451100
    (@0x451118 movw $1,0x5c(%eax)), both before
    EnterCriticalSection. Returns stored word."""
    if which == "4510c0":
        return 0
    if which == "451100":
        return 1
    raise ValueError(which)


def device_ret_4511b8(fires: bool, out_value: int) -> int:
    """FUN_4511b8 return (slice 281): gate fail ->
    eax=0 (@0x4511ce xor); fired -> vfunc *0x18
    writes out local, LeaveCriticalSection, eax
    = [esp] out value (@0x4511f6)."""
    return (out_value & 0xFFFFFFFF) if fires else 0


def transition4_ret_423060(fires: bool, arg_value: int,
                           callee_result: int) -> int:
    """FUN_423060 passthrough (slice 282): gate word
    [0x463602] + ptr [0x465d64] (@0x423062-423074);
    fired -> eax=ptr, edx=arg (mov @0x423078),
    call FUN_451158, ret callee eax; skipped ->
    incoming eax (= arg value) preserved through
    pops (@0x423081-423083)."""
    if fires:
        return callee_result & 0xFFFFFFFF
    return arg_value & 0xFFFFFFFF


def transition_search_423084(gate_word: int, head_ptr: int,
                             nodes: list,
                             target: int,
                             found_result: int) -> dict:
    """FUN_423084 gated search (slice 282): word
    [0x463602]==0 -> ret 0 (@0x423089-423091);
    eax=[0x465d60]; word[eax]==0 -> ret 0
    (@0x423093-42309c; head_ptr==0 modeled as
    gated exit). Loop @0x42309e: dx =
    word[node+0] zero-ext; cmp %ebx(arg),%edx
    (full arg vs zero-extended word) je found:
    eax=dword[node+0xa], call FUN_450a84 seam,
    ret its result (@0x4230a3-4230aa). Else
    si=word[node+0xe]; eax+=0xe; si!=0 loop
    (@0x4230b3-4230bd); si==0 -> ret 0
    (@0x4230bf xor). nodes = [(key_word,
    result_dword, next_word), ...]. Returns
    {outcome, ret} with outcome in
    gated|empty|found|not_found."""
    if (gate_word & 0xFFFF) == 0 or (head_ptr & 0xFFFFFFFF) == 0:
        return {"outcome": "gated", "ret": 0}
    if not nodes or (nodes[0][0] & 0xFFFF) == 0:
        return {"outcome": "empty", "ret": 0}
    for key, _res, nxt in nodes:
        if (key & 0xFFFF) == (target & 0xFFFFFFFF):
            return {"outcome": "found",
                    "ret": found_result & 0xFFFFFFFF}
        if (nxt & 0xFFFF) == 0:
            break
    return {"outcome": "not_found", "ret": 0}


def list_unlink_search_4230c8(head_ptr: int,
                              node_data0s: list,
                              target: int,
                              found_ret: int) -> dict:
    """FUN_4230c8 unlink search (slice 283): ebx =
    eax arg (@0x4230ca); edx=[0x465d84] head
    (@0x4230cc); ==0 -> ret eax=arg (@0x4230d2-
    4230d4 je pops). Loop: eax=[edx] data ptr;
    cmp [eax],%ebx (dword data0 vs full arg)
    jne next=[edx+4] (@0x4230d6-4230e9); equal
    -> FUN_44e5a4(head=0x465d7c, node) remove,
    ret (@0x4230dc-4230e1). Miss -> ret eax =
    last data0 (seam). node_data0s = data0
    dwords in list order. found_ret is the
    remove-call eax seam. Returns {outcome,
    index, ret}."""
    if (head_ptr & 0xFFFFFFFF) == 0:
        return {"outcome": "empty", "index": None,
                "ret": target & 0xFFFFFFFF}
    for i, d0 in enumerate(node_data0s):
        if (d0 & 0xFFFFFFFF) == (target & 0xFFFFFFFF):
            return {"outcome": "unlinked", "index": i,
                    "ret": found_ret & 0xFFFFFFFF}
    last = (node_data0s[-1] & 0xFFFFFFFF) if node_data0s else 0
    return {"outcome": "not_found", "index": None, "ret": last}


def mode_word_is_42310c(word62: int) -> int:
    """FUN_42310c mode predicate (slice 283):
    cmpw $0x1e,0x62(obj) sete al (@0x42310c-
    423116). Returns 1 iff u16 == 0x1e."""
    return 1 if (word62 & 0xFFFF) == 0x1E else 0


def mode_word_ok_423118(word62: int) -> int:
    """FUN_423118 mode predicate (slice 283):
    cmpw $0x1f,0x62(obj) sete dl (@0x423119-
    423121); dl!=0 -> ret 1 (@0x423123-423126);
    ==0 -> call FUN_42310c (==0x1e), ax!=0 ->
    ret 1 (@0x423128-423132); else ret eax=0
    passthrough (@0x423137). Returns 1 iff
    u16 in (0x1e, 0x1f)."""
    w = word62 & 0xFFFF
    return 1 if w in (0x1F, 0x1E) else 0


def device4_clamp_451158(value: int) -> tuple:
    """FUN_451158 value clamp (slice 284): test
    %esi jl keep else xor esi (@0x45116d-451171:
    signed value>=0 -> 0, value<0 kept); cmp
    $0xfffff830 (-2000),%esi jg near branch
    (@0x451173-451179, signed). Returns
    (clamped_u32, bucket) with bucket 'far_neg'
    iff clamped <= -2000 (signed), else 'near'."""
    v = _s32(value & 0xFFFFFFFF)
    clamped = v if v < 0 else 0
    bucket = "far_neg" if clamped <= -2000 else "near"
    return (clamped & 0xFFFFFFFF, bucket)


def device4_flagpath_451158(bucket: str,
                            obj_word5c: int) -> str:
    """FUN_451158 flag path (slice 284): 'far_neg'
    -> call FUN_4510c0 (@0x45117b-45117d, sets
    word+0x5c:=0); 'near' -> word[obj+0x5c]==0
    (cmpw jne skip @0x451184-451189) ->
    'call_451100' (sets :=1) else 'skip'."""
    if bucket == "far_neg":
        return "call_4510c0"
    return "call_451100" if (obj_word5c & 0xFFFF) == 0 else "skip"


def device_flag_arg_451100(word60: int) -> int:
    """FUN_451100 flag argument (slice 285): cx =
    word[obj+0x60] (@0x451128); test %cx,%cx
    setne %al; and $0xff,%eax (@0x45112e-451134).
    Returns 1 iff u16 word != 0."""
    return 1 if (word60 & 0xFFFF) != 0 else 0


def device_vfunc_args_451100(iface_ptr: int,
                             word60: int) -> dict:
    """FUN_451100 vfunc call args (slice 285):
    eax=[obj+0x40] iface (@0x451125), edx=[eax]
    vtbl (@0x45112c); pushes flag, 0, 0, ecx=
    [obj+0x40] (@0x451139-451141); call
    *0x30(%edx) (@0x451142), then LeaveCS.
    Returns {slot, stack_args (iface,0,0,flag)}."""
    return {"slot": 0x30,
            "stack_args": (iface_ptr & 0xFFFFFFFF, 0, 0,
                           device_flag_arg_451100(word60))}


def device_ret_451100(fires: bool, incoming_eax: int,
                      leave_result: int) -> int:
    """FUN_451100/4510c0 return (slice 285): fired
    -> eax = LeaveCriticalSection call result
    passthrough (@0x45114a-451154 pops ret; seam
    param); gate-skipped -> incoming eax
    unchanged (je pops ret @0x451151)."""
    if fires:
        return leave_result & 0xFFFFFFFF
    return incoming_eax & 0xFFFFFFFF


def bucket427368_gate(climb_ax: int) -> bool:
    """FUN_427368 entry gate (slice 286): ax =
    FUN_4485d4([0x460c9c]) (@0x427372); test %ax
    jne ret (@0x427377-42737a). Proceeds iff
    (ax&0xffff)==0."""
    return (climb_ax & 0xFFFF) == 0


def bucket427368_mid(local_e: int, local_6: int) -> tuple:
    """FUN_427368 rect diff (slice 286): edx =
    dword[esp+0xe], eax = dword[esp+6]
    (@0x4273a4-4273a8); edx -= eax (@0x4273b0);
    word[esp+0xe] = dx (@0x4273b8). Returns
    (diff_u32, diff_word)."""
    diff = (local_e - local_6) & 0xFFFFFFFF
    return (diff, diff & 0xFFFF)


def bucket427368_halve(global_469012: int,
                       local_2: int) -> int:
    """FUN_427368 signed halve (slice 286): eax =
    sar16([0x469012]) - sar16(dword[esp+2])
    (@0x4273c2-4273d1); edx = eax>>31 arith
    (@0x4273d5); eax -= edx (@0x4273d8); eax >>=
    1 arith (@0x4273da) — truncating divide by
    2 toward zero. Returns signed halved."""
    diff = _sar16_hi(global_469012) - _sar16_hi(local_2)
    adj = diff - (-1 if diff < 0 else 0)
    return adj >> 1


def bucket427368_block(word_469014: int,
                       local_4: int) -> bool:
    """FUN_427368 centering block gate
    (slice 286): ax = word[0x469014]
    (@0x4273b2); bx = dword[esp+4] (@0x4273ac);
    cmp %bx,%ax jle skip (@0x4273bd-4273c0,
    signed 16-bit). Block runs iff
    s16(word) > s16(local4 low word)."""
    return _s16(word_469014 & 0xFFFF) > _s16(local_4 & 0xFFFF)


def rect_producer_apply_447b5c(byte20: int) -> dict:
    """FUN_447b5c rect producer (slice 287): ah =
    byte[obj+0x20] (@0x447b65); ah |= 1, stored
    back (@0x447b6d-447b72). Then memset local
    0x14 + word=6 block -> FUN_447ca0(obj,
    block, mask=1) (@0x447b75-447b93); memset +
    word=3 block -> FUN_447ca0(obj, block,
    mask=1) (@0x447b98-447bb8). Return = second
    apply result (seam). Returns {new_byte20,
    blocks ((word0, mask), ...)} — cf.
    FUN_446c40's ((4,0xffff),(3,1))."""
    return {"new_byte20": (byte20 | 1) & 0xFF,
            "blocks": ((6, 1), (3, 1))}


def apply_rect_copies_4484b4(rect_words: tuple) -> tuple:
    """FUN_4484b4 rect copies (slice 288): ebx=obj,
    ecx=edx rect (@0x4484b6-4484b8); eax=obj+8,
    call FUN_44b0c8 copy8 (@0x4484ba-4484bd);
    eax=obj+0x18, edx=ecx, copy8 again
    (@0x4484c2-4484c7). Both obj+8 and obj+0x18
    receive the rect words. Returns (at_plus8,
    at_plus18) copies."""
    return (copy8_words(rect_words), copy8_words(rect_words))


def apply_children_order_4484b4(child_count: int) -> list:
    """FUN_4484b4 child walk (slice 288): edx =
    dword[obj+0x2c]; loop: eax=[edx] child,
    call FUN_448500 (@0x4484d3-4484dc); edx =
    [edx+4] next (@0x4484e1). Returns child
    indices in call order."""
    return list(range(child_count))


def apply_preorder_448500(node) -> list:
    """FUN_448500 recursive refresh (slice 288):
    call FUN_447030(self) (@0x448503), then walk
    dword[obj+0x2c] children calling FUN_448500
    recursively (@0x448508-44851b). Node dicts
    {tag, children}. Returns preorder tags
    including self."""
    out = [node["tag"]]
    for child in node.get("children", []):
        out.extend(apply_preorder_448500(child))
    return out


def apply_tail_4484b4(obj_plus2: int) -> tuple:
    """FUN_4484b4 tail call (slice 288): edx=3,
    eax=dword[obj+2], ebx=1 (@0x4484e8-4484f0);
    call FUN_447de8 (@0x4484f5) — eax preserved
    to ret. Returns (arg_eax, arg_edx=3) seam."""
    return (obj_plus2 & 0xFFFFFFFF, 3)


def crewphoto_outer_42c0b4(word0: int) -> str:
    """vehCrewPhoto outer dispatch (slice 326):
    ax=word[block] (@0x42c0c5); cmp $4 jb
    selpath (@0x42c0cc-42c0d0), jbe ==4 load
    @0x42c0e0, cmp $5 je clean @0x42c112
    (@0x42c0d8-42c0dc), other jmp selpath
    @0x42c14e."""
    w = word0 & 0xFFFF
    if w == 4:
        return "load"
    if w == 5:
        return "clean"
    return "selpath"


def crewphoto_sel_gates_42c0b4(sel_460ca0: int,
                              gate_417540: int) -> str:
    """vehCrewPhoto selpath gates (slice 326):
    ebp=[0x460ca0]==-1 (full dword cmp
    @0x42c14e-42c157) -> je ret0 xor eax
    @0x42c171; FUN_417540(ebp, sar16([0x460ca2]))
    (@0x42c159-42c164)==0 -> ret0 (@0x42c16d-f);
    else proceed with ecx=ebp=unit (@0x42c169-6b)."""
    if (sel_460ca0 & 0xFFFFFFFF) == 0xFFFFFFFF:
        return "ret0_nosel"
    if (gate_417540 & 0xFFFFFFFF) == 0:
        return "ret0_gate"
    return "proceed"


def crewphoto_inner_42c0b4(word0: int) -> str:
    """vehCrewPhoto inner dispatch (slice 326):
    ax=word[block] (@0x42c17c); cmp $0xc jb low
    (@0x42c17f-83), jbe ==12 call_417180
    @0x42c364, cmp $0xd jbe ==13 call_4171b4
    @0x42c378, cmp $0x1a je case26 @0x42c2de,
    else jmp ret0-local @0x42c38c. Low
    (@0x42c1a4): <3 ret0, ==3 draw @0x42c1cd,
    ==9 case9 @0x42c319, other ret0-local
    @0x42c1ba."""
    w = word0 & 0xFFFF
    return {3: "draw_42c1cd", 9: "case9_42c319",
            12: "call_417180", 13: "call_4171b4",
            26: "case26_42c2de"}.get(w, "ret0")


def crewphoto_loads_42c0b4(cbmp_2bb5: int,
                           cbmp_2f94: int) -> dict:
    """vehCrewPhoto case4 loads (slice 326):
    cbmp FUN_440db8(0x2bb5) -> [0x4663c0]
    (@0x42c0e0-42c0f4), cbmp 0x2f94 ->
    [0x4663bc] (@0x42c0ef-42c103); eax=1 ret
    (@0x42c108-10d jmp epilogue 0x42c396)."""
    return {0x4663C0: cbmp_2bb5 & 0xFFFFFFFF,
            0x4663BC: cbmp_2f94 & 0xFFFFFFFF}


def crewphoto_cleanup_42c0b4(g_4663c0: int,
                            g_4663bc: int) -> dict:
    """vehCrewPhoto case5 cleanup (slice 326):
    [0x4663c0]!=0 -> FUN_4411c4 + zero
    (@0x42c112-42c125 je skip); [0x4663bc]!=0
    -> FUN_4411c4 + zero (@0x42c12b-42c13e);
    ret eax=1 (@0x42c144-49). Conditional
    releases in c0,bc order."""
    released = []
    if (g_4663c0 & 0xFFFFFFFF) != 0:
        released.append(0x4663C0)
    if (g_4663bc & 0xFFFFFFFF) != 0:
        released.append(0x4663BC)
    return {"released_4411c4": list(released),
            "zeroed": list(released)}


def crewphoto_word3_primary_42c0b4(g_416720: int,
                                  g_416be0: int) -> str:
    """vehCrewPhoto word3 primary (slice 326):
    FUN_416720(unit)==0 -> je alt @0x42c25c
    (@0x42c1cd-42c1d8); FUN_416be0(unit)!=0 ->
    jne @0x42c24c -> FUN_448614 (@0x42c1de-e7,
    @0x42c24c-57) then alt; ==0 fallthrough
    pack+snap+ FUN_448614 (@0x42c1e9-42c257)
    then alt."""
    if (g_416720 & 0xFFFFFFFF) == 0:
        return "alt_42c25c"
    if (g_416be0 & 0xFFFFFFFF) != 0:
        return "draw_448614_then_alt"
    return "pack_draw_448614_then_alt"


def crewphoto_word3_alt_42c0b4(g_415238: int,
                              g_4663c0: int) -> str:
    """vehCrewPhoto word3 alt (slice 326):
    @0x42c25c FUN_415238(unit) ax==0 -> je
    ret-local (@0x42c25c-42c266 je 0x42c392);
    [0x4663c0]==0 -> je ret-local (@0x42c26c-73);
    else FUN_448614([4663c0]) @0x42c290-42c2cc
    ret local=1 (fallthrough from primary too)."""
    if (g_415238 & 0xFFFF) == 0:
        return "ret1_skip"
    if (g_4663c0 & 0xFFFFFFFF) == 0:
        return "ret1_skip2"
    return "draw2_448614_ret1"


def crewphoto_word9_42c0b4(block10_byte: int) -> str:
    """vehCrewPhoto word9 (slice 326):
    testb $1,block+0x10 (@0x42c319-1d); set ->
    FUN_415978/40511c/FUN_405550 draw ret
    local (@0x42c31f-42c337); clear ->
    FUN_42a868(unit,edx=1) ret local
    (@0x42c349-42c352)."""
    if (block10_byte & 1) != 0:
        return "draw_405550_ret1"
    return "call_42a868_ret1"


def crewphoto_word26_42c0b4(g_416720: int) -> str:
    """vehCrewPhoto word26 (slice 326):
    FUN_416720(unit)==0 -> je ret-local
    (@0x42c2de-42c2e9 je 0x42c392); else
    FUN_448754(esi photo) (@0x42c2ef-42c307)
    ret local=1."""
    if (g_416720 & 0xFFFFFFFF) == 0:
        return "ret1_nophoto"
    return "call_448754_ret1"


def crewphoto_outcome_42c0b4(word0: int,
                             sel_460ca0: int,
                             gate_417540: int) -> dict:
    """vehCrewPhoto outcome (slice 326): local
    [esp+0x2c]=1 (@0x42c0c0-c8); outer load/
    clean ret eax=1; selpath gates ret0
    direct; inner ret0 words -> local:=0
    @0x42c38c/42c1ba ret0; inner real cases
    (3/9/12/13/26) ret local=1."""
    o = crewphoto_outer_42c0b4(word0)
    if o == "load":
        return {"case": "load", "ret": 1}
    if o == "clean":
        return {"case": "clean", "ret": 1}
    g = crewphoto_sel_gates_42c0b4(sel_460ca0, gate_417540)
    if g != "proceed":
        return {"case": g, "ret": 0}
    inner = crewphoto_inner_42c0b4(word0)
    if inner == "ret0":
        return {"case": "ret0", "ret": 0}
    return {"case": inner, "ret": 1}


def crewweapphoto_case_42c3cc(word0: int):
    """vehCrewWeapPhoto case (slice 327): dx =
    word[block] (@0x42c3d7); ==5 je early
    (@0x42c3df-e3) or word==4 (@0x42c3e5-eb)
    shared xor eax ret0 @0x42c3eb. Else
    gates, ax=word-3 cmp $0xa ja ret0
    (@0x42c436-43d); JT @0x42c3a0 (@0x42c448):
    words 3..13 -> 3 photo 42c450, 4-8 ret0
    42c52d, 9 case9 42c4d0, 10/11 ret0,
    12 call 417180 42c50b, 13 call 4171b4
    42c51c."""
    w = word0 & 0xFFFF
    if w in (4, 5):
        return "early_ret0"
    idx = (w - 3) & 0xFFFF
    if idx > 10:
        return None
    return ("photo_42c450", "ret0", "ret0", "ret0",
            "ret0", "ret0", "case9_42c4d0", "ret0",
            "ret0", "call_417180", "call_4171b4")[idx]


def crewweapphoto_outcome_42c3cc(word0: int,
                                 sel_460ca0: int,
                                 gate_417540: int,
                                 gate_416734: int) -> dict:
    """vehCrewWeapPhoto outcome (slice 327):
    edi=1 (@0x42c3da); early xor ret0;
    [0x460ca0]==-1 -> ret0 direct (@0x42c3f2-f9
    je 0x42c414); FUN_417540 result edx==0 ->
    ret0 (@0x42c409-412); FUN_416734(unit42c40e
    eax) ecx==0 -> ret0 direct (@0x42c41e-27);
    JT ret0 cases xor edi @0x42c52d; word3
    photo null -> ret1 via 0x42c52f mov edi
    (@0x42c459-5b je); others ret edi=1."""
    c = crewweapphoto_case_42c3cc(word0)
    if c == "early_ret0" or c is None or c == "ret0":
        return {"case": c, "ret": 0}
    if (sel_460ca0 & 0xFFFFFFFF) == 0xFFFFFFFF:
        return {"case": c, "ret": 0}
    if (gate_417540 & 0xFFFFFFFF) == 0:
        return {"case": c, "ret": 0}
    if (gate_416734 & 0xFFFFFFFF) == 0:
        return {"case": c, "ret": 0}
    return {"case": c, "ret": 1}


def crewweapphoto_center_42c3cc(obj_dword_c: int,
                                snap_dword_4: int,
                                obj_unaligned_a: int,
                                snap_unaligned_2: int):
    """vehCrewWeapPhoto word3 center pack
    (slice 327): bx = halve_trunc(sarhi(
    objrect dword@[esp+0xc]) - sarhi(snap
    dword@[esp+4])) (@0x42c475-92 sar31/sub/
    sar1); dx = halve_trunc(sarhi(unaligned
    dword@[esp+0xa]) - sarhi(unaligned dword@
    [esp+2])) (@0x42c48e-a9); FUN_44add0 pack
    (dx->word0, bx->word2) (@0x42c4ab-b4,
    44add0 di->out+2 ax->out). Objrect via
    FUN_448520 (esp+8), snap via FUN_443174
    (esp) (@0x42c461-70). Returns (dx,bx) u16."""
    bx = _halve_trunc(_sar16_hi(obj_dword_c)
                      - _sar16_hi(snap_dword_4))
    dx = _halve_trunc(_sar16_hi(obj_unaligned_a)
                      - _sar16_hi(snap_unaligned_2))
    return (dx & 0xFFFF, bx & 0xFFFF)


def crewweapphoto_word3_42c3cc(photo_41c5f4: int) -> str:
    """vehCrewWeapPhoto word3 gate (slice 327):
    esi=FUN_41c5f4(ecx kind) (@0x42c450-57);
    ==0 -> je ret1 @0x42c52f (@0x42c459-5b);
    else pack center + FUN_448614(esi)
    (@0x42c461-42c4c1) ret edi=1."""
    if (photo_41c5f4 & 0xFFFFFFFF) == 0:
        return "ret1_nophoto"
    return "pack_draw_ret1"


def crewweapphoto_word9_42c3cc() -> dict:
    """vehCrewWeapPhoto word9 sequence
    (slice 327): FUN_41f024(ecx,edx=0x21) ->
    [0x460ca8] (@0x42c4d0-dc); eax=[0x460c9c],
    ebx=1, FUN_4482b4(eax,edx=0x21) treefind
    (@0x42c4e1-eb); edx=9, FUN_447db8(result,9)
    (@0x42c4f0-f5); FUN_42aa6c(ecx) refresh
    (@0x42c4fa-fc); ret edi=1. Constant seam
    (callers modelled elsewhere)."""
    return {"find_41f024_arg": 0x21,
            "store": 0x460CA8,
            "treefind_4482b4_head": 0x460C9C,
            "apply_447db8_arg": 9,
            "refresh": "42aa6c",
            "ret": 1}


def butreact_case_42c558(word0: int):
    """vehButReact case (slice 328): ax =
    word[block]-3 (@0x42c560-63); edi=1
    (@0x42c566); cmp $6 ja ret0 (@0x42c56b-6f
    unsigned -> xor edi @0x42c6d4); JT
    @0x42c53c (@0x42c57a): words 3..9 -> 3
    word3 42c67b, 4 load 42c582, 5 clean
    42c5ab, 6/7/8 ret0 42c6d4, 9 word9 42c5c3."""
    idx = ((word0 & 0xFFFF) - 3) & 0xFFFF
    if idx > 6:
        return None
    return ("word3_42c67b", "load_42c582", "clean_42c5ab",
            "ret0", "ret0", "ret0", "word9_42c5c3")[idx]


def butreact_ret_42c558(word0: int) -> int:
    """vehButReact return (slice 328): edi=1
    (@0x42c566); ja/ret0 xor edi @0x42c6d4;
    word3/word9 gate failures jl/jne/je ->
    0x42c6d6 mov edi (ret1, NOT xor); load/
    clean/word3/word9 success ret edi=1."""
    c = butreact_case_42c558(word0)
    return 0 if (c is None or c == "ret0") else 1


def butreact_gates_42c558(sel_460ca0: int,
                          sel_460ca4: int,
                          gate_417540: int) -> str:
    """vehButReact word3/word9 gates (slice
    328): cmpl $0,[0x460ca0] jl ret1
    (@0x42c67b-82 / @0x42c5c3-ca signed);
    cmpl $0,[0x460ca4] jne ret1 (@0x42c684-8b
    / @0x42c5d0-d7); FUN_417540([460ca0],
    sar16([460ca2]))==0 -> ret1 (@0x42c68d-a2
    / @0x42c5dd-f4). Else proceed."""
    if _s32(sel_460ca0 & 0xFFFFFFFF) < 0:
        return "ret1_nosel"
    if (sel_460ca4 & 0xFFFFFFFF) != 0:
        return "ret1_busy"
    if (gate_417540 & 0xFFFFFFFF) == 0:
        return "ret1_nogate"
    return "proceed"


def butreact_loads_42c558(cbmp_2b79: int) -> dict:
    """vehButReact case4 load (slice 328):
    cbmp FUN_440db8(0x2b79) -> [0x4663cc]
    (@0x42c582-96); FUN_448530(obj,obj)
    rect pack (@0x42c59b-9f); ret1."""
    return {0x4663CC: cbmp_2b79 & 0xFFFFFFFF}


def butreact_cleanup_42c558() -> dict:
    """vehButReact case5 cleanup (slice 328):
    eax=[0x4663cc] FUN_4411c4 unconditional
    (@0x42c5ab-b0, no test); [0x4663cc]:=0
    (@0x42c5b5-b7); ret1."""
    return {"released_4411c4": [0x4663CC],
            "zeroed": [0x4663CC]}


def butreact_word3_42c558(word_4663ca: int,
                          unit_ee_dword: int) -> dict:
    """vehButReact word3 react (slice 328):
    dx=word[0x4663ca] zeroext-ish (@0x42c6a4);
    imul dx *= dword[unit+0xee] 16-bit
    (@0x42c6ab); word[0x4663c6]=dx
    (@0x42c6ba); FUN_448614([4663cc],
    0x4663c4, ecx=0, ebx=0) (@0x42c6b3-c8)
    ret1. Store is low16 of product."""
    store = ((word_4663ca & 0xFFFF)
             * (unit_ee_dword & 0xFFFFFFFF)) & 0xFFFF
    return {"store_4663c6": store,
            "draw": "448614_4663cc_4663c4"}


def butreact_word9_42c558(g_4663c6_dword: int,
                          block0_dword: int,
                          unit_ee_dword: int,
                          eax_word_ca: int) -> dict:
    """vehButReact word9 cycle (slice 328):
    q1 = trunc(sarhi([0x4663c6])/3)
    (@0x42c5fa-60d idiv ecx=3); q2 =
    trunc(sarhi(block dword0)/q1)
    (@0x42c60f-61b idiv ecx=q1; q1==0 mirrors
    idiv fault); ecx=q2+1 (@0x42c61d lea);
    signed clamp ecx>3 -> 3 (@0x42c620-25
    jle); esi=[unit+0xee]; ecx==esi -> ecx^=
    esi (=0) toggle (@0x42c62a-34);
    [unit+0xee]=ecx (@0x42c636); ecx==3 ->
    FUN_414bc4(unit,3) (@0x42c63c-45);
    FUN_41883c(unit) (@0x42c64a-4c);
    ecx *= eax (word[4663ca] ax load, upper
    bits preserved seam) (@0x42c651-57);
    word[0x4663c6]=cx (@0x42c666);
    FUN_448614([4663cc],0x4663c4) ret1."""
    q1 = _trunc_div(_sar16_hi(g_4663c6_dword), 3)
    q2 = _trunc_div(_sar16_hi(block0_dword), q1)
    ecx = q2 + 1
    if ecx > 3:
        ecx = 3
    ee = unit_ee_dword & 0xFFFFFFFF
    final = 0 if ecx == _s32(ee) else ecx
    store_c6 = (final * (eax_word_ca & 0xFFFFFFFF)) & 0xFFFF
    return {"q1": q1, "q2plus1_clamped": ecx,
            "final_ee": final, "store_ee": final,
            "call_414bc4": final == 3,
            "store_4663c6": store_c6}


def bighealth_case_42c6e0(word0: int):
    """vehBigHealth case (slice 329): ax =
    word[block] (@0x42c6ef); cmp $4 jb/jbe
    (@0x42c6f6-fc), cmp $5 je (@0x42c6fe-702),
    cmp $3 je (@0x42c709-0d). Returns 3/4/5
    or None (-> local:=0 @0x42c8fe)."""
    w = word0 & 0xFFFF
    return w if w in (3, 4, 5) else None


def bighealth_outcome_42c6e0(word0: int) -> dict:
    """vehBigHealth outcome (slice 329):
    local [esp+0xc]=1 (@0x42c6ea-f2); word3
    gates/draw/special all ret local=1
    (epilogue @0x42c904); word4 load ret1;
    word5 clean ret1; else local:=0 ret0."""
    c = bighealth_case_42c6e0(word0)
    return {"case": c, "ret": 0 if c is None else 1}


def bighealth_loads_42c6e0(cbmp_2ba8: int, cbmp_2ba7: int,
                           cbmp_2ba6: int, cbmp_2ba9: int,
                           cbmp_2baa: int) -> dict:
    """vehBigHealth case4 loads (slice 329)
    in call order: cbmp FUN_440db8(0x2ba8) ->
    [0x4663d8] (@0x42c718-2c), 0x2ba7 ->
    [0x4663dc] (@0x42c727-40), 0x2ba6 ->
    [0x4663e0] (@0x42c73b-54), 0x2ba9 ->
    [0x4663d4] (@0x42c74f-68), 0x2baa ->
    [0x4663d0] (@0x42c763-77)."""
    vals = (cbmp_2ba8, cbmp_2ba7, cbmp_2ba6,
            cbmp_2ba9, cbmp_2baa)
    keys = (0x4663D8, 0x4663DC, 0x4663E0,
            0x4663D4, 0x4663D0)
    return {k: v & 0xFFFFFFFF for k, v in zip(keys, vals)}


def bighealth_cleanup_42c6e0(g_d8: int, g_dc: int, g_e0: int,
                            g_d4: int, g_d0: int) -> dict:
    """vehBigHealth case5 cleanup (slice 329):
    per global in order d8 (@0x42c781-94),
    dc (@0x42c79a-ad), e0 (@0x42c7b3-c6), d4
    (@0x42c7cc-dc), d0 (@0x42c7e2-f9):
    nonzero -> FUN_4411c4 + zero (test/je
    skip each). Conditional releases."""
    released = []
    for key, val in ((0x4663D8, g_d8), (0x4663DC, g_dc),
                     (0x4663E0, g_e0), (0x4663D4, g_d4),
                     (0x4663D0, g_d0)):
        if (val & 0xFFFFFFFF) != 0:
            released.append(key)
    return {"released_4411c4": list(released),
            "zeroed": list(released)}


def bighealth_draw_gates_42c6e0(sel_460ca0: int,
                                gate_417540: int) -> str:
    """vehBigHealth word3 gates (slice 329):
    esi=[0x460ca0]==-1 -> je ret-local
    (@0x42c80c-15 je 0x42c904, ret1);
    FUN_417540(esi, sar16([0x460ca2]))==0 ->
    ret1 (@0x42c81b-2f je). Else proceed
    (FUN_448530 pack @0x42c835-3b seam)."""
    if (sel_460ca0 & 0xFFFFFFFF) == 0xFFFFFFFF:
        return "ret1_nosel"
    if (gate_417540 & 0xFFFFFFFF) == 0:
        return "ret1_nogate"
    return "proceed"


def bighealth_sprite_42c6e0(g_415424_ax: int,
                            g_417268_ax: int,
                            val_a: int):
    """vehBigHealth word3 sprite select
    (slice 329): edx=ecx=FUN_416ba0(unit) val
    A (@0x42c840-49); FUN_415424(unit) ax==0
    -> band (@0x42c84d-55 je 0x42c884);
    FUN_417268(unit) ax!=0 -> band
    (@0x42c857-61 jne); A!=0 -> band
    (@0x42c863-65 jne). All-zero special:
    FUN_448614([4663d4]) then ecx=FUN_416be8
    (unit) (@0x42c867-82), sprite=[4663d0].
    Band (signed jge): A<0x19 -> [0x4663d8]
    (@0x42c884-8e), <0x46 -> [0x4663dc]
    (@0x42c890-9a), else [0x4663e0]
    (@0x42c89c-a1). Returns (label, sprite
    global or special marker)."""
    if ((g_415424_ax & 0xFFFF) != 0
            and (g_417268_ax & 0xFFFF) == 0
            and (val_a & 0xFFFFFFFF) == 0):
        return ("special", 0x4663D0)
    a = _s32(val_a & 0xFFFFFFFF)
    if a < 0x19:
        return ("band_low", 0x4663D8)
    if a < 0x46:
        return ("band_mid", 0x4663DC)
    return ("band_high", 0x4663E0)


def bighealth_bar_42c6e0(pack_dword4: int,
                         pack_dword6: int,
                         ecx_value: int,
                         sprite_ptr: int) -> dict:
    """vehBigHealth word3 bar math (slice
    329): ebx=sarhi([esp+4]) (@0x42c8a3-a7);
    edx=ebx*ecx_value imul (@0x42c8aa-ac);
    pct=trunc(edx/100) eax->ecx (@0x42c8af-bb
    sar31/idiv 100); ebx-=pct (@0x42c8bd);
    pack FUN_44add0(esp+8, dx=0, bx=remaining)
    (@0x42c8bf-c5); eax=[esp+6] dword - pct;
    word[esp+6]=pct cx (@0x42c8d0), word
    [esp+2]=ax (@0x42c8d5); pct==0 -> ret1,
    sprite==0 -> ret1 (@0x42c8da-e0), else
    FUN_448614(sprite) (@0x42c8e2-ec)."""
    width = _sar16_hi(pack_dword4)
    pct = _trunc_div(width * _s32(ecx_value & 0xFFFFFFFF), 100)
    return {"pct": pct, "remaining": width - pct,
            "word6_store": pct & 0xFFFF,
            "word2_store": ((pack_dword6 & 0xFFFFFFFF) - pct) & 0xFFFF,
            "draw": pct != 0 and (sprite_ptr & 0xFFFFFFFF) != 0}


def ecg_case_42c94c(word0: int):
    """vehECG case (slice 330): ax =
    word[block]-3 (@0x42c955-5d); cmp $0xd ja
    ret0-local (@0x42c964-68 -> xor ecx
    @0x42cb7e); JT @0x42c914 (@0x42c973):
    words 3..16 -> 3 noop ret1 42cb84,
    4 load 42c97b, 5 clean 42c9e3, 6-11
    ret0, 12 timer-set 42ca38, 13 timer-get
    42ca53, 14/15 ret0, 16 draw 42ca6f."""
    idx = ((word0 & 0xFFFF) - 3) & 0xFFFF
    if idx > 13:
        return None
    return ("ret1_noop", "load_42c97b", "clean_42c9e3",
            "ret0", "ret0", "ret0", "ret0", "ret0", "ret0",
            "case12_42ca38", "case13_42ca53", "ret0",
            "ret0", "draw_42ca6f")[idx]


def ecg_outcome_42c94c(word0: int,
                       gate_4485d4_ax: int,
                       sel_460ca0: int,
                       gate_417540: int) -> dict:
    """vehECG outcome (slice 330): local
    [esp+0xc]=1 (@0x42c958-60); noop/load/
    clean/12/13 ret local=1; ret0 cases
    local:=0 (@0x42cb7e); draw gates:
    FUN_4485d4(obj) ax==0 -> ret0 direct xor
    (@0x42ca6f-79 je 0x42ca9d), [0x460ca0]==-1
    -> ret0 (@0x42ca7b-82), FUN_417540==0 ->
    ret0 (@0x42ca84-9b); draw success and
    sprite-null -> ret local=1 (@0x42cae2-e4)."""
    c = ecg_case_42c94c(word0)
    if c is None or c == "ret0":
        return {"case": c, "ret": 0}
    if c == "draw_42ca6f":
        if (gate_4485d4_ax & 0xFFFF) == 0:
            return {"case": c, "ret": 0}
        if (sel_460ca0 & 0xFFFFFFFF) == 0xFFFFFFFF:
            return {"case": c, "ret": 0}
        if (gate_417540 & 0xFFFFFFFF) == 0:
            return {"case": c, "ret": 0}
    return {"case": c, "ret": 1}


def ecg_loads_42c94c(cbmp_2bb7: int, cbmp_2bb8: int,
                     cbmp_2bb9: int, cbmp_2bba: int) -> dict:
    """vehECG case4 loads (slice 330) in call
    order: cbmp FUN_440db8(0x2bb7) ->
    [0x4663f4] (@0x42c97b-8f), 0x2bb8 ->
    [0x4663f0] (@0x42c98a-a3), 0x2bb9 ->
    [0x4663ec] (@0x42c99e-b7), 0x2bba ->
    [0x4663e8] (@0x42c9b2-cb); FUN_4480b0(obj)
    (@0x42c9d0-d2 seam); ret local=1."""
    return {0x4663F4: cbmp_2bb7 & 0xFFFFFFFF,
            0x4663F0: cbmp_2bb8 & 0xFFFFFFFF,
            0x4663EC: cbmp_2bb9 & 0xFFFFFFFF,
            0x4663E8: cbmp_2bba & 0xFFFFFFFF}


def ecg_cleanup_42c94c() -> dict:
    """vehECG case5 cleanup (slice 330):
    unconditional FUN_4411c4 + zero in order
    [4663f4] (@0x42c9e3-f4), [4663f0]
    (@0x42c9ef-04), [4663ec] (@0x42c9ff-14),
    [4663e8] (@0x42ca0f-21), then
    FUN_4480e0(obj) (@0x42ca1f-27); ret
    local=1 (no test instructions)."""
    order = [0x4663F4, 0x4663F0, 0x4663EC, 0x4663E8]
    return {"released_4411c4": list(order),
            "zeroed": list(order), "call_4480e0": True}


def ecg_timer_42c94c() -> dict:
    """vehECG words 12/13 timer (slice 330):
    word12: eax=0xe5 FUN_422988 -> [0x4663e4]
    (@0x42ca38-42); word13: eax=0xe5,
    edx=[0x4663e4] FUN_422c24 (@0x42ca53-5e);
    both ret local=1."""
    return {"case12": {"fn": "422988", "arg": 0xE5,
                       "store": 0x4663E4},
            "case13": {"fn": "422c24", "arg": 0xE5,
                       "arg2_global": 0x4663E4}}


def ecg_sprite_42c94c(gate_416b98: int,
                      gate_417268_ax: int,
                      gate_416be0: int) -> int:
    """vehECG word16 sprite select (slice
    330): FUN_416b98(unit) eax unsigned >0
    (jbe @0x42caa4-ab on eax==0): FUN_417268
    (unit) ax==0 -> edi=[0x4663f4]
    (@0x42caaf-c7 je), ax!=0 -> [0x4663ec]
    (@0x42cab9). Alt (eax==0): FUN_416be0
    (unit)!=0 -> [0x4663f0] (@0x42cac9-dc
    jne), ==0 -> [0x4663e8] (@0x42cad4).
    Returns sprite global address."""
    if (gate_416b98 & 0xFFFFFFFF) != 0:
        if (gate_417268_ax & 0xFFFF) == 0:
            return 0x4663F4
        return 0x4663EC
    if (gate_416be0 & 0xFFFFFFFF) != 0:
        return 0x4663F0
    return 0x4663E8


def ecg_blink_42c94c(tick_461318: int,
                     divisor_44857c: int) -> dict:
    """vehECG word16 blink (slice 330):
    ebx=FUN_44857c(obj) (@0x42caea-f3);
    eax=[0x461318] unsigned div ebx
    (@0x42caf5-fa, edx=0); remainder!=0 ->
    skip blink draw (@0x42cafc-fe jne
    0x42cb13); rem==0 -> FUN_448598(obj)
    + FUN_448614 (@0x42cb00-0e). Divisor 0
    mirrors div fault."""
    rem = (tick_461318 & 0xFFFFFFFF) % (divisor_44857c & 0xFFFFFFFF)
    return {"rem": rem, "blink_draw": rem == 0}


def ecg_phase_42c94c(tick_461318: int,
                     snap_dword2: int,
                     divisor_44857c: int) -> dict:
    """vehECG word16 phase (slice 330):
    FUN_443174 snap -> esp (@0x42cb13-17);
    ebx=sarhi([esp+2]) (@0x42cb1c-27);
    eax=[0x461318] unsigned div ebx ->
    edx rem1; word[esp]=dx (@0x42cb31);
    word[esp+4]=1 (@0x42cb35); FUN_44857c
    again -> ebx; eax=[0x461318] div ebx ->
    edx rem2; pack FUN_44add0(esp+8, dx=rem2,
    bx=1) (@0x42cb3a-5a); FUN_448614 draw
    (@0x42cb5f-67); [0x461318]++ (@0x42cb6c).
    Zero divisors mirror div fault."""
    tick = tick_461318 & 0xFFFFFFFF
    ebx_u = _sar16_hi(snap_dword2) & 0xFFFFFFFF
    rem1 = tick % ebx_u
    div2_u = divisor_44857c & 0xFFFFFFFF
    rem2 = tick % div2_u
    return {"word0_store": rem1 & 0xFFFF, "word4_store": 1,
            "pack": (rem2 & 0xFFFF, 1), "tick_inc": True}


def head_prelude_42fafc(kind_ax: int,
                          value_44857c: int) -> dict:
    """vehHead prelude locals (slice 331):
    FUN_4485d0(obj) x2 (@0x42fb04-0b seam);
    FUN_4482e4 result ax cmp $0x13 sete ->
    edi kind13 bool (@0x42fb15-27); local
    [esp+0x34]=1 ret (@0x42fb10-1a);
    FUN_44857c(obj) cmp $0x14 setl (signed)
    -> ebx bool stored [esp+0x38] small
    (@0x42fb29-3b)."""
    return {"kind13": 1 if (kind_ax & 0xFFFF) == 0x13 else 0,
            "small": 1 if _s32(value_44857c & 0xFFFFFFFF) < 0x14 else 0}


def head_case_42fafc(word0: int) -> str:
    """vehHead dispatch (slice 331): ax =
    word[block] (@0x42fb38); cmp $0xb jb low
    (@0x42fb3f-43), jbe ==11 word11 @0x4301bb;
    cmp $0xd jb ==12 @0x42fc9a, jbe ==13
    @0x42fcc7; cmp $0x1a jb ret0 @0x43026a,
    jbe ==26 @0x42ffd9; cmp $0x1b je ==27
    @0x4300ca; else ret0. Low (@0x42fb7e):
    <4 @0x42fbad: ==3 draw @0x42fcf4 else
    ret0; ==4 load @0x42fbca; ==5 clean
    @0x42fc40; ==9 word9 @0x430208; else
    ret0-local (@0x42fb9a)."""
    w = word0 & 0xFFFF
    return {3: "draw_42fcf4", 4: "load_42fbca",
            5: "clean_42fc40", 9: "word9_430208",
            11: "word11_4301bb", 12: "call_417180_gate",
            13: "call_4171b4_gate", 26: "word26_42ffd9",
            27: "word27_4300ca"}.get(w, "ret0")


def head_outcome_42fafc(word0: int) -> dict:
    """vehHead outcome (slice 331): local
    [esp+0x34]=1; ret0 cases xor ecx ->
    local:=0 (@0x42fb9a/b7, @0x43026a);
    every real case and every case gate
    failure jumps to shared epilogue
    @0x430270 ret local=1."""
    c = head_case_42fafc(word0)
    return {"case": c, "ret": 0 if c == "ret0" else 1}


def head_fnptr_42fafc(small_word: int) -> int:
    """vehHead getter select (slice 331):
    cmpw $0,[esp+0x38] (small) jne fnptr
    0x416728 else 0x416724 (@0x42fd89-9b
    word3; same shape @0x42fff3-430002
    word26, @0x4300e4-test word27)."""
    return 0x416728 if (small_word & 0xFFFF) != 0 else 0x416724


def head_load_42fafc(kind13: int,
                     gate_44858c: int,
                     gate_46132c: int,
                     gate_461330: int,
                     cbmp_2bcb: int,
                     cbmp_305c: int) -> dict:
    """vehHead word4 load tail (slice 331):
    kind13 (edi)!=0 -> edx=FUN_44858c(obj)
    (@0x42fbca-d6); ==0 -> edx=FUN_44dc6c
    (eax=1, edx=0xe) (@0x42fbdd-e7);
    FUN_448584(obj, edx) (@0x42fbec-f0);
    [0x46132c]==0 -> cbmp 0x2bcb stored
    (@0x42fbf5-0d); [0x461330]!=0 -> ret
    local skip (@0x42fc12-19 jne 0x430270),
    ==0 -> cbmp 0x305c stored
    (@0x42fc1f-2e); ret local=1."""
    loaded = []
    if (gate_46132c & 0xFFFFFFFF) == 0:
        loaded.append((0x46132C, cbmp_2bcb & 0xFFFFFFFF))
    if (gate_461330 & 0xFFFFFFFF) == 0:
        loaded.append((0x461330, cbmp_305c & 0xFFFFFFFF))
    return {"arg_448584": "44858c_result" if kind13 != 0
            else "44dc6c_1_14",
            "loaded": loaded}


def head_clean_42fafc(kind13: int,
                      gate_44858c: int,
                      gate_46132c: int,
                      gate_461330: int) -> dict:
    """vehHead word5 clean (slice 331):
    edi(kind13)!=0 -> skip free (@0x42fc40-43
    jne 0x42fc55); ==0: FUN_44858c(obj)!=0 ->
    FUN_44dc8c(gate) free (@0x42fc45-50);
    [46132c]!=0 -> release+zero (@0x42fc55-65);
    [461330]!=0 -> release+zero
    (@0x42fc6b-7e); FUN_448584(obj, 0)
    (@0x42fc84-88); ret local=1."""
    freed = kind13 == 0 and (gate_44858c & 0xFFFFFFFF) != 0
    released = []
    if (gate_46132c & 0xFFFFFFFF) != 0:
        released.append(0x46132C)
    if (gate_461330 & 0xFFFFFFFF) != 0:
        released.append(0x461330)
    return {"freed_44dc8c": freed,
            "released_4411c4": released,
            "zeroed": list(released)}


def head_word3_snapword_42fafc(kind13: int):
    """vehHead word3 first frame (slice 331):
    ebp=[0x46132c]==0 -> je skip to
    @0x42fd6f (@0x42fcf4-fc); snapshot
    FUN_443174(ebp -> esp+8) (@0x42fd02-04);
    edi(kind13)!=0 -> movw $2,[esp+0xc]
    (@0x42fd09-0e); else unchanged (None)."""
    return 2 if kind13 != 0 else None


def head_word3_pack1_42fafc(dword4: int, dword0: int,
                            dword2: int, dwordm2: int,
                            small_word: int):
    """vehHead word3 pack1 (slice 331):
    FUN_448530(obj -> esp pack) (@0x42fd15-1b);
    ebx = sarhi([esp+4]) + sarhi([esp]) - 3
    (@0x42fd20-2f sar16/add/lea -3);
    edx = sarhi([esp+2]) + sarhi([esp-2]) - 3
    (@0x42fd32-42); FUN_44add0 pack
    (dx->word0, bx->word2) @0x42fd45-49;
    small word [esp+0x38]!=0 -> decw word0
    (@0x42fd4e-56); FUN_448614 draw
    (@0x42fd5b-6a). Returns (word0, word2)."""
    bx = _sar16_hi(dword4) + _sar16_hi(dword0) - 3
    dx = _sar16_hi(dword2) + _sar16_hi(dwordm2) - 3
    if (small_word & 0xFFFF) != 0:
        dx -= 1
    return (dx & 0xFFFF, bx & 0xFFFF)


def head_word3_offset_42fafc(small_word: int,
                             rect_dword14: int) -> int:
    """vehHead word3 tail offset (slice 331):
    @0x42fe6d FUN_448520(obj -> esp+0x10);
    edi=[esp+0x38] small word test: !=0 ->
    edx=2 else edx=4 (@0x42fe7c-8d);
    eax=sarhi([esp+0x14]) - edx; word
    [esp+0x16]=ax (@0x42fe8d-96)."""
    edx = 2 if (small_word & 0xFFFF) != 0 else 4
    return (_sar16_hi(rect_dword14) - edx) & 0xFFFF


def head_gatecall_42fafc(gate_44858c: int,
                         ptr_dword0: int) -> str:
    """vehHead words 12/13 gates (slice 331):
    FUN_44858c(obj)==0 -> ret1 (@0x42fc9a-a3
    / @0x42fcc7-d0 je 0x430270);
    dword[gate]==0 -> ret1 (@0x42fca9-ad /
    @0x42fcd6-da je); else call FUN_417180
    (w12) / FUN_4171b4 (w13) ret1."""
    if (gate_44858c & 0xFFFFFFFF) == 0:
        return "ret1_skip"
    if (ptr_dword0 & 0xFFFFFFFF) == 0:
        return "ret1_skip2"
    return "call_ret1"


def head_word11_42fafc(gate_44858c: int,
                       ptr_dword0: int,
                       block10_byte: int) -> str:
    """vehHead word11 (slice 331): gate==0 ->
    ret1 (@0x4301bb-c4 je 0x430270);
    dword[gate]==0 -> ret1 (@0x4301ca-ce);
    testb $1,block+0x10 clear -> je ret1
    (@0x4301d4-d8); set -> FUN_415978/
    40511c/FUN_405550 draw ret1
    (@0x4301de-f6)."""
    if (gate_44858c & 0xFFFFFFFF) == 0:
        return "ret1_skip"
    if (ptr_dword0 & 0xFFFFFFFF) == 0:
        return "ret1_skip2"
    if (block10_byte & 1) == 0:
        return "ret1_nobit"
    return "draw_405550_ret1"


def head_word9_42fafc(gate_44858c: int,
                      ptr_dword0: int,
                      block10_byte: int,
                      gate_415258_ax: int) -> str:
    """vehHead word9 (slice 331): gate==0 ->
    ret1 (@0x430208-13); dword[gate]==0 ->
    ret1 (@0x430215-19); block+0x10 bit1
    set: FUN_415258(ptr) ax!=0 -> ret1
    (@0x43021b-2b jne 0x430270), ==0 ->
    FUN_428168 ret1 (@0x43022d-39); bit
    clear -> FUN_42a868(ptr, edx=1) ret1
    (@0x43024b-58)."""
    if (gate_44858c & 0xFFFFFFFF) == 0:
        return "ret1_skip"
    if (ptr_dword0 & 0xFFFFFFFF) == 0:
        return "ret1_skip2"
    if (block10_byte & 1) != 0:
        if (gate_415258_ax & 0xFFFF) != 0:
            return "ret1_gate258"
        return "call_428168_ret1"
    return "call_42a868_ret1"


def head_counter_42fafc(counter_before: int,
                        gate_415258_ax: int,
                        gate_4151ac_ax: int) -> dict:
    """vehHead words 26/27 counter (slice
    331): decl [gate+4] (w26 @0x43001b) /
    [gate+8] (w27 @0x43010c); testb $1,new
    set -> FUN_448754 bit (@0x43001e-39 /
    @0x43010f-2a); clear: FUN_415258 ax!=0
    -> draw258 (@0x430040-62 / @0x430131-53),
    ==0: FUN_4151ac ax!=0 -> draw1ac
    (@0x430069-8e / @0x43015a-7f), ==0 ->
    FUN_448614 plain (@0x430095-9d /
    @0x430186-8e); tail signed new>0 ->
    FUN_443c5c ret1 else ret1 skip
    (@0x4300a2-ac / @0x430193-9d jle)."""
    new = (counter_before - 1) & 0xFFFFFFFF
    if (new & 1) != 0:
        branch = "draw_448754_bit"
    elif (gate_415258_ax & 0xFFFF) != 0:
        branch = "draw_448754_258"
    elif (gate_4151ac_ax & 0xFFFF) != 0:
        branch = "draw_448754_1ac"
    else:
        branch = "draw_448614_plain"
    return {"new_counter": new, "branch": branch,
            "tail_443c5c": _s32(new) > 0}


def head_color_42fafc(value_416ba0: int) -> int:
    """vehHead word3 color bands (slice 331):
    FUN_416ba0(ptr) eax signed cmp $0x19
    jge / cmp $0x46 jge (@0x42fe9b-bd):
    <0x19 -> 0x4f, <0x46 -> 0x2c, else
    0x40 (edi color for FUN_448aa4)."""
    v = _s32(value_416ba0 & 0xFFFFFFFF)
    if v < 0x19:
        return 0x4F
    if v < 0x46:
        return 0x2C
    return 0x40


def head_bar1_42fafc(rect_dword14: int,
                     rect_dword12: int,
                     value_416ba0: int) -> dict:
    """vehHead word3 bar1 (slice 331, eax==0
    skips @0x42fec2-c4 je 0x42ff40): width =
    sarhi([esp+0x14]) (@0x42fec6-ca);
    pct = trunc(width*value/100) imul/idiv
    (@0x42fecf-dc); remaining = width-pct;
    pack18 = FUN_44add0(dx=sarhi([esp+0x12])
    -2, bx=remaining) (@0x42fede-ee);
    pack1c = (sarhi([esp+0x12])-2,
    width-1 dec ebx) (@0x42fef3-09);
    FUN_448aa4 x2 with word0s decremented
    between (@0x42ff0e-3b). Returns packs:
    (dx,bx) pairs + pct."""
    width = _sar16_hi(rect_dword14)
    pct = _trunc_div(width * _s32(value_416ba0 & 0xFFFFFFFF), 100)
    w2 = _sar16_hi(rect_dword12) - 2
    return {"pct": pct,
            "pack18": (w2 & 0xFFFF, (width - pct) & 0xFFFF),
            "pack1c": (w2 & 0xFFFF, (width - 1) & 0xFFFF),
            "dec_pack18_w0": (w2 - 1) & 0xFFFF,
            "dec_pack1c_w0": (w2 - 1) & 0xFFFF}


def head_bar2_42fafc(sarhi12: int, sarhi14: int,
                     value_41d090: int) -> dict:
    """vehHead word3 bar2 (slice 331):
    FUN_416734(ptr)==0 -> ret1 (@0x42ff40-4c);
    FUN_448520 again; word[esp+0x14] :=
    low16([esp+0x14]-5) (@0x42ff5d-66, low-word
    store only: sarhi unchanged seam);
    FUN_41d090(kind)==0 -> ret1 (@0x42ff6b-72);
    pct2 = trunc(sarhi12 * value / 100)
    (@0x42ff78-8c); pack18 = (0, sarhi14-2)
    (@0x42ff92-a0); pack1c = (pct2, sarhi14-2)
    (@0x42ffa5-b5); FUN_448aa4 ebx=0x5d
    (@0x42ffba-c7); ret local=1."""
    pct2 = _trunc_div(sarhi12 * _s32(value_41d090 & 0xFFFFFFFF), 100)
    w2 = sarhi14 - 2
    return {"pct2": pct2,
            "pack18": (0, w2 & 0xFFFF),
            "pack1c": (pct2 & 0xFFFF, w2 & 0xFFFF)}


def debug_case_42f06c(word0: int):
    """vehDebug case (slice 332): ax =
    word[block] (@0x42f06e); ecx=1 ret
    (@0x42f071); cmp $3 jb ret0
    (@0x42f076-7a), jbe ==3 (@0x42f07c),
    cmp $4 jne ret0 (@0x42f07e-82).
    Returns 3/4 or None (-> xor ecx ret0
    @0x42f0ac)."""
    w = word0 & 0xFFFF
    return w if w in (3, 4) else None


def debug_outcome_42f06c(word0: int) -> dict:
    """vehDebug outcome (slice 332): cases
    3/4 ret ecx=1; else xor ecx ret0."""
    c = debug_case_42f06c(word0)
    return {"case": c, "ret": 0 if c is None else 1}


def debug_word3_42f06c() -> dict:
    """vehDebug word3 call (slice 332):
    ebx=0x4662b0, edx=0x2c, eax=0xee;
    FUN_44986c(eax, edx, ebx) (@0x42f093-a2);
    ret1. Word4: FUN_4498ec(0x3aa4) font
    (@0x42f084-89) ret1 (seam)."""
    return {"fn": "44986c", "eax": 0xEE, "edx": 0x2C,
            "ebx": 0x4662B0, "font_word4": 0x3AA4}


def teamtab_case_42f0b4(word0: int):
    """vehTeamTab case (slice 333): ax =
    word[block] (@0x42f0c2); ebx=1 local
    [esp]=1 (@0x42f0bd-c5); cmp $3 jne
    ret0-local (@0x42f0c8-cc -> xor ecx
    @0x42f167-69). Returns 3 or None."""
    return 3 if (word0 & 0xFFFF) == 3 else None


def teamtab_outcome_42f0b4(word0: int) -> dict:
    """vehTeamTab outcome (slice 333):
    word3 ret local=1 (incl. [46637c]==0
    je ret @0x42f16c); else ret0."""
    c = teamtab_case_42f0b4(word0)
    return {"case": c, "ret": 0 if c is None else 1}


def teamtab_global_gate_42f0b4(global_46637c: int) -> str:
    """vehTeamTab word3 global gate (slice
    333): cmpl $0,[0x46637c] je ret-local
    (@0x42f0d2-d9 je 0x42f16c); else proceed
    with ecx=[0x4661e0] list, ebx=0x130
    (@0x42f0df-e5)."""
    if (global_46637c & 0xFFFFFFFF) == 0:
        return "ret1_noglobal"
    return "proceed"


def teamtab_loop1_42f0b4(entries) -> dict:
    """vehTeamTab word3 assign loop (slice
    333): ecx=[0x4661e0] (@0x42f0df); loop
    @0x42f0f2: edi=dword[ecx] id; FUN_415424
    (edi) ax==0 -> advance @0x42f12e (no
    slot consumed); !=0: FUN_4482b4(obj,
    ebx) -> FUN_44858c -> dword[ptr]=edi
    assign (@0x42f100-110); FUN_4485d4(node)
    ax==0 -> FUN_447b5c (see apply gate);
    ebx++ cmp $0x13b jg exit1 (@0x42f125-2c
    signed); advance ecx=dword[ecx+4] next
    (@0x42f12e-33), ==0 -> exit2 @0x42f135.
    Entries: (id, gate415424_ax) in list
    order. Returns assigned slots, end ebx,
    exit reason."""
    ebx = 0x130
    assigned = []
    for node_id, gate_ax in entries:
        if (gate_ax & 0xFFFF) != 0:
            assigned.append((ebx, node_id))
            ebx += 1
            if ebx > 0x13B:
                return {"assigned": assigned, "end_slot": ebx,
                        "exit": "slot_overflow"}
    return {"assigned": assigned, "end_slot": ebx,
            "exit": "list_end"}


def teamtab_apply_gate_42f0b4(gate_4485d4_ax: int) -> str:
    """vehTeamTab assign tail (slice 333):
    FUN_4485d4(node) ax!=0 -> jne skip
    (@0x42f114-1c); ==0 -> FUN_447b5c(node)
    (@0x42f11e-20)."""
    return "skip" if (gate_4485d4_ax & 0xFFFF) != 0 else "call_447b5c"


def teamtab_loop2_42f0b4(start_slot: int,
                         gates_4485d4_ax) -> dict:
    """vehTeamTab word3 clear loop (slice
    333): @0x42f135 ecx=0; loop @0x42f137:
    ebx>0x13b signed jg ret1 end; FUN_4482b4
    (obj, ebx) -> FUN_44858c -> dword[ptr]=0
    clear (@0x42f13f-4f); FUN_4485d4(node)
    ax==0 -> skip (@0x42f153-5b je), !=0 ->
    FUN_447a90(node) apply (@0x42f15d-5f);
    ebx++ loop. Gates aligned with slots
    from start_slot."""
    cleared = []
    applied = []
    slot = start_slot
    gates = list(gates_4485d4_ax)
    i = 0
    while slot <= 0x13B:
        cleared.append(slot)
        ax = gates[i] if i < len(gates) else 0
        i += 1
        if (ax & 0xFFFF) != 0:
            applied.append(slot)
        slot += 1
    return {"cleared": cleared, "applied_447a90": applied,
            "end_slot": slot}


def teammember_case_42f1cc(word0: int):
    """vehTeamMember case (slice 334): ax =
    word[block]-3 (@0x42f1d7-da); edi=1
    (@0x42f1dd); cmp $0xa ja ret0
    (@0x42f1e2-e6 -> xor edi @0x42f348);
    JT @0x42f1a0 (@0x42f1f1): words 3..13 ->
    3 draw 42f2a0, 4 load 42f1f9, 5 clean
    42f225, 6-8 ret0, 9 word9 42f2e8,
    10/11 ret0, 12 gate180 42f24c,
    13 gate1b4 42f276."""
    idx = ((word0 & 0xFFFF) - 3) & 0xFFFF
    if idx > 10:
        return None
    return ("draw_42f2a0", "load_42f1f9", "clean_42f225",
            "ret0", "ret0", "ret0", "word9_42f2e8",
            "ret0", "ret0", "call_417180_gate",
            "call_4171b4_gate")[idx]


def teammember_outcome_42f1cc(word0: int) -> dict:
    """vehTeamMember outcome (slice 334):
    edi=1; ret0 cases xor edi @0x42f348;
    every real case incl. all gate
    failures (je 0x42f34a mov edi) ret1."""
    c = teammember_case_42f1cc(word0)
    return {"case": c, "ret": 0 if (c is None or c == "ret0") else 1}


def teammember_load_42f1cc() -> dict:
    """vehTeamMember word4 load (slice 334):
    edx=0xe eax=1 FUN_44dc6c(1, 0xe) ->
    edx (@0x42f1f9-208); FUN_448584(obj, edx)
    (@0x42f20a-0c); FUN_4498ec(0x3aa2) font
    (@0x42f211-16); ret edi=1."""
    return {"alloc": "44dc6c(1,14)", "font": 0x3AA2}


def teammember_clean_42f1cc(gate_44858c: int) -> str:
    """vehTeamMember word5 clean (slice 334):
    FUN_44858c(obj)==0 -> je ret1
    (@0x42f225-2e je 0x42f34a); else
    FUN_44dc8c(gate) free (@0x42f234),
    FUN_448584(obj, 0) (@0x42f239-3d) ret1."""
    if (gate_44858c & 0xFFFFFFFF) == 0:
        return "ret1_skip"
    return "free_clear_ret1"


def teammember_gatecall_42f1cc(gate_44858c: int,
                               ptr_dword0: int) -> str:
    """vehTeamMember words 12/13 gates
    (slice 334): gate==0 -> ret1
    (@0x42f24c-55 / @0x42f276-7f je
    0x42f34a); dword[gate]==0 -> ret1
    (@0x42f25b-5f / @0x42f285-89); else
    FUN_417180 (w12) / FUN_4171b4 (w13)
    ret1."""
    if (gate_44858c & 0xFFFFFFFF) == 0:
        return "ret1_skip"
    if (ptr_dword0 & 0xFFFFFFFF) == 0:
        return "ret1_skip2"
    return "call_ret1"


def teammember_word3_42f1cc(gate_44858c: int,
                            ptr_dword0: int,
                            pack_word2: int) -> dict:
    """vehTeamMember word3 draw (slice 334):
    esi=FUN_44858c(obj)==0 -> ret1
    (@0x42f2a0-ab je); dword[esi]==0 ->
    ret1 (@0x42f2b1-b4); FUN_448530(obj ->
    esp pack) (@0x42f2ba-c0); addw $2,
    [esp+2] word2+=2 (@0x42f2c5);
    eax=dword[gate] unit, edx=esp, ebx=2:
    FUN_416d08 then FUN_43af40 (@0x42f2cb-d9)
    ret edi=1."""
    if (gate_44858c & 0xFFFFFFFF) == 0:
        return {"branch": "ret1_skip", "word2_plus2": None}
    if (ptr_dword0 & 0xFFFFFFFF) == 0:
        return {"branch": "ret1_skip2", "word2_plus2": None}
    return {"branch": "draw_text_ret1",
            "word2_plus2": (pack_word2 + 2) & 0xFFFF}


def teammember_word9_42f1cc(gate_44858c: int,
                            block10_byte: int,
                            gate_415330_ax: int) -> str:
    """vehTeamMember word9 (slice 334):
    ebx=edx=FUN_44858c(obj)==0 -> ret1
    (@0x42f2e8-f5 je); testb $1,block+0x10
    clear -> je call42a868 (@0x42f2f7-fb je
    0x42f330); set: FUN_415330(unit) ax!=0
    -> jne call42a868 (@0x42ffd-307);
    ==0: FUN_415978/40511c/FUN_405550 draw
    (@0x42f309-21) ret1. Call path:
    FUN_42a868(dword[gate], edx=1)
    (@0x42f330-39)."""
    if (gate_44858c & 0xFFFFFFFF) == 0:
        return "ret1_skip"
    if (block10_byte & 1) == 0:
        return "call_42a868_ret1"
    if (gate_415330_ax & 0xFFFF) != 0:
        return "call_42a868_ret1"
    return "draw_405550_ret1"


def teammemberweap_case_42f370(word0: int):
    """vehTeamMemberWeap case (slice 335):
    ax=word[block]-3 (@0x42f375-78); esi=1
    (@0x42f37b); cmp $6 ja ret0
    (@0x42f380-84 -> xor esi @0x42f456);
    JT @0x42f354 (@0x42f38f): words 3..9 ->
    3 draw 42f3c1, 4 load 42f397, 5 clean
    42f3b2, 6/7/8 ret0, 9 word9 42f403."""
    idx = ((word0 & 0xFFFF) - 3) & 0xFFFF
    if idx > 6:
        return None
    return ("draw_42f3c1", "load_42f397", "clean_42f3b2",
            "ret0", "ret0", "ret0", "word9_42f403")[idx]


def teammemberweap_outcome_42f370(word0: int) -> dict:
    """vehTeamMemberWeap outcome (slice 335):
    esi=1; ret0 cases xor esi @0x42f456;
    real cases and all gate failures
    (je 0x42f458 mov esi) ret1."""
    c = teammemberweap_case_42f370(word0)
    return {"case": c, "ret": 0 if (c is None or c == "ret0") else 1}


def teammemberweap_word45_42f370() -> dict:
    """vehTeamMemberWeap words 4/5 (slice
    335): word4 @0x42f397: FUN_4485d0(obj)
    then FUN_44858c(chained eax) -> edx,
    FUN_448584(obj, edx) ret1. Word5
    @0x42f3b2: FUN_448584(obj, edx=0) ret1
    (no gate, no free call)."""
    return {"word4": "4485d0_44858c_448584",
            "word5": "448584_obj_0"}


def teammemberweap_word3_42f370(gate_44858c: int,
                                ptr_dword0: int,
                                gate_416734: int,
                                gate_41c5f8: int) -> str:
    """vehTeamMemberWeap word3 gates (slice
    335): FUN_44858c(obj)==0 -> ret1
    (@0x42f3c1-ca je 0x42f458); ebx=
    dword[gate]==0 -> ret1 (@0x42f3d0-d4);
    FUN_416734(ebx)==0 -> ret1
    (@0x42f3da-e3); FUN_41c5f8(chained eax
    =416734 result)==0 -> ret1 je
    (@0x42f3e9-f0); else FUN_448614(result,
    ecx=ebx=edx=0) (@0x42f3f2-f8) ret1."""
    if (gate_44858c & 0xFFFFFFFF) == 0:
        return "ret1_skip"
    if (ptr_dword0 & 0xFFFFFFFF) == 0:
        return "ret1_skip2"
    if (gate_416734 & 0xFFFFFFFF) == 0:
        return "ret1_skip3"
    if (gate_41c5f8 & 0xFFFFFFFF) == 0:
        return "ret1_skip4"
    return "draw_448614_ret1"


def teammemberweap_word9_42f370(gate_44858c: int,
                                ptr_dword0: int,
                                gate_416734: int) -> dict:
    """vehTeamMemberWeap word9 (slice 335):
    gate==0 -> ret1 (@0x42f403-0c);
    edx=dword[gate]==0 -> ret1 (@0x42f40e-12);
    ecx=FUN_416734(edx)==0 -> ret1
    (@0x42f414-1f); else sequence: FUN_41f024
    (ecx chained) -> [0x460ca8], FUN_4482b4
    ([0x460c9c], 0x21), FUN_447db8(, 9),
    FUN_42aa6c(ecx) (@0x42f421-4b) — identical
    constant seam to crewweapphoto_word9
    (slice 327). Returns branch + seq dict."""
    if (gate_44858c & 0xFFFFFFFF) == 0:
        return {"branch": "ret1_skip", "seq": None}
    if (ptr_dword0 & 0xFFFFFFFF) == 0:
        return {"branch": "ret1_skip2", "seq": None}
    if (gate_416734 & 0xFFFFFFFF) == 0:
        return {"branch": "ret1_skip3", "seq": None}
    return {"branch": "sequence_ret1",
            "seq": crewweapphoto_word9_42c3cc()}


def teamreact_case_42f47c(word0: int):
    """vehTeamMemberReact case (slice 336):
    ecx=word[block]-3 (@0x42f483-88); esi=1
    (@0x42f48b); cmp $6 ja ret0 (@0x42f490-94
    -> xor esi @0x42f61f); JT @0x42f460
    (@0x42f4a0): words 3..9 -> 3 draw-icon
    42f528, 4 load-table 42f4a8, 5 clean-
    table 42f4f4, 6/7 ret0, 8 cycle 42f5b4,
    9 word9 42f56e (rechecks ax==9)."""
    idx = ((word0 & 0xFFFF) - 3) & 0xFFFF
    if idx > 6:
        return None
    return ("draw_42f528", "load_42f4a8", "clean_42f4f4",
            "ret0", "ret0", "cycle_42f5b4", "word9_42f56e")[idx]


def teamreact_outcome_42f47c(word0: int) -> dict:
    """vehTeamMemberReact outcome (slice
    336): esi=1; ret0 cases xor esi
    @0x42f61f; real cases and all gate
    failures (je 0x42f621 mov esi) ret1."""
    c = teamreact_case_42f47c(word0)
    return {"case": c, "ret": 0 if (c is None or c == "ret0") else 1}


def teamreact_load_42f47c(slots8, table_words8) -> list:
    """vehTeamMemberReact word4 load-table
    (slice 336): FUN_4485d0/FUN_44858c
    chained + FUN_448584(obj, result, 0)
    (@0x42f4a8-ba seam); loop ebx=0,2..14
    ecx=0,4..28 (@0x42f4bf-e9): dword
    [0x466418+ecx]==0 -> edx=0,
    dx=word[0x46131c+ebx] zeroext,
    FUN_440db8(dx) stored [0x466418+ecx]
    (@0x42f4c1-dd); ebx+=2 ecx+=4 each iter
    until ebx==0x10. Returns loaded
    (slot_addr, table_word) list."""
    loaded = []
    for i in range(8):
        if (slots8[i] & 0xFFFFFFFF) == 0:
            loaded.append((0x466418 + 4 * i,
                           table_words8[i] & 0xFFFF))
    return loaded


def teamreact_clean_42f47c(slots8) -> dict:
    """vehTeamMemberReact word5 clean-table
    (slice 336): loop edx=0..0x1c step4
    (@0x42f4f4-515): edi=[0x466418+edx];
    edi==0 -> je skip (@0x42f4fe-500);
    FUN_4411c4(edi) + [slot]:=0
    (@0x42f502-09); FUN_448584(obj, 0)
    (@0x42f517-1b); ret1. Conditional."""
    released = [0x466418 + 4 * i for i in range(8)
                if (slots8[i] & 0xFFFFFFFF) != 0]
    return {"released_4411c4": list(released),
            "zeroed": list(released)}


def teamreact_word3_42f47c(gate_44858c: int,
                           ptr_dword0: int,
                           unit_ee_dword: int,
                           gate_word_c: int) -> dict:
    """vehTeamMemberReact word3 draw-icon
    (slice 336): gate==0 -> ret1
    (@0x42f528-31 je 0x42f621);
    edx=dword[gate]==0 -> ret1
    (@0x42f537-3b); edx=dword[unit+0xee];
    ax=word[gate+0xc]&ffff; edx+=edx;
    eax=(ax + 2*ee) &ffffffff (@0x42f541-52);
    eax=dword[0x466418+eax*4] table slot
    (@0x42f558, NO bounds check);
    FUN_448614(eax, edx=0, ecx=ebx=0)
    (@0x42f55f-61) ret1."""
    if (gate_44858c & 0xFFFFFFFF) == 0:
        return {"branch": "ret1_skip", "index": None,
                "slot_addr": None}
    if (ptr_dword0 & 0xFFFFFFFF) == 0:
        return {"branch": "ret1_skip2", "index": None,
                "slot_addr": None}
    index = ((gate_word_c & 0xFFFF)
             + 2 * (unit_ee_dword & 0xFFFFFFFF)) & 0xFFFFFFFF
    return {"branch": "draw_448614_ret1", "index": index,
            "slot_addr": (0x466418 + 4 * index) & 0xFFFFFFFF}


def teamreact_word9_42f47c(block10_byte: int,
                           gate_44858c: int,
                           ptr_dword0: int) -> dict:
    """vehTeamMemberReact word9 (slice 336):
    @0x42f56e ax==9 recheck jne ret1;
    testb $1,block+0x10 clear -> je ret1
    (@0x42f578-7c); FUN_44858c(obj)==0 ->
    ret1 (@0x42f582-8b); dword[gate]==0 ->
    ret1 (@0x42f591-94); word[gate+0xc]=si
    (=1) (@0x42f59a); FUN_447e64(obj);
    FUN_447a7c(obj) (@0x42f59e-a7); ret1."""
    if (block10_byte & 1) == 0:
        return {"branch": "ret1_nobit", "store_word_c": None}
    if (gate_44858c & 0xFFFFFFFF) == 0:
        return {"branch": "ret1_skip", "store_word_c": None}
    if (ptr_dword0 & 0xFFFFFFFF) == 0:
        return {"branch": "ret1_skip2", "store_word_c": None}
    return {"branch": "store_refresh_ret1", "store_word_c": 1}


def teamreact_word8_42f47c(gate_44858c: int,
                           ptr_dword0: int,
                           gate_word_c: int,
                           unit_ee_dword: int) -> dict:
    """vehTeamMemberReact word8 cycle (slice
    336): gate==0 -> ret1 (@0x42f5b4-c1);
    dword[gate]==0 -> ret1 (@0x42f5c3-c6);
    cmpw $0,word[gate+0xc]==0 -> ret1
    (@0x42f5c8-cd); FUN_447a84(obj)
    (@0x42f5cf-d1); ebp=dword[unit+0xee]+1
    inc+store (@0x42f5d6-df); signed
    ebp<4 keep else dword[unit+0xee]:=0
    (@0x42f5e5-f3 jl); word[gate+0xc]:=0
    (@0x42f5f8); FUN_447e64(obj); reload
    ebp=dword[unit+0xee]; ==3 -> FUN_414bc4
    (unit, edx=3) (@0x42f603-12); ret1."""
    if (gate_44858c & 0xFFFFFFFF) == 0:
        return {"branch": "ret1_skip"}
    if (ptr_dword0 & 0xFFFFFFFF) == 0:
        return {"branch": "ret1_skip2"}
    if (gate_word_c & 0xFFFF) == 0:
        return {"branch": "ret1_skip3"}
    inc = ((unit_ee_dword & 0xFFFFFFFF) + 1) & 0xFFFFFFFF
    stored = inc if _s32(inc) < 4 else 0
    return {"branch": "cycle_ret1", "inc_ee": inc,
            "stored_ee": stored, "clear_word_c": True,
            "call_414bc4": stored == 3}


def cmdbut_case_42b69c(word0: int):
    """vehCmdBut case (slice 337): ax =
    word[block]-3 (@0x42b6cc-cf); cmp $0xc ja
    ret0-local (@0x42b6d2-d6 -> xor ecx
    @0x42b9cd); JT @0x42b668 (@0x42b6e1):
    words 3..15 -> 3 draw 42b92f, 4 load
    42b6e9, 5 clean 42b720, 6/7 ret0,
    8 word8 42b7d0, 9 word9 42b73d,
    10/11 ret0, 12 word12 42b771,
    13 word13 42b7ab, 14 ret0, 15 word15
    42b84d."""
    idx = ((word0 & 0xFFFF) - 3) & 0xFFFF
    if idx > 12:
        return None
    return ("draw_42b92f", "load_42b6e9", "clean_42b720",
            "ret0", "ret0", "word8_42b7d0", "word9_42b73d",
            "ret0", "ret0", "word12_42b771", "word13_42b7ab",
            "ret0", "word15_42b84d")[idx]


def cmdbut_outcome_42b69c(word0: int,
                          gate_pre_44858c: int,
                          word_45e14c: int = 0,
                          tree_4485d4_ax: int = 0,
                          gate2_44858c: int = 1,
                          tick_452448: int = 0,
                          gate8_dword: int = 0) -> dict:
    """vehCmdBut outcome (slice 337):
    pre-dispatch: word!=4 -> FUN_44858c(obj)
    (@0x42b6b4-ba, esi saved); ==0 -> xor
    eax ret0 DIRECT (@0x42b6c1-c7 jmp
    epilogue); word==4 je skips gate
    (@0x42b6b4-b8). Dispatch ret0-local
    xor ecx @0x42b9cd. Word15: word
    [0x45e14c]!=0 -> ret0 direct
    (@0x42b84d-55 jne 0x42b870); FUN_4485d4
    (FUN_4482b4([46638c],0x1b8)) ax!=0 ->
    ret0 direct (@0x42b857-6e je proceed);
    FUN_44858c==0 -> ret0-LOCAL (@0x42b87b-88
    je 0x42b91c xor edi); FUN_452448(sar16
    (block+8)) != dword[gate+8] -> ret0-local
    (@0x42b88e-9c jne). Else ret local=1."""
    w = word0 & 0xFFFF
    c = cmdbut_case_42b69c(word0)
    if w != 4 and (gate_pre_44858c & 0xFFFFFFFF) == 0:
        return {"case": "pregate_ret0", "ret": 0}
    if c is None or c == "ret0":
        return {"case": c, "ret": 0}
    if c == "word15_42b84d":
        if (word_45e14c & 0xFFFF) != 0:
            return {"case": "word15_ret0_direct", "ret": 0}
        if (tree_4485d4_ax & 0xFFFF) != 0:
            return {"case": "word15_ret0_direct", "ret": 0}
        if (gate2_44858c & 0xFFFFFFFF) == 0:
            return {"case": "word15_ret0_local", "ret": 0}
        if (tick_452448 & 0xFFFFFFFF) != (gate8_dword & 0xFFFFFFFF):
            return {"case": "word15_ret0_local", "ret": 0}
    return {"case": c, "ret": 1}


def cmdbut_load_42b69c(alloc_44dc6c: int) -> dict:
    """vehCmdBut word4 load (slice 337):
    FUN_4498ec(0x3aa3, edx=0x10) font
    (@0x42b6e9-f3); eax=1 FUN_44dc6c(1,
    edx=0x10 preserved) (@0x42b6f8-fd);
    ==0 -> je ret-local (@0x42b704-06);
    FUN_448584(obj, alloc) (@0x42b70c-0e)
    ret local=1."""
    if (alloc_44dc6c & 0xFFFFFFFF) == 0:
        return {"branch": "ret1_noalloc", "font": 0x3AA3}
    return {"branch": "store_ret1", "font": 0x3AA3,
            "alloc_arg2": 0x10}


def cmdbut_word3_42b69c(gate_44858c: int,
                        state_word_c: int,
                        value_44857c: int,
                        snap_dword4: int) -> dict:
    """vehCmdBut word3 draw (slice 337):
    ebp=FUN_44858c(obj)==0 -> je ret1
    (@0x42b92f-3a); word[state+0xc]!=0 ->
    esi=[0x46632c] else [0x466330]
    (@0x42b940-4f); FUN_448614(esi,0,0,0);
    eax=FUN_44857c(obj); edx=eax-4;
    FUN_44add0 pack (dx=(eax-4)&ffff,
    bx=0) out esp+8 (@0x42b962-77);
    snapshot FUN_443174(esi -> esp);
    eax=[esp+4]-4; word[esp+4]=4 (cx);
    word[esp]=ax (@0x42b977-97);
    FUN_448614 again; ebx=FUN_448440(obj);
    edx=word[state+c]+4; eax=3;
    FUN_44986c(3, edx, ebx) (@0x42b9a4-bb)."""
    if (gate_44858c & 0xFFFFFFFF) == 0:
        return {"branch": "ret1_skip"}
    sprite = (0x46632C if (state_word_c & 0xFFFF) != 0
              else 0x466330)
    return {"branch": "draw_ret1", "sprite": sprite,
            "pack": ((value_44857c - 4) & 0xFFFF, 0),
            "snap_word0": (snap_dword4 - 4) & 0xFFFF,
            "snap_word4": 4,
            "call_44986c": (3, (state_word_c & 0xFFFF) + 4)}


def cmdbut_word9_42b69c(block10_byte: int) -> dict:
    """vehCmdBut word9 (slice 337):
    testb $1,block+0x10 clear -> je ret1
    (@0x42b73d-41 je 0x42b9d3); set:
    FUN_422988(eax=0xb) (@0x42b747-4c);
    word[state+0xe]=1 (@0x42b751);
    word[state+0xc]=1 (@0x42b759);
    FUN_447e64(obj) ret1."""
    if (block10_byte & 1) == 0:
        return {"branch": "ret1_nobit"}
    return {"branch": "sound_store_ret1", "sound": 11,
            "word_e": 1, "word_c": 1}


def cmdbut_word12_42b69c(block10_byte: int,
                         state_word_e: int,
                         state_word_c: int) -> str:
    """vehCmdBut word12 (slice 337):
    testb $1,block+0x10 clear -> ret1
    (@0x42b771-75 je); word[state+0xe]==0
    -> ret1 (@0x42b77b-80 je); word
    [state+0xc]!=0 -> jne ret1
    (@0x42b786-8b); else word[state+c]=1,
    FUN_447e64(obj) ret1 (@0x42b791-99)."""
    if (block10_byte & 1) == 0:
        return "ret1_nobit"
    if (state_word_e & 0xFFFF) == 0:
        return "ret1_noe"
    if (state_word_c & 0xFFFF) != 0:
        return "ret1_hasc"
    return "set_c_refresh_ret1"


def cmdbut_word13_42b69c(state_word_c: int) -> str:
    """vehCmdBut word13 (slice 337):
    cmpw $0,word[state+0xc]==0 -> je ret1
    (@0x42b7ab-b0); else word[state+c]:=0,
    FUN_447e64(obj) ret1 (@0x42b7b6-be)."""
    return ("ret1_noc" if (state_word_c & 0xFFFF) == 0
            else "clear_c_refresh_ret1")


def cmdbut_word8_42b69c(block12_byte: int,
                        block10_byte: int,
                        state_word_e: int,
                        state_word_c: int,
                        state_dword4: int) -> dict:
    """vehCmdBut word8 (slice 337):
    word[state+c]!=0 -> word[state+c]:=0 +
    FUN_447e64 first (@0x42b7d0-df);
    testb $1,block+0x12 clear -> je tail
    (@0x42b7e4-e8); word[state+e]==0 ->
    je tail (@0x42b7ea-ef); testb $0xc,
    block+0x10: any set -> [0x4662a8]:=1
    else 4 (@0x42b7f1-03); dword[state+4]
    !=0 -> FUN_443c5c(0, state4, dword
    [state]) single (@0x42b808-1a), ==0 ->
    walk [4661e0] list FUN_443c5c per node
    (@0x42b81c-38); tail always
    word[state+e]:=0 (@0x42b83a)."""
    clear_c_first = (state_word_c & 0xFFFF) != 0
    if (block12_byte & 1) == 0 or (state_word_e & 0xFFFF) == 0:
        return {"clear_c_first": clear_c_first,
                "store_4662a8": None, "apply": "none",
                "clear_e": True}
    store = 1 if (block10_byte & 0xC) != 0 else 4
    apply = "single" if (state_dword4 & 0xFFFFFFFF) != 0 else "list"
    return {"clear_c_first": clear_c_first,
            "store_4662a8": store, "apply": apply,
            "clear_e": True}


def cmdbut_word15_42b69c(gate_44858c: int,
                         tick_452448: int,
                         gate8_dword: int,
                         state_dword4: int) -> dict:
    """vehCmdBut word15 body (slice 337,
    after outcome gates pass): gate==0 or
    FUN_452448(sar16(block+8)) != dword
    [gate+8] -> ret0-local (see outcome).
    Else: FUN_422988(0xb, ecx=4)
    (@0x42b8a2-ac); [0x4662a8]=ecx (=4
    preserved seam) (@0x42b8b1);
    ebp=dword[gate+4]; word[gate+c]=1
    (@0x42b8ba); ebp!=0 -> FUN_443c5c(0,
    ebp, dword[gate]) (@0x42b8b7-ca),
    ==0 -> walk [4661e0] list per node
    (@0x42b8d1-eb); FUN_447e64(obj,
    edx=0x42b3dc) (@0x42b8ed-f4);
    ebx=FUN_4482e4(obj,0) ax; FUN_443c5c
    (eax=0x64, ebx=ax, edx=gate dword0)
    (@0x42b8f9-0a); ret local=1."""
    if (gate_44858c & 0xFFFFFFFF) == 0:
        return {"branch": "ret0_local"}
    if (tick_452448 & 0xFFFFFFFF) != (gate8_dword & 0xFFFFFFFF):
        return {"branch": "ret0_local"}
    apply = ("single" if (state_dword4 & 0xFFFFFFFF) != 0
             else "list")
    return {"branch": "apply_ret1", "store_4662a8": 4,
            "set_word_c": 1, "apply": apply,
            "tail": "447e64_4482e4_443c5c64"}


def commmsgs_case_42eb6c(word0: int):
    """vehCommMsgs case (slice 338): ax =
    word[block] (@0x42eb74); esi=1
    (@0x42eb77); cmp $4 jb/jbe (@0x42eb7c-82),
    cmp $5 je (@0x42eb84-88), cmp $3 je
    (@0x42eb8f-93). Returns 3/4/5 or None
    (-> xor esi ret0 @0x42ec3d)."""
    w = word0 & 0xFFFF
    return w if w in (3, 4, 5) else None


def commmsgs_outcome_42eb6c(word0: int) -> dict:
    """vehCommMsgs outcome (slice 338):
    esi=1; cases 3/4/5 ret esi=1 (draw has
    no gates: FUN_448520 + FUN_42ec70);
    else xor esi ret0."""
    c = commmsgs_case_42eb6c(word0)
    return {"case": c, "ret": 0 if c is None else 1}


def commmsgs_load_42eb6c(value_448574: int,
                         metric_ax1: int,
                         metric_ax2: int) -> dict:
    """vehCommMsgs word4 load (slice 338):
    FUN_4498ec(0x3aa6, edx=0x42eac0)
    (@0x42eb9e-a8); [0x466414]=FUN_443c6c
    (0x3e8) (@0x42ebaf-b9); ebx=s16(FUN_
    4499d0(0x41) ax) (@0x42ebbe-c8);
    eax=FUN_448574(obj); sar31/idiv ebx ->
    [0x466338]=trunc(val/ebx) (@0x42ebcb-d9);
    edx=s16(FUN_4499d0(0x41) ax) again;
    [0x466344]=[466338]*edx imul
    (@0x42ebde-f3); ret1. Metric 0 faults."""
    q = _trunc_div(_s32(value_448574 & 0xFFFFFFFF),
                   _s16(metric_ax1 & 0xFFFF))
    return {"store_466414": "443c6c(1000)",
            "store_466338": q,
            "store_466344": q * _s16(metric_ax2 & 0xFFFF),
            "font": 0x3AA6}


def commmsgs_clean_42eb6c(gate_466414: int) -> dict:
    """vehCommMsgs word5 clean (slice 338):
    edx=[0x466414]!=0 -> FUN_443d84(edx) +
    [466414]:=0 (@0x42ebfa-0d test/je);
    FUN_44e670(0x460cb0) list clear
    (@0x42ec13-18); ret1."""
    released = ([0x466414]
                if (gate_466414 & 0xFFFFFFFF) != 0 else [])
    return {"released_443d84": list(released),
            "zeroed": list(released),
            "call_44e670": 0x460CB0}


def commmsgs_scroll_42ec70(count: int,
                           scroll_466348: int) -> dict:
    """vehCommMsgs draw callee scroll clamp
    (slice 338, FUN_42ec70): eax=FUN_44e708
    (head 0x460cb0) count; edx=[0x466348];
    cmp edx,eax jg keep (count>scroll
    signed @0x42ec8c-96); test eax jle keep
    (count<=0 signed @0x42ec98-9a); else
    [466348]=eax-1 (@0x42ec9c-9d)."""
    c = _s32(count & 0xFFFFFFFF)
    s = _s32(scroll_466348 & 0xFFFFFFFF)
    if c > s:
        return {"branch": "keep", "stored": scroll_466348}
    if c <= 0:
        return {"branch": "keep", "stored": scroll_466348}
    return {"branch": "set_count_minus1", "stored": c - 1}


def commmsgs_drawloop_42ec70(line_height: int,
                             limit_466344: int,
                             nodes_available: int) -> dict:
    """vehCommMsgs draw callee loop (slice
    338, FUN_42ec70): edi=s16(FUN_4499d0
    (0x41)) line height (@0x42ec75-7f);
    esi=FUN_44e7e4(head, [466348]) first
    node (@0x42eca2-b2); ==0 -> ret
    (@0x42ecb4-b8); ecx=y=0; loop check
    cmp [0x466344],ecx jl body (y<limit
    signed @0x42ecce-d4): FUN_44986c(0, y,
    dword[node]) draw (@0x42ecba-c0);
    esi=dword[node+4] next; ecx+=edi;
    esi==0 -> ret (@0x42ecc5-cc). Returns
    drawn count + end y (height>0 domain)."""
    drawn = 0
    y = 0
    avail = nodes_available
    lim = _s32(limit_466344 & 0xFFFFFFFF)
    while avail > 0 and y < lim:
        drawn += 1
        avail -= 1
        y += line_height
    return {"drawn": drawn, "end_y": y}


def filelist_case_4308c4(word0: int):
    """vehFileList case (slice 339): ax =
    word[block]-3 (@0x4308ce-d6); cmp $6 ja
    ret0-local (@0x4308dd-e1 -> xor ecx
    @0x430aa2); JT @0x4308a8 (@0x4308ec):
    words 3..9 -> 3 draw 43094e, 4 load
    4308f4, 5 noop ret1 430aa8, 6/7/8 ret0,
    9 click 43096b."""
    idx = ((word0 & 0xFFFF) - 3) & 0xFFFF
    if idx > 6:
        return None
    return ("draw_43094e", "load_4308f4", "ret1_noop",
            "ret0", "ret0", "ret0", "click_43096b")[idx]


def filelist_outcome_4308c4(word0: int) -> dict:
    """vehFileList outcome (slice 339):
    local [esp+0x6c]=1 (@0x4308d1-d9);
    ret0 cases local:=0 @0x430aa2; word5
    jumps straight to ret-local epilogue
    (ret1); draw/load/click-all-gates ret1."""
    c = filelist_case_4308c4(word0)
    return {"case": c, "ret": 0 if (c is None or c == "ret0") else 1}


def filelist_load_4308c4(value_448574: int,
                          metric_ax1: int,
                          metric_ax2: int) -> dict:
    """vehFileList word4 load (slice 339):
    FUN_4498ec(0x3aa6) font (@0x4308f4-f9);
    [0x46646c] = cwtl(FUN_4499d0(0x41) ax)
    (@0x4308fe-909); eax=FUN_448574(obj)
    sar31/idiv [46646c] -> [0x466328]
    (@0x43090e-22); edx=s16(FUN_4499d0
    (0x41)); [0x466324]=[466328]*edx imul
    (@0x430927-3c); ret1. Metric 0 faults."""
    met = _s16(metric_ax1 & 0xFFFF)
    q = _trunc_div(_s32(value_448574 & 0xFFFFFFFF), met)
    return {"font": 0x3AA6, "store_46646c": met,
            "store_466328": q,
            "store_466324": q * _s16(metric_ax2 & 0xFFFF)}


def filelist_click_4308c4(block10_byte: int,
                          gate_4485d4_ax: int,
                          sarhi_block2: int,
                          metric_46646c: int,
                          scroll_466340: int,
                          count_44e708: int) -> dict:
    """vehFileList word9 click (slice 339):
    testb $1,block+0x10 clear -> je ret1
    (@0x43096b-6f); eax=[0x466380]
    FUN_4485d4 ax==0 -> je ret1
    (@0x430975-82); edx=sarhi(block
    dword+2); q=trunc(edx/[46646c]) sar31/
    idiv (@0x430988-99); edx=[466340]+eax
    sel (@0x43099b-a1); eax=FUN_44e708
    ([466334]) count; sel>=count signed jge
    -> ret1 (@0x4309a3-af); node=FUN_44e7e4
    (head, sel) (@0x4309b5-ba, node==0 ret1
    seam here); then field finds/copies
    (tail dict). Returns branch/q/sel."""
    if (block10_byte & 1) == 0:
        return {"branch": "ret1_nobit", "q": None, "sel": None}
    if (gate_4485d4_ax & 0xFFFF) == 0:
        return {"branch": "ret1_nogate", "q": None, "sel": None}
    q = _trunc_div(sarhi_block2,
                   _s32(metric_46646c & 0xFFFFFFFF))
    sel = ((scroll_466340 & 0xFFFFFFFF)
           + (q & 0xFFFFFFFF)) & 0xFFFFFFFF
    if _s32(sel) >= _s32(count_44e708 & 0xFFFFFFFF):
        return {"branch": "ret1_range", "q": q, "sel": sel}
    return {"branch": "select_ret1", "q": q, "sel": sel,
            "text_offset": 0xD, "copy_dest": 0x4663A2,
            "find_191_head": 0x466380, "find_1a1_head": 0x466360,
            "find_195_head_pair": (0x466380, 0x466360),
            "fmt_7e7": True, "fmt_7e8": True}


def filelist_draw_430838(count: int, scroll: int,
                         limit: int, height: int,
                         available: int) -> dict:
    """vehFileList word3 draw callee
    FUN_430838 (slice 339): edi=s16(FUN_
    4499d0(0x41)) height (@0x43083d-47);
    count=FUN_44e708([466334]); scroll
    clamp on [466340] IDENTICAL signed
    logic to commmsgs_scroll_42ec70
    (@0x43084a-65 cmp jg / test jle / dec
    store); node=FUN_44e7e4(head, scroll)
    (@0x43086a-75); loop y<[466324] signed
    jl (@0x430899-9f) drawing FUN_44986c
    (0, y, dword[node]+0xd) (@0x430882-8b)
    stepping ecx+=edi — identical loop to
    commmsgs_drawloop_42ec70. Delegates."""
    return {"scroll": commmsgs_scroll_42ec70(count, scroll),
            "loop": commmsgs_drawloop_42ec70(height, limit,
                                              available),
            "text_offset": 0xD}


def filestab_case_4305b0(word0: int):
    """vehFilesTab case (slice 340): eax =
    block (@0x4305b1-b3); ax=word[block];
    edx=1 (@0x4305b6); cmp $7,%ax jne ret0
    (@0x4305bb-bf -> xor edx ret0
    @0x4305d5-d9). Returns 7 or None."""
    return 7 if (word0 & 0xFFFF) == 7 else None


def filestab_outcome_4305b0(word0: int) -> dict:
    """vehFilesTab outcome (slice 340):
    word7: eax=ebx=0, FUN_42728c(0) toggle
    (@0x4305c1-c5), word[0x45e0f8]=bx (=0,
    ebx callee-saved) (@0x4305ca), ret
    eax=edx=1 (@0x4305d1). Else ret0."""
    c = filestab_case_4305b0(word0)
    return {"case": c, "ret": 0 if c is None else 1}


def filestab_word7_4305b0() -> dict:
    """vehFilesTab word7 body (slice 340):
    xor eax, xor ebx, FUN_42728c (toggle,
    slice 278) (@0x4305c1-c5);
    mov %bx,[0x45e0f8] word store 0
    (@0x4305ca); eax=edx=1 ret."""
    return {"toggle_fn": "42728c", "toggle_arg": 0,
            "store_word_45e0f8": 0, "ret": 1}


def filestab_init_4305dc() -> dict:
    """vehFilesTab neighbor init FUN_4305dc
    (slice 340, following handler): stack
    0x84; [0x46629c]=FUN_402e50() (@0x4305e2-e7);
    FUN_42728c(eax=1, edx=1) (@0x4305ec-f6);
    dx=FUN_426cdc() -> word[0x45e0f8]
    (@0x4305fb-600); [0x466334]=FUN_43eb98()
    (@0x430607-11); edx=0x81, FUN_430500
    (esp buf) (@0x43060c-18); push result +
    0x45c698 str, find FUN_4482b4([466360],
    0x1a1) + FUN_4482e8 (@0x43061d-33);
    push 0x45c698, find ([466360], 0x195) +
    FUN_4482e8 (@0x430636-50); FUN_42d594
    (@0x430653); FUN_447b5c([466360])
    (@0x430658-5d) ret."""
    return {"tick_store": 0x46629C, "toggle": "42728c(1,1)",
            "word_45e0f8_from": "426cdc_dx",
            "head_store": 0x466334, "buf_call_arg": 0x81,
            "find_1a1_head": 0x466360, "str_push": 0x45C698,
            "find_195_head": 0x466360, "call_42d594": True,
            "apply_447b5c_head": 0x466360}


def filestab_helper_43066c() -> dict:
    """vehFilesTab helper FUN_43066c (slice
    340): FUN_426cdc(); [0x466334]=FUN_
    43eb98() (@0x43066d-81); pushes 0x45c698,
    find FUN_4482b4([0x466380], 0x191) +
    FUN_4482e8 (@0x430677-96); push 0x45c698,
    find ([466380], 0x195) + FUN_4482e8
    (@0x430699-b3); byte [0x4663a2]:=0
    (@0x4306b3-b8 ah=0 store) ret."""
    return {"head_store": 0x466334,
            "find_191_head": 0x466380, "find_195_head": 0x466380,
            "str_push": 0x45C698, "byte_4663a2_clear": True}


def filestab_helper_4306c0() -> dict:
    """vehFilesTab helper FUN_4306c0 (slice
    340): FUN_42728c(eax=1) (@0x4306c0-c5);
    FUN_43066c() (@0x4306ca); FUN_42d594()
    (@0x4306cf); tail jmp FUN_447b5c with
    eax=[0x466380] (@0x4306d4-d9)."""
    return {"toggle_arg": 1, "call_43066c": True,
            "call_42d594": True, "tail_447b5c_head": 0x466380}


def filestab_apply_tails_4306e0() -> dict:
    """vehFilesTab apply tails (slice 340):
    FUN_4306e0 @0x4306e0: FUN_42d594() then
    tail FUN_447b5c(eax=[0x46635c]);
    FUN_4306f0 @0x4306f0: FUN_42d594() then
    tail FUN_447b5c(eax=[0x46636c])."""
    return {"4306e0": {"call_42d594": True,
                       "tail_447b5c_head": 0x46635C},
            "4306f0": {"call_42d594": True,
                       "tail_447b5c_head": 0x46636C}}


def menu_case_42a760(word0: int):
    """vehMenu case (slice 341): ax =
    word[block] (@0x42a761); ebx=1
    (@0x42a764); cmp $6,%ax jne ret0
    (@0x42a769-6d -> xor ebx ret @0x42a796).
    Returns 6 or None."""
    return 6 if (word0 & 0xFFFF) == 6 else None


def menu_outcome_42a760(word0: int) -> dict:
    """vehMenu outcome (slice 341): word6
    ret eax=ebx=1 (@0x42a792); else xor
    ebx ret0 (@0x42a796-98)."""
    c = menu_case_42a760(word0)
    return {"case": c, "ret": 0 if c is None else 1}


def menu_word6_42a760(value_422f18: int) -> dict:
    """vehMenu word6 (slice 341): eax =
    FUN_422f18() pushed (@0x42a76f-74);
    push 0x45c6a8 string (@0x42a775);
    edx=0x17f, eax=[0x46636c], FUN_4482b4
    treefind pushed (@0x42a77a-89);
    FUN_4482e8 apply (@0x42a78a); esp+=0xc
    (@0x42a78f); ret ebx=1."""
    return {"value_422f18": value_422f18 & 0xFFFFFFFF,
            "str_push": 0x45C6A8, "find_head": 0x46636C,
            "find_id": 0x17F, "apply": "4482e8"}


def menu_helper_42a79c(dx_word: int,
                       value_41f024: int) -> dict:
    """vehMenu neighbor helper FUN_42a79c
    (slice 341): ecx=eax arg; eax=FUN_41f024
    (ecx) -> [0x460ca8] (@0x42a79c-a5);
    test %dx,%dx (input dx word): ==0 -> je
    skip apply (@0x42a7aa-ad); !=0: edx=0x21,
    eax=[0x460c9c], ebx=1, FUN_4482b4;
    edx=9, FUN_447db8 (@0x42a7af-c8);
    FUN_42aa6c(ecx) unconditional
    (@0x42a7cd-cf) ret. Same find/apply args
    as crewweapphoto word9 (slice 327)."""
    apply_block = (dx_word & 0xFFFF) != 0
    return {"store_460ca8": value_41f024 & 0xFFFFFFFF,
            "branch": ("apply_ret1" if apply_block
                       else "refresh_only"),
            "find_arg": 0x21 if apply_block else None,
            "apply_arg": 9 if apply_block else None,
            "refresh_42aa6c": True}


def vehmain_gate_42a74c(word0: int) -> int:
    """vehMain handler (slice 342): pattern A
    @0x42a74c: mov (%edx),%dx word; eax=1;
    cmp $3,%dx je ret (@0x42a75c); xor eax
    ret0. Delegates to veh_gate3_result
    (slice 271)."""
    return veh_gate3_result(word0)


def vehcrewtab_gate_42c0a0(word0: int) -> int:
    """vehCrewTab handler (slice 342):
    pattern B @0x42c0a0: mov (%edx),%dx;
    eax=1; cmp $3 je +4 over mov %eax,%eax
    (@0x42c0ac-b2); xor eax ret0. Semantics
    identical to pattern A; delegates to
    veh_gate3_result (slice 271)."""
    return veh_gate3_result(word0)


def vehstub0_ret(*_args) -> int:
    """Shared stub0 handler (slice 342):
    @0x42c0b0 (vehMenuTab + vehHeads) and
    @0x43a928 (vehScenarios): xor %eax,%eax;
    ret — always 0, ignores obj/block args.
    Census stub0 x3 (slice 271)."""
    return 0


def textedit_case_43bb8c(word0: int):
    """vehStdTextEdit case (slice 343): ax =
    word[block]-3 (@0x43bbb5-b8); cmp $0xe ja
    ret0-local (@0x43bbbb-bf -> xor edi
    @0x43bdb7); JT @0x43bb50 (@0x43bbca):
    words 3..17 -> 3 draw 43bcbd, 4 init
    43bbd2, 5 clean 43bc88, 6 w6 43bd85,
    7 w7 43bd9e, 8 ret0, 9 w9 43bd53,
    10-14 ret0, 15 w15 43bce1, 16 ret0,
    17 w17 43bd6c."""
    idx = ((word0 & 0xFFFF) - 3) & 0xFFFF
    if idx > 14:
        return None
    return ("draw_43bcbd", "init_43bbd2", "clean_43bc88",
            "word6_43bd85", "word7_43bd9e", "ret0",
            "word9_43bd53", "ret0", "ret0", "ret0",
            "ret0", "ret0", "word15_43bce1", "ret0",
            "word17_43bd6c")[idx]


def textedit_outcome_43bb8c(word0: int,
                            gate_pre_44858c: int,
                            alloc_44dc6c: int = 1,
                            state_word18: int = 1) -> dict:
    """vehStdTextEdit outcome (slice 343):
    pre-gate: word!=4 -> FUN_44858c(obj)
    (@0x43bba3-ac) ecx=state; ==0 -> xor
    eax ret0 DIRECT (@0x43bbae-b0 jmp
    epilogue); word==4 je bypass
    (@0x43bb9d-a1). Init alloc==0 -> ret0
    direct (@0x43bbd2-e9 xor eax pops).
    Dispatch/word15-word18==0 -> ret0-local
    (xor edi @0x43bdb7). Else ret edi=1
    (incl. all other gate failures je
    0x43bdb9 mov edi)."""
    w = word0 & 0xFFFF
    c = textedit_case_43bb8c(word0)
    if w != 4 and (gate_pre_44858c & 0xFFFFFFFF) == 0:
        return {"case": "pregate_ret0", "ret": 0}
    if c is None or c == "ret0":
        return {"case": c, "ret": 0}
    if c == "init_43bbd2" and (alloc_44dc6c & 0xFFFFFFFF) == 0:
        return {"case": "init_ret0_direct", "ret": 0}
    if c == "word15_43bce1" and (state_word18 & 0xFFFF) == 0:
        return {"case": "word15_ret0", "ret": 0}
    return {"case": c, "ret": 1}


def textedit_init_43bbd2(alloc_44dc6c: int,
                         obj_word3c: int,
                         obj_dword44: int,
                         value_448440: int,
                         metric_cwtl: int,
                         existing_461894: int) -> dict:
    """vehStdTextEdit word4 init (slice 343):
    edx=0x1a eax=1 FUN_44dc6c(1, 0x1a) alloc
    26 (@0x43bbd2-dc); ==0 -> xor eax ret0
    direct (@0x43bbe9-f0); FUN_448584(obj,
    alloc) (@0x43bbf1-f5);
    dword[alloc]=dword[obj+0x3c] (@0x43bbfa-fd);
    FUN_4498ec(dword[obj+0x40]) font
    (@0x43bbff-402); f8 = obj44!=0 ? obj44 :
    0xff (@0x43bc07-17 mov 0x8(%ecx));
    FUN_448444(obj, edx=f8+1) @0x43bc1a-1f;
    f4=FUN_448440(obj) (@0x43bc24-2b);
    f_c:=0 (@0x43bc33); f_10=cwtl(FUN_4499d0
    (0x41)) (@0x43bc2e-46); word[alloc+0x18]
    :=1 (@0x43bc40); f_14=obj (@0x43bc4e);
    [461894]!=0 -> je-ret1 skip load
    (@0x43bc49-53 jne 0x43bdb9); else
    [461894]=FUN_449da4(ebx=0x32, edx=0xa,
    ecx=0x10, pushes [46189c],[46189f])
    (@0x43bc59-7b)."""
    if (alloc_44dc6c & 0xFFFFFFFF) == 0:
        return {"branch": "ret0_direct"}
    f8 = (obj_dword44 & 0xFFFFFFFF) if (obj_dword44 & 0xFFFFFFFF) != 0 else 0xFF
    return {"branch": "init_ret1",
            "f0_obj3c": obj_word3c & 0xFFFFFFFF, "f8": f8,
            "f8_plus1_arg": (f8 + 1) & 0xFFFFFFFF,
            "f4_448440": value_448440 & 0xFFFFFFFF,
            "f_c": 0, "f_18_word": 1,
            "f_10_metric": metric_cwtl & 0xFFFFFFFF,
            "f_14_obj": True,
            "global_load": ("skip" if (existing_461894 & 0xFFFFFFFF) != 0
                            else "449da4_load")}


def textedit_clean_43bc88(gate_461894: int) -> dict:
    """vehStdTextEdit word5 clean (slice 343):
    FUN_44dc8c(pregate state ecx) free
    unconditional (@0x43bc88-8a);
    FUN_448584(obj, 0) (@0x43bc8f-93);
    [461894]==0 -> je ret1 (@0x43bc98-a0);
    FUN_449d6c([461894]) + [461894]:=0
    (@0x43bca6-af); ret1."""
    rel = (gate_461894 & 0xFFFFFFFF) != 0
    return {"free_44dc8c": True, "store0_448584": True,
            "release_449d6c": rel, "zero_461894": rel}


def textedit_word3_43bbd2(state_dword4: int,
                          state_word18: int) -> dict:
    """vehStdTextEdit word3 draw (slice 343):
    eax=2, ebx=dword[state+4], edx=0:
    FUN_44986c(2, 0, state4) (@0x43bcbd-c7);
    edx=0, dx=word[state+0x18]: FUN_43b7b0
    (state, dx zeroext) (@0x43bccc-d4);
    ret edi=1."""
    return {"call1": "44986c(2,0,state4)",
            "state4": state_dword4 & 0xFFFFFFFF,
            "call2_dx": state_word18 & 0xFFFF}


def textedit_global_461894_43bb8c(gate_461894: int,
                                 which: str) -> str:
    """vehStdTextEdit words 6/7 global
    (slice 343): [461894]==0 -> je ret1
    (@0x43bd85-8d / @0x43bd9e-a6); else
    FUN_449d30 (w6 @0x43bd91) / FUN_449d50
    (w7 @0x43bdaa) ret1."""
    if (gate_461894 & 0xFFFFFFFF) == 0:
        return "ret1_skip"
    return {"word6": "call_449d30_ret1",
            "word7": "call_449d50_ret1"}[which]


def textedit_word9_43bb8c(state_word18: int) -> str:
    """vehStdTextEdit word9 (slice 343):
    cmpw $0,word[state+0x18]==0 -> je ret1
    (@0x43bd53-58 je 0x43bdb9); else
    edx=lea block+2, FUN_43b900(state, edx)
    (@0x43bd5a-5f) ret1."""
    return ("ret1_skip" if (state_word18 & 0xFFFF) == 0
            else "call_43b900_blockplus2_ret1")


def textedit_word15_43bb8c(state_word18: int,
                           gate1_444d9c: int,
                           gate2_444d9c: int,
                           sarhi_block8: int,
                           result_43b97c: int,
                           result_43b818: int) -> dict:
    """vehStdTextEdit word15 (slice 343):
    word[state+0x18]==0 -> je ret0-local
    (@0x43bce1-e6 je 0x43bdb7 xor edi);
    edx=sarhi(block dword+8); eax=0x461870
    FUN_444d9c(rect, sarhi) !=0 -> FUN_
    43b788(obj, dword[state]) ret edi=1
    (@0x43bcec-404); eax=0x461878 second
    FUN_444d9c !=0 -> FUN_43b97c(state,
    sarhi) -> edi=result ret (@0x43bd11-32);
    ==0 -> FUN_43b818(state, sarhi) ->
    edi=result ret (@0x43bd3c-49)."""
    if (state_word18 & 0xFFFF) == 0:
        return {"branch": "ret0_local", "ret": 0}
    if (gate1_444d9c & 0xFFFFFFFF) != 0:
        return {"branch": "call_43b788_ret1", "ret": 1}
    if (gate2_444d9c & 0xFFFFFFFF) != 0:
        return {"branch": "call_43b97c_ret_result",
                "ret": result_43b97c & 0xFFFFFFFF}
    return {"branch": "call_43b818_ret_result",
            "ret": result_43b818 & 0xFFFFFFFF}


def textedit_word17_43bb8c(value_448440: int) -> dict:
    """vehStdTextEdit word17 (slice 343):
    eax=FUN_448440(obj) (@0x43bd6c-6e);
    dword[state+0xc]:=0 (@0x43bd73);
    dword[state+4]=eax (@0x43bd7a); ret1."""
    return {"store_c": 0,
            "store_4": value_448440 & 0xFFFFFFFF}


def textbutton_case_4382b0(word0: int):
    """vehTextButton case (slice 344): ax =
    word[block] (@0x4382b4); ecx=1
    (@0x4382b7); cmp $9,%ax jne ret0
    (@0x4382bc-c0 -> xor ecx @0x4382e7).
    Returns 9 or None."""
    return 9 if (word0 & 0xFFFF) == 9 else None


def textbutton_outcome_4382b0(word0: int) -> dict:
    """vehTextButton outcome (slice 344):
    word9 ret eax=ecx=1 (@0x4382e2); else
    xor ecx ret0."""
    c = textbutton_case_4382b0(word0)
    return {"case": c, "ret": 0 if c is None else 1}


def textbutton_word9_4382b0(kind_ax_4482e4: int) -> dict:
    """vehTextButton word9 (slice 344):
    eax=[0x4616dc]; word[eax]=cx (=1)
    (@0x4382c2-c7); eax=obj edx=0 FUN_
    4482e4 -> ax to dx (@0x4382ca-d3);
    eax=obj FUN_4485d0; FUN_448584(obj,
    edx=kind) (@0x4382d6-dd); ret1.
    (edx preservation across 4485d0 seam.)"""
    return {"store_word_at_4616dc": 1,
            "kind_dx": kind_ax_4482e4 & 0xFFFF}


def textbutton_getter_4382ee(state_dword1c: int) -> int:
    """vehTextButton neighbor getter
    FUN_4382ee (slice 344): eax=FUN_44858c
    (arg) then eax=dword[state+0x1c] ret
    (@0x4382f0-f8)."""
    return state_dword1c & 0xFFFFFFFF


def textbutton_dec20_4382fc(state_20: int) -> dict:
    """vehTextButton neighbor FUN_4382fc
    (slice 344): state=FUN_44858c(FUN_4482b4
    (FUN_4485d0(arg,0x43))) chained seam;
    ebx=dword[state+0x20]; signed <=0 ->
    jle skip (@0x438312-19); else
    dword[state+0x20]=ebx-1 (@0x43831b-1e);
    FUN_43841c(state) always (@0x438321-23)."""
    v = _s32(state_20 & 0xFFFFFFFF)
    stored = state_20 & 0xFFFFFFFF if v <= 0 else (v - 1) & 0xFFFFFFFF
    return {"stored_20": stored, "call_43841c": True}


def textbutton_inc_43832c(state_c: int,
                          state_10: int,
                          state_20: int) -> dict:
    """vehTextButton neighbor FUN_43832c
    (slice 344): edx=dword[state+0xc] -
    dword[state+0x10], esi=dword[state+0x20]
    (@0x438344-4d); cmp esi,edx jle skip
    (edx<=esi signed @0x438351-53); else
    dword[state+0x20]=esi+1 (@0x438355-58);
    FUN_43841c(state) always."""
    edx = ((state_c & 0xFFFFFFFF)
           - (state_10 & 0xFFFFFFFF)) & 0xFFFFFFFF
    if _s32(edx) <= _s32(state_20 & 0xFFFFFFFF):
        stored = state_20 & 0xFFFFFFFF
    else:
        stored = (state_20 + 1) & 0xFFFFFFFF
    return {"stored_20": stored, "call_43841c": True}


def _tb_adjust_438368(stored20: int, stored1c: int,
                      state_10: int):
    """vehTextButton shared tail adjust
    (@0x43839a-ae / @0x4383f6-40a): eax =
    dword[state+0x20] + dword[state+0x10];
    ebp=dword[state+0x1c] (current);
    cmp ebp,eax jg skip (eax>ebp signed);
    else eax=ebp-state10+1 stored [state+0x20].
    Returns (stored20, adjusted)."""
    eax = (stored20 + state_10) & 0xFFFFFFFF
    if _s32(eax) > _s32(stored1c):
        return stored20, False
    return (stored1c - state_10 + 1) & 0xFFFFFFFF, True


def textbutton_dec1c_438368(state_1c: int,
                            state_20: int,
                            state_10: int) -> dict:
    """vehTextButton neighbor FUN_438368
    (slice 344): ebx=dword[state+1c];
    signed <=0 -> jle tail (@0x438381-88);
    ecx=ebx-1; esi=dword[state+20];
    [state+1c]=ecx (@0x43838a-90);
    ecx<esi signed jl -> [state+20]=ecx
    (@0x438393-97); shared adjust
    (@0x43839a-ae); FUN_43841c(state)."""
    v = state_1c & 0xFFFFFFFF
    if _s32(v) <= 0:
        return {"branch": "tail_only",
                "stored_1c": v, "stored_20": state_20 & 0xFFFFFFFF,
                "adjusted": False}
    stored1c = (v - 1) & 0xFFFFFFFF
    stored20 = stored1c if _s32(stored1c) < _s32(state_20 & 0xFFFFFFFF) \
        else state_20 & 0xFFFFFFFF
    stored20, adjusted = _tb_adjust_438368(
        stored20, stored1c, state_10 & 0xFFFFFFFF)
    return {"branch": "dec_ret1", "stored_1c": stored1c,
            "stored_20": stored20, "adjusted": adjusted}


def textbutton_inc1c_4383be(state_c: int,
                            state_1c: int,
                            state_20: int,
                            state_10: int) -> dict:
    """vehTextButton neighbor FUN_4383be
    (slice 344): ebx=dword[state+0xc]-1
    (@0x4383d9-df dec); ecx=dword[state+1c];
    cmp ecx,ebx jle tail (ebx<=ecx signed
    @0x4383e2-e4); esi=ecx+1, edi=dword
    [state+20]; [state+1c]=esi (@0x4383ec);
    esi<edi signed jl -> [state+20]=esi
    (@0x4383ef-f3); shared adjust
    (@0x4383f6-40a); FUN_43841c(state)."""
    ebx = ((state_c & 0xFFFFFFFF) - 1) & 0xFFFFFFFF
    ecx = state_1c & 0xFFFFFFFF
    if _s32(ebx) <= _s32(ecx):
        return {"branch": "tail_only",
                "stored_1c": ecx, "stored_20": state_20 & 0xFFFFFFFF,
                "adjusted": False}
    stored1c = (ecx + 1) & 0xFFFFFFFF
    stored20 = stored1c if _s32(stored1c) < _s32(state_20 & 0xFFFFFFFF) \
        else state_20 & 0xFFFFFFFF
    stored20, adjusted = _tb_adjust_438368(
        stored20, stored1c, state_10 & 0xFFFFFFFF)
    return {"branch": "inc_ret1", "stored_1c": stored1c,
            "stored_20": stored20, "adjusted": adjusted}


def textbutton_thumb_43841c(state_c: int,
                            state_10: int,
                            state_20: int,
                            rect_dword_c: int,
                            rect_dword_4: int) -> dict:
    """vehTextButton callee FUN_43841c thumb
    offset (slice 344): rect copy FUN_448520
    (state+4 -> esp) + 8B copy state+0x2e ->
    esp+8 (@0x438424-37 seam); edx=dword
    [state+c]-dword[state+0x10] range->ecx
    (@0x438439-42); esi=dword[state+0x20];
    esi<0 signed jl -> word2=0 (@0x438444-46
    je 0x43846d path); edx<=0 signed jle ->
    word2=0 (@0x438448-4a); else edx =
    (sarhi(rect_c)-sarhi(rect_4))*esi;
    eax=edx sar31 idiv ecx(range) trunc ->
    word[esp+2]=ax (@0x43844c-66); then
    FUN_4484b4(state4, esp), FUN_448114
    (ebx=0xffff, edx=3), FUN_447de8
    (@0x438474-8d)."""
    rng = ((state_c & 0xFFFFFFFF)
           - (state_10 & 0xFFFFFFFF)) & 0xFFFFFFFF
    if _s32(state_20 & 0xFFFFFFFF) < 0 or _s32(rng) <= 0:
        word2 = 0
    else:
        diff = (_sar16_hi(rect_dword_c)
                - _sar16_hi(rect_dword_4))
        word2 = _trunc_div(diff * _s32(state_20 & 0xFFFFFFFF),
                           _s32(rng)) & 0xFFFF
    return {"word2": word2, "copy_2e": True,
            "apply": "4484b4_448114_447de8"}


def scrollthumb_case_4384cc(word0: int):
    """vehScrollThumb case (slice 345): ax =
    word[block]-4 (@0x4384f4-f7); cmp $0xb ja
    ret0-local (@0x4384fa-fe -> xor esi
    @0x43874d); JT @0x43849c (@0x438509):
    words 4..15 -> 4 init 438511, 5 clean
    4385ad, 6 ret0, 7 clearfields 4385c4,
    8 word8 4386f2, 9 press 4385f4,
    10 drag 43862e, 11-14 ret0, 15 keys
    438714."""
    idx = ((word0 & 0xFFFF) - 4) & 0xFFFF
    if idx > 11:
        return None
    return ("init_438511", "clean_4385ad", "ret0",
            "clearfields_4385c4", "word8_4386f2",
            "press_4385f4", "drag_43862e", "ret0",
            "ret0", "ret0", "ret0", "keys_438714")[idx]


def scrollthumb_outcome_4384cc(word0: int,
                               gate_pre_44858c: int,
                               alloc_44dc6c: int = 1,
                               drag_gate_4485d4_ax: int = 0,
                               drag_state_c: int = 1) -> dict:
    """vehScrollThumb outcome (slice 345):
    pre-gate: word!=4 -> FUN_44858c(obj)
    (@0x4384dc-e9 ebx=state); ==0 -> xor
    eax ret0 DIRECT (@0x4384ed-f3); word4
    je bypass (@0x4384dc-e0). Init alloc==0
    -> ret0 direct (@0x438511-28). Drag:
    FUN_4485d4 ax!=0 AND state_c==0 -> xor
    eax ret0 direct (@0x4386a1-b7). Else
    ret esi=1 (local model; all other gate
    failures ret1 via @0x43874f)."""
    w = word0 & 0xFFFF
    c = scrollthumb_case_4384cc(word0)
    if w != 4 and (gate_pre_44858c & 0xFFFFFFFF) == 0:
        return {"case": "pregate_ret0", "ret": 0}
    if c is None or c == "ret0":
        return {"case": c, "ret": 0}
    if c == "init_438511" and (alloc_44dc6c & 0xFFFFFFFF) == 0:
        return {"case": "init_ret0_direct", "ret": 0}
    if (c == "drag_43862e"
            and (drag_gate_4485d4_ax & 0xFFFF) != 0
            and (drag_state_c & 0xFFFFFFFF) == 0):
        return {"case": "drag_ret0_direct", "ret": 0}
    return {"case": c, "ret": 1}


def scrollthumb_init_438511(alloc_44dc6c: int,
                            bytes4,
                            find_result_4482b4: int) -> dict:
    """vehScrollThumb word4 init (slice 345):
    edx=0x3e eax=1 FUN_44dc6c(1, 0x3e) alloc
    62 (@0x438511-1b); ==0 -> xor eax ret0
    direct (@0x438522-2c); FUN_448584(obj,
    alloc) (@0x43852d-31); eax=FUN_448440
    (obj, edx=0) (@0x438536-3a); pack BE:
    edx=(b0<<24)|(b1<<16)|(b2<<8)|b3 via
    byte loads/shifts (@0x43853f-83);
    zero dword[alloc+c], word[alloc+24],
    dword[alloc+18/14/1c] (@0x438559-74);
    dword[alloc+4]=obj (@0x438580);
    dword[alloc]=packed (@0x438585);
    [alloc+8]=FUN_4482b4(FUN_448114(obj3c),
    obj3c) (@0x438587-94); FUN_4485d0(obj,
    lea alloc+0x2e); FUN_448520 chained
    (@0x438597-a1) ret1."""
    if (alloc_44dc6c & 0xFFFFFFFF) == 0:
        return {"branch": "ret0_direct"}
    b0, b1, b2, b3 = (bytes4[0] & 0xFF, bytes4[1] & 0xFF,
                      bytes4[2] & 0xFF, bytes4[3] & 0xFF)
    packed = (b0 << 24) | (b1 << 16) | (b2 << 8) | b3
    return {"branch": "init_ret1", "packed_f0": packed,
            "zeroed_dwords": [0xC, 0x18, 0x14, 0x1C],
            "zeroed_word24": True, "f4_obj": True,
            "f8_find": find_result_4482b4 & 0xFFFFFFFF,
            "rect_2e": True}


def scrollthumb_clean_4385ad() -> dict:
    """vehScrollThumb word5 clean (slice 345):
    FUN_44dc8c(ebx pregate state) free
    (@0x4385ad-af); FUN_448584(obj, 0)
    (@0x4385b4-b8); ret esi=1."""
    return {"free_44dc8c_ebx": True, "store0_448584": True}


def scrollthumb_clearfields_4385c4() -> dict:
    """vehScrollThumb word7 clear (slice 345):
    dword[state+1c]=0, [state+20]=0,
    [state+c]=0, [state+18]=0, [state+14]=0,
    word[state+24]=0 (@0x4385c4-e7); ret1."""
    return {"zeroed_dwords": [0x1C, 0x20, 0xC, 0x18, 0x14],
            "zeroed_word24": True}


def scrollthumb_press_4385f4(block10_byte: int,
                             sarhi_block6: int,
                             sarhi_rect26: int) -> dict:
    """vehScrollThumb word9 press (slice 345):
    testb $1,block+0x10 clear -> je ret1
    (@0x4385f4-f8 je 0x43874f); set:
    word[state+0x24]=1 (@0x4385fe);
    eax=sarhi(block dword+6) -> [state+0x18]
    (@0x438604-0d); FUN_448520(obj,
    lea state+0x26); [state+0x14]=sarhi
    (dword[state+0x26]) (@0x438610-1d);
    FUN_447a7c(obj) ret1."""
    if (block10_byte & 1) == 0:
        return {"branch": "ret1_nobit"}
    return {"branch": "press_ret1", "word24": 1,
            "f18": sarhi_block6 & 0xFFFFFFFF,
            "f14": sarhi_rect26 & 0xFFFFFFFF}


def scrollthumb_word8_4386f2(state_word24: int) -> str:
    """vehScrollThumb word8 (slice 345):
    FUN_447a84(obj) first (@0x4386f2-f4);
    cmpw $0,word[state+0x24]==0 -> je ret1
    (@0x4386f9-fe); else word[state+24]:=0,
    FUN_43841c(state) (@0x438700-08) ret1."""
    return ("ret1_skip" if (state_word24 & 0xFFFF) == 0
            else "clear_call43841c_ret1")


def scrollthumb_drag_43862e(state_word24: int,
                            sarhi_block6: int,
                            state_18: int,
                            state_c: int,
                            state_10: int,
                            state_word14: int,
                            rect26_sarhi: int,
                            rect2a_sarhi: int,
                            rect32_sarhi: int,
                            rect_word34: int,
                            rect_word2c: int,
                            gate_4485d4_ax: int) -> dict:
    """vehScrollThumb word10 drag (slice 345):
    word[state+24]==0 -> je ret1
    (@0x43862e-33); delta1 = [state+18] -
    sarhi(block+6) (@0x438639-47);
    [state+c] < [state+0x10] signed jl ->
    ret1 (@0x438649-4c cmp/jl); word
    [state+28] = word[state+14] - delta1
    (&ffff store; ax upper-bits seam)
    (@0x43865c-62); signed word28<0 ->
    :=0 clamp1 (@0x438666-6b test/jge);
    total=sarhi(rect2a)+sarhi(rect26);
    total>sarhi(rect32) signed jle-skip
    else word28 = word34-word2c (&ffff,
    NO clamp) (@0x438671-93 cmp/jle);
    FUN_4484b4 apply (@0x438697-9c);
    FUN_4485d4([state+4]) ax==0 -> skip
    thumb (@0x4386a1-ac je 0x4386e4);
    [state+c]==0 -> xor eax ret0 DIRECT
    (@0x4386ae-b7); thumb20 = trunc(
    sarhi26*(state_c-state10) /
    (sarhi32-sarhi2a)) idiv (@0x4386bc-e1:
    eax=state_c-state10, edx=sarhi26*eax,
    divisor 0 faults); FUN_43841c(state)."""
    if (state_word24 & 0xFFFF) == 0:
        return {"branch": "ret1_skip"}
    delta1 = ((state_18 & 0xFFFFFFFF)
              - (sarhi_block6 & 0xFFFFFFFF)) & 0xFFFFFFFF
    if _s32(state_c & 0xFFFFFFFF) < _s32(state_10 & 0xFFFFFFFF):
        return {"branch": "ret1_range", "word28": None}
    word28 = ((state_word14 & 0xFFFF)
              - _s32(delta1)) & 0xFFFF
    if _s16(word28) < 0:
        word28 = 0
    total = rect2a_sarhi + rect26_sarhi
    if total > rect32_sarhi:
        word28 = (rect_word34 - rect_word2c) & 0xFFFF
    if (gate_4485d4_ax & 0xFFFF) == 0:
        return {"branch": "drag_thumb_skip_ret1",
                "word28": word28}
    if (state_c & 0xFFFFFFFF) == 0:
        return {"branch": "ret0_direct", "word28": word28}
    thumb = _trunc_div(rect26_sarhi
                       * (_s32(state_c & 0xFFFFFFFF)
                          - _s32(state_10 & 0xFFFFFFFF)),
                       rect32_sarhi - rect2a_sarhi)
    return {"branch": "drag_thumb_ret1", "word28": word28,
            "thumb20": thumb}


def scrollthumb_keys_438714(word_block_a: int) -> str:
    """vehScrollThumb word15 keys (slice 345):
    ax=word[block+0xa]; cmp $0x2600 jb ret1
    (@0x438714-1c unsigned below); jbe
    ==0x2600 -> FUN_438368(obj) dec1c
    (@0x43871e-31); cmp $0x2800 je -> FUN_
    4383c0 inc1c (@0x438720-41); else ret
    esi=1 (@0x438726)."""
    w = word_block_a & 0xFFFF
    if w < 0x2600:
        return "ret1_skip"
    if w == 0x2600:
        return "call_438368_dec1c_ret1"
    if w == 0x2800:
        return "call_4383c0_inc1c_ret1"
    return "ret1_skip"


def scrolledwin_case_43883c(word0: int):
    """vehScrolledWindow case (slice 346):
    ax=word[block]-3 (@0x438868-6b); cmp $6 ja
    ret0-local (@0x43886e-72 -> xor edi
    @0x438a3f); JT @0x438820 (@0x43887d):
    words 3..9 -> 3 draw 438885, 4 init
    4389bd, 5 clean 438a24, 6/7/8 ret0,
    9 click 438959."""
    idx = ((word0 & 0xFFFF) - 3) & 0xFFFF
    if idx > 6:
        return None
    return ("draw_438885", "init_4389bd", "clean_438a24",
            "ret0", "ret0", "ret0", "click_438959")[idx]


def scrolledwin_outcome_43883c(word0: int,
                               gate_pre_44858c: int,
                               alloc_44dc6c: int = 1,
                               state_dword8: int = 1) -> dict:
    """vehScrolledWindow outcome (slice 346):
    pre-gate: word!=4 -> FUN_44858c(obj)
    (@0x438850-5b esi=state); ==0 -> xor
    eax ret0 DIRECT (@0x438861-63 jmp
    epilogue); word4 je bypass
    (@0x438850-54). Init alloc==0 -> ret0
    direct (@0x4389bd-dc). Word3/word9
    [state+8]==0 -> ret0 direct
    (@0x43888d-94 / @0x438963-68). Else
    ret edi=1 (ret0-local xor @0x438a3f)."""
    w = word0 & 0xFFFF
    c = scrolledwin_case_43883c(word0)
    if w != 4 and (gate_pre_44858c & 0xFFFFFFFF) == 0:
        return {"case": "pregate_ret0", "ret": 0}
    if c is None or c == "ret0":
        return {"case": c, "ret": 0}
    if c == "init_4389bd" and (alloc_44dc6c & 0xFFFFFFFF) == 0:
        return {"case": "init_ret0_direct", "ret": 0}
    if c in ("draw_438885", "click_438959") \
            and (state_dword8 & 0xFFFFFFFF) == 0:
        return {"case": "state8_ret0_direct", "ret": 0}
    return {"case": c, "ret": 1}


def scrolledwin_init_4389bd(alloc_44dc6c: int,
                            find_result: int) -> dict:
    """vehScrolledWindow word4 init (slice
    346): edx=0x20 eax=1 FUN_44dc6c(1, 0x20)
    alloc 32 (@0x4389bd-c7); ==0 -> xor eax
    ret0 direct (@0x4389ce-dc);
    FUN_448584(obj, alloc) (@0x4389dd-e1);
    dword[alloc]=obj (@0x4389eb);
    [alloc+4]=FUN_4482b4(FUN_448114(obj?,
    edx=0x43)) (@0x4389e6-08, chained-eax
    seam); [alloc+1c]=0, [alloc+8]=0,
    [alloc+c]=0 (@0x4389f7-0d);
    FUN_448520(obj, lea alloc+0x14)
    (@0x438a05-14) ret1."""
    if (alloc_44dc6c & 0xFFFFFFFF) == 0:
        return {"branch": "ret0_direct"}
    return {"branch": "init_ret1", "f0_obj": True,
            "f4_find": find_result & 0xFFFFFFFF,
            "f8": 0, "f_c": 0, "f_1c": 0, "rect_14": True}


def scrolledwin_clean_438a24() -> dict:
    """vehScrolledWindow word5 clean (slice
    346): FUN_44dc8c(esi pregate state)
    (@0x438a24-26); FUN_448584(obj, 0)
    (@0x438a2b-2f); ret edi=1."""
    return {"free_44dc8c_esi": True, "store0_448584": True}


def scrolledwin_word3_438885(state8: int,
                             child_null: bool,
                             child_c: int,
                             state_1c: int) -> dict:
    """vehScrolledWindow word3 head (slice
    346): ebx=dword[state+8]==0 -> xor eax
    ret0 DIRECT (@0x43888d-a0);
    ebp=FUN_44858c(dword[state+4]) child;
    child==0 -> je skip1 @0x4388c0
    (@0x4388a1-a3); dword[child+c]>0 signed
    jg skip1 (@0x4388a5-a9); else eax=1,
    [state+1c]:=0, ret eax=1 DIRECT
    (@0x4388ab-bf). Skip1: [state+1c]==0 ->
    frame1 skip (@0x4388c0-c4 je 0x4388f8)
    else frame1 pack+FUN_4488a4
    (@0x4388c6-f3). Then frame2 (separate
    helper) always runs at @0x4388f8."""
    if (state8 & 0xFFFFFFFF) == 0:
        return {"branch": "ret0_direct"}
    if child_null or _s32(child_c & 0xFFFFFFFF) > 0:
        if (state_1c & 0xFFFFFFFF) == 0:
            return {"branch": "skip1_frame1_skip"}
        return {"branch": "skip1_frame1_call"}
    return {"branch": "ret1_clear1c", "store_1c": 0}


def scrolledwin_frame2_4388f8(child_word1c: int,
                              child_word20: int,
                              state_word_c: int,
                              state_word8: int,
                              state_word18: int) -> dict:
    """vehScrolledWindow word3 frame2 pack
    (slice 346): word[esp+0]=1 (@0x4388f8);
    ax=word[child+1c]-word[child+20] (16-bit)
    -> edx (@0x4388fe-0a); ax=word[state+8]
    +word[state+c]; eax*=edx imul; eax+=4;
    word[esp+2]=ax (@0x43890c-1a);
    word[esp+4]=word[state+18]-2
    (@0x43891f-26); word[esp+6]=word
    [state+8]+2 (@0x43892b-39); edx=0x41;
    FUN_4488a4(esp pack) (@0x43893e-40);
    [state+1c]=sarhi(dword[esp]) after call
    (@0x438945-4b, call-output seam)."""
    diff = _s16(((child_word1c & 0xFFFF)
                 - (child_word20 & 0xFFFF)) & 0xFFFF)
    total = (((state_word8 & 0xFFFF)
              + (state_word_c & 0xFFFF)) & 0xFFFF) * diff + 4
    return {"word0": 1, "word2": total & 0xFFFF,
            "word4": (state_word18 - 2) & 0xFFFF,
            "word6": (state_word8 + 2) & 0xFFFF}


def scrolledwin_click_438959(block10_byte: int,
                             state_8: int,
                             sarhi_block2: int,
                             state_c: int,
                             child_c: int,
                             child_20: int) -> dict:
    """vehScrolledWindow word9 click (slice
    346): testb $1,block+0x10 clear -> je
    ret1 (@0x438959-5d je 0x438a41);
    ebx=dword[state+8]==0 -> xor eax ret0
    DIRECT (@0x438963-74); edx=sarhi(block
    dword+2)-5; ebx=[state+8]+[state+c];
    q=trunc(edx/ebx) sar31/idiv (@0x438975-88,
    denom 0 faults); child=FUN_44858c
    ([state+4]) (@0x43898c-96); q>0 signed
    jle-skip AND q>=dword[child+c] signed
    jge -> ret1 (@0x438998-9f); else
    [child+1c]=q+dword[child+0x20]
    (@0x4389a5-aa); FUN_43841c(child) ret1."""
    if (block10_byte & 1) == 0:
        return {"branch": "ret1_nobit"}
    if (state_8 & 0xFFFFFFFF) == 0:
        return {"branch": "ret0_direct"}
    denom = _s32(((state_8 & 0xFFFFFFFF)
                  + (state_c & 0xFFFFFFFF)) & 0xFFFFFFFF)
    q = _trunc_div(sarhi_block2 - 5, denom)
    if q > 0 and q >= _s32(child_c & 0xFFFFFFFF):
        return {"branch": "ret1_range", "q": q}
    stored = (q + _s32(child_20 & 0xFFFFFFFF)) & 0xFFFFFFFF
    return {"branch": "click_ret1", "q": q, "stored_child_1c": stored}


def intro_case_43a80c(word0: int) -> str:
    """vehIntro case (slice 347): entry
    always [0x4670a8]=FUN_444d10 tick
    (@0x43a810-15); ax=word[block]
    (@0x43a81a); ecx=1 (@0x43a81d);
    cmp $9 jb low (@0x43a822-26) jbe ==9
    @0x43a8f6; cmp $0x1a je ==26 @0x43a848;
    low: cmp $5 je ret1 @0x43a920
    (@0x43a839-3d); else ret0 xor ecx
    @0x43a91e."""
    w = word0 & 0xFFFF
    return {5: "ret1_noop", 9: "word9_43a8f6",
            26: "word26_43a848"}.get(w, "ret0")


def intro_outcome_43a80c(word0: int) -> dict:
    """vehIntro outcome (slice 347): tick
    store unconditional (entry @0x43a810);
    words 5/9/26 ret ecx=1; else xor ecx
    ret0 @0x43a91e."""
    c = intro_case_43a80c(word0)
    return {"case": c, "ret": 0 if c == "ret0" else 1,
            "tick_store_4670a8": True}


def intro_word9_43a8f6(state_46172c: int,
                       kind_4482e4_ax: int) -> dict:
    """vehIntro word9 (slice 347): edx=0,
    eax=[0x46172c], [0x461728]:=edx (0)
    (@0x43a8f6-fd); cmp $3,%eax jne ret1
    (@0x43a903-06 -> 0x43a920); ==3: eax =
    FUN_4482e4(obj)&0xffff -> [0x461728]
    (@0x43a908-14) ret1."""
    if (state_46172c & 0xFFFFFFFF) != 3:
        return {"branch": "ret1_store0", "store_461728": 0}
    return {"branch": "ret1_store_kind",
            "store_461728": kind_ax_4482e4(kind_4482e4_ax)}


def kind_ax_4482e4(v: int) -> int:
    return v & 0xFFFF


def intro_jt_43a848(state_46172c: int) -> str:
    """vehIntro word26 inner JT (slice 347):
    eax=[0x46172c] cmp $8 ja ret1-noop
    (@0x43a87e-86 unsigned); JT @0x43a7e8
    idx0..8 -> [439dd8, 439fc8(edx=0),
    43a128, 43a258, 43a3a0, 43a758,
    ret1-noop, 439d54, 43a574] each eax=obj
    then ret ecx=1 (@0x43a894-f4)."""
    idx = state_46172c & 0xFFFFFFFF
    if idx > 8:
        return "ret1_noop_range"
    return ("call_439dd8", "call_439fc8_dx0",
            "call_43a128", "call_43a258", "call_43a3a0",
            "call_43a758", "ret1_noop", "call_439d54",
            "call_43a574")[idx]


def intro_word26_43a848(metric_cwtl: int,
                        global_461834: int,
                        state_46172c: int) -> dict:
    """vehIntro word26 (slice 347):
    FUN_4498ec(0x3aa6) font (@0x43a848-4d);
    [0x461830]=cwtl(FUN_4499d0(0x41))
    (@0x43a852-5d); FUN_4387e0([46177c],
    edx=[461830]) (@0x43a862-69);
    FUN_4387ec([46177c], edx=[461834])
    (@0x43a86e-79); then intro_jt_43a848
    dispatch on [46172c]."""
    return {"font": 0x3AA6,
            "store_461830": metric_cwtl & 0xFFFFFFFF,
            "call_4387e0_arg": metric_cwtl & 0xFFFFFFFF,
            "call_4387ec_arg": global_461834 & 0xFFFFFFFF,
            "jt": intro_jt_43a848(state_46172c)}


def still_case_43aa88(word0: int,
                       state_46172c: int,
                       gate_4485d4_ax: int) -> str:
    """vehStill case (slice 348): edx =
    [0x46172c] state (@0x43aa90); esi=1
    (@0x43aa96); cmp $9,%edx jne ret1
    (@0x43aa9b-9e -> epilogue mov esi);
    FUN_4485d4(obj) ax==0 -> je ret1
    (@0x43aaa4-ac); pack FUN_44add0
    (esp+8, 0, 0) (@0x43aab2-ba); then
    ax=word[block]: ==3 draw @0x43ab03,
    ==0x1a load26 @0x43aad0, else ret0
    xor esi @0x43ab2a (@0x43aabf-ce)."""
    if (state_46172c & 0xFFFFFFFF) != 9:
        return "ret1_entry_skip"
    if (gate_4485d4_ax & 0xFFFF) == 0:
        return "ret1_entry_skip"
    w = word0 & 0xFFFF
    if w == 3:
        return "draw_43ab03"
    if w == 26:
        return "load26_43aad0"
    return "ret0"


def still_outcome_43aa88(word0: int,
                         state_46172c: int,
                         gate_4485d4_ax: int,
                         gate_41fe5c: int = 1) -> dict:
    """vehStill outcome (slice 348): entry
    skips and word26-null (je ret1
    @0x43aaf0) all ret esi=1; only
    post-gate other-words ret0 xor esi."""
    c = still_case_43aa88(word0, state_46172c,
                          gate_4485d4_ax)
    return {"case": c, "ret": 0 if c == "ret0" else 1,
            "gate_41fe5c": gate_41fe5c & 0xFFFFFFFF}


def still_word26_43aad0(gate_41fe5c: int) -> dict:
    """vehStill word26 (slice 348): edx =
    0x65, eax=[0x461724], FUN_4482b4 ->
    [0x46178c] (@0x43aad0-df); FUN_41fe5c()
    -> [0x46174c] (@0x43aae4-e9); ==0 -> je
    ret1 (@0x43aaee-f0); edx=0x467098,
    eax=[46178c], FUN_448520(eax, edx)
    (@0x43aaf2-fc) ret1."""
    if (gate_41fe5c & 0xFFFFFFFF) == 0:
        return {"branch": "ret1_skip",
                "store_46178c": "4482b4([461724],0x65)",
                "store_46174c": "41fe5c()"}
    return {"branch": "rect_ret1",
            "store_46178c": "4482b4([461724],0x65)",
            "store_46174c": "41fe5c()",
            "rect_call": "448520([46178c],0x467098)"}


def still_word3_43ab03(gate_46174c: int) -> dict:
    """vehStill word3 draw (slice 348):
    ebx=[0x46174c]==0 -> je ret1
    (@0x43ab03-0b); FUN_443174(ebx -> esp
    snapshot) (@0x43ab0d-11); eax=[46174c],
    edx=esp, ebx=esp+8 pack(0,0) from entry,
    ecx=0: FUN_448614 draw (@0x43ab16-23)
    ret1."""
    if (gate_46174c & 0xFFFFFFFF) == 0:
        return {"branch": "ret1_skip"}
    return {"branch": "draw_448614_ret1", "pack00": (0, 0)}


def mission_case_43a92c(word0: int,
                        gate_4485d4_ax: int) -> str:
    """vehMission case (slice 349): ebx=block
    (@0x43a930); FUN_4485d4(obj) ax==0 -> je
    ret1 (@0x43a932-3f je 0x43a9ba edx=1);
    ax=word[block]: cmp $5 jb ret0
    (@0x43a945-4c -> xor edx @0x43a9b8),
    jbe ==5 clean @0x43a984, cmp $0x1a jne
    ret0, ==26 apply @0x43a95a."""
    if (gate_4485d4_ax & 0xFFFF) == 0:
        return "ret1_entry_skip"
    w = word0 & 0xFFFF
    if w == 5:
        return "clean_43a984"
    if w == 26:
        return "apply_43a95a"
    return "ret0"


def mission_outcome_43a92c(word0: int,
                           gate_4485d4_ax: int) -> dict:
    """vehMission outcome (slice 349):
    edx=1 (@0x43a937); entry skip ret1;
    ret0 cases xor edx @0x43a9b8; word5/26
    ret1 (all internal je -> mov edx)."""
    c = mission_case_43a92c(word0, gate_4485d4_ax)
    return {"case": c, "ret": 0 if c == "ret0" else 1}


def mission_word5_43a984(gate_4670b0: int,
                         gate_46174c: int) -> dict:
    """vehMission word5 clean (slice 349):
    ebx=[0x4670b0]!=0 -> FUN_450744(ebx,
    ecx=0) + [4670b0]:=0 (@0x43a984-97);
    esi=[0x46174c]==0 -> je ret1
    (@0x43a99d-a5); FUN_4411c4(esi) +
    [46174c]:=0 (@0x43a9a7-b0) ret1."""
    rel_b0 = (gate_4670b0 & 0xFFFFFFFF) != 0
    rel_74c = (gate_46174c & 0xFFFFFFFF) != 0
    return {"release_450744": rel_b0, "zero_4670b0": rel_b0,
            "release_4411c4": rel_74c, "zero_46174c": rel_74c}


def mission_word26_43a95a(gate_433f38: int,
                          word_461744: int) -> dict:
    """vehMission word26 apply (slice 349):
    eax=FUN_433f38() cmp $2 jne skip1
    (@0x43a95a-62); ==2: eax=[0x461798]
    FUN_447b5c(eax) (@0x43a964-69);
    cmpw $0,[0x461744]==0 -> je ret1
    (@0x43a96e-76); eax=[461798] FUN_447a90
    (@0x43a978-7d) ret1."""
    return {"apply_447b5c": (gate_433f38 & 0xFFFFFFFF) == 2,
            "apply_447a90": (word_461744 & 0xFFFF) != 0}


def missiontext_case_43a9c4(word0: int,
                            gate_4485d4_ax: int,
                            state_46172c: int) -> str:
    """vehMissionText case (slice 349):
    FUN_4485d4(obj) ax==0 -> je ret1
    (@0x43a9c4-dd je 0x43aa79 esi=1);
    [0x46172c]!=9 (cmpl $9 jne) -> ret1
    (@0x43a9e3-ea); ax=word: cmp $3 jb ret0
    (@0x43aa77 xor esi), jbe ==3 draw
    @0x43aa50, cmp $0x1a jne ret0, ==26 load
    @0x43aa09."""
    if (gate_4485d4_ax & 0xFFFF) == 0:
        return "ret1_entry_skip"
    if (state_46172c & 0xFFFFFFFF) != 9:
        return "ret1_entry_skip"
    w = word0 & 0xFFFF
    if w == 3:
        return "draw_43aa50"
    if w == 26:
        return "load_43aa09"
    return "ret0"


def missiontext_outcome_43a9c4(word0: int,
                               gate_4485d4_ax: int,
                               state_46172c: int) -> dict:
    """vehMissionText outcome (slice 349):
    esi=1 (@0x43aa79 epilogue mov esi);
    entry skips ret1; ret0 xor esi
    @0x43aa77; draw/load ret1 (load null
    je ret1 @0x43aa47)."""
    c = missiontext_case_43a9c4(word0, gate_4485d4_ax,
                                state_46172c)
    return {"case": c, "ret": 0 if c == "ret0" else 1}


def missiontext_word26_43aa09(obj_dword3c: int,
                              gate_45056c: int) -> dict:
    """vehMissionText word26 load (slice 349):
    edi=dword[obj+0x3c]!=0 -> eax=edi else
    eax=0x3aa2 (@0x43aa09-14); FUN_4498ec
    (eax) font (@0x43aa19); ebx=0x4670a0,
    edx=obj, eax=obj FUN_448530 pack
    (@0x43aa1e-27 seam); ebx=1, edx=0x1f5,
    eax=[0x465bf4] FUN_45056c -> [0x4670b0]
    (@0x43aa2c-40); ==0 -> je ret1
    (@0x43aa45-47); FUN_4507c4() ret1."""
    font = (obj_dword3c & 0xFFFFFFFF) if (obj_dword3c & 0xFFFFFFFF) != 0 \
        else 0x3AA2
    called = (gate_45056c & 0xFFFFFFFF) != 0
    return {"font_arg": font, "store_4670b0": gate_45056c & 0xFFFFFFFF,
            "call_4507c4": called,
            "branch": "call_ret1" if called else "ret1_skip"}


def missiontext_word3_43aa50(word_4670a4: int) -> dict:
    """vehMissionText word3 draw (slice 349):
    cmpw $0,[0x4670a4]==0 -> je ret1
    (@0x43aa50-58); edx=0x800, eax=esp buf,
    FUN_420088(esp, 0x800) fill
    (@0x43aa5a-61); edx=0x4670a0, eax=esp,
    ebx=dword[obj+0x40]: FUN_43af40(text,
    rect, obj40) (@0x43aa66-70) ret1."""
    if (word_4670a4 & 0xFFFF) == 0:
        return {"branch": "ret1_skip"}
    return {"branch": "draw_43af40_ret1", "buf_size": 0x800,
            "rect_global": 0x4670A0}


def playerlist_case_43acb8(word0: int,
                            gate_4485d4_ax: int,
                            state_46172c: int) -> str:
    """vehPlayerList case (slice 350):
    FUN_4485d4(obj) ax==0 -> je ret1
    (@0x43acbb-c8 je 0x43adb9 ecx=1);
    ebx=[0x46172c]: ==9 je dispatch
    (@0x43acce-d7), ==6 je dispatch
    (@0x43acd9-dc), else xor eax ret0
    DIRECT (@0x43acde-e3); ax=word:
    cmp $3 jb ret0 (@0x43ace7-eb xor ecx
    @0x43adb7), jbe ==3 draw @0x43ad30,
    cmp $0x1a jne ret0, ==26 load
    @0x43acfd."""
    if (gate_4485d4_ax & 0xFFFF) == 0:
        return "ret1_entry_skip"
    st = state_46172c & 0xFFFFFFFF
    if st not in (9, 6):
        return "ret0_direct"
    w = word0 & 0xFFFF
    if w == 3:
        return "draw_43ad30"
    if w == 26:
        return "load_43acfd"
    return "ret0"


def playerlist_outcome_43acb8(word0: int,
                              gate_4485d4_ax: int,
                              state_46172c: int) -> dict:
    """vehPlayerList outcome (slice 350):
    ecx=1 (@0x43acc0); entry skip ret1;
    state ret0-direct xor eax; dispatch
    ret0 xor ecx @0x43adb7; draw/load ret1."""
    c = playerlist_case_43acb8(word0, gate_4485d4_ax,
                               state_46172c)
    return {"case": c, "ret": 0 if c in ("ret0", "ret0_direct") else 1}


def playerlist_word26_43acfd(find_4482b4: int,
                             metric_cwtl: int) -> dict:
    """vehPlayerList word26 load (slice 350):
    edx=0x66, eax=[0x461724], FUN_4482b4 ->
    [0x461790] (@0x43acfd-0c);
    FUN_4498ec(0x3aa6) font (@0x43ad11-16);
    [0x461830]=cwtl(FUN_4499d0(0x41))
    (@0x43ad1b-26); ret ecx=1."""
    return {"store_461790": find_4482b4 & 0xFFFFFFFF,
            "font": 0x3AA6,
            "store_461830": metric_cwtl & 0xFFFFFFFF}


def playerlist_word3_43ad30(state_46172c: int,
                            word_461740: int,
                            word_461742: int,
                            value_432d84: int) -> dict:
    """vehPlayerList word3 draw (slice 350):
    [46172c]!=9 (cmpl $9 jne) -> text path
    @0x43ad87; ==9: eax=10 -> [461838]:=10
    (@0x43ad39-45); dx=word[461740]: !=0 ->
    call FUN_432d90(0x43ac50) (@0x43ad59-5e);
    ==0 AND word[461742]==0 -> skip call
    (@0x43ad4f-63); word[461740]==0 -> je
    ret1 (@0x43ad63-6b); eax=FUN_432d84()
    signed <=1 -> jle ret1 (@0x43ad6d-75);
    eax=[461798] FUN_447b5c ret1
    (@0x43ad77-7c). Text path: FUN_402f98
    (eax=0x1774, edx=0x467450, ebx=0x50) +
    FUN_449810(buf, [461838], 0) ret1
    (@0x43ad87-b1)."""
    if (state_46172c & 0xFFFFFFFF) != 9:
        return {"branch": "textpath_ret1", "fmt": 0x1774,
                "buf": 0x467450, "size": 0x50}
    called = ((word_461740 & 0xFFFF) != 0
              or (word_461742 & 0xFFFF) != 0)
    applied = ((word_461740 & 0xFFFF) != 0
               and _s32(value_432d84 & 0xFFFFFFFF) > 1)
    return {"branch": "draw9_ret1", "store_461838": 10,
            "call_432d90": called, "apply_447b5c": applied}


def dialoglist_case_43ae38(word0: int,
                            state_46172c: int) -> str:
    """vehDialogList case (slice 351): ax =
    word[block] (@0x43ae3e); cmp $3 jb
    tailcall (@0x43ae41-45 -> 0x43aee8
    FUN_43883c), jbe ==3 state-dispatch,
    cmp $4 jne tailcall, ==4 font
    FUN_4498ec(0x3aa6) @0x43ae57-5c then
    tailcall. Word3 state dispatch:
    eax=[46172c]-1 cmp $4 ja tailcall
    (@0x43ae66-6f unsigned); JT @0x43ae24
    states1..5 -> [A 43ae79, B 43aec0,
    tailcall, C 43aeda, A 43ae79]."""
    w = word0 & 0xFFFF
    if w == 4:
        return "font_tailcall"
    if w == 3:
        idx = (state_46172c - 1) & 0xFFFFFFFF
        if idx > 4:
            return "tailcall"
        return ("caseA_43ae79", "caseB_43aec0", "tailcall",
                "caseC_43aeda", "caseA_43ae79")[idx]
    return "tailcall"


def dialoglist_outcome_43ae38(word0: int,
                              state_46172c: int,
                              scrolledwin_result: int) -> dict:
    """vehDialogList outcome (slice 351):
    every path ends at tailcall epilogue
    @0x43aee8: edx=block, eax=obj,
    FUN_43883c (vehScrolledWindow, slice
    346) and returns ITS eax unchanged
    (@0x43aeec-f3 pops ret)."""
    return {"case": dialoglist_case_43ae38(word0, state_46172c),
            "ret": scrolledwin_result & 0xFFFFFFFF}


def dialoglist_caseA_43ae79(gate_461750: int) -> dict:
    """vehDialogList word3 state1/5 case A
    (slice 351): FUN_43adc0(obj)
    (@0x43ae79-7b); edx=[0x461750]==0 -> je
    tailcall (@0x43ae80-88); FUN_4387a4
    ([46177c]) (@0x43ae8a-8f); FUN_439ab0
    ([46175c]) (@0x43ae94-99); edx=FUN_
    43877c([46177c]) (@0x43ae9e-a8);
    eax=0x439aec FUN_41ffe8(fn, edx)
    (@0x43aeaa-af); tailcall FUN_43883c
    (@0x43aeb4-b8)."""
    if (gate_461750 & 0xFFFFFFFF) == 0:
        return {"branch": "tailcall_only"}
    return {"branch": "seq_tailcall_ret1",
            "calls": ["43adc0", "4387a4", "439ab0", "43877c",
                      "41ffe8"]}


def dialoglist_caseBC_43aec0() -> dict:
    """vehDialogList word3 states 2/4
    (slice 351): state2 @0x43aec0: FUN_
    43adc0(obj), FUN_439bfc(obj), tailcall.
    State4 @0x43aeda: FUN_43adc0(obj),
    FUN_439c8c(obj), tailcall @0x43aee8."""
    return {"caseB": ["43adc0", "439bfc"],
            "caseC": ["43adc0", "439c8c"],
            "tailcall": "43883c"}


def butthumb_case_42e550(word0: int):
    """vehButThumb case (slice 352): ax =
    word[block]-4 (@0x42e55c-62); cmp $6 ja
    ret0-local (@0x42e567-6b -> xor ecx? via
    0x42ea7b); JT @0x42e534 (@0x42e577):
    words 4..10 -> 4 noop ret1 42ea7d,
    5/6/7 ret0 42ea7b, 8 word8 42e9d0,
    9 press 42e57f, 10 drag 42e5c4."""
    idx = ((word0 & 0xFFFF) - 4) & 0xFFFF
    if idx > 6:
        return None
    return ("ret1_noop", "ret0", "ret0", "ret0",
            "word8_42e9d0", "press_42e57f",
            "drag_42e5c4")[idx]


def butthumb_outcome_42e550(word0: int) -> dict:
    """vehButThumb outcome (slice 352):
    ecx=1 (@0x42e562); ret0 cases xor ecx
    @0x42ea7b (ja path shares it); word4
    noop and ALL word8/9/10 internal gates
    ret ecx=1 via 0x42ea7d epilogue/direct
    mov ecx ret paths."""
    c = butthumb_case_42e550(word0)
    return {"case": c, "ret": 0 if (c is None or c == "ret0") else 1}


def butthumb_press_42e57f(block10_byte: int,
                          sarhi_block6: int,
                          sarhi_rect8: int) -> dict:
    """vehButThumb word9 press (slice 352):
    testb $1,block+0x10 clear -> je ret1
    (@0x42e57f-83 je 0x42ea7d); set:
    [0x46640c]=sarhi(block dword+6)
    (@0x42e589-93); word[0x466410]=cx (1)
    (@0x42e59a); FUN_448520(obj -> esp+8);
    [0x466408]=sarhi([esp+8]) (@0x42e5a6-ad);
    FUN_447a7c(obj) ret1 (@0x42e5b2-b4)."""
    if (block10_byte & 1) == 0:
        return {"branch": "ret1_nobit"}
    return {"branch": "press_ret1",
            "store_46640c": sarhi_block6 & 0xFFFFFFFF,
            "store_word_466410": 1,
            "store_466408": sarhi_rect8 & 0xFFFFFFFF}


def butthumb_word8_42e9d0(g_466378_ax: int,
                          g_466388_ax: int,
                          g_466364_ax: int,
                          g_466384_ax: int,
                          g_466368_ax: int) -> dict:
    """vehButThumb word8 (slice 352):
    FUN_447a84(obj) + word[0x466410]:=0
    (@0x42e9d0-de) ALWAYS first; then chain
    FUN_4485d4([466378]) ax!=0 -> FUN_42dfb8
    (@0x42e9d9-ef), [466388] -> FUN_42e094
    (@0x42e9ff-0e), [466364] -> FUN_42e16c
    (@0x42ea1e-2d), [466384] -> FUN_42e248
    (@0x42ea3d-4c), [466368] -> FUN_42e304
    (@0x42ea5c-6b), else ret1 epilogue.
    First nonzero ax wins."""
    gates = [(g_466378_ax, "call_42dfb8"),
             (g_466388_ax, "call_42e094"),
             (g_466364_ax, "call_42e16c"),
             (g_466384_ax, "call_42e248"),
             (g_466368_ax, "call_42e304")]
    for ax, label in gates:
        if (ax & 0xFFFF) != 0:
            return {"branch": label, "pre": "447a84_store0"}
    return {"branch": "ret1_none", "pre": "447a84_store0"}


def butthumb_drag_head_42e5c4(word_466410: int,
                              g_46640c: int,
                              sarhi_block6: int,
                              g_466408_word: int,
                              rect4_sarhi: int,
                              rect8_sarhi: int,
                              rectc_sarhi: int,
                              rect6_full: int,
                              recte_full: int) -> dict:
    """vehButThumb word10 drag head (slice
    352): word[0x466410]==0 -> je ret1
    (@0x42e5c4-cc); esi=[46640c]-sarhi
    (block+6) delta (@0x42e5d2-e2);
    FUN_448520 x2 rects into esp+8 (second
    overwrites, seam) (@0x42e5e6-f4);
    ax=word[466408]-esi &ffff -> word
    [esp+0xa] (@0x42e5f9-601); ax<0 signed
    jge-skip -> :=0 clamp1 (@0x42e606-0d);
    total=sarhi(rect8)+sarhi(rectc);
    total<=sarhi(rect4) signed jle-skip
    else word_a=(rect6_full-recte_full)
    &ffff NO clamp (@0x42e612-37);
    FUN_4484b4(obj, esp+8) (@0x42e63c-42)."""
    if (word_466410 & 0xFFFF) == 0:
        return {"branch": "ret1_skip"}
    delta = _s32(((g_46640c & 0xFFFFFFFF)
                  - (sarhi_block6 & 0xFFFFFFFF)) & 0xFFFFFFFF)
    word_a = ((g_466408_word & 0xFFFF) - delta) & 0xFFFF
    if _s16(word_a) < 0:
        word_a = 0
    if rect8_sarhi + rectc_sarhi > rect4_sarhi:
        word_a = ((rect6_full & 0xFFFFFFFF)
                  - (recte_full & 0xFFFFFFFF)) & 0xFFFF
    return {"branch": "drag_head_ret1", "delta": delta,
            "word_a": word_a}


def butthumb_drag_branch_42e5c4(g_466378_ax: int,
                                g_466388_ax: int,
                                g_466364_ax: int,
                                g_466384_ax: int,
                                g_466368_ax: int,
                                g_466360_ax: int,
                                g_466380_ax: int,
                                g_46635c_ax: int) -> str:
    """vehButThumb word10 branch chain
    (slice 352): after FUN_4484b4, FUN_
    4485d4([466378]) ax!=0 -> A @0x42e647-54
    (je B); [466388] -> B @0x42e6b8-c5 (je C);
    [466364] -> C @0x42e724-31 (je D);
    [466384] -> D @0x42e7a8-b5 (je E);
    [466368] -> E @0x42e844-51 (je F);
    F: [466360] ax!=0 (@0x42e8ad-ba jne) OR
    [466380] ax!=0 (@0x42e8bc-c9 je G) ->
    F @0x42e8cf (ebx=[466360] if its ax!=0
    else [466380], recompute @0x42e8d4-e6);
    G: [46635c] ax!=0 (@0x42e951-5e je ret1)
    -> G @0x42e964. Else none."""
    def nz(v):
        return (v & 0xFFFF) != 0
    if nz(g_466378_ax):
        return "A"
    if nz(g_466388_ax):
        return "B"
    if nz(g_466364_ax):
        return "C"
    if nz(g_466384_ax):
        return "D"
    if nz(g_466368_ax):
        return "E"
    if nz(g_466360_ax) or nz(g_466380_ax):
        return "F"
    if nz(g_46635c_ax):
        return "G"
    return "none"


def butthumb_thumb_div_42e5c4(sarhi8: int,
                              mult: int,
                              sarhi4: int,
                              sarhic: int) -> int:
    """vehButThumb drag thumb quotient
    (slice 352, branches A-G shared shape):
    edx=sarhi(rect8)*mult imul; eax=edx
    sar31; idiv ebx=(sarhi(rect4)-sarhi
    (rectc)) trunc -> store. Mult source:
    A FUN_41757c result, B FUN_41f09c(1),
    C FUN_4269fc(1) (@0x42e675-82 /
    @0x42e6e5-f2 / @0x42e753-62);
    D-G mult=(count-limit) gated by
    drag_store. Divisor 0 faults."""
    return _trunc_div(sarhi8 * mult, sarhi4 - sarhic)


def butthumb_drag_store_42e5c4(count: int,
                               limit: int,
                               sarhi8: int,
                               sarhi4: int,
                               sarhic: int):
    """vehButThumb drag branches D-G store
    gate (slice 352): count=FUN_44e708
    (list head); cmp limit,count jle skip
    (count<=limit signed @0x42e7c5-cb D /
    @0x42e85d-63 E / @0x42e8f6-fc F /
    @0x42e96e-74 G); else quotient =
    sarhi8*(count-limit)/(sarhi4-sarhic)
    stored (D [466348] @0x42e800, E [46633c]
    @0x42e898, F [466340] @0x42e933,
    G [466320] @0x42e9ab). Returns quotient
    or None when skipped."""
    if _s32(count & 0xFFFFFFFF) <= _s32(limit & 0xFFFFFFFF):
        return None
    mult = _s32(count & 0xFFFFFFFF) - _s32(limit & 0xFFFFFFFF)
    return butthumb_thumb_div_42e5c4(sarhi8, mult, sarhi4, sarhic)


def draincall_sites_4423a4() -> list:
    """Drain FUN_4423a4 caller census (slice
    353): E8 rel32 scan of Ei.exe BEGTEXT
    finds exactly 2 call sites: 0x4028de
    (frame-present bracket) and 0x438225
    (loop present). No other callers."""
    return [0x4028DE, 0x438225]


def draincall_frame_4028de(result_405070: int,
                           result_448530: int,
                           global_464340: int) -> dict:
    """Drain caller 1 @0x4028de (slice 353):
    FUN_445994(ebx=lea esp+0x18, edx=0) begin
    (@0x4028b4-ba); ecx=FUN_405070()
    (@0x4028bf-c4); eax=FUN_448530
    ([4661ec] current obj, edx=0)
    (@0x4028c6-cd); ebp=[0x464340]
    (@0x4028d2); drain(eax=ebp [464340]
    value, ebx=ecx 405070 result,
    edx=eax 448530 result) @0x4028d8-de;
    return ignored; FUN_448530([460c9c],
    edx=0, ebx=esp+18) + FUN_445994
    (edx=1) end (@0x4028e3-f8)."""
    return {"eax_global": 0x464340,
            "eax_value": global_464340 & 0xFFFFFFFF,
            "ebx_from_405070": result_405070 & 0xFFFFFFFF,
            "edx_from_448530": result_448530 & 0xFFFFFFFF,
            "bracket": "445994_begin_end"}


def draincall_loop_438225() -> dict:
    """Drain caller 2 @0x438225 (slice 353):
    after FUN_440394() (@0x438211): ebx =
    0x4616e0, edx = 0x4616e4 (addresses,
    not loads) (@0x438216-1b);
    eax=[0x461cbc] surface value
    (@0x438220); drain(eax, ebx, edx)
    (@0x438225); return ignored;
    FUN_445994(eax=0x469010, edx=1)
    (@0x43822a-34); loop continues
    cmpw $0,(%edi) (@0x438239)."""
    return {"eax_global": 0x461CBC, "ebx_addr": 0x4616E0,
            "edx_addr": 0x4616E4,
            "after": "445994(0x469010,1)"}


def sibling_heads_info_41b8f0() -> dict:
    """Sibling master heads init (slice 354):
    FUN_41b8f0 first stores FUN_44ab90
    (edx=0x45c2f0, eax=0x45f3fc) result to
    [0x465550] (@0x41b8f5-909), then FUN_
    44e1a0(head, edx=4) inits 20B flags=4
    heads in order 0x465554, 0x46556c,
    0x46553c, 0x465580 (slice 306 init
    @0x41b90e-940). Head layout {+0 flags,
    +4 elemsize, +8 first, +0xc last,
    +0x10 count} (slice 236)."""
    return {"pre_global": 0x465550,
            "pre_call": ("44ab90", 0x45C2F0, 0x45F3FC),
            "init_order": (0x465554, 0x46556C, 0x46553C, 0x465580),
            "flags": 4,
            "fields": {0x465554: (0x46555C, 0x465560, 0x465564),
                       0x46556C: (0x465574, 0x465578, 0x46557C),
                       0x46553C: (0x465544, 0x465548, 0x46554C),
                       0x465580: (0x465588, 0x46558C, 0x465590)}}


def sibling_init_41ba90(timer_handle: int) -> dict:
    """FUN_41ba90 head-timer init (slice 354):
    eax=0x3e8, edx=0x41c5b4, FUN_443c6c ->
    [0x465568] store (@0x41ba92-b2); null ->
    FUN_44ad44 + ret (@0x41bab3-ba); else
    FUN_41bb50() then xor eax ret 0
    (@0x41babd-c6)."""
    h = timer_handle & 0xFFFFFFFF
    if h == 0:
        return {"store_465568": 0, "branch": "fail_44ad44_ret"}
    return {"store_465568": h, "branch": "call_41bb50_ret0"}


def sibling_teardown_41bac8(gate_465568: int) -> dict:
    """FUN_41bac8 sibling teardown (slice
    354): word[0x45f3f8]=1, eax=[465594]
    FUN_449d6c (@0x41bacb-dc); [465568]!=0
    (32-bit) -> FUN_443d84 + zero
    (@0x41bae1-f4); FUN_44eaac(465580,
    0x41c494), FUN_44eaac(465554, 0x41c494),
    FUN_44eaac(46559c, 0x41df2c)
    (@0x41bafa-22); FUN_44e670(46556c);
    ecx=0x63; FUN_44e670(46553c);
    [4600c0]=ecx (@0x41bb27-40); FUN_41bfd0
    (@0x41bb46)."""
    freed = (gate_465568 & 0xFFFFFFFF) != 0
    return {"free_443d84": freed, "zero_465568": freed,
            "eaac_calls": ((0x465580, 0x41C494),
                           (0x465554, 0x41C494),
                           (0x46559C, 0x41DF2C)),
            "clear_e670": (0x46556C, 0x46553C),
            "store_4600c0": 0x63, "tail": "41bfd0"}


def sibling_cleanup_41bfd0() -> dict:
    """FUN_41bfd0 array cleanup (slice 354):
    FUN_44fa50(eax=0x464ec0, ebx=0x678,
    edx=0), (0x464ce0, 0x1e0, 0),
    (0x465772, 0x2e, 0) (@0x41bfd0-41c000);
    FUN_44e670(0x46556c) (@0x41c005-0a)."""
    return {"memsets": ((0x464EC0, 0x678), (0x464CE0, 0x1E0),
                        (0x465772, 0x2E)),
            "clear_46556c": True}


def sibling53c_bitgate_41c26c(byte_2f: int) -> bool:
    """Sibling bit gate (slice 354): eax =
    [obj+0x24]; testb $2,[eax+0x2f] setne
    al; and $0xff; setne al; xor ah
    (@0x41c253-65; identical chain
    @0x41c52c-3b). ax!=0 iff byte&2."""
    return (byte_2f & 0x2) != 0


def sibling_flow_41c514(word_44: int, byte_2f: int) -> dict:
    """FUN_41c514 sibling flow (slice 354):
    word[obj+0x44]!=0 (u16 cmpw) -> jne
    epilogue ret (@0x41c518-1d -> 0x41c5b1);
    else word[obj+0x44]:=1, bit gate ->
    FUN_44e804(0x46553c, obj) remove
    (@0x41c542-49); tail: FUN_44e2d8
    (0x465580, obj) insert (@0x41c594-9b),
    FUN_44e804(0x465554, obj), FUN_431b4c
    (@0x41c5a0-ac)."""
    if (word_44 & 0xFFFF) != 0:
        return {"branch": "ret_immediate"}
    return {"branch": "flow",
            "remove_46553c": sibling53c_bitgate_41c26c(byte_2f),
            "insert_465580": True, "remove_465554": True,
            "tail": "431b4c"}


def sibling580_destroy_41c4fb() -> dict:
    """FUN_41c4fb destroy tail (slice 354):
    FUN_44e804(0x465580, obj) remove-by-data
    then FUN_44dc8c(obj) free (@0x41c4fb-
    509, after obj+0x14/18/1c releases)."""
    return {"remove_44e804_head": 0x465580, "then_free": "44dc8c"}


def list53c_refresh_41c5b4(entries: list) -> list:
    """FUN_41c5b4 46553c-list refresh (slice
    354): walk first=[0x465544], next node
    +4 (@0x41c5b7-c1, e5-ea). Per data:
    edx=word[data+0x4a] (zero-ext) +
    dword[data+0x32] 32-bit add
    (@0x41c5c3-c9); ecx=word[data+0x46]
    zero-ext; edx>ecx signed (jle skip)
    -> edx=ecx (@0x41c5cc-d6); if
    dword[data+0x32]!=edx: store + FUN_
    42aa6c (@0x41c5d8-e0). entries =
    (data, w4a, d32, w46); returns list of
    (new_d32_signed, refreshed)."""
    out = []
    for _data, w4a, d32, w46 in entries:
        total = _s32((d32 & 0xFFFFFFFF) + (w4a & 0xFFFF))
        cap = w46 & 0xFFFF
        if total > cap:
            total = cap
        refreshed = total != _s32(d32 & 0xFFFFFFFF)
        out.append((total, refreshed))
    return out


def soundlist_rebuild_41bdb4(words: list, record_bits: list,
                             soundvals: list, count: int,
                             node_words: list,
                             insert_oks: list) -> list:
    """FUN_41bdb4 sound-list rebuild (slice
    354): eax=esp local head init edx=4
    (@0x41bdbc-d1); loop ebx=0..0x1c step2,
    ecx step 0x48, while ebx<0x1e signed jl
    (@0x41be50-59) over word table
    [0x465772+ebx] / record byte
    [0x464f06+ecx]. word==0x10 (cmpw jne
    @0x41bddf-e7): edx=FUN_43fa07();
    esi=FUN_44e708(0x46556c) count; idiv
    esi -> idx eax (@0x41bdf2-fe); node =
    FUN_44e7e4(0x46556c, idx); word :=
    word[node] (@0x41be00-0c); FUN_44e5a4
    remove (@0x41be15); continue. elif
    record bit0 set (testb $1 je skip
    @0x41be1c-23): FUN_44e2d8(0x46556c,
    word) insert; ax==0 -> assert FUN_
    44abe0([465550], 0x2710) + EXIT loop
    (@0x41be30-5b); ok -> continue. else
    skip. Actions: ("insert",i,word,ok),
    ("consume",i,idx,new_word),
    ("skip",i); insert-fail appends
    ("assert_fail",i) and breaks. count==0
    on consume appends ("fault_div0",i)
    and breaks (#DE domain, modelled)."""
    actions = []
    si = ni = ii = 0
    for i in range(15):
        w = words[i] & 0xFFFF
        if w == 0x10:
            c = count & 0xFFFFFFFF
            if c == 0:
                actions.append(("fault_div0", i))
                break
            sv = soundvals[si]; si += 1
            idx = _trunc_div(_s32(sv & 0xFFFFFFFF), _s32(c))
            nw = node_words[ni] & 0xFFFF; ni += 1
            actions.append(("consume", i, idx, nw))
            continue
        if (record_bits[i] & 0x1) != 0:
            ok = bool(insert_oks[ii]); ii += 1
            actions.append(("insert", i, w, ok))
            if not ok:
                actions.append(("assert_fail", i))
                break
            continue
        actions.append(("skip", i))
    return actions


def soundinsert_loop_41bf67(limit_word: int,
                            insert_oks: list) -> dict:
    """FUN_41bf67 sound insert loop (slice
    354): esi=0x46556c (@0x41bf60); ebx=0
    (@0x41bf44); loop: edx=[esp+0xc] saved
    word, FUN_44e2d8(esi, edx) insert
    (@0x41bf67-6d); ax==0 -> assert FUN_
    44abe0([465550], 0x2710) + ret
    (@0x41bf72-94); ebx++ (@0x41bf95);
    eax=word[esp] and $0xffff
    (@0x41bf99-9c); cmp eax,ebx jl loop
    signed (@0x41bfa1-a3). Returns
    {inserted, failed_at, exhausted}."""
    lim = _s32(limit_word & 0xFFFF)
    n = 0
    for ok in insert_oks:
        if not (n < lim):
            break
        if not ok:
            return {"inserted": n, "failed_at": n,
                    "exhausted": False}
        n += 1
    return {"inserted": n, "failed_at": None,
            "exhausted": n < lim}


def present_ptr_405070() -> int:
    """FUN_405070 camera-rect ptr (slice 355):
    mov $0x464334,%eax; ret (@0x405070-75).
    Drain caller1 ebx arg (slice 353) is
    this address; [464334] is the camera
    rect source (slice 238)."""
    return 0x464334


def present_flip_next_440394(flip_byte: int) -> int:
    """Page-flip toggle (slice 355): FUN_
    440394 loads byte [0x469094] into ah,
    xor $1,%ah, stores byte back
    (@0x44039a-aa). Returns next byte."""
    return ((flip_byte & 0xFF) ^ 1) & 0xFF


def present_record_offset_445994(mode: int,
                                 flip_dword: int) -> int:
    """FUN_445994 record slot offset (slice
    355): esi=[0x469094] xor ebx(mode);
    imul $0xe; eax=obj+0x86; esi+=eax
    (@0x4459c6-da). offset = (0x86 +
    14*((mode ^ flip) & 0xffffffff)) &
    0xffffffff. With byte flip 0/1 and
    mode 0/1 this selects slot 0x86/0x94."""
    x = (mode ^ flip_dword) & 0xFFFFFFFF
    return (0x86 + 14 * x) & 0xFFFFFFFF


def present_case_445994(head_null: bool, byte_18: int,
                        rec_word_c: int, overlap: bool) -> str:
    """FUN_445994 per-node case (slice 355):
    [47168c]:=0 (@0x4459ac); edi=[471678]
    head null -> ret0 (@0x4459b2-b4 je
    0x445a4c); eax=[edi] obj; testb $0x20,
    obj+0x18 clear -> next (@0x4459ba-c0);
    word[record+0xc]==0 -> next
    (@0x4459dc-e1); FUN_44b2bc overlap ax
    ==0 -> next (@0x4459ec-f4); else pack
    FUN_44add0 + FUN_44b0b0 by record
    sarhi fields then FUN_441208(rec0,
    [461cbc] surface, pack result, pack2)
    (@0x4459f6-445a3c); next=[node+4]
    (@0x445a41-46 loop)."""
    if head_null:
        return "ret0_empty"
    if (byte_18 & 0x20) == 0:
        return "next_skip_flags"
    if (rec_word_c & 0xFFFF) == 0:
        return "next_skip_word"
    if not overlap:
        return "next_skip_overlap"
    return "present_441208"


def present_outcome_445994() -> dict:
    """FUN_445994 outcome (slice 355): the
    only exit is xor eax @0x445a4c, so ret
    is always 0; [0x47168c]:=0 happens
    unconditionally before the walk
    (@0x4459ac)."""
    return {"ret": 0, "zero_47168c": True}


def mapsurface_global_40475b(result_440bb0: int) -> dict:
    """[464340] map-surface global (slice
    355): sole store @0x40475b eax=[res]
    FUN_440bb0 result (loader path);
    eax==0 -> FUN_44ad44 + ret
    (@0x40475b-72). Consumers: drain
    caller1 eax (slice 353), FUN_44284c
    blits @0x4068d8+, attach ebx
    FUN_441974 @0x411135, FUN_42183c edx
    @0x411120, snapshot FUN_443174 eax
    @0x431bcc. VA census 27 imm32 hits."""
    v = result_440bb0 & 0xFFFFFFFF
    return {"store_464340": v, "fail": v == 0}


def present441208_defaults(rectB_edx: int, rectC_ecx: int,
                           nodeA_eax: int) -> dict:
    """FUN_441208 arg defaults (slice 356):
    eax=nodeA saved, edx=rectB saved,
    ebx=surface saved, ecx=rectC->ebp
    (@0x44120e-1a); rectB==0 -> rectB:=eax
    nodeA (@0x44121c-20); rectC==0 ->
    ebp:=0x461d84 static rect (@0x441224-28)."""
    rb = rectB_edx & 0xFFFFFFFF
    if rb == 0:
        rb = nodeA_eax & 0xFFFFFFFF
    rc = rectC_ecx & 0xFFFFFFFF
    if rc == 0:
        rc = 0x461D84
    return {"rectB": rb, "rectC": rc}


def present441208_case(surface_eq_461cbc: bool,
                       surf_bit2: bool, nodeA_bit2: bool,
                       val_nodeA_zero: bool,
                       val_surf_zero: bool) -> dict:
    """FUN_441208 branch case (slice 356):
    surface==[461cbc] -> pack FUN_44b0b0 +
    FUN_442140 then fallthrough
    (@0x441231-6d); surf bit2 (byte+0x18
    &2) AND nodeA bit2 -> vfunc *0x1c call
    (@0x441272-88, call @0x4412f6) ->
    epilogue xor ret0 @0x4414bf; either bit
    clear -> validate: FUN_441164(nodeA)==0
    -> FUN_44ad44 jmp epilogue (@0x4412fe-
    310); FUN_441164(surface)==0 -> FUN_
    440500([nodeA+0x28]) if nonzero +
    FUN_44ad44 ret (@0x44131a-33f); both
    pass -> main rows by nodeA bit2:
    set=bytewise, clear+surf bit2 set=
    aligned, clear+clear=plain (@0x441397,
    @0x4413f0)."""
    steps = []
    if surface_eq_461cbc:
        steps.append("pack44b0b0_call442140")
    if surf_bit2 and nodeA_bit2:
        steps.append("vfunc1c_ret0")
        return {"steps": steps, "branch": "vfunc1c"}
    if val_nodeA_zero:
        steps.append("failA_44ad44")
        return {"steps": steps, "branch": "failA"}
    if val_surf_zero:
        steps.append("failS_440500_44ad44")
        return {"steps": steps, "branch": "failS"}
    if nodeA_bit2:
        branch = "main_rows_bytewise"
    elif surf_bit2:
        branch = "main_rows_aligned"
    else:
        branch = "main_rows_plain"
    steps.append(branch)
    return {"steps": steps, "branch": branch}


def present441208_offsets(rectB_w0_sw: int, rectB_d0_sarhi: int,
                          nodeA_10: int, nodeA_20: int,
                          rectC_w0_sw: int, rectC_d0_sarhi: int,
                          surf_10: int, surf_20: int) -> dict:
    """FUN_441208 main offsets (slice 356):
    src esp+24 = movswl(rectB word0) +
    [nodeA+0x20] + sarhi(rectB dword0)*
    [nodeA+0x10] (@0x441340-69); dst ebp =
    movswl(rectC word0) + [surf+0x20] +
    sarhi(rectC dword0)*[surf+0x10]
    (@0x44136d-86); rows esp+28 =
    sarhi(rectB dword+4) (@0x441389-93).
    32-bit wrapping sums returned signed."""
    src = _s32((rectB_w0_sw + nodeA_20
                + rectB_d0_sarhi * nodeA_10) & 0xFFFFFFFF)
    dst = _s32((rectC_w0_sw + surf_20
                + rectC_d0_sarhi * surf_10) & 0xFFFFFFFF)
    return {"src_off": src, "dst_off": dst}


def present441208_rows(sarhi_rectB_d4: int) -> dict:
    """FUN_441208 row loop count (slice 356):
    rows esp+28 decremented at loop head,
    ==-1 exits to cleanup @0x44149b
    (bytewise @0x4413a6-b1, aligned
    @0x4413fa-406, plain @0x441453-5f).
    copies = rows when rows>=0; rows<0
    never hits -1 on first pass (modelled
    nonterminating)."""
    r = _s32(sarhi_rectB_d4 & 0xFFFFFFFF)
    if r < 0:
        return {"rows": r, "copies": None, "nonterminating": True}
    return {"rows": r, "copies": r, "nonterminating": False}


def present441208_rowcopy(width_sarhi: int,
                          variant: str) -> dict:
    """FUN_441208 per-row copy counts (slice
    356): bytewise dec-loop copies width
    times (@0x4413bf-d4: edx=sarhi(rectB
    +2 dword), dec/cmp-1 loop); plain:
    repnz movsl width>>2 (logical shr on
    32-bit width) + repnz movsb width&3
    (@0x441469-7e); aligned: byte/diword
    mix by dst alignment (@0x441414-37),
    modelled as aligned variant label with
    plain counts for the dwords part."""
    w = _s32(width_sarhi & 0xFFFFFFFF)
    if variant == "bytewise":
        return {"variant": variant, "bytes": w if w >= 0 else None}
    words = (width_sarhi & 0xFFFFFFFF) >> 2
    return {"variant": variant, "words": words,
            "bytes": width_sarhi & 3}


def fulldrain_442140(word_461d88: int,
                     result_4421b0: int) -> dict:
    """FUN_442140 fullscreen drain wrapper
    (slice 357): cmpw $0,[461d88] je call
    (@0x442142-4a); nonzero -> bx=0,
    word[461d88]:=0, eax=0 ret
    (@0x44214c-59); zero -> ebx=[4714b0],
    edx=eax rect, FUN_4421b0, ret eax
    (@0x44215a-6d). Gate reuses slice-297
    dirty_word_gate_461d88."""
    gate = dirty_word_gate_461d88(word_461d88)
    if gate == "clear_skip":
        return {"gate": gate, "surface": None, "ret": 0}
    return {"gate": gate, "surface": 0x4714B0,
            "ret": result_4421b0 & 0xFFFFFFFF}


def fulldrain_sites_442140() -> list:
    """FUN_442140 caller census (slice 357):
    E8 rel32 scan finds 6 sites:
    0x4024d5, 0x420a3d, 0x421bfc, 0x4381ef,
    0x44126d (FUN_441208 fullscreen branch,
    slice 356), 0x44170b."""
    return [0x4024D5, 0x420A3D, 0x421BFC, 0x4381EF,
            0x44126D, 0x44170B]


def fulldrain_alt_442170(result_4421b0: int) -> dict:
    """FUN_442170 alt-surface wrapper (slice
    357): ebx=[4714c4], edx=eax, eax=ebx,
    FUN_4421b0, ret eax (@0x442170-85).
    No word gate. E8 census: zero direct
    callers (function-pointer/dead entry
    UNVERIFIED)."""
    return {"surface": 0x4714C4,
            "ret": result_4421b0 & 0xFFFFFFFF}


def fulldrain_try_442188(result_first: int,
                         result_second: int) -> dict:
    """FUN_442188 try-both wrapper (slice
    357): ebx=eax rect; eax=[4714b0]
    FUN_4421b0; test eax jne ret
    (@0x442188-aa); else eax=[4714c4]
    FUN_4421b0 ret. Full-eax nonzero test.
    Callers (E8 census): 0x4056d7,
    0x405a0b, 0x405b5a, 0x406765, 0x40688a."""
    first = result_first & 0xFFFFFFFF
    if first != 0:
        return {"ret": first, "tried_second": False}
    return {"ret": result_second & 0xFFFFFFFF,
            "tried_second": True}


def release_sites_440500() -> list:
    """FUN_440500 caller census (slice 358):
    E8 rel32 scan finds 32 sites (attach/
    present/drain families @0x4411ba-
    0x443168). Core dispatch modelled
    slice 261 (release_dispatch_440500)."""
    return [0x4411BA, 0x44132F, 0x4414A8, 0x4414BA,
            0x441579, 0x441686, 0x441698, 0x4417CD,
            0x441942, 0x441954, 0x441A7D, 0x441D85,
            0x441D97, 0x441E6B, 0x441F50, 0x441F62,
            0x4424DA, 0x4424FF, 0x4425DE, 0x4425F1,
            0x44269D, 0x4427C1, 0x44283F, 0x442A66,
            0x442B0B, 0x442BB4, 0x442BE8, 0x442C11,
            0x442C60, 0x442C83, 0x442E49, 0x443168]


def release_callshape_440500() -> dict:
    """FUN_440500 call shape (slice 358):
    push ecx, push edx (@0x440500-501);
    push 0; edx=[eax]; push eax
    (@0x440502-506); call *0x80(%edx)
    (@0x440507); pop edx, pop ecx, ret
    (@0x44050d-0f). Stack at call (top
    first): this(eax), 0. ecx/edx preserved."""
    return {"slot": 0x80, "push_order": (0, "this"),
            "preserves": ("ecx", "edx")}


def release_cleanup_441208(nodeA_28: int,
                           surf_28: int) -> dict:
    """FUN_441208 cleanup releases (slice
    358): [nodeA+0x28]!=0 -> FUN_440500
    (@0x44149f-a8); [surf+0x28]!=0 -> FUN_
    440500 (@0x4414b1-ba); then xor eax
    ret0 @0x4414bf. Same nonzero gate in
    failS path [nodeA+0x28] (@0x441326-2f)."""
    return {"release_nodeA28":
            (nodeA_28 & 0xFFFFFFFF) != 0,
            "release_surf28":
            (surf_28 & 0xFFFFFFFF) != 0}


def table4690a0_ptr_440590() -> int:
    """FUN_440590 table accessor (slice 359):
    mov $0x4690a0,%eax; ret (@0x440590-95)."""
    return 0x4690A0


def expand3to4_4405bc(src: bytes, start: int,
                      count: int) -> list:
    """FUN_4405bc 3->4 record expand (slice
    359): ecx=eax start, esi=start+edx
    count, ebx=4*start, eax=3*start+
    0x4690a0, ecx=4*esi end (@0x4405bf-d5);
    signed while edx<ecx (@0x4405de-e0,
    60c): copy src bytes b0,b1,b2 then
    store 1 (@0x4405e2-60a). Iterations =
    count when count>0 else 0. Returns
    list of (b0,b1,b2,1) tuples."""
    out = []
    if count <= 0:
        return out
    for i in range(count):
        j = 3 * start + 3 * i
        out.append((src[j] & 0xFF, src[j + 1] & 0xFF,
                    src[j + 2] & 0xFF, 1))
    return out


def init510_setup_440510() -> dict:
    """FUN_440510 setup prefix (slice 359):
    esi=eax arg; FUN_44fa50(eax=0x4690a0,
    ebx=0x300, edx=0) memset (@0x440514-22);
    eax=0, edx=0x100, FUN_4405bc expand
    (@0x440527-2e)."""
    return {"memset": (0x4690A0, 0x300),
            "expand_call": (0, 0x100)}


def init510_case_440510(slot14_result: int,
                        slot7c_results: list) -> dict:
    """FUN_440510 vfunc case (slice 359):
    eax=[469090] iface; push 0, 0x461d20,
    0x4693a0, 4, eax; call *[vtable+0x14]
    (@0x440533-49); eax!=0 -> push eax,1,
    [4697a0], FUN_44abe0 report
    (@0x44054c-580). ==0 loop @0x44055c:
    ebx=[461d20], eax=[esi] arg vtable,
    push ebx,eax call *[vtable+0x7c]
    (@0x440562-68); ==0x8876021c retry
    (@0x44056b-70); ==0 -> ret ok
    (@0x440572-74 -> 0x440588); other ->
    report FUN_44abe0(eax,1,[4697a0])
    (@0x440576-85)."""
    if (slot14_result & 0xFFFFFFFF) != 0:
        return {"branch": "report_arg", "retries": 0}
    retries = 0
    for r in slot7c_results:
        if (r & 0xFFFFFFFF) == 0x8876021C:
            retries += 1
            continue
        if (r & 0xFFFFFFFF) == 0:
            return {"branch": "ok_ret", "retries": retries}
        return {"branch": "report_err", "retries": retries}
    return {"branch": "retry_exhausted", "retries": retries}


def shutdown_440598(gate_461d20: int) -> dict:
    """FUN_440598 shutdown (slice 359):
    edx=[461d20]!=0 -> push edx, edx=
    [edx], call *[vtable+0x8] (@0x44059b-
    aa); ebx=0, eax=0, [461d20]:=0, ret0
    (@0x4405ad-ba)."""
    called = (gate_461d20 & 0xFFFFFFFF) != 0
    return {"call_slot8": called, "zero_461d20": True,
            "ret": 0}


def init510_sites_440510() -> list:
    """FUN_440510 caller census (slice 360):
    E8 rel32 scan finds exactly 2 sites:
    0x44013e and 0x44029c, both in the
    FUN_4400xx init region."""
    return [0x44013E, 0x44029C]


def init510_arg_440510() -> int:
    """FUN_440510 argument (slice 360):
    both callers load eax=0x469018
    (@0x440139, @0x440292); second caller
    also sets ebx=0x8002 (@0x440297) which
    FUN_440510 preserves unused (esi=eax)."""
    return 0x469018


def table590_sites_440590() -> list:
    """FUN_440590 caller census (slice 360):
    E8 rel32 scan finds exactly 2 sites:
    0x449a95 (result 0x4690a0 left in eax
    as implicit arg downstream @0x449a95-
    9e) and 0x449bd1."""
    return [0x449A95, 0x449BD1]


def shutdown_sites_440598() -> list:
    """FUN_440598 caller census (slice 360):
    exactly 1 E8 site @0x4402ed, immediately
    after FUN_4411c4([461cbc]) in the same
    shutdown sequence (@0x4402e3-ed)."""
    return [0x4402ED]


def expand_sites_4405bc() -> list:
    """FUN_4405bc caller census (slice 360):
    exactly 2 E8 sites: 0x44052e inside
    FUN_440510 with (eax=0, edx=0x100),
    and 0x44065d inside FUN_440614 with
    eax=ebp (saved edx arg passthrough
    @0x44065b-5d)."""
    return [0x44052E, 0x44065D]


def expand614_case_440614(src_is_table: bool,
                          count_A: int, start_B: int,
                          old_min_461d28: int,
                          old_max_461d2c: int) -> dict:
    """FUN_440614 copy+expand+track (slice
    361): esi=eax src, ebp=edx start_B,
    edx=ebx count_A (@0x44061b-1f);
    [esp]=count_A+start_B-1 end
    (@0x440621-25); src==0x4690a0 -> skip
    copy (@0x440628-2e); else copy
    3*count_A bytes src -> 0x4690a0+
    3*start_B (movsl/movsb @0x440630-58);
    FUN_4405bc(eax=start_B, edx=count_A)
    (@0x44065b-5d); [461d24]:=1
    (@0x440662-6d); signed min:
    start_B<[461d28] -> [461d28]:=start_B
    (@0x440667-77); signed max:
    end>[461d2c] -> [461d2c]:=end
    (@0x44067d-88); ret 0."""
    end = _s32((count_A + start_B - 1) & 0xFFFFFFFF)
    new_min = (start_B if _s32(start_B & 0xFFFFFFFF)
               < _s32(old_min_461d28 & 0xFFFFFFFF)
               else old_min_461d28)
    new_max = (end if end > _s32(old_max_461d2c & 0xFFFFFFFF)
               else old_max_461d2c)
    return {"copied_bytes": 0 if src_is_table
            else 3 * count_A,
            "expand": (start_B, count_A),
            "store_461d24": 1,
            "new_min_461d28": new_min & 0xFFFFFFFF,
            "new_max_461d2c": new_max & 0xFFFFFFFF,
            "ret": 0}


def flush698_case_440698(flag_461d24: int,
                         min_461d28: int,
                         max_461d2c: int) -> dict:
    """FUN_440698 flush (slice 361):
    [461d24]==0 (cmpl) -> ret0 skip
    (@0x44069d-a4 je 0x4406eb); else push
    ptr=0x4693a0+4*min, count=max-min+1,
    min, 0, [461d20]; ebx=[iface]
    call *[ebx+0x18] (@0x4406a6-d6); reset
    [461d24]:=0, [461d28]:=0x100,
    [461d2c]:=0 (@0x4406d9-e5); ret0."""
    if (flag_461d24 & 0xFFFFFFFF) == 0:
        return {"branch": "skip_ret0"}
    count = _s32((max_461d2c - min_461d28 + 1) & 0xFFFFFFFF)
    ptr = (0x4693A0 + 4 * (min_461d28 & 0xFFFFFFFF)) & 0xFFFFFFFF
    return {"branch": "call_slot18", "min": min_461d28 & 0xFFFFFFFF,
            "count": count, "ptr": ptr,
            "reset": (0, 0x100, 0)}


def findcopy614_caller_4406f4() -> dict:
    """FUN_4406f4 find-copy caller (slice
    361): FUN_44334c(edx=0x306c6170 'pal0',
    bx=arg dx) (@0x4406fb-70a); null ->
    FUN_44ad44 (@0x440711-15); else
    ebx=0x100, edx=0, eax=find result ->
    FUN_440614(src, count_A=0x100,
    start_B=0) (@0x44071c-26)."""
    return {"find_type": 0x306C6170,
            "copy_args": (0x100, 0)}


def blend4407a0_byte(orig: int, target: int,
                     index_i: int) -> int:
    """FUN_4407a0 byte blend (slice 362):
    edx=(target-orig)*edi; idiv 200
    trunc; result=orig+quotient stored as
    byte (@0x4407e5-817 per channel, edi=
    outer pass index). Returns byte."""
    diff = (target & 0xFF) - (orig & 0xFF)
    q = _trunc_div(diff * index_i, 200)
    return (orig + q) & 0xFF


def fade4407a0_passes() -> dict:
    """FUN_4407a0 loop constants (slice
    362): copies 0x300 table bytes to stack
    (@0x4407ac-c7); outer edi=0..200
    (cmp $0xc8 jle @0x4408b7-bd, inc+443fec
    delay @0x4408ac-b2); inner ebp=0..255
    records (cmp $0x100 jl @0x44088f-95);
    per pass FUN_440614(table,0x100,0)
    (@0x44089b-a7); ret eax=0. At i=200
    blend equals target exactly."""
    return {"outer_passes": 201, "inner_records": 256,
            "divisor": 200, "bytes_copied": 0x300}


def findcopy6f4_full_4406f4(find_null: bool) -> dict:
    """FUN_4406f4 full case (slice 362):
    find 'pal0' null -> FUN_44ad44 ret
    (@0x440711-34); else FUN_440614(src,
    0x100, 0), eax=ecx find result,
    FUN_443540 release, xor eax ret0
    (@0x440726-39)."""
    if find_null:
        return {"branch": "fail_44ad44"}
    return {"branch": "copy_release_ret0",
            "release": "443540", "ret": 0}


def findcopy73c_case_44073c(find_null: bool) -> dict:
    """FUN_44073c sibling case (slice 362):
    find 'pal0' null -> FUN_44ad44 ret
    (@0x44074c-64); else memset table
    0x300 (@0x440766-72), FUN_440614
    (table,0x100,0) (@0x440777-83),
    FUN_4407a0(find buf out1) (@0x440788-
    8c), FUN_443540(ecx), ret0
    (@0x440791-9f)."""
    if find_null:
        return {"branch": "fail_44ad44"}
    return {"branch": "memset_expand_blend_release_ret0",
            "release": "443540", "ret": 0}


def fadezero_4408d4() -> dict:
    """FUN_4408d4 fade-to-zero (slice 362):
    push ebx/edx, sub 0x300, FUN_44fa50
    zero stack buf (@0x4408d4-e5), eax=esp
    FUN_4407a0 (target all zero),
    add esp ret (@0x4408ea-f9)."""
    return {"memset_size": 0x300, "target": "zero_buf",
            "call": "4407a0"}


def delay_deadline_443fec(tick0: int, ms: int) -> int:
    """FUN_443fec deadline (slice 363):
    ebx=eax ms; eax=FUN_444d10() tick;
    edx=tick+ebx wrapping (@0x443fef-f6)."""
    return (tick0 + ms) & 0xFFFFFFFF


def delay_case_443fec(tick0: int, ms: int,
                      ticks: list) -> dict:
    """FUN_443fec delay loop (slice 363):
    if _s32(tick0) >= _s32(deadline) exit
    (@0x443ff9-fb jge); loop: remaining =
    (deadline-tick)&ffffffff; remaining >
    ms unsigned (ja) exit (@0x443ffd-003);
    FUN_443e70 pump; tick=FUN_444d10();
    _s32(tick) < _s32(deadline) loop
    (@0x444005-11). Sibling FUN_444018 is
    identical minus the pump call. ticks =
    successive tick readings after tick0.
    Returns {pumps, branch}."""
    deadline = delay_deadline_443fec(tick0, ms)
    tick = tick0 & 0xFFFFFFFF
    if _s32(tick) >= _s32(deadline):
        return {"pumps": 0, "branch": "done_initial"}
    pumps = 0
    it = iter(ticks)
    while True:
        remaining = (deadline - tick) & 0xFFFFFFFF
        if remaining > (ms & 0xFFFFFFFF):
            return {"pumps": pumps, "branch": "wrap_guard"}
        pumps += 1
        try:
            tick = next(it) & 0xFFFFFFFF
        except StopIteration:
            return {"pumps": pumps, "branch": "ticks_exhausted"}
        if not (_s32(tick) < _s32(deadline)):
            return {"pumps": pumps, "branch": "done"}


def delay_variant_444018() -> dict:
    """FUN_444018 busy-delay (slice 363):
    identical deadline loop @0x444018-3a
    but no FUN_443e70 pump call (direct
    tick re-read @0x444031)."""
    return {"pump": False, "sibling": 0x443FEC}


def release_case_443540(node_null: bool,
                        refcount_word18: int,
                        byte16_bit2: bool) -> dict:
    """FUN_443540 find-node release (slice
    363): edx=eax; ax=(eax!=0) setne
    (@0x443543-4f); word[node+0x18]==0 ->
    ret (@0x443551-58); word-=1 store
    (@0x44355a-5e); !=0 -> ret still-ref
    (@0x443562); ==0: byte[node+0x16]&2
    set -> FUN_44dc8c([node+0xe]) free +
    FUN_44e5a4(head=[node+6]+4-ish eax=
    lea ebx+4, node=[node+0xa]) unlink
    (@0x443564-7b); clear -> orb $1,
    byte[node+0x17] mark (@0x443584)."""
    if node_null:
        return {"branch": "ret_null"}
    rc = refcount_word18 & 0xFFFF
    if rc == 0:
        return {"branch": "ret_zeroref"}
    if rc - 1 != 0:
        return {"branch": "ret_stillref", "new_refcount": rc - 1}
    if byte16_bit2:
        return {"branch": "free_unlink",
                "free": "44dc8c([node+0xe])",
                "unlink": "44e5a4([node+6]+4,[node+0xa])"}
    return {"branch": "mark_byte17"}


def pump_head_443e70(word_461e0e: int,
                      stamp_4715d8: int,
                      tick_first: int,
                      tick_now: int) -> dict:
    """FUN_443e70 pump head (slice 364):
    word[461e0e]!=0 (u16) -> jne pops-ret
    WITHOUT clearing word[47160a]
    (@0x443e76-7e -> 0x443fe3); else
    ebx=1, word[47160a]:=1 (@0x443e84-8f);
    edx=[4715d8]==0 -> [4715d8]:=tick
    (@0x443e89-9f); eax=tick_now;
    unsigned if tick_now < stamp ->
    stamp:=tick_now (@0x443ea4-b5 jae
    skip); delta=(tick_now-stamp)&
    ffffffff ==0 (jbe @0x443ec0-c6) ->
    exit path @0x443fd4; else timer-list
    walk ([4715e8] @0x443ecc)."""
    if (word_461e0e & 0xFFFF) != 0:
        return {"branch": "early_ret", "clear_word": False}
    stamp = stamp_4715d8 & 0xFFFFFFFF
    if stamp == 0:
        stamp = tick_first & 0xFFFFFFFF
    now = tick_now & 0xFFFFFFFF
    if now < stamp:
        stamp = now
    delta = (now - stamp) & 0xFFFFFFFF
    branch = ("exit_clear_delta0" if delta == 0
              else "process_lists")
    return {"branch": branch, "clear_word": True,
            "stamp": stamp, "delta": delta}


def pump_exit_443e70() -> dict:
    """FUN_443e70 exit tail (slice 364):
    esi=0; [4715d8]:=edi last tick;
    word[47160a]:=0 (@0x443fd4-dc); pops
    ret. Reached on delta==0 and after
    list processing (FUN_44e830 call
    @0x443fc5-cf falls through)."""
    return {"store_4715d8": "edi", "clear_word_47160a": True}


def busydelay_sites_444018() -> list:
    """FUN_444018 busy-delay census (slice
    364): E8 rel32 scan finds exactly 2
    sites: 0x401802, 0x4032e1."""
    return [0x401802, 0x4032E1]


def delay_sites_443fec() -> list:
    """FUN_443fec delay census (slice 364):
    exactly 1 E8 site @0x4408b2 (fade
    outer loop, slice 362)."""
    return [0x4408B2]


def pump_sites_443e70() -> list:
    """FUN_443e70 pump census (slice 364):
    exactly 3 E8 sites: 0x4024f5,
    0x43819a, 0x444005 (the delay loop
    pump call, slice 363)."""
    return [0x4024F5, 0x43819A, 0x444005]


def release_sites_summary_443540() -> dict:
    """FUN_443540 release census summary
    (slice 364): E8 rel32 scan finds 57
    sites from 0x402e41 to 0x450784
    (includes s362 sites 0x44072d/
    0x440793). Full list in TRIAGE
    raw scan; endpoints+count modelled."""
    return {"count": 57, "first": 0x402E41,
            "last": 0x450784}


def pump_node_skip_443eda(key_word14: int,
                          key_461e10: int,
                          word10: int) -> object:
    """FUN_443e70 walk skip (slice 365):
    esi=[node+4] next saved, edx=[node]
    data (@0x443eda-dd); ebp=[461e10];
    ax=word[data+0x14] zero-extend cmp
    full ebp je next (@0x443ee1-ed);
    word[data+0x10]!=0 -> next
    (@0x443ef3-f8). Returns skip reason
    or None."""
    if (key_word14 & 0xFFFF) == (key_461e10 & 0xFFFFFFFF):
        return "skip_key"
    if (word10 & 0xFFFF) != 0:
        return "skip_word10"
    return None


def pump_node_remaining_443eda(remaining_d4: int,
                               delta_ecx: int) -> tuple:
    """FUN_443e70 remaining check (slice
    365): eax=[data+4]; cmp delta,eax;
    jae fire (@0x443efe-03 unsigned);
    else [data+4]:=eax-delta next
    (@0x443f05-0c). Returns ("fire",)
    or ("decrement", new_remaining)."""
    rem = remaining_d4 & 0xFFFFFFFF
    d = delta_ecx & 0xFFFFFFFF
    if d >= rem:
        return ("fire",)
    return ("decrement", (rem - d) & 0xFFFFFFFF)


def pump_refire_443f23(period_d0: int,
                       remaining_d4: int,
                       delta_ecx: int,
                       word12: int,
                       word10: int) -> dict:
    """FUN_443e70 refire math (slice 365):
    ebx=delta-[data+4] (@0x443f23-2c);
    word[data+0x12]==0 -> single: ebx<=u
    [data+0] ? store period-ebx : store 0
    (@0x443f28-5e); !=0 loop @0x443f33:
    ebx<=u period -> store period-ebx
    (@0x443f48-4c); word10==1 -> store
    period-ebx wrapping (@0x443f37-48);
    else callback, ebx-=period, repeat
    (@0x443f3e-46). Returns additional
    fires + new remaining [data+4]."""
    period = period_d0 & 0xFFFFFFFF
    ebx = (delta_ecx - remaining_d4) & 0xFFFFFFFF
    if (word12 & 0xFFFF) == 0:
        new = (period - ebx) & 0xFFFFFFFF if ebx <= period else 0
        return {"additional_fires": 0, "new_remaining": new}
    fires = 0
    while True:
        if ebx <= period or (word10 & 0xFFFF) == 1:
            return {"additional_fires": fires,
                    "new_remaining": (period - ebx) & 0xFFFFFFFF}
        fires += 1
        ebx = (ebx - period) & 0xFFFFFFFF


def pump_walk_case_443eda(key_word14: int,
                          key_461e10: int, word10: int,
                          remaining_d4: int,
                          delta_ecx: int,
                          period_d0: int,
                          word12: int,
                          word10_after: int = 0) -> dict:
    """FUN_443e70 per-node walk case (slice
    365): skip checks -> remaining check ->
    fire: callback [data+0xc] vtable+8
    (@0x443f11-14); word10==1 (after fire
    re-read) -> next (@0x443f17-1c);
    period [data+0]==0 -> word10:=1 next
    (@0x443f1e-21 -> 0x443f60); else
    refire math (@0x443f23+); then
    count FUN_44e708(4715e0)==0 -> second
    phase @0x443f7e else next node."""
    skip = pump_node_skip_443eda(key_word14, key_461e10,
                                 word10)
    if skip is not None:
        return {"action": skip}
    rem = pump_node_remaining_443eda(remaining_d4, delta_ecx)
    if rem[0] == "decrement":
        return {"action": "decrement",
                "new_remaining": rem[1]}
    if (word10_after & 0xFFFF) == 1:
        return {"action": "fire_once_word10_1"}
    if (period_d0 & 0xFFFFFFFF) == 0:
        return {"action": "fire_mark_word10_1"}
    rf = pump_refire_443f23(period_d0, remaining_d4,
                            delta_ecx, word12, word10_after)
    return {"action": "fire_refire",
            "additional_fires": rf["additional_fires"],
            "new_remaining": rf["new_remaining"]}


def pump_sweep_443f88(nodes: list) -> list:
    """FUN_443e70 expiry sweep (slice 366):
    edx=[4715e8] first; loop eax=[edx]
    data, cx=word[data+0x10], ebx=[edx+4]
    next SAVED before unlink (@0x443f88-
    8e); cx==1 -> word[data+0x1a]:=0,
    eax=0x4715e0 head, FUN_44e5a4 unlink
    (@0x443f91-a2); edx=next loop
    (@0x443fa7-ab). nodes=(id,word10);
    returns action list."""
    out = []
    for nid, w10 in nodes:
        if (w10 & 0xFFFF) == 1:
            out.append(("unlink_clear1a", nid))
        else:
            out.append(("keep", nid))
    return out


def pump_clear2_443fb8(data_ids: list) -> list:
    """FUN_443e70 second-list clear (slice
    366): eax=[4715fc]; loop edx=[eax]
    data, word[data+0x10]:=0, eax=[eax+4]
    (@0x443fad-c3). Returns clear actions."""
    return [("clear_word10", d) for d in data_ids]


def list_move_all_44e830(src_count: int,
                         dst_count: int) -> dict:
    """FUN_44e830 list splice (slice 366):
    ecx=edx src head, ebx=eax dst head
    (@0x44e834-39); while [src+0x10]!=0:
    take src first, unlink (dec src count
    @0x44e864), append dst tail (inc dst
    count @0x44e896) (@0x44e83f-89d)."""
    src = src_count & 0xFFFFFFFF
    return {"moved": src, "src_after": 0,
            "dst_after": (dst_count + src) & 0xFFFFFFFF}


def pump_phase2_443f7e(first_null: bool,
                       second_null: bool) -> dict:
    """FUN_443e70 phase-2 entry (slice 366):
    [4715e8]==0 -> je clear phase
    (@0x443f7e-86); [4715fc]==0 -> je
    finish (@0x443fad-b4); finish FUN_
    44e830(eax=0x4715e0, edx=0x4715f4)
    (@0x443fc5-cf) then exit tail."""
    return {"sweep": not first_null,
            "clear": not second_null,
            "finish": "44e830(0x4715e0,0x4715f4)"}


def timer_insert_443cb8(delay_ebx: int,
                        in_pump_word: int,
                        node_null: bool) -> dict:
    """FUN_443cb8 timer insert (slice 367):
    ebx==0 -> FUN_44abe0(0x2710,[4715dc])
    report ret0 (@0x443cbf-cc -> 0x443d4b);
    head = word[47160a]!=0 ? 0x4715f4
    (pending) : 0x4715e0 (main) (@0x443cd4-
    eb); FUN_44e3b0(head, edx=0x1c) pool
    insert (@0x443cf0); node==0 -> report
    0x2710 ret0 (@0x443cf7-f9 -> 0x443d3f);
    else fill + ret data ptr."""
    if (delay_ebx & 0xFFFFFFFF) == 0:
        return {"branch": "report2710_ret0"}
    if node_null:
        return {"branch": "report2710_ret0"}
    inp = (in_pump_word & 0xFFFF) != 0
    return {"branch": "inserted",
            "head": 0x4715F4 if inp else 0x4715E0,
            "word10": 2 if inp else 0}


def timer_insert_fields_443cb8(argB_edx: int,
                               argA_eax: int,
                               argC_ebx: int,
                               argD_ecx: int,
                               stack_word: int,
                               cur_word_471608: int,
                               in_pump_word: int) -> dict:
    """FUN_443cb8 node fields (slice 367):
    data=[node]: d0=B(edi) @0x443cfd,
    d4=A(esi) @0x443cff, d8=C(ebx) @0x443d02,
    dc=D(ecx) @0x443d0c; word10 = in_pump?
    2:0 (@0x443d05-23); word1a=0xbaab magic
    (@0x443d1d); dword16=node self-ptr
    (@0x443d27 ebp=node); word12=stack arg
    low16 (@0x443d2a-2e); word14=word
    [471608] (@0x443d32-39)."""
    inp = (in_pump_word & 0xFFFF) != 0
    return {"d0": argB_edx & 0xFFFFFFFF,
            "d4": argA_eax & 0xFFFFFFFF,
            "d8": argC_ebx & 0xFFFFFFFF,
            "dc": argD_ecx & 0xFFFFFFFF,
            "word10": 2 if inp else 0,
            "word1a": 0xBAAB, "word12": stack_word & 0xFFFF,
            "word14": cur_word_471608 & 0xFFFF,
            "d16": "self_node"}


def timer_cancel_443d84(data_null: bool, word10: int,
                        in_pump_word: int) -> dict:
    """FUN_443d84 timer cancel-one (slice
    367): eax==0 -> FUN_44abe0(0x2712,...)
    ret (@0x443d86-96); word10==2 ->
    word1a:=0, FUN_44e5a4(head 4715f4,
    node=[data+0x16]) (@0x443da1-b6);
    elif word[47160a]!=0 -> word10:=1
    ret0 defer (@0x443db8-cc); else
    word1a:=0, FUN_44e5a4(4715e0, node)
    (@0x443dcf-dd)."""
    if data_null:
        return {"branch": "report2712_ret"}
    if (word10 & 0xFFFF) == 2:
        return {"branch": "unlink_pend_clear1a",
                "head": 0x4715F4}
    if (in_pump_word & 0xFFFF) != 0:
        return {"branch": "defer_word10_1"}
    return {"branch": "unlink_main_clear1a",
            "head": 0x4715E0}


def timer_cancel_key_443de8(nodes_main: list,
                            nodes_pend: list,
                            key_cx: int,
                            in_pump_word: int) -> list:
    """FUN_443de8 cancel-by-key (slice 367):
    main loop [4715e8]: word14==key_cx
    (cmp si,cx @0x443dfb-05); in_pump!=0 ->
    word10:=1 next (@0x443e07-19); else
    word1a:=0 + FUN_44e5a4(4715e0)
    (@0x443e1b-24); pend loop [4715fc]:
    match -> word1a:=0 + FUN_44e5a4(4715f4)
    (@0x443e39-52). nodes=(id,word14)."""
    out = []
    inp = (in_pump_word & 0xFFFF) != 0
    for nid, w14 in nodes_main:
        if (w14 & 0xFFFF) != (key_cx & 0xFFFF):
            out.append(("keep", nid))
        elif inp:
            out.append(("defer_word10_1", nid))
        else:
            out.append(("unlink_main_clear1a", nid))
    for nid, w14 in nodes_pend:
        if (w14 & 0xFFFF) == (key_cx & 0xFFFF):
            out.append(("unlink_pend_clear1a", nid))
        else:
            out.append(("keep", nid))
    return out


def timer_cancel_all_443d5c(main_count: int,
                            pend_count: int) -> dict:
    """FUN_443d5c cancel-all (slice 367):
    loop [4715e8] first re-read each iter,
    FUN_443d84(data) until null
    (@0x443d5c-6c); loop [4715fc] same
    (@0x443d6e-82); ret via 0x443cb6."""
    return {"cancel_main": main_count & 0xFFFFFFFF,
            "cancel_pend": pend_count & 0xFFFFFFFF}


def timer_insert_sites_443cb8() -> list:
    """FUN_443cb8 caller census (slice 368):
    E8 rel32 scan finds exactly 4 sites,
    all in wrapper thunks: 0x443c65,
    0x443c80, 0x443c93, 0x443cb0."""
    return [0x443C65, 0x443C80, 0x443C93, 0x443CB0]


def timer_insert_wrapper_443c5c() -> dict:
    """FUN_443c5c wrapper (slice 368):
    push ecx preserved; push 0 stackword;
    ecx=ebx, ebx=edx, edx=0 (@0x443c5c-65).
    Insert args: A=eax, B=0, C=edx_orig
    (now ebx delay), D=ebx_orig (now ecx),
    stackword=0."""
    return {"argA": "eax", "argB_const": 0,
            "argC_from": "edx", "argD_from": "ebx",
            "stackword": 0}


def timer_insert_wrapper_443c6c(eax: int) -> dict:
    """FUN_443c6c wrapper (slice 368):
    push 0; ecx=ebx, ebx=edx; edx = eax!=0
    ? eax : 1 (@0x443c6c-80). Insert B =
    eax-or-1, A=eax also. (Used by timer
    init @0x41baa2 with edx=cb 0x41c5b4.)"""
    a = eax & 0xFFFFFFFF
    return {"argB": a if a != 0 else 1,
            "stackword": 0}


def timer_insert_wrapper_443c88(edx: int) -> dict:
    """FUN_443c88 wrapper (slice 368):
    push 0; edx = edx!=0 ? edx : 1
    (@0x443c88-93); eax/ecx/ebx passthrough
    to FUN_443cb8 (A=eax,B=edx,C=ebx,D=ecx)."""
    d = edx & 0xFFFFFFFF
    return {"argB": d if d != 0 else 1,
            "stackword": 0, "passthrough": True}


def timer_cancelkey_sites_443de8() -> list:
    """FUN_443de8 caller census (slice 368):
    exactly 2 E8 sites @0x402245,
    0x40224f with eax keys 1 then 2
    (@0x402240-4f), followed by FUN_
    444120(0)."""
    return [0x402245, 0x40224F]


def timer_cancelkey_keys_402245() -> list:
    """FUN_443de8 keys at caller (slice
    368): eax=1 @0x402240 then eax=2
    @0x40224a before the two calls."""
    return [1, 2]


def timer_cancel_sites_summary_443d84() -> dict:
    """FUN_443d84 caller census summary
    (slice 368): E8 rel32 scan finds 103
    sites from 0x402992 to 0x449d87
    (includes cancel-all internal sites
    0x443d67/0x443d7d)."""
    return {"count": 103, "first": 0x402992,
            "last": 0x449D87}


def timer_cancelall_sites_443d5c() -> list:
    """FUN_443d5c caller census (slice 368):
    zero E8 callers found (entry via
    pointer/other UNVERIFIED)."""
    return []


def unit_nth_417540(index_eax: int, key_edx: int,
                    entries: list) -> int:
    """FUN_417540 nth-unit lookup (slice 369):
    walk list first=[4644d4] (@0x417552);
    per data: word[data+0x74]==key16 (cmp
    %si jne @0x417554-58) and word[data+
    0x11a]!=0 (@0x41755a-62) qualify:
    ecx=data; ebx==0 -> return ecx
    (@0x417564-74); else ebx-- (@0x41756a).
    Exhaust -> return ecx last (@0x417572).
    entries=(data,w74,w11a)."""
    ebx = index_eax & 0xFFFFFFFF
    ecx = 0
    for data, w74, w11a in entries:
        if (w74 & 0xFFFF) != (key_edx & 0xFFFF):
            continue
        if (w11a & 0xFFFF) == 0:
            continue
        ecx = data & 0xFFFFFFFF
        if ebx == 0:
            return ecx
        ebx = (ebx - 1) & 0xFFFFFFFF
    return ecx


def unit_count_key_41757c(key_eax: int,
                          entries: list) -> int:
    """FUN_41757c key count (slice 369):
    walk [4644d4] (@0x417582); per data:
    si==2 (cmp $2,%si je @0x417590-94)
    skip fn test; else ax=FUN_41728c(data)
    cmp %si jne next (@0x417598-a0);
    word[data+0x11a]!=0 -> ecx++
    (@0x4175a2-ac). entries=(data,
    fn_ax,w11a). Returns count."""
    si = key_eax & 0xFFFF
    n = 0
    for _data, fn_ax, w11a in entries:
        if si != 2 and (fn_ax & 0xFFFF) != si:
            continue
        if (w11a & 0xFFFF) != 0:
            n += 1
    return n


def unit_index_41f024(ptr_eax: int,
                      entries: list) -> int:
    """FUN_41f024 unit index (slice 369):
    eax==0 or list [46555c]==0 -> -1
    (@0x41f02b-36 je 0x41f05a mov -1);
    walk: word30==0 skip, word42!=0 skip
    (@0x41f03a-46); data==ptr -> return
    ebx index (@0x41f048-51); else ebx++
    (@0x41f052). entries=(data,w30,w42)."""
    if (ptr_eax & 0xFFFFFFFF) == 0:
        return -1
    idx = 0
    for data, w30, w42 in entries:
        if (w30 & 0xFFFF) == 0:
            continue
        if (w42 & 0xFFFF) != 0:
            continue
        if (data & 0xFFFFFFFF) == (ptr_eax & 0xFFFFFFFF):
            return idx
        idx += 1
    return -1


def list_index_426958(target_eax: int, mode_edx: int,
                      entries: list) -> int:
    """FUN_426958 list index (slice 369):
    eax==0 -> -1 early (@0x426962-64 je
    0x4269a0); fnptr = dx!=0 ? 0x426920 :
    0x4268f0 (@0x426966-72); walk [465dc0]
    (@0x426977-84): ax=call fn(data);
    ax==0 -> next NO inc (@0x42698b-8e);
    data==target -> return ecx (@0x426990-
    96); else ecx++ (@0x426998); exhaust
    -1 (@0x4269a0). entries=(data,fn_ax)."""
    if (target_eax & 0xFFFFFFFF) == 0:
        return -1
    ecx = 0
    for data, fn_ax in entries:
        if (fn_ax & 0xFFFF) == 0:
            continue
        if (data & 0xFFFFFFFF) == (target_eax & 0xFFFFFFFF):
            return ecx
        ecx += 1
    return -1


def list_count_4269fc(arg_eax: int, mode_edx: int,
                      entries: list) -> int:
    """FUN_4269fc list count (slice 369):
    walk [465dc0] (@0x426a07-0f); flag =
    word[data+0x62] in {0x20,0x21}
    (@0x426a15-25); counted (no inc) iff
    flag && (mode&ffff)==0 (@0x426a2e-36),
    else counted iff (arg&ffff)!=0 &&
    word[data+0x104]==0 (@0x426a38-47) or
    word[data+0x64]==0x2a (@0x426a49-51);
    otherwise ecx++ (@0x426a50). Returns
    ecx (non-counted count). entries=
    (data,w62,w64,w104)."""
    ecx = 0
    arg16 = arg_eax & 0xFFFF
    mode16 = mode_edx & 0xFFFF
    for _d, w62, w64, w104 in entries:
        flag = (w62 & 0xFFFF) in (0x20, 0x21)
        if flag and mode16 == 0:
            continue
        if arg16 != 0 and (w104 & 0xFFFF) == 0:
            continue
        if (w64 & 0xFFFF) == 0x2A:
            continue
        ecx += 1
    return ecx


def adhoc_gate_42ad10(g_460c9c: int,
                      g_460cac: int,
                      result_426958: int) -> dict:
    """FUN_42ad10 head gates (slice 369):
    [460c9c]==0 (cmpl je @0x42ad2a-31) ->
    ret 0x42b219; [460cac]==-1 (cmpl je
    @0x42ad37-3e) -> ret; FUN_426958(eax=0,
    dx=word[4663a0]) result != [460cac]
    (cmp jne @0x42ad44-58) -> ret; else
    body UNVERIFIED."""
    if (g_460c9c & 0xFFFFFFFF) == 0:
        return {"branch": "ret_gate460c9c"}
    if (g_460cac & 0xFFFFFFFF) == 0xFFFFFFFF:
        return {"branch": "ret_gate460cac"}
    if (result_426958 & 0xFFFFFFFF) != (g_460cac & 0xFFFFFFFF):
        return {"branch": "ret_index_mismatch"}
    return {"branch": "proceed_body"}


def unit_key74_41728c(word74: int) -> int:
    """FUN_41728c unit key (slice 370):
    mov 0x74(%eax),%ax; ret (@0x41728c-90).
    Zero-extended word at unit+0x74."""
    return word74 & 0xFFFF


def unit_list_head_417294() -> int:
    """FUN_417294 list head accessor (slice
    370): mov $0x4644cc,%eax; ret
    (@0x417294-99). Head struct whose first
    field [4644d4] walks in slice 369."""
    return 0x4644CC


def list_pred_4268f0(w104: int, w64: int,
                     w62: int) -> int:
    """FUN_4268f0 predicate (slice 370):
    word[data+0x104]==0 -> 0 (@0x4268f1-f9);
    word[data+0x64]==0x2a -> 0 (@0x4268fb-
    900); word[data+0x62] in {0x20,0x21}
    -> 0 (@0x426902-10); else 1
    (@0x426912). ecx preserved."""
    if (w104 & 0xFFFF) == 0:
        return 0
    if (w64 & 0xFFFF) == 0x2A:
        return 0
    if (w62 & 0xFFFF) in (0x20, 0x21):
        return 0
    return 1


def list_pred_426920(w104: int, w64: int) -> int:
    """FUN_426920 predicate (slice 370):
    word[data+0x104]==0 -> 0 (@0x426920-28);
    word[data+0x64]==0x2a -> 0 (@0x42692a-
    2f); else 1 (@0x426931). No word62
    check (differs from 4268f0)."""
    if (w104 & 0xFFFF) == 0:
        return 0
    if (w64 & 0xFFFF) == 0x2A:
        return 0
    return 1


def list_pred_42693c(w62: int) -> int:
    """FUN_42693c predicate (slice 370):
    word[data+0x62] in {0x20,0x21} -> 1
    (@0x42693d-52); else 0 (@0x426954).
    edx preserved (push/pop)."""
    return 1 if (w62 & 0xFFFF) in (0x20, 0x21) else 0


def list_index_fn_select_426958(mode_dx: int) -> int:
    """FUN_426958 fnptr select (slice 370,
    restated from s369): dx!=0 -> 0x426920
    else 0x4268f0 (@0x426966-72)."""
    return 0x426920 if (mode_dx & 0xFFFF) != 0 else 0x4268F0


def unit_walk_call_41729c(key_bx: int,
                          entries: list) -> list:
    """FUN_41729c unit walker (slice 371):
    ebx=key, [esp]=edx fnptr (@0x41729c-a2);
    walk first=[4644d4] (@0x4172a5-af):
    bx==2 (cmp $2,%bx je @0x4172b1-b5)
    call fnptr directly; else
    word[data+0x74]==bx (cmp jne next
    @0x4172b7-bb) call. fn args eax=data,
    edx=node (@0x4172bd). Returns called
    data ptrs in order. entries=(data,w74)."""
    out = []
    kb = key_bx & 0xFFFF
    for data, w74 in entries:
        if kb == 2 or (w74 & 0xFFFF) == kb:
            out.append(data & 0xFFFFFFFF)
    return out


def unit_walk_call_arg_4172cc(key_eax: int,
                              entries: list) -> list:
    """FUN_4172cc unit walker+arg (slice
    371): ecx=eax key, [esp]=edx fnptr,
    esi=ebx arg (@0x4172cc-d6); walk
    [4644d4]: cx==2 (cmp $2,%cx je
    @0x4172e4-e8) call; else word74==cx
    (cmp jne next @0x4172ea-ee) call.
    fn args eax=data, edx=esi arg
    (@0x4172f0-f2). Same selection as
    41729c; returns called data ptrs."""
    out = []
    kc = key_eax & 0xFFFF
    for data, w74 in entries:
        if kc == 2 or (w74 & 0xFFFF) == kc:
            out.append(data & 0xFFFFFFFF)
    return out


def unit_findfirst_417304(entries: list) -> dict:
    """FUN_417304 find-first (slice 371):
    esi=eax arg; [4644c0]:=eax,
    [4644c4]:=0 (@0x417308-17); walk
    [4644d4]: word[data+0x74]==0
    (cmpw jne next @0x417323-28) and
    FUN_416cd4(data) ax!=0 (@0x41732e-36)
    -> [4644c4]:=[node+4], return data
    (@0x417338-46); exhaust ret 0
    (@0x41734e). entries=(data,w74,
    mask_ax,next_id)."""
    for data, w74, mask_ax, next_id in entries:
        if (w74 & 0xFFFF) != 0:
            continue
        if (mask_ax & 0xFFFF) == 0:
            continue
        return {"found": data & 0xFFFFFFFF,
                "store_4644c4": next_id & 0xFFFFFFFF}
    return {"found": 0, "store_4644c4": 0}


def cursor_next_417358(entries: list) -> dict:
    """FUN_417358 cursor-next (slice 372):
    ebx=[4644c4] cursor null -> ret-path
    @0x417395 ([4644c4]:=0 ret0)
    (@0x41735b-63); loop ecx=data:
    word74!=0 -> next (@0x417365-6c);
    edx=[4644c0] mask-arg, eax=data,
    FUN_416cd4 ax==0 -> next
    (@0x41736e-7e); else [4644c4]:=
    [node+4], return data (@0x417380-8d);
    exhaust -> @0x417395 zero+ret0.
    entries=(data,w74,mask_ax,next_id)
    from cursor onward."""
    for data, w74, mask_ax, next_id in entries:
        if (w74 & 0xFFFF) != 0:
            continue
        if (mask_ax & 0xFFFF) == 0:
            continue
        return {"found": data & 0xFFFFFFFF,
                "store_4644c4": next_id & 0xFFFFFFFF}
    return {"found": 0, "store_4644c4": 0}


def bestmatch_4173a4(entries: list) -> dict:
    """FUN_4173a4 best-match (slice 372):
    edi=eax arg; ebp=0x7fffffff best,
    [esp]=0 (@0x4173ad-c1); walk [4644d4]:
    word[data+0x104]==0 skip (@0x4173c5-cd);
    FUN_415430(data) ax==0 skip
    (@0x4173d1-d9); edx=FUN_41c9b4(edi);
    eax=FUN_40f850(data+0xf6, edx)
    (@0x4173db-ec); unsigned cmp eax,ebp
    jae skip (@0x4173f1-f3); else [esp]=
    data, ebp=eax (@0x4173f5-f8). Return
    [esp] best (@0x417401). entries=
    (data,w104,gate_ax,score)."""
    best = 0x7FFFFFFF
    who = 0
    for data, w104, gate_ax, score in entries:
        if (w104 & 0xFFFF) == 0:
            continue
        if (gate_ax & 0xFFFF) == 0:
            continue
        s = score & 0xFFFFFFFF
        if s >= best:
            continue
        best = s
        who = data & 0xFFFFFFFF
    return {"best_data": who, "best_score": best}


def unit_gate_415430(d_e6: int, d_d6: int,
                     mask400_ax: int, q3e9_ax: int,
                     q3e8_ax: int) -> dict:
    """FUN_415430 unit gate (slice 373):
    dword[unit+0xe6]<=0 signed (cmpl/setle
    @0x415434-43) -> ret0; dword[unit+0xd6]
    !=0 -> ret0 (@0x415445-4c); FUN_416cd4
    (unit,edx=0x400) ax==0 -> ret0
    (@0x41544e-5d); FUN_418ccc(unit,0x3e9)
    ax!=0 -> ret0 (@0x41545f-6e);
    FUN_418ccc(unit,0x3e8) ax!=0 -> ret0
    (@0x415470-7f); else ret1
    (@0x415481)."""
    if _s32(d_e6 & 0xFFFFFFFF) <= 0:
        return {"ret": 0, "branch": "fail_e6_le0"}
    if (d_d6 & 0xFFFFFFFF) != 0:
        return {"ret": 0, "branch": "fail_d6_nonzero"}
    if (mask400_ax & 0xFFFF) == 0:
        return {"ret": 0, "branch": "fail_mask400"}
    if (q3e9_ax & 0xFFFF) != 0:
        return {"ret": 0, "branch": "fail_q3e9"}
    if (q3e8_ax & 0xFFFF) != 0:
        return {"ret": 0, "branch": "fail_q3e8"}
    return {"ret": 1, "branch": "pass"}


def point_getter_41c9b4(field20_ptr: int,
                        result_415978: int) -> dict:
    """FUN_41c9b4 point getter (slice 373):
    edx=[eax+0x20]; !=0 -> eax=edx,
    FUN_415978(eax) ret (@0x41c9b4-c4);
    ==0 -> eax+=0x10 ret own point
    (@0x41c9c5-c9)."""
    if (field20_ptr & 0xFFFFFFFF) != 0:
        return {"branch": "via415978",
                "ret": result_415978 & 0xFFFFFFFF}
    return {"branch": "own_plus10", "offset": 0x10}


def query418ccc_params(kind_edx: int) -> dict:
    """FUN_418ccc params (slice 374):
    ecx=edx, edi=0, esi=0x7fffffff,
    [esp]=0 (@0x418cd3-dc); kind==0x3e8:
    edi=1, ecx=0xb (@0x418cdf-ec);
    kind==0x3e9: ecx=0xb, esi=7,
    [esp]=1 (@0x418cf3-418d0a); else
    ecx=kind unchanged (@0x418d0d walk
    [unit+0x174] list)."""
    k = kind_edx & 0xFFFFFFFF
    if k == 0x3E8:
        return {"ecx": 0xB, "esi": 0x7FFFFFFF,
                "edi_flag": 1, "mode_word": 0}
    if k == 0x3E9:
        return {"ecx": 0xB, "esi": 7,
                "edi_flag": 0, "mode_word": 1}
    return {"ecx": k, "esi": 0x7FFFFFFF,
            "edi_flag": 0, "mode_word": 0}


def query418ccc_case(kind_edx: int,
                     entries: list) -> dict:
    """FUN_418ccc walk (slice 374):
    eax=[unit+0x174] null -> ret0
    (@0x418d0d-15); per data edx=[node]:
    bx=word[data+0]; bx==ecx je match
    (@0x418d1b-20); cmp bx,esi jne next
    (@0x418d22-24). Match @0x418d26:
    edi!=0 (kind 3e8): dword[data+2]==3
    -> ret1 else next (@0x418d2b-31);
    edi==0: mode_word==0 -> ret1 else
    next (@0x418d38-44) — kind 0x3e9 sets
    mode 1 so it NEVER returns 1.
    Exhaust -> ret0 (@0x418d4d).
    entries=(data,w0,d2)."""
    p = query418ccc_params(kind_edx)
    for i, (_d, w0, d2) in enumerate(entries):
        bx = w0 & 0xFFFF
        if bx == p["ecx"] or bx == p["esi"]:
            if p["edi_flag"] != 0:
                if (d2 & 0xFFFFFFFF) == 3:
                    return {"ret": 1, "matched": i}
                continue
            if p["mode_word"] == 0:
                return {"ret": 1, "matched": i}
            continue
    return {"ret": 0, "matched": None}


def point_resolve_415978(obj_ptr: int) -> int:
    """FUN_415978 point resolver (slice 375):
    add $0xf6,%eax; ret (@0x415978-7d).
    Point field lives at obj+0xf6 (same
    offset best-match scores from, s372)."""
    return (obj_ptr + 0xF6) & 0xFFFFFFFF


def getter_point_41c9b4(obj_ptr: int,
                        field20_ptr: int) -> dict:
    """FUN_41c9b4 composed point (slice 375):
    [obj+0x20]!=0 -> FUN_415978(field20)
    = field20+0xf6 (@0x41c9b4-c4 via slice
    373); else obj+0x10 (@0x41c9c5-c9)."""
    f = field20_ptr & 0xFFFFFFFF
    if f != 0:
        return {"branch": "via415978",
                "point": (f + 0xF6) & 0xFFFFFFFF}
    return {"branch": "own_plus10",
            "point": (obj_ptr + 0x10) & 0xFFFFFFFF}


def wide_cat_42ad92(a_units: list,
                    b_units: list) -> list:
    """FUN_42ad10 wide append (slice 376):
    FUN_425fec(argobj) wide str copied
    byte-pair loop into buf ebp+0x7e until
    zero byte (@0x42ad8b-ab); static
    0x45c6b8 appended at buf end (scas to
    NUL, dec edi @0x42adb1-d5). Units are
    u16 values; b supplies terminator."""
    a = list(a_units)
    if a and a[-1] == 0:
        a = a[:-1]
    return a + list(b_units)


def adhoc_bodycase_42ad10(ax_4231e4: int,
                          ax_4231cc: int) -> str:
    """FUN_42ad10 format branch select
    (slice 376): FUN_4231e4(obj) ax!=0 ->
    formatA @0x42ade6 (je 0x42ae43 skip
    @0x42ade1-e4); else FUN_4231cc(obj)
    ax!=0 -> formatB @0x42ae53 (je
    0x42ae84 skip @0x42ae4e-51)."""
    if (ax_4231e4 & 0xFFFF) != 0:
        return "formatA"
    if (ax_4231cc & 0xFFFF) != 0:
        return "formatB"
    return "skip_both"


def adhoc_branchA_42ad10(strlen_bytes: int,
                         ax_426b18: int) -> dict:
    """FUN_42ad10 formatA args (slice 376):
    ecx=strlen(buf) bytes via scasb
    (@0x42ade9-f2); ebx=0x100;
    FUN_426b18(obj) @0x42adfe; ebx-=ecx
    remaining (@0x42ae03); eax = (ax==0)
    sete + 0x7d3, &0xffff format id
    (@0x42ae05-1b); FUN_402f98(fmt,...)
    then FUN_44de30(result, buf+len)
    (@0x42ae20-39); jmp 0x42ae84."""
    fmt = (((1 if (ax_426b18 & 0xFFFF) == 0 else 0)
            + 0x7D3) & 0xFFFF)
    return {"fmt_id": fmt,
            "remaining": (0x100 - strlen_bytes) & 0xFFFFFFFF}


def adhoc_branchB_42ad10(strlen_bytes: int,
                         ax_4231cc: int) -> dict:
    """FUN_42ad10 formatB args (slice 376):
    ax==0 -> skip to 0x42ae84 (@0x42ae51);
    else ebx=0x100-strlen, edx=buf+strlen,
    FUN_424be0(obj, edx, ebx) (@0x42ae53-
    7f: two scasb strlen passes)."""
    if (ax_4231cc & 0xFFFF) == 0:
        return {"branch": "skip"}
    return {"branch": "call424be0",
            "remaining": (0x100 - strlen_bytes) & 0xFFFFFFFF,
            "end_offset": strlen_bytes & 0xFFFFFFFF}


def adhoc_tailcase_42ad10(ax_426ae8: int,
                          ax_4231c0: int,
                          eax_4256dc: int) -> dict:
    """FUN_42ad10 tail cases (slice 377):
    append static 0x45c6b8 again
    (@0x42ae84-ad); FUN_426ae8(obj)
    ax==0 -> je 0x42af18 skip formatC
    (@0x42aeb4-bc); else formatC fmt
    0x7d5 FUN_402f98 + append again
    (@0x42aebe-42af17); FUN_4231c0(obj)
    ax!=0 -> jne apply-exit @0x42b1f3
    (@0x42af18-26); else formatD fmt
    0x7d0 (@0x42af2c-57); FUN_4256dc(obj)
    eax==-1 (full cmp jne @0x42af67-6a)
    -> formatE pattern @0x42af6c else
    skip to @0x42afc8."""
    steps = ["append_static_45c6b8"]
    if (ax_426ae8 & 0xFFFF) != 0:
        steps.append("formatC_7d5")
    if (ax_4231c0 & 0xFFFF) != 0:
        steps.append("apply161_exit")
        return {"steps": steps, "branch": "apply161_exit"}
    steps.append("formatD_7d0")
    if (eax_4256dc & 0xFFFFFFFF) == 0xFFFFFFFF:
        steps.append("formatE")
        return {"steps": steps, "branch": "formatE"}
    steps.append("skip_formatE")
    return {"steps": steps, "branch": "formatD_done"}


def adhoc_apply_42ad10() -> dict:
    """FUN_42ad10 apply tail (slice 377):
    push buf, edx=0x161, eax=[466364]
    FUN_4482b4 find (@0x42b1f3-201);
    push result FUN_4482e8 apply
    (@0x42b206-0c); [466364] FUN_447e64
    (@0x42b20f-14); epilogue @0x42b219."""
    return {"find_id": 0x161, "target_global": 0x466364,
            "apply": "4482e8", "tail": "447e64"}


def adhoc_formatE_case_42afe9(r_4232e0: int) -> str:
    """FUN_42ad10 formatE/F/G select (slice
    378): FUN_4232e0(obj) stored [ebp+0x27e]
    (@0x42afe9-f4); !=0 (full test jne
    @0x42affa-fc) -> formatG @0x42b03b
    (fmt 0x7db + append 0x45c6c0 +
    FUN_4162ec append @0x42b03b-0c6);
    ==0 -> formatF fmt 0x7d2 @0x42affe-
    42b031 then jmp converge 0x42b1d1."""
    return ("formatG_7db" if (r_4232e0 & 0xFFFFFFFF) != 0
            else "formatF_7d2")


def adhoc_formatG_step_42b0f1(found_417304: int,
                              mask800_ax: int,
                              counter_ebx: int) -> dict:
    """FUN_42ad10 formatG loop step (slice
    378): edi=FUN_417304(r) @0x42b0f1-f9;
    ==0 -> je loopend @0x42b195
    (@0x42b100-02); FUN_416cd4(edi,
    edx=0x800) ax==0 -> je cursor-next
    @0x42b186 (@0x42b108-17); else append
    name FUN_44de30 (416d08 result +
    str by ebx!=0 ? 0x45c6c8 : 0x45c698 +
    0x45c6cc @0x42b119-4f); eax=ebx,
    ebx++; _s32(eax)<3 jl cursor-next
    (@0x42b152-58); else append static
    0x45c6d4 -> loopend (@0x42b15a-84)."""
    if (found_417304 & 0xFFFFFFFF) == 0:
        return {"branch": "exit_loopend",
                "counter_after": counter_ebx}
    if (mask800_ax & 0xFFFF) == 0:
        return {"branch": "next_cursor",
                "counter_after": counter_ebx}
    if _s32(counter_ebx & 0xFFFFFFFF) < 3:
        return {"branch": "append_name_loop_cursor",
                "counter_after": (counter_ebx + 1) & 0xFFFFFFFF}
    return {"branch": "append_name_static_d4_exit",
            "counter_after": (counter_ebx + 1) & 0xFFFFFFFF}


def adhoc_loopend_42b195(counter_ebx: int) -> str:
    """FUN_42ad10 loop end (slice 378):
    ebx(counter)==0 -> formatH fmt 0x7dc
    via FUN_402f98 (@0x42b195-42b1c4);
    else append static converge
    (@0x42b1c9-42b1f2) then apply."""
    return ("formatH_7dc" if (counter_ebx & 0xFFFFFFFF) == 0
            else "append_static_converge")


def wide_strings_45c6b8() -> dict:
    """Static strings @0x45c6b8+ (slice 379):
    u16 units read via pe_va_to_offset at
    each VA used by FUN_42ad10 appends:
    45c698 empty, 45c6b8 newline,
    45c6bc format-like, 45c6c0 space,
    45c6c4/c8/cc/d4 fragments (units as
    stored; appends copy byte-pairs)."""
    return {0x45C698: [0],
            0x45C6B8: [10, 0],
            0x45C6BC: [25637, 10, 32, 0],
            0x45C6C0: [32, 0],
            0x45C6C4: [10272, 0],
            0x45C6C8: [8236, 0],
            0x45C6CC: [29477, 29477, 0],
            0x45C6D4: [11822, 46, 2601, 0]}


def obj_dword_e0_get_4232e0(v: int) -> int:
    """FUN_4232e0 dword getter (slice 379):
    mov 0xe0(%eax),%eax; ret (@0x4232e0-e6).
    (FUN_42ad10 formatG select source.)"""
    return v & 0xFFFFFFFF


def obj_dword_e0_set_4232e8(v: int) -> int:
    """FUN_4232e8 dword setter (slice 379):
    mov %edx,0xe0(%eax); ret (@0x4232e8-ed).
    Returns stored value."""
    return v & 0xFFFFFFFF


def obj_word_e4_get_4232f0(w: int) -> int:
    """FUN_4232f0 word getter (slice 379):
    ax=word[eax+0xe4] and $0xffff
    (@0x4232f0-fc). Zero-extended."""
    return w & 0xFFFF


def unit_name_ptr_416d08(obj_ptr: int) -> int:
    """FUN_416d08 name ptr (slice 380):
    add $0x44,%eax; ret (@0x416d08-0b).
    Name buffer at obj+0x44."""
    return (obj_ptr + 0x44) & 0xFFFFFFFF


def wide_strlen_bytes_4162ec(units: list) -> int:
    """Wide byte-length scan (slice 380):
    repnz scasb for 0 over LE-packed units
    (@0x416339-41634e etc): index of first
    zero BYTE (not unit)."""
    for i, u in enumerate(units):
        lo = u & 0xFF
        hi = (u >> 8) & 0xFF
        if lo == 0:
            return 2 * i
        if hi == 0:
            return 2 * i + 1
    return 2 * len(units)


def getter4162ec_build(mid_units: list,
                       records: list) -> list:
    """FUN_4162ec scratch build (slice 380):
    scratch byte [464bec]:=0 (@0x41630b);
    12 records stride 0xd0 @0x45e9d8
    (@0x416314-3df): (record_dword & r)==0
    -> next (@0x41631a-20 test/je);
    scratch nonempty (byte!=0 @0x416326):
    append mid @4647b0 if bytelen total
    <0x80 (@0x41632f-84); always: append
    record string @record+0x6c if total
    <0x80 (@0x416385-d4). records=
    (and_nonzero, rec_units). Returns
    scratch units (with terminator)."""
    scratch = [0]
    for and_nz, rec_units in records:
        if not and_nz:
            continue
        if scratch != [0]:
            total = (wide_strlen_bytes_4162ec(scratch)
                     + wide_strlen_bytes_4162ec(mid_units))
            if total < 0x80:
                scratch = wide_cat_42ad92(scratch, mid_units)
        total = (wide_strlen_bytes_4162ec(scratch)
                 + wide_strlen_bytes_4162ec(rec_units))
        if total < 0x80:
            scratch = wide_cat_42ad92(scratch, rec_units)
    return scratch


def getter4162ec_default() -> int:
    """FUN_4162ec null-arg default (slice
    380): eax==0 -> ecx=0x46474c jmp return
    (@0x4162f4-fd @0x4163ea)."""
    return 0x46474C


def pred_word62_4231c0(w62: int) -> int:
    """FUN_4231c0 (slice 381): word[obj+
    0x62]==0x20 sete al, xor ah
    (@0x4231c0-ca). Returns ax 0/1."""
    return 1 if (w62 & 0xFFFF) == 0x20 else 0


def pred_word62_4231cc(w62: int) -> int:
    """FUN_4231cc (slice 381): word[obj+
    0x62]==0x22 (@0x4231cc-d6)."""
    return 1 if (w62 & 0xFFFF) == 0x22 else 0


def pred_word62_4231d8(w62: int) -> int:
    """FUN_4231d8 (slice 381): word[obj+
    0x62]==0x27 (@0x4231d8-e2)."""
    return 1 if (w62 & 0xFFFF) == 0x27 else 0


def pred_word62_4231e4(w62: int) -> int:
    """FUN_4231e4 (slice 381): word[obj+
    0x62]==0x21 (@0x4231e4-ee)."""
    return 1 if (w62 & 0xFFFF) == 0x21 else 0


def pred_word12_4231f0(w12: int) -> int:
    """FUN_4231f0 (slice 381): word[obj+
    0x12]==0x51 (@0x4231f0-fa)."""
    return 1 if (w12 & 0xFFFF) == 0x51 else 0


def pred_word12_4231fc(w12: int) -> int:
    """FUN_4231fc (slice 381): word[obj+
    0x12]==0x4f (@0x4231fc-206)."""
    return 1 if (w12 & 0xFFFF) == 0x4F else 0


def range16_423208(eax: int) -> int:
    """FUN_423208 (slice 381): 1<=eax<=6
    unsigned (cmp $1 jb / cmp $6 ja to 0
    @0x423208-1a) -> eax 1 else 0."""
    a = eax & 0xFFFFFFFF
    return 1 if 1 <= a <= 6 else 0


def obj_word158_426ae8(w158: int) -> int:
    """FUN_426ae8 (slice 381): ax =
    word[obj+0x158] ret (@0x426ae8-ef)."""
    return w158 & 0xFFFF


def obj_dword18_426af0(v18: int) -> int:
    """FUN_426af0 (slice 381): eax =
    [obj+0x18] ret (@0x426af0-f3)."""
    return v18 & 0xFFFFFFFF


def list_find_data4_426af4(target_ebx: int,
                           entries: list) -> int:
    """FUN_426af4 find (slice 381): walk
    [465dc0] first; edx=[node]; dword
    [edx+4]==ebx -> return edx data
    (@0x426af8-11); exhaust/null list ->
    edx=0 ret0 (@0x426b0f). entries=
    (data,d4)."""
    for data, d4 in entries:
        if (d4 & 0xFFFFFFFF) == (target_ebx & 0xFFFFFFFF):
            return data & 0xFFFFFFFF
    return 0


def objlist_init_423308() -> dict:
    """FUN_423308 obj-list init (slice 382):
    [465db4]=FUN_44ab90(edx=0x45c598,
    eax=0x460814) (@0x423309-1d); FUN_
    44e1a0(head, edx=4) heads 0x465db8
    then 0x465da0 (@0x423322-36); ret0.
    (Sibling of master init s306.)"""
    return {"pre_global": 0x465DB4,
            "pre_call": ("44ab90", 0x45C598, 0x460814),
            "init_order": (0x465DB8, 0x465DA0), "flags": 4}


def objlist_head_fields_423308() -> dict:
    """Obj-list head fields (slice 382):
    20B heads {+0 flags,+4 elemsize,+8
    first,+0xc last,+0x10 count} (s236):
    465db8 first=[465dc0] (walked s369-
    381), 465da0 first=[465da8]."""
    return {0x465DB8: (0x465DC0, 0x465DC4, 0x465DC8),
            0x465DA0: (0x465DA8, 0x465DAC, 0x465DB0)}


def objlist_create_423344(alloc_null: bool,
                          word64: int, word62: int,
                          sprt_result_zero: bool) -> dict:
    """FUN_423344 object create (slice 382):
    alloc=FUN_44dc6c(1,0x188) null ->
    report 0x2710([465db4]) ret0
    (@0x423355-81); FUN_431ac4; insert
    FUN_44e2d8(0x465db8, alloc)
    (@0x423388-97); FUN_431af8; fills
    (below); classify flag = !(word64==
    0x2a || word62==0x21 || word62==0x20)
    (@0x4233ed-40e setne); fnptr =
    flag ? 0x412a8c : 0x412a64
    (@0x42341a-2b); FUN_445244 lookup ->
    [obj+8]; ==0 -> FUN_423964 ret0
    (@0x42343c-59 ret $4); else proceed."""
    if alloc_null:
        return {"branch": "report2710_ret0"}
    flag = not ((word64 & 0xFFFF) == 0x2A
                or (word62 & 0xFFFF) in (0x20, 0x21))
    fnptr = 0x412A8C if flag else 0x412A64
    if sprt_result_zero:
        return {"branch": "lookup423964_ret0",
                "fnptr": fnptr, "inserted": True}
    return {"branch": "proceed_4466cc",
            "fnptr": fnptr, "inserted": True}


def objlist_create_fields_423344() -> dict:
    """FUN_423344 field fills (slice 382):
    alloc size 0x188 (@0x423355-5f);
    [obj+0x10e]:=0, [obj+0x12c]:=0
    (@0x4233a1-ae); [obj]:=ecx,
    [obj+0x14]:=saved eax (@0x4233bb-c2);
    copy 0xac bytes template->[obj+0x42]
    (@0x4233b8-d4); dword[obj+0x184]:=
    0xbec (@0x4233d5-dc); word[obj+0xf2]:=
    stack arg ax (@0x4233df-e6)."""
    return {"alloc_size": 0x188, "copy_len": 0xAC,
            "copy_dst_off": 0x42, "magic_184": 0xBEC,
            "zero_fields": (0x10E, 0x12C)}


def produce_pair_store_42345c(w_at_arg: int,
                               w_at_arg2: int) -> bool:
    """FUN_423344 pair store (slice 383):
    word[obj+0xc]:=word[tmpl+0x8c],
    dword[obj+0xe]:=0 (@0x423471-78);
    both words at saved-ebx arg ==0
    (cmpw jne @0x42347f-8a) -> store
    4466cc pair (ebp-0x1c/-0x1a) into
    arg words (@0x42348c-98)."""
    return ((w_at_arg & 0xFFFF) == 0
            and (w_at_arg2 & 0xFFFF) == 0)


def produce_gridgate_4234a9(t7e_dword: int,
                            t82_dword: int,
                            flag_al: int,
                            gate_ax: int) -> str:
    """FUN_423344 grid gate (slice 383):
    template dword+0x7e==0 AND +0x82==0
    (cmpl je @0x4234a9-b6) -> skip
    @0x42352a; else pair sums -> FUN_
    404d38(obj+0x28) test $9 al==0 ->
    skip (@0x4234f1-f8 je); FUN_40fd70
    (unit, obj+0x28, edx=2, ecx=9)
    ax==0 -> ret0 (@0x423511-1d); else
    proceed FUN_40f7d0 (@0x423520-25)."""
    if ((t7e_dword & 0xFFFFFFFF) == 0
            and (t82_dword & 0xFFFFFFFF) == 0):
        return "skip_to_42352a"
    if (flag_al & 0x9) == 0:
        return "skip_to_42352a"
    if (gate_ax & 0xFFFF) == 0:
        return "ret0"
    return "proceed_40f7d0"


def produce_tail2_42352a(r_423d4c: int, w62: int,
                         unit_null: bool,
                         r_4112b4_ax: int,
                         r_410d98: int) -> str:
    """FUN_423344 tail2 (slice 383):
    FUN_423d4c(obj,argtype) eax!=0 ->
    FUN_423964 cleanup ret0 (@0x42352a-
    54a); word[obj+0x62]==0x21 -> mark
    (@0x42354d-55 je 0x423579: FUN_431ac4,
    word[obj+0x104]:=1, FUN_431af8);
    unit==0 -> skip (@0x423557-59);
    FUN_4112b4(unit) ax==0 -> mark
    (@0x42355b-65 je); FUN_410d98(unit,0)
    eax==0 -> skip (@0x423567-77 je
    0x42358f); else mark."""
    if (r_423d4c & 0xFFFFFFFF) != 0:
        return "cleanup423964_ret0"
    if (w62 & 0xFFFF) == 0x21:
        return "mark104"
    if unit_null:
        return "skip_mark"
    if (r_4112b4_ax & 0xFFFF) == 0:
        return "mark104"
    if (r_410d98 & 0xFFFFFFFF) == 0:
        return "skip_mark"
    return "mark104"


def produce_tail3_42362b(w_ec: int,
                         w_d2: int) -> dict:
    """FUN_423344 tail3 (slice 383):
    word[obj+0xec]!=0 (cmpw jne
    @0x4235e0-e8) -> timer via FUN_
    443c6c(sarhi[obj+0xea], cb 0x4232a0)
    stored [obj+0xf8] (@0x4235ea-609);
    ==0 -> FUN_40514c/FUN_422a54 path
    (@0x42360b-26). word[obj+0xd2]!=0
    (test si jne @0x42362e-38) ->
    [obj+0x18]=FUN_440db8(arg1, si)
    (@0x42363a-4a). Ret obj."""
    return {"timer_src": "443c6c" if (w_ec & 0xFFFF) != 0
            else "422a54",
            "cbmp_load": (w_d2 & 0xFFFF) != 0}


def pred_word62_423100(w62: int) -> int:
    """FUN_423100 (slice 384): word[obj+
    0x62]==0x1f sete (@0x423100-0a)."""
    return 1 if (w62 & 0xFFFF) == 0x1F else 0


def pred_word62_42310c(w62: int) -> int:
    """FUN_42310c (slice 384): word[obj+
    0x62]==0x1e sete (@0x42310c-116)."""
    return 1 if (w62 & 0xFFFF) == 0x1E else 0


def kindflag_423118(w62: int) -> int:
    """FUN_423118 composite (slice 384):
    dl=(w62==0x1f); !=0 -> eax=1; else
    FUN_42310c ax==0 -> ret 0 else eax=1
    (@0x423118-138). Equals pred 1f|1e."""
    if (w62 & 0xFFFF) == 0x1F:
        return 1
    return 1 if (w62 & 0xFFFF) == 0x1E else 0


def produce_call423f94_4235ae(kindflag_ax: int,
                              w64: int,
                              byte_da: int) -> bool:
    """FUN_423344 call gate (slice 384):
    combined ax = FUN_423100!=0 or
    FUN_42310c!=0 (@0x423592-a7 -> eax=1
    @0x4235a9); ax!=0 -> skip w64 check
    (@0x4235ae-b1 jne 0x4235bd); ax==0
    and word64==0x2a -> call
    (@0x4235b3-bb je 0x4235c9); @0x4235bd
    testb $4,[obj+0xda] ==0 -> skip call
    (@0x4235c0-c7 je 0x4235d3); else call
    FUN_423f94(obj, edx=0) (@0x4235c9-ce).
    Call iff byte_da&4 or (ax==0 and
    w64==0x2a)."""
    bit4 = (byte_da & 0x4) != 0
    if bit4:
        return True
    return ((kindflag_ax & 0xFFFF) == 0
            and (w64 & 0xFFFF) == 0x2A)


def produce_timer_gate_4235d3(w_ea: int) -> str:
    """FUN_423344 timer gate (slice 384):
    word[obj+0xea] unsigned <=0 (cmpw
    jbe @0x4235d6-de) -> jmp tail3
    @0x42362b skipping timer create;
    else timer branch (word+0xec pick,
    slice 383 tail3)."""
    return ("skip_tail3" if (w_ea & 0xFFFF) == 0
            else "timer_branch")


def timer_delay_423f94(arg_edx: int, w_dc: int,
                       w_de: int, rng_43fa07: int) -> dict:
    """FUN_423f94 delay (slice 385):
    ebx=[obj+0x38]!=0 -> ret0 already
    (@0x423f99-9e jne 0x423fff xor eax);
    base = edx!=0 ? edx : word[obj+0xdc]
    zero-ext (@0x423fa0-a8); si=word[obj+
    0xde] (@0x423faf-b8); si!=0: edx =
    base + remainder(FUN_43fa07(),si) + 1
    (@0x423fbd-d3 sar/idiv/inc/add — idiv
    leaves quotient in eax, REMAINDER in
    edx; R1 s385 proved this divergence
    from an initial quotient model);
    delay = edx*1000 via shl5/sub/shl2/
    add/shl3 (@0x423fd5-fe8); word[obj+
    0x100]:=1 (@0x423feb); FUN_443c5c
    (delay, cb 0x424008, obj) ->
    [obj+0xf4] (@0x423ff4-f9); ret0."""
    base = (arg_edx & 0xFFFFFFFF) if (arg_edx & 0xFFFFFFFF) != 0 \
        else (w_dc & 0xFFFF)
    si = w_de & 0xFFFF
    jitter = si != 0
    final = base
    if jitter:
        _a = _s32(rng_43fa07 & 0xFFFFFFFF)
        _rem = _a - _trunc_div(_a, _s32(si)) * _s32(si)
        final = (base + _rem + 1) & 0xFFFFFFFF
    return {"delay": (final * 1000) & 0xFFFFFFFF,
            "jitter": jitter, "mark_word100": 1}


def timer_arm_case_423f94(field38: int) -> dict:
    """FUN_423f94 arm gate (slice 385):
    [obj+0x38]!=0 -> ret0 already-armed
    (@0x423f99-9e jne 0x423fff); else arm
    sequence returning xor eax 0."""
    if (field38 & 0xFFFFFFFF) != 0:
        return {"branch": "already_ret0"}
    return {"branch": "arm_ret0"}


def producer_caller_423344() -> list:
    """FUN_423344 caller census (slice 385):
    E8 rel32 scan finds exactly 1 site
    @0x42374b."""
    return [0x42374B]


def timer_call_sites_423f94() -> list:
    """FUN_423f94 caller census (slice 385):
    exactly 5 E8 sites: 0x40993e,
    0x4235ce (producer, s384), 0x42435b,
    0x42473b, 0x43df16."""
    return [0x40993E, 0x4235CE, 0x42435B, 0x42473B,
            0x43DF16]


def timer_cb_delay_424008(counter_e: int,
                          word_b6: int,
                          word_c: int) -> dict:
    """FUN_424008 delay cycle (slice 386):
    only when word[obj+0xb6]>1 unsigned
    (jbe @0x42408c @0x424037-3f): edx =
    dword[obj+0xe]+1; idiv word[b6]
    -> edx REMAINDER stored back to
    +0xe (@0x424041-65 sar/idiv/mov);
    delay_word bx = (rem*1000 via
    shl5/sub/shl2/add/shl3 @0x424055-6c
    + word[obj+0xc] @0x42406f-75) &0xffff
    trunc @0x42407d. Caller gates via
    timer_cb_case_424008."""
    a = _s32((counter_e + 1) & 0xFFFFFFFF)
    b = _s32(word_b6 & 0xFFFF)
    rem = a - _trunc_div(a, b) * b
    return {"new_counter": rem,
            "delay_word": (rem * 1000
                           + (word_c & 0xFFFF)) & 0xFFFF}


def timer_cb_case_424008(field8_zero: bool,
                         ax_446860: int,
                         word_b6: int,
                         ax_445a70_first: object) -> dict:
    """FUN_424008 step case (slice 386):
    [obj+0xf4]:=0 always (@0x424011);
    [obj+8]==0 -> ret (@0x42401b-1d je
    0x4240b5); FUN_446860([obj+8]) ax!=0
    -> FUN_44684c([obj+8]) (@0x424023-32);
    word[b6]>1 unsigned -> delay-register
    FUN_445a70 (@0x424037-88), result!=0
    -> second register @0x42408c else
    skip to rearm; word<=1 -> directly
    second register; end FUN_446028
    (cb 0x4240bc, obj) rearm
    (@0x4240a6-b0)."""
    steps = ["zero_f4"]
    if field8_zero:
        return {"steps": steps, "branch": "ret"}
    if (ax_446860 & 0xFFFF) != 0:
        steps.append("call44684c")
    if (word_b6 & 0xFFFF) > 1:
        steps.append("delay_register_445a70")
        if ax_445a70_first == 0:
            steps.append("rearm_446028")
            return {"steps": steps, "branch": "rearm"}
    steps.append("register2_445a70")
    steps.append("rearm_446028")
    return {"steps": steps, "branch": "rearm"}


def succ_case_4240bc(byte_da: int,
                     ax_446874: int, w62: int,
                     w64: int, field_f4: int) -> dict:
    """FUN_4240bc successor steps (slice 387):
    word[obj+0x100]:=0 (@0x4240c2);
    byte[obj+0xda]&0x80 set and FUN_
    446874(ax)!=0 -> FUN_446844
    (@0x4240cb-e4); word62==0x1f (sete
    inline @0x4240e9-f6) -> FUN_424a40
    (@0x4240f8-fa); arm gate: w64==0x2a
    -> f4 check (@0x4240ff-04 je);
    else byte_da&4==0 -> ret
    (@0x424106-0d je 0x424166); f4!=0 ->
    ret (@0x42410f-16 jne); else rearm
    FUN_443c5c cb 0x424008 -> [obj+0xf4]
    (@0x424151-60)."""
    steps = ["zero_word100"]
    if (byte_da & 0x80) != 0 and (ax_446874 & 0xFFFF) != 0:
        steps.append("call446844")
    if (w62 & 0xFFFF) == 0x1F:
        steps.append("call424a40")
    if (w64 & 0xFFFF) != 0x2A and (byte_da & 0x4) == 0:
        return {"steps": steps, "branch": "ret_noarm"}
    if (field_f4 & 0xFFFFFFFF) != 0:
        return {"steps": steps, "branch": "ret_noarm"}
    steps.append("rearm_424008")
    return {"steps": steps, "branch": "rearm"}


def succ_delay_4240bc(w_dc: int, w_de: int,
                      rng: int) -> dict:
    """FUN_4240bc rearm delay (slice 387):
    ebx=word[obj+0xdc] zero-ext
    (@0x424118-21); si=word[obj+0xde];
    si!=0: ebx += remainder(rng,si)+1
    (@0x42412d-43 idiv remainder in edx,
    s385 lesson); delay = ebx*1000 shift
    seq (@0x424145-56); arm via FUN_
    443c5c cb 0x424008 (@0x42415b)."""
    base = w_dc & 0xFFFF
    si = w_de & 0xFFFF
    final = base
    if si != 0:
        a = _s32(rng & 0xFFFFFFFF)
        rem = a - _trunc_div(a, _s32(si)) * _s32(si)
        final = (base + rem + 1) & 0xFFFFFFFF
    return {"delay": (final * 1000) & 0xFFFFFFFF,
            "jitter": si != 0}


def adhoc424a40_case(w62: int,
                     w_d6: int) -> dict:
    """FUN_424a40 steps (slice 388):
    eax=[obj+8] FUN_446158 (@0x424a46-49);
    word62==0x1c (sete @0x424a4e-5b) ->
    FUN_416788([obj+0x34]) (@0x424a5d-60);
    word62==0x27 (sete @0x424a65-72) ->
    FUN_41b82c pack (@0x424a74-ab, je
    skip @0x424ab0); word[obj+0xd6]!=0
    (ax test @0x424ab0-bb) -> FUN_445a70
    register (cb 0x424328, bx=word d6)
    (@0x424abd-d3); ==0 -> FUN_424328
    (obj) direct (@0x424add-df)."""
    steps = ["call446158"]
    w = w62 & 0xFFFF
    if w == 0x1C:
        steps.append("call416788_34")
    if w == 0x27:
        steps.append("call41b82c_pack")
    if (w_d6 & 0xFFFF) != 0:
        steps.append("register445a70_d6")
        branch = "register445a70_d6"
    else:
        steps.append("call424328")
        branch = "call424328"
    return {"steps": steps, "branch": branch}


def adhoc424a40_pack(w22: int, w20: int,
                     w130: int, w134: int,
                     w138: int) -> dict:
    """FUN_424a40 41b82c pack (slice 388):
    push 9 (@0x424a77); edx=[ [obj+0x1c] ]
    vtable word push (@0x424a7b-85);
    eax=word[obj+0x22]-1 dec push
    (@0x424a81-8e); ecx=word[obj+0x138]
    (@0x424a87); ebx=word[obj+0x134]
    (@0x424a91); eax=word[obj+0x20] push
    (@0x424a98-9e); edx=word[obj+0x130]
    (@0x424a9f); eax=0x45c5a8 type;
    FUN_41b82c (@0x424aa6-ab)."""
    return {"push9": 9,
            "dec_word22": ((w22 & 0xFFFF) - 1) & 0xFFFFFFFF,
            "word138": w138 & 0xFFFF,
            "word134": w134 & 0xFFFF,
            "word20": w20 & 0xFFFF,
            "word130": w130 & 0xFFFF,
            "type": 0x45C5A8}


def succ2_case_424328(fc_nonzero: bool,
                      byte_da_bit4: bool,
                      w62: int,
                      f180_zero: bool,
                      f34_zero: bool) -> dict:
    """FUN_424328 head steps (slice 389):
    edx=[obj+0xfc]!=0 -> FUN_443d84(edx),
    [obj+0xfc]:=0 (@0x424333-4b); byte da
    &4 -> FUN_423f94(obj,0) (@0x42434e-5b);
    w62==0x20 (sete @0x424360-6d) skips
    4163f4 block; else [obj+0x180]==0 or
    [obj+0x34]==0 skips; else FUN_4163f4
    (eax=[obj+0x34], edx=[obj+0x180])
    (@0x42436f-84)."""
    steps = []
    if fc_nonzero:
        steps.append("cancel_fc_443d84")
    if byte_da_bit4:
        steps.append("arm_423f94")
    w = w62 & 0xFFFF
    if w != 0x20 and not f180_zero and not f34_zero:
        steps.append("call4163f4")
    return {"steps": steps}


def succ2_kindpath_424328(w62: int,
                          w_e4: int) -> dict:
    """FUN_424328 kind path (slice 389):
    ax=FUN_423100 (w62==0x1f) else
    FUN_42310c (==0x1e) (@0x424389-9f);
    combined==0 -> je exit @0x4243a6-a9
    (0x424430). w62==0x1e -> FUN_41d058/
    41d064 on [obj+0x3e] (@0x4243af-d2);
    else FUN_41d234([obj+0x3e], dx=word
    [obj+0xe6], ebx=sar16) (@0x4243d4-e9).
    @0x4243ee: w62==0x1f AND word+0xe4==
    0x17 -> timer-clear FUN_422c24(0xe3,
    [obj+0x12c]) + [obj+0x12c]:=0
    (@0x4243f5-42b) else eax=0 je exit
    @0x424851."""
    w = w62 & 0xFFFF
    result = {"timer_clear": bool(
        w == 0x1F and (w_e4 & 0xFFFF) == 0x17)}
    if w == 0x1E:
        result["sub"] = "calls_41d058_41d064"
        result["flag"] = 1
    elif w == 0x1F:
        result["sub"] = "call_41d234"
        result["flag"] = 1
    else:
        result["sub"] = "exit_424430"
        result["flag"] = 0
        result["timer_clear"] = False
    return result


def succ2_exit_kind_424430(w62: int) -> str:
    """FUN_424328 exit dispatch (slice 390):
    bx=word62 (@0x424430); cmp chain:
    0x1d->424442, 0x22->4244b0, 0x1c->
    424580, 0x24->42459a, 0x1b->4246a9,
    0x26->4246c1, 0x20->4246e1, 0x21->
    4247af, 0x23->4247dc; else je epi
    @0x4247da -> 0x424851."""
    names = {0x1D: "k1d_424442", 0x22: "k22_4244b0",
             0x1C: "k1c_424580", 0x24: "k24_42459a",
             0x1B: "k1b_4246a9", 0x26: "k26_4246c1",
             0x20: "k20_4246e1", 0x21: "k21_4247af",
             0x23: "k23_4247dc"}
    return names.get(w62 & 0xFFFF, "epi_424851")


def succ2_k1d_424442(f38: int, f34: int) -> dict:
    """FUN_424328 k1d arg+seq (slice 390):
    ebp=[obj+0x38]; !=0 edx=ebp else
    edx=[obj+0x34] (@0x424442-50); call
    417e3c (ebx=ret), 4168a4, 4171e8
    (eax=edx each @0x424452-62); edx=4,
    eax=ebx+4 call 404d68 (@0x424467-6f);
    eax=obj edx=0 call 4241ec (@0x424474-78);
    eax=0xe5 edx=[0x12c] [0x38]:=0 call
    422c24 (@0x42447d-8f); eax=0xe7
    edx=[obj+8] [0x12c]:=0 call 422958
    (@0x424494-a6); jmp epi."""
    base = f38 & 0xFFFFFFFF
    arg = base if base != 0 else (f34 & 0xFFFFFFFF)
    return {"arg": arg,
            "steps": ["call417e3c", "call4168a4", "call4171e8",
                      "clear404d68_mask4", "call4241ec",
                      "timer422c24_e5", "timer422958_e7"]}


def succ2_k22_state_4244e9(state_ecx: int) -> int:
    """FUN_424328 k22 state map (slice 390):
    unsigned chain @0x4244e9-fb: <2 ->
    cmp1 (==1 -> store3 else store1);
    ==2 -> store2 (@0x424513); ==3 ->
    store1 (@0x424537); ==4 -> store4
    (@0x42451f); ==0x12 -> store6
    (@0x42452b); else store1. Stores to
    dword[obj+0x17c]."""
    c = state_ecx & 0xFFFFFFFF
    if c < 2:
        return 3 if c == 1 else 1
    if c == 2:
        return 2
    if c == 3:
        return 1
    if c == 4:
        return 4
    if c == 0x12:
        return 6
    return 1


def succ2_k22_case_4244b0(byte_15c: int,
                          f38: int) -> dict:
    """FUN_424328 k22 gate (slice 390):
    byte[obj+0x15c]==0x64 (@0x4244c0-c7)
    jne 42456c: call4171e8([0x38]),
    [0x38]:=0, epi. ==0x64: 416d0c out to
    esp+0x20 (bx=ax trunc @0x4244d6-db),
    41d39c([0x134]), state store 0x17c,
    [0x38]!=0 -> 4149e8 (@0x424541-4a),
    word[0x164+2*bx]:=1, byte15c:=0,
    [0x38]:=0 (@0x42454f-60), epi."""
    if (byte_15c & 0xFF) != 0x64:
        return {"branch": "k22_plain",
                "steps": ["call4171e8_f38", "zero_f38"]}
    steps = ["call416d0c", "call41d39c_134", "store_state_17c"]
    if (f38 & 0xFFFFFFFF) != 0:
        steps.append("call4149e8_f38")
    steps += ["set_word164", "zero_byte15c", "zero_f38"]
    return {"branch": "k22_state", "steps": steps}


def succ2_k24_counter_4245aa(w_d8: int, w_d4: int,
                             w_d6: int) -> dict:
    """FUN_424328 k24 counters (slice 390):
    word+0xd8==0x274a (@0x424610-19): d4
    inc-store, >0x274d unsigned -> 0x274b
    (@0x42461b-7b... 0x424631); then d6
    inc-store, >0x2750 -> 0x274e
    (@0x42463a-5d). Else: d4 inc, >0x2746
    -> 0x2744 (@0x424662-7f); d6 inc,
    >0x2749 -> 0x2747 (@0x424681-a2)."""
    d4 = (w_d4 & 0xFFFF) + 1
    d4 &= 0xFFFF
    d6 = (w_d6 & 0xFFFF) + 1
    d6 &= 0xFFFF
    if (w_d8 & 0xFFFF) == 0x274A:
        if d4 > 0x274D:
            d4 = 0x274B
        if d6 > 0x2750:
            d6 = 0x274E
    else:
        if d4 > 0x2746:
            d4 = 0x2744
        if d6 > 0x2749:
            d6 = 0x2747
    return {"d4": d4, "d6": d6}


def succ2_k20_case_4246e1(f38_zero: bool,
                          ax_415424: int, w_3c: int,
                          byte_da: int) -> dict:
    """FUN_424328 k20 case (slice 390):
    [0x38]==0 je counters @0x424789
    (@0x4246f1-f5). Else FUN_415424([0x34])
    ax==0 (@0x4246fb-706): word+0x3c!=0 ->
    zero34 path (@0x424782); ==0: 416434
    ([0x38],[0x34]) -> 4163f4, eax=0xf
    FUN_422958([obj+8]) (@0x42475e-7d),
    [0x34]:=0. ax!=0: 416a50+418070
    ([0x38]), [0x38]:=0, [0x34]:=0,
    byte_da&4 -> 423f94 (obj,0)
    (@0x424708-3b), 44e670(obj+0x118),
    [0xee]:=0 (@0x424740-52). Counters:
    word d4:=0x2741, d6:=0x2742, d8:=
    0x4e43, word3c:=0 (@0x424789-a4)."""
    if f38_zero:
        return {"branch": "counters_only",
                "steps": ["counters_2741"]}
    if (ax_415424 & 0xFFFF) == 0:
        if (w_3c & 0xFFFF) != 0:
            return {"branch": "zero34_counters",
                    "steps": ["zero_f34", "counters_2741"]}
        return {"branch": "k20_alt",
                "steps": ["call416434", "call4163f4",
                          "call422958_f", "zero_f34",
                          "counters_2741"]}
    steps = ["call416a50", "call418070", "zero_f38",
             "zero_f34"]
    if (byte_da & 0x4) != 0:
        steps.append("arm423f94")
    steps += ["clear44e670_118", "zero_ee", "counters_2741"]
    return {"branch": "k20_main", "steps": steps}


def succ2_k23_iters_4247dc(f130: int) -> int:
    """FUN_424328 k23 iter count (slice 390):
    [obj+0x130] signed <=0 -> epi
    (@0x4247ee-f0 jle); loop ebp++ with
    signed jl vs count (@0x424840-4f):
    iterations = signed32(f130) if >0."""
    n = _s32(f130 & 0xFFFFFFFF)
    return n if n > 0 else 0


def succ2_epilogue_424851(w62: int,
                          f106: int) -> dict:
    """FUN_424328 epilogue (slice 390):
    w62==0x20 (sete @0x424851-5e) jne
    skip; else [obj+0x34]:=0 (@0x424860).
    eax=[obj] dword0, [0x3e]:=0, call
    433888 (@0x424867-70); call 42ad10,
    426720 (@0x424877-7e); ebx=[0x106]
    !=0 -> eax=[0x10a] call *[0x106](edx
    =obj) (@0x424883-95); [0x106]:=0,
    [0x10a]:=0 (@0x42489b-ac); ret."""
    steps = []
    zero34 = (w62 & 0xFFFF) != 0x20
    if zero34:
        steps.append("zero_f34")
    steps += ["zero_f3e", "call433888", "call42ad10",
              "call426720"]
    if (f106 & 0xFFFFFFFF) != 0:
        steps.append("call_f106")
    steps += ["zero_f106", "zero_f10a"]
    return {"zero34": zero34, "steps": steps}


def succ2_k24_pack_42459a(f130: int,
                          f_ee: int) -> dict:
    """FUN_424328 k24 pack (slice 391):
    ecx=[obj+0x130]==0 (full dword
    @0x4245aa-b2) -> je counters
    @0x424610. Else: ebx=0x20 eax=esp
    edx=0 edi=[obj+0xee] call 44fa50
    (@0x4245b4-c3); eax=[0x34] call
    417e3c ebx=ret, edx=ebx+4 eax=
    esp+0xa call 40f7d0 (@0x4245c8-d9);
    word[esp+0xe]:=1 (@0x4245de);
    dword[esp+6]=[[ebx]] (@0x4245e5-eb);
    word[esp]=cx lo word130
    (@0x4245ef); eax=[0x130+4*edi]
    dword[esp+0x18], ecx=1, eax=
    [0x4635ec], edi-- call 41c37c
    (@0x4245f3-60b); fall counters."""
    if (f130 & 0xFFFFFFFF) == 0:
        return {"branch": "skip_counters", "steps": []}
    return {"branch": "pack",
            "word0": f130 & 0xFFFF,
            "index_ee": f_ee & 0xFFFFFFFF,
            "buf_size": 0x20, "word_e": 1,
            "steps": ["memset44fa50_20", "call417e3c_f34",
                      "pack40f7d0_at_a", "word_e_1",
                      "store_deref6", "store_word0",
                      "load130_indexed", "call41c37c"]}


def adhoc4241ec_case(f38: int, f34: int,
                     arg_edx: int) -> dict:
    """FUN_4241ec pair caller (slice 391):
    ecx=obj edi=edx; esi=(arg&0xffff)
    zero-ext (@0x4241f0-204 xor esi/mov
    di). [0x38]!=0: 41b020(eax=[0x38],
    edx=esi, ebx=0) then 41b054(eax=
    [0x38] reloaded, edx=esi)
    (@0x4241fb-210). [0x34]!=0: same
    pair with [0x34] (@0x42421c-231)."""
    steps = []
    if (f38 & 0xFFFFFFFF) != 0:
        steps += ["call41b020_f38", "call41b054_f38"]
    if (f34 & 0xFFFFFFFF) != 0:
        steps += ["call41b020_f34", "call41b054_f34"]
    return {"param_word": arg_edx & 0xFFFF, "steps": steps}


def adhoc42423c_case(f130: int) -> dict:
    """FUN_42423c packer (slice 391):
    esi=[obj+0x130]==0 -> eax=0 ret
    (@0x424245-51 jmp 4242ef). Else
    memset44fa50(esp,0,0x20); ebx=
    417e3c([0x34]); 40f7d0(esp+0xa,
    ebx+4) (@0x424256-75); dword[esp+6]
    =[[ebx]], word[esp]=si lo
    (@0x42427a-82); words esp+e=134,
    +10=138, +14=13c, +16=140, +12=144
    (@0x424286-bd); dword[esp+2]=[0x148]
    (@0x4242c2-c8); 16-bit cmp si==0xf
    (@0x4242cc-d0, 66 83 fe — R1 s391
    proved width) -> dword[esp+0x18]=
    [0x14c] (@0x4242d2-d8); ecx=1 edx=
    esp eax=[0x4635ec] ebx=0 call
    41c37c (@0x4242dc-ea)."""
    esi = f130 & 0xFFFFFFFF
    if esi == 0:
        return {"branch": "zero_ret0", "steps": []}
    steps = ["memset44fa50_20", "call417e3c_f34",
             "pack40f7d0_at_a", "store_deref6", "store_word0",
             "store_words_134_144", "store_dword2_148"]
    cond = (esi & 0xFFFF) == 0xF
    if cond:
        steps.append("store_dword18_14c")
    steps.append("call41c37c")
    return {"branch": "pack", "cond_14c": cond,
            "word0": esi & 0xFFFF, "steps": steps}


def adhoc4242f8_case(f106: int) -> dict:
    """FUN_4242f8 discharge (slice 391):
    [obj+0x106]!=0 -> eax=[0x10a] call
    *[0x106](edx=obj) (@0x4242fb-30a);
    [0x106]:=0, [0x10a]:=0 (@0x424310-1a);
    ret. Same shape as epilogue tail."""
    steps = []
    if (f106 & 0xFFFFFFFF) != 0:
        steps.append("call_f106")
    steps += ["zero_f106", "zero_f10a"]
    return {"steps": steps}


def succ2_k23_pack_4247dc(w134: int, w138: int,
                          w13c: int, f148: int,
                          f144: int, edi_cur: int,
                          point_word: int) -> dict:
    """FUN_424328 k23 iter pack (slice 392):
    per iter: eax=esp+0x24 edx=edi ebx=
    [obj+0x144] dword call 40f7e4
    (@0x4247f2-fe); eax=[0x148] ecx=0
    call 404cc0 (@0x424803-b); push 9;
    push [0x148]; eax=0 ax=word[esp+0x2e]
    (= out+2 word after 2 pushes) push
    eax zero-ext; cx=word[0x13c]; bx=
    word[0x138]; dx=word[0x134]; push
    edi; eax=0x45c5a0; ebp++ (@0x424840
    before call); call 41b82c
    (@0x424810-41)."""
    return {"push9": 9, "arg148": f148 & 0xFFFFFFFF,
            "arg_point": point_word & 0xFFFF,
            "arg_edi": edi_cur & 0xFFFFFFFF,
            "ecx_word13c": w13c & 0xFFFF,
            "ebx_word138": w138 & 0xFFFF,
            "edx_word134": w134 & 0xFFFF,
            "out_ebx144": f144 & 0xFFFFFFFF,
            "type": 0x45C5A0}


def succ2_k23_loop_4247dc(f130: int,
                          f140: int) -> dict:
    """FUN_424328 k23 loop (slice 392):
    edi=[obj+0x140]; eax=[obj+0x130]
    saved [esp+0x28]; signed <=0 -> epi
    (@0x4247dc-f0). Iter: 40f7e4 pack,
    404cc0([0x148],0), 41b82c pack
    (ebp++ before call @0x424840-41),
    edx=count reload, edi+=3
    (@0x42484a), cmp ebp<count jl loop
    (@0x42484d-4f signed). edi values
    start f140 step +3 dword wrap."""
    n = _s32(f130 & 0xFFFFFFFF)
    iters = n if n > 0 else 0
    base = f140 & 0xFFFFFFFF
    return {"iters": iters,
            "edi_values": [(base + 3 * i) & 0xFFFFFFFF
                           for i in range(iters)],
            "steps_per_iter": ["call40f7e4", "call404cc0",
                               "pack41b82c_inc_first",
                               "reload_count", "add3_edi",
                               "cmp_jl_loop"]}


def point_pack_40f7e4(w_dx: int,
                      w_bx: int) -> dict:
    """FUN_40f7e4 point pack (slice 393):
    no prologue: word[eax]=dx (@0x40f7e4),
    word[eax+2]=bx (@0x40f7e7), ret.
    In k23 loop edx=edi ebx=[obj+0x144]
    (@0x4247f6-f8) so out+2 word =
    [0x144]&0xffff = s392 arg_point."""
    return {"w0": w_dx & 0xFFFF, "w2": w_bx & 0xFFFF}


def point_eq_40f7ec(aw0: int, aw2: int,
                    bw0: int, bw2: int) -> int:
    """FUN_40f7ec point equal (slice 393):
    bx=word[eax] cmp word[edx] jne ->
    eax=0 (@0x40f7ed-f3); ax=word[eax+2]
    cmp word[edx+2] jne -> 0
    (@0x40f7f5-fd); else eax=1
    (@0x40f7ff-805)."""
    if (aw0 & 0xFFFF) != (bw0 & 0xFFFF):
        return 0
    if (aw2 & 0xFFFF) != (bw2 & 0xFFFF):
        return 0
    return 1


def type_lookup_404cc0(arg_eax: int,
                       table_dword: int) -> dict:
    """FUN_404cc0 gated lookup (slice 393):
    edx=eax; al==0x41 or al==0x50 (cmp
    $0x41/$0x50,%al @0x404cc3-c9) je
    direct @0x404cdb. Else call 404bd0,
    eax=[0x4639a0+4*eax] test jne ret
    eax (@0x404ccb-d9) = table_hit.
    Direct: eax=edx arg call 404ab0
    (@0x404cdb-dd)."""
    if (arg_eax & 0xFF) in (0x41, 0x50):
        return {"branch": "direct_404ab0", "via": "al_gate"}
    if (table_dword & 0xFFFFFFFF) != 0:
        return {"branch": "table_hit",
                "value": table_dword & 0xFFFFFFFF}
    return {"branch": "direct_404ab0", "via": "table_null"}


def _swap16_404bd0(x: int) -> int:
    """byteswap16 used by 404bd0/404ab0:
    @0x404bd3-e9 ((x&0xff)<<8)|((x>>8)&0xff)
    zero-extended (ah-clear + shl8/cx)."""
    x &= 0xFFFF
    return ((x & 0xFF) << 8) | ((x >> 8) & 0xFF)


def type_index_404bd0(arg_eax: int,
                      edx_in: int) -> dict:
    """FUN_404bd0 index (slice 394):
    v=swap16(arg&ffff); unsigned chain:
    v==0x434f cat0, ==0x4452 cat4,
    ==0x454c cat5, ==0x4558 cat3,
    ==0x524d cat2, ==0x5745 cat1, else
    cat=edx_in&ffff (default jmp 404c4a
    with edx untouched @0x404beb-423).
    digits: hs=swap16(arg>>16); parsed=
    ((hs>>8)-0x30)*10+((hs&ff)-0x30)
    (@0x404c4a-8c); index=cat*100+
    (parsed&ffff) (@0x404c8e-cae)."""
    v = _swap16_404bd0(arg_eax)
    if v < 0x454C:
        if v == 0x434F:
            cat = 0
        elif v == 0x4452:
            cat = 4
        else:
            cat = edx_in & 0xFFFF
    elif v == 0x454C:
        cat = 5
    elif v < 0x524D:
        cat = 3 if v == 0x4558 else (edx_in & 0xFFFF)
    elif v == 0x524D:
        cat = 2
    elif v == 0x5745:
        cat = 1
    else:
        cat = edx_in & 0xFFFF
    hs = _swap16_404bd0((arg_eax & 0xFFFFFFFF) >> 16)
    parsed = ((hs >> 8) - 0x30) * 10 + ((hs & 0xFF) - 0x30)
    return {"cat": cat, "parsed": parsed,
            "index": (cat * 100 + (parsed & 0xFFFF))
            & 0xFFFFFFFF}


def type_dispatch_404ab0(arg_eax: int) -> dict:
    """FUN_404ab0 dispatch (slice 394):
    al=arg&ff: ==0x41 -> 417294 (@0x404ab8-
    bf jmp 404bbe wrap); ==0x50 -> 423f8c
    (@0x404ac9-d9 wrap). Else v=swap16
    (arg&ffff) chain @0x404ae4-b41:
    0x454c->4137ac, 0x524d->410f78,
    0x5745->41cc9c, 0x4558->403dd8,
    0x434f->417294 (jbe 404abf),
    0x4452->41224c; each then ebx=esp
    edx=0x404aa0 call 44e91c ret.
    Default: eax=0 ret (@0x404bb6-bd)."""
    al = arg_eax & 0xFF
    if al == 0x41:
        callee, via = "call417294", "al_gate"
    elif al == 0x50:
        callee, via = "call423f8c", "al_gate"
    else:
        v = _swap16_404bd0(arg_eax)
        table = {0x454C: "call4137ac", 0x524D: "call410f78",
                 0x5745: "call41cc9c", 0x4558: "call403dd8",
                 0x434F: "call417294", 0x4452: "call41224c"}
        if v not in table:
            return {"branch": "null_ret0", "via": "default",
                    "steps": []}
        callee, via = table[v], "code"
    return {"branch": callee, "via": via,
            "steps": [callee, "wrap44e91c_404aa0"]}


def cmp_dword_404aa0(a_dword: int,
                     key_dword: int) -> int:
    """FUN_404aa0 cmp stub (slice 395):
    eax=[eax] cmp [edx],eax setne al
    eax&=0xff ret (@0x404aa0-aac).
    Returns 0 iff dwords equal else 1.
    Passed as edx=0x404aa0 to 44e91c
    (immediate, 0 E8 call sites)."""
    eq = (a_dword & 0xFFFFFFFF) == (key_dword & 0xFFFFFFFF)
    return 0 if eq else 1


def find_datum_44e91c(datums: list,
                      key_dword: int) -> dict:
    """FUN_44e91c find (slice 395):
    ebx=[head+8] first node (@0x44e922);
    loop: edx=key eax=[node+0] call
    *cmp (stored [esp]) (@0x44e92c-30);
    ret0 -> eax=node break; else
    ebx=[node+4] next test jne loop
    (@0x44e933-40); exhausted eax=0.
    Found: eax=[eax] node datum
    (@0x44e944-48); ret datum or 0.
    Instantiated with 404aa0 cmp."""
    key = key_dword & 0xFFFFFFFF
    for d in datums:
        if cmp_dword_404aa0(d, key) == 0:
            return {"branch": "found", "value": d & 0xFFFFFFFF}
    return {"branch": "null", "value": 0}


def find_node_44e950(datums: list,
                     key_dword: int) -> dict:
    """FUN_44e950 sibling find (slice 395):
    same walk (@0x44e959-77) but match
    returns eax=node directly (@0x44e96b-
    71) without final deref; null eax=0
    (@0x44e979). Modelled as index."""
    key = key_dword & 0xFFFFFFFF
    for i, d in enumerate(datums):
        if cmp_dword_404aa0(d, key) == 0:
            return {"branch": "found_node", "index": i}
    return {"branch": "null", "index": -1}


def wrap_call_sites_44e91c() -> dict:
    """FUN_44e91c census (slice 395):
    14 E8 sites: 7 inside FUN_404ab0
    (404ad9, 404b4f, 404b66, 404b7d,
    404b94, 404bab, 404bc5 shared tail)
    + 410c70, 410e39, 410e69, 410eb6,
    410ef1, 41f7c0, 4346fc. Sibling
    FUN_44e950: 1 site @0x42ba59."""
    return {"call_sites": [0x404AD9, 0x404B4F, 0x404B66,
                           0x404B7D, 0x404B94, 0x404BAB,
                           0x404BC5, 0x410C70, 0x410E39,
                           0x410E69, 0x410EB6, 0x410EF1,
                           0x41F7C0, 0x4346FC],
            "sibling_sites": [0x42BA59]}


def dispatch_heads_404ab0() -> dict:
    """FUN_404ab0 callee heads (slice 396):
    each branch callee is a 6-byte accessor
    mov $HEAD,%eax ret: 4137ac->0x4644ac
    (@0x4137ac-b1), 410f78->0x46447c
    (@0x410f78-7d), 41cc9c->0x465554
    (@0x41cc9c-a1), 403dd8->0x46391c
    (@0x403dd8-dd), 41224c->0x464494
    (@0x41224c-51), 423f8c->0x465db8
    (@0x423f8c-91, objlist head s382),
    417294->0x4644cc (s370 accessor).
    44e91c (s395) walks [head+8] first."""
    return {"call4137ac": 0x4644AC,
            "call410f78": 0x46447C,
            "call41cc9c": 0x465554,
            "call403dd8": 0x46391C,
            "call41224c": 0x464494,
            "call423f8c": 0x465DB8,
            "call417294": 0x4644CC}


def thunk_add_410f80(eax: int) -> int:
    """FUN_410f80 neighbour (slice 396):
    eax+=0x3c ret (@0x410f80-83)."""
    return (eax + 0x3C) & 0xFFFFFFFF


def thunk_add_403de0(eax: int) -> int:
    """FUN_403de0 neighbour (slice 396):
    eax+=0x26 ret (@0x403de0-e3);
    scorer wrapper 41225c calls it."""
    return (eax + 0x26) & 0xFFFFFFFF


def field20_get_41cca8(dword20: int) -> int:
    """FUN_41cca8 neighbour (slice 396):
    eax=[eax+0x20] ret (@0x41cca8-ab);
    setter FUN_41cca4: [eax+0x20]=edx
    ret (@0x41cca4-a7)."""
    return dword20 & 0xFFFFFFFF


def fieldc_get_41ccac(dword20: int,
                      dwordc: int) -> int:
    """FUN_41ccac neighbour (slice 396):
    eax=[eax+0xc] ret (@0x41ccac-af);
    returns +0xc field, not +0x20."""
    return dwordc & 0xFFFFFFFF


def relation_eval_403e20(w22: int,
                         f3a_zero: bool,
                         eax_416cd4: int,
                         f3e: int,
                         eax_416734: int,
                         eax_41cc10: int,
                         eax_41cc90: int) -> dict:
    """FUN_403e20 relation (slice 397):
    ax=word[A+0x22]!=0 -> eax=0 ret
    (@0x403e26-33). [A+0x3a]!=0: eax=
    416cd4(other); ax==0 -> ret eax
    passthrough (@0x403e34-45 je 403e92).
    [A+0x3e]==0 -> eax=1 (@0x403e47-8d).
    eax=416734(other)==0 full -> eax=0
    (@0x403e4d-5c). f3e<0x17 unsigned:
    eax=41cc10()&ffff cmp f3e sete
    (@0x403e78-8c); else 41cc90()&ffff
    (@0x403e63-77)."""
    if (w22 & 0xFFFF) != 0:
        return {"branch": "gate22_ret0", "value": 0}
    if not f3a_zero and (eax_416cd4 & 0xFFFF) == 0:
        return {"branch": "mask_zero",
                "value": eax_416cd4 & 0xFFFFFFFF}
    f3e_u = f3e & 0xFFFFFFFF
    if f3e_u == 0:
        return {"branch": "f3e_zero_ret1", "value": 1}
    if (eax_416734 & 0xFFFFFFFF) == 0:
        return {"branch": "kind734_zero_ret0", "value": 0}
    if f3e_u < 0x17:
        hit = (eax_41cc10 & 0xFFFF) == f3e_u
        via = "call41cc10"
    else:
        hit = (eax_41cc90 & 0xFFFF) == f3e_u
        via = "call41cc90"
    return {"branch": "kind_cmp", "via": via,
            "value": 1 if hit else 0}


def scorer_wrap_41225c(eax_in: int,
                       ret_44e708: int) -> dict:
    """FUN_41225c scorer wrap (slice 397):
    eax=403de0(eax)=eax+0x26 (@0x41225c,
    s396 thunk); edx=0; eax==0 full ->
    ret 0 (@0x412261-65 je 41227b). Else
    eax=44e708(adj); edx=eax; eax<<2
    -edx <<3 +edx <<3 = 200*ret
    (@0x412267-78); ret edx."""
    adj = (eax_in + 0x26) & 0xFFFFFFFF
    if adj == 0:
        return {"branch": "zero_ret0", "value": 0}
    return {"branch": "scaled200",
            "value": (200 * (ret_44e708 & 0xFFFFFFFF))
            & 0xFFFFFFFF}


def timer_cb_step_4122b8(esi_in: int,
                         state848_in: int,
                         counter854_in: int,
                         table_byte: int) -> dict:
    """FUN_4122b8 timer step (slice 397):
    esi=[0x45e84c]+[0x45e848] wrap
    (@0x4122bc-c8); ==0xe -> [45e848]=
    -2, ==0 -> =2 (@0x4122ca-e9);
    ecx=0xda ebx=[0x45e854] edx=0 eax=
    ebx div ecx UNSIGNED (@0x4122e9-f8);
    dl=byte[0x45e858+rem] (@0x4122fa),
    edx&=ff; ebx++ -> [45e854];
    [45e850]=edx, [45e84c]=esi
    (@0x412306-13)."""
    s = (esi_in + state848_in) & 0xFFFFFFFF
    if s == 0xE:
        new848 = 0xFFFFFFFE
    elif s == 0:
        new848 = 2
    else:
        new848 = state848_in & 0xFFFFFFFF
    rem = (counter854_in & 0xFFFFFFFF) % 0xDA
    return {"sum": s, "state848": new848,
            "rem": rem, "byte850": table_byte & 0xFF,
            "counter854_next": (counter854_in + 1) & 0xFFFFFFFF}


def timer412280_arm() -> dict:
    """FUN_412280 arm (slice 397):
    edx=0x4122b8 cb eax=0x21 ebx=0 call
    443c6c (@0x412282-8e) -> [0x4644a8]
    (@0x412293); eax=0 ret. Cancel
    FUN_4122a0: eax=[0x4644a8] edx=0
    call 443d84 [0x4644a8]:=0
    (@0x4122a1-b4)."""
    return {"cb": 0x4122B8, "delay": 0x21,
            "store": 0x4644A8,
            "cancel_steps": ["call443d84_zero",
                             "zero_4644a8"]}


def list_count_44e708(count10: int) -> int:
    """FUN_44e708 count getter (slice 398):
    eax=[eax+0x10] ret (@0x44e708-b).
    Head+0x10 = list count (pool head
    0x472680 count [0x472690) s225)."""
    return count10 & 0xFFFFFFFF


def list_isempty_44e70c(count10: int) -> int:
    """FUN_44e70c is-empty (slice 398):
    cmpl $0,0x10(%eax) sete al xor ah
    ret (@0x44e70c-15): 1 iff count==0
    (full dword) else 0."""
    return 1 if (count10 & 0xFFFFFFFF) == 0 else 0


def count_census_44e708() -> dict:
    """44e708/44e70c census (slice 398):
    E8 rel32 byte scan: 44e708 at 93
    sites incl. scorer wrapper site
    0x412267 (s397); 44e70c at 12
    sites. Byte-scan method (unaligned
    hits not individually confirmed)."""
    return {"count_sites": 93, "scorer_site": 0x412267,
            "isempty_sites": 12}


def timer_table_byte_45e858(idx: int) -> int:
    """Table @0x45e858 byte (slice 399):
    218 bytes (0xda, div divisor s397):
    idx<47 -> wave16[idx&15] =
    [7,8,9,10,11,12,13,13,13,13,12,11,
    10,9,8,7]; idx>=47 -> 7 flat.
    Verified byte-exact vs .data image
    (DGROUP fileoff 0x5d258, 218/218)."""
    wave = (7, 8, 9, 10, 11, 12, 13, 13,
            13, 13, 12, 11, 10, 9, 8, 7)
    i = idx & 0xFFFFFFFF
    if i < 47:
        return wave[i & 15]
    return 7


def timer_table_45e858() -> list:
    """Full table @0x45e858 (slice 399):
    218 bytes per timer_table_byte;
    initial globals: [0x45e848]=1,
    [0x45e84c]=[0x45e850]=[0x45e854]=0
    (file image dwords @0x45e848)."""
    return [timer_table_byte_45e858(i)
            for i in range(218)]


def timer_state_init_45e848() -> dict:
    """Timer globals init (slice 399):
    file-image dwords: 0x45e848=1,
    0x45e84c=0, 0x45e850=0, 0x45e854=0."""
    return {0x45E848: 1, 0x45E84C: 0,
            0x45E850: 0, 0x45E854: 0}


def timer_arm_callers_412280() -> dict:
    """Arm/cancel census (slice 400):
    FUN_412280 exactly 1 E8 caller
    @0x4020ec (after 43ed30 test,
    @0x4020e3-ec); FUN_4122a0 exactly
    1 @0x4021e1 (after 40bb94, before
    43ee50); cb FUN_4122b8 0 E8 sites
    (immediate edx load in arm)."""
    return {"arm_callers": [0x4020EC],
            "cancel_callers": [0x4021E1],
            "cb_e8_sites": 0}


def timer_table_refs_45e858() -> dict:
    """Table/global refs (slice 400):
    imm32 VA scan + objdump operand
    grep agree: 0x45e858 exactly 1 ref
    @0x4122fa (mov 0x45e858(%edx),%dl
    in cb step) — no writers, static.
    Globals: 45e848 x3, 45e84c x3,
    45e850 x3, 45e854 x2 (objdump).
    Extra readers: [45e84c]<<4 @41287d,
    [45e850]<<4 @41298f/@412aaa, each
    followed by call 4208fc."""
    return {"table_refs": [0x4122FA],
            "global_refs": {0x45E848: 3, 0x45E84C: 3,
                            0x45E850: 3, 0x45E854: 2},
            "reader_sites": [0x41287D, 0x41298F, 0x412AAA]}


def global465d50_set_4208fc(eax: int) -> dict:
    """FUN_4208fc setter (slice 401):
    mov %eax,0x465d50; ret (@0x4208fc-901).
    Stores full eax to global 0x465d50."""
    return {"store": 0x465D50, "value": eax & 0xFFFFFFFF}


def timer_reader_shift_41287d(g: int) -> int:
    """Timer reader shift (slice 401):
    eax=[global] shl $4,%eax call 4208fc
    (@0x41287d-89 for [45e84c]; same form
    [45e850] @41298f-97/@412aaa-b2)."""
    return ((g & 0xFFFFFFFF) << 4) & 0xFFFFFFFF


def fn412320_gate(word20a: int,
                  glob4635e0: int,
                  f20c: int,
                  ax_4112a4: int) -> dict:
    """FUN_412320 head gate (slice 401):
    ax=word[edx+0x20a]!=0 -> eax=0x12,
    word[edx+0x20a]:=0, jmp store
    (@0x41234d-79). ==0: ebp=[0x4635e0]
    cmp [edx+0x20c],ebp jae unsigned ->
    41672c/4112a4 path (@0x41235d-69);
    below -> same 0x12 block. Call path:
    eax=(ax4112a4==0)+5 (@0x41237b-92
    sete/and/add5). Result -> [esp+8]
    (@0x412395)."""
    if (word20a & 0xFFFF) != 0:
        return {"branch": "k12_clear", "value": 0x12}
    if (glob4635e0 & 0xFFFFFFFF) >= (f20c & 0xFFFFFFFF):
        v = (1 if (ax_4112a4 & 0xFFFF) == 0 else 0) + 5
        return {"branch": "call4112a4", "value": v}
    return {"branch": "k12_clear", "value": 0x12}


def setter_census_4208fc() -> dict:
    """4208fc census (slice 401):
    17 E8 sites (412320 cluster incl.
    reader sites 412889/412997/412ab2);
    imm32 refs to 0x465d50: setter
    @4208fd + readers 420b56, 421aa2,
    421c4f. FUN_412320 itself: 0 E8
    callers (indirect entry)."""
    return {"sites": 17,
            "imm_refs": [0x4208FD, 0x420B56,
                         0x421AA2, 0x421C4F],
            "fn412320_e8": 0}


def global465d50_read_420b55(x: int) -> int:
    """[0x465d50] reader (slice 402):
    eax=[465d50]; edx=eax; sar $31,edx;
    shl $4,edx; sbb edx,eax; sar $4,eax
    (@0x420b55-64; same @421aa1-b0,
    @421c4e-5d). Signed bias+shift =
    trunc-toward-zero divide by 16 on
    _s32(x) (inverse of s401 <<4 store
    for values that did not overflow)."""
    return _trunc_div(_s32(x & 0xFFFFFFFF), 16)


def global465d4c_set_4208f4(eax: int) -> dict:
    """FUN_4208f4 sibling setter (slice 402):
    mov %eax,0x465d4c; ret (@0x4208f4-f9),
    immediately before 4208fc setter."""
    return {"store": 0x465D4C,
            "value": eax & 0xFFFFFFFF}


def global_cluster_refs_465d4c() -> dict:
    """465d40-cluster census (slice 403):
    objdump operand refs: [465d4c] x6 =
    stores @4206fd/@420749/@4208e0/
    @4208f4(setter s402) + loads
    @420d72/@42225c; [465d40] x10
    (stores @42079d/@4208a2, loads feed
    call 4409dc in readers s402);
    [465d44] x6 (stores @420765/
    @420882); [465d50] x4 (store
    @4208fc + 3 loads s402)."""
    return {"d4c_stores": [0x4206FD, 0x420749,
                          0x4208E0, 0x4208F4],
            "d4c_loads": [0x420D72, 0x42225C],
            "d40_refs": 10, "d44_refs": 6,
            "d50_refs": 4}


def global_byte_load_420d72(base: int,
                            idx_byte: int,
                            byte_val: int) -> dict:
    """[465d4c] byte load (slice 403):
    eax=[465d4c]; ah=byte[eax+edx]
    test ah je (@0x420d72-7c, edx =
    zero-ext byte from ptr); twin form
    @42225c-68: edx=[465d4c], al+=edx,
    al=byte[eax] -> [esp+0x64]."""
    addr = (base + (idx_byte & 0xFF)) & 0xFFFFFFFF
    return {"addr": addr, "zero": (byte_val & 0xFF) == 0}


def alloc_store_4206fd(alloc_eax: int) -> dict:
    """FUN_4206fd alloc store (slice 404):
    eax stored [0x465d54] (@0x4206e4);
    eax!=0 -> [0x465d4c]=eax (@0x4206fd,
    jne @0x4206eb) then zero-fill loop;
    eax==0 -> push 0x2710/0 call 44abe0
    assert (@0x4206ed-f8) jmp epilogue
    @420730 (ebx=[465d54])."""
    if (alloc_eax & 0xFFFFFFFF) != 0:
        return {"branch": "stored",
                "stores": [0x465D54, 0x465D4C]}
    return {"branch": "assert2710",
            "calls": "call44abe0_2710"}


def free_clear_42073c() -> dict:
    """FUN_42073c free-clear (slice 404):
    eax=[0x465d54] edx=0 call 44dc8c
    (@0x42073d-44); [0x465d4c]=edx(0)
    (@0x420749); [0x465d54]=edx(0)
    (@0x42074f); ret."""
    return {"steps": ["load_d54", "free44dc8c_d54",
                      "zero_d4c", "zero_d54"]}


def finish_store_4208e0(edi: int) -> dict:
    """FUN_4208e0 finish store (slice 404):
    after 0xc-byte copy loop (@0x4208cb-
    de jl): [0x465d4c]=edi (@0x4208e0),
    [0x465d54]=edi (@0x4208e6), pops ret."""
    return {"stores": {0x465D4C: edi & 0xFFFFFFFF,
                        0x465D54: edi & 0xFFFFFFFF}}


def pair_refs_465d54() -> dict:
    """[0x465d54] refs (slice 404):
    x8: stores @4206e4(eax)/@420714(ebx)/
    @42074f(edx=0)/@4208e6(edi); loads
    @4206d2/@420730/@42073d/@4208bd."""
    return {"stores": [0x4206E4, 0x420714,
                       0x42074F, 0x4208E6],
            "loads": [0x4206D2, 0x420730,
                      0x42073D, 0x4208BD]}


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


def word14_get_446738(word14: int) -> int:
    """FUN_446738 word getter (slice 406):
    ax=word[eax+0x14] ret (@0x446738-3c).
    Upper eax preserved by mov %ax;
    sole caller 4206c0 masks &0xffff.
    Census: 1 E8 site @0x4206c5."""
    return word14 & 0xFFFF


def dword_pair_4467b0(dwordc: int,
                      dword10: int) -> dict:
    """Rect field pair (slice 406):
    4467b0 eax=[eax+0xc] ret; 4467b4
    [eax+0x10]=edx ret (setter);
    4467b8 eax=[eax+0x10] ret.
    Census 4467b0: 2 sites."""
    return {"get_c": dwordc & 0xFFFFFFFF,
            "get_10": dword10 & 0xFFFFFFFF}


def flag40_4467bc(byte18: int,
                  dx_arg: int) -> dict:
    """FUN_4467bc flag40 (slice 406):
    bl=sete(byte+0x18&0x40==0) bh=0
    (@0x4467bd-c4); dx16==0 -> orb
    $0x40 set bit (@0x4467d3); dx!=0 ->
    andb $0xbf clear (@0x4467cb);
    ret ebx=bl (@0x4467cf-d9).
    dx test is 16-bit (%dx)."""
    b = byte18 & 0xFF
    ret = 1 if (b & 0x40) == 0 else 0
    if (dx_arg & 0xFFFF) == 0:
        new = b | 0x40
    else:
        new = b & 0xBF
    return {"ret_bl": ret, "new_byte18": new}


def rectfit_gate_446744(bit8_set: bool,
                        sub_nonzero: bool) -> str:
    """FUN_446744 gate (slice 406):
    byte[obj+0x18]&0x08==0 je 4466dd
    (@0x446749-4d); edx=[obj+0xaa]==0
    je 4466dd (@0x44674f-57); else
    compute offsets (@0x446759+).
    Census: 3 E8 sites."""
    if bit8_set and sub_nonzero:
        return "compute"
    return "fallthrough_4466dd"


def _sar16_446744(v: int) -> int:
    """sar $0x10 of dword (slice 407)."""
    return _s32(v & 0xFFFFFFFF) >> 16


def _thalf_446744(v: int) -> int:
    """Trunc-half (slice 407):
    eax=v; edx=sar31(v); eax-=edx;
    sar1 (@0x44676f-74): bias gives
    trunc-toward-zero v/2."""
    return _trunc_div(v, 2)


def rectfit_compute_446744(obj6: int,
                           obj8: int,
                           sub_c: int,
                           sub_10: int,
                           sub_e: int,
                           sub_12: int,
                           obj_c_word: int) -> dict:
    """FUN_446744 compute (slice 407):
    gate s406 passed. x = sar16(obj+6)
    - sar16(sub+0xc) - thalf(sar16(sub
    +0x10)) -> word[obj] (@0x446759-7e);
    y = sar16(obj+8) - sar16(sub+0xe)
    - thalf(sar16(sub+0x12)) -> word
    [obj+2] (@0x446781-a0); then word
    [obj+2] -= word[obj+0xc]
    (@0x4467a4-a8, 16-bit sub)."""
    s16 = _sar16_446744
    x = s16(obj6) - s16(sub_c) - _thalf_446744(s16(sub_10))
    y = s16(obj8) - s16(sub_e) - _thalf_446744(s16(sub_12))
    y2 = (y - (obj_c_word & 0xFFFF)) & 0xFFFF
    return {"word0": x & 0xFFFF, "word2": y2}


def rectfit_fallback_4466dd(w8: int, wa: int,
                             wc: int) -> dict:
    """FUN_4466dd fallback (slice 408):
    shared tail of 446744 gate fail:
    ax=word[obj+8] -> word[obj] (@0x4466dd-
    e1); ax=word[obj+0xa] -> word[obj+2]
    (@0x4466e4-e8); word[obj+2] -= word
    [obj+0xc] (@0x4466ec-f0, same final
    sub as compute s407); pops ret."""
    return {"word0": w8 & 0xFFFF,
            "word2": ((wa & 0xFFFF) - (wc & 0xFFFF))
            & 0xFFFF}


def word16_pair_4466f8(wa: int,
                       dx: int) -> dict:
    """FUN_4466f8 pair set (slice 408):
    bx=word[obj+0xa]; word[obj+0x16]=dx
    (@0x4466f9-fd); edx-=ebx (full);
    word[obj+0x14]=dx (@0x446701-03);
    call 44671c (@0x446707)."""
    return {"word16": dx & 0xFFFF,
            "word14": (dx - (wa & 0xFFFF)) & 0xFFFF}


def word16_get_446710(word16: int) -> int:
    """FUN_446710 getter (slice 408):
    ax=word[eax+0x16] ret (@0x446710-14)."""
    return word16 & 0xFFFF


def fn44671c_gate(sub4_dword: int) -> str:
    """FUN_44671c entry gate (slice 408):
    edx=eax; eax=[obj+0x64]; eax=
    [eax+4] (no null check on first
    deref @0x446721-29); eax!=0 jne
    4467e9 walk, ==0 jmp 4467f5 test.
    Prefix setters 446718 ([obj+0x14]
    =dx) / 446740 ([obj+0xc]=edx) fall
    through into following bodies."""
    return ("walk_4467e9" if (sub4_dword & 0xFFFFFFFF) != 0
            else "test_4467f5")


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


def refcount48_inc_446844(word48: int) -> int:
    """FUN_446844 inc (slice 409):
    incw 0x48(%eax) ret (@0x446844-48)."""
    return (word48 + 1) & 0xFFFF


def refcount48_dec_44684c(word48: int) -> dict:
    """FUN_44684c dec (slice 409):
    dx=word[obj+0x48]-1 store; sete
    (@0x44684d-5c): 1 iff new==0."""
    new = (word48 - 1) & 0xFFFF
    return {"value": new, "is_zero": new == 0}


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


def insert_callers_44ea14() -> dict:
    """44ea14/44671c census (slice 411):
    FUN_44ea14 exactly 1 E8 caller
    @0x446836 (inside FUN_44671c find,
    sole insert path); FUN_44671c 5 E8
    callers @445193/@445452/@445539/
    @4466c3/@446707 (4466f8 tail).
    Byte scan + objdump grep agree."""
    return {"insert_sites": [0x446836],
            "find_sites": [0x445193, 0x445452,
                           0x445539, 0x4466C3, 0x446707]}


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


def findcall_gate_445193(stack_byte: int) -> dict:
    """Caller @445193 gate (slice 412):
    after 44668c call: testb $4,
    0x18(%esp) (@0x44518a) jne skip
    @445198 epilogue; ==0 bit clear
    falls to mov esi,eax call 44671c
    (@0x445191-93). Call iff bit2==0."""
    return {"call": (stack_byte & 0x4) == 0}


def findcall_gate_445539(byte18: int) -> dict:
    """Caller @445539/4466c3 gate (slice 412):
    call 446744 rectfit (@0x44551e /
    @4466a4 twin 44b244 path); testb
    $4,0x18(obj) (@0x445523) je skip;
    set: word14 = word16-word0xa
    (@0x445529-33); call 44671c
    (@0x445537-39). Steps modelled."""
    steps = ["call446744"]
    if (byte18 & 0x4) != 0:
        steps += ["compute_word14", "call44671c"]
    return {"steps": steps}


def findcall_loop_445452(n_nodes: int) -> dict:
    """Caller @445452 loop (slice 412):
    edx=[0x471698]; while edx!=0:
    eax=[edx] call 44671c; edx=[edx+4]
    (@0x445446-5c); then eax=0x471690
    call 44e670 clear (@0x44545e-63)."""
    return {"calls": n_nodes,
            "then": "clear44e670_471690"}


def rectset_44668c(dx: int, bx: int,
                     byte18: int,
                     w16: int) -> dict:
    """FUN_44668c rect set (slice 413):
    ecx=eax; word[obj+8]=dx (@0x44668f),
    word[obj+0xa]=bx (@0x446693); call
    446744 (@0x446697); edx=[obj+0x1a]
    +0x10 call 44b244 -> word[obj+0x68]
    (@0x44669c-a9); byte[obj+0x18]&4 set
    -> word[obj+0x14]=word[obj+0x16]-
    word[obj+0xa] (@0x4466b3-bd) call
    44671c (@0x4466c1-c3); ret."""
    steps = ["store_w8", "store_wa",
             "call446744", "call44b244_w68"]
    word14 = None
    if (byte18 & 0x4) != 0:
        word14 = ((w16 & 0xFFFF) - (bx & 0xFFFF)) & 0xFFFF
        steps += ["compute_word14", "call44671c"]
    return {"word8": dx & 0xFFFF,
            "word_a": bx & 0xFFFF,
            "word14": word14, "steps": steps}


def caller44517b_path(ebp_zero: bool,
                      reg_eax: int) -> dict:
    """Caller head path (slice 413):
    ebp==0 je direct @445158; else
    push0 push0 ebx&=ffff edx=ebp
    eax=obj ecx=0 call 445a70
    (@0x44515a-6a); eax==0 je direct
    @445171; !=0 xor eax ret $0xc
    early (@0x445173-78). Direct:
    44668c(sar16/movswl args) then
    s412 gate @445193."""
    if not ebp_zero and (reg_eax & 0xFFFFFFFF) != 0:
        return {"branch": "early_ret0",
                "steps": ["call445a70"]}
    return {"branch": "direct_44668c",
            "steps": ["call44668c", "gate445193"]}


def rects_overlap_44b244(ax: int, aw: int,
                         ay: int, ah: int,
                         bx: int, bw: int,
                         by: int, bh: int) -> dict:
    """FUN_44b244 overlap (slice 414):
    signed fields f0=sx word+0, hi of
    dword+2 = f2 (w), sar16 dword+0 =
    f1 (y), sar16 dword+4 = f3 (h).
    Checks in order (@0x44b247-292,
    AT&T cmp dst,src jl/jg signed):
    x_lo: ax+aw-1 < bx -> 0; x_hi:
    ax > bx+bw-1 -> 0; y_lo: ay+ah-1
    < by -> 0; y_hi: ay > by+bh-1
    -> 0; else 1 (setne normalize).
    No zero-size special case (cf
    44b2bc s214)."""
    if ax + aw - 1 < bx:
        return {"overlap": False, "fail": "x_lo"}
    if ax > bx + bw - 1:
        return {"overlap": False, "fail": "x_hi"}
    if ay + ah - 1 < by:
        return {"overlap": False, "fail": "y_lo"}
    if ay > by + bh - 1:
        return {"overlap": False, "fail": "y_hi"}
    return {"overlap": True, "fail": None}


def overlap_census_44b244() -> dict:
    """44b244 census (slice 415):
    8 E8 sites (byte scan + objdump
    agree): store-result sites
    @4453ee/@445546/@44666d/@4466a4
    (mov %ax,word[obj+0x68], rectfit
    twins s413); branch sites
    @410372/@411498/@426d76/@426dea
    (test %ax,%ax je). Sibling
    FUN_44b2bc (s214): 12 E8 sites."""
    return {"sites": [0x410372, 0x411498,
                      0x426D76, 0x426DEA,
                      0x4453EE, 0x445546,
                      0x44666D, 0x4466A4],
            "store_w68_sites": [0x4453EE, 0x445546,
                                0x44666D, 0x4466A4],
            "branch_sites": [0x410372, 0x411498,
                             0x426D76, 0x426DEA],
            "sibling_44b2bc_count": 12}


def separation_loop_410354(list_null: bool,
                           overlaps: list) -> dict:
    """FUN_410354 separation (slice 416):
    ecx=edx rectB; ebx=[eax+0x80]==0 ->
    eax=1 ret (@0x41035b-63 je 410387).
    Loop: edx=esp eax=[ebx] call 4267dc
    pack; 44b244(esp,ecx); ax!=0 ->
    eax=0 ret (@0x410365-7e); ==0:
    ebx=[ebx+4] next jne loop
    (@0x410380-85); exhausted eax=1."""
    if list_null:
        return {"branch": "ret1_empty"}
    for i, ov in enumerate(overlaps):
        if ov:
            return {"branch": "ret0_overlap", "index": i}
    return {"branch": "ret1_exhausted"}


def overlap_gate_426d76(overlap_ax: int,
                        ax_41583c: int) -> dict:
    """Caller @426d76 gate (slice 416):
    stack rect vs [0x4660d0] call
    44b244; test %ax je skip
    (@0x426d74-7e); set: ecx call
    41583c ax==0 je skip (@0x426d80-8a);
    set: call 4171b4 + 426c90
    (@0x426d8c-95). ax tests 16-bit."""
    steps = ["call44b244"]
    if (overlap_ax & 0xFFFF) != 0:
        steps.append("call41583c")
        if (ax_41583c & 0xFFFF) != 0:
            steps += ["call4171b4", "call426c90"]
    return {"steps": steps}


def unitgate2_41583c(ax_41f3e8: int, w74: int,
                     w11a: int, ax_432f64: int,
                     ax_4151ac_a: int, w11c: int,
                     ax_4151ac_b: int, d_e6: int,
                     w116: int) -> dict:
    """FUN_41583c unit gate (slice 417):
    ax=41f3e8(obj) cmp word74 jne ret0
    (@0x415842-4b); word11a==0 ret0
    (@0x41584d-55); 432f64 ax!=0 pass
    else 4151ac ax==0 ret0 (@0x415857-
    6d); word11c!=0 ret0 (@0x41586f-77);
    eax=1; 4151ac AGAIN ax!=0 ret0
    (@0x415891-9b); dword+e6==0 ret0
    (@0x41589d-a4); word116!=0 ret0
    (@0x4158a6-ae); else eax=1 ret.
    All ax tests 16-bit."""
    def z(v):
        return (v & 0xFFFF) == 0
    if (ax_41f3e8 & 0xFFFF) != (w74 & 0xFFFF):
        return {"branch": "key_mismatch", "value": 0}
    if z(w11a):
        return {"branch": "w11a_zero", "value": 0}
    if z(ax_432f64) and z(ax_4151ac_a):
        return {"branch": "both_zero", "value": 0}
    if not z(w11c):
        return {"branch": "w11c_nonzero", "value": 0}
    if not z(ax_4151ac_b):
        return {"branch": "second4151ac_nonzero", "value": 0}
    if (d_e6 & 0xFFFFFFFF) == 0:
        return {"branch": "e6_zero", "value": 0}
    if not z(w116):
        return {"branch": "w116_nonzero", "value": 0}
    return {"branch": "pass", "value": 1}


def cleanup4171b4(w10c: int, f_d6: int) -> dict:
    """FUN_4171b4 cleanup (slice 417):
    word[obj+0x10c]==0 -> ret
    (@0x4171b8-c0); ebx=[obj+0xd6]!=0
    call 41ef70(ebx) (@0x4171c2-ce);
    word[obj+0x10c]=0 (@0x4171d5);
    call 414744(obj) (@0x4171de)."""
    if (w10c & 0xFFFF) == 0:
        return {"steps": []}
    steps = []
    if (f_d6 & 0xFFFFFFFF) != 0:
        steps.append("call41ef70_d6")
    steps += ["zero_w10c", "call414744"]
    return {"steps": steps}


def activate4171e8(w102: int, f_d6: int) -> dict:
    """FUN_4171e8 activate (slice 417):
    word[obj+0x102]!=0 -> ret
    (@0x4171ec-f4 jne); ==0: word=
    1 (@0x4171f6), eax=[obj+4] call
    44684c (@0x4171ff-202); ebx=
    [obj+0xd6]!=0 call 41c84c
    (@0x417207-13); ret."""
    if (w102 & 0xFFFF) != 0:
        return {"steps": []}
    steps = ["set_w102_1", "call44684c_f4"]
    if (f_d6 & 0xFFFFFFFF) != 0:
        steps.append("call41c84c_d6")
    return {"steps": steps}


def tailchain_426c90(ax_41583c: int,
                     ax_4170b0: int,
                     ax_44e99c: int) -> dict:
    """FUN_426c90 tail chain (slice 418):
    ebx=eax; call 41583c ax==0 -> ret
    (@0x426c94-9c); call 4170b0 ax==0
    -> ret (@0x426ca0-a8); eax=0x4661d8
    edx=obj call 44e99c ax!=0 -> ret
    member (@0x426caa-b9); else call
    44e2d8 insert @same head, call
    44e708 count -> [0x4661f0]
    (@0x426cbb-d1). ax tests 16-bit."""
    steps = ["call41583c"]
    if (ax_41583c & 0xFFFF) == 0:
        return {"branch": "gate1_fail", "steps": steps}
    steps.append("call4170b0")
    if (ax_4170b0 & 0xFFFF) == 0:
        return {"branch": "gate2_fail", "steps": steps}
    steps.append("call44e99c_member")
    if (ax_44e99c & 0xFFFF) != 0:
        return {"branch": "member_skip", "steps": steps}
    steps += ["call44e2d8_insert", "call44e708_count",
              "store_4661f0"]
    return {"branch": "inserted", "steps": steps}


def rebuild426cdc_steps() -> dict:
    """FUN_426cdc neighbour (slice 418):
    call 41f3e8; edx=0x41713c cb;
    cwtl; call 41729c walker (s371);
    eax=0x4661d8 edx=0 call 44e670
    clear; [0x4661f0]=0; call 42c048
    (@0x426cdd-426d05)."""
    return {"cb": 0x41713C, "head": 0x4661D8,
            "steps": ["call41f3e8", "call41729c_cb",
                      "call44e670_clear", "zero_4661f0",
                      "call42c048"]}


def gatehead_4158c0(ax_41f3e8: int, w74: int,
                    w11a: int, ax_432f64: int,
                    ax_4151ac: int,
                    w11c: int) -> dict:
    """FUN_4158c0 gate head (slice 419):
    first half of s417 gate: 41f3e8 ax
    vs word74 mismatch -> 0 (@0x4158c3-
    cc jne 415901); word11a==0 -> 0
    (@4158ce-d6); 432f64 ax!=0 pass
    else 4151ac ax==0 -> 0 (@4158d8-ee);
    word11c!=0 -> 0 (@4158f0-f8);
    else eax=1 ret (@4158fa-900)."""
    def z(v):
        return (v & 0xFFFF) == 0
    if (ax_41f3e8 & 0xFFFF) != (w74 & 0xFFFF):
        return {"branch": "key_mismatch", "value": 0}
    if z(w11a):
        return {"branch": "w11a_zero", "value": 0}
    if z(ax_432f64) and z(ax_4151ac):
        return {"branch": "both_zero", "value": 0}
    if not z(w11c):
        return {"branch": "w11c_nonzero", "value": 0}
    return {"branch": "pass", "value": 1}


def gate2_4170b0(ax_4158c0: int, w11c: int,
                 ax_4151ac: int, d_e6: int,
                 w116: int,
                 ax_446860: int) -> dict:
    """FUN_4170b0 gate2 (slice 419):
    ebx=obj; 4158c0 ax==0 -> xor ret
    (@0x4170b8-c0 je 4170f2); word11c
    !=0 -> 0 (@4170c2-ca); 4151ac
    ax!=0 -> 0 (@4170cc-d6); dword+e6
    ==0 -> 0 (@4170d8-df); word116!=0
    -> 0 (@4170e1-e9); eax=1 side
    effects: word+0x104=1, 4466cc,
    44667c, 446860 ax!=0 -> 44684c
    (@4170eb-417128); eax=1 ret."""
    def z(v):
        return (v & 0xFFFF) == 0
    if z(ax_4158c0):
        return {"branch": "head_zero", "value": 0, "steps": []}
    if not z(w11c):
        return {"branch": "w11c_nonzero", "value": 0, "steps": []}
    if not z(ax_4151ac):
        return {"branch": "p1ac_nonzero", "value": 0, "steps": []}
    if (d_e6 & 0xFFFFFFFF) == 0:
        return {"branch": "e6_zero", "value": 0, "steps": []}
    if not z(w116):
        return {"branch": "w116_nonzero", "value": 0, "steps": []}
    steps = ["set_w104_1", "call4466cc", "call44667c",
             "call446860"]
    if not z(ax_446860):
        steps.append("call44684c")
    return {"branch": "pass", "value": 1, "steps": steps}


def member_44e99c(datums: list,
                  key_edx: int) -> dict:
    """FUN_44e99c membership (slice 419):
    eax=[head+8] first; loop: eax==0
    -> eax=0 ret (@0x44e99c-a1/b5);
    cmp (%eax),%edx jne advance
    eax=[eax+4] (@0x44e9a3-b3); equal
    -> eax=1 ret (@0x44e9a8-ad).
    Full-dword datum comparison."""
    key = key_edx & 0xFFFFFFFF
    for i, d in enumerate(datums):
        if (d & 0xFFFFFFFF) == key:
            return {"found": True, "index": i}
    return {"found": False, "index": -1}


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


def rectset_from_rect_44667c(word0: int,
                             dword0: int) -> dict:
    """FUN_44667c rect unpack (slice 421):
    ebx=sar16([edx] dword) (@0x44667d-7f);
    edx=movswl word[edx] (@0x446682);
    call 44668c(obj) s413 with dx=field0
    bx=field1. Stores low16s there."""
    return {"dx": word0 & 0xFFFF,
            "bx": (_s32(dword0 & 0xFFFFFFFF) >> 16) & 0xFFFF}


def refcount48_nonzero_446860(word48: int) -> int:
    """FUN_446860 (slice 421):
    cmpw $0,0x48(%eax) setne/and/setne
    xor ah (@0x446860-72): 1 iff
    (word48&0xffff)!=0 else 0 (16-bit)."""
    return 1 if (word48 & 0xFFFF) != 0 else 0


def refcount48_zero_446874(word48: int) -> int:
    """FUN_446874 (slice 421):
    cmpw $0,0x48 sete xor ah
    (@0x446874-7e): 1 iff word==0."""
    return 1 if (word48 & 0xFFFF) == 0 else 0


def overlap_state_446880(word48: int,
                         word68: int) -> dict:
    """FUN_446880 state (slice 421):
    word48!=0 -> xor ret (@0x446880-85
    jne 446894); word68==0 -> xor ret
    (@0x446887-8c je); else eax=1
    (@0x44688e-93). 16-bit cmps."""
    if (word48 & 0xFFFF) != 0:
        return {"branch": "w48_nonzero", "value": 0}
    if (word68 & 0xFFFF) == 0:
        return {"branch": "w68_zero", "value": 0}
    return {"branch": "pass", "value": 1}


def subobj_word0_get_446898(word0: int) -> int:
    """FUN_446898 subobj getter (slice 422):
    eax=[eax+0xaa]; ax=word[eax]; ret
    (@0x446898-a1). No null check on
    subobj. Sole caller @0x41c202:
    eax=[esi+4], edx=0, ax -> dx for
    440db8 cbmp-by-id (s106)."""
    return word0 & 0xFFFF


def field7e_get_4468a4(dword7e: int) -> int:
    """FUN_4468a4 field getter (slice 422):
    eax=[eax+0x7e] ret (@0x4468a4-a7)."""
    return dword7e & 0xFFFFFFFF


def getter_census_446898() -> dict:
    """Getter census (slice 422):
    446898 x1 @41c202; 4468a4 x4
    @42855e/@43ef8d/@43f2b8/@446cfe;
    446860 x12; 446880 x3 (E8 scan)."""
    return {"subobj_sites": [0x41C202],
            "field7e_sites": [0x42855E, 0x43EF8D,
                              0x43F2B8, 0x446CFE],
            "ref48_sites": 12, "overlap_sites": 3}


def timer_clear_4468a8(f60: int) -> dict:
    """FUN_4468a8 timer clear (slice 423):
    edx=obj; ebx=[obj+0x60]==0 -> ret
    (@0x4468ac-b1 je 4468c7); else call
    443d84(ebx) cancel (@0x4468b3-b5),
    [obj+0x60]=0 (@0x4468ba), word[obj
    +0x1e]=1 (@0x4468c1); ret. 0 E8
    callers (indirect entry)."""
    if (f60 & 0xFFFFFFFF) == 0:
        return {"steps": []}
    return {"steps": ["call443d84_f60", "zero_f60",
                      "set_word1e_1"]}


def flags18_get_4468cc(word18: int) -> int:
    """FUN_4468cc flags getter (slice 423):
    ax=word[obj+0x18] ret (@0x4468cc-d0).
    0 E8 callers."""
    return word18 & 0xFFFF


def sprite_resolve_4468d4(first_mask_nonzero: bool,
                          ebx_zero: bool,
                          reload_mask_nonzero: bool,
                          al_442bc0: int) -> dict:
    """FUN_4468d4 sprite resolve (slice 423):
    testw $0x1010,word[obj+0x18] !=0 ->
    ebx=[obj+0x7e] (@0x4468db-e6); ==0 ->
    dx=word[[obj+0xaa]] eax=[obj+0xa2]
    call 440db8 -> ebx (@0x4468e8-902).
    ebx==0 -> al=0 ret (@0x446904-0d).
    Else call 442bc0(ebx,esi=arg)
    (@0x44690e-12), dl=al; si=word18
    reload test $0x1010: ==0 -> call
    4411c4(ebx) (@0x44691d-26); al=dl
    ret (@0x44692b-30). 1 E8 @446980."""
    steps = ["use_f7e" if first_mask_nonzero
             else "load440db8"]
    if ebx_zero:
        return {"branch": "ret_al0", "al": 0,
                "steps": steps + ["ret_al0"]}
    steps.append("call442bc0")
    if not reload_mask_nonzero:
        steps.append("call4411c4")
    return {"branch": "done", "al": al_442bc0 & 0xFF,
            "steps": steps}


def pixel_index_442bc0(sar16_rect0: int,
                       pitch: int,
                       movswl_word0: int,
                       base: int) -> int:
    """FUN_442bc0 pixel index (slice 424):
    ecx=sar16([edx] dword) (@0x442bf5-fa);
    esi=[ebx+0x10] pitch; ecx*=esi
    (@0x442bf7-fd); edx=movswl word[edx]
    (@0x442c00); eax=base+edx; byte at
    [ecx+eax] (@0x442c03-08)."""
    return (sar16_rect0 * pitch + movswl_word0
            + base) & 0xFFFFFFFF


def pixel_read_442bc0(ax_441164: int,
                      ax_44f258: int,
                      f28_zero: bool) -> dict:
    """FUN_442bc0 pixel read (slice 424):
    ebx=eax; call 441164 validate
    (@0x442bc7-cc) eax==0 -> al=0 ret;
    call 44f258 (@0x442bd6-db) eax==0:
    [ebx+0x28]!=0 call 440500, al=0
    (@0x442bdf-ef); else pixel byte
    (@0x442bf5-c16), [ebx+0x28]!=0
    call 440500, al=dl pixel ret."""
    steps = ["call441164"]
    if (ax_441164 & 0xFFFFFFFF) == 0:
        return {"branch": "validate_fail", "al": 0,
                "steps": steps}
    steps.append("call44f258")
    if (ax_44f258 & 0xFFFFFFFF) == 0:
        if not f28_zero:
            steps.append("call440500_f28")
        return {"branch": "surface_fail", "al": 0,
                "steps": steps}
    steps.append("pixel_read")
    if not f28_zero:
        steps.append("call440500_f28")
    return {"branch": "pixel", "steps": steps}


def node_release_4411c4(node_zero: bool,
                        f1c_zero: bool,
                        byte18: int) -> dict:
    """FUN_4411c4 node release (slice 424):
    eax==0 ret (@0x4411c9-cb); edx=
    [obj+0x1c]!=0 call 443540(edx)
    (s363 release) jmp free
    (@0x4411cd-d6/4411fc); ==0:
    byte[obj+0x18]&1 set -> eax=
    [obj+0x20] call 44dc8c free
    (@0x4411dd-e6); clear & bit1 set
    -> eax=[obj+0x28] vcall *[eax]+8
    (@0x4411ed-f9); all paths end
    44dc8c(obj) free (@0x4411fc-fe)."""
    if node_zero:
        return {"steps": []}
    if not f1c_zero:
        return {"steps": ["call443540_f1c",
                          "free44dc8c_node"]}
    if (byte18 & 0x1) != 0:
        return {"steps": ["free44dc8c_f20",
                          "free44dc8c_node"]}
    if (byte18 & 0x2) != 0:
        return {"steps": ["vcall_f28_slot8",
                          "free44dc8c_node"]}
    return {"steps": ["free44dc8c_node"]}


def release_census_4411c4() -> dict:
    """Release/pixel census (slice 425):
    FUN_4411c4 (s424) 92 E8 sites
    (byte scan + objdump agree);
    FUN_442bc0 exactly 1 @0x446912
    (inside sprite resolve s423);
    neighbour FUN_4411b0 x18."""
    return {"release_count": 92,
            "pixel_sites": [0x446912],
            "release28_count": 18}


def release28_4411b0(f28_zero: bool) -> dict:
    """FUN_4411b0 release28 (slice 425):
    edx=[obj+0x28]; ==0 -> pop ret
    (@0x4411b1-bf); !=0 eax=edx call
    440500 (@0x4411b8-ba); ret."""
    if f28_zero:
        return {"steps": []}
    return {"steps": ["call440500_f28"]}


def release_call_402d93() -> dict:
    """Caller @402d93 pattern (slice 426):
    eax=esi call 441974 (@0x402d8c);
    eax=esi call 4411c4 release, result
    ignored (@0x402d91-93); add $0xc
    cleanup epilogue (@0x402d98)."""
    return {"steps": ["call441974", "release4411c4"]}


def release_call_41c4c5(f14_dword: int) -> dict:
    """Caller @41c4c5 pattern (slice 426):
    ecx=[ebx+0x14] test je skip
    (@0x41c4bc-c1); !=0: eax=ecx call
    4411c4 (@0x41c4c3-c5); [ebx+0x14]
    =0 zero (@0x41c4ca)."""
    if (f14_dword & 0xFFFFFFFF) == 0:
        return {"steps": []}
    return {"steps": ["release4411c4_f14", "zero_f14"]}


def release_call_411152() -> dict:
    """Caller @411152 pattern (slice 426):
    eax=ebp call 4411c4 (@0x411150-52);
    eax=1, word[esi+0xa6]=1
    (@0x411157-5c); add $8 epilogue."""
    return {"steps": ["release4411c4", "ret1_set_wa6"]}


def attach_call_402d8c(obj_eax: int,
                       ecx_ptr: int) -> dict:
    """Caller @402d8c composition (slice 427):
    eax=esi(obj) xor edx=0 call 441974
    (@0x402d88-8c); defaults s259:
    edi=edx==0 -> eax obj (@0x44198a-8e),
    esi=ecx==0 -> 0x461d84 (@0x441990-94);
    then release 4411c4(obj) (@402d93,
    s426 pattern, result ignored)."""
    edi, esi = attach_defaults_441974(obj_eax, 0, ecx_ptr)
    return {"edi": edi, "esi": esi,
            "steps": ["call441974", "release4411c4"]}


def attach_census_441974() -> dict:
    """FUN_441974 census (slice 427):
    13 E8 sites (byte scan + objdump):
    402d72/402d8c/402e16/402e33/41113d/
    411266/4129b6/4129c2/441966/44196e/
    44523c/4481b1/448748."""
    return {"count": 13,
            "sites": [0x402D72, 0x402D8C, 0x402E16,
                      0x402E33, 0x41113D, 0x411266,
                      0x4129B6, 0x4129C2, 0x441966,
                      0x44196E, 0x44523C, 0x4481B1,
                      0x448748]}


def attach_call_445234() -> dict:
    """Caller @445234 shape (slice 428):
    push $1; ebx=[0x461cbc] fullscreen
    surface (s356); call 441974; ret $0xc
    (@0x445234-41). This VA is stored as
    default fn ptr @445131 mov $445234."""
    return {"push": 1, "ebx_global": 0x461CBC,
            "steps": ["push1", "load_ebx_461cbc",
                      "call441974", "ret_c"]}


def attach_call_41113d() -> dict:
    """Caller @41113d shape (slice 428):
    push $1; ecx=esp+4 (rect out);
    ebx=[0x464340] primary surface;
    edx=0 rect default; call 441974
    (@0x41112f-3d)."""
    return {"push": 1, "edx": 0,
            "ebx_global": 0x464340,
            "steps": ["push1", "lea_ecx_esp4",
                      "load_ebx_464340", "call441974"]}


def attach_thunk_4129b4() -> dict:
    """Thunk @4129b4 (slice 428):
    push $1; call 441974; ret $0xc
    (@0x4129b4-bb), register args
    passthrough from caller frame."""
    return {"push": 1,
            "steps": ["push1", "call441974", "ret_c"]}


def fullscreen_store_4401b9(eax: int) -> dict:
    """[0x461cbc] store (slice 429):
    eax=node from 440b24 (@0x4401b4);
    [0x461cbc]=eax (@0x4401b9); eax==0
    -> error path push [0x469018]
    (@0x4401be-c2); !=0 jne ok
    @4401d9. Twin store @4402ad via
    440bb0 (@0x440292-ad, assert2710
    on zero @4402ba)."""
    if (eax & 0xFFFFFFFF) == 0:
        return {"store": 0x461CBC, "branch": "error"}
    return {"store": 0x461CBC, "branch": "ok"}


def fullscreen_refs_461cbc() -> dict:
    """[0x461cbc] census (slice 429):
    objdump refs x43: stores x2
    (@4401b9/@4402ad), mov loads x30,
    cmp fullscreen checks (s356
    @441231/@4414f9/@4416d1/@441a94
    + more) the remainder."""
    return {"stores": [0x4401B9, 0x4402AD],
            "mov_loads": 30, "total_refs": 43}


def create_surface_44014d(hr_eax: int) -> dict:
    """Creator head (slice 430):
    ecx=[0x461d20] push; eax=[0x469020]
    push; call *[vtable+0x7c] (@0x44014d-
    5c, QueryInterface slot — R1 s430
    proved iface addr); eax==0 ->
    success pack+build+store461cbc
    (@0x440161-63 je 440194); !=0 ->
    call *[iface+8] release ([0x469018]
    @0x440165-
    73), assert 44abe0(msg 0x45cb28,
    code 2) (@0x440176-85), ret."""
    if (hr_eax & 0xFFFFFFFF) == 0:
        return {"branch": "success",
                "steps": ["pack44b0b0", "build440b24",
                          "store461cbc"]}
    return {"branch": "fail_assert",
            "steps": ["call_vfunc8_release",
                      "assert44abe0_45cb28"]}


def create_success_args(stack_arg: int,
                        di_word: int) -> dict:
    """Success pack args (slice 430):
    ecx=[esp+0xa] sar16 (@0x440194-a0);
    eax=movswl %di push (@0x440198-9f);
    44b0b0 pack then 440b24 build."""
    return {"sar_arg": _s32(stack_arg & 0xFFFFFFFF) >> 16,
            "word_di": _s16(di_word & 0xFFFF)}


def assert_strings_45cb18() -> dict:
    """Assert strings (slice 431):
    0x45cb18='GetAttachedSurf' (slot30
    fail @0x440107), 0x45cb28='SetPal'
    (QI7c fail @0x440177), 0x45cb30=
    'CreateSurf[1]' (next string,
    double-null padded @0x45cb28)."""
    return {0x45CB18: "GetAttachedSurf",
            0x45CB28: "SetPal",
            0x45CB30: "CreateSurf[1]"}


def creator_flow_4400e4(hr_slot30: int,
                        w461cc8: int) -> dict:
    """Creator flow (slice 431):
    push $0x469020 out, ecx=local,
    eax=[0x469018] call *[vt+0x30]
    (@0x4400e4-ff); hr!=0 -> assert
    44abe0(0x45cb18 GetAttachedSurf,2)
    ret (@0x440106-23); hr==0 ->
    word[0x469098]=1 (@0x440124),
    call 440510 init [0x469018]
    (@0x440139-3e); word[0x461cc8]!=0
    -> jne success @440194 skip QI;
    ==0 -> fallthrough QI7c @44014d
    (s430 create_surface)."""
    if (hr_slot30 & 0xFFFFFFFF) != 0:
        return {"branch": "assert_getattached",
                "steps": ["call_vfunc30",
                          "assert44abe0_45cb18"]}
    steps = ["set_flag469098", "call440510_init"]
    if (w461cc8 & 0xFFFF) != 0:
        steps.append("skip_qi7c_success")
        return {"branch": "direct_success", "steps": steps}
    steps.append("qi7c_create")
    return {"branch": "qi_create", "steps": steps}


def gateword_set_43ff80(cl: int,
                        dx: int) -> dict:
    """FUN_43ff80 gate setter (slice 432):
    esi=1; test $2,%cl (@0x43ff7b-7e)
    set -> word[0x461cc8]=1 jmp end
    (@0x43ff80-89); clear -> word =
    dx (xor-zeroed @0x43ff6d, always 0
    at this site) (@0x43ff8b); test $1,%cl
    (@0x43ff92-95) set -> esi=2
    (@0x43ff97). dx here is 0."""
    if (cl & 0x2) != 0:
        return {"word_c8": 1, "mode_esi": 1}
    mode = 2 if (cl & 0x1) != 0 else 1
    return {"word_c8": dx & 0xFFFF, "mode_esi": mode}
    # dx is 0 at the binary site (xor @43ff6d)


def creator_pre_4400df(esi_signed: int) -> dict:
    """Creator pre-branch (slice 432):
    test eax (440510 result?) jne
    @440238 (@0x4400d7-d9); cmp $1,%esi
    jle signed 44012f (@0x4400df-e2):
    <=1 -> [0x469020]=[0x469018] copy
    (@0x44012f-34) then init @440139;
    >1 -> slot30 QI path @4400e4 (s431)."""
    if _s32(esi_signed & 0xFFFFFFFF) <= 1:
        return {"branch": "copy_iface",
                "steps": ["copy_469018_to_469020",
                          "call440510_init"]}
    return {"branch": "qi30_path",
            "steps": ["call_vfunc30"]}


def gateword_census_461cc8() -> dict:
    """461cc8/469020 census (slice 432):
    word[461cc8] stores @43ff80(1)/
    @43ff8b(dx), cmp sites @43ffe9/
    44002e/440143/440bd1/440c72;
    [469020] refs x6 (push out, copy
    store @440134, loads @440153/
    4401d9/440332/44036c)."""
    return {"stores": [0x43FF80, 0x43FF8B],
            "cmp_sites": [0x43FFE9, 0x44002E,
                          0x440143, 0x440BD1,
                          0x440C72],
            "iface_refs": 6}


def gateword_mode_43ffe9(word_c8: int) -> dict:
    """Mode select @43ffe9 (slice 433):
    cmpw $0,0x461cc8 je 43fffa
    (@0x43ffe9-f1); !=0 eax=8
    (@0x43fff3); ==0 eax=0x11
    (@0x43fffa); push eax (@43ffff)."""
    if (word_c8 & 0xFFFF) != 0:
        return {"arg": 8}
    return {"arg": 0x11}


def gateword_skip_44002e(word_c8: int) -> str:
    """Skip gate @44002e (slice 433):
    cmpw $0,0x461cc8 jne 44006d
    (@0x44002e-36); ==0 enter block
    push $8... @440038. 16-bit cmp."""
    return ("skip_block" if (word_c8 & 0xFFFF) != 0
            else "enter_block")


def open_gate_440bd1(word_c8: int,
                     edi_val: int,
                     byte74: int) -> dict:
    """Open gate @440bd1 (slice 433):
    edi==0 (full) -> edi=8 default
    (@0x440bc8-cc); cmpw word461cc8
    !=0 jne exit 440d10 (@0x440bd1-d9);
    byte[esp+0x74]&2==0 je exit
    (@0x440bdf-e4); else continue
    ebx=0x6c (@0x440bea). Twin cmp
    @440c72 same jne exit shape."""
    edi_eff = 8 if (edi_val & 0xFFFFFFFF) == 0 else (edi_val & 0xFFFFFFFF)
    if (word_c8 & 0xFFFF) != 0:
        return {"branch": "exit_440d10", "edi": edi_eff}
    if (byte74 & 0x2) == 0:
        return {"branch": "exit_440d10", "edi": edi_eff}
    return {"branch": "continue_6c", "edi": edi_eff}


def assert_strings_45cb88() -> dict:
    """Assert strings (slice 434):
    0x45cafc='SetCoopLevel' (vfunc50
    fail @0x440012), 0x45cb88=
    'CreateSurf' (vfunc18 fail
    @0x440c58), 0x45cb94='SetPal'
    (QI7c fail @0x440cb0, second copy)."""
    return {0x45CAFC: "SetCoopLevel",
            0x45CB88: "CreateSurf",
            0x45CB94: "SetPal"}


def mode_consumer_440000(hr_eax: int) -> dict:
    """Mode consumer @440000 (slice 434):
    mode arg pushed by s433 (8/0x11);
    ecx=[0x469090], push ebp, call
    *[vt+0x50] (@0x440000-0a); eax==0
    -> je gateword-skip @44002e
    (@0x44000d-0f); !=0 -> assert
    44abe0(0x45cafc SetCoopLevel, 2,
    [0x46901c]) (@0x440011-1f), ret."""
    if (hr_eax & 0xFFFFFFFF) == 0:
        return {"branch": "to_gateword_skip_44002e",
                "steps": ["call_vfunc50_469090"]}
    return {"branch": "fail_assert",
            "steps": ["call_vfunc50_469090",
                      "assert44abe0_45cafc"]}


def open_tail_440bea(byte75: int, ecx_val: int,
                     hr18: int, word_c8: int) -> dict:
    """Open tail @440bea (slice 434):
    memset44fa50(esp,0,0x40,ebx=0x6c);
    [esp]=0x6c, [esp+4]=7, [esp+0x68]=
    ecx (post-call ecx) (@0x440bea-12);
    byte[esp+0x75]&0x80==0 ->
    [esp+0x68]=0x840 (@0x440c16-1b);
    sar16 pushes + call *[vt+0x18] on
    [0x469090] (@0x440c23-4b); hr!=0
    -> assert 45cb88 CreateSurf, jmp
    exit440d10 (@0x440c50-6d); hr==0
    -> twin cmp @440c72 word!=0 jne
    exit440d10; ==0 qi7c @440c80."""
    slot68 = (ecx_val & 0xFFFFFFFF)
    if (byte75 & 0x80) == 0:
        slot68 = 0x840
    if (hr18 & 0xFFFFFFFF) != 0:
        return {"slot68": slot68,
                "branch": "assert_createsurf_exit",
                "steps": ["memset44fa50", "slot68_default",
                          "call_vfunc18_469090",
                          "assert44abe0_45cb88"]}
    if (word_c8 & 0xFFFF) != 0:
        return {"slot68": slot68, "branch": "twin_exit",
                "steps": ["memset44fa50", "slot68_default",
                          "call_vfunc18_469090"]}
    return {"slot68": slot68, "branch": "qi7c_continue",
            "steps": ["memset44fa50", "slot68_default",
                      "call_vfunc18_469090"]}


def open_qi7c_440c92(hr7c: int) -> dict:
    """Open QI7c @440c80 (slice 434):
    edx=[0x461d20], call *[vt+0x7c]
    (@0x440c80-92); hr==0 -> build
    440b24(esi,edi,0,0) (@0x440ccd-d5);
    !=0 -> ebx&=0xff, release vfunc+8
    on saved iface slot ([esp+0x6c]),
    assert 45cb94 SetPal, xor eax,
    jmp 440d83 (@0x440c9b-cc)."""
    if (hr7c & 0xFFFFFFFF) == 0:
        return {"branch": "build440b24",
                "steps": ["call_vfunc7c", "build440b24"]}
    return {"branch": "assert_setpal_ret0",
            "steps": ["call_vfunc7c", "call_vfunc8_release",
                      "assert44abe0_45cb94", "xor_eax_jmp440d83"]}


def open_build2_440ccd(node_eax: int, byte18: int,
                       iface_slot: int) -> dict:
    """First build result @440ccd (slice 435):
    440b24(eax=esi,ebx=edi,ecx=edx=0);
    node==0 -> release vfunc+8 on saved
    iface slot [esp+0x6c], xor eax, ret
    (@0x440ce2-f9); !=0 -> byte[node+0x18]
    |=2, [node+0x28]=iface slot, [esp+0x70]
    =0 (@0x440cfa-d0c), fall to exit gate."""
    if (node_eax & 0xFFFFFFFF) == 0:
        return {"branch": "release_ret0",
                "steps": ["call_vfunc8_release", "xor_eax_ret"]}
    return {"branch": "build_ok",
            "byte18": (byte18 | 0x2) & 0xFF,
            "store28": iface_slot & 0xFFFFFFFF, "word70": 0}


def open_exit_decide_440d10(byte74: int, word70: int) -> dict:
    """Common exit gate @440d10 (slice 435):
    testb $2,[esp+0x74] je alloc (@0x440d10-
    15); cmpw $0,[esp+0x70] je return_ebp
    (@0x440d17-1d, 16-bit word); else alloc
    @440d1f. Slot70 init 1 (@0x440bc0),
    zeroed by build_ok (s435 above)."""
    if (byte74 & 0x2) != 0 and (word70 & 0xFFFF) == 0:
        return {"branch": "return_ebp_440d81"}
    return {"branch": "alloc_440d1f"}


def open_alloc_440d1f(dword2: int, dword4: int,
                      edi_val: int, alloc_eax: int) -> dict:
    """Alloc path @440d1f (slice 435):
    edx=sar16full[dword2]*sar16full[dword4]
    *edi (32-bit imul wrap), shr $3 logical,
    call 44dc6c(1,size) (@0x440d1f-39);
    alloc==0 -> assert 44abe0(0x2710,
    [0x4714b8]), xor eax ret (@0x440d40-5f);
    !=0 -> build2 size (sar*dword2*edi)>>3
    logical (@0x440d60-72)."""
    size = (((_s32(dword2 & 0xFFFFFFFF) >> 16)
             * (_s32(dword4 & 0xFFFFFFFF) >> 16)
             * _s32(edi_val & 0xFFFFFFFF)) & 0xFFFFFFFF) >> 3
    if (alloc_eax & 0xFFFFFFFF) == 0:
        return {"size": size, "branch": "assert2710_ret0"}
    size2 = (((_s32(dword2 & 0xFFFFFFFF) >> 16)
              * _s32(edi_val & 0xFFFFFFFF)) & 0xFFFFFFFF) >> 3
    return {"size": size, "branch": "build2_440d60",
            "size2": size2}


def open_build2_result_440d77(node2_eax: int,
                              byte18: int) -> dict:
    """Second build result @440d72 (slice 435):
    440b24(esi,edi,ecx=alloc,edx=size2);
    node2==0 -> je epilogue 440d83 ret0
    (@0x440d77-7b); !=0 -> orb $1,[node+0x18],
    mov ebp->eax ret (@0x440d7d-81)."""
    if (node2_eax & 0xFFFFFFFF) == 0:
        return {"branch": "ret0_440d83"}
    return {"branch": "return_node",
            "byte18": (byte18 | 0x1) & 0xFF}


def gateblock54_440038(hr_eax: int) -> dict:
    """Gate block @440038 (slice 436):
    entered when word[0x461cc8]==0
    (s433 skip gate); push $8, push
    edi, ecx=stack arg, eax=[0x469090],
    call *[vt+0x54] (@0x440038-48);
    hr==0 -> je continue @44006d
    (@0x44004b-4d); !=0 -> assert
    44abe0(0x45cb0c SetDispMode, 2,
    [0x46901c]) ret (@0x44004f-6c)."""
    if (hr_eax & 0xFFFFFFFF) == 0:
        return {"branch": "continue_44006d",
                "steps": ["call_vfunc54_469090"]}
    return {"branch": "assert_ret",
            "steps": ["call_vfunc54_469090",
                      "assert44abe0_45cb0c"]}


def creator_struct_init_44006d(esi_val: int) -> dict:
    """Struct init @44006d (slice 436):
    memset44fa50(0x469024,0,0x6c);
    [0x469024]=0x6c, [0x469028]=1,
    [0x46908c]=0x200 (@0x44006d-98);
    cmp $1,%esi jle signed skip
    (@0x44009e-a0); esi>1 ->
    [0x469028]=0x21, [0x46908c]=0x218,
    [0x469038]=esi-1 (@0x4400a2-bb)."""
    stores = {0x469024: 0x6C, 0x469028: 1, 0x46908C: 0x200}
    if _s32(esi_val & 0xFFFFFFFF) <= 1:
        return {"branch": "base_only", "stores": stores}
    stores[0x469028] = 0x21
    stores[0x46908C] = 0x218
    stores[0x469038] = (_s32(esi_val & 0xFFFFFFFF) - 1) & 0xFFFFFFFF
    return {"branch": "extended", "stores": stores}


def creator_vfunc18_4400c0(hr_eax: int) -> dict:
    """Struct-apply call @4400c0 (slice 436):
    push $0, push $0x469018, push
    $0x469024 struct, eax=[0x469090],
    call *[vt+0x18] (@0x4400c0-d4);
    hr!=0 -> jne error @440238
    (@0x4400d7-d9); hr==0 -> s432
    pre-branch @4400df (esi<=1 copy)."""
    if (hr_eax & 0xFFFFFFFF) != 0:
        return {"branch": "error_440238",
                "steps": ["call_vfunc18_469090"]}
    return {"branch": "prebranch_4400df",
            "steps": ["call_vfunc18_469090"]}


def error_retry_440238(hr2_eax: int) -> dict:
    """Creator error retry @440238 (slice 437):
    entered from vfunc18 fail @4400d9;
    restores BASE struct stores
    [0x469024]=0x6c,[0x469028]=1,
    [0x46908c]=0x200 (@0x440238-67),
    re-calls *[vt+0x18] on [0x469090]
    (@0x44026d); hr==0 -> je init/open
    @440292 (440510 ebx=0x8002, then
    440bb0); !=0 -> assert 44abe0
    (0x45cb30 CreateSurf[1], 2,
    [0x46901c]) ret (@0x440274-91)."""
    stores = {0x469024: 0x6C, 0x469028: 1, 0x46908C: 0x200}
    if (hr2_eax & 0xFFFFFFFF) == 0:
        return {"branch": "init_and_open", "stores": stores,
                "steps": ["restore_base_stores",
                          "call_vfunc18_469090",
                          "call440510_init8002",
                          "call440bb0_open"]}
    return {"branch": "assert_createsurf1_ret",
            "stores": stores,
            "steps": ["restore_base_stores",
                      "call_vfunc18_469090",
                      "assert44abe0_45cb30"]}


def error_finish_4402ad(node_eax: int) -> dict:
    """Retry-open finish @4402ad (slice 437):
    [0x461cbc]=node (@0x4402ad, s429 twin
    store); node==0 -> assert push $0x2710
    (@0x4402ba); !=0 -> jne 44022a finish:
    call 440444, xor eax, ret (@0x44022a-37)."""
    if (node_eax & 0xFFFFFFFF) == 0:
        return {"branch": "assert2710_ret",
                "steps": ["store461cbc", "assert2710"]}
    return {"branch": "finish_440444",
            "steps": ["store461cbc", "call440444",
                      "xor_eax_ret"]}


def create_build1_result_4401be(node_eax: int) -> dict:
    """First build result @4401b4 (slice 438):
    440b24(packed esp struct,0,0,0);
    [0x461cbc]=node (@0x4401b9); node==0
    -> release [0x469018] vfunc+8, call
    44ad44, ret (@0x4401c2-d8); !=0 ->
    jne mark1 @4401d9 (@0x4401c0)."""
    if (node_eax & 0xFFFFFFFF) == 0:
        return {"branch": "release44ad44_ret",
                "steps": ["call_vfunc8_release469018",
                          "call44ad44"]}
    return {"branch": "mark1_4401d9", "steps": ["store461cbc"]}


def create_mark1_4401d9(byte18: int, iface_469020: int) -> dict:
    """First mark @4401d9 (slice 438):
    [node+0x28]=[0x469020] (@0x4401d9-df);
    byte[node+0x18]|=2 (@0x4401e2-ec);
    then second 440b24(esp,0,0,0)
    (@0x4401ef-f3) -> [0x461cc0]."""
    return {"byte18": (byte18 | 0x2) & 0xFF,
            "store28": iface_469020 & 0xFFFFFFFF,
            "steps": ["mark2_store28_469020",
                      "call440b24_second"]}


def create_build2_result_4401ff(node2_eax: int) -> dict:
    """Second build result @4401f3 (slice 438):
    [0x461cc0]=node2 (@0x4401f8); node2==0
    -> release [0x469018] vfunc+8, call
    44ad44, ret (@0x440201-17); !=0 ->
    jne mark2 @440218 (@0x4401ff)."""
    if (node2_eax & 0xFFFFFFFF) == 0:
        return {"branch": "release44ad44_ret",
                "steps": ["call_vfunc8_release469018",
                          "call44ad44"]}
    return {"branch": "mark2_440218", "steps": ["store461cc0"]}


def create_mark2_440218(byte18: int, iface_469018: int) -> dict:
    """Second mark+finish @440218 (slice 438):
    byte[node2+0x18]|=2, [node2+0x28]=
    [0x469018] (@0x440218-27 — DIFFERENT
    iface global than mark1); call 440444,
    xor eax, ret (@0x44022a-37)."""
    return {"byte18": (byte18 | 0x2) & 0xFF,
            "store28": iface_469018 & 0xFFFFFFFF,
            "steps": ["call440444", "xor_eax_ret"]}


def finish_calls_440444(iface_461cbc28: int) -> dict:
    """Finish @440444 (slice 439): stack
    struct 0x64 memset via 44fa50,
    dword[0]=0x64 (@0x440444-58); two
    vfunc+0x14 calls with flag arg
    0x1000400 and struct ptr: first via
    eax=[0x461cbc], iface=[eax+0x28]
    (@0x44045f-7e), second via
    [0x469018] (@0x440481-97); ret,
    caller discards result (xor eax)."""
    return {"struct_size": 0x64, "flag_arg": 0x1000400,
            "first_iface": iface_461cbc28 & 0xFFFFFFFF,
            "steps": ["memset44fa50_64", "store_size_at0",
                      "call_vfunc14_first",
                      "call_vfunc14_second_469018"]}


def finish_census_440444() -> dict:
    """FUN_440444 census (slice 439):
    4 E8 sites (byte scan len + objdump
    agree): @40210b/@402cd5/@4382a1/
    @44022a (creator finish stub)."""
    return {"count": 4,
            "sites": [0x40210B, 0x402CD5, 0x4382A1, 0x44022A]}


def nodebuild_size_440b24(ebx_val: int, dword2: int,
                          dword4: int) -> int:
    """Node size @440b65 (slice 440):
    esi = ebx==0 ? 8 : ebx (@0x440b2d-31);
    size = (sar32[dword2]>>16 *
    sar32[dword4]>>16 * esi32) wrap,
    shr $3 logical (@0x440b68-81)."""
    esi_eff = 8 if (ebx_val & 0xFFFFFFFF) == 0 else (ebx_val & 0xFFFFFFFF)
    prod = ((_s32(dword2 & 0xFFFFFFFF) >> 16)
            * (_s32(dword4 & 0xFFFFFFFF) >> 16)
            * _s32(esi_eff)) & 0xFFFFFFFF
    return prod >> 3


def nodebuild_440b24(ebx_val: int, ecx_val: int,
                     edx_val: int, dword2: int, dword4: int,
                     alloc_eax: int) -> dict:
    """Node builder @440b24 (slice 440):
    alloc 0x30 via 44dc6c(1,0x30)
    (@0x440b36-40); alloc==0 -> assert
    44abe0(0x2710,[0x4714b8]) ret0
    (@0x440b4b-5f); ok -> [node+0x20]=
    ecx, [node+8]=size (above),
    [node+0x14]=0, [node+0xc]=esi_eff,
    copy 44b0c8(node,src), [node+0x1c]=0,
    word[node+0x18]=0, [node+0x2c]=
    0x50414d42 (BMAP), [node+0x10]=edx,
    ret node (@0x440b65-ba9)."""
    if (alloc_eax & 0xFFFFFFFF) == 0:
        return {"branch": "assert2710_ret0",
                "steps": ["alloc48_44dc6c", "assert44abe0_2710"]}
    esi_eff = 8 if (ebx_val & 0xFFFFFFFF) == 0 else (ebx_val & 0xFFFFFFFF)
    fields = {0x8: nodebuild_size_440b24(ebx_val, dword2, dword4),
              0xC: esi_eff, 0x10: edx_val & 0xFFFFFFFF, 0x14: 0,
              0x18: 0, 0x1C: 0, 0x20: ecx_val & 0xFFFFFFFF,
              0x2C: 0x50414D42}
    return {"branch": "built", "fields": fields,
            "steps": ["alloc48_44dc6c", "copy44b0c8"]}


def global4620dc_get_44ad44(stored: int) -> dict:
    """FUN_44ad44 (slice 441): NOT an error
    exit (older docstrings mislabeled it):
    mov [0x4620dc],%eax ret (@0x44ad44-49)
    — plain global getter, 94 E8 callers.
    Callers that 'fail' via it just ret
    with eax=[0x4620dc]."""
    return {"ret": stored & 0xFFFFFFFF}


def global_select_44ad4c(stored: int) -> dict:
    """Sibling select @44ad4c (slice 441):
    cmpl $0,[0x4620dc] (full dword) je
    44ad5b (@0x44ad4c-53); !=0 ->
    eax=0x4719e0 ret (@0x44ad55-5a);
    ==0 -> eax=0x4620e6 ret (@0x44ad5b-60)."""
    if (stored & 0xFFFFFFFF) != 0:
        return {"ret": 0x4719E0}
    return {"ret": 0x4620E6}


def global4620dc_census() -> dict:
    """FUN_44ad44 census (slice 441):
    94 E8 sites (byte-scan len + objdump
    agree), first @401f71 last @4538d4."""
    return {"count": 94, "first": 0x401F71, "last": 0x4538D4}


def global4620dc_clear_44ad2d() -> dict:
    """Clear @44ad2d (slice 442): push edx;
    edx=0; [0x4620dc]=0; [0x4620e0]=0;
    pop edx; ret (@0x44ad2d-40) — zeroes
    the global pair, preserves edx."""
    return {"stores": {0x4620DC: 0, 0x4620E0: 0},
            "steps": ["push_edx", "zero_pair", "pop_edx_ret"]}


def global4620dc_census_full() -> dict:
    """[0x4620dc] census (slice 442):
    9 refs total (objdump): stores
    @44ac46/@44aca1 (ebp=stack arg in
    list-walk @44ac35, head 4621a0),
    @44ad1a (restore after string loop:
    ebp reloaded @44ad14), @44ad33
    (clear fn); loads @44abec/@44ac6d/
    @44ad14/@44ad44(getter)/@44ad4c(cmp).
    Object 0x4719e0: x3 imm refs
    (@44acdb/@44acee mov to edi, select
    ret); 0x4620e6: x1 (select ret only)."""
    return {"total_refs": 9,
            "stores": [0x44AC46, 0x44ACA1, 0x44AD1A, 0x44AD33],
            "loads": [0x44ABEC, 0x44AC6D, 0x44AD14, 0x44AD44,
                      0x44AD4C],
            "obj4719e0_refs": 3, "obj4620e6_refs": 1}


def registry_insert_44ab90(arg_eax: int, arg_edx: int,
                           alloc_eax: int,
                           existing_count: int) -> dict:
    """Registry insert @44ab90 (slice 443):
    esi=eax, ecx=edx, ebx=1, alloc
    44dc6c(1,0x10) (@0x44ab90-aba5);
    alloc==0 -> ret eax=0 (@0x44abae);
    else walk head 0x4621a0 via +0xc
    links counting ebx (@0x44abb0-c9),
    append node at tail/head+0xc;
    node fields [0]=ebx pos, [8]=arg1
    eax, [4]=arg2 edx (@0x44abca-d4);
    ret eax=ebx (1-based index)."""
    if (alloc_eax & 0xFFFFFFFF) == 0:
        return {"ret": 0, "steps": ["alloc16_44dc6c"]}
    pos = (existing_count + 1) & 0xFFFFFFFF
    return {"ret": pos,
            "node_fields": {0: pos, 4: arg_edx & 0xFFFFFFFF,
                            8: arg_eax & 0xFFFFFFFF},
            "steps": ["alloc16_44dc6c", "append_tail_4621a0"]}


def registry_census_44ab90() -> dict:
    """FUN_44ab90 census (slice 443):
    27 E8 sites (byte-scan len + objdump
    agree), first @4036ab last @45402b."""
    return {"count": 27, "first": 0x4036AB, "last": 0x45402B}


def registry_lookup_44ad64(arg_eax: int, saved_4620e0: int,
                            entries: list) -> dict:
    """Registry lookup @44ad64 (slice 444):
    ecx=[0x4620e0] saved, ebx=eax key;
    arg==0 and saved!=0 -> key=saved
    (@0x44ad6d-79); walk from head
    0x4621a0 itself: cmp [edx],ebx
    (full dword), hit -> eax=[edx+4]
    (@0x44ad7b-8b), next edx=[edx+0xc]
    (@0x44ad8d-92); miss -> eax=
    0x45d09c (@0x44ad94); [0x4620e0]=
    ecx restored at out (@0x44ad99).
    entries = (dword0,dword4) pairs in
    walk order starting at the head."""
    arg = arg_eax & 0xFFFFFFFF
    saved = saved_4620e0 & 0xFFFFFFFF
    key = arg if arg != 0 else saved
    for k, v in entries:
        if (k & 0xFFFFFFFF) == key:
            return {"ret": v & 0xFFFFFFFF, "key": key,
                    "steps": ["walk_4621a0", "hit_dword4"]}
    return {"ret": 0x45D09C, "key": key,
            "steps": ["walk_4621a0", "miss_45d09c"]}


def global4620e4_set_44ada4(new_eax: int, old_word: int) -> dict:
    """Word swap @44ada4 (slice 444):
    ax=[0x4620e4] (old), dx stored low
    word of new eax (@0x44ada4-b5);
    returns old word in ax."""
    return {"old_word": old_word & 0xFFFF,
            "stored": new_eax & 0xFFFF}


def global4620e4_get_44adb8(word_val: int) -> dict:
    """Word get @44adb8 (slice 444):
    ax=[0x4620e4] (@0x44adb8-c0).
    Returns the stored word."""
    return {"ret_word": word_val & 0xFFFF}


def registry_head_refs_4621a0() -> dict:
    """Head refs census (slice 444):
    0x4621a0 imm x3 (@44abb6 insert,
    @44ac35 assert walk, @44ad7b lookup)
    + [0x4621ac] load x1 (@44abb0,
    head+0xc first-node field)."""
    return {"imm_refs": [0x44ABB6, 0x44AC35, 0x44AD7B],
            "load_4621ac": [0x44ABB0]}


def select_default_40f456(arg_edx: int, stored_4620dc: int) -> dict:
    """Sole select caller @40f456 (slice 445):
    edx=[esp+0x114] arg tested (@0x40f449-
    54); edx!=0 -> jne use-arg @40f45f;
    edx==0 -> call 44ad4c select (s441),
    eax->ecx default object, jmp 40f484
    (@0x40f456-5d)."""
    if (arg_edx & 0xFFFFFFFF) != 0:
        return {"branch": "use_arg_40f45f"}
    ret = 0x4719E0 if (stored_4620dc & 0xFFFFFFFF) != 0 else 0x4620E6
    return {"branch": "select_default", "ret": ret}


def dead_helpers_census_44ad64() -> dict:
    """Reachability census (slice 445):
    44ad64 lookup / 44ada4 word-set /
    44adb8 word-get have ZERO E8
    callers, zero imm refs in code grep,
    zero pointer dwords in the whole
    file image — compiled-in but
    unreachable helpers. Select 44ad4c
    has exactly 1 E8 caller @40f456."""
    dead = {"e8_callers": 0, "imm_refs": 0, "ptr_dwords": 0}
    return {0x44AD64: dict(dead), 0x44ADA4: dict(dead),
            0x44ADB8: dict(dead), 0x44AD4C: {"e8_callers": 1}}


def argpath_copy_40f45f(arg_ptr: int) -> dict:
    """Arg path @40f45f (slice 446):
    eax=lea [esp+0x118] arg area,
    ebx=lea [esp+0x100] slot,
    [esp+0x100]=eax ptr (@0x40f45f-6d);
    eax=esp call 44de08 (@0x40f474-76);
    ebx=0, [esp+0x100]=0 (@0x40f47b-7d);
    fallthrough converge @40f484.
    Callee 44de08 identity UNVERIFIED."""
    return {"slot100_final": 0,
            "steps": ["store_argptr_slot100", "call44de08",
                      "clear_slot100"]}


def converge_tail_40f484() -> dict:
    """Converge tail @40f484 (slice 446):
    call 450430; push ecx (default-or-arg
    object from s445), push $0x45c260
    (fmt "\\n\\n%s.\\n"), call 451bc9;
    eax=$0x46244a call 451beb; call
    443a7c; eax=1 call 43fa6b; ret
    (@0x40f484-4b9). Callee identities
    UNVERIFIED (VA-named steps only)."""
    return {"fmt_va": 0x45C260,
            "steps": ["call450430", "call451bc9_fmt",
                      "mov46244a_call451beb", "call443a7c",
                      "eax1_call43fa6b"]}


def accumulate_40f4bc(flag: int, value_edx: int, ebx_delta: int,
                      ecx_limit: int, stack_limit: int) -> dict:
    """Accumulator @40f4bc (slice 447):
    eax=flag ptr, edx=value ptr, ebx
    delta, ecx=low limit, stack arg=
    high limit; ret $4 (@0x40f4bc-ed).
    flag!=0: value-=ebx; ecx<value
    (SIGNED jl) -> keep flag; else
    flag=0 (@0x40f4c4-d4). flag==0:
    value+=ebx; value<high (SIGNED jl)
    -> keep 0; else flag=1 (@0x40f4d6-e4).
    All arithmetic wraps 32-bit."""
    flag &= 0xFFFFFFFF
    val = value_edx & 0xFFFFFFFF
    delta = ebx_delta & 0xFFFFFFFF
    if flag != 0:
        val = (val - delta) & 0xFFFFFFFF
        if _s32(ecx_limit & 0xFFFFFFFF) < _s32(val):
            return {"value": val, "flag": flag}
        return {"value": val, "flag": 0}
    val = (val + delta) & 0xFFFFFFFF
    if _s32(val) < _s32(stack_limit & 0xFFFFFFFF):
        return {"value": val, "flag": 0}
    return {"value": val, "flag": 1}


def direction_code_40f4f0(aw0: int, aw1: int,
                          bw0: int, bw1: int) -> int:
    """Direction classify @40f4f0 (slice 448):
    eax=A ptr, edx=B ptr (ebx=edx). Words
    equal (u16 cmp both) -> al=8 (@0x40f4f5-
    507). Else X=sx(A0)-sx(B0), Y=sx(A1)-
    sx(B1) via movsx/sar (@0x40f50d-2c);
    signed stage chain on 2X/2Y (Intel):
    Y<=-2X and Y<2X -> 4 (@40f537-44);
    X<=-2Y and Y>-2X -> 5 (@40f549-5a);
    X>=2Y and X>-2Y -> 6 (@40f55b-6c);
    Y<=2X and X<2Y -> 7 (@40f56d-7a);
    Y>=-2X and Y>2X -> 0 (@40f57b-8c);
    X>=-2Y and Y<-2X -> 1 (@40f58d-a0);
    X<=-2Y and X<2Y -> 2 (@40f5a1-b2);
    else 3 (@40f5b3-b8)."""
    if (aw0 & 0xFFFF) == (bw0 & 0xFFFF) and (aw1 & 0xFFFF) == (bw1 & 0xFFFF):
        return 8
    x = _s16(aw0 & 0xFFFF) - _s16(bw0 & 0xFFFF)
    y = _s16(aw1 & 0xFFFF) - _s16(bw1 & 0xFFFF)
    if y <= -2 * x and y < 2 * x:
        return 4
    if x <= -2 * y and y > -2 * x:
        return 5
    if x >= 2 * y and x > -2 * y:
        return 6
    if y <= 2 * x and x < 2 * y:
        return 7
    if y >= -2 * x and y > 2 * x:
        return 0
    if x >= -2 * y and y < -2 * x:
        return 1
    if x <= -2 * y and x < 2 * y:
        return 2
    return 3


def direction_code_slope4_40f5bc(aw0: int, aw1: int,
                                 bw0: int, bw1: int) -> int:
    """Slope-4 direction classify @40f5bc (slice 449):
    sibling of s448 with factor 4 (ebx=Y<<2)
    and negated single terms. Equal -> 8.
    X=sx(A0)-sx(B0), Y=sx(A1)-sx(B1):
    4 iff Y<=-X and Y<X (@40f5f4-pc);
    5 iff X<=-4Y and Y>-X (@40f601-15);
    6 iff X>=4Y and X>-4Y (@40f616-26);
    7 iff Y<=X and X<4Y (@40f627-33);
    0 iff Y>=-X and Y>X (@40f634-44);
    1 iff X>=-4Y and Y<-X (@40f645-59);
    2 iff X<=-4Y and X<4Y (@40f65a-6a);
    else 3 (@40f66b-6f)."""
    if (aw0 & 0xFFFF) == (bw0 & 0xFFFF) and (aw1 & 0xFFFF) == (bw1 & 0xFFFF):
        return 8
    x = _s16(aw0 & 0xFFFF) - _s16(bw0 & 0xFFFF)
    y = _s16(aw1 & 0xFFFF) - _s16(bw1 & 0xFFFF)
    if y <= -x and y < x:
        return 4
    if x <= -4 * y and y > -x:
        return 5
    if x >= 4 * y and x > -4 * y:
        return 6
    if y <= x and x < 4 * y:
        return 7
    if y >= -x and y > x:
        return 0
    if x >= -4 * y and y < -x:
        return 1
    if x <= -4 * y and x < 4 * y:
        return 2
    return 3


def direction_rot_inc_40f670(al: int) -> int:
    """Rotate helper @40f670 (slice 449):
    inc al; and al,7; ret."""
    return (((al & 0xFF) + 1) & 0xFF) & 7


def direction_rot_dec_40f678(al: int) -> int:
    """Rotate helper @40f678 (slice 449):
    add al,7; and al,7; ret."""
    return (((al & 0xFF) + 7) & 0xFF) & 7


def point_copy_store_40f680(edx_val: int, src_w0: int,
                            src_w1: int) -> dict:
    """Point copy store @40f680 (slice 450):
    eax=dst, edx=dword value, ebx=src:
    [eax]=edx full dword (@0x40f681),
    word[eax+4]=word[ebx], word[eax+6]=
    word[ebx+2] via lea edx,[eax+4]
    (@0x40f683-90); pop ecx; ret."""
    return {"dword0": edx_val & 0xFFFFFFFF,
            "word4": src_w0 & 0xFFFF, "word6": src_w1 & 0xFFFF}


def pointcopy_census_40f680() -> dict:
    """FUN_40f680 census (slice 450):
    17 E8 sites (byte-scan len + objdump
    agree), first @403991 last @43f933."""
    return {"count": 17, "first": 0x403991, "last": 0x43F933}


def classifier_census_40f4f0() -> dict:
    """Slope-2 classifier census (slice 450):
    11 E8 sites, first @40e704 last
    @4329da (byte-scan len)."""
    return {"count": 11, "first": 0x40E704, "last": 0x4329DA}


def classifier_census_40f5bc() -> dict:
    """Slope-4 classifier census (slice 450):
    exactly 1 E8 site @4199a0."""
    return {"count": 1, "first": 0x4199A0, "last": 0x4199A0}


def slope4_caller_store_4199a0(code_al: int,
                               stored_fa: int) -> dict:
    """Slope4 caller store @4199a0 (slice 451):
    fn @419974: two 4466cc rect fills,
    call 40f5bc(esp+4, esp), eax&=0xff;
    edx=[esi+0xde]; cmp eax,[edx+0xfa]
    je exit 4199f5 (@0x4199a5-b6);
    cmp eax,$8 je exit (@0x4199b8-bb);
    else [edx+0xfa]=eax (@0x4199bd)."""
    code = code_al & 0xFF
    if code == (stored_fa & 0xFFFFFFFF):
        return {"branch": "exit_4199f5", "store": False}
    if code == 8:
        return {"branch": "exit_4199f5", "store": False}
    return {"branch": "store_fa", "store": True, "value": code}


def direction_mask_build_4329e5(code: int, arg_word: int) -> dict:
    """Direction mask builder @4329e5 (slice 451):
    slope2 code in [esp]; bl=1<<code;
    edi=sar(arg); loop1 edi times:
    cur=rot_dec(cur@40f678), bl|=1<<cur
    (@0x4329fc-a14); loop2 RESTARTS
    cur=[esp] orig code: edi2=sar(arg-1);
    loop inc (@40f670) bl|=1<<cur
    (@0x432a1b-3e); final dl = last inc
    or orig if loop2 neg/zero count."""
    orig = code & 0xFF
    mask = (1 << (orig & 31)) & 0xFF
    cur = orig
    count1 = _s32(arg_word & 0xFFFFFFFF) >> 1
    esi = 0
    while esi < count1:
        cur = direction_rot_dec_40f678(cur)
        mask |= (1 << cur) & 0xFF
        esi += 1
    cur = orig
    count2 = _s32((arg_word - 1) & 0xFFFFFFFF) >> 1
    esi = 0
    while esi < count2:
        cur = direction_rot_inc_40f670(cur)
        mask |= (1 << cur) & 0xFF
        esi += 1
    return {"mask": mask & 0xFF, "final_code": cur}


def mask_consumer_432a40(mask_bl: int, lookup_eax: int,
                         ax_432408: int) -> dict:
    """Mask consumer @432a40 (slice 452):
    al=bl mask pushed (+$0) with
    edx=ebp, eax=ebp, ecx=[saved] call
    416734 kind (@0x432a40-58); ebx=eax;
    eax=saved+4 call 432810 (@0x432a5f-61);
    result==0 -> je ret0 epilogue
    (@0x432a6a-95); else call 432408,
    ax==0 (WORD test) -> call 432398
    (@0x432a73-76,90); else edx=$432454
    eax=$0x80 call 443c5c timer, store
    [esi+0x30]=eax (@0x432a78-8c)."""
    steps = ["push_mask", "call416734_kind", "call432810"]
    if (lookup_eax & 0xFFFFFFFF) == 0:
        return {"branch": "ret0_432a95", "steps": steps}
    if (ax_432408 & 0xFFFF) == 0:
        return {"branch": "join432398",
                "steps": steps + ["call432408", "call432398"]}
    return {"branch": "timer80_store30",
            "steps": steps + ["call432408",
                              "call443c5c_80_432454", "store30"]}


def mask_variant_decide_432aa0(ax_432408: int) -> dict:
    """Variant consumer @432aa0 (slice 452):
    push $0xff,$0 call 40fc78, call 432810
    (@0x432aa0-c0), call 432408; ax==0
    (WORD test) -> call 432398 @432ae2;
    else same timer tail: edx=$432454,
    eax=$0x80, 443c5c, [ecx+0x30]=eax ret
    (@0x432aca-e1). No zero-lookup exit."""
    steps = ["push_ff_0", "call40fc78", "call432810",
             "call432408"]
    if (ax_432408 & 0xFFFF) == 0:
        return {"branch": "join432398", "steps": steps}
    return {"branch": "timer80_store30",
            "steps": steps + ["call443c5c_80_432454", "store30"]}


def timer_cb_432454(ax_432408: int) -> dict:
    """Timer callback @432454 (slice 453):
    ecx=eax obj; call 432408 (@0x432454-59);
    ax==0 (WORD test) je join: eax=ecx
    call 432398 ret (@0x43247b-85); else
    re-register self: edx=$0x432454,
    eax=$0x80, ebx=ecx, call 443c5c,
    [ecx+0x30]=eax ret (@0x432463-7a).
    Periodic 80-unit self-reschedule."""
    if (ax_432408 & 0xFFFF) == 0:
        return {"branch": "join432398", "steps": ["call432408"]}
    return {"branch": "reschedule80",
            "steps": ["call432408", "call443c5c_80_self",
                      "store30"]}


def spawn_link_432488(edi_result: int, ax_403a1c: int,
                      saved_bx_word: int, ax_432408: int,
                      pt_w0: int, pt_w1: int) -> dict:
    """Spawn-link @432488 (slice 454):
    ecx=eax obj, esi=edx point, save ebx;
    eax=[ecx+4] call 410f84; edi==0 ->
    ret0 @432525 (@0x432488-a6); else
    call 403a1c(edx=[ecx+4],ebx=esp);
    ax==0 -> ret@432525 (@0x4324b5-b8);
    word[esp+4]==0 -> eax=1 early ret
    @432520 (@0x4324ba-c0); else call
    40fc78 + 432810 node, stores
    [node+0x38]=edi, words [node+0x3c/3e]
    = point words (@0x4324c2-f3), then
    432408 ax gate timer/join (@0x4324f9-
    519), ret1."""
    if (edi_result & 0xFFFFFFFF) == 0:
        return {"ret": 0, "branch": "ret0_432525"}
    if (ax_403a1c & 0xFFFF) == 0:
        return {"ret_ax": ax_403a1c & 0xFFFF,
                "branch": "ret_432525"}
    if (saved_bx_word & 0xFFFF) == 0:
        return {"ret": 1, "branch": "early1_432520"}
    fields = {0x38: edi_result & 0xFFFFFFFF,
              0x3C: pt_w0 & 0xFFFF, 0x3E: pt_w1 & 0xFFFF}
    if (ax_432408 & 0xFFFF) == 0:
        return {"ret": 1, "branch": "spawned_join432398",
                "fields": fields}
    return {"ret": 1, "branch": "spawned_timer80",
            "fields": fields}


def spawn_attempt_43252c(obj_w0: int, obj_w2: int, bx: int,
                         si: int, di: int, ax_4065f8: int,
                         flag_404d38: int, ax_first_40fbc0: int,
                         f34_24: int, ax_second_40fbc0: int) -> dict:
    """Spawn attempt @43252c (slice 455):
    px = zword[obj+0] + sx(si) (@0x43254c-54),
    py = sx(bx) + zword[obj+2] (@0x43253f-4a),
    pack 40f7e4 [esp+8]=1, call 4065f8;
    ax==0 -> ret@4325e2 (@0x432568-6b);
    call 404d38 flag byte: &1 -> ret0
    (@0x43257a-82); call 40511c; spawn iff
    flag&0x40 and si-word!=0 (66-prefix
    test @432594, R1 s455) and di-word
    !=0 and 40fbc0 ax!=0 -> call 432488
    (@0x43258f-b8); then [obj+0x34]+0x24
    ==0 -> ret0 (@0x4325bd-c6); else second
    40fbc0: ax==0 ret@4325e2, else eax=
    [esp+8]=1 ret (@0x4325cf-e2)."""
    px = ((obj_w0 & 0xFFFF) + _s16(si & 0xFFFF)) & 0xFFFFFFFF
    py = (_s16(bx & 0xFFFF) + (obj_w2 & 0xFFFF)) & 0xFFFFFFFF
    if (ax_4065f8 & 0xFFFF) == 0:
        return {"px": px, "py": py,
                "branch": "ret_4325e2_ax4065f8", "spawned": False}
    if (flag_404d38 & 0x1) != 0:
        return {"px": px, "py": py, "branch": "ret0_flag1",
                "spawned": False}
    spawned = ((flag_404d38 & 0x40) != 0
               and (si & 0xFFFF) != 0
               and (di & 0xFFFF) != 0
               and (ax_first_40fbc0 & 0xFFFF) != 0)
    if (f34_24 & 0xFFFFFFFF) == 0:
        return {"px": px, "py": py, "branch": "ret0_f34zero",
                "spawned": spawned}
    if (ax_second_40fbc0 & 0xFFFF) == 0:
        return {"px": px, "py": py, "branch": "ret_ax_4325e2",
                "spawned": spawned}
    return {"px": px, "py": py, "branch": "ret1_slot8",
            "ret": 1, "spawned": spawned}


def registry_append_find_4325ec(key_eax: int, chain_keys: list,
                                append_ret: int) -> dict:
    """Walk-append @4325ec (slice 456):
    ecx=eax key, esi=edx value; eax=
    [0x4664fc] head, ==0 -> ret0
    (@0x4325ec-fa); loop: edx=[eax],
    ebx=[edx+8], cmp ecx,[ebx] full
    dword (@0x4325fc-603); hit ->
    eax=edx+0x48 head, edx=value, call
    44e2d8 append (s420), ret its
    result (@0x432605-12); miss next
    eax=[eax+4] (@0x432613-18), chain
    end -> ret0 (@0x43261a-1d).
    chain_keys = [ [ [node]+8 ]+0 ] in
    walk order."""
    key = key_eax & 0xFFFFFFFF
    for i, k in enumerate(chain_keys):
        if (k & 0xFFFFFFFF) == key:
            return {"branch": "append_hit", "index": i,
                    "ret": append_ret & 0xFFFFFFFF,
                    "steps": ["walk4664fc", "call44e2d8_head48"]}
    return {"branch": "ret0_miss", "ret": 0,
            "steps": ["walk4664fc"]}


def grid_index_432640(gw: int, px_word: int, py_word: int) -> dict:
    """Grid index @432640 (slice 457):
    ebx=zword[maphdr+4] gw * zword
    packed py + zword px (@0x432640-5c),
    32-bit wrap; byte_off = trunc(idx/8)
    signed bias sequence (@0x432662-6a);
    rem via idiv 8 (@0x43267b-7e) for
    mask table [0x4613d0+rem*4]."""
    idx_u = ((gw & 0xFFFF) * (py_word & 0xFFFF)
             + (px_word & 0xFFFF)) & 0xFFFFFFFF
    idx_s = _s32(idx_u)
    off = _trunc_div(idx_s, 8)
    return {"idx": idx_u, "byte_off": off,
            "rem": idx_s - off * 8}


def grid_bit_set_432680(flagbyte: int, mask_dword: int) -> dict:
    """Grid bit set @432680 (slice 457):
    dl=byte[base+off]; test edx,eax
    (flagbyte & mask) jne already-set
    exit @432766 (@0x432687-8d, NO counter
    decrement); else ah=dl|al store byte
    (@0x432693-97) -> tail @432699."""
    fb = flagbyte & 0xFF
    if (fb & mask_dword) != 0:
        return {"branch": "already_432766"}
    return {"branch": "set_bit",
            "newbyte": fb | (mask_dword & 0xFF)}


def f34_gate_432699(f34_24: int) -> dict:
    """Counter gate @432699 (slice 457):
    edx=[obj+0x34]+0x24; idiv 7;
    rem==0 -> call 41d71c(point,...)
    (@0x43269f-ad); signed trunc rem."""
    v = _s32(f34_24 & 0xFFFFFFFF)
    q = _trunc_div(v, 7)
    rem = v - q * 7
    return {"rem": rem, "call41d71c": rem == 0}


def tail_decide_4326be(f_c: int, state_433f38: int,
                       ax_40be48: int, flag_404d38: int,
                       find_eax: int, found_chain: bool) -> dict:
    """Tail decide @4326be (slice 457):
    edx=1 iff [obj+0xc]==0 and
    433f38()!=1 else 0 (@0x4326be-d7);
    ebx=1 iff [obj+0xc]!=0 and 40be48
    ax==0 and 404d38 flag&4 (@0x4326de-
    701); combined ax=(edx|ebx)!=0 ->
    point-copy 40f680 + 41051c find
    (@0x432705-28); find==0 or found in
    +0x50 chain -> dec counter @432760
    (@0x43272a,47); else 434a18 + append
    44e2d8 then dec (@0x43274c-63)."""
    edx_sel = 1 if ((f_c & 0xFFFFFFFF) == 0
                    and (state_433f38 & 0xFFFFFFFF) != 1) else 0
    ebx_fin = 1 if ((f_c & 0xFFFFFFFF) != 0
                    and (ax_40be48 & 0xFFFF) == 0
                    and (flag_404d38 & 0x4) != 0) else 0
    if (edx_sel | ebx_fin) == 0:
        return {"edx_sel": edx_sel, "ebx_fin": ebx_fin,
                "branch": "dec_counter_432760"}
    if (find_eax & 0xFFFFFFFF) == 0:
        return {"edx_sel": edx_sel, "ebx_fin": ebx_fin,
                "branch": "dec_counter_432760"}
    if found_chain:
        return {"edx_sel": edx_sel, "ebx_fin": ebx_fin,
                "branch": "dec_counter_432760"}
    return {"edx_sel": edx_sel, "ebx_fin": ebx_fin,
            "branch": "append_then_dec"}


MASK_TABLE_4613D0 = (0x323A3430, 0x30323A37, 0x686A7320,
                     0x70784520, 0x2420, 0, 0,
                     1, 2, 4, 8, 16, 32, 64, 128)


def mask_table_4613d0(rem: int):
    """Mask table @4613d0 (slice 458):
    dword[0x4613d0+rem*4] (@0x432680 sole
    code ref). rem 0..7 = 1<<rem bit
    masks (file bytes); rem -1/-2 read
    zero dwords @4613cc/c8; rem -3..-7
    read preceding string tail dwords
    (byte-exact window embedded). None
    outside idiv8 range [-7,7]."""
    if -7 <= rem <= 7:
        return MASK_TABLE_4613D0[rem + 7]
    return None


def mask_table_refs_4613d0() -> dict:
    """Table refs census (slice 458):
    exactly 1 code ref @432680
    (mov 0x4613d0(,%edx,4),%eax)."""
    return {"count": 1, "sites": [0x432680]}


def node_create_432810(alloc_ok: bool, arg_edx: int,
                       arg_ebx: int, arg_ecx_saved: int,
                       stack2: int, stack3_byte: int,
                       pt_w0: int, pt_w1: int) -> dict:
    """Node creator @432810 (slice 459):
    alloc 0x5e via 44dc6c(1,0x5e); fail ->
    assert 44abe0(0x2710,[0x4664f0]) ret0
    (@0x43281f-4c); ok -> append pool
    44e2d8(head $4664f4, node) result
    IGNORED (@0x432851-58), point words
    [node]=[edi], [node+2]=[edi+2]
    (@0x43285d-6b); stack2!=0 ->
    [node+0x34]=stack2, [stack2+0x2c]++
    (@0x43286f-79); else [node+0x34]=node,
    [node+0x2c]=0, call 41d1a8(esi)->
    [node+0x10]=[node+0x24]=eax
    (@0x43287b-8b); zeros 28/38/30,
    [0xc]=arg_edx, [4]=arg_ecx_saved,
    byte[0x5c]=stack3, [8]=arg_ebx,
    head48 init flags4 (@0x43288e-be);
    ret $8 (2 stack args)."""
    if not alloc_ok:
        return {"branch": "assert2710_ret0",
                "steps": ["alloc5e_44dc6c", "assert44abe0_2710"]}
    fields = {0x0: pt_w0 & 0xFFFF, 0x2: pt_w1 & 0xFFFF,
              0x28: 0, 0x30: 0, 0x38: 0,
              0xC: arg_edx & 0xFFFFFFFF,
              0x4: arg_ecx_saved & 0xFFFFFFFF,
              0x8: arg_ebx & 0xFFFFFFFF,
              0x5C: stack3_byte & 0xFF}
    if (stack2 & 0xFFFFFFFF) != 0:
        fields[0x34] = stack2 & 0xFFFFFFFF
        branch = "link_ref_inc"
    else:
        fields[0x34] = "self"
        fields[0x2C] = 0
        branch = "link_self_41d1a8"
    return {"branch": branch, "fields": fields,
            "head48_flags": 4,
            "steps": ["alloc5e_44dc6c", "append44e2d8_4664f4"]}


def node_grid_alloc_4328c3(gw: int, gh: int) -> dict:
    """Grid alloc size @4328c3 (slice 459):
    edx=zword[maphdr+4]*zword[maphdr+6]
    (imul wrap) +7, trunc8 signed bias
    (@0x4328c3-e7); alloc 44dc6c(1,size)
    -> [node+0x40] (@0x4328ec-f6)."""
    prod = (_s32((gw & 0xFFFF) * (gh & 0xFFFF))
            + 7) & 0xFFFFFFFF
    return {"size": _trunc_div(_s32(prod), 8)}


def node_link2_4328fb(ax_41d704: int) -> dict:
    """Link2 @4328fb (slice 459):
    eax=esi call 41d704; ax==0 ->
    skip (@0x432900-03); else eax&=0xffff,
    edx=edi point call 4229a0 ->
    [node+0x20]=eax (@0x432905-11)."""
    if (ax_41d704 & 0xFFFF) == 0:
        return {"branch": "skip4229a0"}
    return {"branch": "store20_4229a0"}


def field36_get_41d1a8(dword36: int) -> dict:
    """Getter @41d1a8 (slice 460):
    mov eax,[eax+0x36]; ret (@0x41d1a8-ab)
    — full dword field read."""
    return {"ret": dword36 & 0xFFFFFFFF}


def field3e_get_41d1ac(word3e: int) -> dict:
    """Word getter @41d1ac (slice 460):
    mov ax,[eax+0x3e]; ret (@0x41d1ac-b0)
    — returns stored word in ax."""
    return {"ret_word": word3e & 0xFFFF}


def gate41d1b4(byte2f: int, kind_ax: int, word48: int,
               dword32: int) -> dict:
    """Gate @41d1b4 (slice 460):
    eax=[obj+0x24]; byte[eax+0x2f]&4
    jne ret0 (@0x41d1b8-bf); call
    41cc90 kind_b; ax==0x19 -> ret0
    (@0x41d1c1-cc); else eax=zword[obj
    +0x48], ebx=[obj+0x32], cmp+setle
    al = (eax<=ebx signed), ah=0, ret
    (@0x41d1d3-e5)."""
    if (byte2f & 0x4) != 0:
        return {"ret": 0, "branch": "flag2f_bit2"}
    if (kind_ax & 0xFFFF) == 0x19:
        return {"ret": 0, "branch": "kind19"}
    le = _s32(word48 & 0xFFFF) <= _s32(dword32 & 0xFFFFFFFF)
    return {"ret": 1 if le else 0, "branch": "compare"}


def walk_mark_41d1e8(key_eax: int, chain_word22: list) -> dict:
    """Walk-mark @41d1e8 (slice 461):
    ecx=eax key; eax=[0x46555c] head,
    ==0 -> ret0 (@0x41d1ed-f4); loop:
    edx=[eax], ebx=[edx+0x24], bx=
    word[ebx+0x22] zero-extended,
    cmp ebx,ecx FULL (@0x41d1f6-207);
    hit -> word[edx+0x3e]=1 and CONTINUE
    walking (@0x41d209-0f); next
    eax=[eax+4] (@0x41d20f-18); chain
    end -> ret eax=0 (@0x41d216-19).
    chain_word22 = per-node word22 in
    walk order; marked = hit indices."""
    key = key_eax & 0xFFFFFFFF
    marked = [i for i, w in enumerate(chain_word22)
              if (w & 0xFFFF) == key]
    return {"ret": 0, "marked": marked,
            "steps": ["walk46555c_chain"]}


def charge_table_41d21c() -> dict:
    """Jump table @41d21c (slice 462):
    6 dword entries read from image:
    idx0/1 -> 0x41d258 (shared case),
    2 -> 0x41d274, 3 -> 0x41d27d,
    4 -> 0x41d2db, 5 -> 0x41d285."""
    return {"entries": [0x41D258, 0x41D258, 0x41D274,
                        0x41D27D, 0x41D2DB, 0x41D285]}


def charge_dispatch_41d236(flag3e_word: int, edx_arg: int) -> dict:
    """Dispatch @41d236 (slice 462):
    ecx=eax obj, eax=ebx value;
    word[obj+0x3e]!=0 -> exit @41d397
    (@0x41d23b-40); edx-=1 unsigned
    cmp 5 ja -> clamp @41d360
    (@0x41d246-4a); else jmp table
    [edx*4+0x41d21c] (@0x41d250)."""
    if (flag3e_word & 0xFFFF) != 0:
        return {"branch": "exit_41d397"}
    idx = (edx_arg - 1) & 0xFFFFFFFF
    if idx > 5:
        return {"branch": "clamp_41d360"}
    return {"branch": "case", "case": idx,
            "target": charge_table_41d21c()["entries"][idx]}


def charge_op_mul46_41d258(val_eax: int, w46: int,
                           w48: int) -> dict:
    """Case0/1 mul-add @41d258 (slice 462):
    ax=(val&ffff)*word[obj+0x48] low16;
    word[obj+0x46]=si+w46 (low16 of full
    add); eax=zword(new46); [obj+0x32]=
    eax (@0x41d258-6c)."""
    prod = ((val_eax & 0xFFFF) * (w48 & 0xFFFF)) & 0xFFFF
    new46 = (w46 + prod) & 0xFFFF
    return {"w46": new46, "dword32": new46}


def charge_op_add4a_41d274(val_eax: int, w4a: int) -> dict:
    """Case2 add @41d274 (slice 462):
    word[obj+0x4a] += ax (16-bit wrap)."""
    return {"w4a": (w4a + (val_eax & 0xFFFF)) & 0xFFFF}


def charge_op_add36_41d27d(val_eax: int, d36: int) -> dict:
    """Case3 add @41d27d (slice 462):
    dword[obj+0x36] += eax (full wrap)."""
    return {"d36": (d36 + val_eax) & 0xFFFFFFFF}


def charge_clamp_41d360(d36: int, d3a: int, w48: int,
                        w46: int, w4a: int) -> dict:
    """Clamp epilogue @41d360 (slice 462):
    [36]>[3a] signed -> [36]=[3a]
    (@0x41d360-6c); word[48]>word[46]
    unsigned -> [48]=[46] (@0x41d36f-7c);
    word[4a]>word[48] unsigned -> [4a]=
    [48] (@0x41d380-8d); word[3e]=1
    (@0x41d391)."""
    nd36 = d3a & 0xFFFFFFFF if _s32(d36 & 0xFFFFFFFF) > _s32(d3a & 0xFFFFFFFF) else d36 & 0xFFFFFFFF
    nw48 = (w46 & 0xFFFF) if (w48 & 0xFFFF) > (w46 & 0xFFFF) else (w48 & 0xFFFF)
    nw4a = nw48 if (w4a & 0xFFFF) > nw48 else (w4a & 0xFFFF)
    return {0x36: nd36, 0x48: nw48, 0x4A: nw4a, 0x3E: 1}


CHARGE_TABLE_4600A4 = (0, 0, 0, 0, 0, 0, 5, 9, 6, 3, 10, 12, 13)


def charge_table_4600a4(rem: int):
    """Case4 rng table @4600a4 (slice 463):
    dword[0x4600a4+rem*4] (@0x41d2f9);
    rem 0..6 = [5,9,6,3,10,12,13] (file
    bytes), rem -6..-1 zero dwords before
    table; None outside idiv7 range."""
    if -6 <= rem <= 6:
        return CHARGE_TABLE_4600A4[rem + 6]
    return None


def charge_case4_edi_41d2db(val_eax: int, rng_eax: int) -> dict:
    """Case4 value @41d2db (slice 463):
    0<val<15 signed -> edi=val (@0x41d2db-
    e6); else call 43fa07 rng, rem=
    truncrem(rng,7) idiv, edi=table[rem]
    (@0x41d2e8-f9); then edi==0 or
    edi>=15 signed -> edi=3 (@0x41d300-09,
    negative edi kept by jl)."""
    v = _s32(val_eax & 0xFFFFFFFF)
    if 0 < v < 15:
        edi, src = v, "arg"
    else:
        r = _s32(rng_eax & 0xFFFFFFFF)
        rem = r - _trunc_div(r, 7) * 7
        edi, src = charge_table_4600a4(rem), "rng"
    if edi == 0 or edi >= 15:
        edi = 3
    return {"edi": edi, "src": src}


def charge_case5_gate_41d285(word44: int) -> dict:
    """Case5 gate @41d285 (slice 463):
    si=word[sub+0x44]; si<7 or si>12
    UNSIGNED -> exit clamp @41d360
    (@0x41d288-9a); else walk-mark by
    zword[sub+0x22] then word44++
    (@0x41d2a0-d6). Walk itself is the
    s461 walk_mark shape (key param)."""
    w = word44 & 0xFFFF
    if w < 7 or w > 12:
        return {"branch": "exit360"}
    return {"branch": "mark_inc", "new_word44": (w + 1) & 0xFFFF}


def charge_converge_41d34b(id22: int, word44: int) -> dict:
    """Converge store @41d34b (slice 463):
    edx=zword[sub+0x22], ax=word[sub
    +0x44]; word[0x465772+edx*2]=ax
    (@0x41d34b-58) — count word indexed
    by id22 into table at 465772."""
    return {"index": id22 & 0xFFFF, "stored": word44 & 0xFFFF}


def rng_step_43fa07(state_dword: int) -> dict:
    """RNG step @43fa07 (slice 464):
    edx preserved; eax=43f9fd() state ptr
    (call [0x4626b4] + 0xc, @0x43f9fd-06);
    eax==0 -> ret eax=0 (@0x43fa0d-0f,29);
    else state = state*0x41c64e6d + 0x3039
    (wrap), stored; eax=(state>>16)&0x7fff
    (@0x43fa11-24). Classic LCG rand."""
    new = (state_dword * 0x41C64E6D + 0x3039) & 0xFFFFFFFF
    return {"new_state": new, "ret": (new >> 16) & 0x7FFF}


def rng_seed_store_43fa2b(ptr_ok: bool, new_eax: int) -> dict:
    """RNG seed store @43fa2b (slice 464):
    edx=eax; call 43f9fd; ptr==0 -> skip
    (@0x43fa2b-39); else [ptr]=edx seed
    (@0x43fa37)."""
    if not ptr_ok:
        return {"stored": False}
    return {"stored": True, "value": new_eax & 0xFFFFFFFF}


def count_table_refs_465772() -> dict:
    """Count table refs (slice 464):
    15 objdump refs to 0x465772 (word
    array base): sites @41bd90/41bd9a/
    41bddf/41be0c/41be29/41be7a/41beb9/
    41bedc/41bff9/41c6ba/41cd2d/41cd3f/
    41d358(charge converge)/41d3f5/41d426."""
    return {"count": 15,
            "sites": [0x41BD90, 0x41BD9A, 0x41BDDF, 0x41BE0C,
                      0x41BE29, 0x41BE7A, 0x41BEB9, 0x41BEDC,
                      0x41BFF9, 0x41C6BA, 0x41CD2D, 0x41CD3F,
                      0x41D358, 0x41D3F5, 0x41D426]}


def rng_state_ptr_43f9fd(cb_ret: int) -> dict:
    """State getter @43f9fd (slice 465):
    call [0x4626b4] callback, eax+=0xc,
    ret (@0x43f9fd-06). +0xc applied
    unconditionally (even cb_ret==0)."""
    return {"ptr": (cb_ret + 0xC) & 0xFFFFFFFF}


def seed_init_401066(ret_43f9ce: int) -> dict:
    """Startup seed @40105f (slice 465):
    eax=0, edx=$0x45e12a, call 43f9ce
    (arg1=0 -> returns 4528f6 value, no
    store @0x43f9ef-f5); then call
    43fa2b seed-store (s464) with that
    eax (@0x40105f-6b); xor eax; call
    43fa40 rng-step discarded-ish."""
    return {"stored_value": ret_43f9ce & 0xFFFFFFFF,
            "steps": ["call43f9ce_arg0", "call43fa2b_seed"]}


def callback_census_4626b4() -> dict:
    """Callback slot census (slice 465,
    corrected R1): 46 refs = 45 indirect
    calls `call *0x4626b4` + 1 immediate
    store @457b47 rewriting slot to
    0x4578d0; zero reg stores. Initial
    dword in image = 0x452a56 (CRT
    thread-data getter VA, slots
    452a5b/452a5c adjacent). Sole seed
    caller @40106b (E8 scan)."""
    return {"call_refs": 45, "reg_stores": 0,
            "imm_stores": [0x457B47], "imm_value": 0x4578D0,
            "initial_dword": 0x452A56,
            "seed_callers": [0x40106B]}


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


def field40_get_41d704(dword24: int, word40: int) -> dict:
    """Field getter @41d704 (slice 469):
    eax=[eax+0x24]; mov ax,WORD [eax+0x40]
    ret (@0x41d70a-0b). WORD store keeps
    upper dword bits of the [eax+0x24]
    pointer value; callers mask &0xffff."""
    ret = ((dword24 & 0xFFFF0000) | (word40 & 0xFFFF)) & 0xFFFFFFFF
    return {"ret": ret, "ret_masked_ffff": ret & 0xFFFF}


def join_detach_432398(field30: int, self_link: bool,
                       field2c_of34: int) -> dict:
    """Join/detach @432398 (slice 469):
    ebx=ecx=eax; edx=[eax+0x20], eax=[eax+8]
    call 41d704, &0xffff, call 422c24 (result
    discarded, @0x432398-b4). [ebx+0x30]!=0
    -> call 443d84, [ebx+0x30]=0 (@4323b4-c9).
    [[ecx+8]+0x50]=0 always (@4323c9-d3).
    Destroy iff ebx != [ebx+0x34] OR
    [[ebx+0x34]+0x2c]==0 (@4323d3-e0): pool
    44e804(0x4664f4,node), head 44e670(+0x48),
    free 44dc8c([+0x40]), free 44dc8c(node).
    Skip-destroy iff self-linked and its
    +0x2c != 0 (@4323da-de -> 432403 ret)."""
    steps = ["call41d704", "and_ffff", "call422c24"]
    timer_clear = (field30 & 0xFFFFFFFF) != 0
    destroy = not (self_link and (field2c_of34 & 0xFFFFFFFF) != 0)
    dsteps = []
    if destroy:
        dsteps = ["pool44e804_4664f4", "head44e670_48",
                  "free44dc8c_field40", "free44dc8c_node"]
    return {"steps": steps,
            "timer_clear_443d84": timer_clear,
            "field30_after": 0,
            "store_field8_50_zero": True,
            "branch": "destroy" if destroy else "keep_selflinked",
            "destroy_steps": dsteps}


def gate_decide_432408(parent24: int, field38: int, spawn_ret: int,
                       old_counter28: int, ret_4327b8: int) -> dict:
    """Gate @432408 (slice 469):
    ecx=eax; eax=[eax+0x34]; cmp [+0x24],0
    signed jle -> ret0 (@0x43240d-14,44b).
    [ecx+0x38]!=0 -> edx=&[ecx+0x3c], ebx=0,
    call 432488 spawn-link; test ax,ax WORD
    je -> ret eax as-is (@432416-2b,44d).
    Counter: edx=movsx ax of old [+0x28],
    [+0x28]++ stored, call 4327b8; eax==0
    -> ret0 else ret1 (@43242d-4a)."""
    p = parent24 & 0xFFFFFFFF
    p_signed = p - 0x100000000 if p & 0x80000000 else p
    if p_signed <= 0:
        return {"branch": "parent24_nonpos_ret0", "ret": 0}
    if (field38 & 0xFFFFFFFF) != 0:
        if (spawn_ret & 0xFFFF) == 0:
            return {"branch": "spawn_word0_ret",
                    "ret": spawn_ret & 0xFFFFFFFF}
    old = old_counter28 & 0xFFFFFFFF
    w = old & 0xFFFF
    edx_sx = w - 0x10000 if w & 0x8000 else w
    new28 = (old + 1) & 0xFFFFFFFF
    if (ret_4327b8 & 0xFFFFFFFF) == 0:
        return {"branch": "counter_join0_ret0", "ret": 0,
                "new_counter28": new28, "edx_sx": edx_sx}
    return {"branch": "counter_join_ok_ret1", "ret": 1,
            "new_counter28": new28, "edx_sx": edx_sx}


def join_helper_4327b8(dx_word: int, field44_after: int) -> dict:
    """Join helper @4327b8 (slice 469):
    esi=eax, ecx=edx; [+0x44]=0; test dx,dx
    WORD jne (@0x4327be-cc). dx==0: ebx=0,
    edx=0, call 432620, eax=1, [+0x44]=1 ret
    (@4327ce-e3). dx!=0: call 44add0(esp,0,0),
    push esi, edx=movsx cx, ecx=0x432770,
    bl=[esi+0x5c], call 4524b0; ret [+0x44]
    (@4327e5-808)."""
    dx = dx_word & 0xFFFF
    if dx == 0:
        return {"branch": "gridbit432620_ret1", "ret": 1,
                "field44": 1,
                "steps": ["field44_zero", "call432620",
                          "field44_one"]}
    sx = dx - 0x10000 if dx & 0x8000 else dx
    return {"branch": "call4524b0_ret_field44",
            "ret": field44_after & 0xFFFFFFFF,
            "field44": field44_after & 0xFFFFFFFF,
            "edx_sx": sx,
            "steps": ["field44_zero", "call44add0",
                      "call4524b0_432770", "load_field44"]}


def join_gate_census_432398() -> dict:
    """Caller census (slice 469, E8 scan):
    432398 x6, 432408 x6, 4327b8 x1 (sole
    @432439 inside 432408), 41d704 x3,
    422c24 x9 sites."""
    return {"sites_432398": [0x43247D, 0x43251B, 0x4329B4,
                             0x432A90, 0x432AE4, 0x432B38],
            "sites_432408": [0x432459, 0x4324F9, 0x432992,
                             0x432A6E, 0x432AC0, 0x432B14],
            "sites_4327b8": [0x432439],
            "sites_41d704": [0x43234A, 0x4323A5, 0x4328FB],
            "sites_422c24": [0x41328F, 0x41338E, 0x41DE52,
                             0x4227A3, 0x42441C, 0x42448F,
                             0x42CA5E, 0x432354, 0x4323AF]}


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
                             unlock_ret: int) -> dict:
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
    return {"branch": "found_unlink",
            "ret": unlock_ret & 0xFFFFFFFF,
            "steps": steps + ["unlink_headslot", "free4543e4_node",
                              "unlock4626e4"]}


def thread_callees_census_459673() -> dict:
    """Thread-list caller census (slice 470,
    E8 scan): 459673 x2, 4596d4 x1 (@4579ef),
    459747 x2 (@457904 thread-block alloc,
    @45968c register)."""
    return {"sites_459673": [0x4579A0, 0x457B30],
            "sites_4596d4": [0x4579EF],
            "sites_459747": [0x457904, 0x45968C]}


def transition_apply_422c24(gate_word: int, head_ptr: int,
                            nodes: list, key1_eax: int,
                            key2_edx: int, ret_4509c0: int,
                            ret_450b40: int) -> dict:
    """Transition apply @422c24 (slice 471):
    ebx=eax key1, ecx=edx key2; word
    [463602]==0 -> ret eax=key1 (@422c2b-33,
    79); eax=[465d60] chain; word[eax]==0
    -> ret eax=head (@422c35-3e). Loop:
    edx=zx word[node]; edx==ebx(full dword)
    and [node+0xa]!=0 -> key2==-1: eax=
    [node+0xa] call 4509c0 ret (@422c50-6c);
    else eax=[node+0xa], edx=key2 call
    450b40 ret (@422c55-61). Advance:
    di=word[node+0xe] (WORD), eax+=0xe;
    di!=0 loop else ret eax (@422c6d-79).
    nodes = [(key_word, field_a, link_word)]."""
    if (gate_word & 0xFFFF) == 0:
        return {"branch": "gate_off", "ret": key1_eax & 0xFFFFFFFF,
                "steps": []}
    if not nodes or (nodes[0][0] & 0xFFFF) == 0:
        return {"branch": "empty_head", "ret": head_ptr & 0xFFFFFFFF,
                "steps": []}
    steps = []
    for i, (kword, field_a, link_word) in enumerate(nodes):
        steps.append("walk_node")
        matched = ((kword & 0xFFFF) == (key1_eax & 0xFFFFFFFF)
                   and (field_a & 0xFFFFFFFF) != 0)
        if matched:
            if (key2_edx & 0xFFFFFFFF) == 0xFFFFFFFF:
                return {"branch": "found_4509c0",
                        "ret": ret_4509c0 & 0xFFFFFFFF,
                        "call_arg_eax": field_a & 0xFFFFFFFF,
                        "steps": steps + ["call4509c0"]}
            return {"branch": "found_450b40",
                    "ret": ret_450b40 & 0xFFFFFFFF,
                    "call_arg_eax": field_a & 0xFFFFFFFF,
                    "call_arg_edx": key2_edx & 0xFFFFFFFF,
                    "steps": steps + ["call450b40"]}
        if (link_word & 0xFFFF) == 0:
            return {"branch": "exhausted",
                    "ret": (head_ptr + 0xE * (i + 1)) & 0xFFFFFFFF,
                    "steps": steps}
    return {"branch": "exhausted",
            "ret": (head_ptr + 0xE * len(nodes)) & 0xFFFFFFFF,
            "steps": steps}


def lookup_cb_45a95a(cb_ret: int) -> dict:
    """Lookup cb stub @45a95a (slice 471):
    call [0x462a10]; ret (@0x45a95a-60) —
    pure passthrough of slot callback."""
    return {"ret": cb_ret & 0xFFFFFFFF, "slot": 0x462A10}


def size_global_census_4629d4() -> dict:
    """Size global census (slice 471):
    [0x4629d4] image dword 0xe2 (thread
    block size arg to 459747 via 4578fe);
    7 refs: 6 loads + 1 store @45913f."""
    return {"image_value": 0xE2,
            "loads": [0x455EE5, 0x455EF5, 0x4578FE, 0x459137,
                      0x45AE13, 0x45AE21],
            "stores": [0x45913F]}


def release_all_4509c0(gate_word: int, base_eax: int,
                       slots8_present: list) -> dict:
    """Release all slots @4509c0 (slice 472):
    word[462414]==0 -> ret (@4509c4-cc);
    eax==0 -> ret (@4509ce-d0); else walk
    8 dword slots [eax+0x20) step 4
    (@4509d2-f4): nonzero slot -> push slot,
    call [vt+0x48], push 0+slot, call
    [vt+0x34] (@4509dd-ec)."""
    if (gate_word & 0xFFFF) == 0:
        return {"branch": "gate_off", "released_offsets": [],
                "steps": []}
    if (base_eax & 0xFFFFFFFF) == 0:
        return {"branch": "null_base", "released_offsets": [],
                "steps": []}
    offsets = []
    steps = []
    for i, present in enumerate(slots8_present[:8]):
        if present:
            offsets.append(i * 4)
            steps = steps + ["vt48_call", "vt34_call0"]
    return {"branch": "walk_all_8", "released_offsets": offsets,
            "steps": steps}


def release_slot_450b40(gate_word: int, base_eax: int,
                        index_edx: int, slot_present: bool) -> dict:
    """Release one slot @450b40 (slice 472):
    word[462414]==0 -> ret; eax==0 -> ret;
    edx signed <0 -> ret (@450b50-52 jl);
    edx signed >=8 -> ret (@450b54-57 jge);
    ebx=eax+edx*4, [ebx]==0 -> ret; else
    [vt+0x48] then [vt+0x34] release pair
    (@450b59-74). index_edx is signed."""
    if (gate_word & 0xFFFF) == 0:
        return {"branch": "gate_off", "released": False}
    if (base_eax & 0xFFFFFFFF) == 0:
        return {"branch": "null_base", "released": False}
    if index_edx < 0:
        return {"branch": "index_neg", "released": False}
    if index_edx >= 8:
        return {"branch": "index_ge8", "released": False}
    if not slot_present:
        return {"branch": "slot_null", "released": False}
    return {"branch": "released", "released": True,
            "slot_offset": index_edx * 4,
            "steps": ["vt48_call", "vt34_call0"]}


def head_swap_45a961(ptr_eax: int, ptr_edx: int, ptr_ebx: int,
                     at_eax: int, at_edx: int, at_ebx: int,
                     head08: int, head0c: int, head10: int) -> dict:
    """Head swap @45a961 (slice 472, zero E8
    callers — pointer entry): ptr!=0 swaps
    [462a08]/[462a0c]/[462a10] with ptr
    first dword (@45a961-99). ret eax: ebx
    path -> at_ebx; elif edx -> at_edx;
    else original eax ptr (@45a967-99)."""
    h08 = head08 & 0xFFFFFFFF
    h0c = head0c & 0xFFFFFFFF
    h10 = head10 & 0xFFFFFFFF
    s_eax = None
    s_edx = None
    s_ebx = None
    ret = ptr_eax & 0xFFFFFFFF
    if (ptr_eax & 0xFFFFFFFF) != 0:
        s_eax = h08
        h08 = at_eax & 0xFFFFFFFF
    if (ptr_edx & 0xFFFFFFFF) != 0:
        s_edx = h0c
        h0c = at_edx & 0xFFFFFFFF
        ret = at_edx & 0xFFFFFFFF
    if (ptr_ebx & 0xFFFFFFFF) != 0:
        s_ebx = h10
        h10 = at_ebx & 0xFFFFFFFF
        ret = at_ebx & 0xFFFFFFFF
    return {"head08": h08, "head0c": h0c, "head10": h10,
            "ret": ret, "stored_eax": s_eax, "stored_edx": s_edx,
            "stored_ebx": s_ebx}


def size_global_add_459133(arg_eax: int, cur_4629d4: int) -> dict:
    """Size global add @459133 (slice 472,
    zero E8 callers): edx=eax arg; eax=
    [4629d4]; ebx=eax+edx; [4629d4]=ebx;
    ret eax=ebx (@459133-47)."""
    new = (cur_4629d4 + arg_eax) & 0xFFFFFFFF
    return {"ret": new, "new_value": new}


def device_gate_census_462414() -> dict:
    """Device gate census (slice 473):
    word [0x462414] image 0; 21 refs =
    2 stores (@450292 reg word, @45041d
    imm word 1) + 19 cmpw readers gate
    checks (4509c4/450b42 release gates
    among them, cf slice 472)."""
    return {"image_value": 0, "total_refs": 21,
            "stores": [0x450292, 0x45041D], "readers": 19}


def head_cb_stubs_45a94c() -> dict:
    """Head callback stubs (slice 473):
    slots [462a08]=0x45ae9a, [462a0c]=
    0x45af6e, [462a10]=0x45a949 image;
    stubs @45a94c/@45a953/@45a95a call
    respective slot + ret. Slot10 initial
    target 0x45a949 = xor eax,eax; ret
    zero stub (@45a949-4b)."""
    return {"slots": {0x462A08: 0x45AE9A, 0x462A0C: 0x45AF6E,
                      0x462A10: 0x45A949},
            "stub_entries": [0x45A94C, 0x45A953, 0x45A95A],
            "zero_stub": 0x45A949}


def lock_slot_init_457ade(reg_eax: int) -> dict:
    """Lock slot init @457ade (slice 473):
    [4626e0]=eax (caller lock cb) @457ade;
    edx=0x45783d imm @457ae3; [4626e4]=edx
    @457af7 (fixed unlock cb entry: mov
    eax,0x472a44 jmp 4578ab @45783d-42)."""
    return {"store_4626e0": reg_eax & 0xFFFFFFFF,
            "store_4626e4": 0x45783D}


def lock_cb_census_4626e0() -> dict:
    """Lock cb census (slice 473): image
    [4626e0]=[4626e4]=0x452a5b (ret stub,
    slice 466); stores @457ade/@457af7 in
    one init; e0 calls @45967a/@4596d9
    (register/unregister lock), e4 calls
    @4596c8/@459714 (unlock)."""
    return {"image_e0": 0x452A5B, "image_e4": 0x452A5B,
            "stores": [0x457ADE, 0x457AF7],
            "calls_e0": [0x45967A, 0x4596D9],
            "calls_e4": [0x4596C8, 0x459714]}


def lock_decide_457849(owner8: int, locked4: int, count_c: int,
                       my_tid: int) -> dict:
    """Lock body @457849 (slice 474): ebx=ctx
    eax; esi=GetCurrentThreadId via 45b46c
    (@45784e-58); owner8==esi -> inc [ctx+c]
    ret (@45785a-5c,9d). [ctx+4]!=0 -> wait
    path: 45b460(handle,-1), owner=esi, inc
    count (@45785e-63,890-9d). [ctx+4]==0 ->
    lock global 472a34 (recursive call),
    create 45b466(0,0,0) if still 0, [ctx+4]
    =1,[ctx]=handle, unlock global, then
    same wait path (@457865-95). Entries
    45783d/457844 set eax=472a44/472a54."""
    cnt = (count_c + 1) & 0xFFFFFFFF
    if (owner8 & 0xFFFFFFFF) == (my_tid & 0xFFFFFFFF):
        return {"branch": "recursive_same_tid",
                "owner_after": owner8 & 0xFFFFFFFF,
                "locked4_after": locked4 & 0xFFFFFFFF,
                "count_after": cnt,
                "steps": ["gettid45b46c", "inc_count_c"]}
    if (locked4 & 0xFFFFFFFF) != 0:
        return {"branch": "wait_existing",
                "owner_after": my_tid & 0xFFFFFFFF,
                "locked4_after": locked4 & 0xFFFFFFFF,
                "count_after": cnt,
                "steps": ["gettid45b46c", "wait45b460",
                          "store_owner", "inc_count_c"]}
    return {"branch": "create_then_wait",
            "owner_after": my_tid & 0xFFFFFFFF,
            "locked4_after": 1, "count_after": cnt,
            "steps": ["gettid45b46c", "lock_global472a34",
                      "create45b466", "store_handle_locked1",
                      "unlock_global472a34", "wait45b460",
                      "store_owner", "inc_count_c"]}


def unlock_decide_4578ab(count_c: int) -> dict:
    """Unlock tail @4578ab (slice 474):
    edx=[eax+0xc] count; test/jbe (unsigned
    zero) -> ret (@4578af-b4); else
    [eax+0xc]=count-1; !=0 -> ret (@4578b6-
    be); ==0 -> esi=[eax] handle, [eax+8]=
    0 owner cleared, call 45b45a(handle)
    (@4578c0-c6). Entries: 45783d jmp with
    eax=472a44, 4578a6 fallthrough eax=
    472a54."""
    c = count_c & 0xFFFFFFFF
    if c == 0:
        return {"branch": "count_zero_ret", "count_after": 0,
                "owner_cleared": False, "steps": []}
    new = c - 1
    if new != 0:
        return {"branch": "dec_kept", "count_after": new,
                "owner_cleared": False, "steps": []}
    return {"branch": "dec_release", "count_after": 0,
            "owner_cleared": True,
            "steps": ["clear_owner8", "release45b45a_handle"]}


def lock_imports_45b466() -> dict:
    """Lock thunk imports (slice 475):
    45b466 jmp [4734b4] CreateMutexA
    (objdump -x RVA 734b4, called with
    ecx=0 pushed x3 @457875-78);
    45b460 jmp [473564] WaitForSingleObject
    (handle,-1 @457890-95); 45b45a jmp
    [473530] ReleaseMutex (handle @4578c2).
    E8 sites: create x2, wait x2, rel x1."""
    return {"create": {"thunk": 0x45B466, "slot": 0x4734B4,
                       "import": "CreateMutexA",
                       "sites": [0x457878, 0x457AFD]},
            "wait": {"thunk": 0x45B460, "slot": 0x473564,
                     "import": "WaitForSingleObject",
                     "sites": [0x457895, 0x45AF53]},
            "release": {"thunk": 0x45B45A, "slot": 0x473530,
                        "import": "ReleaseMutex",
                        "sites": [0x4578C6]}}


def head_target_45af6e_decide(dword_4726e0: int) -> dict:
    """Head target @45af6e (slice 475):
    call [4626f8], call 457577 (@45af70-76);
    [4726e0]==0 -> eax=1 call 4579c8
    (@45af7b-89); push 0 call 45b400
    (@45af8e-90); pops ret (@45af95-97)."""
    steps = ["call4626f8", "call457577"]
    if (dword_4726e0 & 0xFFFFFFFF) == 0:
        branch = "init4579c8_called"
        steps = steps + ["call4579c8_arg1"]
    else:
        branch = "already_init_skip"
    return {"branch": branch, "steps": steps + ["call45b400_arg0"]}


def head_target_45ae9a_decide(slot_4626b0: int,
                              ret_45792f: int) -> dict:
    """Head target @45ae9a (slice 475):
    esi=eax, ebp=ebx; [4626b0]!=-1 -> main
    @45aec5 (@45aea5-ae); ==-1 -> call
    45792f tls-alloc-init; ret==0 -> eax=
    edx(-1) jmp epilogue @45af66 ret -1
    (@45aeb0-bb); ret!=0 -> call 457a3f
    then main (@45aec0-c5)."""
    if (slot_4626b0 & 0xFFFFFFFF) != 0xFFFFFFFF:
        return {"branch": "main_path", "steps": ["main_45aec5"]}
    if (ret_45792f & 0xFFFFFFFF) == 0:
        return {"branch": "alloc_fail_retm1", "ret": 0xFFFFFFFF,
                "steps": ["call45792f", "ret_minus1"]}
    return {"branch": "init457a3f_then_main",
            "steps": ["call45792f", "call457a3f", "main_45aec5"]}


def node_link_4229a0(gate_word: int, ret_40514c: int,
                     ret_422a54: int) -> dict:
    """Node link @4229a0 (slice 476):
    ebx=eax node, eax=edx arg; word
    [463602]==0 -> eax=0 ret (@4229a8-b8);
    else edx=esp out, call 40514c
    (@4229b9-bb), edx=eax, eax=node, call
    422a54, ret eax (@4229c0-cd)."""
    if (gate_word & 0xFFFF) == 0:
        return {"branch": "gate_off_ret0", "ret": 0, "steps": []}
    return {"branch": "lookup422a54",
            "ret": ret_422a54 & 0xFFFFFFFF,
            "edx_to_422a54": ret_40514c & 0xFFFFFFFF,
            "steps": ["call40514c_point", "call422a54_node"]}


def transition_lookup_422a54(gate_word: int, nodes: list,
                             key_ecx: int, arg2_esi: int,
                             ret_4229d0: int, ret_450a84: int,
                             ret_450b28: int) -> dict:
    """Transition lookup @422a54 (slice 476):
    ecx=key, esi=arg2, edi=0; gate word
    [463602]==0 (WORD test) -> eax=0 exit
    (@422a5f-6f). Chain [465d60] word0 ->
    exit ret edi=0 (@422a7a-7e,b2e). Walk
    0xe-stride: zx word==key (full dword
    cmp) and [+0xa]!=0 else advance
    (@422a84-95,422b1e-28). Match: arg2!=0
    and byte[+2]&2 -> 40508c+4229d0 eax
    else eax=0 (@422a9b-b7); edx=[+4]+eax.
    byte&4==0 and edx<=-10000 signed ->
    450a84([+a]); ret<0x5dc unsigned ->
    exit ret0 (@422ac1-db). Else byte&4 ->
    4507b0 else 450834, then 450b28 -> edi
    (@422add-fd); arg2!=0 and byte&2 ->
    422cd4 else exit; ret=edi (@422aff-
    422b2e). nodes=(key,byte2,field4,
    field_a,link)."""
    if (gate_word & 0xFFFF) == 0:
        return {"branch": "gate_off", "ret": 0, "steps": []}
    if not nodes or (nodes[0][0] & 0xFFFF) == 0:
        return {"branch": "empty_head", "ret": 0, "steps": []}
    steps = []
    for (kword, byte2, field4, field_a, link_word) in nodes:
        steps.append("walk_node")
        matched = ((kword & 0xFFFF) == (key_ecx & 0xFFFFFFFF)
                   and (field_a & 0xFFFFFFFF) != 0)
        if not matched:
            if (link_word & 0xFFFF) == 0:
                return {"branch": "exhausted", "ret": 0,
                        "steps": steps}
            continue
        msteps = list(steps)
        eax_mid = 0
        if ((arg2_esi & 0xFFFFFFFF) != 0) and (byte2 & 0x2):
            eax_mid = ret_4229d0 & 0xFFFFFFFF
            msteps = msteps + ["call40508c", "call4229d0"]
        total = (field4 + eax_mid) & 0xFFFFFFFF
        total_s = total - 0x100000000 if total & 0x80000000 else total
        if (byte2 & 0x4) == 0 and total_s <= -10000:
            msteps = msteps + ["call450a84"]
            if (ret_450a84 & 0xFFFFFFFF) < 0x5DC:
                return {"branch": "match_low450a84_ret0", "ret": 0,
                        "steps": msteps}
        if byte2 & 0x4:
            msteps = msteps + ["call4507b0"]
        else:
            msteps = msteps + ["call450834"]
        msteps = msteps + ["call450b28"]
        if ((arg2_esi & 0xFFFFFFFF) != 0) and (byte2 & 0x2):
            return {"branch": "match_call422cd4",
                    "ret": ret_450b28 & 0xFFFFFFFF,
                    "steps": msteps + ["call422cd4"]}
        return {"branch": "match_ret450b28",
                "ret": ret_450b28 & 0xFFFFFFFF, "steps": msteps}
    return {"branch": "exhausted", "ret": 0, "steps": steps}


def link_census_4229a0() -> dict:
    """Link/lookup census (slice 476, E8
    scan): 4229a0 x3, 422a54 x7 sites."""
    return {"sites_4229a0": [0x41D510, 0x41D68D, 0x43290C],
            "sites_422a54": [0x42278C, 0x42297C, 0x422999, 0x4229C4,
                             0x422C98, 0x4232C2, 0x423626]}


def grid_to_pixel_40514c(src_w0: int, src_w1: int,
                         off_4635e8: int, off_4635ea: int) -> dict:
    """Grid->pixel @40514c (slice 477):
    ebx=eax src words, eax=edx dst; dx=
    word[src]<<4 -> [dst] WORD, word[src+2]
    <<3 -> [dst+2] WORD (@405154-6b; WORD
    stores discard garbage upper bits of
    edx/ebx/esi/ecx mid-computation);
    [dst] += 8-word[4635e8], [dst+2] +=
    4-word[4635ea] (@40516f-92). ret eax=
    dst ptr. Inverse family of 4050b8
    (screen->world) with center +8/+4."""
    out_x = (((src_w0 & 0xFFFF) << 4) + 8
             - (off_4635e8 & 0xFFFF)) & 0xFFFF
    out_y = (((src_w1 & 0xFFFF) << 3) + 4
             - (off_4635ea & 0xFFFF)) & 0xFFFF
    return {"out_w0": out_x, "out_w1": out_y}


def gridpx_census_40514c() -> dict:
    """40514c caller census (slice 477,
    E8 scan): 18 sites."""
    return {"count": 18,
            "sites": [0x4141C2, 0x4159AA, 0x4188B2, 0x419929,
                      0x41B6EB, 0x41C8DB, 0x41C988, 0x41D945,
                      0x41D953, 0x41DAED, 0x41DAFB, 0x41DF86,
                      0x41DF96, 0x41E301, 0x41E314, 0x4229BB,
                      0x4232AC, 0x423611]}


def copy_stub_405078(dst_eax: int) -> dict:
    """Copy stub @405078 (slice 478):
    ebx=eax; edx=0x464334; call 44ae08;
    eax=ebx ret (@405078-8a)."""
    return {"ret": dst_eax & 0xFFFFFFFF,
            "steps": ["call44ae08_src464334"]}


def midpoint_score_4229d0(w0: int, w1: int, dword_469012: int,
                          dword_469014: int,
                          ret_44aefc: int) -> dict:
    """Midpoint score @4229d0 (slice 478):
    call 405078(local) (@4229d9); half_x =
    trunc2(sar16 [469012]) via (v-(v>>31))
    sar1 (@4229de-f0), word0 += half_x WORD
    store; half_y likewise [469014]
    (@4229fa-1b); call 44aefc(local, src)
    (@422a20-24); eax signed <=0x12c ->
    ret 0 (@422a29-2e,4a); <=0x2bc ->
    ret (0x12c-eax)<<3 (@422a30-48); else
    ret 0xffffd8f0 (@422a37-3c)."""
    def half(dword):
        x = dword & 0xFFFFFFFF
        if x & 0x80000000:
            x -= 0x100000000
        hi = x >> 16
        return (hi - (-1 if hi < 0 else 0)) >> 1
    new_w0 = ((w0 & 0xFFFF) + half(dword_469012)) & 0xFFFF
    new_w1 = ((w1 & 0xFFFF) + half(dword_469014)) & 0xFFFF
    dist = ret_44aefc & 0xFFFFFFFF
    if dist & 0x80000000:
        dist -= 0x100000000
    steps = ["call405078", "call44aefc"]
    if dist <= 0x12C:
        return {"branch": "near_ret0", "ret": 0,
                "new_w0": new_w0, "new_w1": new_w1, "steps": steps}
    if dist <= 0x2BC:
        return {"branch": "mid_scaled",
                "ret": ((0x12C - dist) << 3) & 0xFFFFFFFF,
                "new_w0": new_w0, "new_w1": new_w1, "steps": steps}
    return {"branch": "far_retm10000", "ret": 0xFFFFD8F0,
            "new_w0": new_w0, "new_w1": new_w1, "steps": steps}


def midpoint_census_4229d0() -> dict:
    """Midpoint census (slice 478, E8
    scan): 4229d0 x3, 405078 x3, 44aefc x7."""
    return {"sites_4229d0": [0x422AB0, 0x422BA5, 0x422D5F],
            "sites_405078": [0x4229D9, 0x4272FF, 0x43CC97],
            "sites_44aefc": [0x417C0A, 0x4199FB, 0x422A24, 0x423C67,
                             0x42704B, 0x435C3B, 0x446A0F]}


def transition_insert_422cd4(key1_eax: int, key2_edx: int,
                             field4_ebx: int, entries: list,
                             alloc_ok: bool,
                             ret_40f7d0: int) -> dict:
    """Transition insert @422cd4 (slice 479):
    edi=eax key1, esi=edx key2, ebp=ebx
    field4; walk [465d84] cell list: match
    [node]==key1 and [node+4]==key2 -> ret
    cell ptr (@422cdd-ef,26). Miss -> alloc
    44e3b0(head 465d7c, size 0x14); fail ->
    ret 0 (@422cf8-09); ok: [node]=key1,
    [+4]=key2, [+8]=field4, 40f7d0(point
    ecx -> [+0xc]), [+0x10]=0x7370746c
    'lpts' tag (@422d0b-1f)."""
    for (e1, e2) in entries:
        if ((e1 & 0xFFFFFFFF) == (key1_eax & 0xFFFFFFFF)
                and (e2 & 0xFFFFFFFF) == (key2_edx & 0xFFFFFFFF)):
            return {"branch": "exists_ret", "steps": ["walk465d84"]}
    if not alloc_ok:
        return {"branch": "alloc_fail_ret0", "ret": 0,
                "steps": ["walk465d84", "alloc44e3b0_20"]}
    return {"branch": "inserted",
            "ret": ret_40f7d0 & 0xFFFFFFFF,
            "steps": ["walk465d84", "alloc44e3b0_20",
                      "store_key1_key2_field4", "copy40f7d0_point",
                      "tag_lpts_7370746c"],
            "tag": 0x7370746C, "node_size": 0x14}


def memcpy4_44ae08(dst_eax: int, src_edx: int) -> dict:
    """Memcpy-4 @44ae08 (slice 479):
    ecx=4 forced (@44ae0e); 1 dword +
    0 byte rep movs (@44ae17-24); ret
    eax=dst (@44ae26-27). 42 E8 callers."""
    return {"ret": dst_eax & 0xFFFFFFFF,
            "steps": ["copy4bytes_44ae08"],
            "src": src_edx & 0xFFFFFFFF}


def field20_get_450b28(ptr_eax: int, gate_word: int,
                       field20: int) -> dict:
    """Field20 getter @450b28 (slice 479):
    eax==0 -> ret0 (@450b28-2a,36);
    word[462414]==0 -> ret0 (@450b2c-34);
    else eax=[eax+0x20] ret (@450b39-3c)."""
    if (ptr_eax & 0xFFFFFFFF) == 0:
        return {"branch": "null_eax_ret0", "ret": 0}
    if (gate_word & 0xFFFF) == 0:
        return {"branch": "gate_off_ret0", "ret": 0}
    return {"branch": "field20_ok", "ret": field20 & 0xFFFFFFFF}


def insert_census_422cd4() -> dict:
    """Insert census (slice 479, E8 scan):
    422cd4 x2, 450b28 x2, 44ae08 x42
    (first 0x402b29, last 0x44fc4c)."""
    return {"sites_422cd4": [0x422B17, 0x422BD7],
            "sites_450b28": [0x422AF8, 0x422BCE],
            "memcpy4_44ae08": {"count": 42, "first": 0x402B29,
                               "last": 0x44FC4C}}


def list_sweep_422d2c(entries: list) -> dict:
    """List sweep @422d2c (slice 480, zero
    E8 callers): ecx=[465d84] cell walk
    (@422d30-38 null ret); per node ebx=
    [cell]: edx=[node+4], eax=[node], esi=
    [cell+4] next, call 450a40; ax WORD==0
    -> unlink cell via 44e5a4(pool 465d7c)
    (@422d44-55); else 4229d0(node+0xc
    point) score, ecx=[node+8]+score,
    call 4509fc(key1,key2,total)
    (@422d5c-70); advance ecx=esi
    (@422d75-79). entries=(k1,k2,f4,ax40)."""
    if not entries:
        return {"branch": "empty_list", "outcomes": [], "steps": []}
    outcomes = []
    steps = []
    for (k1, k2, f4, ax40) in entries:
        if (ax40 & 0xFFFF) == 0:
            outcomes.append("unlinked")
            steps = steps + ["call450a40", "unlink44e5a4_cell"]
        else:
            outcomes.append("kept_scored")
            steps = steps + ["call450a40", "score4229d0", "call4509fc"]
    return {"branch": "swept", "outcomes": outcomes, "steps": steps}


def point_copy_40f7d0(src_w0: int, src_w1: int,
                      dst_eax: int) -> dict:
    """Point copy @40f7d0 (slice 480):
    bx=word[edx] -> [eax]; dx=word[edx+2]
    -> [eax+2]; ret eax=dst (@40f7d0-e0).
    71 E8 callers (first 0x403cf5)."""
    return {"ret": dst_eax & 0xFFFFFFFF,
            "stored_w0": src_w0 & 0xFFFF,
            "stored_w1": src_w1 & 0xFFFF,
            "steps": ["copy_words40f7d0"]}


def sweep_census_422d2c() -> dict:
    """Sweep census (slice 480, E8 scan):
    422d2c x0 (pointer entry), 40f7d0 x71
    first/last, 450a40 x2 sites."""
    return {"sites_422d2c": [],
            "pointcopy40f7d0": {"count": 71, "first": 0x403CF5,
                                "last": 0x43EAC5},
            "sites_450a40": [0x422D44, 0x450823]}


def apply_total_4509fc(gate_word: int, base_eax: int,
                       index_edx: int, total_ebx: int,
                       ret_vt3c: int) -> dict:
    """Apply total @4509fc (slice 481):
    gate word[462414]==0 -> ret eax base
    (@4509fd-05,22); eax==0 -> ret 0
    (@450a07-09); ebx signed < -10000 ->
    clamp ebx=0xffffd8f0 (jge keep
    @450a0b-13); push ebx, eax=[eax+edx*4]
    slot, push, call [vt+0x3c] ret
    (@450a18-1f)."""
    if (gate_word & 0xFFFF) == 0:
        return {"branch": "gate_off", "ret": base_eax & 0xFFFFFFFF,
                "steps": []}
    if (base_eax & 0xFFFFFFFF) == 0:
        return {"branch": "null_base", "ret": 0, "steps": []}
    t = total_ebx & 0xFFFFFFFF
    if t & 0x80000000:
        t -= 0x100000000
    clamped = -10000 if t < -10000 else t
    return {"branch": "vt3c_call",
            "ret": ret_vt3c & 0xFFFFFFFF,
            "arg_total_clamped": clamped & 0xFFFFFFFF,
            "steps": ["clamp_total_min_m10000", "vt3c_call"]}


def apply_raw_450a24(gate_word: int, base_eax: int,
                     index_edx: int, total_ebx: int,
                     ret_vt40: int) -> dict:
    """Apply raw twin @450a24 (slice 481,
    zero E8 callers): same gates; push ebx
    UNCLAMPED, eax=[eax+edx*4], call
    [vt+0x40] (@450a25-3a)."""
    if (gate_word & 0xFFFF) == 0:
        return {"branch": "gate_off", "ret": base_eax & 0xFFFFFFFF,
                "steps": []}
    if (base_eax & 0xFFFFFFFF) == 0:
        return {"branch": "null_base", "ret": 0, "steps": []}
    return {"branch": "vt40_call",
            "ret": ret_vt40 & 0xFFFFFFFF,
            "arg_total": total_ebx & 0xFFFFFFFF,
            "steps": ["vt40_call"]}


def filter_450a40(gate_word: int, base_eax: int, index_edx: int,
                  slot_null: bool, vt24_ret: int,
                  flags_byte: int) -> dict:
    """Filter @450a40 (slice 481): gate0 /
    eax0 / slot [base+idx*4]==0 -> ret0
    (@450a45-5c); call [vt+0x24](slot,&flags
    local) (@450a5e-66); eax!=0 -> ret0
    (@450a69-6b); byte[local]&5==0 -> ret0
    (@450a6d-71); else eax=1 ret
    (@450a73-78)."""
    if (gate_word & 0xFFFF) == 0:
        return {"branch": "gate_off", "ret": 0, "steps": []}
    if (base_eax & 0xFFFFFFFF) == 0:
        return {"branch": "null_base", "ret": 0, "steps": []}
    if slot_null:
        return {"branch": "null_slot", "ret": 0, "steps": []}
    if (vt24_ret & 0xFFFFFFFF) != 0:
        return {"branch": "vt24_nonzero_ret0", "ret": 0,
                "steps": ["vt24_call"]}
    if (flags_byte & 0x5) == 0:
        return {"branch": "flags_clear_ret0", "ret": 0,
                "steps": ["vt24_call"]}
    return {"branch": "keep_ret1", "ret": 1, "steps": ["vt24_call"]}


def apply_census_4509fc() -> dict:
    """Apply census (slice 481, E8 scan):
    4509fc x1 (@422d70), 450a24 x0
    (pointer entry), 450a40 x2."""
    return {"sites_4509fc": [0x422D70],
            "sites_450a24": [],
            "sites_450a40": [0x422D44, 0x450823]}


def slot_query1_4507b0(arg2_edx: int, ret_450940: int) -> dict:
    """Slot query mode1 @4507b0 (slice 482):
    ebx=edx arg2, ecx=0, edx=1, call 450940,
    ret eax (@4507b0-c2). Sole caller
    @422ae6 (lookup byte&4 dispatch)."""
    return {"branch": "mode1", "ret": ret_450940 & 0xFFFFFFFF,
            "arg_edx_to_callee": 1,
            "arg_ebx_to_callee": arg2_edx & 0xFFFFFFFF,
            "steps": ["call450940"]}


def slot_query0_450834(arg2_edx: int, ret_450940: int) -> dict:
    """Slot query mode0 @450834 (slice 482):
    ebx=edx arg2, ecx=0, edx=0, call 450940,
    ret eax (@450834-43). Callers @422af0,
    @422bc5."""
    return {"branch": "mode0", "ret": ret_450940 & 0xFFFFFFFF,
            "arg_edx_to_callee": 0,
            "arg_ebx_to_callee": arg2_edx & 0xFFFFFFFF,
            "steps": ["call450940"]}


def scale_ratio_450a84(field28: int, out_word: int,
                       out_dword: int) -> dict:
    """Scale ratio @450a84 (slice 482):
    vt+0x14 call fills locals (@450a8a-9d);
    ecx=zx word[esp+0xc] * dword[esp+4]
    wrap (@450aa0-ab); eax=[ebx+0x28]
    scaled x1000 via shl5/sub/shl2/add/shl3
    (@450aae-bd); xor edx; div ecx unsigned
    (@450ac0-c2). div-by-zero: binary faults
    (#DE); model returns branch div_zero."""
    num = (field28 * 1000) & 0xFFFFFFFF
    den = ((out_word & 0xFFFF) * (out_dword & 0xFFFFFFFF)) & 0xFFFFFFFF
    if den == 0:
        return {"branch": "div_zero", "ret": 0,
                "num": num, "den": den, "steps": ["vt14_call", "div"]}
    return {"branch": "ratio", "ret": num // den,
            "num": num, "den": den, "steps": ["vt14_call", "div"]}


def slotquery_census_4507b0() -> dict:
    """Slot query census (slice 482, E8
    scan): 450a84 x11, 4507b0 x1, 450834 x2."""
    return {"sites_450a84": [0x4150D4, 0x4228F5, 0x422AD1, 0x422B7D,
                             0x422BB5, 0x422BE3, 0x422BFB, 0x4230AA,
                             0x429B65, 0x429B7D, 0x429B95],
            "sites_4507b0": [0x422AE6],
            "sites_450834": [0x422AF0, 0x422BC5]}


def slot_finder_450844(slots: list, field20: int,
                       vt50_ret: int, ret4504b4_ax: int) -> dict:
    """Slot finder @450844 (slice 483):
    slots=(present,vt24_ret,flags) x8.
    start = field20+1 signed, >=8 -> 0
    (@45085e-64). Phase1 rotate 8: present
    vt+0x24 call (ret!=0 clears flags);
    flags&5==0 -> found (@450866-8e).
    Phase2: scan rotation for first present
    slot, evict vt+0x48/vt+0x34 pair, take
    it; all-empty -> none (@45089d-c5).
    Tail: vt+0x24 re-call on found; flags&2:
    vt+0x50 ret!=0 -> clear; ==0 -> 4504b4
    ax==0 -> clear (@4508dd-921). Exit always
    stores [base+0x20]=idx local (@450929)."""
    raw = field20 & 0xFFFFFFFF
    f20 = raw - 0x100000000 if raw & 0x80000000 else raw
    start = f20 + 1
    if start >= 8:
        start = 0
    steps = []
    found_idx = None
    branch = None
    for i in range(8):
        idx = (start + i) % 8
        present, vt24, flags = slots[idx]
        if not present:
            continue
        steps.append("vt24_call")
        eff = 0 if (vt24 & 0xFFFFFFFF) != 0 else flags & 0xFF
        if (eff & 0x5) == 0:
            found_idx = idx
            branch = "found_phase1"
            break
    if found_idx is None:
        j = start
        evicted = None
        for _i in range(8):
            if slots[j][0]:
                evicted = j
                break
            j = (j + 1) % 8
        if evicted is None:
            return {"branch": "none_ret_null", "slot_index": None,
                    "field20_after": 0, "rot_start": start,
                    "steps": steps}
        found_idx = evicted
        branch = "found_evict"
        steps = steps + ["vt48_call", "vt34_call0"]
    steps.append("vt24_call")
    present, vt24, flags = slots[found_idx]
    eff = 0 if (vt24 & 0xFFFFFFFF) != 0 else flags & 0xFF
    if (eff & 0x2) != 0:
        steps.append("vt50_call")
        if (vt50_ret & 0xFFFFFFFF) != 0:
            return {"branch": "cleared_vt50", "slot_index": None,
                    "field20_after": found_idx, "rot_start": start,
                    "steps": steps}
        steps.append("call4504b4")
        if (ret4504b4_ax & 0xFFFF) == 0:
            return {"branch": "cleared_4504b4", "slot_index": None,
                    "field20_after": found_idx, "rot_start": start,
                    "steps": steps}
    return {"branch": branch, "slot_index": found_idx,
            "field20_after": found_idx, "rot_start": start,
            "steps": steps}


def query_core_450940(gate_word: int, base_eax: int, mode_edx: int,
                      total_ebx: int, finder_slot: bool,
                      vt30_ret: int, assert_ret: int) -> dict:
    """Query core @450940 (slice 483):
    gate [462414]==0 -> eax=0 ret
    (@450941-49); eax==0 -> assert2712
    (@45094f-68); call 450844 finder;
    finder==0 -> assert 45da20 path
    (@450970-72,9a6-b9); mode01 = dx!=0
    WORD setne; vt+0x30(0,0,mode01,slot)
    ret signed <0 -> assert path
    (@450974-8c); clamp total min -10000;
    vt+0x3c(total,slot); ret 0 (@45098e-a5)."""
    if (gate_word & 0xFFFF) == 0:
        return {"branch": "gate_off", "ret": 0, "steps": []}
    if (base_eax & 0xFFFFFFFF) == 0:
        return {"branch": "null_base_assert2712",
                "ret": assert_ret & 0xFFFFFFFF,
                "steps": ["assert44abe0_2712"]}
    if not finder_slot:
        return {"branch": "no_slot_assert",
                "ret": assert_ret & 0xFFFFFFFF,
                "steps": ["call450844", "assert44abe0_45da20"]}
    mode01 = 1 if (mode_edx & 0xFFFF) != 0 else 0
    v = vt30_ret & 0xFFFFFFFF
    if v & 0x80000000:
        v -= 0x100000000
    if v < 0:
        return {"branch": "vt30_neg_assert",
                "ret": assert_ret & 0xFFFFFFFF,
                "steps": ["call450844", "vt30_call",
                          "assert44abe0_45da20"],
                "arg_mode01": mode01}
    t = total_ebx & 0xFFFFFFFF
    if t & 0x80000000:
        t -= 0x100000000
    clamped = -10000 if t < -10000 else t
    return {"branch": "applied_ret0", "ret": 0,
            "arg_mode01": mode01,
            "arg_total_clamped": clamped & 0xFFFFFFFF,
            "steps": ["call450844", "vt30_call",
                      "clamp_total_min_m10000", "vt3c_call"]}


def finder_census_450844() -> dict:
    """Finder census (slice 483, E8 scan):
    450844 x1 (@450969), 450940 x5,
    4507c4 wrapper x4."""
    return {"sites_450844": [0x450969],
            "sites_450940": [0x4507A4, 0x4507BB, 0x4507CD, 0x450801,
                             0x45083C],
            "sites_4507c4": [0x4150CB, 0x422B71, 0x429B59, 0x43AA49]}


def tail_check_4504b4(base_eax: int, arg2_edx: int,
                      arg3_ebx: int, vt2c_ret: int) -> dict:
    """Tail check @4504b4 (slice 484):
    [esp+0x10]=edx saved; eax==0/edx==0/
    ebx==0 -> 450560 xor eax ret0
    (@4504bb-d3); vt+0x2c call (6 args:
    ebp,0,ebx,+4 leas,0) ret signed <0
    (jl) -> ret0 (@4504d9-f8,fa); memcpy
    blocks (@4504fc-537); vt+0x4c call;
    eax=1 ret (@450552-59). Finder tail
    tests ax of this ret (s483)."""
    if ((base_eax & 0xFFFFFFFF) == 0
            or (arg2_edx & 0xFFFFFFFF) == 0
            or (arg3_ebx & 0xFFFFFFFF) == 0):
        return {"branch": "null_arg_ret0", "ret": 0, "steps": []}
    v = vt2c_ret & 0xFFFFFFFF
    if v & 0x80000000:
        v -= 0x100000000
    if v < 0:
        return {"branch": "vt2c_neg_ret0", "ret": 0,
                "steps": ["vt2c_call"]}
    return {"branch": "copied_ret1", "ret": 1,
            "steps": ["vt2c_call", "copy_block1",
                      "copy_block2_maybe", "vt4c_call"]}


def query0_raw_4507c4(ret_450940: int) -> dict:
    """Query raw @4507c4 (slice 484):
    push ebx/ecx/edx; ecx=ebx=edx=0; call
    450940; ret eax (@4507c4-d5). x4."""
    return {"branch": "mode0_args0",
            "ret": ret_450940 & 0xFFFFFFFF,
            "arg_edx_to_callee": 0, "arg_ebx_to_callee": 0,
            "steps": ["call450940"]}


def query_poll_4507d8(obj_null: bool, gate_word: int,
                      field20: int, ret_450940: int,
                      filter_ax_seq: list,
                      assert_ret: int) -> dict:
    """Query poll @4507d8 (slice 484, zero
    E8 callers): esi=eax; eax==0 -> assert
    44abe0(0x2712,[4726cc]) ret (@4507dc-f3);
    ecx=ebx=edx=0 call 450940; eax!=0 ->
    ret (@4507fb-808,82f); ebx = gate!=0 ?
    [esi+0x20] : 0 (@45080a-1c); loop:
    edx=ebx eax=esi call 450a40; ax WORD
    !=0 repeat (@45081f-2b); ==0 -> xor
    eax ret0 (@45082d)."""
    if obj_null:
        return {"branch": "null_assert2712",
                "ret": assert_ret & 0xFFFFFFFF,
                "steps": ["assert44abe0_2712"]}
    if (ret_450940 & 0xFFFFFFFF) != 0:
        return {"branch": "core_nonzero_ret",
                "ret": ret_450940 & 0xFFFFFFFF,
                "steps": ["call450940"]}
    idx0 = (field20 & 0xFFFFFFFF) if (gate_word & 0xFFFF) != 0 else 0
    steps = ["call450940"]
    for ax in filter_ax_seq:
        steps.append("call450a40")
        if (ax & 0xFFFF) == 0:
            return {"branch": "filter_zero_ret0", "ret": 0,
                    "poll_index": idx0, "steps": steps}
    return {"branch": "poll_looping", "ret": 0,
            "poll_index": idx0, "steps": steps}


def tailcheck_census_4504b4() -> dict:
    """Tail-check census (slice 484, E8
    scan): 4504b4 x2, 4507c4 x4, 4507d8 x0."""
    return {"sites_4504b4": [0x4506BF, 0x450919],
            "sites_4507c4": [0x4150CB, 0x422B71, 0x429B59, 0x43AA49],
            "sites_4507d8": []}


def count_write_41bd70(idx_eax: int, val_edx: int, bx_val: int,
                       gate_45f3f8: int) -> dict:
    """Count writer @41bd70 (slice 485):
    edx==0x10/0x11/0 (full dword) ->
    special: word[45f3f8]!=0 -> ret no
    stores (@41bd7f-87,b1); else count=
    0x10 WORD [eax*2+465772] (@41bd89-90).
    else count=dx WORD (@41bd9a). Both:
    edx=eax; eax=(idx<<3)+idx=idx*9; WORD
    [eax*8+464f06]=bx (stride-72 struct
    @41bda4-a9)."""
    idx = idx_eax & 0xFFFFFFFF
    t = ((idx << 3) + idx) & 0xFFFFFFFF
    other_addr = (0x464F06 + t * 8) & 0xFFFFFFFF
    v = val_edx & 0xFFFFFFFF
    if v in (0x10, 0x11, 0):
        if (gate_45f3f8 & 0xFFFF) != 0:
            return {"branch": "gate_skip_ret", "count_value": None,
                    "other_addr": None, "other_value": None, "steps": []}
        return {"branch": "store_count16", "count_value": 0x10,
                "other_addr": other_addr,
                "other_value": bx_val & 0xFFFF,
                "steps": ["store_count16", "store_struct_bx"]}
    return {"branch": "store_val", "count_value": v & 0xFFFF,
            "other_addr": other_addr,
            "other_value": bx_val & 0xFFFF,
            "steps": ["store_count_val", "store_struct_bx"]}


def count_writer_census_41bd70() -> dict:
    """Count writer census (slice 485, E8
    scan): 41bd70 x2 sites; table base
    0x465772 (s464, 15 refs), struct base
    0x464f06 stride 72."""
    return {"sites": [0x41BD3A, 0x41C423], "count_table": 0x465772,
            "struct_base": 0x464F06, "struct_stride": 72}


def count_sweep_41bdb4(entries: list, first_433f38: int,
                       tail_44e708_ret: int,
                       second_433f38: int) -> dict:
    """Count sweep @41bdb4 (slice 486):
    call 433f38==1 -> exit (@41bdbc-c4);
    pool 44e1a0(esp,4). Loop 15 (ebx byte
    off step2, ecx struct step 0x48):
    count==0x10 -> rng 43fa07 idiv by
    44e708 pool count, pick 44e7e4 word
    store count, 44e5a4 (@41bddf-1a);
    elif struct byte[464f06+ecx]&1 ->
    44e2d8 append(count); ax==0 -> assert
    44abe0(0x2710,[465550]) jmp tail
    (@41be1c-4e); else advance. Tail:
    44e708 !=0 -> phase2 reroll loop on
    struct&1 (@41be8d-cd) then 44e670;
    ==0 -> 44e670, 433f38 !=0 exit, ==0
    4349d4(table 465772) (@41be5b-7f).
    entries=(count_word,struct_byte,ax)."""
    if (first_433f38 & 0xFFFFFFFF) == 1:
        return {"branch": "early_exit", "phase1": [], "phase2": [],
                "steps": ["call433f38"]}
    steps = ["call433f38", "pool44e1a0_4"]
    phase1 = []
    asserted = False
    for (cnt, sbyte, ax) in entries:
        if (cnt & 0xFFFF) == 0x10:
            phase1.append("rerolled10")
            steps = steps + ["rng43fa07_idiv", "pick44e7e4",
                             "store_count_word", "pool44e5a4"]
        elif sbyte & 0x1:
            steps.append("append44e2d8")
            if (ax & 0xFFFF) == 0:
                phase1.append("assert_exit")
                steps.append("assert44abe0_2710")
                asserted = True
                break
            phase1.append("appended")
        else:
            phase1.append("skip")
    steps.append("call44e708_tail")
    if (tail_44e708_ret & 0xFFFFFFFF) != 0:
        phase2 = []
        for (cnt, sbyte, ax) in entries:
            if sbyte & 0x1:
                phase2.append("rerolled_p2")
                steps = steps + ["rng43fa07_idiv", "pick44e7e4",
                                 "store_count_word", "pool44e5a4"]
            else:
                phase2.append("skip_p2")
        steps.append("call44e670")
        return {"branch": "phase2_done", "phase1": phase1,
                "phase2": phase2, "steps": steps}
    steps = steps + ["call44e670", "call433f38"]
    if (second_433f38 & 0xFFFFFFFF) != 0:
        return {"branch": "tail_exit", "phase1": phase1, "phase2": [],
                "steps": steps}
    return {"branch": "tail_table_reset", "phase1": phase1,
            "phase2": [], "steps": steps + ["call4349d4_table"]}


def count_table_copy_41bed4(src_eax: int) -> dict:
    """Table copy @41bed4 (slice 486):
    ecx=0x1e bytes rep movs src->465772
    (@41bed4-f6); ret eax leftover."""
    return {"bytes_copied": 0x1E, "dst": 0x465772,
            "steps": ["copy1e_bytes_465772"]}


def count_sweep_census_41bdb4() -> dict:
    """Sweep census (slice 486, E8 scan):
    41bdb4 x1 (@41fc8c), 41bed4 x1 (@43448b)."""
    return {"sites_41bdb4": [0x41FC8C],
            "sites_41bed4": [0x43448B]}


def state_getter_433f38(dword_461434: int) -> dict:
    """State getter @433f38 (slice 487):
    eax=[0x461434] ret (@433f38-3d).
    Siblings 433f40->[461438], 433f48->
    [46143c] same shape. 34 E8 callers
    (first 0x4016f8, last 0x43a95a)."""
    return {"ret": dword_461434 & 0xFFFFFFFF,
            "addr": 0x461434, "callers": 34}


def state_check_433f50(d434: int, d438: int, d43c: int) -> dict:
    """State check @433f50 (slice 487):
    edx=[461434]==2 -> eax=1 (@433f51-62);
    edx==0 -> 433f40 val==1 -> eax=1
    (@433f63-77); [461434]==1 and 433f48
    val==1 -> eax=1 (@433f78-92); else
    xor eax ret0 (@433f93-96)."""
    a = d434 & 0xFFFFFFFF
    if a == 2:
        return {"ret": 1, "branch": "d434_eq2"}
    if a == 0 and (d438 & 0xFFFFFFFF) == 1:
        return {"ret": 1, "branch": "d434_0_d438_1"}
    if a == 1 and (d43c & 0xFFFFFFFF) == 1:
        return {"ret": 1, "branch": "d434_1_d43c_1"}
    return {"ret": 0, "branch": "none"}


def table_prefix_4349d4(src_eax: int) -> dict:
    """Table prefix @4349d4 (slice 487):
    buffer byte 0x1a, copy 0x1e bytes
    src->buf+2 (rep movs), call 44c900
    (buf, len 0x20) (@4349dc-08). Sweep
    tail calls with src=465772 table."""
    return {"branch": "prefix1a_call44c900",
            "steps": ["byte1a_prefix", "copy1e_from_src",
                      "call44c900_len20"],
            "buf_len": 0x20, "src": src_eax & 0xFFFFFFFF}


def state_census_433f38() -> dict:
    """State census (slice 487, E8 scan):
    433f38 x34 first/last; 4349d4 x2."""
    return {"getter_433f38": {"count": 34, "first": 0x4016F8,
                              "last": 0x43A95A},
            "sites_4349d4": [0x41BE7F, 0x41D42B]}


def weft_load_41bef8(find_hits: list, inner_counts: list,
                     append_ok: list, getter_ret: int,
                     assert_ret: int) -> dict:
    """Weft load @41bef8 (slice 488): outer
    idx [esp+0xc] 0..14: find 44334c type
    'weft' 0x74666577 (@41bf10-27); miss ->
    call 44ad44 getter jmp exit ret
    (@41bf2c-37,c3); wide byte-pair copy
    find+2 -> ebp buf 464ce0+0x20*idx until
    zero byte (@41bf3c-5f); inner count
    word[[esp]]zx loop append 44e2d8 pool
    46556c, ax==0 -> assert 44abe0 0x2710
    ret (@41bf60-94); 443540 next, idx++
    cmp 0xf jl (@41bfa5-bb); done eax=0
    (@41bfc1). append_ok consumed per try."""
    steps = []
    oks = list(append_ok)
    for idx in range(15):
        steps.append("find44334c_weft")
        hit = find_hits[idx] if idx < len(find_hits) else False
        if not hit:
            steps.append("call44ad44")
            return {"branch": "find_miss_getter",
                    "ret": getter_ret & 0xFFFFFFFF,
                    "outer_index": idx, "steps": steps}
        steps.append("wide_copy464ce0")
        cnt = inner_counts[idx] if idx < len(inner_counts) else 0
        for _j in range(cnt):
            steps.append("append44e2d8")
            ok = oks.pop(0) if oks else True
            if not ok:
                steps.append("assert44abe0_2710")
                return {"branch": "append_fail_assert",
                        "ret": assert_ret & 0xFFFFFFFF,
                        "outer_index": idx, "steps": steps}
        steps.append("call443540_next")
    return {"branch": "all15_done_ret0", "ret": 0, "steps": steps}


def weft_tables_clear_41bfd0() -> dict:
    """Tables clear @41bfd0 (slice 488):
    memset 44fa50 zero: [464ec0] 0x678,
    [464ce0] 0x1e0, [465772] 0x2e; pool
    44e670(46556c head) (@41bfd0-0a)."""
    return {"steps": ["memset464ec0_678", "memset464ce0_1e0",
                      "memset465772_2e", "pool44e670_46556c"],
            "sites": [0x41BB46]}


def level_load_preamble_41bbc0(scene_4635ec: int, weft_ret: int,
                               type_hit: bool, getter_ret: int) -> dict:
    """Level load preamble @41bbc0 (slice 489):
    memset 464ec0 size 0x678 (@41bbcc-dd);
    word[45f3f8]=0 (@41bbe2-e9); eax=
    [4635ec] scene call 41bef8 weft-load
    (@41bbe4-f0); ret stored local; counter
    0; find 44334c type 0x70797477 'type'
    (@41bc0a-17); miss -> call 44ad44 jmp
    epilogue (@41bc20-29); hit -> copy 0x1f
    bytes toward 464ec0 (@41bc2e-3f)."""
    steps = ["memset464ec0_678", "gate45f3f8_word0",
             "call41bef8_weftload", "find44334c_type"]
    if not type_hit:
        return {"branch": "type_miss_getter_exit",
                "ret": getter_ret & 0xFFFFFFFF,
                "weft_ret_stored": weft_ret & 0xFFFFFFFF,
                "steps": steps + ["call44ad44"]}
    return {"branch": "type_found_copy1f",
            "weft_ret_stored": weft_ret & 0xFFFFFFFF,
            "steps": steps + ["copy1f_464ec0"]}


def weft_name_ptr_41ccdc(word44: int) -> dict:
    """Weft name ptr @41ccdc (slice 489):
    dx=word[obj+0x44]==0x11 -> eax=
    0x4656aa ret (@41cce0-e6); else eax=
    zx(dx)<<5 + 0x464ce0 buffer ret
    (@41cced-f7). Reader @41c74b uses
    same addr arithmetic inline."""
    w = word44 & 0xFFFF
    if w == 0x11:
        return {"branch": "special_11", "ret": 0x4656AA}
    return {"branch": "buffer_slot",
            "ret": (0x464CE0 + (w << 5)) & 0xFFFFFFFF}


def triplet_writer_census_461434() -> dict:
    """Triplet census (slice 489): [461434]
    29 refs incl 6 stores listed (2 imm1
    @433dc9/@433de0); [461438] x3 refs,
    [46143c] x4 refs; buffer [464ce0] x4
    refs (weft-load base, clear, readers
    @41c74b/@41ccf7)."""
    return {"refs_461434": 29,
            "stores_461434": [0x433BA3, 0x433D37, 0x433D93, 0x433DC9,
                              0x433DE0, 0x433EA8],
            "refs_461438": 3, "refs_46143c": 4,
            "refs_464ce0": 4}


def type_entry_copy_41bc2e(src_words: list, counter: int) -> dict:
    """Type entry copy @41bc2e (slice 490):
    copy 0x1f bytes src->ebp (@41bc2e-46);
    WORD copies src+0x20..+0x42 (17 words,
    0x2e skipped) to dst+0x20,+0x24..
    shifting +2 from +0x24 (@41bc49-d11);
    dst+0x22 = counter word (@41bd17-1f);
    dst+0x44 = 0x11 (@41bd0d-11); then
    41bd70 count-write(idx=counter,
    val=zx word[src+0x2e]) (@41bd23-3a).
    src_words ordered [20,22,24,26,28,2a,
    2c,30,32,34,36,38,3a,3c,3e,40,42]."""
    dst_offs = [0x20, 0x24, 0x26, 0x28, 0x2A, 0x2C, 0x2E, 0x30,
                0x32, 0x34, 0x36, 0x38, 0x3A, 0x3C, 0x3E, 0x40, 0x42]
    fields = {}
    for off, val in zip(dst_offs, src_words):
        fields[off] = val & 0xFFFF
    fields[0x22] = counter & 0xFFFF
    fields[0x44] = 0x11
    return {"dst_fields": fields,
            "steps": ["copy1f", "copy_words_20_42", "store_counter_22",
                      "store_imm11_44", "call41bd70_countwrite"]}


def loader_loop_41bc2e(n_hits: int, miss_at, weft_ret: int,
                       getter_ret: int) -> dict:
    """Loader loop @41bc2e (slice 490):
    per entry find+copy+countwrite+next
    (@41bbff-41bd4d); counter ecx inc cmp
    0x17 jl loop = max 23 entries; done:
    word[45f3f8]=1, ret eax=weft ret
    (@41bd56-66). miss_at = index of first
    find miss or None (getter exit)."""
    steps = []
    iters = 0
    for idx in range(23):
        steps.append("find44334c_type")
        if miss_at is not None and idx == miss_at:
            steps.append("call44ad44")
            return {"branch": "find_miss_getter",
                    "ret": getter_ret & 0xFFFFFFFF,
                    "iterations": iters, "steps": steps}
        steps = steps + ["copy1f_464ec0", "copy_words_20_42",
                         "call41bd70_countwrite", "call443540_next"]
        iters += 1
        if iters >= n_hits:
            break
    steps.append("gate45f3f8_word1")
    return {"branch": "gate_set_ret_weft",
            "ret": weft_ret & 0xFFFFFFFF,
            "iterations": iters, "steps": steps}


def special_buffer_4656aa() -> dict:
    """Special buffer @4656aa (slice 490):
    static DGROUP wide-string data;
    first dword LE 0x34653453 ('S4e4')."""
    return {"addr": 0x4656AA, "first_dword_le": 0x34653453}


def loader_entry_tail_4049f1(ax_43c918: int, loader_ret: int) -> dict:
    """Loader entry tail @4049f1 (slice 491):
    call 43c918; ax WORD!=0 -> call 43ca68
    (@4049f1-fb); call 402da0 x2; eax=
    [4635ec]; call 41bbc0 (@404a00-0f);
    eax!=0 (full dword) -> push 0 call
    40f440 (@404a14-1a); call 402da0; xor
    eax ret0 always (@404a22-27)."""
    steps = ["call43c918"]
    if (ax_43c918 & 0xFFFF) != 0:
        steps.append("call43ca68")
    steps = steps + ["call402da0", "call402da0", "call41bbc0_loader"]
    if (loader_ret & 0xFFFFFFFF) != 0:
        steps.append("call40f440_arg0")
        branch = "loader_nonzero_extra"
    else:
        branch = "loader_zero_skip"
    steps.append("call402da0")
    return {"branch": branch, "ret": 0, "steps": steps}


def gate_word_census_45f3f8() -> dict:
    """Gate word census (slice 491):
    [45f3f8] 5 refs: stores @41ba90-fn
    (dx=0), @41bad5, loader preamble
    dx=0 @41bbe9, loader done bx=1
    @41bd5f; sole reader cmpw @41bd7f
    (count-write gate, slice 485)."""
    return {"refs": 5,
            "stores": [0x41BA9B, 0x41BAD5, 0x41BBE9, 0x41BD5F],
            "readers": [0x41BD7F]}


def table_census_464ec0() -> dict:
    """Table census (slice 491): [464ec0]
    6 refs (loader memset/base x2, clear,
    @41c046 reader base, @41ce86/@41ceb6
    loads); loader sole caller @404a0f."""
    return {"refs": 6,
            "sites": [0x41BBD1, 0x41BBD8, 0x41BFD7, 0x41C046, 0x41CE86,
                      0x41CEB6],
            "loader_callers": [0x404A0F]}


def word_get_43c918(word_461928: int, incoming_eax: int) -> dict:
    """Word getter @43c918 (slice 492):
    mov ax,WORD [461928]; ret (@43c918-1e)
    — mov ax preserves upper eax bits.
    17 callers test ax word (s491 entry)."""
    ret = ((incoming_eax & 0xFFFF0000) | (word_461928 & 0xFFFF)) & 0xFFFFFFFF
    return {"ret": ret, "ret_ax": ret & 0xFFFF}


def load_next_402da0(gate_45e11c: int, find_hit: bool,
                     cbmp_ret: int, ret_443540: int,
                     incoming_eax: int) -> dict:
    """Load next @402da0 (slice 492):
    word[45e11c]!=0 -> exit ret incoming
    eax (@402da8-b0,e46); find 44334c
    'load' 0x64616f6c bx=word[463398]
    (@402db6-dd); miss -> exit ret0;
    hit: [463398]++ stored, 440db8 cbmp
    (id=zx word[findout]) (@402ddb-fa);
    cbmp==0 -> 443540 next exit; else
    attach 441974 x2 (findout+2, [461cbc])
    + 440394 + 4411c4, then 443540 exit
    (@402e01-41)."""
    if (gate_45e11c & 0xFFFF) != 0:
        return {"branch": "gate_exit",
                "ret": incoming_eax & 0xFFFFFFFF, "steps": []}
    steps = ["find44334c_load"]
    if not find_hit:
        return {"branch": "find_miss_exit", "ret": 0, "steps": steps}
    steps = steps + ["inc_store463398", "call440db8"]
    if (cbmp_ret & 0xFFFFFFFF) == 0:
        return {"branch": "cbmp_null_next",
                "ret": ret_443540 & 0xFFFFFFFF,
                "steps": steps + ["call443540_next"]}
    return {"branch": "attached",
            "ret": ret_443540 & 0xFFFFFFFF,
            "steps": steps + ["attach441974_a", "call440394",
                              "attach441974_b", "call4411c4",
                              "call443540_next"]}


def teardown_41bac8(timer_465568: int) -> dict:
    """Teardown @41bac8 (slice 492, sole
    caller @4021ff): word[45f3f8]=1
    (@41bacb-d5 dx=1); eax=[465594] call
    449d6c; [465568]!=0 -> 443d84 cancel
    + clear 0 (@41bae1-f4); register
    44eaac x3 (465580/465554 cb 41c494,
    46559c cb 41df2c); pools 44e670
    46556c + 46553c ecx=0x63; [4600c0]=
    0x63; call 41bfd0 tables clear."""
    steps = ["word45f3f8_set1", "call449d6c_465594"]
    if (timer_465568 & 0xFFFFFFFF) != 0:
        steps = steps + ["cancel443d84_465568", "clear465568"]
        branch = "timer_cancelled"
    else:
        branch = "timer_absent"
    steps = steps + ["register44eaac_465580", "register44eaac_465554",
                     "register44eaac_46559c", "pool44e670_46556c",
                     "pool44e670_46553c_63", "store4600c0_63",
                     "call41bfd0_tablesclear"]
    return {"branch": branch, "steps": steps}


def entry_helpers_census() -> dict:
    """Entry helpers census (slice 492,
    E8 scan): 43c918 x17, 402da0 x10,
    41bac8 x1 (@4021ff)."""
    return {"get43c918": {"count": 17, "first": 0x4016E0,
                          "last": 0x423804},
            "load402da0": {"count": 10, "first": 0x401FBE,
                           "last": 0x404A22},
            "teardown41bac8": [0x4021FF]}


def palette_build_41bb50(ret_449e44: int, ret_449d30: int) -> dict:
    """Palette build @41bb50 (slice 493,
    R1-corrected): al=0 neg, al+=0x70
    (@41bb60-67); 5 entries {0xff, al, 0}
    3-byte stride, al -= 0x16 per entry
    (ebx 0xb..0xf loop @41bb5e-7c) ->
    green 70,5a,44,2e,18; 440614(buf,
    5,0xb,5) (@41bb7e-8f); 449e44(1,0xa,
    ebx=0xb) -> [465594]; !=0 -> 449d30
    (@41bb94-b1). Ret = last call eax."""
    entries = [[0xFF, (0x70 - 0x16 * i) & 0xFF, 0] for i in range(5)]
    steps = ["build5_entries", "call440614", "call449e44"]
    if (ret_449e44 & 0xFFFFFFFF) != 0:
        return {"branch": "device_ok_call449d30",
                "ret": ret_449d30 & 0xFFFFFFFF,
                "entries": entries, "steps": steps + ["call449d30"]}
    return {"branch": "device_null_skip",
            "ret": ret_449e44 & 0xFFFFFFFF,
            "entries": entries, "steps": steps}


def timer_reg_443c6c(delay_eax: int, cb_edx: int, arg_ebx: int,
                     push1: bool, ret_443cb8: int) -> dict:
    """Timer register @443c6c (slice 493):
    push 0 (twin @443c9c pushes 1);
    ecx=ebx, ebx=edx; edx = eax!=0 ? eax
    : 1 (delay default); call 443cb8
    (@443c6c-80). 17 E8 callers."""
    delay = delay_eax & 0xFFFFFFFF
    if delay == 0:
        delay = 1
    return {"ret": ret_443cb8 & 0xFFFFFFFF,
            "delay_to_callee": delay,
            "arg2_push": 1 if push1 else 0,
            "steps": ["call443cb8"]}


def timer_census_443c6c() -> dict:
    """Timer census (slice 493, E8 scan):
    443c6c x17 first/last, 41ba90 x1
    (@40211c, modelled s354), 41bb50 x1."""
    return {"timer443c6c": {"count": 17, "first": 0x4023C1,
                            "last": 0x449D42},
            "init41ba90": [0x40211C],
            "palette41bb50": [0x41BABD]}


def timer_arm_449d30(obj_eax: int, field0: int, field4_delay: int,
                     field8_cb: int, ret_443c6c: int) -> dict:
    """Timer arm @449d30 (slice 494):
    ecx=eax obj; [eax]!=0 -> ret obj eax
    (@449d35-38,49); ==0 -> ebx=obj,
    edx=[obj+8] cb, eax=[obj+4] delay,
    call 443c6c, [obj]=eax (@449d3a-47).
    Delay 0 defaults to 1 inside 443c6c
    (slice 493)."""
    if (field0 & 0xFFFFFFFF) != 0:
        return {"branch": "already_armed_ret_obj",
                "ret": obj_eax & 0xFFFFFFFF, "steps": []}
    delay = field4_delay & 0xFFFFFFFF
    return {"branch": "armed_via_443c6c",
            "ret": ret_443c6c & 0xFFFFFFFF,
            "delay_to_callee": delay if delay != 0 else 1,
            "steps": ["call443c6c_timerreg"]}


def device_handle_census_465594() -> dict:
    """Device handle census (slice 494):
    [465594] 2 refs: store @41bba8
    (palette 449e44 ret), load @41bad0
    (teardown 449d6c arg). Arm 449d30
    x6 sites; cancel-pair 443d84 via
    449d50 twin. Re-verified no-change:
    timer_insert @443cb8 (s367),
    expand614 @440614 (s361),
    cancel_all @443d5c (s367)."""
    return {"refs": 2, "store_site": 0x41BBA8, "load_site": 0x41BAD0,
            "arm_sites": [0x41BBB1, 0x431C1C, 0x431C4D, 0x431C7F,
                          0x43BB28, 0x43BD91]}


def device_open_449e44(arg1_eax: int, arg2_edx: int,
                       arg3_ebx: int, arg4_ecx: int,
                       insert_ax: int, head_first: int) -> dict:
    """Device open @449e44 (slice 495):
    local 0x1e struct zeroed (@449e51-5a);
    [+0x10]=arg1 esi, [+0x1a]=arg4 ecx,
    [+0x18]=byte arg3 bl (via save),
    [+0x14]=0, [+0xc]=(arg1==2) sete,
    [+8]=0x449bc4 fnptr, [+4]=arg2 edi
    (@449e5f-99); pool 471980 insert
    44e310 size 0x1e; ax WORD==0 -> ret0,
    else eax=[[47198c]] head first dword
    (@449e9d-b2)."""
    fields = {0x04: arg2_edx & 0xFFFFFFFF, 0x08: 0x449BC4,
              0x0C: 1 if (arg1_eax & 0xFFFFFFFF) == 2 else 0,
              0x10: arg1_eax & 0xFFFFFFFF, 0x14: 0,
              0x18: arg3_ebx & 0xFF, 0x1A: arg4_ecx & 0xFFFFFFFF}
    steps = ["memset_local1e", "fill_fields", "insert44e310_pool471980"]
    if (insert_ax & 0xFFFF) == 0:
        return {"branch": "insert_fail_ret0", "ret": 0,
                "fields": fields, "steps": steps}
    return {"branch": "inserted_head",
            "ret": head_first & 0xFFFFFFFF,
            "fields": fields, "steps": steps}


def device_release_449d6c(entries: list, target_eax: int,
                          target_field0: int,
                          ret_44e5a4: int) -> dict:
    """Device release @449d6c (slice 495):
    ebx=eax target; walk [471988] cells
    ([cell] node, [cell+4] next @449d70-b0);
    head null -> ret eax=target; match
    node==target: [target]!=0 -> 443d84
    cancel ([node]) (@449d80-87); unlink
    44e5a4(pool 471980, cell) ret
    (@449d8c-98); exhaust -> ret eax=last
    node first dword (@449d99-a2)."""
    if not entries:
        return {"branch": "head_null_ret_target",
                "ret": target_eax & 0xFFFFFFFF, "steps": []}
    steps = []
    for node_first in entries:
        if (node_first & 0xFFFFFFFF) == (target_eax & 0xFFFFFFFF):
            if (target_field0 & 0xFFFFFFFF) != 0:
                steps.append("cancel443d84")
            steps.append("unlink44e5a4_pool471980")
            return {"branch": "released",
                    "ret": ret_44e5a4 & 0xFFFFFFFF, "steps": steps}
    return {"branch": "not_found_ret_last",
            "ret": entries[-1] & 0xFFFFFFFF, "steps": steps}


def palette_cb_449bc4(field_c: int, field_18_byte: int,
                      field_1a_count: int) -> dict:
    """Palette callback @449bc4 (slice 496):
    edx=ecx=eax descriptor; call 440590
    palette (@449bcd-d1); [ecx+0xc]!=0 ->
    alt expand loop (@449c3e-72); else
    expand from byte[+0x18] stride-3 copy
    loop count [ecx+0x1a] (@449bdf-c25);
    converge 440614 expand (eax=pal+
    3*start, edx=start, ebx=count)
    (@449c90-a4). Zero E8 callers (fnptr
    from device_open +8 field, s495)."""
    steps = ["call440590_palette"]
    if (field_c & 0xFFFFFFFF) != 0:
        return {"branch": "fieldc_alt_expand",
                "steps": steps + ["expand_loop_alt", "call440614_expand"]}
    return {"branch": "expand_from17",
            "steps": steps + ["expand_copy_loop", "call440614_expand"]}


def device_insert_twin_449eb8(insert_ax: int, head_first: int) -> dict:
    """Insert twin @449eb8 (slice 496, zero
    E8 callers): ebx=edx, edx=eax (arg swap
    vs 449e44), eax=471980 call 44e310;
    ax WORD==0 -> ret0 else [[47198c]]
    (@449eb8-d8)."""
    steps = ["call44e310_pool471980_swapargs"]
    if (insert_ax & 0xFFFF) == 0:
        return {"branch": "insert_fail_ret0", "ret": 0, "steps": steps}
    return {"branch": "inserted_head",
            "ret": head_first & 0xFFFFFFFF, "steps": steps}


def device_ctor_449da4(arg1_eax: int, arg2_edx: int, arg3_ebx: int,
                       insert_ax: int, head_first: int) -> dict:
    """Device ctor @449da4 (slice 496):
    memset 0x24 local (@449db4-c5);
    ebp=arg1; arg1==2 -> [+0x1c]=arg2,
    [+0xc]=1 else both 0 (@449de8-e02);
    [+4]=arg3, [+8]=0x449a88 fnptr;
    pool 471980 44e310 size 0x24; ax==0
    ret0 else [[47198c]]; ret 8
    (@449e06-3e). x4 callers."""
    is2 = (arg1_eax & 0xFFFFFFFF) == 2
    fields = {0x1C: (arg2_edx & 0xFFFFFFFF) if is2 else 0,
              0x0C: 1 if is2 else 0,
              0x04: arg3_ebx & 0xFFFFFFFF, 0x08: 0x449A88}
    steps = ["memset_local24", "fill_fields", "insert44e310_pool471980"]
    if (insert_ax & 0xFFFF) == 0:
        return {"branch": "insert_fail_ret0", "ret": 0,
                "fields": fields, "steps": steps}
    return {"branch": "inserted_head",
            "ret": head_first & 0xFFFFFFFF,
            "fields": fields, "steps": steps}


def palette_cb_tail_449ca9(field_c: int, field_10: int,
                           field_14: int, field_1a: int) -> dict:
    """Callback tail @449ca9 (slice 497):
    after 440614 expand (s496), esi=[+0xc];
    ++[+0x14] vs [+0x1a] jne done
    (@449ca9-f8); complete: fc==0 ->
    f10==0 set c=1 / f10==1 keep c
    (@449cd0-d7) / else f10=0,c=1
    (@449cdc-ea); fc!=0 -> f10==0 c=0
    (@449d08) / f10==2 keep c
    (@449d04-1f) / else f10=0,c=0
    (@449d11-18); all complete [+0x14]=0."""
    fc = field_c & 0xFFFFFFFF
    f10 = field_10 & 0xFFFFFFFF
    f14 = (field_14 + 1) & 0xFFFFFFFF
    if f14 != (field_1a & 0xFFFFFFFF):
        return {"branch": "increment_only", "field_c": fc,
                "field_10": f10, "field_14": f14}
    if fc == 0:
        if f10 == 0:
            return {"branch": "complete_mode0_setc1", "field_c": 1,
                    "field_10": 0, "field_14": 0}
        if f10 == 1:
            return {"branch": "complete_mode1_keep", "field_c": 0,
                    "field_10": 1, "field_14": 0}
        return {"branch": "complete_modeOther_reset10", "field_c": 1,
                "field_10": 0, "field_14": 0}
    if f10 == 0:
        return {"branch": "complete_mode0_clearc", "field_c": 0,
                "field_10": 0, "field_14": 0}
    if f10 == 2:
        return {"branch": "complete_mode2_keep", "field_c": fc,
                "field_10": 2, "field_14": 0}
    return {"branch": "complete_modeOther_reset10", "field_c": 0,
            "field_10": 0, "field_14": 0}


def palette_ramp_449a88(b15: int, b18: int, b16: int, b19: int,
                        b17: int, b1a: int, field_c: int,
                        field_10: int, field_1c: int,
                        field_20: int) -> dict:
    """Ramp fnptr @449a88 (slice 497):
    call 440590; per channel
    start + trunc((target-start)*[+0x1c]
    / [+0x20]) idiv quotient (@449a91-b13:
    ch0 b15->b18, ch1 b16->b19, ch2
    b17->b1a) stored pal+3*[+0x14]+0/1/2;
    call 440614 count1 (@449b16-18);
    fc==0: ++[+0x1c] vs [+0x20] (@449b23-5f);
    fc!=0: --[+0x1c] vs 0 (@449b6f-bb1).
    Den [+0x20]!=0 precondition (idiv)."""
    cur = _s32(field_1c & 0xFFFFFFFF)
    den = _s32(field_20 & 0xFFFFFFFF)

    def ch(start: int, target: int) -> int:
        s = start & 0xFF
        t = target & 0xFF
        prod = _s32(((t - s) * cur) & 0xFFFFFFFF)
        return (s + _trunc_div(prod, den)) & 0xFF

    rgb = (ch(b15, b18), ch(b16, b19), ch(b17, b1a))
    steps = ["call440590_palette", "interp3", "call440614_expand1"]
    fc = field_c & 0xFFFFFFFF
    f10 = field_10 & 0xFFFFFFFF
    f20 = field_20 & 0xFFFFFFFF
    if fc == 0:
        f1c = (field_1c + 1) & 0xFFFFFFFF
        if f1c != f20:
            return {"branch": "counter_incremented", "rgb": rgb,
                    "field_c": 0, "field_10": f10, "field_1c": f1c,
                    "steps": steps}
        if f10 == 0:
            b, c, t10, t1c = "complete_mode0_setc1", 1, 0, f1c
        elif f10 == 1:
            b, c, t10, t1c = "complete_mode1_reset", 0, 1, 0
        else:
            b, c, t10, t1c = "complete_modeOther_reset10", 1, 0, f1c
    else:
        f1c = (field_1c - 1) & 0xFFFFFFFF
        if f1c != 0:
            return {"branch": "counter_decremented", "rgb": rgb,
                    "field_c": fc, "field_10": f10, "field_1c": f1c,
                    "steps": steps}
        if f10 == 0:
            b, c, t10, t1c = "complete_mode0_clearc", 0, 0, 0
        elif f10 == 2:
            b, c, t10, t1c = "complete_mode2_reload", 1, 2, f20
        else:
            b, c, t10, t1c = "complete_modeOther_reset", 0, 0, 0
    return {"branch": b, "rgb": rgb, "field_c": c,
            "field_10": t10, "field_1c": t1c, "steps": steps}


def device_ctor_fields_449da4(arg1_eax: int, arg2_edx: int,
                               arg3_ebx: int, arg4_ecx: int,
                               stack1: int, stack2: int) -> dict:
    """Ctor fields @449da4 (slice 498):
    [+0x10]=arg1 ebp, [+0x20]=arg2 and
    [+0x1c]=arg2 only if arg1==2 else 0,
    [+0xc]=arg1==2 (@449dca-e02); [+0x14]=
    byte arg4 cl (@449dce); word+byte
    copies stack args (ret8 params at
    [esp+0x3c]/[esp+0x40]) -> [+0x15..17]
    stack1, [+0x18..1a] stack2
    (@449dda-e7); [+4]=arg3, [+8]=0x449a88
    (@449e0b-1f)."""
    is2 = (arg1_eax & 0xFFFFFFFF) == 2
    s1 = stack1 & 0xFFFFFFFF
    s2 = stack2 & 0xFFFFFFFF
    return {"fields": {0x04: arg3_ebx & 0xFFFFFFFF, 0x08: 0x449A88,
                       0x0C: 1 if is2 else 0,
                       0x10: arg1_eax & 0xFFFFFFFF,
                       0x14: arg4_ecx & 0xFF,
                       0x15: s1 & 0xFFFF, 0x17: (s1 >> 16) & 0xFF,
                       0x18: s2 & 0xFFFF, 0x1A: (s2 >> 16) & 0xFF,
                       0x1C: (arg2_edx & 0xFFFFFFFF) if is2 else 0,
                       0x20: arg2_edx & 0xFFFFFFFF}}


def snd_ctor_45056c(gate_word: int, arg3_ebx: int, alloc_null: bool,
                    find_null: bool, alloc_ptr: int) -> dict:
    """Snd ctor @45056c front (slice 498):
    word[462414]==0 -> report 45da00/1
    ret0 (@450589-a9); else clamp arg3
    ebx signed to [1,8] (@4505b0-c4);
    alloc 0x34 via 44dc6c edx=1
    (@4505c4-ce); null -> report 0x2710
    ret0 (@4505d9-f8); find 44334c tag
    0x38646e73 snd8 (@4505f9-610), result
    [+0x2c]; null -> free 44dc8c + report
    0x271a ret0 (@45061c-45)."""
    if (gate_word & 0xFFFF) == 0:
        return {"branch": "gate_closed_report_ret0", "ret": 0,
                "steps": ["report45da00_code1"]}
    a3 = _s32(arg3_ebx & 0xFFFFFFFF)
    clamped = 1 if a3 < 1 else (8 if a3 > 8 else a3)
    steps = ["clamp1_8", "alloc44dc6c_sz34"]
    if alloc_null:
        return {"branch": "alloc_null_report2710", "ret": 0,
                "clamped_arg3": clamped, "steps": steps + ["report2710"]}
    steps = steps + ["find44334c_snd8"]
    if find_null:
        return {"branch": "find_null_report271a", "ret": 0,
                "clamped_arg3": clamped,
                "steps": steps + ["free44dc8c", "report271a"]}
    return {"branch": "find_ok_ret_obj",
            "ret": alloc_ptr & 0xFFFFFFFF, "clamped_arg3": clamped,
            "steps": steps + ["store_obj2c"]}


def snd_ctor_tail_45056c(obj_ptr: int, clamped_arg3: int,
                         vfunc_c_ret: int, ret4504b4_ax: int,
                         vfunc14_rets: list) -> dict:
    """Snd ctor tail @45056c (slice 499):
    stack desc: dwords [0]=0x14,[4]=0xe2,
    [0x18]=[0x1c]=0x5622; words [+14]=
    [+16]=[+20]=1,[+22]=8,[+24]=0
    (@450646-686); call [[4726d0]+0xc]
    (@4506ae); ret!=0 -> 4506df loop;
    ret==0 -> 4504b4(edx=[obj+24],
    ebx=[obj+28]) (@4506bf); ax!=0 ->
    [obj]=saved (@4506d9-dd); ax==0 ->
    call [[saved]+8] (@4506c9-d4). Loop
    esi=1..clamped-1: call [[4726d0]+0x14]
    per obj slot+4 step4 (@4506df-70d);
    ret!=0 -> [slot]=0 stop (@4506ff).
    End [obj+0x20]=0, ret obj,
    [obj+0x30]=0x98070510 (@45070f-18)."""
    steps = ["build_desc_e2", "call_vfunc_c"]
    if (vfunc_c_ret & 0xFFFFFFFF) != 0:
        branch = "vfunc_c_ok"
    elif (ret4504b4_ax & 0xFFFF) != 0:
        branch = "gate_store_obj0"
        steps += ["call4504b4", "store_obj0"]
    else:
        branch = "gate_vfunc8_call"
        steps += ["call4504b4", "call_vfunc8"]
    filled = 0
    stopped = False
    for i in range(1, clamped_arg3):
        r = vfunc14_rets[i - 1] if i - 1 < len(vfunc14_rets) else 0
        steps.append("call_vfunc14_slot")
        if (r & 0xFFFFFFFF) == 0:
            filled += 1
        else:
            stopped = True
            steps.append("zero_slot_stop")
            break
    return {"branch": branch, "loop_filled": filled,
            "loop_stopped_early": stopped,
            "obj_20": 0, "obj_30": 0x98070510,
            "ret": obj_ptr & 0xFFFFFFFF, "steps": steps}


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


def list_to_array_full_44e718(count: int, alloc_ptr: int,
                              flags_byte: int,
                              insert_results: list) -> dict:
    """List-to-array full @44e718 (slice 504):
    composes s230 gate/alloc/rebuild:
    signed count<=1 -> noop ret1
    (@44e726-729 to 44e7d9); alloc
    count<<2 via 44dc20 (@44e72f-732)
    null -> ret0 (@44e73b-741); collect
    bufs walk +4 (@44e746-759), recycle
    all 44e570 (@44e762-775), head zero
    + 4557c9 adopt (@44e777-794), flags
    |=2 (@44e79b-a1), rebuild inserts
    44e3b0 size0 per element
    (@44e7a5-c8); any fail -> restore
    flags + free array ret0 (@44e7b2-c2);
    all ok -> restore flags + free
    ret1 (@44e7d0-d9)."""
    gate = list_to_array_gate_44e718(count)
    if gate["action"] == "noop":
        return {"branch": "noop_ret1", "ret": 1, "steps": []}
    alloc = list_to_array_alloc_44e718(count, alloc_ptr)
    steps = ["alloc44dc20"]
    if not alloc["success"]:
        return {"branch": "alloc_fail_ret0", "ret": 0,
                "alloc_size": alloc["alloc_size"], "steps": steps}
    steps += ["collect_bufs", "recycle_all44e570", "adopt4557c9",
              "set_flags_or2", "rebuild_inserts", "free_array44dc8c"]
    rb = list_to_array_rebuild_44e718(flags_byte, count & 0xFFFFFFFF,
                                     insert_results)
    return {"branch": "converted_ret1" if rb["ret"] == 1
            else "rebuild_fail_ret0",
            "ret": rb["ret"], "alloc_size": alloc["alloc_size"],
            "inserted": rb["inserted"],
            "flags_during": rb["flags_during"],
            "flags_final": rb["flags_final"],
            "array_freed": rb["array_freed"], "steps": steps}


def loader_mid_404912(lookup_ret: int, alloc_ptr: int,
                      chain_rets: list, getter_ret: int,
                      report_ret: int) -> dict:
    """Loader mid @404912 (slice 505):
    lea edx,[esp+8] call 443174; eax=ebx
    call 44f258 esi (@404912-922); esi==0
    -> 4411c4 + err exit 4432dc([46434c])
    + 44ad44 ret (@404928-947); alloc ebp
    via 44dc20 -> [464354] (@404948-94f)
    null -> 4432dc + report 2710 ret
    (@404958-97f); copy ebp bytes esi->
    alloc + 4411c4 + 402da0 (@404980-9a0);
    chain on [46434c]: 40f908, 411988,
    412d60, 43f868 each test jne err
    (@4049a0-d8), last je tail 4049f1;
    err: 4432dc + 44ad44 ret."""
    steps = ["call443174", "call44f258"]
    if (lookup_ret & 0xFFFFFFFF) == 0:
        return {"branch": "lookup_miss_exit", "ret": getter_ret,
                "failed_check": None,
                "steps": steps + ["call4411c4", "call4432dc",
                                  "call44ad44"]}
    steps = steps + ["alloc44dc20_464354"]
    if (alloc_ptr & 0xFFFFFFFF) == 0:
        return {"branch": "alloc464354_fail_exit", "ret": report_ret,
                "failed_check": None,
                "steps": steps + ["call4432dc", "report2710"]}
    steps += ["copy_to_alloc", "call4411c4", "call402da0"]
    checks = ["call40f908", "call411988", "call412d60", "call43f868"]
    for i, name in enumerate(checks):
        steps.append(name)
        r = chain_rets[i] if i < len(chain_rets) else 0
        if (r & 0xFFFFFFFF) != 0:
            return {"branch": "chain_fail_exit", "ret": getter_ret,
                    "failed_check": i,
                    "steps": steps + ["call4432dc", "call44ad44"]}
    return {"branch": "chain_pass_to_tail", "ret": None,
            "failed_check": None, "steps": steps + ["to_tail_4049f1"]}


def loader_open_block_404752(open_ret: int, find_ret: int,
                             getter_ret: int, global_name: str,
                             release_code: int) -> dict:
    """Loader open block @404752 (slice 506):
    repeated per resource ([464340] @404756,
    [464348] @4047d2): eax=esp edx=0 call
    440bb0, store global (@40475b/7d7);
    ==0 -> 44ad44 exit ret getter
    (@404760-772); lea prep 44add0,
    441208 unpack, 4411c4 release code,
    402da0 (@404773-a0); find 440db8
    [46434c] (@4047a7/825); ==0 ->
    4432dc+44ad44 exit (@4047b2-c0);
    ok -> 443174 snapshot (@4047c5/849)."""
    store_key = "store_" + global_name
    steps = ["call440bb0"]
    if (open_ret & 0xFFFFFFFF) == 0:
        return {"branch": "open_miss_exit", "ret": getter_ret,
                store_key: 0, "steps": steps + ["call44ad44"]}
    steps += ["call44add0", "call441208",
              "call4411c4_" + format(release_code & 0xFFFFFFFF, "x"),
              "call402da0", "call440db8"]
    if (find_ret & 0xFFFFFFFF) == 0:
        return {"branch": "find_miss_exit", "ret": getter_ret,
                store_key: open_ret & 0xFFFFFFFF,
                "steps": steps + ["call4432dc", "call44ad44"]}
    return {"branch": "open_find_ok", "ret": None,
            store_key: open_ret & 0xFFFFFFFF,
            "steps": steps + ["call443174"]}


def loader_alloc_copy_40487f(word4: int, word6: int, alloc_ptr: int,
                             find_ret: int, getter_ret: int,
                             report_ret: int) -> dict:
    """Loader alloc-copy @40487f (slice 506):
    eax=[464344]; edx=word[eax+4] zx,
    ebp=movzx word[eax+6] imul edx
    (@40487f-891); alloc size 44dc20 ->
    [45e240] stored pre-test (@404893-898);
    null -> 4432dc+report 2710 exit ret
    (@40489f-8c8); copy size bytes to
    alloc (@4048c9-dc), 4411c4 edx=270d
    (@4048dd-e4), 440db8 [46434c] -> ebx
    (@4048ee-f3); ==0 -> 4432dc+44ad44
    exit (@4048f9-911); ok -> mid 404912."""
    size = ((word6 & 0xFFFF) * (word4 & 0xFFFF)) & 0xFFFFFFFF
    steps = ["compute_size_w4w6", "alloc44dc20_45e240"]
    store = alloc_ptr & 0xFFFFFFFF
    if store == 0:
        return {"branch": "alloc45e240_fail_exit", "ret": report_ret,
                "alloc_size": size, "store_45E240": 0,
                "steps": steps + ["call4432dc", "report2710"]}
    steps += ["copy_to_alloc", "call4411c4_270d", "call440db8"]
    if (find_ret & 0xFFFFFFFF) == 0:
        return {"branch": "find_miss_exit", "ret": getter_ret,
                "alloc_size": size, "store_45E240": store,
                "steps": steps + ["call4432dc", "call44ad44"]}
    return {"branch": "alloc_copy_ok_to_mid", "ret": None,
            "alloc_size": size, "store_45E240": store,
            "steps": steps + ["to_mid_404912"]}


def loader_entry_4045f4(open_ret: int, mapd_hit: bool,
                        rskm_hit: bool, getter_ret: int) -> dict:
    """Loader entry @4045f4 (slice 507):
    pushes + sub esp,0x24, esi=eax arg
    (@4045f4-fd); prep 44add0 x2
    [46431c]/[464334] (@4045ff-616);
    eax=esi edx=45c248 call 443208 ->
    [46434c] pre-test (@40461b-627);
    ==0 -> 44ad44 jmp epilogue ret
    (@40462e-635); find 44334c tag
    0x6470616d mapd -> [464344]
    (@40463a-64a); miss -> 4432dc +
    44ad44 exit (@404653-66b); 402da0 +
    find tag 0x6b736d72 rskm ->
    [464350] (@40466c-686); miss ->
    4432dc+44ad44 (@40468f-a7);
    ok -> validate @4046a8."""
    steps = ["prep44add0_46431c", "prep44add0_464334", "open443208"]
    if (open_ret & 0xFFFFFFFF) == 0:
        return {"branch": "open46434c_miss_exit", "ret": getter_ret,
                "store_46434C": 0, "steps": steps + ["call44ad44"]}
    steps = steps + ["find44334c_mapd"]
    if not mapd_hit:
        return {"branch": "mapd_miss_exit", "ret": getter_ret,
                "store_46434C": open_ret & 0xFFFFFFFF,
                "steps": steps + ["call4432dc", "call44ad44"]}
    steps = steps + ["call402da0", "find44334c_rskm"]
    if not rskm_hit:
        return {"branch": "rskm_miss_exit", "ret": getter_ret,
                "store_46434C": open_ret & 0xFFFFFFFF,
                "steps": steps + ["call4432dc", "call44ad44"]}
    return {"branch": "entry_ok_to_validate", "ret": None,
            "store_46434C": open_ret & 0xFFFFFFFF,
            "steps": steps + ["to_validate_4046a8"]}


def loader_validate_4046a8(word2_maphdr: int, expected_esp18: int,
                           word0_maphdr: int, find_ret: int,
                           snap_dword4: int, getter_ret: int,
                           report_ret: int) -> dict:
    """Loader validate @4046a8 (slice 507):
    402da0; eax=[464344]; dx=word[eax+2]
    zx cmp ebx=[esp+0x18] (@4046a8-be);
    != -> 4432dc+report code1 exit
    (@4046c0-e4); word[eax]==0 -> report
    code9 exit (@4046e5-70f); find
    440db8([46434c],edx=0) esi (@404710-
    720) ==0 -> 44ad44 exit (no 4432dc);
    ok: snapshot 443174 lea edx,esp
    (@404731-733), store word[464344]=
    low16 dword[esp+4], word[+2]=
    low16 dword[esp+6] (@404738-74e)."""
    steps = ["call402da0", "cmp_word2_expected"]
    if (word2_maphdr & 0xFFFF) != (expected_esp18 & 0xFFFFFFFF):
        return {"branch": "word2_mismatch_report1_exit",
                "ret": report_ret,
                "steps": steps + ["call4432dc", "report1"]}
    steps = steps + ["cmp_word0_zero"]
    if (word0_maphdr & 0xFFFF) == 0:
        return {"branch": "word0_zero_report9_exit", "ret": report_ret,
                "steps": steps + ["call4432dc", "report9"]}
    steps = steps + ["find440db8_46434c"]
    if (find_ret & 0xFFFFFFFF) == 0:
        return {"branch": "find440db8_miss_exit", "ret": getter_ret,
                "steps": steps + ["call44ad44"]}
    snap = snap_dword4 & 0xFFFFFFFF
    return {"branch": "validated_to_openblocks", "ret": None,
            "maphdr_word0": snap & 0xFFFF,
            "maphdr_word2": (snap >> 16) & 0xFFFF,
            "steps": steps + ["snapshot443174", "store_maphdr_words"]}


def triplet_set_433cd0(index_ret: int, gate430_word: int,
                       cc04_ret: int, d098_ret: int,
                       d39c_ret: int) -> dict:
    """Triplet writer @433cd0 (slice 508):
    ecx=eax,esi=edx,edx=ebx; eax=esi call
    433c88; ==-1 -> xor ret0 (@433cd0-e8);
    edx=result eax=esi call 44e37c pick
    (@433ce9-ed); word[461430]==0 ->
    eax=[buf+0x10] call 44cc04 (@433cf2-
    ff) !=0 -> ret0 (@433d04-0c); gate
    set (re)stored bx=1 (@433d0d-12);
    call 44d098 !=0 -> ret0 (@433d19-26);
    eax=ecx call 44d39c !=0 -> ret0
    (@433d27-36); ==0 -> [461434]=eax(0)
    (@433d37), edx=ecx 44c924 + 432be4,
    eax=ebx=1 ret1 (@433d3c-4c)."""
    steps = ["call433c88"]
    if (index_ret & 0xFFFFFFFF) == 0xFFFFFFFF:
        return {"branch": "index_miss_ret0", "ret": 0, "steps": steps}
    steps = steps + ["pick44e37c"]
    if (gate430_word & 0xFFFF) == 0:
        steps = steps + ["call44cc04"]
        if (cc04_ret & 0xFFFFFFFF) != 0:
            return {"branch": "lock44cc04_fail_ret0", "ret": 0,
                    "steps": steps}
    steps = steps + ["set_gate430_word1", "call44d098"]
    if (d098_ret & 0xFFFFFFFF) != 0:
        return {"branch": "gate44d098_fail_ret0", "ret": 0,
                "steps": steps}
    steps = steps + ["call44d39c"]
    if (d39c_ret & 0xFFFFFFFF) != 0:
        return {"branch": "set44d39c_fail_ret0", "ret": 0,
                "steps": steps}
    return {"branch": "triplet0_cleared_ret1", "ret": 1,
            "store_461434": 0, "store_461430": 1,
            "steps": steps + ["store_triplet0_zero", "call44c924",
                              "call432be4"]}


def triplet_writer_sites_461434() -> dict:
    """Triplet writer sites (slice 508):
    this fn store @433d37 [461434]=eax;
    gate global word[461430] set @433d12;
    triplet imm writers @433dc9/de0
    (movl $1,[461434] pair); getter
    433f38 triplet loads @433f38-48
    (s487 modelled). Full [461434] ref
    census in s489 triplet census."""
    return {"writer_fn": 0x433CD0, "store_site": 0x433D37,
            "gate_global": 0x461430, "gate_set_site": 0x433D12,
            "imm1_sites": [0x433DC9, 0x433DE0]}


def triplet_imm1_433db8(d4d4_ret: int) -> dict:
    """Imm1 writer A @433db8 (slice 509):
    eax&=0xff; call 44d4d4 (@433db8-d2);
    !=0 -> xor ret0 (@433dc6-c8); ==0 ->
    [461434]=1 (@433dc9), call 437940
    (@433dd3), eax=1 ret (@433dd8-dd)."""
    steps = ["mask_ax_ff", "call44d4d4"]
    if (d4d4_ret & 0xFFFFFFFF) != 0:
        return {"branch": "d4d4_fail_ret0", "ret": 0, "steps": steps}
    return {"branch": "imm1_set_ret1", "ret": 1, "store_461434": 1,
            "steps": steps + ["store_461434_imm1", "call437940",
                              "ret1_const"]}


def triplet_imm1_stub_433de0(tail_ret: int) -> dict:
    """Imm1 writer B @433de0 (slice 509):
    [461434]=1 (@433de0); jmp 437940
    tail (@433dea) ret passthrough."""
    return {"branch": "imm1_tail_call", "ret": tail_ret & 0xFFFFFFFF,
            "store_461434": 1,
            "steps": ["store_461434_imm1", "jmp437940"]}


def triplet_aux_sites_433d50() -> dict:
    """Aux triplet fns census (slice 509):
    packet fn @433d50: 6B local zeroed
    44fa50, byte0=0x12 (@433d66-72),
    byte1=cl arg, 44c900(ebx=1,edx=6)
    ret passthrough (@433d7b-86);
    clear fn @433d88: [461434]=0
    (@433d93), edx=0xc9 call 44c950,
    44c924 + 432be4 (@433d99-aa)."""
    return {"packet_fn": 0x433D50, "packet_byte0": 0x12,
            "packet_len": 6, "clear_fn": 0x433D88, "clear_code": 0xC9,
            "imm1_fn_a": 0x433DB8, "imm1_fn_b": 0x433DE0}


def gate_cc04_44cc04(vfunc_ret: int, report_ret: int) -> dict:
    """Gate check @44cc04 (slice 510):
    edx=[4720a8] device, push 0/arg,
    call [[edx]+0x98] (@44cc09-19);
    eax SIGNED >=0 -> xor ret0
    (@44cc1b jge 44cc5f); ==0x88770005
    -> report 45d420 code1 ret report
    (@44cc1d-3d); ==0x887700fa ->
    report 45d458 code1 ret (@44cc3e-5e);
    other negative -> xor ret0
    (@44cc43 jne 44cc5f)."""
    steps = ["call_vfunc98_4720a8"]
    v = vfunc_ret & 0xFFFFFFFF
    if _s32(v) >= 0:
        return {"branch": "ok_ret0", "ret": 0, "steps": steps}
    if v == 0x88770005:
        return {"branch": "report_45d420", "ret": report_ret,
                "steps": steps + ["report45d420_code1"]}
    if v == 0x887700FA:
        return {"branch": "report_45d458", "ret": report_ret,
                "steps": steps + ["report45d458_code1"]}
    return {"branch": "other_neg_ret0", "ret": 0, "steps": steps}


def gate_d098_front_44d098(dev_ptr: int, report_ret: int) -> dict:
    """Device init front @44d098 (slice 510):
    [4720a8]==0 -> report 45d688 code1
    jmp epilogue 44d250 ret report
    (@44d0a0-b6,be); !=0 -> init begins
    memset 4720d8 size 0x50 ecx=0x2040
    (@44d0c3-de) proceeds."""
    steps = ["cmp4720a8_zero"]
    if (dev_ptr & 0xFFFFFFFF) == 0:
        return {"branch": "no_device_report45d688",
                "ret": report_ret,
                "steps": steps + ["report45d688_code1"]}
    return {"branch": "device_init_proceeds", "ret": None,
            "steps": steps + ["init4720d8_memset50"]}


def gate_d39c_thunk_44d39c(ret44d278: int) -> dict:
    """Set thunk @44d39c (slice 510):
    push edx; edx=1; call 44d278;
    pop edx; ret passthrough
    (@44d39c-a8). Caller eax preserved
    as 44d278 arg1."""
    return {"ret": ret44d278 & 0xFFFFFFFF,
            "steps": ["set_edx1", "call44d278"]}


def device_set_44d278(arg1_eax: int, arg2_edx: int,
                      vfunc_ret: int, out_4720b0: int,
                      report_ret: int) -> dict:
    """Device set @44d278 (slice 511):
    ecx=eax, esi=edx; edi = (dx WORD
    !=0) ? 0x100 : 0 (@44d286-290);
    ecx!=0 -> local 0x10 zero +
    454472 convert (@44d294-b7);
    vfunc+0x18 on [4720a8] args
    (edi,0,0,[4720bc],outs,dev)
    (@44d2bb-d9); edx=result;
    4543e4([esp+8]) (@44d2de-e2);
    signed >=0 -> [4720b0]=out,
    [4720b4]=ax(arg2 low word) ret0
    (@44d37e-391); neg codes:
    88770028 report45d738 / 8877003c
    report45d758 / 887700aa report
    45d77c / other report45d79c, all
    ret report passthrough."""
    steps = ["test_dx_word"]
    edi_flag = 0x100 if (arg2_edx & 0xFFFF) != 0 else 0
    if (arg1_eax & 0xFFFFFFFF) != 0:
        steps.append("convert454472")
    steps += ["call_vfunc18_4720a8", "call4543e4"]
    v = vfunc_ret & 0xFFFFFFFF
    if _s32(v) >= 0:
        return {"branch": "ok_ret0", "ret": 0, "edi_flag": edi_flag,
                "store_4720B0": out_4720b0 & 0xFFFFFFFF,
                "store_4720B4": arg2_edx & 0xFFFF, "steps": steps}
    reports = {0x88770028: "report45d738", 0x8877003C: "report45d758",
               0x887700AA: "report45d77c"}
    step = reports.get(v, "report45d79c")
    return {"branch": "report_" + step[6:], "ret": report_ret,
            "edi_flag": edi_flag, "steps": steps + [step]}


def device_ready_44d25c(dev_4720a8: int, dev_4720b0: int) -> dict:
    """Device ready @44d25c (slice 511):
    [4720a8]==0 -> ret0; [4720b0]==0 ->
    ret0 (@44d25c-274); both nonzero
    -> eax=1 ret (@44d265-273)."""
    steps = ["cmp4720a8_zero", "cmp4720b0_zero"]
    if (dev_4720a8 & 0xFFFFFFFF) == 0 or (dev_4720b0 & 0xFFFFFFFF) == 0:
        return {"ret": 0, "steps": steps}
    return {"ret": 1, "steps": steps}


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


def device_init_ladder_44d098(vfunc_ret: int,
                              report_ret: int) -> dict:
    """Init HRESULT ladder @44d098 (slice 517):
    call [dev+0x60] args (0x82,4720d8,dev)
    (@44d13a-4c); edx=result; signed>=0
    -> ok @44d237: [4720b4]=1 ret0
    (@44d243-58); unsigned ladder:
    ==15e retry to 44d13a (@44d237-3d);
    ==05 report45d69c (@44d1bb-d9);
    ==f0 report45d6c4 (@44d1da-f8);
    80070057/78/aa/118/140 report45d6f4
    (@44d1f9-217); other report45d724
    (@44d218-36). @44d159-189 jb/jbe."""
    steps = ["call_vfunc60_4720d8_82"]
    v = vfunc_ret & 0xFFFFFFFF
    if _s32(v) >= 0:
        return {"branch": "ok_ret0", "ret": 0, "store_4720B4": 1,
                "steps": steps}
    if v == 0x8877015E:
        return {"branch": "retry_15e", "ret": None,
                "steps": steps + ["retry_to_44d13a"]}
    reports = {0x80070057: "report45d6f4_code1",
               0x88770005: "report45d69c_code1",
               0x88770078: "report45d6f4_code1",
               0x887700AA: "report45d6f4_code1",
               0x887700F0: "report45d6c4_code1",
               0x88770118: "report45d6f4_code1",
               0x88770140: "report45d6f4_code1"}
    step = reports.get(v, "report45d724_code1")
    return {"branch": "report_" + step[6:-6], "ret": report_ret,
            "steps": steps + [step]}


def device_init_prep_44d098() -> dict:
    """Init prep census @44d0c3 (slice 517):
    memset 4720d8 size 0x50 via 44fa50
    (@44d0c3-de) ecx=0x2040 edi=4720f0
    esi=44bf60; [4720dc]=0x2040,
    [4720d8]=0x50 (@44d0ea-f0); copy 4
    dwords 44bf60->4720f0 (@44d0f7-fa);
    [472100]=4 (@44d10a); IAT call
    [4731d8] (@44d114) ==0 -> report
    via [473220] 45d694/47219c
    (@44d11f-29); [472108]=0x47219c
    (@44d130)."""
    return {"memset4720d8_size": 0x50, "field_4720dc": 0x2040,
            "field_4720d8": 0x50, "copy_dwords": 4,
            "field_472100": 4, "iat_call": "[4731d8]",
            "iat_fail_report": "45d694->[473220]",
            "store_472108": 0x47219C}


def computer_name_fallback_44d114(gcn_ret: int,
                                   lstrcpy_ret: int) -> dict:
    """Computer-name prep @44d114 (slice 518):
    IAT [4731d8]=KERNEL32 GetComputerNameA
    (buffer 47219c, size ptr local init
    0xc8 @44d110) call @44d114; !=0 ->
    [472108]=47219c store (@44d130);
    ==0 -> IAT [473220]=lstrcpyA(47219c,
    45d694 'Session') @44d11f-129 then
    same store. Name buffer global
    47219c in both branches."""
    steps = ["GetComputerNameA_47219c_size200"]
    if (gcn_ret & 0xFFFFFFFF) != 0:
        return {"branch": "system_name_ok", "ret": gcn_ret & 0xFFFFFFFF,
                "name_buffer": 0x47219C, "store_472108": 0x47219C,
                "steps": steps + ["store_472108_47219c"]}
    return {"branch": "default_name_lstrcpy",
            "ret": lstrcpy_ret & 0xFFFFFFFF, "name_buffer": 0x47219C,
            "store_472108": 0x47219C,
            "steps": steps + ["lstrcpyA_47219c_Session",
                              "store_472108_47219c"]}


def iat_prep_census_44d098() -> dict:
    """IAT prep census (slice 518): PE
    import parse: [4731d8] KERNEL32
    GetComputerNameA, [473220] KERNEL32
    lstrcpyA; default string @45d694 =
    'Session' (.rdata DGROUP bytes)."""
    return {"slot_4731d8": "KERNEL32.GetComputerNameA",
            "slot_473220": "KERNEL32.lstrcpyA",
            "name_buffer": 0x47219C, "name_size": 0xC8,
            "default_str": "Session", "store_472108": 0x47219C}


def device_init_retry_44d098(vfunc_results: list,
                             report_ret: int) -> dict:
    """Init retry loop @44d098 (slice 519):
    call [dev+0x60] (@44d13a-4c); result
    edx; success epilogue cmp edx,
    0x8877015e je 44d13a (@44d237-3d)
    re-calls vfunc unbounded (no counter
    in binary); first non-15e result ->
    ladder outcome (s517). Exhausted
    supplied results = precondition
    (binary would loop until vfunc
    returns non-15e)."""
    steps = []
    retries = 0
    for r in vfunc_results:
        steps.append("call_vfunc60_4720d8_82")
        if (r & 0xFFFFFFFF) == 0x8877015E:
            steps.append("retry_to_44d13a")
            retries += 1
            continue
        final = device_init_ladder_44d098(r, report_ret)
        return {"branch": final["branch"], "retries": retries,
                "final": final, "steps": steps + final["steps"][1:]}
    return {"branch": "retry_exhausted_precondition",
            "retries": retries, "final": None, "steps": steps}


def session_name_census_472108() -> dict:
    """Session-name census (slice 519):
    full objdump grep: [472108] exactly
    1 ref (store @44d130 imm 47219c);
    47219c exactly 3 refs (push buffer
    @44d0fb, push dest @44d124, imm
    store @44d130). [472108] is field
    +0x30 of device struct base
    4720d8 (0x50 memset in init prep);
    consumers read via struct base
    field, not the absolute global."""
    return {"refs_472108": 1, "refs_47219c": 3,
            "store_site": 0x44D130, "buffer": 0x47219C,
            "struct_base": 0x4720D8, "field_offset": 0x30}


def timer_pair_cancel_437940(handle_466f6c: int, handle_466f70: int,
                             cancel6c_ret: int,
                             cancel70_ret: int) -> dict:
    """Timer pair cancel @437940 (slice 520):
    word[461450]=0 (@437944-46); handle
    [466f6c]!=0 -> 443d84 cancel,
    [466f6c]=0 (@43794d-60); handle
    [466f70]!=0 -> cancel, zero
    (@437966-79); ret = last cancel
    ret, or 0 when neither ran
    (eax=loaded 0 / cancel ret)."""
    steps = ["word461450_zero"]
    ret = 0
    if (handle_466f6c & 0xFFFFFFFF) != 0:
        steps += ["cancel443d84_466f6c", "zero_466f6c"]
        ret = cancel6c_ret & 0xFFFFFFFF
    if (handle_466f70 & 0xFFFFFFFF) != 0:
        steps += ["cancel443d84_466f70", "zero_466f70"]
        ret = cancel70_ret & 0xFFFFFFFF
    return {"ret": ret, "steps": steps}


def timer_pair_rearm_437984(handle_466f6c: int, handle_466f70: int,
                            timer1_ret: int, timer2_ret: int) -> dict:
    """Timer pair rearm @437984 (slice 520):
    [466f6c]!=0 or [466f70]!=0 -> cancel
    path: word[461450]=0, cancel nonzero
    handles + zero slots (@43798a-b8..d1);
    both null -> skip cancels (@437993-
    9a je 4379d7). Common: word[461450]=1
    (@4379e6), timer 443c6c delay 0x3e8
    cb 437454 -> [466f6c] (@4379dc-f9),
    timer cb 437ad4 delay 0x3e8 ->
    [466f70] (@4379f4-a0a), ret=timer2."""
    steps = []
    branch = "rearm_fresh"
    if (handle_466f6c & 0xFFFFFFFF) != 0 \
            or (handle_466f70 & 0xFFFFFFFF) != 0:
        branch = "rearm_after_cancel"
        steps.append("word461450_zero")
        if (handle_466f6c & 0xFFFFFFFF) != 0:
            steps += ["cancel443d84_466f6c", "zero_466f6c"]
        if (handle_466f70 & 0xFFFFFFFF) != 0:
            steps += ["cancel443d84_466f70", "zero_466f70"]
    steps += ["word461450_one", "timer443c6c_cb437454", "store_466f6c",
              "timer443c6c_cb437ad4", "store_466f70"]
    return {"branch": branch, "ret": timer2_ret & 0xFFFFFFFF,
            "store_466f6c": timer1_ret & 0xFFFFFFFF,
            "store_466f70": timer2_ret & 0xFFFFFFFF, "steps": steps}


def timer_cb_accum_437ad4(obj28: int, obj38: int,
                          eax_in: int) -> dict:
    """Timer accum cb @437ad4 (slice 521):
    ebx=[466f68]; [ebx+0x28]==0 -> ret
    eax_in (@437adf-e3); ecx=[ebx+0x38]
    signed >=0x1388 (5000) -> ret eax_in
    (@437ae5-ee jge); eax=1000/edx sign
    idiv [ebx+0x28] trunc quotient
    (@437af0-fd); edi=ecx+quotient,
    [ebx+0x38]=edi ret quotient
    (@437aff-b02)."""
    steps = ["cmp_field28_zero"]
    if (obj28 & 0xFFFFFFFF) == 0:
        return {"branch": "field28_zero_ret", "ret": eax_in & 0xFFFFFFFF,
                "steps": steps}
    steps.append("cmp_elapsed_5000")
    if _s32(obj38 & 0xFFFFFFFF) >= 5000:
        return {"branch": "elapsed_ge5000_ret",
                "ret": eax_in & 0xFFFFFFFF, "steps": steps}
    q = _trunc_div(1000, _s32(obj28 & 0xFFFFFFFF))
    return {"branch": "accumulate_ret_quotient",
            "ret": q & 0xFFFFFFFF,
            "new_field38": (obj38 + q) & 0xFFFFFFFF,
            "steps": steps + ["idiv1000_field28", "add_store_field38"]}


def timer_counter_inc_437568(count_466f18: int, eax_in: int) -> dict:
    """Counter inc @437568 (slice 521):
    inc DWORD [466f18] (@437568-6e);
    ret eax passthrough (@43756e)."""
    return {"ret": eax_in & 0xFFFFFFFF,
            "new_466f18": (count_466f18 + 1) & 0xFFFFFFFF}


def timer_cb_main_437454(r411_1: int, r411_3: int, count1: int,
                         count2: int, r4178d8: int, obj_c: int,
                         obj10: int, obj14: int, obj18: int,
                         obj54: int, obj58: int, obj5c: int,
                         obj60: int, ret41729c: int) -> dict:
    """Timer main cb @437454 (slice 521):
    434fe0; 4117f4(1)->[obj+4c],
    4117f4(3)->[obj+48] (@43745a-89);
    [466f18]=0; 425f00(1d,cb437568,edx1)
    count1 read+zero ->[obj+3c]
    (@43748e-bb); 425f00 again count2
    ->[obj+40], [obj+44]=count2+3 if
    !=0 else 0 (@4374be-e7); 417784
    lea-field args (@4374ea-50a);
    4178d8(1,edx40)->[obj+68]
    (@43750f-25); [obj+76]=[obj+c]-
    [obj+54] (@43752b-30); [obj+7a]=
    obj18+obj10+obj14-obj58-obj5c-
    obj60 (@437533-54); 41729c(eax2,
    edx437434) ret (@43754f-67)."""
    m = 0xFFFFFFFF
    stores = {0x48: r411_3 & m, 0x4C: r411_1 & m,
              0x3C: count1 & m, 0x40: count2 & m,
              0x44: ((count2 + 3) & m) if (count2 & m) != 0 else 0,
              0x68: r4178d8 & m,
              0x76: (obj_c - obj54) & m,
              0x7A: (obj18 + obj10 + obj14 - obj58 - obj5c
                     - obj60) & m}
    steps = ["call434fe0", "call4117f4_eax1", "call4117f4_eax3",
             "zero466f18", "call425f00_cb437568", "store_obj3c_count1",
             "call425f00_cb437568_2", "store_obj40_count2",
             "call417784", "call4178d8", "arith_stores",
             "call41729c_eax2"]
    return {"ret": ret41729c & m, "stores": stores, "steps": steps}


def search_dispatch_425f00(si_type: int, mode_ecx: int,
                           repeat_arg: int, nodes: list,
                           eax_in: int) -> dict:
    """Search dispatch @425f00 (slice 522):
    esi=eax type; [esp]=ebx callback;
    [esp+4]=edx repeat saved; walk list
    [465dc0] via [node+4] (@425f0d-6a):
    edx=[node] data; si!=0 and si!=
    word[edx+0x12] -> next (@425f19-22);
    ecx!=0 and [edx+0x34]!=0 -> next
    (@425f24-34); ecx==1: 425d74 ax==0
    -> callback (@425f36-45); ecx==2:
    425d74 ax!=0 -> callback (@425f47-
    56); ecx==0 -> callback (@425f26);
    callback eax=edx call [esp]
    (@425f58-5a); word[esp+4]==0 ->
    done ret (@425f5d-63); else next.
    nodes: (type12, field34, check_ret,
    cb_ret) tuples."""
    si = si_type & 0xFFFF
    mode = mode_ecx & 0xFFFFFFFF
    steps = []
    fired = 0
    last = eax_in & 0xFFFFFFFF
    for type12, field34, check_ret, cb_ret in nodes:
        if si != 0 and (type12 & 0xFFFF) != si:
            steps.append("skip_type")
            continue
        fire = True
        if mode != 0:
            if (field34 & 0xFFFFFFFF) != 0:
                steps.append("skip_field34")
                continue
            if mode == 1:
                steps.append("call425d74")
                last = check_ret & 0xFFFFFFFF
                fire = (check_ret & 0xFFFF) == 0
            elif mode == 2:
                steps.append("call425d74")
                last = check_ret & 0xFFFFFFFF
                fire = (check_ret & 0xFFFF) != 0
            else:
                fire = False
        if fire:
            steps.append("call_callback")
            fired += 1
            last = cb_ret & 0xFFFFFFFF
        if (repeat_arg & 0xFFFF) == 0:
            return {"branch": "repeat_stop_ret", "ret": last,
                    "callbacks_fired": fired, "steps": steps}
    return {"branch": "list_exhausted_ret", "ret": last,
            "callbacks_fired": fired, "steps": steps}


def node_flag38_425d74(field38: int, eax_in: int) -> dict:
    """Flag38 getter @425d74 (slice 523):
    cmp [eax+0x38],0 setne al; xor ah,ah
    ret (@425d74-7d): ax = field38!=0,
    upper eax bits passthrough."""
    ax = 1 if (field38 & 0xFFFFFFFF) != 0 else 0
    return {"ret": (eax_in & 0xFFFF0000) | ax, "ax": ax}


def node_field38_425d80(field38: int) -> dict:
    """Field38 getter @425d80 (slice 523):
    eax=[eax+0x38] ret (@425d80-83)."""
    return {"ret": field38 & 0xFFFFFFFF}


def node_flag34_425d84(field34: int, eax_in: int) -> dict:
    """Flag34 getter @425d84 (slice 523):
    cmp [eax+0x34],0 setne al; xor ah,ah
    ret (@425d84-8d): ax = field34!=0,
    upper eax bits passthrough."""
    ax = 1 if (field34 & 0xFFFFFFFF) != 0 else 0
    return {"ret": (eax_in & 0xFFFF0000) | ax, "ax": ax}


def node_typecheck_425d90(word62: int, word12: int) -> dict:
    """Typecheck @425d90 (slice 523):
    dx=word[eax+0x62]; in {1c,21,1f,24,
    26,27} -> xor eax ret0 (@425d91-b9
    je 425dc0); word[eax+0x12]==0x51 ->
    ret0 (@425db9-be); else eax=1 ret
    (@425dc4-ca). push/pop edx."""
    steps = ["cmp_word62_set"]
    if (word62 & 0xFFFF) in (0x1C, 0x21, 0x1F, 0x24, 0x26, 0x27):
        return {"branch": "type_in_set_zero", "ret": 0, "steps": steps}
    steps.append("cmp_word12_51")
    if (word12 & 0xFFFF) == 0x51:
        return {"branch": "type51_zero", "ret": 0, "steps": steps}
    return {"branch": "pass_one", "ret": 1, "steps": steps}


def node_gate_425dcc(field_e0: int, word_e4: int, ebx_arg: int,
                     ax416cd4: int, ret416734: int,
                     ax41cc: int) -> dict:
    """Node gate @425dcc (slice 524):
    esi=eax obj, edi=edx; [obj+0xe0]!=0
    -> 416cd4(edi) ax==0 pathA: ebx!=0
    -> 4162ec([obj+e0]) + 402fe0(0x1f53)
    (@425dd2-e04), ret0 const either way;
    ax!=0/e0==0 -> pathB: word[obj+e4]
    ==0 -> ret1 (@425e0c-1b); 416734(edi)
    ==0 -> di=0 (@425e1e-2b); else
    word_e4<0x17 unsigned -> 41cc10 else
    41cc90 (@425e2d-3c), di=(ax==word_e4)
    (@425e43-4d); di!=0 -> ret1
    (@425e51-54 to 425e78); di==0 and
    ebx!=0 -> 41cc5c(word_e4)+402fe0
    (0x1f54) (@425e56-75); ret eax=edi."""
    steps = ["test_field_e0"]
    w4 = word_e4 & 0xFFFF
    if (field_e0 & 0xFFFFFFFF) != 0:
        steps.append("call416cd4")
        if (ax416cd4 & 0xFFFF) == 0:
            if (ebx_arg & 0xFFFFFFFF) != 0:
                steps += ["call4162ec", "call402fe0_1f53"]
            return {"branch": "pathA_ret0", "ret": 0, "steps": steps}
    steps.append("cmp_word_e4_zero")
    if w4 == 0:
        return {"branch": "word_e4_zero_ret1", "ret": 1,
                "steps": steps}
    steps.append("call416734")
    di = 0
    if (ret416734 & 0xFFFFFFFF) != 0:
        steps.append("cmp_word_e4_17")
        steps.append("call41cc10" if w4 < 0x17 else "call41cc90")
        di = 1 if (ax41cc & 0xFFFF) == w4 else 0
    steps.append("test_di")
    if di != 0:
        return {"branch": "matched_ret1", "ret": 1, "steps": steps}
    if (ebx_arg & 0xFFFFFFFF) == 0:
        return {"branch": "no_report_ret_di", "ret": 0, "steps": steps}
    steps += ["call41cc5c", "call402fe0_1f54"]
    return {"branch": "reported_ret_di", "ret": 0, "steps": steps}


def node_flag_ee_425e80(field_ee: int, eax_in: int) -> dict:
    """FlagEE getter @425e80 (slice 524):
    cmp [eax+0xee],0 setg al; xor ah,ah
    ret (@425e80-8c): ax = signed
    field_ee > 0, upper eax passthrough."""
    ax = 1 if _s32(field_ee & 0xFFFFFFFF) > 0 else 0
    return {"ret": (eax_in & 0xFFFF0000) | ax, "ax": ax}


def node_field_d6_416734(field_d6: int) -> dict:
    """FieldD6 getter @416734 (slice 525):
    eax=[eax+0xd6] ret (@416734-73a)."""
    return {"ret": field_d6 & 0xFFFFFFFF}


def node_word22_41cc10(ptr24: int, word22: int) -> dict:
    """Word22 getter @41cc10 (slice 525):
    eax=[eax+0x24]; ax=word[eax+0x22]
    ret (@41cc10-17): upper eax bits are
    ptr24 dword upper half passthrough."""
    return {"ret": (ptr24 & 0xFFFF0000) | (word22 & 0xFFFF)}


def node_word20_41cc90(ptr24: int, word20: int) -> dict:
    """Word20 getter @41cc90 (slice 525):
    eax=[eax+0x24]; ax=word[eax+0x20]
    ret (@41cc90-97): upper eax bits are
    ptr24 dword upper half passthrough."""
    return {"ret": (ptr24 & 0xFFFF0000) | (word20 & 0xFFFF)}


def value_string_41cc5c(value_eax: int, far_ret: int) -> dict:
    """Value string @41cc5c (slice 525):
    ecx=eax; cmp eax,0x18 jne far
    handler 41ce5c (@41cc61-64); ==0x18
    -> eax=0x46570e ret (@41cc6a-72).
    far_ret = 41ce5c handler ret."""
    if (value_eax & 0xFFFFFFFF) == 0x18:
        return {"branch": "value18_ret_46570e", "ret": 0x46570E,
                "steps": ["cmp_value_18"]}
    return {"branch": "value_far_ret", "ret": far_ret & 0xFFFFFFFF,
            "steps": ["cmp_value_18"]}


def value_far_dispatch_41ce5c(value_eax: int,
                              table_word22s: list) -> dict:
    """Far dispatch @41ce5c (slice 526):
    cmp eax,0x17 je ret 465646
    (@41ce5c-69); cmp 0x19 je ret
    4655e2 (@41ce6a-77); cmp 0x1a je
    ret 4656dc (@41ce78-85); else scan
    table 464ec0 stride 0x48 idx<0x17
    signed jl (@41ce86-a0): word22 zx
    == ecx(value) -> ret entry addr;
    loop end -> ret 45c300 default."""
    v = value_eax & 0xFFFFFFFF
    steps = ["cmp_value_17"]
    if v == 0x17:
        return {"branch": "value17_ret_465646", "ret": 0x465646,
                "steps": steps}
    steps.append("cmp_value_19")
    if v == 0x19:
        return {"branch": "value19_ret_4655e2", "ret": 0x4655E2,
                "steps": steps}
    steps.append("cmp_value_1a")
    if v == 0x1A:
        return {"branch": "value1a_ret_4656dc", "ret": 0x4656DC,
                "steps": steps}
    steps.append("scan_table_464ec0")
    for i in range(min(0x17, len(table_word22s))):
        if (table_word22s[i] & 0xFFFF) == v:
            return {"branch": "table_found",
                    "ret": (0x464EC0 + 0x48 * i) & 0xFFFFFFFF,
                    "index": i, "steps": steps}
    return {"branch": "table_default_45c300", "ret": 0x45C300,
            "steps": steps}


def value_reverse_41ceac(value_eax: int, table: list) -> dict:
    """Reverse lookup @41ceac (slice 526):
    ecx=eax; signed eax>=0x17 jge ->
    ret eax value (@41ceac-b4, cedf);
    scan table 464ec0 stride 0x48
    idx<0x17 signed: word22==ecx ->
    ax=word[eax+0x20] and 0xffff ret
    (@41cebf-cb); miss -> xor eax ret0
    (@41cedd). table: (word22,word20)."""
    v = value_eax & 0xFFFFFFFF
    steps = ["cmp_value_17_signed"]
    if _s32(v) >= 0x17:
        return {"branch": "ge17_ret_value", "ret": v, "steps": steps}
    steps.append("scan_table_464ec0")
    for i in range(min(0x17, len(table))):
        w22, w20 = table[i]
        if (w22 & 0xFFFF) == v:
            return {"branch": "table_found_word20", "ret": w20 & 0xFFFF,
                    "index": i, "steps": steps}
    return {"branch": "table_miss_ret0", "ret": 0, "steps": steps}


def node_compare_416744(dx_word: int, obj_a4: int, obj_a6: int,
                      ax415238: int) -> dict:
    """Node compare @416744 (slice 526):
    ebx=eax obj; cmp dx,0x17 jne pair
    (@416747-4b); ==0x17: call 415238
    ax!=0 -> eax=0x64 ret100 (@41674d-
    5d); ax==0 fallthrough pair cmp dx,
    word[obj+0xa4] jne ret0 (@41675e-65);
    == -> xor eax ax=word[obj+0xa6] ret
    zero-extended (@416767-71)."""
    steps = ["cmp_dx_17"]
    dx = dx_word & 0xFFFF
    if dx == 0x17:
        steps.append("call415238")
        if (ax415238 & 0xFFFF) != 0:
            return {"branch": "type17_check100_ret", "ret": 100,
                    "steps": steps}
    steps.append("cmp_dx_obj_a4")
    if dx == (obj_a4 & 0xFFFF):
        return {"branch": "pair_match_ret_a6", "ret": obj_a6 & 0xFFFF,
                "steps": steps}
    return {"branch": "mismatch_ret0", "ret": 0, "steps": steps}


def node_word118_415238(word118: int, eax_in: int) -> dict:
    """Word118 getter @415238 (slice 527):
    ax=word[eax+0x118] ret (@415238-3f):
    upper eax bits passthrough."""
    return {"ret": (eax_in & 0xFFFF0000) | (word118 & 0xFFFF),
            "ax": word118 & 0xFFFF}


def node_word10a_415240(word10a: int, eax_in: int) -> dict:
    """Word10a getter @415240 (slice 527):
    ax=word[eax+0x10a] ret (@415240-47):
    upper eax bits passthrough."""
    return {"ret": (eax_in & 0xFFFF0000) | (word10a & 0xFFFF),
            "ax": word10a & 0xFFFF}


def node_word112_415248(word112: int, eax_in: int) -> dict:
    """Word112 getter @415248 (slice 527):
    ax=word[eax+0x112] ret (@415248-4f):
    upper eax bits passthrough."""
    return {"ret": (eax_in & 0xFFFF0000) | (word112 & 0xFFFF),
            "ax": word112 & 0xFFFF}


def node_word114_415250(word114: int, eax_in: int) -> dict:
    """Word114 getter @415250 (slice 527):
    ax=word[eax+0x114] ret (@415250-57):
    upper eax bits passthrough."""
    return {"ret": (eax_in & 0xFFFF0000) | (word114 & 0xFFFF),
            "ax": word114 & 0xFFFF}


def node_flag_e6le_415258(field_e6: int, eax_in: int) -> dict:
    """FlagE6<=0 @415258 (slice 527):
    cmp [eax+0xe6],0 setle al; xor ah,ah
    ret (@415258-64): ax = signed
    field_e6 <= 0, upper passthrough."""
    ax = 1 if _s32(field_e6 & 0xFFFFFFFF) <= 0 else 0
    return {"ret": (eax_in & 0xFFFF0000) | ax, "ax": ax}


def node_both_nonpos_415268(field_e6: int, field_ea: int) -> dict:
    """Both-nonpos @415268 (slice 527):
    [eax+0xe6]>0 signed jg -> ret0
    (@415268-80); [eax+0xea]>0 jg ->
    ret0 (@415271-78); else eax=1 ret
    (@41527a-82)."""
    if _s32(field_e6 & 0xFFFFFFFF) > 0 \
            or _s32(field_ea & 0xFFFFFFFF) > 0:
        return {"ret": 0, "steps": ["cmp_field_e6_pos",
                                    "cmp_field_ea_pos"]}
    return {"ret": 1, "steps": ["cmp_field_e6_pos", "cmp_field_ea_pos"]}


def node_eligible_415284(field_fe: int, ax_e6le: int, field_e2: int,
                          field_10e: int, word_11a: int,
                          ax417268: int, field_ea: int,
                          ax418_0f: int, ax418_21: int,
                          ax418_14: int) -> dict:
    """Node eligible @415284 (slice 528):
    ebx=eax obj; [obj+0xfe]!=0 fail
    (@415288-8f); 415258 ax==0 fail
    (@415295-9d); [obj+0xe2]!=0 fail
    (@4152a3-aa); [obj+0x10e]!=0 fail
    (@4152b0-b7); word[obj+0x11a]==0
    fail (@4152b9-c1); 417268 ax!=0
    fail (@4152c3-cd); [obj+0xea]<=0
    signed jle fail (@4152cf-d6);
    418ccc edx=0xf ax!=0 fail
    (@4152d8-e7); edx=0x21 (@4152e9-f8);
    edx=0x14 (@4152fa-309); all pass
    eax=1 ret (@41530b-12), fail path
    xor eax ret0 (@415313-17)."""
    steps = ["cmp_field_fe_zero"]
    if (field_fe & 0xFFFFFFFF) != 0:
        return {"branch": "fail_field_fe_nonzero", "ret": 0,
                "steps": steps}
    steps.append("call415258_e6le")
    if (ax_e6le & 0xFFFF) == 0:
        return {"branch": "fail_e6le_zero", "ret": 0, "steps": steps}
    steps.append("cmp_field_e2_zero")
    if (field_e2 & 0xFFFFFFFF) != 0:
        return {"branch": "fail_field_e2_nonzero", "ret": 0,
                "steps": steps}
    steps.append("cmp_field_10e_zero")
    if (field_10e & 0xFFFFFFFF) != 0:
        return {"branch": "fail_field_10e_nonzero", "ret": 0,
                "steps": steps}
    steps.append("cmp_word_11a_zero")
    if (word_11a & 0xFFFF) == 0:
        return {"branch": "fail_word_11a_zero", "ret": 0,
                "steps": steps}
    steps.append("call417268")
    if (ax417268 & 0xFFFF) != 0:
        return {"branch": "fail_417268_nonzero", "ret": 0,
                "steps": steps}
    steps.append("cmp_field_ea_pos")
    if _s32(field_ea & 0xFFFFFFFF) <= 0:
        return {"branch": "fail_field_ea_nonpos", "ret": 0,
                "steps": steps}
    for name, ax in (("call418ccc_0f", ax418_0f),
                     ("call418ccc_21", ax418_21),
                     ("call418ccc_14", ax418_14)):
        steps.append(name)
        if (ax & 0xFFFF) != 0:
            return {"branch": "fail_" + name + "_nonzero", "ret": 0,
                    "steps": steps}
    return {"branch": "eligible_ret1", "ret": 1, "steps": steps}


def node_word104_415318(word104: int, eax_in: int) -> dict:
    """Word104 getter @415318 (slice 528):
    ax=word[eax+0x104] ret (@415318-1f):
    upper eax bits passthrough."""
    return {"ret": (eax_in & 0xFFFF0000) | (word104 & 0xFFFF),
            "ax": word104 & 0xFFFF}


def node_flag10e_415320(field_10e: int, eax_in: int) -> dict:
    """Flag10e getter @415320 (slice 528):
    cmp [eax+0x10e],0 setne al; xor ah,ah
    ret (@415320-2c): ax = field_10e!=0,
    upper eax bits passthrough."""
    ax = 1 if (field_10e & 0xFFFFFFFF) != 0 else 0
    return {"ret": (eax_in & 0xFFFF0000) | ax, "ax": ax}


def node_check74_417268(word74: int, ax416cd4: int) -> dict:
    """Check74 @417268 (slice 529):
    cmp word[obj+0x74],0 jne ret0
    (@417269-6e to 417286 xor); ==0:
    edx=0x80 call 416cd4 (@417270-75);
    ax==0 -> ret0 (@41727a-7d je);
    ax!=0 -> eax=1 ret (@41727f-85).
    push/pop edx preserved."""
    steps = ["cmp_word74_zero"]
    if (word74 & 0xFFFF) != 0:
        return {"branch": "word74_nonzero_ret0", "ret": 0,
                "steps": steps}
    steps.append("call416cd4_80")
    if (ax416cd4 & 0xFFFF) == 0:
        return {"branch": "check416cd4_zero_ret0", "ret": 0,
                "steps": steps}
    return {"branch": "check_pass_ret1", "ret": 1, "steps": steps}


def query418ccc_recheck() -> dict:
    """Query418ccc recheck (slice 529):
    fresh disasm @418ccc-d4f matches
    query418ccc_params/case (s374):
    kind 3e8 -> ecx=0xb edi=1; 3e9 ->
    ecx=0xb esi=7 mode=1 (never ret1);
    else ecx=kind; walk list head
    [unit+0x174] via [node+4], bx=
    word[data] cmp ecx/esi, edi-mode
    dword[data+2]==3 gate, exhaust
    ret0 (@418d0d-4d)."""
    return {"matches_slice374": True, "param_3e8": "ecx=0xb,edi=1",
            "param_3e9": "ecx=0xb,esi=7,mode=1",
            "walk_head_field": 0x174, "exhaust_ret": 0}


def flags_mask_416cd4(field_ce: int, field_98: int, field_d2: int,
                      mask_edx: int, eax_in: int) -> dict:
    """Flags mask @416cd4 (slice 530):
    ebx=edx mask; edx=[obj+0xce] or
    ecx=[obj+0x98]; and esi=[obj+0xd2];
    and ebx; cmp edx,ebx sete al; xor ah
    ret (@416cd4-fb): ax=1 iff mask bits
    all covered by ((ce|98)&d2), upper
    eax bits passthrough."""
    m = mask_edx & 0xFFFFFFFF
    covered = (((field_ce | field_98) & 0xFFFFFFFF)
               & (field_d2 & 0xFFFFFFFF) & m) & 0xFFFFFFFF
    ax = 1 if covered == m else 0
    return {"ret": (eax_in & 0xFFFF0000) | ax, "ax": ax,
            "covered": covered}


def node_field120_416cfc(field120: int) -> dict:
    """Field120 getter @416cfc (slice 530):
    eax=[eax+0x120] ret (@416cfc-d02)."""
    return {"ret": field120 & 0xFFFFFFFF}


def node_add24_416d04(eax_in: int) -> dict:
    """Add24 @416d04 (slice 530):
    eax+=0x24 ret (@416d04-07)."""
    return {"ret": (eax_in + 0x24) & 0xFFFFFFFF}


def node_add44_416d08(eax_in: int) -> dict:
    """Add44 @416d08 (slice 530):
    eax+=0x44 ret (@416d08-0b)."""
    return {"ret": (eax_in + 0x44) & 0xFFFFFFFF}


def node_wordcc_416d0c(wordcc: int, eax_in: int) -> dict:
    """WordCC getter @416d0c (slice 530):
    ax=word[eax+0xcc] ret (@416d0c-13):
    upper eax bits passthrough."""
    return {"ret": (eax_in & 0xFFFF0000) | (wordcc & 0xFFFF),
            "ax": wordcc & 0xFFFF}


def node_field68_416d14(field68: int) -> dict:
    """Field68 getter @416d14 (slice 530):
    eax=[eax+0x68] ret (@416d14-17)."""
    return {"ret": field68 & 0xFFFFFFFF}


def node_field210_set_416d18(new210: int, tail_ret: int) -> dict:
    """Field210 setter @416d18 (slice 530):
    [eax+0x210]=edx; eax=[eax+0x68];
    jmp 40bdf0 tail ret passthrough
    (@416d18-21)."""
    return {"ret": tail_ret & 0xFFFFFFFF,
            "store_210": new210 & 0xFFFFFFFF,
            "steps": ["store_field210", "load_field68", "jmp40bdf0"]}


def node_field210_get_416d28(field210: int) -> dict:
    """Field210 getter @416d28 (slice 530):
    eax=[eax+0x210] ret (@416d28-2e)."""
    return {"ret": field210 & 0xFFFFFFFF}


def node_tail_40bdf0(ptr_eax: int, deref_val: int, tail_ret: int) -> dict:
    """Node tail @40bdf0 (slice 531):
    push edx; edx=eax; eax+=4;
    word[eax+0x62]=0 word[eax+0x66]=0
    (@40bdf0-dfc: cleared words at
    orig+0x66 and orig+0x6a);
    call 44e670 dispose-wrapper with
    eax=orig+4 (@40be02);
    eax=[edx] call 42f030 (@40be07-09);
    eax=edx call 40bf70 (@40be0e-10);
    pop edx ret (@40be15-16): ret is
    40bf70 result passthrough."""
    return {"ret": tail_ret & 0xFFFFFFFF,
            "dispose_arg": (ptr_eax + 4) & 0xFFFFFFFF,
            "deref_arg": deref_val & 0xFFFFFFFF,
            "cleared_words": [0x66, 0x6A],
            "steps": ["push_edx_save_ptr", "clear_word_orig66",
                      "clear_word_orig6a", "call44e670_dispose",
                      "call42f030_deref", "call40bf70_tail"]}


def node_busy_40be18(res_44e708: int, eax_in: int) -> dict:
    """Busy check @40be18 (slice 531):
    eax+=4; call 44e708 (@40be18-20);
    test eax,eax setg al; xor ah,ah
    ret (@40be20-27): ax=1 iff signed
    44e708 result > 0, upper eax bits
    (from eax+4 arg) passthrough."""
    ax = 1 if _s32(res_44e708 & 0xFFFFFFFF) > 0 else 0
    return {"ret": (eax_in & 0xFFFF0000) | ax, "ax": ax}


def node_head_40be28(res_44e708: int, final_val: int) -> dict:
    """Head deref @40be28 (slice 531):
    push edx; edx=eax; eax+=4;
    call 44e708 (@40be28-2e);
    test eax,eax jle ret 0x16
    (@40be33-45 signed <=0);
    eax=[edx+0xc] eax=[eax] eax=[eax]
    ret (@40be37-3f): final triple
    deref value passthrough."""
    if _s32(res_44e708 & 0xFFFFFFFF) <= 0:
        return {"branch": "count_nonpos_ret16", "ret": 0x16,
                "steps": ["call44e708", "test_jle"]}
    return {"branch": "deref3_ret", "ret": final_val & 0xFFFFFFFF,
            "steps": ["call44e708", "test_jle", "deref_field_c",
                      "deref1", "deref2"]}


def node_kind56_415338(wordcc: int, ax418_3e9: int,
                          ax418_0f: int) -> dict:
    """Kind56 check @415338 (slice 531):
    ebx=eax; dx=word[eax+0xcc]
    (@415338-43); cmp dx,5 je checks
    (@415347); cmp dx,6 jne fail ret0
    (@415349-4d); checks: 418ccc
    edx=0x3e9 ax!=0 fail (@41534f-5e);
    418ccc edx=0xf ax!=0 fail
    (@415360-6f); eax=1 ret
    (@415371-78); fail xor ret0
    (@415379-7d)."""
    steps = ["cmp_wordcc_5", "cmp_wordcc_6"]
    if (wordcc & 0xFFFF) not in (5, 6):
        return {"branch": "kind_not56_ret0", "ret": 0, "steps": steps}
    steps.append("call418ccc_3e9")
    if (ax418_3e9 & 0xFFFF) != 0:
        return {"branch": "fail_3e9_nonzero", "ret": 0, "steps": steps}
    steps.append("call418ccc_0f")
    if (ax418_0f & 0xFFFF) != 0:
        return {"branch": "fail_0f_nonzero", "ret": 0, "steps": steps}
    return {"branch": "kind56_ok_ret1", "ret": 1, "steps": steps}


def node_kind11_415380(wordcc: int, ax415258: int,
                          ax418_3e9: int) -> dict:
    """Kind11 check @415380 (slice 531):
    cmp word[eax+0xcc],0xb jne fail
    (@415384-8c); call 415258 test ax
    jne fail (@41538e-96: ax must be 0);
    418ccc edx=0x3e9 ax!=0 fail
    (@415398-a7); eax=1 ret
    (@4153a9-b0); fail xor ret0
    (@4153b1-b5)."""
    steps = ["cmp_wordcc_11"]
    if (wordcc & 0xFFFF) != 0xB:
        return {"branch": "kind_not11_ret0", "ret": 0, "steps": steps}
    steps.append("call415258_test")
    if (ax415258 & 0xFFFF) != 0:
        return {"branch": "fail_e6le_nonzero", "ret": 0, "steps": steps}
    steps.append("call418ccc_3e9")
    if (ax418_3e9 & 0xFFFF) != 0:
        return {"branch": "fail_3e9_nonzero", "ret": 0, "steps": steps}
    return {"branch": "kind11_ok_ret1", "ret": 1, "steps": steps}


def node_field4_tail_415330(field4: int, tail_ret: int) -> dict:
    """Field4 tail @415330 (slice 531):
    eax=[eax+4]; jmp 446880 tail
    (@415330-33): ret is 446880
    result passthrough, field4 is
    the loaded arg value."""
    return {"ret": tail_ret & 0xFFFFFFFF,
            "arg_field4": field4 & 0xFFFFFFFF,
            "steps": ["load_field4", "jmp446880"]}


def notify_gate_42f030(glob_4661f0: int, glob_4661e0_deref: int,
                         glob_460c9c: int, eax_in: int,
                         ret_447e64: int) -> dict:
    """Notify gate @42f030 (slice 532):
    cmp [4661f0],1 jne edx=0 else
    edx=[[4661e0]] (@42f032-47);
    ebx=[460c9c] test ebx je ret
    (@42f047-4f, eax unchanged);
    cmp eax,edx jne ret (@42f051-53);
    match: edx=0x18 eax=ebx call
    4482b4 (@42f055-5c); call 447e64
    (@42f061); pop ret eax=447e64 ret.
    Non-match ret = eax_in arg."""
    steps = ["cmp_glob4661f0_1", "load_edx"]
    if (glob_460c9c & 0xFFFFFFFF) == 0:
        return {"branch": "glob460c9c_zero_ret", "ret": eax_in & 0xFFFFFFFF,
                "steps": steps, "edx": glob_4661e0_deref & 0xFFFFFFFF
                if (glob_4661f0 & 0xFFFFFFFF) == 1 else 0}
    steps.append("cmp_arg_edx")
    edx = glob_4661e0_deref & 0xFFFFFFFF \
        if (glob_4661f0 & 0xFFFFFFFF) == 1 else 0
    if (eax_in & 0xFFFFFFFF) != edx:
        return {"branch": "arg_mismatch_ret", "ret": eax_in & 0xFFFFFFFF,
                "steps": steps, "edx": edx}
    steps += ["call4482b4_18", "call447e64"]
    return {"branch": "match_notify_ret", "ret": ret_447e64 & 0xFFFFFFFF,
            "steps": steps, "edx": edx,
            "notify_arg": glob_460c9c & 0xFFFFFFFF}


def charge_word_42f06c(word_edx: int) -> dict:
    """Charge word @42f06c (slice 532):
    ax=word[edx] (@42f06e); ecx=1;
    cmp ax,3 jb ret0 (@42f076-7a to
    42f0ac xor ecx); jbe ==3: ebx=
    4662b0 edx=0x2c eax=0xee call
    44986c (@42f093-a2) eax=ecx=1 ret;
    cmp ax,4 jne ret0 (@42f07e-82);
    ==4: eax=0x3aa4 call 4498ec
    (@42f084-89) eax=ecx=1 ret."""
    w = word_edx & 0xFFFF
    if w < 3:
        return {"branch": "word_lt3_ret0", "ret": 0,
                "steps": ["cmp_word_3"]}
    if w == 3:
        return {"branch": "word_eq3_call44986c_ret1", "ret": 1,
                "steps": ["cmp_word_3", "cmp_word_3_jbe",
                          "call44986c_ee"],
                "call_args": {"eax": 0xEE, "edx": 0x2C, "ebx": 0x4662B0}}
    if w == 4:
        return {"branch": "word_eq4_call4498ec_ret1", "ret": 1,
                "steps": ["cmp_word_3", "cmp_word_3_jbe",
                          "cmp_word_4", "call4498ec_3aa4"],
                "call_args": {"eax": 0x3AA4}}
    return {"branch": "word_other_ret0", "ret": 0,
            "steps": ["cmp_word_3", "cmp_word_3_jbe", "cmp_word_4"]}


def node_wake_head_40bf70(ax415258: int) -> dict:
    """Wake head @40bf70 (slice 532,
    head only — body continues past
    40c021 dispatch table @40bf20):
    esi=eax; eax+=0xc0 call 44e670
    (@40bf7b-82); eax=esi edx=0 call
    40ee98 (@40bf87-8b); eax=[esi]
    call 415258 (@40bf90-95); edx=eax;
    lea eax,[esi+4]; test dx je
    40bfc1 loop (@40bf9c-a2 WORD test);
    dx!=0: word[esi+66]=0 word[esi+6a]
    =0 (@40bfa4-aa direct esi offsets);
    eax=esi+4 call 44e670 (@40bfb0);
    eax=[esi] call 42f030 (@40bfb5-b7);
    jmp 40c7de (@40bfbc)."""
    steps = ["dispose_sub_c0", "call40ee98", "call415258_objfield",
             "test_dx_word"]
    if (ax415258 & 0xFFFF) != 0:
        return {"branch": "e6le_nonzero_clear_notify_jmp40c7de",
                "steps": steps + ["clear_word_66", "clear_word_6a",
                                  "dispose_sub_4", "notify42f030",
                                  "jmp40c7de"],
                "cleared_words": [0x66, 0x6A]}
    return {"branch": "e6le_zero_loop40bfc5", "steps": steps,
            "cleared_words": []}


def node_wake_gate2_40bf70(res_sub4: int, res_subc0: int) -> dict:
    """Wake gate2 @40c002 (slice 532):
    lea eax,[esi+4] call 44e708 test
    jne 40c021 (@40c002-0c); ==0:
    lea eax,[esi+c0] call 44e708 test
    je 40c7de exit (@40c00e-1b); !=0
    fallthrough 40c021 (@40c021)."""
    steps = ["call44e708_sub4"]
    if (res_sub4 & 0xFFFFFFFF) != 0:
        return {"branch": "sub4_nonzero_proceed40c021", "steps": steps}
    steps.append("call44e708_subc0")
    if (res_subc0 & 0xFFFFFFFF) == 0:
        return {"branch": "subc0_zero_exit40c7de", "steps": steps}
    return {"branch": "subc0_nonzero_proceed40c021", "steps": steps}


def node_deref_aa_word_446898(ptr_aa: int, word_at: int,
                                eax_in: int) -> dict:
    """DerefAA word @446898 (slice 532):
    eax=[eax+0xaa]; ax=word[eax] ret
    (@446898-a1): upper eax bits are
    deref pointer high bits, ax from
    word at pointed location."""
    return {"ret": (ptr_aa & 0xFFFF0000) | (word_at & 0xFFFF),
            "ax": word_at & 0xFFFF, "ptr": ptr_aa & 0xFFFFFFFF}


def node_field7e_4468a4(field7e: int) -> dict:
    """Field7e getter @4468a4 (slice 532):
    eax=[eax+0x7e] ret (@4468a4-a7)."""
    return {"ret": field7e & 0xFFFFFFFF}


def node_word18_4468cc(word18: int, eax_in: int) -> dict:
    """Word18 getter @4468cc (slice 532):
    ax=word[eax+0x18] ret (@4468cc-d0):
    upper eax bits passthrough."""
    return {"ret": (eax_in & 0xFFFF0000) | (word18 & 0xFFFF),
            "ax": word18 & 0xFFFF}


WAKE_CASE_TABLE_40BF20 = [
    0x40C132, 0x40C176, 0x40C1BC, 0x40C608, 0x40C202, 0x40C08E,
    0x40C2B9, 0x40C3F7, 0x40C257, 0x40C288, 0x40C608, 0x40C459,
    0x40C499, 0x40C3AB, 0x40C3DC, 0x40C428, 0x40C4E8, 0x40C53D,
    0x40C5D9, 0x40C0D3]


def node_wake_dispatch_40bf70(ret4188f0: int, field_d4: int,
                                word_edi4: int) -> dict:
    """Wake dispatch head @40c021 (slice 533):
    eax=[esi] call 4188f0 (@40c021-23);
    byte[ebp-4]=al (@40c02e);
    edx=[esi+0xd4] cmp -1 jne skip
    (@40c028-34); ==-1: eax&=0xff
    [esi+0xd4]=eax (@40c036-3b);
    edx=ebp-0x34 eax=[esi] call
    4188f8 (@40c041-46);
    cmp word[edi+4],0 jne dispatch
    (@40c04b-50); ==0: edx=edi eax=esi
    call 40c878 (@40c052-56); push 0,
    ebx=1, ecx=0, push 0, edx=esi+c0,
    eax=[esi] call 40e4d4 (@40c05b-6e);
    [ebp-0xc]=1 (@40c073);
    dispatch: eax=[edi] dec cmp 0x13
    ja 40c608; jmp [eax*4+40bf20]
    (@40c07a-86)."""
    steps = ["call4188f0", "cmp_field_d4_ff"]
    store_d4 = None
    if (field_d4 & 0xFFFFFFFF) == 0xFFFFFFFF:
        steps.append("store_d4_al")
        store_d4 = ret4188f0 & 0xFF
    steps += ["call4188f8", "cmp_word_edi4"]
    if (word_edi4 & 0xFFFF) == 0:
        steps += ["call40c878", "call40e4d4", "set_local1"]
        return {"branch": "init_done_dispatch", "steps": steps,
                "store_d4": store_d4, "saved_byte": ret4188f0 & 0xFF}
    return {"branch": "skip_init_dispatch", "steps": steps,
            "store_d4": store_d4, "saved_byte": ret4188f0 & 0xFF}


def node_wake_case_40bf70(dword_edi0: int) -> dict:
    """Wake case index @40c07a (slice 533):
    eax=[edi] dec eax cmp eax,0x13 ja
    40c608 (@40c07a-80 unsigned);
    jmp [eax*4+0x40bf20] table
    (@40c086). Index 0 -> case addr
    0x40c132 (dword_edi0==1)."""
    idx = (dword_edi0 - 1) & 0xFFFFFFFF
    if idx > 0x13:
        return {"branch": "case_gt13_jmp40c608", "index": idx,
                "target": 0x40C608}
    return {"branch": "case_table_jump", "index": idx,
            "target": WAKE_CASE_TABLE_40BF20[idx]}


def node_wake_case5_40c08e(word_edi4: int, word_edi6: int,
                             saved_byte: int) -> dict:
    """Wake case5 head @40c08e (slice 533):
    cmp word[edi+4],0 jne 40c0b2
    (@40c08e-93); ==0: word[esi+4c]=1
    (@40c095); [esi+4e]=[edi+8]
    (@40c09b-9e); eax=esi+52 edx=edi+10
    call 40f7d0 (@40c0a1-a7);
    [esi+5c]=[edi+c] (@40c0ac-af);
    40c0b2: cmp word[edi+6],0 jne
    40c601 (@40c0b2-b7); ==0: ecx=ebp-34
    edx=edi ebx=saved_byte eax=esi call
    40c904 (@40c0bd-c9); jmp 40c601
    (@40c0ce)."""
    steps = ["cmp_word_edi4"]
    copies = []
    if (word_edi4 & 0xFFFF) == 0:
        steps += ["set_word_4c_1", "copy_field_4e", "call40f7d0_copy",
                  "copy_field_5c"]
        copies = ["word_4c_eq1", "field_4e_from_edi8",
                  "copy52_from_edi10", "field_5c_from_edic"]
    steps.append("cmp_word_edi6")
    if (word_edi6 & 0xFFFF) != 0:
        return {"branch": "word6_nonzero_jmp40c601", "steps": steps,
                "copies": copies}
    steps.append("call40c904")
    return {"branch": "call40c904_jmp40c601", "steps": steps,
            "copies": copies, "ebx_saved_byte": saved_byte & 0xFF}


def _wake_case98(word_edi4: int, word_edi6: int, store_steps: list,
                   store_98, store_9c, secondary: int) -> dict:
    """Shared skeleton for wake cases 0/1/2 (slice 534, scout-verified):
    primary word[edi+4]==0 block (jne skip), secondary
    word[edi+6]==0 call, exit mov [ebp-0x1c],40c958 jmp 40c608."""
    steps = ["cmp_word_edi4_zero"]
    s98 = None
    s9c = None
    if (word_edi4 & 0xFFFF) == 0:
        steps += store_steps + ["call40ca5c"]
        s98 = store_98
        s9c = store_9c
    steps.append("cmp_word_edi6_zero")
    sec = None
    if (word_edi6 & 0xFFFF) == 0:
        steps.append("call_secondary")
        sec = secondary
    steps += ["set_cont_local_40c958", "jmp40c608"]
    return {"steps": steps, "store_98": s98, "store_9c": s9c,
            "secondary_call": sec, "exit_cont_local": 0x40C958,
            "exit_target": 0x40C608}


def node_wake_case0_40c132(word_edi4: int, word_edi6: int) -> dict:
    """Wake case0 @40c132 (slice 534):
    cx=word[edi+4] test jne skip
    (@40c132-39); ==0: [esi+98]=cx(0)
    [esi+9c]=cx(0) (@40c13d-46);
    eax=esi edx=edi call 40ca5c
    (@40c14d); word[edi+6]==0:
    call 40cc1c (@40c165); exit cont
    40c958 jmp 40c608 (@40c16a-71)."""
    return _wake_case98(word_edi4, word_edi6,
                         ["store_98_cx0", "store_9c_cx0"], 0, 0, 0x40CC1C)


def node_wake_case1_40c176(word_edi4: int, word_edi6: int) -> dict:
    """Wake case1 @40c176 (slice 534):
    cmp word[edi+4],0 jne skip
    (@40c176-7b); ==0: [esi+98]=1
    [esi+9c]=0 (@40c17f-8a); call
    40ca5c (@40c193); word[edi+6]==0:
    call 40cc1c (@40c1ab); exit cont
    40c958 jmp 40c608 (@40c1b0-b7)."""
    return _wake_case98(word_edi4, word_edi6,
                         ["store_98_1", "store_9c_0"], 1, 0, 0x40CC1C)


def node_wake_case2_40c1bc(word_edi4: int, word_edi6: int) -> dict:
    """Wake case2 @40c1bc (slice 534):
    cx=word[edi+4] test jne skip
    (@40c1bc-c3); ==0: [esi+9c]=1
    [esi+98]=cx(0) (@40c1c7-d2);
    call 40ca5c (@40c1d9); word[edi+6]
    ==0: call 40cb30 (@40c1f1);
    exit cont 40c958 jmp 40c608."""
    return _wake_case98(word_edi4, word_edi6,
                         ["store_9c_1", "store_98_cx0"], 0, 1, 0x40CB30)


def node_wake_case19_40c0d3(word_edi4: int, word_edi6: int) -> dict:
    """Wake case19 @40c0d3 (slice 534):
    primary identical to case5
    (@40c0d3-f4); word[edi+6]==0:
    call 40c904 (@40c10a) then fall to
    40c10f: cont=40c958, retest word6
    je 40c608 (@40c116-1b); word6!=0
    (jne 40c10f): edx=0xa eax=[esi]
    call 414e0c (@40c121-28) jmp
    40c608 (@40c12d). Net: word6==0 ->
    40c904 only; !=0 -> 414e0c only."""
    steps = ["cmp_word_edi4_zero"]
    copies = []
    if (word_edi4 & 0xFFFF) == 0:
        steps += ["set_word_4c_1", "copy_field_4e", "call40f7d0_copy",
                  "copy_field_5c"]
        copies = ["word_4c_eq1", "field_4e_from_edi8",
                  "copy52_from_edi10", "field_5c_from_edic"]
    steps.append("cmp_word_edi6_zero")
    if (word_edi6 & 0xFFFF) == 0:
        steps += ["call40c904", "set_cont_local_40c958", "jmp40c608"]
        return {"steps": steps, "copies": copies,
                "secondary_call": 0x40C904, "trailer_edx": None,
                "exit_cont_local": 0x40C958, "exit_target": 0x40C608}
    steps += ["set_cont_local_40c958", "cmp_word_edi6_retest",
              "call414e0c_edx0a", "jmp40c608"]
    return {"steps": steps, "copies": copies,
            "secondary_call": 0x414E0C, "trailer_edx": 0xA,
            "exit_cont_local": 0x40C958, "exit_target": 0x40C608}


def wake_init_40c878(obj_ptr: int, ret_4188f0: int) -> dict:
    """Wake init @40c878 (slice 535,
    scout spec lead-verified):
    ebx=eax obj; eax+=0x18 call
    44e670 (@40c878-7e result unused);
    word[obj+5a]=0 dword[obj+5c]=0
    word[obj+4c]=1 dword[obj+56]=0
    (@40c883-96); eax=[obj]
    word[obj+94]=0 call 4188f0
    (@40c89d-a8); word[obj+60]=0
    word[obj+72]=0 dword[obj+78]=0
    dword[obj+74]=0 (@40c8ad-c0);
    eax&=0xff dword[obj+62]=0
    dword[obj+d4]=eax (@40c8c7-d3);
    pop ebx ret (@40c8d9-da):
    ret = 4188f0 result &0xff.
    Entry edx/ecx never read."""
    return {"ret": ret_4188f0 & 0xFF, "store_d4": ret_4188f0 & 0xFF,
            "dispose_arg": (obj_ptr + 0x18) & 0xFFFFFFFF,
            "steps": ["call44e670_sub18", "clear_word_5a",
                      "clear_dword_5c", "set_word_4c_1", "clear_dword_56",
                      "clear_word_94", "call4188f0_deref", "clear_word_60",
                      "clear_word_72", "clear_dword_78", "clear_dword_74",
                      "and_eax_ff", "clear_dword_62", "store_d4"]}


def wake_chain_40e4d4(ebx_in: int, stack_arg1: int, stack_arg2: int,
                        res_44e708: int, res_44e3b0: int,
                        res_40acf0: int) -> dict:
    """Wake chain @40e4d4 (slice 535,
    scout spec lead-verified):
    esi=edx edi=ebx ebx=ecx
    ecx=[esp+c]=stackArg1 (@40e4d4-dc);
    eax=edx(entry) call 44e708
    (@40e4e0-e2); cmp eax,0xa jg exit
    (@40e4e7-ea SIGNED >10 ret=res);
    edx=0xe eax=esi call 44e3b0
    (@40e4ec-f3); test eax je exit
    (@40e4f8-fa ret=0); push
    [esp+10]=stackArg2; eax=[eax];
    edx=edi(entry ebx) ecx=arg1 call
    40acf0 (@40e4fc-505);
    pop edi/esi ret 8 (@40e50a-0c).
    Entry eax dead (overwritten
    @40e4e0 before read)."""
    steps = ["call44e708_count", "cmp_count_10_jg"]
    if _s32(res_44e708 & 0xFFFFFFFF) > 10:
        return {"branch": "count_gt10_ret", "ret": res_44e708 & 0xFFFFFFFF,
                "steps": steps}
    steps += ["call44e3b0_alloc", "test_ax_je"]
    if (res_44e3b0 & 0xFFFFFFFF) == 0:
        return {"branch": "alloc_null_ret0", "ret": 0, "steps": steps}
    steps += ["push_stack_arg2", "deref_alloc_result", "call40acf0"]
    return {"branch": "chain_call40acf0_ret",
            "ret": res_40acf0 & 0xFFFFFFFF, "steps": steps,
            "call_args": {"eax_deref": res_44e3b0 & 0xFFFFFFFF,
                          "edx": ebx_in & 0xFFFFFFFF,
                          "ecx": stack_arg1 & 0xFFFFFFFF,
                          "pushed": stack_arg2 & 0xFFFFFFFF}}


def wake_event_40c904(obj_ptr: int, local_ptr: int, bl_in: int,
                        field_5c: int, field_78: int,
                        ax416d0c: int, ax40db98: int,
                        ax40e098: int) -> dict:
    """Wake event @40c904 (slice 535,
    scout spec lead-verified):
    esi=eax obj edi=edx event ebp=ecx
    local; eax=[eax] call 416d0c
    (@40c904-0f); cmp ax,5 jne 40c924
    (@40c914-18 WORD); ==5:
    word[event+6]=1 pops ret
    (@40c91a-23, ret eax=416d0c ret);
    !=5: ebx&=0xff eax=esi call
    40db98 (@40c924-2c); test ax je
    40c94c set word6=1 (@40c931-34);
    !=0: edx=esi+52 eax=ebp+4
    ecx=[esi+5c] ebx=[esi+78] call
    40e098 (@40c936-42); test ax je
    40c952 ret WITHOUT set (@40c947-
    4a); !=0 fallthrough 40c94c set.
    ret = last callee result."""
    steps = ["call416d0c_deref", "cmp_ax_5"]
    if (ax416d0c & 0xFFFF) == 5:
        return {"branch": "ax5_set_word6", "ret": ax416d0c & 0xFFFFFFFF,
                "ax": ax416d0c & 0xFFFF, "set_word6": True,
                "steps": steps + ["jne_not_taken", "set_event_word6_1"]}
    steps += ["mask_bl_ff", "call40db98", "test_ax_je"]
    if (ax40db98 & 0xFFFF) == 0:
        return {"branch": "db98_zero_set_word6",
                "ret": ax40db98 & 0xFFFFFFFF, "ax": ax40db98 & 0xFFFF,
                "set_word6": True, "steps": steps + ["set_event_word6_1"]}
    steps += ["call40e098", "test_ax_je"]
    args = {"edx": (obj_ptr + 0x52) & 0xFFFFFFFF,
            "eax": (local_ptr + 4) & 0xFFFFFFFF,
            "ecx": field_5c & 0xFFFFFFFF, "ebx": field_78 & 0xFFFFFFFF}
    if (ax40e098 & 0xFFFF) == 0:
        return {"branch": "e098_zero_noset",
                "ret": ax40e098 & 0xFFFFFFFF, "ax": ax40e098 & 0xFFFF,
                "set_word6": False, "steps": steps, "call_args": args}
    return {"branch": "e098_nonzero_set_word6",
            "ret": ax40e098 & 0xFFFFFFFF, "ax": ax40e098 & 0xFFFF,
            "set_word6": True, "steps": steps + ["set_event_word6_1"],
            "call_args": args}


def _wake_case_call(word_edi4: int, word_edi6: int,
                      primary_steps: list, secondary: int) -> dict:
    """Shared skeleton wake cases 8/9 (slice 536):
    primary word[edi+4]==0 call block,
    secondary word[edi+6]==0 call,
    exit jmp 40c601 (cont set there)."""
    steps = ["cmp_word_edi4_zero"]
    if (word_edi4 & 0xFFFF) == 0:
        steps += primary_steps
    steps.append("cmp_word_edi6_zero")
    sec = None
    if (word_edi6 & 0xFFFF) == 0:
        steps.append("call_secondary")
        sec = secondary
    steps.append("jmp40c601")
    return {"steps": steps, "secondary_call": sec,
            "exit_target": 0x40C601}


def node_wake_case4_40c202(word_edi4: int, word_edi6: int,
                             edi8_val: int, ret_41ccac: int,
                             ret_41c9b4: int) -> dict:
    """Wake case4 @40c202 (slice 536):
    cmp word[edi+4],0 jne 40c236
    (@40c202-07); ==0: ebx=[edi+8]
    (@40c209); eax=ebx [esi+5c]=3
    (@40c20c-0e); call 41ccac
    (@40c215); [esi+4e]=eax
    (@40c21a); eax=ebx [esi+a8]=ebx
    (@40c21d-1f); call 41c9b4
    (@40c225); ebx=esi+52 edx=eax
    eax=ebx call 40f7d0 (@40c22a-31);
    cmp word[edi+6],0 jne 40c601
    (@40c236-3b); ==0: call 40cf1c
    (@40c24d) jmp 40c601 (@40c252)."""
    steps = ["cmp_word_edi4_zero"]
    stores = {}
    if (word_edi4 & 0xFFFF) == 0:
        steps += ["load_ebx_edi8", "set_field_5c_3", "call41ccac",
                  "store_field_4e", "store_field_a8", "call41c9b4",
                  "call40f7d0_copy"]
        stores = {"field_5c": 3, "field_4e": ret_41ccac & 0xFFFFFFFF,
                  "field_a8": edi8_val & 0xFFFFFFFF}
    steps.append("cmp_word_edi6_zero")
    sec = None
    if (word_edi6 & 0xFFFF) == 0:
        steps.append("call40cf1c")
        sec = 0x40CF1C
    steps.append("jmp40c601")
    return {"steps": steps, "stores": stores, "secondary_call": sec,
            "exit_target": 0x40C601}


def node_wake_case8_40c257(word_edi4: int, word_edi6: int) -> dict:
    """Wake case8 @40c257 (slice 536):
    cmp word[edi+4],0 jne 40c267
    (@40c257-5c); ==0: edx=edi eax=esi
    call 40ef74 (@40c25e-62); cmp
    word[edi+6],0 jne 40c601
    (@40c267-6c); ==0: call 40efd0
    (@40c27e) jmp 40c601 (@40c283)."""
    return _wake_case_call(word_edi4, word_edi6, ["call40ef74"], 0x40EFD0)


def node_wake_case9_40c288(word_edi4: int, word_edi6: int) -> dict:
    """Wake case9 @40c288 (slice 536):
    cmp word[edi+4],0 jne 40c298
    (@40c288-8d); ==0: edx=edi eax=esi
    call 40f1c0 (@40c28f-93); cmp
    word[edi+6],0 jne 40c601
    (@40c298-9d); ==0: call 40f20c
    (@40c2af) jmp 40c601 (@40c2b4)."""
    return _wake_case_call(word_edi4, word_edi6, ["call40f1c0"], 0x40F20C)


def node_wake_case6_gate1_40c2b9(ret416734: int) -> dict:
    """Wake case6 gate1 @40c2b9 (slice 537):
    eax=[esi] [ebp-0x10]=eax (@40c2b9-
    bb); call 416734 (@40c2be);
    test eax,eax jne
    40c2d2 (@40c2c3-c5); ==0:
    word[edi+6]=1 (@40c2c7) jmp
    40c608 (@40c2cd); !=0 proceed
    40c2d2: edx=saved+0x1b0 eax=ebp-2c
    call 40f698 (@40c2d2-de)."""
    steps = ["load_field_esi0_save_local10", "call416734", "test_eax_jne"]
    if (ret416734 & 0xFFFFFFFF) == 0:
        return {"branch": "field0_zero_set_event6_jmp40c608",
                "set_word6": True, "steps": steps + ["set_event_word6_1",
                                                      "jmp40c608"]}
    return {"branch": "field0_nonzero_call40f698",
            "set_word6": False,
            "steps": steps + ["call40f698_sum1b0"]}


def node_wake_case6_gate2_40c308(al404d38: int, ax410fe0: int) -> dict:
    """Wake case6 gate2 @40c308 (slice 537,
    head seam only — copy chain at
    40c324+ and tail past 40c369 NOT
    modelled here): lea eax,[ebp-28]
    call 404d38 (@40c308-0b); test
    al,0x5f jne 40c324 (@40c310-12);
    ==0 (masked): eax=[ebp-2c] edx=
    ebp-28 call 410fe0 (@40c317-1a);
    test ax,ax jne 40c369 (@40c31f-22);
    ax==0 fallthrough 40c324 copy
    chain (40fd70/40f7d0 @40c324-64)."""
    steps = ["call404d38", "test_al_5f"]
    if (al404d38 & 0x5F) != 0:
        return {"branch": "grid_nonzero_to_copychain40c324",
                "steps": steps + ["jne_taken"]}
    steps += ["call410fe0", "test_ax_jne"]
    if (ax410fe0 & 0xFFFF) != 0:
        return {"branch": "pathcheck_nonzero_to40c369", "steps": steps}
    return {"branch": "pathcheck_zero_to_copychain40c324",
            "steps": steps + ["fallthrough_copychain"]}


def node_wake_case13_40c3ab(word_edi4: int, word_edi6: int) -> dict:
    """Wake case13 @40c3ab (slice 538):
    cmp word[edi+4],0 jne 40c3bb
    (@40c3ab-b0); ==0: edx=edi eax=esi
    call 40d460 (@40c3b6); cmp
    word[edi+6],0 jne 40c601
    (@40c3bb-c0); ==0: call 40d4a8
    (@40c3d2) jmp 40c601 (@40c3d7)."""
    return _wake_case_call(word_edi4, word_edi6, ["call40d460"], 0x40D4A8)


def node_wake_case14_40c3dc(word_edi4: int) -> dict:
    """Wake case14 @40c3dc (slice 538):
    cmp word[edi+4],0 jne 40c3ec
    (@40c3dc-e1); ==0: edx=edi eax=esi
    call 40d1ac (@40c3e7); then
    UNCONDITIONAL (both paths):
    word[edi+6]=1 (@40c3ec) jmp
    40c608 (@40c3f2). No word6 gate."""
    steps = ["cmp_word_edi4_zero"]
    primary = None
    if (word_edi4 & 0xFFFF) == 0:
        steps.append("call40d1ac")
        primary = 0x40D1AC
    steps += ["set_event_word6_1", "jmp40c608"]
    return {"steps": steps, "primary_call": primary, "set_word6": True,
            "exit_target": 0x40C608}


def node_wake_case7_40c3f7(word_edi4: int, word_edi6: int) -> dict:
    """Wake case7 @40c3f7 (slice 538):
    cmp word[edi+4],0 jne 40c407
    (@40c3f7-fc); ==0: call 40d1e8
    (@40c402); cmp word[edi+6],0 jne
    40c601 (@40c407-0c); ==0: call
    40d308 (@40c41e) jmp 40c601."""
    return _wake_case_call(word_edi4, word_edi6, ["call40d1e8"], 0x40D308)


def node_wake_case15_40c428(word_edi4: int, word_edi6: int) -> dict:
    """Wake case15 @40c428 (slice 538):
    cmp word[edi+4],0 jne 40c438
    (@40c428-2d); ==0: call 40d388
    (@40c433); cmp word[edi+6],0 jne
    40c601 (@40c438-3d); ==0: call
    40d3d0 (@40c44f) jmp 40c601."""
    return _wake_case_call(word_edi4, word_edi6, ["call40d388"], 0x40D3D0)


def node_wake_case11_40c459(word_esi6a: int, edi8_val: int,
                               esi0_val: int, esi_ptr: int) -> dict:
    """Wake case11 @40c459 (slice 539):
    cmp word[esi+6a],0 jne 40c473
    (@40c459-5e — DST field, not edi);
    ==0: push 0 edx=0xf ebx=[edi+8]
    eax=[esi] ecx=0 call 434900
    (@40c460-6e); then ALWAYS:
    push 0 ecx=40e834 ebx=3 push edi
    edx=esi+c0 eax=[esi] call 40e4d4
    (@40c473-88, wake_chain s535);
    [ebp-1c]=40ca20 (@40c48d) jmp
    40c608 (@40c494)."""
    steps = ["cmp_word_esi6a_zero"]
    primary = None
    if (word_esi6a & 0xFFFF) == 0:
        steps.append("call434900_kind0f")
        primary = {"edx": 0xF, "ebx": edi8_val & 0xFFFFFFFF,
                   "eax": esi0_val & 0xFFFFFFFF, "ecx": 0, "pushed": 0}
    steps.append("call40e4d4_chain")
    return {"steps": steps, "primary_args": primary,
            "chain_args": {"ecx": 0x40E834, "ebx": 3,
                           "edx": (esi_ptr + 0xC0) & 0xFFFFFFFF,
                           "eax": esi0_val & 0xFFFFFFFF},
            "exit_cont_local": 0x40CA20, "exit_target": 0x40C608}


def node_wake_case12_40c499(word_edi4: int, word_edi6: int,
                              esi_ptr: int, local34_val: int,
                              ret_40d580: int) -> dict:
    """Wake case12 @40c499 (slice 539):
    cmp word[edi+4],0 jne 40c4c7
    (@40c499-9e); ==0: word[esi+4c]=1
    (@40c4a0) ebx=esi+b0 eax=[ebp-34]
    edx=esi+52 [esi+4e]=eax (@40c4a6-
    b2) eax=ebp-34 call 40d580
    (@40c4b8); test eax jne 40c4c7
    (@40c4bd-bf); ==0: word[edi+6]=1
    (@40c4c1); cmp word[edi+6],0 jne
    40c601 (@40c4c7-cc); ==0: call
    40d738 (@40c4de) jmp 40c601."""
    steps = ["cmp_word_edi4_zero"]
    stores = {}
    set6 = False
    if (word_edi4 & 0xFFFF) == 0:
        steps += ["set_word_4c_1", "store_field_4e_local34",
                  "call40d580", "test_eax_jne"]
        stores = {"word_4c": 1, "field_4e": local34_val & 0xFFFFFFFF}
        if (ret_40d580 & 0xFFFFFFFF) == 0:
            steps.append("set_event_word6_1")
            set6 = True
    steps.append("cmp_word_edi6_zero")
    sec = None
    if (word_edi6 & 0xFFFF) == 0:
        steps.append("call40d738")
        sec = 0x40D738
    steps.append("jmp40c601")
    return {"steps": steps, "stores": stores, "set_word6": set6,
            "primary_args": {"ebx": (esi_ptr + 0xB0) & 0xFFFFFFFF,
                             "edx": (esi_ptr + 0x52) & 0xFFFFFFFF}
            if stores else None,
            "secondary_call": sec, "exit_target": 0x40C601}


def node_wake_case16_40c4e8(word_edi4: int, word_edi6: int,
                              edi8_val: int, ret_41672c: int,
                              ret_415978: int) -> dict:
    """Wake case16 @40c4e8 (slice 539):
    cmp word[edi+4],0 jne 40c51c
    (@40c4e8-ed); ==0: edx=[edi+8]
    ebx=esi+52 eax=edx [esi+5c]=1
    (@40c4ef-f7); call 41672c
    (@40c4fe); [esi+4e]=eax (@40c503);
    eax=edx [esi+a8]=edx (@40c506-08);
    call 415978 (@40c50e); edx=eax
    eax=ebx call 40f7d0 (@40c513-17);
    cmp word[edi+6],0 jne 40c601
    (@40c51c-21); ==0: call 40d0b4
    (@40c533) jmp 40c601."""
    steps = ["cmp_word_edi4_zero"]
    stores = {}
    if (word_edi4 & 0xFFFF) == 0:
        steps += ["load_edx_edi8", "set_field_5c_1", "call41672c",
                  "store_field_4e", "store_field_a8", "call415978",
                  "call40f7d0_copy"]
        stores = {"field_5c": 1, "field_4e": ret_41672c & 0xFFFFFFFF,
                  "field_a8": edi8_val & 0xFFFFFFFF}
    steps.append("cmp_word_edi6_zero")
    sec = None
    if (word_edi6 & 0xFFFF) == 0:
        steps.append("call40d0b4")
        sec = 0x40D0B4
    steps.append("jmp40c601")
    return {"steps": steps, "stores": stores, "secondary_call": sec,
            "exit_target": 0x40C601}


def node_wake_case17_40c53d(ret416a58: int, ax40fd70: int,
                               word_esi6a: int, esi0_val: int,
                               esi_ptr: int, local24_val: int) -> dict:
    """Wake case17 @40c53d (slice 540):
    eax=[esi] call 416a58 (@40c53d-3f);
    test eax jne 40c553 (@40c544-46);
    ==0: word[edi+6]=1 (@40c548) jmp
    40c608 (@40c54e); !=0: edx=ebp-18
    eax=[eax+4] call 4466cc (@40c553-
    59); edx=ebp-24 eax=ebp-18 call
    40519c (@40c55e-64); ecx=5f push
    ebp-24 edx=2 eax=[[esi]+1b0] call
    40fd70 (@40c569-82); test ax jne
    40c59c (@40c587-8a); ==0: edx=
    [esi]+1b4 eax=ebp-24 call 40f7d0
    (@40c58c-97); cmp word[esi+6a],0
    jne 40c5b6 (@40c59c-a1); ==0:
    push 0 ebx=[ebp-24] edx=0xd
    eax=[esi] ecx=0 call 434900
    (@40c5a3-b1); ALWAYS chain
    40e4d4 ecx=40e834 ebx=3 (@40c5b6-
    cb); cont=40ca20 jmp 40c608."""
    steps = ["call416a58_deref", "test_eax_jne"]
    if (ret416a58 & 0xFFFFFFFF) == 0:
        return {"branch": "a58_zero_set6_jmp40c608", "set_word6": True,
                "steps": steps + ["set_event_word6_1", "jmp40c608"],
                "kind0d_args": None, "chain_args": None,
                "exit_cont_local": None, "exit_target": 0x40C608}
    steps += ["call4466cc_deref4", "call40519c", "call40fd70_mask5f",
              "test_ax_jne"]
    if (ax40fd70 & 0xFFFF) == 0:
        steps.append("call40f7d0_copy_1b4")
    steps.append("cmp_word_esi6a_zero")
    kind0d = None
    if (word_esi6a & 0xFFFF) == 0:
        steps.append("call434900_kind0d")
        kind0d = {"edx": 0xD, "ebx": local24_val & 0xFFFFFFFF,
                  "eax": esi0_val & 0xFFFFFFFF, "ecx": 0, "pushed": 0}
    steps.append("call40e4d4_chain")
    return {"branch": "chain_exit40c608", "set_word6": False,
            "steps": steps, "kind0d_args": kind0d,
            "chain_args": {"ecx": 0x40E834, "ebx": 3,
                           "edx": (esi_ptr + 0xC0) & 0xFFFFFFFF,
                           "eax": esi0_val & 0xFFFFFFFF},
            "exit_cont_local": 0x40CA20, "exit_target": 0x40C608}


def node_wake_case18_40c5d9(word_edi4: int, word_edi6: int) -> dict:
    """Wake case18 @40c5d9 (slice 540):
    cmp word[edi+4],0 jne 40c5e9
    (@40c5d9-de); ==0: edx=edi eax=esi
    call 40d7a0 (@40c5e4); cmp
    word[edi+6],0 jne 40c601
    (@40c5e9-ee); ==0: call 40d8e4
    (@40c5fc) jmp 40c601 via fall
    into 40c601 cont set."""
    return _wake_case_call(word_edi4, word_edi6, ["call40d7a0"], 0x40D8E4)


def node_wake_tail_40c608(word_edi6: int) -> dict:
    """Wake common tail @40c608 (slice 540;
    40c601 prefix sets [ebp-1c]=40c958):
    dx=word[edi+6] (@40c608); word[edi
    +4]=1 UNCONDITIONALLY (@40c60c);
    test dx,dx je 40c65c (@40c612-15);
    dx!=0: ebx=esi+4 edx=edi
    word[esi+66]=0 (@40c61c) eax=ebx
    word[esi+6a]=0 (@40c624) call
    44e804 (@40c62a); eax=[esi] call
    42f030 (@40c631); eax=ebx call
    44e708 (@40c638) test... (continues
    past 40c63f, head only here)."""
    steps = ["load_dx_word6", "set_word_edi4_1"]
    if (word_edi6 & 0xFFFF) == 0:
        return {"branch": "word6_zero_exit40c65c",
                "steps": steps + ["test_dx_je"],
                "cleared_words": [], "set_word4": True}
    return {"branch": "word6_nonzero_clear_notify_count",
            "steps": steps + ["test_dx_jne", "clear_word_66",
                              "clear_word_6a", "call44e804",
                              "notify42f030", "call44e708_count"],
            "cleared_words": [0x66, 0x6A], "set_word4": True}


def crewcharges_case_42cb90(word0: int):
    """vehCrewWeapCharges case (slice 325): ax =
    word[block] (@0x42cb9f); cmp $3 jb default
    (@0x42cba6-42cbaa), jbe ==3 (@0x42cbb0),
    cmp $4 jne default (@0x42cbb2-42cbb6).
    Returns 3/4 or None (-> xor edi/local=0
    @0x42cd13-42cd15)."""
    w = word0 & 0xFFFF
    return w if w in (3, 4) else None


def crewcharges_outcome_42cb90(word0: int,
                               g_460ca0: int,
                               g_417540: int,
                               unit_416734: int,
                               word48: int) -> dict:
    """vehCrewWeapCharges outcome (slice 325):
    local [esp+0x24]=1 (@0x42cb9a-42cba2);
    case3: [0x460ca0]==-1 -> ret0 direct xor
    (@0x42cbcb-42cbeb jmp 0x42cd1d); FUN_417540
    ([460ca0],sar16([460ca2]))==0 -> ret0;
    unit FUN_416734==0 -> ret1 (@0x42cbf2-
    42cbfb je 0x42cd19); FUN_41d084 word48
    signed <=0 -> ret1 (@0x42cc01-42cc0c jle);
    else ret1. Case4 font ret1; None ret0."""
    c = crewcharges_case_42cb90(word0)
    if c is None:
        return {"case": None, "ret": 0}
    if c == 3:
        if (g_460ca0 & 0xFFFFFFFF) == 0xFFFFFFFF:
            return {"case": 3, "ret": 0}
        if (g_417540 & 0xFFFFFFFF) == 0:
            return {"case": 3, "ret": 0}
    return {"case": c, "ret": 1}


def crewcharges_quotients_42cb90(max_41d058: int,
                                 charge_41d080: int,
                                 word48: int) -> tuple:
    """vehCrewWeapCharges quotients (slice 325):
    esi=FUN_41d084 word48 zeroext (@0x42cc01-
    42cc08); eax=FUN_41d058 sar31/idiv esi push
    (@0x42cc12-42cc20); eax=FUN_41d080 sar31/
    idiv esi push (@0x42cc21-42cc2f); then
    FUN_44de30(fmt 0x45c700) format (@0x42cc30-
    42cc3e). Returns (qa_max, qb_charge) trunc."""
    def _tdiv(a, b):
        q = abs(a) // abs(b)
        return -q if (a < 0) != (b < 0) else q
    esi = word48 & 0xFFFF
    return (_tdiv(_s32(max_41d058 & 0xFFFFFFFF), esi),
            _tdiv(_s32(charge_41d080 & 0xFFFFFFFF), esi))


def crewcharges_center_42cb90(v_44857c: int,
                              w_449a00: int) -> int:
    """vehCrewWeapCharges center (slice 325):
    edx=movswl ax FUN_449a00 result (@0x42cc54-
    42cc59); eax=FUN_44857c(obj) (@0x42cc5c-
    42cc5e); eax-=edx; sar31/sub/sar1 halve
    (@0x42cc63-42cc6c) trunc; push + FUN_449810
    (@0x42cc6e-42cc6f). Returns halved diff."""
    diff = _s32(v_44857c & 0xFFFFFFFF) - _s16(w_449a00 & 0xFFFF)
    return (diff - (-1 if diff < 0 else 0)) >> 1


def crewcharges_pct_42cb90(v32: int, word48: int,
                           esp16_dword: int) -> tuple:
    """vehCrewWeapCharges percent (slice 325):
    v=FUN_41d080 again (@0x42cc77-42cc83 idiv
    esi remainder edx->ecx @0x42cc85); r==0 ->
    ecx=esi (@0x42cc87-42cc8b); edx=sar16(
    [esp+0x16]) imul ecx (@0x42cc8d-42cc94);
    idiv ebp(=esi) (@0x42cc97-42cc9c) -> pct.
    Same remainder-mult form as slice-320.
    Returns (pct, mult_used)."""
    pct, _rem, mult = recharge_pct_42d310(v32, word48,
                                          esp16_dword)
    return (pct, mult)


def crewcharges_rects_42cb90(pct: int,
                             esp18_dword: int) -> dict:
    """vehCrewWeapCharges bar rects (slice 325):
    ebx=sar16([esp+0x18])-2 (@0x42cc9e-42cca5);
    pack2(esp+0x20, bx, dx=0) (@0x42ccaa-42ccb0)
    -> rect20 w0=0,w2=bx; pack2(esp+0x1c, bx
    reloaded-2, dx=pct) (@0x42ccb5-42ccc5) ->
    rect1c w0=pct,w2=bx. pct!=0: FUN_448aa4
    both (ebx=0x5d), between: word[esp+0x22]--
    and word[esp+0x1e]-- (@0x42cce0-42cd01),
    FUN_448aa4 again. Returns rects + dec w2."""
    w = (_sar16_hi(esp18_dword) - 2) & 0xFFFF
    return {"rect20": (0, w), "rect1c": (pct & 0xFFFF, w),
            "dec_w2": (w - 1) & 0xFFFF}


def recharge_case_42d310(word0: int):
    """vehWeapRecharge case (slice 320): ax =
    word[block] (@0x42d31f); cmp $4 jb/jbe
    (@0x42d326-42d32c), cmp $5 je (@0x42d32e-
    42d332), cmp $3 je (@0x42d339-42d33d).
    Returns 3/4/5 or None (-> ecx=0 ret0
    @0x42d42f local)."""
    w = word0 & 0xFFFF
    return w if w in (3, 4, 5) else None


def recharge_global_store_42d310(case, cbmp_result: int,
                                 global_466404: int) -> int:
    """vehWeapRecharge global (slice 320):
    case4 cbmp FUN_440db8([0x4635ec],0x2bf6) ->
    [0x466404] (@0x42d344-42d353); case5:
    [0x466404]!=0 -> FUN_4411c4 + :=0
    (@0x42d35d-42d374), ==0 unchanged; else
    unchanged. Cf. slice-316 loads."""
    g = global_466404 & 0xFFFFFFFF
    if case == 4:
        return cbmp_result & 0xFFFFFFFF
    if case == 5 and g != 0:
        return 0
    return g


def recharge_outcome_42d310(word0: int,
                            sel_460ca8: int,
                            lookup_ptr: int,
                            word48: int) -> dict:
    """vehWeapRecharge outcome (slice 320):
    local [esp+0xc]=1 ret; case3: sel==-1 ->
    ret0 direct (@0x42d37f-42d397 jmp 0x42d439
    eax=0... xor eax), lookup==0 -> ret0,
    FUN_41d084 word48zeroext==0 -> ret0
    (@0x42d39e-42d3ab), else ret1; cases4/5
    ret1; None ret0 (@0x42d42f-42d431)."""
    c = recharge_case_42d310(word0)
    if c is None:
        return {"case": None, "ret": 0}
    if c == 3:
        if (sel_460ca8 & 0xFFFFFFFF) == 0xFFFFFFFF:
            return {"case": 3, "ret": 0}
        if (lookup_ptr & 0xFFFFFFFF) == 0:
            return {"case": 3, "ret": 0}
        if (word48 & 0xFFFF) == 0:
            return {"case": 3, "ret": 0}
    return {"case": c, "ret": 1}


def recharge_pct_42d310(v32: int, word48: int,
                        esp4_dword: int) -> tuple:
    """vehWeapRecharge case3 percent (slice 320):
    edi=ebp=FUN_41d084 zeroext word48
    (@0x42d39e-42d3a5); v=FUN_41d080 [unit+0x32]
    (@0x42d3c1-42d3c3); edx=v sar31 idiv edi
    (@0x42d3c8-42d3cd) remainder r in edx;
    r==0 -> edx=edi else keep r (@0x42d3cf-
    42d3d3); ebx=sar16(dword[esp+4])
    (@0x42d3d5-42d3d9); edx*=ebx imul
    (@0x42d3dc); idiv ebp (@0x42d3e4) ->
    ecx=pct; rem=ebx-pct (@0x42d3e6-42d3e8).
    Caller gates edi==0 (ret0). Returns
    (pct, rem, mult_used)."""
    def _tdiv(a, b):
        q = abs(a) // abs(b)
        return -q if (a < 0) != (b < 0) else q
    edi = word48 & 0xFFFF
    v = _s32(v32 & 0xFFFFFFFF)
    r = v - _tdiv(v, edi) * edi
    mult = edi if r == 0 else r
    ebx = _sar16_hi(esp4_dword)
    pct = _tdiv(_s32((mult * ebx) & 0xFFFFFFFF), edi)
    return (pct, ebx - pct, mult)


def help_case_431868(word0: int):
    """vehHelp case (slice 319): ax=word-3
    (@0x431870-431876); cmp $3 ja ret0
    (@0x43187b-43187f unsigned ax); jmp *JT
    @0x431858 (@0x43188a): words 3..6 ->
    3 draw 4318fb, 4 metrics 431892, 5 clear
    4318e8, 6 arm 431912. Returns label/None."""
    idx = ((word0 & 0xFFFF) - 3) & 0xFFFF
    if idx > 3:
        return None
    return ("draw_4318fb", "metrics_431892",
            "clear_4318e8", "arm_431912")[idx]


def help_ret_431868(word0: int) -> int:
    """vehHelp return (slice 319): ecx=1
    (@0x431876); ja xor ecx ret0 @0x431931;
    all cases ret ecx=1 (incl arm already-set
    @0x431933). Returns 0 if None else 1."""
    return 0 if help_case_431868(word0) is None else 1


def help_metrics_431868(v_448574: int,
                        w1_4499d0: int,
                        w2_4499d0: int) -> dict:
    """vehHelp case4 metrics (slice 319):
    FUN_4498ec(0x3aa2) (@0x431892-431897);
    esi=movswl FUN_4499d0(0x41) (@0x43189c-
    4318a6); q=trunc(FUN_448574(obj)/esi)
    sar31/idiv (@0x4318a9-4318b5) ->
    [0x46634c]; edx=movswl FUN_4499d0(0x41)
    (@0x4318bc-4318c6); eax=q*edx (@0x4318c9-
    4318ce) -> [0x466358]; word[0x4664a8]=0
    (@0x4318d1-4318d3 esi xor). Cf. slice-315
    goaldisp_case4 (font 0x3aa6)."""
    esi = _s16(w1_4499d0 & 0xFFFF)
    v = _s32(v_448574 & 0xFFFFFFFF)
    q = abs(v) // abs(esi)
    if (v < 0) != (esi < 0):
        q = -q
    prod = _s16(w2_4499d0 & 0xFFFF) * q
    return {"g46634c": q & 0xFFFFFFFF,
            "g466358": prod & 0xFFFFFFFF,
            "word4664a8": 0}


def help_arm_431868(word_4664a8: int) -> str:
    """vehHelp case6 arm (slice 319): cmpw $0,
    [0x4664a8] jne ret1 (@0x431912-43191a);
    word[0x4664a8]=cx(1) (@0x43191c); FUN_
    43193c (@0x431923); ret1."""
    return ("ret1_already" if (word_4664a8 & 0xFFFF) != 0
            else "store1_call_43193c_ret1")


def range_case_42ceec(word0: int):
    """vehWeapRange case (slice 323): ax =
    word[block] (@0x42cef8); cmp $4 jb/jbe
    (@0x42cf00-42cf06), cmp $5 je (@0x42cf08-
    42cf0c), cmp $3 je (@0x42cf13-42cf17).
    Returns 3/4/5 or None (-> xor edi ret0
    @0x42d1a8)."""
    w = word0 & 0xFFFF
    return w if w in (3, 4, 5) else None


def range_outcome_42ceec(word0: int,
                         sel_460ca8: int,
                         lookup_ptr: int) -> dict:
    """vehWeapRange outcome (slice 323): edi=1
    (@0x42cefb); case3: sel==-1 -> ret0 direct
    (@0x42cf7c-42cf94 jmp 0x42d1ac eax=0... xor
    eax @0x42cf94 then jmp 42d1ac epilogue pops
    ret eax), lookup FUN_41f064==0 -> ret0;
    cases4/5 ret1; None ret0."""
    c = range_case_42ceec(word0)
    if c is None:
        return {"case": None, "ret": 0}
    if c == 3:
        if (sel_460ca8 & 0xFFFFFFFF) == 0xFFFFFFFF:
            return {"case": 3, "ret": 0}
        if (lookup_ptr & 0xFFFFFFFF) == 0:
            return {"case": 3, "ret": 0}
    return {"case": c, "ret": 1}


def range_loads_42ceec(cbmp_2bc2: int,
                        cbmp_2bc3: int) -> dict:
    """vehWeapRange case4 loads (slice 323):
    cbmp FUN_440db8(0x2bc2) -> [0x4663fc]
    (@0x42cf1e-42cf32), cbmp 0x2bc3 ->
    [0x4663f8] (@0x42cf2d-42cf41); FUN_4498ec
    (0x3aa2) font (@0x42cf46-42cf4b). Returns
    stores (font seam)."""
    return {0x4663FC: cbmp_2bc2 & 0xFFFFFFFF,
            0x4663F8: cbmp_2bc3 & 0xFFFFFFFF}


def range_cleanup_42ceec() -> dict:
    """vehWeapRange case5 cleanup (slice 323):
    FUN_4411c4([0x4663fc]) + :=0 (@0x42cf55-
    42cf66), FUN_4411c4([0x4663f8]) + :=0
    (@0x42cf61-42cf71) — unconditional, no zero
    test. Returns release/zero order."""
    return {"released_4411c4": [0x4663FC, 0x4663F8],
            "zeroed": [0x4663FC, 0x4663F8]}


def range_scale_42ceec(v_41d0d8: int,
                       snap170: int,
                       snap172: int) -> tuple:
    """vehWeapRange scale (slice 323): q =
    unsigned div(FUN_41d0d8(),10) (@0x42cfa9-
    42cfb7 div %ebx edx=0); q>9 -> ecx=9 else
    ecx=q recomputed (@0x42cfb9-42cfd0 cmp $9
    jbe); qx=trunc(sar16(snap170)/10) idiv
    (@0x42cfe3-42cff7); prod=movswl(qx*ecx)
    (@0x42cffc-42d00a); pack FUN_44b0b0 dx=0,
    bx=prod, cx=sar16(snap172), stack=movswl qx
    (@0x42cff9-42d018). Returns (clamped_q,
    pack_words (0,prod_lo,sar172_lo,qx_lo))."""
    q = (v_41d0d8 & 0xFFFFFFFF) // 10
    clamped = 9 if q > 9 else q
    s170 = _sar16_hi(snap170)
    qx = abs(s170) // 10
    if s170 < 0:
        qx = -qx
    prod = _s16((qx * clamped) & 0xFFFF)
    return (clamped, (0, prod & 0xFFFF,
                      _sar16_hi(snap172) & 0xFFFF,
                      qx & 0xFFFF))


def range_branch_42ceec(g_41cf6c: int,
                        g_41cf9c: int,
                        g_41cfd0: int,
                        g_41cfe4: int,
                        ptr_41cdd8: int) -> str:
    """vehWeapRange case3 branch (slice 323):
    FUN_41cf6c ax!=0 -> path1 [0x4663fc]
    (@0x42cf9b-42cfa3 je path2); FUN_41cf9c
    ax!=0 -> path2 [0x4663f8] (@0x42d042-
    42d04c je next); FUN_41cfd0 ax!=0 -> text
    FUN_402f98/FUN_43af40 (@0x42d0eb-42d14d);
    FUN_41cfe4 ax==0 -> ret1_none (@0x42d15f-
    42d169 je 0x42d1aa); FUN_41cdd8 ptr==0 ->
    ret1_none2 (@0x42d16b-42d176 je); else
    text FUN_43af40 direct (@0x42d178-42d196)."""
    if (g_41cf6c & 0xFFFF) != 0:
        return "path1_4663fc"
    if (g_41cf9c & 0xFFFF) != 0:
        return "path2_4663f8"
    if (g_41cfd0 & 0xFFFF) != 0:
        return "text_402f98"
    if (g_41cfe4 & 0xFFFF) == 0:
        return "ret1_none"
    if (ptr_41cdd8 & 0xFFFFFFFF) == 0:
        return "ret1_none2"
    return "text_direct"


def weapphoto_case_42cd54(word0: int):
    """vehWeapPhoto case (slice 324): cx =
    word[block] (@0x42cd64); ==5 or ==4 ->
    early xor ret0 (@0x42cd6b-42cd77). Else
    sel/gates, then ax=word-3 cmp $0xa ja ret0
    (@0x42cda0-42cdaa unsigned); JT @0x42cd28
    (@0x42cdb5): words 3..13 -> 3 photo
    42cdbd, 4-8 ret0 42ced8, 9 42ce60, 10/11
    ret0, 12 call 41ef50 42ceb2, 13 call
    41ef70 42cec5. Returns label/early/None."""
    w = word0 & 0xFFFF
    if w in (4, 5):
        return "early_ret0"
    idx = (w - 3) & 0xFFFF
    if idx > 10:
        return None
    return ("photo_42cdbd", "ret0", "ret0", "ret0",
            "ret0", "ret0", "case9_42ce60", "ret0",
            "ret0", "call_41ef50", "call_41ef70")[idx]


def weapphoto_outcome_42cd54(word0: int,
                             sel_460ca8: int,
                             lookup_ptr: int) -> dict:
    """vehWeapPhoto outcome (slice 324): local
    [esp+0x18]=1 (@0x42cd5f-42cd67); early
    xor eax ret0 (@0x42cd77); sel [0x460ca8]
    ==-1 -> ret0 (@0x42cd7e-42cd87 je 0x42cd96);
    FUN_41f064 lookup==0 -> ret0 (@0x42cd89-
    42cd94); JT ret0 cases set local:=0
    (@0x42ced8-42ceda); others ret local=1."""
    c = weapphoto_case_42cd54(word0)
    if c == "early_ret0" or c is None or c == "ret0":
        return {"case": c, "ret": 0}
    if (sel_460ca8 & 0xFFFFFFFF) == 0xFFFFFFFF:
        return {"case": c, "ret": 0}
    if (lookup_ptr & 0xFFFFFFFF) == 0:
        return {"case": c, "ret": 0}
    return {"case": c, "ret": 1}


def _halve_trunc(v: int) -> int:
    """sar31-adjust halve (@0x42ce15-42ce1a
    pattern): trunc divide by 2 toward zero."""
    return (v - (-1 if v < 0 else 0)) >> 1


def weapphoto_center_42cd54(snap_c: int, snap_4: int,
                            snap_a: int, snap_2: int) -> tuple:
    """vehWeapPhoto pack center (slice 324):
    ebx=halve(sar16([esp+0xc])-sar16([esp+4]))
    (@0x42ce03-42ce20); edx=halve(sar16([esp+
    0xa])-sar16([esp+2])) (@0x42ce1c-42ce37);
    pack2 FUN_44add0 out esp+0x10 dx,ecx=1,
    bx (@0x42ce39-42ce42; writes w0=dx,w2=bx).
    Returns (word0, word2) stored words."""
    bx = _halve_trunc(_sar16_hi(snap_c) - _sar16_hi(snap_4))
    dx = _halve_trunc(_sar16_hi(snap_a) - _sar16_hi(snap_2))
    return (dx & 0xFFFF, bx & 0xFFFF)


def weapphoto_word3_gates_42cd54(g_41c5f0: int,
                                 g_41cca8: int,
                                 g_416724: int) -> str:
    """vehWeapPhoto word3 gates (slice 324):
    edi=FUN_41c5f0(unit) ==0 -> ret local
    (@0x42cdbd-42cdc8 je 0x42cede); FUN_41cca8
    ==0 -> pack only (@0x42cdce-42cdd7 je
    0x42cded); FUN_416724==0 -> pack only
    (@0x42cdd9-42cde0 je); else FUN_448614
    predraw (@0x42cde2-42cde8) then pack."""
    if (g_41c5f0 & 0xFFFFFFFF) == 0:
        return "ret1_nophoto"
    if (g_41cca8 & 0xFFFFFFFF) == 0:
        return "pack_only"
    if (g_416724 & 0xFFFFFFFF) == 0:
        return "pack_only"
    return "predraw_pack"


def weapphoto_word9_42cd54(block10_byte: int,
                           g_41cca8: int) -> str:
    """vehWeapPhoto word9 (slice 324): testb $1,
    block+0x10 (@0x42ce60-42ce64 je alt); set ->
    FUN_41c9b4/40511c/405550 draw (@0x42ce66-
    42ce7e) ret local; clear -> FUN_41cca8==0
    ret local (@0x42ce8f-42ce98 je 0x42cede),
    !=0 -> FUN_42a868(edx=1) ret local
    (@0x42ce9a-42cea1)."""
    if (block10_byte & 1) != 0:
        return "draw_405550"
    if (g_41cca8 & 0xFFFFFFFF) == 0:
        return "ret1"
    return "call_42a868_ret1"


def showweap_case_430dc4(word0: int):
    """vehShowWeap case (slice 322): ax =
    word[block]-3 (@0x430dc9-430dcc); cmp $6 ja
    ret0 (@0x430dd4-430dd8 unsigned); JT
    @0x430da8 (@0x430de3): words 3..9 -> 3 draw
    430e28, 4 load 430deb, 5 clean 430e09,
    6/7/8 ret0 430e77, 9 toggle 430e4d."""
    idx = ((word0 & 0xFFFF) - 3) & 0xFFFF
    if idx > 6:
        return None
    return ("draw_430e28", "load_430deb",
            "clean_430e09", "ret0", "ret0",
            "ret0", "toggle_430e4d")[idx]


def showweap_ret_430dc4(word0: int) -> int:
    """vehShowWeap return (slice 322): esi=1
    (@0x430dcf); ret0 xor esi @0x430e77; draw
    gates je ret1 @0x430e79 (@0x430e2f/430e3a)
    via esi; others ret1."""
    c = showweap_case_430dc4(word0)
    return 0 if (c is None or c == "ret0") else 1


def showweap_draw_gate_430dc4(byte_4657a9: int,
                              gate_44858c: int) -> str:
    """vehShowWeap word3 gate (slice 322):
    cmpb $0,[0x4657a9] je ret1 (@0x430e28-
    430e2f je 0x430e79); FUN_44858c(obj)==0 ->
    ret1 (@0x430e31-430e3a je); else FUN_448614
    zeroed args (@0x430e3c-430e42) ret1."""
    if (byte_4657a9 & 0xFF) == 0:
        return "ret1_nobyte"
    if (gate_44858c & 0xFFFFFFFF) == 0:
        return "ret1_nogate"
    return "draw_448614_ret1"


def showweap_clean_gate_430dc4(gate_44858c: int) -> str:
    """vehShowWeap word5 gate (slice 322):
    FUN_44858c(obj)==0 -> ret1 (@0x430e09-
    430e12 je 0x430e79); else FUN_4411c4(gate
    result) (@0x430e14), FUN_448584(obj,0)
    (@0x430e19-430e1d) ret1."""
    if (gate_44858c & 0xFFFFFFFF) == 0:
        return "ret1"
    return "release_clear_ret1"


def showweap_toggle_430dc4(byte_4657a9: int) -> dict:
    """vehShowWeap word9 toggle (slice 322):
    ah=byte[0x4657a9]^1 stored (@0x430e4d-
    430e56); xor ZF (new==0) -> FUN_41efdc
    (@0x430e5c je 0x430e65) else FUN_41ef90
    (@0x430e5e); FUN_447e64(obj) (@0x430e6a-
    430e6c); ret1. Returns {new_byte, call}."""
    new = ((byte_4657a9 & 0xFF) ^ 1) & 0xFF
    return {"new_byte": new,
            "call": "41efdc" if new == 0 else "41ef90"}


def subtitle_case_430e9c(word0: int):
    """vehSubtitle case (slice 321): ax =
    word[block]-3 (@0x430ea1-430ea4); cmp $6 ja
    ret0 (@0x430eac-430eb0 unsigned); JT
    @0x430e80 (@0x430ebb): words 3..9 -> 3 draw
    430f00, 4 load 430ec3, 5 clean 430ee1,
    6/7/8 ret0 430f39, 9 toggle 430f25."""
    idx = ((word0 & 0xFFFF) - 3) & 0xFFFF
    if idx > 6:
        return None
    return ("draw_430f00", "load_430ec3",
            "clean_430ee1", "ret0", "ret0",
            "ret0", "toggle_430f25")[idx]


def subtitle_ret_430e9c(word0: int) -> int:
    """vehSubtitle return (slice 321): esi=1
    (@0x430ea7); ret0 cases xor esi @0x430f39;
    draw byte0/gate0 -> ret1 via 0x430f3b
    (@0x430f07/430f12 je); all else ret1."""
    c = subtitle_case_430e9c(word0)
    return 0 if (c is None or c == "ret0") else 1


def subtitle_draw_gate_430e9c(byte_4657aa: int,
                              gate_44858c: int) -> str:
    """vehSubtitle word3 gate (slice 321):
    cmpb $0,[0x4657aa] je ret1 (@0x430f00-
    430f07); FUN_44858c(obj)==0 -> ret1
    (@0x430f0b-430f12 je 0x430f3b); else
    FUN_448614(0,0,0...) (@0x430f14-430f1a)
    ret1."""
    if (byte_4657aa & 0xFF) == 0:
        return "ret1_nobyte"
    if (gate_44858c & 0xFFFFFFFF) == 0:
        return "ret1_nogate"
    return "draw_448614_ret1"


def subtitle_clean_gate_430e9c(gate_44858c: int) -> str:
    """vehSubtitle word5 gate (slice 321):
    FUN_44858c(obj)==0 -> ret1 (@0x430ee1-
    430eea je 0x430f3b); else FUN_4411c4(gate
    result eax) (@0x430eec), FUN_448584(obj,0)
    (@0x430ef1-430ef5) ret1."""
    if (gate_44858c & 0xFFFFFFFF) == 0:
        return "ret1"
    return "release_clear_ret1"


def subtitle_toggle_430e9c(byte_4657aa: int) -> int:
    """vehSubtitle word9 toggle (slice 321):
    xorb $1,[0x4657aa] (@0x430f25); FUN_447e64
    (obj) (@0x430f2c-430f2e); ret1."""
    return ((byte_4657aa & 0xFF) ^ 1) & 0xFF


def multiplayer_outcome_4316d4(word0: int,
                                tabbutton_ret: int) -> dict:
    """vehMultiplayer outcome (slice 318):
    cmpw $3,(%edx) (@0x4316d8-4316dc jne tail);
    ==3: FUN_448530(obj,esp) pack (@0x4316de-
    4316e2), edx=FUN_432e54(rect eax)
    (@0x4316e7-4316ec), FUN_448a2c(esp,edx)
    (@0x4316ee-4316f0), ret 1 (@0x4316f5);
    else tailcall FUN_42d6e0 tabbutton with
    original eax/edx (@0x4316ff). Returns
    {branch, ret} (tabbutton_ret seam)."""
    if (word0 & 0xFFFF) == 3:
        return {"branch": "draw_432e54", "ret": 1}
    return {"branch": "tail_tabbutton",
            "ret": tabbutton_ret & 0xFFFFFFFF}


def mp_color_432e54(state_ptr: int,
                    field118: int) -> int:
    """FUN_432e54 color select (slice 318):
    FUN_432b8c result eax==0 -> ret 0
    (@0x432e59-432e62, after FUN_44c924);
    eax=dword[state+0x118] cmp $4 ja 0x85
    (@0x432e63-432e6c unsigned); JT @0x432e40
    idx0->0x2c (@0x432e76), 1->0x41
    (@0x432e88), 2->0x50 (@0x432e7c), 3->0x62
    (@0x432e82), 4->0x85 (@0x432e8e, also ja
    target). Returns color id."""
    if (state_ptr & 0xFFFFFFFF) == 0:
        return 0
    f = field118 & 0xFFFFFFFF
    if f > 4:
        return 0x85
    return (0x2C, 0x41, 0x50, 0x62, 0x85)[f]


def objphoto_outcome_431634(word0: int,
                            sel_460cac: int,
                            gate_4269ac: int,
                            ax_426af0: int,
                            block10_byte: int) -> dict:
    """vehObjPhoto outcome (slice 317): word==5
    (@0x431644-431648 je) or word==4 (@0x43164a-
    43164e cmpw je shared @0x431650) -> xor eax
    ret0. [0x460cac]==-1 -> ret0 (@0x431657-
    431677). FUN_4269ac(sel, word[0x4663a0])==0
    -> ret0 (@0x431660-431675). Then word<3 ->
    esi=0 ret0 (@0x431680-431687 jb 0x4316c8);
    ==3: FUN_426af0 ax!=0 -> draw FUN_448614
    (@0x431693-4316a2) ret1, ax==0 ret1 nodraw;
    ==9: block+0x10 bit0 clear ret1 (@0x4316a9-
    4316ad), set -> FUN_423e68/40511c/405550
    (@0x4316af-4316c6) ret1; other -> ret0."""
    w = word0 & 0xFFFF
    if w in (4, 5):
        return {"branch": "early_ret0", "ret": 0}
    if (sel_460cac & 0xFFFFFFFF) == 0xFFFFFFFF:
        return {"branch": "ret0_nosel", "ret": 0}
    if (gate_4269ac & 0xFFFFFFFF) == 0:
        return {"branch": "ret0_gate", "ret": 0}
    if w < 3:
        return {"branch": "ret0_low", "ret": 0}
    if w == 3:
        return {"branch": "draw_448614" if (ax_426af0 & 0xFFFFFFFF) != 0
                else "ret1_nodraw", "ret": 1}
    if w == 9:
        return {"branch": "draw_405550" if (block10_byte & 1) != 0
                else "ret1_nodraw", "ret": 1}
    return {"branch": "ret0_other", "ret": 0}


def multitab_43170c(word0: int, dx_43174c: int) -> dict:
    """vehMultiTab (slice 317): edx=1 preset
    (@0x431712); word==6 (cmp $6 jb/jbe
    @0x431717-43171d) -> FUN_43174c, word
    [0x45e0f8]=dx (@0x431727-43172c), ret edx;
    word==7 -> word[0x45e0f8]=0 (@0x431737-
    431739), ret edx=1; else edx=0 ret0
    (@0x431744-431746). Returns {store, ret}."""
    w = word0 & 0xFFFF
    if w == 6:
        return {"store45e0f8": dx_43174c & 0xFFFF,
                "ret": dx_43174c & 0xFFFFFFFF}
    if w == 7:
        return {"store45e0f8": 0, "ret": 1}
    return {"store45e0f8": None, "ret": 0}


def effect_case_431290(word0: int):
    """vehEffect case (slice 316): ax =
    word[block] (@0x43129a); cmp $4 jb/jbe
    (@0x4312a2-4312a8), cmp $5 jbe ==5
    (@0x4312aa-4312ae), cmp $0x10 je
    (@0x4312b4-4312b8), cmp $3 je (@0x4312c3-
    4312c7). Returns 3/4/5/16 or None (-> xor
    edi ret0 @0x431627)."""
    w = word0 & 0xFFFF
    return w if w in (3, 4, 5, 16) else None


def effect_outcome_431290(word0: int, sel_460ca8: int,
                          lookup_ptr: int) -> dict:
    """vehEffect outcome (slice 316): edi=1;
    case3: [0x460ca8]==-1 -> ret0 (@0x4313e2-
    4313eb je 0x4313f8 xor jmp 0x43162b);
    FUN_41f064 lookup==0 -> ret0 (@0x4313ef-
    4313f6); else ret1. Case16 gates -> ret1
    via 0x431629. Other cases ret1; None ret0.
    Returns {case, ret}."""
    c = effect_case_431290(word0)
    if c is None:
        return {"case": None, "ret": 0}
    if c == 3:
        if (sel_460ca8 & 0xFFFFFFFF) == 0xFFFFFFFF:
            return {"case": 3, "ret": 0}
        if (lookup_ptr & 0xFFFFFFFF) == 0:
            return {"case": 3, "ret": 0}
    return {"case": c, "ret": 1}


def effect_loads_431290(results: list) -> dict:
    """vehEffect case4 loads (slice 316): cbmp
    FUN_440db8([0x4635ec], id) stores in order
    2bc4->[0x4664a0] @0x4312d2-4312e6, 2bc6->
    [0x46649c] @0x4312e1-4312fa, 2bc5->
    [0x466498] @0x4312f5-43130e, 2bc8->
    [0x466494] @0x431309-431322, 2bc7->
    [0x466490] @0x43131d-43133b, 2bc9->
    [0x46648c] @0x431336-43134c; [0x4664a4]=0
    (@0x431345 ecx=0, @0x431351), [0x466488]=
    0x11 (esi @0x43132c, @0x431357). results in
    that id order. Returns store dict."""
    ids = (0x4664A0, 0x46649C, 0x466498,
           0x466494, 0x466490, 0x46648C)
    out = {g: (r & 0xFFFFFFFF) for g, r in zip(ids, results)}
    out[0x4664A4] = 0
    out[0x466488] = 0x11
    return out


def effect_cleanup_431290() -> dict:
    """vehEffect case5 cleanup (slice 316):
    FUN_4411c4([g]) unconditional + [g]:=0 for
    g in 4664a0,46649c,466498,466494,466490,
    46648c (@0x431368-4313c4, no zero test);
    [0x4664a4]:=0 (@0x4313cc); FUN_4480e0(obj)
    (@0x4313d2). Returns release/zero lists."""
    rel = [0x4664A0, 0x46649C, 0x466498,
           0x466494, 0x466490, 0x46648C]
    return {"released_4411c4": rel, "zeroed": rel + [0x4664A4],
            "then": "4480e0_obj"}


def effect_kindsrc_431290(kind_andff: int) -> int:
    """vehEffect case3 kind source (slice 316):
    eax=FUN_41cd00 &0xff (@0x431404-431410);
    [0x466488]==eax -> skip redraw je 0x431516
    (seam); eax--; cmp $0xd ja -> [0x4664a4]=0
    (@0x43141c-431420, @0x431466-431468); JT
    @0x431258 idx0->[0x4664a4]=[0x4664a0]
    (@0x431442), 1->[0x466498] (@0x43144e),
    2->[0x466494] (@0x43142a), 3-5->[0x466490]
    (@0x431436), 6-13->[0x46649c] (@0x43145a).
    Returns source global addr (0 for ja)."""
    idx = ((kind_andff & 0xFF) - 1) & 0xFFFFFFFF
    if idx > 0xD:
        return 0
    if idx == 0:
        return 0x4664A0
    if idx == 1:
        return 0x466498
    if idx == 2:
        return 0x466494
    if idx <= 5:
        return 0x466490
    return 0x46649C


def effect_case16_gates_431290(climb_ax: int,
                               g4664a4: int,
                               sel_460ca8: int,
                               lookup_ptr: int) -> str:
    """vehEffect case16 gates (slice 316):
    FUN_4485d4(obj) ax==0 -> ret1 (@0x43156d-
    431577 je 0x431629); [0x4664a4]==0 -> ret1
    (@0x43157d-431584); [0x460ca8]==-1 -> ret1
    (@0x43158a-431593); FUN_41f064==0 -> ret1
    (@0x431599-4315a2); else draw loop."""
    if (climb_ax & 0xFFFF) == 0:
        return "ret1_climb"
    if (g4664a4 & 0xFFFFFFFF) == 0:
        return "ret1_noimg"
    if (sel_460ca8 & 0xFFFFFFFF) == 0xFFFFFFFF:
        return "ret1_nosel"
    if (lookup_ptr & 0xFFFFFFFF) == 0:
        return "ret1_nolookup"
    return "draw_loop"


def goaldisp_case_4311a0(word0: int):
    """vehGoalDisp case (slice 315): ax =
    word[block] (@0x4311a8); cmp $4 jb/jbe
    (@0x4311b0-4311b6), cmp $5 je (@0x4311b8-
    4311bc), cmp $3 je (@0x4311c3-4311c7).
    Returns 3/4/5 or None (-> xor ecx ret0
    @0x43124a)."""
    w = word0 & 0xFFFF
    return w if w in (3, 4, 5) else None


def goaldisp_outcome_4311a0(word0: int) -> dict:
    """vehGoalDisp outcome (slice 315): ecx=1
    entry (@0x4311ab); other xor ecx ret0;
    cases 3/5 call FUN_44e670(0x460cc4) first
    (@0x431213-431218 / @0x43121f-431224) then
    ret ecx=1 (@0x43124c); case4 ret1 via
    @0x431211 jmp. Returns {case, ret,
    clear_44e670}."""
    c = goaldisp_case_4311a0(word0)
    return {"case": c, "ret": 0 if c is None else 1,
            "clear_44e670": c in (3, 5)}


def goaldisp_case4_4311a0(v_448574: int,
                          w1_4499d0: int,
                          w2_4499d0: int) -> dict:
    """vehGoalDisp case4 metrics (slice 315):
    FUN_4498ec(0x3aa6) (@0x4311ce-4311d3);
    esi=movswl ax FUN_4499d0(0x41) (@0x4311d8-
    4311e2); eax=FUN_448574(obj) sar31/idiv esi
    (@0x4311e5-4311f1 trunc) -> [0x466318];
    eax=FUN_4499d0(0x41) cwtl (@0x4311f8-
    4311fd, @0x431208); eax*= [0x466318]
    (@0x431202-431209) -> [0x466314].
    Returns {g466318, g466314} u32."""
    esi = _s16(w1_4499d0 & 0xFFFF)
    v = _s32(v_448574 & 0xFFFFFFFF)
    q = abs(v) // abs(esi)
    if (v < 0) != (esi < 0):
        q = -q
    prod = _s16(w2_4499d0 & 0xFFFF) * q
    return {"g466318": q & 0xFFFFFFFF,
            "g466314": prod & 0xFFFFFFFF}


def _mm_scale(g_be: int, g_b6: int, word8: int,
              g_c0: int, g_b8: int, word_a: int) -> tuple:
    """Minimap scale pair (slice 314): q1 =
    trunc(sar16([0x4664be]) * u16(word@esp+8) /
    sar16([0x4664b6])) (@0x432063-432082 /
    @0x4321b3-4321d1); q2 = trunc(sar16(
    [0x4664c0]) * u16(word@esp+0xa) / sar16(
    [0x4664b8])) (@0x432084-4320a7 / @0x4321d3-
    4321f6). 32-bit products wrap via _s32."""
    def _tdiv(a, b):
        q = abs(a) // abs(b)
        return -q if (a < 0) != (b < 0) else q
    q1 = _tdiv(_s32((_sar16_hi(g_be) * (word8 & 0xFFFF)) & 0xFFFFFFFF),
               _sar16_hi(g_b6))
    q2 = _tdiv(_s32((_sar16_hi(g_c0) * (word_a & 0xFFFF)) & 0xFFFFFFFF),
               _sar16_hi(g_b8))
    return (q1, q2)


def minimap_scale_432024(g_be: int, g_b6: int, word8: int,
                         g_c0: int, g_b8: int, word_a: int) -> tuple:
    """FUN_432024 scaled rect (slice 314): pack
    @0x4320a9-4320bc: ebx(q1)-1 movswl dx,
    eax(q2)-1 cwtl bx, ecx=2, stack 2, FUN_
    44b0b0 -> words (q1-1, q2-1, 2, 2)."""
    q1, q2 = _mm_scale(g_be, g_b6, word8, g_c0, g_b8, word_a)
    return ((q1 - 1) & 0xFFFF, (q2 - 1) & 0xFFFF, 2, 2)


def minimap_scale_432160(g_be: int, g_b6: int, word8: int,
                         g_c0: int, g_b8: int, word_a: int) -> tuple:
    """FUN_432160 scaled rect (slice 314): pack
    @0x4321f8-432209 movswl both (no dec),
    ecx=2 stack2 -> words (q1, q2, 2, 2); then
    FUN_448a2c(rect, edx=2) @0x43220e-432215."""
    q1, q2 = _mm_scale(g_be, g_b6, word8, g_c0, g_b8, word_a)
    return (q1 & 0xFFFF, q2 & 0xFFFF, 2, 2)


def minimap_432024_gates(g_4112a4: int,
                         g_415258: int) -> str:
    """FUN_432024 entry gates (slice 314):
    FUN_4112a4 ax!=0 -> end (@0x432033-43203b);
    FUN_415258(unit) ax!=0 -> end (@0x432041-
    43204b). Returns 'end_first'/'end_second'/
    'proceed'."""
    if (g_4112a4 & 0xFFFF) != 0:
        return "end_first"
    if (g_415258 & 0xFFFF) != 0:
        return "end_second"
    return "proceed"


def minimap_pulse_432024(unit_20c: int, tick_now: int,
                         sel_ax: int, cur_ax: int) -> dict:
    """FUN_432024 pulse (slice 314): edx =
    dword[unit+0x20c]+0xbb8 (@0x4320e0-4320e6)
    - FUN_444d10 tick (@0x4320ec-4320f1);
    idiv 200 -> edx=q3 trunc (@0x4320f3-
    4320ff); esi=FUN_41728c(unit) (@0x432101-
    432108), eax=FUN_41f3e8 (@0x43210a),
    cmp %ax,%si jne end (@0x43210f-432112);
    edx<=0 (jle) or >=0x14 (jge) -> end
    (@0x432114-43211b). Returns {q3, branch}."""
    elapsed = _s32(((unit_20c + 0xBB8) - tick_now) & 0xFFFFFFFF)
    q = abs(elapsed) // 200
    q3 = -q if elapsed < 0 else q
    if (sel_ax & 0xFFFF) != (cur_ax & 0xFFFF):
        return {"q3": q3, "branch": "end_sel"}
    if q3 <= 0 or q3 >= 20:
        return {"q3": q3, "branch": "end_range"}
    return {"q3": q3, "branch": "expand"}


def minimap_rect_expand_432024(rect: tuple,
                               q3: int) -> tuple:
    """FUN_432024 rect expand (slice 314):
    ebx=[esp] w0 -= edx, ecx=[esp+2] w1 -= edx,
    edx+=edx, esi w2 += edx, edi w3 += edx
    (@0x43211d-432150). Returns new words."""
    w0, w1, w2, w3 = rect
    return ((w0 - q3) & 0xFFFF, (w1 - q3) & 0xFFFF,
            (w2 + 2 * q3) & 0xFFFF, (w3 + 2 * q3) & 0xFFFF)


def mode_walk_41729c(mode_bx: int,
                     entries: list) -> list:
    """FUN_41729c mode walk (slice 313): walk
    list [0x4644d4] first (@0x4172a5-4172c5):
    eax=[node] data; bx==2 (cmp $2,%bx je
    @0x4172b1-4172b5) OR word[data+0x74]==bx
    (cmp @0x4172b7-4172bb) -> call fn(data)
    (@0x4172bd); next [node+4]. entries =
    [(data, word74), ...]. Returns called
    data ptrs in order."""
    out = []
    for data, w74 in entries:
        if (mode_bx & 0xFFFF) == 2 or (w74 & 0xFFFF) == (mode_bx & 0xFFFF):
            out.append(data & 0xFFFFFFFF)
    return out


def minimap_cb_gate_431fd8(fn_ax: int,
                           target: str) -> str:
    """Minimap callbacks @0x431fd8/431ff8 gate
    (slice 313): eax=[0x4664e8], edx=unit,
    call *[0x4664dc] (@0x431fdc-431fe3 /
    @0x431ffc-432003); ax==0 -> ret skip
    (@0x431fe9-431fec je); else call target
    (432160 for fd8 @0x431ff0, 432024 for ff8
    @0x432010) with unit. Returns 'skip' or
    'call_<target>'."""
    return "skip" if (fn_ax & 0xFFFF) == 0 else "call_" + target


def unit_draw_gate_432160(g1_ax: int, g2_41cca8: int,
                          g3_ax: int, g4_ax: int) -> str:
    """FUN_432160 unit draw gate (slice 313):
    ax=FUN_41cb70(unit) ==0 -> end (@0x432166-
    432170 je 0x43221a); eax=FUN_41cca8(unit)
    !=0 -> end (@0x432176-43217f); ax=FUN_
    41f11c !=0 -> end (@0x432185-43218f);
    ax=FUN_41f124 !=0 -> end (@0x432195-
    43219f); else draw math (@0x4321a1+).
    Returns 'end1'..'end4'/'draw'."""
    if (g1_ax & 0xFFFF) == 0:
        return "end1"
    if (g2_41cca8 & 0xFFFFFFFF) != 0:
        return "end2"
    if (g3_ax & 0xFFFF) != 0:
        return "end3"
    if (g4_ax & 0xFFFF) != 0:
        return "end4"
    return "draw"


def minimap_drawcase_calls_431f24(mode: int) -> list:
    """FUN_431f24 draw case calls (slice 312):
    mode0: FUN_41729c(0,0x432024) @0x431f9f-
    431fc8; mode1: FUN_41c768(eax=0x432160)
    walk @0x431f85; mode2: FUN_41729c(1,...)
    @0x431fa8; mode5: eax=2 jmp 0x431fc3
    FUN_41729c(2,0x432024); mode6: 41729c(0)
    then (1) @0x431f6a-431f80 falling into
    mode1 walk; mode7: FUN_41c768(0x431fd8,
    0x431ff8) @0x431fb4 then 41729c(2,0x431ff8)
    @0x431fc3 (edx preserved); modes3/4 and
    >7 (ja @0x431f60) go straight to tail
    FUN_431dfc @0x431fcd. Returns call list."""
    m = mode & 0xFFFFFFFF
    tail = ("tail_431dfc",)
    if m == 0:
        return [("41729c", 0, 0x432024), tail]
    if m == 1:
        return [("41c768_walk", 0x432160), tail]
    if m == 2:
        return [("41729c", 1, 0x432024), tail]
    if m == 5:
        return [("41729c", 2, 0x432024), tail]
    if m == 6:
        return [("41729c", 0, 0x432024),
                ("41729c", 1, 0x432024),
                ("41c768_walk", 0x432160), tail]
    if m == 7:
        return [("41c768_walkpair", 0x431FD8, 0x431FF8),
                ("41729c", 2, 0x431FF8), tail]
    return [tail]


def minimap_mode_store_431d38(eax: int, edx: int,
                              ebx: int) -> dict:
    """FUN_431d38 mode store (slice 312):
    [0x4664e4]=eax, [0x4664dc]=edx, [0x4664e8]=
    ebx (@0x431d38-431d43). Returns stores."""
    return {0x4664E4: eax & 0xFFFFFFFF,
            0x4664DC: edx & 0xFFFFFFFF,
            0x4664E8: ebx & 0xFFFFFFFF}


def minimap_draw_parity_431f24(counter: int) -> dict:
    """FUN_431f24 draw parity (slice 311): incl
    [0x461390] (@0x431f27); testb $1 je even
    (@0x431f2d-431f34); odd -> FUN_431d4c then
    end (@0x431f36-431f3b jmp 0x431fcd); even
    -> FUN_448614([0x4664e0],0x4664bc,0,0)
    (@0x431f40-431f4e), FUN_431d4c, mode
    [0x4664e4] cmp $7 ja end (@0x431f53-431f60),
    JT @0x431f04. Returns {new_counter, path}."""
    new = (counter + 1) & 0xFFFFFFFF
    return {"new_counter": new,
            "path": "odd_431d4c_only" if (new & 1) else "even_blit"}


def minimap_drawcase_431f24(mode: int):
    """FUN_431f24 mode JT (slice 311): eax =
    [0x4664e4] cmp $7 ja end (@0x431f58-431f60
    unsigned); jmp *JT @0x431f04 (@0x431f62)
    entries 0:431f9f,1:431f85,2:431fa8,3/4:
    431fcd end,5:431f98,6:431f6a,7:431fb4.
    Returns label or None."""
    m = mode & 0xFFFFFFFF
    if m > 7:
        return None
    return ("case0_431f9f", "case1_431f85",
            "case2_431fa8", "end_431fcd",
            "end_431fcd", "case5_431f98",
            "case6_431f6a", "case7_431fb4")[m]


def minimap_init_431b70(obj: int, cbmp_result: int,
                        font_result: int) -> dict:
    """FUN_431b70 minimap init (slice 311):
    [0x4664c4]=eax obj (@0x431b76-431b7b);
    cbmp=FUN_440db8([0x46434c],0x1770) ->
    [0x4664e0] (@0x431b80-431b8a); ==0 ->
    FUN_44ad44 jmp end (@0x431b8f-431b98);
    else FUN_443c6c(0x32,0x432018,0) ->
    [0x4664d0] (@0x431b9d-431bb3). Returns
    {stores dict, branch}."""
    stores = {0x4664C4: obj & 0xFFFFFFFF,
              0x4664E0: cbmp_result & 0xFFFFFFFF}
    if (cbmp_result & 0xFFFFFFFF) == 0:
        return {"stores": stores, "branch": "assert_44ad44_end"}
    stores[0x4664D0] = font_result & 0xFFFFFFFF
    return {"stores": stores, "branch": "continue"}


def minimap_cleanup_431cb4(g_d4: int, g_cc: int,
                           g_c8: int) -> dict:
    """FUN_431cb4 minimap cleanup (slice 311):
    FUN_4411c4([0x4664e0]) unconditional,
    [0x4664e0]:=0 (@0x431cb9-431cca); FUN_
    443d84([0x4664d0]) (@0x431ccd-431cd0);
    [0x4664d4]!=0 -> FUN_449d6c + :=0
    (@0x431cd5-431ce6); [0x4664cc]!=0 -> FUN_
    449d6c + :=0 (@0x431cec-431cff); [0x4664c8]
    !=0 -> FUN_449d6c + :=0 (@0x431d05-431d18);
    FUN_4409c8([0x4664d8],0) -> [0x4664d8]
    (@0x431d1d-431d29). Returns released/
    zeroed conditional globals."""
    rel = []
    if (g_d4 & 0xFFFFFFFF) != 0:
        rel.append(0x4664D4)
    if (g_cc & 0xFFFFFFFF) != 0:
        rel.append(0x4664CC)
    if (g_c8 & 0xFFFFFFFF) != 0:
        rel.append(0x4664C8)
    return {"released_449d6c": rel, "zeroed": [0x4664E0] + rel,
            "always": ("4411c4_e0", "443d84_d0", "4409c8_d8")}


def minimap_case_42dacc(word0: int):
    """vehMinimap case (slice 310): ax =
    word[block]-3 (@0x42dacc-42dad3); cmp $7 ja
    ret0 (@0x42dadb-42dadf unsigned ax); jmp
    *JT @0x42daac (@0x42dae6): words 3..10 ->
    3 draw 42db3d, 4 42daee, 5 42dafa, 6/7
    ret0 42db47, 8 42db1e, 9 42db04, 10
    42db2a. Returns label or None."""
    idx = ((word0 & 0xFFFF) - 3) & 0xFFFF
    if idx > 7:
        return None
    return {3: "draw_42db3d", 4: "case4_42daee",
            5: "case5_42dafa", 6: "ret0", 7: "ret0",
            8: "case8_42db1e", 9: "case9_42db04",
            10: "case10_42db2a"}[idx + 3]


def minimap_ret_42dacc(word0: int) -> int:
    """vehMinimap return (slice 310): ecx=1 at
    entry (@0x42dad6); each case ret eax=ecx
    (@0x42daf5/42daff/...); ja/6/7 xor ecx
    @0x42db47 -> ret0. Returns 1 else 0."""
    c = minimap_case_42dacc(word0)
    return 0 if (c is None or c == "ret0") else 1


def minimap_bitcall_42dacc(word0: int,
                           block10_byte: int):
    """vehMinimap bit cases (slice 310): word9
    testb $1,block+0x10 (@0x42db04-42db08) set
    -> FUN_432224(block+2) (@0x42db0a-42db0d),
    then FUN_447a7c(obj) (@0x42db12-42db14);
    word10 same test (@0x42db2a-42db33) then
    ret1 (clear je @0x42db49 ret ecx=1).
    Returns dict for 9/10 else None."""
    w = word0 & 0xFFFF
    called = (block10_byte & 1) != 0
    if w == 9:
        return {"call_432224": called, "then": "447a7c"}
    if w == 10:
        return {"call_432224": called, "then": "ret1"}
    return None


def default_obj2_448114(global_461ef8: int) -> int:
    """FUN_448114 default object (slice 309): mov
    eax,[0x461ef8]; ret (@0x448114-448119).
    Caller edx/ecx preserved (tabinit passes
    kind arg in edx through to FUN_4482b4).
    Returns global u32."""
    return global_461ef8 & 0xFFFFFFFF


def obj_word0_4482e4(word0: int) -> int:
    """FUN_4482e4 word0 get (slice 309): ax =
    word[obj] (@0x4482e4-4482e7); ret (upper
    eax seam). Returns word & 0xffff."""
    return word0 & 0xFFFF


def tree_find_4482b4(target_edx: int, node) -> int:
    """FUN_4482b4 tree find (slice 309): ebx =
    zeroext word[obj] (@0x4482b6-4482ba); cmp
    %edx,%ebx je ret eax=obj (@0x4482bd-4482bf);
   ebx=dword[obj+0x2c] children (@0x4482c1-c6)
    null -> ret 0 (@0x4482dc); per child node:
    eax=[node], recurse (@0x4482c8-4482cc),
    !=0 -> return (@0x4482d1-4482d3), next
    [node+4] (@0x4482d5-4482da). Preorder.
    Node dicts {id, word0, children}. Returns
    found id or 0."""
    if (node["word0"] & 0xFFFF) == (target_edx & 0xFFFFFFFF):
        return node["id"] & 0xFFFFFFFF
    for child in node.get("children", []):
        hit = tree_find_4482b4(target_edx, child)
        if hit != 0:
            return hit
    return 0


def tabinit_params_42d761(kind_ax: int):
    """vehTabButton init kind params (slice 308):
    each kind case: edx=N call FUN_448114,
    FUN_4482b4 result -> [state+4] (@0x42d7ce-
    42d968 pattern); kinds 0x21(start 0x10/
    cbmp 0x2b6f @0x42d7ce-42d7ef), 0x22 (0x11/
    0x2b6d @0x42d7f9), 0x23 (0x14/0x2b71
    @0x42d824), 0x24 (0x15/0x2b73 @0x42d84f),
    0x25 (0x16/0x2b75 @0x42d87a), 0x26 (0x17/
    0x2b77 @0x42d8a5) load cbmp by id ->
    [state]; kinds 0x27 (0x18 @0x42d8d0),
    0x171 (0x19 @0x42d8f0), 0x170 (0x1a
    @0x42d910), 0x173 (0x2a @0x42d930), 0x29
    (0x1b @0x42d950) instead movl $0,[state].
    Returns {arg114, cbmp_id|None} or None."""
    table = {0x21: (0x10, 0x2B6F), 0x22: (0x11, 0x2B6D),
             0x23: (0x14, 0x2B71), 0x24: (0x15, 0x2B73),
             0x25: (0x16, 0x2B75), 0x26: (0x17, 0x2B77),
             0x27: (0x18, None), 0x171: (0x19, None),
             0x170: (0x1A, None), 0x173: (0x2A, None),
             0x29: (0x1B, None)}
    hit = table.get(kind_ax & 0xFFFF)
    if hit is None:
        return None
    return {"arg114": hit[0], "cbmp_id": hit[1]}


def tabinit_fields_42d761(kind_ax: int, v_4482b4: int,
                          cbmp_result: int):
    """vehTabButton init fields (slice 308):
    [state+4] = FUN_4482b4 result (all kind
    cases); [state] = cbmp result (cbmp kinds)
    or 0 (zero kinds, movl $0,(%ebx)). Unmapped
    kind -> None (ret1_none, state untouched).
    Returns {off0, off4} u32 stores."""
    p = tabinit_params_42d761(kind_ax)
    if p is None:
        return None
    off0 = (0 if p["cbmp_id"] is None
            else cbmp_result & 0xFFFFFFFF)
    return {"off0": off0, "off4": v_4482b4 & 0xFFFFFFFF}


def tabbutton_case_42d6e0(word0: int):
    """vehTabButton case (slice 307): ax =
    word[block] (@0x42d6e7); cmp $5 jb/jbe
    (@0x42d6ef-42d6f5 ==5 -> 0x42d970); cmp $9
    jb default, jbe ==9 -> 0x42d9a6
    (@0x42d6fb-42d705); cmp $0x12 je 0x42d9a6
    (@0x42d70b-42d70f); <5: cmp $3 jb default,
    jbe ==3 -> 0x42da69 (@0x42d71a-42d724);
    ==4 -> init @0x42d72a. Returns label/None
    (None -> xor edi ret0 @0x42daa1)."""
    w = word0 & 0xFFFF
    if w == 5:
        return "clean_42d970"
    if w in (9, 18):
        return "act_42d9a6"
    if w == 3:
        return "click_42da69"
    if w == 4:
        return "init_42d72a"
    return None


def tabbutton_outcome_42d6e0(word0: int, gate_ax: int,
                             alloc_ok: bool) -> dict:
    """vehTabButton outcome (slice 307): edi=1
    entry (@0x42d6ea); default xor edi ret0
    (@0x42daa1). Case3: FUN_44858c==0 -> ret0
    direct (@0x42da6b-42da74 xor). Case4:
    alloc FUN_44dc6c(1,8)==0 -> ret0
    (@0x42d72c-42d748). Case5 gate==0 -> ret1
    (@0x42d97b je 0x42daa3). Case9/18: FUN_
    422988(10) sound seam, gate==0 -> ret0
    (@0x42d9b2-42d9bf xor), else ret1 paths.
    Returns {case, ret} (case3/9 gate seams)."""
    case = tabbutton_case_42d6e0(word0)
    if case is None:
        return {"case": None, "ret": 0}
    if case == "click_42da69":
        ret = 1 if (gate_ax & 0xFFFFFFFF) != 0 else 0
    elif case == "init_42d72a":
        ret = 1 if alloc_ok else 0
    elif case == "act_42d9a6":
        ret = 1 if (gate_ax & 0xFFFFFFFF) != 0 else 0
    else:
        ret = 1
    return {"case": case, "ret": ret}


def tabinit_kind_42d761(kind_ax: int) -> str:
    """vehTabButton init kind (slice 307): ax =
    FUN_4482e4(obj) (@0x42d75a-42d761); cmp
    $0x26 jb (@0x42d761-765): <0x23: ==0x21 ->
    cbmp2b6f (@0x42d7c2-42d7ce), 0x22 ->
    cbmp2b6d (@0x42d7cc ja 0x42d7f9), <0x21
    ret1; ==0x23 -> @0x42d824, ==0x24 ->
    @0x42d84f, 0x25 -> @0x42d87a. >=0x26:
    ==0x26 -> @0x42d8a5; <0x170: <=0x27 ->
    @0x42d8d0, ==0x29 -> @0x42d950 else ret1;
    ==0x170 -> @0x42d910, ==0x171 -> @0x42d8f0;
    ==0x173 -> @0x42d930 else ret1
    (@0x42d767-42d7a6). Returns target label."""
    w = kind_ax & 0xFFFF
    table = {0x21: "cbmp2b6f_42d7ce", 0x22: "cbmp2b6d_42d7f9",
             0x23: "case_42d824", 0x24: "case_42d84f",
             0x25: "case_42d87a", 0x26: "case_42d8a5",
             0x27: "case_42d8d0", 0x29: "case_42d950",
             0x170: "case_42d910", 0x171: "case_42d8f0",
             0x173: "case_42d930"}
    return table.get(w, "ret1_none")


def master_head_info_41b8f0() -> dict:
    """Master list head init (slice 306): FUN_
    41b8f0 inits 20B heads flags=4 at 0x465554,
    0x46556c, 0x46553c, 0x465580 (@0x41b90e-
    41b940 FUN_44e1a0). Head layout {+0 flags,
    +4 elemsize, +8 first, +0xc last, +0x10
    count} (slice 236): for 0x465554 first
    field @0x46555c (all walker loads)."""
    return {"head": 0x465554, "flags": 4,
            "first_field": 0x46555C, "last_field": 0x465560,
            "count_field": 0x465564,
            "sibling_heads": (0x46556C, 0x46553C, 0x465580)}


def master_head_ptr_41cc9c() -> int:
    """Master head accessor (slice 306): mov
    $0x465554,%eax; ret (@0x41cc9c-41cca1)."""
    return 0x465554


def list_insert_tail_44e2d8(node_ptr: int,
                            data: int) -> dict:
    """FUN_44e2d8 insert wrapper (slice 306):
    ebx=edx data; call FUN_44e3b0(head=eax,
    edx=0) pool insert (@0x44e2d8-44e2dd);
    node==0 -> ret 0 (@0x44e2e4-44e2f2);
    else [node]=data, ret 1 (@0x44e2e6-44e2ed).
    Spawn producer for master head @0x41c089."""
    if (node_ptr & 0xFFFFFFFF) == 0:
        return {"ret": 0, "stored": None}
    return {"ret": 1, "stored": data & 0xFFFFFFFF}


def list_remove_data_44e804(node_datas: list,
                            target: int) -> dict:
    """FUN_44e804 remove-by-data (slice 306):
    ebx=head, eax=edx target; edx=[head+8]
    first (@0x44e809); loop cmp [edx],%eax
    (@0x44e810) match -> FUN_44e5a4(head,node)
    unlink ret 1 (@0x44e814-44e821); next =
    [edx+4] (@0x44e822); exhaust ret 0
    (@0x44e829). Applied to master head at
    @0x41c5a7. Returns {ret, index}."""
    for i, d in enumerate(node_datas):
        if (d & 0xFFFFFFFF) == (target & 0xFFFFFFFF):
            return {"ret": 1, "index": i}
    return {"ret": 0, "index": None}


def master_walk_41c766(data_ptrs: list) -> list:
    """FUN_41c766 callback walk (slice 306):
    edx=[0x46555c] first (@0x41c76f); loop
    eax=[edx] data, call *(esp) fnptr(data)
    (@0x41c779-41c77b); edx=[edx+4] next
    (@0x41c77e) until null (@0x41c781-783).
    Returns visited data ptrs in order."""
    return [d & 0xFFFFFFFF for d in data_ptrs]


def master_best_41c78a(entries: list) -> dict:
    """FUN_41c78a best-match walk (slice 306):
    esi=0x7fffffff best, ebp=0 (@0x41c799-41c7a4);
    per node ecx=[node]; dword[data+0x20]!=0
    skip (@0x41c7ac-41c7b0); eax=FUN_446994(arg,
    dword[data+4]) (@0x41c7b2-41c7b7); eax<0
    skip (jl @0x41c7bc-41c7be); eax>=esi (jge
    @0x41c7c0-41c7c4) skip else esi=eax, ebp=ecx.
    End: [out]=esi (@0x41c7d2), ret ebp
    (@0x41c7d4). entries=(data,flag20,score).
    Returns {best_data, best_score}."""
    best = 0x7FFFFFFF
    who = 0
    for data, flag20, score in entries:
        if (flag20 & 0xFFFFFFFF) != 0:
            continue
        s = _s32(score & 0xFFFFFFFF)
        if s < 0 or s >= best:
            continue
        best = s
        who = data & 0xFFFFFFFF
    return {"best_data": who, "best_score": best}


def unit_lookup_41f064(index: int, entries: list) -> int:
    """FUN_41f064 nth-unit lookup (slice 305):
    walk list at [0x46555c] (@0x41f069-41f091):
    edx=[node] data; qualifying iff word[data+
    0x30]!=0 (@0x41f076-41f07b) and word[data+
    0x42]==0 (@0x41f07d-41f082); on qualify
    ebx--, ecx=edx, ebx==-1 (full dword
    @0x41f087) -> return ecx (@0x41f095);
    exhaust -> return ecx last (@0x41f093).
    entries = [(data_ptr, w30, w42), ...] in
    list order. Returns data ptr or 0."""
    ebx = index & 0xFFFFFFFF
    ecx = 0
    for data_ptr, w30, w42 in entries:
        if (w30 & 0xFFFF) == 0:
            continue
        if (w42 & 0xFFFF) != 0:
            continue
        ebx = (ebx - 1) & 0xFFFFFFFF
        ecx = data_ptr & 0xFFFFFFFF
        if ebx == 0xFFFFFFFF:
            return ecx
    return ecx


def unit_count_41f09c(arg16: int, entries: list) -> int:
    """FUN_41f09c unit count (slice 305): walk
    [0x46555c] (@0x41f0a1-41f0c7); per node:
    cx(arg low16)!=0 and word[data+0x30]==0 ->
    skip (@0x41f0ae-41f0b8); word[data+0x42]
    !=0 -> skip (@0x41f0ba-41f0bf); else ebx++
    (@0x41f0c1). Returns count."""
    n = 0
    for _ptr, w30, w42 in entries:
        if (arg16 & 0xFFFF) != 0 and (w30 & 0xFFFF) == 0:
            continue
        if (w42 & 0xFFFF) != 0:
            continue
        n += 1
    return n


def unit_charge_get_41d080(unit_plus32: int) -> int:
    """FUN_41d080 charge get (slice 304): mov
    eax,[eax+0x32] (@0x41d080-41d083), ret.
    Preserves ecx/edx (register lifetime used
    by slice-303 percent). Returns dword."""
    return unit_plus32 & 0xFFFFFFFF


def unit_word46_get_41d058(word46: int) -> int:
    """FUN_41d058 max get (slice 304): ax =
    word[unit+0x46], and $0xffff (@0x41d058-
    41d05c). Returns zero-extended word."""
    return word46 & 0xFFFF


def unit_word48_get_41d084(word48: int) -> int:
    """FUN_41d084 get (slice 304): ax =
    word[unit+0x48], and $0xffff (@0x41d084-
    41d088). Returns zero-extended word."""
    return word48 & 0xFFFF


def unit_charge_clamp_41d064(value_edx: int,
                             word46: int,
                             current32: int,
                             refresh_ret: int) -> dict:
    """FUN_41d064 charge clamp-set (slice 304):
    ebx = zero-ext word[unit+0x46] (@0x41d064-
    41d06b); cmp %ebx,%edx jle keep else edx =
    ebx (@0x41d06d-41d06f, signed); cmp
    [unit+0x32],%edx je skip (@0x41d071-41d074);
    else [unit+0x32]=edx, call FUN_42aa6c
    refresh (@0x41d076-41d079); ret eax =
    refresh result if called else unit eax
    unchanged (seam refresh_ret). Returns
    {stored value (=clamped), changed, ret}."""
    ebx = word46 & 0xFFFF
    v = _s32(value_edx & 0xFFFFFFFF)
    if v > ebx:
        v = ebx
    changed = (current32 & 0xFFFFFFFF) != (v & 0xFFFFFFFF)
    return {"value": v & 0xFFFFFFFF, "changed": changed,
            "ret": (refresh_ret & 0xFFFFFFFF) if changed
            else None}


def charges_case_42d1b8(word0: int):
    """vehWeapCharges case (slice 303): ax =
    word[block] (@0x42d1c6); cmp $4 jb/jbe
    (@0x42d1cd-42d1d3), cmp $5 je (@0x42d1d5-
    42d1d9), cmp $3 je (@0x42d1e0-42d1e4).
    Returns 3/4/5 or None (-> ret0 @0x42d2fb)."""
    w = word0 & 0xFFFF
    return w if w in (3, 4, 5) else None


def charges_global_store_42d1b8(case, cbmp_result: int,
                                global_466400: int) -> int:
    """vehWeapCharges global (slice 303): case4
    cbmp FUN_440db8([0x4635ec],0x2bf5) ->
    [0x466400] (@0x42d1eb-42d1fa); case5:
    [0x466400]!=0 -> FUN_4411c4 + :=0
    (@0x42d204-42d21b), ==0 unchanged; case3/
    other unchanged. Returns new global."""
    g = global_466400 & 0xFFFFFFFF
    if case == 4:
        return cbmp_result & 0xFFFFFFFF
    if case == 5 and g != 0:
        return 0
    return g


def charges_case3_gates_42d1b8(global_460ca8: int,
                               unit_41f064: int,
                               s_41d084: int) -> int:
    """vehWeapCharges case3 gates (slice 303):
    ecx=[0x460ca8] cmp $-1 je ret0 (@0x42d226-
    42d22f); ecx=FUN_41f064(ecx) (@0x42d233)
    eax==0 -> ret0 (@0x42d23c, @0x42d250 xor);
    edi=FUN_41d084(unit) (@0x42d245-42d24a)
    eax==0 -> ret0. Returns 0 if any gate
    fails else 1 (proceed; later pct==0 or
    [0x466400]==0 also ret local 1)."""
    if (global_460ca8 & 0xFFFFFFFF) == 0xFFFFFFFF:
        return 0
    if (unit_41f064 & 0xFFFFFFFF) == 0:
        return 0
    if (s_41d084 & 0xFFFFFFFF) == 0:
        return 0
    return 1


def charges_pct_42d1b8(v1: int, v2: int, v3: int,
                       edi_div: int,
                       esp4_dword: int) -> tuple:
    """vehWeapCharges case3 percent (slice 303,
    R1-corrected): FUN_41d080 reads [unit+0x32]
    (@0x41d080, preserves edx/ecx); idiv edi
    leaves q1 in eax, remainder r1 in edx
    (@0x42d267-42d271); second FUN_41d080 read
    minus r1 (@0x42d275-42d27a sub %edx,%eax);
    edx=x, eax=x<<2-x=3x, <<3=24x, edx+=eax
    =25x, <<2 (@0x42d27e-42d28a) =100x;
    idiv FUN_41d058 zero-ext word[unit+0x46]
    (@0x42d28d-42d299); ebx=sar16(dword[esp+4])
    (@0x42d29b-42d29f); ecx=trunc(ebx*q2/100)
    (@0x42d2a2-42d2b1); rem=ebx-pct (@0x42d2b5
    sub %eax,%ebx). Returns (pct, rem)."""
    def _tdiv(a, b):
        q = abs(a) // abs(b)
        return -q if (a < 0) != (b < 0) else q
    _v1 = _s32(v1 & 0xFFFFFFFF)
    _edi = _s32(edi_div & 0xFFFFFFFF)
    q1 = _tdiv(_v1, _edi)
    r1 = _v1 - q1 * _edi
    x = _s32(v2 & 0xFFFFFFFF) - r1
    scaled = _s32((100 * x) & 0xFFFFFFFF)
    q2 = _tdiv(scaled, _s32(v3 & 0xFFFFFFFF))
    ebx = _sar16_hi(esp4_dword)
    pct = _tdiv(_s32((ebx * q2) & 0xFFFFFFFF), 100)
    return (pct, ebx - pct)


def charges_word_adjust_42d1b8(esp6_dword: int,
                               pct: int) -> tuple:
    """vehWeapCharges word adjust (slice 303):
    eax=dword[esp+6] (@0x42d2c2); eax-=ecx(pct)
    (@0x42d2c6); word[esp+6]=cx (@0x42d2c8);
    word[esp+2]=ax (@0x42d2cd). Returns
    (word6, word2) stored words."""
    eax = (esp6_dword - pct) & 0xFFFFFFFF
    return (pct & 0xFFFF, eax & 0xFFFF)


def device_clamp_450acc(value: int) -> int:
    """FUN_450acc clamp (slice 302): cmp
    $0xffffd8f0 (-10000),%eax jge keep else
    eax=-10000 (@0x450ad9-450ae0); test eax
    jle keep else eax=0 (@0x450ae5-450ae9,
    signed). Returns clamped signed value."""
    v = _s32(value & 0xFFFFFFFF)
    if v < -10000:
        v = -10000
    elif v > 0:
        v = 0
    return v


def device_set_450acc(value: int, gate_word: int,
                      vfunc_ret: int) -> dict:
    """FUN_450acc absolute set (slice 302):
    word[0x462414]==0 -> ret eax=value unchanged
    (@0x450acf-450ad7 je pops). Else clamp per
    device_clamp_450acc, push clamped, push
    [0x4726d4] iface, call *0x3c([iface])
    (@0x450aeb-450af5); ret = vfunc result.
    Returns {arg_u32, ret} (arg = value when
    gated)."""
    if (gate_word & 0xFFFF) == 0:
        return {"arg": value & 0xFFFFFFFF,
                "ret": value & 0xFFFFFFFF}
    return {"arg": device_clamp_450acc(value) & 0xFFFFFFFF,
            "ret": vfunc_ret & 0xFFFFFFFF}


def device_get_450afc(gate_word: int,
                      out_value: int) -> int:
    """FUN_450afc absolute get (slice 302):
    word[0x462414]==0 -> eax=0 (@0x450b02-
    450b0e); else edx=&out local, eax=[0x4726d4]
    iface, push edx+eax, call *0x18([iface])
    (@0x450b10-450b1b), ret eax=[esp] out
    (@0x450b1e). No CS enter/leave (cf.
    FUN_4511b8). Returns out or 0."""
    if (gate_word & 0xFFFF) == 0:
        return 0
    return out_value & 0xFFFFFFFF


def dynbar_case_430bc0(word0: int):
    """vehDynamicBar case (slice 301): ax =
    word[block]-3 (@0x430bcc-430bcf); cmp $7 ja
    ret0 (@0x430bd7-430bdb, unsigned ax); jmp
    *JT @0x430ba0 (@0x430be6): words 3..10 ->
    3 pct 430c3a, 4 load 430bee, 5 clean
    430c12, 6/7 ret0 430d99, 8 430d7e,
    9/10 430cc2. Returns label or None."""
    idx = ((word0 & 0xFFFF) - 3) & 0xFFFF
    if idx > 7:
        return None
    return {3: "pct_430c3a", 4: "load_430bee",
            5: "clean_430c12", 6: "ret0", 7: "ret0",
            8: "case8_430d7e", 9: "case9_430cc2",
            10: "case9_430cc2"}[idx + 3]


def dynbar_ret_430bc0(word0: int) -> int:
    """vehDynamicBar return (slice 301): esi=1
    at entry (@0x430bd2); ret0 cases xor esi
    @0x430d99; all other case paths ret esi=1
    (@0x430d9b). Returns 0 for None/ret0 else 1."""
    c = dynbar_case_430bc0(word0)
    return 0 if (c is None or c == "ret0") else 1


def dynbar_pct_mult_430bc0(obj3c: int, v_42303c: int,
                           v_450afc: int,
                           default_edi: int) -> int:
    """vehDynamicBar case3 multiplier (slice 301):
    eax=dword[obj+0x3c] cmp $0x2b8f jb default
    (@0x430c56-430c5e unsigned); ==0x2b8f ->
    FUN_42303c (@0x430c6b), ==0x2b91 -> FUN_
    450afc (@0x430c72); edx sar31/idiv 20
    (@0x430c7e-430c81 trunc); edi=eax+100
    (@0x430c83). Other -> default edi seam."""
    v = obj3c & 0xFFFFFFFF
    if v < 0x2B8F:
        return default_edi
    if v == 0x2B8F:
        src = _s32(v_42303c & 0xFFFFFFFF)
    elif v == 0x2B91:
        src = _s32(v_450afc & 0xFFFFFFFF)
    else:
        return default_edi
    q = abs(src) // 20
    return (-q if src < 0 else q) + 100


def dynbar_clamp9_430cc2(block_dword0: int,
                         esp2_dword: int) -> int:
    """vehDynamicBar case9 clamp (slice 301):
    eax=sar16(dword[block]) (@0x430cf8-430cfa);
    eax<0 -> eax=0 (@0x430cfd-430d01 signed);
    edx=sar16(dword[esp+2])-1 (@0x430d03-
    430d0a); eax>edx -> eax=edx (@0x430d0b-
    430d0f signed jle keep). Returns clamped."""
    v = _sar16_hi(block_dword0)
    if v < 0:
        v = 0
    lim = _sar16_hi(esp2_dword) - 1
    return lim if v > lim else v


def dynbar_pct9_430cc2(clamped: int,
                       esp2_dword: int) -> int:
    """vehDynamicBar case9 percent (slice 301):
    edx = clamped*3 (shl2-sub @0x430d11-
    430d16), *8 (shl3 @0x430d18), +24x
    (@0x430d1b) =27x, shl2 (@0x430d21) =108x;
    idiv sar16(dword[esp+2]) (@0x430d24-
    430d2c trunc). Returns quotient s32."""
    prod = 108 * clamped
    div = _sar16_hi(esp2_dword)
    q = abs(prod) // abs(div)
    return -q if (prod < 0) != (div < 0) else q


def dynbar_sound9_430cc2(obj3c: int, pct: int):
    """vehDynamicBar case9 sound (slice 301):
    obj3c < 0x2b8f unsigned -> skip (@0x430d31-
    430d37 jb); ebx=100-pct, eax=5x<<2 neg =
    -20*(100-pct) (@0x430d39-430d4c); obj3c <=
    0x2b8f (== here) -> FUN_423060 (@0x430d4e-
    430d60), ==0x2b91 -> FUN_450acc
    (@0x430d56-430d67); else skip. Returns
    (label, eax_arg) or None."""
    v = obj3c & 0xFFFFFFFF
    if v < 0x2B8F:
        return None
    arg = -20 * (100 - pct)
    if v == 0x2B8F:
        return ("423060", arg)
    if v == 0x2B91:
        return ("450acc", arg)
    return None


def dynbar_case8_word_430bc0(dx_result: int) -> int:
    """vehDynamicBar case8 store (slice 301):
    FUN_447a84(obj,0) (@0x430d7e-430d82); dx
    stored word[0x466470] (@0x430d87)."""
    return dx_result & 0xFFFF


def statictext_case_43b1f4(word0: int):
    """vehStdStaticText case (slice 300): ax =
    word[block] (@0x43b205); cmp $3 jb other
    (@0x43b20d-43b211), jbe ==3 (@0x43b213),
    cmp $4 jne other (@0x43b215-43b219).
    Returns 3/4 or None."""
    w = word0 & 0xFFFF
    return w if w in (3, 4) else None


def statictext_ret_43b1f4(word0: int) -> int:
    """vehStdStaticText return (slice 300):
    edi=1 at entry (@0x43b208); cases 3/4 jmp
    ret edi; other xor edi (@0x43b256-43b258).
    Returns 1 iff case in (3,4) else 0."""
    return 1 if statictext_case_43b1f4(word0) is not None else 0


def statictext_fontid_43b1f4(obj3c_dword: int) -> int:
    """vehStdStaticText case4 font id (slice 300):
    edx=dword[obj+0x3c] (@0x43b21b); !=0 ->
    eax=edx (@0x43b222-43b224); ==0 -> eax=
    0x3aa6 (@0x43b226); FUN_4498ec(eax)
    (@0x43b22b). Returns id u32."""
    v = obj3c_dword & 0xFFFFFFFF
    return v if v != 0 else 0x3AA6


def statictext_case3_43b1f4(text_ptr: int,
                            first_byte: int,
                            obj40_dword: int) -> dict:
    """vehStdStaticText case3 (slice 300):
    esi=FUN_448440(obj) (@0x43b1fe-43b203);
    esi==0 -> ret1 (@0x43b232-43b234);
    byte[esi]==0 -> ret1 (@0x43b236-43b239);
    else ebp=dword[obj+0x40] (@0x43b241),
    FUN_448530 rect pack (@0x43b244),
    FUN_43af40(eax=text, edx=rect, ebx=obj40)
    (@0x43b249-43b24f). Returns branch dict."""
    if (text_ptr & 0xFFFFFFFF) == 0:
        return {"branch": "ret1_null"}
    if (first_byte & 0xFF) == 0:
        return {"branch": "ret1_empty"}
    return {"branch": "draw_43af40",
            "ebx_obj40": obj40_dword & 0xFFFFFFFF}


def drain_dst_base_4423a4(row: int, pitch10: int,
                          data20: int) -> int:
    """Drain dst row base (slice 299): edx =
    ecx(row) * dword[S+0x10] (@0x442408-44240a,
    S=[0x461cbc]); ebx = dword[S+0x20] + edx
    (@0x44240e-442426). Returns u32."""
    return (data20 + row * pitch10) & 0xFFFFFFFF


def drain_src_base_4423a4(row: int, rect_dword0: int,
                          rect_word0: int,
                          pitch10: int, data20: int) -> int:
    """Drain src row base (slice 299): eax =
    sar16(dword[rect]) + ecx(row) (@0x442411-
    442421); ebp = dword[T+0x10] * eax
    (@0x442417-442423, T=[esp+8] arg surface);
    eax = dword[T+0x20] + movswl(word[rect])
    (@0x442428-442436); ebp += eax (@0x44243e).
    Returns u32."""
    inner = (_sar16_hi(rect_dword0) + _s32(row & 0xFFFFFFFF)) & 0xFFFFFFFF
    ebp = (pitch10 * inner) & 0xFFFFFFFF
    eax = (data20 + _s16(rect_word0 & 0xFFFF)) & 0xFFFFFFFF
    return (ebp + eax) & 0xFFFFFFFF


def drain_row_ptrs_4423a4(dst_base: int, src_base: int,
                          node_word4: int) -> tuple:
    """Drain row pointers (slice 299): ax =
    word[node+4] zero-extended (@0x442446-
    44244c); esi = ebp(src base)+eax
    (@0x442452); edi = ebx(dst base)+eax
    (@0x442455). Returns (src_ptr, dst_ptr)."""
    off = node_word4 & 0xFFFF
    return ((src_base + off) & 0xFFFFFFFF,
            (dst_base + off) & 0xFFFFFFFF)


def drain_rows_4423a4(rect_dword4: int) -> int:
    """Drain row count (slice 299): row counter
    [esp+0x14] starts 0 (@0x4423f7), increments
    after node exhaustion (@0x442494); loop
    while sar16(dword[rect+4]) > row signed
    (@0x4424a6-4424b5 jg). Returns row count."""
    h = _sar16_hi(rect_dword4)
    return h if h > 0 else 0


def drain_entry_4423a4(surface_ok: bool,
                       rect_word6: int) -> str:
    """Dirty drain entry (slice 298): validate
    surface [0x461cbc] via FUN_441164 (@0x4423b6-
    4423c2) fail -> exit @0x4425f6; word[edx+6]
    ==0 -> tail @0x4424df (@0x4423c8-4423cd);
    else validate eax arg / loop (@0x4423d3+).
    Returns 'exit'/'tail'/'loop'."""
    if not surface_ok:
        return "exit"
    return "tail" if (rect_word6 & 0xFFFF) == 0 else "loop"


def drain_node_dwords_4423a4(word4: int,
                             word6: int) -> int:
    """Dirty drain row count (slice 298): cx =
    word[node+6], ax = word[node+4] (@0x442448-
    44244c); ecx -= eax; inc ecx; shr $2,ecx
    (@0x442450-442459) = ((w6-w4)+1)>>2 logical
    on zero-extended u16s; rep movsl that many
    dwords (@0x44245c)."""
    diff = ((word6 & 0xFFFF) - (word4 & 0xFFFF)) & 0xFFFFFFFF
    return ((diff + 1) & 0xFFFFFFFF) >> 2


def drain_recycle_4423a4(node_ptr: int) -> str:
    """Dirty drain recycle (slice 298): edx=node;
    cmp $0x4697b0 jb free; cmp $0x4714b0 jae free
    (@0x442462-442470, unsigned); in-range ->
    push [0x461d8c] pool (@0x442472-44247d);
    else FUN_44dc8c free (@0x442481)."""
    n = node_ptr & 0xFFFFFFFF
    return "pool_push" if 0x4697B0 <= n < 0x4714B0 else "free_44dc8c"


def drain_walk_4423a4(node_ptrs: list) -> dict:
    """Dirty drain walk (slice 298): loop edx=node
    (@0x442444): copy rows, recycle (above),
    ecx=[edx] next (@0x442460), edx=ecx test
    jne loop (@0x442486-44248a). node_ptrs in
    chain order (excluding 0 terminator).
    Returns {visited, recycled list}."""
    return {"visited": len(node_ptrs),
            "recycled": [drain_recycle_4423a4(p) for p in node_ptrs]}


def dirty_word_gate_461d88(word: int) -> str:
    """Dirty-word gate (slice 297): cmpw $0,
    [0x461d88] je insert (@0x441527-44152f,
    @0x441ac2, @0x442111, @0x442142 pattern).
    word==0 -> FUN_4421b0([0x4714b0], rect);
    word!=0 -> word:=0 and skip insert (ret 0
    in wrappers). Returns 'insert'/'clear_skip'."""
    return "insert" if (word & 0xFFFF) == 0 else "clear_skip"


def dirty_mark_4420ec() -> int:
    """Dirty mark setter (slice 297): movw $1,
    [0x461d88] (@0x4420ec), ret eax preserved."""
    return 1


def surface_swap_442374(b0: int, c4: int,
                        b4: int, f0: int) -> tuple:
    """Surface double-buffer swap (slice 297):
    eax=[0x4714b0], edx=[0x4714c4], [0x4714c4]=
    eax, [0x4714b0]=edx (@0x442375-442385);
    eax=[0x4714b4], edx=[0x4714f0], [0x4714f0]=
    eax, [0x4714b4]=edx (@0x44238b-44239b).
    Returns new (b0,c4,b4,f0)."""
    return (c4 & 0xFFFFFFFF, b0 & 0xFFFFFFFF,
            f0 & 0xFFFFFFFF, b4 & 0xFFFFFFFF)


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


def surface_globals_init_440a7a(edx_val: int,
                                eax_val: int) -> dict:
    """Surface globals init (slice 297):
    [0x4714c4]=edx, [0x4714b0]=eax (@0x440a7a-
    440a80); [0x461d8c]=0x4697b0 (@0x440aad);
    list-head init @0x4714dc and @0x4714c8
    via FUN_44e1a0 (@0x440ab3-440ac4);
    [0x4714f0]=0x4714dc, [0x4714b4]=0x4714c8
    (@0x440ac9-440acf). Returns store dict."""
    return {0x4714C4: edx_val & 0xFFFFFFFF,
            0x4714B0: eax_val & 0xFFFFFFFF,
            0x461D8C: 0x4697B0,
            0x4714F0: 0x4714DC,
            0x4714B4: 0x4714C8}


def stdbutton_case3_43b2fc() -> dict:
    """vehStdButton word3 (slice 296): FUN_43b264
    draw(state) then ret local (@0x43b49e-43b4b0).
    No flag gates."""
    return {"call": "43b264_draw", "then": "ret_local"}


def stdbutton_case12_43b2fc(block10_byte: int,
                            word18: int, word16: int,
                            word1c: int, state4_byte: int,
                            ptr12: int, ax_446874: int) -> dict:
    """vehStdButton word12 (slice 296): block+
    0x10 bit0 (@0x43b4f5): set -> word18==0 ret
    (@0x43b4fb-43b500), word16!=0 ret
    (@0x43b506-43b50b), else word16=1+draw+ret
    (@0x43b511-43b519). Clear: word1c==0 ret
    (@0x43b52a-43b52f); word1a=1 (@0x43b538);
    state4 bit3 -> FUN_422988(11) (@0x43b535-
    43b548); draw (@0x43b54d-54f); ptr12==0 ret
    (@0x43b554-559); FUN_446874 ax!=0 ret
    (@0x43b561-569); else FUN_44684c +
    FUN_446028(ptr12,0) ret (@0x43b56f-583)."""
    if (block10_byte & 1) != 0:
        tail = ("set16_draw_ret" if (word18 & 0xFFFF) != 0
                and (word16 & 0xFFFF) == 0 else "ret_local")
        return {"branch": "set", "snd_422988": False, "tail": tail}
    if (word1c & 0xFFFF) == 0:
        return {"branch": "clear", "snd_422988": False,
                "set1a": False, "tail": "ret_local"}
    snd = (state4_byte & 8) != 0
    if (ptr12 & 0xFFFFFFFF) == 0 or (ax_446874 & 0xFFFF) != 0:
        tail = "ret_local"
    else:
        tail = "44684c_446028_ret"
    return {"branch": "clear", "snd_422988": snd, "set1a": True,
            "tail": tail}


def stdbutton_case13_43b2fc(word16: int, word1a: int,
                            ptr12: int, ax_446874: int) -> dict:
    """vehStdButton word13 (slice 296): word16
    ==0 and word1a==0 -> ret local no draw
    (@0x43b58f-43b59b); else words16/1a:=0,
    draw (@0x43b5a1-43b5af); ptr12==0 ret
    (@0x43b5b4-43b5b9); FUN_446874 ax==0 ret
    (@0x43b5c1-43b5c9); else FUN_446844 ret
    (@0x43b5cf-43b5d7)."""
    enter = not ((word16 & 0xFFFF) == 0 and (word1a & 0xFFFF) == 0)
    if not enter:
        return {"enter": False, "tail": "ret_local_nodraw"}
    if (ptr12 & 0xFFFFFFFF) == 0 or (ax_446874 & 0xFFFF) == 0:
        tail = "ret_local"
    else:
        tail = "446844_ret"
    return {"enter": True, "clear16_1a": True, "draw": True,
            "tail": tail}


def stdbutton_case8_43b2fc(word16: int, block12_byte: int,
                           word18: int, state4_byte: int) -> dict:
    """vehStdButton word8 (slice 296): word16!=0
    -> word16=0+draw (@0x43b5e3-43b5f2); block+
    0x12 bit0 and word18!=0 and state4 bit0==0
    -> FUN_43b788 (@0x43b5f7-43b60e); word18:=0
    unconditional (@0x43b613-43b616); state4
    bit0 clear -> ret local (@0x43b61c-43b61e),
    set -> FUN_4480e0 ret (@0x43b620-43b627)."""
    return {"draw_clear16": (word16 & 0xFFFF) != 0,
            "call_43b788": ((block12_byte & 1) != 0
                            and (word18 & 0xFFFF) != 0
                            and (state4_byte & 1) == 0),
            "clear18": True,
            "tail": "4480e0" if (state4_byte & 1) != 0 else "ret_local"}


def stdbutton_case16_43b2fc(block12_byte: int, word16: int,
                            state4_byte: int) -> dict:
    """vehStdButton word16 (slice 296): block+
    0x12 bit0 and word16!=0 -> FUN_43b788
    (@0x43b633-43b644); state4 bit1 clear ->
    FUN_448080(obj,0xc8) via 0x43b4dd (@0x43b649-
    43b64d je), set -> FUN_448080(obj,0x46)
    (@0x43b653-43b65a); ret local."""
    return {"call_43b788": ((block12_byte & 1) != 0
                            and (word16 & 0xFFFF) != 0),
            "timer_448080": 0xC8 if (state4_byte & 2) == 0 else 0x46}


def stdbutton_case5_cleanup_43b2fc(f6: int, fa: int,
                                   fe: int, f12: int) -> dict:
    """vehStdButton word5 cleanup (slice 295):
    ebx=gate state block; dword[ebx+6]!=0 ->
    FUN_4411c4 then zero (@0x43b429-43b437);
    +0xa same (@0x43b43e-43b44c); +0xe same
    (@0x43b453-43b45f); +0x12 -> FUN_4452fc
    then zero (@0x43b466-43b474); then
    FUN_44dc8c(ebx) free, FUN_448584(obj,0),
    FUN_4480e0(obj), ret local (@0x43b47b-492).
    Returns release order + zeroed offsets."""
    rel = []
    for off, v in ((6, f6), (0xA, fa), (0xE, fe)):
        if (v & 0xFFFFFFFF) != 0:
            rel.append(off)
    return {"released_4411c4": rel,
            "released_4452fc": (f12 & 0xFFFFFFFF) != 0,
            "zeroed": rel + ([0x12] if (f12 & 0xFFFFFFFF) != 0 else []),
            "then": ("free_44dc8c", "448584_zero", "4480e0")}


def stdbutton_case9_43b2fc(block10_byte: int,
                           state4_byte: int) -> dict:
    """vehStdButton word9 (slice 295): testb $1,
    block+0x10 (@0x43b4b1-43b4b5) -> set words
    state+0x18=1, +0x16=1 (@0x43b4b7-43b4bf),
    call FUN_43b264 draw (@0x43b4c5); then
    testb $1, state+4 (@0x43b4ca-43b4ce):
    clear -> ret local (@0x43b685 je);
    set -> FUN_43b788(obj, dword[state])
    (@0x43b4d4-43b4d8), FUN_448080(obj,0xc8)
    (@0x43b4dd-43b4e4), ret local."""
    draw = (block10_byte & 1) != 0
    return {"draw_43b264": draw, "set_words16_18": draw,
            "tail": "ret_local" if (state4_byte & 1) == 0 else "788_8080"}


def stdbutton_case18_43b2fc(state0_dword: int) -> dict:
    """vehStdButton word18 (slice 295): FUN_
    43b788(obj=esi, edx=dword[state]) then ret
    local (@0x43b66b-43b674). Returns call seam."""
    return {"call": "43b788", "edx": state0_dword & 0xFFFFFFFF}


def draw_source_43b264(word16: int, ptr_a: int,
                       word1a: int, ptr_e: int,
                       ptr6: int) -> tuple:
    """FUN_43b264 draw source (slice 295): bx =
    word[state+0x16] (@0x43b273); !=0 -> esi =
    dword[state+0xa] (@0x43b27e), ==0 -> ret
    no call (@0x43b283); else draw A. bx==0:
    word[state+0x1a]!=0 (@0x43b28d) and
    dword[state+0xe]!=0 (@0x43b294-99) -> draw
    E; else dword[state+6]!=0 (@0x43b2a3-a8)
    -> draw it; else ret. Draw = FUN_448614
    (@0x43b2b2). Returns (label, ptr)."""
    if (word16 & 0xFFFF) != 0:
        return ("A", ptr_a & 0xFFFFFFFF) if (ptr_a & 0xFFFFFFFF) != 0 else (None, 0)
    if (word1a & 0xFFFF) != 0 and (ptr_e & 0xFFFFFFFF) != 0:
        return ("E", ptr_e & 0xFFFFFFFF)
    if (ptr6 & 0xFFFFFFFF) != 0:
        return ("6", ptr6 & 0xFFFFFFFF)
    return (None, 0)


def stdbutton_gate_43b2fc(word0: int, gate_ax: int) -> str:
    """vehStdButton gate (slice 294): di =
    word[block] (@0x43b30b); cmp $4,%di je
    dispatch (@0x43b311-43b315); else FUN_44858c
    (obj) (@0x43b317), eax==0 -> xor eax jmp
    epilogue ret 0 (@0x43b31e-43b324). Returns
    'dispatch' or 'ret0_gate'."""
    if (word0 & 0xFFFF) == 4:
        return "dispatch"
    return "ret0_gate" if (gate_ax & 0xFFFFFFFF) == 0 else "dispatch"


def stdbutton_case_43b2fc(word0: int):
    """vehStdButton case (slice 294): ax =
    word[block]-3 (@0x43b329-43b32c); cmp $0xf,
    %ax ja default (@0x43b32f-43b333, unsigned
    16-bit); jmp *JT @0x43b2bc (@0x43b33e).
    JT (words 3..18): 3->43b49e, 4->43b346,
    5->43b429, 8->43b5e3, 9->43b4b1,
    12->43b4f5, 13->43b58f, 16->43b633,
    18->43b66b, others (6,7,10,11,14,15,17)
    -> 43b680 default. Returns case address
    label, 'default_ret0', or None (ja)."""
    idx = ((word0 & 0xFFFF) - 3) & 0xFFFF
    if idx > 15:
        return None
    table = {3: "case_43b49e", 4: "init_43b346",
             5: "case_43b429", 8: "case_43b5e3",
             9: "case_43b4b1", 12: "case_43b4f5",
             13: "case_43b58f", 16: "case_43b633",
             18: "case_43b66b"}
    return table.get(idx + 3, "default_ret0")


def stdbutton_outcome_43b2fc(word0: int, gate_ax: int,
                             local_ret: int) -> dict:
    """vehStdButton outcome (slice 294): local
    [esp]=1 at entry (@0x43b306-43b30e); gate
    fail -> ret 0 direct (@0x43b322-43b324);
    ja/default -> [esp]:=0 ret 0 (@0x43b680-
    43b685); case end -> ret [esp] (@0x43b674).
    Returns {outcome, ret} (case ret seam)."""
    if stdbutton_gate_43b2fc(word0, gate_ax) == "ret0_gate":
        return {"outcome": "ret0_gate", "ret": 0}
    case = stdbutton_case_43b2fc(word0)
    if case is None or case == "default_ret0":
        return {"outcome": "ret0_default", "ret": 0}
    return {"outcome": "case", "ret": local_ret & 0xFFFFFFFF}


def stdbutton_init_fields_43b2fc(obj3c_word: int,
                                 obj40: int, obj44: int,
                                 obj48: int, obj4c: int,
                                 cbmp40: int, cbmp44: int,
                                 cbmp48: int, sprt4c: int) -> dict:
    """vehStdButton word4 init fields (slice 294):
    alloc=FUN_44dc6c(1,0x1e) (@0x43b346-43b355),
    alloc fail -> ret 0 (@0x43b35b-43b367);
    word[alloc+4]=word[obj+0x3c] (@0x43b371-375);
    dword[obj+0x40]!=0 -> dword[alloc+6]=
    cbmp(word[obj+0x40]) (@0x43b379-43b38f);
    +0x44 -> [alloc+0xa] (@0x43b392-43b3a8);
    +0x48 -> [alloc+0xe], word[alloc+0x1c]=1
    (@0x43b3ab-43b3c7); +0x4c -> FUN_4485d0+
    FUN_445244(word) -> [alloc+0x12]
    (@0x43b3ca-43b3ec). cbmp*/sprt* are call
    result seams. Returns field dict."""
    out = {"w4": obj3c_word & 0xFFFF,
           "has6": (obj40 & 0xFFFFFFFF) != 0,
           "has_a": (obj44 & 0xFFFFFFFF) != 0,
           "has_e": (obj48 & 0xFFFFFFFF) != 0,
           "has_12": (obj4c & 0xFFFFFFFF) != 0}
    if out["has6"]:
        out["v6"] = cbmp40 & 0xFFFFFFFF
    if out["has_a"]:
        out["va"] = cbmp44 & 0xFFFFFFFF
    if out["has_e"]:
        out["ve"] = cbmp48 & 0xFFFFFFFF
        out["w1c"] = 1
    if out["has_12"]:
        out["v12"] = sprt4c & 0xFFFFFFFF
    return out


def staticbar_case_42d454(word0: int):
    """vehStaticBar case select (slice 293): ax =
    word[block] (@0x42d45e); cmp $4 jb/jbe
    (@0x42d466-42d46c), cmp $5 je (@0x42d46e-
    42d472), cmp $3 je (@0x42d479-42d47d).
    Returns 3/4/5 or None (-> xor edi ret 0
    @0x42d587)."""
    w = word0 & 0xFFFF
    return w if w in (3, 4, 5) else None


def staticbar_ret_42d454(word0: int) -> int:
    """vehStaticBar return (slice 293): edi=1
    at entry (@0x42d461); cases 3/4/5 all paths
    reach ret with eax=edi=1 (@0x42d589, incl.
    case3 @0x42d57c); other words jmp 0x42d587
    xor edi,edi -> ret 0."""
    return 1 if staticbar_case_42d454(word0) is not None else 0


def staticbar_kind_42d454(obj3c_dword: int):
    """vehStaticBar case3 kind (slice 293):
    edx = dword[obj+0x3c] - 0x2ba2 (@0x42d508-
    42d50b); cmp $3,%edx ja default
    (@0x42d511-42d514), jmp *JT @0x42d444
    (@0x42d516) entries 0x42d51e,530,537,53e.
    Returns 0..3 or None (unsigned)."""
    k = (obj3c_dword - 0x2BA2) & 0xFFFFFFFF
    return k if k <= 3 else None


def staticbar_case0_scale_42d454(getter_eax: int) -> int:
    """vehStaticBar kind0 scale (slice 293):
    call FUN_416a74 (@0x42d51e); lea esi =
    eax*4; add esi,eax; add esi,esi
    (@0x42d523-42d52c) = eax*10. Returns u32."""
    return (getter_eax * 10) & 0xFFFFFFFF


def staticbar_clamp_pct_42d454(esi: int) -> int:
    """vehStaticBar percent clamp (slice 293):
    cmp $0x64,%esi jle keep (@0x42d545-42d548,
    signed); else esi=0x64 (@0x42d54a)."""
    return 100 if _s32(esi & 0xFFFFFFFF) > 100 else (esi & 0xFFFFFFFF)


def staticbar_pct_word_42d454(esp2_dword: int,
                              esi_clamped: int) -> int:
    """vehStaticBar percent word (slice 293):
    edx = sar16(dword[esp+2]) (@0x42d54f-553);
    edx *= esi (@0x42d556); eax=edx, sar31
    adjust, idiv 100 (@0x42d55e-563) = trunc
    div; word[esp+4]=ax (@0x42d565). Returns
    ax word; ax==0 -> ret 1 w/o FUN_448614."""
    prod = _sar16_hi(esp2_dword) * _s32(esi_clamped & 0xFFFFFFFF)
    q = abs(prod) // 100
    if prod < 0:
        q = -q
    return q & 0xFFFF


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


def deep_dest_words_447bc8(block_plus4: int,
                            block_plus6: int,
                            node_plus_e: int,
                            node_plus_10: int) -> tuple:
    """FUN_447bc8 deep pack destinations (slice 291):
    ebx = sar16(dword[block+6]) - sar16(dword[
    node+0x10]) (@0x447c64-447c75); edx =
    sar16(dword[block+4]) - sar16(dword[node+
    0xe]) (@0x447c77-447c82); eax = block+2,
    call FUN_44add0 (@0x447c84-447c87) which
    writes word[block+2]=dx, word[block+4]=bx
    (@0x44add0 pack2). Unlike slice-256
    init_deep_pack_447c64 (bx,dx args), returns
    destination words ((block+2),(block+4))."""
    bx, dx = init_deep_pack_447c64(block_plus4, block_plus6,
                                   node_plus_e, node_plus_10)
    return (dx & 0xFFFF, bx & 0xFFFF)


def deep_block12_apply_447bc8(byte12: int,
                              rect_contains_ax: int) -> int:
    """FUN_447bc8 block+0x12 bit (slice 291):
    ax = FUN_44b1f8(node+0x10, block+6)
    (@0x447c4a-447c55); ax!=0 -> orb $1,
    block+0x12 (@0x447c5a); ax==0 -> andb
    $0xfe, block+0x12 (@0x447c60). Returns full
    new byte (slice-256 helper returned bit)."""
    b = byte12 & 0xFF
    if (rect_contains_ax & 0xFFFF) != 0:
        return b | 1
    return b & 0xFE


def word6_leaf_dest_447b5c(node_plus_e: int,
                           node_plus_10: int) -> tuple:
    """Word-6 leaf destinations (slice 291):
    FUN_447b5c memset-zeroes its block then sets
    word0=6 (@0x447b79-447b8e), so block+4/+6
    dwords are 0 when FUN_447ca0 -> FUN_447bc8
    deep path packs: dest = (0-sar16(node+0xe),
    0-sar16(node+0x10)) at block+2/+4.
    Returns ((block+2) word, (block+4) word)."""
    return deep_dest_words_447bc8(0, 0, node_plus_e, node_plus_10)


def tail_block_word_447de8(mode_edx: int) -> int:
    """FUN_447de8 block word (slice 290): edi =
    edx arg (@0x447df0); memset local 0x14
    (@0x447df4-447dfd); word[esp] = di
    (@0x447e08). Returns mode & 0xffff."""
    return mode_edx & 0xFFFF


def tail_apply_447de8(obj_eax: int, mode_edx: int,
                      mask_ebx: int, apply_ret: int) -> dict:
    """FUN_447de8 tail apply (slice 290): esi =
    eax obj, ecx = ebx mask (@0x447dee-447df2);
    edx = local block ptr, ebx = ecx mask,
    eax = esi obj; call FUN_447ca0 (@0x447e02-
    447e0c); ret = apply result (pops preserve
    eax @0x447e11). From slice-288 apply:
    obj=dword[parent obj+2], mode=3, mask=1.
    Returns {obj, word0, mask, ret} seam."""
    return {"obj": obj_eax & 0xFFFFFFFF,
            "word0": tail_block_word_447de8(mode_edx),
            "mask": mask_ebx & 0xFFFFFFFF,
            "ret": apply_ret & 0xFFFFFFFF}


def filtered_walk_447e18(parents: list, leaf_results: list) -> dict:
    """FUN_447e18 filtered climb walk (slice 290):
    loop: call FUN_447bc8(eax=cur, edx=block
    word=cx from edx arg, ebx=edi mask from ebx
    arg) (@0x447e32-447e40); edx = eax result;
    cmp $1,%ax je done (@0x447e47-447e4b);
    ebx = dword[cur+2]; test je done
    (@0x447e4d-447e52); ecx = ebx next; jmp
    (@0x447e54-447e56). Ret eax = last result
    (@0x447e58). parents[i] = dword[cur+2]
    after call i (0 = stop); leaf_results[i] =
    eax per call. Returns {calls, ret,
    stopped_by}."""
    calls = 0
    ret = 0
    stopped = "exhausted"
    for i, ax in enumerate(leaf_results):
        calls = i + 1
        ret = ax & 0xFFFFFFFF
        if (ax & 0xFFFF) == 1:
            stopped = "ax1"
            break
        p = parents[i] if i < len(parents) else 0
        if (p & 0xFFFFFFFF) == 0:
            stopped = "null_parent"
            break
    return {"calls": calls, "ret": ret, "stopped_by": stopped}


def refresh_head_pack_447030(obj18w: int, obj1aw: int,
                              parent10w: int, parent12w: int,
                              dword1a: int, dword1c: int) -> tuple:
    """FUN_447030 head pack (slice 289): eax=
    dword[obj+0x1c] sar16 pushed (@0x44703a-
    447047); ax=word[obj+0x1a]+word[par+0x12]
    movswl bx (@0x447048-447052); ax=
    word[obj+0x18]+word[par+0x10] movswl dx
    (@0x447055-447061); cx=sar16(dword[obj+
    0x1a]) (@0x447059-44705e); pack to obj+0x10
    via FUN_44b0b0 (w0=dx,w1=bx,w2=cx,w3=stack).
    Parent = dword[obj+2]. Returns 4 words;
    then copy8 obj+0x18 rect -> obj+8
    (@0x44706c-447072, dst obj+8 src obj+0x18)."""
    return ((obj18w + parent10w) & 0xFFFF,
            (obj1aw + parent12w) & 0xFFFF,
            _sar16_hi(dword1a) & 0xFFFF,
            _sar16_hi(dword1c) & 0xFFFF)


def refresh_mode_447030(word6: int):
    """FUN_447030 mode dispatch (slice 289): ax=
    word[obj+6]; dec %eax; cmp $7,%ax ja skip
    (@0x447077-447080); and $0xffff, jmp *JT
    @0x447010. Modes 1..8 valid (JT entries
    0x4470fa,110,135,16b,192,1a5,1d8,093);
    else None (case adjustments skipped)."""
    idx = ((word6 & 0xFFFF) - 1) & 0xFFFF
    return idx + 1 if idx <= 7 else None


def refresh_halve_hi_447030(dword: int) -> int:
    """FUN_447030 trunc halve (slice 289):
    v=sar16(dword); sar $0x1f/sub/sar $1
    pattern (@0x44709c-4470a3 etc.) = trunc
    divide by 2 toward zero. Returns signed."""
    v = _sar16_hi(dword)
    return (v - (-1 if v < 0 else 0)) >> 1


def refresh_add_word_447030(obj_word: int,
                            parent_word: int) -> int:
    """FUN_447030 16-bit word add (slice 289):
    case1 x (word[obj+0x10]+word[par+0xc]
    @0x4470fd-447107), case5 y (par+0xe
    @0x447195-44719f), case4 both."""
    return (obj_word + parent_word) & 0xFFFF


def refresh_halve_x_447030(parent_a_dword: int,
                           obj_e_dword: int) -> int:
    """FUN_447030 halve-x (slice 289): cases
    2/6 x: halve(sar16(par+0xa)) + sar16
    (dword[obj+0xe]) (@0x447113-44712c,
    @0x4471a8-4471c1). Returns stored word."""
    return (_sar16_hi(obj_e_dword)
            + refresh_halve_hi_447030(parent_a_dword)) & 0xFFFF


def refresh_center_x_447030(parent_a_dword: int,
                            obj12_dword: int,
                            obj_e_dword: int) -> int:
    """FUN_447030 center-x (slice 289): cases
    3/7/8 x: ecx=halve(par+0xa)-halve(obj+0x12
    dword); edx=sar16(obj+0xe)+ecx
    (@0x447138-447162, @0x4471db-447208)."""
    ecx = (refresh_halve_hi_447030(parent_a_dword)
           - refresh_halve_hi_447030(obj12_dword))
    return (_sar16_hi(obj_e_dword) + ecx) & 0xFFFF


def refresh_case8_y_447030(parent_c_dword: int,
                           obj14_dword: int,
                           obj10_dword_updated: int) -> int:
    """FUN_447030 case8 y (slice 289): ecx=
    halve(par+0xc)-halve(dword[obj+0x14]);
    eax=sar16(dword[obj+0x10] UPDATED)+ecx
    (@0x4470c7-4470f1). Returns stored word."""
    ecx = (refresh_halve_hi_447030(parent_c_dword)
           - refresh_halve_hi_447030(obj14_dword))
    return (_sar16_hi(obj10_dword_updated) + ecx) & 0xFFFF


def refresh_tail_decision_447030(overlap_ax: int,
                                 clip_ax: int) -> str:
    """FUN_447030 tail gate (slice 289): overlap
    via FUN_44b2bc(obj+0x10, par+0x10)
    (@0x447214-447229); ax==0 -> assert call
    FUN_44abe0([0x47173c],1) (@0x44722b-447234)
    then ret 0; else clip via FUN_44b3ec
    (@0x44723e-44724a); ax!=0 -> ret 0
    (@0x4472a4 xor); ax==0 -> clip adjust."""
    if (overlap_ax & 0xFFFF) == 0:
        return "assert"
    return "ret0" if (clip_ax & 0xFFFF) != 0 else "clip"


def refresh_clip_adjust_447030(clip_dwords: tuple,
                               obj8w: int, objaw: int,
                               objcw: int, obje_w: int,
                               obj10w: int, obj12w: int,
                               obj14w: int, obj16w: int) -> tuple:
    """FUN_447030 clip adjust (slice 289):
    clip rect at esp, dword loads [esp],
    [esp+2], [esp+4], [esp+6]. w8 += clip0-
    w10 (@0x447253); wa += clip1-w12
    (@0x447263); wc -= (w14-clip2)
    (@0x447273); we -= (w16-clip3)
    (@0x447287). Then copy8 clip -> obj+0x10
    (@0x447297-44729f). Returns new (8,a,c,e)
    words (copy is copy8_words(clip words))."""
    c0, c1, c2, c3 = (d & 0xFFFFFFFF for d in clip_dwords)
    return ((obj8w + c0 - obj10w) & 0xFFFF,
            (objaw + c1 - obj12w) & 0xFFFF,
            (objcw - (obj14w - c2)) & 0xFFFF,
            (obje_w - (obj16w - c3)) & 0xFFFF)


def veh_handler_census(data: bytes, entries: list) -> dict:
    """Handler family census (slice 271): classify
    each (name, fn_va) entry by entry bytes.
    Returns {kind: count} plus gate3/stub0 name
    lists under 'gate3_names'/'stub0_names'."""
    counts = {}
    gate3 = []
    stub0 = []
    for name, fn in entries:
        off = pe_va_to_offset(data, fn)
        kind = "complex" if off is None else veh_handler_kind(
            data[off:off + 16])
        counts[kind] = counts.get(kind, 0) + 1
        if kind.startswith("gate3"):
            gate3.append(name)
        elif kind == "stub0":
            stub0.append(name)
    counts["gate3_names"] = gate3
    counts["stub0_names"] = stub0
    return counts


def dirty_splice_next_4422b5(right_minus1: int, next_x: int,
                             next_right: int,
                             node_right: int) -> tuple:
    """FUN_4421b0 splice step (slice 270): eax =
    [node] next (@0x4422af); loop: ebx =
    movswl word[next+4]; cmp %ebx,%ecx jle done
    (@0x4422b7-4422bd, signed right_minus1 <=
    next_x -> stop). bx = word[next+6]
    zero-extended; cmp word[node+6],%bx jbe
    skip-extend (@0x4422bf-4422c7, UNSIGNED
    next_right <= node_right -> keep); else
    word[node+6] = bx (@0x4422c9). Then splice
    + recycle (slice 269). Returns (stop,
    new_node_right)."""
    if right_minus1 <= next_x:
        return (True, node_right)
    if (next_right & 0xFFFF) > (node_right & 0xFFFF):
        return (False, next_right & 0xFFFF)
    return (False, node_right)


def _fold_upper_453cd7(byte: int) -> int:
    """FUN_453cd7 fold (slice 249 fix): byte in
    [0x41,0x5a] -> +0x20 (@0x453ce3-453ced / @0x453cf3-
    453cfd signed jl/jg on zero-extended byte)."""
    b = byte & 0xFF
    return b + 0x20 if 0x41 <= b <= 0x5A else b


def strcmpi_453cd7(a: bytes, b: bytes) -> int:
    """FUN_453cd7 case-insensitive compare (slice 249
    fix, R1-proved): per byte fold A-Z to lowercase on
    BOTH sides (@0x453cdb-453d00); first differing
    folded byte -> return folded_a - folded_b (full
    signed difference @0x453d0c-453d17, NOT normalized);
    simultaneous NUL -> 0. End-of-bytes = NUL."""
    i = 0
    while True:
        ba = a[i] if i < len(a) else 0
        bb = b[i] if i < len(b) else 0
        fa, fb = _fold_upper_453cd7(ba), _fold_upper_453cd7(bb)
        if fa != fb:
            return fa - fb
        if fa == 0:
            return 0
        i += 1


CURRENT_OBJ_WRITERS_4661EC = {
    0x426B9E: "init_446c40_result", 0x426C41: "clear_edx",
}
"""[0x4661ec] writers (slice 246): complete store census
(two sites); dozens of loads feed rect producers."""


def tick_accumulate_4019ea(accum_e4: int, delta: int,
                           gate_word: int) -> int:
    """Tick accumulator (slice 241): gated cmpw $0,
    [0x45e14c] jne skip @0x4019cb-4019d3; eax =
    FUN_444d10() - [0x46339c] (@0x4019d5-4019e6);
    [0x4635e4] dword += eax (@0x4019e0-4019ea). Reset
    site @0x40218e stores 0 (edi=0) after [0x4633b0] :=
    timer. Returns new accumulator dword (unchanged if
    gate nonzero)."""
    if (gate_word & 0xFFFF) != 0:
        return accum_e4 & 0xFFFFFFFF
    return (accum_e4 + delta) & 0xFFFFFFFF


def camera_rect_stage_4059e4(src_rect: tuple) -> tuple:
    """Camera rect staging (slice 242): FUN_44ae08 copies
    8 bytes [0x464334] -> [0x46431c] (@0x405783-40578d and
    @0x4059d9-4059e4), then flag word [0x45e23a] := 1
    (edi=1 @0x405788 store @0x405792; ecx=1 @0x4059e9 store
    @0x4059f5). Loader FUN_4045f4 consumes next frame via
    camera_load_4065ae. Returns (staged_rect, flag=1)."""
    return (tuple(src_rect), 1)


def camera_rect_zero_init_4045ff() -> tuple:
    """Loader camera-rect zero init (slice 242): FUN_44add0
    (eax=0x46431c, ebx=0, edx=0) @0x4045ff-404608 writes
    word0=0, word2=0 (44add0 stores @0x44adfc/@0x44adf8).
    Returns the two written words (0, 0)."""
    return (0, 0)


CAMERA_RECT_WRITERS_46431C = {
    0x4045FF: "zero_init_44add0", 0x405783: "stage_src334_flag1",
    0x4059E4: "stage_src334_flag1",
}
"""[0x46431c] camera rect writers (slice 242): complete
absolute-ref census (plus consumer 0x4065a9)."""


def point_add_clamp_405270(src_w0: int, src_w1: int, add_x: int,
                           add_y: int, gw: int, gh: int) -> tuple:
    """FUN_405270 point add+clamp (slice 240): same
    zero-extended adds (@0x405273-40527e). Clamp signed:
    edx<0 -> 0 (@0x405280-405286); edx >= gw (word
    [maphdr+4], jl keep @0x405288-40529c) -> gw-1.
    ebx<0 -> 0; ebx >= gh (word[maphdr+6]) -> gh-1
    (@0x40529f-4052bb). Stores low words in place
    (@0x4052be-4052c1). Returns (x, y) raw."""
    x = _s32((src_w0 & 0xFFFF) + _s32(add_x & 0xFFFFFFFF))
    y = _s32((src_w1 & 0xFFFF) + _s32(add_y & 0xFFFFFFFF))
    gwv, ghv = gw & 0xFFFF, gh & 0xFFFF
    if x < 0:
        x = 0
    elif x >= gwv:
        x = gwv - 1
    if y < 0:
        y = 0
    elif y >= ghv:
        y = ghv - 1
    return (x & 0xFFFF, y & 0xFFFF)


def spawn_kind_word_cc_413bd8(ebx_kind: int) -> int:
    """Spawn ctor +0xcc word (slice 235): ebx saved
    [esp+0x24] @0x413bea (kind arg, JT-dispatched
    ebx-5<=6 @0x413bf2-413c01); stored low word
    [esi+0xcc] @0x413d3e (eax=[esp+0x24] @0x413d3a).
    Returns ebx_kind & 0xffff."""
    return ebx_kind & 0xFFFF


def clone_kind_word_cc_43d729(src_word_1ee: int) -> int:
    """Clone +0xcc word (slice 235): ax =
    word[src+0x1ee] (@0x43d722); store [dst+0xcc]
    (@0x43d729). The +0x1ee source is itself unpacked
    from sar16(dword[template+0xca]) (@0x43d9e6-43d9ef).
    Returns src_word_1ee & 0xffff."""
    return src_word_1ee & 0xFFFF


def template_tie_word_11a_43da0c(src_byte_c1: int) -> int:
    """Tie word +0x11a (slice 235): ah=0 (@0x43da04);
    al = byte[src+0xc1] (@0x43da06); store ax
    [dst+0x11a] (@0x43da0c) — zero-extended byte.
    (+0x11c likewise from byte[src+0xc2] @0x43da13.)"""
    return src_byte_c1 & 0xFF


def kind_word_guarded_set_41a97a(current_cc: int,
                                 si_value: int) -> int:
    """Guarded +0xcc set (slice 235, R1-found): cmpw $9,
    word[obj+0xcc] je skip (@0x41a970-41a978); else
    word[obj+0xcc] := si (@0x41a97a). Kind 9 is sticky.
    Returns new +0xcc word."""
    if (current_cc & 0xFFFF) == 9:
        return current_cc & 0xFFFF
    return si_value & 0xFFFF


def tie_word_cond_set1_41412f(prev_word: int,
                              check4112b4_nonzero: bool) -> int:
    """Conditional +0x11a=1 (slice 235, R1-found):
    FUN_4112b4 test ax jne skip (@0x41412a-41412d);
    store movw $1,[obj+0x11a] (@0x41412f). Same store
    at 0x4159dc (wrapper, unconditional after FUN_431a70)
    and 0x415b1a (gated +0x11a==0 @0x415aed). Returns
    prev_word&0xffff if check nonzero else 1."""
    if check4112b4_nonzero:
        return prev_word & 0xFFFF
    return 1


def list_head_init_44e1a0(flags: int) -> dict:
    """FUN_44e1a0 head init (slice 236): ecx=eax head,
    esi=edx flags (@0x44e1a3-44e1a5); FUN_44fa50(head, 0,
    0x14) zero 20 bytes (@0x44e1a7-44e1ae); dword[head] :=
    esi flags (@0x44e1b3). Head layout {+0 flags, +4 elem
    size, +8 first, +0xc last, +0x10 count}. Returns the
    five dword fields."""
    return {0: flags & 0xFFFFFFFF, 4: 0, 8: 0, 12: 0, 16: 0}


def list_head_alloc_44e1bc(flags: int, alloc_ptr: int) -> dict:
    """FUN_44e1bc alloc+init head (slice 236): alloc 0x14
    via FUN_44dc20 (@0x44e1c2-44e1c7); 0 -> return 0
    (@0x44e1ce-44e1d0 je skip); else FUN_44fa50 zero 0x14
    (@0x44e1d2-44e1d9), dword[head] := esi flags
    (@0x44e1de), return head (@0x44e1e0)."""
    if (alloc_ptr & 0xFFFFFFFF) == 0:
        return {"head": 0, "success": False, "fields": None}
    fields = list_head_init_44e1a0(flags)
    return {"head": alloc_ptr & 0xFFFFFFFF, "success": True,
            "fields": fields}


LIST_HEADS_GLOBAL_44E1A0 = {
    0x4644CC: {"init": 0x4138A9, "flags": 4, "pair": 0x4644E0},
    0x465BC8: {"init": 0x41F56A, "flags": 4, "pair": 0x465BE0},
    0x468D9C: {"init": 0x43C3A3, "flags": 0, "pair": 0x468DB0},
}
"""Global list heads (slice 236): 0x4644cc/0x465bc8
initialized via FUN_44e1a0 with edx=4 (mov $4,%edx
@0x41389f/@0x41f560), each followed by a paired head
+0x14 (0x4644e0/0x465be0, also 44e1a0-init). 0x468d9c
initialized flags=0 in a head-row cluster @0x43c3dc
(neighbors 0x468d88/0x468db0/0x468dc4 also init'd
@0x43c417-43c436; R1-found)."""


UNIT_SORTKEY_WRITERS_413B28 = {
    0x413D3E: "cc_spawn_ctor_ebx", 0x43D729: "cc_clone_1ee",
    0x41A97A: "cc_guarded_si", 0x43DA0C: "tie_template_byte",
    0x41412F: "tie_set1_cond", 0x4159DC: "tie_set1_wrapper",
    0x415B1A: "tie_set1_gated",
}
"""Sort-key (+0xcc/+0x11a) writer census (slice 235)."""


def unit_query_40fbe0(rect_ok: bool, second_ok: bool) -> bool:
    """FUN_40fbe0(unit, query) (slice 201): rect test at
    unit+0x34 via FUN_44b1f8 (@0x40fbe6-40fbee); ax==0 returns
    0 immediately (@0x40fbf1); else FUN_4520b8(dword[unit+0x28],
    query) != 0 (@0x40fbf3-40fbf8) — polygon containment,
    seam here. (Its sibling FUN_40fbc0 uses rect at +0x2c and
    dword[unit+0x24] the same way, @0x40fbc6-40fbd8.)
    Short-circuit AND of the two seam results."""
    return bool(rect_ok and second_ok)


def clear_a2_indices(words_a2: list) -> list:
    """FUN_41181c clear pass (slice 200): indices whose
    word+0xa2 != 0 (zeroed @0x411818... cmpw/test @0x41182c-
    411836, movw $0 @0x411838); afterwards the query unit's
    +0xa2 := 1 (@0x411848, outside this decision)."""
    return [i for i, w in enumerate(words_a2) if (w & 0xFFFF) != 0]


def prune_head_until_match(points: list, target: tuple[int, int]) -> tuple[list, int, str]:
    """FUN_40e1b8 @0x40e1b8-0x40e1e1: walks the list at unit+0x30 from
    its head (=[unit+0x38]): while head exists and
    FUN_44ae30(target, [head])==0 (point unequal), unlink head via
    FUN_44e5a4 and re-read head. Stops on empty ('empty') or head
    equality ('match'). Returns (remaining_points, removed_count,
    reason). Points are (w0,w1) tuples compared low-16."""
    remaining = list(points)
    removed = 0
    while remaining:
        if point_words_equal(target, remaining[0]):
            return (remaining, removed, 'match')
        remaining.pop(0)
        removed += 1
    return (remaining, removed, 'empty')


QUEUE_SCAN_CAP = 0x5A        # FUN_40e314 node-loop cap ([arg1] < 0x5a signed)


def scan_nodes_40e314(nodes: list, flag: bool, count_ge1: bool) -> tuple[int, bool, int]:
    """FUN_40e314 @0x40e314-0x40e3ef scan. Args (by use): unit eax,
    list edx, sublist ecx, out-counter ptr ebp=[esp+0x24], out-word
    ptr=[esp+0x28]; ret 0xc. Returns (ret_eax_or_None_as_0, outword_set,
    counter):
    - [counter]=0, word[outword]=0, result_local=0.
    - FUN_44e708(list) < 1 (signed jge @0x40e342) -> ret 0 immediately
      (modelled count_ge1=False).
    - flag_local = FUN_416734(unit)!=0 and FUN_41cf84(that)!=0.
    - Walk head nodes while node!=0 and counter<90 (signed jl):
      ecx=[node]; FUN_40e46c(ecx, sublist): ax==0 -> queue-op path.
      ax!=0: if flag_local: FUN_40cc0c(ecx, sublist): ax==0 ->
      queue-op path; !=0 -> word[outword]=1, ret result_local.
      if not flag_local -> word[outword]=1, ret result_local.
      Queue-op path: FUN_40e4d4(...) call, counter++, result_local=1,
      node=[node+4].
    - Exhaustion -> ret result_local (1 iff any queue-op ran)."""
    if not count_ge1:
        return (0, False, 0)
    counter = 0
    result = 0
    for (pass46c, passcc0c) in nodes:
        if counter >= QUEUE_SCAN_CAP:
            break
        if pass46c and (not flag or passcc0c):
            return (result, True, counter)
        result = 1
        counter += 1
    return (result, False, counter)


def final_gate_40e3f4(count: int, c4105ac_result: int) -> tuple[int, int, tuple[int, int]]:
    """FUN_40e3f4 @0x40e3f4-0x40e46b (unit=eax, list=edx, aux=ebx).
    Returns (ret, cb_value, queue_codes): edi = FUN_4105ac(head_data,
    next_data) when FUN_44e708(list) > 1 (signed jg @0x40e411), else 0.
    Then two FUN_40e4d4 queue-ops into aux with ebx codes 5 and 6,
    ecx=edi callback value both times (@0x40e443/@0x40e45a). Always
    returns eax=1 (@0x40e45f) regardless of queue-op outcomes."""
    edi = c4105ac_result if count > 1 else 0
    return (1, edi, (5, 6))


def timer_arm_40df4c(flag_dx: int, w4c: int, dist1: int, state86: int, dist2: int) -> tuple[int, int | None]:
    """FUN_40df4c timer-arm @0x40df4c-0x40e03d (unit=esi, flag=dx).
    Returns (period_ms_armed_or_0, edi_or_None_if_untouched):
    - flag_dx==0 (@0x40df53 je) or word[unit+0x4c]!=0 (@0x40df5c jne)
      -> (0, None) exit @0x40e03d.
    - dist1 = FUN_40f850(FUN_415978([unit], unit+0x52)); dist1<100
      (signed jge @0x40df78 else far): state86==500 -> (0, None);
      else cancel old [unit+0x82] timer (FUN_443d84 if nonzero),
      [unit+0x86]=500, arm FUN_443c88(tick//500 trunc-div via
      sar31/idiv, 500, cb 0x40bf70, unit) -> [unit+0x82], edi=1
      -> (500, 1).
    - Far: dist2 (same call repeated) <=144 (signed jle @0x40dfe9)
      -> (0, 0) via xor edi @0x40e03b. state86==2000 -> (0, None).
      Else same arm with 2000 -> (2000, 0)."""
    if flag_dx == 0 or w4c != 0:
        return (0, None)
    if dist1 < 100:
        return (0, None) if state86 == 500 else (500, 1)
    if dist2 <= 144:
        return (0, 0)
    return (0, None) if state86 == 2000 else (2000, 0)


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


def node_check_40e46c(p: tuple[int, int], q: tuple[int, int], radius: int) -> int:
    """FUN_40e46c @0x40e46c-0x40e4d1 (p=eax, q=edx, radius=ebx).
    dx = word[p0]-word[q0], dy = word[p1]-word[q1] (zero-extended
    words, full-range diffs):
    - radius==1 (cmp eax,1 @0x40e48e): abs via cdq/xor/sub; ret 1 iff
      max(|dx|,|dy|) <= 1 (setle @0x40e4b5, Chebyshev).
    - else: ret 1 iff dx*dx+dy*dy < radius*radius (setl @0x40e4ca,
      signed 32-bit imul wrap on all products/sum)."""
    dx = (p[0] & 0xFFFF) - (q[0] & 0xFFFF)
    dy = (p[1] & 0xFFFF) - (q[1] & 0xFFFF)
    if radius == 1:
        return 1 if max(abs(dx), abs(dy)) <= 1 else 0
    lhs = _s32(_s32(dx * dx) + _s32(dy * dy))
    rhs = _s32(radius * radius)
    return 1 if lhs < rhs else 0


def los_dispatch_44fa70(p: tuple[int, int], q: tuple[int, int]) -> tuple[str, int, bool]:
    """FUN_44fa70 @0x44fa70 head (via FUN_40cc0c trampoline @0x40cc0c:
    ebx=0x404f04 handler pushed through). p=eax, q=edx->ecx.
    Returns (variant, step_sign, swapped):
    - Compare word[p1] vs word[q1] (16-bit signed jle @0x44fa7e);
      if p1>q1 swap p/q (eax<->ecx).
    - dx = sext(q0)-sext(p0) (movsx subs), dy = sar16([q]dword) -
      sar16([p]dword) == sext(q1)-sext(p1) post-swap (>=0).
    - dx>0: variant 'fadc' (FUN_44fadc ecx=1) iff dx>dy (signed
      jle @0x44faa2 else), else 'fb44' (FUN_44fb44 ecx=1 via
      @0x44fad4). dx<=0: edx=-dx; 'fadc' (ecx=-1) iff -dx>dy
      (@0x44fabc), else 'fb44' (ecx=-1).
    Walker bodies + solidity handler 0x404f04 UNVERIFIED."""
    swapped = False
    if _sext16(p[1]) > _sext16(q[1]):
        p, q = q, p
        swapped = True
    dx = _sext16(q[0]) - _sext16(p[0])
    dy = _sext16(q[1]) - _sext16(p[1])
    if dx > 0:
        return ('fadc' if dx > dy else 'fb44', 1, swapped)
    return ('fadc' if -dx > dy else 'fb44', -1, swapped)


def bresenham_walk(p: tuple[int, int], dx: int, dy: int, sign: int,
                   variant: str, handler_seq: list) -> tuple[int, int, tuple[int, int]]:
    """Bresenham walkers FUN_44fadc (x-major) @0x44fadc / FUN_44fb44
    (y-major) @0x44fb44. p = start point (words), dx/dy = post-swap
    deltas from FUN_44fa70 (dx may be passed signed; FUN_44fa70
    negates edx @0x44faba before both walker calls, so walkers see
    |dx| — counter/err/E all use dx_mag=abs(dx)), sign = ecx step
    (+1/-1), handler_seq = successive handler (0x404f04) ax results
    (truthy = clear); exhaustion treated as 0 (assumption). Returns
    (ret, steps, final_point) where steps counts post-initial
    handler probes:
    - Copy p to local (FUN_44ae08). fadc: err=2dy-dx_mag,
      E=2(dy-dx_mag), counter=dx_mag. fb44: err=2dx_mag-dy,
      E=2(dx_mag-dy), counter=dy.
    - Initial handler(local): 0 -> (0, 0, p).
    - Loop: counter-=1; ==-1 -> (1, steps, local) success.
      err<0: err += 2*dy (fadc) / 2*dx_mag (fb44). Else: other axis
      +1 (16-bit), err += E. Major axis += sign (16-bit word add).
      handler(local): 0 -> (0, steps+1, local)."""
    local = [p[0] & 0xFFFF, p[1] & 0xFFFF]
    seq = list(handler_seq)
    idx = 0

    def probe() -> int:
        nonlocal idx
        r = seq[idx] if idx < len(seq) else 0
        idx += 1
        return 1 if r else 0

    dxm = abs(dx)
    if variant == 'fadc':
        err, step_e, counter = 2 * dy - dxm, 2 * (dy - dxm), dxm
    else:
        err, step_e, counter = 2 * dxm - dy, 2 * (dxm - dy), dy
    if probe() == 0:
        return (0, 0, tuple(local))
    steps = 0
    while True:
        counter -= 1
        if counter == -1:
            return (1, steps, tuple(local))
        steps += 1
        if err < 0:
            err += 2 * dy if variant == 'fadc' else 2 * dxm
        else:
            if variant == 'fadc':
                local[1] = (local[1] + 1) & 0xFFFF
            else:
                local[0] = (local[0] + sign) & 0xFFFF
            err += step_e
        if variant == 'fadc':
            local[0] = (local[0] + sign) & 0xFFFF
        else:
            local[1] = (local[1] + 1) & 0xFFFF
        if probe() == 0:
            return (0, steps, tuple(local))


def tile_clear_404f04(map_bytes: bytes, x: int, y: int, width: int) -> int:
    """Solidity handler 0x404f04 @0x404f04-0x404f6e (point=eax).
    idx = (sext(y)-1) * (word[maphdr+4] & 0xffff) + (sext(x)-1),
    base = [0x45e240]. Scans a 2x2 block (cols idx,idx+1 then
    row-advance idx += width-1, rows ebx=0,1): first byte with
    bit0==0 -> return 1 (clear); all four bit0 set -> return 0.
    x/y are the already sign-extended point coords."""
    idx = (y - 1) * width + (x - 1)
    for _row in range(2):
        for _col in range(2):
            if (map_bytes[idx] & 1) == 0:
                return 1
            idx += 1
        idx += width - 1
    return 0


def best_match_4105ac(chunks: list, target: int, aux_nonzero: bool) -> int:
    """FUN_4105ac best-score search @0x4105ac-0x410666 (obj=eax,
    target=edx, aux=ebx). chunks = [(obj_id, node_first_dwords,
    ok403cb0, a403de4, b403a54, bonus403ba0), ...] abstracting the
    [obj+0x44] chunk list (chunk->[+0xc] node chain [+4]; node id =
    [[node]]). Returns bestobj (0 if none):
    - best=0x7fffffff, bestobj=0. [obj+0x44]==0 -> return 0.
    - Per node: id==target (full dword cmp @0x4105e9) -> next node.
      FUN_403cb0(obj) ax==0 -> next. aux==0 -> return obj now
      (@0x4105fd-0x410601).
    - score = 100*FUN_403de4(obj,aux) + FUN_403a54(obj,[aux])
      (imul 0x64 @0x41060c; lea sum @0x410618); FUN_403ba0(obj)!=0
      -> score += 0x186a0 (@0x410627). All 32-bit wrap.
    - score==0 (test edx,edx @0x41062d) -> return obj now.
    - score < best UNSIGNED (jae @0x410638 skip) -> best=score,
      bestobj=obj. Next chunk =[chunk+4] @0x41064c."""
    best, bestobj = 0x7FFFFFFF, 0
    for (obj, nodes, ok, a403de4, b403a54, bonus) in chunks:
        for nid in nodes:
            if (nid & 0xFFFFFFFF) == (target & 0xFFFFFFFF):
                continue
            if not ok:
                continue
            if not aux_nonzero:
                return obj
            score = (100 * a403de4 + b403a54) & 0xFFFFFFFF
            if bonus:
                score = (score + 0x186A0) & 0xFFFFFFFF
            if score == 0:
                return obj
            if score < best:
                best, bestobj = score, obj
    return bestobj


def scorer_ok_403cb0(node_ids: list, id_a: int, id_b: int) -> int:
    """FUN_403cb0 @0x403cb0 (obj=eax, id_a=edx->ecx, id_b=ebx->esi):
    walks [obj+0xc] chain counting nodes with [[node]]==id_a OR
    ==id_b (full-dword/cmps @0x403cc3/@0x403cc7); returns 1 iff
    count>1 (setg @0x403cd6)."""
    cnt = sum(1 for n in node_ids if (n & 0xFFFFFFFF) in (id_a & 0xFFFFFFFF, id_b & 0xFFFFFFFF))
    return 1 if cnt > 1 else 0


def scorer_lookup_dist_403de4(entries: list, aux_first: int) -> int:
    """FUN_403de4 @0x403de4 (obj=eax, aux=edx->ecx): walks [obj+0xc];
    first node with [node data]==[aux] (dword cmp @0x403df3) ->
    FUN_40f850(node_data+4, aux+4) result (supplied per-entry as
    dist_value); none -> 0. entries = [(first_dword, dist_value)]."""
    for (first, dist_value) in entries:
        if (first & 0xFFFFFFFF) == (aux_first & 0xFFFFFFFF):
            return dist_value
    return 0


def scorer_vtbl70(result: int) -> int:
    """FUN_403a54 @0x403a54: tail dispatch call dword[obj+0x70]
    (eax=obj preserved); result abstracted as input."""
    return result


def scorer_bonus_403ba0(word22: int) -> int:
    """FUN_403ba0 @0x403ba0: returns word[obj+0x22] (mov ax; upper
    eax untouched — callers test ax)."""
    return word22 & 0xFFFF


def acquire_416d30(gate4155c4: bool, mode: int, chain_ok_all: bool, thresh124: int,
                   candidates: list) -> tuple[str, int | None]:
    """Proximity acquisition FUN_416d30 @0x416d30-0x416e38 (unit=eax).
    candidates = [(w74, ok415258_zero, ok416cd4_zero, wcc, dist2,
    dist2_after_issue), ...] over the [[unit+0xf2]+0x6c] list.
    Returns (outcome, threshold_used_or_None):
    - FUN_4155c4(unit)==0 -> ('none', None).
    - threshold ebp = [unit+0x124]; if mode==1 ([unit+0xee]) and the
      [unit+0xd6] chain (41cc20/41d028/41d1b4 all nonzero) fails ->
      ebp=0x31 (49) @0x416d9f.
    - Walk: skip unless word[cand+0x74]==1, FUN_415258==0,
      FUN_416cd4(cand,0x1000)==0, word[cand+0xcc]!=5, and
      FUN_40f850(unit+0xf6, cand+0xf6) < ebp (signed jge skip
      @0x416e00).
    - First match: FUN_416eb0 click-issue, then dist2_after<0x19
      (signed jge @0x416e1c) -> also FUN_416e3c. Outcomes
      'issue+416e3c' / 'issue'. No match -> 'none' (threshold kept)."""
    if not gate4155c4:
        return ('none', None)
    threshold = 49 if (mode == 1 and not chain_ok_all) else thresh124
    for (w74, z415258, z416cd4, wcc, dist2, dist2_after) in candidates:
        if w74 != 1 or not z415258 or not z416cd4 or wcc == 5:
            continue
        if dist2 >= threshold:
            continue
        return ('issue+416e3c' if dist2_after < 0x19 else 'issue', threshold)
    return ('none', threshold)


RETALIATE_RANGE2 = 0x384    # FUN_416e3c squared-dist gate (900)


def retaliate_scan_416e3c(unit_id: int, candidates: list) -> list:
    """FUN_416e3c @0x416e3c-0x416e9f (unit=edi). Walks the
    [[unit+0xf2]+0x6c] list; per candidate (obj_id, w74,
    gate4155c4_ok, dist2): skip if obj==unit, word[obj+0x74]!=0,
    FUN_4155c4(obj)==0, or FUN_40f850(unit+0xf6, obj+0xf6) >= 0x384
    (signed jge @0x416e82). Else issue FUN_416eb0(obj, edx=unit,
    ebx=1) and CONTINUE walking. Returns issued obj ids in order."""
    issued = []
    for (obj, w74, gate_ok, dist2) in candidates:
        if obj == unit_id or w74 != 0 or not gate_ok:
            continue
        if dist2 >= RETALIATE_RANGE2:
            continue
        issued.append(obj)
    return issued


def unit_gate_4155c4(c40be48_ax: int, c415258_ax: int, w10a: int,
                     c41583c_ax: int, c415248_ax: int, w116: int,
                     w11c: int, w11e: int, c40be18_ax: int, mode_ee: int) -> int:
    """FUN_4155c4 @0x4155c4-0x415648 (unit=edx). Returns 1 iff ALL hold
    (short-circuit order as listed; any failure -> 0 @0x415645):
    FUN_40be48([unit+0x68]) ax==0; FUN_415258(unit) ax==0;
    word[unit+0x10a]==0; FUN_41583c(unit) ax!=0 (je -> 0);
    FUN_415248(unit) ax==0; word[unit+0x116]==0;
    word[unit+0x11c]==0; word[unit+0x11e]==0;
    FUN_40be18([unit+0x68]) ax==0; dword[unit+0xee]!=0."""
    if c40be48_ax != 0:
        return 0
    if c415258_ax != 0:
        return 0
    if (w10a & 0xFFFF) != 0:
        return 0
    if (c41583c_ax & 0xFFFF) == 0:
        return 0
    if c415248_ax != 0:
        return 0
    if (w116 & 0xFFFF) != 0 or (w11c & 0xFFFF) != 0 or (w11e & 0xFFFF) != 0:
        return 0
    if c40be18_ax != 0:
        return 0
    return 1 if mode_ee != 0 else 0


def queue_pred_40be48(state433f38: int, w80: int) -> int:
    """FUN_40be48 @0x40be48 (owner=[unit+0x68]): eax=FUN_433f38(owner);
    eax==2 (cmp @0x40be50) -> ret 0; else ret word[owner+0x80]."""
    return 0 if state433f38 == 2 else (w80 & 0xFFFF)


def queue_pred_40be18(count: int) -> int:
    """FUN_40be18 @0x40be18: count=FUN_44e708(owner+4); ret setg
    count>0 (signed test @0x40be20)."""
    return 1 if count > 0 else 0


def queue_first_40be28(count: int, first_data: int) -> int:
    """FUN_40be28 sibling @0x40be28: count=FUN_44e708(owner+4);
    count>0 (signed jle @0x40be35 else) -> [[owner+0xc]] first data;
    else 0x16."""
    return first_data if count > 0 else 0x16


def game_flag_433f50(g434: int, g438: int, g43c: int) -> int:
    """FUN_433f50 @0x433f50-0x433f96 over globals [0x461434]/[0x461438]/
    [0x46143c] (getters FUN_433f38/FUN_433f40/FUN_433f48 are plain
    loads). Returns 1 iff g434==2, or (g434==0 and g438==1), or
    (g434==1 and g43c==1); else 0."""
    if g434 == 2:
        return 1
    if g434 == 0 and g438 == 1:
        return 1
    return 1 if (g434 == 1 and g43c == 1) else 0


def game_flag_433f98(g434: int, g438: int, g43c: int) -> int:
    """FUN_433f98 @0x433f98-0x433fcd: like FUN_433f50 but WITHOUT the
    g434==2 term: 1 iff (g434==0 and g438==1) or (g434==1 and
    g43c==1); else 0."""
    if g434 == 0 and g438 == 1:
        return 1
    return 1 if (g434 == 1 and g43c == 1) else 0


def game_state_initial() -> tuple[int, int, int]:
    """Init @0x433b99-0x433baf: edx=2 stored to [0x461434], [0x461438],
    [0x46143c] (all three globals = 2)."""
    return (2, 2, 2)


def game_state_set(state: tuple[int, int, int], which: int, value: int) -> tuple[int, int, int]:
    """State setter census (Ei.exe byte-scan for 0x461434/38/3c refs):
    g434 writers: A3 [g434],eax @0x433d37/@0x433ea8; mov [g434],edx
    @0x433ba3(init)/@0x433d93; C7 imm1 @0x433dc9/@0x433de0.
    g438 writers: mov [g438],edx @0x433ba9(init); setter
    mov [g438],ecx @0x433efb. g43c writers: mov [g43c],edx
    @0x433baf(init); setter mov [g43c],ecx @0x433f2d;
    mov [g43c],esi @0x4346b9. which 0/1/2 selects global."""
    s = list(state)
    s[which] = value
    return tuple(s)


def map_grid_alloc_size(word4: int, word6: int) -> int:
    """Map grid allocation @0x40487f-0x404898: ebp = movzx word[maphdr+6]
    * word[maphdr+4] (both &0xffff); FUN_44dc20(ebp) alloc (0 fail ->
    delay path); [0x45e240]=base. Grid then memcpy-filled (209+ bytes
    idiom @0x4048c9) from loader buffer esi, resource types 0x270d/
    0x270f opened after (@0x4048df/@0x404811). maphdr global
    [0x464344] census: 65 refs, mostly readers; address pushed
    @0x40463b (push 0x464344) into loader; store-back writers
    89 3d @0x404df3/@0x404e53."""
    return (word4 & 0xFFFF) * (word6 & 0xFFFF)


MAP_LOAD_IDS = (1, 0x270F, 0x270D)   # FUN_4411c4 edx ids in loader chain


def maphdr_words_from_snapshot(snap: bytes) -> tuple[int, int]:
    """Maphdr snapshot stores @0x404731-0x40474e: FUN_443174 fills local
    struct at esp; word[maphdr+0] = u16 at snap+4 (low16 of dword
    [esp+4]), word[maphdr+2] = u16 at snap+6 (low16 of unaligned
    dword [esp+6]). Returns (w_at_0, w_at_2)."""
    w0 = snap[4] | (snap[5] << 8)
    w2 = snap[6] | (snap[7] << 8)
    return (w0, w2)


CBMP_TYPE = 0x706D6263       # 'cbmp' LE dword used by FUN_440db8


def cbmp_resource_request(res_id: int) -> tuple[int, int]:
    """FUN_440db8 @0x440db8 (handle=eax, id=edx): ebx=0x706d6263
    ('cbmp'), edx &= 0xffff, call FUN_440dcc(find). Returns
    (type_dword, id_word)."""
    return (CBMP_TYPE, res_id & 0xFFFF)


def snapshot8_copy(src_words: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """FUN_443174 @0x443174 (dst=eax, src=edx): register shuffle then
    FUN_44b0c8 8-byte copy (@0x44b0c8, slice 84). Modelled as the
    copy8_words passthrough over the four source words."""
    return copy8_words(src_words)


RESOURCE_NODE_MAGIC = 0x50414D42   # [node+0x2c] 'BMAP' LE store @0x440ead


def resource_node_fill(info_dword4: int, info_byte14: int, info_word8: int,
                       info_byte15: int, info_flags_c: int, info_word16: int,
                       handle44334c: int, payload18: int) -> dict:
    """FUN_440dcc node fill @0x440e39-0x440eed (48B node at esi=edi).
    info = FUN_44334c out-struct at [esp]. Returns field dict:
    - f08 = dword[info+4]; f0c = byte[info+0xe]&0xff.
    - f10 = magic div8: trunc0(((word[info+8]&0xffff) *
      (byte[info+0xe]&0xff)) / 8) (sar31/shl3/sbb/sar3 @0x440e86-93).
    - f14 = byte[info+0xf]&0xff; f18 = word 0 then |=8 if
      byte[info+0xc]&2, |=4 if &1; f1a = word[info+0x10] if
      byte[info+0xc]&1 else 0; f1c = handle (FUN_44334c result);
    - f20 = info_base+0x18 payload ptr (abstracted as payload18);
    - f2c = 0x50414d42."""
    f18 = 0
    if info_flags_c & 2:
        f18 |= 8
    if info_flags_c & 1:
        f18 |= 4
    return {
        'f08': info_dword4,
        'f0c': info_byte14 & 0xFF,
        'f10': _trunc_div((info_word8 & 0xFFFF) * (info_byte14 & 0xFF), 8),
        'f14': info_byte15 & 0xFF,
        'f18': f18,
        'f1a': (info_word16 & 0xFFFF) if (info_flags_c & 1) else 0,
        'f1c': handle44334c,
        'f20': payload18,
        'f2c': RESOURCE_NODE_MAGIC,
    }


RESOURCE_HANDLE_MAGIC = 0x52474D52   # [handle+0x1c] 'RMGR' LE check @0x443362


def resource_find_44334c(entries: list, type_dword: int, id_word: int,
                         handle_ok: bool, type_ok: bool) -> tuple:
    """FUN_44334c find @0x44334c-0x44353a (handle=esi, type=ebp,
    idword=ebx->[esp+0x28], ecx->[esp+0x20]). entries =
    [(type_dword, id_word, field_e, field_12)] over [handle+0x10]
    chain {data@0, next@8}. Returns (entry_index_or_None, delay,
    out1, out2):
    - handle==0 or dword[handle+0x1c]!=0x52474d52 -> delay
      FUN_44abe0(0x2719,[0x471500]) ret 0 (modelled handle_ok=False).
    - FUN_4439dc(type)==0 -> same delay ret 0 (type_ok=False).
    - Search: type dword cmp @0x4433af and id WORD cmp @0x4433b3
      (cx vs word[data+4]); match -> entry byte+0x17 &= 0xfe,
      word+0x18++ refcount, FUN_44e9b8 move; out1=[entry+0xe]+4
      (@0x44351d, if out1 ptr nonnull), out2=[entry+0x12]
      (@0x44352d, if out2 ptr nonnull); ret entry.
    - No match -> load path (memset 0x1a local @0x4433e6):
      (None, False, None, None)."""
    if not handle_ok or not type_ok:
        return (None, True, None, None)
    for i, (t, wid, fe, f12) in enumerate(entries):
        if (t & 0xFFFFFFFF) == (type_dword & 0xFFFFFFFF) and (wid & 0xFFFF) == (id_word & 0xFFFF):
            return (i, False, fe + 4, f12)
    return (None, False, None, None)


TYPE_FLAG_TABLE = 0x45DE98   # 256-byte flag table base (FUN_4439dc)


def type_valid_4439dc(type_dword: int, flags256: bytes) -> int:
    """FUN_4439dc @0x4439dc (type=eax): for each of the 4 LE bytes
    b_i of type: idx=(b_i+1)&0xff; test byte[0x45de98+idx],8 — any
    clear -> ret 0; all set -> ret 1."""
    for shift in (0, 8, 16, 24):
        idx = (((type_dword >> shift) & 0xFF) + 1) & 0xFF
        if (flags256[idx] & 8) == 0:
            return 0
    return 1


def type_string_443a48(type_dword: int) -> bytes:
    """FUN_443a48 sibling @0x443a48: copies the 4 LE bytes of type to
    buffer 0x471518 + terminating NUL (dec edx loop). Returns the
    5-byte buffer content."""
    return struct.pack('<I', type_dword & 0xFFFFFFFF) + b'\x00'


FLAG_TABLE_FILEOFF = 0x5C898   # VA 0x45de98 via DGROUP (VA 0x45c000, raw 0x5aa00)


def flag_table_from_exe(exe: bytes) -> bytes:
    """Extract the 256-byte type-flag table at VA 0x45de98 from the
    shipped Ei.exe image (static .data, no runtime init writer found
    in census)."""
    return exe[FLAG_TABLE_FILEOFF:FLAG_TABLE_FILEOFF + 256]


def flag_bit3_present(idx: int) -> bool:
    """In the shipped table, bit3 (0x08) is set exactly for indices
    33..127 (95 entries; values 12 across 34..127, 10 at 33)."""
    return 33 <= idx <= 127


def find_load_decision(c453410_ok: bool, alloc_ok: bool, read_exact: bool,
                       node_ok_first: bool, node_ok_retry: bool) -> str:
    """FUN_44334c miss path @0x4433e6-0x4434f3 decisions. Returns:
    - FUN_453410(handle,type,id,out@esp+0x24) != 0 -> 'ret0' (no delay).
    - size=[esp+0x1c]; FUN_44dc6c(1,size) alloc fail -> 'ret0-delay'
      (FUN_44abe0 0x2710/[0x471500]).
    - FUN_453448 read != size -> free + 'ret0'.
    - FUN_44e3b0(handle+4, 0x1a) node ok -> 'created'; fail ->
      FUN_443718(0x26,0x1a) then retry: ok -> 'created', fail ->
      'ret0-delay'."""
    if not c453410_ok:
        return 'ret0'
    if not alloc_ok:
        return 'ret0-delay'
    if not read_exact:
        return 'ret0'
    if node_ok_first or node_ok_retry:
        return 'created'
    return 'ret0-delay'


def find_entry_template(type_dword: int, id_word: int, handle: int, size: int,
                        buf_word0: int, buf_ptr: int, node_ptr: int) -> dict:
    """Entry template struct (0x1a bytes at esp, memset 0 first)
    @0x44347c-0x4434fb: +0x00 type dword, +0x04 idword word,
    +0x06 handle dword, +0x0a node self-ptr dword (stored post-alloc
    @0x4434fb), +0x0e buf dword (alloc ptr, overlapping stores),
    +0x12 size-4 dword, +0x16 (buf_word0 & 3) word, +0x18 word 1.
    Overlapping byte ranges modelled per-field as written."""
    return {
        'f00_type': type_dword,
        'f04_idword': id_word & 0xFFFF,
        'f06_handle': handle,
        'f0a_node': node_ptr,
        'f0e_buf': buf_ptr,
        'f12_size_m4': size - 4,
        'f16_bufword_and3': buf_word0 & 3,
        'f18_one': 1,
    }


def file_locate_453410(seek_ret: int, handle_1c: int, handle_22: int) -> tuple[int, int | None, int | None]:
    """FUN_453410 @0x453410-0x453445 (handle=esi, idword=ebx&0xffff,
    out_size=ecx, stack out16). Returns (ret, size_out, word22_out):
    FUN_4535bc(...)!=0 -> (seek_ret, None, None) after FUN_44ad44
    cleanup. ==0: [handle+0x30]=[handle+0x1c], [out_size]=same,
    word[stack_out16]=word[handle+0x22], byte[handle+0x38]|=8,
    ret 0."""
    if seek_ret != 0:
        return (seek_ret, None, None)
    return (0, handle_1c, handle_22 & 0xFFFF)


def file_read_453448(flag38_bit3: bool, remaining30: int, want: int, fread_result: int) -> tuple[int, int, bool]:
    """FUN_453448 @0x453448-0x453492 (handle=eax, buf=esi(edx),
    size=ebx). Returns (ret, new_remaining, bit3_still_set):
    - byte[handle+0x38]&8==0 -> delay FUN_44abe0(3,[0x4726fc]),
      ret 0, remaining unchanged.
    - clamp: want>remaining (unsigned jbe) -> want=remaining.
      [handle+0x30]=remaining-want; ==0 -> byte+0x38 &= 0xf7.
    - FUN_451bfb(1, buf, want_clamped, [handle]) -> ret."""
    if not flag38_bit3:
        return (0, remaining30, False)
    clamped = min(want & 0xFFFFFFFF, remaining30 & 0xFFFFFFFF)
    new_remaining = (remaining30 - clamped) & 0xFFFFFFFF
    return (fread_result, new_remaining, new_remaining != 0)


def file_seek_4535bc(flags38: int, entries: list, qtype: int, qid: int,
                     fread_items: int) -> tuple[str, int | None, bool]:
    """FUN_4535bc @0x4535bc-0x453670 (handle=esi=eax, type=ecx=edx,
    idword=bx). entries = [(type_dword, id_word, offset_dword)] over
    the [handle+0xc] chain {data@0, next@4} (BLK0 DIR-like records).
    Returns (outcome, seek_offset, latch_bit4):
    - Gate: not (flags&1) or (flags&0x10) -> 'gate' (delay
      FUN_44abe0(3,[0x4726fc]); ret = its result, nonzero abstracted).
    - Search type dword + id word; no match -> 'miss' (delay code 2
      with (type,id) via FUN_453b2c, ret abstracted nonzero).
    - Hit: FUN_4554ac(file, offset=[entry+6], 0) seek, then
      FUN_451bfb(buf=handle+0x18, count=1, size=0x10, file=[handle]):
      items==1 -> ('ok', offset, False) ret 0; else 'read-error'
      with byte[handle+0x38] |= 0x10 latch + delay 0x2717."""
    if not (flags38 & 1) or (flags38 & 0x10):
        return ('gate', None, False)
    for (t, wid, off) in entries:
        if (t & 0xFFFFFFFF) == (qtype & 0xFFFFFFFF) and (wid & 0xFFFF) == (qid & 0xFFFF):
            if fread_items == 1:
                return ('ok', off, False)
            return ('read-error', off, True)
    return ('miss', None, False)


def file_contains_453674(flags38: int, entries: list, qtype: int, qid: int) -> int:
    """Sibling @0x453674-0x4536bd: same flag gate + [handle+0xc]
    search as FUN_4535bc, no file I/O. Hit -> 1; miss or gate fail
    -> 0 (gate fail delays FUN_44abe0(3,[0x4726fc]) then ret 0)."""
    if not (flags38 & 1) or (flags38 & 0x10):
        return 0
    for (t, wid, off) in entries:
        if (t & 0xFFFFFFFF) == (qtype & 0xFFFFFFFF) and (wid & 0xFFFF) == (qid & 0xFFFF):
            return 1
    return 0


def fread_451bfb(file_flags_c: int, size: int, count: int, bytes_read: int) -> tuple[int, bool]:
    """FUN_451bfb @0x451bfb-0x451df9 Watcom fread (buf=eax pushed,
    size=edx pushed, count=ebx, file=ecx=ebp). Returns
    (ret_items, error_bit0x20_set):
    - [file+0xc]&1==0: FUN_45514d(4), byte[file+0xc]|=0x20,
      unlock, ret 0 -> (0, True).
    - total=(size*count)&0xffffffff (imul @0x451c37)==0: unlock,
      ret 0 (no latch, divisor never reached) -> (0, False).
    - Else buffered/direct copy of up to total bytes; tail
      xor edx,edx; eax=bytes_read; div esi=size (@0x451ded-451df1)
      -> (bytes_read // size, False). bytes_read is the caller-
      supplied seam (incl. 0x1a text-EOF stop @0x451dc6)."""
    if not (file_flags_c & 1):
        return (0, True)
    if ((size & 0xFFFFFFFF) * (count & 0xFFFFFFFF)) & 0xFFFFFFFF == 0:
        return (0, False)
    return (bytes_read // (size & 0xFFFFFFFF), False)


def open_search_440bb0(flags_bx: int, global_461cc8: int, param_edx: int,
                       w2_sar16: int, w4_sar16: int, vtable18_ok: bool,
                       vtable7c_ok: bool, alloc_ok: bool, node_ok: bool) -> tuple[str, int | None, int | None]:
    """FUN_440bb0 @0x440bb0-0x440d8a (handle=esi=eax, param=edi=edx,
    flags word bx saved [esp+0x74]; [esp+0x70]=1 init). Returns
    (outcome, alloc_size, node_flag):
    - edi = param_edx or 8 if 0 (@0x440bc8).
    - Open path iff global word [0x461cc8]==0 and flags&2:
      vtable+0x18 on [0x469090] fail -> fall through to alloc path
      (slot70 stays 1); vtable+0x7c fail -> release + ret 0
      ('open-fail0'); FUN_440b24(handle,edi,0,0) null -> release +
      ret 0 ('open-fail0'); ok -> byte[node+0x18]|=2,
      dword[node+0x28]=openstruct, slot70=0, tail rets node
      ('open-ok', None, 2).
    - Alloc path (flags&2==0, global!=0, or vtable18 fallthrough):
      size = ((w2_sar16 * w4_sar16 * edi) & 0xffffffff) >> 3
      (imul,imul,shr3 @0x440d2b-36); FUN_44dc6c(1,size) fail ->
      delay 0x2710 ret 0 ('alloc-fail0', size, None);
      FUN_440b24(handle,edi,buf,size) null -> ret 0
      ('alloc-node0', size, None); ok -> byte[node+0x18]|=1
      ('alloc-ok', size, 1)."""
    edi = param_edx if param_edx != 0 else 8
    if global_461cc8 == 0 and (flags_bx & 2):
        if vtable18_ok:
            if not vtable7c_ok or not node_ok:
                return ('open-fail0', None, None)
            return ('open-ok', None, 2)
        # vtable18 fail: fall through to alloc path below
    size = ((w2_sar16 * w4_sar16 * edi) & 0xFFFFFFFF) >> 3
    if not alloc_ok:
        return ('alloc-fail0', size, None)
    if not node_ok:
        return ('alloc-node0', size, None)
    return ('alloc-ok', size, 1)


def node_build_440b24(buf_ecx: int, handle_w2_sar16: int, handle_w4_sar16: int,
                      param_ebx: int, size_edx: int, alloc_ok: bool) -> dict | None:
    """FUN_440b24 @0x440b24-0x440baf (handle=edi=eax, param=esi=ebx,
    buf=ecx, size=ebp=edx): 48B 'BMAP' node builder (sibling of
    slice-109 FUN_440dcc fill). Returns None on alloc fail
    (FUN_44dc6c(1,0x30) null -> delay 0x2710/[0x4714b8] ret 0).
    Else dict: esi = param_ebx or 8 if 0; node+0x20=buf_ecx;
    node+0x08=((w2*w4*esi)&0xffffffff)>>3 (imul,imul,shr3);
    node+0x14=0; node+0x0c=esi; node+0x00..07=copy8(handle[0..7])
    via FUN_44b0c8; node+0x1c=0; word[node+0x18]=0;
    node+0x2c=0x50414d42; node+0x10=size_edx."""
    if not alloc_ok:
        return None
    esi = param_ebx if param_ebx != 0 else 8
    return {
        'plus08_size': ((handle_w2_sar16 * handle_w4_sar16 * esi) & 0xFFFFFFFF) >> 3,
        'plus0c_param': esi,
        'plus10_sizearg': size_edx,
        'plus14_zero': 0,
        'plus18_word': 0,
        'plus1c_zero': 0,
        'plus20_buf': buf_ecx,
        'plus2c_magic': RESOURCE_NODE_MAGIC,
        'copy8_from_handle': True,
    }


def file_find_first_4536c0(flags38: int, entries: list, qtype: int) -> tuple[str, int | None, int | None]:
    """FUN_4536c0 @0x4536c0-0x453727 (handle=esi=eax, type=ecx=edx,
    out_id=ebx ptr). entries = [(type_dword, id_word, offset)]
    over [handle+0xc] chain {data@0, next@4}. Returns
    (outcome, out_id_word, cursor_index):
    - byte[handle+0x38]&0x10 set -> 'gate' (delay
      FUN_44abe0(3,[0x4726fc]), ret abstracted; NOTE no bit0 test,
      unlike FUN_4535bc/453674).
    - First type-dword match: word[out]=word[entry+4],
      [handle+0x34]=node index, ret 0 -> ('ok0', id_word, idx).
    - No match / empty chain: [handle+0x34]=0, delay code 2 via
      FUN_453b2c(type) -> ('miss', None, None)."""
    if flags38 & 0x10:
        return ('gate', None, None)
    for i, (t, wid, off) in enumerate(entries):
        if (t & 0xFFFFFFFF) == (qtype & 0xFFFFFFFF):
            return ('ok0', wid & 0xFFFF, i)
    return ('miss', None, None)


def file_find_next_453728(flags38: int, entries: list, qtype: int,
                          cursor_idx: int | None) -> tuple[str, int | None, int | None]:
    """FUN_453728 @0x453728-0x453782 find-next iterator (handle=esi,
    type=ecx=edx, out_id=ebx). Cursor = [handle+0x34] node index
    (None = null). Returns (outcome, out_id_word, cursor_index):
    - flags&0x10 -> 'gate' (delay 3; cursor unchanged).
    - Cursor null, cursor.next null, or no later type match ->
      'end' (delay 0x2718/[0x4726fc]; cursor unchanged).
    - Scan from cursor+1; hit: word[out]=id, [handle+0x34]=that
      node -> ('ok0', id_word, idx)."""
    if flags38 & 0x10:
        return ('gate', None, cursor_idx)
    if cursor_idx is None or cursor_idx + 1 >= len(entries):
        return ('end', None, cursor_idx)
    for i in range(cursor_idx + 1, len(entries)):
        t, wid, off = entries[i]
        if (t & 0xFFFFFFFF) == (qtype & 0xFFFFFFFF):
            return ('ok0', wid & 0xFFFF, i)
    return ('end', None, cursor_idx)


MISS_TYPE_BUFFER = 0x4728D0   # scratch buffer for FUN_453b2c


def miss_type_string_453b2c(type_dword: int) -> tuple[int, bytes]:
    """FUN_453b2c @0x453b2c-0x453b5e (type=eax): stores eax to stack
    scratch, copies its 4 LE bytes to buffer 0x4728d0 (edx=4 dec
    loop), writes NUL at +4, returns eax=0x4728d0. Same shape as
    FUN_443a48 (slice 111) with a different scratch buffer. Caller
    stack arg (idword in FUN_4535bc miss, 0 in FUN_4536c0 miss) is
    ignored by the callee (plain ret; caller cleans). Returns
    (buffer_addr, 5-byte buffer content)."""
    return (MISS_TYPE_BUFFER, struct.pack('<I', type_dword & 0xFFFFFFFF) + b'\x00')


def retry_reclaim_443718(target_eax: int, flag_461dd8_old: int,
                         frees_a: list, frees_b: list) -> tuple[int, int]:
    """FUN_443718 @0x443718-0x4437b9 (target=ecx=eax; per-entry freed
    amounts from FUN_4437bc supplied as seam lists frees_a/frees_b).
    Returns (ret_sum_ebx, new_flag_461dd8):
    - target==0 (@0x443795): sum ALL of list A ([0x47150c], next@4)
      with edx=0 per entry; flag word untouched. -> (sumA, old).
    - target!=0: newflag = (old word==0) ? 1 : 0 (sete/store
      @0x443728-35); list A if newflag else list B ([0x471510],
      next@8). Walk: BEFORE each entry, unsigned cmp target,sum:
      sum>target (above) stops; else sum+=free (call FUN_4437bc
      with edx=target). Empty list -> sum 0. Returns final sum."""
    target = target_eax & 0xFFFFFFFF
    flag_old = flag_461dd8_old & 0xFFFF
    if target == 0:
        return (sum(frees_a) & 0xFFFFFFFF, flag_old)
    new_flag = 1 if flag_old == 0 else 0
    lst = frees_a if new_flag == 1 else frees_b
    total = 0
    for f in lst:
        if total > target:
            break
        total = (total + f) & 0xFFFFFFFF
    return (total, new_flag)


def evict_4437bc(handle_ok: bool, target_edx: int, entries: list) -> tuple[int, list]:
    """FUN_4437bc @0x4437bc-0x4438ec (handle=ebp=eax, target=esi=edx).
    entries = [(flag_byte_0x17, size_dword_0x12)] over the
    [handle+0xc] chain {data@0, next@4}. Returns (ret_sum,
    evicted_indices):
    - Gate: handle==0 or dword[handle+0x1c]!=0x52474d52 -> (0, []).
    - target==0 (@0x4437f0): evict EVERY entry with flag&1: free
      [entry+0xe] (FUN_44dc8c), unlink (FUN_44e5a4), sum +=
      size+4 each. -> (sum & 0xffffffff, flagged indices).
    - target!=0 (@0x44382e): candidates = flagged entries with
      size>=target (cmp esi,edi; ja skip when target>size
      @0x443844); pick SMALLEST such size, first wins ties (jae
      keeps incumbent @0x44384f). Found -> evict that one only,
      ret size+4.
    - No candidate (@0x44388c fallback): cap=(target*8)&0xffffffff;
      walk in order, BEFORE each entry while sum<cap (jb
      @0x4438de) evict flagged entries (sum+=size+4)."""
    if not handle_ok:
        return (0, [])
    target = target_edx & 0xFFFFFFFF
    if target == 0:
        idx = [i for i, (fl, sz) in enumerate(entries) if fl & 1]
        total = sum((entries[i][1] + 4) for i in idx) & 0xFFFFFFFF
        return (total, idx)
    best = None
    for i, (fl, sz) in enumerate(entries):
        if not (fl & 1):
            continue
        if (sz & 0xFFFFFFFF) < target:
            continue
        if best is None or (sz & 0xFFFFFFFF) < (entries[best][1] & 0xFFFFFFFF):
            best = i
    if best is not None:
        return (((entries[best][1] & 0xFFFFFFFF) + 4) & 0xFFFFFFFF, [best])
    cap = (target * 8) & 0xFFFFFFFF
    total = 0
    idx = []
    for i, (fl, sz) in enumerate(entries):
        if not (total < cap):
            break
        if fl & 1:
            idx.append(i)
            total = (total + ((sz & 0xFFFFFFFF) + 4)) & 0xFFFFFFFF
    return (total, idx)


def fseek_4554ac(flags_c: int, flags_d: int, whence: int, offset: int,
                 buffered4: int, wide_ret: int, inbuffer_ok: bool,
                 lseek_ok: bool) -> tuple[int, int | None]:
    """FUN_4554ac @0x4554ac-0x45559f Watcom fseek (file=ecx=eax,
    offset=esi=edx, whence=ebx; flags_c=byte[file+0xc],
    flags_d=byte[file+0xd], buffered4=dword[file+4]). Returns
    (ret, lseek_offset): ret 0 success / -1 fail (unlock on both).
    - flags_c&6 != 0: wide byte flags_d&0x10 set -> FUN_455c0c:
      ret!=0 always fails -1 (whence!=0, or whence==0 offset>=0,
      or errno9 for offset<0 @0x4554dd); ret==0 -> raw-offset
      lseek path @0x4554fd. Narrow: whence==1 adjusts
      offset-buffered4 (buffer reset), then lseek.
    - flags_c&6 == 0: whence dispatch @0x455526: 0 (SEEK_SET via
      FUN_458ff4/FUN_45546a seam) / 1 (SEEK_CUR via FUN_45546a
      seam, lseek offset-buffered4 on miss) / 2 (SEEK_END, raw
      offset, clears flag 0x10) -> inbuffer hit ret 0 no lseek,
      else FUN_455d47 lseek ret lseek_ok?0:-1. whence>2 unsigned
      -> errno9 (FUN_45514d(9)) ret -1."""
    if flags_c & 6:
        if flags_d & 0x10:
            if wide_ret != 0:
                return (-1, None)
            return (0 if lseek_ok else -1, offset)
        adj = offset - buffered4 if whence == 1 else offset
        return (0 if lseek_ok else -1, adj)
    if whence == 0:
        if inbuffer_ok:
            return (0, None)
        return (0 if lseek_ok else -1, offset)
    if whence == 1:
        if inbuffer_ok:
            return (0, None)
        return (0 if lseek_ok else -1, offset - buffered4)
    if whence == 2:
        return (0 if lseek_ok else -1, offset)
    return (-1, None)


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


def grow_scorer(count7: int, count8: int, count9: int, div10: int, div14: int, div18: int) -> int:
    """FUN_435160: choose Grub morph target among Warrior(7)/Thinker(8)/
    Hunter(9) by smallest scaled population score (counts from
    FUN_417934 living-kind census; divisors are dword fields
    [cur+0x10]/[cur+0x14]/[cur+0x18] of the current-alien global).
    Strict-less-than selection: ties fall through to 7 (Warrior);
    8 wins only if strictly smallest, then 9 if strictly smallest."""
    s7 = grow_score(count7, div10)
    s8 = grow_score(count8, div14)
    s9 = grow_score(count9, div18)
    if s8 < s7 and s8 < s9:
        return 8
    if s9 < s7 and s9 < s8:
        return 9
    return 7


def parse_view(p: bytes) -> View:
    if len(p) != 296:
        raise AssetsError(f"view payload must be 296 bytes, got {len(p)}")
    return View(name=_cstr(p[0:32], "view name"), rest=p[32:])


def parse_pobj_template(p: bytes) -> PobjTemplate:
    if len(p) != 172:
        raise AssetsError(f"pobj payload must be 172 bytes, got {len(p)}")
    return PobjTemplate(name=_cstr(p[0:32], "pobj name"),
                        f32=struct.unpack_from("<H", p, 32)[0], f34=struct.unpack_from("<H", p, 34)[0],
                        desc=_cstr(p[36:], "pobj desc"))


def parse_wtyp(p: bytes) -> Wtyp:
    if len(p) != 68:
        raise AssetsError(f"wtyp payload must be 68 bytes, got {len(p)}")
    return Wtyp(name=_cstr(p[0:32], "wtyp name"), fields=struct.unpack_from("<18H", p, 32))


def parse_patr(p: bytes) -> Patr:
    if len(p) != 88:
        raise AssetsError(f"patr payload must be 88 bytes, got {len(p)}")
    return Patr(f0=struct.unpack_from("<H", p, 0)[0], name=_cstr(p[2:34], "patr name"),
                fields=struct.unpack_from("<27H", p, 34))


# --- Spawn template assignment (player.c spawn path, Ei.exe 0x41451c -> ctor 0x413bd8) ---
# lply.f46 (u16@+46) is the patr template id: spawn seeks 'patr' id=f46
# (0x414535 mov bx,[edx+0x2e]). Ctor switch on f46 (0x413bf2, jump table
# 0x413ba8) forces portrait sprite_a for alien kinds 5,6,7,8,9,11.
# Initial in-game sequence id (ctor 0x413ded): (patr.fields0 << 3) +
# variant + 1000, where variant = lply.role, except roles 8/9 which the
# engine randomizes via FUN_43fa07()%8 (0x414574). patr.fields[0] equals
# the patr entry id except Mechanic/Cook/Janitor (37/38/39 -> 27).
ALIEN_PATR_PORTRAITS = {5: 12000, 6: 12001, 7: 12002, 8: 12003, 9: 12004, 11: 12006}


def is_alien_kind(f46: int) -> bool:
    """True if lply f46 selects an alien patr kind (engine ctor switch)."""
    return f46 in ALIEN_PATR_PORTRAITS


def alien_portrait_id(f46: int) -> int | None:
    """Forced portrait cbmp id for alien kinds, else None (colonist kinds
    keep their authored lply.sprite_a portrait)."""
    return ALIEN_PATR_PORTRAITS.get(f46)


def spawn_variant(role: int, rand_value: int = 0) -> int:
    """Spawn variant word (slice 195, FUN_414568-414585 + ctor
    store @0x413d11): spawn reads lply role word @+8; roles 8/9
    -> FUN_43fa07() idiv 8 remainder (C semantics: sign of the
    dividend, magnitude <8); any other role -> the role word
    verbatim (u16 zero-extended mov). rand_value is the
    FUN_43fa07 result seam (default 0)."""
    if role in (8, 9):
        r = abs(rand_value) % 8
        return -r if rand_value < 0 else r
    return role & 0xFFFF


def spawn_sseq_id(patr_fields0: int, role: int) -> int:
    """Initial sprite sequence id for a spawn: 1000 +
    8*patr_fields0 + spawn_variant(role) (ctor @0x413ded-413e01
    reads unit word+0x12 (fields0) and word+0xfa (variant),
    shl3/add/1000). Deterministic mapping: roles 8/9 use
    rand_value 0 -> variant 0."""
    return 1000 + 8 * patr_fields0 + spawn_variant(role, 0)


def write_png(path: Path, width: int, height: int, rows: list[bytes], channels: int = 3) -> None:
    if channels not in (3, 4):
        raise AssetsError(f"channels must be 3 (RGB) or 4 (RGBA), got {channels}")
    if len(rows) != height or any(len(r) != width * channels for r in rows):
        raise AssetsError("rows shape does not match width/height/channels")

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + r for r in rows)
    color_type = 2 if channels == 3 else 6
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 6))
           + chunk(b"IEND", b""))
    Path(path).write_bytes(png)


def cbmp_to_png_bytes(c: Cbmp, palette: bytes) -> tuple[int, int, list[bytes], int]:
    """Returns (width, height, rows, channels): plain -> RGB (3),
    rowtable -> RGBA (4) with palette index 0 transparent."""
    w, h = c.width, c.height
    if c.pixels is None or len(c.pixels) != w * h:
        raise AssetsError(f"{c.variant} cbmp pixels not decoded")
    rows = []
    if c.variant == "plain":
        for y in range(h):
            src = c.pixels[y * w:(y + 1) * w]
            row = bytearray(w * 3)
            for x, ix in enumerate(src):
                row[x * 3:x * 3 + 3] = palette[ix * 3:ix * 3 + 3]
            rows.append(bytes(row))
        return w, h, rows, 3
    if c.variant == "rowtable":
        for y in range(h):
            src = c.pixels[y * w:(y + 1) * w]
            row = bytearray(w * 4)
            for x, ix in enumerate(src):
                row[x * 4:x * 4 + 3] = palette[ix * 3:ix * 3 + 3]
                row[x * 4 + 3] = 0 if ix == 0 else 255
            rows.append(bytes(row))
        return w, h, rows, 4
    raise AssetsError(f"unknown cbmp variant {c.variant!r}")


def _entries(path: Path):
    return blk0.parse_file(path)


def _payload(data: bytes, e: blk0.Entry) -> bytes:
    return data[e.payload_offset:e.data_offset + e.size]


def _refuse_originals(out: Path) -> None:
    originals = (Path(__file__).resolve().parent.parent / "Jogo original").resolve()
    try:
        Path(out).resolve().relative_to(originals)
    except ValueError:
        return
    raise AssetsError(f"refusing to write into the original game directory: {out}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("scen"); p.add_argument("files", nargs="+", type=Path)
    p = sub.add_parser("cbmp-info"); p.add_argument("files", nargs="+", type=Path)
    p = sub.add_parser("snd8"); p.add_argument("file", type=Path); p.add_argument("outdir", type=Path)
    p = sub.add_parser("save"); p.add_argument("files", nargs="+", type=Path)
    p = sub.add_parser("font-png")
    p.add_argument("file", type=Path); p.add_argument("out", type=Path)
    p.add_argument("--font", type=int, required=True, help="font entry id")
    p.add_argument("--text", type=str, default="Enemy Infestation")
    p.add_argument("--palette-id", type=int, default=None)
    p.add_argument("--scale", type=int, default=3)
    p = sub.add_parser("sseq-png")
    p.add_argument("file", type=Path); p.add_argument("out", type=Path)
    p.add_argument("--id", type=int, required=True); p.add_argument("--group", type=int, default=None)
    p.add_argument("--palette-id", type=int, default=None); p.add_argument("--palette-group", type=int, default=None)
    p = sub.add_parser("templates"); p.add_argument("files", nargs="+", type=Path)
    p.add_argument("--limit", type=int, default=5, help="entries printed per type per file (default 5)")
    p = sub.add_parser("entities"); p.add_argument("files", nargs="+", type=Path)
    p.add_argument("--limit", type=int, default=10, help="entries printed per type per file (default 10)")
    p = sub.add_parser("map-overlay")
    p.add_argument("file", type=Path); p.add_argument("out", type=Path)
    p.add_argument("--scen", type=Path, default=None, help="scenario file: draw lply (green) / lwea (cyan) spawns")
    p = sub.add_parser("cbmp-png")
    p.add_argument("file", type=Path); p.add_argument("out", type=Path)
    p.add_argument("--index", type=int, default=None)
    p.add_argument("--id", type=int, default=None); p.add_argument("--group", type=int, default=None)
    p.add_argument("--palette-id", type=int, default=None); p.add_argument("--palette-group", type=int, default=None)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "scen":
            for f in args.files:
                blk, data = _entries(f)
                try:
                    scen_entry = blk.entry("scen", 0)
                except KeyError:
                    raise AssetsError(f"{f}: no scen entry")
                s = parse_scen(_payload(data, scen_entry))
                counts: dict[str, int] = {}
                for e in blk.entries:
                    if e.type not in blk0.SPECIAL:
                        counts[e.type] = counts.get(e.type, 0) + 1
                print(f"{f.name}: kind={s.kind} title={s.title!r} version={s.version!r} entries={counts}")
            return 0
        if args.cmd == "cbmp-info":
            for f in args.files:
                blk, data = _entries(f)
                variants: dict[str, int] = {}
                for e in blk.entries:
                    if e.type == "cbmp":
                        v = parse_cbmp(_payload(data, e)).variant
                        variants[v] = variants.get(v, 0) + 1
                print(f"{f}: cbmp variants={variants}")
            return 0
        if args.cmd == "snd8":
            _refuse_originals(args.outdir)
            blk, data = _entries(args.file)
            args.outdir.mkdir(parents=True, exist_ok=True)
            n = 0
            for e in blk.entries:
                if e.type != "snd8":
                    continue
                write_wav(args.outdir / f"{e.index:04d}_snd8_{e.group}_{e.id}.wav",
                          parse_snd8(_payload(data, e)))
                n += 1
            print(f"{args.file}: wrote {n} snd8 WAVs (22050 Hz 8-bit mono) to {args.outdir}")
            return 0
        if args.cmd == "sseq-png":
            _refuse_originals(args.out)
            blk, data = _entries(args.file)
            try:
                seq_entry = blk.entry("sseq", args.id, args.group)
            except KeyError:
                raise AssetsError(f"{args.file}: no sseq id={args.id} group={args.group}")
            seq = parse_sseq(_payload(data, seq_entry))
            try:
                sheet_entry = blk.entry("cbmp", seq.sheet_id)
            except KeyError:
                raise AssetsError(f"{args.file}: sseq {args.id} sheet cbmp id={seq.sheet_id} not found")
            sheet = parse_cbmp(_payload(data, sheet_entry))
            if sheet.width != seq.width:
                raise AssetsError(f"sseq {args.id} frame width {seq.width} != sheet width {sheet.width}")
            nframes = sheet_frame_count(sheet.height, seq.height)
            pals = [x for x in blk.entries if x.type == "pal0"]
            pal_entry = next((x for x in pals if (args.palette_id is None or x.id == args.palette_id)
                              and (args.palette_group is None or x.group == args.palette_group)), None)
            if pal_entry is None:
                raise AssetsError(f"{args.file}: pal0 id={args.palette_id} group={args.palette_group} not found")
            palette = parse_palette(_payload(data, pal_entry))
            _sw, _sh, sheet_rows, _ch = cbmp_to_png_bytes(sheet, palette)
            # Filmstrip: sheet frames (stacked vertically) side by side.
            # Frame-record selection/order semantics are UNVERIFIED; all sheet frames shown in order.
            fw, fh = seq.width, seq.height
            strip_rows = []
            for y in range(fh):
                row = bytearray()
                for fi in range(nframes):
                    src = sheet_rows[fi * fh + y]
                    if _ch == 4:
                        row += src[:fw * 4]
                    else:  # RGB -> RGBA opaque
                        for x in range(fw):
                            row += src[x * 3:x * 3 + 3] + b"\xff"
                strip_rows.append(bytes(row))
            write_png(args.out, fw * nframes, fh, strip_rows, 4)
            print(f"{args.file} sseq id={args.id} sheet cbmp id={seq.sheet_id} "
                  f"{nframes} frames {fw}x{fh} -> filmstrip {fw * nframes}x{fh} -> {args.out}")
            return 0
        if args.cmd == "font-png":
            _refuse_originals(args.out)
            blk, data = _entries(args.file)
            try:
                fe = blk.entry("font", args.font)
            except KeyError:
                raise AssetsError(f"{args.file}: no font id={args.font}")
            font = parse_font(_payload(data, fe))
            try:
                se = blk.entry("cbmp", font.sheet_id)
            except KeyError:
                raise AssetsError(f"{args.file}: font sheet cbmp id={font.sheet_id} not found")
            sheet = parse_cbmp(_payload(data, se))
            pals = [x for x in blk.entries if x.type == "pal0"]
            pal_entry = next((x for x in pals if args.palette_id is None or x.id == args.palette_id), None)
            if pal_entry is None:
                raise AssetsError(f"{args.file}: pal0 id={args.palette_id} not found")
            palette = parse_palette(_payload(data, pal_entry))
            if not args.text:
                raise AssetsError("font-png requires non-empty --text")
            w, h, rows = render_text(font, sheet, palette, args.text)
            if args.scale > 1:
                big = []
                for r in rows:
                    rb = bytearray()
                    for i in range(0, len(r), 4):
                        rb += r[i:i + 4] * args.scale
                    big.extend([bytes(rb)] * args.scale)
                rows, w, h = big, w * args.scale, h * args.scale
            write_png(args.out, w, h, rows, 4)
            print(f"{args.file} font id={args.font} sheet cbmp={font.sheet_id} "
                  f"text={args.text!r} -> {args.out} ({w}x{h})")
            return 0
        if args.cmd == "save":
            parsers = {"sggm": parse_sggm, "sgpl": parse_sgpl, "sgwp": parse_sgwp, "sgpo": parse_sgpo,
                       "sgex": parse_sgex, "sgrm": parse_sgrm, "sggl": parse_sggl, "sgmd": parse_sgmd}
            for f in args.files:
                blk, data = _entries(f)
                print(f"== {f.name}")
                counts: dict[str, int] = {}
                parsed: dict[int, object] = {}
                for e in blk.entries:
                    if e.type in parsers:
                        parsed[e.index] = parsers[e.type](_payload(data, e))  # validate every sg entry
                        counts[e.type] = counts.get(e.type, 0) + 1
                        if e.type == "sggm":
                            v = parsed[e.index]
                            print(f" sggm: tick_ms={v.tick_ms} title={v.title!r} comms_lines={len(v.comms)}")
                            for line in v.comms[:5]:
                                print(f"   {line}")
                print(f" counts: {counts}")
                for e in blk.entries:
                    if e.type == "sgpl":
                        v = parsed[e.index]
                        print(f"  sgpl id={e.id} {v.name!r} job={v.job!r} hp={v.health} "
                              f"grid=({v.grid_x},{v.grid_y}) sprites=({v.sprite_a},{v.sprite_b}) tag={v.tag}")
            return 0
        if args.cmd == "templates":
            parsers = {"sprt": parse_sprt, "sseq": parse_sseq, "weft": parse_weft, "mind": parse_mind,
                       "view": parse_view, "pobj": parse_pobj_template, "wtyp": parse_wtyp, "patr": parse_patr}
            for f in args.files:
                blk, data = _entries(f)
                print(f"== {f.name}")
                for t, parser in parsers.items():
                    ents = [e for e in blk.entries if e.type == t]
                    if not ents:
                        continue
                    print(f" {t}: {len(ents)}")
                    for e in ents[:args.limit]:
                        v = parser(_payload(data, e))
                        if t == "sprt":
                            desc = f"sseq={v.sseq_id} fields=({v.f0},{v.f2},{v.f4},{v.f8})"
                        elif t == "sseq":
                            desc = f"delay={v.delay} {v.width}x{v.height} program={len(v.program)}B sheet={v.sheet_id}"
                        elif t == "mind":
                            desc = f"slots={v.slots[:6]}..."
                        elif t == "pobj":
                            desc = f"name={v.name!r} desc={v.desc[:40]!r}"
                        else:
                            desc = f"name={v.name!r}" + (f" type={v.gtype}" if t == "weft" else "")
                        print(f"  id={e.id} {desc}")
            return 0
        if args.cmd == "entities":
            parsers = {"lply": parse_lply, "lwea": parse_lwea, "lpob": parse_lpob, "alie": parse_alie, "goal": parse_goal}
            for f in args.files:
                blk, data = _entries(f)
                print(f"== {f.name}")
                for t, parser in parsers.items():
                    ents = [e for e in blk.entries if e.type == t]
                    if not ents:
                        continue
                    print(f" {t}: {len(ents)}")
                    for e in ents[:args.limit]:
                        v = parser(_payload(data, e))
                        if t == "lply":
                            desc = (f"grid=({v.grid_x},{v.grid_y}) room={v.room} role={v.role} "
                                    f"name={v.name!r} tag={v.tag!r} sprite=({v.sprite_a},{v.sprite_b})")
                        elif t == "lwea":
                            desc = (f"type={v.type_idx} template={v.template!r} room={v.room} "
                                    f"grid=({v.grid_x},{v.grid_y}) fields={v.fields} flags=({v.flag28},{v.flag30})")
                        elif t == "lpob":
                            desc = (f"type={v.type_idx} template={v.template!r} xy=({v.x},{v.y}) "
                                    f"flags12={v.flags12} f14={v.f14} f16={v.f16} f28={v.f28}")
                        elif t == "alie":
                            desc = f"f0={v.f0} stats={list(v.stats)} f18={v.f18} f20={v.f20} flags={v.flags} f24={v.f24}"
                        else:
                            desc = (f"type={v.gtype} text={v.text!r} room={v.room_ref!r} "
                                    f"refs={[t for _o, t in v.refs[:4]]}")
                        print(f"  id={e.id} {desc}")
            return 0
        if args.cmd == "map-overlay":
            _refuse_originals(args.out)
            blk, data = _entries(args.file)
            mapd = parse_mapd(_payload(data, blk.entry("mapd", 0)))
            pals = [x for x in blk.entries if x.type == "pal0"]
            if not pals:
                raise AssetsError(f"{args.file}: no pal0 palette")
            palette = parse_palette(_payload(data, pals[0]))
            floor = None
            for e in sorted((x for x in blk.entries if x.type == "cbmp"), key=lambda x: -x.size):
                c = parse_cbmp(_payload(data, e))
                if c.variant == "plain" and (c.width, c.height) == (mapd.width, mapd.height):
                    floor = c
                    break
            if floor is None:
                raise AssetsError(f"{args.file}: no plain cbmp matching mapd {mapd.width}x{mapd.height}")
            W, H, rows, _ch = cbmp_to_png_bytes(floor, palette)
            img = bytearray(b"".join(rows))
            w = W

            def setpx(x, y, rgb):
                if 0 <= x < w and 0 <= y < H:
                    i = (y * w + x) * 3
                    img[i:i + 3] = bytes(rgb)

            def line(x0, y0, x1, y1, rgb):
                n = max(abs(x1 - x0), abs(y1 - y0), 1)
                for t in range(n + 1):
                    setpx(round(x0 + (x1 - x0) * t / n), round(y0 + (y1 - y0) * t / n), rgb)

            def cross(x, y, rgb, r=2):
                for dy in range(-r, r + 1):
                    for dx in range(-r, r + 1):
                        if abs(dx) + abs(dy) <= r:
                            setpx(x + dx, y + dy, rgb)

            MAGENTA, YELLOW, RED, GREEN, CYAN = (255, 0, 255), (255, 255, 0), (255, 0, 0), (0, 255, 0), (0, 255, 255)
            for e in blk.entries:
                if e.type == "room":
                    pts = parse_room(_payload(data, e)).points
                    for i in range(len(pts)):
                        x0, y0 = pts[i]
                        x1, y1 = pts[(i + 1) % len(pts)]
                        line(x0, y0, x1, y1, MAGENTA)
                elif e.type == "door":
                    d = parse_door(_payload(data, e))
                    cross(d.x, d.y, YELLOW)
                elif e.type == "lpob":
                    v = parse_lpob(_payload(data, e))
                    cross(v.x, v.y, RED, 1)
            if args.scen is not None:
                sblk, sdata = _entries(args.scen)
                for e in sblk.entries:
                    if e.type == "lply":
                        v = parse_lply(_payload(sdata, e))
                        x, y = grid_to_pixel(v.grid_x, v.grid_y)
                        cross(x, y, GREEN)
                    elif e.type == "lwea":
                        v = parse_lwea(_payload(sdata, e))
                        x, y = grid_to_pixel(v.grid_x, v.grid_y)
                        cross(x, y, CYAN, 1)
            out_rows = [bytes(img[y * w * 3:(y + 1) * w * 3]) for y in range(H)]
            write_png(args.out, W, H, out_rows, 3)
            print(f"{args.file} ({mapd.title!r}) {W}x{H} rooms+doors+lpob overlay"
                  + (f" + spawns from {args.scen}" if args.scen else "") + f" -> {args.out}")
            return 0
        if args.cmd == "cbmp-png":
            _refuse_originals(args.out)
            blk, data = _entries(args.file)
            if args.group is not None and args.id is None:
                raise AssetsError("--group requires --id (group alone does not select an entry)")
            if args.index is not None and args.id is not None:
                raise AssetsError("--index and --id are mutually exclusive selectors")
            if args.index is not None:
                if not 0 <= args.index < len(blk.entries):
                    raise AssetsError(f"--index {args.index} out of range (0..{len(blk.entries) - 1})")
                e = blk.entries[args.index]
                if e.type != "cbmp":
                    raise AssetsError(f"entry {args.index} is {e.type!r}, not cbmp")
            elif args.id is not None:
                try:
                    e = blk.entry("cbmp", args.id, args.group)
                except KeyError:
                    raise AssetsError(f"{args.file}: no cbmp id={args.id} group={args.group}")
            else:  # largest cbmp (either variant is renderable)
                cands = [x for x in blk.entries if x.type == "cbmp"]
                if not cands:
                    raise AssetsError(f"{args.file}: no cbmp entries to export by default")
                e = max(cands, key=lambda x: x.size)
            c = parse_cbmp(_payload(data, e))
            pals = [x for x in blk.entries if x.type == "pal0"]
            if not pals:
                raise AssetsError(f"{args.file}: no pal0 palette entry")
            pal_entry = next((x for x in pals if (args.palette_id is None or x.id == args.palette_id)
                              and (args.palette_group is None or x.group == args.palette_group)), None)
            if pal_entry is None:
                raise AssetsError(f"{args.file}: pal0 id={args.palette_id} group={args.palette_group} not found")
            palette = parse_palette(_payload(data, pal_entry))
            w, h, rows, channels = cbmp_to_png_bytes(c, palette)
            write_png(args.out, w, h, rows, channels)
            print(f"{args.file} entry#{e.index} cbmp id={e.id} group={e.group} {w}x{h} "
                  f"palette pal0 id={pal_entry.id} group={pal_entry.group} -> {args.out}")
            return 0
    except (AssetsError, blk0.Blk0Error, OSError, UnicodeDecodeError, KeyError, IndexError) as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
