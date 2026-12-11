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
    require_point(actual)
    require_point(expected)
    for a, b in zip(actual, expected):
        if abs(a - b) > TOLERANCE:
            raise ValueError('Viewport center mismatch')


def require_names(view_name, sheet_number, view_names, sheet_numbers):
    # Deterministic policy: preserve source values; reject, never suffix/retry.
    if not view_name or not sheet_number:
        raise ValueError('Missing source name/number')
    if view_name.lower() in [x.lower() for x in view_names]:
        raise ValueError('Destination view-name conflict')
    if sheet_number.lower() in [x.lower() for x in sheet_numbers]:
        raise ValueError('Destination sheet-number conflict')


def require_fixture(row):
    if row.get('view_type') != 'FloorPlan' or row.get('template') is not False or row.get('dependent') is not False:
        raise ValueError('Select one non-template primary floor plan')
    for key in ('associated_sheet_count','viewport_count','titleblock_count'):
        if row.get(key) != 1: raise ValueError('Expected exactly one ' + key)
    if row.get('placeholder') is not False: raise ValueError('Placeholder sheet unsupported')
    if row.get('scale',0) <= 0: raise ValueError('Invalid source scale')
    require_point(row.get('center'))
    if row.get('content_complete') is not True: raise ValueError('Relevant content inventory incomplete')
    # Owned support content is reported, not asserted absent. No blanket safe/internal label.
    return row
