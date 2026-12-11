"""Offline-testable N-sheet coordinator. Host owns all Revit access and verification."""
import traceback
from validation import validate
from reporting import serialize, counts


def execute(candidate, host):
    report={'schema':'PLEGTVOS_BULK_EXECUTION/1','plan_sha256':None,
        'status':'BLOCKED','selected_sheet_count':0,'eligible_sheets':[], 'blocked_sheets':[],
        'operations':[],'mappings':{},'errors':[],'lifecycle':[],
        'transaction_started':False,'inner_committed':False,'assimilation_attempted':False,
        'retained':False,'saved_to_disk':False,'rollback':'NOT_REQUIRED',
        'rollback_verified':False,'committed_created':[], 'durable_created':[],
        'verification_scope':'Plan relationships and bounded inventories; not full model invariance'}
    group=transaction=None; before=None; assimilation_failed=False; assimilated=False
    cancelled=False; failed=False; cleanup=True; mutation_attempted=False
    def error(stage):
        report['errors'].append({'stage':stage,'traceback':traceback.format_exc()[-16000:]})
    def checked(obj,method,expected,label):
        value=getattr(obj,method)()
        report['lifecycle'].append({'operation':label+'.'+method,'status':value})
        state=obj.GetStatus()
        report['lifecycle'].append({'operation':label+'.GetStatus','status':state})
        if value!=expected or state!=expected:raise RuntimeError('Unconfirmed '+label+'.'+method)
    try:
        report['plan_sha256']=candidate.sha256
        original=candidate.data
        report['selected_sheet_count']=len(original.get('selected_sheets',[]))
        report['blocked_sheets']=original.get('selected_sheets',[])
        report['collisions']=original.get('collisions',[])
        report['unresolved_content']=original.get('unsupported',[])
        report['preflight_blockers']=original.get('blockers',[])
        p,nodes,edges,reverse=validate(candidate)
        report['selected_sheet_count']=len(p['selected_sheets'])
        report['blocked_sheets']=list(p['selected_sheets'])
        # Independent live validation, never trust JSON eligibility or mapping flags alone.
        if host.preflight(candidate) is not True:raise ValueError('Live preflight not verified')
        before=host.snapshot()
        report['eligible_sheets']=list(p['selected_sheets']);report['blocked_sheets']=[]
        if host.confirm_begin(candidate) is not True:
            report['status']='CANCELLED';return report
        if host.preflight(candidate) is not True or host.snapshot()!=before:
            raise ValueError('Preconditions changed after BEGIN')
        group=host.group();mutation_attempted=True;report['rollback']='REQUIRED'
        checked(group,'Start','Started','group')
        transaction=host.transaction()
        checked(transaction,'Start','Started','transaction');report['transaction_started']=True
        host.configure_failures(transaction)
        order=p['graph']['order']
        phases=[('resolve',('level','view_family_type','titleblock_type')),
                ('primary',('view',)),('dependent',('view',)),('scope',('scope',)),
                ('scope_assignment',('view',)),('sheet',('sheet',)),
                ('titleblock',('titleblock',)),('viewport',('viewport',))]
        for phase,kinds in phases:
            for key in order:
                n=nodes[key]
                if n['kind'] not in kinds:continue
                if phase=='primary' and n.get('parent'):continue
                if phase=='dependent' and not n.get('parent'):continue
                if phase=='scope_assignment' and not n.get('scope'):continue
                operation={'phase':phase,'source':key,'state':'ATTEMPTED','attempted':True,'created':False}
                report['operations'].append(operation)
                # Host records identities into operation immediately after native return.
                try:result=host.apply(phase,n,report['mappings'],operation)
                except Exception:
                    operation['state']='FAILED'
                    raise
                if not isinstance(result,dict) or result.get('verified') is not True:
                    raise ValueError('Operation mapping not verified: '+key)
                if phase!='scope_assignment':
                    if result.get('document')!='destination' or not result.get('unique_id'):
                        raise ValueError('Destination identity unresolved: '+key)
                    if key in report['mappings']:raise ValueError('Repeated resource mapping')
                    if n['kind'] in ('view','sheet','viewport','titleblock','scope') and any(
                            r['unique_id']==result['unique_id'] for r in report['mappings'].values()):
                        raise ValueError('Ambiguous shared destination identity')
                    report['mappings'][key]=result
                operation.update(state='VERIFIED',result=result)
        if host.failures or host.verify(candidate,report) is not True:
            raise ValueError('Whole batch verification failed')
        serialize(report,1024*1024)
        checked(transaction,'Commit','Committed','transaction');report['inner_committed']=True
        report['committed_created']=[op.get('identity') for op in report['operations'] if op.get('created')]
        if host.failures or host.verify(candidate,report) is not True:
            raise ValueError('Post-commit verification failed')
        if host.confirm_retention(report) is not True:
            cancelled=True;raise ValueError('CANCELLED_RETENTION')
        if host.failures or host.verify(candidate,report) is not True:
            raise ValueError('Retention revalidation failed')
        if transaction.GetStatus()!='Committed' or group.GetStatus()!='Started':
            raise ValueError('Retention boundary uncertain')
        serialize(report,1024*1024)
        report['assimilation_attempted']=True
        try:checked(group,'Assimilate','Committed','group')
        except Exception:
            assimilation_failed=True;raise
        assimilated=True
        if host.verify(candidate,report) is not True or host.failures:
            raise ValueError('Post-assimilation verification failed')
        report.update(retained=True,status='RETAINED',durable_created=list(report['committed_created']),
                      retention_verified=True)
    except Exception:
        failed=True;error('execution' if mutation_attempted else 'preflight')
        report['status']='FAIL' if mutation_attempted else 'BLOCKED'
        report['failed_operation']=report['operations'][-1] if report['operations'] else None
    finally:
        for obj,label in ((transaction,'transaction'),(group,'group')):
            if obj is None:continue
            try:
                state=obj.GetStatus()
                report['lifecycle'].append({'operation':label+'.cleanup_status','status':state})
                if state in ('Started','Pending'):checked(obj,'RollBack','RolledBack',label)
                elif state not in ('Uninitialized','RolledBack','Committed'):cleanup=False
                if label=='group' and not assimilated and obj.GetStatus()!='RolledBack':cleanup=False
            except Exception:cleanup=False;error(label+'_cleanup')
        if mutation_attempted and not assimilated:
            try:
                evidence=host.verify_rollback(before,report)
                report['rollback_evidence']=evidence
                report['rollback_verified']=cleanup and not getattr(host,'cleanup_uncertain',False) and all(evidence.get(k) is True for k in
                    ('inventories_equal','created_absent','source_unchanged'))
                cleanup=cleanup and report['rollback_verified']
                report['rollback']='VERIFIED' if cleanup else 'UNCERTAIN'
            except Exception:cleanup=False;error('rollback_verification')
        if cleanup:
            for obj in (transaction,group):
                if obj is not None:
                    try:obj.Dispose()
                    except Exception:cleanup=False;error('dispose')
        if not cleanup:
            try:host.hold_unresolved(transaction,group)
            except Exception:error('hold_unresolved')
        if assimilation_failed or not cleanup or (assimilated and failed):
            report['status']='CRITICAL';report['retained']=False
            report['retention_outcome']='UNKNOWN_REQUIRES_INTERVENTION'
        elif cancelled:report['status']='CANCELLED'
        report['counts']=counts(report)
    return report
