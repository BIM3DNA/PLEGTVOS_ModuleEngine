# -*- coding: utf-8 -*-
"""The only Revit mutation boundary for the development-only F2 experiment."""
import os
import time
import sys
import uuid
import hashlib
import json
from Autodesk.Revit import DB
from f2_core import validate_destination
from f2_reporting import text_type, write

_UNRESOLVED = []


def name(element):
    return text_type(DB.Element.Name.__get__(element))


def identity(element):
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
                                           'reason': 'No independent file/model identity established by F2'},
            'read_only': bool(doc.IsReadOnly), 'linked': bool(doc.IsLinked),
            'modifiable': bool(doc.IsModifiable), 'workshared': bool(doc.IsWorkshared),
            'cloud': bool(doc.IsModelInCloud), 'modified': bool(doc.IsModified)}


def collect(doc, cls=None, category=None, owner=None, cap=20000, instances=False, collection_name="inventory", document_role="UNSPECIFIED"):
    if cls is None and category is None and owner is None:
        raise ValueError('F2 inventory requires an explicit class or category filter')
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
                raise RuntimeError('Bounded F2 inventory incomplete: ' +
                                   json.dumps(details, ensure_ascii=True, sort_keys=True))
            values.append(iterator.Current)
        return values
    finally:
        try:
            if iterator is not None: iterator.Dispose()
        finally:
            collector.Dispose()


class NativeTransaction(object):
    def __init__(self, native): self.native = native
    def Start(self): return text_type(self.native.Start())
    def GetStatus(self): return text_type(self.native.GetStatus())
    def Commit(self): return text_type(self.native.Commit())
    def RollBack(self): return text_type(self.native.RollBack())
    def Dispose(self): self.native.Dispose()


class AbortFailures(DB.IFailuresPreprocessor):
    __namespace__ = 'PlegtvosF2_' + uuid.uuid4().hex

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



from System.Collections.Generic import List
from f2_contract import require_fixture, map_content, require_view, equivalent


class AbortDuplicateTypes(DB.IDuplicateTypeNamesHandler):
    __namespace__ = 'PlegtvosF2Duplicates_' + uuid.uuid4().hex

    def __init__(self, evidence): self.evidence = evidence

    def OnDuplicateTypeNamesFound(self, args):
        self.evidence.append({'status': 'DUPLICATE_TYPE_NAMES_ABORT'})
        return DB.DuplicateTypeAction.Abort


def vector(value):
    return [float(value.X), float(value.Y), float(value.Z)]


def type_info(doc, item):
    if item is None or not item.IsValidObject or not item.Document.Equals(doc):
        raise ValueError('Destination drafting type missing or from another document')
    if not isinstance(item, DB.ViewFamilyType) or item.ViewFamily != DB.ViewFamily.Drafting:
        raise ValueError('Expected destination ViewFamilyType.Drafting')
    current = doc.GetElement(item.Id)
    if current is None or current.UniqueId != item.UniqueId:
        raise ValueError('Stale destination drafting type')
    result = identity(item)
    result.update({'name': name(item), 'view_family': text_type(item.ViewFamily)})
    return result


def view_info(doc, view):
    if view is None or not view.IsValidObject or not view.Document.Equals(doc):
        raise ValueError('Source view unavailable or wrong document')
    if not isinstance(view, DB.ViewDrafting) or view.IsTemplate or view.ViewType != DB.ViewType.DraftingView:
        raise ValueError('Expected non-template drafting view')
    typ = type_info(doc, doc.GetElement(view.GetTypeId()))
    result = identity(view)
    result.update({'name': name(view), 'scale': int(view.Scale), 'view_type': text_type(view.ViewType),
                   'view_family': typ['view_family'], 'type': typ,
                   'template_id': text_type(view.ViewTemplateId.Value)})
    return result


def text_type_signature(item):
    if not isinstance(item, DB.TextNoteType):
        raise ValueError('Text dependency is not TextNoteType')
    result = {'name': name(item)}
    for key in ('TEXT_FONT', 'TEXT_SIZE', 'TEXT_WIDTH_SCALE', 'TEXT_BACKGROUND',
                'TEXT_STYLE_BOLD', 'TEXT_STYLE_ITALIC', 'TEXT_STYLE_UNDERLINE', 'LINE_COLOR'):
        parameter = item.get_Parameter(getattr(DB.BuiltInParameter, key))
        if parameter is None or not parameter.HasValue:
            raise ValueError('Text type field unavailable: ' + key)
        storage = text_type(parameter.StorageType)
        if storage == 'String': value = text_type(parameter.AsString())
        elif storage == 'Double': value = float(parameter.AsDouble())
        elif storage == 'Integer': value = int(parameter.AsInteger())
        else: raise ValueError('Unsupported text type storage: ' + key)
        result[key] = value
    return result


def pattern_signature(doc, eid):
    if eid.Value < 0:
        return {'builtin_id': text_type(eid.Value)}
    element = doc.GetElement(eid)
    if not isinstance(element, DB.LinePatternElement):
        raise ValueError('Line pattern dependency unavailable')
    pattern = element.GetLinePattern()
    try:
        segments = pattern.GetSegments()
        if segments.Count > 100: raise ValueError('Line pattern segment limit')
        return {'name': name(element), 'segments':
                [[text_type(s.Type), float(s.Length)] for s in segments]}
    finally:
        pattern.Dispose()


def style_signature(doc, style):
    if not isinstance(style, DB.GraphicsStyle): raise ValueError('Unsupported line style')
    cat = style.GraphicsStyleCategory
    color = cat.LineColor
    return {'name': name(style), 'style_type': text_type(style.GraphicsStyleType),
            'weight': int(cat.GetLineWeight(DB.GraphicsStyleType.Projection)),
            'color': [int(color.Red), int(color.Green), int(color.Blue)],
            'pattern': pattern_signature(doc, cat.GetLinePatternId(DB.GraphicsStyleType.Projection))}


def content_row(doc, element, owner, transform=None):
    row = identity(element)
    row.update({'category_id': text_type(element.Category.Id.Value) if element.Category else None,
                'category': text_type(element.Category.Name) if element.Category else None,
                'class': text_type(element.GetType().FullName), 'type_id': text_type(element.GetTypeId().Value),
                'owner_view_id': text_type(element.OwnerViewId.Value),
                'kind': 'UNSUPPORTED', 'status': 'UNRESOLVED'})
    try:
        typ = doc.GetElement(element.GetTypeId())
        row['type_name'] = name(typ) if typ is not None else None
        row['type_unique_id'] = text_type(typ.UniqueId) if typ is not None else None
        if not element.ViewSpecific or element.OwnerViewId != owner:
            raise ValueError('Element is not owned exclusively by selected view')
        if element.GroupId != DB.ElementId.InvalidElementId:
            raise ValueError('Grouped content unsupported')
        if isinstance(element, DB.DetailCurve):
            curve = element.GeometryCurve
            if not isinstance(curve, DB.Line) or not curve.IsBound:
                raise ValueError('Only bounded straight detail lines supported')
            points = [curve.GetEndPoint(0), curve.GetEndPoint(1)]
            if transform is not None: points = [transform.OfPoint(p) for p in points]
            row['kind'] = 'DETAIL_LINE'
            row['signature'] = {'endpoints': sorted([vector(p) for p in points]),
                                'style': style_signature(doc, element.LineStyle)}
            row['dependencies'] = [identity(element.LineStyle)]
        elif isinstance(element, DB.TextNote):
            row['kind'] = 'TEXT_NOTE'
            if element.LeaderCount != 0: raise ValueError('Text leaders unsupported')
            text = text_type(element.Text)
            if not text or len(text) > 4096 or '\t' in text or '\n' in text or '\r' in text.rstrip('\r'):
                raise ValueError('Only short single-line plain text supported')
            formatted = element.GetFormattedText()
            try:
                formatting = {}
                for key in ('Bold', 'Italic', 'Underline', 'AllCaps', 'Superscript', 'Subscript'):
                    value = text_type(getattr(formatted, 'Get' + key + 'Status')())
                    if value != 'None': raise ValueError('Rich text formatting unsupported: ' + key)
                    formatting[key] = value
            finally:
                formatted.Dispose()
            point, base, up = element.Coord, element.BaseDirection, element.UpDirection
            if transform is not None:
                point, base, up = transform.OfPoint(point), transform.OfVector(base), transform.OfVector(up)
            typ = doc.GetElement(element.GetTypeId())
            row['signature'] = {'text': text, 'position': vector(point), 'base': vector(base), 'up': vector(up),
                                'width': float(element.Width), 'wrapping': bool(element.IsTextWrappingActive),
                                'alignment': text_type(element.HorizontalAlignment), 'formatting': formatting,
                                'text_type': text_type_signature(typ)}
            row['dependencies'] = [identity(typ)]
        else:
            raise ValueError('Unsupported view-owned class')
        row['status'] = 'SUPPORTED'
    except Exception as exc:
        row['status'] = 'UNRESOLVED'
        row['reason'] = text_type(exc)
    return row


def content(doc, view, transform=None):
    rows = [content_row(doc, e, view.Id, transform) for e in collect(doc, owner=view.Id, cap=100)]
    return sorted(rows, key=lambda r: r['unique_id'])


def catalog(doc, document_role="UNSPECIFIED"):
    # Relevant dependency inventories, not a whole-document scan.
    result = {}
    for cls in (DB.ViewDrafting, DB.ViewFamilyType, DB.TextNoteType, DB.GraphicsStyle, DB.LinePatternElement):
        rows = []
        for e in collect(doc, cls=cls, cap=1000, collection_name="catalog", document_role=document_role):
            row = identity(e)
            row['name'] = name(e)
            if isinstance(e, DB.TextNoteType): row['signature'] = text_type_signature(e)
            elif isinstance(e, DB.GraphicsStyle): row['signature'] = style_signature(doc, e)
            elif isinstance(e, DB.LinePatternElement): row['signature'] = pattern_signature(doc, e.Id)
            elif isinstance(e, DB.ViewFamilyType): row['view_family'] = text_type(e.ViewFamily)
            elif isinstance(e, DB.ViewDrafting):
                row.update({'scale': int(e.Scale), 'type_id': text_type(e.GetTypeId().Value),
                            'template_id': text_type(e.ViewTemplateId.Value)})
            rows.append(row)
        result[text_type(cls.__name__)] = sorted(rows, key=lambda r: r['unique_id'])
    return result


class Host(object):
    def __init__(self, source, destination, view, target_type, acknowledged, expected_state, directory):
        self.source, self.destination = source, destination
        self.view_uid, self.type_uid = text_type(view.UniqueId), text_type(target_type.UniqueId)
        self.selected_view = view_info(source, view)
        self.selected_type = type_info(destination, target_type)
        self.expected_state, self.acknowledged, self.directory = expected_state, acknowledged, directory
        self.failures, self.created_ids, self.created_uids = [], [], []
        self.handler, self.duplicate_handler = None, None
        self.temporary_name = 'F2-' + uuid.uuid4().hex
        self.baseline, self.expected_rows = None, None

    def validate(self):
        if _UNRESOLVED: raise RuntimeError('Prior unresolved F2: operator recovery required')
        if not self.source.IsValidObject or self.source.IsModifiable:
            raise ValueError('Source unavailable or in a transaction')
        state = document_state(self.destination)
        validate_destination(state, same_document(self.source, self.destination), self.acknowledged)
        if state != self.expected_state: raise ValueError('Destination state changed after selection')
        view = self.source.GetElement(self.view_uid)
        if view_info(self.source, view) != self.selected_view: raise ValueError('Source view changed')
        if type_info(self.destination, self.destination.GetElement(self.type_uid)) != self.selected_type:
            raise ValueError('Destination drafting type changed')
        return {'source': document_state(self.source), 'destination': state, 'source_view': self.selected_view,
                'destination_type': self.selected_type, 'runtime_same_document': False,
                'adapter_path': __file__, 'engine': sys.version,
                'revit_build': text_type(self.destination.Application.VersionBuild), 'code_sha256': code_hashes(),
                'coverage': 'STRICT_ONE_LINE_ONE_TEXT; no full view fidelity claim'}

    def snapshot(self):
        view = self.source.GetElement(self.view_uid)
        return {'source': {'state': document_state(self.source), 'view': view_info(self.source, view),
                           'content': content(self.source, view), 'catalog': catalog(self.source, document_role='SOURCE')},
                'destination': {'state': document_state(self.destination), 'catalog': catalog(self.destination, document_role='DESTINATION')},
                'selected_type': type_info(self.destination, self.destination.GetElement(self.type_uid))}

    def preflight_report(self, report):
        self.baseline = report['before']
        write(self.directory, report, 'before')
        if self.selected_view['template_id'] != '-1': raise ValueError('Source view template unsupported')
        require_fixture(self.baseline['source']['content'])
        if any(r['name'] == self.temporary_name for r in self.baseline['destination']['catalog']['ViewDrafting']):
            raise ValueError('Temporary view name collision')

    def group(self):
        return NativeTransaction(DB.TransactionGroup(self.destination, 'EXPERIMENTAL F2 - rollback only'))

    def transaction(self):
        return NativeTransaction(DB.Transaction(self.destination, 'F2 temporary drafting view'))

    def configure_failures(self, transaction):
        self.handler = AbortFailures(self.failures)
        options = transaction.native.GetFailureHandlingOptions()
        options.SetFailuresPreprocessor(self.handler)
        options.SetForcedModalHandling(True)
        options.SetClearAfterRollback(False)
        transaction.native.SetFailureHandlingOptions(options)

    def remember(self, element):
        if element is None: raise ValueError('Returned destination element unavailable')
        self.created_ids.append(element.Id)
        self.created_uids.append(text_type(element.UniqueId))

    def create(self, report, force_invalid_type):
        target_type = self.destination.GetElement(self.type_uid)
        type_info(self.destination, target_type)
        type_id = DB.ElementId(-999999) if force_invalid_type else target_type.Id
        view = DB.ViewDrafting.Create(self.destination, type_id)
        self.remember(view)
        report['created'] = {'view': identity(view), 'copy_results': [], 'mapping': []}
        if force_invalid_type: raise RuntimeError('Invalid drafting-type injection unexpectedly created a view')
        view.Name = self.temporary_name
        view.Scale = self.selected_view['scale']
        self.destination.Regenerate()
        source_view = self.source.GetElement(self.view_uid)
        if content(self.source, source_view) != self.baseline['source']['content']:
            raise ValueError('Source snapshot changed before copy')
        transform = DB.ElementTransformUtils.GetTransformFromViewToView(source_view, view)
        try:
            self.expected_rows = content(self.source, source_view, transform)
            require_fixture(self.expected_rows)
            report['effective_transform'] = {'origin': vector(transform.Origin), 'x': vector(transform.BasisX),
                                              'y': vector(transform.BasisY), 'z': vector(transform.BasisZ)}
        finally:
            transform.Dispose()
        ids = List[DB.ElementId]()
        for row in self.baseline['source']['content']:
            element = self.source.GetElement(row['unique_id'])
            if element is None: raise ValueError('Stale source element')
            ids.Add(element.Id)
        options = DB.CopyPasteOptions()
        self.duplicate_handler = AbortDuplicateTypes(self.failures)
        try:
            options.SetDuplicateTypeNamesHandler(self.duplicate_handler)
            copied = DB.ElementTransformUtils.CopyElements(source_view, ids, view, DB.Transform.Identity, options)
            if copied.Count > 500: raise ValueError('Copy result limit exceeded; rollback required')
            for eid in copied:
                e = self.destination.GetElement(eid)
                self.remember(e)
                report['created']['copy_results'].append(identity(e))
        finally:
            options.Dispose()
        self.destination.Regenerate()

    def verify_created(self, report):
        created = report['created']
        view = self.destination.GetElement(created['view']['unique_id'])
        actual = view_info(self.destination, view)
        require_view(actual, self.selected_view)
        if view.GetTypeId() != self.destination.GetElement(self.type_uid).Id or name(view) != self.temporary_name:
            raise ValueError('Wrong destination view type/name')
        rows = content(self.destination, view)
        require_fixture(rows)
        created['mapping'] = map_content(self.expected_rows, rows)
        returned = set(r['unique_id'] for r in created['copy_results'])
        if len(returned) != len(created['copy_results']): raise ValueError('Duplicate copy result IDs')
        mapped = set(r['unique_id'] for r in rows)
        if not mapped.issubset(returned): raise ValueError('Owned content missing from copy results')
        dependencies = []
        expected_text = [r['signature']['text_type'] for r in self.expected_rows if r['kind'] == 'TEXT_NOTE'][0]
        expected_style = [r['signature']['style'] for r in self.expected_rows if r['kind'] == 'DETAIL_LINE'][0]
        for uid in sorted(returned - mapped):
            e = self.destination.GetElement(uid)
            if isinstance(e, DB.TextNoteType) and equivalent(text_type_signature(e), expected_text):
                kind = 'TEXT_TYPE'
            elif isinstance(e, DB.GraphicsStyle) and equivalent(style_signature(self.destination, e), expected_style):
                kind = 'LINE_STYLE'
            else: raise ValueError('Unexpected/unresolved copy dependency: ' + uid)
            dependencies.append({'unique_id': uid, 'kind': kind})
        before_uids = set(r['unique_id'] for rows0 in self.baseline['destination']['catalog'].values() for r in rows0)
        current = catalog(self.destination)
        for rows0 in current.values():
            for row in rows0:
                uid = row['unique_id']
                if uid not in before_uids and uid not in returned and uid != created['view']['unique_id']:
                    raise ValueError('Unaccounted new dependency/catalog element: ' + uid)
        created.update({'dependencies': dependencies, 'validated': True, 'observed_view': actual})

    def created_absent(self, report):
        return (all(self.destination.GetElement(eid) is None for eid in self.created_ids) and
                all(self.destination.GetElement(uid) is None for uid in self.created_uids))

    def hold_unresolved(self, transaction, group):
        _UNRESOLVED.append((self, transaction, group))


def code_hashes():
    hashes = {}
    for filename in ('script.py', 'f2_core.py', 'f2_contract.py', 'f2_revit.py', 'f2_reporting.py'):
        with open(os.path.join(os.path.dirname(__file__), filename), 'rb') as stream:
            hashes[filename] = hashlib.sha256(stream.read()).hexdigest()
    return hashes
