#!/usr/bin/env python3
"""Phase 3 S2 verification probe: registry coverage + behavioral checks
on real carrier fixtures (copied from tools/test_assets.py pins)."""
import copy, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import assets  # noqa: E402
from runtime_state import RuntimeState, build_registry, adapt_list_copy, build_thread_registry  # noqa: E402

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
    # called tier in map == catalogue called members
    cmap = json.loads((Path(__file__).resolve().parent.parent / 'phase3_inventory' / 'convention_map.json').read_text())
    called = sorted(r['decl'] for r in cmap['decls'] if r['tier'] == 'called')
    print('called decls:', called)
    check('called tier nonempty', len(called) >= 1)
    print('PHASE3 VERIFY', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1

if __name__ == '__main__': raise SystemExit(main())
