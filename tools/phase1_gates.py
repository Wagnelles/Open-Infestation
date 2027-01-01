#!/usr/bin/env python3
"""Phase 1 per-move gates (AST + runtime, no suite runs):
collision (DEFINED-name sets intersected with runtime __dict__,
imports/dunders excluded), from-import ban over splitmods,
completeness consumer counts vs phase1_inventory baselines,
module-level alias ban in provider submodules. Exit 1 on any FAIL."""
import ast, collections, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / 'tools'
sys.path.insert(0, str(TOOLS))

def defined_names(tree):
    out = set()
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)): out.add(n.name)
        elif isinstance(n, ast.Assign):
            for t in n.targets:
                for sub in ast.walk(t):
                    if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store): out.add(sub.id)
        elif isinstance(n, ast.AnnAssign):
            for sub in ast.walk(n.target):
                if isinstance(sub, ast.Name): out.add(sub.id)
        elif isinstance(n, ast.For):
            for sub in ast.walk(n.target):
                if isinstance(sub, ast.Name): out.add(sub.id)
    return {x for x in out if not (x.startswith('__') and x.endswith('__'))}

def main():
    facade_src = (TOOLS / 'assets.py').read_text()
    providers = []
    for nm in ('assets_core', 'assets_float', 'assets_thread', 'assets_codecs', 'assets_heap', 'assets_crt', 'assets_engine'):
        if (TOOLS / (nm + '.py')).exists() and nm in facade_src: providers.append(nm)
    print('providers:', providers)
    fail = 0
    ast_defs = {}
    for nm in providers:
        ast_defs[nm] = defined_names(ast.parse((TOOLS / (nm + '.py')).read_text()))
    for i, a in enumerate(providers):
        for b in providers[i+1:]:
            inter = ast_defs[a] & ast_defs[b]
            if inter: print(f'COLLISION AST {a} x {b}: {sorted(inter)}'); fail = 1
    mods = {}
    for nm in providers:
        __import__(nm); mods[nm] = sys.modules[nm]
    for i, a in enumerate(providers):
        ra = set(mods[a].__dict__) & ast_defs[a]
        for b in providers[i+1:]:
            rb = set(mods[b].__dict__) & ast_defs[b]
            inter = ra & rb
            if inter: print(f'COLLISION RUNTIME {a} x {b}: {sorted(inter)}'); fail = 1
    splitmods = set(providers) | {'assets'}
    inv = json.loads((ROOT / 'phase1_inventory' / 'inventory.json').read_text())
    base = inv['consumers']
    for p in sorted(TOOLS.glob('*.py')):
        tree = ast.parse(p.read_text())
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and n.module in splitmods:
                print(f'FROM-IMPORT BAN {p.name}:{n.lineno} from {n.module} import ...'); fail = 1
        if p.name in base and p.name not in ('test_assets.py',):
            direct, chained = set(), set()
            for n in ast.walk(tree):
                if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == 'assets': direct.add(n.attr)
                if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Attribute) and n.value.attr == 'assets' and isinstance(n.value.value, ast.Name) and n.value.value.id == 'engine': chained.add(n.attr)
            b = base[p.name]
            if len(direct) != b['direct_count'] or len(chained) != b['chained_count']:
                print(f"COMPLETENESS {p.name}: direct {len(direct)}!={b['direct_count']} chained {len(chained)}!={b['chained_count']}"); fail = 1
    for nm in providers:
        tree = ast.parse((TOOLS / (nm + '.py')).read_text())
        for n in tree.body:
            if isinstance(n, ast.Assign) and isinstance(n.value, ast.Attribute) and isinstance(n.value.value, ast.Name) and n.value.value.id in splitmods:
                print(f'MODULE-LEVEL ALIAS {nm}.py:{n.lineno}'); fail = 1
    print('GATES', 'FAIL' if fail else 'OK')
    return fail

if __name__ == '__main__': raise SystemExit(main())
