# -*- coding: utf-8 -*-
"""Read-only, bounded fixture diagnostics. Existing eligibility guard remains authoritative."""
import traceback
import time
import m31_infrastructure
try:
    text_type = unicode
except NameError:
    text_type = str


def error_details():
    import sys
    exc = sys.exc_info()[1]
    try:
        message = text_type(exc)[:2000]
    except Exception:
        message = 'Exception message unavailable'
    try:
        trace = text_type(traceback.format_exc())[-8000:]
    except Exception:
        trace = 'Traceback unavailable'
    return {'type': type(exc).__name__, 'message': message, 'traceback': trace}


class IncompleteRead(ValueError):
    def __init__(self, observed, cause):
        ValueError.__init__(self, 'Incomplete bounded preflight read')
        self.observed = observed
        self.cause = cause


class Diagnostics(object):
    def __init__(self):
        self.rows = []

    def add(self, field, role, expected, actual, passed, element_id=None):
        self.rows.append({'field': field, 'document_role': role, 'element_id': element_id,
                          'expected': expected, 'actual': actual, 'inspected': True,
                          'status': 'PASS' if passed else 'UNSUPPORTED',
                          'reason': 'Observed expected condition' if passed else 'Fixture requires: ' + expected})
        return actual

    def failed(self, field, role, expected, element_id=None):
        import sys
        exc = sys.exc_info()[1]
        self.rows.append({'field': field, 'document_role': role, 'element_id': element_id,
                          'expected': expected, 'actual': getattr(exc, 'observed', None),
                          'inspected': False, 'status': 'INCOMPLETE',
                          'reason': 'API read/collection failed; eligibility unknown',
                          'error': getattr(exc, 'cause', None) or error_details()})

    def check(self, field, role, expected, reader, predicate, element_id=None):
        try:
            value = reader()
            return self.add(field, role, expected, value, predicate(value), element_id)
        except Exception:
            self.failed(field, role, expected, element_id)
            return None

    def skipped(self, field, role, expected, reason):
        self.rows.append({'field': field, 'document_role': role, 'element_id': None,
                          'expected': expected, 'actual': None, 'inspected': False,
                          'status': 'NOT_INSPECTED', 'reason': reason})

    def result(self):
        rows = sorted(self.rows, key=lambda r: (r['document_role'], r['field'], text_type(r['element_id'])))
        incomplete = any(r['status'] in ('INCOMPLETE', 'NOT_INSPECTED') for r in rows)
        rejected = any(r['status'] == 'UNSUPPORTED' for r in rows)
        return {'version': 'M30_PREFLIGHT/1', 'phase': 'before_transactions',
                'status': 'INCOMPLETE' if incomplete else ('REJECTED' if rejected else 'PASS'),
                'complete': not incomplete, 'eligible': not (incomplete or rejected),
                'checks': rows, 'contract_changed': False}


def summary(report):
    if report.get('eligible') is True:
        return 'PRECHECK PASSED (declared M3.0 fixture only)'
    lines = ['PRECHECK FAILED:']
    failures = [r for r in report.get('checks', []) if r['status'] != 'PASS']
    for row in failures[:16]:
        actual = row.get('actual')
        count = actual.get('count') if isinstance(actual, dict) else None
        count_label = ('%s observed; ' % count) if count is not None else ''
        lines.append('- %s.%s: %s%s (%s)' % (row['document_role'], row['field'],
                     count_label, row['reason'], row['status']))
    if len(failures) > 16:
        lines.append('- Additional conditions are recorded in JSON.')
    return '\n'.join(lines)


def element_details(element, api):
    if element is None:
        raise ValueError('Referenced element cannot be resolved')
    row = {'provenance': 'UNKNOWN', 'metadata_errors': {}}
    getters = {'id': lambda: text_type(element.Id.Value),
               'unique_id': lambda: text_type(element.UniqueId),
               'class': lambda: text_type(element.GetType().FullName),
               'name': lambda: api.name(element),
               'owner_view_id': lambda: text_type(element.OwnerViewId.Value),
               'category': lambda: None if element.Category is None else
                    {'id': text_type(element.Category.Id.Value), 'name': text_type(element.Category.Name)}}
    for key in sorted(getters):
        try:
            value = getters[key]()
            row[key] = value[:512] if isinstance(value, text_type) else value
        except Exception:
            row[key] = None
            row['metadata_errors'][key] = error_details()
    cls = (row.get('class') or '').split('.')[-1]
    if cls in ('TextNote', 'Dimension', 'DetailCurve', 'FilledRegion'):
        row['classification'] = 'ANNOTATION_OR_DETAIL_CLASS'
    elif cls in ('Sketch', 'SketchPlane'):
        row['classification'] = 'INTERNAL_OR_SUPPORT_ELEMENT_CANDIDATE'
    elif cls == 'ScheduleSheetInstance':
        row['classification'] = 'SCHEDULE_PLACEMENT'
    else:
        row['classification'] = 'UNCLASSIFIED_VIEW_OWNED_OR_REFERENCED_ELEMENT'
    row['category_status'] = 'AVAILABLE' if row.get('category') is not None else 'UNKNOWN_OR_NOT_APPLICABLE'
    row['metadata_complete'] = not bool(row['metadata_errors'])
    return row


def id_inventory(ids, doc, api, cap=100):
    """Explicit .NET enumeration; retain reported count even if details fail."""
    observed = {'count': None, 'elements': [], 'complete': False, 'detail_cap': cap}
    iterator = None
    seen = set()
    deadline = time.time() + 60
    try:
        try:
            observed['count'] = int(ids.Count)
            iterator = ids.GetEnumerator()
            while iterator.MoveNext():
                if time.time() > deadline:
                    raise ValueError('Diagnostic identity enumeration exceeded cooperative budget')
                if len(observed['elements']) >= cap:
                    raise ValueError('Diagnostic identity detail cap exceeded')
                eid = iterator.Current
                key = text_type(eid.Value)
                if key in seen:
                    raise ValueError('Duplicate referenced identity')
                seen.add(key)
                element = doc.GetElement(eid)
                if element is None:
                    raise ValueError('Unresolved referenced ElementId ' + key)
                observed['elements'].append(element_details(element, api))
            if len(observed['elements']) != observed['count']:
                raise ValueError('Count/enumeration mismatch')
            if time.time() > deadline:
                raise ValueError('Diagnostic identity enumeration budget exceeded at exhaustion')
            observed['elements'].sort(key=lambda row: row.get('id') or '')
        finally:
            if iterator is not None and hasattr(iterator, 'Dispose'):
                iterator.Dispose()
    except Exception:
        raise IncompleteRead(observed, error_details())
    observed['complete'] = True
    return observed


def filter_control(view, doc, api):
    template_id = view.ViewTemplateId
    if template_id == api.DB.ElementId.InvalidElementId:
        return {'template_id': text_type(template_id.Value), 'status': 'NO_TEMPLATE',
                'filters_controlled': False}
    template = doc.GetElement(template_id)
    if template is None or not template.IsTemplate:
        raise ValueError('Assigned template is unavailable or not a template')
    parameter = api.DB.ElementId(api.DB.BuiltInParameter.VIS_GRAPHICS_FILTERS)
    supported = template.GetTemplateParameterIds().Contains(parameter)
    excluded = template.GetNonControlledTemplateParameterIds().Contains(parameter)
    if excluded and not supported:
        raise ValueError('Inconsistent template parameter control sets')
    return {'template': element_details(template, api), 'parameter': 'VIS_GRAPHICS_FILTERS',
            'filters_controlled': bool(supported and not excluded),
            'status': 'CONTROLLED' if supported and not excluded else 'NOT_CONTROLLED'}


def filter_checks(checks, view, doc, api):
    checks.check('filters', 'source', 'zero applied view filters (filters=False)',
                 lambda: id_inventory(view.GetFilters(), doc, api), lambda r: r['count'] == 0)
    # Independently inspect template control even if filter enumeration failed.
    checks.check('filter_template_control', 'source', 'readable template-control information',
                 lambda: filter_control(view, doc, api), lambda r: True)


def diagnose(host, api):
    """Collect independent restrictions, then leave original context validation intact."""
    checks = Diagnostics()
    source, destination, DB = host.source, host.destination, api.DB
    def reference(doc, eid):
        return {'id': text_type(eid.Value), 'element': None if eid == DB.ElementId.InvalidElementId
                else element_details(doc.GetElement(eid), api)}
    checks.check('distinct_documents', 'pair', 'distinct native documents',
                 lambda: api.same_document(source, destination), lambda same: same is False)
    for role, doc in (('source', source), ('destination', destination)):
        def eligible_document(doc=doc):
            state = api.document_state(doc)
            api.validate_destination(state, False, host.acknowledged)
            return state
        checks.check('document_eligibility', role, 'saved unmodified local disposable project',
                     eligible_document, lambda state: True)

    def resolve(field, role, doc, uid, cls):
        try:
            value = api.owned(doc, doc.GetElement(uid), cls)
            checks.add(field, role, 'valid document-owned ' + cls.__name__, element_details(value, api), True)
            return value
        except Exception:
            checks.failed(field, role, 'valid document-owned selection')
            return None

    view = resolve('source_plan', 'source', source, host.source_uid, DB.ViewPlan)
    plan_type = resolve('plan_type', 'destination', destination, host.type_uid, DB.ViewFamilyType)
    resolve('level', 'destination', destination, host.level_uid, DB.Level)
    checks.check('titleblock_type', 'destination', 'valid destination ViewBased title-block symbol',
                 lambda: api.symbol_info(destination, destination.GetElement(host.symbol_uid)), lambda r: True)
    if plan_type is not None:
        checks.check('plan_family', 'destination', 'FloorPlan',
                     lambda: text_type(plan_type.ViewFamily), lambda v: v == 'FloorPlan')
        checks.check('default_view_template', 'destination', 'no assigned default template',
                     lambda: reference(destination, api.parameter_id(plan_type, DB.BuiltInParameter.DEFAULT_VIEW_TEMPLATE)),
                     lambda v: v['id'] == text_type(DB.ElementId.InvalidElementId.Value))
    else:
        checks.skipped('default_view_template', 'destination', 'no default template', 'Plan type unavailable')

    if view is None:
        checks.skipped('source_fixture', 'source', 'eligible source plan and sheet', 'Source plan unavailable')
        return checks.result()
    for field, expected, reader, predicate in (
        ('view_type', 'FloorPlan', lambda: text_type(view.ViewType), lambda v: v == 'FloorPlan'),
        ('template', 'not a template', lambda: bool(view.IsTemplate), lambda v: v is False),
        ('dependent', 'no primary-view dependency', lambda: reference(source, view.GetPrimaryViewId()), lambda v: v['id'] == '-1'),
        ('view_template', 'no assigned template', lambda: reference(source, view.ViewTemplateId), lambda v: v['id'] == '-1'),
        ('scope_box', 'no scope-box assignment', lambda: reference(source, api.parameter_id(view, DB.BuiltInParameter.VIEWER_VOLUME_OF_INTEREST_CROP)), lambda v: v['id'] == '-1'),
        ('crop_active', 'inactive crop', lambda: bool(view.CropBoxActive), lambda v: v is False),
        ('crop_visible', 'invisible crop', lambda: bool(view.CropBoxVisible), lambda v: v is False),
        ('scale', 'positive view scale', lambda: view.Scale, lambda v: v > 0)):
        checks.check(field, 'source', expected, reader, predicate)
    filter_checks(checks, view, source, api)
    checks.check('supported_view_properties', 'source', 'readable supported display properties',
                 lambda: api.plan_properties(view), lambda r: True)
    checks.check('has_dependents', 'source', 'zero dependent views',
                 lambda: id_inventory(view.GetDependentViewIds(), source, api), lambda r: r['count'] == 0)

    def inventory(doc, owner, label):
        observed = {'count': None, 'elements': [], 'complete': False,
                    'collector_exhaustion_observed': False, 'metadata_complete': False,
                    'collection': label, 'detail_cap': 100,
                    'owner_view_id': text_type(owner.Value)}
        try:
            values = api.collect(doc, owner=owner, cap=100, collection_name=label,
                                 document_role='source')
            observed['collector_exhaustion_observed'] = True
            observed['count'] = len(values)
            rows = []
            owner_element = doc.GetElement(owner)
            for e in values:
                detail = element_details(e, api)
                detail['infrastructure'] = m31_infrastructure.classify(e, owner_element, doc)
                rows.append(detail)
            observed['unsupported_count'] = sum(1 for r in rows if not r['infrastructure']['accepted'])
            observed['elements'] = sorted(rows, key=lambda r: r.get('id') or '')
            keys = [r.get('id') for r in rows]
            if None in keys or len(set(keys)) != len(keys):
                raise ValueError('Missing/duplicate owned-element identity')
            observed['metadata_complete'] = all(r['metadata_complete'] for r in rows)
            observed['complete'] = True
            return observed
        except Exception:
            raise IncompleteRead(observed, error_details())

    def conflicts(cls, getter, wanted, cap):
        value = wanted()
        rows = []
        for element in api.collect(destination, cls=cls, cap=cap):
            if getter(element).lower() == value.lower():
                rows.append(element_details(element, api))
        rows.sort(key=lambda r: r.get('id') or '')
        return {'value': value, 'count': len(rows), 'elements': rows}
    checks.check('plan_annotations', 'source', 'zero plan-owned elements except verified infrastructure',
                 lambda: inventory(source, view.Id, 'diagnostic_plan_owned'), lambda r: r['unsupported_count'] == 0)
    checks.check('view_name_conflict', 'destination', 'no conflicting view name',
                 lambda: conflicts(DB.View, api.name, lambda: api.name(view), 5000),
                 lambda r: bool(r['value']) and r['count'] == 0)

    placements = []
    def placement_read():
        for vp in api.collect(source, cls=DB.Viewport, cap=2000, collection_name='diagnostic_viewports'):
            if vp.ViewId == view.Id:
                placements.append(vp)
        if len(placements) > 100:
            raise ValueError('Associated viewport detail cap exceeded')
        return {'count': len(placements), 'elements': sorted([element_details(vp, api) for vp in placements], key=lambda r: r.get('id') or '')}
    placement_result = checks.check('associated_sheet_count', 'source', 'exactly one associated viewport/sheet',
                                    placement_read, lambda r: r['count'] == 1)
    if placement_result is None or len(placements) != 1:
        checks.skipped('sheet_fixture', 'source', 'one eligible associated sheet', 'No unique source sheet association')
        return checks.result()
    vp = placements[0]
    checks.check('rotated_viewport', 'source', 'None', lambda: text_type(vp.Rotation), lambda r: r == 'None')
    def position():
        point = api.point(vp.GetBoxCenter())
        api.require_placement(point, point)
        return point
    checks.check('viewport_center', 'source', 'finite sheet-space point', position, lambda r: True)
    try:
        sheet = api.owned(source, source.GetElement(vp.SheetId), DB.ViewSheet)
    except Exception:
        checks.failed('sheet', 'source', 'valid owned ViewSheet')
        return checks.result()
    checks.add('sheet', 'source', 'valid associated ViewSheet', element_details(sheet, api), True)
    checks.check('sheet_name', 'source', 'readable sheet name', lambda: api.name(sheet), lambda r: True)
    for field, expected, reader, predicate in (
        ('placeholder', 'not a placeholder', lambda: bool(sheet.IsPlaceholder), lambda v: v is False),
        ('viewport_count', 'one viewport', lambda: sheet.GetAllViewports().Count, lambda v: v == 1),
        ('revisions', 'zero revisions', lambda: sheet.GetAllRevisionIds().Count, lambda v: v == 0)):
        checks.check(field, 'source', expected, reader, predicate)
    content = checks.check('sheet_owned_inventory', 'source', 'complete bounded inventory',
                          lambda: inventory(source, sheet.Id, 'diagnostic_sheet_owned'), lambda r: r['complete'])
    if content is not None:
        blocks, extra, schedules = [], [], []
        for row in content['elements']:
            category = row.get('category')
            if category and category['id'] == text_type(DB.ElementId(DB.BuiltInCategory.OST_TitleBlocks).Value) and row.get('class') == 'Autodesk.Revit.DB.FamilyInstance':
                blocks.append(row)
            elif row.get('id') != text_type(vp.Id.Value) and not row['infrastructure']['accepted']:
                extra.append(row)
                if row['classification'] == 'SCHEDULE_PLACEMENT': schedules.append(row)
        checks.add('titleblock_count', 'source', 'one title-block instance', {'count': len(blocks), 'elements': blocks}, len(blocks) == 1)
        checks.add('sheet_extra', 'source', 'zero extra sheet-owned elements', {'count': len(extra), 'elements': extra}, not extra)
        checks.add('schedules', 'source', 'zero schedule placements', {'count': len(schedules), 'elements': schedules}, not schedules)
    else:
        for field, expected in (('sheet_extra', 'zero extra sheet-owned elements'),
                                ('schedules', 'zero schedule placements'),
                                ('titleblock_count', 'one title-block instance')):
            checks.skipped(field, 'source', expected, 'Sheet inventory incomplete')
    checks.check('sheet_number_conflict', 'destination', 'no conflicting sheet number',
                 lambda: conflicts(DB.ViewSheet, lambda s: text_type(s.SheetNumber), lambda: text_type(sheet.SheetNumber), 2000),
                 lambda r: bool(r['value']) and r['count'] == 0)
    return checks.result()
