# -*- coding: utf-8 -*-
import os
import json
import tempfile
from inspect31 import LIMITS


def encode(report):
    data = json.dumps(report, ensure_ascii=True, sort_keys=True, indent=2, allow_nan=False).encode('ascii')
    if len(data) > LIMITS['report_bytes']: raise ValueError('Report exceeds 8 MiB; no complete report published')
    return data


def reserve():
    base = os.environ.get('LOCALAPPDATA')
    if not base: raise ValueError('LOCALAPPDATA unavailable')
    root = os.path.join(base, 'PLEGTVOS', 'SheetTransfer', 'experiments', 'M31')
    if not os.path.isdir(root): os.makedirs(root)
    return tempfile.mkdtemp(prefix='run-', dir=root)


def write_new(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 384)
    with os.fdopen(fd, 'wb') as stream: stream.write(data)
    with open(path, 'rb') as stream:
        if stream.read() != data: raise IOError('Report read-back mismatch')


def persist(directory, report):
    data = encode(report)
    lines = ['M31 READ-ONLY RELATIONSHIP OBSERVATIONS', 'Status: ' + report['status'],
             'No fixture acceptance changes. No cleanup or rollback verification.',
             'Dependency membership is not provenance. Detailed API errors and reads follow.', '']
    for row in report.get('elements', []):
        ident = row.get('identity', {}).get('value') or {}
        pred = row.get('predicate', {})
        lines.append('Element %s | %s | predicate %s' % (ident.get('id', 'UNKNOWN'), ident.get('class', 'UNKNOWN'), pred.get('status', 'UNKNOWN')))
    readable = ('\n'.join(lines) + '\n\n').encode('ascii') + data
    if len(readable) > LIMITS['report_bytes']: raise ValueError('Text output exceeds 8 MiB')
    write_new(os.path.join(directory, 'report.json'), data)
    write_new(os.path.join(directory, 'report.txt'), readable)
    return os.path.join(directory, 'report.json')
