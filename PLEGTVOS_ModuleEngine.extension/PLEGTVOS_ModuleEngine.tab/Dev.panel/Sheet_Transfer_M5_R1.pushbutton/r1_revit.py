# -*- coding: utf-8 -*-
"""R1 adapter: reuse M30 creation/lifecycle, M31 reads, M5-C1 value contracts."""
import os
import sys
import time
import r1_contract as contract
import r1_reporting
import m30_revit as api
import m30_contract
import inspect31
import inspect31_revit as reader
import revision_content
import native_revision_compare as rules
import native_fidelity
import scb_contract as placement
import scb_type_inspection as types
from System.Collections.Generic import List

DB = api.DB
_HELD = []


def revision_catalog(doc):
    # Native class filter + explicit bounded iterator supplied by the unchanged M30 helper.
    revisions = api.collect(doc, cls=DB.Revision, cap=2)
    if len(revisions) != 1: raise ValueError('Exactly one pre-existing R1 project revision required')
    obj = api.owned(doc, revisions[0], DB.Revision)
    row = {'identity': revision_content.identity(obj, doc),
           'values': revision_content.props(obj, ('SequenceNumber', 'Description', 'RevisionDate',
                                                'Issued', 'IssuedBy', 'IssuedTo')),
           'project_number': revision_content.observe(lambda: rules.required_text(obj.RevisionNumber, False)),
           'numbering': revision_content.observe(lambda: revision_content.numbering(doc, obj, DB, time.time()+60))}
    row['values']['Visibility'] = revision_content.observe(lambda: api.text_type(obj.Visibility))
    result = {'complete': True, 'exhausted': True, 'errors': [], 'revisions': [row],
              'numbering_mode': revision_content.observe(lambda: api.text_type(
                  DB.RevisionSettings.GetRevisionSettings(doc).RevisionNumbering))}
    if not revision_content.read_complete(result): result['complete'] = False
    return result


def inspect_owned(doc, owner):
    deadline = time.time() + 60
    rows = reader.collect(doc, deadline, owner=owner.Id, cap=100)
    if not rows['complete'] or not rows['exhausted'] or rows['errors']:
        raise ValueError('R1 owned inventory incomplete: ' + rules.canonical(reader.coverage(rows)))
    elements = sorted(rows['items'], key=lambda e: api.identity(e)['unique_id'])
    result = [reader.inspect_element(e, doc, owner, deadline) for e in elements]
    if len(set(rules.observed(row['identity'])['unique_id'] for row in result)) != len(result):
        raise ValueError('Duplicate owned identity')
    return result


def capture(doc, sheet):
    result = {'version': 'PLEGTVOS_M31_RELATIONSHIPS/1', 'sheet': reader.identity(sheet),
              'runtime': {'revit_version': api.text_type(doc.Application.VersionNumber)},
              'elements': inspect_owned(doc, sheet)}
    result['complete'] = all(r.get('complete') is True for r in result['elements'])
    result['revision_content'] = revision_content.collect(doc, result, DB)
    return result


def content_policy(rows, viewport_uid=None, titleblock_uid=None):
    observations = []
    for row in rows:
        if row.get('complete') is not True: raise ValueError('R1 content read incomplete')
        identity = rules.observed(row['identity']); category = rules.observed(row['category'])
        predicate = row['predicate']
        canonical = predicate.get('canonical_result')
        if not isinstance(canonical,dict) or canonical.get('reads_complete') is not True:
            raise ValueError('R1 relationship read incomplete')
        classification = contract.classify_observation(identity['class'], category.get('builtin'),
            predicate.get('status') == 'MATCH' and canonical.get('accepted') is True, identity['unique_id'] == viewport_uid,
            identity['unique_id'] == titleblock_uid)
        observations.append({'identity': identity, 'classification': classification,
                             'relationship': predicate, 'safe_omission': 'NOT_VERIFIED'})
    return observations


def symbol_parameters(doc, symbol):
    errors = []
    result = inspect31.bounded(lambda: symbol.Parameters.ForwardIterator(),
        lambda p: types.parameter(doc, p, errors), 128, time.time()+60)
    if not result['complete'] or not result['exhausted'] or result['errors'] or errors:
        raise ValueError('Title-block type parameters incomplete')
    return {'properties': {}, 'parameters': result['items']}


class Host(api.Host):
    def __init__(self, source, destination, sheet, plan_type, level, symbol, revision, confirm):
        # Resolve the selected sheet's only viewport; never select an arbitrary plan.
        sheet = api.owned(source, sheet, DB.ViewSheet)
        rows = reader.collect(source, time.time()+60, cls=DB.Viewport, owner=sheet.Id, cap=2)
        if not rows['complete'] or not rows['exhausted'] or len(rows['items']) != 1:
            raise ValueError('Select a source sheet with exactly one viewport')
        view = api.owned(source, source.GetElement(rows['items'][0].ViewId), DB.ViewPlan)
        api.Host.__init__(self, source, destination, view, plan_type, level, symbol, True, None)
        self.sheet_uid = api.text_type(sheet.UniqueId)
        self.revision_uid = api.text_type(api.owned(destination, revision, DB.Revision).UniqueId)
        self.confirm = confirm; self.operator_confirmed = False; self.cancelled = False
        self.stage = 'preflight'; self.report = None; self.evidence = None
        self.diagnostics = {}

    def context(self):
        if _HELD: raise ValueError('Prior R1 cleanup uncertainty; restart/intervention required')
        states = [api.document_state(d) for d in (self.source, self.destination)]
        contract.require_documents(states[0], states[1], api.same_document(self.source, self.destination))
        for state in states: r1_reporting.check_path(state['path'])
        file_identities = r1_reporting.require_distinct_fixture_files([state['path'] for state in states])
        for doc in (self.source, self.destination):
            if not any(d.Equals(doc) for d in open_documents(doc.Application)):
                raise ValueError('Selected native document is not open')
        view, typ, level, symbol = self.selection()
        fixture, sheet, vp, blocks = api.source_fixture(self.source, view)
        if api.text_type(sheet.UniqueId) != self.sheet_uid or len(blocks) != 1:
            raise ValueError('Missing/ambiguous selected source sheet or title block')
        if api.name(view) != contract.VIEW_NAME or sheet.SheetNumber != contract.SHEET_NUMBER or api.name(sheet) != contract.SHEET_NAME:
            raise ValueError('Wrong R1 source sheet/plan fixture')
        for key in ('template', 'dependent', 'has_dependents', 'scope_box', 'view_template',
                    'crop_active', 'crop_visible', 'filters', 'rotated_viewport', 'placeholder'):
            if fixture[key] is not False: raise ValueError('Unsupported R1 source dependency: ' + key)
        if fixture['revisions'] is not True: raise ValueError('R1 requires populated source sheet revisions')
        if fixture['view_type'] != 'FloorPlan' or fixture['viewport_count'] != 1 or fixture['scale'] <= 0:
            raise ValueError('Unsupported R1 source plan/layout')
        for element in (view, sheet, vp, blocks[0], typ, level, symbol):
            if element.GroupId != DB.ElementId.InvalidElementId or element.AssemblyInstanceId != DB.ElementId.InvalidElementId:
                raise ValueError('Grouped/assembled resource unsupported')
        m30_contract.require_names(api.name(view), api.text_type(sheet.SheetNumber),
            [api.name(v) for v in api.collect(self.destination, cls=DB.View, cap=5000)],
            [api.text_type(s.SheetNumber) for s in api.collect(self.destination, cls=DB.ViewSheet, cap=2000)])
        source_type = api.owned(self.source, self.source.GetElement(view.GetTypeId()), DB.ViewFamilyType)
        if source_type.DefaultTemplateId != DB.ElementId.InvalidElementId or typ.DefaultTemplateId != DB.ElementId.InvalidElementId:
            raise ValueError('Type-applied template unsupported')
        a, b = [types.type_observation(d, t, time.time()+30)
                for d,t in ((self.source, source_type), (self.destination, typ))]
        if any(x['coverage'] != 'EXPOSED_PARAMETER_ENUMERATION_COMPLETE' for x in (a,b)):
            raise ValueError('FloorPlan type reads incomplete')
        type_comparison = types.compare(a,b)
        source_symbol = api.owned(self.source, blocks[0].Symbol, DB.FamilySymbol)
        source_info = api.symbol_info(self.source, source_symbol)
        target_info = api.symbol_info(self.destination, symbol)
        symbol_comparison = types.compare(symbol_parameters(self.source,source_symbol),
                                          symbol_parameters(self.destination,symbol))
        for result in (type_comparison, symbol_comparison):
            if any(row['status'] in ('DIFFERENCE_CONFIRMED','UNREADABLE') for row in result['fields']):
                raise ValueError('Exposed destination resource settings incompatible: '+rules.canonical(result))
        source_level = api.owned(self.source, view.GenLevel, DB.Level)
        placement.require_point([source_level.Elevation,level.Elevation,0.0])
        contract.require_resources(typ.ViewFamily == DB.ViewFamily.FloorPlan,
            abs(source_level.Elevation-level.Elevation) <= placement.TOLERANCE,
            source_info['family'] == target_info['family'] and source_info['name'] == target_info['name']
            and 'A1' in source_info['family'] and 'metric' in source_info['family'].lower(), False)
        if source_info['family'] != 'A1 metric' or source_info['name'] != 'A1 metric':
            raise ValueError('Exact A1 metric family/type required')
        sheets = api.collect(self.source, cls=DB.ViewSheet, cap=2)
        if len(sheets) != 1 or api.text_type(sheets[0].UniqueId) != self.sheet_uid:
            raise ValueError('R1 requires exactly one designated source sheet')
        if api.collect(self.destination, cls=DB.ViewSheet, cap=2):
            raise ValueError('R1 destination must initially contain no sheets')
        catalogs = [revision_catalog(d) for d in (self.source, self.destination)]
        self.diagnostics['revision_resources'] = catalogs
        selected_revision = api.owned(self.destination, self.destination.GetElement(self.revision_uid), DB.Revision)
        revision_map = contract.revision_mapping(catalogs[0], catalogs[1],
                                                 revision_content.identity(selected_revision, self.destination), rules)
        return {'source': states[0], 'destination': states[1], 'fixture_file_identities': file_identities,
            'source_view': api.identity(view),
            'source_sheet': api.identity(sheet), 'source_viewport': api.identity(vp),
            'source_titleblock': api.identity(blocks[0]), 'properties': api.plan_properties(view),
            'sheet_number': api.text_type(sheet.SheetNumber), 'sheet_name': api.name(sheet),
            'fixture': fixture, 'destination_type': api.identity(typ), 'destination_level': api.identity(level),
            'destination_symbol': target_info, 'type_observations': [a,b], 'type_comparison': type_comparison,
            'symbol_comparison': symbol_comparison, 'revision_contract': revision_map, 'resource_contract':
            'Owned compatible API class/placement, matching exposed scalars and level elevation; internal/reference/family fidelity NOT_VERIFIED'}

    def source_evidence(self):
        view = api.owned(self.source, self.source.GetElement(self.source_uid), DB.ViewPlan)
        sheet = api.owned(self.source, self.source.GetElement(self.sheet_uid), DB.ViewSheet)
        evidence = capture(self.source, sheet)
        self.diagnostics['last_source_capture'] = evidence
        content = rules.validate(evidence)
        rules.sheet_metadata(content)
        contract.require_membership(content, self.expected['revision_contract'], 'source', rules)
        catalog = revision_catalog(self.source)
        if catalog != self.expected['revision_contract']['source_catalog']:
            raise ValueError('Source revision resource changed')
        if rules.structure(content) != 'VERIFIED': raise ValueError('Native revision schedule relationship unresolved')
        evidence['plan_owned'] = inspect_owned(self.source, view)
        evidence['r1_classification'] = content_policy(evidence['elements'],
            self.expected['source_viewport']['unique_id'], self.expected['source_titleblock']['unique_id'])
        evidence['plan_classification'] = content_policy(evidence['plan_owned'])
        if content['unsupported_content'] or any(row['classification']=='UNSUPPORTED_CONTENT'
                for row in evidence['r1_classification']+evidence['plan_classification']):
            raise ValueError('Unsupported authored source content; no transaction permitted')
        return evidence

    def validate(self):
        self.stage = 'validate_live_fixture'
        current = self.context()
        if self.expected is not None and self.expected != current:
            raise ValueError('R1 fixture changed after selection')
        self.expected = current
        return current

    def snapshot(self):
        self.stage = 'bounded_snapshot'
        stamps = [api.version(d) for d in (self.source,self.destination)]
        context = self.context()
        result = {'context': context, 'source_evidence': self.source_evidence(),
                  'source_identities': api.identities(self.source),
                  'destination_identities': api.identities(self.destination)}
        if stamps != [api.version(d) for d in (self.source,self.destination)] or context != self.context():
            raise ValueError('Snapshot changed during bounded reads')
        return result

    def preflight_report(self, report):
        self.report = report; self.evidence = report['before']['source_evidence']
        report['preflight'] = 'R1_VALIDATED_WITH_DECLARED_UNKNOWN_SUBJECTS'
        report['revision_mapping'] = self.expected['revision_contract']
        report['limitations'] = m30_contract.UNSUPPORTED + [
            'Unknown Element/GraphicsStyle/SketchPlane are experiment subjects, NOT safely omitted content',
            'No revision presentation, full family, model geometry, Undo or file-byte equivalence',
            'No inferred source/destination support-element identity map']
        r1_reporting.encode(report)  # Serialization capability checked before BEGIN.
        self.stage = 'operator_confirmation'
        if self.confirm(self.expected) != contract.ACK:
            self.cancelled = True
            raise ValueError('Operator declined exact R1 acknowledgment')
        self.operator_confirmed = True
        report['operator_confirmed'] = True
        self.validate()
        if self.snapshot() != report['before']: raise ValueError('Fixture changed during confirmation')

    def group(self):
        if not self.operator_confirmed: raise ValueError('R1 BEGIN authorization missing')
        self.stage = 'group_start'
        return api.NativeTransaction(DB.TransactionGroup(self.destination, 'M5 R1 - mandatory rollback'))

    def transaction(self):
        self.stage = 'transaction_start'
        return api.NativeTransaction(DB.Transaction(self.destination, 'R1 temporary recreation'))

    def create(self, report, injected):
        self.stage = 'recreate_plan_sheet_viewport'
        report['recreation_attempt'] = {'status':'ATTEMPTED','last_created':None}
        try:
            api.Host.create(self, report, injected)
            self.stage = 'inspect_native_state_before_revision_assignment'
            sheet = api.owned(self.destination, self.destination.GetElement(report['created']['sheet']['unique_id']), DB.ViewSheet)
            native = capture(self.destination, sheet)
            report['native_before_revision_assignment'] = native
            content = rules.validate(native)
            if rules.structure(content) != 'VERIFIED':
                raise ValueError('Ambiguous native schedule pair before revision assignment')
            if rules.normalized(content)['ordered_revisions'] or content['additional_revisions']['items']:
                raise ValueError('Unexpected native revision membership before explicit assignment')
            report['native_automatic_membership_preserved'] = False
            if self.source_evidence() != self.evidence:
                raise ValueError('Source changed before revision assignment')
            if revision_catalog(self.destination) != self.expected['revision_contract']['destination_catalog']:
                raise ValueError('Destination revision changed before assignment')
            revision = api.owned(self.destination, self.destination.GetElement(self.revision_uid), DB.Revision)
            if revision_content.identity(revision, self.destination) != self.expected['revision_contract']['destination']:
                raise ValueError('Destination revision mapping changed')
            ids = List[DB.ElementId]()
            ids.Add(revision.Id)  # Only the re-resolved destination-owned revision ID.
            self.stage = 'assign_existing_destination_revision'
            report['revision_assignment'] = {'status': 'ATTEMPTED', 'destination': revision_content.identity(revision, self.destination)}
            sheet.SetAdditionalRevisionIds(ids)
            report['revision_assignment']['status'] = 'API_RETURNED_PENDING_READBACK'
            self.destination.Regenerate()
            report['recreation_attempt']['status'] = 'CREATED_PENDING_VERIFICATION'
        except Exception:
            report['recreation_attempt']['status'] = 'FAILED'
            report['recreation_attempt']['failed_stage'] = self.stage
            raise

    def record_created(self, report, key, element):
        api.Host.record_created(self,report,key,element)
        self.stage = 'created_' + key
        report['recreation_attempt']['last_created'] = key

    def verify_created(self, report):
        self.stage = 'inspect_actual_destination'
        created = report['created']
        view = api.owned(self.destination, self.destination.GetElement(created['view']['unique_id']), DB.ViewPlan)
        sheet = api.owned(self.destination, self.destination.GetElement(created['sheet']['unique_id']), DB.ViewSheet)
        vp = api.owned(self.destination, self.destination.GetElement(created['viewport']['unique_id']), DB.Viewport)
        block = api.owned(self.destination, self.destination.GetElement(created['titleblock']['unique_id']), DB.FamilyInstance)
        if (view.GetTypeId() != self.destination.GetElement(self.type_uid).Id or view.GenLevel is None
                or view.GenLevel.UniqueId != self.level_uid or view.IsTemplate or view.ViewType != DB.ViewType.FloorPlan
                or view.GetPrimaryViewId() != DB.ElementId.InvalidElementId or view.GetDependentViewIds().Count
                or view.ViewTemplateId != DB.ElementId.InvalidElementId or view.GetFilters().Count
                or api.parameter_id(view, DB.BuiltInParameter.VIEWER_VOLUME_OF_INTEREST_CROP) != DB.ElementId.InvalidElementId
                or api.plan_properties(view) != self.expected['properties']):
            raise ValueError('Created FloorPlan relationship/properties mismatch')
        if (vp.ViewId != view.Id or vp.SheetId != sheet.Id or api.text_type(vp.Rotation) != 'None'
                or sheet.GetAllViewports().Count != 1 or block.OwnerViewId != sheet.Id
                or block.GetTypeId() != self.destination.GetElement(self.symbol_uid).Id):
            raise ValueError('Created sheet/viewport/title-block relationships mismatch')
        center = api.point(vp.GetBoxCenter()); expected = self.expected['fixture']['center']
        placement.require_placement(center,expected)
        after = capture(self.destination,sheet)
        content = rules.validate(after)
        contract.require_membership(content, self.expected['revision_contract'], 'destination', rules)
        if revision_catalog(self.destination) != self.expected['revision_contract']['destination_catalog']:
            raise ValueError('Destination revision definition changed')
        report['revision_assignment']['status'] = 'MEMBERSHIP_AND_SCALARS_VERIFIED_WITHIN_CONTRACT'
        result = native_fidelity.assess(self.evidence,after,self.evidence['sheet'],after['sheet'],
            reader.identity(self.destination.GetElement(self.symbol_uid)),rules)
        # The unchanged coordinator invokes this once before and once after Commit.
        phase = ('DESTINATION_DURING_TRANSACTION' if not report.get('recreation_observations')
                 else 'DESTINATION_AFTER_INNER_COMMIT')
        observation = {'phase': phase, 'sheet_report': after, 'assessment': result,
            'view': reader.identity(view), 'view_properties': api.plan_properties(view),
            'viewport': reader.identity(vp), 'center': center, 'expected_center': expected,
            'z_delta_diagnostic_only': center[2]-expected[2],
            'classifications': content_policy(after['elements'],created['viewport']['unique_id'],created['titleblock']['unique_id'])}
        report['mapping'] = dict((key, {'source': self.expected['source_'+key],
                                        'destination': created[key]}) for key in ('view','sheet','viewport','titleblock'))
        report.setdefault('recreation_observations',[]).append(observation)
        if len(report['recreation_observations']) > 2: raise ValueError('Unexpected repeated capture')
        if result['errors'] or any(result.get(k)!='VERIFIED' for k in ('structure','revision_scalars','sheet_metadata','titleblock_identity')):
            raise ValueError('Required observable recreation properties not verified')
        if any(r['classification']=='UNSUPPORTED_CONTENT' for r in observation['classifications']):
            raise ValueError('Unexpected unsupported destination content')
        if self.source_evidence() != self.evidence: raise ValueError('Source observations changed')
        # Whole bounded identity delta includes generated support/resources, not only four known objects.
        baseline = set(r['unique_id'] for r in report['before']['destination_identities'])
        current = api.identities(self.destination)
        if not baseline.issubset(set(r['unique_id'] for r in current)):
            raise ValueError('Destination baseline identities disappeared during recreation')
        report['generated_identity_delta'] = [r for r in current if r['unique_id'] not in baseline]
        r1_reporting.encode(report)

    def created_absent(self, report):
        return (api.Host.created_absent(self,report) and all(
            self.destination.GetElement(row['unique_id']) is None for row in report.get('generated_identity_delta',[])))

    def hold_unresolved(self, transaction, group):
        _HELD.append((self,transaction,group))
        api.Host.hold_unresolved(self,transaction,group)


def open_documents(application):
    result = inspect31.bounded(lambda: application.Documents.ForwardIterator(), lambda d:d,100,time.time()+60)
    if not result['complete'] or not result['exhausted'] or result['errors']:
        raise ValueError('Open native document enumeration incomplete')
    return result['items']
