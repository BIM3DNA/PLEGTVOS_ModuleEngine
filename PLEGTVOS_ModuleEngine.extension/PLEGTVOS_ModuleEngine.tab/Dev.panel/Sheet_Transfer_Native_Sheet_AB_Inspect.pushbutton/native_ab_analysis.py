# -*- coding: utf-8 -*-
"""Offline evidence interpretation; never a transfer eligibility predicate."""

def value(row):
    return row.get('value') if row.get('status') == 'OBSERVED' else None


def analyse(a, b, compare):
    delta = compare(a, b) # Reuse the Stage A exact identity/completeness checks.
    before = dict((value(r['identity'])['unique_id'], r) for r in a['elements'])
    after = dict((value(r['identity'])['unique_id'], r) for r in b['elements'])
    fields = ('identity','category','owner','type','references','dependents','associations')
    rows = []
    for uid in sorted(set(before) | set(after)):
        old, new = before.get(uid), after.get(uid)
        observed = new if new is not None else old
        pred = observed.get('predicate', {})
        canonical = pred.get('canonical_result', {})
        cat = value(observed.get('category', {})) or {}
        kind = (value(observed.get('identity', {})) or {}).get('class')
        ordinary_schedule = (kind in ('Autodesk.Revit.DB.ViewSchedule','Autodesk.Revit.DB.ScheduleSheetInstance')
                             and value(observed.get('references', {}).get('IsTitleblockRevisionSchedule', {})) is False)
        if ordinary_schedule or canonical.get('classification') in ('UNSUPPORTED_ANNOTATION','UNSUPPORTED_SCHEDULE') or cat.get('builtin') == 'OST_GenericAnnotation' or cat.get('id') == '-2000150':
            label = 'UNSUPPORTED_CONTENT'
        elif pred.get('status') == 'MATCH' and canonical.get('reads_complete') is True:
            label = 'RELATIONSHIP_VERIFIED'
        else:
            label = 'UNKNOWN_OR_AMBIGUOUS'
        state = ('ADDED_BETWEEN_SNAPSHOTS' if old is None else
                 'REMOVED_BETWEEN_SNAPSHOTS' if new is None else
                 'UNCHANGED' if old == new else 'CHANGED_OBSERVATIONS')
        rows.append({'unique_id': uid, 'delta': state, 'relationship_classification': label,
                     'provenance': 'PROVENANCE_NOT_ESTABLISHED', 'transfer_authorized': False,
                     'before': dict((k, old.get(k)) for k in fields) if old is not None else None,
                     'after': dict((k, new.get(k)) for k in fields) if new is not None else None})
    return {'version':'PLEGTVOS_NATIVE_SHEET_AB_COMPARISON/1', 'delta':delta, 'elements':rows,
            'OBSERVED_AUTO_CREATED': {'status':'NOT_ESTABLISHED',
                'reason':'Two snapshots establish presence and differences, not the cause of creation'},
            'relationship_meaning':'A native relationship is not proof of harmless omission or content fidelity',
            'transfer_authorized':False, 'cleanup_verified':False}
