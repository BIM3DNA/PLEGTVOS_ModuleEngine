# -*- coding: utf-8 -*-
__persistentengine__ = True
__title__ = 'Native Sheet A/B\nREAD ONLY'
__doc__ = 'Observe an existing disposable sheet before/after manual viewport placement. Never edits models.'
import os
import time
from pyrevit import forms
from Autodesk.Revit import DB
import native_ab_controller as controller

class Cancelled(Exception): pass
class Choice(forms.TemplateListItem):
    @property
    def name(self): return self.item[0]

def choose(rows, title):
    selected = forms.SelectFromList.show([Choice(r) for r in rows],title=title,multiselect=False,button_name='Inspect explicitly')
    if selected is None: raise Cancelled()
    return selected[1]

def choose_baseline():
    path=forms.pick_file(file_ext='json',init_dir=controller.handoff.root(),
        title='Explicitly select the complete Snapshot A report.json')
    if not path: raise Cancelled()
    return path


def error_text(exc):
    try:
        try: return unicode(exc)[:1000]
        except NameError: return str(exc)[:1000]
    except Exception: return type(exc).__name__

def main():
    try:
        root = os.path.normcase(os.path.realpath(os.path.dirname(__file__)))
        if os.path.normcase(os.path.realpath(controller.ROOT)) != root:
            raise ValueError('A/B controller loaded from unexpected folder')
        workflow = controller.WORKFLOW
        snapshot, core, reader, reporting = workflow.helpers()
        phase = choose([('Snapshot A - sheet/title block, no viewport','A_AFTER_SHEET'),
                        ('Snapshot B - same sheet after one floor-plan viewport','B_AFTER_VIEWPORT')], 'Native Sheet A/B - READ ONLY')
        if phase not in ('A_AFTER_SHEET', 'B_AFTER_VIEWPORT'):
            raise ValueError('Unknown capture phase')
        acknowledgement=forms.ask_for_string(default='',title='Disposable read-only experiment',
            prompt='Type DISPOSABLE NATIVE SUPPORT EXPERIMENT for this snapshot. No model edits will be made.')
        if acknowledgement is None: raise Cancelled()
        if acknowledgement != 'DISPOSABLE NATIVE SUPPORT EXPERIMENT':
            raise ValueError('Exact disposable-fixture acknowledgement required for every snapshot')
        docs = core.bounded(lambda:__revit__.Application.Documents.ForwardIterator(), lambda d:d, 100, time.time()+60)
        if not docs['complete']: raise ValueError('Open project inventory incomplete')
        choices=[]
        for doc in docs['items']:
            if doc.IsValidObject and not doc.IsFamilyDocument and not doc.IsLinked:
                choices.append((u'{0} | {1}'.format(doc.Title,doc.PathName),doc))
        doc=choose(sorted(choices,key=lambda r:r[0]),'Select the open DISPOSABLE project')
        sheets=reader.collect(doc,time.time()+60,cls=DB.ViewSheet,cap=2000)
        if not sheets['complete']: raise ValueError('Sheet selection inventory incomplete')
        choices=[(u'{0} | {1} | {2}'.format(sh.SheetNumber,DB.Element.Name.__get__(sh),sh.Id.Value),sh)
                 for sh in sheets['items'] if not sh.IsPlaceholder]
        sheet=choose(sorted(choices,key=lambda r:r[0]),'Select the existing experiment sheet')
        baseline_path=None
        if phase=='B_AFTER_VIEWPORT':
            baseline_path=choose_baseline()
        report,directory=workflow.capture(doc,sheet,phase,acknowledgement,baseline_path)
        forms.alert(u'{0}: {1}\nReports: {2}\nNo transfer permission. No model writes. Keep this native project open. B requires explicit selection of A report.json.'.format(
            phase,report['status'],directory),title='Native Sheet A/B READ ONLY')
    except Cancelled:
        forms.alert('Cancelled before capture. No model changes.',title='Native Sheet A/B')
    except Exception as exc:
        forms.alert(u'Inspection stopped. No model writes. Preserve any reported evidence.\n'+error_text(exc),title='Native Sheet A/B error')

if __name__=='__main__': main()
