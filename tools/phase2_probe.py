#!/usr/bin/env python3
"""Phase 2 step-1 live visible-window probe (revised mechanism, executed).

Evidence summary (2026-12-31/2027-01-01 session, see TRIAGE Phase 2 entry):
- SDL X11 driver hangs inside SDL_CreateWindow ONLY while the output is
  DPMS-blanked (stage-traced; after pointer-nudge wake X11 presents
  normally, falsifier-executed mapped 1920x1080 window; tkinter X11 maps
  throughout). Earlier unqualified X11 rejection was wrong, corrected.
  Wayland pinned: capture+bracket path executed PASS deterministically
  (3/3 reruns) without XWayland map-state dependence.
- Native Wayland driver presents frames immediately; spectacle -b -f
  fullscreen capture works after waking a DPMS-blanked output
  (xdotool pointer nudge; blanked output captures all-black).
- Window origin (760,194) at execution on DP-2 3440x1440; origin is
  registered by template-matching the expected floor crop in the
  capture (coarse-to-fine, sampled wrong==0 required), then full
  pixel budgets vs oracle crop + markers + sprite overlay.
Bracket evidence (Wayland): binary stdout frame-presented log lines
with timestamps immediately before/after the spectacle invocation
(continuous 60fps presentation, same PID) + pixel exactness over the
full client rect (occlusion/minimize cannot produce exact pixels)."""
import hashlib, json, os, re, struct, subprocess, sys, time, zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / 'tools'
sys.path.insert(0, str(TOOLS))
import engine  # noqa: E402

WORK = Path('/tmp/p2probe2')
FIXTURE = ROOT / 'samples' / 'map1_floor.png'
FIXTURE_SHA = 'bddf45a1b10a101058d7471b09e14771003aea6e7e87a85994ef2344349db3ff'
OFFSET = (832, 392)
CLIENT_W, CLIENT_H = 1920, 1080


def decode_png(path):
    data = Path(path).read_bytes()
    pos = 8; idat = b''; w = h = None; ctype = None; bitd = None
    while pos < len(data):
        ln, typ = struct.unpack('>I4s', data[pos:pos+8]); chunk = data[pos+8:pos+8+ln]
        if typ == b'IHDR': w, h, bitd, ctype = struct.unpack('>IIBB', chunk[:10])
        elif typ == b'IDAT': idat += chunk
        pos += 12 + ln
    ch = {0:1, 2:3, 3:1, 4:2, 6:4}[ctype]
    assert bitd == 8, bitd
    raw = zlib.decompress(idat); bpp = ch; stride = w * ch
    out = bytearray(h * stride); prev = bytearray(stride); p = 0
    for y in range(h):
        f = raw[p]; p += 1; row = bytearray(raw[p:p+stride]); p += stride
        if f == 1:
            for i in range(bpp, stride): row[i] = (row[i] + row[i-bpp]) & 255
        elif f == 2:
            for i in range(stride): row[i] = (row[i] + prev[i]) & 255
        elif f == 3:
            for i in range(stride):
                a = row[i-bpp] if i >= bpp else 0; row[i] = (row[i] + ((a + prev[i]) // 2)) & 255
        elif f == 4:
            for i in range(stride):
                a = row[i-bpp] if i >= bpp else 0; b = prev[i]; c = prev[i-bpp] if i >= bpp else 0
                pp = a + b - c; pa, pb, pc = abs(pp-a), abs(pp-b), abs(pp-c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 255
        out[y*stride:(y+1)*stride] = row; prev = row
    return w, h, ch, bytes(out)



def standalone_entries(data):
    # Raw BLK0 container walk (format per tools/blk0.py docstring; this
    # probe re-derives it with struct only, no blk0/assets imports).
    magic, _ver, _dir = struct.unpack_from('<4sHI', data, 0)
    assert magic == b'BLK0', magic
    out = []; pos = 16
    while pos + 16 <= len(data):
        typ_b, size, eid, grp, _res = struct.unpack_from('<4sIHHI', data, pos)
        typ = typ_b.decode('latin1')
        if typ.strip() == 'END': break
        out.append({'type': typ, 'size': size, 'id': eid, 'group': grp, 'offset': pos})
        pos += 16 + size
    return out


def standalone_floor_rgb(res_path, index=198):
    # Raw cbmp decode. Header 24 bytes <4sIHHHHII (magic, inner, w, h,
    # field12, field14, field16, field20). Plain field14==8: palette
    # indices at offset 24 row-major. Rowtable field14==776: u32 row
    # offsets relative to byte 24, per-row packets (even byte: skip
    # byte//2 px as index 0; odd byte: copy next byte//2 literals).
    # Palette: first pal0 entry; 768 RGB triples used directly.
    data = Path(res_path).read_bytes()
    ents = standalone_entries(data)
    def payload(e):
        off = e['offset'] + 16
        return data[off+4:off+e['size']]  # skip field_a+crc prefix
    fe = ents[index]; assert fe['type'] == 'cbmp', fe
    pe = next(e for e in ents if e['type'] == 'pal0')
    pal = payload(pe); assert len(pal) >= 768
    body = payload(fe)
    magic, inner, w, h, f12, f14, f16, f20 = struct.unpack_from('<4sIHHHHII', body, 0)
    assert magic == b'cbmp', magic
    idx = bytearray(w * h)
    if f14 == 8:
        idx[:] = body[24:24+w*h]
    elif f14 == 776:
        offs = struct.unpack_from(f'<{h}I', body, 24)
        for y in range(h):
            p = 24 + offs[y]; x = 0
            while x < w:
                b = body[p]; p += 1; n = b // 2
                if b % 2 == 0: x += n
                else: idx[y*w+x:y*w+x+n] = body[p:p+n]; p += n; x += n
    else: raise AssertionError(f'cbmp variant field14={f14}')
    rgb = bytearray(w * h * 3)
    for i, ix in enumerate(idx): rgb[i*3:i*3+3] = pal[ix*3:ix*3+3]
    return w, h, bytes(rgb), bytes(idx), bytes(pal)
def main():
    log = []
    def say(s): print(s, flush=True); log.append(s)
    WORK.mkdir(parents=True, exist_ok=True)
    base = ROOT / 'Jogo original' / 'Enemy Infestation'
    # wake blanked output (pointer nudge only, no clicks/keys)
    subprocess.run(['xdotool', 'mousemove', '1700', '700', 'mousemove', '1750', '720'], capture_output=True)
    time.sleep(0.5)
    maplv = engine.load_level(base / 'Map1.res')
    scen = engine.load_level(base / 'Scen01.res')
    level = engine.Level(source='x', entities=scen.entities, title=maplv.title, grid_w=maplv.grid_w, grid_h=maplv.grid_h, rooms=maplv.rooms)
    dexter = scen.entities[0]
    assert engine.plan_move(level, dexter, (124, 69))
    dexter.orders, dexter.phases = [], []
    engine.issue_order(dexter, 6, 0, 0, (124, 69), flags=1)
    dexter.payload_state['move'].update({'path20': 1, 'unit_w4c': 1, 'struct_eq_pathfirst': True, 'list30stat1_nonzero': True, 'struct_eq_2c_mid': True, 'point_eq_dd93_ax': 0, 'e210_result': 2, 'check40e098_ax': 1, 'step_ax': 0})
    engine.advance_orders(level)
    assert (dexter.grid_x, dexter.grid_y) == (129, 71)
    (WORK / 'floor.rgba').write_bytes(engine.floor_dump_bytes(base / 'Map1.res'))
    sw, sh, srows = engine.sprite_frame_rgba(base / 'Stdres.res', 1280, frame_pos=1)
    (WORK / 'sprite.rgba').write_bytes(engine.sprite_dump_bytes(sw, sh, srows))
    markers = []
    for ent in level.entities:
        if 0 <= ent.grid_x < level.grid_w and 0 <= ent.grid_y < level.grid_h:
            r, g, b = engine.entity_color(ent.template); markers.append((ent.grid_x, ent.grid_y, r, g, b))
    bg = engine.SDL_BG
    spec_lines = [f'{CLIENT_W} {CLIENT_H} 1 {bg[0]} {bg[1]} {bg[2]}', f'floor {WORK}/floor.rgba {-OFFSET[0]} {-OFFSET[1]}']
    spec_lines += [f'{x} {y} {r} {g} {b}' for x, y, r, g, b in markers]
    spec_lines.append(f'sprite {WORK}/sprite.rgba {2048-OFFSET[0]} {530-OFFSET[1]}')
    spec = WORK / 'proof.spec'; spec.write_text('\n'.join(spec_lines) + '\n')
    cflags = subprocess.run(['pkg-config', '--cflags', 'sdl3'], capture_output=True, text=True, check=True).stdout.split()
    libs = subprocess.run(['pkg-config', '--libs', 'sdl3'], capture_output=True, text=True, check=True).stdout.split()
    exe = WORK / 'engine_sdl'
    subprocess.run(['gcc', '-O1'] + cflags + [str(TOOLS / 'engine_sdl.c'), '-o', str(exe)] + libs, check=True)
    sha = hashlib.sha256(FIXTURE.read_bytes()).hexdigest(); assert sha == FIXTURE_SHA, sha
    fw, fh, fch, fix = decode_png(FIXTURE); assert (fw, fh, fch) == (2752, 1472, 3)
    gates = {}
    # Standalone adjudication (plan CONTENT PROOF literal): raw
    # struct-unpack decode must equal fixture pixels AND assets-
    # transform indices; oracle below built from STANDALONE rgb.
    import assets as _assets, blk0 as _blk0  # cross-check only, not oracle
    _sw, _sh, _srgb, _sidx, _spal = standalone_floor_rgb(base / 'Map1.res', 198)
    _bf, _raw = _blk0.parse_file(base / 'Map1.res'); _fe = _bf.entries[198]
    _fpayload = _raw[_fe.payload_offset:_fe.payload_offset+_fe.payload_len]
    gates['standalone_dims'] = (_sw, _sh) == (2752, 1472)
    gates['standalone_eq_fixture'] = _srgb == fix
    gates['standalone_eq_assets'] = _assets.parse_cbmp(_fpayload).pixels == _sidx
    say(f"standalone dims={_sw}x{_sh} eq_fixture={gates['standalone_eq_fixture']} eq_assets={gates['standalone_eq_assets']}")
    exp = bytearray(CLIENT_W * CLIENT_H * 3)
    for yy in range(CLIENT_H):
        src = ((yy + OFFSET[1]) * _sw + OFFSET[0]) * 3
        exp[yy*CLIENT_W*3:(yy+1)*CLIENT_W*3] = _srgb[src:src+CLIENT_W*3]
    for mx, my, r, g, b in markers:
        o = (my * CLIENT_W + mx) * 3; exp[o:o+3] = bytes((r, g, b))
    for yy in range(sh):
        for xx in range(sw):
            px = srows[yy][xx*4:xx*4+4]
            if len(px) == 4 and px[3] == 255:
                o = ((138 + yy) * CLIENT_W + (1216 + xx)) * 3; exp[o:o+3] = px[:3]
    env = dict(os.environ, SDL_VIDEODRIVER='wayland', SDL_RENDER_DRIVER='software')
    runlog = open(WORK / 'run.log', 'w')
    proc = subprocess.Popen([str(exe), str(WORK / 'frame.ppm'), str(spec), '3600'], env=env, stdout=runlog, stderr=subprocess.STDOUT)
    # gates initialized above (standalone adjudication keys live there)
    def last_frame():
        runlog.flush()
        try: lines = (WORK / 'run.log').read_text().splitlines()
        except Exception: return ''
        fr = [l for l in lines if 'presented' in l]
        return fr[-1] if fr else ''
    try:
        deadline = time.time() + 15
        while time.time() < deadline and 'presented' not in last_frame(): time.sleep(0.2)
        gates['presenting'] = 'presented' in last_frame()
        say(f'before: t={time.time():.3f} pid={proc.pid} last={last_frame()}')
        t_before = time.time(); frame_before = last_frame()
        cap = WORK / 'capture.png'
        r = subprocess.run(['spectacle', '-b', '-f', '-o', str(cap)], capture_output=True, text=True, timeout=90)
        t_after = time.time(); frame_after = last_frame()
        say(f'spectacle rc={r.returncode} bracket_s={t_after-t_before:.3f} frame_before={frame_before!r} frame_after={frame_after!r} alive={proc.poll() is None}')
        gates['spectacle_rc0'] = r.returncode == 0
        gates['presenting_throughout'] = bool(frame_before and frame_after and frame_before != frame_after and proc.poll() is None)
        cw, chh, cch, cdata = decode_png(cap)
        say(f'capture={cw}x{chh} ch={cch}')
        def cpat(x, y):
            o = (y * cw + x) * cch; return cdata[o:o+3]
        def epat(x, y):
            o = (y * CLIENT_W + x) * 3; return exp[o:o+3]
        pts = [(xx, yy) for yy in range(0, CLIENT_H, 97) for xx in range(0, CLIENT_W, 97)]
        def score(wx, wy):
            return sum(1 for xx, yy in pts if any(abs(int(a)-int(b)) > 1 for a, b in zip(epat(xx, yy), cpat(wx+xx, wy+yy))))
        best = None
        for wy in range(0, chh - CLIENT_H + 1, 8):
            for wx in range(0, cw - CLIENT_W + 1, 8):
                s = score(wx, wy)
                if best is None or s < best[0]: best = (s, wx, wy)
        s0, bx, by = best
        for wy in range(max(0, by-8), min(chh-CLIENT_H, by+8)+1):
            for wx in range(max(0, bx-8), min(cw-CLIENT_W, bx+8)+1):
                s = score(wx, wy)
                if s < best[0]: best = (s, wx, wy)
        gates['register_sampled_wrong'] = best[0]; gates['register_exact'] = best[0] == 0
        OX, OY = best[1], best[2]
        say(f'registered_origin=({OX},{OY}) sampled_wrong={best[0]}')
        gates['rect_in_output'] = OX >= 0 and OY >= 0 and OX + CLIENT_W <= cw and OY + CLIENT_H <= chh and (cw, chh) == (3440, 1440)
        mset = {(mx, my) for mx, my, *_ in markers}
        floor_wrong = sprite_wrong = marker_wrong = 0
        for yy in range(CLIENT_H):
            crow = cdata[((OY+yy)*cw+OX)*cch:((OY+yy)*cw+OX)*cch + CLIENT_W*cch]
            erow = exp[yy*CLIENT_W*3:(yy+1)*CLIENT_W*3]
            for xx in range(CLIENT_W):
                e = erow[xx*3:xx*3+3]; g = crow[xx*cch:xx*cch+3]
                if e == g: continue
                if max(abs(int(a)-int(b)) for a, b in zip(e, g)) <= 1: continue
                if 1216 <= xx < 1216+sw and 138 <= yy < 138+sh: sprite_wrong += 1
                elif (xx, yy) in mset: marker_wrong += 1
                else: floor_wrong += 1
        gates['floor_wrong'] = floor_wrong; gates['floor_le_0.1pct'] = floor_wrong <= 0.001 * CLIENT_W * CLIENT_H
        gates['sprite_wrong'] = sprite_wrong; gates['sprite_le_10'] = sprite_wrong <= 10
        gates['marker_wrong'] = marker_wrong; gates['markers_exact'] = marker_wrong == 0 and len(markers) == 26
        say(f'floor_wrong={floor_wrong} sprite_wrong={sprite_wrong} marker_wrong={marker_wrong}')
    finally:
        proc.terminate()
        try: proc.wait(timeout=5)
        except Exception: proc.kill()
        runlog.close()
    print('GATES ' + json.dumps(gates, indent=1))
    ok = all(v is True for k, v in gates.items() if not k.endswith('_wrong'))
    print('PROBE', 'PASS' if ok else 'FAIL')
    (WORK / 'probe_log.txt').write_text('\n'.join(log) + '\nGATES ' + json.dumps(gates) + '\n')
    return 0 if ok else 1

if __name__ == '__main__': raise SystemExit(main())
