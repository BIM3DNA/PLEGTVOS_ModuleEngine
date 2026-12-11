# -*- coding: utf-8 -*-
"""Button-local pinned dependencies, with private imports and persistent holds."""
import hashlib
import json
import os
import sys
import types
try:
    import __builtin__ as builtins
except ImportError:
    import builtins

_CACHE = None


def local_path(button, relative):
    if os.path.isabs(relative): raise ValueError('Absolute HQ1 dependency path')
    parts = relative.replace('\\', '/').split('/')
    if any(p in ('', '.', '..') for p in parts): raise ValueError('Invalid HQ1 dependency path')
    path = os.path.abspath(os.path.join(button, *parts))
    if not path.startswith(button + os.sep): raise ValueError('HQ1 dependency escaped button')
    if os.path.normcase(os.path.realpath(path)) != os.path.normcase(path):
        raise ValueError('HQ1 dependency redirected')
    return path


def load(button):
    global _CACHE
    button = os.path.abspath(button)
    with open(os.path.join(button, 'dependencies.json'), 'rb') as stream: raw_manifest = stream.read()
    manifest = json.loads(raw_manifest.decode('utf-8'))
    if manifest.get('schema') != 'PLEGTVOS_HQ1_DEPENDENCIES/2' or manifest.get('root') != 'BUTTON':
        raise ValueError('Unknown HQ1 dependency contract')
    fingerprint = hashlib.sha256(raw_manifest).hexdigest()
    origin = os.path.normcase(button)
    if _CACHE is not None and _CACHE[:2] != (origin, fingerprint):
        raise ValueError('HQ1 package changed in live engine; intervention/restart required')
    for filename, digest in manifest['entry_files'].items():
        if os.path.basename(filename) != filename: raise ValueError('Invalid HQ1 entry filename')
        with open(local_path(button, filename), 'rb') as stream: raw = stream.read()
        if hashlib.sha256(raw).hexdigest() != digest: raise ValueError('HQ1 entry hash changed: ' + filename)
    prepared = []
    names = set()
    for entry in manifest['modules']:
        name, digest = entry['module'], entry['sha256']
        if name in names or not name.replace('_', '').isalnum(): raise ValueError('Duplicate/invalid HQ1 module')
        names.add(name)
        path = local_path(button, entry['path'])
        if os.path.basename(path) != name + '.py' or name == 'script': raise ValueError('Invalid HQ1 helper')
        with open(path, 'rb') as stream: raw = stream.read()
        if hashlib.sha256(raw).hexdigest() != digest: raise ValueError('HQ1 dependency hash changed: ' + name)
        prepared.append((name, path, raw, digest))
    if _CACHE is not None: return dict(_CACHE[2])
    result = {}
    original_import = builtins.__import__

    def private_import(name, globals=None, locals=None, fromlist=(), level=-1):
        if name in names:
            if name not in result: raise ImportError('HQ1 dependency order/cycle: ' + name)
            return result[name]
        if level is None or level < 0: level = 0
        return original_import(name, globals, locals, fromlist, level)

    private_builtins = dict(vars(builtins))
    private_builtins['__import__'] = private_import
    registered = []
    try:
        for name, path, raw, digest in prepared:
            qualified = '_plegtvos_hq1_' + fingerprint + '_' + name
            if qualified in sys.modules: raise ValueError('Unexpected private HQ1 module cache')
            module = types.ModuleType(qualified)
            module.__file__ = path
            module.__dict__['__builtins__'] = private_builtins
            sys.modules[qualified] = module
            registered.append(qualified)
            exec(compile(raw, path, 'exec'), module.__dict__)
            module._hq1_verified_sha256 = digest
            result[name] = module
    except BaseException:
        for qualified in registered: sys.modules.pop(qualified, None)
        raise
    _CACHE = (origin, fingerprint, result)
    return dict(result)


def fingerprint():
    if _CACHE is None: raise ValueError("HQ1 package not loaded")
    return _CACHE[1]
