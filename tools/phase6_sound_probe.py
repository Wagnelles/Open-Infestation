#!/usr/bin/env python3
"""Phase 6 S5 sound gate probe (snd8 -> SDL audio).

Traced triggers (ui_click_handler models): failed/no order click
-> error sound 0x16; issued move order -> ack sound 6 (ASSUMED
mapping order-code->snd id, labelled). Mechanism gate: with
EI_AUDIO=1 + SDL_AUDIODRIVER=dummy, queued byte counts in the
renderer stderr must equal parse_snd8 payload lengths for
Sound.res snd8 ids 0x16 and 6, in trigger order. Live-device
smoke: real device open attempted; queued-or-unavailable logged
honestly (audibility is operator-verified, not probe-verified)."""
import json, os, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / 'tools'
sys.path.insert(0, str(TOOLS))
import assets, blk0, ei_game, engine  # noqa: E402

WORK = Path('/tmp/p6sound')


def snd_len(sid):
    ar, raw = blk0.parse_file(ei_game.BASE / 'Sound.res')
    e = ar.entry('snd8', sid)
    return len(assets.parse_snd8(raw[e.payload_offset:e.payload_offset + e.payload_len]))


def run_session(workdir, dummy):
    if dummy:
        os.environ['SDL_AUDIODRIVER'] = 'dummy'
    else:
        os.environ.pop('SDL_AUDIODRIVER', None)
    os.environ['EI_AUDIO'] = '1'
    app = ei_game.GameApp(workdir)
    queued = []
    try:
        app.start()
        def inject(line):
            parsed = engine.parse_sdl_event_line(line)
            assert parsed is not None, line
            return app.handle_event(parsed)
        inject(f'event key {ei_game.KEY_RETURN}')
        inject(f'event key {ei_game.KEY_DOWN}')
        inject(f'event key {ei_game.KEY_RETURN}')
        assert app.state == 'game', app.state
        inject('event mouse -10000 -10000 1')
        assert app.pending_sound_id == 0x16, app.pending_sound_id
        app.step()
        inject('event mouse 384 300 1')
        assert app.pending_sound_id == 6, app.pending_sound_id
        app.step()
    finally:
        app.stop()
    err = app.drv.last_stderr or ''
    for line in err.splitlines():
        if 'sound queued' in line:
            queued.append(int(line.split()[2]))
    return queued, err


def main():
    gates = {}
    subprocess.run(['xdotool', 'mousemove', '1700', '700', 'mousemove', '1750', '720'], capture_output=True)
    time.sleep(0.5)
    exp = [snd_len(0x16), snd_len(6)]
    print(f'expected queued bytes: {exp}', flush=True)
    queued, err = run_session(WORK, dummy=True)
    print(f'dummy queued={queued}', flush=True)
    gates['dummy_queued_exact'] = queued == exp
    queued2, err2 = run_session(WORK / 'live', dummy=False)
    print(f'live queued={queued2} unavailable={"audio unavailable" in err2}', flush=True)
    gates['live_device_outcome_logged'] = (queued2 == exp) or ('audio unavailable' in err2)
    gates['live_queued_bytes'] = queued2 == exp
    print('GATES ' + json.dumps(gates, indent=1))
    ok = gates['dummy_queued_exact'] and gates['live_device_outcome_logged']
    print('SOUND GATE', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
