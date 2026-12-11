# -*- coding: utf-8 -*-
"""Narrow read-only infrastructure predicates; unknown objects always remain blocked."""
try:
    text_type = unicode
except NameError:
    text_type = str


def classify(element, owner, document):
    result = {'version': 'M31_INFRASTRUCTURE/1', 'accepted': False,
              'classification': 'UNKNOWN_OR_AMBIGUOUS', 'reason': 'No verified infrastructure predicate',
              'reads_complete': True, 'relationship': None}
    try:
        kind = text_type(element.GetType().FullName)
        owner_kind = text_type(owner.GetType().FullName)
        if kind in ('Autodesk.Revit.DB.TextNote', 'Autodesk.Revit.DB.Dimension',
                    'Autodesk.Revit.DB.DetailCurve', 'Autodesk.Revit.DB.DetailLine',
                    'Autodesk.Revit.DB.IndependentTag', 'Autodesk.Revit.DB.SpatialElementTag',
                    'Autodesk.Revit.DB.RoomTag', 'Autodesk.Revit.DB.FilledRegion'):
            result.update(classification='UNSUPPORTED_ANNOTATION', reason='Authored annotation/detail transfer is outside scope')
            return result
        if kind == 'Autodesk.Revit.DB.ScheduleSheetInstance':
            result.update(classification='UNSUPPORTED_SCHEDULE', reason='Only verified automatic title-block revision placement is infrastructure')
        if kind not in ('Autodesk.Revit.DB.SketchPlane', 'Autodesk.Revit.DB.SunAndShadowSettings',
                        'Autodesk.Revit.DB.ViewSchedule', 'Autodesk.Revit.DB.ScheduleSheetInstance'):
            return result
        def owned(value):
            return (value is not None and value.IsValidObject and value.Document.Equals(document)
                    and value.OwnerViewId == owner.Id and bool(value.UniqueId))
        if (not owner.IsValidObject or not owner.Document.Equals(document) or not owned(element)):
            result['reason'] = 'Invalid document or owner relationship'
            return result
        if owner_kind not in ('Autodesk.Revit.DB.ViewPlan', 'Autodesk.Revit.DB.ViewSheet'):
            result['reason'] = 'Infrastructure owner must be the selected plan or sheet'
            return result
        if kind in ('Autodesk.Revit.DB.SketchPlane', 'Autodesk.Revit.DB.SunAndShadowSettings'):
            if kind.endswith('SunAndShadowSettings') and owner_kind != 'Autodesk.Revit.DB.ViewPlan':
                return result
            prop = 'SketchPlane' if kind.endswith('SketchPlane') else 'SunAndShadowSettings'
            assigned = getattr(owner, prop)
            if (not owned(assigned) or text_type(assigned.GetType().FullName) != kind
                    or assigned.Id != element.Id or assigned.UniqueId != element.UniqueId):
                result['reason'] = 'Assigned view property does not uniquely identify this owned element'
                return result
            result['relationship'] = 'View.' + prop
        else:
            if owner_kind != 'Autodesk.Revit.DB.ViewSheet' or not element.IsTitleblockRevisionSchedule:
                result['reason'] = 'Not a verified automatic revision schedule on the selected sheet'
                return result
            if kind.endswith('ScheduleSheetInstance'):
                schedule = document.GetElement(element.ScheduleId)
                if (not owned(schedule) or text_type(schedule.GetType().FullName) != 'Autodesk.Revit.DB.ViewSchedule'
                        or not schedule.IsTitleblockRevisionSchedule):
                    result['reason'] = 'Automatic placement lacks a verified same-sheet automatic ViewSchedule'
                    return result
                result['relationship'] = 'IsTitleblockRevisionSchedule + ScheduleId -> automatic same-sheet ViewSchedule'
            else:
                result['relationship'] = 'ViewSchedule.IsTitleblockRevisionSchedule + selected sheet ownership'
        result.update(accepted=True, classification='VERIFIED_INFRASTRUCTURE',
                      reason='Support object is not copied; destination equivalence is NOT_VERIFIED')
    except Exception as exc:
        result.update(reads_complete=False, reason='Infrastructure API read failed',
                      error_type=type(exc).__name__)
    return result
