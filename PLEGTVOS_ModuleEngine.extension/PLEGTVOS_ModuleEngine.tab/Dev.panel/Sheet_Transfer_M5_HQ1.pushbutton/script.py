# -*- coding: utf-8 -*-
__title__='M5 HQ1\nROLLBACK ONLY'
__doc__='One-sheet integrated M5 observation. Exact disposable fixtures. Mandatory rollback. No saving.'
__persistentengine__=True
import os
import sys
import traceback
import System
from pyrevit import forms
import hq1_loader


class Cancelled(Exception): pass


class Choice(forms.TemplateListItem):
    @property
    def name(self): return self.item[0]


def choose(rows,title):
    item=forms.SelectFromList.show([Choice(r) for r in rows],title=title,multiselect=False,
                                  button_name='Select explicitly')
    if item is None: raise Cancelled()
    return item[1]


def main():
    modules=None;directory=None;report=None
    try:
        if os.path.normcase(os.path.dirname(hq1_loader.__file__))!=os.path.normcase(os.path.dirname(__file__)):
            raise ValueError('HQ1 loader origin mismatch; restart/intervention required')
        modules=hq1_loader.load(os.path.dirname(__file__))
        output=modules['hq1_reporting'];report=modules['hq1_runner'].empty();directory=output.reserve()
        native=modules['hq1_adapter'];api=modules['consolidated_revit'];DB=api.DB;contract=modules['hq1_contract']
        documents=native.open_documents(__revit__.Application);selected=[]
        for role in ('source','destination'):
            rows=[(u'{0} | {1}'.format(d.Title,d.PathName),d) for d in documents
                  if os.path.normcase(api.text_type(d.PathName))==os.path.normcase(contract.FIXTURES[role])]
            if len(rows)!=1: raise ValueError('Exactly one open allowlisted '+role+' required')
            selected.append(choose(rows,'HQ1 explicitly select '+role))
        source,destination=selected
        contract.documents(dict((r,api.document_state(d)) for r,d in zip(('source','destination'),selected)),
                           api.same_document(source,destination))
        def select(doc,cls,label,predicate):
            rows=[(u'{0} | {1}'.format(api.name(e),e.Id.Value),e) for e in api.collect(doc,cls=cls,cap=2000) if predicate(e)]
            if not rows: raise ValueError('No eligible '+label)
            return choose(sorted(rows,key=lambda r:r[0]),'HQ1 '+label)
        sheet=select(source,DB.ViewSheet,'HQ1-001 source sheet',lambda e:e.SheetNumber==contract.SHEET_NUMBER and not e.IsPlaceholder)
        typ=select(destination,DB.ViewFamilyType,'destination FloorPlan type',lambda e:e.ViewFamily==DB.ViewFamily.FloorPlan)
        level=select(destination,DB.Level,'destination Level',lambda e:True)
        symbol=select(destination,DB.FamilySymbol,'destination A1 metric title block',
            lambda e:e.Category is not None and e.Category.Id==DB.ElementId(DB.BuiltInCategory.OST_TitleBlocks))
        revision=select(destination,DB.Revision,'independently created destination revision',lambda e:True)
        provenance=forms.ask_for_string(default='',title='HQ1 independent fixture provenance',prompt=
            'Record how each RVT, revision and numbering sequence was independently created. '
            'Do not use Save As copies. Identify any common project-template/title-block ancestry. '
            'This statement is recorded evidence, not automated proof.')
        if not provenance: raise Cancelled()
        def begin(candidate):
            return forms.ask_for_string(default='',title='BEGIN HQ1 - mandatory rollback',prompt=
                'Source: '+contract.FIXTURES['source']+'\nDestination: '+contract.FIXTURES['destination']+
                '\nConfirm independently authored DISPOSABLE files and revision resources. '
                'Native M5 copying, sheet/viewport creation and assignment of the selected existing revision. '
                'Known opaque support is observation only. All changes must roll back. No saving or retention.\n'
                'Plan: '+candidate.sha256+'\nType exactly: '+contract.ACK)
        with forms.ProgressBar(title='HQ1 mandatory rollback: {value} / {max_value}',cancellable=True) as progress:
            host=native.Host(source,destination,sheet,typ,level,symbol,revision,begin,provenance,
                cancelled=lambda:bool(progress.cancelled),
                progress=lambda phase,count:progress.update_progress(count,7))
            report=modules['hq1_runner'].run(host)
    except Cancelled:
        if report is not None: report['status']='CANCELLED'
    except Exception:
        if report is not None: report['errors'].append({'stage':'selection_or_loading','traceback':traceback.format_exc()[-16000:]})
        else: forms.alert('HQ1 failed before any transaction.\n'+traceback.format_exc()[-8000:])
    finally:
        if report is not None and directory is not None:
            report['runtime']={'engine':sys.version,'revit_version':str(__revit__.Application.VersionNumber),
                'revit_build':str(__revit__.Application.VersionBuild),'button_path':os.path.dirname(__file__),
                'dotnet':str(System.Environment.Version)}
            report['loaded_hashes']=dict((n,getattr(m,'_hq1_verified_sha256',None)) for n,m in modules.items())
            report['package_manifest_sha256']=hq1_loader.fingerprint()
            try:
                path=modules['hq1_reporting'].persist(directory,report)
                forms.alert('HQ1: '+report['status']+'\n'+path+'\n'+report.get('instruction','No transfer authorization.'))
            except Exception:
                forms.alert('HQ1 REPORT FAILURE. DO NOT SAVE. Preserve run directory and output.\n'+
                            directory+'\n'+traceback.format_exc()[-8000:])


if __name__=='__main__': main()
