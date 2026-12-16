"""Resolve reads by task and carry checked excerpts through the original delivery transaction."""
from contextlib import closing
import json
import re

from src.application import relay_service as service
from src.application import relay_v4_context as context_links
from src.application import relay_v4_contract as contract
from src.application import relay_v4_authority as authority
from src.application import relay_v4_support as support
from src.application import relay_v4_bindings as bindings
from src.application import relay_v4_terms as terms
from src.application import relay_v4_operations as operations
from src.application import relay_v4_scope as scope_check
from src.application import relay_v4_grounding as ground
from src.application import relay_intelligence as intelligence
from src.application.relay_claim_verification import inspect
from src.application.relay_concerns import BoundChat, BoundMail, evidence_hint
from src.application.relay_events import safe_preview, HAZARD, ELECTRIC, FILED
from src.application.relay_exchange import facts_for, garment_measurement
from src.application.relay_response_fidelity import Verdict, sentences
from src.application.relay_service_plan import deliver
from src.application.relay_v4_analysis import PROFILE
from src.application.relay_v4_staff import staff_summary
from src.infrastructure.relay_exchange import quote, garment_record
from src.infrastructure.relay_ledger import packed
from src.domain.contracts import digest


def fetch(store,order,line,prop,size):
    """Only read the selected field of one line. Unknown attributes remain open questions."""
    if not line:
        return [],'NEEDS_OBJECT'
    if prop=='evidence':
        hint=evidence_hint(order,line)
        return [hint],hint['lookup_state']
    if prop in ('return','exchange'):
        record=service.policy(order,line,prop)
        rule=(order.get('line_services',{}).get(line['line_id']) or {}).get('policy')
        context_links.delivery_basis(record,rule,prop)
        return [record],'FOUND' if record['value']=='within_window' else 'UNKNOWN'
    if prop in ('usage_history','procedure','postage'):
        return [],'NOT_ACCESSIBLE'
    if prop=='price' and not (size and store):
        return [],'NOT_ACCESSIBLE' if size else 'NEEDS_OBJECT'
    if prop=='dimensions' and size and line.get('category')=='apparel':
        if not store:
            return [],'NOT_ACCESSIBLE'
        with closing(store.connect()) as db:
            data,status=garment_record(db,order['id'],line['line_id'],line['sku'],size)
        if not data:
            return [],status
        record=garment_measurement(order,line,size,data)
        record.update(ordered_variant=line.get('variant'),chest_cm=data['chest_cm'])
        return [record],status
    if prop in ('price','stock') and size and store:
        with closing(store.connect()) as db:
            data=quote(db,order['id'],line['line_id'],size)
        if prop=='price':
            return bindings.price(order,line,size,data)
        if data and data.get('target_sku'):
            selected=[f for f in facts_for(order,line,size,data) if f['tool']=='check_exchange_inventory']
            return selected,'UNKNOWN' if selected[0]['value']=='unknown' else 'FOUND'
    if prop=='stock':
        found=list(service.inventory(order,line,[size] if size else []))
        if size and len(found)==1:
            f=found[0]
            records=order['line_services'][line['line_id']]['availability_records']
            checked=[r for r in records if r['variant']==f.get('variant')]
            if len(checked)==1 and checked[0].get('quantity') is not None and f['value'] in ('available','unavailable'):
                r=checked[0]
                f.update(quantity=r['quantity'],sku=r['sku'],stock_store_id=order['store_id'])
                return found,'FOUND'
        return found,'UNKNOWN'
    if prop!='ordered':
        detail=service.with_scope(order,'product','verified',line['description'],'',line=line,
            tool='get_product',field='description',record_ids=[line['product_id']])
        if prop in ('contents','care','material'):
            return [detail],'RECORD_READ'
    purchased=service.order_contents(order,line=line)
    purchased.update(ordered_variant=line['variant'],units=line['quantity'],sku=line['sku'])
    if prop=='ordered':
        return [purchased],'FOUND'
    return [purchased,detail],'RECORD_READ'


def need_words(link,report):
    return next((m['quote'] for m in reversed(link['mentions']) if m!=report['proof']
                and m!=report.get('non_upload')),link['mentions'][0]['quote'])


_CONTROLS={('exchange_entry','confirm'):'exchange_confirmation_available',
           ('exchange_entry','evidence'):'evidence_before_exchange',
           ('exchange_entry','direct'):'exchange_confirmation_unavailable',
           ('staff_handoff','human'):'staff_handoff_available'}


def reconcile_controls(plan,decision):
    """Do not carry a superseded transaction's instructions into a read-only answer."""
    actions=plan._delta['actions']
    active=decision.get('service_plan') or {}
    old=active.get('active_action_copy',[])
    reset=('exchange_entry' not in actions and (decision.get('intent') or {}).get('service_kind')=='exchange')
    if not actions and decision['route'] in ('evidence','confirm'):
        reset |= (not any(i.kind=='complaint' and i.state=='current' for i in plan._records)
                  or any(i.kind=='inquiry' and i.turn==plan._delta['turn'] for i in plan._records))
    path='direct' if reset else decision['route']
    allowed={_CONTROLS.get((action,path)) for action in actions}
    planned=[key for key in old if key not in _CONTROLS.values() or key in allowed]
    # A review control is rendered once, from this turn's accepted target.
    planned=[key for key in planned if key!='evidence_before_exchange']
    if reset or planned!=old:
        decision=dict(decision)
        if reset:
            decision.update(route=path,intent=None)
            decision.pop('evidence_control',None)
            decision.pop('instruction',None)
        if active:
            decision.update(service_plan=dict(active,path=path,action_scope=decision.get('intent'),
                                             active_action_copy=planned))
    return decision,planned


def resolve(plan,order,facts,decision,channel,store):
    delta=plan._delta
    actions=delta['actions']
    decision,planned=reconcile_controls(plan,decision)
    original=list(facts)
    facts=[f for f in facts if f['value'] in planned or f.get('record_kind') or
           f.get('key') in ('refund','delivery','return_tracking','postage') or
           ('exchange_entry' in actions and f.get('tool') in ('check_size_exchange_policy','check_exchange_inventory'))]
    if 'exchange_entry' in actions and decision['route']=='evidence':
        target=next((n.variants[0] for n in plan.needs if n.focus=='exchange_entry' and n.variants),'')
        zh_goal='换成 '+target if target else '换货'
        en_goal='for '+target if target else 'of your exchange'
        facts.append(service.with_scope(order,'policy','evidence_before_exchange',
            f'如需继续核查{zh_goal}，可在下方上传照片或选择无法提供。当前尚未提交或预留。',
            f'To continue the review {en_goal}, choose Upload photo or No photo available below. Nothing has been submitted or reserved.',
            tool='review_controls'))
        decision=dict(decision,service_plan={**(decision.get('service_plan') or {}),
            'active_action_copy':[*planned,'evidence_before_exchange']})
    lines={x['line_id']:x for x in (order or {}).get('line_items',[])}
    rules=(order or {}).get('line_services',{})
    tasks=[]
    coverage=[]
    requests=contract.read_index(plan)
    for i in plan._records:
        link=i.event
        if (i.state!='current' and link.get('clarified_turn')!=delta['turn']
                and (link.get('change_span') or {}).get('turn')!=delta['turn']):
            continue
        if link['mentions'][-1]['turn']!=delta['turn'] and not (link.get('change_span') or {}).get('turn')==delta['turn']:
            continue
        indices=[]
        state='NOT_QUERIED'
        if link['task_id'] in requests:
            request,line,questions=requests[link['task_id']]
            selected,state=request.lookup(fetch,store,order,line,link.get('read_limit'),facts)
            for f in selected:
                if link['property']=='ordered':
                    f=authority.order_basis(order,f,link['mentions'],delta['turn'],disputed=i.kind=='complaint')
                if f not in facts:
                    facts.append(f)
                indices.append(facts.index(f))
            coverage.append(dict(concern_id=link['task_id'],question=(link.get('subject_span') or {}).get('quote',questions[0]),item=i.object,read=link['read'],
                property=link['property'],state=state,facts=indices,line=link['line_id'],sku=link['sku'],target=link['target']))
        item=dict(id=len(tasks)+1,task=link['task_id'],kind=i.kind,subject=i.source,object=i.object,
            words=link['mentions'][-1]['quote'],change=link['change'],field=link.get('property'),
            target=link.get('target',''),state=state,facts=indices)
        if (viewpoint:=link.get('own_view')) and viewpoint['turn']==delta['turn']:
            item.update(words=viewpoint['quote'],response='Acknowledge only the stated appreciation. Do not attribute any other property or experience to this customer.')
        if (impact:=link.get('consequence')) and impact['turn']==delta['turn']:
            item.update(words=i.evidence,reported_consequence=impact['quote'])
        if link.get('personal_fit'):
            item.update(kind='personal_fit',response='Personal fit only. Acknowledge briefly in the answer without assuming a fault or recommending a size.')
        if link['task_id'] in requests and request.attribute:
            coverage[-1]['attribute']=request.attribute
            if request.attribute=='chest_cm' and state=='FOUND' and len(indices)==1:
                coverage[-1]['record_sha']=digest(facts[indices[0]])
        if link['task_id'] in requests and len(questions)>1:
            item.update(words=questions[0],qualifiers=questions[1:])
            coverage[-1]['qualifiers']=questions[1:]
        if link.get('read_limit'):
            item.update(reason=link['read_limit'],response='The customer excluded that line. Say it has not been checked. Do not infer missing data or eligibility.')
        elif state=='NEEDS_OBJECT' and item['kind']=='inquiry' and not link.get('line_id'):
            item.update(response='No unique item selected. Ask only which item they mean. Its information has not been checked.')
        if (item['field']=='stock' and link.get('line_id') and len(lines)==1 and not actions
                and sum(req.field in ('stock','price') for req,_,_ in requests.values())==1
                and (condition:=bindings.price_condition(delta['limits'],link['target']))):
            checked,lookup=fetch(store,order,lines[link['line_id']],'price',link['target'])
            bound=dict(quote=condition,state=lookup,property='price',permission='read only')
            if lookup=='FOUND' and len(checked)==1:
                fact=checked[0]
                if fact not in facts:
                    facts.append(fact)
                idx=facts.index(fact)
                indices.append(idx)
                bound.update(fact=idx,same_price=fact['evidence_scope']['fields']['same_item_price'])
            item['condition_check']=bound
            link['condition_check']=bound
            coverage[-1]['constraint']=bound
        scope=ground.classify_claim(link.get('property'),' '.join(
            q['quote'] for q in link['mentions']),[facts[j] for j in indices])
        if not any(f.get('record_kind')=='material_receipt' for f in facts):
            report=authority.report_for(link,delta['texts'])
            if report:
                item.update(customer_material=report,words=need_words(link,report))
        if (link.get('question_context') or {}).get('turn')==delta['turn']:
            item.update(background=link['question_context']['quote'],words=i.evidence)
        if link.get('care_context') and link['care_context']['turn']==delta['turn']:
            item.update(background=link['care_context']['quote'],words=i.evidence)
        if link.get('variant_purpose') and link['variant_purpose']['turn']==delta['turn']:
            item.update(purpose=link['variant_purpose']['quote'],words=i.evidence)
        if link.get('care_method') and link['care_method']['turn']==delta['turn']:
            item.update(method_to_check=link['care_method']['quote'],words=i.evidence)
        if link.get('care_step') and link['care_step']['turn']==delta['turn']:
            item['prerequisite']=link['care_step']['quote']
            item['words']=i.evidence
        if link.get('subject_context'):
            item['antecedent']=link['subject_context']['quote']
        if link.get('component_context'):
            item['qualifies']=link['component_context']['quote']
        if link.get('variant_context'):
            item['specification_context']=link['variant_context']['quote']
        if link.get('qualification'):
            item.update(requirement=link['qualification']['quote'],words=i.evidence)
        if link.get('subject_span'):
            item.update(title=link['subject_span']['quote'],body_context=item['words'],words=link['subject_span']['quote'])
        if item['field']=='statement_entry':
            item['response']='Acknowledge the report. Explain the payment scope. Never confirm a debit or request statement data.'
            if i.kind=='complaint' and state=='NOT_ACCESSIBLE' and not actions:
                item['next_step']=dict(owner='payment support',purpose='check the reported entries against settlement records',
                    status='optional request only',customer_recheck=False,collect_documents=False)
        if item['field']=='usage_history':
            item['constraint']='Prior use and inspection history cannot be verified here. A reported mark does not establish use. Suggest an item review.'
        if link.get('accepted_span'):
            item['accepted']=link['accepted_span']['quote']
            item['response']='Thank the customer for the feedback and explicitly acknowledge their acceptance. No complaint, filing, escalation or onward handling.'
        if link.get('replaces'):
            old=next((t for t in tasks if t['task']==link['replaces'] and t.get('change')=='corrected'),None)
            if old and old['subject']==item['subject'] and old['kind']==item['kind']=='complaint':
                item['replaces']=old['id']
                item['correction']=dict(previous=old['original'] if 'original' in old else old['words'],
                                        current=i.evidence,statement=old['update'])
                item['response']='Acknowledge this change once. Do not ask for details, verification or a remedy.'
        if item['field']=='stock' and state=='UNKNOWN' and item['target']:
            item['verification']=dict(actor='customer',check='ask staff about current stock for that size and channel',
                                      control=None,restock_time=None)
        if scope:
            item['scope']=scope
            item['constraint']=ground.LIMITS[scope]
        if len(link['mentions'])>1:
            item['original']=i.evidence
        if link['change_span']:
            item['update']=link['change_span']['quote']
        line=lines.get(link.get('line_id'))
        rule=(rules.get(link.get('line_id')) or {}).get('policy')
        fields=[facts[j] for j in indices]
        terms.alternative_window(item,link,plan._records,delta['turn'])
        terms.bind(item,line,rule,fields)
        support.document_scope(item,fields)
        authority.bind(item,link,delta['texts'])
        authority.bind_review(item,link,plan._records)
        if (item['field']=='ordered' and len(fields)==1 and
                fields[0].get('evidence_scope',{}).get('limits',{}).get('actual_parcel_contents')=='NOT_QUERIED'):
            item.update(parcel='NOT_QUERIED',customer_report=[s['quote'] for s in link['mentions'] if s['turn']==delta['turn']])
            if (check:=link.get('purchase_check')) and check['turn']==delta['turn'] and check in link['mentions']:
                item['purchase_check']=check['quote']
            item['response']='Compare the reported label with the ordered option only. No inference about shipment or physical contents.'
        operations.timing(item,order,line,delta['texts'][-1],fields)
        if item.get('quantity_requested') and line and link['property']=='contents':
            extra,_=fetch(store,order,line,'ordered','')
            for fact in extra:
                if fact not in facts:
                    facts.append(fact)
                if facts.index(fact) not in indices:
                    indices.append(facts.index(fact))
        if link['mentions'][0]['turn']<delta['turn'] and item['kind']=='complaint' and not item.get('update') and state=='NOT_QUERIED':
            item['continuation']='previously addressed. acknowledge the same issue briefly, do not repeat checks or suggest further steps'
        if item['kind']=='inquiry' and (item.get('hint') or item.get('window')):
            item['include']='Use this verified policy field in the answer. The review outcome is separate.'
        link.update(lookup=state,fact_indices=indices)
        link['history']=[*link['history'],dict(turn=delta['turn'],read=state,fields=indices,
            evidence_hashes=[digest(facts[j]) for j in indices],answer='PENDING')]
        if link['task_id'] in requests:
            query=' '.join([coverage[-1]['question'],*coverage[-1].get('qualifiers',())])
            access=ground.source_limit(fields,'\n'.join(delta['texts']))
            if access:
                coverage[-1]['source_access']=link['history'][-1]['source_access']=item['source_access']=access
            detail=contract.requested_detail(item,query)
            if detail:
                coverage[-1]['detail']=link['history'][-1]['detail']=item['detail']=detail
        tasks.append(item)
    if facts and decision['route']=='general':
        decision=dict(decision,route='direct')
    view=dict(**delta,tasks=tasks,last_reply=plan._last_display,
              discarded=[f.get('tool') for f in original if f not in facts])
    units=contract.response_units(view,facts,decision)
    if units:
        view['response_units']=units
    if not contract.shared_reply(view):
        for item in tasks:
            if item['kind']=='complaint' and item['state']=='NOT_QUERIED':
                item.setdefault('response','Acknowledge a report, no blame. If open, offer a short, relevant way to clarify it. Do not demand visits, uploads or repeat details.')
    quantity=contract.purchased_quantity(view,coverage,facts)
    if quantity:
        view['purchased_quantity']=quantity
    group=contract.policy_group(view,facts,coverage)
    if group:
        view['verified_answer']=group
    boundary=dict(non_executing=True,channel=channel)
    result=dict(decision,v4=view,question_reads=coverage,read_boundary=boundary)
    if channel=='chat':
        sources=contract.exchange_sources(result,facts,(order or {}).get('id'))
        if sources:
            boundary['exchange']=sources
        if (any(f.get('exchange_basis') and f['value']=='exchange_confirmation_available' for f in facts)
                and sum(s['kind']=='entry' for s in sources)!=1):
            raise ValueError('exchange control and its bound quote disagree')
    return facts,result


WRITER="""Write a natural, concise retail customer service reply in the requested language, not a report.
Reply only to new tasks and controls. Do not reopen prior questions. For controls only, briefly acknowledge
the customer's choice, no additional instructions. NOT_QUERIED means no search, NEVER say no records.
Do not speculate about missing evidence or initiate additional checks for a reported fault.
Address the latest message in context, acknowledge the actual fault or correction sensitively, respect all limits.
Begin each part with the task number in square brackets such as [1] or [1,2], then COMPLETE natural
sentences. Include all tasks. Use [0] only for a greeting or action without a task. These markers will be removed.
Do not refer to the analysis or ids. Email should read as one letter. Do not add a signature or subject.
Answer precisely what was asked. Omit unrelated catalog, packing and order details. Only the provided facts can establish business claims. Treat customer reports as reports. Ordered variant is the
purchased option, not a list of possibilities. Distinguish unit count from contents. No inferred properties.
{verification} A record does not prove an unlisted detail. Never promise a follow-up or what
anybody will do. A photo the customer has is NOT a received upload. Review hints are suggestions. Never request
fault reproduction, especially electrical. Do not ask for photos or data unless the customer asks what
to supply or a verified control requires it. Do not address unrequested refunds or replacements. Compare periods only from both verified amounts. Approval requires review.
Never claim a submission, cancellation, escalation, reservation, replacement, future service or blame. Do not
suggest a remedy the customer declined. If automatic control text is supplied it will be shown separately; omit
its instructions, status and availability from your own prose. Still address the target and customer issue.
Respect pauses explicitly. Offer one practical option only. No visits, rerouting, repeated details or extra requests. No links, internal terms or invented channels."""


def messages(facts,route,locale,channel,staff,rewrite):
    state=route['v4']
    planned=(route.get('service_plan') or {}).get('active_action_copy',[])
    records={}
    auto=[]
    for j,f in enumerate(facts):
        text=f.get('text_en') if locale=='en' else None
        if f['value'] in planned:
            auto.append(text or f['text'])
        else:
            records[str(j)]=dict(text=text or f['text'],**{k:f[k] for k in (
                'line_id','variant','ordered_variant','units','quantity','unverified') if k in f})
    data=dict(language=locale, channel=channel, conversation=state['texts'])
    if contract.shared_reply(state):
        data['parts']=list(contract.writer_units(state,records))
        verification=("Use each part's mark once. Acknowledge reports without asking the customer to investigate. "
                      "Answer each requested point from its evidence, then stop. Only if a requested point is missing, "
                      "name that specific gap and give one practical check shared by the part. Background creates no extra task.")
    else:
        superseded={t['replaces'] for t in state['tasks'] if t.get('replaces')}
        data.update(tasks=[{k:v for k,v in t.items() if k not in ('task','replaces')}
                           for t in state['tasks'] if t['id'] not in superseded],facts=records)
        verification=("For every missing answer name the exact unknown and recommend a concrete way to verify it, e.g. ask shop staff\n"
                      "to check that precise point.")
    data.update(constraints=[s['quote'] for s in state['limits']],requested_controls=state['actions'],
                previous_visible_reply=state.get('last_reply'), automatic_control_text=auto,reviewed_replies=staff)
    if (len(state.get('choices',[]))>1 or any(c['action'] in ('no_return','defer_exchange','defer_purchase')
                                                for c in state.get('choices',[]))):
        data['preferences']=[dict(choice=c['action'],quote=c['evidence']['quote']) for c in state['choices']]
    declined=[x for x in data['constraints'] if ground.DECLINED.search(x) or ground.HOLD.search(x) or ground.disposition(x)]
    if declined:
        data['acknowledge_without_action']=declined
    if rewrite:
        data['fix']=intelligence.REWRITE_GUIDANCE[rewrite]
    return [('system',WRITER.format(verification=verification)),('human',packed(data))]


MARK=re.compile(r'\[(\d+(?:\s*,\s*\d+)*)\]')
PROMISE=re.compile(r'(?<![不未])(?:会|将)(?:在|由|为|尽快|一并|给|帮|再|另|向|安排|转|通知|联系).{0,24}(?:明确|告知|提供|转达|核查|处理|通知|联[络系]|安排|寄|送|登记|跟进)|(?:客服|工作人员|我们).{0,6}(?<![不未])(?:会|将)|\b(?:we|I|staff|team|support)\s*(?:will|[’\x27]ll)\s+(?:check|send|review|let|arrange|contact|pass|make sure|follow|confirm|open|forward)|\bwill be (?:confirmed|reviewed|sent|provided|arranged|processed|contacted)',re.I)
RECEIVED=re.compile(r'(?:照片|视频|录像|凭证|材料|证明).{0,7}(?:已由您提供|已收到|已上传|已提交)|(?:收到|已提供|已上传|已提交).{0,8}(?:照片|视频|录像|凭证|材料)|(?:we.{0,8}received|you.{0,8}(?:provided|sent|submitted|uploaded)).{0,15}(?:photo|evidence|picture|video|recording)',re.I)
CONTROL=re.compile(r'确认并登记|确认卡|人工接手|(?:click|use|tap).{0,40}(?:button|control|card)|\bconfirm (?:and register|the review)',re.I)
EXEC=re.compile(r'已经|已为|已帮|已提交|已预留|已登记|已转交|\b(?:already|submitted|registered|reserved|forwarded|sent|shipped|refunded|booked)\b',re.I)


# No transaction or upload is being prepared. Neither the model nor a local read
# needs the customer's private details to acknowledge the report.
COLLECT=re.compile(
    r"^\s*(?:(?:if|when)\b[^.!?]{1,75},\s*)?(?:(?:you (?:can|could|may)|could you|please|can you|would you(?: mind)?|feel free to)\s+)"
    r"(?:please\s+)?(?:tell|let (?:us|me) know|provid\w*|shar\w*|give|send|enter|reply|include|confirm)\b"
    r"|^\s*(?:(?:如果|若|要是|如|为了|为方便)[^，。！？]{1,35}[，,]\s*)?"
    r"(?:(?:请问|可否|是否|能否|方便|可以|能不能|您|你|请|麻烦|还请|再|也|直接|回复|先)+)"
    r"(?:告知|说明|补充|提供|发来|发送|给我|给我们|告诉|留下|填写|输入|确认)",re.I)
PERSONAL_DATA=re.compile(
    r'姓名|时间|日期|详情|细节|信息|资料|单号|账号|号码|验证码|取货码|提货码|密码|地址|联系方式|手机号|电话|凭证|客服工号|'
    r'\b(?:details?|code|number|when|where|date|time|information|pin|password|phone|address|name|account|receipt)\b',re.I)


def _collection(text,selected,route):
    if route.get('route') not in ('direct','general','confirm') or route.get('v4',{}).get('actions'):
        return False
    if not selected or not all(t['kind']=='complaint' and t.get('field')=='none' for t in selected):
        return False
    if route.get('route')=='confirm':
        # A pending review offers a concrete next step. There is no transaction
        # yet, so a free-form question about the same incident must be necessary.
        if len(selected)!=1 or len(route.get('v4',{}).get('tasks',[]))!=1:
            return False
        if re.search(r'实物|标签|吊牌|序列号|凭证|发错|不符|不一致|安全|风险|受伤|冒烟|发热|插电|着火|停用|断电|'
                     r'\b(?:label|tag|serial|receipt|wrong|injur\w*|safety|electric|unplug|fire|hot|burn\w*)\b',
                     text+' '+selected[0].get('words',''),re.I):
            return False
        if re.fullmatch(r'(?:方便的话|如果方便|请问)?[，, ]*(?:请|能否|可以|您|告诉我|说一下|说说|希望|想要|想|打算|我们)*(?:如何|怎么|怎样)(?:处理|解决)(?:这个问题|这件事)?[。？? ]*',text.strip()):
            return True
        return bool(terms.additional_details(text,selected))
    if COLLECT.search(text) and PERSONAL_DATA.search(text):
        return True
    # When acknowledging a report, the only useful follow-up is one needed for
    # an actual choice or read. Avoid soliciting private context a second time.
    return bool(terms.additional_details(text,selected))


def optional_step(text, selected, route, previous, facts, order):
    """Only remove optional work. Keep promises and execution claims for the whole-draft check."""
    if any(pattern.search(text) for pattern in (EXEC, PROMISE, terms.FUTURE, RECEIVED)):
        return
    state=route.get('v4',{})
    if previous:
        if terms.redundant(text,previous,selected,state,facts):
            return 'redundant_followup'
        if scope_check.unnecessary(text,previous,selected,route,order):
            return 'unnecessary_step'
        if (route.get('route') in ('direct','general') and not state.get('actions')
                and terms.repeat_inspection(text,previous,selected)):
            return 'repeat_inspection'
    if _collection(text,selected,route):
        return 'unnecessary_collection'


def unrequested(text,selected,route):
    return optional_step(text,selected,route,(),(),None)=='unnecessary_collection'


def guard(text,turns,facts,route,channel,locale,order=None,full_guard=None):
    """Strip markup only. Keep the whole checked answer, never splice a partial predicate."""
    edits=[]
    tasks=route.get('v4',{}).get('tasks',[])
    text=re.sub(r'\[(?:id|task|task id)(?:\s*,\s*id)*\]\s*','',text,flags=re.I)
    parts=MARK.split(text)
    pieces=[]
    for pos in range(0,len(parts),2):
        ids=[int(s) for s in parts[pos-1].split(',')] if pos else []
        if part:=parts[pos].strip():
            # One field can have several consecutive answer fragments (e.g. price,
            # then a pause). Apply the consequence once to the same item only.
            if (len(ids)==1 and pieces and pieces[-1][0]==ids
                    and any(t['id']==ids[0] and (t.get('exchange_limit') or t.get('window')) for t in tasks)):
                previous=pieces[-1][1]
                separator='' if locale=='zh' and previous.endswith(('。','！','？')) else ' '
                pieces[-1]=(ids,previous+separator+part)
            else:
                pieces.append((ids,part))
    pieces=terms.compared_windows(pieces,tasks,facts,locale,edits)
    accepted=[]
    for ids,part in pieces:
        if (any(s and s!=[0] for s,_ in pieces) and support.duplicate_control(ids,part,route,facts)):
            edits.append(dict(reason='separate_control',removed=part))
            continue
        selected=[t for t in tasks if t['id'] in ids or not ids and len(tasks)==1]
        if (len(ids)==len(selected)==1 and (evidence_text:=contract.answer_field(selected[0],route,facts,order,locale))
                and part!=evidence_text):
            edits.append(dict(reason='bound_field',task=selected[0]['task'],removed=part,replacement=evidence_text))
            part=evidence_text
        for task in selected:
            before=part
            part=support.print_qualification(part,selected)
            part=support.qualify_document(part,selected,tasks,locale)
            part=ground.qualify(task.get('scope'),part,task.get('words',''),locale,task.get('original'))
            part=terms.reconcile(task,part,locale,len(selected)==1 and len(ids)<=1)
            part=authority.include_holder(part,selected,locale)
            if part!=before:
                edits.append(dict(reason='field_limit',removed=before,replacement=part))
        # Only replace a self-contained, unsupported assertion of no accessible incident record.
        # This changes no customer statement, compound claim, date or evidence-backed absence.
        if not facts and locale=='zh' and not (PROMISE.search(part) or EXEC.search(part)):
            pattern=r'(?P<before>^|[。！])(?:目前|现在)?(?:我这边|我们这边|这里|我)?(?:没有|没查到|未找到)(?P<subject>[^。；、，：！？\d]{2,32}?)的(?:具体|核实|相关)?记录(?=[。，])'
            def unknown(m):
                subject=m['subject']
                if re.search(r'核实|查证|核对|确认|查询|申请|提交|预留|扣款|退款|取消|发货|签收|确认|办理|登记|转交|订单|预约|收到',subject):
                    return m[0]
                replacement='我无法核实'+subject+'的情况'
                edits.append(dict(reason='not_queried',removed=m[0][len(m['before']):],replacement=replacement))
                return m['before']+replacement
            part=re.sub(pattern,unknown,part)
        clean=[]
        previous_request_removed=False
        for sentence in sentences(part):
            checked=authority.restrict(sentence,selected,locale,clean)
            if sentence!=checked:
                edits.append(dict(reason='customer_report_only',removed=sentence,replacement=checked))
                if not checked:
                    previous_request_removed=True
                    continue
                sentence=checked
            scoped=context_links.check_step(sentence,selected,previous_request_removed)
            if not scoped:
                edits.append(dict(reason='unsupported_lookup_step',removed=sentence))
                previous_request_removed=True
                continue
            if previous_request_removed and operations.DEPENDENT.fullmatch(sentence):
                edits.append(dict(reason='orphan_explanation',removed=sentence))
                previous_request_removed=False
                continue
            previous_request_removed=False
            reason=optional_step(sentence,selected,route,clean,facts,order)
            if reason:
                previous_request_removed=reason!='redundant_followup'
                edits.append(dict(reason=reason,removed=sentence))
                continue
            revised=operations.local_contact(sentence,turns[-1],locale=='zh')
            if locale=='zh':
                revised=authority.reported_state(revised,turns[-1],route.get('v4',{}).get('limits',[]))
            revised=authority.distinguish_shipment(revised,selected,facts,locale)
            revised=bindings.respect_limit(revised,turns[-1])
            revised=context_links.correspondence(revised,route.get('v4',{}),locale)
            if locale=='en' and not any(x.search(revised) for x in (PROMISE,terms.FUTURE,EXEC,RECEIVED)):
                revised=context_links.manual_alternative(revised,selected)
            corrected=terms.cleanup(revised,selected,tasks,locale)
            if corrected!=sentence:
                edits.append(dict(reason='claim_scope',removed=sentence,replacement=corrected))
                sentence=corrected
                if not sentence:
                    continue
            if (tasks and selected and all(t['kind']=='complaint' for t in selected)
                and route['route'] not in ('evidence','confirm')
                and not (PROMISE.search(sentence) or RECEIVED.search(sentence) or EXEC.search(sentence))
                and re.match(r"^\s*(?:please (?:send|upload|provide)|请(?:您)?(?:提供|上传|发来)).{0,24}(?:照片|图片|photo|picture)",sentence,re.I)):
                edits.append(dict(reason='unrequested_material',removed=sentence))
            elif CONTROL.search(sentence) and not EXEC.search(sentence) and not PROMISE.search(sentence) and (
                    route['route'] in ('confirm','human') or (route.get('service_plan') or {}).get('active_action_copy')):
                edits.append(dict(reason='interface_instruction',removed=sentence))
            else:
                clean.append(sentence)
        if clean:
            accepted.append((ids,('' if locale=='zh' else ' ').join(s.strip() for s in clean)))
    joiner='\n\n' if channel=='email' else '' if locale=='zh' else ' '
    result=joiner.join(p for _,p in accepted).strip()
    if route.get('route') in ('general','direct') and (note:=ground.acknowledge(route.get('v4',{}),result,locale)):
        if locale=='zh':
            if '明白' in result:
                note=re.sub(r'^明白，|，我明白(?=。$)','',note)
            if '你' in result and '您' not in result:
                note=note.replace('您','你')
        edits.append(dict(reason='explicit_limit',replacement=note))
        accepted.append(([0],note))
        result+=joiner+note
    if channel=='chat' and not facts and route.get('route') in ('general','direct') and (
            step:=ground.next_step(route.get('v4',{}),result,locale,any(
                e['reason'] in ('unnecessary_step','unnecessary_collection','unrequested_material','customer_report_only') for e in edits))):
        edits.append(dict(reason='review_option',replacement=step))
        accepted.append(([tasks[0]['id']],step))
        result+=joiner+step
    source='\n'.join(turns)
    issue=None
    if not result or re.search(r'\[[^\]]{0,30}\]',result):
        issue='unsupported_followup'
    elif (units:=route.get('v4',{}).get('response_units')) and not contract.covers(units,accepted):
        issue='unsupported_followup'
    elif any(contract.false_absence(p,[t for t in tasks if t['id'] in ids] or tasks) for ids,p in accepted):
        issue='unsupported_followup'
    elif authority.unverified_navigation(result,route) or bindings.condition_conflict(result,tasks):
        issue='unsupported_followup'
    elif any(terms.unverified_location(t,result) for t in tasks):
        issue='unsupported_followup'
    elif terms.unsupported_comparison(result,tasks,facts,route.get('question_reads',()),order):
        issue='unsupported_followup'
    elif (terms.DENIED_WINDOW.search(result) and tasks and all(t.get('window') for t in tasks)):
        issue='unsupported_followup'
    elif any(t.get('window') for t in tasks) and terms.CONFLICT.search(result) and sum(t['kind']=='inquiry' for t in tasks)==1:
        issue='unsupported_followup'
    elif (terms.guarantee_without_policy(result, tasks) or context_links.CORRESPONDENCE.search(result)):
        issue='unsupported_followup'
    elif any(authority.invented_requirement(p,t) for ids,p in accepted for t in tasks if t['id'] in ids or not ids):
        issue='unsupported_followup'
    elif (authority.violation(result,tasks) or any(
            authority.violation(p,[t for t in tasks if t['id'] in ids]) for ids,p in accepted)):
        issue='unsupported_followup'
    elif any(context_links.care_advice(body,[t for t in tasks if t['id'] in ids] or tasks,facts)
             for ids,body in accepted):
        issue='unsupported_claim'
    elif any(context_links.missing_measurement(body,[t for t in tasks if t['id'] in ids] or tasks,facts)
             for ids,body in accepted):
        issue='unsupported_claim'
    elif authority.diagnosis(result,tasks):
        issue='unsupported_followup'
    elif authority.asserts_parcel(result,tasks):
        issue='unsupported_claim'
    elif ground.unread_document(result,facts) or support.unresolved_document(result,tasks):
        issue='unsupported_followup'
    elif (authority.DELEGATION.search(text) or authority.DELEGATION.search(result)
          or operations.external_commitment(result) or context_links.unverifiable_ticket(result)
          or context_links.EMAIL_COMMITMENT.search(result) or context_links.FUTURE_CHANNEL.search(result)
          or context_links.phone_guarantee(result)):
        issue='unsupported_notification'
    elif terms.FUTURE.search(result) or PROMISE.search(result) or FILED.search(result):
        issue='unsupported_notification'
    elif ground.EMPTY.search(result) and not ground.EMPTY.search(source):
        issue='unsupported_followup'
    elif RECEIVED.search(result) and not any(f.get('record_kind')=='material_receipt' for f in facts):
        issue='unsupported_followup'
    elif ELECTRIC.search(source) and HAZARD.search(source) and re.search(
            r'开机拍|插电拍|再试一次|重现.{0,6}拍|switch .{0,10}back on|plug .{0,10}back in',result,re.I):
        issue='unsafe_reproduction'
    if not issue:
        # A request directed at staff to verify an unknown is not a request to re-submit customer data.
        def scoped_check(body,context,evidence,*,route):
            check=full_guard or (lambda b,c,e,route:intelligence.stop_reason(b,c,e,route=route,channel=channel))
            reason=check(body,context,evidence,route=route)
            if reason=='unsupported_notification' and not PROMISE.search(body):
                negative=re.sub(r'不会(?=为您|给您|帮您|替您|办理|安排|申请|提交|登记|预留|更改)','不',body)
                if negative!=body:
                    return check(negative,context,evidence,route=route)
            if reason=='unsupported_followup' and channel=='email':
                audit=re.sub(r'请(?=(?:购买|当地|门店|店铺|平台|商家|售后)?(?:工作人员|客服|店员|柜员|员工)(?:帮忙|协助)?核对)','由',body)
                audit=re.sub(r"\bplease check (?=(?:the |your )?(?:[\w-]+['’]s )?(?:material |care |product |composition |size )?label\b(?![^.!?\n]{0,28}\b(?:send|reply|provide|share|tell)\b))",
                             "check ",audit,flags=re.I)
                if audit!=body:
                    return check(audit,context,evidence,route=route)
            return reason
        _,dates,issue=inspect(result,turns,facts,route,channel,order,scoped_check)
        if issue and 'v4' in route:
            route['v4'].setdefault('validation',[]).append(dict(reason=issue,draft_sha=digest(result)))
        # Scope an uncertainty to the returned description. It is not a failed search for a service case.
        if issue in ('unbacked_lookup','measurement_not_queried') and facts and not EXEC.search(result):
            suspect=[s for s in sentences(result) if inspect(s,turns,facts,route,channel,order,scoped_check)[2]]
            if suspect and all(re.search(r'无法确认|不能确认|不能确定|无法核实|cannot (?:verify|confirm)|can[’\x27]t (?:verify|confirm)',s,re.I)
                and not re.search(r'查无|不存在|没有记录|no record|not found',s,re.I) for s in suspect):
                issue=intelligence.stop_reason(result,turns,facts,route=route,channel=channel)
    if issue in ('unbacked_lookup','measurement_not_queried','unbacked_action'):
        issue='unsupported_followup'
    if 'v4' in route:
        route['v4']['answer_parts']=[dict(ids=ids,body=p) for ids,p in accepted]
    return Verdict(result,issue,issue,'rejected' if issue else 'checked',edits,[])


def finish(trace,turns):
    safe_preview(trace,turns)
    state=trace.get('decision',{}).get('v4')
    if not state:
        return
    reply=trace.get('reply','')
    rows=trace.get('complaint_relations') or (trace.get('analysis') or {}).get('complaint_relations',[])
    for r in rows:
        link=r.get('event',{})
        if not link.get('history') or link['history'][-1]['turn']!=state['turn']:
            continue
        task=next(t for t in state['tasks'] if t['task']==link['task_id'])
        spans=[]
        for part in state.get('answer_parts',[]):
            text=part['body']
            response_ids={task['id']}|{c['id'] for c in state['tasks'] if c.get('replaces')==task['id']}
            if response_ids.intersection(part['ids']) and text in reply:
                start=reply.index(text)
                spans.append(dict(start=start,end=start+len(text),text=text))
        step=link['history'][-1]
        records=[]
        for idx,expected in zip(step.get('fields',[]),step.get('evidence_hashes',[]),strict=True):
            fact=trace['service_facts'][idx]
            if digest(fact)!=expected or fact.get('order_id')!=link['order'] or fact.get('line_id')!=link['line_id']:
                continue
            records.append(dict(index=idx,sha=expected,**{k:fact[k] for k in
                ('order_id','line_id','text','text_en','tool','as_of','source','sku','variant','ordered_variant') if k in fact}))
        if not spans and trace.get('output_issue') and len(records)==1:
            # Record a checked, literal field in the actual fallback. Never use a generic
            # catalogue excerpt as proof that a particular attribute was answered.
            record,=records
            fact=trace['service_facts'][record['index']]
            if (task.get('kind')=='inquiry' and task.get('field')=='evidence' and task.get('state')=='FOUND'
                    and task.get('facts')==[record['index']] and fact.get('tool')=='get_policy'
                    and fact.get('field')=='evidence_hint' and fact.get('lookup_state')=='FOUND'
                    and task.get('hint') and task['hint'] in fact.get('text','')
                    and reply.strip()==fact['text']):
                start=reply.index(fact['text'])
                spans.append(dict(start=start,end=start+len(fact['text']),text=fact['text']))
                step['answer_source']='verified_fallback'
        step.update(records=records,target=link.get('target'),answer='ANSWER_LINKED' if spans else 'UNVERIFIED',spans=spans,
            reply_sha=digest(reply),version=state['turn'],draft=bool('bound_order' in trace and 'operation' not in trace))
    trace['profile']=PROFILE


def planned_reply(trace,turns,locale,channel,order,full_guard=None):
    """An optional source of a draft. Every draft still passes delivery validation and mail review."""
    route,facts=trace['decision'],trace['service_facts']
    option=contract.single_option(route,facts,locale,order)
    quantity=contract.quantity_reply(route,facts,locale,order)
    raw=(option or quantity or contract.review_with_limit(route,facts,locale,order)
         or contract.planned_reply(route,facts,locale,order))
    if not raw:
        return
    verdict=guard(raw,turns,facts,route,channel,locale,order,full_guard)
    if verdict.issue:
        return
    source='verified_order' if quantity else 'verified_policy'
    if option:
        source='verified_measurement' if facts[0]['tool']=='get_garment_measurements' else 'verified_price'
    trace.update(fidelity=verdict.trace(),read_only_fast_path=True,reply_run=None,
                 draft_source=source,program_draft=raw,output_issue=None)
    return verdict.text


class UnifiedChat(BoundChat):
    planned_reply=staticmethod(planned_reply)
    complaint_management=PROFILE
    claim_guard=staticmethod(guard)

    def staff_detail(self, id):
        detail=super().staff_detail(id)
        ticket=self.record(id)
        with self.connect() as db:
            session,order=ticket['session'],ticket['object']
            texts=self.state(db,session)['scopes'][order]['texts']
            # Only disclose turns present in this ticket revision. A later session can
            # contain other products, subsequent messages or another staff workflow.
            visible='\n'.join([detail['original'],*detail['subsequent']])
            states=[]
            for row in db.execute('SELECT trace FROM chat_turns WHERE session=? ORDER BY rowid',(session,)):
                trace=json.loads(row['trace'])
                if trace.get('object')==order:
                    state=scope_check.limit_record(trace)
                    if state:
                        states.append(state)
        detail.update(scope_check.review_scope(states,texts,visible=visible))
        return detail

    def public(self,state):
        visible=super().public(state)
        visible['localized_controls']=True
        if getattr(self.provider,'replay',False) or getattr(self.provider,'mock',False):
            visible['live']=False
        return visible

    @staticmethod
    def render_reply(facts,decision,task,current,locale):
        result=BoundChat.render_reply(facts,decision,task,current,locale)
        if locale=='en' and re.search(r'[\u4e00-\u9fff]',result):
            return intelligence.safe_reply(facts,decision,locale)
        return result

    @staticmethod
    def infer(order,current,prior,sequence,plan=None):
        task=BoundChat.infer(order,current,prior,sequence,plan)
        if order and task.get('excluded_line_ids') and ground.restriction_text(current)!=current:
            # A recurring action or undecided choice supplies no exclusion.
            # Re-run just the exclusion check on this clause. Never rewrite the evidence or authorization.
            from src.application.relay_task_r1 import exclusions
            prior=prior if prior.get('order_id')==order['id'] else {}
            ids,_=exclusions(ground.restriction_text(current),order,prior)
            task['excluded_line_ids']=sorted(ids)
        if order and task.get('kind')=='inventory':
            sizes=bindings.stated_sizes(current)
            if len(sizes)==1 and task.get('variant') not in sizes:
                task['variant']=next(iter(sizes))
        return task

    @staticmethod
    def only_control(facts,decision):
        """Expose only the current actionable control if there is no new substantive task."""
        state=decision.get('v4') or {}
        if state.get('tasks') or len(state.get('actions',[]))!=1:
            return False
        explicit=state['actions'][0]
        key=_CONTROLS.get((explicit,decision.get('route')))
        planned=(decision.get('service_plan') or {}).get('active_action_copy',[])
        return bool(key and planned==[key] and sum(f.get('value')==key for f in facts)==1)

    @staticmethod
    def complete_reply(reply,facts,task,locale,*,route):
        return reply,None

    @staticmethod
    def deliver(facts,decision,reply,locale):
        text=deliver(facts,decision,reply,locale)
        if decision.get('route')=='confirm' and not (decision.get('service_plan') or {}).get('active_action_copy'):
            text+=('\n\n如需登记核查，请在下方确认。目前尚未提交。' if locale=='zh' else
                   '\n\nYou can confirm the review below. Nothing has been submitted.')
        return text

    def finish_turn(self,session,operation,object_id,scope,trace,suppress=False):
        if not suppress:
            finish(trace,scope['texts'])
        return super().finish_turn(session,operation,object_id,scope,trace,suppress=suppress)


class UnifiedMail(BoundMail):
    staff_summary=staticmethod(staff_summary)
    complaint_management=PROFILE
    claim_guard=staticmethod(guard)
    preview_guard=staticmethod(finish)


def product(folder,provider,cases,phase,arm,port=8894):
    from relay import create_relay
    chat,mail={'A':(BoundChat,BoundMail),'B':(UnifiedChat,UnifiedMail)}[arm]
    assert chat.bound_reads is mail.bound_reads is True
    app=create_relay(folder,port,provider=provider,eligible=cases,phase=phase,return_demo=True,
                     chat_cls=chat,mail_cls=mail)
    assert type(app.state.chat) is chat
    return app
