# -*- coding: utf-8 -*-
"""Batch the accepted per-plan adapter under one existing retention lifecycle."""
import traceback
from scb_contract import require_selection, require_batch
from scb_reporting import write


class BatchHost(object):
    def __init__(self, items, directory):
        order=require_selection([h.source_uid for h in items])
        lookup=dict((h.source_uid,h) for h in items)
        if len([h for h in items if h.parent is None])!=1:raise ValueError('One primary adapter required')
        self.items=sorted(items,key=lambda h:(h.parent is not None,h.source_uid))
        if self.items[1].parent is not self.items[0]:raise ValueError('Wrong parent adapter')
        self.directory=directory
        self.lead=self.items[0]
        self.failures=self.lead.failures
        for item in self.items:item.failures=self.failures
        self.expected=None

    @property
    def cleanup_uncertain(self):
        return any(item.cleanup_uncertain for item in self.items)

    def prepare(self):
        rows=require_batch([item.prepare() for item in self.items])
        self.expected={'items':rows,'count':len(rows),'duplicate_policy':'REJECT',
                       'shared_sheet_policy':'REJECT','fidelity':'Per-plan declared limitations; one dependent with one verified scope-box assignment'}
        return self.expected

    def validate(self):
        rows=require_batch([item.validate() for item in self.items])
        return {'items':rows,'count':len(rows),'duplicate_policy':'REJECT','shared_sheet_policy':'REJECT'}

    def snapshot(self):
        return {'items':require_batch([item.context() for item in self.items]),
                'destination_relevant_identities':self.lead.relevant_inventory()}

    def preflight_report(self,report):
        write(self.directory,report,'before')
        self.validate()

    def group(self):return self.lead.group()

    def transaction(self):
        transaction=self.lead.transaction()
        for item in self.items:item.parent_transaction=transaction
        return transaction

    def configure_failures(self,transaction):self.lead.configure_failures(transaction)

    def create(self,report,injected):
        report.update(items=[],created={},batch_complete=False,copy_status='BATCH_IN_PROGRESS',
                      copy_mapping_status='BATCH_IN_PROGRESS')
        for item in self.items:
            row={'source_view_unique_id':item.source_uid,'copy_status':'COPY_NOT_ATTEMPTED',
                 'copy_mapping_status':'COPY_MAPPING_NOT_ATTEMPTED','fallback_status':'FALLBACK_NOT_ATTEMPTED',
                 'created':{},'stage':'create','errors':[]}
            report['items'].append(row)
            try:
                item.create(row,injected)
                row['stage']='verify_created'
                item.verify_created(row)
                row['stage']='CREATED_AND_VERIFIED'
            except Exception:
                row['errors'].append({'stage':row['stage'],'traceback':traceback.format_exc()})
                raise
            finally:
                report['created'][item.source_uid]=row['created']
        self.verify_created(report)

    def verify_created(self,report):
        rows=report.get('items',[])
        if len(rows)!=len(self.items):raise ValueError('Incomplete batch; retention prohibited')
        destination_ids=set()
        mappings=[]
        for item,row in zip(self.items,rows):
            if row['source_view_unique_id']!=item.source_uid:
                raise ValueError('Batch report source correspondence mismatch')
            if item.parent is None:
                valid=(row.get('copy_status')=='COPY_ACCEPTED' and row.get('copy_mapping_status')=='COPY_MAPPING_VERIFIED'
                       and row.get('view_route')=='COPIED_VIEW_ELEMENT')
            else:
                valid=(row.get('dependent_status')=='DEPENDENT_CREATED'
                       and row.get('dependent_mapping_status')=='DEPENDENT_MAPPING_VERIFIED'
                       and row.get('view_route')=='RECREATED_DEPENDENT')
            if not valid or row.get('errors'):raise ValueError('Unverified pair member')
            item.verify_created(row)
            if row.get('relationship_and_position_verified') is not True:
                raise ValueError('Unverified member relationships')
            for key in ('view','sheet','viewport','titleblock'):
                uid=row['created'][key]['unique_id']
                if not uid or uid in destination_ids:raise ValueError('Duplicate or missing destination identity')
                destination_ids.add(uid)
            mappings.append({'source_view_unique_id':item.source_uid,'mapping':row['mapping']})
        self.items[1].verify_parent_inventory()
        if rows[1].get('scope_assignment')!='VERIFIED' or rows[1].get('scope_geometry_verified') is not True:
            raise ValueError('Required scope mapping/geometry/assignment not verified')
        report['scope_verified']=True
        report['scope_mapping']=rows[1]['scope_mapping']
        report['parent_dependent_mapping']=rows[1]['parent_mapping']
        report['dependent_relationship_verified']=rows[1].get('dependent_parent_verified') is True
        if not report['dependent_relationship_verified']:raise ValueError('Dependent parent not verified')
        report.update(batch_complete=True,copy_status='COPY_ACCEPTED',copy_mapping_status='COPY_MAPPING_VERIFIED',
                      fallback_status='FALLBACK_NOT_ATTEMPTED',view_route='COPIED_PRIMARY_AND_RECREATED_DEPENDENT',
                      relationship_and_position_verified=True,mapping=mappings,
                      batch_counts={'views':len(rows),'sheets':len(rows),'viewports':len(rows),'scope_boxes':1,'scope_boxes_created':1 if rows[1]['scope_mapping']['route']=='COPIED_SCOPE' else 0})

    def verify_retention(self,report):
        self.verify_created(report)
        for item,row in zip(self.items,report['items']):item.verify_retention(row)
        report['source_unchanged_within_scope']=True
        report['retention_verified_within_scope']=True

    def confirm_retention(self,report):
        raise RuntimeError('Separate explicit batch retention callback required')

    def retention_report(self,report):write(self.directory,report,'before_retention')

    def created_absent(self,report):
        # Include every member, including the member whose creation threw.
        results=[item.created_absent(report) for item in self.items]
        return all(results)

    def hold_unresolved(self,transaction,group):self.lead.hold_unresolved(transaction,group)
