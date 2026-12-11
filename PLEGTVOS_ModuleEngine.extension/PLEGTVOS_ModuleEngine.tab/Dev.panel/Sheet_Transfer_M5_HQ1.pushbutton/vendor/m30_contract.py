# -*- coding: utf-8 -*-
"""Pure, fail-closed M3.0 fixture and placement rules."""
import math

TOLERANCE = 1e-6  # Revit internal feet
UNSUPPORTED = ['model_geometry: NOT_TRANSFERRED', 'view_range: NOT_TRANSFERRED',
               'category_and_element_overrides: NOT_TRANSFERRED',
               'viewport_type_and_label_layout: NOT_TRANSFERRED',
               'titleblock_family_equivalence: NOT_VERIFIED',
               'crop_geometry: UNSUPPORTED (inactive crop only)',
               'Undo_and_external_addin_effects: NOT_VERIFIED',
               'full_document_semantics: NOT_VERIFIED']


def require_fixture(row):
    for key in ('distinct_documents', 'level_valid', 'plan_type_valid', 'block_type_valid'):
        if row.get(key) is not True:
            raise ValueError('M3.0 fixture rejected: ' + key)
    if row.get('view_type') != 'FloorPlan':
        raise ValueError('Expected source FloorPlan')
    for key in ('template', 'dependent', 'has_dependents', 'scope_box', 'crop_active',
                'crop_visible', 'view_template', 'filters', 'plan_annotations',
                'sheet_extra', 'rotated_viewport', 'placeholder', 'revisions'):
        if row.get(key) is not False:
            raise ValueError('Unsupported or unknown fixture: ' + key)
    if row.get('viewport_count') != 1 or row.get('titleblock_count') != 1:
        raise ValueError('Exactly one viewport and title block required')
    if row.get('associated_sheet_count') != 1:
        raise ValueError('Exactly one associated source sheet required')
    if row.get('scale', 0) <= 0:
        raise ValueError('Invalid source scale')
    require_point(row.get('center'))
    return row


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
