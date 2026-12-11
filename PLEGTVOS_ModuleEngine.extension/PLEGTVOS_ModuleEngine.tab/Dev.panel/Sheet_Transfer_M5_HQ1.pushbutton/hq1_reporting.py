"""Bounded exclusive evidence writes to the HQ1 experiment directory only."""
import os
import json
import tempfile
import r1_reporting as safety
from inspect31_report import write_new
from native_revision_compare import OutputGuard


def root():
    base=os.environ.get('LOCALAPPDATA')
    if not base or not os.path.isabs(base) or base.startswith('\\\\'): raise ValueError('Local report root required')
    return os.path.join(base,'PLEGTVOS','SheetTransfer','experiments','M5_HQ1')


def reserve():
    target=root();safety.check_path(target)
    if not os.path.isdir(target): os.makedirs(target)
    safety.check_path(target)
    return tempfile.mkdtemp(prefix='run-',dir=target)


def persist(directory,report):
    if os.path.normcase(os.path.dirname(os.path.abspath(directory)))!=os.path.normcase(root()):
        raise ValueError('HQ1 output outside approved run directory')
    safety.check_path(directory)
    payload=safety.encode(report)
    summary=dict((k,report.get(k,'NOT_VERIFIED')) for k in (
        'schema','status','mode','engine_status','operator_confirmed','transaction_started',
        'inner_committed','assimilation_attempted','rollback','rollback_verified','instruction',
        'retained','saved_to_disk','retention_authorized','bulk_execution_authorized',
        'revision_presentation_equivalence','opaque_support_semantic_equivalence','lifecycle','errors'))
    summary['engine_errors']=report.get('engine',{}).get('errors',[])[:4]
    summary['generated_by_class']={}
    for r in report.get('generated_identity_delta',[]):
        kind=r['class'];summary['generated_by_class'][kind]=summary['generated_by_class'].get(kind,0)+1
    summary['full_evidence']='report.json; API observations are not complete semantic fidelity'
    text=('M5 HQ1 - MANDATORY ROLLBACK ONLY\n'+json.dumps(summary,sort_keys=True,indent=2,
                ensure_ascii=True,allow_nan=False)).encode('ascii')
    if len(text)>64*1024: raise ValueError('HQ1 text report limit exceeded')
    class Guard(OutputGuard):
        def __init__(self): self.target=os.path.abspath(directory);self.root=root();self.handles=[]
    with Guard() as guard:
        guard.pin(directory)
        write_new(os.path.join(directory,'report.json'),payload)
        write_new(os.path.join(directory,'report.txt'),text)
    return os.path.join(directory,'report.json')
