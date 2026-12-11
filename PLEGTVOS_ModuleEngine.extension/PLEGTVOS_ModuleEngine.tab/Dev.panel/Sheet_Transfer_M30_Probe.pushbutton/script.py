# -*- coding: utf-8 -*-
__persistentengine__ = True
__title__ = 'M3.0 Plan-Sheet\nROLLBACK ONLY'
__doc__ = 'EXPERIMENTAL. Two disposable projects. No model geometry transfer. Always rolls back.'
import os
import traceback
from Autodesk.Revit import DB
from pyrevit import forms
import m30_core
import m30_contract
import m30_revit
import m30_reporting
import m30_preflight


class Choice(forms.TemplateListItem):
    @property
    def name(self):
        return self.item[0]


def choose(items, title):
    value = forms.SelectFromList.show([Choice(x) for x in items], title=title,
                                      multiselect=False, button_name='Select explicitly')
    if value is None:
        raise Cancelled()
    return value[1]


class Cancelled(Exception):
    pass


def choose_element(values, title):
    return choose(sorted([(u'{0} | {1}'.format(m30_revit.name(e), e.Id.Value), e)
                           for e in values], key=lambda row: row[0]), title)


def main():
    directory = None
    host = None
    execution_entered = False
    report = {'version': 'PLEGTVOS_SHEET_TRANSFER_M30/1', 'status': 'FAIL',
              'lifecycle': [], 'errors': [], 'created': None, 'transaction_started': False,
              'rollback': 'NOT_REQUIRED', 'rollback_verified': False}
    try:
        root = os.path.normcase(os.path.realpath(os.path.dirname(__file__)))
        for module in (m30_core, m30_contract, m30_revit, m30_reporting, m30_preflight):
            if os.path.normcase(os.path.realpath(os.path.dirname(module.__file__))) != root:
                raise RuntimeError('M30 helper loaded from an unexpected directory')
        if m30_revit._UNRESOLVED:
            report['status'] = 'CRITICAL'
            raise RuntimeError('Prior unresolved M30 execution; request operator intervention')
        directory = m30_reporting.reserve_directory()
        documents = []
        iterator = __revit__.Application.Documents.ForwardIterator()
        iterator.Reset()
        try:
            count = 0
            while iterator.MoveNext():
                count += 1
                if count > 100:
                    raise ValueError('Open-document limit exceeded')
                doc = iterator.Current
                if doc.IsValidObject and not doc.IsFamilyDocument and not doc.IsLinked:
                    documents.append((u'{0} | {1}'.format(doc.Title, doc.PathName), doc))
        finally:
            if hasattr(iterator, 'Dispose'): iterator.Dispose()
        source = choose(documents, 'M30: select DISPOSABLE source')
        destination = choose([row for row in documents if not m30_revit.same_document(source, row[1])],
                             'M30: select a distinct DISPOSABLE destination')
        for doc in (source, destination):
            m30_core.validate_destination(m30_revit.document_state(doc),
                                           m30_revit.same_document(source, destination), True)
        acknowledgement = forms.ask_for_string(default='', title='Two disposable copies required',
            prompt=u'SOURCE: {0}\nDESTINATION: {1}\nType TWO DISPOSABLE COPIES. '
                   u'You must independently establish these are disposable fixtures.'.format(source.PathName, destination.PathName))
        if acknowledgement != 'TWO DISPOSABLE COPIES':
            raise Cancelled()
        plans = m30_revit.collect(source, cls=DB.ViewPlan, cap=2000)
        view = choose_element([v for v in plans if not v.IsTemplate and v.ViewType == DB.ViewType.FloorPlan],
                              'M30: select one source floor plan')
        types = m30_revit.collect(destination, cls=DB.ViewFamilyType, cap=1000)
        plan_type = choose_element([t for t in types if t.ViewFamily == DB.ViewFamily.FloorPlan],
                                   'M30: select destination FloorPlan TYPE')
        level = choose_element(m30_revit.collect(destination, cls=DB.Level, cap=1000),
                               'M30: select destination LEVEL')
        symbol = choose_element(m30_revit.collect(destination, cls=DB.FamilySymbol,
                                category=DB.BuiltInCategory.OST_TitleBlocks, cap=1000),
                                'M30: select destination title-block TYPE')
        host = m30_revit.Host(source, destination, view, plan_type, level, symbol, True, directory)
        context = host.prepare()  # ALL fixture exclusions checked before confirmation/transaction.
        report['context'] = context
        mode = forms.SelectFromList.show(list(m30_core.MODES), title='M30: NORMAL first; fault modes after review', multiselect=False)
        if mode is None:
            raise Cancelled()
        confirmed = forms.alert(u'SOURCE: {0}\nDESTINATION: {1}\nPlan: {2}\nSheet: {3}\n'
            u'Destination level: {4}\nPlan type: {5}\nTitle block: {6}\nMode: {7}\n\n'
            u'Create one temporary plan, sheet, title block and viewport, then ALWAYS ROLL BACK. '
            u'No source geometry is transferred. Only name, scale, detail level, display style, discipline, '
            u'inactive crop, sheet name/number and viewport center/association are reproduced. '
            u'View range, overrides, viewport labels/types and title-block equivalence are NOT transferred/verified. '
            u'No retained result. No save/sync. Run?'.format(source.PathName, destination.PathName,
                context['properties']['name'], context['sheet_number'], m30_revit.name(level),
                m30_revit.name(plan_type), m30_revit.name(symbol), mode),
            title='M30 explicit final confirmation', yes=True, no=True, ok=False, warn_icon=True)
        if confirmed is not True:
            m30_reporting.final_confirmation_cancelled(report)
        else:
            execution_entered = True
            report = m30_core.execute(host, True, mode)
    except Cancelled:
        report.update(status='CANCELLED', reason='CANCELLED_BEFORE_TRANSACTION', rollback_verified=None)
    except Exception:
        if execution_entered:
            report['status'] = 'CRITICAL'
            report['rollback'] = 'UNVERIFIED'
            host.hold_unresolved(None, None)
        report['errors'].append({'stage': 'selection_or_preflight', 'traceback': traceback.format_exc()})
    finally:
        try:
            if host is not None and hasattr(host, 'preflight'):
                report['preflight'] = host.preflight
            if directory is None:
                raise RuntimeError('Persistent evidence directory unavailable')
            m30_reporting.write(directory, report, 'final')
            forms.alert(m30_reporting.summary(report) + u'\nReport: ' + m30_reporting.text_type(directory), title='M30 result')
        except Exception:
            if host is not None:
                host.hold_unresolved(None, None)
            forms.alert('CRITICAL: M30 report export failed. DO NOT SAVE. Stop and request intervention. '
                        'Evidence directory: ' + m30_reporting.text_type(directory), title='M30 reporting failure')


if __name__ == '__main__':
    main()
