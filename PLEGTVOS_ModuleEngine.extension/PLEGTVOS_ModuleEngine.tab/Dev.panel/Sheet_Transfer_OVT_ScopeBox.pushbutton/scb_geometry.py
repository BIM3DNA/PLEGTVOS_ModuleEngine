# -*- coding: utf-8 -*-
"""Bounded axis-aligned scope geometry and explicit reuse policy. Units: internal feet."""
import math
import itertools
TOL=1e-6


def close(a,b):
    return len(a)==len(b) and all(abs(x-y)<=TOL for x,y in zip(a,b))


def finite(values):
    if any(math.isnan(x) or math.isinf(x) for x in values):raise ValueError('Nonfinite geometry/frame')


def box_signature(edges):
    if len(edges)!=12:raise ValueError('Scope geometry requires exactly 12 bounded straight edges')
    points=[]
    for edge in edges:
        if len(edge)!=2 or any(len(p)!=3 for p in edge):raise ValueError('Malformed edge')
        for p in edge:
            finite(p)
            if not any(close(p,q) for q in points):points.append(list(p))
    if len(points)!=8:raise ValueError('Scope geometry requires eight unique corners')
    lo=[min(p[i] for p in points) for i in range(3)];hi=[max(p[i] for p in points) for i in range(3)]
    if any(hi[i]-lo[i]<=TOL*10 for i in range(3)):raise ValueError('Degenerate scope extent')
    corners=sorted([list(p) for p in itertools.product(*[(lo[i],hi[i]) for i in range(3)])])
    if not all(any(close(p,q) for q in corners) for p in points):raise ValueError('Rotated/nonrectangular scope unsupported')
    indices=[]
    for edge in edges:
        pair=[]
        for p in edge:
            match=[i for i,q in enumerate(corners) if close(p,q)]
            if len(match)!=1:raise ValueError('Ambiguous scope corner')
            pair.append(match[0])
        if sum(abs(corners[pair[0]][i]-corners[pair[1]][i])>TOL for i in range(3))!=1:
            raise ValueError('Scope edge is not axis-aligned')
        indices.append(tuple(sorted(pair)))
    if len(set(indices))!=12:raise ValueError('Duplicate or missing scope edges')
    return {'corners':corners,'edges':[list(p) for p in sorted(indices)],'shape':'AXIS_ALIGNED_RECTANGULAR_PRISM'}


def equivalent(a,b):
    return a['shape']==b['shape'] and a['edges']==b['edges'] and len(a['corners'])==8 and len(b['corners'])==8 and all(close(p,q) for p,q in zip(a['corners'],b['corners']))


def require_frames(a,b):
    for frame in (a,b):
        if len(frame)!=4 or any(len(v)!=3 for v in frame):raise ValueError('Unknown coordinate frame')
        for v in frame:finite(v)
        axes=frame[:3]
        for i in range(3):
            for j in range(3):
                if abs(sum(axes[i][k]*axes[j][k] for k in range(3))-(1 if i==j else 0))>TOL:
                    raise ValueError('Non-rigid coordinate frame')
        x,y,z=axes
        determinant=x[0]*(y[1]*z[2]-y[2]*z[1])-x[1]*(y[0]*z[2]-y[2]*z[0])+x[2]*(y[0]*z[1]-y[1]*z[0])
        if abs(determinant-1)>TOL:raise ValueError('Mirrored frame unsupported')
    if not all(close(x,y) for x,y in zip(a,b)):raise ValueError('Different project coordinate frames; no implicit transform')


def choose_existing(source,rows):
    ids=[r['unique_id'] for r in rows]
    if any(not x for x in ids) or len(ids)!=len(set(ids)):raise ValueError('Duplicate scope identities')
    same_name=[r for r in rows if r['name'].lower()==source['name'].lower()]
    same_geometry=[r for r in rows if equivalent(r['geometry'],source['geometry'])]
    if not same_name and not same_geometry:return None
    if len(same_name)!=1 or len(same_geometry)!=1 or same_name[0]['unique_id']!=same_geometry[0]['unique_id']:
        raise ValueError('Conflicting or ambiguous destination scope; name alone is insufficient')
    return same_name[0]
