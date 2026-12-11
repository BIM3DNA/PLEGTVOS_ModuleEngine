# -*- coding: utf-8 -*-
"""Offline only. Explicit report paths; no Revit imports, permissions or inferred identities."""
import hashlib
import json
import os
import sys

MAX_BYTES = 8 * 1024 * 1024
VERSION = 'PLEGTVOS_REVISION_COMPARISON/2'
DIMENSIONS = ('STRUCTURAL_EQUIVALENCE', 'REVISION_SCALAR_EQUIVALENCE',
              'REVISION_PRESENTATION_EQUIVALENCE', 'NATIVE_SUPPORT_EQUIVALENCE',
              'SAFE_OMISSION', 'OVERALL_EVIDENCE_STATUS')
try:
    strings = (basestring,)
    integers = (int, long)
    text_type = unicode
except NameError:
    strings = (str,)
    integers = (int,)
    text_type = str


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(',', ':'))


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result: raise ValueError('Duplicate JSON key')
        result[key] = value
    return result


def bounded_tree(value, depth=0, count=None):
    if count is None: count = [0]
    count[0] += 1
    if depth > 32 or count[0] > 150000: raise ValueError('JSON structure bound exceeded')
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, strings): raise ValueError('Invalid key')
            bounded_tree(child, depth+1, count)
    elif isinstance(value, list):
        if len(value) > 8192: raise ValueError('Array bound exceeded')
        for child in value: bounded_tree(child, depth+1, count)
    elif isinstance(value, strings) and len(value.encode('utf-8')) > 65536:
        raise ValueError('String bound exceeded')


def load(path):
    with open(path, 'rb') as stream: raw = stream.read(MAX_BYTES+1)
    if len(raw) > MAX_BYTES: raise ValueError('Report exceeds 8 MiB')
    data = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_pairs,
                      parse_constant=lambda x: invalid('Non-finite JSON'))
    bounded_tree(data)
    return data, hashlib.sha256(raw).hexdigest()


def invalid(message):
    raise ValueError(message)


def observed(row):
    # revision_content.observe emits exactly this envelope on a successful read.
    # An OBSERVED value accompanied by error/coverage/status data is contradictory.
    if (not isinstance(row, dict) or set(row) != set(('status', 'value'))
            or row.get('status') != 'OBSERVED' or row.get('value') is None):
        raise ValueError('Required observation unavailable')
    return row['value']


def require_read_coverage(value):
    if isinstance(value, dict):
        if value.get('complete') is False or value.get('exhausted') is False or value.get('status') in ('READ_ERROR', 'NOT_AVAILABLE'):
            raise ValueError('Nested read/collection coverage incomplete')
        if value.get('errors'): raise ValueError('Nested collection errors present')
        for child in value.values(): require_read_coverage(child)
    elif isinstance(value, list):
        for child in value: require_read_coverage(child)


def validate(report):
    bounded_tree(report)
    if not isinstance(report, dict): raise ValueError('Report must be an object')
    if report.get('version') != 'PLEGTVOS_M31_RELATIONSHIPS/1': raise ValueError('Unsupported M31 schema')
    if report.get('runtime', {}).get('revit_version') != '2025': raise ValueError('Unsupported Revit version')
    content = report.get('revision_content', {})
    if content.get('version') != 'PLEGTVOS_REVISION_CONTENT/1': raise ValueError('Missing M2 schema')
    if report.get('complete') is not True or content.get('complete') is not True:
        raise ValueError('Incomplete inspection')
    require_read_coverage(report)
    if content.get('sheet') != report.get('sheet'): raise ValueError('Sheet identity mismatch')
    if len(content.get('schedules', [])) > 100 or len(content.get('instances', [])) > 100 or len(content.get('unresolved_content', [])) > 100:
        raise ValueError('Sheet inventory bound exceeded')
    for key in ('revisions', 'additional_revisions'):
        complete_collection(content[key])
    return content


def structure(content):
    schedules, instances = content['schedules'], content['instances']
    if len(schedules) != 1 or len(instances) != 1: return 'MISMATCH'
    schedule, instance = schedules[0], instances[0]
    for obj in (schedule, instance):
        if obj['owner'].get('status') != 'RESOLVED' or obj['owner'].get('id') != content['sheet']['id']:
            return 'MISMATCH'
        if obj['owner'].get('identity') != content['sheet']: return 'MISMATCH'
        if observed(obj['references']['IsTitleblockRevisionSchedule']) is not True: return 'MISMATCH'
    ref = observed(instance['references']['ScheduleId'])
    if ref.get('status') != 'RESOLVED' or ref.get('identity') != schedule['identity'] or ref.get('id') != schedule['identity']['id']:
        return 'MISMATCH'
    if schedule['identity']['class'] != 'Autodesk.Revit.DB.ViewSchedule' or instance['identity']['class'] != 'Autodesk.Revit.DB.ScheduleSheetInstance':
        return 'MISMATCH'
    if len(content['titleblocks']) != 1: return 'MISMATCH'
    return 'VERIFIED'


def required_text(value, allow_empty=True):
    if not isinstance(value, strings) or len(value.encode('utf-8')) > 4096 or (not allow_empty and not value):
        raise ValueError('Missing/invalid bounded text evidence')
    return value


def required_integer(value, minimum):
    if isinstance(value, bool) or not isinstance(value, integers) or value < minimum:
        raise ValueError('Missing/invalid integer evidence')
    return value


def complete_collection(collection, minimum=0):
    """Validate one M31 bounded() result, not counts across different inventories."""
    if (not isinstance(collection, dict)
            or set(collection) != set(('items', 'complete', 'exhausted', 'processed', 'errors'))):
        raise ValueError('Invalid bounded collection envelope')
    items = collection['items']
    if (collection.get('complete') is not True or collection.get('exhausted') is not True
            or collection.get('errors') != [] or not isinstance(items, list)
            or not minimum <= len(items) <= 128
            or required_integer(collection.get('processed'), 0) != len(items)):
        raise ValueError('Incomplete/inconsistent bounded collection')
    require_read_coverage(collection)
    return items


def sheet_metadata(content):
    """Required nonempty sheet number/name text; no document-local ID comparison."""
    bounded_tree(content)
    if content.get('complete') is not True: raise ValueError('Incomplete inspection')
    require_read_coverage(content)
    values = content['sheet_values']
    return dict((key, required_text(observed(values[key]), False))
                for key in ('number', 'name'))


def local_identity(value, kind):
    if not isinstance(value, dict) or value.get('class') != 'Autodesk.Revit.DB.' + kind:
        raise ValueError('Wrong/missing local identity class')
    eid = required_text(value.get('id'), False)
    uid = required_text(value.get('unique_id'), False)
    if not eid.isdigit() or int(eid) <= 0 or eid != text_type(int(eid)):
        raise ValueError('Invalid/noncanonical local ElementId')
    return eid, uid


def numbering_definition(row, definitions):
    data = observed(row)
    # The current collector's invalid-ID NOT_APPLICABLE marker does not prove
    # that numbering is inapplicable. Do not invent defaults for such revisions.
    eid, uid = local_identity(data.get('identity'), 'RevisionNumberingSequence')
    kind = observed(data['number_type'])
    result = {'number_type': kind, 'name': required_text(observed(data['name']), False)}
    settings = data['settings']
    values = dict((k, required_text(observed(settings[k]))) for k in ('Prefix', 'Suffix'))
    if kind == 'Numeric':
        values['MinimumDigits'] = required_integer(observed(settings['MinimumDigits']), 1)
        values['StartNumber'] = required_integer(observed(settings['StartNumber']), 0)
    elif kind == 'Alphanumeric':
        sequence = settings['sequence']
        items = complete_collection(sequence, minimum=1)
        values['sequence'] = [required_text(v, False) for v in items]
        if len(set(values['sequence'])) != len(items): raise ValueError('Ambiguous numbering tokens')
    else:
        raise ValueError('Unsupported/unestablished numbering applicability')
    result['settings'] = values
    signature = canonical(result)
    for key, record in ((('id', eid), (uid, signature)), (('uid', uid), (eid, signature))):
        if key in definitions and definitions[key] != record:
            raise ValueError('Conflicting local numbering sequence identity/definition')
        definitions[key] = record
    return result


def normalized(content):
    # Direct callers must not bypass report validation with partially normalized data.
    bounded_tree(content)
    if content.get('complete') is not True: raise ValueError('Incomplete inspection')
    require_read_coverage(content)
    rows = []; keys = set(); ids = set(); uids = set(); sequences = []; definitions = {}
    additional = complete_collection(content['additional_revisions'])
    if len(set(additional)) != len(additional): raise ValueError('Duplicate additional revision identity')
    for row in complete_collection(content['revisions']):
        ident = row['identity']
        eid, uid = local_identity(ident, 'Revision')
        if eid in ids or uid in uids: raise ValueError('Duplicate/conflicting local revision identity')
        ids.add(eid); uids.add(uid)
        values = row['values']
        item = dict((k, observed(values[k])) for k in ('Description', 'RevisionDate', 'Issued', 'IssuedBy',
                    'IssuedTo', 'effective_number', 'Visibility', 'explicit_additional'))
        for key in ('Description', 'RevisionDate', 'IssuedBy', 'IssuedTo', 'effective_number', 'Visibility'):
            required_text(item[key])
        for key in ('Issued', 'explicit_additional'):
            if not isinstance(item[key], bool): raise ValueError('Invalid Boolean revision observation')
        if item['explicit_additional'] != (ident['id'] in additional): raise ValueError('Membership disagreement')
        sequences.append(required_integer(observed(values['SequenceNumber']), 1))
        item['numbering'] = numbering_definition(row['numbering'], definitions)
        key = canonical(item)
        if key in keys: raise ValueError('Ambiguous duplicate semantic revisions; no identity mapping established')
        keys.add(key); rows.append(item)
    if not set(additional).issubset(ids): raise ValueError('Additional revision missing from participating revisions')
    if sequences != sorted(set(sequences)): raise ValueError('Invalid/ambiguous revision sequence order')
    mode = observed(content['numbering_mode'])
    if mode not in ('PerSheet', 'PerProject'): raise ValueError('Unsupported revision numbering mode')
    return {'numbering_mode': mode, 'ordered_revisions': rows}


def observed_leaves(value, path='', result=None):
    """Compare only explicit scalar observations; missing reads never equal empty reads."""
    if result is None: result = {}
    if isinstance(value, dict):
        if value.get('status') == 'OBSERVED' and 'value' in value:
            v = value['value']
            if isinstance(v, (dict, list)): observed_leaves(v, path, result)
            else: result[path] = v
        elif 'status' not in value:
            for key in sorted(value):
                if key not in ('identity', 'errors'): observed_leaves(value[key], path+'/'+key, result)
    elif isinstance(value, list):
        for index, child in enumerate(value): observed_leaves(child, path+'/'+str(index), result)
    return result


def compare(source, destination):
    result = dict((key, 'NOT_VERIFIED') for key in DIMENSIONS)
    result.update({'version': VERSION, 'retention_authorized': False,
                   'cleanup_verified': False, 'reasons': [], 'document_distinction': 'NOT_VERIFIED'})
    try:
        left, right = validate(source), validate(destination)
        result['unresolved_content'] = {'source': left['unresolved_content'], 'destination': right['unresolved_content']}
        result['unsupported_content'] = {'source': left.get('unsupported_content', []), 'destination': right.get('unsupported_content', [])}
        if any(result['unsupported_content'].values()):
            result['reasons'].append('Unsupported authored content present; no safe omission or transfer permission')
        # Paths distinguish recorded contexts only, never certify two native objects or stable file identities.
        paths = [observed(c['document']['path']) for c in (left, right)]
        if not all(paths) or os.path.normcase(paths[0]) == os.path.normcase(paths[1]):
            raise ValueError('Distinct saved document contexts required')
        result['document_contexts'] = [c['document'] for c in (left, right)]
        result['reasons'].append('Different recorded paths; native cross-report identity and snapshot consistency NOT_VERIFIED')
        states = [structure(c) for c in (left, right)]
        result['STRUCTURAL_EQUIVALENCE'] = 'MISMATCH' if 'MISMATCH' in states else 'VERIFIED'
        result['structural_scope'] = 'Single same-sheet native schedule/instance pair and one titleblock cardinality; not family equivalence'
        titles = []
        for content in (left, right):
            t = observed(content['titleblocks'][0])
            titles.append(dict((k, observed(t[k])) for k in ('family_name', 'type_name')))
        result['titleblock_characteristics'] = {'observed_names_equal': titles[0] == titles[1],
                                               'definition_equivalence': 'NOT_VERIFIED'}
        if titles[0] != titles[1]: result['STRUCTURAL_EQUIVALENCE'] = 'MISMATCH'
        presentations = [observed_leaves(c['schedules'][0].get('presentation', {})) for c in (left, right)]
        common = set(presentations[0]) & set(presentations[1])
        result['presentation_observed_differences'] = sorted(k for k in common if presentations[0][k] != presentations[1][k])
        if result['presentation_observed_differences']: result['REVISION_PRESENTATION_EQUIVALENCE'] = 'MISMATCH'
        result['presentation_missing_observations'] = sorted(set(presentations[0]) ^ set(presentations[1]))
        a, b = normalized(left), normalized(right)
        result['REVISION_SCALAR_EQUIVALENCE'] = 'VERIFIED' if a == b else 'MISMATCH'
        result['scalar_scope'] = 'Ordered observed values and numbering configuration; not native identity or transfer mapping'
        result['source_normalized'] = a; result['destination_normalized'] = b
        result['project_sequence_observations'] = [[r['values']['SequenceNumber'] for r in c['revisions']['items']] for c in (left, right)]
        result['revision_counts'] = [len(a['ordered_revisions']), len(b['ordered_revisions'])]
        result['reasons'].append('Rendered schedule, complete titleblock definition and native support safe omission remain unverified')
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        result['reasons'].append(str(exc))
    result['OVERALL_EVIDENCE_STATUS'] = 'MISMATCH' if any(result[k] == 'MISMATCH' for k in DIMENSIONS[:-1]) else 'NOT_VERIFIED'
    return result


def approved_output_root():
    base = os.environ.get('LOCALAPPDATA')
    if not base or not os.path.isabs(base): raise ValueError('Absolute LOCALAPPDATA required')
    return os.path.abspath(os.path.join(base, 'PLEGTVOS', 'SheetTransfer', 'experiments', 'M31'))


def output_path(directory):
    # Deliberately support only a NEW immediate child of the existing M31 root.
    # Reject Windows aliases/streams/device paths rather than normalize ambiguity.
    if os.name != 'nt': raise ValueError('Secure output currently requires Windows directory handles')
    directory = text_type(directory)
    if not os.path.isabs(directory) or directory.startswith(('\\\\', '//')):
        raise ValueError('Local absolute output path required')
    drive, tail = os.path.splitdrive(directory)
    if len(drive) != 2 or drive[1] != ':': raise ValueError('Local drive path required')
    parts = tail.replace('/', '\\').split('\\')[1:]
    for part in parts:
        if (not part or part in ('.', '..') or part.rstrip(' .') != part
                or any(c in part for c in ':*?<>|"')
                or any(ord(c) < 32 for c in part)
                or part.split('.')[0].upper() in ('CON','PRN','AUX','NUL')
                or part.split('.')[0].upper() in tuple('COM%d' % n for n in range(1,10))
                or part.split('.')[0].upper() in tuple('LPT%d' % n for n in range(1,10))):
            raise ValueError('Ambiguous/traversing output path rejected')
    target = os.path.abspath(directory)
    root = approved_output_root()
    if os.path.normcase(os.path.dirname(target)) != os.path.normcase(root):
        raise ValueError('Output must be a new immediate child of the approved M31 diagnostic root')
    if len(target) > 220: raise ValueError('Output path too long for verified path contract')
    return target, root


class OutputGuard(object):
    """Pin each ancestor without write/delete sharing; reject all reparse points.

    Windows-only offline filesystem guard. No Revit imports. Failure to obtain or
    inspect a handle denies output. Locks remain held until both files are closed.
    """
    def __init__(self, directory):
        self.target, self.root = output_path(directory)
        self.handles = []

    def __enter__(self):
        import ctypes
        self.c = ctypes
        self.api = ctypes.windll.kernel32
        self.api.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                                        ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
        self.api.CreateFileW.restype = ctypes.c_void_p
        self.api.GetFileInformationByHandleEx.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        self.api.GetFileInformationByHandleEx.restype = ctypes.c_int
        self.api.GetFinalPathNameByHandleW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32]
        self.api.GetFinalPathNameByHandleW.restype = ctypes.c_uint32
        self.api.CloseHandle.argtypes = [ctypes.c_void_p]
        self.api.CloseHandle.restype = ctypes.c_int
        try:
            drive, tail = os.path.splitdrive(self.root)
            path = drive + '\\'
            self.pin(path)
            for component in tail.strip('\\/').split('\\'):
                path = os.path.join(path, component)
                self.pin(path)
            return self
        except Exception:
            self.__exit__(None, None, None)
            raise

    def pin(self, path):
        c = self.c
        # GENERIC_READ (attribute-only access does not pin rename on Windows);
        # FILE_SHARE_READ only; OPEN_EXISTING;
        # FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT.
        handle = self.api.CreateFileW(text_type(path), 0x80000000, 1, None, 3, 0x02200000, None)
        if handle is None or handle == c.c_void_p(-1).value:
            raise ValueError('Cannot securely pin output ancestor (Windows error %s)' % self.api.GetLastError())
        self.handles.append(handle)
        info = (c.c_uint32 * 2)()
        if not self.api.GetFileInformationByHandleEx(handle, 9, c.addressof(info), c.sizeof(info)):
            raise ValueError('Cannot inspect output directory attributes')
        if not (info[0] & 0x10) or info[0] & 0x400:
            raise ValueError('Non-directory or reparse point in output path')
        buffer = c.create_unicode_buffer(32768)
        length = self.api.GetFinalPathNameByHandleW(handle, buffer, len(buffer), 0)
        if not length or length >= len(buffer): raise ValueError('Cannot resolve output directory handle')
        resolved = buffer.value
        if resolved.startswith('\\\\?\\'): resolved = resolved[4:]
        if os.path.normcase(os.path.normpath(resolved)) != os.path.normcase(os.path.normpath(path)):
            raise ValueError('Output directory resolved to an unexpected location')

    def __exit__(self, exc_type, exc, tb):
        failed = False
        for handle in reversed(self.handles):
            if not self.api.CloseHandle(handle): failed = True
        self.handles = []
        if failed: raise ValueError('Output directory handle cleanup could not be verified')


def write_outputs(directory, result):
    target, root = output_path(directory)  # Authorization before serialization or writes.
    payload = json.dumps(result, sort_keys=True, ensure_ascii=True, allow_nan=False, indent=2).encode('ascii')
    readable = b'OFFLINE EVIDENCE ONLY; NO TRANSFER AUTHORIZATION\n'+payload
    if len(readable) > MAX_BYTES: raise ValueError('Comparison output exceeds 8 MiB')
    with OutputGuard(target) as guard:
        os.mkdir(target)  # New directory only. All ancestors already pinned.
        guard.pin(target)  # No file write until the new directory is also pinned.
        for name, data in (('comparison.json', payload), ('comparison.txt', readable)):
            fd = os.open(os.path.join(target, name), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0))
            with os.fdopen(fd, 'wb') as stream: stream.write(data)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 6: raise ValueError('Require --source PATH --destination PATH --output NEW_DIRECTORY')
    args = unique_pairs(list(zip(argv[0::2], argv[1::2])))
    if set(args) != set(('--source', '--destination', '--output')): raise ValueError('Invalid arguments')
    sh = dh = None
    try:
        source, sh = load(args['--source']); destination, dh = load(args['--destination'])
        result = compare(source, destination)
    except (ValueError, IOError, UnicodeError, RuntimeError) as exc:
        result = dict((key, 'NOT_VERIFIED') for key in DIMENSIONS)
        result.update({'version': VERSION, 'retention_authorized': False,
                       'cleanup_verified': False, 'input_error': str(exc)[:512]})
    result['inputs'] = {'source_sha256': sh, 'destination_sha256': dh,
                        'source_path': os.path.abspath(args['--source']), 'destination_path': os.path.abspath(args['--destination'])}
    write_outputs(args['--output'], result)


if __name__ == '__main__': main()
