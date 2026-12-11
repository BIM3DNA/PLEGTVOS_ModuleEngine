"""Bounded read-only evidence assessment. Never grants omission or retention.

The caller supplies live collected reports and the reviewed value-only revision
rules. No offline files or comparator main/compare/output functions are called.
"""
import hashlib


def assess(source, destination, source_sheet, destination_sheet, symbol, rules):
    result = dict((key, 'NOT_VERIFIED') for key in (
        'structure', 'revision_scalars', 'sheet_metadata', 'titleblock_identity',
        'presentation', 'native_support', 'safe_omission'))
    result.update(retention_authorized=False, errors=[], required_complete=False,
                  scope='Observed live selected sheets; not full fidelity')
    try:
        left, right = rules.validate(source), rules.validate(destination)
        if source['sheet'] != source_sheet or destination['sheet'] != destination_sheet:
            raise ValueError('Selected live sheet mapping mismatch')
        for report in (source, destination):
            rules.local_identity(report['sheet'], 'ViewSheet')
        for content in (left, right):
            ids, uids = set(), set()
            identities = [content['sheet']]
            identities.extend(r['identity'] for r in content['schedules'] + content['instances'])
            identities.extend(r['identity'] for r in content['unresolved_content'])
            identities.extend(rules.observed(r)['identity'] for r in content['titleblocks'])
            for identity in identities:
                eid, uid = rules.local_identity(identity, identity['class'].split('.')[-1])
                if eid in ids or uid in uids:
                    raise ValueError('Duplicate sheet content identity')
                ids.add(eid); uids.add(uid)
        states = [rules.structure(c) for c in (left, right)]
        result['structure'] = 'VERIFIED' if states == ['VERIFIED', 'VERIFIED'] else 'MISMATCH'
        values = [rules.normalized(c) for c in (left, right)]
        result['revision_scalars'] = 'VERIFIED' if values[0] == values[1] else 'MISMATCH'
        result['revision_counts'] = [len(v['ordered_revisions']) for v in values]
        result['empty_revision_observed'] = result['revision_counts'] == [0, 0]
        metadata = [rules.sheet_metadata(c) for c in (left, right)]
        result['sheet_metadata'] = 'VERIFIED' if metadata[0] == metadata[1] else 'MISMATCH'
        title = rules.observed(right['titleblocks'][0])
        rules.local_identity(title['symbol'], 'FamilySymbol')
        result['titleblock_identity'] = 'VERIFIED' if title['symbol'] == symbol else 'MISMATCH'
        # Ownership of the selected instance/symbol is additionally checked live
        # by the adapter; this does not certify full family definition equivalence.
        result['titleblock_definition'] = 'NOT_VERIFIED'
        presentations = [rules.observed_leaves(c['schedules'][0].get('presentation', {}))
                         if len(c['schedules']) == 1 else {} for c in (left, right)]
        common = set(presentations[0]) & set(presentations[1])
        result['presentation_differences'] = sorted(k for k in common
            if presentations[0][k] != presentations[1][k])
        result['presentation_missing'] = sorted(set(presentations[0]) ^ set(presentations[1]))
        if result['presentation_differences']: result['presentation'] = 'MISMATCH'
        result['unsupported_content'] = [c.get('unsupported_content', []) for c in (left, right)]
        result['unresolved_content'] = [c['unresolved_content'] for c in (left, right)]
        result['unresolved_counts'] = [len(c['unresolved_content']) for c in (left, right)]
        # These are count observations, not identity or semantic mapping.
        result['support_count_changed'] = result['unresolved_counts'][0] != result['unresolved_counts'][1]
        result['input_sha256'] = [hashlib.sha256(rules.canonical(r).encode('ascii')).hexdigest()
                                  for r in (source, destination)]
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        # ASCII-only errors remain serializable on IronPython regardless of API names.
        result['errors'].append({'type': type(exc).__name__, 'message': ascii_error(exc)})
    return result


def ascii_error(exc):
    try:
        return str(exc).encode('ascii', 'backslashreplace').decode('ascii')[:1024]
    except Exception:
        return 'Diagnostic message unavailable; exception type preserved'
