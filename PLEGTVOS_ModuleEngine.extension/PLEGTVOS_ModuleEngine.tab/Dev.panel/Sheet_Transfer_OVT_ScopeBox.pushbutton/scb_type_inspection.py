# -*- coding: utf-8 -*-
"""Bounded read-only type observations; no semantic equivalence authorization."""
import time
import uuid
from Autodesk.Revit import DB
from scb_reporting import text_type

MAX_PARAMETERS = 256
TEXT_LIMIT = 2048

def text(value):
    result = text_type(value)
    if len(result) > TEXT_LIMIT:
        raise ValueError('Text exceeds inspection bound')
    return result


def read(field, reader, errors):
    try:
        return {'status': 'READ', 'value': reader()}
    except Exception as exc:
        error = {'field': field, 'exception': type(exc).__name__}
        try: error['message'] = text_type(exc)[:512]
        except Exception: error['message'] = 'UNAVAILABLE'
        errors.append(error)
        return {'status': 'UNREADABLE', 'error': error}


def identity(doc, element):
    if element is None or not element.IsValidObject or not element.Document.Equals(doc):
        raise ValueError('Missing, invalid or foreign element')
    return {'element_id': text(element.Id.Value), 'unique_id': text(element.UniqueId),
            'runtime_class': text(element.GetType().FullName),
            'name': text(DB.Element.Name.__get__(element))}


def reference(doc, eid):
    if eid == DB.ElementId.InvalidElementId:
        return {'kind': 'INVALID_ELEMENT_ID', 'raw_document_local_id': text(eid.Value)}
    result = {'kind': 'DOCUMENT_LOCAL_REFERENCE', 'raw_document_local_id': text(eid.Value),
              'semantic_mapping': 'UNRESOLVED'}
    element = doc.GetElement(eid)
    if element is None:
        result['resolution'] = 'UNRESOLVED'
    else:
        result['resolution'] = 'RESOLVED_IN_OWNING_DOCUMENT'
        result['element'] = identity(doc, element)
    return result


def parameter(doc, param, errors):
    row = {'key': None, 'key_scope': 'UNRESOLVED'}
    def metadata():
        pid = param.Id.Value
        if pid < 0:
            row.update(key='BUILTIN:' + text(pid), key_scope='BUILTIN')
        elif param.IsShared:
            row.update(key='GUID:' + text(param.GUID), key_scope='SHARED_GUID')
        else:
            row.update(key='LOCAL:' + text(pid), key_scope='DOCUMENT_LOCAL')
        return {'id': text(pid), 'name': text(param.Definition.Name),
                'data_type': text(param.Definition.GetDataType().TypeId),
                'storage_type': text(param.StorageType), 'has_value': bool(param.HasValue),
                'is_read_only': bool(param.IsReadOnly)}
    row['metadata'] = read('parameter.metadata', metadata, errors)
    def value():
        if not param.HasValue: return {'kind': 'NO_VALUE'}
        storage = text(param.StorageType)
        if storage == 'ElementId': return reference(doc, param.AsElementId())
        if storage == 'Integer': return {'kind': 'SCALAR', 'value': param.AsInteger()}
        if storage == 'Double':
            number = param.AsDouble()
            import math
            if math.isnan(number) or math.isinf(number): raise ValueError('Nonfinite parameter')
            return {'kind': 'SCALAR', 'value': number, 'units': 'REVIT_INTERNAL'}
        if storage == 'String':
            result = param.AsString()
            return {'kind': 'SCALAR', 'value': None if result is None else text(result)}
        return {'kind': 'UNSUPPORTED', 'storage_type': storage}
    row['value'] = read('parameter.value:' + text(row['key']), value, errors)
    return row


def type_observation(doc, typ, deadline):
    errors = []
    result = {'identity': identity(doc, typ), 'parameters': [], 'errors': errors,
              'collection_exhausted': False, 'truncated': False}
    if not isinstance(typ, DB.ViewFamilyType): raise ValueError('Expected actual ViewFamilyType')
    result['properties'] = {
        'ViewFamily': read('ViewFamily', lambda: text(typ.ViewFamily), errors),
        'FamilyName': read('FamilyName', lambda: text(typ.FamilyName), errors),
        'DefaultTemplateId': read('DefaultTemplateId', lambda: reference(doc, typ.DefaultTemplateId), errors)}
    iterator = None
    try:
        iterator = typ.Parameters.ForwardIterator()
        iterator.Reset()
        while iterator.MoveNext():
            if len(result['parameters']) >= MAX_PARAMETERS or time.time() > deadline:
                result['truncated'] = True
                break
            result['parameters'].append(parameter(doc, iterator.Current, errors))
        else: result['collection_exhausted'] = True
    except Exception as exc:
        errors.append({'field': 'parameter_enumeration', 'exception': type(exc).__name__})
    finally:
        if iterator is not None and hasattr(iterator, 'Dispose'):
            read('parameter_iterator_dispose', iterator.Dispose, errors)
    result['parameters'].sort(key=lambda r:(r['key'] or '', repr(r['metadata'])))
    result['coverage'] = ('EXPOSED_PARAMETER_ENUMERATION_COMPLETE' if result['collection_exhausted']
                          and not result['truncated'] and not errors else 'INCOMPLETE')
    result['uninspected'] = ['native internal definition', 'recursive referenced definitions',
                             'complete template settings', 'copy dependency graph']
    return result


def compare_value(a, b):
    if a.get('status') != 'READ' or b.get('status') != 'READ': return 'UNREADABLE'
    x,y = a['value'],b['value']
    if isinstance(x, dict) or isinstance(y, dict):
        if not isinstance(x, dict) or not isinstance(y, dict): return 'DIFFERENCE_CONFIRMED'
        if x.get('kind') != y.get('kind'): return 'DIFFERENCE_CONFIRMED'
        if x.get('kind') == 'DOCUMENT_LOCAL_REFERENCE': return 'REFERENCE_MAPPING_REQUIRED'
        if x.get('kind') == 'UNSUPPORTED': return 'UNSUPPORTED'
    return 'MATCH_VERIFIED' if x == y else 'DIFFERENCE_CONFIRMED'


def compare(a, b):
    rows = []
    for key in sorted(set(a['properties']) | set(b['properties'])):
        rows.append({'field': key, 'status': compare_value(a['properties'].get(key, {}), b['properties'].get(key, {}))})
    def grouped(value):
        result = {}
        for row in value['parameters']: result.setdefault(row['key'], []).append(row)
        return result
    x,y = grouped(a),grouped(b)
    for key in sorted(set(x) | set(y), key=lambda k:k or ''):
        left,right = x.get(key, []),y.get(key, [])
        status = 'PARAMETER_MAPPING_UNRESOLVED'
        if len(left)==1 and len(right)==1 and left[0]['key_scope'] in ('BUILTIN','SHARED_GUID') and right[0]['key_scope']==left[0]['key_scope']:
            lm,rm=left[0]['metadata'],right[0]['metadata']
            if lm['status']!='READ' or rm['status']!='READ': status='UNREADABLE'
            elif any(lm['value'][k]!=rm['value'][k] for k in ('data_type','storage_type','has_value')): status='DIFFERENCE_CONFIRMED'
            else: status=compare_value(left[0]['value'],right[0]['value'])
        rows.append({'field': key, 'status': status})
    return {'status': 'COMPATIBILITY_UNRESOLVED', 'fields': rows,
            'scope': 'MATCH_VERIFIED applies only to reported scalar/sentinel values, never full type equivalence'}


def inspect(source, destination, primary, destination_type):
    if not source.IsValidObject or not destination.IsValidObject:
        raise ValueError('Invalid documents')
    if source.Equals(destination) or destination.Equals(source): raise ValueError('Distinct documents required')
    if source.IsModifiable or destination.IsModifiable: raise ValueError('Open transaction blocks inspection')
    if not isinstance(primary,DB.ViewPlan) or not primary.Document.Equals(source) or primary.IsTemplate or primary.ViewType!=DB.ViewType.FloorPlan or primary.GetPrimaryViewId()!=DB.ElementId.InvalidElementId:
        raise ValueError('Explicit source primary FloorPlan required')
    if not destination_type.Document.Equals(destination) or not isinstance(destination_type,DB.ViewFamilyType) or destination_type.ViewFamily!=DB.ViewFamily.FloorPlan:
        raise ValueError('Explicit destination FloorPlan type required')
    source_type_id=primary.GetTypeId()
    source_type=source.GetElement(source_type_id)
    deadline=time.time()+30
    documents=[]
    for role,doc in [('SOURCE',source),('DESTINATION',destination)]:
        documents.append({'role':role,'session_token':uuid.uuid4().hex,'path':text(doc.PathName),
                          'title':text(doc.Title),'runtime_class':text(doc.GetType().FullName),
                          'native_distinctness_verified':True,'modified':bool(doc.IsModified),
                          'stable_file_identity':'UNRESOLVED'})
    a=type_observation(source,source_type,deadline)
    b=type_observation(destination,destination_type,deadline)
    return {'version':'PLEGTVOS_SCOPEBOX_TYPE_COMPARISON/1','status':'OBSERVED_WITH_DECLARED_LIMITATIONS',
            'mode':'READ_ONLY_TYPE_COMPARISON','documents':documents,'source_primary':identity(source,primary),
            'source_primary_type_id':text(source_type_id.Value),'source_type':a,'destination_type':b,
            'comparison':compare(a,b),'transaction_started':False,'lifecycle':[], 'created':None,
            'rollback':'NOT_REQUIRED','rollback_verified':None,'cleanup_verified':False,'errors':a['errors']+b['errors'],
            'copy_status':'COPY_NOT_ATTEMPTED','saved_to_disk':False,'retained':False,
            'snapshot_consistency':'NOT_VERIFIED','full_definition_equivalence':'NOT_VERIFIED'}
