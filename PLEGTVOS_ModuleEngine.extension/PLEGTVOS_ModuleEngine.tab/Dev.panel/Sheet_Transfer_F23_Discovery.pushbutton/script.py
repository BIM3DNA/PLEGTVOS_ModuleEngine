# -*- coding: utf-8 -*-
"""F2.3 read-only discovery. Development only; no automatic host execution."""
__title__ = 'F23 Definition\nDiscovery'
__doc__ = 'Read-only identity discovery. No transfer, transactions or cleanup verification.'


def main():
    import os
    import sys
    from pyrevit import forms, revit
    import discovery_wrapper as wrapper
    import definition_probe as probe
    import definition_ledger as ledger
    here=os.path.normcase(os.path.abspath(os.path.dirname(__file__)))
    for module in (wrapper,probe,ledger):
        if os.path.normcase(os.path.abspath(os.path.dirname(module.__file__)))!=here:
            forms.alert('Discovery stopped: helper loaded from an unexpected directory. Reload pyRevit.',title='F23 import mismatch')
            return
    def documents():
        return list(revit.doc.Application.Documents)
    def choose(docs,title):
        labels=[]
        for index,doc in enumerate(docs):
            labels.append(u'%s | %s | %s' % (index+1,doc.Title,doc.PathName or '[UNSAVED]'))
        selected=forms.SelectFromList.show(labels,title=title,multiselect=False)
        return docs[labels.index(selected)] if selected is not None else None
    try:
        runtime={'python':sys.version,'revit_build':'UNAVAILABLE'}
        if revit.doc is not None:
            runtime['revit_build']=wrapper.text_type(revit.doc.Application.VersionBuild)
        report=wrapper.execute(documents if revit.doc is not None else lambda:[],
                               choose,probe.inspect_pair,runtime)
    except Exception as exc:
        import traceback
        report={'version':wrapper.VERSION,'status':'ERROR','reason':'RUNTIME_CONTEXT_FAILED',
                'cleanup_verified':False,'runtime':{'python':sys.version},
                'errors':[{'stage':'runtime_context','exception_type':type(exc).__name__,
                           'traceback':wrapper.text_type(traceback.format_exc())[:8192]}]}
    try:
        folder=wrapper.export(report)
        forms.alert(u'READ-ONLY DISCOVERY\nStatus: %s\ncleanup_verified=false\nReports: %s' %
                    (report['status'],folder),title='F23 discovery result')
    except Exception as exc:
        forms.alert(u'F23 REPORT EXPORT FAILED\n%s\nNo cleanup/invariance verification is claimed.' %
                    wrapper.text_type(exc),title='F23 report failure')


if __name__=='__main__':main()
