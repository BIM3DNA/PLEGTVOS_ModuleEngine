# -*- coding: utf-8 -*-
"""Only bounded, exclusive evidence writes beneath the R1 experiment root."""
import os
import json
import tempfile
import stat

MAX_BYTES = 32 * 1024 * 1024
MAX_TEXT_BYTES = 64 * 1024


def root():
    base = os.environ.get('LOCALAPPDATA')
    if not base or not os.path.isabs(base) or base.startswith('\\\\'):
        raise ValueError('Local LOCALAPPDATA required')
    return os.path.join(base, 'PLEGTVOS', 'SheetTransfer', 'experiments', 'M5_R1')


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


def fixture_file_identity(path):
    """Read Windows file attributes/identity only; never read or write RVT content."""
    if os.name != 'nt': raise ValueError('R1 file identity requires Windows')
    check_path(path)
    import ctypes as c
    api = c.windll.kernel32
    api.CreateFileW.argtypes = [c.c_wchar_p, c.c_uint32, c.c_uint32, c.c_void_p,
                               c.c_uint32, c.c_uint32, c.c_void_p]
    api.CreateFileW.restype = c.c_void_p
    api.GetFileInformationByHandle.argtypes = [c.c_void_p, c.c_void_p]
    api.GetFileInformationByHandle.restype = c.c_int
    api.GetFileInformationByHandleEx.argtypes = [c.c_void_p, c.c_int, c.c_void_p, c.c_uint32]
    api.GetFileInformationByHandleEx.restype = c.c_int
    api.CloseHandle.argtypes = [c.c_void_p]
    api.CloseHandle.restype = c.c_int
    # FILE_READ_ATTRIBUTES, share read/write/delete, OPEN_EXISTING, OPEN_REPARSE_POINT.
    # This neither opens a Revit document nor requests file write access.
    handle = api.CreateFileW(path, 0x80, 7, None, 3, 0x00200000, None)
    if handle is None or handle == c.c_void_p(-1).value:
        raise ValueError('R1 fixture file identity unavailable')
    try:
        # BY_HANDLE_FILE_INFORMATION: attributes, three FILETIMEs, volume,
        # size high/low, link count, file index high/low (13 DWORDs).
        info = (c.c_uint32 * 13)()
        if not api.GetFileInformationByHandle(handle, c.addressof(info)):
            raise ValueError('R1 fixture file identity read failed')
        if info[0] & (0x10 | 0x400) or info[10] != 1:
            raise ValueError('R1 fixture must be an ordinary file with exactly one hard link')
        file_id = (c.c_uint64 * 3)()  # FILE_ID_INFO: volume serial + 128-bit file ID.
        if not api.GetFileInformationByHandleEx(handle, 18, c.addressof(file_id), c.sizeof(file_id)):
            raise ValueError('R1 128-bit fixture file identity unavailable')
        if not file_id[0] or not (file_id[1] or file_id[2]):
            raise ValueError('R1 fixture physical identity unresolved')
        return {'volume_serial': str(file_id[0]), 'file_id_128': '%016x%016x' % (file_id[1], file_id[2]),
                'hard_links': int(info[10]),
                'scope': 'Current local Windows file identity; not RVT content equivalence'}
    finally:
        if not api.CloseHandle(handle): raise ValueError('R1 fixture attribute-handle cleanup failed')


def require_distinct_fixture_files(paths):
    if len(paths) != 2: raise ValueError('Two fixture files required')
    rows = [fixture_file_identity(path) for path in paths]
    if rows[0] == rows[1]: raise ValueError('Source/destination fixture file alias')
    return rows


def encode(report):
    payload = json.dumps(report, ensure_ascii=True, allow_nan=False, sort_keys=True,
                         indent=2).encode('ascii')
    if len(payload) > MAX_BYTES - 4096: raise ValueError('R1 report exceeds bound')
    return payload


def summary(report):
    """Small human summary; full bounded identity evidence remains in JSON only."""
    mapping = report.get('revision_mapping', {})
    result = dict((k, report.get(k, 'NOT_VERIFIED')) for k in (
        'status', 'engine_status', 'preflight', 'operator_confirmed', 'transaction_started',
        'recreation_attempt', 'revision_assignment', 'native_automatic_membership_preserved',
        'rollback', 'rollback_verified', 'inventories_equal', 'created_absent',
        'lifecycle', 'last_stage', 'instruction'))
    result['revision_mapping'] = dict((k, mapping.get(k, 'NOT_VERIFIED')) for k in (
        'status', 'source', 'destination', 'signature', 'internal_definition_equivalence'))
    result['revision_observations'] = [dict(phase=o['phase'], assessment=o['assessment'])
                                     for o in report.get('recreation_observations', [])]
    result['inventory_counts'] = {}
    context = (report.get('before') or {}).get('context', {})
    result['documents'] = dict((role, context.get(role, {}).get('path', 'NOT_VERIFIED'))
                               for role in ('source', 'destination'))
    for phase in ('before', 'after'):
        snapshot = report.get(phase) or {}
        result['inventory_counts'][phase] = dict((role, len(snapshot[role+'_identities'])
                                                if role+'_identities' in snapshot else 'NOT_VERIFIED')
                                                for role in ('source', 'destination'))
    result['generated_by_class'] = {}
    for row in report.get('generated_identity_delta', []):
        kind = row['class']; result['generated_by_class'][kind] = result['generated_by_class'].get(kind, 0)+1
    # Keep full assessment rows, errors and all identity dumps in report.json.
    for row in result['revision_observations']:
        row['assessment'] = dict((k, row['assessment'].get(k, 'NOT_VERIFIED')) for k in (
            'structure', 'revision_scalars', 'sheet_metadata', 'titleblock_identity',
            'presentation', 'native_support', 'safe_omission'))
    result['errors'] = report.get('errors', [])[:8]
    result['limitations'] = ['Presentation, opaque support, complete family/model and Undo equivalence NOT_VERIFIED.',
        'Explicit revision assignment is not automatic native membership preservation.',
        'See report.json for complete bounded evidence. No transfer acceptance.']
    result.update(retention_authorized=False, bulk_execution_authorized=False, saved_to_disk=False,
                  safe_omission='NOT_VERIFIED', revision_presentation_equivalence='NOT_VERIFIED')
    payload = ('M5 R1 ROLLBACK ONLY\nDO NOT SAVE if cleanup is not verified.\n'+
               json.dumps(result, ensure_ascii=True, allow_nan=False, sort_keys=True, indent=2)).encode('ascii')
    if len(payload) > MAX_TEXT_BYTES: raise ValueError('R1 concise summary exceeds bound; JSON evidence retained in memory')
    return payload


def persist(directory, report, writer, guard_type):
    if os.path.normcase(os.path.dirname(os.path.abspath(directory))) != os.path.normcase(root()):
        raise ValueError('Output must be an R1 run directory')
    check_path(directory)
    data = encode(report)
    text = summary(report)
    # Reuse the reviewed Windows pin/reparse/rename guard with the R1 root.
    class Guard(guard_type):
        def __init__(self):
            self.target = os.path.abspath(directory); self.root = root(); self.handles = []
    with Guard() as guard:
        guard.pin(directory)
        writer(os.path.join(directory, 'report.json'), data)
        writer(os.path.join(directory, 'report.txt'), text)
    return os.path.join(directory, 'report.json')
