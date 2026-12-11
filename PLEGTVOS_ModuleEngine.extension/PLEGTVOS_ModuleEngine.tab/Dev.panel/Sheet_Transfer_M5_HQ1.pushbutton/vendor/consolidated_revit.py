# -*- coding: utf-8 -*-
"""The only Revit mutation boundary for the development-only OVT_CONSOLIDATED experiment."""
import os
import time
import sys
import uuid
from Autodesk.Revit import DB
from consolidated_core import validate_destination
import consolidated_scopes
import consolidated_type_inspection as type_inspection
from consolidated_geometry import equivalent,require_frames,choose_existing
from consolidated_reporting import text_type, write

_UNRESOLVED = []


def name(element):
    return text_type(DB.Element.Name.__get__(element))


def identity(element):
    if element is None or not element.IsValidObject or not element.UniqueId:
        raise ValueError('Element identity unavailable')
    return {'id': text_type(element.Id.Value), 'unique_id': text_type(element.UniqueId)}


def same_document(source, destination):
    # Native object equality, never a path or ProjectInformation element UID test.
    if not source.IsValidObject or not destination.IsValidObject:
        raise ValueError('Document identity unavailable: invalid object')
    forward = source.Equals(destination)
    reverse = destination.Equals(source)
    if forward not in (True, False) or reverse not in (True, False) or forward != reverse:
        raise ValueError('Document identity unavailable: inconsistent native equality')
    return bool(forward)


def document_state(doc):
    path = text_type(doc.PathName)
    return {'valid': bool(doc.IsValidObject), 'project': not doc.IsFamilyDocument,
            'saved_local': bool(path and os.path.isabs(path) and not path.startswith('\\\\')
                                and path.lower().endswith('.rvt') and os.path.isfile(path)),
            'path': path, 'title': text_type(doc.Title),
            'project_information_unique_id': text_type(doc.ProjectInformation.UniqueId),
            'stable_file_model_identity': {'status': 'UNAVAILABLE',
                                           'reason': 'No independent file/model identity established by OVT_CONSOLIDATED'},
            'read_only': bool(doc.IsReadOnly), 'linked': bool(doc.IsLinked),
            'modifiable': bool(doc.IsModifiable), 'workshared': bool(doc.IsWorkshared),
            'cloud': bool(doc.IsModelInCloud), 'modified': bool(doc.IsModified)}


def collect(doc, cls=None, category=None, owner=None, cap=20000, instances=False, collection_name="inventory", document_role="UNSPECIFIED"):
    if cls is None and category is None and owner is None:
        raise ValueError('OVT_CONSOLIDATED inventory requires an explicit class or category filter')
    started = time.time()
    deadline = started + 60
    collector = DB.FilteredElementCollector(doc)
    iterator = None
    try:
        if cls is not None: collector = collector.OfClass(cls)
        if category is not None: collector = collector.OfCategory(category)
        if owner is not None: collector = collector.OwnedByView(owner)
        if instances: collector = collector.WhereElementIsNotElementType()
        iterator = collector.GetElementIterator()
        iterator.Reset()
        values = []
        while iterator.MoveNext():
            now = time.time()
            if now > deadline or len(values) >= cap:
                # MoveNext was true: exhaustion has NOT been observed. Never
                # infer the class or count/time cause from a generic exception.
                def safe_text(read):
                    try: return text_type(read())[:512]
                    except Exception: return 'UNAVAILABLE'
                details = {
                    'stage': 'bounded_collection', 'collection': collection_name,
                    'document_role': document_role,
                    'document_title': safe_text(lambda: doc.Title),
                    'document_path': safe_text(lambda: doc.PathName),
                    'revit_class': safe_text(lambda: cls.__name__) if cls is not None else None,
                    'category': safe_text(lambda: category) if category is not None else None,
                    'owner_view_id': safe_text(lambda: owner.Value) if owner is not None else None,
                    'scope': 'VIEW_OWNED' if owner is not None else 'DOCUMENT',
                    'cap': cap, 'processed': len(values),
                    'native_filter_applied': True, 'instances_only': instances,
                    'collector_exhaustion_observed': False,
                    'limit_exceeded': len(values) >= cap,
                    'time_budget_exceeded': now > deadline,
                    'elapsed_seconds': now - started, 'time_budget_seconds': 60,
                    'last_processed_identity': {
                        'id': safe_text(lambda: values[-1].Id.Value),
                        'unique_id': safe_text(lambda: values[-1].UniqueId)
                    } if values else None}
                raise RuntimeError('Bounded OVT_CONSOLIDATED inventory incomplete: ' +
                                   json.dumps(details, ensure_ascii=True, sort_keys=True))
            values.append(iterator.Current)
        if time.time() > deadline:
            raise RuntimeError('OVT_CONSOLIDATED collection exceeded cooperative budget at exhaustion')
        return values
    finally:
        try:
            if iterator is not None: iterator.Dispose()
        finally:
            collector.Dispose()


def symbol_info(doc, symbol):
    if symbol is None or not symbol.IsValidObject or not symbol.Document.Equals(doc):
        raise ValueError('Title-block symbol missing or from another document')
    if not isinstance(symbol, DB.FamilySymbol) or symbol.Id == DB.ElementId.InvalidElementId:
        raise ValueError('Expected destination FamilySymbol')
    if symbol.Category is None or symbol.Category.Id != DB.ElementId(DB.BuiltInCategory.OST_TitleBlocks):
        raise ValueError('Expected OST_TitleBlocks')
    if symbol.Family.FamilyPlacementType != DB.FamilyPlacementType.ViewBased:
        raise ValueError('Expected ViewBased title-block family')
    current = doc.GetElement(symbol.Id)
    if current is None or current.UniqueId != symbol.UniqueId:
        raise ValueError('Stale title-block selection')
    row = identity(symbol)
    row.update({'family': text_type(symbol.FamilyName), 'name': name(symbol),
                'active': bool(symbol.IsActive)})
    return row


class NativeTransaction(object):
    def __init__(self, native): self.native = native
    def Start(self): return text_type(self.native.Start())
    def GetStatus(self): return text_type(self.native.GetStatus())
    def Commit(self): return text_type(self.native.Commit())
    def Assimilate(self): return text_type(self.native.Assimilate())
    def RollBack(self): return text_type(self.native.RollBack())
    def Dispose(self): self.native.Dispose()


class AbortFailures(DB.IFailuresPreprocessor):
    __namespace__ = 'PlegtvosOVT_CONSOLIDATED_' + uuid.uuid4().hex

    def __init__(self, evidence): self.evidence = evidence

    def PreprocessFailures(self, accessor):
        try:
            messages = accessor.GetFailureMessages()
            if messages.Count == 0:
                return DB.FailureProcessingResult.Continue
            for message in messages:
                if len(self.evidence) >= 100:
                    break
                self.evidence.append({'severity': text_type(message.GetSeverity()),
                                      'description': text_type(message.GetDescriptionText())[:1000]})
        except Exception:
            self.evidence.append({'status': 'FAILURE_DETAILS_UNAVAILABLE'})
        # All warnings/errors reject the experiment. Nothing is deleted or resolved.
        return DB.FailureProcessingResult.ProceedWithRollBack




import json
import hashlib
import traceback
from System.Collections.Generic import List
from consolidated_core import copy_or_recreate, CopyRejected
from consolidated_contract import require_fixture, require_names, require_placement, require_point, TOLERANCE

def point(value):
    return [value.X, value.Y, value.Z]


def owned(doc, value, cls):
    if value is None or not isinstance(value, cls) or not value.IsValidObject:
        raise ValueError('Missing or wrong selected object class')
    if not same_document(doc, value.Document):
        raise ValueError('Selected object belongs to another document')
    current = doc.GetElement(value.UniqueId)
    if current is None or current.Id != value.Id:
        raise ValueError('Selected object identity changed')
    return current


def plan_properties(view):
    return {'name': name(view), 'scale': view.Scale,
            'detail_level': text_type(view.DetailLevel),
            'display_style': text_type(view.DisplayStyle),
            'discipline': text_type(view.Discipline),
            'crop_active': bool(view.CropBoxActive), 'crop_visible': bool(view.CropBoxVisible)}


def parameter_id(element, builtin):
    param = element.get_Parameter(builtin)
    if param is None or param.StorageType != DB.StorageType.ElementId:
        raise ValueError('Required element-reference parameter unavailable: ' + text_type(builtin))
    return param.AsElementId()


def code_hashes():
    result = {}
    for filename in sorted(os.listdir(os.path.dirname(__file__))):
        if filename.endswith('.py'):
            with open(os.path.join(os.path.dirname(__file__), filename), 'rb') as stream:
                result[filename] = hashlib.sha256(stream.read()).hexdigest()
    return result


def version(doc):
    value = DB.Document.GetDocumentVersion(doc)
    try:
        return (text_type(value.VersionGUID), value.NumberOfSaves)
    finally:
        value.Dispose()



class AbortDuplicateTypes(DB.IDuplicateTypeNamesHandler):
    __namespace__ = 'PlegtvosOVTTypes_' + uuid.uuid4().hex
    def __init__(self, report=None):
        self.encountered = False
        self.evidence = {'duplicate_type_callback_invoked': False,
                        'duplicate_type_action': 'NOT_INVOKED',
                        'duplicate_type_names': [], 'duplicate_type_count': None,
                        'duplicate_type_truncated': False,
                        'duplicate_type_identity_status': 'UNRESOLVED',
                        'duplicate_type_definition_status': 'UNRESOLVED',
                        'duplicate_type_diagnostic_errors': [],
                        'callback_type_records': [], 'collection_exhausted': False,
                        'provenance': 'GetTypeIds resolved only in args.Document; no cross-document mapping'}
        if report is not None:
            report['duplicate_type_diagnostics'] = self.evidence

    def OnDuplicateTypeNamesFound(self, args):
        if self.encountered:
            self.evidence['duplicate_type_truncated'] = True
            self.evidence['duplicate_type_count'] = None
            return DB.DuplicateTypeAction.Abort
        self.encountered = True
        evidence = self.evidence
        iterator = None
        try:
            evidence['duplicate_type_callback_invoked'] = True
            evidence['duplicate_type_action'] = 'Abort'
            # Repeated callbacks cannot accumulate unbounded evidence.
            if evidence['callback_type_records'] or evidence['collection_exhausted']:
                evidence['duplicate_type_truncated'] = True
                evidence['duplicate_type_count'] = None
                return DB.DuplicateTypeAction.Abort
            doc = args.Document
            ids = args.GetTypeIds()
            iterator = ids.GetEnumerator()
            deadline = time.time() + 2
            while iterator.MoveNext():
                if len(evidence['callback_type_records']) >= 100 or time.time() > deadline:
                    evidence['duplicate_type_truncated'] = True
                    break
                eid = iterator.Current
                row = {'callback_element_id': text_type(eid.Value),
                       'identity_document': 'CALLBACK_DOCUMENT',
                       'name': None, 'unique_id': None, 'category': None}
                evidence['callback_type_records'].append(row)
                element = doc.GetElement(eid)
                if element is None:
                    raise ValueError('Callback type ID could not be resolved')
                row['unique_id'] = text_type(element.UniqueId)[:1024]
                row['name'] = name(element)
                if len(row['name']) > 1024:
                    row['name'] = row['name'][:1024]
                    evidence['duplicate_type_truncated'] = True
                if element.Category is not None:
                    row['category'] = text_type(element.Category.Name)[:1024]
            else:
                evidence['collection_exhausted'] = True
        except Exception:
            evidence['duplicate_type_diagnostic_errors'].append(
                {'stage': 'duplicate_callback_read', 'error': 'Diagnostic read failed; Abort preserved',
                 'traceback': traceback.format_exc()[-2000:]})
        finally:
            try:
                if iterator is not None and hasattr(iterator, 'Dispose'):
                    iterator.Dispose()
                evidence['callback_type_records'].sort(key=lambda r:r['callback_element_id'])
                evidence['duplicate_type_names'] = sorted(set(r['name'] for r in evidence['callback_type_records'] if r['name'] is not None))
                evidence['duplicate_type_count'] = (len(evidence['duplicate_type_names'])
                    if evidence['collection_exhausted'] and not evidence['duplicate_type_truncated']
                    and not evidence['duplicate_type_diagnostic_errors'] else None)
            except Exception:
                evidence['duplicate_type_diagnostic_errors'].append(
                    {'stage': 'duplicate_callback_finalize', 'error': 'Diagnostic finalization failed; Abort preserved'})
            # Diagnostics, including failures during error formatting/disposal, never authorize copying.
            return DB.DuplicateTypeAction.Abort



def content(doc, view):
    rows = []
    for e in collect(doc, owner=view.Id, cap=500, collection_name='selected_owned_content'):
        row = identity(e)
        row['class'] = text_type(e.GetType().FullName)
        row['owner'] = text_type(e.OwnerViewId.Value)
        if e.OwnerViewId != view.Id: raise ValueError('Ambiguous native owned-element relationship')
        try:
            row['name'] = name(e)[:512]
            row['category'] = text_type(e.Category.Id.Value) if e.Category is not None else None
        except Exception as exc:
            row['metadata_error'] = type(exc).__name__
        kind = row['class'].split('.')[-1]
        row['fidelity'] = ('UNSUPPORTED_AUTHORED_CONTENT' if kind in
                          ('TextNote','Dimension','DetailLine','DetailCurve','IndependentTag','FilledRegion','RoomTag')
                          else 'UNASSESSED_CONTENT_OR_SUPPORT')
        if isinstance(e, DB.ScheduleSheetInstance):
            row['automatic_revision'] = bool(e.IsTitleblockRevisionSchedule)
            row['fidelity'] = 'TITLEBLOCK_REVISION_NOT_TRANSFERRED' if row['automatic_revision'] else 'UNSUPPORTED_SCHEDULE'
        rows.append(row)
    return sorted(rows,key=lambda r:r['unique_id'])


def revision_pair_evidence(doc, sheet, elements, inventory_complete=False):
    """Identify one native pair only; never infer destination/content equivalence."""
    result = {'status': 'UNRESOLVED', 'complete': False, 'pair': None, 'errors': [],
              'destination_equivalence': 'NOT_VERIFIED', 'transfer_authorized': False}
    try:
        if inventory_complete is not True: raise ValueError('Revision inventory incomplete')
        if len(elements) > 500: raise ValueError('Revision inventory exceeds owner bound')
        sheet = owned(doc, sheet, DB.ViewSheet)
        schedules = [e for e in elements if isinstance(e, DB.ViewSchedule)]
        instances = [e for e in elements if isinstance(e, DB.ScheduleSheetInstance)]
        if not schedules and not instances:
            result.update(status='NOT_PRESENT', complete=True)
            return result
        if len(schedules) != 1 or len(instances) != 1:
            raise ValueError('Missing or ambiguous revision schedule/instance pair')
        schedule = owned(doc, schedules[0], DB.ViewSchedule)
        instance = owned(doc, instances[0], DB.ScheduleSheetInstance)
        if (text_type(schedule.GetType().FullName) != 'Autodesk.Revit.DB.ViewSchedule'
                or text_type(instance.GetType().FullName) != 'Autodesk.Revit.DB.ScheduleSheetInstance'):
            raise ValueError('Unexpected native revision runtime class')
        for e in (schedule, instance):
            if e.OwnerViewId != sheet.Id: raise ValueError('Revision pair belongs to another sheet')
            if e.IsTitleblockRevisionSchedule != True: raise ValueError('Not an internal revision schedule')
        resolved = owned(doc, doc.GetElement(instance.ScheduleId), DB.ViewSchedule)
        if (resolved.Id != schedule.Id or resolved.UniqueId != schedule.UniqueId
                or resolved.OwnerViewId != sheet.Id or resolved.IsTitleblockRevisionSchedule != True):
            raise ValueError('ScheduleId does not resolve to the exact same-sheet internal schedule')
        result.update(status='VERIFIED_NATIVE_REVISION_PAIR', complete=True,
                      pair={'sheet': identity(sheet), 'schedule': identity(schedule),
                            'instance': identity(instance)})
    except Exception as exc:
        result['errors'].append({'stage': 'revision_pair', 'exception': type(exc).__name__,
                                 'message': text_type(exc)[:512]})
    return result


def sheet_content_preflight(doc, sheets):
    """Bounded read-only evidence; unknown owned objects never authorize a transfer."""
    if len(sheets) > 3: raise ValueError('Sheet content inspection supports at most three sheets')
    result = {'version': 1, 'complete': True, 'accepted': True, 'sheets': []}
    for sheet in sorted(sheets, key=lambda e:text_type(e.UniqueId)):
        entry = {'sheet': identity(sheet), 'sheet_number': None, 'sheet_name': None,
                 'complete': False, 'accepted': False, 'elements': [], 'errors': []}
        result['sheets'].append(entry)
        try:
            sheet = owned(doc, sheet, DB.ViewSheet)
            entry['sheet_number'] = text_type(sheet.SheetNumber)[:512]
            entry['sheet_name'] = name(sheet)[:512]
            elements = collect(doc, owner=sheet.Id, cap=500, collection_name='sheet_content_preflight')
            revision = revision_pair_evidence(doc, sheet, elements, inventory_complete=True)
            entry['revision_pair'] = revision
            entry['retention_blockers'] = ([] if revision['status'] == 'NOT_PRESENT' else
                ['REVISION_CONTENT_EQUIVALENCE_NOT_VERIFIED'])
            blocks = [e for e in elements if isinstance(e, DB.FamilyInstance) and e.Category is not None
                      and e.Category.Id.Value == int(DB.BuiltInCategory.OST_TitleBlocks)]
            ports = [e for e in elements if isinstance(e, DB.Viewport) and e.SheetId == sheet.Id]
            for e in elements:
                row = {'id': None, 'unique_id': None, 'class': None, 'owner': None,
                       'category': None, 'category_name': None, 'name': None,
                       'family_name': None, 'type_name': None, 'metadata_errors': [],
                       'classification': 'UNSUPPORTED_OR_UNRESOLVED', 'authorship': 'UNRESOLVED',
                       'reason': 'No verified supported identity or native support relationship'}
                entry['elements'].append(row)
                try:
                    owned(doc, e, DB.Element)
                    row.update(identity(e))
                    row['class'] = text_type(e.GetType().FullName)
                    row['owner'] = text_type(e.OwnerViewId.Value)
                    if e.OwnerViewId != sheet.Id: raise ValueError('OwnerViewId mismatch')
                    if e.Category is not None:
                        row['category'] = text_type(e.Category.Id.Value)
                        row['category_name'] = text_type(e.Category.Name)[:512]
                    row['name'] = name(e)[:512]
                    if isinstance(e, DB.FamilyInstance):
                        row['type_name'] = name(e.Symbol)[:512]
                        row['family_name'] = text_type(e.Symbol.Family.Name)[:512]
                    if (isinstance(e, DB.ViewSheet) and e.Id == sheet.Id
                            or len(blocks) == 1 and e.Id == blocks[0].Id
                            or len(ports) == 1 and e.Id == ports[0].Id):
                        row.update(classification='SUPPORTED_TRANSFERRED_ELEMENT',
                                   reason='Exact selected sheet/title-block/viewport identity')
                    elif isinstance(e, DB.SketchPlane):
                        plane = sheet.SketchPlane
                        if plane is not None and owned(doc, plane, DB.SketchPlane).Id == e.Id:
                            row.update(classification='KNOWN_NATIVE_SUPPORT', authorship='KNOWN_NATIVE_SUPPORT',
                                       reason='Exact ViewSheet.SketchPlane relationship; not independent sheet annotation')
                    elif isinstance(e, (DB.ViewSchedule, DB.ScheduleSheetInstance)):
                        if (revision['status'] == 'VERIFIED_NATIVE_REVISION_PAIR'
                                and row['unique_id'] in (revision['pair']['schedule']['unique_id'],
                                                         revision['pair']['instance']['unique_id'])):
                            row.update(classification='VERIFIED_NATIVE_REVISION_PAIR', authorship='KNOWN_NATIVE_SUPPORT',
                                       reason='Exact same-sheet native schedule pair; destination content equivalence NOT_VERIFIED')
                except Exception as exc:
                    row.update(classification='UNSUPPORTED_OR_UNRESOLVED', reason='Unreadable identity, ownership or classification metadata')
                    row['metadata_errors'].append(type(exc).__name__)
                if row['classification'] == 'UNSUPPORTED_OR_UNRESOLVED' and not row['metadata_errors']:
                    row['reason'] = 'Sheet-owned content is not transferred or verified by M1; authorship unresolved'
            entry['elements'].sort(key=lambda r:(r['unique_id'] or '', r['id'] or ''))
            entry['complete'] = True
            entry['accepted'] = (not entry['retention_blockers'] and
                                 all(r['classification'] != 'UNSUPPORTED_OR_UNRESOLVED' for r in entry['elements']))
        except Exception as exc:
            entry['errors'].append({'stage': 'sheet_content_inventory', 'exception': type(exc).__name__})
        if not entry['complete']: result['complete'] = False
        if not entry['accepted']: result['accepted'] = False
    return result


def require_sheet_content(evidence):
    if not evidence['complete'] or not evidence['accepted']:
        rejected = [r for r in evidence['sheets'] if not r['accepted']]
        labels = [u'{0} (sheet {1})'.format(r['sheet_number'] or 'UNKNOWN', r['sheet']['id']) for r in rejected]
        raise ValueError(u'Unsupported sheet content or unverified revision equivalence; entire batch blocked before BEGIN: '
                         + u', '.join(labels) + u'. See sheet_content_preflight in JSON/TXT; no annotation copying is supported.')


def selected_fixture(doc, view):
    view = owned(doc, view, DB.ViewPlan)
    placements = [p for p in collect(doc, cls=DB.Viewport, cap=2000) if p.ViewId == view.Id]
    if len(placements) != 1: raise ValueError('Select a floor plan with exactly one associated viewport')
    vp = placements[0]; sheet = owned(doc,doc.GetElement(vp.SheetId),DB.ViewSheet)
    blocks = collect(doc, category=DB.BuiltInCategory.OST_TitleBlocks, owner=sheet.Id, cap=20, instances=True)
    require_sheet_content(sheet_content_preflight(doc, [sheet]))
    plan_content, sheet_content = content(doc,view), content(doc,sheet)
    fixture = {'view_type':text_type(view.ViewType),'template':bool(view.IsTemplate),
               'dependent':view.GetPrimaryViewId()!=DB.ElementId.InvalidElementId,
               'associated_sheet_count':len(placements),'viewport_count':sheet.GetAllViewports().Count,
               'titleblock_count':len(blocks),'placeholder':bool(sheet.IsPlaceholder),
               'scale':view.Scale,'center':point(vp.GetBoxCenter()),'content_complete':True}
    require_fixture(fixture)
    for row in plan_content+sheet_content:
        if row.get('metadata_error') or row['fidelity'] in ('UNSUPPORTED_AUTHORED_CONTENT','UNSUPPORTED_SCHEDULE'):
            raise ValueError('Unsupported authored content/schedule or unreadable content metadata')
    return fixture,sheet,vp,blocks[0],plan_content,sheet_content


def bounded_children(doc, view):
    ids=view.GetDependentViewIds()
    if ids.Count > 1:
        raise ValueError('Fixture supports exactly one dependent, not multiple dependents')
    iterator=ids.GetEnumerator()
    rows=[]
    try:
        while iterator.MoveNext():
            if len(rows)>=1:raise ValueError('Dependent inventory exceeded one-child bound')
            child=owned(doc,doc.GetElement(iterator.Current),DB.ViewPlan)
            if child.GetPrimaryViewId()!=view.Id:raise ValueError('Native dependent parent mismatch')
            rows.append(identity(child))
    finally:
        if hasattr(iterator,'Dispose'):iterator.Dispose()
    return sorted(rows,key=lambda r:r['unique_id'])


def relationship_fixture(doc, view, source_eligibility=True):
    if view.ViewTemplateId!=DB.ElementId.InvalidElementId:
        raise ValueError('Templates unsupported in dependent fixture')
    scope=consolidated_scopes.assigned(doc,view)
    is_child=view.GetPrimaryViewId()!=DB.ElementId.InvalidElementId
    if not is_child and (scope is not None or view.CropBoxActive or view.CropBoxVisible):
        raise ValueError('Primary must have no scope and disabled crop flags')
    if source_eligibility and is_child and (scope is None or not view.CropBoxActive or view.CropBoxVisible):
        raise ValueError('Source dependent requires assigned scope, active crop and hidden region')
    if view.GetFilters().Count:
        raise ValueError('View filters unsupported in first dependent fixture')
    parent_id=view.GetPrimaryViewId()
    parent=None
    if parent_id!=DB.ElementId.InvalidElementId:
        primary=owned(doc,doc.GetElement(parent_id),DB.ViewPlan)
        if primary.GetPrimaryViewId()!=DB.ElementId.InvalidElementId:
            raise ValueError('Unsupported nested dependent relationship')
        parent=identity(primary)
    elif not view.CanViewBeDuplicated(DB.ViewDuplicateOption.AsDependent):
        raise ValueError('Source primary cannot duplicate AsDependent')
    return {'parent':parent,'children':bounded_children(doc,view),'scope':scope}


def discover_pair(doc, primary):
    primary=owned(doc,primary,DB.ViewPlan)
    if primary.IsTemplate or primary.ViewType!=DB.ViewType.FloorPlan or primary.GetPrimaryViewId()!=DB.ElementId.InvalidElementId:
        raise ValueError('Select primary FloorPlan')
    children=bounded_children(doc,primary)
    if len(children)!=1:raise ValueError('Exactly one source dependent required')
    child=owned(doc,doc.GetElement(children[0]['unique_id']),DB.ViewPlan)
    relationship_fixture(doc,primary);relationship_fixture(doc,child)
    return primary,child


def discover_sheets(doc, sheets):
    if len(sheets)!=3 or len(set(text_type(s.UniqueId) for s in sheets))!=3:
        raise ValueError('Select exactly three distinct source sheets')
    views=[]
    for sheet in sheets:
        sheet=owned(doc,sheet,DB.ViewSheet)
        if sheet.IsPlaceholder: raise ValueError('Placeholder sheet unsupported')
        ids=sheet.GetAllViewports()
        if ids.Count!=1: raise ValueError('Each selected sheet must have exactly one viewport')
        iterator=ids.GetEnumerator()
        try:
            if not iterator.MoveNext(): raise ValueError('Missing viewport')
            vp=owned(doc,doc.GetElement(iterator.Current),DB.Viewport)
            if iterator.MoveNext(): raise ValueError('Ambiguous viewport inventory')
        finally:
            if hasattr(iterator,'Dispose'): iterator.Dispose()
        if vp.SheetId!=sheet.Id: raise ValueError('Viewport belongs to another sheet')
        view=owned(doc,doc.GetElement(vp.ViewId),DB.ViewPlan)
        if view.IsTemplate or view.ViewType!=DB.ViewType.FloorPlan:
            raise ValueError('Selected sheet contains unsupported view type')
        views.append(view)
    if len(set(text_type(v.UniqueId) for v in views))!=3: raise ValueError('Duplicate selected view')
    primaries=[v for v in views if v.GetPrimaryViewId()==DB.ElementId.InvalidElementId]
    children=[v for v in views if v.GetPrimaryViewId()!=DB.ElementId.InvalidElementId]
    if len(primaries)!=2 or len(children)!=1: raise ValueError('Two primary floor plans and one dependent required')
    child=children[0]
    parents=[v for v in primaries if v.Id==child.GetPrimaryViewId()]
    if len(parents)!=1: raise ValueError('Dependent parent sheet must be selected')
    for v in primaries:
        expected=[identity(child)] if v.Id==parents[0].Id else []
        if bounded_children(doc,v)!=expected: raise ValueError('Selected sheets do not contain complete dependent closure')
    return sorted(primaries,key=lambda v:text_type(v.UniqueId))+children


def type_contract(source, destination, view, typ, level):
    source_type=owned(source,source.GetElement(view.GetTypeId()),DB.ViewFamilyType)
    if source_type.ViewFamily!=DB.ViewFamily.FloorPlan or typ.ViewFamily!=DB.ViewFamily.FloorPlan:
        raise ValueError('FloorPlan ViewFamilyType required')
    if source_type.DefaultTemplateId!=DB.ElementId.InvalidElementId or typ.DefaultTemplateId!=DB.ElementId.InvalidElementId:
        raise ValueError('Default type template unsupported')
    a=type_inspection.type_observation(source,source_type,time.time()+30)
    b=type_inspection.type_observation(destination,typ,time.time()+30)
    comparison=type_inspection.compare(a,b)
    if a['coverage']!='EXPOSED_PARAMETER_ENUMERATION_COMPLETE' or b['coverage']!='EXPOSED_PARAMETER_ENUMERATION_COMPLETE':
        raise ValueError('Type definition read incomplete')
    if any(r['status']=='DIFFERENCE_CONFIRMED' for r in comparison['fields']):
        raise ValueError('Incompatible exposed FloorPlan type settings: '+json.dumps(comparison,sort_keys=True))
    source_level=owned(source,view.GenLevel,DB.Level)
    require_point([source_level.Elevation,level.Elevation,0.0])
    if abs(source_level.Elevation-level.Elevation)>TOLERANCE:
        raise ValueError('Selected destination Level elevation differs from source')
    return {'source':a,'destination':b,'comparison':comparison,
            'destination_level':dict(identity(level),elevation=level.Elevation),
            'policy':'Reject exposed differences; unresolved internal/reference equivalence is not authorized type reuse. Native Abort preserved; actual copied type/level must equal explicit destination selections.'}


class Host(object):
    def __init__(self, source, destination, view, plan_type, level, symbol, acknowledged, directory, parent=None):
        self.parent=parent;self.created_view_uid=None;self.mapped_scope_uid=None;self.scope_created=False
        self.source=source;self.destination=destination
        self.source_uid=text_type(view.UniqueId);self.type_uid=text_type(plan_type.UniqueId)
        self.level_uid=text_type(level.UniqueId);self.symbol_uid=text_type(symbol.UniqueId)
        self.acknowledged=acknowledged;self.directory=directory;self.expected=None
        self.failures=[];self.created_ids=[];self.created_uids=[];self.cleanup_uncertain=False
        self.created_coverage_complete=True
        self.handler=None;self.tokens={'source':uuid.uuid4().hex,'destination':uuid.uuid4().hex}
        self.parent_transaction=None

    def selection(self):
        view=owned(self.source,self.source.GetElement(self.source_uid),DB.ViewPlan)
        typ=owned(self.destination,self.destination.GetElement(self.type_uid),DB.ViewFamilyType)
        level=owned(self.destination,self.destination.GetElement(self.level_uid),DB.Level)
        symbol=self.destination.GetElement(self.symbol_uid);symbol_info(self.destination,symbol)
        if typ.ViewFamily!=DB.ViewFamily.FloorPlan:raise ValueError('Fallback type must be destination FloorPlan')
        return view,typ,level,symbol

    def context(self):
        if _UNRESOLVED:raise RuntimeError('Prior unresolved OVT experiment; operator intervention required')
        if same_document(self.source,self.destination):raise ValueError('Source and destination are the same document')
        if not self.source.IsValidObject or self.source.IsFamilyDocument or self.source.IsLinked or self.source.IsModifiable:
            raise ValueError('Invalid source project or existing open source transaction')
        validate_destination(document_state(self.destination),False,self.acknowledged)
        view,typ,level,symbol=self.selection()
        fixture,sheet,vp,block,plan_rows,sheet_rows=selected_fixture(self.source,view)
        relationship = relationship_fixture(self.source, view)
        require_names(name(view),text_type(sheet.SheetNumber),
                      [name(v) for v in collect(self.destination,cls=DB.View,cap=5000)],
                      [text_type(s.SheetNumber) for s in collect(self.destination,cls=DB.ViewSheet,cap=2000)])
        return {'source':{'title':text_type(self.source.Title),'path':text_type(self.source.PathName),
                          'modified':bool(self.source.IsModified)},'destination':document_state(self.destination),
                'source_parent':relationship['parent'],'source_children':relationship['children'],
                'source_scope':relationship['scope'],
                'scope_plan':consolidated_scopes.plan(self.source,self.destination,view,collect) if self.parent is not None else None,
                'source_view':identity(view),'source_sheet':identity(sheet),'source_viewport':identity(vp),
                'source_titleblock':identity(block),'fixture':fixture,'properties':plan_properties(view),
                'rotation':text_type(vp.Rotation),'sheet_number':text_type(sheet.SheetNumber),'sheet_name':name(sheet),
                'source_plan_content':plan_rows,'source_sheet_content':sheet_rows,
                'source_dependent_view_count':view.GetDependentViewIds().Count,
                'fallback_type':identity(typ),'fallback_level':dict(identity(level),elevation=level.Elevation),
                'destination_titleblock':symbol_info(self.destination,symbol),
                'fidelity':'Selected plan/sheet/viewport relationship only. One axis-aligned scope geometry and assignment verified. Authored/unknown content, templates, view-range, revisions, labels, full crop-region shape and model geometry are NOT guaranteed transferred.',
                'document_tokens':self.tokens,'type_contract':type_contract(self.source,self.destination,view,typ,level)}

    def source_observation(self):
        view=owned(self.source,self.source.GetElement(self.source_uid),DB.ViewPlan)
        fixture,sheet,vp,block,plan_rows,sheet_rows=selected_fixture(self.source,view)
        return {'relationship':relationship_fixture(self.source,view),'fixture':fixture,'properties':plan_properties(view),'sheet':identity(sheet),
                'sheet_number':text_type(sheet.SheetNumber),'sheet_name':name(sheet),
                'viewport':identity(vp),'rotation':text_type(vp.Rotation),
                'plan_content':plan_rows,'sheet_content':sheet_rows,
                'coordinate_frame':consolidated_scopes.frame(self.source),
                'source_modified':bool(self.source.IsModified),'title':text_type(self.source.Title),
                'path':text_type(self.source.PathName)}

    def prepare(self):
        self.expected=self.context()
        self.retention_source_before=self.source_observation()
        return self.expected

    def verify_retention(self,report):
        if same_document(self.source,self.destination):raise ValueError('Document identity changed')
        if self.source.IsModifiable:raise ValueError('Source has an open transaction')
        self.verify_created(report)
        view,typ,level,symbol=self.selection()
        if type_contract(self.source,self.destination,view,typ,level)!=self.expected['type_contract']:
            raise ValueError('Type or level definition changed since preflight')
        if not self.created_coverage_complete:raise ValueError('Created identity coverage incomplete')
        for uid in self.created_uids:
            e=self.destination.GetElement(uid)
            if e is None or not e.IsValidObject or not e.Document.Equals(self.destination):
                raise ValueError('Created dependency missing or foreign')
        if self.source_observation()!=self.retention_source_before:
            raise ValueError('Source observations changed')
        # Saved-file suitability was checked before writes. IsModified must now be allowed.
        state=document_state(self.destination)
        expected=dict(self.expected['destination'])
        state.pop('modified');expected.pop('modified')
        if state!=expected:raise ValueError('Destination eligibility changed')
        report['source_unchanged_within_scope']=True
        report['retention_verified_within_scope']=True

    def confirm_retention(self,report):
        raise RuntimeError('Explicit retention confirmation callback required')

    def retention_report(self,report):
        write(self.directory,report,'before_retention')
    def validate(self):
        current=self.context()
        if current!=self.expected:raise ValueError('Selection or fixture changed before transaction')
        return dict(current,code_hashes=code_hashes(),engine=sys.version,adapter_path=__file__)

    def relevant_inventory(self):
        result={}
        for cls,cap in ((DB.View,5000),(DB.Viewport,2000),(DB.Level,2000),(DB.ElementType,20000)):
            rows=[]
            for e in collect(self.destination,cls=cls,cap=cap,collection_name='rollback_'+cls.__name__):
                rows.append(identity(e))
            result[cls.__name__]=sorted(rows,key=lambda r:r['unique_id'])
        result['titleblocks']=sorted([identity(e) for e in collect(self.destination,category=DB.BuiltInCategory.OST_TitleBlocks,instances=True,cap=2000)],key=lambda r:r['unique_id'])
        result['scope_boxes']=consolidated_scopes.inventory(self.destination,collect)
        result['coordinate_frame']=consolidated_scopes.frame(self.destination)
        return result

    def snapshot(self):
        # Reused context verifies selected source content; destination scope is declared, not full invariance.
        return {'context':self.context(),'destination_relevant_identities':self.relevant_inventory()}
    def preflight_report(self,report):
        write(self.directory,report,'before');self.validate()
    def group(self):return NativeTransaction(DB.TransactionGroup(self.destination,'OVT consolidated atomic transfer'))
    def transaction(self):
        self.parent_transaction=NativeTransaction(DB.Transaction(self.destination,'OVT consolidated transaction'))
        return self.parent_transaction
    def configure_failures(self,transaction):
        self.handler=AbortFailures(self.failures)
        options=transaction.native.GetFailureHandlingOptions();options.SetFailuresPreprocessor(self.handler)
        options.SetForcedModalHandling(True);options.SetClearAfterRollback(False)
        transaction.native.SetFailureHandlingOptions(options)
    def copy_transaction(self):return NativeTransaction(DB.SubTransaction(self.destination))
    def copy_checkpoint(self):
        view=self.source.GetElement(self.source_uid)
        fixture,sheet,vp,block,plan_rows,sheet_rows=selected_fixture(self.source,view)
        return {'destination':self.relevant_inventory(),'source_properties':plan_properties(view),
                'source_fixture':fixture,'source_plan_content':plan_rows,'source_sheet_content':sheet_rows,
                'source_modified':bool(self.source.IsModified)}

    def record_created(self,report,key,element):
        self.created_ids.append(element.Id);self.created_uids.append(text_type(element.UniqueId))
        report['created'][key]=identity(element)

    def copy_plan(self,report):
        view,typ,level,symbol=self.selection()
        before=set(text_type(v.UniqueId) for v in collect(self.destination,cls=DB.View,cap=5000))
        ids=List[DB.ElementId]();ids.Add(view.Id)
        options=DB.CopyPasteOptions();duplicate_handler=AbortDuplicateTypes(report);options.SetDuplicateTypeNamesHandler(duplicate_handler)
        try:
            try:
                # Original OVT overload and optional transform, one selected primary only.
                report['copy_status']='COPY_ATTEMPTED'
                copied=DB.ElementTransformUtils.CopyElements(self.source,ids,self.destination,None,options)
                report['copy_status']='COPY_ACCEPTED'
            except Exception as exc:
                native_type=text_type(exc.GetType().FullName) if hasattr(exc,'GetType') else type(exc).__name__
                report['copy_status']='COPY_FAILED'
                report['copy_exception']={'stage':'CopyElements','type':native_type,'message':text_type(exc)[:8000],
                                          'traceback':traceback.format_exc()[-16000:],
                                          'duplicate_types_aborted':duplicate_handler.encountered}
                if native_type in ('Autodesk.Revit.Exceptions.ArgumentException','Autodesk.Revit.Exceptions.InvalidOperationException') or (duplicate_handler.encountered and native_type=='Autodesk.Revit.Exceptions.OperationCanceledException'):
                    report['copy_status']='COPY_REJECTED'
                    raise CopyRejected('Revit rejected document-to-document plan copy; see exact exception')
                raise
            report['copy_mapping_status']='COPY_MAPPING_ATTEMPTED'
            self.created_coverage_complete=False
            returned=[];iterator=copied.GetEnumerator();deadline=time.time()+60
            try:
                while iterator.MoveNext():
                    if len(returned)>=2000 or time.time()>deadline:raise ValueError('Copy return IDs exceeded bounded coverage')
                    eid=iterator.Current;self.created_ids.append(eid)
                    e=self.destination.GetElement(eid)
                    if e is None or not e.IsValidObject or not e.Document.Equals(self.destination):raise ValueError('Unresolved copied destination object')
                    self.created_uids.append(text_type(e.UniqueId))
                    returned.append(dict(identity(e),cls=text_type(e.GetType().FullName)))
            finally:
                if hasattr(iterator,'Dispose'):iterator.Dispose()
            self.created_coverage_complete=True
            report['copy_returned']=sorted(returned,key=lambda r:r['unique_id'])
            candidates=[]
            for row in returned:
                e=self.destination.GetElement(row['unique_id'])
                if isinstance(e,DB.ViewPlan) and not e.IsTemplate and e.ViewType==DB.ViewType.FloorPlan:
                    if row['unique_id'] in before:raise ValueError('Copy mapped to pre-existing destination view')
                    candidates.append(e)
            if len(candidates)!=1:raise ValueError('Copy did not yield exactly one verifiable primary FloorPlan; no order-based mapping')
            result=candidates[0]
            if result.GetPrimaryViewId()!=DB.ElementId.InvalidElementId or name(result)!=name(view) or result.Scale!=view.Scale:
                raise ValueError('Copied plan correspondence failed name/type/scale/primary checks')
            report['copy_mapping_status']='COPY_MAPPING_VERIFIED'
            self.record_created(report,'view',result);report['view_route']='COPIED_VIEW_ELEMENT'
            report['view_fidelity']='Copy API accepted selected view element; detailed content equivalence NOT_VERIFIED'
            return text_type(result.UniqueId)
        except Exception as exc:
            if report.get('copy_mapping_status')=='COPY_MAPPING_ATTEMPTED':
                report['copy_mapping_status']='COPY_MAPPING_FAILED'
                report['copy_mapping_exception']={'stage':'copy_mapping','type':type(exc).__name__,
                    'message':text_type(exc)[:8000],'traceback':traceback.format_exc()[-16000:]}
            raise
        finally:options.Dispose()

    def verify_no_children(self):
        view=owned(self.destination,self.destination.GetElement(self.created_view_uid),DB.ViewPlan)
        if bounded_children(self.destination,view): raise ValueError('Independent primary acquired unexpected dependents')

    def verify_parent_inventory(self):
        parent=owned(self.destination,self.destination.GetElement(self.parent.created_view_uid),DB.ViewPlan)
        child=owned(self.destination,self.destination.GetElement(self.created_view_uid),DB.ViewPlan)
        if bounded_children(self.destination,parent)!=[identity(child)]:
            raise ValueError('Destination dependent inventory not exactly the mapped child')
        if child.GetPrimaryViewId()!=parent.Id:raise ValueError('Dependent parent changed')

    def resolve_scope(self,report):
        plan=self.expected['scope_plan']
        require_frames(consolidated_scopes.frame(self.source),consolidated_scopes.frame(self.destination))
        current=consolidated_scopes.inventory(self.destination,collect)
        if current!=plan['destination_before']:
            raise ValueError('Scope inventory changed after preflight or primary copying')
        selected=choose_existing(plan['source'],current)
        if selected!=plan['existing']:raise ValueError('Scope reuse mapping changed')
        report['scope_copy_status']='NOT_ATTEMPTED'
        if selected is None:
            source_scope=self.source.GetElement(plan['source']['unique_id'])
            if consolidated_scopes.describe(self.source,source_scope)!=plan['source']:raise ValueError('Source scope changed')
            ids=List[DB.ElementId]();ids.Add(source_scope.Id)
            options=DB.CopyPasteOptions();handler=AbortDuplicateTypes(report);options.SetDuplicateTypeNamesHandler(handler)
            iterator=None;returned=[]
            try:
                report['scope_copy_status']='ATTEMPTED'
                copied=DB.ElementTransformUtils.CopyElements(self.source,ids,self.destination,DB.Transform.Identity,options)
                report['scope_copy_status']='ACCEPTED'
                self.created_coverage_complete=False
                iterator=copied.GetEnumerator();deadline=time.time()+60
                while iterator.MoveNext():
                    if len(returned)>=20 or time.time()>deadline:raise ValueError('Scope copy returned-ID bound exceeded')
                    eid=iterator.Current;self.created_ids.append(eid)
                    element=self.destination.GetElement(eid)
                    self.created_uids.append(text_type(element.UniqueId))
                    returned.append(consolidated_scopes.describe(self.destination,element))
                self.created_coverage_complete=True
                if len(returned)!=1:raise ValueError('Scope copy must return exactly one verified scope; no positional mapping')
                selected=returned[0]
                if selected['unique_id'] in [r['unique_id'] for r in current]:raise ValueError('Copied scope is pre-existing')
                if selected['name']!=plan['source']['name'] or not equivalent(selected['geometry'],plan['source']['geometry']):
                    raise ValueError('Copied scope geometry/name mismatch')
                self.scope_created=True
            finally:
                try:
                    if iterator is not None and hasattr(iterator,'Dispose'):iterator.Dispose()
                finally:options.Dispose()
        self.mapped_scope_uid=selected['unique_id']
        report['scope_mapping']={'source':plan['source'],'destination':selected,
                                 'route':'COPIED_SCOPE' if self.scope_created else 'REUSED_SCOPE',
                                 'transform':'INTERNAL_IDENTITY_WITH_MATCHING_PROJECT_FRAMES'}

    def apply_dependent_scope(self,child,report):
        child=owned(self.destination,child,DB.ViewPlan)
        parent=owned(self.destination,self.destination.GetElement(self.parent.created_view_uid),DB.ViewPlan)
        if child.UniqueId!=self.created_view_uid or child.GetPrimaryViewId()!=parent.Id:
            raise ValueError('Scope assignment requires mapped destination dependent')
        scope=self.destination.GetElement(self.mapped_scope_uid)
        row=consolidated_scopes.describe(self.destination,scope)
        if not equivalent(row['geometry'],self.expected['source_scope']['geometry']):raise ValueError('Scope changed before assignment')
        param=child.get_Parameter(DB.BuiltInParameter.VIEWER_VOLUME_OF_INTEREST_CROP)
        if param is None or param.StorageType!=DB.StorageType.ElementId or param.IsReadOnly:
            raise ValueError('Destination dependent scope parameter not writable')
        report['scope_assignment']='ATTEMPTED'
        if param.Set(scope.Id) is not True:raise ValueError('Scope parameter Set did not succeed')
        self.destination.Regenerate()
        # Explicit supported crop flags, never edit a crop shape or source box.
        if not child.CropBoxActive:child.CropBoxActive=True
        if child.CropBoxVisible:child.CropBoxVisible=False
        self.destination.Regenerate()
        self.verify_scope(child,report)

    def verify_scope(self,child,report):
        if self.parent is None:return
        actual=consolidated_scopes.assigned(self.destination,child)
        source=self.expected['source_scope']
        if actual is None or actual['unique_id']!=self.mapped_scope_uid:
            raise ValueError('Dependent scope assignment identity mismatch')
        if actual['name']!=source['name'] or not equivalent(actual['geometry'],source['geometry']):
            raise ValueError('Destination scope geometry/name changed')
        plan=self.expected['scope_plan']
        a,b=consolidated_scopes.frame(self.source),consolidated_scopes.frame(self.destination)
        require_frames(a,b)
        if a!=plan['source_frame'] or b!=plan['destination_frame']:raise ValueError('Coordinate frame changed')
        rows=consolidated_scopes.inventory(self.destination,collect)
        if len([r for r in rows if r['unique_id']==self.mapped_scope_uid])!=1:
            raise ValueError('Mapped scope absent/duplicated in complete inventory')
        expected=list(plan['destination_before'])
        if self.scope_created:
            remaining=[r for r in rows if r['unique_id']!=self.mapped_scope_uid]
        else:remaining=rows
        if remaining!=expected:raise ValueError('Unexpected scope additions/removals/changes')
        if not child.CropBoxActive or child.CropBoxVisible:raise ValueError('Scope crop flags mismatch')
        report['scope_assignment']='VERIFIED'
        report['scope_geometry_verified']=True

    def acquire_view(self, report):
        if self.parent is None:
            uid=copy_or_recreate(self,report)
            self.created_view_uid=uid
            parent=owned(self.destination,self.destination.GetElement(uid),DB.ViewPlan)
            if bounded_children(self.destination,parent):
                raise ValueError('Native copy unexpectedly included dependent views; no ambiguous mapping permitted')
            return uid
        parent=owned(self.destination,self.destination.GetElement(self.parent.created_view_uid),DB.ViewPlan)
        if parent.GetPrimaryViewId()!=DB.ElementId.InvalidElementId or bounded_children(self.destination,parent):
            raise ValueError('Destination parent must have no existing dependents')
        if not parent.CanViewBeDuplicated(DB.ViewDuplicateOption.AsDependent):
            raise ValueError('Destination parent cannot duplicate AsDependent')
        self.resolve_scope(report)
        report['dependent_status']='DEPENDENT_ATTEMPTED'
        try:
            eid=parent.Duplicate(DB.ViewDuplicateOption.AsDependent)
            # Track returned ID before resolution; incomplete identity capture blocks cleanup PASS.
            self.created_coverage_complete=False
            self.created_ids.append(eid)
            child=owned(self.destination,self.destination.GetElement(eid),DB.ViewPlan)
            self.record_created(report,'view',child)
            self.created_view_uid=text_type(child.UniqueId)
            report['dependent_status']='DEPENDENT_CREATED'
            if child.GetPrimaryViewId()!=parent.Id:
                raise ValueError('Duplicate returned a child of the wrong parent')
            child.Name=self.expected['properties']['name']
            self.destination.Regenerate()
            self.apply_dependent_scope(child,report)
            self.created_coverage_complete=True
            report.update(view_route='RECREATED_DEPENDENT',dependent_mapping_status='DEPENDENT_MAPPING_VERIFIED')
            return self.created_view_uid
        except Exception as exc:
            report['dependent_exception']={'type':type(exc).__name__,'message':text_type(exc)[:8000],
                                           'traceback':traceback.format_exc()[-16000:]}
            raise

    def placement_observation(self, report, stage, vp):
        # Evidence only: never move, retry, normalize Z or relax acceptance here.
        evidence=report.setdefault('placement_diagnostics', {
            'source_center':list(self.expected['fixture']['center']),
            'expected_destination_center':list(self.expected['fixture']['center']),
            'tolerance_internal_feet':TOLERANCE,'tolerance_mm':TOLERANCE*304.8,
            'coordinate_convention':'Viewport sheet-space XY; Revit internal feet',
            'z_role':'DIAGNOSTIC_ONLY_NOT_MODEL_OR_SCOPE_GEOMETRY_EQUIVALENCE',
            'source_viewport':self.expected['source_viewport'],
            'source_view_scale':self.expected['properties']['scale'],
            'correction_attempted':False,'stages':{}})
        row={'regeneration_completed_before_read':stage in ('before_set','after_set','verification')}
        evidence['stages'][stage]=row  # Fixed stage keys bound repeated verification output.
        try:
            actual=point(vp.GetBoxCenter())
            expected=evidence['expected_destination_center']
            require_point(actual);require_point(expected)
            row.update(actual_center=actual,delta_internal_feet=[a-b for a,b in zip(actual,expected)],
                       delta_mm=[(a-b)*304.8 for a,b in zip(actual,expected)])
            row['within_tolerance']=all(abs(a-b)<=TOLERANCE for a,b in zip(actual[:2],expected[:2]))
            row['placement_axes']='XY'
            row['z_diagnostic']={'source':expected[2],'destination':actual[2],
                                 'delta_feet':actual[2]-expected[2],
                                 'delta_mm':(actual[2]-expected[2])*304.8,'authoritative':False}
            row['viewport_type']=identity(self.destination.GetElement(vp.GetTypeId()))
            row['destination_view_scale']=self.destination.GetElement(vp.ViewId).Scale
        except Exception as exc:
            row['diagnostic_error']={'type':type(exc).__name__,'stage':stage}
        return evidence

    def create(self,report,injected):
        report['created']={}
        uid=self.acquire_view(report)
        if injected:raise RuntimeError('INJECTED_AFTER_VIEW_BEFORE_SHEET')
        view=owned(self.destination,self.destination.GetElement(uid),DB.ViewPlan)
        symbol=self.destination.GetElement(self.symbol_uid);symbol_info(self.destination,symbol)
        sheet=DB.ViewSheet.Create(self.destination,symbol.Id);self.record_created(report,'sheet',sheet)
        sheet.SheetNumber=self.expected['sheet_number'];sheet.Name=self.expected['sheet_name']
        self.destination.Regenerate()
        blocks=collect(self.destination,owner=sheet.Id,category=DB.BuiltInCategory.OST_TitleBlocks,instances=True,cap=20)
        if len(blocks)!=1:raise ValueError('Created sheet must contain one title block')
        self.record_created(report,'titleblock',blocks[0])
        if not DB.Viewport.CanAddViewToSheet(self.destination,sheet.Id,view.Id):raise ValueError('View cannot be placed on created sheet')
        center=self.expected['fixture']['center']
        vp=DB.Viewport.Create(self.destination,sheet.Id,view.Id,DB.XYZ(*center));self.record_created(report,'viewport',vp)
        source_vp=self.source.GetElement(self.expected['source_viewport']['unique_id']);vp.Rotation=source_vp.Rotation
        self.destination.Regenerate()
        placement=self.placement_observation(report,'before_set',vp)
        placement['correction_attempted']=True
        placement['correction_operation']='Existing Viewport.SetBoxCenter; no added retry'
        try:
            vp.SetBoxCenter(DB.XYZ(*center))
            placement['set_returned']=True
            self.destination.Regenerate()
            placement['post_set_regeneration_completed']=True
        except Exception as exc:
            placement['correction_error']={'type':type(exc).__name__,'traceback':traceback.format_exc()[-2000:]}
            raise
        self.placement_observation(report,'after_set',vp)
        # Track automatically generated plan/sheet dependencies too, without interpreting names/classes.
        self.created_coverage_complete=False
        report['created_owned_ids']=[]
        for owner in (view,sheet):
            for e in collect(self.destination,owner=owner.Id,cap=500):
                self.created_ids.append(e.Id);self.created_uids.append(text_type(e.UniqueId));report['created_owned_ids'].append(identity(e))
        self.created_coverage_complete=True

    def verify_created(self,report):
        c=report['created'];view=owned(self.destination,self.destination.GetElement(c['view']['unique_id']),DB.ViewPlan)
        sheet=owned(self.destination,self.destination.GetElement(c['sheet']['unique_id']),DB.ViewSheet)
        vp=owned(self.destination,self.destination.GetElement(c['viewport']['unique_id']),DB.Viewport)
        block=owned(self.destination,self.destination.GetElement(c['titleblock']['unique_id']),DB.FamilyInstance)
        if view.IsTemplate or view.ViewType!=DB.ViewType.FloorPlan:
            raise ValueError('Created view not FloorPlan')
        if self.parent is None:
            if view.GetPrimaryViewId()!=DB.ElementId.InvalidElementId:
                raise ValueError('Copied primary became dependent')
        else:
            parent=owned(self.destination,self.destination.GetElement(self.parent.created_view_uid),DB.ViewPlan)
            if view.GetPrimaryViewId()!=parent.Id:
                raise ValueError('Recreated dependent parent mismatch')
            report['parent_mapping']={'source_parent':self.expected['source_parent'],
                                      'destination_parent':identity(parent),'destination_child':identity(view)}
            report['dependent_parent_verified']=True
        relationship_fixture(self.destination,view,source_eligibility=False)
        owned(self.destination,view.GenLevel,DB.Level)
        if view.GenLevel.UniqueId!=self.level_uid or view.GetTypeId()!=self.destination.GetElement(self.type_uid).Id:
            raise ValueError('Native copied view does not use explicitly selected destination type/level')
        if report['view_route']=='RECREATED_PLAN_NOT_FULL_VIEW_TRANSFER':
            if view.GenLevel.UniqueId!=self.level_uid or view.GetTypeId()!=self.destination.GetElement(self.type_uid).Id:
                raise ValueError('Fallback destination type/level mismatch')
        expected_properties=dict(self.expected['properties'])
        if report['view_route']=='RECREATED_PLAN_NOT_FULL_VIEW_TRANSFER':
            expected_properties.update(crop_active=False,crop_visible=False)
            if view.ViewTemplateId!=DB.ElementId.InvalidElementId:raise ValueError('Fallback retained a template')
        actual_properties=plan_properties(view)
        report['crop_verification']={'expected':dict((k,expected_properties[k]) for k in ('crop_active','crop_visible')),
                                     'actual':dict((k,actual_properties[k]) for k in ('crop_active','crop_visible')),
                                     'geometry_equivalence':'NOT_VERIFIED'}
        if report['crop_verification']['actual']!=report['crop_verification']['expected']:
            raise ValueError('Destination crop flags differ from explicit source requirements: '+json.dumps(report['crop_verification'],sort_keys=True))
        if actual_properties!=expected_properties:raise ValueError('Supported display properties mismatch')
        if name(view)!=self.expected['properties']['name'] or view.Scale!=self.expected['properties']['scale']:
            raise ValueError('View name/scale correspondence failed')
        if sheet.SheetNumber!=self.expected['sheet_number'] or name(sheet)!=self.expected['sheet_name']:
            raise ValueError('Sheet metadata mismatch')
        if vp.ViewId!=view.Id or vp.SheetId!=sheet.Id or text_type(vp.Rotation)!=self.expected['rotation']:
            raise ValueError('Viewport relationship/rotation mismatch')
        if sheet.GetAllViewports().Count!=1 or block.OwnerViewId!=sheet.Id or block.GetTypeId()!=self.destination.GetElement(self.symbol_uid).Id:
            raise ValueError('Sheet viewport/title-block ownership mismatch')
        self.placement_observation(report,'verification',vp)
        require_placement(point(vp.GetBoxCenter()),self.expected['fixture']['center'])
        report['mapping']={'source_document_token':self.tokens['source'],'destination_document_token':self.tokens['destination'],
                           'view':[self.expected['source_view'],c['view']], 'sheet':[self.expected['source_sheet'],c['sheet']],
                           'viewport':[self.expected['source_viewport'],c['viewport']], 'actual_destination_level':identity(view.GenLevel)}
        self.verify_scope(view,report)
        report['relationship_and_position_verified']=True
        report['full_source_view_transfer_verified']=False
        report['model_geometry_transfer']='NOT_REQUESTED_OR_VERIFIED'

    def created_absent(self,report):
        if not self.created_coverage_complete:return False
        return all(self.destination.GetElement(eid) is None for eid in self.created_ids) and all(self.destination.GetElement(uid) is None for uid in self.created_uids)
    def hold_unresolved(self,transaction,group):_UNRESOLVED.append((self,transaction,group))
