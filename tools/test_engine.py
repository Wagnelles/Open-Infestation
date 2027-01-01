#!/usr/bin/env python3
"""Tests for engine.py skeleton. Run from repo root:
PYTHONDONTWRITEBYTECODE=1 python3 -B tools/test_engine.py"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine  # noqa: E402

ROOT = Path("Jogo original/Enemy Infestation")


class TestEngineSkeleton(unittest.TestCase):
    """Slice 125: save load + mind-dispatch tick wiring."""

    def test_load_and_tick(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        self.assertEqual(len(saves), 20)
        level = engine.load_save(saves[0])
        self.assertEqual(level.counts.get("sgpl"), 23)
        self.assertEqual(len(level.entities), 23)
        self.assertEqual(level.tick_count, 0)
        for ent in level.entities:
            self.assertIn(ent.template,
                          {5, 6, 7, 8, 9, 11, 20, 21, 22, 24, 25, 26, 27, 28, 33, 34, 35, 36})
            self.assertTrue(ent.room.startswith("RM"), ent.room)
        # sgmd behaviours joined by tag: 14 aliens, colonists none
        withb = [e for e in level.entities if e.behaviours]
        self.assertEqual(len(withb), 14)
        for ent in withb:
            self.assertEqual(ent.behaviours[0][:2], ("null", 80))  # SAVE9999-scoped
        # full slot payloads carried (slice 127): Queen A011 hunt slot
        queen = next(e for e in withb if e.tag == "A011")
        hunt = next(b for b in queen.behaviours if b[0] == "hunt")
        self.assertEqual(hunt, ("hunt", 220, "A011", "CO03", 942820690, "CO03", 0))
        # empty (all-NUL) slots excluded — falsifier R1 pin (slice 126)
        self.assertEqual(sorted(len(e.behaviours) for e in withb),
                         [2, 4, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 10])
        self.assertTrue(all("\x00" not in b[0] for e in withb for b in e.behaviours))
        # tick actuates signed-max over shipped timers (SAVE9999:
        # wand 9 timers >80, one hunt 220, four null@80) — slice 126
        acts = engine.tick(level)
        self.assertEqual(level.tick_count, 1)
        self.assertEqual(len(acts), 14)
        import collections
        self.assertEqual(collections.Counter(b for _, b in acts),
                         {"wand": 9, "null": 4, "hunt": 1})
        # seeded behaviours actuate signed-max timer, ties keep earlier
        ent = level.entities[0]
        ent.behaviours = [("grow", 90), ("null", 80)]
        acts = engine.tick(level)
        self.assertIn((ent.name, "grow"), acts)
        self.assertEqual(level.tick_count, 2)


    def test_orders(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        # append (flags&1): wake on first insert, point copied
        self.assertEqual(engine.issue_order(ent, 6, 0, 0, (58, 26), flags=1),
                         (1, False, True, True))
        self.assertEqual(ent.orders, [(6, 0, 0, (58, 26))])
        # dedup vs head: identical re-issue is a no-op (no clear)
        self.assertEqual(engine.issue_order(ent, 6, 0, 0, (58, 26), flags=0),
                         (0, False, False, False))
        self.assertEqual(len(ent.orders), 1)
        # flags&2 bypasses dedup but still clears (flags&1 clear)
        r = engine.issue_order(ent, 6, 0, 0, (58, 26), flags=2)
        self.assertEqual(r, (1, True, True, True))
        self.assertEqual(ent.orders, [(6, 0, 0, (58, 26))])
        # alloc failure after clear leaves queue empty
        self.assertEqual(engine.issue_order(ent, 9, 0, 0, None, flags=0, alloc_ok=False),
                         (0, True, False, False))
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.phases, [])  # phases reset with queue (R1 pin)
        # head dispatch reporting (handler addrs from slice 49 JT)
        engine.issue_order(ent, 9, 0, 0, None, flags=1)
        other = level.entities[1]
        engine.issue_order(other, 4, 0, 0, None, flags=1)
        events = engine.process_orders(level)
        self.assertIn((ent.name, 9, 0x40C257), events)
        self.assertIn((other.name, 4, 0x40C608), events)
        # head (not tail) dispatch on a 2-deep queue — R1 gap pin
        engine.issue_order(ent, 4, 0, 0, None, flags=1)
        self.assertEqual(len(ent.orders), 2)
        events = engine.process_orders(level)
        self.assertIn((ent.name, 9, 0x40C257), events)
        self.assertNotIn((ent.name, 4, 0x40C608), events)


    def test_click_issue(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        # mode 2 eligible -> order 9, flags=4 (clear+wake, no point)
        r = engine.click_issue(ent, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        self.assertEqual(r, (1, True, True, False))
        self.assertEqual(ent.orders, [(9, 0, 0, None)])
        # mode 2 ineligible (w74!=0) -> None, queue untouched
        self.assertIsNone(engine.click_issue(ent, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0))
        self.assertEqual(len(ent.orders), 1)
        # mode 1 chain-fail (d6==0) -> order 2 with param_b=target120
        r = engine.click_issue(ent, 1, 0xABCD, 0, 1, 1, 0, 0, 0, 99, 0, 0, 0, 0)
        self.assertEqual(r[0], 1)
        self.assertEqual(ent.orders, [(2, 0xABCD, 0, None)])
        # mode 1 far target (dist>=49) -> order 3
        engine.click_issue(ent, 1, 0x1234, 1, 1, 1, 0, 0, 0, 49, 0, 0, 0, 0)
        self.assertEqual(ent.orders, [(3, 0x1234, 0, None)])
        # mode 3 full chain -> order 3; mode 0 -> None
        engine.click_issue(ent, 3, 0x99, 1, 0, 1, 1, 1, 0, 0, 0, 0, 0, 0)
        self.assertEqual(ent.orders, [(3, 0x99, 0, None)])
        self.assertIsNone(engine.click_issue(ent, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0))
        # mode2 param_b stays 0 even with nonzero target120 (R1 pin)
        engine.click_issue(ent, 2, 0xABCD, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        self.assertEqual(ent.orders, [(9, 0, 0, None)])
        # mode1 dist boundary: 48 -> order 1 (49 -> 3 above)
        engine.click_issue(ent, 1, 0x77, 1, 1, 1, 0, 0, 0, 48, 0, 0, 0, 0)
        self.assertEqual(ent.orders, [(1, 0x77, 0, None)])
        # flags kwarg is exactly 4 (spy; 4 vs 0 indistinguishable by queue state)
        from unittest import mock
        with mock.patch.object(engine, "issue_order", wraps=engine.issue_order) as spy:
            engine.click_issue(ent, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        self.assertEqual(spy.call_args.kwargs.get("flags"), 4)


    def test_order_phases(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        engine.issue_order(ent, 2, 0, 0, None, flags=1)
        self.assertEqual(ent.phases, [[0, 0]])
        # first advance: init (words (1,0) -> unit98/9c) + execute report
        events = engine.advance_orders(level)
        self.assertIn(('init', ent.name, 2, (1, 0)), events)
        self.assertIn(('execute', ent.name, 2, 0x40CC1C), events)
        self.assertEqual((ent.unit98, ent.unit9c), (1, 0))
        self.assertEqual(ent.phases, [[1, 0]])
        # second advance: init gated off, execute still reported
        events = engine.advance_orders(level)
        self.assertNotIn(('init', ent.name, 2, (1, 0)), events)
        self.assertIn(('execute', ent.name, 2, 0x40CC1C), events)
        # order 9: no init words, execute callee FUN_40efd0
        other = level.entities[1]
        engine.issue_order(other, 9, 0, 0, None, flags=1)
        events = engine.advance_orders(level)
        self.assertIn(('init', other.name, 9, None), events)
        self.assertIn(('execute', other.name, 9, 0x40EFD0), events)
        # clear+append after init: phases reset to [[0,0]], no stale [1,0]
        engine.issue_order(ent, 3, 0, 0, None, flags=0)
        self.assertEqual(ent.phases, [[0, 0]])
        # empty queue: no events for fresh entity
        fresh = level.entities[2]
        self.assertEqual([e for e in engine.advance_orders(level) if e[1] == fresh.name], [])


    def test_order_drain(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        engine.issue_order(ent, 9, 0, 0, None, flags=1)
        engine.issue_order(ent, 2, 0, 0, None, flags=1)
        self.assertEqual(len(ent.orders), 2)
        # mark head complete (white-box phase seam): advance pops it,
        # then inits the next head in the same call
        ent.phases[0] = [1, 1]
        events = engine.advance_orders(level)
        self.assertIn(('pop', ent.name, 9), events)
        self.assertIn(('init', ent.name, 2, (1, 0)), events)
        self.assertEqual(ent.orders, [(2, 0, 0, None)])
        self.assertEqual(ent.phases, [[1, 0]])
        # draining the last completed head leaves an empty queue
        ent.phases[0] = [1, 1]
        events = engine.advance_orders(level)
        self.assertIn(('pop', ent.name, 2), events)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.phases, [])
        # loop: two completed heads pop in ONE call, then init+execute
        engine.issue_order(ent, 9, 0, 0, None, flags=1)
        engine.issue_order(ent, 8, 0, 0, None, flags=1)
        engine.issue_order(ent, 2, 0, 0, None, flags=1)
        ent.phases[0] = [1, 1]
        ent.phases[1] = [1, 1]
        events = engine.advance_orders(level)
        self.assertIn(('pop', ent.name, 9), events)
        self.assertIn(('pop', ent.name, 8), events)
        self.assertIn(('init', ent.name, 2, (1, 0)), events)
        self.assertIn(('execute', ent.name, 2, 0x40CC1C), events)
        self.assertLess(events.index(('pop', ent.name, 9)),
                        events.index(('pop', ent.name, 8)))
        self.assertEqual(ent.orders, [(2, 0, 0, None)])


    def test_order6_completion(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        # cocoon template 5: order 6 completes immediately (kind==5
        # branch only: seams set so db98/step branches would NOT complete)
        ent.template = 5
        ent.move_step_ax = 9
        ent.step_ax = 0
        engine.issue_order(ent, 6, 0, 0, (10, 10), flags=1)
        events = engine.advance_orders(level)
        self.assertIn(('execute', ent.name, 6, 0x40C904), events)
        self.assertIn(('pop', ent.name, 6), events)
        self.assertEqual(ent.orders, [])
        # warrior template 7: move_step_ax==0 completes
        ent.template = 7
        ent.move_step_ax = 0
        engine.issue_order(ent, 6, 0, 0, (10, 10), flags=1)
        engine.advance_orders(level)
        self.assertEqual(ent.orders, [])
        # warrior still stepping (step_ax==0): stays queued, re-executes
        ent.move_step_ax = 1
        ent.step_ax = 0
        engine.issue_order(ent, 6, 0, 0, (10, 10), flags=1)
        events = engine.advance_orders(level)
        self.assertIn(('execute', ent.name, 6, 0x40C904), events)
        self.assertEqual(len(ent.orders), 1)
        self.assertEqual(ent.phases, [[1, 0]])
        # step_ax!=0 completes; order 0x14 shares the callee
        ent.step_ax = 3
        engine.issue_order(ent, 0x14, 0, 0, (10, 10), flags=0)
        self.assertEqual(ent.orders, [(0x14, 0, 0, (10, 10))])
        events = engine.advance_orders(level)
        self.assertIn(('execute', ent.name, 0x14, 0x40C904), events)
        self.assertIn(('pop', ent.name, 0x14), events)
        self.assertEqual(ent.orders, [])


    def test_party_move(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        results = engine.party_move(level, ent)
        self.assertEqual([r[0] for r in results], [1, 1, 1])
        self.assertEqual(ent.orders, [(6, 0, 0, (0x58, 0x21)),
                                      (6, 0, 0, (0x5A, 0x1C)),
                                      (6, 0, 0, (0x59, 0x1B))])
        self.assertEqual(ent.phases, [[0, 0], [0, 0], [0, 0]])
        self.assertEqual(engine.PARTY_MOVE_TIMER_MS, 10000)
        self.assertEqual(level.timers, [(10000, 0x429DA8)])
        # param_b=[0x4661c0] room-id global carried into queue tuples
        ent2 = level.entities[1]
        engine.party_move(level, ent2, param_b=0x1234)
        self.assertEqual(ent2.orders[0], (6, 0x1234, 0, (0x58, 0x21)))
        # cocoon template: all three complete+pop in one advance
        ent.template = 5
        events = engine.advance_orders(level)
        self.assertEqual([e for e in events if e[0] == 'pop' and e[1] == ent.name],
                         [('pop', ent.name, 6)] * 3)
        self.assertEqual(ent.orders, [])


    def test_spawn_party(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        base = len(level.entities)
        # abort gates: no space, or party already present
        self.assertEqual(engine.spawn_party(level, False, False), (True, []))
        self.assertEqual(engine.spawn_party(level, True, True), (True, []))
        self.assertEqual(len(level.entities), base)
        # success: 5 named members, per-spawn order counts, timer
        aborted, created = engine.spawn_party(level, True, False, param_b=7)
        self.assertFalse(aborted)
        self.assertEqual([e.name for e in created],
                         ["John", "Penelope", "Vincent", "Darla", "Wayne"])
        self.assertEqual([len(e.orders) for e in created], [2, 1, 1, 1, 1])
        self.assertEqual(created[0].orders,
                         [(6, 7, 0, (0x58, 0x1A)), (6, 7, 0, (0x58, 0x1C))])
        self.assertEqual(len(level.entities), base + 5)
        self.assertIn((3000, 0x429850), level.timers)


    def test_load_level(self):
        # Map archive: title/grid/rooms, no spawns
        lv = engine.load_level(ROOT / "Map1.res")
        self.assertEqual(lv.title, "The greenhouse")
        self.assertEqual((lv.grid_w, lv.grid_h), (172, 184))
        self.assertEqual(len(lv.room_ids), 38)
        self.assertEqual(lv.room_ids[:3], ['RM01', 'RM05', 'RM34'])
        self.assertEqual(lv.entities, [])
        self.assertEqual(lv.counts.get("mapd"), 2)
        # Scenario archive: spawns, no map
        sc = engine.load_level(ROOT / "Scen00.res")
        self.assertEqual(len(sc.entities), 27)
        self.assertEqual(sc.counts.get("lply"), 27)
        self.assertEqual(sc.counts.get("scen"), 1)
        for ent in sc.entities:
            self.assertTrue(ent.room.startswith("RM"), ent.room)
        first = sc.entities[0]
        self.assertEqual((first.name, first.tag, first.template,
                          first.mind_template, first.room,
                          first.grid_x, first.grid_y),
                         ('Steve Hani', 'COMM', 26, 0, 'RM10', 23, 152))
        self.assertEqual(engine.tick(sc), [])  # no behaviours yet


    def test_assign_rosters(self):
        patr, mind = engine.load_templates(ROOT / "Stdres.res")
        self.assertEqual(len(patr), 21)
        self.assertEqual(len(mind), 13)
        self.assertEqual(mind[2], ['null'])
        sc = engine.load_level(ROOT / "Scen00.res")
        engine.assign_rosters(sc, patr, mind)
        self.assertEqual(sum(1 for e in sc.entities if e.behaviours), 27)
        steve = sc.entities[0]
        self.assertEqual(steve.behaviours, [('null', 80, '', '', 0, '', 0)])
        # colonist templates (f0==0) all select template 2 -> null only
        for ent in sc.entities:
            if patr[ent.template].f0 != 1:
                self.assertEqual([b[0] for b in ent.behaviours], ['null'])
        # f0==1 robot (Big Rick, template 10, mind_template 3) -> mind3 roster
        rick = next(e for e in sc.entities if e.name == 'Big Rick')
        self.assertEqual([b[0] for b in rick.behaviours],
                         ['null', 'atck', 'weap', 'heal'])
        # unknown template -> roster skipped (behaviours stay empty)
        ghost = engine.Entity(name='Ghost', tag='', job='', template=999,
                              room='', grid_x=0, grid_y=0, health=0)
        engine.assign_rosters(engine.Level('x', [ghost]), patr, mind)
        self.assertEqual(ghost.behaviours, [])


    def test_init_timers(self):
        t = engine.init_timer
        self.assertEqual(t("null", 999), 80)
        self.assertEqual(t("grow", 25, grow_field24=10), 79)   # (70+25)->clamp 79
        self.assertEqual(t("grow", 5, grow_field24=70), 15)    # 10+5
        self.assertEqual(t("wand", 77), 37)                    # 77%40
        self.assertEqual(t("buld", 125), 5)                    # 125%60
        self.assertEqual(t("expl", 41), 1)                     # 41%20
        self.assertEqual(t("lock", 39), 19)                    # 39%20
        self.assertEqual(t("suck", 61), 1)                     # 61%60
        self.assertEqual(t("hunt", 999), 0)                    # unwired seam
        # roster wiring: Scen03 warrior grow with rand seam 39, field24 10
        patr, mind = engine.load_templates(ROOT / "Stdres.res")
        sc = engine.load_level(ROOT / "Scen03.res")
        engine.assign_rosters(sc, patr, mind, rand_fn=lambda: 39, grow_field24=10)
        war = next(e for e in sc.entities if e.template == 7)
        grow = next(b for b in war.behaviours if b[0] == "grow")
        self.assertEqual(grow[1], 79)  # (80-10)+(39%30=9)=79


    def test_fn_b_steps(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.template = 6
        ent.behaviours = [('grow', 10, '', '', 0, '', 0),
                          ('wand', 100, '', '', 0, '', 0),
                          ('expl', 139, '', '', 0, '', 0)]
        ent.payload_state = {'grow': {'progress': 0, 'stage': 1, 'field24': 5},
                             'wand': {'countdown': 1}}
        war = level.entities[1]
        war.template = 7  # buld requires Warrior kind
        war.behaviours = [('buld', 149, '', '', 0, '', 0)]
        engine.run_fn_b(level, rand_fn=lambda: 0)
        timers = {b[0]: b[1] for b in ent.behaviours}
        self.assertEqual(timers['grow'], 10)      # progress step, timer kept
        self.assertEqual(ent.payload_state['grow']['progress'], 1)
        self.assertEqual(timers['wand'], 40)      # countdown 1->0 resets timer 40
        self.assertEqual(ent.payload_state['wand']['countdown'], 0)
        self.assertEqual(war.behaviours[0][1], 151)  # 149<150 -> +2
        self.assertEqual(timers['expl'], 140)     # kind6 +1 at 139
        # default tick does NOT run fn_b (wand timer untouched)
        ent.behaviours = [('wand', 100, '', '', 0, '', 0)]
        engine.tick(level)
        self.assertEqual(ent.behaviours[0][1], 100)
        # tick integration on shipped save: atck tail (wait+210) now
        # wins most actuations (slice 142); hunt 220 still Queen's
        lv2 = engine.load_save(saves[0])
        acts = engine.tick(lv2, run_behaviours=True, rand_fn=lambda: 0)
        import collections
        self.assertEqual(collections.Counter(b for _, b in acts),
                         {"atck": 12, "hunt": 1, "null": 1})


    def test_fn_b_heal_lock(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.template = 7
        ent.behaviours = [('heal', 55, '', '', 0, '', 0),
                          ('lock', 0, '', '', 0, '', 0)]
        # heal defaults (alive, not found) -> timer 0; lock no-range -> 0
        engine.run_fn_b(level, rand_fn=lambda: 39)
        timers = {b[0]: b[1] for b in ent.behaviours}
        self.assertEqual(timers['heal'], 0)
        self.assertEqual(timers['lock'], 0)
        # heal found near -> 260; far -> 200; dead owner -> unchanged
        ent.payload_state['heal'] = {'alive': True, 'found': True, 'dist': 10}
        engine.run_fn_b(level, rand_fn=lambda: 39)
        self.assertEqual(ent.behaviours[0][1], 260)
        ent.payload_state['heal'] = {'alive': True, 'found': True, 'dist': 99}
        engine.run_fn_b(level, rand_fn=lambda: 39)
        self.assertEqual(ent.behaviours[0][1], 200)
        ent.payload_state['heal'] = {'alive': False, 'found': True, 'dist': 10}
        engine.run_fn_b(level, rand_fn=lambda: 39)
        self.assertEqual(ent.behaviours[0][1], 200)
        # lock in-range with target: timer0 -> rand%20
        ent.payload_state['lock'] = {'in_range': 1, 'target': 1}
        engine.run_fn_b(level, rand_fn=lambda: 39)
        self.assertEqual(ent.behaviours[1][1], 19)


    def test_fn_b_hunt(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.template = 7
        ent.behaviours = [('hunt', 99, '', '', 0, '', 0)]
        ent.payload_state = {'hunt': {'countdown': 0, 'target': 5}}
        engine.run_fn_b(level)
        self.assertEqual(ent.payload_state['hunt']['countdown'], 15)
        self.assertEqual(ent.payload_state['hunt']['target'], 5)  # reload does not clear
        self.assertEqual(ent.behaviours[0][1], 99)  # timer untouched
        ent.payload_state['hunt']['countdown'] = 1
        engine.run_fn_b(level)
        self.assertEqual(ent.payload_state['hunt']['countdown'], 0)
        self.assertEqual(ent.payload_state['hunt']['target'], 0)  # cleared at 0
        # Hunter kind 9 skips countdown entirely (incl. cd==0: no reload/clear)
        ent.template = 9
        ent.payload_state['hunt'] = {'countdown': 7, 'target': 3}
        engine.run_fn_b(level)
        self.assertEqual(ent.payload_state['hunt'], {'countdown': 7, 'target': 3})
        ent.payload_state['hunt'] = {'countdown': 0, 'target': 5}
        engine.run_fn_b(level)
        self.assertEqual(ent.payload_state['hunt'], {'countdown': 0, 'target': 5})


    def test_fn_b_suck(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.template = 7
        ent.behaviours = [('suck', 50, '', '', 0, '', 0)]
        # defaults (cur44=0): unchanged
        engine.run_fn_b(level, rand_fn=lambda: 39)
        self.assertEqual(ent.behaviours[0][1], 50)
        # cocoon kind 5 -> timer 0
        ent.template = 5
        engine.run_fn_b(level, rand_fn=lambda: 39)
        self.assertEqual(ent.behaviours[0][1], 0)
        # state_nonzero branch -> rand%20
        ent.template = 7
        ent.behaviours = [('suck', 50, '', '', 0, '', 0)]
        ent.payload_state['suck'] = {'state_nonzero': True, 'cur44': 3}
        engine.run_fn_b(level, rand_fn=lambda: 39)
        self.assertEqual(ent.behaviours[0][1], 19)
        # drain branch: cur44 decrements, timer +1 under 145
        ent.payload_state['suck'] = {'cur44': 3, 'energy': 0, 'payload4': 1,
                                     'check4370b0': 1}
        engine.run_fn_b(level, rand_fn=lambda: 39)
        self.assertEqual(ent.behaviours[0][1], 20)
        self.assertEqual(ent.payload_state['suck']['cur44'], 2)


    def test_fn_b_atck(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.template = 7
        ent.behaviours = [('atck', 0, '', '', 0, '', 0)]
        ent.payload_state = {'atck': {'wait': 5, 'dist': 999}}
        engine.run_fn_b(level)
        self.assertEqual(ent.behaviours[0][1], 215)  # wait5 + range210
        self.assertEqual(ent.payload_state['atck']['wait'], 4)
        # cocoon kind5: effective range 0 -> timer = wait
        ent.template = 5
        ent.payload_state['atck'] = {'wait': 3, 'dist': 1}
        engine.run_fn_b(level)
        self.assertEqual(ent.behaviours[0][1], 3)
        # grub kind6 far: effective range 20
        ent.template = 6
        ent.payload_state['atck'] = {'wait': 0, 'dist': 20}
        engine.run_fn_b(level)
        self.assertEqual(ent.behaviours[0][1], 20)


    def test_fn_b_lure(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.template = 7
        ent.behaviours = [('lure', 33, '', '', 0, '', 0)]
        # busy seam: untouched (None outcome)
        ent.payload_state = {'lure': {'busy': 1, 'energy': 3, 'flag8': 1}}
        engine.run_fn_b(level, rand_fn=lambda: 5)
        self.assertEqual(ent.behaviours[0][1], 33)
        # far + energy: timer 0, flag cleared, energy-1
        ent.payload_state['lure'] = {'busy': 0, 'check416510': 1, 'dist': 500,
                                     'energy': 3, 'flag8': 1}
        engine.run_fn_b(level, rand_fn=lambda: 5)
        self.assertEqual(ent.behaviours[0][1], 0)
        self.assertEqual(ent.payload_state['lure']['energy'], 2)
        self.assertEqual(ent.payload_state['lure']['flag8'], 0)
        # far, no energy, check117dd0 set: timer 170, flag 1
        ent.payload_state['lure'] = {'busy': 0, 'check416510': 1, 'dist': 500,
                                     'energy': 0, 'flag8': 0, 'check417dd0': 1}
        engine.run_fn_b(level, rand_fn=lambda: 5)
        self.assertEqual(ent.behaviours[0][1], 170)
        self.assertEqual(ent.payload_state['lure']['flag8'], 1)
        # tail recharge: energy := rand%8+2, timer 0
        ent.payload_state['lure'] = {'busy': 0, 'check416510': 1, 'dist': 500,
                                     'energy': 0, 'flag8': 0, 'check417dd0': 0}
        engine.run_fn_b(level, rand_fn=lambda: 5)
        self.assertEqual(ent.behaviours[0][1], 0)
        self.assertEqual(ent.payload_state['lure']['energy'], 7)


    def test_fn_b_weap(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.template = 7
        ent.behaviours = [('weap', 44, '', '', 0, '', 0)]
        # out of range: untouched (timer + counter)
        engine.run_fn_b(level)
        self.assertEqual(ent.behaviours[0][1], 44)
        self.assertEqual(ent.payload_state['weap']['counter'], 0)
        # arming: counter increments, timer untouched until 8
        ent.payload_state['weap'] = {'in_range': 1}
        engine.run_fn_b(level)
        self.assertEqual(ent.payload_state['weap']['counter'], 1)
        self.assertEqual(ent.behaviours[0][1], 44)
        # armed + found close: timer 260, payload4 = found
        ent.payload_state['weap'] = {'in_range': 1, 'counter': 8, 'current': 0,
                                     'found': 5, 'sqdist': 10}
        engine.run_fn_b(level)
        self.assertEqual(ent.behaviours[0][1], 260)
        self.assertEqual(ent.payload_state['weap']['payload4'], 5)
        # current target not owned: timer 250, payload4 preserved (None branch)
        ent.payload_state['weap'] = {'in_range': 1, 'counter': 8, 'current': 9,
                                     'owner_eq': False, 'found': 5, 'sqdist': 10,
                                     'payload4': 7}
        engine.run_fn_b(level)
        self.assertEqual(ent.behaviours[0][1], 250)
        self.assertEqual(ent.payload_state['weap']['payload4'], 7)


    def test_fn_b_ambu(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.behaviours = [('ambu', 100, '', '', 0, '', 0)]
        # kind6 +1; kind7 +2
        ent.template = 6
        engine.run_fn_b(level, rand_fn=lambda: 39)
        self.assertEqual(ent.behaviours[0][1], 101)
        ent.template = 7
        engine.run_fn_b(level, rand_fn=lambda: 39)
        self.assertEqual(ent.behaviours[0][1], 103)
        # kind5 pins timer 0, phase untouched
        ent.template = 5
        ent.payload_state['ambu'] = {'payload_phase': 3, 'flag10': 2}
        engine.run_fn_b(level, rand_fn=lambda: 39)
        self.assertEqual(ent.behaviours[0][1], 0)
        self.assertEqual(ent.payload_state['ambu']['payload_phase'], 3)
        # phase sync write-back: global!=payload adopts global
        ent.template = 7
        ent.payload_state['ambu'] = {'global_phase': 1, 'payload_phase': 0,
                                     'flag10': 0, 'helper436334': 0}
        engine.run_fn_b(level, rand_fn=lambda: 39)
        self.assertEqual(ent.payload_state['ambu']['payload_phase'], 1)
        # pin 165 via flag10 + helper; helper gate required (negative pin)
        ent.template = 7
        ent.behaviours = [('ambu', 50, '', '', 0, '', 0)]
        ent.payload_state['ambu'] = {'global_phase': 1, 'payload_phase': 1,
                                     'flag10': 1, 'helper436334': 1}
        engine.run_fn_b(level, rand_fn=lambda: 39)
        self.assertEqual(ent.behaviours[0][1], 165)
        ent.behaviours = [('ambu', 50, '', '', 0, '', 0)]
        ent.payload_state['ambu'] = {'global_phase': 1, 'payload_phase': 1,
                                     'flag10': 1, 'helper436334': 0}
        engine.run_fn_b(level, rand_fn=lambda: 39)
        self.assertEqual(ent.behaviours[0][1], 52)  # +2 only, no pin


    def test_fn_b_grab(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.template = 7
        ent.behaviours = [('grab', 77, '', '', 0, '', 0)]
        # defaults (out of range): timer0 route
        engine.run_fn_b(level, rand_fn=lambda: 5)
        self.assertEqual(ent.behaviours[0][1], 0)
        self.assertEqual(ent.payload_state['grab']['route'], 'timer0')
        # occupied + clearing AND-chain complete -> 0; partial -> 180
        ent.behaviours = [('grab', 77, '', '', 0, '', 0)]
        ent.payload_state['grab'] = {'in_range': 1, 'state': 1, 'busy': 1,
                                     'check415424': 1, 'slot8': 1, 'check425d74': 1}
        engine.run_fn_b(level, rand_fn=lambda: 5)
        self.assertEqual(ent.behaviours[0][1], 0)
        ent.payload_state['grab'] = {'in_range': 1, 'state': 1, 'busy': 1,
                                     'check415424': 1, 'slot8': 1, 'check425d74': 0}
        engine.run_fn_b(level, rand_fn=lambda: 5)
        self.assertEqual(ent.behaviours[0][1], 180)
        # scan: stage pick 3 (rand%4!=0), timer untouched
        ent.payload_state['grab'] = {'in_range': 1, 'state': 0, 'cur40_less': True}
        engine.run_fn_b(level, rand_fn=lambda: 5)
        self.assertEqual(ent.payload_state['grab']['route'], 'scan')
        self.assertEqual(ent.payload_state['grab']['stage'], 3)
        self.assertEqual(ent.behaviours[0][1], 180)
        # rand reduction pinned: raw 4 -> %4==0 -> stage 2 (not raw!=0 -> 3)
        engine.run_fn_b(level, rand_fn=lambda: 4)
        self.assertEqual(ent.payload_state['grab']['stage'], 2)


    def test_queen_gated(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        patr, mind = engine.load_templates(ROOT / "Stdres.res")
        # roster filter: warrior (template 7) drops spin/nest; queen keeps
        war = level.entities[0]
        war.template = 7
        war.mind_template = 1
        queen = level.entities[1]
        queen.template = 11
        queen.mind_template = 1
        engine.assign_rosters(level, patr, mind)
        self.assertNotIn('spin', [b[0] for b in war.behaviours])
        self.assertNotIn('nest', [b[0] for b in war.behaviours])
        self.assertIn('grow', [b[0] for b in war.behaviours])
        self.assertIn('spin', [b[0] for b in queen.behaviours])
        self.assertIn('nest', [b[0] for b in queen.behaviours])
        # unknown slot names dropped (dispatcher fall-through ret)
        custom = dict(mind)
        custom[1] = ['zzzz', 'spin', 'grow']
        war.behaviours = []
        queen.behaviours = []
        engine.assign_rosters(level, patr, custom)
        self.assertEqual([b[0] for b in war.behaviours], ['grow'])
        self.assertEqual([b[0] for b in queen.behaviours], ['spin', 'grow'])
        # fn_b bodies (slice 172): nest queen payload4=0 -> timer+1;
        # spin default seams (check415380=0) -> early timer0, no hunt
        queen.behaviours = [('nest', 42, '', '', 0, '', 0),
                            ('spin', 43, '', '', 0, '', 0)]
        engine.run_fn_b(level)
        self.assertEqual([b[1] for b in queen.behaviours], [43, 0])
        self.assertFalse(queen.payload_state['spin']['hunt_fired'])
        self.assertEqual(queen.payload_state['spin']['word4'], 0)


    def test_actuation_orders(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        # heal: order 0x13 ecx=1 when not busy; none when busy
        ent.behaviours = [('heal', 50, '', '', 0, '', 0)]
        engine.tick(level)
        self.assertEqual(ent.orders, [(0x13, 0, 1, None)])
        ent.orders = []
        ent.phases = []
        ent.payload_state['heal'] = {'busy40f2c0': 1}
        engine.tick(level)
        self.assertEqual(ent.orders, [])
        # lure: order 0x14 ecx=rand%4+1
        ent.behaviours = [('lure', 50, '', '', 0, '', 0)]
        ent.payload_state.pop('heal', None)
        engine.tick(level, rand_fn=lambda: 5)
        self.assertEqual(ent.orders, [(0x14, 0, 2, None)])
        # suck: order 0x10 + timer reset -60 when payload4 set
        ent.orders = []
        ent.phases = []
        ent.behaviours = [('suck', 50, '', '', 0, '', 0)]
        ent.payload_state['suck'] = {'payload4': 9}
        engine.tick(level)
        self.assertEqual(ent.orders, [(0x10, 0, 0, None)])
        self.assertEqual(ent.behaviours[0][1], -60)
        # best-only issuance: heal(50) beats suck(10) -> only 0x13, suck timer kept
        ent.orders = []
        ent.phases = []
        ent.behaviours = [('suck', 10, '', '', 0, '', 0),
                          ('heal', 50, '', '', 0, '', 0)]
        ent.payload_state['suck'] = {'payload4': 9}
        ent.payload_state.pop('heal', None)
        engine.tick(level)
        self.assertEqual(ent.orders, [(0x13, 0, 1, None)])
        self.assertEqual(ent.behaviours[0][1], 10)


    def test_actuation_hunt(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.behaviours = [('hunt', 50, '', '', 0, '', 0)]
        # unchanged + not busy -> order 1
        engine.tick(level)
        self.assertEqual(ent.orders, [(1, 0, 0, None)])
        # busy + unchanged + not retargeted -> suppressed
        ent.orders = []
        ent.phases = []
        ent.payload_state['hunt'] = {'busy': 1}
        engine.tick(level)
        self.assertEqual(ent.orders, [])
        # busy but changed -> order 1 still issued
        ent.payload_state['hunt'] = {'busy': 1, 'changed': True}
        engine.tick(level)
        self.assertEqual(ent.orders, [(1, 0, 0, None)])
        # busy but retargeted -> order 1 still issued
        ent.orders = []
        ent.phases = []
        ent.payload_state['hunt'] = {'busy': 1, 'retargeted': True}
        engine.tick(level)
        self.assertEqual(ent.orders, [(1, 0, 0, None)])
        # state pre-order: 0x12 then 1
        ent.orders = []
        ent.phases = []
        ent.payload_state['hunt'] = {'state416a58': 1}
        engine.tick(level)
        self.assertEqual(ent.orders, [(0x12, 0, 0, None), (1, 0, 0, None)])
        # arg-order spy: retargeted/changed swap is behaviorally
        # equivalent (conjunction commutes) — pin call args directly
        from unittest import mock
        ent.orders = []
        ent.phases = []
        ent.payload_state['hunt'] = {'state416a58': 7, 'busy': 8,
                                     'retargeted': True, 'changed': False}
        with mock.patch.object(engine.assets, "hunt_actuation",
                               wraps=engine.assets.hunt_actuation) as spy:
            engine.tick(level)
        calls = [c.args for c in spy.call_args_list]
        self.assertTrue(any(a[0] == 7 and a[1] == 8 and a[2] is True
                            and a[3] is False for a in calls), calls)


    def test_actuation_atck(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.behaviours = [('atck', 50, '', '', 0, '', 0)]
        # busy: no orders (even with state set — suppression pin), wait kept
        ent.payload_state['atck'] = {'busy40f2c0': 1, 'wait': 5, 'state416a58': 1}
        engine.tick(level)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.payload_state['atck']['wait'], 5)
        # wait==0 arms to 10, no order without state
        ent.payload_state['atck'] = {'wait': 0, 'state416a58': 0}
        engine.tick(level)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.payload_state['atck']['wait'], 10)
        # state set: order 0x12 issued, wait kept
        ent.payload_state['atck'] = {'wait': 5, 'state416a58': 1}
        engine.tick(level)
        self.assertEqual(ent.orders, [(0x12, 0, 0, None)])
        self.assertEqual(ent.payload_state['atck']['wait'], 5)


    def test_actuation_atck_body(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.behaviours = [('atck', 50, '', '', 0, '', 0)]
        # state path + attack gate (rangeNow==last, counter0): 0x12 then 6, pulse<9
        ent.payload_state['atck'] = {'wait': 5, 'state416a58': 1,
                                     'range_now': 50, 'last_range': 50,
                                     'counter': 0, 'dist': 5}
        engine.tick(level)
        self.assertEqual(ent.orders, [(0x12, 0, 0, None), (6, 0, 0, None)])
        self.assertEqual(ent.payload_state['atck']['gate'], 'attack')
        self.assertTrue(ent.payload_state['atck']['pulse'])
        # seek path: candidate found -> order 1, counter armed to 1
        ent.orders = []
        ent.phases = []
        ent.payload_state['atck'] = {'wait': 5, 'state416a58': 1,
                                     'range_now': 50, 'last_range': 51,
                                     'counter': 0, 'candidate_found': True}
        engine.tick(level)
        self.assertEqual(ent.orders, [(0x12, 0, 0, None), (1, 0, 0, None)])
        self.assertEqual(ent.payload_state['atck']['counter'], 1)
        # equal range but counter!=0 -> seek (gate counter pin)
        ent.orders = []
        ent.phases = []
        ent.payload_state['atck'] = {'wait': 5, 'state416a58': 1,
                                     'range_now': 50, 'last_range': 50,
                                     'counter': 1, 'candidate_found': True}
        engine.tick(level)
        self.assertEqual(ent.payload_state['atck']['gate'], 'seek')
        self.assertEqual(ent.orders, [(0x12, 0, 0, None), (1, 0, 0, None)])
        # attack at dist>=9: order 6 still issued, pulse False (threshold pin)
        ent.orders = []
        ent.phases = []
        ent.payload_state['atck'] = {'wait': 5, 'state416a58': 1,
                                     'range_now': 50, 'last_range': 50,
                                     'counter': 0, 'dist': 50}
        engine.tick(level)
        self.assertEqual(ent.orders, [(0x12, 0, 0, None), (6, 0, 0, None)])
        self.assertFalse(ent.payload_state['atck']['pulse'])
        # busy head suppresses body entirely
        ent.orders = []
        ent.phases = []
        ent.payload_state['atck'] = {'busy40f2c0': 1, 'wait': 5, 'state416a58': 1,
                                     'range_now': 50, 'last_range': 50}
        engine.tick(level)
        self.assertEqual(ent.orders, [])
        self.assertNotIn('gate', ent.payload_state['atck'])


    def test_actuation_weap(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.behaviours = [('weap', 44, '', '', 0, '', 0)]
        # path A no current: order 5 (pc=0), timer 0, counter reset
        ent.payload_state['weap'] = {'counter': 8}
        engine.tick(level)
        self.assertEqual(ent.orders, [(5, 0, 0, None)])
        self.assertEqual(ent.behaviours[0][1], 0)
        self.assertEqual(ent.payload_state['weap']['counter'], 0)
        # path A owned current: orders 7 + 5 (pc=1)
        ent.orders = []
        ent.phases = []
        ent.payload_state['weap'] = {'current': 5, 'owner_eq': True}
        engine.tick(level)
        self.assertEqual(ent.orders, [(7, 0, 0, None), (5, 0, 1, None)])
        # path B foreign current: double order 7, counter untouched
        ent.orders = []
        ent.phases = []
        ent.payload_state['weap'] = {'current': 9, 'owner_eq': False,
                                     'edi': 3, 'counter': 8}
        engine.tick(level)
        self.assertEqual(ent.orders, [(7, 3, 0, None), (7, 0, 0, None)])
        self.assertEqual(ent.payload_state['weap']['counter'], 8)
        # busy path A: nothing issued, timer kept
        ent.orders = []
        ent.phases = []
        ent.behaviours = [('weap', 44, '', '', 0, '', 0)]
        ent.payload_state['weap'] = {'busy40f2c0': 1}
        engine.tick(level)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.behaviours[0][1], 44)


    def test_actuation_ambu(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.template = 7
        ent.behaviours = [('ambu', 50, '', '', 0, '', 0)]
        # pick + found: order 6, timer re-armed rand%20 (39->19)
        ent.payload_state['ambu'] = {'helper436334': 1, 'list_count': 3,
                                     'pick_found': True}
        engine.tick(level, rand_fn=lambda: 39)
        self.assertEqual(ent.orders, [(6, 0, 0, None)])
        self.assertEqual(ent.behaviours[0][1], 19)
        # pick but not found: no order, timer still re-armed
        ent.orders = []
        ent.phases = []
        ent.behaviours = [('ambu', 50, '', '', 0, '', 0)]
        ent.payload_state['ambu'] = {'helper436334': 1, 'list_count': 3,
                                     'pick_found': False}
        engine.tick(level, rand_fn=lambda: 39)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.behaviours[0][1], 19)
        # busy head: ret route, timer still re-armed, no order
        ent.behaviours = [('ambu', 50, '', '', 0, '', 0)]
        ent.payload_state['ambu'] = {'busy': 1, 'helper436334': 1,
                                     'list_count': 3, 'pick_found': True}
        engine.tick(level, rand_fn=lambda: 39)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.behaviours[0][1], 19)
        # helper==0 or empty list: ret route, no order, timer re-armed
        for seams in ({'helper436334': 0, 'list_count': 3, 'pick_found': True},
                      {'helper436334': 1, 'list_count': 0, 'pick_found': True}):
            ent.orders = []
            ent.phases = []
            ent.behaviours = [('ambu', 50, '', '', 0, '', 0)]
            ent.payload_state['ambu'] = dict(seams)
            engine.tick(level, rand_fn=lambda: 39)
            self.assertEqual(ent.orders, [])
            self.assertEqual(ent.behaviours[0][1], 19)
        # kind5 cocoon: ret route even with helper/list/pick set
        ent.template = 5
        ent.payload_state['ambu'] = {'helper436334': 1, 'list_count': 3,
                                     'pick_found': True}
        engine.tick(level, rand_fn=lambda: 39)
        self.assertEqual(ent.orders, [])


    def test_actuation_grab(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.behaviours = [('grab', 77, '', '', 0, '', 0)]
        # busy head: untouched
        ent.payload_state['grab'] = {'busy': 1}
        engine.tick(level)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.behaviours[0][1], 77)
        # state==0: order 0x11 + timer zeroed
        ent.payload_state['grab'] = {}
        engine.tick(level)
        self.assertEqual(ent.orders, [(0x11, 0, 0, None)])
        self.assertEqual(ent.behaviours[0][1], 0)
        # state + 415424 + stage3 search hit (busy_tail set: no tail 0x12)
        ent.orders = []
        ent.phases = []
        ent.behaviours = [('grab', 77, '', '', 0, '', 0)]
        ent.payload_state['grab'] = {'state': 1, 'check415424': 1, 'stage': 3,
                                     'search425f00': 9, 'busy_tail': 1}
        engine.tick(level)
        self.assertEqual(ent.orders, [(8, 0, 0, None)])
        self.assertEqual(ent.behaviours[0][1], 0)
        # state + no415424 + stage4: orders 6,0x12
        ent.orders = []
        ent.phases = []
        ent.behaviours = [('grab', 77, '', '', 0, '', 0)]
        ent.payload_state['grab'] = {'state': 1, 'check415424': 0, 'stage': 4,
                                     'busy_tail': 1}
        engine.tick(level)
        self.assertEqual(ent.orders, [(6, 0, 0, None), (0x12, 0, 0, None)])


    def test_actuation_lock(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.behaviours = [('lock', 44, '', '', 0, '', 0)]
        # out of range: nothing, timer kept
        engine.tick(level, rand_fn=lambda: 39)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.behaviours[0][1], 44)
        # in range + action: order 8, timer := rand%20
        ent.payload_state['lock'] = {'in_range': 1, 'action425f74': 1}
        engine.tick(level, rand_fn=lambda: 39)
        self.assertEqual(ent.orders, [(8, 0, 0, None)])
        self.assertEqual(ent.behaviours[0][1], 19)
        # in range, no action: no order, timer still reset
        ent.orders = []
        ent.phases = []
        ent.behaviours = [('lock', 44, '', '', 0, '', 0)]
        ent.payload_state['lock'] = {'in_range': 1, 'action425f74': 0}
        engine.tick(level, rand_fn=lambda: 39)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.behaviours[0][1], 19)


    def test_actuation_wand(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.behaviours = [('wand', 50, '', '', 0, '', 0)]
        # busy: nothing, countdown kept
        ent.payload_state['wand'] = {'busy': 1, 'countdown': 3}
        engine.tick(level, rand_fn=lambda: 7)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.payload_state['wand']['countdown'], 3)
        # found: order6 ecx=rand%m+1 (dx10->m5, rand7 -> 3), cd arms 15
        ent.payload_state['wand'] = {'countdown': 0, 'branch_found': True,
                                     'dx': 10, 'dy': 4}
        engine.tick(level, rand_fn=lambda: 7)
        self.assertEqual(ent.orders, [(6, 0, 3, None)])
        self.assertEqual(ent.payload_state['wand']['countdown'], 15)
        # both checks: order15 appended ecx15=10*val
        ent.orders = []
        ent.phases = []
        ent.payload_state['wand'] = {'countdown': 5, 'branch_found': True,
                                     'dx': 10, 'dy': 4, 'check41725c': 1,
                                     'check435e90': 1, 'val411690': 3}
        engine.tick(level, rand_fn=lambda: 7)
        self.assertEqual(ent.orders, [(6, 0, 3, None), (0xF, 0, 30, None)])
        # single check only: no order15 (both-checks pin)
        ent.orders = []
        ent.phases = []
        ent.payload_state['wand'] = {'countdown': 5, 'branch_found': True,
                                     'dx': 10, 'dy': 4, 'check41725c': 1,
                                     'check435e90': 0, 'val411690': 3}
        solo = engine.Level('x', [ent])
        engine.tick(solo, rand_fn=lambda: 7)
        self.assertEqual(ent.orders, [(6, 0, 3, None)])
        # busy+found: suppressed entirely (busy pin discriminates)
        ent.orders = []
        ent.phases = []
        ent.payload_state['wand'] = {'busy': 1, 'countdown': 3,
                                     'branch_found': True, 'dx': 10, 'dy': 4}
        engine.tick(solo, rand_fn=lambda: 7)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.payload_state['wand']['countdown'], 3)
        # sequential draws: rand10 first (%10), rand_for_mod second (raw)
        ent.orders = []
        ent.phases = []
        ent.payload_state['wand'] = {'countdown': 5, 'branch_found': True,
                                     'dx': 10, 'dy': 4}
        draws = iter([27, 13])
        engine.tick(solo, rand_fn=lambda: next(draws))
        self.assertEqual(ent.orders, [(6, 0, 4, None)])  # 13%5+1
        self.assertEqual(ent.payload_state['wand']['branch'], 1)


    def test_actuation_grow(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.behaviours = [('grow', 44, '', '', 0, '', 0)]
        # cocoon with counter: morph to Grub, timer re-armed rand%10
        ent.template = 5
        ent.payload_state['grow'] = {'counter76': 2}
        engine.tick(level, rand_fn=lambda: 17)
        self.assertEqual(ent.template, 6)
        self.assertEqual(ent.payload_state['grow']['counter76'], 1)
        self.assertEqual(ent.behaviours[0][1], 7)
        # cocoon exhausted: no morph, timer kept
        ent.template = 5
        ent.behaviours = [('grow', 44, '', '', 0, '', 0)]
        ent.payload_state['grow'] = {'counter76': 0}
        engine.tick(level, rand_fn=lambda: 17)
        self.assertEqual(ent.template, 5)
        self.assertEqual(ent.behaviours[0][1], 44)
        # grub morph via scorer: consumes 2 counter7a units
        ent.template = 6
        ent.behaviours = [('grow', 44, '', '', 0, '', 0)]
        ent.payload_state['grow'] = {'counter7a': 2, 'scorer_result': 8}
        engine.tick(level, rand_fn=lambda: 17)
        self.assertEqual(ent.template, 8)
        self.assertEqual(ent.payload_state['grow']['counter7a'], 0)


    def test_actuation_buld(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.behaviours = [('buld', 44, '', '', 0, '', 0)]
        # busy: untouched
        ent.payload_state['buld'] = {'busy': 1}
        engine.tick(level)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.behaviours[0][1], 44)
        # not eligible (kind6): timer reset 0, no orders
        ent.template = 6
        ent.payload_state['buld'] = {}
        engine.tick(level)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.behaviours[0][1], 0)
        # ineligible kind6 but pos3+site: still no order (eligibility discriminates)
        ent.payload_state['buld'] = {'pos_eq3': True, 'site_found': True}
        engine.tick(level)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.behaviours[0][1], 0)
        # eligible warrior, pos!=3: timer 0
        ent.template = 7
        ent.behaviours = [('buld', 44, '', '', 0, '', 0)]
        ent.payload_state['buld'] = {'pos_eq3': False}
        engine.tick(level)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.behaviours[0][1], 0)
        # eligible pos3 site found: order 0xe timer 0; not found: timer 80
        ent.behaviours = [('buld', 44, '', '', 0, '', 0)]
        ent.payload_state['buld'] = {'pos_eq3': True, 'site_found': True}
        engine.tick(level)
        self.assertEqual(ent.orders, [(0xE, 0, 0, None)])
        ent.orders = []
        ent.phases = []
        ent.behaviours = [('buld', 44, '', '', 0, '', 0)]
        ent.payload_state['buld'] = {'pos_eq3': True, 'site_found': False}
        engine.tick(level)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.behaviours[0][1], 80)


    def test_actuation_expl(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.behaviours = [('expl', 44, '', '', 0, '', 0)]
        # kind5 head: timer0, no orders
        ent.template = 5
        engine.tick(level, rand_fn=lambda: 0)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.behaviours[0][1], 0)
        # kind6 rand odd: timer0; rand even proceed+miss: timer kept
        ent.template = 6
        ent.behaviours = [('expl', 44, '', '', 0, '', 0)]
        engine.tick(level, rand_fn=lambda: 1)
        self.assertEqual(ent.behaviours[0][1], 0)
        ent.behaviours = [('expl', 44, '', '', 0, '', 0)]
        engine.tick(level, rand_fn=lambda: 0)
        self.assertEqual(ent.behaviours[0][1], 44)
        # kind7 proceed hit with checks: orders 6+15, timer rand%20
        ent.template = 7
        ent.behaviours = [('expl', 44, '', '', 0, '', 0)]
        ent.payload_state['expl'] = {'list_count': 2, 'pick_found': True,
                                     'check41725c': 1, 'check435e90': 1,
                                     'val411690': 3}
        engine.tick(level, rand_fn=lambda: 39)
        self.assertEqual(ent.orders, [(6, 0, 0, None), (0xF, 0, 48, None)])
        self.assertEqual(ent.behaviours[0][1], 19)


    def test_render_ascii(self):
        def ent(t, x, y):
            return engine.Entity(name='e', tag='', job='', template=t,
                                 room='', grid_x=x, grid_y=y, health=0)
        lv = engine.Level('x', [ent(7, 1, 1), ent(26, 4, 2), ent(11, 9, 9)],
                          title='Test', grid_w=5, grid_h=3,
                          room_ids=['RM01'])
        out = engine.render_ascii(lv)
        lines = out.split("\n")
        self.assertEqual(lines[0], "Test 5x3 entities=3 rooms=1")
        self.assertEqual(lines[1], ".....")
        self.assertEqual(lines[2], ".W...")
        self.assertEqual(lines[3], "....c")
        self.assertEqual(engine.entity_char(5), 'C')
        self.assertEqual(engine.entity_char(34), 'R')
        self.assertEqual(engine.entity_char(20), 'c')
        self.assertEqual(engine.entity_char(0), '?')
        # overwrite: later entity wins the cell
        lv2 = engine.Level('x', [ent(7, 1, 1), ent(11, 1, 1)],
                           title='T', grid_w=3, grid_h=3)
        self.assertEqual(engine.render_ascii(lv2).split("\n")[2], ".Q.")


    def test_sdl_spec(self):
        def ent(t, x, y):
            return engine.Entity(name='e', tag='', job='', template=t,
                                 room='', grid_x=x, grid_y=y, health=0)
        lv = engine.Level('x', [ent(7, 1, 1), ent(26, 4, 2), ent(34, 2, 2),
                                ent(5, 9, 9)],
                          title='T', grid_w=5, grid_h=3)
        spec = engine.sdl_spec(lv)
        lines = spec.strip().split("\n")
        # header: grid dims, scale, bg
        self.assertEqual(lines[0], "5 3 4 16 16 24")
        # in-bounds entities in order with class colours; (9,9) clipped
        self.assertEqual(lines[1:], ["1 1 255 64 64",
                                     "4 2 64 255 255",
                                     "2 2 160 160 160"])
        self.assertTrue(spec.endswith("\n"))
        self.assertEqual(engine.sdl_spec(lv, scale=2).split("\n")[0],
                         "5 3 2 16 16 24")
        self.assertEqual(engine.entity_color(11), (192, 0, 64))
        self.assertEqual(engine.entity_color(35), (160, 160, 160))
        self.assertEqual(engine.entity_color(20), (64, 255, 255))
        self.assertEqual(engine.entity_color(0), (255, 255, 255))


    def test_move_step_wiring(self):
        def fresh(order=6):
            saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
            level = engine.load_save(saves[0])
            ent = level.entities[0]
            ent.template = 7
            ent.orders, ent.phases = [], []
            engine.issue_order(ent, order, 0, 0, (10, 10), flags=1)
            return level, ent
        # A: head pathfind-fail (path20=0, check410a08=0) -> ax0 done
        level, ent = fresh()
        ent.payload_state['move'] = {'path20': 0, 'check410a08': 0}
        engine.advance_orders(level)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.move_step_ax, 0)
        # B: head proceeds -> tail e210 (1,F,F): ax1, step_ax0 stays;
        #    then step_ax seam 5 completes via order6_execute_done
        level, ent = fresh()
        ent.payload_state['move'] = {
            'path20': 1, 'unit_w4c': 1, 'struct_eq_pathfirst': True,
            'list30stat1_nonzero': True, 'struct_eq_2c_mid': True,
            'point_eq_dd93_ax': 0, 'e210_result': 2, 'check40e098_ax': 1,
            'step_ax': 0}
        engine.advance_orders(level)
        self.assertEqual(len(ent.orders), 1)
        self.assertEqual(ent.move_step_ax, 1)
        self.assertEqual(ent.payload_state['move']['tail'], (1, False, False))
        ent.payload_state['move']['step_ax'] = 5
        engine.advance_orders(level)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.step_ax, 5)
        # C: tail advance branch sets word6 internally -> done even
        #    with ax!=0 and step_ax==0
        level, ent = fresh(order=0x14)
        ent.payload_state['move'] = {
            'path20': 1, 'unit_w4c': 1, 'struct_eq_pathfirst': False,
            'path20_after_nonzero': False, 'step_ax': 0}
        engine.advance_orders(level)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.move_step_ax, 1)
        self.assertEqual(ent.payload_state['move']['tail'], (1, True, False))
        # D: legacy manual seams untouched when no "move" payload
        level, ent = fresh()
        ent.move_step_ax, ent.step_ax = 1, 0
        engine.advance_orders(level)
        self.assertEqual(len(ent.orders), 1)
        self.assertEqual(ent.move_step_ax, 1)
        self.assertNotIn('move', ent.payload_state)
        # E: dedc final gate (15th tail arg check40e3f4_ax): de25 with
        # unit78<=0 -> dedc(not-direct); esp8 from e314_out_nonzero,
        # struct_eq_2c_mid False -> flag_c iff check40e3f4_ax != 0.
        level, ent = fresh()
        ent.payload_state['move'] = {
            'path20': 1, 'unit_w4c': 1, 'struct_eq_pathfirst': True,
            'list30stat1_nonzero': False, 'unit78_val': 0,
            'check40e314_ax': 0, 'check40e3f4_ax': 1,
            'list30stat2b_nonzero': False, 'e314_out_nonzero': True}
        self.assertEqual(engine.compute_move_step(ent), (1, False))
        self.assertEqual(ent.move_step_ax, 1)
        self.assertEqual(ent.payload_state['move']['tail'], (1, False, False))
        ent.payload_state['move']['check40e3f4_ax'] = 0
        self.assertEqual(engine.compute_move_step(ent), (0, False))


    def test_tick_specs(self):
        ent = engine.Entity(name='e', tag='', job='', template=5, room='',
                            grid_x=3, grid_y=3, health=0,
                            behaviours=[('grow', 44, '', '', 0, '', 0)])
        ent.payload_state['grow'] = {'counter76': 1}
        lv = engine.Level('x', [ent], title='T', grid_w=10, grid_h=10)
        spec0 = engine.sdl_spec(lv)
        self.assertEqual(spec0.strip().split("\n")[1], "3 3 255 128 0")
        frames = engine.tick_specs(lv, 2, rand_fn=lambda: 17)
        self.assertEqual(len(frames), 2)
        self.assertEqual(lv.tick_count, 2)
        # tick 1: cocoon morphs to grub -> colour follows template
        self.assertEqual(frames[0].strip().split("\n")[1], "3 3 205 205 64")
        self.assertNotEqual(frames[0], spec0)
        # tick 2: grub with counter7a=0 does not morph further
        self.assertEqual(frames[1], frames[0])


    def test_pixel_to_grid(self):
        self.assertEqual(engine.pixel_to_grid(26, 14), (6, 3))
        self.assertEqual(engine.pixel_to_grid(0, 0), (0, 0))
        self.assertEqual(engine.pixel_to_grid(27, 15), (6, 3))
        self.assertEqual(engine.pixel_to_grid(28, 16), (7, 4))
        self.assertEqual(engine.pixel_to_grid(-1, 5), (-1, 1))
        self.assertEqual(engine.pixel_to_grid(26, 14, scale=2), (13, 7))
        with self.assertRaises(ValueError):
            engine.pixel_to_grid(1, 1, scale=0)


    def test_click_at_pixel(self):
        def mk(t, x, y, name):
            return engine.Entity(name=name, tag='', job='', template=t,
                                 room='', grid_x=x, grid_y=y, health=0)
        decoy = mk(8, 6, 3, 'decoy')   # earlier at the target cell
        ent = mk(26, 2, 2, 'me')
        tgt = mk(7, 6, 3, 'tgt')       # last at cell -> picked (idx 2)
        lv = engine.Level('x', [decoy, ent, tgt], title='T',
                          grid_w=20, grid_h=20)

        def reset():
            ent.orders, ent.phases = [], []

        # mode 2 (defaults): order 9 queued, pb=0; pixel (26,14) -> (6,3).
        # res is click_issue's issue_order tuple (inserted, cleared,
        # wake, point_copied) == (1, True, True, False) on empty queue.
        reset()
        idx, res = engine.click_at_pixel(lv, ent, 26, 14, mode=2)
        self.assertEqual(idx, 2)
        self.assertEqual(res, (1, True, True, False))
        self.assertEqual(ent.orders, [(9, 0, 0, None)])
        # same-cell margin pixel (27,15) still picks the same target
        reset()
        idx, res = engine.click_at_pixel(lv, ent, 27, 15, mode=2)
        self.assertEqual((idx, res), (2, (1, True, True, False)))
        self.assertEqual(ent.orders, [(9, 0, 0, None)])
        # mode 1 defaults (d6=0): order 2, pb = target120 stand-in idx+1=3
        reset()
        idx, res = engine.click_at_pixel(lv, ent, 26, 14, mode=1)
        self.assertEqual(idx, 2)
        self.assertEqual(ent.orders, [(2, 3, 0, None)])
        # mode 1 armed chain: computed grid sqdist 17 < 49 -> order 1;
        # dist40f850 override 49 -> order 3
        reset()
        idx, res = engine.click_at_pixel(lv, ent, 26, 14, mode=1, d6=1,
                                         check41d010_ax=1, check41cc20_ax=1)
        self.assertEqual(ent.orders, [(1, 3, 0, None)])
        reset()
        idx, res = engine.click_at_pixel(lv, ent, 26, 14, mode=1, d6=1,
                                         check41d010_ax=1, check41cc20_ax=1,
                                         dist40f850=49)
        self.assertEqual(ent.orders, [(3, 3, 0, None)])
        # mode 3 defaults: picked but issuer declines (dist2 17 >= 9)
        reset()
        idx, res = engine.click_at_pixel(lv, ent, 26, 14, mode=3)
        self.assertEqual((idx, res), (2, None))
        self.assertEqual(ent.orders, [])
        # miss: no entity at cell (0,0); self cell: no OTHER entity
        self.assertEqual(engine.click_at_pixel(lv, ent, 0, 0, mode=2),
                         (None, None))
        self.assertEqual(engine.click_at_pixel(lv, ent, 9, 9, mode=2),
                         (None, None))


    def test_sprite_dump_and_frame(self):
        # synthetic dump: header + verbatim RGBA bytes; shape validated
        rows = [bytes([1, 2, 3, 255, 4, 5, 6, 0])]
        dump = engine.sprite_dump_bytes(2, 1, rows)
        self.assertEqual(dump, b"2 1\n" + bytes([1, 2, 3, 255, 4, 5, 6, 0]))
        with self.assertRaises(ValueError):
            engine.sprite_dump_bytes(2, 1, [bytes([1, 2, 3])])
        with self.assertRaises(ValueError):
            engine.sprite_dump_bytes(2, 2, rows)
        # real shipped frame: sseq 80 in Stdres (18x30, frame 0)
        stdres = ROOT / "Stdres.res"
        w, h, srows = engine.sprite_frame_rgba(stdres, 80)
        self.assertEqual((w, h), (18, 30))
        self.assertEqual(len(srows), 30)
        self.assertTrue(all(len(r) == 18 * 4 for r in srows))
        self.assertEqual(srows[0][3], 0)                    # (0,0) transparent
        self.assertEqual(tuple(srows[0][5 * 4:5 * 4 + 3]), (110, 86, 99))


    def test_sprite_placements(self):
        maplv = engine.load_level(ROOT / "Map1.res")
        scen = engine.load_level(ROOT / "Scen01.res")
        level = engine.Level(source="Map1+Scen01", entities=scen.entities,
                             title=maplv.title, grid_w=maplv.grid_w,
                             grid_h=maplv.grid_h, room_ids=maplv.room_ids)
        placements = engine.sprite_placements(level, ROOT / "Stdres.res")
        self.assertEqual(len(placements), len(scen.entities))
        # first spawn Dexter tmpl35 grid(130,71): sseq1280 60x45 anchor(16,38)
        dst_x, dst_y, sid, dump = placements[0]
        self.assertEqual((dst_x, dst_y), (130 * 16 - 16, 71 * 8 - 38))
        self.assertEqual(sid, 1280)
        self.assertTrue(dump.startswith(b"60 45\n"))
        self.assertEqual(len(dump), len(b"60 45\n") + 60 * 45 * 4)
        # entities[2]/[3] share tmpl21 -> same sseq + cached dump bytes
        self.assertEqual(placements[2][2], placements[3][2])
        self.assertEqual(placements[2][3], placements[3][3])
        # every dst inside native map pixel bounds (2752x1472)
        for x, y, _sid, _dump in placements:
            self.assertTrue(0 <= x < 2752 and 0 <= y < 1472)
        # corrupt-shape decode (dump validation fails) skips the
        # entity instead of aborting all placements (slice-168 R1)
        import unittest.mock as mock
        one = engine.Level('x', [scen.entities[0]])
        w, h, rows = engine.sprite_frame_rgba(ROOT / "Stdres.res", 1280)
        with mock.patch.object(engine, "_decode_sseq_frame",
                               return_value=(w + 10, h, rows)):
            self.assertEqual(
                engine.sprite_placements(one, ROOT / "Stdres.res"), [])


    def test_animation_frames(self):
        stdres = ROOT / "Stdres.res"
        w0, h0, rows0 = engine.sprite_frame_rgba(stdres, 1280)
        w1, h1, rows1 = engine.sprite_frame_rgba(stdres, 1280, frame_pos=1)
        self.assertEqual((w0, h0), (w1, h1))
        self.assertNotEqual(rows0, rows1)
        # 14 frame events on sseq1280: pos wraps modulo count
        self.assertEqual(
            engine.sprite_frame_rgba(stdres, 1280, frame_pos=14)[2], rows0)
        # frame-index table + guards
        self.assertEqual(engine.animation_frame_index(100, 0, 3), 0)
        self.assertEqual(engine.animation_frame_index(100, 99, 3), 0)
        self.assertEqual(engine.animation_frame_index(100, 100, 3), 1)
        self.assertEqual(engine.animation_frame_index(100, 299, 3), 2)
        self.assertEqual(engine.animation_frame_index(100, 300, 3), 0)
        self.assertEqual(engine.animation_frame_index(50, 140, 14), 2)
        for args in ((100, 0, 0), (0, 0, 3), (100, -1, 3)):
            with self.assertRaises(ValueError):
                engine.animation_frame_index(*args)
        # animation placements over the merged Map1+Scen01 level
        maplv = engine.load_level(ROOT / "Map1.res")
        scen = engine.load_level(ROOT / "Scen01.res")
        level = engine.Level(source="x", entities=scen.entities,
                             grid_w=maplv.grid_w, grid_h=maplv.grid_h)
        anim = engine.sprite_animation_placements(level, stdres)
        self.assertEqual(len(anim), 26)
        dst_x, dst_y, sid, delay_ms, dumps = anim[0]
        self.assertEqual((dst_x, dst_y, sid, delay_ms), (2064, 530, 1280, 50))
        self.assertEqual(len(dumps), 14)
        self.assertNotEqual(dumps[0], dumps[1])
        # frame 0 dump matches the single-frame placement dump
        single = engine.sprite_placements(level, stdres)
        self.assertEqual(dumps[0], single[0][3])


    def test_animation_driver(self):
        # pure selector + clock
        entry = (10, 20, 1280, 100, [b'a', b'b', b'c'])
        self.assertEqual(engine.select_animation_frame(entry, 0), (0, b'a'))
        self.assertEqual(engine.select_animation_frame(entry, 99), (0, b'a'))
        self.assertEqual(engine.select_animation_frame(entry, 100), (1, b'b'))
        self.assertEqual(engine.select_animation_frame(entry, 300), (0, b'a'))
        with self.assertRaises(ValueError):
            engine.select_animation_frame(entry, -1)
        self.assertEqual(engine.animation_elapsed_ms(3, 50), 150)
        self.assertEqual(engine.animation_elapsed_ms(0, 50), 0)
        with self.assertRaises(ValueError):
            engine.animation_elapsed_ms(-1, 50)
        with self.assertRaises(ValueError):
            engine.animation_elapsed_ms(1, 0)
        # driver over the merged Map1+Scen01 level (no behaviours,
        # templates stable): ms_per_tick=50 == Dexter's delay
        maplv = engine.load_level(ROOT / "Map1.res")
        scen = engine.load_level(ROOT / "Scen01.res")
        level = engine.Level(source="x", entities=scen.entities,
                             grid_w=maplv.grid_w, grid_h=maplv.grid_h)
        anim = engine.sprite_animation_placements(level, ROOT / "Stdres.res")
        snaps = engine.tick_animation_frames(level, ROOT / "Stdres.res",
                                             ticks=2, ms_per_tick=50)
        self.assertEqual([s[0] for s in snaps], [50, 100])
        self.assertEqual(level.tick_count, 2)
        dst_x, dst_y, sid, dump0 = snaps[0][1][0]
        self.assertEqual((dst_x, dst_y, sid), (2064, 530, 1280))
        self.assertEqual(dump0, anim[0][4][1])    # elapsed50/50 -> idx1
        self.assertEqual(snaps[1][1][0][3], anim[0][4][2])  # idx2
        with self.assertRaises(ValueError):
            engine.tick_animation_frames(level, ROOT / "Stdres.res",
                                         ticks=-1, ms_per_tick=50)
        with self.assertRaises(ValueError):
            engine.tick_animation_frames(level, ROOT / "Stdres.res",
                                         ticks=1, ms_per_tick=0)


    def test_floor_dump(self):
        dump = engine.floor_dump_bytes(ROOT / "Map1.res")
        header = b"2752 1472\n"
        self.assertTrue(dump.startswith(header))
        self.assertEqual(len(dump), len(header) + 2752 * 1472 * 4)
        body = dump[len(header):]

        def px(x, y):
            i = (y * 2752 + x) * 4
            return tuple(body[i:i + 4])

        self.assertEqual(px(0, 0), (93, 48, 37, 255))
        self.assertEqual(px(5, 5), (82, 57, 24, 255))
        self.assertEqual(px(10, 10), (82, 57, 24, 255))


    def test_actuation_spin_nest(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        # spin gate FUN_40f2c0 != 0: nothing issued, timer kept
        ent.behaviours = [('spin', 44, '', '', 0, '', 0)]
        ent.payload_state['spin'] = {'check40f2c0': 1}
        engine.tick(level)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.behaviours[0][1], 44)
        # spin pass: order 13, timer0, g38 net 0, reset seam recorded
        ent.behaviours = [('spin', 44, '', '', 0, '', 0)]
        ent.payload_state['spin'] = {'cmp4175bc': 0, 'g04': 10,
                                     'g50': 0, 'g08': 10}
        engine.tick(level)
        self.assertEqual(ent.orders, [(13, 0, 0, None)])
        self.assertEqual(ent.behaviours[0][1], 0)
        self.assertEqual(ent.payload_state['spin']['g38'], 0)
        self.assertTrue(ent.payload_state['spin']['spin_reset'])
        # nest pass: order 13, payload4 stored, timer0
        ent.orders, ent.phases = [], []
        ent.behaviours = [('nest', 44, '', '', 0, '', 0)]
        ent.payload_state['nest'] = {'cmp4175bc': 0, 'g04': 10, 'g50': 0,
                                     'g08': 10, 'check41672c': 777}
        engine.tick(level)
        self.assertEqual(ent.orders, [(13, 0, 0, None)])
        self.assertEqual(ent.behaviours[0][1], 0)
        self.assertEqual(ent.payload_state['nest']['payload4'], 777)
        # nest gates fail: no order, payload4 still stored, timer0
        ent.orders, ent.phases = [], []
        ent.behaviours = [('nest', 44, '', '', 0, '', 0)]
        ent.payload_state['nest'] = {'cmp4175bc': 10, 'g04': 10,
                                     'check41672c': 5}
        engine.tick(level)
        self.assertEqual(ent.orders, [])
        self.assertEqual(ent.payload_state['nest']['payload4'], 5)
        self.assertEqual(ent.behaviours[0][1], 0)

    def test_spin_nest_fn_b_and_init(self):
        self.assertEqual(engine.init_timer('spin', 130), 10)
        self.assertEqual(engine.init_timer('nest', 200), 40)
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.template = 11
        ent.behaviours = [('spin', 44, '', '', 0, '', 0),
                          ('nest', 10, '', '', 0, '', 0)]
        ent.payload_state['spin'] = {'check415380': 1, 'check416b98': 0,
                                     'word4': 0, 'g38': 1000,
                                     'cmp4175bc': 0, 'g04': 10,
                                     'g50': 0, 'g08': 10}
        ent.payload_state['nest'] = {'payload4': 0}
        engine.run_fn_b(level, rand_fn=lambda: 0)
        timers = {r[0]: r[1] for r in ent.behaviours}
        self.assertEqual(timers['spin'], 117)   # pin115 + 2
        self.assertEqual(timers['nest'], 11)    # queen +1
        self.assertTrue(ent.payload_state['spin']['hunt_fired'])
        self.assertEqual(ent.payload_state['spin']['word4'], 1)
        # spin early-out FUN_415380==0 -> timer0; non-queen nest -> 0
        ent.behaviours = [('spin', 44, '', '', 0, '', 0),
                          ('nest', 33, '', '', 0, '', 0)]
        ent.template = 7
        ent.payload_state['spin'] = {'check415380': 0}
        ent.payload_state['nest'] = {'payload4': 0}
        engine.run_fn_b(level, rand_fn=lambda: 0)
        timers = {r[0]: r[1] for r in ent.behaviours}
        self.assertEqual(timers['spin'], 0)
        self.assertEqual(timers['nest'], 0)


    def test_pick_at_cell(self):
        def mk(t, x, y, name):
            return engine.Entity(name=name, tag='', job='', template=t,
                                 room='', grid_x=x, grid_y=y, health=0)
        decoy = mk(8, 6, 3, 'decoy')
        tgt = mk(7, 6, 3, 'tgt')
        me = mk(26, 2, 2, 'me')
        lv = engine.Level('x', [decoy, tgt, me], title='T',
                          grid_w=20, grid_h=20)
        # tie at dist 0: scan keeps FIRST candidate
        self.assertEqual(engine.pick_at_cell(lv, 6, 3), (0, 0))
        # dist seam: decoy farther -> tgt wins
        decoy.payload_state['pick'] = {'dist417b38': 5}
        self.assertEqual(engine.pick_at_cell(lv, 6, 3), (0, 1))
        # eligibility seam: decoy e2!=0 -> skipped even at dist 0
        decoy.payload_state['pick'] = {'dist417b38': 0, 'e2': 1}
        self.assertEqual(engine.pick_at_cell(lv, 6, 3), (0, 1))
        # branch2 dx gate: decoy e6=0 with mask45=0 -> skipped;
        # mask45!=0 -> eligible again (first wins the tie)
        decoy.payload_state['pick'] = {'e6': 0}
        self.assertEqual(engine.pick_at_cell(lv, 6, 3), (0, 1))
        self.assertEqual(
            engine.pick_at_cell(lv, 6, 3, mask45_word=1), (0, 0))
        # empty cell and exclusion (decoy eligible again: exclusion
        # is the only thing keeping tgt the winner)
        self.assertEqual(engine.pick_at_cell(lv, 0, 0), (0x7FFFFFFF, None))
        decoy.payload_state['pick'] = {}
        self.assertEqual(engine.pick_at_cell(lv, 6, 3), (0, 0))
        self.assertEqual(engine.pick_at_cell(lv, 6, 3, exclude=decoy),
                         (0, 1))

    def test_ui_click_at_pixel(self):
        def mk(t, x, y, name):
            return engine.Entity(name=name, tag='', job='', template=t,
                                 room='', grid_x=x, grid_y=y, health=0)
        decoy = mk(8, 6, 3, 'decoy')
        tgt = mk(7, 6, 3, 'tgt')
        me = mk(26, 2, 2, 'me')
        lv = engine.Level('x', [decoy, tgt, me], title='T',
                          grid_w=20, grid_h=20)
        # mode0 shortcut mask 0xffbf: pick resolves, handler call428168
        res = engine.ui_click_at_pixel(lv, me, 26, 14, flags=1, mode=0)
        self.assertEqual(res, ('call428168', 1, 4, 0))
        # flags&1==0 -> handler 'none' (ecx still computed: flags&0xc=0 -> 4)
        res = engine.ui_click_at_pixel(lv, me, 26, 14, flags=0, mode=0)
        self.assertEqual(res, ('none', None, 4, 0))
        # mode1 mask=1: default preds False -> pick fails -> sound 0x16
        res = engine.ui_click_at_pixel(lv, me, 26, 14, flags=1, mode=1)
        self.assertEqual(res, ('sound', 0x16, 4, 0))
        # mode1 with pred_b+pred_a seams -> accept -> call428168
        res = engine.ui_click_at_pixel(
            lv, me, 26, 14, flags=1, mode=1,
            resolve_seams={'pred_b': True, 'pred_a': True})
        self.assertEqual(res, ('call428168', 1, 4, 0))
        # empty cell: no pick -> sound, target None
        res = engine.ui_click_at_pixel(lv, me, 0, 0, flags=1, mode=0)
        self.assertEqual(res, ('sound', 0x16, 4, None))
        # own cell: self excluded by default -> no pick
        res = engine.ui_click_at_pixel(lv, me, 9, 9, flags=1, mode=0)
        self.assertEqual(res, ('sound', 0x16, 4, None))
        # resolve_pick mode guard
        with self.assertRaises(ValueError):
            engine.resolve_pick(4, 0, True)


    def test_sdl_event_lines(self):
        self.assertEqual(engine.parse_sdl_event_line("event mouse 26 14 1"),
                         ("mouse", 26, 14, 1))
        self.assertEqual(engine.parse_sdl_event_line("event key 13"),
                         ("key", 13))
        self.assertIsNone(engine.parse_sdl_event_line("frame 1/2 presented 4x4"))
        self.assertIsNone(engine.parse_sdl_event_line("event mouse 26 x 1"))
        self.assertIsNone(engine.parse_sdl_event_line("event mouse 26 14"))
        self.assertIsNone(engine.parse_sdl_event_line(""))
        # routing: left press clicks through the UI chain
        def mk(t, x, y, name):
            return engine.Entity(name=name, tag='', job='', template=t,
                                 room='', grid_x=x, grid_y=y, health=0)
        decoy = mk(8, 6, 3, 'decoy')
        tgt = mk(7, 6, 3, 'tgt')
        me = mk(26, 2, 2, 'me')
        lv = engine.Level('x', [decoy, tgt, me], title='T',
                          grid_w=20, grid_h=20)
        self.assertEqual(
            engine.handle_sdl_event(lv, me, "event mouse 26 14 1"),
            ('call428168', 1, 4, 0))
        # right button ignored, key reported, garbage None
        self.assertEqual(
            engine.handle_sdl_event(lv, me, "event mouse 26 14 3"),
            ("ignored", 3))
        self.assertEqual(
            engine.handle_sdl_event(lv, me, "event key 13"), ("key", 13))
        self.assertIsNone(engine.handle_sdl_event(lv, me, "frame 1/1 presented"))


    def test_apply_ui_order(self):
        def mk(t, x, y, name):
            return engine.Entity(name=name, tag='', job='', template=t,
                                 room='', grid_x=x, grid_y=y, health=0)
        me = mk(26, 2, 2, 'me')
        lv = engine.Level('x', [me], title='T', grid_w=20, grid_h=20)
        base_kw = dict(resolve_seams={'lookup_nonzero': True})
        # order8 path (mode0 f120!=0, edi!=0, FUN_425720!=0), default
        # apply_order=False: reported only, nothing queued
        res = engine.handle_sdl_event(
            lv, me, "event mouse 0 0 1", flags=1, mode=0,
            f120=7, edi=1, c425720_ax=1, **base_kw)
        self.assertEqual(res, ('order', 8, 4, None))
        self.assertEqual(me.orders, [])
        # apply_order=True: issued with flags=ecx(4) -> clear+wake tuple
        res = engine.handle_sdl_event(
            lv, me, "event mouse 0 0 1", flags=1, mode=0, apply_order=True,
            f120=7, edi=1, c425720_ax=1, **base_kw)
        self.assertEqual(res, ('order', 8, 4, None, (1, True, True, False)))
        self.assertEqual(me.orders, [(8, 0, 0, None)])
        # order5 path (f11c!=0, FUN_41f348!=0, edi!=0, FUN_415430!=0)
        me.orders, me.phases = [], []
        res = engine.handle_sdl_event(
            lv, me, "event mouse 0 0 1", flags=1, mode=0, apply_order=True,
            f11c=1, edi=1, c41f348_ax=1, c415430_ax=1, **base_kw)
        self.assertEqual(res[:3], ('order', 5, 4))
        self.assertEqual(me.orders, [(5, 0, 0, None)])
        # ecx=1 variant (flags&0xc): issued with flags=1 (APPEND —
        # pre-queued order survives; flags=4 would clear it, and the
        # issued tuple reports cleared=False)
        me.orders = [(9, 0, 0, None)]
        me.phases = [[0, 0]]
        res = engine.handle_sdl_event(
            lv, me, "event mouse 0 0 1", flags=0xD, mode=0, apply_order=True,
            f120=7, edi=1, c425720_ax=1, **base_kw)
        self.assertEqual(res, ('order', 8, 1, None, (1, False, False, False)))
        self.assertEqual(me.orders, [(9, 0, 0, None), (8, 0, 0, None)])
        # non-order action: apply_order yields issued=None, queue intact
        decoy = mk(8, 6, 3, 'decoy')
        lv.entities.append(decoy)
        me.orders, me.phases = [], []
        res = engine.handle_sdl_event(lv, me, "event mouse 26 14 1",
                                      flags=1, mode=0, apply_order=True)
        self.assertEqual(res, ('call428168', 2, 4, 1, None))
        self.assertEqual(me.orders, [])
        # direct helper: non-order res -> None, no issuance
        self.assertIsNone(engine.apply_ui_order(me, ('sound', 0x16, 4, None)))
        self.assertEqual(me.orders, [])


    def test_step_along_path(self):
        ent = engine.Entity(name='e', tag='', job='', template=7, room='',
                            grid_x=2, grid_y=2, health=0)
        self.assertFalse(engine.step_along_path(ent))
        self.assertEqual((ent.grid_x, ent.grid_y), (2, 2))
        ent.payload_state['move'] = {'path': [(3, 2), (4, 2), (4, 3)]}
        self.assertTrue(engine.step_along_path(ent))
        self.assertEqual((ent.grid_x, ent.grid_y), (3, 2))
        self.assertTrue(engine.step_along_path(ent))
        self.assertEqual((ent.grid_x, ent.grid_y), (4, 2))
        self.assertTrue(engine.step_along_path(ent))
        self.assertEqual((ent.grid_x, ent.grid_y), (4, 3))
        self.assertFalse(engine.step_along_path(ent))
        self.assertEqual(ent.payload_state['move']['step_count'], 3)
        # malformed head: ValueError, list intact, position kept
        ent.payload_state['move']['path'] = [(5,), (1, 1)]
        with self.assertRaises(ValueError):
            engine.step_along_path(ent)
        self.assertEqual(ent.payload_state['move']['path'], [(5,), (1, 1)])
        self.assertEqual((ent.grid_x, ent.grid_y), (4, 3))

    def test_advance_steps_along_path(self):
        saves = sorted(set(ROOT.glob("save*.res")) | set(ROOT.glob("SAVE*.RES")))
        level = engine.load_save(saves[0])
        ent = level.entities[0]
        ent.template = 7
        ent.grid_x, ent.grid_y = 2, 2
        ent.orders, ent.phases = [], []
        engine.issue_order(ent, 6, 0, 0, (4, 2), flags=1)
        # tail-e210 seams (ax=1) + two-node path + step_ax gate
        ent.payload_state['move'] = {
            'path20': 1, 'unit_w4c': 1, 'struct_eq_pathfirst': True,
            'list30stat1_nonzero': True, 'struct_eq_2c_mid': True,
            'point_eq_dd93_ax': 0, 'e210_result': 2, 'check40e098_ax': 1,
            'step_ax': 0, 'path': [(3, 2), (4, 2)]}
        engine.advance_orders(level)
        self.assertEqual((ent.grid_x, ent.grid_y), (3, 2))
        self.assertEqual(len(ent.orders), 1)   # step_ax=0: still executing
        ent.payload_state['move']['step_ax'] = 5
        engine.advance_orders(level)
        self.assertEqual((ent.grid_x, ent.grid_y), (4, 2))
        self.assertEqual(ent.orders, [])       # done: popped same call
        self.assertEqual(ent.payload_state['move']['step_count'], 2)
        # ax==0 head-fail path: completes WITHOUT stepping
        ent.grid_x, ent.grid_y = 2, 2
        ent.orders, ent.phases = [], []
        engine.issue_order(ent, 6, 0, 0, (9, 9), flags=1)
        ent.payload_state['move'] = {'path20': 0, 'check410a08': 0,
                                     'path': [(9, 9)]}
        engine.advance_orders(level)
        self.assertEqual(ent.orders, [])
        self.assertEqual((ent.grid_x, ent.grid_y), (2, 2))
        self.assertEqual(ent.payload_state['move']['path'], [(9, 9)])


    def test_find_path(self):
        room = engine.assets.Room(room_id='RM01', name='',
                           points=[(0, 0), (64, 0), (64, 64), (0, 64)])
        lv = engine.Level('x', [], title='T', grid_w=10, grid_h=10,
                          rooms=[room])
        self.assertTrue(engine.cell_walkable(lv, 0, 0))
        self.assertTrue(engine.cell_walkable(lv, 3, 3))
        self.assertFalse(engine.cell_walkable(lv, 9, 9))
        self.assertFalse(engine.cell_walkable(lv, -1, 0))
        # straight line: unique shortest path, start excluded
        self.assertEqual(engine.find_path(lv, (0, 0), (3, 0)),
                         [(1, 0), (2, 0), (3, 0)])
        # diagonal target: Manhattan-length adjacent chain
        path = engine.find_path(lv, (0, 0), (3, 3))
        self.assertEqual(len(path), 6)
        self.assertEqual(path[-1], (3, 3))
        prev = (0, 0)
        for node in path:
            self.assertEqual(abs(node[0] - prev[0]) +
                             abs(node[1] - prev[1]), 1)
            self.assertTrue(engine.cell_walkable(lv, *node))
            prev = node
        self.assertEqual(engine.find_path(lv, (1, 1), (1, 1)), [])
        self.assertIsNone(engine.find_path(lv, (0, 0), (9, 9)))
        self.assertIsNone(engine.find_path(lv, (9, 9), (0, 0)))
        # separated rooms: gap cell unwalkable -> no path
        room2 = engine.assets.Room(room_id='RM02', name='',
                            points=[(80, 0), (144, 0), (144, 64), (80, 64)])
        lv.rooms.append(room2)
        self.assertTrue(engine.cell_walkable(lv, 6, 0))
        self.assertIsNone(engine.find_path(lv, (0, 0), (6, 0)))
        # plan_move stores/consumes seam lists, failure preserves
        ent = engine.Entity(name='e', tag='', job='', template=7, room='',
                            grid_x=0, grid_y=0, health=0)
        self.assertTrue(engine.plan_move(lv, ent, (3, 0)))
        self.assertEqual(ent.payload_state['move']['path'],
                         [(1, 0), (2, 0), (3, 0)])
        self.assertFalse(engine.plan_move(lv, ent, (9, 9)))
        self.assertEqual(ent.payload_state['move']['path'],
                         [(1, 0), (2, 0), (3, 0)])

    def test_real_path_walk(self):
        maplv = engine.load_level(ROOT / "Map1.res")
        self.assertEqual(len(maplv.rooms), len(maplv.room_ids))
        self.assertEqual(len(maplv.rooms), 38)
        scen = engine.load_level(ROOT / "Scen01.res")
        level = engine.Level(source="x", entities=scen.entities,
                             title=maplv.title, grid_w=maplv.grid_w,
                             grid_h=maplv.grid_h, rooms=maplv.rooms)
        dexter = scen.entities[0]
        self.assertEqual((dexter.grid_x, dexter.grid_y), (130, 71))
        goal = (124, 69)
        path = engine.find_path(level, (130, 71), goal)
        self.assertIsNotNone(path)
        self.assertGreaterEqual(len(path), 8)  # >= Manhattan 6+2
        prev = (130, 71)
        for node in path:
            self.assertEqual(abs(node[0] - prev[0]) +
                             abs(node[1] - prev[1]), 1)
            self.assertTrue(engine.cell_walkable(level, *node))
            prev = node
        self.assertEqual(path[-1], goal)
        # plan + order6 walk: one node per advance, arrival completes
        self.assertTrue(engine.plan_move(level, dexter, goal))
        dexter.orders, dexter.phases = [], []
        engine.issue_order(dexter, 6, 0, 0, goal, flags=1)
        dexter.payload_state['move'].update({
            'path20': 1, 'unit_w4c': 1, 'struct_eq_pathfirst': True,
            'list30stat1_nonzero': True, 'struct_eq_2c_mid': True,
            'point_eq_dd93_ax': 0, 'e210_result': 2, 'check40e098_ax': 1,
            'step_ax': 0})
        for i in range(len(path)):
            if i == len(path) - 1:
                dexter.payload_state['move']['step_ax'] = 1
            engine.advance_orders(level)
        self.assertEqual((dexter.grid_x, dexter.grid_y), goal)
        self.assertEqual(dexter.orders, [])

    def test_sg_writer_roundtrip_pinned(self):
        # Phase 4 S2 durable gauntlet: move recipe -> pinned presets
        # on all 26 -> deepcopy snapshot -> BLK0 writer bytes ->
        # disturb live -> fresh load_save pinned equality + alias
        # isolation. Mutant discrimination lives in
        # tools/phase4_roundtrip.py (probe).
        import copy, tempfile
        import blk0, sg_writer
        maplv = engine.load_level(ROOT / "Map1.res")
        scen = engine.load_level(ROOT / "Scen01.res")
        level = engine.Level(source="x", entities=scen.entities,
                             title=maplv.title, grid_w=maplv.grid_w,
                             grid_h=maplv.grid_h, rooms=maplv.rooms)
        dexter = scen.entities[0]
        goal = (124, 69)
        path = engine.find_path(level, (130, 71), goal)
        self.assertTrue(engine.plan_move(level, dexter, goal))
        dexter.orders, dexter.phases = [], []
        engine.issue_order(dexter, 6, 0, 0, goal, flags=1)
        dexter.payload_state['move'].update({
            'path20': 1, 'unit_w4c': 1, 'struct_eq_pathfirst': True,
            'list30stat1_nonzero': True, 'struct_eq_2c_mid': True,
            'point_eq_dd93_ax': 0, 'e210_result': 2, 'check40e098_ax': 1,
            'step_ax': 0})
        for i in range(len(path)):
            if i == len(path) - 1:
                dexter.payload_state['move']['step_ax'] = 1
            engine.advance_orders(level)
        self.assertEqual((dexter.grid_x, dexter.grid_y), goal)
        pin = ('name', 'tag', 'job', 'template', 'room', 'grid_x',
               'grid_y', 'health', 'role', 'behaviours')
        def snap(ents):
            return [{k: getattr(e, k) for k in pin} for e in ents]
        for i, e in enumerate(level.entities):
            e.health = e.role = 1000 + i
            e.job = 'JOB0' + 'x' * 28 if i == 0 else f'Job{i}'
            e.behaviours = [
                (f'{i * 3 + s:04d}',
                 -123456 if i * 3 + s == 0 else 100000 + (i * 3 + s) * 7919,
                 f'T{i * 3 + s}', f'{i * 3 + s:04d}',
                 70000 + (i * 3 + s) * 131, f'{i * 3 + s:04d}',
                 (37 * (i * 3 + s) + 200) % 256) for s in range(3)]
        self.assertEqual(len(level.entities), 26)
        snapshot = copy.deepcopy(level)
        exp = snap(snapshot.entities)
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / 'rt.res'
            sg_writer.write_save(level.entities, f)
            self.assertEqual(blk0.verify(f), [])
            blk, _ = blk0.parse_file(f, verify_crc=True)
            self.assertTrue(all(e.field_a == 0 for e in blk.entries
                                if e.type not in blk0.SPECIAL))
            for e in level.entities:
                e.health = 7; e.job = 'gone'; e.behaviours.append(
                    ('zzzz', 1, 'T', 'AAAA', 1, 'AAAA', 1))
                e.behaviours.clear()
            self.assertEqual(snap(snapshot.entities), exp)
            loaded = engine.load_save(f)
            self.assertEqual(snap(loaded.entities), exp)
            self.assertEqual((loaded.entities[0].grid_x,
                              loaded.entities[0].grid_y), goal)
            self.assertTrue(all(g is not lv for g, lv in zip(
                loaded.entities, level.entities)))
            self.assertTrue(all(g.behaviours is not lv.behaviours
                for g, lv in zip(loaded.entities, level.entities)))
            loaded.entities[0].behaviours.append(
                ('zzzz', 9, 'T', 'AAAA', 9, 'AAAA', 9))
            self.assertEqual(snap(engine.load_save(f).entities), exp)


    def test_session_spec(self):
        import tempfile
        maplv = engine.load_level(ROOT / "Map1.res")
        scen = engine.load_level(ROOT / "Scen01.res")
        level = engine.Level(source="x", entities=scen.entities,
                             title=maplv.title, grid_w=maplv.grid_w,
                             grid_h=maplv.grid_h, rooms=maplv.rooms)
        anim = engine.sprite_animation_placements(level, ROOT / "Stdres.res")
        with tempfile.TemporaryDirectory() as td:
            spec = engine.session_spec(level, ROOT / "Stdres.res",
                                       Path(td) / "floor.rgba", td, 50)
            lines = spec.strip().split("\n")
            self.assertEqual(lines[0], "2752 1472 1 16 16 24")
            self.assertTrue(lines[1].startswith("floor "))
            self.assertTrue(lines[1].endswith(" 0 0"))
            self.assertEqual(len(lines), 2 + 26)
            # Dexter (delay50@elapsed50 -> frame idx1) at anchor dst
            self.assertIn("sprite ", lines[2])
            self.assertTrue(lines[2].endswith(" 2064 530"))
            dump_path = Path(lines[2].split()[1])
            self.assertEqual(dump_path.read_bytes(), anim[0][4][1])
            # elapsed 0 -> frame idx0 dump instead
            spec0 = engine.session_spec(level, ROOT / "Stdres.res",
                                        Path(td) / "floor.rgba", td, 0)
            first0 = spec0.strip().split("\n")[2].split()[1]
            self.assertEqual(Path(first0).read_bytes(), anim[0][4][0])


    def test_pump_session_events(self):
        def mk(t, x, y, name):
            return engine.Entity(name=name, tag='', job='', template=t,
                                 room='', grid_x=x, grid_y=y, health=0)
        me = mk(26, 2, 2, 'me')
        lv = engine.Level('x', [me], title='T', grid_w=20, grid_h=20)
        lines = ["frame 1/3 presented 2752x1472",
                 "event mouse 0 0 1",
                 "event key 13",
                 "event mouse 5 5 3",
                 "SDL3 3.4.22 frame ok 2752x1472 -> x.ppm"]
        kw = dict(f120=7, edi=1, c425720_ax=1,
                  resolve_seams={'lookup_nonzero': True})
        results = engine.pump_session_events(lines, lv, me, **kw)
        # presented/banner skipped; mouse-left -> order8 issued (5-tuple),
        # key reported, right button ignored
        self.assertEqual(results, [
            ('order', 8, 4, None, (1, True, True, False)),
            ("key", 13),
            ("ignored", 3)])
        self.assertEqual(me.orders, [(8, 0, 0, None)])
        # apply_order=False: mouse result is the plain 4-tuple, no queue
        me.orders, me.phases = [], []
        results = engine.pump_session_events(
            lines, lv, me, apply_order=False, **kw)
        self.assertEqual(results[0], ('order', 8, 4, None))
        self.assertEqual(me.orders, [])


    def test_door_walkability(self):
        room1 = engine.assets.Room(
            room_id='RM01', name='',
            points=[(0, 0), (64, 0), (64, 64), (0, 64)])
        room2 = engine.assets.Room(
            room_id='RM02', name='',
            points=[(80, 0), (144, 0), (144, 64), (80, 64)])
        lv = engine.Level('x', [], title='T', grid_w=10, grid_h=10,
                          rooms=[room1, room2])
        # no doors: gap cells unwalkable, rooms disconnected
        self.assertFalse(engine.cell_walkable(lv, 4, 1))
        self.assertIsNone(engine.find_path(lv, (0, 0), (6, 0)))
        # door point (72,8) in the gap: centres (64,8)/(80,8) at dist 8
        lv.doors = [engine.assets.Door(fields=(0,) * 8, x=72, y=8)]
        self.assertTrue(engine.cell_walkable(lv, 4, 1))
        self.assertTrue(engine.cell_walkable(lv, 5, 1))
        self.assertFalse(engine.cell_walkable(lv, 4, 3))   # dist ~17.9 > 16
        self.assertFalse(engine.cell_walkable(lv, 4, 1, door_radius=0))
        self.assertFalse(engine.cell_walkable(lv, 4, 1, door_radius=7))
        self.assertTrue(engine.cell_walkable(lv, 4, 1, door_radius=8))
        with self.assertRaises(ValueError):
            engine.cell_walkable(lv, 4, 1, door_radius=-1)
        # path now crosses through a door cell
        path = engine.find_path(lv, (0, 0), (6, 0))
        self.assertIsNotNone(path)
        self.assertTrue(any(not engine.cell_walkable(lv, *c, door_radius=0)
                            for c in path))   # crosses via a door-only cell
        prev = (0, 0)
        for node in path:
            self.assertEqual(abs(node[0] - prev[0]) +
                             abs(node[1] - prev[1]), 1)
            prev = node
        self.assertEqual(path[-1], (6, 0))
        # radius 0 disconnects again
        self.assertIsNone(engine.find_path(lv, (0, 0), (6, 0),
                                           door_radius=0))
        # real Map1: doors retained by load_level
        maplv = engine.load_level(ROOT / "Map1.res")
        self.assertEqual(len(maplv.doors), 52)


    def test_room_overlay(self):
        # Bresenham endpoints inclusive in all directions (direct
        # pins: polygon vertices alone cannot discriminate an
        # exclude-final-endpoint mutant — slice-181 R1)
        self.assertEqual(list(engine._line_points(1, 1, 6, 1)),
                         [(x, 1) for x in range(1, 7)])
        self.assertEqual(list(engine._line_points(6, 1, 1, 6)),
                         [(6, 1), (5, 2), (4, 3), (3, 4), (2, 5), (1, 6)])
        self.assertEqual(list(engine._line_points(2, 2, 2, 2)), [(2, 2)])
        rev = list(engine._line_points(6, 6, -1, -1))
        self.assertEqual(rev[0], (6, 6))
        self.assertEqual(rev[-1], (-1, -1))
        # synthetic 8x8: triangle outline incl. closing edge
        base = bytes([10, 20, 30, 255]) * 8
        rows = [base] * 8
        room = engine.assets.Room(room_id='RM01', name='',
                                  points=[(1, 1), (6, 1), (1, 6)])
        out = engine.overlay_room_outlines(rows, 8, 8, [room])

        def px(x, y):
            return tuple(out[y][x * 4:x * 4 + 4])

        yellow = (255, 255, 0, 255)
        self.assertEqual(px(1, 1), yellow)    # vertex
        self.assertEqual(px(3, 1), yellow)    # top edge
        self.assertEqual(px(1, 3), yellow)    # closing edge (1,6)->(1,1)
        self.assertEqual(px(3, 4), yellow)    # diagonal x+y=7
        self.assertEqual(px(6, 1), yellow)    # vertex
        self.assertEqual(px(2, 2), (10, 20, 30, 255))  # interior untouched
        self.assertEqual(px(7, 7), (10, 20, 30, 255))
        # input rows not mutated
        self.assertEqual(rows[1][4:8], bytes([10, 20, 30, 255]))
        # out-of-bounds points clipped (no wrap, no crash)
        room_oob = engine.assets.Room(room_id='RM02', name='',
                                      points=[(-2, 0), (9, 0), (9, 9)])
        out2 = engine.overlay_room_outlines(rows, 8, 8, [room_oob])
        self.assertEqual(tuple(out2[0][7 * 4:7 * 4 + 4]), yellow)  # (7,0) edge
        self.assertEqual(tuple(out2[7][0:4]), (10, 20, 30, 255))   # no wrap
        with self.assertRaises(ValueError):
            engine.overlay_room_outlines(rows, 8, 8, [room], color=(1, 2, 3))
        # real Map1: outline dump keeps dims; a room vertex is coloured
        dump = engine.floor_with_rooms_dump(ROOT / "Map1.res")
        header = b"2752 1472\n"
        self.assertTrue(dump.startswith(header))
        self.assertEqual(len(dump), len(header) + 2752 * 1472 * 4)
        body = dump[len(header):]
        maplv = engine.load_level(ROOT / "Map1.res")
        vx, vy = maplv.rooms[0].points[0]
        i = (vy * 2752 + vx) * 4
        self.assertEqual(tuple(body[i:i + 4]), (255, 255, 0, 255))
        j = (10 * 2752 + 10) * 4
        self.assertEqual(tuple(body[j:j + 4]), (82, 57, 24, 255))


    def test_elevator_links(self):
        room1 = engine.assets.Room(
            room_id='RM01', name='',
            points=[(0, 0), (64, 0), (64, 64), (0, 64)])
        room2 = engine.assets.Room(
            room_id='RM02', name='',
            points=[(160, 0), (224, 0), (224, 64), (160, 64)])
        lv = engine.Level('x', [], title='T', grid_w=20, grid_h=10,
                          rooms=[room1, room2])
        # disconnected without elevators
        self.assertIsNone(engine.find_path(lv, (0, 0), (13, 0)))
        stop_a = engine.assets.ElevStop(room='RM01', code=1, stop_id=1,
                                        x=48, y=8)
        stop_b = engine.assets.ElevStop(room='RM02', code=1, stop_id=2,
                                        x=168, y=8)
        lv.elevators = [engine.assets.Elev(
            f0=10, elev_id=99, f4=3, stops=[stop_a, stop_b])]
        links = engine.elevator_links(lv)
        self.assertEqual(links, {(3, 1): (10, 1), (10, 1): (3, 1)})
        path = engine.find_path(lv, (0, 0), (13, 0))
        self.assertIsNotNone(path)
        self.assertEqual(path[-1], (13, 0))
        # chain steps are 4-adjacent except the elevator jump
        prev = (0, 0)
        jumps = 0
        for node in path:
            if (node[0] - prev[0], node[1] - prev[1]) == (7, 0):
                jumps += 1
                self.assertEqual((prev, node), ((3, 1), (10, 1)))
            else:
                self.assertEqual(abs(node[0] - prev[0]) +
                                 abs(node[1] - prev[1]), 1)
            prev = node
        self.assertEqual(jumps, 1)
        # reverse direction uses the link too
        rpath = engine.find_path(lv, (13, 0), (0, 0))
        self.assertIsNotNone(rpath)
        chain = [(13, 0)] + rpath
        self.assertTrue(any((chain[i], chain[i + 1]) == ((10, 1), (3, 1))
                            for i in range(len(chain) - 1)))
        # real Map1: 3 elevators retained; stop-to-stop is one jump
        maplv = engine.load_level(ROOT / "Map1.res")
        self.assertEqual(len(maplv.elevators), 3)
        rlinks = engine.elevator_links(maplv)
        self.assertEqual(rlinks.get((57, 51)), (57, 25))
        self.assertEqual(rlinks.get((57, 25)), (57, 51))
        self.assertEqual(engine.find_path(maplv, (57, 51), (57, 25)),
                         [(57, 25)])


    def test_roof_blit_and_dump(self):
        # synthetic blit: alpha-0 skipped, edges clipped both corners
        dst = [bytes([10, 20, 30, 255]) * 4 for _ in range(4)]
        src = [bytes([1, 2, 3, 255, 4, 5, 6, 0]),
               bytes([7, 8, 9, 255, 11, 12, 13, 255])]
        out = engine.blit_rgba(dst, 4, 4, src, 2, 2, 3, 3)

        def px(rows, x, y):
            return tuple(rows[y][x * 4:x * 4 + 4])

        self.assertEqual(px(out, 3, 3), (1, 2, 3, 255))     # src(0,0) lands
        self.assertEqual(px(dst, 3, 3), (10, 20, 30, 255))  # input untouched
        out2 = engine.blit_rgba(dst, 4, 4, src, 2, 2, -1, -1)
        self.assertEqual(px(out2, 0, 0), (11, 12, 13, 255))  # src(1,1)
        self.assertEqual(px(out2, 1, 0), (10, 20, 30, 255))
        # alpha-0 source pixel skipped where visible
        out3 = engine.blit_rgba(dst, 4, 4, src, 2, 2, 0, 0)
        self.assertEqual(px(out3, 1, 0), (10, 20, 30, 255))
        self.assertEqual(px(out3, 0, 1), (7, 8, 9, 255))
        # real Map1: roofs retained; first roof sprite pixel lands
        maplv = engine.load_level(ROOT / "Map1.res")
        self.assertEqual(len(maplv.roofs), 32)
        dump = engine.floor_with_roofs_dump(ROOT / "Map1.res")
        header = b"2752 1472\n"
        self.assertTrue(dump.startswith(header))
        self.assertEqual(len(dump), len(header) + 2752 * 1472 * 4)
        body = dump[len(header):]

        def dpx(x, y):
            i = (y * 2752 + x) * 4
            return tuple(body[i:i + 4])

        roof = maplv.roofs[0]
        self.assertEqual((roof.x, roof.y), (1684, 120))
        # expected: LAST roof covering the probe point wins
        # (draw order = file order; roofs overlap on Map1)
        blk, data = engine.blk0.parse_file(ROOT / "Map1.res")
        pals = [e for e in blk.entries if e.type == "pal0"]
        palette = engine.assets.parse_palette(
            engine.assets._payload(data, pals[0]))
        pt = (roof.x + 10, roof.y + 10)
        exp = None
        for r in maplv.roofs:
            ce = blk.entry("cbmp", r.sprite_ids[0])
            c = engine.assets.parse_cbmp(engine.assets._payload(data, ce))
            if not (r.x <= pt[0] < r.x + c.width and
                    r.y <= pt[1] < r.y + c.height):
                continue
            _sw, _sh, srows, ch = engine.assets.cbmp_to_png_bytes(c, palette)
            sx, sy = pt[0] - r.x, pt[1] - r.y
            if ch == 3:
                exp = tuple(srows[sy][sx * 3:sx * 3 + 3]) + (255,)
            elif srows[sy][sx * 4 + 3] == 255:
                exp = tuple(srows[sy][sx * 4:sx * 4 + 4])
        self.assertIsNotNone(exp)
        self.assertEqual(dpx(*pt), exp)
        self.assertEqual(dpx(10, 10), (82, 57, 24, 255))  # floor intact


    def test_roof_segments(self):
        maplv = engine.load_level(ROOT / "Map1.res")
        blk, data = engine.blk0.parse_file(ROOT / "Map1.res")
        pals = [e for e in blk.entries if e.type == "pal0"]
        palette = engine.assets.parse_palette(
            engine.assets._payload(data, pals[0]))

        def expected(pt, segment):
            exp = None
            for r in maplv.roofs:
                if len(r.sprite_ids) <= segment:
                    continue
                ce = blk.entry("cbmp", r.sprite_ids[segment])
                c = engine.assets.parse_cbmp(engine.assets._payload(data, ce))
                if not (r.x <= pt[0] < r.x + c.width and
                        r.y <= pt[1] < r.y + c.height):
                    continue
                _sw, _sh, srows, ch = engine.assets.cbmp_to_png_bytes(
                    c, palette)
                sx, sy = pt[0] - r.x, pt[1] - r.y
                if ch == 3:
                    exp = tuple(srows[sy][sx * 3:sx * 3 + 3]) + (255,)
                elif srows[sy][sx * 4 + 3] == 255:
                    exp = tuple(srows[sy][sx * 4:sx * 4 + 4])
            return exp

        pt = (maplv.roofs[0].x + 10, maplv.roofs[0].y + 10)
        header = b"2752 1472\n"
        for seg in (1, 5):
            dump = engine.floor_with_roofs_dump(ROOT / "Map1.res",
                                                segment=seg)
            body = dump[len(header):]
            i = (pt[1] * 2752 + pt[0]) * 4
            self.assertEqual(tuple(body[i:i + 4]), expected(pt, seg))
        # segment past every roof's list: plain floor, byte-identical
        self.assertEqual(
            engine.floor_with_roofs_dump(ROOT / "Map1.res", segment=99),
            engine.floor_dump_bytes(ROOT / "Map1.res"))
        with self.assertRaises(ValueError):
            engine.floor_with_roofs_dump(ROOT / "Map1.res", segment=-1)


    def test_floor_with_doors(self):
        dump = engine.floor_with_doors_dump(ROOT / "Map1.res",
                                            ROOT / "Stdres.res")
        header = b"2752 1472\n"
        self.assertTrue(dump.startswith(header))
        self.assertEqual(len(dump), len(header) + 2752 * 1472 * 4)
        body = dump[len(header):]
        floor = engine.floor_dump_bytes(ROOT / "Map1.res")[len(header):]

        def dpx(x, y):
            i = (y * 2752 + x) * 4
            return tuple(body[i:i + 4])

        def fpx(x, y):
            i = (y * 2752 + x) * 4
            return tuple(floor[i:i + 4])

        maplv = engine.load_level(ROOT / "Map1.res")
        # resolution chain (slice 189): kind -> pobj -> sprt -> sseq;
        # blit at spawn point MINUS seq anchor. Both types draw.
        sblk, sdata = engine.blk0.parse_file(ROOT / "Stdres.res")

        def expected_door_pixel(door):
            kind, sx, sy = engine.assets.door_spawn_point(door)
            tmpl = engine.assets.parse_pobj(engine.assets._payload(
                sdata, sblk.entry("pobj", kind)))
            sprt = engine.assets.parse_sprt(engine.assets._payload(
                sdata, sblk.entry("sprt", tmpl.sprt_id)))
            seq = engine.assets.parse_sseq(engine.assets._payload(
                sdata, sblk.entry("sseq", sprt.sseq_id)))
            w, h, rows = engine.sprite_frame_rgba(ROOT / "Stdres.res",
                                                  sprt.sseq_id)
            for yy, row in enumerate(rows):
                for xx in range(w):
                    if row[xx * 4 + 3] == 255:
                        return (sx - seq.anchor_x + xx,
                                sy - seq.anchor_y + yy,
                                tuple(row[xx * 4:xx * 4 + 4]))
            raise AssertionError("no opaque pixel")

        for t in (2, 1):
            d = next(dd for dd in maplv.doors if dd.fields[0] == t)
            ex, ey, exp = expected_door_pixel(d)
            self.assertEqual(dpx(ex, ey), exp)
            self.assertNotEqual(dpx(ex, ey), fpx(ex, ey))
        # plain floor pixel elsewhere intact
        self.assertEqual(dpx(10, 10), (82, 57, 24, 255))


    def test_role_variant_placements(self):
        # slice 195: entities carry lply role; placements pick
        # spawn sseq by role (8/9 -> deterministic variant 0)
        # census on Scen00 (Scen01 roles are all 0 = vacuous):
        # dropping role=lp.role in load_level must fail here
        scen = engine.load_level(ROOT / "Scen00.res")
        ar, raw = engine.blk0.parse_file(ROOT / "Scen00.res")
        lplys = [engine.assets.parse_lply(
            raw[e.payload_offset:e.payload_offset + e.payload_len])
            for e in ar.entries if e.type == "lply"]
        self.assertTrue(any(lp.role != 0 for lp in lplys))
        self.assertEqual([e.role for e in scen.entities],
                         [lp.role for lp in lplys])
        scen = engine.load_level(ROOT / "Scen01.res")
        import copy
        base = copy.deepcopy(scen.entities[0])
        base.role = 0
        twin = copy.deepcopy(base)
        twin.role = 3
        lvl = engine.Level(source="x", entities=[base, twin])
        pls = engine.sprite_animation_placements(lvl, ROOT / "Stdres.res")
        self.assertEqual(len(pls), 2)
        self.assertEqual(pls[1][2], pls[0][2] + 3)
        pls_s = engine.sprite_placements(lvl, ROOT / "Stdres.res")
        self.assertEqual(len(pls_s), 2)
        self.assertEqual(pls_s[1][2], pls_s[0][2] + 3)
        twin.role = 9
        pls9 = engine.sprite_animation_placements(lvl, ROOT / "Stdres.res")
        self.assertEqual(pls9[1][2], pls9[0][2])  # random seam -> 0

    def test_door_animation_frames(self):
        # slice 194: elapsed_ms selects the door sseq display
        # frame (delay 100, frames [0..4], wrap); 0 unchanged
        d0 = engine.floor_with_doors_dump(ROOT / "Map1.res",
                                          ROOT / "Stdres.res")
        d100 = engine.floor_with_doors_dump(ROOT / "Map1.res",
                                            ROOT / "Stdres.res",
                                            elapsed_ms=100)
        d500 = engine.floor_with_doors_dump(ROOT / "Map1.res",
                                            ROOT / "Stdres.res",
                                            elapsed_ms=500)
        self.assertNotEqual(d0, d100)
        self.assertEqual(d0, d500)   # 500ms == frame idx5 % 5 == 0
        # frame-1 pixel: type-2 door, first sprite pixel where
        # frame1 differs from frame0 (opaque in frame1)
        maplv = engine.load_level(ROOT / "Map1.res")
        sblk, sdata = engine.blk0.parse_file(ROOT / "Stdres.res")
        door = next(dd for dd in maplv.doors if dd.fields[0] == 2)
        tmpl = engine.assets.parse_pobj(engine.assets._payload(
            sdata, sblk.entry("pobj", 0x18)))
        sprt = engine.assets.parse_sprt(engine.assets._payload(
            sdata, sblk.entry("sprt", tmpl.sprt_id)))
        seq = engine.assets.parse_sseq(engine.assets._payload(
            sdata, sblk.entry("sseq", sprt.sseq_id)))
        self.assertEqual(engine.assets.sseq_display_frames(seq.events),
                         [0, 1, 2, 3, 4])
        self.assertEqual(seq.delay, 100)
        kind, sx, sy = engine.assets.door_spawn_point(door)

        def flat(sid, fp):
            _w, _h, rows = engine.sprite_frame_rgba(
                ROOT / "Stdres.res", sid, fp)
            if isinstance(rows, (bytes, bytearray)):
                return bytes(rows)
            return b"".join(bytes(r) for r in rows)

        f0, f1 = flat(sprt.sseq_id, 0), flat(sprt.sseq_id, 1)
        found = None
        for i in range(0, len(f1), 4):
            if f1[i + 3] == 255 and f1[i:i + 4] != f0[i:i + 4]:
                found = i // 4
                break
        self.assertIsNotNone(found)
        fx, fy = found % seq.width, found // seq.width
        dx, dy = sx - seq.anchor_x + fx, sy - seq.anchor_y + fy
        hdr = b"2752 1472\n"

        def px(dump, x, y):
            body = dump[len(hdr):]
            i = (y * 2752 + x) * 4
            return tuple(body[i:i + 4])

        self.assertEqual(px(d100, dx, dy), tuple(f1[found * 4:found * 4 + 4]))
        self.assertNotEqual(px(d0, dx, dy), tuple(f1[found * 4:found * 4 + 4]))

    def test_combined_floor(self):
        dump = engine.combined_floor_dump(ROOT / "Map1.res",
                                          ROOT / "Stdres.res")
        header = b"2752 1472\n"
        self.assertTrue(dump.startswith(header))
        self.assertEqual(len(dump), len(header) + 2752 * 1472 * 4)
        body = dump[len(header):]

        def px(x, y):
            i = (y * 2752 + x) * 4
            return tuple(body[i:i + 4])

        maplv = engine.load_level(ROOT / "Map1.res")
        vx, vy = maplv.rooms[0].points[0]
        self.assertEqual(px(vx, vy), (255, 255, 0, 255))      # outline last
        self.assertEqual(px(1694, 130), (16, 24, 33, 255))    # roof layer
        self.assertEqual(px(651, 848), (53, 52, 28, 255))     # door layer
        self.assertEqual(px(10, 10), (82, 57, 24, 255))       # floor
        with self.assertRaises(ValueError):
            engine.combined_floor_dump(ROOT / "Map1.res",
                                       ROOT / "Stdres.res", segment=-1)
        # segment parameter reaches the roof layer: seg1 differs at pt
        dump1 = engine.combined_floor_dump(ROOT / "Map1.res",
                                           ROOT / "Stdres.res", segment=1)
        body1 = dump1[len(header):]
        i = (130 * 2752 + 1694) * 4
        self.assertNotEqual(tuple(body1[i:i + 4]), (16, 24, 33, 255))


    def test_session_spec_floor_dump(self):
        import tempfile
        maplv = engine.load_level(ROOT / "Map1.res")
        scen = engine.load_level(ROOT / "Scen01.res")
        level = engine.Level(source="x", entities=scen.entities,
                             grid_w=maplv.grid_w, grid_h=maplv.grid_h)
        with tempfile.TemporaryDirectory() as td:
            # default: caller floor_path used verbatim
            spec = engine.session_spec(level, ROOT / "Stdres.res",
                                       Path(td) / "given.rgba", td, 50)
            self.assertEqual(spec.strip().split("\n")[1],
                             f"floor {Path(td) / 'given.rgba'} 0 0")
            # floor_dump bytes: written under dump_dir, used instead
            spec = engine.session_spec(level, ROOT / "Stdres.res",
                                       Path(td) / "given.rgba", td, 50,
                                       floor_dump=b"FAKEFLOOR")
            line = spec.strip().split("\n")[1]
            self.assertTrue(line.endswith("floor.rgba 0 0"))
            self.assertEqual(Path(line.split()[1]).read_bytes(),
                             b"FAKEFLOOR")


if __name__ == "__main__":
    unittest.main(verbosity=2)
