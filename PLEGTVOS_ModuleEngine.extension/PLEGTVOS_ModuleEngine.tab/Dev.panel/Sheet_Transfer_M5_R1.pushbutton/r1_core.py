# -*- coding: utf-8 -*-
"""R1 reporting adapter over the unchanged reviewed M30 rollback coordinator."""
import traceback


def run(host, rollback_engine, mode='NORMAL'):
    # Operator confirmation occurs in host.preflight_report AFTER both snapshots.
    try:
        report = rollback_engine.execute(host, True, mode)
    except BaseException:
        # The inherited coordinator's finally already attempted cleanup. A nonstandard
        # interruption bypasses its postconditions; never report rollback as verified.
        report = getattr(host, 'report', None) or {'lifecycle': [], 'errors': []}
        report.update(status='CRITICAL', rollback_verified=False, rollback='UNVERIFIED')
        report['errors'].append({'stage':'interrupted_coordinator','traceback':traceback.format_exc()[-8000:]})
        host.hold_unresolved(None,None)
    report['engine_status'] = report['status']
    report.update(version='PLEGTVOS_M5_R1/1', retention_authorized=False,
                  bulk_execution_authorized=False, retained=False, saved_to_disk=False,
                  semantic_equivalence='NOT_VERIFIED', safe_omission='NOT_VERIFIED',
                  revision_presentation_equivalence='NOT_VERIFIED')
    if getattr(host, 'cancelled', False) and not report['lifecycle']:
        report['status'] = 'CANCELLED'
        report['reason'] = 'OPERATOR_DECLINED_BEFORE_TRANSACTION'
    elif report['status'] == 'CRITICAL':
        report['status'] = 'CLEANUP_NOT_VERIFIED'
        report['instruction'] = 'DO NOT SAVE. Stop and request intervention; cleanup is uncertain.'
    elif report['status'] == 'PASS':
        report['status'] = 'OBSERVED_R1_RECREATION_ROLLED_BACK'
    elif report.get('rollback_verified') is True:
        report['status'] = 'FAILED_WITH_VERIFIED_ROLLBACK'
    else:
        report['status'] = 'PREFLIGHT_OR_EXECUTION_FAILED'
    report['operator_confirmed'] = getattr(host, 'operator_confirmed', False)
    report['last_stage'] = getattr(host, 'stage', 'preflight')
    report['preflight_diagnostics'] = getattr(host, 'diagnostics', {})
    report.setdefault('revision_mapping', {'status': 'NOT_VERIFIED'})
    report.setdefault('revision_assignment', {'status': 'NOT_ATTEMPTED'})
    report.setdefault('native_automatic_membership_preserved', 'NOT_VERIFIED')
    return report

