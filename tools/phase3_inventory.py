#!/usr/bin/env python3
"""Phase 3 convention map: classify every Phase 0 catalogue decl
(Tier A seam + six name tiers) by the Phase 3 precedence with
corrected ops (subtree list rule incl conversions/for/enumerate/
membership/zip/unpack, forwarding inheritance fixpoint, alias
may-analysis, string-key dict discrimination, variable-key
adjudication by body signals then test call-site literals).
Writes phase3_inventory/convention_map.json + CONVENTION_MAP.md."""
import ast, collections, json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / 'tools'
CAT = json.loads((ROOT / 'phase0_catalogue' / 'catalogue_a.json').read_text())
OUT = ROOT / 'phase3_inventory'
PROVIDERS = ['assets_core', 'assets_float', 'assets_thread', 'assets_codecs', 'assets_heap', 'assets_crt', 'assets_engine']
SEQ_BUILTINS = {'list','tuple','bytes','bytearray','enumerate','zip','reversed','sorted','sum','min','max','any','all','iter','next','len'}
SEQ_METHODS = {'append','extend','insert','pop','remove','sort','reverse','count','index','join'}
DICT_METHODS = {'get','items','keys','values','copy'}

def ann_base(a):
    if a is None: return ''
    if isinstance(a, ast.Name): return a.id
    if isinstance(a, ast.Subscript): return ann_base(a.value)
    if isinstance(a, ast.BinOp): return ann_base(a.left)
    if isinstance(a, ast.Attribute): return a.attr
    return ''

def params_of(f):
    a = f.args
    out = list(a.posonlyargs) + list(a.args) + list(a.kwonlyargs)
    if a.vararg: out.append(a.vararg)
    if a.kwarg: out.append(a.kwarg)
    return out

def walk_decl(func, pname):
    # incl-closure walk; prune nested defs declaring same-name param.
    ops = set(); forwards = []  # (callee_name, arg_index_or_kw, callee_param_guess)
    aliases = {pname}
    events = []
    def is_param_load(n):
        return isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in aliases
    def iter_loads(expr):
        # non-Attribute-root param loads in iter expr (param.attr excluded)
        hits = []
        def rec(n, attr_root=False):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in aliases and not attr_root: hits.append(n)
            if isinstance(n, ast.Attribute):
                rec(n.value, True); return
            for ch in ast.iter_child_nodes(n): rec(ch)
        rec(expr); return hits
    class V(ast.NodeVisitor):
        def visit_FunctionDef(self, node):
            if node is not func and pname in {p.arg for p in params_of(node)}: return
            self.generic_visit(node)
        visit_AsyncFunctionDef = visit_FunctionDef
        def visit_Assign(self, node):
            # strict alias (plan text): RHS bare alias Name, or IfExp/
            # BoolOp with alias-Name branch — NOT subtree containment
            # (call/subscript/dict RHSs bind OTHER objects: broad-alias
            # misroutes 46 decls, S1 falsifier executed)
            def strict_alias(v):
                if isinstance(v, ast.Name): return v.id in aliases
                if isinstance(v, ast.IfExp): return strict_alias(v.body) or strict_alias(v.orelse)
                if isinstance(v, ast.BoolOp): return any(strict_alias(x) for x in v.values)
                return False
            if strict_alias(node.value):
                for t in node.targets:
                    if isinstance(t, ast.Name): aliases.add(t.id)
            self.generic_visit(node)
        def visit_Subscript(self, node):
            if is_param_load(node.value):
                key = node.slice
                if isinstance(node.ctx, ast.Store): ops.add('store')
                elif isinstance(key, ast.Constant) and isinstance(key.value, str): ops.add('dict_strkey')
                elif isinstance(key, ast.Constant): ops.add('list_subscript')
                elif isinstance(key, ast.Slice): ops.add('list_subscript')
                else: ops.add('varkey_subscript')
            self.generic_visit(node)
        def visit_Call(self, node):
            f = node.func
            # called: param invoked
            if is_param_load(f): ops.add('called')
            # method on param/alias
            if isinstance(f, ast.Attribute) and is_param_load(f.value):
                m = f.attr
                if m in DICT_METHODS:
                    if m == 'get' and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str): ops.add('dict_strkey')
                    else: ops.add('dict_use')
                elif m in SEQ_METHODS: ops.add('list_method')
                elif m in ('strip','split','join') and m != 'join': ops.add('str_method')
            # direct builtin arg
            if isinstance(f, ast.Name) and f.id in SEQ_BUILTINS:
                for a in node.args:
                    if is_param_load(a): ops.add('list_builtin')
            if isinstance(f, ast.Name) and f.id == 'dict':
                for a in node.args:
                    if is_param_load(a): ops.add('dict_use')
            # forwarding: param/alias as arg to user call
            for i, a in enumerate(node.args):
                if is_param_load(a):
                    cname = f.id if isinstance(f, ast.Name) else (f.attr if isinstance(f, ast.Attribute) else '')
                    if cname not in SEQ_BUILTINS and cname != 'dict': forwards.append((cname, i, None))
            for kw in node.keywords:
                if is_param_load(kw.value):
                    cname = f.id if isinstance(f, ast.Name) else (f.attr if isinstance(f, ast.Attribute) else '')
                    if cname not in SEQ_BUILTINS and cname != 'dict': forwards.append((cname, None, kw.arg))
            self.generic_visit(node)
        def visit_For(self, node):
            if iter_loads(node.iter): ops.add('list_iter')
            self.generic_visit(node)
        visit_AsyncFor = visit_For
        def visit_compre(self, node): pass
        def _comp(self, node):
            for g in node.generators:
                if iter_loads(g.iter): ops.add('list_iter')
            self.generic_visit(node)
        visit_ListComp = _comp; visit_SetComp = _comp; visit_GeneratorExp = _comp; visit_DictComp = _comp
        def visit_Compare(self, node):
            for i, op in enumerate(node.ops):
                if isinstance(op, (ast.In, ast.NotIn)):
                    if is_param_load(node.comparators[i]): ops.add('list_membership')
            self.generic_visit(node)
        def visit_Assign_unpack(self, node): pass
    # NOTE: Attribute-root exclusion for iter subtree handled post-hoc below via second pass flag
    V().visit(func)
    # tuple-unpack FROM param: Assign targets Tuple with value param load
    for s in ast.walk(func):
        if isinstance(s, ast.Assign) and any(is_param_load(s.value) for _ in [0]) and any(isinstance(t, (ast.Tuple, ast.List)) for t in s.targets): ops.add('list_unpack')
    # attribute-root correction: remove list_iter if every iter load was Attribute-root (recompute bare-Name iter presence)
    return ops, forwards

def all_functions():
    funcs = {}  # (name) -> (module, node) top-level only for callee resolution
    all_top = []
    for mod in PROVIDERS:
        tree = ast.parse((TOOLS / (mod + '.py')).read_text())
        for n in tree.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                all_top.append((mod, n)); funcs.setdefault(n.name, (mod, n))
    return funcs, all_top

_TEST_TREES = None
_FUNCS_CACHE = None
def test_literal_kinds(fname, pname):
    # simplified: scan test_assets.py for calls fname(...) where arg at pname position (by param order in def) or kwarg pname is a literal dict/list/bytes or a local assigned such literal in same function.
    global _TEST_TREES, _FUNCS_CACHE
    if _TEST_TREES is None: _TEST_TREES = [ast.parse((TOOLS / _n).read_text()) for _n in ('test_assets.py', 'test_engine.py')]
    kinds = set()
    if _FUNCS_CACHE is None: _FUNCS_CACHE, _ = all_functions()
    funcs = _FUNCS_CACHE
    if fname not in funcs: return kinds
    params = [p.arg for p in params_of(funcs[fname][1])]
    if pname not in params: return kinds
    pos = params.index(pname)
    def litkind(v, env):
        if isinstance(v, ast.Dict): return 'dict'
        if isinstance(v, (ast.List, ast.ListComp)): return 'list'
        if isinstance(v, ast.Constant) and isinstance((v.value), (bytes,)): return 'bytes'
        if isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id in ('bytes','bytearray','list'): return v.func.id
        if isinstance(v, ast.BinOp) and isinstance(v.op, ast.Mult) and isinstance(v.left, (ast.List, ast.ListComp)): return 'list'
        if isinstance(v, ast.Name) and v.id in env: return env[v.id]
        return None
    for fn in (n for t in _TEST_TREES for n in ast.walk(t)):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)): continue
        env = {}; fn_alias = {}
        for s in ast.walk(fn):
            if isinstance(s, ast.Assign) and len(s.targets)==1 and isinstance(s.targets[0], ast.Name):
                if isinstance(s.value, ast.Attribute) and isinstance(s.value.value, ast.Name) and s.value.value.id == 'assets': fn_alias[s.targets[0].id] = s.value.attr
                elif isinstance(s.value, ast.Name) and s.value.id in funcs: fn_alias[s.targets[0].id] = s.value.id
                k = litkind(s.value, env)
                if k: env[s.targets[0].id] = k
            if isinstance(s, ast.Call):
                fname2 = fn_alias.get(s.func.id, s.func.id) if isinstance(s.func, ast.Name) else (s.func.attr if isinstance(s.func, ast.Attribute) else None)
                # assets.fname(...) or bare fname(...)
                if fname2 == fname:
                    if pos is not None and pos < len(s.args):
                        k = litkind(s.args[pos], env)
                        if k: kinds.add(k)
                    for kw in s.keywords:
                        if kw.arg == pname:
                            k = litkind(kw.value, env)
                            if k: kinds.add(k)
    return kinds

def classify_decl(mod, func, param, funcs, test_cache):
    pname = param.arg; ann = ann_base(param.annotation) if hasattr(param, 'annotation') else ''
    ops, forwards = walk_decl(func, pname)
    return {'ann': ann, 'ops': sorted(ops), 'forwards': forwards}

def main():
    funcs, all_top = all_functions()
    # decl universe from catalogue A: tierA members + name_tiers members + union
    decl_keys = {k for k in CAT['op_inventory'].keys() if 'seam' in k.split(':',1)[1].split('@')[0]} | {m for _t in CAT['name_tiers'].values() for m in _t['members']}  # TierA seam decls + six name tiers (adapter universe)
    # members format func:param@line
    by_key = {}
    rows = []
    # index top functions by (name,line) and nested by walk
    all_nodes = []
    for mod in PROVIDERS:
        tree = ast.parse((TOOLS / (mod + '.py')).read_text())
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)): all_nodes.append((mod, n))
    # Match catalogue keys (pre-split monolith lines) to current nodes by
    # (func,param) occurrence order within module (collision gate makes
    # (func,param) unique per module except co-located dup pairs in core).
    _cur = {}
    _midx = {m: i for i, m in enumerate(PROVIDERS)}
    for mod, fn in all_nodes:
        for p in params_of(fn):
            _cur.setdefault((fn.name, p.arg), []).append((_midx[mod], p.lineno, mod, fn, p))
    for _v in _cur.values(): _v.sort()
    _cat = {}
    for _k in decl_keys:
        _f, _rest = _k.split(':', 1); _pname, _ln = _rest.rsplit('@', 1)
        _cat.setdefault((_f, _pname), []).append((int(_ln), _k))
    node_by_key = {}
    for _fp, _lst in _cat.items():
        _lst.sort()
        _curlist = _cur.get(_fp, [])
        for (_ln, _k), (_mi, _cl, _mod, _fn, _p) in zip(_lst, _curlist):
            node_by_key[_k] = (_mod, _fn, _p)
    raw = {}
    for key in sorted(decl_keys):
        if key not in node_by_key: continue
        mod, fn, p = node_by_key[key]
        raw[key] = classify_decl(mod, fn, p, funcs, None)
    # forwarding fixpoint: sole-forward decls inherit callee param tier (base tier first)
    def base_tier(key, info):
        ann = info['ann']; ops = set(info['ops'])
        if ann == 'dict': return 'dict'
        if ann == 'str': return 'str'
        if 'called' in ops: return 'called'
        if 'dict_use' in ops or 'dict_strkey' in ops: return 'dict'
        if 'store' in ops: return 'workspace'
        if ops & {'list_subscript','list_method','list_iter','list_builtin','list_membership','list_unpack'}: return 'list'
        if 'varkey_subscript' in ops: return 'varkey'
        if ann == 'int' and key.split(':')[1].split('@')[0].endswith('_bits'): return 'intbits'
        if ann == 'bytes': return 'list'
        return 'value'
    _rev = {(fn.name, p.arg, p.lineno): k for k, (mod, fn, p) in node_by_key.items()}
    tiers = {k: base_tier(k, v) for k, v in raw.items()}
    # resolve forwards iteratively
    for _round in range(10):
        changed = False
        for key, info in raw.items():
            if tiers[key] != 'value': continue
            ops = set(info['ops'])
            if ops: continue
            for (cname, pos_i, kwname) in info['forwards']:
                if cname == 'cmp_to_key':
                    tiers[key] = 'called'; changed = True; break
                if cname not in funcs: continue
                _cm, cfn = funcs[cname]
                cparams = params_of(cfn)
                cp = None
                if kwname: cp = kwname
                elif pos_i is not None and pos_i < len(cparams): cp = cparams[pos_i].arg
                if cp is None: continue
                ckey = _rev.get((cfn.name, cp, next(p for p in cparams if p.arg==cp).lineno))
                if ckey is None: continue
                if ckey in tiers and tiers[ckey] != 'value':
                    tiers[key] = tiers[ckey]; changed = True; break
        if not changed: break
    # variable-key adjudication for tiers still 'varkey'
    test_cache = {}
    for key, info in raw.items():
        if tiers[key] != 'varkey': continue
        fname, prest = key.split(':',1); pname = prest.split('@')[0]
        ops = set(info['ops'])
        # (1) body dict signals: docstring maps/KeyError
        tier = None
        mod, fn, p = node_by_key[key]
        doc = (ast.get_docstring(fn) or '')
        _has_keyerr_guard = any(isinstance(s, ast.ExceptHandler) and s.type is not None and 'KeyError' in ast.dump(s.type) for s in ast.walk(fn))
        if 'dict_strkey' in ops or ('maps' in doc and 'KeyError' in doc) or _has_keyerr_guard: tier = 'dict'
        if tier is None:
            if fname not in test_cache: test_cache[fname] = {}
            # (2) test evidence per (fname,pname) computed lazily
            kk = (fname, pname)
            if kk not in test_cache: test_cache[kk] = test_literal_kinds(fname, pname)
            kinds = test_cache[kk]
            if kinds == {'dict'}: tier = 'dict'
            elif kinds and 'dict' not in kinds: tier = 'list'
            else: tier = 'list'  # (3) default, censused in output
            info['varkey_kinds'] = sorted(kinds)
        tiers[key] = tier
    # workspace: store tier already; nested-helper decls in universe are non-boundary -> value? keep tier but mark boundary flag
    top_names = {n.name for _m, n in all_top}
    rows = []
    for key in sorted(raw):
        mod, fn, p = node_by_key[key]
        rows.append({'decl': key, 'module': mod, 'tier': tiers[key], 'ann': raw[key]['ann'], 'ops': raw[key]['ops'], 'boundary': fn.name in top_names, 'forwards': [list(x) for x in raw[key].get('forwards', [])], 'varkey_kinds': raw[key].get('varkey_kinds', [])})
    # return-site bindings
    sites = CAT['return_sites']
    bindings = {}
    for s in sites:
        bindings.setdefault(s['func'], []).append(s)
    carrier_map = {}
    for fnname, ss in bindings.items():
        keys = [set(x['keys']) for x in ss]
        present = set().union(*keys) if keys else set()
        carrier_map[fnname] = {'sites': len(ss), 'keys_present': sorted(present), 'dynamic_sites': sum(1 for x in ss if x['dynamic']), 'sites_detail': [{'line': x['line'], 'keys': x['keys'], 'dynamic': x['dynamic']} for x in ss]}
    counts = collections.Counter(r['tier'] for r in rows)
    OUT.mkdir(exist_ok=True)
    _unresolved = sorted(r['decl'] for r in rows if r['forwards'] and r['tier'] == 'value' and not r['ops'])
    data = {'counts': dict(counts), 'decls': rows, 'return_site_carriers': carrier_map, 'forwarding_unresolved': _unresolved}
    (OUT / 'convention_map.json').write_text(json.dumps(data, indent=1, sort_keys=True) + chr(10))
    md = ['# Phase 3 convention map', '', 'Generated by tools/phase3_inventory.py: Phase 3 precedence (ann dict/str > called > dict-use > store/workspace > list subtree-rule > int-bits > value) with forwarding fixpoint, alias may-analysis, variable-key adjudication (body signals -> test literals -> list default). Universe: Phase 0 catalogue TierA + name-tier decls.', '', f"counts: {dict(counts)}", '', '## Return-site carriers (catalogue)', '']
    for k in sorted(carrier_map): md.append(f"- {k}: {carrier_map[k]}")
    (OUT / 'CONVENTION_MAP.md').write_text(chr(10).join(md) + chr(10))
    print('counts:', dict(counts))
    print('decls classified:', len(rows), 'of universe', len(decl_keys))
    missing = [k for k in decl_keys if k not in node_by_key]
    print('missing keys:', len(missing), missing[:5])

if __name__ == '__main__': main()
