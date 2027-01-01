#!/usr/bin/env python3
"""Phase 1 pre-step inventory (INTEGRATION_PLAN_DRAFT.md Phase 1):
per-consumer assets.* sets, shared globals + callers, duplicate-def
sites, test-file map. Writes phase1_inventory/inventory.json + INVENTORY.md."""
import ast, collections, json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / 'tools'
OUTDIR = ROOT / 'phase1_inventory'

def load(name):
    return ast.parse((TOOLS / name).read_text())

def consumer_scan(tree):
    direct, chained, fromimp, assigns, getattr_lit = set(), set(), set(), set(), set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module and (n.module == 'assets' or n.module.startswith('assets_')):
            fromimp.update(a.name for a in n.names)
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == 'assets':
            direct.add(n.attr)
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Attribute) and n.value.attr == 'assets' and isinstance(n.value.value, ast.Name) and n.value.value.id == 'engine':
            chained.add(n.attr)
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == 'assets':
                    assigns.add(t.attr)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'getattr' and len(n.args) >= 2:
            a0, a1 = n.args[0], n.args[1]
            if isinstance(a0, ast.Name) and a0.id == 'assets' and isinstance(a1, ast.Constant) and isinstance(a1.value, str):
                getattr_lit.add(a1.value)
    return {'direct_assets': sorted(direct), 'direct_count': len(direct), 'engine_assets_chained': sorted(chained), 'chained_count': len(chained), 'from_assets_imports': sorted(fromimp), 'assets_assign_targets': sorted(assigns), 'getattr_literal': sorted(getattr_lit)}

def main():
    OUTDIR.mkdir(exist_ok=True)
    assets_tree = load('assets.py')
    consumers = {}
    for p in sorted(TOOLS.glob('*.py')):
        if p.name == 'assets.py': continue
        consumers[p.name] = consumer_scan(load(p.name))
    # duplicate top-level defs
    defs = collections.defaultdict(list)
    classes = collections.defaultdict(list)
    top_assigns = {}
    for n in assets_tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)): defs[n.name].append(n.lineno)
        elif isinstance(n, ast.ClassDef): classes[n.name].append(n.lineno)
        elif isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name): top_assigns.setdefault(t.id, []).append(n.lineno)
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
            top_assigns.setdefault(n.target.id, []).append(n.lineno)
    dups = {k: v for k, v in defs.items() if len(v) > 1}
    # shared globals: top-level assigns used (load/store) in >=1 function body
    # where name is not a param/local of that function.
    global_sites = collections.defaultdict(lambda: {'global_stmt': [], 'load_funcs': [], 'store_funcs': []})
    for n in assets_tree.body:
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)): continue
        params = {a.arg for a in list(n.args.posonlyargs) + list(n.args.args) + list(n.args.kwonlyargs)}
        if n.args.vararg: params.add(n.args.vararg.arg)
        if n.args.kwarg: params.add(n.args.kwarg.arg)
        locals_ = set(params)
        gstmt = set()
        aug = set()
        for sub in ast.walk(n):
            if isinstance(sub, ast.Global): gstmt.update(sub.names)
            if isinstance(sub, ast.AugAssign) and isinstance(sub.target, ast.Name): aug.add(sub.target.id)
        for sub in ast.walk(n):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store) and sub.id not in aug and sub.id not in gstmt: locals_.add(sub.id)
        locals_.update(gstmt)
        for g in gstmt:
            if g in top_assigns: global_sites[g]['global_stmt'].append(n.name + '@' + str(n.lineno))
        locals_ -= gstmt
        loads, stores = set(), set()
        for sub in ast.walk(n):
            if isinstance(sub, ast.Name) and sub.id in top_assigns and sub.id not in locals_:
                (loads if isinstance(sub.ctx, ast.Load) else stores).add(sub.id)
            if isinstance(sub, ast.AugAssign) and isinstance(sub.target, ast.Name) and sub.target.id in top_assigns and sub.target.id not in locals_:
                stores.add(sub.target.id)
        for g in loads: global_sites[g]['load_funcs'].append(n.name + '@' + str(n.lineno))
        for g in stores: global_sites[g]['store_funcs'].append(n.name + '@' + str(n.lineno))
    shared = {g: {'assign_lines': top_assigns[g], 'global_stmt_funcs': sorted(set(v['global_stmt'])), 'load_funcs': sorted(set(v['load_funcs'])), 'store_funcs': sorted(set(v['store_funcs']))} for g, v in sorted(global_sites.items())}
    png = {g: shared.get(g) for g in ('_PNG_CACHE_CAP', '_png_cache', '_png_cache_bytes')}
    runner = (TOOLS / 'run_suites_parallel.sh').read_text()
    exp = dict(re.findall(r'(assets|engine|sdl|viewer|blk0)\)\s*echo (\d+)', runner.split('expected_count()')[1].split('}')[0])) if 'expected_count()' in runner else {}
    test_files = sorted(p.name for p in TOOLS.glob('test_*.py'))
    data = {'consumers': consumers, 'duplicate_top_level_defs': dups, 'top_level': {'function_defs': sum(len(v) for v in defs.values()), 'distinct_functions': len(defs), 'classes': sum(len(v) for v in classes.values()), 'distinct_classes': len(classes), 'top_level_assign_names': len(top_assigns)}, 'shared_globals': shared, 'png_globals': png, 'test_map': {'files': test_files, 'expected_counts': exp}}
    (OUTDIR / 'inventory.json').write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')
    md = ['# Phase 1 pre-step inventory', '', 'Generated by tools/phase1_inventory.py from tools/*.py AST (2026). Extends phase0_catalogue per plan pre-step.', '', '## Test map', '', f"files={test_files} expected_counts={exp}", '', '## Duplicate top-level defs', '']
    for k, v in sorted(dups.items()): md.append(f'- {k}: lines {v}')
    md += ['', '## Consumers (distinct assets.* / engine.assets.*)', '']
    for name, c in sorted(consumers.items()): md.append(f"- {name}: direct={c['direct_count']} chained={c['chained_count']} from_imports={c['from_assets_imports']} assigns={c['assets_assign_targets']}")
    md += ['', '## PNG shared globals', '']
    for g, v in png.items(): md.append(f'- {g}: {json.dumps(v)}')
    md += ['', f"Shared globals (top-level assigns referenced in function bodies): {len(shared)} names; full detail in inventory.json.", '']
    (OUTDIR / 'INVENTORY.md').write_text('\n'.join(md))
    print('consumers:', {k: (v['direct_count'], v['chained_count']) for k, v in consumers.items()})
    print('dups:', dups)
    print('top_level:', data['top_level'])
    print('shared_globals:', len(shared))
    print('png CAP:', png['_PNG_CACHE_CAP'])
    print('test_map:', data['test_map'])

if __name__ == '__main__': main()
