# -*- coding: utf-8 -*-
"""Pure, bounded F2 comparison; never infer mapping from return order."""
import math

TOLERANCE = 1e-6  # Revit internal feet for positions/lengths; vectors dimensionless.


def equivalent(a, b):
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(equivalent(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(equivalent(x, y) for x, y in zip(a, b))
    if isinstance(a, float) or isinstance(b, float):
        try:
            return not any(math.isnan(x) or math.isinf(x) for x in (float(a), float(b))) and abs(a-b) <= TOLERANCE
        except (TypeError, ValueError):
            return False
    return a == b


def require_fixture(rows):
    if len(rows) != 2 or sorted(r.get('kind', '') for r in rows) != ['DETAIL_LINE', 'TEXT_NOTE']:
        raise ValueError('Strict F2 requires exactly one supported detail line and one supported text note')
    if any(r.get('status') != 'SUPPORTED' for r in rows):
        raise ValueError('Unsupported/unresolved fixture content')
    if len(set(r['unique_id'] for r in rows)) != len(rows):
        raise ValueError('Duplicate source identity')


def map_content(source, destination):
    if len(source) > 100 or len(destination) > 100:
        raise ValueError('Mapping limit exceeded')
    used = set()
    result = []
    for row in sorted(source, key=lambda x: x['unique_id']):
        matches = [d for d in destination if d['kind'] == row['kind'] and
                   equivalent(row['signature'], d['signature'])]
        if len(matches) != 1 or matches[0]['unique_id'] in used:
            raise ValueError('Unresolved or ambiguous source-to-destination mapping')
        target = matches[0]
        used.add(target['unique_id'])
        result.append({'source_unique_id': row['unique_id'], 'destination_unique_id': target['unique_id'],
                       'kind': row['kind'], 'basis': 'geometry/text/type signature; not ID order'})
    if len(used) != len(destination):
        raise ValueError('Unexpected or duplicate destination content')
    return result


def require_view(actual, expected):
    for key in ('view_type', 'view_family', 'scale', 'template_id'):
        if actual[key] != expected[key]:
            raise ValueError('Destination view property mismatch: ' + key)
