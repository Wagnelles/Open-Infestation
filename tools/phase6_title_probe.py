#!/usr/bin/env python3
"""Phase 6 S1 title-screen live gate probe.

Launches tools/ei_game.GameDriver (engine_sdl 'live' mode, FIFO
spec 800x600: cbmp16010 backdrop + ASSUMED option labels via
render_text), captures via spectacle -b -f after pointer wake,
registers by template, compares vs oracle (backdrop RGB +
labels composited at driver layout). Budgets: register sampled
wrong == 0 required; full-rect wrong <= 480 px at tol 1
(Phase 2 menu budget). Label layout/text are UNVERIFIED-assumed
(FLOW_MAP.md) — this gate proves the driver renders its spec
faithfully, not that labels match the original."""
import json, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / 'tools'
sys.path.insert(0, str(TOOLS))
import ei_game, engine  # noqa: E402
from phase2_probe import decode_png  # noqa: E402

WORK = Path('/tmp/p6title')


def main():
    gates = {}
    WORK.mkdir(parents=True, exist_ok=True)
    subprocess.run(['xdotool', 'mousemove', '1700', '700', 'mousemove', '1750', '720'], capture_output=True)
    time.sleep(0.5)
    rows, labels = ei_game.build_title_assets(WORK)
    spec = ei_game.title_spec(WORK, engine.SDL_BG)
    # oracle: backdrop RGB + labels composited (alpha255 overwrite)
    W, H = ei_game.TITLE_W, ei_game.TITLE_H
    exp = bytearray(W * H * 3)
    for yy in range(H):
        src = rows[yy]
        for xx in range(W):
            exp[(yy * W + xx) * 3:(yy * W + xx) * 3 + 3] = src[xx * 4:xx * 4 + 3]
    for _text, lx, ly, lrows in labels:
        for yy, lrow in enumerate(lrows):
            for xx in range(len(lrow) // 4):
                px = lrow[xx * 4:xx * 4 + 4]
                if len(px) == 4 and px[3] == 255:
                    o = ((ly + yy) * W + (lx + xx)) * 3
                    exp[o:o + 3] = px[:3]
    drv = ei_game.GameDriver(WORK)
    try:
        events, last1 = drv.start(spec)
        gates['presented1'] = 'presented' in last1
        gates['no_synthetic_events'] = events == []
        print(f'start: {last1} events={events}', flush=True)
        cap = WORK / 'capture.png'
        r = subprocess.run(['spectacle', '-b', '-f', '-o', str(cap)], capture_output=True, text=True, timeout=90)
        gates['spectacle_rc0'] = r.returncode == 0
        events2, last2 = drv.step(spec)
        gates['presenting_throughout'] = bool(last2 and last2 != last1 and drv.proc.poll() is None)
        print(f'bracket: {last1!r} -> {last2!r}', flush=True)
        cw, chh, cch, cdata = decode_png(cap)
        gates['capture_dims'] = (cw, chh) == (3440, 1440)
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
        print(f'origin=({OX},{OY}) sampled_wrong={best[0]} capture={cw}x{chh}', flush=True)
        wrong = 0
        for yy in range(H):
            crow = cdata[((OY + yy) * cw + OX) * cch:((OY + yy) * cw + OX) * cch + W * cch]
            erow = exp[yy * W * 3:(yy + 1) * W * 3]
            for xx in range(W):
                e = erow[xx * 3:xx * 3 + 3]; g = crow[xx * cch:xx * cch + 3]
                if e == g: continue
                if max(abs(int(a) - int(b)) for a, b in zip(e, g)) <= 1: continue
                wrong += 1
        gates['wrong'] = wrong
        gates['wrong_le_480'] = wrong <= 480
        print(f'wrong={wrong}', flush=True)
        # respawn resync smoke: same-dims respawn presents again
        ev3, last3 = drv.respawn(spec)
        gates['respawn_presented'] = 'presented' in last3
        print(f'respawn: {last3}', flush=True)
    finally:
        drv.stop()
    print('GATES ' + json.dumps(gates, indent=1))
    ok = all(v is True for k, v in gates.items() if not k.endswith('wrong')) and gates.get('wrong', 999) <= 480
    print('TITLE GATE', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
