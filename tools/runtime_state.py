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
        self.tls_slots = {}   # slot address/id -> stored int (TLS [4626b0] shared)
        self.seh_flags = {}
        self.lock_words = {}

    def tls_set(self, slot, value):
        self.tls_slots[slot] = value

    def tls_get(self, slot, default=0):
        return self.tls_slots.get(slot, default)

    def extract(self, wrapper):
        done = []
        if isinstance(wrapper, dict):
            for key, attr in STATE_KEYS.items():
                if key in wrapper:
                    setattr(self, attr, wrapper[key]); done.append(key)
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
