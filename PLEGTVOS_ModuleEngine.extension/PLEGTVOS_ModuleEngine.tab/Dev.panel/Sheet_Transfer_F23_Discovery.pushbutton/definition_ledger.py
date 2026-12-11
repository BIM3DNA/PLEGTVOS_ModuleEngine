# -*- coding: utf-8 -*-
"""Offline F2.3 ledger prototype. No Revit imports and no cleanup authority."""
import json
import time
import sys
import traceback

ROW_CAP = 8192
ROW_BYTES = 4096
TOTAL_BYTES = 32 * 1024 * 1024
SECONDS = 60


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode('utf-8')


class Ledger(object):
    def __init__(self, document_token, role, classes, clock=None,
                 cap=ROW_CAP, byte_cap=TOTAL_BYTES, seconds=SECONDS):
        if not document_token or role not in ('SOURCE', 'DESTINATION') or not classes:
            raise ValueError('Explicit document identity, role and class scope required')
        self.token, self.role, self.classes = document_token, role, tuple(sorted(classes))
        self.clock = clock or time.time
        self.started = self.clock()
        self.cap, self.byte_cap, self.seconds = cap, byte_cap, seconds
        self.rows, self.ids, self.uids, self.exhausted = [], set(), set(), set()
        self.bytes, self.errors = 0, []
        self.error_details = []

    def fail(self, reason):
        if len(self.errors) < 16: self.errors.append(reason)

    def exception(self, stage, collection):
        kind, error, tb = sys.exc_info()
        try:
            message = ''.join(traceback.format_exception(kind, error, tb))[:4096]
        except Exception:
            message = 'UNPRINTABLE_EXCEPTION'
        if len(self.error_details) < 16:
            self.error_details.append({'stage':stage,'collection':collection,
                'exception_type':kind.__name__ if kind else 'UNKNOWN',
                'traceback':message,'processed':len(self.rows)})

    def consume(self, collection, iterator, reader):
        """Own/dispose this iterator; reader returns detached JSON values only."""
        if collection not in self.classes or collection in self.exhausted:
            self.fail('UNEXPECTED_OR_REPEATED_COLLECTION')
        try:
            iterator.Reset()
            while not self.errors:
                if self.clock() - self.started > self.seconds:
                    self.fail('TIME_BUDGET'); break
                more = iterator.MoveNext()
                if self.clock() - self.started > self.seconds:
                    self.fail('TIME_BUDGET'); break
                if not more:
                    self.exhausted.add(collection); break
                if len(self.rows) >= self.cap:
                    self.fail('ROW_LIMIT'); break
                row = reader(iterator.Current)
                # Serialize before retaining: no live API objects in the ledger.
                data = encoded(row)
                if len(data) > ROW_BYTES or self.bytes + len(data) > self.byte_cap:
                    self.fail('BYTE_LIMIT'); break
                row = json.loads(data.decode('utf-8'))
                if row['class'] != collection or not row['id'] or not row['uid']:
                    self.fail('INVALID_IDENTITY_OR_CLASS'); break
                if row['id'] in self.ids or row['uid'] in self.uids:
                    self.fail('DUPLICATE_IDENTITY'); break
                if row.get('properties_complete') is not True:
                    self.fail('UNSUPPORTED_OR_UNREAD_PROPERTY'); break
                self.rows.append(row); self.bytes += len(data)
                self.ids.add(row['id']); self.uids.add(row['uid'])
                if self.clock() - self.started > self.seconds:
                    self.fail('TIME_BUDGET'); break
        except Exception:
            self.exception('iterator_or_reader', collection)
            self.fail('ITERATOR_OR_READER_EXCEPTION')
        finally:
            try: iterator.Dispose()
            except Exception:
                self.exception('iterator_dispose', collection)
                self.fail('ITERATOR_DISPOSAL_EXCEPTION')

    def result(self, snapshot_stable=False):
        complete = not self.errors and self.exhausted == set(self.classes) and snapshot_stable is True
        return {'version': 'F23_LEDGER/1', 'document_token': self.token, 'role': self.role,
                'classes': list(self.classes), 'rows': sorted(self.rows, key=lambda r:(r['class'],r['uid'],r['id'])),
                'complete': complete, 'snapshot_stable': snapshot_stable,
                'exhausted': sorted(self.exhausted), 'errors': list(self.errors),
                'error_details': list(self.error_details),
                'processed': len(self.rows), 'encoded_bytes': self.bytes,
                'duration_seconds': self.clock()-self.started,
                'limits': {'rows':self.cap,'bytes':self.byte_cap,'seconds':self.seconds}}


def compare(before, after):
    """Scoped property equality, never a model-invariance or rollback result."""
    for key in ('version','document_token','role','classes'):
        if before.get(key) != after.get(key): return 'UNKNOWN_IDENTITY_OR_CONTRACT'
    if not before.get('complete') or not after.get('complete'): return 'UNKNOWN_COVERAGE'
    return 'SCOPED_EQUAL' if encoded(before['rows']) == encoded(after['rows']) else 'MISMATCH'
