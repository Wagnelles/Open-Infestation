#!/usr/bin/env python3
"""Phase 4 S3 live screenshot gates (load step + post-move step).

Reuses the Phase 2 live-probe pattern (tools/phase2_probe.py:
decode_png, standalone_floor_rgb oracle, 1920x1080 handcrafted
spec, native Wayland SDL driver, spectacle -b -f capture,
template registration). Two captures from ONE moved level:
  intermediate: Dexter (129,71) after 1 advance, sprite client
                (1216,138) [= dst(2048,530) - offset(832,392)]
  post-move:    Dexter (124,69) final, sprite client (1136,122)
                [= dst(1968,514) - offset(832,392)]
Markers recomputed from the live level state at each stage.
Budgets per Phase 2: floor wrong <=0.1%, sprite wrong <=10,
markers wrong == 0, registration sampled wrong == 0."""
import hashlib, json, os, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / 'tools'
sys.path.insert(0, str(TOOLS))
import engine  # noqa: E402
from phase2_probe import decode_png, standalone_floor_rgb  # noqa: E402

WORK = Path('/tmp/p4shots')
FIXTURE = ROOT / 'samples' / 'map1_floor.png'
FIXTURE_SHA = 'bddf45a1b10a101058d7471b09e14771003aea6e7e87a85994ef2344349db3ff'
OFFSET = (832, 392)
CLIENT_W, CLIENT_H = 1920, 1080
GOAL = (124, 69)


def build_moved_level(base):
    maplv = engine.load_level(base / 'Map1.res')
    scen = engine.load_level(base / 'Scen01.res')
    level = engine.Level(source='x', entities=scen.entities,
                         title=maplv.title, grid_w=maplv.grid_w,
                         grid_h=maplv.grid_h, rooms=maplv.rooms)
    dexter = scen.entities[0]
    assert (dexter.grid_x, dexter.grid_y) == (130, 71)
    path = engine.find_path(level, (130, 71), GOAL)
    assert engine.plan_move(level, dexter, GOAL)
    dexter.orders, dexter.phases = [], []
    engine.issue_order(dexter, 6, 0, 0, GOAL, flags=1)
    dexter.payload_state['move'].update({
        'path20': 1, 'unit_w4c': 1, 'struct_eq_pathfirst': True,
        'list30stat1_nonzero': True, 'struct_eq_2c_mid': True,
        'point_eq_dd93_ax': 0, 'e210_result': 2, 'check40e098_ax': 1,
        'step_ax': 0})
    return level, dexter, path


def markers_of(level):
    out = []
    for ent in level.entities:
        if 0 <= ent.grid_x < level.grid_w and 0 <= ent.grid_y < level.grid_h:
            r, g, b = engine.entity_color(ent.template)
            out.append((ent.grid_x, ent.grid_y, r, g, b))
    return out


def main():
    gates = {}
    WORK.mkdir(parents=True, exist_ok=True)
    base = ROOT / 'Jogo original' / 'Enemy Infestation'
    subprocess.run(['xdotool', 'mousemove', '1700', '700',
                    'mousemove', '1750', '720'], capture_output=True)
    time.sleep(0.5)
    sha = hashlib.sha256(FIXTURE.read_bytes()).hexdigest()
    gates['fixture_sha'] = sha == FIXTURE_SHA
    fw, fh, _fch, _fix = decode_png(FIXTURE)
    gates['fixture_dims'] = (fw, fh) == (2752, 1472)
    sw0, sh0, srgb0, _sidx, _spal = standalone_floor_rgb(base / 'Map1.res', 198)
    gates['standalone_dims'] = (sw0, sh0) == (2752, 1472)
    (WORK / 'floor.rgba').write_bytes(engine.floor_dump_bytes(base / 'Map1.res'))
    sw, sh, srows = engine.sprite_frame_rgba(base / 'Stdres.res', 1280, frame_pos=1)
    (WORK / 'sprite.rgba').write_bytes(engine.sprite_dump_bytes(sw, sh, srows))
    cflags = subprocess.run(['pkg-config', '--cflags', 'sdl3'], capture_output=True, text=True, check=True).stdout.split()
    libs = subprocess.run(['pkg-config', '--libs', 'sdl3'], capture_output=True, text=True, check=True).stdout.split()
    exe = WORK / 'engine_sdl'
    subprocess.run(['gcc', '-O1'] + cflags + [str(TOOLS / 'engine_sdl.c'), '-o', str(exe)] + libs, check=True)
    level, dexter, path = build_moved_level(base)
    stages = []
    for i in range(len(path)):
        if i == len(path) - 1:
            dexter.payload_state['move']['step_ax'] = 1
        engine.advance_orders(level)
        if i == 0:
            stages.append(('intermediate', (dexter.grid_x, dexter.grid_y), (1216, 138), markers_of(level)))
    assert (dexter.grid_x, dexter.grid_y) == GOAL, dexter
    stages.append(('postmove', GOAL, (1136, 122), markers_of(level)))
    for label, grid, (sx, sy), markers in stages:
        tag = f'{label}:'
        gates[tag + 'dexter_grid'] = grid == ((129, 71) if label == 'intermediate' else GOAL)
        gates[tag + 'markers26'] = len(markers) == 26
        bg = engine.SDL_BG
        spec_lines = [f'{CLIENT_W} {CLIENT_H} 1 {bg[0]} {bg[1]} {bg[2]}',
                      f'floor {WORK}/floor.rgba {-OFFSET[0]} {-OFFSET[1]}']
        spec_lines += [f'{x} {y} {r} {g} {b}' for x, y, r, g, b in markers]
        spec_lines.append(f'sprite {WORK}/sprite.rgba {sx} {sy}')
        spec = WORK / f'{label}.spec'
        spec.write_text('\n'.join(spec_lines) + '\n')
        exp = bytearray(CLIENT_W * CLIENT_H * 3)
        for yy in range(CLIENT_H):
            src = ((yy + OFFSET[1]) * sw0 + OFFSET[0]) * 3
            exp[yy * CLIENT_W * 3:(yy + 1) * CLIENT_W * 3] = srgb0[src:src + CLIENT_W * 3]
        for mx, my, r, g, b in markers:
            o = (my * CLIENT_W + mx) * 3
            exp[o:o + 3] = bytes((r, g, b))
        for yy in range(sh):
            for xx in range(sw):
                px = srows[yy][xx * 4:xx * 4 + 4]
                if len(px) == 4 and px[3] == 255:
                    o = ((sy + yy) * CLIENT_W + (sx + xx)) * 3
                    exp[o:o + 3] = px[:3]
        env = dict(os.environ, SDL_VIDEODRIVER='wayland', SDL_RENDER_DRIVER='software')
        runlog = open(WORK / f'{label}.log', 'w')
        proc = subprocess.Popen([str(exe), str(WORK / f'{label}.ppm'), str(spec), '3600'], env=env, stdout=runlog, stderr=subprocess.STDOUT)
        def last_frame():
            runlog.flush()
            try:
                lines = (WORK / f'{label}.log').read_text().splitlines()
            except Exception:
                return ''
            fr = [l for l in lines if 'presented' in l]
            return fr[-1] if fr else ''
        try:
            deadline = time.time() + 15
            while time.time() < deadline and 'presented' not in last_frame():
                time.sleep(0.2)
            gates[tag + 'presenting'] = 'presented' in last_frame()
            cap = WORK / f'{label}.png'
            t0 = time.time(); frame_before = last_frame()
            r = subprocess.run(['spectacle', '-b', '-f', '-o', str(cap)], capture_output=True, text=True, timeout=90)
            frame_after = last_frame()
            gates[tag + 'spectacle_rc0'] = r.returncode == 0
            gates[tag + 'presenting_throughout'] = bool(frame_before and frame_after and frame_before != frame_after and proc.poll() is None)
            print(f'{label}: spectacle rc={r.returncode} dt={time.time()-t0:.1f}s last={frame_after!r}', flush=True)
            cw, chh, cch, cdata = decode_png(cap)
            def cpat(x, y):
                o = (y * cw + x) * cch
                return cdata[o:o + 3]
            def epat(x, y):
                o = (y * CLIENT_W + x) * 3
                return exp[o:o + 3]
            pts = [(xx, yy) for yy in range(0, CLIENT_H, 97) for xx in range(0, CLIENT_W, 97)]
            def score(wx, wy):
                return sum(1 for xx, yy in pts if any(abs(int(a) - int(b)) > 1 for a, b in zip(epat(xx, yy), cpat(wx + xx, wy + yy))))
            best = None
            for wy in range(0, chh - CLIENT_H + 1, 8):
                for wx in range(0, cw - CLIENT_W + 1, 8):
                    s = score(wx, wy)
                    if best is None or s < best[0]:
                        best = (s, wx, wy)
            s0, bx, by = best
            for wy in range(max(0, by - 8), min(chh - CLIENT_H, by + 8) + 1):
                for wx in range(max(0, bx - 8), min(cw - CLIENT_W, bx + 8) + 1):
                    s = score(wx, wy)
                    if s < best[0]:
                        best = (s, wx, wy)
            gates[tag + 'register_exact'] = best[0] == 0
            OX, OY = best[1], best[2]
            print(f'{label}: origin=({OX},{OY}) sampled_wrong={best[0]} capture={cw}x{chh}', flush=True)
            mset = {(mx, my) for mx, my, *_ in markers}
            floor_wrong = sprite_wrong = marker_wrong = 0
            for yy in range(CLIENT_H):
                crow = cdata[((OY + yy) * cw + OX) * cch:((OY + yy) * cw + OX) * cch + CLIENT_W * cch]
                erow = exp[yy * CLIENT_W * 3:(yy + 1) * CLIENT_W * 3]
                for xx in range(CLIENT_W):
                    e = erow[xx * 3:xx * 3 + 3]
                    g = crow[xx * cch:xx * cch + 3]
                    if e == g:
                        continue
                    if max(abs(int(a) - int(b)) for a, b in zip(e, g)) <= 1:
                        continue
                    if sx <= xx < sx + sw and sy <= yy < sy + sh:
                        sprite_wrong += 1
                    elif (xx, yy) in mset:
                        marker_wrong += 1
                    else:
                        floor_wrong += 1
            gates[tag + 'floor_wrong'] = floor_wrong
            gates[tag + 'floor_le'] = floor_wrong <= 0.001 * CLIENT_W * CLIENT_H
            gates[tag + 'sprite_wrong'] = sprite_wrong
            gates[tag + 'sprite_le'] = sprite_wrong <= 10
            gates[tag + 'marker_wrong'] = marker_wrong
            gates[tag + 'markers_exact'] = marker_wrong == 0
            print(f'{label}: floor_wrong={floor_wrong} sprite_wrong={sprite_wrong} marker_wrong={marker_wrong}', flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
            runlog.close()
    print('GATES ' + json.dumps(gates, indent=1))
    ok = all(v is True for k, v in gates.items() if not k.endswith('_wrong'))
    print('PHASE4 SHOTS', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
