#!/usr/bin/env python3
"""Phase 6 S1 executable shell: ei_game driver (title screen).

Architecture (plan Phase 6 S1): Python driver spawns
engine_sdl ('live' mode, frame count 0 = unbounded) fed by a
FIFO spec (open/write/close per frame, the test_sdl slice-164
pattern), reads stdout event lines until 'presented', pumps
events via engine.parse_sdl_event_line, writes the next spec.
TITLE<->GAME dims changes RESPAWN the renderer process (its
window is sized from the first spec and mid-loop dims changes
exit 1).

UNVERIFIED (FLOW_MAP.md): title option labels/rects/return-code
action mapping are NOT receipted from the original. MENU_LABELS
and LABEL_LAYOUT below are driver-ASSUMED placeholders (veh item
names + Stdres menu strings as guidance), labelled as such.
Backdrop identity IS receipted (cbmp16010 + pal100, Phase 2)."""
import os, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / 'tools'
BASE = ROOT / 'Jogo original' / 'Enemy Infestation'
sys.path.insert(0, str(TOOLS))
import assets, blk0, engine  # noqa: E402

MENU_LABELS_ASSUMED = ['Single Player', 'Multiplayer', 'Help', 'Quit']
LABEL_X, LABEL_Y0, LABEL_DY = 48, 430, 36   # ASSUMED layout (UNVERIFIED)
TITLE_W, TITLE_H = 800, 600


def build_exe(workdir):
    workdir = Path(workdir); workdir.mkdir(parents=True, exist_ok=True)
    exe = workdir / 'engine_sdl'
    cflags = subprocess.run(['pkg-config', '--cflags', 'sdl3'], capture_output=True, text=True, check=True).stdout.split()
    libs = subprocess.run(['pkg-config', '--libs', 'sdl3'], capture_output=True, text=True, check=True).stdout.split()
    subprocess.run(['gcc', '-O1'] + cflags + [str(TOOLS / 'engine_sdl.c'), '-o', str(exe)] + libs, check=True)
    return exe


def _payload(ar, raw, e):
    return raw[e.payload_offset:e.payload_offset + e.payload_len]


def build_title_assets(workdir):
    """Returns (backdrop_rgba_rows, [(label, x, y, rows)], bg)."""
    workdir = Path(workdir); workdir.mkdir(parents=True, exist_ok=True)
    ar, raw = blk0.parse_file(BASE / 'Stdres.res')
    fe = ar.entry('cbmp', 16010, 21)
    pe = ar.entry('pal0', 100, 2)
    cb = assets.parse_cbmp(_payload(ar, raw, fe))
    pal = _payload(ar, raw, pe)
    rows = []
    for y in range(cb.height):
        row = bytearray(cb.width * 4)
        for x in range(cb.width):
            ix = cb.pixels[y * cb.width + x]
            o = x * 4
            row[o:o + 3] = pal[ix * 3:ix * 3 + 3]; row[o + 3] = 255
        rows.append(bytes(row))
    (workdir / 'menu.rgba').write_bytes(engine.sprite_dump_bytes(cb.width, cb.height, rows))
    # assumed option labels via render_text (font15002 sheet + first pal0)
    fe_font = ar.entry('font', 15002)
    font = assets.parse_font(_payload(ar, raw, fe_font))
    se = ar.entry('cbmp', font.sheet_id)
    sheet = assets.parse_cbmp(_payload(ar, raw, se))
    pals = [e for e in ar.entries if e.type == 'pal0']
    fpal = _payload(ar, raw, pals[0])
    labels = []
    for i, text in enumerate(MENU_LABELS_ASSUMED):
        w, h, lrows = assets.render_text(font, sheet, fpal, text)
        fn = workdir / f'label{i}.rgba'
        fn.write_bytes(engine.sprite_dump_bytes(w, h, lrows))
        labels.append((text, LABEL_X, LABEL_Y0 + i * LABEL_DY, lrows))
    return rows, labels


def title_spec(workdir, bg):
    lines = [f'{TITLE_W} {TITLE_H} 1 {bg[0]} {bg[1]} {bg[2]}',
             f'floor {workdir}/menu.rgba 0 0']
    for i in range(len(MENU_LABELS_ASSUMED)):
        lines.append(f"sprite {workdir}/label{i}.rgba {LABEL_X} {LABEL_Y0 + i * LABEL_DY}")
    return '\n'.join(lines) + '\n'


class GameDriver:
    def __init__(self, workdir, exe=None):
        self.workdir = Path(workdir); self.workdir.mkdir(parents=True, exist_ok=True)
        self.exe = Path(exe) if exe else build_exe(self.workdir)
        self.fifo = self.workdir / 'feed'
        self.ppm = self.workdir / 'frame.ppm'
        self.proc = None
        self.env = dict(os.environ, SDL_VIDEODRIVER='wayland', SDL_RENDER_DRIVER='software')

    def start(self, spec_text):
        if self.fifo.exists(): self.fifo.unlink()
        os.mkfifo(str(self.fifo))
        self.proc = subprocess.Popen([str(self.exe), str(self.ppm), str(self.fifo), '0', 'live'], env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
        self.feed(spec_text)
        return self._read_until_presented()

    def respawn(self, spec_text):
        self.stop()
        return self.start(spec_text)

    def feed(self, text):
        deadline = time.time() + 15
        while True:
            try:
                fd = os.open(str(self.fifo), os.O_WRONLY | os.O_NONBLOCK)
                break
            except OSError:
                if time.time() > deadline: raise
                if self.proc is not None and self.proc.poll() is not None:
                    raise RuntimeError(f'renderer exited rc={self.proc.returncode} before spec read')
                time.sleep(0.05)
        with os.fdopen(fd, 'w') as f:
            f.write(text)

    def _read_until_presented(self):
        events = []
        last = ''
        while True:
            line = self.proc.stdout.readline()
            if not line:
                break
            last = line.rstrip('\n')
            ev = engine.parse_sdl_event_line(line)
            if ev is not None:
                events.append(ev)
            if 'presented' in line:
                break
        return events, last

    def step(self, spec_text):
        self.feed(spec_text)
        return self._read_until_presented()

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try: self.proc.wait(timeout=5)
            except Exception: self.proc.kill()
        self.proc = None


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description='Enemy Infestation decompiled executable (Phase 6 shell)')
    ap.add_argument('--workdir', default='/tmp/ei_game_work')
    ap.add_argument('--steps', type=int, default=0, help='driver frames to run (0 = until window closes)')
    args = ap.parse_args(argv)
    workdir = Path(args.workdir)
    build_title_assets(workdir)
    bg = engine.SDL_BG
    drv = GameDriver(workdir)
    spec = title_spec(workdir, bg)
    try:
        events, last = drv.start(spec)
        print(f'title: {last} events={events}', flush=True)
        n = 1
        while args.steps == 0 or n < args.steps:
            if drv.proc.poll() is not None:
                break
            events, last = drv.step(spec)
            n += 1
            print(f'title frame {n}: {last} events={events}', flush=True)
    finally:
        drv.stop()
    return 0


if __name__ == '__main__':
    sys.exit(main())
