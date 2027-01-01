#!/usr/bin/env python3
"""Phase 1 subsystem assignment map: classify each top-level statement
of tools/assets_core.py by docstring slice -> TRIAGE heading keywords
into codecs/engine/crt/heap/thread/float/core. Output:
phase1_inventory/subsystem_map.json. Method is heuristic and published
in full so the move falsifier can attack it; correctness gates are the
per-move suite/collision/completeness checks, not the labels."""
import ast, json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / 'tools' / 'assets_core.py'
TRIAGE = ROOT / 'TRIAGE.md'
OUT = ROOT / 'phase1_inventory' / 'subsystem_map.json'

# PNG/cache core stays in assets_core per plan (shared mutable globals
# with internal bare callers in ONE core submodule).
CORE_NAMES = {'cbmp_to_png_bytes', '_cbmp_to_png_bytes_orig', '_png_cache',
              '_png_cache_bytes', '_PNG_CACHE_CAP', '_refuse_originals',
              'main', '_entries', '_payload',
              # duplicate-def pairs (_s32/_s16/_trunc_div x2): co-located in
              # core per collision rule (last-wins preserved; already-moved
              # siblings hold qualified assets_core._s32 refs)
              '_s32', '_s16', '_trunc_div'}

def headings():
    out = {}
    for line in TRIAGE.read_text().splitlines():
        m = re.match(r'^## \S+\. Slice (\d+) results \((.*)\)', line)
        if m: out[int(m.group(1))] = m.group(2)
    return out

def classify(name, heading, doc):
    h = (heading or '').lower()
    n = name.lower()
    d = (doc or '').lower()
    if name in CORE_NAMES: return 'core'
    if re.search(r'float|double|fdiv|fmul|fpu|ldouble|fixed.point', h) or re.search(r'fdiv|fmul|float|double|ldouble', n): return 'float'
    if re.search(r'heap|pool|alloc', h) or re.search(r'^_?mem_(alloc|zero|cpy|set)|heap|pool', n): return 'heap'
    if re.search(r'thread|seh|fiber|exception', h): return 'thread'
    if re.search(r'crt|printf|sprintf|format_str|memcpy|memmove|thunk|libc|msvc', h) or n.startswith(('memcpy','memset','memmove','sprite_fn45b')): return 'crt'
    if re.search(r'codec|decoder|cbmp|pal0|scen|sseq|snd8|font|savegame|sgwp|sgmd|sgpo|template|entity parse|payload|wav|bres|res ', h) or re.search(r'^(parse|decode|read|load)_(cbmp|pal|scen|sseq|snd|font|sg|wav)', n): return 'codecs'
    return 'engine'

def top_refs(node):
    refs = set()
    parts = []
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        parts = list(node.decorator_list) + [a.annotation for a in node.args.args + node.args.kwonlyargs if a.annotation] + list(node.args.defaults) + [d for d in node.args.kw_defaults if d]
    elif isinstance(node, ast.ClassDef):
        parts = list(node.decorator_list) + list(node.bases) + [k.value for k in node.keywords]
    elif isinstance(node, ast.Assign): parts = [node.value]
    elif isinstance(node, ast.AnnAssign): parts = [node.value] if node.value else []
    for p in parts:
        for sub in ast.walk(p):
            if isinstance(sub, ast.Name): refs.add(sub.id)
    return sorted(refs)

def main():
    tree = ast.parse(CORE.read_text())
    heads = headings()
    src_lines = CORE.read_text().splitlines()
    rows = []
    for node in tree.body:
        start = node.lineno
        if getattr(node, 'decorator_list', None): start = min(d.lineno for d in node.decorator_list)
        end = node.end_lineno
        name = ''
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)): name = node.name
        elif isinstance(node, ast.Assign):
            name = ','.join(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name): name = node.target.id
        doc = ''
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            d = ast.get_docstring(node) or ''
            doc = d[:200]
        seg = '\n'.join(src_lines[start-1:end])
        ms = re.search(r'slice (\d+)', doc) or re.search(r'slice (\d+)', seg[:600])
        sl = int(ms.group(1)) if ms else None
        heading = heads.get(sl, '') if sl else ''
        rows.append({'name': name, 'kind': type(node).__name__, 'start': start, 'end': end, 'slice': sl, 'heading': heading, 'subsystem': classify(name.split(',')[0], heading, doc) if name else 'core-header', 'top_refs': top_refs(node)})
    counts = {}
    for r in rows: counts[r['subsystem']] = counts.get(r['subsystem'], 0) + 1
    OUT.write_text(json.dumps({'counts': counts, 'statements': rows}, indent=1) + '\n')
    print('counts:', counts)
    print('total statements:', len(rows))
    noslice = [r for r in rows if r['slice'] is None and r['kind'] in ('FunctionDef','ClassDef')]
    print('defs without slice:', len(noslice), [r['name'] for r in noslice[:15]])

if __name__ == '__main__': main()
