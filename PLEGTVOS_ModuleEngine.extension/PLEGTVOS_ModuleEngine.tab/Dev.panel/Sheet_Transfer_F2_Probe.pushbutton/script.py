# -*- coding: utf-8 -*-
__persistentengine__ = True
__title__ = "F2 Probe\nROLLBACK ONLY"
__doc__ = "EXPERIMENTAL: disposable saved destination only. Never retains a view or copied content."
from Autodesk.Revit import DB
from pyrevit import forms
import traceback
from f2_core import execute, validate_destination, MODES
from f2_revit import Host, document_state, collect, type_info, view_info, same_document
from f2_reporting import reserve_directory, write, text_type, final_confirmation_cancelled, summary

BANNER = u'EXPERIMENTAL F2 \u2014 DISPOSABLE DESTINATION ONLY'


class Choice(forms.TemplateListItem):
    @property
    def name(self): return self.item[0]


def choose(items, title):
    return forms.SelectFromList.show([Choice(x) for x in items], title=title,
                                     multiselect=False, button_name='Select explicitly')


def main():
    directory = reserve_directory()
    report = {'version': 'SHEET_TRANSFER_M2_F2/1', 'status': 'FAIL',
              'reason': 'CANCELLED_BEFORE_TRANSACTION', 'errors': [], 'lifecycle': []}
    host = None
    try:
        documents = []
        iterator = __revit__.Application.Documents.ForwardIterator()
        iterator.Reset()
        try:
            while iterator.MoveNext():
                doc = iterator.Current
                if doc.IsValidObject and not doc.IsFamilyDocument and not doc.IsLinked:
                    documents.append(doc)
                if len(documents) > 100: raise ValueError('Too many open documents')
        finally:
            if hasattr(iterator, 'Dispose'): iterator.Dispose()
        choices = []
        for index, doc in enumerate(documents):
            choices.append((u'{0}: {1} | {2}'.format(index + 1, doc.Title, doc.PathName or '[UNSAVED]'), doc))
        source = choose(choices, 'F2: select source for read-only before/after comparison')
        if not source: return
        report['source'] = document_state(source[1])
        destinations = [x for x in choices if not same_document(x[1], source[1])]
        destination = choose(destinations, 'F2: explicitly select a SAVED DISPOSABLE destination') if destinations else None
        if not destination:
            report['reason'] = 'NO_DESTINATION_OR_CANCELLED'
            return
        state = document_state(destination[1])
        report['destination'] = state
        # Structural eligibility first, then independent disposable acknowledgement.
        validate_destination(state, same_document(source[1], destination[1]), True)
        acknowledgement = forms.ask_for_string(default='', title='Disposable destination acknowledgement',
            prompt=u'{0}\n{1}\nType DISPOSABLE TEST COPY to acknowledge this exact destination.'.format(BANNER, state['path']))
        if acknowledgement != 'DISPOSABLE TEST COPY': return
        views = []
        for view in collect(source[1], cls=DB.ViewDrafting, cap=1000):
            if not view.IsTemplate:
                info = view_info(source[1], view)
                views.append((u'{0} | {1}'.format(info['name'], info['unique_id']), view))
        chosen_view = choose(sorted(views, key=lambda x: x[0]), 'F2: select ONE source drafting view') if views else None
        if not chosen_view:
            report['reason'] = 'NO_SOURCE_DRAFTING_VIEW_OR_CANCELLED'
            return
        report['source_view'] = view_info(source[1], chosen_view[1])
        types = []
        for typ in collect(destination[1], cls=DB.ViewFamilyType, cap=1000):
            if typ.ViewFamily == DB.ViewFamily.Drafting:
                info = type_info(destination[1], typ)
                types.append((u'{0} | {1}'.format(info['name'], info['unique_id']), typ))
        selected = choose(sorted(types, key=lambda x: x[0]), 'F2: select EXISTING destination DRAFTING type') if types else None
        if not selected:
            report['reason'] = 'NO_DESTINATION_DRAFTING_TYPE_OR_CANCELLED'
            return
        report['selected_type'] = type_info(destination[1], selected[1])
        mode = forms.SelectFromList.show(list(MODES), title='F2 mode (FIRST HOST TEST: NORMAL ONLY)', multiselect=False)
        if not mode: return
        host = Host(source[1], destination[1], chosen_view[1], selected[1], True, state, directory)
        confirmed = forms.alert(u'{0}\n\nDestination: {1}\nDrafting type: {2}\nMode: {3}\n\n'
            u'This probe temporarily creates one drafting view and copies exactly one detail line and one plain text note, validates mapping, and rolls back all changes. '
            u'The destination must be a disposable test copy. No save or synchronization. Run this experiment?'.format(
                BANNER, state['path'], selected[0], mode), title='F2 separate final confirmation',
                yes=True, no=True, ok=False, warn_icon=True)
        if confirmed is not True:
            final_confirmation_cancelled(report)
            return
        report = execute(host, True, mode)
    except Exception:
        report['errors'].append({'stage': 'selection_or_preflight', 'traceback': text_type(traceback.format_exc())})
    finally:
        try:
            write(directory, report, 'final')
            message = summary(report)
            forms.alert(BANNER + u'\n' + message + u'\nReport: ' + text_type(directory), title='F2 experiment result')
        except Exception:
            if host is not None:
                host.hold_unresolved(None, None)
            forms.alert('CRITICAL: experiment reporting failed. DO NOT SAVE the disposable destination. '
                        'Stop and request intervention. Evidence directory: ' + text_type(directory), title='F2 CRITICAL')


if __name__ == '__main__':
    main()
