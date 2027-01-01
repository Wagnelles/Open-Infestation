#!/usr/bin/env python3
"""Phase 6 S0 pairing census (receipt generator for FLOW_MAP.md).

Scen->Map: spawn-in-own-room-polygon proof (grid_to_pixel +
point_in_polygon over load_level Room polygons). Every shipped
Scen must have EXACTLY ONE map with 100% own-room spawns.
Save->Scen: sggm title normalized (strip trailing ' (HH:MM)';
scen titles strip leading 'Episode ') must match exactly one
scen; Save->Map then follows the scen's polygon map. Prints
both tables; exit 0 iff all receipts hold."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import assets, blk0, engine  # noqa: E402

BASE = Path(__file__).resolve().parent.parent / 'Jogo original' / 'Enemy Infestation'


def entries(path, typ):
    ar, raw = blk0.parse_file(path)
    return [raw[e.payload_offset:e.payload_offset + e.payload_len] for e in ar.entries if e.type == typ]


def scen_map_table():
    maps = {}
    for mp in sorted(BASE.glob('Map*.res')):
        lv = engine.load_level(mp)
        maps[mp.stem] = {r.room_id: r for r in lv.rooms}
    table = {}
    for sp in sorted(BASE.glob('Scen*.res')):
        sl = engine.load_level(sp)
        hits = []
        for name, rooms in maps.items():
            ok = unk = 0
            for e in sl.entities:
                r = rooms.get(e.room)
                if r is None:
                    unk += 1
                    continue
                px, py = assets.grid_to_pixel(e.grid_x, e.grid_y)
                if assets.point_in_polygon((px, py), r.points):
                    ok += 1
            if ok == len(sl.entities) and unk == 0:
                hits.append(name)
        table[sp.stem] = hits
    return table


def norm_save_title(t):
    t = re.sub(r' \(\d+:\d+\)$', '', t)
    return t


def norm_scen_title(t):
    return t[len('Episode '):] if t.startswith('Episode ') else t


def main():
    ok = True
    table = scen_map_table()
    for scen, hits in sorted(table.items()):
        print(f'{scen} -> {hits}')
        ok = ok and len(hits) == 1
    print('scen->map unique-100% receipt:', 'PASS' if ok else 'FAIL')
    scen_titles = {}
    for sp in sorted(BASE.glob('Scen*.res')):
        sc = assets.parse_scen(entries(sp, 'scen')[0])
        scen_titles[norm_scen_title(sc.title)] = sp.stem
    print('--- saves ---')
    for sp in sorted(set(BASE.glob('save*.res')) | set(BASE.glob('SAVE*.RES'))):
        gg = assets.parse_sggm(entries(sp, 'sggm')[0])
        scen = scen_titles.get(norm_save_title(gg.title))
        mp = table.get(scen, []) if scen else []
        print(f'{sp.name}: title={gg.title!r} -> {scen} -> {mp}')
        ok = ok and scen is not None and len(mp) == 1
    print('save->scen->map title receipt:', 'PASS' if ok else 'FAIL')
    print('PHASE6 PAIRING', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
