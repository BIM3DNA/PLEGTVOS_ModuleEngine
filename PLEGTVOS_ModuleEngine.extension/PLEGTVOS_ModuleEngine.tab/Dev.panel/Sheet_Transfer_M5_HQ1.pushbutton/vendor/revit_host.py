"""Development-only native adapter. No entry point; explicit reviewed dependencies required.

M4 live blockers are re-evaluated before BEGIN and never waived by this adapter.
"""
import time
from plan import build, canonical, TransferPlan
from validation import validate
import native_fidelity
import revisions

_UNRESOLVED = []  # Persistent module barrier; no automatic recovery of uncertain native state.


class RevitHost(object):
    def __init__(self, source, destination, api, reader, discovery, acknowledged,
                 begin, retention, revision_rules=None, revision_contract=None):
        self.source,self.destination,self.api,self.reader=source,destination,api,reader
        self.discovery=discovery;self.acknowledged=acknowledged
        self.begin,self.retention=begin,retention
        self.failures=[];self.created_ids=[];self.created_uids=set();self.unresolved=[]
        self.before=None;self.data=None;self.nodes={};self.edges={};self.reverse={}
        self.handlers=[]
        self.identity_coverage=True;self.deadline=None
        self.revision_rules=revision_rules
        self.revision_contract=revision_contract

    def revision_dependencies(self):
        if self.revision_rules is None or self.revision_contract is None:
            raise ValueError('Reviewed C1 rules and pure R1 contract must be explicitly bound')
        if self.deadline is None or time.time()>self.deadline:
            raise ValueError('Cooperative revision budget exceeded')
        if not getattr(self,'_revision_cleanup',False) and self.discovery.cancelled():
            raise ValueError('CANCELLED_REVISION_HANDLING')

    def revision_catalog(self,doc):
        """R1 typed readers, with one bounded native class scan per catalog capture."""
        self.revision_dependencies()
        reader=self.discovery.revisions;DB=self.api.DB;rules=self.revision_rules
        rows=self.reader.collect(doc,self.deadline,cls=DB.Revision,cap=128)
        if rows.get('complete') is not True or rows.get('exhausted') is not True or rows.get('errors') != []:
            raise ValueError('Revision catalog incomplete')
        result={'complete':True,'exhausted':True,'errors':[], 'revisions':[],
                'numbering_mode':reader.observe(lambda:self.api.text_type(
                    DB.RevisionSettings.GetRevisionSettings(doc).RevisionNumbering))}
        for obj in sorted(rows['items'],key=lambda e:self.api.text_type(e.UniqueId)):
            self.revision_dependencies();obj=self.api.owned(doc,obj,DB.Revision)
            row={'identity':reader.identity(obj,doc),
                 'values':reader.props(obj,('SequenceNumber','Description','RevisionDate','Issued','IssuedBy','IssuedTo')),
                 'project_number':reader.observe(lambda:rules.required_text(obj.RevisionNumber,False)),
                 'numbering':reader.observe(lambda:reader.numbering(doc,obj,DB,self.deadline))}
            row['values']['Visibility']=reader.observe(lambda:self.api.text_type(obj.Visibility))
            result['revisions'].append(row)
        if not reader.read_complete(result):raise ValueError('Unreadable revision resource')
        return result

    def revision_sheet_report(self,doc,sheet):
        self.revision_dependencies()
        result=self.native_sheet_report(doc,sheet)
        # Mixed explicit-plus-cloud membership must not masquerade as explicit-only.
        result['revision_clouds']=self.reader.bounded(lambda:sheet.GetAllRevisionCloudIds().GetEnumerator(),
            lambda eid:self.api.text_type(eid.Value),128,self.deadline)
        revisions.content(result,self.revision_rules)
        return result

    def revision_capture(self,data,choices):
        self.revision_dependencies()
        DB=self.api.DB
        if self.api.same_document(self.source,self.destination) or self.source.IsModifiable:
            raise ValueError('Revision document distinction/source state invalid')
        token=data['documents']['source']['capture_id'];binding=self.discovery.binding
        if not binding or binding[0]!=token or not binding[1].Equals(self.source) or not binding[2].Equals(self.destination):
            raise ValueError('Revision plan native document binding changed')
        for role,doc in (('source',self.source),('destination',self.destination)):
            state=self.api.document_state(doc)
            if (state['path']!=data['documents'][role]['path'] or not state['valid'] or not state['project']
                    or not state['saved_local'] or any(state[k] for k in ('read_only','linked','cloud','workshared'))):
                raise ValueError('Revision document eligibility changed')
        reports={}
        nodes=dict((n['key'],n) for n in data['graph']['nodes'])
        for key in data['selected_sheets']:
            sheet=self.get(self.source,nodes[key]['unique_id'],DB.ViewSheet)
            reports[key]=self.revision_sheet_report(self.source,sheet)
            # Discovery and revision qualification must describe the same source state.
            if (nodes[key].get('revision_content')!=reports[key]['revision_content']
                    or nodes[key]['local_id']!=reports[key]['sheet']['id']
                    or nodes[key]['number']!=self.revision_rules.observed(reports[key]['revision_content']['sheet_values']['number'])
                    or nodes[key]['name']!=self.revision_rules.observed(reports[key]['revision_content']['sheet_values']['name'])):
                raise ValueError('Source sheet changed since discovery')
        return revisions.prepare(data['documents'],reports,self.revision_catalog(self.source),
            self.revision_catalog(self.destination),choices,self.revision_rules,self.revision_contract)

    def qualify_revision_mappings(self,candidate,choices):
        """Read-only addition to the existing immutable plan; no fidelity exemptions."""
        self.deadline=time.time()+60
        return revisions.attach(candidate,self.revision_capture(candidate.data,choices))

    def revalidate_revisions(self):
        record=revisions.validate_record(self.data)
        current=self.revision_capture(self.data,record['choices'])
        if current!=record:raise ValueError('Source/destination revision snapshot changed')
        return current

    def assign_sheet_revisions(self,sheet,node,operation):
        """Only called by the existing sheet phase, in its destination transaction."""
        record=self.revalidate_revisions();row=record['sheets'][node['key']]
        evidence={'status':'NATIVE_INSPECTION_ATTEMPTED','assignment_attempted':False,
                  'retention_authorized':False,'bulk_execution_authorized':False,
                  'revision_presentation_equivalence':'NOT_VERIFIED','safe_omission':'NOT_VERIFIED'}
        operation['revision_handling']=evidence
        if not self.destination.IsModifiable or self.source.IsModifiable:
            raise ValueError('Revision setter requires destination transaction only')
        sheet=self.api.owned(self.destination,sheet,self.api.DB.ViewSheet)
        native=self.revision_sheet_report(self.destination,sheet)
        evidence['native_before_assignment']=native
        revisions.require_empty(native,self.revision_rules)
        evidence['native_automatic_membership_preserved']=False if row['route']=='EXPLICIT_R1_ASSIGNMENT' else 'NOT_APPLICABLE_EMPTY'
        if row['route']=='EXPLICIT_R1_ASSIGNMENT':
            expected=record['resource_mapping']['destination']
            revision=self.get(self.destination,expected['unique_id'],self.api.DB.Revision)
            if self.discovery.revisions.identity(revision,self.destination)!=expected:
                raise ValueError('Destination revision ownership/identity changed')
            from System.Collections.Generic import List
            ids=List[self.api.DB.ElementId]();ids.Add(revision.Id)
            evidence.update(status='ASSIGNMENT_ATTEMPTED',assignment_attempted=True,destination=expected)
            sheet.SetAdditionalRevisionIds(ids)
            evidence['status']='API_RETURNED_PENDING_READBACK'
            self.destination.Regenerate()
        observed=self.revision_sheet_report(self.destination,sheet)
        evidence['after_assignment']=observed
        evidence['status']=revisions.verify_sheet(observed,row,record['resource_mapping'],self.revision_rules,self.revision_contract)
        self.revalidate_revisions()

    @property
    def cleanup_uncertain(self):return bool(self.unresolved) or not self.identity_coverage

    def qualify_destination_mappings(self,candidate):
        """Read-only qualification of explicit mappings; never clear content/fidelity blockers."""
        p=candidate.data;DB=self.api.DB
        nodes=dict((n['key'],n) for n in p['graph']['nodes'])
        verified=set();observations={};cache={}
        classes={'level':DB.Level,'view_family_type':DB.ViewFamilyType,'titleblock_type':DB.FamilySymbol}
        deadline=time.time()+60
        for key,n in sorted(nodes.items()):
            if time.time()>deadline:raise ValueError('Mapping qualification budget exceeded')
            if n['kind'] not in classes:continue
            choice=p['proposed_destination_mappings'].get(key,{})
            if choice.get('document')!='destination' or not choice.get('unique_id'):
                continue
            target=self.get(self.destination,choice['unique_id'],classes[n['kind']])
            source=self.get(self.source,n['unique_id'],classes[n['kind']])
            if n['kind']=='level':
                self.api.require_point([source.Elevation,target.Elevation,0.])
                if abs(source.Elevation-target.Elevation)>self.api.TOLERANCE:raise ValueError('Incompatible level')
            elif n['kind']=='titleblock_type':self.api.symbol_info(self.destination,target)
            elif target.ViewFamily!=DB.ViewFamily.FloorPlan:raise ValueError('Wrong destination view family')
            observations[key]={'source':self.api.identity(source),'destination':self.api.identity(target)}
            verified.add(key)
        for n in nodes.values():
            if n['kind']!='view':continue
            if n.get('level') not in verified or n.get('view_family_type') not in verified:continue
            view=self.get(self.source,n['unique_id'],DB.ViewPlan)
            typ=self.get(self.destination,p['proposed_destination_mappings'][n['view_family_type']]['unique_id'],DB.ViewFamilyType)
            level=self.get(self.destination,p['proposed_destination_mappings'][n['level']]['unique_id'],DB.Level)
            signature=(n['view_family_type'],n['level'])
            if signature not in cache:
                if time.time()>deadline:raise ValueError('Mapping qualification budget exceeded')
                cache[signature]=self.api.type_contract(self.source,self.destination,view,typ,level)
            observations[n['view_family_type']]['type_level_contract:'+n['level']]=cache[signature]
        allowed=set(k+':DESTINATION_COMPATIBILITY_NOT_VERIFIED' for k in verified)
        p['blockers']=[b for b in p['blockers'] if b not in allowed]
        for row in p['unsupported']:
            if row['key'] in verified:
                row['reasons']=[r for r in row['reasons'] if r!='DESTINATION_COMPATIBILITY_NOT_VERIFIED']
        p['unsupported']=[r for r in p['unsupported'] if r['reasons']]
        p['destination_qualification']=observations
        p['preflight_eligible']=not p['blockers']
        return TransferPlan(canonical(p))

    def preflight(self,candidate):
        self.data,self.nodes,self.edges,self.reverse=validate(candidate)
        if self.unresolved or _UNRESOLVED or self.api._UNRESOLVED:
            raise ValueError('Unresolved native transaction requires intervention')
        self.api.validate_destination(self.api.document_state(self.destination),
                                      self.api.same_document(self.source,self.destination),self.acknowledged)
        if self.source.IsModifiable or self.source.IsFamilyDocument or self.source.IsLinked:
            raise ValueError('Invalid source or existing source transaction')
        token=self.data['documents']['source']['capture_id']
        binding=self.discovery.binding
        if not binding or binding[0]!=token or not binding[1].Equals(self.source) or not binding[2].Equals(self.destination):
            raise ValueError('Plan is not bound to these live native documents')
        live=self.discovery.run(self.source,self.destination,token)
        current=self.qualify_destination_mappings(build(live,self.data['selected_sheets'],self.data['proposed_destination_mappings']))
        if 'revision_integration' not in self.data:
            raise ValueError('Live RI1 revision qualification required')
        current=self.qualify_revision_mappings(current,self.data['revision_integration']['choices'])
        # This intentionally prevents fabricated offline eligibility from authorizing native writes.
        if current.sha256!=candidate.sha256 or current.data['preflight_eligible'] is not True:
            raise ValueError('Live plan qualification differs or required fidelity remains unresolved')
        self.deadline=time.time()+60
        return True

    def confirm_begin(self,candidate):return self.begin(candidate) is True
    def confirm_retention(self,report):
        if self.data and 'revision_integration' in self.data:
            raise ValueError('RI1 retention is not authorized')
        return self.retention(report) is True
    def group(self):return self.api.NativeTransaction(self.api.DB.TransactionGroup(self.destination,'PLEGTVOS bulk atomic transfer'))
    def transaction(self):return self.api.NativeTransaction(self.api.DB.Transaction(self.destination,'PLEGTVOS bulk transfer'))
    def configure_failures(self,transaction):
        handler=self.api.AbortFailures(self.failures);self.handlers.append(handler)
        options=transaction.native.GetFailureHandlingOptions()
        options.SetFailuresPreprocessor(handler);options.SetForcedModalHandling(True);options.SetClearAfterRollback(False)
        transaction.native.SetFailureHandlingOptions(options)
    def hold_unresolved(self,*objects):
        self.unresolved.extend(objects)
        _UNRESOLVED.append((self,objects))

    def get(self,doc,uid,cls):
        return self.api.owned(doc,doc.GetElement(uid),cls)

    def source_element(self,node):return self.get(self.source,node['unique_id'],self.api.DB.Element)

    def mapped(self,key,mappings,cls):
        row=mappings[key]
        if row['document']!='destination':raise ValueError('Foreign mapping')
        return self.get(self.destination,row['unique_id'],cls)

    def record(self,element,operation,created=True):
        row=dict(self.api.identity(element),document='destination',verified=True)
        operation['identity']=row;operation['created']=created
        if created:
            self.created_ids.append(element.Id);self.created_uids.add(row['unique_id'])
        return row

    def owned_created(self,element):
        for e in self.api.collect(self.destination,owner=element.Id,cap=500):
            self.created_ids.append(e.Id);self.created_uids.add(self.api.identity(e)['unique_id'])

    def copy_ids(self,source_element,cap,operation):
        DB=self.api.DB
        from System.Collections.Generic import List
        ids=List[DB.ElementId]();ids.Add(source_element.Id)
        options=DB.CopyPasteOptions();handler=self.api.AbortDuplicateTypes(operation)
        options.SetDuplicateTypeNamesHandler(handler)
        operation['copy_status']='COPY_ATTEMPTED'
        try:
            returned=DB.ElementTransformUtils.CopyElements(self.source,ids,self.destination,None,options)
            operation['copy_status']='COPY_ACCEPTED'
            def resolve(eid):
                self.created_ids.append(eid)
                e=self.api.owned(self.destination,self.destination.GetElement(eid),DB.Element)
                self.created_uids.add(self.api.identity(e)['unique_id']);return e
            result=self.reader.bounded(lambda:returned.GetEnumerator(),resolve,cap,time.time()+60)
            if not result['complete'] or not result['exhausted']:
                self.identity_coverage=False;raise ValueError('Copied identity coverage incomplete')
            return result['items']
        finally:options.Dispose()

    def apply(self,phase,node,mappings,operation):
        if self.deadline is None or time.time()>self.deadline:raise ValueError('Cooperative batch budget exceeded')
        DB=self.api.DB;key=node['key'];source=self.source_element(node)
        if phase=='resolve':
            classes={'level':DB.Level,'view_family_type':DB.ViewFamilyType,'titleblock_type':DB.FamilySymbol}
            target=self.get(self.destination,self.data['proposed_destination_mappings'][key]['unique_id'],classes[node['kind']])
            if node['kind']=='level' and abs(source.Elevation-target.Elevation)>self.api.TOLERANCE:
                raise ValueError('Level elevation mismatch')
            if node['kind']=='view_family_type' and target.ViewFamily!=DB.ViewFamily.FloorPlan:
                raise ValueError('Wrong destination view family')
            if node['kind']=='titleblock_type':self.api.symbol_info(self.destination,target)
            return self.record(target,operation,False)
        if phase=='primary':
            typ=self.mapped(node['view_family_type'],mappings,DB.ViewFamilyType)
            level=self.mapped(node['level'],mappings,DB.Level)
            port=next(k for k in self.reverse[key] if self.nodes[k]['kind']=='viewport')
            sheet=next(k for k in self.reverse[port] if self.nodes[k]['kind']=='sheet')
            block=next(k for k in self.edges[sheet] if self.nodes[k]['kind']=='titleblock')
            symbol=self.mapped(self.edges[block][0],mappings,DB.FamilySymbol)
            self.api.type_contract(self.source,self.destination,source,typ,level)
            item=self.api.Host(self.source,self.destination,source,typ,level,symbol,True,None)
            sub=self.api.NativeTransaction(DB.SubTransaction(self.destination))
            operation['native_evidence']={'created':{}}
            try:
                if sub.Start()!='Started' or sub.GetStatus()!='Started':raise ValueError('Copy subtransaction did not start')
                uid=item.copy_plan(operation['native_evidence'])  # Existing native copy/mapping; no fallback.
                if sub.Commit()!='Committed' or sub.GetStatus()!='Committed':raise ValueError('Copy subtransaction did not commit')
            finally:
                self.created_ids.extend(item.created_ids);self.created_uids.update(item.created_uids)
                self.identity_coverage=self.identity_coverage and item.created_coverage_complete
                if sub.GetStatus() in ('Started','Pending'):
                    if sub.RollBack()!='RolledBack' or sub.GetStatus()!='RolledBack':
                        self.hold_unresolved(sub);raise ValueError('Copy subtransaction cleanup uncertain')
                sub.Dispose()
            target=self.get(self.destination,uid,DB.ViewPlan)
            self.owned_created(target)
            return self.record(target,operation)
        if phase=='dependent':
            parent=self.mapped(node['parent'],mappings,DB.ViewPlan)
            if not parent.CanViewBeDuplicated(DB.ViewDuplicateOption.AsDependent):raise ValueError('AsDependent unavailable')
            eid=parent.Duplicate(DB.ViewDuplicateOption.AsDependent);self.created_ids.append(eid)
            target=self.api.owned(self.destination,self.destination.GetElement(eid),DB.ViewPlan)
            result=self.record(target,operation)
            if target.GetPrimaryViewId()!=parent.Id:raise ValueError('Wrong recreated parent')
            target.Name=node['name'];self.destination.Regenerate();self.owned_created(target)
            return result
        if phase=='scope':
            proposal=next(d['proposal'] for d in self.data['decisions'] if d['key']==key)
            scope=self.api.consolidated_scopes.describe(self.source,source)
            rows=self.api.consolidated_scopes.inventory(self.destination,self.api.collect)
            self.api.require_frames(self.api.consolidated_scopes.frame(self.source),self.api.consolidated_scopes.frame(self.destination))
            found=self.api.choose_existing(scope,rows)
            if proposal['route']=='REUSE_VERIFIED':
                if found is None or found['unique_id']!=proposal['destination_unique_id']:raise ValueError('Scope reuse changed')
                target=self.get(self.destination,found['unique_id'],DB.Element)
                return self.record(target,operation,False)
            if proposal['route']!='COPY_REQUIRED' or found is not None:raise ValueError('Scope copy decision changed')
            copied=self.copy_ids(source,20,operation)
            if len(copied)!=1:raise ValueError('Ambiguous scope copy mapping')
            target=copied[0];result=self.record(target,operation)
            if not self.api.equivalent(scope['geometry'],self.api.consolidated_scopes.describe(self.destination,target)['geometry']):
                raise ValueError('Copied scope geometry differs')
            return result
        if phase=='scope_assignment':
            target=self.mapped(key,mappings,DB.ViewPlan);scope=self.mapped(node['scope'],mappings,DB.Element)
            p=target.get_Parameter(DB.BuiltInParameter.VIEWER_VOLUME_OF_INTEREST_CROP)
            if p is None or p.IsReadOnly or p.Set(scope.Id) is not True:raise ValueError('Scope assignment failed')
            self.destination.Regenerate()
            if p.AsElementId()!=scope.Id:raise ValueError('Scope assignment readback mismatch')
            return {'verified':True,'document':'destination','unique_id':target.UniqueId}
        if phase=='sheet':
            self.revalidate_revisions()
            block=next(k for k in self.edges[key] if self.nodes[k]['kind']=='titleblock')
            symbol=self.mapped(self.edges[block][0],mappings,DB.FamilySymbol)
            self.api.symbol_info(self.destination,symbol)
            target=DB.ViewSheet.Create(self.destination,symbol.Id);result=self.record(target,operation)
            target.SheetNumber=node['number'];target.Name=node['name']
            self.destination.Regenerate();self.owned_created(target)
            self.assign_sheet_revisions(target,node,operation)
            return result
        if phase=='titleblock':
            sheet=self.mapped(self.reverse[key][0],mappings,DB.ViewSheet)
            rows=self.api.collect(self.destination,owner=sheet.Id,category=DB.BuiltInCategory.OST_TitleBlocks,instances=True,cap=20)
            symbol=self.mapped(self.edges[key][0],mappings,DB.FamilySymbol)
            if len(rows)!=1 or rows[0].GetTypeId()!=symbol.Id:raise ValueError('Titleblock mapping mismatch')
            return self.record(rows[0],operation)
        if phase=='viewport':
            sheet=self.mapped(self.reverse[key][0],mappings,DB.ViewSheet)
            view=self.mapped(node['view'],mappings,DB.ViewPlan)
            if not DB.Viewport.CanAddViewToSheet(self.destination,sheet.Id,view.Id):raise ValueError('Viewport not placeable')
            target=DB.Viewport.Create(self.destination,sheet.Id,view.Id,DB.XYZ(*node['center']))
            result=self.record(target,operation);target.Rotation=source.Rotation
            self.destination.Regenerate();target.SetBoxCenter(DB.XYZ(*node['center']));self.destination.Regenerate()
            return result
        raise ValueError('Unknown operation')

    def inventory(self,doc):
        DB=self.api.DB;rows={}
        for cls,cap in ((DB.View,5000),(DB.Viewport,2000),(DB.Level,2000),(DB.ElementType,20000)):
            rows[cls.__name__]=sorted(self.api.identity(e)['unique_id'] for e in self.api.collect(doc,cls=cls,cap=cap))
        rows['titleblocks']=sorted(self.api.identity(e)['unique_id'] for e in self.api.collect(doc,
            category=DB.BuiltInCategory.OST_TitleBlocks,instances=True,cap=2000))
        rows['scopes']=self.api.consolidated_scopes.inventory(doc,self.api.collect)
        rows['frame']=self.api.consolidated_scopes.frame(doc)
        return rows

    def source_state(self):
        values={}
        for key,n in sorted(self.nodes.items()):
            e=self.source_element(n)
            if n['kind']=='view':
                values[key]=self.api.plan_properties(e)
                if self.data and 'revision_integration' in self.data:
                    def ref(eid,optional=False):
                        return revisions.reference(self.reader.reference(self.source,eid),optional)
                    def ids(getter):
                        result=self.reader.bounded(lambda:getter().GetEnumerator(),
                            lambda eid:ref(eid),128,self.deadline)
                        self.revision_rules.complete_collection(result)
                        return sorted(result['items'],key=canonical)
                    values[key]['ri1_relationships']={'identity':self.api.identity(e),
                        'type':ref(e.GetTypeId()),
                        'level':self.api.identity(e.GenLevel),
                        'parent':ref(e.GetPrimaryViewId(),True),
                        'children':ids(e.GetDependentViewIds),'filters':ids(e.GetFilters),
                        'template':ref(e.ViewTemplateId,True)}
                    parameter=e.get_Parameter(self.api.DB.BuiltInParameter.VIEWER_VOLUME_OF_INTEREST_CROP)
                    if parameter is None:raise ValueError('Source scope parameter unavailable')
                    values[key]['ri1_relationships']['scope']=ref(parameter.AsElementId(),True)
                    self.revision_rules.require_read_coverage(values[key]['ri1_relationships'])
            elif n['kind']=='sheet':values[key]={'number':e.SheetNumber,'name':self.api.name(e),
                'owned':sorted(self.api.identity(v)['unique_id'] for v in self.api.collect(self.source,owner=e.Id,cap=500))}
            elif n['kind']=='viewport' and self.data and 'revision_integration' in self.data:
                values[key]={'view':revisions.reference(self.reader.reference(self.source,e.ViewId)),
                    'sheet':revisions.reference(self.reader.reference(self.source,e.SheetId)),
                    'center':self.api.point(e.GetBoxCenter()),'rotation':self.api.text_type(e.Rotation)}
                self.api.require_point(values[key]['center'])
        result={'inventory':self.inventory(self.source),'selected':values}
        if self.data and 'revision_integration' in self.data:
            result['revision_integration']=self.revalidate_revisions()
        return result

    def snapshot(self):
        value={'source':self.source_state(),'destination':self.inventory(self.destination)}
        if self.before is None:self.before=value
        return value

    def native_sheet_report(self,doc,sheet):
        """Fresh bounded API reads only; no stored host report is execution evidence."""
        sheet=self.api.owned(doc,sheet,self.api.DB.ViewSheet)
        rows=self.discovery.reader.collect(doc,self.deadline,owner=sheet.Id,cap=500)
        if rows.get('complete') is not True or rows.get('exhausted') is not True or rows.get('errors') != []:
            raise ValueError('Live sheet ownership inventory incomplete')
        ordered=sorted(rows['items'],key=lambda e:self.api.text_type(e.UniqueId))
        if len(set(self.api.text_type(e.UniqueId) for e in ordered))!=len(ordered):
            raise ValueError('Duplicate native sheet identity')
        elements=[self.discovery.reader.inspect_element(e,doc,sheet,self.deadline)
                  for e in ordered]
        result={'version':'PLEGTVOS_M31_RELATIONSHIPS/1',
            'runtime':{'revit_version':str(doc.Application.VersionNumber)},
            'sheet':self.discovery.reader.identity(sheet),'elements':elements,
            'complete':all(e.get('complete') is True for e in elements)}
        result['revision_content']=self.discovery.revisions.collect(doc,result,self.api.DB)
        return result

    def verify_native_sheets(self,report):
        """Assess every selected mapped sheet; unknowns never clear the hard gate."""
        evidence={};report['native_sheet_verification']=evidence
        for key,n in sorted(self.nodes.items()):
            if n['kind']!='sheet':continue
            try:
                if self.deadline is None or time.time()>self.deadline:
                    raise ValueError('Cooperative batch budget exceeded')
                if self.revision_rules is None:
                    raise ValueError('Reviewed revision value rules not bound')
                source=self.get(self.source,n['unique_id'],self.api.DB.ViewSheet)
                target=self.mapped(key,report['mappings'],self.api.DB.ViewSheet)
                block=next(k for k in self.edges[key] if self.nodes[k]['kind']=='titleblock')
                symbol=self.mapped(self.edges[block][0],report['mappings'],self.api.DB.FamilySymbol)
                evidence[key]=native_fidelity.assess(
                    self.native_sheet_report(self.source,source),
                    self.native_sheet_report(self.destination,target),
                    self.api.identity(source),self.api.identity(target),self.api.identity(symbol),
                    self.revision_rules)
            except Exception as exc:
                evidence[key]={'required_complete':False,'retention_authorized':False,
                    'errors':[{'type':type(exc).__name__,'message':native_fidelity.ascii_error(exc)}]}
        return evidence

    def verify(self,candidate,report):
        if self.deadline is None or time.time()>self.deadline:raise ValueError('Cooperative batch budget exceeded')
        if self.unresolved or self.failures or self.source_state()!=self.before['source']:return False
        if self.api.same_document(self.source,self.destination) or self.source.IsModifiable:return False
        state=self.api.document_state(self.destination)
        if not state['valid'] or not state['saved_local'] or not state['project'] or any(state[k] for k in ('read_only','linked','workshared','cloud')):return False
        DB=self.api.DB;maps=report['mappings']
        if set(maps)!=set(self.nodes):return False
        self.verify_revision_sheets(report)
        self.verify_native_sheets(report)
        for key,n in self.nodes.items():
            target=self.mapped(key,maps,DB.Element);source=self.source_element(n)
            kind=n['kind']
            if kind=='view':
                if not isinstance(target,DB.ViewPlan) or target.ViewType!=DB.ViewType.FloorPlan:return False
                if target.GenLevel.Id!=self.mapped(n['level'],maps,DB.Level).Id or target.GetTypeId()!=self.mapped(n['view_family_type'],maps,DB.ViewFamilyType).Id:return False
                if self.api.plan_properties(target)!=self.api.plan_properties(source):return False
                expected=self.mapped(n['parent'],maps,DB.ViewPlan).Id if n.get('parent') else DB.ElementId.InvalidElementId
                if target.GetPrimaryViewId()!=expected:return False
                children=self.reader.bounded(lambda:target.GetDependentViewIds().GetEnumerator(),
                    lambda eid:self.api.identity(self.destination.GetElement(eid))['unique_id'],128,time.time()+60)
                if not children['complete'] or sorted(children['items'])!=sorted(maps[k]['unique_id'] for k in n.get('children',[])):return False
                if n.get('scope'):
                    scope=self.mapped(n['scope'],maps,DB.Element)
                    if target.get_Parameter(DB.BuiltInParameter.VIEWER_VOLUME_OF_INTEREST_CROP).AsElementId()!=scope.Id:return False
            elif kind=='sheet':
                if target.SheetNumber!=n['number'] or self.api.name(target)!=n['name'] or target.GetAllViewports().Count!=1:return False
                # Required presentation/opaque native-support equivalence has no qualified
                # acceptance predicate yet. Never promote empty counts to retention proof.
                self.require_native_sheet_fidelity(n,target,report)
            elif kind=='titleblock':
                if target.OwnerViewId!=self.mapped(self.reverse[key][0],maps,DB.ViewSheet).Id or target.GetTypeId()!=self.mapped(self.edges[key][0],maps,DB.FamilySymbol).Id:return False
            elif kind=='viewport':
                if target.ViewId!=self.mapped(n['view'],maps,DB.ViewPlan).Id or target.SheetId!=self.mapped(self.reverse[key][0],maps,DB.ViewSheet).Id or target.Rotation!=source.Rotation:return False
                self.api.require_placement(self.api.point(target.GetBoxCenter()),n['center'])
            elif kind=='scope':
                if not self.api.equivalent(self.api.consolidated_scopes.describe(self.source,source)['geometry'],self.api.consolidated_scopes.describe(self.destination,target)['geometry']):return False
        current=self.inventory(self.destination)
        if current['frame']!=self.before['destination']['frame']:return False
        expected_scopes=dict((r['unique_id'],r) for r in self.before['destination']['scopes'])
        for n in self.nodes.values():
            if n['kind']=='scope':
                obj=self.mapped(n['key'],maps,DB.Element)
                row=self.api.consolidated_scopes.describe(self.destination,obj)
                if row['unique_id'] not in expected_scopes:expected_scopes[row['unique_id']]=row
        if sorted(expected_scopes.values(),key=lambda r:r['unique_id'])!=current['scopes']:return False
        for kind,old in self.before['destination'].items():
            if kind in ('scopes','frame'):continue
            if not set(old).issubset(set(current[kind])) or not (set(current[kind])-set(old)).issubset(self.created_uids):return False
        return True

    def require_native_sheet_fidelity(self,node,target,report):
        # Default M5 gate is unchanged. Only the separately packaged HQ1 adapter
        # has a mandatory-rollback observation contract; no data flag enables it.
        raise ValueError('DESTINATION_REVISION_AND_NATIVE_SUPPORT_EQUIVALENCE_UNQUALIFIED')

    def verify_revision_sheets(self,report):
        """Called by the unchanged coordinator before and after inner commit."""
        record=self.revalidate_revisions()
        rows={};report.setdefault('revision_verification',[]).append({
            'phase':'DURING_TRANSACTION' if self.destination.IsModifiable else 'AFTER_INNER_COMMIT',
            'sheets':rows})
        for key,row in sorted(record['sheets'].items()):
            sheet=self.mapped(key,report['mappings'],self.api.DB.ViewSheet)
            observed=self.revision_sheet_report(self.destination,sheet)
            rows[key]={'observed':observed,'status':revisions.verify_sheet(observed,row,
                record['resource_mapping'],self.revision_rules,self.revision_contract),
                'revision_presentation_equivalence':'NOT_VERIFIED','safe_omission':'NOT_VERIFIED',
                'retention_authorized':False,'bulk_execution_authorized':False}
        if len(report['revision_verification'])>4:raise ValueError('Unexpected revision verification repetition')
        revisions.digest(rows)

    def verify_rollback(self,before,report):
        # Cancellation/expired work budget must not skip bounded read-only cleanup evidence.
        old_deadline=self.deadline
        self._revision_cleanup=True;self.deadline=time.time()+60
        try:
            return {'inventories_equal':self.inventory(self.destination)==before['destination'],
                    'source_unchanged':self.source_state()==before['source'],
                    'created_absent':self.identity_coverage and all(self.destination.GetElement(eid) is None for eid in self.created_ids)}
        finally:
            self._revision_cleanup=False;self.deadline=old_deadline
