# -*- coding: utf-8 -*-
"""Additive M2 observations. No model writes; no semantic transfer permission."""
import time
from inspect31 import bounded, failure, text_type

VERSION = 'PLEGTVOS_REVISION_CONTENT/1'
LIMITS = {'revisions': 128, 'fields': 64, 'rows': 256, 'columns': 32,
          'cells': 8192, 'string': 4096, 'seconds': 60}


def observe(fn):
    try:
        value = fn()
        if value is None: return {'status': 'NOT_AVAILABLE'}
        if isinstance(value, text_type) and len(value.encode('utf-8')) > LIMITS['string']:
            raise ValueError('String bound exceeded; value not silently truncated')
        return {'status': 'OBSERVED', 'value': value}
    except Exception as exc:
        return {'status': 'READ_ERROR', 'error': failure(exc)}


def val(row):
    return row.get('value') if row.get('status') == 'OBSERVED' else None


def unknown(reason):
    return {'status': 'NOT_VERIFIED', 'reason': reason}


def identity(e, doc):
    if e is None or not e.IsValidObject or not e.Document.Equals(doc):
        raise ValueError('Missing, invalid or foreign element')
    return {'id': text_type(e.Id.Value), 'unique_id': text_type(e.UniqueId),
            'class': text_type(e.GetType().FullName)}


def sequence(factory, convert, cap, deadline):
    return bounded(lambda: factory().GetEnumerator(), convert, cap, deadline)


def props(obj, names):
    return dict((name, observe(lambda name=name: getattr(obj, name))) for name in names)


def numbering(doc, revision, DB, deadline):
    eid = revision.RevisionNumberingSequenceId
    if eid == DB.ElementId.InvalidElementId:
        return {'status': 'NOT_APPLICABLE', 'reason': 'No numbering sequence assigned'}
    obj = doc.GetElement(eid)
    if not isinstance(obj, DB.RevisionNumberingSequence): raise ValueError('Unresolved numbering sequence')
    result = {'identity': identity(obj, doc), 'number_type': observe(lambda: text_type(obj.NumberType)),
              'name': observe(lambda: text_type(obj.SequenceName))}
    kind = val(result['number_type'])
    if kind == 'Numeric':
        settings = obj.GetNumericRevisionSettings()
        result['settings'] = props(settings, ('Prefix', 'Suffix', 'MinimumDigits', 'StartNumber'))
    elif kind == 'Alphanumeric':
        settings = obj.GetAlphanumericRevisionSettings()
        result['settings'] = props(settings, ('Prefix', 'Suffix'))
        result['settings']['sequence'] = sequence(settings.GetSequence, text_type, 128, deadline)
    else: result['settings'] = unknown('NumberType not supported by this reader')
    return result


def revision_row(doc, sheet, eid, additional, DB, deadline):
    obj = doc.GetElement(eid)
    if not isinstance(obj, DB.Revision): raise ValueError('Participating ID does not resolve to Revision')
    row = {'identity': identity(obj, doc), 'values': props(obj, (
        'SequenceNumber', 'Description', 'RevisionDate', 'Issued', 'IssuedBy', 'IssuedTo'))}
    row['values']['effective_number'] = observe(lambda: sheet.GetRevisionNumberOnSheet(eid))
    row['values']['Visibility'] = observe(lambda: text_type(obj.Visibility))
    row['values']['explicit_additional'] = (observe(lambda: text_type(eid.Value) in additional)
                                            if additional is not None else unknown('Additional revision inventory incomplete'))
    row['numbering'] = observe(lambda: numbering(doc, obj, DB, deadline))
    return row


def presentation(schedule, DB, deadline):
    """Raw supported getters only. Internal rendered applicability remains unqualified."""
    result = {'equivalence': unknown('Internal rendering, family visibility and style references unqualified')}
    definition = observe(lambda: schedule.Definition)
    if val(definition) is None:
        result['definition'] = definition
        return result
    obj = val(definition)
    result['definition'] = props(obj, ('ShowTitle', 'ShowHeaders'))
    def field(fid):
        f = obj.GetField(fid)
        return {'name': observe(lambda: f.GetName()), 'heading': observe(lambda: f.ColumnHeading),
                'hidden': observe(lambda: f.IsHidden), 'kind': observe(lambda: text_type(f.FieldType)),
                'format_use_default': observe(lambda: f.GetFormatOptions().UseDefault),
                'full_format': unknown('Units, style references and effective rendering not qualified')}
    result['fields'] = sequence(obj.GetFieldOrder, field, LIMITS['fields'], deadline)
    result['filters_and_sort'] = unknown('Referenced field/value semantics not qualified')
    result['sections'] = {}
    table_read = observe(schedule.GetTableData)
    table = val(table_read)
    if table is None:
        result['table'] = table_read
        return result
    used = [0]
    for name in ('Header', 'Body'):
        def section(name=name):
            data = table.GetSectionData(getattr(DB.SectionType, name))
            if data is None: return None
            first, last = data.FirstRowNumber, data.LastRowNumber
            left, right = data.FirstColumnNumber, data.LastColumnNumber
            rows, cols = max(0, last-first+1), max(0, right-left+1)
            if rows > LIMITS['rows'] or cols > LIMITS['columns'] or used[0]+rows*cols > LIMITS['cells']:
                raise ValueError('Table bounds exceeded')
            used[0] += rows*cols
            cells = []
            for r in range(first, last+1):
                if time.time() > deadline: raise ValueError('Cooperative table budget exceeded')
                cells.append([observe(lambda c=c, r=r: schedule.GetCellText(getattr(DB.SectionType, name), r, c))
                              for c in range(left, right+1)])
            return {'first_row': first, 'first_column': left, 'cells': cells,
                    'rendered_applicability': 'NOT_VERIFIED'}
        result['sections'][name] = observe(section)
    return result


def read_complete(value):
    if isinstance(value, dict):
        if value.get('status') in ('READ_ERROR', 'NOT_AVAILABLE') or value.get('complete') is False: return False
        return all(read_complete(v) for v in value.values())
    if isinstance(value, list): return all(read_complete(v) for v in value)
    return True


def collect(doc, report, DB):
    """Reuse selected identities and M31 bounded ownership evidence, never rescan a document."""
    deadline = time.time() + LIMITS['seconds']
    result = {'version': VERSION, 'status': 'INCOMPLETE', 'complete': False, 'limits': dict(LIMITS),
              'presentation_status': 'NOT_VERIFIED', 'safe_omission': False,
              'snapshot_consistency': 'NOT_VERIFIED'}
    try:
        sheet_info = report.get('sheet') or {}
        sheet = doc.GetElement(sheet_info.get('unique_id', ''))
        if not isinstance(sheet, DB.ViewSheet) or identity(sheet, doc) != sheet_info:
            raise ValueError('Selected sheet identity unresolved')
        result['sheet'] = identity(sheet, doc)
        result['sheet_values'] = {'number': observe(lambda: sheet.SheetNumber),
                                 'name': observe(lambda: DB.Element.Name.__get__(sheet))}
        result['document'] = {'path': observe(lambda: doc.PathName), 'title': observe(lambda: doc.Title),
                              'project_information_uid': observe(lambda: doc.ProjectInformation.UniqueId),
                              'native_cross_report_identity': unknown('Separate captures do not prove native document continuity')}
        additional = sequence(sheet.GetAdditionalRevisionIds, lambda e: text_type(e.Value), 128, deadline)
        result['additional_revisions'] = additional
        extra = set(additional['items']) if additional['complete'] else None
        result['revisions'] = sequence(sheet.GetAllRevisionIds,
            lambda eid: revision_row(doc, sheet, eid, extra, DB, deadline), 128, deadline)
        result['numbering_mode'] = observe(lambda: text_type(DB.RevisionSettings.GetRevisionSettings(doc).RevisionNumbering))
        result['schedules'] = []; result['instances'] = []; result['titleblocks'] = []
        result['unresolved_content'] = []
        result['unsupported_content'] = []
        for row in report.get('elements', []):
            if time.time() > deadline: raise ValueError('Cooperative content budget exceeded')
            owner = val(row.get('owner', {})) or {}
            if owner.get('id') != sheet_info['id']: continue
            ident = val(row.get('identity', {})) or {}
            kind = ident.get('class', '').split('.')[-1]
            category = val(row.get('category', {})) or {}
            if kind in ('ViewSchedule', 'ScheduleSheetInstance'):
                item = {'identity': ident, 'owner': owner, 'references': row.get('references', {})}
                if val(item['references'].get('IsTitleblockRevisionSchedule', {})) is False:
                    result['unsupported_content'].append({'identity': ident, 'reason': 'Non-native schedule content'})
                if kind == 'ViewSchedule':
                    item['presentation'] = observe(lambda: presentation(doc.GetElement(ident['unique_id']), DB, deadline))
                    result['schedules'].append(item)
                else: result['instances'].append(item)
            elif category.get('builtin') == 'OST_TitleBlocks':
                def titleblock():
                    e = doc.GetElement(ident['unique_id']); symbol = e.Symbol
                    return {'identity': identity(e, doc), 'symbol': identity(symbol, doc),
                            'family': identity(symbol.Family, doc),
                            'type_name': observe(lambda: DB.Element.Name.__get__(symbol)),
                            'family_name': observe(lambda: DB.Element.Name.__get__(symbol.Family)),
                            'definition_equivalence': unknown('Names and identities do not establish family definition equivalence')}
                result['titleblocks'].append(observe(titleblock))
            elif kind != 'Viewport':
                if category.get('builtin') == 'OST_GenericAnnotation':
                    result['unsupported_content'].append({'identity': ident, 'category': category,
                        'reason': 'Generic Annotation remains unsupported'})
                else:
                    result['unresolved_content'].append({'identity': ident, 'category': category,
                        'predicate': row.get('predicate'), 'classification': 'NOT_VERIFIED'})
        result['complete'] = report.get('complete') is True and read_complete(result_without_complete(result))
        if result['complete']: result['status'] = 'OBSERVED_WITH_DECLARED_LIMITATIONS'
    except Exception as exc:
        result['error'] = failure(exc)
    return result


def result_without_complete(result):
    return dict((k, v) for k, v in result.items() if k != 'complete')
