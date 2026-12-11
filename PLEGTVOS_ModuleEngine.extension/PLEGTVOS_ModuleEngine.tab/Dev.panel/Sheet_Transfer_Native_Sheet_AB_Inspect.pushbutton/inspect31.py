# -*- coding: utf-8 -*-
"""Bounded read-only observation primitives and traced canonical predicate evaluation."""
import time
import json
import inspect31_predicate
try:
    text_type = unicode
except NameError:
    text_type = str

LIMITS = {'owned': 100, 'viewports': 2000, 'plans': 2000, 'parameters': 128,
          'dependents': 128, 'nodes': 202, 'seconds': 60, 'record_bytes': 65536,
          'report_bytes': 8 * 1024 * 1024}


def text(value):
    return text_type(value)[:512]


def failure(exc):
    try: message = text(exc)
    except Exception: message = 'Exception message unavailable'
    return {'type': type(exc).__name__, 'message': message}


def read(fn):
    try: return {'status': 'OBSERVED', 'value': fn()}
    except Exception as exc: return {'status': 'READ_ERROR', 'error': failure(exc)}


def value(row):
    return row.get('value') if row.get('status') == 'OBSERVED' else None


def bounded(factory, convert, cap, deadline, clock=time.time):
    """Explicit MoveNext/Current, cap+1 exhaustion check, disposal, no recursion."""
    result = {'items': [], 'complete': False, 'exhausted': False, 'processed': 0, 'errors': []}
    iterator = None
    try:
        if clock() > deadline: raise RuntimeError('Cooperative budget exceeded before enumeration')
        iterator = factory()
        if hasattr(iterator, 'Reset'): iterator.Reset()
        while iterator.MoveNext():
            if clock() > deadline: raise RuntimeError('Cooperative budget exceeded')
            if result['processed'] >= cap: raise RuntimeError('Enumeration cap exceeded')
            result['items'].append(convert(iterator.Current))
            result['processed'] += 1
        result['exhausted'] = True
        if clock() > deadline: raise RuntimeError('Cooperative budget exceeded at exhaustion')
        result['complete'] = True
    except Exception as exc:
        result['errors'].append(failure(exc))
    finally:
        if iterator is not None and hasattr(iterator, 'Dispose'):
            try: iterator.Dispose()
            except Exception as exc:
                result['complete'] = False; result['errors'].append(failure(exc))
    return result


def describe(value):
    if value is None: return None
    if hasattr(value, 'Id'):
        return {'id': text(value.Id.Value)}
    if hasattr(value, 'Value'): return text(value.Value)
    if hasattr(value, 'FullName'): return text(value.FullName)
    if isinstance(value, (bool, int, float)): return value
    return text(value)


class TraceDocument(object):
    def __init__(self, native, trace): self.native = native; self.trace = trace
    def Equals(self, other):
        native = other.native if isinstance(other, TraceDocument) else other
        result = self.native.Equals(native)
        self.trace.append({'check': 'Document.Equals(selected)', 'status': 'OBSERVED', 'value': bool(result)})
        return result
    def GetElement(self, eid):
        result = read(lambda: self.native.GetElement(eid))
        self.trace.append({'check': 'Document.GetElement', 'argument': describe(eid),
                           'result': read(lambda: describe(value(result))) if result['status'] == 'OBSERVED' else result})
        if result['status'] != 'OBSERVED': raise RuntimeError('Referenced element read failed')
        element = result['value']
        return TraceElement(element, self.trace) if element is not None else None


class TraceElement(object):
    def __init__(self, native, trace): self.native = native; self.trace = trace
    def GetType(self):
        # Explicit: IronPython exposes Object.GetType before __getattr__.
        try:
            native_type = self.native.GetType()
            self.trace.append({'check': 'GetType.FullName', 'status': 'OBSERVED', 'value': text(native_type.FullName)})
            return native_type
        except Exception as exc:
            self.trace.append({'check': 'GetType.FullName', 'status': 'READ_ERROR', 'error': failure(exc)})
            raise
    def __getattr__(self, key):
        try:
            result = getattr(self.native, key)
            self.trace.append({'subject': read(lambda: text(self.native.Id.Value)), 'check': key, 'status': 'OBSERVED',
                               'value': 'native document' if key == 'Document' else describe(result)})
            if key == 'Document': return TraceDocument(result, self.trace)
            if key in ('SketchPlane', 'SunAndShadowSettings') and result is not None:
                return TraceElement(result, self.trace)
            return result
        except Exception as exc:
            self.trace.append({'check': key, 'status': 'READ_ERROR', 'error': failure(exc)})
            raise


def predicate(element, owner, doc):
    trace = []
    if owner is None:
        return {'status': 'UNKNOWN', 'reason': 'Owner unavailable', 'trace': trace, 'accepted_for_transfer': False}
    try:
        result = inspect31_predicate.classify(TraceElement(element, trace), TraceElement(owner, trace), TraceDocument(doc, trace))
        if not result['reads_complete']: status = 'UNKNOWN'
        elif result['accepted']: status = 'MATCH'
        elif result['reason'] == 'No verified infrastructure predicate': status = 'UNKNOWN'
        else: status = 'NO_MATCH'
        return {'status': status, 'canonical_result': result, 'trace': trace,
                'accepted_for_transfer': False, 'checks_not_reached': 'Canonical predicate short-circuits; no missing read is assumed successful'}
    except Exception as exc:
        return {'status': 'UNKNOWN', 'error': failure(exc), 'trace': trace, 'accepted_for_transfer': False}


def record_bound(row):
    if len(json.dumps(row, ensure_ascii=True, sort_keys=True).encode('ascii')) > LIMITS['record_bytes']:
        return {'identity': row.get('identity'), 'complete': False,
                'error': {'type': 'RecordLimit', 'message': 'Record exceeded 64 KiB; details omitted explicitly'}}
    return row


def cancelled():
    return {'version': 'PLEGTVOS_M31_RELATIONSHIPS/1', 'status': 'CANCELLED',
            'complete': False, 'reason': 'USER_CANCELLED_BEFORE_INSPECTION',
            'cleanup_verified': False, 'transaction_started': False, 'acceptance_changed': False}
