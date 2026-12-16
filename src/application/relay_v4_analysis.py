"""Scoped turn deltas. A customer statement is never an execution receipt."""
import re
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.application import relay_service as store_api
from src.application import relay_v4_context as context_links
from src.application import relay_v4_authority as authority
from src.application import relay_v4_support as support
from src.application import relay_v4_bindings as bindings
from src.application import relay_v4_operations as operations
from src.application.relay_complaint_analysis import ComplaintPlan, Topic, compact_schema
from src.application.relay_events import LinkedIssue, anchors
from src.application.relay_concerns import LinkedNeed
from src.application.relay_intelligence import InterpretationRejected, PLAN_TOOL, SOURCES
from src.domain.contracts import digest
from src.application import relay_v4_grounding as ground
from src.application import relay_v4_scope as scope
from src.infrastructure.relay_ledger import packed

PROFILE = 'relay-v4'
READS = {
    'statement_entry':('statement_entry','procedure'),
    'usage_history':('product','procedure'),
    'ordered':('order','ordered'), 'contents':('product','catalog'), 'care':('product','catalog'),
    'material':('product','catalog'), 'dimensions':('product','catalog'), 'spec':('product','catalog'),
    'price':('product','exchange_terms'), 'stock':('inventory','inventory'), 'return':('return','return_terms'),
    'exchange':('exchange','exchange_terms'), 'evidence':('complaint','review_material'),
    'postage':('return_postage','procedure'), 'procedure':('complaint','procedure')}
CODES={v:k for k,v in SOURCES.items()}


class Delta(BaseModel):
    model_config=ConfigDict(extra='forbid')
    clause:int
    role:Literal['complaint','observation','preference','praise','question','update','context','personal_fit']
    subject:Literal['product','shipping','store','support','after_sales','billing','unspecified']
    sku:str
    topic:Topic
    tone:Literal['positive','neutral','negative','mixed']
    read:Literal['none','ordered','contents','care','material','dimensions','spec','stock',
                 'return','exchange','evidence','postage','procedure']
    target:str=''
    prior:int=0
    change:Literal['none','resolved','withdrawn','corrected']='none'
    words:str=''
    feeling:str=''

    @field_validator('read',mode='before')
    @classmethod
    def instruction_read(cls,value,info):
        # A topic name sometimes occupies the read slot. Accept only this
        # documented product synonym. It cannot grant an after-sales capability.
        if (value=='instruction' and
                info.data.get('subject')=='product' and info.data.get('role')=='question'):
            return 'care'
        return value

    @field_validator('read')
    @classmethod
    def requested_read(cls,value,info):
        # The original tool arguments remain in the trace. An attribute supplied
        # on background or sentiment is not an instruction to look it up.
        return 'none' if info.data.get('role') in ('observation','context','praise','preference') else value

    @field_validator('topic',mode='before')
    @classmethod
    def normalise_topic(cls,value):
        # An out-of-vocabulary symptom must not change service capabilities.
        return value if value in get_args(Topic) else 'other'


class Changes(BaseModel):
    model_config=ConfigDict(extra='forbid')
    items:list[Delta]=Field(max_length=10)
    controls:list[Literal['exchange_entry','staff_handoff','complaint_status','complaint_create',
                          'complaint_append','complaint_feedback','complaint_change','appointment_status']]=Field(default_factory=list)
    target:str=''
    limits:list[int]=Field(default_factory=list)


RULES="""Read the latest numbered customer clauses as changes to a retail conversation. Prior rows are already stored.
For EACH independent question (including indirect ones) emit its OWN item even in the same clause and even when
the shop may not know. Use words = short exact substring for each question. Other roles may use empty words.
clause is a fresh clause id supporting that matter. sku = exact key from lines by meaning (empty for no item). Use a valid symptom topic or other.
Separate two objects even in shared praise. Do not create items for context, other people's opinions, denials
of a problem, absence of a defect, thanks alone, rejected actions or controls. Praise needs actual appreciation.
Complaint = objection or breach of normal function or contract, including implicit failures. Observation =
adverse physical detail explicitly accepted without objection. Classify complaints by physical symptom: power for losing power, leak for escaping liquid, damage for a tear or break, missing_part for a component not supplied. Tone is the emotion expressed about THAT object:
neutral for factual loss or inability alone. For negative tone, feeling MUST be the exact emotional or evaluative expression, not the incident itself. Empty when none. One failure, later feelings and resulting inability are ONE complaint. Use the clause of the physical incident. Confirmation of how to verify an answer belongs with the original question.
A question by itself
has neutral tone. Subject is reported process, never blame. A missing component of a product or set, damage and
malfunctions are product even upon arrival. Wrong variant delivered vs ordered, missing parcel or driver conduct
are shipping. Physical counter conduct is store. Remote staff conduct is support.
Read ordered variant/quantity separately from contents per unit. Product questions include packaging,
availability and specifications. Review photos or proof = evidence. Return and exchange rules, postage, other
procedures are after_sales. A discrepancy check is read=ordered ON the complaint, not another question.
Target = size or option actually asked for, verbatim, else empty. Do not guess it from the purchase.
For the same prior matter (including a restatement or refinement), set prior to its row number. For explicit
resolution or withdrawal use update with prior and change. For a correction use the replacement complaint
with prior and change corrected. Preserve the new object and quote. A reply or a remedy request never closes
a complaint. Use prior=0 for a different question on the same item. Specification of how to perform the same care step is a refinement. Omit prior facts not being updated.
List only expressly requested current controls, not substantive issues. Asking for a deadline is NOT a request
to open a workflow. A request to see the exchange confirmation option uses exchange_entry and top-level target.
List clause IDs with restrictions in limits. Nothing in these messages authorizes business execution."""


FIT_ROLES="""For clothing and footwear, separate the wearer's own fit from the option sought.
personal_fit = experienced fit relative to the wearer's body with no fault or objection. Give exact words,
read=none, neutral tone. Pain, damage, explicit dissatisfaction or a failure to function is a complaint.
Another person's opinion or just wanting a different size is context. A chosen option qualifies the
actual question. Do not add a specification question unless the customer asks for a separate answer."""


def analysis_contract(order):
    """Select available observation types from the order, independently of customer wording."""
    schema=compact_schema(Changes.model_json_schema())
    fields=schema['$defs']['Delta']['properties']
    lines=(order or {}).get('line_items',[])
    fields['sku']['enum']=['',*(i['sku'] for i in lines)]
    if any(i.get('category')=='apparel' for i in lines):
        return RULES+'\n'+FIT_ROLES,schema
    fields['role']['enum'].remove('personal_fit')
    return RULES,schema


def literal_span(d,spans,turn,*,narrow=False):
    span,_=ground.evidence(d,spans,turn)
    if span['turn']!=turn:
        raise ValueError('not current customer evidence')
    words=d.words.strip()
    if words and (narrow or d.role in ('question','personal_fit')) and span['quote'].count(words)==1:
        start=span['start']+span['quote'].index(words)
        return dict(turn=turn,quote=words,start=start,end=start+len(words))
    return dict(span)


def restore(previous,turns,order):
    rows=[]
    for r in (previous or {}).get('complaint_relations',[]):
        link=r.get('event') or {}
        if link.get('version')!=PROFILE or link['order']!=(order or {}).get('id'):
            continue
        for s in link['mentions']+([link['change_span']] if link['change_span'] else []):
            if not (0<s['turn']<len(turns) and turns[s['turn']-1][s['start']:s['end']]==s['quote']):
                raise ValueError('unverified conversation history')
        rows.append(LinkedIssue(object=r['name'],source=CODES[r['source']],topic=r['topic'],
            kind=r['kind'],sentiment=r['sentiment'],experience=r['experience'],turn=r['turn'],
            evidence=r['evidence'][0],state=r['state'],event={**link,'mentions':list(link['mentions'])},
            actor='unknown',claim='query' if r['kind']=='inquiry' else 'other',request=''))
    return rows


def target(text,value):
    v=value.strip()
    return v.upper() if v and len(v)<=24 and re.search(r'(?<![a-zA-Z0-9])'+re.escape(v)+r'(?![a-zA-Z0-9])',text,re.I) else ''


def combine(values):
    signs=set(values)-{'neutral','unknown'}
    return 'mixed' if len(signs)>1 else next(iter(signs),'neutral')


def compile_delta(raw, turns, spans, order, rows, excluded=(), *, subject=None):
    lines={i['line_id']:i for i in (order or {}).get('line_items',[])}
    now=len(turns)
    current=turns[-1]
    old=len(rows)
    needs,links,reads=[],[],[]
    limits=ground.constraints(spans,now,raw.limits)
    actions,control_clauses=context_links.bind_controls(raw,spans,current)
    if not rows and actions=={'staff_handoff'} and not any(d.role!='context' for d in raw.items):
        matched=[key for key,s in spans.items() if s['turn']==now and operations.handoff_request(s['quote'])]
        if len(matched)==1:
            # First contact can consist solely of a question about reaching a person.
            raw=raw.model_copy(update=dict(items=[Delta(clause=matched[0],role='question',subject='support',
                sku='',topic='other',tone='neutral',read='none')]))
    title_limit=scope.title_restriction(subject,current,actions,(order or {}).get('id'))
    if title_limit:
        limits.append(title_limit)
        links.append(dict(reason='title_opt_out',evidence=title_limit))
    changed=set()
    replacements={}
    incidents={}
    appreciations={}
    qualifiers={}
    purposes={}
    feelings={}
    product_preferences=[]
    variant_context={}
    variant_modifiers={}
    care_context={}
    leads={}
    premises={}
    accepted=set()
    linked_clauses=set()
    reports=support.order_reports(raw.items,spans,order,excluded,now)
    if reports:
        items=[]
        for item in raw.items:
            if expected:=reports.get(id(item)):
                item=item.model_copy(update=dict(role='complaint',subject='shipping',read='ordered',
                    tone='negative',feeling=expected.feeling,topic='wrong_variant'))
                premises[id(item)]=[spans[expected.clause]]
                links.append(dict(reason='reported_difference',observed=item.clause,expected=expected.clause))
            items.append(item)
        raw=raw.model_copy(update=dict(items=items))
    payments,comparisons=support.payment_links(raw.items,spans,rows,lines,excluded)
    for candidate in raw.items:
        clause=spans[candidate.clause]
        if owner:=support.past_question(candidate,clause,raw.items):
            linked_clauses.add(id(candidate))
            links.append(dict(reason='past_question',clause=candidate.clause,addressee=owner.subject))
            continue
        if candidate.subject=='product' and support.claimed_purchase(candidate,clause):
            accepted.add(id(candidate))
        elif owner:=(comparisons.get(id(candidate)) or support.question_purpose(candidate,clause,raw.items,spans)
                     or support.introduced_incident(candidate,clause,raw.items,spans)
                     or (not scope.acceptance(raw.items,spans,now,clause)
                         and context_links.care_owner(candidate,clause,raw.items,spans))
                     or support.observation_link(candidate,clause,raw.items,spans,len(lines)==1)):
            linked_clauses.add(id(candidate))
            premises.setdefault(id(owner),[]).append(clause)
        parent=context_links.question_context(candidate,clause,raw.items,spans,len(lines)==1)
        if parent and not (candidate.role=='observation' and scope.acceptance(raw.items,spans,now,clause)):
            linked_clauses.add(id(candidate))
            leads.setdefault((parent,'' if len(lines)==1 else candidate.sku),[]).append(clause)
        if parent:=context_links.care_purpose(candidate,raw.items,spans):
            care_context[(candidate.sku,parent)]=spans[candidate.clause]
        if parent:=context_links.variant_owner(candidate,raw.items,spans):
            # Reuse the same verified modifier at the evidence and Writer boundaries.
            # A wearer's experience can sit in the same clause as the intended option.
            scope_span=literal_span(candidate,spans,now)
            variant_modifiers[id(candidate)]=scope_span
            variant_context[id(parent)]=scope_span
    for d in raw.items:
        peer=ground.affect_owner(d,raw.items,spans,now)
        if peer:
            feelings.setdefault(id(peer),[]).append(spans[d.clause])
    aliases=ground.correction_aliases(raw.items,spans,rows[:old],now)
    scoped=list(operations.policy_items(raw.items,spans,lines,rows,excluded,now,premises,links))
    for d in ground.atomic_items(scoped,spans):
        known_purchase=id(d) in accepted
        disclaimer=scope.explicit_acceptance(d,spans[d.clause],raw.items,spans)
        if disclaimer:
            links.append(dict(reason='accepted_observation',evidence=disclaimer))
        if known_purchase or disclaimer:
            d=d.model_copy(update=dict(role='observation',subject='product',read='none'))
        if (support.limit_only(d,spans[d.clause],limits) or
                (not d.prior and d.change=='none' and d.subject in ('support','after_sales','unspecified')
                 and d.role!='question' and ground.REFUSED_STEP.match(spans[d.clause]['quote']))):
            links.append(dict(reason='communication_constraint',quote=spans[d.clause]['quote']))
            continue
        if id(d) in linked_clauses:
            links.append(dict(reason='question_context',clause=d.clause))
            continue
        if id(d) in aliases:
            links.append(aliases[id(d)])
            continue
        if ground.affect_owner(d,raw.items,spans,now):
            continue
        if spans[d.clause] in care_context.values() and context_links.care_purpose(d,raw.items,spans):
            links.append(dict(reason='care_purpose',quote=spans[d.clause]['quote']))
            continue
        if id(d) in variant_modifiers:
            links.append(dict(reason='variant_purpose',quote=variant_modifiers[id(d)]['quote']))
            continue
        if d.role=='context':
            if 1<=d.prior<=old and rows[d.prior-1].kind=='complaint':
                rows[d.prior-1].event['mentions'].append(literal_span(d,spans,now))
            links.append(dict(reason='background',clause=d.clause))
            continue
        clause,affect=ground.evidence(d,spans,now)
        own_words=(d.role=='praise' and ground.separate_view(d,clause,raw.items))
        span=literal_span(d,spans,now,narrow=own_words)
        if intro:=support.store_intro(d,clause,raw.items,spans,current):
            span=intro
            links.append(dict(reason='incident_location',evidence=intro))
        title=context_links.header_evidence(d,subject,clause)
        if ground.incidental(d,clause) or context_links.wrapping_context(d,clause,raw.items,spans,rows[:old]):
            links.append(dict(reason='missing_context',quote=span['quote']))
            continue
        if context_links.count_background(d,clause,raw.items,spans):
            links.append(dict(reason='expectation_only',quote=span['quote']))
            continue
        if intended:=context_links.reason_for_size(d,raw.items,spans):
            purposes[(d.sku,intended)]=clause
            links.append(dict(reason='size_purpose',quote=span['quote']))
            continue
        if next_question:=context_links.component_scope(d,raw.items,spans,rows[:old]):
            qualifiers[(d.sku,next_question)]=clause
            links.append(dict(reason='component_scope',quote=span['quote']))
            continue
        if context_links.evaluates_own_work(d,clause) and any(p.role=='question' for p in raw.items):
            links.append(dict(reason='personal_project',quote=clause['quote']))
            continue
        if d.role=='praise' and ground.courtesy(d,clause['quote']):
            links.append(dict(reason='acknowledgement',quote=clause['quote']))
            continue
        if d.role in ('praise','preference','personal_fit') and ground.reported_only(d,clause):
            links.append(dict(reason='reported_opinion',quote=span['quote']))
            continue
        if context_links.shopping_background(d,raw.items,spans):
            links.append(dict(reason='purchase_context',quote=span['quote']))
            continue
        if len(lines)==1 and context_links.extra_fit_question(d,raw.items,spans):
            links.append(dict(reason='fit_context',quote=clause['quote']))
            continue
        if revision:=ground.revised_store(d,raw.items,spans,rows[:old]):
            index,cleared=revision
            rows[index-1].event['mentions'].append(cleared)
            d=d.model_copy(update=dict(prior=index,change='corrected'))
            links.append(dict(reason='location_cleared',concern=rows[index-1].event['task_id'],quote=cleared['quote']))
        prev=rows[d.prior-1] if 1<=d.prior<=old else None
        question=d.role=='question'
        if (d.role=='preference' and d.tone in ('positive','neutral') and 'exchange_entry' in actions
                and target(current,d.target) and d.clause in control_clauses
                and not d.prior and d.change=='none'):
            # A selected option belongs to the control and does not attest to an experience.
            if clause not in limits:
                limits.append(clause)
            links.append(dict(reason='control_choice',quote=clause['quote'],target=target(current,d.target)))
            continue
        if d.role=='preference' and (d.subject!='product' or d.tone in ('neutral','positive')):
            if d.subject=='product' and not d.target and not scope.limits_in(span['quote']):
                product_preferences.append(span)
            if span not in limits:
                limits.append(span)
            continue
        if question and d.subject=='product' and ground.description_only(clause['quote']) and not ground.SEEK_RESOURCE.search(clause['quote']) and any(
                other.role=='question' and other.clause!=d.clause and (other.sku==d.sku
                or not d.sku and ground.WRAPPING.search(clause['quote']))
                and not ground.description_only(spans[other.clause]['quote']) for other in raw.items):
            links.append(dict(reason='search_context',quote=clause['quote']))
            continue
        contact=(question and d.subject=='support' and 'staff_handoff' in actions and not d.sku
                and not d.prior and d.change=='none' and d.read=='none'
                and operations.handoff_request(d.words or clause['quote']))
        if contact and rows:
            links.append(dict(reason='workflow_control',control='staff_handoff',quote=span['quote']))
            continue
        evidence_role=ground.proof_context(d,clause['quote'],turns) if question else None
        if (question and d.read in ('exchange','procedure','none') and d.clause in control_clauses
                and not evidence_role):
            links.append(dict(reason='workflow_control',quote=span['quote']))
            continue
        if d.prior in replacements and d.role=='complaint':
            replacements[d.prior].event['mentions'].append(span)
            if d.feeling and d.feeling in current:
                replacements[d.prior].sentiment=combine([replacements[d.prior].sentiment,d.tone])
            continue
        if operations.same_update(prev,d,clause,now,changed,replacements):
            prev.event['mentions'].append(prev.event['change_span'])
            prev.event.update(change=d.change,change_span=clause)
            prev.state='resolved'
            prev.outcome=d.change
            links.append(dict(reason='terminal_after_correction',concern=prev.event['task_id'],quote=clause['quote']))
            continue
        if prev and prev.state!='current':
            prev=None
        line=next((l for l in lines.values() if l['sku']==d.sku),None)
        # SKU is chosen against an authorized order, not against an ordinal in the message.
        referent=context_links.local_referent(d,clause,spans,lines.values(),raw.items)
        if referent:
            line,lead=referent
            links.append(dict(reason='local_referent',original=d.sku,sku=line['sku'],quote=lead['quote']))
        elif len(lines)>1 and d.subject not in ('store','support'):
            named=ground.item_for(d.words,lines.values()) if question else None
            if named:
                line=named
            elif line is None and d.subject=='product':
                line=ground.item_for(clause['quote'],lines.values()) or (lines.get(prev.event.get('line_id')) if prev else None)
            elif line is None and prev:
                line=lines.get(prev.event.get('line_id'))
        if not line and len(lines)==1 and (question or d.subject=='product'):
            line=next(iter(lines.values()))
        restricted=line and line['line_id'] in excluded
        if restricted:
            line=None
        if d.role=='update' and d.change in ('corrected','none') and ground.is_ack(clause['quote']):
            if not prev:
                candidates=[i for i in rows[:old] if i.kind=='complaint' and i.state=='current'
                            and i.source==d.subject and (not line or i.event['line_id']==line['line_id'])]
                if len(candidates)==1:
                    prev=candidates[0]
            if prev:
                prev.event['mentions'].append(clause)
                links.append(dict(reason='confirmation',concern=prev.event['task_id'],quote=clause['quote']))
                continue
        if (d.role=='update' and prev and prev.kind=='inquiry' and d.change=='corrected'
                and d.read in operations.ACTIONS and d.read!=prev.event.get('property')
                and any(p.role=='question' and p.read==d.read and (not d.sku or p.sku==d.sku)
                        and operations.remedy_antecedent(p.read,spans[p.clause],spans)==clause for p in raw.items)):
            prev.state='historical'
            prev.event.update(change='historical')
            links.append(dict(reason='corrected_question',concern=prev.event['task_id'],quote=clause['quote']))
            continue
        site_context=None
        if d.change!='none' and prev and prev.kind=='complaint':
            closure=support.change_wording(span,spans,d.change)
            if closure!=span and sum(x.kind=='complaint' and x.state=='current' for x in rows)==1:
                prev.event['mentions'].append(span)
                span=closure
            if d.change=='corrected' and d.subject==prev.source=='store':
                span,site_context=support.location_pair(span,clause,prev.evidence,spans)
                if site_context and site_context not in prev.event['mentions']:
                    prev.event['mentions'].append(site_context)
                detail=ground.correction_detail(span,prev.evidence,spans)
                if detail:
                    prev.event['mentions'].append(span)
                    span=detail
                    links.append(dict(reason='correction_detail',concern=prev.event['task_id'],quote=span['quote']))
            prev.state='corrected' if d.change=='corrected' else 'resolved'
            prev.event.update(change=d.change,change_span=span)
            prev.outcome=d.change
            changed.add(d.prior)
            if d.change!='corrected':
                continue
            if d.subject=='store':
                span=ground.store_change(span,prev.evidence,d.words)
            if d.role=='update':
                from src.application.relay_complaint_management import branch_for
                new_branch=branch_for(dict(source=SOURCES[d.subject],name='',evidence=[span['quote']]))
                if d.subject!='store' or not new_branch:
                    continue
                d=d.model_copy(update=dict(role='complaint',topic=prev.topic,tone=prev.sentiment))
            prev=None
        if d.role=='update':
            if prev:
                prev.event['mentions'].append(span)
                if prev.kind=='inquiry' and d.change in ('withdrawn','resolved'):
                    # A customer closing a question cannot keep it active by mentioning it.
                    prev.state='historical'
                    prev.event.update(change='historical',change_span=span)
                    changed.add(d.prior)
            continue
        prop=operations.contextual_read(d,clause['quote'])
        if question:
            if operations.requested_variant(d,raw,spans):
                prop='ordered'
            word=d.words if d.words and d.words in clause['quote'] else clause['quote']
            if d.subject=='product':
                prop=context_links.garment_field(prop,word)
            if bindings.comparison(prop,word):
                prop='price'
            if d.subject=='product' and context_links.USAGE_HISTORY.search((title or span)['quote']):
                prop='usage_history'
            if prop!=d.read:
                links.append(dict(reason='question_scope',before=d.read,after=prop,quote=clause['quote']))
            if evidence_role=='offered':
                links.append(dict(reason='offered_evidence_not_received',quote=clause['quote']))
                continue
            if evidence_role=='requested' or (line and len(lines)==1 and prop in ('procedure','spec','none')
                    and authority.review_evidence(d,clause,spans,now)):
                links.append(dict(reason='evidence_review',before=prop,quote=clause['quote']))
                prop='evidence'
        # A statement is outside this store's product catalogue and settlement authority.
        if d.subject=='billing' and d.role in ('complaint','question') and prop in ('none','procedure'):
            prop='statement_entry' if id(d) in payments else ('procedure' if question else 'none')
            line=None
        if question and prop=='none' and not contact:
            prop='procedure' if d.subject=='after_sales' else 'spec'
        source=d.subject
        if question:
            source='after_sales' if prop in ('procedure','return','exchange','postage','evidence') else 'product'
            if prop=='statement_entry' or (prop=='procedure' and d.subject=='billing') or contact:
                source=d.subject
            if prop=='price' and context_links.EXCHANGE_TERMS.search((title or clause)['quote']):
                source='after_sales'
        if prop!='ordered' and d.topic=='missing_part' and line and source=='shipping' and not re.search(
                r'快递|配送|整包|空包|carrier|driver|courier|empty parcel',span['quote'],re.I):
            source='product'
        if d.role=='complaint' and line and source in ('product','shipping'):
            ordered=support.verify_order(d,clause,raw.items,spans,prop)
            if ordered:
                source='shipping'
                prop='ordered'
            elif old<d.prior<=len(rows) and prop=='none' and d.change=='none':
                owner=rows[d.prior-1]
                if (owner.source==source and owner.kind=='complaint' and owner.event.get('sku')==line['sku']
                        and owner.event.get('property')=='ordered'):
                    prop='ordered'
        if source in ('store','support','shipping','billing') and prop=='none':
            line=None
        report=next((r for r in rows if r.kind=='complaint' and r.state=='current'
                     and r.source=='shipping' and r.event.get('property')=='ordered'
                     and r.event['line_id']==(line or {}).get('line_id')),None)
        if question and report and prop in ('ordered','spec','dimensions') and (
                prop=='ordered' or re.search(r"订单|下单|核[对实一下]|ordered|order\b|double.check|paid for",spans[d.clause]['quote'],re.I)):
            report.event['mentions'].append(span)
            if prop=='ordered' and not authority.DISPATCH_QUERY.search(clause['quote']):
                report.event['purchase_check']=span
            links.append(dict(quote=span['quote'],concern=report.event['task_id'],reason='verify_report'))
            continue
        # A personal fit report is an observation in the V3 event vocabulary, not an
        # action preference, a new query, or an incident to count as a quality signal.
        fit=d.role=='personal_fit'
        if fit:
            if not (line and line.get('category')=='apparel' and line['sku']==d.sku
                    and source=='product' and d.change=='none' and prop=='none' and d.tone=='neutral'
                    and not d.feeling and d.topic in ('comfort','other') and span['turn']==now):
                raise ValueError('Incompatible personal observation')
            d=d.model_copy(update=dict(topic='comfort'))
        obs={'observation':'incident','complaint':'incident','personal_fit':'preference'}.get(d.role,d.role)
        kind={'question':'inquiry','observation':'negative_experience','preference':'negative_experience',
              'personal_fit':'negative_experience'}.get(d.role,d.role)
        name=line['name'] if line else (span['quote'].strip()[:96] or source)
        tone='positive' if kind=='praise' else d.tone
        if kind=='complaint' and tone=='negative' and d.change=='none':
            # Negative experience is independent of an explicitly expressed feeling.
            # The predicate of a physical inability alone does not express an attitude.
            functional=re.fullmatch(r'(?:根本|完全|已经|一直|都|就)?(?:没法|不能|无法|没办法|不能再).{1,6}|[\u4e00-\u9fa5]{1,3}不(?:了|起来|上|动|开|住|进去|出来|成)|(?:can[’\x27]t|cannot|unable to) (?:use|open|fit|close|turn on|carry|wear)(?: it)?',d.feeling,re.I)
            if not d.feeling or d.feeling not in current or functional or (
                    scope.SENSATION.fullmatch(d.feeling.strip()) and not ground.FEELING.search(clause['quote'])):
                tone='neutral'
        exp='neutral' if fit else 'positive' if kind=='praise' else 'unknown' if question else 'negative'
        lid=(line or {}).get('line_id')
        oid=(order or {}).get('id')
        size='' if fit else target(current,d.target)
        target_ref=None
        attribute_from=None
        label=None
        if question and line:
            if prop=='dimensions' and not bindings.SIZE.fullmatch(size) and (choice:=bindings.measurement_option(clause,line)):
                size,label=choice
            if not size:
                size,target_ref=bindings.variant(prop,clause['quote'],rows,oid,line,turn=now,current=current)
            if operations.different_care_predicate(prev,prop,clause):
                links.append(dict(reason='independent_care_question',previous=prev.event['task_id'],quote=clause['quote']))
                prev=None
            if support.changed_target(prev,prop,line['sku'],size):
                # A new option needs a new lookup. Preserve the prior question identity
                # for an explicit correction without importing the earlier value.
                if prop=='dimensions' and d.change=='corrected':
                    attribute_from=prev.event['task_id']
                links.append(dict(reason='distinct_variant',previous=prev.event['task_id'],target=size,quote=clause['quote']))
                prev=None
            if (prev and prev.event.get('purpose') and prev.event.get('property')=='ordered'
                    and prop=='dimensions'):
                prev=None
            if prev and prev.event.get('property')!=prop and (
                    {prop,prev.event.get('property')}=={'return','exchange'} or
                    'price' in (prev.event.get('property'),prop) or {prop,prev.event.get('property')}=={'stock','dimensions'}):
                prev=None
        if kind=='complaint' and tone=='negative' and ground.PHYSICAL.search(d.feeling) and not ground.FEELING.search(d.feeling):
            tone='neutral'
        if kind=='complaint':
            tone=context_links.expressed(d,clause,tone)
        if kind=='complaint' or d.role=='observation' and not (disclaimer or known_purchase):
            earlier=ground.related_incident(d,span,rows,old,source,lid)
            if earlier and d.change=='none':
                if span not in earlier.event['mentions']:
                    earlier.event['mentions'].append(span)
                if ground.IMPACT_EXTERNAL.search(span['quote']):
                    earlier.event['consequence']=span
                earlier.sentiment=combine([earlier.sentiment,tone])
                links.append(dict(reason='additional_incident_evidence',concern=earlier.event['task_id'],quote=span['quote']))
                continue
        if question:
            related=[r for r in reversed(rows) if r.kind=='inquiry' and r.state=='current'
                     and r.event['line_id']==lid and r.source==source
                     and not support.changed_target(r,prop,(line or {}).get('sku'),size)]
            if not prev and len(related)==1 and scope.refines_composition(related[0],prop,span['quote'],now):
                prev=related[0]
                links.append(dict(reason='composition_detail',concern=prev.event['task_id'],quote=span['quote']))
            if not prev and related and ground.REFINE.search(current) and related[0].event.get('property')==prop:
                prev=related[0]
            if related and related[0].turn==now:
                earlier=related[0]
                join=(('stock_target' if operations.option_and_lookup(earlier,prop,size,clause,span) else None)
                      or operations.followup(earlier,prop,clause) or ground.same_turn_question(earlier,prop,span,clause)
                      or context_links.shared_property(earlier,prop,span,clause))
                if join:
                    for extra in [span,clause]:
                        if extra not in earlier.event['mentions']:
                            earlier.event['mentions'].append(extra)
                    if join=='unit':
                        earlier.event['qualification']=clause
                    if join=='care_method':
                        earlier.event['care_method']=clause
                    if join=='care_prerequisite':
                        earlier.event['care_step']=clause
                    # Preserve the exact additional predicate with the read it narrowed.
                    # The whole clause can include unrelated requests, praise or a limit.
                    if (prop==earlier.event.get('property') and span!=earlier.event['mentions'][0]
                            and (not size or size==earlier.event.get('target'))):
                        earlier.event.setdefault('refinements',[]).append(dict(
                            property=prop,target=earlier.event.get('target') or '',evidence=span))
                    links.append(dict(reason=join,concern=earlier.event['task_id'],quote=span['quote']))
                    continue
        anchor=(d.clause,source,lid)
        if kind=='praise' and lid:
            key=(source,lid)
            if key in appreciations:
                same=appreciations[key].event
                if span not in same['mentions']:
                    same['mentions'].append(span)
                links.append(dict(reason='same_subject_praise',concern=same['task_id'],quote=span['quote']))
                continue
        if kind=='complaint' and anchor in incidents:
            earlier,origin=incidents[anchor]
            if ground.same_report(origin,d,clause['quote']):
                earlier.sentiment=combine([earlier.sentiment,tone])
                if span not in earlier.event['mentions']:
                    earlier.event['mentions'].append(span)
                links.append(dict(reason='consequence_of_same_incident',concern=earlier.event['task_id'],quote=span['quote']))
                continue
        if prev and (obs=='preference')!=(prev.event.get('observation')=='preference'):
            prev=None
        if prev and prev.kind==kind and prev.event['line_id']==lid and prev.source==source:
            if prev.event['mentions'][-1]!=span:
                prev.event['mentions'].append(span)
            if tone!='neutral':
                prev.sentiment=combine([prev.sentiment,tone])
            i=prev
            if question and not size:
                size=prev.event.get('target','')
        else:
            uid=digest([oid,span,source,lid,kind,prop,len(rows)])[:20]
            link=dict(version=PROFILE,origin='delta',order=oid,observation=obs,stance='objection' if kind=='complaint' else 'none',
                risk='none',mentions=[span],change='none',change_span=None,line_id=lid,sku=(line or {}).get('sku'),
                task_id=uid,history=[],lookup='NOT_QUERIED')
            if question:
                link['concern_id']=uid
            i=LinkedIssue(object=name,source=source,topic=d.topic,kind=kind,evidence=span['quote'],request='',
                turn=now,state='current',claim='query' if question else 'observed_outcome' if obs=='incident' else 'other',
                actor='unknown',sentiment=tone,experience=exp,event=link)
            rows.append(i)
        if kind=='complaint':
            if intro:
                i.event['incident_detail']=clause
            incidents[anchor]=(i,d)
            if d.change=='corrected' and d.prior:
                if d.prior<=old and rows[d.prior-1].state=='corrected':
                    original=rows[d.prior-1]
                    i.event['replaces']=original.event['task_id']
                    if source==original.source=='store' and original.turn<now:
                        i.event['previous_report']=original.event.get('incident_detail') or original.event['mentions'][0]
                replacements[d.prior]=i
                if span!=clause:
                    i.event['mentions'].append(clause)
        if kind=='praise' and lid:
            appreciations[(source,lid)]=i
        link=i.event
        if (kind=='complaint' and source=='product' and prop=='none' and not prev
                and d.change=='none' and (observation:=ground.reported_contrast(clause,d.words))):
            link['reported_observation']=observation
        if attribute_from:
            link['attribute_from']=attribute_from
        if fit:
            link['personal_fit']=True
        if own_words and span!=clause:
            link['own_view']=span
        for premise in premises.get(id(d),[]):
            if premise not in link['mentions']:
                link['mentions'].append(premise)
                if question:
                    link['question_context']=premise
        if site_context:
            if site_context not in link['mentions']:
                link['mentions'].append(site_context)
            link['location_evidence']=site_context
        if title:
            link['subject_span']=title
        if label:
            link['target_evidence']=label
        if target_ref and target_ref['task_id']!=link['task_id']:
            basis=next((s for s in reversed(target_ref['mentions']) if target(s['quote'],size)),None)
            if basis and basis not in link['mentions']:
                link.update(target_from=target_ref['task_id'],target_evidence=basis)
                links.append(dict(reason='prior_variant',concern=link['task_id'],from_task=target_ref['task_id']))
        if kind=='complaint' and source=='shipping' and prop=='ordered' and len(lines)==1:
            context=ground.delivery_support(span,spans,now)
            if context and context not in link['mentions']:
                link['mentions'].append(context)
        if d.role=='observation':
            if known_purchase:
                link['accepted_span']=clause
            consent=scope.acceptance(raw.items,spans,now,clause)
            if consent and consent not in link['mentions']:
                link['mentions'].append(consent)
                link['accepted_span']=consent
        if question:
            for lead in leads.get((d.clause,'' if len(lines)==1 else d.sku),[]):
                if lead not in link['mentions']:
                    link['mentions'].append(lead)
                link['question_context']=lead
        if question and span!=clause and clause not in link['mentions']:
            link['mentions'].append(clause)
        if referent and referent[1] not in link['mentions']:
            link['mentions'].insert(1,referent[1])
            link['subject_context']=referent[1]
        # Keep the antecedent of a third-person question verifiable on multi-line orders.
        if (question and line and len(lines)>1 and not ground.item_for(clause['quote'],lines.values())
                and re.search(r'\b(?:he|she|they|hers?|his|them|their)\b|她|他',clause['quote'],re.I)):
            lead=spans.get(d.clause-1)
            if (lead and lead['turn']==now and ground.item_for(lead['quote'],lines.values())==line
                    and lead not in link['mentions'] and not ground.REVISE.search(lead['quote'])):
                link['mentions'].insert(1,lead)
                link['subject_context']=lead
        if question and (purpose:=care_context.get((d.sku,d.clause))) and purpose not in link['mentions']:
            link['mentions'].insert(1,purpose)
            link['care_context']=purpose
        if question and (intent:=variant_context.get(id(d))):
            if intent not in link['mentions']:
                link['mentions'].append(intent)
            link['variant_purpose']=intent
        if question and (reason:=purposes.get((d.sku,d.clause))):
            link['mentions'].insert(1,reason)
            link['purpose']=reason
        if question and (lead:=qualifiers.get((d.sku,d.clause))):
            link['mentions'].insert(1,lead)
            link['component_context']=lead
        if question and line and len(lines)==1 and prop in ('stock','dimensions','price'):
            lead=context_links.variant_basis(spans,clause,size)
            if lead and lead not in link['mentions']:
                link['mentions'].insert(1,lead)
                link['variant_context']=lead
                links.append(dict(reason='target_context',concern=link['task_id'],quote=lead['quote']))
        if question and line and len(lines)==1 and prop in ('spec','dimensions'):
            prior_text=context_links.measurement_basis(spans,clause)
            if prior_text and prior_text not in link['mentions']:
                link['mentions'].insert(1,prior_text)
                link['qualification']=prior_text
                links.append(dict(reason='dimension_requirement',concern=link['task_id'],quote=prior_text['quote']))
        if (question and line and len(lines)==1
                and (lead:=operations.remedy_antecedent(prop,clause,spans) or support.process_lead(prop,clause,spans))
                and lead not in link['mentions']):
            link['mentions'].insert(1,lead)
            link['subject_context']=lead
            links.append(dict(reason='remedy_antecedent',concern=link['task_id'],quote=lead['quote']))
        if question and line and source=='product' and operations.VERIFY.fullmatch(clause['quote']):
            # The model may return only the verification clause. Add the adjacent
            # assertion to this item iff the order permits a unique reference.
            prior_text=next((s for s in spans.values() if operations.co_reference(s,clause)=='verify'),None)
            if prior_text and prior_text not in link['mentions'] and (
                len(lines)==1 or ground.item_for(prior_text['quote'],lines.values())==line):
                link['mentions'].insert(1,prior_text)
                links.append(dict(reason='question_antecedent',concern=link['task_id'],quote=prior_text['quote']))
        for expression in feelings.get(id(d),[]):
            if expression not in link['mentions']:
                link['mentions'].append(expression)
            i.sentiment=combine([i.sentiment,'negative'])
        if affect and affect not in link['mentions'] and kind in ('praise','complaint'):
            link['mentions'].append(affect)
        if question and restricted:
            link['read_limit']='customer exclusion'
        link.update(property=prop,target=size)
        if obs=='incident' and re.search(r'漏电|漏水|冒烟|触电|火花|leak|smoke|spark|shock',current,re.I):
            link['risk']='safety'
        if not question and kind!='complaint':
            continue
        packing=False
        if kind=='complaint' and line and source=='product' and prop in ('none','contents'):
            packing=support.packing_report(d,clause,prop)
            if packing:
                link['missing_component']=True
            if prop=='contents' and (not packing or not support.listed_components(line)):
                prop='none'
        link['property']=prop
        if prop in READS:
            service,mode=READS[prop]
        else:
            service,mode=('missing' if packing else 'complaint','none')
        focus='exchange_policy' if prop=='exchange' else 'garment_measurement' if prop=='dimensions' and size else 'standard'
        n=LinkedNeed(kind=service,mode='question' if question or prop in READS else 'problem',quote=span['quote'],
            item=line['name'] if line else '',separate=False,variants=[size] if size else [],
            condition='',review_needed=False,read=mode,focus=focus)
        needs.append(n)
        if mode!='none':
            link.update(read=mode,property=prop)
            reads.append((i,line,n))
        links.append(dict(quote=n.quote,concern=link['task_id'],read=mode))
    if any(i.kind=='inquiry' and i.turn==now for i in rows):
        for i in rows[:old]:
            # A short source clarification can re-read an old question. Its answer
            # remains attributable this turn, but a subsequent new question is the focus.
            if (i.kind=='inquiry' and i.state=='current' and i.event.get('property')=='ordered'
                    and i.event['mentions'][-1]['turn']==now
                    and context_links.ORDER_RESTATEMENT.fullmatch(i.event['mentions'][-1]['quote'])
                    and any(new.kind=='inquiry' and new.turn==now and new.event.get('property')!='ordered'
                            and new.event['mentions'][0]['start']>=i.event['mentions'][-1]['end'] for new in rows[old:])):
                i.event['clarified_turn']=now
                i.state='historical'
                i.event['change']='historical'
            if i.kind=='inquiry' and i.event['mentions'][-1]['turn']!=now:
                i.state='historical'
                i.event.update(change='historical')
    authority.attach_materials(rows,spans,order,now)
    for focus in sorted(actions):
        size=target(current,raw.target)
        if size and operations.ACTIONS['exchange'].fullmatch(size):
            size=''
        if focus=='exchange_entry' and not size:
            size=next((i.event['target'] for i in reversed(rows) if i.event.get('target')), '')
        needs.append(LinkedNeed(kind={'exchange_entry':'exchange','staff_handoff':'human'}.get(focus,'complaint'),
            mode='request',quote=current[:480],item='',separate=False,variants=[size] if size else [],focus=focus,
            condition='',review_needed=False,read='none'))
    if not rows:
        raise ValueError('no unambiguous matter')
    plan=ComplaintPlan(issues=rows,needs=needs,
        complaint_intent='yes' if any(i.kind=='complaint' and i.state=='current' for i in rows) else 'no',
        expressed_sentiment=combine(i.sentiment for i in rows),experience_polarity=combine(i.experience for i in rows),
        material_unavailable_quote='',locale='zh' if re.search(r'[\u4e00-\u9fff]',current) else 'en')
    plan._last_display=None
    plan._records=rows
    plan._reads=reads
    plan._dispositions=links
    plan._use_reads=True
    limits=scope.bound_limits(limits,turns,subject)
    choices=scope.action_limits([s for s in limits if s!=title_limit])
    if title_limit:
        typed=scope.limits_in(title_limit['quote'])
        action=next((a for a in ('email_only','no_purchase','no_case') if a in typed),'no_case')
        choices.append(dict(action=action,evidence=title_limit))
    plan._delta=dict(limits=limits,choices=choices,actions=sorted(actions),turn=now,changed=sorted(changed),texts=turns)
    if product_preferences:
        plan._delta['product_preferences']=product_preferences
    return plan


def analyze(provider,identity,turns,phase,order,previous,context,subject):
    numbered,spans=anchors(turns)
    rows=restore(previous,turns,order)
    lines={i['sku']:[i['name'],store_api.english_name(i),i['variant']] for i in (order or {}).get('line_items',[])}
    history={n:[r.kind,r.source,r.event['line_id'],r.event.get('property'),r.evidence,r.state]
             for n,r in enumerate(rows,1)}
    payload=dict(subject=subject,lines=lines,prior=history,current=numbered[-1],earlier=turns[:-1],
                 last_reply=(context or {}).get('previous_displayed_reply'))
    rules,schema=analysis_contract(order)
    tool=dict(type='function',function={**PLAN_TOOL['function'],'parameters':schema})
    result=provider.invoke(identity+':analysis','interpret',[('system',rules),('human',packed(payload))],phase=phase,tool=tool)
    try:
        raw=Changes.model_validate(result['tool_args'])
        excluded=((context or {}).get('current_binding') or {}).get('excluded_line_ids') or []
        plan=compile_delta(raw,turns,spans,order,rows,excluded,subject=subject)
        plan._last_display=(context or {}).get('previous_displayed_reply')
        return plan,result
    except (KeyError,IndexError,TypeError,ValueError) as error:
        raise InterpretationRejected(result) from error
