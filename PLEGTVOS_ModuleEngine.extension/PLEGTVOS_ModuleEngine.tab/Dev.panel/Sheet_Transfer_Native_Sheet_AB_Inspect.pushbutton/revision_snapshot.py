# -*- coding: utf-8 -*-
"""Read-only A/B capture helper, not a pyRevit button or transfer entry point.
Call Session.capture only in a valid synchronous Revit API context.
Manual fixture creation is outside this module. No automatic Revit execution.
"""
import os
import sys
import json
import hashlib
import time
import uuid


def load_reader():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    button = os.path.join(root, 'PLEGTVOS_ModuleEngine.extension', 'PLEGTVOS_ModuleEngine.tab',
                          'Dev.panel', 'Sheet_Transfer_M31_Inspect.pushbutton')
    with open(os.path.join(root, 'docs', 'SHEET_TRANSFER_M31_INSPECT_MANIFEST.json'), 'rb') as f:
        manifest = json.loads(f.read().decode('utf-8'))
    for filename, expected in manifest['files'].items():
        with open(os.path.join(button, filename), 'rb') as f:
            if hashlib.sha256(f.read()).hexdigest() != expected:
                raise ValueError('Read-only M31 dependency hash mismatch')
    sys.path.insert(0, button)
    try:
        import inspect31
        import inspect31_revit
        import inspect31_report
        import inspect31_predicate
        for module in (inspect31, inspect31_revit, inspect31_report, inspect31_predicate):
            if os.path.normcase(os.path.realpath(os.path.dirname(module.__file__))) != os.path.normcase(os.path.realpath(button)):
                raise ValueError('Cached inspector dependency from unexpected directory')
        return inspect31, inspect31_revit, inspect31_report
    finally:
        sys.path.remove(button)


def compare_snapshots(a, b):
    if a['phase'] != 'A_AFTER_SHEET' or b['phase'] != 'B_AFTER_VIEWPORT':
        raise ValueError('A/B phase mismatch')
    if a['session_token'] != b['session_token'] or a['sheet'] != b['sheet'] or a['document'] != b['document']:
        raise ValueError('Different sheet/document/session')
    if not a['complete'] or not b['complete']:
        raise ValueError('Incomplete snapshot cannot establish a delta')
    if a.get('titleblocks') != b.get('titleblocks'):
        raise ValueError('Title-block identity changed between snapshots')
    if a['viewport_count'] != 0 or b['viewport_count'] != 1:
        raise ValueError('Fixture requires zero then one viewport')
    def rows(report):
        result = {}
        for row in report['elements']:
            ident = row['identity']['value'];uid = ident['unique_id']
            if uid in result: raise ValueError('Duplicate observation identity')
            result[uid] = row
        return result
    before, after = rows(a), rows(b)
    missing = sorted(set(before) - set(after))
    return {'status': 'OBSERVED_DELTA' if not missing else 'UNEXPECTED_REMOVAL',
            'added_unique_ids': sorted(set(after) - set(before)), 'missing_unique_ids': missing,
            'changed_observations': sorted(k for k in set(before) & set(after) if before[k] != after[k]),
            'causal_creation_verified': False, 'safe_omission_verified': False,
            'content_equivalence': 'NOT_VERIFIED', 'cleanup_verified': False,
            'meaning': 'Observed between snapshots; manual actions/external add-in causality not established'}


class Session(object):
    def __init__(self, doc, sheet, acknowledgement):
        from Autodesk.Revit import DB
        if acknowledgement != 'DISPOSABLE NATIVE SUPPORT EXPERIMENT':
            raise ValueError('Explicit disposable-fixture acknowledgement required')
        if (not doc.IsValidObject or doc.IsFamilyDocument or doc.IsLinked or doc.IsWorkshared
                or doc.IsModelInCloud or doc.IsModifiable or not doc.PathName):
            raise ValueError('Use a saved local non-workshared disposable project outside a transaction')
        if not isinstance(sheet, DB.ViewSheet) or not sheet.IsValidObject or not sheet.Document.Equals(doc):
            raise ValueError('Explicit sheet must belong to the selected project')
        self.doc = doc
        self.sheet_uid = sheet.UniqueId
        self.token = str(uuid.uuid4())
        self.a = None
        self.finished = False

    def capture(self, phase, evidence_directory):
        from Autodesk.Revit import DB
        core, reader, reporting = load_reader()
        if self.finished or phase not in ('A_AFTER_SHEET', 'B_AFTER_VIEWPORT'):
            raise ValueError('Invalid or already completed experiment phase')
        if (phase == 'A_AFTER_SHEET') != (self.a is None):
            raise ValueError('Capture A once before B')
        doc = self.doc
        if not doc.IsValidObject or doc.IsModifiable: raise ValueError('Project unavailable or transaction active')
        sheet = doc.GetElement(self.sheet_uid)
        if not isinstance(sheet, DB.ViewSheet) or not sheet.IsValidObject or not sheet.Document.Equals(doc):
            raise ValueError('Selected sheet identity unavailable')
        deadline = time.time() + 60
        owned = reader.collect(doc, deadline, owner=sheet.Id, cap=100)
        report = {'version': 'PLEGTVOS_NATIVE_REVISION_AB/1', 'phase': phase,
                  'session_token': self.token, 'document': {'title': core.text(doc.Title), 'path': core.text(doc.PathName)},
                  'sheet': reader.identity(sheet), 'status': 'INCOMPLETE', 'complete': False,
                  'captured_at_epoch': time.time(), 'engine': sys.version,
                  'revit_version': core.text(doc.Application.VersionNumber),
                  'revit_build': core.text(doc.Application.VersionBuild),
                  'transaction_started': False, 'cleanup_verified': False, 'acceptance_changed': False,
                  'snapshot_consistency': 'NOT_VERIFIED', 'safe_omission_verified': False,
                  'sheet_creation': 'MANUAL_UI_USER_DECLARED_NOT_AUTOMATICALLY_VERIFIED',
                  'collection': reader.coverage(owned), 'elements': [], 'errors': []}
        seen = set()
        for e in [sheet] + owned['items']:
            if time.time() > deadline:
                report['errors'].append('Cooperative budget exhausted');break
            if e.UniqueId in seen:
                report['errors'].append('Duplicate owner identity');continue
            seen.add(e.UniqueId)
            report['elements'].append(reader.inspect_element(e, doc, sheet, deadline))
        report['elements'] = reader.relationships(report['elements'], None, core.text(sheet.Id.Value))
        report['elements'].sort(key=lambda row:(core.value(row['identity']) or {}).get('unique_id',''))
        ports = [e for e in owned['items'] if isinstance(e, DB.Viewport)]
        blocks = [e for e in owned['items'] if isinstance(e, DB.FamilyInstance) and e.Category is not None
                  and e.Category.Id.Value == int(DB.BuiltInCategory.OST_TitleBlocks)]
        report['viewport_count'] = len(ports)
        report['titleblocks'] = [reader.identity(e) for e in blocks]
        if len(blocks) != 1 or len(ports) != (0 if phase == 'A_AFTER_SHEET' else 1):
            report['errors'].append('Expected one title block and zero/one viewport')
        report['complete'] = (not report['errors'] and owned['complete'] and
                              not reader.has_errors(report['elements']))
        if report['complete']: report['status'] = 'OBSERVED_WITH_DECLARED_LIMITATIONS'
        if phase == 'B_AFTER_VIEWPORT' and report['complete']:
            report['comparison'] = compare_snapshots(self.a, report)
        # Caller supplies a fresh directory per phase; persist refuses existing files.
        reporting.persist(evidence_directory, report)
        if report['complete']:
            if phase == 'A_AFTER_SHEET': self.a = json.loads(reporting.encode(report).decode('ascii'))
            else: self.finished = True
        return report
