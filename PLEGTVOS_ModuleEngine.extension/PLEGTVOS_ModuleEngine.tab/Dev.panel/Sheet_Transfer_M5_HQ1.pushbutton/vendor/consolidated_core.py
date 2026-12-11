# -*- coding: utf-8 -*-
"""OVT MVP lifecycle adapted from reviewed M3.0/F1 structure. Explicit retention candidate; no source mutations."""
import traceback

MODES = ('NORMAL', 'DURING_CREATE', 'AFTER_CREATE', 'AFTER_COMMIT')


def validate_destination(state, same_source, acknowledged):
    if same_source or acknowledged is not True:
        raise ValueError('Distinct explicitly acknowledged disposable destination required')
    for field in ('valid', 'saved_local', 'project'):
        if state.get(field) is not True:
            raise ValueError('Unsupported destination: ' + field)
    for field in ('read_only', 'linked', 'modifiable', 'workshared', 'cloud', 'modified'):
        if state.get(field) is not False:
            raise ValueError('Destination must be false for: ' + field)


def execute(host, confirmed, mode='NORMAL'):
    report = {'version': 'PLEGTVOS_SHEET_TRANSFER_OVT_CONSOLIDATED/1', 'status': 'FAIL',
              'copy_status':'COPY_NOT_ATTEMPTED', 'copy_mapping_status':'COPY_MAPPING_NOT_ATTEMPTED',
              'fallback_status':'FALLBACK_NOT_ATTEMPTED',
              'retained':False, 'retention_authorized':False, 'assimilation_attempted':False, 'saved_to_disk':False,
              'mode': mode, 'lifecycle': [], 'errors': [], 'created': None,
              'transaction_started': False, 'rollback': 'NOT_REQUIRED',
              'rollback_verified': False, 'verification_scope':
              'bounded scope geometry/assignment/project-frame and relevant view/sheet/viewport/type/level inventories, selected source content identities and properties, returned copy IDs and created identities; unrelated model content, Undo and external effects NOT_VERIFIED'}
    group = None
    transaction = None
    group_attempted = False
    cleanup_ok = True
    experiment_ok = False
    assimilated = False
    assimilation_failed = False
    cancelled = False

    def error(stage):
        report['errors'].append({'stage': stage, 'traceback': traceback.format_exc()})

    def record(label, value):
        report['lifecycle'].append({'operation': label, 'status': value})
        return value

    def checked_start(obj, label):
        result = record(label + '.Start', obj.Start())
        actual = record(label + '.GetStatus', obj.GetStatus())
        if result != 'Started' or actual != 'Started':
            raise RuntimeError(label + ' did not start')

    try:
        if not confirmed:
            report['status'] = 'CANCELLED'
            report['transaction_started'] = False
            report['rollback'] = 'NOT_REQUIRED'
            report['reason'] = 'CANCELLED_BEFORE_TRANSACTION'
            return report
        if mode not in MODES:
            raise ValueError('Unknown fault mode')
        report['context'] = host.validate()
        report['before'] = host.snapshot()
        host.preflight_report(report)
        group = host.group()
        group_attempted = True
        report['rollback'] = 'REQUIRED'
        checked_start(group, 'group')
        transaction = host.transaction()
        report['transaction_start_attempted'] = True
        report['transaction_started'] = None  # Unknown until native status is confirmed.
        checked_start(transaction, 'transaction')
        report['transaction_started'] = True
        host.configure_failures(transaction)
        # Adapter records a created identity immediately, even if later inspection fails.
        host.create(report, mode == 'DURING_CREATE')
        host.verify_created(report)
        if mode == 'AFTER_CREATE':
            raise RuntimeError('INJECTED_AFTER_CREATE_BEFORE_COMMIT')
        result = record('transaction.Commit', transaction.Commit())
        actual = record('transaction.GetStatus', transaction.GetStatus())
        if result != 'Committed' or actual != 'Committed':
            raise RuntimeError('Inner commit not confirmed')
        host.verify_created(report)
        if mode == 'AFTER_COMMIT':
            raise RuntimeError('INJECTED_AFTER_COMMIT_BEFORE_GROUP_ROLLBACK')
        if host.failures:
            raise RuntimeError('Native failure evidence prevents experiment PASS')
        if (report.get('batch_complete') is not True or
                report.get('copy_status') != 'COPY_ACCEPTED' or
                report.get('copy_mapping_status') != 'COPY_MAPPING_VERIFIED' or
                report.get('fallback_status') != 'FALLBACK_NOT_ATTEMPTED' or
                report.get('view_route') != 'COPIED_PRIMARY_AND_RECREATED_DEPENDENT' or
                report.get('dependent_relationship_verified') is not True or
                report.get('scope_verified') is not True or
                report.get('relationship_and_position_verified') is not True or
                getattr(host, 'cleanup_uncertain', False)):
            raise ValueError('Retention requires verified copy-only route and certain cleanup')
        host.verify_retention(report)
        report['retention_authorized'] = host.confirm_retention(report) is True
        if not report['retention_authorized']:
            cancelled = True
            report['reason'] = 'CANCELLED_RETENTION_CONFIRMATION'
            raise ValueError('Retention declined; roll back')
        # Revalidate after modal confirmation and persist evidence before the irreversible boundary.
        host.verify_retention(report)
        host.retention_report(report)
        if host.failures or getattr(host, 'cleanup_uncertain', False):
            raise ValueError('Uncertainty prohibits retention')
        if transaction.GetStatus() != 'Committed' or group.GetStatus() != 'Started':
            raise RuntimeError('Retention transaction boundary not confirmed')
        report['assimilation_attempted'] = True
        report['retained'] = False  # No verified retention; CRITICAL can still mean unknown native state.
        try:
            result = record('group.Assimilate', group.Assimilate())
            actual = record('group.after_assimilate.GetStatus', group.GetStatus())
            if result != 'Committed' or actual != 'Committed':
                raise RuntimeError('Assimilation not confirmed')
        except Exception:
            assimilation_failed = True
            raise  # Preserve the native exception and existing experiment traceback.
        assimilated = True
        report['retained'] = True
        report['saved_to_disk'] = False
        host.verify_retention(report)
        if host.failures or getattr(host, 'cleanup_uncertain', False):
            raise RuntimeError('Post-assimilation uncertainty; intervention required')
        experiment_ok = True
    except Exception:
        error('experiment')
    finally:
        # Query real status even if Start raised after changing native state.
        if transaction is not None:
            try:
                status = record('transaction.cleanup.GetStatus', transaction.GetStatus())
                if status in ('Started', 'Pending'):
                    result = record('transaction.RollBack', transaction.RollBack())
                    status = record('transaction.after_rollback.GetStatus', transaction.GetStatus())
                    if result != 'RolledBack' or status != 'RolledBack':
                        cleanup_ok = False
                elif status not in ('Uninitialized', 'Committed', 'RolledBack'):
                    cleanup_ok = False
            except Exception:
                cleanup_ok = False
                error('transaction_cleanup')
        if group is not None:
            try:
                status = record('group.cleanup.GetStatus', group.GetStatus())
                if status in ('Started', 'Pending'):
                    result = record('group.RollBack', group.RollBack())
                    status = record('group.after_rollback.GetStatus', group.GetStatus())
                    if result != 'RolledBack' or status != 'RolledBack':
                        cleanup_ok = False
                elif status == 'Committed' and assimilated:
                    pass
                elif status != 'RolledBack':
                    cleanup_ok = False
            except Exception:
                cleanup_ok = False
                error('group_cleanup')
        # Never Dispose unresolved native transactions: retain for explicit intervention.
        if cleanup_ok:
            for obj in (transaction, group):
                if obj is not None:
                    try:
                        obj.Dispose()
                    except Exception:
                        cleanup_ok = False
                        error('dispose')
        if not cleanup_ok:
            host.hold_unresolved(transaction, group)

    if assimilated:
        report['status'] = 'RETAINED' if cleanup_ok and experiment_ok else 'CRITICAL'
        report['rollback'] = 'NOT_PERFORMED_RETAINED'
        report['rollback_verified'] = None
    elif group_attempted:
        report['status'] = 'CRITICAL'
        if cleanup_ok:
            try:
                report['after'] = host.snapshot()
                report['created_absent'] = host.created_absent(report)
                report['inventories_equal'] = report['before'] == report['after']
                report['rollback_verified'] = report['created_absent'] and report['inventories_equal']
                if report['rollback_verified']:
                    report['retained'] = False
                    report['status'] = 'CANCELLED' if cancelled else 'FAIL'
            except Exception:
                error('post_rollback_verification')
    report['assimilation_failed'] = assimilation_failed
    if assimilation_failed:
        report['status'] = 'CRITICAL'
    if report['status'] == 'CRITICAL':
        host.hold_unresolved(transaction, group)
        report['instruction'] = 'CRITICAL: DO NOT SAVE the disposable destination. Stop testing and request intervention.'
    if group_attempted and not assimilated:
        report['rollback'] = 'VERIFIED_WITHIN_SCOPE' if report['rollback_verified'] else 'UNVERIFIED'
    if getattr(host, 'cleanup_uncertain', False):
        report['status'] = 'CRITICAL'
        report['rollback_verified'] = False
        report['rollback'] = 'UNVERIFIED'
        host.hold_unresolved(transaction, group)
    report['failures'] = host.failures
    return report


class CopyRejected(Exception):
    """Identified native rejection; retention never permits recreation fallback."""
    pass


def copy_or_recreate(host, report):
    checkpoint = host.copy_checkpoint()
    attempt = host.copy_transaction()
    closed = False
    def checked(operation, expected):
        try:
            result = getattr(attempt, operation)()
        except Exception:
            if operation == 'RollBack': host.cleanup_uncertain = True
            raise
        status = attempt.GetStatus()
        report.setdefault('copy_lifecycle', []).append({'operation': operation, 'status': status, 'result': result})
        if result != expected or status != expected:
            if operation == 'RollBack': host.cleanup_uncertain = True
            raise RuntimeError('Copy attempt ' + operation + ' not confirmed')
    try:
        checked('Start', 'Started')
        try:
            result = host.copy_plan(report)
        except CopyRejected:
            checked('RollBack', 'RolledBack'); closed = True
            if host.copy_checkpoint() != checkpoint:
                host.cleanup_uncertain = True
                raise RuntimeError('Copy rejection rollback checkpoint mismatch; fallback prohibited')
            report['copy_attempt_rollback'] = 'VERIFIED_WITHIN_SCOPE'
            raise CopyRejected('Retention requires native COPY_ACCEPTED; fallback disabled')
        checked('Commit', 'Committed'); closed = True
        return result
    finally:
        if not closed:
            try:
                status = attempt.GetStatus()
                if status == 'Started': checked('RollBack', 'RolledBack')
                elif status not in ('Uninitialized', 'RolledBack'):
                    raise RuntimeError('Unexpected copy-attempt state')
            except Exception:
                host.cleanup_uncertain = True
                host.hold_unresolved(attempt, None)
        if not host.cleanup_uncertain:
            try: attempt.Dispose()
            except Exception:
                host.cleanup_uncertain = True
                host.hold_unresolved(attempt, None)
        if host.cleanup_uncertain:
            raise RuntimeError('Copy attempt cleanup uncertain; stop')
