# -*- coding: utf-8 -*-
"""Synchronous read-only adapter; caller supplies approved M31 readers and Revit DB.

Call only from a valid Revit API context. No UI or transfer module is imported.
Existing M31 native filters, enumerator disposal and revision readers are reused.
"""
import time
from plan import canonical, MAX_NODES, MAX_EDGES, MAX_BYTES

try:
    text_type = unicode
except NameError:
    text_type = str


class Discovery(object):
    def __init__(self, DB, reader, revision_reader, cancelled=None, clock=None,
                 scope_reader=None, geometry=None):
        self.DB, self.reader, self.revisions = DB, reader, revision_reader
        self.cancelled = cancelled or (lambda: False)
        self.clock = clock or time.time
        self.scope_reader, self.geometry = scope_reader, geometry
        self.binding = None

    def check(self):
        if self.cancelled():
            raise ValueError('CANCELLED')
        if self.clock() > self.deadline:
            raise ValueError('COOPERATIVE_TIME_LIMIT')

    def error(self, stage, exc):
        try:
            message = text_type(exc)[:1024]
        except Exception:
            message = 'Exception message unavailable; original exception type retained'
        self.errors.append({'stage': stage, 'error': type(exc).__name__,
                            'message': message})

    def read(self, row, field, fn):
        try:
            self.check()
            row[field] = fn()
        except Exception as exc:
            row['complete'] = False
            row.setdefault('blockers', []).append('READ_ERROR:' + field)
            self.error(row.get('key', 'document') + ':' + field, exc)
            row[field] = None
        return row[field]

    def collect(self, doc, stage, cls=None, owner=None, cap=500):
        self.check()
        result = self.reader.collect(doc, self.deadline, cls=cls, owner=owner, cap=cap)
        coverage = self.reader.coverage(result)
        self.coverage.append({'stage': stage, 'coverage': coverage})
        if result.get('complete') is not True or result.get('exhausted') is not True:
            self.error(stage, ValueError('INCOMPLETE_NATIVE_COLLECTION:' + canonical(coverage)[:1024]))
        return result['items']

    def key(self, element):
        if element is None or not element.Document.Equals(self.source):
            raise ValueError('MISSING_OR_WRONG_DOCUMENT_ELEMENT')
        uid = text_type(element.UniqueId)
        if not uid or len(uid) > 512:
            raise ValueError('INVALID_UNIQUE_ID')
        return 'source:' + uid

    def add(self, element, kind):
        self.check()
        key = self.key(element)
        if key in self.nodes:
            if self.nodes[key]['kind'] != kind:
                raise ValueError('AMBIGUOUS_RESOURCE_KIND:' + key)
            return self.nodes[key]
        if len(self.nodes) >= MAX_NODES:
            raise ValueError('NODE_LIMIT')
        row = {'key': key, 'unique_id': text_type(element.UniqueId),
               'document': 'source', 'kind': kind, 'complete': True,
               'local_id': text_type(element.Id.Value), 'blockers': []}
        self.nodes[key] = row
        self.read(row, 'name', lambda: text_type(self.DB.Element.Name.__get__(element)))
        self.read(row, 'runtime_class', lambda: text_type(element.GetType().FullName))
        return row

    def link(self, a, b):
        if len(self.edges) >= MAX_EDGES:
            raise ValueError('EDGE_LIMIT')
        self.edges.add((a, b))

    def resource(self, consumer, eid, kind):
        if eid is None or eid.Value < 0:
            return None
        obj = self.source.GetElement(eid)
        row = self.add(obj, kind)
        self.link(consumer['key'], row['key'])
        return row['key']

    def view(self, element):
        row = self.add(element, 'view')
        if row['key'] in self.views_seen:
            return row
        self.views_seen.add(row['key'])
        self.read(row, 'view_type', lambda: text_type(element.ViewType))
        self.read(row, 'template', lambda: bool(element.IsTemplate))
        self.read(row, 'view_family_type', lambda: self.resource(row, element.GetTypeId(), 'view_family_type'))
        self.read(row, 'level', lambda: self.resource(row, element.GenLevel.Id, 'level'))
        self.read(row, 'parent', lambda: self.view_reference(row, element.GetPrimaryViewId()))
        self.read(row, 'scope', lambda: self.scope(row, element))
        for field, getter in (
                ('scale', lambda: int(element.Scale)),
                ('crop_active', lambda: bool(element.CropBoxActive)),
                ('crop_visible', lambda: bool(element.CropBoxVisible)),
                ('template_id', lambda: text_type(element.ViewTemplateId.Value))):
            self.read(row, field, getter)
        if row.get('template_id') != '-1':
            row['blockers'].append('VIEW_TEMPLATE_NOT_SUPPORTED')
        if row.get('crop_active') or row.get('crop_visible'):
            row['blockers'].append('CROP_COMPATIBILITY_REQUIRES_QUALIFICATION')
        # Enumerate only direct child IDs; process views through a bounded queue.
        children = self.reader.bounded(lambda: element.GetDependentViewIds().GetEnumerator(),
            lambda eid: self.key(self.source.GetElement(eid)), 128, self.deadline)
        row['children'] = sorted(children['items'])
        row['children_coverage'] = self.reader.coverage(children)
        if not children['complete']:
            row['complete'] = False
        filters = self.reader.bounded(lambda: element.GetFilters().GetEnumerator(),
            lambda eid: self.reader.reference(self.source, eid), 128, self.deadline)
        row['filters'] = filters
        if not filters['complete']:
            row['complete'] = False
        if filters['items'] or not filters['complete']:
            row['blockers'].append('FILTERS_UNSUPPORTED_OR_INCOMPLETE')
        for key in row['children']:
            self.queue.add(key.split(':', 1)[1])
        owned = self.collect(self.source, row['key'] + ':owned', owner=element.Id)
        row['owned_count'] = len(owned)
        for e in sorted(owned, key=lambda e: text_type(e.UniqueId)):
            support = self.add(e, 'view_owned_unresolved')
            support['blockers'].append('VIEW_CONTENT_OMISSION_NOT_VERIFIED')
            self.link(row['key'], support['key'])
        return row

    def view_reference(self, row, eid):
        if eid.Value < 0:
            return None
        obj = self.source.GetElement(eid)
        key = self.key(obj)
        self.queue.add(text_type(obj.UniqueId))
        self.link(row['key'], key)
        return key

    def scope(self, row, view):
        parameter = view.get_Parameter(self.DB.BuiltInParameter.VIEWER_VOLUME_OF_INTEREST_CROP)
        if parameter is None:
            raise ValueError('SCOPE_PARAMETER_UNAVAILABLE')
        return self.resource(row, parameter.AsElementId(), 'scope')

    def sheet(self, sheet):
        row = self.add(sheet, 'sheet')
        self.read(row, 'number', lambda: text_type(sheet.SheetNumber))
        self.read(row, 'placeholder', lambda: bool(sheet.IsPlaceholder))
        elements = self.collect(self.source, row['key'] + ':owned', owner=sheet.Id)
        evidence, ports, blocks = [], 0, 0
        for e in sorted(elements, key=lambda e: text_type(e.UniqueId)):
            self.check()
            detail = self.reader.inspect_element(e, self.source, sheet, self.deadline)
            evidence.append(detail)
            if isinstance(e, self.DB.Viewport):
                kind = 'viewport'
                ports += 1
            elif (isinstance(e, self.DB.FamilyInstance) and e.Category is not None
                  and e.Category.Id.Value == int(self.DB.BuiltInCategory.OST_TitleBlocks)):
                kind = 'titleblock'
                blocks += 1
            else:
                kind = 'sheet_owned_unresolved'
            content = self.add(e, kind)
            content['evidence'] = detail
            content['complete'] = content['complete'] and detail.get('complete') is True
            self.link(row['key'], content['key'])
            if kind == 'titleblock':
                self.read(content, 'symbol', lambda: self.resource(content, e.GetTypeId(), 'titleblock_type'))
            elif kind == 'viewport':
                if e.SheetId != sheet.Id:
                    content['blockers'].append('VIEWPORT_SHEET_MISMATCH')
                self.read(content, 'view', lambda: self.view_reference(content, e.ViewId))
                self.read(content, 'center', lambda: [e.GetBoxCenter().X, e.GetBoxCenter().Y, e.GetBoxCenter().Z])
        row['viewport_count'], row['titleblock_count'] = ports, blocks
        report = {'sheet': self.reader.identity(sheet), 'elements': evidence,
                  'complete': all(e.get('complete') is True for e in evidence)}
        self.read(row, 'revision_content', lambda: self.revisions.collect(self.source, report, self.DB))
        self.check()
        if not isinstance(row.get('revision_content'), dict) or row['revision_content'].get('complete') is not True:
            row['complete'] = False
            row['blockers'].append('REVISION_READ_COVERAGE_INCOMPLETE')
        # Content capture is not permission to omit native or authored objects.
        row['revision_status'] = 'EQUIVALENCE_NOT_VERIFIED'

    def scope_decisions(self, destination):
        scopes = [n for n in self.nodes.values() if n['kind'] == 'scope']
        if not scopes or self.scope_reader is None or self.geometry is None:
            return {}
        self.check()
        source_frame = self.scope_reader.frame(self.source)
        destination_frame = self.scope_reader.frame(destination)
        self.geometry.require_frames(source_frame, destination_frame)
        collector = self.DB.FilteredElementCollector(destination)
        try:
            collector = collector.OfCategory(self.DB.BuiltInCategory.OST_VolumeOfInterest).WhereElementIsNotElementType()
            def iterator():
                it = collector.GetElementIterator()
                it.Reset()
                return it
            inventory = self.reader.bounded(iterator,
                lambda e: self.scope_reader.describe(destination, e), 1000, self.deadline)
        finally:
            collector.Dispose()
        self.coverage.append({'stage': 'destination:scopes', 'coverage': self.reader.coverage(inventory)})
        if not inventory['complete'] or not inventory['exhausted']:
            raise ValueError('DESTINATION_SCOPE_INVENTORY_INCOMPLETE')
        decisions = {}
        for row in sorted(scopes, key=lambda n: n['key']):
            self.check()
            source = self.scope_reader.describe(self.source, self.source.GetElement(row['unique_id']))
            match = self.geometry.choose_existing(source, inventory['items'])
            decisions[row['key']] = {'route': 'REUSE_VERIFIED' if match else 'COPY_REQUIRED',
                'destination_unique_id': match['unique_id'] if match else None,
                'source_geometry': source['geometry'], 'source_frame': source_frame,
                'destination_frame': destination_frame, 'complete': True,
                'qualification': 'OBSERVED_READ_ONLY; revalidate before execution'}
        return decisions

    def run(self, source, destination, capture_id):
        self.source = source
        self.nodes, self.edges, self.queue, self.views_seen = {}, set(), set(), set()
        self.coverage, self.errors = [], []
        self.deadline = self.clock() + 60.0
        result = {'schema': 'PLEGTVOS_BULK_DISCOVERY/1', 'nodes': [], 'edges': [],
                  'complete': False, 'distinct_native_documents': False,
                  'snapshot_consistency': 'NOT_VERIFIED', 'execution_authorized': False}
        try:
            if not capture_id or source is None or destination is None or source.Equals(destination):
                raise ValueError('DISTINCT_EXPLICIT_DOCUMENTS_REQUIRED')
            for doc in (source, destination):
                if not doc.IsValidObject or doc.IsFamilyDocument or doc.IsLinked:
                    raise ValueError('OPEN_NATIVE_PROJECT_REQUIRED')
            if self.binding is not None and self.binding[0] == capture_id:
                if not self.binding[1].Equals(source) or not self.binding[2].Equals(destination):
                    raise ValueError('CAPTURE_ID_REUSED_FOR_DIFFERENT_NATIVE_DOCUMENTS')
            self.binding = (capture_id, source, destination)
            result['distinct_native_documents'] = True
            result['documents'] = dict((role, {'capture_id': capture_id, 'role': role,
                'path': text_type(doc.PathName), 'title': text_type(doc.Title),
                'identity_scope': 'LIVE_DOCUMENT_FOR_THIS_CAPTURE_ONLY'})
                for role, doc in (('source', source), ('destination', destination)))
            result['destination_catalog'] = {'sheet_numbers': [], 'view_names': []}
            for cls, field, prop, cap in ((self.DB.ViewSheet, 'sheet_numbers', 'SheetNumber', 2000),
                                        (self.DB.View, 'view_names', 'Name', 5000)):
                values = self.collect(destination, 'destination:' + field, cls=cls, cap=cap)
                result['destination_catalog'][field] = sorted(text_type(getattr(e, prop)) for e in values)
            sheets = self.collect(source, 'source:sheets', cls=self.DB.ViewSheet, cap=2000)
            for sheet in sorted(sheets, key=lambda e: text_type(e.UniqueId)):
                self.check()
                self.sheet(sheet)
                if sum(len(canonical(n)) for n in self.nodes.values()) > MAX_BYTES:
                    raise ValueError('DISCOVERY_PAYLOAD_LIMIT')
            while self.queue:
                self.check()
                uid = min(self.queue)
                self.queue.remove(uid)
                self.view(source.GetElement(uid))
            # Reciprocal parent/child observations must agree; reference membership alone is not safety.
            for row in list(self.nodes.values()):
                if row['kind'] == 'view':
                    for child in row.get('children', []):
                        if self.nodes.get(child, {}).get('parent') != row['key']:
                            row['blockers'].append('INCONSISTENT_PARENT_CHILD')
                            row['complete'] = False
            result['scope_proposals'] = self.scope_decisions(destination)
            self.check()
        except Exception as exc:
            self.error('discovery', exc)
        result.update(nodes=[self.nodes[k] for k in sorted(self.nodes)],
                      edges=[list(e) for e in sorted(self.edges)],
                      errors=self.errors, collections=self.coverage)
        result['complete'] = not self.errors and all(n['complete'] for n in result['nodes'])
        if len(canonical(result)) > MAX_BYTES:
            raise ValueError('DISCOVERY_PAYLOAD_LIMIT: no partial report represented as complete')
        return result
