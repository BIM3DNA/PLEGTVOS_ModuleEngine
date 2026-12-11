# -*- coding: utf-8 -*-
"""Development-only discovery entry point; call only in a valid Revit API context.
No UI registration, model writes, transactions or automatic execution.
This is NOT a cleanup verifier: category/property coverage is explicitly incomplete.
"""
from Autodesk.Revit import DB
from definition_ledger import Ledger
try:
    text_type = unicode
except NameError:
    text_type = str


def inspect_document(doc, document_token, role):
    # Overlapping classes are intentionally avoided: ElementType census includes TextNoteType.
    classes = (DB.GraphicsStyle, DB.ElementType, DB.LinePatternElement, DB.FillPatternElement, DB.Material)
    names = [text_type(c.__name__) for c in classes]
    ledger = Ledger(document_token, role, names)
    counts = {}
    for cls in classes:
        collector = None
        try:
            collector = DB.FilteredElementCollector(doc).OfClass(cls)
            def read(item):
                actual = text_type(item.GetType().FullName)
                counts[actual] = counts.get(actual, 0) + 1
                # Identity census only: no semantic coverage claim. Use a separate
                # property-coverage gate below rather than fabricate signatures.
                return {'id':text_type(item.Id.Value), 'uid':text_type(item.UniqueId),
                        'class':text_type(cls.__name__), 'actual_class':actual,
                        'category_id':text_type(item.Category.Id.Value) if item.Category else None,
                        'properties':{'profile':'IDENTITY_ONLY'}, 'properties_complete':True}
            ledger.consume(text_type(cls.__name__), collector.GetElementIterator(), read)
        except Exception:
            ledger.exception('collector_setup', text_type(cls.__name__))
            ledger.fail('COLLECTOR_EXCEPTION')
        finally:
            if collector is not None:
                try: collector.Dispose()
                except Exception:
                    ledger.exception('collector_dispose', text_type(cls.__name__))
                    ledger.fail('COLLECTOR_DISPOSAL_EXCEPTION')
        if ledger.errors: break
    # Discovery has no host-validated snapshot consistency guard or property readers.
    result = ledger.result(snapshot_stable=False)
    result.update({'kind':'IDENTITY_DISCOVERY_ONLY', 'actual_class_counts':counts,
                   'property_coverage':'NOT_INSPECTED', 'category_tree':'NOT_INSPECTED',
                   'other_model_elements':'NOT_INSPECTED', 'cleanup_verified':False})
    return result


def inspect_pair(source, destination, source_token, destination_token):
    if not source.IsValidObject or not destination.IsValidObject:
        raise ValueError('Invalid document')
    if source.Equals(destination) or destination.Equals(source) or source_token == destination_token:
        raise ValueError('Distinct runtime documents and session tokens required')
    if source.IsModifiable or destination.IsModifiable:
        raise ValueError('Discovery requires no open model transaction')
    return {'source':inspect_document(source,source_token,'SOURCE'),
            'destination':inspect_document(destination,destination_token,'DESTINATION')}
