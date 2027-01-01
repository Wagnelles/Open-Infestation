#!/usr/bin/env python3
"""Phase 2 menu sub-gate probe: live Wayland window 800x600 displaying
Stdres.res cbmp id16010 group21 (DIR idx3501) with runtime palette
pal0 id100 group2 (idx3500) — identity blind-derived twice (picker
conceded to title-draw 0x402cb8 loader immediates 100/16010).
Standalone raw decode (struct-only) adjudicated vs CLI fixture render
and assets indices; expected built from standalone RGB. Capture via
spectacle -b -f after pointer-wake; origin template-registered.
Budgets: wrong <=0.1% (480px tol1)."""
import hashlib, json, os, struct, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / 'tools'
sys.path.insert(0, str(TOOLS))
import engine  # noqa: E402
from phase2_probe import decode_png, standalone_entries  # noqa: E402

WORK = Path('/tmp/p2menu_probe')
RES = ROOT / 'Jogo original' / 'Enemy Infestation' / 'Stdres.res'
CBMP_IDX, PAL_ID, PAL_GROUP = 3501, 100, 2


def standalone_menu_rgb():
    data = RES.read_bytes()
    ents = standalone_entries(data)
    def payload(e):
        off = e['offset'] + 16
        return data[off+4:off+e['size']]
    fe = ents[CBMP_IDX]; assert fe['type'] == 'cbmp' and fe['id'] == 16010 and fe['group'] == 21, fe
    pe = next(e for e in ents if e['type'] == 'pal0' and e['id'] == PAL_ID and e['group'] == PAL_GROUP)
    pal = payload(pe); assert len(pal) >= 768
    body = payload(fe)
    magic, inner, w, h, f12, f14, f16, f20 = struct.unpack_from('<4sIHHHHII', body, 0)
    assert magic == b'cbmp'
    idx = bytearray(w * h)
    if f14 == 8: idx[:] = body[24:24+w*h]
    elif f14 == 776:
        offs = struct.unpack_from(f'<{h}I', body, 24)
        for y in range(h):
            p = 24 + offs[y]; x = 0
            while x < w:
                b = body[p]; p += 1; n = b // 2
                if b % 2 == 0: x += n
                else: idx[y*w+x:y*w+x+n] = body[p:p+n]; p += n; x += n
    else: raise AssertionError(f14)
    rgb = bytearray(w * h * 3)
    for i, ix in enumerate(idx): rgb[i*3:i*3+3] = pal[ix*3:ix*3+3]
    return w, h, bytes(rgb), bytes(idx), bytes(pal), fe, pe


def main():
    log = []
    def say(s): print(s, flush=True); log.append(s)
    WORK.mkdir(parents=True, exist_ok=True)
    subprocess.run(['xdotool', 'mousemove', '1700', '700', 'mousemove', '1750', '720'], capture_output=True)
    time.sleep(0.5)
    import assets, blk0  # cross-check only
    w, h, rgb, idx, pal, fe, pe = standalone_menu_rgb()
    say(f'standalone {w}x{h} cbmp={fe} pal={pe}')
    gates = {'dims_800x600': (w, h) == (800, 600)}
    fix_png = WORK / 'fixture_16010.png'
    subprocess.run([sys.executable, '-B', str(TOOLS / 'assets.py'), 'cbmp-png', str(RES), str(fix_png), '--index', str(CBMP_IDX), '--palette-id', str(PAL_ID)], check=True, capture_output=True, text=True)
    fw, fh, fch, fix = decode_png(fix_png)
    _fixrgb = fix if fch == 3 else bytes(fix[i] for i in range(len(fix)) if i % 4 != 3)
    gates['standalone_eq_fixture'] = (fw, fh) == (800, 600) and rgb == _fixrgb
    _bf, _raw = blk0.parse_file(RES); _fe = _bf.entries[CBMP_IDX]
    _fpayload = _raw[_fe.payload_offset:_fe.payload_offset+_fe.payload_len]
    gates['standalone_eq_assets'] = assets.parse_cbmp(_fpayload).pixels == idx
    _pe = next(e for e in _bf.entries if e.type == 'pal0' and e.id == PAL_ID and e.group == PAL_GROUP)
    _ppayload = _raw[_pe.payload_offset:_pe.payload_offset+_pe.payload_len]
    gates['pal100_exact'] = pal[:768] == assets.parse_palette(_ppayload)
    say(f"eq_fixture={gates['standalone_eq_fixture']} eq_assets={gates['standalone_eq_assets']} pal100={gates['pal100_exact']}")
    rows = [b''.join(rgb[(y*w+x)*3:(y*w+x)*3+3] + bytes([255]) for x in range(w)) for y in range(h)]
    (WORK / 'menu.rgba').write_bytes(engine.sprite_dump_bytes(w, h, rows))
    bg = engine.SDL_BG
    spec = WORK / 'menu.spec'
    spec.write_text(chr(10).join([f'800 600 1 {bg[0]} {bg[1]} {bg[2]}', f'floor {WORK}/menu.rgba 0 0']) + chr(10))
    cflags = subprocess.run(['pkg-config', '--cflags', 'sdl3'], capture_output=True, text=True, check=True).stdout.split()
    libs = subprocess.run(['pkg-config', '--libs', 'sdl3'], capture_output=True, text=True, check=True).stdout.split()
    exe = WORK / 'engine_sdl'
    subprocess.run(['gcc', '-O1'] + cflags + [str(TOOLS / 'engine_sdl.c'), '-o', str(exe)] + libs, check=True)
    env = dict(os.environ, SDL_VIDEODRIVER='wayland', SDL_RENDER_DRIVER='software')
    runlog = open(WORK / 'run.log', 'w')
    proc = subprocess.Popen([str(exe), str(WORK / 'frame.ppm'), str(spec), '3600'], env=env, stdout=runlog, stderr=subprocess.STDOUT)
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
        t_before = time.time(); fb = last_frame()
        cap = WORK / 'capture.png'
        r = subprocess.run(['spectacle', '-b', '-f', '-o', str(cap)], capture_output=True, text=True, timeout=90)
        t_after = time.time(); fa = last_frame()
        say(f'spectacle rc={r.returncode} bracket={t_after-t_before:.2f}s frames {fb!r} -> {fa!r}')
        gates['spectacle_rc0'] = r.returncode == 0
        gates['presenting_throughout'] = bool(fb and fa and fb != fa and proc.poll() is None)
        cw, chh, cch, cdata = decode_png(cap)
        def cpat(x, y):
            o = (y * cw + x) * cch; return cdata[o:o+3]
        def epat(x, y):
            o = (y * w + x) * 3; return rgb[o:o+3]
        pts = [(xx, yy) for yy in range(0, h, 37) for xx in range(0, w, 37)]
        def score(wx, wy):
            return sum(1 for xx, yy in pts if any(abs(int(a)-int(b)) > 1 for a, b in zip(epat(xx, yy), cpat(wx+xx, wy+yy))))
        best = None
        for wy in range(0, chh - h + 1, 8):
            for wx in range(0, cw - w + 1, 8):
                s = score(wx, wy)
                if best is None or s < best[0]: best = (s, wx, wy)
        s0, bx, by = best
        for wy in range(max(0, by-8), min(chh-h, by+8)+1):
            for wx in range(max(0, bx-8), min(cw-w, bx+8)+1):
                s = score(wx, wy)
                if s < best[0]: best = (s, wx, wy)
        gates['register_sampled_wrong'] = best[0]; gates['register_exact'] = best[0] == 0
        OX, OY = best[1], best[2]
        say(f'registered_origin=({OX},{OY}) sampled_wrong={best[0]}')
        gates['rect_in_output'] = OX >= 0 and OY >= 0 and OX + w <= cw and OY + h <= chh
        wrong = 0
        for yy in range(h):
            crow = cdata[((OY+yy)*cw+OX)*cch:((OY+yy)*cw+OX)*cch + w*cch]
            erow = rgb[yy*w*3:(yy+1)*w*3]
            for xx in range(w):
                e = erow[xx*3:xx*3+3]; g = crow[xx*cch:xx*cch+3]
                if any(abs(int(a)-int(b)) > 1 for a, b in zip(e, g)): wrong += 1
        gates['wrong'] = wrong; gates['wrong_le_0.1pct'] = wrong <= 0.001 * w * h
        say(f'wrong={wrong} budget={int(0.001*w*h)}')
    finally:
        proc.terminate()
        try: proc.wait(timeout=5)
        except Exception: proc.kill()
        runlog.close()
    print('GATES ' + json.dumps(gates, indent=1))
    ok = all(v is True for k, v in gates.items() if k not in ('wrong', 'register_sampled_wrong')) and gates['register_sampled_wrong'] == 0
    print('MENU PROBE', 'PASS' if ok else 'FAIL')
    (WORK / 'probe_log.txt').write_text(chr(10).join(log) + chr(10) + 'GATES ' + json.dumps(gates) + chr(10))
    return 0 if ok else 1

if __name__ == '__main__': raise SystemExit(main())
