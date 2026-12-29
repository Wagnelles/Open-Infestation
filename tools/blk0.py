#!/usr/bin/env python3
"""BLK0 container parser for Enemy Infestation (1998) .res files.

Format reverse-engineered from the shipped assets (see TRIAGE.md):

  File header (16 bytes)
    char[4]  magic       "BLK0"
    u16      version     10 seen in all shipped files
    u32      dir_offset  file offset of the DIR entry
    u8[6]    reserved    zero in shipped files

  Entry header (16 bytes), repeated until END
    char[4]  type        e.g. b'text', b'snd8', b'cbmp', b'scen'
    u32      size        bytes of entry data following this header
    u16      id          resource id within its group
    u16      group       resource group
    u32      reserved    zero in shipped files

  Normal entry data (`size` bytes)
    u16      field_a     only 0 or 2 seen; purpose UNVERIFIED
                        (provably not a compression flag for cbmp:
                        entries with field_a=2 are stored at exactly
                        decoded size w*h + header, see TRIAGE.md)
    u16      crc         CRC-16/ARC of the bytes after this prefix
    u8[]     payload     size-4 bytes

  Special entries (no field_a/crc prefix, payload is raw):
    IDAT   payload = concatenated 4-char types present in the file
    DIR    payload = 10-byte records {char[4] type, u16 id, u32 offset}
           record count == DIR-header group field; records cover every
           entry before DIR (including IDAT itself)
    END    size 0, 16-byte header is the last 16 bytes of the file

Usage:
  blk0.py list    FILE...
  blk0.py verify  FILE...          exit 1 if any CRC/DIR check fails
  blk0.py extract FILE OUTDIR [--type TYPE]
"""
from __future__ import annotations

import argparse
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path

HEADER = struct.Struct("<4sHI6s")          # 16 bytes
ENTRY = struct.Struct("<4sIHHI")           # 16 bytes
DIR_REC = struct.Struct("<4sHI")           # 10 bytes
SPECIAL = {"IDAT", "DIR ", "END "}


class Blk0Error(ValueError):
    pass


def _crc16_arc_table() -> tuple[int, ...]:
    table = []
    for i in range(256):
        crc = i
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
        table.append(crc)
    return tuple(table)


_CRC16_ARC_TABLE = _crc16_arc_table()


def crc16_arc(data: bytes) -> int:
    """CRC-16/ARC: poly 0x8005 reflected (0xA001), init 0, xorout 0."""
    crc = 0
    for b in data:
        crc = (crc >> 8) ^ _CRC16_ARC_TABLE[(crc ^ b) & 0xFF]
    return crc & 0xFFFF


@dataclass
class Entry:
    index: int
    offset: int                 # offset of entry header in file
    type: str                   # 4-char type, kept verbatim (may end in space)
    size: int                   # entry data size (after 16-byte header)
    id: int
    group: int
    field_a: int | None = None  # None for IDAT/DIR/END
    crc_stored: int | None = None
    crc_ok: bool | None = None

    @property
    def data_offset(self) -> int:
        return self.offset + ENTRY.size

    @property
    def payload_offset(self) -> int:
        return self.data_offset + (0 if self.type in SPECIAL else 4)

    @property
    def payload_len(self) -> int:
        return self.size - (0 if self.type in SPECIAL else 4)


@dataclass
class Blk0File:
    path: Path
    version: int
    dir_offset: int
    entries: list[Entry] = field(default_factory=list)  # excludes END

    def entry(self, type_: str, id_: int = 0, group: int | None = None) -> Entry:
        for e in self.entries:
            if e.type == type_ and e.id == id_ and (group is None or e.group == group):
                return e
        raise KeyError(f"{type_!r} id={id_} group={group} not found")

    def dir_records(self, data: bytes) -> list[tuple[str, int, int]]:
        d = self.entry("DIR ")
        raw = data[d.data_offset:d.data_offset + d.size]
        if len(raw) % DIR_REC.size:
            raise Blk0Error(f"{self.path}: DIR size {d.size} not multiple of {DIR_REC.size}")
        try:
            return [(t.decode("ascii"), i, off) for t, i, off in DIR_REC.iter_unpack(raw)]
        except UnicodeDecodeError as exc:
            raise Blk0Error(f"{self.path}: non-ASCII type in DIR record: {exc}") from exc


def parse(data: bytes, path: Path = Path("<bytes>"), verify_crc: bool = False) -> Blk0File:
    if len(data) < HEADER.size:
        raise Blk0Error(f"{path}: shorter than 16-byte BLK0 header")
    magic, version, dir_offset, _res = HEADER.unpack_from(data, 0)
    if magic != b"BLK0":
        raise Blk0Error(f"{path}: bad magic {magic!r}, expected b'BLK0'")
    out = Blk0File(path=Path(path), version=version, dir_offset=dir_offset)
    pos = HEADER.size
    seen_end = False
    while pos < len(data):
        if pos + ENTRY.size > len(data):
            raise Blk0Error(f"{path}: truncated entry header at 0x{pos:x}")
        raw_type, size, rid, group, _res2 = ENTRY.unpack_from(data, pos)
        try:
            type_ = raw_type.decode("ascii", errors="strict")
        except UnicodeDecodeError as exc:
            raise Blk0Error(f"{path}: non-ASCII entry type {raw_type!r} at 0x{pos:x}") from exc
        if type_ == "END ":
            if size != 0 or pos + ENTRY.size != len(data):
                raise Blk0Error(f"{path}: END at 0x{pos:x} size={size} len={len(data)}")
            seen_end = True
            break
        if pos + ENTRY.size + size > len(data):
            raise Blk0Error(f"{path}: entry {type_!r} at 0x{pos:x} size {size} overruns file")
        e = Entry(index=len(out.entries), offset=pos, type=type_, size=size, id=rid, group=group)
        if type_ not in SPECIAL:
            if size < 4:
                raise Blk0Error(f"{path}: entry {type_!r} at 0x{pos:x} size {size} < 4-byte prefix")
            e.field_a, e.crc_stored = struct.unpack_from("<HH", data, e.data_offset)
            if verify_crc:
                payload = data[e.payload_offset:e.data_offset + size]
                e.crc_ok = crc16_arc(payload) == e.crc_stored
        out.entries.append(e)
        pos += ENTRY.size + size
    if not seen_end:
        raise Blk0Error(f"{path}: no END entry (walk ended at 0x{pos:x} of 0x{len(data):x})")
    # Trailer structure (always on): exactly IDAT then DIR before END,
    # and IDAT must list the real types in first-appearance order.
    types_present = [e.type for e in out.entries]
    if types_present.count("DIR ") != 1 or types_present.count("IDAT") != 1:
        raise Blk0Error(f"{path}: expected exactly one IDAT and one DIR entry, "
                        f"got IDAT={types_present.count('IDAT')} DIR={types_present.count('DIR ')}")
    if [e.type for e in out.entries[-2:]] != ["IDAT", "DIR "]:
        raise Blk0Error(f"{path}: trailer must be IDAT, DIR, END; last entries are "
                        f"{[e.type for e in out.entries[-2:]]}")
    idat = out.entries[-2]
    try:
        listed_raw = data[idat.data_offset:idat.data_offset + idat.size].decode("ascii")
    except UnicodeDecodeError as exc:
        raise Blk0Error(f"{path}: non-ASCII IDAT payload: {exc}") from exc
    listed = [listed_raw[i:i + 4] for i in range(0, len(listed_raw), 4)] if listed_raw else []
    seen: list[str] = []
    for e in out.entries:
        if e.type not in SPECIAL and e.type not in seen:
            seen.append(e.type)
    if listed != seen:
        raise Blk0Error(f"{path}: IDAT payload {listed} != resource types in order {seen}")
    # DIR cross-checks (cheap, always on): header offset and record table.
    dir_entry = out.entries[-1]
    if dir_entry.offset != dir_offset:
        raise Blk0Error(f"{path}: header dir_offset 0x{dir_offset:x} != DIR entry at 0x{dir_entry.offset:x}")
    records = out.dir_records(data)
    expected = [(e.type, e.id, e.offset) for e in out.entries if e.type != "DIR "]
    if records != expected:
        raise Blk0Error(f"{path}: DIR records disagree with sequential walk "
                        f"({len(records)} vs {len(expected)} entries)")
    if dir_entry.group != len(records):
        raise Blk0Error(f"{path}: DIR group {dir_entry.group} != record count {len(records)}")
    return out


def parse_file(path: Path, verify_crc: bool = False) -> tuple[Blk0File, bytes]:
    data = Path(path).read_bytes()
    return parse(data, Path(path), verify_crc=verify_crc), data


def verify(path: Path) -> list[str]:
    """Return list of problems (empty == OK). CRC failures are reported, not raised."""
    blk, data = parse_file(path, verify_crc=True)
    problems = [f"{path}: CRC mismatch entry #{e.index} {e.type!r} id={e.id} group={e.group} @0x{e.offset:x}"
                for e in blk.entries if e.crc_ok is False]
    return problems


def extract(path: Path, outdir: Path, type_filter: str | None = None) -> int:
    blk, data = parse_file(path, verify_crc=True)
    bad_crc = [e for e in blk.entries if e.crc_ok is False]
    if bad_crc:
        e = bad_crc[0]
        raise Blk0Error(f"{path}: CRC mismatch in entry #{e.index} {e.type!r} id={e.id} "
                        f"group={e.group} @0x{e.offset:x}; refusing to extract")
    originals = (Path(__file__).resolve().parent.parent / "Jogo original").resolve()
    try:
        Path(outdir).resolve().relative_to(originals)
    except ValueError:
        pass
    else:
        raise Blk0Error(f"refusing to extract into the original game directory: {outdir}")
    if type_filter is not None:
        type_filter = type_filter.ljust(4)[:4]  # allow --type DIR for b'DIR '
    outdir.mkdir(parents=True, exist_ok=True)
    stem = Path(path).stem
    n = 0
    with open(outdir / f"{stem}.manifest.tsv", "w", encoding="utf-8", newline="\n") as mf:
        mf.write("index\toffset\ttype\tid\tgroup\tfield_a\tcrc_ok\tpayload_len\tfile\n")
        for e in blk.entries:
            payload = data[e.payload_offset:e.data_offset + e.size]
            name = f"{e.index:04d}_{e.type.strip()}_{e.group}_{e.id}.bin"
            mf.write(f"{e.index}\t0x{e.offset:x}\t{e.type}\t{e.id}\t{e.group}\t"
                     f"{e.field_a}\t{e.crc_ok}\t{len(payload)}\t{name}\n")
            if type_filter is None or e.type == type_filter:
                (outdir / name).write_bytes(payload)
                n += 1
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("list", "verify"):
        p = sub.add_parser(name)
        p.add_argument("files", nargs="+", type=Path)
    p = sub.add_parser("extract")
    p.add_argument("file", type=Path)
    p.add_argument("outdir", type=Path)
    p.add_argument("--type", dest="type_filter", default=None)
    args = ap.parse_args(argv)

    if args.cmd == "list":
        rc = 0
        for f in args.files:
            try:
                blk, _ = parse_file(f)
            except (Blk0Error, OSError, UnicodeDecodeError) as exc:
                print(f"FAIL {exc}", file=sys.stderr)
                rc = 1
                continue
            types: dict[str, int] = {}
            for e in blk.entries:
                types[e.type] = types.get(e.type, 0) + 1
            print(f"{f}: version={blk.version} entries={len(blk.entries)} types={types}")
        return rc
    if args.cmd == "verify":
        rc = 0
        for f in args.files:
            try:
                problems = verify(f)
            except (Blk0Error, OSError, UnicodeDecodeError) as exc:
                print(f"FAIL {exc}", file=sys.stderr)
                rc = 1
                continue
            for p in problems:
                print(f"FAIL {p}", file=sys.stderr)
            if problems:
                rc = 1
            else:
                blk, _ = parse_file(f)
                print(f"OK {f}: {len(blk.entries)} entries, CRC+DIR verified")
        return rc
    if args.cmd == "extract":
        try:
            n = extract(args.file, args.outdir, args.type_filter)
        except (Blk0Error, OSError, UnicodeDecodeError) as exc:
            print(f"FAIL {exc}", file=sys.stderr)
            return 1
        print(f"extracted {n} entries to {args.outdir}")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
