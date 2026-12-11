# -*- coding: utf-8 -*-
"""M4 value-only planning. No executor, UI, filesystem or Revit imports."""
import hashlib
import json
from collections import namedtuple

MAX_NODES = 20000
MAX_EDGES = 40000
MAX_BYTES = 32 * 1024 * 1024


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=True, allow_nan=False)


class TransferPlan(namedtuple('_TransferPlan', 'serialized')):
    __slots__ = ()

    @property
    def data(self):
        return json.loads(self.serialized)

    @property
    def sha256(self):
        return hashlib.sha256(self.serialized.encode('ascii')).hexdigest()


def graph(nodes, edges):
    """Dependencies point from consumer to prerequisite; return prerequisite-first order."""
    if len(nodes) > MAX_NODES or len(edges) > MAX_EDGES:
        raise ValueError('GRAPH_RESOURCE_LIMIT')
    indexed, errors = {}, []
    for node in nodes:
        key = node.get('key')
        if (not key or not node.get('unique_id') or node.get('document') != 'source'
                or key != 'source:' + node['unique_id']):
            errors.append('INVALID_NODE_IDENTITY')
            continue
        if key in indexed and canonical(indexed[key]) != canonical(node):
            errors.append('AMBIGUOUS_NODE:' + key)
        indexed[key] = node
    pairs = sorted(set(tuple(e) for e in edges))
    needed = dict((k, set()) for k in indexed)
    consumers = dict((k, set()) for k in indexed)
    for consumer, prerequisite in pairs:
        if consumer not in indexed or prerequisite not in indexed:
            errors.append('MISSING_DEPENDENCY:' + consumer + ':' + prerequisite)
        else:
            needed[consumer].add(prerequisite)
            consumers[prerequisite].add(consumer)
    ready = sorted(k for k in needed if not needed[k])
    order = []
    while ready:
        layer, ready = ready, []
        for key in layer:
            order.append(key)
            for consumer in sorted(consumers[key]):
                needed[consumer].discard(key)
                if not needed[consumer]:
                    ready.append(consumer)
        ready = sorted(set(ready))
    if len(order) != len(indexed):
        errors.append('DEPENDENCY_CYCLE')
    return {'nodes': [indexed[k] for k in sorted(indexed)],
            'edges': [list(p) for p in pairs], 'order': order,
            'errors': sorted(set(errors))}


def build(discovery, selected, mappings=None, cancelled=False):
    """Mappings are proposals, never compatibility certificates or execution authority."""
    mappings = mappings or {}
    blockers = []
    selected = list(selected)
    if not selected or len(set(selected)) != len(selected):
        blockers.append('EMPTY_OR_DUPLICATE_SELECTION')
    selected = sorted(set(selected))
    if cancelled:
        blockers.append('CANCELLED')
    if discovery.get('complete') is not True:
        blockers.append('DISCOVERY_INCOMPLETE')
    if discovery.get('distinct_native_documents') is not True:
        blockers.append('DOCUMENT_IDENTITY_UNVERIFIED')
    all_nodes = discovery.get('nodes', [])
    all_edges = discovery.get('edges', [])
    full = graph(all_nodes, all_edges)
    blockers.extend(full['errors'])
    index = dict((n['key'], n) for n in full['nodes'])
    adjacency = {}
    for a, b in full['edges']:
        adjacency.setdefault(a, []).append(b)
    closure, pending = set(), list(selected)
    while pending:
        key = pending.pop()
        if key in closure:
            continue
        closure.add(key)
        pending.extend(adjacency.get(key, []))
        pending.extend(index.get(key, {}).get('children', []))
    nodes = [index[k] for k in sorted(closure) if k in index]
    for key in sorted(closure):
        if key not in index:
            blockers.append('MISSING_CLOSURE_NODE:' + key)
    for key in selected:
        if key not in index or index[key].get('kind') != 'sheet':
            blockers.append('MISSING_SELECTED_SHEET:' + key)
    subgraph = graph(nodes, [e for e in full['edges'] if e[0] in closure])
    blockers.extend(subgraph['errors'])
    placements_by_view = {}
    for a, b in subgraph['edges']:
        if index.get(a, {}).get('kind') == 'viewport':
            placements_by_view.setdefault(b, []).append(a)
    destination = discovery.get('destination_catalog', {})
    numbers = set(s.lower() for s in destination.get('sheet_numbers', []))
    names = set(s.lower() for s in destination.get('view_names', []))
    seen_numbers, seen_names = set(), set()
    decisions, unsupported, collisions = [], [], []
    counts = {'primary_copies': 0, 'dependent_duplicates': 0,
              'sheets': 0, 'viewports': 0, 'scope_decisions': 0}
    for n in nodes:
        key, kind = n['key'], n['kind']
        reasons = list(n.get('blockers', []))
        if n.get('complete') is not True:
            reasons.append('READ_COVERAGE_INCOMPLETE')
        if kind == 'sheet':
            counts['sheets'] += 1
            number = (n.get('number') or '').lower()
            if not number or number in numbers or number in seen_numbers:
                collisions.append({'key': key, 'field': 'sheet_number', 'value': number})
            seen_numbers.add(number)
            if n.get('placeholder') is not False:
                reasons.append('PLACEHOLDER_OR_UNKNOWN')
            if n.get('viewport_count') != 1 or n.get('titleblock_count') != 1:
                reasons.append('LAYOUT_NOT_YET_VERIFIED')
            if n.get('revision_status') != 'EMPTY_OBSERVED':
                reasons.append('REVISION_CONTENT_EQUIVALENCE_NOT_VERIFIED')
        elif kind == 'view':
            name = (n.get('name') or '').lower()
            if not name or name in names or name in seen_names:
                collisions.append({'key': key, 'field': 'view_name', 'value': name})
            seen_names.add(name)
            if n.get('view_type') != 'FloorPlan' or n.get('template') is not False:
                reasons.append('UNSUPPORTED_VIEW_TYPE_OR_TEMPLATE')
            if not n.get('level') or not n.get('view_family_type'):
                reasons.append('MISSING_LEVEL_OR_VIEW_FAMILY_TYPE')
            for field, expected_kind in (('level', 'level'), ('view_family_type', 'view_family_type'),
                                         ('parent', 'view'), ('scope', 'scope')):
                target = n.get(field)
                if target and (index.get(target, {}).get('kind') != expected_kind
                               or target not in adjacency.get(key, [])):
                    reasons.append('DECLARED_DEPENDENCY_MISMATCH:' + field)
            for child in n.get('children', []):
                if index.get(child, {}).get('parent') != key:
                    reasons.append('PARENT_CHILD_RELATIONSHIP_UNVERIFIED')
            placements = placements_by_view.get(key, [])
            if len(placements) != 1:
                reasons.append('MISSING_OR_AMBIGUOUS_SELECTED_VIEWPORT')
            if n.get('parent'):
                parent = index.get(n['parent'], {})
                if key not in parent.get('children', []):
                    reasons.append('PARENT_CHILD_RELATIONSHIP_UNVERIFIED')
            route = 'AS_DEPENDENT' if n.get('parent') else 'NATIVE_COPY_REQUIRED'
            counts['dependent_duplicates' if n.get('parent') else 'primary_copies'] += 1
            decisions.append({'key': key, 'route': route, 'fallback': 'DISABLED'})
        elif kind == 'viewport':
            counts['viewports'] += 1
        elif kind == 'scope':
            counts['scope_decisions'] += 1
            proposal = discovery.get('scope_proposals', {}).get(key, {})
            if proposal.get('complete') is True and proposal.get('route') in ('COPY_REQUIRED', 'REUSE_VERIFIED'):
                decisions.append({'key': key, 'proposal': proposal})
            else:
                decisions.append({'key': key, 'route': 'UNRESOLVED_COPY_OR_REUSE',
                                  'required': 'unique compatible geometry AND coordinate frames'})
                reasons.append('SCOPE_GEOMETRY_AND_FRAME_QUALIFICATION_REQUIRED')
        elif kind in ('level', 'view_family_type', 'titleblock_type'):
            proposed = mappings.get(key)
            if not isinstance(proposed, dict) or proposed.get('document') != 'destination' or not proposed.get('unique_id'):
                reasons.append('DESTINATION_MAPPING_REQUIRED')
            # A proposed mapping cannot prove type/level compatibility.
            reasons.append('DESTINATION_COMPATIBILITY_NOT_VERIFIED')
        elif kind not in ('titleblock',):
            reasons.append('UNSUPPORTED_OR_UNRESOLVED_CONTENT')
        if reasons:
            unsupported.append({'key': key, 'reasons': sorted(set(reasons))})
            blockers.extend(key + ':' + r for r in reasons)
    if collisions:
        blockers.append('DESTINATION_OR_SELECTED_NAME_COLLISION')
    result = {
        'schema': 'PLEGTVOS_BULK_TRANSFER_PLAN/1',
        'documents': discovery.get('documents'), 'selected_sheets': selected,
        'graph': subgraph, 'decisions': decisions,
        'proposed_destination_mappings': mappings,
        'unsupported': unsupported, 'collisions': collisions,
        'estimated_operations': counts, 'blockers': sorted(set(blockers)),
        'discovery_errors': discovery.get('errors', []),
        'preflight_eligible': not blockers, 'execution_authorized': False,
        'execution_status': 'NOT_IMPLEMENTED_M4_READ_ONLY',
        'warnings': ['SNAPSHOT_CONSISTENCY_NOT_VERIFIED', 'NO_FULL_FIDELITY_CLAIM'],
        'verification_required': ['document continuity', 'owned type and level mappings',
            'source stability', 'native content equivalence', 'scope XYZ and frames',
            'parent relationships', 'viewport view/sheet identities and XY placement',
            'bounded inventory delta', 'post-commit revalidation'],
        'future_transaction_strategy': 'one destination group; checked inner commit; '
            'complete verification; separate retention confirmation; checked assimilation; '
            'rollback on pre-assimilation failure/cancel; uncertain cleanup CRITICAL',
        'saved_to_disk': False, 'cleanup_verified': False}
    raw = canonical(result)
    if len(raw) > MAX_BYTES:
        raise ValueError('PLAN_PAYLOAD_LIMIT')
    return TransferPlan(raw)
