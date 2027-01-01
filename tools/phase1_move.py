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
    V().visit(node)
    return names

def scope_locals(func):
    args = func.args
    names = {a.arg for a in list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs)}
    if args.vararg: names.add(args.vararg.arg)
    if args.kwarg: names.add(args.kwarg.arg)
    names |= bound_names(func)
    globals_decl = {nm for sub in ast.walk(func) if isinstance(sub, ast.Global) for nm in sub.names}
    names -= globals_decl
    return names, globals_decl

def collect_edits(tree, name_to_module, current_module, lines):
    edits = []  # (lineno, col, endcol, replacement)
    def resolve(name, stack, globals_stack):
        for sc in reversed(stack):
            if name in sc: return 'local'
        for gs in reversed(globals_stack):
            if name in gs: return 'global'
        return None
    def visit(node, stack, globals_stack, cur_mod):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            loc, gl = scope_locals(node)
            # decorators/defaults/annotations evaluated in enclosing scope
            for d in node.decorator_list: visit(d, stack, globals_stack, cur_mod)
            for d in list(node.args.defaults) + [x for x in node.args.kw_defaults if x]: visit(d, stack, globals_stack, cur_mod)
            stack2 = stack + [loc]
            for s in node.body: visit(s, stack2, globals_stack + [gl], cur_mod)
            return
        if isinstance(node, ast.Lambda):
            loc = {a.arg for a in list(node.args.posonlyargs) + list(node.args.args) + list(node.args.kwonlyargs)}
            if node.args.vararg: loc.add(node.args.vararg.arg)
            if node.args.kwarg: loc.add(node.args.kwarg.arg)
            loc |= bound_names(node, stop_at_nested=False) - {a.arg for a in list(node.args.posonlyargs) + list(node.args.args) + list(node.args.kwonlyargs)}
            for d in list(node.args.defaults) + [x for x in node.args.kw_defaults if x]: visit(d, stack, globals_stack, cur_mod)
            visit(node.body, stack + [loc], globals_stack, cur_mod)
            return
        if isinstance(node, ast.ClassDef):
            cloc = bound_names(node)
            for d in node.decorator_list: visit(d, stack, globals_stack, cur_mod)
            for b in node.bases: visit(b, stack, globals_stack, cur_mod)
            for k in node.keywords: visit(k.value, stack, globals_stack, cur_mod)
            for s in node.body:
                if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    visit(s, stack + [cloc] if False else stack, globals_stack, cur_mod)
                else:
                    visit(s, stack + [cloc], globals_stack, cur_mod)
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            loc = set()
            for g in node.generators: loc |= bound_names(g.target, stop_at_nested=False)
            inner = node.value if not isinstance(node, ast.DictComp) else (node.key, node.value)
            for g in node.generators: visit(g.iter, stack, globals_stack, cur_mod)
            if isinstance(inner, tuple):
                for x in inner: visit(x, stack + [loc], globals_stack, cur_mod)
            else: visit(inner, stack + [loc], globals_stack, cur_mod)
            for g in node.generators:
                for cond in g.ifs: visit(cond, stack + [loc], globals_stack, cur_mod)
            return
        if isinstance(node, ast.Name):
            nm = node.id
            target_mod = name_to_module.get(nm)
            if target_mod is None or target_mod == cur_mod: return
            r = resolve(nm, stack, globals_stack)
            if r == 'local': return
            edits.append((node.lineno, node.col_offset, node.end_col_offset, f'{target_mod}.{nm}'))
            return
        if isinstance(node, ast.Global):
            return
        for ch in ast.iter_child_nodes(node):
            visit(ch, stack, globals_stack, cur_mod)
    # module-level statements: no enclosing locals; segment module may differ per statement, handled by caller per statement
    return edits, visit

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
        _, visit = collect_edits(tree, name_to_module, cur_mod, lines)
        # visit single statement with empty stack (module scope) but globals handling inside funcs still works
        # collect_edits.visit uses closure edits list from its own call; redo inline:
        edits_local = []
        # monkey: reuse visit by capturing its edits via return trick not available; instead call helper below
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

def statement_edits(stmt, name_to_module, cur_mod):
    edits = []
    def resolve(name, stack):
        return any(name in sc for sc in stack)
    def visit(node, stack):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            loc, _gl = scope_locals(node)
            for d in node.decorator_list: visit(d, stack)
            for d in list(node.args.defaults) + [x for x in node.args.kw_defaults if x]: visit(d, stack)
            for s in node.body: visit(s, stack + [loc])
            return
        if isinstance(node, ast.Lambda):
            loc = {a.arg for a in list(node.args.posonlyargs)+list(node.args.args)+list(node.args.kwonlyargs)}
            if node.args.vararg: loc.add(node.args.vararg.arg)
            if node.args.kwarg: loc.add(node.args.kwarg.arg)
            for d in list(node.args.defaults)+[x for x in node.args.kw_defaults if x]: visit(d, stack)
            visit(node.body, stack+[loc])
            return
        if isinstance(node, ast.ClassDef):
            cloc = bound_names(node)
            for d in node.decorator_list: visit(d, stack)
            for b in node.bases: visit(b, stack)
            for k in node.keywords: visit(k.value, stack)
            for s in node.body:
                if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)): visit(s, stack)
                else: visit(s, stack+[cloc])
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            loc = set()
            for g in node.generators: loc |= bound_names(g.target, stop_at_nested=False)
            for g in node.generators: visit(g.iter, stack)
            vals = (node.key, node.value) if isinstance(node, ast.DictComp) else (node.elt,)
            for v in vals: visit(v, stack+[loc])
            for g in node.generators:
                for c in g.ifs: visit(c, stack+[loc])
            return
        if isinstance(node, ast.Name):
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
