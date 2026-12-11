# -*- coding: utf-8 -*-
import math
TOLERANCE = 1e-6

def require_point(point):
    if point is None or len(point) != 3:
        raise ValueError('Missing viewport center')
    for value in point:
        if math.isnan(value) or math.isinf(value):
            raise ValueError('Nonfinite viewport center')


def require_placement(actual, expected):
    """Viewport sheet-space XY only; finite XYZ required, Z is diagnostic."""
    require_point(actual)
    require_point(expected)
    for a, b in zip(actual[:2], expected[:2]):
        if abs(a - b) > TOLERANCE:
            raise ValueError('Viewport sheet-space XY center mismatch')


def require_names(view_name, sheet_number, view_names, sheet_numbers):
    # Deterministic policy: preserve source values; reject, never suffix/retry.
    if not view_name or not sheet_number:
        raise ValueError('Missing source name/number')
    if view_name.lower() in [x.lower() for x in view_names]:
        raise ValueError('Destination view-name conflict')
    if sheet_number.lower() in [x.lower() for x in sheet_numbers]:
        raise ValueError('Destination sheet-number conflict')


def require_fixture(row):
    if row.get('view_type') != 'FloorPlan' or row.get('template') is not False or row.get('dependent') not in (True, False):
        raise ValueError('Select one non-template primary floor plan')
    for key in ('associated_sheet_count','viewport_count','titleblock_count'):
        if row.get(key) != 1: raise ValueError('Expected exactly one ' + key)
    if row.get('placeholder') is not False: raise ValueError('Placeholder sheet unsupported')
    if row.get('scale',0) <= 0: raise ValueError('Invalid source scale')
    require_point(row.get('center'))
    if row.get('content_complete') is not True: raise ValueError('Relevant content inventory incomplete')
    # Owned support content is reported, not asserted absent. No blanket safe/internal label.
    return row


MAX_PLANS = 3

def require_selection(ids):
    if len(ids) != 3:
        raise ValueError('Expected exactly two primaries and one dependent')
    if any(not uid for uid in ids) or len(set(ids)) != len(ids):
        raise ValueError('Duplicate or missing source view identity')
    return sorted(ids)


def require_batch(rows):
    require_selection([r['source_view']['unique_id'] for r in rows])
    for key in ('source_sheet','source_viewport'):
        ids=[r[key]['unique_id'] for r in rows]
        if any(not uid for uid in ids) or len(set(ids)) != len(ids):
            raise ValueError('Shared or ambiguous '+key+' unsupported in this batch fixture')
    names=[r['properties']['name'].lower() for r in rows]
    numbers=[r['sheet_number'].lower() for r in rows]
    if len(set(names))!=len(names):raise ValueError('Duplicate source view names')
    if len(set(numbers))!=len(numbers):raise ValueError('Duplicate source sheet numbers')
    for row in rows:require_fixture(row['fixture'])
    primary = [r for r in rows if r['fixture']['dependent'] is False]
    children = [r for r in rows if r['fixture']['dependent'] is True]
    if len(primary) != 2 or len(children) != 1:
        raise ValueError('Exactly two primaries and one dependent required')
    child = children[0]
    parents = [r for r in primary if r['source_view'] == child.get('source_parent')]
    if len(parents) != 1: raise ValueError('Dependent parent identity mismatch')
    parent = parents[0]
    for row in primary:
        expected_children = [child['source_view']] if row is parent else []
        if row.get('source_children') != expected_children or row.get('source_parent') is not None:
            raise ValueError('Incomplete or ambiguous primary dependent closure')
        if row.get('source_scope') is not None or row['properties']['crop_active'] or row['properties']['crop_visible']:
            raise ValueError('Primaries must have no scope and disabled crop flags')
    if child.get('source_children') != []:
        raise ValueError('Unsupported nested relationship')
    for key in ('scale','detail_level','display_style','discipline'):
        if child['properties'][key] != parent['properties'][key]:
            raise ValueError('Unsupported dependent display difference: ' + key)
    if parent['properties']['crop_active'] or parent['properties']['crop_visible']:
        raise ValueError('Primary must remain uncropped')
    if child['properties']['crop_active'] is not True or child['properties']['crop_visible'] is not False:
        raise ValueError('Scope-dependent requires active, hidden crop')
    if parent.get('source_scope') is not None or not child.get('source_scope'):
        raise ValueError('Only dependent may have the one required scope assignment')
    return sorted(primary, key=lambda r:r['source_view']['unique_id']) + [child]
