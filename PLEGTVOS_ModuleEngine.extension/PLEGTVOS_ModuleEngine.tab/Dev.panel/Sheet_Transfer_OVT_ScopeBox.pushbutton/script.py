# -*- coding: utf-8 -*-
__persistentengine__ = True
__title__ = 'OVT ScopeBox\nDISPOSABLE ONLY'
__doc__ = 'Copy one primary, recreate one scoped dependent and their separate sheets. Separate confirmation required to retain in disposable destination. Never saves.'
import os
import sys
import traceback
from Autodesk.Revit import DB
from pyrevit import forms
import scb_core
import scb_contract
import scb_revit
import scb_reporting
import scb_host
import scb_geometry
import scb_scopes
import scb_type_inspection


class Cancelled(Exception): pass
class Choice(forms.TemplateListItem):
    @property
    def name(self):return self.item[0]


def choose(items,title):
    selected=forms.SelectFromList.show([Choice(x) for x in items],title=title,multiselect=False,button_name='Select explicitly')
    if selected is None:raise Cancelled()
    return selected[1]


def choose_element(values,title):
    return choose(sorted([(u'{0} | {1}'.format(scb_revit.name(e),e.Id.Value),e) for e in values],key=lambda r:r[0]),title)


def main():
    directory=None;host=None;execution_entered=False
    report={'copy_status':'COPY_NOT_ATTEMPTED','copy_mapping_status':'COPY_MAPPING_NOT_ATTEMPTED',
            'fallback_status':'FALLBACK_NOT_ATTEMPTED','version':'PLEGTVOS_SHEET_TRANSFER_OVT_SCOPEBOX/1','status':'FAIL','lifecycle':[],
            'errors':[],'created':None,'transaction_started':False,'rollback':'NOT_REQUIRED','rollback_verified':False}
    try:
        root=os.path.normcase(os.path.realpath(os.path.dirname(__file__)))
        for module in (scb_core,scb_contract,scb_revit,scb_reporting,scb_host,scb_geometry,scb_scopes,scb_type_inspection):
            if os.path.normcase(os.path.realpath(os.path.dirname(module.__file__)))!=root:
                raise RuntimeError('OVT ScopeBox helper loaded from unexpected folder')
        if scb_revit._UNRESOLVED:
            report['status']='CRITICAL';raise RuntimeError('Prior uncertain cleanup; operator intervention required')
        inspection=choose([('Read-only Floor Plan type comparison',True),('Existing ScopeBox transfer',False)],'ScopeBox operation')
        directory=scb_reporting.reserve_directory()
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
        source=choose(docs,'OVT ScopeBox: SOURCE project (read only)')
        destination=choose([r for r in docs if not scb_revit.same_document(source,r[1])],'OVT ScopeBox: DISPOSABLE DESTINATION')
        if inspection:
            plans=scb_revit.collect(source,cls=DB.ViewPlan,cap=2000)
            primary=choose_element([v for v in plans if not v.IsTemplate and v.ViewType==DB.ViewType.FloorPlan
                and v.GetPrimaryViewId()==DB.ElementId.InvalidElementId],'Read-only: source primary floor plan')
            typ=choose_element([t for t in scb_revit.collect(destination,cls=DB.ViewFamilyType,cap=1000)
                if t.ViewFamily==DB.ViewFamily.FloorPlan],'Read-only: destination Floor Plan type')
            report=scb_type_inspection.inspect(source,destination,primary,typ)
            report['code_hashes']=scb_revit.code_hashes()
            report['engine']=sys.version
            report['adapter_path']=__file__
            return  # finally writes evidence; transfer path cannot be reached.
        scb_core.validate_destination(scb_revit.document_state(destination),scb_revit.same_document(source,destination),True)
        acknowledgement=forms.ask_for_string(default='',title='Disposable destination required',
            prompt=u'Source: {0}\nDestination: {1}\nIndependently verify the destination is disposable. Type DISPOSABLE DESTINATION.'.format(source.PathName,destination.PathName))
        if acknowledgement!='DISPOSABLE DESTINATION':raise Cancelled()
        plans=scb_revit.collect(source,cls=DB.ViewPlan,cap=2000)
        choices=sorted([(u'{0} | {1}'.format(scb_revit.name(v),v.Id.Value),v) for v in plans
            if not v.IsTemplate and v.ViewType==DB.ViewType.FloorPlan and v.GetPrimaryViewId()==DB.ElementId.InvalidElementId],key=lambda r:r[0])
        picked=forms.SelectFromList.show([Choice(x) for x in choices],title='Select exactly one primary floor plan',multiselect=False,button_name='Select batch')
        if not picked:raise Cancelled()
        views=scb_revit.discover_pair(source,picked[1])
        typ=choose_element([t for t in scb_revit.collect(destination,cls=DB.ViewFamilyType,cap=1000) if t.ViewFamily==DB.ViewFamily.FloorPlan],'Destination FloorPlan TYPE (eligibility check only)')
        level=choose_element(scb_revit.collect(destination,cls=DB.Level,cap=1000),'Destination LEVEL (eligibility check only)')
        symbol=choose_element(scb_revit.collect(destination,cls=DB.FamilySymbol,category=DB.BuiltInCategory.OST_TitleBlocks,cap=1000),'Destination title-block TYPE')
        primary=scb_revit.Host(source,destination,views[0],typ,level,symbol,True,directory)
        child=scb_revit.Host(source,destination,views[1],typ,level,symbol,True,directory,parent=primary)
        host=scb_host.BatchHost([primary,child],directory)
        context=host.prepare();report['context']=context
        def confirm_retention(report):
            return forms.alert(u'RETAIN ENTIRE BATCH in disposable destination: {0}\nPlans: {1}\nSheets: {2}\n'
                u'Copy and supported relationships verified. Detailed fidelity, model geometry and Undo invariance '
                u'NOT verified. YES keeps changes in memory; does NOT save the RVT. NO rolls back. Retain?'.format(
                    destination.PathName,u', '.join(r['properties']['name'] for r in context['items']),u', '.join(r['sheet_number'] for r in context['items'])),
                title='Separate RETENTION authorization',yes=True,no=True,ok=False,warn_icon=True)
        host.confirm_retention=confirm_retention
        scope_plan=context['items'][1]['scope_plan']
        confirmed=forms.alert(u'Scope: {2} | {3} (matching geometry and frames required)\nSOURCE: {0}\nDISPOSABLE DESTINATION: {1}\n'
            u'Copy one primary and recreate its dependent and both separate sheets/viewports atomically. No recreation fallback. '
            u'A SECOND confirmation after verification is required to retain; otherwise rollback. '
            u'No automatic save or synchronization. Begin?'.format(source.PathName,destination.PathName,scope_plan['source']['name'],scope_plan['route']),
            title='OVT retention candidate - begin experiment',yes=True,no=True,ok=False,warn_icon=True)
        if confirmed is not True:scb_reporting.final_confirmation_cancelled(report)
        else:
            execution_entered=True
            report=scb_core.execute(host,True,'NORMAL')
    except Cancelled:
        report.update(status='CANCELLED',reason='CANCELLED_BEFORE_TRANSACTION',rollback_verified=None)
    except Exception:
        if execution_entered:
            report['status']='CRITICAL';report['rollback']='UNVERIFIED';host.hold_unresolved(None,None)
        report['errors'].append({'stage':'selection_or_execution','traceback':traceback.format_exc()})
    finally:
        try:
            if directory is None:raise RuntimeError('Evidence directory unavailable')
            scb_reporting.write(directory,report,'final')
            forms.alert(scb_reporting.summary(report)+u'\nReport: '+scb_reporting.text_type(directory),title='OVT ScopeBox result')
        except Exception:
            if host is not None:host.hold_unresolved(None,None)
            forms.alert(u'CRITICAL: OVT ScopeBox report failed. Stop; do not save the disposable destination. Evidence: '+scb_reporting.text_type(directory),title='OVT ScopeBox reporting failure')


if __name__=='__main__':main()
