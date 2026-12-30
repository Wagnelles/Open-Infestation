#!/usr/bin/env python3
"""Tests for assets.py. Run: python3 -B tools/test_assets.py (from repo root)"""
import collections
import os
import struct
import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assets  # noqa: E402
import blk0  # noqa: E402

HDR = struct.Struct("<4sIHHHHII")


def plain_cbmp(w, h, pixels, f12=0, f16=0, f20=0):
    inner = w * h
    assert len(pixels) == inner
    return HDR.pack(b"cbmp", inner, w, h, f12, 8, f16, f20) + bytes(pixels)


def rowtable_cbmp(w, h, rows, f12=3):
    table = []
    off = 4 * h
    for r in rows:
        table.append(off)
        off += len(r)
    inner = off
    out = HDR.pack(b"cbmp", inner, w, h, f12, 776, 0, 0)
    out += b"".join(struct.pack("<I", t) for t in table)
    out += b"".join(rows)
    return out


def palette():
    # index i -> (i, 255-i, i*7 & 0xFF)
    return bytes(b for i in range(256) for b in (i, 255 - i, (i * 7) & 0xFF))


def scen(kind, title, version):
    p = bytearray(assets.SCEN_LEN)
    struct.pack_into("<I", p, 0, kind)
    p[4:4 + len(title)] = title.encode()
    p[44:44 + len(version)] = version.encode()
    return bytes(p)


class TestSynthetic(unittest.TestCase):
    def test_plain_parse_and_png_roundtrip(self):
        w, h = 5, 3
        px = [os.urandom(1)[0] for _ in range(w * h)]  # entropy, fast-path-defeating
        c = assets.parse_cbmp(plain_cbmp(w, h, px))
        self.assertEqual((c.variant, c.width, c.height), ("plain", 5, 3))
        self.assertEqual(list(c.pixels), px)
        W, H, rows, channels = assets.cbmp_to_png_bytes(c, palette())
        self.assertEqual((W, H, channels), (w, h, 3))
        pal = palette()
        for y in range(h):
            expect = b"".join(pal[ix * 3:ix * 3 + 3] for ix in px[y * w:(y + 1) * w])
            self.assertEqual(rows[y], expect)

    def test_rowtable_parse_and_rgba_png(self):
        # Encoded rows (even=skip n//2, odd=copy n//2 literals), width 4:
        # row0: skip1, copy2 [AA,BB], skip1 | row1: skip4 | row2: copy4 [1,2,3,4]
        rows = [bytes([2, 5, 0xAA, 0xBB, 2]), bytes([8]), bytes([9, 1, 2, 3, 4])]
        c = assets.parse_cbmp(rowtable_cbmp(4, 3, rows))
        self.assertEqual(c.variant, "rowtable")
        self.assertEqual(c.rows, rows)
        self.assertEqual(c.row_offsets[0], 12)
        self.assertEqual(list(c.pixels),
                         [0, 0xAA, 0xBB, 0, 0, 0, 0, 0, 1, 2, 3, 4])
        W, H, png_rows, channels = assets.cbmp_to_png_bytes(c, palette())
        self.assertEqual((W, H, channels), (4, 3, 4))
        alphas = [png_rows[0][x * 4 + 3] for x in range(4)]
        self.assertEqual(alphas, [0, 255, 255, 0])  # index 0 transparent
        # Row-table whose inner coincidentally equals w*h must still
        # classify by field14=776, not by size (Stdres idx3039 case).
        enc = bytes([3, 65, 12])  # copy1 'A', skip6 -> 7px; 3 rows -> inner 12+9=21=7*3
        c2 = assets.parse_cbmp(rowtable_cbmp(7, 3, [enc, enc, enc]))
        self.assertEqual(c2.variant, "rowtable")
        self.assertEqual(c2.inner, c2.width * c2.height)
        self.assertEqual(list(c2.pixels), [65, 0, 0, 0, 0, 0, 0] * 3)
        # Invalid RLE (literal run overruns segment / wrong decoded width) rejected.
        with self.assertRaises(assets.AssetsError):
            assets.parse_cbmp(rowtable_cbmp(4, 1, [bytes([9, 1])]))
        with self.assertRaises(assets.AssetsError):
            assets.parse_cbmp(rowtable_cbmp(4, 1, [bytes([2, 2])]))  # decodes to 2px != 4

    def test_bad_cbmp_rejected(self):
        with self.assertRaises(assets.AssetsError):
            assets.parse_cbmp(b"nope" + bytes(40))
        good = plain_cbmp(2, 2, [1, 2, 3, 4])
        with self.assertRaises(assets.AssetsError):
            assets.parse_cbmp(good[:-1])                    # truncated
        with self.assertRaises(assets.AssetsError):
            assets.parse_cbmp(HDR.pack(b"cbmp", 99, 2, 2, 0, 8, 0, 0) + bytes(4))  # inner mismatch
        bad_table = bytearray(rowtable_cbmp(4, 2, [b"ab", b"cd"]))
        struct.pack_into("<I", bad_table, 24, 999)          # first offset != 4*h
        with self.assertRaises(assets.AssetsError):
            assets.parse_cbmp(bytes(bad_table))

    def test_scen_synthetic(self):
        s = assets.parse_scen(scen(2, "Multiplayer 01 - Cavalry - Low", "4.0"))
        self.assertEqual((s.kind, s.title, s.version), (2, "Multiplayer 01 - Cavalry - Low", "4.0"))
        with self.assertRaises(assets.AssetsError):
            assets.parse_scen(b"\0" * 100)

    def test_png_writer_signature_and_ihdr(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "x.png"
            assets.write_png(out, 2, 1, [bytes(range(6))])
            data = out.read_bytes()
            self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
            w, h = struct.unpack_from(">II", data, 16)
            self.assertEqual((w, h), (2, 1))
            # IDAT decompresses to filter byte + row
            idat = data[data.index(b"IDAT") + 4:data.index(b"IEND") - 4]
            self.assertEqual(zlib.decompress(idat), b"\x00" + bytes(range(6)))


class TestEntitiesSynthetic(unittest.TestCase):
    def test_lply(self):
        p = bytearray(70)
        struct.pack_into("<HH", p, 0, 23, 152)
        p[4:8] = b"RM10"
        struct.pack_into("<H", p, 8, 4)
        p[10:20] = b"Steve Hani"
        p[42:46] = b"COMM"
        struct.pack_into("<HHH", p, 46, 26, 12181, 12301)
        v = assets.parse_lply(bytes(p))
        self.assertEqual((v.grid_x, v.grid_y, v.room, v.role, v.name, v.tag),
                         (23, 152, "RM10", 4, "Steve Hani", "COMM"))
        self.assertEqual((v.sprite_a, v.sprite_b), (12181, 12301))
        with self.assertRaises(assets.AssetsError):
            assets.parse_lply(bytes(p) + b"\0")

    def test_lwea_lpob_alie_goal(self):
        p = bytearray(32)
        struct.pack_into("<H", p, 0, 5)
        p[2:6] = b"WP01"; p[6:10] = b"RM09"
        struct.pack_into("<HH", p, 10, 84, 96)
        struct.pack_into("<H", p, 28, 1)
        v = assets.parse_lwea(bytes(p))
        self.assertEqual((v.type_idx, v.template, v.room, v.grid_x, v.grid_y, v.flag28),
                         (5, "WP01", "RM09", 84, 96, 1))

        p = bytearray(76)
        struct.pack_into("<H", p, 0, 19)
        p[2:6] = b"REC1"
        struct.pack_into("<HH", p, 8, 138, 779)
        v = assets.parse_lpob(bytes(p))
        self.assertEqual((v.type_idx, v.template, v.x, v.y), (19, "REC1", 138, 779))
        self.assertEqual(len(v.rest), 44)

        p = bytearray(26)
        struct.pack_into("<9H", p, 0, 20, 50, 20, 50, 50, 5, 5, 1, 99)
        struct.pack_into("<HH", p, 18, 90, 60)
        p[22] = 1
        struct.pack_into("<H", p, 24, 10)
        v = assets.parse_alie(bytes(p))
        self.assertEqual(v.stats, (50, 20, 50, 50, 5, 5, 1, 99))
        self.assertEqual((v.f18, v.f20, v.flags, v.f24), (90, 60, (1, 0), 10))

        p = bytearray(1330)
        struct.pack_into("<H", p, 0, 10)
        txt = b"Investigate the Cocoons.\0"
        p[2:2 + len(txt)] = txt
        p[110] = 7
        p[116:120] = b"RM40"
        p[370:374] = b"EX01"
        v = assets.parse_goal(bytes(p))
        self.assertEqual((v.gtype, v.text), (10, "Investigate the Cocoons."))
        self.assertEqual((v.field110, v.room_ref, v.refs), (7, "RM40", [(370, "EX01")]))
        self.assertEqual(v.block_a[0].rid, 7)
        self.assertEqual(len(v.block_a), 10)
        self.assertEqual(v.block_b[0].rid, 0x5845)  # "EX" as u16 - synthetic record id
        self.assertEqual(len(v.block_b[0].payload), 20)
        # zero-id block-B records are skipped, scan continues (engine 0x4071a3)
        p2 = bytearray(1330)
        struct.pack_into("<H", p2, 370, 6)
        struct.pack_into("<H", p2, 394 + 48, 99)  # rec2 id (rec1 @394 id=0)
        v2 = assets.parse_goal(bytes(p2))
        self.assertEqual([b.rid for b in v2.block_b], [6, 99])
        with self.assertRaises(assets.AssetsError):
            assets.parse_goal(bytes(100))

    def test_nonascii_rejected(self):
        p = bytearray(70)
        p[10] = 0xFF
        with self.assertRaises(assets.AssetsError):
            assets.parse_lply(bytes(p))


class TestMapSynthetic(unittest.TestCase):
    def test_mapd_room(self):
        p = bytearray(296)
        struct.pack_into("<HHHH", p, 0, 2752, 1472, 172, 184)
        p[8:22] = b"The greenhouse"
        p[40:55] = b"Greenhouse base"
        m = assets.parse_mapd(bytes(p))
        self.assertEqual((m.width, m.height, m.grid_w, m.grid_h, m.title, m.subtitle),
                         (2752, 1472, 172, 184, "The greenhouse", "Greenhouse base"))
        with self.assertRaises(assets.AssetsError):
            assets.parse_mapd(bytes(100))

        p = bytearray(812)
        p[0:4] = b"RM01"; p[4:18] = b"Communications"
        struct.pack_into("<H", p, 36, 3)
        struct.pack_into("<HH", p, 38, 1820, 183)
        struct.pack_into("<hh", p, 42, 65, 27)
        struct.pack_into("<hh", p, 46, -144, 78)
        r = assets.parse_room(bytes(p))
        self.assertEqual((r.room_id, r.name), ("RM01", "Communications"))
        self.assertEqual(r.points, [(1820, 183), (1885, 210), (1676, 261)])
        self.assertTrue(assets.point_in_polygon((1794, 218), r.points))  # triangle centroid
        self.assertFalse(assets.point_in_polygon((0, 0), r.points))
        with self.assertRaises(assets.AssetsError):
            assets.parse_room(bytes(p)[:-1])

    def test_door_exit_elev_roof(self):
        d = assets.parse_door(struct.pack("<8H", 3, 4, 8, 4, 8, 734, 749, 1))
        self.assertEqual((d.x, d.y), (734, 749))
        self.assertEqual(assets.grid_to_pixel(46, 91), (736, 728))

        p = bytearray(92)
        p[0:4] = b"EX01"; p[4:8] = b"RM53"
        struct.pack_into("<HH", p, 8, 46, 91)
        p[12:16] = b"RM39"
        struct.pack_into("<HH", p, 16, 46, 93)
        x = assets.parse_exit(bytes(p))
        self.assertEqual((x.name, x.room_a, x.grid_a, x.room_b, x.grid_b),
                         ("EX01", "RM53", (46, 91), "RM39", (46, 93)))

        p = bytearray(126)
        struct.pack_into("<HHH", p, 0, 10, 50, 3)
        p[6:10] = b"RM53"
        struct.pack_into("<HHHH", p, 10, 0x39, 51, 917, 410)
        p[18:22] = b"RM05"
        struct.pack_into("<HHHH", p, 22, 0x39, 25, 917, 203)
        v = assets.parse_elev(bytes(p))
        self.assertEqual((v.f0, v.elev_id, v.f4), (10, 50, 3))
        self.assertEqual([(s.room, s.code, s.stop_id, s.x, s.y) for s in v.stops],
                         [("RM53", 0x39, 51, 917, 410), ("RM05", 0x39, 25, 917, 203)])

        r = assets.parse_roof(struct.pack("<8H", 5101, 5201, 5301, 5401, 5501, 5601, 1684, 120))
        self.assertEqual(r.sprite_ids, (5101, 5201, 5301, 5401, 5501, 5601))
        self.assertEqual((r.x, r.y), (1684, 120))


class TestTemplatesSynthetic(unittest.TestCase):
    def test_sprt_sseq(self):
        v = assets.parse_sprt(struct.pack("<5H", 320, 240, 0, 981, 42))
        self.assertEqual((v.sseq_id, v.f0, v.f8), (981, 320, 42))
        with self.assertRaises(assets.AssetsError):
            assets.parse_sprt(bytes(9))
        # 22-byte header + frame program (0xFF-terminated) + zero padding to 34
        p = struct.pack("<11H", 1000, 40, 50, 0, 0, 35, 55, 5, 45, 10, 6)
        p += bytes([0, 1, 2, 3, 251, 255]) + bytes(34 - len(p) - 6)
        s = assets.parse_sseq(p)
        self.assertEqual((s.sheet_id, s.delay, s.width, s.height, s.anchor_x, s.anchor_y),
                         (1000, 50, 35, 55, 5, 45))
        self.assertEqual(s.program, bytes([0, 1, 2, 3, 251]))
        self.assertEqual(assets.sheet_frame_count(880, 55), 16)
        with self.assertRaises(assets.AssetsError):
            assets.sheet_frame_count(880, 54)
        with self.assertRaises(assets.AssetsError):
            assets.parse_sseq(bytes(20))  # too short / bad size class
        # program decode: frames + mark/jump/seek/restart + operand validation
        ev = assets.decode_program(bytes([0, 1, 2, 0xF9, 3, 0xF8, 0xFA, 0, 0xFB]))
        self.assertEqual(ev, [("frame", 0), ("frame", 1), ("frame", 2), ("mark",),
                              ("frame", 3), ("jump_mark",), ("seek", 0), ("restart",)])
        with self.assertRaises(assets.AssetsError):
            assets.decode_program(bytes([0xF6]))        # missing operand
        with self.assertRaises(assets.AssetsError):
            assets.decode_program(bytes([0xFA, 9]))     # seek beyond program
        # seek to exactly len(program) lands on the terminator (end) - accepted
        self.assertEqual(assets.decode_program(bytes([0xFA, 2])), [("seek", 2)])
        # 0xF4 is the largest frame byte (threshold is 0xF5)
        self.assertEqual(assets.decode_program(bytes([0xF4])), [("frame", 244)])
        # slice 194: display frames stop at end; variant ops skipped
        evs = [("frame", 0), ("set_variant", 232), ("frame", 1),
               ("frame", 2), ("end",), ("frame", 9)]
        self.assertEqual(assets.sseq_display_frames(evs), [0, 1, 2])
        self.assertEqual(assets.sseq_display_frames(evs[:4]), [0, 1, 2])
        self.assertEqual(assets.sseq_display_frames([("end",)]), [])
        self.assertEqual(assets.sseq_display_frames([]), [])
        bad = bytearray(p); bad[-1] = 7   # nonzero padding after terminator
        with self.assertRaises(assets.AssetsError):
            assets.parse_sseq(bytes(bad))
        with self.assertRaises(assets.AssetsError):
            assets.parse_sseq(p[:22] + bytes(12))  # no 0xFF terminator

    def test_templates(self):
        p = bytearray(34); struct.pack_into("<H", p, 0, 2); p[2:10] = b"Multiply"
        v = assets.parse_weft(bytes(p)); self.assertEqual((v.gtype, v.name), (2, "Multiply"))
        p = bytearray(302)
        for i, s in enumerate([b"grow", b"spin"]):
            p[2 + i * 6:2 + i * 6 + len(s)] = s
        v = assets.parse_mind(bytes(p)); self.assertEqual(v.slots, ["grow", "spin"])
        p = bytearray(296); p[0:10] = b"Ctrl Panel"
        self.assertEqual(assets.parse_view(bytes(p)).name, "Ctrl Panel")
        p = bytearray(172); p[0:16] = b"Digital Bookcase"; p[36:48] = b"Database of "
        v = assets.parse_pobj_template(bytes(p)); self.assertEqual(v.name, "Digital Bookcase")
        p = bytearray(68); p[0:5] = b"Plant"
        self.assertEqual(assets.parse_wtyp(bytes(p)).name, "Plant")
        p = bytearray(88); p[2:9] = b"Trooper"
        self.assertEqual(assets.parse_patr(bytes(p)).name, "Trooper")
        with self.assertRaises(assets.AssetsError):
            assets.parse_mind(bytes(100))


class TestSnd8Synthetic(unittest.TestCase):
    def test_wav_header_and_data(self):
        import tempfile
        samples = bytes([128, 129, 255, 0, 64])  # odd length -> pad byte
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "x.wav"
            assets.write_wav(out, assets.parse_snd8(samples))
            d = out.read_bytes()
        self.assertEqual(d[0:4], b"RIFF")
        self.assertEqual(struct.unpack_from("<I", d, 4)[0], 36 + 6)
        self.assertEqual(d[8:12], b"WAVE")
        fmt = struct.unpack_from("<HHIIHH", d, 20)
        self.assertEqual(fmt, (1, 1, 22050, 22050, 1, 8))
        self.assertEqual(struct.unpack_from("<I", d, 40)[0], 5)
        self.assertEqual(d[44:49], samples)
        self.assertEqual(d[49], 0)  # pad
        with self.assertRaises(assets.AssetsError):
            assets.parse_snd8(b"")


class TestFontSynthetic(unittest.TestCase):
    def _font(self):
        # header4: sheet_id=999, tracking=1; records@+4: A, B, terminator, zero pad record; payload 44 = 4+10*4
        p = bytearray(44)
        struct.pack_into("<HH", p, 0, 999, 1)
        struct.pack_into("<5H", p, 4, ord("A"), 0, 0, 2, 2)    # A at x0 w2, advance computed (2+tracking)
        struct.pack_into("<5H", p, 14, ord("B") | (9 << 8), 3, 0, 1, 2)   # B: advance_override=9
        return bytes(p)

    def test_parse_and_render(self):
        f = assets.parse_font(self._font())
        self.assertEqual((f.sheet_id, f.tracking), (999, 1))
        self.assertEqual([(g.char, g.width, g.x_offset) for g in f.glyphs], [("A", 2, 0), ("B", 1, 3)])
        # sheet 4x2: row0 = A A 0 B ; row1 = A 0 B 0 (index 1 = ink via palette idx1)
        sheet = assets.Cbmp(width=4, height=2, field12=0, field14=8, field16=0, field20=0,
                            inner=8, variant="plain", pixels=bytes([1, 1, 0, 1, 1, 0, 1, 0]))
        pal = bytes([0, 0, 0, 255, 255, 255] + [0] * 762)
        w, h, rows = assets.render_text(f, sheet, pal, "AB")
        self.assertEqual((w, h), (2 + 1 + 1, 2))  # A(2)+gap1+B(1)
        self.assertEqual(rows[0][3], 255)          # A pixel opaque
        self.assertEqual(rows[0][7], 255)          # second A pixel
        self.assertEqual(rows[0][11], 0)           # gap transparent
        # B first: fixed advance_override=9 puts A at x=9 (not width+tracking=2)
        w2, _h2, rows2 = assets.render_text(f, sheet, pal, "BA")
        self.assertEqual(w2, 9 + 2)
        self.assertEqual(rows2[0][9 * 4 + 3], 255)
        # no terminator record -> rejected
        no_term = struct.pack("<HH", 999, 1) + struct.pack("<5H", ord("A"), 0, 0, 2, 2) * 2
        with self.assertRaises(assets.AssetsError):
            assets.parse_font(no_term)
        with self.assertRaises(assets.AssetsError):
            assets.render_text(f, sheet, pal, "Z")
        with self.assertRaises(assets.AssetsError):
            assets.parse_font(bytes(20))           # bad size class
        bad = bytearray(self._font()); bad[-1] = 9  # nonzero tail
        with self.assertRaises(assets.AssetsError):
            assets.parse_font(bytes(bad))


class TestSaveSynthetic(unittest.TestCase):
    def test_save_cli_rejects_truncated_entries(self):
        """Falsifier DEFECT 1 regression: CLI must validate ALL sg types, not just sggm/sgpl."""
        import tempfile
        import test_blk0
        with tempfile.TemporaryDirectory() as td:
            for tname, badlen in [("sgwp", 61), ("sgmd", 605), ("sgpo", 441)]:
                f = Path(td) / f"bad_{tname}.res"
                f.write_bytes(test_blk0.build([(tname, 0, 2, 0, bytes(badlen))]))
                self.assertEqual(assets.main(["save", str(f)]), 1, tname)

    def test_sgpl_sgwp(self):
        p = bytearray(254)
        p[0:11] = b"Ray Griffin"
        p[32:36] = b"CO14"
        struct.pack_into("<i", p, 44, -1)
        struct.pack_into("<HH", p, 64, 27, 27)
        struct.pack_into("<HH", p, 68, 12070, 12270)
        struct.pack_into("<HhH", p, 78, 3, -1, 100)
        p[92:99] = b"Janitor"
        v = assets.parse_sgpl(bytes(p))
        self.assertEqual((v.name, v.tag, v.weapon_ref, v.grid_x, v.grid_y, v.sprite_a, v.health, v.job),
                         ("Ray Griffin", "CO14", -1, 27, 27, 12070, 100, "Janitor"))
        with self.assertRaises(assets.AssetsError):
            assets.parse_sgpl(bytes(253))

        p = bytearray(62)
        p[0:4] = b"WE01"; p[4:8] = b"RM27"
        struct.pack_into("<HHH", p, 8, 94, 71, 9)
        p[14:18] = b"W001"; p[22:26] = b"CO11"
        v = assets.parse_sgwp(bytes(p))
        self.assertEqual((v.wid, v.room, v.grid_x, v.grid_y, v.template, v.holder),
                         ("WE01", "RM27", 94, 71, "W001", "CO11"))

    def test_sggm_sgpo_sgex_sgrm_sggl_sgmd(self):
        p = bytearray(5836)
        struct.pack_into("<I", p, 0, 313771)
        t = b"Multiplayer 01 - Cavalry - Low (05:13)"
        p[206:206 + len(t)] = t
        log = b"[00:00] Emile: Alright troops.\x00"
        p[2368:2368 + len(log)] = log
        v = assets.parse_sggm(bytes(p))
        self.assertEqual(v.tick_ms, 313771)
        self.assertTrue(v.title.startswith("Multiplayer 01"))
        self.assertEqual(v.comms, ["[00:00] Emile: Alright troops."])
        with self.assertRaises(assets.AssetsError):
            assets.parse_sggm(bytes(100))

        p = bytearray(442)
        p[0:4] = b"P001"
        struct.pack_into("<HHH", p, 4, 1, 0, 0)
        struct.pack_into("<HH", p, 426, 1736, 1156)
        v = assets.parse_sgpo(bytes(p))
        self.assertEqual((v.oid, v.x, v.y), ("P001", 1736, 1156))

        p = bytearray(10); p[0:4] = b"EX01"
        self.assertEqual(assets.parse_sgex(bytes(p)).name, "EX01")
        p = bytearray(18); p[0:4] = b"RM30"
        struct.pack_into("<H", p, 6, 680)
        self.assertEqual(assets.parse_sgrm(bytes(p)).fields[1], 680)
        p = bytearray(332); struct.pack_into("<HH", p, 0, 12, 3)
        sg = assets.parse_sggl(bytes(p))
        self.assertEqual((sg.gid, sg.state), (12, 3))

        p = bytearray(606)
        p[0:4] = b"A00P"
        p[6:11] = b"nullP"          # slot0: name null, timer i32 = 'P' = 80
        p[36:41] = b"growO"         # slot1: name grow, timer = 'O' = 79
        p[44:48] = b"A00P"          # slot1 target @+8
        p[48:52] = b"RM34"          # slot1 ref2 @+12
        p[56:60] = b"\xff\xff\xff\xff"  # slot1 ref3 @+20: empty marker
        struct.pack_into("<i", p, 6 + 2 * 30 + 4, -32)   # slot2 timer negative (signedness pin)
        v = assets.parse_sgmd(bytes(p))
        self.assertEqual(v.slots[2].timer, -32)
        self.assertEqual(v.alien_id, "A00P")
        self.assertEqual(len(v.slots), 20)
        self.assertEqual((v.slots[0].name, v.slots[0].timer), ("null", 80))
        self.assertEqual((v.slots[1].name, v.slots[1].timer, v.slots[1].target,
                          v.slots[1].ref2, v.slots[1].ref3),
                         ("grow", 79, "A00P", "RM34", ""))
        with self.assertRaises(assets.AssetsError):
            assets.parse_sgmd(bytes(605))


class TestRealFiles(unittest.TestCase):
    ROOT = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"

    def _get(self, name):
        f = self.ROOT / name
        if not f.exists():
            self.skipTest("original game files not present")
        return blk0.parse_file(f)

    def test_map1_floor(self):
        blk, data = self._get("Map1.res")
        e = blk.entries[198]
        c = assets.parse_cbmp(data[e.payload_offset:e.data_offset + e.size])
        self.assertEqual((c.variant, c.width, c.height), ("plain", 2752, 1472))
        pal_e = blk.entry("pal0", 0)
        pal = assets.parse_palette(data[pal_e.payload_offset:pal_e.data_offset + pal_e.size])
        self.assertEqual(c.pixels[0], 0x5C)
        self.assertEqual(pal[0x5C * 3:0x5C * 3 + 3], pal[c.pixels[0] * 3:c.pixels[0] * 3 + 3])

    def test_rowtable_real_entry(self):
        blk, data = self._get("Map2.res")
        e = blk.entries[86]
        c = assets.parse_cbmp(data[e.payload_offset:e.data_offset + e.size])
        self.assertEqual(c.variant, "rowtable")
        self.assertEqual((c.width, c.height), (70, 47))
        self.assertEqual(len(c.rows), 47)
        self.assertEqual(len(c.pixels), 70 * 47)
        # Row 0: skip27 (0x36), copy17 literals starting 0x78, skip26 (0x34)
        self.assertEqual(list(c.pixels[:27]), [0] * 27)
        self.assertEqual(c.pixels[27], 0x78)
        self.assertEqual(list(c.pixels[67:70]), [0, 0, 0])

    def test_all_cbmp_variants_sweep(self):
        files = sorted(self.ROOT.glob("*.res")) + sorted(self.ROOT.glob("*.RES"))
        if not files:
            self.skipTest("original game files not present")
        counts = {}
        for f in files:
            blk, data = blk0.parse_file(f)
            for e in blk.entries:
                if e.type != "cbmp":
                    continue
                c = assets.parse_cbmp(data[e.payload_offset:e.data_offset + e.size])
                self.assertEqual(len(c.pixels), c.width * c.height, f"{f.name}#{e.index}")
                counts[c.variant] = counts.get(c.variant, 0) + 1
        self.assertEqual(counts, {"plain": 1212, "rowtable": 1230})

    def test_all_scen_headers(self):
        files = sorted(self.ROOT.glob("Scen*.res"))
        if not files:
            self.skipTest("original game files not present")
        self.assertEqual(len(files), 41)
        kinds = {}
        for f in files:
            blk, data = blk0.parse_file(f, verify_crc=True)
            e = blk.entry("scen", 0)
            s = assets.parse_scen(data[e.payload_offset:e.data_offset + e.size])
            self.assertTrue(s.title, f.name)
            self.assertIn(s.kind, (0, 2, 4), f.name)
            kinds[s.kind] = kinds.get(s.kind, 0) + 1
        self.assertEqual(kinds, {0: 28, 2: 10, 4: 3})

    def test_zero_dimension_rejected(self):
        with self.assertRaises(assets.AssetsError):
            assets.parse_cbmp(plain_cbmp(0, 5, b""))
        with self.assertRaises(assets.AssetsError):
            assets.parse_cbmp(HDR.pack(b"cbmp", 0, 4, 0, 3, 776, 0, 0))

    def test_cli_invalid_lookups_fail_cleanly(self):
        """Falsifier R1 slice-2 DEFECT 1/2 regressions: exit 1, no traceback."""
        import tempfile
        map1 = self.ROOT / "Map1.res"
        save = self.ROOT / "SAVE9999.RES"
        if not map1.exists():
            self.skipTest("original game files not present")
        with tempfile.TemporaryDirectory() as td:
            out = str(Path(td) / "x.png")
            self.assertEqual(assets.main(["scen", str(map1)]), 1)                    # no scen entry
            self.assertEqual(assets.main(["cbmp-png", str(map1), out, "--index", "99999"]), 1)
            self.assertEqual(assets.main(["cbmp-png", str(map1), out, "--index", "-1"]), 1)
            self.assertEqual(assets.main(["cbmp-png", str(map1), out, "--id", "999999"]), 1)
            self.assertEqual(assets.main(["cbmp-png", str(map1), out, "--group", "999999"]), 1)  # group alone
            self.assertEqual(assets.main(["cbmp-png", str(map1), out, "--index", "198", "--id", "0"]), 1)
            self.assertFalse(Path(out).exists())
            if save.exists():  # zero cbmp entries: default selector must not crash
                self.assertEqual(assets.main(["cbmp-png", str(save), out]), 1)
                self.assertFalse(Path(out).exists())

    def test_cli_default_selector_picks_largest_cbmp(self):
        import tempfile
        stdres = self.ROOT / "Stdres.res"
        if not stdres.exists():
            self.skipTest("original game files not present")
        blk, data = blk0.parse_file(stdres)
        cands = []
        for e in blk.entries:
            if e.type == "cbmp":
                c = assets.parse_cbmp(data[e.payload_offset:e.data_offset + e.size])
                cands.append((e.size, c.width, c.height))
        _, exp_w, exp_h = max(cands)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "x.png"
            self.assertEqual(assets.main(["cbmp-png", str(stdres), str(out)]), 0)
            png = out.read_bytes()
            self.assertEqual(struct.unpack_from(">II", png, 16), (exp_w, exp_h))

    def _first(self, fname, t):
        blk, data = self._get(fname)
        e = next(x for x in blk.entries if x.type == t)
        return blk, data, e

    def test_first_entities_real(self):
        _, data, e = self._first("Scen00.res", "lply")
        v = assets.parse_lply(data[e.payload_offset:e.data_offset + e.size])
        self.assertEqual((v.grid_x, v.grid_y, v.room, v.role, v.name, v.tag),
                         (23, 152, "RM10", 4, "Steve Hani", "COMM"))
        _, data, e = self._first("Scen01.res", "lply")
        v = assets.parse_lply(data[e.payload_offset:e.data_offset + e.size])
        self.assertEqual((v.name, v.room, v.grid_x, v.grid_y, v.tag), ("Dexter", "RM49", 130, 71, "dext"))
        _, data, e = self._first("Scen01.res", "goal")
        # Scen01 goals: first has no text? find the "Investigate" one by id 12
        blk, data = blk0.parse_file(self.ROOT / "Scen01.res")
        e = blk.entry("goal", 12)
        v = assets.parse_goal(data[e.payload_offset:e.data_offset + e.size])
        self.assertEqual((v.gtype, v.text), (10, "Investigate the Cocoons."))
        self.assertEqual(v.room_ref, "RM40")
        self.assertIn("RM40", [t for _o, t in v.refs])
        e11 = blk.entry("goal", 11)
        v11 = assets.parse_goal(data[e11.payload_offset:e11.data_offset + e11.size])
        self.assertEqual(v11.refs[0], (374, "EX68"))
        self.assertEqual([b.rid for b in v.block_b], [39, 20, 4])
        self.assertEqual(v11.block_a[0].rid, 1)
        self.assertEqual(len(v11.block_a), 10)
        self.assertEqual(len(v11.block_b[0].payload), 20)
        self.assertEqual([b.rid for b in v11.block_b], [6, 6, 4, 4, 4])
        self.assertEqual(v11.block_b[0].payload[:4], b"EX68")

    def test_entities_sweep_all_scenarios(self):
        files = sorted(self.ROOT.glob("Scen*.res"))
        if not files:
            self.skipTest("original game files not present")
        counts = {}
        parsers = {"lply": assets.parse_lply, "lwea": assets.parse_lwea, "lpob": assets.parse_lpob,
                   "alie": assets.parse_alie, "goal": assets.parse_goal}
        for f in files:
            blk, data = blk0.parse_file(f)
            for e in blk.entries:
                if e.type in parsers:
                    v = parsers[e.type](data[e.payload_offset:e.data_offset + e.size])
                    counts[e.type] = counts.get(e.type, 0) + 1
                    if e.type in ("lply", "lwea"):
                        self.assertTrue(v.room.startswith("RM"), f"{f.name}#{e.index} room={v.room!r}")
        self.assertEqual(counts, {"lply": 2338, "lwea": 847, "lpob": 433, "alie": 41, "goal": 1026})

    def test_entities_cli(self):
        import contextlib, io
        f = self.ROOT / "Scen01.res"
        if not f.exists():
            self.skipTest("original game files not present")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(assets.main(["entities", str(f), "--limit", "2"]), 0)
        out = buf.getvalue()
        self.assertIn("Dexter", out)
        self.assertIn("lply: 26", out)
        self.assertIn("goal: 11", out)

    def test_map1_structures_real(self):
        blk, data = self._get("Map1.res")
        md = [assets.parse_mapd(data[e.payload_offset:e.data_offset + e.size])
              for e in blk.entries if e.type == "mapd"]
        self.assertEqual(len(md), 2)
        self.assertEqual((md[0].width, md[0].height, md[0].title), (2752, 1472, "The greenhouse"))
        rooms = {assets.parse_room(data[e.payload_offset:e.data_offset + e.size]).room_id: e
                 for e in blk.entries if e.type == "room"}
        self.assertEqual(len(rooms), 38)
        rm01 = assets.parse_room(data[rooms["RM01"].payload_offset:rooms["RM01"].data_offset + rooms["RM01"].size])
        self.assertEqual(rm01.name, "Communications")
        self.assertEqual(rm01.points[0], (1820, 183))
        self.assertEqual(rm01.points[-1], (1676, 261))
        self.assertEqual(len(rm01.points), 7)

    def test_all_maps_sweep_and_spawn_containment(self):
        files = sorted(self.ROOT.glob("Map*.res"))
        if not files:
            self.skipTest("original game files not present")
        parsers = {"mapd": assets.parse_mapd, "room": assets.parse_room, "door": assets.parse_door,
                   "exit": assets.parse_exit, "elev": assets.parse_elev, "roof": assets.parse_roof}
        counts = {}
        for f in files:
            blk, data = blk0.parse_file(f)
            md = assets.parse_mapd(data[blk.entry("mapd", 0).payload_offset:
                                        blk.entry("mapd", 0).data_offset + blk.entry("mapd", 0).size])
            self.assertEqual((md.grid_w, md.grid_h), (md.width // 16, md.height // 8), f.name)
            for e in blk.entries:
                if e.type in parsers:
                    v = parsers[e.type](data[e.payload_offset:e.data_offset + e.size])
                    counts[e.type] = counts.get(e.type, 0) + 1
                    if e.type == "door":
                        self.assertTrue(0 <= v.x < md.width and 0 <= v.y < md.height, f.name)
                    if e.type == "roof":
                        self.assertTrue(0 <= v.x < md.width and 0 <= v.y < md.height, f.name)
                        self.assertEqual(v.sprite_ids, tuple(v.sprite_ids[0] + 100 * i for i in range(6)), f.name)
        self.assertEqual(counts["mapd"], 12)
        # Uniquely-matched scenario->map pairs: every lply spawn lands in its room polygon.
        pairs = [("Scen02.res", "Map1.res"), ("Scen04.res", "Map2.res"), ("Scen05.res", "Map1.res"),
                 ("Scen12.res", "Map3.res"), ("Scen36.res", "Map2.res")]
        for scen, mapn in pairs:
            sblk, sdata = blk0.parse_file(self.ROOT / scen)
            mblk, mdata = blk0.parse_file(self.ROOT / mapn)
            roompts = {}
            for e in mblk.entries:
                if e.type == "room":
                    r = assets.parse_room(mdata[e.payload_offset:e.data_offset + e.size])
                    roompts[r.room_id] = r.points
            n = 0
            for e in sblk.entries:
                if e.type != "lply":
                    continue
                v = assets.parse_lply(sdata[e.payload_offset:e.data_offset + e.size])
                pt = assets.grid_to_pixel(v.grid_x, v.grid_y)
                self.assertTrue(assets.point_in_polygon(pt, roompts[v.room]),
                                f"{scen} {v.name}@{pt} not in {v.room}")
                n += 1
            self.assertGreater(n, 0, scen)

    def test_map_overlay_cli(self):
        import contextlib, io, tempfile
        m1 = self.ROOT / "Map1.res"
        s2 = self.ROOT / "Scen02.res"
        if not m1.exists():
            self.skipTest("original game files not present")
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "ov.png"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(assets.main(["map-overlay", str(m1), str(out), "--scen", str(s2)]), 0)
            png = out.read_bytes()
            self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(struct.unpack_from(">II", png, 16), (2752, 1472))
            self.assertIn("The greenhouse", buf.getvalue())

    def test_templates_sweep_stdres(self):
        blk, data = self._get("Stdres.res")
        by = {}
        for e in blk.entries:
            by.setdefault(e.type, []).append(e)
        # sprt: every sseq_id resolves to a shipped sseq entry
        sseq_ids = {e.id for e in by.get("sseq", [])}
        self.assertEqual(len(by["sprt"]), 145)
        for e in by["sprt"]:
            v = assets.parse_sprt(data[e.payload_offset:e.data_offset + e.size])
            self.assertIn(v.sseq_id, sseq_ids)
        # sseq: 22-byte header + 0xFF-terminated program + zero padding for all
        self.assertEqual(len(by["sseq"]), 1668)
        for e in by["sseq"]:
            v = assets.parse_sseq(data[e.payload_offset:e.data_offset + e.size])
            self.assertGreater(v.width, 0); self.assertGreater(v.height, 0)
            self.assertGreaterEqual(len(v.program), 1)
        # named templates
        wefts = [assets.parse_weft(data[e.payload_offset:e.data_offset + e.size]) for e in by["weft"]]
        self.assertEqual(len(wefts), 18)
        self.assertIn("Multiply", [w.name for w in wefts])
        self.assertIn("Grow", [w.name for w in wefts])
        minds = [assets.parse_mind(data[e.payload_offset:e.data_offset + e.size]) for e in by["mind"]]
        self.assertEqual(minds[0].slots[:3], ["grow", "spin", "nest"])
        self.assertEqual(len(by["pobj"]), 72)
        pobjs = [assets.parse_pobj_template(data[e.payload_offset:e.data_offset + e.size]) for e in by["pobj"]]
        self.assertTrue(any(p.name == "Digital Bookcase" for p in pobjs))
        self.assertEqual(len(by["wtyp"]), 23)
        self.assertEqual(len(by["patr"]), 21)
        self.assertEqual(len(by["view"]), 167)
        views = [assets.parse_view(data[e.payload_offset:e.data_offset + e.size]) for e in by["view"]]
        self.assertTrue(any(v.name == "Ctrl Panel" for v in views))
        self.assertTrue(any(v.name == "Minimap" for v in views))

    def test_portrait_cbmp_dims(self):
        blk, data = self._get("Stdres.res")
        for sid, w, h in [(12181, 68, 100), (12301, 27, 32)]:
            e = blk.entry("cbmp", sid, 2)
            c = assets.parse_cbmp(data[e.payload_offset:e.data_offset + e.size])
            self.assertEqual((c.variant, c.width, c.height), ("plain", w, h))

    def test_snd8_cli_and_real(self):
        import contextlib, io, tempfile
        f = self.ROOT / "Scen01.res"
        if not f.exists():
            self.skipTest("original game files not present")
        blk, data = blk0.parse_file(f)
        expect = [e for e in blk.entries if e.type == "snd8"]
        self.assertEqual(len(expect), 11)
        with tempfile.TemporaryDirectory() as td:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(assets.main(["snd8", str(f), td]), 0)
            wavs = sorted(Path(td).glob("*.wav"))
            self.assertEqual(len(wavs), 11)
            for w in wavs:
                d = w.read_bytes()
                self.assertEqual(struct.unpack_from("<I", d, 24)[0], 22050)
                self.assertEqual(struct.unpack_from("<H", d, 34)[0], 8)

    def test_sseq_sheet_real(self):
        blk, data = self._get("Stdres.res")
        e = blk.entry("sseq", 1160)
        s = assets.parse_sseq(data[e.payload_offset:e.data_offset + e.size])
        self.assertEqual((s.sheet_id, s.width, s.height), (1000, 35, 55))
        self.assertEqual(s.program, bytes([15, 1, 2, 3, 4, 247, 0, 5, 6, 7, 8, 9, 10, 11, 12, 247, 1, 13, 14, 251]))
        sh = blk.entry("cbmp", s.sheet_id)
        sheet = assets.parse_cbmp(data[sh.payload_offset:sh.data_offset + sh.size])
        self.assertEqual((sheet.width, sheet.height), (35, 880))
        self.assertEqual(assets.sheet_frame_count(sheet.height, s.height), 16)

    def test_sseq_programs_real(self):
        blk, data = self._get("Stdres.res")
        def prog(sid):
            e = blk.entry("sseq", sid)
            return assets.parse_sseq(data[e.payload_offset:e.data_offset + e.size]).events
        self.assertEqual(prog(1160), [
            ("frame", 15), ("frame", 1), ("frame", 2), ("frame", 3), ("frame", 4),
            ("set_variant_indirect", 0), ("frame", 5), ("frame", 6), ("frame", 7),
            ("frame", 8), ("frame", 9), ("frame", 10), ("frame", 11), ("frame", 12),
            ("set_variant_indirect", 1), ("frame", 13), ("frame", 14), ("restart",)])
        self.assertEqual(prog(982), [("frame", n) for n in (0, 1, 2, 3, 4, 5, 5, 4, 3, 2, 1, 1)] + [("restart",)])
        self.assertEqual(prog(991), [("frame", n) for n in (0, 1, 2, 3, 4, 4, 4, 4)] + [("restart",)])
        self.assertEqual(prog(981), [("frame", 0)])
        # FE operands >= 0xF5 are consumed as operands, not opcodes (sseq20022 has FE FA pairs)
        self.assertIn(("delay_ms", 250), prog(20022))

    def test_sseq_png_cli(self):
        import contextlib, io, tempfile
        f = self.ROOT / "Stdres.res"
        if not f.exists():
            self.skipTest("original game files not present")
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "strip.png"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(assets.main(
                    ["sseq-png", str(f), str(out), "--id", "1160", "--palette-id", "100"]), 0)
            png = out.read_bytes()
            self.assertEqual(struct.unpack_from(">II", png, 16), (560, 55))  # 16 frames x 35w
            # invalid id fails cleanly
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(assets.main(
                    ["sseq-png", str(f), str(Path(td) / "no.png"), "--id", "999999"]), 1)

    def test_fonts_real_and_render(self):
        import contextlib, io, tempfile
        blk, data = self._get("Stdres.res")
        f1 = assets.parse_font(data[blk.entry("font", 15001).payload_offset:
                                     blk.entry("font", 15001).data_offset + blk.entry("font", 15001).size])
        self.assertEqual(f1.sheet_id, 15001)
        self.assertEqual(f1.glyphs[0].char, "\x01")
        self.assertEqual("".join(g.char for g in f1.glyphs[1:]), "0123456789%()+,-.")
        self.assertTrue(all(g.height == 12 for g in f1.glyphs))
        self.assertEqual(f1.tracking, 0)
        self.assertTrue(all(g.advance_override == 9 for g in f1.glyphs))  # tabular advance 9
        f2 = assets.parse_font(data[blk.entry("font", 15002).payload_offset:
                                     blk.entry("font", 15002).data_offset + blk.entry("font", 15002).size])
        self.assertEqual(len(f2.glyphs), 94)
        self.assertEqual(f2.glyphs[1].char, "!")
        self.assertEqual(f2.glyphs[-1].char, " ")
        sheet_e = blk.entry("cbmp", f2.sheet_id)
        sheet = assets.parse_cbmp(data[sheet_e.payload_offset:sheet_e.data_offset + sheet_e.size])
        self.assertEqual((sheet.width, sheet.height), (622, 11))
        pals = [x for x in blk.entries if x.type == "pal0"]
        pal = assets.parse_palette(data[pals[0].payload_offset:pals[0].data_offset + pals[0].size])
        self.assertEqual(f2.tracking, 1)
        self.assertTrue(all(g.advance_override == 6 for g in f2.glyphs if g.char.isdigit()))
        self.assertTrue(all(g.advance_override == 0 for g in f2.glyphs if g.char.isalpha()))
        # tabular digits in 15001: "11" second glyph starts at x=9, not x=width+tracking
        s1 = assets.parse_cbmp(data[blk.entry("cbmp", f1.sheet_id).payload_offset:
                                     blk.entry("cbmp", f1.sheet_id).data_offset + blk.entry("cbmp", f1.sheet_id).size])
        w1, _hh, rows1 = assets.render_text(f1, s1, pal, "11")
        one_w = [g.width for g in f1.glyphs if g.char == "1"][0]
        self.assertEqual(w1, 9 + one_w)
        self.assertTrue(any(rows1[0][x * 4 + 3] for x in range(9, w1)))
        # tabular digits in 15002: "1998" advances 6 per digit
        w9, _hh9, _r9 = assets.render_text(f2, sheet, pal, "1998")
        eight_w = [g.width for g in f2.glyphs if g.char == "8"][0]
        self.assertEqual(w9, 18 + eight_w)
        w, h, rows = assets.render_text(f2, sheet, pal, "Enemy Infestation 1998")
        self.assertEqual(h, 11)
        opaque = sum(1 for r in rows for i in range(3, len(r), 4) if r[i])
        self.assertGreater(opaque, 500)
        # CLI (scaled x3)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "t.png"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(assets.main(["font-png", str(self.ROOT / "Stdres.res"), str(out),
                                              "--font", "15002", "--text", "Enemy"]), 0)
            exp_w = assets.render_text(f2, sheet, pal, "Enemy")[0] * 3
            self.assertEqual(struct.unpack_from(">II", out.read_bytes(), 16), (exp_w, 33))

    def test_save0000_real_and_sweep(self):
        blk, data = self._get("save0000.res")
        e = blk.entry("sggm", 0)
        v = assets.parse_sggm(data[e.payload_offset:e.data_offset + e.size])
        self.assertEqual(v.tick_ms, 313771)
        self.assertTrue(v.title.startswith("Multiplayer 01"))
        self.assertTrue(any("Emile" in c for c in v.comms))
        e = blk.entry("sgpl", 0)
        pl = assets.parse_sgpl(data[e.payload_offset:e.data_offset + e.size])
        self.assertEqual((pl.name, pl.job, pl.health, pl.grid_x, pl.grid_y, pl.sprite_a, pl.sprite_b),
                         ("Ray Griffin", "Janitor", 100, 27, 27, 12070, 12270))
        e = blk.entry("sgmd", 0)
        md = assets.parse_sgmd(data[e.payload_offset:e.data_offset + e.size])
        self.assertEqual(md.alien_id, "A00P")
        self.assertTrue(md.slots[1].name.startswith("grow"))
        # sweep all saves
        files = sorted(self.ROOT.glob("save*.res")) + sorted(self.ROOT.glob("SAVE*.RES"))
        self.assertEqual(len(files), 20)
        parsers = {"sggm": assets.parse_sggm, "sgpl": assets.parse_sgpl, "sgwp": assets.parse_sgwp,
                   "sgpo": assets.parse_sgpo, "sgex": assets.parse_sgex, "sgrm": assets.parse_sgrm,
                   "sggl": assets.parse_sggl, "sgmd": assets.parse_sgmd}
        counts = {}
        for f in files:
            b2, d2 = blk0.parse_file(f)
            for e2 in b2.entries:
                if e2.type in parsers:
                    parsed = parsers[e2.type](d2[e2.payload_offset:e2.data_offset + e2.size])
                    if e2.type == "sgmd":
                        self.assertTrue(all(s.timer == 80 for s in parsed.slots if s.name == "null"),
                                        f"{f.name} sgmd null timer invariant")
                    counts[e2.type] = counts.get(e2.type, 0) + 1
        self.assertEqual(counts, {"sggm": 20, "sgpl": 713, "sgwp": 404, "sgpo": 345,
                                  "sgex": 952, "sgrm": 776, "sggl": 540, "sgmd": 372})

    def test_save_cli(self):
        import contextlib, io
        f = self.ROOT / "save0000.res"
        if not f.exists():
            self.skipTest("original game files not present")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(assets.main(["save", str(f)]), 0)
        out = buf.getvalue()
        self.assertIn("Ray Griffin", out)
        self.assertIn("Multiplayer 01", out)
        self.assertIn("tick_ms=313771", out)

    def test_scen01_values(self):
        blk, data = self._get("Scen01.res")
        e = blk.entry("scen", 0)
        s = assets.parse_scen(data[e.payload_offset:e.data_offset + e.size])
        self.assertEqual((s.kind, s.title, s.version), (0, "Prologue - Alien Arrival", "4.0"))


class TestGoalSemantics(unittest.TestCase):
    """Slice 20: goal ctor copy fidelity, dispatch tables, block-A evaluator.
    Engine refs: ctor 0x40702c, evaluator 0x4075ec (jump table 0x4075dc),
    tables VA 0x45e318 (A) / 0x45e438 (B) in Ei.exe."""

    def _goal(self):
        p = bytearray(1330)
        struct.pack_into("<H", p, 0, 10)
        p[2:27] = b"Investigate the Cocoons.\0"
        struct.pack_into("<HH", p, 102, 149, 1)   # link_a (id, state)
        struct.pack_into("<HH", p, 106, 151, 0)   # link_b
        # block A rec0: rid=10, op=2 (>), operand=-3, tail=(11,22,33,44,55)
        struct.pack_into("<HHh", p, 110, 10, 2, -3)
        struct.pack_into("<5I", p, 116, 11, 22, 33, 44, 55)
        # block B rec0: rid=4, f2=7, payload 0..19
        struct.pack_into("<HH", p, 370, 4, 7)
        p[374:394] = bytes(range(20))
        return assets.parse_goal(bytes(p))

    def test_ctor_copy_fidelity(self):
        v = self._goal()
        self.assertEqual(v.text, "Investigate the Cocoons.")
        self.assertEqual((v.link_a, v.link_b), ((149, 1), (151, 0)))
        rec = v.block_a[0]
        self.assertEqual((rec.rid, rec.op, rec.operand), (10, 2, -3))
        self.assertEqual(rec.params, (11, 22, 33, 44, 55))  # ctor copies all 5 tail dwords (loop @0x407153, 5 iters)
        b = v.block_b[0]
        self.assertEqual((b.rid, b.f2), (4, 7))
        self.assertEqual(b.copied, bytes(range(20)))     # ctor copies whole 20B payload (loop @0x407264, 5 iters)
        self.assertEqual(b.payload, bytes(range(20)))

    def test_op_truth_table(self):
        # (op, value, operand, expected) — boundaries discriminate >= vs > etc.
        cases = [
            (0, 5, 5, True), (0, 5, 6, False),
            (1, 5, 6, True), (1, 5, 5, False),
            (2, 6, 5, True), (2, 5, 5, False), (2, 4, 5, False),
            (3, 4, 5, True), (3, 5, 5, False), (3, 6, 5, False),
            (2, -1, -3, True), (3, -5, -3, True),  # signed comparisons
        ]
        for op, value, operand, expected in cases:
            self.assertEqual(assets.goal_op_passes(op, value, operand), expected,
                             f"op={op} value={value} operand={operand}")
        with self.assertRaises(assets.AssetsError):
            assets.goal_op_passes(4, 1, 1)

    def test_evaluate_block_a_and_semantics(self):
        v = self._goal()  # rec0: rid10 op2 operand -3 ; rec1..9 rid0 (skipped)
        self.assertTrue(assets.evaluate_block_a(v, {10: 0}))     # 0 > -3
        self.assertFalse(assets.evaluate_block_a(v, {10: -3}))   # boundary: not >
        self.assertFalse(assets.evaluate_block_a(v, {10: -4}))
        with self.assertRaises(KeyError):
            assets.evaluate_block_a(v, {})
        empty = assets.parse_goal(bytes(1330))
        self.assertTrue(assets.evaluate_block_a(empty, {}))      # no nodes -> engine returns 1
        # two-record AND discrimination (proper-OR mutant must fail):
        p = bytearray(1330)
        struct.pack_into("<HHh", p, 110, 10, 0, 5)    # rec0: rid10 == 5
        struct.pack_into("<HHh", p, 136, 20, 3, 7)    # rec1: rid20 < 7
        two = assets.parse_goal(bytes(p))
        self.assertTrue(assets.evaluate_block_a(two, {10: 5, 20: 3}))
        self.assertFalse(assets.evaluate_block_a(two, {10: 5, 20: 9}))   # second false -> AND false
        self.assertFalse(assets.evaluate_block_a(two, {10: 1, 20: 3}))   # first false -> AND false

    def test_tables_from_real_exe(self):
        exe_path = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation" / "Ei.exe"
        if not exe_path.exists():
            self.skipTest("Ei.exe not present")
        ta, tb = assets.parse_goal_tables(exe_path.read_bytes())
        self.assertEqual(len(ta), 35)
        self.assertEqual(len(tb), 59)
        self.assertEqual(ta[1].fn_va, 0x407800)
        self.assertEqual(ta[28].fn_va, 0x408878)
        self.assertEqual((tb[4].fn_va, tb[4].kind), (0x408998, 1))
        self.assertEqual(tb[9].kind, 2)
        self.assertEqual(sorted(set(x.kind for x in tb.values())), [1, 2])
        # every shipped goal rid resolves in the tables
        root = exe_path.parent
        for fn in sorted(root.glob("Scen*.res")):
            blk, data = blk0.parse_file(fn)
            for e in blk.entries:
                if e.type != "goal":
                    continue
                g = assets.parse_goal(data[e.payload_offset:e.data_offset + e.size])
                for rec in g.block_a:
                    if rec.rid:
                        self.assertIn(rec.rid, ta, f"{fn.name} blockA rid={rec.rid}")
                        self.assertIn(rec.op, (0, 1, 2, 3))
                for rec in g.block_b:
                    self.assertIn(rec.rid, tb, f"{fn.name} blockB rid={rec.rid}")

    def test_tables_reject_garbage(self):
        with self.assertRaises(assets.AssetsError):
            assets.parse_goal_tables(bytes(1000))
        with self.assertRaises(assets.AssetsError):
            assets.parse_goal_tables(bytes(500000))


class TestSpawnTemplates(unittest.TestCase):
    """Slice 21: lply.f46 -> patr template -> sseq formula (ctor 0x413bd8)."""

    def test_helper_values(self):
        self.assertTrue(assets.is_alien_kind(5))
        self.assertTrue(assets.is_alien_kind(11))
        self.assertFalse(assets.is_alien_kind(10))   # Robot: animated, not portrait-forced
        self.assertFalse(assets.is_alien_kind(20))
        self.assertEqual(assets.alien_portrait_id(7), 12002)
        self.assertEqual(assets.alien_portrait_id(11), 12006)
        self.assertIsNone(assets.alien_portrait_id(20))
        self.assertEqual(assets.spawn_sseq_id(20, 0), 1160)    # Trooper block
        self.assertEqual(assets.spawn_sseq_id(27, 4), 1220)    # shared Mechanic/Cook/Janitor block
        self.assertEqual(assets.spawn_sseq_id(25, 9), 1200)    # role 9 (engine-random) -> variant 0
        self.assertEqual(assets.spawn_sseq_id(25, 8), 1200)
        self.assertEqual(assets.spawn_sseq_id(21, 5), 1173)
        # slice 195: spawn_variant binary rule (@0x414568 idiv-8
        # remainder for roles 8/9, verbatim u16 otherwise)
        self.assertEqual(assets.spawn_variant(3), 3)
        self.assertEqual(assets.spawn_variant(10), 10)
        self.assertEqual(assets.spawn_variant(8, 13), 5)
        self.assertEqual(assets.spawn_variant(9, -13), -5)  # C remainder
        self.assertEqual(assets.spawn_variant(9, 16), 0)
        self.assertEqual(assets.spawn_variant(8), 0)        # default seam
        self.assertEqual(assets.spawn_sseq_id(20, 10), 1170)  # verbatim role

    def test_corpus_template_resolution(self):
        root = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"
        stdres = root / "Stdres.res"
        if not stdres.exists():
            self.skipTest("original game files not present")
        blk, data = blk0.parse_file(stdres)
        def pay(e):
            return data[e.payload_offset:e.data_offset + e.size]
        patr = {e.id: assets.parse_patr(pay(e)) for e in blk.entries if e.type == "patr"}
        sseq_ids = {e.id for e in blk.entries if e.type == "sseq"}
        cbmp_ids = {e.id for e in blk.entries if e.type == "cbmp"}
        kinds = {5: 0, 6: 0, 7: 0, 8: 0, 9: 0, 11: 0}
        n_colonist_kind = 0
        cross = {}
        for fn in sorted(root.glob("Scen*.res")):
            b2, d2 = blk0.parse_file(fn)
            for e in b2.entries:
                if e.type != "lply":
                    continue
                v = assets.parse_lply(d2[e.payload_offset:e.data_offset + e.size])
                self.assertIn(v.f46, patr, f"{fn.name} f46={v.f46} not a patr id")
                sid = assets.spawn_sseq_id(patr[v.f46].fields[0], v.role)
                self.assertIn(sid, sseq_ids, f"{fn.name} sseq {sid} missing")
                key = (assets.is_alien_kind(v.f46), 12000 <= v.sprite_a <= 12009, v.sprite_a == 0)
                cross[key] = cross.get(key, 0) + 1
                if assets.is_alien_kind(v.f46):
                    kinds[v.f46] += 1
                    self.assertIn(assets.alien_portrait_id(v.f46), cbmp_ids)
                else:
                    n_colonist_kind += 1
        self.assertEqual(sum(kinds.values()), 1681)
        self.assertEqual(n_colonist_kind, 657)
        self.assertEqual(cross, {(False, False, False): 647, (False, True, False): 10,
                                 (True, False, True): 87, (True, True, False): 1594})


class TestMindDispatch(unittest.TestCase):
    """Slice 23: MIND.C behaviour dispatch table (0x437610) + sgmd invariants."""

    def test_table_values(self):
        self.assertEqual(len(assets.MIND_BEHAVIOURS), 16)
        self.assertEqual(assets.MIND_BEHAVIOURS["grow"], (8, False))
        self.assertEqual(assets.MIND_BEHAVIOURS["spin"], (6, True))   # queen-gated
        self.assertEqual(assets.MIND_BEHAVIOURS["nest"], (8, True))   # queen-gated
        self.assertEqual(assets.MIND_BEHAVIOURS["null"], (0, False))
        self.assertEqual(assets.MIND_BEHAVIOURS["ambu"], (32, False))
        self.assertEqual(assets.MIND_BEHAVIOURS["atck"], (26, False))
        self.assertEqual(assets.MIND_BEHAVIOURS["lure"], (10, False))

    def test_lookup(self):
        self.assertEqual(assets.mind_behaviour("grow"), (8, False))
        self.assertEqual(assets.mind_behaviour("growXX"), (8, False))  # first-4 dispatch
        self.assertIsNone(assets.mind_behaviour(""))
        self.assertIsNone(assets.mind_behaviour("\x00\x00\x00\x00"))
        self.assertIsNone(assets.mind_behaviour("zzzz"))

    def test_corpus_mind_and_sgmd(self):
        root = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"
        stdres = root / "Stdres.res"
        if not stdres.exists():
            self.skipTest("original game files not present")
        blk, data = blk0.parse_file(stdres)
        def pay(e):
            return data[e.payload_offset:e.data_offset + e.size]
        # every template slot name dispatches; no duplicate names per template
        # (registrar 0x437ec4 rejects duplicates)
        for e in blk.entries:
            if e.type != "mind":
                continue
            m = assets.parse_mind(pay(e))
            self.assertEqual(len(m.slots), len(set(m.slots)), f"mind {e.id} dup slots {m.slots}")
            for name in m.slots:
                self.assertIsNotNone(assets.mind_behaviour(name), f"mind {e.id} slot {name!r}")
        # sgmd invariants over all saves
        n_null = n_empty = n_heal = 0
        save_files = sorted(set(root.glob("save*.res")) | set(root.glob("SAVE*.RES")))
        self.assertEqual(len(save_files), 20)  # incl. SAVE9999.RES (uppercase suffix)
        for fn in save_files:
            b2, d2 = blk0.parse_file(fn)
            for e in b2.entries:
                if e.type != "sgmd":
                    continue
                g = assets.parse_sgmd(d2[e.payload_offset:e.data_offset + e.size])
                for s in g.slots:
                    if s.name == "null":
                        n_null += 1
                        self.assertEqual(s.timer, 80)
                        self.assertEqual(s.behaviour_size, 0)
                    elif not s.name.strip("\x00"):
                        n_empty += 1
                        self.assertEqual(s.timer, 0)
                        self.assertIsNone(s.behaviour_size)
                    else:
                        self.assertIsNotNone(assets.mind_behaviour(s.name), f"{fn.name} slot {s.name!r}")
                        if s.name == "heal":
                            n_heal += 1
                            self.assertEqual(s.timer, 0)
        self.assertEqual((n_null, n_empty, n_heal), (372, 3446, 350))


class TestMindTemplateSelection(unittest.TestCase):
    """Slice 24: ctor mind-template branch (0x4141f5): patr.f0==1 -> lply word@68, else template 2."""

    def test_rule(self):
        self.assertEqual(assets.mind_template_for(1, 8), 8)
        self.assertEqual(assets.mind_template_for(1, 0), 0)
        self.assertEqual(assets.mind_template_for(0, 8), 2)
        self.assertEqual(assets.mind_template_for(0, 0), 2)

    def test_corpus(self):
        root = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"
        stdres = root / "Stdres.res"
        if not stdres.exists():
            self.skipTest("original game files not present")
        blk, data = blk0.parse_file(stdres)
        def pay(e):
            return data[e.payload_offset:e.data_offset + e.size]
        patr = {e.id: assets.parse_patr(pay(e)) for e in blk.entries if e.type == "patr"}
        # f0==1 kinds are exactly the alien kinds plus Robot (f46=10)
        self.assertEqual({pid for pid, t in patr.items() if t.f0 == 1}, {5, 6, 7, 8, 9, 10, 11})
        n_f1 = n_f0_word68 = n_f0 = 0
        for fn in sorted(root.glob("Scen*.res")):
            b2, d2 = blk0.parse_file(fn)
            for e in b2.entries:
                if e.type != "lply":
                    continue
                v = assets.parse_lply(d2[e.payload_offset:e.data_offset + e.size])
                t = patr[v.f46]
                if t.f0 == 1:
                    n_f1 += 1
                    self.assertTrue(0 <= v.mind_template_id <= 13,
                                    f"{fn.name} {v.tag} word68={v.mind_template_id}")
                    self.assertEqual(assets.mind_template_for(t.f0, v.mind_template_id), v.mind_template_id)
                else:
                    n_f0 += 1
                    if v.mind_template_id != 0:
                        n_f0_word68 += 1
                    self.assertEqual(assets.mind_template_for(t.f0, v.mind_template_id), 2)
        self.assertEqual(n_f1, 1691)       # 1681 alien-kind + 10 Robot
        self.assertEqual(n_f0, 647)
        self.assertEqual(n_f0_word68, 1)   # single f46=33 spawn; branch ignores it (template 2)


class TestGrowBehaviour(unittest.TestCase):
    """Slice 25: grow init/fn_b/fn_a semantics (0x435020/0x4350b4/0x435248)."""

    def test_initial_timer(self):
        self.assertEqual(assets.grow_initial_timer(80, 0), 0)
        self.assertEqual(assets.grow_initial_timer(50, 29), 59)
        self.assertEqual(assets.grow_initial_timer(0, 29), 79)   # clamped (109 -> 79)
        self.assertEqual(assets.grow_initial_timer(0, 0), 79)    # 80 -> 79 (boundary >=80)
        self.assertEqual(assets.grow_initial_timer(81, 0), -1)   # no lower clamp in engine

    def test_progress_step(self):
        # kind gate
        self.assertEqual(assets.grow_progress_step(7, 5, 3, 10, 4, 2), ("noop", 3, 4))
        self.assertEqual(assets.grow_progress_step(20, 5, 3, 10, 4, 2), ("noop", 3, 4))
        # counter exhausted -> cooldown_roll with rand10 timer
        self.assertEqual(assets.grow_progress_step(5, 0, 3, 10, 4, 2), ("cooldown_roll", 3, 2))
        self.assertEqual(assets.grow_progress_step(6, -1, 3, 10, 4, 9), ("cooldown_roll", 3, 9))
        # progress below field24 -> progress+1, timer untouched
        self.assertEqual(assets.grow_progress_step(5, 5, 3, 10, 4, 2), ("progress", 4, 4))
        self.assertEqual(assets.grow_progress_step(6, 5, 9, 10, 0, 2), ("progress", 10, 0))
        # progress reached field24, timer running -> timer+1
        self.assertEqual(assets.grow_progress_step(5, 5, 10, 10, 4, 2), ("timer_up", 10, 5))
        # progress reached, timer expired -> long reset 80-rand10
        self.assertEqual(assets.grow_progress_step(6, 5, 10, 10, 0, 3), ("timer_reset_long", 10, 77))

    def test_actuation(self):
        # Cocoon -> Grub consumes counter76
        self.assertEqual(assets.grow_actuation(5, 3, 7), (6, 2, 7))
        self.assertEqual(assets.grow_actuation(5, 0, 7), (None, 0, 7))
        # Grub -> scorer kind consumes 2 units of counter7a
        self.assertEqual(assets.grow_actuation(6, 3, 7, scorer_result=8), (8, 3, 5))
        self.assertEqual(assets.grow_actuation(6, 3, 2, scorer_result=9), (9, 3, 0))
        self.assertEqual(assets.grow_actuation(6, 3, 1, scorer_result=7), (None, 3, 0))
        self.assertEqual(assets.grow_actuation(6, 3, 0, scorer_result=7), (None, 3, -1))
        # other kinds unreachable/unchanged
        self.assertEqual(assets.grow_actuation(7, 3, 7), (None, 3, 7))
        self.assertEqual(assets.grow_rearm_timer(4), 4)

    def test_corpus_grow_slots(self):
        root = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"
        save_files = sorted(set(root.glob("save*.res")) | set(root.glob("SAVE*.RES")))
        if not save_files:
            self.skipTest("original game files not present")
        timers = []
        for fn in save_files:
            b2, d2 = blk0.parse_file(fn)
            for e in b2.entries:
                if e.type != "sgmd":
                    continue
                g = assets.parse_sgmd(d2[e.payload_offset:e.data_offset + e.size])
                timers += [s.timer for s in g.slots if s.name == "grow"]
        self.assertEqual(len(timers), 343)
        self.assertEqual((min(timers), max(timers)), (-6, 92))


class TestGrowScorer(unittest.TestCase):
    """Slice 26: FUN_435160 scorer lanes (100*count/divisor, INT_MAX on 0 divisor)."""

    def test_score_lane(self):
        self.assertEqual(assets.grow_score(10, 100), 10)
        self.assertEqual(assets.grow_score(1, 3), 33)          # trunc 100/3
        self.assertEqual(assets.grow_score(5, 0), 0x7FFFFFFF)  # zero divisor
        self.assertEqual(assets.grow_score(1, -3), -33)        # trunc toward zero (not floor -34)
        self.assertEqual(assets.grow_score(-1, 3), -33)
        self.assertEqual(assets.grow_score(0, 7), 0)

    def test_scorer_selection(self):
        # all zero -> Warrior default
        self.assertEqual(assets.grow_scorer(0, 0, 0, 100, 100, 100), 7)
        # strictly smallest lane wins
        self.assertEqual(assets.grow_scorer(10, 1, 5, 100, 100, 100), 8)
        self.assertEqual(assets.grow_scorer(10, 5, 1, 100, 100, 100), 9)
        self.assertEqual(assets.grow_scorer(1, 10, 10, 100, 100, 100), 7)
        # ties fall through to 7 even when 8/9 tie below s7
        self.assertEqual(assets.grow_scorer(10, 0, 0, 100, 100, 100), 7)
        self.assertEqual(assets.grow_scorer(10, 5, 5, 100, 100, 100), 7)
        # zero divisor makes lane INT_MAX (effectively excluded)
        self.assertEqual(assets.grow_scorer(100, 100, 100, 0, 100, 100), 7)   # s7 max, s8==s9 tie -> 7
        self.assertEqual(assets.grow_scorer(100, 100, 100, 0, 0, 100), 9)     # only s9 finite
        self.assertEqual(assets.grow_scorer(5, 5, 5, 0, 0, 0), 7)             # all INT_MAX -> 7
        # scaled comparison: divisor matters, not raw count
        self.assertEqual(assets.grow_scorer(50, 60, 70, 1000, 100, 100), 7)   # 5,60,70 -> 7
        self.assertEqual(assets.grow_scorer(50, 60, 70, 100, 1000, 100), 8)   # 50,6,70 -> 8

    def test_actuation_with_scorer(self):
        kind = assets.grow_scorer(10, 1, 5, 100, 100, 100)
        self.assertEqual(assets.grow_actuation(6, 3, 7, scorer_result=kind), (8, 3, 5))


class TestMindExecutorPieces(unittest.TestCase):
    """Slice 27: name predicate BST (0x437c54), lookup (0x437f7c), gate (0x437bf0)."""

    def test_name_predicate(self):
        for name in assets.MIND_BEHAVIOURS:
            self.assertTrue(assets.mind_name_known(name), name)
        for bogus in ("", "zzzz", "growx"[0:4].replace("grow", "GROW"), "nul", "attk", "expl0"[:4].upper()):
            self.assertFalse(assets.mind_name_known(bogus), bogus)
        self.assertTrue(assets.mind_name_known("spin"))  # queen-gating does not apply here

    def test_lookup(self):
        names = ["null", "grow", "atck", "grow"]  # dup only to prove first-match
        self.assertEqual(assets.mind_lookup(names, "grow"), 1)
        self.assertEqual(assets.mind_lookup(names, "null"), 0)
        self.assertIsNone(assets.mind_lookup(names, "heal"))
        self.assertIsNone(assets.mind_lookup([], "grow"))
        self.assertEqual(assets.mind_lookup(["growXX"], "grow"), 0)  # fourcc compare

    def test_gate(self):
        # Robot kind always excluded
        self.assertFalse(assets.behaviour_gate(10, True, True, 0, 100))
        # needs expl or ambu
        self.assertFalse(assets.behaviour_gate(7, False, False, 0, 100))
        self.assertTrue(assets.behaviour_gate(7, True, False, 0, 100))
        self.assertTrue(assets.behaviour_gate(7, False, True, 99, 100))
        # signed strict < against field7e
        self.assertFalse(assets.behaviour_gate(7, True, False, 50, 50))
        self.assertTrue(assets.behaviour_gate(7, True, False, 49, 50))
        self.assertTrue(assets.behaviour_gate(7, True, False, -5, 0))   # negative remainder passes < 0
        self.assertFalse(assets.behaviour_gate(7, True, False, 0, 0))
        self.assertFalse(assets.behaviour_gate(7, True, False, 0, -10))


class TestHuntBehaviour(unittest.TestCase):
    """Slice 28: hunt countdown (0x4355ce), adopt/retarget (0x435712/0x435739)."""

    def test_countdown(self):
        self.assertEqual(assets.hunt_countdown_step(9, 0), (0, False))    # Hunter exempt
        self.assertEqual(assets.hunt_countdown_step(9, 7), (7, False))
        self.assertEqual(assets.hunt_countdown_step(7, 0), (15, False))   # reload
        self.assertEqual(assets.hunt_countdown_step(7, 5), (4, False))
        self.assertEqual(assets.hunt_countdown_step(7, 1), (0, True))     # reaches 0 -> clear
        self.assertEqual(assets.hunt_countdown_step(5, 2), (1, False))

    def test_adopt_retarget(self):
        self.assertEqual(assets.hunt_adopt_target(0, 42), 42)
        self.assertEqual(assets.hunt_adopt_target(7, 42), 7)
        self.assertEqual(assets.hunt_adopt_target(0, 0), 0)
        self.assertEqual(assets.hunt_retarget(7, 42, 100, 50), (42, True))
        self.assertEqual(assets.hunt_retarget(7, 42, 50, 100), (7, False))
        self.assertEqual(assets.hunt_retarget(7, 42, 50, 50), (7, False))   # tie: no switch
        self.assertEqual(assets.hunt_retarget(7, 0, 100, 0), (7, False))    # null candidate
        self.assertEqual(assets.hunt_retarget(7, 7, 100, 0), (7, False))    # same target

    def test_corpus_hunt_slots(self):
        root = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"
        save_files = sorted(set(root.glob("save*.res")) | set(root.glob("SAVE*.RES")))
        if not save_files:
            self.skipTest("original game files not present")
        timers = collections.Counter()
        for fn in save_files:
            b2, d2 = blk0.parse_file(fn)
            for e in b2.entries:
                if e.type != "sgmd":
                    continue
                g = assets.parse_sgmd(d2[e.payload_offset:e.data_offset + e.size])
                for s in g.slots:
                    if s.name == "hunt":
                        timers[s.timer] += 1
        self.assertEqual(dict(timers), {0: 245, 220: 13})


class TestHuntActuation(unittest.TestCase):
    """Slice 29: fn_a tail order decision @0x4357a3-0x4357f3."""

    def test_order_matrix(self):
        # idle target state, not busy -> order 1 to target
        self.assertEqual(assets.hunt_actuation(0, 0, False), [1])
        # busy (FUN_40be18 != 0) and no retarget -> order 1 suppressed
        self.assertEqual(assets.hunt_actuation(0, 1, False), [])
        # retarget overrides busy
        self.assertEqual(assets.hunt_actuation(0, 1, True), [1])
        self.assertEqual(assets.hunt_actuation(0, 0, True), [1])
        # FUN_416a58 nonzero -> pre-order 0x12 issued, then order 1 regardless of busy
        self.assertEqual(assets.hunt_actuation(5, 1, False), [0x12, 1])
        self.assertEqual(assets.hunt_actuation(5, 0, True), [0x12, 1])
        self.assertEqual(assets.hunt_actuation(-1, 1, False), [0x12, 1])
        # 41672c-changed flag (ebx=2) also forces order 1 even when busy+not retargeted
        self.assertEqual(assets.hunt_actuation(0, 1, False, changed=True), [1])
        self.assertEqual(assets.hunt_actuation(0, 1, True, changed=False), [1])
        self.assertEqual(assets.hunt_actuation(0, 0, False, changed=True), [1])


class TestHuntSearch(unittest.TestCase):
    """Slice 44: shared candidate search FUN_435bc0 (release/store/range)."""

    def test_release_gate(self):
        self.assertFalse(assets.hunt_search_release(0, 1, 1))
        self.assertFalse(assets.hunt_search_release(55, 0, 1))
        self.assertFalse(assets.hunt_search_release(55, 1, 0))
        self.assertTrue(assets.hunt_search_release(55, 1, 1))

    def test_outcome(self):
        # no new candidate: return 0, slot kept or released-cleared
        self.assertEqual(assets.hunt_search_outcome(9, 220, 0, 55, 0, 1, 0), (55, False, 0))
        self.assertEqual(assets.hunt_search_outcome(9, 220, 0, 55, 1, 1, 0), (0, True, 0))
        # stored before kind switch; kind<5 / >6 -> range_param
        self.assertEqual(assets.hunt_search_outcome(4, 220, 77, 55, 1, 1, 0), (77, True, 220))
        self.assertEqual(assets.hunt_search_outcome(11, 210, 77, 0, 0, 0, 0), (77, False, 210))
        # kind 5 -> 0; kind 6 -> range if dist<12 (unsigned) else 20
        self.assertEqual(assets.hunt_search_outcome(5, 220, 77, 0, 0, 0, 99), (77, False, 0))
        self.assertEqual(assets.hunt_search_outcome(6, 220, 77, 0, 0, 0, 11), (77, False, 220))
        self.assertEqual(assets.hunt_search_outcome(6, 220, 77, 0, 0, 0, 12), (77, False, 20))
        self.assertEqual(assets.hunt_search_outcome(6, 210, 77, 0, 0, 0, -1), (77, False, 20))


class TestAtckBehaviour(unittest.TestCase):
    """Slice 30: atck effective range (0x435c17), timer add (0x435a27), fn_a head (0x435a48)."""

    def test_effective_range(self):
        self.assertEqual(assets.atck_effective_range(5, 3, 210), 0)     # Cocoon -> 0
        self.assertEqual(assets.atck_effective_range(6, 11, 210), 210)   # Grub near -> range
        self.assertEqual(assets.atck_effective_range(6, 12, 210), 20)    # Grub far -> 20 (boundary <12)
        self.assertEqual(assets.atck_effective_range(6, 500, 220), 20)
        self.assertEqual(assets.atck_effective_range(7, 500, 210), 210)  # Warrior -> range
        self.assertEqual(assets.atck_effective_range(9, 0, 220), 220)
        self.assertEqual(assets.atck_effective_range(4, 0, 210), 210)    # kind<5 -> range

    def test_timer_add(self):
        self.assertEqual(assets.atck_timer_add(0, 210), (210, 0))
        self.assertEqual(assets.atck_timer_add(5, 210), (215, 4))
        self.assertEqual(assets.atck_timer_add(5, 0), (5, 4))     # Cocoon effective 0
        self.assertEqual(assets.atck_timer_add(10, 20), (30, 9))

    def test_actuation_head(self):
        self.assertEqual(assets.atck_actuation_head(1, 0, 5), ([], 0, 0))       # busy gate: untouched
        self.assertEqual(assets.atck_actuation_head(1, 7, 0), ([], 7, 0))
        self.assertEqual(assets.atck_actuation_head(0, 0, 0), ([], 10, 0))      # wait armed to 10
        self.assertEqual(assets.atck_actuation_head(0, 3, 0), ([], 3, 0))       # wait kept
        self.assertEqual(assets.atck_actuation_head(0, 0, 9), ([0x12], 10, 1))  # pre-order + armed
        self.assertEqual(assets.atck_actuation_head(0, 4, 9), ([0x12], 4, 1))

    def test_corpus_atck_slots(self):
        root = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"
        save_files = sorted(set(root.glob("save*.res")) | set(root.glob("SAVE*.RES")))
        if not save_files:
            self.skipTest("original game files not present")
        timers = collections.Counter()
        for fn in save_files:
            b2, d2 = blk0.parse_file(fn)
            for e in b2.entries:
                if e.type != "sgmd":
                    continue
                g = assets.parse_sgmd(d2[e.payload_offset:e.data_offset + e.size])
                for s in g.slots:
                    if s.name == "atck":
                        timers[s.timer] += 1
        self.assertEqual(sum(timers.values()), 370)
        self.assertEqual(timers[0], 332)
        self.assertEqual(timers[210], 8)
        self.assertEqual(timers[20], 1)
        self.assertTrue(all(210 <= t <= 220 or t == 0 or t == 20 for t in timers))


class TestAtckTail(unittest.TestCase):
    """Slice 31: fn_a attack/seek branch decisions (0x435ade-0x435b8d)."""

    def test_attack_gate(self):
        self.assertEqual(assets.atck_attack_gate(210, 210, 0), "attack")
        self.assertEqual(assets.atck_attack_gate(210, 210, 1), "seek")
        self.assertEqual(assets.atck_attack_gate(200, 210, 0), "seek")
        self.assertEqual(assets.atck_attack_gate(-1, -1, 0), "attack")  # sentinel both sides

    def test_attack_orders(self):
        self.assertEqual(assets.atck_attack_orders(0), (True, 6))
        self.assertEqual(assets.atck_attack_orders(8), (True, 6))
        self.assertEqual(assets.atck_attack_orders(9), (False, 6))   # jge boundary
        self.assertEqual(assets.atck_attack_orders(500), (False, 6))
        self.assertEqual(assets.atck_attack_orders(-3), (True, 6))   # signed < 9

    def test_seek_step(self):
        self.assertEqual(assets.atck_seek_step(0, True), ([1], 1))
        self.assertEqual(assets.atck_seek_step(1, True), ([1], 1))
        self.assertEqual(assets.atck_seek_step(0, False), ([], 0))
        self.assertEqual(assets.atck_seek_step(1, False), ([], 0))
        # arm failure (iterator never invokes callback / lookup misses): counter stays 0
        self.assertEqual(assets.atck_seek_step(0, True, armed=False), ([1], 0))
        # counter already 1: arming skipped entirely, value retained
        self.assertEqual(assets.atck_seek_step(1, True, armed=False), ([1], 1))
        self.assertEqual(assets.atck_seek_step(0, False, armed=False), ([], 0))


class TestWandBehaviour(unittest.TestCase):
    """Slice 32: wand fn_b timer/countdown (0x435c84), fn_a branches (0x435d00)."""

    def test_fn_b_step(self):
        # Cocoon: timer pinned 0, countdown untouched
        self.assertEqual(assets.wand_fn_b_step(5, 77, 3), (0, 3))
        # climb by 8 below cap 120
        self.assertEqual(assets.wand_fn_b_step(7, 40, 0), (48, 0))
        self.assertEqual(assets.wand_fn_b_step(7, 112, 0), (120, 0))
        self.assertEqual(assets.wand_fn_b_step(7, 119, 0), (127, 0))  # overshoot preserved
        # at/above cap: no increment
        self.assertEqual(assets.wand_fn_b_step(7, 120, 0), (120, 0))
        self.assertEqual(assets.wand_fn_b_step(7, 200, 0), (200, 0))
        # countdown decrements; reaching 0 resets timer to 40 (after +8 step)
        self.assertEqual(assets.wand_fn_b_step(7, 40, 3), (48, 2))
        self.assertEqual(assets.wand_fn_b_step(7, 40, 1), (40, 0))
        self.assertEqual(assets.wand_fn_b_step(9, 119, 1), (40, 0))

    def test_direction_branch(self):
        self.assertEqual([assets.wand_direction_branch(r) for r in range(10)],
                         [0, 0, 0, 0, 0, 0, 1, 1, 2, 2])

    def test_init_timer(self):
        self.assertEqual(assets.wand_init_timer(0), 0)
        self.assertEqual(assets.wand_init_timer(39), 39)

    def test_corpus_wand_slots(self):
        root = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"
        save_files = sorted(set(root.glob("save*.res")) | set(root.glob("SAVE*.RES")))
        if not save_files:
            self.skipTest("original game files not present")
        timers = collections.Counter()
        for fn in save_files:
            b2, d2 = blk0.parse_file(fn)
            for e in b2.entries:
                if e.type != "sgmd":
                    continue
                g = assets.parse_sgmd(d2[e.payload_offset:e.data_offset + e.size])
                for s in g.slots:
                    if s.name == "wand":
                        timers[s.timer] += 1
        self.assertEqual(sum(timers.values()), 343)
        self.assertEqual(timers[120], 170)
        self.assertEqual(max(timers), 127)
        self.assertEqual(min(timers), 0)


class TestWandActuationTail(unittest.TestCase):
    """Slice 43: wand fn_a complete (0x435cd8-0x435e85) incl. direction tail."""

    def test_busy_and_countdown(self):
        # busy -> untouched ret, branch never taken (-1)
        self.assertEqual(assets.wand_actuation(1, 0, 3, True, 100, 0, 7, 1, 1, 2), ([], None, None, 0, -1))
        # countdown 0 -> set 15 before branch; branch miss still keeps 15
        self.assertEqual(assets.wand_actuation(0, 0, 3, False, 100, 0, 7, 1, 1, 2), ([], None, None, 15, 0))
        # countdown nonzero stays
        self.assertEqual(assets.wand_actuation(0, 9, 7, False, 100, 0, 7, 0, 0, 0), ([], None, None, 9, 1))

    def test_found_orders(self):
        # dx=100 -> dxh=50; dy=8 -> dyh=4; m=50; ecx6 = 123 % 50 + 1 = 24
        self.assertEqual(assets.wand_actuation(0, 9, 3, True, 100, 8, 123, 0, 0, 0), ([6], 24, None, 9, 0))
        # tiny diffs clamp to 1 -> m=1 -> ecx6 = rand%1+1 = 1
        self.assertEqual(assets.wand_actuation(0, 9, 8, True, 2, -3, 999, 0, 0, 0), ([6], 1, None, 9, 2))
        # negative dx abs; dy dominates: dyh=30 > dxh=4; ecx6 = 61 % 30 + 1 = 2
        self.assertEqual(assets.wand_actuation(0, 9, 6, True, -8, 60, 61, 0, 0, 0), ([6], 2, None, 9, 1))
        # order15 gate: both checks nonzero -> 10*val
        self.assertEqual(assets.wand_actuation(0, 9, 3, True, 100, 8, 123, 1, 1, 7), ([6, 0xF], 24, 70, 9, 0))
        # either check zero -> no order 15
        self.assertEqual(assets.wand_actuation(0, 9, 3, True, 100, 8, 123, 1, 0, 7), ([6], 24, None, 9, 0))
        self.assertEqual(assets.wand_actuation(0, 9, 3, True, 100, 8, 123, 0, 1, 7), ([6], 24, None, 9, 0))


class TestHealBehaviour(unittest.TestCase):
    """Slice 33: heal fn_b timer (0x436b80), fn_a order (0x436c18)."""

    def test_fn_b_timer(self):
        self.assertIsNone(assets.heal_fn_b_timer(False, True, 10))   # dead-owner gate
        self.assertIsNone(assets.heal_fn_b_timer(False, False, 0))
        self.assertEqual(assets.heal_fn_b_timer(True, False, 0), 0)  # nothing to heal
        self.assertEqual(assets.heal_fn_b_timer(True, True, 35), 260)  # <36: 200+60
        self.assertEqual(assets.heal_fn_b_timer(True, True, 36), 200)  # boundary jge
        self.assertEqual(assets.heal_fn_b_timer(True, True, 500), 200)
        self.assertEqual(assets.heal_fn_b_timer(True, True, -1), 260)  # signed < 36

    def test_actuation(self):
        self.assertEqual(assets.heal_actuation(1), [])
        self.assertEqual(assets.heal_actuation(0), [0x13])
        self.assertEqual(assets.heal_actuation(-1), [])

    def test_corpus_heal_timers_zero(self):
        root = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"
        save_files = sorted(set(root.glob("save*.res")) | set(root.glob("SAVE*.RES")))
        if not save_files:
            self.skipTest("original game files not present")
        n = 0
        for fn in save_files:
            b2, d2 = blk0.parse_file(fn)
            for e in b2.entries:
                if e.type != "sgmd":
                    continue
                g = assets.parse_sgmd(d2[e.payload_offset:e.data_offset + e.size])
                for s in g.slots:
                    if s.name == "heal":
                        n += 1
                        self.assertEqual(s.timer, 0)  # fn_a resets timer to 0 after order 19
        self.assertEqual(n, 350)


class TestGrabBehaviour(unittest.TestCase):
    """Slice 34: grab fn_b routing/clearing/stage (0x4364b0), fn_a head (0x436778)."""

    def test_fn_b_head(self):
        self.assertEqual(assets.grab_fn_b_head(5, 1, 1), "timer0")    # Cocoon
        self.assertEqual(assets.grab_fn_b_head(7, 0, 1), "timer0")    # out of 512-range
        self.assertEqual(assets.grab_fn_b_head(7, 1, 9), "occupied")
        self.assertEqual(assets.grab_fn_b_head(7, 1, 0), "scan")
        self.assertEqual(assets.grab_fn_b_head(6, 1, -1), "occupied")

    def test_clearing_path(self):
        self.assertTrue(assets.grab_clearing_path(1, 1, True, 1))
        self.assertFalse(assets.grab_clearing_path(0, 1, True, 1))
        self.assertFalse(assets.grab_clearing_path(1, 0, True, 1))
        self.assertFalse(assets.grab_clearing_path(1, 1, False, 1))
        self.assertFalse(assets.grab_clearing_path(1, 1, True, 0))

    def test_stage_pick(self):
        self.assertEqual(assets.grab_stage_pick(True, 1), 3)
        self.assertEqual(assets.grab_stage_pick(True, 3), 3)
        self.assertEqual(assets.grab_stage_pick(True, 0), 2)
        self.assertEqual(assets.grab_stage_pick(False, 2), 2)

    def test_actuation_head(self):
        self.assertEqual(assets.grab_actuation_head(1, False, 0), ("ret", []))
        self.assertEqual(assets.grab_actuation_head(0, True, 0), ("ret", []))
        self.assertEqual(assets.grab_actuation_head(0, False, 0), ("order17", [0x11]))
        self.assertEqual(assets.grab_actuation_head(0, False, 7), ("proceed", []))

    def test_corpus_grab_slots(self):
        root = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"
        save_files = sorted(set(root.glob("save*.res")) | set(root.glob("SAVE*.RES")))
        if not save_files:
            self.skipTest("original game files not present")
        timers = collections.Counter()
        for fn in save_files:
            b2, d2 = blk0.parse_file(fn)
            for e in b2.entries:
                if e.type != "sgmd":
                    continue
                g = assets.parse_sgmd(d2[e.payload_offset:e.data_offset + e.size])
                for s in g.slots:
                    if s.name == "grab":
                        timers[s.timer] += 1
        self.assertEqual(dict(timers), {0: 206, 180: 2})


class TestGrabFnABody(unittest.TestCase):
    """Slice 45: grab fn_a stage machine + tail (0x436778-0x4369ea)."""

    def test_ret_paths(self):
        self.assertEqual(assets.grab_fn_a_body(1, False, 9, 1, 3, 5, True, 5, 0), ([], frozenset(), 0, False))
        self.assertEqual(assets.grab_fn_a_body(0, True, 9, 1, 3, 5, True, 5, 0), ([], frozenset(), 0, False))

    def test_state_zero(self):
        self.assertEqual(assets.grab_fn_a_body(0, False, 0, 0, 2, 0, False, 0, 0),
                         ([0x11], frozenset({8, 12, 16}), 1, True))

    def test_stage_paths_busy_tail(self):
        # 415424!=0: stage3 found -> [8]; stage2 found -> [6,0x12]; misses -> []
        self.assertEqual(assets.grab_fn_a_body(0, False, 9, 1, 3, 5, False, 0, 1), ([8], frozenset(), 1, True))
        self.assertEqual(assets.grab_fn_a_body(0, False, 9, 1, 3, 0, False, 0, 1), ([], frozenset(), 0, True))
        self.assertEqual(assets.grab_fn_a_body(0, False, 9, 1, 2, 0, True, 0, 1), ([6, 0x12], frozenset(), 1, True))
        self.assertEqual(assets.grab_fn_a_body(0, False, 9, 1, 2, 0, False, 0, 1), ([], frozenset(), 0, True))
        # 415424==0: stage5 needs payload_c; stage4 always
        self.assertEqual(assets.grab_fn_a_body(0, False, 9, 0, 5, 0, False, 7, 1), ([6, 0x12], frozenset(), 1, True))
        self.assertEqual(assets.grab_fn_a_body(0, False, 9, 0, 5, 0, False, 0, 1), ([], frozenset(), 0, True))
        self.assertEqual(assets.grab_fn_a_body(0, False, 9, 0, 4, 0, False, 0, 1), ([6, 0x12], frozenset(), 1, True))

    def test_tail_clearing(self):
        allc = frozenset({4, 8, 12, 16, 20})
        # stage1 -> tail clear regardless of busy_tail
        self.assertEqual(assets.grab_fn_a_body(0, False, 9, 1, 1, 0, False, 0, 1), ([0x12], allc, 1, True))
        # busy_tail==0 with stage2 miss -> append 0x12 + clear all
        self.assertEqual(assets.grab_fn_a_body(0, False, 9, 1, 2, 0, False, 0, 0), ([0x12], allc, 1, True))
        # stage2 found + busy_tail==0 -> [6,0x12] then tail [0x12]+clears, 2 resets
        self.assertEqual(assets.grab_fn_a_body(0, False, 9, 1, 2, 0, True, 0, 0), ([6, 0x12, 0x12], allc, 2, True))


class TestBuldBehaviour(unittest.TestCase):
    """Slice 35: buld eligibility/fn_b climb (0x436ef4), fn_a outcomes (0x436f40)."""

    def test_eligible(self):
        self.assertTrue(assets.buld_eligible(7, 10, 20, 15))
        self.assertFalse(assets.buld_eligible(6, 10, 20, 15))    # Warrior only
        self.assertFalse(assets.buld_eligible(7, 20, 20, 15))    # strict <
        self.assertFalse(assets.buld_eligible(7, 15, 20, 15))
        self.assertTrue(assets.buld_eligible(7, -1, 0, 0))

    def test_fn_b_step(self):
        self.assertEqual(assets.buld_fn_b_step(7, 10, 20, 15, 0), 2)
        self.assertEqual(assets.buld_fn_b_step(7, 10, 20, 15, 149), 151)
        self.assertEqual(assets.buld_fn_b_step(7, 10, 20, 15, 150), 150)
        self.assertEqual(assets.buld_fn_b_step(6, 10, 20, 15, 0), 0)
        self.assertEqual(assets.buld_fn_b_step(7, 25, 20, 15, 0), 0)

    def test_actuation(self):
        self.assertEqual(assets.buld_actuation(1, True, True, True), ([], None))
        self.assertEqual(assets.buld_actuation(0, False, True, True), ([], 0))
        self.assertEqual(assets.buld_actuation(0, True, False, True), ([], 0))
        self.assertEqual(assets.buld_actuation(0, True, True, True), ([0xE], 0))
        self.assertEqual(assets.buld_actuation(0, True, True, False), ([], 80))

    def test_init_timer(self):
        self.assertEqual(assets.buld_init_timer(0), 0)
        self.assertEqual(assets.buld_init_timer(59), 59)

    def test_corpus_buld_slots(self):
        root = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"
        save_files = sorted(set(root.glob("save*.res")) | set(root.glob("SAVE*.RES")))
        if not save_files:
            self.skipTest("original game files not present")
        timers = []
        for fn in save_files:
            b2, d2 = blk0.parse_file(fn)
            for e in b2.entries:
                if e.type != "sgmd":
                    continue
                g = assets.parse_sgmd(d2[e.payload_offset:e.data_offset + e.size])
                timers += [s.timer for s in g.slots if s.name == "buld"]
        self.assertEqual(len(timers), 343)
        self.assertEqual((min(timers), max(timers)), (0, 118))


class TestExplBehaviour(unittest.TestCase):
    """Slice 36: expl fn_b kind switch (JT 0x435eec), fn_a head (0x435fa4)."""

    def test_fn_b_step(self):
        self.assertEqual(assets.expl_fn_b_step(5, 77), 0)             # Cocoon pinned 0
        self.assertEqual(assets.expl_fn_b_step(5, 0), 0)
        self.assertEqual(assets.expl_fn_b_step(6, 10), 11)            # Grub +1
        self.assertEqual(assets.expl_fn_b_step(6, 139), 140)
        self.assertEqual(assets.expl_fn_b_step(6, 140), 140)          # cap jge
        self.assertEqual(assets.expl_fn_b_step(7, 10, check4117a8_ax=0), 15)  # +5 branch
        self.assertEqual(assets.expl_fn_b_step(7, 10, check4117a8_ax=3), 11)  # +1 branch
        self.assertEqual(assets.expl_fn_b_step(8, 139, check4117a8_ax=0), 144)  # overshoot
        self.assertEqual(assets.expl_fn_b_step(9, 140, check4117a8_ax=0), 140)
        self.assertEqual(assets.expl_fn_b_step(10, 10), 15)           # default +5
        self.assertEqual(assets.expl_fn_b_step(11, 10), 12)           # Queen +2
        self.assertEqual(assets.expl_fn_b_step(20, 10), 15)           # out-of-range kind -> default +5
        self.assertEqual(assets.expl_fn_b_step(4, 10), 15)            # kind<5 -> default path

    def test_actuation_head(self):
        self.assertEqual(assets.expl_actuation_head(5, 1, 1), ("timer0", 0))
        self.assertEqual(assets.expl_actuation_head(6, 0, 1), ("proceed", None))
        self.assertEqual(assets.expl_actuation_head(6, 1, 0), ("timer0", 0))
        self.assertEqual(assets.expl_actuation_head(7, 0, 1), ("ret", None))
        self.assertEqual(assets.expl_actuation_head(7, 0, 0), ("proceed", None))

    def test_init_timer(self):
        self.assertEqual(assets.expl_init_timer(0), 0)
        self.assertEqual(assets.expl_init_timer(19), 19)

    def test_corpus_expl_slots(self):
        root = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"
        save_files = sorted(set(root.glob("save*.res")) | set(root.glob("SAVE*.RES")))
        if not save_files:
            self.skipTest("original game files not present")
        timers = []
        for fn in save_files:
            b2, d2 = blk0.parse_file(fn)
            for e in b2.entries:
                if e.type != "sgmd":
                    continue
                g = assets.parse_sgmd(d2[e.payload_offset:e.data_offset + e.size])
                timers += [s.timer for s in g.slots if s.name == "expl"]
        self.assertEqual(len(timers), 222)
        self.assertEqual((min(timers), max(timers)), (0, 144))


class TestExplFnABody(unittest.TestCase):
    """Slice 46: expl fn_a proceed body (0x435ffa-0x4360e0)."""

    def test_ret_paths(self):
        self.assertEqual(assets.expl_fn_a_body(1, 5, True, 1, 1, 3, 7), ([], None, None))
        self.assertEqual(assets.expl_fn_a_body(0, 0, True, 1, 1, 3, 7), ([], None, None))
        self.assertEqual(assets.expl_fn_a_body(0, 5, False, 1, 1, 3, 7), ([], None, None))

    def test_orders(self):
        self.assertEqual(assets.expl_fn_a_body(0, 5, True, 0, 0, 3, 7), ([6], None, 7))
        self.assertEqual(assets.expl_fn_a_body(0, 5, True, 1, 1, 3, 7), ([6, 0xF], 48, 7))
        self.assertEqual(assets.expl_fn_a_body(0, 5, True, 1, 0, 3, 7), ([6], None, 7))
        self.assertEqual(assets.expl_fn_a_body(0, 1, True, 0, 1, 0, 19), ([6], None, 19))


class TestAmbuBehaviour(unittest.TestCase):
    """Slice 37: ambu fn_b kind switch + phase sync (0x4361a4/0x436200), fn_a head."""

    def test_fn_b_kinds(self):
        # Cocoon/Queen pinned to 0 via shared tail (phase untouched)
        self.assertEqual(assets.ambu_fn_b_step(5, 77, 3, 1, 1, 7), (0, 1, 1))
        self.assertEqual(assets.ambu_fn_b_step(11, 77, 3, 1, 1, 7), (0, 1, 1))
        # Grub +1, Warrior/Thinker/Hunter +2 (phase synced, no flag effect)
        self.assertEqual(assets.ambu_fn_b_step(6, 10, 0, 0, 0, 7), (11, 0, 0))
        self.assertEqual(assets.ambu_fn_b_step(7, 10, 0, 0, 0, 7), (12, 0, 0))
        self.assertEqual(assets.ambu_fn_b_step(9, 164, 0, 0, 0, 7), (166, 0, 0))
        # cap 165: no increment
        self.assertEqual(assets.ambu_fn_b_step(7, 165, 0, 0, 0, 7), (165, 0, 0))
        # Robot/default: no increment, phase sync only
        self.assertEqual(assets.ambu_fn_b_step(10, 10, 5, 5, 0, 7), (10, 5, 0))
        self.assertEqual(assets.ambu_fn_b_step(20, 10, 0, 0, 0, 7), (10, 0, 0))

    def test_phase_sync(self):
        # global phase appears -> payload phase adopts it
        self.assertEqual(assets.ambu_fn_b_step(10, 10, 3, 0, 0, 7), (10, 3, 0))
        # global phase clears to 0: timer>=165 re-rolls rand%20, flag cleared
        self.assertEqual(assets.ambu_fn_b_step(10, 200, 0, 3, 1, 7), (7, 0, 0))
        self.assertEqual(assets.ambu_fn_b_step(10, 165, 0, 3, 1, 7), (7, 0, 0))   # boundary: >=165 re-rolls (jl skip)
        self.assertEqual(assets.ambu_fn_b_step(10, 164, 0, 3, 1, 7), (164, 0, 0))
        self.assertEqual(assets.ambu_fn_b_step(10, 100, 0, 3, 1, 7), (100, 0, 0))
        # flag set + helper ok -> timer pinned 165
        self.assertEqual(assets.ambu_fn_b_step(10, 10, 5, 5, 1, 7, helper436334_ax=1), (165, 5, 1))
        self.assertEqual(assets.ambu_fn_b_step(10, 10, 5, 5, 1, 7, helper436334_ax=0), (10, 5, 1))
        # flag set but phase mismatch to nonzero: adopt phase, then flag rule applies
        self.assertEqual(assets.ambu_fn_b_step(10, 10, 9, 5, 1, 7, helper436334_ax=2), (165, 9, 1))

    def test_actuation_head(self):
        self.assertEqual(assets.ambu_actuation_head(5, 0, 1, 3), "ret")
        self.assertEqual(assets.ambu_actuation_head(7, 1, 1, 3), "ret")
        self.assertEqual(assets.ambu_actuation_head(7, 0, 0, 3), "ret")
        self.assertEqual(assets.ambu_actuation_head(7, 0, 1, 0), "ret")
        self.assertEqual(assets.ambu_actuation_head(7, 0, 1, 3), "pick")

    def test_corpus_ambu_slots(self):
        root = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"
        save_files = sorted(set(root.glob("save*.res")) | set(root.glob("SAVE*.RES")))
        if not save_files:
            self.skipTest("original game files not present")
        timers = []
        for fn in save_files:
            b2, d2 = blk0.parse_file(fn)
            for e in b2.entries:
                if e.type != "sgmd":
                    continue
                g = assets.parse_sgmd(d2[e.payload_offset:e.data_offset + e.size])
                timers += [s.timer for s in g.slots if s.name == "ambu"]
        self.assertEqual(len(timers), 249)
        self.assertEqual((min(timers), max(timers)), (0, 166))


class TestAmbuFnABody(unittest.TestCase):
    """Slice 47: ambu helper 0x436334 + fn_a body (0x43626c-0x436330)."""

    def test_helper436334(self):
        self.assertEqual(assets.ambu_helper436334(1, 1, 5), 0)   # busy
        self.assertEqual(assets.ambu_helper436334(0, 0, 5), 0)   # phase off
        self.assertEqual(assets.ambu_helper436334(0, 1, 0), 0)   # empty built list
        self.assertEqual(assets.ambu_helper436334(0, 1, 5), 1)

    def test_fn_a_body(self):
        self.assertEqual(assets.ambu_fn_a_body("ret", True, 7), ([], 7))
        self.assertEqual(assets.ambu_fn_a_body("pick", False, 7), ([], 7))
        self.assertEqual(assets.ambu_fn_a_body("pick", True, 7), ([6], 7))
        # entry rand%20 timer applies even on the kind-5 ret path
        self.assertEqual(assets.ambu_fn_a_body("ret", False, 19), ([], 19))


class TestLockBehaviour(unittest.TestCase):
    """Slice 38: lock fn_b ladder (0x436a14), fn_a order 8 (0x436a9c)."""

    def test_fn_b_step(self):
        self.assertEqual(assets.lock_fn_b_step(0, 5, 10, 7), (0, False))    # out of range 8
        self.assertEqual(assets.lock_fn_b_step(1, 0, 10, 7), (0, False))    # no target
        self.assertEqual(assets.lock_fn_b_step(1, 5, 0, 7), (7, True))      # timer 0 -> rand%20
        self.assertEqual(assets.lock_fn_b_step(1, 5, 10, 7), (12, True))    # +2 climb
        self.assertEqual(assets.lock_fn_b_step(1, 5, 159, 7), (161, True))  # overshoot
        self.assertEqual(assets.lock_fn_b_step(1, 5, 160, 7), (160, True))  # cap jge

    def test_actuation(self):
        self.assertEqual(assets.lock_actuation(0, 0, 5, 7), ([], None))
        self.assertEqual(assets.lock_actuation(1, 1, 5, 7), ([], None))
        self.assertEqual(assets.lock_actuation(1, 0, 0, 7), ([], 7))
        self.assertEqual(assets.lock_actuation(1, 0, 9, 7), ([8], 7))

    def test_corpus_lock_slots(self):
        root = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"
        save_files = sorted(set(root.glob("save*.res")) | set(root.glob("SAVE*.RES")))
        if not save_files:
            self.skipTest("original game files not present")
        timers = []
        for fn in save_files:
            b2, d2 = blk0.parse_file(fn)
            for e in b2.entries:
                if e.type != "sgmd":
                    continue
                g = assets.parse_sgmd(d2[e.payload_offset:e.data_offset + e.size])
                timers += [s.timer for s in g.slots if s.name == "lock"]
        self.assertEqual(len(timers), 249)
        self.assertEqual((min(timers), max(timers)), (0, 66))


class TestSuckBehaviour(unittest.TestCase):
    """Slice 39: suck fn_b branches (0x43722c), fn_a order 16 (0x437338)."""

    def test_fn_b_step(self):
        # Cocoon pinned 0
        self.assertEqual(assets.suck_fn_b_step(5, 77, True, 9, 3, 4, 7, 8, 1), (0, 9, 4))
        # occupied state -> rand%20
        self.assertEqual(assets.suck_fn_b_step(7, 77, True, 9, 3, 4, 7, 8, 1), (7, 9, 4))
        # cur44 <= 0 signed -> unchanged
        self.assertEqual(assets.suck_fn_b_step(7, 77, False, 0, 3, 4, 7, 8, 1), (77, 0, 4))
        self.assertEqual(assets.suck_fn_b_step(7, 77, False, -2, 3, 4, 7, 8, 1), (77, -2, 4))
        # energy present -> rand%60
        self.assertEqual(assets.suck_fn_b_step(7, 77, False, 9, 1, 4, 7, 8, 1), (8, 9, 4))
        # energy 0, no payload4, check 0 -> rand%20
        self.assertEqual(assets.suck_fn_b_step(7, 77, False, 9, 0, 0, 7, 8, 0), (7, 9, 0))
        # drain path: cur44-1, timer+1 under 145, payload4 adopts found
        self.assertEqual(assets.suck_fn_b_step(7, 10, False, 9, 0, 0, 7, 8, 1, found466f20=55), (11, 8, 55))
        self.assertEqual(assets.suck_fn_b_step(7, 144, False, 9, 0, 4, 7, 8, 0, found466f20=55), (145, 8, 4))
        self.assertEqual(assets.suck_fn_b_step(7, 145, False, 9, 0, 4, 7, 8, 0), (145, 8, 4))

    def test_actuation(self):
        self.assertEqual(assets.suck_actuation(1, 42), ([], None))
        self.assertEqual(assets.suck_actuation(0, 42), ([0x10], -60))
        self.assertEqual(assets.suck_actuation(0, 0), ([], -60))

    def test_corpus_suck_slots(self):
        root = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"
        save_files = sorted(set(root.glob("save*.res")) | set(root.glob("SAVE*.RES")))
        if not save_files:
            self.skipTest("original game files not present")
        timers = []
        for fn in save_files:
            b2, d2 = blk0.parse_file(fn)
            for e in b2.entries:
                if e.type != "sgmd":
                    continue
                g = assets.parse_sgmd(d2[e.payload_offset:e.data_offset + e.size])
                timers += [s.timer for s in g.slots if s.name == "suck"]
        self.assertEqual(len(timers), 207)
        self.assertEqual((min(timers), max(timers)), (-56, 126))


class TestLureBehaviour(unittest.TestCase):
    """Slice 40: lure fn_b outcomes (0x435814), fn_a order 20 (0x43593c)."""

    def test_fn_b_outcomes(self):
        self.assertEqual(assets.lure_fn_b_outcome(5, 1, 1, 0, 1, 1, 7), (0, 7, 1))       # Cocoon
        self.assertEqual(assets.lure_fn_b_outcome(7, 1, 1, 0, 1, 1, 7), (None, 7, 1))     # busy
        self.assertEqual(assets.lure_fn_b_outcome(7, 0, 0, 500, 0, 0, 7), (0, 7, 0))      # 416510==0
        self.assertEqual(assets.lure_fn_b_outcome(7, 0, 1, 99, 0, 0, 7), (0, 7, 0))       # sqdist<100
        self.assertEqual(assets.lure_fn_b_outcome(7, 0, 1, 100, 3, 0, 7), (0, 0, 2))      # far+energy: flag cleared, energy-1
        self.assertEqual(assets.lure_fn_b_outcome(7, 0, 1, 100, 0, 0, 1), (170, 1, 0))    # far, flag set
        self.assertEqual(assets.lure_fn_b_outcome(7, 0, 1, 100, 0, 9, 0), (170, 1, 0))    # far, 417dd0 ok
        self.assertEqual(assets.lure_fn_b_outcome(7, 0, 1, 100, 0, 0, 0, rand8=5), (0, 0, 7))  # tail: energy=rand%8+2, timer=0
        self.assertEqual(assets.lure_fn_b_outcome(7, 0, 1, 100, 0, 0, 0, rand8=0), (0, 0, 2))  # tail low end

    def test_actuation(self):
        self.assertEqual(assets.lure_actuation(1, 0), ([], None))
        self.assertEqual(assets.lure_actuation(1, 3), ([], None))
        self.assertEqual(assets.lure_actuation(0, 0), ([0x14], 1))
        self.assertEqual(assets.lure_actuation(0, 3), ([0x14], 4))
        self.assertEqual(assets.lure_actuation(0, 2), ([0x14], 3))

    def test_corpus_lure_slots(self):
        root = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"
        save_files = sorted(set(root.glob("save*.res")) | set(root.glob("SAVE*.RES")))
        if not save_files:
            self.skipTest("original game files not present")
        found = []
        for fn in save_files:
            b2, d2 = blk0.parse_file(fn)
            for e in b2.entries:
                if e.type != "sgmd":
                    continue
                g = assets.parse_sgmd(d2[e.payload_offset:e.data_offset + e.size])
                for s in g.slots:
                    if s.name == "lure":
                        found.append((fn.name, g.alien_id, s.timer, s.target))
        self.assertEqual(found, [("save0015.res", "A01;", 0, "A01;"),
                                 ("save0015.res", "A01=", 0, "A01=")])


class TestWeapBehaviour(unittest.TestCase):
    """Slice 41: weap search callback (0x436c74), fn_b arming (0x436cdc), fn_a (0x436df4)."""

    def test_search_consider(self):
        self.assertEqual(assets.weap_search_consider(0, 1, 0x11, 0, 100, 50, 10), (True, 50))
        self.assertEqual(assets.weap_search_consider(9, 1, 0x11, 0, 100, 50, 10), (False, 10))
        self.assertEqual(assets.weap_search_consider(0, 0, 0x11, 0, 100, 50, 10), (False, 10))
        self.assertEqual(assets.weap_search_consider(0, 0, 0x12, 0, 100, 50, 10), (True, 50))
        self.assertEqual(assets.weap_search_consider(0, 1, 0x11, 3, 100, 50, 10), (False, 10))
        self.assertEqual(assets.weap_search_consider(0, 1, 0x11, 0, 901, 50, 10), (False, 10))
        self.assertEqual(assets.weap_search_consider(0, 1, 0x11, 0, 900, 50, 10), (True, 50))
        self.assertEqual(assets.weap_search_consider(0, 1, 0x11, 0, 100, 10, 10), (False, 10))

    def test_fn_b_step(self):
        self.assertEqual(assets.weap_fn_b_step(0, 3, 0, False, 0, 0, 0, 0), (None, 3, None))
        self.assertEqual(assets.weap_fn_b_step(1, 0, 0, False, 0, 0, 0, 0), (None, 1, None))
        self.assertEqual(assets.weap_fn_b_step(1, 7, 0, False, 0, 0, 0, 0), (None, 8, None))
        self.assertEqual(assets.weap_fn_b_step(1, 8, 55, False, 77, 0, 0, 0), (250, 8, None))
        self.assertEqual(assets.weap_fn_b_step(1, 8, 0, False, 0, 0, 0, 0), (0, 8, None))
        self.assertEqual(assets.weap_fn_b_step(1, 8, 55, True, 77, 50, 50, 0), (0, 8, None))
        self.assertEqual(assets.weap_fn_b_step(1, 8, 0, False, 77, 0, 0, 36), (190, 8, 77))
        self.assertEqual(assets.weap_fn_b_step(1, 8, 55, True, 77, 49, 50, 35), (260, 8, 77))

    def test_actuation(self):
        self.assertEqual(assets.weap_actuation(True, False, 9, 1), ([7, 7], None, 0, False))
        self.assertEqual(assets.weap_actuation(True, False, 0, 0), ([7], None, 0, False))
        self.assertEqual(assets.weap_actuation(False, False, 0, 1), ([], None, None, False))
        self.assertEqual(assets.weap_actuation(True, True, 0, 1), ([], None, None, False))
        self.assertEqual(assets.weap_actuation(False, False, 0, 0), ([5], 0, 0, True))
        self.assertEqual(assets.weap_actuation(True, True, 0, 0), ([7, 5], 1, 0, True))

    def test_corpus_weap_slots(self):
        root = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"
        save_files = sorted(set(root.glob("save*.res")) | set(root.glob("SAVE*.RES")))
        if not save_files:
            self.skipTest("original game files not present")
        timers = []
        for fn in save_files:
            b2, d2 = blk0.parse_file(fn)
            for e in b2.entries:
                if e.type != "sgmd":
                    continue
                g = assets.parse_sgmd(d2[e.payload_offset:e.data_offset + e.size])
                timers += [s.timer for s in g.slots if s.name == "weap"]
        self.assertEqual(len(timers), 350)
        self.assertEqual((min(timers), max(timers)), (0, 190))
        self.assertEqual(timers.count(190), 1)


class TestMindDispatchCadence(unittest.TestCase):
    """Slice 42: mind tick gate (0x41558c), fn_b walkers, fn_a best (0x4380a4)."""

    def test_tick_gate(self):
        self.assertTrue(assets.mind_tick_gate(1, 0, 0))
        self.assertTrue(assets.mind_tick_gate(500, 0, 0))
        self.assertFalse(assets.mind_tick_gate(0, 0, 0))       # e6<=0 -> return 0
        self.assertFalse(assets.mind_tick_gate(-5, 0, 0))      # signed setle
        self.assertFalse(assets.mind_tick_gate(1, 3, 0))       # 415248!=0 -> return 0
        self.assertFalse(assets.mind_tick_gate(1, 0, 2))       # word116!=0 -> return 0

    def test_best_actuation(self):
        self.assertIsNone(assets.mind_best_actuation([]))
        self.assertEqual(assets.mind_best_actuation([("null", 80)]), "null")
        self.assertEqual(assets.mind_best_actuation([("hunt", 10), ("grow", 20), ("atck", 5)]), "grow")
        # ties keep the earlier node (strict > replaces)
        self.assertEqual(assets.mind_best_actuation([("hunt", 20), ("grow", 20), ("atck", 20)]), "hunt")
        # first node is initial best even when negative (suck -60)
        self.assertEqual(assets.mind_best_actuation([("suck", -60)]), "suck")
        self.assertEqual(assets.mind_best_actuation([("suck", -60), ("null", 80)]), "null")
        self.assertEqual(assets.mind_best_actuation([("null", 80), ("suck", -60)]), "null")
        self.assertEqual(assets.mind_best_actuation([("suck", -60), ("heal", -1)]), "heal")


class TestOrderIssue(unittest.TestCase):
    """Slice 48: order insert/dedup FUN_40bcb4 @0x40bcb4."""

    def test_dedup(self):
        # exact match, no arg1 -> dedup return 0
        self.assertEqual(assets.order_issue(1, (6, 55, 0), 6, 55, 0, False, 0, False, True, 2),
                         (0, False, False, False))
        # arg1 nonzero + point equal -> dedup
        self.assertEqual(assets.order_issue(1, (6, 55, 0), 6, 55, 0, True, 0, True, True, 2),
                         (0, False, False, False))
        # arg1 nonzero + point differs -> insert (cleared: flags&1==0)
        self.assertEqual(assets.order_issue(1, (6, 55, 0), 6, 55, 0, True, 0, False, True, 1),
                         (1, True, True, True))
        # flags&2 disables dedup even on exact match
        self.assertEqual(assets.order_issue(1, (6, 55, 0), 6, 55, 0, False, 2, False, True, 2),
                         (1, True, False, False))
        # param mismatch -> insert
        self.assertEqual(assets.order_issue(1, (6, 55, 0), 6, 56, 0, False, 0, False, True, 2),
                         (1, True, False, False))

    def test_insert_paths(self):
        # empty queue: insert, wake (count_after==1)
        self.assertEqual(assets.order_issue(0, None, 5, 0, 0, False, 0, False, True, 1),
                         (1, True, True, False))
        # flags&1 set: no clear; flags&4: wake even when count_after>1
        self.assertEqual(assets.order_issue(2, (9, 0, 0), 5, 0, 0, False, 1 | 4, False, True, 3),
                         (1, False, True, False))
        # alloc failure after clear -> 0 with cleared flag
        self.assertEqual(assets.order_issue(2, (9, 0, 0), 5, 0, 0, False, 0, False, False, 0),
                         (0, True, False, False))
        # alloc failure without clear (flags&1) -> 0, not cleared
        self.assertEqual(assets.order_issue(2, (9, 0, 0), 5, 0, 0, False, 1, False, False, 0),
                         (0, False, False, False))
        self.assertEqual(assets.ORDER_NODE_MAGIC, 0xFEEDC3D)


class TestOrderDispatch(unittest.TestCase):
    """Slice 49: order consumer dispatch (JT @0x40bf20, consumer 0x40bf70)."""

    def test_table(self):
        self.assertEqual(len(assets.ORDER_HANDLERS), 20)
        self.assertEqual(assets.order_handler(1), 0x40C132)
        self.assertEqual(assets.order_handler(6), 0x40C08E)
        self.assertEqual(assets.order_handler(0x14), 0x40C0D3)
        self.assertEqual(assets.order_handler(0x0F), 0x40C3DC)
        self.assertEqual(assets.order_handler(4), assets.ORDER_DEFAULT_HANDLER)
        self.assertEqual(assets.order_handler(0x0B), assets.ORDER_DEFAULT_HANDLER)

    def test_out_of_range(self):
        self.assertEqual(assets.order_handler(0), assets.ORDER_DEFAULT_HANDLER)
        self.assertEqual(assets.order_handler(0x15), assets.ORDER_DEFAULT_HANDLER)
        self.assertEqual(assets.order_handler(-1), assets.ORDER_DEFAULT_HANDLER)

    def test_phase_gates(self):
        self.assertEqual(assets.order_phase_gates(0, 0), (True, True))
        self.assertEqual(assets.order_phase_gates(1, 0), (False, True))
        self.assertEqual(assets.order_phase_gates(0, 1), (True, False))
        self.assertEqual(assets.order_phase_gates(1, 1), (False, False))
        self.assertEqual(assets.ORDER_EXECUTE_CALLEES, {1: 0x40CC1C, 2: 0x40CC1C, 3: 0x40CB30, 5: 0x40CF1C, 6: 0x40C904, 8: 0x40D308, 9: 0x40EFD0, 0x0A: 0x40F20C, 0x0D: 0x40D738, 0x0E: 0x40D4A8, 0x10: 0x40D3D0, 0x11: 0x40D0B4, 0x13: 0x40D8E4, 0x14: 0x40C904})
        self.assertEqual(assets.ORDER_INIT_WORDS, {1: (0, 0), 2: (1, 0), 3: (0, 1)})


class TestOrder6Execute(unittest.TestCase):
    """Slice 50: order-6 executor 0x40c904 + continuation 0x40c958 head."""

    def test_execute_done(self):
        self.assertTrue(assets.order6_execute_done(5, 9, 0))    # Cocoon instant
        self.assertTrue(assets.order6_execute_done(7, 0, 0))    # 40db98==0
        self.assertTrue(assets.order6_execute_done(7, 9, 2))    # step arrived
        self.assertFalse(assets.order6_execute_done(7, 9, 0))   # still moving
        self.assertFalse(assets.order6_execute_done(11, 9, 0))

    def test_continuation(self):
        self.assertEqual(assets.order6_continuation_branch(0), "le1")
        self.assertEqual(assets.order6_continuation_branch(1), "le1")
        self.assertEqual(assets.order6_continuation_branch(2), "eq2")
        self.assertEqual(assets.order6_continuation_branch(3), "other")
        self.assertEqual(assets.order6_continuation_branch(-1), "other")
        # le1 selection
        self.assertEqual(assets.order6_continuation_le1(True, 0, 2), (2, 0))
        self.assertEqual(assets.order6_continuation_le1(True, 0, 3), (3, 0))   # snap78>2 signed
        self.assertEqual(assets.order6_continuation_le1(True, 7, 1), (1, 7))
        self.assertEqual(assets.order6_continuation_le1(False, 0, 1), (1, 1))


class TestOrder1Handler(unittest.TestCase):
    """Slice 51: order-1 init gate + execute gates/step (0x40c132, 0x40cc1c)."""

    def test_init_and_gates(self):
        self.assertTrue(assets.order1_init_ran(0))
        self.assertFalse(assets.order1_init_ran(1))
        self.assertEqual(assets.order1_execute_gates(5, 0, 0), "done")
        self.assertEqual(assets.order1_execute_gates(7, 1, 0), "done")
        self.assertEqual(assets.order1_execute_gates(9, 1, 0), "proceed")  # Hunter exempt
        self.assertEqual(assets.order1_execute_gates(9, 1, 2), "done")     # 415248 gate
        self.assertEqual(assets.order1_execute_gates(7, 0, 3), "done")
        self.assertEqual(assets.order1_execute_gates(7, 0, 0), "proceed")

    def test_step_outcome(self):
        self.assertEqual(assets.order1_step_outcome(1, 0), (1, False))
        self.assertEqual(assets.order1_step_outcome(1, 7), (1, False))
        self.assertEqual(assets.order1_step_outcome(0, 1), (0, True))
        self.assertEqual(assets.order1_step_outcome(0, 0), (0, False))


class TestOrder1AcquireCompletion(unittest.TestCase):
    """Slice 51 (gap fix): order-1 acquire block + completion checks."""

    def test_acquire(self):
        self.assertEqual(assets.order1_acquire_outcome(False, 1, 9, 1, 1), ("proceed", False))
        self.assertEqual(assets.order1_acquire_outcome(True, 0, 9, 1, 1), ("proceed", False))
        self.assertEqual(assets.order1_acquire_outcome(True, 1, 5, 9, 0), ("done", False))
        self.assertEqual(assets.order1_acquire_outcome(True, 1, 9, 5, 1), ("done", True))
        self.assertEqual(assets.order1_acquire_outcome(True, 1, 5, 5, 1), ("done", False))

    def test_completion(self):
        self.assertEqual(assets.order1_completion_outcome(False, 0, 0, 0, 0, 0, 0, 0), ("ret", False))
        self.assertEqual(assets.order1_completion_outcome(True, 0, 0, 0, 0, 0, 0, 0), ("attack40e8e4", False))
        self.assertEqual(assets.order1_completion_outcome(True, 9, 0x19, 0, 0, 0, 0, 0), ("attack40e8e4", False))
        self.assertEqual(assets.order1_completion_outcome(True, 9, 0, 3, 0, 0, 9, 0), ("attack40e8e4", False))
        self.assertEqual(assets.order1_completion_outcome(True, 9, 0, 0, 0, 0, 4, 0), ("attack40e8e4", False))
        self.assertEqual(assets.order1_completion_outcome(True, 9, 0, 0, 0, 0, 5, 0), ("attack40e638", False))
        self.assertEqual(assets.order1_completion_outcome(True, 9, 0, 0, 1, 1, 9, 2), ("attack40e638", True))
        self.assertEqual(assets.order1_completion_outcome(True, 9, 0, 0, 0, 1, 9, 0), ("attack40e638", False))


class TestOrder3Execute(unittest.TestCase):
    """Slice 53: order-3 executor FUN_40cb30 gate chain."""

    def test_gates(self):
        self.assertEqual(assets.order3_execute(7, 0, 0, 0, True, 1, 0, 1), (True, False))
        self.assertEqual(assets.order3_execute(5, 9, 0, 0, True, 1, 0, 1), (True, False))
        self.assertEqual(assets.order3_execute(7, 9, 2, 0, True, 1, 0, 1), (True, False))
        self.assertEqual(assets.order3_execute(7, 9, 0, 2, True, 1, 0, 1), (True, False))
        self.assertEqual(assets.order3_execute(7, 9, 0, 0, False, 1, 0, 1), (True, False))
        self.assertEqual(assets.order3_execute(7, 9, 0, 0, True, 0, 0, 1), (False, False))
        self.assertEqual(assets.order3_execute(7, 9, 0, 0, True, 1, 0x19, 1), (False, False))
        self.assertEqual(assets.order3_execute(7, 9, 0, 0, True, 1, 0, 0), (False, False))
        self.assertEqual(assets.order3_execute(7, 9, 0, 0, True, 1, 0, 1), (False, True))


class TestOrder5Execute(unittest.TestCase):
    """Slice 54: order-5 executor FUN_40cf1c routes."""

    def test_done_gates(self):
        self.assertEqual(assets.order5_execute(0, False, 1, True, True, 0, 1, 1, 1, 1), (True, "done"))
        self.assertEqual(assets.order5_execute(1, True, 1, True, True, 0, 1, 1, 1, 1), (True, "done"))

    def test_routes(self):
        # step!=0, owner!=0 -> queue3; owner==0 + struct mismatch -> ret
        self.assertEqual(assets.order5_execute(1, False, 1, True, False, 9, 0, 0, 0, 0), (False, "queue3"))
        self.assertEqual(assets.order5_execute(1, False, 1, False, False, 0, 1, 1, 1, 1), (False, "ret"))
        self.assertEqual(assets.order5_execute(1, False, 1, False, True, 5, 1, 1, 1, 1), (False, "ret"))
        # queue block via step==0: w68/w66 zero -> ret_after_queue2
        self.assertEqual(assets.order5_execute(1, False, 0, False, False, 9, 0, 1, 1, 1), (False, "ret_after_queue2"))
        self.assertEqual(assets.order5_execute(1, False, 0, False, False, 9, 1, 0, 1, 1), (False, "ret_after_queue2"))
        # w6c==0 -> queue13_then_queue3; w6c!=0 -> queue3
        self.assertEqual(assets.order5_execute(1, False, 0, False, False, 9, 1, 1, 0, 1), (False, "queue13_then_queue3"))
        self.assertEqual(assets.order5_execute(1, False, 0, False, False, 9, 1, 1, 1, 0), (False, "queue3"))
        self.assertEqual(assets.order5_execute(1, False, 0, False, False, 9, 1, 1, 1, 1), (False, "queue3"))
        # queue block via step!=0 + owner0 + struct_eq + 7c==0
        self.assertEqual(assets.order5_execute(1, False, 1, False, True, 0, 1, 1, 1, 1), (False, "queue3"))


class TestOrder7Handler(unittest.TestCase):
    """Slice 55: inline order-7 handler @0x40c2b9 outcomes."""

    def test_handler(self):
        self.assertEqual(assets.order7_handler(0, 0), (True, False, False))
        self.assertEqual(assets.order7_handler(0, 5), (True, False, False))
        self.assertEqual(assets.order7_handler(9, 0), (False, True, True))
        self.assertEqual(assets.order7_handler(9, 1), (False, False, True))


class TestOrder8Execute(unittest.TestCase):
    """Slice 56: order-8 executor routes + inline order-0x0c tail."""

    def test_order8(self):
        self.assertEqual(assets.order8_execute(1, 1, 1, 1, 1), ("ret", False))
        self.assertEqual(assets.order8_execute(0, 0, 1, 1, 1), ("ret_after_first_op", False))
        self.assertEqual(assets.order8_execute(0, 1, 0, 1, 1), ("ret_after_first_op", False))
        self.assertEqual(assets.order8_execute(0, 1, 1, 1, 0), ("queue_final", True))
        self.assertEqual(assets.order8_execute(0, 1, 1, 1, 1), ("queue_final", False))
        self.assertEqual(assets.order8_execute(0, 1, 1, 0, 0), ("queue_final", False))

    def test_order0c(self):
        self.assertEqual(assets.order0c_handler(0), (True, True))
        self.assertEqual(assets.order0c_handler(3), (False, True))


class TestOrder9Execute(unittest.TestCase):
    """Slice 57: order-9 executor FUN_40efd0 routes."""

    def test_routes(self):
        self.assertEqual(assets.order9_execute(1, 0, 0, 0), (True, "already_done"))
        self.assertEqual(assets.order9_execute(0, 3, 0, 0), (True, "done415240"))
        self.assertEqual(assets.order9_execute(0, 0, 0, 2), (False, "queue1d3"))
        self.assertEqual(assets.order9_execute(0, 0, 0, 1), (True, "complete_issue9"))
        self.assertEqual(assets.order9_execute(0, 0, 1, 0), (False, "ret"))
        self.assertEqual(assets.order9_execute(0, 0, 1, 4), (True, "complete_issue9"))
        self.assertEqual(assets.order9_execute(0, 0, 1, 2), (False, "ret"))


class TestOrder0aExecute(unittest.TestCase):
    """Slice 58: order-0x0a executor + queue callback 0x40f264."""

    def test_execute(self):
        self.assertEqual(assets.order0a_execute(1, 0), "already_done")
        self.assertEqual(assets.order0a_execute(0, 3), "ret")
        self.assertEqual(assets.order0a_execute(0, 0), "queue_pair")

    def test_callback(self):
        self.assertEqual(assets.order0a_callback(1, 0), 9)
        self.assertEqual(assets.order0a_callback(1, 7), 9)
        self.assertEqual(assets.order0a_callback(0, 7), 0x0A)
        self.assertIsNone(assets.order0a_callback(0, 0))


class TestOrder0dHandler(unittest.TestCase):
    """Slice 59: order-0x0d init outcome + executor FUN_40d738."""

    def test_init_done(self):
        self.assertTrue(assets.order0d_init_done(0))
        self.assertFalse(assets.order0d_init_done(1))

    def test_execute(self):
        self.assertEqual(assets.order0d_execute(0, 0, 0), (True, False, False))
        self.assertEqual(assets.order0d_execute(0, 1, 0), (True, False, False))
        self.assertEqual(assets.order0d_execute(1, 1, 0), (False, False, False))
        self.assertEqual(assets.order0d_execute(1, 0, 0), (False, True, True))
        self.assertEqual(assets.order0d_execute(1, 0, 4), (False, False, True))


class TestOrder0eExecute(unittest.TestCase):
    """Slice 60: order-0x0e executor FUN_40d4a8."""

    def test_execute(self):
        self.assertEqual(assets.order0e_execute(1, 0, 0), (False, "ret"))
        self.assertEqual(assets.order0e_execute(0, 0, 1), (True, "done"))
        self.assertEqual(assets.order0e_execute(0, 1, 0), (True, "done"))
        self.assertEqual(assets.order0e_execute(0, 1, 1), (False, "queue11_3"))


class TestOrder0fHandler(unittest.TestCase):
    """Slice 61: inline order-0x0f handler @0x40c3dc."""

    def test_handler(self):
        self.assertEqual(assets.order0f_handler(0), (True, True))
        self.assertEqual(assets.order0f_handler(1), (False, True))
        self.assertEqual(assets.order0f_handler(-5), (False, True))


class TestOrder10Handler(unittest.TestCase):
    """Slice 62: order-0x10 init outcome + executor FUN_40d3d0."""

    def test_init_done(self):
        self.assertTrue(assets.order10_init_done(1))
        self.assertFalse(assets.order10_init_done(0))

    def test_execute(self):
        self.assertEqual(assets.order10_execute(1, 0, 0, 0, 0), (True, False, False, False))
        self.assertEqual(assets.order10_execute(0, 0, 0, 0, 0), (True, False, False, False))
        self.assertEqual(assets.order10_execute(0, 1, 1, 0, 0), (False, False, False, False))
        self.assertEqual(assets.order10_execute(0, 1, 0, 1, 0), (False, False, False, True))
        self.assertEqual(assets.order10_execute(0, 1, 0, 0, 0), (False, True, True, False))
        self.assertEqual(assets.order10_execute(0, 1, 0, 0, 2), (False, False, True, False))


class TestOrder11Execute(unittest.TestCase):
    """Slice 63: order-0x11 executor FUN_40d0b4."""

    def test_execute(self):
        self.assertEqual(assets.order11_execute(True, 1, 0, False, 0, 0, 0, 0), (True, False, "done"))
        self.assertEqual(assets.order11_execute(False, 0, 0, False, 0, 0, 0, 0), (True, False, "done"))
        self.assertEqual(assets.order11_execute(False, 1, 1, False, 1, 1, 1, 1), (False, False, "ret"))
        self.assertEqual(assets.order11_execute(False, 1, 1, True, 0, 1, 1, 1), (False, False, "ret_after_queue2"))
        self.assertEqual(assets.order11_execute(False, 1, 0, False, 1, 0, 1, 1), (False, False, "ret_after_queue2"))
        self.assertEqual(assets.order11_execute(False, 1, 0, False, 1, 1, 0, 1), (False, False, "queue13_then_queue3"))
        self.assertEqual(assets.order11_execute(False, 1, 0, False, 1, 1, 0, 0), (False, False, "queue13_then_queue3"))
        self.assertEqual(assets.order11_execute(False, 1, 0, False, 1, 1, 1, 0), (False, True, "queue3"))
        self.assertEqual(assets.order11_execute(False, 1, 1, True, 1, 1, 1, 1), (False, False, "queue3"))


class TestOrder12Handler(unittest.TestCase):
    """Slice 64: inline order-0x12 handler @0x40c53d."""

    def test_handler(self):
        self.assertEqual(assets.order12_handler(0, 0), (True, False, False))
        self.assertEqual(assets.order12_handler(0, 1), (True, False, False))
        self.assertEqual(assets.order12_handler(9, 0), (False, True, True))
        self.assertEqual(assets.order12_handler(9, 1), (False, False, True))


class TestOrder13Execute(unittest.TestCase):
    """Slice 65: order-0x13 executor state head FUN_40d8e4."""

    def test_states(self):
        # state 0 / >2 -> proceed tail
        self.assertEqual(assets.order13_execute(0, 1, True, 1, 1, False, 1, 1, False), (False, "proceed_tail"))
        self.assertEqual(assets.order13_execute(3, 1, True, 1, 1, False, 1, 1, False), (False, "proceed_tail"))
        # state 1
        self.assertEqual(assets.order13_execute(1, 0, True, 1, 1, False, 1, 1, False), (True, "done"))
        self.assertEqual(assets.order13_execute(1, 1, False, 1, 1, False, 1, 1, False), (False, "proceed_tail"))
        self.assertEqual(assets.order13_execute(1, 1, False, 0, 0, False, 1, 1, False), (False, "proceed_tail"))
        self.assertEqual(assets.order13_execute(1, 1, True, 0, 1, False, 1, 1, False), (True, "done"))
        self.assertEqual(assets.order13_execute(1, 1, True, 1, 0, False, 1, 1, False), (True, "done"))
        self.assertEqual(assets.order13_execute(1, 1, True, 1, 1, True, 1, 1, False), (False, "proceed_tail"))
        self.assertEqual(assets.order13_execute(1, 1, True, 1, 1, False, 1, 1, False), (True, "done"))
        # state 2
        self.assertEqual(assets.order13_execute(2, 1, True, 1, 1, False, 0, 1, False), (True, "done"))
        self.assertEqual(assets.order13_execute(2, 1, True, 1, 1, False, 1, 0, False), (True, "done"))
        self.assertEqual(assets.order13_execute(2, 1, False, 1, 1, False, 1, 1, True), (False, "proceed_tail"))
        self.assertEqual(assets.order13_execute(2, 1, False, 1, 1, False, 1, 1, False), (True, "done"))
        self.assertEqual(assets.order13_execute(2, 1, True, 1, 1, False, 1, 1, True), (False, "proceed_tail"))


class TestOrder14Handler(unittest.TestCase):
    """Slice 66: order-0x14 handler @0x40c0d3 (init/execute/energy10)."""

    def test_handler(self):
        self.assertEqual(assets.order14_handler(0, 0, 0), (True, True, False))
        self.assertEqual(assets.order14_handler(0, 0, 1), (True, True, True))
        self.assertEqual(assets.order14_handler(1, 0, 1), (False, True, True))
        self.assertEqual(assets.order14_handler(1, 1, 1), (False, False, True))
        self.assertEqual(assets.order14_handler(0, 1, 0), (True, False, False))


class TestOrder13ProceedTail(unittest.TestCase):
    """Slice 67: order-0x13 proceed tail @0x40d998."""

    def test_tail(self):
        self.assertEqual(assets.order13_proceed_tail(1, 0, 1, 1, 1, 1, 1, 1, 1, 1), ("ret", None, False, None))
        self.assertEqual(assets.order13_proceed_tail(0, 0, 1, 1, 1, 1, 1, 1, 1, 1), ("queue_point_eq", 0x40E86C, False, None))
        self.assertEqual(assets.order13_proceed_tail(0, 1, 0, 1, 1, 1, 1, 1, 1, 1), ("ret", None, False, None))
        self.assertEqual(assets.order13_proceed_tail(0, 1, 3, 1, 1, 1, 1, 1, 1, 1), ("ret", None, False, None))
        # state1: 415694==0 -> ret; cb by 415258
        self.assertEqual(assets.order13_proceed_tail(0, 1, 1, 0, 1, 1, 1, 1, 1, 1), ("ret", None, False, None))
        self.assertEqual(assets.order13_proceed_tail(0, 1, 1, 1, 1, 1, 1, 1, 1, 0), ("queue3", 0x40D80C, True, 0x14))
        self.assertEqual(assets.order13_proceed_tail(0, 1, 1, 1, 0, 1, 1, 1, 0, 1), ("queue13_then_queue3", 0x40D89C, False, None))
        self.assertEqual(assets.order13_proceed_tail(0, 1, 1, 1, 1, 1, 0, 1, 1, 1), ("ret_after_queue2", 0x40D80C, False, None))
        # state2: 4157e0==0 -> ret; cb 0x40D854, fire code 0x1f
        self.assertEqual(assets.order13_proceed_tail(0, 1, 2, 1, 1, 0, 1, 1, 1, 1), ("ret", None, False, None))
        self.assertEqual(assets.order13_proceed_tail(0, 1, 2, 1, 1, 1, 1, 1, 1, 0), ("queue3", 0x40D854, True, 0x1F))
        self.assertEqual(assets.order13_proceed_tail(0, 1, 2, 1, 1, 1, 1, 0, 1, 1), ("ret_after_queue2", 0x40D854, False, None))


class TestOrder13Init(unittest.TestCase):
    """Slice 68: order-0x13 init FUN_40d7a0 outcomes."""

    def test_init(self):
        self.assertEqual(assets.order13_init(0, 2), (True, 2))
        self.assertEqual(assets.order13_init(1, 0), (False, 0))
        self.assertEqual(assets.order13_init(7, 1), (False, 1))


class TestOrder0dInit(unittest.TestCase):
    """Slice 69: order-0x0d init FUN_40d580 outcomes."""

    def test_done(self):
        self.assertTrue(assets.order0d_init_table_done(0, 1))
        self.assertTrue(assets.order0d_init_table_done(5, 0))
        self.assertFalse(assets.order0d_init_table_done(5, 1))

    def test_delta(self):
        self.assertEqual(assets.order0d_init_delta(100, 50, 30, 80), (70, -30))
        self.assertEqual(assets.order0d_init_delta(0, 0, 1, 0), (-1, 0))
        self.assertEqual(assets.order0d_init_delta(0xFFFF, 0, 0, 0), (-1, 0))


class TestOrder0eInit(unittest.TestCase):
    """Slice 70: order-0x0e init FUN_40d460 stores."""

    def test_init(self):
        self.assertEqual(assets.order0e_init(0), (1, 1, 0))
        self.assertEqual(assets.order0e_init(7), (1, 1, 7))
        self.assertEqual(assets.order0e_init(-1), (1, 1, -1))


class TestOrder9Init(unittest.TestCase):
    """Slice 71: order-9 init FUN_40ef74 branches."""

    def test_init(self):
        self.assertEqual(assets.order9_init(0), (True, True, False))
        self.assertEqual(assets.order9_init(1), (False, False, True))
        self.assertEqual(assets.order9_init(9), (False, False, True))


class TestOrder0aInit(unittest.TestCase):
    """Slice 72: order-0x0a init FUN_40f1c0 branches."""

    def test_init(self):
        self.assertEqual(assets.order0a_init(0), (True, None))
        self.assertEqual(assets.order0a_init(1), (False, 2))
        self.assertEqual(assets.order0a_init(9), (False, 2))


class TestColonistClickOrder(unittest.TestCase):
    """Slice 73: player click issuer FUN_416eb0 mode decisions."""

    def test_modes(self):
        o = assets.colonist_click_order
        self.assertIsNone(o(0, 9, 9, 1, 1, 1, 1, 0, 99, 0, 0, 0, 0))
        self.assertIsNone(o(4, 9, 9, 1, 1, 1, 1, 0, 99, 0, 0, 0, 0))
        # mode 2
        self.assertEqual(o(2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0), 9)
        self.assertIsNone(o(2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0))
        self.assertIsNone(o(2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 5, 0))
        self.assertIsNone(o(2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2))
        # mode 1
        self.assertIsNone(o(1, 0, 9, 1, 1, 1, 1, 0, 99, 0, 0, 0, 0))
        self.assertEqual(o(1, 9, 0, 1, 1, 1, 1, 0, 99, 0, 0, 0, 0), 2)
        self.assertEqual(o(1, 9, 9, 0, 1, 1, 1, 0, 99, 0, 0, 0, 0), 2)
        self.assertEqual(o(1, 9, 9, 1, 0, 1, 1, 0, 99, 0, 0, 0, 0), 2)
        self.assertEqual(o(1, 9, 9, 1, 1, 1, 1, 5, 99, 0, 0, 0, 0), 1)
        self.assertEqual(o(1, 9, 9, 1, 1, 1, 1, 0, 49, 0, 0, 0, 0), 3)
        self.assertEqual(o(1, 9, 9, 1, 1, 1, 1, 0, 48, 0, 0, 0, 0), 1)
        # mode 3
        self.assertIsNone(o(3, 0, 9, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0))
        self.assertEqual(o(3, 9, 9, 1, 1, 1, 1, 0, 0, 99, 0, 0, 0), 3)
        self.assertEqual(o(3, 9, 9, 1, 1, 1, 0, 0, 0, 4, 0, 0, 0), 2)
        self.assertEqual(o(3, 9, 0, 1, 1, 1, 1, 0, 0, 8, 0, 0, 0), 2)
        self.assertIsNone(o(3, 9, 0, 1, 1, 1, 1, 0, 0, 9, 0, 0, 0))


class TestMoveStepHead(unittest.TestCase):
    """Slice 74: movement-step head gates FUN_40db98."""

    def test_head(self):
        self.assertEqual(assets.move_step_head(0, 0, 9, 1, True), (0, True, False))
        self.assertEqual(assets.move_step_head(0, 1, 0, 1, True), (0, True, False))
        self.assertEqual(assets.move_step_head(0, 1, 9, 0, False), (0, True, False))
        self.assertEqual(assets.move_step_head(9, 0, 0, 0, False), (0, True, False))
        self.assertEqual(assets.move_step_head(9, 0, 0, 1, False), (None, False, True))
        self.assertEqual(assets.move_step_head(0, 1, 9, 1, False), (None, False, True))
        self.assertEqual(assets.move_step_head(0, 1, 9, 0, True), (None, False, True))


class TestMoveStepTail(unittest.TestCase):
    """Slice 74 (gap fix): movement-step tail FUN_40db98 @0x40dc61+."""

    def test_tail(self):
        t = assets.move_step_tail
        # A-path: struct mismatch
        self.assertEqual(t(False, False, True, True, True, True, 1, 0, 2, 1, True, 1, 1, 1, 1), (1, True, False))
        self.assertEqual(t(False, True, False, True, True, True, 1, 0, 2, 1, True, 1, 1, 1, 1), (1, True, False))
        # list30stat1==0 -> de25 -> dedc via stat2
        self.assertEqual(t(True, False, False, True, False, True, 1, 0, 2, 1, True, 1, 1, 1, 0), (1, False, False))
        # bx set, point mismatch -> ret0
        self.assertEqual(t(True, False, False, True, True, True, 1, 7, 2, 1, True, 1, 1, 1, 1), (0, False, False))
        # bx set, point eq, e210==2, e098==0 -> word72
        self.assertEqual(t(True, False, False, True, True, True, 1, 0, 2, 0, True, 1, 1, 1, 1), (1, False, True))
        self.assertEqual(t(True, False, False, True, True, True, 1, 0, 2, 1, True, 1, 1, 1, 1), (1, False, False))
        # e210 !=2 -> de25: stat2=0,78<=0 -> dedc, e314=0,e3f4=1,bx=1 -> ret0
        self.assertEqual(t(True, False, False, True, True, True, 1, 0, 1, 1, False, 0, 1, 0, 1), (0, False, False))
        # bx clear: count<=1 -> word6 ret1; 4105ac==0 -> word6 ret1
        self.assertEqual(t(True, False, False, False, True, False, 1, 0, 2, 1, True, 1, 1, 1, 1), (1, True, False))
        self.assertEqual(t(True, False, False, False, True, True, 0, 0, 2, 1, True, 1, 1, 1, 1), (1, True, False))
        # de25 timer path: stat2=0, 78>0, e0982!=0 -> ret1 plain
        self.assertEqual(t(True, False, False, True, False, True, 1, 0, 1, 1, False, 5, 1, 0, 0), (1, False, False))
        # dedc via bx clear + e3f4 (direct entry: stat2!=0 sets [esp+8])
        self.assertEqual(t(True, False, False, False, False, True, 1, 0, 1, 1, True, 1, 1, 0, 1), (1, False, False))
        # defect case: de25 via 78<=0, stat2/stat2b=0, e314=0/out=0, e3f4 blocked -> ret0
        self.assertEqual(t(True, False, False, False, False, True, 1, 0, 1, 1, False, 0, 1, 0, 1), (0, False, False))
        # same but stat2b recheck nonzero -> direct entry -> e3f4 fires
        self.assertEqual(t(True, False, False, False, False, True, 1, 0, 1, 1, False, 0, 1, 0, 1, list30stat2b_nonzero=True), (1, False, False))
        # same but e314 out-word set -> esp8 set -> e3f4 fires
        self.assertEqual(t(True, False, False, False, False, True, 1, 0, 1, 1, False, 0, 1, 0, 1, e314_out_nonzero=True), (1, False, False))


class TestQueueOpInsert(unittest.TestCase):
    """Slice 75: queue-op FUN_40e4d4 acceptance (cap 10, 14B nodes)."""

    def test_insert(self):
        self.assertTrue(assets.queue_op_insert(0, True))
        self.assertTrue(assets.queue_op_insert(10, True))
        self.assertFalse(assets.queue_op_insert(11, True))
        self.assertFalse(assets.queue_op_insert(99, True))
        self.assertFalse(assets.queue_op_insert(3, False))
        self.assertEqual(assets.QUEUE_OP_NODE_SIZE, 0xE)
        self.assertEqual(assets.QUEUE_OP_CAP, 10)


class TestPartyMoveSequence(unittest.TestCase):
    """Slice 76: party move issuer FUN_429cf4 points/timer."""

    def test_sequence(self):
        self.assertEqual(assets.party_move_sequence(), [(6, 0x58, 0x21), (6, 0x5A, 0x1C), (6, 0x59, 0x1B)])
        self.assertEqual(assets.PARTY_MOVE_TIMER_MS, 10000)


class TestPartySpawner(unittest.TestCase):
    """Slice 77: party spawner FUN_429540 sequence."""

    def test_sequence(self):
        aborted, pre, spawns, timer = assets.party_spawner_sequence(True, False)
        self.assertFalse(aborted)
        self.assertEqual(pre, [(0x49, 0x29), (0x49, 0x29), (0x58, 0x1E), (0x58, 0x1E)])
        self.assertEqual(len(spawns), 5)
        self.assertEqual(spawns, [(0x460AB4, 0x4661A8, 0x1A, [(0x58, 0x1A), (0x58, 0x1C)]),
                                  (0x460AFC, 0x4661AC, 0x1E, [(0x58, 0x1E)]),
                                  (0x460B44, 0x4661B0, 0x1D, [(0x55, 0x1D)]),
                                  (0x460B8C, 0x4661B4, None, [(0x56, 0x24)]),
                                  (0x460BD4, 0x4661B8, 0x1F, [(0x5D, 0x1F)])])
        self.assertEqual(timer, 3000)

    def test_abort(self):
        self.assertTrue(assets.party_spawner_sequence(False, False)[0])
        self.assertTrue(assets.party_spawner_sequence(True, True)[0])


class TestUiClickHandler(unittest.TestCase):
    """Slice 78: UI click handler FUN_427af0 primary dispatch."""

    def test_head_and_modes(self):
        h = assets.ui_click_handler
        base = dict(flags=1, sel4661f0=1, edi=7, mode=0, pick_ok=True, f114=0,
                    f118=0, f11c=0, f120=0, c41f348_ax=1, c415430_ax=1,
                    c416cd4_ax=1, c4173a4_ax=1, c425720_ax=1)
        self.assertEqual(h(**{**base, 'flags': 0}), ('none', None, 4))
        self.assertEqual(h(**{**base, 'flags': 1}), ('none', None, 4))
        self.assertEqual(h(**{**base, 'mode': 4}), ('none', None, 4))
        self.assertEqual(h(**{**base, 'flags': 0xD}), ('none', None, 1))
        self.assertEqual(h(**{**base, 'flags': 0x5}), ('none', None, 1))
        self.assertEqual(h(**{**base, 'flags': 0x9}), ('none', None, 1))
        self.assertEqual(h(**{**base, 'pick_ok': False}), ('sound', 0x16, 4))
        self.assertEqual(h(**{**base, 'mode': 1, 'f118': 9}), ('call428168', 9, 4))
        self.assertEqual(h(**{**base, 'mode': 1}), ('sound', 0x16, 4))
        self.assertEqual(h(**{**base, 'mode': 2, 'f118': 9}), ('call4280dc', 9, 4))
        self.assertEqual(h(**{**base, 'mode': 3, 'f114': 9}), ('call427ee8', 9, 4))
        self.assertEqual(h(**{**base, 'mode': 3}), ('sound', 0x16, 4))
        self.assertEqual(assets.UI_PICK_MASKS, [0xFFBF, 1, 0x40, 0x80])

    def test_mode0_main(self):
        h = assets.ui_click_handler
        base = dict(flags=1, sel4661f0=1, edi=7, mode=0, pick_ok=True, f114=5,
                    f118=0, f11c=3, f120=0, c41f348_ax=1, c415430_ax=1,
                    c416cd4_ax=1, c4173a4_ax=1, c425720_ax=1)
        self.assertEqual(h(**base), ('order', 5, 4))
        self.assertEqual(h(**{**base, 'c41f348_ax': 0}), ('msg', 0x2AFF, 4))
        self.assertEqual(h(**{**base, 'edi': 0}), ('order', 5, 4))
        self.assertEqual(h(**{**base, 'edi': 0, 'sel4661f0': 0}), ('msg', 0x2AFE, 4))
        self.assertEqual(h(**{**base, 'edi': 0, 'c4173a4_ax': 0}), ('msg', 0x2AFC, 4))
        self.assertEqual(h(**{**base, 'c415430_ax': 0}), ('msg', 0x2AFC, 4))
        self.assertEqual(h(**{**base, 'c415430_ax': 0, 'c416cd4_ax': 0}), ('msg', 0x2AFD, 4))
        self.assertEqual(h(**{**base, 'f118': 8}), ('call428168', 8, 4))
        # f11c==0 branch
        b2 = {**base, 'f11c': 0}
        self.assertEqual(h(**b2), ('call427ee8', 5, 4))
        self.assertEqual(h(**{**b2, 'f114': 0}), ('none', None, 4))
        self.assertEqual(h(**{**b2, 'f120': 4}), ('order', 8, 4))
        self.assertEqual(h(**{**b2, 'f120': 4, 'edi': 0}), ('msg', 0x2B00, 4))
        self.assertEqual(h(**{**b2, 'f120': 4, 'c425720_ax': 0}), ('msgobj', None, 4))


class TestUiClickSecondary(unittest.TestCase):
    """Slice 79: UI handler secondary pass + mode reset @0x427e37."""

    def test_secondary(self):
        s = assets.ui_click_secondary
        self.assertEqual(s(0, 0, True, 1, 2, 3), ('none', None, 0))
        self.assertEqual(s(2, 1, True, 1, 2, 3), ('none', None, 0))
        self.assertEqual(s(2, 0, False, 1, 2, 3), ('none', None, 0))
        self.assertEqual(s(2, 0, True, 1, 2, 3), ('call42a868', 1, 0))
        self.assertEqual(s(2, 0, True, 0, 2, 3), ('call42a79c', 2, 0))
        self.assertEqual(s(2, 0, True, 0, 0, 3), ('call42a7d8', 3, 0))
        self.assertEqual(s(2, 0, True, 0, 0, 0), ('none', None, 0))
        self.assertEqual(s(3, 0, True, 9, 0, 0), ('call42a868', 9, 0))


class TestPickResolve(unittest.TestCase):
    """Slice 80: pick helper FUN_405b78 resolution."""

    def test_resolve(self):
        p = assets.pick_resolve
        base = dict(mask=0, buf0=5, pred_a=False, pred_b=False, pred_c=False,
                    hit41672c_nonzero=True, buf0_after20=9, hit20_nonzero=True,
                    buf0_after10=9, hit10_nonzero=True, id10_nonzero=True,
                    lookup_nonzero=False, c4112a4_nonzero=False,
                    c4112ac_nonzero=True, c4231e4_nonzero=True)
        # no main chain (ah&0x4f==0), no low blocks -> kind0 miss
        self.assertEqual(p(**base), (False, None))
        # lookup hit with edi==0 -> kind3 (struct returned, no fill)
        self.assertEqual(p(**{**base, 'lookup_nonzero': True}), (True, None))
        # shortcut mask 0xffbf accepts -> kind2 fill +4
        self.assertEqual(p(**{**base, 'mask': 0xFFBF}), (True, 4))
        # shortcut but 41672c hit zero and no lookup -> field0==0, edi=2 -> kind2 fill still
        self.assertEqual(p(**{**base, 'mask': 0xFFBF, 'hit41672c_nonzero': False}), (True, 4))
        # out-of-range buf0 kills shortcut (mask 0x40 has no block bits)
        self.assertEqual(p(**{**base, 'mask': 0x40, 'buf0': -1}), (False, None))
        self.assertEqual(p(**{**base, 'mask': 0x40, 'buf0': 0x7FFFFFFF}), (False, None))
        # 0xffbf with bad buf0: main chain dead but blk20 (bit 0x20) rescues -> kind1
        self.assertEqual(p(**{**base, 'mask': 0xFFBF, 'buf0': -1}), (True, 8))
        # low-byte masks (ah gate is mask&0xff): 0x40 shortcut, 0x01 A&B, 0x08 C
        self.assertEqual(p(**{**base, 'mask': 0x40}), (True, 4))
        self.assertEqual(p(**{**base, 'mask': 0x01, 'pred_a': True, 'pred_b': True}), (True, 4))
        self.assertEqual(p(**{**base, 'mask': 0x02, 'pred_b': True}), (True, 4))
        self.assertEqual(p(**{**base, 'mask': 0x08, 'pred_c': True}), (True, 4))
        self.assertEqual(p(**{**base, 'mask': 0x08}), (False, None))
        # chain: mask 0x101 (ah bit) + bit0: A&B -> accept kind2
        self.assertEqual(p(**{**base, 'mask': 0x101, 'pred_a': True, 'pred_b': True}), (True, 4))
        # mask 0x102, !A&B -> accept; A&B without bit1 -> fail
        self.assertEqual(p(**{**base, 'mask': 0x102, 'pred_b': True}), (True, 4))
        self.assertEqual(p(**{**base, 'mask': 0x102, 'pred_a': True, 'pred_b': True}), (False, None))
        # mask 0x108 with C -> accept regardless of A
        self.assertEqual(p(**{**base, 'mask': 0x108, 'pred_c': True}), (True, 4))
        self.assertEqual(p(**{**base, 'mask': 0x108, 'pred_a': True, 'pred_c': True}), (True, 4))
        self.assertEqual(p(**{**base, 'mask': 0x108}), (False, None))
        # mask&0x20 block overrides to kind1 fill +8 even with main chain skipped
        self.assertEqual(p(**{**base, 'mask': 0x20}), (True, 8))
        # blk20 loses when buf0_after20 >= limit (sentinel ok, negative no)
        self.assertEqual(p(**{**base, 'mask': 0x20, 'buf0_after20': -1}), (False, None))
        # mask&0x10 -> kind4 fill +0xc
        self.assertEqual(p(**{**base, 'mask': 0x10}), (True, 12))
        # edi2 reject: B and 4112a4 -> cleared; lookup rescues to kind3
        self.assertEqual(p(**{**base, 'mask': 0xFFBF, 'pred_b': True, 'c4112a4_nonzero': True}), (False, None))
        self.assertEqual(p(**{**base, 'mask': 0xFFBF, 'pred_b': True, 'c4112a4_nonzero': True, 'lookup_nonzero': True}), (True, None))
        # 4112ac==0 clears kind2 (edi!=4)
        self.assertEqual(p(**{**base, 'mask': 0xFFBF, 'c4112ac_nonzero': False}), (False, None))
        # 4112ac==0 but edi4 + id10 + 4231e4 keeps kind4
        self.assertEqual(p(**{**base, 'mask': 0x10, 'c4112ac_nonzero': False}), (True, 12))
        self.assertEqual(p(**{**base, 'mask': 0x10, 'c4112ac_nonzero': False, 'id10_nonzero': False}), (False, None))


class TestPickFill(unittest.TestCase):
    """Slice 81: pick-fill scan FUN_4179e0 eligibility + best pick."""

    def test_scan(self):
        C = assets.PickCandidate
        ok = assets.pick_fill_candidate_ok
        scan = assets.pick_fill_scan
        base = dict(obj=100, kind_cc=3, e6=5, w74=0, e2=0, w116=0, d10e=0,
                    c41f3c0_ax=0, c415694_ax=1, dist417b38=10)
        # branch2 plain candidate eligible (dx=0 since e6>0)
        self.assertTrue(ok(C(**base), 0, 0, 0))
        # e6<=0 -> dx set; mask45==0 kills branch2
        self.assertFalse(ok(C(**{**base, 'e6': 0}), 0, 0, 0))
        self.assertTrue(ok(C(**{**base, 'e6': -3}), 1, 0, 0))
        # branch2 field kills
        self.assertFalse(ok(C(**{**base, 'd10e': 1}), 0, 0, 0))
        self.assertFalse(ok(C(**{**base, 'e2': 1}), 0, 0, 0))
        self.assertFalse(ok(C(**{**base, 'w116': 1}), 0, 0, 0))
        # mask40 gate: 415694==0 kills branch2
        self.assertFalse(ok(C(**{**base, 'c415694_ax': 0}), 0, 0x40, 0))
        self.assertTrue(ok(C(**{**base, 'c415694_ax': 0}), 0, 0, 0))
        # branch1: w74==1, 41f3c0!=0
        b1 = {**base, 'w74': 1, 'c41f3c0_ax': 2}
        self.assertTrue(ok(C(**b1), 0, 0, 0))                     # dx==0 -> direct
        self.assertFalse(ok(C(**{**b1, 'e6': 0}), 0, 0, 0))       # dx set, mask45==0
        self.assertTrue(ok(C(**{**b1, 'e6': 0}), 4, 0, 0))
        self.assertFalse(ok(C(**{**b1, 'e2': 1}), 0, 0, 0))
        self.assertFalse(ok(C(**{**b1, 'w116': 1}), 0, 0, 0))
        # branch1 bypasses 415694 gate
        self.assertTrue(ok(C(**{**b1, 'c415694_ax': 0}), 0, 0x40, 0))
        # branch2 w74==1 (41f3c0==0) + dx: kind window + mode gate
        b2 = {**base, 'w74': 1, 'e6': 0}
        self.assertFalse(ok(C(**b2), 1, 0, 0))                    # kind 3 outside [6,11)
        self.assertFalse(ok(C(**{**b2, 'kind_cc': 8}), 1, 0, 0))  # mode != 1
        self.assertTrue(ok(C(**{**b2, 'kind_cc': 8}), 1, 0, 1))
        self.assertTrue(ok(C(**{**b2, 'kind_cc': 10}), 1, 0, 1))
        self.assertFalse(ok(C(**{**b2, 'kind_cc': 11}), 1, 0, 1))
        # scan: smallest nonnegative dist wins; negatives skipped
        cands = [C(**{**base, 'obj': 1, 'dist417b38': 30}),
                 C(**{**base, 'obj': 2, 'dist417b38': -5}),
                 C(**{**base, 'obj': 3, 'dist417b38': 12}),
                 C(**{**base, 'obj': 4, 'dist417b38': 12})]
        self.assertEqual(scan(cands, 0, 0, 0), (12, 3))
        self.assertEqual(scan([], 0, 0, 0), (0x7FFFFFFF, 0))
        self.assertEqual(scan([C(**{**base, 'd10e': 1})], 0, 0, 0), (0x7FFFFFFF, 0))


class TestPickDistanceParts(unittest.TestCase):
    """Slice 82: FUN_417b38 sar16/magic-division core + -1 gates."""

    def test_parts(self):
        p = assets.pick_distance_parts
        # t1=5 -> a1=trunc(15/4)=3; bx=10-3=7; a2=trunc(7/2)=3; dx=9-3=6
        # bx2=10-trunc(5/2)=8 (same F+0x10 slot); edx2=9; gates pass -> dist
        self.assertEqual(p(0x00050000, 0x00070000, 0x000A0000, 0x00090000, 1, 1, 42),
                         (7, 6, 8, 9, 42))
        self.assertEqual(p(0x00050000, 0x00070000, 0x000A0000, 0x00090000, 0, 1, 42)[4], -1)
        self.assertEqual(p(0x00050000, 0x00070000, 0x000A0000, 0x00090000, 1, 0, 42)[4], -1)
        # negatives: t1=-5 -> a1=trunc(-15/4)=-3, bx=movsx16(0+3)=3
        # sar16(b8)=-7 -> a2=-3, dx=movsx16(3)=3; bx2=0-trunc(-5/2)=2; edx2=0
        self.assertEqual(p(0xFFFB0000, 0xFFF90000, 0, 0, 1, 1, 7), (3, 3, 2, 0, 7))
        # movsx16 wrap: sar16(frame10)=40000, a1=0 (ba=0) -> movsx16(40000) = -25536
        self.assertEqual(p(0, 0, 40000 << 16, 0, 1, 1, 1)[0], -25536)
        # trunc0 division edges via a1: t1=1 -> 0; t1=-1 -> 0; t1=6 -> 4 (18/4)
        self.assertEqual(p(1 << 16, 0, 0, 0, 1, 1, 1)[0], 0)
        self.assertEqual(p(0xFFFF0000, 0, 0, 0, 1, 1, 1)[0], 0)
        self.assertEqual(p(6 << 16, 0, 0, 0, 1, 1, 1)[0], -4)


class TestPointCopyAt8(unittest.TestCase):
    """Slice 83: point copy FUN_4466cc/FUN_44ae08 + equality FUN_44ae30."""

    def test_copy(self):
        self.assertEqual(assets.point_copy_at8(3, 4), (0x00040003, 3))
        self.assertEqual(assets.point_copy_at8(0xFFFF, 0x8000), (0x8000FFFF, -1))
        self.assertEqual(assets.point_copy_at8(0x1234, 0x9ABC), (0x9ABC1234, 0x1234))
        # sar16(frame10) == sext(w1)
        f10, s0e = assets.point_copy_at8(7, 0xFFFE)
        self.assertEqual(assets._sar16(f10), -2)
        self.assertEqual(s0e, 7)

    def test_equal(self):
        self.assertTrue(assets.point_words_equal((1, 2), (1, 2)))
        self.assertFalse(assets.point_words_equal((1, 2), (1, 3)))
        self.assertFalse(assets.point_words_equal((1, 2), (0, 2)))
        self.assertTrue(assets.point_words_equal((0xFFFF, 2), (0x1FFFF, 2)))


class TestGeometryWords(unittest.TestCase):
    """Slice 84: geometry word helpers FUN_44b0b0/c8/f0/44b108."""

    def test_words(self):
        self.assertEqual(assets.pack4_words(1, 2, 3, 4), (1, 2, 3, 4))
        self.assertEqual(assets.pack4_words(0x10001, -1, 0x8000, 0x12345678),
                         (1, 0xFFFF, 0x8000, 0x5678))
        self.assertEqual(assets.copy8_words((1, 2, 3, 0x1FFFF)), (1, 2, 3, 0xFFFF))
        self.assertEqual(assets.point_add2(0xFFFF, 5, 1, 0xFFFE), (0, 3))
        self.assertEqual(assets.point_add2(10, 20, -3, -25), (7, 65531))
        # inset: w0+=2, w1+=3, w2-=4, w3-=6 with wraps
        self.assertEqual(assets.rect_inset4((10, 20, 30, 40), 2, 3), (12, 23, 26, 34))
        self.assertEqual(assets.rect_inset4((0, 0, 1, 1), 1, 1), (1, 1, 0xFFFF, 0xFFFF))


class TestPointDistance(unittest.TestCase):
    """Slice 85: point build FUN_44add0 + distance FUN_44aefc."""

    def test_build_and_distance(self):
        self.assertEqual(assets.point_build2(0x10003, -1), (3, 0xFFFF))
        d = assets.point_distance
        self.assertEqual(d((0, 0), (3, 4)), 5)
        self.assertEqual(d((0, 0), (1, 1)), 1)          # trunc(sqrt(2))
        self.assertEqual(d((0, 0), (2, 2)), 2)          # trunc(sqrt(8))=2 vs round 3
        self.assertEqual(d((5, 5), (5, 5)), 0)
        # wrap-negative: dx=65533, dx^2 wraps signed -> fsqrt NaN -> 0
        self.assertEqual(d((32766, 0), (-32767, 0)), 0)
        self.assertEqual(d((32766, 32766), (-32767, -32767)), 0)
        self.assertEqual(d((-3, -4), (0, 0)), 5)
        # signed words: (0xFFFE,0) is (-2,0)
        self.assertEqual(d((0xFFFE, 0), (0, 0)), 2)
        # range edges: valid iff -32767..32766
        self.assertIsNotNone(d((32766, 0), (0, 0)))
        self.assertIsNone(d((32767, 0), (0, 0)))
        self.assertIsNotNone(d((-32767, 0), (0, 0)))
        self.assertIsNone(d((-32768, 0), (0, 0)))
        self.assertIsNone(d((0, 0), (0, 32767)))


class TestDistanceGates(unittest.TestCase):
    """Slice 86: gates FUN_446880 + FUN_44b1f8 point-in-rect."""

    def test_gates(self):
        self.assertEqual(assets.gate446880(0, 1), 1)
        self.assertEqual(assets.gate446880(0, 0), 0)
        self.assertEqual(assets.gate446880(5, 1), 0)
        self.assertEqual(assets.gate446880(5, 0), 0)
        self.assertEqual(assets.gate446880(0x10000, 0x20001), 1)  # low words
        r = (10, 20, 30, 40)
        self.assertTrue(assets.point_in_rect(r, (10, 20)))
        self.assertTrue(assets.point_in_rect(r, (39, 59)))
        self.assertFalse(assets.point_in_rect(r, (40, 20)))   # px == x+w excluded
        self.assertFalse(assets.point_in_rect(r, (9, 20)))
        self.assertFalse(assets.point_in_rect(r, (10, 19)))
        self.assertFalse(assets.point_in_rect(r, (10, 60)))   # py == y+h excluded
        # signed words: rect x=-5, point -5 inside; 0xFFFB == -5
        self.assertTrue(assets.point_in_rect((-5, 0, 10, 10), (0xFFFB, 0)))
        self.assertFalse(assets.point_in_rect((-5, 0, 10, 10), (5, 0)))


class TestListPool(unittest.TestCase):
    """Slice 87: list-pool helpers FUN_44e708/44e70c/44e670/44e3b0."""

    def test_pool(self):
        self.assertEqual(assets.list_count(7), 7)
        self.assertTrue(assets.list_is_empty(0))
        self.assertFalse(assets.list_is_empty(3))
        self.assertEqual(assets.list_clear_cb(4), 0x44E66C)
        self.assertEqual(assets.list_clear_cb(5), 0x44E66C)
        self.assertEqual(assets.list_clear_cb(3), 0)
        self.assertEqual(assets.list_clear_cb(0), 0)
        self.assertEqual(assets.LIST_NODE_SIZE, 0xC)
        a = assets.list_node_alloc
        self.assertEqual(a(False, False, True), (False, False, False))
        self.assertEqual(a(False, True, False), (False, False, False))
        self.assertEqual(a(True, True, False), (True, True, False))
        self.assertEqual(a(True, False, True), (True, True, False))
        self.assertEqual(a(True, False, False), (False, False, True))
        self.assertEqual(assets.list_clear_final_state(), (0, 0, 0, 1))


class TestListUnlink(unittest.TestCase):
    """Slice 88: node unlink FUN_44e5a4 guards/relink/disposal."""

    def test_unlink(self):
        u = assets.list_unlink
        self.assertEqual(u(0, True, True, 0), (0, False, False, 'none', 0))
        self.assertEqual(u(5, False, False, 0), (0, False, False, 'none', 0))
        self.assertEqual(u(1, False, False, 0), (1, True, True, 'free', -1))
        self.assertEqual(u(3, False, True, 0), (1, True, False, 'free', -1))
        self.assertEqual(u(3, True, False, 0), (1, False, True, 'free', -1))
        self.assertEqual(u(3, True, True, 0), (1, False, False, 'free', -1))
        self.assertEqual(u(3, True, True, 1), (1, False, False, 'pool', -1))
        self.assertEqual(u(3, True, True, 4), (1, False, False, 'skip', -1))
        self.assertEqual(u(3, True, True, 5), (1, False, False, 'pool', -1))


class TestPathfind410a08(unittest.TestCase):
    """Slice 89: pathfind FUN_410a08 outcome stages."""

    def test_stages(self):
        p = assets.pathfind_410a08
        self.assertEqual(p(True, True, False, [], False, False), (1, False, False))
        self.assertEqual(p(True, False, False, [], False, False), (0, True, False))
        self.assertEqual(p(False, True, False, [], False, False), (0, True, False))
        self.assertEqual(p(False, True, True, ['sentinel'], True, True), (0, False, True))
        self.assertEqual(p(False, True, True, ['ok', 'zero'], True, True), (0, False, True))
        self.assertEqual(p(False, True, True, ['ok', 'ok'], True, True), (0, False, True))
        self.assertEqual(p(False, True, True, ['ok', 'ge'], False, True), (0, True, False))
        self.assertEqual(p(False, True, True, ['ok', 'ge'], True, False), (0, True, False))
        self.assertEqual(p(False, True, True, ['ok', 'ge'], True, True), (1, False, True))
        self.assertEqual(p(False, True, True, ['ge'], True, True), (1, False, True))

    def test_frontier_select(self):
        # slice 196: FUN_41099c recursion over
        # (cost, state, visited_a4, children4)
        INF = 0x7FFFFFFF
        leaf = lambda c, v=False: (c, 0, v, (None, None, None, None))
        # single frontier node beats sentinel, becomes best
        n = leaf(5)
        sel, best, marks = assets.frontier_select_41099c(n, INF)
        self.assertEqual((sel, best, marks), (n, 5, ()))
        # cost >= best (signed): rejected, best unchanged
        sel, best, marks = assets.frontier_select_41099c(leaf(5), 5)
        self.assertEqual((sel, best, marks), (None, 5, ()))
        # signed compare: 0xFFFFFFF0 == -16 < 0 selected
        neg = leaf(0xFFFFFFF0)
        sel, best, _m = assets.frontier_select_41099c(neg, 0)
        self.assertEqual((sel, best), (neg, 0xFFFFFFF0))
        # visited_a4: state:=1 mark, no selection, best kept
        vis = leaf(3, v=True)
        sel, best, marks = assets.frontier_select_41099c(vis, INF)
        self.assertEqual((sel, best, marks), (None, INF, (vis,)))
        # expanded root: children in slot order, best threaded,
        # LAST nonzero result wins
        a, b = leaf(10), leaf(5)
        root = (0, 1, False, (a, b, None, None))
        sel, best, _m = assets.frontier_select_41099c(root, INF)
        self.assertEqual((sel, best), (b, 5))
        root2 = (0, 1, False, (b, a, None, None))
        sel, best, _m = assets.frontier_select_41099c(root2, INF)
        self.assertEqual((sel, best), (b, 5))   # a(10) !< best(5)
        # nested expanded child; frontier grandchild found
        inner = (0, 1, False, (leaf(7), None, None, None))
        outer = (0, 1, False, (inner, None, leaf(9), None))
        sel, best, _m = assets.frontier_select_41099c(outer, INF)
        self.assertEqual(best, 7)
        self.assertIsNotNone(sel)
        # 8 child slots (+0x12..+0x2e): frontier in slot 7 found
        deep = leaf(4)
        root8 = (0, 1, False, (None, None, None, None,
                               None, None, None, deep))
        sel, best, _m = assets.frontier_select_41099c(root8, INF)
        self.assertEqual((sel, best), (deep, 4))
        # all-expanded, no children -> None
        sel, best, marks = assets.frontier_select_41099c(
            (0, 1, False, (None, None, None, None)), INF)
        self.assertEqual((sel, best, marks), (None, INF, ()))

    def test_search_node_create(self):
        # slice 197: FUN_410670 alloc/slot/cost/fields
        c = assets.search_node_create_410670
        r = c(False, False, 0, (), 111, 222, 7)
        self.assertEqual(r, {"ok": False, "delay": True})
        # root: parent None -> slot None, cost = cost_add only
        r = c(True, False, 999, (), 111, 222, 7)
        self.assertTrue(r["ok"])
        self.assertIsNone(r["slot"])
        self.assertEqual(r["cost"], 7)
        self.assertEqual(r["fields"]["f06_point"], 111)
        self.assertEqual(r["fields"]["f0a_graph"], 222)
        self.assertEqual(r["fields"]["f04_state"], 0)
        self.assertIsNone(r["fields"]["f0e_parent"])
        # child: first empty slot, cost accumulates (wrap u32)
        r = c(True, True, 0xFFFFFFF0, (9, None, 9), 5, 6, 0x20)
        self.assertEqual(r["slot"], 1)
        self.assertEqual(r["cost"], 0x10)
        # slot 0 empty (pre-loop path @0x4106b8) and slot 7 last
        r = c(True, True, 1, (None, 9, 9, 9, 9, 9, 9, 9), 5, 6, 1)
        self.assertEqual(r["slot"], 0)
        r = c(True, True, 1, (9, 9, 9, 9, 9, 9, 9, None), 5, 6, 1)
        self.assertEqual(r["slot"], 7)
        # all 8 slots full -> orphan (slot None) but ok
        r = c(True, True, 3, (1, 1, 1, 1, 1, 1, 1, 1), 5, 6, 4)
        self.assertTrue(r["ok"])
        self.assertIsNone(r["slot"])
        self.assertEqual(r["cost"], 7)

    def test_search_node_cleanup(self):
        # slice 197: FUN_4106f8 unlink/free decisions
        u = assets.search_node_cleanup_4106f8
        self.assertEqual(u(False, None), {"unlink_slot": None, "freed": True})
        self.assertEqual(u(True, 3), {"unlink_slot": 3, "freed": True})
        self.assertEqual(u(True, None), {"unlink_slot": None, "freed": False})

    def test_point_distances(self):
        # slice 198: FUN_40f850 squared / FUN_40f80c sqrt-trunc,
        # u16 word diffs, 32-bit wrap squares/sum
        d2 = assets.point_words_dist2_40f850
        d1 = assets.point_words_dist_40f80c
        self.assertEqual(d2((0, 0), (3, 4)), 25)
        self.assertEqual(d1((0, 0), (3, 4)), 5)
        self.assertEqual(d1((0, 0), (1, 1)), 1)      # trunc sqrt(2)
        self.assertEqual(d1((0, 0), (2, 3)), 3)      # trunc sqrt(13)=3.6 (round would be 4)
        self.assertEqual(d1((0x10001, 0), (0, 0)), 1)  # u16 mask in dist fn too
        self.assertEqual(d1((5, 5), (5, 5)), 0)
        self.assertEqual(d2((10, 0), (0, 0)), 100)
        # words are u16: 0x10001 masks to 1
        self.assertEqual(d2((0x10001, 0), (0, 0)), 1)
        # wrap: dx=dy=65535 -> sum 0xFFFC0002 (negative i32);
        # dist2 signed negative, dist (fistpll NaN low) 0
        self.assertEqual(d2((0, 0), (0xFFFF, 0xFFFF)), -262142)
        self.assertEqual(d1((0, 0), (0xFFFF, 0xFFFF)), 0)

    def test_expand_child_cost(self):
        # slice 198: (d1+1)*100 + scorer + (d2+1)*100 + 0x28a
        # [+ (d3+1)*100]
        c = assets.pathfind_expand_child_cost
        self.assertEqual(c(4, 0, 9), 500 + 1000 + 0x28A)
        self.assertEqual(c(4, 7, 9), 500 + 7 + 1000 + 0x28A)
        self.assertEqual(c(4, 7, 9, d3=0), 500 + 7 + 1000 + 0x28A + 100)
        self.assertEqual(c(0), 100 + 0 + 100 + 0x28A)

    def test_expand_neighbor_decision(self):
        # slice 199: FUN_410754 per-neighbor decision order
        e = assets.expand_neighbor_decision
        base = dict(nbr=50, node_a0=40, relation_bypass_point=99,
                    relation_ok=True, nbr_list_empty=False,
                    first_visited=False, first_is_target=False,
                    link_point=60, goal_point=70, d1=4, scorer=7,
                    d2=9, d3=1, out_best=0x7FFFFFFF)
        self.assertTrue(assets.expand_start_410754(True))
        self.assertFalse(assets.expand_start_410754(False))
        # parent-point skip wins over everything (@0x4107ae)
        r = e(**{**base, "nbr": 40, "relation_ok": False,
                 "nbr_list_empty": True})
        self.assertEqual((r["action"], r["reason"]), ("skip", "parent_point"))
        # relation skip; bypass point exempts relation (@0x4107b7)
        r = e(**{**base, "relation_ok": False})
        self.assertEqual(r["reason"], "relation")
        r = e(**{**base, "relation_ok": False, "nbr": 99})
        self.assertEqual(r["action"], "child")
        # no edge list, then visited skip (@0x410858/@0x410876)
        r = e(**{**base, "nbr_list_empty": True})
        self.assertEqual(r["reason"], "no_list")
        r = e(**{**base, "first_visited": True})
        self.assertEqual(r["reason"], "visited")
        # plain child: scorer ignored (not target), no d3
        r = e(**base)
        self.assertEqual(r["action"], "child")
        self.assertEqual(r["cost"], 500 + 1000 + 0x28A)
        self.assertFalse(r["goal_update"])
        self.assertEqual(r["new_out_best"], 0x7FFFFFFF)
        # target variant: scorer applies (@0x41088c)
        r = e(**{**base, "first_is_target": True})
        self.assertEqual(r["cost"], 500 + 7 + 1000 + 0x28A)
        # link==goal: d3 term + goal update (@0x410904/410963)
        r = e(**{**base, "first_is_target": True, "link_point": 70})
        self.assertEqual(r["cost"], 500 + 7 + 1000 + 0x28A + 200)
        self.assertTrue(r["goal_update"])
        self.assertEqual(r["new_out_best"], r["cost"])
        # goal update requires signed cost < out_best
        r = e(**{**base, "link_point": 70, "out_best": 100})
        self.assertFalse(r["goal_update"])
        self.assertEqual(r["new_out_best"], 100)
        # signedness discriminator: wrapped cost 3000001950 is
        # negative as i32 (-1294965346 < 100) -> updates; an
        # unsigned compare would not (jge @0x410963 is signed)
        r = e(**{**base, "link_point": 70, "d1": 30000000,
                 "out_best": 100})
        self.assertEqual(r["cost"], 3000001950)
        self.assertTrue(r["goal_update"])
        self.assertEqual(r["new_out_best"], 3000001950)

    def test_unit_list_queries(self):
        # slice 200: [0x464484] master-list walk decisions
        f = assets.find_unit_40fc90
        self.assertIsNone(f([]))
        self.assertIsNone(f([(True, False), (False, True)]))
        self.assertEqual(f([(True, False), (True, True), (True, True)]), 1)
        # collect: pass1 (aa==0,a8!=0,ok1) writes value28
        c = assets.collect_unit_40fcd8
        U = [(1, 1, True, True, 10), (0, 1, True, True, 20),
             (0, 0, True, True, 30)]
        self.assertEqual(c(U), (1, 20))
        # pass1 exhausted -> pass2 (not(aa==0,a8!=0), ok2), out 0:
        # unit0 aa!=0 qualifies before unit2
        U2 = [(1, 1, False, True, 10), (0, 1, False, False, 20),
              (0, 0, False, True, 30)]
        self.assertEqual(c(U2), (0, 0))
        self.assertEqual(c([(0, 1, False, False, 5)]), (None, 0))
        self.assertEqual(c([]), (None, 0))
        # count signed 9a >= query (@0x411806 jg-skip)
        self.assertEqual(assets.count_units_state9a_ge([], 3), 0)
        self.assertEqual(
            assets.count_units_state9a_ge([1, 3, 5, 0xFFFFFFFF], 3), 2)
        self.assertEqual(
            assets.count_units_state9a_ge([0xFFFFFFFF], 0), 0)  # -1 < 0
        # 9e positive selection (@0x4117d2 jle-skip)
        self.assertEqual(
            assets.units_state9e_positive([0, 5, 0xFFFFFFFF, 2]), [1, 3])
        # a2 clear set (word != 0, u16 masked)
        self.assertEqual(assets.clear_a2_indices([0, 1, 0x10000, 7]),
                         [1, 3])

    def test_rect_contains_44b1f8(self):
        # slice 201: [x0,x0+w) x [y0,y0+h), s16 compares
        r = assets.rect_contains_44b1f8
        rect = (10, 20, 30, 40)
        self.assertTrue(r(rect, (10, 20)))       # min corner in
        self.assertTrue(r(rect, (39, 59)))
        self.assertFalse(r(rect, (40, 20)))      # x0+w excluded
        self.assertFalse(r(rect, (9, 20)))
        self.assertFalse(r(rect, (10, 60)))      # y0+h excluded
        self.assertFalse(r(rect, (10, 19)))
        # negative-origin rect stored as u16 words (-16,0,32,10)
        nrect = (0xFFF0, 0, 32, 10)
        self.assertTrue(r(nrect, (0xFFF5, 5)))   # -11 in [-16,16)
        self.assertFalse(r(nrect, (0x0010, 5)))  # 16 == -16+32 excluded
        self.assertFalse(r(nrect, (0x8000, 5)))  # -32768 < -16
        # signed-16 lower-bound discriminators: s16(0x8005)=-32763
        # < 10 rejects (unsigned-lower mutant would accept)
        self.assertFalse(r(rect, (0x8005, 20)))
        self.assertFalse(r(rect, (15, 0x8005)))
        # positive point inside negative-origin rect (raw-int
        # mutant compares 5 < 0xFFF0 and rejects)
        self.assertTrue(r(nrect, (5, 5)))
        self.assertTrue(r((0, 0xFFF0, 30, 32), (5, 5)))
        # zero-size rect contains nothing
        self.assertFalse(r((5, 5, 0, 10), (5, 5)))
        # unit query short-circuit seams (@0x40fbf1)
        self.assertFalse(assets.unit_query_40fbe0(False, True))
        self.assertFalse(assets.unit_query_40fbe0(True, False))
        self.assertTrue(assets.unit_query_40fbe0(True, True))

    def test_polygon_contains_4520b8(self):
        # slice 202: FUN_4520b8 transliteration vs shipped
        # float point_in_polygon divergence cases
        p = assets.polygon_contains_4520b8
        sq = [(0, 0), (10, 0), (10, 10), (0, 10)]
        self.assertTrue(p(sq, (5, 5)))
        self.assertFalse(p(sq, (15, 5)))
        self.assertFalse(p(sq, (10, 10)))   # vertex: gate blocks
        self.assertTrue(p(sq, (0, 5)))      # left edge inside
        self.assertFalse(p(sq, (10, 5)))    # right edge outside
        self.assertEqual(p([], (0, 0)), False)
        self.assertEqual(p([(3, 3)], (3, 3)), False)
        # truncating idiv vs float: binary thresh=5 (not >px=5)
        # on edge (5,0)->(6,3); other edge counts -> True.
        # float point_in_polygon toggles twice -> False.
        tri = [(5, 0), (6, 3), (9, 0)]
        self.assertTrue(p(tri, (5, 1)))
        self.assertFalse(assets.point_in_polygon((5, 1), tri))
        # X2==PV gate (@0x452148): edge (0,0)->(10,10) proceeds
        # ((0<10)==(10>next.second=0)) and counts; edge
        # (10,10)->(10,0) counts too -> 2 -> False (kills the
        # re-inverted gate; gate-removal coincides here)
        # gate-REMOVAL discriminator: edge (0,0)->(10,10) at
        # PV=10 is gate-blocked ((0<10)!=(10>20)) so only the
        # (10,10)->(0,20) edge counts -> True; removal -> False
        self.assertTrue(p([(0, 0), (10, 10), (0, 20)], (0, 10)))
        tri2 = [(0, 0), (10, 10), (10, 0)]
        self.assertFalse(p(tri2, (5, 10)))
        # inclusive-min straddle (X1==PV computes, @0x45213b jl
        # not taken): edge (6,5)->(0,10) at PV=5 counts -> True;
        # exclusive-min mutant (min<PV) excludes it -> False
        self.assertTrue(p([(6, 5), (0, 10), (0, 5)], (3, 5)))

    def test_graph_node_build_4036e0(self):
        # slice 203: FUN_4036e0 field-copy map + dispatch seams
        b = assets.graph_node_build_4036e0
        args = list(range(101, 116))
        self.assertEqual(b(False, True, True, 7, 8, args),
                         {"result": 0, "delay": True})
        self.assertEqual(b(True, False, True, 7, 8, args)["result"], 0)
        self.assertEqual(b(True, True, False, 7, 8, args)["result"], 0)
        r = b(True, True, True, 7, 8, args)
        self.assertEqual(r["result"], "node")
        f = r["fields"]
        self.assertEqual(f["f00"], 7)
        self.assertEqual(f["f44"], 8)
        self.assertEqual(f["f48"], 101)   # arg1
        self.assertEqual(f["f64"], 108)   # arg8
        self.assertEqual(f["f68"], 109)   # arg9 relation fn
        self.assertEqual(f["f70"], 110)   # arg10 scorer fn
        self.assertEqual(f["f6c"], 111)   # arg11
        self.assertEqual(f["f74"], 112)   # arg12
        self.assertEqual(f["f1c_word"], 113 & 0xFFFF)
        self.assertEqual(f["f42_word"], 115 & 0xFFFF)
        self.assertEqual(f["f78_magic"], 0xE817)
        self.assertEqual(f["f1e"], 0)
        # short stack_args zero-padded
        r = b(True, True, True, 0, 0, [42])
        self.assertEqual(r["fields"]["f48"], 42)
        self.assertEqual(r["fields"]["f68"], 0)
        # dispatch consumption seams (@0x4107ca test %ax)
        self.assertTrue(assets.relation_403a4c_result(1))
        self.assertTrue(assets.relation_403a4c_result(0x10001))
        self.assertFalse(assets.relation_403a4c_result(0x10000))
        self.assertEqual(assets.scorer_403a54_result(0xFFFFFFFF),
                         0xFFFFFFFF)

    def test_relation_scorer_412254(self):
        # slice 204: FUN_403e20 relation + FUN_41225c scorer
        r = assets.relation_412254
        base = dict(word22=0, f3a_nonzero=False, pred_416cd4_ax=0,
                    f3e=0, pred_416734_nonzero=False, kind_a=0,
                    kind_b=0)
        self.assertTrue(r(**base))                       # f3e==0 -> 1
        self.assertFalse(r(**{**base, "word22": 1}))     # gate1
        self.assertTrue(r(**{**base, "word22": 0x10000}))  # 16-bit test
        # f3a branch: 416cd4 ax==0 -> False even if f3e==0
        self.assertFalse(r(**{**base, "f3a_nonzero": True}))
        self.assertTrue(r(**{**base, "f3a_nonzero": True,
                             "pred_416cd4_ax": 0x10001}))
        # 416734 zero -> False; kind compares by f3e<0x17 unsigned
        self.assertFalse(r(**{**base, "f3e": 5}))
        kw = dict(base, f3e=5, pred_416734_nonzero=True)
        self.assertTrue(r(**{**kw, "kind_a": 5}))
        self.assertFalse(r(**{**kw, "kind_a": 6, "kind_b": 5}))
        kwb = dict(base, f3e=0x17, pred_416734_nonzero=True)
        self.assertTrue(r(**{**kwb, "kind_b": 0x17, "kind_a": 0x17}))
        self.assertFalse(r(**{**kwb, "kind_a": 0x17, "kind_b": 1}))
        # f3e full-dword equality: kind word never equals >0xffff
        self.assertFalse(r(**{**base, "f3e": 0x10005,
                              "pred_416734_nonzero": True,
                              "kind_b": 5}))
        # scorer: 200 * dword[subobj+0x10], null obj -> 0
        s = assets.scorer_41225c
        self.assertEqual(s(False, 7), 0)
        self.assertEqual(s(True, 0), 0)
        self.assertEqual(s(True, 3), 600)
        self.assertEqual(s(True, 0xFFFFFFFF), (200 * 0xFFFFFFFF) & 0xFFFFFFFF)
        # caller marshalling -> builder relation/scorer fields
        call = assets.graph_node_caller_411cd8_args(0x1234, 0x1ABCD)
        self.assertEqual(call["alloc_size"], 0x1A)
        self.assertEqual(call["arg_ecx"], 0x411D64)
        self.assertEqual(call["stack_args"][12], 3)
        self.assertEqual(call["stack_args"][13], 0x1234)
        self.assertEqual(call["stack_args"][14], 0xABCD)
        built = assets.graph_node_build_4036e0(
            True, True, True, 0, call["arg_ecx"], call["stack_args"])
        self.assertEqual(built["fields"]["f68"], 0x412254)
        self.assertEqual(built["fields"]["f70"], 0x41225C)

    def test_graph_node_callers_205(self):
        # slice 205: other FUN_4036e0 callers 0x4130e8 / 0x43f7f4
        c2 = assets.graph_node_caller_4130e8_args(0x1111, 0x22222)
        self.assertEqual(c2["alloc_size"], 0x48)
        self.assertEqual(c2["arg_ecx"], 0x413190)
        self.assertEqual(c2["stack_args"][12], 2)
        self.assertEqual(c2["stack_args"][13], 0x1111)
        self.assertEqual(c2["stack_args"][14], 0x2222)
        b2 = assets.graph_node_build_4036e0(
            True, True, True, 0, c2["arg_ecx"], c2["stack_args"])
        self.assertEqual(b2["fields"]["f68"], 0x4137B4)  # relation
        self.assertEqual(b2["fields"]["f70"], 0x4137D4)  # scorer
        self.assertEqual(b2["fields"]["f1c_word"], 2)
        c3 = assets.graph_node_caller_43f7f4_args()
        self.assertEqual(c3["alloc_size"], 8)
        self.assertEqual(c3["arg_ecx"], 0x43F8E4)
        self.assertEqual(c3["stack_args"][13:], [0, 0])
        b3 = assets.graph_node_build_4036e0(
            True, True, True, 0, c3["arg_ecx"], c3["stack_args"])
        self.assertEqual(b3["fields"]["f68"], 0x43F9C8)  # relation
        self.assertEqual(b3["fields"]["f70"], 0x43F9C0)  # scorer
        self.assertEqual(b3["fields"]["f1c_word"], 3)
        self.assertEqual(b3["fields"]["f42_word"], 0)

    def test_class23_relation_scorer(self):
        # slice 206: class2 relation==class1 body; class2 scorer
        # loop+bonus JT; class3 constant pair
        base = dict(word22=0, f3a_nonzero=False, pred_416cd4_ax=0,
                    f3e=0, pred_416734_nonzero=False, kind_a=0,
                    kind_b=0)
        for kw in (base, {**base, "word22": 3},
                   {**base, "f3e": 9, "pred_416734_nonzero": True,
                    "kind_b": 9}):
            self.assertEqual(assets.relation_4137b4(**kw),
                             assets.relation_412254(**kw))
        s = assets.scorer_4137d4
        self.assertEqual(s([], 0), 0)
        self.assertEqual(s([], 1), 1000)
        self.assertEqual(s([], 2), 0)
        self.assertEqual(s([], 3), 500)
        self.assertEqual(s([], 4), 100)
        self.assertEqual(s([], 5), 100)
        self.assertEqual(s([], 6), 0)          # kind>5: no bonus
        self.assertEqual(s([], 0xFFFFFFFF), 0)  # unsigned ja
        # one item: 200+6*|10-4| = 236; next present: +200+6*|1-4|=218
        self.assertEqual(s([(10, 4, None)], 0), 236)
        self.assertEqual(s([(10, 4, 1)], 0), 236 + 218)
        self.assertEqual(s([(4, 4, 4)], 1), 400 + 1000)
        # INT_MIN abs wraps (cltd idiom keeps INT_MIN)
        self.assertEqual(s([(0, 0x80000000, None)], 0),
                         (200 + 6 * (-2147483648)) & 0xFFFFFFFF)
        # wrap discriminator (INT_MIN pin above is degenerate:
        # 6*2**31 == 0 mod 2**32): d=_s32(0-0xFFFFFFFF)=1 -> 206;
        # unbounded abs() mutant gives 194
        self.assertEqual(s([(0, 0xFFFFFFFF, None)], 0), 206)
        self.assertEqual(assets._abs_wrap32(0x80000000), -2147483648)
        self.assertEqual(assets._abs_wrap32(0xFFFFFFFF), 1)
        # class 3 constants
        self.assertTrue(assets.relation_43f9c8())
        self.assertEqual(assets.scorer_43f9c0(), 0)

    def test_kind_getters_207(self):
        # slice 207: FUN_416cd4 mask test + kind getters
        m = assets.kind_mask_416cd4
        self.assertTrue(m(0b101, 0b010, 0b111, 0b100))
        # f_ce/f_d2 role discriminators (swap mutant kills):
        # (0|100)&111&100 == 100 True; (100|100)&0&100 == 0 False
        self.assertTrue(m(0, 0b100, 0b111, 0b100))
        self.assertFalse(m(0b100, 0b100, 0, 0b100))
        self.assertFalse(m(0b101, 0b010, 0b111, 0b1000))
        self.assertTrue(m(0, 0, 0xFFFFFFFF, 0))     # mask 0 trivially
        self.assertTrue(m(0x80000000, 0, 0xFFFFFFFF, 0x80000000))
        self.assertFalse(m(0x80000000, 0, 0x7FFFFFFF, 0x80000000))
        self.assertEqual(assets.kind_416734(0xDEADBEEF), 0xDEADBEEF)
        self.assertEqual(assets.kind_416734(0), 0)
        self.assertEqual(assets.kind_a_41cc10(0x12345), 0x2345)
        self.assertEqual(assets.kind_b_41cc90(0x1FFFF), 0xFFFF)
        # composition: relation f3e=5 via 416734 nonzero + kind_a
        rel = assets.relation_412254(
            0, False, 0, 5,
            assets.kind_416734(9) != 0,
            assets.kind_a_41cc10(5), assets.kind_b_41cc90(9))
        self.assertTrue(rel)
        rel = assets.relation_412254(
            0, False, 0, 0x20,
            assets.kind_416734(9) != 0,
            assets.kind_a_41cc10(0x20), assets.kind_b_41cc90(0x20))
        self.assertTrue(rel)   # f3e>=0x17 -> kind_b path

    def test_field_population_208(self):
        # slice 208: clone copies, spawn mask transfer, d6 setter
        src = {0x1EE: 11, 0x1E2: 22, 0x1E6: 33, 0x1EA: 44,
               0x1F2: 55, 0xCE: 66, 0xD2: 77, 0x98: 99}
        dst = assets.unit_clone_fields_41a820(src)
        self.assertEqual(dst, {0x1EE: 11, 0x1E2: 22, 0x1E6: 33,
                               0x1EA: 44, 0x1F2: 55, 0xCE: 66, 0xD2: 77})
        self.assertNotIn(0x98, dst)   # not in clone copy list
        self.assertEqual(assets.unit_clone_fields_41a820({})[0xCE], 0)
        self.assertEqual(assets.spawn_mask_fields_43d995(0xAAAA, 0xBBBB),
                         {"f_ce": 0xAAAA, "f_d2": 0xBBBB})
        self.assertEqual(assets.kind_set_416a38(0x1DEADBEEF), 0xDEADBEEF)
        # composed: spawn masks feed kind_mask_416cd4 gate
        mf = assets.spawn_mask_fields_43d995(0b100, 0b111)
        self.assertTrue(assets.kind_mask_416cd4(
            mf["f_ce"], 0, mf["f_d2"], 0b100))

    def test_d6_and_reshuffle_209(self):
        # slice 209: +0xd6 clear-on-check + FUN_445a70 reshuffle
        c = assets.d6_after_check_41ca94
        self.assertEqual(c(0x1234, True), 0x1234)
        self.assertEqual(c(0x1234, False), 0)
        self.assertEqual(c(0, True), 0)
        self.assertEqual(c(0, False), 0)
        self.assertEqual(c(0x1DEADBEEF, True), 0xDEADBEEF)
        fields = {0xA2: 1, 0xA6: 2, 0xAA: 3, 0xB6: 4, 0xBA: 5,
                  0xAE: 6, 0x6C: 0xABCDE}
        out = assets.sprt_register_reshuffle_445a70(fields, 0xEE, 0xDD,
                                                    True)
        self.assertEqual(out, {0xD0: 1, 0xEA: 0xEE, 0xD2: 1, 0xD6: 2,
                               0xDA: 3, 0xDE: 4, 0xE2: 5, 0xE6: 6,
                               0xEE: 0xDD, 0xF2: 0xBCDE})
        self.assertEqual(assets.sprt_register_reshuffle_445a70(
            fields, 0xEE, 0xDD, False), {})
        # sources distinct from dests: reads are pre-write values
        self.assertEqual(assets.sprt_register_reshuffle_445a70(
            {}, 0, 0, True)[0xD6], 0)

    def test_check_41ca94(self):
        # slice 210: FUN_41ca94 nonzero decision + d6 compose
        c = assets.check_41ca94_nonzero
        self.assertFalse(c(False, True))
        self.assertFalse(c(False, False))
        self.assertTrue(c(False, False, delay_ret_nonzero=True))
        self.assertTrue(c(True, True))
        self.assertFalse(c(True, False))
        # deep path (gate2 fail) returns 0 -> d6 cleared
        self.assertEqual(assets.d6_after_check_41ca94(
            0x777, c(True, False)), 0)
        self.assertEqual(assets.d6_after_check_41ca94(
            0x777, c(True, True)), 0x777)

    def test_gates_40fd70_41c91c(self):
        # slice 211: gate dispatch + mode1 helper + gate2
        d = assets.gate1_dispatch_40fd70
        self.assertEqual(d(1), 1)
        self.assertEqual(d(2), 2)      # checker FUN_41ca94 mode
        self.assertEqual(d(0), 2)
        self.assertEqual(d(0x100000001), 2)
        g1 = assets.gate1_mode1_40fda4
        self.assertTrue(g1(False, False, False))    # flags 0 -> 1
        self.assertFalse(g1(True, False, True))     # 404e5c==0 -> 0
        self.assertFalse(g1(True, True, False))     # word==0 -> 0
        self.assertTrue(g1(True, True, True))
        g2 = assets.gate2_41c91c
        self.assertFalse(g2(False, True))
        self.assertFalse(g2(True, False))
        self.assertTrue(g2(True, True))
        self.assertFalse(g2(False, False))
        # composition into checker nonzero (slice 210 seams)
        self.assertTrue(assets.check_41ca94_nonzero(
            g1(True, True, True), g2(True, True)))

    def test_deep_scan_40fee4(self):
        # slice 212: FUN_40fee4 scan skeleton decisions
        s = assets.deep_scan_40fee4
        never = lambda e, which: False
        okpack = lambda i: True
        # pack fail exits 0 before any probe
        self.assertEqual(s(5, 0, 3, 0, 3, 9,
                           lambda i: False, never), 0)
        # counter 0 -> decrement wraps to -1 -> exit 0
        self.assertEqual(s(0, 0, 3, 0, 3, 9, okpack, never), 0)
        # inner1 second probe hits at ebp=2
        self.assertEqual(s(5, 0, 3, 0, 3, 9, okpack,
                           lambda e, w: w == 2 and e == 2), 1)
        # inner1 exhausted, word16<=2 -> outer repeats until
        # counter runs out (counter=2: two outers then exit)
        self.assertEqual(s(2, 0, 2, 0, 2, 2, okpack, never), 0)
        # inner2 first probe hits (word16>2)
        self.assertEqual(s(5, 0, 1, 10, 13, 9, okpack,
                           lambda e, w: w == 3 and e == 12), 1)
        # inner2 second probe hits
        self.assertEqual(s(5, 0, 1, 10, 13, 9, okpack,
                           lambda e, w: w == 4 and e == 10), 1)
        # word16<=2 skips inner2 entirely (mutant (b) kill):
        # inner2 probe would hit, shipped never probes w>=3
        seen2 = []
        def rec2(e, w):
            seen2.append((e, w))
            return w == 3
        self.assertEqual(s(1, 0, 1, 10, 13, 2, okpack, rec2), 0)
        self.assertTrue(all(w < 3 for _e, w in seen2))
        # pack_check runs BEFORE counter decrement (mutant (c)):
        # counter=0 + pack False still calls pack once
        calls = []
        def packrec(i):
            calls.append(i)
            return False
        self.assertEqual(s(0, 0, 3, 0, 3, 9, packrec, never), 0)
        self.assertEqual(calls, [0])
        # probe call order recorded: inner1 (1,2) per ebp
        seen = []
        def rec(e, w):
            seen.append((e, w))
            return False
        s(1, 0, 2, 5, 6, 9, okpack, rec)
        self.assertEqual(seen, [(0, 1), (0, 2), (1, 1), (1, 2),
                                (5, 3), (5, 4)])

    def test_cell_predicate_4100a8(self):
        # slice 213: flag-byte veto, then 40fbc0 query gate
        p = assets.cell_predicate_4100a8
        self.assertTrue(p(0, 0xFF, True))
        self.assertFalse(p(0x10, 0xFF, True))   # shared bit vetoes
        self.assertTrue(p(0x10, 0xEF, True))    # 0x10 & 0xEF == 0
        self.assertFalse(p(0, 0, False))        # query fail -> 0
        self.assertTrue(p(0xFF00, 0xFF, True))  # byte mask: 0
        # both-operand byte masking (full-word mutant dies):
        # overlap lives only above bit8 -> no veto
        self.assertTrue(p(0x100, 0x100, True))
        self.assertTrue(p(0xFF00, 0xFF00, True))
        self.assertFalse(p(1, 0x101, True))     # flags low byte 1

    def test_grid_flags_404d38(self):
        # slice 214: grid flag read/clear/fill index math
        grid = bytearray(64)
        grid[2 * 8 + 3] = 0xAB
        self.assertEqual(assets.grid_flag_404d38(3, 2, 8, grid), 0xAB)
        self.assertEqual(assets.grid_flag_404d38(0x10003, 2, 8, grid),
                         0xAB)   # x masked to u16
        assets.grid_clear_bits_404d68(3, 2, 8, grid, 0x0F)
        self.assertEqual(grid[2 * 8 + 3], 0xA0)
        # fill: rect (1,1,w=2,h=2) stride 8: rows 1,2; exactly
        # w=2 cols (pre-test dec loop enters at @0x404dd9)
        g2 = bytearray(64)
        assets.grid_fill_rect_404d9c((1, 1, 2, 2), 0x05, 8, g2)
        for yy in (1, 2):
            for xx in (1, 2):
                self.assertEqual(g2[yy * 8 + xx], 0x05)
        self.assertEqual(g2[1 * 8 + 3], 0)   # beyond w cols
        self.assertEqual(g2[3 * 8 + 1], 0)   # beyond h rows
        # w=0 writes nothing (pre-test dec to -1 exits)
        g0 = bytearray(64)
        assets.grid_fill_rect_404d9c((1, 1, 0, 2), 0xFF, 8, g0)
        self.assertEqual(bytes(g0), bytes(64))
        # unsigned-y index pin: y=0xFFFF is 65535, not -1
        big = bytearray(70000)
        big[0xFFFF + 3] = 0x5A
        self.assertEqual(assets.grid_flag_404d38(3, 0xFFFF, 1, big),
                         0x5A)
        # signed x0 fill: x0=0xFFF0=-16 -> row2 idx 16-16=0, w=1
        g4 = bytearray(64)
        assets.grid_fill_rect_404d9c((0xFFF0, 2, 1, 1), 0xFF, 8, g4)
        self.assertEqual(g4[0], 0xFF)
        self.assertEqual(g4[1], 0)
        # h=0 writes nothing; negative w raises (binary hangs)
        g3 = bytearray(64)
        assets.grid_fill_rect_404d9c((0, 0, 3, 0), 0xFF, 8, g3)
        self.assertEqual(bytes(g3), bytes(64))
        with self.assertRaises(ValueError):
            assets.grid_fill_rect_404d9c((0, 0, 0xFFFF, 1), 1, 8, g3)

    def test_rect_geom_44b420(self):
        # slice 215: within / inflate / overlap geometry
        w = assets.rect_within_44b420
        self.assertTrue(w((10, 10, 5, 5), (0, 0, 100, 100)))
        self.assertTrue(w((0, 0, 100, 100), (0, 0, 100, 100)))
        self.assertFalse(w((0, 0, 101, 100), (0, 0, 100, 100)))
        self.assertFalse(w((0, 0, 5, 5), (1, 0, 100, 100)))
        self.assertFalse(w((0xFFF0, 0, 5, 5), (0, 0, 100, 100)))
        inf = assets.rect_inflate_44b108
        self.assertEqual(inf((10, 10, 20, 30), 1, 2), (11, 12, 18, 26))
        self.assertEqual(inf((10, 10, 20, 30), -1, -1), (9, 9, 22, 32))
        self.assertEqual(inf((0, 0, 1, 0), 0xFFFF, 0), (0xFFFF, 0, 3, 0))
        ov = assets.rects_overlap_44b2bc
        self.assertTrue(ov((0, 0, 10, 10), (5, 5, 10, 10)))
        self.assertTrue(ov((0, 0, 10, 10), (9, 9, 10, 10)))  # touch @9
        self.assertFalse(ov((0, 0, 10, 10), (10, 0, 10, 10)))
        self.assertFalse(ov((0, 0, 10, 10), (0, 10, 10, 10)))
        self.assertFalse(ov((0, 0, 0, 10), (0, 0, 10, 10)))  # zero w
        self.assertFalse(ov((0, 0, 10, 10), (0, 0, 10, 0)))  # zero h
        self.assertTrue(ov((0xFFFE, 0, 10, 10), (0, 0, 10, 10)))

    def test_rect_union_44b13c(self):
        # slice 216: empty-src/dst rules + union edges
        u = assets.rect_union_44b13c
        self.assertEqual(u((1, 2, 3, 4), (9, 9, 0, 0)), (1, 2, 3, 4))
        self.assertEqual(u((1, 2, 0, 0), (9, 9, 3, 4)), (9, 9, 3, 4))
        self.assertEqual(u((0, 0, 10, 10), (5, 5, 10, 10)),
                         (0, 0, 15, 15))
        self.assertEqual(u((5, 5, 10, 10), (0, 0, 10, 10)),
                         (0, 0, 15, 15))
        # equal origins: jle picks SRC edges (20 wide bottom 5)
        self.assertEqual(u((0, 0, 10, 10), (0, 0, 20, 5)),
                         (0, 0, 20, 5))
        # negative coords: dst (-10,-5,10,5), src (-5,0,10,10)
        # -> origin (-10,-5), right 5, bottom 10 -> (…,15,15)
        self.assertEqual(u((0xFFF6, 0xFFFB, 10, 5), (0xFFFB, 0, 10, 10)),
                         (0xFFF6, 0xFFFB, 15, 15))
        # dst only w=0 (h nonzero) is NOT empty: union proceeds
        self.assertEqual(u((0, 0, 0, 10), (20, 20, 5, 5)),
                         (0, 0, 25, 25))
        # src empty requires BOTH words zero (mutant (c) kill):
        # src w=0 only / h=0 only still union; both-empty keeps dst
        self.assertEqual(u((1, 2, 3, 4), (20, 20, 0, 5)), (1, 2, 19, 23))
        self.assertEqual(u((1, 2, 3, 4), (20, 20, 5, 0)), (1, 2, 24, 18))
        self.assertEqual(u((1, 2, 0, 0), (9, 9, 0, 0)), (1, 2, 0, 0))

    def test_grid_alloc_40487f(self):
        # slice 217: alloc size math + base store + teardown
        g = assets.grid_alloc_40487f
        self.assertEqual(g(172, 86, 0x1000),
                         {"alloc_size": 172 * 86, "base": 0x1000,
                          "success": True})
        self.assertEqual(g(0x1FFFF, 2, 0)["alloc_size"], 0x1FFFE)
        self.assertFalse(g(10, 10, 0)["success"])
        self.assertEqual(g(10, 10, 0)["base"], 0)
        big = g(0xFFFF, 0xFFFF, 1)
        self.assertEqual(big["alloc_size"],
                         (0xFFFF * 0xFFFF) & 0xFFFFFFFF)
        self.assertEqual(assets.grid_teardown_404a5b(),
                         {0x46434C: 0, 0x45E240: 0})

    def test_maphdr_4046ad(self):
        # slice 218: mapd header validation + snapshot write
        c = assets.maphdr_check_4046ad
        self.assertEqual(c(100, 50, 50), "ok")
        self.assertEqual(c(100, 50, 51), "fail1")
        self.assertEqual(c(100, 0x32, 0x10032), "fail1")  # full-dword cmp
        self.assertEqual(c(0, 50, 51), "fail1")   # order: word2 first
        self.assertEqual(c(0, 50, 50), "fail9")
        self.assertEqual(c(0x10064, 50, 50), "ok")  # &0xffff = 0x64
        self.assertEqual(assets.maphdr_snapshot_write(0x12345, 0xBEEF),
                         {0: 0x2345, 2: 0xBEEF})

    def test_snapshot_443174(self):
        # slice 219: cbmp node head words + 8-byte snapshot copy
        # + composed maphdr floor-dims overwrite
        head = assets.cbmp_node_head_words_440dcc
        self.assertEqual(head(2752, 1472), (0, 0, 2752, 1472))
        self.assertEqual(head(1472, 2752), (0, 0, 1472, 2752))
        self.assertEqual(head(0x10ABC, 0xFFFF), (0, 0, 0x0ABC, 0xFFFF))
        snap = assets.snapshot_words_443174
        self.assertEqual(snap((0, 0, 2752, 1472)), (0, 0, 2752, 1472))
        self.assertEqual(snap((0x1FFFF, 2, 3, 4)), (0xFFFF, 2, 3, 4))
        dims = assets.maphdr_floor_dims_4045f4
        self.assertEqual(dims(2752, 1472), {0: 2752, 2: 1472})
        self.assertEqual(dims(1472, 2752), {0: 1472, 2: 2752})

    def test_find_outs_44334c(self):
        # slice 220: find struct size/out1/out2/flagword seams
        sz = assets.find_struct_size_44334c
        self.assertEqual(sz(1476), 1472)   # rmsk Map1 entry size
        self.assertEqual(sz(300), 296)     # mapd payload len
        self.assertEqual(sz(4), 0)
        self.assertEqual(sz(2), 0xFFFFFFFE)  # u32 wrap
        self.assertEqual(assets.find_out1_ptr_443515(0x1000), 0x1004)
        self.assertEqual(assets.find_out1_ptr_443515(0xFFFFFFFE), 2)
        self.assertEqual(assets.find_out2_size_443515(1476), 1472)
        fw = assets.find_struct_flagword_44334c
        self.assertEqual(fw(0x02FF), 3)
        self.assertEqual(fw(0x0100), 0)
        self.assertEqual(fw(2), 2)
        exp = assets.loader_expected_word2_4045f4
        self.assertEqual(exp(1476), 1472)
        self.assertEqual(
            assets.maphdr_check_4046ad(2752, 1472, exp(1476)), "ok")
        self.assertEqual(
            assets.maphdr_check_4046ad(2752, 1472, exp(1480)), "fail1")

    def test_grid_rect_bitmap_4052c8(self):
        # slice 221: pixel->grid rect ([0x464460] writer) + bitmap
        gr = assets.grid_rect_from_pixel_rect_4052c8
        self.assertEqual(gr((160, 80, 32, 16)), (10, 10, 2, 2))
        self.assertEqual(gr((0, 0, 1, 1)), (0, 0, 1, 1))
        # trunc-toward-zero (not floor): -17/16=-1, -9/8=-1
        self.assertEqual(gr((0xFFEF, 0xFFF7, 16, 8)),
                         (0xFFFF, 0xFFFF, 2, 2))
        grid = bytearray(64)
        grid[1 * 8 + 1] = 0x05
        grid[1 * 8 + 2] = 0x02
        grid[2 * 8 + 2] = 0x01
        bm = assets.rect_flag_bitmap_404e5c
        self.assertEqual(bm((1, 1, 2, 2), 0x01, grid, 8),
                         bytes([0xFF, 0x00, 0x00, 0xFF]))
        self.assertEqual(bm((1, 1, 2, 2), 0x02, grid, 8),
                         bytes([0x00, 0xFF, 0x00, 0x00]))
        self.assertEqual(bm((1, 1, 2, 0), 0xFF, grid, 8), b"")
        with self.assertRaises(ValueError):
            bm((1, 1, 0xFFFF, 1), 0xFF, grid, 8)
        # composed: pixel rect (16,8,16,8) -> grid (1,1,1,1)
        self.assertEqual(
            assets.static_rect_bitmap_404e5c((16, 8, 16, 8), 1,
                                             grid, 8), b"\xff")

    def test_scan_rects_40fee4(self):
        # slice 222: scan bounds/cell rects + probe bytes
        self.assertEqual(assets.scan_bounds_rect_40fee4(172, 184),
                         (0, 0, 172, 184))
        self.assertEqual(assets.scan_bounds_rect_40fee4(184, 172),
                         (0, 0, 184, 172))
        self.assertEqual(assets.scan_cell_rect_40fee4(10, 20),
                         (10, 20, 1, 1))
        self.assertEqual(assets.scan_cell_rect_40fee4(0xFFF6, 0xFFFB),
                         (0xFFF6, 0xFFFB, 1, 1))
        pb = assets.scan_probe_bytes_40fee4
        self.assertEqual(pb(0x5A), (0x5A, 0x5A, 0x5A, 0x5A, 0x5A))
        self.assertEqual(pb(0x15A), (0x5A, 0x5A, 0x5A, 0x5A, 0x5A))
        self.assertEqual(pb(0), (0, 0, 0, 0, 0))
        # within: unit px rect (0,0,16,8) contains cell (10,20)?
        # a within d: a=(0,0,16,8) vs d=(10,20,1,1) -> False
        self.assertFalse(
            assets.scan_cell_within_40fee4((0, 0, 16, 8), 10, 20))
        self.assertTrue(
            assets.scan_cell_within_40fee4((10, 20, 1, 1), 10, 20))
        # arg-order discriminator: unit larger than cell at same
        # origin -> correct False, reversed-args True
        self.assertFalse(
            assets.scan_cell_within_40fee4((10, 20, 5, 5), 10, 20))

    def test_gate1_caller_bytes_40fd70(self):
        # slice 223: caller-byte census + entry byte masking
        cb = assets.gate1_caller_byte_40fd70
        self.assertEqual(cb(0x1D), 0x1D)
        self.assertEqual(cb(0x5D), 0x5D)
        self.assertEqual(cb(0x11D), 0x1D)
        self.assertEqual(cb(0xFFFFFF5F), 0x5F)
        site = assets.gate1_site_byte_40fd70
        self.assertEqual(site(0x41CAB1), 0x5D)   # checker site
        self.assertEqual(site(0x40C349), 0x5F)
        self.assertEqual(site(0x42350C), 0x09)
        self.assertEqual(site(0x40A476), 0x1D)
        self.assertEqual(site(0x423EEA), 0x1D)   # R1-proved site
        self.assertEqual(len(assets.GATE1_CALLER_BYTES_40FD70), 12)
        with self.assertRaises(KeyError):
            site(0x40FD70)   # dispatch itself, not a call site
        # composed: checker byte through scan probe bytes
        self.assertEqual(
            assets.scan_probe_bytes_40fee4(cb(0x5D)),
            (0x5D, 0x5D, 0x5D, 0x5D, 0x5D))

    def test_scan_points_40fee4(self):
        # slice 224: inflated rect + inner probe points + counter
        cell = assets.scan_cell_rect_40fee4(10, 20)
        infl = assets.scan_inflated_rect_40fee4(cell)
        self.assertEqual(infl, (9, 19, 3, 3))
        self.assertEqual(
            assets.scan_inner1_points_40fee4(infl),
            [(9, 19), (9, 21), (10, 19), (10, 21), (11, 19), (11, 21)])
        self.assertEqual(
            assets.scan_inner2_points_40fee4(infl), [(9, 20), (11, 20)])
        # h<=2 gate: no inner2 points
        self.assertEqual(
            assets.scan_inner2_points_40fee4((0, 0, 5, 2)), [])
        self.assertEqual(
            assets.scan_inner2_points_40fee4((0, 0, 5, 3)),
            [(0, 1), (4, 1)])
        self.assertEqual(
            assets.scan_inner2_points_40fee4((0, 0, 5, 5)),
            [(0, 1), (4, 1), (0, 2), (4, 2), (0, 3), (4, 3)])
        # negative origin signed fields
        self.assertEqual(
            assets.scan_inner1_points_40fee4((0xFFF6, 0xFFFB, 3, 3)),
            [(-10, -5), (-10, -3), (-9, -5), (-9, -3),
             (-8, -5), (-8, -3)])
        cs = assets.scan_counter_step_40fee4
        self.assertEqual(cs(0x7FFFFFFF), (0x7FFFFFFE, False))
        self.assertEqual(cs(1), (0, False))
        self.assertEqual(cs(0), (0xFFFFFFFF, True))

    def test_pool_insert_44e3b0(self):
        # slice 225: pool insert/unlink field assignments
        ins = assets.pool_insert_44e3b0
        r = ins(0, 0, False, 0x100, 0x1A, 0, 0x200)
        self.assertEqual(r, {"alloc_source": "fresh", "node": 0x100,
                             "head_first": 0x100, "head_last": 0x100,
                             "node_next": 0, "node_prev": 0,
                             "count_delta": 1, "buf_at_node0": 0x200,
                             "elem_size": 0x1A, "success": True})
        # append to non-empty list: prev = old tail
        r2 = ins(0x100, 0x100, True, 0x300, 0x1A, 1, 0x400)
        self.assertTrue(r2["success"])
        self.assertEqual(r2["alloc_source"], "pool")
        self.assertEqual((r2["head_first"], r2["head_last"],
                          r2["node_prev"], r2["node_next"]),
                         (0x100, 0x300, 0x100, 0))
        # alloc fail: no link change, success False
        rf = ins(0x100, 0x100, False, 0, 0x1A, 0, 0x200)
        self.assertFalse(rf["success"])
        self.assertEqual(rf["node"], 0)
        self.assertEqual(rf["head_last"], 0x100)
        # buf fail (size!=0, buf 0): unlink net, success False
        # (s502 re-verified: jbe @44e5c4 unlinks sole node, no leak)
        rb = ins(0, 0, False, 0x100, 0x1A, 0, 0)
        self.assertFalse(rb["success"])
        self.assertEqual(rb["count_delta"], 0)
        self.assertEqual(rb["buf_at_node0"], 0)
        # size 0: node+0 := 0, elem untouched
        rz = ins(0, 0, False, 0x100, 0, 0, 0x200)
        self.assertTrue(rz["success"])
        self.assertEqual(rz["buf_at_node0"], 0)
        self.assertIsNone(rz["elem_size"])
        unl = assets.pool_unlink_44e640
        self.assertEqual(unl(0x100, 0x300, 0x100, 0x400),
                         {"head_first": 0x100, "head_last": 0x300,
                          "count_delta": -1})   # middle node
        self.assertEqual(unl(0x100, 0x300, 0, 0x200)["head_first"],
                         0x200)                  # head node
        self.assertEqual(unl(0x100, 0x300, 0x200, 0)["head_last"],
                         0x200)                  # tail node
        self.assertEqual(unl(0x100, 0x100, 0, 0),
                         {"head_first": 0, "head_last": 0,
                          "count_delta": -1})   # sole node

    def test_flagged_alloc_44eb8c(self):
        # slice 226: cache best-fit + fresh alloc header
        sel = assets.cache_block_select_44eb8c
        self.assertEqual(sel([10, 50, 30, 30], 25), 2)
        self.assertEqual(sel([10, 50], 10), 0)
        self.assertIsNone(sel([10, 50], 60))
        # best==0 sentinel: zero-size best never sticks
        self.assertEqual(sel([0, 5], 0), 1)
        self.assertEqual(sel([5, 0], 0), 1)
        self.assertEqual(sel([0xFFFFFFFF, 5], 5), 1)  # unsigned
        # signed-vs-unsigned discriminators (binary jb/jae)
        self.assertEqual(sel([0x80000000], 0x7FFFFFFF), 0)
        self.assertIsNone(sel([0x7FFFFFFF], 0x80000000))
        fa = assets.flagged_alloc_fresh_44eb8c
        self.assertEqual(fa(0x1A, 0x1000),
                         {"chunk": 0x1000, "payload": 0x1004,
                          "header_value": 0x1A, "alloc_size": 0x1E,
                          "success": True})
        rf = fa(0x1A, 0)
        self.assertFalse(rf["success"])
        self.assertEqual(rf["payload"], 0)
        ins = assets.pool_insert_at_44e480
        self.assertEqual(ins(0, 0, 0, False, 0x200)["kind"],
                         "delegate_tail")
        rh = ins(0x100, 0, 0, False, 0x200)
        self.assertEqual(rh["kind"], "head_insert")
        self.assertEqual((rh["head_first"], rh["node_f4"],
                          rh["node_f8"], rh["other_link_new"]),
                         (0x200, 0x100, 0, 0x200))
        ra = ins(0x100, 0x180, 0x1C0, True, 0x200)
        self.assertEqual(ra["kind"], "after_insert")
        self.assertEqual((ra["node_f4"], ra["node_f8"],
                          ra["anchor_f8_new"], ra["other_link_new"],
                          ra["head_first"], ra["alloc_source"]),
                         (0x180, 0x1C0, 0x200, 0x200, 0x100, "pool"))
        rz = ins(0x100, 0x180, 0, False, 0x200)  # anchor was tail
        self.assertEqual(rz["head_first"], 0x200)
        self.assertIsNone(rz["other_link_new"])
        rf2 = ins(0x100, 0x180, 0x1C0, False, 0)  # alloc fail
        self.assertFalse(rf2["success"])
        self.assertEqual(rf2["anchor_f8_new"], 0)  # pre-store corrupt

    def test_cache_return_44e5a4(self):
        # slice 227: cache return + list remove/dispose
        cr = assets.cache_return_44eb64
        self.assertEqual(cr(0x1004, True),
                         {"chunk": 0x1000, "disposition": "cache"})
        self.assertEqual(cr(0x1004, False),
                         {"chunk": 0x1000, "disposition": "free"})
        rm = assets.list_remove_44e5a4
        # sole node proceeds (count==1: jbe -> unlink)
        r = rm(0x100, 0x100, 1, 0, 0, 1, 0x2004, True)
        self.assertEqual(r, {"removed": True, "head_first": 0,
                             "head_last": 0, "count_delta": -1,
                             "disposition": "cache", "chunk": 0x2000})
        # isolated node with count>1 refused (fallthrough ret0)
        r = rm(0x100, 0x300, 3, 0, 0, 1, 0x2004, True)
        self.assertFalse(r["removed"])
        self.assertEqual(r["count_delta"], 0)
        self.assertEqual((r["head_first"], r["head_last"]),
                         (0x100, 0x300))
        # count 0 refused
        self.assertFalse(rm(0, 0, 0, 0, 0, 0, 0x2004, True)["removed"])
        # middle node, flagged list, cache ok
        r = rm(0x100, 0x300, 3, 0x100, 0x300, 1, 0x2004, True)
        self.assertEqual(r, {"removed": True, "head_first": 0x100,
                             "head_last": 0x300, "count_delta": -1,
                             "disposition": "cache", "chunk": 0x2000})
        # flagged, cache insert fails -> free chunk
        r = rm(0x100, 0x300, 3, 0x100, 0x300, 1, 0x2004, False)
        self.assertEqual(r["disposition"], "free_chunk")
        self.assertEqual(r["chunk"], 0x2000)
        # unflagged: free buf; flags&4: no dispose
        r = rm(0x100, 0x300, 3, 0x100, 0x300, 0, 0x2004, True)
        self.assertEqual((r["disposition"], r["chunk"]),
                         ("free_buf", 0x2004))
        r = rm(0x100, 0x300, 3, 0x100, 0x300, 4, 0x2004, True)
        self.assertEqual((r["disposition"], r["chunk"]), ("none", None))
        # head / tail unlink fixups
        r = rm(0x100, 0x300, 2, 0, 0x300, 0, 0x2004, True)
        self.assertEqual((r["head_first"], r["head_last"]),
                         (0x300, 0x300))
        r = rm(0x100, 0x300, 2, 0x100, 0, 0, 0x2004, True)
        self.assertEqual((r["head_first"], r["head_last"]),
                         (0x100, 0x100))

    def test_pool_recycle_44e570(self):
        # slice 228: recycle append + candidate + pop-first
        rec = assets.pool_recycle_44e570
        self.assertEqual(rec(0, 0, 0x100),
                         {"head_first": 0x100, "head_last": 0x100,
                          "node_f4": 0, "node_f8": 0,
                          "other_link_new": None, "count_delta": 1})
        self.assertEqual(rec(0x100, 0x180, 0x200),
                         {"head_first": 0x100, "head_last": 0x200,
                          "node_f4": 0, "node_f8": 0x180,
                          "other_link_new": 0x200, "count_delta": 1})
        # candidate append: identical assignments
        self.assertEqual(assets.pool_candidate_44ead0(0x100, 0x180,
                                                      0x200),
                         rec(0x100, 0x180, 0x200))
        pop = assets.pool_pop_first_44eb14
        self.assertEqual(pop(0, 0, 0, 0, 0)["source"], "fresh")
        r = pop(3, 0x200, 0, 0x100, 0x300)
        self.assertEqual(r, {"source": "pool", "head_first": 0x200,
                             "head_last": 0x300, "count_delta": -1})
        r = pop(1, 0, 0, 0x100, 0x100)   # sole node
        self.assertEqual((r["head_first"], r["head_last"]), (0, 0))

    def test_list_clear_44e688(self):
        # slice 229: clear-walk dispose step + finish
        st = assets.list_clear_step_44e688
        r = st(True, 0, 0x2004, True, 0x300)
        self.assertEqual(r, {"disposition": "callback", "chunk": None,
                             "recycle": True, "continue": True})
        r = st(False, 1, 0x2004, True, 0)
        self.assertEqual((r["disposition"], r["chunk"], r["continue"]),
                         ("cache", 0x2000, False))
        r = st(False, 1, 0x2004, False, 0x300)
        self.assertEqual((r["disposition"], r["chunk"]),
                         ("free_chunk", 0x2000))
        # flags&4 alone still frees buf here (no &4 skip)
        r = st(False, 4, 0x2004, True, 0)
        self.assertEqual((r["disposition"], r["chunk"]),
                         ("free_buf", 0x2004))
        r = st(False, 0, 0x2004, True, 0)
        self.assertEqual(r["disposition"], "free_buf")
        self.assertEqual(assets.list_clear_finish_44e688(),
                         {"head_first": 0, "head_last": 0,
                          "count": 0, "ret": 1})

    def test_list_to_array_44e718(self):
        # slice 230: signed gate + alloc size + rebuild loop
        gate = assets.list_to_array_gate_44e718
        self.assertEqual(gate(0), {"action": "noop", "ret": 1})
        self.assertEqual(gate(1), {"action": "noop", "ret": 1})
        self.assertEqual(gate(2)["action"], "proceed")
        self.assertEqual(gate(0x80000000)["action"], "noop")  # signed
        self.assertEqual(gate(0xFFFFFFFF)["action"], "noop")  # -1
        al = assets.list_to_array_alloc_44e718
        self.assertEqual(al(3, 0x1000),
                         {"alloc_size": 12, "success": True})
        self.assertFalse(al(3, 0)["success"])
        rb = assets.list_to_array_rebuild_44e718
        self.assertEqual(rb(0x1, 3, [True, True, True]),
                         {"ret": 1, "inserted": 3, "flags_during": 0x3,
                          "flags_final": 0x1, "array_freed": True})
        self.assertEqual(rb(0x0, 3, [True, False, True]),
                         {"ret": 0, "inserted": 1, "flags_during": 0x2,
                          "flags_final": 0x0, "array_freed": True})
        self.assertEqual(rb(0x5, 1, [False])["inserted"], 0)
        with self.assertRaises(ValueError):
            rb(0, 3, [True])

    def test_list_to_array_sort_4557c9(self):
        # slice 231: qsort adopt + conversion callers census
        def by_val(a, b):
            return (a > b) - (a < b)
        def by_key2(a, b):
            return (a[1] > b[1]) - (a[1] < b[1])
        conv = assets.list_to_array_convert_44e718
        self.assertEqual(conv([3, 1, 2], by_val), [1, 2, 3])
        self.assertEqual(conv([5, 4, 3, 2, 1], by_val),
                         [1, 2, 3, 4, 5])
        self.assertEqual(
            conv([("a", 30), ("b", 10), ("c", 20)], by_key2),
            [("b", 10), ("c", 20), ("a", 30)])
        self.assertEqual(conv([], by_val), [])
        self.assertEqual(conv([7], by_val), [7])
        census = assets.LIST_TO_ARRAY_CALLERS_44E718
        self.assertEqual(census[0x4144B7], 0x4644CC)
        self.assertEqual(census[0x41F73E], 0x465BC8)
        self.assertEqual(census[0x43ED16], 0x468D9C)
        self.assertEqual(len(census), 3)

    def test_list_comparators_44e718(self):
        # slice 232: per-site comparator census + bodies
        census = assets.LIST_TO_ARRAY_COMPARATORS_44E718
        self.assertEqual(census[0x4144B7], 0x413B28)
        self.assertEqual(census[0x41F73E], 0x41F5BC)
        self.assertEqual(census[0x43ED16], 0x43EB84)
        self.assertEqual(len(census), 3)
        c1 = assets.cmp_first_word_41f5bc
        self.assertEqual(c1(5, 3), 2)
        self.assertEqual(c1(3, 5), -2)
        self.assertEqual(c1(0x10001, 1), 0)   # zero-extended words
        c2 = assets.cmp_field94_43eb84
        self.assertEqual(c2(10, 3), 7)
        self.assertEqual(c2(0, 1), -1)
        self.assertEqual(c2(0x80000000, 0), -2147483648)
        ct = assets.cmp_table_413b28
        # primary: descending by signed table word
        self.assertEqual(ct(10, 20, 0, 0, 0), 10)
        self.assertEqual(ct(20, 10, 0, 0, 0), -10)
        self.assertEqual(ct(0xFFFF, 0, 0, 0, 0), 1)  # _s16(-1): 0-(-1)
        # tie -> field 0x11a descending
        self.assertEqual(ct(7, 7, 3, 9, 0), 6)
        self.assertEqual(ct(7, 7, 9, 3, 0), -6)
        # double tie -> strcmp seam
        self.assertEqual(ct(7, 7, 3, 3, -42), -42)

    def test_strcmp_table_44ee30(self):
        # slice 233: strcmp semantics + table entry seam
        sc = assets.strcmp_44ee30
        self.assertEqual(sc(b"abc", b"abc"), 0)
        self.assertEqual(sc(b"", b""), 0)
        self.assertEqual(sc(b"abc", b"abd"), -1)
        self.assertEqual(sc(b"abd", b"abc"), 1)
        self.assertEqual(sc(b"ab", b"abc"), -1)   # NUL < 'c'
        self.assertEqual(sc(b"abc", b"ab"), 1)
        self.assertEqual(sc(b"\xff", b"a"), 1)    # unsigned bytes
        self.assertEqual(sc(b"a\xff", b"aa"), 1)
        self.assertEqual(sc(b"abcd\x00zz", b"abcd"), 0)  # ends at NUL
        ent = assets.cmp_table_entry_464afe
        self.assertEqual(ent([10, 0xFFFF, 0x8000], 1), -1)
        self.assertEqual(ent([10, 0xFFFF, 0x8000], 2), -32768)
        self.assertEqual(ent([10, 20], 0), 10)
        with self.assertRaises(IndexError):
            ent([], 0)

    def test_table_bsszero_413b28(self):
        # slice 234: BSS-zero census + primary-tie consequence
        cen = assets.TABLE_464AFE_CENSUS
        self.assertEqual(cen["va"], 0x464AFC)
        self.assertEqual(cen["section"], ".bss")
        self.assertEqual(cen["reads"],
                         [0x413B45, 0x413B4C, 0x413B55, 0x413B5B])
        self.assertEqual(cen["writers_found"], 0)
        bz = assets.cmp_table_413b28_bsszero
        self.assertEqual(bz(3, 9, 0), 6)     # falls to +0x11a word
        self.assertEqual(bz(9, 3, 0), -6)
        self.assertEqual(bz(3, 3, -5), -5)   # strcmp seam
        self.assertEqual(bz(0, 0, 0), 0)

    def test_grid_flag_census_404d38(self):
        # slice 237: per-bit setters/clearers/veto masks
        self.assertEqual(assets.gate1_veto_bits_40fd70(0x1D), (0, 2, 3, 4))
        self.assertEqual(assets.gate1_veto_bits_40fd70(0x5F),
                         (0, 1, 2, 3, 4, 6))
        self.assertEqual(assets.gate1_veto_bits_40fd70(0x5D),
                         (0, 2, 3, 4, 6))
        self.assertEqual(assets.gate1_veto_bits_40fd70(0x09), (0, 3))
        self.assertEqual(assets.gate1_veto_bits_40fd70(0), ())
        cen = assets.GRID_FLAG_CENSUS_404D38
        self.assertEqual(cen[3]["set"], [0x42386B, 0x4268E6])
        self.assertEqual(cen[2]["clear"],
                         [0x40DDEF, 0x415FF8, 0x4181D1, 0x42446F])
        self.assertEqual(cen[4]["clear"],
                         [0x41C967, 0x41CA40, 0x43DC61])
        self.assertEqual(cen[0]["set"], [])
        self.assertEqual(cen[1]["veto_masks"], [0x5F])
        self.assertEqual(cen[6]["veto_masks"], [0x5F, 0x5D])
        self.assertEqual(sorted(cen), [0, 1, 2, 3, 4, 6])

    def test_fill_rect_4267dc(self):
        # slice 238: fill-rect dims arithmetic + final pack
        def hi(v):
            return (v & 0xFFFF) << 16
        dims = assets.fill_rect_dims_4267dc
        self.assertEqual(
            dims(hi(100), hi(50), hi(10), hi(5), hi(30), hi(15)),
            (80, 40))
        self.assertEqual(
            dims(hi(0xFFFE), hi(0), hi(0), hi(0), hi(1), hi(0)),
            (-3, 0))
        pk = assets.fill_rect_pack_4267dc
        self.assertEqual(pk((10, 20, 30, 40)), (30, 40, 0xFFEC, 0xFFEC))
        self.assertEqual(pk((30, 40, 10, 20)), (10, 20, 20, 20))
        self.assertEqual(pk((0, 0, 0, 0)), (0, 0, 0, 0))

    def test_pixel_to_grid_40519c(self):
        # slice 239: pixel->grid point + camera + clamp
        pg = assets.pixel_to_grid_40519c
        self.assertEqual(pg(160, 80, 0, 0, 172, 184), (10, 10))
        # camera offsets from dword high words: e6 hi=32, e8 hi=16
        self.assertEqual(pg(0, 0, 32 << 16, 16 << 16, 172, 184), (2, 2))
        # clamp high: gx beyond gw -> gw-1 (0x7FFF sign-extended
        # positive; 0xFFFF would be -1 -> trunc 0, no clamp)
        self.assertEqual(pg(0xFFFF, 0, 0, 0, 172, 184)[0], 0)
        self.assertEqual(pg(0x7FFF, 0, 0, 0, 172, 184)[0], 171)
        self.assertEqual(pg(0, 0x7FFF, 0, 0, 172, 184)[1], 183)
        # negative quotient wraps u16 -> clamps high too
        self.assertEqual(pg(0xFFEF, 0, 0, 0, 172, 184)[0], 171)
        # trunc toward zero: -17/16 = -1 (wraps/clamps, not floor -2)
        self.assertEqual(pg(0xFFEF, 0xFFF7 & 0xFFFF, 0, 0, 5, 5), (4, 4))

    def test_point_clamps_40521c_405270(self):
        # slice 240: add+clamp siblings bound rules
        a = assets.point_add_clamp_40521c
        self.assertEqual(a(10, 20, 5, -30, 100, 50), (15, 0))
        # x==mapw kept (jle), over -> mapw
        self.assertEqual(a(95, 45, 5, 5, 100, 50), (100, 50))
        self.assertEqual(a(96, 45, 5, 5, 100, 50), (100, 50))
        # zero-extended src word: 0xFFFF is 65535 -> clamps mapw
        self.assertEqual(a(0xFFFF, 0, 0, 0, 100, 50), (100, 0))
        b = assets.point_add_clamp_405270
        # x==gw forced to gw-1 (jl keep)
        self.assertEqual(b(95, 45, 5, 5, 100, 50), (99, 49))
        self.assertEqual(b(10, 20, -30, 5, 100, 50), (0, 25))
        self.assertEqual(b(0xFFFF, 0, 0, 0, 100, 50), (99, 0))

    def test_camera_point_40508c(self):
        # slice 241: camera add/sub/load + tick accumulator
        add = assets.camera_point_add_40508c
        sub = assets.camera_point_sub_4050b8
        self.assertEqual(add(100, 50, 30, 10), (130, 60))
        self.assertEqual(add(0xFFFF, 0, 1, 0), (0, 0))   # u16 wrap
        self.assertEqual(sub(130, 60, 30, 10), (100, 50))
        self.assertEqual(sub(10, 5, 30, 10), (0xFFEC, 0xFFFB))
        ld = assets.camera_load_4065ae
        self.assertEqual(ld(1, (0, 0), (640, 480)), ((640, 480), 0))
        self.assertEqual(ld(0, (9, 9), (640, 480)), ((9, 9), 0))
        ta = assets.tick_accumulate_4019ea
        self.assertEqual(ta(100, 16, 0), 116)
        self.assertEqual(ta(100, 16, 1), 100)   # gate nonzero: skip
        self.assertEqual(ta(0xFFFFFFF0, 0x20, 0), 0x10)  # u32 wrap

    def test_camera_rect_stage_4059e4(self):
        # slice 242: camera rect staging + zero init + census
        st = assets.camera_rect_stage_4059e4
        self.assertEqual(st((640, 480, 1, 2)), ((640, 480, 1, 2), 1))
        self.assertEqual(st((0, 0, 0, 0)), ((0, 0, 0, 0), 1))
        self.assertEqual(assets.camera_rect_zero_init_4045ff(), (0, 0))
        cen = assets.CAMERA_RECT_WRITERS_46431C
        self.assertEqual(len(cen), 3)
        self.assertEqual(cen[0x405783], "stage_src334_flag1")
        self.assertEqual(cen[0x4045FF], "zero_init_44add0")
        # composed: stage then consumer load
        staged, flag = st((100, 200, 3, 4))
        self.assertEqual(
            assets.camera_load_4065ae(flag, (0, 0), staged),
            ((100, 200, 3, 4), 0))

    def test_scroll_step_40534c(self):
        # slice 243: absdiff + axis branches + clamps + signs
        ad = assets.scroll_absdiff_40534c
        self.assertEqual(ad(10, 3), 7)
        self.assertEqual(ad(-5, 5), 10)
        self.assertEqual(ad(3, 3), 0)
        ss = assets.scroll_step_40534c
        # diff < thresh -> trunc(v*80/100): 20 -> 16
        self.assertEqual(ss(20, 20, 5, 10, 30, 5, 10, 30), (16, 16))
        # diff>=half/2 -> +2: 20 -> 22
        self.assertEqual(ss(20, 20, 20, 10, 30, 20, 10, 30), (22, 22))
        # between thresh and half: unchanged
        self.assertEqual(ss(20, 20, 12, 10, 30, 12, 10, 30), (20, 20))
        # clamp [1,40]
        self.assertEqual(ss(39, 39, 99, 1, 2, 99, 1, 2), (40, 40))
        self.assertEqual(ss(0, 0, 50, 1, 200, 50, 1, 200), (1, 1))
        # diff<=1 overrides after clamp
        self.assertEqual(ss(20, 20, 1, 10, 30, 0, 10, 30), (1, 0))
        sg = assets.scroll_signs_40547f
        self.assertEqual(sg(1, 2, 5, 3, 20, 10), (20, -10))
        self.assertEqual(sg(3, 2, 3, 5, 20, 10), (-20, 10))
        self.assertEqual(sg(2, 2, 5, 5, 20, 10), (-20, -10))

    def test_camera_apply_4058d0(self):
        # slice 244: camera apply add + signed/edge clamps
        def hi(v):
            return (v & 0xFFFF) << 16
        ax = assets.camera_apply_x_4058d0
        self.assertEqual(ax(100, 10, 2752, hi(0), hi(50), 999), 110)
        self.assertEqual(ax(10, -20, 2752, hi(0), hi(50), 999), 0)
        self.assertEqual(ax(100, 10, 2752, hi(0), hi(3000), 100),
                         2652)
        ay = assets.camera_apply_y_4058d0
        self.assertEqual(ay(40, 5, 1472, hi(0), hi(20), 999), 45)
        self.assertEqual(ay(5, -10, 1472, hi(0), hi(20), 999), 0)
        self.assertEqual(ay(40, 5, 1472, hi(0), hi(2000), 72), 1400)
        # bound-source discriminators (rect_a/rect_c sar_hi != 0):
        # x bound from rect_a hi=100 -> 2652; glob 2700 > 2652 clamps
        self.assertEqual(ax(100, 10, 2752, hi(100), hi(2700), 100),
                         2652)
        # y bound from rect_c hi=100 -> 1372; glob 1400 > 1372 clamps
        self.assertEqual(ay(40, 5, 1472, hi(100), hi(1400), 72), 1400)

    def test_obj_rect_448520(self):
        # slice 245: object rect copy + difference pack
        cp = assets.obj_rect_copy_448520
        self.assertEqual(cp((10, 20, 30, 40)), (10, 20, 30, 40))
        self.assertEqual(cp((0x1FFFF, 2, 3, 4)), (0xFFFF, 2, 3, 4))
        pk = assets.obj_rect_diff_pack_448530
        obj = (0, 10, 20, 30, 40, 50)
        obj2 = (0, 0, 0, 0, 15, 25)
        self.assertEqual(pk(obj, obj2), (25, 25, 20, 30))
        # negative diffs wrap via pack4 masking
        self.assertEqual(pk(obj2, obj), (0xFFE7, 0xFFE7, 0, 0))
        # dx!=bx discriminator (R1): all four legs distinct
        self.assertEqual(
            pk((0, 0xFFFF, 0x8000, 7, 100, 200), (0, 0, 0, 0, 30, 50)),
            (70, 150, 32768, 7))

    def test_current_obj_4661ec(self):
        # slice 246: current-object init/clear + writer census
        init = assets.current_obj_init_426b7c
        self.assertEqual(init(0x1000),
                         {0x4661EC: 0x1000, 0x4661F0: 0,
                          "success": True})
        self.assertEqual(init(0),
                         {0x4661EC: 0, 0x4661F0: 0,
                          "success": False})
        self.assertEqual(assets.current_obj_clear_426c24(0),
                         {0x4661EC: 0})
        self.assertEqual(assets.current_obj_clear_426c24(0x1234),
                         {0x4661EC: 0x1234})
        cen = assets.CURRENT_OBJ_WRITERS_4661EC
        self.assertEqual(len(cen), 2)
        self.assertEqual(cen[0x426B9E], "init_446c40_result")
        self.assertEqual(cen[0x426C41], "clear_edx")

    def test_object_create_446c40(self):
        # slice 247: create decision + linked variant
        oc = assets.object_create_446c40
        self.assertEqual(oc(3, 0x1000),
                         {"ret": 0x1000, "success": True,
                          "init_words": (4, 3), "type_word": 3})
        self.assertEqual(oc(0x10003, 0)["type_word"], 3)
        self.assertFalse(oc(3, 0)["success"])
        self.assertIsNone(oc(3, 0)["init_words"])
        lc = assets.object_create_linked_446cac
        self.assertEqual(lc(5, 0x2000, 0x3000),
                         {"ret": 0x2000, "success": True,
                          "field_b2": 0x3000})
        self.assertEqual(lc(5, 0, 0x3000),
                         {"ret": 0, "success": False,
                          "field_b2": None})

    def test_obj_clone_446d8c(self):
        # slice 248: clone +0x38 selection + strlen/sar fields
        cw = assets.clone_word38_446e6d
        self.assertEqual(cw(True, 0x41, 0x9999), (0x447570, True))
        self.assertEqual(cw(False, 0, 0x9999), (0x447570, True))
        self.assertEqual(cw(False, 0x2D, 0x9999), (0x447570, True))
        self.assertEqual(cw(False, 0x41, 0x9999), (0x9999, True))
        self.assertEqual(cw(False, 0x41, 0), (0, False))
        self.assertEqual(assets.clone_strlen_a4_446edd(b"abc"), 4)
        self.assertEqual(assets.clone_strlen_a4_446edd(b""), 1)
        self.assertEqual(assets.clone_sar_a8_446eec(0xFFFE0000), -2)
        self.assertEqual(assets.clone_sar_a8_446eec(0x00050000), 5)

    def test_name_lookup_447fbc(self):
        # slice 249: registry walk first-match + miss
        lk = assets.name_lookup_447fbc
        reg = [(b"alpha", 0x1111), (b"beta", 0x2222),
               (b"gamma", 0x3333)]
        self.assertEqual(lk(reg, b"alpha"), 0x1111)
        self.assertEqual(lk(reg, b"gamma"), 0x3333)
        self.assertEqual(lk(reg, b"delta"), 0)
        self.assertEqual(lk([], b"alpha"), 0)
        self.assertEqual(lk(reg, b"bet"), 0)      # prefix != equal
        self.assertEqual(lk(reg, b"BETA"), 0x2222)  # case-insensitive
        self.assertEqual(lk(reg, b"BeTa"), 0x2222)
        # strcmpi_453cd7 folding + magnitude semantics
        si = assets.strcmpi_453cd7
        self.assertEqual(si(b"ABC", b"abc"), 0)
        self.assertEqual(si(b"a", b"C"), -2)      # 'a' - 'c' folded
        self.assertEqual(si(b"Z", b"a"), 25)      # 'z' - 'a'
        self.assertEqual(si(b"\xff", b"a"), 158)  # no fold >= 0x80
        self.assertEqual(si(b"ab", b"AB"), 0)
        dup = [(b"x", 1), (b"x", 2)]
        self.assertEqual(lk(dup, b"x"), 1)        # first match wins

    def test_registry_remove_447f40(self):
        # slice 250: remove-by-name + batch validate
        reg = [(b"alpha", 1), (b"beta", 2), (b"gamma", 3)]
        rm = assets.registry_remove_447f40
        out, gone = rm(reg, b"BETA")   # case-insensitive hit
        self.assertTrue(gone)
        self.assertEqual(out, [(b"alpha", 1), (b"gamma", 3)])
        out, gone = rm(reg, b"delta")
        self.assertFalse(gone)
        self.assertEqual(out, reg)
        out, gone = rm([], b"x")
        self.assertEqual((out, gone), ([], False))
        # first-only discriminator (R1): duplicates keep later entry
        out, gone = rm([(b"x", 1), (b"x", 2), (b"y", 3)], b"X")
        self.assertEqual((out, gone), ([(b"x", 2), (b"y", 3)], True))
        val = assets.registry_validate_447f10
        self.assertEqual(val([b"a", b"b", b""], [0, 0, 0]), (None, 2))
        self.assertEqual(val([b"a", b"b"], [0, 7]), (1, 2))
        self.assertEqual(val([b""], [5]), (None, 0))

    def test_registry_register_447e9c(self):
        # slice 251: register dup-reject/insert/alloc + batch remove
        rg = assets.registry_register_447e9c
        out, ret, ins = rg([], b"alpha", 0x1111)
        self.assertEqual((out, ret, ins), ([(b"alpha", 0x1111)], 0, True))
        out, ret, ins = rg(out, b"ALPHA", 0x2222)   # dup, case-insensitive
        self.assertEqual((out, ret, ins),
                         ([(b"alpha", 0x1111)], 0x1111, False))
        out, ret, ins = rg(out, b"beta", 0x2222, alloc_ok=False)
        self.assertEqual((out, ret, ins),
                         ([(b"alpha", 0x1111)], 0, False))
        rb = assets.registry_remove_batch_447f90
        reg = [(b"alpha", 1), (b"beta", 2), (b"gamma", 3)]
        out, err, vis = rb(reg, [b"alpha", b"gamma", b""])
        self.assertEqual((out, err, vis), ([(b"beta", 2)], None, 2))
        out, err, vis = rb(reg, [b"alpha", b"delta"])
        self.assertEqual((out, err, vis), ([(b"beta", 2), (b"gamma", 3)], 1, 2))
        oc = assets.obj_register_callback_448080
        self.assertEqual(oc(0, 0x500), {"stored_be": 0x500,
                                        "freed_old": False})
        self.assertEqual(oc(0x400, 0x500), {"stored_be": 0x500,
                                            "freed_old": True})

    def test_registry_tables_460cec(self):
        # slice 252: static veh* tables extracted from Ei.exe
        exe = (Path(__file__).resolve().parent.parent / "Jogo original"
               / "Enemy Infestation" / "Ei.exe")
        if not exe.exists():
            self.skipTest("Ei.exe not present")
        data = exe.read_bytes()
        pt = assets.parse_registry_table
        ta = pt(data, assets.REGISTRY_TABLE_VEH_VA)
        tb = pt(data, assets.REGISTRY_TABLE_VEH2_VA)
        self.assertEqual(len(ta), 38)
        self.assertEqual(len(tb), 13)
        self.assertEqual(ta[0], (b"vehStaticBar", 0x42D454))
        self.assertEqual(ta[2], (b"vehMain", 0x42A74C))
        self.assertEqual(ta[-1], (b"vehWeapRecharge", 0x42D310))
        self.assertEqual(tb[0], (b"vehStdButton", 0x43B2FC))
        self.assertEqual(tb[-1], (b"vehDialogList", 0x43AE38))
        for name, fn in ta + tb:
            self.assertTrue(name.startswith(b"veh"))
            self.assertTrue(0x401000 <= fn < 0x45B600)  # BEGTEXT range
        names = [n for n, _ in ta + tb]
        self.assertEqual(len(names), len(set(names)))  # all unique
        # single-register vehMap: slot [0x4609a8] -> string VA
        off = assets.pe_va_to_offset(data, 0x4609A8)
        (ptr,) = struct.unpack_from("<I", data, off)
        self.assertEqual(ptr, 0x45C5C4)
        noff = assets.pe_va_to_offset(data, ptr)
        self.assertEqual(data[noff:noff + 7], b"vehMap\0")
        self.assertEqual(assets.MAP_CLASS_REGISTER,
                         (b"vehMap", 0x426E30, 0x4609A8, 0x45C5C4))
        # integration: register all of table A, then batch-remove
        reg = []
        for name, fn in ta:
            reg, ret, ins = assets.registry_register_447e9c(reg, name, fn)
            self.assertTrue(ins)
            self.assertEqual(ret, 0)
        self.assertEqual(len(reg), 38)
        out, err, vis = assets.registry_remove_batch_447f90(
            reg, [n for n, _ in ta])
        self.assertEqual((out, err, vis), ([], None, 38))

    def test_frame_fill_445374(self):
        # slice 253: frame copy + sub-copy + walker node transform
        self.assertEqual(assets.frame_fill_445374((1, 2, 3, 4)),
                         (1, 2, 3, 4))
        self.assertEqual(assets.frame_fill_445374((0x1FFFF, 2, 3, 4)),
                         (0xFFFF, 2, 3, 4))
        self.assertEqual(assets.obj_subcopy_445384((9, 8, 7, 6)),
                         (9, 8, 7, 6))
        wk = assets.walker_node_44539c
        # bit0: +0xa += esi(20), +8 += edi(10); bit2: +0x14 = +0x16-+0xa
        r = wk(10, 20, 0x05, 1, 2, 99, 100, 7, 30, 40, 0xBEEF)
        self.assertEqual((r[8], r[0xA], r[0x14], r[0x68]), (11, 22, 78, 0xBEEF))
        # w1e!=0: +0x20 += edi, +0x22 += esi (distinct discriminators)
        self.assertEqual((r[0x20], r[0x22]), (40, 60))
        self.assertFalse(r["removed"])
        # w1e==0: +0x20/+0x22 unchanged
        r = wk(10, 20, 0x01, 1, 2, 99, 100, 0, 30, 40, 0x1234)
        self.assertEqual((r[0x20], r[0x22], r[0x14]), (30, 40, 99))
        # bit0 clear + bit2 set: unlink, no field changes
        r = wk(10, 20, 0x04, 1, 2, 99, 100, 7, 30, 40, 0xBEEF)
        self.assertTrue(r["removed"])
        self.assertEqual((r[8], r[0xA], r[0x68]), (1, 2, 0))
        # neither bit: untouched
        r = wk(10, 20, 0x02, 1, 2, 99, 100, 7, 30, 40, 0xBEEF)
        self.assertFalse(r["removed"])
        self.assertEqual((r[8], r[0xA]), (1, 2))
        # 16-bit wrap on adds
        r = wk(0xFFFF, 0xFFFF, 0x01, 0xFFFF, 0xFFFF, 0, 0, 0, 0, 0, 0)
        self.assertEqual((r[8], r[0xA]), (0xFFFE, 0xFFFE))

    def test_timer_444d10(self):
        # slice 254: GetTickCount resolution + last-tick stores
        exe = (Path(__file__).resolve().parent.parent / "Jogo original"
               / "Enemy Infestation" / "Ei.exe")
        if not exe.exists():
            self.skipTest("Ei.exe not present")
        data = exe.read_bytes()
        self.assertEqual(assets.pe_import_at(data, 0x4731E8),
                         ("KERNEL32.dll", "GetTickCount"))
        self.assertEqual(assets.TIMER_IAT_4731E8,
                         ("KERNEL32.dll", "GetTickCount"))
        self.assertIsNone(assets.pe_import_at(data, 0x401000))
        # init gate slot is USER32 IsIconic (slice 254)
        self.assertEqual(assets.pe_import_at(data, 0x4732B8),
                         ("USER32.dll", "IsIconic"))
        self.assertEqual(assets.timer_now_444d10(0x1_0000_0005), 5)
        self.assertEqual(assets.tick_delta_4019d5(100, 40), 60)
        self.assertEqual(assets.tick_delta_4019d5(5, 0xFFFFFFFE), 7)
        self.assertEqual(assets.tick_delta_4019d5(0, 1), 0xFFFFFFFF)
        self.assertEqual(assets.last_tick_init_401948(0, 1234), {})
        self.assertEqual(assets.last_tick_init_401948(1, 1234),
                         {0x46339C: 1234})
        self.assertEqual(assets.last_tick_reset_402496(99),
                         {0x46339C: 99, 0x45E14E: 1})
        cen = assets.LAST_TICK_WRITERS_46339C
        self.assertEqual(len(cen), 2)
        self.assertEqual(cen[0x401948], "wait_gated_init")
        self.assertEqual(cen[0x402496], "reset")

    def test_init_block_447ca0(self):
        # slice 255: climb + leaf gate + recursive applies
        def nd(flags, parent=None, children=None, tag=""):
            return {"flags": flags, "parent": parent,
                    "children": children or [], "tag": tag}
        # climb: A(1)->B(1)->C(0) => 0 ; A(1)->B(1,None) => 1
        c = nd(0)
        b = nd(1, c)
        a = nd(1, b)
        self.assertEqual(assets.flags_climb_4485d4(a), 0)
        self.assertEqual(assets.flags_climb_4485d4(nd(1, nd(1))), 1)
        self.assertEqual(assets.flags_climb_4485d4(nd(0)), 0)
        self.assertEqual(assets.flags_climb_4485d4(nd(1)), 1)
        gate = assets.init_leaf_gate_447bc8
        self.assertTrue(gate(0xFFFF, 0, 0, 4)["gate"])
        self.assertTrue(gate(0b101, 0b101, 1, 4)["gate"])
        self.assertFalse(gate(0b101, 0b100, 1, 4)["gate"])
        # bit0 clearing: mask bit0 + climb 0 clears effective bit0
        g = gate(1, 1, 0, 4)
        self.assertEqual(g["eff_flags"], 0)
        self.assertFalse(g["gate"])
        self.assertTrue(gate(1, 1, 1, 4)["gate"])
        # bit15 path: any of low bits suffices
        self.assertTrue(gate(0x8002, 0x2, 1, 4)["gate"])
        self.assertFalse(gate(0x8002, 0x4, 1, 4)["gate"])
        # word3 fast path: climb 0 sets bit21; climb 1 goes deep
        g = gate(0xFFFF, 0, 0, 3)
        self.assertTrue(g["word3_fast"] and g["set_bit21"] and not g["deep"])
        g = gate(0xFFFF, 0, 1, 3)
        self.assertTrue(g["deep"] and not g["word3_fast"])
        # unfiltered apply: walks all, accumulates
        seen = []
        def leaf_hit_a(node):
            seen.append(node["tag"])
            return 1 if node["tag"] == "a" else 0
        tree = nd(0, tag="r", children=[nd(0, tag="a"),
                                        nd(0, tag="b", children=[nd(0, tag="c")])])
        self.assertEqual(assets.init_apply_447ca0(tree, leaf_hit_a), 1)
        # hit at non-last node: full walk still visits b,c (no early exit)
        self.assertEqual(seen, ["r", "a", "b", "c"])
        seen.clear()
        self.assertEqual(assets.init_apply_447ca0(tree, lambda n: 0), 0)
        # filtered apply: self gate fail -> leaf never called
        calls = []
        def leaf_rec(node):
            calls.append(node["tag"])
            return 1
        self.assertEqual(
            assets.init_apply_filtered_447cf4(nd(0b100, tag="x"), 0b101, leaf_rec), 0)
        self.assertEqual(calls, [])
        # filtered: early exit on first child hit (no sibling visit)
        calls.clear()
        def leaf_first(node):
            calls.append(node["tag"])
            return 1 if node["tag"] == "a" else 0
        tree2 = nd(0b11, tag="r", children=[nd(0b11, tag="a"), nd(0b11, tag="b")])
        self.assertEqual(
            assets.init_apply_filtered_447cf4(tree2, 0b11, leaf_first), 1)
        self.assertEqual(calls, ["r", "a"])  # b never visited
        # filtered: child recurse gated on parent flags (mask&flags==0 -> skip)
        calls.clear()
        tree3 = nd(0b100, tag="r", children=[nd(0b101, tag="a")])
        self.assertEqual(
            assets.init_apply_filtered_447cf4(tree3, 0b101, leaf_rec), 0)
        self.assertEqual(calls, [])  # self gate: (0b100&0b101)!=0b101 fail

    def test_init_deep_apply_447bc8(self):
        # slice 256: rect bit + sar pack + full leaf branches
        self.assertEqual(assets.init_deep_rect_bit_447c50(1), 1)
        self.assertEqual(assets.init_deep_rect_bit_447c50(0), 0)
        self.assertEqual(assets.init_deep_rect_bit_447c50(0x10000), 0)
        bx, dx = assets.init_deep_pack_447c64(
            0x000A0000, 0x00140000, 0x00030000, 0x00050000)
        self.assertEqual((bx, dx), (15, 7))
        bx, dx = assets.init_deep_pack_447c64(
            0xFFFF0000, 0xFFFE0000, 0x00010000, 0xFFFD0000)
        self.assertEqual((bx, dx), (1, -2))
        full = assets.init_apply_full_447bc8
        # gate fail: no side effects, ret 0
        r = full(0b101, 0b100, 1, 4, 1, 15, 7, 0x1234)
        self.assertEqual((r["ret_ax"], r["gate"], r["global_touched"]),
                         (0, False, False))
        self.assertIsNone(r["rect_bit0"])
        # word3 fast: ret 1, bit21, global untouched
        r = full(0xFFFF, 0, 0, 3, 0, 15, 7, 0x1234)
        self.assertEqual((r["ret_ax"], r["word3_fast"], r["set_bit21"],
                          r["global_touched"], r["word3_helper"]),
                         (1, True, True, False, False))
        # deep word!=3: rect bit set, pack echoed, handler ret masked
        r = full(0xFFFF, 0, 1, 4, 1, 15, 7, 0x1_0000_0009)
        self.assertEqual((r["ret_ax"], r["word3_helper"], r["rect_bit0"],
                          r["pack_bx"], r["pack_dx"], r["global_touched"]),
                         (9, False, 1, 15, 7, True))
        # deep word3 climb!=0: helper ran, rect clear bit
        r = full(0xFFFF, 0, 1, 3, 0, 15, 7, 0)
        self.assertEqual((r["ret_ax"], r["word3_helper"], r["rect_bit0"]),
                         (0, True, 0))
        # integration with s255 appliers: leaf_ax from full model
        def leaf(node):
            return full(0xFFFF, node["flags"], 0, 4, 0, 0, 0,
                        1 if node["tag"] == "a" else 0)["ret_ax"]
        def nd(flags, tag):
            return {"flags": flags, "parent": None, "children": [],
                    "tag": tag}
        tree = nd(0, "r")
        tree["children"] = [nd(0, "a"), nd(0, "b")]
        self.assertEqual(assets.init_apply_447ca0(tree, leaf), 1)

    def test_word3_helper_44811c(self):
        # slice 257: path select + signed mins + rect + 740 accessors
        pp = assets.word3_helper_path_44811c
        self.assertEqual(pp(0x10, 0x500), "skip")
        self.assertEqual(pp(0x1F, 0), "skip")       # 0x10 wins over ac==0
        self.assertEqual(pp(0x08, 0), "fallback")
        self.assertEqual(pp(0x08, 0x500), "attach")
        mins = assets.word3_attach_mins_44811c
        # snap_a s16=-5 < node_e=10 -> keep snap low16 -> -5
        self.assertEqual(mins(10, 0xFFFB, 3, 7), (-5, 3))
        # snap_a=20 >= node_e=10 -> node_e; snap_c s16=-1 < node_c=3 -> snap
        self.assertEqual(mins(10, 20, 3, 0xFFFF), (10, -1))
        # equal: jl false -> node words win
        self.assertEqual(mins(7, 7, 9, 9), (7, 9))
        # negative node word: snap 5 >= -3 (signed) -> node -3
        self.assertEqual(mins(0xFFFD, 5, 0xFFFE, 2), (-3, -2))
        h = assets.word3_helper_44811c
        r = h(0x08, 0x500, snap_minus_a=0xFFFB, snap_minus_c=7,
              node_e_word=10, node_c_word=3)
        self.assertEqual(r["path"], "attach")
        self.assertEqual(r["flag8"], 1)
        self.assertEqual(r["mins"], (-5, 3))
        self.assertEqual(r["rect_words"], (0, 0, 3, 0xFFFB))
        r = h(0x00, 0x500, snap_minus_a=20, snap_minus_c=0xFFFF,
              node_e_word=10, node_c_word=3)
        self.assertEqual(r["flag8"], 0)
        self.assertEqual(h(0x10, 0x500)["path"], "skip")
        self.assertIsNone(h(0x10, 0x500)["mins"])
        self.assertEqual(h(0, 0)["path"], "fallback")
        self.assertEqual(assets.global740_set_448218(0x1111, 0x2222),
                         (0x1111, 0x2222))
        self.assertEqual(assets.global740_get_448228(0xABCD), 0xABCD)

    def test_rect_pack2_44add0(self):
        # slice 258: two-word pack layout + null assert + integration
        pk = assets.rect_pack2_44add0
        self.assertEqual(pk(0x12345678, 0xABCDEF01), (0xEF01, 0x5678))
        self.assertEqual(pk(0, 0), (0, 0))
        self.assertEqual(pk(0xFFFF, 0x8000), (0x8000, 0xFFFF))
        ap = assets.rect_pack2_apply_44add0
        self.assertEqual(ap(0x5000, 2, 1),
                         {"assert_fired": False, "w0": 1, "w2": 2,
                          "ret": 0x5000})
        self.assertTrue(ap(0, 2, 1)["assert_fired"])
        # integration: deep pack (s256) feeds pack2 (ebx,edx) order
        bx, dx = assets.init_deep_pack_447c64(
            0x000A0000, 0x00140000, 0x00030000, 0x00050000)
        self.assertEqual((bx, dx), (15, 7))
        self.assertEqual(pk(bx, dx), (7, 15))  # w0=dx, w2=bx

    def test_attach_head_441974(self):
        # slice 259: attach defaults/gates + fallback head
        ad = assets.attach_defaults_441974
        self.assertEqual(ad(0x100, 0x200, 0x300), (0x200, 0x300))
        self.assertEqual(ad(0x100, 0, 0), (0x100, 0x461D84))
        self.assertEqual(ad(0x100, 0x200, 0), (0x200, 0x461D84))
        self.assertEqual(ad(0x100, 0, 0x300), (0x100, 0x300))
        self.assertTrue(assets.attach_overlap_gate_441974(1))
        self.assertFalse(assets.attach_overlap_gate_441974(0))
        self.assertFalse(assets.attach_overlap_gate_441974(0x10000))
        ss = assets.attach_surface_select_441974
        self.assertEqual(ss(3, 0x777, 0x999), (0x777, False))
        self.assertEqual(ss(2, 0x777, 0x999), (0x999, False))
        self.assertEqual(ss(3, 0, 0x999), (0, True))
        self.assertEqual(ss(2, 0x777, 0), (0, True))
        self.assertTrue(assets.attach_validate_441974(0))
        self.assertFalse(assets.attach_validate_441974(1))
        fb = assets.fallback_head_442600
        self.assertTrue(fb(1, 1))
        self.assertFalse(fb(0, 1))
        self.assertFalse(fb(1, 0))
        self.assertFalse(fb(0, 0))

    def test_validate_node_441164(self):
        # slice 260: validator branches + release sibling
        v = assets.validate_node_441164
        # field28==0: ret = flags20, no store/report
        self.assertEqual(v(0x55, 0, 0, 0x00030000, 100),
                         {"ret": 0x55, "stored8": None,
                          "reported": False})
        # field28!=0, lookup fail: ret 0 + reported
        self.assertEqual(v(0x55, 0x900, 0, 0x00030000, 100),
                         {"ret": 0, "stored8": None, "reported": True})
        # lookup ok: stored8 = node10 * sar16(node+4) = 100*3
        r = v(0x55, 0x900, 1, 0x00030000, 100)
        self.assertEqual((r["ret"], r["stored8"], r["reported"]),
                         (0x55, 300, False))
        # negative sar: 100 * -2 wraps u32
        r = v(0x55, 0x900, 1, 0xFFFE0000, 100)
        self.assertEqual(r["stored8"], (-200) & 0xFFFFFFFF)
        # quirk pin: flags20==0 fails callers even when lookup ok
        r = v(0, 0x900, 1, 0x00030000, 100)
        self.assertEqual(r["ret"], 0)
        self.assertTrue(assets.attach_validate_441974(r["ret"]))
        # lookup_ax tested as ax (16-bit): 0x10000 reads as fail
        r = v(0x55, 0x900, 0x10000, 0x00030000, 100)
        self.assertTrue(r["reported"])
        rel = assets.validate_release_4411b0
        self.assertEqual(rel(0, 0x777), (False, 0))
        self.assertEqual(rel(0x900, 0x777), (True, 0x777))

    def test_lookup_4404a4(self):
        # slice 261: HR decision boundaries + success stores
        dec = assets.lookup_retry_decision_4404a4
        self.assertEqual(dec(0), "success")
        self.assertEqual(dec(1), "fail")
        self.assertEqual(dec(0x887601AD), "fail")   # just below ae, nonzero
        self.assertEqual(dec(0x887601AE), "retry")
        self.assertEqual(dec(0x887601B0), "fail")
        self.assertEqual(dec(0x887601C2), "retry_via_6c")
        self.assertEqual(dec(0x887601C3), "fail")
        self.assertEqual(dec(0x8876021C), "retry")
        self.assertEqual(dec(0x8876021D), "fail")
        self.assertEqual(dec(0xFFFFFFFF), "fail")
        self.assertEqual(dec(0x80070057), "fail")   # typical E_INVALIDARG
        ap = assets.lookup_apply_4404a4
        r = ap(0, 0xAAAA, 0xBBBB)
        self.assertEqual(r, {"outcome": "success", "ret": 0xAAAA,
                             "stored_edi": 0xAAAA,
                             "stored_ebx": 0xBBBB})
        r = ap(0x887601AE, 0xAAAA, 0xBBBB)
        self.assertEqual((r["outcome"], r["ret"], r["stored_edi"]),
                         ("retry", None, None))
        r = ap(0x887601C2, 0xAAAA, 0xBBBB)
        self.assertEqual(r["outcome"], "retry_via_6c")
        r = ap(1, 0xAAAA, 0xBBBB)
        self.assertEqual((r["outcome"], r["ret"]), ("fail", 0))
        self.assertEqual(assets.release_dispatch_440500(0x1234), 0x1234)
        self.assertEqual(assets.release_dispatch_440500(0x1_0000_0005), 5)

    def test_surface_lookup_44f258(self):
        # slice 262: size product + grow gate + JT cases
        sz = assets.surface_size_44f258
        self.assertEqual(sz(0x00030000, 0x00040000), 12)
        self.assertEqual(sz(0xFFFE0000, 0x00030000), (-6) & 0xFFFFFFFF)
        self.assertEqual(sz(0x00050000, 0xFFFD0000), (-15) & 0xFFFFFFFF)
        gr = assets.surface_grow_44f258
        self.assertFalse(gr(0, 100, 50))          # field14==0 never grows
        self.assertTrue(gr(1, 100, 50))
        self.assertFalse(gr(1, 50, 50))           # equal: jbe skip
        self.assertFalse(gr(1, 49, 50))
        self.assertTrue(gr(1, 0xFFFFFFFF, 50))    # unsigned compare
        cs = assets.surface_case_44f258
        self.assertEqual([cs(i) for i in (0, 1, 2, 3)], [0, 1, 2, 3])
        self.assertIsNone(cs(4))
        self.assertIsNone(cs(0xFFFFFFFF))
        lk = assets.surface_lookup_44f258
        # alloc fail on grow: ret 0, case never dispatched
        r = lk(1, 100, 50, False, 0x777, 0x888)
        self.assertEqual((r["grow"], r["alloc_fail"], r["case_index"],
                          r["ret"]), (True, True, None, 0))
        # invalid case after successful grow
        r = lk(9, 100, 50, True, 0x777, 0x888)
        self.assertEqual((r["grow"], r["case_index"], r["ret"]),
                         (True, None, 0))
        # case 0: direct node+0x20 return
        r = lk(0, 100, 50, True, 0x777, 0x888)
        self.assertEqual((r["case_index"], r["ret"]), (0, 0x777))
        # cases 1..3: scratch global return
        for idx in (1, 2, 3):
            r = lk(idx, 100, 50, True, 0x777, 0x888)
            self.assertEqual((r["case_index"], r["ret"]), (idx, 0x888))
        # jump table constants from the binary
        self.assertEqual(assets.SURFACE_JUMP_TABLE_44F248,
                         (0x44F2C8, 0x44F2D2, 0x44F2E4, 0x44F2F6))

    def test_surface_decoders_44f9c4(self):
        # slice 263: RLE + LZ + skip-copy decoders
        rle = assets.rle_decode_44f7cc
        self.assertEqual(rle(b"abc"), b"abc")
        self.assertEqual(rle(bytes([0xC5]) + b"x"), b"xxxxx")
        self.assertEqual(rle(bytes([0xBF])), bytes([0xBF]))
        self.assertEqual(rle(bytes([0xC0]) + b"y"), b"")
        self.assertEqual(rle(b"a" + bytes([0xC3]) + b"zz"),
                         b"azzzz")
        lz = assets.lz_decode_44f9c4
        self.assertEqual(lz(b"ab"), b"ab")
        self.assertEqual(lz(bytes([0xEF]) + b"z"), b"z")
        self.assertEqual(lz(bytes([0xEF, 0xEF])), bytes([0xEF]))
        # packet: count field is in 16s (bits 4-7); count=16 off=0
        pkt = bytes([0xF0, 0x01, 0x00])
        self.assertEqual(lz(b"abcd" + pkt), b"abcd" * 5)
        # packet offset 2 count 16 -> growing overlap "cd" repeats
        pkt2 = bytes([0xF0, 0x21, 0x00])
        self.assertEqual(lz(b"abcd" + pkt2), b"abcd" + b"cd" * 8)
        # count-0 packet copies nothing (edx==-1 shortcut)
        pkt0 = bytes([0xF0, 0x00, 0x00])
        self.assertEqual(lz(b"ab" + pkt0), b"ab")
        sc = assets.skipcopy_decode_44f6c4
        # token 0x07: skip=3 odd -> copy next 3 bytes "XYZ"; budget 3
        out, over, pos = sc(bytes([0x07]) + b"XYZ", 8, 100, 3)
        self.assertEqual((out, over, pos), (b"XYZ\0\0\0\0\0", False, 3))
        # even token 0x04: skip=2, no copy; budget decrements by 1
        # per token (dec %ebx @0x44f704) — budget=1 exits after it
        out, over, pos = sc(bytes([0x04, 0x01]) + b"Q", 8, 100, 0)
        self.assertEqual((out, over, pos), (bytes(8), False, 0))
        out, over, pos = sc(bytes([0x04, 0x03]) + b"Q", 8, 100, 1)
        self.assertEqual((out, over, pos), (bytes(8), False, 2))
        # budget=3: even token (rem 2), odd token copies Q (rem 0) —
        # mutant decrementing skip on even tokens exits after token 1
        out, over, pos = sc(bytes([0x04, 0x03]) + b"Q\x01R", 8, 100, 3)
        self.assertEqual((out, over, pos),
                         (b"\0\0Q\0\0\0\0\0", False, 3))
        # overrun: skip=2 > limit=1 -> report exit, partial zeros
        out, over, pos = sc(bytes([0x05]) + b"AB", 8, 1, 10)
        self.assertEqual((over, pos), (True, 2))
        self.assertEqual(out, bytes(8))

    def test_attach_body_441a63(self):
        # slice 264: second validate + fullscreen branch + kind3 gate
        sv = assets.attach_second_validate_441a63
        self.assertEqual(sv(1, 0x900),
                         {"proceed": True, "release_called": False,
                          "error_exit": False})
        self.assertEqual(sv(0, 0x900),
                         {"proceed": False, "release_called": True,
                          "error_exit": True})
        self.assertEqual(sv(0, 0),
                         {"proceed": False, "release_called": False,
                          "error_exit": True})
        fb = assets.attach_fullscreen_branch_441a90
        self.assertEqual(fb(False, 1),
                         {"taken": False, "action": None})
        self.assertEqual(fb(True, 0x1234),
                         {"taken": True, "action": "clear_word"})
        self.assertEqual(fb(True, 0),
                         {"taken": True, "action": "call_4421b0"})
        # word tested as u16: high bits only -> clear branch skipped
        self.assertEqual(fb(True, 0x10000)["action"], "call_4421b0")
        self.assertTrue(assets.attach_kind3_gate_441b25(3))
        self.assertFalse(assets.attach_kind3_gate_441b25(2))
        self.assertFalse(assets.attach_kind3_gate_441b25(0x10003))

    def test_attach_kind3_rowa_441b94(self):
        # slice 265: path select + token step + row-A blit
        self.assertEqual(assets.attach_kind3_path_441b43(0), "row_a")
        self.assertEqual(assets.attach_kind3_path_441b43(5), "row_b")
        self.assertEqual(assets.attach_kind3_path_441b43(0x10000), "row_a")
        tk = assets.attach_row_a_token_441b94
        self.assertEqual(tk(0x05, 10), (2, True, 8))
        self.assertEqual(tk(0x04, 10), (2, False, 8))
        self.assertEqual(tk(0xFF, 10), (127, True, -117))
        self.assertEqual(tk(0x00, 10), (0, False, 10))
        bl = assets.attach_kind3_row_a_blit
        # row1: 0x05 copy "AB" (rem1), 0x02 skip1 even (rem0)
        # row2: 0x07 copy "DEF" (rem0)
        src = bytes([0x05]) + b"AB" + bytes([0x02, 0x07]) + b"DEF"
        rows, used = bl(src, 3, 2)
        self.assertEqual(rows, [b"AB", b"DEF"])
        self.assertEqual(used, 8)
        # rows_counter 0: dec->-1 exits before any row
        rows, used = bl(src, 3, 0)
        self.assertEqual((rows, used), ([], 0))
        # width 0 row: jle advances immediately, empty row
        rows, used = bl(b"", 0, 2)
        self.assertEqual((rows, used), ([b"", b""], 0))

    def test_attach_kind3_rowb_441bf0(self):
        # slice 266: token/clamp + row-B blit + epilogue + dispatch
        tk = assets.attach_row_b_token_441c14
        self.assertEqual(tk(0x05), (2, True))
        self.assertEqual(tk(0x04), (2, False))
        self.assertEqual(tk(0xFF), (127, True))
        cl = assets.attach_row_b_clamp_441c4d
        self.assertEqual(cl(2, 10), (2, 8))
        self.assertEqual(cl(127, 10), (10, 0))
        self.assertEqual(cl(5, 5), (5, 0))
        bl = assets.attach_kind3_row_b_blit
        src = (bytes([0x05]) + b"AB" + bytes([0x04, 0x03]) + b"C"
               + bytes([0x0B]) + b"DEFGH")
        rows, used = bl(src, 5, 2)
        self.assertEqual(rows, [b"ABC", b"DEFGH"])
        self.assertEqual(used, 12)
        # clamp: skip exceeds width -> copies only width bytes
        rows, used = bl(bytes([0xFF]) + b"0123456789", 4, 1)
        self.assertEqual((rows, used), ([b"0123"], 5))
        rows, used = bl(src, 5, 0)
        self.assertEqual((rows, used), ([], 0))
        rel = assets.attach_epilogue_release_441d78
        self.assertEqual(rel(0x1, 0), [0x1])
        self.assertEqual(rel(0, 0x2), [0x2])
        self.assertEqual(rel(0x1, 0x2), [0x1, 0x2])
        self.assertEqual(rel(0, 0), [])
        dp = assets.attach_nonkind3_path_441ce6
        self.assertEqual(dp(0), "plain")
        self.assertEqual(dp(1), "colorkey")
        self.assertEqual(dp(2), "exit")
        self.assertEqual(dp(0xFFFFFFFF), "exit")

    def test_attach_plain_colorkey_441d38(self):
        # slice 267: plain verbatim copy + colorkey packed copy
        pl = assets.attach_plain_copy_441d38
        rows, used = pl(b"abcdef", 3, 2)
        self.assertEqual((rows, used), ([b"abc", b"def"], 6))
        self.assertEqual(pl(b"abcdef", 3, 0), ([], 0))
        self.assertEqual(pl(b"ab", 0, 2), ([b"", b""], 0))
        rows, used = pl(b"abcd", 4, 1)
        self.assertEqual((rows, used), ([b"abcd"], 4))
        # zero bytes are copied verbatim (vs colorkey drop)
        rows, used = pl(bytes([0, 97, 0, 98]), 4, 1)
        self.assertEqual((rows, used), ([b"\x00a\x00b"], 4))
        ck = assets.attach_colorkey_copy_441cf3
        rows, used = ck(bytes([0, 97, 0, 98]), 4, 1)
        self.assertEqual((rows, used), ([b"ab"], 4))
        rows, used = ck(bytes([0, 120, 121, 0]), 2, 2)
        self.assertEqual((rows, used), ([b"x", b"y"], 4))
        # no key bytes present: packed == verbatim
        rows, used = ck(b"wxyz", 4, 1)
        self.assertEqual((rows, used), ([b"wxyz"], 4))
        self.assertEqual(ck(b"ab", 2, 0), ([], 0))

    def test_fullscreen_entry_4421b0(self):
        # slice 268: gate matrix + alignment + composite
        g = assets.fullscreen_gate_4421b0
        self.assertEqual(g(1, 5, 5), "clear_exit")
        self.assertEqual(g(0x10000, 5, 5), "insert")  # u16 word test
        self.assertEqual(g(0, 0, 5), "exit")
        self.assertEqual(g(0, 5, 0), "exit")
        self.assertEqual(g(0, 5, 5), "insert")
        al = assets.fullscreen_align_4421b0
        # x=5 -> align 4; dx sar=7 -> (5+7+3)&~3-1 = 11; y sar=3 -> 12
        self.assertEqual(al(5, 0x00070000, 0x00030000), (4, 11, 12))
        # x=-1 movswl; align u16 0xfffc; right: (-1+0+3)&~3-1 = -1
        self.assertEqual(al(0xFFFF, 0, 0xFFFE0000), (0xFFFC, -1, -8))
        # x=8, dx sar=-2: (8-2+3)&~3-1 = 7
        self.assertEqual(al(8, 0xFFFE0000, 0x00010000), (8, 7, 4))
        en = assets.fullscreen_entry_4421b0
        r = en(0, 0x00030005, 0x00070000, 0x0009000A)
        self.assertEqual(r, {"action": "insert", "x_align": 4,
                             "right_minus1": 11, "y_shift": 12,
                             "row_count": 9})
        self.assertEqual(en(1, 0x30005, 0x70000, 0x9000A)["action"],
                         "clear_exit")
        self.assertEqual(en(0, 0x30005, 0x70000, 0x90000)["action"],
                         "exit")
        self.assertIsNone(en(0, 0x30005, 0x70000, 0x90000)["x_align"])

    def test_dirty_insert_442235(self):
        # slice 269: classify + recycle range + node source
        rc = assets.dirty_node_recycle_4422d3
        self.assertEqual(rc(0x4697B0), "pool")
        self.assertEqual(rc(0x4714AF), "pool")
        self.assertEqual(rc(0x4714B0), "free")
        self.assertEqual(rc(0x4697AF), "free")
        self.assertEqual(rc(0), "free")
        self.assertEqual(rc(0x12345678), "free")
        cl = assets.dirty_node_classify_442235
        # x_align beyond node right edge -> advance
        self.assertEqual(cl(10, 20, 25, 30), "advance")
        # signed: negative x_align < node_right -> not advance
        self.assertEqual(cl(-10, 20, -5, 30), "merge")
        # right edge before node x -> insert_before
        self.assertEqual(cl(50, 60, 10, 40), "insert_before")
        # overlap -> merge (incl. boundary equalities)
        self.assertEqual(cl(10, 20, 15, 25), "merge")
        self.assertEqual(cl(10, 20, 20, 25), "merge")
        self.assertEqual(cl(10, 20, 5, 10), "merge")
        self.assertEqual(cl(10, 20, 5, 9), "insert_before")
        ns = assets.dirty_node_source_442318
        self.assertEqual(ns(0x900), "pool")
        self.assertEqual(ns(0), "alloc8")

    def test_dirty_merge_442284(self):
        # slice 270: merge edge extends + splice step
        mg = assets.dirty_merge_edges_442284
        # left sub-branch: right inside node, x inside -> done unchanged
        self.assertEqual(mg(10, 20, 15, 18), (10, 20, False))
        # left sub-branch: x left of node -> extend left only
        self.assertEqual(mg(10, 20, 5, 18), (5, 20, False))
        # boundary: x_align == node_x -> unchanged
        self.assertEqual(mg(10, 20, 10, 18), (10, 20, False))
        # right branch: both edges extend
        self.assertEqual(mg(10, 20, 5, 25), (5, 25, True))
        # right branch: no extension needed
        self.assertEqual(mg(10, 20, 15, 20), (10, 20, True))
        # right branch: right edge equal -> keep (jle)
        self.assertEqual(mg(10, 20, 15, 21), (10, 21, True))
        sp = assets.dirty_splice_next_4422b5
        self.assertEqual(sp(25, 10, 30, 20), (False, 30))
        self.assertEqual(sp(5, 10, 30, 20), (True, 20))
        self.assertEqual(sp(10, 10, 30, 20), (True, 20))
        # unsigned next_right compare: 0xffff > 20 extends
        self.assertEqual(sp(25, 10, 0xFFFF, 20), (False, 0xFFFF))
        # smaller unsigned next_right keeps node right
        self.assertEqual(sp(25, 10, 15, 20), (False, 20))
        # stop compare is SIGNED: next_x=-5 (movswl) does not stop rm1=25
        self.assertEqual(sp(25, -5, 30, 20), (False, 30))

    def test_veh_handler_census_4421b0(self):
        # slice 271: handler families over both registry tables
        exe = (Path(__file__).resolve().parent.parent / "Jogo original"
               / "Enemy Infestation" / "Ei.exe")
        if not exe.exists():
            self.skipTest("Ei.exe not present")
        data = exe.read_bytes()
        entries = (assets.parse_registry_table(
            data, assets.REGISTRY_TABLE_VEH_VA)
            + assets.parse_registry_table(
                data, assets.REGISTRY_TABLE_VEH2_VA))
        self.assertEqual(len(entries), 51)
        cen = assets.veh_handler_census(data, entries)
        self.assertEqual(cen["gate3_a"], 1)
        self.assertEqual(cen["gate3_b"], 1)
        self.assertEqual(cen["stub0"], 3)
        self.assertEqual(cen["complex"], 46)
        self.assertEqual(cen["gate3_names"],
                         [b"vehMain", b"vehCrewTab"])
        self.assertEqual(cen["stub0_names"],
                         [b"vehMenuTab", b"vehHeads", b"vehScenarios"])
        # byte-pattern units
        kd = assets.veh_handler_kind
        self.assertEqual(kd(b"\x31\xc0\xc3" + bytes(13)), "stub0")
        ga = (b"\x66\x8b\x12\xb8\x01\x00\x00\x00\x66\x83\xfa\x03"
              b"\x74\x02\x31\xc0")
        self.assertEqual(kd(ga + bytes(8)), "gate3_a")
        gb = (b"\x66\x8b\x12\xb8\x01\x00\x00\x00\x66\x83\xfa\x03"
              b"\x74\x04\x8b\xc0")
        self.assertEqual(kd(gb + bytes(8)), "gate3_b")
        self.assertEqual(kd(bytes(16)), "complex")
        # je offset is exact: +3 variants are NOT gate3 (R1 pin)
        bad_a = (b"\x66\x8b\x12\xb8\x01\x00\x00\x00\x66\x83\xfa\x03"
                 b"\x74\x03\x31\xc0")
        self.assertEqual(kd(bad_a + bytes(8)), "complex")
        bad_b = (b"\x66\x8b\x12\xb8\x01\x00\x00\x00\x66\x83\xfa\x03"
                 b"\x74\x03\x8b\xc0")
        self.assertEqual(kd(bad_b + bytes(8)), "complex")
        # short inputs: no crash, stub0 still recognized at 3 bytes
        self.assertEqual(kd(b"\x31\xc0\xc3"), "stub0")
        self.assertEqual(kd(ga[:12]), "complex")
        # gate semantics: 1 iff block word == 3 (u16)
        gr = assets.veh_gate3_result
        self.assertEqual(gr(3), 1)
        self.assertEqual(gr(4), 0)
        self.assertEqual(gr(0), 0)
        # cmp $3,%dx is 16-bit: high dword bits ignored
        self.assertEqual(gr(0x10003), 1)

    def test_vehmap_dispatch_426e30(self):
        # slice 272: entry gate + word dispatch + case8 gate + JT
        g = assets.vehmap_gate_426e3a
        self.assertEqual(g(0, 9, 9), "proceed")        # gate word 0
        self.assertEqual(g(1, 0x0E, 0x1300), "exit0")  # word0 != 0x0f
        self.assertEqual(g(1, 0x0F, 0x1300), "proceed")
        self.assertEqual(g(1, 0x0F, 0x1B), "proceed")
        self.assertEqual(g(1, 0x0F, 0x1301), "exit0")
        self.assertEqual(g(0x10000, 9, 9), "proceed")  # u16 gate word
        dp = assets.vehmap_dispatch_426e76
        self.assertEqual(dp(8), 0)
        self.assertEqual(dp(15), 7)
        self.assertIsNone(dp(7))
        self.assertIsNone(dp(16))
        self.assertIsNone(dp(0))
        self.assertEqual(dp(0x10008), 0)  # 16-bit ax arithmetic
        self.assertEqual(assets.VEHMAP_JUMP_TABLE_426E10,
                         (0x426EE9, 0x426E93, 0x427030, 0x426F8F,
                          0x427101, 0x427111, 0x4270E3, 0x4270C5))
        c8 = assets.vehmap_case8_gate_426ee9
        self.assertEqual(c8(1, 5, 0), "to_426f56")
        self.assertEqual(c8(2, 0, 0), "to_426f28")
        self.assertEqual(c8(2, -3, 0), "to_426f28")
        self.assertEqual(c8(2, 5, 0x4), "to_426f28")
        self.assertEqual(c8(2, 5, 0), "full")
        self.assertEqual(c8(2, 5, 0x3), "full")

    def test_vehmap_cases_426e93(self):
        # slice 273: word9 gate + word10 drag + word14/15
        g9 = assets.vehmap_word9_gate_426ebe
        self.assertEqual(g9(0xFE, 0), "exit")       # flag bit0 clear
        self.assertEqual(g9(0x01, 1), "exit")       # state already set
        self.assertEqual(g9(0x01, 0), "set_state1")
        self.assertEqual(g9(0x03, 2), "exit")
        d10 = assets.vehmap_word10_drag_427030
        self.assertEqual(d10(0, 2, 0x10),
                         {"set_state2": False, "proceed": False})
        self.assertEqual(d10(1, 0, 0x10),
                         {"set_state2": False, "proceed": False})
        self.assertEqual(d10(1, 1, 0x0F),
                         {"set_state2": False, "proceed": False})
        self.assertEqual(d10(1, 1, 0x10),
                         {"set_state2": True, "proceed": True})
        self.assertEqual(d10(1, 2, 0),
                         {"set_state2": False, "proceed": True})
        # cmp $0xf,%eax is full-width: 0x10000 > 0xf (masked ax=0 would not set)
        self.assertEqual(d10(1, 1, 0x10000),
                         {"set_state2": True, "proceed": True})
        self.assertTrue(assets.vehmap_word14_gate_4270e3(0x1100))
        self.assertFalse(assets.vehmap_word14_gate_4270e3(0x1101))
        self.assertFalse(assets.vehmap_word14_gate_4270e3(0x110000))
        self.assertEqual(
            assets.vehmap_word15_args_4270c5(0xFFFE0000, 0x1234),
            (-2, 0x1234))
        self.assertEqual(
            assets.vehmap_word15_args_4270c5(0x00050000, 0x1FFFF),
            (5, 0xFFFF))

    def test_vehmap_cases134_426f56(self):
        # slice 274: word8 alt/tail + word11 gate + helper ranges
        alt = assets.vehmap_word8_alt_426f56
        self.assertEqual(alt(0xB), "skip_call")
        self.assertEqual(alt(0xA), "call_427af0")
        self.assertEqual(alt(0x1000B), "call_427af0")  # full dword cmp
        tail = assets.vehmap_tail_426f6d
        self.assertEqual(tail(0x1234),
                         {"state_4661c4": 0, "last_4609c8": 0x1234,
                          "ret": 1})
        self.assertEqual(tail(0x1FFFF)["last_4609c8"], 0xFFFF)
        gw = assets.vehmap_word11_gate_426f8f
        self.assertEqual(gw(0, 5, 1, 1, 0), "exit")       # pick fail
        self.assertEqual(gw(1, 0, 1, 1, 0), "exit")       # picked 0
        self.assertEqual(gw(1, 5, 0, 1, 0), "exit")       # validate ax 0
        self.assertEqual(gw(1, 5, 0x10000, 1, 0), "exit")  # ax-width
        self.assertEqual(gw(1, 5, 1, 0, 0), "exit")       # local0 0
        self.assertEqual(gw(1, 5, 1, 1, 0x4), "alt")      # flags & 0xc
        self.assertEqual(gw(1, 5, 1, 1, 0x3), "drag")
        rg = assets.vehmap_helper_range_427124
        self.assertEqual(rg(9), "eq_9")
        self.assertEqual(rg(8), "default")
        self.assertEqual(rg(0x1B), "eq_1b")
        self.assertEqual(rg(0x20), "default")
        self.assertEqual(rg(0x30), "digit")
        self.assertEqual(rg(0x39), "digit")
        self.assertEqual(rg(0x3A), "default")
        self.assertEqual(rg(0x1100), "eq_1100")
        self.assertEqual(rg(0x1300), "eq_1300")
        self.assertEqual(rg(0x1200), "default")
        self.assertEqual(rg(0x7100), "eq_7100")
        self.assertEqual(rg(0x7200), "eq_7200")
        self.assertEqual(rg(0x7201), "default")
        self.assertEqual(rg(0xFFFFFFFF), "default")

    def test_vehmap_word11_flow_426fc6(self):
        # slice 275: alt args + shared tail + flow sequences
        aa = assets.vehmap_word11_alt_args_426fed
        self.assertEqual(aa(0x111, 0x222, 0xFFFE),
                         {"call_4103b8_args": (0x222, -2),
                          "call_42a868_args": (0x111, 1)})
        self.assertEqual(aa(0x111, 0x222, 0x0005)["call_4103b8_args"],
                         (0x222, 5))
        self.assertEqual(aa(0x111, 0x222, 0x8000)["call_4103b8_args"],
                         (0x222, -32768))
        tl = assets.vehmap_word11_tail_42701b
        self.assertEqual(tl(0x1234, 1),
                         {"last_4609c8": 0x1234, "ret": 1})
        self.assertEqual(tl(0x1FFFF, 0),
                         {"last_4609c8": 0xFFFF, "ret": 0})
        fl = assets.vehmap_word11_flow_426fc6
        self.assertEqual(fl("drag"), ["drag_calls", "alt_body", "tail"])
        self.assertEqual(fl("alt"), ["alt_body", "tail"])
        self.assertEqual(fl("exit"), ["tail"])

    def test_vehmap_word10_drag_42706c(self):
        # slice 276: drag flow sequences + always-zero ret
        fl = assets.vehmap_word10_drag_flow_42706c
        r = fl(0)
        self.assertEqual(r["sequence"],
                         ["call_41f3e8", "call_41729c_a", "call_40508c",
                          "call_44fbb4", "call_44b2a4", "call_41f3e8_b",
                          "call_41729c_b", "exit0"])
        self.assertEqual(r["ret"], 0)
        r = fl(1)
        self.assertEqual(r["sequence"],
                         ["call_41f3e8", "call_41729c_a", "call_40508c",
                          "call_44fbb4", "call_44b2a4", "exit0"])
        self.assertEqual(r["ret"], 0)
        # test %ax,%ax is 16-bit: 0x10000 reads as zero -> full path
        r = fl(0x10000)
        self.assertEqual(len(r["sequence"]), 8)
        self.assertEqual(r["ret"], 0)

    def test_vehhelper_buckets_427199(self):
        # slice 277: digit/eq1300/eq9 buckets + epilogue gate
        dg = assets.vehhelper_digit_427199
        self.assertEqual(dg(1, 0x35, 0x20),
                         {"exit_default": True, "digit": None,
                          "call": None})
        self.assertEqual(dg(0, 0x35, 0x20),
                         {"exit_default": False, "digit": 5,
                          "call": "429448"})
        self.assertEqual(dg(0, 0x39, 0x00)["call"], "429494")
        self.assertEqual(dg(0, 0x30, 0x1F)["digit"], 0)
        self.assertEqual(dg(0x10000, 0x35, 0x20)["exit_default"], False)
        e13 = assets.vehhelper_eq1300_42721a
        self.assertEqual(e13(1), "call_43f14c")
        self.assertEqual(e13(0), "toggle_call")
        self.assertEqual(e13(0x10000), "toggle_call")  # ax-width
        e9 = assets.vehhelper_eq9_427249
        self.assertEqual(e9(0), "call_427368")
        self.assertEqual(e9(1), "call_pair")
        self.assertEqual(e9(0x10000), "call_427368")
        ep = assets.vehhelper_epilogue_427276
        self.assertTrue(ep(0))
        self.assertTrue(ep(1))
        self.assertFalse(ep(2))
        self.assertTrue(ep(-1))
        self.assertFalse(ep(0x10002))

    def test_vehhelper_toggle_eq1b_42728c(self):
        # slice 278: toggle on/off + eq_1b chain
        tg = assets.vehhelper_toggle_42728c
        self.assertEqual(tg(1, 5000, 1000, 777),
                         {"path": "on", "stored_f4": 5000,
                          "new_accum": 777, "word_45e14c": 1})
        # 16-bit test: 0x10000 low word zero -> off path
        r = tg(0x10000, 1500, 1000, 777)
        self.assertEqual((r["path"], r["new_accum"]), ("off", 1277))
        r = tg(0, 500, 1000, 777)  # delta wraps: (500-1000)&u32
        self.assertEqual(r["new_accum"],
                         (777 + ((500 - 1000) & 0xFFFFFFFF)) & 0xFFFFFFFF)
        self.assertEqual(r["word_45e14c"], 0)
        self.assertEqual(r["stored_f4"], 1000)
        eq = assets.vehhelper_eq1b_4271c3
        self.assertEqual(eq(1, -1, 1, 1), "clear_and_402f78")
        self.assertEqual(eq(0, -1, 0, 1), "call_41fe7c")
        self.assertEqual(eq(0, -1, 1, 0), "call_427368")
        self.assertEqual(eq(0, -1, 1, 1), "epilogue_only")
        self.assertEqual(eq(0, 3, 1, 0), "call_41fe7c")
        self.assertEqual(eq(0x10000, -1, 1, 1), "epilogue_only")

    def test_timer_arm_4440c4(self):
        # slice 279: arm gates + disarm accumulate + word store
        arm = assets.timer_arm_4440c4
        self.assertEqual(arm(1, 0xFFFFFFFF, 7, 1000),
                         {"armed": False, "stored_e10": None,
                          "stored_4715d4": None})
        self.assertFalse(arm(0, 0x1234, 7, 1000)["armed"])
        # slot compare is full-dword: 0xFFFF (low word -1) does NOT arm
        self.assertFalse(arm(0, 0xFFFF, 7, 1000)["armed"])
        self.assertTrue(arm(0, 0xFFFFFFFF, 7, 1000)["armed"])
        # word test is u16: 0x10000 low word 0 -> arms
        r = arm(0x10000, 0xFFFFFFFF, 0x1FFFF, 1000)
        self.assertEqual(r, {"armed": True, "stored_e10": 0xFFFF,
                             "stored_4715d4": 1000})
        r = arm(0, 0xFFFFFFFF, 2, 0x1_0000_0009)
        self.assertEqual(r["stored_4715d4"], 9)
        dis = assets.timer_disarm_4440ec
        self.assertEqual(dis(0xFFFFFFFF, 5000, 1000, 777),
                         {"fired": False, "new_e10": 0xFFFFFFFF,
                          "new_accum": 777})
        self.assertEqual(dis(0x1234, 5000, 1000, 777),
                         {"fired": True, "new_e10": 0xFFFFFFFF,
                          "new_accum": 4777})
        # wrap: now < start wraps delta u32
        r = dis(3, 500, 1000, 777)
        self.assertEqual(r["new_accum"],
                         (777 + ((500 - 1000) & 0xFFFFFFFF)) & 0xFFFFFFFF)
        self.assertEqual(assets.timer_word_store_444120(0x1ABCD), 0xABCD)
        self.assertEqual(assets.timer_word_store_444120(0), 0)

    def test_transition_gate_422ffc(self):
        # slice 280: shared gate + passthrough/zero returns
        gf = assets.transition_fire_422ffc
        self.assertFalse(gf(0, 0x500))
        self.assertFalse(gf(1, 0))
        self.assertTrue(gf(1, 0x500))
        # word test is u16: 0x10000 low word 0 -> no fire
        self.assertFalse(gf(0x10000, 0x500))
        self.assertTrue(gf(0x10001, 0x500))
        # ptr test is full-dword: 0x10000 nonzero -> fires
        self.assertTrue(gf(1, 0x10000))
        pr = assets.transition_ret_422ffc
        self.assertEqual(pr(True, 2, 0xABCD), 0xABCD)
        self.assertEqual(pr(False, 2, 0xABCD), 2)
        self.assertEqual(pr(False, 0x1_0000_0005, 0), 5)
        zr = assets.transition_ret_42303c
        self.assertEqual(zr(True, 0x77), 0x77)
        self.assertEqual(zr(False, 0x77), 0)

    def test_device_callees_4510c0(self):
        # slice 281: shared gate + flag stores + IAT identities
        exe = (Path(__file__).resolve().parent.parent / "Jogo original"
               / "Enemy Infestation" / "Ei.exe")
        if not exe.exists():
            self.skipTest("Ei.exe not present")
        data = exe.read_bytes()
        self.assertEqual(assets.pe_import_at(data, 0x4731CC),
                         ("KERNEL32.dll", "EnterCriticalSection"))
        self.assertEqual(assets.pe_import_at(data, 0x47320C),
                         ("KERNEL32.dll", "LeaveCriticalSection"))
        g = assets.device_gate_4510c0
        self.assertFalse(g(0, 0x500))
        self.assertFalse(g(1, 0))
        self.assertTrue(g(1, 0x500))
        self.assertFalse(g(0x10000, 0x500))   # u16 word test
        self.assertTrue(g(1, 0x10000))        # full-dword ptr test
        self.assertEqual(assets.device_set_word_4510c0("4510c0"), 0)
        self.assertEqual(assets.device_set_word_4510c0("451100"), 1)
        with self.assertRaises(ValueError):
            assets.device_set_word_4510c0("4511b8")
        self.assertEqual(assets.device_ret_4511b8(True, 0x77), 0x77)
        self.assertEqual(assets.device_ret_4511b8(False, 0x77), 0)

    def test_transition4_search_423060(self):
        # slice 282: fourth wrapper passthrough + gated search
        pr = assets.transition4_ret_423060
        self.assertEqual(pr(True, 0x111, 0x222), 0x222)
        self.assertEqual(pr(False, 0x111, 0x222), 0x111)
        sr = assets.transition_search_423084
        nodes = [(5, 0xA0, 0xE), (9, 0xB0, 0xE), (3, 0xC0, 0)]
        self.assertEqual(sr(0, 0x500, nodes, 9, 0x77),
                         {"outcome": "gated", "ret": 0})
        self.assertEqual(sr(1, 0, nodes, 9, 0x77)["outcome"], "gated")
        self.assertEqual(sr(1, 0x500, [(0, 0xA0, 0xE)], 0, 0x77),
                         {"outcome": "empty", "ret": 0})
        self.assertEqual(sr(1, 0x500, nodes, 9, 0x77),
                         {"outcome": "found", "ret": 0x77})
        self.assertEqual(sr(1, 0x500, nodes, 5, 0x77)["outcome"],
                         "found")
        self.assertEqual(sr(1, 0x500, nodes, 7, 0x77),
                         {"outcome": "not_found", "ret": 0})
        # terminator: match after next==0 node is unreachable
        nodes_t = [(5, 0xA0, 0), (9, 0xB0, 0xE)]
        self.assertEqual(sr(1, 0x500, nodes_t, 9, 0x77)["outcome"],
                         "not_found")
        # target compare is full arg vs zero-extended word
        self.assertEqual(sr(1, 0x500, nodes, 0x10009, 0x77)["outcome"],
                         "not_found")

    def test_list_unlink_4230c8(self):
        # slice 283: unlink search + mode predicates
        ul = assets.list_unlink_search_4230c8
        self.assertEqual(ul(0, [1, 2], 9, 0x77),
                         {"outcome": "empty", "index": None, "ret": 9})
        self.assertEqual(ul(0x500, [0xA, 0xB, 0xC], 0xB, 0x77),
                         {"outcome": "unlinked", "index": 1, "ret": 0x77})
        self.assertEqual(ul(0x500, [0xA], 0xA, 0)["index"], 0)
        r = ul(0x500, [0xA, 0xB], 0x99, 0x77)
        self.assertEqual((r["outcome"], r["ret"]), ("not_found", 0xB))
        # key compare is 32-bit register compare (truncates arg)
        r = ul(0x500, [0xB], 0x10000000B, 0x77)
        self.assertEqual(r["outcome"], "unlinked")
        r = ul(0x500, [0xB], 0x10000000C, 0x77)
        self.assertEqual(r["outcome"], "not_found")
        # data0 side is full-dword too: 0x1000B does not match 0xB
        self.assertEqual(ul(0x500, [0x1000B], 0xB, 0x77),
                         {"outcome": "not_found", "index": None,
                          "ret": 0x1000B})
        self.assertEqual(assets.mode_word_is_42310c(0x1E), 1)
        self.assertEqual(assets.mode_word_is_42310c(0x1F), 0)
        self.assertEqual(assets.mode_word_is_42310c(0x101E), 0)
        self.assertEqual(assets.mode_word_is_42310c(0x1001E), 1)
        ok = assets.mode_word_ok_423118
        self.assertEqual(ok(0x1F), 1)
        self.assertEqual(ok(0x1E), 1)
        self.assertEqual(ok(0x1D), 0)
        self.assertEqual(ok(0), 0)

    def test_device4_clamp_451158(self):
        # slice 284: value clamp buckets + flag path
        cl = assets.device4_clamp_451158
        self.assertEqual(cl(5), (0, "near"))
        self.assertEqual(cl(0), (0, "near"))
        self.assertEqual(cl(-5), ((-5) & 0xFFFFFFFF, "near"))
        self.assertEqual(cl(-1999), ((-1999) & 0xFFFFFFFF, "near"))
        self.assertEqual(cl(-2000), ((-2000) & 0xFFFFFFFF, "far_neg"))
        self.assertEqual(cl(-2001), ((-2001) & 0xFFFFFFFF, "far_neg"))
        self.assertEqual(cl(0x7FFFFFFF), (0, "near"))
        fp = assets.device4_flagpath_451158
        self.assertEqual(fp("far_neg", 0), "call_4510c0")
        self.assertEqual(fp("far_neg", 1), "call_4510c0")
        self.assertEqual(fp("near", 0), "call_451100")
        self.assertEqual(fp("near", 1), "skip")
        self.assertEqual(fp("near", 0x10000), "call_451100")

    def test_device_flagarg_451100(self):
        # slice 285: flag arg + vfunc args + passthrough ret
        fa = assets.device_flag_arg_451100
        self.assertEqual(fa(0), 0)
        self.assertEqual(fa(1), 1)
        self.assertEqual(fa(0xFFFF), 1)
        self.assertEqual(fa(0x10000), 0)   # u16 test
        self.assertEqual(fa(0x10001), 1)
        va = assets.device_vfunc_args_451100
        self.assertEqual(va(0x900, 0),
                         {"slot": 0x30, "stack_args": (0x900, 0, 0, 0)})
        self.assertEqual(va(0x900, 7),
                         {"slot": 0x30, "stack_args": (0x900, 0, 0, 1)})
        pr = assets.device_ret_451100
        self.assertEqual(pr(True, 0x111, 0x222), 0x222)
        self.assertEqual(pr(False, 0x111, 0x222), 0x111)

    def test_bucket427368_427368(self):
        # slice 286: gate + rect diff + signed halve + block gate
        self.assertTrue(assets.bucket427368_gate(0))
        self.assertFalse(assets.bucket427368_gate(1))
        self.assertTrue(assets.bucket427368_gate(0x10000))
        self.assertEqual(assets.bucket427368_mid(100, 30), (70, 70))
        self.assertEqual(assets.bucket427368_mid(30, 100),
                         ((30 - 100) & 0xFFFFFFFF, (30 - 100) & 0xFFFF))
        hv = assets.bucket427368_halve
        self.assertEqual(hv(0x000A0000, 0x00040000), 3)    # (10-4)/2
        self.assertEqual(hv(0x00040000, 0x000A0000), -3)   # (4-10)/2
        self.assertEqual(hv(0x00000000, 0x00030000), -1)   # -3/2 trunc
        self.assertEqual(hv(0x00050000, 0), 2)             # 5/2 trunc
        self.assertEqual(hv(0xFFFE0000, 0), -1)            # -2/2
        bl = assets.bucket427368_block
        self.assertTrue(bl(20, 10))
        self.assertFalse(bl(10, 20))
        self.assertFalse(bl(10, 10))       # jle equal skips
        self.assertTrue(bl(0xFFFF, 0xFFFE))  # -1 > -2 signed
        self.assertTrue(bl(0x7FFF, 0x8000))   # 32767 > -32768 signed

    def test_rect_producer_447b5c(self):
        # slice 287: flag-bit set + word6/word3 blocks at mask 1
        rp = assets.rect_producer_apply_447b5c
        self.assertEqual(rp(0xFE),
                         {"new_byte20": 0xFF, "blocks": ((6, 1), (3, 1))})
        self.assertEqual(rp(0x00)["new_byte20"], 0x01)
        self.assertEqual(rp(0x01)["new_byte20"], 0x01)
        self.assertEqual(rp(0x80)["new_byte20"], 0x81)
        # distinct from FUN_446c40 creation blocks ((4,0xffff),(3,1))
        self.assertEqual(rp(0)["blocks"], ((6, 1), (3, 1)))
        self.assertNotEqual(rp(0)["blocks"], ((4, 0xFFFF), (3, 1)))

    def test_apply_4484b4(self):
        # slice 288: dual rect copy + child order + preorder + tail
        cp = assets.apply_rect_copies_4484b4
        self.assertEqual(cp((1, 2, 3, 4)), ((1, 2, 3, 4), (1, 2, 3, 4)))
        self.assertEqual(cp((0x1FFFF, 2, 3, 4))[0], (0xFFFF, 2, 3, 4))
        self.assertEqual(cp((0x1FFFF, 2, 3, 4))[1], (0xFFFF, 2, 3, 4))
        self.assertEqual(assets.apply_children_order_4484b4(3), [0, 1, 2])
        self.assertEqual(assets.apply_children_order_4484b4(0), [])
        def nd(tag, children=None):
            return {"tag": tag, "children": children or []}
        tree = nd("r", [nd("a", [nd("a1"), nd("a2")]), nd("b")])
        self.assertEqual(assets.apply_preorder_448500(tree),
                         ["r", "a", "a1", "a2", "b"])
        self.assertEqual(assets.apply_preorder_448500(nd("x")), ["x"])
        self.assertEqual(assets.apply_tail_4484b4(0x1234), (0x1234, 3))
        self.assertEqual(assets.apply_tail_4484b4(0x1_0000_0005),
                         (5, 3))

    def test_crewphoto_42c0b4(self):
        # slice 326: outer/loads/cleanup/sel/inner/outcome/word gates
        ou = assets.crewphoto_outer_42c0b4
        self.assertEqual(ou(4), "load")
        self.assertEqual(ou(5), "clean")
        self.assertEqual(ou(3), "selpath")
        self.assertEqual(ou(26), "selpath")
        self.assertEqual(assets.crewphoto_loads_42c0b4(0x11, 0x22),
                         {0x4663C0: 0x11, 0x4663BC: 0x22})
        cl = assets.crewphoto_cleanup_42c0b4
        self.assertEqual(cl(0, 0), {"released_4411c4": [], "zeroed": []})
        self.assertEqual(cl(0x500, 0),
                         {"released_4411c4": [0x4663C0],
                          "zeroed": [0x4663C0]})
        self.assertEqual(cl(0, 0x600),
                         {"released_4411c4": [0x4663BC],
                          "zeroed": [0x4663BC]})
        self.assertEqual(cl(0x500, 0x600),
                         {"released_4411c4": [0x4663C0, 0x4663BC],
                          "zeroed": [0x4663C0, 0x4663BC]})
        sg = assets.crewphoto_sel_gates_42c0b4
        self.assertEqual(sg(0xFFFFFFFF, 0x500), "ret0_nosel")
        self.assertEqual(sg(0x500, 0), "ret0_gate")
        self.assertEqual(sg(0x500, 0x600), "proceed")
        self.assertEqual(assets.crewphoto_sel_gates_42c0b4(0xFFFFFFFF, 0),
                         "ret0_nosel")
        inn = assets.crewphoto_inner_42c0b4
        self.assertEqual(inn(3), "draw_42c1cd")
        self.assertEqual(inn(9), "case9_42c319")
        self.assertEqual(inn(12), "call_417180")
        self.assertEqual(inn(13), "call_4171b4")
        self.assertEqual(inn(26), "case26_42c2de")
        self.assertEqual(inn(2), "ret0")
        self.assertEqual(inn(7), "ret0")
        self.assertEqual(inn(14), "ret0")
        oc = assets.crewphoto_outcome_42c0b4
        self.assertEqual(oc(4, 0xFFFFFFFF, 0), {"case": "load", "ret": 1})
        self.assertEqual(oc(5, 0, 0), {"case": "clean", "ret": 1})
        self.assertEqual(oc(3, 0xFFFFFFFF, 0x500)["ret"], 0)
        self.assertEqual(oc(3, 0x500, 0)["ret"], 0)
        self.assertEqual(oc(3, 0x500, 0x600)["ret"], 1)
        self.assertEqual(oc(9, 0x500, 0x600)["ret"], 1)
        self.assertEqual(oc(26, 0x500, 0x600)["ret"], 1)
        self.assertEqual(oc(7, 0x500, 0x600)["ret"], 0)
        self.assertEqual(oc(14, 0x500, 0x600)["ret"], 0)
        wp = assets.crewphoto_word3_primary_42c0b4
        self.assertEqual(wp(0, 0x500), "alt_42c25c")
        self.assertEqual(wp(0x500, 0x500), "draw_448614_then_alt")
        self.assertEqual(wp(0x500, 0), "pack_draw_448614_then_alt")
        wa = assets.crewphoto_word3_alt_42c0b4
        self.assertEqual(wa(0, 0x500), "ret1_skip")
        self.assertEqual(wa(0x500, 0), "ret1_skip2")
        self.assertEqual(wa(0x500, 0x600), "draw2_448614_ret1")
        self.assertEqual(wa(0x10000, 0x600), "ret1_skip")
        self.assertEqual(assets.crewphoto_word9_42c0b4(1), "draw_405550_ret1")
        self.assertEqual(assets.crewphoto_word9_42c0b4(0xFE),
                         "call_42a868_ret1")
        self.assertEqual(assets.crewphoto_word26_42c0b4(0), "ret1_nophoto")
        self.assertEqual(assets.crewphoto_word26_42c0b4(0x500),
                         "call_448754_ret1")

    def test_crewweapphoto_42c3cc(self):
        # slice 327: case/outcome/center/word3/word9
        cs = assets.crewweapphoto_case_42c3cc
        self.assertEqual(cs(5), "early_ret0")
        self.assertEqual(cs(4), "early_ret0")
        self.assertEqual(cs(3), "photo_42c450")
        self.assertEqual(cs(9), "case9_42c4d0")
        self.assertEqual(cs(12), "call_417180")
        self.assertEqual(cs(13), "call_4171b4")
        self.assertEqual(cs(8), "ret0")
        self.assertIsNone(cs(14))
        oc = assets.crewweapphoto_outcome_42c3cc
        ok = (0x500, 0x600, 0x700)
        self.assertEqual(oc(4, *ok)["ret"], 0)
        self.assertEqual(oc(3, 0xFFFFFFFF, 0x600, 0x700)["ret"], 0)
        self.assertEqual(oc(3, 0x500, 0, 0x700)["ret"], 0)
        self.assertEqual(oc(3, 0x500, 0x600, 0)["ret"], 0)
        self.assertEqual(oc(3, *ok)["ret"], 1)
        self.assertEqual(oc(9, *ok)["ret"], 1)
        self.assertEqual(oc(12, *ok)["ret"], 1)
        self.assertEqual(oc(7, *ok)["ret"], 0)
        self.assertEqual(oc(14, *ok)["ret"], 0)
        cen = assets.crewweapphoto_center_42c3cc
        self.assertEqual(cen(0x00640000, 0x00140000, 0x00320000, 0x000A0000),
                         (20, 40))
        self.assertEqual(cen(0, 0x00030000, 0, 0), (0, 0xFFFF))
        self.assertEqual(assets.crewweapphoto_word3_42c3cc(0), "ret1_nophoto")
        self.assertEqual(assets.crewweapphoto_word3_42c3cc(0x500),
                         "pack_draw_ret1")
        self.assertEqual(assets.crewweapphoto_word9_42c3cc(),
                         {"find_41f024_arg": 0x21, "store": 0x460CA8,
                          "treefind_4482b4_head": 0x460C9C,
                          "apply_447db8_arg": 9, "refresh": "42aa6c",
                          "ret": 1})

    def test_butreact_42c558(self):
        # slice 328: case/ret/gates/loads/cleanup/word3/word9
        cs = assets.butreact_case_42c558
        self.assertEqual(cs(3), "word3_42c67b")
        self.assertEqual(cs(4), "load_42c582")
        self.assertEqual(cs(5), "clean_42c5ab")
        self.assertEqual(cs(7), "ret0")
        self.assertEqual(cs(9), "word9_42c5c3")
        self.assertIsNone(cs(10))
        rt = assets.butreact_ret_42c558
        self.assertEqual((rt(3), rt(6), rt(9), rt(99), rt(4)),
                         (1, 0, 1, 0, 1))
        gt = assets.butreact_gates_42c558
        self.assertEqual(gt(0xFFFFFFFF, 1, 0), "ret1_nosel")
        self.assertEqual(gt(0x80000000, 0, 0x500), "ret1_nosel")
        self.assertEqual(gt(5, 1, 0), "ret1_busy")
        self.assertEqual(gt(5, 0, 0), "ret1_nogate")
        self.assertEqual(gt(5, 0, 0x500), "proceed")
        self.assertEqual(gt(0, 0, 0x500), "proceed")
        self.assertEqual(assets.butreact_loads_42c558(0x11),
                         {0x4663CC: 0x11})
        self.assertEqual(assets.butreact_cleanup_42c558(),
                         {"released_4411c4": [0x4663CC],
                          "zeroed": [0x4663CC]})
        self.assertEqual(assets.butreact_word3_42c558(0x10, 0x1234),
                         {"store_4663c6": 0x2340,
                          "draw": "448614_4663cc_4663c4"})
        w9 = assets.butreact_word9_42c558
        self.assertEqual(w9(0x00060000, 0x00050000, 1, 0x100),
                         {"q1": 2, "q2plus1_clamped": 3, "final_ee": 3,
                          "store_ee": 3, "call_414bc4": True,
                          "store_4663c6": 0x300})
        self.assertEqual(w9(0x00060000, 0x00050000, 3, 0x100),
                         {"q1": 2, "q2plus1_clamped": 3, "final_ee": 0,
                          "store_ee": 0, "call_414bc4": False,
                          "store_4663c6": 0})
        self.assertEqual(
            w9(0x00060000, 0x00640000, 1, 0x100)["q2plus1_clamped"], 3)
        self.assertEqual(w9(0xFFFA0000, 0x00050000, 7, 0x100),
                         {"q1": -2, "q2plus1_clamped": -1, "final_ee": -1,
                          "store_ee": -1, "call_414bc4": False,
                          "store_4663c6": 0xFF00})

    def test_bighealth_42c6e0(self):
        # slice 329: case/outcome/loads/cleanup/gates/sprite/bar
        cs = assets.bighealth_case_42c6e0
        self.assertEqual((cs(3), cs(4), cs(5)), (3, 4, 5))
        self.assertIsNone(cs(6))
        oc = assets.bighealth_outcome_42c6e0
        self.assertEqual(oc(3), {"case": 3, "ret": 1})
        self.assertEqual(oc(5), {"case": 5, "ret": 1})
        self.assertEqual(oc(9), {"case": None, "ret": 0})
        ld = assets.bighealth_loads_42c6e0
        self.assertEqual(ld(1, 2, 3, 4, 5),
                         {0x4663D8: 1, 0x4663DC: 2, 0x4663E0: 3,
                          0x4663D4: 4, 0x4663D0: 5})
        cl = assets.bighealth_cleanup_42c6e0
        self.assertEqual(cl(0, 0, 0, 0, 0),
                         {"released_4411c4": [], "zeroed": []})
        self.assertEqual(cl(1, 0, 2, 0, 3),
                         {"released_4411c4": [0x4663D8, 0x4663E0, 0x4663D0],
                          "zeroed": [0x4663D8, 0x4663E0, 0x4663D0]})
        self.assertEqual(cl(0, 9, 0, 9, 0),
                         {"released_4411c4": [0x4663DC, 0x4663D4],
                          "zeroed": [0x4663DC, 0x4663D4]})
        dg = assets.bighealth_draw_gates_42c6e0
        self.assertEqual(dg(0xFFFFFFFF, 0x500), "ret1_nosel")
        self.assertEqual(dg(0x500, 0), "ret1_nogate")
        self.assertEqual(dg(0x500, 0x600), "proceed")
        sp = assets.bighealth_sprite_42c6e0
        self.assertEqual(sp(1, 0, 0), ("special", 0x4663D0))
        self.assertEqual(sp(1, 0, 5), ("band_low", 0x4663D8))
        self.assertEqual(sp(0, 0, 0), ("band_low", 0x4663D8))
        self.assertEqual(sp(1, 1, 0), ("band_low", 0x4663D8))
        self.assertEqual(sp(0, 0, 0x18), ("band_low", 0x4663D8))
        self.assertEqual(sp(0, 0, 0x19), ("band_mid", 0x4663DC))
        self.assertEqual(sp(0, 0, 0x45), ("band_mid", 0x4663DC))
        self.assertEqual(sp(0, 0, 0x46), ("band_high", 0x4663E0))
        self.assertEqual(sp(0, 0, 0xFFFFFFFF), ("band_low", 0x4663D8))
        bar = assets.bighealth_bar_42c6e0
        self.assertEqual(bar(0x00640000, 200, 50, 0x500),
                         {"pct": 50, "remaining": 50, "word6_store": 50,
                          "word2_store": 150, "draw": True})
        self.assertEqual(bar(0x00640000, 200, 0, 0x500)["pct"], 0)
        self.assertFalse(bar(0x00640000, 200, 0, 0x500)["draw"])
        self.assertFalse(bar(0x00640000, 200, 50, 0)["draw"])
        self.assertEqual(bar(0x00640000, 200, 0xFFFFFFF6, 0x500),
                         {"pct": -10, "remaining": 110,
                          "word6_store": 0xFFF6, "word2_store": 210,
                          "draw": True})
        self.assertEqual(bar(0x00640000, 200, 33, 0x500)["pct"], 33)

    def test_ecg_42c94c(self):
        # slice 330: case/outcome/loads/cleanup/timer/sprite/blink/phase
        cs = assets.ecg_case_42c94c
        self.assertEqual(cs(3), "ret1_noop")
        self.assertEqual(cs(4), "load_42c97b")
        self.assertEqual(cs(5), "clean_42c9e3")
        self.assertEqual(cs(11), "ret0")
        self.assertEqual(cs(12), "case12_42ca38")
        self.assertEqual(cs(13), "case13_42ca53")
        self.assertEqual(cs(15), "ret0")
        self.assertEqual(cs(16), "draw_42ca6f")
        self.assertIsNone(cs(17))
        oc = assets.ecg_outcome_42c94c
        self.assertEqual(oc(3, 0, 0xFFFFFFFF, 0), {"case": "ret1_noop",
                                                    "ret": 1})
        self.assertEqual(oc(4, 0, 0, 0)["ret"], 1)
        self.assertEqual(oc(6, 1, 5, 9)["ret"], 0)
        self.assertEqual(oc(16, 0, 5, 9)["ret"], 0)
        self.assertEqual(oc(16, 1, 0xFFFFFFFF, 9)["ret"], 0)
        self.assertEqual(oc(16, 1, 5, 0)["ret"], 0)
        self.assertEqual(oc(16, 1, 5, 9)["ret"], 1)
        self.assertEqual(oc(16, 0x10000, 5, 9)["ret"], 0)
        self.assertEqual(assets.ecg_loads_42c94c(1, 2, 3, 4),
                         {0x4663F4: 1, 0x4663F0: 2, 0x4663EC: 3,
                          0x4663E8: 4})
        self.assertEqual(assets.ecg_cleanup_42c94c(),
                         {"released_4411c4": [0x4663F4, 0x4663F0,
                                              0x4663EC, 0x4663E8],
                          "zeroed": [0x4663F4, 0x4663F0, 0x4663EC,
                                     0x4663E8],
                          "call_4480e0": True})
        self.assertEqual(assets.ecg_timer_42c94c(),
                         {"case12": {"fn": "422988", "arg": 0xE5,
                                     "store": 0x4663E4},
                          "case13": {"fn": "422c24", "arg": 0xE5,
                                     "arg2_global": 0x4663E4}})
        sp = assets.ecg_sprite_42c94c
        self.assertEqual(sp(5, 0, 0), 0x4663F4)
        self.assertEqual(sp(5, 1, 0), 0x4663EC)
        self.assertEqual(sp(0xFFFFFFFF, 0, 0), 0x4663F4)
        self.assertEqual(sp(0, 1, 9), 0x4663F0)
        self.assertEqual(sp(0, 0, 0), 0x4663E8)
        self.assertEqual(assets.ecg_blink_42c94c(100, 10),
                         {"rem": 0, "blink_draw": True})
        self.assertEqual(assets.ecg_blink_42c94c(101, 10),
                         {"rem": 1, "blink_draw": False})
        self.assertEqual(assets.ecg_phase_42c94c(100, 0x000A0000, 7),
                         {"word0_store": 0, "word4_store": 1,
                          "pack": (2, 1), "tick_inc": True})
        self.assertEqual(assets.ecg_phase_42c94c(103, 0x000A0000, 7),
                         {"word0_store": 3, "word4_store": 1,
                          "pack": (5, 1), "tick_inc": True})
        self.assertEqual(assets.ecg_phase_42c94c(100, 0xFFFE0000, 7),
                         {"word0_store": 100, "word4_store": 1,
                          "pack": (2, 1), "tick_inc": True})

    def test_head_42fafc(self):
        # slice 331: prelude/case/outcome/fnptr/load/clean/pack/gates/bars
        pr = assets.head_prelude_42fafc
        self.assertEqual(pr(0x13, 0x13), {"kind13": 1, "small": 1})
        self.assertEqual(pr(0x113, 0x14), {"kind13": 0, "small": 0})
        self.assertEqual(pr(0, 0x80000000)["small"], 1)
        self.assertEqual(pr(0x12, 0xFFFFFFFF)["small"], 1)
        cs = assets.head_case_42fafc
        self.assertEqual(cs(3), "draw_42fcf4")
        self.assertEqual(cs(4), "load_42fbca")
        self.assertEqual(cs(5), "clean_42fc40")
        self.assertEqual(cs(9), "word9_430208")
        self.assertEqual(cs(11), "word11_4301bb")
        self.assertEqual(cs(12), "call_417180_gate")
        self.assertEqual(cs(13), "call_4171b4_gate")
        self.assertEqual(cs(26), "word26_42ffd9")
        self.assertEqual(cs(27), "word27_4300ca")
        self.assertEqual(cs(6), "ret0")
        self.assertEqual(cs(28), "ret0")
        oc = assets.head_outcome_42fafc
        self.assertEqual(oc(3), {"case": "draw_42fcf4", "ret": 1})
        self.assertEqual(oc(27)["ret"], 1)
        self.assertEqual(oc(6)["ret"], 0)
        self.assertEqual(assets.head_fnptr_42fafc(1), 0x416728)
        self.assertEqual(assets.head_fnptr_42fafc(0x10000), 0x416724)
        ld = assets.head_load_42fafc
        self.assertEqual(ld(1, 9, 9, 9, 0x11, 0x22),
                         {"arg_448584": "44858c_result", "loaded": []})
        self.assertEqual(ld(0, 9, 0, 0, 0x11, 0x22),
                         {"arg_448584": "44dc6c_1_14",
                          "loaded": [(0x46132C, 0x11), (0x461330, 0x22)]})
        self.assertEqual(ld(0, 9, 0, 9, 0x11, 0x22)["loaded"],
                         [(0x46132C, 0x11)])
        cl = assets.head_clean_42fafc
        self.assertEqual(cl(1, 9, 1, 0),
                         {"freed_44dc8c": False,
                          "released_4411c4": [0x46132C],
                          "zeroed": [0x46132C]})
        self.assertTrue(cl(0, 9, 0, 0)["freed_44dc8c"])
        self.assertFalse(cl(0, 0, 0, 0)["freed_44dc8c"])
        self.assertEqual(assets.head_word3_snapword_42fafc(1), 2)
        self.assertIsNone(assets.head_word3_snapword_42fafc(0))
        pk = assets.head_word3_pack1_42fafc
        self.assertEqual(pk(0x00640000, 0x00140000, 0x00320000,
                            0x000A0000, 0), (57, 117))
        self.assertEqual(pk(0x00640000, 0x00140000, 0x00320000,
                            0x000A0000, 1), (56, 117))
        self.assertEqual(assets.head_word3_offset_42fafc(1, 0x00640000), 98)
        self.assertEqual(assets.head_word3_offset_42fafc(0, 0x00640000), 96)
        gc = assets.head_gatecall_42fafc
        self.assertEqual(gc(0, 9), "ret1_skip")
        self.assertEqual(gc(9, 0), "ret1_skip2")
        self.assertEqual(gc(9, 9), "call_ret1")
        w11 = assets.head_word11_42fafc
        self.assertEqual(w11(9, 9, 1), "draw_405550_ret1")
        self.assertEqual(w11(9, 9, 0), "ret1_nobit")
        self.assertEqual(w11(9, 9, 2), "ret1_nobit")
        w9 = assets.head_word9_42fafc
        self.assertEqual(w9(9, 9, 1, 0), "call_428168_ret1")
        self.assertEqual(w9(9, 9, 1, 1), "ret1_gate258")
        self.assertEqual(w9(9, 9, 0, 1), "call_42a868_ret1")
        ct = assets.head_counter_42fafc
        self.assertEqual(ct(2, 0, 0),
                         {"new_counter": 1, "branch": "draw_448754_bit",
                          "tail_443c5c": True})
        self.assertEqual(ct(1, 1, 0)["branch"], "draw_448754_258")
        self.assertFalse(ct(1, 1, 0)["tail_443c5c"])
        self.assertEqual(ct(1, 0, 1)["branch"], "draw_448754_1ac")
        self.assertEqual(ct(1, 0, 0)["branch"], "draw_448614_plain")
        self.assertEqual(ct(0, 0, 0)["branch"], "draw_448754_bit")
        self.assertFalse(ct(0, 0, 0)["tail_443c5c"])
        col = assets.head_color_42fafc
        self.assertEqual(col(0x18), 0x4F)
        self.assertEqual(col(0x19), 0x2C)
        self.assertEqual(col(0x45), 0x2C)
        self.assertEqual(col(0x46), 0x40)
        self.assertEqual(col(0xFFFFFFFF), 0x4F)
        self.assertEqual(assets.head_bar1_42fafc(0x00640000, 0x00320000, 50),
                         {"pct": 50, "pack18": (48, 50),
                          "pack1c": (48, 99), "dec_pack18_w0": 47,
                          "dec_pack1c_w0": 47})
        self.assertEqual(assets.head_bar2_42fafc(80, 100, 25),
                         {"pct2": 20, "pack18": (0, 98),
                          "pack1c": (20, 98)})

    def test_debug_42f06c(self):
        # slice 332: case/outcome/word3 constant call
        cs = assets.debug_case_42f06c
        self.assertEqual((cs(3), cs(4)), (3, 4))
        self.assertIsNone(cs(2))
        self.assertIsNone(cs(5))
        self.assertIsNone(cs(5))
        oc = assets.debug_outcome_42f06c
        self.assertEqual(oc(3), {"case": 3, "ret": 1})
        self.assertEqual(oc(4), {"case": 4, "ret": 1})
        self.assertEqual(oc(9), {"case": None, "ret": 0})
        self.assertEqual(assets.debug_word3_42f06c(),
                         {"fn": "44986c", "eax": 0xEE, "edx": 0x2C,
                          "ebx": 0x4662B0, "font_word4": 0x3AA4})

    def test_teamtab_42f0b4(self):
        # slice 333: case/outcome/global gate/loop1/apply/loop2
        cs = assets.teamtab_case_42f0b4
        self.assertEqual(cs(3), 3)
        self.assertIsNone(cs(4))
        self.assertIsNone(cs(9))
        oc = assets.teamtab_outcome_42f0b4
        self.assertEqual(oc(3), {"case": 3, "ret": 1})
        self.assertEqual(oc(4), {"case": None, "ret": 0})
        self.assertEqual(assets.teamtab_global_gate_42f0b4(0),
                         "ret1_noglobal")
        self.assertEqual(assets.teamtab_global_gate_42f0b4(0x500), "proceed")
        l1 = assets.teamtab_loop1_42f0b4
        self.assertEqual(l1([(10, 1), (11, 0), (12, 1)]),
                         {"assigned": [(0x130, 10), (0x131, 12)],
                          "end_slot": 0x132, "exit": "list_end"})
        self.assertEqual(l1([]),
                         {"assigned": [], "end_slot": 0x130,
                          "exit": "list_end"})
        self.assertEqual(l1([(7, 0), (8, 0)]),
                         {"assigned": [], "end_slot": 0x130,
                          "exit": "list_end"})
        big = l1([(1000 + i, 1) for i in range(20)])
        self.assertEqual(len(big["assigned"]), 12)
        self.assertEqual(big["assigned"][0], (0x130, 1000))
        self.assertEqual(big["assigned"][-1], (0x13B, 1011))
        self.assertEqual(big["end_slot"], 0x13C)
        self.assertEqual(big["exit"], "slot_overflow")
        self.assertEqual(assets.teamtab_apply_gate_42f0b4(0), "call_447b5c")
        self.assertEqual(assets.teamtab_apply_gate_42f0b4(1), "skip")
        self.assertEqual(assets.teamtab_apply_gate_42f0b4(0x10000), "call_447b5c")
        l2 = assets.teamtab_loop2_42f0b4
        self.assertEqual(l2(0x139, [1, 0, 1]),
                         {"cleared": [0x139, 0x13A, 0x13B],
                          "applied_447a90": [0x139, 0x13B],
                          "end_slot": 0x13C})
        self.assertEqual(l2(0x13C, [1]),
                         {"cleared": [], "applied_447a90": [],
                          "end_slot": 0x13C})
        self.assertEqual(l2(0x130, [])["cleared"],
                         list(range(0x130, 0x13C)))
        self.assertEqual(l2(0x130, [])["applied_447a90"], [])

    def test_teammember_42f1cc(self):
        # slice 334: case/outcome/load/clean/gatecall/word3/word9
        cs = assets.teammember_case_42f1cc
        self.assertEqual(cs(3), "draw_42f2a0")
        self.assertEqual(cs(4), "load_42f1f9")
        self.assertEqual(cs(5), "clean_42f225")
        self.assertEqual(cs(9), "word9_42f2e8")
        self.assertEqual(cs(10), "ret0")
        self.assertEqual(cs(12), "call_417180_gate")
        self.assertEqual(cs(13), "call_4171b4_gate")
        self.assertIsNone(cs(14))
        oc = assets.teammember_outcome_42f1cc
        self.assertEqual(oc(3), {"case": "draw_42f2a0", "ret": 1})
        self.assertEqual(oc(13)["ret"], 1)
        self.assertEqual(oc(8), {"case": "ret0", "ret": 0})
        self.assertEqual(oc(99)["ret"], 0)
        self.assertEqual(assets.teammember_load_42f1cc(),
                         {"alloc": "44dc6c(1,14)", "font": 0x3AA2})
        self.assertEqual(assets.teammember_clean_42f1cc(0), "ret1_skip")
        self.assertEqual(assets.teammember_clean_42f1cc(0x500),
                         "free_clear_ret1")
        gc = assets.teammember_gatecall_42f1cc
        self.assertEqual(gc(0, 9), "ret1_skip")
        self.assertEqual(gc(9, 0), "ret1_skip2")
        self.assertEqual(gc(9, 9), "call_ret1")
        w3 = assets.teammember_word3_42f1cc
        self.assertEqual(w3(0, 9, 0x10),
                         {"branch": "ret1_skip", "word2_plus2": None})
        self.assertEqual(w3(9, 0, 0x10),
                         {"branch": "ret1_skip2", "word2_plus2": None})
        self.assertEqual(w3(9, 9, 0x10),
                         {"branch": "draw_text_ret1", "word2_plus2": 0x12})
        self.assertEqual(w3(9, 9, 0xFFFE)["word2_plus2"], 0)
        w9 = assets.teammember_word9_42f1cc
        self.assertEqual(w9(9, 1, 0), "draw_405550_ret1")
        self.assertEqual(w9(9, 1, 1), "call_42a868_ret1")
        self.assertEqual(w9(9, 0, 0), "call_42a868_ret1")
        self.assertEqual(w9(9, 2, 0), "call_42a868_ret1")
        self.assertEqual(w9(0, 1, 0), "ret1_skip")

    def test_teammemberweap_42f370(self):
        # slice 335: case/outcome/word45/word3 chain/word9 seq
        cs = assets.teammemberweap_case_42f370
        self.assertEqual(cs(3), "draw_42f3c1")
        self.assertEqual(cs(4), "load_42f397")
        self.assertEqual(cs(5), "clean_42f3b2")
        self.assertEqual(cs(7), "ret0")
        self.assertEqual(cs(9), "word9_42f403")
        self.assertIsNone(cs(10))
        oc = assets.teammemberweap_outcome_42f370
        self.assertEqual(oc(3), {"case": "draw_42f3c1", "ret": 1})
        self.assertEqual(oc(6), {"case": "ret0", "ret": 0})
        self.assertEqual(oc(9), {"case": "word9_42f403", "ret": 1})
        self.assertEqual(oc(4)["ret"], 1)
        self.assertEqual(oc(5)["ret"], 1)
        self.assertEqual(oc(99)["ret"], 0)
        self.assertEqual(assets.teammemberweap_word45_42f370(),
                         {"word4": "4485d0_44858c_448584",
                          "word5": "448584_obj_0"})
        w3 = assets.teammemberweap_word3_42f370
        self.assertEqual(w3(0, 9, 9, 9), "ret1_skip")
        self.assertEqual(w3(0x100000000, 9, 9, 9), "ret1_skip")
        self.assertEqual(w3(9, 0, 9, 9), "ret1_skip2")
        self.assertEqual(w3(9, 9, 0, 9), "ret1_skip3")
        self.assertEqual(w3(9, 9, 9, 0), "ret1_skip4")
        self.assertEqual(w3(9, 9, 9, 9), "draw_448614_ret1")
        w9 = assets.teammemberweap_word9_42f370
        self.assertEqual(w9(0, 9, 9), {"branch": "ret1_skip", "seq": None})
        self.assertEqual(w9(9, 0, 9)["branch"], "ret1_skip2")
        self.assertEqual(w9(9, 9, 0)["branch"], "ret1_skip3")
        seq = w9(9, 9, 9)
        self.assertEqual(seq["branch"], "sequence_ret1")
        self.assertEqual(seq["seq"], assets.crewweapphoto_word9_42c3cc())
        self.assertEqual(seq["seq"]["apply_447db8_arg"], 9)

    def test_teamreact_42f47c(self):
        # slice 336: case/outcome/load/clean/word3/word9/word8
        cs = assets.teamreact_case_42f47c
        self.assertEqual(cs(3), "draw_42f528")
        self.assertEqual(cs(4), "load_42f4a8")
        self.assertEqual(cs(5), "clean_42f4f4")
        self.assertEqual(cs(6), "ret0")
        self.assertEqual(cs(8), "cycle_42f5b4")
        self.assertEqual(cs(9), "word9_42f56e")
        self.assertIsNone(cs(10))
        oc = assets.teamreact_outcome_42f47c
        self.assertEqual(oc(3), {"case": "draw_42f528", "ret": 1})
        self.assertEqual(oc(9)["ret"], 1)
        self.assertEqual(oc(7), {"case": "ret0", "ret": 0})
        self.assertEqual(oc(99)["ret"], 0)
        ld = assets.teamreact_load_42f47c
        words = [0x100 + i for i in range(8)]
        self.assertEqual(ld([0, 5, 0, 0, 9, 0, 0, 0], words),
                         [(0x466418, 0x100), (0x466420, 0x102),
                          (0x466424, 0x103), (0x46642C, 0x105),
                          (0x466430, 0x106), (0x466434, 0x107)])
        self.assertEqual(ld([1] * 8, words), [])
        cl = assets.teamreact_clean_42f47c
        self.assertEqual(cl([0, 5, 0, 0, 9, 0, 0, 0]),
                         {"released_4411c4": [0x46641C, 0x466428],
                          "zeroed": [0x46641C, 0x466428]})
        self.assertEqual(cl([0] * 8),
                         {"released_4411c4": [], "zeroed": []})
        w3 = assets.teamreact_word3_42f47c
        self.assertEqual(w3(0, 9, 2, 3)["branch"], "ret1_skip")
        self.assertEqual(w3(9, 0, 2, 3)["branch"], "ret1_skip2")
        self.assertEqual(w3(9, 9, 2, 3),
                         {"branch": "draw_448614_ret1", "index": 7,
                          "slot_addr": 0x466434})
        w9 = assets.teamreact_word9_42f47c
        self.assertEqual(w9(0, 9, 9),
                         {"branch": "ret1_nobit", "store_word_c": None})
        self.assertEqual(w9(1, 0, 9)["branch"], "ret1_skip")
        self.assertEqual(w9(1, 9, 0)["branch"], "ret1_skip2")
        self.assertEqual(w9(1, 9, 9),
                         {"branch": "store_refresh_ret1",
                          "store_word_c": 1})
        w8 = assets.teamreact_word8_42f47c
        self.assertEqual(w8(0, 9, 1, 2), {"branch": "ret1_skip"})
        self.assertEqual(w8(9, 0, 1, 2)["branch"], "ret1_skip2")
        self.assertEqual(w8(9, 9, 0, 2)["branch"], "ret1_skip3")
        self.assertEqual(w8(9, 9, 1, 2),
                         {"branch": "cycle_ret1", "inc_ee": 3,
                          "stored_ee": 3, "clear_word_c": True,
                          "call_414bc4": True})
        self.assertEqual(w8(9, 9, 1, 3),
                         {"branch": "cycle_ret1", "inc_ee": 4,
                          "stored_ee": 0, "clear_word_c": True,
                          "call_414bc4": False})
        self.assertEqual(w8(9, 9, 1, 0xFFFFFFFF)["inc_ee"], 0)
        self.assertFalse(w8(9, 9, 1, 0xFFFFFFFF)["call_414bc4"])
        self.assertEqual(w8(9, 9, 1, 1)["stored_ee"], 2)

    def test_cmdbut_42b69c(self):
        # slice 337: case/outcome/load/word3/9/12/13/8/15
        cs = assets.cmdbut_case_42b69c
        self.assertEqual(cs(3), "draw_42b92f")
        self.assertEqual(cs(4), "load_42b6e9")
        self.assertEqual(cs(5), "clean_42b720")
        self.assertEqual(cs(8), "word8_42b7d0")
        self.assertEqual(cs(9), "word9_42b73d")
        self.assertEqual(cs(12), "word12_42b771")
        self.assertEqual(cs(13), "word13_42b7ab")
        self.assertEqual(cs(15), "word15_42b84d")
        self.assertEqual(cs(10), "ret0")
        self.assertIsNone(cs(16))
        oc = assets.cmdbut_outcome_42b69c
        self.assertEqual(oc(3, 0), {"case": "pregate_ret0", "ret": 0})
        self.assertEqual(oc(4, 0), {"case": "load_42b6e9", "ret": 1})
        self.assertEqual(oc(3, 9)["ret"], 1)
        self.assertEqual(oc(6, 9), {"case": "ret0", "ret": 0})
        self.assertEqual(oc(15, 9, 1),
                         {"case": "word15_ret0_direct", "ret": 0})
        self.assertEqual(oc(15, 9, 0, 1)["case"], "word15_ret0_direct")
        self.assertEqual(oc(15, 9, 0, 0, 0)["case"], "word15_ret0_local")
        self.assertEqual(oc(15, 9, 0, 0, 1, 5, 6)["case"],
                         "word15_ret0_local")
        self.assertEqual(oc(15, 9, 0, 0, 1, 5, 5)["ret"], 1)
        self.assertEqual(assets.cmdbut_load_42b69c(0),
                         {"branch": "ret1_noalloc", "font": 0x3AA3})
        self.assertEqual(assets.cmdbut_load_42b69c(9),
                         {"branch": "store_ret1", "font": 0x3AA3,
                          "alloc_arg2": 0x10})
        w3 = assets.cmdbut_word3_42b69c
        self.assertEqual(w3(0, 7, 100, 50), {"branch": "ret1_skip"})
        self.assertEqual(w3(9, 0, 100, 50),
                         {"branch": "draw_ret1", "sprite": 0x466330,
                          "pack": (96, 0), "snap_word0": 46,
                          "snap_word4": 4, "call_44986c": (3, 4)})
        self.assertEqual(w3(9, 7, 100, 50)["sprite"], 0x46632C)
        self.assertEqual(w3(9, 7, 100, 50)["call_44986c"], (3, 11))
        self.assertEqual(assets.cmdbut_word9_42b69c(0),
                         {"branch": "ret1_nobit"})
        self.assertEqual(assets.cmdbut_word9_42b69c(1),
                         {"branch": "sound_store_ret1", "sound": 11,
                          "word_e": 1, "word_c": 1})
        w12 = assets.cmdbut_word12_42b69c
        self.assertEqual(w12(0, 1, 0), "ret1_nobit")
        self.assertEqual(w12(1, 0, 0), "ret1_noe")
        self.assertEqual(w12(1, 1, 5), "ret1_hasc")
        self.assertEqual(w12(1, 1, 0), "set_c_refresh_ret1")
        self.assertEqual(assets.cmdbut_word13_42b69c(0), "ret1_noc")
        self.assertEqual(assets.cmdbut_word13_42b69c(3),
                         "clear_c_refresh_ret1")
        w8 = assets.cmdbut_word8_42b69c
        self.assertEqual(w8(0, 4, 1, 5, 9),
                         {"clear_c_first": True, "store_4662a8": None,
                          "apply": "none", "clear_e": True})
        self.assertEqual(w8(1, 4, 1, 0, 9),
                         {"clear_c_first": False, "store_4662a8": 1,
                          "apply": "single", "clear_e": True})
        self.assertEqual(w8(1, 1, 1, 0, 0)["store_4662a8"], 4)
        self.assertEqual(w8(1, 1, 1, 0, 0)["apply"], "list")
        self.assertEqual(w8(1, 4, 0, 0, 9)["apply"], "none")
        w15 = assets.cmdbut_word15_42b69c
        self.assertEqual(w15(0, 5, 5, 9), {"branch": "ret0_local"})
        self.assertEqual(w15(9, 5, 6, 9), {"branch": "ret0_local"})
        self.assertEqual(w15(9, 5, 5, 9),
                         {"branch": "apply_ret1", "store_4662a8": 4,
                          "set_word_c": 1, "apply": "single",
                          "tail": "447e64_4482e4_443c5c64"})
        self.assertEqual(w15(9, 5, 5, 0)["apply"], "list")

    def test_commmsgs_42eb6c(self):
        # slice 338: case/outcome/load/clean/scroll/drawloop
        cs = assets.commmsgs_case_42eb6c
        self.assertEqual((cs(3), cs(4), cs(5)), (3, 4, 5))
        self.assertIsNone(cs(6))
        oc = assets.commmsgs_outcome_42eb6c
        self.assertEqual(oc(3), {"case": 3, "ret": 1})
        self.assertEqual(oc(5)["ret"], 1)
        self.assertEqual(oc(9), {"case": None, "ret": 0})
        ld = assets.commmsgs_load_42eb6c
        self.assertEqual(ld(1000, 20, 20),
                         {"store_466414": "443c6c(1000)",
                          "store_466338": 50, "store_466344": 1000,
                          "font": 0x3AA6})
        self.assertEqual(ld(0xFFFFFF9C, 20, 20)["store_466338"], -5)
        self.assertEqual(ld(0xFFFFFF9C, 20, 20)["store_466344"], -100)
        self.assertEqual(ld(0xFFFFFF9B, 20, 20)["store_466338"], -5)
        self.assertEqual(ld(0xFFFFFF9B, 20, 20)["store_466344"], -100)
        self.assertEqual(ld(100, 0xFFFC, 0xFFFC),
                         {"store_466414": "443c6c(1000)",
                          "store_466338": -25, "store_466344": 100,
                          "font": 0x3AA6})
        cl = assets.commmsgs_clean_42eb6c
        self.assertEqual(cl(0), {"released_443d84": [], "zeroed": [],
                                 "call_44e670": 0x460CB0})
        self.assertEqual(cl(0x500),
                         {"released_443d84": [0x466414],
                          "zeroed": [0x466414], "call_44e670": 0x460CB0})
        sc = assets.commmsgs_scroll_42ec70
        self.assertEqual(sc(5, 3), {"branch": "keep", "stored": 3})
        self.assertEqual(sc(3, 5),
                         {"branch": "set_count_minus1", "stored": 2})
        self.assertEqual(sc(0, 5), {"branch": "keep", "stored": 5})
        self.assertEqual(sc(0xFFFFFFFE, 5)["branch"], "keep")
        self.assertEqual(sc(5, 5),
                         {"branch": "set_count_minus1", "stored": 4})
        self.assertEqual(sc(0xFFFFFFFE, 0xFFFFFFFF),
                         {"branch": "keep", "stored": 0xFFFFFFFF})
        dl = assets.commmsgs_drawloop_42ec70
        self.assertEqual(dl(10, 35, 10), {"drawn": 4, "end_y": 40})
        self.assertEqual(dl(10, 35, 2), {"drawn": 2, "end_y": 20})
        self.assertEqual(dl(10, 0, 10), {"drawn": 0, "end_y": 0})
        self.assertEqual(dl(10, 35, 0), {"drawn": 0, "end_y": 0})
        self.assertEqual(dl(10, 30, 10), {"drawn": 3, "end_y": 30})
        self.assertEqual(dl(10, 0xFFFFFFFF, 2), {"drawn": 0, "end_y": 0})

    def test_filelist_4308c4(self):
        # slice 339: case/outcome/load/click/draw delegation
        cs = assets.filelist_case_4308c4
        self.assertEqual(cs(3), "draw_43094e")
        self.assertEqual(cs(4), "load_4308f4")
        self.assertEqual(cs(5), "ret1_noop")
        self.assertEqual(cs(7), "ret0")
        self.assertEqual(cs(9), "click_43096b")
        self.assertIsNone(cs(10))
        oc = assets.filelist_outcome_4308c4
        self.assertEqual(oc(5), {"case": "ret1_noop", "ret": 1})
        self.assertEqual(oc(3)["ret"], 1)
        self.assertEqual(oc(6), {"case": "ret0", "ret": 0})
        self.assertEqual(oc(99)["ret"], 0)
        ld = assets.filelist_load_4308c4
        self.assertEqual(ld(1000, 20, 20),
                         {"font": 0x3AA6, "store_46646c": 20,
                          "store_466328": 50, "store_466324": 1000})
        self.assertEqual(ld(0xFFFFFF9B, 20, 20)["store_466328"], -5)
        self.assertEqual(ld(100, 0xFFFC, 3),
                         {"font": 0x3AA6, "store_46646c": -4,
                          "store_466328": -25, "store_466324": -75})
        ck = assets.filelist_click_4308c4
        self.assertEqual(ck(0, 1, 55, 20, 3, 10)["branch"], "ret1_nobit")
        self.assertEqual(ck(1, 0, 55, 20, 3, 10)["branch"], "ret1_nogate")
        r = ck(1, 1, 55, 20, 3, 10)
        self.assertEqual((r["branch"], r["q"], r["sel"]),
                         ("select_ret1", 2, 5))
        self.assertEqual(r["text_offset"], 0xD)
        self.assertEqual(r["copy_dest"], 0x4663A2)
        self.assertEqual(ck(1, 1, 200, 20, 3, 10)["branch"], "ret1_range")
        self.assertEqual(ck(1, 1, -25, 20, 3, 10)["q"], -1)
        self.assertEqual(ck(1, 1, -25, 20, 3, 10)["sel"], 2)
        self.assertEqual(ck(1, 1, 140, 20, 3, 10)["branch"], "ret1_range")
        self.assertEqual(ck(1, 1, 0, 20, 0xFFFFFFF0, 10)["branch"],
                         "select_ret1")
        self.assertEqual(ck(1, 1, 0, 20, 0xFFFFFFF0, 10)["sel"],
                         0xFFFFFFF0)
        self.assertEqual(r["find_191_head"], 0x466380)
        self.assertEqual(r["find_1a1_head"], 0x466360)
        self.assertEqual(r["find_195_head_pair"], (0x466380, 0x466360))
        self.assertTrue(r["fmt_7e7"] and r["fmt_7e8"])
        dr = assets.filelist_draw_430838
        self.assertEqual(dr(5, 9, 35, 10, 10),
                         {"scroll": assets.commmsgs_scroll_42ec70(5, 9),
                          "loop": assets.commmsgs_drawloop_42ec70(
                              10, 35, 10),
                          "text_offset": 0xD})
        self.assertEqual(dr(5, 9, 35, 10, 10)["loop"],
                         {"drawn": 4, "end_y": 40})
        self.assertEqual(dr(5, 9, 35, 10, 10)["scroll"],
                         {"branch": "set_count_minus1", "stored": 4})

    def test_filestab_4305b0(self):
        # slice 340: case/outcome/word7/init/helper dicts
        cs = assets.filestab_case_4305b0
        self.assertEqual(cs(7), 7)
        self.assertIsNone(cs(3))
        self.assertIsNone(cs(8))
        self.assertIsNone(cs(6))
        oc = assets.filestab_outcome_4305b0
        self.assertEqual(oc(7), {"case": 7, "ret": 1})
        self.assertEqual(oc(3), {"case": None, "ret": 0})
        self.assertEqual(assets.filestab_word7_4305b0(),
                         {"toggle_fn": "42728c", "toggle_arg": 0,
                          "store_word_45e0f8": 0, "ret": 1})
        ini = assets.filestab_init_4305dc()
        self.assertEqual(ini["tick_store"], 0x46629C)
        self.assertEqual(ini["head_store"], 0x466334)
        self.assertEqual(ini["find_1a1_head"], 0x466360)
        self.assertEqual(ini["find_195_head"], 0x466360)
        self.assertEqual(ini["apply_447b5c_head"], 0x466360)
        self.assertEqual(ini["buf_call_arg"], 0x81)
        self.assertEqual(ini["str_push"], 0x45C698)
        h = assets.filestab_helper_43066c()
        self.assertEqual(h["head_store"], 0x466334)
        self.assertEqual(h["find_191_head"], 0x466380)
        self.assertTrue(h["byte_4663a2_clear"])
        self.assertEqual(assets.filestab_helper_4306c0(),
                         {"toggle_arg": 1, "call_43066c": True,
                          "call_42d594": True,
                          "tail_447b5c_head": 0x466380})
        self.assertEqual(assets.filestab_apply_tails_4306e0(),
                         {"4306e0": {"call_42d594": True,
                                     "tail_447b5c_head": 0x46635C},
                          "4306f0": {"call_42d594": True,
                                     "tail_447b5c_head": 0x46636C}})

    def test_menu_42a760(self):
        # slice 341: case/outcome/word6/helper gate
        cs = assets.menu_case_42a760
        self.assertEqual(cs(6), 6)
        self.assertIsNone(cs(5))
        self.assertIsNone(cs(7))
        oc = assets.menu_outcome_42a760
        self.assertEqual(oc(6), {"case": 6, "ret": 1})
        self.assertEqual(oc(3), {"case": None, "ret": 0})
        self.assertEqual(assets.menu_word6_42a760(0x1234),
                         {"value_422f18": 0x1234, "str_push": 0x45C6A8,
                          "find_head": 0x46636C, "find_id": 0x17F,
                          "apply": "4482e8"})
        hp = assets.menu_helper_42a79c
        self.assertEqual(hp(0, 0x77),
                         {"store_460ca8": 0x77, "branch": "refresh_only",
                          "find_arg": None, "apply_arg": None,
                          "refresh_42aa6c": True})
        self.assertEqual(hp(1, 0x77),
                         {"store_460ca8": 0x77, "branch": "apply_ret1",
                          "find_arg": 0x21, "apply_arg": 9,
                          "refresh_42aa6c": True})
        self.assertEqual(hp(0x10000, 0x77)["branch"], "refresh_only")

    def test_vehgate_42a74c(self):
        # slice 342: vehMain/vehCrewTab gate3 wrappers + stub0
        gm = assets.vehmain_gate_42a74c
        gc = assets.vehcrewtab_gate_42c0a0
        for fn in (gm, gc):
            self.assertEqual(fn(3), 1)
            self.assertEqual(fn(2), 0)
            self.assertEqual(fn(4), 0)
            self.assertEqual(fn(0x10003), 1)
            self.assertEqual(fn(0), 0)
            self.assertEqual(fn(3), assets.veh_gate3_result(3))
            self.assertEqual(fn(9), assets.veh_gate3_result(9))
        self.assertEqual(assets.vehstub0_ret(), 0)
        self.assertEqual(assets.vehstub0_ret(0x500, 0x600), 0)
        self.assertEqual(assets.vehstub0_ret(3), 0)

    def test_textedit_43bb8c(self):
        # slice 343: case/outcome/init/clean/word3/global/word9/word15/word17
        cs = assets.textedit_case_43bb8c
        self.assertEqual(cs(3), "draw_43bcbd")
        self.assertEqual(cs(4), "init_43bbd2")
        self.assertEqual(cs(5), "clean_43bc88")
        self.assertEqual(cs(6), "word6_43bd85")
        self.assertEqual(cs(7), "word7_43bd9e")
        self.assertEqual(cs(8), "ret0")
        self.assertEqual(cs(9), "word9_43bd53")
        self.assertEqual(cs(15), "word15_43bce1")
        self.assertEqual(cs(17), "word17_43bd6c")
        self.assertIsNone(cs(18))
        oc = assets.textedit_outcome_43bb8c
        self.assertEqual(oc(3, 0), {"case": "pregate_ret0", "ret": 0})
        self.assertEqual(oc(4, 0)["ret"], 1)
        self.assertEqual(oc(4, 0, 0),
                         {"case": "init_ret0_direct", "ret": 0})
        self.assertEqual(oc(15, 9, 1, 0),
                         {"case": "word15_ret0", "ret": 0})
        self.assertEqual(oc(15, 9, 1, 1)["ret"], 1)
        self.assertEqual(oc(8, 9), {"case": "ret0", "ret": 0})
        self.assertEqual(oc(6, 9)["ret"], 1)
        ini = assets.textedit_init_43bbd2
        self.assertEqual(ini(0, 1, 2, 3, 4, 5), {"branch": "ret0_direct"})
        r = ini(0x500, 0x111, 0, 0x222, 0x24, 0)
        self.assertEqual(r["f8"], 0xFF)
        self.assertEqual(r["f8_plus1_arg"], 0x100)
        self.assertEqual(r["f_10_metric"], 0x24)
        self.assertEqual(r["global_load"], "449da4_load")
        self.assertEqual(ini(0x500, 0x111, 7, 0x222, 0x24, 9)["f8"], 7)
        self.assertEqual(ini(0x500, 0x111, 7, 0x222, 0x24, 9)
                         ["global_load"], "skip")
        self.assertEqual(assets.textedit_clean_43bc88(0),
                         {"free_44dc8c": True, "store0_448584": True,
                          "release_449d6c": False, "zero_461894": False})
        self.assertTrue(assets.textedit_clean_43bc88(9)["release_449d6c"])
        self.assertEqual(assets.textedit_word3_43bbd2(0x500, 0x18),
                         {"call1": "44986c(2,0,state4)",
                          "state4": 0x500, "call2_dx": 0x18})
        gl = assets.textedit_global_461894_43bb8c
        self.assertEqual(gl(0, "word6"), "ret1_skip")
        self.assertEqual(gl(9, "word6"), "call_449d30_ret1")
        self.assertEqual(gl(9, "word7"), "call_449d50_ret1")
        self.assertEqual(assets.textedit_word9_43bb8c(0), "ret1_skip")
        self.assertEqual(assets.textedit_word9_43bb8c(1),
                         "call_43b900_blockplus2_ret1")
        w15 = assets.textedit_word15_43bb8c
        self.assertEqual(w15(0, 1, 1, 5, 7, 8),
                         {"branch": "ret0_local", "ret": 0})
        self.assertEqual(w15(1, 1, 0, 5, 7, 8),
                         {"branch": "call_43b788_ret1", "ret": 1})
        self.assertEqual(w15(1, 0, 1, 5, 7, 8),
                         {"branch": "call_43b97c_ret_result", "ret": 7})
        self.assertEqual(w15(1, 0, 0, 5, 7, 8),
                         {"branch": "call_43b818_ret_result", "ret": 8})
        self.assertEqual(w15(1, 1, 1, 5, 7, 8),
                         {"branch": "call_43b788_ret1", "ret": 1})
        self.assertEqual(assets.textedit_word17_43bb8c(0x77),
                         {"store_c": 0, "store_4": 0x77})

    def test_textbutton_4382b0(self):
        # slice 344: case/outcome/word9/getter/dec20/inc/dec1c/inc1c/thumb
        cs = assets.textbutton_case_4382b0
        self.assertEqual(cs(9), 9)
        self.assertIsNone(cs(3))
        self.assertIsNone(cs(10))
        oc = assets.textbutton_outcome_4382b0
        self.assertEqual(oc(9), {"case": 9, "ret": 1})
        self.assertEqual(oc(3), {"case": None, "ret": 0})
        self.assertEqual(assets.textbutton_word9_4382b0(0x1234),
                         {"store_word_at_4616dc": 1, "kind_dx": 0x1234})
        self.assertEqual(assets.textbutton_getter_4382ee(0x500), 0x500)
        d20 = assets.textbutton_dec20_4382fc
        self.assertEqual(d20(5), {"stored_20": 4, "call_43841c": True})
        self.assertEqual(d20(0)["stored_20"], 0)
        self.assertEqual(d20(0xFFFFFFFF)["stored_20"], 0xFFFFFFFF)
        inc = assets.textbutton_inc_43832c
        self.assertEqual(inc(10, 3, 5)["stored_20"], 6)
        self.assertEqual(inc(10, 3, 7)["stored_20"], 7)
        self.assertEqual(inc(10, 3, 0xFFFFFFFF)["stored_20"], 0)
        self.assertEqual(inc(3, 10, 5)["stored_20"], 5)
        d1c = assets.textbutton_dec1c_438368
        self.assertEqual(d1c(0, 3, 2),
                         {"branch": "tail_only", "stored_1c": 0,
                          "stored_20": 3, "adjusted": False})
        self.assertEqual(d1c(5, 3, 2),
                         {"branch": "dec_ret1", "stored_1c": 4,
                          "stored_20": 3, "adjusted": False})
        self.assertEqual(d1c(5, 1, 0),
                         {"branch": "dec_ret1", "stored_1c": 4,
                          "stored_20": 5, "adjusted": True})
        self.assertEqual(d1c(5, 10, 2)["stored_20"], 4)
        i1c = assets.textbutton_inc1c_4383be
        self.assertEqual(i1c(6, 3, 2, 0),
                         {"branch": "inc_ret1", "stored_1c": 4,
                          "stored_20": 5, "adjusted": True})
        self.assertEqual(i1c(3, 3, 2, 0)["branch"], "tail_only")
        self.assertEqual(i1c(4, 3, 2, 0),
                         {"branch": "tail_only", "stored_1c": 3,
                          "stored_20": 2, "adjusted": False})
        self.assertEqual(i1c(6, 3, 9, 0)["stored_20"], 5)
        th = assets.textbutton_thumb_43841c
        self.assertEqual(th(13, 3, 2, 0x00640000, 0x00140000),
                         {"word2": 16, "copy_2e": True,
                          "apply": "4484b4_448114_447de8"})
        self.assertEqual(th(13, 3, 0xFFFFFFFF, 0x00640000,
                            0x00140000)["word2"], 0)
        self.assertEqual(th(3, 3, 2, 0x00640000, 0x00140000)["word2"], 0)
        self.assertEqual(th(13, 3, 0, 0x00640000, 0x00140000)["word2"], 0)

    def test_scrollthumb_4384cc(self):
        # slice 345: case/outcome/init/clean/clear/press/word8/drag/keys
        cs = assets.scrollthumb_case_4384cc
        self.assertEqual(cs(4), "init_438511")
        self.assertEqual(cs(5), "clean_4385ad")
        self.assertEqual(cs(6), "ret0")
        self.assertEqual(cs(7), "clearfields_4385c4")
        self.assertEqual(cs(8), "word8_4386f2")
        self.assertEqual(cs(9), "press_4385f4")
        self.assertEqual(cs(10), "drag_43862e")
        self.assertEqual(cs(15), "keys_438714")
        self.assertIsNone(cs(16))
        self.assertIsNone(cs(3))
        oc = assets.scrollthumb_outcome_4384cc
        self.assertEqual(oc(9, 0), {"case": "pregate_ret0", "ret": 0})
        self.assertEqual(oc(4, 0)["ret"], 1)
        self.assertEqual(oc(4, 0, 0),
                         {"case": "init_ret0_direct", "ret": 0})
        self.assertEqual(oc(6, 9), {"case": "ret0", "ret": 0})
        self.assertEqual(oc(10, 9, 1, 1, 0),
                         {"case": "drag_ret0_direct", "ret": 0})
        self.assertEqual(oc(10, 9, 1, 0, 0)["ret"], 1)
        ini = assets.scrollthumb_init_438511
        self.assertEqual(ini(0, (1, 2, 3, 4), 9), {"branch": "ret0_direct"})
        r = ini(0x500, (0x11, 0x22, 0x33, 0x44), 0x77)
        self.assertEqual(r["packed_f0"], 0x11223344)
        self.assertEqual(r["f8_find"], 0x77)
        self.assertTrue(r["zeroed_word24"])
        self.assertEqual(assets.scrollthumb_clean_4385ad(),
                         {"free_44dc8c_ebx": True,
                          "store0_448584": True})
        self.assertEqual(assets.scrollthumb_clearfields_4385c4(),
                         {"zeroed_dwords": [0x1C, 0x20, 0xC, 0x18, 0x14],
                          "zeroed_word24": True})
        pr = assets.scrollthumb_press_4385f4
        self.assertEqual(pr(0, 10, 20), {"branch": "ret1_nobit"})
        self.assertEqual(pr(1, 10, 20),
                         {"branch": "press_ret1", "word24": 1,
                          "f18": 10, "f14": 20})
        self.assertEqual(assets.scrollthumb_word8_4386f2(0), "ret1_skip")
        self.assertEqual(assets.scrollthumb_word8_4386f2(1),
                         "clear_call43841c_ret1")
        dr = assets.scrollthumb_drag_43862e
        self.assertEqual(dr(0, 10, 30, 50, 10, 100, 0, 10, 50, 90, 5, 0),
                         {"branch": "ret1_skip"})
        self.assertEqual(dr(1, 10, 30, 50, 10, 100, 0, 10, 50, 90, 5, 0),
                         {"branch": "drag_thumb_skip_ret1",
                          "word28": 80})
        self.assertEqual(dr(1, 10, 30, 50, 10, 10, 0, 10, 50, 90, 5, 0)
                         ["word28"], 0)
        self.assertEqual(dr(1, 10, 30, 50, 10, 100, 40, 20, 50, 90, 5, 0)
                         ["word28"], 85)
        self.assertEqual(dr(1, 10, 30, 5, 10, 100, 0, 10, 50, 90, 5, 0)
                         ["branch"], "ret1_range")
        self.assertEqual(dr(1, 10, 30, 50, 10, 100, 30, 10, 50, 90, 5, 1),
                         {"branch": "drag_thumb_ret1", "word28": 80,
                          "thumb20": 30})
        self.assertEqual(dr(1, 0, 0, 0, 0, 10, 0, 10, 50, 90, 5, 1)
                         ["branch"], "ret0_direct")
        ky = assets.scrollthumb_keys_438714
        self.assertEqual(ky(0x25FF), "ret1_skip")
        self.assertEqual(ky(0x2600), "call_438368_dec1c_ret1")
        self.assertEqual(ky(0x2800), "call_4383c0_inc1c_ret1")
        self.assertEqual(ky(0x2700), "ret1_skip")
        self.assertEqual(ky(0xFFFF), "ret1_skip")

    def test_scrolledwin_43883c(self):
        # slice 346: case/outcome/init/clean/word3/frame2/click
        cs = assets.scrolledwin_case_43883c
        self.assertEqual(cs(3), "draw_438885")
        self.assertEqual(cs(4), "init_4389bd")
        self.assertEqual(cs(5), "clean_438a24")
        self.assertEqual(cs(6), "ret0")
        self.assertEqual(cs(9), "click_438959")
        self.assertIsNone(cs(10))
        oc = assets.scrolledwin_outcome_43883c
        self.assertEqual(oc(3, 0), {"case": "pregate_ret0", "ret": 0})
        self.assertEqual(oc(4, 0)["ret"], 1)
        self.assertEqual(oc(4, 0, 0),
                         {"case": "init_ret0_direct", "ret": 0})
        self.assertEqual(oc(9, 9, 1, 0),
                         {"case": "state8_ret0_direct", "ret": 0})
        self.assertEqual(oc(3, 9, 1, 0)["ret"], 0)
        self.assertEqual(oc(6, 9), {"case": "ret0", "ret": 0})
        ini = assets.scrolledwin_init_4389bd
        self.assertEqual(ini(0, 9), {"branch": "ret0_direct"})
        self.assertEqual(ini(0x500, 0x77),
                         {"branch": "init_ret1", "f0_obj": True,
                          "f4_find": 0x77, "f8": 0, "f_c": 0,
                          "f_1c": 0, "rect_14": True})
        self.assertEqual(assets.scrolledwin_clean_438a24(),
                         {"free_44dc8c_esi": True,
                          "store0_448584": True})
        w3 = assets.scrolledwin_word3_438885
        self.assertEqual(w3(0, False, 0, 5), {"branch": "ret0_direct"})
        self.assertEqual(w3(9, True, 0, 0),
                         {"branch": "skip1_frame1_skip"})
        self.assertEqual(w3(9, True, 0, 5),
                         {"branch": "skip1_frame1_call"})
        self.assertEqual(w3(9, False, 5, 0),
                         {"branch": "skip1_frame1_skip"})
        self.assertEqual(w3(9, False, 0, 5),
                         {"branch": "ret1_clear1c", "store_1c": 0})
        self.assertEqual(w3(9, False, 0xFFFFFFFF, 5)["branch"],
                         "ret1_clear1c")
        f2 = assets.scrolledwin_frame2_4388f8
        self.assertEqual(f2(30, 10, 5, 10, 20),
                         {"word0": 1, "word2": 304, "word4": 18,
                          "word6": 12})
        self.assertEqual(f2(5, 10, 5, 10, 20)["word2"], 0xFFB9)
        ck = assets.scrolledwin_click_438959
        self.assertEqual(ck(0, 15, 45, 5, 10, 100),
                         {"branch": "ret1_nobit"})
        self.assertEqual(ck(1, 0, 45, 5, 10, 100),
                         {"branch": "ret0_direct"})
        self.assertEqual(ck(1, 15, 45, 5, 10, 100),
                         {"branch": "click_ret1", "q": 2,
                          "stored_child_1c": 102})
        self.assertEqual(ck(1, 15, 205, 5, 10, 100)["branch"],
                         "ret1_range")
        self.assertEqual(ck(1, 15, 205, 5, 10, 100)["q"], 10)
        self.assertEqual(ck(1, 15, 0, 5, 10, 100),
                         {"branch": "click_ret1", "q": 0,
                          "stored_child_1c": 100})
        self.assertEqual(ck(1, 15, 45, 5, 2, 100)["branch"],
                         "ret1_range")

    def test_intro_43a80c(self):
        # slice 347: case/outcome/word9/JT/word26
        cs = assets.intro_case_43a80c
        self.assertEqual(cs(5), "ret1_noop")
        self.assertEqual(cs(9), "word9_43a8f6")
        self.assertEqual(cs(26), "word26_43a848")
        self.assertEqual(cs(3), "ret0")
        self.assertEqual(cs(10), "ret0")
        oc = assets.intro_outcome_43a80c
        self.assertEqual(oc(5)["ret"], 1)
        self.assertEqual(oc(26)["ret"], 1)
        self.assertEqual(oc(3), {"case": "ret0", "ret": 0,
                                 "tick_store_4670a8": True})
        self.assertTrue(oc(9)["tick_store_4670a8"])
        w9 = assets.intro_word9_43a8f6
        self.assertEqual(w9(2, 0x1234),
                         {"branch": "ret1_store0", "store_461728": 0})
        self.assertEqual(w9(3, 0x1234),
                         {"branch": "ret1_store_kind",
                          "store_461728": 0x1234})
        self.assertEqual(w9(3, 0x11234)["store_461728"], 0x1234)
        jt = assets.intro_jt_43a848
        self.assertEqual([jt(i) for i in range(9)],
                         ["call_439dd8", "call_439fc8_dx0",
                          "call_43a128", "call_43a258", "call_43a3a0",
                          "call_43a758", "ret1_noop", "call_439d54",
                          "call_43a574"])
        self.assertEqual(jt(9), "ret1_noop_range")
        self.assertEqual(jt(0xFFFFFFFF), "ret1_noop_range")
        r = assets.intro_word26_43a848(0x24, 0x500, 3)
        self.assertEqual(r["store_461830"], 0x24)
        self.assertEqual(r["call_4387ec_arg"], 0x500)
        self.assertEqual(r["jt"], "call_43a258")
        self.assertEqual(assets.intro_word26_43a848(0x24, 0x500, 6)["jt"],
                         "ret1_noop")

    def test_still_43aa88(self):
        # slice 348: entry gates/case/outcome/word26/word3
        cs = assets.still_case_43aa88
        self.assertEqual(cs(99, 8, 1), "ret1_entry_skip")
        self.assertEqual(cs(3, 9, 0), "ret1_entry_skip")
        self.assertEqual(cs(3, 9, 1), "draw_43ab03")
        self.assertEqual(cs(26, 9, 1), "load26_43aad0")
        self.assertEqual(cs(4, 9, 1), "ret0")
        self.assertEqual(cs(3, 0x100000009, 0x10001), "draw_43ab03")
        oc = assets.still_outcome_43aa88
        self.assertEqual(oc(99, 8, 1)["ret"], 1)
        self.assertEqual(oc(4, 9, 1), {"case": "ret0", "ret": 0,
                                       "gate_41fe5c": 1})
        self.assertEqual(oc(26, 9, 1, 0)["ret"], 1)
        self.assertEqual(oc(3, 9, 1)["ret"], 1)
        w26 = assets.still_word26_43aad0
        self.assertEqual(w26(0),
                         {"branch": "ret1_skip",
                          "store_46178c": "4482b4([461724],0x65)",
                          "store_46174c": "41fe5c()"})
        self.assertEqual(w26(0x500),
                         {"branch": "rect_ret1",
                          "store_46178c": "4482b4([461724],0x65)",
                          "store_46174c": "41fe5c()",
                          "rect_call": "448520([46178c],0x467098)"})
        self.assertEqual(w26(0x100000000),
                         {"branch": "ret1_skip",
                          "store_46178c": "4482b4([461724],0x65)",
                          "store_46174c": "41fe5c()"})
        w3 = assets.still_word3_43ab03
        self.assertEqual(w3(0), {"branch": "ret1_skip"})
        self.assertEqual(w3(0x500),
                         {"branch": "draw_448614_ret1",
                          "pack00": (0, 0)})

    def test_mission_43a92c(self):
        # slice 349: mission + missiontext cases/bodies
        cs = assets.mission_case_43a92c
        self.assertEqual(cs(99, 0), "ret1_entry_skip")
        self.assertEqual(cs(5, 1), "clean_43a984")
        self.assertEqual(cs(26, 1), "apply_43a95a")
        self.assertEqual(cs(3, 1), "ret0")
        oc = assets.mission_outcome_43a92c
        self.assertEqual(oc(99, 0)["ret"], 1)
        self.assertEqual(oc(3, 1), {"case": "ret0", "ret": 0})
        self.assertEqual(oc(5, 1)["ret"], 1)
        self.assertEqual(assets.mission_word5_43a984(0, 0),
                         {"release_450744": False, "zero_4670b0": False,
                          "release_4411c4": False, "zero_46174c": False})
        self.assertEqual(assets.mission_word5_43a984(9, 0),
                         {"release_450744": True, "zero_4670b0": True,
                          "release_4411c4": False, "zero_46174c": False})
        self.assertTrue(assets.mission_word5_43a984(0, 9)
                        ["release_4411c4"])
        w26 = assets.mission_word26_43a95a
        self.assertEqual(w26(2, 0),
                         {"apply_447b5c": True, "apply_447a90": False})
        self.assertEqual(w26(1, 5),
                         {"apply_447b5c": False, "apply_447a90": True})
        self.assertEqual(w26(2, 5),
                         {"apply_447b5c": True, "apply_447a90": True})
        mt = assets.missiontext_case_43a9c4
        self.assertEqual(mt(3, 0, 9), "ret1_entry_skip")
        self.assertEqual(mt(3, 1, 8), "ret1_entry_skip")
        self.assertEqual(mt(3, 1, 9), "draw_43aa50")
        self.assertEqual(mt(26, 1, 9), "load_43aa09")
        self.assertEqual(mt(4, 1, 9), "ret0")
        moc = assets.missiontext_outcome_43a9c4
        self.assertEqual(moc(99, 0, 9)["ret"], 1)
        self.assertEqual(moc(4, 1, 9), {"case": "ret0", "ret": 0})
        self.assertEqual(moc(26, 1, 9)["ret"], 1)
        lw26 = assets.missiontext_word26_43aa09
        self.assertEqual(lw26(0, 0),
                         {"font_arg": 0x3AA2, "store_4670b0": 0,
                          "call_4507c4": False, "branch": "ret1_skip"})
        self.assertEqual(lw26(0x500, 0x600),
                         {"font_arg": 0x500, "store_4670b0": 0x600,
                          "call_4507c4": True, "branch": "call_ret1"})
        self.assertEqual(assets.missiontext_word3_43aa50(0),
                         {"branch": "ret1_skip"})
        self.assertEqual(assets.missiontext_word3_43aa50(1),
                         {"branch": "draw_43af40_ret1",
                          "buf_size": 0x800, "rect_global": 0x4670A0})
        self.assertEqual(assets.missiontext_word3_43aa50(0x10000),
                         {"branch": "ret1_skip"})

    def test_playerlist_43acb8(self):
        # slice 350: entry gates/case/outcome/word26/word3
        cs = assets.playerlist_case_43acb8
        self.assertEqual(cs(26, 0, 9), "ret1_entry_skip")
        self.assertEqual(cs(3, 1, 8), "ret0_direct")
        self.assertEqual(cs(3, 1, 6), "draw_43ad30")
        self.assertEqual(cs(3, 1, 9), "draw_43ad30")
        self.assertEqual(cs(26, 1, 6), "load_43acfd")
        self.assertEqual(cs(4, 1, 9), "ret0")
        self.assertEqual(cs(3, 0x10001, 0x100000009), "draw_43ad30")
        oc = assets.playerlist_outcome_43acb8
        self.assertEqual(oc(26, 0, 9)["ret"], 1)
        self.assertEqual(oc(3, 1, 8), {"case": "ret0_direct", "ret": 0})
        self.assertEqual(oc(4, 1, 9), {"case": "ret0", "ret": 0})
        self.assertEqual(oc(26, 1, 6)["ret"], 1)
        self.assertEqual(assets.playerlist_word26_43acfd(0x500, 0x24),
                         {"store_461790": 0x500, "font": 0x3AA6,
                          "store_461830": 0x24})
        w3 = assets.playerlist_word3_43ad30
        self.assertEqual(w3(6, 1, 1, 5),
                         {"branch": "textpath_ret1", "fmt": 0x1774,
                          "buf": 0x467450, "size": 0x50})
        self.assertEqual(w3(9, 0, 0, 5),
                         {"branch": "draw9_ret1", "store_461838": 10,
                          "call_432d90": False, "apply_447b5c": False})
        self.assertTrue(w3(9, 0, 1, 5)["call_432d90"])
        self.assertFalse(w3(9, 0, 1, 5)["apply_447b5c"])
        self.assertTrue(w3(9, 1, 0, 5)["call_432d90"])
        self.assertTrue(w3(9, 1, 0, 5)["apply_447b5c"])
        self.assertFalse(w3(9, 1, 0, 1)["apply_447b5c"])
        self.assertFalse(w3(9, 1, 0, 0xFFFFFFFF)["apply_447b5c"])
        self.assertTrue(w3(9, 1, 0, 2)["apply_447b5c"])

    def test_dialoglist_43ae38(self):
        # slice 351: case state dispatch/outcome passthrough/caseA/BC seqs
        cs = assets.dialoglist_case_43ae38
        self.assertEqual(cs(4, 99), "font_tailcall")
        self.assertEqual(cs(3, 1), "caseA_43ae79")
        self.assertEqual(cs(3, 2), "caseB_43aec0")
        self.assertEqual(cs(3, 3), "tailcall")
        self.assertEqual(cs(3, 4), "caseC_43aeda")
        self.assertEqual(cs(3, 5), "caseA_43ae79")
        self.assertEqual(cs(3, 6), "tailcall")
        self.assertEqual(cs(3, 0), "tailcall")
        self.assertEqual(cs(3, 0xFFFFFFFF), "tailcall")
        self.assertEqual(cs(99, 1), "tailcall")
        self.assertEqual(cs(2, 1), "tailcall")
        oc = assets.dialoglist_outcome_43ae38
        self.assertEqual(oc(3, 1, 0),
                         {"case": "caseA_43ae79", "ret": 0})
        self.assertEqual(oc(4, 9, 1)["ret"], 1)
        self.assertEqual(oc(99, 9, 7)["ret"], 7)
        self.assertEqual(assets.dialoglist_caseA_43ae79(0),
                         {"branch": "tailcall_only"})
        self.assertEqual(assets.dialoglist_caseA_43ae79(9),
                         {"branch": "seq_tailcall_ret1",
                          "calls": ["43adc0", "4387a4", "439ab0",
                                    "43877c", "41ffe8"]})
        self.assertEqual(assets.dialoglist_caseBC_43aec0(),
                         {"caseB": ["43adc0", "439bfc"],
                          "caseC": ["43adc0", "439c8c"],
                          "tailcall": "43883c"})

    def test_butthumb_42e550(self):
        # slice 352: case/outcome/press/word8/drag head/branch/div/store
        cs = assets.butthumb_case_42e550
        self.assertEqual(cs(4), "ret1_noop")
        self.assertEqual(cs(5), "ret0")
        self.assertEqual(cs(7), "ret0")
        self.assertEqual(cs(8), "word8_42e9d0")
        self.assertEqual(cs(9), "press_42e57f")
        self.assertEqual(cs(10), "drag_42e5c4")
        self.assertIsNone(cs(11))
        self.assertIsNone(cs(12))
        oc = assets.butthumb_outcome_42e550
        self.assertEqual(oc(4), {"case": "ret1_noop", "ret": 1})
        self.assertEqual(oc(10)["ret"], 1)
        self.assertEqual(oc(6), {"case": "ret0", "ret": 0})
        self.assertEqual(oc(99)["ret"], 0)
        pr = assets.butthumb_press_42e57f
        self.assertEqual(pr(0, 10, 20), {"branch": "ret1_nobit"})
        self.assertEqual(pr(1, 10, 20),
                         {"branch": "press_ret1", "store_46640c": 10,
                          "store_word_466410": 1, "store_466408": 20})
        w8 = assets.butthumb_word8_42e9d0
        self.assertEqual(w8(0, 1, 1, 1, 1)["branch"], "call_42e094")
        self.assertEqual(w8(1, 1, 0, 0, 0)["branch"], "call_42dfb8")
        self.assertEqual(w8(0, 0, 0, 0, 0),
                         {"branch": "ret1_none", "pre": "447a84_store0"})
        self.assertEqual(w8(0, 0, 0, 0, 1)["branch"], "call_42e304")
        dh = assets.butthumb_drag_head_42e5c4
        self.assertEqual(dh(0, 100, 10, 50, 0, 0, 0, 0, 0),
                         {"branch": "ret1_skip"})
        self.assertEqual(dh(1, 100, 10, 50, 40, 5, 5, 999, 9),
                         {"branch": "drag_head_ret1", "delta": 90,
                          "word_a": 0})
        self.assertEqual(dh(1, 100, 10, 150, 40, 5, 5, 999, 9)
                         ["word_a"], 60)
        self.assertEqual(dh(1, 100, 10, 150, 40, 30, 20, 120, 40)
                         ["word_a"], 80)
        br = assets.butthumb_drag_branch_42e5c4
        self.assertEqual(br(1, 1, 1, 1, 1, 1, 1, 1), "A")
        self.assertEqual(br(0, 1, 1, 0, 0, 0, 0, 0), "B")
        self.assertEqual(br(0, 0, 1, 1, 0, 0, 0, 0), "C")
        self.assertEqual(br(0, 0, 0, 1, 1, 0, 0, 0), "D")
        self.assertEqual(br(0, 0, 0, 0, 1, 1, 0, 0), "E")
        self.assertEqual(br(0, 0, 0, 0, 0, 0, 1, 1), "F")
        self.assertEqual(br(0, 0, 0, 0, 0, 1, 0, 1), "F")
        self.assertEqual(br(0, 0, 0, 0, 0, 0, 0, 1), "G")
        self.assertEqual(br(0, 0, 0, 0, 0, 0, 0, 0), "none")
        self.assertEqual(assets.butthumb_thumb_div_42e5c4(30, 2, 50, 10),
                         1)
        self.assertEqual(assets.butthumb_thumb_div_42e5c4(30, 3, 50, 10),
                         2)
        self.assertEqual(assets.butthumb_thumb_div_42e5c4(-30, 2, 50, 10),
                         -1)
        ds = assets.butthumb_drag_store_42e5c4
        self.assertIsNone(ds(10, 10, 30, 50, 10))
        self.assertIsNone(ds(5, 10, 30, 50, 10))
        self.assertEqual(ds(25, 10, 30, 50, 10), 11)
        self.assertEqual(ds(0xFFFFFFFF, 10, 30, 50, 10), None)

    def test_draincallers_4423a4(self):
        # slice 353: drain caller census + arg provenance
        self.assertEqual(assets.draincall_sites_4423a4(),
                         [0x4028DE, 0x438225])
        self.assertEqual(
            assets.draincall_frame_4028de(0x111, 0x222, 0x333),
            {"eax_global": 0x464340, "eax_value": 0x333,
             "ebx_from_405070": 0x111, "edx_from_448530": 0x222,
             "bracket": "445994_begin_end"})
        self.assertEqual(
            assets.draincall_frame_4028de(0x100000111, 0, 0)
            ["ebx_from_405070"], 0x111)
        self.assertEqual(assets.draincall_loop_438225(),
                         {"eax_global": 0x461CBC,
                          "ebx_addr": 0x4616E0, "edx_addr": 0x4616E4,
                          "after": "445994(0x469010,1)"})

    def test_siblingheads_41b8f0(self):
        # slice 354: sibling heads init/timer/teardown/cleanup/flows/refresh/rebuild
        info = assets.sibling_heads_info_41b8f0()
        self.assertEqual(info["pre_global"], 0x465550)
        self.assertEqual(info["pre_call"], ("44ab90", 0x45C2F0, 0x45F3FC))
        self.assertEqual(info["init_order"],
                         (0x465554, 0x46556C, 0x46553C, 0x465580))
        self.assertEqual(info["flags"], 4)
        self.assertEqual(info["fields"][0x465554],
                         (0x46555C, 0x465560, 0x465564))
        self.assertEqual(info["fields"][0x46556C],
                         (0x465574, 0x465578, 0x46557C))
        self.assertEqual(info["fields"][0x46553C],
                         (0x465544, 0x465548, 0x46554C))
        self.assertEqual(info["fields"][0x465580],
                         (0x465588, 0x46558C, 0x465590))
        self.assertEqual(assets.sibling_init_41ba90(0),
                         {"store_465568": 0, "branch": "fail_44ad44_ret"})
        self.assertEqual(assets.sibling_init_41ba90(0x500)["branch"],
                         "call_41bb50_ret0")
        self.assertEqual(assets.sibling_teardown_41bac8(0),
                         {"free_443d84": False, "zero_465568": False,
                          "eaac_calls": ((0x465580, 0x41C494),
                                         (0x465554, 0x41C494),
                                         (0x46559C, 0x41DF2C)),
                          "clear_e670": (0x46556C, 0x46553C),
                          "store_4600c0": 0x63, "tail": "41bfd0"})
        self.assertTrue(assets.sibling_teardown_41bac8(9)["free_443d84"])
        self.assertFalse(assets.sibling_teardown_41bac8(0x100000000)
                         ["free_443d84"])
        self.assertEqual(assets.sibling_cleanup_41bfd0(),
                         {"memsets": ((0x464EC0, 0x678),
                                      (0x464CE0, 0x1E0), (0x465772, 0x2E)),
                          "clear_46556c": True})
        self.assertTrue(assets.sibling53c_bitgate_41c26c(2))
        self.assertFalse(assets.sibling53c_bitgate_41c26c(1))
        self.assertTrue(assets.sibling53c_bitgate_41c26c(0xFF))
        self.assertEqual(assets.sibling_flow_41c514(1, 2),
                         {"branch": "ret_immediate"})
        self.assertEqual(assets.sibling_flow_41c514(0, 2),
                         {"branch": "flow", "remove_46553c": True,
                          "insert_465580": True, "remove_465554": True,
                          "tail": "431b4c"})
        self.assertFalse(assets.sibling_flow_41c514(0, 0)
                         ["remove_46553c"])
        self.assertFalse(assets.sibling_flow_41c514(0x10000, 0)
                         ["branch"] == "ret_immediate")
        self.assertEqual(assets.sibling580_destroy_41c4fb(),
                         {"remove_44e804_head": 0x465580,
                          "then_free": "44dc8c"})
        rf = assets.list53c_refresh_41c5b4
        self.assertEqual(rf([(1, 10, 5, 20)]), [(15, True)])
        self.assertEqual(rf([(1, 10, 5, 12)]), [(12, True)])
        self.assertEqual(rf([(1, 0, 12, 20)]), [(12, False)])
        self.assertEqual(rf([(1, 0, 0xFFFFFFFF, 20)]), [(-1, False)])
        self.assertEqual(rf([(1, 1, 0x7FFFFFFF, 20)]),
                         [(-2147483648, True)])
        words = [0] * 15
        words[2] = 0x10
        words[3] = 7
        bits = [0] * 15
        bits[3] = 1
        acts = assets.soundlist_rebuild_41bdb4(words, bits, [100], 3,
                                               [0x1234], [True])
        self.assertEqual(acts[:4], [("skip", 0), ("skip", 1),
                                    ("consume", 2, 33, 0x1234),
                                    ("insert", 3, 7, True)])
        self.assertEqual(len(acts), 15)
        w2 = [0] * 15
        w2[0] = 9
        b2 = [0] * 15
        b2[0] = 1
        self.assertEqual(
            assets.soundlist_rebuild_41bdb4(w2, b2, [], 3, [], [False]),
            [("insert", 0, 9, False), ("assert_fail", 0)])
        w3 = [0] * 15
        w3[0] = 0x10
        self.assertEqual(
            assets.soundlist_rebuild_41bdb4(w3, b2, [5], 0, [1], []),
            [("fault_div0", 0)])
        si = assets.soundinsert_loop_41bf67
        self.assertEqual(si(3, [True, True, False, True]),
                         {"inserted": 2, "failed_at": 2,
                          "exhausted": False})
        self.assertEqual(si(2, [True, True, True]),
                         {"inserted": 2, "failed_at": None,
                          "exhausted": False})
        self.assertEqual(si(0x8000, [True, True]),
                         {"inserted": 2, "failed_at": None,
                          "exhausted": True})

    def test_present_445994(self):
        # slice 355: present ptr/flip/record offset/case/outcome + [464340]
        self.assertEqual(assets.present_ptr_405070(), 0x464334)
        self.assertEqual(assets.present_flip_next_440394(0), 1)
        self.assertEqual(assets.present_flip_next_440394(1), 0)
        self.assertEqual(assets.present_flip_next_440394(0x1FF), 0xFE)
        off = assets.present_record_offset_445994
        self.assertEqual(off(0, 0), 0x86)
        self.assertEqual(off(1, 0), 0x94)
        self.assertEqual(off(0, 1), 0x94)
        self.assertEqual(off(1, 1), 0x86)
        self.assertEqual(off(0, 0x100000000), 0x86)
        cs = assets.present_case_445994
        self.assertEqual(cs(True, 0x20, 5, True), "ret0_empty")
        self.assertEqual(cs(False, 0x1F, 5, True), "next_skip_flags")
        self.assertEqual(cs(False, 0x20, 0, True), "next_skip_word")
        self.assertEqual(cs(False, 0x20, 0x10000, True), "next_skip_word")
        self.assertEqual(cs(False, 0x20, 5, False), "next_skip_overlap")
        self.assertEqual(cs(False, 0xFF, 5, True), "present_441208")
        self.assertEqual(assets.present_outcome_445994(),
                         {"ret": 0, "zero_47168c": True})
        self.assertEqual(assets.mapsurface_global_40475b(0),
                         {"store_464340": 0, "fail": True})
        self.assertEqual(assets.mapsurface_global_40475b(0x100000500),
                         {"store_464340": 0x500, "fail": False})

    def test_present441208_441208(self):
        # slice 356: defaults/case precedence/offsets/rows/rowcopy
        self.assertEqual(assets.present441208_defaults(0, 0, 0x500),
                         {"rectB": 0x500, "rectC": 0x461D84})
        self.assertEqual(assets.present441208_defaults(7, 9, 0x500),
                         {"rectB": 7, "rectC": 9})
        cs = assets.present441208_case
        self.assertEqual(cs(False, True, True, False, False),
                         {"steps": ["vfunc1c_ret0"], "branch": "vfunc1c"})
        self.assertEqual(cs(True, False, False, True, False),
                         {"steps": ["pack44b0b0_call442140",
                                    "failA_44ad44"], "branch": "failA"})
        self.assertEqual(cs(False, False, True, False, True)["branch"],
                         "failS")
        self.assertEqual(cs(False, False, False, True, True),
                         {"steps": ["failA_44ad44"], "branch": "failA"})
        self.assertEqual(cs(False, False, True, False, False)["branch"],
                         "main_rows_bytewise")
        self.assertEqual(cs(False, True, False, False, False)["branch"],
                         "main_rows_aligned")
        self.assertEqual(cs(False, False, False, False, False)["branch"],
                         "main_rows_plain")
        self.assertEqual(
            assets.present441208_offsets(-5, 10, 100, 1000, 7, 3, 50, 200),
            {"src_off": 1995, "dst_off": 357})
        rw = assets.present441208_rows
        self.assertEqual(rw(3), {"rows": 3, "copies": 3,
                                 "nonterminating": False})
        self.assertEqual(rw(0)["copies"], 0)
        self.assertEqual(rw(0xFFFFFFFF),
                         {"rows": -1, "copies": None,
                          "nonterminating": True})
        self.assertEqual(rw(0x100000005)["copies"], 5)
        rc = assets.present441208_rowcopy
        self.assertEqual(rc(37, "plain"),
                         {"variant": "plain", "words": 9, "bytes": 1})
        self.assertEqual(rc(37, "bytewise"),
                         {"variant": "bytewise", "bytes": 37})
        self.assertEqual(rc(-1, "bytewise"),
                         {"variant": "bytewise", "bytes": None})
        self.assertEqual(rc(37, "aligned"),
                         {"variant": "aligned", "words": 9, "bytes": 1})

    def test_fulldrain_442140(self):
        # slice 357: gate wrapper/sites/alt/try-both
        fd = assets.fulldrain_442140
        self.assertEqual(fd(1, 0x500),
                         {"gate": "clear_skip", "surface": None,
                          "ret": 0})
        self.assertEqual(fd(0, 0x500),
                         {"gate": "insert", "surface": 0x4714B0,
                          "ret": 0x500})
        self.assertEqual(fd(0x10000, 7)["gate"], "insert")
        self.assertEqual(fd(0, 0x100000500)["ret"], 0x500)
        self.assertEqual(assets.fulldrain_sites_442140(),
                         [0x4024D5, 0x420A3D, 0x421BFC, 0x4381EF,
                          0x44126D, 0x44170B])
        self.assertEqual(assets.fulldrain_alt_442170(0x777),
                         {"surface": 0x4714C4, "ret": 0x777})
        tr = assets.fulldrain_try_442188
        self.assertEqual(tr(5, 9), {"ret": 5, "tried_second": False})
        self.assertEqual(tr(0, 9), {"ret": 9, "tried_second": True})
        self.assertEqual(tr(0x100000000, 9),
                         {"ret": 9, "tried_second": True})

    def test_release_440500(self):
        # slice 358: census/callshape/cleanup gates + s261 passthrough
        sites = assets.release_sites_440500()
        self.assertEqual(len(sites), 32)
        self.assertEqual(sites[0], 0x4411BA)
        self.assertEqual(sites[-1], 0x443168)
        self.assertIn(0x4414A8, sites)
        self.assertIn(0x44132F, sites)
        self.assertEqual(assets.release_callshape_440500(),
                         {"slot": 0x80, "push_order": (0, "this"),
                          "preserves": ("ecx", "edx")})
        cl = assets.release_cleanup_441208
        self.assertEqual(cl(0, 0),
                         {"release_nodeA28": False,
                          "release_surf28": False})
        self.assertEqual(cl(9, 0),
                         {"release_nodeA28": True,
                          "release_surf28": False})
        self.assertEqual(cl(0, 9),
                         {"release_nodeA28": False,
                          "release_surf28": True})
        self.assertEqual(cl(0x100000000, 0x100000009),
                         {"release_nodeA28": False,
                          "release_surf28": True})
        self.assertEqual(assets.release_dispatch_440500(0x100000500),
                         0x500)

    def test_init510_440510(self):
        # slice 359: accessor/expand/setup/case/shutdown
        self.assertEqual(assets.table4690a0_ptr_440590(), 0x4690A0)
        ex = assets.expand3to4_4405bc
        self.assertEqual(ex(bytes(range(12)), 0, 2),
                         [(0, 1, 2, 1), (3, 4, 5, 1)])
        self.assertEqual(ex(bytes(range(12)), 1, 1), [(3, 4, 5, 1)])
        self.assertEqual(ex(bytes(range(12)), 0, 0), [])
        self.assertEqual(ex(bytes(range(12)), 0, -3), [])
        self.assertEqual(assets.init510_setup_440510(),
                         {"memset": (0x4690A0, 0x300),
                          "expand_call": (0, 0x100)})
        cs = assets.init510_case_440510
        self.assertEqual(cs(5, []),
                         {"branch": "report_arg", "retries": 0})
        self.assertEqual(cs(0, [0x8876021C, 0x8876021C, 0]),
                         {"branch": "ok_ret", "retries": 2})
        self.assertEqual(cs(0, [7]),
                         {"branch": "report_err", "retries": 0})
        self.assertEqual(cs(0, [0x8876021C]),
                         {"branch": "retry_exhausted", "retries": 1})
        self.assertEqual(cs(0x100000000, [0]),
                         {"branch": "ok_ret", "retries": 0})
        self.assertEqual(assets.shutdown_440598(0),
                         {"call_slot8": False, "zero_461d20": True,
                          "ret": 0})
        self.assertTrue(assets.shutdown_440598(9)["call_slot8"])
        self.assertFalse(
            assets.shutdown_440598(0x100000000)["call_slot8"])

    def test_init510census_440510(self):
        # slice 360: 440510-family caller censuses + arg const
        self.assertEqual(assets.init510_sites_440510(),
                         [0x44013E, 0x44029C])
        self.assertEqual(assets.init510_arg_440510(), 0x469018)
        self.assertEqual(assets.table590_sites_440590(),
                         [0x449A95, 0x449BD1])
        self.assertEqual(assets.shutdown_sites_440598(), [0x4402ED])
        self.assertEqual(assets.expand_sites_4405bc(),
                         [0x44052E, 0x44065D])

    def test_expand614_440614(self):
        # slice 361: copy/expand/track + flush + findcopy caller
        ex = assets.expand614_case_440614
        self.assertEqual(ex(False, 0x100, 0, 5, 9),
                         {"copied_bytes": 0x300,
                          "expand": (0, 0x100), "store_461d24": 1,
                          "new_min_461d28": 0,
                          "new_max_461d2c": 255, "ret": 0})
        self.assertEqual(ex(True, 2, 3, 10, 2)["copied_bytes"], 0)
        r = ex(False, 2, 3, 10, 2)
        self.assertEqual((r["new_min_461d28"], r["new_max_461d2c"]),
                         (3, 4))
        r = ex(False, 2, 3, 1, 9)
        self.assertEqual((r["new_min_461d28"], r["new_max_461d2c"]),
                         (1, 9))
        r = ex(False, 1, 0xFFFFFFFF, 0, 0)
        self.assertEqual(r["new_min_461d28"], 0xFFFFFFFF)
        self.assertEqual(r["new_max_461d2c"], 0)
        fl = assets.flush698_case_440698
        self.assertEqual(fl(0, 2, 5), {"branch": "skip_ret0"})
        self.assertEqual(fl(1, 2, 5),
                         {"branch": "call_slot18", "min": 2,
                          "count": 4, "ptr": 0x4693A8,
                          "reset": (0, 0x100, 0)})
        self.assertEqual(fl(0x100000000, 2, 5)["branch"], "skip_ret0")
        self.assertEqual(assets.findcopy614_caller_4406f4(),
                         {"find_type": 0x306C6170,
                          "copy_args": (0x100, 0)})

    def test_fade4407a0_4406f4(self):
        # slice 362: blend math/passes/findcopy tails/fadezero
        bl = assets.blend4407a0_byte
        self.assertEqual(bl(10, 110, 0), 10)
        self.assertEqual(bl(10, 110, 100), 60)
        self.assertEqual(bl(10, 110, 200), 110)
        self.assertEqual(bl(200, 10, 100), 105)
        self.assertEqual(bl(200, 10, 1), 200)
        self.assertEqual(bl(0, 255, 1), 1)
        self.assertEqual(bl(255, 0, 200), 0)
        self.assertEqual(assets.fade4407a0_passes(),
                         {"outer_passes": 201,
                          "inner_records": 256, "divisor": 200,
                          "bytes_copied": 0x300})
        self.assertEqual(assets.findcopy6f4_full_4406f4(True),
                         {"branch": "fail_44ad44"})
        self.assertEqual(assets.findcopy6f4_full_4406f4(False),
                         {"branch": "copy_release_ret0",
                          "release": "443540", "ret": 0})
        self.assertEqual(assets.findcopy73c_case_44073c(True),
                         {"branch": "fail_44ad44"})
        self.assertEqual(
            assets.findcopy73c_case_44073c(False)["branch"],
            "memset_expand_blend_release_ret0")
        self.assertEqual(assets.fadezero_4408d4(),
                         {"memset_size": 0x300,
                          "target": "zero_buf", "call": "4407a0"})

    def test_delayrelease_443fec(self):
        # slice 363: deadline/loop sim/variant/release matrix
        self.assertEqual(assets.delay_deadline_443fec(100, 50), 150)
        self.assertEqual(
            assets.delay_deadline_443fec(0xFFFFFFF0, 0x20), 0x10)
        dc = assets.delay_case_443fec
        self.assertEqual(dc(100, 0, []),
                         {"pumps": 0, "branch": "done_initial"})
        self.assertEqual(dc(100, 50, [120, 160]),
                         {"pumps": 2, "branch": "done"})
        self.assertEqual(dc(100, 10, [50]),
                         {"pumps": 1, "branch": "wrap_guard"})
        self.assertEqual(dc(0xFFFFFFF0, 0x20, [0x10]),
                         {"pumps": 1, "branch": "done"})
        self.assertEqual(dc(100, 50, [])["branch"],
                         "ticks_exhausted")
        self.assertEqual(assets.delay_variant_444018(),
                         {"pump": False, "sibling": 0x443FEC})
        rc = assets.release_case_443540
        self.assertEqual(rc(True, 5, True), {"branch": "ret_null"})
        self.assertEqual(rc(False, 0, True),
                         {"branch": "ret_zeroref"})
        self.assertEqual(rc(False, 0x10000, True),
                         {"branch": "ret_zeroref"})
        self.assertEqual(rc(False, 3, True),
                         {"branch": "ret_stillref",
                          "new_refcount": 2})
        self.assertEqual(rc(False, 1, True)["branch"], "free_unlink")
        self.assertEqual(rc(False, 1, False),
                         {"branch": "mark_byte17"})

    def test_pump_443e70(self):
        # slice 364: pump head gates/stamp/delta + exit + censuses
        ph = assets.pump_head_443e70
        self.assertEqual(ph(1, 100, 100, 100),
                         {"branch": "early_ret",
                          "clear_word": False})
        self.assertEqual(ph(0x10000, 100, 100, 100)["branch"],
                         "exit_clear_delta0")
        self.assertEqual(ph(0, 100, 100, 100),
                         {"branch": "exit_clear_delta0",
                          "clear_word": True, "stamp": 100,
                          "delta": 0})
        self.assertEqual(ph(0, 0, 50, 80),
                         {"branch": "process_lists",
                          "clear_word": True, "stamp": 50,
                          "delta": 30})
        self.assertEqual(ph(0, 100, 0, 90),
                         {"branch": "exit_clear_delta0",
                          "clear_word": True, "stamp": 90,
                          "delta": 0})
        self.assertEqual(ph(0, 0x80000000, 0, 1),
                         {"branch": "exit_clear_delta0",
                          "clear_word": True, "stamp": 1,
                          "delta": 0})
        self.assertEqual(assets.pump_exit_443e70(),
                         {"store_4715d8": "edi",
                          "clear_word_47160a": True})
        self.assertEqual(assets.busydelay_sites_444018(),
                         [0x401802, 0x4032E1])
        self.assertEqual(assets.delay_sites_443fec(), [0x4408B2])
        self.assertEqual(assets.pump_sites_443e70(),
                         [0x4024F5, 0x43819A, 0x444005])
        self.assertEqual(assets.release_sites_summary_443540(),
                         {"count": 57, "first": 0x402E41,
                          "last": 0x450784})

    def test_pumpwalk_443eda(self):
        # slice 365: skip checks/remaining/decrement/refire/composite
        sk = assets.pump_node_skip_443eda
        self.assertEqual(sk(5, 5, 0), "skip_key")
        self.assertIsNone(sk(5, 0x10005, 0))
        self.assertEqual(sk(1, 2, 7), "skip_word10")
        self.assertIsNone(sk(1, 2, 0))
        rm = assets.pump_node_remaining_443eda
        self.assertEqual(rm(100, 30), ("decrement", 70))
        self.assertEqual(rm(100, 100), ("fire",))
        self.assertEqual(rm(0, 0), ("fire",))
        rf = assets.pump_refire_443f23
        self.assertEqual(rf(10, 30, 75, 1, 0),
                         {"additional_fires": 4,
                          "new_remaining": 5})
        self.assertEqual(rf(10, 30, 75, 0, 0),
                         {"additional_fires": 0,
                          "new_remaining": 0})
        self.assertEqual(rf(10, 30, 75, 1, 1),
                         {"additional_fires": 0,
                          "new_remaining": 4294967261})
        self.assertEqual(rf(0x80000000, 0, 0, 1, 0),
                         {"additional_fires": 0,
                          "new_remaining": 2147483648})
        wc = assets.pump_walk_case_443eda
        self.assertEqual(wc(5, 5, 0, 100, 30, 10, 1),
                         {"action": "skip_key"})
        self.assertEqual(wc(1, 2, 0, 100, 30, 10, 1),
                         {"action": "decrement",
                          "new_remaining": 70})
        self.assertEqual(wc(1, 2, 0, 10, 20, 10, 1, 1),
                         {"action": "fire_once_word10_1"})
        self.assertEqual(wc(1, 2, 0, 10, 20, 0, 1, 0),
                         {"action": "fire_mark_word10_1"})
        self.assertEqual(wc(1, 2, 0, 30, 75, 10, 1, 0),
                         {"action": "fire_refire",
                          "additional_fires": 4,
                          "new_remaining": 5})

    def test_pumpsweep_443f88(self):
        # slice 366: expiry sweep/clear2/splice/phase2 entries
        sw = assets.pump_sweep_443f88
        self.assertEqual(sw([("a", 1), ("b", 0), ("c", 1)]),
                         [("unlink_clear1a", "a"), ("keep", "b"),
                          ("unlink_clear1a", "c")])
        self.assertEqual(sw([("x", 0x10001)]),
                         [("unlink_clear1a", "x")])
        self.assertEqual(sw([]), [])
        self.assertEqual(assets.pump_clear2_443fb8([7, 8]),
                         [("clear_word10", 7),
                          ("clear_word10", 8)])
        mv = assets.list_move_all_44e830
        self.assertEqual(mv(3, 5),
                         {"moved": 3, "src_after": 0,
                          "dst_after": 8})
        self.assertEqual(mv(0, 5)["dst_after"], 5)
        self.assertEqual(mv(0xFFFFFFFF, 2)["dst_after"], 1)
        ph = assets.pump_phase2_443f7e
        self.assertEqual(ph(True, True),
                         {"sweep": False, "clear": False,
                          "finish":
                          "44e830(0x4715e0,0x4715f4)"})
        self.assertTrue(ph(False, True)["sweep"])
        self.assertTrue(ph(True, False)["clear"])

    def test_timerprod_443cb8(self):
        # slice 367: insert gates/fields/cancel-one/key/all
        ti = assets.timer_insert_443cb8
        self.assertEqual(ti(0, 0, False),
                         {"branch": "report2710_ret0"})
        self.assertEqual(ti(5, 0, True),
                         {"branch": "report2710_ret0"})
        self.assertEqual(ti(5, 0, False),
                         {"branch": "inserted", "head": 0x4715E0,
                          "word10": 0})
        self.assertEqual(ti(5, 3, False),
                         {"branch": "inserted", "head": 0x4715F4,
                          "word10": 2})
        self.assertEqual(ti(5, 0x10000, False)["head"], 0x4715E0)
        self.assertEqual(
            assets.timer_insert_fields_443cb8(
                0x111, 0x222, 0x333, 0x444, 0x12345, 0x9ABC, 1),
            {"d0": 0x111, "d4": 0x222, "d8": 0x333, "dc": 0x444,
             "word10": 2, "word1a": 0xBAAB, "word12": 0x2345,
             "word14": 0x9ABC, "d16": "self_node"})
        tc = assets.timer_cancel_443d84
        self.assertEqual(tc(True, 0, 0), {"branch": "report2712_ret"})
        self.assertEqual(tc(False, 2, 0),
                         {"branch": "unlink_pend_clear1a",
                          "head": 0x4715F4})
        self.assertEqual(tc(False, 0, 9),
                         {"branch": "defer_word10_1"})
        self.assertEqual(tc(False, 0x10002, 9)["head"], 0x4715F4)
        self.assertEqual(tc(False, 0, 0),
                         {"branch": "unlink_main_clear1a",
                          "head": 0x4715E0})
        ck = assets.timer_cancel_key_443de8
        self.assertEqual(
            ck([("a", 7), ("b", 8)], [("c", 7)], 7, 0),
            [("unlink_main_clear1a", "a"), ("keep", "b"),
             ("unlink_pend_clear1a", "c")])
        self.assertEqual(
            ck([("a", 7)], [("c", 7)], 7, 1),
            [("defer_word10_1", "a"),
             ("unlink_pend_clear1a", "c")])
        self.assertEqual(assets.timer_cancel_all_443d5c(3, 0),
                         {"cancel_main": 3, "cancel_pend": 0})

    def test_timercensus_443cb8(self):
        # slice 368: insert wrappers/censuses + cancel summaries
        self.assertEqual(assets.timer_insert_sites_443cb8(),
                         [0x443C65, 0x443C80, 0x443C93, 0x443CB0])
        self.assertEqual(assets.timer_insert_wrapper_443c5c(),
                         {"argA": "eax", "argB_const": 0,
                          "argC_from": "edx",
                          "argD_from": "ebx", "stackword": 0})
        w6 = assets.timer_insert_wrapper_443c6c
        self.assertEqual(w6(0), {"argB": 1, "stackword": 0})
        self.assertEqual(w6(0x500)["argB"], 0x500)
        self.assertEqual(w6(0x100000500)["argB"], 0x500)
        w8 = assets.timer_insert_wrapper_443c88
        self.assertEqual(w8(0)["argB"], 1)
        self.assertEqual(w8(9),
                         {"argB": 9, "stackword": 0,
                          "passthrough": True})
        self.assertEqual(assets.timer_cancelkey_sites_443de8(),
                         [0x402245, 0x40224F])
        self.assertEqual(assets.timer_cancelkey_keys_402245(),
                         [1, 2])
        self.assertEqual(assets.timer_cancel_sites_summary_443d84(),
                         {"count": 103, "first": 0x402992,
                          "last": 0x449D87})
        self.assertEqual(assets.timer_cancelall_sites_443d5c(), [])

    def test_branchcallees_417540(self):
        # slice 369: nth/keycount/index/listindex/listcount/adhoc gates
        nth = assets.unit_nth_417540
        ent = [(0xA, 7, 1), (0xB, 7, 0), (0xC, 7, 1), (0xD, 8, 1)]
        self.assertEqual(nth(0, 7, ent), 0xA)
        self.assertEqual(nth(1, 7, ent), 0xC)
        self.assertEqual(nth(5, 7, ent), 0xC)
        self.assertEqual(nth(0, 9, ent), 0)
        ck = assets.unit_count_key_41757c
        ent2 = [(0xA, 5, 1), (0xB, 5, 0), (0xC, 6, 1)]
        self.assertEqual(ck(5, ent2), 1)
        self.assertEqual(ck(2, ent2), 2)
        self.assertEqual(ck(7, ent2), 0)
        ix = assets.unit_index_41f024
        ent3 = [(0xA, 1, 0), (0xB, 0, 0), (0xC, 1, 1), (0xD, 1, 0)]
        self.assertEqual(ix(0, ent3), -1)
        self.assertEqual(ix(0xD, ent3), 1)
        self.assertEqual(ix(0x10000000D, ent3), 1)
        self.assertEqual(ix(0xC, ent3), -1)
        li = assets.list_index_426958
        ent4 = [(0xA, 0), (0xB, 1), (0xC, 1)]
        self.assertEqual(li(0, 0, ent4), -1)
        self.assertEqual(li(0xC, 0, ent4), 1)
        self.assertEqual(li(0xA, 0, ent4), -1)
        lc = assets.list_count_4269fc
        self.assertEqual(
            lc(0, 0, [(1, 0x20, 0, 0), (2, 0x10, 0x2A, 0),
                     (3, 0x10, 0, 5)]), 1)
        self.assertEqual(
            lc(9, 1, [(1, 0x20, 0, 5), (2, 0x20, 0, 0)]), 1)
        self.assertEqual(lc(0, 0, []), 0)
        ag = assets.adhoc_gate_42ad10
        self.assertEqual(ag(0, 5, 5)["branch"], "ret_gate460c9c")
        self.assertEqual(ag(9, 0xFFFFFFFF, 0)["branch"],
                         "ret_gate460cac")
        self.assertEqual(ag(9, 5, 4)["branch"],
                         "ret_index_mismatch")
        self.assertEqual(ag(9, 5, 5), {"branch": "proceed_body"})

    def test_predicates_41728c(self):
        # slice 370: key74/head/predicates/fn select
        self.assertEqual(assets.unit_key74_41728c(0x12345), 0x2345)
        self.assertEqual(assets.unit_list_head_417294(), 0x4644CC)
        p8 = assets.list_pred_4268f0
        self.assertEqual(p8(0, 1, 0x10), 0)
        self.assertEqual(p8(1, 0x2A, 0x10), 0)
        self.assertEqual(p8(1, 1, 0x20), 0)
        self.assertEqual(p8(1, 1, 0x21), 0)
        self.assertEqual(p8(1, 1, 0x10), 1)
        self.assertEqual(p8(0x10001, 1, 0x10), 1)
        p9 = assets.list_pred_426920
        self.assertEqual(p9(0, 1), 0)
        self.assertEqual(p9(1, 0x2A), 0)
        self.assertEqual(p9(1, 1), 1)
        self.assertEqual(assets.list_pred_42693c(0x20), 1)
        self.assertEqual(assets.list_pred_42693c(0x21), 1)
        self.assertEqual(assets.list_pred_42693c(0x1E), 0)
        self.assertEqual(assets.list_pred_42693c(0x10020), 1)
        sel = assets.list_index_fn_select_426958
        self.assertEqual(sel(0), 0x4268F0)
        self.assertEqual(sel(1), 0x426920)
        self.assertEqual(sel(0x10000), 0x4268F0)

    def test_unitwalkers_41729c(self):
        # slice 371: walker selections (both) + find-first gates
        ent = [(0xA, 5), (0xB, 6), (0xC, 5)]
        wc = assets.unit_walk_call_41729c
        self.assertEqual(wc(5, ent), [0xA, 0xC])
        self.assertEqual(wc(2, ent), [0xA, 0xB, 0xC])
        self.assertEqual(wc(9, ent), [])
        self.assertEqual(wc(0x10005, ent), [0xA, 0xC])
        wa = assets.unit_walk_call_arg_4172cc
        self.assertEqual(wa(5, ent), [0xA, 0xC])
        self.assertEqual(wa(2, ent), [0xA, 0xB, 0xC])
        ff = assets.unit_findfirst_417304
        self.assertEqual(
            ff([(0xA, 1, 1, 0xB), (0xB, 0, 0, 0xC),
                (0xC, 0, 7, 0xD)]),
            {"found": 0xC, "store_4644c4": 0xD})
        self.assertEqual(ff([(0xA, 0, 0, 0xB)]),
                         {"found": 0, "store_4644c4": 0})
        self.assertEqual(ff([]), {"found": 0, "store_4644c4": 0})

    def test_cursorbest_417358(self):
        # slice 372: cursor-next gates/exhaust + best-match unsigned
        cn = assets.cursor_next_417358
        self.assertEqual(cn([]), {"found": 0, "store_4644c4": 0})
        self.assertEqual(
            cn([(0xA, 0, 3, 0xB), (0xB, 0, 1, 0xC)]),
            {"found": 0xA, "store_4644c4": 0xB})
        self.assertEqual(
            cn([(0xA, 1, 3, 0xB), (0xB, 0, 0, 0xC),
                (0xC, 0, 1, 0xD)]),
            {"found": 0xC, "store_4644c4": 0xD})
        self.assertEqual(cn([(0xA, 0, 0, 0xB)]),
                         {"found": 0, "store_4644c4": 0})
        bm = assets.bestmatch_4173a4
        self.assertEqual(
            bm([(0xA, 1, 1, 50), (0xB, 0, 1, 10),
                (0xC, 1, 0, 5), (0xD, 1, 1, 30)]),
            {"best_data": 0xD, "best_score": 30})
        self.assertEqual(bm([(0xA, 1, 1, 0x80000000)]),
                         {"best_data": 0,
                          "best_score": 0x7FFFFFFF})
        self.assertEqual(bm([]),
                         {"best_data": 0,
                          "best_score": 0x7FFFFFFF})
        self.assertEqual(
            bm([(0xA, 1, 1, 0x7FFFFFFF)])["best_data"], 0)

    def test_unitgate_415430(self):
        # slice 373: gate chain branches + getter branches
        g = assets.unit_gate_415430
        self.assertEqual(g(0, 0, 1, 0, 0)["branch"], "fail_e6_le0")
        self.assertEqual(g(0xFFFFFFFF, 0, 1, 0, 0)["branch"],
                         "fail_e6_le0")
        self.assertEqual(g(5, 9, 1, 0, 0)["branch"],
                         "fail_d6_nonzero")
        self.assertEqual(g(5, 0, 0, 0, 0)["branch"], "fail_mask400")
        self.assertEqual(g(5, 0, 0x10000, 0, 0)["branch"],
                         "fail_mask400")
        self.assertEqual(g(5, 0, 1, 2, 0)["branch"], "fail_q3e9")
        self.assertEqual(g(5, 0, 1, 2, 3)["branch"], "fail_q3e9")
        self.assertEqual(g(5, 0, 1, 0, 2)["branch"], "fail_q3e8")
        self.assertEqual(g(5, 0, 1, 0, 0), {"ret": 1,
                                           "branch": "pass"})
        pg = assets.point_getter_41c9b4
        self.assertEqual(pg(0, 0x777),
                         {"branch": "own_plus10", "offset": 0x10})
        self.assertEqual(pg(0x500, 0x777),
                         {"branch": "via415978", "ret": 0x777})
        self.assertEqual(pg(0x100000500, 0x100000777)["ret"], 0x777)

    def test_query418ccc_418ccc(self):
        # slice 374: params per kind + walk outcomes incl. 3e9-never
        pr = assets.query418ccc_params
        self.assertEqual(pr(0x3E8),
                         {"ecx": 0xB, "esi": 0x7FFFFFFF,
                          "edi_flag": 1, "mode_word": 0})
        self.assertEqual(pr(0x3E9),
                         {"ecx": 0xB, "esi": 7,
                          "edi_flag": 0, "mode_word": 1})
        self.assertEqual(pr(5),
                         {"ecx": 5, "esi": 0x7FFFFFFF,
                          "edi_flag": 0, "mode_word": 0})
        cs = assets.query418ccc_case
        self.assertEqual(cs(0x3E8, [(1, 11, 3)]),
                         {"ret": 1, "matched": 0})
        self.assertEqual(cs(0x3E8, [(1, 11, 2)]),
                         {"ret": 0, "matched": None})
        self.assertEqual(cs(0x3E8, [(1, 7, 3)]),
                         {"ret": 0, "matched": None})
        self.assertEqual(cs(0x3E9, [(1, 11, 3), (2, 7, 3)]),
                         {"ret": 0, "matched": None})
        self.assertEqual(cs(5, [(1, 6, 0), (2, 5, 0)]),
                         {"ret": 1, "matched": 1})
        self.assertEqual(cs(5, []), {"ret": 0, "matched": None})

    def test_pointresolve_415978(self):
        # slice 375: resolver offset + composed getter points
        self.assertEqual(assets.point_resolve_415978(0x1000), 0x10F6)
        self.assertEqual(assets.point_resolve_415978(0xFFFFFFF0),
                         0xE6)
        gp = assets.getter_point_41c9b4
        self.assertEqual(gp(0x1000, 0),
                         {"branch": "own_plus10", "point": 0x1010})
        self.assertEqual(gp(0x1000, 0x2000),
                         {"branch": "via415978", "point": 0x20F6})
        self.assertEqual(gp(0xFFFFFFF8, 0)["point"], 8)

    def test_adhocbody_42ad10(self):
        # slice 376: wide cat/branch select/formatA/B args
        self.assertEqual(assets.wide_cat_42ad92([65, 66, 0],
                                                [67, 0]),
                         [65, 66, 67, 0])
        self.assertEqual(assets.wide_cat_42ad92([0], [67, 0]),
                         [67, 0])
        self.assertEqual(assets.wide_cat_42ad92([65], [0]), [65, 0])
        bc = assets.adhoc_bodycase_42ad10
        self.assertEqual(bc(1, 1), "formatA")
        self.assertEqual(bc(0, 1), "formatB")
        self.assertEqual(bc(0, 0), "skip_both")
        self.assertEqual(bc(0x10000, 0), "skip_both")
        ba = assets.adhoc_branchA_42ad10
        self.assertEqual(ba(0x30, 0),
                         {"fmt_id": 0x7D4, "remaining": 0xD0})
        self.assertEqual(ba(0x30, 5)["fmt_id"], 0x7D3)
        self.assertEqual(ba(0, 0x10000)["fmt_id"], 0x7D4)
        bb = assets.adhoc_branchB_42ad10
        self.assertEqual(bb(0x30, 0), {"branch": "skip"})
        self.assertEqual(bb(0x30, 1),
                         {"branch": "call424be0",
                          "remaining": 0xD0, "end_offset": 0x30})

    def test_adhoctail_42ad10(self):
        # slice 377: tail branch steps + apply constants
        tc = assets.adhoc_tailcase_42ad10
        self.assertEqual(tc(0, 1, 0),
                         {"steps": ["append_static_45c6b8",
                                    "apply161_exit"],
                          "branch": "apply161_exit"})
        self.assertEqual(tc(1, 1, 0xFFFFFFFF)["steps"],
                         ["append_static_45c6b8", "formatC_7d5",
                          "apply161_exit"])
        self.assertEqual(tc(0, 0, 0xFFFFFFFF),
                         {"steps": ["append_static_45c6b8",
                                    "formatD_7d0", "formatE"],
                          "branch": "formatE"})
        self.assertEqual(tc(0, 0, 5)["branch"], "formatD_done")
        self.assertEqual(tc(0x10000, 0, 5),
                         {"steps": ["append_static_45c6b8",
                                    "formatD_7d0", "skip_formatE"],
                          "branch": "formatD_done"})
        self.assertEqual(tc(0, 0, 0x0000FFFF)["branch"],
                         "formatD_done")
        self.assertEqual(assets.adhoc_apply_42ad10(),
                         {"find_id": 0x161,
                          "target_global": 0x466364,
                          "apply": "4482e8", "tail": "447e64"})

    def test_adhocformatE_42ad10(self):
        # slice 378: formatE select/G loop steps/loopend
        fe = assets.adhoc_formatE_case_42afe9
        self.assertEqual(fe(0), "formatF_7d2")
        self.assertEqual(fe(9), "formatG_7db")
        self.assertEqual(fe(0x100000000), "formatF_7d2")
        gs = assets.adhoc_formatG_step_42b0f1
        self.assertEqual(gs(0, 1, 0),
                         {"branch": "exit_loopend",
                          "counter_after": 0})
        self.assertEqual(gs(5, 0, 2)["branch"], "next_cursor")
        self.assertEqual(gs(5, 1, 0),
                         {"branch": "append_name_loop_cursor",
                          "counter_after": 1})
        self.assertEqual(gs(5, 1, 2)["counter_after"], 3)
        self.assertEqual(gs(5, 1, 3)["branch"],
                         "append_name_static_d4_exit")
        self.assertEqual(gs(5, 1, 0xFFFFFFFF)["branch"],
                         "append_name_loop_cursor")
        le = assets.adhoc_loopend_42b195
        self.assertEqual(le(0), "formatH_7dc")
        self.assertEqual(le(4), "append_static_converge")
        self.assertEqual(le(0x100000000), "formatH_7dc")

    def test_widestrings_45c6b8(self):
        # slice 379: static units per VA + e0/e4 accessors
        ws = assets.wide_strings_45c6b8()
        self.assertEqual(ws[0x45C698], [0])
        self.assertEqual(ws[0x45C6B8], [10, 0])
        self.assertEqual(ws[0x45C6BC], [25637, 10, 32, 0])
        self.assertEqual(ws[0x45C6C0], [32, 0])
        self.assertEqual(ws[0x45C6C4], [10272, 0])
        self.assertEqual(ws[0x45C6C8], [8236, 0])
        self.assertEqual(ws[0x45C6CC], [29477, 29477, 0])
        self.assertEqual(ws[0x45C6D4], [11822, 46, 2601, 0])
        self.assertEqual(len(ws), 8)
        self.assertEqual(assets.obj_dword_e0_get_4232e0(0x100000500),
                         0x500)
        self.assertEqual(assets.obj_dword_e0_set_4232e8(0x500), 0x500)
        self.assertEqual(assets.obj_word_e4_get_4232f0(0x12345), 0x2345)

    def test_getters_4162ec(self):
        # slice 380: name offset/byte-len scan/build/default
        self.assertEqual(assets.unit_name_ptr_416d08(0x1000), 0x1044)
        self.assertEqual(assets.unit_name_ptr_416d08(0xFFFFFFF0), 0x34)
        wl = assets.wide_strlen_bytes_4162ec
        self.assertEqual(wl([65, 66, 0]), 1)
        self.assertEqual(wl([0]), 0)
        self.assertEqual(wl([25637, 10, 32, 0]), 3)
        self.assertEqual(wl([0x4241, 0x4262, 0]), 4)
        bd = assets.getter4162ec_build
        self.assertEqual(bd([44, 0], [(True, [65, 0])]), [65, 0])
        self.assertEqual(
            bd([44, 0],
               [(False, [65, 0]), (True, [66, 0]),
                (True, [67, 0])]),
            [66, 44, 67, 0])
        self.assertEqual(bd([44, 0], []), [0])
        self.assertEqual(assets.getter4162ec_default(), 0x46474C)

    def test_predicates_4231c0(self):
        # slice 381: word-eq predicates/range/accessors/find
        self.assertEqual(assets.pred_word62_4231c0(0x20), 1)
        self.assertEqual(assets.pred_word62_4231c0(0x21), 0)
        self.assertEqual(assets.pred_word62_4231c0(0x10020), 1)
        self.assertEqual(assets.pred_word62_4231cc(0x22), 1)
        self.assertEqual(assets.pred_word62_4231cc(0x20), 0)
        self.assertEqual(assets.pred_word62_4231d8(0x27), 1)
        self.assertEqual(assets.pred_word62_4231e4(0x21), 1)
        self.assertEqual(assets.pred_word12_4231f0(0x51), 1)
        self.assertEqual(assets.pred_word12_4231f0(0x4F), 0)
        self.assertEqual(assets.pred_word12_4231fc(0x4F), 1)
        rg = assets.range16_423208
        self.assertEqual(rg(0), 0)
        self.assertEqual(rg(1), 1)
        self.assertEqual(rg(6), 1)
        self.assertEqual(rg(7), 0)
        self.assertEqual(rg(0xFFFFFFFF), 0)
        self.assertEqual(assets.obj_word158_426ae8(0x12345), 0x2345)
        self.assertEqual(assets.obj_dword18_426af0(0x100000500), 0x500)
        lf = assets.list_find_data4_426af4
        self.assertEqual(lf(9, [(0xA, 1), (0xB, 9), (0xC, 9)]),
                         0xB)
        self.assertEqual(lf(7, [(0xA, 1)]), 0)
        self.assertEqual(lf(9, []), 0)

    def test_objlist_423308(self):
        # slice 382: init/fields/create classify/fills
        init = assets.objlist_init_423308()
        self.assertEqual(init["pre_global"], 0x465DB4)
        self.assertEqual(init["pre_call"],
                         ("44ab90", 0x45C598, 0x460814))
        self.assertEqual(init["init_order"], (0x465DB8, 0x465DA0))
        self.assertEqual(init["flags"], 4)
        fld = assets.objlist_head_fields_423308()
        self.assertEqual(fld[0x465DB8],
                         (0x465DC0, 0x465DC4, 0x465DC8))
        self.assertEqual(fld[0x465DA0],
                         (0x465DA8, 0x465DAC, 0x465DB0))
        cr = assets.objlist_create_423344
        self.assertEqual(cr(True, 0, 0, False),
                         {"branch": "report2710_ret0"})
        self.assertEqual(cr(False, 1, 0x10, False),
                         {"branch": "proceed_4466cc",
                          "fnptr": 0x412A8C, "inserted": True})
        self.assertEqual(cr(False, 0x2A, 0x10, False)["fnptr"],
                         0x412A64)
        self.assertEqual(cr(False, 1, 0x21, False)["fnptr"],
                         0x412A64)
        self.assertEqual(cr(False, 1, 0x20, True)["branch"],
                         "lookup423964_ret0")
        self.assertEqual(assets.objlist_create_fields_423344(),
                         {"alloc_size": 0x188, "copy_len": 0xAC,
                          "copy_dst_off": 0x42, "magic_184": 0xBEC,
                          "zero_fields": (0x10E, 0x12C)})

    def test_producetail_423344(self):
        # slice 383: pair store/grid gate/tail2/tail3
        self.assertTrue(assets.produce_pair_store_42345c(0, 0))
        self.assertFalse(assets.produce_pair_store_42345c(1, 0))
        self.assertFalse(assets.produce_pair_store_42345c(0, 0x10001))
        gg = assets.produce_gridgate_4234a9
        self.assertEqual(gg(0, 0, 9, 1), "skip_to_42352a")
        self.assertEqual(gg(1, 0, 0, 1), "skip_to_42352a")
        self.assertEqual(gg(1, 0, 0x10, 1), "skip_to_42352a")
        self.assertEqual(gg(1, 0, 9, 0), "ret0")
        self.assertEqual(gg(1, 0, 1, 3), "proceed_40f7d0")
        t2 = assets.produce_tail2_42352a
        self.assertEqual(t2(1, 0x21, False, 0, 0),
                         "cleanup423964_ret0")
        self.assertEqual(t2(0, 0x21, True, 9, 9), "mark104")
        self.assertEqual(t2(0, 0x10, True, 9, 9), "skip_mark")
        self.assertEqual(t2(0, 0x10, False, 0, 9), "mark104")
        self.assertEqual(t2(0, 0x10, False, 1, 0), "skip_mark")
        self.assertEqual(t2(0, 0x10, False, 1, 7), "mark104")
        t3 = assets.produce_tail3_42362b
        self.assertEqual(t3(1, 0),
                         {"timer_src": "443c6c",
                          "cbmp_load": False})
        self.assertEqual(t3(0, 5),
                         {"timer_src": "422a54",
                          "cbmp_load": True})
        self.assertEqual(t3(0x10000, 0x10000),
                         {"timer_src": "422a54",
                          "cbmp_load": False})

    def test_kindflag_423100(self):
        # slice 384: 1e/1f preds/composite/call gate/timer gate
        self.assertEqual(assets.pred_word62_423100(0x1F), 1)
        self.assertEqual(assets.pred_word62_423100(0x1E), 0)
        self.assertEqual(assets.pred_word62_42310c(0x1E), 1)
        self.assertEqual(assets.pred_word62_42310c(0x1F), 0)
        kf = assets.kindflag_423118
        self.assertEqual(kf(0x1F), 1)
        self.assertEqual(kf(0x1E), 1)
        self.assertEqual(kf(0x20), 0)
        self.assertEqual(kf(0x1001F), 1)
        cg = assets.produce_call423f94_4235ae
        self.assertTrue(cg(1, 0, 4))
        self.assertFalse(cg(1, 0x2A, 0))
        self.assertTrue(cg(0, 0x2A, 0))
        self.assertFalse(cg(0, 0x10, 0))
        self.assertTrue(cg(0, 0x10, 0xFF))
        tg = assets.produce_timer_gate_4235d3
        self.assertEqual(tg(0), "skip_tail3")
        self.assertEqual(tg(0x10000), "skip_tail3")
        self.assertEqual(tg(7), "timer_branch")

    def test_timerarm_423f94(self):
        # slice 385: delay base/jitter/trunc + arm gate + censuses
        td = assets.timer_delay_423f94
        self.assertEqual(td(0, 5, 0, 999),
                         {"delay": 5000, "jitter": False,
                          "mark_word100": 1})
        self.assertEqual(td(7, 5, 2, 10)["delay"], 8000)
        self.assertTrue(td(7, 5, 2, 10)["jitter"])
        self.assertEqual(td(7, 5, 2, 0xFFFFFFF9)["delay"], 7000)
        self.assertEqual(td(0x100000007, 5, 0, 0)["delay"], 7000)
        self.assertEqual(assets.timer_arm_case_423f94(1),
                         {"branch": "already_ret0"})
        self.assertEqual(assets.timer_arm_case_423f94(0),
                         {"branch": "arm_ret0"})
        self.assertEqual(assets.producer_caller_423344(),
                         [0x42374B])
        self.assertEqual(assets.timer_call_sites_423f94(),
                         [0x40993E, 0x4235CE, 0x42435B, 0x42473B,
                          0x43DF16])

    def test_timercb_424008(self):
        # slice 386: delay remainder cycle + step cases
        dl = assets.timer_cb_delay_424008
        self.assertEqual(dl(5, 3, 7),
                         {"new_counter": 0, "delay_word": 7})
        self.assertEqual(dl(4, 3, 7),
                         {"new_counter": 2, "delay_word": 2007})
        self.assertEqual(dl(0xFFFFFFFF, 5, 0),
                         {"new_counter": 0, "delay_word": 0})
        self.assertEqual(dl(0xFFFFFFFE, 5, 0)["new_counter"], -1)
        cs = assets.timer_cb_case_424008
        self.assertEqual(cs(True, 0, 0, None),
                         {"steps": ["zero_f4"], "branch": "ret"})
        self.assertEqual(
            cs(False, 1, 0, None)["steps"],
            ["zero_f4", "call44684c", "register2_445a70",
             "rearm_446028"])
        self.assertEqual(
            cs(False, 0, 3, 0)["steps"],
            ["zero_f4", "delay_register_445a70", "rearm_446028"])
        r = cs(False, 0, 3, 9)
        self.assertEqual(r["steps"],
                         ["zero_f4", "delay_register_445a70",
                          "register2_445a70", "rearm_446028"])
        self.assertEqual(cs(False, 0, 1, None)["steps"],
                         ["zero_f4", "register2_445a70",
                          "rearm_446028"])

    def test_successor_4240bc(self):
        # slice 387: successor steps/arm gate + rearm delay
        sc = assets.succ_case_4240bc
        self.assertEqual(sc(0, 0, 0x10, 0x10, 0),
                         {"steps": ["zero_word100"],
                          "branch": "ret_noarm"})
        self.assertEqual(
            sc(0x84, 1, 0x1F, 0x2A, 0)["steps"],
            ["zero_word100", "call446844", "call424a40",
             "rearm_424008"])
        self.assertEqual(sc(0x80, 0, 0x10, 0x2A, 0)["steps"],
                         ["zero_word100", "rearm_424008"])
        self.assertEqual(sc(0, 0, 0x10, 0x2A, 9)["branch"],
                         "ret_noarm")
        self.assertEqual(sc(4, 0, 0x10, 0x10, 0)["branch"],
                         "rearm")
        sd = assets.succ_delay_4240bc
        self.assertEqual(sd(5, 0, 999),
                         {"delay": 5000, "jitter": False})
        self.assertEqual(sd(5, 2, 10),
                         {"delay": 6000, "jitter": True})
        self.assertEqual(sd(5, 2, 0xFFFFFFF9)["delay"], 5000)

    def test_adhoc424a40_424a40(self):
        # slice 388: kind branches + pack constants
        cs = assets.adhoc424a40_case
        self.assertEqual(cs(0x10, 0),
                         {"steps": ["call446158", "call424328"],
                          "branch": "call424328"})
        self.assertEqual(cs(0x1C, 5)["steps"],
                         ["call446158", "call416788_34",
                          "register445a70_d6"])
        self.assertEqual(cs(0x27, 0)["steps"],
                         ["call446158", "call41b82c_pack",
                          "call424328"])
        self.assertEqual(cs(0x1001F, 0x10002)["branch"],
                         "register445a70_d6")
        self.assertEqual(
            assets.adhoc424a40_pack(10, 0x20, 0x130, 0x134, 0x138),
            {"push9": 9, "dec_word22": 9, "word138": 0x138,
             "word134": 0x134, "word20": 0x20,
             "word130": 0x130, "type": 0x45C5A8})
        self.assertEqual(
            assets.adhoc424a40_pack(0, 0, 0, 0, 0)["dec_word22"],
            0xFFFFFFFF)

    def test_succ2_424328(self):
        # slice 389: cancel/arm/4163f4 gate + kind paths/timer-clear
        sc = assets.succ2_case_424328
        self.assertEqual(
            sc(True, True, 0x10, False, False),
            {"steps": ["cancel_fc_443d84", "arm_423f94",
                       "call4163f4"]})
        self.assertEqual(sc(False, False, 0x20, False, False),
                         {"steps": []})
        self.assertEqual(sc(False, False, 0x10, True, False),
                         {"steps": []})
        self.assertEqual(sc(False, False, 0x10, False, True),
                         {"steps": []})
        self.assertEqual(sc(True, False, 0x20, False, False),
                         {"steps": ["cancel_fc_443d84"]})
        self.assertEqual(sc(False, True, 0x10020, False, False),
                         {"steps": ["arm_423f94"]})
        kp = assets.succ2_kindpath_424328
        self.assertEqual(kp(0x1E, 0),
                         {"sub": "calls_41d058_41d064", "flag": 1,
                          "timer_clear": False})
        self.assertEqual(kp(0x1F, 0x17),
                         {"sub": "call_41d234", "flag": 1,
                          "timer_clear": True})
        self.assertEqual(kp(0x1F, 0x10),
                         {"sub": "call_41d234", "flag": 1,
                          "timer_clear": False})
        self.assertEqual(kp(0x10, 0x17),
                         {"sub": "exit_424430", "flag": 0,
                          "timer_clear": False})
        self.assertEqual(kp(0x1001F, 0x10017),
                         {"sub": "call_41d234", "flag": 1,
                          "timer_clear": True})

    def test_succ2exit_424430(self):
        # slice 390: exit dispatch/branches/counters/epilogue
        ek = assets.succ2_exit_kind_424430
        self.assertEqual(ek(0x1D), "k1d_424442")
        self.assertEqual(ek(0x22), "k22_4244b0")
        self.assertEqual(ek(0x1C), "k1c_424580")
        self.assertEqual(ek(0x24), "k24_42459a")
        self.assertEqual(ek(0x1B), "k1b_4246a9")
        self.assertEqual(ek(0x26), "k26_4246c1")
        self.assertEqual(ek(0x20), "k20_4246e1")
        self.assertEqual(ek(0x21), "k21_4247af")
        self.assertEqual(ek(0x23), "k23_4247dc")
        self.assertEqual(ek(0x10), "epi_424851")
        self.assertEqual(ek(0x1001D), "k1d_424442")
        k1d = assets.succ2_k1d_424442
        self.assertEqual(k1d(0, 0x34)["arg"], 0x34)
        self.assertEqual(k1d(9, 0x34)["arg"], 9)
        self.assertEqual(k1d(0x100000000, 7)["arg"], 7)
        self.assertEqual(k1d(0, 0)["steps"],
                         ["call417e3c", "call4168a4", "call4171e8",
                          "clear404d68_mask4", "call4241ec",
                          "timer422c24_e5", "timer422958_e7"])
        st = assets.succ2_k22_state_4244e9
        self.assertEqual([st(c) for c in
                          (0, 1, 2, 3, 4, 5, 0x12, 0x13, 0xFFFFFFFF)],
                         [1, 3, 2, 1, 4, 1, 6, 1, 1])
        kc = assets.succ2_k22_case_4244b0
        self.assertEqual(kc(0x64, 0),
                         {"branch": "k22_state",
                          "steps": ["call416d0c", "call41d39c_134",
                                    "store_state_17c", "set_word164",
                                    "zero_byte15c", "zero_f38"]})
        self.assertIn("call4149e8_f38", kc(0x64, 5)["steps"])
        self.assertEqual(kc(0x63, 5),
                         {"branch": "k22_plain",
                          "steps": ["call4171e8_f38", "zero_f38"]})
        self.assertEqual(kc(0x164, 0)["branch"], "k22_state")
        ctr = assets.succ2_k24_counter_4245aa
        self.assertEqual(ctr(0x274A, 0x274C, 0x274F),
                         {"d4": 0x274D, "d6": 0x2750})
        self.assertEqual(ctr(0x274A, 0x274D, 0x2750),
                         {"d4": 0x274B, "d6": 0x274E})
        self.assertEqual(ctr(0x9999, 0x2746, 0x2749),
                         {"d4": 0x2744, "d6": 0x2747})
        self.assertEqual(ctr(0x9999, 0, 0), {"d4": 1, "d6": 1})
        self.assertEqual(ctr(0x274A, 0xFFFF, 0xFFFF),
                         {"d4": 0, "d6": 0})
        k20 = assets.succ2_k20_case_4246e1
        self.assertEqual(k20(True, 0, 0, 0),
                         {"branch": "counters_only",
                          "steps": ["counters_2741"]})
        self.assertEqual(k20(False, 0, 5, 0)["branch"],
                         "zero34_counters")
        self.assertEqual(k20(False, 0, 0, 0)["steps"],
                         ["call416434", "call4163f4",
                          "call422958_f", "zero_f34",
                          "counters_2741"])
        self.assertEqual(k20(False, 1, 0, 4)["steps"],
                         ["call416a50", "call418070", "zero_f38",
                          "zero_f34", "arm423f94",
                          "clear44e670_118", "zero_ee",
                          "counters_2741"])
        self.assertNotIn("arm423f94", k20(False, 1, 0, 0)["steps"])
        self.assertEqual(k20(False, 0x10000, 0, 0)["branch"],
                         "k20_alt")
        it = assets.succ2_k23_iters_4247dc
        self.assertEqual((it(5), it(0), it(0xFFFFFFFF),
                          it(0x80000000)), (5, 0, 0, 0))
        epi = assets.succ2_epilogue_424851
        self.assertEqual(epi(0x20, 0),
                         {"zero34": False,
                          "steps": ["zero_f3e", "call433888",
                                    "call42ad10", "call426720",
                                    "zero_f106", "zero_f10a"]})
        self.assertEqual(epi(0x10, 7),
                         {"zero34": True,
                          "steps": ["zero_f34", "zero_f3e",
                                    "call433888", "call42ad10",
                                    "call426720", "call_f106",
                                    "zero_f106", "zero_f10a"]})
        self.assertFalse(epi(0x10020, 0)["zero34"])

    def test_succ2pack_42459a(self):
        # slice 391: k24 pack gate + 4241ec/42423c/4242f8 helpers
        kp = assets.succ2_k24_pack_42459a
        self.assertEqual(kp(0, 5),
                         {"branch": "skip_counters", "steps": []})
        self.assertEqual(kp(0x100000000, 0)["branch"],
                         "skip_counters")
        r = kp(0x1234, 2)
        self.assertEqual(r["branch"], "pack")
        self.assertEqual(r["word0"], 0x1234)
        self.assertEqual(r["index_ee"], 2)
        self.assertEqual(r["buf_size"], 0x20)
        self.assertEqual(r["word_e"], 1)
        self.assertEqual(r["steps"],
                         ["memset44fa50_20", "call417e3c_f34",
                          "pack40f7d0_at_a", "word_e_1",
                          "store_deref6", "store_word0",
                          "load130_indexed", "call41c37c"])
        self.assertEqual(kp(0x10005, 0)["word0"], 5)
        pc = assets.adhoc4241ec_case
        self.assertEqual(pc(0, 0, 0x12345678),
                         {"param_word": 0x5678, "steps": []})
        self.assertEqual(pc(5, 0, 7)["steps"],
                         ["call41b020_f38", "call41b054_f38"])
        self.assertEqual(pc(0, 9, 0)["steps"],
                         ["call41b020_f34", "call41b054_f34"])
        self.assertEqual(pc(5, 9, 0x1FFFF)["param_word"], 0xFFFF)
        self.assertEqual(len(pc(5, 9, 0)["steps"]), 4)
        pk = assets.adhoc42423c_case
        self.assertEqual(pk(0),
                         {"branch": "zero_ret0", "steps": []})
        self.assertTrue(pk(0xF)["cond_14c"])
        self.assertIn("store_dword18_14c", pk(0xF)["steps"])
        self.assertFalse(pk(0x10)["cond_14c"])
        self.assertNotIn("store_dword18_14c", pk(0x10)["steps"])
        self.assertEqual(pk(0x10)["word0"], 0x10)
        self.assertTrue(pk(0x10000000F)["cond_14c"])
        self.assertTrue(pk(0x1000F)["cond_14c"])
        self.assertTrue(pk(0xF000F)["cond_14c"])
        self.assertEqual(pk(0x10)["steps"][-1], "call41c37c")
        dc = assets.adhoc4242f8_case
        self.assertEqual(dc(0),
                         {"steps": ["zero_f106", "zero_f10a"]})
        self.assertEqual(dc(7),
                         {"steps": ["call_f106", "zero_f106",
                                    "zero_f10a"]})

    def test_succ2k23_4247dc(self):
        # slice 392: k23 iter pack + loop edi progression
        pk = assets.succ2_k23_pack_4247dc
        self.assertEqual(
            pk(0x34, 0x38, 0x3C, 0x148, 0x144, 0x140, 0x99),
            {"push9": 9, "arg148": 0x148, "arg_point": 0x99,
             "arg_edi": 0x140, "ecx_word13c": 0x3C,
             "ebx_word138": 0x38, "edx_word134": 0x34,
             "out_ebx144": 0x144, "type": 0x45C5A0})
        self.assertEqual(
            pk(0x10034, 0, 0, 0, 0x100144, 0x100000005, 0)["edx_word134"],
            0x34)
        self.assertEqual(
            pk(0, 0, 0, 0, 0x100144, 0, 0)["out_ebx144"], 0x100144)
        self.assertEqual(
            pk(0, 0, 0, 0, 0, 0x100000005, 0)["arg_edi"], 5)
        lp = assets.succ2_k23_loop_4247dc
        self.assertEqual(lp(3, 100)["iters"], 3)
        self.assertEqual(lp(3, 100)["edi_values"], [100, 103, 106])
        self.assertEqual(lp(3, 100)["steps_per_iter"],
                         ["call40f7e4", "call404cc0",
                          "pack41b82c_inc_first", "reload_count",
                          "add3_edi", "cmp_jl_loop"])
        self.assertEqual(lp(0, 100),
                         {"iters": 0, "edi_values": [],
                          "steps_per_iter": lp(1, 0)["steps_per_iter"]})
        self.assertEqual(lp(0xFFFFFFFF, 100)["iters"], 0)
        self.assertEqual(lp(2, 0xFFFFFFFE)["edi_values"],
                         [0xFFFFFFFE, 1])

    def test_pointlookup_40f7e4(self):
        # slice 393: point pack/equal + gated lookup 404cc0
        pp = assets.point_pack_40f7e4
        self.assertEqual(pp(0x12345678, 0x9ABCDEF0),
                         {"w0": 0x5678, "w2": 0xDEF0})
        self.assertEqual(pp(0, 0), {"w0": 0, "w2": 0})
        # k23 tie: out+2 word == [0x144]&ffff == s392 arg_point
        self.assertEqual(pp(7, 0x100144)["w2"],
                         assets.succ2_k23_pack_4247dc(
                             0, 0, 0, 0, 0x100144, 0, 0x144)["arg_point"])
        pe = assets.point_eq_40f7ec
        self.assertEqual(pe(1, 2, 1, 2), 1)
        self.assertEqual(pe(1, 2, 1, 3), 0)
        self.assertEqual(pe(1, 2, 9, 2), 0)
        self.assertEqual(pe(0x10001, 2, 1, 2), 1)
        lk = assets.type_lookup_404cc0
        self.assertEqual(lk(0x41, 0x999),
                         {"branch": "direct_404ab0",
                          "via": "al_gate"})
        self.assertEqual(lk(0x50, 0x999)["via"], "al_gate")
        self.assertEqual(lk(0x10041, 0x999)["branch"],
                         "direct_404ab0")
        self.assertEqual(lk(0x42, 0x999),
                         {"branch": "table_hit", "value": 0x999})
        self.assertEqual(lk(0x42, 0),
                         {"branch": "direct_404ab0",
                          "via": "table_null"})
        self.assertEqual(lk(0x40, 7)["branch"], "table_hit")

    def test_typeindex_404bd0(self):
        # slice 394: swap16/category/digit index + 404ab0 dispatch
        sw = assets._swap16_404bd0
        self.assertEqual(sw(0x1234), 0x3412)
        self.assertEqual(sw(0x100AB), 0xAB00)
        ti = assets.type_index_404bd0
        self.assertEqual(ti(0x37334F43, 9),
                         {"cat": 0, "parsed": 37, "index": 37})
        self.assertEqual(ti(0x30304C45, 9)["index"], 500)
        self.assertEqual(ti(0x32314557, 9),
                         {"cat": 1, "parsed": 12, "index": 112})
        self.assertEqual(ti(0x35309999, 7),
                         {"cat": 7, "parsed": 5, "index": 705})
        self.assertEqual(ti(0x30004F43, 9),
                         {"cat": 0, "parsed": -480, "index": 0xFE20})
        self.assertEqual(ti(0x30304D52, 9)["cat"], 2)
        self.assertEqual(ti(0x30305845, 9)["cat"], 3)
        self.assertEqual(ti(0x30305244, 9)["cat"], 4)
        td = assets.type_dispatch_404ab0
        self.assertEqual(td(0x41),
                         {"branch": "call417294", "via": "al_gate",
                          "steps": ["call417294",
                                    "wrap44e91c_404aa0"]})
        self.assertEqual(td(0x50)["branch"], "call423f8c")
        self.assertEqual(td(0x30304C45)["branch"], "call4137ac")
        self.assertEqual(td(0x30304D52)["branch"], "call410f78")
        self.assertEqual(td(0x30304557)["branch"], "call41cc9c")
        self.assertEqual(td(0x30305845)["branch"], "call403dd8")
        self.assertEqual(td(0x30304F43),
                         {"branch": "call417294", "via": "code",
                          "steps": ["call417294",
                                    "wrap44e91c_404aa0"]})
        self.assertEqual(td(0x30305244)["branch"], "call41224c")
        self.assertEqual(td(0x30309999),
                         {"branch": "null_ret0", "via": "default",
                          "steps": []})

    def test_wrapfind_44e91c(self):
        # slice 395: cmp stub + find walks + census
        cm = assets.cmp_dword_404aa0
        self.assertEqual(cm(5, 5), 0)
        self.assertEqual(cm(5, 6), 1)
        self.assertEqual(cm(0x100000005, 5), 0)
        fd = assets.find_datum_44e91c
        self.assertEqual(fd([9, 5, 5, 7], 5),
                         {"branch": "found", "value": 5})
        self.assertEqual(fd([9, 7], 5),
                         {"branch": "null", "value": 0})
        self.assertEqual(fd([], 5), {"branch": "null", "value": 0})
        self.assertEqual(fd([0], 0),
                         {"branch": "found", "value": 0})
        fn = assets.find_node_44e950
        self.assertEqual(fn([9, 5, 5], 5),
                         {"branch": "found_node", "index": 1})
        self.assertEqual(fn([9], 5),
                         {"branch": "null", "index": -1})
        self.assertEqual(
            assets.wrap_call_sites_44e91c(),
            {"call_sites": [0x404AD9, 0x404B4F, 0x404B66,
                            0x404B7D, 0x404B94, 0x404BAB,
                            0x404BC5, 0x410C70, 0x410E39,
                            0x410E69, 0x410EB6, 0x410EF1,
                            0x41F7C0, 0x4346FC],
             "sibling_sites": [0x42BA59]})

    def test_dispatchheads_404ab0(self):
        # slice 396: callee head VAs + neighbour thunks
        self.assertEqual(
            assets.dispatch_heads_404ab0(),
            {"call4137ac": 0x4644AC, "call410f78": 0x46447C,
             "call41cc9c": 0x465554, "call403dd8": 0x46391C,
             "call41224c": 0x464494, "call423f8c": 0x465DB8,
             "call417294": 0x4644CC})
        self.assertEqual(assets.thunk_add_410f80(5), 0x41)
        self.assertEqual(assets.thunk_add_410f80(0xFFFFFFF0), 0x2C)
        self.assertEqual(assets.thunk_add_403de0(0x10), 0x36)
        self.assertEqual(assets.field20_get_41cca8(0x100000007), 7)
        self.assertEqual(assets.fieldc_get_41ccac(111, 222), 222)
        self.assertEqual(assets.fieldc_get_41ccac(111, 0), 0)

    def test_relation_403e20(self):
        # slice 397: relation eval + scorer wrap + timer step
        rel = assets.relation_eval_403e20
        self.assertEqual(rel(1, True, 0xFFFF, 0, 9, 9, 9),
                         {"branch": "gate22_ret0", "value": 0})
        self.assertEqual(rel(0, False, 0x10000, 0, 9, 9, 9),
                         {"branch": "mask_zero", "value": 0x10000})
        self.assertEqual(rel(0, False, 7, 0, 9, 9, 9)["branch"],
                         "f3e_zero_ret1")
        self.assertEqual(rel(0, True, 0, 5, 0, 5, 5),
                         {"branch": "kind734_zero_ret0",
                          "value": 0})
        self.assertEqual(rel(0, True, 0, 5, 9, 5, 0),
                         {"branch": "kind_cmp",
                          "via": "call41cc10", "value": 1})
        self.assertEqual(rel(0, True, 0, 5, 9, 6, 5)["value"], 0)
        self.assertEqual(rel(0, True, 0, 0x17, 9, 0x17, 0x17),
                         {"branch": "kind_cmp",
                          "via": "call41cc90", "value": 1})
        self.assertEqual(rel(0, True, 0, 0x17, 9, 0x17, 0)["value"], 0)
        self.assertEqual(rel(0, True, 0, 0xFFFFFFFF, 9, 0, 0xFFFF)["value"],
                         0)
        sc = assets.scorer_wrap_41225c
        self.assertEqual(sc(0xFFFFFFDA, 999),
                         {"branch": "zero_ret0", "value": 0})
        self.assertEqual(sc(0, 3),
                         {"branch": "scaled200", "value": 600})
        self.assertEqual(sc(0, 0x1000001)["value"], 3355443400)
        ts = assets.timer_cb_step_4122b8
        self.assertEqual(ts(10, 4, 0, 0xAB),
                         {"sum": 14, "state848": 0xFFFFFFFE,
                          "rem": 0, "byte850": 0xAB,
                          "counter854_next": 1})
        self.assertEqual(ts(0, 0, 218, 0x12)["state848"], 2)
        self.assertEqual(ts(1, 9, 219, 0)["rem"], 1)
        self.assertEqual(ts(1, 9, 219, 0)["state848"], 9)
        self.assertEqual(ts(0xFFFFFFFF, 1, 0, 0)["sum"], 0)
        self.assertEqual(ts(0xFFFFFFFF, 1, 0, 0)["state848"], 2)
        self.assertEqual(assets.timer412280_arm(),
                         {"cb": 0x4122B8, "delay": 0x21,
                          "store": 0x4644A8,
                          "cancel_steps": ["call443d84_zero",
                                           "zero_4644a8"]})

    def test_listcount_44e708(self):
        # slice 398: count getter/is-empty/census + scorer tie
        gc = assets.list_count_44e708
        self.assertEqual(gc(3), 3)
        self.assertEqual(gc(0x100000007), 7)
        ie = assets.list_isempty_44e70c
        self.assertEqual(ie(0), 1)
        self.assertEqual(ie(1), 0)
        self.assertEqual(ie(0x100000000), 1)
        self.assertEqual(ie(0xFFFFFFFF), 0)
        self.assertEqual(assets.count_census_44e708(),
                         {"count_sites": 93,
                          "scorer_site": 0x412267,
                          "isempty_sites": 12})
        self.assertEqual(
            assets.scorer_wrap_41225c(0, gc(3))["value"], 600)

    def test_timertable_45e858(self):
        # slice 399: 218-byte table wave/flat + init globals
        tb = assets.timer_table_byte_45e858
        self.assertEqual([tb(i) for i in
                          (0, 5, 6, 9, 10, 15, 16, 17, 22)],
                         [7, 12, 13, 13, 12, 7, 7, 8, 13])
        self.assertEqual(tb(46), 8)
        self.assertEqual(tb(47), 7)
        self.assertEqual(tb(48), 7)
        self.assertEqual(tb(49), 7)
        self.assertEqual(tb(217), 7)
        full = assets.timer_table_45e858()
        self.assertEqual(len(full), 218)
        self.assertEqual(full.count(7), 176)
        self.assertEqual(full.count(13), 12)
        self.assertEqual(set(full), {7, 8, 9, 10, 11, 12, 13})
        self.assertEqual(sum(full), 1688)
        self.assertEqual(assets.timer_state_init_45e848(),
                         {0x45E848: 1, 0x45E84C: 0,
                          0x45E850: 0, 0x45E854: 0})
        # s397 tie: step byte comes from this table at rem
        self.assertEqual(
            assets.timer_cb_step_4122b8(1, 9, 6, tb(6))["byte850"], 13)

    def test_timercensus_412280(self):
        # slice 400: arm/cancel callers + table/global refs
        self.assertEqual(assets.timer_arm_callers_412280(),
                         {"arm_callers": [0x4020EC],
                          "cancel_callers": [0x4021E1],
                          "cb_e8_sites": 0})
        self.assertEqual(
            assets.timer_table_refs_45e858(),
            {"table_refs": [0x4122FA],
             "global_refs": {0x45E848: 3, 0x45E84C: 3,
                             0x45E850: 3, 0x45E854: 2},
             "reader_sites": [0x41287D, 0x41298F, 0x412AAA]})

    def test_consumer_4208fc(self):
        # slice 401: 465d50 setter/reader shift + 412320 gate
        self.assertEqual(assets.global465d50_set_4208fc(0x100000007),
                         {"store": 0x465D50, "value": 7})
        rs = assets.timer_reader_shift_41287d
        self.assertEqual(rs(3), 48)
        self.assertEqual(rs(0x10000000), 0)
        self.assertEqual(rs(0), 0)
        gt = assets.fn412320_gate
        self.assertEqual(gt(5, 0, 0, 0),
                         {"branch": "k12_clear", "value": 0x12})
        self.assertEqual(gt(0, 10, 5, 0),
                         {"branch": "call4112a4", "value": 6})
        self.assertEqual(gt(0, 10, 5, 7)["value"], 5)
        self.assertEqual(gt(0, 5, 10, 0)["branch"], "k12_clear")
        self.assertEqual(gt(0, 0xFFFFFFFF, 0, 0)["value"], 6)
        self.assertEqual(gt(0x10000, 10, 5, 0)["branch"],
                         "call4112a4")
        self.assertEqual(
            assets.setter_census_4208fc(),
            {"sites": 17,
             "imm_refs": [0x4208FD, 0x420B56, 0x421AA2, 0x421C4F],
             "fn412320_e8": 0})

    def test_globalread_420b55(self):
        # slice 402: signed /16 reader + sibling setter
        rd = assets.global465d50_read_420b55
        self.assertEqual(rd(48), 3)
        self.assertEqual(rd(47), 2)
        self.assertEqual(rd(0xFFFFFFD0), -3)
        self.assertEqual(rd(0xFFFFFFD1), -2)
        self.assertEqual(rd(0x100000030), 3)
        self.assertEqual(rd(0x7FFFFFFF), 0x7FFFFFF)
        self.assertEqual(rd(0x80000000), -134217728)
        self.assertEqual(rd(0), 0)
        self.assertEqual(
            rd(assets.timer_reader_shift_41287d(3)), 3)
        self.assertEqual(assets.global465d4c_set_4208f4(0x100000009),
                         {"store": 0x465D4C, "value": 9})

    def test_globalcluster_465d4c(self):
        # slice 403: 465d40-cluster census + byte loads
        self.assertEqual(
            assets.global_cluster_refs_465d4c(),
            {"d4c_stores": [0x4206FD, 0x420749,
                            0x4208E0, 0x4208F4],
             "d4c_loads": [0x420D72, 0x42225C],
             "d40_refs": 10, "d44_refs": 6, "d50_refs": 4})
        bl = assets.global_byte_load_420d72
        self.assertEqual(bl(0x1000, 5, 0),
                         {"addr": 0x1005, "zero": True})
        self.assertEqual(bl(0x1000, 5, 0xAB),
                         {"addr": 0x1005, "zero": False})
        self.assertEqual(bl(0xFFFFFFF0, 0x1FF, 1)["addr"], 0xEF)

    def test_writers_4206fd(self):
        # slice 404: 465d4c/465d54 store sites
        al = assets.alloc_store_4206fd
        self.assertEqual(al(0x1000),
                         {"branch": "stored",
                          "stores": [0x465D54, 0x465D4C]})
        self.assertEqual(al(0),
                         {"branch": "assert2710",
                          "calls": "call44abe0_2710"})
        self.assertEqual(al(0x100000000)["branch"], "assert2710")
        self.assertEqual(assets.free_clear_42073c(),
                         {"steps": ["load_d54", "free44dc8c_d54",
                                    "zero_d4c", "zero_d54"]})
        self.assertEqual(assets.finish_store_4208e0(0xABC),
                         {"stores": {0x465D4C: 0xABC,
                                     0x465D54: 0xABC}})
        self.assertEqual(assets.pair_refs_465d54(),
                         {"stores": [0x4206E4, 0x420714,
                                     0x42074F, 0x4208E6],
                          "loads": [0x4206D2, 0x420730,
                                    0x42073D, 0x4208BD]})

    def test_allocfn_4206d0(self):
        # slice 405: alloc size/fill/rng table + getter
        ac = assets.alloc4206d0_case
        self.assertEqual(ac(0x1000),
                         {"branch": "stored", "size": 0x100,
                          "fill": "identity_ramp",
                          "rng_bytes": 256, "ret0": True})
        self.assertEqual(ac(0)["branch"], "assert2710")
        self.assertEqual(ac(0x100000000)["branch"], "assert2710")
        rb = assets.ramp_byte_420702
        self.assertEqual((rb(0), rb(5), rb(255)), (0, 5, 255))
        ra = assets.rng_table_addr_42071a
        self.assertEqual(ra(1), 0x465C30)
        self.assertEqual(ra(256), 0x465D2F)
        self.assertEqual(assets.getter_4206c0(0x10000AB), 0xAB)

    def test_rectget_446738(self):
        # slice 406: word14/dword pair/flag40/rectfit gate
        self.assertEqual(assets.word14_get_446738(0x12345678), 0x5678)
        self.assertEqual(assets.word14_get_446738(0), 0)
        self.assertEqual(assets.dword_pair_4467b0(0x100000007, 9),
                         {"get_c": 7, "get_10": 9})
        f40 = assets.flag40_4467bc
        self.assertEqual(f40(0x00, 0),
                         {"ret_bl": 1, "new_byte18": 0x40})
        self.assertEqual(f40(0x40, 0),
                         {"ret_bl": 0, "new_byte18": 0x40})
        self.assertEqual(f40(0x40, 1),
                         {"ret_bl": 0, "new_byte18": 0x00})
        self.assertEqual(f40(0x00, 0x10000),
                         {"ret_bl": 1, "new_byte18": 0x40})
        self.assertEqual(f40(0xFF, 0x1FFFF)["new_byte18"], 0xBF)
        rg = assets.rectfit_gate_446744
        self.assertEqual(rg(False, True), "fallthrough_4466dd")
        self.assertEqual(rg(True, False), "fallthrough_4466dd")
        self.assertEqual(rg(True, True), "compute")
        self.assertEqual(rg(False, False), "fallthrough_4466dd")

    def test_rectfit_446744(self):
        # slice 407: sar16/thalf compute + word stores
        rc = assets.rectfit_compute_446744
        self.assertEqual(rc(0, 0, 0, 0, 0, 0, 0),
                         {"word0": 0, "word2": 0})
        self.assertEqual(rc(0x000A0000, 0, 0x00040000, 0x00060000,
                            0, 0, 0),
                         {"word0": 3, "word2": 0})
        self.assertEqual(rc(0, 0xFFFE0000, 0, 0xFFFF0000,
                            0, 0x00050000, 0x10),
                         {"word0": 0, "word2": 0xFFEC})
        self.assertEqual(rc(0x000A0000, 0, 0, 0xFFFD0000,
                            0, 0, 0)["word0"], 11)
        th = assets._thalf_446744
        self.assertEqual((th(-1), th(-3), th(-4), th(5), th(-5)),
                         (0, -1, -2, 2, -2))
        self.assertEqual(assets._sar16_446744(0xFFFF0000), -1)
        self.assertEqual(assets._sar16_446744(0x000A1234), 10)

    def test_rectfallback_4466dd(self):
        # slice 408: fallback copy + word16 pair/gate
        fb = assets.rectfit_fallback_4466dd
        self.assertEqual(fb(8, 10, 3), {"word0": 8, "word2": 7})
        self.assertEqual(fb(0x10009, 0x1000A, 0x10003),
                         {"word0": 9, "word2": 7})
        self.assertEqual(fb(0, 0, 1)["word2"], 0xFFFF)
        wp = assets.word16_pair_4466f8
        self.assertEqual(wp(5, 0x10007),
                         {"word16": 7, "word14": 2})
        self.assertEqual(wp(0x10003, 2)["word14"], 0xFFFF)
        self.assertEqual(assets.word16_get_446710(0x12345), 0x2345)
        gt = assets.fn44671c_gate
        self.assertEqual(gt(0), "test_4467f5")
        self.assertEqual(gt(9), "walk_4467e9")
        self.assertEqual(gt(0x100000000), "test_4467f5")

    def test_poolfind_44671c(self):
        # slice 409: insert-find chains + refcount48 pair
        pf = assets.pool_insert_find_44671c
        self.assertEqual(pf(10, [15], []),
                         {"branch": "none", "holder": -1})
        self.assertEqual(pf(10, [15, 3], []),
                         {"branch": "none", "holder": -1})
        self.assertEqual(pf(10, [3, 15], []),
                         {"branch": "insert_a", "holder": 0})
        self.assertEqual(pf(10, [5], [3, 7, 20]),
                         {"branch": "insert_a", "holder": 0})
        self.assertEqual(pf(10, [5, 15], [20]),
                         {"branch": "insert_a", "holder": 0})
        self.assertEqual(pf(10, [], []),
                         {"branch": "none", "holder": -1})
        self.assertEqual(pf(10, [], [30, 40, 5]),
                         {"branch": "insert_b", "holder": 1})
        self.assertEqual(pf(10, [], [3, 7]),
                         {"branch": "none", "holder": -1})
        self.assertEqual(pf(10, [10], [10]),
                         {"branch": "none", "holder": -1})
        self.assertEqual(pf(0x1000A, [3], [])["branch"], "insert_a")
        self.assertEqual(assets.refcount48_inc_446844(0xFFFF), 0)
        self.assertEqual(assets.refcount48_inc_446844(4), 5)
        self.assertEqual(assets.refcount48_dec_44684c(1),
                         {"value": 0, "is_zero": True})
        self.assertEqual(assets.refcount48_dec_44684c(5),
                         {"value": 4, "is_zero": False})
        self.assertEqual(assets.refcount48_dec_44684c(0)["value"],
                         0xFFFF)

    def test_poolinsert_44ea14(self):
        # slice 410: unlink+insert step sequences, net count
        pi = assets.pool_insert_44ea14
        self.assertEqual(
            pi(False, False, False, False),
            {"steps": ["unlink_prev_next", "unlink_next_prev",
                       "count_dec", "insert_after",
                       "link_next_prev", "count_inc"],
             "count_delta": 0})
        self.assertEqual(
            pi(False, True, True, True)["steps"],
            ["unlink_headfirst", "unlink_headlast", "count_dec",
             "insert_after", "set_headlast", "count_inc"])
        self.assertEqual(
            pi(True, False, False, False)["steps"],
            ["unlink_prev_next", "unlink_next_prev", "count_dec",
             "insert_head", "count_inc"])
        self.assertEqual(pi(True, True, False, True)["steps"][:2],
                         ["unlink_headfirst", "unlink_next_prev"])
        self.assertEqual(pi(False, True, False, True)["count_delta"], 0)

    def test_insertcensus_44ea14(self):
        # slice 411: sole insert caller + find sites + pool refs
        self.assertEqual(assets.insert_callers_44ea14(),
                         {"insert_sites": [0x446836],
                          "find_sites": [0x445193, 0x445452,
                                         0x445539, 0x4466C3,
                                         0x446707]})
        self.assertEqual(
            assets.pool_head_refs_471670(),
            {"imm_refs": [0x444F85, 0x444FB6, 0x444FCA,
                          0x4450B9, 0x445363, 0x4467FB,
                          0x44682F, 0x446A20],
             "count": 8})

    def test_findcallers_445193(self):
        # slice 412: 44671c caller gates/loop
        g1 = assets.findcall_gate_445193
        self.assertEqual(g1(0), {"call": True})
        self.assertEqual(g1(4), {"call": False})
        self.assertEqual(g1(0x10004), {"call": False})
        self.assertEqual(g1(0xFB), {"call": True})
        g2 = assets.findcall_gate_445539
        self.assertEqual(g2(0), {"steps": ["call446744"]})
        self.assertEqual(g2(4)["steps"],
                         ["call446744", "compute_word14",
                          "call44671c"])
        self.assertEqual(g2(0x104)["steps"][-1], "call44671c")
        lp = assets.findcall_loop_445452
        self.assertEqual(lp(0), {"calls": 0,
                                 "then": "clear44e670_471690"})
        self.assertEqual(lp(3)["calls"], 3)

    def test_rectset_44668c(self):
        # slice 413: rectset stores/gate + caller early-ret
        rs = assets.rectset_44668c
        self.assertEqual(rs(0x10007, 3, 4, 10),
                         {"word8": 7, "word_a": 3, "word14": 7,
                          "steps": ["store_w8", "store_wa",
                                    "call446744", "call44b244_w68",
                                    "compute_word14",
                                    "call44671c"]})
        self.assertEqual(rs(1, 2, 0, 9)["word14"], None)
        self.assertEqual(rs(1, 2, 0, 9)["steps"][-1],
                         "call44b244_w68")
        self.assertEqual(rs(0, 5, 4, 3)["word14"], 0xFFFE)
        cp = assets.caller44517b_path
        self.assertEqual(cp(True, 999)["branch"], "direct_44668c")
        self.assertEqual(cp(False, 0)["branch"], "direct_44668c")
        self.assertEqual(cp(False, 7),
                         {"branch": "early_ret0",
                          "steps": ["call445a70"]})

    def test_rectoverlap_44b244(self):
        # slice 414: signed overlap checks in order
        ov = assets.rects_overlap_44b244
        self.assertEqual(ov(0, 10, 0, 10, 5, 10, 5, 10),
                         {"overlap": True, "fail": None})
        self.assertEqual(ov(0, 10, 0, 10, 10, 10, 0, 10),
                         {"overlap": False, "fail": "x_lo"})
        self.assertEqual(ov(0, 10, 0, 10, 9, 1, 0, 10)["overlap"],
                         True)
        self.assertEqual(ov(20, 10, 0, 10, 0, 10, 0, 10)["fail"],
                         "x_hi")
        self.assertEqual(ov(0, 10, 0, 10, 0, 10, 50, 10)["fail"],
                         "y_lo")
        self.assertEqual(ov(0, 10, 50, 10, 0, 10, 0, 10)["fail"],
                         "y_hi")
        self.assertEqual(ov(-5, 10, -5, 10, 0, 5, 0, 5)["overlap"],
                         True)
        self.assertEqual(ov(-1, 10, 0, 10, 0, 10, 0, 10)["overlap"],
                         True)
        self.assertEqual(ov(5, 0, 0, 10, 0, 10, 0, 10)["overlap"],
                         True)

    def test_overlapcensus_44b244(self):
        # slice 415: 44b244 sites split + sibling count
        self.assertEqual(
            assets.overlap_census_44b244(),
            {"sites": [0x410372, 0x411498, 0x426D76,
                       0x426DEA, 0x4453EE, 0x445546,
                       0x44666D, 0x4466A4],
             "store_w68_sites": [0x4453EE, 0x445546,
                                 0x44666D, 0x4466A4],
             "branch_sites": [0x410372, 0x411498,
                              0x426D76, 0x426DEA],
             "sibling_44b2bc_count": 12})

    def test_separation_410354(self):
        # slice 416: separation loop + overlap gate chain
        sl = assets.separation_loop_410354
        self.assertEqual(sl(True, []), {"branch": "ret1_empty"})
        self.assertEqual(sl(False, [False, False]),
                         {"branch": "ret1_exhausted"})
        self.assertEqual(sl(False, [False, True, True]),
                         {"branch": "ret0_overlap", "index": 1})
        self.assertEqual(sl(False, [True]),
                         {"branch": "ret0_overlap", "index": 0})
        og = assets.overlap_gate_426d76
        self.assertEqual(og(0, 0), {"steps": ["call44b244"]})
        self.assertEqual(og(1, 0)["steps"],
                         ["call44b244", "call41583c"])
        self.assertEqual(og(1, 5)["steps"],
                         ["call44b244", "call41583c",
                          "call4171b4", "call426c90"])
        self.assertEqual(og(0x10000, 0)["steps"], ["call44b244"])
        self.assertEqual(og(1, 0x10005)["steps"][-1], "call426c90")

    def test_unitgate2_41583c(self):
        # slice 417: gate chain + cleanup/activate neighbours
        ug = assets.unitgate2_41583c
        base = (7, 7, 1, 1, 0, 0, 0, 5, 0)
        self.assertEqual(ug(*base), {"branch": "pass", "value": 1})
        self.assertEqual(ug(7, 8, 1, 1, 0, 0, 0, 5, 0)["branch"],
                         "key_mismatch")
        self.assertEqual(ug(7, 7, 0, 1, 0, 0, 0, 5, 0)["branch"],
                         "w11a_zero")
        self.assertEqual(ug(7, 7, 1, 0, 0, 0, 0, 5, 0)["branch"],
                         "both_zero")
        self.assertEqual(ug(7, 7, 1, 0, 9, 0, 0, 5, 0)["branch"],
                         "pass")
        self.assertEqual(ug(7, 7, 1, 1, 0, 3, 0, 5, 0)["branch"],
                         "w11c_nonzero")
        self.assertEqual(ug(7, 7, 1, 1, 0, 0, 2, 5, 0)["branch"],
                         "second4151ac_nonzero")
        self.assertEqual(ug(7, 7, 1, 1, 0, 0, 0, 0, 0)["branch"],
                         "e6_zero")
        self.assertEqual(ug(7, 7, 1, 1, 0, 0, 0, 5, 1)["branch"],
                         "w116_nonzero")
        self.assertEqual(assets.cleanup4171b4(0, 5), {"steps": []})
        self.assertEqual(assets.cleanup4171b4(2, 0)["steps"],
                         ["zero_w10c", "call414744"])
        self.assertEqual(assets.cleanup4171b4(2, 9)["steps"],
                         ["call41ef70_d6", "zero_w10c",
                          "call414744"])
        self.assertEqual(assets.activate4171e8(1, 9), {"steps": []})
        self.assertEqual(assets.activate4171e8(0, 0)["steps"],
                         ["set_w102_1", "call44684c_f4"])
        self.assertEqual(assets.activate4171e8(0, 9)["steps"][-1],
                         "call41c84c_d6")

    def test_tailchain_426c90(self):
        # slice 418: gate/member/insert chain + rebuild neighbour
        tc = assets.tailchain_426c90
        self.assertEqual(tc(0, 9, 9),
                         {"branch": "gate1_fail",
                          "steps": ["call41583c"]})
        self.assertEqual(tc(0x10000, 1, 0)["branch"], "gate1_fail")
        self.assertEqual(tc(1, 0, 9)["branch"], "gate2_fail")
        self.assertEqual(tc(1, 1, 1)["branch"], "member_skip")
        self.assertEqual(tc(1, 1, 0),
                         {"branch": "inserted",
                          "steps": ["call41583c", "call4170b0",
                                    "call44e99c_member",
                                    "call44e2d8_insert",
                                    "call44e708_count",
                                    "store_4661f0"]})
        self.assertEqual(assets.rebuild426cdc_steps()["cb"],
                         0x41713C)
        self.assertEqual(
            assets.rebuild426cdc_steps()["steps"][-1],
            "call42c048")

    def test_gate2_4170b0(self):
        # slice 419: gate head/second + membership
        gh = assets.gatehead_4158c0
        self.assertEqual(gh(7, 7, 1, 1, 0, 0),
                         {"branch": "pass", "value": 1})
        self.assertEqual(gh(7, 8, 1, 1, 0, 0)["branch"],
                         "key_mismatch")
        self.assertEqual(gh(7, 7, 1, 0, 0, 0)["branch"],
                         "both_zero")
        self.assertEqual(gh(7, 7, 1, 1, 0, 2)["branch"],
                         "w11c_nonzero")
        g2 = assets.gate2_4170b0
        self.assertEqual(g2(0, 0, 0, 5, 0, 0)["branch"], "head_zero")
        self.assertEqual(g2(1, 0, 1, 5, 0, 0)["branch"],
                         "p1ac_nonzero")
        self.assertEqual(g2(1, 0, 0, 0, 0, 0)["branch"], "e6_zero")
        self.assertEqual(
            g2(1, 0, 0, 5, 0, 0),
            {"branch": "pass", "value": 1,
             "steps": ["set_w104_1", "call4466cc",
                       "call44667c", "call446860"]})
        self.assertEqual(g2(1, 0, 0, 5, 0, 3)["steps"][-1],
                         "call44684c")
        mb = assets.member_44e99c
        self.assertEqual(mb([9, 5, 5], 5),
                         {"found": True, "index": 1})
        self.assertEqual(mb([9], 5), {"found": False, "index": -1})
        self.assertEqual(mb([], 5), {"found": False, "index": -1})
        self.assertEqual(mb([0x100000005], 5),
                         {"found": True, "index": 0})

    def test_poolappend_44e2d8(self):
        # slice 420: append wrappers + copy-in
        pa = assets.pool_append_wrap_44e2d8
        self.assertEqual(pa(True),
                         {"branch": "ret0",
                          "steps": ["call44e3b0_mode0"]})
        self.assertEqual(pa(False),
                         {"branch": "stored_ret1",
                          "steps": ["call44e3b0_mode0",
                                    "store_datum", "ret1"]})
        self.assertEqual(assets.pool_append_at_44e2f4(False)["steps"],
                         ["call44e480_mode0", "store_datum",
                          "ret1"])
        self.assertEqual(assets.pool_append_at_44e2f4(True)["branch"],
                         "ret0")
        self.assertEqual(assets.pool_copyin_44e310(False)["steps"],
                         ["call44e3b0_size", "copy_dwords",
                          "copy_bytes", "ret1"])
        self.assertEqual(assets.pool_copyin_44e310(True)["branch"],
                         "skip_copy")

    def test_rectunpack_44667c(self):
        # slice 421: rect unpack + refcount48/overlap state
        ru = assets.rectset_from_rect_44667c
        self.assertEqual(ru(0xFFF9, 0x00030000),
                         {"dx": 0xFFF9, "bx": 3})
        self.assertEqual(ru(5, 0xFFFE0000)["bx"], 0xFFFE)
        self.assertEqual(assets.refcount48_nonzero_446860(0), 0)
        self.assertEqual(assets.refcount48_nonzero_446860(5), 1)
        self.assertEqual(assets.refcount48_nonzero_446860(0x10000), 0)
        self.assertEqual(assets.refcount48_zero_446874(0), 1)
        self.assertEqual(assets.refcount48_zero_446874(0x10005), 0)
        os_ = assets.overlap_state_446880
        self.assertEqual(os_(3, 7),
                         {"branch": "w48_nonzero", "value": 0})
        self.assertEqual(os_(0, 0),
                         {"branch": "w68_zero", "value": 0})
        self.assertEqual(os_(0, 7), {"branch": "pass", "value": 1})
        self.assertEqual(os_(0x10000, 0x10007)["branch"], "pass")

    def test_subobjget_446898(self):
        # slice 422: subobj/field7e getters + census
        self.assertEqual(assets.subobj_word0_get_446898(0x12345678),
                         0x5678)
        self.assertEqual(assets.field7e_get_4468a4(0x100000007), 7)
        self.assertEqual(
            assets.getter_census_446898(),
            {"subobj_sites": [0x41C202],
             "field7e_sites": [0x42855E, 0x43EF8D,
                               0x43F2B8, 0x446CFE],
             "ref48_sites": 12, "overlap_sites": 3})

    def test_timerclr_4468a8(self):
        # slice 423: timer clear + flags getter + sprite resolve
        tc = assets.timer_clear_4468a8
        self.assertEqual(tc(0), {"steps": []})
        self.assertEqual(tc(0x100000000), {"steps": []})
        self.assertEqual(tc(9)["steps"],
                         ["call443d84_f60", "zero_f60",
                          "set_word1e_1"])
        self.assertEqual(assets.flags18_get_4468cc(0x12345678), 0x5678)
        sr = assets.sprite_resolve_4468d4
        self.assertEqual(sr(True, True, False, 0xAB),
                         {"branch": "ret_al0", "al": 0,
                          "steps": ["use_f7e", "ret_al0"]})
        self.assertEqual(sr(True, False, False, 3),
                         {"branch": "done", "al": 3,
                          "steps": ["use_f7e", "call442bc0",
                                    "call4411c4"]})
        self.assertEqual(sr(False, False, True, 3)["steps"],
                         ["load440db8", "call442bc0"])
        self.assertEqual(sr(False, True, False, 0)["branch"],
                         "ret_al0")

    def test_pixelread_442bc0(self):
        # slice 424: pixel index/read branches + node release
        self.assertEqual(assets.pixel_index_442bc0(3, 100, 7, 0x1000),
                         0x1133)
        self.assertEqual(assets.pixel_index_442bc0(0, 100, 7, 0), 7)
        pr = assets.pixel_read_442bc0
        self.assertEqual(pr(0, 9, False),
                         {"branch": "validate_fail", "al": 0,
                          "steps": ["call441164"]})
        self.assertEqual(pr(5, 0, False)["steps"],
                         ["call441164", "call44f258",
                          "call440500_f28"])
        self.assertEqual(pr(5, 0, True)["steps"],
                         ["call441164", "call44f258"])
        self.assertEqual(pr(5, 9, True)["steps"],
                         ["call441164", "call44f258",
                          "pixel_read"])
        self.assertEqual(pr(5, 9, False)["steps"][-1],
                         "call440500_f28")
        nr = assets.node_release_4411c4
        self.assertEqual(nr(True, False, 0xFF), {"steps": []})
        self.assertEqual(nr(False, False, 0)["steps"],
                         ["call443540_f1c", "free44dc8c_node"])
        self.assertEqual(nr(False, True, 1)["steps"],
                         ["free44dc8c_f20", "free44dc8c_node"])
        self.assertEqual(nr(False, True, 2)["steps"],
                         ["vcall_f28_slot8", "free44dc8c_node"])
        self.assertEqual(nr(False, True, 0)["steps"],
                         ["free44dc8c_node"])
        self.assertEqual(nr(False, True, 3)["steps"][0],
                         "free44dc8c_f20")

    def test_releasecensus_4411c4(self):
        # slice 425: release/pixel census + release28 steps
        self.assertEqual(assets.release_census_4411c4(),
                         {"release_count": 92,
                          "pixel_sites": [0x446912],
                          "release28_count": 18})
        self.assertEqual(assets.release28_4411b0(True),
                         {"steps": []})
        self.assertEqual(assets.release28_4411b0(False),
                         {"steps": ["call440500_f28"]})

    def test_releasecallers_41c4c5(self):
        # slice 426: sampled 4411c4 caller patterns
        self.assertEqual(assets.release_call_402d93(),
                         {"steps": ["call441974",
                                    "release4411c4"]})
        self.assertEqual(assets.release_call_41c4c5(0), {"steps": []})
        self.assertEqual(assets.release_call_41c4c5(9)["steps"],
                         ["release4411c4_f14", "zero_f14"])
        self.assertEqual(assets.release_call_41c4c5(0x100000000),
                         {"steps": []})
        self.assertEqual(assets.release_call_411152(),
                         {"steps": ["release4411c4",
                                    "ret1_set_wa6"]})

    def test_attachcall_402d8c(self):
        # slice 427: 441974 defaults composition + census
        ac = assets.attach_call_402d8c
        self.assertEqual(ac(0x5000, 0),
                         {"edi": 0x5000, "esi": 0x461D84,
                          "steps": ["call441974",
                                    "release4411c4"]})
        self.assertEqual(ac(0x5000, 0x6000)["esi"], 0x6000)
        self.assertEqual(ac(0, 0)["edi"], 0)
        cen = assets.attach_census_441974()
        self.assertEqual(cen["count"], 13)
        self.assertEqual(len(cen["sites"]), 13)
        self.assertEqual(cen["sites"][1], 0x402D8C)
        self.assertEqual(cen["sites"][-1], 0x448748)

    def test_attachshapes_445234(self):
        # slice 428: sampled 441974 call shapes
        self.assertEqual(assets.attach_call_445234(),
                         {"push": 1, "ebx_global": 0x461CBC,
                          "steps": ["push1", "load_ebx_461cbc",
                                    "call441974", "ret_c"]})
        self.assertEqual(assets.attach_call_41113d(),
                         {"push": 1, "edx": 0,
                          "ebx_global": 0x464340,
                          "steps": ["push1", "lea_ecx_esp4",
                                    "load_ebx_464340",
                                    "call441974"]})
        self.assertEqual(assets.attach_thunk_4129b4(),
                         {"push": 1,
                          "steps": ["push1", "call441974",
                                    "ret_c"]})

    def test_fullscreen_461cbc(self):
        # slice 429: fullscreen surface stores + census
        fs = assets.fullscreen_store_4401b9
        self.assertEqual(fs(0), {"store": 0x461CBC,
                                 "branch": "error"})
        self.assertEqual(fs(9), {"store": 0x461CBC, "branch": "ok"})
        self.assertEqual(fs(0x100000000)["branch"], "error")
        self.assertEqual(assets.fullscreen_refs_461cbc(),
                         {"stores": [0x4401B9, 0x4402AD],
                          "mov_loads": 30, "total_refs": 43})

    def test_createsurf_44014d(self):
        # slice 430: QI-success create path + pack args
        cs = assets.create_surface_44014d
        self.assertEqual(cs(0),
                         {"branch": "success",
                          "steps": ["pack44b0b0", "build440b24",
                                    "store461cbc"]})
        self.assertEqual(cs(0x8876021C)["branch"], "fail_assert")
        self.assertEqual(cs(0x8876021C)["steps"],
                         ["call_vfunc8_release",
                          "assert44abe0_45cb28"])
        self.assertEqual(assets.create_success_args(0x00050000,
                                                    0xFFFE),
                         {"sar_arg": 5, "word_di": -2})
        self.assertEqual(assets.create_success_args(0xFFFF0000,
                                                    0x0007),
                         {"sar_arg": -1, "word_di": 7})

    def test_creatorflow_4400e4(self):
        # slice 431: assert strings + creator flow gates
        self.assertEqual(assets.assert_strings_45cb18(),
                         {0x45CB18: "GetAttachedSurf",
                          0x45CB28: "SetPal",
                          0x45CB30: "CreateSurf[1]"})
        cf = assets.creator_flow_4400e4
        self.assertEqual(cf(0x8876021C, 0)["branch"],
                         "assert_getattached")
        self.assertEqual(cf(0, 5),
                         {"branch": "direct_success",
                          "steps": ["set_flag469098",
                                    "call440510_init",
                                    "skip_qi7c_success"]})
        self.assertEqual(cf(0, 0)["branch"], "qi_create")
        self.assertEqual(cf(0, 0x10000)["branch"], "qi_create")

    def test_gateword_43ff80(self):
        # slice 432: gate-word setter + creator pre-branch + census
        gs = assets.gateword_set_43ff80
        self.assertEqual(gs(2, 9), {"word_c8": 1, "mode_esi": 1})
        self.assertEqual(gs(0, 0), {"word_c8": 0, "mode_esi": 1})
        self.assertEqual(gs(1, 0), {"word_c8": 0, "mode_esi": 2})
        self.assertEqual(gs(3, 9), {"word_c8": 1, "mode_esi": 1})
        cp = assets.creator_pre_4400df
        self.assertEqual(cp(1)["branch"], "copy_iface")
        self.assertEqual(cp(2)["branch"], "qi30_path")
        self.assertEqual(cp(0xFFFFFFFF)["branch"], "copy_iface")
        self.assertEqual(cp(0)["steps"],
                         ["copy_469018_to_469020",
                          "call440510_init"])
        self.assertEqual(assets.gateword_census_461cc8(),
                         {"stores": [0x43FF80, 0x43FF8B],
                          "cmp_sites": [0x43FFE9, 0x44002E,
                                        0x440143, 0x440BD1,
                                        0x440C72],
                          "iface_refs": 6})

    def test_gatewordread_43ffe9(self):
        # slice 433: gate-word reader sites
        gm = assets.gateword_mode_43ffe9
        self.assertEqual(gm(1), {"arg": 8})
        self.assertEqual(gm(0), {"arg": 0x11})
        self.assertEqual(gm(0x10000), {"arg": 0x11})
        self.assertEqual(assets.gateword_skip_44002e(0),
                         "enter_block")
        self.assertEqual(assets.gateword_skip_44002e(5),
                         "skip_block")
        og = assets.open_gate_440bd1
        self.assertEqual(og(1, 0, 2),
                         {"branch": "exit_440d10", "edi": 8})
        self.assertEqual(og(0, 0, 0)["branch"], "exit_440d10")
        self.assertEqual(og(0, 0, 2),
                         {"branch": "continue_6c", "edi": 8})
        self.assertEqual(og(0, 0x1234, 2)["edi"], 0x1234)

    def test_open_tail_440bea(self):
        # slice 434: mode consumer + open tail + QI7c stage
        self.assertEqual(assets.assert_strings_45cb88(),
                         {0x45CAFC: "SetCoopLevel",
                          0x45CB88: "CreateSurf",
                          0x45CB94: "SetPal"})
        mc = assets.mode_consumer_440000
        self.assertEqual(mc(0)["branch"], "to_gateword_skip_44002e")
        self.assertEqual(mc(0x8876021C)["branch"], "fail_assert")
        self.assertEqual(mc(9)["steps"],
                         ["call_vfunc50_469090",
                          "assert44abe0_45cafc"])
        ot = assets.open_tail_440bea
        self.assertEqual(ot(0, 0x40, 1, 1)["branch"],
                         "assert_createsurf_exit")
        self.assertEqual(ot(0, 0x40, 1, 1)["slot68"], 0x840)
        self.assertEqual(ot(0x80, 0x40, 0, 1)["branch"],
                         "twin_exit")
        self.assertEqual(ot(0x80, 0x40, 0, 1)["slot68"], 0x40)
        self.assertEqual(ot(0, 0x40, 0, 0)["branch"],
                         "qi7c_continue")
        self.assertEqual(ot(0xFF, 0x1234, 0, 0)["slot68"], 0x1234)
        qi = assets.open_qi7c_440c92
        self.assertEqual(qi(0)["branch"], "build440b24")
        self.assertEqual(qi(5)["branch"], "assert_setpal_ret0")
        self.assertEqual(qi(5)["steps"][-1], "xor_eax_jmp440d83")



    def test_openbuild2_440ccd(self):
        # slice 435: build results + exit gate + alloc sizes
        b2 = assets.open_build2_440ccd
        self.assertEqual(b2(0, 0x40, 0x9000)["branch"],
                         "release_ret0")
        self.assertEqual(b2(0x5000, 0x40, 0x9000),
                         {"branch": "build_ok", "byte18": 0x42,
                          "store28": 0x9000, "word70": 0})
        xd = assets.open_exit_decide_440d10
        self.assertEqual(xd(2, 0)["branch"], "return_ebp_440d81")
        self.assertEqual(xd(2, 1)["branch"], "alloc_440d1f")
        self.assertEqual(xd(0, 0)["branch"], "alloc_440d1f")
        self.assertEqual(xd(3, 0x10000)["branch"],
                         "return_ebp_440d81")
        al = assets.open_alloc_440d1f
        self.assertEqual(al(0x30000, 0x50000, 0x100, 0),
                         {"size": 480, "branch": "assert2710_ret0"})
        self.assertEqual(al(0x30000, 0x50000, 0x100, 0x8000),
                         {"size": 480, "branch": "build2_440d60",
                          "size2": 96})
        self.assertEqual(al(0xFFFE0000, 0x20000, 0x1000, 0)["size"],
                         536868864)
        br = assets.open_build2_result_440d77
        self.assertEqual(br(0, 0x40), {"branch": "ret0_440d83"})
        self.assertEqual(br(0x6000, 0x40),
                         {"branch": "return_node", "byte18": 0x41})

    def test_gateblock_440038(self):
        # slice 436: vfunc54 block + struct init + vfunc18 gate
        gb = assets.gateblock54_440038
        self.assertEqual(gb(0)["branch"], "continue_44006d")
        self.assertEqual(gb(0x8876021C)["branch"], "assert_ret")
        self.assertEqual(gb(9)["steps"],
                         ["call_vfunc54_469090",
                          "assert44abe0_45cb0c"])
        si = assets.creator_struct_init_44006d
        self.assertEqual(si(1),
                         {"branch": "base_only",
                          "stores": {0x469024: 0x6C, 0x469028: 1,
                                     0x46908C: 0x200}})
        self.assertEqual(si(2)["stores"][0x469038], 1)
        self.assertEqual(si(2)["stores"][0x469028], 0x21)
        self.assertEqual(si(2)["stores"][0x46908C], 0x218)
        self.assertEqual(si(0xFFFFFFFF)["branch"], "base_only")
        self.assertEqual(si(5)["stores"][0x469038], 4)
        cv = assets.creator_vfunc18_4400c0
        self.assertEqual(cv(0)["branch"], "prebranch_4400df")
        self.assertEqual(cv(9)["branch"], "error_440238")

    def test_errorretry_440238(self):
        # slice 437: error-path retry + finish jumps
        er = assets.error_retry_440238
        self.assertEqual(er(0)["branch"], "init_and_open")
        self.assertEqual(er(0)["stores"],
                         {0x469024: 0x6C, 0x469028: 1,
                          0x46908C: 0x200})
        self.assertEqual(er(0x8876021C)["branch"],
                         "assert_createsurf1_ret")
        self.assertEqual(er(9)["steps"][-1], "assert44abe0_45cb30")
        ef = assets.error_finish_4402ad
        self.assertEqual(ef(0)["branch"], "assert2710_ret")
        self.assertEqual(ef(0x5000)["branch"], "finish_440444")
        self.assertEqual(ef(0x5000)["steps"],
                         ["store461cbc", "call440444",
                          "xor_eax_ret"])

    def test_createbuild2_4401be(self):
        # slice 438: both build results + mark steps
        b1 = assets.create_build1_result_4401be
        self.assertEqual(b1(0)["branch"], "release44ad44_ret")
        self.assertEqual(b1(0)["steps"],
                         ["call_vfunc8_release469018",
                          "call44ad44"])
        self.assertEqual(b1(0x5000)["branch"], "mark1_4401d9")
        self.assertEqual(assets.create_mark1_4401d9(0x40, 0xAAAA),
                         {"byte18": 0x42, "store28": 0xAAAA,
                          "steps": ["mark2_store28_469020",
                                    "call440b24_second"]})
        b2 = assets.create_build2_result_4401ff
        self.assertEqual(b2(0)["branch"], "release44ad44_ret")
        self.assertEqual(b2(0x6000)["branch"], "mark2_440218")
        self.assertEqual(assets.create_mark2_440218(0x41, 0xBBBB),
                         {"byte18": 0x43, "store28": 0xBBBB,
                          "steps": ["call440444", "xor_eax_ret"]})

    def test_finishcall_440444(self):
        # slice 439: finish vfunc14 calls + caller census
        fc = assets.finish_calls_440444
        self.assertEqual(fc(0x777),
                         {"struct_size": 0x64,
                          "flag_arg": 0x1000400,
                          "first_iface": 0x777,
                          "steps": ["memset44fa50_64",
                                    "store_size_at0",
                                    "call_vfunc14_first",
                                    "call_vfunc14_second_469018"]})
        self.assertEqual(fc(0x100000777)["first_iface"], 0x777)
        cen = assets.finish_census_440444()
        self.assertEqual(cen["count"], 4)
        self.assertEqual(len(cen["sites"]), 4)
        self.assertEqual(cen["sites"][-1], 0x44022A)

    def test_nodebuild_440b24(self):
        # slice 440: node builder size + fields + alloc fail
        sz = assets.nodebuild_size_440b24
        self.assertEqual(sz(0, 0x30000, 0x50000), 15)
        self.assertEqual(sz(0x100, 0x30000, 0x50000), 480)
        self.assertEqual(sz(0x1000, 0xFFFE0000, 0x20000), 536868864)
        nb = assets.nodebuild_440b24
        self.assertEqual(nb(0x100, 0x111, 0x222, 0x30000, 0x50000, 0),
                         {"branch": "assert2710_ret0",
                          "steps": ["alloc48_44dc6c",
                                    "assert44abe0_2710"]})
        built = nb(0x100, 0x111, 0x222, 0x30000, 0x50000, 0x9000)
        self.assertEqual(built["branch"], "built")
        self.assertEqual(built["fields"],
                         {0x8: 480, 0xC: 0x100, 0x10: 0x222, 0x14: 0,
                          0x18: 0, 0x1C: 0, 0x20: 0x111,
                          0x2C: 0x50414D42})
        self.assertEqual(nb(0, 0, 0, 0x30000, 0x50000, 0x9000)
                         ["fields"][0xC], 8)

    def test_global4620dc_44ad44(self):
        # slice 441: [4620dc] getter/select + census (not an exit)
        gt = assets.global4620dc_get_44ad44
        self.assertEqual(gt(0x1234), {"ret": 0x1234})
        self.assertEqual(gt(0x100000001), {"ret": 1})
        gs = assets.global_select_44ad4c
        self.assertEqual(gs(0), {"ret": 0x4620E6})
        self.assertEqual(gs(5), {"ret": 0x4719E0})
        self.assertEqual(gs(0x100000000), {"ret": 0x4620E6})
        self.assertEqual(assets.global4620dc_census(),
                         {"count": 94, "first": 0x401F71,
                          "last": 0x4538D4})

    def test_global4620dc_clear_44ad2d(self):
        # slice 442: pair-clear + full [4620dc] census
        self.assertEqual(assets.global4620dc_clear_44ad2d(),
                         {"stores": {0x4620DC: 0, 0x4620E0: 0},
                          "steps": ["push_edx", "zero_pair",
                                    "pop_edx_ret"]})
        cen = assets.global4620dc_census_full()
        self.assertEqual(cen["total_refs"], 9)
        self.assertEqual(len(cen["stores"]), 4)
        self.assertEqual(len(cen["loads"]), 5)
        self.assertEqual(cen["stores"][-1], 0x44AD33)
        self.assertEqual(cen["obj4719e0_refs"], 3)
        self.assertEqual(cen["obj4620e6_refs"], 1)

    def test_registryinsert_44ab90(self):
        # slice 443: list registry insert + census
        ins = assets.registry_insert_44ab90
        self.assertEqual(ins(0x111, 0x222, 0, 5),
                         {"ret": 0, "steps": ["alloc16_44dc6c"]})
        self.assertEqual(ins(0x111, 0x222, 0x9000, 0),
                         {"ret": 1,
                          "node_fields": {0: 1, 4: 0x222, 8: 0x111},
                          "steps": ["alloc16_44dc6c",
                                    "append_tail_4621a0"]})
        self.assertEqual(ins(0x111, 0x222, 0x9000, 4)["ret"], 5)
        self.assertEqual(ins(0x111, 0x222, 0x9000, 4)
                         ["node_fields"][0], 5)
        self.assertEqual(assets.registry_census_44ab90(),
                         {"count": 27, "first": 0x4036AB,
                          "last": 0x45402B})

    def test_registrylookup_44ad64(self):
        # slice 444: registry walk lookup + word pair + head refs
        lk = assets.registry_lookup_44ad64
        ent = [(0, 0xA0), (1, 0xA1), (2, 0xA2)]
        self.assertEqual(lk(2, 9, ent)["ret"], 0xA2)
        self.assertEqual(lk(2, 9, ent)["key"], 2)
        self.assertEqual(lk(0, 9, ent)["ret"], 0x45D09C)
        self.assertEqual(lk(0, 9, ent)["key"], 9)
        self.assertEqual(lk(0, 0, [(0, 0xB0)])["ret"], 0xB0)
        self.assertEqual(lk(5, 9, [(9, 0xC9)])["ret"], 0x45D09C)
        self.assertEqual(lk(1, 9, ent),
                         {"ret": 0xA1, "key": 1,
                          "steps": ["walk_4621a0", "hit_dword4"]})
        self.assertEqual(assets.global4620e4_set_44ada4(0x12345678,
                                                        0xABCD),
                         {"old_word": 0xABCD, "stored": 0x5678})
        self.assertEqual(assets.global4620e4_get_44adb8(0xABCD),
                         {"ret_word": 0xABCD})
        self.assertEqual(assets.registry_head_refs_4621a0(),
                         {"imm_refs": [0x44ABB6, 0x44AC35, 0x44AD7B],
                          "load_4621ac": [0x44ABB0]})

    def test_selectdefault_40f456(self):
        # slice 445: select sole caller + dead-helper census
        sd = assets.select_default_40f456
        self.assertEqual(sd(0, 0), {"branch": "select_default",
                                    "ret": 0x4620E6})
        self.assertEqual(sd(0, 5)["ret"], 0x4719E0)
        self.assertEqual(sd(0x9000, 0)["branch"], "use_arg_40f45f")
        cen = assets.dead_helpers_census_44ad64()
        self.assertEqual(cen[0x44AD64]["e8_callers"], 0)
        self.assertEqual(cen[0x44ADA4]["ptr_dwords"], 0)
        self.assertEqual(cen[0x44ADB8]["imm_refs"], 0)
        self.assertEqual(cen[0x44AD4C]["e8_callers"], 1)

    def test_argpath_40f45f(self):
        # slice 446: arg-path copy/clear + converge tail
        self.assertEqual(assets.argpath_copy_40f45f(0x777),
                         {"slot100_final": 0,
                          "steps": ["store_argptr_slot100",
                                    "call44de08",
                                    "clear_slot100"]})
        self.assertEqual(assets.converge_tail_40f484(),
                         {"fmt_va": 0x45C260,
                          "steps": ["call450430",
                                    "call451bc9_fmt",
                                    "mov46244a_call451beb",
                                    "call443a7c",
                                    "eax1_call43fa6b"]})

    def test_accumulate_40f4bc(self):
        # slice 447: signed accumulator flag/value updates
        ac = assets.accumulate_40f4bc
        self.assertEqual(ac(1, 10, 3, 5, 0), {"value": 7, "flag": 1})
        self.assertEqual(ac(1, 10, 3, 7, 0), {"value": 7, "flag": 0})
        self.assertEqual(ac(0, 10, 3, 0, 20), {"value": 13, "flag": 0})
        self.assertEqual(ac(0, 10, 3, 0, 13), {"value": 13, "flag": 1})
        # signed jl: -1 is NOT > 0 / NOT >= 0 in signed order
        self.assertEqual(ac(1, 0, 1, 0, 0),
                         {"value": 0xFFFFFFFF, "flag": 0})
        self.assertEqual(ac(0, 0xFFFFFFFE, 1, 0, 0),
                         {"value": 0xFFFFFFFF, "flag": 0})

    def test_direction_40f4f0(self):
        # slice 448: octant direction classifier codes
        dc = assets.direction_code_40f4f0
        self.assertEqual(dc(5, 5, 5, 5), 8)
        self.assertEqual(dc(10, 0, 0, 0), 6)
        self.assertEqual(dc(0, 10, 0, 0), 0)
        self.assertEqual(dc(0, 0xFFF6, 0, 0), 4)
        self.assertEqual(dc(0xFFF6, 0xFFF6, 0, 0), 3)
        self.assertEqual(dc(0xFFF6, 0, 0, 0), 2)
        self.assertEqual(dc(0xFFF6, 10, 0, 0), 1)
        self.assertEqual(dc(10, 10, 0, 0), 7)
        self.assertEqual(dc(10, 0xFFF6, 0, 0), 5)
        self.assertEqual(dc(10, 3, 0, 0), 6)
        self.assertEqual(dc(3, 10, 0, 0), 0)

    def test_direction4_40f5bc(self):
        # slice 449: slope-4 classifier (differs from s448) + rotates
        dc = assets.direction_code_slope4_40f5bc
        self.assertEqual(dc(5, 5, 5, 5), 8)
        self.assertEqual(dc(10, 3, 0, 0), 7)
        self.assertEqual(dc(10, 0xFFF6, 0, 0), 4)
        self.assertEqual(dc(0xFFF6, 0xFFF6, 0, 0), 3)
        self.assertEqual(dc(0xFFF6, 5, 0, 0), 1)
        self.assertEqual(dc(0xFFF6, 10, 0, 0), 0)
        self.assertEqual(dc(0xFFF6, 0xFFFD, 0, 0), 3)
        self.assertEqual(dc(10, 0xFFFD, 0, 0), 5)
        self.assertEqual(dc(0xFFF6, 0, 0, 0), 2)
        self.assertEqual(dc(10, 0, 0, 0), 6)
        self.assertEqual(assets.direction_rot_inc_40f670(0), 1)
        self.assertEqual(assets.direction_rot_inc_40f670(7), 0)
        self.assertEqual(assets.direction_rot_inc_40f670(0xFF), 0)
        self.assertEqual(assets.direction_rot_dec_40f678(0), 7)
        self.assertEqual(assets.direction_rot_dec_40f678(3), 2)

    def test_pointcopy_40f680(self):
        # slice 450: point-copy store + classifier/copy censuses
        self.assertEqual(assets.point_copy_store_40f680(0x11223344,
                                                        0x5566, 0x77889),
                         {"dword0": 0x11223344, "word4": 0x5566,
                          "word6": 0x7889})
        self.assertEqual(assets.pointcopy_census_40f680(),
                         {"count": 17, "first": 0x403991,
                          "last": 0x43F933})
        self.assertEqual(assets.classifier_census_40f4f0(),
                         {"count": 11, "first": 0x40E704,
                          "last": 0x4329DA})
        self.assertEqual(assets.classifier_census_40f5bc(),
                         {"count": 1, "first": 0x4199A0,
                          "last": 0x4199A0})

    def test_slope4caller_4199a0(self):
        # slice 451: slope4 store decision + mask builder loops
        ss = assets.slope4_caller_store_4199a0
        self.assertEqual(ss(3, 3)["store"], False)
        self.assertEqual(ss(8, 1)["store"], False)
        self.assertEqual(ss(5, 1), {"branch": "store_fa",
                                    "store": True, "value": 5})
        dm = assets.direction_mask_build_4329e5
        self.assertEqual(dm(6, 0), {"mask": 0x40, "final_code": 6})
        self.assertEqual(dm(6, 8), {"mask": 0xFF, "final_code": 1})
        self.assertEqual(dm(0, 2), {"mask": 0x81, "final_code": 0})
        self.assertEqual(dm(5, 4), {"mask": 0x78, "final_code": 6})

    def test_maskconsume_432a40(self):
        # slice 452: mask consumer decisions (word ax test)
        mc = assets.mask_consumer_432a40
        self.assertEqual(mc(0xFF, 0, 9)["branch"], "ret0_432a95")
        self.assertEqual(mc(0xFF, 0x5000, 0)["branch"],
                         "join432398")
        self.assertEqual(mc(0xFF, 0x5000, 0x10000)["branch"],
                         "join432398")
        self.assertEqual(mc(0xFF, 0x5000, 7)["branch"],
                         "timer80_store30")
        self.assertEqual(mc(0xFF, 0x5000, 7)["steps"][-1], "store30")
        mv = assets.mask_variant_decide_432aa0
        self.assertEqual(mv(0)["branch"], "join432398")
        self.assertEqual(mv(0x10000)["branch"], "join432398")
        self.assertEqual(mv(3)["branch"], "timer80_store30")

    def test_timercb_432454(self):
        # slice 453: self-rescheduling timer callback branches
        cb = assets.timer_cb_432454
        self.assertEqual(cb(0), {"branch": "join432398",
                                 "steps": ["call432408"]})
        self.assertEqual(cb(0x10000)["branch"], "join432398")
        self.assertEqual(cb(5),
                         {"branch": "reschedule80",
                          "steps": ["call432408",
                                    "call443c5c_80_self",
                                    "store30"]})

    def test_spawnlink_432488(self):
        # slice 454: spawn-link gates + node field stores
        sl = assets.spawn_link_432488
        self.assertEqual(sl(0, 9, 9, 9, 1, 2),
                         {"ret": 0, "branch": "ret0_432525"})
        self.assertEqual(sl(0x5000, 0, 9, 9, 1, 2)["branch"],
                         "ret_432525")
        # coincident-zero order pins (R1 s454): edi gate before ax gate,
        # ax gate before saved_bx gate
        self.assertEqual(sl(0, 0, 9, 9, 1, 2),
                         {"ret": 0, "branch": "ret0_432525"})
        self.assertEqual(sl(0x5000, 0, 0, 9, 1, 2)["branch"],
                         "ret_432525")
        self.assertEqual(sl(0x5000, 1, 0, 9, 1, 2),
                         {"ret": 1, "branch": "early1_432520"})
        spawned = sl(0x5000, 1, 7, 0, 0x111, 0x222)
        self.assertEqual(spawned["branch"], "spawned_join432398")
        self.assertEqual(spawned["fields"],
                         {0x38: 0x5000, 0x3C: 0x111, 0x3E: 0x222})
        self.assertEqual(sl(0x5000, 1, 7, 0x10000, 0x111, 0x222)
                         ["branch"], "spawned_join432398")
        self.assertEqual(sl(0x5000, 1, 7, 5, 0x111, 0x222)["branch"],
                         "spawned_timer80")

    def test_spawnattempt_43252c(self):
        # slice 455: point sums + spawn gates + f34/second-query exits
        sa = assets.spawn_attempt_43252c
        base = sa(0xFFF0, 0x0005, 0xFFFE, 0xFFFF, 1, 0, 0, 0, 0, 0)
        self.assertEqual((base["px"], base["py"]), (65519, 3))
        self.assertEqual(base["branch"], "ret_4325e2_ax4065f8")
        self.assertEqual(sa(0, 0, 0, 0, 0, 1, 1, 0, 0, 0)["branch"],
                         "ret0_flag1")
        # si/di BOTH word-tested (66-prefix @432594/@432599, R1 s455):
        # si=0x10000 word-zero skips spawn even with di nonzero
        skip = sa(0, 0, 0, 0x10000, 1, 1, 0x40, 1, 0, 0)
        self.assertEqual(skip["spawned"], False)
        skip2 = sa(0, 0, 0, 1, 0x10000, 1, 0x40, 1, 0, 0)
        self.assertEqual(skip2["spawned"], False)
        self.assertEqual(skip["branch"], "ret0_f34zero")
        full = sa(0, 0, 0, 1, 1, 1, 0x40, 1, 0, 0)
        self.assertEqual(full["spawned"], True)
        self.assertEqual(full["branch"], "ret0_f34zero")
        self.assertEqual(sa(0, 0, 0, 1, 1, 1, 0x40, 1, 9, 0)
                         ["branch"], "ret_ax_4325e2")
        self.assertEqual(sa(0, 0, 0, 1, 1, 1, 0x40, 1, 9, 2),
                         {"px": 1, "py": 0, "branch": "ret1_slot8",
                          "ret": 1, "spawned": True})

    def test_regappend_4325ec(self):
        # slice 456: chain walk hit/miss/empty + append result
        af = assets.registry_append_find_4325ec
        self.assertEqual(af(0x111, [], 1),
                         {"branch": "ret0_miss", "ret": 0,
                          "steps": ["walk4664fc"]})
        self.assertEqual(af(0x222, [0x111, 0x222], 1),
                         {"branch": "append_hit", "index": 1,
                          "ret": 1,
                          "steps": ["walk4664fc",
                                    "call44e2d8_head48"]})
        self.assertEqual(af(0x999, [0x111], 1)["branch"],
                         "ret0_miss")
        self.assertEqual(af(0x111, [0x111], 0)["ret"], 0)
        self.assertEqual(af(0x111, [0x111], 0)["branch"],
                         "append_hit")

    def test_gridbit_432640(self):
        # slice 457: grid index/bit + f34 gate + tail decide
        gi = assets.grid_index_432640
        self.assertEqual(gi(4, 6, 3),
                         {"idx": 18, "byte_off": 2, "rem": 2})
        self.assertEqual(gi(3, 0xFFFF, 2),
                         {"idx": 65541, "byte_off": 8192, "rem": 5})
        neg = gi(65535, 65535, 65535)
        self.assertEqual(neg["byte_off"], -8192)
        self.assertEqual(neg["rem"], 0)
        bs = assets.grid_bit_set_432680
        self.assertEqual(bs(0x08, 0x08)["branch"], "already_432766")
        self.assertEqual(bs(0x00, 0x08),
                         {"branch": "set_bit", "newbyte": 0x08})
        self.assertEqual(bs(0xF0, 0x0F)["newbyte"], 0xFF)
        fg = assets.f34_gate_432699
        self.assertEqual(fg(14), {"rem": 0, "call41d71c": True})
        self.assertEqual(fg(15)["call41d71c"], False)
        self.assertEqual(fg(0xFFFFFFF2),
                         {"rem": 0, "call41d71c": True})
        self.assertEqual(fg(0xFFFFFFF1)["rem"], -1)
        td = assets.tail_decide_4326be
        self.assertEqual(td(0, 1, 0, 4, 0x5000, False)["branch"],
                         "dec_counter_432760")
        self.assertEqual(td(0, 2, 0, 0, 0, False)["branch"],
                         "dec_counter_432760")
        self.assertEqual(td(9, 2, 0, 4, 0x5000, False)["branch"],
                         "append_then_dec")
        self.assertEqual(td(9, 2, 0, 4, 0x5000, True)["branch"],
                         "dec_counter_432760")
        self.assertEqual(td(9, 2, 1, 4, 0x5000, False)["ebx_fin"], 0)

    def test_masktable_4613d0(self):
        # slice 458: bit-mask table window + sole ref census
        mt = assets.mask_table_4613d0
        self.assertEqual(mt(0), 1)
        self.assertEqual(mt(7), 128)
        self.assertEqual(mt(3), 8)
        self.assertEqual(mt(-1), 0)
        self.assertEqual(mt(-2), 0)
        self.assertEqual(mt(-3), 0x2420)
        self.assertIsNone(mt(8))
        self.assertIsNone(mt(-8))
        self.assertEqual(assets.mask_table_refs_4613d0(),
                         {"count": 1, "sites": [0x432680]})

    def test_nodecreate_432810(self):
        # slice 459: node creator fields/links + grid alloc size
        nc = assets.node_create_432810
        self.assertEqual(nc(False, 1, 2, 3, 4, 5, 6, 7)["branch"],
                         "assert2710_ret0")
        linked = nc(True, 0xA0, 0xB0, 0xC0, 0xD0, 0x1FF, 0x111, 0x222)
        self.assertEqual(linked["branch"], "link_ref_inc")
        self.assertEqual(linked["fields"][0x34], 0xD0)
        self.assertEqual(linked["fields"][0x5C], 0xFF)
        self.assertEqual(linked["fields"][0xC], 0xA0)
        self.assertEqual(linked["fields"][0x8], 0xB0)
        self.assertEqual(linked["head48_flags"], 4)
        self.assertNotIn(0x2C, linked["fields"])
        selflinked = nc(True, 0xA0, 0xB0, 0xC0, 0, 0, 0x111, 0x222)
        self.assertEqual(selflinked["branch"], "link_self_41d1a8")
        self.assertEqual(selflinked["fields"][0x34], "self")
        self.assertEqual(selflinked["fields"][0x2C], 0)
        ga = assets.node_grid_alloc_4328c3
        self.assertEqual(ga(4, 3), {"size": 2})
        self.assertEqual(ga(16, 16), {"size": 32})
        self.assertEqual(assets.node_link2_4328fb(0)["branch"],
                         "skip4229a0")
        self.assertEqual(assets.node_link2_4328fb(3)["branch"],
                         "store20_4229a0")

    def test_fieldget_41d1a8(self):
        # slice 460: field getters + gate41d1b4 branches
        self.assertEqual(assets.field36_get_41d1a8(0x11223344),
                         {"ret": 0x11223344})
        self.assertEqual(assets.field36_get_41d1a8(0x100000001),
                         {"ret": 1})
        self.assertEqual(assets.field3e_get_41d1ac(0xABCD),
                         {"ret_word": 0xABCD})
        gt = assets.gate41d1b4
        self.assertEqual(gt(0x04, 0x19, 5, 9),
                         {"ret": 0, "branch": "flag2f_bit2"})
        self.assertEqual(gt(0x00, 0x19, 5, 9),
                         {"ret": 0, "branch": "kind19"})
        self.assertEqual(gt(0, 0x18, 5, 9),
                         {"ret": 1, "branch": "compare"})
        self.assertEqual(gt(0, 0x18, 9, 5)["ret"], 0)
        self.assertEqual(gt(0, 0x18, 0xFFFF, 0xFFFFFFFF)["ret"], 0)

    def test_walkmark_41d1e8(self):
        # slice 461: walk-mark all hits, ret0 always
        wm = assets.walk_mark_41d1e8
        self.assertEqual(wm(0x1234, [0x1234, 0x9999, 0x1234]),
                         {"ret": 0, "marked": [0, 2],
                          "steps": ["walk46555c_chain"]})
        self.assertEqual(wm(0x111, [])["marked"], [])
        self.assertEqual(wm(0x10000, [0])["marked"], [])
        self.assertEqual(wm(0x9999, [0x1234])["marked"], [])

    def test_chargeop_41d236(self):
        # slice 462: charge dispatch/table/case ops/clamp
        self.assertEqual(assets.charge_table_41d21c()["entries"],
                         [0x41D258, 0x41D258, 0x41D274, 0x41D27D,
                          0x41D2DB, 0x41D285])
        dp = assets.charge_dispatch_41d236
        self.assertEqual(dp(1, 3)["branch"], "exit_41d397")
        self.assertEqual(dp(0, 0)["branch"], "clamp_41d360")
        self.assertEqual(dp(0, 7)["branch"], "clamp_41d360")
        self.assertEqual(dp(0, 1)["target"], 0x41D258)
        self.assertEqual(dp(0, 2)["target"], 0x41D258)
        self.assertEqual(dp(0, 6)["target"], 0x41D285)
        self.assertEqual(assets.charge_op_mul46_41d258(0x10002, 5, 1000),
                         {"w46": 2005, "dword32": 2005})
        self.assertEqual(assets.charge_op_mul46_41d258(0x1FFFF, 0xFFFF,
                                                       0xFFFF)["w46"], 0)
        self.assertEqual(assets.charge_op_add4a_41d274(0x12345, 0xF000),
                         {"w4a": 0x1345})
        self.assertEqual(assets.charge_op_add36_41d27d(0x20, 0xFFFFFFF0),
                         {"d36": 0x10})
        self.assertEqual(assets.charge_clamp_41d360(10, 4, 9, 4, 7),
                         {0x36: 4, 0x48: 4, 0x4A: 4, 0x3E: 1})
        self.assertEqual(assets.charge_clamp_41d360(0xFFFFFFFF, 5, 1, 2, 3)
                         [0x36], 0xFFFFFFFF)

    def test_chargecase45_41d285(self):
        # slice 463: case4 rng value/table + case5 gate + converge store
        self.assertEqual(assets.charge_table_4600a4(0), 5)
        self.assertEqual(assets.charge_table_4600a4(6), 13)
        self.assertEqual(assets.charge_table_4600a4(-1), 0)
        self.assertIsNone(assets.charge_table_4600a4(7))
        c4 = assets.charge_case4_edi_41d2db
        self.assertEqual(c4(5, 999), {"edi": 5, "src": "arg"})
        self.assertEqual(c4(0, 8), {"edi": 9, "src": "rng"})
        self.assertEqual(c4(0, 0xFFFFFFFF), {"edi": 3, "src": "rng"})
        self.assertEqual(c4(15, 0)["src"], "rng")
        self.assertEqual(c4(14, 0)["edi"], 14)
        c5 = assets.charge_case5_gate_41d285
        self.assertEqual(c5(6), {"branch": "exit360"})
        self.assertEqual(c5(7), {"branch": "mark_inc",
                                 "new_word44": 8})
        self.assertEqual(c5(12)["new_word44"], 13)
        self.assertEqual(c5(13)["branch"], "exit360")
        self.assertEqual(c5(0xFFFF)["branch"], "exit360")
        self.assertEqual(assets.charge_converge_41d34b(0x1234, 0xABCD),
                         {"index": 0x1234, "stored": 0xABCD})

    def test_rngstep_43fa07(self):
        # slice 464: LCG rng step/seed + count-table census
        rs = assets.rng_step_43fa07
        self.assertEqual(rs(1), {"new_state": 1103527590, "ret": 16838})
        self.assertEqual(rs(0), {"new_state": 12345, "ret": 0})
        self.assertEqual(assets.rng_seed_store_43fa2b(False, 777),
                         {"stored": False})
        self.assertEqual(assets.rng_seed_store_43fa2b(True, 777),
                         {"stored": True, "value": 777})
        cen = assets.count_table_refs_465772()
        self.assertEqual(cen["count"], 15)
        self.assertEqual(len(cen["sites"]), 15)
        self.assertEqual(cen["sites"][12], 0x41D358)

    def test_rngstateptr_43f9fd(self):
        # slice 465: state ptr offset + seed init + callback census
        self.assertEqual(assets.rng_state_ptr_43f9fd(0x1000),
                         {"ptr": 0x100C})
        self.assertEqual(assets.rng_state_ptr_43f9fd(0)["ptr"], 12)
        self.assertEqual(assets.seed_init_401066(0x77),
                         {"stored_value": 0x77,
                          "steps": ["call43f9ce_arg0",
                                    "call43fa2b_seed"]})
        cen = assets.callback_census_4626b4()
        self.assertEqual(cen["call_refs"], 45)
        self.assertEqual(cen["reg_stores"], 0)
        self.assertEqual(cen["imm_stores"], [0x457B47])
        self.assertEqual(cen["imm_value"], 0x4578D0)
        self.assertEqual(cen["initial_dword"], 0x452A56)
        self.assertEqual(cen["seed_callers"], [0x40106B])

    def test_crtcb_452a56(self):
        # slice 466: CRT callback bodies + slot dwords
        self.assertEqual(assets.crt_initial_cb_452a56(0x5000),
                         {"ret": 0x5000})
        self.assertEqual(assets.crt_initial_cb_452a56(0)["ret"], 0)
        rc = assets.crt_runtime_cb_4578d0
        self.assertEqual(rc(0x6000, 0x7000),
                         {"ret": 0x6000, "src": "lookup45b454"})
        self.assertEqual(rc(0, 0x7000),
                         {"ret": 0x7000, "src": "fallback45963c"})
        self.assertEqual(assets.callback_slots_4626b4(),
                         {"slots": {0x4626B0: 0xFFFFFFFF,
                                    0x4626B4: 0x452A56,
                                    0x4626B8: 0x452A5B,
                                    0x4626BC: 0x452A5B,
                                    0x4626C0: 0x452A5C}})

    def test_tlsget_45b454(self):
        # slice 467: TlsGetValue thunk identity + fallback branches
        self.assertEqual(assets.iat_slot_45b454(),
                         {"slot": 0x473554,
                          "import": "TlsGetValue"})
        tf = assets.tls_fallback_45963c
        self.assertEqual(tf(0, 0x5000),
                         {"ret": 0, "branch": "ret0_noinit"})
        self.assertEqual(tf(1, 0x5000),
                         {"ret": 0x5000, "branch": "tls_hit"})
        self.assertEqual(tf(1, 0),
                         {"ret": 0, "branch": "ret0_alloc45a0cb"})

    def test_threadinit_45797b(self):
        # slice 468: thread-init check + block get + TlsAlloc init
        tc = assets.thread_init_check_45797b
        self.assertEqual(tc(0xFFFFFFFF, 5, 5),
                         {"ret": 0, "branch": "no_slot"})
        self.assertEqual(tc(3, 0, 5),
                         {"ret": 0, "branch": "null_block"})
        self.assertEqual(tc(3, 0x5000, 9),
                         {"ret": 1, "branch": "tls_set_done"})
        # R1 s468: cleanup ret pinned exact (xor eax after 4543e4)
        self.assertEqual(tc(3, 0x5000, 0),
                         {"ret": 0, "branch": "cleanup4543e4_ret0"})
        tb = assets.thread_block_4578f0
        self.assertEqual(tb(0x4000, 0),
                         {"ret": 0x4000, "branch": "block_ready",
                          "field_c": 1, "alloc52": False})
        self.assertEqual(tb(0, 0x6000),
                         {"ret": 0x6000, "branch": "block_ready",
                          "field_c": 1, "alloc52": True})
        self.assertEqual(tb(0, 0),
                         {"ret": 0, "branch": "null_ret0",
                          "alloc52": False})
        ti = assets.tls_alloc_init_45792f
        self.assertEqual(ti(5, 0, []), {"slot": 5, "ret": 1})
        self.assertEqual(ti(0xFFFFFFFF, 0, []),
                         {"slot": 0xFFFFFFFF, "ret": 0})
        self.assertEqual(ti(1, 0x8000, [2, 0xFFFFFFFF]),
                         {"slot": 0xFFFFFFFF, "ret": 0})
        self.assertEqual(ti(3, 0x8000, [9])["slot"], 3)

    def test_joingate_432398(self):
        # slice 469: field40 getter + join detach + gate 432408 + helper 4327b8 + census
        self.assertEqual(assets.field40_get_41d704(0x12340000, 0xABCD),
                         {"ret": 0x1234ABCD, "ret_masked_ffff": 0xABCD})
        jd = assets.join_detach_432398
        self.assertEqual(jd(0x777, True, 5),
                         {"steps": ["call41d704", "and_ffff", "call422c24"],
                          "timer_clear_443d84": True, "field30_after": 0,
                          "store_field8_50_zero": True,
                          "branch": "keep_selflinked", "destroy_steps": []})
        self.assertEqual(jd(0, True, 5)["timer_clear_443d84"], False)
        self.assertEqual(jd(0x777, False, 5)["branch"], "destroy")
        self.assertEqual(jd(0x777, True, 0)["branch"], "destroy")
        self.assertEqual(jd(0x777, False, 5)["destroy_steps"],
                         ["pool44e804_4664f4", "head44e670_48",
                          "free44dc8c_field40", "free44dc8c_node"])
        gd = assets.gate_decide_432408
        self.assertEqual(gd(0xFFFFFFFF, 9, 1, 3, 1),
                         {"branch": "parent24_nonpos_ret0", "ret": 0})
        self.assertEqual(gd(0, 9, 1, 3, 1)["branch"], "parent24_nonpos_ret0")
        self.assertEqual(gd(0x80000000, 9, 1, 3, 1)["ret"], 0)
        self.assertEqual(gd(5, 0, 0, 0x7FFF, 1),
                         {"branch": "counter_join_ok_ret1", "ret": 1,
                          "new_counter28": 0x8000, "edx_sx": 32767})
        self.assertEqual(gd(5, 0, 0, 0x8000, 0),
                         {"branch": "counter_join0_ret0", "ret": 0,
                          "new_counter28": 0x8001, "edx_sx": -32768})
        self.assertEqual(gd(5, 9, 0x10000, 3, 1),
                         {"branch": "spawn_word0_ret", "ret": 0x10000})
        self.assertEqual(gd(5, 9, 0x10001, 3, 7),
                         {"branch": "counter_join_ok_ret1", "ret": 1,
                          "new_counter28": 4, "edx_sx": 3})
        jh = assets.join_helper_4327b8
        self.assertEqual(jh(0x10000, 0x2A),
                         {"branch": "gridbit432620_ret1", "ret": 1,
                          "field44": 1,
                          "steps": ["field44_zero", "call432620",
                                    "field44_one"]})
        self.assertEqual(jh(0, 0x2A)["branch"], "gridbit432620_ret1")
        self.assertEqual(jh(0x8000, 0x2A),
                         {"branch": "call4524b0_ret_field44", "ret": 0x2A,
                          "field44": 0x2A, "edx_sx": -32768,
                          "steps": ["field44_zero", "call44add0",
                                    "call4524b0_432770", "load_field44"]})
        self.assertEqual(jh(5, 0)["ret"], 0)
        cen = assets.join_gate_census_432398()
        self.assertEqual(cen["sites_432398"],
                         [0x43247D, 0x43251B, 0x4329B4, 0x432A90,
                          0x432AE4, 0x432B38])
        self.assertEqual(cen["sites_432408"],
                         [0x432459, 0x4324F9, 0x432992, 0x432A6E,
                          0x432AC0, 0x432B14])
        self.assertEqual(cen["sites_4327b8"], [0x432439])
        self.assertEqual(cen["sites_41d704"],
                         [0x43234A, 0x4323A5, 0x4328FB])
        self.assertEqual(len(cen["sites_422c24"]), 9)
        self.assertEqual(cen["sites_422c24"][-1], 0x4323AF)

    def test_threadreg_459673(self):
        # slice 470: alloc-many + thread register/unregister + census
        am = assets.alloc_mul_459747
        self.assertEqual(am(1, 0x10, 0x6000),
                         {"size": 0x10, "ret": 0x6000,
                          "zeroed_44fa50": True})
        self.assertEqual(am(3, 0x100, 0),
                         {"size": 0x300, "ret": 0, "zeroed_44fa50": False})
        self.assertEqual(am(0x10000, 0x10000, 7)["size"], 0)
        tr = assets.thread_register_459673
        self.assertEqual(tr(0xAAAA, 0xBBBB, 0, 0, 1, 0x1234),
                         {"branch": "alloc_fail_ret0", "ret": 0,
                          "steps": ["lock4626e0", "alloc459747_1x16",
                                    "unlock4626e4"]})
        # R1 s470: alloc-fail priority over exists (both bad)
        self.assertEqual(tr(0xAAAA, 0xBBBB, 0, 9, 1, 0x1234),
                         {"branch": "alloc_fail_ret0", "ret": 0,
                          "steps": ["lock4626e0", "alloc459747_1x16",
                                    "unlock4626e4"]})
        self.assertEqual(tr(0xAAAA, 0xBBBB, 0x6000, 9, 1, 0x1234),
                         {"branch": "exists_free_ret0", "ret": 0,
                          "steps": ["lock4626e0", "alloc459747_1x16",
                                    "check45a95a", "free4543e4_node",
                                    "unlock4626e4"]})
        self.assertEqual(tr(0xAAAA, 0xBBBB, 0x6000, 0, 1, 0x1234),
                         {"branch": "registered_ret1", "ret": 1,
                          "steps": ["lock4626e0", "alloc459747_1x16",
                                    "check45a95a", "store_node8_blk",
                                    "store_node4_key", "store_nodec_byte52",
                                    "push_head472a68", "unlock4626e4"],
                          "stores": {"node8": 0xBBBB, "node4": 0xAAAA,
                                     "nodec": 1, "node0": 0x1234,
                                     "head_after": 0x6000}})
        tu = assets.thread_unregister_4596d4
        self.assertEqual(tu(True, True, 0x77),
                         {"branch": "found_unlink", "ret": 0x77,
                          "steps": ["lock4626e0", "walk472a68",
                                    "free4543e4_field8", "unlink_headslot",
                                    "free4543e4_node", "unlock4626e4"]})
        self.assertEqual(tu(True, False, 0)["steps"],
                         ["lock4626e0", "walk472a68", "unlink_headslot",
                          "free4543e4_node", "unlock4626e4"])
        self.assertEqual(tu(False, True, 0x55),
                         {"branch": "not_found", "ret": 0x55,
                          "steps": ["lock4626e0", "walk472a68",
                                    "unlock4626e4"]})
        self.assertEqual(assets.thread_callees_census_459673(),
                         {"sites_459673": [0x4579A0, 0x457B30],
                          "sites_4596d4": [0x4579EF],
                          "sites_459747": [0x457904, 0x45968C]})

    def test_transapply_422c24(self):
        # slice 471: transition apply walk + cb passthrough + size census
        ta = assets.transition_apply_422c24
        self.assertEqual(ta(0, 0x9000, [(5, 0xAAAA, 1)], 5, 0xFFFFFFFF,
                            0x33, 0x44),
                         {"branch": "gate_off", "ret": 5, "steps": []})
        self.assertEqual(ta(1, 0x9000, [], 5, 0xFFFFFFFF, 0x33, 0x44),
                         {"branch": "empty_head", "ret": 0x9000, "steps": []})
        self.assertEqual(ta(1, 0x9000, [(0, 0xAAAA, 1)], 5, 0xFFFFFFFF,
                            0x33, 0x44),
                         {"branch": "empty_head", "ret": 0x9000, "steps": []})
        nodes = [(5, 0x1111, 1), (7, 0x2222, 0)]
        self.assertEqual(ta(1, 0x9000, nodes, 7, 0xFFFFFFFF, 0x33, 0x44),
                         {"branch": "found_4509c0", "ret": 0x33,
                          "call_arg_eax": 0x2222,
                          "steps": ["walk_node", "walk_node", "call4509c0"]})
        self.assertEqual(ta(1, 0x9000, nodes, 7, 3, 0x33, 0x44),
                         {"branch": "found_450b40", "ret": 0x44,
                          "call_arg_eax": 0x2222, "call_arg_edx": 3,
                          "steps": ["walk_node", "walk_node", "call450b40"]})
        self.assertEqual(ta(1, 0x9000, [(5, 0, 1), (7, 0x2222, 0)], 5,
                            0xFFFFFFFF, 0x33, 0x44),
                         {"branch": "exhausted", "ret": 0x901C,
                          "steps": ["walk_node", "walk_node"]})
        self.assertEqual(ta(1, 0x9000, [(5, 0x1111, 0)], 0x10005,
                            0xFFFFFFFF, 0x33, 0x44),
                         {"branch": "exhausted", "ret": 0x900E,
                          "steps": ["walk_node"]})
        self.assertEqual(ta(1, 0x9000, [(5, 9, 0)], 5, 0xFFFFFFFF,
                            0x33, 0x44),
                         {"branch": "found_4509c0", "ret": 0x33,
                          "call_arg_eax": 9,
                          "steps": ["walk_node", "call4509c0"]})
        self.assertEqual(assets.lookup_cb_45a95a(0x1234),
                         {"ret": 0x1234, "slot": 0x462A10})
        self.assertEqual(assets.size_global_census_4629d4(),
                         {"image_value": 0xE2,
                          "loads": [0x455EE5, 0x455EF5, 0x4578FE, 0x459137,
                                    0x45AE13, 0x45AE21],
                          "stores": [0x45913F]})

    def test_release_4509c0(self):
        # slice 472: slot release pair + head swap + size add
        ra = assets.release_all_4509c0
        self.assertEqual(ra(0, 0x5000, [True] * 8),
                         {"branch": "gate_off", "released_offsets": [],
                          "steps": []})
        self.assertEqual(ra(1, 0, [True] * 8)["branch"], "null_base")
        self.assertEqual(ra(1, 0x5000, [1, 0, 1, 0, 0, 0, 0, 1]),
                         {"branch": "walk_all_8",
                          "released_offsets": [0, 8, 28],
                          "steps": ["vt48_call", "vt34_call0"] * 3})
        rs = assets.release_slot_450b40
        self.assertEqual(rs(0, 0x5000, 3, True),
                         {"branch": "gate_off", "released": False})
        self.assertEqual(rs(1, 0, 3, True)["branch"], "null_base")
        self.assertEqual(rs(1, 0x5000, -1, True),
                         {"branch": "index_neg", "released": False})
        self.assertEqual(rs(1, 0x5000, 8, True)["branch"], "index_ge8")
        self.assertEqual(rs(1, 0x5000, 7, False),
                         {"branch": "slot_null", "released": False})
        self.assertEqual(rs(1, 0x5000, 7, True),
                         {"branch": "released", "released": True,
                          "slot_offset": 28,
                          "steps": ["vt48_call", "vt34_call0"]})
        hs = assets.head_swap_45a961
        self.assertEqual(hs(0, 0, 0, 0xA1, 0xB2, 0xB3, 8, 12, 16),
                         {"head08": 8, "head0c": 12, "head10": 16,
                          "ret": 0, "stored_eax": None, "stored_edx": None,
                          "stored_ebx": None})
        self.assertEqual(hs(0x100, 0, 0, 0xA1, 0xB2, 0xB3, 8, 12, 16),
                         {"head08": 0xA1, "head0c": 12, "head10": 16,
                          "ret": 0x100, "stored_eax": 8, "stored_edx": None,
                          "stored_ebx": None})
        self.assertEqual(hs(0, 0x200, 0x300, 0xA1, 0xB2, 0xB3,
                            8, 0xC2, 0x10),
                         {"head08": 8, "head0c": 0xB2, "head10": 0xB3,
                          "ret": 0xB3, "stored_eax": None,
                          "stored_edx": 0xC2, "stored_ebx": 0x10})
        self.assertEqual(hs(0x100, 0x200, 0, 0xA1, 0xB2, 0xB3,
                            8, 12, 16)["ret"], 0xB2)
        self.assertEqual(assets.size_global_add_459133(0x10, 0xE2),
                         {"ret": 0xF2, "new_value": 0xF2})
        self.assertEqual(assets.size_global_add_459133(0, 0xE2)["ret"], 0xE2)
        self.assertEqual(assets.size_global_add_459133(0xFFFFFFFF, 2)["ret"],
                         1)

    def test_gatecensus_462414(self):
        # slice 473: device gate census + head cb stubs + lock init/census
        self.assertEqual(assets.device_gate_census_462414(),
                         {"image_value": 0, "total_refs": 21,
                          "stores": [0x450292, 0x45041D], "readers": 19})
        self.assertEqual(assets.head_cb_stubs_45a94c(),
                         {"slots": {0x462A08: 0x45AE9A, 0x462A0C: 0x45AF6E,
                                    0x462A10: 0x45A949},
                          "stub_entries": [0x45A94C, 0x45A953, 0x45A95A],
                          "zero_stub": 0x45A949})
        self.assertEqual(assets.lock_slot_init_457ade(0xAAAA),
                         {"store_4626e0": 0xAAAA, "store_4626e4": 0x45783D})
        self.assertEqual(assets.lock_slot_init_457ade(0)["store_4626e4"],
                         0x45783D)
        self.assertEqual(assets.lock_cb_census_4626e0(),
                         {"image_e0": 0x452A5B, "image_e4": 0x452A5B,
                          "stores": [0x457ADE, 0x457AF7],
                          "calls_e0": [0x45967A, 0x4596D9],
                          "calls_e4": [0x4596C8, 0x459714]})

    def test_lockdecide_457849(self):
        # slice 474: lock body paths + unlock tail
        ld = assets.lock_decide_457849
        self.assertEqual(ld(100, 1, 2, 100),
                         {"branch": "recursive_same_tid",
                          "owner_after": 100, "locked4_after": 1,
                          "count_after": 3,
                          "steps": ["gettid45b46c", "inc_count_c"]})
        self.assertEqual(ld(100, 0, 5, 100)["branch"],
                         "recursive_same_tid")
        self.assertEqual(ld(100, 0, 5, 100)["count_after"], 6)
        self.assertEqual(ld(100, 1, 2, 200),
                         {"branch": "wait_existing",
                          "owner_after": 200, "locked4_after": 1,
                          "count_after": 3,
                          "steps": ["gettid45b46c", "wait45b460",
                                    "store_owner", "inc_count_c"]})
        self.assertEqual(ld(0, 0, 0, 200),
                         {"branch": "create_then_wait",
                          "owner_after": 200, "locked4_after": 1,
                          "count_after": 1,
                          "steps": ["gettid45b46c", "lock_global472a34",
                                    "create45b466", "store_handle_locked1",
                                    "unlock_global472a34", "wait45b460",
                                    "store_owner", "inc_count_c"]})
        self.assertEqual(ld(100, 0, 0xFFFFFFFF, 200)["count_after"], 0)
        ud = assets.unlock_decide_4578ab
        self.assertEqual(ud(0),
                         {"branch": "count_zero_ret", "count_after": 0,
                          "owner_cleared": False, "steps": []})
        self.assertEqual(ud(1),
                         {"branch": "dec_release", "count_after": 0,
                          "owner_cleared": True,
                          "steps": ["clear_owner8", "release45b45a_handle"]})
        self.assertEqual(ud(3),
                         {"branch": "dec_kept", "count_after": 2,
                          "owner_cleared": False, "steps": []})

    def test_lockimports_45b466(self):
        # slice 475: lock thunk imports + head target entry decisions
        self.assertEqual(assets.lock_imports_45b466(),
                         {"create": {"thunk": 0x45B466, "slot": 0x4734B4,
                                     "import": "CreateMutexA",
                                     "sites": [0x457878, 0x457AFD]},
                          "wait": {"thunk": 0x45B460, "slot": 0x473564,
                                   "import": "WaitForSingleObject",
                                   "sites": [0x457895, 0x45AF53]},
                          "release": {"thunk": 0x45B45A, "slot": 0x473530,
                                      "import": "ReleaseMutex",
                                      "sites": [0x4578C6]}})
        hd = assets.head_target_45af6e_decide
        self.assertEqual(hd(0),
                         {"branch": "init4579c8_called",
                          "steps": ["call4626f8", "call457577",
                                    "call4579c8_arg1", "call45b400_arg0"]})
        self.assertEqual(hd(5),
                         {"branch": "already_init_skip",
                          "steps": ["call4626f8", "call457577",
                                    "call45b400_arg0"]})
        ha = assets.head_target_45ae9a_decide
        self.assertEqual(ha(3, 0),
                         {"branch": "main_path", "steps": ["main_45aec5"]})
        self.assertEqual(ha(0xFFFFFFFF, 0),
                         {"branch": "alloc_fail_retm1", "ret": 0xFFFFFFFF,
                          "steps": ["call45792f", "ret_minus1"]})
        self.assertEqual(ha(0xFFFFFFFF, 1),
                         {"branch": "init457a3f_then_main",
                          "steps": ["call45792f", "call457a3f",
                                    "main_45aec5"]})

    def test_nodelink_4229a0(self):
        # slice 476: node link wrapper + transition lookup + census
        nl = assets.node_link_4229a0
        self.assertEqual(nl(0, 0x77, 0x88),
                         {"branch": "gate_off_ret0", "ret": 0, "steps": []})
        self.assertEqual(nl(1, 0x77, 0x88),
                         {"branch": "lookup422a54", "ret": 0x88,
                          "edx_to_422a54": 0x77,
                          "steps": ["call40514c_point", "call422a54_node"]})
        lk = assets.transition_lookup_422a54
        self.assertEqual(lk(0, [(5, 0, 0, 0xAAAA, 0)], 5, 0, 7, 0, 0x44),
                         {"branch": "gate_off", "ret": 0, "steps": []})
        self.assertEqual(lk(1, [], 5, 0, 7, 0, 0x44),
                         {"branch": "empty_head", "ret": 0, "steps": []})
        self.assertEqual(lk(1, [(5, 0, 0, 0xAAAA, 0)], 5, 0, 7, 0, 0x44),
                         {"branch": "match_ret450b28", "ret": 0x44,
                          "steps": ["walk_node", "call450834",
                                    "call450b28"]})
        self.assertEqual(lk(1, [(5, 2, 0, 0xAAAA, 0)], 5, 0x9000, 7, 0,
                            0x44),
                         {"branch": "match_call422cd4", "ret": 0x44,
                          "steps": ["walk_node", "call40508c", "call4229d0",
                                    "call450834", "call450b28",
                                    "call422cd4"]})
        self.assertEqual(lk(1, [(5, 4, 0, 0xAAAA, 0)], 5, 0, 7, 0, 0x44),
                         {"branch": "match_ret450b28", "ret": 0x44,
                          "steps": ["walk_node", "call4507b0",
                                    "call450b28"]})
        low = [(5, 0, 0xFFFFD8F0, 0xAAAA, 0)]
        self.assertEqual(lk(1, low, 5, 0, 7, 0x100, 0x44),
                         {"branch": "match_low450a84_ret0", "ret": 0,
                          "steps": ["walk_node", "call450a84"]})
        self.assertEqual(lk(1, low, 5, 0, 7, 0x800, 0x44),
                         {"branch": "match_ret450b28", "ret": 0x44,
                          "steps": ["walk_node", "call450a84",
                                    "call450834", "call450b28"]})
        self.assertEqual(lk(1, [(5, 0, 0, 0xAAAA, 0)], 9, 0, 7, 0, 0x44),
                         {"branch": "exhausted", "ret": 0,
                          "steps": ["walk_node"]})
        self.assertEqual(lk(1, [(5, 0, 0, 0, 1), (7, 0, 0, 0xBBBB, 0)],
                            7, 0, 7, 0, 0x44),
                         {"branch": "match_ret450b28", "ret": 0x44,
                          "steps": ["walk_node", "walk_node", "call450834",
                                    "call450b28"]})
        self.assertEqual(assets.link_census_4229a0(),
                         {"sites_4229a0": [0x41D510, 0x41D68D, 0x43290C],
                          "sites_422a54": [0x42278C, 0x42297C, 0x422999,
                                           0x4229C4, 0x422C98, 0x4232C2,
                                           0x423626]})

    def test_gridpx_40514c(self):
        # slice 477: grid->pixel scale + census
        gp = assets.grid_to_pixel_40514c
        self.assertEqual(gp(2, 3, 0, 0), {"out_w0": 40, "out_w1": 28})
        self.assertEqual(gp(2, 3, 10, 6), {"out_w0": 30, "out_w1": 22})
        self.assertEqual(gp(0xFFFF, 0xFFFF, 0, 0),
                         {"out_w0": 0xFFF8, "out_w1": 0xFFFC})
        self.assertEqual(gp(0, 0, 20, 9),
                         {"out_w0": 0xFFF4, "out_w1": 0xFFFB})
        self.assertEqual(gp(0x10002, 0x10003, 0x10000, 0x10000),
                         {"out_w0": 40, "out_w1": 28})
        cen = assets.gridpx_census_40514c()
        self.assertEqual(cen["count"], 18)
        self.assertEqual(len(cen["sites"]), 18)
        self.assertEqual(cen["sites"][0], 0x4141C2)
        self.assertEqual(cen["sites"][-1], 0x423611)
        self.assertIn(0x4229BB, cen["sites"])

    def test_midpoint_4229d0(self):
        # slice 478: copy stub + midpoint score bands + census
        self.assertEqual(assets.copy_stub_405078(0x5000),
                         {"ret": 0x5000,
                          "steps": ["call44ae08_src464334"]})
        ms = assets.midpoint_score_4229d0
        self.assertEqual(ms(100, 50, 0x000A0000, 0x00140000, 100),
                         {"branch": "near_ret0", "ret": 0,
                          "new_w0": 105, "new_w1": 60,
                          "steps": ["call405078", "call44aefc"]})
        self.assertEqual(ms(100, 50, 0xFFFE0000, 0, 100)["new_w0"], 99)
        # R1 s478: trunc-half discriminators hi=-1 -> 0, hi=-3 -> -1
        self.assertEqual(ms(100, 50, 0xFFFF0000, 0, 100)["new_w0"], 100)
        self.assertEqual(ms(100, 50, 0xFFFD0000, 0, 100)["new_w0"], 99)
        self.assertEqual(ms(0, 0, 0, 0, 300)["branch"], "near_ret0")
        self.assertEqual(ms(0, 0, 0, 0, 301),
                         {"branch": "mid_scaled", "ret": 0xFFFFFFF8,
                          "new_w0": 0, "new_w1": 0,
                          "steps": ["call405078", "call44aefc"]})
        self.assertEqual(ms(0, 0, 0, 0, 700)["ret"], 0xFFFFF380)
        self.assertEqual(ms(0, 0, 0, 0, 701),
                         {"branch": "far_retm10000", "ret": 0xFFFFD8F0,
                          "new_w0": 0, "new_w1": 0,
                          "steps": ["call405078", "call44aefc"]})
        self.assertEqual(ms(0, 0, 0, 0, 0xFFFFFFFF)["ret"], 0)
        self.assertEqual(assets.midpoint_census_4229d0(),
                         {"sites_4229d0": [0x422AB0, 0x422BA5, 0x422D5F],
                          "sites_405078": [0x4229D9, 0x4272FF, 0x43CC97],
                          "sites_44aefc": [0x417C0A, 0x4199FB, 0x422A24,
                                           0x423C67, 0x42704B, 0x435C3B,
                                           0x446A0F]})

    def test_transinsert_422cd4(self):
        # slice 479: transition insert + memcpy4 + field20 get + census
        ti = assets.transition_insert_422cd4
        self.assertEqual(ti(3, 4, 0x77, [(1, 2), (3, 4)], True, 0x55),
                         {"branch": "exists_ret", "steps": ["walk465d84"]})
        self.assertEqual(ti(5, 6, 0x77, [(1, 2)], True, 0x55),
                         {"branch": "inserted", "ret": 0x55,
                          "steps": ["walk465d84", "alloc44e3b0_20",
                                    "store_key1_key2_field4",
                                    "copy40f7d0_point", "tag_lpts_7370746c"],
                          "tag": 0x7370746C, "node_size": 0x14})
        self.assertEqual(ti(5, 6, 0x77, [(1, 2)], False, 0x55),
                         {"branch": "alloc_fail_ret0", "ret": 0,
                          "steps": ["walk465d84", "alloc44e3b0_20"]})
        # R1 s479: single-key mismatches must insert (both keys required)
        ins = {"branch": "inserted", "ret": 0x55,
               "steps": ["walk465d84", "alloc44e3b0_20",
                         "store_key1_key2_field4", "copy40f7d0_point",
                         "tag_lpts_7370746c"],
               "tag": 0x7370746C, "node_size": 0x14}
        self.assertEqual(ti(1, 9, 0x77, [(1, 2)], True, 0x55), ins)
        self.assertEqual(ti(9, 2, 0x77, [(1, 2)], True, 0x55), ins)
        self.assertEqual(assets.memcpy4_44ae08(0x5000, 0x6000),
                         {"ret": 0x5000, "steps": ["copy4bytes_44ae08"],
                          "src": 0x6000})
        fg = assets.field20_get_450b28
        self.assertEqual(fg(0x5000, 1, 0x99),
                         {"branch": "field20_ok", "ret": 0x99})
        self.assertEqual(fg(0, 1, 0x99),
                         {"branch": "null_eax_ret0", "ret": 0})
        self.assertEqual(fg(0x5000, 0, 0x99),
                         {"branch": "gate_off_ret0", "ret": 0})
        self.assertEqual(assets.insert_census_422cd4(),
                         {"sites_422cd4": [0x422B17, 0x422BD7],
                          "sites_450b28": [0x422AF8, 0x422BCE],
                          "memcpy4_44ae08": {"count": 42,
                                             "first": 0x402B29,
                                             "last": 0x44FC4C}})

    def test_listsweep_422d2c(self):
        # slice 480: list sweep + point copy + census
        sw = assets.list_sweep_422d2c
        self.assertEqual(sw([]),
                         {"branch": "empty_list", "outcomes": [],
                          "steps": []})
        self.assertEqual(sw([(1, 2, 0x10, 0), (3, 4, 0x20, 1),
                             (5, 6, 0x30, 0x10000)]),
                         {"branch": "swept",
                          "outcomes": ["unlinked", "kept_scored",
                                       "unlinked"],
                          "steps": ["call450a40", "unlink44e5a4_cell",
                                    "call450a40", "score4229d0",
                                    "call4509fc",
                                    "call450a40", "unlink44e5a4_cell"]})
        pc = assets.point_copy_40f7d0
        self.assertEqual(pc(0x1234, 0xABCD, 0x5000),
                         {"ret": 0x5000, "stored_w0": 0x1234,
                          "stored_w1": 0xABCD,
                          "steps": ["copy_words40f7d0"]})
        self.assertEqual(pc(0x10001, 0x20002, 0x5000)["stored_w0"], 1)
        self.assertEqual(pc(1, 2, 0)["ret"], 0)
        self.assertEqual(assets.sweep_census_422d2c(),
                         {"sites_422d2c": [],
                          "pointcopy40f7d0": {"count": 71,
                                              "first": 0x403CF5,
                                              "last": 0x43EAC5},
                          "sites_450a40": [0x422D44, 0x450823]})

    def test_applytotal_4509fc(self):
        # slice 481: apply total/raw + filter + census
        at = assets.apply_total_4509fc
        self.assertEqual(at(0, 0x5000, 2, 500, 0x77),
                         {"branch": "gate_off", "ret": 0x5000, "steps": []})
        self.assertEqual(at(1, 0, 2, 500, 0x77),
                         {"branch": "null_base", "ret": 0, "steps": []})
        self.assertEqual(at(1, 0x5000, 2, 0xFFFFB1E0, 0x77),
                         {"branch": "vt3c_call", "ret": 0x77,
                          "arg_total_clamped": 0xFFFFD8F0,
                          "steps": ["clamp_total_min_m10000", "vt3c_call"]})
        self.assertEqual(at(1, 0x5000, 2, 0xFFFFD8F0, 0x77)["arg_total_clamped"],
                         0xFFFFD8F0)
        self.assertEqual(at(1, 0x5000, 2, 0xFFFFD8F1, 0x77)["arg_total_clamped"],
                         0xFFFFD8F1)
        self.assertEqual(at(1, 0x5000, 2, 500, 0x77)["arg_total_clamped"], 500)
        ar = assets.apply_raw_450a24
        self.assertEqual(ar(1, 0x5000, 2, 0xFFFFB1E0, 0x66),
                         {"branch": "vt40_call", "ret": 0x66,
                          "arg_total": 0xFFFFB1E0, "steps": ["vt40_call"]})
        self.assertEqual(ar(0, 0x5000, 2, 500, 0x66)["branch"], "gate_off")
        self.assertEqual(ar(1, 0, 2, 500, 0x66)["branch"], "null_base")
        ff = assets.filter_450a40
        self.assertEqual(ff(0, 0x5000, 2, False, 0, 1),
                         {"branch": "gate_off", "ret": 0, "steps": []})
        self.assertEqual(ff(1, 0, 2, False, 0, 1),
                         {"branch": "null_base", "ret": 0, "steps": []})
        self.assertEqual(ff(1, 0x5000, 2, True, 0, 1),
                         {"branch": "null_slot", "ret": 0, "steps": []})
        self.assertEqual(ff(1, 0x5000, 2, False, 9, 5),
                         {"branch": "vt24_nonzero_ret0", "ret": 0,
                          "steps": ["vt24_call"]})
        self.assertEqual(ff(1, 0x5000, 2, False, 0, 0),
                         {"branch": "flags_clear_ret0", "ret": 0,
                          "steps": ["vt24_call"]})
        self.assertEqual(ff(1, 0x5000, 2, False, 0, 1),
                         {"branch": "keep_ret1", "ret": 1,
                          "steps": ["vt24_call"]})
        self.assertEqual(ff(1, 0x5000, 2, False, 0, 4)["ret"], 1)
        self.assertEqual(ff(1, 0x5000, 2, False, 0, 2)["branch"],
                         "flags_clear_ret0")
        self.assertEqual(assets.apply_census_4509fc(),
                         {"sites_4509fc": [0x422D70], "sites_450a24": [],
                          "sites_450a40": [0x422D44, 0x450823]})

    def test_slotquery_4507b0(self):
        # slice 482: slot query wrappers + scale ratio + census
        self.assertEqual(assets.slot_query1_4507b0(0x77, 0x44),
                         {"branch": "mode1", "ret": 0x44,
                          "arg_edx_to_callee": 1, "arg_ebx_to_callee": 0x77,
                          "steps": ["call450940"]})
        self.assertEqual(assets.slot_query0_450834(0x77, 0x44),
                         {"branch": "mode0", "ret": 0x44,
                          "arg_edx_to_callee": 0, "arg_ebx_to_callee": 0x77,
                          "steps": ["call450940"]})
        sr = assets.scale_ratio_450a84
        self.assertEqual(sr(7, 2, 10),
                         {"branch": "ratio", "ret": 350,
                          "num": 7000, "den": 20,
                          "steps": ["vt14_call", "div"]})
        self.assertEqual(sr(0xFFFFFFFF, 0xFFFF, 0xFFFFFFFF),
                         {"branch": "ratio", "ret": 1,
                          "num": 0xFFFFFC18, "den": 0xFFFF0001,
                          "steps": ["vt14_call", "div"]})
        self.assertEqual(sr(5, 0, 10),
                         {"branch": "div_zero", "ret": 0,
                          "num": 5000, "den": 0,
                          "steps": ["vt14_call", "div"]})
        self.assertEqual(assets.slotquery_census_4507b0(),
                         {"sites_450a84": [0x4150D4, 0x4228F5, 0x422AD1,
                                           0x422B7D, 0x422BB5, 0x422BE3,
                                           0x422BFB, 0x4230AA, 0x429B65,
                                           0x429B7D, 0x429B95],
                          "sites_4507b0": [0x422AE6],
                          "sites_450834": [0x422AF0, 0x422BC5]})

    def test_slotfinder_450844(self):
        # slice 483: slot finder phases + query core + census
        sf = assets.slot_finder_450844
        absent = (False, 0, 0)
        self.assertEqual(sf([absent] * 8, 3, 0, 0),
                         {"branch": "none_ret_null", "slot_index": None,
                          "field20_after": 0, "rot_start": 4, "steps": []})
        s1 = [absent] * 8
        s1[4] = (True, 0, 0)
        self.assertEqual(sf(s1, 3, 0, 0),
                         {"branch": "found_phase1", "slot_index": 4,
                          "field20_after": 4, "rot_start": 4,
                          "steps": ["vt24_call", "vt24_call"]})
        s2 = [absent] * 8
        s2[0] = (True, 9, 5)
        self.assertEqual(sf(s2, 7, 0, 0)["branch"], "found_phase1")
        self.assertEqual(sf(s2, 7, 0, 0)["slot_index"], 0)
        s3 = [absent] * 8
        s3[0] = (True, 0, 1)
        s3[1] = (True, 0, 0)
        r3 = sf(s3, 7, 0, 0)
        self.assertEqual(r3["slot_index"], 1)
        self.assertEqual(r3["steps"], ["vt24_call"] * 3)
        allflag = [(True, 0, 1)] * 8
        r4 = sf(allflag, 0, 0, 0)
        self.assertEqual(r4["branch"], "found_evict")
        self.assertEqual(r4["slot_index"], 1)
        self.assertEqual(r4["steps"],
                         ["vt24_call"] * 8
                         + ["vt48_call", "vt34_call0", "vt24_call"])
        s5 = [absent] * 8
        s5[0] = (True, 0, 2)
        self.assertEqual(sf(s5, 7, 9, 0),
                         {"branch": "cleared_vt50", "slot_index": None,
                          "field20_after": 0, "rot_start": 0,
                          "steps": ["vt24_call", "vt24_call", "vt50_call"]})
        self.assertEqual(sf(s5, 7, 0, 0)["branch"], "cleared_4504b4")
        self.assertEqual(sf(s5, 7, 0, 1)["branch"], "found_phase1")
        qc = assets.query_core_450940
        self.assertEqual(qc(0, 0x5000, 1, 500, True, 0, 0x77),
                         {"branch": "gate_off", "ret": 0, "steps": []})
        self.assertEqual(qc(1, 0, 1, 500, True, 0, 0x77),
                         {"branch": "null_base_assert2712", "ret": 0x77,
                          "steps": ["assert44abe0_2712"]})
        self.assertEqual(qc(1, 0x5000, 1, 500, False, 0, 0x77),
                         {"branch": "no_slot_assert", "ret": 0x77,
                          "steps": ["call450844", "assert44abe0_45da20"]})
        self.assertEqual(qc(1, 0x5000, 0x10001, 500, True, 0xFFFFFFFF, 0x77),
                         {"branch": "vt30_neg_assert", "ret": 0x77,
                          "steps": ["call450844", "vt30_call",
                                    "assert44abe0_45da20"],
                          "arg_mode01": 1})
        self.assertEqual(qc(1, 0x5000, 0x10000, 0xFFFFB1E0, True, 0, 0x77),
                         {"branch": "applied_ret0", "ret": 0,
                          "arg_mode01": 0, "arg_total_clamped": 0xFFFFD8F0,
                          "steps": ["call450844", "vt30_call",
                                    "clamp_total_min_m10000", "vt3c_call"]})
        self.assertEqual(assets.finder_census_450844(),
                         {"sites_450844": [0x450969],
                          "sites_450940": [0x4507A4, 0x4507BB, 0x4507CD,
                                           0x450801, 0x45083C],
                          "sites_4507c4": [0x4150CB, 0x422B71, 0x429B59,
                                           0x43AA49]})

    def test_tailcheck_4504b4(self):
        # slice 484: tail check + query wrappers + census
        tc = assets.tail_check_4504b4
        self.assertEqual(tc(0x5000, 0x6000, 0x7000, 0),
                         {"branch": "copied_ret1", "ret": 1,
                          "steps": ["vt2c_call", "copy_block1",
                                    "copy_block2_maybe", "vt4c_call"]})
        nul = {"branch": "null_arg_ret0", "ret": 0, "steps": []}
        self.assertEqual(tc(0, 1, 1, 0), nul)
        self.assertEqual(tc(1, 0, 1, 0), nul)
        self.assertEqual(tc(1, 1, 0, 0), nul)
        self.assertEqual(tc(1, 1, 1, 0xFFFFFFFF),
                         {"branch": "vt2c_neg_ret0", "ret": 0,
                          "steps": ["vt2c_call"]})
        self.assertEqual(assets.query0_raw_4507c4(0x44),
                         {"branch": "mode0_args0", "ret": 0x44,
                          "arg_edx_to_callee": 0, "arg_ebx_to_callee": 0,
                          "steps": ["call450940"]})
        qp = assets.query_poll_4507d8
        self.assertEqual(qp(True, 1, 5, 0, [0], 0x77),
                         {"branch": "null_assert2712", "ret": 0x77,
                          "steps": ["assert44abe0_2712"]})
        self.assertEqual(qp(False, 1, 5, 0x99, [0], 0x77),
                         {"branch": "core_nonzero_ret", "ret": 0x99,
                          "steps": ["call450940"]})
        self.assertEqual(qp(False, 1, 5, 0, [1, 0x10000, 0], 0x77),
                         {"branch": "filter_zero_ret0", "ret": 0,
                          "poll_index": 5,
                          "steps": ["call450940", "call450a40",
                                    "call450a40"]})
        self.assertEqual(qp(False, 0, 5, 0, [0], 0x77)["poll_index"], 0)
        self.assertEqual(qp(False, 1, 5, 0, [1, 2], 0x77)["branch"],
                         "poll_looping")
        self.assertEqual(assets.tailcheck_census_4504b4(),
                         {"sites_4504b4": [0x4506BF, 0x450919],
                          "sites_4507c4": [0x4150CB, 0x422B71, 0x429B59,
                                           0x43AA49],
                          "sites_4507d8": []})

    def test_countwrite_41bd70(self):
        # slice 485: count-table writer paths + census
        cw = assets.count_write_41bd70
        self.assertEqual(cw(3, 0x10, 0x77, 0),
                         {"branch": "store_count16", "count_value": 0x10,
                          "other_addr": 0x464FDE, "other_value": 0x77,
                          "steps": ["store_count16", "store_struct_bx"]})
        self.assertEqual(cw(3, 0, 0x77, 0)["branch"], "store_count16")
        self.assertEqual(cw(3, 0x11, 0x77, 0)["count_value"], 0x10)
        self.assertEqual(cw(3, 0x10, 0x77, 1),
                         {"branch": "gate_skip_ret", "count_value": None,
                          "other_addr": None, "other_value": None,
                          "steps": []})
        self.assertEqual(cw(3, 0x25, 0x77, 0),
                         {"branch": "store_val", "count_value": 0x25,
                          "other_addr": 0x464FDE, "other_value": 0x77,
                          "steps": ["store_count_val", "store_struct_bx"]})
        self.assertEqual(cw(0, 0x12345, 0xABCD, 0)["count_value"], 0x2345)
        self.assertEqual(cw(0, 0x10010, 0x77, 0)["branch"], "store_val")
        self.assertEqual(cw(0, 0x12345, 0xABCD, 0)["other_addr"], 0x464F06)
        self.assertEqual(assets.count_writer_census_41bd70(),
                         {"sites": [0x41BD3A, 0x41C423],
                          "count_table": 0x465772,
                          "struct_base": 0x464F06, "struct_stride": 72})

    def test_countsweep_41bdb4(self):
        # slice 486: count sweep phases + table copy + census
        cs = assets.count_sweep_41bdb4
        self.assertEqual(cs([], 1, 0, 0),
                         {"branch": "early_exit", "phase1": [],
                          "phase2": [], "steps": ["call433f38"]})
        self.assertEqual(cs([(0, 0, 0)] * 15, 0, 0, 1),
                         {"branch": "tail_exit",
                          "phase1": ["skip"] * 15, "phase2": [],
                          "steps": ["call433f38", "pool44e1a0_4",
                                    "call44e708_tail", "call44e670",
                                    "call433f38"]})
        mix = [(0x10, 0, 0), (5, 1, 0), (7, 1, 1)] + [(0, 0, 0)] * 12
        r = cs(mix, 0, 0, 0)
        self.assertEqual(r["branch"], "tail_table_reset")
        self.assertEqual(r["phase1"], ["rerolled10", "assert_exit"])
        self.assertEqual(r["steps"],
                         ["call433f38", "pool44e1a0_4", "rng43fa07_idiv",
                          "pick44e7e4", "store_count_word", "pool44e5a4",
                          "append44e2d8", "assert44abe0_2710",
                          "call44e708_tail", "call44e670", "call433f38",
                          "call4349d4_table"])
        app = [(5, 1, 3)] + [(0, 0, 0)] * 14
        self.assertEqual(cs(app, 0, 0, 1)["phase1"][0], "appended")
        p2 = [(0, 0, 0), (0, 1, 5)] + [(0, 0, 0)] * 13
        r2 = cs(p2, 0, 7, 0)
        self.assertEqual(r2["branch"], "phase2_done")
        self.assertEqual(r2["phase2"],
                         ["skip_p2", "rerolled_p2"] + ["skip_p2"] * 13)
        self.assertEqual(assets.count_table_copy_41bed4(0x5000),
                         {"bytes_copied": 0x1E, "dst": 0x465772,
                          "steps": ["copy1e_bytes_465772"]})
        self.assertEqual(assets.count_sweep_census_41bdb4(),
                         {"sites_41bdb4": [0x41FC8C],
                          "sites_41bed4": [0x43448B]})

    def test_statecheck_433f50(self):
        # slice 487: state getter/check + table prefix + census
        self.assertEqual(assets.state_getter_433f38(7),
                         {"ret": 7, "addr": 0x461434, "callers": 34})
        sc = assets.state_check_433f50
        self.assertEqual(sc(2, 0, 0), {"ret": 1, "branch": "d434_eq2"})
        self.assertEqual(sc(2, 9, 9)["ret"], 1)
        self.assertEqual(sc(0, 1, 0),
                         {"ret": 1, "branch": "d434_0_d438_1"})
        self.assertEqual(sc(1, 0, 1),
                         {"ret": 1, "branch": "d434_1_d43c_1"})
        self.assertEqual(sc(1, 1, 0), {"ret": 0, "branch": "none"})
        self.assertEqual(sc(0, 0, 1)["ret"], 0)
        self.assertEqual(sc(3, 1, 1)["ret"], 0)
        self.assertEqual(assets.table_prefix_4349d4(0x465772),
                         {"branch": "prefix1a_call44c900",
                          "steps": ["byte1a_prefix", "copy1e_from_src",
                                    "call44c900_len20"],
                          "buf_len": 0x20, "src": 0x465772})
        self.assertEqual(assets.state_census_433f38(),
                         {"getter_433f38": {"count": 34,
                                            "first": 0x4016F8,
                                            "last": 0x43A95A},
                          "sites_4349d4": [0x41BE7F, 0x41D42B]})

    def test_weftload_41bef8(self):
        # slice 488: weft loader outer/inner loops + tables clear
        wl = assets.weft_load_41bef8
        self.assertEqual(wl([False], [], [], 0x77, 0x1234),
                         {"branch": "find_miss_getter", "ret": 0x77,
                          "outer_index": 0,
                          "steps": ["find44334c_weft", "call44ad44"]})
        self.assertEqual(wl([True], [3], [True, False], 0x77, 0x1234),
                         {"branch": "append_fail_assert", "ret": 0x1234,
                          "outer_index": 0,
                          "steps": ["find44334c_weft", "wide_copy464ce0",
                                    "append44e2d8", "append44e2d8",
                                    "assert44abe0_2710"]})
        done = wl([True] * 15, [0] * 15, [], 0, 0)
        self.assertEqual(done["branch"], "all15_done_ret0")
        self.assertEqual(done["ret"], 0)
        self.assertEqual(len(done["steps"]), 45)
        self.assertEqual(done["steps"][:3],
                         ["find44334c_weft", "wide_copy464ce0",
                          "call443540_next"])
        miss2 = wl([True, True, False], [1, 0], [True], 0x55, 0)
        self.assertEqual(miss2["branch"], "find_miss_getter")
        self.assertEqual(miss2["outer_index"], 2)
        self.assertEqual(len(miss2["steps"]), 9)
        self.assertEqual(assets.weft_tables_clear_41bfd0(),
                         {"steps": ["memset464ec0_678", "memset464ce0_1e0",
                                    "memset465772_2e",
                                    "pool44e670_46556c"],
                          "sites": [0x41BB46]})

    def test_levelload_41bbc0(self):
        # slice 489: level-load preamble + weft name ptr + triplet census
        lp = assets.level_load_preamble_41bbc0
        self.assertEqual(lp(0x5000, 0x66, False, 0x77),
                         {"branch": "type_miss_getter_exit", "ret": 0x77,
                          "weft_ret_stored": 0x66,
                          "steps": ["memset464ec0_678", "gate45f3f8_word0",
                                    "call41bef8_weftload",
                                    "find44334c_type", "call44ad44"]})
        self.assertEqual(lp(0x5000, 0x66, True, 0x77),
                         {"branch": "type_found_copy1f",
                          "weft_ret_stored": 0x66,
                          "steps": ["memset464ec0_678", "gate45f3f8_word0",
                                    "call41bef8_weftload",
                                    "find44334c_type", "copy1f_464ec0"]})
        wn = assets.weft_name_ptr_41ccdc
        self.assertEqual(wn(0x11), {"branch": "special_11", "ret": 0x4656AA})
        self.assertEqual(wn(3), {"branch": "buffer_slot", "ret": 0x464D40})
        self.assertEqual(wn(0x10002)["ret"], 0x464D20)
        self.assertEqual(wn(0x10011), {"branch": "special_11",
                                        "ret": 0x4656AA})
        self.assertEqual(assets.triplet_writer_census_461434(),
                         {"refs_461434": 29,
                          "stores_461434": [0x433BA3, 0x433D37, 0x433D93,
                                            0x433DC9, 0x433DE0, 0x433EA8],
                          "refs_461438": 3, "refs_46143c": 4,
                          "refs_464ce0": 4})

    def test_loaderloop_41bc2e(self):
        # slice 490: type entry copy mapping + loader loop + special buffer
        src = [0x20, 0x22, 0x24, 0x26, 0x28, 0x2A, 0x2C, 0x30, 0x32,
               0x34, 0x36, 0x38, 0x3A, 0x3C, 0x3E, 0x40, 0x42]
        self.assertEqual(assets.type_entry_copy_41bc2e(src, 5),
                         {"dst_fields": {0x20: 0x20, 0x22: 5, 0x24: 0x22,
                                         0x26: 0x24, 0x28: 0x26, 0x2A: 0x28,
                                         0x2C: 0x2A, 0x2E: 0x2C, 0x30: 0x30,
                                         0x32: 0x32, 0x34: 0x34, 0x36: 0x36,
                                         0x38: 0x38, 0x3A: 0x3A, 0x3C: 0x3C,
                                         0x3E: 0x3E, 0x40: 0x40, 0x42: 0x42,
                                         0x44: 0x11},
                          "steps": ["copy1f", "copy_words_20_42",
                                    "store_counter_22", "store_imm11_44",
                                    "call41bd70_countwrite"]})
        ll = assets.loader_loop_41bc2e
        done = ll(99, None, 0x66, 0x77)
        self.assertEqual(done["branch"], "gate_set_ret_weft")
        self.assertEqual(done["ret"], 0x66)
        self.assertEqual(done["iterations"], 23)
        self.assertEqual(len(done["steps"]), 23 * 5 + 1)
        self.assertEqual(done["steps"][-1], "gate45f3f8_word1")
        miss = ll(99, 3, 0x66, 0x77)
        self.assertEqual(miss["branch"], "find_miss_getter")
        self.assertEqual(miss["ret"], 0x77)
        self.assertEqual(miss["iterations"], 3)
        self.assertEqual(len(miss["steps"]), 3 * 5 + 2)
        self.assertEqual(assets.special_buffer_4656aa(),
                         {"addr": 0x4656AA, "first_dword_le": 0x34653453})

    def test_loaderentry_4049f1(self):
        # slice 491: loader entry tail + gate/table censuses
        lt = assets.loader_entry_tail_4049f1
        self.assertEqual(lt(0, 0),
                         {"branch": "loader_zero_skip", "ret": 0,
                          "steps": ["call43c918", "call402da0",
                                    "call402da0", "call41bbc0_loader",
                                    "call402da0"]})
        self.assertEqual(lt(1, 5),
                         {"branch": "loader_nonzero_extra", "ret": 0,
                          "steps": ["call43c918", "call43ca68",
                                    "call402da0", "call402da0",
                                    "call41bbc0_loader", "call40f440_arg0",
                                    "call402da0"]})
        self.assertEqual(lt(0x10000, 0)["branch"], "loader_zero_skip")
        self.assertNotIn("call43ca68", lt(0x10000, 0)["steps"])
        # R1 s491: loader_ret test is FULL dword (0x10000 nonzero)
        self.assertEqual(lt(0, 0x10000),
                         {"branch": "loader_nonzero_extra", "ret": 0,
                          "steps": ["call43c918", "call402da0",
                                    "call402da0", "call41bbc0_loader",
                                    "call40f440_arg0", "call402da0"]})
        self.assertEqual(assets.gate_word_census_45f3f8(),
                         {"refs": 5,
                          "stores": [0x41BA9B, 0x41BAD5, 0x41BBE9,
                                     0x41BD5F],
                          "readers": [0x41BD7F]})
        self.assertEqual(assets.table_census_464ec0(),
                         {"refs": 6,
                          "sites": [0x41BBD1, 0x41BBD8, 0x41BFD7,
                                    0x41C046, 0x41CE86, 0x41CEB6],
                          "loader_callers": [0x404A0F]})

    def test_entryhelpers_43c918(self):
        # slice 492: word getter + load-next + teardown + census
        self.assertEqual(assets.word_get_43c918(0xABCD, 0x12340000),
                         {"ret": 0x1234ABCD, "ret_ax": 0xABCD})
        ln = assets.load_next_402da0
        self.assertEqual(ln(1, True, 5, 0x66, 0x77),
                         {"branch": "gate_exit", "ret": 0x77, "steps": []})
        self.assertEqual(ln(0, False, 5, 0x66, 0x77),
                         {"branch": "find_miss_exit", "ret": 0,
                          "steps": ["find44334c_load"]})
        self.assertEqual(ln(0, True, 0, 0x66, 0x77),
                         {"branch": "cbmp_null_next", "ret": 0x66,
                          "steps": ["find44334c_load", "inc_store463398",
                                    "call440db8", "call443540_next"]})
        self.assertEqual(ln(0, True, 0x5000, 0x66, 0x77),
                         {"branch": "attached", "ret": 0x66,
                          "steps": ["find44334c_load", "inc_store463398",
                                    "call440db8", "attach441974_a",
                                    "call440394", "attach441974_b",
                                    "call4411c4", "call443540_next"]})
        td = assets.teardown_41bac8
        self.assertEqual(td(0x5000)["branch"], "timer_cancelled")
        self.assertEqual(td(0x5000)["steps"],
                         ["word45f3f8_set1", "call449d6c_465594",
                          "cancel443d84_465568", "clear465568",
                          "register44eaac_465580", "register44eaac_465554",
                          "register44eaac_46559c", "pool44e670_46556c",
                          "pool44e670_46553c_63", "store4600c0_63",
                          "call41bfd0_tablesclear"])
        # R1 s492: timer_absent full steps pinned (no cancel steps)
        self.assertEqual(td(0),
                         {"branch": "timer_absent",
                          "steps": ["word45f3f8_set1", "call449d6c_465594",
                                    "register44eaac_465580",
                                    "register44eaac_465554",
                                    "register44eaac_46559c",
                                    "pool44e670_46556c",
                                    "pool44e670_46553c_63",
                                    "store4600c0_63",
                                    "call41bfd0_tablesclear"]})
        self.assertEqual(assets.entry_helpers_census(),
                         {"get43c918": {"count": 17, "first": 0x4016E0,
                                        "last": 0x423804},
                          "load402da0": {"count": 10, "first": 0x401FBE,
                                         "last": 0x404A22},
                          "teardown41bac8": [0x4021FF]})

    def test_palettebuild_41bb50(self):
        # slice 493: palette ramp + timer register + census
        # R1 s493: +0x70 brightness add @41bb67 included
        ent = [[0xFF, 0x70, 0], [0xFF, 0x5A, 0], [0xFF, 0x44, 0],
               [0xFF, 0x2E, 0], [0xFF, 0x18, 0]]
        pb = assets.palette_build_41bb50
        self.assertEqual(pb(0x5000, 0x66),
                         {"branch": "device_ok_call449d30", "ret": 0x66,
                          "entries": ent,
                          "steps": ["build5_entries", "call440614",
                                    "call449e44", "call449d30"]})
        self.assertEqual(pb(0, 0x66),
                         {"branch": "device_null_skip", "ret": 0,
                          "entries": ent,
                          "steps": ["build5_entries", "call440614",
                                    "call449e44"]})
        tr = assets.timer_reg_443c6c
        self.assertEqual(tr(0x3E8, 0x41C5B4, 0, False, 0x77),
                         {"ret": 0x77, "delay_to_callee": 0x3E8,
                          "arg2_push": 0, "steps": ["call443cb8"]})
        self.assertEqual(tr(0, 0x41C5B4, 0, False, 0x77)["delay_to_callee"],
                         1)
        self.assertEqual(tr(100, 0x41C5B4, 9, True, 0x77)["arg2_push"], 1)
        self.assertEqual(assets.timer_census_443c6c(),
                         {"timer443c6c": {"count": 17, "first": 0x4023C1,
                                          "last": 0x449D42},
                          "init41ba90": [0x40211C],
                          "palette41bb50": [0x41BABD]})

    def test_timerarm_449d30(self):
        # slice 494: timer arm + device handle census
        ta = assets.timer_arm_449d30
        self.assertEqual(ta(0x5000, 0x99, 100, 0x41C5B4, 0x77),
                         {"branch": "already_armed_ret_obj", "ret": 0x5000,
                          "steps": []})
        self.assertEqual(ta(0x5000, 0, 0, 0x41C5B4, 0x77),
                         {"branch": "armed_via_443c6c", "ret": 0x77,
                          "delay_to_callee": 1,
                          "steps": ["call443c6c_timerreg"]})
        self.assertEqual(ta(0x5000, 0, 250, 0x41C5B4, 0x77)["delay_to_callee"],
                         250)
        self.assertEqual(assets.device_handle_census_465594(),
                         {"refs": 2, "store_site": 0x41BBA8,
                          "load_site": 0x41BAD0,
                          "arm_sites": [0x41BBB1, 0x431C1C, 0x431C4D,
                                        0x431C7F, 0x43BB28, 0x43BD91]})

    def test_deviceopen_449e44(self):
        # slice 495: device open fields + release walk
        do = assets.device_open_449e44
        self.assertEqual(do(1, 0xAAAA, 0x0B, 0x77, 0, 0x99),
                         {"branch": "insert_fail_ret0", "ret": 0,
                          "fields": {0x04: 0xAAAA, 0x08: 0x449BC4,
                                     0x0C: 0, 0x10: 1, 0x14: 0,
                                     0x18: 0x0B, 0x1A: 0x77},
                          "steps": ["memset_local1e", "fill_fields",
                                    "insert44e310_pool471980"]})
        r = do(2, 0xAAAA, 0x1000B, 0x77, 1, 0xBEEF)
        self.assertEqual(r["branch"], "inserted_head")
        self.assertEqual(r["ret"], 0xBEEF)
        self.assertEqual(r["fields"][0x0C], 1)
        self.assertEqual(r["fields"][0x18], 0x0B)
        # R1 s495: insert test is ax WORD (0x10000 -> fail)
        self.assertEqual(do(1, 0xAAAA, 0x0B, 0x77, 0x10000, 0x99)["branch"],
                         "insert_fail_ret0")
        dr = assets.device_release_449d6c
        self.assertEqual(dr([], 0x5000, 0x99, 0x66),
                         {"branch": "head_null_ret_target", "ret": 0x5000,
                          "steps": []})
        self.assertEqual(dr([0x1111, 0x5000], 0x5000, 0x99, 0x66),
                         {"branch": "released", "ret": 0x66,
                          "steps": ["cancel443d84", "unlink44e5a4_pool471980"]})
        self.assertEqual(dr([0x5000], 0x5000, 0, 0x66),
                         {"branch": "released", "ret": 0x66,
                          "steps": ["unlink44e5a4_pool471980"]})
        self.assertEqual(dr([1, 2], 9, 0x99, 0x66),
                         {"branch": "not_found_ret_last", "ret": 2,
                          "steps": []})

    def test_palettecb_449bc4(self):
        # slice 496: palette callback + insert twin + device ctor
        pc = assets.palette_cb_449bc4
        self.assertEqual(pc(0, 0x0B, 5),
                         {"branch": "expand_from17",
                          "steps": ["call440590_palette",
                                    "expand_copy_loop",
                                    "call440614_expand"]})
        self.assertEqual(pc(3, 0x0B, 5),
                         {"branch": "fieldc_alt_expand",
                          "steps": ["call440590_palette",
                                    "expand_loop_alt",
                                    "call440614_expand"]})
        tw = assets.device_insert_twin_449eb8
        self.assertEqual(tw(0, 0x99),
                         {"branch": "insert_fail_ret0", "ret": 0,
                          "steps": ["call44e310_pool471980_swapargs"]})
        self.assertEqual(tw(0x10000, 0x99)["branch"], "insert_fail_ret0")
        self.assertEqual(tw(1, 0xBEEF)["ret"], 0xBEEF)
        dc = assets.device_ctor_449da4
        self.assertEqual(dc(2, 0xAAAA, 0x0B, 0, 0x99),
                         {"branch": "insert_fail_ret0", "ret": 0,
                          "fields": {0x1C: 0xAAAA, 0x0C: 1, 0x04: 0x0B,
                                     0x08: 0x449A88},
                          "steps": ["memset_local24", "fill_fields",
                                    "insert44e310_pool471980"]})
        r = dc(1, 0xAAAA, 0x0B, 1, 0xBEEF)
        self.assertEqual(r["branch"], "inserted_head")
        self.assertEqual(r["ret"], 0xBEEF)
        self.assertEqual(r["fields"][0x1C], 0)
        self.assertEqual(r["fields"][0x0C], 0)
        # insert test is ax WORD (0x10000 -> fail)
        self.assertEqual(dc(2, 0xAAAA, 0x0B, 0x10000, 0x99)["branch"],
                         "insert_fail_ret0")

    def test_palettetail_449ca9(self):
        # slice 497: callback tail counter + 449a88 ramp
        tl = assets.palette_cb_tail_449ca9
        self.assertEqual(tl(0, 9, 2, 5),
                         {"branch": "increment_only", "field_c": 0,
                          "field_10": 9, "field_14": 3})
        self.assertEqual(tl(0, 0, 4, 5),
                         {"branch": "complete_mode0_setc1", "field_c": 1,
                          "field_10": 0, "field_14": 0})
        self.assertEqual(tl(0, 1, 4, 5),
                         {"branch": "complete_mode1_keep", "field_c": 0,
                          "field_10": 1, "field_14": 0})
        self.assertEqual(tl(0, 7, 4, 5),
                         {"branch": "complete_modeOther_reset10",
                          "field_c": 1, "field_10": 0, "field_14": 0})
        self.assertEqual(tl(3, 2, 4, 5),
                         {"branch": "complete_mode2_keep", "field_c": 3,
                          "field_10": 2, "field_14": 0})
        self.assertEqual(tl(3, 1, 4, 5),
                         {"branch": "complete_modeOther_reset10",
                          "field_c": 0, "field_10": 0, "field_14": 0})
        # R1 s497: fc!=0 mode0 clearc branch needs an exact pin
        self.assertEqual(tl(3, 0, 4, 5),
                         {"branch": "complete_mode0_clearc", "field_c": 0,
                          "field_10": 0, "field_14": 0})
        rp = assets.palette_ramp_449a88
        steps = ["call440590_palette", "interp3", "call440614_expand1"]
        self.assertEqual(rp(10, 110, 20, 220, 30, 30, 0, 9, 1, 4),
                         {"branch": "counter_incremented",
                          "rgb": (35, 70, 30), "field_c": 0,
                          "field_10": 9, "field_1c": 2, "steps": steps})
        # idiv trunc toward zero: -100/3 -> -33 (floor would give 76)
        self.assertEqual(rp(110, 10, 0, 0, 0, 0, 0, 0, 1, 3)["rgb"],
                         (77, 0, 0))
        self.assertEqual(rp(0, 100, 0, 100, 0, 100, 0, 1, 3, 4),
                         {"branch": "complete_mode1_reset",
                          "rgb": (75, 75, 75), "field_c": 0,
                          "field_10": 1, "field_1c": 0, "steps": steps})
        self.assertEqual(rp(0, 0, 0, 0, 0, 0, 5, 2, 1, 4),
                         {"branch": "complete_mode2_reload", "rgb": (0, 0, 0),
                          "field_c": 1, "field_10": 2, "field_1c": 4,
                          "steps": steps})
        self.assertEqual(rp(0, 0, 0, 0, 0, 0, 5, 9, 3, 4)["branch"],
                         "counter_decremented")
        self.assertEqual(rp(0, 0, 0, 0, 0, 0, 5, 9, 3, 4)["field_1c"], 2)

    def test_ctorfields_449da4(self):
        # slice 498: ctor word-copy fields + snd ctor front
        cf = assets.device_ctor_fields_449da4
        self.assertEqual(cf(2, 0xAAAA, 0x0B, 0x1FF, 0x11223344, 0x55667788),
                         {"fields": {0x04: 0x0B, 0x08: 0x449A88, 0x0C: 1,
                                     0x10: 2, 0x14: 0xFF, 0x15: 0x3344,
                                     0x17: 0x22, 0x18: 0x7788, 0x1A: 0x66,
                                     0x1C: 0xAAAA, 0x20: 0xAAAA}})
        r = cf(1, 0xAAAA, 0x0B, 0x1FF, 0x11223344, 0x55667788)["fields"]
        self.assertEqual((r[0x0C], r[0x1C], r[0x20]), (0, 0, 0xAAAA))
        sc = assets.snd_ctor_45056c
        self.assertEqual(sc(0, 5, False, False, 0x5000),
                         {"branch": "gate_closed_report_ret0", "ret": 0,
                          "steps": ["report45da00_code1"]})
        self.assertEqual(sc(1, 99, True, False, 0x5000),
                         {"branch": "alloc_null_report2710", "ret": 0,
                          "clamped_arg3": 8,
                          "steps": ["clamp1_8", "alloc44dc6c_sz34",
                                    "report2710"]})
        self.assertEqual(sc(1, 0xFFFFFFFB, False, True, 0x5000),
                         {"branch": "find_null_report271a", "ret": 0,
                          "clamped_arg3": 1,
                          "steps": ["clamp1_8", "alloc44dc6c_sz34",
                                    "find44334c_snd8", "free44dc8c",
                                    "report271a"]})
        self.assertEqual(sc(1, 5, False, False, 0x5000),
                         {"branch": "find_ok_ret_obj", "ret": 0x5000,
                          "clamped_arg3": 5,
                          "steps": ["clamp1_8", "alloc44dc6c_sz34",
                                    "find44334c_snd8", "store_obj2c"]})

    def test_sndtail_45056c(self):
        # slice 499: snd ctor tail gate + slot fill loop
        st = assets.snd_ctor_tail_45056c
        base = ["build_desc_e2", "call_vfunc_c"]
        self.assertEqual(st(0x5000, 1, 0, 0, []),
                         {"branch": "gate_vfunc8_call", "loop_filled": 0,
                          "loop_stopped_early": False, "obj_20": 0,
                          "obj_30": 0x98070510, "ret": 0x5000,
                          "steps": base + ["call4504b4", "call_vfunc8"]})
        # 4504b4 test is ax WORD: 0x10000 counts as 0
        self.assertEqual(st(0x5000, 1, 0, 0x10000, [])["branch"],
                         "gate_vfunc8_call")
        self.assertEqual(st(0x5000, 3, 0, 1, [0, 0]),
                         {"branch": "gate_store_obj0", "loop_filled": 2,
                          "loop_stopped_early": False, "obj_20": 0,
                          "obj_30": 0x98070510, "ret": 0x5000,
                          "steps": base + ["call4504b4", "store_obj0",
                                           "call_vfunc14_slot",
                                           "call_vfunc14_slot"]})
        r = st(0x5000, 3, 7, 0, [0, 9])
        self.assertEqual((r["branch"], r["loop_filled"],
                          r["loop_stopped_early"]),
                         ("vfunc_c_ok", 1, True))
        self.assertEqual(r["steps"][-1], "zero_slot_stop")
        r8 = st(0x5000, 8, 1, 0, [1])
        self.assertEqual((r8["loop_filled"], r8["loop_stopped_early"]),
                         (0, True))

    def test_poolpick_44e37c(self):
        # slice 500: indexed pick + copy-in twin + alloc recheck
        pk = assets.pool_pick_44e37c
        self.assertEqual(pk(10, 10, [0xA] * 12),
                         {"branch": "index_oob_ret0", "ret": 0})
        self.assertEqual(pk(0x80000000, 0x10, [0xA] * 20),
                         {"branch": "index_oob_ret0", "ret": 0})
        self.assertEqual(pk(2, 10, [0xA, 0xB, 0xC]),
                         {"branch": "picked_buf", "ret": 0xC})
        self.assertEqual(pk(5, 10, [0xA, 0xB]),
                         {"branch": "walk_null_ret0", "ret": 0})
        tw = assets.pool_copyin_twin_44e344
        self.assertEqual(tw(True),
                         {"branch": "skip_copy_ret0",
                          "steps": ["call44e480_insert"]})
        self.assertEqual(tw(False),
                         {"branch": "copied_ret1",
                          "steps": ["call44e480_insert", "copy_dwords",
                                    "copy_bytes", "ret1"]})
        self.assertEqual(assets.pool_alloc_recheck_44e3b0(),
                         {"matches_slice225": True, "empty_site": 0x44E3B8,
                          "pool_enabled_global": 0x472690,
                          "fresh_alloc": "44dc20_0c", "buf_flag_bit": 0x1,
                          "unlink_site": 0x44E467})

    def test_poolinsertat_44e480(self):
        # slice 501: positioned insert full (link + buf tail)
        pf = assets.pool_insert_at_full_44e480
        self.assertEqual(pf(0, 0, 0, 0, False, 0x9000, 0x18, 0, 0x7000),
                         {"kind": "delegate_tail", "alloc_source": "fresh",
                          "success": True, "ret_node": 0x9000,
                          "node": 0x9000, "head_first": 0x9000,
                          "head_last": 0x9000, "node_f4": 0, "node_f8": 0,
                          "anchor_f8_new": None, "other_link_new": None,
                          "count_delta": 1, "buf_at_node0": 0x7000,
                          "elem_size": 0x18, "steps": ["call44e3b0_tail"]})
        r = pf(0, 0, 0, 0, False, 0x9000, 0x18, 0, 0)
        self.assertEqual((r["success"], r["ret_node"], r["count_delta"]),
                         (False, 0, 0))
        self.assertEqual(pf(0x1000, 0x2000, 0, 0, False, 0x9000, 0, 0, 0),
                         {"kind": "head_insert", "alloc_source": "fresh",
                          "success": True, "ret_node": 0x9000,
                          "node": 0x9000, "head_first": 0x9000,
                          "head_last": 0x2000, "node_f4": 0x1000,
                          "node_f8": 0, "anchor_f8_new": None,
                          "other_link_new": 0x9000, "count_delta": 1,
                          "buf_at_node0": 0, "elem_size": None,
                          "steps": ["alloc_node_fresh", "head_insert_link",
                                    "inc_count", "node0_zero"]})
        r = pf(0x1000, 0x2000, 0, 0, True, 0x9000, 5, 1, 0)
        self.assertEqual((r["success"], r["count_delta"], r["elem_size"]),
                         (False, 0, 5))
        self.assertEqual(r["steps"][-2:], ["buf44eb8c", "unlink44e5a4"])
        # R1 s501: 44e5a4 unlink restores pre-insert links on buf fail
        self.assertEqual((r["head_first"], r["other_link_new"]),
                         (0x1000, None))
        self.assertEqual(pf(0x1000, 0x2000, 0x3000, 0x4000, False, 0, 0, 0, 0),
                         {"kind": "after_insert", "alloc_source": "fresh",
                          "success": False, "ret_node": 0, "node": 0,
                          "head_first": 0x1000, "head_last": 0x2000,
                          "node_f4": None, "node_f8": None,
                          "anchor_f8_new": 0, "other_link_new": None,
                          "count_delta": 0, "buf_at_node0": None,
                          "elem_size": None,
                          "steps": ["alloc_node_fresh",
                                    "after_insert_link"]})
        r = pf(0x1000, 0x2000, 0x3000, 0, False, 0x9000, 0, 0, 0)
        self.assertEqual((r["head_first"], r["node_f8"], r["other_link_new"]),
                         (0x9000, 0, None))

    def test_poolunlink44_44e5a4(self):
        # slice 502: 44e5a4 unlink guard/free + s225 empty buf-fail edge
        ul = assets.pool_unlink44_44e5a4
        noop = {"branch": "guard_noop_ret0", "ret": 0, "count_delta": 0,
                "prev_f4_new": None, "next_f8_new": None,
                "buf_step": None, "steps": []}
        self.assertEqual(ul(0x100, 0x200, 0, 0, 0, 0, 0x300),
                         dict(noop, head_first=0x100, head_last=0x200))
        # R1 s502: jbe @44e5c4 jumps TO unlink; sole node (cnt1) proceeds,
        # isolated node with count>1 is refused
        self.assertEqual(ul(0x100, 0x100, 1, 0, 0, 0, 0x300),
                         {"branch": "unlinked_ret1", "ret": 1,
                          "head_first": 0, "head_last": 0,
                          "count_delta": -1, "prev_f4_new": None,
                          "next_f8_new": None,
                          "buf_step": "free44dc8c_buf",
                          "steps": ["unlink_links", "free44dc8c_buf",
                                    "zero_node_recycle", "count_dec"]})
        self.assertEqual(ul(0x100, 0x200, 3, 0, 0, 0, 0x300),
                         dict(noop, head_first=0x100, head_last=0x200))
        self.assertEqual(ul(0x100, 0x400, 3, 0x100, 0x400, 0, 0x300),
                         {"branch": "unlinked_ret1", "ret": 1,
                          "head_first": 0x100, "head_last": 0x400,
                          "count_delta": -1, "prev_f4_new": 0x400,
                          "next_f8_new": 0x100,
                          "buf_step": "free44dc8c_buf",
                          "steps": ["unlink_links", "free44dc8c_buf",
                                    "zero_node_recycle", "count_dec"]})
        r = ul(0x100, 0x400, 2, 0, 0x400, 4, 0x300)
        self.assertEqual((r["head_first"], r["next_f8_new"], r["buf_step"]),
                         (0x400, 0, "keep_buf"))
        r = ul(0x100, 0x400, 2, 0x100, 0, 1, 0x300)
        self.assertEqual((r["head_last"], r["prev_f4_new"], r["buf_step"]),
                         (0x100, 0, "cache_return_462354"))
        # R1 s502: flags&1 takes precedence over flags&4 (flags=5)
        self.assertEqual(ul(0x100, 0x400, 3, 0x100, 0x400, 5, 0x300)
                         ["buf_step"], "cache_return_462354")

    def test_pooldispose_44e688(self):
        # slice 503: dispose-all loop + wrapper + recycle recheck
        da = assets.pool_dispose_all_44e688
        self.assertEqual(da(0, 0, False),
                         {"branch": "disposed_ret1", "ret": 1,
                          "nodes_processed": 0, "buf_step": None,
                          "head_first": 0, "head_last": 0, "count": 0,
                          "steps": ["clear_head_fields"]})
        self.assertEqual(da(3, 0, False),
                         {"branch": "disposed_ret1", "ret": 1,
                          "nodes_processed": 3, "buf_step": "free44dc8c",
                          "head_first": 0, "head_last": 0, "count": 0,
                          "steps": ["loop_nodes", "free44dc8c",
                                    "recycle44e570_each",
                                    "clear_head_fields"]})
        self.assertEqual(da(2, 1, False)["buf_step"], "cache_return_or_free")
        self.assertEqual(da(2, 1, True)["buf_step"], "callback_buf")
        wr = assets.pool_dispose_wrap_44e670
        self.assertEqual(wr(4), {"callback": 0x44E66C,
                                 "steps": ["test_head_flags4",
                                           "call44e688"]})
        self.assertEqual(wr(5)["callback"], 0x44E66C)
        self.assertEqual(wr(1)["callback"], 0)
        self.assertEqual(assets.pool_recycle_recheck_44e570_640(),
                         {"recycle_matches_slice228": True,
                          "unlink_matches_slice225": True,
                          "recycle_ret": "node", "unlink640_ret": "node",
                          "dispose_site": 0x44E688, "wrap_site": 0x44E670})

    def test_listtoarray_44e718(self):
        # slice 504: list-to-array composed outcome
        ft = assets.list_to_array_full_44e718
        self.assertEqual(ft(1, 0x9000, 0x11, []),
                         {"branch": "noop_ret1", "ret": 1, "steps": []})
        # signed gate: 0xFFFFFFFF is -1, not a huge count
        self.assertEqual(ft(0xFFFFFFFF, 0x9000, 0x11, [])["branch"],
                         "noop_ret1")
        self.assertEqual(ft(3, 0, 0x11, [True, True, True]),
                         {"branch": "alloc_fail_ret0", "ret": 0,
                          "alloc_size": 12, "steps": ["alloc44dc20"]})
        steps = ["alloc44dc20", "collect_bufs", "recycle_all44e570",
                 "adopt4557c9", "set_flags_or2", "rebuild_inserts",
                 "free_array44dc8c"]
        self.assertEqual(ft(3, 0x9000, 0x11, [True, True, True]),
                         {"branch": "converted_ret1", "ret": 1,
                          "alloc_size": 12, "inserted": 3,
                          "flags_during": 0x13, "flags_final": 0x11,
                          "array_freed": True, "steps": steps})
        r = ft(3, 0x9000, 0x11, [True, False, True])
        self.assertEqual((r["branch"], r["ret"], r["inserted"]),
                         ("rebuild_fail_ret0", 0, 1))

    def test_loadermid_404912(self):
        # slice 505: loader mid lookup/alloc/chain outcomes
        lm = assets.loader_mid_404912
        self.assertEqual(lm(0, 0x9000, [0, 0, 0, 0], 0x77, 0),
                         {"branch": "lookup_miss_exit", "ret": 0x77,
                          "failed_check": None,
                          "steps": ["call443174", "call44f258",
                                    "call4411c4", "call4432dc",
                                    "call44ad44"]})
        self.assertEqual(lm(0x5000, 0, [0, 0, 0, 0], 0x77, 0),
                         {"branch": "alloc464354_fail_exit", "ret": 0,
                          "failed_check": None,
                          "steps": ["call443174", "call44f258",
                                    "alloc44dc20_464354", "call4432dc",
                                    "report2710"]})
        r = lm(0x5000, 0x9000, [0, 0, 0, 7], 0x77, 0)
        self.assertEqual((r["branch"], r["failed_check"], r["ret"]),
                         ("chain_fail_exit", 3, 0x77))
        self.assertEqual(r["steps"][-3:], ["call43f868", "call4432dc",
                                           "call44ad44"])
        r = lm(0x5000, 0x9000, [9, 0, 0, 0], 0x77, 0)
        self.assertEqual((r["branch"], r["failed_check"]),
                         ("chain_fail_exit", 0))
        self.assertEqual(r["steps"][-3:], ["call40f908", "call4432dc",
                                           "call44ad44"])
        r = lm(0x5000, 0x9000, [0, 0, 0, 0], 0x77, 0)
        self.assertEqual((r["branch"], r["ret"], r["failed_check"]),
                         ("chain_pass_to_tail", None, None))
        self.assertEqual(r["steps"][-2:], ["call43f868", "to_tail_4049f1"])

    def test_loaderopen_404752(self):
        # slice 506: loader open blocks + alloc-copy block
        ob = assets.loader_open_block_404752
        self.assertEqual(ob(0, 0x5000, 0x77, "464340", 1),
                         {"branch": "open_miss_exit", "ret": 0x77,
                          "store_464340": 0,
                          "steps": ["call440bb0", "call44ad44"]})
        r = ob(0x5000, 0, 0x77, "464348", 0x270F)
        self.assertEqual((r["branch"], r["store_464348"]),
                         ("find_miss_exit", 0x5000))
        self.assertEqual(r["steps"][-3:], ["call440db8", "call4432dc",
                                           "call44ad44"])
        self.assertIn("call4411c4_270f", r["steps"])
        r = ob(0x5000, 0x6000, 0x77, "464340", 1)
        self.assertEqual((r["branch"], r["ret"]), ("open_find_ok", None))
        self.assertEqual(r["steps"][-1], "call443174")
        ac = assets.loader_alloc_copy_40487f
        self.assertEqual(ac(0x10, 0x20, 0x9000, 0x5000, 0x77, 0),
                         {"branch": "alloc_copy_ok_to_mid", "ret": None,
                          "alloc_size": 0x200, "store_45E240": 0x9000,
                          "steps": ["compute_size_w4w6",
                                    "alloc44dc20_45e240", "copy_to_alloc",
                                    "call4411c4_270d", "call440db8",
                                    "to_mid_404912"]})
        r = ac(0x10, 0x20, 0, 0x5000, 0x77, 0)
        self.assertEqual((r["branch"], r["alloc_size"], r["store_45E240"]),
                         ("alloc45e240_fail_exit", 0x200, 0))
        r = ac(3, 5, 0x9000, 0, 0x77, 0)
        self.assertEqual((r["branch"], r["alloc_size"], r["ret"]),
                         ("find_miss_exit", 15, 0x77))
        # R1 s506: size operands are zero-extended WORDS (mask 0xFFFF)
        self.assertEqual(ac(0x10010, 0x20, 0x9000, 0x5000, 0x77, 0)
                         ["alloc_size"], 0x200)

    def test_loaderentry_4045f4(self):
        # slice 507: loader entry finds + header validation
        le = assets.loader_entry_4045f4
        self.assertEqual(le(0, True, True, 0x77),
                         {"branch": "open46434c_miss_exit", "ret": 0x77,
                          "store_46434C": 0,
                          "steps": ["prep44add0_46431c",
                                    "prep44add0_464334", "open443208",
                                    "call44ad44"]})
        r = le(0x5000, False, True, 0x77)
        self.assertEqual((r["branch"], r["store_46434C"]),
                         ("mapd_miss_exit", 0x5000))
        self.assertEqual(r["steps"][-3:], ["find44334c_mapd",
                                           "call4432dc", "call44ad44"])
        r = le(0x5000, True, False, 0x77)
        self.assertEqual(r["branch"], "rskm_miss_exit")
        self.assertEqual(r["steps"][-3:], ["find44334c_rskm",
                                           "call4432dc", "call44ad44"])
        r = le(0x5000, True, True, 0x77)
        self.assertEqual((r["branch"], r["ret"]),
                         ("entry_ok_to_validate", None))
        lv = assets.loader_validate_4046a8
        self.assertEqual(lv(5, 7, 9, 0x5000, 0x11223344, 0x77, 0),
                         {"branch": "word2_mismatch_report1_exit",
                          "ret": 0,
                          "steps": ["call402da0", "cmp_word2_expected",
                                    "call4432dc", "report1"]})
        self.assertEqual(lv(7, 7, 0, 0x5000, 0x11223344, 0x77, 0),
                         {"branch": "word0_zero_report9_exit", "ret": 0,
                          "steps": ["call402da0", "cmp_word2_expected",
                                    "cmp_word0_zero", "call4432dc",
                                    "report9"]})
        # R1 s507: find-miss exit steps pinned exact (NO call4432dc here)
        self.assertEqual(lv(7, 7, 9, 0, 0x11223344, 0x77, 0),
                         {"branch": "find440db8_miss_exit", "ret": 0x77,
                          "steps": ["call402da0", "cmp_word2_expected",
                                    "cmp_word0_zero", "find440db8_46434c",
                                    "call44ad44"]})
        # masking edges: expected is full dword, maphdr word0 is word
        self.assertEqual(lv(7, 0x10007, 9, 0x5000, 0, 0x77, 0)["branch"],
                         "word2_mismatch_report1_exit")
        self.assertEqual(lv(7, 7, 0x10000, 0x5000, 0, 0x77, 0)["branch"],
                         "word0_zero_report9_exit")
        self.assertEqual(lv(7, 7, 9, 0x5000, 0x11223344, 0x77, 0),
                         {"branch": "validated_to_openblocks",
                          "ret": None, "maphdr_word0": 0x3344,
                          "maphdr_word2": 0x1122,
                          "steps": ["call402da0", "cmp_word2_expected",
                                    "cmp_word0_zero", "find440db8_46434c",
                                    "snapshot443174",
                                    "store_maphdr_words"]})

    def test_tripletset_433cd0(self):
        # slice 508: triplet writer gate chain + sites census
        ts = assets.triplet_set_433cd0
        self.assertEqual(ts(0xFFFFFFFF, 0, 0, 0, 0),
                         {"branch": "index_miss_ret0", "ret": 0,
                          "steps": ["call433c88"]})
        self.assertEqual(ts(3, 0, 9, 0, 0),
                         {"branch": "lock44cc04_fail_ret0", "ret": 0,
                          "steps": ["call433c88", "pick44e37c",
                                    "call44cc04"]})
        r = ts(3, 0, 0, 9, 0)
        self.assertEqual((r["branch"], r["steps"][-1]),
                         ("gate44d098_fail_ret0", "call44d098"))
        # gate already set: 44cc04 skipped even with nonzero ret
        self.assertEqual(ts(3, 1, 99, 0, 0),
                         {"branch": "triplet0_cleared_ret1", "ret": 1,
                          "store_461434": 0, "store_461430": 1,
                          "steps": ["call433c88", "pick44e37c",
                                    "set_gate430_word1", "call44d098",
                                    "call44d39c", "store_triplet0_zero",
                                    "call44c924", "call432be4"]})
        r = ts(3, 1, 0, 0, 9)
        self.assertEqual((r["branch"], r["ret"]),
                         ("set44d39c_fail_ret0", 0))
        self.assertEqual(assets.triplet_writer_sites_461434(),
                         {"writer_fn": 0x433CD0, "store_site": 0x433D37,
                          "gate_global": 0x461430,
                          "gate_set_site": 0x433D12,
                          "imm1_sites": [0x433DC9, 0x433DE0]})

    def test_tripletimm1_433db8(self):
        # slice 509: imm1 writer pair + aux sites census
        ia = assets.triplet_imm1_433db8
        self.assertEqual(ia(9),
                         {"branch": "d4d4_fail_ret0", "ret": 0,
                          "steps": ["mask_ax_ff", "call44d4d4"]})
        self.assertEqual(ia(0),
                         {"branch": "imm1_set_ret1", "ret": 1,
                          "store_461434": 1,
                          "steps": ["mask_ax_ff", "call44d4d4",
                                    "store_461434_imm1", "call437940",
                                    "ret1_const"]})
        self.assertEqual(assets.triplet_imm1_stub_433de0(0xAB),
                         {"branch": "imm1_tail_call", "ret": 0xAB,
                          "store_461434": 1,
                          "steps": ["store_461434_imm1", "jmp437940"]})
        self.assertEqual(assets.triplet_aux_sites_433d50(),
                         {"packet_fn": 0x433D50, "packet_byte0": 0x12,
                          "packet_len": 6, "clear_fn": 0x433D88,
                          "clear_code": 0xC9, "imm1_fn_a": 0x433DB8,
                          "imm1_fn_b": 0x433DE0})

    def test_gatechecks_44cc04(self):
        # slice 510: gate check helpers (cc04/d098 front/d39c thunk)
        gc = assets.gate_cc04_44cc04
        self.assertEqual(gc(0, 0xAB),
                         {"branch": "ok_ret0", "ret": 0,
                          "steps": ["call_vfunc98_4720a8"]})
        self.assertEqual(gc(0x88770005, 0xAB),
                         {"branch": "report_45d420", "ret": 0xAB,
                          "steps": ["call_vfunc98_4720a8",
                                    "report45d420_code1"]})
        self.assertEqual(gc(0x887700FA, 0xAB)["branch"], "report_45d458")
        self.assertEqual(gc(0xFFFFFFFF, 0xAB),
                         {"branch": "other_neg_ret0", "ret": 0,
                          "steps": ["call_vfunc98_4720a8"]})
        self.assertEqual(gc(0x80000000, 0xAB)["branch"], "other_neg_ret0")
        gd = assets.gate_d098_front_44d098
        self.assertEqual(gd(0, 0xAB),
                         {"branch": "no_device_report45d688", "ret": 0xAB,
                          "steps": ["cmp4720a8_zero",
                                    "report45d688_code1"]})
        self.assertEqual(gd(0x5000, 0xAB),
                         {"branch": "device_init_proceeds", "ret": None,
                          "steps": ["cmp4720a8_zero",
                                    "init4720d8_memset50"]})
        self.assertEqual(assets.gate_d39c_thunk_44d39c(0x77),
                         {"ret": 0x77,
                          "steps": ["set_edx1", "call44d278"]})

    def test_deviceset_44d278(self):
        # slice 511: device set HRESULT lattice + ready check
        ds = assets.device_set_44d278
        self.assertEqual(ds(0x5000, 1, 0, 0xDEAD, 0xAB),
                         {"branch": "ok_ret0", "ret": 0, "edi_flag": 0x100,
                          "store_4720B0": 0xDEAD, "store_4720B4": 1,
                          "steps": ["test_dx_word", "convert454472",
                                    "call_vfunc18_4720a8", "call4543e4"]})
        r = ds(0, 0x10000, 0, 0xDEAD, 0xAB)
        self.assertEqual((r["edi_flag"], r["store_4720B4"]),
                         (0, 0))
        self.assertNotIn("convert454472", r["steps"])
        r = ds(0x5000, 0x12345678, 0, 0xDEAD, 0xAB)
        self.assertEqual((r["edi_flag"], r["store_4720B4"]), (0x100, 0x5678))
        self.assertEqual(ds(0x5000, 1, 0x88770028, 0, 0xAB)["steps"][-1],
                         "report45d738")
        self.assertEqual(ds(0x5000, 1, 0x8877003C, 0, 0xAB)["branch"],
                         "report_45d758")
        self.assertEqual(ds(0x5000, 1, 0x887700AA, 0, 0xAB)["ret"], 0xAB)
        self.assertEqual(ds(0x5000, 1, 0xFFFFFFFF, 0, 0xAB)["steps"][-1],
                         "report45d79c")
        rd = assets.device_ready_44d25c
        self.assertEqual(rd(1, 1), {"ret": 1,
                                    "steps": ["cmp4720a8_zero",
                                              "cmp4720b0_zero"]})
        self.assertEqual(rd(0, 1)["ret"], 0)
        self.assertEqual(rd(1, 0)["ret"], 0)

    def test_strdupfree_454472(self):
        # slice 512: strdup + heap-free front/tail decisions
        sd = assets.strdup_454472
        self.assertEqual(sd(5, 0x9000),
                         {"branch": "copied_ret_newptr", "ret": 0x9000,
                          "alloc_size": 6,
                          "steps": ["strlen_scasb",
                                    "alloc4563a4_size_len1", "copy_len1"]})
        self.assertEqual(sd(5, 0),
                         {"branch": "alloc_fail_ret0", "ret": 0,
                          "alloc_size": 6,
                          "steps": ["strlen_scasb",
                                    "alloc4563a4_size_len1"]})
        self.assertEqual(sd(0, 0x9000)["alloc_size"], 1)
        hf = assets.heap_free_4543e4
        self.assertEqual(hf(0, 0xAB),
                         {"branch": "null_noop_ret0", "ret": 0,
                          "steps": []})
        self.assertEqual(hf(0x9000, 0xAB),
                         {"branch": "cached_free_ret_unlock", "ret": 0xAB,
                          "steps": ["lock4626d0", "walk_cache_tree",
                                    "insert_cache458c90",
                                    "unlock4626d8"]})

    def test_heapinsert_458c90(self):
        # slice 513: heap insert front null/inuse/coalesce decisions
        hi = assets.heap_insert_front_458c90
        self.assertEqual(hi(0, 0x41, 0x20, True),
                         {"branch": "null_ret", "steps": []})
        self.assertEqual(hi(0x9000, 0x40, 0x20, True),
                         {"branch": "inuse_ret",
                          "steps": ["test_size_bit0"]})
        self.assertEqual(hi(0x9000, 0x41, 0x20, True),
                         {"branch": "coalesce_next", "merged_size": 0x60,
                          "tail_updated": True, "count_delta": -1,
                          "steps": ["clear_size_flag", "coalesce_next",
                                    "unlink_next_freelist",
                                    "count_dec_1c",
                                    "continue_insert_458d4e"]})
        r = hi(0x9000, 0x41, 0x20, False)
        self.assertEqual((r["merged_size"], r["tail_updated"]), (0x60, False))
        self.assertEqual(hi(0x9000, 0x41, 0x21, True),
                         {"branch": "insert_separate", "store_size": 0x40,
                          "steps": ["clear_size_flag", "store_size",
                                    "insert_position_search"]})

    def test_heapsearch_458cd2(self):
        # slice 514: heap range gates + bin index + splice bookkeeping
        rg = assets.heap_range_gate_458cd2
        base = (0x2000, 0x1800, 0x0800, 0x2800, 0x3000)
        self.assertEqual(rg(0x1000, *base)["branch"], "to_bin_index")
        self.assertEqual(rg(0x1900, *base)["branch"], "pred_tail")
        self.assertEqual(rg(0x0500, *base)["branch"], "pred_head28")
        self.assertEqual(rg(0x2500, *base)["branch"], "pred_tail_f8")
        self.assertEqual(rg(0x3100, *base)["branch"], "pred_bin20")
        # R1 s514: strict ja @458cde — e==tail_f4 falls through to bin
        self.assertEqual(rg(0x1800, *base)["branch"], "to_bin_index")
        bi = assets.heap_bin_index_458cf8
        self.assertEqual(bi(100, 9),
                         {"branch": "avg_ge_count", "bin_index": 10,
                          "avg": 10, "steps": ["bin_index_math"]})
        self.assertEqual(bi(100, 99)["branch"], "bin0")
        self.assertEqual(bi(500, 99),
                         {"branch": "skip_walk", "bin_index": 10,
                          "avg": 5, "steps": ["bin_index_math"]})
        self.assertEqual(bi(50, 99)["branch"], "skip_walk")
        # R1 s514: jae @458d06 — avg==count takes avg_ge_count
        self.assertEqual(bi(90, 9),
                         {"branch": "avg_ge_count", "bin_index": 9,
                          "avg": 9, "steps": ["bin_index_math"]})
        sp = assets.heap_insert_splice_458d4e
        self.assertEqual(sp(True, 0x40, 0x20, True, 0x9000, 0x9000,
                            0x10, 0x10),
                         {"effective_size": 0x60, "count_delta": 0,
                          "total18_delta": -1, "max10": 0x10,
                          "max14": 0x60,
                          "steps": ["coalesce_prev", "store_merged_size",
                                    "tail_update", "dec_total18",
                                    "max_bookkeeping"]})
        r = sp(False, 0x40, 0x20, False, 0x1000, 0x9000, 0x10, 0x90)
        self.assertEqual((r["effective_size"], r["count_delta"],
                          r["max10"], r["max14"]), (0x40, 1, 0x40, 0x90))

    def test_heapwalk_458d15(self):
        # slice 515: skip-walk loop + fallback chain walk
        sw = assets.heap_skipwalk_458d15
        self.assertEqual(sw(2, [0x20]),
                         {"branch": "insert_point_found",
                          "blocks_skipped": 0, "steps": []})
        self.assertEqual(sw(2, [0x21, 0x40]),
                         {"branch": "insert_point_found",
                          "blocks_skipped": 1, "steps": ["skip_block"]})
        self.assertEqual(sw(2, [0x21, 0xFFFFFFFF]),
                         {"branch": "fallback_sentinel",
                          "blocks_skipped": 1, "steps": ["skip_block"]})
        self.assertEqual(sw(1, [0x21, 0x40]),
                         {"branch": "fallback_count_exhausted",
                          "blocks_skipped": 1, "steps": ["skip_block"]})
        fs = assets.heap_fallback_start_458d2d
        self.assertEqual(fs(0x1000, 0x2000), "head28")
        self.assertEqual(fs(0x2000, 0x2000), "tail")
        fw = assets.heap_fallback_walk_458d37
        self.assertEqual(fw(0x1000, [0x1000, 0x2000, 0x3000], 0x1800),
                         {"branch": "insert_pred", "pred_index": 1,
                          "pred": 0x2000,
                          "steps": ["cmp_esi_node", "advance_next8",
                                    "cmp_esi_node"]})
        self.assertEqual(fw(0x1000, [0x1000], 0x500)["pred_index"], 0)

    def test_heapcache_4543f9(self):
        # slice 516: heap cache walk fast-path/root + end update
        wk = assets.heap_cache_walk_4543f9
        chain = [(0x1000, 0x2000), (0x2000, 0x3000), (0x3000, 0)]
        self.assertEqual(wk(0x1800, 0x1000, 0x2000, chain),
                         {"branch": "found_last", "found_node": 0x1000,
                          "steps": ["cmp_last_ptr", "cmp_ptr_lastend"]})
        r = wk(0x1800, 0, 0, chain)
        self.assertEqual((r["branch"], r["found_node"]),
                         ("found_root_walk", 0x1000))
        r = wk(0x2500, 0, 0, chain)
        self.assertEqual(r["found_node"], 0x2000)
        r = wk(0x9000, 0, 0, chain)
        self.assertEqual(r["found_node"], 0x3000)
        r = wk(0x3900, 0x5000, 0x6000, [(0x3000, 0x3800), (0x3800, 0x4000)])
        self.assertEqual(r["found_node"], 0x3800)
        # R1 s516: root ja @454414 strict — a==p does not advance
        self.assertEqual(wk(0x2000, 0, 0, [(0x2000, 0x3000), (0x3000, 0)])
                         ["found_node"], 0x2000)
        eu = assets.heap_cache_end_update_45444c
        self.assertEqual(eu(0x1000, 0x5000, 0x2000, 0x4000),
                         {"branch": "updated", "updated": True,
                          "store_46284C": 0x5000,
                          "steps": ["store_last_4728ec",
                                    "cmp_field14_max"]})
        self.assertEqual(eu(0x3000, 0x5000, 0x2000, 0x4000)["branch"],
                         "skip_ge_462848")
        self.assertEqual(eu(0x1000, 0x3000, 0x2000, 0x4000)["branch"],
                         "skip_le_max")

    def test_devinit_44d098(self):
        # slice 517: device init HRESULT ladder + prep census
        lad = assets.device_init_ladder_44d098
        self.assertEqual(lad(0, 0xAB),
                         {"branch": "ok_ret0", "ret": 0,
                          "store_4720B4": 1,
                          "steps": ["call_vfunc60_4720d8_82"]})
        self.assertEqual(lad(0x8877015E, 0xAB),
                         {"branch": "retry_15e", "ret": None,
                          "steps": ["call_vfunc60_4720d8_82",
                                    "retry_to_44d13a"]})
        self.assertEqual(lad(0x88770005, 0xAB)["steps"][-1],
                         "report45d69c_code1")
        self.assertEqual(lad(0x887700F0, 0xAB)["branch"], "report_45d6c4")
        self.assertEqual(lad(0x887700AA, 0xAB)["steps"][-1],
                         "report45d6f4_code1")
        self.assertEqual(lad(0x80070057, 0xAB)["branch"], "report_45d6f4")
        r = lad(0xFFFFFFFF, 0xAB)
        self.assertEqual((r["branch"], r["ret"], r["steps"][-1]),
                         ("report_45d724", 0xAB, "report45d724_code1"))
        self.assertEqual(lad(0x887700BB, 0xAB)["steps"][-1],
                         "report45d724_code1")
        self.assertEqual(assets.device_init_prep_44d098(),
                         {"memset4720d8_size": 0x50, "field_4720dc": 0x2040,
                          "field_4720d8": 0x50, "copy_dwords": 4,
                          "field_472100": 4, "iat_call": "[4731d8]",
                          "iat_fail_report": "45d694->[473220]",
                          "store_472108": 0x47219C})

    def test_compname_44d114(self):
        # slice 518: GetComputerNameA prep + IAT census
        cn = assets.computer_name_fallback_44d114
        self.assertEqual(cn(1, 0xAB),
                         {"branch": "system_name_ok", "ret": 1,
                          "name_buffer": 0x47219C,
                          "store_472108": 0x47219C,
                          "steps": ["GetComputerNameA_47219c_size200",
                                    "store_472108_47219c"]})
        self.assertEqual(cn(0, 0xAB),
                         {"branch": "default_name_lstrcpy", "ret": 0xAB,
                          "name_buffer": 0x47219C,
                          "store_472108": 0x47219C,
                          "steps": ["GetComputerNameA_47219c_size200",
                                    "lstrcpyA_47219c_Session",
                                    "store_472108_47219c"]})
        self.assertEqual(assets.iat_prep_census_44d098(),
                         {"slot_4731d8": "KERNEL32.GetComputerNameA",
                          "slot_473220": "KERNEL32.lstrcpyA",
                          "name_buffer": 0x47219C, "name_size": 0xC8,
                          "default_str": "Session",
                          "store_472108": 0x47219C})

    def test_devretry_44d098(self):
        # slice 519: init retry loop composition + name census
        rt = assets.device_init_retry_44d098
        r = rt([0x8877015E, 0x8877015E, 0], 0xAB)
        self.assertEqual((r["branch"], r["retries"], r["final"]["ret"]),
                         ("ok_ret0", 2, 0))
        self.assertEqual(r["steps"],
                         ["call_vfunc60_4720d8_82", "retry_to_44d13a",
                          "call_vfunc60_4720d8_82", "retry_to_44d13a",
                          "call_vfunc60_4720d8_82"])
        r = rt([0x88770005], 0xAB)
        self.assertEqual((r["branch"], r["retries"], r["final"]["ret"]),
                         ("report_45d69c", 0, 0xAB))
        self.assertEqual(rt([0x8877015E], 0xAB),
                         {"branch": "retry_exhausted_precondition",
                          "retries": 1, "final": None,
                          "steps": ["call_vfunc60_4720d8_82",
                                    "retry_to_44d13a"]})
        self.assertEqual(assets.session_name_census_472108(),
                         {"refs_472108": 1, "refs_47219c": 3,
                          "store_site": 0x44D130, "buffer": 0x47219C,
                          "struct_base": 0x4720D8, "field_offset": 0x30})

    def test_timerpair_437940(self):
        # slice 520: timer pair cancel + rearm
        pc = assets.timer_pair_cancel_437940
        self.assertEqual(pc(0, 0, 0x11, 0x22),
                         {"ret": 0, "steps": ["word461450_zero"]})
        self.assertEqual(pc(0x5000, 0, 0x11, 0x22),
                         {"ret": 0x11,
                          "steps": ["word461450_zero",
                                    "cancel443d84_466f6c", "zero_466f6c"]})
        self.assertEqual(pc(0x5000, 0x6000, 0x11, 0x22),
                         {"ret": 0x22,
                          "steps": ["word461450_zero",
                                    "cancel443d84_466f6c", "zero_466f6c",
                                    "cancel443d84_466f70", "zero_466f70"]})
        self.assertEqual(pc(0, 0x6000, 0x11, 0x22)["ret"], 0x22)
        pr = assets.timer_pair_rearm_437984
        self.assertEqual(pr(0, 0, 0x1111, 0x2222),
                         {"branch": "rearm_fresh", "ret": 0x2222,
                          "store_466f6c": 0x1111, "store_466f70": 0x2222,
                          "steps": ["word461450_one",
                                    "timer443c6c_cb437454",
                                    "store_466f6c",
                                    "timer443c6c_cb437ad4",
                                    "store_466f70"]})
        r = pr(0x5000, 0, 0x1111, 0x2222)
        self.assertEqual(r["branch"], "rearm_after_cancel")
        self.assertEqual(r["steps"][:3],
                         ["word461450_zero", "cancel443d84_466f6c",
                          "zero_466f6c"])

    def test_timerprobe_437454(self):
        # slice 521: timer callbacks accum/inc/main-update
        ac = assets.timer_cb_accum_437ad4
        self.assertEqual(ac(4, 100, 0xAB),
                         {"branch": "accumulate_ret_quotient",
                          "ret": 250, "new_field38": 350,
                          "steps": ["cmp_field28_zero",
                                    "cmp_elapsed_5000",
                                    "idiv1000_field28",
                                    "add_store_field38"]})
        self.assertEqual(ac(0, 100, 0xAB)["ret"], 0xAB)
        self.assertEqual(ac(4, 5000, 0xAB)["branch"], "elapsed_ge5000_ret")
        # signed idiv trunc: 1000/-3 -> -333 (floor would be -334)
        r = ac(0xFFFFFFFD, 1000, 0xAB)
        self.assertEqual((r["ret"], r["new_field38"]), (0xFFFFFEB3, 667))
        self.assertEqual(assets.timer_counter_inc_437568(41, 0x77),
                         {"ret": 0x77, "new_466f18": 42})
        mn = assets.timer_cb_main_437454
        r = mn(0x11, 0x33, 7, 0, 0x99, 0x100, 1, 2, 4, 0x30, 10, 20, 40,
               0x55)
        self.assertEqual(r["ret"], 0x55)
        self.assertEqual(r["stores"],
                         {0x48: 0x33, 0x4C: 0x11, 0x3C: 7, 0x40: 0,
                          0x44: 0, 0x68: 0x99, 0x76: 0xD0,
                          0x7A: 0xFFFFFFC1})
        r = mn(0x11, 0x33, 7, 5, 0x99, 0x100, 1, 2, 4, 0x30, 10, 20, 40,
               0x55)
        self.assertEqual(r["stores"][0x44], 8)

    def test_search425f00(self):
        # slice 522: search+dispatch list walk modes
        sd = assets.search_dispatch_425f00
        nodes = [(0x1D, 0, 0, 0xA), (0x1D, 0, 0, 0xB)]
        self.assertEqual(sd(0x1D, 0, 1, nodes, 0x77),
                         {"branch": "list_exhausted_ret", "ret": 0xB,
                          "callbacks_fired": 2,
                          "steps": ["call_callback", "call_callback"]})
        self.assertEqual(sd(0x1D, 0, 0, nodes, 0x77)["callbacks_fired"], 1)
        r = sd(0x1D, 0, 1, [(0x99, 0, 0, 0xA)], 0x77)
        self.assertEqual((r["callbacks_fired"], r["ret"], r["steps"]),
                         (0, 0x77, ["skip_type"]))
        # word compare: type 0x1001D low word matches si 0x1D
        self.assertEqual(sd(0x1D, 0, 1, [(0x1001D, 0, 0, 0xA)], 0x77)
                         ["callbacks_fired"], 1)
        r = sd(0x1D, 1, 0, [(0x1D, 0, 9, 0xA)], 0x77)
        self.assertEqual((r["callbacks_fired"], r["ret"]), (0, 9))
        self.assertEqual(sd(0x1D, 1, 0, [(0x1D, 0, 0, 0xA)], 0x77)
                         ["callbacks_fired"], 1)
        self.assertEqual(sd(0x1D, 2, 0, [(0x1D, 0, 9, 0xA)], 0x77)
                         ["callbacks_fired"], 1)
        self.assertEqual(sd(0x1D, 2, 0, [(0x1D, 0, 0, 0xA)], 0x77)
                         ["callbacks_fired"], 0)
        r = sd(0x1D, 1, 1, [(0x1D, 7, 0, 0xA)], 0x77)
        self.assertEqual((r["callbacks_fired"], r["steps"]),
                         (0, ["skip_field34"]))
        # repeat test is WORD: 0x10000 stops after first
        self.assertEqual(sd(0x1D, 0, 0x10000, nodes, 0x77)
                         ["callbacks_fired"], 1)

    def test_nodeflags_425d74(self):
        # slice 523: node flag getters + typecheck cluster
        f38 = assets.node_flag38_425d74
        self.assertEqual(f38(0x5000, 0x12340000),
                         {"ret": 0x12340001, "ax": 1})
        self.assertEqual(f38(0, 0x12340000), {"ret": 0x12340000, "ax": 0})
        self.assertEqual(assets.node_field38_425d80(0xABC),
                         {"ret": 0xABC})
        self.assertEqual(assets.node_flag34_425d84(0, 0x12340000),
                         {"ret": 0x12340000, "ax": 0})
        self.assertEqual(assets.node_flag34_425d84(9, 0)["ax"], 1)
        tc = assets.node_typecheck_425d90
        self.assertEqual(tc(0x1C, 0x52),
                         {"branch": "type_in_set_zero", "ret": 0,
                          "steps": ["cmp_word62_set"]})
        self.assertEqual(tc(0x99, 0x51)["branch"], "type51_zero")
        self.assertEqual(tc(0x99, 0x52),
                         {"branch": "pass_one", "ret": 1,
                          "steps": ["cmp_word62_set", "cmp_word12_51"]})
        self.assertEqual(tc(0x27, 0x52)["ret"], 0)

    def test_nodegate_425dcc(self):
        # slice 524: node gate paths + flagEE getter
        ng = assets.node_gate_425dcc
        self.assertEqual(ng(0x5000, 5, 0, 0, 0, 0),
                         {"branch": "pathA_ret0", "ret": 0,
                          "steps": ["test_field_e0", "call416cd4"]})
        r = ng(0x5000, 5, 0x5000, 0, 0, 0)
        self.assertEqual(r["steps"][-2:], ["call4162ec", "call402fe0_1f53"])
        self.assertEqual(ng(0, 0, 0, 0, 0, 0),
                         {"branch": "word_e4_zero_ret1", "ret": 1,
                          "steps": ["test_field_e0", "cmp_word_e4_zero"]})
        self.assertEqual(ng(0x5000, 0, 0, 9, 0, 0)["branch"],
                         "word_e4_zero_ret1")
        r = ng(0, 0x10, 0x5000, 0, 9, 0x10)
        self.assertEqual((r["branch"], r["ret"]), ("matched_ret1", 1))
        self.assertIn("call41cc10", r["steps"])
        r = ng(0, 0x20, 0x5000, 0, 9, 0x99)
        self.assertEqual((r["branch"], r["ret"]), ("reported_ret_di", 0))
        self.assertEqual(r["steps"][-2:], ["call41cc5c", "call402fe0_1f54"])
        self.assertIn("call41cc90", r["steps"])
        r = ng(0, 0x20, 0, 0, 0, 0)
        self.assertEqual((r["branch"], r["ret"]), ("no_report_ret_di", 0))
        fe = assets.node_flag_ee_425e80
        self.assertEqual(fe(5, 0x12340000), {"ret": 0x12340001, "ax": 1})
        self.assertEqual(fe(0xFFFFFFFF, 0x12340000)["ax"], 0)
        self.assertEqual(fe(0, 0)["ax"], 0)

    def test_nodegetters_416734(self):
        # slice 525: node value getters + value-string lookup
        # R1 s525: full-dword ret (word-mask mutant must fail)
        self.assertEqual(assets.node_field_d6_416734(0x12345678),
                         {"ret": 0x12345678})
        self.assertEqual(assets.node_word22_41cc10(0x12340000, 0x99),
                         {"ret": 0x12340099})
        self.assertEqual(assets.node_word20_41cc90(0x12340000, 0x77),
                         {"ret": 0x12340077})
        vs = assets.value_string_41cc5c
        self.assertEqual(vs(0x18, 0xAB),
                         {"branch": "value18_ret_46570e", "ret": 0x46570E,
                          "steps": ["cmp_value_18"]})
        self.assertEqual(vs(0x17, 0xAB),
                         {"branch": "value_far_ret", "ret": 0xAB,
                          "steps": ["cmp_value_18"]})

    def test_farvalue_41ce5c(self):
        # slice 526: far value dispatch + reverse lookup + node compare
        fd = assets.value_far_dispatch_41ce5c
        self.assertEqual(fd(0x17, [])["ret"], 0x465646)
        self.assertEqual(fd(0x19, [])["ret"], 0x4655E2)
        self.assertEqual(fd(0x1A, [])["ret"], 0x4656DC)
        tbl = [1, 2, 0x99] + [0] * 30
        self.assertEqual(fd(0x99, tbl),
                         {"branch": "table_found", "ret": 0x464F50,
                          "index": 2,
                          "steps": ["cmp_value_17", "cmp_value_19",
                                    "cmp_value_1a", "scan_table_464ec0"]})
        self.assertEqual(fd(0x77, tbl)["ret"], 0x45C300)
        tbl23 = [0] * 23 + [0x99]
        self.assertEqual(fd(0x99, tbl23)["branch"], "table_default_45c300")
        vr = assets.value_reverse_41ceac
        self.assertEqual(vr(0x17, []),
                         {"branch": "ge17_ret_value", "ret": 0x17,
                          "steps": ["cmp_value_17_signed"]})
        self.assertEqual(vr(0x05, [(1, 0x11), (5, 0x12345677)]),
                         {"branch": "table_found_word20", "ret": 0x5677,
                          "index": 1,
                          "steps": ["cmp_value_17_signed",
                                    "scan_table_464ec0"]})
        self.assertEqual(vr(0x09, [(1, 0x11)])["branch"], "table_miss_ret0")
        nc = assets.node_compare_416744
        self.assertEqual(nc(0x17, 0x17, 0x99, 5),
                         {"branch": "type17_check100_ret", "ret": 100,
                          "steps": ["cmp_dx_17", "call415238"]})
        self.assertEqual(nc(0x17, 0x17, 0x99, 0)["branch"],
                         "pair_match_ret_a6")
        self.assertEqual(nc(5, 0x10005, 0x77, 0)["ret"], 0x77)
        self.assertEqual(nc(5, 6, 0x77, 0)["branch"], "mismatch_ret0")

    def test_nodewords_415238(self):
        # slice 527: word getters cluster + signed flag checks
        self.assertEqual(assets.node_word118_415238(0x99, 0x12340000),
                         {"ret": 0x12340099, "ax": 0x99})
        self.assertEqual(assets.node_word10a_415240(0x77, 0x12340000)
                         ["ret"], 0x12340077)
        self.assertEqual(assets.node_word112_415248(0x55, 0)["ax"], 0x55)
        self.assertEqual(assets.node_word114_415250(0x33, 0xABCD0000)
                         ["ret"], 0xABCD0033)
        le = assets.node_flag_e6le_415258
        self.assertEqual(le(0, 0x12340000), {"ret": 0x12340001, "ax": 1})
        self.assertEqual(le(0xFFFFFFFF, 0)["ax"], 1)
        self.assertEqual(le(1, 0)["ax"], 0)
        bp = assets.node_both_nonpos_415268
        self.assertEqual(bp(0, 0)["ret"], 1)
        self.assertEqual(bp(1, 0)["ret"], 0)
        self.assertEqual(bp(0, 0xFFFFFFFF)["ret"], 1)
        self.assertEqual(bp(0, 5)["ret"], 0)

    def test_nodeelig_415284(self):
        # slice 528: node eligibility predicate + neighbour getters
        ne = assets.node_eligible_415284
        ok = ne(0, 1, 0, 0, 9, 0, 5, 0, 0, 0)
        self.assertEqual((ok["branch"], ok["ret"]), ("eligible_ret1", 1))
        # R1 s528: exact step order (418ccc 0f before 21 before 14)
        self.assertEqual(ok["steps"],
                         ["cmp_field_fe_zero", "call415258_e6le",
                          "cmp_field_e2_zero", "cmp_field_10e_zero",
                          "cmp_word_11a_zero", "call417268",
                          "cmp_field_ea_pos", "call418ccc_0f",
                          "call418ccc_21", "call418ccc_14"])
        self.assertEqual(ne(1, 1, 0, 0, 9, 0, 5, 0, 0, 0),
                         {"branch": "fail_field_fe_nonzero", "ret": 0,
                          "steps": ["cmp_field_fe_zero"]})
        self.assertEqual(ne(0, 0, 0, 0, 9, 0, 5, 0, 0, 0)["branch"],
                         "fail_e6le_zero")
        self.assertEqual(ne(0, 1, 0, 0, 0, 0, 5, 0, 0, 0)["branch"],
                         "fail_word_11a_zero")
        self.assertEqual(ne(0, 1, 0, 0, 9, 0, 0, 0, 0, 0)["branch"],
                         "fail_field_ea_nonpos")
        self.assertEqual(ne(0, 1, 0, 0, 9, 0, 0xFFFFFFFF, 0, 0, 0)
                         ["branch"], "fail_field_ea_nonpos")
        self.assertEqual(ne(0, 1, 0, 0, 9, 0, 5, 0, 7, 0)["branch"],
                         "fail_call418ccc_21_nonzero")
        self.assertEqual(assets.node_word104_415318(0x99, 0x12340000),
                         {"ret": 0x12340099, "ax": 0x99})
        self.assertEqual(assets.node_flag10e_415320(3, 0x12340000)["ax"], 1)
        self.assertEqual(assets.node_flag10e_415320(0, 0)["ax"], 0)

    def test_check74_417268(self):
        # slice 529: check74 predicate + 418ccc recheck census
        kc = assets.node_check74_417268
        self.assertEqual(kc(5, 9),
                         {"branch": "word74_nonzero_ret0", "ret": 0,
                          "steps": ["cmp_word74_zero"]})
        self.assertEqual(kc(0, 0),
                         {"branch": "check416cd4_zero_ret0", "ret": 0,
                          "steps": ["cmp_word74_zero", "call416cd4_80"]})
        self.assertEqual(kc(0, 9)["branch"], "check_pass_ret1")
        self.assertEqual(kc(0, 9)["ret"], 1)
        self.assertEqual(kc(0, 0x10000)["branch"], "check416cd4_zero_ret0")
        self.assertEqual(assets.query418ccc_recheck(),
                         {"matches_slice374": True,
                          "param_3e8": "ecx=0xb,edi=1",
                          "param_3e9": "ecx=0xb,esi=7,mode=1",
                          "walk_head_field": 0x174, "exhaust_ret": 0})

    def test_flagsmask_416cd4(self):
        # slice 530: flags mask test + neighbour getters/setter
        fm = assets.flags_mask_416cd4
        self.assertEqual(fm(0xFF, 0, 0xFF, 0x80, 0x12340000),
                         {"ret": 0x12340001, "ax": 1, "covered": 0x80})
        self.assertEqual(fm(0xFF, 0, 0xFF, 0x100, 0)["ax"], 0)
        self.assertEqual(fm(0, 0xF0, 0xFF, 0xF0, 0)["covered"], 0xF0)
        self.assertEqual(fm(0, 0, 0xFF, 0xF0, 0)["ax"], 0)
        self.assertEqual(assets.node_field120_416cfc(0xABC), {"ret": 0xABC})
        self.assertEqual(assets.node_add24_416d04(0x1000), {"ret": 0x1024})
        self.assertEqual(assets.node_add44_416d08(0x1000), {"ret": 0x1044})
        self.assertEqual(assets.node_wordcc_416d0c(0x99, 0x12340000),
                         {"ret": 0x12340099, "ax": 0x99})
        self.assertEqual(assets.node_field68_416d14(0x77), {"ret": 0x77})
        self.assertEqual(assets.node_field210_get_416d28(0x55),
                         {"ret": 0x55})
        self.assertEqual(assets.node_field210_set_416d18(0x1234, 0xAB),
                         {"ret": 0xAB, "store_210": 0x1234,
                          "steps": ["store_field210", "load_field68",
                                    "jmp40bdf0"]})

    def test_tail40bdf0_415338(self):
        # slice 531: 40bdf0 tail cluster + 415338/415380 kind checks
        tl = assets.node_tail_40bdf0
        self.assertEqual(tl(0x1000, 0x77, 0x99),
                         {"ret": 0x99, "dispose_arg": 0x1004,
                          "deref_arg": 0x77, "cleared_words": [0x66, 0x6A],
                          "steps": ["push_edx_save_ptr", "clear_word_orig66",
                                    "clear_word_orig6a",
                                    "call44e670_dispose", "call42f030_deref",
                                    "call40bf70_tail"]})
        bz = assets.node_busy_40be18
        self.assertEqual(bz(5, 0x12340000), {"ret": 0x12340001, "ax": 1})
        self.assertEqual(bz(0, 0)["ax"], 0)
        self.assertEqual(bz(0xFFFFFFFF, 0x12340000),
                         {"ret": 0x12340000, "ax": 0})
        hd = assets.node_head_40be28
        self.assertEqual(hd(0, 0xABC),
                         {"branch": "count_nonpos_ret16", "ret": 0x16,
                          "steps": ["call44e708", "test_jle"]})
        self.assertEqual(hd(3, 0xABC)["ret"], 0xABC)
        self.assertEqual(hd(0xFFFFFFFF, 0xABC)["branch"],
                         "count_nonpos_ret16")
        k56 = assets.node_kind56_415338
        self.assertEqual(k56(5, 0, 0),
                         {"branch": "kind56_ok_ret1", "ret": 1,
                          "steps": ["cmp_wordcc_5", "cmp_wordcc_6",
                                    "call418ccc_3e9", "call418ccc_0f"]})
        self.assertEqual(k56(7, 0, 0)["branch"], "kind_not56_ret0")
        self.assertEqual(k56(6, 1, 0)["branch"], "fail_3e9_nonzero")
        self.assertEqual(k56(5, 0, 2)["branch"], "fail_0f_nonzero")
        self.assertEqual(k56(0x10005, 0, 0)["branch"], "kind56_ok_ret1")
        k11 = assets.node_kind11_415380
        self.assertEqual(k11(0xB, 0, 0)["branch"], "kind11_ok_ret1")
        self.assertEqual(k11(0xB, 1, 0)["branch"], "fail_e6le_nonzero")
        self.assertEqual(k11(0xC, 0, 0)["branch"], "kind_not11_ret0")
        self.assertEqual(k11(0xB, 0, 3)["branch"], "fail_3e9_nonzero")
        self.assertEqual(assets.node_field4_tail_415330(0x44, 0x99),
                         {"ret": 0x99, "arg_field4": 0x44,
                          "steps": ["load_field4", "jmp446880"]})

    def test_notifygate_42f030(self):
        # slice 532: notify gate + charge word + wake head/gate2 + getters
        ng = assets.notify_gate_42f030
        self.assertEqual(ng(1, 0x77, 0x55, 0x77, 0x99),
                         {"branch": "match_notify_ret", "ret": 0x99,
                          "steps": ["cmp_glob4661f0_1", "load_edx",
                                    "cmp_arg_edx", "call4482b4_18",
                                    "call447e64"],
                          "edx": 0x77, "notify_arg": 0x55})
        z = ng(0, 0x77, 0, 0x1234, 0x99)
        self.assertEqual((z["branch"], z["ret"], z["edx"]),
                         ("glob460c9c_zero_ret", 0x1234, 0))
        self.assertEqual(ng(1, 0x77, 0x55, 0x78, 0x99)["branch"],
                         "arg_mismatch_ret")
        self.assertEqual(ng(1, 0x77, 0x55, 0x78, 0x99)["ret"], 0x78)
        cw = assets.charge_word_42f06c
        self.assertEqual(cw(2)["branch"], "word_lt3_ret0")
        self.assertEqual(cw(2)["ret"], 0)
        self.assertEqual(cw(3),
                         {"branch": "word_eq3_call44986c_ret1", "ret": 1,
                          "steps": ["cmp_word_3", "cmp_word_3_jbe",
                                    "call44986c_ee"],
                          "call_args": {"eax": 0xEE, "edx": 0x2C,
                                        "ebx": 0x4662B0}})
        self.assertEqual(cw(4)["call_args"], {"eax": 0x3AA4})
        self.assertEqual(cw(4)["ret"], 1)
        self.assertEqual(cw(9)["branch"], "word_other_ret0")
        wh = assets.node_wake_head_40bf70
        self.assertEqual(wh(1)["branch"],
                         "e6le_nonzero_clear_notify_jmp40c7de")
        self.assertEqual(wh(1)["cleared_words"], [0x66, 0x6A])
        self.assertEqual(wh(0), {"branch": "e6le_zero_loop40bfc5",
                                  "steps": ["dispose_sub_c0",
                                            "call40ee98",
                                            "call415258_objfield",
                                            "test_dx_word"],
                                  "cleared_words": []})
        g2 = assets.node_wake_gate2_40bf70
        self.assertEqual(g2(1, 0)["branch"], "sub4_nonzero_proceed40c021")
        self.assertEqual(g2(0, 0)["branch"], "subc0_zero_exit40c7de")
        self.assertEqual(g2(0, 5)["branch"], "subc0_nonzero_proceed40c021")
        self.assertEqual(assets.node_deref_aa_word_446898(0x12345678, 0x99,
                                                         0),
                         {"ret": 0x12340099, "ax": 0x99,
                          "ptr": 0x12345678})
        self.assertEqual(assets.node_field7e_4468a4(0xAB), {"ret": 0xAB})
        self.assertEqual(assets.node_word18_4468cc(0x77, 0x12340000),
                         {"ret": 0x12340077, "ax": 0x77})

    def test_wakedispatch_40bf70(self):
        # slice 533: wake dispatch head + case index table + case5 head
        wd = assets.node_wake_dispatch_40bf70
        self.assertEqual(wd(0x1AB, 0xFFFFFFFF, 0),
                         {"branch": "init_done_dispatch",
                          "steps": ["call4188f0", "cmp_field_d4_ff",
                                    "store_d4_al", "call4188f8",
                                    "cmp_word_edi4", "call40c878",
                                    "call40e4d4", "set_local1"],
                          "store_d4": 0xAB, "saved_byte": 0xAB})
        sk = wd(0x1AB, 5, 9)
        self.assertEqual((sk["branch"], sk["store_d4"], sk["saved_byte"]),
                         ("skip_init_dispatch", None, 0xAB))
        self.assertEqual(len(sk["steps"]), 4)
        wc = assets.node_wake_case_40bf70
        self.assertEqual(wc(1), {"branch": "case_table_jump", "index": 0,
                                  "target": 0x40C132})
        self.assertEqual(wc(6)["target"], 0x40C08E)
        self.assertEqual(wc(20)["target"], 0x40C0D3)
        self.assertEqual(wc(21)["target"], 0x40C608)
        self.assertEqual(wc(0)["branch"], "case_gt13_jmp40c608")
        self.assertEqual(wc(4)["target"], 0x40C608)
        self.assertEqual(len(assets.WAKE_CASE_TABLE_40BF20), 20)
        c5 = assets.node_wake_case5_40c08e
        full = c5(0, 0, 7)
        self.assertEqual(full["branch"], "call40c904_jmp40c601")
        self.assertEqual((full["ebx_saved_byte"], len(full["copies"])),
                         (7, 4))
        self.assertEqual(full["steps"],
                         ["cmp_word_edi4", "set_word_4c_1",
                          "copy_field_4e", "call40f7d0_copy",
                          "copy_field_5c", "cmp_word_edi6", "call40c904"])
        self.assertEqual(c5(9, 3, 7),
                         {"branch": "word6_nonzero_jmp40c601",
                          "steps": ["cmp_word_edi4", "cmp_word_edi6"],
                          "copies": []})

    def test_wakecases_40c132(self):
        # slice 534: wake cases 0/1/2 (98-family) + case19 trailer (scout-fed, lead-verified)
        c0 = assets.node_wake_case0_40c132
        self.assertEqual(c0(0, 0),
                         {"steps": ["cmp_word_edi4_zero", "store_98_cx0",
                                    "store_9c_cx0", "call40ca5c",
                                    "cmp_word_edi6_zero", "call_secondary",
                                    "set_cont_local_40c958", "jmp40c608"],
                          "store_98": 0, "store_9c": 0,
                          "secondary_call": 0x40CC1C,
                          "exit_cont_local": 0x40C958,
                          "exit_target": 0x40C608})
        sk = c0(9, 9)
        self.assertEqual((sk["store_98"], sk["store_9c"],
                          sk["secondary_call"]), (None, None, None))
        c1 = assets.node_wake_case1_40c176(0, 0)
        self.assertEqual((c1["store_98"], c1["store_9c"],
                          c1["secondary_call"]), (1, 0, 0x40CC1C))
        c2 = assets.node_wake_case2_40c1bc(0, 0)
        self.assertEqual((c2["store_98"], c2["store_9c"],
                          c2["secondary_call"]), (0, 1, 0x40CB30))
        c19 = assets.node_wake_case19_40c0d3
        f19 = c19(0, 0)
        self.assertEqual((f19["secondary_call"], f19["trailer_edx"],
                          len(f19["copies"])), (0x40C904, None, 4))
        self.assertEqual(c19(9, 3),
                         {"steps": ["cmp_word_edi4_zero",
                                    "cmp_word_edi6_zero",
                                    "set_cont_local_40c958",
                                    "cmp_word_edi6_retest",
                                    "call414e0c_edx0a", "jmp40c608"],
                          "copies": [], "secondary_call": 0x414E0C,
                          "trailer_edx": 0xA, "exit_cont_local": 0x40C958,
                          "exit_target": 0x40C608})
        self.assertEqual(c19(0, 3)["secondary_call"], 0x414E0C)

    def test_wakehelpers_40c878(self):
        # slice 535: wake init 40c878 + chain 40e4d4 + event 40c904 (scout-fed, lead-verified)
        init = assets.wake_init_40c878(0x1000, 0x1AB)
        self.assertEqual((init["ret"], init["store_d4"],
                          init["dispose_arg"]), (0xAB, 0xAB, 0x1018))
        self.assertEqual(init["steps"],
                         ["call44e670_sub18", "clear_word_5a",
                          "clear_dword_5c", "set_word_4c_1",
                          "clear_dword_56", "clear_word_94",
                          "call4188f0_deref", "clear_word_60",
                          "clear_word_72", "clear_dword_78",
                          "clear_dword_74", "and_eax_ff", "clear_dword_62",
                          "store_d4"])
        ch = assets.wake_chain_40e4d4
        self.assertEqual(ch(0x11, 0x22, 0x33, 11, 0x5000, 0x77),
                         {"branch": "count_gt10_ret", "ret": 11,
                          "steps": ["call44e708_count", "cmp_count_10_jg"]})
        self.assertEqual(ch(0x11, 0x22, 0x33, 10, 0, 0x77)["branch"],
                         "alloc_null_ret0")
        self.assertEqual(ch(0x11, 0x22, 0x33, 10, 0, 0x77)["ret"], 0)
        full = ch(0x11, 0x22, 0x33, 0xFFFFFFFF, 0x5000, 0x77)
        self.assertEqual(full["branch"], "chain_call40acf0_ret")
        self.assertEqual(full["ret"], 0x77)
        self.assertEqual(full["call_args"],
                         {"eax_deref": 0x5000, "edx": 0x11, "ecx": 0x22,
                          "pushed": 0x33})
        ev = assets.wake_event_40c904
        a5 = ev(0x1000, 0x2000, 0x99, 0xAAAA, 0xBBBB, 5, 0, 0)
        self.assertEqual((a5["branch"], a5["set_word6"], a5["ret"]),
                         ("ax5_set_word6", True, 5))
        dz = ev(0x1000, 0x2000, 0x99, 0xAAAA, 0xBBBB, 9, 0, 7)
        self.assertEqual((dz["branch"], dz["set_word6"]),
                         ("db98_zero_set_word6", True))
        ns = ev(0x1000, 0x2000, 0x99, 0xAAAA, 0xBBBB, 9, 3, 0)
        self.assertEqual((ns["branch"], ns["set_word6"]),
                         ("e098_zero_noset", False))
        self.assertEqual(ns["call_args"],
                         {"edx": 0x1052, "eax": 0x2004, "ecx": 0xAAAA,
                          "ebx": 0xBBBB})
        nz = ev(0x1000, 0x2000, 0x99, 0xAAAA, 0xBBBB, 9, 3, 7)
        self.assertEqual((nz["branch"], nz["set_word6"], nz["ret"]),
                         ("e098_nonzero_set_word6", True, 7))

    def test_wakecases4_40c202(self):
        # slice 536: wake case4 (stores+2 calls) + case8/9 call-pair
        c4 = assets.node_wake_case4_40c202
        full = c4(0, 0, 0x77, 0x11, 0x22)
        self.assertEqual(full["stores"],
                         {"field_5c": 3, "field_4e": 0x11,
                          "field_a8": 0x77})
        self.assertEqual(full["secondary_call"], 0x40CF1C)
        self.assertEqual(full["steps"],
                         ["cmp_word_edi4_zero", "load_ebx_edi8",
                          "set_field_5c_3", "call41ccac", "store_field_4e",
                          "store_field_a8", "call41c9b4", "call40f7d0_copy",
                          "cmp_word_edi6_zero", "call40cf1c", "jmp40c601"])
        sk = c4(9, 9, 0x77, 0x11, 0x22)
        self.assertEqual((sk["stores"], sk["secondary_call"]), ({}, None))
        self.assertEqual(assets.node_wake_case8_40c257(0, 0),
                         {"steps": ["cmp_word_edi4_zero", "call40ef74",
                                    "cmp_word_edi6_zero", "call_secondary",
                                    "jmp40c601"],
                          "secondary_call": 0x40EFD0,
                          "exit_target": 0x40C601})
        self.assertEqual(assets.node_wake_case9_40c288(0, 9)
                         ["secondary_call"], None)
        self.assertEqual(assets.node_wake_case9_40c288(0, 0)
                         ["secondary_call"], 0x40F20C)
        self.assertEqual(assets.node_wake_case8_40c257(9, 0)["steps"],
                         ["cmp_word_edi4_zero", "cmp_word_edi6_zero",
                          "call_secondary", "jmp40c601"])

    def test_wakecase6_40c2b9(self):
        # slice 537: wake case6 gate1 (416734) + gate2 (grid mask/pathcheck)
        g1 = assets.node_wake_case6_gate1_40c2b9
        self.assertEqual(g1(0),
                         {"branch": "field0_zero_set_event6_jmp40c608",
                          "set_word6": True,
                          "steps": ["load_field_esi0_save_local10",
                                    "call416734", "test_eax_jne",
                                    "set_event_word6_1", "jmp40c608"]})
        nz = g1(0x11)
        self.assertEqual((nz["branch"], nz["set_word6"]),
                         ("field0_nonzero_call40f698", False))
        g2 = assets.node_wake_case6_gate2_40c308
        self.assertEqual(g2(0x01, 0)["branch"],
                         "grid_nonzero_to_copychain40c324")
        self.assertEqual(g2(0x5F, 0)["branch"],
                         "grid_nonzero_to_copychain40c324")
        self.assertEqual(g2(0xA0, 0)["branch"],
                         "pathcheck_zero_to_copychain40c324")
        self.assertEqual(g2(0xA0, 3),
                         {"branch": "pathcheck_nonzero_to40c369",
                          "steps": ["call404d38", "test_al_5f",
                                    "call410fe0", "test_ax_jne"]})
        self.assertEqual(g2(0, 0x10000)["branch"],
                         "pathcheck_zero_to_copychain40c324")

    def test_wakecases13_40c3ab(self):
        # slice 538: wake case13/7/15 standard pair + case14 unconditional set
        self.assertEqual(assets.node_wake_case13_40c3ab(0, 0),
                         {"steps": ["cmp_word_edi4_zero", "call40d460",
                                    "cmp_word_edi6_zero", "call_secondary",
                                    "jmp40c601"],
                          "secondary_call": 0x40D4A8,
                          "exit_target": 0x40C601})
        self.assertEqual(assets.node_wake_case7_40c3f7(0, 0)
                         ["secondary_call"], 0x40D308)
        self.assertEqual(assets.node_wake_case15_40c428(0, 0)["steps"][1],
                         "call40d388")
        self.assertEqual(assets.node_wake_case15_40c428(0, 0)
                         ["secondary_call"], 0x40D3D0)
        c14 = assets.node_wake_case14_40c3dc
        self.assertEqual(c14(0), {"steps": ["cmp_word_edi4_zero",
                                             "call40d1ac",
                                             "set_event_word6_1",
                                             "jmp40c608"],
                                  "primary_call": 0x40D1AC,
                                  "set_word6": True,
                                  "exit_target": 0x40C608})
        self.assertEqual(c14(9), {"steps": ["cmp_word_edi4_zero",
                                             "set_event_word6_1",
                                             "jmp40c608"],
                                  "primary_call": None, "set_word6": True,
                                  "exit_target": 0x40C608})
        self.assertEqual(assets.node_wake_case7_40c3f7(9, 9)
                         ["secondary_call"], None)

    def test_wakecases11_40c459(self):
        # slice 539: wake case11 (dst-gate + chain) + case12 (ret-gated set) + case16
        c11 = assets.node_wake_case11_40c459
        full = c11(0, 0x77, 0x55, 0x1000)
        self.assertEqual(full["primary_args"],
                         {"edx": 0xF, "ebx": 0x77, "eax": 0x55, "ecx": 0,
                          "pushed": 0})
        self.assertEqual(full["chain_args"],
                         {"ecx": 0x40E834, "ebx": 3, "edx": 0x10C0,
                          "eax": 0x55})
        self.assertEqual((full["exit_cont_local"], full["exit_target"]),
                         (0x40CA20, 0x40C608))
        self.assertEqual(c11(9, 0x77, 0x55, 0x1000)["primary_args"], None)
        self.assertEqual(c11(9, 0x77, 0x55, 0x1000)["steps"],
                         ["cmp_word_esi6a_zero", "call40e4d4_chain"])
        c12 = assets.node_wake_case12_40c499
        z = c12(0, 0, 0x1000, 0xAB, 0)
        self.assertEqual((z["set_word6"], z["stores"],
                          z["secondary_call"]), (True,
                          {"word_4c": 1, "field_4e": 0xAB}, 0x40D738))
        self.assertEqual(z["primary_args"], {"ebx": 0x10B0, "edx": 0x1052})
        self.assertEqual(c12(0, 9, 0x1000, 0xAB, 7)["set_word6"], False)
        self.assertEqual(c12(9, 0, 0x1000, 0xAB, 0)["stores"], {})
        self.assertEqual(c12(9, 0, 0x1000, 0xAB, 0)["primary_args"], None)
        c16 = assets.node_wake_case16_40c4e8(0, 0, 0x77, 0x11, 0x22)
        self.assertEqual(c16["stores"], {"field_5c": 1, "field_4e": 0x11,
                                          "field_a8": 0x77})
        self.assertEqual(c16["secondary_call"], 0x40D0B4)

    def test_wakecase17_40c53d(self):
        # slice 540: wake case17 (a58 gate + kind0d + chain) + case18 + tail 40c608
        c17 = assets.node_wake_case17_40c53d
        self.assertEqual(c17(0, 0, 0, 0x55, 0x1000, 0x66),
                         {"branch": "a58_zero_set6_jmp40c608",
                          "set_word6": True,
                          "steps": ["call416a58_deref", "test_eax_jne",
                                    "set_event_word6_1", "jmp40c608"],
                          "kind0d_args": None, "chain_args": None,
                          "exit_cont_local": None,
                          "exit_target": 0x40C608})
        full = c17(5, 0, 0, 0x55, 0x1000, 0x66)
        self.assertEqual(full["branch"], "chain_exit40c608")
        self.assertEqual(full["kind0d_args"],
                         {"edx": 0xD, "ebx": 0x66, "eax": 0x55, "ecx": 0,
                          "pushed": 0})
        self.assertEqual(full["chain_args"],
                         {"ecx": 0x40E834, "ebx": 3, "edx": 0x10C0,
                          "eax": 0x55})
        self.assertIn("call40f7d0_copy_1b4", full["steps"])
        sk = c17(5, 3, 9, 0x55, 0x1000, 0x66)
        self.assertEqual(sk["kind0d_args"], None)
        self.assertNotIn("call40f7d0_copy_1b4", sk["steps"])
        self.assertEqual(assets.node_wake_case18_40c5d9(0, 0),
                         {"steps": ["cmp_word_edi4_zero", "call40d7a0",
                                    "cmp_word_edi6_zero", "call_secondary",
                                    "jmp40c601"],
                          "secondary_call": 0x40D8E4,
                          "exit_target": 0x40C601})
        tl = assets.node_wake_tail_40c608
        self.assertEqual(tl(0), {"branch": "word6_zero_exit40c65c",
                                  "steps": ["load_dx_word6",
                                            "set_word_edi4_1",
                                            "test_dx_je"],
                                  "cleared_words": [], "set_word4": True})
        self.assertEqual(tl(7)["cleared_words"], [0x66, 0x6A])
        self.assertEqual(tl(7)["steps"],
                         ["load_dx_word6", "set_word_edi4_1", "test_dx_jne",
                          "clear_word_66", "clear_word_6a", "call44e804",
                          "notify42f030", "call44e708_count"])

    def test_waketail2_40c63f(self):
        # slice 541: wake tail2 count gate + zero path 40c65c + scan 40c690
        t2 = assets.node_wake_tail2_40c63f
        self.assertEqual((t2(0, 0x1000, 0x99)["branch"], t2(0, 0x1000, 0x99)
                          ["ret"]), ("count_nonpos_exit40c7de", None))
        self.assertEqual(t2(0xFFFFFFFF, 0x1000, 0x99)["branch"],
                         "count_nonpos_exit40c7de")
        pos = t2(3, 0x1000, 0x99)
        self.assertEqual(pos["branch"], "count_pos_register_timer")
        self.assertEqual(pos["ret"], 0x99)
        self.assertEqual(pos["timer_args"],
                         {"edx": 0x40BF70, "ebx": 0x1000, "eax": 0})
        self.assertEqual(pos["steps"],
                         ["test_count_jle", "call443c5c_register",
                          "epilogue_ret"])
        wz = assets.node_wake_zero_40c65c
        self.assertEqual((wz(0, 7, 0)["branch"], wz(0, 7, 0)["local8"]),
                         ("subc0_zero_exit40c7de", None))
        self.assertEqual((wz(5, 0, 0)["branch"], wz(5, 0, 0)["local8"]),
                         ("localc_word_zero_skip_call40c7e8", 0))
        self.assertEqual(wz(5, 0x10000, 0)["local8"], 0)
        self.assertEqual(wz(5, 7, 0)["local8"], 1)
        self.assertEqual(wz(5, 7, 9)["local8"], 0)
        sc = assets.node_wake_scan_40c690
        self.assertEqual(sc([]), {"branch": "head_null_ret0", "ret": 0,
                                   "index": None,
                                   "steps": ["load_head_field8",
                                             "test_head_je_ret0"]})
        self.assertEqual(sc([2, 4, 9]),
                         {"branch": "found_kind4_ret1", "ret": 1,
                          "index": 1,
                          "steps": ["load_head_field8", "test_head_jne",
                                    "call40ad04_check4",
                                    "next_node_field4",
                                    "call40ad04_check4"]})
        ex = sc([1, 2])
        self.assertEqual((ex["branch"], ex["ret"], ex["index"]),
                         ("exhaust_ret0", 0, None))

    def test_waketick_40c6b9(self):
        # slice 542: tick gate 40c6b9 + tick delta loop 40c6eb + tail3 40c764
        tg = assets.node_wake_tick_gate_40c6b9
        self.assertEqual(tg(3, 0xFFFFFFFF, 0xAB),
                         {"branch": "init_local20_from_saved",
                          "steps": ["test_ax_jne_taken", "xor_eax_al_saved",
                                    "store_local20_saved",
                                    "cmp_fieldd4_ff_jne"],
                          "local20": 0xAB, "store_d4": 0xAB})
        self.assertEqual(tg(0, 5, 0xAB)["branch"], "tick_compare_40c6eb")
        self.assertEqual(tg(0, 5, 0xAB)["local20"], None)
        fall = tg(0, 0xFFFFFFFF, 0xAB)
        self.assertEqual((fall["branch"], fall["store_d4"]),
                         ("init_local20_from_saved", 0xAB))
        self.assertIn("fallthrough_40c6c9", fall["steps"])
        self.assertEqual(tg(3, 5, 0xAB)["store_d4"], None)
        td = assets.node_wake_tick_delta_40c6eb
        self.assertEqual(td(0x50, 0x10, [], 0),
                         {"branch": "below100_to40c764",
                          "steps": ["xor_eax_ecx", "mov_al_saved",
                                    "sub_edx_field_saved",
                                    "store_local20_field",
                                    "cmp_edx_64_jle", "cmp_eax_field_jle",
                                    "cmp_field_100_jl"],
                          "local20": 0x50, "unlinks": 0, "bl_end": None})
        self.assertEqual(td(0x150, 0x10, [], 0)["local20"], 0x50)
        self.assertEqual(td(0x150, 0x10, [], 0)["branch"],
                         "wrap_sub100_to40c764")
        lp = td(0x10, 0x90, [2, 2, 0], 5)
        self.assertEqual((lp["branch"], lp["unlinks"], lp["bl_end"],
                          lp["local20"]),
                         ("to40c764_after_loop", 2, 0x7E, 0x90))
        # R1 s542: signed edx<=0x64 must NOT add 0x100 (exact steps pin)
        self.assertEqual(lp["steps"],
                         ["xor_eax_ecx", "mov_al_saved",
                          "sub_edx_field_saved", "store_local20_field",
                          "cmp_edx_64_jle", "cmp_eax_field_jle",
                          "byte_sub_bl_saved_minus_fieldlow",
                          "loop_call44e708", "call44e5a4_unlink",
                          "loop_call44e708", "call44e5a4_unlink",
                          "loop_call44e708", "final_call44e708_subc0"])
        self.assertEqual(td(0x10, 0x90, [2], 0)["branch"],
                         "exit40c7de_after_loop")
        t3 = assets.node_wake_tail3_40c764
        self.assertEqual((t3(2, 9, 9, 0x1AB)["branch"],
                          t3(2, 9, 9, 0x1AB)["call434b9c"],
                          t3(2, 9, 9, 0x1AB)["cl_arg"]),
                         ("state2_call434b9c", True, 0xAB))
        self.assertEqual(t3(9, 0, 9, 0x33)["branch"],
                         "word80_zero_call434b9c")
        self.assertEqual((t3(9, 5, 0, 0x33)["branch"],
                          t3(9, 5, 0, 0x33)["call434b9c"]),
                         ("word80_nonzero_ax0_skip434b9c", False))
        self.assertEqual(t3(9, 5, 7, 0x33)["branch"],
                         "word80_nonzero_axnonzero_call434b9c")

    def test_waketail4_40c79f(self):
        # slice 543: wake tail4 sete/store + purge1 40c7e8 + purge loop 40c82c
        t4 = assets.node_wake_tail4_40c79f
        z = t4(0, 0x99, 0, 0x55, 0x1AB, 0x1000)
        self.assertEqual((z["branch"], z["ret"], z["store_d4"]),
                         ("local8_zero_exit", 0x99, None))
        self.assertEqual(z["args418a2c"],
                         {"pushed_sete": 1, "cl": 0xAB, "ebx": 0x10C0,
                          "ecx": 0})
        nz = t4(7, 0x99, 3, 0x55, 0x33, 0x1000)
        self.assertEqual((nz["branch"], nz["ret"], nz["store_d4"],
                          nz["args418a2c"]["pushed_sete"]),
                         ("local8_nonzero_store_tick", 0x56, 0x56, 0))
        p1 = assets.wake_purge1_40c7e8
        self.assertEqual(p1(0, 9, 1)["ret"], 0)
        self.assertEqual(p1(5, 1, 1)["branch"], "headcount_le1_ret0")
        self.assertEqual(p1(5, 2, 9)["branch"], "type_ne1_ret0")
        ok1 = p1(5, 2, 1)
        self.assertEqual((ok1["branch"], ok1["ret"]), ("unlink_ret1", 1))
        self.assertEqual(ok1["steps"],
                         ["call44e708_count", "test_eax_je",
                          "load_head_deref", "call44e708", "cmp_eax_1_jle",
                          "call40ad04_type", "cmp_eax_1_jne",
                          "call44e5a4_unlink", "mov_eax_1"])
        lp = assets.wake_purge_loop_40c82c
        e = lp(2, [5, 5, 5])
        self.assertEqual((e["branch"], e["ret"], e["unlinks"], e["cl_end"]),
                         ("cl_zero_exit", 5, 2, 0))
        neg = lp(3, [0xFFFFFFFF])
        self.assertEqual((neg["branch"], neg["ret"], neg["unlinks"]),
                         ("count_nonpos_exit", 0xFFFFFFFF, 0))
        self.assertEqual(lp(1, [4, 0])["unlinks"], 1)
        # R1 s543: cl test is UNSIGNED jbe — dl=0x80 must NOT exit early
        hi = lp(0x80, [5, 0])
        self.assertEqual((hi["branch"], hi["ret"], hi["unlinks"],
                          hi["cl_end"]),
                         ("count_nonpos_exit", 0, 1, 127))

    def test_wakecase6copy_40c324(self):
        # slice 544: wake case6 copychain + kind1c gate + chain exit
        cp = assets.node_wake_case6_copy_40c324
        full = cp(0, 0, 0x1000, 0x77, 0x66, 0x2000)
        self.assertEqual(full["branch"], "kind1c_taken_chain")
        self.assertEqual(full["steps"],
                         ["push_local24", "compute_sum1b4",
                          "call40fd70_mask5f", "test_ax_jne",
                          "call40f7d0_copy_src1b4",
                          "call40f7d0_copy_to_local28",
                          "cmp_word_esi6a_zero", "call434900_kind1c",
                          "call40e4d4_chain"])
        self.assertEqual(full["kind1c_args"],
                         {"edx": 0x1C, "ebx": 0x66, "eax": 0x1000,
                          "ecx": 0, "pushed": 0})
        self.assertEqual(full["fd70_args"],
                         {"ecx": 0x5F, "edx": 2, "ebx": 0x11B4,
                          "eax": 0x77})
        self.assertEqual(full["chain_args"],
                         {"ecx": 0x40E834, "ebx": 3, "edx": 0x20C0,
                          "eax": 0x1000})
        self.assertEqual((full["exit_cont_local"], full["exit_target"]),
                         (0x40CA20, 0x40C608))
        sk = cp(7, 9, 0x1000, 0x77, 0x66, 0x2000)
        self.assertEqual((sk["branch"], sk["kind1c_args"]),
                         ("kind1c_skipped_chain", None))
        self.assertNotIn("call40f7d0_copy_src1b4", sk["steps"])
        self.assertIn("call40f7d0_copy_to_local28", sk["steps"])
        self.assertEqual(cp(0x10000, 0, 0x1000, 0x77, 0x66, 0x2000)
                         ["kind1c_args"]["edx"], 0x1C)

    def test_typeword_40ad04(self):
        # slice 545: type word zx + excluded set + 418a2c head gate
        self.assertEqual(assets.node_type_word_40ad04(0x12345678),
                         {"ret": 0x5678, "ax": 0x5678})
        ex = assets.node_type_excluded_40ad10
        self.assertEqual(ex(6), {"branch": "word_6_ret0", "ret": 0,
                                  "steps": ["load_word_dx", "cmp_word_6"]})
        self.assertEqual(ex(0xE)["branch"], "word_e_ret0")
        self.assertEqual(ex(0x17)["branch"], "word_17_ret0")
        self.assertEqual(ex(0x18)["ret"], 0)
        self.assertEqual((ex(5)["branch"], ex(5)["ret"], len(ex(5)
                                                          ["steps"])),
                         ("other_ret1", 1, 5))
        self.assertEqual(ex(0x10006)["branch"], "word_6_ret0")
        hd = assets.node_a2c_head_418a2c
        self.assertEqual(hd(0, 0x10, 0x10, 7)["branch"], "e6le_far418c2d")
        self.assertEqual(hd(0xFFFFFFFF, 0x10, 0x10, 7)["branch"],
                         "e6le_far418c2d")
        self.assertEqual(hd(5, 0x10, 0x10, 0)["branch"],
                         "a58gate_zero_418ace")
        self.assertEqual(hd(5, 0x10, 0x10, 7)["branch"],
                         "a58gate_nonzero_continue418ab6")
        un = hd(5, 0x10, 0x90, 7)
        self.assertEqual((un["branch"], un["local_cl"],
                          un["local_byte180"]),
                         ("locals_unequal_418ad9", 0x110, 0x90))
        self.assertIn("add_local8_100", un["steps"])
        self.assertNotIn("add_ecx_100", un["steps"])
        un2 = hd(5, 0x90, 0x10, 7)
        self.assertEqual((un2["local_cl"], un2["local_byte180"]),
                         (0x90, 0x110))
        self.assertIn("add_ecx_100", un2["steps"])
        bnd = hd(5, 100, 0, 7)
        self.assertNotIn("add_ecx_100", bnd["steps"])
        self.assertEqual(bnd["branch"], "locals_unequal_418ad9")

    def test_a2ctail_418ab6(self):
        # slice 546: 418a2c tailA dispose gate + join compare + consume head
        ta = assets.node_a2c_tail_a_418ab6
        self.assertEqual(ta(0), {"branch": "a58_zero_skip186",
                                  "steps": ["call40be48_field68",
                                            "test_ax_je", "dispose144"],
                                  "disposed_offsets": [0x144]})
        self.assertEqual(ta(3)["disposed_offsets"], [0x186, 0x144])
        jn = assets.node_a2c_join_418ad9
        self.assertEqual((jn(5, 10, 2, 5, 5)["branch"], jn(5, 10, 2, 5, 5)
                          ["delta"]), ("ecx_le_local_418c36", None))
        self.assertEqual(jn(0xFFFFFFFF, 0, 2, 5, 5)["branch"],
                         "ecx_le_local_418c36")
        nz = jn(100, 10, 2, 5, 5)
        self.assertEqual((nz["branch"], nz["delta"]),
                         ("sub144_nonzero_418b36", 90))
        self.assertEqual(jn(100, 10, 0, 0, 5)["branch"],
                         "gate434_zero_418c2d")
        self.assertEqual(jn(100, 10, 0, 5, 0)["branch"], "a58_zero_418c2d")
        fin = jn(100, 10, 0, 5, 5)
        self.assertEqual((fin["branch"], fin["delta"]),
                         ("dispose186_418c2d", 90))
        cs = assets.node_a2c_consume_418b36
        self.assertEqual((cs(3, 0xAB)["branch"], cs(3, 0xAB)
                          ["store_byte180"]), ("delta_lt4_418b68", None))
        self.assertEqual((cs(4, 0x1AB)["branch"], cs(4, 0x1AB)
                          ["store_byte180"]),
                         ("delta_ge4_store_call418bfb", 0xAB))
        self.assertEqual(cs(0xFFFFFFFF, 0xAB)["branch"], "delta_lt4_418b68")

    def test_a2cloop_418b68(self):
        # slice 547: 418a2c loop gate/body + afterloop inc-store + final register
        lp = assets.node_a2c_loop_418b68
        self.assertEqual(lp(10, 10, [5]),
                         {"branch": "ecx_ge_localc_skip_loop_418ba9",
                          "steps": ["call40f698_sum", "cmp_ecx_localc_jl",
                                    "jmp418ba9"],
                          "ecx_end": 10, "iterations": 0})
        self.assertEqual((lp(8, 10, [0])["branch"], lp(8, 10, [0])
                          ["ecx_end"], lp(8, 10, [0])["iterations"]),
                         ("count_zero_418ba9", 8, 0))
        # R1 s547: initial compare is SIGNED (-1 < 10 enters loop)
        self.assertEqual(lp(0xFFFFFFFF, 10, [0])["branch"],
                         "count_zero_418ba9")
        self.assertEqual(lp(0xFFFFFFFF, 10, [0])["ecx_end"], 0xFFFFFFFF)
        rch = lp(8, 10, [5, 5, 5])
        self.assertEqual((rch["branch"], rch["iterations"], rch["ecx_end"]),
                         ("ecx_reached_localc_418ba9", 2, 10))
        self.assertEqual((lp(8, 10, [5, 0])["branch"], lp(8, 10, [5, 0])
                          ["ecx_end"], lp(8, 10, [5, 0])["iterations"]),
                         ("count_zero_418ba9", 9, 1))
        al = assets.node_a2c_afterloop_418ba9
        self.assertEqual(al(3, 5, 0xAB)["branch"],
                         "count_nonzero_dispose144_418bfb")
        self.assertEqual(al(0, 0, 0xAB)["branch"],
                         "a58_zero_dispose144_418bfb")
        inc = al(0, 5, 0xAB)
        self.assertEqual((inc["branch"], inc["store_byte180"],
                          inc["ret8"]), ("store_inc_byte180_ret8", 0xAC,
                                          True))
        self.assertEqual(inc["disposed"], [0x144])
        fn = assets.node_a2c_final_418bfb
        self.assertEqual(fn(0, 0x77, 0x99),
                         {"branch": "count_zero_store182_ret8",
                          "steps": ["call44e830_sub144",
                                    "store_field182_stack28",
                                    "call44e708_sub144", "test_eax_je"],
                          "store_182": 0x77, "ret": 0})
        nz = fn(2, 0x77, 0x99)
        self.assertEqual((nz["branch"], nz["ret"], nz["store_182"]),
                         ("count_nonzero_register443c5c", 0x99, 0x77))
        self.assertEqual(nz["timer_args"], {"edx": 0x4195DC, "eax": 0})

    def test_a2carm36_418c36(self):
        # slice 548: 418a2c arm36 zero/sum/delta exits + unlink loop
        arm = assets.node_a2c_arm36_418c36
        self.assertEqual(arm(10, 100, 0xAB, 0, 5, []),
                         {"branch": "count144_zero_store_origcl_418bfb",
                          "steps": ["call44e708_sub144_first",
                                    "test_eax_jne",
                                    "store_byte180_origcl"],
                          "store_byte180": 0xAB, "disposed144": False,
                          "unlinks": 0})
        lt = arm(10, 100, 0xAB, 2, 5, [])
        self.assertEqual((lt["branch"], lt["store_byte180"],
                          lt["disposed144"]),
                         ("sum_lt_local_dispose_dec_418bfb", 0xAA, True))
        ge = arm(10, 100, 0xAB, 2, 95, [])
        self.assertEqual((ge["branch"], ge["store_byte180"], ge["delta2"]),
                         ("delta_ge4_dispose_store_call_418bfb", 100, 90))
        lp = arm(98, 100, 0xAB, 2, 5, [5, 1])
        self.assertEqual((lp["branch"], lp["unlinks"], lp["delta2"],
                          lp["store_byte180"]),
                         ("loop_done_418bfb", 1, 2, None))
        self.assertEqual(arm(0xFFFFFFF0, 10, 0xAB, 2, 5, [])["branch"],
                         "sum_lt_local_dispose_dec_418bfb")
        self.assertEqual(arm(98, 100, 0xAB, 2, 5, [1])["unlinks"], 0)
        # R1 s548: delta2==4 takes ge4 path; res3==delta2 exits loop
        self.assertEqual(arm(96, 100, 0xAB, 2, 10, [])["branch"],
                         "delta_ge4_dispose_store_call_418bfb")
        self.assertEqual(arm(96, 100, 0xAB, 2, 10, [])["delta2"], 4)
        self.assertEqual((arm(98, 100, 0xAB, 2, 5, [2])["branch"],
                          arm(98, 100, 0xAB, 2, 5, [2])["unlinks"]),
                         ("loop_done_418bfb", 0))

    def test_kindpacket_434900(self):
        # slice 549: kind packet gate 434900 + kind set + 41890c head gates
        pk = assets.kind_packet_gate_434900
        s2 = pk(0x11C, 2, 0xA1, 0xA2, 0xA3, 0xB0)
        self.assertEqual((s2["branch"], s2["call44c900"]),
                         ("state2_skip_packet", False))
        self.assertEqual(s2["packet"],
                         {"byte0": 0x11, "dword2": 0xB0, "word6": 0x1C,
                          "dword8": 0xA1, "dwordc": 0xA2,
                          "dword10": 0xA3})
        ne = pk(0x1C, 3, 0xA1, 0xA2, 0xA3, 0xB0)
        self.assertEqual((ne["branch"], ne["call44c900"], ne["packet_args"]),
                         ("state_ne2_packet44c900", True,
                          {"ebx": 1, "edx": 0x14}))
        kg = assets.kind_set_gate_43499e
        for k in (0xC, 0x1B, 0x14, 0x1F):
            self.assertEqual((kg(k)["branch"], kg(k)["ebx_arg"]),
                             ("kind_in_set_4349b2", 0x64))
        self.assertEqual(kg(0xD)["branch"], "kind_other_fallthrough")
        self.assertEqual(kg(0x10C)["branch"], "kind_in_set_4349b2")
        hd = assets.node_41890c_head_41890c
        self.assertEqual(hd(0, 5, 99, [])["branch"], "gate434_zero_4189b0")
        self.assertEqual(hd(5, 0, 99, [])["branch"], "a58_zero_4189b0")
        self.assertEqual(hd(5, 5, 30, [])["branch"], "count_le_1e_418965")
        lp = hd(5, 5, 31, [11, 5])
        self.assertEqual((lp["branch"], lp["unlinks"]),
                         ("loop_count_le_a_418965", 1))
        self.assertEqual(hd(5, 5, 0xFFFFFFFF, [])["branch"],
                         "count_le_1e_418965")

    def test_scan418965(self):
        # slice 550: 41890c scan found/miss + 4189b8 gate + byte scan 4189e0
        sc = assets.node_41890c_scan_418965
        self.assertEqual(sc([(1, 0xA0), (7, 0xB0)], 7, 0x99, 0x55),
                         {"branch": "found_call40f698", "index": 1,
                          "steps": ["load_head_18e", "test_head_jne",
                                    "cmp_byte_bl_data0",
                                    "next_node_field4",
                                    "cmp_byte_bl_data0",
                                    "call40f698_found"],
                          "ret": 0x99})
        miss = sc([(1, 0xA0), (2, 0xB0)], 7, 0x99, 0x55)
        self.assertEqual((miss["branch"], miss["ret"], miss["index"]),
                         ("miss_insert44e310", 0x55, None))
        self.assertEqual(miss["steps"][-2:],
                         ["call40f698_miss", "call44e310_insert186"])
        self.assertEqual(sc([], 7, 0x99, 0x55)["steps"][1],
                         "test_head_je_miss")
        gt = assets.node_4189b8_gate_4189b8
        self.assertEqual((gt(0, 5)["branch"], gt(0, 5)["disposed186"]),
                         ("gate434_zero_exit", False))
        self.assertEqual(gt(5, 0)["branch"], "a58_zero_exit")
        self.assertEqual((gt(5, 5)["branch"], gt(5, 5)["disposed186"]),
                         ("dispose186_exit", True))
        sb = assets.node_scan_byte_4189e0
        self.assertEqual(sb([(9, 0xA0), (7, 0xB0)], 7)["ret"], 0xB2)
        self.assertEqual(sb([(9, 0xA0), (7, 0xB0)], 7)["index"], 1)
        self.assertEqual((sb([], 7)["branch"], sb([], 7)["ret"]),
                         ("miss_ret0", 0))
        self.assertEqual(sb([(1, 0xA0)], 7)["steps"][-1],
                         "next_node_field4")

    def test_kindsubmit_4349c7(self):
        # slice 551: kind submit 4349c7 + post packet 4349d4 + 418e08 dispatch
        ks = assets.kind_submit_4349c7
        self.assertEqual(ks(True, 0x99),
                         {"steps": ["load_ebx_kindmode", "lea_edx_packet",
                                    "call418db8_submit", "epilogue_ret4"],
                          "ebx_arg": 0x64, "ret": 0x99})
        self.assertEqual(ks(False, 0x99)["ebx_arg"], 0)
        pp = assets.kind_post_packet_4349d4(0x77)
        self.assertEqual((pp["copy_len"], pp["packet_args"], pp["ret"]),
                         (0x1E, {"edx": 0x20, "ebx": 1}, 0x77))
        self.assertEqual(pp["steps"],
                         ["build_packet2_byte1a", "rep_movsd_7",
                          "rep_movsb_2", "call44c900_packet"])
        dp = assets.node_418e08_dispatch_418e08
        eq4 = dp(4, 0x1111, 0xFFFF, 0xFFFF, 0x22, 0x55, 0x66)
        self.assertEqual((eq4["branch"], eq4["word4_new"],
                          eq4["word6_new"]),
                         ("word_eq4_table_adds", 0x1110, 0x21))
        e6 = dp(6, 0, 0, 0, 0, 0x55, 0x66)
        self.assertEqual((e6["branch"], e6["ebx_arg"], e6["edx_arg"]),
                         ("word_eq6_call403ce0_40f680", 0x55, 0x66))
        self.assertEqual(dp(0xE, 0, 0, 0, 0, 0, 0)["branch"],
                         "word_eq14_call40f680")
        self.assertEqual(dp(5, 0, 0, 0, 0, 0, 0)["branch"],
                         "word_lt6_ne4_exit")
        self.assertEqual(dp(7, 0, 0, 0, 0, 0, 0)["branch"], "word_gt_exit")
        self.assertEqual(dp(0x10006, 0, 0, 0, 0, 0x55, 0x66)["branch"],
                         "word_eq6_call403ce0_40f680")

    def test_submit418db8(self):
        # slice 552: submit 418db8 tick stamp + head174 fallback + find-key 403ce0
        sb = assets.node_submit_418db8
        z = sb(0x1000, 0, 999, 0x77)
        self.assertEqual((z["store_19a"], z["ret"], z["insert_args"]),
                         (None, 0x77, {"ebx": 0xE, "eax": 0x116C}))
        self.assertEqual(z["timer_args"],
                         {"edx": 0x4195DC, "ebx": 0x1000, "eax": 0})
        self.assertEqual(sb(0x1000, 100, 1000, 0x77)["store_19a"], 1100)
        self.assertEqual(sb(0x1000, 0, 999, 0x77)["steps"],
                         ["save_obj_ecx", "test_ebx_mode_je",
                          "call44e310_insert16c", "call443c5c_register"])
        hd = assets.node_head174_418dec
        self.assertEqual((hd(5, 0, 0xAB)["branch"], hd(5, 0, 0xAB)["ret"]),
                         ("field174_nonzero_deref", 0xAB))
        self.assertEqual((hd(0, 0, 0xAB)["branch"], hd(0, 0, 0xAB)["ret"]),
                         ("both_zero_ret0", 0))
        self.assertEqual(hd(0, 9, 0xAB)["branch"],
                         "field14c_fallback_deref")
        fk = assets.node_find_key_403ce0
        self.assertEqual(fk([], 2, 0x99)["branch"], "head_null_ret0")
        fnd = fk([1, 2], 2, 0x99)
        self.assertEqual((fnd["branch"], fnd["index"], fnd["ret"]),
                         ("found_call40f7d0", 1, 0x99))
        self.assertEqual(fnd["steps"][-1], "call40f7d0_found")
        self.assertEqual((fk([1], 9, 0x99)["branch"], fk([1], 9, 0x99)
                          ["ret"]), ("exhaust_ret0", 0))
        # R1 s552: key compare is DWORD (0x10002 must miss chain [2])
        self.assertEqual(fk([2], 0x10002, 0x99)["branch"], "exhaust_ret0")
        self.assertEqual(fk([2], 0x10002, 0x99)["ret"], 0)

    def test_caller403d08(self):
        # slice 553: caller 403d08 walk + alloc14 403d54 + alloc20 head 403da0
        cl = assets.node_caller403d08
        self.assertEqual((cl(3, 9, [7], 7, 0x99)["branch"], cl(3, 9, [7], 7,
                          0x99)["ret"]), ("count_ne2_ret0", 0))
        self.assertEqual(cl(2, 0, [7], 7, 0x99)["branch"],
                         "find403ce0_zero_ret0")
        self.assertEqual(cl(2, 9, [], 7, 0x99)["branch"], "head_null_ret0")
        mm = cl(2, 9, [5, 7], 7, 0x99)
        self.assertEqual((mm["branch"], mm["ret"], mm["index"]),
                         ("walk_mismatch_call40f698", 0x99, 0))
        self.assertEqual(cl(2, 9, [7, 7], 7, 0x99)["branch"],
                         "walk_exhaust_ret0")
        a14 = assets.node_alloc14_403d54
        fail = a14(0, 1, 2, 3, 4, 5, 0xAB)
        self.assertEqual((fail["branch"], fail["ret"], fail["stores"]),
                         ("alloc_fail_error_ret0", 0, None))
        self.assertEqual(fail["error_args"],
                         {"pushed1": 0x2710, "pushed2_glob463918": 0xAB})
        ok = a14(0x5000, 1, 2, 3, 4, 5, 0xAB)
        self.assertEqual(ok["stores"], {0: 1, 4: 2, 8: 4, 12: 3, 16: 5})
        self.assertEqual(ok["ret"], 0x5000)
        a20 = assets.node_alloc20_head_403da0
        self.assertEqual((a20(0)["branch"], a20(0)["ret"]),
                         ("alloc_null_403dcc", 0))
        self.assertEqual((a20(0x5000)["branch"], a20(0x5000)["ret"]),
                         ("alloc_ok_copy_head", 0x5000))

    def test_alloc20copy_403da0(self):
        # slice 554: alloc20 full copy + copy8 40f698 + point-eq + vec getters
        af = assets.node_alloc20_full_403da0
        self.assertEqual(af(0), {"branch": "alloc_null_ret0",
                                  "steps": ["call44dc20_size14",
                                            "test_eax_je"],
                                  "copied_bytes": 0, "ret": 0})
        ok = af(0x5000)
        self.assertEqual((ok["branch"], ok["copied_bytes"], ok["ret"]),
                         ("alloc_ok_copied20_retalloc", 20, 0x5000))
        self.assertEqual(ok["steps"],
                         ["call44dc20_size14", "test_eax_je",
                          "rep_movsd_5", "rep_movsb_0", "mov_eax_alloc"])
        c8 = assets.node_copy8_40f698(0x1000, 0xAA, 0xBB)
        self.assertEqual((c8["copied_bytes"], c8["dst_dwords"], c8["ret"]),
                         (8, [0xAA, 0xBB], 0x1000))
        pe = assets.node_point_eq_40f6c0
        self.assertEqual(pe(1, 2, 1, 2)["ret"], 1)
        self.assertEqual(pe(1, 2, 9, 2)["branch"], "word4_mismatch_ret0")
        self.assertEqual(pe(1, 2, 1, 9)["branch"], "word6_mismatch_ret0")
        self.assertEqual(pe(1, 2, 1, 9)["ret"], 0)
        self.assertEqual(pe(0x10001, 2, 1, 2)["ret"], 1)
        self.assertEqual(assets.node_vec_word1c_403dd0(0x99, 0x12340000),
                         {"ret": 0x12340099, "ax": 0x99})
        self.assertEqual(assets.node_const_46391c_403dd8(),
                         {"ret": 0x46391C})
        self.assertEqual(assets.node_add26_403de0(0x1000), {"ret": 0x1026})

    def test_findchain_403de4(self):
        # slice 555: find-chain 403de4 + double-deref + word22 gate + dist2 recheck
        fc = assets.node_find_chain_403de4
        self.assertEqual(fc([], 7, 0x99)["branch"], "head_null_ret0")
        fnd = fc([5, 7], 7, 0x99)
        self.assertEqual((fnd["branch"], fnd["index"], fnd["ret"]),
                         ("found_call40f850", 1, 0x99))
        self.assertEqual(fc([5], 7, 0x99)["branch"], "exhaust_ret0")
        self.assertEqual(fc([0x10007], 7, 0x99)["branch"], "exhaust_ret0")
        self.assertEqual(fc([7], 0x100000007, 0x99)["branch"],
                         "found_call40f850")
        self.assertEqual(assets.node_double_deref_403e14(0xAB),
                         {"steps": ["load_field_c", "deref1", "deref2"],
                          "ret": 0xAB})
        wg = assets.node_word22_gate_403e20
        self.assertEqual((wg(5, 9, 5)["branch"], wg(5, 9, 5)["ret"]),
                         ("word22_nonzero_ret0", 0))
        self.assertEqual(wg(0, 0, 0)["branch"], "continue_403e47")
        self.assertEqual(wg(0, 9, 0)["branch"], "mask_zero_403e92")
        self.assertEqual(wg(0, 9, 5)["branch"], "continue_403e47")
        self.assertEqual(assets.dist2_recheck_40f850(),
                         {"matches_slice198": True,
                          "formula": "(zx a.x-zx b.x)^2+(zx a.y-zx b.y)^2 "
                                     "wrapped i32",
                          "zero_extend": True, "ret_signed": True})
        self.assertEqual(assets.point_words_dist2_40f850((0x10003, 0),
                                                         (0, 0)), 9)

    def test_word22tail_403e47(self):
        # slice 556: word22 tail 403e47 + magic bswap gate 403e98 + fnptr walk
        wt = assets.node_word22_tail_403e47
        self.assertEqual((wt(0, 0, 0, 0)["branch"], wt(0, 0, 0, 0)["ret"]),
                         ("field3e_zero_ret1", 1))
        self.assertEqual((wt(9, 0, 9, 9)["branch"], wt(9, 0, 9, 9)["ret"]),
                         ("field734_zero_ret0", 0))
        self.assertEqual((wt(0x16, 5, 5, 0x16)["branch"],
                          wt(0x16, 5, 5, 0x16)["ret"]),
                         ("lt17_cmp41cc10", 1))
        self.assertEqual(wt(0x16, 5, 5, 5)["ret"], 0)
        self.assertEqual((wt(0x17, 5, 5, 0x17)["branch"],
                          wt(0x17, 5, 5, 0x17)["ret"]),
                         ("ge17_cmp41cc90", 0))
        self.assertEqual(wt(0x20, 5, 0x20, 5)["ret"], 1)
        mg = assets.node_magic_gate_403e98
        self.assertEqual((mg(0, 0x99)["branch"], mg(0, 0x99)["ret"]),
                         ("input_zero_ret0", 0))
        hit = mg(0x5845, 0x99)
        self.assertEqual((hit["branch"], hit["ret"], hit["bswap16"]),
                         ("magic_match_call404ab0", 0x99, 0x4558))
        self.assertEqual(mg(0x4558, 0x99)["branch"], "magic_mismatch_ret0")
        self.assertEqual(mg(0x12345845, 0x99)["branch"],
                         "magic_match_call404ab0")
        wk = assets.node_walk_fnptr_403ed0
        self.assertEqual((wk(0x77, [])["branch"], wk(0x77, [])["ret"],
                          wk(0x77, [])["calls"]),
                         ("glob_null_ret_input", 0x77, 0))
        self.assertEqual((wk(0x77, [1, 2, 3])["ret"],
                          wk(0x77, [1, 2, 3])["calls"]), (3, 3))

    def test_epilogue_recheck_403e92(self):
        # slice 557: word22 epilogue census + type_dispatch 404ab0 recheck
        self.assertEqual(assets.word22_epilogue_recheck_403e92(),
                         {"matches": True,
                          "shared_epilogue_va": 0x403E92,
                          "entries": ["403e8d_mov_eax_1",
                                      "403e45_mask_zero_je"],
                          "ret_passthrough": True})
        self.assertEqual(assets.type_dispatch_recheck_404ab0(),
                         {"matches_slice394": True,
                          "al_gates": [0x41, 0x50],
                          "bswap_compare_head": [0x454C, 0x524D, 0x5745,
                                                 0x4558, 0x434F],
                          "wrap_callee": "44e91c_404aa0"})
        td = assets.type_dispatch_404ab0
        self.assertEqual(td(0x12345641),
                         {"branch": "call417294", "via": "al_gate",
                          "steps": ["call417294", "wrap44e91c_404aa0"]})
        self.assertEqual(td(0x50)["branch"], "call423f8c")
        self.assertEqual(td(0x4C45)["branch"], "call4137ac")
        self.assertEqual(td(0x5845)["branch"], "call403dd8")
        self.assertEqual(td(0x9999)["branch"], "null_ret0")

    def test_buf403f1c(self):
        # slice 558: buf head 403f1c word-a sum + alloc gate, tail stores
        hd = assets.node_buf_head_403f1c
        ok = hd(0x10000000, 0, 0x10, 0x20, 5, 0x00030000, 0x5000)
        self.assertEqual((ok["branch"], ok["word_a_new"], ok["store0"],
                          ok["alloc_size"]),
                         ("alloc_ok_store0", 0x65, 0x5000, 3))
        nul = hd(0x10000000, 0, 0x10, 0x20, 5, 0x00030000, 0)
        self.assertEqual((nul["branch"], nul["word_a_new"],
                          nul["store0"]),
                         ("alloc_null_clear_worda_ret0", 0, 0))
        self.assertEqual(nul["steps"][-1], "clear_word_a_ret0")
        self.assertEqual(hd(0, 0, 0, 0, 0, 0x80000000, 0x5000)
                         ["alloc_size"], -32768)
        tl = assets.node_buf_tail_403faf
        self.assertEqual(tl(0, 0x5000, 0x1234),
                         {"branch": "si_zero_store_alloc_ret1",
                          "steps": ["load_si_frame8", "test_si_je",
                                    "store_field4_alloc",
                                    "store_word8_zero", "mov_eax_1"],
                          "stores": {4: 0x5000, 8: 0}, "ret": 1})
        nz = tl(7, 0x5000, 0x1234)
        self.assertEqual((nz["branch"], nz["stores"], nz["ret"]),
                         ("si_nonzero_copy_grow_ret1", {4: 0x1234}, 1))
        # R1 s558: si test is WORD (0x10000 must take zero branch)
        self.assertEqual(tl(0x10000, 0x5000, 0x1234)["branch"],
                         "si_zero_store_alloc_ret1")

    def test_globalsinit_403fc4(self):
        # slice 559: globals word init 403fc4 computed word map
        gi = assets.node_globals_init_403fc4(0x10, 0x12340000)
        self.assertEqual(gi["edx_merged"], 0x12340010)
        self.assertEqual(gi["neg"], 0xEDCBFFF0)
        self.assertEqual(gi["words"][0x463954], 0x10)
        self.assertEqual(gi["words"][0x463932], 0xFFFF)
        self.assertEqual(gi["words"][0x463938], 0)
        self.assertEqual(gi["words"][0x463936], 0xFFF0)
        self.assertEqual(gi["words"][0x463930], 0xFFEF)
        self.assertEqual(gi["words"][0x46393C], 0xFFF1)
        self.assertEqual(gi["words"][0x46394E], 0x000F)
        self.assertEqual(gi["words"][0x46393E], 1)
        self.assertEqual(len(gi["words"]), 22)
        self.assertEqual(gi["seam"], "continues_past_40408e")
        z = assets.node_globals_init_403fc4(0, 0)
        self.assertEqual((z["words"][0x463936], z["words"][0x463930],
                          z["words"][0x46394E]), (0, 0xFFFF, 0xFFFF))

    def test_globalstail_40408e(self):
        # slice 560: globals tail 40408e + deref tail + submit wraps + fnptr gate
        gt = assets.node_globals_tail_40408e(0x10, 0x12340000)
        self.assertEqual(gt["words"], {0x463956: 0, 0x46395A: 0x0011})
        self.assertEqual(gt["ret"], 0x12340011)
        self.assertEqual(gt["steps"],
                         ["add_eax_ecx1", "store_463956_bx0",
                          "store_46395a_ax", "epilogue_ret"])
        self.assertEqual(assets.node_deref_tail_4040a4(0xAB, 0x99),
                         {"ret": 0x99, "arg_deref0": 0xAB,
                          "steps": ["load_deref0", "jmp44dc8c"]})
        self.assertEqual(assets.node_submit_wrap_4040ac(0x55, 0x77)["ret"],
                         0x77)
        self.assertEqual(assets.node_submit_wrap_4040ac(0x55, 0x77)
                         ["steps"],
                         ["store_byte1_arg", "call44add0",
                          "push_stack_args", "call4041a4_submit"])
        self.assertEqual(assets.node_submit_wrap2_4040f4(0x88)["ret"], 0x88)
        fg = assets.node_fnptr_gate_404138
        self.assertEqual((fg(0x10000, 0x99)["branch"], fg(0x10000, 0x99)
                          ["ret"]), ("fnptr_zero_ret_passthrough", 0x10000))
        self.assertEqual((fg(5, 0x99)["branch"], fg(5, 0x99)["ret"]),
                         ("fnptr_nonzero_call44ae08_ret1", 1))

    def test_submithead_4041a4(self):
        # slice 561: submit head 4041a4 globals + poison-free 44dc8c + strdup
        sh = assets.node_submit_head_4041a4(0x1000, 0xABCD, 0x7777, 0x41, 3)
        self.assertEqual(sh["words"][0x46398C], 0xABCD)
        self.assertEqual(sh["words"][0x463990], 0x41)
        self.assertEqual(sh["words"][0x46398E], 0x7777)
        self.assertEqual(sh["words"][0x463991], 1)
        self.assertEqual(sh["dwords"][0x463988], 0x1000)
        self.assertEqual(sh["dwords"][0x463970], 0)
        self.assertEqual((sh["calls403f1c"], sh["seam"]),
                         (2, "continues_past_404246"))
        self.assertEqual(assets.node_submit_head_4041a4(0, 0, 0, 0, 2)
                         ["words"][0x463991], 0)
        self.assertEqual(assets.heap_free_poison_44dc8c(0x5000, 0x99),
                         {"steps": ["poison_byte_55",
                                    "call_iat4731f0_free"],
                          "poison_addr": 0x5000, "ret": 0x99})
        sd = assets.node_strdup_44dc9c
        self.assertEqual((sd([65, 66, 0], 0x5000)["alloc_size"],
                          sd([65, 66, 0], 0x5000)["ret"],
                          sd([65, 66, 0], 0x5000)["branch"]),
                         (3, 0x5000, "alloc_ok_copy_pairs"))
        self.assertEqual((sd([65, 66, 0], 0)["branch"], sd([65, 66, 0], 0)
                          ["ret"]), ("alloc_null_ret0", 0))
        self.assertEqual(sd([], 0x5000)["alloc_size"], 1)

    def test_submitmid_404246(self):
        # slice 562: submit mid grow/append gate + late flag gate 4042cf
        md = assets.node_submit_mid_404246
        sk = md(0x00050000, 0x00030000, 0x100, 5, 0x00020000, 0xFFF0,
                0x00030000, 0x1000, 0xAB)
        self.assertEqual((sk["branch"], sk["store4_new"], sk["word8_new"],
                          sk["byte_addr"], sk["byte_val"]),
                         ("skip_grow_append", 0x104, 6, 0x0FF6, 0xAB))
        self.assertNotIn("call403f1c_grow_buf", sk["steps"])
        gr = md(0x00050000, 0x00090000, 0x100, 5, 0x00020000, 0xFFF0,
                0x00030000, 0x1000, 0xAB)
        self.assertEqual(gr["branch"], "grow_then_append")
        self.assertIn("call403f1c_grow_buf", gr["steps"])
        # R1 s562: jl boundary cmp==dec takes grow path (not skip)
        self.assertEqual(md(0x00050000, 0x00040000, 0x100, 5, 0x00020000,
                            0xFFF0, 0x00030000, 0x1000, 0xAB)["branch"],
                         "grow_then_append")
        gt = assets.node_submit_gate_4042cf
        self.assertEqual(gt(0, 5, 7, 7, 0, 1, 0x10, 0)["branch"],
                         "buf_eq_exit40438f")
        self.assertEqual(gt(0, 5, 7, 8, 0, 0, 0x10, 0)["branch"],
                         "flag991_zero_404347")
        bx1 = gt(9, 5, 7, 8, 0, 1, 0x10, 0)
        self.assertEqual((bx1["branch"], bx1["bx_out"]),
                         ("bx_nonzero_exit40438f", 1))
        self.assertEqual(gt(0, 5, 7, 8, 0, 1, 0x10, 0)["branch"],
                         "kind_ne_fe_40433d")
        fe1 = gt(0, 5, 7, 8, 0, 1, 0xFE, 2)
        self.assertEqual((fe1["branch"], fe1["store990"]),
                         ("kind_fe_bit1_store990_1_404347", 1))
        fe0 = gt(0, 5, 7, 8, 0, 1, 0xFE, 0)
        self.assertEqual((fe0["branch"], fe0["bx_out"], fe0["local_c"]),
                         ("kind_fe_exit40438f", 1, 1))
        # R1 s562: bx test is WORD (0x10000 counts zero, continues)
        self.assertEqual(gt(0, 5, 7, 8, 0x10000, 0, 0x10, 0)["branch"],
                         "flag991_zero_404347")

    def test_submitwalk_404347(self):
        # slice 563: kind add 40433d + buffer walk + final frees + append-byte
        self.assertEqual(assets.node_kind_add_40433d(0xFE, 1)["store990"],
                         0xFF)
        self.assertEqual(assets.node_kind_add_40433d(0xFE, 2)["store990"], 0)
        wk = assets.node_submit_walk_404347
        hit = wk(2, [0, 7], 0x55)
        self.assertEqual((hit["branch"], hit["calls"], hit["bx_out"]),
                         ("call_nonzero_swap_reg4_404374", 2, 7))
        ex = wk(2, [0, 0], 0x55)
        self.assertEqual((ex["branch"], ex["calls"], ex["bx_out"]),
                         ("walk_exhaust_swap_reg4_404374", 2, 0))
        self.assertEqual(wk(0, [], 0x55)["calls"], 0)
        # R1 s563: walk ax test is WORD (0x10000 advances, not exit)
        self.assertEqual((wk(1, [0x10000], 0)["branch"],
                          wk(1, [0x10000], 0)["bx_out"]),
                         ("walk_exhaust_swap_reg4_404374", 0x10000))
        fn = assets.node_submit_final_40438f
        self.assertEqual(fn(5, 0, 0xAB),
                         {"branch": "ret1_bx_nonzero_localc_zero",
                          "steps": ["free_buf_463970", "free_buf_46397c",
                                    "store_kind_byte", "test_bx_word_je",
                                    "cmp_localc_word_jne"],
                          "store_byte": 0xAB, "ret": 1})
        self.assertEqual((fn(5, 1, 0xAB)["branch"], fn(5, 1, 0xAB)["ret"]),
                         ("ret0_xor", 0))
        self.assertEqual(fn(0, 0, 0xAB)["ret"], 0)
        self.assertNotIn("cmp_localc_word_jne", fn(0, 0, 0xAB)["steps"])
        self.assertEqual(fn(0x10000, 0, 0xAB)["ret"], 0)
        ap = assets.node_append_byte_4043d0
        gr = ap(0x00050000, 0x00040000, 0x100, 0x00020000, 0xFFF0,
                0x00030000, 0x1000, 0xAB)
        self.assertEqual((gr["branch"], gr["field4_new"], gr["byte_addr"],
                          gr["byte_val"]),
                         ("grow_then_append", 0x104, 0x0FF6, 0xAB))
        self.assertEqual(ap(0x00050000, 0x00030000, 0x100, 0x00020000,
                            0xFFF0, 0x00030000, 0x1000, 0xAB)["branch"],
                         "skip_grow_append")

    def test_a420head_404420(self):
        # slice 564: 404420 addr/gate/bounds seams + point-eq recheck
        self.assertEqual(assets.node_404420_addr_404420(
            0x00020000, 0x00030000, 0x1000, 0xFFF0)["addr"], 0x0FF6)
        gt = assets.node_404420_gate_404420
        self.assertEqual(gt(0, 5)["branch"], "fnptr_null_skip_404473")
        self.assertEqual(gt(9, 0)["branch"], "fnptr_zero_skip_404473")
        # ax WORD test: high bits only also counts zero (bounds path)
        self.assertEqual(gt(9, 0x10000)["branch"], "fnptr_zero_skip_404473")
        self.assertEqual((gt(9, 5)["branch"], gt(9, 5)["ret"]),
                         ("fnptr_nonzero_ret1", 1))
        bd = assets.node_404420_bounds_404420
        self.assertEqual(bd(0xFFFF, 5, 10, 10, False, 0, 0)["branch"],
                         "x_neg_4045b4")
        self.assertEqual(bd(10, 5, 10, 10, False, 0, 0)["branch"],
                         "x_ge_max_4045b4")
        self.assertEqual(bd(5, 20, 10, 20, False, 0, 0)["branch"],
                         "y_ge_max_4045b4")
        self.assertEqual(bd(5, 5, 10, 10, True, 5, 5),
                         {"branch": "in_bounds_match_continue",
                          "steps": ["compute_xy_sums", "test_x_jl",
                                    "cmp_x_max_jge", "test_y_jl",
                                    "cmp_y_max_jge", "test_esi_je",
                                    "cmp_x_word_esi0", "cmp_y_word_esi2"],
                          "in_bounds": True, "ret": 1})
        self.assertEqual(bd(5, 5, 10, 10, True, 6, 5)["branch"],
                         "esi_mismatch_40451f")
        self.assertEqual(bd(5, 5, 10, 10, True, 5, 6)["branch"],
                         "y_mismatch_40451f")
        # R1 s564: esi absent diverts to 40451f (je), NOT match-continue
        self.assertEqual(bd(5, 5, 10, 10, False, 0, 0)["branch"],
                         "esi_absent_40451f")
        self.assertEqual(bd(5, 5, 10, 10, False, 0, 0)["in_bounds"], False)
        # esi compares are WORD: high bits of x_sum ignored (0x10005 -> 5)
        self.assertEqual(bd(0x10005, 5, 10, 10, True, 5, 5)["branch"],
                         "in_bounds_match_continue")
        self.assertEqual(assets.point_eq_recheck_44ae30(),
                         {"matches_slice198": True,
                          "null_arg_error_callee": 0x453FF7,
                          "error_codes": [0x43, 0x44],
                          "compare_words": [0, 2]})
        self.assertEqual(assets.point_words_equal((1, 2), (1, 2)), True)
        self.assertEqual(assets.point_words_equal((1, 2), (1, 9)), False)

    def test_a420tail_40451f(self):
        # slice 565: 404420 byte-check arm 40451f + advance/exit 4045b4
        arm = assets.node_404420_arm51f_40451f
        sk = arm(0, 0, 0, 0x00050000, 0x00030000, 0x100, 0x00020000,
                 0xFFF0, 0x00030000, 0x1000, 0xAB)
        self.assertEqual((sk["branch"], sk["field4_new"], sk["byte_addr"],
                          sk["byte_val"]),
                         ("skip_grow_append_next_4045b4", 0x104, 0x0FF6,
                          0xAB))
        self.assertNotIn("call403f1c_grow", sk["steps"])
        gr = arm(0, 0, 0, 0x00050000, 0x00040000, 0x100, 0x00020000,
                 0xFFF0, 0x00030000, 0x1000, 0xAB)
        self.assertEqual(gr["branch"], "grow_append_next_4045b4")
        self.assertIn("call403f1c_grow", gr["steps"])
        nz = arm(1, 0x9999, 5, 0x00050000, 0x00030000, 0x100, 0x00020000,
                 0xFFF0, 0x00030000, 0x1000, 0xAB)
        self.assertEqual(nz["branch"], "byte_nonzero_next_4045b4")
        self.assertEqual(nz["steps"],
                         ["movsx_word_ebx_plus_head_addr",
                          "cmp_byte_zero_ja"])
        self.assertEqual(arm(0x100, 0, 0, 0x00050000, 0x00030000, 0x100,
                             0x00020000, 0xFFF0, 0x00030000, 0x1000,
                             0xAB)["branch"],
                         "skip_grow_append_next_4045b4")
        self.assertEqual(arm(0, 0x9999, 5, 0x00050000, 0x00030000, 0x100,
                             0x00020000, 0xFFF0, 0x00030000, 0x1000,
                             0xAB)["branch"],
                         "cfnptr_nonzero_next_4045b4")
        cf0 = arm(0, 0x9999, 0, 0x00050000, 0x00030000, 0x100, 0x00020000,
                  0xFFF0, 0x00030000, 0x1000, 0xAB)
        self.assertEqual(cf0["branch"], "skip_grow_append_next_4045b4")
        self.assertIn("call_ecx_fnptr_esp", cf0["steps"])
        self.assertEqual(arm(0, 0x9999, 0x10000, 0x00050000, 0x00030000,
                             0x100, 0x00020000, 0xFFF0, 0x00030000, 0x1000,
                             0xAB)["branch"],
                         "skip_grow_append_next_4045b4")
        adv = assets.node_404420_advance_4045b4
        self.assertEqual((adv(0)["branch"], adv(0)["edi_new"],
                          adv(0)["ret"]), ("next_iter_40447a", 1, None))
        ex = adv(7)
        self.assertEqual((ex["branch"], ex["edi_new"], ex["ret"],
                          ex["steps"]),
                         ("exit_ret0_4045c1", 8, 0,
                          ["inc_edi", "add_edx_6", "cmp_edi_8_jl",
                           "xor_eax_ret0"]))

    def test_errorgate_453ff7(self):
        # slice 566: error gate 453ff7 + pool init/alloc/free stub
        eg = assets.error_gate_453ff7
        self.assertEqual(eg(0x5000, 0x43, 0x45D0A4, 0x45D0B0),
                         {"branch": "eax_nonzero_ret",
                          "steps": ["test_eax_jne"], "ret": 0x5000})
        ez = eg(0, 0x43, 0x45D0A4, 0x45D0B0)
        self.assertEqual((ez["branch"], ez["ret"], ez["pushed_consts"],
                          ez["regs"]),
                         ("eax_zero_call452daf_jmp458bd0", None,
                          [0x45DAC0, 0x462464],
                          {"ecx": 0x43, "ebx": 0x45D0A4, "edx": 0x45D0B0}))
        self.assertEqual(ez["steps"],
                         ["test_eax_jne", "push_args_5", "call452daf",
                          "add_esp_14", "jmp458bd0"])
        self.assertEqual(assets.pool_init_454020(0x7000),
                         {"steps": ["push_edx", "call44ab90_consts",
                                    "store_4728e8", "store_word4627f0_1",
                                    "pop_edx_ret"],
                          "store4728e8": 0x7000, "word4627f0": 1,
                          "ret": 0x7000})
        pa = assets.pool_alloc_454044
        p1 = pa(0x10, 1, 0x8000)
        self.assertEqual((p1["branch"], p1["alloc_size"], p1["ret"]),
                         ("alloc_ok_layout", 0x4B, 0x8000))
        self.assertEqual(p1["fields"],
                         {0x10: 0, 0x0C: 0x32, 0x04: 0x8018, 0x00: 0x8018,
                          0x08: 0x32, 0x14: 0x8049})
        self.assertNotIn("call454020_init", p1["steps"])
        self.assertIn("clamp_size_32", p1["steps"])
        p2 = pa(0x10, 0, 0x8000)
        self.assertIn("call454020_init", p2["steps"])
        p3 = pa(0x100, 1, 0x8000)
        self.assertEqual((p3["alloc_size"], p3["fields"][0x0C],
                          p3["fields"][0x14]), (0x119, 0x100, 0x8117))
        self.assertNotIn("clamp_size_32", p3["steps"])
        p4 = pa(0xFFFFFFFF, 1, 0x8000)
        self.assertEqual((p4["alloc_size"], p4["fields"][0x0C]),
                         (0x18, 0xFFFFFFFF))
        self.assertNotIn("clamp_size_32", p4["steps"])
        pn = pa(0x10, 1, 0)
        self.assertEqual((pn["branch"], pn["ret"], pn["error_code"]),
                         ("alloc_null_error_ret0", 0, 0x2710))
        self.assertEqual(assets.pool_free_stub_4540a4(0x99),
                         {"steps": ["jmp44dc8c"], "ret": 0x99})

    def test_reporter_452daf(self):
        # slice 567: reporter fwd 452daf + init 452dd0 + exit stub 458bd0
        rf = assets.reporter_fwd_452daf(0x462464, 0x45DAC0, 0x2A)
        self.assertEqual((rf["file"], rf["fmt"], rf["va_list_starts_at"],
                          rf["ret"]),
                         (0x462464, 0x45DAC0, "arg3", 0x2A))
        self.assertEqual(rf["steps"],
                         ["push_ebx_edx_sub4", "lea_eax_va_list_arg3",
                          "mov_ebx_esp", "load_edx_fmt_arg2",
                          "store_va_list_local", "load_eax_file_arg1",
                          "call455fd5", "add_esp_4_pops_ret"])
        self.assertEqual(assets.reporter_init_452dd0(0x7000),
                         {"steps": ["push_edx", "call44ab90_consts",
                                    "store_4726fc", "xor_eax_ret0",
                                    "pop_edx_ret"],
                          "store4726fc": 0x7000, "ret": 0})
        xs = assets.exit_stub_458bd0(0x1A)
        self.assertEqual(xs, {"steps": ["call_fnptr_glob46296c",
                                        "push_edx", "call45a0cb_consts",
                                        "pop_edx_ret"],
                              "eax_const": 0x45DCD8, "edx_const": 0xFF,
                              "ret": 0x1A})

    def test_modedispatch_452dec(self):
        # slice 568: mode dispatch 452dec (lazy init + a/r/w/bad)
        md = assets.mode_dispatch_452dec
        self.assertEqual((md(0x72, 0, 1, 0x77, 0)["branch"],
                          md(0x72, 0, 1, 0x77, 0)["ret"]),
                         ("mode_r_call452e58", 0x77))
        self.assertNotIn("call452dd0_init", md(0x72, 0, 1, 0x77, 0)["steps"])
        wf = md(0x77, 0x66, 1, 0, 0xBC)
        self.assertEqual((wf["branch"], wf["edx_arg"], wf["ret"]),
                         ("mode_w_call4530d4", 0x7D00, 0xBC))
        self.assertEqual(md(0x77, 0x62, 1, 0, 0xBC)["edx_arg"], 0)
        ma = md(0x61, 0, 1, 0, 0)
        self.assertEqual((ma["branch"], ma["ret"]),
                         ("mode_a_ret0", 0))
        self.assertNotIn("call44abe0_err2719", ma["steps"])
        for bad in (0x60, 0x62, 0x71, 0x73, 0x78, 0x00, 0xF2):
            bd = md(bad, 0, 1, 0, 0)
            self.assertEqual((bd["branch"], bd["ret"], bd["error_code"]),
                             ("mode_bad_error2719_ret0", 0, 0x2719))
        init_steps = md(0x72, 0, 0, 0x77, 0)["steps"]
        self.assertIn("store_word4627a4_1", init_steps)
        self.assertIn("call452dd0_init", init_steps)
        self.assertLess(init_steps.index("store_word4627a4_1"),
                        init_steps.index("call452dd0_init"))

    def test_readopen_452e58(self):
        # slice 569: read-open 452e58 head/magic/indexed loop/scan arm
        ro = assets.read_open_452e58
        M = 0x304B4C42
        self.assertEqual(ro(0, 0x9000, 0xA000, 1, M, 3, 1, 20, [])
                         ["branch"], "alloc_null_err1_ret0")
        self.assertEqual(ro(0, 0x9000, 0xA000, 1, M, 3, 1, 20, [])
                         ["error_code"], 1)
        self.assertEqual(ro(0x8000, 0, 0xA000, 1, M, 3, 1, 20, [])
                         ["branch"], "fopen_null_err2715_ret0")
        bf = ro(0x8000, 0x9000, 0, 1, M, 3, 1, 20, [])
        self.assertEqual((bf["branch"], bf["error_code"]),
                         ("buf_null_err2710_close_ret0", 0x2710))
        self.assertIn("call44ec90_fclose", bf["steps"])
        self.assertEqual(ro(0x8000, 0x9000, 0xA000, 0, M, 3, 1, 20, [])
                         ["branch"], "magic_fail_close_err2717_ret0")
        self.assertEqual(ro(0x8000, 0x9000, 0xA000, 1, 0x304B4C43, 3, 1,
                            20, [])["branch"],
                         "magic_fail_close_err2717_ret0")
        self.assertEqual(ro(0x8000, 0x9000, 0xA000, 1, M, 3, 0, 20, [])
                         ["branch"], "second_read_fail_close_err2717_ret0")
        ok = ro(0x8000, 0x9000, 0xA000, 1, M, 3, 1, 20, [(1, 1), (1, 2)])
        self.assertEqual((ok["branch"], ok["ret"], ok["iterations"]),
                         ("indexed_loop_done_ret_file", 0x8000, 2))
        z = ro(0x8000, 0x9000, 0xA000, 1, M, 3, 1, 0, [])
        self.assertEqual((z["branch"], z["iterations"]),
                         ("indexed_loop_done_ret_file", 0))
        self.assertEqual(ro(0x8000, 0x9000, 0xA000, 1, M, 3, 1, 20,
                            [(1, 0)])["branch"],
                         "record_fail_close_err2717_ret0")
        self.assertEqual(ro(0x8000, 0x9000, 0xA000, 1, M, 3, 1, 20,
                            [(0, 1)])["branch"],
                         "record_fail_close_err2717_ret0")
        ex = ro(0x8000, 0x9000, 0xA000, 1, M, 3, 1, 20, [(1, 1)])
        self.assertEqual((ex["branch"], ex["iterations"], ex["ret"]),
                         ("inputs_exhausted", 1, None))
        sc = ro(0x8000, 0x9000, 0xA000, 1, M, 0, 1, 0,
                [(1, 0x11111111, 1), (1, 0x20444E45, 0)])
        self.assertEqual((sc["branch"], sc["ret"], sc["iterations"]),
                         ("scan_end_ret_file", 0x8000, 2))
        si = ro(0x8000, 0x9000, 0xA000, 1, M, 0, 1, 0,
                [(1, 0x11111111, 0)])
        self.assertEqual((si["branch"], si["error_code"]),
                         ("scan_insert_fail_close_err2710_ret0", 0x2710))
        self.assertEqual(ro(0x8000, 0x9000, 0xA000, 1, M, 0, 1, 0,
                            [(0, 0x11111111, 1)])["branch"],
                         "scan_read_fail_close_err2717_ret0")

    def test_writeopen_4530d4(self):
        # slice 570: write-open 4530d4 head/seek-gate/buf/header/done
        wo = assets.write_open_4530d4
        self.assertEqual(wo(0, 0x9000, 0, 0, 0xA000, 1)["branch"],
                         "alloc_null_err1_ret0")
        self.assertEqual(wo(0, 0x9000, 0, 0, 0xA000, 1)["error_code"], 1)
        self.assertEqual(wo(0x8000, 0, 0, 0, 0xA000, 1)["branch"],
                         "fopen_null_err2715_ret0")
        sk = wo(0x8000, 0x9000, 0x7D00, 1, 0xA000, 1)
        self.assertEqual((sk["branch"], sk["error_code"], sk["ret"]),
                         ("seek_fail_err5_ret0", 5, 0))
        ok = wo(0x8000, 0x9000, 0x7D00, 0, 0xA000, 1)
        self.assertEqual((ok["branch"], ok["ret"]),
                         ("write_open_done_ret_file", 0x8000))
        self.assertIn("call457c5e_seek100", ok["steps"])
        noflag = wo(0x8000, 0x9000, 0, 1, 0xA000, 1)
        self.assertEqual(noflag["branch"], "write_open_done_ret_file")
        self.assertNotIn("call457c5e_seek100", noflag["steps"])
        bf = wo(0x8000, 0x9000, 0, 0, 0, 1)
        self.assertEqual((bf["branch"], bf["error_code"]),
                         ("buf_null_err2710_close_ret0", 0x2710))
        self.assertIn("call44ec90_fclose", bf["steps"])
        hw = wo(0x8000, 0x9000, 0, 0, 0xA000, 0)
        self.assertEqual((hw["branch"], hw["error_code"]),
                         ("header_write_fail_close_err2716_ret0", 0x2716))
        self.assertIn("call44fa50_zero", hw["steps"])
        self.assertIn("store_magic_word0a", hw["steps"])

    def test_readbuf_4540ac(self):
        # slice 571: ring reader 4540ac empty/header/capacity/copy arms
        rb = assets.read_buf_4540ac
        em = rb(0, 16, 100, 5, 10, True, 3, 0, [0xAA], 0xEE)
        self.assertEqual((em["branch"], em["error_code"], em["ret"]),
                         ("empty_err2718_ret", 0x2718, 0xEE))
        ok = rb(14, 16, 100, 5, 10, True, 3, 0, [0xAA, 0xBB, 0xCC], 0xEE)
        self.assertEqual((ok["branch"], ok["header_len"], ok["ret"],
                          ok["cursor_new"], ok["consumed_new"],
                          ok["count10_new"], ok["copied"]),
                         ("copy_done_ret0", 3, 0, 3, 105, 4,
                          [0xAA, 0xBB, 0xCC]))
        self.assertIn("store_header_out", ok["steps"])
        z = rb(5, 16, 100, 5, 10, False, 0, 0, [], 0xEE)
        self.assertEqual((z["branch"], z["consumed_new"], z["cursor_new"],
                          z["copied"]),
                         ("copy_zero_ret0", 102, 7, []))
        self.assertNotIn("store_header_out", z["steps"])
        oc = rb(5, 16, 100, 5, 10, True, 11, 0, [], 0xEE)
        self.assertEqual((oc["branch"], oc["error_code"], oc["ret"],
                          oc["cursor_new"], oc["consumed_new"]),
                         ("over_capacity_err271e_ret", 0x271E, 0xEE, 5,
                          100))
        ow = rb(15, 16, 100, 5, 10, True, 11, 0, [], 0xEE)
        self.assertEqual(ow["cursor_new"], 15)
        ex = rb(5, 16, 100, 5, 10, True, 3, 0, [0xAA], 0xEE)
        self.assertEqual((ex["branch"], ex["ret"]),
                         ("inputs_exhausted", None))
        self.assertEqual(rb(5, 16, 100, 5, 10, True, 0, 1, [], 0xEE)
                         ["branch"], "over_capacity_err271e_ret")

    def test_writebuf_45418c(self):
        # slice 572: ring writer 45418c + commit 454224
        wb = assets.write_buf_45418c
        ov = wb(2, 16, 11, 5, 10, [], 0xEE)
        self.assertEqual((ov["branch"], ov["error_code"], ov["ret"]),
                         ("over_capacity_err271e_ret", 0x271E, 0xEE))
        ok = wb(2, 16, 5, 5, 3, [0xAA, 0xBB, 0xCC], 0xEE)
        self.assertEqual((ok["branch"], ok["ret"], ok["written"],
                          ok["free_new"], ok["count10_new"],
                          ok["cursor_new"]),
                         ("write_done_ret0", 0, [3, 0, 0xAA, 0xBB, 0xCC],
                          0, 6, 7))
        z = wb(2, 16, 5, 5, 0, [], 0xEE)
        self.assertEqual((z["branch"], z["written"], z["free_new"],
                          z["cursor_new"]),
                         ("write_done_ret0", [0, 0], 3, 4))
        wr = wb(14, 16, 100, 5, 3, [0xAA, 0xBB, 0xCC], 0xEE)
        self.assertEqual(wr["cursor_new"], 3)
        ex = wb(2, 16, 100, 5, 3, [0xAA], 0xEE)
        self.assertEqual((ex["branch"], ex["ret"], ex["written"]),
                         ("inputs_exhausted", None, [3, 0]))
        big = wb(2, 16, 5000, 5, 0x1234, [], 0xEE)
        self.assertEqual(big["written"][:2], [0x34, 0x12])
        wc = assets.write_commit_454224
        self.assertEqual((wc(1, 5, 16, 0x9000, 0xEE)["branch"],
                          wc(1, 5, 16, 0x9000, 0xEE)["ret"]),
                         ("commit_err271e_ret", 0xEE))
        cm = wc(2, 5, 16, 0x9000, 0xEE)
        self.assertEqual((cm["branch"], cm["free_new"], cm["cursor_new"],
                          cm["store4728e4"], cm["store4728e0"], cm["ret"]),
                         ("commit_done_ret0", 0, 7, 0x9000, 0, 0))
        self.assertEqual(wc(3, 15, 16, 0x9000, 0xEE)["cursor_new"], 1)

    def test_writeraw_454284(self):
        # slice 573: raw writer 454284 + header commit 4542e8
        wr = assets.write_raw_454284
        ov = wr(2, 16, 9, 100, 10, [], 0xEE)
        self.assertEqual((ov["branch"], ov["error_code"], ov["ret"]),
                         ("over_capacity_err271e_ret", 0x271E, 0xEE))
        ok = wr(2, 16, 3, 100, 3, [0xAA, 0xBB, 0xCC], 0xEE)
        self.assertEqual((ok["branch"], ok["ret"], ok["written"],
                          ok["free_new"], ok["glob4728e0_new"],
                          ok["cursor_new"]),
                         ("write_raw_done_ret0", 0, [0xAA, 0xBB, 0xCC],
                          0, 103, 5))
        z = wr(2, 16, 5, 100, 0, [], 0xEE)
        self.assertEqual((z["branch"], z["written"], z["free_new"],
                          z["glob4728e0_new"], z["cursor_new"]),
                         ("write_raw_done_ret0", [], 5, 100, 2))
        wp = wr(14, 16, 100, 0, 3, [1, 2, 3], 0xEE)
        self.assertEqual(wp["cursor_new"], 1)
        ex = wr(2, 16, 100, 100, 3, [0xAA], 0xEE)
        self.assertEqual((ex["branch"], ex["ret"], ex["free_new"],
                          ex["glob4728e0_new"]),
                         ("inputs_exhausted", None, 97, 103))
        hc = assets.write_header_commit_4542e8
        self.assertEqual((hc(0, 5, 0, 16, 7, 0xEE)["branch"],
                          hc(0, 5, 0, 16, 7, 0xEE)["error_code"],
                          hc(0, 5, 0, 16, 7, 0xEE)["ret"]),
                         ("no_cursor_err271c_ret", 0x271C, 0xEE))
        self.assertEqual(hc(0x9000, 0, 0, 16, 7, 0xEE)["branch"],
                         "no_len_err271d_ret")
        dn = hc(0x9000, 0x1234, 15, 16, 7, 0xEE)
        self.assertEqual((dn["branch"], dn["written2"], dn["cursor_new"],
                          dn["store4728e4"], dn["store4728e0"],
                          dn["count10_new"], dn["ret"]),
                         ("header_commit_done_ret0", [0x34, 0x12], 1,
                          0, 0, 8, 0))

    def test_rollback_454374(self):
        # slice 574: rollback 454374 + pool getters/reset
        rb = assets.rollback_454374
        sk = rb(0, 7, 10, 3, 16, 0x8000)
        self.assertEqual((sk["branch"], sk["glob4728e0_new"],
                          sk["free_new"], sk["cursor_new"], sk["ret"]),
                         ("no_pending_skip_store", 7, 10, 3, 0x8000))
        dn = rb(0x9000, 3, 10, 2, 16, 0x8000)
        self.assertEqual((dn["branch"], dn["iterations"],
                          dn["free_new"], dn["cursor_new"],
                          dn["glob4728e4_new"], dn["glob4728e0_new"],
                          dn["ret"]),
                         ("rollback_done_ret_eax", 5, 15, 13, 0,
                          0xFFFFFFFF, 0x8000))
        z = rb(0x9000, 0, 10, 0, 16, 0x8000)
        self.assertEqual((z["iterations"], z["cursor_new"], z["free_new"]),
                         (2, 14, 12))
        self.assertEqual(assets.pool_free_get_4543bc(100, 30)["ret"], 70)
        self.assertEqual(assets.pool_free_get_4543bc(0, 1)["ret"],
                         0xFFFFFFFF)
        self.assertEqual(assets.pool_count_get_4543c8(9),
                         {"steps": ["mov_eax_field10_ret"], "ret": 9})
        self.assertEqual(assets.pool_reset_4543cc(0x100),
                         {"steps": ["lea_edx_buf", "store_count10_zero",
                                    "store_cursor4_buf",
                                    "store_cursor0_buf",
                                    "store_free0c_field8"],
                          "fields": {0x10: 0, 0x04: 0, 0x00: 0,
                                     0x0C: 0x100},
                          "ret": 0x100})

    def test_heapfree_4543e4(self):
        # slice 575: heap free-list insert 4543e4 (null/cached/scan/tail/max)
        hf = assets.heap_free_insert_4543e4
        self.assertEqual(hf(0, [0x1000], -1, [0x1F00], 0, 0, 0x77)
                         ["branch"], "null_ptr_ret")
        self.assertEqual(hf(0, [0x1000], -1, [0x1F00], 0, 0, 0x77)["ret"],
                         0)
        ch = hf(0x1800, [0x1000, 0x2000, 0x3000], 0,
                [0x1F00, 0x2F00, 0x3F00], 0x9000, 0x1000, 0x77)
        self.assertEqual((ch["found_index"], ch["cache4728ec_new"],
                          ch["glob46284c_new"], ch["ret"]),
                         (0, 0x1000, 0x1F00, 0x1000))
        self.assertIn("cmp_ptr_cachednext_jb_found", ch["steps"])
        tl = hf(0x9000, [0x1000, 0x2000], -1, [0x1F00, 0x2F00], 0, 0x1000,
                0x77)
        self.assertEqual((tl["found_index"], tl["glob46284c_new"],
                          tl["ret"]), (1, 0x1000, 0x77))
        mid = hf(0x2500, [0x1000, 0x2000, 0x3000], -1,
                 [0x1F00, 0x2F00, 0x3F00], 0, 0, 0x77)
        self.assertEqual(mid["found_index"], 1)
        sk = hf(0x1000, [0x5000, 0x6000], -1, [0x5F00, 0x6F00], 0, 0, 0x77)
        self.assertEqual(sk["found_index"], 1)
        sm = hf(0x1800, [0x1000, 0x2000], 0, [0x1500, 0x2F00], 0x9000,
                0x9000, 0x77)
        self.assertEqual((sm["glob46284c_new"], sm["ret"]), (0x9000, 0x77))
        # R1 s575: equality boundaries are strict (jb/ja, not jbe/jae)
        eq = hf(0x2000, [0x1000, 0x2000, 0x3000], -1,
                [0x1F00, 0x2F00, 0x3F00], 0, 0, 0x77)
        self.assertEqual(eq["found_index"], 1)
        ce = hf(0x2000, [0x1000, 0x2000, 0x3000], 0,
                [0x1F00, 0x2F00, 0x3F00], 0, 0, 0x77)
        self.assertEqual(ce["found_index"], 1)
        self.assertNotIn("cmp_ptr_cachednext_jb_found", ce["steps"])
        ge = hf(0x1800, [0x1000, 0x2000], 0, [0x1000, 0x2F00], 0x9000,
                0x1000, 0x77)
        self.assertEqual((ge["glob46284c_new"], ge["ret"]), (0x1000, 0x77))
        fe = hf(0x1800, [0x1000, 0x2000], 0, [0x9F00, 0x2F00], 0x1000,
                0x1000, 0x77)
        self.assertEqual((fe["glob46284c_new"], fe["ret"]), (0x1000, 0x77))
        self.assertEqual(hf(0x1800, [], -1, [], 0, 0, 0x77)["branch"],
                         "no_nodes_head_null")

    def test_heapgates_458c90(self):
        # slice 576: heap free gates 458c90 + link tail 458d4e
        hg = assets.heap_free_gates_458c90
        self.assertEqual(hg(0, 0x101, 0x200, 0x8100, 0x7000, 0x8200, 5)
                         ["branch"], "exit_null_ptr")
        self.assertEqual(hg(0x8004, 0x100, 0x200, 0x8100, 0x7000, 0x8200,
                            5)["branch"], "exit_not_inuse")
        wk = hg(0x8004, 0x101, 0x201, 0x8100, 0x7000, 0x8200, 5)
        self.assertEqual((wk["branch"], wk["blk_size_stored"]),
                         ("next_inuse_walk_seam_458cd2", 0x100))
        fc = hg(0x8004, 0x101, 0x200, 0x8100, 0x7000, 0x8200, 5)
        self.assertEqual((fc["branch"], fc["blk_size_new"],
                          fc["head_c_new"], fc["f1c_new"], fc["unlink"]),
                         ("forward_coalesce_to_tail_458d4e", 0x300, 0x8000,
                          4, {"prev_plus8": 0x8200,
                              "nextnext_plus4": 0x7000}))
        nh = hg(0x8004, 0x101, 0x200, 0x9000, 0x7000, 0x8200, 5)
        self.assertEqual(nh["head_c_new"], 0x9000)
        lt = assets.heap_link_tail_458d4e
        mg = lt(0x8000, 0x100, 0x7F00, 0x100, 0x7000, 0x8000, 0x80, 0x50,
                10, 5)
        self.assertEqual((mg["branch"], mg["blk_size_new"],
                          mg["head_c_new"], mg["f1c_new"], mg["f18_new"],
                          mg["f10_new"], mg["f14_new"]),
                         ("merge_prev_done", 0x200, 0x7F00, 5, 9, 0x80,
                          0x200))
        lk = lt(0x8000, 0x100, 0x9000, 0x100, 0x7000, 0x9000, 0x80, 0x50,
                10, 5)
        self.assertEqual((lk["branch"], lk["f1c_new"], lk["f18_new"],
                          lk["f10_new"], lk["f14_new"]),
                         ("link_insert_done", 6, 9, 0x100, 0x100))
        mn = lt(0x8000, 0x100, 0x7F00, 0x100, 0x7000, 0x9000, 0x80, 0x50,
                10, 5)
        self.assertEqual((mn["head_c_new"], mn["f10_new"]),
                         (0x9000, 0x200))

    def test_malloc_458be8(self):
        # slice 577: malloc core 458be8 gates/search/split/whole
        mc = assets.malloc_458be8
        S = 0x5000
        self.assertEqual(mc(0, 0x1000, 0, 0x1000, 0x1000, 3, 2,
                            [0x1000], [0x80], S)["branch"],
                         "size_zero_ret0")
        self.assertEqual(mc(0xFFFFFFF5, 0x1000, 0, 0x1000, 0x1000, 3, 2,
                            [0x1000], [0x80], S)["branch"],
                         "size_overflow_ret0")
        tb = mc(0x100, 0x1000, 0, 0x100, 0x1000, 3, 2, [0x1000], [0x80],
                S)
        self.assertEqual((tb["branch"], tb["request"], tb["ret"]),
                         ("too_big_ret0", 0x108, 0))
        nf = mc(0x20, 0x1000, 0x10, 0x1000, 0x1000, 3, 2,
                [0x1000, 0x2000], [0x18, 0x20], S)
        self.assertEqual((nf["branch"], nf["f14_new"], nf["ret"]),
                         ("no_fit_ret0", 0x20, 0))
        sp = mc(0x18, 0x1000, 0x40, 0x1000, 0x1000, 3, 2,
                [0x1000, 0x2000], [0x18, 0x80], S)
        self.assertEqual((sp["branch"], sp["ret"], sp["f10_new"],
                          sp["f18_new"], sp["head_c_new"],
                          sp["remainder"], sp["alloc_size_stored"]),
                         ("alloc_split_ret", 0x2004, 0x18, 4, 0x2020,
                          {"addr": 0x2020, "size": 0x60, "prev": 0x1000,
                           "next": S}, 0x20))
        wh = mc(0x18, 0x1000, 0, 0x1000, 0x1000, 3, 2, [0x1000], [0x28],
                S)
        self.assertEqual((wh["branch"], wh["ret"], wh["f1c_new"],
                          wh["head_c_new"], wh["unlink"], wh["f10_new"]),
                         ("alloc_whole_ret", 0x1004, 1, S,
                          {"prev_plus8": S, "next_plus4": S}, 0))
        mn = mc(1, 0x1000, 0, 16, 0x1000, 3, 2, [0x1000], [0x18], S)
        self.assertEqual((mn["branch"], mn["request"]),
                         ("alloc_whole_ret", 16))

    def test_heapwalk_458cd2(self):
        # slice 578: position walk 458cd2 (head/headnext/last/avg/proper)
        wk = assets.heap_walk_458cd2
        SENT = 0x5000
        lo = wk(0x1000, 0x100, 0x2000, [0x2000, 0x3000], 100, 2, SENT,
                [], [])
        self.assertEqual(lo["insert_after"], 0x2000)
        self.assertIn("cmp_blk_f28_jb_stop_head", lo["steps"])
        hi = wk(0x6000, 0x100, 0x7000, [0x7000, 0x8000], 100, 2, SENT,
                [], [])
        self.assertEqual(hi["insert_after"], 0x7000)
        self.assertIn("cmp_blk_headprev_ja_stop_head", hi["steps"])
        hn = wk(0x1500, 0x100, 0x1000, [0x1000, 0x2000, 0x3000], 100, 2,
                SENT, [], [])
        self.assertEqual(hn["insert_after"], 0x2000)
        la = wk(0x4000, 0x100, 0x1000, [0x1000, 0x2000], 100, 2, SENT,
                [], [])
        self.assertEqual(la["insert_after"], SENT)
        av = wk(0x2500, 0x100, 0x1000, [0x1000, 0x2000, 0x3000], 100, 2,
                SENT, [], [])
        self.assertEqual((av["insert_after"], av["branch"]),
                         (0x3000, "walk_done_458d4e"))
        self.assertIn("proper_walk_458d2d", av["steps"])
        sk0 = wk(0x2500, 0x100, 0x1000, [0x1000, 0x2000, 0x3000], 10, 10,
                 SENT, [0x2600], [0x40])
        self.assertEqual(sk0["insert_after"], 0x2600)
        sk1 = wk(0x2500, 0x100, 0x1000, [0x1000, 0x2000, 0x3000], 10, 10,
                 SENT, [0x2600, 0x2610, 0x2620, 0x2630],
                 [0x11, 0x11, 0x11, 0x40])
        self.assertEqual(sk1["insert_after"], 0x2630)
        m1 = wk(0x2500, 0x100, 0x1000, [0x1000, 0x2000, 0x3000], 10, 10,
                SENT, [0x2600], [0xFFFFFFFF])
        self.assertEqual(m1["insert_after"], 0x3000)
        dz = wk(0x2500, 0x100, 0x1000, [0x1000, 0x2000, 0x3000], 10,
                0xFFFFFFFF, SENT, [], [])
        self.assertEqual(dz["branch"], "div_zero_undefined")

    def test_strdup2_454472(self):
        # slice 579: strdup variant 454472 (scasb len, movsd+movsb copy)
        sd = assets.node_strdup2_454472
        r3 = sd([65, 66, 0], 0x5000)
        self.assertEqual((r3["branch"], r3["alloc_size"],
                          r3["dwords_copied"], r3["bytes_copied"],
                          r3["ret"]),
                         ("alloc_ok_copy_movsd_movsb", 3, 0, 3, 0x5000))
        self.assertEqual(sd([], 0x5000)["alloc_size"], 1)
        self.assertEqual((sd([], 0x5000)["dwords_copied"],
                          sd([], 0x5000)["bytes_copied"]), (0, 1))
        r5 = sd([65, 66, 67, 68, 0], 0x5000)
        self.assertEqual((r5["alloc_size"], r5["dwords_copied"],
                          r5["bytes_copied"]), (5, 1, 1))
        r9 = sd([1, 2, 3, 4, 5, 6, 7, 0], 0x5000)
        self.assertEqual((r9["alloc_size"], r9["dwords_copied"],
                          r9["bytes_copied"]), (8, 2, 0))
        self.assertEqual((sd([65, 66, 0], 0)["branch"],
                          sd([65, 66, 0], 0)["ret"],
                          sd([65, 66, 0], 0)["alloc_size"]),
                         ("alloc_null_ret0", 0, 3))
        self.assertEqual(sd([65], 0x5000)["alloc_size"], 2)

    def test_filetell_455cf6(self):
        # slice 580: file tell 455cf6 (lseek fail/flush/buffer adjust)
        ft = assets.file_tell_455cf6
        fl = ft(0xFFFFFFFF, 0x80, 0x10, 5)
        self.assertEqual((fl["branch"], fl["ret"], fl["steps"]),
                         ("lseek_fail_ret_minus1", 0xFFFFFFFF,
                          ["push_ebx_edx", "mov_edx_eax_file",
                           "call458ff4_lseek_handle",
                           "cmp_eax_minus1_je", "pops_ret"]))
        self.assertEqual(ft(0x1000, 0, 0, 0)["ret"], 0x1000)
        fa = ft(0x1000, 0x80, 0x10, 5)
        self.assertEqual((fa["branch"], fa["ret"]), ("tell_done", 0x1005))
        self.assertIn("call451beb_flush", fa["steps"])
        self.assertIn("add_ebx_bufcount", fa["steps"])
        fs = ft(0x1000, 0x00, 0x00, 5)
        self.assertEqual(fs["ret"], 0xFFB)
        self.assertNotIn("call451beb_flush", fs["steps"])
        self.assertIn("sub_ebx_bufcount", fs["steps"])
        nf = ft(0x1000, 0x80, 0x00, 5)
        self.assertEqual(nf["ret"], 0xFFB)
        self.assertNotIn("call451beb_flush", nf["steps"])
        self.assertEqual(ft(0x1000, 0, 0x10, 0)["ret"], 0x1000)
        self.assertNotIn("add_ebx_bufcount",
                         ft(0x1000, 0, 0x10, 0)["steps"])

    def test_lseekcur_458ff4(self):
        # slice 581: lseek wrapper 458ff4 (fd table, fail errno, unlock)
        lk = assets.lseek_cur_458ff4
        fl = lk(0x1234, 0xFFFFFFFF)
        self.assertEqual((fl["branch"], fl["ret"], fl["handle"]),
                         ("lseek_fail_errno_ret_minus1", 0xFFFFFFFF,
                          0x1234))
        self.assertIn("call453fe8_errno", fl["steps"])
        self.assertIn("call_glob4626bc_unlock", fl["steps"])
        ok = lk(0x1234, 0x1000)
        self.assertEqual((ok["branch"], ok["ret"], ok["handle"]),
                         ("lseek_done", 0x1000, 0x1234))
        self.assertNotIn("call453fe8_errno", ok["steps"])
        self.assertEqual(ok["steps"],
                         ["push_regs", "mov_ebx_edx_eax",
                          "load_fd_table_entry", "call_glob4626b8_lock",
                          "push_args_lseek_cur", "call45b4b4_lseek",
                          "cmp_minus1_jne", "call_glob4626bc_unlock",
                          "mov_eax_edx_pops_ret"])

    def test_fflush_451beb(self):
        # slice 582: flush gate 451beb + proper flush 455c0c paths
        fg = assets.fflush_gate_451beb
        self.assertEqual(fg(0),
                         {"branch": "null_flush_all_ret0",
                          "steps": ["test_eax_jne",
                                    "call456066_flush_all",
                                    "xor_eax_ret0"], "ret": 0})
        self.assertEqual((fg(0x9000)["branch"], fg(0x9000)["ret"]),
                         ("nonnull_jmp455c0c", None))
        ff = assets.fflush_455c0c
        wd = ff(0x10, 0x02, 0x8000, 5, [5], 0)
        self.assertEqual((wd["branch"], wd["ret"], wd["flag_d_new"],
                          wd["cursor0_new"], wd["bufcount4_new"]),
                         ("flush_write_done", 0, 0, 0x8000, 0))
        self.assertEqual(ff(0x10, 0x02, 0x8000, 5, [2, 3], 0)["branch"],
                         "flush_write_done")
        we = ff(0x10, 0x02, 0x8000, 5, [0xFFFFFFFF], 0)
        self.assertEqual((we["branch"], we["ret"], we["flag_c_new"]),
                         ("flush_write_err", 0xFFFFFFFF, 0x22))
        w0 = ff(0x10, 0x02, 0x8000, 5, [0], 0)
        self.assertEqual(w0["branch"], "flush_write_err")
        self.assertIn("call45514d_errno0c", w0["steps"])
        nc = ff(0x10, 0x00, 0x8000, 5, [5], 0)
        self.assertEqual(nc["branch"], "flush_write_done")
        self.assertNotIn("call45623b_write", nc["steps"])
        self.assertEqual(ff(0x10, 0x02, 0, 5, [5], 0)["branch"],
                         "flush_write_done")
        rd = ff(0x00, 0x10, 0x8000, 5, [], 0x100)
        self.assertEqual((rd["branch"], rd["ret"], rd["flag_c_new"]),
                         ("flush_read_done", 0, 0))
        rs = ff(0x00, 0x10, 0x8000, 5, [], 0xFFFFFFFF)
        self.assertEqual((rs["branch"], rs["ret"], rs["flag_c_new"]),
                         ("flush_read_seek_fail", 0xFFFFFFFF, 0x20))
        self.assertEqual(ff(0x20, 0x10, 0x8000, 5, [], 0xFFFFFFFF)
                         ["branch"], "flush_read_done")
        self.assertEqual(ff(0x00, 0x10, 0, 5, [], 0xFFFFFFFF)["branch"],
                         "flush_read_done")
        self.assertEqual(ff(0x00, 0x10, 0x8000, 0, [], 0xFFFFFFFF)["ret"],
                         0)

    def test_writelow_45623b(self):
        # slice 583: low write 45623b (lseek-end/hook/direct full/partial/zero)
        wl = assets.write_low_45623b
        fu = wl(3, 0x8000, 5, 0x9000, 0x00, 0, False, 0, 0, 1, 5, 0xEE)
        self.assertEqual((fu["branch"], fu["ret"], fu["handle"]),
                         ("write_full", 5, 0x9000))
        self.assertEqual(wl(3, 0x8000, 5, 0x9000, 0x80, 0, False, 0, 0, 1,
                            5, 0xEE)["branch"], "write_full")
        lf = wl(3, 0x8000, 5, 0x9000, 0x80, 0xFFFFFFFF, False, 0, 0, 1, 5,
                0x1234)
        self.assertEqual((lf["branch"], lf["ret"]),
                         ("lseek_end_fail_errno", 0x1234))
        self.assertIn("call453fe8_errno", lf["steps"])
        hk = wl(3, 0x8000, 5, 0x9000, 0x00, 0, True, 1, 0x77, 1, 5, 0xEE)
        self.assertEqual((hk["branch"], hk["ret"]), ("hook_write", 0x77))
        self.assertEqual(wl(3, 0x8000, 5, 0x9000, 0x00, 0, True, 0, 0x77,
                            1, 5, 0xEE)["branch"], "write_full")
        self.assertEqual(wl(3, 0x8000, 5, 0x9000, 0x00, 0, False, 0, 0, 0,
                            5, 0x55)["branch"], "write_zero_errno")
        self.assertEqual(wl(3, 0x8000, 5, 0x9000, 0x00, 0, False, 0, 0, 0,
                            5, 0x55)["ret"], 0x55)
        pt = wl(3, 0x8000, 5, 0x9000, 0x00, 0, False, 0, 0, 1, 3, 0xEE)
        self.assertEqual((pt["branch"], pt["ret"]),
                         ("write_partial_errno12", 3))
        self.assertIn("call45514d_errno0c", pt["steps"])

    def test_lseekrel_455d47(self):
        # slice 584: lseek wrapper 455d47 (generic offset/whence, errno on -1)
        lk = assets.lseek_rel_455d47
        ok = lk(3, -5, 1, 0x9000, 0x1000)
        self.assertEqual((ok["branch"], ok["ret"], ok["handle"],
                          ok["offset"], ok["whence"]),
                         ("lseek_done", 0x1000, 0x9000, 0xFFFFFFFB, 1))
        self.assertEqual(ok["steps"],
                         ["push_ecx_esi", "mov_esi_ecx_args",
                          "load_handle_table", "call4626b8_lock",
                          "push_args_lseek", "call45b4b4_lseek",
                          "call4626bc_unlock", "cmp_minus1_jne",
                          "mov_eax_ebx_ret"])
        fl = lk(3, -5, 1, 0x9000, 0xFFFFFFFF)
        self.assertEqual((fl["branch"], fl["ret"]),
                         ("lseek_fail_errno", 0xFFFFFFFF))
        self.assertIn("call453fe8_errno", fl["steps"])
        self.assertIn("call4626bc_unlock", fl["steps"])
        self.assertNotIn("call453fe8_errno", ok["steps"])
        self.assertEqual(lk(3, 0, 2, 0x9000, 0)["ret"], 0)

    def test_iatthunks_45b4a2(self):
        # slice 585: KERNEL32 IAT thunks WriteFile/SetFilePointer
        self.assertEqual(assets.iat_writefile_45b4a2(0x77),
                         {"steps": ["jmp_iat47356c_writefile"],
                          "iat_slot": 0x47356C,
                          "import": "KERNEL32.WriteFile", "ret": 0x77})
        self.assertEqual(assets.iat_setfilepointer_45b4b4(0x1000),
                         {"steps": ["jmp_iat473544_setfilepointer"],
                          "iat_slot": 0x473544,
                          "import": "KERNEL32.SetFilePointer",
                          "ret": 0x1000})
        self.assertEqual(assets.iat_writefile_45b4a2(0xFFFFFFFF)["ret"],
                         0xFFFFFFFF)
        self.assertEqual(assets.iat_setfilepointer_45b4b4(0)["ret"], 0)

    def test_streamflags_458f8a(self):
        # slice 586: stream flags getter 458f8a + setter 458fdf
        sf = assets.stream_flags_458f8a
        self.assertEqual((sf(5, 3, 0x1234, 0x12, 0)["branch"],
                          sf(5, 3, 0x1234, 0x12, 0)["ret"]),
                         ("out_of_range_ret0", 0))
        self.assertEqual(sf(3, 3, 0x1234, 0x12, 0)["branch"],
                         "out_of_range_ret0")
        self.assertEqual((sf(4, 10, 0x1234, 0x12, 0)["branch"],
                          sf(4, 10, 0x1234, 0x12, 0)["ret"]),
                         ("direct_flags", 0x1234))
        self.assertEqual(sf(2, 10, 0x4001, 0x40, 9)["branch"],
                         "already_init_flags")
        self.assertEqual(sf(2, 10, 0x4001, 0x40, 9)["ret"], 0x4001)
        ok = sf(1, 10, 0x0001, 0x00, 0)
        self.assertEqual((ok["branch"], ok["ret"], ok["entry_byte1_new"]),
                         ("init_ran_flags", 0x4001, 0x40))
        er = sf(3, 10, 0x0001, 0x00, 7)
        self.assertEqual((er["branch"], er["ret"], er["entry_byte1_new"]),
                         ("init_ran_error_bit", 0x6001, 0x60))
        ss = assets.stream_flags_set_458fdf
        self.assertEqual(ss(2, 0x1234, 0x9000),
                         {"steps": ["push_ebx", "or_dh_40",
                                    "store_table_entry", "pop_ret"],
                          "stored_value": 0x5234, "entry_index": 2,
                          "ret": 0x9000})

    def test_streaminit_458f49(self):
        # slice 587: stream init 458f49 (GetFileType==2) + IAT thunk
        si = assets.stream_init_458f49
        ch = si(1, 0x9000, 2)
        self.assertEqual((ch["branch"], ch["ret"], ch["handle"]),
                         ("char_device_ret1", 1, 0x9000))
        self.assertEqual(ch["steps"][-1], "mov_eax_1_pops_ret")
        nc = si(1, 0x9000, 1)
        self.assertEqual((nc["branch"], nc["ret"]),
                         ("not_char_ret0", 0))
        self.assertEqual(si(1, 0x9000, 0xFFFFFFFF)["branch"],
                         "not_char_ret0")
        self.assertEqual(si(1, 0x9000, 3)["ret"], 0)
        self.assertEqual(assets.iat_getfiletype_45b58c(2),
                         {"steps": ["jmp_iat4734fc_getfiletype"],
                          "iat_slot": 0x4734FC,
                          "import": "KERNEL32.GetFileType", "ret": 2})

    def test_iofwd_4544b7(self):
        # slice 588: FILETIME conversion forwarders 4544b7/4544d9
        f1 = assets.io_local_dos_4544b7(0xAAAA, 0xBBBB, 0xCCCC, 0x77)
        self.assertEqual(f1,
                         {"steps": ["push_ecx_esi_sub8_local",
                                    "call45b4d2_filetimetolocal_discard",
                                    "call45b4cc_filetimetodos"],
                          "eax_in": 0xAAAA, "edx_in": 0xBBBB,
                          "ebx_in": 0xCCCC, "ret": 0x77})
        f2 = assets.io_dos_local_4544d9(0x12345678, 0xABCDEF01, 0x99)
        self.assertEqual(f2,
                         {"steps": ["push_ecx_sub8_local",
                                    "push_local_dxword_axword",
                                    "call45b4c6_dostofiletime_discard",
                                    "call45b4c0_localtofiletime"],
                          "ax_word": 0x5678, "dx_word": 0xEF01,
                          "ret": 0x99})
        self.assertEqual(assets.io_dos_local_4544d9(0x5000, 0x6000, 0)
                         ["ret"], 0)

    def test_statfill_454501(self):
        # slice 589: stat fill 454501 (FILETIME->DOS + field copies)
        sf = assets.stat_fill_454501(0x8000, 0x41, 0xDEADBEEF, 0x77)
        self.assertEqual(sf,
                         {"steps": ["push_regs", "lea_dst_time_date_ptrs",
                                    "call4544b7_filetime_to_dos",
                                    "store_dst15_srcbyte0", "mov_ebx_ff",
                                    "copy_src20_to_dst1a",
                                    "call444b74_dst1e",
                                    "clear_dst11d_byte"],
                          "dos_time_ptr": 0x8016, "dos_date_ptr": 0x8018,
                          "stores": {0x15: 0x41, 0x1A: 0xDEADBEEF,
                                     0x11D: 0}, "ret": 0x77})
        self.assertEqual(assets.stat_fill_454501(0x8000, 0x1FF, 0, 0)
                         ["stores"][0x15], 0xFF)
        self.assertEqual(assets.stat_fill_454501(0, 0, 0, 0xFFFFFFFF)
                         ["ret"], 0xFFFFFFFF)

    def test_lockacq_45453c(self):
        # slice 590: acquire loop 45453c + FindNextFileA thunk
        la = assets.lock_acquire_45453c
        ex = la(0x80, 0x80, [])
        self.assertEqual((ex["branch"], ex["ret"], ex["state_new"]),
                         ("held_ret1_existing", 1, 0x80))
        self.assertNotIn("store_state_80", ex["steps"])
        ia = la(0, 0x80, [])
        self.assertEqual((ia["branch"], ia["ret"], ia["state_new"]),
                         ("held_ret1_after_init", 1, 0x80))
        aw = la(0x01, 0x80, [(1, 0x81)])
        self.assertEqual((aw["branch"], aw["ret"], aw["waits"],
                          aw["state_new"]),
                         ("acquired_ret1_after_wait", 1, 1, 0x81))
        gu = la(0x01, 0x80, [(0, 0x01)])
        self.assertEqual((gu["branch"], gu["ret"], gu["state_new"]),
                         ("wait_gave_up_ret0", 0, 0x01))
        ri = la(0x01, 0x80, [(1, 0x00), (1, 0x80)])
        self.assertEqual((ri["branch"], ri["waits"], ri["state_new"]),
                         ("acquired_ret1_after_wait", 1, 0x80))
        self.assertIn("store_state_80_loop", ri["steps"])
        ex2 = la(0x01, 0x80, [(1, 0x02)])
        self.assertEqual((ex2["branch"], ex2["ret"]),
                         ("inputs_exhausted", None))
        self.assertEqual(assets.iat_findnextfilea_45b598(1),
                         {"steps": ["jmp_iat4734dc_findnextfilea"],
                          "iat_slot": 0x4734DC,
                          "import": "KERNEL32.FindNextFileA", "ret": 1})

    def test_strncpy_444b74(self):
        # slice 591: bounded copy 444b74 (dec-first, min(len,count-1))
        sn = assets.strncpy_444b74
        r1 = sn(0x9000, [0x41, 0x42, 0x43, 0x44], 3)
        self.assertEqual((r1["copied"], r1["copied_len"],
                          r1["nul_offset"], r1["ret"]),
                         (b"AB", 2, 2, 0x9000))
        self.assertEqual(sn(0x9000, [0x41, 0x42], 5)["copied"], b"AB")
        self.assertEqual(sn(0x9000, [0x41, 0x42, 0x43, 0x44], 1)["copied"],
                         b"")
        self.assertEqual(sn(0x9000, [0x41, 0x42, 0x43, 0x44], 1)
                         ["nul_offset"], 0)
        self.assertEqual(sn(0x9000, [0x41, 0x42, 0x43, 0x44], 4)["copied"],
                         b"ABC")
        self.assertEqual(sn(0x9000, [0x41, 0x42], 0)["copied"], b"AB")
        self.assertEqual(sn(0x9000, [], 10)["copied"], b"")
        self.assertEqual(sn(0x9000, [0x41, 0x00, 0x42], 10)["copied"], b"A")

    def test_formatterhead_45456a(self):
        # slice 592: formatter entry/scan 45456a (head only; %n/conv seams)
        fh = assets.formatter_head_45456a
        e = fh([], 0x78, 7)
        self.assertEqual((e["branch"], e["cb_chars"], e["ret"]),
                         ("end_ret_count", [], 7))
        ab = fh([0x41, 0x42], 0x78, 2)
        self.assertEqual((ab["branch"], ab["cb_chars"], ab["ret"]),
                         ("end_ret_count", [0x41, 0x42], 2))
        pe = fh([0x25], 0, 3)
        self.assertEqual((pe["branch"], pe["cb_chars"], pe["ret"]),
                         ("percent_empty_end", [], 3))
        pn = fh([0x25], 0x6E, 3)
        self.assertEqual((pn["branch"], pn["ret"]),
                         ("percent_n_seam", None))
        cv = fh([0x25, 0x78], 0x78, 3)
        self.assertEqual((cv["branch"], cv["ret"]),
                         ("conversion_seam", None))
        ap = fh([0x41, 0x25], 0x6E, 3)
        self.assertEqual((ap["branch"], ap["cb_chars"]),
                         ("percent_n_seam", [0x41]))

    def test_percentn_4545dd(self):
        # slice 593: %n handler 4545dd (A=20,B=10,D=80; C=40 irrelevant)
        pn = assets.percent_n_4545dd
        C = 0x12345678
        r = pn(0xA0, C, 0x1000)
        self.assertEqual((r["branch"], r["width"], r["cell_new"],
                          r["stored_value"]),
                         ("a_far_dword", "dword", 0x1008, C))
        r = pn(0x20, C, 0x1000)
        self.assertEqual((r["branch"], r["cell_new"], r["stored_value"]),
                         ("a_near_dword", 0x1004, C))
        r = pn(0x60, C, 0x1000)
        self.assertEqual(r["branch"], "a_near_dword")
        r = pn(0x90, C, 0x1000)
        self.assertEqual((r["branch"], r["width"], r["cell_new"],
                          r["stored_value"]),
                         ("b_far_word", "word", 0x1008, 0x5678))
        r = pn(0x10, C, 0x1000)
        self.assertEqual((r["branch"], r["cell_new"], r["stored_value"]),
                         ("b_near_word", 0x1004, 0x5678))
        r = pn(0x50, C, 0x1000)
        self.assertEqual(r["branch"], "b_near_word")
        r = pn(0x80, C, 0x1000)
        self.assertEqual((r["branch"], r["cell_new"], r["stored_value"]),
                         ("plain_far_dword", 0x1008, C))
        r = pn(0x00, C, 0x1000)
        self.assertEqual((r["branch"], r["cell_new"], r["stored_value"]),
                         ("plain_near_dword", 0x1004, C))
        r = pn(0x40, C, 0x1000)
        self.assertEqual(r["branch"], "plain_near_dword")

    def test_specparse_454909(self):
        # slice 594: spec parser 454909 (width/star/prec/length flags)
        sp = assets.spec_parse_454909
        S = lambda s: [ord(c) for c in s]
        r = sp(S("5x"), 0, 0, 0, 0x2000)
        self.assertEqual((r["width"], r["prec"], r["flags14_new"],
                          r["ret_index"], r["pad16"], r["pad17"]),
                         (5, 0xFFFFFFFF, 0, 1, 0x20, 0))
        r = sp(S("12.3d"), 0, 0, 0, 0x2000)
        self.assertEqual((r["width"], r["prec"], r["ret_index"]),
                         (12, 3, 4))
        r = sp(S("*d"), 0, (-7) & 0xFFFFFFFF, 0, 0x2000)
        self.assertEqual((r["width"], r["flags14_new"], r["cell_new"],
                          r["ret_index"]), (7, 8, 0x2004, 1))
        r = sp(S("*d"), 0, 9, 0, 0x2000)
        self.assertEqual((r["width"], r["flags14_new"]), (9, 0))
        r = sp(S(".*d"), 0, 0, (-2) & 0xFFFFFFFF, 0x2000)
        self.assertEqual((r["prec"], r["ret_index"], r["cell_new"]),
                         (0xFFFFFFFF, 2, 0x2004))
        r = sp(S(".*d"), 0, 0, 9, 0x2000)
        self.assertEqual(r["prec"], 9)
        r = sp(S(".25hd"), 0, 0, 0, 0x2000)
        self.assertEqual((r["prec"], r["flags14_new"], r["ret_index"]),
                         (25, 0x10, 4))
        r = sp(S(".d"), 0, 0, 0, 0x2000)
        self.assertEqual((r["prec"], r["ret_index"]), (0, 1))
        r = sp(S("ld"), 0, 0, 0, 0x2000)
        self.assertEqual((r["flags14_new"], r["ret_index"]), (0x20, 1))
        r = sp(S("wd"), 0, 0, 0, 0x2000)
        self.assertEqual(r["flags14_new"], 0x20)
        r = sp(S("Fd"), 0, 0, 0, 0x2000)
        self.assertEqual((r["flags14_new"], r["ret_index"]), (0x80, 1))
        r = sp(S("Nd"), 0, 0, 0, 0x2000)
        self.assertEqual(r["flags14_new"], 0x40)
        r = sp(S("Ld"), 0, 0, 0, 0x2000)
        self.assertEqual(r["flags14_new"], 0x40)
        r = sp(S("d"), 0x01, 0, 0, 0x2000)
        self.assertEqual((r["width"], r["prec"], r["flags14_new"],
                          r["ret_index"]), (0, 0xFFFFFFFF, 1, 0))
        r = sp(S("5*d"), 0, 9, 0, 0x2000)
        self.assertEqual((r["width"], r["cell_new"], r["ret_index"]),
                         (5, 0x2000, 1))

    def test_flagsparse_454a47(self):
        # slice 595: flags sub-parser 454a47 (- # + space 0)
        fp = assets.flags_parse_454a47
        S = lambda s: [ord(c) for c in s]
        r = fp(S("-d"))
        self.assertEqual((r["flags14"], r["ret_index"], r["pad16"]),
                         (0x08, 1, 0x20))
        self.assertEqual(fp(S("#d"))["flags14"], 0x01)
        self.assertEqual(fp(S("+d"))["flags14"], 0x04)
        r = fp(S("+ d"))
        self.assertEqual((r["flags14"], r["ret_index"]), (0x04, 2))
        r = fp(S(" +d"))
        self.assertEqual(r["flags14"], 0x04)
        r = fp(S(" -#0d"))
        self.assertEqual((r["flags14"], r["pad16"], r["ret_index"]),
                         (0x0B, 0x30, 4))
        r = fp(S("0d"))
        self.assertEqual((r["flags14"], r["pad16"], r["ret_index"]),
                         (0, 0x30, 1))
        r = fp(S("d"))
        self.assertEqual((r["flags14"], r["ret_index"]), (0, 0))
        self.assertEqual(fp(S("+-d"))["flags14"], 0x0C)
        self.assertEqual(fp(S("  d"))["flags14"], 0x02)

    def test_convhead_454706(self):
        # slice 596: conversion head 454706 (454c47 seam, pad/prefix/zero)
        ch = assets.conversion_head_454706
        r = ch(0x77, 0x08, 0x20, 5, [0x61, 0x62], 2)
        self.assertEqual((r["pads_emitted"], r["prefix_emitted"],
                          r["zeros_emitted"], r["field10c_new"],
                          r["ret454c47"]),
                         (0, [0x61, 0x62], 2, 0xFFFFFFFF, 0x77))
        r = ch(0, 0, 0x78, 5, [0x63], 0)
        self.assertEqual((r["pads_emitted"], r["zeros_emitted"],
                          r["field10c_new"]), (0, 0, 0xFFFFFFFF))
        r = ch(0, 0, 0x20, 3, [], 1)
        self.assertEqual((r["pads_emitted"], r["width104_new"],
                          r["zeros_emitted"]), (3, 0xFFFFFFFF, 1))
        r = ch(0, 0, 0x20, 0, [], 0)
        self.assertEqual(r["pads_emitted"], 0)
        r = ch(0, 0, 0x20, 0xFFFFFFFF, [], 0)
        self.assertEqual(r["pads_emitted"], 0)
        r = ch(0, 0, 0x78, 9, [0x41, 0x00, 0x42], 3)
        self.assertEqual((r["prefix_emitted"], r["zeros_emitted"]),
                         ([0x41], 3))

    def test_convdispatch_454c47(self):
        # slice 597: convert dispatch head 454c47 (fetch groups, prec gate)
        cd = assets.convert_dispatch_head_454c47
        r = cd(0x78, 0x20, 0xFFFFFFFF, 0x3000, 0x30)
        self.assertEqual((r["group"], r["fetch_kind"], r["cell_new"],
                          r["flags14_new"], r["pad16_new"], r["field_c"]),
                         ("unsigned_fetch", "dword_long", 0x3004, 0x20,
                          0x30, 0))
        r = cd(0x75, 0x10, 5, 0x3000, 0x30)
        self.assertEqual((r["fetch_kind"], r["cell_new"],
                          r["flags14_new"], r["pad16_new"]),
                         ("word_short", 0x3004, 0x10, 0x20))
        r = cd(0x58, 0x00, 0xFFFFFFFF, 0x3000, 0x30)
        self.assertEqual((r["group"], r["fetch_kind"]), 
                         ("unsigned_fetch", "dword_plain"))
        r = cd(0x64, 0x20, 0xFFFFFFFF, 0x3000, 0x30)
        self.assertEqual((r["group"], r["fetch_kind"], r["cell_new"],
                          r["flags14_new"]),
                         ("signed", None, 0x3000, 0x20))
        r = cd(0x69, 0x00, 9, 0x3000, 0x30)
        self.assertEqual((r["group"], r["pad16_new"]), ("signed", 0x20))
        r = cd(0x6F, 0x20, 5, 0x3000, 0x30)
        self.assertEqual((r["group"], r["cell_new"], r["pad16_new"]),
                         ("skip", 0x3000, 0x30))
        self.assertEqual(cd(0x73, 0, 0, 0x3000, 0x20)["group"], "skip")
        self.assertEqual(cd(0x71, 0, 0, 0x3000, 0x20)["group"], "skip")
        r = cd(0x78, 0x26, 0xFFFFFFFF, 0x3000, 0x30)
        self.assertEqual(r["flags14_new"], 0x20)
        r = cd(0x75, 0x06, 0xFFFFFFFF, 0x3000, 0x30)
        self.assertEqual((r["fetch_kind"], r["flags14_new"]),
                         ("dword_plain", 0x00))

    def test_convtail_4547b5(self):
        # slice 598: conversion tail 4547b5 (rightpad/emit/leftadjust)
        ct = assets.conversion_tail_4547b5
        r = ct(0x00, 0x78, 2, 0x64, 3, [0x41, 0x42, 0x43])
        self.assertEqual((r["right_pads"], r["emitted"], r["len108_new"],
                          r["left_spaces"], r["width104_new"]),
                         (2, [0x41, 0x42, 0x43], 0xFFFFFFFF, 0,
                          0xFFFFFFFF))
        r = ct(0x28, 0x78, 2, 0x73, 2, [0x41, 0, 0x42, 0])
        self.assertEqual((r["right_pads"], r["emitted"],
                          r["left_spaces"]), (0, [0x41, 0x42], 2))
        r = ct(0x00, 0x20, 5, 0x53, 2, [0x58, 0x59])
        self.assertEqual((r["right_pads"], r["emitted"]),
                         (0, [0x58, 0x59]))
        r = ct(0x08, 0x78, 0, 0x64, 1, [0x39])
        self.assertEqual((r["left_spaces"], r["emitted"]), (0, [0x39]))
        r = ct(0x08, 0x78, 0xFFFFFFFF, 0x64, 0, [])
        self.assertEqual((r["left_spaces"], r["emitted"]), (0, []))
        r = ct(0x08, 0x20, 3, 0x64, 1, [0x37])
        self.assertEqual((r["right_pads"], r["left_spaces"],
                          r["width104_new"]), (0, 3, 0xFFFFFFFF))

    def test_seconddispatch_454ceb(self):
        # slice 599: second dispatch 454ceb char->body routing
        sd = assets.second_dispatch_454ceb
        exp = {0x65: "454dd8_float_exp", 0x47: "454dd8_float_exp",
               0x67: "454dd8_float_exp", 0x46: "454da6_float_fixed",
               0x66: "454da6_float_fixed", 0x6F: "454dee_octal",
               0x50: "454f92_pointer", 0x70: "454f92_pointer",
               0x53: "454e83_string", 0x73: "454e83_string",
               0x75: "454f6f_unsigned", 0x58: "454f4c_hex",
               0x78: "454f4c_hex", 0x64: "454e32_signed",
               0x69: "454e32_signed", 0x63: "455029_char"}
        for ch, body in exp.items():
            self.assertEqual(sd(ch)["body"], body)
        for ch in (0x45, 0x68, 0x74, 0x71, 0x25, 0x51, 0x61):
            self.assertEqual(sd(ch)["body"], "455055_default")

    def test_signedbody_454e32(self):
        # slice 600: signed body 454e32 (long/short/plain converter pick)
        sb = assets.signed_body_454e32
        r = sb(0x20, 0x4000, 0xDEADBEEF, 0x8000)
        self.assertEqual((r["branch"], r["kind"], r["callee"],
                          r["cell_new"], r["eax_arg"]),
                         ("long_call458ea6", "dword_long", 0x458EA6,
                          0x4004, 0xDEADBEEF))
        r = sb(0x10, 0x4000, 0xDEADBEEF, 0x8000)
        self.assertEqual((r["kind"], r["callee"], r["eax_arg"]),
                         ("word_short_sx", 0x458EA6, 0xFFFF8000))
        self.assertEqual(sb(0x10, 0x4000, 0, 0x7FFF)["eax_arg"], 0x7FFF)
        r = sb(0x00, 0x4000, 0x12345678, 0x8000)
        self.assertEqual((r["kind"], r["callee"], r["eax_arg"]),
                         ("dword_plain", 0x458E0A, 0x12345678))
        r = sb(0x30, 0x4000, 0xABC, 0x8000)
        self.assertEqual((r["branch"], r["eax_arg"]),
                         ("long_call458ea6", 0xABC))

    def test_commontail_454e0c(self):
        # slice 601: common tail 454e0c (prec0+first'0' suppress)
        ct = assets.common_tail_454e0c
        r = ct(0, 0x30, 0x1234)
        self.assertEqual((r["branch"], r["store_nul"], r["ret"]),
                         ("zero_suppressed", True, 0x1234))
        r = ct(0, 0x35, 0x1234)
        self.assertEqual((r["branch"], r["store_nul"]),
                         ("skip_store", False))
        r = ct(5, 0x30, 0x99)
        self.assertEqual((r["branch"], r["store_nul"], r["ret"]),
                         ("skip_store", False, 0x99))
        r = ct(0xFFFFFFFF, 0x30, 0)
        self.assertEqual(r["branch"], "skip_store")
        r = ct(0, 0x00, 7)
        self.assertEqual((r["branch"], r["ret"]), ("skip_store", 7))

    def test_octalbody_454dee(self):
        # slice 602: octal body 454dee (# prefix + radix8 call)
        ob = assets.octal_body_454dee
        r = ob(0x01, 0x5000, 0xABC, 0x77)
        self.assertEqual((r["prefix_zero_written"], r["edi_new"],
                          r["eax_arg"], r["radix"], r["ret"]),
                         (True, 0x5001, 0xABC, 8, 0x77))
        r = ob(0x00, 0x5000, 0xABC, 0x77)
        self.assertEqual((r["prefix_zero_written"], r["edi_new"]),
                         (False, 0x5000))
        r = ob(0xFE, 0x5000, 0, 0)
        self.assertEqual(r["prefix_zero_written"], False)
        r = ob(0x03, 0x5000, 0, 0)
        self.assertEqual(r["prefix_zero_written"], True)

    def test_posttail_45507e(self):
        # slice 603: post tail 45507e (sign prefix, len fields, pad-star)
        pt = assets.post_tail_45507e
        r = pt(0, 0x2D, 0x02, 3, 5, 9, 0x20, 0x64, 0)
        self.assertEqual((r["prefix17"], r["len8_new"], r["field_c_new"]),
                         (None, 3, 9))
        r = pt(1, 0x2D, 0x00, 4, 2, 9, 0x20, 0x64, 1)
        self.assertEqual((r["prefix17"], r["eax_len"], r["len8_new"],
                          r["field_c_new"], r["store18_zero"]),
                         (0x2D, 3, 3, 9, True))
        r = pt(1, 0x35, 0x02, 2, 5, 9, 0x20, 0x64, 1)
        self.assertEqual((r["prefix17"], r["field_c_new"],
                          r["len8_new"]), (0x20, 3, 2))
        r = pt(1, 0x35, 0x04, 2, 5, 9, 0x20, 0x64, 1)
        self.assertEqual(r["prefix17"], 0x2B)
        r = pt(1, 0x35, 0x00, 2, 5, 9, 0x20, 0x64, 1)
        self.assertEqual((r["prefix17"], r["store18_zero"]),
                         (None, False))
        r = pt(1, 0x35, 0x06, 2, 5, 9, 0x2A, 0x64, 1)
        self.assertEqual((r["prefix17"], r["flags14_new"],
                          r["eax_total_seam"]), (0, 0x00, 6))
        r = pt(1, 0x35, 0x00, 2, 0xFFFFFFFF, 9, 0x20, 0x63, 1)
        self.assertEqual((r["len8_new"], r["field_c_new"]), (2, 9))

    def test_widthtail_45511f(self):
        # slice 604: width tail 45511f (remaining width + ret ptr)
        wt = assets.width_tail_45511f
        r = wt(1, 2, 3, 10, 0x9000)
        self.assertEqual((r["total_len"], r["remaining_width"],
                          r["ret"]), (6, 4, 0x9000))
        r = wt(1, 2, 3, 3, 0x9000)
        self.assertEqual(r["remaining_width"], 0xFFFFFFFD)
        r = wt(0, 0, 0, 0, 0x9000)
        self.assertEqual((r["total_len"], r["remaining_width"]),
                         (0, 0))
        r = wt(0xFFFFFFFF, 1, 1, 0, 0x9000)
        self.assertEqual((r["total_len"], r["remaining_width"]),
                         (1, 0xFFFFFFFF))

    def test_chardefault_455029(self):
        # slice 605: char/default bodies 455029/455055 (1-byte outputs)
        cd = assets.char_default_bodies_455029
        r = cd("char", 0x41, 0x63, 0xFF, 10, 0x1000)
        self.assertEqual((r["out_byte"], r["out_len8_new"],
                          r["flags14_new"], r["esp0_new"], r["eax_ret"],
                          r["width4_new"], r["cell_new"]),
                         (0x41, 1, 0xF9, 0, 1, 10, 0x1004))
        r = cd("default", 0x41, 0x25, 0xFF, 10, 0x1000)
        self.assertEqual((r["out_byte"], r["width4_new"],
                          r["cell_new"], r["flags14_new"]),
                         (0x25, 0, 0x1000, 0xF9))
        self.assertEqual(cd("char", 0x1FF, 0x63, 0x06, 0, 0)
                         ["out_byte"], 0xFF)
        self.assertEqual(cd("default", 0, 0x71, 0x06, 7, 0)
                         ["flags14_new"], 0x00)

    def test_hexunsigned_454f4c(self):
        # slice 606: hex/unsigned head 454f4c (0x prefix, radix, %X upper)
        hu = assets.hex_unsigned_head_454f4c
        r = hu("hex", 0x01, 0x78, 0x1234, 0x77)
        self.assertEqual((r["radix"], r["prefix_bytes"], r["uppercase"],
                          r["eax_arg"], r["ret"]),
                         (16, (0x30, 0x78, 0), False, 0x1234, 0x77))
        r = hu("hex", 0x01, 0x58, 0x1234, 0x77)
        self.assertEqual((r["prefix_bytes"], r["uppercase"]),
                         ((0x30, 0x58, 0), True))
        self.assertEqual(hu("hex", 0x01, 0x78, 0, 0)["prefix_bytes"],
                         None)
        self.assertEqual(hu("hex", 0x00, 0x78, 0x1234, 0)["prefix_bytes"],
                         None)
        r = hu("unsigned", 0x01, 0x75, 42, 0x55)
        self.assertEqual((r["radix"], r["prefix_bytes"], r["ret"]),
                         (10, None, 0x55))

    def test_pointerbody_454f92(self):
        # slice 607: pointer body 454f92 (width defaults, far seg:off)
        pb = assets.pointer_body_454f92
        r = pb(0, 0x00, 0x70, 0x1234, 0xABCD, 0x6000)
        self.assertEqual((r["width4_new"], r["cell_new"], r["far"],
                          r["colon_written"], r["calls454aed"],
                          r["uppercase"]),
                         (8, 0x6004, False, False, [0x454AED], False))
        r = pb(0, 0x80, 0x50, 0x1234, 0x1ABCD, 0x6000)
        self.assertEqual((r["width4_new"], r["cell_new"], r["far"],
                          r["colon_written"], r["seg_arg"],
                          r["uppercase"], r["flags14_new"]),
                         (13, 0x6008, True, True, 0xABCD, True, 0x80))
        self.assertEqual(pb(5, 0x80, 0x70, 0, 0, 0x6000)["width4_new"], 5)
        self.assertEqual(pb(0, 0x86, 0x70, 0, 0, 0)["flags14_new"], 0x80)

    def test_stringbody_454e83(self):
        # slice 608: string body 454e83 (far/near fetch, S/s len select)
        sb = assets.string_body_454e83
        r = sb(0xA0, 0x73, 0x1234, 0x5678, 0, 0x7000, 0x2000, 0x41, 7, 5)
        self.assertEqual((r["es_mode"], r["ecx_source"], r["cell_new"],
                          r["flags14_new"], r["branch"], r["eax_value"]),
                         ("far_seg", "arg_off", 0x2008, 0xA0,
                          "s_wide_len454aca", 7))
        r = sb(0x80, 0x73, 0, 0, 0, 0x7000, 0x2000, 0x41, 7, 5)
        self.assertEqual((r["es_mode"], r["ecx_source"], r["branch"],
                          r["eax_value"]),
                         ("ds", "default_buffer",
                          "s_narrow_len454aa6_prec", 5))
        r = sb(0x40, 0x73, 0, 0, 0x9000, 0x7000, 0x2000, 0x41, 7, 5)
        self.assertEqual((r["es_mode"], r["ecx_source"], r["cell_new"]),
                         ("ds", "arg_ptr", 0x2004))
        r = sb(0x00, 0x73, 0, 0, 0, 0x7000, 0x2000, 0x41, 7, 5)
        self.assertEqual(r["ecx_source"], "default_buffer")
        r = sb(0x20, 0x53, 0, 0, 0x9000, 0x7000, 0x2000, 0x0041, 7, 5)
        self.assertEqual((r["branch"], r["eax_value"], r["ecx_advance"]),
                         ("long_S_firstchar_wide", 0x41, 2))
        r = sb(0x00, 0x53, 0, 0, 0x9000, 0x7000, 0x2000, 0x42, 7, 5)
        self.assertEqual((r["branch"], r["ecx_advance"], r["eax_value"]),
                         ("plain_S_firstchar", 1, 0x42))
        r = sb(0x80, 0x73, 0x1234, 0, 0, 0x7000, 0x2000, 0x41, 7, 5)
        self.assertEqual((r["es_mode"], r["ecx_source"]),
                         ("far_seg", "arg_off"))
        r = sb(0x80, 0x73, 0, 0x5678, 0, 0x7000, 0x2000, 0x41, 7, 5)
        self.assertEqual((r["es_mode"], r["ecx_source"]),
                         ("far_seg", "arg_off"))
        r = sb(0xA6, 0x73, 0x1234, 0x5678, 0, 0x7000, 0x2000, 0x41, 7, 5)
        self.assertEqual(r["flags14_new"], 0xA0)

    def test_widelen_hexword_454aca(self):
        # slice 609: wide-len 454aca + hexword fmt 454aed
        wl = assets.widelen_454aca
        self.assertEqual(wl([0x41, 0x42, 0], 0xFFFFFFFF)["ret_count"], 2)
        self.assertEqual(wl([0x41, 0x42, 0], 1)["ret_count"], 1)
        self.assertEqual(wl([0x41, 0x42, 0], 0)["ret_count"], 0)
        self.assertEqual(wl([0], 5)["ret_count"], 0)
        self.assertEqual(wl([0x41, 0x42, 0], 2)["ret_count"], 2)
        hw = assets.hexword_454aed
        r = hw(4, b"AB")
        self.assertEqual(r["field_bytes"], b"00AB\x00")
        self.assertEqual(hw(8, b"12345678")["field_bytes"],
                         b"12345678\x00")
        self.assertEqual(hw(4, b"ABCD")["field_bytes"], b"ABCD\x00")
        self.assertEqual(hw(4, b"")["field_bytes"], b"0000\x00")

    def test_upperpass_455130(self):
        # slice 610: uppercase pass 455130 (in-place until NUL)
        up = assets.uppercase_pass_455130
        r = up([0x61, 0x62, 0, 0x63], [0x41, 0x42])
        self.assertEqual((r["out_bytes"], r["transformed_count"]),
                         (b"AB\x00", 2))
        r = up([], [])
        self.assertEqual((r["out_bytes"], r["transformed_count"]),
                         (b"\x00", 0))
        r = up([0x61, 0x62], [0x41, 0x42])
        self.assertEqual(r["out_bytes"], b"AB\x00")
        r = up([0x61], [0x141])
        self.assertEqual(r["out_bytes"], b"A\x00")

    def test_toupper_453d1e(self):
        # slice 611: toupper 453d1e (signed range 61..7a minus 20)
        tu = assets.toupper_453d1e
        self.assertEqual((tu(0x61)["ret"], tu(0x61)["transformed"]),
                         (0x41, True))
        self.assertEqual(tu(0x7A)["ret"], 0x5A)
        self.assertEqual(tu(0x60)["ret"], 0x60)
        self.assertEqual(tu(0x7B)["ret"], 0x7B)
        self.assertEqual(tu(0x41)["ret"], 0x41)
        self.assertEqual(tu(0)["ret"], 0)
        self.assertEqual((tu(0xFFFFFFFF)["ret"],
                          tu(0xFFFFFFFF)["transformed"]),
                         (0xFFFFFFFF, False))

    def test_plainconvert_458e0a(self):
        # slice 612: plain converter 458e0a (radix10 sign wrapper)
        pc = assets.plain_convert_458e0a
        r = pc((-42) & 0xFFFFFFFF, 10)
        self.assertEqual((r["sign_written"], r["magnitude"],
                          r["buf_after_sign_offset"]), (True, 42, 1))
        r = pc(42, 10)
        self.assertEqual((r["sign_written"], r["magnitude"]),
                         (False, 42))
        r = pc((-42) & 0xFFFFFFFF, 16)
        self.assertEqual((r["sign_written"], r["magnitude"]),
                         (False, 0xFFFFFFD6))
        r = pc(0x80000000, 10)
        self.assertEqual((r["sign_written"], r["magnitude"]),
                         (True, 0x80000000))
        r = pc(0, 10)
        self.assertEqual((r["sign_written"], r["magnitude"]),
                         (False, 0))

    def test_digitgen_458dc0(self):
        # slice 613: digit generator 458dc0 (unsigned divmod + reverse)
        dg = assets.digitgen_458dc0
        self.assertEqual(dg(0, 10)["digits"], b"0")
        self.assertEqual(dg(42, 10)["digits"], b"42")
        self.assertEqual(dg(255, 16)["digits"], b"ff")
        self.assertEqual(dg(8, 8)["digits"], b"10")
        self.assertEqual(dg(35, 36)["digits"], b"z")
        self.assertEqual(dg(0xFFFFFFFF, 10)["digits"], b"4294967295")
        self.assertEqual(dg(42, 10)["out_bytes"], b"42\x00")
        self.assertEqual(dg(42, 10)["digits_reversed_temp"], b"24")

    def test_digitgen2_longconv_458e5c(self):
        # slice 614: digitgen twin 458e5c + long converter 458ea6
        d2 = assets.digitgen2_458e5c
        self.assertEqual(d2(42, 10)["digits"], b"42")
        self.assertEqual(d2(255, 16)["digits"], b"ff")
        self.assertEqual(d2(0, 10)["digits"], b"0")
        self.assertEqual(d2(0xFFFFFFFF, 10)["digits"], b"4294967295")
        self.assertEqual(d2(42, 10)["digits"],
                         assets.digitgen_458dc0(42, 10)["digits"])
        lc = assets.long_convert_458ea6
        r = lc((-7) & 0xFFFFFFFF, 10)
        self.assertEqual((r["sign_written"], r["magnitude"],
                          r["buf_after_sign_offset"]), (True, 7, 1))
        r = lc((-7) & 0xFFFFFFFF, 16)
        self.assertEqual((r["sign_written"], r["magnitude"]),
                         (False, 0xFFFFFFF9))
        self.assertEqual(lc(0x80000000, 10)["magnitude"], 0x80000000)

    def test_floatheads_454da6(self):
        # slice 615: float heads 454da6/dd8 (f fetch vs exp routing)
        fh = assets.float_heads_454da6
        r = fh("f", 0x10, 0x8000)
        self.assertEqual((r["branch"], r["callee"], r["cell_new"]),
                         ("fixed_call454b4b", 0x454B4B, 0x8004))
        r = fh("f", 0x00, 0x8000)
        self.assertEqual((r["branch"], r["callee"], r["cell_new"]),
                         ("exp_call454c40", 0x454C40, 0x8000))
        r = fh("f", 0x1F, 0x8000)
        self.assertEqual(r["branch"], "fixed_call454b4b")
        r = fh("exp", 0x00, 0x8000)
        self.assertEqual((r["branch"], r["callee"], r["cell_new"]),
                         ("exp_call454c40", 0x454C40, 0x8000))
        self.assertEqual(fh("exp", 0x10, 0x8000)["branch"],
                         "exp_call454c40")

    def test_floatfixed_454b4b(self):
        # slice 616: float fixed head 454b4b (sign/int/frac/round gate)
        ff = assets.float_fixed_head_454b4b
        r = ff(0x00030000, 0xFFFFFFFF, b"3")
        self.assertEqual((r["prec_new"], r["frac_digits"],
                          r["rounding_needed"], r["out_bytes_preround"]),
                         (4, b"0000", False, b"3.0000"))
        r = ff((-0x00018000) & 0xFFFFFFFF, 2, b"1")
        self.assertEqual((r["sign_written"], r["frac_digits"],
                          r["rounding_needed"], r["out_bytes_preround"]),
                         (True, b"50", False, b"-1.50"))
        r = ff(0x00019999, 2, b"1")
        self.assertEqual((r["frac_digits"], r["rounding_needed"],
                          r["branch"]), (b"59", True,
                                         "rounding_carry_seam"))
        r = ff(0x00018000, 0, b"1")
        self.assertEqual((r["frac_digits"], r["rounding_needed"],
                          r["out_bytes_preround"]),
                         (b"", True, b"1"))
        r = ff(0x00008000, 0xFFFFFFFF, b"0")
        self.assertEqual(r["out_bytes_preround"], b"0.5000")

    def test_roundcarry_454c18(self):
        # slice 617: rounding carry 454c18/bdb (increment + prepend paths)
        rc = assets.rounding_carry_454c18
        self.assertEqual(rc(b"1.59", 0)["out_bytes"], b"1.60")
        self.assertEqual(rc(b"1.99", 0)["out_bytes"], b"2.00")
        r = rc(b"9.99", 0)
        self.assertEqual((r["out_bytes"], r["prepended"]),
                         (b"10.00", True))
        self.assertEqual(rc(b"-1.99", 1)["out_bytes"], b"-2.00")
        self.assertEqual(rc(b"0.95", 0)["out_bytes"], b"0.96")
        r = rc(b"9", 0)
        self.assertEqual((r["out_bytes"], r["prepended"]), (b"10", True))
        self.assertEqual(rc(b"129", 0)["out_bytes"], b"130")

    def test_expthunk_454c40(self):
        # slice 618: exp thunk 454c40 ([462970] init-resolved 459182)
        et = assets.exp_thunk_454c40
        self.assertEqual(et(0x77),
                         {"steps": ["call_ptr_462970"], "slot": 0x462970,
                          "resolved_target": 0x459182,
                          "sibling_slot462974": 0x4592CB,
                          "init_fn": 0x456191, "ret": 0x77})
        self.assertEqual(et(0)["ret"], 0)

    def test_strlen_454aa6(self):
        # slice 619: bounded strlen 454aa6 (NUL first, then limit-eq)
        sl = assets.strlen_454aa6
        self.assertEqual(sl([0x61, 0x62, 0x63, 0], 0xFFFFFFFF)
                         ["ret_count"], 3)
        self.assertEqual(sl([0x61, 0x62, 0x63, 0], 2)["ret_count"], 2)
        self.assertEqual(sl([0x61, 0x62, 0], 0)["ret_count"], 0)
        self.assertEqual(sl([0], 5)["ret_count"], 0)
        self.assertEqual(sl([0x61, 0x62], 5)["ret_count"], 2)
        self.assertEqual(sl([], 5)["ret_count"], 0)

    def test_expcore_459182(self):
        # slice 620: exp core head 459182 (dispatch/fetch/prec defaults)
        ec = assets.exp_core_head_459182
        r = ec(0x67, 0, 0x8000)
        self.assertEqual((r["branch"], r["ebp_val"], r["dl_pushed"],
                          r["prec_new"], r["cell_new"], r["conv_norm"]),
                         ("g_adjust_exp", 1, 0x65, 1, 0x8008, 0x47))
        r = ec(0x47, 5, 0x8000)
        self.assertEqual((r["dl_pushed"], r["prec_new"]), (0x45, 5))
        r = ec(0x65, 0xFFFFFFFF, 0x8000)
        self.assertEqual((r["branch"], r["ebp_val"], r["prec_new"],
                          r["conv_norm"]),
                         ("e_exp_ebp1", 1, 6, 0x45))
        r = ec(0x45, 3, 0x8000)
        self.assertEqual((r["branch"], r["dl_pushed"]), ("e_exp_ebp1", 0x45))
        r = ec(0x66, 0xFFFFFFFF, 0x8000)
        self.assertEqual((r["branch"], r["ebp_val"], r["prec_new"]),
                         ("f_fetch_ebp0", 0, 6))
        self.assertEqual(ec(0x46, 2, 0x8000)["branch"], "f_fetch_ebp0")
        r = ec(0x78, 2, 0x8000)
        self.assertEqual((r["branch"], r["cell_new"], r["callee"]),
                         ("default_459260_seam", 0x8000, None))

    def test_exptail_45926c(self):
        # slice 621: exp tail trim 45926c (%g trailing zeros)
        tt = assets.exp_tail_trim_45926c
        S = lambda s: list(s.encode())
        self.assertEqual(tt(S("1.2300e+05"), 0x67, 0)["out_bytes"],
                         b"1.23e+05")
        self.assertEqual(tt(S("1.000e+05"), 0x67, 0)["out_bytes"],
                         b"1e+05")
        self.assertEqual(tt(S("100e5"), 0x47, 0)["out_bytes"], b"1e5")
        self.assertEqual(tt(S("1.2300"), 0x65, 0)["out_bytes"], b"1.2300")
        r = tt(S("1.2300e+05"), 0x67, 1)
        self.assertEqual((r["out_bytes"], r["branch"]),
                         (b"1.2300e+05", "hash_keep"))
        self.assertEqual(tt(S("1.2300E+05"), 0x65, 0)["out_bytes"],
                         b"1.2300E+05")

    def test_siblingstore_4592cb(self):
        # slice 622: sibling store 4592cb (convert + fstp double)
        ss = assets.sibling_store_4592cb
        r = ss(0x9000, 0x3FF0000000000000)
        self.assertEqual((r["call_arg_edx"], r["callee"], r["store_ptr"],
                          r["stored_qword"], r["store_width"]),
                         (0, 0x453D99, 0x9000, 0x3FF0000000000000, 8))
        r = ss(0x9000, 0x1FFFFFFFFFFFFFFFF)
        self.assertEqual(r["stored_qword"], 0xFFFFFFFFFFFFFFFF)

    def test_strtodhead_453d99(self):
        # slice 623: strtod parse head 453d99 (ws/sign/scan/exp/endptr)
        ph = assets.strtod_parse_head_453d99
        S = lambda s: list(s.encode())
        r = ph(S("  -12.340e2xyz"))
        self.assertEqual((r["neg_sign"], r["sig_buf"], r["sig_count"],
                          r["frac_count"], r["exp_val"],
                          r["seen_exp_digit"], r["end_index"]),
                         (True, b"12340", 5, 3, 2, True, 11))
        r = ph(S("0.00123e-2"))
        self.assertEqual((r["sig_buf"], r["sig_count"], r["frac_count"],
                          r["exp_val"], r["end_index"]),
                         (b"123", 3, 5, -2, 10))
        r = ph(S(".5e"))
        self.assertEqual((r["sig_buf"], r["frac_count"], r["exp_val"],
                          r["seen_exp_digit"], r["end_index"]),
                         (b"5", 1, 0, False, 2))
        r = ph(S("abc"))
        self.assertEqual((r["seen_digit"], r["end_index"],
                          r["endptr_unchanged"]), (False, 0, True))
        r = ph(S("-abc"))
        self.assertEqual((r["neg_sign"], r["endptr_unchanged"]), (True, True))
        self.assertEqual(ph(S("  42x"))["end_index"], 4)
        self.assertEqual(ph(S("1e+"))["end_index"], 1)
        self.assertEqual(ph(S("1e12345"))["exp_val"], 1234)
        r = ph(S("12345678901234567890123"))
        self.assertEqual((len(r["sig_buf"]), r["sig_count"],
                          r["end_index"]), (17, 23, 23))
        self.assertEqual(ph(S("1.2.3"))["end_index"], 3)

    def test_strtodtail_453ebc(self):
        # slice 624: strtod scaling tail 453ebc (strip/range/huge/zero)
        import struct as _st
        st = assets.strtod_scale_tail_453ebc
        CB = lambda x: _st.unpack("<Q", _st.pack("<d", x))[0]
        r = st(2, 3, b"12340", 5, False, CB(1234.0), True)
        self.assertEqual((r["branch"], r["exp_adj"], r["cnt_final"],
                          r["result_bits"], r["errno_call"], r["scaled"],
                          r["endptr_written"]),
                         ("converted", 0, 4, CB(1234.0), False, False, True))
        r = st(2, 3, b"12340", 5, True, CB(1234.0), True)
        self.assertEqual(r["result_bits"], CB(-1234.0))
        r = st(0, 0, b"1", 1, False, CB(1.0), False)
        self.assertEqual((r["branch"], r["result_bits"],
                          r["endptr_written"]),
                         ("converted", CB(1.0), False))
        r = st(400, 0, b"1", 1, False, 0, False)
        self.assertEqual((r["branch"], r["result_bits"], r["errno_call"]),
                         ("overflow_huge", 0x7FF0000000000000, True))
        r = st(400, 0, b"1", 1, True, 0, False)
        self.assertEqual(r["result_bits"], 0xFFF0000000000000)
        r = st(308, 0, b"1", 1, False, CB(1.0), False)
        self.assertEqual((r["branch"], r["scaled"]), ("scaled", True))
        r = st(309, 0, b"1", 1, False, 0, False)
        self.assertEqual((r["branch"], r["result_bits"], r["errno_call"]),
                         ("overflow_huge", 0x7FF0000000000000, True))
        r = st(-400, 0, b"1", 1, False, 0, False)
        self.assertEqual((r["branch"], r["result_bits"], r["errno_call"]),
                         ("underflow_zero", 0, True))
        r = st(-308, 0, b"1", 1, False, CB(1.0), False)
        self.assertEqual(r["branch"], "scaled")
        r = st(-309, 0, b"1", 1, False, 0, False)
        self.assertEqual((r["branch"], r["result_bits"], r["errno_call"]),
                         ("underflow_zero", 0, True))
        r = st(5, 2, b"", 0, True, 0, True)
        self.assertEqual((r["branch"], r["result_bits"], r["errno_call"],
                          r["endptr_written"]),
                         ("zero_result", 0, False, True))
        r = st(0, 0, b"12345678901234567", 23, False, CB(1.0), False)
        self.assertEqual((r["exp_adj"], r["cnt_final"], r["range_val"],
                          r["branch"]), (6, 17, 22, "scaled"))

    def test_digitconv_4589d6(self):
        # slice 625: digit convert 4589d6 (acc*10+(b&15), 64-bit wrap)
        dc = assets.digit_convert_4589d6
        r = dc(list(b"1234"))
        self.assertEqual((r["acc_int"], r["acc_lo"], r["acc_hi"],
                          r["edi_const"], r["callee"]),
                         (1234, 1234, 0, 0x43300000, 0x458A21))
        self.assertEqual(dc(list(b""))["acc_int"], 0)
        r = dc(list(b"99999999999999999"))
        self.assertEqual((r["acc_int"], r["acc_hi"]),
                         (99999999999999999, 0x1634578))
        self.assertEqual(dc(list(b"12\x0034"))["acc_int"], 12)
        self.assertEqual(dc([0x31, 0xFF])["acc_int"], 25)
        self.assertEqual(dc(list(b"99999999999999999999"))["acc_int"],
                         7766279631452241919)

    def test_u64double_458a21(self):
        # slice 626: u64->double 458a21 (bit-exact sim, half-up quirk)
        cv = assets.u64_double_458a21
        def sim(v):
            r = cv(v & 0xFFFFFFFF, (v >> 32) & 0xFFFFFFFF, 0x43300000)
            return (r["edx"] << 32) | r["eax"], r["branch"]
        self.assertEqual(sim(0), (0, "zero"))
        self.assertEqual(sim(1)[0], 0x3FF0000000000000)
        self.assertEqual(sim(1234)[0], 0x4093480000000000)
        self.assertEqual(sim(2**52), (0x4330000000000000, "big_direct"))
        # binary rounds half UP (adc), unlike round-half-even float()
        self.assertEqual(sim(2**53 + 1)[0], 0x4340000000000001)
        self.assertEqual(sim(10**17 - 1)[0], 0x4376345785D8A000)
        # mantissa-overflow quirk at 2^64-1 (unreachable via 4589d6)
        self.assertEqual(sim(2**64 - 1)[0], 0x43E0000000000000)

    def test_pow10scale_458ab3(self):
        # slice 627: pow10 scale 458ab3 (inf clamp, chunk, table loop)
        import struct as _st
        ps = assets.pow10_scale_458ab3
        B = lambda x: _st.unpack("<Q", _st.pack("<d", x))[0]
        U = lambda b: _st.unpack("<d", _st.pack("<Q", b))[0]
        self.assertEqual(U(ps(B(1.0), 0, False)["result_bits"]), 1.0)
        self.assertEqual(U(ps(B(1.0), 2, False)["result_bits"]), 100.0)
        self.assertEqual(U(ps(B(2.5), 2, False)["result_bits"]), 250.0)
        self.assertEqual(ps(B(1.0), -2, False)["result_bits"],
                         B(0.01))
        r = ps(0x7FF0000000000000, 0, False)
        self.assertEqual((r["result_bits"], "posinf_to_dblmax" in r["steps"]),
                         (0x7FEFFFFFFFFFFFFF, True))
        r = ps(0xFFF0000000000000, 0, False)
        self.assertEqual(r["result_bits"], 0xFFEFFFFFFFFFFFFF)
        r = ps(0x7FF0000000000000, 1, False)
        self.assertEqual(r["result_bits"], 0x7FF0000000000000)
        self.assertEqual(ps(B(1.0), 400, False)["result_bits"],
                         0x7FF0000000000000)
        self.assertEqual(ps(B(1.0), -400, False)["result_bits"], 0)
        self.assertEqual(ps(B(1.0), 216, False)["result_bits"], B(1e216))
        self.assertIn("final_div_ext459fb0_seam",
                      ps(B(1.0), -2, True)["steps"])
        self.assertEqual(ps(B(0.0), 5, False)["result_bits"], 0)

    def test_floatcore_45a448(self):
        # slice 628: float core head 45a448 (convert seam, error copy, G gate)
        import struct as _st
        fc = assets.float_core_head_45a448
        B = lambda x: _st.unpack("<Q", _st.pack("<d", x))[0]
        S = lambda s: list(s.encode())
        r = fc(1, S("1.2345e+06"), 5, 0x47, B(1.5))
        self.assertEqual((r["branch"], r["copied_bytes"], r["scan_len"]),
                         ("error_copy", b"1.234", 10))
        self.assertEqual(fc(1, S("1.2345e+06"), 0, 0x47, B(1.5))
                         ["copied_bytes"], b"")
        r = fc(9, S("ab") + [0] + S("cd"), 10, 0x45, B(1.5))
        self.assertEqual((r["copied_bytes"], r["scan_len"]), (b"ab", 2))
        r = fc(0, S(""), 0, 0x47, 0x8000000000000000)
        self.assertEqual((r["branch"], r["conv_out"]), ("g_zero", 0x46))
        self.assertEqual(fc(0, S(""), 0, 0x47, B(1.5))["branch"],
                         "g_exp_decide_seam")
        self.assertEqual(fc(0, S(""), 0, 0x65, B(1.5))["branch"],
                         "non_g_seam")
        self.assertEqual(fc(0, S(""), 0, 0x67, B(1.5))["branch"],
                         "non_g_seam")
        r = fc(1, S("ab"), 0xFFFFFFFF, 0x47, B(1.5))
        self.assertEqual((r["copied_bytes"], r["scan_len"]), (b"", 2))
        r = fc(1, S("ab"), 0x80000000, 0x47, B(1.5))
        self.assertEqual(r["copied_bytes"], b"")
        self.assertEqual(fc(0, S(""), 0, 0x47, B(-0.0))["branch"], "g_zero")

    def test_floatbody_45a4fd(self):
        # slice 629: float body decide 45a4fd (star range, prec adj, scale gate)
        import struct as _st
        fb = assets.float_body_decide_45a4fd
        B = lambda x: _st.unpack("<Q", _st.pack("<d", x))[0]
        self.assertEqual(fb(0x45, 0x45, 6, 20, B(1.5))["branch"],
                         "star_fill")
        self.assertEqual(fb(0x45, 0x45, 6, -6, B(1.5))["branch"],
                         "star_fill")
        r = fb(0x45, 0x45, 6, -5, B(1.5))
        self.assertEqual((r["branch"], r["esi_prec"],
                          r["scale_skip_reason"]),
                         ("normal", 1, "exp_conv"))
        r = fb(0x45, 0x45, 6, 7, B(1.5))
        self.assertEqual((r["branch"], r["esi_prec"]), ("normal", 7))
        self.assertEqual(fb(0x45, 0x45, 6, 8, B(1.5))["branch"],
                         "star_fill")
        r = fb(0x46, 0x46, 2, 0, B(1.5))
        self.assertEqual((r["esi_prec"], r["scale_skip_reason"]),
                         (2, "exp_zero"))
        self.assertTrue(fb(0x46, 0x46, 2, 3, B(1.5))["scale_call"])
        r = fb(0x46, 0x46, 2, 3, B(0.0))
        self.assertEqual((r["scale_call"], r["scale_skip_reason"]),
                         (False, "zero"))
        r = fb(0x46, 0x47, 0, 0, B(0.0))
        self.assertEqual((r["esi_prec"], r["scale_skip_reason"]),
                         (0, "zero"))

    def test_memfill_44fa50(self):
        # slice 630: memset fill 44fa50 + float epilogue gate 45a665
        mf = assets.memset_fill_44fa50
        ep = assets.float_epilogue_45a665
        r = mf(0x9000, 5, 0x2A)
        self.assertEqual((r["fill_dword"], r["count"], r["ret_eax"],
                          r["callee"]),
                         (0x2A2A2A2A, 5, 0x9000, 0x452730))
        self.assertEqual(mf(0x9000, 5, 0)["fill_dword"], 0)
        self.assertEqual(mf(0x9000, 5, 0xAB)["fill_dword"], 0xABABABAB)
        self.assertEqual(ep(10, 5)["branch"], "star_refill")
        self.assertEqual(ep(5, 5)["branch"], "tail_call")
        self.assertEqual(ep(3, 5)["branch"], "tail_call")
        self.assertEqual(ep(0xFFFFFFFF, 5)["branch"], "tail_call")
        self.assertEqual(ep(0x80000000, 0x7FFFFFFF)["branch"], "tail_call")

    def test_infnan_45aa1b(self):
        # slice 631: inf/nan classify 45aa1b (exp 7ff0 gate, dword stores)
        import struct as _st
        ic = assets.infnan_classify_45aa1b
        B = lambda x: _st.unpack("<Q", _st.pack("<d", x))[0]
        self.assertEqual((ic(B(1.5))["branch"], ic(B(1.5))["status"]),
                         ("finite", 0))
        self.assertEqual(ic(0x7FEFFFFFFFFFFFFF)["branch"], "finite")
        r = ic(0x7FF0000000000000)
        self.assertEqual((r["branch"], r["status"], r["stored_bytes"],
                          r["store_offset"]),
                         ("inf", 1, b"inf\x00", 0))
        r = ic(0xFFF0000000000000)
        self.assertEqual((r["branch"], r["neg_prefix"], r["stored_bytes"],
                          r["store_offset"]),
                         ("inf", True, b"-inf\x00", 1))
        r = ic(0x7FF8000000000000)
        self.assertEqual((r["branch"], r["stored_bytes"]), ("nan", b"nan\x00"))
        r = ic(0xFFF8000000000000)
        self.assertEqual((r["branch"], r["stored_bytes"]),
                         ("nan", b"-nan\x00"))
        self.assertEqual(ic(0x7FF0000000000001)["branch"], "nan")

    def test_floatemit_45ab59(self):
        # slice 632: float emit head 45ab59 (infnan/zero/sign/exp adjust)
        import struct as _st
        fe = assets.float_emit_head_45ab59
        B = lambda x: _st.unpack("<Q", _st.pack("<d", x))[0]
        r = fe(B(-2.5), 6, 0x45, -1)
        self.assertEqual((r["branch"], r["neg_out"], r["exp_out"],
                          r["prec_work"]),
                         ("emit_continue_seam", -1, 0, 6))
        r = fe(B(1.5), 6, 0x45, 4)
        self.assertEqual((r["neg_out"], r["exp_out"], r["prec_work"]),
                         (0, 1, 6))
        self.assertEqual(fe(B(0.0), 6, 0x45, 0)["branch"], "zero_seam")
        self.assertEqual(fe(B(-0.0), 6, 0x46, 3)["branch"], "zero_seam")
        self.assertEqual(fe(0x7FF0000000000000, 6, 0x45, 0)["branch"],
                         "infnan_early")
        r = fe(B(1.5), 6, 0x46, 4)
        self.assertEqual(r["prec_work"], 7)
        r = fe(B(1.5), 6, 0x45, -25)
        self.assertEqual(r["exp_out"], -8)
        r = fe(B(1.5), 2, 0x46, -25)
        self.assertEqual((r["branch"], r["prec_work"]),
                         ("prec_negative_seam", -6))

    def test_emitclamp_45ac23(self):
        # slice 633: emit clamps 45ac23/45ace7 + word copy 45ad0e
        pc = assets.emit_prec_clamp_45ac23
        zc = assets.emit_zero_clamp_45ace7
        wc = assets.emit_word_copy_45ad0e
        self.assertEqual(pc(20)["ebx_out"], 16)
        self.assertEqual(pc(16)["ebx_out"], 16)
        self.assertEqual(pc(5)["ebx_out"], 5)
        r = pc(-3)
        self.assertEqual((r["branch"], r["ebx_out"]), ("negprec_skip", -3))
        self.assertEqual(zc(0)["ebx_out"], 1)
        self.assertEqual(zc(-6)["ebx_out"], 1)
        self.assertEqual(zc(20)["ebx_out"], 17)
        self.assertEqual(zc(17)["ebx_out"], 17)
        self.assertEqual(zc(5)["ebx_out"], 5)
        self.assertEqual(wc(list(b"12\x00"))["copied_bytes"], b"12\x00")
        self.assertEqual(wc(list(bytes([0x31, 0, 0x32, 0, 0, 0])))
                         ["copied_bytes"], b"1\x00")
        self.assertEqual(wc([0, 0])["copied_bytes"], b"\x00")

    def test_u64dec_459855(self):
        # slice 634: u64->dec 459855 (backward fill, zero-pad, truncation)
        ud = assets.u64_to_dec_459855
        self.assertEqual(ud(0, 1)["out_bytes"], b"0\x00")
        self.assertEqual(ud(0, 5)["out_bytes"], b"00000\x00")
        self.assertEqual(ud(12345, 5)["out_bytes"], b"12345\x00")
        self.assertEqual(ud(1234567, 5)["out_bytes"], b"34567\x00")
        self.assertEqual(ud(99999999999999999, 17)["out_bytes"],
                         b"99999999999999999\x00")
        self.assertEqual(ud(42, 4)["out_bytes"], b"0042\x00")
        self.assertEqual(ud(7, 17)["out_bytes"],
                         b"00000000000000007\x00")
        self.assertEqual(ud(2**64 - 1, 17)["out_bytes"],
                         b"46744073709551615\x00")

    def test_digitextract_458a72(self):
        # slice 635: digit extract 458a72 (exp==prec skip, pow10 compose)
        import struct as _st
        de = assets.digit_extract_458a72
        B = lambda x: _st.unpack("<Q", _st.pack("<d", x))[0]
        U = lambda b: _st.unpack("<d", _st.pack("<Q", b))[0]
        r = de(6, 6, B(1.5), False)
        self.assertEqual((r["branch"], r["scale_exp"],
                          r["scaled_bits"]), ("skip_scale", 0, B(1.5)))
        self.assertEqual(r["steps"][-2:],
                         ["call4597ea_int_seam", "call4597b0_count_seam"])
        r = de(2, 6, B(1.5), False)
        self.assertEqual((r["branch"], r["scale_exp"],
                          U(r["scaled_bits"])), ("scaled", 4, 15000.0))
        r = de(10, 6, B(1.5), False)
        self.assertEqual((r["scale_exp"], U(r["scaled_bits"])),
                         (-4, 0.00015))
        r = de(0, 6, B(0.0), False)
        self.assertEqual((r["scale_exp"], r["scaled_bits"]), (6, 0))
        r = de(-3, 2, B(2.5), True)
        self.assertEqual((r["scale_exp"], U(r["scaled_bits"])),
                         (5, 250000.0))

    def test_dblu64_4597ea(self):
        # slice 636: double->u64 4597ea (half-even, implicit-bit quirk)
        import struct as _st
        cv = assets.double_to_u64_4597ea
        B = lambda x: _st.unpack("<Q", _st.pack("<d", x))[0]
        def val(v):
            r = cv(B(v))
            return (r["hi"] << 32) | r["lo"]
        self.assertEqual(val(0.0), 0)
        self.assertEqual(val(1.0), 1)
        self.assertEqual(val(1.5), 2)
        self.assertEqual(val(2.5), 2)
        self.assertEqual(val(3.5), 4)
        self.assertEqual(val(12345.678), 12346)
        self.assertEqual(val(1e17), 100000000000000000)
        self.assertEqual(val(2.0**63), 9223372036854775808)
        self.assertEqual(val(5e-324), 0)
        self.assertEqual(val(-1.5), 0)

    def test_digitcount_4597b0(self):
        # slice 637: digit count 4597b0 (table walk from prec+1 hint)
        dc = assets.digit_count_4597b0
        # binary zeroes eax @4597c0: return is displacement from prec+1
        self.assertEqual(dc(0, 6)["ret_count"], -6)
        self.assertEqual(dc(10, 6)["ret_count"], -6)
        self.assertEqual(dc(2**32 - 1, 6)["ret_count"], -6)
        self.assertEqual(dc(2**32, 6)["ret_count"], -5)
        self.assertEqual(dc(12345, 2)["ret_count"], -2)
        self.assertEqual(dc(12345, 16)["ret_count"], -16)
        self.assertEqual(dc(10**10, 6)["ret_count"], -5)
        self.assertEqual(dc(10**17 - 1, 16)["ret_count"], -8)
        self.assertEqual(dc(10**17, 16)["ret_count"], -8)

    def test_memsetcore_452730(self):
        # slice 638: memset core 452730 (align head, dword loop, rem, tail)
        mc = assets.memset_core_452730
        def run(dst, count, fill):
            mem = bytearray(1024)
            r = mc(mem, 0x9000, dst, count, fill)
            seg = bytes(mem[dst - 0x9000:dst - 0x9000 + count])
            pat = bytes((fill >> (8 * (i % 4))) & 0xFF
                        for i in range(count))
            return seg == pat, r
        self.assertTrue(run(0x9000, 0, 0x2A2A2A2A)[0])
        self.assertTrue(run(0x9000, 1, 0x2A2A2A2A)[0])
        self.assertTrue(run(0x9000, 5, 0x2A2A2A2A)[0])
        self.assertTrue(run(0x9001, 7, 0x2A2A2A2A)[0])
        self.assertTrue(run(0x9000, 200, 0x2A2A2A2A)[0])
        self.assertTrue(run(0x9003, 333, 0xABABABAB)[0])
        self.assertTrue(run(0x9000, 64, 0x11223344)[0])
        self.assertTrue(run(0x901F, 130, 0x2A2A2A2A)[0])
        self.assertTrue(run(0x9002, 3, 0x11223344)[0])
        self.assertTrue(run(0x9000, 17, 0x11223344)[0])
        # tail==3 explicit: third byte is dl AGAIN (44 33 44, not cyclic)
        mem = bytearray(16)
        mc(mem, 0x9000, 0x9000, 3, 0x11223344)
        self.assertEqual(bytes(mem[0:3]), bytes([0x44, 0x33, 0x44]))

    def test_fracsplit_45afd4(self):
        # slice 639: frac split 45afd4 (floor store, frac left in st0)
        import struct as _st
        fs = assets.frac_split_45afd4
        B = lambda x: _st.unpack("<Q", _st.pack("<d", x))[0]
        U = lambda b: _st.unpack("<d", _st.pack("<Q", b))[0]
        r = fs(B(1.5))
        self.assertEqual((U(r["floor_bits"]), U(r["frac_bits"]),
                          r["frac_is_zero"]), (1.0, 0.5, False))
        r = fs(B(-1.5))
        self.assertEqual((U(r["floor_bits"]), U(r["frac_bits"])),
                         (-2.0, 0.5))
        r = fs(B(2.0))
        self.assertEqual((r["floor_bits"], r["frac_is_zero"]),
                         (B(2.0), True))
        r = fs(B(0.25))
        self.assertEqual((U(r["floor_bits"]), U(r["frac_bits"])),
                         (0.0, 0.25))
        r = fs(B(-0.0))
        self.assertEqual((r["floor_bits"], r["frac_is_zero"]),
                         (0x8000000000000000, True))
        r = fs(B(1e17))
        self.assertEqual(r["frac_is_zero"], True)

    def test_exp10est_45afed(self):
        # slice 640: exp10 estimate 45afed (expbits-3fe, zero case)
        import struct as _st
        e10 = assets.exp10_estimate_45afed
        B = lambda x: _st.unpack("<Q", _st.pack("<d", x))[0]
        self.assertEqual(e10(B(1.0))["exp_out"], 1)
        self.assertEqual(e10(B(0.0))["exp_out"], 0)
        self.assertEqual(e10(B(-0.0))["exp_out"], 0)
        self.assertEqual(e10(B(1.5))["exp_out"], 1)
        self.assertEqual(e10(B(2.0))["exp_out"], 2)
        self.assertEqual(e10(B(0.5))["exp_out"], 0)
        self.assertEqual(e10(B(0.25))["exp_out"], -1)
        self.assertEqual(e10(B(-2.5))["exp_out"], 2)
        self.assertEqual(e10(B(5e-324))["exp_out"], -1022)
        self.assertEqual(e10(B(1e17))["exp_out"], 57)

    def test_extdiv_459fb0(self):
        # slice 641: ext divide 459fb0 (plain fdiv gate, TOP branch)
        import struct as _st
        ed = assets.ext_divide_459fb0
        B = lambda x: _st.unpack("<Q", _st.pack("<d", x))[0]
        r = ed(B(1.5), B(float("inf")), 6)
        self.assertEqual((r["branch"], r["result_bits"]),
                         ("plain_fdiv", B(0.0)))
        r = ed(B(1.5), B(float("-inf")), 6)
        self.assertEqual((r["branch"], r["result_bits"]),
                         ("plain_fdiv", B(-0.0)))
        r = ed(B(1.5), B(2.0), 6)
        self.assertEqual((r["branch"], r["result_bits"]),
                         ("direct_seam", B(0.75)))
        r = ed(B(1.5), B(2.0), 0)
        self.assertEqual((r["branch"], r["result_bits"]),
                         ("ext_via_temp_seam", B(0.75)))
        r = ed(B(-1.5), B(2.0), 0)
        self.assertEqual(r["result_bits"], B(-0.75))
        self.assertEqual(ed(B(1.5), 0x7FF8000000000000, 6)["branch"],
                         "plain_fdiv")

    def test_ldcore_459978(self):
        # slice 642: ldouble divide core 459978 (dispatch tree)
        import struct as _st
        lc = assets.ldouble_divide_core_459978
        B = lambda x: _st.unpack("<Q", _st.pack("<d", x))[0]
        C = lambda top, ew, dew, fl: lc(top, ew, dew, fl, B(1.5), B(2.0))
        self.assertEqual(C(0x00001234, 0x3FFF, 0x3FFF, True)["branch"],
                         "subnormal_seam")
        r = C(0x80000000, 0x3FFF, 0x3FFF, True)
        self.assertEqual((r["branch"], r["result_bits"]),
                         ("plain_fdivp", B(0.75)))
        self.assertEqual(C(0x87000000, 0x3FFF, 0x3FFF, False)["branch"],
                         "plain_fdivp")
        self.assertEqual(C(0x87000000, 0x3FFF, 0x3FFF, True)["branch"],
                         "scaled_462ac0_seam")
        self.assertEqual(C(0x87000000, 0x0000, 0x3FFF, True)["branch"],
                         "exp_edge_seam")
        self.assertEqual(C(0x87000000, 0x7FFF, 0x3FFF, True)["branch"],
                         "exp_edge_seam")
        self.assertEqual(C(0x87000000, 0x3FFF, 1, True)["branch"],
                         "scaled_462ac4_seam")
        self.assertEqual(C(0x87000000, 0x3FFF, 2, True)["branch"],
                         "scaled_462ac0_seam")

    def test_ldsub_459a12(self):
        # slice 643: ldouble subnormal path 459a12 (plain/cw/rescale loop)
        import struct as _st
        ls = assets.ldouble_subnormal_459a12
        B = lambda x: _st.unpack("<Q", _st.pack("<d", x))[0]
        C = lambda *a: ls(*a, B(1.5), B(2.0))
        r = C(0, 0, 0x3FFF, 0x3FFF, 0x80000000)
        self.assertEqual((r["branch"], r["result_bits"]),
                         ("plain_fdivp", B(0.75)))
        self.assertEqual(C(1, 0, 0x3FFF, 0x3FFF, 0x80000000)["branch"],
                         "plain_fdivp")
        r = C(1, 0, 0, 0x3FFF, 0x80000000)
        self.assertEqual((r["branch"], r["result_bits"]),
                         ("rescale_loop_459a68_seam", None))
        self.assertEqual(C(1, 0, 0, 0, 0x80000000)["branch"],
                         "cw_plain_fdivp_459a88")
        self.assertEqual(C(1, 0, 0, 0, 0x00001234)["branch"],
                         "rescale_loop_459a68_seam")
        r = C(1, 0, 0, 0x7FFF, 0x80000000)
        self.assertEqual((r["branch"], r["result_bits"]),
                         ("cw_plain_fdivp_459a88", B(0.75)))
        self.assertEqual(C(1, 0, 0, 0x3FFF, 0x00001234)["branch"],
                         "cw_plain_fdivp_459a88")

    def test_ldscale_462ac0(self):
        # slice 644: ldouble scale consts 462ac0/ac4/ac8 + rescale entry
        import struct as _st
        sc = assets.ldouble_scale_consts
        rs = assets.ldouble_rescale_459a68
        sb = assets.ldouble_scale_both_4599e4
        B = lambda x: _st.unpack("<Q", _st.pack("<d", x))[0]
        U = lambda b: _st.unpack("<d", _st.pack("<Q", b))[0]
        c = sc()
        self.assertEqual((c["ac0_bits"], c["ac0_value"],
                          c["ac4_bits"], c["ac4_value"],
                          c["ac8_bits"], c["ac8_value"]),
                         (0x3F700000, 0.9375, 0x3F880000, 1.0625,
                          0x5F000000, 9223372036854775808.0))
        self.assertEqual(rs(B(5e-324), B(2.0))["scaled_bits"],
                         0x00C0000000000000)
        r = sb(B(1.5), B(2.0), False)
        self.assertEqual((U(r["value_bits"]), U(r["divisor_bits"]),
                          r["const_bits"]),
                         (1.40625, 1.875, 0x3F700000))
        r = sb(B(1.5), B(2.0), True)
        self.assertEqual((U(r["value_bits"]), U(r["divisor_bits"]),
                          r["const_bits"]),
                         (1.59375, 2.125, 0x3F880000))

    def test_session_44d0d2(self):
        # slice 645: session build/apply 44d0d2/44d3d9 (vtbl +60 submits)
        import struct as _st
        sb = assets.session_build_default_44d0d2
        sa = assets.session_apply_desc_44d3d9
        S = lambda u: _st.unpack("<i", _st.pack("<I", u))[0]
        r = sb(0x2040, True, 0)
        self.assertEqual((r["branch"], r["cmd"], r["size_field"],
                          r["flags"], r["field28"], r["name_src"]),
                         ("success_44d237_seam", 0x82, 0x50, 0x2040, 4,
                          "getcomputername"))
        r = sb(0x2040, False, S(0x887700AA))
        self.assertEqual((r["name_src"], r["branch"]),
                         ("session_default", "neg_hr_tree_seam"))
        src = bytes(range(16))
        r = sa(src, 0)
        self.assertEqual((r["branch"], r["cmd"], r["flags"],
                          r["copied16"]),
                         ("success_44d4b7_seam", 0x81, 0x2000, src))
        self.assertEqual(sa(src, S(0x8877015E))["branch"],
                         "success_44d4b7_seam")
        self.assertEqual(sa(src, S(0x88770005))["branch"],
                         "error5_dialog_seam")
        self.assertEqual(sa(src, -1)["branch"], "other_neg_seam")

    def test_sessionnotify_44ca60(self):
        # slice 646: session notify 44ca60 (obj/query gates, flags byte RMW)
        sn = assets.session_notify_44ca60
        self.assertEqual(sn(False, 1, 0x2040)["branch"], "no_obj")
        self.assertEqual(sn(True, 0, 0x2040)["branch"], "query_zero")
        self.assertEqual(sn(True, 0x10000, 0x2040)["branch"], "query_zero")
        r = sn(True, 1, 0x2040)
        self.assertEqual((r["branch"], r["flags_new"], r["slot"],
                          r["size_field"]),
                         ("notify_seam", 0x2041, 0x7C, 0x50))
        self.assertEqual(sn(True, 1, 0x0000)["flags_new"], 0x0001)
        self.assertEqual(sn(True, 1, 0xFF00)["flags_new"], 0xFF01)
        self.assertEqual(sn(True, 1, 0x12345678)["flags_new"], 0x12345679)

    def test_sessioncopyin_44c32c(self):
        # slice 647: session copyin gate+bulk 44c2e3/44c32c (0x50 copy)
        import struct as _st
        g = assets.session_copyin_gate_44c2e3
        ci = assets.session_copyin_44c32c
        self.assertEqual((g(0)["branch"], g(0)["obj2_cleared"]),
                         ("copyin_entry", False))
        r = g(-1)
        self.assertEqual((r["branch"], r["obj2_cleared"]),
                         ("error_release_seam", True))
        src = bytes(range(0x50))
        r = ci(src, 0)
        d = r["desc_out"]
        self.assertEqual((r["branch"], len(d), d[0x28:0x2C]),
                         ("continue_44c3a5_seam", 0x50,
                          _st.pack("<I", 4)))
        self.assertEqual(d[:0x28], src[:0x28])
        self.assertEqual(d[0x2C:], src[0x2C:])
        self.assertEqual(ci(src, -5)["branch"], "release_45d350_seam")

    def test_floattail_45a5a2(self):
        # slice 648: float core tail 45a5a2 (sign prefix, E gate, suffix)
        import struct as _st
        ft = assets.float_core_tail_45a5a2
        B = lambda x: _st.unpack("<Q", _st.pack("<d", x))[0]
        r = ft(-1, 0, 0x45, 10, 6, 2, 6, 0x65, B(1.5), 3)
        self.assertEqual((r["branch"], r["prefix_char"],
                          r["cursor_advance"], r["len_after"],
                          r["prec_out_adj"]),
                         ("e_continue_seam", 0x2D, 1, 4, 4))
        r = ft(0, 1, 0x46, 10, 6, 2, 6, 0x65, B(1.5), 3)
        self.assertEqual((r["branch"], r["prefix_char"]),
                         ("non_e_seam", 0x2B))
        r = ft(0, 0, 0x45, 3, 6, 2, 6, 0x65, B(1.5), 3)
        self.assertEqual((r["branch"], r["prefix_char"]),
                         ("epilogue_45a663_seam", 0))
        r = ft(0, 0, 0x45, 5, 6, 2, 6, 0x65, B(1.5), 5)
        self.assertEqual((r["len_after"], r["prec_out_adj"]), (5, 4))
        r = ft(0, 0, 0x45, 10, 6, 2, 6, 0, B(1.5), 3)
        self.assertEqual(r["len_after"], 3)
        r = ft(0, 0, 0x45, 10, 6, 2, 6, 0x65, B(0.0), 3)
        self.assertEqual((r["len_after"], r["prec_out_adj"]), (4, 6))

    def test_expcopy_45a374(self):
        # slice 649: exp copy 45a374 (decimal point insertion)
        ec = assets.exp_copy_45a374
        self.assertEqual(ec(b"12345", 2, 3)["out_bytes"], b"12.345")
        r = ec(b"12345", 0, 0)
        self.assertEqual((r["out_bytes"], r["ret_advance"]), (b"0.", 2))
        self.assertEqual(ec(b"12345", 0, 2)["out_bytes"], b".12")
        self.assertEqual(ec(b"12", 5, 2)["out_bytes"], b"12000.00")
        self.assertEqual(ec(b"999", 2, 5)["out_bytes"], b"99.90000")
        self.assertEqual(ec(b"5", 1, 1)["out_bytes"], b"5.0")
        self.assertEqual(ec(b"12345", -2, 3)["out_bytes"], b".001")

    def test_expsuffix_45a2d1(self):
        # slice 650: exp suffix 45a2d1 (sign/pad/digits, width gates)
        es = assets.exp_suffix_45a2d1
        r = es(5, 0, 10)
        self.assertEqual((r["out_bytes"], r["ret_val"], r["branch"]),
                         (b"+05", 3, "written"))
        self.assertEqual(es(-5, 0, 10)["out_bytes"], b"-05")
        self.assertEqual(es(123, 0, 10)["out_bytes"], b"+123")
        r = es(5, 0, 2)
        self.assertEqual((r["out_bytes"], r["ret_val"], r["branch"]),
                         (b"", 3, "no_room"))
        self.assertEqual(es(5, 6, 10)["out_bytes"], b"+000005")
        self.assertEqual(es(5, 1, 10)["out_bytes"], b"+5")
        self.assertEqual(es(0, 0, 10)["out_bytes"], b"+00")
        r = es(123, 2, 10)
        self.assertEqual((r["out_bytes"], r["ret_val"], r["branch"]),
                         (b"", 4, "ndig_too_big"))

    def test_floatnone_45a63a(self):
        # slice 651: float non-E body 45a63a (total gate + epilogue compose)
        fb = assets.float_none_body_45a63a
        r = fb(1, 2, 3, 10, 5)
        self.assertEqual((r["branch"], r["total_cmp"], r["esi_out"],
                          r["via"]),
                         ("tail_call", 7, 5, "copy_path"))
        r = fb(1, 2, 3, 5, 5)
        self.assertEqual((r["branch"], r["esi_out"], r["via"]),
                         ("star_refill", 6, "width_gate"))
        r = fb(1, 2, 3, 7, 8)
        self.assertEqual((r["branch"], r["esi_out"], r["via"]),
                         ("star_refill", 8, "copy_path"))
        r = fb(0, 0, 0, 20, 3)
        self.assertEqual((r["branch"], r["total_cmp"]),
                         ("tail_call", 1))

    def test_tailpad_45a3d7(self):
        # slice 652: float tail pad 45a3d7 (right-align, dot fixes, spaces)
        tp = assets.float_tail_pad_45a3d7
        self.assertEqual(tp(b"12.5", 6)["out_bytes"], b"  12.5")
        self.assertEqual(tp(b".5", 5)["out_bytes"], b"  0.5")
        self.assertEqual(tp(b"+.5", 6)["out_bytes"], b"  +0.5")
        self.assertEqual(tp(b"-0.5", 6)["out_bytes"], b"  -0.5")
        r = tp(b"123", 3)
        self.assertEqual((r["out_bytes"], r["branch"]), (b"123", "equal"))
        self.assertEqual(tp(b"-.5", 6)["out_bytes"], b"  -0.5")
        self.assertEqual(tp(b"1e5", 8)["out_bytes"], b"     1e5")

    def test_sessionquery_44d25c(self):
        # slice 653: session query 44d25c (both globals nonzero -> ax 1)
        sq = assets.session_query_44d25c
        self.assertEqual((sq(True, True)["ax"], sq(True, True)["branch"]),
                         (1, "ready"))
        self.assertEqual((sq(True, False)["ax"],
                          sq(True, False)["branch"]), (0, "b0_null"))
        self.assertEqual((sq(False, True)["ax"],
                          sq(False, True)["branch"]), (0, "a8_null"))
        self.assertEqual(sq(False, False)["branch"], "a8_null")

    def test_sessionop_44d278(self):
        # slice 654: session op 44d278 (word flag, local setup, hr dispatch)
        import struct as _st
        so = assets.session_op_44d278
        S = lambda u: _st.unpack("<i", _st.pack("<I", u))[0]
        r = so(True, 1, 0)
        self.assertEqual((r["branch"], r["edi_flag"], r["setup_done"],
                          r["slot"]),
                         ("success_44d37e_seam", 0x100, True, 0x18))
        self.assertEqual(so(True, 0x10000, 0)["edi_flag"], 0)
        r = so(False, 5, S(0x88770028))
        self.assertEqual((r["branch"], r["setup_done"], r["edi_flag"]),
                         ("reporter_45d738_seam", False, 0x100))
        self.assertEqual(so(True, 1, S(0x8877003C))["branch"],
                         "reporter_45d758_seam")
        self.assertEqual(so(True, 1, S(0x887700AA))["branch"],
                         "aa_next_seam")
        self.assertEqual(so(True, 1, -1)["branch"], "next_44d35f_seam")

    def test_emitpack_45acb5(self):
        # slice 655: emit pack 45acb5 (sar16 OR-accumulate, zero outs)
        pk = assets.emit_pack_45acb5
        r = pk([0, 0, 0, 0], 0x46, 6, 2)
        self.assertEqual((r["branch"], r["neg_out"], r["prec_out_store"],
                          r["prec_work"]),
                         ("zero_zeroemit_after_f_sub", 0, 0, 4))
        self.assertEqual(pk([0x00010000, 0, 0, 0], 0x45, 6, 2)["branch"],
                         "nonzero_zeroemit_seam")
        r = pk([0x0000FFFF, 0, 0, 0], 0x45, 6, 2)
        self.assertEqual((r["branch"], r["prec_work"]),
                         ("zero_zeroemit_direct", 6))
        self.assertEqual(pk([0, 0, 0x80000000, 0], 0x46, 6, 2)["branch"],
                         "nonzero_zeroemit_seam")
        self.assertEqual(pk([0xFFFF0000, 0, 0, 0], 0x45, 6, 2)
                         ["prec_out_local"], -1)

    def test_sessiontail_44d338(self):
        # slice 656: session op tail/success/wrap 44d338/44d37e/44d39c
        import struct as _st
        t = assets.session_op_tail_44d338
        s = assets.session_op_success_44d37e
        w = assets.session_op_wrap_44d39c
        S = lambda u: _st.unpack("<i", _st.pack("<I", u))[0]
        self.assertEqual((t(S(0x887700AA))["branch"],
                          t(S(0x887700AA))["reporter_arg"]),
                         ("reporter_45d77c_seam", 0x45D77C))
        self.assertEqual(t(-1)["branch"], "reporter_45d79c_seam")
        self.assertEqual(t(S(0x88770028))["branch"],
                         "reporter_45d79c_seam")
        r = s(0xDEADBEEF, 0x12345)
        self.assertEqual((r["store_b0"], r["store_b4"], r["ret_eax"]),
                         (0xDEADBEEF, 0x2345, 0))
        self.assertEqual((w()["dx_forced"], w()["edi_flag"]), (1, 0x100))

    def test_sessionapplywrap_44d3a9(self):
        # slice 657: session apply wrap 44d3a9 (obj gate -> reporter/apply)
        aw = assets.session_apply_wrap_44d3a9
        r = aw(False)
        self.assertEqual((r["branch"], r["reporter_arg"], r["obj_slot"]),
                         ("reporter_45d688_seam", 0x45D688, 0x4720A8))
        r = aw(True)
        self.assertEqual((r["branch"], r["reporter_arg"]),
                         ("apply_entry_seam", None))

    def test_poollookup_44e7e4(self):
        # slice 658: pool lookup 44e7e4 + apply caller 44d4d4
        pl = assets.pool_lookup_44e7e4
        ac = assets.session_apply_caller_44d4d4
        self.assertEqual((pl(5, 3, True, 9)["ret_elem"],
                          pl(5, 3, True, 9)["branch"]), (None, "idx_oob"))
        self.assertEqual((pl(3, 3, True, 9)["ret_elem"],
                          pl(3, 3, True, 9)["branch"]), (None, "idx_oob"))
        self.assertEqual(pl(3, 4, True, 5)["ret_elem"], 3)
        self.assertEqual(pl(0, 4, False, 9)["branch"], "first_null")
        self.assertEqual(pl(2, 4, True, 1)["branch"], "link_null")
        r = pl(2, 4, True, 5)
        self.assertEqual((r["ret_elem"], r["branch"]), (2, "found"))
        self.assertEqual(pl(0, 4, True, 0)["ret_elem"], 0)
        r = ac(0x107, 0x1234, True, 0x5000)
        self.assertEqual((r["branch"], r["idx"], r["src_ptr"],
                          r["edx_restored"]),
                         ("apply_wrap_call_seam", 7, 0x5000, 0x1234))
        self.assertEqual(ac(3, 0x1234, False, 0x5000)["branch"],
                         "lookup_null_seam")

    def test_sessionregister_44d4f2(self):
        # slice 659: session register 44d4f2 (HEAT/mplayer names, alloc)
        sr = assets.session_register_44d4f2
        self.assertEqual((sr(b"HEAT", True, 9)["branch"],
                          sr(b"HEAT", True, 9)["ret_eax"],
                          sr(b"HEAT", True, 9)["ret_imm"]),
                         ("heat_match_ret1", 1, 0x18))
        self.assertEqual(sr(b"heat", False, 9)["branch"], "heat_match_ret1")
        self.assertEqual(sr(b"Play On Mplayer", True, 9)["branch"],
                         "mplayer_match_ret1")
        self.assertEqual(sr(b"play on mplayer", False, 9)["branch"],
                         "mplayer_match_ret1")
        r = sr(b"HEATX", False, 9)
        self.assertEqual((r["branch"], r["reporter_arg"], r["ret_eax"]),
                         ("alloc_null_reporter_seam", 0x2710, 1))
        r = sr(b"SessionX", True, 9)
        self.assertEqual((r["branch"], r["src_len"], r["ret_imm"]),
                         ("registered_seam", 9, 0x18))
        self.assertEqual(sr(b"HEAT\x00junk", False, 9)["branch"],
                         "heat_match_ret1")

    def test_poolfind_44e804(self):
        # slice 660: pool find 44e804 (key walk, unlink-on-match)
        pf = assets.pool_find_44e804
        r = pf(20, [])
        self.assertEqual((r["branch"], r["ret_eax"], r["found_index"]),
                         ("empty_ret0", 0, None))
        r = pf(20, [10, 20, 30])
        self.assertEqual((r["branch"], r["ret_eax"], r["found_index"]),
                         ("found_unlink_seam", 1, 1))
        self.assertEqual(pf(10, [10, 20])["found_index"], 0)
        r = pf(99, [10, 20, 30])
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("not_found_ret0", 0))
        self.assertEqual(pf(0x100000010, [16])["branch"],
                         "found_unlink_seam")
        self.assertEqual(pf(16, [0x100000010])["branch"],
                         "found_unlink_seam")

    def test_pooltransfer_44e830(self):
        # slice 661: pool transfer 44e830 (drain dst head into src tail)
        pt = assets.pool_transfer_44e830
        r = pt([1, 2], [3, 4])
        self.assertEqual((r["branch"], r["src_out"], r["dst_out"],
                          r["src_count"], r["dst_count"]),
                         ("transferred", [1, 2, 3, 4], [], 4, 0))
        r = pt([], [7])
        self.assertEqual((r["src_out"], r["src_count"]), ([7], 1))
        r = pt([5], [])
        self.assertEqual((r["branch"], r["src_out"], r["src_count"]),
                         ("dst_empty_immediate", [5], 1))
        r = pt([9], [8, 7, 6])
        self.assertEqual(r["src_out"], [9, 8, 7, 6])

    def test_poolreplace_44e8a4(self):
        # slice 662: pool replace 44e8a4 (flags/size gates, dispose, copy walk)
        pr = assets.pool_replace_44e8a4
        r = pr(2, 0, True, [True])
        self.assertEqual((r["branch"], r["ret_eax"], r["dispose_mode"]),
                         ("rejected_other_flags", 0, None))
        r = pr(0, 2, True, [True])
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("rejected_node_flags", 0))
        r = pr(0, 0, False, [True])
        self.assertEqual((r["branch"], r["ret_eax"]), ("rejected_size", 0))
        r = pr(0, 1, True, [True, False, True])
        self.assertEqual((r["branch"], r["ret_eax"], r["dispose_mode"],
                          r["copies"]), ("replaced", 1, 0, 2))
        self.assertEqual(pr(0, 4, True, [True])["branch"],
                         "rejected_node_flags")
        self.assertEqual(pr(0x106, 0, True, [])["branch"],
                         "rejected_other_flags")

    def test_poolcbfind_44e91c(self):
        # slice 663: callback finds 44e91c payload / 44e950 node
        fp = assets.pool_cb_find_payload_44e91c
        fn = assets.pool_cb_find_node_44e950
        r = fp([0xA0, 0xB0, 0xC0], [1, 0, 1])
        self.assertEqual((r["branch"], r["ret"], r["found_index"]),
                         ("found_payload", 0xB0, 1))
        r = fn([0x500, 0x600], [5, 0])
        self.assertEqual((r["branch"], r["ret"], r["found_index"]),
                         ("found_node", 0x600, 1))
        self.assertEqual((fp([1], [1])["branch"], fp([1], [1])["ret"]),
                         ("not_found_ret0", 0))
        self.assertEqual(fn([], [])["branch"], "empty_ret0")
        self.assertEqual(fp([0xDEAD], [0x100000000])["branch"],
                         "found_payload")
        self.assertEqual(fn([0x500], [0])["ret"], 0x500)

    def test_poolcontains_44e980(self):
        # slice 664: contains node 44e980 / contains key 44e99c
        cn = assets.pool_contains_node_44e980
        ck = assets.pool_contains_key_44e99c
        r = cn([0x500, 0x600], 0x600)
        self.assertEqual((r["branch"], r["ret_eax"], r["found_index"]),
                         ("found_ret1", 1, 1))
        self.assertEqual((cn([], 1)["branch"], cn([], 1)["ret_eax"]),
                         ("empty_ret0", 0))
        self.assertEqual((cn([1, 2], 3)["branch"],
                          cn([1, 2], 3)["ret_eax"]),
                         ("not_found_ret0", 0))
        r = ck([10, 20], 20)
        self.assertEqual((r["branch"], r["ret_eax"], r["found_index"]),
                         ("found_ret1", 1, 1))
        self.assertEqual((ck([0x100000010], 16)["branch"],
                          ck([0x100000010], 16)["ret_eax"]),
                         ("found_ret1", 1))
        self.assertEqual((ck([], 16)["branch"], ck([], 16)["ret_eax"]),
                         ("empty_ret0", 0))
        self.assertEqual(ck([16], 15)["ret_eax"], 0)

    def test_poolmovetail_44e9b8(self):
        # slice 665: pool move-to-tail 44e9b8 (unlink + append same list)
        mt = assets.pool_move_to_tail_44e9b8
        r = mt([1, 2, 3], 1)
        self.assertEqual((r["branch"], r["out"], r["count"]),
                         ("moved_to_tail", [2, 3, 1], 3))
        r = mt([1, 2, 3], 3)
        self.assertEqual((r["out"], r["count"]), ([1, 2, 3], 3))
        r = mt([7], 7)
        self.assertEqual((r["out"], r["count"]), ([7], 1))
        r = mt([1, 2], 9)
        self.assertEqual((r["branch"], r["out"]),
                         ("node_absent_seam", [1, 2]))
        self.assertEqual(mt([1, 2, 3], 2)["out"], [1, 3, 2])

    def test_poolmoveafter_44ea14(self):
        # slice 666: pool move-after 44ea14 (unlink, head/after insert)
        ma = assets.pool_move_after_44ea14
        r = ma([1, 2, 3], 3, None)
        self.assertEqual((r["branch"], r["out"], r["count"]),
                         ("moved_to_head", [3, 1, 2], 3))
        self.assertEqual(ma([1, 2, 3], 1, 2)["out"], [2, 1, 3])
        self.assertEqual(ma([1, 2, 3], 1, None)["out"], [1, 2, 3])
        self.assertEqual(ma([1, 2, 3], 2, 3)["out"], [1, 3, 2])
        r = ma([1, 2], 9, 1)
        self.assertEqual((r["branch"], r["out"]),
                         ("node_absent_seam", [1, 2]))
        r = ma([1, 2], 1, 9)
        self.assertEqual((r["branch"], r["out"]),
                         ("after_absent_seam", [2, 1]))

    def test_poolcbiter_44ea80(self):
        # slice 667: callback iterate 44ea80 saved-arg / 44eaac next-arg
        it = assets.pool_cb_iterate_44ea80
        inn = assets.pool_cb_iterate_next_44eaac
        r = it(0x472184, [1, 2, 3], True)
        self.assertEqual((r["branch"], r["ret_eax"], r["calls"],
                          r["cb_arg2"]),
                         ("iterated_ret0", 0, 3, "saved_ebx"))
        r = it(0x472184, [1], False)
        self.assertEqual((r["branch"], r["ret_eax"], r["calls"]),
                         ("cb_null_ret_listptr", 0x472184, 0))
        self.assertEqual((inn(0x472184, [], True)["branch"],
                          inn(0x472184, [], True)["ret_eax"]),
                         ("empty_ret0", 0))
        r = inn(0x472184, [9, 9], True)
        self.assertEqual((r["branch"], r["calls"], r["cb_arg2"]),
                         ("iterated_ret0", 2, "next_node"))
        self.assertEqual(inn(0x472184, [1], False)["ret_eax"], 0x472184)

    def test_globalappend_44ead0(self):
        # slice 668: global append 44ead0 + pop-head 44eb14 (desc 472680)
        ga = assets.global_append_44ead0
        gp = assets.global_pop_head_44eb14
        r = ga([], 0x111)
        self.assertEqual((r["branch"], r["out"], r["count"], r["first"],
                          r["last"]),
                         ("append_empty", [0x111], 1, 0x111, 0x111))
        r = ga([0x111], 0x222)
        self.assertEqual((r["branch"], r["out"], r["count"], r["last"]),
                         ("append_tail", [0x111, 0x222], 2, 0x222))
        r = gp([0x111, 0x222])
        self.assertEqual((r["branch"], r["out"], r["count"],
                          r["ret_node"], r["error_arg"]),
                         ("popped_head", [0x222], 1, 0x111, None))
        r = gp([])
        self.assertEqual((r["branch"], r["count"], r["ret_node"],
                          r["error_arg"]),
                         ("empty_error_seam", 0, None, 0xC))

    def test_globalinsertwrap_44eb64(self):
        # slice 669: global insert wrap 44eb64 (insert, store input-4)
        gi = assets.global_insert_wrap_44eb64
        r = gi(0x1000, True)
        self.assertEqual((r["branch"], r["stored_value"], r["desc"]),
                         ("stored_input_minus4", 0xFFC, 0x462354))
        r = gi(0x1000, False)
        self.assertEqual((r["branch"], r["stored_value"]),
                         ("insert_null_error_seam", None))
        self.assertEqual(gi(0, True)["stored_value"], 0xFFFFFFFC)
        self.assertEqual(gi(5, True)["stored_value"], 1)

    def test_heapbestfit_44eb8c(self):
        # slice 670: heap best-fit 44eb8c (unsigned walk, alloc fallback)
        bf = assets.heap_bestfit_44eb8c
        r = bf(15, [10, 20, 30], True)
        self.assertEqual((r["branch"], r["best_index"], r["best_size"]),
                         ("fit_found_seam", 1, 20))
        self.assertEqual(bf(20, [10, 20, 30], True)["best_index"], 1)
        self.assertEqual(bf(20, [20, 20], True)["best_index"], 0)
        r = bf(31, [10, 20], True)
        self.assertEqual((r["branch"], r["req_stored"], r["alloc_null"]),
                         ("no_fit_alloc_stored", 31, False))
        r = bf(31, [10, 20], False)
        self.assertEqual((r["branch"], r["alloc_null"]),
                         ("alloc_null_ret0", True))
        self.assertEqual(bf(5, [], True)["branch"], "no_fit_alloc_stored")
        self.assertEqual(bf(0, [0], True)["best_index"], 0)
        r = bf(0, [0, 5], True)
        self.assertEqual((r["best_index"], r["best_size"]), (1, 5))
        self.assertEqual(bf(0, [0, 0], True)["best_index"], 1)

    def test_poolcheck_44ec30(self):
        # slice 671: pool list integrity check 44ec30
        pc = assets.pool_check_44ec30
        good = {1: (0, 2), 2: (1, 3), 3: (2, 0)}
        r = pc(1, 3, 3, good)
        self.assertEqual((r["branch"], r["ret_eax"], r["walked"]),
                         ("ok_ret1", 1, 3))
        r = pc(0, 0, 0, {})
        self.assertEqual((r["branch"], r["ret_eax"], r["walked"]),
                         ("ok_ret1", 1, 0))
        self.assertEqual(pc(0, 0, 2, {})["branch"], "count_mismatch")
        self.assertEqual(pc(1, 3, 3, {1: (0, 2), 2: (0, 3),
                                      3: (2, 0)})["branch"],
                         "cur_prev_mismatch")
        self.assertEqual(pc(1, 2, 3, good)["branch"], "last_mismatch")
        self.assertEqual(pc(1, 3, 2, good)["branch"], "count_mismatch")
        self.assertEqual(pc(1, 3, 3, {1: (0, 2), 2: (1, 3),
                                      3: (1, 0)})["branch"],
                         "cur_prev_mismatch")

    def test_tinygetters_44ec88(self):
        # slice 672: pool first/next getters + hexchar builder
        self.assertEqual(assets.pool_first_44ec88(0x500)["ret_eax"], 0x500)
        self.assertEqual(assets.pool_next_44ec8c(0x600)["ret_eax"], 0x600)
        hx = assets.hexchar_44ece4
        self.assertEqual([hx(v)["ret_eax"] for v in (0, 9, 10, 35, 36)],
                         [0x30, 0x39, 0x61, 0x7A, 0x7B])
        self.assertEqual(hx(0xFFFFFFFF)["ret_eax"], 0x2F)
        self.assertEqual(hx(0x7FFFFFFF)["ret_eax"], 0x8000002F)
        self.assertEqual(hx(0xFFFFFFF0)["steps"], ["add30_ret"])

    def test_threadfind_44ec90(self):
        # slice 673: thread find 44ec90 (lock walk, helper on found)
        tf = assets.thread_find_44ec90
        r = tf(8, [7, 8])
        self.assertEqual((r["branch"], r["ret_eax"], r["found_index"]),
                         ("found_helper_seam", None, 1))
        self.assertEqual(tf(7, [7, 8])["found_index"], 0)
        r = tf(9, [7, 8])
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("not_found_ret_minus1", 0xFFFFFFFF))
        r = tf(1, [])
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("empty_ret_minus1", 0xFFFFFFFF))

    def test_tmpname_44ecf0(self):
        # slice 674: tmpname builder 44ecf0 (t + hex4 + _ + hex2 + .tmp)
        tn = assets.tmpname_44ecf0
        r = tn(0x1234, 0xAB)
        self.assertEqual(r["name"], b"t1234_ab.tmp")
        self.assertEqual((len(r["bytes"]), r["bytes"][12]), (13, 0))
        self.assertEqual(tn(0, 0)["name"], b"t0000_00.tmp")
        self.assertEqual(tn(0xFFFF, -1)["name"], b"tffff_ff.tmp")
        self.assertEqual(tn(0xABCD, 0x5)["name"], b"tabcd_05.tmp")

    def test_streamclose_44ed55(self):
        # slice 675: stream close 44ed55 (field gate, flush/trunc OR)
        sc = assets.stream_close_44ed55
        r = sc(True, 0x10, True, False, True, True, 0x2A, 5)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("gate_ret_minus1", 0xFFFFFFFF))
        r = sc(False, 0x10, False, True, False, False, 0x2A, 5)
        self.assertEqual((r["branch"], r["ret_eax"]), ("closed", 0x2A))
        r = sc(False, 0, True, False, True, True, 0x2A, 5)
        self.assertEqual(r["ret_eax"], 5)
        self.assertEqual(sc(False, 0x10, True, False, False, False,
                            0x2A, 5)["ret_eax"], 0x2F)
        self.assertEqual(sc(False, 0x110, False, True, False, False,
                            7, 0)["ret_eax"], 7)

    def test_strlower_44ee00(self):
        # slice 676: lowercase-in-place 44ee00 (A-Z only, NUL stop)
        lo = assets.str_lower_inplace_44ee00
        self.assertEqual(lo(b"AbC\x00ZZ")["out"], b"abc\x00ZZ")
        self.assertEqual(lo(b"HELLO")["out"], b"hello")
        self.assertEqual(lo(b"@`{")["out"], b"@`{")
        self.assertEqual(lo(b"Z[\\")["out"], b"z[\\")
        self.assertEqual(lo(b"\xc1Z")["out"], b"\xc1z")
        self.assertEqual(lo(b"")["out"], b"")

    def test_strcmpchunk_44ee30(self):
        # slice 677: strcmp 44ee30 chunk-boundary pins (s233 re-verified)
        sc = assets.strcmp_44ee30
        self.assertEqual(sc(b"x" * 32, b"x" * 32), 0)
        self.assertEqual(sc(b"x" * 20 + b"a", b"x" * 20 + b"b"), -1)
        self.assertEqual(sc(b"x" * 16, b"x" * 16 + b"y"), -1)
        self.assertEqual(sc(b"x" * 16 + b"y", b"x" * 16), 1)
        self.assertEqual(sc(b"a" * 17 + b"\x00zz", b"a" * 17), 0)

    def test_streamflags_44eed1(self):
        # slice 678: stream flags builder 44eed1 (open/ext/common bits)
        sf = assets.stream_flags_44eed1
        self.assertEqual(sf(0, b"file", False, 0)["ret_eax"], 0x81B6)
        self.assertEqual(sf(0, b"file.EXE", False, 0)["ret_eax"], 0x81FF)
        self.assertEqual(sf(0, b"file.exe", False, 0)["ret_eax"], 0x81B6)
        self.assertEqual(sf(0x20, b"file.EXE", True, 2)["ret_eax"], 0x21B6)
        self.assertEqual(sf(0x10, b"file", False, 0)["ret_eax"], 0x41FF)
        r = sf(0x21, b"con", True, 3)
        self.assertEqual((r["ret_eax"], "con_name_conin" in r["steps"]),
                         (0x2124, True))
        self.assertEqual(sf(0x20, b"x", False, 2)["ret_eax"], 0x81B6)
        self.assertEqual(sf(0, b"f\x00.EXE", False, 0)["ret_eax"], 0x81B6)

    def test_pathgate_44ef7d(self):
        # slice 679: path head gate 44ef7d (empty/wildcard -> errno -1)
        pg = assets.path_gate_head_44ef7d
        r = pg(True, False)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("gate_ret_minus1", 0xFFFFFFFF))
        self.assertEqual(pg(False, True)["branch"], "gate_ret_minus1")
        r = pg(False, False)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("continue_seam", None))

    def test_pathdrive_44efad(self):
        # slice 680: path drive/root segment 44efad (root vs stat seams)
        pd = assets.path_drive_segment_44efad
        bs = bytes([92])
        r = pd(b"C:" + bs, True, True)
        self.assertEqual((r["branch"], r["is_root"]),
                         ("root_seam", True))
        r = pd(b"C:" + bs, False, True)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("gate_ret_minus1", 0xFFFFFFFF))
        self.assertEqual(pd(b"dir" + bs + b"file", True, True)["branch"],
                         "continue_seam")
        self.assertEqual(pd(b"dir" + bs + b"file", True, False)["branch"],
                         "gate_seam")
        self.assertEqual(pd(b"/", True, True)["branch"], "root_seam")
        r = pd(b"C:", True, True)
        self.assertEqual((r["branch"], r["is_root"]),
                         ("continue_seam", False))

    def test_pathdrivechar_44f034(self):
        # slice 681: path drive-char segment 44f034 (index x2, field, flags)
        pd = assets.path_drivechar_segment_44f034
        bs = bytes([92])
        r = pd(b"C:" + bs + b"x", 0x44, 0x63, 0x1234, 0x81B6)
        self.assertEqual((r["drive_char"], r["drive_index"],
                          r["store0"], r["store12"], r["store16"],
                          r["flags_word"]),
                         (67, 1, 1, 1, 0x1234, 0x81B6))
        r = pd(b"rel", 0x43, 0x61, -1, 0x1FFFF)
        self.assertEqual((r["drive_char"], r["drive_index"],
                          r["store16"], r["flags_word"]),
                         (67, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFF))
        self.assertEqual(pd(b"C", 0x44, 0x62, 0, 0)["drive_index"], 0)

    def test_pathtime_44f07e(self):
        # slice 682: path time segment 44f07e (word-compare reuse blocks)
        pt = assets.path_time_segment_44f07e
        r = pt(0x1000A, 20, 10, 20, 10, 21, 111, 222, 333, 0x5000)
        self.assertEqual((r["store1e"], r["store22"], r["store1a"],
                          r["reuse1"], r["reuse2"]),
                         (111, 111, 333, True, False))
        self.assertEqual((r["word10"], r["word_a"], r["dword_c"],
                          r["store2a"], r["byte_38"], r["ret_eax"]),
                         (0, 1, 0, 0x5000, 0, 0))
        r = pt(1, 2, 3, 4, 5, 6, 111, 222, 333, 0x5000)
        self.assertEqual((r["store22"], r["store1a"],
                          r["reuse1"], r["reuse2"]),
                         (222, 333, False, False))

    def test_codeclazy_44f1e0(self):
        # slice 683: codec lazy-init 44f1e0 + dispatch 44f230
        li = assets.codec_lazy_init_44f1e0
        cd = assets.codec_dispatch_44f230
        r = li(True, 5)
        self.assertEqual((r["branch"], r["ret_eax"], r["cached_store"]),
                         ("cached_ret0", 0, None))
        r = li(False, 0)
        self.assertEqual((r["branch"], r["ret_eax"], r["cached_store"],
                          r["reporter_arg"]),
                         ("init_fail_reporter_seam", None, 0, 0x2710))
        r = li(False, 0x500)
        self.assertEqual((r["branch"], r["ret_eax"], r["cached_store"]),
                         ("init_ok_ret0", 0, 0x500))
        r = cd()
        self.assertEqual((r["branch"], r["edx_arg"], r["desc"]),
                         ("dispatch_seam", 0, 0x4623A4))

    def test_codecsurface_44f25a(self):
        # slice 684: codec surface 44f25a (prod reinit gate, JT dispatch)
        cs = assets.codec_surface_44f25a
        W, H = 0x000A0000, 0x00140000
        r = cs(W, H, 1, 100, 0xF20, 0xABC, 0xCAFE)
        self.assertEqual((r["branch"], r["ret_eax"], r["prod"]),
                         ("mode1_seam", 0xCAFE, 200))
        self.assertEqual(cs(W, H, 0, 100, 0xF20, 0, 0xCAFE)["ret_eax"],
                         0xF20)
        r = cs(W, H, 4, 100, 0xF20, 0xABC, 0xCAFE)
        self.assertEqual((r["branch"], r["reporter_arg"], r["ret_eax"]),
                         ("bad_mode_reporter", 0x2711, 0))
        self.assertEqual(cs(W, H, 2, 9999, 0xF20, 0, 0xCAFE)["branch"],
                         "mode2_seam")
        r = cs(W, H, 1, 100, 0xF20, 0, 0xCAFE)
        self.assertEqual((r["branch"], r["reporter_arg"]),
                         ("reinit_fail_reporter", 0x2710))
        self.assertEqual(cs(W, H, 3, 9999, 0xF20, 0, 0xBEEF)["ret_eax"],
                         0xBEEF)

    def test_lzss_44f9c4(self):
        # slice 685: LZSS decompress 44f9c4 (literal/escape/match tokens)
        lz = assets.lzss_decompress_44f9c4
        self.assertEqual(lz(b"ABC")["out"], b"ABC")
        self.assertEqual(lz(b"ABC" + bytes([0xF3, 0, 0]))["out"],
                         b"ABCABC")
        self.assertEqual(lz(bytes([0xEF, 0xEF]))["out"], b"\xef")
        self.assertEqual(lz(b"A" + bytes([0xF0, 0, 0]))["out"], b"A")
        self.assertEqual(lz(b"A" + bytes([0xF3, 0, 0]))["out"], b"AAAA")
        self.assertEqual(lz(b"")["out"], b"")

    def test_rle_44f7cc(self):
        # slice 686: RLE decompress 44f7cc (literal <c0, run >=c0)
        rle = assets.rle_decompress_44f7cc
        self.assertEqual(rle(b"AB")["out"], b"AB")
        self.assertEqual(rle(bytes([0xC3]) + b"x")["out"], b"xxx")
        self.assertEqual(rle(bytes([0xC0]) + b"x")["out"], b"")
        self.assertEqual(rle(b"A" + bytes([0xC2]) + b"yB")["out"],
                         b"AyyB")
        self.assertEqual(rle(bytes([0xFF]) + b"z")["out"], b"z" * 63)
        self.assertEqual(rle(b"")["out"], b"")

    def test_lzsscomp_44f820(self):
        # slice 687: LZSS compress 44f820 (greedy match emit, s685 inverse)
        lz = assets.lzss_compress_44f820
        dec = assets.lzss_decompress_44f9c4
        self.assertEqual(lz(b"ABCABC")["out"], b"ABC\xf3\x00\x00")
        self.assertEqual(lz(b"AAAA")["out"], b"AAAA")
        self.assertEqual(lz(bytes([0xEF, 0xEF]))["out"],
                         bytes([0xEF, 0xEF, 0xEF, 0xEF]))
        self.assertEqual(lz(b"hello hello hello")["out"],
                         b"hello \xf6\x00\x00\xf5\x00\x00")
        self.assertEqual(lz(b"")["out"], b"")
        for s in (b"ABCABC", b"hello hello hello", bytes([0xEF, 0xEF])):
            self.assertEqual(dec(lz(s)["out"])["out"], s)

    def test_mode3block_44f6c4(self):
        # slice 688: mode3 blocked decompress 44f6c4 (tag len/flag blocks)
        m3 = assets.mode3_block_decompress_44f6c4
        r = m3(bytes([5]) + b"AB", 16, 2)
        self.assertEqual((r["out"][:2], r["dstoff"], len(r["out"])),
                         (b"AB", 2, 16))
        r = m3(bytes([4, 1]), 16, 5)
        self.assertEqual((r["out"], r["dstoff"]),
                         (bytes(16), 2))
        self.assertEqual(m3(bytes([5]) + b"AB", 1, 2)["branch"],
                         "over_limit_reporter")
        r = m3(bytes([3]) + b"Z", 8, 0)
        self.assertEqual((r["branch"], r["out"]), ("done", bytes(8)))
        r = m3(bytes([5]) + b"AB", 2, 2)
        self.assertEqual((r["branch"], r["out"][:2], r["dstoff"]),
                         ("done", b"AB", 2))

    def test_rectstagea_44fc18(self):
        # slice 689: rect stage-A gate 44fc18 (signed beyond-both ret0)
        rs = assets.rect_stagea_44fc18
        R = (10, 10, 20, 20)
        r = rs((15, 15), (25, 25), R, True, 1)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("contains_tail_seam", 1))
        self.assertEqual(rs((0, 15), (5, 15), R, False, 0)["branch"],
                         "ret0_stagea")
        self.assertEqual(rs((35, 15), (40, 15), R, False, 0)["branch"],
                         "ret0_stagea")
        self.assertEqual(rs((15, 0), (20, 5), R, False, 0)["branch"],
                         "ret0_stagea")
        self.assertEqual(rs((15, 35), (20, 40), R, False, 0)["branch"],
                         "ret0_stagea")
        r = rs((15, 15), (25, 25), R, False, 0)
        self.assertEqual((r["branch"], r["right_m1"], r["bot_m1"]),
                         ("continue_fcbf_seam", 29, 29))
        self.assertEqual(rs((5, 15), (15, 15), R, False, 0)["branch"],
                         "continue_fcbf_seam")
        self.assertEqual(rs((35, 15), (15, 15), R, False, 0)["branch"],
                         "continue_fcbf_seam")
        self.assertEqual(rs((15, 0), (20, 15), R, False, 0)["branch"],
                         "continue_fcbf_seam")
        self.assertEqual(rs((15, 35), (20, 15), R, False, 0)["branch"],
                         "continue_fcbf_seam")

    def test_rectstageb_44fcbf(self):
        # slice 690: rect stage-B gate 44fcbf (any fail -> clip seam)
        rb = assets.rect_stageb_44fcbf
        R = (10, 10, 20, 20)
        r = rb((15, 15), (25, 25), R)
        self.assertEqual((r["branch"], r["right_m1"], r["bot_m1"]),
                         ("success_tail_seam", 29, 29))
        r = rb((5, 15), (25, 25), R)
        self.assertEqual((r["branch"], r["steps"][-1]),
                         ("clip_fd0a_seam", "p1x_lt_rectx_clip"))
        self.assertEqual(rb((15, 15), (5, 15), R)["steps"][-1],
                         "rectx_gt_p2x_clip")
        self.assertEqual(rb((15, 15), (35, 15), R)["steps"][-1],
                         "p2x_gt_right_clip")
        self.assertEqual(rb((15, 35), (20, 15), R)["steps"][-1],
                         "p1y_gt_bot_clip")
        self.assertEqual(rb((15, 0), (20, 15), R)["steps"][-1],
                         "p1y_lt_recty_clip")
        self.assertEqual(rb((10, 15), (25, 25), R)["branch"],
                         "success_tail_seam")
        self.assertEqual(rb((15, 15), (29, 15), R)["branch"],
                         "success_tail_seam")
        self.assertEqual(rb((15, 15), (15, 5), R)["steps"][-1],
                         "recty_gt_p2y_clip")
        self.assertEqual(rb((35, 15), (35, 15), R)["steps"][-1],
                         "p1x_gt_right_clip")
        self.assertEqual(rb((15, 15), (25, 35), R)["steps"][-1],
                         "p2y_gt_bot_clip")

    def test_rectclip_44fd0a(self):
        # slice 691: rect clip-left 44fd0a (interpolate y at rectx)
        cl = assets.rect_clip_left_44fd0a
        r = cl((0, 0), (20, 10), 5)
        self.assertEqual((r["branch"], r["new_p1"]), ("clipped", (5, 2)))
        self.assertEqual(cl((0, 10), (20, 0), 5)["new_p1"], (5, 8))
        self.assertEqual(cl((0, 7), (0, 9), 5)["new_p1"], (5, 0))
        r = cl((10, 3), (20, 10), 5)
        self.assertEqual((r["branch"], r["new_p1"]),
                         ("no_clip", (10, 3)))
        self.assertEqual(cl((5, 1), (5, 2), 5)["branch"], "no_clip")

    def test_rectclip2_44fd7d(self):
        # slice 692: rect clips p2-left + p1-right 44fd7d/44fde6
        cb = assets.rect_clip_p2left_p1right_44fd7d
        r = cb((20, 0), (0, 10), 5, 29)
        self.assertEqual((r["new_p2"], r["new_p1"], r["p1_clipped"]),
                         ((5, 17), (20, 0), False))
        r = cb((40, 0), (20, 10), 5, 29)
        self.assertEqual((r["new_p1"], r["new_p2"], r["p1_clipped"]),
                         ((29, 6), (20, 10), True))
        self.assertEqual(cb((40, 3), (40, 9), 5, 29)["new_p1"], (29, 0))
        self.assertEqual(cb((20, 0), (20, 10), 5, 29)["new_p2"], (20, 10))
        r = cb((40, 0), (0, 10), 5, 29)
        self.assertEqual((r["new_p1"], r["new_p2"]), ((29, 3), (5, 18)))
        r = cb((29, 7), (29, 3), 5, 29)
        self.assertEqual((r["new_p1"], r["p1_clipped"]), ((29, 7), False))
        self.assertEqual(cb((0, 3), (0, 9), 5, 29)["new_p2"], (5, 0))

    def test_rectclip45_44fe56(self):
        # slice 693: rect clips p2-right + p1-top 44fe56/44fec6
        cb = assets.rect_clip_p2right_p1top_44fe56
        r = cb((20, 0), (40, 10), 40, 0, 10, 29)
        self.assertEqual((r["new_p2"], r["new_p1"], r["clip4"],
                          r["clip5"]),
                         ((29, 4), (40, 10), True, True))
        r = cb((20, 0), (40, 10), 20, 15, 10, 29)
        self.assertEqual((r["clip4"], r["clip5"]), (False, False))
        r = cb((20, 5), (20, 5), 99, 5, 10, 29)
        self.assertEqual((r["new_p2"], r["new_p1"]),
                         ((29, 0), (0, 10)))

    def test_rectclip6_44ff3b(self):
        # slice 694: rect clip6 p2-top 44ff3b (struct skip, orig interp)
        c6 = assets.rect_clip_p2top_44ff3b
        r = c6((20, 20), (40, 0), (40, 0), 10)
        self.assertEqual((r["branch"], r["new_p2"], r["clipped"]),
                         ("clipped", (30, 10), True))
        r = c6((20, 20), (40, 0), (40, 15), 10)
        self.assertEqual((r["branch"], r["new_p2"]),
                         ("no_clip", (40, 15)))
        self.assertEqual(c6((20, 5), (40, 5), (40, 0), 10)["new_p2"],
                         (0, 10))
        self.assertEqual(c6((20, 20), (40, 0), (40, 10), 10)["branch"],
                         "no_clip")

    def test_rectclipbottoms_44ffad(self):
        # slice 695: rect bottom clips p1/p2 44ffad/45000b (struct skip)
        bc = assets.rect_clip_bottoms_44ffad
        r = bc((0, 40), (20, 0), 40, 0, 29)
        self.assertEqual((r["new_p1"], r["new_p2"], r["clip7"],
                          r["clip8"]),
                         ((6, 29), (20, 0), True, False))
        self.assertEqual(bc((0, 0), (20, 40), 0, 40, 29)["new_p2"],
                         (14, 29))
        r = bc((0, 40), (20, 40), 40, 40, 29)
        self.assertEqual((r["new_p1"], r["new_p2"]), ((0, 29), (0, 29)))
        r = bc((0, 29), (20, 29), 29, 29, 29)
        self.assertEqual((r["clip7"], r["clip8"]), (False, False))

    def test_rectfinal_450069(self):
        # slice 696: rect final contains 450069 + interp 45009c
        fc = assets.rect_final_contains_450069
        ip = assets.interp_45009c
        self.assertEqual((fc(1, 1)["branch"], fc(1, 1)["ret_eax"]),
                         ("both_ok_ret1", 1))
        self.assertEqual(fc(0, 1)["branch"], "p1_fail_ret0")
        self.assertEqual(fc(1, 0)["branch"], "p2_fail_ret0")
        self.assertEqual(ip(0, 0, 10, 20, 5)["ret_eax"], 10)
        self.assertEqual((ip(7, 3, 3, 9, 9)["branch"],
                          ip(7, 3, 3, 9, 9)["ret_eax"]),
                         ("den0_ret0", 0))
        self.assertEqual(ip(0, 0, 3, 10, 1)["ret_eax"], 3)

    def test_strpbrk_455e09(self):
        # slice 697: strpbrk 455e09 (bitmap charset scan -> first match)
        sp = assets.strpbrk_455e09
        r = sp(b"file*name", b"*?")
        self.assertEqual((r["branch"], r["ret_offset"]), ("match", 4))
        self.assertEqual(sp(b"file", b"*?")["ret_offset"], None)
        self.assertEqual(sp(b"ab?", b"*?")["ret_offset"], 2)
        self.assertEqual(sp(b"", b"*?")["branch"], "no_match")
        self.assertEqual(sp(b"a?b", b"*\x00?")["ret_offset"], None)
        self.assertEqual(sp(b"*", b"*?")["ret_offset"], 0)

    def test_charsetbitmap_458908(self):
        # slice 698: charset bitmap builder 458908 (zero32, set bits)
        cb = assets.charset_bitmap_458908
        b = cb(b"*?")["bitmap"]
        self.assertEqual((len(b), b[5], b[7]), (32, 4, 128))
        self.assertEqual(cb(b"")["bitmap"], bytes(32))
        self.assertEqual(cb(b"\x00*")["bitmap"], bytes(32))
        self.assertEqual(cb(b"\xff")["bitmap"][31], 128)
        self.assertEqual(cb(b"**")["bitmap"][5], 4)

    def test_accesswrap_455e53(self):
        # slice 699: access wrap 455e53 (thunk nonzero -> 0, zero -> errno)
        aw = assets.access_wrap_455e53
        r = aw(1)
        self.assertEqual((r["branch"], r["ret_eax"]), ("ok_ret0", 0))
        r = aw(0)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("fail_errno_seam", None))
        self.assertEqual(aw(-1)["branch"], "ok_ret0")
        self.assertEqual(aw(0x100000000)["branch"], "fail_errno_seam")

    def test_dosunpack_455e6c(self):
        # slice 700: DOS time unpack 455e6c (tm fields + mktime seam)
        du = assets.dos_unpack_455e6c
        r = du(0x58CF, 0x6DAF, 999)
        self.assertEqual(r["fields"],
                         {"sec": 30, "min": 45, "hour": 13, "mday": 15,
                          "mon": 5, "year": 124, "isdst": 0xFFFFFFFF})
        self.assertEqual(r["ret_eax"], 999)
        f = du(0, 0, 0)["fields"]
        self.assertEqual((f["year"], f["mon"], f["mday"], f["sec"]),
                         (80, -1, 0, 0))

    def test_ldoubleround_458946(self):
        # slice 701: ldouble round 458946 (copy, exp gates, mask+convert)
        lr = assets.ldouble_round_458946
        r = lr(0, 0x3FF00000)
        self.assertEqual((r["branch"], r["a_pair"], r["b_pair"]),
                         ("normal", (0, 0), (0, 0x3FF00000)))
        self.assertEqual(lr(0x1234, 0)["branch"], "exp0_zero_b")
        self.assertEqual(lr(0x1234, 0)["b_pair"], (0, 0))
        self.assertEqual(lr(0x1234, 0x43300000)["branch"], "huge_zero_a")
        self.assertEqual(lr(0x1234, 0x43300000)["a_pair"], (0, 0))
        self.assertEqual(lr(0x1234, 0x3FE00000)["branch"],
                         "underflow_zero_b")
        r = lr(0xDEADBEEF, 0x41412345)
        self.assertEqual(r["b_pair"], (0x80000000, 0x41412345))
        self.assertEqual(r["a_pair"], (3149922304, 1072147311))
        self.assertEqual(lr(0xDEADBEEF, 0xC1412345)["a_pair"],
                         (3149922304, 3219630959))

    def test_hexu64_4589d6(self):
        # slice 702: hex-string u64 accumulate 4589d6 (digit=byte&15)
        hx = assets.hex_u64_double_4589d6
        r = hx(b"0")
        self.assertEqual((r["acc"], r["ret_pair"]), (0, (0, 0)))
        self.assertEqual(hx(b"123")["acc"], 123)
        self.assertEqual(hx(b"ff")["acc"], 66)
        self.assertEqual(hx(b"A")["acc"], 1)
        self.assertEqual(hx(b"12\x0034")["acc"], 12)
        self.assertEqual(hx(b"")["acc"], 0)

    def test_powhead_458a72(self):
        # slice 703: pow-scale head 458a72 (exp compare, scale/convert seams)
        ps = assets.pow_scale_head_458a72
        r = ps(5, 5, 0x1234, 777, 42)
        self.assertEqual((r["branch"], r["ret_eax"], r["conv_eax"],
                          r["exp_diff"]),
                         ("skip_scale", 42, 777, 0))
        r = ps(3, 10, 0x1234, 777, 42)
        self.assertEqual((r["branch"], r["exp_diff"]), ("scaled", 7))
        self.assertEqual(ps(10, 3, 0, 1, 2)["exp_diff"], 0xFFFFFFF9)

    def test_abnormal_458bd0(self):
        # slice 704: abnormal termination wrap 458bd0 (thunk + msg write)
        r = assets.abnormal_term_458bd0()
        self.assertEqual((r["branch"], r["edx_arg"], r["msg_va"]),
                         ("abnormal_seam", 0xFF, 0x45DCD8))
        self.assertEqual(r["steps"][0], "call_exp_thunk_46296c_seam")

    def test_heapadj_458be8(self):
        # slice 705: heap size-adjust head 458be8 (align8, min16, largest gate)
        ha = assets.heap_size_adjust_458be8
        self.assertEqual((ha(0, 100)["branch"], ha(0, 100)["ret_eax"]),
                         ("fail_zero", 0))
        r = ha(1, 16)
        self.assertEqual((r["branch"], r["adjusted"]),
                         ("adjusted_ready", 16))
        r = ha(5, 16)
        self.assertEqual((r["branch"], r["adjusted"]),
                         ("adjusted_ready", 16))
        self.assertEqual(ha(0xFFFFFFF6, 0xFFFFFFFF)["branch"], "fail_zero")
        self.assertEqual(ha(100, 1000)["adjusted"], 104)

    def test_heapwalk_458c0c(self):
        # slice 706: heap walk/split 458c0c (first fit, split vs whole)
        hw = assets.heap_walk_split_458c0c
        r = hw(32, [16, 64])
        self.assertEqual((r["branch"], r["block_index"], r["remainder"]),
                         ("split_seam", 1, 32))
        r = hw(32, [40])
        self.assertEqual((r["branch"], r["block_index"], r["remainder"]),
                         ("whole_seam", 0, 8))
        r = hw(32, [16, 16])
        self.assertEqual((r["branch"], r["block_index"], r["remainder"]),
                         ("fail_zero", None, None))
        r = hw(32, [48])
        self.assertEqual((r["branch"], r["remainder"]),
                         ("split_seam", 16))
        r = hw(16, [16])
        self.assertEqual((r["branch"], r["block_index"], r["remainder"]),
                         ("whole_seam", 0, 0))

    def test_heapbinwalk_458d15(self):
        # slice 707: heap bin walk 458d15 (skip used, attempts dec, free/sentinel)
        bw = assets.heap_bin_walk_458d15
        r = bw(2, [0x11, 0x21, 0x10])
        self.assertEqual((r["branch"], r["block_index"], r["attempts_left"]),
                         ("recheck", None, 0))
        r = bw(5, [0x11, 0xFFFFFFFF])
        self.assertEqual((r["branch"], r["attempts_left"]), ("recheck", 4))
        r = bw(1, [0x11, 0x10])
        self.assertEqual((r["branch"], r["attempts_left"]), ("recheck", 0))
        r = bw(0, [0x11, 0x10])
        self.assertEqual((r["branch"], r["block_index"], r["attempts_left"]),
                         ("free_found", 1, 0xFFFFFFFF))
        r = bw(3, [0x10])
        self.assertEqual((r["branch"], r["block_index"], r["attempts_left"]),
                         ("free_found", 0, 3))

    def test_heaprecheck_458d2d(self):
        # slice 708: heap recheck walk 458d2d (head/head28 start, first addr > esi)
        rw = assets.heap_recheck_walk_458d2d
        r = rw(0x1100, 0x1000, 0x2000, [0x1000, 0x1200, 0x1800])
        self.assertEqual((r["branch"], r["start"], r["pred_index"],
                          r["pred_addr"]),
                         ("pred_found", "head", 1, 0x1200))
        r = rw(0x0900, 0x1000, 0x2000, [0x2000, 0x2200])
        self.assertEqual((r["branch"], r["start"], r["pred_index"]),
                         ("pred_found", "head28", 0))
        r = rw(0x1300, 0x1000, 0x2000, [0x1000, 0x1200])
        self.assertEqual((r["branch"], r["pred_index"], r["pred_addr"]),
                         ("pred_sentinel", None, None))
        r = rw(0x1000, 0x1000, 0x2000, [0x1000, 0x1400])
        self.assertEqual((r["branch"], r["start"], r["pred_index"]),
                         ("pred_found", "head", 1))

    def test_stackprobe_459148(self):
        # slice 709: stack probe 459148 (fs8 vs watermark, grow/fast)
        sp = assets.stack_probe_459148
        r = sp(0x1000, 0x800, 0x1000, 0x20000)
        self.assertEqual((r["branch"], r["ret_eax"], r["watermark_new"],
                          r["restored_edx"]),
                         ("grow", 0x1F7FC, 0x800, 0x1000))
        r = sp(0x1000, 0x800, 0x7FF, 0x20000)
        self.assertEqual((r["branch"], r["watermark_new"]),
                         ("fast", 0x7FF))
        self.assertEqual(sp(0x1000, 0x800, 0x800, 0x20000)["branch"],
                         "grow")
        self.assertEqual(sp(0x1000, 0x800, 0x801, 0x20000)["branch"],
                         "grow")

    def test_mktimehead_4528f6(self):
        # slice 710: mktime head 4528f6 (mon idiv12, bounds, leap/days/secs)
        mk = assets.mktime_head_4528f6
        r = mk(30, 45, 13, 15, 5, 124)
        self.assertEqual((r["branch"], r["days"], r["secs"], r["leap"],
                          r["norm_mon"], r["norm_year"]),
                         ("secs_ready", 45456, 49530, 1, 5, 124))
        r = mk(0, 0, 0, 1, -1, 124)
        self.assertEqual((r["days"], r["norm_mon"], r["norm_year"],
                          r["leap"]),
                         (45259, 11, 123, 0))
        self.assertEqual(mk(0, 0, 0, 1, 0, -200000000)["ret_eax"],
                         0xFFFFFFFF)
        self.assertEqual(mk(0, 0, 0, 1, 0, -184607327)["branch"],
                         "ret_neg1_negyear")
        self.assertEqual(mk(0, 0, 0, 1, -13, 0)["branch"],
                         "ret_neg1_negyear")
        r = mk(-90, 0, 0, 1, 0, 124)
        self.assertEqual((r["days"], r["secs"]), (45289, 86310))
        r = mk(0, 0, 0, 1, 0, 0)
        self.assertEqual((r["days"], r["secs"], r["leap"]), (0, 0, 0))
        self.assertEqual(mk(0, 0, 0, 1, 0, 100)["leap"], 1)
        self.assertEqual(mk(0, 0, 0, 1, 0, 125)["days"], 45656)

    def test_mktimetail_4529b8(self):
        # slice 711: mktime tail 4529b8 (tz/dst adjust, 63de range, recompose)
        mt = assets.mktime_tail_4529b8
        r = mt(45456, 49530, -1, 0, 0, 1)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("ret_recomposed", 1718459130))
        self.assertIn("auto_isdst_4565e7_seam", r["steps"])
        r = mt(45456, 49530, 0, 0, 0, 1)
        self.assertEqual(r["ret_eax"], 1718459130)
        self.assertNotIn("auto_isdst_4565e7_seam", r["steps"])
        self.assertEqual(mt(45456, 49530, 1, 0, 3600, 0)["ret_eax"],
                         1718455530)
        self.assertEqual(mt(45456, 49530, 0, 3600, 0, 0)["ret_eax"],
                         1718462730)
        self.assertEqual(mt(25565, 49530, 0, 0, 0, 0)["branch"],
                         "ret_neg1_range")
        r = mt(25566, 90000, 0, 1, 0, 0)
        self.assertEqual((r["branch"], r["ret_eax"]), ("ret_edge", 3601))
        self.assertEqual(mt(25566, 90000, 0, 0, 0, 0)["branch"],
                         "ret_neg1_edge")
        self.assertEqual(mt(25566, 100, 0, 5, 0, 0)["branch"],
                         "ret_neg1_edge")
        r = mt(30000, -100, 0, 0, 0, 0)
        self.assertEqual((r["ret_eax"], r["days"]), (383011100, 29999))

    def test_errnomap_453f97(self):
        # slice 712: errno map 453f97 (special codes + clamped table sar24)
        em = assets.errno_map_453f97
        r = em(123)
        self.assertEqual((r["branch"], r["errno_code"], r["ret_eax"]),
                         ("map_7b", 1, 0xFFFFFFFF))
        self.assertEqual((em(206)["branch"], em(206)["errno_code"]),
                         ("map_ce", 9))
        self.assertEqual((em(183)["branch"], em(183)["errno_code"]),
                         ("map_b7", 7))
        self.assertEqual((em(0)["branch"], em(0)["errno_code"]),
                         ("table", 0))
        self.assertEqual(em(1)["errno_code"], 11)
        self.assertEqual(em(3)["errno_code"], -1)
        self.assertEqual(em(5)["errno_code"], 36)
        self.assertEqual(em(0x13)["errno_code"], 0)
        self.assertEqual(em(0x14)["errno_code"], 0)
        self.assertEqual(em(0xFFFFFF7B)["branch"], "table")

    def test_heapalloc_44dc20(self):
        # slice 713: heap alloc tiers 44dc20 (GlobalAlloc/commit retry)
        ha = assets.heap_alloc_44dc20
        r = ha(0x100, 0xAAAA0000, 0, 0, 0)
        self.assertEqual((r["branch"], r["tier"], r["ret_eax"]),
                         ("tier1", 1, 0xAAAA0000))
        r = ha(0x100, 0, 0x80, 0xBBBB0000, 0)
        self.assertEqual((r["branch"], r["tier"], r["ret_eax"]),
                         ("commit_short_ret0", 0, 0))
        self.assertNotIn("globalalloc2_seam", r["steps"])
        r = ha(0x100, 0, 0x100, 0xBBBB0000, 0)
        self.assertEqual((r["branch"], r["tier"], r["ret_eax"]),
                         ("tier2", 2, 0xBBBB0000))
        r = ha(0x100, 0, 0x100, 0, 0xCCCC0000)
        self.assertEqual((r["branch"], r["tier"], r["ret_eax"]),
                         ("tier3", 3, 0xCCCC0000))

    def test_heapcalloc_44dc6c(self):
        # slice 714: heap calloc 44dc6c (imul total, alloc44dc20, zero-fill)
        hc = assets.heap_calloc_44dc6c
        r = hc(4, 0x40, 0xAAAA0000, 0, 0, 0)
        self.assertEqual((r["branch"], r["total"], r["ret_eax"]),
                         ("zeroed", 256, 0xAAAA0000))
        r = hc(4, 0x40, 0, 0x80, 0xBBBB0000, 0)
        self.assertEqual((r["branch"], r["ret_eax"]), ("null_ret0", 0))
        self.assertNotIn("memset_zero_44fa50_seam", r["steps"])
        r = hc(0x10000, 0x10000, 0xAAAA0000, 0, 0, 0)
        self.assertEqual((r["branch"], r["total"]), ("zeroed", 0))
        r = hc(3, 7, 0, 0x15, 0xBBBB0000, 0)
        self.assertEqual((r["branch"], r["total"], r["ret_eax"]),
                         ("zeroed", 21, 0xBBBB0000))

    def test_heapstrdup_44dc9c(self):
        # slice 715: heap strdup 44dc9c (scasb strlen, alloc len+1, copy incl NUL)
        hs = assets.heap_strdup_44dc9c
        r = hs(b"abc\x00junk", 0xAAAA0000, 0, 0, 0)
        self.assertEqual((r["branch"], r["alloc_size"], r["copied"],
                          r["ret_eax"]),
                         ("copied", 4, 4, 0xAAAA0000))
        r = hs(b"", 0xAAAA0000, 0, 0, 0)
        self.assertEqual((r["branch"], r["alloc_size"], r["copied"]),
                         ("copied", 1, 1))
        r = hs(b"ab", 0, 0x1, 0xBBBB0000, 0)
        self.assertEqual((r["branch"], r["alloc_size"], r["copied"],
                          r["ret_eax"]),
                         ("null_ret0", 3, 0, 0))
        self.assertNotIn("copy_loop_incl_nul", r["steps"])
        r = hs(b"abcd", 0, 0x3, 0xBBBB0000, 0)
        self.assertEqual((r["branch"], r["alloc_size"], r["ret_eax"]),
                         ("null_ret0", 5, 0))
        r = hs(b"a\x00bc", 0, 0x2, 0xBBBB0000, 0)
        self.assertEqual((r["branch"], r["alloc_size"], r["ret_eax"]),
                         ("copied", 2, 0xBBBB0000))

    def test_heapfree_44dc8c(self):
        # slice 716: heap free 44dc8c (0x55 poison store + GlobalFree)
        hf = assets.heap_free_44dc8c
        r = hf(0xAAAA0000, 0)
        self.assertEqual((r["branch"], r["poisoned_byte"], r["ret_eax"]),
                         ("freed", 0x55, 0))
        self.assertEqual(r["steps"],
                         ["push_saves", "poison_byte_55_store",
                          "globalfree_seam", "pop_ret"])
        r = hf(0xBBBB0000, 0xBBBB0000)
        self.assertEqual(r["ret_eax"], 0xBBBB0000)

    def test_heaprealloc_44dce0(self):
        # slice 717: heap realloc 44dce0 (GlobalReAlloc flags=2 wrapper)
        hr = assets.heap_realloc_44dce0
        r = hr(0xAAAA0000, 0x200, 0xBBBB0000)
        self.assertEqual((r["branch"], r["flags_arg"], r["ret_eax"]),
                         ("realloced", 2, 0xBBBB0000))
        self.assertEqual(r["steps"],
                         ["push_ecx_save", "push_args_flags2",
                          "globalrealloc_seam", "pop_ret"])
        r = hr(0, 0x200, 0)
        self.assertEqual(r["ret_eax"], 0)

    def test_wordzero_44dcf0(self):
        # slice 718: word zero store 44dcf0 (zero [ecx] word, fan out to 3 outs)
        wz = assets.word_zero_store_44dcf0
        r = wz(0xAAAA0000, 0xBBBB0000, 0xCCCC0000, 0xDDDD0000)
        self.assertEqual((r["branch"], r["stored_value"]),
                         ("stored_zero", 0))
        self.assertEqual(r["outs"],
                         [0xAAAA0000, 0xBBBB0000, 0xCCCC0000])
        self.assertEqual(r["steps"],
                         ["push_esi", "zero_word_ecx", "zero_extend_ax",
                          "store_three_outs_seam", "pop_ret"])
        r = wz(0, 0, 0, 0xFFFF)
        self.assertEqual((r["stored_value"], r["outs"]), (0, [0, 0, 0]))

    def test_streamopen_44dd09(self):
        # slice 719: stream open 44dd09 (open seam, mode default, errno map)
        so = assets.stream_open_44dd09
        r = so(0, 0x20, 7, 1)
        self.assertEqual((r["branch"], r["ret_eax"], r["out0"], r["out1"]),
                         ("opened", 0, 7, 0x20))
        r = so(0, 0, 3, 9)
        self.assertEqual((r["branch"], r["out1"]), ("opened", 0xFFFFFFE7))
        r = so(0, 0x20, 0xFFFFFFFF, 1)
        self.assertEqual((r["branch"], r["ret_eax"], r["out0"], r["out1"]),
                         ("open_fail", 0xFFFFFFFF, 0xFFFFFFFF, None))
        self.assertNotIn("setmode_45453c_seam", r["steps"])
        r = so(0, 0x20, 5, 0)
        self.assertEqual((r["branch"], r["ret_eax"], r["errno_code"]),
                         ("mode_fail", 0xFFFFFFFF, 5))

    def test_streamresume_44dd79(self):
        # slice 720: stream resume 44dd79 (seek seam, setmode, register)
        sr = assets.stream_resume_44dd79
        r = sr(7, 0x20, 1, 1)
        self.assertEqual((r["branch"], r["ret_eax"]), ("resumed", 0))
        r = sr(7, 0x20, 0, 1)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("seek_fail", 0xFFFFFFFF))
        self.assertNotIn("setmode_45453c_seam", r["steps"])
        r = sr(7, 0x20, 1, 0)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("mode_fail", 0xFFFFFFFF))
        r = sr(7, 0x20, 0xFFFFFFFF, 5)
        self.assertEqual(r["branch"], "resumed")

    def test_segcommit_443718(self):
        # slice 721: segment commit 443718 (toggle flag, A/B walks, zero path)
        sc = assets.segment_commit_443718
        r = sc(0x100, 0, [1, 2, 3], [9], [0x40, 0x40, 0x40], [0x200], [])
        self.assertEqual((r["branch"], r["ret_eax"], r["flag_out"],
                          r["nodes_processed"]),
                         ("walk_listA", 0xC0, 1, 3))
        r = sc(0x100, 1, [1], [1, 2, 3], [], [0x80, 0x80, 0x80], [])
        self.assertEqual((r["branch"], r["ret_eax"], r["flag_out"],
                          r["nodes_processed"]),
                         ("walk_listB", 0x180, 0, 3))
        r = sc(0x100, 1, [1], [1, 2], [], [0x150, 0x10], [])
        self.assertEqual((r["ret_eax"], r["nodes_processed"]), (0x150, 1))
        r = sc(0, 7, [1, 2, 3], [], [], [], [5, 5, 5])
        self.assertEqual((r["branch"], r["ret_eax"], r["flag_out"],
                          r["nodes_processed"]),
                         ("zero_req_walk", 15, 7, 3))
        r = sc(0x100, 0, [], [1], [], [0x10], [])
        self.assertEqual((r["ret_eax"], r["nodes_processed"],
                          r["flag_out"]), (0, 0, 1))
        r = sc(0x100, 5, [1], [1], [], [0x10], [])
        self.assertEqual((r["branch"], r["flag_out"]), ("walk_listB", 0))

    def testsegnode_4437bc(self):
        # slice 722: segment node 4437bc (RMGR sig gate, zero-req free walk)
        sn = assets.segment_node_4437bc
        r = sn(False, True, 0, [(1, 0x100)])
        self.assertEqual((r["branch"], r["ret_eax"]), ("bad_sig", 0))
        r = sn(True, False, 0, [(1, 0x100)])
        self.assertEqual((r["branch"], r["ret_eax"]), ("bad_sig", 0))
        r = sn(True, True, 0x500, [(1, 0x100)])
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("commit_seam", None))
        r = sn(True, True, 0, [(1, 0x100), (0, 0x200), (3, 0x40)])
        self.assertEqual((r["branch"], r["ret_eax"], r["blocks_freed"]),
                         ("freed_walk", 328, 2))
        r = sn(True, True, 0, [])
        self.assertEqual((r["branch"], r["ret_eax"], r["blocks_freed"]),
                         ("freed_walk", 0, 0))

    def test_segcommitpath_44382e(self):
        # slice 723: segment commit path 44382e (best-fit search, free-all)
        cp = assets.segment_commit_path_44382e
        r = cp(0x100, [(1, 0x80), (1, 0x120), (1, 0x100), (0, 0x60)])
        self.assertEqual((r["branch"], r["ret_eax"], r["best_index"]),
                         ("freed_best", 0x104, 2))
        r = cp(0x1000, [(1, 0x100), (1, 0x200)])
        self.assertEqual((r["branch"], r["ret_eax"], r["blocks_freed"]),
                         ("free_all", 0x308, 2))
        r = cp(0x100, [(1, 0xC0)] * 12)
        self.assertEqual((r["branch"], r["ret_eax"], r["blocks_freed"]),
                         ("free_all", 0x86C, 11))
        r = cp(5, [])
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("empty_ret0", 0))
        r = cp(5, [(0, 0x100), (2, 0x100)])
        self.assertEqual((r["branch"], r["ret_eax"], r["blocks_freed"]),
                         ("free_all", 0, 0))
        r = cp(0x100, [(1, 0x100)])
        self.assertEqual((r["branch"], r["ret_eax"], r["best_index"]),
                         ("freed_best", 0x104, 0))
        r = cp(0x100, [(1, 0x100), (1, 0x100)])
        self.assertEqual((r["branch"], r["ret_eax"], r["best_index"]),
                         ("freed_best", 0x104, 0))

    def test_findthunks_45b5a4_45b59e(self):
        # slice 724: FindFirstFileA/FindClose thunks 45b5a4/45b59e
        ff = assets.iat_findfirstfilea_45b5a4
        fc = assets.iat_findclose_45b59e
        r = ff(0xFFFFFFFF)
        self.assertEqual((r["iat_slot"], r["import"], r["ret"]),
                         (0x4734D8, "KERNEL32.FindFirstFileA", 0xFFFFFFFF))
        self.assertEqual(r["steps"], ["jmp_iat4734d8_findfirstfilea"])
        r = fc(1)
        self.assertEqual((r["iat_slot"], r["import"], r["ret"]),
                         (0x4734D4, "KERNEL32.FindClose", 1))
        self.assertEqual(r["steps"], ["jmp_iat4734d4_findclose"])
        self.assertEqual(ff(0x1234)["ret"], 0x1234)
        self.assertEqual(ff(0x100000001)["ret"], 1)
        self.assertEqual(fc(0x100000001)["ret"], 1)

    def test_frame4438f0(self):
        # slice 725: frame sequence 4438f0 (453898 gate, buf pack, double 453930)
        fs = assets.frame_seq_4438f0
        r = fs(0x1111, 0x2222, 0xABCD, 0, 0x12345678, 0, 0, 0x9999)
        self.assertEqual((r["branch"], r["ret_eax"], r["buf_cx"],
                          r["buf_ax"]),
                         ("ok_ret0", 0, 0xABCD, 0x5678))
        self.assertEqual(fs(0, 0, 0, 5, 0, 0, 0, 0x7777)["branch"],
                         "fail1_report")
        self.assertEqual(fs(0, 0, 0, 5, 0, 0, 0, 0x7777)["ret_eax"],
                         0x7777)
        self.assertEqual(fs(0, 0, 0, 0, 0, 5, 0, 0x7777)["branch"],
                         "fail2_report")
        self.assertEqual(fs(0, 0, 0, 0, 0, 0, 5, 0x7777)["branch"],
                         "fail3_report")
        self.assertEqual(fs(0, 0, 0, 0, 0, 0, 0, 0)["branch"], "ok_ret0")

    def test_microcluster_44397c(self):
        # slice 726: micro-cluster 44397c (forwarder, word getter, list find)
        fw = assets.frame_fwd_44397c
        gw = assets.get_word4_443989
        lf = assets.list_find_443998
        r = fw(0x12345678, 0xCAFEBABE)
        self.assertEqual((r["branch"], r["ebx_masked"], r["ret_eax"]),
                         ("forwarded", 0x5678, 0xCAFEBABE))
        r = gw(0, 0x1234)
        self.assertEqual((r["branch"], r["ret_eax"]), ("null_ret0", 0))
        r = gw(0xAAAA0000, 0x1234)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("loaded", 0xAAAA1234))
        r = lf(0x1111, 0x22, [(0x1111, 0x22, 0xAAAA0000),
                              (0x1111, 0x33, 0xBBBB0000)])
        self.assertEqual((r["branch"], r["ret_eax"], r["index"]),
                         ("found", 0xAAAA0000, 0))
        r = lf(0x1111, 0x33, [(0x1111, 0x22, 0xAAAA0000),
                              (0x1111, 0x33, 0xBBBB0000)])
        self.assertEqual((r["branch"], r["index"]), ("found", 1))
        r = lf(0x9999, 0x22, [(0x1111, 0x22, 0xAAAA0000)])
        self.assertEqual((r["branch"], r["ret_eax"], r["index"]),
                         ("not_found", 0, None))
        r = lf(0x1111, 0x22, [])
        self.assertEqual(r["branch"], "not_found")

    def test_tagprint_4439dc(self):
        # slice 727: tag printable 4439dc (4 bytes vs table bit3 @45de98)
        tp = assets.tag_printable_4439dc
        r = tp(0x44434241)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("all_printable", 1))
        r = tp(0x4443421F)
        self.assertEqual((r["branch"], r["ret_eax"]), ("byte0_fail", 0))
        r = tp(0x7F434241)
        self.assertEqual(r["branch"], "byte3_fail")
        r = tp(0x00434241)
        self.assertEqual(r["branch"], "byte3_fail")
        r = tp(0x7E7E7E7E)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("all_printable", 1))
        r = tp(0x20202020)
        self.assertEqual(r["branch"], "all_printable")

    def test_sigbool_4439bc_d4(self):
        # slice 728: sig predicate 4439bc + bool normalize 4439d4
        so = assets.segment_sig_ok_4439bc
        bn = assets.bool_norm_4439d4
        r = so(True, True)
        self.assertEqual((r["branch"], r["ret_eax"]), ("sig_ok", 1))
        self.assertEqual(so(False, True)["ret_eax"], 0)
        self.assertEqual(so(True, False)["ret_eax"], 0)
        self.assertEqual(so(False, False)["branch"], "bad_sig")
        self.assertEqual(bn(0)["ret_eax"], 0)
        self.assertEqual(bn(1)["ret_eax"], 1)
        self.assertEqual(bn(0x12345678)["ret_eax"], 0x12340001)
        self.assertEqual(bn(0xFFFF0000)["ret_eax"], 0xFFFF0001)
        self.assertEqual(bn(0x100)["ret_eax"], 1)

    def test_tagstore_443a48(self):
        # slice 729: tag store 443a48 (eax LE bytes + NUL to buf 471518h)
        tb = assets.tag_to_buf_443a48
        r = tb(0x44434241)
        self.assertEqual((r["branch"], r["buf_bytes"], r["ret_eax"]),
                         ("stored", [65, 66, 67, 68, 0], 0x471518))
        r = tb(0x7F7E2100)
        self.assertEqual(r["buf_bytes"], [0, 33, 126, 127, 0])
        r = tb(0)
        self.assertEqual(r["buf_bytes"], [0, 0, 0, 0, 0])

    def test_segwalkers_443a7c_b0(self):
        # slice 730: segment walkers 443a7c (tail walk) + 443ab0 (sig valid)
        tw = assets.segment_tail_walk_443a7c
        lv = assets.segment_list_valid_443ab0
        r = tw(1, 0xAAAA0000, [[1, 2]])
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("lock_busy", 0xAAAA0000))
        r = tw(0, 0xAAAA0000, [])
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("empty_list", 0xAAAA0000))
        r = tw(0, 0xAAAA0000, [[1, 2], [3]])
        self.assertEqual((r["branch"], r["ret_eax"]), ("walked", 0))
        r = tw(0, 0xAAAA0000, [[]])
        self.assertEqual((r["branch"], r["ret_eax"]), ("walked", 0))
        r = lv([])
        self.assertEqual((r["branch"], r["ret_eax"]), ("empty_ok", 1))
        r = lv([(True, True), (True, True)])
        self.assertEqual((r["branch"], r["ret_eax"]), ("all_ok", 1))
        r = lv([(True, True), (True, False)])
        self.assertEqual((r["branch"], r["ret_eax"], r["bad_index"]),
                         ("bad_segment", 0, 1))
        r = lv([(False, True)])
        self.assertEqual((r["branch"], r["bad_index"]),
                         ("bad_segment", 0))

    def test_tagfind_443af1(self):
        # slice 731: tag find copy 443af1 (find "text" tag, copy99, register)
        tf = assets.tag_find_copy_443af1
        r = tf(0, 0xAAAA0000)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("not_found", 0))
        self.assertNotIn("copy99_444b74_seam", r["steps"])
        r = tf(0xBBBB0000, 0xCCCC0000)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["copy_count_arg"]),
                         ("found_copied", 0x47151D, 0x63))
        self.assertEqual(r["steps"],
                         ["outslot_alloc", "find_text_44334c_seam",
                          "copy99_444b74_seam", "register_44358c_seam"])

    def test_ident444a8c(self):
        # slice 732: ident selector 444a8c (mode 0/1/2 static bufs, else 0)
        ip = assets.ident_parse_444a8c
        r = ip(0)
        self.assertEqual((r["branch"], r["ret_eax"], r["fmt_va"]),
                         ("mode0", 0x471638, 0x45CBF0))
        r = ip(1)
        self.assertEqual((r["branch"], r["ret_eax"], r["fmt_va"]),
                         ("mode1", 0x471624, 0x45CC00))
        r = ip(2)
        self.assertEqual((r["branch"], r["ret_eax"], r["fmt_va"]),
                         ("mode2", 0x471610, 0x45CC0C))
        r = ip(3)
        self.assertEqual((r["branch"], r["ret_eax"], r["fmt_va"]),
                         ("bad_mode", 0, None))
        self.assertEqual(ip(0xFFFFFFFF)["branch"], "bad_mode")

    def test_segformat_443b40(self):
        # slice 733: seg list format 443b40 (find-copy, ident args, capacity)
        sf = assets.seg_list_format_443b40
        r = sf(0x100, [])
        self.assertEqual((r["branch"], r["ret_text"], r["appended"]),
                         ("list_end", "", 0))
        r = sf(0x100, [(True, "seg", "AAA", "BBB")])
        self.assertEqual((r["branch"], r["ret_text"], r["appended"]),
                         ("list_end", "seg: AAA BBB, ", 1))
        r = sf(14, [(True, "seg", "AAA", "BBB")])
        self.assertEqual((r["branch"], r["ret_text"], r["appended"]),
                         ("capacity_exit", "", 0))
        r = sf(15, [(True, "seg", "AAA", "BBB")])
        self.assertEqual((r["branch"], r["appended"]),
                         ("list_end", 1))
        r = sf(0x100, [(False, "seg", "AAA", "BBB")])
        self.assertEqual(r["ret_text"], "seg:  , ")
        r = sf(0x100, [(True, "a", "X", "Y"), (True, "b", "P", "Q")])
        self.assertEqual((r["ret_text"], r["appended"]),
                         ("a: X Y, b: P Q, ", 2))

    def test_timer734(self):
        # slice 734: timer init 443c40 + register wraps 443c5c/443c6c
        ti = assets.timer_init_443c40
        wa = assets.reg_wrap_a_443c5c
        wb = assets.reg_wrap_b_443c6c
        r = ti(0xAAAA0000)
        self.assertEqual((r["branch"], r["ret_eax"], r["stored_global"],
                          r["name_va"], r["table_va"]),
                         ("inited", 0, 0xAAAA0000, 0x45CBD0, 0x461E14))
        r = wa(0x1111, 0xBBBB0000, 0xCCCC0000, 0xDDDD0000)
        self.assertEqual((r["branch"], r["ret_eax"], r["core_eax"],
                          r["core_ebx"], r["core_ecx"], r["core_edx"]),
                         ("wrapped", 0xDDDD0000, 0x1111, 0xCCCC0000,
                          0xBBBB0000, 0))
        r = wb(0, 0xBBBB0000, 0xCCCC0000, 0xDDDD0000)
        self.assertEqual((r["core_edx"], r["core_ebx"]),
                         (1, 0xCCCC0000))
        r = wb(0x1234, 0xBBBB0000, 0xCCCC0000, 0xDDDD0000)
        self.assertEqual((r["core_edx"], r["core_eax"]), (0x1234, 0x1234))

    def test_timerreg_443cb8(self):
        # slice 735: timer register core 443cb8 (reporter paths, node fill)
        rc = assets.timer_register_core_443cb8
        r = rc(0x1111, 0, 0x2222, 0x3333, 0, 0x4444, 0x5555, 0xAAAA0000)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("reporter_null_ebx", 0))
        r = rc(0x1111, 0x6666, 0x2222, 0x3333, 1, 0x4444, 0x5555, 0)
        self.assertEqual((r["branch"], r["ret_eax"], r["pool_desc"]),
                         ("reporter_alloc_fail", 0, 0x4715F4))
        r = rc(0x1111, 0x6666, 0x2222, 0x3333, 0, 0x4444, 0x12345678,
               0xAAAA0000)
        self.assertEqual((r["branch"], r["ret_eax"], r["pool_desc"]),
                         ("registered", 0xAAAA0000, 0x4715E0))
        self.assertEqual(r["node_fields"],
                         {0: 0x3333, 4: 0x1111, 8: 0x6666, 0xC: 0x2222,
                          0x10: 0, 0x12: 0x5678, 0x14: 0x4444,
                          0x16: 0xAAAA0000, 0x1A: 0xBAAB})
        r = rc(0x1111, 0x6666, 0x2222, 0x3333, 1, 0x4444, 0x5555,
               0xAAAA0000)
        self.assertEqual((r["pool_desc"], r["node_fields"][0x10]),
                         (0x4715F4, 2))

    def test_nodedispatch_443d84(self):
        # slice 736: timer node dispatch 443d84 (reporter null, unlink pools)
        nd = assets.timer_node_dispatch_443d84
        r = nd(False, 0, 0, 0xAAAA0000, 0xBBBB0000)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("reporter_null", 0xBBBB0000))
        r = nd(True, 2, 0x7777, 0xAAAA0000, 0)
        self.assertEqual((r["branch"], r["ret_eax"], r["word1a_new"],
                          r["pool_desc"], r["unlink_arg"]),
                         ("unlink_f4", 0, 0, 0x4715F4, 0xAAAA0000))
        r = nd(True, 1, 0x7777, 0xAAAA0000, 0)
        self.assertEqual((r["branch"], r["word10_new"], r["ret_eax"]),
                         ("mark_word10_1", 1, 0))
        self.assertNotIn("word1a_new", r)
        r = nd(True, 0, 0, 0xAAAA0000, 0)
        self.assertEqual((r["branch"], r["word1a_new"]), ("unlink_e0", 0))

    def test_keywalk_443de8(self):
        # slice 737: timer key walk 443de8 (word14 key, mark/unlink per list)
        kw = assets.timer_key_walk_443de8
        r = kw(0x1234, 1, [(0x1234, 0xAAAA0000), (0x9999, 0xBBBB0000)],
               [(0x1234, 0xCCCC0000)], 0xDDDD0000)
        self.assertEqual(r["actions"],
                         [("mark", 0xAAAA0000), ("unlink_f4", 0xCCCC0000)])
        self.assertEqual(r["ret_eax"], 0xDDDD0000)
        r = kw(0x1234, 0, [(0x1234, 0xAAAA0000)], [], 0)
        self.assertEqual(r["actions"], [("unlink_e0", 0xAAAA0000)])
        r = kw(0x1234, 0, [], [], 0)
        self.assertEqual((r["branch"], r["actions"]), ("walked", []))
        r = kw(0x1234, 0, [(0x9999, 0xAAAA0000)], [(0x1234, 0xBBBB0000)], 0)
        self.assertEqual(r["actions"], [("unlink_f4", 0xBBBB0000)])
        r = kw(0xAAAA1234, 1, [(0x1234, 0xAAAA0000)], [], 0)
        self.assertEqual(r["actions"], [("mark", 0xAAAA0000)])
        r = kw(0x1234, 1, [(0x1234, 1), (0x1234, 2)], [(0x1234, 3)], 0)
        self.assertEqual(r["actions"],
                         [("mark", 1), ("mark", 2), ("unlink_f4", 3)])
        r = kw(0x1234, 0x10000, [(0x1234, 0xAAAA0000)], [], 0)
        self.assertEqual(r["actions"], [("unlink_e0", 0xAAAA0000)])
        r = kw(0x1234, 0x10001, [(0x1234, 0xAAAA0000)], [], 0)
        self.assertEqual(r["actions"], [("mark", 0xAAAA0000)])

    def test_tickhead_443e70(self):
        # slice 738: timer tick head 443e70 (init flag, cache min, elapsed)
        th = assets.timer_tick_head_443e70
        r = th(1, 0, 0, 0)
        self.assertEqual(r["branch"], "already_inited_seam")
        r = th(0, 0, 100, 50)
        self.assertEqual((r["branch"], r["flag_new"], r["cached_new"],
                          r["elapsed"]),
                         ("zero_elapsed_seam", 1, 50, 0))
        r = th(0, 100, 0, 150)
        self.assertEqual((r["branch"], r["cached_new"], r["elapsed"]),
                         ("elapsed_positive_seam", 100, 50))
        r = th(0, 100, 0, 100)
        self.assertEqual((r["branch"], r["elapsed"]),
                         ("zero_elapsed_seam", 0))
        r = th(0, 0x10, 0, 0xFFFFFFF0)
        self.assertEqual((r["branch"], r["cached_new"], r["elapsed"]),
                         ("elapsed_positive_seam", 0x10, 0xFFFFFFE0))

    def test_expiry739(self):
        # slice 739: timer expiry walk 443ecc (skip/partial/fire/reschedule)
        ew = assets.timer_expiry_walk_443ecc
        r = ew(100, 7, [(7, 0, 50, 10, 1, 0, 1)])
        self.assertEqual(r["results"], [("skip_global", 50, 0)])
        r = ew(100, 7, [(9, 1, 50, 10, 1, 0, 1)])
        self.assertEqual(r["results"], [("skip_word10", 50, 0)])
        r = ew(100, 7, [(9, 0, 150, 10, 1, 0, 1)])
        self.assertEqual(r["results"], [("partial", 50, 0)])
        r = ew(100, 7, [(9, 0, 30, 0, 0, 0, 1)])
        self.assertEqual(r["results"], [("fired_mark1", 30, 1)])
        r = ew(100, 7, [(9, 0, 30, 10, 1, 1, 1)])
        self.assertEqual(r["results"], [("fired_once_done", 30, 1)])
        r = ew(250, 7, [(9, 0, 30, 100, 5, 0, 1)])
        self.assertEqual((r["branch"], r["results"]),
                         ("walk_end", [("fired_rescheduled", 80, 3)]))
        r = ew(250, 7, [(9, 0, 30, 100, 0, 0, 1)])
        self.assertEqual(r["results"], [("fired_rescheduled", 0, 1)])
        r = ew(100, 7, [(9, 0, 30, 10, 1, 0, 0), (9, 0, 30, 10, 1, 0, 1)])
        self.assertEqual((r["branch"], len(r["results"])),
                         ("phase2_exit", 1))
        r = ew(100, 7, [(9, 0, 30, 0, 0, 0, 0), (9, 0, 30, 10, 1, 0, 1)])
        self.assertEqual((r["branch"], r["results"]),
                         ("phase2_exit", [("fired_mark1_lock_exit", 30, 1)]))
        r = ew(30, 7, [(9, 0, 30, 10, 1, 0, 1)])
        self.assertEqual(r["results"], [("fired_rescheduled", 10, 1)])

    def test_phase2_740(self):
        # slice 740: timer phase2 cleanup 443f7e (unlink marked, zero fc, tail)
        p2 = assets.timer_phase2_443f7e
        r = p2("zero", [], [], 0x1234, 0)
        self.assertEqual((r["branch"], r["ret_eax"], r["cached_new"],
                          r["flag_new"]),
                         ("zero_tail", 0x1234, 0x1234, 0))
        r = p2("phase2", [(1, 0xAAAA0000), (0, 0xBBBB0000),
                          (1, 0xCCCC0000)], [(0, 1), (5, 2)], 0x99, 0x7777)
        self.assertEqual((r["branch"], r["ret_eax"], r["cached_new"],
                          r["flag_new"], r["fc_zeroed"]),
                         ("phase2_done", 0x7777, 0x99, 0, 2))
        self.assertEqual(r["unlinked"], [0xAAAA0000, 0xCCCC0000])
        r = p2("phase2", [], [], 0x42, 0)
        self.assertEqual((r["branch"], r["unlinked"], r["fc_zeroed"]),
                         ("phase2_done", [], 0))

    def test_busywait_741(self):
        # slice 741: busy waits 443fec (tick-pumping) + 444018 (plain)
        bw = assets.busy_wait_443fec
        bp = assets.busy_wait_plain_444018
        r = bw(0, [100])
        self.assertEqual((r["branch"], r["ret_eax"], r["calls_used"]),
                         ("exit_initial", 100, 1))
        r = bw(50, [100, 120, 160])
        self.assertEqual((r["branch"], r["ret_eax"], r["calls_used"],
                          r["deadline"]),
                         ("exit_deadline", 160, 3, 150))
        self.assertIn("tick_process_443e70_seam", r["steps"])
        r = bp(50, [100, 120, 160])
        self.assertEqual((r["branch"], r["ret_eax"], r["calls_used"]),
                         ("exit_deadline", 160, 3))
        self.assertNotIn("tick_process_443e70_seam", r["steps"])
        r = bw(50, [100, 50, 999])
        self.assertEqual((r["branch"], r["ret_eax"], r["calls_used"]),
                         ("exit_remaining", 50, 2))
        r = bw(0x20, [0xFFFFFFF0, 0x10])
        self.assertEqual((r["branch"], r["ret_eax"], r["deadline"]),
                         ("exit_deadline", 0x10, 0x10))

    def test_adjinit742(self):
        # slice 742: remaining adjust 444040 + tick init 444070
        ra = assets.remaining_adjust_444040
        ti = assets.tick_init_444070
        r = ra(1000, 100, 250)
        self.assertEqual((r["branch"], r["ret_eax"]), ("adjusted", 850))
        r = ra(100, 1000, 250)
        self.assertEqual(r["ret_eax"], 850)
        r = ti(0, 0xAAAA0000)
        self.assertEqual((r["branch"], r["ret_eax"], r["stored_start"]),
                         ("inited", 0xAAAA0000, 0xAAAA0000))
        r = ti(1, 0xAAAA0000)
        self.assertEqual((r["branch"], r["ret_eax"]), ("already", None))
        r = ti(0x10000, 0xBBBB0000)
        self.assertEqual(r["branch"], "inited")

    def test_reset743(self):
        # slice 743: timer reset 444090 + set-global 4440c4
        tr = assets.timer_reset_444090
        sg = assets.timer_set_global_4440c4
        r = tr(0, 0xAAAA0000, 100, 1000, 0)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("not_inited", 0xAAAA0000))
        r = tr(1, 0xAAAA0000, 100, 1000, 1150)
        self.assertEqual((r["branch"], r["ret_eax"], r["cache_new"],
                          r["init_word_new"]),
                         ("reset_done", 1050, 2050, 0))
        r = sg(0, 0xFFFFFFFF, 0x12345678, 0xBBBB0000)
        self.assertEqual((r["branch"], r["ret_eax"], r["global_new"],
                          r["stored_4715d4"]),
                         ("set_done", 0xBBBB0000, 0x5678, 0xBBBB0000))
        r = sg(0, 5, 0x1234, 0xBBBB0000)
        self.assertEqual(r["branch"], "already_set")
        r = sg(1, 0xFFFFFFFF, 0x1234, 0xBBBB0000)
        self.assertEqual((r["branch"], r["ret_eax"]), ("inited_skip", None))

    def test_unset744(self):
        # slice 744: unset-global 4440ec + word471608 set/get 444120/444128
        ug = assets.timer_unset_global_4440ec
        ws = assets.word471608_set_444120
        wg = assets.word471608_get_444128
        r = ug(0xFFFFFFFF, 0xAAAA0000, 100, 1000, 0)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("already_unset", 0xAAAA0000))
        r = ug(5, 0xAAAA0000, 100, 1000, 1150)
        self.assertEqual((r["branch"], r["ret_eax"], r["cache_new"],
                          r["global_new"]),
                         ("unset_done", 1050, 2050, 0xFFFFFFFF))
        r = ws(0x12345678)
        self.assertEqual((r["branch"], r["ret_eax"], r["stored_word"]),
                         ("stored", 0x12345678, 0x5678))
        r = wg(0xAAAA0000, 0x1234)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("loaded", 0xAAAA1234))

    def test_wordpushpop745(self):
        # slice 745: word push/pop 444138/44417c (cursor bounds, reporter)
        wp = assets.word_push_444138
        wo = assets.word_pop_44417c
        r = wp(0xAAAA2222, 0x4715C0, 0x1111, 0)
        self.assertEqual((r["branch"], r["ret_eax"], r["cursor_new"],
                          r["slot_old_value"], r["cur_new"]),
                         ("pushed", 0xAAAA2222, 0x4715C2, 0x1111, 0x2222))
        r = wp(0xAAAA2222, 0x4715D0, 0x1111, 0xBBBB0000)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("overflow_reporter", 0xBBBB0000))
        r = wp(0xAAAA2222, 0x4715CE, 0x1111, 0)
        self.assertEqual((r["branch"], r["cursor_new"]),
                         ("pushed", 0x4715D0))
        r = wo(0xAAAA0000, 0x471592, 0xBEEF, 0)
        self.assertEqual((r["branch"], r["ret_eax"], r["cursor_new"],
                          r["cur_new"]),
                         ("popped", 0xAAAABEEF, 0x471590, 0xBEEF))
        r = wo(0xAAAA0000, 0x471590, 0xBEEF, 0xCCCC0000)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("underflow_reporter", 0xCCCC0000))

    def test_fmtclassify746(self):
        # slice 746: fmt classify ladder 4441d5 (tree, class arms, ret1/3, consume)
        fc = assets.fmt_classify_4441d5
        tab = [0] * 256
        tab[ord("a") + 1] = 0xFF
        tab[ord("0") + 1] = 0x10
        r = fc(ord("X"), ord("a"), 0, tab)
        self.assertEqual((r["branch"], r["arm"], r["mask_value"]),
                         ("consume", "444292", 0xE0))
        r = fc(ord("X"), ord("0"), 0, tab)
        self.assertEqual((r["branch"], r["ret_eax"]), ("ret1", 1))
        r = fc(ord("Q"), ord("a"), 0, tab)
        self.assertEqual((r["branch"], r["ret_eax"]), ("ret3", 3))
        r = fc(0x40, 0x40, 0x40, tab)
        self.assertEqual((r["branch"], r["arm"]), ("consume", "44436d"))
        r = fc(0x40, 0x61, 0x40, tab)
        self.assertEqual((r["branch"], r["ret_eax"]), ("ret1", 1))
        r = fc(0x7A, 0, 0, tab)
        self.assertEqual((r["branch"], r["arm"]), ("consume", "444392"))
        r = fc(ord("h"), ord("a"), 0, tab)
        self.assertEqual((r["branch"], r["arm"], r["mask_value"]),
                         ("consume", "4442dd", 0x10))
        r = fc(ord("9"), ord("a"), 0, tab)
        self.assertEqual((r["branch"], r["arm"], r["mask_value"]),
                         ("consume", "4442c4", 0x20))

    def test_pairwalk747(self):
        # slice 747: fmt pair walk 4441c2 (classify loop, consume, endcheck)
        pw = assets.fmt_pair_walk_4441c2
        tab = [0] * 256
        tab[ord("a") + 1] = 0xFF
        tab[ord("X") + 1] = 0xFF
        r = pw(b"aa\x00", b"XX\x00", tab)
        self.assertEqual((r["branch"], r["ret_eax"], r["iterations"]),
                         ("match0", 0, 2))
        r = pw(b"\x00", b"\x00", tab)
        self.assertEqual((r["branch"], r["ret_eax"]), ("match0", 0))
        r = pw(b"a\x00", b"\x00", tab)
        self.assertEqual((r["branch"], r["ret_eax"]), ("mismatch2", 2))
        r = pw(b"a\x00", b"Q\x00", tab)
        self.assertEqual((r["branch"], r["ret_eax"]), ("ret3", 3))
        r = pw(b"a\x00", b"X\x00", tab)
        self.assertEqual((r["branch"], r["ret_eax"]), ("match0", 0))
        r = pw(b"aa\x00", b"X\x00", tab)
        self.assertEqual((r["branch"], r["ret_eax"]), ("mismatch2", 2))
        ztab = [0] * 256
        r = pw(b"a\x00", b"X\x00", ztab)
        self.assertEqual((r["branch"], r["ret_eax"], r["iterations"]),
                         ("ret1", 1, 0))
        r = pw(b"ab\x00", b"XX\x00", tab)
        self.assertEqual((r["branch"], r["ret_eax"], r["iterations"]),
                         ("ret1", 1, 1))
        r = pw(b"a\x00", b"@@\x00", tab)
        self.assertEqual((r["branch"], r["ret_eax"]), ("ret1", 1))

    def test_vshead748(self):
        # slice 748: vsprintf head 4443d0 (null args, empty first byte, loop seam)
        vh = assets.vsprintf_head_4443d0
        r = vh(False, True, 65, 66, 0)
        self.assertEqual((r["branch"], r["ret_eax"]), ("null_arg", 0))
        r = vh(True, False, 65, 66, 0)
        self.assertEqual((r["branch"], r["ret_eax"]), ("null_arg", 0))
        r = vh(True, True, 0, 66, 0)
        self.assertEqual((r["branch"], r["ret_eax"]), ("empty_first", 0))
        r = vh(True, True, 65, 0, 7)
        self.assertEqual((r["branch"], r["ret_eax"]), ("empty_first", 7))
        r = vh(True, True, 65, 66, 42)
        self.assertEqual((r["branch"], r["ret_eax"]), ("loop_seam", 42))

    def test_vsdispatch749(self):
        # slice 749: vsprintf dispatch 44444c + literal run 444426
        vd = assets.vsprintf_dispatch_44444c
        vl = assets.vsprintf_literal_444426
        self.assertEqual(vd(0x53)["branch"], "string_handler")
        self.assertEqual(vd(0x73)["branch"], "string_handler")
        self.assertEqual(vd(0x64)["branch"], "dword_handler")
        self.assertEqual(vd(0x44)["branch"], "dword_handler")
        self.assertEqual(vd(0x41)["branch"], "reload_loop")
        r = vl(b"hello\x00", b"xxxxx", ord("x"))
        self.assertEqual((r["tmp"], r["buf_index"], r["fmt_index"],
                          r["exit_reason"]),
                         (b"hello", 5, 5, "buf_exhausted"))
        r = vl(b"hi\x00", b"xy", ord("x"))
        self.assertEqual((r["tmp"], r["exit_reason"]),
                         (b"h", "fmt_mismatch"))
        r = vl(b"\x00", b"x", ord("x"))
        self.assertEqual((r["tmp"], r["exit_reason"]),
                         (b"", "buf0_empty"))

    def test_atoi750(self):
        # slice 750: atoi core 4523db (space skip, sign, digit accumulate)
        at = assets.atoi_4523db
        tab = [0] * 256
        tab[ord(" ") + 1] = 2
        for ch in "0123456789":
            tab[ord(ch) + 1] = 0x20
        self.assertEqual((at(b"123", tab)["ret_eax"],
                          at(b"123", tab)["index"]), (123, 3))
        r = at(b"  -45x", tab)
        self.assertEqual((r["ret_eax"], r["index"]), (0xFFFFFFD3, 5))
        self.assertEqual(at(b"+7", tab)["ret_eax"], 7)
        self.assertEqual(at(b"abc", tab)["ret_eax"], 0)
        self.assertEqual(at(b"9999999999", tab)["ret_eax"], 1410065407)
        self.assertEqual(at(b"-", tab)["ret_eax"], 0)
        self.assertEqual(at(b"2147483648", tab)["ret_eax"], 0x80000000)

    def test_vshandlers751(self):
        # slice 751: vsprintf handlers 444476/4444a9 + reload 4444c7
        sh = assets.vsprintf_string_handler_444476
        dh = assets.vsprintf_dword_handler_4444a9
        rl = assets.vsprintf_reload_4444c7
        nul = bytes([0])
        r = sh(b"hi" + nul + b"junk", 0)
        self.assertEqual((r["out"], r["copied"], r["ret_count"],
                          r["vararg_advance"], r["branch"]),
                         (b"hi" + nul, 3, 1, 4, "reload"))
        r = sh(nul, 5)
        self.assertEqual((r["out"], r["copied"], r["ret_count"]),
                         (nul, 1, 6))
        r = sh(b"abc", 0xFFFFFFFF)
        self.assertEqual((r["out"], r["copied"], r["ret_count"]),
                         (b"abc" + nul, 4, 0))
        tab = [0] * 256
        tab[ord(" ") + 1] = 2
        for ch in "0123456789":
            tab[ord(ch) + 1] = 0x20
        r = dh(b"-45" + nul, tab, 2)
        self.assertEqual((r["stored_dword"], r["atoi_index"],
                          r["ret_count"], r["branch"]),
                         (0xFFFFFFD3, 3, 3, "reload"))
        r = dh(b"123", tab, 0)
        self.assertEqual((r["stored_dword"], r["ret_count"]), (123, 1))
        r = rl(0, 65, 3)
        self.assertEqual((r["branch"], r["ret_eax"]), ("countret", 3))
        r = rl(120, 0, 3)
        self.assertEqual((r["branch"], r["ret_eax"]), ("countret", 3))
        r = rl(120, 97, 3)
        self.assertEqual((r["branch"], r["ret_eax"]), ("loop_head", None))

    def test_ringslot752(self):
        # slice 752: ring slot store 444d1c (counter ring, sanitize 4)
        rs = assets.ring_slot_store_444d1c
        nul = bytes([0])
        r = rs(0, b"ABCD")
        self.assertEqual((r["branch"], r["stored_counter"],
                          r["slot_va"], r["slot_bytes"], r["ret_eax"]),
                         ("kept", 1, 0x47165B, b"ABCD" + nul, 0x47165B))
        r = rs(3, b"WXYZ")
        self.assertEqual((r["branch"], r["stored_counter"],
                          r["slot_va"], r["slot_bytes"]),
                         ("reset", 0, 0x471656, b"WXYZ" + nul))
        r = rs(2, bytes([0x41, 0x01, 0x7B, 0x7A]))
        self.assertEqual((r["branch"], r["index"], r["slot_va"],
                          r["slot_bytes"]),
                         ("kept", 3, 0x471665, b"A..z" + nul))
        r = rs(0xFFFFFFFF, bytes([0x20, 0x1F, 0x7A, 0x7B]))
        self.assertEqual((r["branch"], r["stored_counter"],
                          r["slot_va"], r["slot_bytes"]),
                         ("kept", 0, 0x471656, b" .z." + nul))

    def test_dwordfind753(self):
        # slice 753: dword find 444d9c + path head bool 444db4
        fd = assets.dword_list_find_444d9c
        ph = assets.path_head_bool_444db4
        r = fd([10, 20, 30], 20, 0x5000)
        self.assertEqual((r["branch"], r["ret_eax"], r["index"]),
                         ("found", 0x5004, 1))
        r = fd([10, 20, 30], 30, 0x5000)
        self.assertEqual((r["branch"], r["ret_eax"], r["index"]),
                         ("found", 0x5008, 2))
        r = fd([10, 20, 30], 99, 0x5000)
        self.assertEqual((r["branch"], r["ret_eax"], r["index"]),
                         ("not_found", 0, None))
        r = fd([0, 20], 20, 0x5000)
        self.assertEqual((r["branch"], r["ret_eax"]), ("not_found", 0))
        r = fd([7], 7, 0x5000)
        self.assertEqual((r["branch"], r["ret_eax"], r["index"]),
                         ("found", 0x5000, 0))
        r = ph(0xFFFFFFFF)
        self.assertEqual((r["branch"], r["ret_eax"]), ("bool0", 0xFFFF0000))
        r = ph(0x12345678)
        self.assertEqual((r["branch"], r["ret_eax"]), ("bool1", 0x12340001))

    def test_dualopen754(self):
        # slice 754: dual-open head 444dcc (path gate, rb/wb fopen gates)
        dh = assets.dual_open_head_444dcc
        r = dh(0xFFFFFFFF, 0x11223344, 0xAAAA0001, 0xBBBB0002)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["saved_field104c"], r["read_handle"]),
                         ("path_fail", 0, None, None))
        r = dh(0x1234, 0x11223344, 0, 0xBBBB0002)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["saved_field104c"], r["read_handle"],
                          r["write_handle"]),
                         ("rb_null", 0, 0x11223344, 0, None))
        r = dh(0x1234, 0x11223344, 0xAAAA0001, 0)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["read_handle"], r["write_handle"]),
                         ("wb_null", 0, 0xAAAA0001, 0))
        r = dh(0x1234, 0x11223344, 0xAAAA0001, 0xBBBB0002)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["saved_field104c"], r["read_handle"],
                          r["write_handle"]),
                         ("body", None, 0x11223344,
                          0xAAAA0001, 0xBBBB0002))
        r = dh(0xFFFFFFFE, 0x11223344, 0xAAAA0001, 0xBBBB0002)
        self.assertEqual(r["branch"], "body")

    def test_dualbody755(self):
        # slice 755: dual-open body head 444e5d (read0 ret1, write mismatch, percent)
        bh = assets.dual_open_body_head_444e5d
        r = bh(0, 0x5555, 0x77)
        self.assertEqual((r["branch"], r["ret_eax"], r["pct_prev"],
                          r["error_arg"]),
                         ("done_ret1", 1, 0, None))
        r = bh(0x1000, 0x800, 0x77)
        self.assertEqual((r["branch"], r["ret_eax"], r["error_arg"]),
                         ("write_mismatch", 0, 0x77))
        r = bh(0x1000, 0x1000, 0x77)
        self.assertEqual((r["branch"], r["ret_eax"], r["error_arg"]),
                         ("percent", None, None))
        r = bh(1, 0, 0x77)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("write_mismatch", 0))

    def test_dualpct756(self):
        # slice 756: dual-open percent 444eca (div pct, callback gate)
        pc = assets.dual_open_percent_444eca
        r = pc(0, 0x1000, 0x10000, 0, True)
        self.assertEqual((r["branch"], r["total_new"], r["quotient"],
                          r["pct_stored"], r["callback_called"],
                          r["callback_arg"]),
                         ("loop_callback", 0x1000, 6, 6, True, 6))
        r = pc(0, 0x1000, 0x10000, 6, True)
        self.assertEqual((r["branch"], r["pct_stored"],
                          r["callback_called"]),
                         ("loop_unchanged", 6, False))
        r = pc(0, 0x1000, 0x10000, 0, False)
        self.assertEqual((r["branch"], r["quotient"], r["pct_stored"],
                          r["callback_called"]),
                         ("loop_null_callback", 6, 0, False))
        r = pc(5, 7, 0, 3, True)
        self.assertEqual((r["branch"], r["total_new"], r["quotient"],
                          r["pct_stored"]),
                         ("divzero_seam", 12, None, 3))
        r = pc(0xFFFFFFFF, 1, 0x10000, 0, True)
        self.assertEqual((r["branch"], r["total_new"], r["quotient"]),
                         ("loop_unchanged", 0, 0))
        r = pc(30000000, 0, 0x10000, 0, True)
        self.assertEqual((r["branch"], r["quotient"], r["pct_stored"]),
                         ("loop_callback", 45776, 45776))

    def test_diskfree757(self):
        # slice 757: disk free product 444f28 (GetDiskFreeSpaceA slots, imul chain)
        dp = assets.disk_free_product_444f28
        r = dp(8, 512, 0x1000, 0x9999, 1)
        self.assertEqual((r["ret_eax"], r["branch"]), (0x1000000, "product"))
        r = dp(2, 4, 0xFFFFFFFF, 0, 0)
        self.assertEqual(r["ret_eax"], 0xFFFFFFF8)
        r = dp(1, 1, 1, 1, 0xFFFFFFFF)
        self.assertEqual((r["ret_eax"], r["callee_result_ignored"]),
                         (1, 0xFFFFFFFF))
        r = dp(8, 512, 0x1000, 0x9999, 0)
        self.assertEqual(r["ret_eax"], 0x1000000)

    def test_spriteinit758(self):
        # slice 758: sprite thread init 444f68 (cb defaults, stores)
        si = assets.sprite_thread_init_444f68
        r = si(0x1111, 0x2222, 0x3333)
        self.assertEqual((r["ret_eax"], r["stored_47166c"],
                          r["stored_471684"], r["ecx_default_taken"],
                          r["stored_471688"], r["ebx_default_taken"]),
                         (0, 0x3333, 0x1111, False, 0x2222, False))
        r = si(0, 0, 0x3333)
        self.assertEqual((r["stored_471684"], r["ecx_default_taken"],
                          r["stored_471688"], r["ebx_default_taken"]),
                         (0x444F60, True, 0x444F64, True))
        r = si(0x1111, 0, 0x3333)
        self.assertEqual((r["stored_471684"], r["stored_471688"],
                          r["ebx_default_taken"]),
                         (0x1111, 0x444F64, True))

    def test_spriterun759(self):
        # slice 759: sprite list run gate 444fb4 (ax==0 runs callback iterate)
        sr = assets.sprite_list_run_444fb4
        r = sr(1, 0x7777)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["callback_called"]),
                         ("skipped_empty", 1, False))
        r = sr(0, 0x7777)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["callback_called"]),
                         ("ran_callback", 0x7777, True))
        r = sr(0x00010000, 0x7777)
        self.assertEqual((r["branch"], r["callback_called"]),
                         ("ran_callback", True))
        r = sr(0xFFFF0001, 0x7777)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["callback_called"]),
                         ("skipped_empty", 0xFFFF0001, False))

    def test_spriteobj760(self):
        # slice 760: sprite obj head 444fd8 (arg1 default, init gate, reporter)
        sh = assets.sprite_obj_head_444fd8
        r = sh(0xAAAA, 0x5555, 0x12345678, 0x9ABCDEF0, 0, 0x777)
        self.assertEqual((r["branch"], r["ret_eax"], r["stored_arg1"],
                          r["arg1_default_taken"], r["sar_pre2"]),
                         ("body_kept", None, 0x5555, False, None))
        r = sh(0, 0, 0xFFFF0000, 0x00020000, 0x1234, 0x777)
        self.assertEqual((r["branch"], r["stored_arg1"],
                          r["arg1_default_taken"], r["sar_pre2"],
                          r["sar_pre4"], r["reporter_handle"]),
                         ("body_init", 0x461EC0, True, -1, 2, None))
        r = sh(0, 0x5555, 0x12345678, 0x9ABCDEF0, 0, 0x777)
        self.assertEqual((r["branch"], r["ret_eax"], r["stored_arg1"],
                          r["sar_pre2"], r["sar_pre4"],
                          r["reporter_handle"]),
                         ("null_reporter", 0, 0x5555, 4660, -25924, 0x777))

    def test_spritebody761(self):
        # slice 761: sprite obj body 445040 (create/link calls, stack args)
        sb = assets.sprite_obj_body_445040
        kw = dict(arg1=0xA1, arg2=0xABCDEF01, arg3=0xA3, arg4=0xA4,
                  arg5=0xA5, arg6=0x12345678, entry_ebx=0xEB,
                  entry_ecx=0xEC, entry_edx=0xED, ebp_val=0xEE)
        r = sb(**kw, create_result=0, link_result=0x5555,
               cb_ecx_after=0x777)
        self.assertEqual((r["branch"], r["ret_eax"], r["v1"],
                          r["ecx_word_arg2"],
                          r["create_stack_arg1_entry_ecx"],
                          r["create_stack_arg2_arg5"],
                          r["create_stack_arg3_v1"],
                          r["create_reg_eax_entry_edx"]),
                         ("create_null", 0, 0x5678, 0xEF01,
                          0xEC, 0xA5, 0x5678, 0xED))
        r = sb(**kw, create_result=0xAAAA0001, link_result=0,
               cb_ecx_after=0x777)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["link_stack_arg1_arg1"],
                          r["link_stack_arg2_arg3"],
                          r["link_stack_arg3_arg4"],
                          r["link_reg_ecx_entry_ebx"],
                          r["link_reg_edx_ebp"],
                          r["link_reg_ebx_entry_edx"]),
                         ("link_null", 0xAAAA0001, 0xA1, 0xA3, 0xA4,
                          0xEB, 0xEE, 0xED))
        r = sb(**kw, create_result=0xAAAA0001, link_result=0x5555,
               cb_ecx_after=0x777)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("done_cb", 0x777))
        r = sb(**kw, create_result=0xAAAA0001, link_result=0x5555,
               cb_ecx_after=0)
        self.assertEqual(r["ret_eax"], 0)

    def test_spritecreate762(self):
        # slice 762: sprite create head 4450ac (alloc gate, stores)
        ch = assets.sprite_create_head_4450ac
        r = ch(0, 0x8000, 0x1111, 0x2222, 6, 0x20010, 6, 0x3333, 0x777)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["reporter_handle"], r["obj_ptr"]),
                         ("alloc_fail", 0, 0x777, None))
        r = ch(0x9000, 0x8000, 0x1111, 0x2222, 6, 0x20010, 6,
               0x3333, 0x777)
        self.assertEqual((r["branch"], r["backlink64"], r["store1a"],
                          r["store16"], r["store14"], r["store18"],
                          r["store34"], r["magic_f4"], r["store48"]),
                         ("body_seam", 0x9000, 0x2222, 0x10, 0xA, 6,
                          0x1111, 0x78AE, 1))
        r = ch(0x9000, 0x8000, 0, 0, 0, 0xABCD1234, 0x99,
               0x3333, 0x777)
        self.assertEqual((r["store1a"], r["store16"], r["store14"],
                          r["store18"], r["store34"], r["store48"]),
                         (0x3333, 0, 0x1234, 0, 0x445234, 0))

    def test_spritecreatetail763(self):
        # slice 763: sprite create tail 445156 (link gate, tail calls)
        ct = assets.sprite_create_tail_445156
        r = ct(0xEE, 0x12345678, 0x8000, 0x9ABCDEF0, 0x8001, 4, 0x5555)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["ebx_arg_masked"], r["sar_ebx"]),
                         ("link_fail", 0, 0x5678, None))
        r = ct(0xEE, 0x12345678, 0x8000, 0x9ABCDEF0, 0x8001, 4, 0)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["sar_ebx"], r["movsx_edx"],
                          r["second_call_taken"]),
                         ("done_flag4", 0x8000, -25924, -32767, False))
        r = ct(0, 0x12345678, 0x8000, 0x9ABCDEF0, 0x8001, 0, 0x5555)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["ebx_arg_masked"], r["second_call_taken"]),
                         ("done_noflag", 0x8000, None, True))

    def test_spriteupd764(self):
        # slice 764: sprite obj update head 4451a0 (flag20 gate, pack words)
        uh = assets.sprite_obj_update_head_4451a0
        r = uh(0x8000, 0x10, 0x00020000, 0xFFFF0000, 0x5555)
        self.assertEqual((r["branch"], r["ret_eax"], r["pack_words"]),
                         ("flag_clear", 0x8000, None))
        r = uh(0x8000, 0x20, 0x00020000, 0xFFFF0000, 0)
        self.assertEqual((r["branch"], r["ret_eax"], r["pack_words"]),
                         ("loop_first_init", None, [0, 0, 0xFFFF, 2]))
        r = uh(0x8000, 0x20, 0x00020000, 0xFFFF0000, 0x5555)
        self.assertEqual((r["branch"], r["pack_words"]),
                         ("loop_first_compare", [0, 0, 0xFFFF, 2]))
        r = uh(0x8000, 0xFF, 0x9ABCDEF0, 0x12345678, 0)
        self.assertEqual(r["pack_words"], [0, 0, 0x1234, 0x9ABC])

    def test_spriteupdloop765(self):
        # slice 765: sprite obj update loop 4451d6 (2 slots, cmp clear/init)
        ul = assets.sprite_obj_update_loop_4451d6
        r = ul([(0, 0, 0, 0x1111, 0x9999),
                (0x2222, 5, 9, 0x3333, 0x4444)], 10, 20)
        self.assertEqual((r["actions"], r["final_slots"],
                          r["word_c_zeroed"], r["ret_eax"]),
                         (["init", "clear_init"], [0x1111, 0x3333],
                          [True, True], 0x3333))
        r = ul([(0x2222, 15, 25, 0x3333, 0x4444),
                (0x5555, 30, 30, 0x6666, 0x7777)], 10, 20)
        self.assertEqual((r["actions"], r["final_slots"],
                          r["word_c_zeroed"], r["ret_eax"]),
                         (["keep", "keep"], [0x2222, 0x5555],
                          [False, False], 0x7777))
        r = ul([(0x2222, 0xFFFF, 0, 0x3333, 0x4444)], 0, 0)
        self.assertEqual((r["actions"], r["ret_eax"]),
                         (["clear_init"], 0x3333))
        r = ul([(0x2222, 15, 19, 0x3333, 0x4444)], 10, 20)
        self.assertEqual(r["actions"], ["clear_init"])

    def test_spritefind766(self):
        # slice 766: node-defaults wrap 445234 + sprite find head 445244
        nd = assets.sprite_node_defaults_445234
        fh = assets.sprite_find_head_445244
        r = nd(0x5555, 0x777)
        self.assertEqual((r["ret_eax"], r["pushed_stack_arg"],
                          r["ebx_loaded_global"], r["branch"]),
                         (0x5555, 1, 0x777, "done"))
        r = fh(0xAAAA, 0xBBBB, 0xCCCC, 0x12345678, 0,
               0x9ABCDEF0, 0x8001, 0x12345678, 0x7FFF)
        self.assertEqual((r["branch"], r["ret_eax"], r["bx_key"],
                          r["edx_magic"], r["pack_words"]),
                         ("find_null", 0, 0x5678, 0x74727073, None))
        r = fh(0xAAAA, 0xBBBB, 0xCCCC, 0x12345678, 0x9999,
               0x9ABCDEF0, 0x8001, 0x12345678, 0x7FFF)
        self.assertEqual((r["branch"], r["pack_words"]),
                         ("pack_edi", [0x8001, 0x9ABC, 1, 1]))
        r = fh(0xAAAA, 0, 0xCCCC, 0x12345678, 0x9999,
               0x9ABCDEF0, 0x8001, 0x12345678, 0x7FFF)
        self.assertEqual((r["branch"], r["pack_words"],
                          r["stored_ebp_entry_ecx"]),
                         ("pack_buf8", [0x7FFF, 0x1234, 1, 1], 0xCCCC))

    def test_spritefindtail767(self):
        # slice 767: sprite find tail 4452aa (create call args, cleanup)
        ft = assets.sprite_find_tail_4452aa
        r = ft(0x00AB1234, 0xA1, 0x5678, 0xEC, 0x9ABC, 0xED,
               0x8000, 0x9999)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["create_stack_arg1_entry_ecx"],
                          r["create_stack_arg2_caller_arg1"],
                          r["create_stack_arg3_word8"],
                          r["create_reg_ecx_word4"],
                          r["create_reg_ebx_word6"],
                          r["create_reg_edx_entry_eax"],
                          r["create_reg_eax_is_packbuf"],
                          r["cleanup_arg_eax_find_stored"],
                          r["cleanup_arg_edx_create"]),
                         ("done", 0x8000, 0xEC, 0xA1, 0x1234,
                          0x5678, 0x9ABC, 0xED, True, 0x9999, 0x8000))
        r = ft(0xFFFF, 0, 0xFFFF0000, 0, 0x8001, 0, 0, 0x777)
        self.assertEqual((r["ret_eax"], r["create_stack_arg3_word8"],
                          r["create_reg_ecx_word4"],
                          r["create_reg_ebx_word6"]),
                         (0, 0xFFFF, 0, 0x8001))

    def test_spritecb768(self):
        # slice 768: sprite callback head 4452fc (cancel/free gates)
        cb = assets.sprite_callback_head_4452fc
        r = cb(0, 0, 0, 0, 0, 0x7777)
        self.assertEqual((r["ret_eax"], r["cancelled60"],
                          r["word1e_set"], r["cleared7e"],
                          r["free4411c4_calls"]),
                         (0x7777, False, False, False, 0))
        r = cb(0x1111, 0x20, 0x2222, 0x3333, 0, 0x7777)
        self.assertEqual((r["cancelled60"], r["word1e_set"],
                          r["cleared7e"], r["free4411c4_calls"]),
                         (True, True, True, 2))
        r = cb(0, 0, 0x2222, 0, 0x4444, 0x7777)
        self.assertEqual((r["cleared7e"], r["free4411c4_calls"]),
                         (False, 1))
        r = cb(0, 0x20, 0, 0x3333, 0x4444, 0x7777)
        self.assertEqual((r["cleared7e"], r["free4411c4_calls"]),
                         (False, 2))

    def test_spriteinitwrap769(self):
        # slice 769: sprite init wrappers 445374 (swap) + 445384 (fieldaa+0e)
        sw = assets.sprite_init_swap_445374
        fa = assets.sprite_init_fieldaa_445384
        r = sw(0x1111, 0x2222, 0x3333)
        self.assertEqual((r["ret_eax"], r["call_eax"], r["call_edx"]),
                         (0x3333, 0x2222, 0x1111))
        r = fa(0xAAAA, 0xBBBB, 0x100, 0x3333)
        self.assertEqual((r["ret_eax"], r["call_eax"], r["call_edx"],
                          r["obj_ebx"]),
                         (0x3333, 0xBBBB, 0x10E, 0xAAAA))
        r = fa(0xAAAA, 0xBBBB, 0xFFFFFFF5, 0x3333)
        self.assertEqual(r["call_edx"], 3)

    def test_spriteupdhead770(self):
        # slice 770: sprite list update head 44539c (head gate, node18 bits)
        lh = assets.sprite_list_update_head_44539c
        r = lh(0x1111, 0x2222, 0, 0x9000, 0x05)
        self.assertEqual((r["branch"], r["ret_eax"], r["node_ptr"]),
                         ("tail2_seam", None, None))
        r = lh(0x1111, 0x2222, 0x8000, 0x9000, 0x01)
        self.assertEqual((r["branch"], r["node_ptr"],
                          r["alt_call_taken"]),
                         ("main_seam", 0x9000, False))
        r = lh(0x1111, 0x2222, 0x8000, 0x9000, 0x04)
        self.assertEqual((r["branch"], r["alt_call_taken"]),
                         ("alt_seam", True))
        r = lh(0x1111, 0x2222, 0x8000, 0x9000, 0x00)
        self.assertEqual((r["branch"], r["alt_call_taken"]),
                         ("alt_seam", False))
        r = lh(0x1111, 0x2222, 0x8000, 0x9000, 0x05)
        self.assertEqual(r["branch"], "main_seam")

    def test_spritenode771(self):
        # slice 771: sprite node main 4453cb (word adds, store14 gate, w1e gate)
        nm = assets.sprite_node_main_4453cb
        r = nm(0x1111, 0x2222, 0x200, 0x100, 0x1000, 0x300, 1,
               0x10, 0x20, 0x05, 0xABCDEF01, 0x9000)
        self.assertEqual((r["store_a"], r["store_8"], r["dcc_arg_edx"],
                          r["store68"], r["store14"], r["store20"],
                          r["store22"], r["next_ptr"]),
                         (0x2322, 0x1311, 0x310, 0xEF01, 0xECDE,
                          0x1121, 0x2242, 0x9000))
        r = nm(0x1111, 0x2222, 0x200, 0x100, 0x1000, 0x300, 0,
               0x10, 0x20, 0x01, 0xABCDEF01, 0)
        self.assertEqual((r["store14"], r["store20"], r["store22"],
                          r["next_ptr"]),
                         (None, None, None, 0))
        r = nm(0x1111, 0x2222, 0x200, 0x100, 0x1000, 0x300, 1,
               0x10, 0x20, 0x01, 0xABCDEF01, 0x9000)
        self.assertEqual((r["store14"], r["store20"]),
                         (None, 0x1121))

    def test_spritetail2772(self):
        # slice 772: sprite list tail2 445446 (chain walk 44671c, final call)
        t2 = assets.sprite_list_tail2_445446
        r = t2([], 0x5555)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["call44671c_count"]),
                         ("done", 0x5555, 0))
        r = t2([0x1111, 0x2222, 0x3333], 0x5555)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["call44671c_count"]),
                         ("done", 0x5555, 3))
        r = t2([0x1111], 0)
        self.assertEqual((r["ret_eax"], r["call44671c_count"]), (0, 1))

    def test_spriteattach773(self):
        # slice 773: sprite attach wrap 445470 + attach 445484 (cancel, stores)
        aw = assets.sprite_attach_wrap_445470
        ah = assets.sprite_attach_head_445484
        r = aw(0x5555)
        self.assertEqual((r["ret_eax"], r["pushed_stack_args"],
                          r["reg_ebx"], r["reg_ecx"]),
                         (0x5555, (0, 0), 0, 0))
        r = ah(0x8000, 0x1111, 0x2222, 0x3333, 0x4444, 0x5555,
               0x6666, 0x7777)
        self.assertEqual((r["ret_eax"], r["cancelled60"],
                          r["word1e_set"], r["store58_entry_ebx"],
                          r["store50_arg1"], r["store54_arg2"],
                          r["store5c_entry_ecx"],
                          r["store60_call_result"],
                          r["call_reg_eax_word4e"],
                          r["call_reg_ebx_obj"], r["call_reg_edx_cb"],
                          r["call_reg_ecx"]),
                         (0x7777, True, True, 0x2222, 0x4444, 0x5555,
                          0x3333, 0x7777, 0x6666, 0x8000, 0x4454D8,
                          0x3333))
        r = ah(0x8000, 0, 0x2222, 0x3333, 0x4444, 0x5555,
               0x6666, 0x7777)
        self.assertEqual((r["cancelled60"], r["word1e_set"]),
                         (False, False))

    def test_spritecbarith774(self):
        # slice 774: sprite callback arith 4454d8 (add/sar9 stores, flag4 store14)
        ca = assets.sprite_callback_arith_4454d8
        r = ca(100, 50, 0x1000, 0x4000, 0x2000, 0x2000, 1000, 0x05)
        self.assertEqual((r["store24"], r["store28"], r["store8"],
                          r["store_a"], r["store14"],
                          r["call44671c_taken"]),
                         (0x3000, 0x6000, 124, 98, 902, True))
        r = ca(100, 50, 0x1000, 0x4000, 0x2000, 0x2000, 1000, 0x01)
        self.assertEqual((r["store14"], r["call44671c_taken"]),
                         (None, False))
        r = ca(0, 0, 0xFFFFFE00, 0, 0, 0, 0, 0x01)
        self.assertEqual((r["store24"], r["store8"], r["store_a"]),
                         (0xFFFFFE00, 0xFFFF, 0))

    def test_spritecbtail775(self):
        # slice 775: sprite callback tail 44553e (44b244, indirect58, countdown)
        ct = assets.sprite_callback_tail_44553e
        r = ct(0x300, 0xBBBBCCCC, 0x1111, 0x2222, 3, 0x9999,
               0x8888, 0x7777, 0xAAAA, 0x5555, 0xCCCC)
        self.assertEqual((r["branch"], r["ret_eax"], r["dcc_arg_edx"],
                          r["store68"], r["called58"], r["new_w1e"],
                          r["cancel_taken"]),
                         ("countdown_nonzero", 0xAAAA, 0x310, 0xCCCC,
                          True, 2, False))
        r = ct(0x300, 0xBBBBCCCC, 0, 0x2222, 1, 0x9999,
               0x8888, 0x7777, 0xAAAA, 0x5555, 0xCCCC)
        self.assertEqual((r["branch"], r["ret_eax"], r["called58"],
                          r["cancel_taken"]),
                         ("countdown_zero_redo", 0xCCCC, False, True))
        r = ct(0x300, 0xBBBBCCCC, 0, 0x2222, 1, 0x9999,
               0, 0x7777, 0xAAAA, 0x5555, 0xCCCC)
        self.assertEqual((r["branch"], r["ret_eax"]),
                         ("countdown_zero_done", 0x5555))
        r = ct(0x300, 0xBBBBCCCC, 0, 0x2222, 0, 0x9999,
               0, 0x7777, 0xAAAA, 0x5555, 0xCCCC)
        self.assertEqual((r["branch"], r["ret_eax"], r["new_w1e"]),
                         ("countdown_nonzero", 0xBBBBCCCC, 0xFFFF))

    def test_spritecancels776(self):
        # slice 776: sprite cancels 44558c + reregister 4455d0 gates
        sc = assets.sprite_cancels_44558c
        rg = assets.sprite_reregister_4455d0
        r = sc(0xAAAA, 0x1111, 0x2222, 0x3333, 0x4444)
        self.assertEqual((r["ret_eax"], r["cancelled60"],
                          r["cancelledbe"], r["wordc6_zeroed"]),
                         (0x4444, True, True, True))
        r = sc(0xAAAA, 0, 0x2222, 0x3333, 0x4444)
        self.assertEqual((r["ret_eax"], r["cancelled60"],
                          r["cancelledbe"]),
                         (0x4444, False, True))
        r = sc(0xAAAA, 0, 0, 0x3333, 0x4444)
        self.assertEqual((r["ret_eax"], r["cancelled60"]),
                         (0xAAAA, False))
        r = rg(0x8000, 2, 0, 0x6666, 0, 0x9999, 0x12345678,
               0x7777, 0x8888)
        self.assertEqual((r["taken_a"], r["taken_b"], r["store60"],
                          r["ret_eax"], r["call_a_eax_word4e"],
                          r["call_a_edx_cb"]),
                         (True, False, 0x7777, 0x7777, 0x6666, 0x4454D8))
        r = rg(0x8000, 2, 0x1111, 0x6666, 3, 0, 0x12345678,
               0x7777, 0x8888)
        self.assertEqual((r["taken_a"], r["taken_b"], r["store60"],
                          r["storebe"], r["wordc6_zeroed"],
                          r["ret_eax"], r["call_b_eax_word"],
                          r["call_b_edx_cb"]),
                         (False, True, None, 0x8888, True, 0x8888,
                          0x5678, 0x4461C8))
        r = rg(0x8000, 0, 0, 0x6666, 0, 0, 0x12345678,
               0x7777, 0x8888)
        self.assertEqual((r["taken_a"], r["taken_b"], r["ret_eax"]),
                         (False, False, 0x8000))

    def test_spritedist777(self):
        # slice 777: sprite dist-scale 445638 (dx/dy, divisor ax-gate, idiv9)
        ds = assets.sprite_dist_scale_445638
        r = ds(100, 0x00090000, 0x00050000, 0x00010000, 0x7777, 0x1234)
        self.assertEqual((r["dx"], r["dy"], r["sumsq"], r["divisor"],
                          r["store2c_q1"], r["store30_q2"],
                          r["store1e_word"], r["ret_eax"]),
                         (95, 8, 9089, 0x1234, 10, 0, 0x1234, 0x7777))
        r = ds(100, 0x00090000, 0x00050000, 0x00010000, 0x7777, 0x5678)
        self.assertEqual((r["store2c_q1"], r["divisor"]), (2, 0x5678))
        r = ds(100, 0x00090000, 0x00050000, 0x00010000, 0x7777,
               0x12340000)
        self.assertEqual((r["ecx_val"], r["divisor"], r["store2c_q1"],
                          r["store30_q2"], r["store1e_word"]),
                         (1, 1, 48640, 4096, 1))
        r = ds(0x8000, 0, 0, 0, 0x1111, 0x8000)
        self.assertEqual((r["dx"], r["store2c_q1"]),
                         (-32768, -512))
        r = ds(0xFF9C, 0, 0, 0, 0x1111, 0x1234)
        self.assertEqual((r["dx"], r["store2c_q1"]), (-100, -10))
        r = ds(0, 0xFFFF0000, 0, 0, 0x1111, 0x1234)
        self.assertEqual(r["dy"], -1)
        r = ds(0, 0x7FFF0000, 0, 0, 0x1111, 1)
        self.assertEqual((r["store30_q2"], r["ret_eax"]),
                         (0xFFFE00, 0x1111))

    def test_spritechain778(self):
        # slice 778: sprite chain find 4456f0 (47168c zero, find loop, cleanup)
        cf = assets.sprite_chain_find_4456f0
        r = cf([], [], 0x7777)
        self.assertEqual((r["branch"], r["ret_eax"], r["find_calls"],
                          r["store_47168c_zero"]),
                         ("exhausted", 0, 0, True))
        r = cf([0x1111, 0x2222], [0, 0x5555], 0x7777)
        self.assertEqual((r["branch"], r["ret_eax"], r["find_calls"]),
                         ("found_cleanup", 0x7777, 2))
        r = cf([0x1111], [0], 0x7777)
        self.assertEqual((r["branch"], r["ret_eax"], r["find_calls"]),
                         ("exhausted", 0, 1))
        r = cf([0x1111, 0x2222], [0x9999, 0], 0x7777)
        self.assertEqual((r["branch"], r["find_calls"]),
                         ("found_cleanup", 1))

    def test_spritefield779(self):
        # slice 779: sprite field get 445720 + free 44574c (word18 1010h gate)
        fg = assets.sprite_field_get_445720
        ff = assets.sprite_field_free_44574c
        r = fg(0x1000, 0x7777, 0x12345678, 0x9999, 0x5555)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["call_edx_arg"]),
                         ("direct", 0x7777, None))
        r = fg(0x0010, 0x7777, 0x12345678, 0x9999, 0x5555)
        self.assertEqual(r["branch"], "direct")
        r = fg(0x0101, 0x7777, 0x12345678, 0x9999, 0x5555)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["call_edx_arg"], r["call_eax_arg"]),
                         ("indirect", 0x5555, 0x5678, 0x9999))
        r = ff(0x1010, 0x7777, 0x5555)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["call_taken"]),
                         ("skipped", 0x7777, False))
        r = ff(0, 0x7777, 0x5555)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["call_taken"]),
                         ("freed", 0x5555, True))

    def test_spritefindhead780(self):
        # slice 780: sprite find head 445760 (f40 indirect, gates, get/cleanup)
        fh = assets.sprite_find_head_445760
        r = fh(0x1111, 0x2222, 0, 0, 0, 0x1000, 0x7777,
               0x12345678, 0x9999, 0x5555, 0xAAAA)
        self.assertEqual((r["branch"], r["ret_eax"], r["called40"]),
                         ("early_exit", 0, True))
        r = fh(0, 0x2222, 1, 0, 1, 0x1000, 0x7777,
               0x12345678, 0x9999, 0x5555, 0xAAAA)
        self.assertEqual((r["branch"], r["called40"]),
                         ("early_exit", False))
        r = fh(0, 0x2222, 1, 0, 0, 0x1000, 0x7777,
               0x12345678, 0x9999, 0x5555, 0xAAAA)
        self.assertEqual((r["branch"], r["get_source"],
                          r["get_result"]),
                         ("body_seam", "direct", 0x7777))
        r = fh(0, 0x2222, 1, 0, 0, 0, 0x7777,
               0x12345678, 0x9999, 0, 0xAAAA)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["call_edx_arg"], r["call_eax_arg"]),
                         ("null_cleanup", 0xAAAA, 0x5678, 0x9999))
        r = fh(0, 0x2222, 0, 0x40, 0, 0x1000, 5,
               0x12345678, 0x9999, 0x5555, 0xAAAA)
        self.assertEqual((r["branch"], r["get_result"]),
                         ("body_seam", 5))

    def test_spritefindarith781(self):
        # slice 781: sprite find arith 4457ca (byte0 gate, idiv clamp, prods)
        fa = assets.sprite_find_arith_4457ca
        r = fa(0x9000, 200, 0x00090000, 0x00030000, 0x00050000)
        self.assertEqual((r["ebx_val"], r["dx_sar"], r["cx_sar"],
                          r["q1_raw"], r["ecx_clamped"], r["qa"],
                          r["rem_a"], r["prod1"], r["sar_f4"],
                          r["qb"], r["prod2"], r["branch"]),
                         (200, 9, 3, 3, 3, 66, 2, 6, 5, 66, 330,
                          "segment_done"))
        r = fa(0, 200, 0xFFF70000, 0x00030000, 0x00050000)
        self.assertEqual((r["ebx_val"], r["q1_raw"],
                          r["ecx_clamped"], r["qa"], r["prod2"]),
                         (0, -3, 1, 0, 0))
        r = fa(0x9000, 200, 0x00090000, 0x0000FFFF, 0x00050000)
        self.assertEqual((r["branch"], r["cx_sar"], r["q1_raw"]),
                         ("divzero_seam", 0, None))
        r = fa(0x9000, 7, 0x00090000, 0x00030000, 0x00050000)
        self.assertEqual((r["qa"], r["rem_a"], r["prod1"]),
                         (2, 1, 3))

    def test_spritefindmid782(self):
        # slice 782: sprite find mid 44583a (pack, flag40 init, b2bc gate, stores)
        fm = assets.sprite_find_mid_44583a
        base = dict(local1a_dword=0x00090000, prod2=0x12345678,
                    cx_sar=3, sar_f4=5, f1a_field=0x300,
                    out8_dword=1000, outa_dword=2000,
                    outc_dword=0xABCDEF01, oute_dword=0x12345678,
                    w0_esi=100, w2_esi=50)
        r = fm(byte18=0x40, b2bc_result=0x7777, **base)
        self.assertEqual((r["branch"], r["pack_words"],
                          r["new_word10"]),
                         ("init_seam", [9, 0x5678, 3, 5], None))
        r = fm(byte18=0, b2bc_result=0, **base)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["dcc_arg_edx"]),
                         ("early_exit", 0, 0x310))
        r = fm(byte18=0, b2bc_result=0x7777, **base)
        self.assertEqual((r["branch"], r["new_word10"],
                          r["new_word12"], r["word14"],
                          r["word16"]),
                         ("arith_seam", 909, 24086, 0xEF01, 0x5678))
        r = fm(byte18=0, b2bc_result=0x12340000, **base)
        self.assertEqual(r["branch"], "early_exit")

    def test_spriteflag20_783(self):
        # slice 783: sprite find flag20 block 4458b8 (slot index, pack, 441208)
        f2 = assets.sprite_find_flag20_4458b8
        r = f2(0x20, 0x00090000, 0xFFFF0000, 0x00050000,
               0x12345678, 3, 0x7777, 0x8888)
        self.assertEqual((r["branch"], r["flag20_taken"],
                          r["slot_offset"], r["pack_words"],
                          r["call4412_arg_eax_global"],
                          r["call4412_arg_edx_slot4"],
                          r["call4412_arg_ebx_dword0"],
                          r["word_c_store"]),
                         ("common_seam", True, 0xB0,
                          [0xFFFF, 5, 9, 0x1234], 0x7777, 0xB4,
                          0x8888, 1))
        r = f2(0, 0x00090000, 0xFFFF0000, 0x00050000,
               0x12345678, 3, 0x7777, 0x8888)
        self.assertEqual((r["branch"], r["flag20_taken"],
                          r["slot_offset"], r["pack_words"]),
                         ("common_seam", False, None, None))
        r = f2(0x20, 0, 0, 0, 0, 0, 0x7777, 0x8888)
        self.assertEqual(r["slot_offset"], 0x86)

    def test_spritefindcommon784(self):
        # slice 784: sprite find common 445923 (44add0, indirect34/38, inc, free)
        fc = assets.sprite_find_common_445923
        r = fc(0x00050000, 0xFFFF0000, 0x1111, 0x2222, 0x3333,
               0x7777, 0x4444, 0x5555, 10, 0x1000)
        self.assertEqual((r["branch"], r["ret_eax"], r["sar8"],
                          r["sar6"], r["ind34_stack_arg2_f10"],
                          r["ind34_stack_arg3_f82"],
                          r["ind34_reg_eax_edi"],
                          r["ind34_reg_ebx_g461cbc"],
                          r["g47168c_out"], r["called38"],
                          r["freed4411c4"]),
                         ("done", 0, 5, -1, 0x2222, 0x1111, 0x7777,
                          0x3333, 11, True, False))
        r = fc(0x00050000, 0xFFFF0000, 0x1111, 0x2222, 0x3333,
               0x7777, 0x4444, 0x5555, 10, 0)
        self.assertEqual((r["freed4411c4"], r["called38"]),
                         (True, True))
        r = fc(0x00050000, 0xFFFF0000, 0x1111, 0x2222, 0x3333,
               0x7777, 0, 0x5555, 10, 0x1000)
        self.assertEqual(r["called38"], False)

    def test_spritelist2_785(self):
        # slice 785: sprite list update2 445994 (byte20/wc/ax skips, slot index)
        lu = assets.sprite_list_update2_445994
        r = lu(0xAAAA, 0x2222, 0x1111, 0x3333, [], 0x9999)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["store47168c_zero"], r["processed"]),
                         ("done", 0, True, []))
        node = (0x20, 1, 0x7777, 0xAAAA, 0x1111, 0x2222,
                0x00090000, 0xFFFF0000)
        r = lu(0xAAAA, 0x2222, 0x1111, 0x3333, [node], 0x9999)
        self.assertEqual(len(r["processed"]), 1)
        p0 = r["processed"][0]
        self.assertEqual((p0["slot_offset"], p0["pack_words"],
                          p0["call4412_ebx_g461"],
                          p0["call4412_eax_slot0"],
                          p0["call4412_ecx_add0"]),
                         (0x2CD50, [0, 0, 9, 0xFFFF], 0x3333,
                          0xAAAA, 0x9999))
        skip1 = (0x10, 1, 0x7777, 0xAAAA, 0x1111, 0x2222, 1, 1)
        skip2 = (0x20, 0, 0x7777, 0xAAAA, 0x1111, 0x2222, 1, 1)
        skip3 = (0x20, 1, 0, 0xAAAA, 0x1111, 0x2222, 1, 1)
        r = lu(0xAAAA, 0x2222, 0x1111, 0x3333,
               [skip1, skip2, skip3, node], 0x9999)
        self.assertEqual(len(r["processed"]), 1)

    def test_spriteaccess786(self):
        # slice 786: sprite field accessors 445a58/5c/64/68 (stores, get34)
        s34 = assets.sprite_set34_445a58
        s38 = assets.sprite_set38_3c_445a5c
        g34 = assets.sprite_get34_445a64
        s40 = assets.sprite_set40_44_445a68
        r = s34(0xAAAA, 0x1111)
        self.assertEqual((r["store34"], r["ret_eax"]), (0x1111, 0xAAAA))
        r = s38(0xAAAA, 0x1111, 0x2222)
        self.assertEqual((r["store38"], r["store3c"], r["ret_eax"]),
                         (0x1111, 0x2222, 0xAAAA))
        self.assertEqual(g34(0x3333)["ret_eax"], 0x3333)
        r = s40(0xAAAA, 0x1111, 0x2222)
        self.assertEqual((r["store40"], r["store44"], r["ret_eax"]),
                         (0x1111, 0x2222, 0xAAAA))

    def test_spriteattach2_787(self):
        # slice 787: sprite attach2 head 445a70 (sess find, flag copies)
        ah = assets.sprite_attach2_head_445a70
        tail = dict(src_a2=0xA2, src_a6=0xA6, src_aa=0xAA,
                    src_b6=0xB6, src_ba=0xBA, src_ae=0xAE,
                    local14_dword=0xEE, fbe=0x1111, w6c=0x6666,
                    cancel_result=0x5555)
        r = ah(0x8000, 0x1111, 0x2222, 0x12345678, 0, 0, 0x7777, 0,
               **tail)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["ebx_masked"], r["edx_magic"],
                          r["word_d0_store"]),
                         ("find_fail", 0x7777, 0x5678, 0x71657373,
                          None))
        r = ah(0x8000, 0x1111, 0x2222, 0x12345678, 1, 0x9999,
               0x7777, 0, **tail)
        self.assertEqual((r["branch"], r["copies"]),
                         ("alt_seam", None))
        r = ah(0x8000, 0x1111, 0x2222, 0x12345678, 1, 0x9999,
               0x7777, 2, **tail)
        self.assertEqual((r["branch"], r["word_d0_store"],
                          r["cancelledbe"]),
                         ("copies_seam", 1, True))
        self.assertEqual((r["copies"]["ea_entry_ecx"],
                          r["copies"]["d2_src_a2"],
                          r["copies"]["ee_local14"],
                          r["copies"]["f2w_w6c"]),
                         (0x2222, 0xA2, 0xEE, 0x6666))

    def test_spriteattach2tail788(self):
        # slice 788: sprite attach2 tail 445b55 (stores, get440, regsegs)
        at = assets.sprite_attach2_tail_445b55
        base = dict(fbe2=0x1111, entry_edx=0x2222, find_ebx=0x3333,
                    local0_dword=0x8000, local14_dword=0x4444,
                    entry_ecx=0x5555, aa_word2=0x6666,
                    aa_word4=0x7777, ff_count=3,
                    loc0_word_a=0x1234, loc0_word_c=0x5678,
                    f8_dword=0x00090000, f8_word=0x0005,
                    aa_word0=0x9ABC)
        r = at(byte18=0x10, get440_result=0x7777, stack_byte18=0,
               **base)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["cancelledbe2"], r["store_a2_entry_edx"],
                          r["store_aa_local0"],
                          r["store_ae_local0_16"],
                          r["store4a_aa_word2"],
                          r["store_c2_ff_count"],
                          r["sar8_ebx_arg"], r["movsx8_edx_arg"],
                          r["taken440"], r["store7e"],
                          r["reg_branch"]),
                         ("done", 0, True, 0x2222, 0x8000, 0x8016,
                          0x6666, 3, 9, 5, True, 0x7777, "none"))
        r = at(byte18=0, get440_result=0x7777, stack_byte18=1, **base)
        self.assertEqual((r["reg_branch"], r["taken440"]),
                         ("push_local14", False))
        r = at(byte18=0, get440_result=0x7777, stack_byte18=2, **base)
        self.assertEqual(r["reg_branch"], "push_esi_cb")
        r = at(byte18=0x10, get440_result=0, stack_byte18=1, **base)
        self.assertEqual((r["reg_branch"], r["store7e"]),
                         ("skipped_early_epilogue", 0))
        r = at(byte18=0, get440_result=0x7777, stack_byte18=3, **base)
        self.assertEqual(r["reg_branch"], "push_local14")

    def test_spriterestore789(self):
        # slice 789: sprite restore copies 445c84 + tail 445d0e
        rc = assets.sprite_restore_copies_445c84
        rt = assets.sprite_restore_tail_445d0e
        r = rc(0xD2, 0xD6, 0xDA, 0xDE, 0xE2, 0xE6, 0x10, 0x9ABC, 0x7777)
        self.assertEqual((r["branch"], r["store_a2"], r["store_aa"],
                          r["store_ae"], r["word_d0_store"],
                          r["taken440"], r["store7e"],
                          r["get440_eax_arg_new_a2"]),
                         ("tail_seam", 0xD2, 0xDA, 0xE6, 0, True,
                          0x7777, 0xD2))
        r = rc(0xD2, 0xD6, 0xDA, 0xDE, 0xE2, 0xE6, 0x10, 0x9ABC, 0)
        self.assertEqual((r["branch"], r["ret_eax"], r["store7e"]),
                         ("get440_zero_early", 0, 0))
        r = rc(0xD2, 0xD6, 0xDA, 0xDE, 0xE2, 0xE6, 0x01, 0x9ABC, 0x7777)
        self.assertEqual((r["branch"], r["taken440"], r["store7e"]),
                         ("tail_seam", False, None))
        r = rt(0x8000, 1, 0x12345678, 0x8888, 0x1111, 0x2222,
               0x3333, 0x4444, 0x00090000, 0x0005, 0x9999)
        self.assertEqual((r["registered"], r["storebe"],
                          r["word6c_store"], r["wordc6_store"],
                          r["reg_eax_arg_aa_word4"],
                          r["reg_edx_cb"], r["indirect_ea_taken"],
                          r["indirect_ea_arg_fee"],
                          r["store4_aa_word_a"], r["sar8_ebx_arg"],
                          r["movsx8_edx_arg"], r["ret_eax"]),
                         (True, 0x8888, 1, 0, 0x5678, 0x4461C8, True,
                          0x2222, 0x3333, 9, 5, 0x9999))
        r = rt(0x8000, 0, 0x12345678, 0x8888, 0, 0x2222,
               0x3333, 0x4444, 0x00090000, 0xFFFF, 0x9999)
        self.assertEqual((r["registered"], r["storebe"],
                          r["indirect_ea_taken"],
                          r["movsx8_edx_arg"]),
                         (False, None, False, -1))

    def test_spritelinkhead790(self):
        # slice 790: sprite link head 445d98 (ff-scan, stores, cancel-be gate)
        lh = assets.sprite_link_head_445d98
        r = lh(bytes([65, 66, 255, 67, 68]), 0x2222, 0x12345678,
               0x3333, 0x4444, 0x5555, 0x1111)
        self.assertEqual((r["branch"], r["ff_len"], r["len_plus1"],
                          r["len_plus23"], r["store7e_entry_edx"],
                          r["store4a_arg2"], r["word4e_arg3_lo"],
                          r["cancelledbe"],
                          r["call445f94_arg_ebx_entry_ecx"]),
                         ("cancel_next_seam", 2, 3, 25, 0x3333,
                          0x2222, 0x5678, True, 0x5555))
        r = lh(bytes([255]), 0x2222, 0x12345678, 0x3333, 0x4444,
               0x5555, 0)
        self.assertEqual((r["branch"], r["ff_len"], r["len_plus23"],
                          r["cancelledbe"]),
                         ("next_seam_445dfc", 0, 23, False))
        r = lh(bytes([65, 66, 67]), 0x2222, 0x12345678, 0x3333,
               0x4444, 0x5555, 0)
        self.assertEqual((r["ff_len"], r["len_plus1"]), (3, 4))

    def test_spritelinkalloc791(self):
        # slice 791: sprite link alloc 445dfc (calloc gate, zero stores, copies)
        la = assets.sprite_link_alloc_445dfc
        ff = bytes([255])
        r = la(2, bytes([65, 66, 255, 67]), 0x2222, 0x12345678,
               0x4444, 0x5555, 0, 0x7777, 0x9999, 0x8888)
        self.assertEqual((r["branch"], r["ret_eax"], r["calloc_size"]),
                         ("alloc_fail", 0x7777, 25))
        r = la(2, bytes([65, 66, 255, 67]), 0x2222, 0x12345678,
               0x4444, 0x5555, 0x8000, 0x7777, 0x9999, 0x8888)
        self.assertEqual((r["branch"], r["alloc_ptr"],
                          r["zero_stores"]["ae"],
                          r["zero_stores"]["c2_len"],
                          r["header_words"], r["init1_edx_stored_ebx"],
                          r["init2_edx"], r["copied_bytes"],
                          r["store4w"], r["store6w"]),
                         ("alloc_ok_seam", 0x8000, 0x8016, 2,
                          [0xFFFF, 0x2222, 0x5678], 0x4444, 0x5555,
                          bytes([65, 66, 255]), 0x9999, 0x8888))
        r = la(0, ff, 0x2222, 0x12345678, 0x4444, 0, 0x8000, 0x7777,
               0x9999, 0x8888)
        self.assertEqual((r["init2_edx"], r["copied_bytes"],
                          r["calloc_size"]),
                         (0x4444, ff, 23))

    def test_spritelinktail792(self):
        # slice 792: sprite link tail 445efd (44668c args, upd call, xor ret0)
        lt = assets.sprite_link_tail_445efd
        r = lt(0x00090000, 0x0005, 0xFFFF0000, 0x8000)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["sar8_ebx_arg1"], r["movsx8_edx_arg1"],
                          r["sar_stored_ebx_arg2"],
                          r["movsx_stored_edx_arg2"],
                          r["upd_arg_edx_is_stored_ptr"]),
                         ("done", 0, 9, 5, -1, -32768, True))
        r = lt(0xFFFF0000, 0xFFFF, 0x00020000, 0x7FFF)
        self.assertEqual((r["sar8_ebx_arg1"], r["movsx8_edx_arg1"],
                          r["sar_stored_ebx_arg2"],
                          r["movsx_stored_edx_arg2"], r["ret_eax"]),
                         (-1, -1, 2, 32767, 0))

    def test_spritefflen793(self):
        # slice 793: sprite ff-len 445f38 + get-c2 445f54 + copy-header 445f5c
        fl = assets.sprite_fflen_445f38
        gc = assets.sprite_get_c2_445f54
        ch = assets.sprite_copy_header_445f5c
        self.assertEqual(fl(bytes([65, 66, 255, 67]))["ret_eax"], 2)
        self.assertEqual(fl(bytes([255]))["ret_eax"], 0)
        self.assertEqual(fl(bytes([65, 66]))["ret_eax"], 2)
        self.assertEqual(gc(0x12345678)["ret_eax"], 0x12345678)
        r = ch(0x1111, 0x2222, 0x3333, 0x4444)
        self.assertEqual((r["ret_eax"], r["dst_words"]),
                         (0, [0x1111, 0x2222, 0x3333, 0x4444]))

    def test_spritedestroy794(self):
        # slice 794: sprite destroy 445f94 (cancel-be, free a6/aa, mov-ah ret)
        de = assets.sprite_destroy_445f94
        r = de(0xAAAA0000, 0x1111, 0x2222, 0x9999, 0x10, 0x3333,
               0x12345678, 0x5555, 0x9999, 0x0BADF00D)
        self.assertEqual((r["branch"], r["ret_eax"], r["cancelledbe"],
                          r["freed443540_a6"], r["freed44dc8c_aa"],
                          r["freed4411c4_7e"], r["cleared_7e"]),
                         ("done", 0x9999, True, True, False, True, True))
        r = de(0xAAAA0000, 0, 0, 0x2222, 0x01, 0x3333,
               0x12345678, 0x5555, 0x9999, 0x0BADF00D)
        self.assertEqual((r["ret_eax"], r["cancelledbe"],
                          r["freed443540_a6"], r["freed44dc8c_aa"],
                          r["freed4411c4_7e"]),
                         (0x155, False, False, True, False))
        r = de(0xAAAA0000, 0, 0, 0, 0x10, 0,
               0x12345678, 0x5555, 0x9999, 0x0BADF00D)
        self.assertEqual((r["ret_eax"], r["freed4411c4_7e"],
                          r["freed443540_a6"], r["freed44dc8c_aa"]),
                         (0xAAAA1000, False, False, False))
        r = de(0xAAAA0000, 0, 0x2222, 0x9999, 0x01, 0x3333,
               0x12345678, 0x5555, 0x9999, 0x0BADF00D)
        self.assertEqual((r["ret_eax"], r["freed443540_a6"],
                          r["freed44dc8c_aa"]),
                         (0x12340178, True, False))
        r = de(0xAAAA0000, 0x1111, 0, 0, 0x01, 0x3333,
               0x12345678, 0x5555, 0x9999, 0x12345678)
        self.assertEqual((r["ret_eax"], r["cancelledbe"],
                          r["freed443540_a6"], r["freed44dc8c_aa"],
                          r["freed4411c4_7e"]),
                         (0x12340178, True, False, False, False))

    def test_spritewrap795(self):
        # slice 795: sprite wrappers 446028 + set-c8 44603c (446054 seams)
        w = assets.sprite_wrap446054_446028
        s = assets.sprite_setc8_44603c
        r = w(0x8000, 0x2222, 0x3333, 0x4444, 0x7777)
        self.assertEqual((r["branch"], r["ret_eax"], r["eax_arg"],
                          r["ecx_arg_entry_edx"], r["edx_arg"],
                          r["ebx_arg"], r["stack_arg_saved_ebx"],
                          r["ecx_restored"]),
                         ("done", 0x7777, 0x8000, 0x2222, 0,
                          0xFFFFFFFF, 0x4444, 0x3333))
        r = s(0x8000, 0x1111, 0x2222, 0x3333, 0x4444, 0x7777)
        self.assertEqual((r["branch"], r["ret_eax"], r["store_c8_entry_ebx"],
                          r["eax_arg"], r["ecx_arg"], r["edx_arg"],
                          r["ebx_arg"], r["stack_arg_arg1"]),
                         ("done", 0x7777, 0x1111, 0x8000, 0x2222,
                          0x3333, 0xFFFFFFFF, 0x4444))

    def test_spritereg796(self):
        # slice 796: sprite reg446054 head 446054 (cmp jb, cb paths, body stores)
        h = assets.sprite_reg446054_head_446054
        r = h(0x8000, 2, 0x1111, 0xFFFFFFFF, 0x2222, 5, 0x9000,
              0x3333, 0x12345678, 0x8888, 0x7777)
        self.assertEqual((r["branch"], r["store_ae"], r["store_b2"],
                          r["store_ba"], r["store_b6"], r["cancelledbe"],
                          r["reg_eax_arg_aa_word4"], r["reg_edx_cb"],
                          r["word_c6_store"], r["storebe"]),
                         ("body_seam", 0x9018, 0, 0x2222, 0x1111, True,
                          0x5678, 0x4461C8, 0, 0x7777))
        r = h(0x8000, 2, 0x1111, 0x100, 0x2222, 5, 0x9000,
              0, 0x12345678, 0x8888, 0x7777)
        self.assertEqual((r["store_b2"], r["cancelledbe"]),
                         (0x9116, False))
        r = h(0x8000, 5, 0, 0x100, 0x2222, 5, 0x9000,
              0x3333, 0x1234, 0x8888, 0x7777)
        self.assertEqual((r["branch"], r["ret_eax"], r["store_ae"]),
                         ("cb_zero", 0x8000, None))
        r = h(0x8000, 9, 0x1111, 0x100, 0x2222, 5, 0x9000,
              0x3333, 0x1234, 0x8888, 0x7777)
        self.assertEqual((r["branch"], r["ret_eax"],
                          r["cb_eax_arg_stack"]),
                         ("cb_call", 0x8888, 0x2222))

    def test_spriteregtail797(self):
        # slice 797: sprite reg446054 tail 4460f3 (loop count, jbe skip, final call)
        t = assets.sprite_reg446054_tail_4460f3
        r = t(0x9000, 0x9019, 0x7777)
        self.assertEqual((r["branch"], r["ret_eax"], r["word6c_store"],
                          r["new_ae"], r["loop_calls"], r["loop_edx_arg"],
                          r["final_edx_arg"], r["final_ae"]),
                         ("done", 0x7777, 1, 0x9016, 3, 0, 1, 0x9019))
        r = t(0x9000, 0x9016, 0x7777)
        self.assertEqual((r["loop_calls"], r["final_ae"]), (0, 0x9016))
        r = t(0x9000, 0x9000, 0x7777)
        self.assertEqual((r["loop_calls"], r["final_ae"]), (0, 0x9016))
        r = t(0x9000, 0x9026, 0x7777)
        self.assertEqual((r["loop_calls"], r["final_ae"]), (16, 0x9026))

    def test_spriteae798(self):
        # slice 798: sprite ae micros 446144 set-ae, 446180 getbyte, 44618c diff
        s = assets.sprite_setae_446144
        g = assets.sprite_getbyteae_446180
        d = assets.sprite_aediff_44618c
        r = s(0x9000, 0x8000, 0x3333)
        self.assertEqual((r["branch"], r["ret_eax"], r["store_ae"],
                          r["edx_restored"]),
                         ("done", 0x8000, 0x9016, 0x3333))
        self.assertEqual(g(0x12345678, 0xAB)["ret_eax"], 0x123456AB)
        r = d(0x9000, 0x901B, 0x3333)
        self.assertEqual((r["ret_eax"], r["edx_restored"]), (5, 0x3333))
        self.assertEqual(d(0x9000, 0x9000, 0x3333)["ret_eax"], 0xFFFFFFEA)

    def test_spritemini799(self):
        # slice 799: sprite micros 446158 cancel-mini, 4461a0 set-ae-idx, 4461c0 get6c
        c = assets.sprite_cancelmini_446158
        s = assets.sprite_setaeidx_4461a0
        g = assets.sprite_get6c_4461c0
        r = c(0x8000, 0x1111, 0x7777)
        self.assertEqual((r["branch"], r["ret_eax"], r["cancelledbe"],
                          r["word6c_store"], r["cleared_be"]),
                         ("done", 0x7777, True, 0, True))
        r = c(0x8000, 0, 0x7777)
        self.assertEqual((r["ret_eax"], r["cancelledbe"]),
                         (0x8000, False))
        r = s(0x8000, 2, 0x9000)
        self.assertEqual((r["ret_eax"], r["store_b2"], r["store_ae"]),
                         (0x8000, 0, 0x9018))
        self.assertEqual(g(0xAAAA0000, 0x1234)["ret_eax"], 0xAAAA1234)

    def test_spritecb800(self):
        # slice 800: sprite cb4461c8 head 4461c8 (wordc6 block, c8 countdown, b2 gate)
        h = assets.sprite_cb4461c8_head_4461c8
        r = h(1, 0x1111, 0x12345678, 0x7777, 0, 0x2222, 0x2222)
        self.assertEqual((r["branch"], r["cancel443d84_ran"],
                          r["word_c6_store"], r["reg_eax_arg_aa_word4"],
                          r["storebe"], r["store_c8"]),
                         ("expire_seam", True, 0, 0x5678, 0x7777, None))
        r = h(0, 0x1111, 0x12345678, 0x7777, 1, 0x2222, 0x3333)
        self.assertEqual((r["branch"], r["cancel443d84_ran"],
                          r["store_c8"]),
                         ("expire_seam", False, 0))
        r = h(0, 0x1111, 0x12345678, 0x7777, 2, 0, 0x3333)
        self.assertEqual((r["branch"], r["store_c8"]),
                         ("advance_seam", 1))
        r = h(0, 0x1111, 0x12345678, 0x7777, 0, 0x1111, 0x2222)
        self.assertEqual(r["branch"], "advance_seam")
        r = h(1, 0, 0x12345678, 0x7777, 3, 0x2222, 0x2222)
        self.assertEqual((r["branch"], r["cancel443d84_ran"],
                          r["cancel_eax_arg_fbe"], r["store_c8"]),
                         ("expire_seam", True, 0, 2))

    def test_crewcharges_42cb90(self):
        # slice 325: case/outcome/quotients/center/pct/rects
        cs = assets.crewcharges_case_42cb90
        self.assertEqual((cs(3), cs(4)), (3, 4))
        self.assertIsNone(cs(5))
        self.assertIsNone(cs(2))
        oc = assets.crewcharges_outcome_42cb90
        self.assertEqual(oc(5, 0, 0, 0, 0)["ret"], 0)
        self.assertEqual(oc(4, 0, 0, 0, 0)["ret"], 1)
        self.assertEqual(oc(3, 0xFFFFFFFF, 1, 0x500, 30)["ret"], 0)
        self.assertEqual(oc(3, 0x500, 0, 0x500, 30)["ret"], 0)
        self.assertEqual(oc(3, 0x500, 1, 0, 30)["ret"], 1)
        self.assertEqual(oc(3, 0x500, 1, 0x500, 0)["ret"], 1)
        self.assertEqual(oc(3, 0x500, 1, 0x500, 30)["ret"], 1)
        self.assertEqual(assets.crewcharges_quotients_42cb90(250, 100, 30),
                         (8, 3))
        self.assertEqual(
            assets.crewcharges_quotients_42cb90((-250) & 0xFFFFFFFF, 100, 30),
            (-8, 3))
        self.assertEqual(assets.crewcharges_center_42cb90(1000, 30), 485)
        self.assertEqual(assets.crewcharges_center_42cb90(27, 30), -1)
        self.assertEqual(assets.crewcharges_pct_42cb90(100, 30, 0x00320000),
                         (16, 10))
        self.assertEqual(
            assets.crewcharges_rects_42cb90(100, 0x00320000),
            {"rect20": (0, 48), "rect1c": (100, 48), "dec_w2": 47})

    def test_recharge_42d310(self):
        # slice 320: case/global/outcome/percent
        cs = assets.recharge_case_42d310
        self.assertEqual((cs(3), cs(4), cs(5)), (3, 4, 5))
        self.assertIsNone(cs(16))
        gs = assets.recharge_global_store_42d310
        self.assertEqual(gs(4, 0x77, 0x11), 0x77)
        self.assertEqual(gs(5, 0x77, 0x11), 0)
        self.assertEqual(gs(5, 0x77, 0), 0)
        self.assertEqual(gs(3, 0x77, 0x11), 0x11)
        oc = assets.recharge_outcome_42d310
        self.assertEqual(oc(9, 5, 0x500, 30)["ret"], 0)
        self.assertEqual(oc(3, 0xFFFFFFFF, 0x500, 30)["ret"], 0)
        self.assertEqual(oc(3, 5, 0, 30)["ret"], 0)
        self.assertEqual(oc(3, 5, 0x500, 0)["ret"], 0)
        self.assertEqual(oc(3, 5, 0x500, 30)["ret"], 1)
        self.assertEqual(oc(5, 0, 0, 0)["ret"], 1)
        pct = assets.recharge_pct_42d310
        self.assertEqual(pct(100, 30, 0x00320000), (16, 34, 10))
        self.assertEqual(pct(90, 30, 0x00320000), (50, 0, 30))
        self.assertEqual(pct((-100) & 0xFFFFFFFF, 30, 0x00320000),
                         (-16, 66, -10))

    def test_help_431868(self):
        # slice 319: case/ret/metrics/arm
        cs = assets.help_case_431868
        self.assertEqual(cs(3), "draw_4318fb")
        self.assertEqual(cs(4), "metrics_431892")
        self.assertEqual(cs(5), "clear_4318e8")
        self.assertEqual(cs(6), "arm_431912")
        self.assertIsNone(cs(7))
        self.assertIsNone(cs(2))
        rt = assets.help_ret_431868
        self.assertEqual((rt(3), rt(6), rt(7)), (1, 1, 0))
        self.assertEqual(assets.help_metrics_431868(1000, 30, 12),
                         {"g46634c": 33, "g466358": 396, "word4664a8": 0})
        self.assertEqual(
            assets.help_metrics_431868((-1000) & 0xFFFFFFFF, 30, 12)["g46634c"],
            (-33) & 0xFFFFFFFF)
        arm = assets.help_arm_431868
        self.assertEqual(arm(1), "ret1_already")
        self.assertEqual(arm(0), "store1_call_43193c_ret1")
        self.assertEqual(arm(0x10000), "store1_call_43193c_ret1")

    def test_range_42ceec(self):
        # slice 323: case/outcome/loads/cleanup/scale/branch
        cs = assets.range_case_42ceec
        self.assertEqual((cs(3), cs(4), cs(5)), (3, 4, 5))
        self.assertIsNone(cs(16))
        oc = assets.range_outcome_42ceec
        self.assertEqual(oc(9, 5, 0x500), {"case": None, "ret": 0})
        self.assertEqual(oc(3, 0xFFFFFFFF, 0x500)["ret"], 0)
        self.assertEqual(oc(3, 5, 0)["ret"], 0)
        self.assertEqual(oc(3, 5, 0x500)["ret"], 1)
        self.assertEqual(oc(5, 0, 0)["ret"], 1)
        self.assertEqual(assets.range_loads_42ceec(0x11, 0x22),
                         {0x4663FC: 0x11, 0x4663F8: 0x22})
        self.assertEqual(assets.range_cleanup_42ceec(),
                         {"released_4411c4": [0x4663FC, 0x4663F8],
                          "zeroed": [0x4663FC, 0x4663F8]})
        sc = assets.range_scale_42ceec
        self.assertEqual(sc(95, 0x00640000, 0x004D0000), (9, (0, 90, 77, 10)))
        self.assertEqual(sc(30, 0x00640000, 0x004D0000)[0], 3)
        self.assertEqual(sc(0xFFFFFFFF, 0x00640000, 0x004D0000),
                         (9, (0, 90, 77, 10)))
        br = assets.range_branch_42ceec
        self.assertEqual(br(1, 0, 0, 0, 0), "path1_4663fc")
        self.assertEqual(br(0, 1, 0, 0, 0), "path2_4663f8")
        self.assertEqual(br(0, 0, 1, 0, 0), "text_402f98")
        self.assertEqual(br(0, 0, 0, 0, 0x500), "ret1_none")
        self.assertEqual(br(0, 0, 0, 1, 0), "ret1_none2")
        self.assertEqual(br(0, 0, 0, 1, 0x500), "text_direct")
        self.assertEqual(br(0, 1, 1, 0, 0), "path2_4663f8")
        self.assertEqual(br(1, 1, 1, 1, 0x500), "path1_4663fc")

    def test_weapphoto_42cd54(self):
        # slice 324: case/outcome/center/word3/word9
        cs = assets.weapphoto_case_42cd54
        self.assertEqual(cs(5), "early_ret0")
        self.assertEqual(cs(4), "early_ret0")
        self.assertEqual(cs(3), "photo_42cdbd")
        self.assertEqual(cs(9), "case9_42ce60")
        self.assertEqual(cs(12), "call_41ef50")
        self.assertEqual(cs(13), "call_41ef70")
        self.assertEqual(cs(7), "ret0")
        self.assertIsNone(cs(14))
        oc = assets.weapphoto_outcome_42cd54
        self.assertEqual(oc(4, 5, 0x500)["ret"], 0)
        self.assertEqual(oc(3, 0xFFFFFFFF, 0x500)["ret"], 0)
        self.assertEqual(oc(3, 5, 0)["ret"], 0)
        self.assertEqual(oc(3, 5, 0x500)["ret"], 1)
        self.assertEqual(oc(12, 5, 0x500)["ret"], 1)
        self.assertEqual(oc(7, 5, 0x500)["ret"], 0)
        cen = assets.weapphoto_center_42cd54
        self.assertEqual(cen(0x00640000, 0x00140000, 0x00320000, 0x000A0000),
                         (20, 40))
        self.assertEqual(cen(0, 0x00030000, 0, 0), (0, 0xFFFF))
        g3 = assets.weapphoto_word3_gates_42cd54
        self.assertEqual(g3(0, 9, 9), "ret1_nophoto")
        self.assertEqual(g3(1, 0, 9), "pack_only")
        self.assertEqual(g3(1, 9, 0), "pack_only")
        self.assertEqual(g3(1, 9, 9), "predraw_pack")
        g9 = assets.weapphoto_word9_42cd54
        self.assertEqual(g9(1, 0), "draw_405550")
        self.assertEqual(g9(0, 0), "ret1")
        self.assertEqual(g9(0, 9), "call_42a868_ret1")

    def test_showweap_430dc4(self):
        # slice 322: case/ret/draw/clean/toggle branch
        cs = assets.showweap_case_430dc4
        self.assertEqual(cs(3), "draw_430e28")
        self.assertEqual(cs(4), "load_430deb")
        self.assertEqual(cs(5), "clean_430e09")
        self.assertEqual(cs(8), "ret0")
        self.assertEqual(cs(9), "toggle_430e4d")
        self.assertIsNone(cs(10))
        rt = assets.showweap_ret_430dc4
        self.assertEqual((rt(3), rt(7), rt(9), rt(99)), (1, 0, 1, 0))
        dg = assets.showweap_draw_gate_430dc4
        self.assertEqual(dg(0, 0x500), "ret1_nobyte")
        self.assertEqual(dg(1, 0), "ret1_nogate")
        self.assertEqual(dg(1, 0x500), "draw_448614_ret1")
        self.assertEqual(assets.showweap_clean_gate_430dc4(0), "ret1")
        self.assertEqual(assets.showweap_clean_gate_430dc4(0x500),
                         "release_clear_ret1")
        tg = assets.showweap_toggle_430dc4
        self.assertEqual(tg(0), {"new_byte": 1, "call": "41ef90"})
        self.assertEqual(tg(1), {"new_byte": 0, "call": "41efdc"})
        self.assertEqual(tg(0xFF), {"new_byte": 0xFE, "call": "41ef90"})

    def test_subtitle_430e9c(self):
        # slice 321: case/ret/draw gate/clean/toggle
        cs = assets.subtitle_case_430e9c
        self.assertEqual(cs(3), "draw_430f00")
        self.assertEqual(cs(4), "load_430ec3")
        self.assertEqual(cs(5), "clean_430ee1")
        self.assertEqual(cs(6), "ret0")
        self.assertEqual(cs(9), "toggle_430f25")
        self.assertIsNone(cs(10))
        rt = assets.subtitle_ret_430e9c
        self.assertEqual((rt(3), rt(6), rt(9), rt(99)), (1, 0, 1, 0))
        dg = assets.subtitle_draw_gate_430e9c
        self.assertEqual(dg(0, 0x500), "ret1_nobyte")
        self.assertEqual(dg(1, 0), "ret1_nogate")
        self.assertEqual(dg(1, 0x500), "draw_448614_ret1")
        self.assertEqual(assets.subtitle_clean_gate_430e9c(0), "ret1")
        self.assertEqual(assets.subtitle_clean_gate_430e9c(0x500),
                         "release_clear_ret1")
        self.assertEqual(assets.subtitle_toggle_430e9c(0), 1)
        self.assertEqual(assets.subtitle_toggle_430e9c(0xFF), 0xFE)

    def test_multiplayer_4316d4(self):
        # slice 318: multiplayer branch + color JT
        oc = assets.multiplayer_outcome_4316d4
        self.assertEqual(oc(3, 0), {"branch": "draw_432e54", "ret": 1})
        self.assertEqual(oc(4, 1), {"branch": "tail_tabbutton", "ret": 1})
        self.assertEqual(oc(0x10003, 0)["branch"], "draw_432e54")
        self.assertEqual(oc(9, 7), {"branch": "tail_tabbutton", "ret": 7})
        mc = assets.mp_color_432e54
        self.assertEqual(mc(0, 0), 0)
        self.assertEqual(mc(0x500, 0), 0x2C)
        self.assertEqual(mc(0x500, 1), 0x41)
        self.assertEqual(mc(0x500, 2), 0x50)
        self.assertEqual(mc(0x500, 3), 0x62)
        self.assertEqual(mc(0x500, 4), 0x85)
        self.assertEqual(mc(0x500, 99), 0x85)

    def test_objphoto_431634(self):
        # slice 317: objphoto outcome chain + multitab
        oc = assets.objphoto_outcome_431634
        self.assertEqual(oc(4, 5, 1, 1, 1)["branch"], "early_ret0")
        self.assertEqual(oc(5, 0xFFFFFFFF, 0, 0, 0)["branch"], "early_ret0")
        self.assertEqual(oc(3, 0xFFFFFFFF, 0, 0, 0)["branch"], "ret0_nosel")
        self.assertEqual(oc(3, 5, 0, 0, 0)["branch"], "ret0_gate")
        self.assertEqual(oc(2, 5, 1, 0, 0)["branch"], "ret0_low")
        self.assertEqual(oc(3, 5, 1, 1, 0),
                         {"branch": "draw_448614", "ret": 1})
        self.assertEqual(oc(3, 5, 1, 0, 0)["branch"], "ret1_nodraw")
        self.assertEqual(oc(9, 5, 1, 0, 1)["branch"], "draw_405550")
        self.assertEqual(oc(9, 5, 1, 0, 0)["branch"], "ret1_nodraw")
        self.assertEqual(oc(7, 5, 1, 0, 0)["branch"], "ret0_other")
        mt = assets.multitab_43170c
        self.assertEqual(mt(6, 0x12345), {"store45e0f8": 0x2345,
                                          "ret": 0x12345})
        self.assertEqual(mt(7, 0x99), {"store45e0f8": 0, "ret": 1})
        self.assertEqual(mt(3, 0x99), {"store45e0f8": None, "ret": 0})

    def test_effect_431290(self):
        # slice 316: case/outcome/loads/cleanup/kindsrc/case16 gates
        cs = assets.effect_case_431290
        self.assertEqual((cs(3), cs(4), cs(5), cs(16)), (3, 4, 5, 16))
        self.assertIsNone(cs(6))
        oc = assets.effect_outcome_431290
        self.assertEqual(oc(3, 0xFFFFFFFF, 0x500)["ret"], 0)
        self.assertEqual(oc(3, 5, 0)["ret"], 0)
        self.assertEqual(oc(3, 5, 0x500)["ret"], 1)
        self.assertEqual(oc(16, 0, 0)["ret"], 1)
        self.assertEqual(oc(9, 0, 0)["ret"], 0)
        ld = assets.effect_loads_431290
        self.assertEqual(ld([1, 2, 3, 4, 5, 6]),
                         {0x4664A0: 1, 0x46649C: 2, 0x466498: 3,
                          0x466494: 4, 0x466490: 5, 0x46648C: 6,
                          0x4664A4: 0, 0x466488: 0x11})
        cl = assets.effect_cleanup_431290()
        self.assertEqual(cl["released_4411c4"],
                         [0x4664A0, 0x46649C, 0x466498, 0x466494,
                          0x466490, 0x46648C])
        self.assertEqual(cl["zeroed"][-1], 0x4664A4)
        ks = assets.effect_kindsrc_431290
        self.assertEqual(ks(1), 0x4664A0)
        self.assertEqual(ks(2), 0x466498)
        self.assertEqual(ks(3), 0x466494)
        self.assertEqual(ks(4), 0x466490)
        self.assertEqual(ks(6), 0x466490)
        self.assertEqual(ks(7), 0x46649C)
        self.assertEqual(ks(14), 0x46649C)
        self.assertEqual(ks(15), 0)
        self.assertEqual(ks(0), 0)
        g16 = assets.effect_case16_gates_431290
        self.assertEqual(g16(0, 1, 5, 0x500), "ret1_climb")
        self.assertEqual(g16(1, 0, 5, 0x500), "ret1_noimg")
        self.assertEqual(g16(1, 1, 0xFFFFFFFF, 0x500), "ret1_nosel")
        self.assertEqual(g16(1, 1, 5, 0), "ret1_nolookup")
        self.assertEqual(g16(1, 1, 5, 0x500), "draw_loop")

    def test_goaldisp_4311a0(self):
        # slice 315: case/outcome + case4 metrics
        cs = assets.goaldisp_case_4311a0
        self.assertEqual((cs(3), cs(4), cs(5)), (3, 4, 5))
        self.assertIsNone(cs(2))
        self.assertIsNone(cs(6))
        oc = assets.goaldisp_outcome_4311a0
        self.assertEqual(oc(3), {"case": 3, "ret": 1, "clear_44e670": True})
        self.assertEqual(oc(4), {"case": 4, "ret": 1, "clear_44e670": False})
        self.assertEqual(oc(5)["clear_44e670"], True)
        self.assertEqual(oc(9), {"case": None, "ret": 0,
                                 "clear_44e670": False})
        c4 = assets.goaldisp_case4_4311a0
        self.assertEqual(c4(1000, 30, 12),
                         {"g466318": 33, "g466314": 396})
        self.assertEqual(c4((-1000) & 0xFFFFFFFF, 30, 12),
                         {"g466318": (-33) & 0xFFFFFFFF,
                          "g466314": (-396) & 0xFFFFFFFF})

    def test_minimap_drawmath_432024(self):
        # slice 314: scale rects + gates + pulse + expand
        args = (0x00640000, 0x00320000, 25, 0x005A0000, 0x001E0000, 10)
        self.assertEqual(assets.minimap_scale_432024(*args), (49, 29, 2, 2))
        self.assertEqual(assets.minimap_scale_432160(*args), (50, 30, 2, 2))
        gt = assets.minimap_432024_gates
        self.assertEqual(gt(1, 1), "end_first")
        self.assertEqual(gt(0, 1), "end_second")
        self.assertEqual(gt(0, 0), "proceed")
        pu = assets.minimap_pulse_432024
        self.assertEqual(pu(1000, 1000, 7, 7), {"q3": 15, "branch": "expand"})
        self.assertEqual(pu(1000, 1000, 7, 8)["branch"], "end_sel")
        self.assertEqual(pu(0, 2900, 7, 7)["branch"], "end_range")
        self.assertEqual(pu(1000, 0, 7, 7)["branch"], "end_range")
        self.assertEqual(assets.minimap_rect_expand_432024((10, 20, 2, 2), 3),
                         (7, 17, 8, 8))

    def test_modewalk_41729c(self):
        # slice 313: mode walk + callback gates + draw gate
        mw = assets.mode_walk_41729c
        ent = [(0xA, 0), (0xB, 1), (0xC, 2)]
        self.assertEqual(mw(0, ent), [0xA])
        self.assertEqual(mw(1, ent), [0xB])
        self.assertEqual(mw(2, ent), [0xA, 0xB, 0xC])
        self.assertEqual(mw(0x10001, ent), [0xB])
        self.assertEqual(mw(0, []), [])
        cg = assets.minimap_cb_gate_431fd8
        self.assertEqual(cg(0, "432160"), "skip")
        self.assertEqual(cg(1, "432160"), "call_432160")
        self.assertEqual(cg(0x10000, "432024"), "skip")
        dg = assets.unit_draw_gate_432160
        self.assertEqual(dg(0, 1, 1, 1), "end1")
        self.assertEqual(dg(1, 1, 0, 0), "end2")
        self.assertEqual(dg(1, 0, 1, 0), "end3")
        self.assertEqual(dg(1, 0, 0, 1), "end4")
        self.assertEqual(dg(1, 0, 0, 0), "draw")

    def test_minimap_drawcases_431f24(self):
        # slice 312: draw case call sequences + mode store
        cc = assets.minimap_drawcase_calls_431f24
        self.assertEqual(cc(0), [("41729c", 0, 0x432024), ("tail_431dfc",)])
        self.assertEqual(cc(1), [("41c768_walk", 0x432160), ("tail_431dfc",)])
        self.assertEqual(cc(2), [("41729c", 1, 0x432024), ("tail_431dfc",)])
        self.assertEqual(cc(5), [("41729c", 2, 0x432024), ("tail_431dfc",)])
        self.assertEqual(cc(6), [("41729c", 0, 0x432024),
                                 ("41729c", 1, 0x432024),
                                 ("41c768_walk", 0x432160),
                                 ("tail_431dfc",)])
        self.assertEqual(cc(7), [("41c768_walkpair", 0x431FD8, 0x431FF8),
                                 ("41729c", 2, 0x431FF8),
                                 ("tail_431dfc",)])
        self.assertEqual(cc(3), [("tail_431dfc",)])
        self.assertEqual(cc(99), [("tail_431dfc",)])
        self.assertEqual(assets.minimap_mode_store_431d38(1, 2, 3),
                         {0x4664E4: 1, 0x4664DC: 2, 0x4664E8: 3})

    def test_minimap_callees_431f24(self):
        # slice 311: draw parity/JT + init stores + cleanup
        pd = assets.minimap_draw_parity_431f24
        self.assertEqual(pd(0), {"new_counter": 1, "path": "odd_431d4c_only"})
        self.assertEqual(pd(1), {"new_counter": 2, "path": "even_blit"})
        self.assertEqual(pd(0xFFFFFFFF)["path"], "even_blit")
        dc = assets.minimap_drawcase_431f24
        self.assertEqual(dc(0), "case0_431f9f")
        self.assertEqual(dc(3), "end_431fcd")
        self.assertEqual(dc(6), "case6_431f6a")
        self.assertIsNone(dc(8))
        ini = assets.minimap_init_431b70
        self.assertEqual(ini(0x500, 0, 0x99)["branch"], "assert_44ad44_end")
        r = ini(0x500, 0x77, 0x99)
        self.assertEqual((r["branch"], r["stores"][0x4664D0],
                          r["stores"][0x4664C4]), ("continue", 0x99, 0x500))
        cl = assets.minimap_cleanup_431cb4
        self.assertEqual(cl(1, 0, 1),
                         {"released_449d6c": [0x4664D4, 0x4664C8],
                          "zeroed": [0x4664E0, 0x4664D4, 0x4664C8],
                          "always": ("4411c4_e0", "443d84_d0", "4409c8_d8")})
        self.assertEqual(cl(0, 0, 0)["released_449d6c"], [])

    def test_minimap_42dacc(self):
        # slice 310: minimap case/ret/bitcall
        cs = assets.minimap_case_42dacc
        self.assertEqual(cs(3), "draw_42db3d")
        self.assertEqual(cs(4), "case4_42daee")
        self.assertEqual(cs(5), "case5_42dafa")
        self.assertEqual(cs(6), "ret0")
        self.assertEqual(cs(8), "case8_42db1e")
        self.assertEqual(cs(10), "case10_42db2a")
        self.assertIsNone(cs(11))
        self.assertIsNone(cs(2))
        rt = assets.minimap_ret_42dacc
        self.assertEqual((rt(3), rt(6), rt(7), rt(9), rt(99)), (1, 0, 0, 1, 0))
        bc = assets.minimap_bitcall_42dacc
        self.assertEqual(bc(9, 1), {"call_432224": True, "then": "447a7c"})
        self.assertEqual(bc(9, 0), {"call_432224": False, "then": "447a7c"})
        self.assertEqual(bc(10, 3), {"call_432224": True, "then": "ret1"})
        self.assertEqual(bc(10, 0), {"call_432224": False, "then": "ret1"})
        self.assertIsNone(bc(3, 1))

    def test_treefind_4482b4(self):
        # slice 309: default obj + word0 + preorder tree find
        self.assertEqual(assets.default_obj2_448114(0x461EF8), 0x461EF8)
        self.assertEqual(assets.obj_word0_4482e4(0x123456), 0x3456)
        tf = assets.tree_find_4482b4
        def nd(i, w, ch=None):
            return {"id": i, "word0": w, "children": ch or []}
        tree = nd(0x100, 0x10, [nd(0x200, 0x11, [nd(0x300, 0x12)]),
                                nd(0x400, 0x13)])
        self.assertEqual(tf(0x10, tree), 0x100)
        self.assertEqual(tf(0x12, tree), 0x300)
        self.assertEqual(tf(0x13, tree), 0x400)
        self.assertEqual(tf(0x99, tree), 0)
        self.assertEqual(tf(0x10012, tree), 0)
        self.assertEqual(tf(0x12, nd(0x900, 0x12)), 0x900)
        dup = nd(0x100, 0x12, [nd(0x200, 0x12)])
        self.assertEqual(tf(0x12, dup), 0x100)
        deep = nd(1, 0x10, [nd(2, 0x11, [nd(3, 0x12)]), nd(4, 0x12)])
        self.assertEqual(tf(0x12, deep), 3)

    def test_tabinit_params_42d761(self):
        # slice 308: kind param table + field stores
        tp = assets.tabinit_params_42d761
        self.assertEqual(tp(0x21), {"arg114": 0x10, "cbmp_id": 0x2B6F})
        self.assertEqual(tp(0x22), {"arg114": 0x11, "cbmp_id": 0x2B6D})
        self.assertEqual(tp(0x23), {"arg114": 0x14, "cbmp_id": 0x2B71})
        self.assertEqual(tp(0x26), {"arg114": 0x17, "cbmp_id": 0x2B77})
        self.assertEqual(tp(0x27), {"arg114": 0x18, "cbmp_id": None})
        self.assertEqual(tp(0x171), {"arg114": 0x19, "cbmp_id": None})
        self.assertEqual(tp(0x173), {"arg114": 0x2A, "cbmp_id": None})
        self.assertEqual(tp(0x29), {"arg114": 0x1B, "cbmp_id": None})
        self.assertIsNone(tp(0x28))
        self.assertIsNone(tp(0x172))
        tf = assets.tabinit_fields_42d761
        self.assertEqual(tf(0x23, 0x111, 0x222),
                         {"off0": 0x222, "off4": 0x111})
        self.assertEqual(tf(0x27, 0x111, 0x222),
                         {"off0": 0, "off4": 0x111})
        self.assertIsNone(tf(0x99, 0x111, 0x222))

    def test_tabbutton_42d6e0(self):
        # slice 307: case/outcome + init kind ranges
        cs = assets.tabbutton_case_42d6e0
        self.assertEqual(cs(5), "clean_42d970")
        self.assertEqual(cs(9), "act_42d9a6")
        self.assertEqual(cs(18), "act_42d9a6")
        self.assertEqual(cs(3), "click_42da69")
        self.assertEqual(cs(4), "init_42d72a")
        self.assertIsNone(cs(6))
        self.assertIsNone(cs(2))
        self.assertIsNone(cs(0x10006))
        oc = assets.tabbutton_outcome_42d6e0
        self.assertEqual(oc(6, 1, True)["ret"], 0)
        self.assertEqual(oc(3, 0, True)["ret"], 0)
        self.assertEqual(oc(3, 0x500, True)["ret"], 1)
        self.assertEqual(oc(4, 0, False)["ret"], 0)
        self.assertEqual(oc(4, 0, True)["ret"], 1)
        self.assertEqual(oc(5, 0, False)["ret"], 1)
        self.assertEqual(oc(9, 0, True)["ret"], 0)
        self.assertEqual(oc(18, 1, True)["ret"], 1)
        kd = assets.tabinit_kind_42d761
        self.assertEqual(kd(0x21), "cbmp2b6f_42d7ce")
        self.assertEqual(kd(0x22), "cbmp2b6d_42d7f9")
        self.assertEqual(kd(0x23), "case_42d824")
        self.assertEqual(kd(0x26), "case_42d8a5")
        self.assertEqual(kd(0x170), "case_42d910")
        self.assertEqual(kd(0x173), "case_42d930")
        self.assertEqual(kd(0x20), "ret1_none")
        self.assertEqual(kd(0x28), "ret1_none")
        self.assertEqual(kd(0x174), "ret1_none")

    def test_master_list_46555c(self):
        # slice 306: head info/accessor + insert/remove/walk/best
        self.assertEqual(assets.master_head_info_41b8f0(),
                         {"head": 0x465554, "flags": 4,
                          "first_field": 0x46555C, "last_field": 0x465560,
                          "count_field": 0x465564,
                          "sibling_heads": (0x46556C, 0x46553C, 0x465580)})
        self.assertEqual(assets.master_head_ptr_41cc9c(), 0x465554)
        ins = assets.list_insert_tail_44e2d8
        self.assertEqual(ins(0, 0x77), {"ret": 0, "stored": None})
        self.assertEqual(ins(0x500, 0x77), {"ret": 1, "stored": 0x77})
        rm = assets.list_remove_data_44e804
        self.assertEqual(rm([0xA, 0xB, 0xC], 0xB), {"ret": 1, "index": 1})
        self.assertEqual(rm([0xA, 0xB, 0xA], 0xA), {"ret": 1, "index": 0})
        self.assertEqual(rm([0xA], 0x9), {"ret": 0, "index": None})
        self.assertEqual(rm([], 0xA), {"ret": 0, "index": None})
        self.assertEqual(assets.master_walk_41c766([0xA, 0xB]), [0xA, 0xB])
        mb = assets.master_best_41c78a
        self.assertEqual(mb([(0xA, 0, 50), (0xB, 1, 10), (0xC, 0, 30),
                             (0xD, 0, -1), (0xE, 0, 30)]),
                         {"best_data": 0xC, "best_score": 30})
        self.assertEqual(mb([]), {"best_data": 0, "best_score": 0x7FFFFFFF})

    def test_unit_lookup_41f064(self):
        # slice 305: nth qualifying lookup + count
        lk = assets.unit_lookup_41f064
        ent = [(0xA, 1, 0), (0xB, 1, 0)]
        self.assertEqual(lk(0, ent), 0xA)
        self.assertEqual(lk(1, ent), 0xB)
        self.assertEqual(lk(5, ent), 0xB)
        self.assertEqual(lk(0, [(0xA, 0, 0), (0xB, 1, 1), (0xC, 2, 0)]), 0xC)
        self.assertEqual(lk(0, []), 0)
        self.assertEqual(lk(0xFFFFFFFF, ent), 0xB)
        ct = assets.unit_count_41f09c
        ent2 = [(0xA, 0, 0), (0xB, 1, 0), (0xC, 1, 1)]
        self.assertEqual(ct(0, ent2), 2)
        self.assertEqual(ct(1, ent2), 1)
        self.assertEqual(ct(0x10000, ent2), 2)
        self.assertEqual(ct(0, []), 0)

    def test_unit_getters_41d064(self):
        # slice 304: charge/word getters + clamp-set
        self.assertEqual(assets.unit_charge_get_41d080(0x12345678), 0x12345678)
        self.assertEqual(assets.unit_word46_get_41d058(0x1FFFF), 0xFFFF)
        self.assertEqual(assets.unit_word48_get_41d084(0x10042), 0x42)
        cl = assets.unit_charge_clamp_41d064
        self.assertEqual(cl(50, 100, 50, 0x99),
                         {"value": 50, "changed": False, "ret": None})
        self.assertEqual(cl(150, 100, 50, 0x99),
                         {"value": 100, "changed": True, "ret": 0x99})
        self.assertEqual(cl((-5) & 0xFFFFFFFF, 100, 0, 0x99),
                         {"value": 0xFFFFFFFB, "changed": True, "ret": 0x99})
        self.assertEqual(cl(100, 100, 100, 0x99)["changed"], False)

    def test_charges_42d1b8(self):
        # slice 303: case/global/gates/pct/word adjust
        cs = assets.charges_case_42d1b8
        self.assertEqual((cs(3), cs(4), cs(5)), (3, 4, 5))
        self.assertIsNone(cs(2))
        self.assertIsNone(cs(6))
        gs = assets.charges_global_store_42d1b8
        self.assertEqual(gs(4, 0x77, 0x11), 0x77)
        self.assertEqual(gs(5, 0x77, 0x11), 0)
        self.assertEqual(gs(5, 0x77, 0), 0)
        self.assertEqual(gs(3, 0x77, 0x11), 0x11)
        gt = assets.charges_case3_gates_42d1b8
        self.assertEqual(gt(0xFFFFFFFF, 5, 5), 0)
        self.assertEqual(gt(0x500, 0, 5), 0)
        self.assertEqual(gt(0x500, 5, 0), 0)
        self.assertEqual(gt(0x500, 5, 5), 1)
        self.assertEqual(assets.charges_pct_42d1b8(100, 125, 200, 4, 0x00320000),
                         (31, 19))
        self.assertEqual(assets.charges_pct_42d1b8((-100) & 0xFFFFFFFF, 0, 100, 8, 0x00320000),
                         (2, 48))
        self.assertEqual(assets.charges_word_adjust_42d1b8(0x1234, 27),
                         (27, 0x1219))

    def test_device_abs_450acc(self):
        # slice 302: absolute clamp/set/get
        cl = assets.device_clamp_450acc
        self.assertEqual(cl(-20000), -10000)
        self.assertEqual(cl(-10000), -10000)
        self.assertEqual(cl(-5000), -5000)
        self.assertEqual(cl(0), 0)
        self.assertEqual(cl(5000), 0)
        self.assertEqual(cl(0x7FFFFFFF), 0)
        st = assets.device_set_450acc
        self.assertEqual(st(0x1234, 0, 0x77),
                         {"arg": 0x1234, "ret": 0x1234})
        self.assertEqual(st((-20000) & 0xFFFFFFFF, 1, 0x77),
                         {"arg": (-10000) & 0xFFFFFFFF, "ret": 0x77})
        self.assertEqual(st(5, 1, 0)["arg"], 0)
        gt = assets.device_get_450afc
        self.assertEqual(gt(0, 0x555), 0)
        self.assertEqual(gt(1, 0x555), 0x555)
        self.assertEqual(gt(0x10000, 0x555), 0)

    def test_dynbar_430bc0(self):
        # slice 301: case/ret/mult/clamp9/pct9/sound9/case8
        cs = assets.dynbar_case_430bc0
        self.assertEqual(cs(3), "pct_430c3a")
        self.assertEqual(cs(4), "load_430bee")
        self.assertEqual(cs(6), "ret0")
        self.assertEqual(cs(8), "case8_430d7e")
        self.assertEqual(cs(10), "case9_430cc2")
        self.assertIsNone(cs(11))
        self.assertIsNone(cs(2))
        rt = assets.dynbar_ret_430bc0
        self.assertEqual((rt(3), rt(6), rt(9), rt(19)), (1, 0, 1, 0))
        pm = assets.dynbar_pct_mult_430bc0
        self.assertEqual(pm(0x2B8E, 250, 250, 7), 7)
        self.assertEqual(pm(0x2B8F, 250, 0, 7), 112)
        self.assertEqual(pm(0x2B91, 0, (-250) & 0xFFFFFFFF, 7), 88)
        self.assertEqual(pm(0x3000, 250, 250, 7), 7)
        cl = assets.dynbar_clamp9_430cc2
        self.assertEqual(cl(0xFFFB0000, 0x000A0000), 0)
        self.assertEqual(cl(0x00320000, 0x000A0000), 9)
        self.assertEqual(cl(0x00050000, 0x000A0000), 5)
        self.assertEqual(assets.dynbar_pct9_430cc2(10, 0x00640000), 10)
        self.assertEqual(assets.dynbar_pct9_430cc2(9, 0x00090000), 108)
        self.assertEqual(assets.dynbar_sound9_430cc2(0x2B8F, 25),
                         ("423060", -1500))
        self.assertEqual(assets.dynbar_sound9_430cc2(0x2B91, 25),
                         ("450acc", -1500))
        self.assertIsNone(assets.dynbar_sound9_430cc2(0x2B8E, 25))
        self.assertIsNone(assets.dynbar_sound9_430cc2(0x3000, 25))
        self.assertEqual(assets.dynbar_case8_word_430bc0(0x12345), 0x2345)

    def test_statictext_43b1f4(self):
        # slice 300: case/ret/fontid/case3 branches
        cs = assets.statictext_case_43b1f4
        self.assertEqual(cs(3), 3)
        self.assertEqual(cs(4), 4)
        self.assertIsNone(cs(2))
        self.assertIsNone(cs(5))
        self.assertEqual(cs(0x10003), 3)
        rt = assets.statictext_ret_43b1f4
        self.assertEqual((rt(3), rt(4), rt(0), rt(5)), (1, 1, 0, 0))
        self.assertEqual(assets.statictext_fontid_43b1f4(0), 0x3AA6)
        self.assertEqual(assets.statictext_fontid_43b1f4(0x1234), 0x1234)
        self.assertEqual(assets.statictext_fontid_43b1f4(0x100000000), 0x3AA6)
        c3 = assets.statictext_case3_43b1f4
        self.assertEqual(c3(0, 65, 0x99), {"branch": "ret1_null"})
        self.assertEqual(c3(0x500, 0, 0x99), {"branch": "ret1_empty"})
        self.assertEqual(c3(0x500, 65, 0x99),
                         {"branch": "draw_43af40", "ebx_obj40": 0x99})

    def test_drain_rows_4423a4(self):
        # slice 299: row bases/ptrs/count
        self.assertEqual(assets.drain_dst_base_4423a4(2, 0x100, 0x5000), 0x5200)
        self.assertEqual(assets.drain_dst_base_4423a4(0, 0x100, 0x5000), 0x5000)
        self.assertEqual(
            assets.drain_src_base_4423a4(2, 0x000A0000, 5, 0x100, 0x8000),
            0x8C05)
        self.assertEqual(assets.drain_row_ptrs_4423a4(0x5200, 0x8C05, 7),
                         (0x8C0C, 0x5207))
        self.assertEqual(assets.drain_row_ptrs_4423a4(0x5200, 0x8C05, 0x10007),
                         (0x8C0C, 0x5207))
        rw = assets.drain_rows_4423a4
        self.assertEqual(rw(0x00030000), 3)
        self.assertEqual(rw(0), 0)
        self.assertEqual(rw(0xFFFF0000), 0)

    def test_drain_4423a4(self):
        # slice 298: drain entry + row dwords + recycle walk
        en = assets.drain_entry_4423a4
        self.assertEqual(en(False, 5), "exit")
        self.assertEqual(en(True, 0), "tail")
        self.assertEqual(en(True, 0x10000), "tail")
        self.assertEqual(en(True, 7), "loop")
        dw = assets.drain_node_dwords_4423a4
        self.assertEqual(dw(10, 13), 1)   # (3+1)>>2
        self.assertEqual(dw(0, 0), 0)     # 1>>2
        self.assertEqual(dw(0, 7), 2)     # 8>>2
        self.assertEqual(dw(10, 9), 0)    # wrap+1 -> 0
        rc = assets.drain_recycle_4423a4
        self.assertEqual(rc(0x4697B0), "pool_push")
        self.assertEqual(rc(0x4714AF), "pool_push")
        self.assertEqual(rc(0x4714B0), "free_44dc8c")
        self.assertEqual(rc(0x4697AF), "free_44dc8c")
        self.assertEqual(rc(0), "free_44dc8c")
        self.assertEqual(assets.drain_walk_4423a4([0x4697B0, 0x5000]),
                         {"visited": 2,
                          "recycled": ["pool_push", "free_44dc8c"]})
        self.assertEqual(assets.drain_walk_4423a4([]),
                         {"visited": 0, "recycled": []})

    def test_dirty_surface_461d88(self):
        # slice 297: dirty word gate/mark + surface swap/pool/init
        gt = assets.dirty_word_gate_461d88
        self.assertEqual(gt(0), "insert")
        self.assertEqual(gt(1), "clear_skip")
        self.assertEqual(gt(0x10000), "insert")
        self.assertEqual(gt(0xFFFF), "clear_skip")
        self.assertEqual(assets.dirty_mark_4420ec(), 1)
        self.assertEqual(assets.surface_swap_442374(1, 2, 3, 4), (2, 1, 4, 3))
        self.assertEqual(assets.surface_swap_442374(0x10, 0x20, 0x30, 0x40),
                         (0x20, 0x10, 0x40, 0x30))
        self.assertEqual(assets.dirty_pool_range_440a85(),
                         {"base": 0x4697B0, "end": 0x4714B0, "nodes": 4000,
                          "links": 0xF9F, "head_global": 0x461D8C})
        self.assertEqual(assets.surface_globals_init_440a7a(0x111, 0x222),
                         {0x4714C4: 0x111, 0x4714B0: 0x222,
                          0x461D8C: 0x4697B0, 0x4714F0: 0x4714DC,
                          0x4714B4: 0x4714C8})

    def test_stdbutton_cases296_43b2fc(self):
        # slice 296: cases 3/12/13/8/16 flag routes
        self.assertEqual(assets.stdbutton_case3_43b2fc(),
                         {"call": "43b264_draw", "then": "ret_local"})
        c12 = assets.stdbutton_case12_43b2fc
        self.assertEqual(c12(1, 1, 0, 0, 0, 0, 0)["tail"], "set16_draw_ret")
        self.assertEqual(c12(1, 0, 0, 0, 0, 0, 0)["tail"], "ret_local")
        self.assertEqual(c12(1, 1, 1, 0, 0, 0, 0)["tail"], "ret_local")
        r = c12(0, 0, 0, 1, 8, 0x500, 0)
        self.assertEqual((r["snd_422988"], r["tail"]), (True, "44684c_446028_ret"))
        self.assertEqual(c12(0, 0, 0, 0, 0, 0x500, 0)["tail"], "ret_local")
        self.assertEqual(c12(0, 0, 0, 1, 0, 0x500, 1)["tail"], "ret_local")
        self.assertEqual(c12(0, 0, 0, 1, 0, 0, 0)["snd_422988"], False)
        r0 = c12(0, 0, 0, 0, 8, 0x500, 0)
        self.assertEqual((r0["snd_422988"], r0["set1a"], r0["tail"]),
                         (False, False, "ret_local"))
        c13 = assets.stdbutton_case13_43b2fc
        self.assertEqual(c13(0, 0, 0x500, 1)["tail"], "ret_local_nodraw")
        self.assertEqual(c13(1, 0, 0x500, 1)["tail"], "446844_ret")
        self.assertEqual(c13(0, 1, 0, 1)["tail"], "ret_local")
        self.assertEqual(c13(0, 1, 0x500, 0)["tail"], "ret_local")
        c8 = assets.stdbutton_case8_43b2fc
        self.assertEqual(c8(1, 1, 1, 0),
                         {"draw_clear16": True, "call_43b788": True,
                          "clear18": True, "tail": "ret_local"})
        self.assertEqual(c8(0, 1, 1, 1)["call_43b788"], False)
        self.assertEqual(c8(0, 0, 0, 1)["tail"], "4480e0")
        c16 = assets.stdbutton_case16_43b2fc
        self.assertEqual(c16(1, 1, 0), {"call_43b788": True,
                                        "timer_448080": 0xC8})
        self.assertEqual(c16(1, 1, 2)["timer_448080"], 0x46)
        self.assertEqual(c16(0, 1, 0)["call_43b788"], False)

    def test_stdbutton_cases_43b2fc(self):
        # slice 295: case5 cleanup + case9 flags + case18 + draw source
        c5 = assets.stdbutton_case5_cleanup_43b2fc
        self.assertEqual(c5(1, 0, 1, 0),
                         {"released_4411c4": [6, 0xE],
                          "released_4452fc": False,
                          "zeroed": [6, 0xE],
                          "then": ("free_44dc8c", "448584_zero", "4480e0")})
        r = c5(0, 0, 0, 0x99)
        self.assertEqual((r["released_4411c4"], r["released_4452fc"],
                          r["zeroed"]), ([], True, [0x12]))
        c9 = assets.stdbutton_case9_43b2fc
        self.assertEqual(c9(1, 0), {"draw_43b264": True,
                                    "set_words16_18": True,
                                    "tail": "ret_local"})
        self.assertEqual(c9(0, 1), {"draw_43b264": False,
                                    "set_words16_18": False,
                                    "tail": "788_8080"})
        self.assertEqual(c9(3, 3)["tail"], "788_8080")
        self.assertEqual(assets.stdbutton_case18_43b2fc(0xABC),
                         {"call": "43b788", "edx": 0xABC})
        ds = assets.draw_source_43b264
        self.assertEqual(ds(1, 0xA0, 0, 0xE0, 0x60), ("A", 0xA0))
        self.assertEqual(ds(1, 0, 1, 0xE0, 0x60), (None, 0))
        self.assertEqual(ds(0, 0xA0, 1, 0xE0, 0x60), ("E", 0xE0))
        self.assertEqual(ds(0, 0xA0, 0, 0xE0, 0x60), ("6", 0x60))
        self.assertEqual(ds(0, 0, 1, 0, 0), (None, 0))

    def test_stdbutton_43b2fc(self):
        # slice 294: gate/case/outcome + word4 init fields
        gt = assets.stdbutton_gate_43b2fc
        self.assertEqual(gt(4, 0), "dispatch")
        self.assertEqual(gt(0x10004, 0), "dispatch")
        self.assertEqual(gt(5, 0), "ret0_gate")
        self.assertEqual(gt(5, 0x1234), "dispatch")
        cs = assets.stdbutton_case_43b2fc
        self.assertEqual(cs(4), "init_43b346")
        self.assertEqual(cs(3), "case_43b49e")
        self.assertEqual(cs(18), "case_43b66b")
        self.assertEqual(cs(6), "default_ret0")
        self.assertEqual(cs(17), "default_ret0")
        self.assertIsNone(cs(19))
        self.assertIsNone(cs(2))
        oc = assets.stdbutton_outcome_43b2fc
        self.assertEqual(oc(5, 0, 1), {"outcome": "ret0_gate", "ret": 0})
        self.assertEqual(oc(6, 9, 1), {"outcome": "ret0_default", "ret": 0})
        self.assertEqual(oc(19, 9, 1), {"outcome": "ret0_default", "ret": 0})
        self.assertEqual(oc(4, 0, 1), {"outcome": "case", "ret": 1})
        f = assets.stdbutton_init_fields_43b2fc
        self.assertEqual(f(0x1234, 0, 0, 0, 0, 0, 0, 0, 0),
                         {"w4": 0x1234, "has6": False, "has_a": False,
                          "has_e": False, "has_12": False})
        self.assertEqual(f(0x9, 1, 0, 1, 0x77, 0xA0, 0, 0xC0, 0),
                         {"w4": 9, "has6": True, "has_a": False,
                          "has_e": True, "has_12": True, "v6": 0xA0,
                          "ve": 0xC0, "w1c": 1, "v12": 0})

    def test_staticbar_42d454(self):
        # slice 293: case/ret/kind/scale/clamp/percent
        cs = assets.staticbar_case_42d454
        self.assertEqual(cs(3), 3)
        self.assertEqual(cs(4), 4)
        self.assertEqual(cs(5), 5)
        self.assertIsNone(cs(2))
        self.assertIsNone(cs(6))
        self.assertEqual(cs(0x10004), 4)
        rt = assets.staticbar_ret_42d454
        self.assertEqual((rt(3), rt(4), rt(5), rt(2), rt(6)), (1, 1, 1, 0, 0))
        kd = assets.staticbar_kind_42d454
        self.assertEqual(kd(0x2BA2), 0)
        self.assertEqual(kd(0x2BA5), 3)
        self.assertIsNone(kd(0x2BA6))
        self.assertIsNone(kd(0x2BA1))
        self.assertEqual(assets.staticbar_case0_scale_42d454(7), 70)
        cl = assets.staticbar_clamp_pct_42d454
        self.assertEqual(cl(150), 100)
        self.assertEqual(cl(100), 100)
        self.assertEqual(cl(0xFFFFFFFB), 0xFFFFFFFB)
        pw = assets.staticbar_pct_word_42d454
        self.assertEqual(pw(0x00320000, 50), 25)      # 50*50/100
        self.assertEqual(pw(0xFFCE0000, 50), 0xFFE7)  # -25
        self.assertEqual(pw(0x00210000, 10), 3)       # 33*10/100 trunc
        self.assertEqual(pw(0xFFE70000, 10), 0xFFFE)  # -250/100 trunc -2

    def test_decoder_usage_44f258(self):
        # slice 292: decoder select + call args (only call sites in Ei.exe)
        fn = assets.decoder_fn_44f258
        self.assertEqual(fn(0), "direct_44f2c8")
        self.assertEqual(fn(1), "lz_44f9c4")
        self.assertEqual(fn(2), "rle_44f7cc")
        self.assertEqual(fn(3), "skipcopy_44f6c4")
        self.assertEqual(fn(None), "report_2711")
        da = assets.decoder_call_args_44f258
        self.assertEqual(da(1, 0x1000, 0x2000, 0, 0x900, 0x3000),
                         {"fn": "lz_44f9c4", "eax_dst": 0x3000,
                          "ebx": 0x1000, "edx_src": 0x2000})
        self.assertEqual(da(2, 0x1000, 0x2000, 0, 0x900, 0x3000)["fn"],
                         "rle_44f7cc")
        self.assertEqual(da(3, 0x1000, 0x2000, 0x40, 0x900, 0x3000),
                         {"fn": "skipcopy_44f6c4", "eax_src": 0x2040,
                          "ebx_dst": 0x3000, "ecx_size": 0x900,
                          "edx_budget": 0xFC0, "stack_args": [0]})
        self.assertEqual(da(0, 1, 2, 3, 4, 5), {"fn": "direct_44f2c8"})
        self.assertEqual(da(None, 1, 2, 3, 4, 5), {"fn": "report_2711"})

    def test_deep_dest_447bc8(self):
        # slice 291: deep pack destinations + block12 byte + word6 leaf
        dd = assets.deep_dest_words_447bc8
        self.assertEqual(dd(0x00140000, 0x001E0000, 0x00050000, 0x00070000),
                         (15, 23))
        self.assertEqual(dd(0, 0, 0x00050000, 0x00070000), (0xFFFB, 0xFFF9))
        self.assertEqual(dd(0xFFFB0000, 0, 0, 0), (0xFFFB, 0))
        b12 = assets.deep_block12_apply_447bc8
        self.assertEqual(b12(0xFE, 1), 0xFF)
        self.assertEqual(b12(0xFF, 0), 0xFE)
        self.assertEqual(b12(0x55, 0x10000), 0x54)
        self.assertEqual(b12(0x55, 2), 0x55)
        self.assertEqual(assets.word6_leaf_dest_447b5c(0x00050000, 0x00070000),
                         (0xFFFB, 0xFFF9))

    def test_tail_447de8(self):
        # slice 290: tail block/apply args + filtered walk
        self.assertEqual(assets.tail_block_word_447de8(3), 3)
        self.assertEqual(assets.tail_block_word_447de8(0x10003), 3)
        self.assertEqual(assets.tail_apply_447de8(0x500, 3, 1, 0x77),
                         {"obj": 0x500, "word0": 3, "mask": 1, "ret": 0x77})
        fw = assets.filtered_walk_447e18
        self.assertEqual(fw([0x600], [1]),
                         {"calls": 1, "ret": 1, "stopped_by": "ax1"})
        self.assertEqual(fw([0x600, 0], [0, 1]),
                         {"calls": 2, "ret": 1, "stopped_by": "ax1"})
        self.assertEqual(fw([0x600, 0], [0, 0]),
                         {"calls": 2, "ret": 0, "stopped_by": "null_parent"})
        self.assertEqual(fw([], [0x10001])["stopped_by"], "ax1")
        self.assertEqual(fw([0x600], [0, 0x1234]),
                         {"calls": 2, "ret": 0x1234,
                          "stopped_by": "null_parent"})

    def test_refresh_447030(self):
        # slice 289: head pack + mode + halve/center cases + tail/clip
        hp = assets.refresh_head_pack_447030
        self.assertEqual(hp(10, 7, 5, 3, 0x00090000, 0xFFFD0000),
                         (15, 10, 9, 0xFFFD))
        md = assets.refresh_mode_447030
        self.assertIsNone(md(0))
        self.assertEqual(md(1), 1)
        self.assertEqual(md(8), 8)
        self.assertIsNone(md(9))
        self.assertEqual(md(0x10001), 1)
        hv = assets.refresh_halve_hi_447030
        self.assertEqual(hv(0x000A0000), 5)
        self.assertEqual(hv(0xFFFD0000), -1)  # -3 trunc, not floor -2
        self.assertEqual(hv(0x00050000), 2)
        self.assertEqual(assets.refresh_add_word_447030(0xFFFF, 1), 0)
        self.assertEqual(
            assets.refresh_halve_x_447030(0x000A0000, 0x00140000), 25)
        self.assertEqual(
            assets.refresh_center_x_447030(0x000A0000, 0x00040000,
                                           0x00140000), 23)
        self.assertEqual(
            assets.refresh_case8_y_447030(0x00080000, 0x00020000,
                                          0x001E0000), 33)
        td = assets.refresh_tail_decision_447030
        self.assertEqual(td(0, 0), "assert")
        self.assertEqual(td(0x10000, 0), "assert")
        self.assertEqual(td(1, 1), "ret0")
        self.assertEqual(td(1, 0), "clip")
        ca = assets.refresh_clip_adjust_447030
        self.assertEqual(ca((100, 50, 4, 6), 10, 10, 50, 50, 30, 20, 10, 10),
                         (80, 40, 44, 46))

    def test_sortkey_writers_413bd8(self):
        # slice 235: +0xcc producers + +0x11a tie byte
        self.assertEqual(assets.spawn_kind_word_cc_413bd8(5), 5)
        self.assertEqual(assets.spawn_kind_word_cc_413bd8(0x105), 0x105)
        self.assertEqual(assets.spawn_kind_word_cc_413bd8(0x1FFFF), 0xFFFF)
        self.assertEqual(assets.clone_kind_word_cc_43d729(11), 11)
        self.assertEqual(assets.clone_kind_word_cc_43d729(0x1000B), 0x0B)
        # byte-mutant discriminator (word-wide mov @0x43d722)
        self.assertEqual(assets.clone_kind_word_cc_43d729(0x1FF), 0x1FF)
        gs = assets.kind_word_guarded_set_41a97a
        self.assertEqual(gs(9, 5), 9)       # kind 9 sticky
        self.assertEqual(gs(3, 5), 5)
        self.assertEqual(gs(0x10009, 5), 9)  # u16 compare
        ts = assets.tie_word_cond_set1_41412f
        self.assertEqual(ts(7, True), 7)
        self.assertEqual(ts(7, False), 1)
        self.assertEqual(ts(0, False), 1)
        writers = assets.UNIT_SORTKEY_WRITERS_413B28
        self.assertEqual(len(writers), 7)
        self.assertEqual(writers[0x41A97A], "cc_guarded_si")
        self.assertEqual(writers[0x415B1A], "tie_set1_gated")

    def test_list_heads_44e1a0(self):
        # slice 236: head init/alloc + global census
        init = assets.list_head_init_44e1a0
        self.assertEqual(init(4), {0: 4, 4: 0, 8: 0, 12: 0, 16: 0})
        self.assertEqual(init(0x15)[0], 0x15)
        al = assets.list_head_alloc_44e1bc
        r = al(4, 0x1000)
        self.assertTrue(r["success"])
        self.assertEqual(r["head"], 0x1000)
        self.assertEqual(r["fields"], init(4))
        self.assertEqual(al(4, 0),
                         {"head": 0, "success": False, "fields": None})
        heads = assets.LIST_HEADS_GLOBAL_44E1A0
        self.assertEqual(heads[0x4644CC],
                         {"init": 0x4138A9, "flags": 4,
                          "pair": 0x4644E0})
        self.assertEqual(heads[0x465BC8]["pair"], 0x465BE0)
        self.assertEqual(heads[0x468D9C],
                         {"init": 0x43C3A3, "flags": 0,
                          "pair": 0x468DB0})
        self.assertEqual(len(heads), 3)
        tw = assets.template_tie_word_11a_43da0c
        self.assertEqual(tw(0xC1), 0xC1)
        self.assertEqual(tw(0x1FF), 0xFF)
        self.assertEqual(tw(0), 0)

    def test_walk_points(self):
        w = assets.pathfind_walk_points
        self.assertEqual(w([11, 22], 99), ([11, 22, 99], True))
        self.assertEqual(w([], 99), ([99], True))
        self.assertEqual(w([11, 22], 99, fail_at=1), ([11], False))
        self.assertEqual(w([11, 22], 99, fail_at=2), ([11, 22], False))
        self.assertEqual(w([11, 22], 99, fail_at=9), ([11, 22, 99], True))


class TestPruneHead(unittest.TestCase):
    """Slice 90: head pruning FUN_40e1b8."""

    def test_prune(self):
        p = assets.prune_head_until_match
        self.assertEqual(p([], (1, 2)), ([], 0, 'empty'))
        self.assertEqual(p([(1, 2), (3, 4)], (1, 2)), ([(1, 2), (3, 4)], 0, 'match'))
        self.assertEqual(p([(9, 9), (1, 2), (3, 4)], (1, 2)), ([(1, 2), (3, 4)], 1, 'match'))
        self.assertEqual(p([(9, 9), (8, 8)], (1, 2)), ([], 2, 'empty'))
        # low-16 equality: 0x10001 matches 1
        self.assertEqual(p([(0x10001, 2)], (1, 2)), ([(0x10001, 2)], 0, 'match'))


class TestScanNodes40e314(unittest.TestCase):
    """Slice 91: queue-scan FUN_40e314 outcomes."""

    def test_scan(self):
        s = assets.scan_nodes_40e314
        self.assertEqual(s([(True, True)], True, False), (0, False, 0))
        self.assertEqual(s([], True, True), (0, False, 0))
        # immediate hit, no flag: outword set, ret 0
        self.assertEqual(s([(True, False)], False, True), (0, True, 0))
        # flag set: 46c pass but cc0c fail -> queue-op
        self.assertEqual(s([(True, False)], True, True), (1, False, 1))
        # 46c fail -> queue-op regardless of flag
        self.assertEqual(s([(False, True)], True, True), (1, False, 1))
        # hit after one queue-op: ret carries result_local=1
        self.assertEqual(s([(False, False), (True, True)], True, True), (1, True, 1))
        # cap 90: 120 failing nodes -> counter stops at 90, ret 1
        self.assertEqual(s([(False, False)] * 120, True, True), (1, False, 90))
        self.assertEqual(assets.QUEUE_SCAN_CAP, 0x5A)


class TestFinalGate40e3f4(unittest.TestCase):
    """Slice 92: final gate FUN_40e3f4 always-1 + queue codes 5/6."""

    def test_gate(self):
        g = assets.final_gate_40e3f4
        self.assertEqual(g(0, 77), (1, 0, (5, 6)))
        self.assertEqual(g(1, 77), (1, 0, (5, 6)))
        self.assertEqual(g(2, 77), (1, 77, (5, 6)))
        self.assertEqual(g(9, 0), (1, 0, (5, 6)))
        self.assertEqual(g(-3, 55), (1, 0, (5, 6)))


class TestTimerArm40df4c(unittest.TestCase):
    """Slice 93: timer-arm FUN_40df4c near/far decisions."""

    def test_arm(self):
        a = assets.timer_arm_40df4c
        self.assertEqual(a(0, 0, 50, 0, 0), (0, None))
        self.assertEqual(a(1, 2, 50, 0, 0), (0, None))
        self.assertEqual(a(1, 0, 99, 0, 0), (500, 1))
        self.assertEqual(a(1, 0, 0, 500, 0), (0, None))
        self.assertEqual(a(1, 0, 100, 0, 144), (0, 0))
        self.assertEqual(a(1, 0, 100, 0, 145), (2000, 0))
        self.assertEqual(a(1, 0, 100, 2000, 145), (0, None))
        self.assertEqual(a(1, 0, -5, 499, 0), (500, 1))


class TestNodeCheck40e46c(unittest.TestCase):
    """Slice 94: node check FUN_40e46c Chebyshev/Euclidean"""

    def test_check(self):
        c = assets.node_check_40e46c
        # radius==1: Chebyshev <=1
        self.assertEqual(c((10, 10), (11, 9), 1), 1)
        self.assertEqual(c((10, 10), (12, 10), 1), 0)
        self.assertEqual(c((10, 10), (10, 10), 1), 1)
        # radius==0: dx2+dy2 < 0 never (small values)
        self.assertEqual(c((10, 10), (10, 10), 0), 0)
        # euclidean strict: (3,4) r5 -> 25<25 false; (3,3) -> 18<25 true
        self.assertEqual(c((13, 14), (10, 10), 5), 0)
        self.assertEqual(c((13, 13), (10, 10), 5), 1)
        self.assertEqual(c((16, 10), (10, 10), 5), 0)
        # zero-extended words: dx = 0 - 0xFFFF = -65535
        self.assertEqual(c((0, 0), (0xFFFF, 0), 1), 0)
        self.assertEqual(c((0xFFFF, 0), (0, 0), 70000), 1)  # 65535^2 < 70000^2 wrap? see below


class TestLosDispatch(unittest.TestCase):
    """Slice 95: LOS walk dispatch FUN_44fa70 head via FUN_40cc0c."""

    def test_dispatch(self):
        d = assets.los_dispatch_44fa70
        # p1<=q1 no swap; dx>0 steep dy -> fb44; shallow -> fadc
        self.assertEqual(d((0, 0), (10, 3)), ('fadc', 1, False))
        self.assertEqual(d((0, 0), (3, 10)), ('fb44', 1, False))
        self.assertEqual(d((0, 0), (5, 5)), ('fb44', 1, False))   # dx==dy -> fb44
        # dx<0: -dx>dy -> fadc sign -1
        self.assertEqual(d((10, 0), (0, 3)), ('fadc', -1, False))
        self.assertEqual(d((10, 0), (9, 5)), ('fb44', -1, False))
        # p1>q1 swaps first
        self.assertEqual(d((0, 10), (3, 0)), ('fb44', -1, True))
        self.assertEqual(d((3, 10), (0, 0)), ('fb44', 1, True))
        # dx==0 -> neg path, dy>=0 -> fb44 -1 (unless dy<0 impossible post-swap)
        self.assertEqual(d((5, 0), (5, 7)), ('fb44', -1, False))


class TestBresenhamWalk(unittest.TestCase):
    """Slice 96: Bresenham walkers FUN_44fadc/FUN_44fb44."""

    def test_walk(self):
        w = assets.bresenham_walk
        # initial probe blocked -> immediate 0
        self.assertEqual(w((0, 0), 3, 1, 1, 'fadc', [0]), (0, 0, (0, 0)))
        # fadc dx=3 dy=1 sign+1 all clear: reaches (3,1) in 3 steps
        self.assertEqual(w((0, 0), 3, 1, 1, 'fadc', [1, 1, 1, 1]), (1, 3, (3, 1)))
        # blocked at second probe (after 1 step to (1,0))
        self.assertEqual(w((0, 0), 3, 1, 1, 'fadc', [1, 0]), (0, 1, (1, 0)))
        # fb44 dx=1 dy=3: reaches (1,3) in 3 steps
        self.assertEqual(w((0, 0), 1, 3, 1, 'fb44', [1, 1, 1, 1]), (1, 3, (1, 3)))
        # dx signed input: walkers use |dx| (44fa70 negates edx first)
        self.assertEqual(w((5, 5), -3, 1, -1, 'fadc', [1, 1, 1, 1]), (1, 3, (2, 6)))
        self.assertEqual(w((5, 5), -3, 1, -1, 'fadc', [1, 1, 0]), (0, 2, (3, 6)))
        self.assertEqual(w((5, 5), -1, 4, -1, 'fb44', [1] * 10), (1, 4, (4, 9)))
        # err-init discriminator: blocked at step 4 distinguishes 2dy-dx
        self.assertEqual(w((0, 0), 5, 2, 1, 'fadc', [1, 1, 1, 1, 0]), (0, 4, (4, 2)))
        # dy=0 fadc: err=-dx<0 always err+=0 -> straight line
        self.assertEqual(w((2, 2), 2, 0, 1, 'fadc', [1, 1, 1]), (1, 2, (4, 2)))


class TestTileClear404f04(unittest.TestCase):
    """Slice 97: solidity handler 0x404f04 diagonal-band probe."""

    def test_probe(self):
        t = assets.tile_clear_404f04
        W = 4
        # x=2,y=2 -> idx0 = (2-1)*4 + (2-1) = 5; checked cells 5,6,10,11
        m = bytearray(b'\x01' * 32)
        self.assertEqual(t(bytes(m), 2, 2, W), 0)
        m[5] = 0
        self.assertEqual(t(bytes(m), 2, 2, W), 1)
        m = bytearray(b'\x01' * 32); m[6] = 0xFE
        self.assertEqual(t(bytes(m), 2, 2, W), 1)
        m = bytearray(b'\x01' * 32); m[10] = 0
        self.assertEqual(t(bytes(m), 2, 2, W), 1)
        m = bytearray(b'\x01' * 32); m[11] = 0
        self.assertEqual(t(bytes(m), 2, 2, W), 1)
        # cell 9 (idx0+W, square corner) is NOT checked -> still blocked
        m = bytearray(b'\x01' * 32); m[9] = 0
        self.assertEqual(t(bytes(m), 2, 2, W), 0)
        # bit1 set but bit0 clear counts as clear (0xFE above); bit0 set blocks


class TestBestMatch4105ac(unittest.TestCase):
    """Slice 98: best-score search FUN_4105ac."""

    def test_search(self):
        b = assets.best_match_4105ac
        self.assertEqual(b([], 7, True), 0)
        # target-id node skipped; only other node scores
        self.assertEqual(b([(11, [7, 8], True, 1, 0, False)], 7, True), 11)
        # ok403cb0 false -> skip
        self.assertEqual(b([(11, [8], False, 0, 0, False)], 7, True), 0)
        # aux==0 -> first ok candidate returns immediately
        self.assertEqual(b([(11, [8], True, 5, 5, False), (22, [9], True, 0, 0, False)], 7, False), 11)
        # score==0 returns immediately (even if a later chunk scores better)
        self.assertEqual(b([(11, [8], True, 0, 0, False), (22, [9], True, 0, 0, False)], 7, True), 11)
        # lower score wins; bonus +0x186a0 penalizes
        chunks = [(11, [8], True, 2, 0, False), (22, [9], True, 1, 0, True), (33, [10], True, 3, 0, False)]
        self.assertEqual(b(chunks, 7, True), 11)   # scores 200, 100100, 300
        # unsigned wrap: 100*42949673 mod 2^32 = 4 -> wins over 700
        chunks = [(11, [8], True, 7, 0, False), (22, [9], True, 42949673, 0, False)]
        self.assertEqual(b(chunks, 7, True), 22)


class TestScorers403(unittest.TestCase):
    """Slice 99: scorer callees FUN_403cb0/403de4/403a54/403ba0."""

    def test_scorers(self):
        self.assertEqual(assets.scorer_ok_403cb0([], 1, 2), 0)
        self.assertEqual(assets.scorer_ok_403cb0([1], 1, 2), 0)
        self.assertEqual(assets.scorer_ok_403cb0([1, 2], 1, 2), 1)
        self.assertEqual(assets.scorer_ok_403cb0([1, 1], 1, 2), 1)
        self.assertEqual(assets.scorer_ok_403cb0([3, 4], 1, 2), 0)
        self.assertEqual(assets.scorer_lookup_dist_403de4([(9, 50), (7, 33)], 7), 33)
        self.assertEqual(assets.scorer_lookup_dist_403de4([(9, 50)], 7), 0)
        self.assertEqual(assets.scorer_lookup_dist_403de4([(7, 33), (7, 44)], 7), 33)
        self.assertEqual(assets.scorer_vtbl70(-12345), -12345)
        self.assertEqual(assets.scorer_bonus_403ba0(0x1FFFF), 0xFFFF)
        self.assertEqual(assets.scorer_bonus_403ba0(0), 0)


class TestAcquire416d30(unittest.TestCase):
    """Slice 100: proximity acquisition FUN_416d30."""

    def test_acquire(self):
        a = assets.acquire_416d30
        good = (1, True, True, 3, 10, 30)
        self.assertEqual(a(False, 1, True, 100, [good]), ('none', None))
        self.assertEqual(a(True, 1, True, 100, [good]), ('issue', 100))
        # mode1 broken chain -> threshold 49
        self.assertEqual(a(True, 1, False, 100, [(1, True, True, 3, 60, 60)]), ('none', 49))
        self.assertEqual(a(True, 1, False, 100, [(1, True, True, 3, 48, 60)]), ('issue', 49))
        # mode!=1 ignores chain, uses thresh124
        self.assertEqual(a(True, 2, False, 100, [(1, True, True, 3, 60, 60)]), ('issue', 100))
        # each skip condition
        self.assertEqual(a(True, 0, True, 100, [(2, True, True, 3, 10, 10)]), ('none', 100))
        self.assertEqual(a(True, 0, True, 100, [(1, False, True, 3, 10, 10)]), ('none', 100))
        self.assertEqual(a(True, 0, True, 100, [(1, True, False, 3, 10, 10)]), ('none', 100))
        self.assertEqual(a(True, 0, True, 100, [(1, True, True, 5, 10, 10)]), ('none', 100))
        self.assertEqual(a(True, 0, True, 100, [(1, True, True, 3, 100, 10)]), ('none', 100))
        # second candidate can match; dist2_after<25 -> +416e3c
        self.assertEqual(a(True, 0, True, 100, [(2, True, True, 3, 10, 10), (1, True, True, 3, 10, 24)]), ('issue+416e3c', 100))
        self.assertEqual(a(True, 0, True, 100, [(1, True, True, 3, 10, 25)]), ('issue', 100))


class TestRetaliate416e3c(unittest.TestCase):
    """Slice 101: retaliation scan FUN_416e3c."""

    def test_scan(self):
        r = assets.retaliate_scan_416e3c
        self.assertEqual(r(5, []), [])
        self.assertEqual(r(5, [(5, 0, True, 10)]), [])            # self skipped
        self.assertEqual(r(5, [(6, 1, True, 10)]), [])            # w74!=0 skipped
        self.assertEqual(r(5, [(6, 0, False, 10)]), [])           # gate fail
        self.assertEqual(r(5, [(6, 0, True, 0x384)]), [])         # dist2 >= 900
        self.assertEqual(r(5, [(6, 0, True, 0x383)]), [6])
        # multiple matches all issue, in order
        self.assertEqual(r(5, [(6, 0, True, 10), (7, 0, True, 20), (8, 2, True, 10)]), [6, 7])
        self.assertEqual(assets.RETALIATE_RANGE2, 900)


class TestUnitGate4155c4(unittest.TestCase):
    """Slice 102: unit gate FUN_4155c4 ten-condition AND."""

    def test_gate(self):
        g = assets.unit_gate_4155c4
        good = dict(c40be48_ax=0, c415258_ax=0, w10a=0, c41583c_ax=1,
                    c415248_ax=0, w116=0, w11c=0, w11e=0, c40be18_ax=0, mode_ee=2)
        self.assertEqual(g(**good), 1)
        for k, v in [('c40be48_ax', 1), ('c415258_ax', 1), ('w10a', 1),
                     ('c41583c_ax', 0), ('c415248_ax', 1), ('w116', 1),
                     ('w11c', 1), ('w11e', 1), ('c40be18_ax', 1), ('mode_ee', 0)]:
            self.assertEqual(g(**{**good, k: v}), 0, k)


class TestQueuePredicates(unittest.TestCase):
    """Slice 103: queue predicates FUN_40be48/40be18/40be28."""

    def test_preds(self):
        self.assertEqual(assets.queue_pred_40be48(2, 0x1234), 0)
        self.assertEqual(assets.queue_pred_40be48(0, 0x1234), 0x1234)
        self.assertEqual(assets.queue_pred_40be48(1, 0xFFFF), 0xFFFF)
        self.assertEqual(assets.queue_pred_40be48(3, 7), 7)
        self.assertEqual(assets.queue_pred_40be18(0), 0)
        self.assertEqual(assets.queue_pred_40be18(1), 1)
        self.assertEqual(assets.queue_pred_40be18(5), 1)
        self.assertEqual(assets.queue_pred_40be18(-2), 0)
        self.assertEqual(assets.queue_first_40be28(3, 0xABCD), 0xABCD)
        self.assertEqual(assets.queue_first_40be28(0, 0xABCD), 0x16)


class TestGameFlags433f(unittest.TestCase):
    """Slice 104: composite game-state predicates FUN_433f50/433f98."""

    def test_flags(self):
        f50, f98 = assets.game_flag_433f50, assets.game_flag_433f98
        self.assertEqual(f50(2, 0, 0), 1)
        self.assertEqual(f98(2, 0, 0), 0)
        self.assertEqual(f50(0, 1, 0), 1)
        self.assertEqual(f98(0, 1, 0), 1)
        self.assertEqual(f50(0, 2, 1), 0)
        self.assertEqual(f98(0, 0, 1), 0)
        self.assertEqual(f50(1, 9, 1), 1)
        self.assertEqual(f98(1, 9, 1), 1)
        self.assertEqual(f50(1, 9, 0), 0)
        self.assertEqual(f50(3, 1, 1), 0)
        self.assertEqual(f98(3, 1, 1), 0)


class TestGameStateCensus(unittest.TestCase):
    """Slice 105: state global init/setters census."""

    def test_census(self):
        self.assertEqual(assets.game_state_initial(), (2, 2, 2))
        s = assets.game_state_initial()
        self.assertEqual(assets.game_state_set(s, 0, 1), (1, 2, 2))
        self.assertEqual(assets.game_state_set(s, 1, 0), (2, 0, 2))
        self.assertEqual(assets.game_state_set(s, 2, 5), (2, 2, 5))
        # chained: init -> set g434=1 (C7 sites) -> 433f50 terms engage
        s2 = assets.game_state_set(s, 0, 1)
        self.assertEqual(assets.game_flag_433f50(*s2), 0)
        s3 = assets.game_state_set(s2, 2, 1)
        self.assertEqual(assets.game_flag_433f50(*s3), 1)


class TestMapGridProvenance(unittest.TestCase):
    """Slice 106: map grid alloc size FUN_40487f provenance."""

    def test_size(self):
        self.assertEqual(assets.map_grid_alloc_size(112, 64), 7168)
        self.assertEqual(assets.map_grid_alloc_size(0x10001, 3), 3)
        self.assertEqual(assets.map_grid_alloc_size(0, 10), 0)
        self.assertEqual(assets.map_grid_alloc_size(0xFFFF, 0xFFFF), 0xFFFE0001)


class TestMapLoaderChain(unittest.TestCase):
    """Slice 107: maphdr snapshot stores + loader resource ids."""

    def test_snapshot(self):
        snap = bytes([0, 0, 0, 0, 0x34, 0x12, 0x78, 0x56, 9, 9])
        self.assertEqual(assets.maphdr_words_from_snapshot(snap), (0x1234, 0x5678))
        self.assertEqual(assets.MAP_LOAD_IDS, (1, 0x270F, 0x270D))


class TestResourceLayer(unittest.TestCase):
    """Slice 108: resource helpers FUN_440db8/FUN_443174."""

    def test_layer(self):
        self.assertEqual(assets.cbmp_resource_request(0x12345678), (0x706D6263, 0x5678))
        self.assertEqual(assets.CBMP_TYPE, 0x706D6263)
        self.assertEqual(assets.snapshot8_copy((1, 2, 3, 4)), (1, 2, 3, 4))
        self.assertEqual(assets.snapshot8_copy((0x10001, 2, 3, 4)), (1, 2, 3, 4))


class TestResourceNodeFill(unittest.TestCase):
    """Slice 109: resource node fill FUN_440dcc fields."""

    def test_fill(self):
        n = assets.resource_node_fill(0x11111111, 0x18, 0x100, 0x22, 3, 0xBEEF, 0xABCD, 0x5000)
        self.assertEqual(n['f08'], 0x11111111)
        self.assertEqual(n['f0c'], 0x18)
        self.assertEqual(n['f10'], 0x100 * 0x18 // 8)   # 768
        self.assertEqual(n['f14'], 0x22)
        self.assertEqual(n['f18'], 8 | 4)
        self.assertEqual(n['f1a'], 0xBEEF)
        self.assertEqual(n['f1c'], 0xABCD)
        self.assertEqual(n['f20'], 0x5000)
        self.assertEqual(n['f2c'], 0x50414D42)
        n2 = assets.resource_node_fill(0, 8, 7, 0, 0, 0xBEEF, 0, 0)
        self.assertEqual(n2['f10'], 7)                  # trunc(56/8)=7
        self.assertEqual(n2['f18'], 0)
        self.assertEqual(n2['f1a'], 0)                  # flags&1==0 -> cleared
        n3 = assets.resource_node_fill(0, 0xFF, 0xFFFF, 0, 2, 0x1234, 0, 0)
        self.assertEqual(n3['f10'], (0xFFFF * 0xFF) // 8)
        self.assertEqual(n3['f18'], 8)
        self.assertEqual(n3['f1a'], 0)


class TestResourceFind44334c(unittest.TestCase):
    """Slice 110: resource find FUN_44334c gates/search/outs."""

    def test_find(self):
        f = assets.resource_find_44334c
        entries = [(0x706D6263, 5, 0x100, 0x200), (0x474D4F4F, 9, 0x300, 0x400)]
        self.assertEqual(f(entries, 0x706D6263, 5, False, True), (None, True, None, None))
        self.assertEqual(f(entries, 0x706D6263, 5, True, False), (None, True, None, None))
        self.assertEqual(f(entries, 0x706D6263, 5, True, True), (0, False, 0x104, 0x200))
        self.assertEqual(f(entries, 0x474D4F4F, 9, True, True), (1, False, 0x304, 0x400))
        self.assertEqual(f(entries, 0x706D6263, 6, True, True), (None, False, None, None))
        self.assertEqual(f([], 1, 1, True, True), (None, False, None, None))
        # id compared as word: 0x10005 matches id_word 5
        self.assertEqual(f(entries, 0x706D6263, 0x10005, True, True)[0], 0)
        self.assertEqual(assets.RESOURCE_HANDLE_MAGIC, 0x52474D52)


class TestTypeValid4439dc(unittest.TestCase):
    """Slice 111: type validator FUN_4439dc + string helper."""

    def test_valid(self):
        v = assets.type_valid_4439dc
        flags = bytearray(256)
        # 'cbmp' bytes 63 62 6d 70 -> idx 0x64,0x63,0x6e,0x71
        for i in (0x64, 0x63, 0x6E, 0x71):
            flags[i] = 8
        self.assertEqual(v(0x706D6263, bytes(flags)), 1)
        flags[0x63] = 0
        self.assertEqual(v(0x706D6263, bytes(flags)), 0)
        # byte 0xFF wraps idx to 0
        flags2 = bytearray(256); flags2[0] = 8; flags2[1] = 8; flags2[2] = 8; flags2[3] = 8
        self.assertEqual(v(0xFF000000 | 0x00000000, bytes(flags2)), 1)
        self.assertEqual(assets.type_string_443a48(0x706D6263), b'cbmp\x00')
        self.assertEqual(assets.type_string_443a48(0x52474D52), b'RMGR\x00')


class TestFlagTable(unittest.TestCase):
    """Slice 112: shipped flag table at 0x45de98 (static data)."""

    def test_table(self):
        exe = Path("Jogo original/Enemy Infestation/Ei.exe").read_bytes()
        tbl = assets.flag_table_from_exe(exe)
        self.assertEqual(len(tbl), 256)
        self.assertEqual([i for i, b in enumerate(tbl) if b & 8], list(range(33, 128)))
        for i in range(256):
            self.assertEqual(assets.flag_bit3_present(i), bool(tbl[i] & 8), i)
        # shipped type codes validate against the real table
        for t in (0x706D6263, 0x52474D52, 0x50414D42):
            self.assertEqual(assets.type_valid_4439dc(t, tbl), 1, hex(t))
        # byte 0x1F -> idx 32 (bit3 clear) -> invalid
        self.assertEqual(assets.type_valid_4439dc(0x1F1F1F1F, tbl), 0)


class TestFindLoadPath(unittest.TestCase):
    """Slice 113: find miss/load decisions + entry template."""

    def test_load(self):
        d = assets.find_load_decision
        self.assertEqual(d(False, True, True, True, True), 'ret0')
        self.assertEqual(d(True, False, True, True, True), 'ret0-delay')
        self.assertEqual(d(True, True, False, True, True), 'ret0')
        self.assertEqual(d(True, True, True, True, False), 'created')
        self.assertEqual(d(True, True, True, False, True), 'created')
        self.assertEqual(d(True, True, True, False, False), 'ret0-delay')
        t = assets.find_entry_template(0x706D6263, 0x12345, 0x9000, 100, 0xFFFF, 0x5000, 0x6000)
        self.assertEqual(t['f00_type'], 0x706D6263)
        self.assertEqual(t['f04_idword'], 0x2345)
        self.assertEqual(t['f06_handle'], 0x9000)
        self.assertEqual(t['f0a_node'], 0x6000)
        self.assertEqual(t['f0e_buf'], 0x5000)
        self.assertEqual(t['f12_size_m4'], 96)
        self.assertEqual(t['f16_bufword_and3'], 3)
        self.assertEqual(t['f18_one'], 1)


class TestFileIo453(unittest.TestCase):
    """Slice 114: file locate FUN_453410 + read FUN_453448."""

    def test_fileio(self):
        self.assertEqual(assets.file_locate_453410(5, 100, 0x12345), (5, None, None))
        self.assertEqual(assets.file_locate_453410(0, 100, 0x12345), (0, 100, 0x2345))
        r = assets.file_read_453448
        self.assertEqual(r(False, 50, 10, 10), (0, 50, False))
        self.assertEqual(r(True, 50, 10, 10), (10, 40, True))
        self.assertEqual(r(True, 10, 50, 10), (10, 0, False))     # clamped
        self.assertEqual(r(True, 10, 10, 0), (0, 0, False))       # exact drain clears bit3
        self.assertEqual(r(True, 0, 5, 5), (5, 0, False))


class TestFileSeek4535bc(unittest.TestCase):
    """Slice 115: file seek FUN_4535bc + contains sibling FUN_453674."""

    def test_seek(self):
        s = assets.file_seek_4535bc
        entries = [(0x706D6263, 5, 0x1000), (0x474D4F4F, 9, 0x2000)]
        # gate: bit0 clear -> gate; bit4 latched -> gate
        self.assertEqual(s(0, entries, 0x706D6263, 5, 1), ('gate', None, False))
        self.assertEqual(s(0x11, entries, 0x706D6263, 5, 1), ('gate', None, False))
        self.assertEqual(s(0x10, entries, 0x706D6263, 5, 1), ('gate', None, False))
        # open + not latched: hit ok / miss / read-error latch
        self.assertEqual(s(1, entries, 0x706D6263, 5, 1), ('ok', 0x1000, False))
        self.assertEqual(s(1, entries, 0x474D4F4F, 9, 1), ('ok', 0x2000, False))
        self.assertEqual(s(1, entries, 0x706D6263, 6, 1), ('miss', None, False))
        self.assertEqual(s(1, entries, 0x706D6263, 5, 0), ('read-error', 0x1000, True))
        self.assertEqual(s(1, [], 1, 1, 1), ('miss', None, False))
        # id compared as word
        self.assertEqual(s(1, entries, 0x706D6263, 0x10005, 1), ('ok', 0x1000, False))
        c = assets.file_contains_453674
        self.assertEqual(c(1, entries, 0x706D6263, 5), 1)
        self.assertEqual(c(1, entries, 0x706D6263, 6), 0)
        self.assertEqual(c(0, entries, 0x706D6263, 5), 0)
        self.assertEqual(c(0x11, entries, 0x706D6263, 5), 0)


class TestFread451bfb(unittest.TestCase):
    """Slice 116: Watcom fread FUN_451bfb head/tail decisions."""

    def test_fread(self):
        f = assets.fread_451bfb
        # unreadable: error bit 0x20 latched, ret 0 regardless of bytes
        self.assertEqual(f(0, 16, 1, 16), (0, True))
        self.assertEqual(f(0x20, 1, 10, 10), (0, True))
        self.assertEqual(f(0xFE, 1, 10, 10), (0, True))
        # zero total: ret 0, no latch (size 0 never divides)
        self.assertEqual(f(1, 0, 5, 0), (0, False))
        self.assertEqual(f(1, 16, 0, 0), (0, False))
        self.assertEqual(f(1, 0, 0, 99), (0, False))
        # normal: ret = bytes_read // size (unsigned div, tail)
        self.assertEqual(f(1, 16, 1, 16), (1, False))
        self.assertEqual(f(1, 1, 10, 10), (10, False))
        self.assertEqual(f(1, 16, 1, 8), (0, False))    # partial item -> 0 items
        self.assertEqual(f(1, 16, 3, 40), (2, False))
        self.assertEqual(f(1, 16, 3, 48), (3, False))


class TestOpenSearch440bb0(unittest.TestCase):
    """Slice 117: open/search FUN_440bb0 mode decisions."""

    def test_open_search(self):
        o = assets.open_search_440bb0
        # open path: global==0 and flags&2
        self.assertEqual(o(2, 0, 0, 100, 50, True, True, True, True), ('open-ok', None, 2))
        self.assertEqual(o(2, 0, 8, 100, 50, True, False, True, True), ('open-fail0', None, None))
        self.assertEqual(o(2, 0, 8, 100, 50, True, True, True, False), ('open-fail0', None, None))
        # vtable18 fail falls through to alloc: size=(100*50*8)>>3=5000
        self.assertEqual(o(2, 0, 8, 100, 50, False, True, True, True), ('alloc-ok', 5000, 1))
        # global latched or flags&2 clear -> alloc path even if open would succeed
        self.assertEqual(o(2, 1, 8, 100, 50, True, True, True, True), ('alloc-ok', 5000, 1))
        self.assertEqual(o(0, 0, 8, 100, 50, True, True, True, True), ('alloc-ok', 5000, 1))
        self.assertEqual(o(1, 0, 8, 100, 50, True, True, True, True), ('alloc-ok', 5000, 1))
        # param 0 defaults edi=8 (same 5000); param 4 -> 2500
        self.assertEqual(o(0, 0, 0, 100, 50, True, True, True, True), ('alloc-ok', 5000, 1))
        self.assertEqual(o(0, 0, 4, 100, 50, True, True, True, True), ('alloc-ok', 2500, 1))
        # alloc failures
        self.assertEqual(o(0, 0, 8, 100, 50, True, True, False, True), ('alloc-fail0', 5000, None))
        self.assertEqual(o(0, 0, 8, 100, 50, True, True, True, False), ('alloc-node0', 5000, None))
        # shr3 is logical on the 32-bit product (negative sar16 wraps)
        self.assertEqual(o(0, 0, 8, -1, 50, True, True, True, True)[1],
                         (((-1 * 50 * 8) & 0xFFFFFFFF) >> 3))


class TestNodeBuild440b24(unittest.TestCase):
    """Slice 118: node builder FUN_440b24 (48B BMAP node)."""

    def test_build(self):
        b = assets.node_build_440b24
        self.assertIsNone(b(0x5000, 100, 50, 8, 999, False))
        n = b(0x5000, 100, 50, 8, 999, True)
        self.assertEqual(n['plus08_size'], (100 * 50 * 8) >> 3)   # 5000
        self.assertEqual(n['plus0c_param'], 8)
        self.assertEqual(n['plus10_sizearg'], 999)
        self.assertEqual(n['plus14_zero'], 0)
        self.assertEqual(n['plus18_word'], 0)
        self.assertEqual(n['plus1c_zero'], 0)
        self.assertEqual(n['plus20_buf'], 0x5000)
        self.assertEqual(n['plus2c_magic'], 0x50414D42)
        self.assertTrue(n['copy8_from_handle'])
        # param 0 defaults to 8
        n2 = b(0, 10, 10, 0, 0, True)
        self.assertEqual(n2['plus0c_param'], 8)
        self.assertEqual(n2['plus08_size'], (10 * 10 * 8) >> 3)   # 100
        # logical shr3 on wrapped product
        n3 = b(0, -1, 50, 8, 0, True)
        self.assertEqual(n3['plus08_size'], (((-1 * 50 * 8) & 0xFFFFFFFF) >> 3))


class TestFileFindIter4536c0(unittest.TestCase):
    """Slice 119: find-first FUN_4536c0 + find-next FUN_453728."""

    def test_find_iter(self):
        f1 = assets.file_find_first_4536c0
        fn = assets.file_find_next_453728
        entries = [(0xAAAA, 5, 0x100), (0xBBBB, 6, 0x200), (0xAAAA, 7, 0x300), (0xAAAA, 8, 0x400)]
        # first: gate is bit4 ONLY (bit0 clear still searches)
        self.assertEqual(f1(0x10, entries, 0xAAAA), ('gate', None, None))
        self.assertEqual(f1(0x11, entries, 0xAAAA), ('gate', None, None))
        self.assertEqual(f1(0x00, entries, 0xAAAA), ('ok0', 5, 0))
        self.assertEqual(f1(0x01, entries, 0xBBBB), ('ok0', 6, 1))
        self.assertEqual(f1(0, entries, 0xCCCC), ('miss', None, None))
        self.assertEqual(f1(0, [], 0xAAAA), ('miss', None, None))
        # next: walks same-type entries from cursor+1
        self.assertEqual(fn(0, entries, 0xAAAA, 0), ('ok0', 7, 2))
        self.assertEqual(fn(0, entries, 0xAAAA, 2), ('ok0', 8, 3))
        self.assertEqual(fn(0, entries, 0xAAAA, 3), ('end', None, 3))
        self.assertEqual(fn(0, entries, 0xBBBB, 1), ('end', None, 1))
        self.assertEqual(fn(0, entries, 0xAAAA, None), ('end', None, None))
        self.assertEqual(fn(0x10, entries, 0xAAAA, 0), ('gate', None, 0))


class TestMissTypeString453b2c(unittest.TestCase):
    """Slice 120: miss type-string FUN_453b2c scratch buffer."""

    def test_miss_string(self):
        m = assets.miss_type_string_453b2c
        self.assertEqual(assets.MISS_TYPE_BUFFER, 0x4728D0)
        self.assertEqual(m(0x706D6263), (0x4728D0, b'cbmp\x00'))
        self.assertEqual(m(0x52474D52), (0x4728D0, b'RMGR\x00'))
        self.assertEqual(m(0x12345678), (0x4728D0, b'xV4\x12\x00'))
        # matches slice-111 sibling bytes (different buffer only)
        self.assertEqual(m(0x706D6263)[1], assets.type_string_443a48(0x706D6263))


class TestRetryReclaim443718(unittest.TestCase):
    """Slice 121: reclaim walker FUN_443718 toggle/cap loop."""

    def test_reclaim(self):
        r = assets.retry_reclaim_443718
        a = [10, 10, 10]
        b = [7, 7]
        # target 0: sum all A, flag untouched
        self.assertEqual(r(0, 0, a, b), (30, 0))
        self.assertEqual(r(0, 1, a, b), (30, 1))
        self.assertEqual(r(0, 5, [], b), (0, 5))
        # toggle: old 0 -> A (newflag 1); old nonzero -> B (newflag 0)
        self.assertEqual(r(100, 0, a, b), (30, 1))
        self.assertEqual(r(100, 1, a, b), (14, 0))
        self.assertEqual(r(100, 7, a, b), (14, 0))
        # cap: stop BEFORE entry once sum>target (unsigned)
        self.assertEqual(r(15, 0, a, b), (20, 1))    # 10+10, next skipped
        self.assertEqual(r(20, 0, a, b), (30, 1))    # equality continues
        self.assertEqual(r(9, 0, a, b), (10, 1))     # first entry always taken
        self.assertEqual(r(100, 0, [], b), (0, 1))   # empty A list
        self.assertEqual(r(100, 1, a, []), (0, 0))   # empty B list


class TestEvict4437bc(unittest.TestCase):
    """Slice 122: eviction helper FUN_4437bc modes."""

    def test_evict(self):
        e = assets.evict_4437bc
        self.assertEqual(e(False, 0, [(1, 10)]), (0, []))
        self.assertEqual(e(False, 30, [(1, 10)]), (0, []))
        # target 0: evict all flag&1, sum(size+4)
        self.assertEqual(e(True, 0, [(1, 10), (0, 20), (3, 30)]), (48, [0, 2]))
        self.assertEqual(e(True, 0, []), (0, []))
        self.assertEqual(e(True, 0, [(0, 10), (2, 10)]), (0, []))
        # target!=0: smallest flagged with size>=target, first wins ties
        self.assertEqual(e(True, 30, [(1, 50), (1, 10), (0, 5), (1, 20)]), (54, [0]))
        self.assertEqual(e(True, 30, [(1, 50), (1, 40)]), (44, [1]))
        self.assertEqual(e(True, 30, [(1, 40), (1, 40)]), (44, [0]))
        self.assertEqual(e(True, 30, [(1, 30)]), (34, [0]))      # size==target ok
        self.assertEqual(e(True, 30, [(1, 30), (1, 5)]), (34, [0]))  # ==target is candidate (not fallback)
        # no candidate (all size<target) -> fallback cap target*8 sweep
        self.assertEqual(e(True, 30, [(1, 10), (1, 10)]), (28, [0, 1]))
        self.assertEqual(e(True, 100, [(1, 40), (1, 40), (1, 40)]), (132, [0, 1, 2]))
        self.assertEqual(e(True, 10, [(1, 9)] * 8), (91, [0, 1, 2, 3, 4, 5, 6]))
        self.assertEqual(e(True, 10, [(0, 40), (1, 40)]), (44, [1]))
        # cap wraps to 0 at target=0x20000000 (x8): check-before-entry evicts none
        self.assertEqual(e(True, 0x20000000, [(1, 9), (1, 9)]), (0, []))
        self.assertEqual(e(True, 10, []), (0, []))


class TestFseek4554ac(unittest.TestCase):
    """Slice 123: Watcom fseek FUN_4554ac dispatch decisions."""

    def test_fseek(self):
        f = assets.fseek_4554ac
        # clean path (flags&6==0): whence 2 raw, whence>2 errno -1
        self.assertEqual(f(0, 0, 2, 999, 30, 0, False, True), (0, 999))
        self.assertEqual(f(0, 0, 2, 999, 30, 0, False, False), (-1, 999))
        self.assertEqual(f(0, 0, 3, 999, 30, 0, False, True), (-1, None))
        self.assertEqual(f(0, 0, 0xFFFFFFFF, 999, 30, 0, False, True), (-1, None))
        # SEEK_CUR / SEEK_SET in-buffer hits skip lseek
        self.assertEqual(f(0, 0, 1, 100, 30, 0, True, False), (0, None))
        self.assertEqual(f(0, 0, 0, 100, 30, 0, True, False), (0, None))
        # misses go to lseek with adjusted/raw offset
        self.assertEqual(f(0, 0, 1, 100, 30, 0, False, True), (0, 70))
        self.assertEqual(f(0, 0, 0, 100, 30, 0, False, True), (0, 100))
        # flags&6 narrow: whence1 adjusts, others raw
        self.assertEqual(f(2, 0, 1, 100, 30, 0, False, True), (0, 70))
        self.assertEqual(f(4, 0, 0, 100, 30, 0, False, True), (0, 100))
        self.assertEqual(f(2, 0, 1, 100, 30, 0, False, False), (-1, 70))
        self.assertEqual(f(2, 0, 7, 100, 30, 0, False, True), (0, 100))
        # wide branch (flags_d&0x10): FUN_455c0c ret==0 only proceeds
        self.assertEqual(f(2, 0x10, 0, 100, 30, 1, False, True), (-1, None))
        self.assertEqual(f(2, 0x10, 0, -5, 30, 1, False, True), (-1, None))
        self.assertEqual(f(2, 0x10, 0, 100, 30, 0, False, True), (0, 100))
        self.assertEqual(f(2, 0x10, 1, 100, 30, 0, False, False), (-1, 100))


class TestSgplTail124(unittest.TestCase):
    """Slice 124: sgpl tail census invariants over shipped saves."""

    def test_tail(self):
        import blk0 as blk0mod
        root = Path("Jogo original/Enemy Infestation")
        saves = sorted(set(root.glob("save*.res")) | set(root.glob("SAVE*.RES")))
        self.assertEqual(len(saves), 20)
        payloads = []
        for sp in saves:
            ar, raw = blk0mod.parse_file(sp)
            for e in ar.entries:
                if e.type == "sgpl":
                    payloads.append(raw[e.payload_offset:e.payload_offset + e.payload_len])
        self.assertEqual(len(payloads), 713)
        tails = [assets.parse_sgpl_tail(p) for p in payloads]
        for p in payloads:
            self.assertEqual(len(p), 254)
        self.assertEqual({t['w124_template'] for t in tails},
                         {5, 6, 7, 8, 9, 11, 20, 21, 22, 24, 25, 26, 27, 28, 33, 34, 35, 36})
        self.assertEqual({t['w130'] for t in tails}, {0, 1, 2, 3})
        self.assertEqual({t['w136'] for t in tails}, {0, 15, 30, 60, 90})
        self.assertEqual({t['w138'] for t in tails}, {0, 23, 24})
        self.assertEqual({t['w140'] for t in tails}, {0, 50, 90, 95})
        self.assertEqual({t['w154'] for t in tails},
                         {1000 * i for i in range(1, 22)} - {20000})
        self.assertEqual({t['w186'] for t in tails}, {0, 1})
        self.assertEqual({t['w222'] for t in tails}, {0, 1})
        self.assertEqual({t['w192'] for t in tails}, {0, 256, 257})
        for t in tails:
            self.assertTrue(t['room178'].startswith("RM"), t['room178'])
            self.assertEqual(t['w164_flag'] == 1,
                             (t['w166'] or t['w168'] or t['w170']) != 0)
            for j, v in enumerate(t['w142_152']):
                if j % 2 == 0:
                    self.assertTrue(v == 0 or (100 <= v <= 116 and v % 2 == 0), (j, v))
                else:
                    self.assertTrue(v == 0 or (101 <= v <= 117 and v % 2 == 1), (j, v))


class TestSpinNest(unittest.TestCase):
    """Slice 172: spin (init 0x4352f4, fn_b 0x43531c, fn_a 0x4353d4)
    and nest (init 0x43545c, fn_b 0x435484, fn_a 0x4354b4)."""

    def test_spin_init_timer(self):
        self.assertEqual(assets.spin_init_timer(0), 0)
        self.assertEqual(assets.spin_init_timer(59), 59)

    def test_nest_init_timer(self):
        self.assertEqual(assets.nest_init_timer(0), 0)
        self.assertEqual(assets.nest_init_timer(79), 79)

    def test_spin_fn_b_early_out(self):
        # FUN_415380(owner)==0 -> timer 0, word4 kept, no hunt
        self.assertEqual(
            assets.spin_fn_b_step(0, 0, 1, 5000, 0, 10, 0, 10, 44),
            (0, 1, False))

    def test_spin_fn_b_hunt_gate(self):
        # both conditions -> hunt fired + latch set
        t, w4, hunt = assets.spin_fn_b_step(1, 99, 0, 0, 0, 0, 0, 0, 44)
        self.assertTrue(hunt)
        self.assertEqual(w4, 1)
        # check416b98 == 100 (unsigned jae) -> no hunt
        _t, w4, hunt = assets.spin_fn_b_step(1, 100, 0, 0, 0, 0, 0, 0, 44)
        self.assertFalse(hunt)
        self.assertEqual(w4, 0)
        # word4 already latched -> no hunt
        _t, w4, hunt = assets.spin_fn_b_step(1, 0, 1, 0, 0, 0, 0, 0, 44)
        self.assertFalse(hunt)
        self.assertEqual(w4, 1)

    def test_spin_fn_b_tail(self):
        # g38 < 1000 -> timer unchanged (hunt already latched off)
        self.assertEqual(
            assets.spin_fn_b_step(1, 0, 1, 999, 0, 10, 0, 10, 44),
            (44, 1, False))
        # cmp4175bc >= g04 -> unchanged
        self.assertEqual(
            assets.spin_fn_b_step(1, 0, 1, 1000, 10, 10, 0, 10, 44)[0], 44)
        # g50 >= g08 -> unchanged
        self.assertEqual(
            assets.spin_fn_b_step(1, 0, 1, 1000, 0, 10, 10, 10, 44)[0], 44)
        # pass: timer pinned to 115 then +2
        self.assertEqual(
            assets.spin_fn_b_step(1, 0, 1, 1000, 0, 10, 0, 10, 44)[0], 117)
        self.assertEqual(
            assets.spin_fn_b_step(1, 0, 1, 1000, 0, 10, 0, 10, 200)[0], 202)
        self.assertEqual(
            assets.spin_fn_b_step(1, 0, 1, 1000, 0, 10, 0, 10, 115)[0], 117)

    def test_spin_fn_a_body(self):
        # gate FUN_40f2c0 != 0 -> nothing, timer kept
        self.assertEqual(assets.spin_fn_a_body(1, 0, 10, 0, 10),
                         ([], False, None, False))
        # population gates fail -> timer0 tail only
        self.assertEqual(assets.spin_fn_a_body(0, 10, 10, 0, 10),
                         ([], True, None, False))
        self.assertEqual(assets.spin_fn_a_body(0, 0, 10, 10, 10),
                         ([], True, None, False))
        # pass -> order 13, g38 net 0, spin reset seam, timer0
        self.assertEqual(assets.spin_fn_a_body(0, 0, 10, 0, 10),
                         ([13], True, 0, True))

    def test_nest_fn_b_step(self):
        self.assertEqual(assets.nest_fn_b_step(7, 0, 44), 0)     # not queen
        self.assertEqual(assets.nest_fn_b_step(11, 1, 44), 44)   # latched
        self.assertEqual(assets.nest_fn_b_step(11, 0, 44), 45)   # queen +1

    def test_nest_fn_a_body(self):
        # gates fail -> no order, payload4 stored, timer0 always
        self.assertEqual(assets.nest_fn_a_body(10, 10, 0, 10, 777),
                         ([], 777, True))
        self.assertEqual(assets.nest_fn_a_body(0, 10, 10, 10, 5),
                         ([], 5, True))
        # pass -> order 13
        self.assertEqual(assets.nest_fn_a_body(0, 10, 0, 10, 42),
                         ([13], 42, True))


class TestDoorFields(unittest.TestCase):
    """Slice 185: door builder FUN_411a00 field semantics."""

    def test_door_node_name(self):
        self.assertEqual(assets.door_node_name(1), b"DR01")
        self.assertEqual(assets.door_node_name(42), b"DR42")
        self.assertEqual(assets.door_node_name(55), b"DR55")
        # >=100: quotient char passes '9' (byte-truncated dword)
        self.assertEqual(assets.door_node_name(100), b"DR:0")

    def test_door_points_and_words(self):
        d1 = assets.Door(fields=(1, 9, 8, 7, 6, 100, 50, 3), x=100, y=50)
        self.assertEqual(assets.door_spawn_point(d1), (0x17, 75, 56))
        self.assertEqual(assets.door_main_point(d1), (106, 58))
        self.assertEqual(assets.door_lookup_keys(d1), (9, 7))
        self.assertEqual(assets.door_raw_words(d1), (8, 6))
        d2 = assets.Door(fields=(2, 9, 8, 7, 6, 100, 50, 3), x=100, y=50)
        self.assertEqual(assets.door_spawn_point(d2), (0x18, 127, 57))
        for t in (0, 3, 4, 255):
            d = assets.Door(fields=(t, 9, 8, 7, 6, 100, 50, 3),
                            x=100, y=50)
            self.assertIsNone(assets.door_spawn_point(d))

    def test_parse_pobj(self):
        # slice 189: word70 (+0x8c) is the sprt lookup key
        root = Path(__file__).resolve().parent.parent / \
            "Jogo original" / "Enemy Infestation"
        blk, data = blk0.parse_file(root / "Stdres.res")
        p23 = assets.parse_pobj(assets._payload(data, blk.entry("pobj", 23)))
        p24 = assets.parse_pobj(assets._payload(data, blk.entry("pobj", 24)))
        self.assertEqual(p23.sprt_id, 10030)
        self.assertEqual(p24.sprt_id, 10033)
        self.assertEqual(len(p23.words), 86)
        sprt_ids = {e.id for e in blk.entries if e.type == "sprt"}
        all_ok = all(
            assets.parse_pobj(assets._payload(data, e)).sprt_id in sprt_ids
            for e in blk.entries if e.type == "pobj")
        self.assertTrue(all_ok)
        with self.assertRaises(assets.AssetsError):
            assets.parse_pobj(b"\x00" * 100)

    def test_door_census_map1(self):
        root = Path(__file__).resolve().parent.parent / \
            "Jogo original" / "Enemy Infestation"
        blk, data = blk0.parse_file(root / "Map1.res")
        pairs = [(e.id, assets.parse_door(assets._payload(data, e)))
                 for e in blk.entries if e.type == "door"]
        self.assertEqual(len(pairs), 52)
        self.assertTrue(all(i == d.fields[7] for i, d in pairs))
        self.assertEqual({d.fields[0] for _, d in pairs}, {1, 2, 3})
        names = {assets.door_node_name(i) for i, _ in pairs}
        self.assertEqual(len(names), 52)
        self.assertIn(b"DR01", names)


class TestRoofSpriteId(unittest.TestCase):
    """Slice 190: primary roof sprite selection (FUN_411068
    loads sprite_ids[0] via FUN_440db8)."""

    def test_roof_sprite_id(self):
        roof = assets.Roof(sprite_ids=(5101, 5201, 5301, 5401, 5501, 5601),
                           x=1684, y=120)
        self.assertEqual(assets.roof_sprite_id(roof), 5101)
        self.assertEqual(assets.roof_sprite_id(roof, segment=0), 5101)
        self.assertEqual(assets.roof_sprite_id(roof, segment=5), 5601)
        self.assertIsNone(assets.roof_sprite_id(roof, segment=6))
        with self.assertRaises(ValueError):
            assets.roof_sprite_id(roof, segment=-1)
        root = Path(__file__).resolve().parent.parent / \
            "Jogo original" / "Enemy Infestation"
        blk, data = blk0.parse_file(root / "Map1.res")
        roofs = [assets.parse_roof(assets._payload(data, e))
                 for e in blk.entries if e.type == "roof"]
        self.assertEqual(len(roofs), 32)
        self.assertEqual(assets.roof_sprite_id(roofs[0]), 5101)
        self.assertTrue(all(len(r.sprite_ids) == 6 for r in roofs))

    def test_roof_state_sprite_ids(self):
        roof = assets.Roof(sprite_ids=(5101, 5201, 5301, 5401, 5501, 5601),
                           x=1684, y=120)
        self.assertEqual(assets.roof_state_sprite_ids(roof, 0),
                         (5201, 5601))
        self.assertEqual(assets.roof_state_sprite_ids(roof, 3),
                         (5501, 5601))
        self.assertEqual(assets.roof_state_sprite_ids(roof, 4),
                         (5601, 5601))
        self.assertEqual(assets.roof_state_sprite_ids(roof, 5),
                         (None, 5601))
        with self.assertRaises(ValueError):
            assets.roof_state_sprite_ids(roof, -1)
        short = assets.Roof(sprite_ids=(5101, 5201), x=0, y=0)
        self.assertEqual(assets.roof_state_sprite_ids(short, 0),
                         (5201, None))

    def test_roof_gate_fields(self):
        # slice 192: field writes only on success (FUN_411068
        # find/load fails @0x4110bc/@0x4110f6 write nothing;
        # success clears ac @0x411109, sets a6=1 @0x41115c)
        self.assertEqual(assets.roof_primary_fields(True),
                         {"a6": 1, "ac": 0})
        self.assertEqual(assets.roof_primary_fields(False), {})
        # init caller @0x40fb2b/@0x40fb36: a8=1 iff primary ok
        self.assertEqual(assets.roof_init_fields(True), {"a8": 1})
        self.assertEqual(assets.roof_init_fields(False), {"aa": 1})
        # secondary: a8 gate closed -> nothing even on "success";
        # open but loads failed -> nothing; success -> a6=0
        self.assertEqual(assets.roof_secondary_fields(False, True), {})
        self.assertEqual(assets.roof_secondary_fields(False, False), {})
        self.assertEqual(assets.roof_secondary_fields(True, False), {})
        self.assertEqual(assets.roof_secondary_fields(True, True),
                         {"a6": 0})

    def test_roof_path2_invoked(self):
        # state_set @0x411631: iff a6==0 (a6 read pre-store)
        self.assertTrue(assets.roof_path2_invoked(0, 0, 0, "state_set"))
        self.assertFalse(assets.roof_path2_invoked(1, 1, 3, "state_set"))
        # cond @0x410cad/@0x410cf7: iff a6!=0
        self.assertFalse(assets.roof_path2_invoked(0, 1, 3, "cond"))
        self.assertTrue(assets.roof_path2_invoked(1, 0, 0, "cond"))
        # branch_b @0x43d55b: state!=0 and aa!=0 and a6==0
        self.assertTrue(assets.roof_path2_invoked(0, 1, 2, "branch_b"))
        self.assertFalse(assets.roof_path2_invoked(1, 1, 2, "branch_b"))
        self.assertFalse(assets.roof_path2_invoked(0, 0, 2, "branch_b"))
        self.assertFalse(assets.roof_path2_invoked(0, 1, 0, "branch_b"))
        with self.assertRaises(ValueError):
            assets.roof_path2_invoked(0, 0, 0, "branch_a")


class TestSprtLookup445244(unittest.TestCase):
    """Slice 193: FUN_445244 sprt lookup pack + FUN_4450ac node
    builder field decisions."""

    def test_sprt_lookup_pack(self):
        self.assertEqual(assets.sprt_lookup_pack(False, True, 0x12345678, 9),
                         {"pack": None})
        # 'sprt' fourcc dword: word0='sp' 0x7073, hiword='rt' 0x7472
        r = assets.sprt_lookup_pack(True, False, 0x74727073, 0x1_0009)
        self.assertEqual(r["pack"], (0x7073, 0x7472, 1, 1))
        self.assertEqual(r["pack_dx"], 0x7073)
        self.assertEqual(r["arg3"], 9)
        # sign extension: word0 0x8001 -> dx_signed negative;
        # hiword arithmetic sar keeps sign in pack_dx only
        r2 = assets.sprt_lookup_pack(True, True, 0x80018001, 0)
        self.assertEqual(r2["pack_dx"], -0x7FFF)
        self.assertEqual(r2["pack"], (0x8001, 0x8001, 1, 1))

    def test_sprt_node_fields(self):
        # pool failure -> delay + result 0
        self.assertEqual(
            assets.sprt_node_fields(False, 1, 2, 3, 4, 5, True, True),
            {"result": 0, "delay": True})
        # arg3=0: defaults f1a/f34, f16=0, f14=entry_word4,
        # f48=0, 44671c runs
        r = assets.sprt_node_fields(True, 0, 0, 0, 0x1234, 0x10, True, True)
        self.assertEqual(r["result"], "node")
        self.assertEqual(r["f1a"], 0x448114)
        self.assertEqual(r["f34"], 0x445234)
        self.assertEqual(r["f16"], 0)
        self.assertEqual(r["f14"], 0x1234)
        self.assertEqual(r["f18"], 0)
        self.assertEqual(r["f48"], 0)
        self.assertEqual(r["f0xf4"], 0x78AE)
        self.assertTrue(r["registered"])
        self.assertTrue(r["init44668c"])
        self.assertTrue(r["init44671c"])
        # arg3 bits 2+1 set: f16=word4, f14=word4-packed1 (wrap),
        # f48=1, 44671c skipped; nonzero arg1/arg2 passthrough
        r = assets.sprt_node_fields(True, 0xAAAA, 0xBBBB, 6, 0x10, 0x20,
                                    True, True)
        self.assertEqual(r["f16"], 0x10)
        self.assertEqual(r["f14"], (0x10 - 0x20) & 0xFFFF)
        self.assertEqual(r["f48"], 1)
        self.assertEqual(r["f18"], 6)
        self.assertEqual(r["f1a"], 0xBBBB)
        self.assertEqual(r["f34"], 0xAAAA)
        self.assertFalse(r["init44671c"])
        # register failure with handle -> result 0; without
        # handle registration skipped entirely (success path)
        self.assertEqual(
            assets.sprt_node_fields(True, 0, 0, 0, 0, 0, True, False),
            {"result": 0})
        r = assets.sprt_node_fields(True, 0, 0, 0, 0, 0, False, False)
        self.assertEqual(r["result"], "node")
        self.assertFalse(r["registered"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
