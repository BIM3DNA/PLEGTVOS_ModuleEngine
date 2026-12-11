# -*- coding: utf-8 -*-
"""H1 experiment eligibility, never transfer/omission authorization."""
import ntpath

FIXTURES = {
    'source': r'C:\Users\Korisnik\Desktop\PLEGTVOS_M5_H1\H1_Source.rvt',
    'destination': r'C:\Users\Korisnik\Desktop\PLEGTVOS_M5_H1\H1_Destination.rvt'}
ACK = 'BEGIN H1 ROLLBACK ONLY'
SHEET_NUMBER = 'H1-001'
SHEET_NAME = 'H1 Native Recreation'
VIEW_NAME = 'H1_FloorPlan'


def require_documents(source, destination, same_native):
    if same_native is not False:
        raise ValueError('Distinct live native documents required')
    for role, state in (('source', source), ('destination', destination)):
        path = state.get('path')
        if not path or ntpath.normcase(path) != ntpath.normcase(FIXTURES[role]):
            raise ValueError('Not an allowlisted H1 ' + role + ' path')
        for key in ('valid', 'project', 'saved_local'):
            if state.get(key) is not True: raise ValueError(role + ': required ' + key)
        for key in ('read_only', 'linked', 'modifiable', 'workshared', 'cloud', 'modified'):
            if state.get(key) is not False: raise ValueError(role + ': unsupported ' + key)


def classify_observation(kind, builtin, relationship, is_viewport=False, is_titleblock=False):
    """Unknown support is an explicit subject of H1, NOT an accepted omission."""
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

