#!/usr/bin/env python3
"""Tests for blk0.py. Run: python3 -B tools/test_blk0.py  (from repo root)"""
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blk0  # noqa: E402

ENTRY = blk0.ENTRY
HDR = blk0.HEADER


def build(entries):
    """entries: list of (type, id, group, field_a, payload) for normal entries.
    Appends IDAT/DIR/END exactly like shipped files. Returns bytes."""
    body = bytearray()
    offsets = []
    types_seen = []
    for type_, fid, group, field_a, payload in entries:
        offsets.append((type_, fid, HDR.size + len(body)))
        if type_ not in types_seen:
            types_seen.append(type_)
        data = struct.pack("<HH", field_a, blk0.crc16_arc(payload)) + payload
        body += ENTRY.pack(type_.encode(), len(data), fid, group, 0) + data
    # IDAT: unique types, raw (no prefix)
    idat_type = "IDAT"
    idat_off = HDR.size + len(body)
    idat = "".join(types_seen).encode()
    body += ENTRY.pack(idat_type.encode(), len(idat), 0, len(types_seen), 0) + idat
    offsets.append((idat_type, 0, idat_off))
    # DIR: 10-byte records for every entry before DIR (incl. IDAT)
    dir_off = HDR.size + len(body)
    records = b"".join(struct.pack("<4sHI", t.encode(), i, o) for t, i, o in offsets)
    body += ENTRY.pack(b"DIR ", len(records), 0, len(offsets), 0) + records
    body += ENTRY.pack(b"END ", 0, 0, 0, 0)
    return HDR.pack(b"BLK0", 10, dir_off, b"\0" * 6) + bytes(body)


CASES = [
    # type, id, group, field_a, payload
    ("text", 1, 1, 0, b"Status: Research in progress...\0"),
    ("text", 2000, 1, 0, b"Number uses left: \0"),
    ("snd8", 90, 12, 2, bytes([0x80] * 64 + [0x7F, 0x81, 0x84] * 8)),
    ("cbmp", 5000, 3, 2, b"cbmp" + bytes(32)),
    ("scen", 0, 2, 0, b"\x04\0\0\0Introductory Tutorial\0" + bytes(100)),
]


class TestSynthetic(unittest.TestCase):
    def setUp(self):
        self.data = build(CASES)
        self.blk = blk0.parse(self.data, verify_crc=True)

    def test_walk_and_fields(self):
        self.assertEqual([e.type for e in self.blk.entries],
                         ["text", "text", "snd8", "cbmp", "scen", "IDAT", "DIR "])
        self.assertEqual([(e.id, e.group) for e in self.blk.entries[:2]], [(1, 1), (2000, 1)])
        self.assertEqual(self.blk.entries[2].field_a, 2)
        self.assertEqual(self.blk.version, 10)

    def test_crc_all_ok(self):
        self.assertTrue(all(e.crc_ok for e in self.blk.entries if e.crc_ok is not None))
        self.assertEqual(self.blk.entries[0].payload_len, len(CASES[0][4]))

    def test_payload_roundtrip(self):
        for e, (_, _, _, _, payload) in zip(self.blk.entries, CASES):
            got = self.data[e.payload_offset:e.data_offset + e.size]
            self.assertEqual(got, payload, e.type)

    def test_dir_records(self):
        recs = self.blk.dir_records(self.data)
        self.assertEqual(recs[0], ("text", 1, 16))
        self.assertEqual(recs[-1][0], "IDAT")
        self.assertEqual(len(recs), 6)

    def test_corrupt_payload_fails_crc(self):
        """Negative control: flipping one payload byte must break CRC-ARC."""
        bad = bytearray(self.data)
        e = self.blk.entries[0]
        bad[e.payload_offset] ^= 0xFF
        blk2 = blk0.parse(bytes(bad), verify_crc=True)
        self.assertFalse(blk2.entries[0].crc_ok)
        self.assertTrue(blk2.entries[1].crc_ok)

    def test_corrupt_dir_record_rejected(self):
        bad = bytearray(self.data)
        d = self.blk.entry("DIR ")
        bad[d.data_offset + 6] ^= 0xFF  # inside first DIR record offset
        with self.assertRaises(blk0.Blk0Error):
            blk0.parse(bytes(bad))

    def test_bad_magic_and_truncation_rejected(self):
        with self.assertRaises(blk0.Blk0Error):
            blk0.parse(b"NOPE" + self.data[4:])
        with self.assertRaises(blk0.Blk0Error):
            blk0.parse(self.data[:40])
        with self.assertRaises(blk0.Blk0Error):
            blk0.parse(self.data[:-8])  # missing END tail


class TestFalsifierRegressions(unittest.TestCase):
    """Regressions for diff-falsifier-r1-max DEFECT 2/3 + extract guards."""

    def setUp(self):
        self.data = build(CASES)
        self.blk = blk0.parse(self.data, verify_crc=True)

    def _seg(self, entry):
        return self.data[entry.offset:entry.offset + 16 + entry.size]

    def test_crc16_arc_known_answer(self):
        self.assertEqual(blk0.crc16_arc(b"123456789"), 0xBB3D)  # CRC-16/ARC check value

    def test_bad_idat_payload_rejected(self):
        idat = self.blk.entry("IDAT")
        bad = bytearray(self.data)
        bad[idat.data_offset:idat.data_offset + 4] = b"ZZZZ"
        with self.assertRaises(blk0.Blk0Error):
            blk0.parse(bytes(bad))

    def test_duplicate_dir_rejected(self):
        dir_seg = self._seg(self.blk.entry("DIR "))
        dup = self.data[:-16] + dir_seg + self.data[-16:]  # second DIR before END
        with self.assertRaises(blk0.Blk0Error):
            blk0.parse(dup)

    def test_dir_before_idat_rejected(self):
        idat_seg = self._seg(self.blk.entry("IDAT"))
        dir_seg = self._seg(self.blk.entry("DIR "))
        swapped = self.data[:self.blk.entry("IDAT").offset] + dir_seg + idat_seg + self.data[-16:]
        with self.assertRaises(blk0.Blk0Error):
            blk0.parse(swapped)

    def test_missing_idat_rejected(self):
        idat = self.blk.entry("IDAT")
        cut = self.data[:idat.offset] + self.data[idat.offset + 16 + idat.size:]
        with self.assertRaises(blk0.Blk0Error):
            blk0.parse(cut)

    def test_nonascii_type_is_blk0error_not_unicode(self):
        bad = bytearray(self.data)
        bad[16] = 0xFF
        with self.assertRaises(blk0.Blk0Error):
            blk0.parse(bytes(bad))

    def test_cli_list_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "bad.res"
            data = bytearray(self.data)
            data[16] = 0xFF
            bad.write_bytes(bytes(data))
            self.assertEqual(blk0.main(["list", str(bad)]), 1)          # no traceback
            self.assertEqual(blk0.main(["list", str(Path(td) / "nope.res")]), 1)
            self.assertEqual(blk0.main(["verify", str(bad)]), 1)

    def test_extract_refuses_bad_crc_and_originals_dir(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "in.res"
            bad = bytearray(self.data)
            bad[self.blk.entries[0].payload_offset] ^= 0xFF
            src.write_bytes(bytes(bad))
            out = Path(td) / "out"
            with self.assertRaises(blk0.Blk0Error):
                blk0.extract(src, out)
            self.assertFalse(out.exists())
            src.write_bytes(self.data)  # good CRC now
            evil = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation" / "evil_out"
            with self.assertRaises(blk0.Blk0Error):
                blk0.extract(src, evil)
            self.assertFalse(evil.exists())

    def test_extract_type_filter_dir_without_space(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "in.res"
            src.write_bytes(self.data)
            out = Path(td) / "out"
            self.assertEqual(blk0.extract(src, out, "DIR"), 1)
            self.assertTrue(any("_DIR_" in p.name for p in out.iterdir()))


class TestRealFiles(unittest.TestCase):
    """Shipped assets, if present (skipped in a bare source checkout)."""

    ROOT = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"

    def test_text_res(self):
        f = self.ROOT / "Text.res"
        if not f.exists():
            self.skipTest("original game files not present")
        blk, data = blk0.parse_file(f, verify_crc=True)
        self.assertEqual(len(blk.entries), 212)          # 210 text + IDAT + DIR (END excluded)
        self.assertTrue(all(e.crc_ok for e in blk.entries if e.crc_ok is not None))
        first = blk.entries[0]
        payload = data[first.payload_offset:first.data_offset + first.size]
        self.assertEqual(payload, b"Status: Research in progress...\0")
        recs = blk.dir_records(data)
        self.assertEqual(recs[0], ("text", 1, 16))


if __name__ == "__main__":
    unittest.main(verbosity=2)
