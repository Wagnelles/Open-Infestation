#!/usr/bin/env python3
"""Phase 3 coherent runtime state + per-convention seam adapters.

State-carrier rule (plan Phase 3): bodies copy-on-entry and return a
wrapper dict; adapter passes the dict through unchanged (never
mutates caller dict itself) and extracts a state field ONLY when
the carrier-state key is present in the returned wrapper
(per-return-site key presence; absent key => no state op, never
defaults/injection). Read-only dict, workspace, called, value,
str and int-bits tiers: passthrough identity (signatures retained).
List/bytes tier: copy-in/copy-back adapter (mutable list/bytearray
synced back after the call; bytes/tuple passthrough)."""
import functools, inspect, json
from pathlib import Path

STATE_KEYS = {'heap_after': 'heap', 'slots': 'slots', 'nodes_final': 'nodes'}


class RuntimeState:
    def __init__(self):
        self.heap = None
        self.slots = None
        self.nodes = None
        self.tls_slots = {}   # cell address -> allocated slot index (TLS [4626b0])
        self.tls_values = {}  # (slot_index, tid) -> per-thread value (Phase 5 S1)
        self.current_tid = None  # modelled current thread (register key space)
        self.thread_head = 0    # [472a68] thread list head (register/unregister stores)
        self.thread_nodes = {}  # ptr -> {'key','next'} chain (Phase 5 S4)
        self.seh_flags = {}
        self.fs0_head = 0          # fs:[0] SEH chain head (Phase 5 S2)
        self.seh_records = {}    # rec -> {'prev','handler'}
        self.seh_disc = {}       # seam_base -> {'base78','base90'} discard stores
        self.seh_divergences = 0  # uninstall fs0_new != recorded prev count
        self.lock_words = {}

    def tls_set(self, slot, value):
        self.tls_slots[slot] = value

    def tls_get(self, slot, default=0):
        return self.tls_slots.get(slot, default)

    def set_current_thread(self, tid):
        self.current_tid = tid

    def tls_set_value(self, index, tid, value):
        self.tls_values[(index & 0xFFFFFFFF, tid)] = value & 0xFFFFFFFF

    def tls_get_value(self, index, tid=None, default=0):
        if tid is None:
            tid = self.current_tid
        return self.tls_values.get((index & 0xFFFFFFFF, tid), default)

    def extract_seh(self, wrapper, seam_base=None):
        done = []
        if not isinstance(wrapper, dict):
            return done
        stores = wrapper.get('stores') if isinstance(wrapper.get('stores'), dict) else {}
        if 'fs0_new' not in stores and 'base54' not in stores:
            return done
        if 'base78' in stores or 'base90' in stores:
            disc = {}
            if 'base78' in stores: disc['base78'] = stores['base78']
            if 'base90' in stores: disc['base90'] = stores['base90']
            self.seh_disc[seam_base] = disc; done.append('seh_disc')
        if wrapper.get('branch') == 'seh_installed':
            rec = stores['fs0_new']
            self.seh_records[rec] = {'prev': stores.get('rec0'), 'handler': stores.get('rec4')}
            self.fs0_head = rec; done.append('seh_install')
        elif 'fs0_new' in stores:
            popped = self.fs0_head
            recd = self.seh_records.get(popped)
            if recd is not None and recd.get('prev') != stores['fs0_new']:
                self.seh_divergences += 1
            self.fs0_head = stores['fs0_new']
            self.seh_records.pop(popped, None)
            done.append('seh_uninstall')
        return done

    def extract(self, wrapper):
        done = []
        if isinstance(wrapper, dict):
            for key, attr in STATE_KEYS.items():
                if key in wrapper:
                    setattr(self, attr, wrapper[key]); done.append(key)
            if 'slot' in wrapper:
                self.tls_slots[0x4626B0] = wrapper['slot']; done.append('slot')
            stores = wrapper.get('stores') if isinstance(wrapper.get('stores'), dict) else {}
            if 0x4626B0 in stores:
                self.tls_slots[0x4626B0] = stores[0x4626B0]; done.append('tls_cell')
            if 'node4' in stores and 'head_after' in stores:
                self.current_tid = stores['node4']; done.append('current_tid')
                self.thread_nodes[stores['head_after']] = {'key': stores['node4'], 'next': stores.get('node0', 0)}
            if 'removed_ptr' in stores:
                self.thread_nodes.pop(stores['removed_ptr'], None)
                prev = stores.get('prev_ptr')
                if prev and prev in self.thread_nodes:
                    self.thread_nodes[prev]['next'] = stores.get('slot_new')
                done.append('thread_unlink')
            if 'head_after' in stores:
                self.thread_head = stores['head_after']; done.append('head_after')
            if 'branch' in wrapper and isinstance(wrapper.get('steps'), list) and any('unlock4626e4' in str(s) for s in wrapper['steps']):
                self.lock_words[0x4626E0] = 0; done.append('unlock4626e4')
        return done


def adapt_state_carrier(func, state):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        result = func(*args, **kwargs)
        state.extract(result)
        return result
    return wrapper


def adapt_passthrough(func):
    return func


def adapt_list_copy(func, param_name):
    sig = inspect.signature(func)
    if param_name not in sig.parameters:
        return func
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        bound = sig.bind_partial(*args, **kwargs)
        orig = bound.arguments.get(param_name)
        if isinstance(orig, list):
            cp = list(orig)
            kwargs2 = dict(kwargs); args2 = list(args)
            if param_name in kwargs2: kwargs2[param_name] = cp
            else: args2[list(sig.parameters).index(param_name)] = cp
            result = func(*args2, **kwargs2)
            orig[:] = cp
            return result
        if isinstance(orig, bytearray):
            cp = bytearray(orig)
            kwargs2 = dict(kwargs); args2 = list(args)
            if param_name in kwargs2: kwargs2[param_name] = cp
            else: args2[list(sig.parameters).index(param_name)] = cp
            result = func(*args2, **kwargs2)
            orig[:] = cp
            return result
        return func(*args, **kwargs)  # bytes/tuple/other: passthrough
    return wrapper


def adapt_thread(func, state):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        result = func(*args, **kwargs)
        state.extract(result)
        return result
    return wrapper


def _tls_index(state):
    return state.tls_slots.get(0x4626B0)


def adapt_tls_getter(func, state, ret_key, pred):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        result = func(*args, **kwargs)
        idx = _tls_index(state)
        if idx is not None and state.current_tid is not None and pred(result):
            state.tls_set_value(idx, state.current_tid, result[ret_key])
        return result
    return wrapper


def adapt_tls_setter(func, state, value_param, branch):
    sig = inspect.signature(func)
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        result = func(*args, **kwargs)
        idx = _tls_index(state)
        if idx is not None and state.current_tid is not None and result.get('branch') == branch:
            bound = sig.bind_partial(*args, **kwargs)
            state.tls_set_value(idx, state.current_tid, bound.arguments[value_param])
        return result
    return wrapper


def adapt_tls_clear(func, state):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        result = func(*args, **kwargs)
        idx = _tls_index(state)
        steps = result.get('steps') if isinstance(result, dict) else None
        if idx is not None and state.current_tid is not None and isinstance(steps, list) and 'seam4596d4_seam45b448_calls' in steps:
            state.tls_set_value(idx, state.current_tid, 0)
        return result
    return wrapper


THREAD_FUNCS = ('tls_alloc_init_45792f', 'thread_register_459673', 'thread_unregister_4596d4')


def build_thread_registry(state, assets_module):
    reg = {}
    for fname in THREAD_FUNCS + ('sprite_fn45792f', 'sprite_fn4578d0',
                                  'sprite_fn45797b', 'thread_init_check_45797b',
                                  'sprite_fn457a3f', 'sprite_fn4579c8',
                                  'crt_runtime_cb_4578d0'):
        func = getattr(assets_module, fname, None)
        if func is None: continue
        if fname == 'crt_runtime_cb_4578d0':
            reg[fname] = adapt_tls_getter(func, state, 'ret', lambda r: r.get('src') == 'lookup45b454')
        elif fname == 'sprite_fn4578d0':
            reg[fname] = adapt_tls_getter(func, state, 'ret_eax', lambda r: r.get('branch') == 'primary')
        elif fname == 'sprite_fn45797b':
            reg[fname] = adapt_tls_setter(func, state, 'seam_ret4578f0', 'lock_acquired')
        elif fname == 'thread_init_check_45797b':
            reg[fname] = adapt_tls_setter(func, state, 'ret_4578f0', 'tls_set_done')
        elif fname == 'sprite_fn457a3f':
            reg[fname] = adapt_tls_setter(func, state, 'base_4726e4', 'init_done')
        elif fname == 'sprite_fn4579c8':
            reg[fname] = adapt_tls_clear(func, state)
        else:
            reg[fname] = adapt_thread(func, state)
    for fname in ('thread_find_44ec90',):
        func = getattr(assets_module, fname, None)
        if func is not None: reg[fname] = func
    return reg


def adapt_seh(func, state):
    sig = inspect.signature(func)
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        result = func(*args, **kwargs)
        bound = sig.bind_partial(*args, **kwargs)
        state.extract_seh(result, bound.arguments.get('seam_base'))
        return result
    return wrapper


def build_seh_registry(state, assets_module):
    reg = {}
    for fname in ('sprite_fn457539', 'sprite_fn457577'):
        func = getattr(assets_module, fname, None)
        if func is not None: reg[fname] = adapt_seh(func, state)
    return reg


def build_registry(state, assets_module, map_path=None):
    # Registry over catalogue dict-carrier functions: extraction adapter
    # iff any return site carries a STATE_KEYS key, else identity.
    if map_path is None:
        map_path = Path(__file__).resolve().parent.parent / 'phase3_inventory' / 'convention_map.json'
    data = json.loads(Path(map_path).read_text())
    _cat_path = Path(map_path).resolve().parent.parent / 'phase0_catalogue' / 'catalogue_a.json'
    _carriers = json.loads(_cat_path.read_text())['dict_carrier_funcs'] if _cat_path.exists() else sorted(data['return_site_carriers'])
    registry = {}; specs = {}
    for fname in sorted(_carriers):
        info = data['return_site_carriers'].get(fname, {'keys_present': []})
        func = getattr(assets_module, fname, None)
        if func is None: continue
        # catalogue keys are repr-quoted strings; normalize for matching
        keys = {str(k).strip(chr(39) + chr(34)) for k in info['keys_present']}
        state_keys = sorted(keys & set(STATE_KEYS))
        if state_keys:
            registry[fname] = adapt_state_carrier(func, state)
            specs[fname] = {'adapter': 'state_carrier', 'state_keys': state_keys}
        else:
            registry[fname] = func
            specs[fname] = {'adapter': 'passthrough', 'state_keys': []}
    return registry, specs
