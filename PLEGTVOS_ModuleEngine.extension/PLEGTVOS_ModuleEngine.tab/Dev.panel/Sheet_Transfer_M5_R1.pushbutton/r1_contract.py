# -*- coding: utf-8 -*-
"""R1 experiment eligibility, never transfer/omission authorization."""
import ntpath

FIXTURES = {
    'source': r'C:\Users\Korisnik\Desktop\PLEGTVOS_M5_R1\R1_Source.rvt',
    'destination': r'C:\Users\Korisnik\Desktop\PLEGTVOS_M5_R1\R1_Destination.rvt'}
ACK = 'BEGIN R1 ROLLBACK ONLY'
SHEET_NUMBER = 'R1-001'
SHEET_NAME = 'R1 Native Recreation'
VIEW_NAME = 'R1_FloorPlan'


def require_documents(source, destination, same_native):
    if same_native is not False:
        raise ValueError('Distinct live native documents required')
    for role, state in (('source', source), ('destination', destination)):
        path = state.get('path')
        if not path or ntpath.normcase(path) != ntpath.normcase(FIXTURES[role]):
            raise ValueError('Not an allowlisted R1 ' + role + ' path')
        for key in ('valid', 'project', 'saved_local'):
            if state.get(key) is not True: raise ValueError(role + ': required ' + key)
        for key in ('read_only', 'linked', 'modifiable', 'workshared', 'cloud', 'modified'):
            if state.get(key) is not False: raise ValueError(role + ': unsupported ' + key)


def classify_observation(kind, builtin, relationship, is_viewport=False, is_titleblock=False):
    """Unknown support is an explicit subject of R1, NOT an accepted omission."""
    if builtin == 'OST_GenericAnnotation': return 'UNSUPPORTED_CONTENT'
    if is_viewport or is_titleblock: return 'RECREATED_SUPPORTED_CONTENT'
    if relationship is True: return 'PUBLIC_RELATIONSHIP_OBSERVED'
    if kind in ('Autodesk.Revit.DB.Element', 'Autodesk.Revit.DB.GraphicsStyle',
                'Autodesk.Revit.DB.SketchPlane'):
        return 'UNKNOWN_EXPERIMENT_SUBJECT'
    return 'UNSUPPORTED_CONTENT'


def require_resources(plan_ok, level_ok, titleblock_ok, conflict):
    for name, good in (('FloorPlan type', plan_ok), ('Level', level_ok), ('title block', titleblock_ok)):
        if good is not True: raise ValueError('Missing/incompatible destination ' + name)
    if conflict is not False: raise ValueError('Name or sheet-number conflict')


def revision_signature(row, rules):
    """Exposed project-resource contract, not proof of hidden definition equivalence."""
    rules.local_identity(row['identity'], 'Revision')
    values = row['values']
    result = dict((k, rules.required_text(rules.observed(values[k]))) for k in
                  ('Description', 'RevisionDate', 'IssuedBy', 'IssuedTo', 'Visibility'))
    result['SequenceNumber'] = rules.required_integer(rules.observed(values['SequenceNumber']), 1)
    result['Issued'] = rules.observed(values['Issued'])
    if result['Issued'] is not False: raise ValueError('R1 requires an unissued revision')
    if result['Visibility'] not in ('CloudAndTagVisible', 'TagVisible', 'Hidden'):
        raise ValueError('R1 revision visibility is unsupported or unreadable')
    result['project_number'] = rules.required_text(rules.observed(row['project_number']), False)
    result['numbering'] = rules.numbering_definition(row['numbering'], {})
    if result['numbering']['number_type'] != 'Numeric':
        raise ValueError('First R1 fixture requires Numeric numbering')
    if not result['Description']: raise ValueError('R1 revision description required')
    return result


def revision_mapping(source, destination, selected_destination, rules):
    signatures = []
    for catalog in (source, destination):
        if catalog.get('complete') is not True or catalog.get('exhausted') is not True or catalog.get('errors') != []:
            raise ValueError('R1 revision resource inventory incomplete')
        if rules.observed(catalog['numbering_mode']) != 'PerProject':
            raise ValueError('First R1 fixture requires PerProject numbering')
        if len(catalog['revisions']) != 1:
            raise ValueError('Exactly one pre-existing revision per R1 project required')
        signatures.append(revision_signature(catalog['revisions'][0], rules))
    actual = destination['revisions'][0]['identity']
    if actual != selected_destination:
        raise ValueError('Explicit destination revision selection is unmapped')
    if signatures[0] != signatures[1]:
        raise ValueError('Incompatible exposed R1 revision/numbering definitions')
    return {'status': 'EXPLICIT_EXISTING_RESOURCE_MAP_VERIFIED_WITHIN_CONTRACT',
            'source': source['revisions'][0]['identity'], 'destination': actual,
            'signature': signatures[0], 'source_catalog': source, 'destination_catalog': destination,
            'basis': 'One unique owned resource per document, explicit destination selection and matching bounded exposed properties; no ID/name-only mapping',
            'internal_definition_equivalence': 'NOT_VERIFIED'}


def require_membership(content, mapping, role, rules):
    normalized = rules.normalized(content)
    rows = content['revisions']['items']
    if len(rows) != 1 or rows[0]['identity'] != mapping[role]:
        raise ValueError('R1 participating revision is missing, additional or unmapped')
    if content['additional_revisions']['items'] != [mapping[role]['id']]:
        raise ValueError('R1 requires exactly the mapped explicitly additional revision')
    row = rows[0]
    resource = {'identity': row['identity'], 'values': row['values'],
                'project_number': row['values']['effective_number'], 'numbering': row['numbering']}
    if normalized['numbering_mode'] != 'PerProject' or revision_signature(resource, rules) != mapping['signature']:
        raise ValueError('R1 sheet revision values/numbering mismatch')
    if rules.observed(row['values']['explicit_additional']) is not True:
        raise ValueError('R1 membership origin not explicitly additional')
    return normalized

