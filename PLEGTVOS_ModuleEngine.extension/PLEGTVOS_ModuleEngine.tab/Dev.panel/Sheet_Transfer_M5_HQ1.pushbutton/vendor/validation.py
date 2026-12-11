"""Strict value contract. A serialized READY flag is never sufficient authority."""
import math
from plan import TransferPlan, canonical, graph, MAX_BYTES
import revisions


def validate(candidate):
    if not isinstance(candidate, TransferPlan) or len(candidate.serialized) > MAX_BYTES:
        raise ValueError('Bounded immutable TransferPlan required')
    p = candidate.data
    if canonical(p) != candidate.serialized or p.get('schema') != 'PLEGTVOS_BULK_TRANSFER_PLAN/1':
        raise ValueError('Noncanonical or unsupported plan')
    if p.get('preflight_eligible') is not True or p.get('blockers') or p.get('unsupported') or p.get('collisions') or p.get('discovery_errors'):
        raise ValueError('Plan contains unresolved preflight requirements')
    g = p['graph']; rebuilt = graph(g['nodes'], g['edges'])
    if rebuilt != g or g['errors']:
        raise ValueError('Graph order, identity or completeness invalid')
    nodes = dict((n['key'], n) for n in g['nodes'])
    revision_record = revisions.validate_record(p) if 'revision_integration' in p else None
    selected = p['selected_sheets']
    if not selected or selected != sorted(set(selected)):
        raise ValueError('Empty or duplicate sheet selection')
    if sorted(n['key'] for n in g['nodes'] if n['kind']=='sheet') != selected:
        raise ValueError('Selected sheet closure mismatch')
    edges = dict((k, []) for k in nodes)
    reverse = dict((k, []) for k in nodes)
    for a,b in g['edges']: edges[a].append(b); reverse[b].append(a)
    allowed = ('sheet','view','viewport','titleblock','level','view_family_type','titleblock_type','scope')
    numbers, names = set(), set()
    for key,n in nodes.items():
        kind=n['kind']
        if kind not in allowed or n.get('complete') is not True or n.get('blockers'):
            raise ValueError('Unsupported/incomplete content: '+key)
        if kind=='sheet':
            number=(n.get('number') or '').lower()
            if not number or number in numbers or n.get('placeholder') is not False:
                raise ValueError('Sheet placeholder/number conflict')
            numbers.add(number)
            if not ((revision_record is not None and n.get('revision_status') == revisions.STATUS)
                    or (revision_record is None and n.get('revision_status') == 'EMPTY_OBSERVED')):
                raise ValueError('Revision equivalence unresolved')
            for child_kind in ('viewport','titleblock'):
                if len([k for k in edges[key] if nodes[k]['kind']==child_kind])!=1:
                    raise ValueError('Unverified sheet layout')
        elif kind=='view':
            name=(n.get('name') or '').lower()
            if not name or name in names or n.get('view_type')!='FloorPlan' or n.get('template') is not False:
                raise ValueError('Unsupported view/name conflict')
            names.add(name)
            for field,expected in (('level','level'),('view_family_type','view_family_type')):
                target=n.get(field)
                if target not in edges[key] or nodes[target]['kind']!=expected:
                    raise ValueError('Missing level/type dependency')
            parent=n.get('parent')
            if parent and (parent not in edges[key] or nodes[parent]['kind']!='view'
                           or nodes[parent].get('parent') or key not in nodes[parent].get('children',[])):
                raise ValueError('Dependent parent mapping invalid')
            for child in n.get('children',[]):
                if child not in nodes or nodes[child].get('parent')!=key:
                    raise ValueError('Child closure missing')
            scope=n.get('scope')
            if scope and (scope not in edges[key] or nodes[scope]['kind']!='scope'):
                raise ValueError('Scope dependency mismatch')
            if len([k for k in reverse[key] if nodes[k]['kind']=='viewport'])!=1:
                raise ValueError('Missing/ambiguous view placement')
        elif kind=='viewport':
            views=[k for k in edges[key] if nodes[k]['kind']=='view']
            sheets=[k for k in reverse[key] if nodes[k]['kind']=='sheet']
            if len(views)!=1 or len(sheets)!=1 or n.get('view')!=views[0]:
                raise ValueError('Viewport mapping invalid')
            center=n.get('center')
            if not isinstance(center,list) or len(center)!=3 or any(isinstance(x,bool) or not isinstance(x,(int,float)) or math.isnan(x) or math.isinf(x) for x in center):
                raise ValueError('Viewport finite sheet-space position required')
        elif kind=='titleblock':
            if len(reverse[key])!=1 or nodes[reverse[key][0]]['kind']!='sheet':
                raise ValueError('Titleblock sheet ownership invalid')
            if len(edges[key])!=1 or nodes[edges[key][0]]['kind']!='titleblock_type':
                raise ValueError('Titleblock symbol dependency missing')
        elif kind=='scope':
            decisions=[r for r in p.get('decisions',[]) if r.get('key')==key]
            if len(decisions)!=1:raise ValueError('Missing/ambiguous scope decision')
            proposal=decisions[0].get('proposal',{})
            if proposal.get('complete') is not True or proposal.get('route') not in ('COPY_REQUIRED','REUSE_VERIFIED'):
                raise ValueError('Unqualified scope decision')
            if proposal['route']=='REUSE_VERIFIED' and not proposal.get('destination_unique_id'):
                raise ValueError('Reuse requires explicit destination scope identity')
        elif kind in ('level','view_family_type','titleblock_type'):
            mapping=p.get('proposed_destination_mappings',{}).get(key,{})
            if mapping.get('document')!='destination' or not mapping.get('unique_id'):
                raise ValueError('Explicit destination-owned mapping missing')
    return p, nodes, edges, reverse
