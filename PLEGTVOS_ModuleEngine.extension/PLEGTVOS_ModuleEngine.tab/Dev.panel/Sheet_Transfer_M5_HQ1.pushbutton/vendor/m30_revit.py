# -*- coding: utf-8 -*-
"""The only Revit mutation boundary for the development-only M30 experiment."""
import os
import time
import sys
import uuid
import m31_infrastructure
from Autodesk.Revit import DB
from m30_core import validate_destination
from m30_reporting import text_type, write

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
                                           'reason': 'No independent file/model identity established by M30'},
            'read_only': bool(doc.IsReadOnly), 'linked': bool(doc.IsLinked),
            'modifiable': bool(doc.IsModifiable), 'workshared': bool(doc.IsWorkshared),
            'cloud': bool(doc.IsModelInCloud), 'modified': bool(doc.IsModified)}


def collect(doc, cls=None, category=None, owner=None, cap=20000, instances=False, collection_name="inventory", document_role="UNSPECIFIED"):
    if cls is None and category is None and owner is None:
        raise ValueError('M30 inventory requires an explicit class or category filter')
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
                raise RuntimeError('Bounded M30 inventory incomplete: ' +
                                   json.dumps(details, ensure_ascii=True, sort_keys=True))
            values.append(iterator.Current)
        if time.time() > deadline:
            raise RuntimeError('M30 collection exceeded cooperative budget at exhaustion')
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
    def RollBack(self): return text_type(self.native.RollBack())
    def Dispose(self): self.native.Dispose()


class AbortFailures(DB.IFailuresPreprocessor):
    __namespace__ = 'PlegtvosM30_' + uuid.uuid4().hex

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



# Independent adapter: no imports from existing experimental or production commands.
import json
import hashlib
from m30_contract import require_fixture, require_names, require_placement, UNSUPPORTED
import m30_preflight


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


def source_fixture(source, view):
    view = owned(source, view, DB.ViewPlan)
    placements = []
    for vp in collect(source, cls=DB.Viewport, cap=2000, collection_name='source_viewports'):
        if vp.ViewId == view.Id:
            placements.append(vp)
    if len(placements) != 1:
        raise ValueError('Source plan must have exactly one sheet placement')
    vp = placements[0]
    sheet = owned(source, source.GetElement(vp.SheetId), DB.ViewSheet)
    contents = collect(source, owner=sheet.Id, cap=100, collection_name='source_sheet_contents')
    blocks = []
    extra = []
    for item in contents:
        if isinstance(item, DB.FamilyInstance) and item.Category is not None and item.Category.Id == DB.ElementId(DB.BuiltInCategory.OST_TitleBlocks):
            blocks.append(item)
        elif item.Id != vp.Id and not m31_infrastructure.classify(item, sheet, source)['accepted']:
            extra.append(identity(item))
    row = dict(view_type=text_type(view.ViewType), template=bool(view.IsTemplate),
               dependent=view.GetPrimaryViewId() != DB.ElementId.InvalidElementId,
               has_dependents=view.GetDependentViewIds().Count != 0,
               scope_box=parameter_id(view, DB.BuiltInParameter.VIEWER_VOLUME_OF_INTEREST_CROP) != DB.ElementId.InvalidElementId,
               view_template=view.ViewTemplateId != DB.ElementId.InvalidElementId,
               crop_active=bool(view.CropBoxActive), crop_visible=bool(view.CropBoxVisible),
               filters=view.GetFilters().Count != 0,
               plan_annotations=any(not m31_infrastructure.classify(e, view, source)['accepted']
                                    for e in collect(source, owner=view.Id, cap=100, collection_name='source_plan_owned')),
               sheet_extra=bool(extra), rotated_viewport=text_type(vp.Rotation) != 'None',
               placeholder=bool(sheet.IsPlaceholder), revisions=sheet.GetAllRevisionIds().Count != 0,
               viewport_count=sheet.GetAllViewports().Count, titleblock_count=len(blocks),
               associated_sheet_count=len(placements), scale=view.Scale, center=point(vp.GetBoxCenter()))
    return row, sheet, vp, blocks


def identities(doc):
    """Native type/instance partitions, bounded detached rows, true exhaustion."""
    rows = []
    seen = set()
    seen_uids = set()
    deadline = time.time() + 60
    for types in (True, False):
        collector = DB.FilteredElementCollector(doc)
        iterator = None
        try:
            if types:
                collector = collector.WhereElementIsElementType()
            else:
                collector = collector.WhereElementIsNotElementType()
            iterator = collector.GetElementIterator()
            iterator.Reset()
            while iterator.MoveNext():
                if time.time() > deadline or len(rows) >= 20000:
                    raise RuntimeError('M30 identity inventory INCOMPLETE: 20000/document or 60s exceeded; exhaustion=false')
                item = iterator.Current
                row = identity(item)
                row['class'] = text_type(item.GetType().FullName)
                if row['id'] in seen or row['unique_id'] in seen_uids:
                    raise ValueError('Duplicate element identity')
                seen.add(row['id'])
                seen_uids.add(row['unique_id'])
                if len(json.dumps(row, ensure_ascii=False).encode('utf-8')) > 4096:
                    raise ValueError('Identity row exceeds 4 KiB')
                rows.append(row)
            if time.time() > deadline:
                raise RuntimeError('M30 identity inventory exceeded cooperative budget at exhaustion')
        finally:
            try:
                if iterator is not None: iterator.Dispose()
            finally:
                collector.Dispose()
    return sorted(rows, key=lambda row: row['unique_id'])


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


class Host(object):
    def __init__(self, source, destination, view, plan_type, level, symbol, acknowledged, directory):
        self.source = source
        self.destination = destination
        self.source_uid = text_type(view.UniqueId)
        self.type_uid = text_type(plan_type.UniqueId)
        self.level_uid = text_type(level.UniqueId)
        self.symbol_uid = text_type(symbol.UniqueId)
        self.acknowledged = acknowledged
        self.directory = directory
        self.failures = []
        self.created_ids = []
        self.created_uids = []
        self.handler = None
        self.expected = None
        self.tokens = {'source': uuid.uuid4().hex, 'destination': uuid.uuid4().hex}

    def selection(self):
        view = owned(self.source, self.source.GetElement(self.source_uid), DB.ViewPlan)
        plan_type = owned(self.destination, self.destination.GetElement(self.type_uid), DB.ViewFamilyType)
        level = owned(self.destination, self.destination.GetElement(self.level_uid), DB.Level)
        symbol = self.destination.GetElement(self.symbol_uid)
        symbol_info(self.destination, symbol)
        if plan_type.ViewFamily != DB.ViewFamily.FloorPlan:
            raise ValueError('Destination type must be FloorPlan')
        # A type-applied template could create unsupported dependencies automatically.
        if parameter_id(plan_type, DB.BuiltInParameter.DEFAULT_VIEW_TEMPLATE) != DB.ElementId.InvalidElementId:
            raise ValueError('Destination plan type applies a view template')
        return view, plan_type, level, symbol

    def context(self):
        if _UNRESOLVED:
            raise RuntimeError('Prior unresolved M30 experiment: explicit operator intervention required')
        same = same_document(self.source, self.destination)
        for doc in (self.source, self.destination):
            validate_destination(document_state(doc), same, self.acknowledged)
        view, plan_type, level, symbol = self.selection()
        fixture, sheet, vp, blocks = source_fixture(self.source, view)
        fixture.update(distinct_documents=not same, level_valid=True, plan_type_valid=True, block_type_valid=True)
        require_fixture(fixture)
        require_names(name(view), text_type(sheet.SheetNumber),
                      [name(v) for v in collect(self.destination, cls=DB.View, cap=5000)],
                      [text_type(s.SheetNumber) for s in collect(self.destination, cls=DB.ViewSheet, cap=2000)])
        return {'source': document_state(self.source), 'destination': document_state(self.destination),
                'tokens': self.tokens, 'fixture': fixture, 'properties': plan_properties(view),
                'source_view': identity(view), 'source_sheet': identity(sheet), 'source_viewport': identity(vp),
                'source_titleblock': identity(blocks[0]), 'sheet_number': text_type(sheet.SheetNumber),
                'sheet_name': name(sheet), 'destination_plan_type': identity(plan_type),
                'destination_level': dict(identity(level), elevation=level.Elevation),
                'destination_titleblock_type': symbol_info(self.destination, symbol),
                'unsupported_properties': UNSUPPORTED,
                'model_geometry_transferred': False}

    def prepare(self):
        self.diagnose_fixture()
        self.expected = self.context()
        return self.expected

    def diagnose_fixture(self):
        if _UNRESOLVED:
            raise RuntimeError('Prior unresolved M30 experiment: explicit operator intervention required')
        self.preflight = m30_preflight.diagnose(self, sys.modules[__name__])
        if self.preflight['eligible'] is not True:
            raise ValueError(m30_preflight.summary(self.preflight))

    def validate(self):
        self.diagnose_fixture()
        current = self.context()
        if self.expected is None or current != self.expected:
            raise ValueError('Fixture changed since selection/confirmation')
        return dict(current, code_hashes=code_hashes(), adapter_path=__file__, engine=sys.version,
                    revit_version=text_type(self.destination.Application.VersionNumber),
                    revit_build=text_type(self.destination.Application.VersionBuild))

    def snapshot(self):
        # Detached identities for ALL elements (not semantic equivalence).
        stamps = (version(self.source), version(self.destination))
        before_context = self.context()
        result = {'context': before_context, 'source_identities': identities(self.source),
                  'destination_identities': identities(self.destination)}
        if before_context != self.context():
            raise ValueError('Selected state changed while collecting snapshot')
        if stamps != (version(self.source), version(self.destination)):
            raise ValueError('Document version changed while collecting snapshot')
        return result

    def preflight_report(self, report):
        print('M30: complete bounded preflight inventory; preparing rollback-only execution')
        report['preflight'] = self.preflight
        write(self.directory, report, 'before')
        self.validate()

    def group(self):
        return NativeTransaction(DB.TransactionGroup(self.destination, 'M30 EXPERIMENT - rollback only'))

    def transaction(self):
        return NativeTransaction(DB.Transaction(self.destination, 'M30 temporary plan sheet viewport'))

    def configure_failures(self, transaction):
        self.handler = AbortFailures(self.failures)
        options = transaction.native.GetFailureHandlingOptions()
        options.SetFailuresPreprocessor(self.handler)
        options.SetForcedModalHandling(True)
        options.SetClearAfterRollback(False)
        transaction.native.SetFailureHandlingOptions(options)

    def record_created(self, report, key, element):
        # Capture numeric ID first, so later identity/property failures do not lose it.
        self.created_ids.append(element.Id)
        self.created_uids.append(text_type(element.UniqueId))
        report['created'][key] = identity(element)

    def create(self, report, injected):
        print('M30: creating temporary plan, sheet and viewport')
        view, plan_type, level, symbol = self.selection()
        report['created'] = {}
        new_view = DB.ViewPlan.Create(self.destination, plan_type.Id, level.Id)
        self.record_created(report, 'view', new_view)
        if injected:
            raise RuntimeError('INJECTED_AFTER_PLAN_CREATION')
        new_view.Name = self.expected['properties']['name']
        new_view.Scale = view.Scale
        new_view.DetailLevel = view.DetailLevel
        new_view.DisplayStyle = view.DisplayStyle
        new_view.Discipline = view.Discipline
        new_view.CropBoxActive = False
        new_view.CropBoxVisible = False
        sheet = DB.ViewSheet.Create(self.destination, symbol.Id)
        self.record_created(report, 'sheet', sheet)
        sheet.SheetNumber = self.expected['sheet_number']
        sheet.Name = self.expected['sheet_name']
        self.destination.Regenerate()
        blocks = collect(self.destination, category=DB.BuiltInCategory.OST_TitleBlocks, owner=sheet.Id, cap=20, instances=True)
        if len(blocks) != 1:
            raise ValueError('Expected one created title block')
        self.record_created(report, 'titleblock', blocks[0])
        if not DB.Viewport.CanAddViewToSheet(self.destination, sheet.Id, new_view.Id):
            raise ValueError('Created plan cannot be placed on created sheet')
        center = self.expected['fixture']['center']
        vp = DB.Viewport.Create(self.destination, sheet.Id, new_view.Id, DB.XYZ(*center))
        self.record_created(report, 'viewport', vp)
        self.destination.Regenerate()
        # Regeneration can move the initial center as the crop/viewport box resolves.
        vp.SetBoxCenter(DB.XYZ(*center))
        self.destination.Regenerate()

    def verify_created(self, report):
        created = report['created']
        view = owned(self.destination, self.destination.GetElement(created['view']['unique_id']), DB.ViewPlan)
        sheet = owned(self.destination, self.destination.GetElement(created['sheet']['unique_id']), DB.ViewSheet)
        vp = owned(self.destination, self.destination.GetElement(created['viewport']['unique_id']), DB.Viewport)
        block = owned(self.destination, self.destination.GetElement(created['titleblock']['unique_id']), DB.FamilyInstance)
        if view.ViewType != DB.ViewType.FloorPlan or view.IsTemplate or view.GetTypeId() != self.destination.GetElement(self.type_uid).Id:
            raise ValueError('Created plan class/type mismatch')
        if view.GenLevel is None or view.GenLevel.UniqueId != self.level_uid:
            raise ValueError('Created level association mismatch')
        if plan_properties(view) != self.expected['properties']:
            raise ValueError('Created supported properties mismatch')
        if view.ViewTemplateId != DB.ElementId.InvalidElementId or parameter_id(view, DB.BuiltInParameter.VIEWER_VOLUME_OF_INTEREST_CROP) != DB.ElementId.InvalidElementId:
            raise ValueError('Unexpected created template/scope dependency')
        if sheet.SheetNumber != self.expected['sheet_number'] or name(sheet) != self.expected['sheet_name']:
            raise ValueError('Created sheet metadata mismatch')
        if vp.ViewId != view.Id or vp.SheetId != sheet.Id or text_type(vp.Rotation) != 'None':
            raise ValueError('Viewport association/rotation mismatch')
        if sheet.GetAllViewports().Count != 1:
            raise ValueError('Unexpected viewport count')
        if block.OwnerViewId != sheet.Id or block.GetTypeId() != self.destination.GetElement(self.symbol_uid).Id:
            raise ValueError('Created title-block association mismatch')
        if len(collect(self.destination, category=DB.BuiltInCategory.OST_TitleBlocks, owner=sheet.Id, cap=20, instances=True)) != 1:
            raise ValueError('Unexpected title-block count')
        require_placement(point(vp.GetBoxCenter()), self.expected['fixture']['center'])
        report['mapping'] = {'source_document': self.tokens['source'], 'destination_document': self.tokens['destination'],
                             'view': [self.expected['source_view'], created['view']],
                             'sheet': [self.expected['source_sheet'], created['sheet']],
                             'viewport': [self.expected['source_viewport'], created['viewport']]}
        report['supported_properties_verified'] = True
        report['unsupported_properties'] = UNSUPPORTED
        report['model_geometry_transferred'] = False

    def created_absent(self, report):
        print('M30: verifying temporary identities absent after rollback')
        for eid in self.created_ids:
            if self.destination.GetElement(eid) is not None: return False
        for uid in self.created_uids:
            if self.destination.GetElement(uid) is not None: return False
        return True

    def hold_unresolved(self, transaction, group):
        _UNRESOLVED.append((self, transaction, group))
