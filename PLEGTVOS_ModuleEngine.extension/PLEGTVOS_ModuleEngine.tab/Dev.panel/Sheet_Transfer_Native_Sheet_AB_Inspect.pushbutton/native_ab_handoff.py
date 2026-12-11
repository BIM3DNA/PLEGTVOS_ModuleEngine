# -*- coding: utf-8 -*-
"""File-backed A handoff with a CLR-owned live-document identity anchor.
No executable deserialization. Registry contains CLR values, never Python sessions.
"""
import os
import json
import hashlib
import time

KEY = 'PLEGTVOS.NativeSheetAB.LiveBaselines.v1'
MAX_BYTES = 8 * 1024 * 1024
MAX_AGE = 4 * 60 * 60


def root():
    base = os.environ.get('LOCALAPPDATA')
    if not base: raise ValueError('LOCALAPPDATA unavailable')
    return os.path.realpath(os.path.join(base,'PLEGTVOS','SheetTransfer','experiments','NATIVE_SHEET_AB'))


def registry():
    from System import AppDomain
    from System.Collections import Hashtable
    domain = AppDomain.CurrentDomain
    table = domain.GetData(KEY)
    if table is None:
        table = Hashtable()
        domain.SetData(KEY, table)
    if not isinstance(table, Hashtable): raise ValueError('Unexpected native baseline registry')
    return table


def path_check(path):
    path = os.path.realpath(path)
    folder = os.path.dirname(path)
    if (os.path.normcase(os.path.dirname(folder)) != os.path.normcase(root())
            or not os.path.basename(folder).startswith('A_AFTER_SHEET-')
            or os.path.basename(path) != 'report.json'):
        raise ValueError('Select report.json from an approved Snapshot A directory')
    return path


def read_json(path):
    with open(path,'rb') as f:data=f.read(MAX_BYTES+1)
    if len(data)>MAX_BYTES: raise ValueError('Baseline exceeds bounded size')
    # Duplicate keys and excessive nesting reject rather than change meaning.
    def pairs(items):
        result={}
        for k,v in items:
            if k in result: raise ValueError('Duplicate JSON key')
            result[k]=v
        return result
    depth=0;quoted=False;escape=False
    for c in bytearray(data):
        if quoted:
            if escape:escape=False
            elif c==92:escape=True
            elif c==34:quoted=False
        elif c==34:quoted=True
        elif c in (123,91):
            depth+=1
            if depth>32:raise ValueError('Baseline nesting exceeds limit')
        elif c in (125,93):depth-=1
    value=json.loads(data.decode('ascii'),object_pairs_hook=pairs,
                     parse_constant=lambda x:reject('Nonfinite JSON'))
    if not isinstance(value,dict):raise ValueError('Expected report object')
    return value,hashlib.sha256(data).hexdigest()


def reject(message):raise ValueError(message)


def validate(a,reader):
    if (a.get('version')!='PLEGTVOS_NATIVE_REVISION_AB/1' or a.get('phase')!='A_AFTER_SHEET'
            or a.get('complete') is not True or a.get('status')!='OBSERVED_WITH_DECLARED_LIMITATIONS'
            or a.get('viewport_count')!=0 or a.get('transaction_started') is not False
            or a.get('errors')!=[] or a.get('cleanup_verified') is not False):
        raise ValueError('Incomplete/incompatible Snapshot A')
    coll=a.get('collection',{})
    rows=a.get('elements')
    if (coll.get('complete') is not True or coll.get('exhausted') is not True or coll.get('errors')!=[]
            or not isinstance(rows,list) or not 1<=len(rows)<=101
            or coll.get('processed')!=len(rows)-1 or reader.has_errors(rows)):
        raise ValueError('Incomplete baseline inventory')
    seen=set()
    for row in rows:
        ident=row.get('identity',{})
        v=ident.get('value',{})
        if ident.get('status')!='OBSERVED' or not v.get('unique_id') or not v.get('id') or not v.get('class'):
            raise ValueError('Invalid baseline element identity')
        if v['unique_id'] in seen:raise ValueError('Duplicate baseline identity')
        if v['class']=='Autodesk.Revit.DB.Viewport':raise ValueError('A already contains a viewport')
        seen.add(v['unique_id'])
    if a.get('sheet',{}).get('unique_id') not in seen or len(a.get('titleblocks',[]))!=1:
        raise ValueError('Invalid baseline sheet/title block')
    if not a.get('session_token') or not a.get('revit_version') or not a.get('revit_build'):
        raise ValueError('Missing runtime identity')


def new_entry():
    from System.Collections import Hashtable
    return Hashtable()


def publish(path,a,doc,reader,reporting,code_hashes):
    path=path_check(path)
    parsed,digest=read_json(path);validate(parsed,reader)
    if parsed!=a:raise ValueError('Persisted A differs from captured A')
    table=registry();token=a['session_token']
    if table.ContainsKey(token):raise ValueError('Duplicate baseline token')
    if table.Count>=32:raise ValueError('Live baseline registry full; restart experiment session')
    metadata={'version':'PLEGTVOS_NATIVE_AB_HANDOFF/1','token':token,'report_sha256':digest,
              'sheet':a['sheet'],'revit_version':a['revit_version'],'revit_build':a['revit_build'],
              'created_epoch':time.time(),'code_hashes':code_hashes,'identity':'CLR_LIVE_DOCUMENT_REQUIRED'}
    mp=os.path.join(os.path.dirname(path),'handoff.json')
    reporting.write_new(mp,reporting.encode(metadata))
    _,mh=read_json(mp)
    entry=new_entry()
    for k,v in [('document',doc),('path',path),('report_hash',digest),('metadata_hash',mh),('used',False)]:entry[k]=v
    table.Add(token,entry)
    return metadata


def restore(path,doc,sheet,snapshot,reader,ack,code_hashes):
    path=path_check(path);a,digest=read_json(path);validate(a,reader)
    meta,mh=read_json(os.path.join(os.path.dirname(path),'handoff.json'))
    table=registry();token=a['session_token']
    if not table.ContainsKey(token):raise ValueError('No native live-document registration: old reports/restarts cannot resume')
    entry=table[token]
    if (entry['used'] or entry['path']!=path or entry['report_hash']!=digest or entry['metadata_hash']!=mh):
        raise ValueError('Consumed, relocated or tampered baseline')
    original=entry['document']
    if not original.IsValidObject or not original.Equals(doc) or not doc.Equals(original):
        raise ValueError('Different or closed native document')
    if (meta.get('version')!='PLEGTVOS_NATIVE_AB_HANDOFF/1' or meta.get('token')!=token
            or meta.get('report_sha256')!=digest or meta.get('code_hashes')!=code_hashes
            or not 0<=time.time()-meta.get('created_epoch',0)<=MAX_AGE):
        raise ValueError('Stale/incompatible baseline metadata or code')
    if (a['sheet']!=reader.identity(sheet) or not sheet.Document.Equals(doc)
            or a['revit_version']!=str(doc.Application.VersionNumber)
            or a['revit_build']!=str(doc.Application.VersionBuild)
            or a['document']['path']!=doc.PathName or a['document']['title']!=doc.Title):
        raise ValueError('Sheet/runtime/document metadata changed')
    session=snapshot.Session(doc,sheet,ack)
    session.a=a;session.token=token
    return session,{'path':path,'sha256':digest,'metadata_sha256':mh,'token':token,
                    'native_document_verified':True,'snapshot_consistency':'NOT_VERIFIED'}


def consume(token):
    registry()[token]['used']=True
