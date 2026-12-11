# -*- coding: utf-8 -*-
"""Only bounded, exclusive evidence writes beneath the H1 experiment root."""
import os
import json
import tempfile
import stat

MAX_BYTES = 32 * 1024 * 1024


def root():
    base = os.environ.get('LOCALAPPDATA')
    if not base or not os.path.isabs(base) or base.startswith('\\\\'):
        raise ValueError('Local LOCALAPPDATA required')
    return os.path.join(base, 'PLEGTVOS', 'SheetTransfer', 'experiments', 'M5_H1')


def check_path(path):
    current = os.path.abspath(path)
    while True:
        if os.path.exists(current):
            info = os.lstat(current)
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 1024:
                raise ValueError('Report reparse path rejected')
            if os.name == 'nt':
                # IronPython stat does not always expose Windows reparse attributes.
                try:
                    import System
                    if int(System.IO.File.GetAttributes(current)) & 1024:
                        raise ValueError('Report reparse path rejected')
                except ImportError:
                    pass  # CPython lstat above supplies st_file_attributes.
        parent = os.path.dirname(current)
        if parent == current: break
        current = parent


def reserve():
    target = root(); check_path(target)
    if not os.path.isdir(target): os.makedirs(target)
    check_path(target)
    return tempfile.mkdtemp(prefix='run-', dir=target)


def encode(report):
    payload = json.dumps(report, ensure_ascii=True, allow_nan=False, sort_keys=True,
                         indent=2).encode('ascii')
    if len(payload) > MAX_BYTES - 4096: raise ValueError('H1 report exceeds bound')
    return payload


def persist(directory, report, writer, guard_type):
    if os.path.normcase(os.path.dirname(os.path.abspath(directory))) != os.path.normcase(root()):
        raise ValueError('Output must be an H1 run directory')
    check_path(directory)
    data = encode(report)
    title = ('M5 H1 ROLLBACK ONLY\nStatus: %s\nRollback verified: %s\n'
             'retention_authorized=false; bulk_execution_authorized=false; saved_to_disk=false\n'
             'Unknown support, rendering, full model and Undo invariance NOT_VERIFIED.\n'
             'If CLEANUP_NOT_VERIFIED: DO NOT SAVE.\n\n' %
             (report['status'], report.get('rollback_verified'))).encode('ascii')
    # Reuse the reviewed Windows pin/reparse/rename guard with the H1 root.
    class Guard(guard_type):
        def __init__(self):
            self.target = os.path.abspath(directory); self.root = root(); self.handles = []
    with Guard() as guard:
        guard.pin(directory)
        writer(os.path.join(directory, 'report.json'), data)
        writer(os.path.join(directory, 'report.txt'), title + data)
    return os.path.join(directory, 'report.json')
