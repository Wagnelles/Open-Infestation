#!/usr/bin/env python3
"""Phase 3 S2 verification probe: registry coverage + behavioral checks
on real carrier fixtures (copied from tools/test_assets.py pins)."""
import copy, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import assets  # noqa: E402
from runtime_state import RuntimeState, build_registry, adapt_list_copy, build_thread_registry, build_seh_registry  # noqa: E402

def main():
    ok = True
    def check(name, cond):
        nonlocal ok; print(('PASS ' if cond else 'FAIL ') + name); ok = ok and bool(cond)
    state = RuntimeState()
    reg, specs = build_registry(state, assets)
    print('registry:', {k: v['adapter'] for k, v in sorted(specs.items())})
    check('registry covers 15 carriers', len(reg) == 15)
    check('pool_check passthrough identity', reg['pool_check_44ec30'] is assets.pool_check_44ec30)
    # heap carrier: ret2 fixture (test_assets.py test_sprite1622)
    heap_in = {0x4FFC: 0x10, 0x500C: 0xFFFFFFFF}; before = copy.deepcopy(heap_in)
    r = reg['sprite_fn45a7ab'](0x17, 0x23, 0x9000, 0x5000, 0x10, 0, heap_in, 0, 0xAA)
    check('heap wrapper intact', r['branch'] == 'ret2_sentinel' and r['heap_after'].get(0x9000) == 4)
    check('heap extracted', state.heap is r['heap_after'])
    check('caller heap unmutated', heap_in == before)
    # slots carrier: done_ret fixture (test_sprite1247)
    s0 = {0x04: 100, 0x08: 5, 0x0C: 7, 0x10: 15, 0x14: 0, 0x18: 0xFFFFFFF6, 0x1C: 10, 0x24: 17, 0x28: 90, 0x2C: 0xFFFFFFFB}
    s0before = copy.deepcopy(s0)
    r2 = reg['sprite_fn4524b2_body'](s0, 0, 10, 5, 7, -3, [])
    check('slots wrapper intact', r2['branch'] == 'done_ret' and r2['slots'][0x14] == 10)
    check('slots extracted', state.slots is r2['slots'])
    check('caller slots unmutated', s0 == s0before)
    # nodes carrier: allocated + early-return no-op
    nodes = {0: (64, -1, 1), 1: (32, 0, -1)}; nbefore = copy.deepcopy(nodes)
    r3 = reg['sprite_fn458be8'](20, 1000, 0x10, 7, 9, 0, -1, nodes, 0x777)
    check('nodes allocated intact', r3['branch'] == 'allocated' and r3['nodes_final'][0] == (25, -1, 1))
    check('nodes extracted', state.nodes is r3['nodes_final'])
    check('caller nodes unmutated', nodes == nbefore)
    sentinel = state.nodes
    r4 = reg['sprite_fn458be8'](0, 1000, 16, 7, 9, -1, -1, {}, 0x777)
    check('early return intact', r4['branch'] == 'ret0_badsize' and 'nodes_final' not in r4)
    check('early return no state op', state.nodes is sentinel)
    # links readonly passthrough behavior
    good = {1: (0, 2), 2: (1, 3), 3: (2, 0)}
    r5 = reg['pool_check_44ec30'](1, 3, 3, good)
    check('links passthrough result', (r5['branch'], r5['ret_eax'], r5['walked']) == ('ok_ret1', 1, 3))
    check('links dict unmutated', good == {1: (0, 2), 2: (1, 3), 3: (2, 0)})
    # list copy adapter synthetic
    def appender(items):
        items.append(99); return len(items)
    lst = [1, 2]
    n = adapt_list_copy(appender, 'items')(lst)
    check('list copy-back syncs', n == 3 and lst == [1, 2, 99])
    # TLS coherent state
    state.tls_set(0x4626b0, 7); check('tls slot4626b0', state.tls_get(0x4626b0) == 7 and state.tls_get(0x999) == 0)
    # thread registry extraction (tls_alloc_init slot + register head/lock)
    treg = build_thread_registry(state, assets)
    rt = treg['tls_alloc_init_45792f'](5, 0, [])
    check('tls_alloc extracted slot', rt == {'slot': 5, 'ret': 1} and state.tls_slots[0x4626B0] == 5)
    rr = treg['thread_register_459673'](7, 0x5000, 0x6000, 0, 0xAB, 0)
    check('register branch', rr['branch'] == 'registered_ret1')
    check('thread head extracted', state.thread_head == 0x6000)
    check('lock released recorded', state.lock_words[0x4626E0] == 0)
    # Phase 5 S1: TLS per-thread values (isolated state)
    s2 = RuntimeState(); t2 = build_thread_registry(s2, assets)
    t2['tls_alloc_init_45792f'](7, 0, [])
    check('S1 alloc index cell', s2.tls_slots[0x4626B0] == 7)
    s2.set_current_thread(11); t2['thread_init_check_45797b'](7, 111, 1)
    check('S1 tid11 set 111', s2.tls_get_value(7, 11) == 111)
    s2.set_current_thread(22); t2['thread_init_check_45797b'](7, 222, 1)
    check('S1 tid22 set 222 isolated', s2.tls_get_value(7, 22) == 222 and s2.tls_get_value(7, 11) == 111)
    check('S1 unset reads 0', s2.tls_get_value(7, 33) == 0)
    t2['sprite_fn4578d0'](7, 444, 0)
    check('S1 engine getter records', s2.tls_get_value(7, 22) == 444)
    t2['crt_runtime_cb_4578d0'](555, 0)
    check('S1 crt getter records', s2.tls_get_value(7, 22) == 555)
    t2['sprite_fn45797b'](7, 0xCAFE, 0xDA, 1)
    check('S1 engine setter 45797b', s2.tls_get_value(7, 22) == 0xCAFE)
    t2['sprite_fn457a3f'](0xDA, 0, 0, 0xBEEF)
    check('S1 setter 457a3f base value', s2.tls_get_value(7, 22) == 0xBEEF)
    t2['sprite_fn4579c8'](1, 7, 0x5000, 9, 0, 0, 0xA1, 0x2000, 0, True, 0)
    check('S1 release clear to 0', s2.tls_get_value(7, 22) == 0)
    t2['thread_register_459673'](0xABCD, 0x6000, 0x7000, 0, 0x52, 0)
    check('S1 register sets current_tid', s2.current_tid == 0xABCD and s2.thread_head == 0x7000)
    t2['sprite_fn45792f'](0, [9])
    check('S1 engine twin stores tls_slots', s2.tls_slots[0x4626B0] == 9)
    # Phase 5 S2: SEH chain install/uninstall
    s3 = RuntimeState(); seh = build_seh_registry(s3, assets)
    check('S2 fs0 initial 0', s3.fs0_head == 0)
    seh['sprite_fn457539'](0xA000, 0x01D0)
    check('S2 install A', s3.fs0_head == 0xA000 and s3.seh_records[0xA000] == {'prev': 0x01D0, 'handler': 0x457186})
    seh['sprite_fn457539'](0xB000, 0xA000)
    check('S2 install B nested', s3.fs0_head == 0xB000 and s3.seh_records[0xB000]['prev'] == 0xA000)
    seh['sprite_fn457577'](0xB000, 0xA000, 0, 0xBA5E)
    check('S2 uninstall B LIFO', s3.fs0_head == 0xA000 and 0xB000 not in s3.seh_records and s3.seh_divergences == 0)
    seh['sprite_fn457577'](0xA000, 0x01D0, 0, 0xBA5E)
    check('S2 uninstall A to OLD', s3.fs0_head == 0x01D0 and s3.seh_records == {})
    seh['sprite_fn457577'](0, 0x01D0, 0, 0xBA5E)
    check('S2 rec0 gate0 head unchanged', s3.fs0_head == 0x01D0 and 0xBA5E not in s3.seh_disc)
    seh['sprite_fn457577'](0, 0x01D0, 1, 0xBA5E2)
    check('S2 rec0 gateN disc routed', s3.seh_disc[0xBA5E2] == {'base78': 2, 'base90': 2} and s3.fs0_head == 0x01D0)
    s4 = RuntimeState(); seh4 = build_seh_registry(s4, assets)
    seh4['sprite_fn457539'](0xA000, 0x01D0); seh4['sprite_fn457539'](0xB000, 0xA000)
    seh4['sprite_fn457577'](0xA000, 0x01D0, 0, 0xBA5E)
    check('S2 out-of-order divergence', s4.fs0_head == 0x01D0 and s4.seh_divergences == 1)
    import inspect as _insp
    check('S2 signatures retained', all(_insp.signature(seh[n]) == _insp.signature(getattr(assets, n)) for n in seh))
    # Phase 5 S4: thread-head [slot] unlink chain
    s5 = RuntimeState(); t5 = build_thread_registry(s5, assets)
    t5['thread_register_459673'](0xA1, 0xB1, 0x1000, 0, 0x52, 0)
    t5['thread_register_459673'](0xA2, 0xB2, 0x2000, 0, 0x52, 0x1000)
    t5['thread_register_459673'](0xA3, 0xB3, 0x3000, 0, 0x52, 0x2000)
    check('S4 chain built head C', s5.thread_head == 0x3000 and s5.thread_nodes[0x3000]['next'] == 0x2000 and s5.thread_nodes[0x2000]['next'] == 0x1000)
    ru = t5['thread_unregister_4596d4'](True, False, 0, 0xA2, 0x2000, 0x3000, False, 0x1000)
    check('S4 middle unlink no head_after', 'head_after' not in ru['stores'] and s5.thread_head == 0x3000)
    check('S4 middle chain patched', 0x2000 not in s5.thread_nodes and s5.thread_nodes[0x3000]['next'] == 0x1000)
    t5['thread_unregister_4596d4'](True, False, 0, 0xA3, 0x3000, 0, True, 0x1000)
    check('S4 head unlink moves head', s5.thread_head == 0x1000 and 0x3000 not in s5.thread_nodes)
    t5['thread_unregister_4596d4'](True, True, 0, 0xA1, 0x1000, 0, True, 0)
    check('S4 last unlink head 0', s5.thread_head == 0 and s5.thread_nodes == {})
    rn = t5['thread_unregister_4596d4'](False, False, 0x55, 0xA9, 0x9000, 0, False, 0)
    check('S4 not_found untouched', 'stores' not in rn and s5.thread_head == 0 and s5.thread_nodes == {})
    # called tier in map == catalogue called members
    cmap = json.loads((Path(__file__).resolve().parent.parent / 'phase3_inventory' / 'convention_map.json').read_text())
    called = sorted(r['decl'] for r in cmap['decls'] if r['tier'] == 'called')
    print('called decls:', called)
    check('called tier nonempty', len(called) >= 1)
    print('PHASE3 VERIFY', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1

if __name__ == '__main__': raise SystemExit(main())
