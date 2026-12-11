"""Thin evidence wrapper around execution.execute; no recreation or transactions."""
import traceback
import uuid
import execution
import hq1_contract as contract
import r1_reporting


def empty():
    return {'schema':'PLEGTVOS_M5_HQ1/1','status':'BLOCKED','mode':'NORMAL',
        'retained':False,'saved_to_disk':False,'retention_authorized':False,
        'bulk_execution_authorized':False,'revision_presentation_equivalence':'NOT_VERIFIED',
        'opaque_support_semantic_equivalence':'NOT_VERIFIED','safe_omission':'NOT_VERIFIED',
        'transaction_started':False,'rollback':'NOT_REQUIRED','rollback_verified':False,'errors':[]}


def run(host):
    report=empty()
    try:
        candidate=host.prepare(uuid.uuid4().hex)
        report['transfer_plan']=candidate.data;report['plan_sha256']=candidate.sha256
        report['fixture']=host.fixture;report['resource_observations']=host.resources
        report['independent_resource_evidence']=host.independence
        r1_reporting.encode(report)
        engine=execution.execute(candidate,host)
        report['engine']=engine;report['engine_status']=engine['status']
        report['status']=contract.result(engine,host.observation_completed)
        for key in ('transaction_started','rollback_verified','lifecycle','inner_committed','assimilation_attempted'):
            report[key]=engine.get(key)
        report['rollback']='VERIFIED_WITHIN_SCOPE' if engine.get('rollback_verified') else engine.get('rollback','NOT_REQUIRED')
    except Exception:
        report['errors'].append({'stage':'HQ1_prepare_or_wrapper','traceback':traceback.format_exc()[-16000:]})
        if host._group is not None:
            # execute owns cleanup. Wrapper never claims rollback on an unhandled exit.
            report['status']='CRITICAL';report['rollback']='CLEANUP_NOT_VERIFIED'
    finally:
        report['operator_confirmed']=host.operator_confirmed
        report['before']=host.hq1_before;report['after']=host.hq1_after
        report['observations']=host.observations
        report['identity_overlap']=getattr(host,'overlap',None)
        report['generated_identity_delta']=sorted(host.generated.values(),key=lambda r:r['unique_id'])
        report['identity_tracking_errors']=host.tracking_errors
        report['failures']=host.failures
        if report['status']=='CRITICAL':
            report['rollback']='CLEANUP_NOT_VERIFIED'
            report['instruction']='DO NOT SAVE THE DESTINATION. Stop; preserve reports and request operator intervention.'
        else:
            report['instruction']='Temporary observation only. No transfer, retention or bulk acceptance.'
    return report
