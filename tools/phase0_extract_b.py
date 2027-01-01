#!/usr/bin/env python3
"""Extractor B (blind) for Phase 0 seam catalogue.

Implemented solely from INTEGRATION_PLAN_DRAFT.md Phase 0 pinned
definitions (the section from 'Phase 0 - Inventory' to 'Phase 1 -
Subsystem split') plus the lead's condensed specification.
Extractor A's script/output were never read.

Scope: models in tools/assets.py, test-side in tools/test_assets.py,
VMA index from TRIAGE.md UNION objdump -d of the read-only original
exe under 'Jogo original/'. Output: /tmp/p0b/catalogue_b.json
"""
import ast
import collections
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

BEGTEXT_LO = 0x401000
BEGTEXT_HI = 0x45b600  # exclusive; section size 0x5a600 from 0x401000
THUNK_LO = 0x45B274
THUNK_HI = 0x45B5B5  # exclusive
VMA_EXAMPLES = ['427368', '44c1f8', '4620e4', '471608', '4620dc', '465d50', '4206d0']
HEX6 = r'[0-9a-fA-F]{6}'
HEX_TAIL_GUARD = r'(?![0-9a-fA-F])'


def find_repo_root():
    cwd = Path.cwd()
    if (cwd / 'tools' / 'assets.py').is_file():
        return cwd
    return Path('/home/wagnelles/Documentos/Project Enemy Infestation 2')


def all_arg_nodes(func):
    """All parameter arg nodes of a FunctionDef, in declaration order."""
    args = func.args
    out = list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs)
    if args.vararg is not None:
        out.append(args.vararg)
    if args.kwarg is not None:
        out.append(args.kwarg)
    return out


def ann_base_of(arg_node):
    """Base name of a parameter annotation (None when unannotated).

    Subscripted annotations reduce to the base of the subscripted value
    (list[tuple] -> list); a BinOp annotation reduces to the base of its
    LEFT operand (list[str] | None -> list). Attribute annotations
    reduce to the final attribute (blk0.Entry -> Entry). Quoted string
    annotations are parsed and reduced the same way."""
    ann = arg_node.annotation
    if ann is None:
        return None
    node = ann
    while isinstance(node, ast.BinOp):
        node = node.left
    while isinstance(node, ast.Subscript):
        node = node.value
        while isinstance(node, ast.BinOp):
            node = node.left
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            parsed = ast.parse(node.value.strip(), mode='eval').body
        except (SyntaxError, ValueError):
            return None
        fake = ast.arg(arg='x', annotation=parsed)
        return ann_base_of(fake)
    return None


def param_names_of(func):
    return [a.arg for a in all_arg_nodes(func)]


def walk_pruned(root_func, param_name):
    """Yield every node in root_func's subtree (ALL-WALK incl. nested
    closures), pruning any nested FunctionDef/Lambda subtree that
    declares a parameter of the same name (shadowed there)."""
    stack = [root_func]
    while stack:
        node = stack.pop()
        yield node
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                if param_name in param_names_of(child):
                    continue
            stack.append(child)


def usage_flags(func, param_name):
    """Per-declaration usage predicates on a boundary parameter.
    called: AST Call whose function is bare Name(param).
    dict_use: Attribute .get/.items on bare Name(param).
    store: Subscript on bare Name(param) with Store context
    (covers AugAssign targets, whose ctx is Store).
    list_use: iter()/next()/list()/tuple() with bare Name(param) as
    first argument, OR Subscript-Load on Name(param), OR a
    comprehension whose generator iterable is exactly bare
    Name(param). For-loop iteration does NOT count."""
    called = False
    dict_use = False
    store = False
    list_use = False
    for node in walk_pruned(func, param_name):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == param_name:
                called = True
            if node.func.id in ('iter', 'next', 'list', 'tuple') and node.args \
                    and isinstance(node.args[0], ast.Name) and node.args[0].id == param_name:
                list_use = True
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
                and node.value.id == param_name and node.attr in ('get', 'items'):
            dict_use = True
        elif isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) \
                and node.value.id == param_name:
            if isinstance(node.ctx, ast.Store):
                store = True
            elif isinstance(node.ctx, ast.Load):
                list_use = True
        elif isinstance(node, ast.comprehension) and isinstance(node.iter, ast.Name) \
                and node.iter.id == param_name:
            list_use = True
    return {'called': called, 'dict_use': dict_use, 'store': store, 'list_use': list_use}


def classify(ann_base, name, flags):
    """Priority classifier (descriptive; dict-carrier determination).
    Priority: ann=dict/str short-circuit > usage-called > dict-use >
    subscript-store (workspace) > list/bytes-usage > ann=bool >
    int-bits (ann int + *_bits name) > value."""
    if ann_base == 'dict':
        return 'dict'
    if ann_base == 'str':
        return 'str'
    if flags['called']:
        return 'callable'
    if flags['dict_use']:
        return 'dict'
    if flags['store']:
        return 'workspace'
    if ann_base in ('list', 'bytes') or flags['list_use']:
        return 'list'
    if ann_base == 'bool':
        return 'bool'
    if ann_base == 'int' and name.endswith('_bits'):
        return 'int-bits'
    return 'value'


def literal_keys_of(dict_node):
    """(present literal keys as strings, dynamic flag) for a Dict or
    DictComp node. Non-constant keys and ** unpacking set dynamic."""
    keys = []
    dynamic = False
    def accept(key_node):
        nonlocal dynamic
        if key_node is None:
            dynamic = True
        elif isinstance(key_node, ast.Constant) and isinstance(key_node.value, (str, int)) \
                and not isinstance(key_node.value, bool):
            keys.append(str(key_node.value))
        else:
            dynamic = True
    if isinstance(dict_node, ast.Dict):
        for k in dict_node.keys:
            accept(k)
    elif isinstance(dict_node, ast.DictComp):
        accept(dict_node.key)
    return keys, dynamic


def member_string(rec):
    return '%s:%s@%d' % (rec['func'], rec['name'], rec['line'])


def sorted_members(recs):
    ordered = sorted(recs, key=lambda r: (r['func'], r['name'], r['line']))
    return [member_string(r) for r in ordered]


def tier_block(recs):
    return {
        'distinct': len(set(r['name'] for r in recs)),
        'decl': len(recs),
        'members': sorted_members(recs),
    }


def parse_triage(text):
    """Pinned TRIAGE parse (regex union). Hex tokens must not be
    adjacent to a further hex digit on the right."""
    found = set()
    def add_all(pattern):
        for m in re.finditer(pattern, text):
            found.add(int(m.group(1), 16))
    add_all(r'@0x(' + HEX6 + ')' + HEX_TAIL_GUARD)
    add_all(r'@(' + HEX6 + ')' + HEX_TAIL_GUARD)
    add_all(r'FUN_(' + HEX6 + ')' + HEX_TAIL_GUARD)
    add_all(r'Fn(' + HEX6 + ')' + HEX_TAIL_GUARD)
    add_all(r'_(' + HEX6 + ')' + HEX_TAIL_GUARD)
    add_all(r'\[(?:0x)?(' + HEX6 + ')' + HEX_TAIL_GUARD + r'\]')
    add_all(r'(?<![0-9a-fA-F])0x(' + HEX6 + ')' + HEX_TAIL_GUARD)
    for line in text.splitlines():
        if not line.lstrip().startswith('#'):
            continue
        for m in re.finditer(r'(?<![0-9a-fA-F])0x(' + HEX6 + ')' + HEX_TAIL_GUARD, line):
            found.add(int(m.group(1), 16))
        for m in re.finditer(r'(?<![0-9a-fA-F])(' + HEX6 + ')' + HEX_TAIL_GUARD, line):
            found.add(int(m.group(1), 16))
    return found


def parse_objdump(exe_path):
    """objdump -d parse: ALL instruction addresses (leading VMA
    column) UNION direct branch targets (call/j*/loop* with a bare
    0x... operand; indirect *operands skipped), both restricted to
    the BEGTEXT range [0x401000, 0x45b600). Returns (insn, branch)."""
    proc = subprocess.run(['objdump', '-d', str(exe_path)],
                          capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError('objdump failed rc=%s: %s' % (proc.returncode, proc.stderr[:500]))
    insn = set()
    branch = set()
    addr_re = re.compile(r'^\s*([0-9a-f]+):')
    target_re = re.compile(r'(?<![0-9a-fA-F])0x([0-9a-fA-F]+)')
    for line in proc.stdout.splitlines():
        m = addr_re.match(line)
        if not m or '\t' not in line:
            continue
        segments = line.split('\t')
        if len(segments) < 3:
            continue
        addr = int(m.group(1), 16)
        if not (BEGTEXT_LO <= addr < BEGTEXT_HI):
            continue
        insn.add(addr)
        text_tail = segments[-1].strip()
        if not text_tail:
            continue
        parts = text_tail.split(None, 1)
        opcode = parts[0]
        operand = parts[1] if len(parts) > 1 else ''
        if opcode == 'call' or opcode.startswith('j') or opcode.startswith('loop'):
            if operand.lstrip().startswith('*'):
                continue
            tm = target_re.search(operand)
            if tm:
                target = int(tm.group(1), 16)
                if BEGTEXT_LO <= target < BEGTEXT_HI:
                    branch.add(target)
    return insn, branch


def main():
    root = find_repo_root()
    assets_path = root / 'tools' / 'assets.py'
    test_path = root / 'tools' / 'test_assets.py'
    triage_path = root / 'TRIAGE.md'
    exe_path = root / 'Jogo original' / 'Enemy Infestation' / 'Ei.exe'
    if not exe_path.is_file():
        candidates = sorted((root / 'Jogo original').rglob('*.exe'))
        if not candidates:
            raise FileNotFoundError('no exe under Jogo original/')
        exe_path = candidates[0]

    tree = ast.parse(assets_path.read_text(encoding='utf-8'))
    funcs = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
    parent = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parent[id(child)] = node
    def is_nested(func):
        cur = func
        while id(cur) in parent:
            cur = parent[id(cur)]
            if isinstance(cur, ast.FunctionDef):
                return True
        return False

    records = []
    for func in funcs:
        nested = is_nested(func)
        for arg in all_arg_nodes(func):
            ann = ann_base_of(arg)
            flags = usage_flags(func, arg.arg)
            line = getattr(arg, 'lineno', func.lineno)
            records.append({
                'func': func.name,
                'func_node': func,
                'name': arg.arg,
                'line': line,
                'nested': nested,
                'ann_base': ann,
                'called': flags['called'],
                'dict_use': flags['dict_use'],
                'store': flags['store'],
                'list_use': flags['list_use'],
                'int_bits_name': arg.arg.endswith('_bits'),
            })
    for idx, rec in enumerate(records):
        rec['idx'] = idx

    seam_recs = [r for r in records if 'seam' in r['name']]
    nonseam_recs = [r for r in records if 'seam' not in r['name']]
    ann_tier_a = collections.Counter(
        (r['ann_base'] if r['ann_base'] is not None else 'noann') for r in seam_recs)

    tiers = {
        'suffix_carriers': [r for r in nonseam_recs
                            if r['name'].endswith(('_result', '_results', '_ret', '_rets'))],
        'int_bits': [r for r in nonseam_recs
                     if r['name'].endswith('_bits') and r['ann_base'] == 'int'],
        'record_bits_list': [r for r in nonseam_recs
                             if r['name'] == 'record_bits' and r['ann_base'] == 'list'],
        'dict_ann': [r for r in nonseam_recs if r['ann_base'] == 'dict'],
        'usage_dict_noann': [r for r in nonseam_recs
                             if r['ann_base'] is None and r['dict_use']],
        'usage_called': [r for r in nonseam_recs if r['called']],
    }
    name_tiers = {name: tier_block(recs) for name, recs in tiers.items()}
    union_idx = set()
    for recs in tiers.values():
        union_idx.update(r['idx'] for r in recs)
    union_recs = [records[i] for i in sorted(union_idx)]

    def is_list_tier(r):
        if r['ann_base'] in ('dict', 'str'):
            return False
        if r['store'] and not r['nested']:
            return False
        return r['ann_base'] in ('list', 'bytes') or r['list_use']
    list_recs = [r for r in nonseam_recs if is_list_tier(r)]
    workspace_recs = [r for r in nonseam_recs if r['store'] and not r['nested']]

    classifier_counts = collections.Counter()
    carrier_nodes = {}
    for r in nonseam_recs:
        cls = classify(r['ann_base'], r['name'], r)
        r['class'] = cls
        classifier_counts[cls] += 1
        if cls == 'dict':
            carrier_nodes[id(r['func_node'])] = r['func_node']
    seam_dict_decls = 0
    for r in seam_recs:
        if classify(r['ann_base'], r['name'], r) == 'dict':
            seam_dict_decls += 1
    carrier_funcs_sorted = sorted(carrier_nodes.values(), key=lambda f: (f.name, f.lineno))

    def return_sites_of(func):
        assigns = collections.defaultdict(list)
        stores = collections.defaultdict(list)
        for node in ast.walk(func):
            targets = []
            if isinstance(node, ast.Assign):
                targets = list(node.targets)
                if isinstance(node.value, (ast.Dict, ast.DictComp)):
                    for t in node.targets:
                        if isinstance(t, ast.Name):
                            assigns[t.id].append(node.value)
            elif isinstance(node, ast.AnnAssign):
                targets = [node.target]
                if node.value is not None and isinstance(node.value, (ast.Dict, ast.DictComp)) \
                        and isinstance(node.target, ast.Name):
                    assigns[node.target.id].append(node.value)
            elif isinstance(node, ast.AugAssign):
                targets = [node.target]
            for t in targets:
                if isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name):
                    stores[t.value.id].append((node.lineno, t.slice))
        sites = []
        returns = [n for n in ast.walk(func) if isinstance(n, ast.Return) and n.value is not None]
        for ret in sorted(returns, key=lambda n: n.lineno):
            val = ret.value
            if isinstance(val, (ast.Dict, ast.DictComp)):
                keys, dyn = literal_keys_of(val)
                sites.append({'func': func.name, 'line': ret.lineno,
                              'keys': sorted(set(keys)), 'dynamic': dyn})
            elif isinstance(val, ast.Name) and val.id in assigns:
                keys = []
                dyn = False
                for dnode in assigns[val.id]:
                    kk, dd = literal_keys_of(dnode)
                    keys.extend(kk)
                    dyn = dyn or dd
                for sline, knode in stores.get(val.id, []):
                    if sline >= ret.lineno:
                        continue
                    if isinstance(knode, ast.Constant) and isinstance(knode.value, (str, int)) \
                            and not isinstance(knode.value, bool):
                        keys.append(str(knode.value))
                    else:
                        dyn = True
                sites.append({'func': func.name, 'line': ret.lineno,
                              'keys': sorted(set(keys)), 'dynamic': dyn})
        return sites
    return_sites = []
    for func in carrier_funcs_sorted:
        return_sites.extend(return_sites_of(func))
    return_sites.sort(key=lambda s: (s['func'], s['line'], s['keys'], s['dynamic']))
    seen_sites = set()
    deduped_sites = []
    for s in return_sites:
        key = (s['func'], s['line'], tuple(s['keys']), s['dynamic'])
        if key not in seen_sites:
            seen_sites.add(key)
            deduped_sites.append(s)
    return_sites = deduped_sites
    dict_carrier_func_names = sorted(set(f.name for f in carrier_funcs_sorted))

    def_names = set(f.name for f in funcs)
    twin_groups = collections.defaultdict(set)
    for name in def_names:
        for m in re.finditer(r'[0-9a-fA-F]+', name):
            run = m.group(0)
            if len(run) >= 6:
                twin_groups[run[-6:].lower()].add(name)
    twins_gt1 = {k: sorted(v) for k, v in sorted(twin_groups.items()) if len(v) > 1}

    thunk_re = re.compile(r'sprite_fn([0-9a-fA-F]{6})' + HEX_TAIL_GUARD)
    thunk_addrs = set()
    thunk_defs = 0
    for func in funcs:
        m = thunk_re.search(func.name)
        if m:
            addr = int(m.group(1), 16)
            if THUNK_LO <= addr < THUNK_HI:
                thunk_addrs.add(addr)
                thunk_defs += 1

    op_idx = set(union_idx)
    op_idx.update(r['idx'] for r in list_recs)
    op_idx.update(r['idx'] for r in workspace_recs)
    op_inventory = {}
    for i in sorted(op_idx):
        r = records[i]
        op_inventory[member_string(r)] = {
            'ann_base': r['ann_base'],
            'called': r['called'],
            'dict-use': r['dict_use'],
            'store': r['store'],
            'list-use': r['list_use'],
            'int-bits-name': r['int_bits_name'],
        }

    test_tree = ast.parse(test_path.read_text(encoding='utf-8'))
    test_funcs = [n for n in ast.walk(test_tree) if isinstance(n, ast.FunctionDef)]
    test_seam_param_decls = sum(
        1 for f in test_funcs for a in all_arg_nodes(f) if 'seam' in a.arg)
    seam_kwargs = []
    for node in ast.walk(test_tree):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg is not None and 'seam' in kw.arg:
                    seam_kwargs.append(kw.arg)

    triage_set = parse_triage(triage_path.read_text(encoding='utf-8', errors='replace'))
    insn_set, branch_set = parse_objdump(exe_path)
    objdump_set = insn_set | branch_set
    index_set = triage_set | objdump_set
    twin_coverage = sum(1 for k in twins_gt1 if int(k, 16) in index_set)
    examples_present = [e for e in VMA_EXAMPLES if int(e, 16) in index_set]

    output = {
        'tierA': {'distinct': len(set(r['name'] for r in seam_recs)), 'decl': len(seam_recs)},
        'ann_tierA': dict(sorted(ann_tier_a.items())),
        'name_tiers': name_tiers,
        'name_union': {'distinct': len(set(r['name'] for r in union_recs)),
                       'decl': len(union_recs)},
        'twins': {'groups_gt1': len(twins_gt1), 'groups': twins_gt1},
        'thunks_in_range': len(thunk_addrs),
        'test_side': {
            'seam_param_decls': test_seam_param_decls,
            'seam_kwargs_distinct': len(set(seam_kwargs)),
            'seam_kwargs_total': len(seam_kwargs),
            'kwargs': sorted(set(seam_kwargs)),
        },
        'return_sites': return_sites,
        'return_site_count': len(return_sites),
        'dict_carrier_funcs': dict_carrier_func_names,
        'vma_index': {
            'size': len(index_set),
            'triage_size': len(triage_set),
            'objdump_size': len(objdump_set),
            'twin_coverage': twin_coverage,
            'twin_total': len(twins_gt1),
            'examples_present': examples_present,
        },
        'op_inventory': op_inventory,
        'list_tier': tier_block(list_recs),
        'workspace': tier_block(workspace_recs),
        'classifier_counts_nonseam': dict(sorted(classifier_counts.items())),
        'dict_carrier_func_count': len(dict_carrier_func_names),
    }

    canonical = json.dumps(output, sort_keys=True, ensure_ascii=False, indent=2)
    sha = hashlib.sha256(canonical.encode('utf-8')).hexdigest()
    output['sha256_of_output_without_sha_field'] = sha

    out_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('/tmp/p0b/catalogue_b.json')
    out_path.parent.mkdir(parents=True, exist_ok=True)
    nl = chr(10)
    out_path.write_text(json.dumps(output, sort_keys=True, ensure_ascii=False, indent=2) + nl,
                        encoding='utf-8')

    print('tierA distinct=%d decl=%d' % (output['tierA']['distinct'], output['tierA']['decl']))
    print('ann_tierA=%s' % json.dumps(output['ann_tierA'], sort_keys=True))
    for name in sorted(name_tiers):
        print('name_tier %s distinct=%d decl=%d' % (
            name, name_tiers[name]['distinct'], name_tiers[name]['decl']))
    print('name_union distinct=%d decl=%d' % (
        output['name_union']['distinct'], output['name_union']['decl']))
    print('list_tier distinct=%d decl=%d' % (output['list_tier']['distinct'], output['list_tier']['decl']))
    print('workspace distinct=%d decl=%d members=%s' % (
        output['workspace']['distinct'], output['workspace']['decl'], output['workspace']['members']))
    print('classifier_counts_nonseam=%s' % json.dumps(output['classifier_counts_nonseam'], sort_keys=True))
    print('twins groups_gt1=%d' % len(twins_gt1))
    print('thunks_in_range distinct_addrs=%d defs_in_range=%d' % (len(thunk_addrs), thunk_defs))
    print('test_side seam_param_decls=%d seam_kwargs_distinct=%d seam_kwargs_total=%d kwargs=%s' % (
        test_seam_param_decls, output['test_side']['seam_kwargs_distinct'],
        output['test_side']['seam_kwargs_total'], output['test_side']['kwargs']))
    print('return_site_count=%d' % len(return_sites))
    print('dict_carrier_func_count=%d funcs=%s' % (
        len(dict_carrier_func_names), dict_carrier_func_names))
    print('vma_index size=%d triage_size=%d objdump_size=%d insn=%d branch_targets=%d' % (
        len(index_set), len(triage_set), len(objdump_set), len(insn_set), len(branch_set)))
    print('vma twin_coverage=%d/%d examples_present=%s' % (
        twin_coverage, len(twins_gt1), examples_present))
    print('op_inventory decls=%d' % len(op_inventory))
    print('seam_dict_classified_decls_allparams_diag=%d' % seam_dict_decls)
    print('carrier_nested_units=%d' % sum(1 for f in carrier_funcs_sorted if is_nested(f)))
    print('sha256_of_output_without_sha_field=%s' % sha)
    print('output=%s' % out_path)


if __name__ == '__main__':
    main()
