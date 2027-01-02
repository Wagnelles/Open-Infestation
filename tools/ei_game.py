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
import hashlib, os, re, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / 'tools'
BASE = ROOT / 'Jogo original' / 'Enemy Infestation'
sys.path.insert(0, str(TOOLS))
import assets, blk0, engine, sg_writer  # noqa: E402

MENU_LABELS_ASSUMED = ['Single Player', 'Multiplayer', 'Load Game', 'Help', 'Quit']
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
        self.last_stderr = ''
        if self.proc is not None:
            if self.proc.poll() is None:
                self.proc.terminate()
                try: self.proc.wait(timeout=5)
                except Exception: self.proc.kill(); self.proc.wait(timeout=5)
            try: self.last_stderr = self.proc.stderr.read() or ''
            except Exception: pass
        self.proc = None


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description='Enemy Infestation decompiled executable (Phase 6)')
    ap.add_argument('--workdir', default='/tmp/ei_game_work')
    ap.add_argument('--steps', type=int, default=0, help='driver frames to run (0 = until window closes)')
    args = ap.parse_args(argv)
    app = GameApp(Path(args.workdir))
    try:
        events, last = app.start()
        print(f'{app.state}: {last} events={events}', flush=True)
        n = 1
        while args.steps == 0 or n < args.steps:
            if app.state == 'quit' or app.drv.proc.poll() is not None:
                break
            events, last = app.step()
            n += 1
            print(f'{app.state} frame {n}: {last} events={events}', flush=True)
    finally:
        app.stop()
    return 0


if __name__ == '__main__':
    sys.exit(main())

# --- Phase 6 S2: menu state machine + New Game (pairing receipted in S0) ---
# SCEN_MAP from tools/phase6_pairing.py census (unique 100% own-room map per scen).
SCEN_MAP = {
    'Scen00': 'Map7', 'Scen01': 'Map2', 'Scen02': 'Map1', 'Scen03': 'Map3',
    'Scen04': 'Map2', 'Scen05': 'Map1', 'Scen06': 'Map6', 'Scen07': 'Map5',
    'Scen08': 'Map3', 'Scen09': 'Map1', 'Scen10': 'Map2', 'Scen11': 'Map5',
    'Scen12': 'Map3', 'Scen13': 'Map2', 'Scen14': 'Map5', 'Scen15': 'Map1',
    'Scen16': 'Map3', 'Scen17': 'Map5', 'Scen18': 'Map2', 'Scen19': 'Map1',
    'Scen20': 'Map3', 'Scen21': 'Map5', 'Scen22': 'Map2', 'Scen23': 'Map6',
    'Scen24': 'Map3', 'Scen25': 'Map1', 'Scen26': 'Map2', 'Scen27': 'Map5',
    'Scen30': 'Map5', 'Scen31': 'Map5', 'Scen32': 'Map3', 'Scen33': 'Map3',
    'Scen34': 'Map5', 'Scen35': 'Map1', 'Scen36': 'Map2', 'Scen37': 'Map1',
    'Scen38': 'Map6', 'Scen39': 'Map5', 'Scen61': 'Map5', 'Scen62': 'Map1',
    'Scen63': 'Map3'}

KEY_UP, KEY_DOWN, KEY_RETURN, KEY_ESCAPE = 1073741903, 1073741905, 13, 27
KEY_F2, KEY_F3 = 1073741883, 1073741884  # SDL3 keycodes (QuickSave/QuickLoad per Stdres strings)
SCENLIST_X, SCENLIST_Y0, SCENLIST_DY = 48, 120, 20


def make_move_seams(level, ent, goal, node_index=0, total_nodes=None, enabled=True):
    """Driver-SEAM move payload constants (Phase 6 S4, falsifier-pinned
    honesty): census proved no stored-state derivation exists in the
    models (Entity has no unit+0x20/0x4c/... fields; e210_result /
    check40e098_ax / list30stat1_nonzero are seam inputs only).
    Values are the Phase-4 executed recipe constants, supplied as
    named seams exactly like pick seams. enabled=False -> {} is the
    negative control (advance pops the order without moving)."""
    if not enabled:
        return {}
    step_ax = 1 if (total_nodes is not None and node_index >= total_nodes - 1) else 0
    return {'path20': 1, 'unit_w4c': 1, 'struct_eq_pathfirst': True,
            'list30stat1_nonzero': True, 'struct_eq_2c_mid': True,
            'point_eq_dd93_ax': 0, 'e210_result': 2, 'check40e098_ax': 1,
            'step_ax': step_ax}


def _scen_entries():
    out = []
    for sp in sorted(BASE.glob('Scen*.res')):
        ar, raw = blk0.parse_file(sp)
        e = next(x for x in ar.entries if x.type == 'scen')
        sc = assets.parse_scen(_payload(ar, raw, e))
        out.append((sp.stem, sc.kind, sc.title))
    return out


class GameApp:
    """TITLE -> SCENLIST/HELP -> GAME state machine (driver-side).
    Menu labels/layout/return->action mapping are ASSUMED
    (FLOW_MAP.md UNVERIFIED); pairing (scen->map) is receipted."""

    def __init__(self, workdir):
        self.workdir = Path(workdir); self.workdir.mkdir(parents=True, exist_ok=True)
        self.drv = GameDriver(self.workdir)
        self.state = 'title'
        self.selection = 0
        self.scen_kind = 0
        self.scen_selection = 0
        self.scen_list = []
        self.level = None
        self.dexter = None
        self.cam = (0, 0)
        self.floor_path = None
        self.load_selection = 0
        self.load_list = []
        self.load_error = None
        self.selected = None
        self.move_progress = {}
        self.scen_stem = None
        self.scen_core = ''
        self.started_at = None
        self.last_save_path = None
        self.pending_sound_id = None  # one-frame sound trigger (S5)
        self._sprite_files = {}
        self._label_files = {}
        self._font = None
        build_title_assets(self.workdir)
        self._backdrop_rows, _labels = build_title_assets(self.workdir)
        self._make_cursor()

    def _font_assets(self):
        if self._font is None:
            ar, raw = blk0.parse_file(BASE / 'Stdres.res')
            fe = ar.entry('font', 15002)
            font = assets.parse_font(_payload(ar, raw, fe))
            se = ar.entry('cbmp', font.sheet_id)
            sheet = assets.parse_cbmp(_payload(ar, raw, se))
            pals = [e for e in ar.entries if e.type == 'pal0']
            fpal = _payload(ar, raw, pals[0])
            self._font = (font, sheet, fpal)
        return self._font

    def _text_dump(self, key, text):
        if key not in self._label_files:
            font, sheet, fpal = self._font_assets()
            w, h, rows = assets.render_text(font, sheet, fpal, text)
            fn = self.workdir / f'text_{key}.rgba'
            fn.write_bytes(engine.sprite_dump_bytes(w, h, rows))
            self._label_files[key] = (fn, w, rows)
        return self._label_files[key]

    def _make_cursor(self):
        fn, _w, _rows = self._text_dump('cursor', '>')
        return fn

    # -- specs ----------------------------------------------------------
    def _header(self):
        bg = engine.SDL_BG
        return f'800 600 1 {bg[0]} {bg[1]} {bg[2]}'

    def title_spec(self):
        lines = [self._header(), f'floor {self.workdir}/menu.rgba 0 0']
        for i in range(len(MENU_LABELS_ASSUMED)):
            lines.append(f"sprite {self.workdir}/label{i}.rgba {LABEL_X} {LABEL_Y0 + i * LABEL_DY}")
        lines.append(f"sprite {self.workdir}/text_cursor.rgba {LABEL_X - 24} {LABEL_Y0 + self.selection * LABEL_DY}")
        return '\n'.join(lines) + '\n'

    def scenlist_spec(self):
        lines = [self._header(), f'floor {self.workdir}/menu.rgba 0 0']
        for i, (stem, _kind, title) in enumerate(self.scen_list):
            fn, _w, _r = self._text_dump(f'scen_{stem}', title)
            lines.append(f'sprite {fn} {SCENLIST_X} {SCENLIST_Y0 + i * SCENLIST_DY}')
        lines.append(f"sprite {self.workdir}/text_cursor.rgba {SCENLIST_X - 24} {SCENLIST_Y0 + self.scen_selection * SCENLIST_DY}")
        return '\n'.join(lines) + '\n'

    def help_spec(self):
        lines = [self._header(), f'floor {self.workdir}/menu.rgba 0 0']
        for i, text in enumerate(['Save: save the current game (QuickSave=F2)', 'Load: load a saved game (QuickLoad=F3)', 'Help: get some help (Hotkey=F1)', 'Quit: terminate the game']):
            fn, _w, _r = self._text_dump(f'help{i}', text)
            lines.append(f'sprite {fn} {SCENLIST_X} {SCENLIST_Y0 + i * 24}')
        return '\n'.join(lines) + '\n'

    def _placements(self):
        sig = tuple((e.template, e.role, e.grid_x, e.grid_y) for e in self.level.entities)
        if getattr(self, '_placements_sig', None) != sig:
            self._placements_sig = sig
            self._placements_cache = engine.sprite_placements(self.level, BASE / 'Stdres.res')
        return self._placements_cache

    def _sound_path(self, sid):
        fn = self.workdir / f'snd{sid}.pcm'
        if not fn.exists():
            ar, raw = blk0.parse_file(BASE / 'Sound.res')
            e = ar.entry('snd8', sid)
            fn.write_bytes(assets.parse_snd8(_payload(ar, raw, e)))
        return fn

    def game_spec(self):
        lines = [self._header(), f'floor {self.floor_path} {self.cam[0]} {self.cam[1]}']
        for ent in self.level.entities:
            if 0 <= ent.grid_x < self.level.grid_w and 0 <= ent.grid_y < self.level.grid_h:
                r, g, b = engine.entity_color(ent.template)
                lines.append(f'{ent.grid_x} {ent.grid_y} {r} {g} {b}')
        for dst_x, dst_y, sid, dump in self._placements():
            if sid not in self._sprite_files:
                fn = self.workdir / f'sprite_{sid}.rgba'
                fn.write_bytes(dump); self._sprite_files[sid] = fn
            lines.append(f"sprite {self._sprite_files[sid]} {dst_x + self.cam[0]} {dst_y + self.cam[1]}")
        if self.pending_sound_id is not None:
            lines.append(f'sound {self._sound_path(self.pending_sound_id)}')
        return '\n'.join(lines) + '\n'

    def loadlist_spec(self):
        lines = [self._header(), f'floor {self.workdir}/menu.rgba 0 0']
        for i, (_path, title) in enumerate(self.load_list):
            import hashlib as _hl
            fn, _w, _r = self._text_dump('load_' + _hl.sha256(str(_path).encode()).hexdigest()[:16], title)
            lines.append(f'sprite {fn} {SCENLIST_X} {SCENLIST_Y0 + i * SCENLIST_DY}')
        lines.append(f"sprite {self.workdir}/text_cursor.rgba {SCENLIST_X - 24} {SCENLIST_Y0 + self.load_selection * SCENLIST_DY}")
        return '\n'.join(lines) + '\n'

    def spec_for_state(self):
        return {'title': self.title_spec, 'scenlist': self.scenlist_spec,
                'loadlist': self.loadlist_spec,
                'help': self.help_spec, 'game': self.game_spec}[self.state]()

    # -- transitions ------------------------------------------------------
    def start_new_game(self, scen_stem):
        self._note_scen(scen_stem)
        map_stem = SCEN_MAP[scen_stem]
        maplv = engine.load_level(BASE / f'{map_stem}.res')
        scenlv = engine.load_level(BASE / f'{scen_stem}.res')
        self.level = engine.Level(source=f'{map_stem}+{scen_stem}', entities=scenlv.entities, title=maplv.title, grid_w=maplv.grid_w, grid_h=maplv.grid_h, rooms=maplv.rooms, room_ids=maplv.room_ids)
        self.dexter = scenlv.entities[0]
        self.floor_path = self.workdir / f'{map_stem}.floor.rgba'
        if not self.floor_path.exists():
            self.floor_path.write_bytes(engine.floor_dump_bytes(BASE / f'{map_stem}.res'))
        gx, gy = assets.grid_to_pixel(self.dexter.grid_x, self.dexter.grid_y)
        self.cam = (400 - gx, 300 - gy)
        self._sprite_files = {}
        self.selected = self.dexter
        self.move_progress = {}
        self.state = 'game'

    def _note_scen(self, scen_stem):
        self.scen_stem = scen_stem
        for stem, _k, t in _scen_entries():
            if stem == scen_stem:
                self.scen_core = t[len('Episode '):] if t.startswith('Episode ') else t
                break
        self.started_at = time.monotonic()

    def _enter_scenlist(self, kind):
        self.scen_kind = kind
        self.scen_list = [(s, k, t) for (s, k, t) in _scen_entries() if k == kind]
        self.scen_selection = 0
        self.state = 'scenlist'

    def _activate_title(self):
        if self.selection == 0: self._enter_scenlist(0)
        elif self.selection == 1: self._enter_scenlist(2)
        elif self.selection == 2: self._enter_loadlist()
        elif self.selection == 3: self.state = 'help'
        elif self.selection == 4: self.state = 'quit'

    def _save_title(self, path):
        try:
            ar, raw = blk0.parse_file(path)
            e = next(x for x in ar.entries if x.type == 'sggm')
            return assets.parse_sggm(_payload(ar, raw, e)).title
        except Exception:
            return None

    def _enter_loadlist(self):
        paths = sorted(BASE.glob('save*.res')) + sorted(BASE.glob('SAVE*.RES'))
        userdir = self.workdir / 'saves'
        if userdir.exists():
            paths += sorted(userdir.glob('*.res'))
        self.load_list = [(p, self._save_title(p) or p.name) for p in paths]
        self.load_selection = 0
        self.load_error = None
        self.state = 'loadlist'

    def start_load_game(self, path):
        try:
            sv = engine.load_save(path)
            title = self._save_title(path)
        except Exception as ex:
            self.load_error = f'{type(ex).__name__}: {ex}'
            return False
        if title is None:
            self.load_error = 'no sggm title in save'
            return False
        base_title = re.sub(r' \(\d+:\d+\)$', '', title)
        scen = None
        for stem, _kind, t in _scen_entries():
            norm = t[len('Episode '):] if t.startswith('Episode ') else t
            if norm == base_title:
                scen = stem
                break
        if scen is None:
            self.load_error = f'unpaired save title: {title!r}'
            return False
        map_stem = SCEN_MAP[scen]
        maplv = engine.load_level(BASE / f'{map_stem}.res')
        self.level = engine.Level(source=f'{map_stem}+{Path(path).name}', entities=sv.entities, title=title, grid_w=maplv.grid_w, grid_h=maplv.grid_h, rooms=maplv.rooms, room_ids=maplv.room_ids)
        self.dexter = sv.entities[0] if sv.entities else None
        self.floor_path = self.workdir / f'{map_stem}.floor.rgba'
        if not self.floor_path.exists():
            self.floor_path.write_bytes(engine.floor_dump_bytes(BASE / f'{map_stem}.res'))
        if self.dexter is not None:
            gx, gy = assets.grid_to_pixel(self.dexter.grid_x, self.dexter.grid_y)
            self.cam = (400 - gx, 300 - gy)
        self._sprite_files = {}
        self._note_scen(scen)
        self.selected = self.dexter
        self.move_progress = {}
        self.state = 'game'
        return True

    def handle_event(self, ev):
        if ev is None: return None
        if self.state == 'title':
            if ev[0] == 'key':
                if ev[1] == KEY_DOWN: self.selection = (self.selection + 1) % len(MENU_LABELS_ASSUMED)
                elif ev[1] == KEY_UP: self.selection = (self.selection - 1) % len(MENU_LABELS_ASSUMED)
                elif ev[1] == KEY_RETURN: self._activate_title()
            elif ev[0] == 'mouse' and ev[3] == 1:
                _k, x, y, _b = ev
                for i in range(len(MENU_LABELS_ASSUMED)):
                    if LABEL_X - 24 <= x and LABEL_Y0 + i * LABEL_DY <= y < LABEL_Y0 + (i + 1) * LABEL_DY:
                        self.selection = i; self._activate_title()
        elif self.state == 'scenlist':
            if ev[0] == 'key':
                if ev[1] == KEY_DOWN: self.scen_selection = (self.scen_selection + 1) % len(self.scen_list)
                elif ev[1] == KEY_UP: self.scen_selection = (self.scen_selection - 1) % len(self.scen_list)
                elif ev[1] == KEY_RETURN: self.start_new_game(self.scen_list[self.scen_selection][0])
                elif ev[1] == KEY_ESCAPE: self.state = 'title'
            elif ev[0] == 'mouse' and ev[3] == 1:
                _k, x, y, _b = ev
                if x >= SCENLIST_X - 24:
                    idx = (y - SCENLIST_Y0) // SCENLIST_DY
                    if 0 <= idx < len(self.scen_list): self.scen_selection = idx; self.start_new_game(self.scen_list[idx][0])
        elif self.state == 'loadlist':
            if ev[0] == 'key':
                if ev[1] == KEY_DOWN: self.load_selection = (self.load_selection + 1) % len(self.load_list)
                elif ev[1] == KEY_UP: self.load_selection = (self.load_selection - 1) % len(self.load_list)
                elif ev[1] == KEY_RETURN: self.start_load_game(self.load_list[self.load_selection][0])
                elif ev[1] == KEY_ESCAPE: self.state = 'title'
            elif ev[0] == 'mouse' and ev[3] == 1:
                _k, x, y, _b = ev
                if x >= SCENLIST_X - 24:
                    idx = (y - SCENLIST_Y0) // SCENLIST_DY
                    if 0 <= idx < len(self.load_list): self.load_selection = idx; self.start_load_game(self.load_list[idx][0])
        elif self.state == 'help':
            if ev[0] == 'key' and ev[1] in (KEY_ESCAPE, KEY_RETURN): self.state = 'title'
        elif self.state == 'game':
            if ev[0] == 'key':
                if ev[1] == KEY_ESCAPE: self.state = 'title'
                elif ev[1] == KEY_F2: self.save_game()
                elif ev[1] == KEY_F3: self._enter_loadlist()
            elif ev[0] == 'mouse' and ev[3] == 1:
                _k, x, y, _b = ev
                gx = (x - self.cam[0]) // 16
                gy = (y - self.cam[1]) // 8
                _buf0, idx = engine.pick_at_cell(self.level, gx, gy)
                if idx is not None:
                    self.selected = self.level.entities[idx]
                elif self.selected is not None and (gx, gy) != (self.selected.grid_x, self.selected.grid_y):
                    # traced UI sounds (ui_click_handler): order ack 6 on
                    # issued move; error 0x16 when no order could issue.
                    self.pending_sound_id = 6 if self._issue_move(self.selected, (gx, gy)) else 0x16
                elif self.selected is None:
                    self.pending_sound_id = 0x16
        return self.state

    def start(self):
        return self.drv.start(self.spec_for_state())

    def _issue_move(self, ent, goal):
        if not engine.plan_move(self.level, ent, goal):
            return False
        path = ent.payload_state.get('move', {}).get('path', [])
        self.move_progress[id(ent)] = [len(path), 0]
        ent.orders, ent.phases = [], []
        engine.issue_order(ent, 6, 0, 0, goal, flags=1)
        return True

    def _advance_game_frame(self):
        for ent in self.level.entities:
            prog = self.move_progress.get(id(ent))
            if ent.orders and prog is not None:
                total, idx = prog
                ent.payload_state.setdefault('move', {}).update(
                    make_move_seams(self.level, ent, None, idx, total))
                prog[1] += 1
        engine.advance_orders(self.level)
        engine.tick(self.level)
        for ent in self.level.entities:
            if not ent.orders:
                self.move_progress.pop(id(ent), None)

    def save_game(self):
        userdir = self.workdir / 'saves'
        userdir.mkdir(parents=True, exist_ok=True)
        slot = 0
        while (userdir / f'save{slot:04d}.res').exists():
            slot += 1
        target = userdir / f'save{slot:04d}.res'
        base_res = BASE.resolve()
        if target.resolve() == base_res or base_res in target.resolve().parents:
            self.load_error = 'refusing to save into originals directory'
            return False
        elapsed = int(time.monotonic() - (self.started_at or time.monotonic()))
        mm, ss = divmod(elapsed, 60)
        title = f'{self.scen_core} ({mm:02d}:{ss:02d})'
        tick_ms = int((time.monotonic() - (self.started_at or time.monotonic())) * 1000) & 0xFFFFFFFF
        sg_writer.write_save(self.level.entities, target, title=title, tick_ms=tick_ms)
        self.last_save_path = target
        return True

    def step(self):
        events, last = self.drv.step(self.spec_for_state())
        self.pending_sound_id = None  # one-frame sound line consumed by C re-read
        for ev in events: self.handle_event(ev)
        if self.state == 'game':
            self._advance_game_frame()
        return events, last

    def stop(self):
        self.drv.stop()
