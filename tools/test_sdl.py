#!/usr/bin/env python3
"""Tests for engine_sdl.c skeleton. Run from repo root:
PYTHONDONTWRITEBYTECODE=1 python3 -B tools/test_sdl.py
Skips when gcc/pkg-config sdl3 unavailable."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import engine  # noqa: E402
HAVE = (shutil.which("gcc") and shutil.which("pkg-config"))


def sdl3_available():
    if not HAVE:
        return False
    r = subprocess.run(["pkg-config", "--modversion", "sdl3"],
                       capture_output=True, text=True)
    return r.returncode == 0


@unittest.skipUnless(sdl3_available(), "gcc + sdl3 pkg-config unavailable")
class TestSdlSkeleton(unittest.TestCase):
    """Slice 161: native SDL3 frame renders headless to PPM."""
    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory()
        cls.EXE = str(Path(cls._td.name) / "engine_sdl")
        cls.ENV = dict(os.environ, SDL_VIDEODRIVER="dummy")
        cflags = subprocess.run(["pkg-config", "--cflags", "sdl3"],
                                capture_output=True, text=True, check=True).stdout.split()
        libs = subprocess.run(["pkg-config", "--libs", "sdl3"],
                              capture_output=True, text=True, check=True).stdout.split()
        subprocess.run(["gcc", "-O1"] + cflags +
                       [str(ROOT / "tools" / "engine_sdl.c"), "-o", cls.EXE] + libs,
                       check=True, capture_output=True, text=True)

    @classmethod
    def tearDownClass(cls):
        cls._td.cleanup()


    def test_frame(self):
        with tempfile.TemporaryDirectory() as td:
            exe = self.EXE
            ppm = str(Path(td) / "frame.ppm")
            env = self.ENV
            r = subprocess.run([exe, ppm], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("frame ok", r.stdout)
            data = Path(ppm).read_bytes()
            header, _, pixels = data.partition(b"255\n")
            self.assertTrue(header.startswith(b"P6\n688 736"))
            self.assertEqual(len(pixels), 688 * 736 * 3)
            # warrior marker at cell (1,1) center pixel (6,6) approx red
            def px(x, y):
                i = (y * 688 + x) * 3
                return tuple(pixels[i:i + 3])
            self.assertEqual(px(6, 6), (255, 64, 64))
            self.assertEqual(px(18, 10), (64, 255, 255))  # colonist (4,2)
            self.assertEqual(px(0, 0), (16, 16, 24))      # background


    def _build(self, td):
        return self.EXE, self.ENV

    def test_real_spec(self):
        """Slice 162: real Map1 dims + Scen01 spawns via engine.sdl_spec
        drive the C renderer; PPM pixels land on entity cells."""
        with tempfile.TemporaryDirectory() as td:
            exe, env = self._build(td)
            base = ROOT / "Jogo original" / "Enemy Infestation"
            maplv = engine.load_level(base / "Map1.res")
            scen = engine.load_level(base / "Scen01.res")
            level = engine.Level(source="Map1+Scen01",
                                 entities=scen.entities, title=maplv.title,
                                 grid_w=maplv.grid_w, grid_h=maplv.grid_h,
                                 room_ids=maplv.room_ids)
            self.assertGreater(len(level.entities), 0)
            spec_path = Path(td) / "spec.txt"
            spec_path.write_text(engine.sdl_spec(level))
            ppm = Path(td) / "level.ppm"
            r = subprocess.run([exe, str(ppm), str(spec_path)], env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("frame ok 688x736", r.stdout)
            data = ppm.read_bytes()
            header, _, pixels = data.partition(b"255\n")
            self.assertTrue(header.startswith(b"P6\n688 736"))
            self.assertEqual(len(pixels), 688 * 736 * 3)

            def px(x, y):
                i = (y * 688 + x) * 3
                return tuple(pixels[i:i + 3])

            winner = {}
            for e in level.entities:
                winner[(e.grid_x, e.grid_y)] = engine.entity_color(e.template)
            for e in (level.entities[0], level.entities[5]):
                cx, cy = e.grid_x * 4 + 2, e.grid_y * 4 + 2
                self.assertEqual(px(cx, cy), winner[(e.grid_x, e.grid_y)],
                                 e.name)
            if (0, 0) not in winner:
                self.assertEqual(px(0, 0), engine.SDL_BG)
            # custom small spec: header dims/scale honoured (2x2 @2x)
            tiny = Path(td) / "tiny.txt"
            tiny.write_text("2 2 2 16 16 24\n1 1 255 64 64\n")
            ppm2 = Path(td) / "tiny.ppm"
            r3 = subprocess.run([exe, str(ppm2), str(tiny)], env=env,
                                capture_output=True, text=True)
            self.assertEqual(r3.returncode, 0, r3.stderr)
            self.assertIn("frame ok 4x4", r3.stdout)
            tdata = ppm2.read_bytes()
            theader, _, tpix = tdata.partition(b"255\n")
            self.assertTrue(theader.startswith(b"P6\n4 4"))
            self.assertEqual(len(tpix), 4 * 4 * 3)
            self.assertEqual(tuple(tpix[(3 * 4 + 3) * 3:(3 * 4 + 3) * 3 + 3]),
                             (255, 64, 64))
            # missing spec file: clean exit 1, no crash
            r2 = subprocess.run([exe, str(Path(td) / "x.ppm"),
                                 str(Path(td) / "nope.txt")], env=env,
                                capture_output=True, text=True)
            self.assertEqual(r2.returncode, 1)


    def test_frame_loop(self):
        """Slice 164: argv[3] frame count re-presents the spec;
        invalid counts exit 1."""
        with tempfile.TemporaryDirectory() as td:
            exe, env = self._build(td)
            tiny = Path(td) / "tiny.txt"
            tiny.write_text("2 2 2 16 16 24\n1 1 255 64 64\n")
            ppm = Path(td) / "loop.ppm"
            r = subprocess.run([exe, str(ppm), str(tiny), "3"], env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("frame 1/3 presented 4x4", r.stdout)
            self.assertIn("frame 3/3 presented 4x4", r.stdout)
            self.assertIn("frame ok 4x4", r.stdout)
            data = ppm.read_bytes()
            _, _, pixels = data.partition(b"255\n")
            self.assertEqual(len(pixels), 4 * 4 * 3)
            self.assertEqual(tuple(pixels[(3 * 4 + 3) * 3:(3 * 4 + 3) * 3 + 3]),
                             (255, 64, 64))
            for bad in ("abc", "2x", "-1", "3601"):
                rb = subprocess.run([exe, str(ppm), str(tiny), bad],
                                    env=env, capture_output=True, text=True)
                self.assertEqual(rb.returncode, 1, bad)
            # frame count 0 = unbounded: presents, then terminate
            proc0 = subprocess.Popen([exe, str(ppm), str(tiny), "0"],
                                     env=env, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True)
            try:
                self.assertIn("presented", proc0.stdout.readline())
            finally:
                proc0.terminate()
                proc0.wait(timeout=10)

    def test_live_fifo(self):
        """Slice 164: spec re-read every frame — a FIFO feed lets
        the test swap frame 2's marker colour live; the PPM
        holds the LAST presented frame."""
        with tempfile.TemporaryDirectory() as td:
            exe, env = self._build(td)
            fifo = Path(td) / "feed"
            os.mkfifo(str(fifo))
            ppm = Path(td) / "live.ppm"
            proc = subprocess.Popen([exe, str(ppm), str(fifo), "2"],
                                    env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True)

            def feed(text):
                deadline = time.time() + 10
                while True:
                    try:
                        fd = os.open(str(fifo),
                                     os.O_WRONLY | os.O_NONBLOCK)
                        break
                    except OSError:
                        if time.time() > deadline:
                            raise
                        time.sleep(0.05)
                with os.fdopen(fd, "w") as f:
                    f.write(text)

            try:
                feed("2 2 2 16 16 24\n1 1 255 64 64\n")
                line1 = proc.stdout.readline()
                self.assertIn("frame 1/2 presented", line1)
                feed("2 2 2 16 16 24\n1 1 0 255 0\n")
                rest, err = proc.communicate(timeout=10)
            except Exception:
                proc.kill()
                raise
            self.assertEqual(proc.returncode, 0, err)
            self.assertIn("frame 2/2 presented", rest)
            self.assertIn("frame ok 4x4", rest)
            data = ppm.read_bytes()
            _, _, pixels = data.partition(b"255\n")
            self.assertEqual(tuple(pixels[(3 * 4 + 3) * 3:(3 * 4 + 3) * 3 + 3]),
                             (0, 255, 0))


    def test_events_selftest(self):
        """Slice 165: argv[4]="events" pushes synthetic mouse+key
        events through the real SDL queue; the pump reports
        them and the coordinates convert to grid cells."""
        with tempfile.TemporaryDirectory() as td:
            exe, env = self._build(td)
            tiny = Path(td) / "tiny.txt"
            tiny.write_text("2 2 2 16 16 24\n1 1 255 64 64\n")
            ppm = Path(td) / "ev.ppm"
            r = subprocess.run([exe, str(ppm), str(tiny), "2", "events"],
                               env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("event mouse 26 14 1", r.stdout)
            self.assertIn("event key 13", r.stdout)  # SDLK_RETURN
            self.assertIn("frame 1/2 presented", r.stdout)
            self.assertIn("frame ok 4x4", r.stdout)
            m = re.search(r"event mouse (\d+) (\d+) 1", r.stdout)
            self.assertIsNotNone(m)
            self.assertEqual(
                engine.pixel_to_grid(int(m.group(1)), int(m.group(2)),
                                     scale=4), (6, 3))
            data = ppm.read_bytes()
            _, _, pixels = data.partition(b"255\n")
            self.assertEqual(tuple(pixels[(3 * 4 + 3) * 3:(3 * 4 + 3) * 3 + 3]),
                             (255, 64, 64))
            rb = subprocess.run([exe, str(ppm), str(tiny), "1", "bogus"],
                                env=env, capture_output=True, text=True)
            self.assertEqual(rb.returncode, 1)


    def test_sprite_blit(self):
        """Slice 167: real sseq-80 frame dumped by Python and
        blitted by C via a `sprite` spec directive; opaque
        pixels land verbatim, transparent shows background."""
        with tempfile.TemporaryDirectory() as td:
            exe, env = self._build(td)
            stdres = ROOT / "Jogo original" / "Enemy Infestation" / "Stdres.res"
            w, h, rows = engine.sprite_frame_rgba(stdres, 80)
            self.assertEqual((w, h), (18, 30))
            dump = Path(td) / "sprite.rgba"
            dump.write_bytes(engine.sprite_dump_bytes(w, h, rows))
            opaque = transparent = None
            for y, row in enumerate(rows):
                for x in range(w):
                    px4 = row[x * 4:(x + 1) * 4]
                    if px4[3] == 255 and opaque is None:
                        opaque = (x, y, tuple(px4[:3]))
                    if px4[3] == 0 and transparent is None:
                        transparent = (x, y)
            self.assertIsNotNone(opaque)
            self.assertIsNotNone(transparent)
            spec = Path(td) / "spec.txt"
            spec.write_text("40 40 4 16 16 24\n"
                            f"sprite {dump} 8 8\n")
            ppm = Path(td) / "sprite.ppm"
            r = subprocess.run([exe, str(ppm), str(spec)], env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("frame ok 160x160", r.stdout)
            data = ppm.read_bytes()
            header, _, pixels = data.partition(b"255\n")
            self.assertTrue(header.startswith(b"P6\n160 160"))
            self.assertEqual(len(pixels), 160 * 160 * 3)

            def px(x, y):
                i = (y * 160 + x) * 3
                return tuple(pixels[i:i + 3])

            ox, oy, orgb = opaque
            self.assertEqual(px(8 + ox, 8 + oy), orgb)
            tx, ty = transparent
            self.assertEqual(px(8 + tx, 8 + ty), (16, 16, 24))
            # missing dump file: exit 1
            bad = Path(td) / "bad.txt"
            bad.write_text("40 40 4 16 16 24\n"
                           f"sprite {Path(td) / 'nope.rgba'} 0 0\n")
            rb = subprocess.run([exe, str(Path(td) / "x.ppm"), str(bad)],
                                env=env, capture_output=True, text=True)
            self.assertEqual(rb.returncode, 1)


    def test_sprite_placement_real(self):
        """Slice 168: first Scen01 spawn sprite placed at native
        anchor dst in a native-size (2752x1472 @1x) window."""
        with tempfile.TemporaryDirectory() as td:
            exe, env = self._build(td)
            base = ROOT / "Jogo original" / "Enemy Infestation"
            maplv = engine.load_level(base / "Map1.res")
            scen = engine.load_level(base / "Scen01.res")
            level = engine.Level(source="Map1+Scen01",
                                 entities=scen.entities, title=maplv.title,
                                 grid_w=maplv.grid_w, grid_h=maplv.grid_h,
                                 room_ids=maplv.room_ids)
            placements = engine.sprite_placements(level, base / "Stdres.res")
            self.assertGreater(len(placements), 0)
            dst_x, dst_y, sid, dump = placements[0]
            dump_path = Path(td) / "spawn.rgba"
            dump_path.write_bytes(dump)
            w, h, rows = engine.sprite_frame_rgba(base / "Stdres.res", sid)
            opaque = None
            for yy, row in enumerate(rows):
                for xx in range(w):
                    px4 = row[xx * 4:(xx + 1) * 4]
                    if px4[3] == 255:
                        opaque = (xx, yy, tuple(px4[:3]))
                        break
                if opaque:
                    break
            self.assertIsNotNone(opaque)
            spec = Path(td) / "spec.txt"
            spec.write_text(f"{maplv.grid_w * 16} {maplv.grid_h * 8} 1 "
                            f"16 16 24\nsprite {dump_path} {dst_x} {dst_y}\n")
            ppm = Path(td) / "placed.ppm"
            r = subprocess.run([exe, str(ppm), str(spec)], env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("frame ok 2752x1472", r.stdout)
            data = ppm.read_bytes()
            header, _, pixels = data.partition(b"255\n")
            self.assertTrue(header.startswith(b"P6\n2752 1472"))
            self.assertEqual(len(pixels), 2752 * 1472 * 3)

            def px(x, y):
                i = (y * 2752 + x) * 3
                return tuple(pixels[i:i + 3])

            ox, oy, orgb = opaque
            self.assertEqual(px(dst_x + ox, dst_y + oy), orgb)


    def test_animation_two_frames(self):
        """Slice 169: sseq1280 frames 0/1 blit differently — a
        pixel transparent in frame 0 but opaque in frame 1
        shows bg, then the sprite colour."""
        with tempfile.TemporaryDirectory() as td:
            exe, env = self._build(td)
            stdres = ROOT / "Jogo original" / "Enemy Infestation" / "Stdres.res"
            w, h, rows0 = engine.sprite_frame_rgba(stdres, 1280, frame_pos=0)
            _w, _h, rows1 = engine.sprite_frame_rgba(stdres, 1280, frame_pos=1)
            spot = None
            for y in range(h):
                for x in range(w):
                    if rows0[y][x * 4 + 3] == 0 and rows1[y][x * 4 + 3] == 255:
                        spot = (x, y, tuple(rows1[y][x * 4:x * 4 + 3]))
                        break
                if spot:
                    break
            self.assertIsNotNone(spot)
            sx, sy, srgb = spot
            results = []
            for tag, rows in (("f0", rows0), ("f1", rows1)):
                dump = Path(td) / f"{tag}.rgba"
                dump.write_bytes(engine.sprite_dump_bytes(w, h, rows))
                spec = Path(td) / f"{tag}.txt"
                spec.write_text(f"40 40 4 16 16 24\nsprite {dump} 8 8\n")
                ppm = Path(td) / f"{tag}.ppm"
                r = subprocess.run([exe, str(ppm), str(spec)], env=env,
                                   capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                data = ppm.read_bytes()
                _, _, pixels = data.partition(b"255\n")
                i = ((8 + sy) * 160 + (8 + sx)) * 3
                results.append(tuple(pixels[i:i + 3]))
            self.assertEqual(results[0], (16, 16, 24))
            self.assertEqual(results[1], srgb)


    def test_animation_driver_frame(self):
        """Slice 170: a dump chosen by tick_animation_frames
        (Dexter, elapsed 50ms @ delay50 -> frame idx1) blits
        pixel-exact in the native-size window."""
        with tempfile.TemporaryDirectory() as td:
            exe, env = self._build(td)
            base = ROOT / "Jogo original" / "Enemy Infestation"
            maplv = engine.load_level(base / "Map1.res")
            scen = engine.load_level(base / "Scen01.res")
            level = engine.Level(source="x", entities=scen.entities,
                                 title=maplv.title, grid_w=maplv.grid_w,
                                 grid_h=maplv.grid_h,
                                 room_ids=maplv.room_ids)
            elapsed, frames = engine.tick_animation_frames(
                level, base / "Stdres.res", ticks=1, ms_per_tick=50)[0]
            self.assertEqual(elapsed, 50)
            dst_x, dst_y, sid, dump = frames[0]
            self.assertEqual((dst_x, dst_y, sid), (2064, 530, 1280))
            dump_path = Path(td) / "frame.rgba"
            dump_path.write_bytes(dump)
            w, h, rows = engine.sprite_frame_rgba(base / "Stdres.res", sid,
                                                  frame_pos=1)
            opaque = None
            for yy, row in enumerate(rows):
                for xx in range(w):
                    px4 = row[xx * 4:(xx + 1) * 4]
                    if px4[3] == 255:
                        opaque = (xx, yy, tuple(px4[:3]))
                        break
                if opaque:
                    break
            self.assertIsNotNone(opaque)
            spec = Path(td) / "spec.txt"
            spec.write_text(f"{maplv.grid_w * 16} {maplv.grid_h * 8} 1 "
                            f"16 16 24\nsprite {dump_path} {dst_x} {dst_y}\n")
            ppm = Path(td) / "driver.ppm"
            r = subprocess.run([exe, str(ppm), str(spec)], env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            data = ppm.read_bytes()
            _, _, pixels = data.partition(b"255\n")
            ox, oy, orgb = opaque
            i = ((dst_y + oy) * 2752 + (dst_x + ox)) * 3
            self.assertEqual(tuple(pixels[i:i + 3]), orgb)


    def test_floor_under_sprite(self):
        """Slice 171: floor directive draws under markers and
        sprites — floor pixel, marker pixel, and sprite pixel
        each land in the native-size frame."""
        with tempfile.TemporaryDirectory() as td:
            exe, env = self._build(td)
            base = ROOT / "Jogo original" / "Enemy Infestation"
            maplv = engine.load_level(base / "Map1.res")
            scen = engine.load_level(base / "Scen01.res")
            level = engine.Level(source="x", entities=scen.entities,
                                 title=maplv.title, grid_w=maplv.grid_w,
                                 grid_h=maplv.grid_h,
                                 room_ids=maplv.room_ids)
            floor_dump = Path(td) / "floor.rgba"
            floor_dump.write_bytes(engine.floor_dump_bytes(base / "Map1.res"))
            dst_x, dst_y, sid, sdump = engine.sprite_placements(
                level, base / "Stdres.res")[0]
            sprite_dump = Path(td) / "spawn.rgba"
            sprite_dump.write_bytes(sdump)
            w, h, rows = engine.sprite_frame_rgba(base / "Stdres.res", sid)
            opaque = None
            for yy, row in enumerate(rows):
                for xx in range(w):
                    px4 = row[xx * 4:(xx + 1) * 4]
                    if px4[3] == 255:
                        opaque = (xx, yy, tuple(px4[:3]))
                        break
                if opaque:
                    break
            self.assertIsNotNone(opaque)
            spec = Path(td) / "spec.txt"
            spec.write_text(
                f"{maplv.grid_w * 16} {maplv.grid_h * 8} 1 16 16 24\n"
                f"floor {floor_dump} 0 0\n"
                "5 5 255 64 64\n"
                f"sprite {sprite_dump} {dst_x} {dst_y}\n")
            ppm = Path(td) / "floor.ppm"
            r = subprocess.run([exe, str(ppm), str(spec)], env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            data = ppm.read_bytes()
            header, _, pixels = data.partition(b"255\n")
            self.assertTrue(header.startswith(b"P6\n2752 1472"))
            self.assertEqual(len(pixels), 2752 * 1472 * 3)

            def px(x, y):
                i = (y * 2752 + x) * 3
                return tuple(pixels[i:i + 3])

            self.assertEqual(px(10, 10), (82, 57, 24))    # floor
            self.assertEqual(px(5, 5), (255, 64, 64))     # marker over floor
            ox, oy, orgb = opaque
            self.assertEqual(px(dst_x + ox, dst_y + oy), orgb)  # sprite top


    def test_event_drives_click(self):
        """Slice 174: the C selftest mouse report (26,14,btn1)
        parsed + handled in Python drives ui_click_at_pixel to
        the entity at cell (6,3)."""
        with tempfile.TemporaryDirectory() as td:
            exe, env = self._build(td)
            tiny = Path(td) / "tiny.txt"
            tiny.write_text("2 2 2 16 16 24\n1 1 255 64 64\n")
            ppm = Path(td) / "ev.ppm"
            r = subprocess.run([exe, str(ppm), str(tiny), "1", "events"],
                               env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            mouse_lines = [ln for ln in r.stdout.splitlines()
                           if ln.startswith("event mouse")]
            self.assertEqual(len(mouse_lines), 1)

            def mk(t, x, y, name):
                return engine.Entity(name=name, tag='', job='', template=t,
                                     room='', grid_x=x, grid_y=y, health=0)
            decoy = mk(8, 6, 3, 'decoy')
            tgt = mk(7, 6, 3, 'tgt')
            me = mk(26, 2, 2, 'me')
            lv = engine.Level('x', [decoy, tgt, me], title='T',
                              grid_w=20, grid_h=20)
            res = engine.handle_sdl_event(lv, me, mouse_lines[0],
                                          flags=1, mode=0, scale=4)
            self.assertEqual(res, ('call428168', 1, 4, 0))


    def test_live_session(self):
        """Slice 178: Python driver ticks movement, feeds a fresh
        session_spec through a FIFO per frame (3 frames), and
        the final PPM shows Dexter's sprite (frame idx3 @150ms)
        at his post-walk anchor dst over the floor."""
        with tempfile.TemporaryDirectory() as td:
            exe, env = self._build(td)
            base = ROOT / "Jogo original" / "Enemy Infestation"
            maplv = engine.load_level(base / "Map1.res")
            scen = engine.load_level(base / "Scen01.res")
            level = engine.Level(source="x", entities=scen.entities,
                                 title=maplv.title, grid_w=maplv.grid_w,
                                 grid_h=maplv.grid_h, rooms=maplv.rooms)
            floor_path = Path(td) / "floor.rgba"
            floor_path.write_bytes(engine.floor_dump_bytes(base / "Map1.res"))
            dexter = scen.entities[0]
            self.assertTrue(engine.plan_move(level, dexter, (124, 69)))
            dexter.orders, dexter.phases = [], []
            engine.issue_order(dexter, 6, 0, 0, (124, 69), flags=1)
            dexter.payload_state['move'].update({
                'path20': 1, 'unit_w4c': 1, 'struct_eq_pathfirst': True,
                'list30stat1_nonzero': True, 'struct_eq_2c_mid': True,
                'point_eq_dd93_ax': 0, 'e210_result': 2,
                'check40e098_ax': 1, 'step_ax': 0})
            fifo = Path(td) / "feed"
            os.mkfifo(str(fifo))
            ppm = Path(td) / "session.ppm"
            proc = subprocess.Popen([exe, str(ppm), str(fifo), "3"],
                                    env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True)

            def feed(text):
                deadline = time.time() + 15
                while True:
                    try:
                        fd = os.open(str(fifo),
                                     os.O_WRONLY | os.O_NONBLOCK)
                        break
                    except OSError:
                        if time.time() > deadline:
                            raise
                        time.sleep(0.05)
                with os.fdopen(fd, "w") as f:
                    f.write(text)

            try:
                for t in range(3):
                    engine.advance_orders(level)   # Dexter steps 1 node
                    spec = engine.session_spec(level, base / "Stdres.res",
                                               floor_path, Path(td) / "dumps",
                                               (t + 1) * 50)
                    feed(spec)
                    line = proc.stdout.readline()
                    self.assertIn(f"frame {t + 1}/3 presented", line)
                rest, err = proc.communicate(timeout=10)
            except Exception:
                proc.kill()
                raise
            self.assertEqual(proc.returncode, 0, err)
            # Dexter walked 3 nodes from (130,71); frame idx3 @150ms
            self.assertEqual(dexter.payload_state['move']['step_count'], 3)
            gx, gy = dexter.grid_x, dexter.grid_y
            dst_x, dst_y = gx * 16 - 16, gy * 8 - 38
            w, h, rows = engine.sprite_frame_rgba(base / "Stdres.res", 1280,
                                                  frame_pos=3)
            opaque = None
            for yy, row in enumerate(rows):
                for xx in range(w):
                    px4 = row[xx * 4:(xx + 1) * 4]
                    if px4[3] == 255:
                        opaque = (xx, yy, tuple(px4[:3]))
                        break
                if opaque:
                    break
            self.assertIsNotNone(opaque)
            data = ppm.read_bytes()
            _, _, pixels = data.partition(b"255\n")
            self.assertEqual(len(pixels), 2752 * 1472 * 3)

            def px(x, y):
                i = (y * 2752 + x) * 3
                return tuple(pixels[i:i + 3])

            self.assertEqual(px(10, 10), (82, 57, 24))       # floor
            ox, oy, orgb = opaque
            self.assertEqual(px(dst_x + ox, dst_y + oy), orgb)  # sprite


    def test_bidirectional_session(self):
        """Slice 179: C selftest events (mouse 26,14 + RETURN)
        arrive before frame 1's presented line; pumping them
        with apply_order issues order8 on Dexter (flags4 clears
        his walk order), then frame 2 renders the new state."""
        with tempfile.TemporaryDirectory() as td:
            exe, env = self._build(td)
            base = ROOT / "Jogo original" / "Enemy Infestation"
            maplv = engine.load_level(base / "Map1.res")
            scen = engine.load_level(base / "Scen01.res")
            level = engine.Level(source="x", entities=scen.entities,
                                 title=maplv.title, grid_w=maplv.grid_w,
                                 grid_h=maplv.grid_h, rooms=maplv.rooms)
            floor_path = Path(td) / "floor.rgba"
            floor_path.write_bytes(engine.floor_dump_bytes(base / "Map1.res"))
            dexter = scen.entities[0]
            self.assertTrue(engine.plan_move(level, dexter, (124, 69)))
            dexter.orders, dexter.phases = [], []
            engine.issue_order(dexter, 6, 0, 0, (124, 69), flags=1)
            dexter.payload_state['move'].update({
                'path20': 1, 'unit_w4c': 1, 'struct_eq_pathfirst': True,
                'list30stat1_nonzero': True, 'struct_eq_2c_mid': True,
                'point_eq_dd93_ax': 0, 'e210_result': 2,
                'check40e098_ax': 1, 'step_ax': 0})
            fifo = Path(td) / "feed"
            os.mkfifo(str(fifo))
            ppm = Path(td) / "bidir.ppm"
            proc = subprocess.Popen(
                [exe, str(ppm), str(fifo), "2", "events"],
                env=env, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True)

            def feed(text):
                deadline = time.time() + 15
                while True:
                    try:
                        fd = os.open(str(fifo),
                                     os.O_WRONLY | os.O_NONBLOCK)
                        break
                    except OSError:
                        if time.time() > deadline:
                            raise
                        time.sleep(0.05)
                with os.fdopen(fd, "w") as f:
                    f.write(text)

            try:
                engine.advance_orders(level)       # Dexter steps 1 node
                stepped_grid = (dexter.grid_x, dexter.grid_y)
                feed(engine.session_spec(level, base / "Stdres.res",
                                         floor_path, Path(td) / "d",
                                         50))
                collected = []
                while True:
                    line = proc.stdout.readline()
                    self.assertNotEqual(line, "")   # EOF before presented
                    collected.append(line)
                    if "presented" in line:
                        break
                self.assertTrue(any("event mouse 26 14 1" in ln
                                    for ln in collected))
                results = engine.pump_session_events(
                    collected, level, dexter, flags=1, mode=0, scale=4,
                    apply_order=True, f120=7, edi=1, c425720_ax=1,
                    resolve_seams={'lookup_nonzero': True})
                # mouse order8 issued (flags4 clears the walk order6),
                # key reported
                self.assertIn(('order', 8, 4, None, (1, True, True, False)),
                              results)
                self.assertIn(("key", 13), results)
                self.assertEqual(dexter.orders, [(8, 0, 0, None)])
                # frame 2: order8 head executes (no walk step)
                engine.advance_orders(level)
                feed(engine.session_spec(level, base / "Stdres.res",
                                         floor_path, Path(td) / "d",
                                         100))
                rest, err = proc.communicate(timeout=10)
            except Exception:
                proc.kill()
                raise
            self.assertEqual(proc.returncode, 0, err)
            self.assertIn("frame 2/2 presented", rest)
            self.assertEqual(dexter.payload_state['move']['step_count'], 1)
            dst_x, dst_y = stepped_grid[0] * 16 - 16, stepped_grid[1] * 8 - 38
            w, h, rows = engine.sprite_frame_rgba(base / "Stdres.res", 1280,
                                                  frame_pos=2)
            opaque = None
            for yy, row in enumerate(rows):
                for xx in range(w):
                    px4 = row[xx * 4:(xx + 1) * 4]
                    if px4[3] == 255:
                        opaque = (xx, yy, tuple(px4[:3]))
                        break
                if opaque:
                    break
            self.assertIsNotNone(opaque)
            data = ppm.read_bytes()
            _, _, pixels = data.partition(b"255\n")

            def px(x, y):
                i = (y * 2752 + x) * 3
                return tuple(pixels[i:i + 3])

            self.assertEqual(px(10, 10), (82, 57, 24))
            ox, oy, orgb = opaque
            self.assertEqual(px(dst_x + ox, dst_y + oy), orgb)


    def test_floor_with_rooms(self):
        """Slice 181: room-outlined floor dump blits at native
        size — a room vertex is yellow, floor interior intact."""
        with tempfile.TemporaryDirectory() as td:
            exe, env = self._build(td)
            base = ROOT / "Jogo original" / "Enemy Infestation"
            maplv = engine.load_level(base / "Map1.res")
            floor_path = Path(td) / "floor_rooms.rgba"
            floor_path.write_bytes(
                engine.floor_with_rooms_dump(base / "Map1.res"))
            vx, vy = maplv.rooms[0].points[0]
            spec = Path(td) / "spec.txt"
            spec.write_text(f"{maplv.grid_w * 16} {maplv.grid_h * 8} 1 "
                            f"16 16 24\nfloor {floor_path} 0 0\n")
            ppm = Path(td) / "rooms.ppm"
            r = subprocess.run([exe, str(ppm), str(spec)], env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("frame ok 2752x1472", r.stdout)
            data = ppm.read_bytes()
            _, _, pixels = data.partition(b"255\n")
            self.assertEqual(len(pixels), 2752 * 1472 * 3)

            def px(x, y):
                i = (y * 2752 + x) * 3
                return tuple(pixels[i:i + 3])

            self.assertEqual(px(vx, vy), (255, 255, 0))
            self.assertEqual(px(10, 10), (82, 57, 24))


    def test_floor_with_roofs(self):
        """Slice 183: roof-blitted floor dump at native size —
        roof interior pixel lands, plain floor pixel intact."""
        with tempfile.TemporaryDirectory() as td:
            exe, env = self._build(td)
            base = ROOT / "Jogo original" / "Enemy Infestation"
            maplv = engine.load_level(base / "Map1.res")
            floor_path = Path(td) / "floor_roofs.rgba"
            floor_path.write_bytes(
                engine.floor_with_roofs_dump(base / "Map1.res"))
            roof = maplv.roofs[0]
            spec = Path(td) / "spec.txt"
            spec.write_text(f"{maplv.grid_w * 16} {maplv.grid_h * 8} 1 "
                            f"16 16 24\nfloor {floor_path} 0 0\n")
            ppm = Path(td) / "roofs.ppm"
            r = subprocess.run([exe, str(ppm), str(spec)], env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("frame ok 2752x1472", r.stdout)
            data = ppm.read_bytes()
            _, _, pixels = data.partition(b"255\n")
            self.assertEqual(len(pixels), 2752 * 1472 * 3)

            def px(x, y):
                i = (y * 2752 + x) * 3
                return tuple(pixels[i:i + 3])

            self.assertEqual(px(10, 10), (82, 57, 24))
            # expected: LAST roof covering the probe point wins
            blk, bdata = engine.blk0.parse_file(base / "Map1.res")
            pals = [e for e in blk.entries if e.type == "pal0"]
            palette = engine.assets.parse_palette(
                engine.assets._payload(bdata, pals[0]))
            pt = (roof.x + 10, roof.y + 10)
            exp = None
            for r in maplv.roofs:
                ce = blk.entry("cbmp", r.sprite_ids[0])
                c = engine.assets.parse_cbmp(
                    engine.assets._payload(bdata, ce))
                if not (r.x <= pt[0] < r.x + c.width and
                        r.y <= pt[1] < r.y + c.height):
                    continue
                _sw, _sh, srows, ch = engine.assets.cbmp_to_png_bytes(
                    c, palette)
                sx, sy = pt[0] - r.x, pt[1] - r.y
                if ch == 3:
                    exp = tuple(srows[sy][sx * 3:sx * 3 + 3])
                elif srows[sy][sx * 4 + 3] == 255:
                    exp = tuple(srows[sy][sx * 4:sx * 4 + 3])
            self.assertIsNotNone(exp)
            self.assertEqual(px(*pt), exp)


    def test_floor_with_roofs_segment1(self):
        """Slice 184: segment=1 roof variants blit instead of
        segment 0 (probe pixel = last covering roof seg1)."""
        with tempfile.TemporaryDirectory() as td:
            exe, env = self._build(td)
            base = ROOT / "Jogo original" / "Enemy Infestation"
            maplv = engine.load_level(base / "Map1.res")
            floor_path = Path(td) / "floor_seg1.rgba"
            floor_path.write_bytes(engine.floor_with_roofs_dump(
                base / "Map1.res", segment=1))
            blk, bdata = engine.blk0.parse_file(base / "Map1.res")
            pals = [e for e in blk.entries if e.type == "pal0"]
            palette = engine.assets.parse_palette(
                engine.assets._payload(bdata, pals[0]))
            pt = (maplv.roofs[0].x + 10, maplv.roofs[0].y + 10)
            exp = None
            for r in maplv.roofs:
                ce = blk.entry("cbmp", r.sprite_ids[1])
                c = engine.assets.parse_cbmp(
                    engine.assets._payload(bdata, ce))
                if not (r.x <= pt[0] < r.x + c.width and
                        r.y <= pt[1] < r.y + c.height):
                    continue
                _sw, _sh, srows, ch = engine.assets.cbmp_to_png_bytes(
                    c, palette)
                sx, sy = pt[0] - r.x, pt[1] - r.y
                if ch == 3:
                    exp = tuple(srows[sy][sx * 3:sx * 3 + 3])
                elif srows[sy][sx * 4 + 3] == 255:
                    exp = tuple(srows[sy][sx * 4:sx * 4 + 3])
            self.assertIsNotNone(exp)
            spec = Path(td) / "spec.txt"
            spec.write_text(f"{maplv.grid_w * 16} {maplv.grid_h * 8} 1 "
                            f"16 16 24\nfloor {floor_path} 0 0\n")
            ppm = Path(td) / "seg1.ppm"
            r = subprocess.run([exe, str(ppm), str(spec)], env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            data = ppm.read_bytes()
            _, _, pixels = data.partition(b"255\n")
            i = (pt[1] * 2752 + pt[0]) * 3
            self.assertEqual(tuple(pixels[i:i + 3]), exp)


    def test_floor_with_doors(self):
        """Slice 186: door-blitted floor dump at native size —
        type-2 door sprite pixel lands at its spawn point."""
        with tempfile.TemporaryDirectory() as td:
            exe, env = self._build(td)
            base = ROOT / "Jogo original" / "Enemy Infestation"
            maplv = engine.load_level(base / "Map1.res")
            floor_path = Path(td) / "floor_doors.rgba"
            floor_path.write_bytes(engine.floor_with_doors_dump(
                base / "Map1.res", base / "Stdres.res"))
            d2 = next(d for d in maplv.doors if d.fields[0] == 2)
            _kind, sx, sy = engine.assets.door_spawn_point(d2)
            spec = Path(td) / "spec.txt"
            spec.write_text(f"{maplv.grid_w * 16} {maplv.grid_h * 8} 1 "
                            f"16 16 24\nfloor {floor_path} 0 0\n")
            ppm = Path(td) / "doors.ppm"
            r = subprocess.run([exe, str(ppm), str(spec)], env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("frame ok 2752x1472", r.stdout)
            data = ppm.read_bytes()
            _, _, pixels = data.partition(b"255\n")
            self.assertEqual(len(pixels), 2752 * 1472 * 3)

            def px(x, y):
                i = (y * 2752 + x) * 3
                return tuple(pixels[i:i + 3])

            # slice 189 chain: spawn - anchor (11,65), first opaque (8,0)
            self.assertEqual(px(sx - 11 + 8, sy - 65), (53, 52, 28))
            self.assertEqual(px(10, 10), (82, 57, 24))


    def test_floor_combined(self):
        """Slice 187: combined floor (roofs+doors+outlines) at
        native size — every layer's probe pixel lands."""
        with tempfile.TemporaryDirectory() as td:
            exe, env = self._build(td)
            base = ROOT / "Jogo original" / "Enemy Infestation"
            maplv = engine.load_level(base / "Map1.res")
            floor_path = Path(td) / "combined.rgba"
            floor_path.write_bytes(engine.combined_floor_dump(
                base / "Map1.res", base / "Stdres.res"))
            vx, vy = maplv.rooms[0].points[0]
            spec = Path(td) / "spec.txt"
            spec.write_text(f"{maplv.grid_w * 16} {maplv.grid_h * 8} 1 "
                            f"16 16 24\nfloor {floor_path} 0 0\n")
            ppm = Path(td) / "combined.ppm"
            r = subprocess.run([exe, str(ppm), str(spec)], env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            data = ppm.read_bytes()
            _, _, pixels = data.partition(b"255\n")
            self.assertEqual(len(pixels), 2752 * 1472 * 3)

            def px(x, y):
                i = (y * 2752 + x) * 3
                return tuple(pixels[i:i + 3])

            self.assertEqual(px(vx, vy), (255, 255, 0))
            self.assertEqual(px(1694, 130), (16, 24, 33))
            self.assertEqual(px(651, 848), (53, 52, 28))
            self.assertEqual(px(10, 10), (82, 57, 24))


    def test_live_session_combined(self):
        """Slice 188: live session over the COMBINED floor
        (roofs+doors+outlines) — one FIFO frame shows Dexter's
        stepped sprite over the composed floor layers."""
        with tempfile.TemporaryDirectory() as td:
            exe, env = self._build(td)
            base = ROOT / "Jogo original" / "Enemy Infestation"
            maplv = engine.load_level(base / "Map1.res")
            scen = engine.load_level(base / "Scen01.res")
            level = engine.Level(source="x", entities=scen.entities,
                                 title=maplv.title, grid_w=maplv.grid_w,
                                 grid_h=maplv.grid_h, rooms=maplv.rooms)
            dexter = scen.entities[0]
            self.assertTrue(engine.plan_move(level, dexter, (124, 69)))
            dexter.orders, dexter.phases = [], []
            engine.issue_order(dexter, 6, 0, 0, (124, 69), flags=1)
            dexter.payload_state['move'].update({
                'path20': 1, 'unit_w4c': 1, 'struct_eq_pathfirst': True,
                'list30stat1_nonzero': True, 'struct_eq_2c_mid': True,
                'point_eq_dd93_ax': 0, 'e210_result': 2,
                'check40e098_ax': 1, 'step_ax': 0})
            engine.advance_orders(level)   # Dexter steps 1 node
            stepped = (dexter.grid_x, dexter.grid_y)
            fifo = Path(td) / "feed"
            os.mkfifo(str(fifo))
            ppm = Path(td) / "combined_session.ppm"
            proc = subprocess.Popen([exe, str(ppm), str(fifo), "1"],
                                    env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True)

            def feed(text):
                deadline = time.time() + 15
                while True:
                    try:
                        fd = os.open(str(fifo),
                                     os.O_WRONLY | os.O_NONBLOCK)
                        break
                    except OSError:
                        if time.time() > deadline:
                            raise
                        time.sleep(0.05)
                with os.fdopen(fd, "w") as f:
                    f.write(text)

            try:
                feed(engine.session_spec(
                    level, base / "Stdres.res", Path(td) / "unused.rgba",
                    Path(td) / "dumps", 50,
                    floor_dump=engine.combined_floor_dump(
                        base / "Map1.res", base / "Stdres.res")))
                rest, err = proc.communicate(timeout=15)
            except Exception:
                proc.kill()
                raise
            self.assertEqual(proc.returncode, 0, err)
            self.assertIn("frame 1/1 presented", rest)
            data = ppm.read_bytes()
            _, _, pixels = data.partition(b"255\n")
            self.assertEqual(len(pixels), 2752 * 1472 * 3)

            def px(x, y):
                i = (y * 2752 + x) * 3
                return tuple(pixels[i:i + 3])

            vx, vy = maplv.rooms[0].points[0]
            self.assertEqual(px(vx, vy), (255, 255, 0))       # outline
            self.assertEqual(px(1694, 130), (16, 24, 33))     # roof
            self.assertEqual(px(651, 848), (53, 52, 28))      # door
            self.assertEqual(px(10, 10), (82, 57, 24))        # floor
            # Dexter sprite frame idx1 at his post-step anchor dst
            dst_x, dst_y = stepped[0] * 16 - 16, stepped[1] * 8 - 38
            w, h, rows = engine.sprite_frame_rgba(base / "Stdres.res", 1280,
                                                  frame_pos=1)
            opaque = None
            for yy, row in enumerate(rows):
                for xx in range(w):
                    px4 = row[xx * 4:(xx + 1) * 4]
                    if px4[3] == 255:
                        opaque = (xx, yy, tuple(px4[:3]))
                        break
                if opaque:
                    break
            ox, oy, orgb = opaque
            self.assertEqual(px(dst_x + ox, dst_y + oy), orgb)


if __name__ == "__main__":
    unittest.main(verbosity=2)
