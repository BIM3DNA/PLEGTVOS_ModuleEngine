# -*- coding: utf-8 -*-
"""Load unchanged read-only helpers without replacing cached M31 modules."""
import os
import sys
import json
import hashlib
import types

NAMES = ('inspect31_predicate', 'inspect31', 'inspect31_revit', 'inspect31_report')

def load(root):
    with open(os.path.join(root, 'dependencies.json'), 'rb') as f:
        expected = json.loads(f.read().decode('utf-8'))
    names = list(NAMES) + ['revision_snapshot']
    if set(expected) != set(n + '.py' for n in names):
        raise ValueError('Unexpected dependency manifest')
    sources = {}
    for name in names:
        path = os.path.join(root, name + '.py')
        with open(path, 'rb') as f: data = f.read()
        if hashlib.sha256(data).hexdigest() != expected[name + '.py']:
            raise ValueError('Read-only dependency changed: ' + name)
        sources[name] = (path, data)
    saved = dict((name, sys.modules.get(name)) for name in names)
    modules = {}
    try:
        # API-thread synchronous load only; aliases are restored even on import failure.
        for name in names:
            path, data = sources[name]
            module = types.ModuleType(name)
            module.__file__ = path
            sys.modules[name] = module
            eval(compile(data, path, 'exec'), module.__dict__)
            modules[name] = module
        core, reader, reporting = [modules[n] for n in ('inspect31','inspect31_revit','inspect31_report')]
        snapshot = modules['revision_snapshot']
        # Adapt packaging only; the canonical Session/capture/comparison code is unchanged.
        snapshot.load_reader = lambda: (core, reader, reporting)
        return snapshot, core, reader, reporting
    finally:
        for name, previous in saved.items():
            if previous is None: sys.modules.pop(name, None)
            else: sys.modules[name] = previous
