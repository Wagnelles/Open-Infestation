#!/usr/bin/env python3
"""Phase 4 BLK0 SG writer (format decision (a), falsifier-pinned).

Fields not carried by engine.Entity (sgpl tag2/weapon_ref/f76/
f80/f84/tail beyond template+room, sgmd f4, slot padding) are
written as zero; pinned contract is load_save-visible equality.

Builds a real BLK0 save container that engine.load_save parses
back into entities: one sgpl (254B) + one sgmd (606B) entry per
entity, field_a pinned to 0, CRC-16/ARC over each payload,
IDAT/DIR trailer + END per tools/blk0.py validation. Writer
validates instead of truncating: lossy inputs (tag/room not
exactly 4 ASCII chars, name/ref not exactly 4 printable,
out-of-range integers, >20 behaviours, duplicate tags) raise
ValueError rather than silently producing non-round-tripping
bytes."""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blk0  # noqa: E402

SGPL_SIZE = 254
SGMP_SIZE = 5836
SGMD_SIZE = 606
SGMD_SLOTS = 20
SLOT_SIZE = 30


def _exact4(value, field):
    raw = value.encode('ascii') if isinstance(value, str) else bytes(value)
    try:
        raw.decode('ascii')
    except UnicodeDecodeError as exc:
        raise ValueError(f'{field} must be ASCII: {value!r}') from exc
    if len(raw) != 4:
        raise ValueError(f'{field} must be exactly 4 ASCII chars, got {value!r}')
    return raw


def _ref4(value, field):
    if value == '':
        return b'\x00' * 4
    raw = _exact4(value, field)
    if not all(32 <= b < 127 for b in raw):
        raise ValueError(f'{field} must be printable ASCII, got {value!r}')
    return raw


def _cstr_field(value, width, field):
    raw = value.encode('ascii') if isinstance(value, str) else bytes(value)
    if b'\x00' in raw:
        raise ValueError(f'{field} contains NUL, cannot round-trip: {value!r}')
    try:
        raw.decode('ascii')
    except UnicodeDecodeError as exc:
        raise ValueError(f'{field} must be ASCII: {value!r}') from exc
    if len(raw) > width:
        raise ValueError(f'{field} exceeds {width} chars: {value!r}')
    return raw.ljust(width, b'\x00')


def _u16(value, field):
    if not 0 <= value <= 0xFFFF:
        raise ValueError(f'{field} out of u16 range: {value!r}')
    return value


def build_sgpl_payload(entity) -> bytes:
    p = bytearray(SGPL_SIZE)
    p[0:32] = _cstr_field(entity.name, 32, 'sgpl name')
    p[32:36] = _exact4(entity.tag, 'sgpl tag')
    # tag2 [36:40] zero; weapon_ref <i@44 zero
    struct.pack_into('<H', p, 64, _u16(entity.grid_x, 'grid_x'))
    struct.pack_into('<H', p, 66, _u16(entity.grid_y, 'grid_y'))
    struct.pack_into('<H', p, 68, _u16(getattr(entity, 'mind_template', 0), 'mind_template'))
    # sprite_b @70, f76 @76 zero (not carried by Entity/load_save)
    struct.pack_into('<H', p, 78, _u16(entity.role, 'role'))
    # f80 <h@80 zero
    struct.pack_into('<H', p, 82, _u16(entity.health, 'health'))
    # f84 @84 zero
    p[92:124] = _cstr_field(entity.job, 32, 'sgpl job')
    struct.pack_into('<H', p, 124, _u16(entity.template, 'template'))
    p[178:182] = _exact4(entity.room, 'sgpl room178')
    return bytes(p)


def build_sgmd_payload(entity) -> bytes:
    behaviours = list(entity.behaviours)
    if len(behaviours) > SGMD_SLOTS:
        raise ValueError(f'{len(behaviours)} behaviours exceed 20 sgmd slots')
    p = bytearray(SGMD_SIZE)
    p[0:4] = _exact4(entity.tag, 'sgmd alien_id')
    # f4 u16@4 zero
    for i, beh in enumerate(behaviours):
        name, timer, target, ref2, f16, ref3, byte26 = beh
        s = bytearray(SLOT_SIZE)
        _nm = _exact4(name, f'slot{i} name')
        if not _nm.strip(b'\x00'):
            raise ValueError(f'slot{i} name is all-NUL (load_save drops it): {name!r}')
        s[0:4] = _nm
        if not -0x80000000 <= timer <= 0x7FFFFFFF:
            raise ValueError(f'slot{i} timer out of i32 range: {timer!r}')
        struct.pack_into('<i', s, 4, timer)
        s[8:12] = _cstr_field(target, 4, f'slot{i} target')
        s[12:16] = _ref4(ref2, f'slot{i} ref2')
        if not 0 <= f16 <= 0xFFFFFFFF:
            raise ValueError(f'slot{i} f16 out of u32 range: {f16!r}')
        struct.pack_into('<I', s, 16, f16)
        s[20:24] = _ref4(ref3, f'slot{i} ref3')
        if not 0 <= byte26 <= 0xFF:
            raise ValueError(f'slot{i} byte26 out of u8 range: {byte26!r}')
        s[26] = byte26
        p[6 + i * SLOT_SIZE:6 + (i + 1) * SLOT_SIZE] = s
    return bytes(p)


def _entry_bytes(type4, payload, rid, group, special=False):
    if special:
        data = payload
    else:
        data = struct.pack('<HH', 0, blk0.crc16_arc(payload)) + payload
    header = blk0.ENTRY.pack(type4, len(data), rid, group, 0)
    return header + data


def build_sggm_payload(title, tick_ms=0) -> bytes:
    p = bytearray(SGMP_SIZE)
    struct.pack_into('<I', p, 0, tick_ms & 0xFFFFFFFF)
    p[206:286] = _cstr_field(title, 80, 'sggm title')
    return bytes(p)


def save_bytes(entities, title=None, tick_ms=0) -> bytes:
    entities = list(entities)
    tags = [_exact4(e.tag, 'sgpl tag') for e in entities]
    if len(set(tags)) != len(tags):
        raise ValueError(f'duplicate entity tags (sgmd minds keyed by tag): {[e.tag for e in entities]}')
    # types present in first-appearance order (interleaved sgpl,sgmd)
    types = []
    for t in ('sgpl', 'sgmd') if entities else ():
        if t not in types:
            types.append(t)
    if title is not None and 'sggm' not in types:
        types.append('sggm')
    chunks = []          # (type4, id, bytes) before DIR, incl IDAT
    for i, e in enumerate(entities):
        chunks.append((b'sgpl', i, _entry_bytes(b'sgpl', build_sgpl_payload(e), i, 0)))
        chunks.append((b'sgmd', i, _entry_bytes(b'sgmd', build_sgmd_payload(e), i, 0)))
    if title is not None:
        chunks.append((b'sggm', 0, _entry_bytes(b'sggm', build_sggm_payload(title, tick_ms), 0, 0)))
    idat_payload = b''.join(t.encode('ascii') for t in types)
    chunks.append((b'IDAT', 0, _entry_bytes(b'IDAT', idat_payload, 0, 0, special=True)))
    offset = blk0.HEADER.size
    records = []
    body = bytearray()
    for type4, rid, blob in chunks:
        records.append((type4, rid, offset))
        body += blob
        offset += len(blob)
    dir_offset = offset
    dir_payload = b''.join(blk0.DIR_REC.pack(t, rid, off) for t, rid, off in records)
    dir_blob = _entry_bytes(b'DIR ', dir_payload, 0, len(records), special=True)
    end_blob = blk0.ENTRY.pack(b'END ', 0, 0, 0, 0)
    header = blk0.HEADER.pack(b'BLK0', 10, dir_offset, b'\x00' * 6)
    return header + bytes(body) + dir_blob + end_blob


def write_save(entities, path, title=None, tick_ms=0) -> Path:
    out = Path(path)
    out.write_bytes(save_bytes(entities, title=title, tick_ms=tick_ms))
    return out
