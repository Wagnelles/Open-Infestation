#!/usr/bin/env python3
"""Phase 3 IAT map: parse Ei.exe PE imports (struct only), scan
assets_crt IAT thunks (sprite_fn45b* tail-jumps + iat_* models),
map slot -> DLL.func -> host category. Writes
phase3_inventory/iat_map.json + IAT_MAP.md."""
import ast, collections, json, re, struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / 'tools'
EXE = ROOT / 'Jogo original' / 'Enemy Infestation' / 'Ei.exe'
OUT = ROOT / 'phase3_inventory'


def pe_imports(data):
    pe = struct.unpack_from('<I', data, 0x3C)[0]
    assert data[pe:pe+4] == b'PE\x00\x00'
    nsec = struct.unpack_from('<H', data, pe+6)[0]
    optsize = struct.unpack_from('<H', data, pe+20)[0]
    imagebase = struct.unpack_from('<I', data, pe+24+28)[0]
    imp_rva = struct.unpack_from('<I', data, pe+24+96+8)[0]
    secs = []
    for i in range(nsec):
        off = pe+24+optsize+i*40
        vsize, vaddr, rawsize, rawptr = struct.unpack_from('<IIII', data, off+8)
        secs.append((vaddr, max(vsize, rawsize), rawptr))
    def rva2off(rva):
        for vaddr, span, rawptr in secs:
            if vaddr <= rva < vaddr + span: return rawptr + (rva - vaddr)
        raise AssertionError(hex(rva))
    def cstr(off):
        end = data.index(b'\x00', off)
        return data[off:end].decode('latin1')
    slots = {}; doff = rva2off(imp_rva); di = 0
    while True:
        oft, _ts, _fc, name_rva, ft = struct.unpack_from('<IIIII', data, doff + di*20)
        if oft == 0 and ft == 0 and name_rva == 0: break
        dll = cstr(rva2off(name_rva))
        thunk_rva = oft or ft; j = 0
        while True:
            val = struct.unpack_from('<I', data, rva2off(thunk_rva + j*4))[0]
            if val == 0: break
            slot_va = imagebase + ft + j*4
            if val & 0x80000000: fname = 'ORD' + str(val & 0xFFFF)
            else: fname = cstr(rva2off(val) + 2)
            slots[slot_va] = (dll, fname); j += 1
        di += 1
    return slots


def categorize(dll, func):
    f = func.lower(); d = dll.upper()
    if 'tls' in f or 'criticalsection' in f or 'mutex' in f or 'semaphore' in f: return ('host_tls_lock', 'RUNTIME_STATE')
    if 'wave' in f or 'midi' in f or 'sound' in f or 'play' in f or d.startswith('WINMM'): return ('sdl_sound', 'SDL_FUTURE')
    if 'file' in f or 'setfilepointer' in f or 'getfilesize' in f or 'directory' in f or 'findfirst' in f or 'findnext' in f: return ('host_fs', 'HOST_FS_PATHAWARE')
    if d.startswith('USER32') or d.startswith('GDI32'): return ('sdl_window_input', 'SDL_VIA_ENGINE_SDL')
    return ('host_other', 'UNMAPPED_HOST')


def main():
    data = EXE.read_bytes()
    imports = pe_imports(data)
    print('import slots:', len(imports))
    tree = ast.parse((TOOLS / 'assets_crt.py').read_text())
    rows = []
    for n in tree.body:
        if not isinstance(n, ast.FunctionDef): continue
        if not (n.name.startswith('sprite_fn45b') or n.name.startswith('iat_')): continue
        doc = ast.get_docstring(n) or ''
        slot = None
        for s in ast.walk(n):
            if isinstance(s, ast.Constant) and isinstance(s.value, int) and 0x470000 <= s.value <= 0x480000:
                slot = s.value; break
        if slot is None:
            m = re.search(r'\[0*([0-9a-fA-F]{6})h?\]', doc)
            if m: slot = int(m.group(1), 16)
        dll, func = imports.get(slot, (None, None)) if slot else (None, None)
        cat, status = categorize(dll, func) if dll else ('unmapped', 'UNMAPPED')
        rows.append({'thunk': n.name, 'line': n.lineno, 'slot': hex(slot) if slot else None, 'dll': dll, 'import': func, 'category': cat, 'status': status})
    counts = collections.Counter(r['category'] for r in rows)
    OUT.mkdir(exist_ok=True)
    payload = {'import_slots': len(imports), 'thunks': rows, 'counts': dict(counts)}
    (OUT / 'iat_map.json').write_text(json.dumps(payload, indent=1, sort_keys=True) + chr(10))
    md = ['# Phase 3 IAT thunk map', '', 'PE imports parsed struct-only from Ei.exe; thunks scanned in tools/assets_crt.py (sprite_fn45b* tail-jumps + iat_* models).', '', f"import_slots={len(imports)} thunks={len(rows)} counts={dict(counts)}", '', '| thunk | slot | dll | import | category | status |', '|---|---|---|---|---|---|']
    for r in rows: md.append(f"| {r['thunk']} | {r['slot']} | {r['dll']} | {r['import']} | {r['category']} | {r['status']} |")
    (OUT / 'IAT_MAP.md').write_text(chr(10).join(md) + chr(10))
    print('thunks:', len(rows), 'counts:', dict(counts))
    unmapped = [r for r in rows if r['category'] == 'unmapped']
    print('unmapped:', len(unmapped), [r['thunk'] for r in unmapped[:10]])

if __name__ == '__main__': main()
