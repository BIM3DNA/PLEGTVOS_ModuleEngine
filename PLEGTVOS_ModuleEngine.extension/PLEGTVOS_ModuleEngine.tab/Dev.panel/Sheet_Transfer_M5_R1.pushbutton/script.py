# -*- coding: utf-8 -*-
__title__ = 'M5 R1\nROLLBACK ONLY'
__doc__ = u'M5 R1 — Native Recreation Experiment (ROLLBACK ONLY). Disposable allowlisted fixtures only.'
__persistentengine__ = True
import os
import sys
import traceback
from pyrevit import forms
import r1_loader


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
    directory = None; report = {'version':'PLEGTVOS_M5_R1/1','status':'PREFLIGHT_FAILED',
        'retention_authorized':False,'bulk_execution_authorized':False,'saved_to_disk':False,
        'retained':False,'safe_omission':'NOT_VERIFIED','semantic_equivalence':'NOT_VERIFIED',
        'transaction_started':False,'rollback':'NOT_REQUIRED','rollback_verified':False,'errors':[],
        'revision_mapping':{'status':'NOT_VERIFIED'},'revision_assignment':{'status':'NOT_ATTEMPTED'},
        'native_automatic_membership_preserved':'NOT_VERIFIED',
        'revision_presentation_equivalence':'NOT_VERIFIED'}
    modules = None
    try:
        if os.path.normcase(os.path.dirname(r1_loader.__file__)) != os.path.normcase(os.path.dirname(__file__)):
            raise ValueError('Unexpected R1 loader origin; restart pyRevit')
        modules = r1_loader.load(os.path.dirname(__file__))
        core, native, contract, output = [modules[n] for n in ('r1_core','r1_revit','r1_contract','r1_reporting')]
        directory = output.reserve()
        api = modules['m30_revit']; DB = api.DB
        docs = native.open_documents(__revit__.Application)
        chosen = []
        for role in ('source','destination'):
            rows = [(u'{0} | {1}'.format(d.Title,d.PathName),d) for d in docs
                    if os.path.normcase(api.text_type(d.PathName)) == os.path.normcase(contract.FIXTURES[role])]
            if len(rows)!=1: raise ValueError('Exactly one allowlisted open '+role+' required')
            chosen.append(choose(rows, 'R1: explicitly select '+role))
        source,destination = chosen
        contract.require_documents(api.document_state(source),api.document_state(destination),api.same_document(source,destination))
        def select(doc, cls, label, accept):
            values = api.collect(doc,cls=cls,cap=2000)
            rows = [(u'{0} | {1}'.format(api.name(v),v.Id.Value),v) for v in values if accept(v)]
            if not rows: raise ValueError('No eligible '+label)
            return choose(sorted(rows,key=lambda x:x[0]),'R1: '+label)
        sheet = select(source,DB.ViewSheet,'source R1-001 sheet',lambda e:not e.IsPlaceholder and e.SheetNumber==contract.SHEET_NUMBER)
        typ = select(destination,DB.ViewFamilyType,'destination FloorPlan type',lambda e:e.ViewFamily==DB.ViewFamily.FloorPlan)
        level = select(destination,DB.Level,'destination Level',lambda e:True)
        symbol = select(destination,DB.FamilySymbol,'destination A1 metric title-block type',
            lambda e:e.Category is not None and e.Category.Id==DB.ElementId(DB.BuiltInCategory.OST_TitleBlocks))
        revision = select(destination,DB.Revision,'existing destination Revision (no definition creation)',lambda e:True)
        mode = choose([(m,m) for m in modules['m30_core'].MODES], 'R1 mode (first host test: NORMAL)')
        def confirm(context):
            return forms.ask_for_string(default='',title=u'R1 BEGIN — mandatory rollback',
                prompt=('Source: '+contract.FIXTURES['source']+'\nDestination: '+contract.FIXTURES['destination']+
                    '\nConfirm these are new disposable R1 fixtures with no added annotations.\n'
                    'Create one temporary plan, sheet, title block and viewport; inspect unknown native support; '
                    'record native membership BEFORE assigning the explicitly selected existing destination revision.\n'
                    'Destination revision: '+context['revision_contract']['destination']['id']+' | '+
                    context['revision_contract']['signature']['Description']+'\n'
                    'roll back everything. No saving or transfer acceptance.\nType exactly: '+contract.ACK))
        host = native.Host(source,destination,sheet,typ,level,symbol,revision,confirm)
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
            report['loaded_hashes']=dict((n,getattr(m,'_r1_verified_sha256',None)) for n,m in modules.items())
            try:
                path=modules['r1_reporting'].persist(directory,report,modules['inspect31_report'].write_new,
                                                     modules['native_revision_compare'].OutputGuard)
                forms.alert('R1: '+report['status']+'\n'+path+'\nNo retention/bulk permission.\n'+report.get('instruction',''),title='R1 evidence')
            except Exception:
                forms.alert('R1 REPORT FAILURE. Preserve this output and run directory. Do not save.\n'+
                    str(directory)+'\n'+traceback.format_exc()[-8000:],title='R1 report failure')
        else:
            forms.alert('R1 did not start a transaction. Report directory unavailable.\n'+str(report),title='R1 stopped')


if __name__ == '__main__': main()
