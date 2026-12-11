# -*- coding: utf-8 -*-
"""Read-only native scope identity/geometry readers; no broad document iteration."""
import time
from Autodesk.Revit import DB
from consolidated_reporting import text_type
from consolidated_geometry import box_signature,require_frames,choose_existing


def xyz(v):return [v.X,v.Y,v.Z]


def frame(doc):
    t=doc.ActiveProjectLocation.GetTotalTransform()
    try:return [xyz(t.BasisX),xyz(t.BasisY),xyz(t.BasisZ),xyz(t.Origin)]
    finally:t.Dispose()


def describe(doc,element):
    if element is None or not element.IsValidObject or not element.Document.Equals(doc):raise ValueError('Scope identity missing/foreign')
    if element.Category is None or element.Category.Id!=DB.ElementId(DB.BuiltInCategory.OST_VolumeOfInterest):raise ValueError('Expected OST_VolumeOfInterest')
    if element.GroupId!=DB.ElementId.InvalidElementId or element.AssemblyInstanceId!=DB.ElementId.InvalidElementId or element.Pinned:
        raise ValueError('Grouped/assembled/pinned scope unsupported')
    options=DB.Options();geometry=None;iterator=None
    edges=[];deadline=time.time()+10
    try:
        geometry=element.get_Geometry(options)
        if geometry is None:raise ValueError('Scope geometry unavailable')
        iterator=geometry.GetEnumerator()
        while iterator.MoveNext():
            if len(edges)>=12 or time.time()>deadline:raise ValueError('Scope geometry bound exceeded')
            line=iterator.Current
            if not isinstance(line,DB.Line) or not line.IsBound:raise ValueError('Only direct bounded Line scope geometry supported')
            edges.append([xyz(line.GetEndPoint(0)),xyz(line.GetEndPoint(1))])
        if time.time()>deadline:raise ValueError('Scope geometry budget exceeded at exhaustion')
        return {'id':text_type(element.Id.Value),'unique_id':text_type(element.UniqueId),
                'name':text_type(DB.Element.Name.__get__(element)),
                'category':text_type(element.Category.Id.Value),'geometry':box_signature(edges)}
    finally:
        try:
            if iterator is not None and hasattr(iterator,'Dispose'):iterator.Dispose()
        finally:
            try:
                if geometry is not None:geometry.Dispose()
            finally:options.Dispose()


def assigned(doc,view):
    p=view.get_Parameter(DB.BuiltInParameter.VIEWER_VOLUME_OF_INTEREST_CROP)
    if p is None or p.StorageType!=DB.StorageType.ElementId:raise ValueError('Scope parameter unreadable')
    eid=p.AsElementId()
    if eid==DB.ElementId.InvalidElementId:return None
    return describe(doc,doc.GetElement(eid))


def inventory(doc,collect):
    return sorted([describe(doc,e) for e in collect(doc,category=DB.BuiltInCategory.OST_VolumeOfInterest,instances=True,cap=1000,collection_name='scope_boxes')],key=lambda r:r['unique_id'])


def plan(source,destination,view,collect):
    a,b=frame(source),frame(destination);require_frames(a,b)
    scope=assigned(source,view)
    if scope is None:raise ValueError('Dependent requires exactly one assigned scope box')
    rows=inventory(destination,collect)
    existing=choose_existing(scope,rows)
    return {'source':scope,'source_frame':a,'destination_frame':b,'destination_before':rows,
            'existing':existing,'route':'REUSE_VERIFIED' if existing else 'COPY_REQUIRED'}
