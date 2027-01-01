#!/usr/bin/env python3
"""Phase 0 catalogue extractor A (AST). Implements pinned definitions in
INTEGRATION_PLAN_DRAFT.md Phase 0. Usage: python3 -B tools/phase0_extract_a.py
Writes phase0_catalogue/catalogue_a.json and prints the gated counts."""
import ast, collections, hashlib, json, re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / 'tools' / 'assets.py'
TEST = ROOT / 'tools' / 'test_assets.py'
TRIAGE = ROOT / 'TRIAGE.md'
EXE = next(ROOT.glob('Jogo original/**/Ei.exe'))
OUT = ROOT / 'phase0_catalogue' / 'catalogue_a.json'

def ann_base(a):
    if a is None: return ''
    if isinstance(a, ast.Name): return a.id
    if isinstance(a, ast.Subscript): return ann_base(a.value)
    if isinstance(a, ast.BinOp): return ann_base(a.left)
    if isinstance(a, ast.Attribute): return a.attr
    return ''

def params(f):
    a = f.args
    return list(a.posonlyargs) + list(a.args) + list(a.kwonlyargs)

def usage_ops(f, pname):
    ops = set()
    class V(ast.NodeVisitor):
        def visit_FunctionDef(self, node):
            if node is not f and pname in {p.arg for p in params(node)}:
                return
            self.generic_visit(node)
        visit_AsyncFunctionDef = visit_FunctionDef
        def visit_Call(self, node):
            fn = node.func
            if isinstance(fn, ast.Name):
                if fn.id == pname: ops.add('called')
                if fn.id in ('iter','next','list','tuple','bytearray') and node.args and isinstance(node.args[0], ast.Name) and node.args[0].id == pname: ops.add('list')
                if fn.id == 'dict' and node.args and isinstance(node.args[0], ast.Name) and node.args[0].id == pname: ops.add('dict')
            if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name) and fn.value.id == pname:
                if fn.attr in ('get','items','keys','values','copy'): ops.add('dict')
                if fn.attr in ('append','extend','insert'): ops.add('list')
            self.generic_visit(node)
        def visit_Subscript(self, node):
            if isinstance(node.value, ast.Name) and node.value.id == pname:
                ops.add('store' if isinstance(node.ctx, ast.Store) else 'list')
            self.generic_visit(node)
        def visit_comprehension(self, node):
            if isinstance(node.iter, ast.Name) and node.iter.id == pname: ops.add('list')
            self.generic_visit(node)
    V().visit(f)
    return ops

def classify(f, p, ops):
    ab = ann_base(p.annotation)
    if ab == 'dict': return 'dict'
    if ab == 'str': return 'str'
    if ab == 'bool': return 'bool'
    if 'called' in ops: return 'called'
    if 'dict' in ops: return 'dict'
    if 'store' in ops: return 'workspace'
    if ab in ('list','bytes') or 'list' in ops: return 'list'
    if p.arg.endswith('_bits') and ab == 'int': return 'intbits'
    return 'value'

def main():
    tree = ast.parse(SRC.read_text())
    funcs = [n for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef, ast.AsyncFunctionDef))]
    decl = []  # (func, param)
    for f in funcs:
        for p in params(f):
            decl.append((f,p))
    tierA = [(f,p) for f,p in decl if 'seam' in p.arg]
    nonseam = [(f,p) for f,p in decl if 'seam' not in p.arg]
    def ident(f,p): return f"{f.name}:{p.arg}@{p.lineno}"
    def tier_of(f,p):
        ops = usage_ops(f, p.arg) if False else None
        return ops
    # name tiers (pairwise assignment by first-match in pinned order)
    tiers = {'suffix':[], 'intbits':[], 'dictann':[], 'dictuse':[], 'called':[], 'recordbits':[]}
    overlaps = []
    for f,p in nonseam:
        hits = []
        if p.arg.endswith(('_result','_results','_ret','_rets')): hits.append('suffix')
        if p.arg.endswith('_bits') and ann_base(p.annotation)=='int': hits.append('intbits')
        if p.arg=='record_bits' and ann_base(p.annotation)=='list': hits.append('recordbits')
        if ann_base(p.annotation)=='dict': hits.append('dictann')
        elif ann_base(p.annotation)=='' and 'dict' in usage_ops(f,p.arg): hits.append('dictuse')
        if 'called' in usage_ops(f,p.arg): hits.append('called')
        if len(hits)>1: overlaps.append((ident(f,p),hits))
        if hits: tiers[hits[0]].append((f,p))
    # op inventory + classifier (descriptive) over all decls
    classes = collections.Counter()
    opinv = {}
    for f,p in decl:
        ops = usage_ops(f,p.arg)
        opinv[ident(f,p)] = {'ann_base': ann_base(p.annotation), 'called':'called' in ops, 'dictuse':'dict' in ops, 'store':'store' in ops, 'listuse':('list' in ops) or ann_base(p.annotation) in ('list','bytes'), 'intbitsname': p.arg.endswith('_bits')}
        if 'seam' not in p.arg:
            classes[classify(f,p,ops)] += 1
    # twins: maximal hex runs >=6, per-run last6, deduped by distinct def name
    runre = re.compile(r'[0-9a-f]{6,}')
    groups = collections.defaultdict(set)
    for f in funcs:
        for m in runre.finditer(f.name):
            groups[m.group(0)[-6:]].add(f.name)
    twins = {k: sorted(v) for k,v in sorted(groups.items()) if len(v)>1}
    # thunks
    thunks = sorted({int(m.group(1),16) for f in funcs for m in [re.fullmatch(r'sprite_fn([0-9a-f]+)', f.name)] if m and 0x45b274 <= int(m.group(1),16) < 0x45b5b5})
    # test-side seam kwargs
    ttree = ast.parse(TEST.read_text())
    tparams = [p for n in ast.walk(ttree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) for p in params(n) if 'seam' in p.arg]
    tkwargs = [kw.arg for n in ast.walk(ttree) if isinstance(n, ast.Call) for kw in n.keywords if kw.arg and 'seam' in kw.arg]
    # return-site inventory for dict-carrier functions (classifier dict params)
    carrier_funcs = []
    seen=set()
    for f,p in decl:
        if 'seam' not in p.arg and classify(f,p,usage_ops(f,p.arg))=='dict' and f.name not in seen:
            seen.add(f.name); carrier_funcs.append(f)
    sites=[]
    for f in carrier_funcs:
        assigns=[]  # (lineno, varname, keyslist|None-for-dyncomp)
        for n in ast.walk(f):
            if isinstance(n, ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0], ast.Name):
                if isinstance(n.value, ast.Dict): assigns.append((n.lineno, n.targets[0].id, [ast.unparse(k) if k is not None else '**' for k in n.value.keys]))
                elif isinstance(n.value, ast.DictComp): assigns.append((n.lineno, n.targets[0].id, None))
        for n in ast.walk(f):
            if not isinstance(n, ast.Return) or n.value is None: continue
            v=n.value; present=None; dyn=False; varname=None
            if isinstance(v, ast.Dict):
                present=[]; 
                for k in v.keys:
                    if k is None: dyn=True
                    else: present.append(ast.unparse(k))
            elif isinstance(v, ast.DictComp):
                present=[]; dyn=True
            elif isinstance(v, ast.Name):
                varname=v.id; best=None
                for (ln,vn,keys) in assigns:
                    if vn==varname and ln < n.lineno: best=(ln,keys)
                if best is None: continue
                present=list(best[1]) if best[1] is not None else []
                dyn = best[1] is None
                for sub in ast.walk(f):
                    if isinstance(sub, ast.Assign) and sub.lineno>n.lineno: continue
                    tgts = sub.targets if isinstance(sub, ast.Assign) else ([sub.target] if isinstance(sub,(ast.AugAssign,)) else [])
                    for t in tgts:
                        if isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name) and t.value.id==varname and sub.lineno < n.lineno:
                            if isinstance(t.slice, ast.Constant): present.append(ast.unparse(t.slice))
                            else: dyn=True
            else: continue
            sites.append({'func':f.name,'line':n.lineno,'keys':sorted(set(present)),'dynamic':dyn})
    sites.sort(key=lambda s:(s['func'],s['line']))
    # VMA index: TRIAGE parse + objdump
    tri = TRIAGE.read_text()
    pats = [r'@0x([0-9a-fA-F]{6})(?![0-9a-fA-F])', r'@([0-9a-fA-F]{6})(?![0-9a-fA-F])', r'\bFUN_([0-9a-f]{6})(?![0-9a-f])', r'\bFn([0-9a-f]{6})(?![0-9a-f])', r'\[(?:0x)?([0-9a-f]{6})\]', r'(?<![0-9a-f])0x([0-9a-f]{6})(?![0-9a-f])']
    idx=set()
    for pat in pats:
        idx |= {int(x,16) for x in re.findall(pat, tri)}
    for line in tri.splitlines():
        if line.lstrip().startswith('#'):
            idx |= {int(x,16) for x in re.findall(r'(?<![0-9a-f])(?:0x)?([0-9a-f]{6})(?![0-9a-f])', line)}
    for line in tri.splitlines():
        idx |= {int(x,16) for x in re.findall(r'[A-Za-z0-9_]*_([0-9a-f]{6})(?![0-9a-f])', line)}
    out = subprocess.run(['objdump','-d',str(EXE)], capture_output=True, text=True).stdout
    instr=set(); branch=set()
    for line in out.splitlines():
        m=re.match(r'\s*([0-9a-f]+):', line)
        if not m or '\t' not in line: continue
        segs=line.split('\t')
        if len(segs)<3: continue
        instr.add(int(m.group(1),16))
        tail=segs[-1].strip()
        parts=tail.split(None,1)
        if len(parts)==2 and re.fullmatch(r'(call|j[a-z]+|loop\w*)', parts[0]) and not parts[1].startswith('*'):
            tm=re.search(r'(?<![0-9a-fA-F])0x([0-9a-fA-F]+)', parts[1])
            if tm: branch.add(int(tm.group(1),16))
    lo,hi=0x401000,0x45b600
    obj = {a for a in instr|branch if lo<=a<hi}
    index = idx | obj
    twin_keys = {int(k,16) for k in twins}
    data = {
        'tierA_seam': {'distinct': len({p.arg for f,p in tierA}), 'decl': len(tierA), 'seam_prefix_decl': sum(1 for f,p in tierA if p.arg.startswith('seam_'))},
        'ann_baseline_tierA': dict(collections.Counter((ann_base(p.annotation) or 'noann') for f,p in tierA)),
        'name_tiers': {k:{'distinct':len({p.arg for f,p in v}),'decl':len(v),'members':sorted(ident(f,p) for f,p in v)} for k,v in tiers.items()},
        'name_tier_overlaps': overlaps,
        'name_union': {'distinct': len({p.arg for v in tiers.values() for f,p in v}), 'decl': sum(len(v) for v in tiers.values())},
        'priority_classes_nonseam_decl': dict(classes),
        'op_inventory': opinv,
        'twins': {'groups_gt1': len(twins), 'groups': twins},
        'thunks_in_range': len(thunks),
        'test_side': {'seam_param_decls': len(tparams), 'seam_kwargs_distinct': len(set(tkwargs)), 'seam_kwargs_total': len(tkwargs), 'kwargs': sorted(set(tkwargs))},
        'return_sites': sites,
        'return_site_count': len(sites),
        'dict_carrier_funcs': sorted(seen),
        'vma_index': {'size': len(index), 'triage_size': len(idx), 'objdump_size': len(obj), 'twin_coverage': len(twin_keys & index), 'twin_total': len(twin_keys), 'examples_present': {hex(x): x in index for x in (0x427368,0x44c1f8,0x4620e4,0x471608,0x4620dc,0x465d50)}},
    }
    canon = json.dumps(data, sort_keys=True).encode()
    data['sha256'] = hashlib.sha256(canon).hexdigest()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, indent=1, sort_keys=True))
    print('TierA', data['tierA_seam'])
    print('ann', data['ann_baseline_tierA'])
    print('name_union', data['name_union'])
    for k,v in tiers.items(): print(k, v and len({p.arg for f,p in v}), len(v))
    print('priority_classes', dict(classes))
    print('twins', len(twins), 'thunks', len(thunks), 'testside', data['test_side'])
    print('return_sites', len(sites), 'carriers', len(carrier_funcs))
    print('vma', data['vma_index'])
    print('sha256', data['sha256'])

if __name__=='__main__': main()
