#!/usr/bin/env python3
"""Live delegating facade for the split assets monolith (Phase 1).

`import assets` returns this facade (registered in sys.modules['assets']
at import). Exported names resolve LIVE from defining submodules at
access time (defining-first search; never facade-dict shadows for
provided names — shadow entries roll back defining writes on mock
patch exit, falsified in planning). __setattr__/__delattr__ for
provider-mapped names write/delete the DEFINING module only;
providerless names live in the facade dict only. ALL dunder names
are served by the facade itself. Flat sibling layout: defining
submodules live in the same tools/ directory (depth unchanged for
_refuse_originals Path(__file__).parent.parent guard)."""
import sys as _sys
import types as _types

import assets_core as _assets_core
import assets_float as _assets_float
import assets_thread as _assets_thread
import assets_codecs as _assets_codecs
import assets_heap as _assets_heap
import assets_crt as _assets_crt
import assets_engine as _assets_engine

# Defining submodules in provider-discovery order. Each Phase 1 move
# appends its new submodule here (collision gate: no exported name
# may be provided by two submodules).
_PROVIDERS = [_assets_core, _assets_float, _assets_thread, _assets_codecs, _assets_heap, _assets_crt, _assets_engine]


def _is_dunder(name):
    return len(name) > 3 and name.startswith('__') and name.endswith('__')


class _Facade(_types.ModuleType):
    def __getattribute__(self, name):
        if _is_dunder(name) or name in ('_providers', '_provider_map'):
            return object.__getattribute__(self, name)
        for _mod in object.__getattribute__(self, '_providers'):
            _d = _mod.__dict__
            if name in _d:
                object.__getattribute__(self, '_provider_map')[name] = _mod
                return _d[name]
        return object.__getattribute__(self, name)

    def __setattr__(self, name, value):
        if _is_dunder(name) or name in ('_providers', '_provider_map'):
            object.__setattr__(self, name, value)
            return
        _cache = object.__getattribute__(self, '_provider_map')
        if name in _cache:
            _cache[name].__dict__[name] = value
            return
        for _mod in object.__getattribute__(self, '_providers'):
            if name in _mod.__dict__:
                _cache[name] = _mod
                _mod.__dict__[name] = value
                return
        object.__setattr__(self, name, value)

    def __delattr__(self, name):
        if _is_dunder(name):
            object.__delattr__(self, name)
            return
        for _mod in object.__getattribute__(self, '_providers'):
            if name in _mod.__dict__:
                del _mod.__dict__[name]
                return
        _cache = object.__getattribute__(self, '_provider_map')
        if name in _cache and name in _cache[name].__dict__:
            del _cache[name].__dict__[name]
            return
        object.__delattr__(self, name)

    def __dir__(self):
        _names = set(object.__getattribute__(self, '__dict__'))
        for _mod in object.__getattribute__(self, '_providers'):
            _names.update(_mod.__dict__)
        return sorted(_names)


_facade = _Facade('assets')
object.__setattr__(_facade, '_providers', list(_PROVIDERS))
object.__setattr__(_facade, '_provider_map', {})
for _k, _v in list(globals().items()):
    if _is_dunder(_k):
        object.__setattr__(_facade, _k, _v)
_sys.modules['assets'] = _facade


if __name__ == '__main__':
    raise SystemExit(_assets_core.main())
