"""Which words authorize a route, which record answers them, and who can check further."""
import re


ELIGIBILITY=re.compile(r"\b(?:too late|in time|still (?:an? )?(?:option|possible|allowed|eligible|available|within|ask|request|qualify)|is (?:it|this|that) possible|do i qualify|can i still|would i be able|am i able|am i eligible|last day|how soon|have i missed|within|how much longer)\b|"
    r'(?:赶得上|赶不上|来得及|来不及|可不可以|能不能|过期|超期|晚了|迟了|晚不晚|还有机会|还有资格|可否|是否可|还可以|还能|可不可以).{0,10}(?:换|退|申请|吗|么|呢|？|了)',re.I)
PANEL=re.compile(r'确认卡|(?:申请|核查|确认|操作)入口|显示.{0,10}确认|按钮|选项|\b(?:confirmation|button|control|form|show me (?:where|how)|bring up)\b',re.I)
DIRECT=re.compile(r'(?:替我|帮我|给我|请|我要|我想要|现在就|同意)(?:申请|提交|换成|换到|办理|登记|发起)|'
                   r"\b(?:i (?:want|need|agree|confirm) (?:to (?:start|submit|open|request|swap|exchange)|an exchange)|please (?:go ahead|start|arrange|open|request|swap|exchange)|can you (?:start|submit|open))\b",re.I)
DENIED=re.compile(r"(?:不必|不要|别|不用|无需)(?:再|给我|帮我|替我|打开|显示|提供|看|展示)*$|"
                  r"\b(?:do not|don['’]t|no need to|not)\s+(?:(?:want|need|open|show|offer|me|the|a|any|an|exchange|to)\s+)*$",re.I)
EXCHANGE_TERMS=re.compile(r'同价换|换(?:码|货|成|到|为|大|小)|\b(?:exchange|swap|switch)\b',re.I)


def terms_question(text):
    from src.application.relay_v4_bindings import PRICE
    from src.application.relay_v4_operations import operation
    return ELIGIBILITY.search(text) or PRICE.search(text) or operation(text) or re.search(
        r'期限|条件|可以换吗|多[久少]|几天|费用|\b(?:days?|window|deadline|eligible|conditions?|cost|how long|terms)\b',
        text,re.I)


METHOD=re.compile(r"\b(?:where|how|which (?:step|link))\b|在哪|从哪|哪[个里儿]|怎么|怎样|如何",re.I)
STEP=re.compile(r"\b(?:start|begin|confirm|click|tap|apply|open|submit|proceed)\b|开始|办理|确认|点|操作|申请|提交",re.I)


def bind_controls(raw,spans,text):
    """A control needs its own affirmative user request. Other clauses remain reads."""
    from src.application.relay_v4_bindings import stated_sizes
    result=set(raw.controls)
    witnesses=set()
    if 'exchange_entry' not in result:
        return result,witnesses
    current=max(s['turn'] for s in spans.values())
    for key,span in spans.items():
        if span['turn']!=current:
            continue
        q=span['quote']
        asked=PANEL.search(q) or DIRECT.search(q)
        if asked and not DENIED.search(q[:asked.start()]):
            witnesses.add(key)
            continue
        if terms_question(q) or not raw.target or not (METHOD.search(q) and STEP.search(q)):
            continue
        for d in raw.items:
            if (d.clause==key and d.role=='question' and d.subject=='after_sales'
                    and d.target==raw.target and stated_sizes(q)=={raw.target.upper()}
                    and d.words and q.count(d.words)==1 and (METHOD.search(d.words) or STEP.search(d.words))):
                witnesses.add(key)
    if not witnesses:
        result.remove('exchange_entry')
    # A declarative continuation about viewing the same option does not
    # create another policy request. Explicit questions remain independent.
    follow={d.clause for d in raw.items if d.clause-1 in witnesses and raw.target
            and d.target==raw.target and d.read=='exchange' and d.subject=='after_sales'
            and d.role=='question' and not re.search(r'[?？]',spans[d.clause]['quote'])
            and re.search(r'\b(?:see|view|show) (?:it|this|that)\b|看看?(?:它|这个|那个)',spans[d.clause]['quote'],re.I)}
    return result,{k for k in witnesses|follow if not terms_question(spans[k]['quote'])}


def controls(raw,spans,text):
    return bind_controls(raw,spans,text)[0]


def header_evidence(d,subject,clause):
    """A title-only literal cannot be attributed to the body. Keep both coordinates."""
    words=d.words.strip()
    if not (d.role=='question' and words and subject and words not in clause['quote'] and subject.count(words)==1):
        return None
    start=subject.index(words)
    return dict(source='subject',quote=words,start=start,end=start+len(words))


def verify_header(anchor,case):
    text=case.get('label','')
    if not (case.get('channel')=='email' and anchor['source']=='subject'
            and 0<=anchor['start']<anchor['end']<=len(text)
            and text[anchor['start']:anchor['end']]==anchor['quote']):
        raise ValueError('Unlinked message title')


USAGE_HISTORY=re.compile(r'(?:用过|二手|使用痕迹|旧货|翻新)|\b(?:second[ -]hand|used before|previously used|refurbished)\b',re.I)
MATERIAL_DETAIL=re.compile(r'(?:混纺|成分|什么材料|什么料子|什么纤维)|\b(?:blend|composition|mixed with|other fibres?)\b',re.I)
SPECIFIC_FIBRE=re.compile(r'(?:有没|含|会不会有|是不是有).{0,8}(?:纶|尼龙|棉|麻|氨纶|羊毛|锦纶|粘胶|丝|纤维)|'
                          r'\b(?:contain|include|any|with|have)\b.{0,15}\b(?:polyester|cotton|nylon|wool|silk|linen|viscose|elastane|spandex)\b',re.I)


def wrapping_context(d,clause,items,spans,rows):
    """Loss of original paperwork after purchase vs missing parcel at delivery."""
    if not (d.role in ('complaint','observation') and d.tone=='neutral' and d.read=='none' and rows):
        return False
    lost=re.fullmatch(r'\s*(?:the |my |its )?(?:original |outer )?(?:box|carton|packaging|manual|label|wrapper|leaflet) (?:has |is |got |went )?(?:gone missing|misplaced|lost|gone|missing now|lost since then)[.! ]*',clause['quote'],re.I)
    if not lost:
        return False
    questions=[i for i in items if i.role=='question' and i.read in ('care','material','spec','dimensions','ordered')]
    return any(q.sku and r.event.get('sku')==q.sku and r.kind=='inquiry' and r.source=='product'
               and spans[q.clause]['turn']==clause['turn'] for q in questions for r in rows)


AT_HAND=re.compile(r"\s*(?:the |my |our )?(?:instruction (?:sheet|booklet)|manual|instructions?|leaflet) (?:isn['’]t|aren['’]t|is not|are not) (?:here|at hand|with (?:me|us)|handy)(?: right now)?[. ]*|"
                   r"\s*(?:我|我们)?(?:现在|手边|手头)?(?:说明书|手册|说明单)(?:现在|暂时)?不在(?:手边|跟前|身旁|身边)[。 ]*",re.I)
AFTER_USE=re.compile(r"\b(?:mud|dust|sand|dirt|rain)\s+(?:all )?(?:on|over|across)\b|\b(?:got|gets?|became) (?:a (?:bit|little) )?(?:muddy|dirty|dusty|wet)\b|(?:用|穿|踩|弄|溅|沾)(?:了|得|上了|到|上)?(?:些|点|一些|了)?(?:泥|脏|灰|水)",re.I)
DEFECT=re.compile(r'到货|送来|发来|拆开|一打开|一到|收到|刚到|签收|一直|开箱|洗不|总是|褪色|破损|'
                  r'\b(?:delivery|shipped|arrived|received|came|unwrapped|opened|always|every|keeps?|won.t|stain\w*|damage\w*)\b',re.I)


def care_owner(d,clause,items,spans):
    """Keep ordinary use with a single care question. Require separate evidence for a defect."""
    if (d.role not in ('complaint','observation') or d.change!='none' or not d.sku or
            d.subject!='product' or d.prior or d.tone!='neutral' or d.feeling):
        return
    candidates=[q for q in items if q.role=='question' and q.read=='care' and q.sku==d.sku
                and spans[q.clause]['turn']==clause['turn']]
    if len(candidates)!=1 or any(DEFECT.search(s['quote']) for s in spans.values() if s['turn']==clause['turn']):
        return
    target,=candidates
    text=clause['quote']
    if AT_HAND.fullmatch(text):
        return target
    if d.role!='observation' or d.read!='none':
        return
    from src.application.relay_v4_grounding import PHYSICAL, FEELING
    if not (PHYSICAL.search(text) or FEELING.search(text)) and AFTER_USE.search(text):
        return target


# A claim about retrieving a store record requires a corresponding capability.
TICKET=re.compile(r'(?:取件|提货|自提|取货|小票|取餐|排队|核销|提单|领取)(?:凭证|单|票|回执)?(?:号(?:码)?|编号|代码|码)|'
                  r'\b(?:pickup|collection|receipt|ticket|queue|voucher)(?: (?:slip|ticket))? (?:number|code|id)\b',re.I)
LOOKUP=re.compile(r'(?:我|我们|这边)(?:就|也|还|再)?(?:可(?:以)?|能|会|来)(?:以|帮您|帮你|协助|为您|给您|替您|再)*(?:核对|核实|查|确认|查看|追踪)|'
                  r'\b(?:i|we) (?:can|could|will) (?:check|verify|confirm|look up|track|trace)\b',re.I)
SOLICIT=re.compile(r'告诉|发给|发来|发下|提供|给我|报一|补充|告知|出示|说下|发过来|\b(?:tell|send|give|provide|share|supply)\b',re.I)


def unverifiable_ticket(sentence):
    return TICKET.search(sentence) and LOOKUP.search(sentence)


def check_step(sentence,context,prior_removed):
    if prior_removed and re.fullmatch(
            r'(?:这样|以便|这能|这样一来)[，, ]?(?:我|我们)(?:就|也|才)?(?:可以|能)(?:帮您|帮你|为您)?(?:看看|了解|判断|查查|确认|建议).{1,32}[。！]?',
            sentence.strip()) and not re.search(r'断电|勿|退货|换货|预留|发货|申请|确认卡|登记|[0-9]',sentence):
        return ''
    if context and all(t.get('subject') in ('store','support','shipping') and t.get('field')=='none'
                       and t.get('state')=='NOT_QUERIED' for t in context):
        if (TICKET.search(sentence) and SOLICIT.search(sentence)
            and not re.search(r'抱歉|理解|投诉|登记|提交|发货|来电|电话|更正|sorry|understand|submitted|forwarded|filed|contact',sentence,re.I)):
            return ''
    return sentence


def manual_alternative(sentence,selected):
    # Do not assume a printed guide was supplied. Retain an independent, specific
    # staff question without rewriting any other customer request or promise.
    if not selected or any(t.get('field') not in ('spec','care','material','contents') for t in selected):
        return sentence
    return re.sub(r"(^|, (?:so|but) )(?:(?:to (?:check|verify|confirm)(?: this| that| it)?),? )?(?:(?:please|you can|you could|you may) )?check (?:the |your )?"
        r"(?:product |care |cleaning |operating |washing )?(?:instructions|manual|guide)(?: (?:that came with|supplied with|for|included with) (?:the |your )?[\w-]+(?: [\w-]+){0,2})?,? or (?=ask (?:the |a )?(?:shop |store |support )?(?:staff|team|agent|retailer|seller)\b)",
        lambda m: (m[1]+"please " if m[1] else "Please "),sentence.strip(),flags=re.I)


# A statement of intended use can qualify a follow-up question without
# becoming a second SKU query. Conditions must come from the same speaker turn.
NEED=re.compile(r"^\s*(?:i|we) (?:need|want|would like|am looking for|are looking for)\b|^(?:我|我们)?(?:需要|要找|得找|打算用|想要)",re.I)
MEASURE=re.compile(r'\d+(?:[.,]\d+)?\s*(?:寸|英寸|厘米|毫米|升|毫升|公斤|inch(?:es)?|in\b|cm|mm|kg|ml|litres?|liter[s]?)',re.I)
DESCRIBE=re.compile(r'\b(?:what (?:does|do) .{0,36}(?:say|list|show)|how (?:big|large|wide|deep)|what size|will .{0,25}fit)\b|写的多大|参数写|能装下|放得下',re.I)
OTHER_FEATURE=re.compile(r'\b(?:strap|outer|side|colour|color|material|fabric|weight|thickness|lining|pocket|style)\b|肩带|外面|颜色|面料|内衬|侧袋|重量|厚度',re.I)


def is_context(a,b):
    if not (a['turn']==b['turn'] and 0<=b['start']-a['end']<=2):
        return False
    left,right=a['quote'],b['quote']
    return bool(NEED.search(left) and MEASURE.search(left) and not re.search(r'[?？]',left)
                and DESCRIBE.search(right) and not OTHER_FEATURE.search(right))


def measurement_basis(spans,clause):
    return next((s for s in spans.values() if is_context(s,clause)),None)


def extra_fit_question(d,items,spans):
    if d.role!='question' or d.read not in ('dimensions','spec'):
        return False
    return any(other.role=='question' and other.read in ('dimensions','spec')
               and (not d.sku or other.sku==d.sku) and is_context(spans[d.clause],spans[other.clause]) for other in items)


def delivery_basis(record,rule,action):
    if (rule and record.get('policy_id')==rule.get('id') and record.get('policy_action')==action and
        record['value'] in ('within_window','outside_window') and rule.get(action+'_days') and
        record.get('tool','check_policy')=='check_policy'):
        record['policy_days']=rule[action+'_days']
        record['window_basis']='delivery'
        record['text_en']=record['text_en'].replace(' review window,',' review window from delivery,')
        if 'from delivery' not in record['text_en']:
            record['text_en']+=' The window starts at delivery.'


def include_basis(window,body,zh):
    if window.get('basis')!='delivery':
        return body
    if re.search(r'(?:下单|付款|购买|发货)(?:日|之日|当天)?(?:后|起)|'
                 r'\b(?:after|from|of|following) (?:the |your )?(?:purchase|dispatch|shipment|payment|order)(?: date)?\b',
                 body,re.I):
        return window['statement' if zh else 'statement_en']
    if not re.search(r'签收|收到(?:商品|货)|收货|\b(?:deliver(?:y|ed)|receipt|receiv(?:e|ed|ing))\b',body,re.I):
        if zh:
            updated=re.sub(r'(?<![\d.])'+str(window['days'])+r'\s*天(?!后)',lambda m:'签收后 '+m[0],body,count=1)
            return updated if updated!=body else body+'期限从签收时算起。'
        updated=re.sub(r'(\b'+str(window['days'])+r'(?: days|\s*-\s*day (?:return |exchange |ordinary |review )*(?:window|period)))\b',
                       r'\1 from delivery',body,count=1,flags=re.I)
        return updated if updated!=body else body+' The period starts at delivery.'
    return body


# A customer request to avoid calls does not authorize any channel for
# subsequent contacts. Do not promise actions by staff or drivers.
# A negative guarantee about later contact is still a commitment.
# This conversation can decline to initiate a call but cannot enforce a future block.
PHONE_GUARANTEE=re.compile(
    r'(?:(?:后续|以后|此后|今后|之后|往后|将来|未来|接下来)(?:我们|我|这边|都|将|也|一律|一定)*'
    r'(?:不会|不再|绝不|不|没有)|(?:我们|保证|确保)(?:也|将|都)?不会再?)'
    r'(?:也|再|有|通过|给您|给你|安排|打|来|向您|向你|用|以|任何|人|进行|主动)*'
    r'(?:电话(?:方式)?(?:回访|联系|联络|沟通|回复)?|来电|致电|回电)(?:您|你|了)*|'
    r"\b(?:(?:we|i) (?:will not|won['’]t|will never) (?:call|ring|phone|contact) you (?:again|in future|in the future|by phone)|"
    r"(?:there (?:will be no|won['’]t be any)|you (?:will not|won['’]t) (?:receive|get)) (?:more |further |any |any more )*(?:phone )?calls?)\b",re.I)


def phone_guarantee(text):
    return next((m for m in PHONE_GUARANTEE.finditer(text) if not re.search(
        r'(?:不|无法|不能|没法)(?:保证|确认|承诺|确保)?$|(?:希望|不代表|不能说明|不意味着)$|'
        r"(?:can['’]t|cannot|unable to) (?:guarantee|confirm|promise|ensure) (?:that )?$", text[:m.start()],re.I)),None)


FUTURE_CHANNEL=re.compile(
    r'(?:今后|后续|以后|往后|之后|接下来|未来)(?:的|您|我们|我|都|就|仅|也|只|会|将|再|仍|一律|改为|通过|使用|用|以|按|在|随时|继续|跟您|与您|和您)*'
    r'(?:邮件|电子邮件|书面|文字|短信|微信|这里|本对话)(?:进行|方式|来|跟您|与您|和您|再|就好|为主|为准)*(?:沟通|回复|联系|联络|答复|通知|跟进)|'
    r'\b(?:all future|any further|future|further|subsequent) (?:communication|updates?|contacts?|messages?|replies|correspondence)'
    r'.{0,25}\b(?:will|shall|always)\b.{0,15}\b(?:writ\w*|email|here|chat)\b',re.I)
WRITTEN_ONLY=re.compile(
    r'^(?:明白[，,。 ]*)?(?:(?:您|你)(?:只|更)?(?:希望|要求|想要|需要|说|想)(?:用|以|通过|只用|只通过)?(?:书面|文字|邮件)(?:方式)?(?:答复|回复|沟通|联系)[，, ]*)?'
    r'(?:我|我们|这次|这边|以后|今后|之后|后续|接下来|就|都|只|仅|也|会|将|按您的要求|通过|使用|用|以|在)*'
    r'(?:书面|文字|邮件|电子邮件)(?:的|方式|跟您|和您|与您|进行|来|再)*(?:联系|答复|回复|沟通)(?:您|你)?(?:[，,](?:不|也不|不会|也不会)(?:再|给您|给你)?(?:打电话|来电|回电|电话联系|致电))?[。!！ ]*$',re.I)


CORRESPONDENCE=re.compile(
    r"\b(?:i|we)(?:['’]ll| will| shall) (?:only |always )?(?:keep|conduct|handle|continue) "
    r"(?:all |any |our |the |your |further |future |subsequent |ongoing )*(?:communication|communications|contact|correspondence|replies|responses|updates|messages)"
    r"(?: with you)? (?:strictly |only |entirely )?(?:in writing|by email|via email|here|in (?:this |the )?(?:thread|chat))\b",re.I)


# The speaker of a channel preference is the customer. A writer's future
# action needs its own authority, even if a customer requested that channel.
EMAIL_COMMITMENT=re.compile(
    r"\b(?:i|we)(?:['’]ll| will| shall) (?:only )?(?:reply|respond|answer|contact you) (?:only )?(?:by|via) e-?mail\b",re.I)


def correspondence(sentence,state,locale):
    from src.application.relay_v4_scope import action_limits, CONFIRM_CHOICE
    evidence=state.get('choices')
    if evidence is None:  # older stored trace
        evidence=action_limits(state.get('limits',[]))
    choices={v['action'] for v in evidence}
    if locale=='en' and 'email_only' in choices and (claim:=EMAIL_COMMITMENT.search(sentence)):
        # Recast a complete channel statement only. Preserve all prior
        # assertions and reject any unrecognised conjunction or timing.
        tail=sentence[claim.end():].strip(' .!')
        protected=re.fullmatch(r"(?:only )?and (?:i |we )?(?:won['’]t|will not) ask for your (?:phone|telephone) number",tail,re.I)
        if protected or tail.lower() in ('','only'):
            head=re.sub(r',? (?:and|so)$','',sentence[:claim.start()].strip(),flags=re.I).rstrip(', ')
            if not head or re.match(r'^(?:i|we|thank|sorry|that|as)\b',head,re.I):
                ack=CONFIRM_CHOICE['email_only'][1]
                if re.fullmatch(r"I understand you(?:['’]d| would) like .+",head,re.I):
                    ack=head+' and prefer a reply by email only.'
                    head=''
                if protected:
                    ack+=' No phone number is needed for this reply.'
                return (head+'. ' if head else '')+ack
    if locale=='en' and (tail:=CORRESPONDENCE.search(sentence)):
        ending=sentence[tail.end():].strip(' .!,')
        channel=choices & {'channel','email_only'}
        if channel and re.fullmatch(r'(?:only|as (?:you (?:asked|requested)|requested))?',ending,re.I):
            head=re.sub(r',? (?:and|so)$','',sentence[:tail.start()].strip(),flags=re.I).rstrip(', ')
            # Keep every preceding assertion for the full guard, never drop an action.
            if not head or re.match(r"^(?:i|we|thank|sorry|that|as)",head,re.I):
                opening=head+'. ' if head else ''
                if 'no_call' in choices:
                    return opening+'I understand you prefer a written response without a phone call.'
                return opening+'I understand you prefer a written response.'
    if (tail:=phone_guarantee(sentence)) and not sentence[tail.end():].strip(' 。！.!'):
        prefix=sentence[:tail.start()].strip(' ，,')
        safe_ack=re.fullmatch(
            r'(?:我|我们|这边|明白|理解|好的|您|你|说|表示|提到|要求|希望|不|要|想|需要|再次|接到|接|电话|回访|回电|来电|联系|打扰|了|已经|已|记下|了解|都|也|，|,| )*',
            prefix)
        if (not prefix or locale=='zh' and safe_ack and re.search(r'电话|回电|来电',prefix)) and 'no_call' in choices:
            return ('我明白您不希望接到电话。' if locale=='zh' else 'I understand you don’t want a call.')
    if locale=='zh' and (tail:=FUTURE_CHANNEL.search(sentence)) and not sentence[tail.end():].strip(' 。！'):
        # Preserve a self-contained acknowledgement, without adopting a future schedule.
        before=sentence[:tail.start()].rstrip('，, ')
        if (re.fullmatch(r'您(?:不想|不需要|不希望|希望|要求)(?:接到|收到|用|通过)?(?:电话|回电|来电|联系|回访|邮件|书面|回复|沟通|答复|文字|再|接)+[，,](?:我|我们)(?:明白|理解|了解)',before)
                and choices):
            return before+'。'
    if locale!='zh' or not WRITTEN_ONLY.fullmatch(sentence.strip()):
        return sentence
    if 'email_only' in choices:
        return CONFIRM_CHOICE['email_only'][0]
    if 'channel' in choices:
        if 'no_call' in choices:
            return '您希望只用文字回复，不接电话，我明白。'
        return '我明白您希望收到书面回复。'
    return sentence


# A stated plan to repurchase provides the reason for looking up the
# previous item. Keep actual price, availability and action questions.
PLAN_TO_BUY=re.compile(
    r'(?:想|计划|准备|打算|考虑|希望).{0,8}(?:买|订|购置|入手|购入|回购)|'
    r"\b(?:want|wants|hope|hopes|plan|plans|would like|['’]d like|planning|looking) (?:to (?:buy|purchase|get|order) |another |one like )",re.I)
PURCHASE_REQUEST=re.compile(
    r'[?？]|能|可否|是否|有没|有没有|多少|钱|价格|库存|还有|哪里|哪款|什么|怎么|如何|吗|请|麻烦|帮我|给我下单|链接|几[天号件]|'
    r'\b(?:can|could|where|what|how|price|cost|stock|available|availability|please|send|help|link|check)\b',re.I)


def shopping_background(d,items,spans):
    if not (d.role=='question' and d.subject=='product' and d.read in ('none','spec','ordered')
            and d.sku and not d.prior and d.change=='none'):
        return False
    lead=spans[d.clause]
    if not PLAN_TO_BUY.search(d.words or lead['quote']) or PURCHASE_REQUEST.search(lead['quote']):
        return False
    return any(q.role=='question' and q.subject=='product' and q.sku==d.sku and q.clause>d.clause
               and spans[q.clause]['turn']==lead['turn'] and q.read in ('material','dimensions','ordered','spec','contents')
               for q in items)


# Neutral comparison with a personal expectation cannot, by itself, establish
# non-conformity to the ordered quantity. Keep an explicit discrepancy.
SURPLUS=re.compile(r'(?:多|丰富).{0,6}(?:预想|想象|预计|以为|预料)|'
    r'比.{0,8}(?:预想|想象|预计|以为|预料).{0,5}多|'
    r'\bmore .{0,15}than (?:i |we )?(?:had )?(?:thought|imagined|expected|anticipated)\b',re.I)
DISCREPANCY=re.compile(r'超发|发多|多发|错|少了|短缺|订的|买的|订单|退回|承诺|应[该有]|描述|'
    r'\b(?:wrong|missing|extra|short|ordered|received instead|fault|paid|advertised|listed|promised|return)\b',re.I)


def count_background(d,clause,items,spans):
    return (d.role in ('complaint','observation','preference','praise') and d.subject=='product' and d.sku
            and d.topic in ('condition','other') and not d.feeling and d.read in ('contents','none')
            and SURPLUS.search(clause['quote']) and not DISCREPANCY.search(clause['quote'])
            and not re.search(r'喜欢|好评|高兴|满意|困扰|担心|糟|气|烦|难过|失望|惊喜|太好|'
                              r'\b(?:like|love|happy|glad|delighted|annoyed|upset|disappointed|great)\b',clause['quote'],re.I)
            and any(i.role=='question' and i.sku==d.sku and i.read in ('contents','ordered')
                    and spans[i.clause]['turn']==clause['turn'] for i in items))


# The antecedent for a variant can precede the actual availability question
# even on the same turn. Require ordered, adjacent, unambiguous testimony.
def variant_basis(spans,clause,variant):
    if not variant:
        return None
    size=re.compile(r'(?<![A-Za-z0-9])'+re.escape(variant)+r'(?![A-Za-z0-9])')
    if size.search(clause['quote']):
        return None
    return next((s for s in spans.values() if s['turn']==clause['turn'] and 0<=clause['start']-s['end']<=2
                 and size.search(s['quote']) and not re.search(r'[?？]',s['quote'])),None)


def component_scope(d,items,spans,history):
    """Does that include X? can qualify a prior fact. Require a follow-on
    reference to the very same component and material, with no packing terms."""
    if not (d.role=='question' and d.read in ('spec','contents','material') and d.sku):
        return None
    lead=spans[d.clause]
    m=re.fullmatch(r'\s*(?:does (?:that|this|it) (?:include|cover)|does (?:this|that) apply to) (?:the |my )?'
                   r'([a-z]+)(?: too| as well)?[? ]*',lead['quote'],re.I)
    if not m or not any(r.kind=='inquiry' and r.event.get('property')=='material' and r.event.get('sku')==d.sku
                        and r.state=='current' and r.turn<lead['turn'] for r in history):
        return None
    following=next((i for i in items if i.clause==d.clause+1 and i.sku==d.sku and i.role=='question'
                    and i.read=='material' and spans[i.clause]['turn']==lead['turn']),None)
    if following:
        text=spans[following.clause]['quote']
        if re.search(r'\b'+re.escape(m[1])+r'\b',text,re.I) and re.search(r'made (?:of|from)|material|composition',text,re.I):
            return following.clause
    return None


# Tone evidence must be evaluated in its own clause. Physical consequences
# don't cancel a separate expressed feeling, or create one by themselves.
AFFECT_WORDS=re.compile(r'(?:非常|特别|实在|真|很|太|挺|有点|真的|确实)(?:让人|令人|叫人|是|的|很|太)?'
    r'(?:烦|糟糕|气愤|失望|讨厌|生气|恼火|难过|郁闷|不满|崩溃|烦心|闹心|不舒服|难受)|'
    r'\b(?:annoyed|unhappy|frustrated|gutted|furious|disappointed|upset|fed up|unacceptable|angry|worried)\b',re.I)
IMPACT_ONLY=re.compile(r"(?:stuck|stranded)(?: without (?:it|them|one))?|"
    r"(?:can['’]t|cannot|unable to) (?:do|put|take|charge|fasten|attach|use|wear|secure|button|open|shut|close|plug|switch)\b.{0,32}",re.I)


def expressed(d,clause,tone):
    if d.change!='none':
        return tone
    text=clause['quote']
    if (d.tone=='negative' and AFFECT_WORDS.search(text)
        and not re.search(r"并不|不太|没有|不会|不怎么|他[说很]|她[说很]|"
                          r"\b(?:not|never|isn['’]t|wasn['’]t|says?|said|told|if)\b",text,re.I)):
        return 'negative'
    if IMPACT_ONLY.fullmatch(d.feeling.strip()):
        return 'neutral'
    return tone


# Distinguish a reason for checking an ordered size from a question about fit.
# If a second quantity or a real compatibility question appears, keep it.
PURPOSE=re.compile(r"^\s*(?:(?:i(?:['’]m| am)|we(?:['’]re| are)) )?(?:just )?trying to (?:work out|see|find out|decide|figure out) (?:whether|if)\b|"
                   r'^(?:我|我们)?(?:只是)?(?:打算|准备|正想|正在)(?:看看|看下|对照|比对|比一下)',re.I)
SIZE_ORDER=re.compile(r'\b(?:what|which) size (?:was|did|have|is)\b|买的.{0,5}(?:什么码|哪[个一]号|什么尺寸)',re.I)
DIRECT_FIT=re.compile(r'[?？0-9]|please |can you |could you |will (?:it|they)|measure|how (?:big|large)|多大|多少|请问|帮我',re.I)


def reason_for_size(d,items,spans):
    if d.read not in ('dimensions','spec') or d.role!='question' or not d.sku:
        return None
    first=spans[d.clause]
    if not PURPOSE.search(first['quote']) or DIRECT_FIT.search(first['quote']):
        return None
    return next((i.clause for i in items if i.clause==d.clause+1 and i.sku==d.sku and i.role=='question'
                 and i.read=='ordered' and spans[i.clause]['turn']==first['turn']
                 and SIZE_ORDER.search(spans[i.clause]['quote'])),None)


def shared_property(row,prop,span,clause):
    from src.application.relay_v4_scope import PROPORTION, NEW_COMPONENT, MATERIAL_TYPE
    if (row.source!='product' or row.event.get('property')!=prop or clause not in row.event['mentions']
            or span['start']<=row.event['mentions'][0]['start']):
        return None
    first=row.evidence
    later=span['quote']
    if (prop=='material' and MATERIAL_TYPE.search(first) and not PROPORTION.search(first)
        and PROPORTION.search(later) and not NEW_COMPONENT.search(later)):
        return 'composition_precision'
    if (prop=='contents' and not re.search(r'\bhow many\b|[几多少]',first,re.I)
        and re.search(r'\b(?:are|were|is|was) there\b|\b(?:comes? with|included|included in|supplied)\b|有没|是否(?:带|附)',first,re.I)
        and re.fullmatch(r'\s*(?:and )?(?:if so,? )?how many(?: (?:pairs|pieces|sets|of them))?(?: (?:are|were) (?:there|included)| should (?:we|i) (?:have|get|receive))?[? ]*|'
                         r'(?:那|又|一共|总共|有|带|附|配|了)*(?:几|多少)(?:个|只|件|对|条|根|副|套)(?:吗|呢|来着)?[？ ]*',later,re.I)):
        return 'contents_count'
    return None


GARMENT=re.compile(r'成衣胸围|衣服的?胸围|胸围(?:是|有|为|多少|几|多大|多宽)|\b(?:garment |actual |shirt |top )?chest (?:measurement|circumference|width|size)|\b(?:measure|across|around) (?:the )?chest\b',re.I)
WEARER=re.compile(r'(?:我的?|本人|自己|身体|净|人体)胸围|胸围.{0,5}\d+|\b(?:my|your|his|her|body|our|their) (?:actual )?chest\b',re.I)


OTHER_MEASURE=re.compile(r'腰围|袖长|肩宽|衣长|下摆|腰|袖|肩|\b(?:waist|sleeves?|shoulders?|length|hem)(?: length| width)?\b',re.I)


def measurement_attribute(mentions):
    """Only a named chest measurement is supported. Resolve an option correction against its prior question."""
    seen=set()
    for span in sorted(mentions,key=lambda m:-m['turn']):
        if span['turn'] in seen:
            continue
        seen.add(span['turn'])
        text=span['quote']
        if WEARER.search(text):
            return 'unsupported'
        if GARMENT.search(text) or re.search(r'胸围|\bchest\b',text,re.I):
            return 'chest_cm'
        if OTHER_MEASURE.search(text):
            return 'unsupported'
    return 'unspecified'


def garment_field(prop,words):
    if (prop=='spec' and re.search(r'(?:尺码|码数)(?:是|为)?(?:多少|什么|哪个|多大)(?:号|码)?[？?。 ]*$',words)
            and not re.search(r'范围|几种|都有|可选|推荐|适合|参考|其他|最大|最小|宽度|长度|厘米|尺寸表|尺码表|库存|有货',words)):
        return 'ordered'
    if prop in ('spec','none') and GARMENT.search(words) and not WEARER.search(words):
        return 'dimensions'
    return prop


CARE_METHODS=(
  (r'hand[ -]?wash(?:ing|ed)?|wash(?:ing|ed)? (?:it |them |this )?by hand|手洗',r'手洗|hand[ -]?wash|by hand'),
  (r'dishwasher|洗碗机',r'dishwasher|洗碗机'),
  (r'machine[ -]?wash(?:ing|ed)?|机洗',r'机洗|machine[ -]?wash')
)
SAFETY_ADVICE=re.compile(r'\b(?:is|would be|will be|should be) (?:the |an? )?(?:safest|safe|safer|fine|okay|ok|recommended|best)\b|'
                         r'\b(?:we recommend|i recommend|you can safely|safe to|you should)\b|'
                         r'(?:可放心|建议(?:您)?|安全起见|可以放心|比较安全|更安全|最安全|最稳妥)',re.I)


def care_advice(text,tasks,facts):
    """A generic washable description does not attest a particular care method."""
    for task in tasks:
        if task.get('field')!='care':
            continue
        records=' '.join(facts[i].get('text','')+' '+facts[i].get('text_en','')
                         for i in task.get('facts',[]) if i<len(facts) and facts[i].get('tool')=='get_product')
        for piece in re.split(r'[;；。！？!?\n]|(?<=\.) ',text):
            if not SAFETY_ADVICE.search(piece) or re.search(
                    r"\b(?:whether|if|unsure|unclear|not sure|cannot confirm|can't confirm)\b|能否|是否|无法确认|不确定",piece,re.I):
                continue
            if any(re.search(method,piece,re.I) and not re.search(record,records,re.I)
                   for method,record in CARE_METHODS):
                return True
    return False


NO_VALUE=re.compile(r"目前没有|没有可查|未查到|没(?:有)?标(?:明|注)|无法(?:核实|确认|提供|给出)|没有记录|"
                    r"\b(?:couldn['’]t|can['’]t|cannot|unable to|no data|not (?:listed|available|given|shown|recorded))\b",re.I)


def missing_measurement(text,tasks,facts):
    """Treat a denial of a returned scalar as a conflicting claim, preserving the rest for a rewrite."""
    for task in tasks:
        if not (task.get('field')=='dimensions' and task.get('state')=='FOUND'
                and GARMENT.search(task.get('original') or task.get('words','')) and NO_VALUE.search(text)):
            continue
        for i in task.get('facts',[]):
            record=facts[i]
            if (record.get('tool')!='get_garment_measurements' or record.get('variant')!=task.get('target')
                    or record.get('value')!='garment_size'):
                continue
            cm=re.search(r'(\d+(?:\.\d+)?)\s*厘米',record.get('text',''))
            if cm and not re.search(r'(?<!\d)'+re.escape(cm[1])+r'(?!\d)',text):
                return True
    return False



RELATIVE_SIZE=re.compile(
    r'(?:大|小)(?:一|个)?(?:码|号)(?:的)?|(?:a |one |the )?(?:larger|smaller|bigger|next) size',re.I)
VARIANT_INTENT=re.compile(
    r"^\s*(?:i(?:['’]m| am)|we(?:['’]re| are)) (?:just )?(?:after|looking for|trying to get) "
    r"(?:the |a |one |it |this |that |same |item |size |in |from |my |order |as |before |another |of |an |like |i |ordered |bought )*"
    r"(?:larger|smaller|bigger|different|next) size(?: up| down)?[.! ]*$|"
    r"^\s*(?:我|我们)?(?:就是|只是|还|正|现在)?(?:想找|想要|想买|在找)(?:件|一件|一条|个|一双)?(?:同款|一样的|这款|之前那款)?(?:大|小)(?:一|个)?(?:码|号)(?:的)?[。！ ]*$",re.I)


def variant_owner(d,items,spans):
    """A relative description can qualify a nearby explicit variant, never replace the named target."""
    if (not d.sku or d.role not in ('context','question','preference','personal_fit') or d.prior or d.change!='none'
            or d.subject!='product' or d.tone!='neutral'):
        return None
    text=spans[d.clause]['quote']
    # A quoted relative option can be a target qualifier. Retain its parent as context.
    # Do not collapse a question about which size to choose or a distinct measurement.
    preference=VARIANT_INTENT.fullmatch(text)
    if d.role=='personal_fit':
        if (not d.words or text.count(d.words)!=1 or d.feeling or d.read!='none' or
                not re.search(r'(?:更好|更合适|就好|会好些)$|\b(?:would be (?:better|nice)|would prefer)\b',d.words,re.I)
                or re.search(r'太|不合|勒|紧|挤|短了|\b(?:too|tight|loose|hurts?|short)\b',text,re.I)):
            return
        preference=True
    if not preference:
        if not (d.read=='spec' and d.target and d.words and text.count(d.words)==1) or re.search(r'[?？]',text):
            return None
        # A relative target describes a direction, not a catalogue option. An
        # independent attribute or advice request must retain its own read.
        if RELATIVE_SIZE.fullmatch(d.target) and d.target in d.words:
            head,_,tail=d.words.partition(d.target)
            if (tail.strip(' 的.') or DIRECT_FIT.search(head) or INDEPENDENT.search(head)
                    or GARMENT.search(text) or DESCRIBE.search(text)
                    or not any(i.role=='personal_fit' and i.sku==d.sku and i.clause==d.clause for i in items)
                    or PURCHASE_REQUEST.search(head) or OTHER_FEATURE.search(head)):
                return None
            preference=True
        elif not RELATIVE_SIZE.fullmatch(d.words):
            return None
    linked=[q for q in items if q.role=='question' and q.subject=='product' and q.sku==d.sku
            and (q.read in ('stock','price') or d.role=='personal_fit' and q.read=='dimensions')
            and q.target and re.fullmatch('[A-Za-z0-9-]{1,12}',q.target)
            and (preference or d.target==q.target)
            and abs(q.clause-d.clause)==1 and spans[q.clause]['turn']==spans[d.clause]['turn']
            and re.search(r'(?<![A-Za-z0-9])'+re.escape(q.target)+r'(?![A-Za-z0-9])',spans[q.clause]['quote'],re.I)]
    return linked[0] if len(linked)==1 else None


def variant_intent(d,items,spans):
    owner=variant_owner(d,items,spans)
    return owner.clause if owner else None



CARE_INTENT=re.compile(r'^\s*(?:顺便|我|还|打算|准备|就|想|想要|计划|自己|先|正好)*(?:洗洗|洗|清理|清洁|清洗|擦一擦)(?:它|一下|一下子|一遍|干净)?[。！ .]*$|'
                       r"^\s*(?:i(?:['’]m| am) (?:going|planning) to|i (?:want|plan|intend) to) (?:wash|clean) (?:this|it|them)[. ]*$",re.I)
SEARCH_HISTORY=re.compile(r"^\s*(?:i|we)(?:['’]ve| have| had) been (?:looking|searching|hunting) for (?:the |my |our )?"
                          r"(?:care |washing |cleaning )?(?:instructions?|leaflet|manual|care label)(?: (?:all (?:morning|day|evening)|for (?:ages|hours)|everywhere|since \w+))?[.! ]*$",re.I)
ORDER_RESTATEMENT=re.compile(r'^\s*(?:我|我们)?(?:是|就|只|说|问|指|想问|的|指的|想知道)*(?:订单|下单|购买|买)(?:里|上|时|那张|那次|记录|的|那件|呀|啊|哈|呢)*[。！ .]*$|'
                             r"^\s*(?:i mean|i meant|i['’]m asking about) (?:what['’]s on |the one on |the )?(?:my |our )?order[.! ]*$",re.I)


def care_purpose(d,items,spans):
    """Place motivation on the actual instruction question, keeping the exact evidence."""
    if d.role!='question' or not d.sku or d.subject!='product' or d.read not in ('care','none','spec') or d.prior:
        return
    phrase=spans[d.clause]
    text=phrase['quote']
    if not SEARCH_HISTORY.fullmatch(text) and not (
            CARE_INTENT.fullmatch(d.words if d.words and d.words in text else text)
            and not re.search(r'[?？]|怎么|怎样|哪里|如何|能否|能不能|是否|请|帮忙|帮我',text)):
        return
    targets={j.clause for j in items if j.role=='question' and j.sku==d.sku and j.read=='care'
             and abs(j.clause-d.clause)==1 and spans[j.clause]['turn']==phrase['turn']
             and re.search(r'[?？]|怎么|如何|怎样|什么|请问|\b(?:can|how|what|should|does|is)\b',spans[j.clause]['quote'],re.I)}
    return next(iter(targets)) if len(targets)==1 else None


DEICTIC_PRODUCT=re.compile(
    r"^\s*(?:and |also |so |by the way,? )?(?:(?:did|does|do|is|are|was|were|can|would|could|will|should) (?:it|that|this|these|those|they|that one|this one)\b|"
    r"(?:what|which|how) (?:[a-z]+ ){0,3}(?:it|that|this|its|these|those|they)\b)|"
    r"^\s*(?:另外|还有|对了|那)?(?:它|这一件|这个|这一款|这件|这款|这个东西|它们|那个)(?:是|要|能|有|用|带|随|还|怎么|能否|本来|多|可|该|配|附)",re.I)
SHIFT=re.compile(r'\b(?:other one|other item|first one|former|previous one|different|instead|another|back to|neither|either)\b|另外一个|换个|前面|另一个|第一个|之前那',re.I)


def local_referent(d,clause,spans,lines,items):
    """Use one adjacent explicitly named item only when the customer's
    discourse and the preceding event identify that same item independently.
    """
    from src.application.relay_v4_grounding import item_for
    if (d.role!='question' or d.subject!='product' or d.prior or len(lines)<2
            or not DEICTIC_PRODUCT.search(clause['quote']) or SHIFT.search(clause['quote'])
            or item_for(clause['quote'],lines)):
        return
    lead=spans.get(d.clause-1)
    if (not lead or lead['turn']!=clause['turn'] or not 0<=clause['start']-lead['end']<=2
            or re.search(r'[?？“”"]|\b(?:both|either|neither|said|told)\b|都|两[个件样]',lead['quote'],re.I)):
        return
    line=item_for(lead['quote'],lines)
    subjects={p.sku for p in items if p.clause==d.clause-1 and p.subject=='product'
              and p.role in ('praise','complaint','observation') and p.sku}
    if line and subjects=={line['sku']}:
        return line,lead


OWN_WORK=re.compile(
    r"(?:我|我们|自己|亲手)(?:自己|动手|亲手|给它|在上面|又|重新|后来|回家后)*(?:画|绣|改造|印上|加工|编织|染|缝|装饰|设计|涂|搭配|剪裁|改了).{0,23}(?:效果|成果|作品|图案|手艺)|"
    r"\b(?:i|we) (?:painted|embroidered|decorated|dyed|printed|drew|reworked|redesigned|altered|customi[sz]ed)\b.{0,55}\b(?:results?|how it turned out|my work|my design|my drawing)\b",re.I)


def evaluates_own_work(d,clause):
    if d.role!='praise' or d.subject!='product':
        return False
    text=clause['quote']
    if not (m:=OWN_WORK.search(text)):
        return False
    from src.application.relay_v4_grounding import EVALUATION
    # An explicit evaluation before the project, or of a specific feature
    # alongside it, is independent feedback about the purchased item.
    return not (EVALUATION.search(text[:m.start()]) or re.search(
        r'质量|手感|面料|材质|做工|商品本身|本身|本来就|原本就|\b(?:fabric|stitching|quality|itself|material|service)\b',
        text,re.I))


OPEN_TOPIC=re.compile(
    r"\s*(?:can|could|may) (?:i|we) (?:ask|check|enquire|inquire) (?:something |a question )?(?:on|about|regarding) (?:my|our|the|this|that) [\w '’-]{2,65}\??\s*|"
    r"\s*(?:我|想|可以|能不能|能|能否|能再|就)*(?:问问|询问|咨询|请教|问一下)(?:一下|下)?(?:我买的|那款|这款|那个|这个)[\u4e00-\u9fff]{1,8}(?:吗|么|不)[？。 ]*",re.I)
INDEPENDENT=re.compile(
    r'\b(?:how|which|what|why|whether|when|where|price|size|colour|color|warranty|dimensions?|materials?|stock|order status|'
    r'length|availability|delivery|refund|return|exchange|packing|lining|width|capacity|fit|care|washing)\b|'
    r'多少|怎么|问题|型号|规格|大小|颜色|材质|尺码|有货|库存|洗法|尺寸|重量|价格|面料|退|换|坏|缺|能否',re.I)


def question_context(d,clause,items,spans,single_line):
    """Attach context to the question it introduces. Do not invent a need for a
    generic product lookup, or assume that a description is an adverse event.
    """
    if (d.subject!='product' or d.tone!='neutral' or d.prior or d.change!='none'
            or d.feeling or not (single_line or d.sku)):
        return
    text=clause['quote']
    if d.role=='question':
        if d.read not in ('none','ordered','spec') or not OPEN_TOPIC.fullmatch(text) or INDEPENDENT.search(text):
            return
        fields={d.read} if d.read=='ordered' else None
    elif d.role=='observation':
        if re.search(r'磨损|破|少了|缺[件少失]|少[一了]|掉[皮色漆]|松动|松了|损坏|断|污|瑕疵|脱落|漏|不对|不符|不正常|接受|发错|'
                     r'\b(?:bent|faded|cracked|patched|old|used|fake|bad|dirty|awful|unfinished|discolou?red|damaged|wrong|different|broken|missing|torn|loose|stain|scratched|leak|crack|defect|accepted|despite)\b',text,re.I):
            return
        if re.search(r"\b(?:looks?|appears?|seems?) (?:to be |like )?(?:[a-z]{1,18}[- ]){0,2}[a-z]{1,18}[. ]*$|看[起上]来(?:像|是|有点像).{1,10}[。 ]*$",text,re.I):
            fields={'material','spec'}
        elif re.search(r'(?:[盒袋箱包]里|[从把].{0,7}[盒袋箱包]).{1,17}(?:散落|掉出来|撒出来|倒出来)|'
                       r'\b(?:spilled|fell) out of (?:the|my|our) (?:box|case|bag|packet)\b',text,re.I):
            fields={'contents'}
        else:
            return
    else:
        return
    for p in items:
        if (p.role=='question' and p.subject=='product' and p!=d and p.read!='none'
                and (not fields or p.read in fields) and (single_line or d.sku==p.sku)
                and 0<=p.clause-d.clause<=2 and spans[p.clause]['turn']==clause['turn']):
            return p.clause
