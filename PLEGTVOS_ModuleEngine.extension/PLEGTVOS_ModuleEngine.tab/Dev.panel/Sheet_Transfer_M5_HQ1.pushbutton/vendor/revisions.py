"""RI1 value integration. Explicit R1/C1 dependencies; no Revit, UI or I/O imports.

Stored records are drift evidence, never live ownership or retention authority.
The adapter must recompute prepare() from the bound native documents.
"""
import hashlib
from plan import canonical, TransferPlan, MAX_BYTES

VERSION = 'PLEGTVOS_M5_REVISION_PLAN/1'
STATUS = 'RI1_HANDLING_OBSERVED'


def reference(value, optional=False):
    if optional and value == {'id': '-1', 'status': 'INVALID_OR_NOT_ASSIGNED'}:
        return value
    identity = value.get('identity', {})
    if (value.get('status') != 'RESOLVED' or not identity.get('unique_id')
            or value.get('id') != identity.get('id')):
        raise ValueError('Required source relationship unresolved')
    return value


def digest(value):
    raw = canonical(value)
    if len(raw) > MAX_BYTES: raise ValueError('Revision plan payload limit')
    return hashlib.sha256(raw.encode('ascii')).hexdigest()


def content(report, rules):
    c = rules.validate(report)
    rules.local_identity(report['sheet'], 'ViewSheet')
    rules.sheet_metadata(c)
    rules.normalized(c)
    if rules.structure(c) != 'VERIFIED': raise ValueError('Native schedule relationship unresolved')
    if c['unsupported_content']: raise ValueError('Unsupported revision sheet content')
    clouds = report['revision_clouds']
    rules.complete_collection(clouds)
    if clouds['items']: raise ValueError('Revision-cloud membership unsupported')
    if rules.observed(c['numbering_mode']) != 'PerProject':
        raise ValueError('RI1 supports PerProject numbering only')
    return c


def require_empty(report, rules):
    c = content(report, rules)
    if c['revisions']['items'] or c['additional_revisions']['items']:
        raise ValueError('Unexpected native/additional revision membership')
    return c


def prepare(documents, reports, source_catalog, destination_catalog, choices, rules, r1):
    """R0 no assignment; R1 one existing project resource shared by any sheet.

    Reuse R1's exact single-resource mapping/signature/membership functions.
    Multiple project definitions remain outside populated RI1 qualification.
    """
    if rules is None or r1 is None: raise ValueError('Reviewed revision dependencies required')
    sheets, mapping, required_choices = {}, None, set()
    for catalog in (source_catalog, destination_catalog):
        if (catalog.get('complete') is not True or catalog.get('exhausted') is not True
                or catalog.get('errors') != [] or len(catalog['revisions']) > 128):
            raise ValueError('Incomplete revision resource catalog')
        rules.require_read_coverage(catalog)
        if rules.observed(catalog['numbering_mode']) != 'PerProject':
            raise ValueError('RI1 requires PerProject catalogs')
        ids, uids = set(), set()
        for row in catalog['revisions']:
            eid, uid = rules.local_identity(row['identity'], 'Revision')
            if eid in ids or uid in uids: raise ValueError('Duplicate revision resource identity')
            ids.add(eid); uids.add(uid)
    for key, report in sorted(reports.items()):
        c = content(report, rules)
        if key != 'source:'+report['sheet']['unique_id']: raise ValueError('Source sheet mapping mismatch')
        if not c['revisions']['items']:
            require_empty(report, rules)
            route = 'EMPTY_NO_ASSIGNMENT'
        else:
            if len(c['revisions']['items']) != 1: raise ValueError('RI1 supports one revision per sheet')
            uid = c['revisions']['items'][0]['identity']['unique_id']
            choice_key = 'source:'+uid; required_choices.add(choice_key)
            choice = choices.get(choice_key, {})
            if choice.get('document') != 'destination' or not choice.get('unique_id'):
                raise ValueError('Explicit destination revision mapping required')
            selected = [r['identity'] for r in destination_catalog['revisions']
                        if r['identity']['unique_id'] == choice['unique_id']]
            if len(selected) != 1: raise ValueError('Missing/ambiguous destination revision')
            current = r1.revision_mapping(source_catalog, destination_catalog, selected[0], rules)
            r1.require_membership(c, current, 'source', rules)
            if mapping is not None and mapping != current:
                raise ValueError('Inconsistent shared revision mapping')
            mapping = current; route = 'EXPLICIT_R1_ASSIGNMENT'
        sheets[key] = {'route': route, 'source_report': report}
    if not sheets or set(choices) != required_choices:
        raise ValueError('Missing or unused revision choices')
    record = {'version': VERSION, 'documents': documents, 'sheets': sheets,
              'choices': choices, 'source_catalog': source_catalog,
              'destination_catalog': destination_catalog, 'resource_mapping': mapping,
              'internal_definition_equivalence': 'NOT_VERIFIED',
              'revision_presentation_equivalence': 'NOT_VERIFIED', 'safe_omission': 'NOT_VERIFIED',
              'retention_authorized': False, 'bulk_execution_authorized': False}
    record['sha256'] = digest(record)
    return record


def attach(candidate, record):
    """Qualify revision handling only; preserve every other content/fidelity gate."""
    p = candidate.data
    keys = set(p['selected_sheets'])
    if set(record['sheets']) != keys or record['documents'] != p['documents']:
        raise ValueError('Revision qualification belongs to another plan')
    removed = set(k+':REVISION_CONTENT_EQUIVALENCE_NOT_VERIFIED' for k in keys)
    for n in p['graph']['nodes']:
        if n['key'] in keys: n['revision_status'] = STATUS
    p['blockers'] = [b for b in p['blockers'] if b not in removed]
    for row in p['unsupported']:
        if row['key'] in keys:
            row['reasons'] = [s for s in row['reasons'] if s != 'REVISION_CONTENT_EQUIVALENCE_NOT_VERIFIED']
    p['unsupported'] = [r for r in p['unsupported'] if r['reasons']]
    p['revision_integration'] = record
    p['preflight_eligible'] = not p['blockers']
    validate_record(p)
    return TransferPlan(canonical(p))


def validate_record(p):
    """Structural plan integrity only; cannot certify a supplied report as live.

    Full typed R1/C1 validation is mandatory in fresh native qualification and
    requalification, before any writes and at execution boundaries.
    """
    record = p.get('revision_integration')
    if not isinstance(record, dict) or record.get('version') != VERSION:
        raise ValueError('RI1 revision plan required')
    payload = dict((k,v) for k,v in record.items() if k != 'sha256')
    if record.get('sha256') != digest(payload): raise ValueError('Revision snapshot digest mismatch')
    if record.get('documents') != p['documents'] or set(record['sheets']) != set(p['selected_sheets']):
        raise ValueError('Revision document/sheet binding mismatch')
    for flag in ('retention_authorized','bulk_execution_authorized'):
        if record.get(flag) is not False: raise ValueError('RI1 does not authorize execution/retention')
    for field in ('internal_definition_equivalence','revision_presentation_equivalence','safe_omission'):
        if record.get(field) != 'NOT_VERIFIED': raise ValueError('Unqualified fidelity claim')
    nodes = dict((n['key'],n) for n in p['graph']['nodes'])
    for key, row in record['sheets'].items():
        node = nodes[key]; report = row['source_report']; ident = report['sheet']
        if (node['kind'] != 'sheet' or node['revision_status'] != STATUS
                or ident['class'] != 'Autodesk.Revit.DB.ViewSheet'
                or ident['unique_id'] != node['unique_id'] or ident['id'] != node['local_id']
                or row['route'] not in ('EMPTY_NO_ASSIGNMENT','EXPLICIT_R1_ASSIGNMENT')):
            raise ValueError('RI1 sheet/route identity mismatch')
    return record


def verify_sheet(report, row, mapping, rules, r1):
    if row['route'] == 'EMPTY_NO_ASSIGNMENT':
        require_empty(report, rules)
        return 'EMPTY_NO_ASSIGNMENT_VERIFIED'
    c = content(report, rules)
    r1.require_membership(c, mapping, 'destination', rules)
    return 'MEMBERSHIP_AND_SCALARS_VERIFIED_WITHIN_CONTRACT'
