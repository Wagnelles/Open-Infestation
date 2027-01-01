#!/usr/bin/env python3
"""Phase 1 move tool: extract top-level statements assigned to one
subsystem (phase1_inventory/subsystem_map.json) from assets_core.py
into a new sibling submodule, qualifying bare references to names
defined in other submodules as `modname.name` (scope-aware AST
splice; line counts preserved). Usage:
  python3 -B tools/phase1_move.py <subsystem> <module_file> [--dry-run]"""
import ast, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / 'tools'
CORE = TOOLS / 'assets_core.py'
MAP = ROOT / 'phase1_inventory' / 'subsystem_map.json'
SUBSYSTEM_MODULES = {'core': 'assets_core', 'float': 'assets_float',
                     'thread': 'assets_thread', 'codecs': 'assets_codecs',
                     'heap': 'assets_heap', 'crt': 'assets_crt',
                     'engine': 'assets_engine'}
HEADER_END_MARKER = "import blk0  # noqa: E402"

def bound_names(node, stop_at_nested=True):
    names = set()
    class V(ast.NodeVisitor):
        def visit_FunctionDef(self, n):
            names.add(n.name)
            if stop_at_nested: return
            self.generic_visit(n)
        visit_AsyncFunctionDef = visit_FunctionDef
        def visit_ClassDef(self, n):
            names.add(n.name)
            if stop_at_nested: return
            self.generic_visit(n)
        def visit_Lambda(self, n):
            if stop_at_nested: return
            self.generic_visit(n)
        def visit_Name(self, n):
            if isinstance(n.ctx, (ast.Store, ast.Del)): names.add(n.id)
        def visit_Import(self, n):
            for a in n.names: names.add((a.asname or a.name).split('.')[0])
        def visit_ImportFrom(self, n):
            for a in n.names: names.add(a.asname or a.name)
        def visit_ExceptHandler(self, n):
            if n.name: names.add(n.name)
            self.generic_visit(n)
        def visit_MatchAs(self, n):
            if n.name: names.add(n.name)
            self.generic_visit(n)
        def visit_MatchStar(self, n):
            if n.name: names.add(n.name)
            self.generic_visit(n)
        def visit_MatchMapping(self, n):
            if n.rest: names.add(n.rest)
            self.generic_visit(n)
        def _visit_comp(self, n, vals):
            # comprehension targets bind in comp scope, NOT enclosing:
            # skip targets; walrus targets in iter/ifs/elt bind enclosing
            # scope and are collected via visit_Name there.
            for g in n.generators:
                self.visit(g.iter)
                for c in g.ifs: self.visit(c)
            for v in vals: self.visit(v)
        def visit_ListComp(self, n): self._visit_comp(n, (n.elt,))
        def visit_SetComp(self, n): self._visit_comp(n, (n.elt,))
        def visit_GeneratorExp(self, n): self._visit_comp(n, (n.elt,))
        def visit_DictComp(self, n): self._visit_comp(n, (n.key, n.value))
    V().visit(node)
    return names

def scope_locals(func):
    args = func.args
    names = {a.arg for a in list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs)}
    if args.vararg: names.add(args.vararg.arg)
    if args.kwarg: names.add(args.kwarg.arg)
    for _s in func.body: names |= bound_names(_s)
    globals_decl = set()
    class _GV(ast.NodeVisitor):
        def visit_FunctionDef(self, n): return
        visit_AsyncFunctionDef = visit_FunctionDef
        def visit_Lambda(self, n): return
        def visit_ClassDef(self, n): return
        def visit_Global(self, n): globals_decl.update(n.names)
    _gv = _GV()
    for _s in func.body: _gv.visit(_s)
    names -= globals_decl
    return names, globals_decl

def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    dry = '--dry-run' in sys.argv
    subsystem, module_file = args[0], args[1]
    modname = module_file[:-3] if module_file.endswith('.py') else module_file
    data = json.loads(MAP.read_text())
    rows = data['statements']
    # name -> CURRENT defining module: parse existing provider files
    # (core + already-moved submodules). Future subsystem labels do NOT
    # retarget names still resident in core (incremental moves).
    name_to_module = {}
    for _mn in sorted(set(SUBSYSTEM_MODULES.values())):
        if _mn == modname: continue
        _p = TOOLS / (_mn + '.py')
        if not _p.exists(): continue
        for _n in ast.parse(_p.read_text()).body:
            _names = []
            if isinstance(_n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)): _names = [_n.name]
            elif isinstance(_n, ast.Assign): _names = [t.id for t in _n.targets if isinstance(t, ast.Name)]
            elif isinstance(_n, ast.AnnAssign) and isinstance(_n.target, ast.Name): _names = [_n.target.id]
            for _nm in _names: name_to_module.setdefault(_nm, _mn)
    # target module overrides map label 'subsystem' for moved batch
    moved_rows = [r for r in rows if r['subsystem'] == subsystem and r['kind'] in ('FunctionDef','AsyncFunctionDef','ClassDef','Assign','AnnAssign')]
    moved_names = {nm.strip() for r in moved_rows for nm in r['name'].split(',') if nm.strip()}
    for nm in moved_names: name_to_module[nm] = modname
    text = CORE.read_text()
    lines = text.splitlines()
    tree = ast.parse(text)
    stmt_by_start = {n.lineno: n for n in tree.body}
    # adjust start for decorators
    def stmt_start(n):
        ds = getattr(n, 'decorator_list', None)
        return min([d.lineno for d in ds] + [n.lineno]) if ds else n.lineno
    by_start = {stmt_start(n): n for n in tree.body}
    # cross-module top-level refs audit for moved statements
    problems = []
    for r in moved_rows:
        for ref in r['top_refs']:
            tm = name_to_module.get(ref)
            if tm and tm != modname:
                problems.append(f"{r['name']}@{r['start']} top_ref {ref} -> {tm}")
    print(f"batch {subsystem} -> {module_file}: {len(moved_rows)} statements, names={len(moved_names)}")
    print('top-level cross refs (must be empty):', problems[:20], '... total', len(problems))
    if problems and not dry: print('ABORT: resolve top refs first'); return
    if dry: print('DRY RUN ok'); return
    # edits per statement with its own current module label
    all_edits = []
    for n in tree.body:
        st = stmt_start(n)
        row = next((r for r in rows if r['start'] == st), None)
        cur_mod = modname if (row and row['subsystem'] == subsystem) else 'assets_core'
        all_edits.extend(statement_edits(n, name_to_module, cur_mod))
    # global-stmt pruning edits
    for n in ast.walk(tree):
        if isinstance(n, ast.Global):
            st_row = None
            keep = [nm for nm in n.names if name_to_module.get(nm) in (None,)]
            # kept if defined nowhere or in same module as enclosing top stmt: handled in statement_edits via module context lost here; do per-statement below
            pass
    # apply edits grouped by line reverse col
    by_line = {}
    for (ln, c1, c2, repl) in all_edits: by_line.setdefault(ln, []).append((c1, c2, repl))
    new_lines = list(lines)
    for ln, eds in by_line.items():
        line = new_lines[ln-1]
        b = line.encode('utf-8')
        for c1, c2, repl in sorted(eds, reverse=True):
            b = b[:c1] + repl.encode('utf-8') + b[c2:]
        new_lines[ln-1] = b.decode('utf-8')
    # prune cross-module globals in Global stmts (textual per statement module)
    new_lines = prune_globals(tree, new_lines, name_to_module, rows, subsystem, modname)
    # extract moved segments from transformed text
    seg_texts = []
    for r in moved_rows:
        seg_texts.append('\n'.join(new_lines[r['start']-1:r['end']]))
    # blank out moved segments in core
    core_lines = list(new_lines)
    for r in moved_rows:
        for i in range(r['start']-1, r['end']): core_lines[i] = ''
    # headers
    header = []
    for i, l in enumerate(lines[:80]):
        header.append(l)
        if HEADER_END_MARKER in l: break
    sib_imports = [f"import {m}" for m in sorted(set(SUBSYSTEM_MODULES.values()) | {modname}) if m != modname]
    # only import siblings that already exist or core (future modules added later moves rewrite imports; missing file import would fail) -- handled by caller: edit sib_imports to existing files
    existing = sorted(set(SUBSYSTEM_MODULES.values()) | {modname})
    sib_imports = [f'import {m}' for m in existing if m != modname and (TOOLS / (m + '.py')).exists() or m == 'assets_core']
    if 'assets_core' not in sib_imports and modname != 'assets_core': sib_imports.append('import assets_core')
    new_mod_text = '\n'.join(header + [''] + sib_imports + ['from typing import NamedTuple', '', ''] + seg_texts) + '\n'
    (TOOLS / module_file).write_text(new_mod_text)
    # core: add sibling import after header marker line
    marker_idx = next(i for i, l in enumerate(core_lines) if HEADER_END_MARKER in l)
    core_lines.insert(marker_idx+1, f'import {modname}  # Phase 1 move: {subsystem}')
    CORE.write_text('\n'.join(core_lines) + ('\n' if text.endswith('\n') else ''))
    print(f"wrote {module_file} ({len(seg_texts)} segments) and pruned assets_core.py")
    # rewrite qualified assets_core.<moved> refs in already-moved siblings
    for _p in sorted(TOOLS.glob('assets_*.py')):
        if _p.name in (module_file, 'assets_core.py', 'assets.py'): continue
        _txt = _p.read_text(); _lines = _txt.splitlines(); _tree = ast.parse(_txt)
        _eds = []
        for _n in ast.walk(_tree):
            if isinstance(_n, ast.Attribute) and isinstance(_n.value, ast.Name) and _n.value.id == 'assets_core' and _n.attr in moved_names:
                _eds.append((_n.lineno, _n.col_offset, _n.end_col_offset, f'{modname}.{_n.attr}'))
        if not _eds: continue
        _by = {}
        for _ln, _c1, _c2, _repl in _eds: _by.setdefault(_ln, []).append((_c1, _c2, _repl))
        for _ln, _es in _by.items():
            _b = _lines[_ln-1].encode('utf-8')
            for _c1, _c2, _repl in sorted(_es, reverse=True): _b = _b[:_c1] + _repl.encode('utf-8') + _b[_c2:]
            _lines[_ln-1] = _b.decode('utf-8')
        if f'import {modname}' not in _txt:
            _mi = next((i for i, _l in enumerate(_lines) if HEADER_END_MARKER in _l), 0)
            _lines.insert(_mi+1, f'import {modname}')
        _p.write_text('\n'.join(_lines) + ('\n' if _txt.endswith('\n') else ''))
        print(f'rewrote {len(_eds)} sibling refs in {_p.name} -> {modname}') 

def statement_edits(stmt, name_to_module, cur_mod):
    edits = []
    # stack entries: (locals, globals_decl, is_class_scope). Class scope
    # is sequential (assigned-so-far set, mutated as body executes) and
    # invisible inside nested function/lambda/comprehension bodies
    # (except method decorators/defaults and comp outermost iter).
    def resolve(name, stack):
        for loc, gl, _isc, _kind in reversed(stack):
            if name in gl: return False
            if name in loc: return True
        return False
    def strip_class(stack):
        return [e for e in stack if not e[2]]
    def visit(node, stack):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            loc, _gl = scope_locals(node)
            for d in node.decorator_list: visit(d, stack)
            for d in list(node.args.defaults) + [x for x in node.args.kw_defaults if x]: visit(d, stack)
            for s in node.body: visit(s, stack + [(loc, _gl, False, 'func')])
            return
        if isinstance(node, ast.Lambda):
            loc = {a.arg for a in list(node.args.posonlyargs)+list(node.args.args)+list(node.args.kwonlyargs)}
            if node.args.vararg: loc.add(node.args.vararg.arg)
            if node.args.kwarg: loc.add(node.args.kwarg.arg)
            loc |= bound_names(node.body)
            for d in list(node.args.defaults)+[x for x in node.args.kw_defaults if x]: visit(d, stack)
            visit(node.body, strip_class(stack) + [(loc, set(), False, 'lambda')])
            return
        if isinstance(node, ast.ClassDef):
            outer = strip_class(stack)
            for d in node.decorator_list: visit(d, stack)
            for b in node.bases: visit(b, stack)
            for k in node.keywords: visit(k.value, stack)
            assigned = set()
            for s in node.body:
                cs = outer + [(assigned, set(), True, 'class')]
                if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for d in s.decorator_list: visit(d, cs)
                    for d in list(s.args.defaults)+[x for x in s.args.kw_defaults if x]: visit(d, cs)
                    loc2, gl2 = scope_locals(s)
                    for b in s.body: visit(b, outer + [(loc2, gl2, False, 'func')])
                    assigned.add(s.name)
                elif isinstance(s, ast.ClassDef):
                    visit(s, cs)
                    assigned.add(s.name)
                else:
                    visit(s, cs)
                    assigned |= bound_names(s)
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            tlocs = [bound_names(g.target, stop_at_nested=False) for g in node.generators]
            stripped = strip_class(stack)
            for ki, g in enumerate(node.generators):
                if ki == 0:
                    visit(g.iter, stack)
                else:
                    prior = set().union(*tlocs[:ki]) if ki else set()
                    visit(g.iter, stripped + [(prior, set(), False, 'comp')])
            allloc = set().union(*tlocs) if tlocs else set()
            vals = (node.key, node.value) if isinstance(node, ast.DictComp) else (node.elt,)
            for v in vals: visit(v, stripped + [(allloc, set(), False, 'comp')])
            for g in node.generators:
                for c in g.ifs: visit(c, stripped + [(allloc, set(), False, 'comp')])
            return
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, (ast.Store, ast.Del)):
                # binding occurrence: binds innermost func/lambda scope;
                # qualify ONLY if global-declared there (true global store)
                _qual = False
                for _loc, _gl2, _isc2, _kind2 in reversed(stack):
                    if _kind2 in ('comp', 'class'): continue
                    _qual = node.id in _gl2
                    break
                if not _qual: return
            tm = name_to_module.get(node.id)
            if tm is None or tm == cur_mod: return
            if resolve(node.id, stack): return
            edits.append((node.lineno, node.col_offset, node.end_col_offset, f'{tm}.{node.id}'))
            return
        if isinstance(node, ast.Global): return
        for ch in ast.iter_child_nodes(node): visit(ch, stack)
    visit(stmt, [])
    return edits
def prune_globals(tree, lines, name_to_module, rows, subsystem, modname):
    row_by_start = {r['start']: r for r in rows}
    def stmt_start(n):
        ds = getattr(n, 'decorator_list', None)
        return min([d.lineno for d in ds] + [n.lineno]) if ds else n.lineno
    owner = {}
    for n in tree.body:
        st = stmt_start(n)
        r = row_by_start.get(st)
        cur = modname if (r and r['subsystem'] == subsystem) else 'assets_core'
        for sub in ast.walk(n):
            if isinstance(sub, ast.Global): owner[id(sub)] = cur
    for n in ast.walk(tree):
        if not isinstance(n, ast.Global): continue
        cur = owner.get(id(n), 'assets_core')
        keep = [nm for nm in n.names if name_to_module.get(nm) in (None, cur)]
        ln = n.lineno - 1
        indent = lines[ln][:n.col_offset]
        repl = ('global ' + ', '.join(keep)) if keep else 'pass'
        b = lines[ln].encode('utf-8')
        lines[ln] = (b[:n.col_offset] + repl.encode() + b[n.end_col_offset:]).decode('utf-8')
    return lines

if __name__ == '__main__': main()
