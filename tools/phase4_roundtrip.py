#!/usr/bin/env python3
"""Phase 4 S2 round-trip gauntlet probe.

Recipe (tools/test_engine.py:1736-1771): combined Map1+Scen01
level, Dexter (130,71) -> plan_move + issue_order(6) + payload
seeding + advance_orders to (124,69), intermediate (129,71).
Then pinned presets on ALL 26 entities, independent deepcopy
snapshot BEFORE save, writer bytes to a temp file, disturb
live state, fresh engine.load_save equality + identity checks,
mutate-loaded/reload isolation, and probe-only mutants that
must FAIL the same asserts (broadcast / discard-25 / {}-
defaults / shallow-cache loader). Exit 0 iff gauntlet PASS and
every mutant correctly fails."""
import copy, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blk0, engine, sg_writer  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent / 'Jogo original' / 'Enemy Infestation'
PIN = ('name', 'tag', 'job', 'template', 'room', 'grid_x', 'grid_y',
       'health', 'role', 'behaviours')


def pinned(entities):
    return [{k: getattr(e, k) for k in PIN} for e in entities]


def apply_presets(entities):
    for i, e in enumerate(entities):
        e.health = 1000 + i
        e.role = 1000 + i
        e.job = 'JOB0' + 'x' * 28 if i == 0 else f'Job{i}'
        beh = []
        for s in range(3):
            j = i * 3 + s
            beh.append((f'{j:04d}', -123456 if j == 0 else 100000 + j * 7919,
                        f'T{j}', f'{j:04d}', 70000 + j * 131, f'{j:04d}',
                        (37 * j + 200) % 256))
        e.behaviours = beh


def build_moved_level():
    maplv = engine.load_level(ROOT / 'Map1.res')
    scen = engine.load_level(ROOT / 'Scen01.res')
    level = engine.Level(source='x', entities=scen.entities,
                         title=maplv.title, grid_w=maplv.grid_w,
                         grid_h=maplv.grid_h, rooms=maplv.rooms)
    dexter = scen.entities[0]
    assert (dexter.grid_x, dexter.grid_y) == (130, 71), dexter
    goal = (124, 69)
    path = engine.find_path(level, (130, 71), goal)
    assert path and path[-1] == goal
    assert engine.plan_move(level, dexter, goal)
    dexter.orders, dexter.phases = [], []
    engine.issue_order(dexter, 6, 0, 0, goal, flags=1)
    dexter.payload_state['move'].update({
        'path20': 1, 'unit_w4c': 1, 'struct_eq_pathfirst': True,
        'list30stat1_nonzero': True, 'struct_eq_2c_mid': True,
        'point_eq_dd93_ax': 0, 'e210_result': 2, 'check40e098_ax': 1,
        'step_ax': 0})
    intermediate = None
    for i in range(len(path)):
        if i == len(path) - 1:
            dexter.payload_state['move']['step_ax'] = 1
        engine.advance_orders(level)
        if i == 0:
            intermediate = (dexter.grid_x, dexter.grid_y)
    assert intermediate == (129, 71), intermediate
    assert (dexter.grid_x, dexter.grid_y) == goal
    assert dexter.orders == []
    assert len(level.entities) == 26
    return level, dexter, intermediate


def main():
    ok = True
    def check(name, cond):
        nonlocal ok
        print(('PASS ' if cond else 'FAIL ') + name)
        ok = ok and bool(cond)
    level, dexter, intermediate = build_moved_level()
    check('move recipe intermediate (129,71)', intermediate == (129, 71))
    check('move recipe final (124,69)', (dexter.grid_x, dexter.grid_y) == (124, 69))
    apply_presets(level.entities)
    snapshot = copy.deepcopy(level)
    exp = pinned(snapshot.entities)
    check('preset census 26 distinct health/role/job',
          len({d['health'] for d in exp}) == 26 and len({d['role'] for d in exp}) == 26
          and len({d['job'] for d in exp}) == 26 and len(exp[0]['job']) == 32)
    check('preset byte26 hits 255 once (j=43)',
          [d['behaviours'][s][6] for d in exp for s in range(3)].count(255) == 1)
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / 'gauntlet.res'
        sg_writer.write_save(level.entities, f)
        blk, _raw = blk0.parse_file(f, verify_crc=True)
        check('CRC gate verify()==[]', blk0.verify(f) == [])
        check('field_a==0 all non-SPECIAL',
              all(e.field_a == 0 for e in blk.entries if e.type not in blk0.SPECIAL))
        raw_bytes = f.read_bytes()
        # disturb EVERY pinned field on live state
        for e in level.entities:
            e.name = 'DISTURBED'; e.tag = 'XXXX'; e.job = 'gone'
            e.template = 999; e.room = 'RM99'; e.grid_x = 1; e.grid_y = 2
            e.health = 7; e.role = 7
            e.behaviours.append(('zzzz', 1, 'T', 'AAAA', 1, 'AAAA', 1))
            e.behaviours.clear()
        check('snapshot unchanged after disturb', pinned(snapshot.entities) == exp)
        loaded = engine.load_save(f)
        got = pinned(loaded.entities)
        check('loaded count==26', len(loaded.entities) == 26)
        check('loaded pinned equality vs snapshot', got == exp)
        ldex = loaded.entities[0]
        check('loaded Dexter (124,69)', (ldex.grid_x, ldex.grid_y) == (124, 69))
        check('loaded entities are not live objects',
              all(g is not lv for g, lv in zip(loaded.entities, level.entities)))
        check('loaded entities are not snapshot objects',
              all(g is not sn for g, sn in zip(loaded.entities, snapshot.entities)))
        check('loaded behaviours lists are not live/snapshot lists',
              all(g.behaviours is not lv.behaviours and g.behaviours is not sn.behaviours
                  for g, lv, sn in zip(loaded.entities, level.entities, snapshot.entities)))
        # mutate loaded copy, reload from same bytes: unaffected
        loaded.entities[0].health = 424242
        loaded.entities[0].behaviours.append(('zzzz', 9, 'T', 'AAAA', 9, 'AAAA', 9))
        reloaded = engine.load_save(f)
        check('reload unaffected by loaded mutation', pinned(reloaded.entities) == exp)
        check('saved bytes unchanged by mutations', f.read_bytes() == raw_bytes)
        # ---- probe-only mutants: each MUST fail the equality/count asserts ----
        def mutant_fails(name, entities):
            mf = Path(td) / (name + '.res')
            sg_writer.write_save(entities, mf)
            m = engine.load_save(mf)
            fails = not (len(m.entities) == 26 and pinned(m.entities) == exp)
            check(f'mutant {name} correctly FAILS gauntlet', fails)
        bcast = copy.deepcopy(snapshot.entities)
        for e in bcast:
            e.health, e.role, e.job = snapshot.entities[0].health, snapshot.entities[0].role, snapshot.entities[0].job
            e.behaviours = list(snapshot.entities[0].behaviours)
        mutant_fails('broadcast', bcast)
        mutant_fails('discard25', copy.deepcopy(snapshot.entities)[:1])
        defaults = copy.deepcopy(snapshot.entities)
        for e in defaults:
            e.health, e.role, e.job, e.behaviours = 0, 0, '', []
        mutant_fails('defaults', defaults)
        class CacheLoader:
            def __init__(self): self.cache = {}
            def load(self, path):
                if path not in self.cache: self.cache[path] = engine.load_save(path)
                return self.cache[path]
        cl = CacheLoader()
        first = cl.load(f)
        first.entities[0].behaviours.append(('zzzz', 9, 'T', 'AAAA', 9, 'AAAA', 9))
        second = cl.load(f)
        check('mutant shallow-cache loader correctly FAILS isolation',
              pinned(second.entities) != exp)
    print('PHASE4 ROUNDTRIP', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
