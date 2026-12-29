#!/usr/bin/env python3
"""Tests for viewer.py scene building (headless; no Tk display needed).
Run: python3 -B tools/test_viewer.py (from repo root)"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assets  # noqa: E402
import viewer  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"


class TestScene(unittest.TestCase):
    def test_map1_scen02_scene(self):
        m1, s2 = ROOT / "Map1.res", ROOT / "Scen02.res"
        if not m1.exists():
            self.skipTest("original game files not present")
        sc = viewer.build_scene(m1, s2)
        self.assertEqual((sc.width, sc.height), (2752, 1472))
        self.assertEqual(sc.title, "The greenhouse")
        self.assertEqual(len(sc.rooms), 38)
        self.assertEqual(len(sc.doors), 52)
        self.assertEqual(len(sc.lpobs), 9)
        self.assertEqual(len(sc.floor_rows), 1472)
        self.assertEqual(len(sc.floor_rows[0]), 2752 * 3)
        # spawns: every lply lands inside its room (grid transform proved slice 5)
        roompts = {r.room_id: r.points for r in sc.rooms}
        lply = [s for s in sc.spawns if s.kind == "lply"]
        self.assertEqual(len(lply), 27)
        for s in lply:
            self.assertTrue(assets.point_in_polygon((s.x, s.y), roompts[s.room]),
                            f"{s.label}@{s.x},{s.y} not in {s.room}")
        lwea = [s for s in sc.spawns if s.kind == "lwea"]
        self.assertEqual(len(lwea), 13)
        for s in lwea:
            self.assertTrue(assets.point_in_polygon((s.x, s.y), roompts[s.room]),
                            f"lwea {s.label}@{s.x},{s.y} not in {s.room}")
        # animated sprites: every lply kind (colonists, robots, aliens)
        aliens = [s for s in sc.spawns if s.is_alien]
        colonists = [s for s in sc.spawns if s.kind == "lply" and not s.is_alien]
        self.assertEqual(len(sc.sprites), len(lply))
        self.assertEqual(len(aliens), 20)  # engine alien kinds f46 in {5,6,7,8,9,11}
        self.assertEqual(len(colonists), 7)
        # per-class sequences: sseq = 1000 + 8*patr.fields0 + variant(role)
        # (values probed independently from Stdres patr/sseq entries)
        expected = {
            "Obscura (XXXX)": (3840, 31, 32, (7, 27), 11, 0),
            "Jethro Frost (TRO1)": (2405, 44, 56, (10, 44), 15, 15),
            "Austin Teksas (NEW2)": (2400, 37, 57, (4, 46), 15, 15),
            "Linda Medici MD (MED1)": (2000, 35, 54, (5, 44), 16, 0),  # role 9 -> variant 0
            "Vincent Malone (MEK1)": (3004, 36, 56, (3, 45), 15, 0),
            "Bonnie Banks (BOF1)": (1405, 39, 53, (6, 44), 14, 0),
            "Vivienne Pincus (BIO1)": (3200, 35, 50, (5, 43), 10, 2),
        }
        by_pos = {(s.x, s.y): s.label for s in lply}
        for sp in sc.sprites:
            label = by_pos[(sp.x, sp.y)]
            if label not in expected:
                continue  # only spot-checked spawns above
            sheet_id, fw, fh, anchor, nframes, first = expected[label]
            self.assertEqual(sp.sheet_id, sheet_id, label)
            self.assertEqual((sp.frame_w, sp.frame_h, sp.delay_ms), (fw, fh, 50), label)
            self.assertEqual((sp.anchor_x, sp.anchor_y), anchor, label)
            self.assertEqual(len(sp.frame_indices), nframes, label)
            self.assertEqual(sp.frame_indices[0], first, label)
            self.assertEqual(len(sp.sheet_rows) % fh, 0, label)
        self.assertGreaterEqual(len({sp.sheet_id for sp in sc.sprites}), 7)  # per-class sheets, no placeholder
        # alien Warrior+Grub share one pixel in Scen02 (COC5/COC1): both sheets present there
        coc5 = next(s for s in lply if s.label.endswith("(COC5)"))
        sheets_at_pos = {sp.sheet_id for sp in sc.sprites if (sp.x, sp.y) == (coc5.x, coc5.y)}
        self.assertEqual(sheets_at_pos, {4400, 4200})  # Warrior sseq1056 + Grub sseq1048
        # describe_at: spawn hit, room hit, empty
        s0 = lply[0]
        self.assertIn(s0.label, viewer.describe_at(sc, s0.x, s0.y))
        self.assertIn("RM", viewer.describe_at(sc, s0.x, s0.y))
        self.assertTrue(viewer.describe_at(sc, 10, 10))  # no crash anywhere

    def test_main_rejects_nonmap_cleanly(self):
        import contextlib, io
        scen = ROOT / "Scen01.res"
        if not scen.exists():
            self.skipTest("original game files not present")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(viewer.main([str(scen)]), 1)  # no mapd entry -> clean FAIL
        self.assertIn("FAIL", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())

    def test_map2_scen01_alien_sprites(self):
        m2, s1 = ROOT / "Map2.res", ROOT / "Scen01.res"
        if not m2.exists():
            self.skipTest("original game files not present")
        sc = viewer.build_scene(m2, s1)
        aliens = [s for s in sc.spawns if s.is_alien]
        colonists = [s for s in sc.spawns if s.kind == "lply" and not s.is_alien]
        self.assertEqual(len(aliens), 19)
        self.assertEqual(len(colonists), 7)
        self.assertEqual(len(sc.sprites), 26)
        # per-class colonist sprites (Dexter=Service Robot 60x45, Clare=Physicist 39x57)
        by_pos = {(s.x, s.y): s.label for s in sc.spawns if s.kind == "lply"}
        dex = next(sp for sp in sc.sprites if by_pos[(sp.x, sp.y)].startswith("Dexter"))
        self.assertEqual((dex.sheet_id, dex.frame_w, dex.frame_h, dex.anchor_x, dex.anchor_y),
                         (3400, 60, 45, 16, 38))
        clare = next(sp for sp in sc.sprites if by_pos[(sp.x, sp.y)].startswith("Clare"))
        self.assertEqual((clare.sheet_id, clare.frame_w, clare.frame_h), (1200, 39, 57))
        # alien Warrior sprite (al03: f46=7 role0 -> sseq1056 sheet4400)
        al03 = next(sp for sp in sc.sprites if by_pos[(sp.x, sp.y)].endswith("(al03)"))
        self.assertEqual((al03.sheet_id, al03.frame_w, al03.frame_h, al03.anchor_x, al03.anchor_y, al03.delay_ms),
                         (4400, 34, 57, 7, 39, 50))
        self.assertEqual(len(al03.frame_indices), 12)

    def test_alien_delay_variance(self):
        # Hunter kind (f46=9) runs at 70ms/frame in-engine; viewer ticks per-sprite.
        m1, s8 = ROOT / "Map1.res", ROOT / "Scen08.res"
        if not m1.exists():
            self.skipTest("original game files not present")
        sc = viewer.build_scene(m1, s8)
        by_pos = {(s.x, s.y): s.label for s in sc.spawns if s.kind == "lply"}
        hunters = [sp for sp in sc.sprites if by_pos[(sp.x, sp.y)].endswith("(AH01)")]
        self.assertEqual(len(hunters), 1)
        h = hunters[0]
        self.assertEqual((h.sheet_id, h.frame_w, h.frame_h, h.anchor_x, h.anchor_y, h.delay_ms),
                         (4800, 51, 67, 12, 52, 70))
        self.assertEqual(len(h.frame_indices), 15)
        self.assertIn(50, {sp.delay_ms for sp in sc.sprites})

    def test_map_only_no_scen(self):
        m1 = ROOT / "Map1.res"
        if not m1.exists():
            self.skipTest("original game files not present")
        sc = viewer.build_scene(m1)
        self.assertEqual(sc.spawns, [])
        self.assertTrue(viewer.describe_at(sc, sc.rooms[0].points[0][0], sc.rooms[0].points[0][1]))

    def test_describe_at_synthetic(self):
        room = assets.Room(room_id="RM01", name="Test Room",
                           points=[(0, 0), (100, 0), (100, 100), (0, 100)])
        sc = viewer.Scene(title="t", width=200, height=200, floor_rows=[],
                          rooms=[room], doors=[], lpobs=[],
                          spawns=[viewer.Spawn("lply", "Bob", 50, 50, "RM01")])
        self.assertIn("Bob", viewer.describe_at(sc, 52, 48))
        self.assertIn("RM01", viewer.describe_at(sc, 10, 10))
        self.assertIn("nothing", viewer.describe_at(sc, 190, 190))


if __name__ == "__main__":
    unittest.main(verbosity=2)
