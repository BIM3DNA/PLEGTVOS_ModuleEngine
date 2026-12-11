# -*- coding: utf-8 -*-
__persistentengine__ = True
__title__ = 'OVT Sheet Retain\nDISPOSABLE ONLY'
__doc__ = 'Copy one plan/sheet/viewport. Separate confirmation required to retain in disposable destination. Never saves.'
import os
import sys
import traceback
from Autodesk.Revit import DB
from pyrevit import forms
import retain_core
import retain_contract
import retain_revit
import retain_reporting


class Cancelled(Exception): pass
class Choice(forms.TemplateListItem):
    @property
    def name(self):return self.item[0]


def choose(items,title):
    selected=forms.SelectFromList.show([Choice(x) for x in items],title=title,multiselect=False,button_name='Select explicitly')
    if selected is None:raise Cancelled()
    return selected[1]


def choose_element(values,title):
    return choose(sorted([(u'{0} | {1}'.format(retain_revit.name(e),e.Id.Value),e) for e in values],key=lambda r:r[0]),title)


def main():
    directory=None;host=None;execution_entered=False
    report={'copy_status':'COPY_NOT_ATTEMPTED','copy_mapping_status':'COPY_MAPPING_NOT_ATTEMPTED',
            'fallback_status':'FALLBACK_NOT_ATTEMPTED','version':'PLEGTVOS_SHEET_TRANSFER_OVT_RETAIN/1','status':'FAIL','lifecycle':[],
            'errors':[],'created':None,'transaction_started':False,'rollback':'NOT_REQUIRED','rollback_verified':False}
    try:
        root=os.path.normcase(os.path.realpath(os.path.dirname(__file__)))
        for module in (retain_core,retain_contract,retain_revit,retain_reporting):
            if os.path.normcase(os.path.realpath(os.path.dirname(module.__file__)))!=root:
                raise RuntimeError('OVT MVP helper loaded from unexpected folder')
        if retain_revit._UNRESOLVED:
            report['status']='CRITICAL';raise RuntimeError('Prior uncertain cleanup; operator intervention required')
        directory=retain_reporting.reserve_directory()
        docs=[];it=__revit__.Application.Documents.ForwardIterator();it.Reset()
        try:
            count=0
            while it.MoveNext():
                count+=1
                if count>100:raise ValueError('Open document limit exceeded')
                doc=it.Current
                if doc.IsValidObject and not doc.IsFamilyDocument and not doc.IsLinked:
                    docs.append((u'{0} | {1}'.format(doc.Title,doc.PathName),doc))
        finally:
            if hasattr(it,'Dispose'):it.Dispose()
        source=choose(docs,'OVT MVP: SOURCE project (read only)')
        destination=choose([r for r in docs if not retain_revit.same_document(source,r[1])],'OVT MVP: DISPOSABLE DESTINATION')
        retain_core.validate_destination(retain_revit.document_state(destination),retain_revit.same_document(source,destination),True)
        acknowledgement=forms.ask_for_string(default='',title='Disposable destination required',
            prompt=u'Source: {0}\nDestination: {1}\nIndependently verify the destination is disposable. Type DISPOSABLE DESTINATION.'.format(source.PathName,destination.PathName))
        if acknowledgement!='DISPOSABLE DESTINATION':raise Cancelled()
        plans=retain_revit.collect(source,cls=DB.ViewPlan,cap=2000)
        view=choose_element([v for v in plans if not v.IsTemplate and v.ViewType==DB.ViewType.FloorPlan and v.GetPrimaryViewId()==DB.ElementId.InvalidElementId],'OVT MVP: one primary floor plan')
        typ=choose_element([t for t in retain_revit.collect(destination,cls=DB.ViewFamilyType,cap=1000) if t.ViewFamily==DB.ViewFamily.FloorPlan],'Destination FloorPlan TYPE (eligibility check only)')
        level=choose_element(retain_revit.collect(destination,cls=DB.Level,cap=1000),'Destination LEVEL (eligibility check only)')
        symbol=choose_element(retain_revit.collect(destination,cls=DB.FamilySymbol,category=DB.BuiltInCategory.OST_TitleBlocks,cap=1000),'Destination title-block TYPE')
        host=retain_revit.Host(source,destination,view,typ,level,symbol,True,directory)
        context=host.prepare();report['context']=context
        def confirm_retention(report):
            return forms.alert(u'RETAIN in disposable destination: {0}\nPlan: {1}\nSheet: {2}\n'
                u'Copy and supported relationships verified. Detailed fidelity, model geometry and Undo invariance '
                u'NOT verified. YES keeps changes in memory; does NOT save the RVT. NO rolls back. Retain?'.format(
                    destination.PathName,context['properties']['name'],context['sheet_number']),
                title='Separate RETENTION authorization',yes=True,no=True,ok=False,warn_icon=True)
        host.confirm_retention=confirm_retention
        confirmed=forms.alert(u'SOURCE: {0}\nDISPOSABLE DESTINATION: {1}\n'
            u'Copy one primary plan and create sheet/viewport. No recreation fallback. '
            u'A SECOND confirmation after verification is required to retain; otherwise rollback. '
            u'No automatic save or synchronization. Begin?'.format(source.PathName,destination.PathName),
            title='OVT retention candidate - begin experiment',yes=True,no=True,ok=False,warn_icon=True)
        if confirmed is not True:retain_reporting.final_confirmation_cancelled(report)
        else:
            execution_entered=True
            report=retain_core.execute(host,True,'NORMAL')
    except Cancelled:
        report.update(status='CANCELLED',reason='CANCELLED_BEFORE_TRANSACTION',rollback_verified=None)
    except Exception:
        if execution_entered:
            report['status']='CRITICAL';report['rollback']='UNVERIFIED';host.hold_unresolved(None,None)
        report['errors'].append({'stage':'selection_or_execution','traceback':traceback.format_exc()})
    finally:
        try:
            if directory is None:raise RuntimeError('Evidence directory unavailable')
            retain_reporting.write(directory,report,'final')
            forms.alert(retain_reporting.summary(report)+u'\nReport: '+retain_reporting.text_type(directory),title='OVT MVP result')
        except Exception:
            if host is not None:host.hold_unresolved(None,None)
            forms.alert(u'CRITICAL: OVT MVP report failed. Stop; do not save the disposable destination. Evidence: '+retain_reporting.text_type(directory),title='OVT MVP reporting failure')


if __name__=='__main__':main()
