# -*- coding: utf-8 -*-
__title__ = 'M5 H1\nROLLBACK ONLY'
__doc__ = u'M5 H1 — Native Recreation Experiment (ROLLBACK ONLY). Disposable allowlisted fixtures only.'
__persistentengine__ = True
import os
import sys
import traceback
from pyrevit import forms
import h1_loader


class Cancelled(Exception): pass


class Choice(forms.TemplateListItem):
    @property
    def name(self): return self.item[0]


def choose(rows, title):
    selected = forms.SelectFromList.show([Choice(r) for r in rows], title=title,
                                          multiselect=False, button_name='Select explicitly')
    if selected is None: raise Cancelled()
    return selected[1]


def main():
    directory = None; report = {'version':'PLEGTVOS_M5_H1/2','status':'PREFLIGHT_FAILED',
        'retention_authorized':False,'bulk_execution_authorized':False,'saved_to_disk':False,
        'retained':False,'safe_omission':'NOT_VERIFIED','semantic_equivalence':'NOT_VERIFIED',
        'transaction_started':False,'rollback':'NOT_REQUIRED','rollback_verified':False,'errors':[]}
    modules = None
    try:
        if os.path.normcase(os.path.dirname(h1_loader.__file__)) != os.path.normcase(os.path.dirname(__file__)):
            raise ValueError('Unexpected H1 loader origin; restart pyRevit')
        modules = h1_loader.load(os.path.dirname(__file__))
        core, native, contract, output = [modules[n] for n in ('h1_core','h1_revit','h1_contract','h1_reporting')]
        directory = output.reserve()
        api = modules['m30_revit']; DB = api.DB
        docs = native.open_documents(__revit__.Application)
        chosen = []
        for role in ('source','destination'):
            rows = [(u'{0} | {1}'.format(d.Title,d.PathName),d) for d in docs
                    if os.path.normcase(api.text_type(d.PathName)) == os.path.normcase(contract.FIXTURES[role])]
            if len(rows)!=1: raise ValueError('Exactly one allowlisted open '+role+' required')
            chosen.append(choose(rows, 'H1: explicitly select '+role))
        source,destination = chosen
        contract.require_documents(api.document_state(source),api.document_state(destination),api.same_document(source,destination))
        def select(doc, cls, label, accept):
            values = api.collect(doc,cls=cls,cap=2000)
            rows = [(u'{0} | {1}'.format(api.name(v),v.Id.Value),v) for v in values if accept(v)]
            if not rows: raise ValueError('No eligible '+label)
            return choose(sorted(rows,key=lambda x:x[0]),'H1: '+label)
        sheet = select(source,DB.ViewSheet,'source H1-001 sheet',lambda e:not e.IsPlaceholder and e.SheetNumber==contract.SHEET_NUMBER)
        typ = select(destination,DB.ViewFamilyType,'destination FloorPlan type',lambda e:e.ViewFamily==DB.ViewFamily.FloorPlan)
        level = select(destination,DB.Level,'destination Level',lambda e:True)
        symbol = select(destination,DB.FamilySymbol,'destination A1 metric title-block type',
            lambda e:e.Category is not None and e.Category.Id==DB.ElementId(DB.BuiltInCategory.OST_TitleBlocks))
        mode = choose([(m,m) for m in modules['m30_core'].MODES], 'H1 mode (first host test: NORMAL)')
        def confirm(context):
            return forms.ask_for_string(default='',title=u'H1 BEGIN — mandatory rollback',
                prompt=('Source: '+contract.FIXTURES['source']+'\nDestination: '+contract.FIXTURES['destination']+
                    '\nConfirm these are new disposable H1 fixtures with no added annotations.\n'
                    'Create one temporary plan, sheet, title block and viewport; inspect unknown native support; '
                    'roll back everything. No saving or transfer acceptance.\nType exactly: '+contract.ACK))
        host = native.Host(source,destination,sheet,typ,level,symbol,confirm)
        report = core.run(host,modules['m30_core'],mode)
    except Cancelled:
        report['status']='CANCELLED'
    except Exception:
        report['errors'].append({'stage':'selection_or_initialization','traceback':traceback.format_exc()[-8000:]})
    finally:
        if modules is not None and directory is not None:
            report['runtime']={'engine':sys.version,'revit_version':str(__revit__.Application.VersionNumber),
                'revit_build':str(__revit__.Application.VersionBuild),'button_path':os.path.dirname(__file__),
                'pyrevit_version':'5.3 required; record actual session version in host acceptance'}
            report['loaded_hashes']=dict((n,getattr(m,'_h1_verified_sha256',None)) for n,m in modules.items())
            try:
                path=modules['h1_reporting'].persist(directory,report,modules['inspect31_report'].write_new,
                                                     modules['native_revision_compare'].OutputGuard)
                forms.alert('H1: '+report['status']+'\n'+path+'\nNo retention/bulk permission.\n'+report.get('instruction',''),title='H1 evidence')
            except Exception:
                forms.alert('H1 REPORT FAILURE. Preserve this output and run directory. Do not save.\n'+
                    str(directory)+'\n'+traceback.format_exc()[-8000:],title='H1 report failure')
        else:
            forms.alert('H1 did not start a transaction. Report directory unavailable.\n'+str(report),title='H1 stopped')


if __name__ == '__main__': main()
