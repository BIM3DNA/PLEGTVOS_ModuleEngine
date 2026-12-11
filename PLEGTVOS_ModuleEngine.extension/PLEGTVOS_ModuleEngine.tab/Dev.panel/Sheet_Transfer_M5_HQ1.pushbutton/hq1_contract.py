"""HQ1 fixed experimental boundary, never transfer/retention eligibility."""
import ntpath

FIXTURES = {'source': r'C:\Users\Korisnik\Desktop\PLEGTVOS_M5_HQ1\HQ1_Source.rvt',
            'destination': r'C:\Users\Korisnik\Desktop\PLEGTVOS_M5_HQ1\HQ1_Destination.rvt'}
ACK = 'BEGIN HQ1 ROLLBACK ONLY'
SHEET_NUMBER = 'HQ1-001'
SHEET_NAME = 'HQ1 Native Revision Qualification'
VIEW_NAME = 'HQ1_FloorPlan'


def documents(states, same):
    if same is not False: raise ValueError('HQ1 distinct native documents required')
    for role in ('source','destination'):
        row = states[role]
        if ntpath.normcase(row.get('path','')) != ntpath.normcase(FIXTURES[role]):
            raise ValueError('HQ1 wrong allowlisted '+role+' path')
        for k in ('valid','project','saved_local'):
            if row.get(k) is not True: raise ValueError('HQ1 required '+role+':'+k)
        for k in ('read_only','linked','modifiable','workshared','cloud','modified'):
            if row.get(k) is not False: raise ValueError('HQ1 unsupported '+role+':'+k)


def independent(record, rules):
    mapping = record.get('resource_mapping')
    if not mapping or len(record['sheets']) != 1:
        raise ValueError('HQ1 requires one populated R1 sheet; R0 remains tested only in M5')
    if next(iter(record['sheets'].values()))['route'] != 'EXPLICIT_R1_ASSIGNMENT':
        raise ValueError('HQ1 requires explicit R1 assignment')
    if mapping['source']['unique_id'] == mapping['destination']['unique_id']:
        raise ValueError('HQ1 revision identities share ancestry')
    ids = []
    for key in ('source_catalog','destination_catalog'):
        row = record[key]['revisions'][0]
        definition = rules.observed(row['numbering'])
        ids.append(definition['identity']['unique_id'])
    if not all(ids) or ids[0] == ids[1]:
        raise ValueError('HQ1 requires distinct independently created numbering sequences')
    return {'revision_identities_distinct': True, 'sequence_identities': ids,
            'authorship': 'OPERATOR_ATTESTATION_PLUS_RECORDED_IDENTITIES_NOT_AUTOMATED_PROOF',
            'internal_definition_equivalence':'NOT_VERIFIED'}


def subject(row, rules, owner_kind):
    """Narrow known H1/R1 observation subjects, not a safe-omission whitelist."""
    if row.get('complete') is not True: raise ValueError('HQ1 incomplete content read')
    rules.require_read_coverage(row)
    ident=rules.observed(row['identity']); category=rules.observed(row['category'])
    pred=row['predicate']; canonical=pred.get('canonical_result',{})
    if canonical.get('reads_complete') is not True: raise ValueError('HQ1 incomplete relationship read')
    kind=ident['class'].split('.')[-1]; builtin=category.get('builtin')
    rules.local_identity(ident,kind)
    positive=pred.get('status')=='MATCH' and canonical.get('accepted') is True
    if builtin=='OST_GenericAnnotation': raise ValueError('HQ1 authored Generic Annotation unsupported')
    if ((owner_kind=='sheet' and kind in ('ViewSchedule','ScheduleSheetInstance'))
            or (owner_kind=='view' and kind=='SunAndShadowSettings')):
        if not positive: raise ValueError('HQ1 native relationship unresolved')
        disposition='PUBLIC_RELATIONSHIP_OBSERVED'
    elif kind in ('Element','GraphicsStyle','SketchPlane') and (
            category.get('status')=='ABSENT' or
            (owner_kind=='view' and kind=='Element' and builtin=='OST_SunStudy')):
        disposition='UNKNOWN_EXPERIMENT_SUBJECT'
    else: raise ValueError('HQ1 unsupported content: '+ident['class'])
    return {'identity':ident,'classification':disposition,'observation':row,
            'safe_omission':'NOT_VERIFIED','semantic_equivalence':'NOT_VERIFIED'}


def result(engine, completed):
    """Engine cancellation at retention is the explicit mandatory rollback stop."""
    if engine.get('retained') or engine.get('assimilation_attempted'):
        return 'CRITICAL'
    if engine.get('status')=='CRITICAL' or (engine.get('transaction_started') and not engine.get('rollback_verified')):
        return 'CRITICAL'
    if completed and engine.get('inner_committed') and engine.get('rollback_verified') and engine.get('status')=='CANCELLED':
        return 'OBSERVED_M5_EXECUTION_ROLLED_BACK'
    return engine.get('status','BLOCKED')
