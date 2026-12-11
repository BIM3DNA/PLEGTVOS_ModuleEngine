# -*- coding: utf-8 -*-
"""Revit read adapter. No transfer modules or model-writing operations."""
import time
from Autodesk.Revit import DB
from System import Enum
from inspect31 import LIMITS, bounded, read, value, text, failure, predicate, record_bound


def identity(e):
    if e is None: return None
    return {'id': text(e.Id.Value), 'unique_id': text(e.UniqueId), 'class': text(e.GetType().FullName)}


def reference(doc, eid):
    number = text(eid.Value)
    if eid == DB.ElementId.InvalidElementId:
        return {'id': number, 'status': 'INVALID_OR_NOT_ASSIGNED'}
    # Other negative IDs can be documented parameter enum sentinels; not fabricate elements.
    if eid.Value < 0: return {'id': number, 'status': 'NEGATIVE_SENTINEL_UNRESOLVED'}
    element = doc.GetElement(eid)
    return {'id': number, 'status': 'RESOLVED' if element is not None else 'MISSING_REFERENCE',
            'identity': identity(element)}


def category(cat):
    if cat is None: return {'status': 'ABSENT', 'builtin': None}
    return {'status': 'OBSERVED', 'id': text(cat.Id.Value), 'name': text(cat.Name),
            'builtin': Enum.GetName(DB.BuiltInCategory, int(cat.Id.Value))}


def collect(doc, deadline, cls=None, owner=None, cap=100):
    if cls is None and owner is None: raise ValueError('Native filter required')
    collector = None
    result = None
    try:
        collector = DB.FilteredElementCollector(doc)
        if cls is not None: collector = collector.OfClass(cls)
        if owner is not None: collector = collector.OwnedByView(owner)
        def iterator():
            it = collector.GetElementIterator(); it.Reset(); return it
        result = bounded(iterator, lambda e: e, cap, deadline)
    except Exception as exc:
        result = {'items': [], 'complete': False, 'exhausted': False, 'processed': 0, 'errors': [failure(exc)]}
    finally:
        if collector is not None:
            try: collector.Dispose()
            except Exception as exc:
                result['complete'] = False; result['errors'].append(failure(exc))
    return result


def coverage(result):
    return {k: v for k, v in result.items() if k != 'items'}


def parameters(e, doc, deadline):
    def convert(p):
        row = {'id': read(lambda: text(p.Id.Value)), 'name': read(lambda: text(p.Definition.Name)),
               'storage': read(lambda: text(p.StorageType))}
        if value(row['storage']) == 'ElementId':
            row['reference'] = read(lambda: reference(doc, p.AsElementId()))
        return row
    result = bounded(lambda: e.Parameters.ForwardIterator(), convert, LIMITS['parameters'], deadline)
    result['items'].sort(key=lambda r: (value(r['id']) or '', value(r['name']) or ''))
    return result


def dependents(e, doc, deadline):
    result = bounded(lambda: e.GetDependentElements(None).GetEnumerator(),
                     lambda eid: read(lambda: reference(doc, eid)), LIMITS['dependents'], deadline)
    result['items'].sort(key=lambda r: (value(r) or {}).get('id', ''))
    return result


def crop(view):
    box = view.CropBox
    if box is None: return None
    try:
        return {'min': [box.Min.X, box.Min.Y, box.Min.Z], 'max': [box.Max.X, box.Max.Y, box.Max.Z],
                'meaning': 'Numeric crop bounds; no identity link to generic ExtentElem established'}
    finally: box.Dispose()


def inspect_element(e, doc, owner, deadline):
    row = {'identity': read(lambda: identity(e)), 'name': read(lambda: text(DB.Element.Name.__get__(e))),
           'category': read(lambda: category(e.Category)), 'owner': read(lambda: reference(doc, e.OwnerViewId)),
           'type': read(lambda: reference(doc, e.GetTypeId())), 'references': {}, 'complete': True}
    kind = (value(row['identity']) or {}).get('class')
    refs = row['references']
    if isinstance(e, DB.View):
        for key in ('SketchPlane', 'SunAndShadowSettings'):
            refs[key] = read(lambda key=key: identity(getattr(e, key)))
        refs['ViewTemplateId'] = read(lambda: reference(doc, e.ViewTemplateId))
        refs['primary_view'] = read(lambda: reference(doc, e.GetPrimaryViewId()))
        refs['crop_active'] = read(lambda: bool(e.CropBoxActive))
        refs['crop_visible'] = read(lambda: bool(e.CropBoxVisible))
        refs['crop_bounds'] = read(lambda: crop(e))
    if isinstance(e, DB.ViewSchedule):
        refs['IsTitleblockRevisionSchedule'] = read(lambda: bool(e.IsTitleblockRevisionSchedule))
    if isinstance(e, DB.ScheduleSheetInstance):
        refs['IsTitleblockRevisionSchedule'] = read(lambda: bool(e.IsTitleblockRevisionSchedule))
        refs['ScheduleId'] = read(lambda: reference(doc, e.ScheduleId))
    if isinstance(e, DB.Viewport):
        refs['ViewId'] = read(lambda: reference(doc, e.ViewId))
        refs['SheetId'] = read(lambda: reference(doc, e.SheetId))
    if isinstance(e, DB.GraphicsStyle):
        refs['GraphicsStyleCategory'] = read(lambda: category(e.GraphicsStyleCategory))
        refs['GraphicsStyleCategory.Parent'] = read(lambda: category(e.GraphicsStyleCategory.Parent))
        refs['GraphicsStyleType'] = read(lambda: text(e.GraphicsStyleType))
    row['parameters'] = parameters(e, doc, deadline)
    row['dependents'] = dependents(e, doc, deadline)
    row['predicate'] = predicate(e, owner, doc)
    row['provenance'] = 'NOT_ESTABLISHED'
    row['extent_identity'] = 'UNKNOWN: numeric crop bounds and generic names do not establish a public semantic identity'
    row['complete'] = not has_errors(row)
    return record_bound(row)


def has_errors(obj):
    if isinstance(obj, dict):
        if obj.get('status') in ('READ_ERROR', 'MISSING_REFERENCE') or obj.get('complete') is False or obj.get('reads_complete') is False:
            return True
        return any(has_errors(v) for v in obj.values())
    if isinstance(obj, list): return any(has_errors(v) for v in obj)
    return False


def relationships(rows, plan_id, sheet_id):
    # Direct observed edges only. No recursive closure or inferred acceptance.
    incoming = {}
    assigned = {}
    automatic = set()
    sun = set()
    for row in rows:
        eid = (value(row.get('identity', {})) or {}).get('id')
        refs = row.get('references', {})
        if value(refs.get('IsTitleblockRevisionSchedule', {})) is True: automatic.add(eid)
        if (value(row.get('identity', {})) or {}).get('class') == 'Autodesk.Revit.DB.SunAndShadowSettings': sun.add(eid)
        for prop in ('SketchPlane', 'SunAndShadowSettings'):
            target = (value(refs.get(prop, {})) or {}).get('id')
            if target is not None: assigned.setdefault(target, []).append({'owner_id': eid, 'property': prop})
    for row in rows:
        source = (value(row.get('identity', {})) or {}).get('id')
        for ref in row.get('dependents', {}).get('items', []):
            target = (value(ref) or {}).get('id')
            if source is not None and target is not None:
                incoming.setdefault(target, []).append(source)
    for row in rows:
        eid = (value(row.get('identity', {})) or {}).get('id')
        owner_id = (value(row.get('owner', {})) or {}).get('id')
        row['associations'] = {'selected_plan_owner': owner_id == plan_id,
                               'selected_sheet_owner': sheet_id is not None and owner_id == sheet_id,
                               'direct_logical_parents_observed': sorted(set(incoming.get(eid, []))),
                               'automatic_revision_parents_observed': sorted(set(incoming.get(eid, [])) & automatic),
                               'sun_settings_parents_observed': sorted(set(incoming.get(eid, [])) & sun),
                               'assigned_view_properties': sorted(assigned.get(eid, []), key=lambda r: (r['owner_id'], r['property'])),
                               'dependency_meaning': 'Logical/deletion relationship only; not provenance or transfer permission',
                               'accepted_for_transfer': False}
    return [record_bound(r) for r in rows]


def inspect(doc, plan, progress=None):
    deadline = time.time() + LIMITS['seconds']
    report = {'version': 'PLEGTVOS_M31_RELATIONSHIPS/1', 'status': 'INCOMPLETE', 'complete': False,
              'limits': dict(LIMITS), 'cleanup_verified': False, 'transaction_started': False,
              'acceptance_changed': False, 'snapshot_consistency': 'NOT_VERIFIED',
              'full_model_invariance': 'NOT_VERIFIED', 'collections': {}, 'errors': [], 'elements': []}
    report['document'] = {'title': read(lambda: text(doc.Title)), 'path': read(lambda: text(doc.PathName)),
                          'project_information_unique_id': read(lambda: text(doc.ProjectInformation.UniqueId)),
                          'stable_file_identity': 'NOT_ESTABLISHED'}
    if not doc.IsValidObject or doc.IsLinked or doc.IsFamilyDocument or not plan.Document.Equals(doc):
        raise ValueError('Invalid selected project/plan ownership')
    if not isinstance(plan, DB.ViewPlan) or plan.IsTemplate or plan.ViewType != DB.ViewType.FloorPlan:
        raise ValueError('Select a non-template floor plan')
    report['plan'] = identity(plan)
    if progress: progress('Collecting direct plan and sheet ownership')
    viewports = collect(doc, deadline, cls=DB.Viewport, cap=LIMITS['viewports'])
    report['collections']['viewports'] = coverage(viewports)
    placements = []
    for vp in viewports['items']:
        result = read(lambda: vp.ViewId == plan.Id)
        if result['status'] != 'OBSERVED': report['errors'].append(result)
        elif result['value']: placements.append(vp)
    report['associated_viewports'] = sorted([identity(vp) for vp in placements], key=lambda r: r['id'])
    sheet = None
    if viewports['complete'] and not report['errors'] and len(placements) == 1:
        result = read(lambda: doc.GetElement(placements[0].SheetId))
        possible = value(result)
        if isinstance(possible, DB.ViewSheet) and possible.Document.Equals(doc): sheet = possible
        else: report['errors'].append({'stage': 'sheet_association', 'reason': 'Sheet unresolved', 'read': result if possible is None else 'Wrong type'})
    else: report['errors'].append({'stage': 'sheet_association', 'reason': 'No unique complete viewport association; sheet NOT_INSPECTED'})
    report['sheet'] = identity(sheet)
    objects = {text(plan.Id.Value): (plan, plan)}
    for label, owner in (('plan_owned', plan), ('sheet_owned', sheet)):
        if owner is None:
            report['collections'][label] = {'complete': False, 'status': 'NOT_INSPECTED'}; continue
        objects[text(owner.Id.Value)] = (owner, owner)
        result = collect(doc, deadline, owner=owner.Id, cap=LIMITS['owned'])
        report['collections'][label] = coverage(result)
        seen = set()
        for e in result['items']:
            key = text(e.Id.Value)
            if key in seen or (key in objects and objects[key][1].Id != owner.Id):
                report['errors'].append({'stage': label, 'reason': 'Duplicate/ambiguous ownership', 'id': key})
            seen.add(key); objects[key] = (e, owner)
    for index, key in enumerate(sorted(objects)):
        if time.time() > deadline or index >= LIMITS['nodes']:
            report['errors'].append({'stage': 'elements', 'reason': 'Cooperative/node limit', 'remaining': len(objects)-index}); break
        if progress and index % 10 == 0: progress('Inspecting object %s/%s; ElementId %s' % (index + 1, len(objects), key))
        e, owner = objects[key]
        report['elements'].append(inspect_element(e, doc, owner, deadline))
    report['elements'] = relationships(report['elements'], text(plan.Id.Value), text(sheet.Id.Value) if sheet is not None else None)
    # complete applies to requested read coverage only, never classification or snapshot consistency.
    report['complete'] = not report['errors'] and not has_errors(report['collections']) and not has_errors(report['document']) and all(r.get('complete') for r in report['elements'])
    if report['complete']: report['status'] = 'OBSERVED_WITH_DECLARED_LIMITATIONS'
    return report
