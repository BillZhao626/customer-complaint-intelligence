"""Preserve the requested operation, time horizon and limits on other parties."""
from calendar import monthrange
from datetime import date, timedelta
import re


# Quoting, declining and asking about an exchange use the same operation vocabulary.
EXCHANGE_NOUN=r'(?:exchange|swap)'
ACTIONS={
    'return':re.compile(r'(?<!后)退货|退回去|退回商品|(?:想|要是|打算|如果|准备|申请|决定|选择|要|可以)退(?!款|差价)|\breturns?(?:ing|ed)?\b',re.I),
    'exchange':re.compile(r'换货|换码|换大|换小|换成|换一(?:个|件|双)|(?:想|要是|打算|如果|准备|申请|决定|选择|要|可以)换(?!洗)|\b(?:'+EXCHANGE_NOUN+r's?|exchanging|replace(?:ment)?)\b',re.I)
}
TIME=re.compile(r'最晚|截止|几天|多少天|多久|多长|何时|时间|期限|时限|期内|核查期|窗口|什么时候|\b(?:by when|last (?:date|day)|time (?:left|frame)|how late|days?|windows?|periods?|time limits?|deadlines?|how long|how much time|until when|when (?:can|could|do|must|would|should|will) (?:i|we) (?:have to |need to |still )?(?:ask|apply|request|file|start|make|submit|exchange|return|send|register)\b|when can)\b',re.I)
SECONDARY=re.compile(r'运费|邮费|运单|多久到|多久到账|收货后多久退款|发货后|快递多久|退款|照片|凭证|证明|'
                     r'\b(?:postage|cost|refund|arrive|takes?|photo|receipt|proof)\b',re.I)
NEGATED=re.compile(r"不(?:考虑|打算|想|选择|是|要)?|别|不用|而非|not|no|don['’]t|instead of|rather than",re.I)


def operation(text):
    """A single affirmative remedy has to be in the scope of the asked deadline."""
    if not TIME.search(text) or SECONDARY.search(text):
        return None
    candidates=set()
    for action,pattern in ACTIONS.items():
        for match in pattern.finditer(text):
            left=re.split('[。？?!！,，;；]',text[:match.start()])[-1]
            if not re.search(r'(?:'+NEGATED.pattern+r')\s*(?:想|要|办|申请|to|a|an|my|any|do)?\s*$',left,re.I):
                candidates.add(action)
    if len(candidates)==1:
        return candidates.pop()


def contextual_read(d,clause):
    if d.role!='question' or d.read not in ('procedure','exchange','return','none'):
        return d.read
    # A narrow verbatim span may start *inside* a coordinated predicate.
    # Keep the independently requested axis if the full clause supports both.
    if d.read in ACTIONS and shared_actions(clause):
        return d.read
    words=d.words if d.words and d.words in clause else ''
    kind=operation(words) or operation(clause)
    if kind:
        return kind
    return d.read


# An immediately adjacent deictic question supplies the request predicate for
# a reported attribute. A second attribute, remedy or SKU is independent.
ORDER_QUERY=re.compile(r'^\s*(?:so\s*,?\s*)?(?:what|which)(?: one| size| colour| color| version| variant)? did (?:i|we) (?:order|buy|choose|get|select|pick)\s*[?.!]*\s*$|^\s*(?:那|所以)?我(?:们)?(?:买|选|订|下单)(?:的|了)?(?:是)?(?:哪一?个|哪个|哪款|什么|哪种|几码)[？。]?\s*$',re.I)
VARIANT=re.compile(r'\b(?:size|colou?r|thickness|capacity|variant|version)\b|尺码|颜色|规格|厚度|容量',re.I)
VERIFY=re.compile(r"^\s*(?:does (?:this|that|your|my|the) (?:order|listing|description|product page) (?:include|list|show|mention) (?:one|that|it)|is (?:that|this) what (?:your|the) (?:listing|label|description|product page) says(?: too| as well)?|(?:is|was) (?:this|it|that) (?:true|right|correct|so|(?:listed |shown |included )?(?:in|on) (?:the |your |its )?(?:specs?|specifications?|description|listing|record|catalogue?|product page|box|label))|can you (?:verify|check|confirm) (?:this|that|it))\s*[.?!]*\s*$|^\s*(?:是这样吗|有这回事吗|(?:说明|商品页|参数|规格)(?:上|里)?(?:写|说|有提到)(?:了)?吗|能核实下吗)[？。]?\s*$",re.I)


def co_reference(a,b):
    if a is None or b is None or a['turn']!=b['turn'] or not (0<=b['start']-a['end']<=2):
        return None
    if ORDER_QUERY.fullmatch(b['quote']) and VARIANT.search(a['quote']):
        return 'ordered'
    if VERIFY.fullmatch(b['quote']) and not re.search(r'[?？]',a['quote']):
        return 'verify'


def requested_variant(d,raw,spans):
    other=[v for v in raw.items if v.role=='question' and d.sku and v.sku==d.sku and v.clause==d.clause+1]
    return (d.read in ('spec','ordered','dimensions') and len(other)==1 and other[0].read=='ordered'
            and co_reference(spans[d.clause],spans[other[0].clause])=='ordered')


PRECAUTION=re.compile(r"\s*(?:(?:那|还|得|需要|要|是不是|是否|用不用|必须|要不要|应该|能不能|先|得先|需要先){0,5}(?:断电|拔掉插头|关机|切断电源|关掉电源)(?:吗|么|不|吧|对吗|是吗|才行吗)?|"
    r"(?:and )?(?:do (?:i|we) (?:need|have) to|must (?:i|we)|should (?:i|we)) (?:switch (?:it |the machine )?off|turn (?:it |the machine )?off|unplug (?:it|the machine))(?: first| beforehand)?)\s*[?？。.]*",re.I)


UNIT_ONLY=re.compile(
    r"\s*(?:(?:i|we)(?:['’]d like| need| want| prefer)(?: it| this| them| the answer)? |please (?:reply|give it) )?(?:in |using )?(?:centimet(?:er|re)s?|millimet(?:er|re)s?|met(?:er|re)s?|inch(?:es)?|feet|grams?|kg|cm|mm|lit(?:er|re)s?|ml)(?: please|, please)?[.! ]*|"
    r"\s*(?:我|我们|麻烦|请|要|希望|想要|用|按|以|最好|换成)*(?:厘米|毫米|公分|米|英寸|克|公斤|千克|毫升|升)(?:算|计|为单位|就好|就行|表示|告诉我|吧)*[。！ ]*",re.I)
DIMENSION=re.compile(r'\b(?:size|length|width|weight|height|depth|capacity|thickness|volume|dimensions?|measurements?|diameter|drop|inseam|how (?:long|wide|tall|deep|heavy|thick))\b|'
                     r'尺寸|尺码|长度|宽度|厚度|高度|容量|重量|直径|多[长宽厚高重]',re.I)


def remedy_antecedent(action,clause,spans):
    if action not in ACTIONS or not TIME.search(clause['quote']):
        return
    if any(p.search(clause['quote']) for p in ACTIONS.values()):
        return
    lead=next((s for s in spans.values() if s['turn']==clause['turn'] and 0<=clause['start']-s['end']<=2),None)
    if not lead or not re.search(r"^\s*(?:i meant|what i meant was|actually|i mean|i was asking about|我说的|我问的|我的意思|其实是|说错了)",lead['quote'],re.I):
        return
    matches=[k for k,p in ACTIONS.items() if p.search(lead['quote'])]
    if matches==[action] and not NEGATED.search(lead['quote']) and not re.search(r'[?？]',lead['quote']):
        return lead


# A second sentence may ask for the duration of the very same window.
# The action, line, contact and antecedent must agree. Preserve BOTH quotes.
DURATION=re.compile(
    r"\s*(?:and |so |then )?(?:how (?:long|much time|many days?|many weeks?) (?:do|would|will) (?:i|we) (?:have|get)(?: for (?:that|this|it))?|"
    r"how (?:many days?|long) (?:would (?:it|that) be|is (?:it|that|the window)))\s*[?!. ]*|"
    r"\s*(?:那|所以|还|一共|总共|具体|最长|我|我们|可以|会|能|算|有|是)*(?:多长时间|多久|几天|多少天)[啊呀呢吗？。 ]*",re.I)


def followup(row,prop,clause):
    if (row.source=='after_sales' and prop in ACTIONS and row.event.get('line_id')
            and row.event.get('property')==prop and DURATION.fullmatch(clause['quote'])):
        last=row.event['mentions'][-1]
        if (last['turn']==clause['turn'] and 0<=clause['start']-last['end']<=2
                and operation(last['quote'])==prop):
            return 'window_duration'
    if row.source!='product' or not row.event.get('line_id'):
        return None
    prior=row.event['property']
    last=row.event['mentions'][-1]
    if (prop==prior=='care' and last['turn']==clause['turn'] and 0<=clause['start']-last['end']<=2
            and PRECAUTION.fullmatch(clause['quote'])
            and re.search(r'洗|清理|清洁|拆下|取出|\b(?:wash|clean|remove|cleaning|washing)\b',last['quote'],re.I)):
        return 'care_prerequisite'
    if (prop in ('spec','dimensions') and prior in ('spec','dimensions')
            and last['turn']==clause['turn'] and 0<=clause['start']-last['end']<=2
            and UNIT_ONLY.fullmatch(clause['quote']) and DIMENSION.search(last['quote'])):
        return 'unit'
    joined=co_reference(row.event['mentions'][-1],clause)
    if joined=='ordered' and prior==prop=='ordered':
        return 'variant_restatement'
    if joined=='verify' and prior==prop and prop in ('spec','contents','material','care','dimensions'):
        return 'attribute_confirmation'


def same_update(prev,change,clause,now,changed,replaced):
    if not (prev and change.prior in changed and change.prior not in replaced and change.role=='update'
            and prev.kind=='complaint' and prev.source==change.subject and prev.state=='corrected'
            and change.change in ('resolved','withdrawn') and prev.event['change_span']['turn']==now):
        return False
    if change.sku and change.sku!=prev.event.get('sku'):
        return False
    return (prev.event['change_span']['end']<=clause['start'] and not re.search(
        r"未解决|没解决|尚未|没撤回|还没|并没有|尚不|还不能|\b(?:not|never|didn.t|isn.t|hasn.t|unresolved)\b",clause['quote'],re.I))


MONTH_END=re.compile(r'(?<!下)(?<!上)月底|(?<!下)(?<!上)月末|\b(?:end of (?:the|this) month|month[ -]end|end of month)\b',re.I)
FUTURE_CHECK=re.compile(r'(?:届时|到时候|月底|月末|回来|回去|回家|之后|那时|等到).{0,28}(?:联系|咨询|问|处理|核对|核查|确认|申请)|'
                        r'\b(?:wait until|at (?:the )?end of|then contact|when you (?:return|get back)|contact .{0,32}then)\b',re.I)
WARNING=re.compile(r'(?:不要等|别等|不要拖|可能已|超过|超出|来不及|过期|已过|错过|逾期|尽快|提前|现在就|到期前)|\b(?:sooner|already|too late|before then|outside|past|could miss|might miss|may miss|do not wait|don.t wait|earlier|now)\b',re.I)


def timing(task,order,line,context,fields):
    """Compare month-end only when the stored per-line rule and calendar support it."""
    window=task.get('window')
    if not window or not line or not order or not MONTH_END.search(context):
        return
    days=(order.get('line_services',{}).get(line['line_id']) or {}).get('days_from_delivery')
    policy=next((f for f in fields if f.get('policy_action')==window['action'] and f.get('as_of')
                 and f.get('line_id')==line['line_id'] and f.get('order_id')==order.get('id')),None)
    if not policy or type(days)!=int or not 0<=days<=window['days']:
        return
    today=date.fromisoformat(policy['as_of'])
    last=today+timedelta(days=window['days']-days)
    horizon=today.replace(day=monthrange(today.year,today.month)[1])
    if last<horizon:
        policy['window_check']=dict(as_of=today.isoformat(),elapsed_days=days,
            delivered=(today-timedelta(days=days)).isoformat(),days=window['days'],
            through=last.isoformat(),month_end=horizon.isoformat())
        window['month_end']='outside ordinary period. Suggest checking now. Never recommend waiting.'
        policy['text']+='按签收记录计算，本月底已超出常规核查期。'
        policy['text_en']+=' The end of this month is past the normal review period, based on the delivery record.'


def delay_warning(window,body,zh):
    if 'month_end' not in window:
        return body
    if FUTURE_CHECK.search(body) and not WARNING.search(body):
        body=window['statement' if zh else 'statement_en']
    if not (MONTH_END.search(body) and WARNING.search(body)):
        body+=('按签收记录算，月底会超过这个期限，建议现在就请客服核查。' if zh else
               ' Based on the delivery date, the end of this month is outside that window. Please check with staff now.')
    return body


CALLER=r'(?:司机|骑手|快递(?:员|小哥)|配送员|送货员|店员|门店|承运商|物流公司|driver|courier|carrier|rider|delivery person|shop|store)'
EXTERNAL_PROMISE=re.compile(
    r'(?:不会让|保证|确保|会让|会通知|已通知|已要求|已安排|已阻止).{0,6}'+CALLER+r'.{0,15}(?:打电话|联系|回电|来电|致电|打扰)|'
    +CALLER+r'(?:也|肯定)?不会.{0,8}(?:打电话|联系|回电|来电|致电|打扰)|'
    +CALLER+r"\s+(?:(?:will not|won['’]t|will never) (?:call|contact|ring|phone)|will (?:call|contact|phone|ring))\b|"
    r"\b(?:i|we)(?:['’]ll| will| have|['’]ve) (?:ensure|make sure|ask|tell|told|stop|prevent|instruct).{0,20}"+CALLER+r'.{0,30}(?:call|contact|ring|phone)',re.I)
CALL_LIMIT=re.compile(
    r'(?:不(?:要|必|用|希望)|别|无需)(?:再)?(?:让|叫|要求|安排|请)?(?:那个|这位|那位)?'+CALLER+r'.{0,10}(?:电话|联系|来电|致电|打扰|回电)|'
    r"\b(?:do not|don['’]t|no|not to).{0,20}"+CALLER+r'.{0,14}(?:call|contact|ring|phone)|\bno (?:phone )?calls? from (?:the |your )?'+CALLER,re.I)


def external_commitment(text):
    for m in EXTERNAL_PROMISE.finditer(text):
        if not re.search(r'(?:不|不能|无法|没法|不能向您|无法向您|can.t|cannot|can not|unable to)(?:保证|确保|承诺|确认|.{0,24}(?:guarantee|promise|ensure|confirm) (?:that )?(?:the )?)?$',text[:m.start()],re.I):
            return True
    return False


def local_contact(sentence,context,zh):
    # Avoid removing compound replies or giving assurances about a third party.
    if (not CALL_LIMIT.search(context) or not external_commitment(sentence)
        or re.search(r'申请|发货|退款|扣款|核查|预留|记录显示|订单|发票|投诉|request|application|refund|register|shipment|reservation|charge|\d',sentence,re.I)):
        return sentence
    if not re.match(r"^\s*(?:另外|同时|也|我|我们|明白|理解|您|已|关于|按|不会|保证|确保|会让|会通知|the |your |as |i\b|we\b|and |also|"+CALLER+r")",sentence,re.I):
        return sentence
    if re.search('不满|感谢|抱歉|对不起|很遗憾|sorry|understand|distress|regret',sentence,re.I):
        return sentence
    actors=[re.search(CALLER,v[0],re.I)[0] for v in CALL_LIMIT.finditer(context)]
    if len(set(actors))!=1:
        return sentence
    who=actors[0]
    return (f'您不希望{who}来电，这一点我明白。我无法保证{who}不会联系您。' if zh else
            f'I understand you don’t want a call. I can’t guarantee whether the {who} will call.')


# Removing a request also removes an explanation only if the sentence depends
# entirely on that request and makes no additional substantive assertion.
DEPENDENT=re.compile(
    r'^\s*(?:这样|以便|便于|这将|这会)(?:可以|才|能|就|便于|有助于|方便|帮助|帮你|帮您|更准确地|更好地|更快地|让|使|您|我们|我)*(?:核查|核实|核对|了解|查明|检查|查看|看看|确认|判断)(?:下一步|怎么处理|怎么做|一下|具体|这个|当时|相关|详细|的|此事|情况|经过|问题|详情|信息|原因|记录)*[。！ ]*$|'
    r'^\s*(?:this|that) (?:could|would|can|will) help (?:me |us )?(?:check|review|verify|confirm|look into)(?: (?:this|that|it|what happened|the (?:issue|incident|details|situation)))?[.! ]*$',re.I)


LINK=re.compile(r'\s*(?:和|跟|及|、|与|还有|以及|或者|或|/|,?\s*and|or|&|and/or|vs\.?|versus)\s*(?:an?\s+)?',re.I)
NOT_SHARED=re.compile(r'不想|不是|不要|不需要|不换|不退|而非|只问|只查|只关心|不用|'
    r"\b(?:neither|not|rather than|instead of|don['’]t|didn['’]t|no need|except)\b",re.I)


def shared_actions(clause):
    """The predicate scopes a list of actions, not the first matching noun."""
    if SECONDARY.search(clause) or NOT_SHARED.search(clause):
        return
    hits=sorted((m.start(),m.end(),k) for k,p in ACTIONS.items() for m in p.finditer(clause))
    if len(hits)!=2 or hits[0][2]==hits[1][2] or not LINK.fullmatch(clause[hits[0][1]:hits[1][0]]):
        return
    return [k for _,_,k in hits]


def policy_reads(d,items,clause):
    if (d.role!='question' or d.read not in ('procedure','return','exchange','none')
            or d.change!='none' or d.prior
            or (d.read not in ACTIONS and not TIME.search(clause))
            or any(v.clause==d.clause and v.role=='question' and v is not d for v in items)):
        return
    return shared_actions(clause)


def policy_items(items,spans,lines,history,excluded,now,premises,links):
    """Compile one policy comparison per bound line, including deictic duration refinements.

    Order cardinality says nothing about the scope of this question. On multi-line
    orders require one authorized SKU AND an explicit local or prior subject anchor.
    Reject an incompatible item, change, competing remedy or non-duration qualifier.
    """
    from src.application.relay_v4_grounding import item_for
    previous={r.event.get('line_id') for r in history
              if r.kind=='inquiry' and r.state=='current' and r.event.get('line_id')}
    consumed=set()
    for d in items:
        if id(d) in consumed:
            continue
        head=spans[d.clause]
        axes=policy_reads(d,items,head['quote'])
        candidates=[l for l in lines.values() if (not d.sku or l['sku']==d.sku)
                    and l['line_id'] not in excluded]
        if not axes or len(candidates)!=1 or head['turn']!=now:
            yield d
            continue
        line=candidates[0]
        if len(lines)>1:
            subjects={x.sku for x in items if x.sku and spans[x.clause]['turn']==now}
            names=[item_for(s['quote'],lines.values()) for s in spans.values() if s['turn']==now]
            named={l['line_id'] for l in names if l}
            if subjects!={line['sku']} or (named or previous)!={line['line_id']}:
                yield d
                continue
        tail=[v for v in items if v.clause==d.clause+1 and v.role=='question'
              and v.change=='none' and not v.prior and v.read in (*ACTIONS,'procedure','none')
              and (not v.sku or v.sku==line['sku']) and spans[v.clause]['turn']==now
              and DURATION.fullmatch(spans[v.clause]['quote'])]
        refine=[spans[tail[0].clause]] if len(tail)==1 else []
        if refine:
            consumed.add(id(tail[0]))
        links.append(dict(reason='scoped_periods',clause=d.clause,line=line['line_id'],
                          operations=axes,refinement=refine))
        for action in axes:
            row=d.model_copy(update=dict(read=action,prior=0,words=head['quote'].strip()))
            premises[id(row)]=[*premises.get(id(d),[]),*refine]
            yield row


def simple_comparison(text):
    """A narrow proof for the optional local composer. Mixed questions go to the Writer."""
    clauses=[x.strip() for x in re.split('[。!?！？\n]+|[.](?:\\s|$)',text) if x.strip()]
    head=[s for s in clauses if TIME.search(s) and shared_actions(s)]
    if len(head)!=1 or re.search(r'\d|[,，;；:]|如果|条件|超过|延期|限于|剩|(?:还|再)有|'
        r'\b(?:left|remaining|date|extend|late|if|unless|after|before|until|eligible|already|which|why)\b',head[0],re.I):
        return False
    tails=[s for s in clauses if DURATION.fullmatch(s)]
    if tails and (len(tails)!=1 or clauses[-1]!=tails[0] or clauses[-2]!=head[0]):
        return False
    return sum(text.count(c) for c in '?？') <= 1+len(tails) and not any(
        SECONDARY.search(s) or TIME.search(s) or any(p.search(s) for p in ACTIONS.values())
        for s in clauses if s != head[0] and s not in tails)


def option_and_lookup(first,prop,size,clause,span):
    """One stock question can be read twice, once for its option and once for its predicate."""
    if not (prop=='stock' and first.event.get('property')==prop and size
            and first.event.get('target')==size and clause in first.event['mentions']):
        return False
    from src.application.relay_v4_bindings import stated_sizes
    text=clause['quote']
    if (stated_sizes(text)!={size.upper()} or re.search(
            r'补货|到货|[哪各]?门店|仓库|渠道|(?<!没)多少钱|\b(?:branches|stores|warehouse|restock|arrival|price|when)\b',text,re.I)):
        return False
    target=re.compile(
        r"\s*(?:(?:那|要是|假如|如果|换成|换到|换|想换|选|改成|改为|改选|要|这个|还是|那就|我选|想看|这次)*"
        +re.escape(size)+r"(?:号|码|的|呢|的话|那个|款)*|"
        r"(?:(?:how|what) about |for |in |if i (?:switch to|pick|choose) )?(?:a |an |the )?(?:size )?"+re.escape(size)+r")[?？.,， ]*",re.I)
    query=re.compile(r'有货|没货|有现货|库存|有多少|剩几|还有吗|\b(?:stock|availability|available|have any|how many)\b',re.I)
    a,b=first.evidence,span['quote']
    return bool(target.fullmatch(a) and query.search(b) or target.fullmatch(b) and query.search(a))


def different_care_predicate(prev,prop,clause):
    """A prerequisite and an independently asked capability are separate assertions."""
    if not (prev and prev.kind=='inquiry' and prev.event.get('property')==prop=='care'
            and prev.turn<clause['turn']):
        return False
    prior=prev.evidence
    nxt=clause['quote']
    prerequisite=re.compile(r'断电|拔掉|关机|关闭电源|\b(?:unplug|disconnect|(?:switch|turn|power)\b.{0,32}\boff)\b',re.I)
    capability=re.compile(r'可(?:以|否)?拆|能.{0,5}(?:拿|取|拆)|\b(?:come out|come off|removable|detach|remove|take .{1,25} out)\b',re.I)
    added=re.compile(r'还有|另外|也能|也可以|能不能再|\b(?:also|as well|too|separately|another thing)\b',re.I)
    return bool(prerequisite.search(prior) and not prerequisite.search(nxt)
                and added.search(nxt) and capability.search(nxt))


def handoff_request(words):
    """Only coalesce a control with its own supporting question, never a service incident."""
    from src.application.service_triage import explicit_human_request
    from src.application.relay_service_plan import HANDOFF
    return (not NOT_SHARED.search(words) and not re.search(r'[,，;；]|以及|还有|\b(?:and|also|why)\b',words,re.I)
            and (explicit_human_request(words) or HANDOFF.search(words)
                 or re.search(r'\b(?:get|reach|contact|ask|find) (?:a |an |some)?(?:person|agent|human)\b',words,re.I)))
