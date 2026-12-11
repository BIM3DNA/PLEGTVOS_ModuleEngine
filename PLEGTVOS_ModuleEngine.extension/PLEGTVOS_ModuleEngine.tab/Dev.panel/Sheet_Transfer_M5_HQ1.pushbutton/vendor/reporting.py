"""Bounded value reporting; no model or filesystem operations."""
from plan import canonical, MAX_BYTES


def serialize(report, reserve=0):
    raw=canonical(report)
    if len(raw)+reserve>MAX_BYTES:raise ValueError('Execution report resource limit')
    return raw


def counts(report):
    result={}
    for phase in ('resolve','primary','dependent','scope','scope_assignment','sheet','titleblock','viewport'):
        rows=[r for r in report['operations'] if r['phase']==phase]
        result[phase]={'attempted':len(rows),'verified':sum(r['state']=='VERIFIED' for r in rows),
                      'created_observed':sum(r.get('created') is True for r in rows),
                      'retained_verified':sum(r['state']=='VERIFIED' for r in rows) if report['status']=='RETAINED' else 0}
    result['scope']['reused_verified']=sum(r['phase']=='scope' and r['state']=='VERIFIED' and r.get('created') is False for r in report['operations'])
    return result
