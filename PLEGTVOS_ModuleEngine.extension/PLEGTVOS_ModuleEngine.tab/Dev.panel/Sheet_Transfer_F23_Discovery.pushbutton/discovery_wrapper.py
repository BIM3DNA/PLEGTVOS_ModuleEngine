# -*- coding: utf-8 -*-
"""Selection/report orchestration only. No Revit imports or transfer path."""
import os
import json
import sys
import time
import uuid
import tempfile
import traceback
from definition_ledger import TOTAL_BYTES, ROW_CAP, ROW_BYTES, SECONDS
try:
    text_type = unicode
except NameError:
    text_type = str

VERSION = 'PLEGTVOS_F23_DISCOVERY/1'


def validate(doc):
    if not doc.IsValidObject: raise ValueError('INVALID_OR_CLOSED_DOCUMENT')
    if doc.IsFamilyDocument: raise ValueError('FAMILY_DOCUMENT_UNSUPPORTED')
    if doc.IsLinked: raise ValueError('LINKED_DOCUMENT_UNSUPPORTED')
    if doc.IsModifiable: raise ValueError('OPEN_TRANSACTION_UNSUPPORTED')


def same(a,b):
    forward,reverse = a.Equals(b),b.Equals(a)
    if forward not in (True,False) or reverse not in (True,False) or forward != reverse:
        raise ValueError('UNCERTAIN_RUNTIME_DOCUMENT_IDENTITY')
    return bool(forward)


def identity(doc,token):
    validate(doc)
    return {'session_document_token':token,'title':text_type(doc.Title),
            'path':text_type(doc.PathName),'runtime_identity_basis':'native Document.Equals',
            'file_identity':'NOT_ESTABLISHED'}


def brief(result):
    # Never export full element identity rows; keep aggregate discovery evidence.
    out=dict((k,v) for k,v in result.items() if k!='rows')
    rows=result.get('rows',[])
    out['partitions']=[{'class':c,'retained_count':sum(1 for r in rows if r['class']==c),
                        'exhausted':c in result.get('exhausted',[])} for c in result['classes']]
    out['identity_inventory_exhausted']=not result.get('errors') and all(p['exhausted'] for p in out['partitions'])
    out['coverage_status']='OBSERVED_WITH_DECLARED_LIMITATIONS' if out['identity_inventory_exhausted'] else 'INCOMPLETE'
    out['complete']=False
    out['cleanup_verified']=False
    out['unsupported_properties']='ALL_SEMANTIC_PROPERTIES_NOT_INSPECTED'
    out['unsupported_classes']='OUTSIDE_DECLARED_CLASS_FILTERS_NOT_INSPECTED'
    return out


def execute(documents,choose,probe,runtime):
    """documents() returns currently open documents; choose explicitly picks one."""
    started=time.time()
    report={'version':VERSION,'status':'CANCELLED','reason':'USER_CANCELLED',
            'cleanup_verified':False,'runtime':runtime,'errors':[],
            'limits':{'records_per_document':ROW_CAP,'bytes_per_record':ROW_BYTES,
                      'row_payload_bytes_per_document':TOTAL_BYTES,'seconds_per_document':SECONDS,
                      'combined_report_bytes':TOTAL_BYTES},
            'model_invariance':'NOT_VERIFIED','stage':'enumerate_open_documents'}
    try:
        choices=[]
        for doc in documents():
            try: validate(doc)
            except ValueError: continue
            choices.append(doc)
        if len(choices)<2:
            report.update(status='UNAVAILABLE',reason='FEWER_THAN_TWO_SUITABLE_OPEN_PROJECTS');return report
        report['stage']='select_source'
        source=choose(choices,'SOURCE - explicitly select open project (read-only)')
        if source is None:return report
        report['stage']='select_destination'
        destination=choose(choices,'DESTINATION - explicitly select a DIFFERENT open project (read-only)')
        if destination is None:return report
        report['stage']='validate_selected_documents'
        validate(source);validate(destination)
        opened=list(documents())
        if not any(same(source,d) for d in opened) or not any(same(destination,d) for d in opened):
            raise ValueError('SELECTED_DOCUMENT_NO_LONGER_OPEN')
        if same(source,destination):raise ValueError('SAME_DOCUMENT_REJECTED')
        source_token,destination_token=uuid.uuid4().hex,uuid.uuid4().hex
        report['source']=identity(source,source_token)
        report['destination']=identity(destination,destination_token)
        report['stage']='definition_discovery'
        result=probe(source,destination,source_token,destination_token)
        report['inventory']={key:brief(result[key]) for key in ('source','destination')}
        report['status']='OBSERVED_WITH_DECLARED_LIMITATIONS' if all(
            r['identity_inventory_exhausted'] for r in report['inventory'].values()) else 'INCOMPLETE'
        report['reason']='IDENTITY_ONLY_NO_CLEANUP_OR_INVARIANCE_VERIFICATION'
        report['stage']='discovery_finished'
    except Exception as exc:
        try: detail=text_type(traceback.format_exc())[:8192]
        except Exception: detail='UNPRINTABLE_EXCEPTION'
        report.update(status='ERROR',reason='SELECTION_OR_DISCOVERY_FAILED')
        report['errors'].append({'stage':report['stage'],'exception_type':type(exc).__name__,'traceback':detail})
    finally:
        report['elapsed_seconds']=time.time()-started
    return report


def encode_bounded(report):
    # ensure_ascii=False avoids IronPython's Python-2 ASCII encoder conversion issue.
    parts=[];size=0
    for chunk in json.JSONEncoder(ensure_ascii=False,sort_keys=True,allow_nan=False).iterencode(report):
        data=chunk.encode('utf-8');size+=len(data)
        if size>TOTAL_BYTES:raise ValueError('REPORT_PAYLOAD_LIMIT')
        parts.append(data)
    return b''.join(parts)


def export(report,base=None):
    local=base if base is not None else os.environ.get('LOCALAPPDATA')
    if not local:raise ValueError('LOCALAPPDATA_UNAVAILABLE')
    root=os.path.join(local,'PLEGTVOS','SheetTransfer','experiments','F23')
    if not os.path.isdir(root):os.makedirs(root)
    folder=tempfile.mkdtemp(prefix='run-',dir=root)
    try:
        data=encode_bounded(report)
        lines=[u'READ-ONLY DEFINITION DISCOVERY',u'Status: '+text_type(report['status']),
               u'cleanup_verified=false',u'Model invariance: NOT_VERIFIED',
               u'Property/category coverage: NOT_INSPECTED']
        for role in ('source','destination'):
            inv=report.get('inventory',{}).get(role)
            if inv:
                lines.append(u'%s: %s; records=%s; elapsed=%s' % (role,inv['coverage_status'],inv['processed'],inv['duration_seconds']))
                for p in inv['partitions']:
                    lines.append(u'  %s: retained=%s; exhausted=%s' % (p['class'],p['retained_count'],p['exhausted']))
                lines.append(u'  Read errors: '+text_type(inv.get('errors',[])))
        lines.append(u'Precise exception context and limits: report.json')
        readable=(u'\n'.join(lines)+u'\n').encode('utf-8')
        if len(data)+len(readable)>TOTAL_BYTES:raise ValueError('COMBINED_REPORT_PAYLOAD_LIMIT')
        for name,payload in (('report.json',data),('report.txt',readable)):
            path=os.path.join(folder,name)
            if os.path.exists(path):raise ValueError('REPORT_ALREADY_EXISTS')
            with open(path,'wb') as stream:stream.write(payload)
            with open(path,'rb') as stream:
                if stream.read()!=payload:raise IOError('REPORT_READBACK_MISMATCH')
        return folder
    except Exception as exc:
        # Preserve partial evidence. Caller must present export failure, not success.
        raise IOError('REPORT_EXPORT_FAILED ('+type(exc).__name__+'); partial evidence directory: '+folder)
