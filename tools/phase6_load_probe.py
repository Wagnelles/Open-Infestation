#!/usr/bin/env python3
"""Phase 6 S3 live gate probe: TITLE -> Load Game -> GAME (SAVE9999).

Test-mode injection selects Load Game, first proves a corrupt
user save stays in the menu with load_error (pinned negative),
then loads SAVE9999 (title-receipted pair Scen04->Map2 per S0),
asserts entity pinned equality vs engine.load_save snapshot,
and live-captures the first GAME frame vs oracle (floor crop
at camera + markers + sprite placements). Budgets as S2."""
import json, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / 'tools'
sys.path.insert(0, str(TOOLS))
import ei_game, engine  # noqa: E402
from phase2_probe import decode_png  # noqa: E402
from phase6_game_probe import parse_dump  # noqa: E402

WORK = Path('/tmp/p6load')
W, H = 800, 600


def main():
    gates = {}
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / 'saves').mkdir(exist_ok=True)
    (WORK / 'saves' / 'junk.res').write_bytes(b'junk')
    subprocess.run(['xdotool', 'mousemove', '1700', '700', 'mousemove', '1750', '720'], capture_output=True)
    time.sleep(0.5)
    app = ei_game.GameApp(WORK)
    try:
        ev, last = app.start()
        gates['title_presented'] = 'presented' in last
        def inject(line):
            parsed = engine.parse_sdl_event_line(line)
            assert parsed is not None, line
            return app.handle_event(parsed)
        inject(f'event key {ei_game.KEY_DOWN}'); inject(f'event key {ei_game.KEY_DOWN}')
        gates['load_label_selected'] = ei_game.MENU_LABELS_ASSUMED[app.selection] == 'Load Game'
        inject(f'event key {ei_game.KEY_RETURN}')
        gates['loadlist'] = app.state == 'loadlist' and len(app.load_list) == 21
        inject(f'event key {ei_game.KEY_UP}')
        gates['junk_selected'] = app.load_list[app.load_selection][0].name == 'junk.res'
        inject(f'event key {ei_game.KEY_RETURN}')
        gates['corrupt_stays_menu'] = app.state == 'loadlist' and app.load_error is not None
        print(f'corrupt negative: state={app.state} error={app.load_error}', flush=True)
        inject(f'event key {ei_game.KEY_UP}')
        gates['save9999_selected'] = app.load_list[app.load_selection][0].name == 'SAVE9999.RES'
        inject(f'event key {ei_game.KEY_RETURN}')
        gates['game_state'] = app.state == 'game'
        gates['pairing_map2'] = app.level.source == 'Map2+SAVE9999.RES'
        sv = engine.load_save(ei_game.BASE / 'SAVE9999.RES')
        pin = ('name', 'tag', 'grid_x', 'grid_y', 'health', 'role', 'job', 'template', 'room', 'behaviours')
        gates['entities_eq_save'] = [{k: getattr(e, k) for k in pin} for e in app.level.entities] == [{k: getattr(e, k) for k in pin} for e in sv.entities]
        spec = app.spec_for_state()
        ev2, last2 = app.drv.step(spec)
        gates['game_presented'] = 'presented' in last2
        print(f'game: {last2} cam={app.cam} source={app.level.source}', flush=True)
        fw, fh, frgba = parse_dump(app.floor_path.read_bytes())
        exp = bytearray(W * H * 3)
        bg = engine.SDL_BG
        for yy in range(H):
            for xx in range(W):
                o = (yy * W + xx) * 3
                fx, fy = xx - app.cam[0], yy - app.cam[1]
                if 0 <= fx < fw and 0 <= fy < fh:
                    fo = (fy * fw + fx) * 4
                    exp[o:o + 3] = frgba[fo:fo + 3]
                else:
                    exp[o:o + 3] = bytes(bg)
        mset = set()
        for ent in app.level.entities:
            if 0 <= ent.grid_x < app.level.grid_w and 0 <= ent.grid_y < app.level.grid_h:
                r, g, b = engine.entity_color(ent.template)
                o = (ent.grid_y * W + ent.grid_x) * 3
                exp[o:o + 3] = bytes((r, g, b)); mset.add((ent.grid_x, ent.grid_y))
        sprite_rects = []
        for dst_x, dst_y, sid, dump in engine.sprite_placements(app.level, ei_game.BASE / 'Stdres.res'):
            sw2, sh2, srgba = parse_dump(dump)
            sx, sy = dst_x + app.cam[0], dst_y + app.cam[1]
            sprite_rects.append((sx, sy, sw2, sh2))
            for yy in range(sh2):
                for xx in range(sw2):
                    px = srgba[(yy * sw2 + xx) * 4:(yy * sw2 + xx) * 4 + 4]
                    if len(px) == 4 and px[3] == 255 and 0 <= sx + xx < W and 0 <= sy + yy < H:
                        o = ((sy + yy) * W + (sx + xx)) * 3
                        exp[o:o + 3] = px[:3]
        cap = WORK / 'load.png'
        r = subprocess.run(['spectacle', '-b', '-f', '-o', str(cap)], capture_output=True, text=True, timeout=90)
        gates['spectacle_rc0'] = r.returncode == 0
        cw, chh, cch, cdata = decode_png(cap)
        def cpat(x, y):
            o = (y * cw + x) * cch
            return cdata[o:o + 3]
        def epat(x, y):
            o = (y * W + x) * 3
            return exp[o:o + 3]
        pts = [(xx, yy) for yy in range(0, H, 37) for xx in range(0, W, 37)]
        def score(wx, wy):
            return sum(1 for xx, yy in pts if any(abs(int(a) - int(b)) > 1 for a, b in zip(epat(xx, yy), cpat(wx + xx, wy + yy))))
        best = None
        for wy in range(0, chh - H + 1, 8):
            for wx in range(0, cw - W + 1, 8):
                s = score(wx, wy)
                if best is None or s < best[0]: best = (s, wx, wy)
        s0, bx, by = best
        for wy in range(max(0, by - 8), min(chh - H, by + 8) + 1):
            for wx in range(max(0, bx - 8), min(cw - W, bx + 8) + 1):
                s = score(wx, wy)
                if s < best[0]: best = (s, wx, wy)
        OX, OY = best[1], best[2]
        gates['register_exact'] = best[0] == 0
        print(f'origin=({OX},{OY}) sampled_wrong={best[0]}', flush=True)
        def in_sprite(x, y):
            return any(sx <= x < sx + sw and sy <= y < sy + sh for sx, sy, sw, sh in sprite_rects)
        floor_wrong = sprite_wrong = marker_wrong = 0
        for yy in range(H):
            crow = cdata[((OY + yy) * cw + OX) * cch:((OY + yy) * cw + OX) * cch + W * cch]
            erow = exp[yy * W * 3:(yy + 1) * W * 3]
            for xx in range(W):
                e = erow[xx * 3:xx * 3 + 3]; g = crow[xx * cch:xx * cch + 3]
                if e == g: continue
                if max(abs(int(a) - int(b)) for a, b in zip(e, g)) <= 1: continue
                if in_sprite(xx, yy): sprite_wrong += 1
                elif (xx, yy) in mset: marker_wrong += 1
                else: floor_wrong += 1
        gates['floor_wrong'] = floor_wrong; gates['floor_le'] = floor_wrong <= 480
        gates['sprite_wrong'] = sprite_wrong; gates['sprite_le'] = sprite_wrong <= 10
        gates['marker_wrong'] = marker_wrong; gates['markers_exact'] = marker_wrong == 0
        print(f'floor={floor_wrong} sprite={sprite_wrong} marker={marker_wrong}', flush=True)
    finally:
        app.stop()
    print('GATES ' + json.dumps(gates, indent=1))
    ok = all(v is True for k, v in gates.items() if not k.endswith('_wrong'))
    print('LOAD GATE', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
