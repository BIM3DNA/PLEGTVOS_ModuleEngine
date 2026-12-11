"""One fixed rollback-only observation route through the real M5 adapter.

No creation/copy implementation here. All mutations use inherited M5 apply().
The normal M5 discovery, validation, verifier default and coordinator remain gates.
"""
import time
import traceback
import hq1_contract as contract
import consolidated_revit as api
import m30_revit as inventory_reader
import inspect31_revit as reader
import revision_content
import native_revision_compare as rules
import r1_contract
import r1_reporting as files
import scb_type_inspection as type_reader
import native_fidelity
from discovery import Discovery
from revit_host import RevitHost
from plan import build, canonical

DB=api.DB


def owned_rows(doc, owner):
    deadline=time.time()+60
    result=reader.collect(doc,deadline,owner=owner.Id,cap=100)
    rules.complete_collection(result)
    rows=[]
    for element in sorted(result['items'],key=lambda e:api.text_type(e.UniqueId)):
        api.owned(doc,element,DB.Element)
        if element.OwnerViewId!=owner.Id: raise ValueError('HQ1 ownership changed')
        rows.append(reader.inspect_element(element,doc,owner,deadline))
    if len(set(rules.observed(r['identity'])['unique_id'] for r in rows))!=len(rows):
        raise ValueError('HQ1 duplicate owned identity')
    return rows


def open_documents(application):
    result=reader.bounded(lambda:application.Documents.ForwardIterator(),lambda d:d,100,time.time()+60)
    rules.complete_collection(result)
    return result['items']


class HQ1Discovery(Discovery):
    def run(self,source,destination,capture_id):
        raw=Discovery.run(self,source,destination,capture_id)
        if not raw['complete'] or raw['errors']: raise ValueError('HQ1 discovery incomplete')
        sheets=[n for n in raw['nodes'] if n['kind']=='sheet']
        views=[n for n in raw['nodes'] if n['kind']=='view']
        if len(sheets)!=1 or len(views)!=1: raise ValueError('HQ1 exactly one sheet and primary plan required')
        sheet,view=sheets[0],views[0]
        if (sheet['number']!=contract.SHEET_NUMBER or sheet['name']!=contract.SHEET_NAME
                or view['name']!=contract.VIEW_NAME or view['parent'] or view['children'] or view['scope']):
            raise ValueError('HQ1 wrong fixture or dependent/scope content')
        lookup=dict((n['key'],n) for n in raw['nodes']); subjects=set()
        for owner in (sheet,view):
            obj=api.owned(source,source.GetElement(owner['unique_id']),DB.View)
            observed=owned_rows(source,obj)
            by_uid=dict((rules.observed(r['identity'])['unique_id'],r) for r in observed)
            owner['hq1_observation_subjects']=[]
            for a,b in raw['edges']:
                if a!=owner['key']: continue
                node=lookup[b]
                if node['kind'] not in ('sheet_owned_unresolved','view_owned_unresolved'): continue
                row=by_uid[node['unique_id']]
                evidence=contract.subject(row,rules,owner['kind'])
                owner['hq1_observation_subjects'].append(evidence);subjects.add(b)
            owner['hq1_observation_subjects'].sort(key=lambda r:r['identity']['unique_id'])
        # Experimental subjects remain in the immutable plan and live snapshots.
        # They are not execution graph operations or claimed safe omissions.
        raw['nodes']=[n for n in raw['nodes'] if n['key'] not in subjects]
        raw['edges']=[e for e in raw['edges'] if e[0] not in subjects and e[1] not in subjects]
        for role in ('source','destination'):
            raw['documents'][role]['policy']='HQ1_FIXED_MANDATORY_ROLLBACK_OBSERVATION/1'
        return raw


class RollbackGroup(object):
    """Capability boundary: no Assimilate/Commit attribute exists on this group."""
    def __init__(self,native): self.__native=native
    def Start(self): return self.__native.Start()
    def GetStatus(self): return self.__native.GetStatus()
    def RollBack(self): return self.__native.RollBack()
    def Dispose(self): return self.__native.Dispose()


class Host(RevitHost):
    def __init__(self,source,destination,sheet,typ,level,symbol,revision,confirm,provenance,cancelled=None,progress=None):
        discovery=HQ1Discovery(DB,reader,revision_content,cancelled=cancelled)
        RevitHost.__init__(self,source,destination,api,reader,discovery,True,
                           confirm,lambda r:False,rules,r1_contract)
        self.selection_uids=dict((k,api.text_type(api.owned(d,e,c).UniqueId)) for k,d,e,c in (
            ('sheet',source,sheet,DB.ViewSheet),('type',destination,typ,DB.ViewFamilyType),
            ('level',destination,level,DB.Level),('symbol',destination,symbol,DB.FamilySymbol),
            ('revision',destination,revision,DB.Revision)))
        self.provenance=provenance
        self.fixture=None;self.hq1_before=None;self.hq1_after=None;self.generated={}
        self.observations=[];self.tracking_errors=[];self.operator_confirmed=False
        self.observation_completed=False;self._group=None;self._tx=None
        self.progress=progress or (lambda phase,count:None);self.operation_count=0

    def boundary(self):
        states=dict((role,api.document_state(doc)) for role,doc in
                    (('source',self.source),('destination',self.destination)))
        contract.documents(states,api.same_document(self.source,self.destination))
        if not self.provenance or not self.provenance.strip() or len(self.provenance)>4096:
            raise ValueError('HQ1 independent fixture provenance required')
        opened=open_documents(self.source.Application)
        if not all(any(d.Equals(doc) for d in opened) for doc in (self.source,self.destination)):
            raise ValueError('HQ1 selected document no longer open')
        identities=files.require_distinct_fixture_files([states[k]['path'] for k in ('source','destination')])
        return {'documents':states,'windows_file_identities':identities,'authorship_attestation':self.provenance}

    def resource_observations(self):
        sheet=self.get(self.source,self.selection_uids['sheet'],DB.ViewSheet)
        ports=api.collect(self.source,cls=DB.Viewport,owner=sheet.Id,cap=2)
        if len(ports)!=1: raise ValueError('HQ1 one source viewport required')
        view=api.owned(self.source,self.source.GetElement(ports[0].ViewId),DB.ViewPlan)
        typ=self.get(self.destination,self.selection_uids['type'],DB.ViewFamilyType)
        level=self.get(self.destination,self.selection_uids['level'],DB.Level)
        symbol=self.get(self.destination,self.selection_uids['symbol'],DB.FamilySymbol)
        source_type=api.owned(self.source,self.source.GetElement(view.GetTypeId()),DB.ViewFamilyType)
        if any(t.DefaultTemplateId!=DB.ElementId.InvalidElementId or
               api.parameter_id(t,DB.BuiltInParameter.DEFAULT_VIEW_TEMPLATE)!=DB.ElementId.InvalidElementId
               for t in (source_type,typ)):
            raise ValueError('HQ1 type-applied template unsupported')
        if api.text_type(ports[0].Rotation)!='None': raise ValueError('HQ1 rotated viewport unsupported')
        blocks=api.collect(self.source,owner=sheet.Id,category=DB.BuiltInCategory.OST_TitleBlocks,instances=True,cap=2)
        if len(blocks)!=1: raise ValueError('HQ1 one title block required')
        source_symbol=api.owned(self.source,blocks[0].Symbol,DB.FamilySymbol)
        for doc,sym in ((self.source,source_symbol),(self.destination,symbol)):
            info=api.symbol_info(doc,sym)
            if info['family']!='A1 metric' or info['name']!='A1 metric':
                raise ValueError('HQ1 exact A1 metric resource required; name is not equivalence proof')
        for e in (sheet,view,ports[0],blocks[0],typ,level,symbol):
            if e.GroupId!=DB.ElementId.InvalidElementId or e.AssemblyInstanceId!=DB.ElementId.InvalidElementId:
                raise ValueError('HQ1 grouped/assembled fixture unsupported')
        def symbol_parameters(doc,sym):
            errors=[]
            result=reader.bounded(lambda:sym.Parameters.ForwardIterator(),
                lambda p:type_reader.parameter(doc,p,errors),128,time.time()+60)
            rules.complete_collection(result)
            if errors: raise ValueError('HQ1 title-block parameter reads incomplete')
            return {'properties':{},'parameters':result['items']}
        comparison=type_reader.compare(symbol_parameters(self.source,source_symbol),symbol_parameters(self.destination,symbol))
        if any(r['status'] in ('DIFFERENCE_CONFIRMED','UNREADABLE') for r in comparison['fields']):
            raise ValueError('HQ1 title-block exposed definition mismatch')
        return {'type_level':api.type_contract(self.source,self.destination,view,typ,level),
                'titleblock_comparison':comparison,'titleblock_internal_equivalence':'NOT_VERIFIED'}

    def prepare(self,token):
        self.fixture=self.boundary();self.resources=self.resource_observations()
        raw=self.discovery.run(self.source,self.destination,token)
        nodes=raw['nodes'];selected=['source:'+self.selection_uids['sheet']]
        mapping={}
        for n in nodes:
            role={'level':'level','view_family_type':'type','titleblock_type':'symbol'}.get(n['kind'])
            if role: mapping[n['key']]={'document':'destination','unique_id':self.selection_uids[role]}
        candidate=self.qualify_destination_mappings(build(raw,selected,mapping))
        self.deadline=time.time()+60
        catalog=self.revision_catalog(self.source)
        if len(catalog['revisions'])!=1: raise ValueError('HQ1 one source revision required')
        choice={'source:'+catalog['revisions'][0]['identity']['unique_id']:
                {'document':'destination','unique_id':self.selection_uids['revision']}}
        candidate=self.qualify_revision_mappings(candidate,choice)
        self.independence=contract.independent(candidate.data['revision_integration'],rules)
        return candidate

    def preflight(self,candidate):
        if self.boundary()!=self.fixture or self.resource_observations()!=self.resources:
            raise ValueError('HQ1 fixture/resource identity changed')
        contract.independent(candidate.data['revision_integration'],rules)
        if len(candidate.data['selected_sheets'])!=1: raise ValueError('HQ1 single sheet only')
        return RevitHost.preflight(self,candidate)

    def source_state(self):
        value=RevitHost.source_state(self)
        value['hq1_document_state']=api.document_state(self.source)
        value['hq1_document_version']=inventory_reader.version(self.source)
        value['hq1_owned_observations']={}
        for key,n in sorted(self.nodes.items()):
            if n['kind'] in ('sheet','view'):
                value['hq1_owned_observations'][key]=owned_rows(self.source,self.source_element(n))
        return value

    def snapshot(self):
        stamps=[inventory_reader.version(d) for d in (self.source,self.destination)]
        value=RevitHost.snapshot(self)
        snapshot={'source_identities':inventory_reader.identities(self.source),
                  'destination_identities':inventory_reader.identities(self.destination),'m5':value,
                  'fixture':self.boundary(),'resources':self.resource_observations()}
        if stamps!=[inventory_reader.version(d) for d in (self.source,self.destination)]:
            raise ValueError('HQ1 snapshot document version changed during reads')
        files.encode(snapshot)
        if self.hq1_before is None:
            self.hq1_before=snapshot
            source=set(r['unique_id'] for r in snapshot['source_identities'])
            destination=set(r['unique_id'] for r in snapshot['destination_identities'])
            self.overlap={'shared_unique_ids':sorted(source & destination),
                          'source_count':len(source),'destination_count':len(destination),
                          'meaning':'Recorded ancestry evidence, never resource equivalence'}
        elif snapshot!=self.hq1_before: raise ValueError('HQ1 pre-BEGIN snapshot drift')
        return value

    def confirm_begin(self,candidate):
        self.operator_confirmed=self.begin(candidate)==contract.ACK
        return self.operator_confirmed

    def group(self):
        if not self.operator_confirmed or self.boundary()!=self.fixture: raise ValueError('HQ1 BEGIN not authorized/current')
        self._group=RollbackGroup(api.NativeTransaction(DB.TransactionGroup(self.destination,'M5 HQ1 mandatory rollback')))
        return self._group

    def transaction(self):
        self._tx=RevitHost.transaction(self)
        return self._tx

    def track_generated(self):
        rows=inventory_reader.identities(self.destination)
        before=set(r['unique_id'] for r in self.hq1_before['destination_identities'])
        if not before.issubset(set(r['unique_id'] for r in rows)): raise ValueError('HQ1 baseline identities removed')
        for row in rows:
            if row['unique_id'] in before: continue
            self.generated[row['unique_id']]=row
            if row['unique_id'] not in self.created_uids:
                self.created_uids.add(row['unique_id'])
                self.created_ids.append(api.owned(self.destination,self.destination.GetElement(row['unique_id']),DB.Element).Id)

    def apply(self,phase,node,mappings,operation):
        self.progress(phase,self.operation_count)
        if self.discovery.cancelled(): raise ValueError('CANCELLED_HQ1_BEFORE_'+phase)
        try:
            result=RevitHost.apply(self,phase,node,mappings,operation)
        except Exception:
            try: self.track_generated()
            except Exception:
                self.identity_coverage=False;self.tracking_errors.append(traceback.format_exc()[-8000:])
            raise
        try: self.track_generated()
        except Exception:
            self.identity_coverage=False;self.tracking_errors.append(traceback.format_exc()[-8000:]);raise
        self.operation_count+=1
        self.progress(phase,self.operation_count)
        if self.discovery.cancelled(): raise ValueError('CANCELLED_HQ1_AFTER_'+phase)
        return result

    def verify_native_sheets(self,report):
        evidence={};report['native_sheet_verification']=evidence
        for key,n in sorted(self.nodes.items()):
            if n['kind']!='sheet': continue
            source=self.get(self.source,n['unique_id'],DB.ViewSheet)
            target=self.mapped(key,report['mappings'],DB.ViewSheet)
            symbol=self.get(self.destination,self.selection_uids['symbol'],DB.FamilySymbol)
            a=self.native_sheet_report(self.source,source);b=self.native_sheet_report(self.destination,target)
            # M31 uses class-qualified identities; do not pass the two-field OVT identity.
            result=native_fidelity.assess(a,b,a['sheet'],b['sheet'],reader.identity(symbol),rules)
            evidence[key]=result
            self._last_native={'source':a,'destination':b,'assessment':result}
        return evidence

    def require_native_sheet_fidelity(self,node,target,report):
        if (not self.operator_confirmed or not isinstance(self._group,RollbackGroup)
                or self._group.GetStatus()!='Started' or len(self.data['selected_sheets'])!=1):
            raise ValueError('HQ1 observation boundary unavailable')
        result=report['native_sheet_verification'][node['key']]
        if result['errors'] or any(result[k]!='VERIFIED' for k in
                ('structure','revision_scalars','sheet_metadata','titleblock_identity')):
            raise ValueError('HQ1 required observable native relationships differ')
        for owner in [target]+[self.mapped(n['key'],report['mappings'],DB.ViewPlan)
                for n in self.nodes.values() if n['kind']=='view']:
            kind='sheet' if isinstance(owner,DB.ViewSheet) else 'view'
            rows=owned_rows(self.destination,owner)
            for row in rows:
                identity=rules.observed(row['identity'])
                if kind=='sheet' and identity['unique_id'] in [r['unique_id'] for k,r in report['mappings'].items()
                        if self.nodes[k]['kind'] in ('titleblock','viewport')]: continue
                contract.subject(row,rules,kind)
        # Known unknowns are observed, never set to VERIFIED or safe to omit.

    def verify(self,candidate,report):
        self.track_generated()
        if inventory_reader.identities(self.source)!=self.hq1_before['source_identities']:
            raise ValueError('HQ1 source identity drift')
        current=files.require_distinct_fixture_files([contract.FIXTURES[k] for k in ('source','destination')])
        if current!=self.fixture['windows_file_identities']: raise ValueError('HQ1 file identity drift')
        if RevitHost.verify(self,candidate,report) is not True: return False
        for key,n in self.nodes.items():
            if n['kind']!='view': continue
            target=self.mapped(key,report['mappings'],DB.ViewPlan)
            if (target.IsTemplate or target.ViewTemplateId!=DB.ElementId.InvalidElementId
                    or target.GetFilters().Count!=0 or target.CropBoxActive or target.CropBoxVisible
                    or api.parameter_id(target,DB.BuiltInParameter.VIEWER_VOLUME_OF_INTEREST_CROP)!=DB.ElementId.InvalidElementId):
                raise ValueError('HQ1 destination acquired a prohibited view dependency')
        self.observations.append({'phase':'DURING_TRANSACTION' if self.destination.IsModifiable else 'AFTER_INNER_COMMIT',
            'native':self._last_native,'generated_identity_delta':sorted(self.generated.values(),key=lambda r:r['unique_id']),
            'revision_presentation_equivalence':'NOT_VERIFIED','opaque_support_semantic_equivalence':'NOT_VERIFIED'})
        if len(self.observations)>2: raise ValueError('HQ1 unexpected observation count')
        return True

    def confirm_retention(self,report):
        if (self._tx.GetStatus()!='Committed' or self._group.GetStatus()!='Started'
                or [o['phase'] for o in self.observations]!=['DURING_TRANSACTION','AFTER_INNER_COMMIT']):
            raise ValueError('HQ1 observation completion not verified')
        self.observation_completed=True
        return False  # Existing coordinator takes its checked whole-group rollback path.

    def verify_rollback(self,before,report):
        result=RevitHost.verify_rollback(self,before,report)
        self.hq1_after={'source_identities':inventory_reader.identities(self.source),
                        'destination_identities':inventory_reader.identities(self.destination)}
        result['source_unchanged']=result['source_unchanged'] and self.hq1_after['source_identities']==self.hq1_before['source_identities']
        result['inventories_equal']=result['inventories_equal'] and self.hq1_after['destination_identities']==self.hq1_before['destination_identities']
        result['created_absent']=result['created_absent'] and not self.tracking_errors and all(
            self.destination.GetElement(uid) is None for uid in self.generated)
        current=files.require_distinct_fixture_files([contract.FIXTURES[k] for k in ('source','destination')])
        if current!=self.fixture['windows_file_identities']:
            raise ValueError('HQ1 file identity changed during cleanup')
        return result
