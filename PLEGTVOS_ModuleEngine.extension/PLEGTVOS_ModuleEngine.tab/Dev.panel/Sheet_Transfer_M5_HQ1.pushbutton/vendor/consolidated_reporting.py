# -*- coding: utf-8 -*-
import json
import os
import tempfile
try:
    text_type = unicode
except NameError:
    text_type = str


def encoded(report):
    value = json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
    pieces = []
    for char in value:
        number = ord(char)
        if number < 128:
            pieces.append(char)
        elif number <= 65535:
            pieces.append('\\u%04x' % number)
        else:
            number -= 65536
            pieces.append('\\u%04x\\u%04x' % (55296 + (number >> 10), 56320 + (number & 1023)))
    result = ''.join(pieces).encode('ascii')
    if len(result) > 8 * 1024 * 1024:
        raise ValueError('OVT_CONSOLIDATED report exceeds 8 MiB; no complete report published')
    return result


def reserve_directory():
    base = os.environ.get('LOCALAPPDATA')
    if not base:
        raise ValueError('Persistent LOCALAPPDATA unavailable')
    root = os.path.join(base, 'PLEGTVOS', 'SheetTransfer', 'experiments', 'OVT_CONSOLIDATED')
    if not os.path.isdir(root):
        os.makedirs(root)
    return tempfile.mkdtemp(prefix='run-', dir=root)


def write(directory, report, phase):
    data = encoded(report)
    path = os.path.join(directory, phase + '.json')
    if os.path.exists(path):
        raise ValueError('Refusing to overwrite experiment evidence')
    with open(path, 'wb') as stream:
        stream.write(data)
    with open(path, 'rb') as stream:
        if stream.read() != data:
            raise IOError('Report read-back mismatch')
    with open(os.path.join(directory, phase + '.txt'), 'wb') as stream:
        stream.write(('OVT_CONSOLIDATED status: ' + report.get('status', 'UNKNOWN') + '\n').encode('ascii') + data)
    return path


def final_confirmation_cancelled(report):
    """Report only a clean final-confirmation decline; never mask execution errors."""
    if (report.get('lifecycle') != [] or report.get('errors') != []
            or report.get('created') is not None or report.get('failures')
            or report.get('status') == 'CRITICAL'):
        raise ValueError('Cannot classify execution or errors as cancellation')
    report.update({'version': 'PLEGTVOS_SHEET_TRANSFER_OVT_CONSOLIDATED/1', 'status': 'CANCELLED',
                   'reason': 'CANCELLED_FINAL_CONFIRMATION', 'transaction_started': False,
                   'rollback': 'NOT_REQUIRED', 'rollback_verified': None})


def summary(report):
    if report.get('status') == 'RETAINED':
        return 'Status: RETAINED IN MEMORY - NOT SAVED\nRollback: NOT PERFORMED\nVerification: declared scope only'
    if report.get('status') == 'CANCELLED':
        return ('Status: CANCELLED\nReason: ' + report['reason'] +
                '\nTransaction started: ' + str(report.get('transaction_started')) +
                '\nRollback: ' + report.get('rollback','UNKNOWN'))
    if (report.get('transaction_started') is False and report.get('lifecycle') == []
            and report.get('created') is None and report.get('rollback') == 'NOT_REQUIRED'
            and report.get('status') != 'CRITICAL'):
        message = 'Status: ' + report['status'] + '\nTransaction started: false\nROLLBACK: NOT REQUIRED'
        if report.get('errors'):
            message += '\nReason: ' + text_type(report['errors'][-1].get('traceback','UNAVAILABLE'))[-1200:]
        return message
    message = ('Copy: ' + report.get('copy_status','COPY_NOT_ATTEMPTED') +
               '\nCopy mapping: ' + report.get('copy_mapping_status','COPY_MAPPING_NOT_ATTEMPTED') +
               '\nFallback: ' + report.get('fallback_status','FALLBACK_NOT_ATTEMPTED') +
               '\nRoute: ' + report.get('view_route','NOT_ESTABLISHED')) + '\nStatus: ' + report['status'] + '\nRollback verified: ' + str(report.get('rollback_verified', False))
    message += '\nRetained: ' + str(report.get('retained',False)) + '\nSaved to disk: false'
    if report['status'] == 'CRITICAL':
        message += '\nDO NOT SAVE the disposable destination. Stop and request intervention.'
    return message
