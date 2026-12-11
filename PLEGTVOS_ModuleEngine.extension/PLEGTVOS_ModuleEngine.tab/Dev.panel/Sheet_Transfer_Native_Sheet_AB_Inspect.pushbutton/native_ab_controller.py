# -*- coding: utf-8 -*-
import os
import json
import tempfile
import hashlib
import native_ab_loader as loader
import native_ab_analysis as analysis
import native_ab_handoff as handoff

ROOT = os.path.dirname(os.path.abspath(__file__))


def digest(path):
    with open(path, 'rb') as f: return hashlib.sha256(f.read()).hexdigest()


class Workflow(object):
    def __init__(self):
        self.session = None
        self.a_path = None
        self.a_hash = None
        self.helper_set = None
        self.blocked = False
        self.loaded_hashes = None

    def helpers(self):
        for module in (loader, analysis, handoff):
            if os.path.normcase(os.path.realpath(os.path.dirname(module.__file__))) != os.path.normcase(os.path.realpath(ROOT)):
                raise ValueError('A/B module cache path mismatch')
        current = dict((n,digest(os.path.join(ROOT,n))) for n in sorted(os.listdir(ROOT)) if n.endswith('.py') or n=='dependencies.json')
        if self.loaded_hashes is not None and current != self.loaded_hashes:
            raise ValueError('A/B code changed during session; restart the experiment')
        if self.helper_set is None:
            self.helper_set = loader.load(ROOT)
            self.loaded_hashes = current
        return self.helper_set

    def validate_selection(self, doc, sheet, phase):
        if self.blocked: raise ValueError('Previous capture error: reload pyRevit and start a new blank-sheet experiment')
        if not sheet.IsValidObject or not sheet.Document.Equals(doc):
            raise ValueError('Selected sheet does not belong to the selected live project')
        if phase == 'B_AFTER_VIEWPORT':
            if self.session is None or self.session.a is None or self.session.finished:
                raise ValueError('No complete live Snapshot A. Reload/restart cannot resume B; start a new experiment')
            old = self.session.doc
            if (not old.IsValidObject or not old.Equals(doc) or not doc.Equals(old)
                    or sheet.UniqueId != self.session.sheet_uid
                    or str(sheet.Id.Value) != self.session.a['sheet']['id']):
                raise ValueError('Snapshot B requires the same live native document and exact sheet as A')
            if digest(self.a_path) != self.a_hash:
                raise ValueError('Snapshot A report changed or became unavailable')
        elif phase != 'A_AFTER_SHEET': raise ValueError('Unknown capture phase')
        elif self.session is not None and not self.session.finished:
            raise ValueError('A session already exists. Capture B or reload to start a new blank-sheet experiment')

    def capture(self, doc, sheet, phase, acknowledgement, baseline_path=None):
        if phase not in ('A_AFTER_SHEET', 'B_AFTER_VIEWPORT'):
            raise ValueError('Unknown capture phase')
        if acknowledgement != 'DISPOSABLE NATIVE SUPPORT EXPERIMENT':
            raise ValueError('Exact disposable-fixture acknowledgement required for every snapshot')
        snapshot, core, reader, reporting = self.helpers()
        binding = None
        if phase == 'B_AFTER_VIEWPORT':
            if not baseline_path: raise ValueError('Explicit Snapshot A report selection required')
            restored, binding = handoff.restore(baseline_path,doc,sheet,snapshot,reader,acknowledgement,self.loaded_hashes)
            self.session = restored
            self.a_path = binding['path']; self.a_hash = binding['sha256']
        self.validate_selection(doc, sheet, phase)
        from Autodesk.Revit import DB
        if phase == 'B_AFTER_VIEWPORT':
            ports = reader.collect(doc, __import__('time').time()+60, cls=DB.Viewport, owner=sheet.Id, cap=2)
            if not ports['complete'] or len(ports['items']) != 1:
                raise ValueError('B requires exactly one completely inspected viewport')
            view = doc.GetElement(ports['items'][0].ViewId)
            if (not isinstance(view, DB.ViewPlan) or view.IsTemplate or view.ViewType != DB.ViewType.FloorPlan
                    or not view.Document.Equals(doc)):
                raise ValueError('B requires a selected-project non-template floor plan')
        if phase == 'B_AFTER_VIEWPORT':
            handoff.consume(binding['token'])
        if phase == 'A_AFTER_SHEET':
            self.session = snapshot.Session(doc, sheet, acknowledgement)
        base = os.environ.get('LOCALAPPDATA')
        if not base: raise ValueError('Persistent LOCALAPPDATA unavailable')
        base = os.path.join(base,'PLEGTVOS','SheetTransfer','experiments','NATIVE_SHEET_AB')
        if not os.path.isdir(base): os.makedirs(base)
        directory = tempfile.mkdtemp(prefix=phase + '-', dir=base)
        try:
            context = {'button_path':ROOT, 'phase':phase,
                       'hashes':dict((n,digest(os.path.join(ROOT,n))) for n in sorted(os.listdir(ROOT)) if n.endswith('.py') or n=='dependencies.json'),
                       'identity_check':'LIVE_NATIVE_DOCUMENT_AND_SHEET', 'saved_to_disk':False, 'baseline_binding':binding}
            reporting.write_new(os.path.join(directory,'context.json'),reporting.encode(context))
            report = self.session.capture(phase, directory)
            if not report['complete']:
                self.blocked = True
            elif phase == 'A_AFTER_SHEET':
                self.a_path = os.path.join(directory,'report.json'); self.a_hash = digest(self.a_path)
                handoff.publish(self.a_path,report,doc,reader,reporting,self.loaded_hashes)
            else:
                comparison = analysis.analyse(self.session.a, report, snapshot.compare_snapshots)
                data = reporting.encode(comparison)
                reporting.write_new(os.path.join(directory,'comparison.json'), data)
                reporting.write_new(os.path.join(directory,'comparison.txt'), data)
            return report, directory
        except Exception as exc:
            self.blocked = True
            error = {'status':'INCOMPLETE','phase':phase,'transaction_started':False,
                     'error':core.failure(exc),'directory':directory,'transfer_authorized':False}
            try: reporting.write_new(os.path.join(directory,'error.json'),reporting.encode(error))
            except Exception: pass # Original exception including evidence path must still reach UI.
            raise RuntimeError('Capture/report failed; preserve evidence at ' + directory + ': ' + core.text(exc))

WORKFLOW = Workflow()
