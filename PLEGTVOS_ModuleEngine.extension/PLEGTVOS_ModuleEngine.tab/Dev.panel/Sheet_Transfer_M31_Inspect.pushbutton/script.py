# -*- coding: utf-8 -*-
__title__ = 'M3.1 Inspect\nREAD ONLY'
__doc__ = 'Read-only plan/sheet infrastructure relationships. No acceptance changes or transfer.'
import os
import sys
import time
import hashlib
from pyrevit import forms
from Autodesk.Revit import DB
import inspect31
import inspect31_revit
import inspect31_report
import inspect31_predicate
import revision_content


class Cancelled(Exception): pass


class Choice(forms.TemplateListItem):
    @property
    def name(self): return self.item[0]


def choose(items, title):
    selected = forms.SelectFromList.show([Choice(item) for item in items], title=title,
                                          multiselect=False, button_name='Inspect explicitly')
    if selected is None: raise Cancelled()
    return selected[1]


def progress(message):
    try:
        print(message)
        if hasattr(sys.stdout, 'flush'): sys.stdout.flush()
    except Exception: pass  # Console is secondary; persisted API evidence is authoritative.


def main():
    directory = None
    report = {'version': 'PLEGTVOS_M31_RELATIONSHIPS/1', 'status': 'INCOMPLETE', 'complete': False,
              'transaction_started': False, 'cleanup_verified': False, 'acceptance_changed': False}
    try:
        root = os.path.normcase(os.path.realpath(os.path.dirname(__file__)))
        for module in (inspect31, inspect31_revit, inspect31_report, inspect31_predicate, revision_content):
            if os.path.normcase(os.path.realpath(os.path.dirname(module.__file__))) != root:
                raise RuntimeError('Diagnostic helper loaded from unexpected location; restart/reload pyRevit')
        directory = inspect31_report.reserve()
        docs = inspect31.bounded(lambda: __revit__.Application.Documents.ForwardIterator(),
                                 lambda d: d, 100, time.time() + 60)
        if not docs['complete']: raise ValueError('Open document enumeration incomplete')
        choices = []
        for doc in docs['items']:
            if doc.IsValidObject and not doc.IsFamilyDocument and not doc.IsLinked:
                choices.append((u'{0} | {1}'.format(doc.Title, doc.PathName), doc))
        source = choose(sorted(choices, key=lambda r: r[0]), 'M31 read-only: select SOURCE project')
        plans = inspect31_revit.collect(source, time.time() + 60, cls=DB.ViewPlan, cap=inspect31.LIMITS['plans'])
        if not plans['complete']: raise ValueError('Floor-plan selection inventory incomplete')
        choices = []
        for view in plans['items']:
            if not view.IsTemplate and view.ViewType == DB.ViewType.FloorPlan:
                choices.append((u'{0} | {1}'.format(DB.Element.Name.__get__(view), view.Id.Value), view))
        plan = choose(sorted(choices, key=lambda r: r[0]), 'M31 read-only: select SOURCE floor plan')
        report = inspect31_revit.inspect(source, plan, progress)
        progress('Collecting bounded revision content; semantic equivalence remains unverified')
        report['revision_content'] = revision_content.collect(source, report, DB)
    except Cancelled:
        report = inspect31.cancelled()
    except Exception as exc:
        report['status'] = 'INCOMPLETE'; report['complete'] = False
        report['command_error'] = inspect31.failure(exc)
    finally:
        try:
            report['runtime'] = {'engine': sys.version, 'revit_version': inspect31.text(__revit__.Application.VersionNumber),
                                 'revit_build': inspect31.text(__revit__.Application.VersionBuild),
                                 'button_path': os.path.dirname(__file__)}
            report['source_hashes'] = {}
            for filename in ('script.py', 'inspect31.py', 'inspect31_revit.py', 'inspect31_report.py', 'inspect31_predicate.py', 'revision_content.py'):
                with open(os.path.join(os.path.dirname(__file__), filename), 'rb') as stream:
                    report['source_hashes'][filename] = hashlib.sha256(stream.read()).hexdigest()
            if directory is None: raise RuntimeError('Report directory not reserved')
            path = inspect31_report.persist(directory, report)
            forms.alert(u'M31 relationship result: {0}\nRevision reads: {2}\nPresentation equivalence: NOT_VERIFIED\nReport: {1}\nFixture acceptance unchanged.'.format(report['status'], path, report.get('revision_content', {}).get('status', 'NOT_INSPECTED')), title='M31 inspection')
        except Exception as exc:
            forms.alert(u'M31 REPORT FAILURE: {0}\nDirectory: {1}\nPartial files may exist; no complete report claimed.'.format(inspect31.failure(exc), directory), title='M31 reporting failure')


if __name__ == '__main__': main()
