# -*- coding: utf-8 -*-
__persistentengine__ = True
__title__ = 'OVT MultiPlan\nDISPOSABLE ONLY'
__doc__ = 'Copy 2 to 10 primary plans on separate sheets. Separate confirmation required to retain in disposable destination. Never saves.'
import os
import sys
import traceback
from Autodesk.Revit import DB
from pyrevit import forms
import batch_core
import batch_contract
import batch_revit
import batch_reporting
import batch_host


class Cancelled(Exception): pass
class Choice(forms.TemplateListItem):
    @property
    def name(self):return self.item[0]


def choose(items,title):
    selected=forms.SelectFromList.show([Choice(x) for x in items],title=title,multiselect=False,button_name='Select explicitly')
    if selected is None:raise Cancelled()
    return selected[1]


def choose_element(values,title):
    return choose(sorted([(u'{0} | {1}'.format(batch_revit.name(e),e.Id.Value),e) for e in values],key=lambda r:r[0]),title)


def main():
    directory=None;host=None;execution_entered=False
    report={'copy_status':'COPY_NOT_ATTEMPTED','copy_mapping_status':'COPY_MAPPING_NOT_ATTEMPTED',
            'fallback_status':'FALLBACK_NOT_ATTEMPTED','version':'PLEGTVOS_SHEET_TRANSFER_OVT_MULTIPLAN/1','status':'FAIL','lifecycle':[],
            'errors':[],'created':None,'transaction_started':False,'rollback':'NOT_REQUIRED','rollback_verified':False}
    try:
        root=os.path.normcase(os.path.realpath(os.path.dirname(__file__)))
        for module in (batch_core,batch_contract,batch_revit,batch_reporting,batch_host):
            if os.path.normcase(os.path.realpath(os.path.dirname(module.__file__)))!=root:
                raise RuntimeError('OVT MultiPlan helper loaded from unexpected folder')
        if batch_revit._UNRESOLVED:
            report['status']='CRITICAL';raise RuntimeError('Prior uncertain cleanup; operator intervention required')
        directory=batch_reporting.reserve_directory()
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
        source=choose(docs,'OVT MultiPlan: SOURCE project (read only)')
        destination=choose([r for r in docs if not batch_revit.same_document(source,r[1])],'OVT MultiPlan: DISPOSABLE DESTINATION')
        batch_core.validate_destination(batch_revit.document_state(destination),batch_revit.same_document(source,destination),True)
        acknowledgement=forms.ask_for_string(default='',title='Disposable destination required',
            prompt=u'Source: {0}\nDestination: {1}\nIndependently verify the destination is disposable. Type DISPOSABLE DESTINATION.'.format(source.PathName,destination.PathName))
        if acknowledgement!='DISPOSABLE DESTINATION':raise Cancelled()
        plans=batch_revit.collect(source,cls=DB.ViewPlan,cap=2000)
        choices=sorted([(u'{0} | {1}'.format(batch_revit.name(v),v.Id.Value),v) for v in plans
            if not v.IsTemplate and v.ViewType==DB.ViewType.FloorPlan and v.GetPrimaryViewId()==DB.ElementId.InvalidElementId],key=lambda r:r[0])
        picked=forms.SelectFromList.show([Choice(x) for x in choices],title='Select 2 to 10 primary floor plans',multiselect=True,button_name='Select batch')
        if not picked:raise Cancelled()
        views=[x[1] for x in picked]
        batch_contract.require_selection([batch_revit.text_type(v.UniqueId) for v in views])
        typ=choose_element([t for t in batch_revit.collect(destination,cls=DB.ViewFamilyType,cap=1000) if t.ViewFamily==DB.ViewFamily.FloorPlan],'Destination FloorPlan TYPE (eligibility check only)')
        level=choose_element(batch_revit.collect(destination,cls=DB.Level,cap=1000),'Destination LEVEL (eligibility check only)')
        symbol=choose_element(batch_revit.collect(destination,cls=DB.FamilySymbol,category=DB.BuiltInCategory.OST_TitleBlocks,cap=1000),'Destination title-block TYPE')
        host=batch_host.BatchHost([batch_revit.Host(source,destination,v,typ,level,symbol,True,directory) for v in views],directory)
        context=host.prepare();report['context']=context
        def confirm_retention(report):
            return forms.alert(u'RETAIN ENTIRE BATCH in disposable destination: {0}\nPlans: {1}\nSheets: {2}\n'
                u'Copy and supported relationships verified. Detailed fidelity, model geometry and Undo invariance '
                u'NOT verified. YES keeps changes in memory; does NOT save the RVT. NO rolls back. Retain?'.format(
                    destination.PathName,u', '.join(r['properties']['name'] for r in context['items']),u', '.join(r['sheet_number'] for r in context['items'])),
                title='Separate RETENTION authorization',yes=True,no=True,ok=False,warn_icon=True)
        host.confirm_retention=confirm_retention
        confirmed=forms.alert(u'SOURCE: {0}\nDISPOSABLE DESTINATION: {1}\n'
            u'Copy all selected primary plans and their separate sheets/viewports atomically. No recreation fallback. '
            u'A SECOND confirmation after verification is required to retain; otherwise rollback. '
            u'No automatic save or synchronization. Begin?'.format(source.PathName,destination.PathName),
            title='OVT retention candidate - begin experiment',yes=True,no=True,ok=False,warn_icon=True)
        if confirmed is not True:batch_reporting.final_confirmation_cancelled(report)
        else:
            execution_entered=True
            report=batch_core.execute(host,True,'NORMAL')
    except Cancelled:
        report.update(status='CANCELLED',reason='CANCELLED_BEFORE_TRANSACTION',rollback_verified=None)
    except Exception:
        if execution_entered:
            report['status']='CRITICAL';report['rollback']='UNVERIFIED';host.hold_unresolved(None,None)
        report['errors'].append({'stage':'selection_or_execution','traceback':traceback.format_exc()})
    finally:
        try:
            if directory is None:raise RuntimeError('Evidence directory unavailable')
            batch_reporting.write(directory,report,'final')
            forms.alert(batch_reporting.summary(report)+u'\nReport: '+batch_reporting.text_type(directory),title='OVT MultiPlan result')
        except Exception:
            if host is not None:host.hold_unresolved(None,None)
            forms.alert(u'CRITICAL: OVT MultiPlan report failed. Stop; do not save the disposable destination. Evidence: '+batch_reporting.text_type(directory),title='OVT MultiPlan reporting failure')


if __name__=='__main__':main()
