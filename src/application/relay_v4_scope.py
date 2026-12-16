"""Identify customer limits and determine whether an additional request serves a real transaction."""
import re
from src.application.relay_v4_operations import CALL_LIMIT
from src.application.relay_v4_context import MATERIAL_DETAIL, SPECIFIC_FIBRE


# A standalone prohibition on inference can contain an embedded interrogative.
# Leave compound, contrastive and conditional questions available for interpretation.
def no_speculation(text):
    s=text.strip().rstrip('。.!！')
    return bool(re.fullmatch(
        r"(?:please )?(?:do not|don['’]t|never) (?:guess|assume|speculate)(?: .+)?|"
        r"(?:请|麻烦)?(?:不要|别|不用)(?:去|再|随便|自行)?(?:猜测?|臆测|推测|假设|推断).*",s,re.I)
        and not re.search(r"[,，；;？?。！!:：]|\b(?:but|and|instead|though|unless|can you|could you|please tell)\b|"
                          r"不过|但是|还是请|能否|能不能|请问|只想|麻烦你|告诉我|查一下",s,re.I))


# Retain verbatim constraints independently from the selected issues and writer retries.
# An opt-out reports the customer's preference, never a completed transaction.
# Use the same read-only preferences in titles and message bodies.
EMAIL_ONLY=r"(?:please )?(?:(?:reply|respond|answer|contact me) (?:by|via) e-?mail only|only (?:reply|respond|answer|contact me) (?:by|via) e-?mail|e-?mail only)|(?:请)?只(?:用|通过|以)邮件(?:回复|答复|联系)"
DELIBERATE=re.compile(r"\s*(?:i|we)(?:['’]d| would| want| need| prefer| have)(?: like)? to (?:think (?:about (?:it|this)|(?:it |this )?over)|decide|consider (?:it|this|my options|our options))(?: first| before (?:applying|filing|deciding|submitting|making a decision))?[. !]*",re.I)
CHOICE={
    'email_only':EMAIL_ONLY,
    'information':r"(?:(?:for now|right now|at (?:this|the) (?:point|moment|stage)),? )?(?:(?:i['’]m|we['’]re|i am|we are) (?:just|only) (?:asking|looking|checking)(?: for (?:some )?(?:information|details|advice))?|(?:just |only )?(?:information|advice|details) only|just (?:information|advice|details))(?: at this (?:point|stage)| right now| for now| please|,? thanks)?(?=[.! ]*$)|(?:现在|这次|暂时|目前|先)*(?:我|我们)?(?:只是|只想|就想|就|只)(?:先|再)?(?:咨询|了解|问问|问一下)(?:一下|下|情况|而已|就好|就行|哈)*(?=[。！ ]*$)",
    'defer_purchase':r"(?:我|我们)?(?:还|现在|目前|暂时|眼下)?(?:不|没|没有)(?:打算|计划|准备|想|考虑)(?:现在|目前|暂时|马上|立刻|再|另外|另|重新|自己|单独)*(?:购买|买|订购|下单)|(?:i|we)(?:['’]m|['’]re| am| are) not (?:planning|looking|going) to (?:order|buy|purchase)(?: any| another| replacements?| more| extras?| now| yet| for now| right now| at present)*",
    'defer_exchange':r"(?:我|请)?(?:暂时|先|现在)?(?:不要|别|不用|不必|无需)(?:给我|为我|帮我|替我)?(?:直接|马上|擅自|现在|当场)(?:为我|给我|替我|帮我)?(?:办理|安排)?(?:换货|换码|更换|换)(?:了|哈|吧)?|(?:please )?(?:do not|don['’]t) (?:go ahead and )?(?:exchange|swap|replace)(?: it| this| that| them)? (?:directly|yet|for now|right away)",
    'no_purchase':r"(?:please )?(?:no need to|don['’]t|do not) (?:order|reorder|arrange (?:an? )?delivery|send (?:a |an |me |any )?(?:replacement|spare|item|parcel|package)|ship|dispatch|place (?:an? )?order)|(?:请|先)?(?:不用|不必|不要|别|无需)(?:再|给我|替我|先)*(?:补寄|寄出|寄送|发货|下单|补发)",
    'no_replacement_lookup':r"(?:please )?(?:no need to|do not|don['’]t) (?:look (?:up|for)|check|search for|find) (?:a |an |any )?(?:replacement|alternative|exchange)s?|(?:不必|不要|不用|别)(?:帮我|给我)?(?:查|找|看)(?:替代品|替换品|代替品|换货)",
    'no_return':r"(?:我|我们)?(?:还|目前|这次|暂时|现在)?不(?:准备|打算|考虑|想|计划)(?:现在|再|直接|申请)?退(?:货|掉|回)?|(?:i|we)(?:['’]m| am|['’]re| are) not (?:asking|requesting) (?:you |anyone )?to (?:start|open|set up|initiate|file|process|arrange) (?:a |any |the )?return|(?:please )?(?:don['’]t|do not|no need to) (?:open|start|set up|initiate|request|file|arrange|process) (?:an? |any )?return",
    'decline_exchange':r"(?:那|我|这次)?(?:暂时|先)?(?:不|别)(?:换货|换码|换)(?:了|吧|哈)?|(?:暂时|先)?(?:请|麻烦)?(?:不要|别|不用|不必|无需)(?:给我|替我|帮我|给我们|为我|再|先|直接)*(?:更换|换|换货|换码)(?:了|吧|哈)?",
    'no_replacement':r"(?:neither(?: (?:one|item|product|of (?:these|them|those)))?|nothing) (?:needs|requires) (?:replacing|to be replaced|(?:a )?replacement)|(?:we|i) (?:do not|don['’]t) (?:want|need) (?:any )?replacements|(?:都|两样都|两件都|两个都)(?:不必|不用|不需要|无需)(?:替换|换新|更换)",
    'channel':r"(?:a |one )?(?:written|email) (?:reply|response|answer) only(?:,? please)?|(?:我|我们|这次|这边|本次)?(?:这次|请|希望|要求|只要|只需|用|只用|只|给我|在这里|在这|在此|通过)*(?:书面|文字|邮件)(?:答复|回复|联系|沟通)(?:就好|就行|即可|就可以)?|(?:i|we)(?:['’]d| would) (?:prefer|like)(?: to)? (?:keep (?:this|it) )?(?:in writing|a written (?:reply|response|answer)|(?:a |an )?(?:reply|response|answer) in writing)|(?:please )?(?:reply|respond|answer) (?:here|in writing|in this (?:thread|chat)) only|(?:please )?only (?:reply|respond|answer) (?:here|in writing)|只(?:要|用|能|需)?(?:在这里|在这|用文字|书面|文字)(?:回|答)",
    'no_pickup':r"(?:请|我|先)?(?:不需要|不想|不要|不必|不用|别|无需)(?:再|给我|帮我|替我|安排|叫)*(?:上门)?(?:取件|揽收|取货)|(?:please )?(?:no|do not|don['’]t|no need to) (?:arrange |book |request |schedule )?(?:a |any )?(?:pickup|collection)",
    'no_case':r"(?:请|麻烦|目前|先|暂时)?(?:别|不必|不想|不要|不用|无需|不需要)(?:再|另|帮我|替我|为我|给我|先|直接)*(?:开单|开工单|立案|登记投诉|开投诉单)|(?:please )?(?:do not|don['’]t|no need to) (?:open|create|file|raise|start) (?:a |an |any )?(?:case|ticket|claim)",
    'pause':r"(?:暂时|现在|目前|先)?(?:我|我们)?(?:先|暂时)?(?:不|别|不想|不打算|不要|不用)(?:再|提|提起|走|办|申请|安排|发起|进行|做|给我|帮我|替我)*(?:售后|登记|提交|处理|操作|申请|办理|办|开单)|(?:i|we)(?:['’]m|['’]re| am| are) not (?:yet )?(?:ready|prepared|willing|planning) to (?:arrange|start|open|set up|file|send|submit|request|process) (?:anything|(?:an? |the )?(?:case|ticket|request|claim|complaint|return|exchange))(?=[.! ,;]*$)|(?:i|we)(?:['’]m|['’]re| am| are) not (?:asking|requesting) (?:you |anyone )?(?:to )?(?:arrange|do|start|open|set up|file|send|process)(?: (?:that|it|anything|one|this|a case))?|(?:please )?no (?:action|steps|arrangements|requests?)(?: for now| yet| at this (?:point|stage))?|(?:目前|暂时|现在|先)?(?:两项|两个|这两种|这两项|哪一个|哪种|两种)?(?:暂时|先|目前)?(?:都|均)(?:暂时|先)?(?:不用|别|不要|不必|不)(?:处理|申请|办理|办|操作|提交)|(?:please )?(?:no need to|don['’]t|do not) (?:set (?:it|anything) up|start anything|arrange anything|do anything)|(?:please )?leave (?:it|the order|my order) (?:alone|as (?:it is|is)|unchanged)|(?:请|我)?(?:暂时|目前|现在|先)?(?:别|不用|不必|不要|无需|不要求)(?:你们|给我|帮我|替我|为我|先|再)*(?:操作|办售后|处理|申请|办理|提交|开单)",
    'retain':r"(?:i|we)(?:['’]ll| will) (?:hang on to|keep|hold on to) (?:it|them|this|these) (?:for now|for the moment|for a while)|(?:暂时|目前|先)留着",
    'no_call':r"(?:i|we)(?:['’]d| would) (?:prefer|rather) not (?:to )?(?:get|receive|have) (?:a |any )?(?:phone )?calls?|(?:我|我们)?(?:不想|不需要|不用|不希望)(?:再|接到|接|打|收到)*(?:电话回访|电话|来电|回电)|(?:请|先)?(?:不要|不必|别|不用)(?:给我|安排)?电话回访|(?:please )?(?:no (?:phone|telephone) contact|no (?:phone )?call(?:[- ]?back)?s?|do not (?:phone|call|ring) me|don['’]t (?:phone|call|ring) me)|(?:请|先)?(?:不要|不必|不用|别)(?:再|给我|让人|让别人|安排人|安排人员|让客服|让工作人员)*(?:打电话|回电|来电|致电)",
    'no_stock':r"(?:please )?(?:don['’]t|do not) (?:reserve|hold|(?:set|put) (?:aside|(?:anything|it|them|one|any|this|that) aside))|(?:i|we) (?:do not|don['’]t) (?:need|want) (?:one|it|any|this|anything) (?:held|reserved|put aside|set aside)|(?:先|请)?(?:不要|不用|别)(?:先|给我|帮我|替我)*(?:留货|预留|留(?:了|。|，|$))"
}
ALREADY={k:re.compile(p,re.I) for k,p in {
    'email_only':r"\b(?:only|just|prefer).{0,25}\be-?mail\b|\be-?mail\b.{0,20}\bonly\b|只.{0,6}邮件",
    'information':r"\b(?:(?:only|just) (?:asking|checking|looking|providing|sharing|information)|(?:information|advice|details) only|nothing (?:was|has been)|no (?:action|request|arrangements)|haven['’]t (?:submitted|requested|started))\b|只(?:是|要|想|做|需)?(?:了解|咨询|问|查)|暂不办理|未提交|没有提交",
    'defer_purchase':r"(?:未|暂不|不|没)(?:给您|替您|考虑|打算|需要|用|想|再|另|安排|计划|现在|会|购买|单独|有|准备)*(?:购买|买|下单|订购)|\b(?:no|not|don.t|aren.t|without).{0,26}\b(?:buy\w*|order\w*|purchas\w*)\b",
    'defer_exchange':r"(?:未|不会|不|没有|别|暂不|先不)(?:再|给您|帮您|为您|擅自|直接|自行|现在|办理|安排|进行)*(?:换货|换码|更换|换)|(?:haven.t|not|won.t|no ).{0,30}(?:exchange|swap|replace)",
    'no_purchase':r'未(?:发货|下单|补寄)|不(?:用|需要|会|再|做|安排|代为).{0,6}(?:发货|下单|补寄|寄送|补发|寄出|操作)|nothing (?:was|is|has)|no .{0,16}(?:order|dispatch|shipment|delivery)|(?:not|n.t|never|without).{0,25}(?:dispatch|send|place|ship|order|deliver)',
    'no_replacement_lookup':r"(?:no |not |n.t |without |no need to ).{0,30}(?:replacement|alternative|exchange)|(?:不|未|不用).{0,10}(?:替代品|替换|换货)",
    'no_return':r'(?:不|没|未|无需|暂缓).{0,12}退(?!款)|nothing (?:was|is|has)|no .{0,6}return|(?:not|n.t|never).{0,24}(?:open|start|request|arrange|process|return)|return.{0,18}(?:not|n.t) (?:been |be )?(?:open|start|request|arrange|process)',
    'decline_exchange':r"不(?:办理|更换|需要|会|用|要求|想要|换)|未办理|未操作|不做处理|暂不|先不|不会.{0,8}换|不代办",
    'no_replacement':r"(?:neither|nothing|no |not |don.t |without |won.t ).{0,40}(?:replac|exchang|swap)|(?:无需|不必|不[用需会]|没有|未).{0,10}(?:替换|换新|更换|换货)",
    'channel':r"(?:only|just|keep|sticking|stay|respond|answer|reply|writing).{0,18}(?:here|in writing|this thread|email)|(?:reply|respond) in writing|written (?:response|reply)|文字|书面|在这里",
    'no_case':r"(?:不|未|没有|别|无需).{0,12}(?:开单|工单|立案|投诉单|登记|建单)|\b(?:nothing|no |not |[a-z]+n['’]t |without ).{0,34}(?:file|open|case|claim|ticket|log|submit)|(?:claim|case|ticket).{0,20}(?:not|n.t) (?:been |be )?(?:opened|filed|created)",
    'pause':r"\b(?:to decide|you decide|think (?:it |this )?over|take your time|hold off|while you decide)\b|不再处理|不提售后|不走售后|不登记|不会(?:做|作|进行|另行|任何|新的)*(?:申请|登记)|(?:haven.t|not|won.t|don.t|didn.t|no).{0,24}(?:file|arrang|start a case|open a case|initiat)|明白.{0,6}(?:先|只是)|暂不|都不办|不办|不做处理|不(?:提交|申请|登记)(?!不行)|不(?:要求|需要|用)(?:您|我们|我)?(?:处理|办理|申请|操作)|不操作|不会.{0,10}(?:操作|处理|申请|提交|办理)|未(?:提交|办理)|没有.{0,8}(?:申请|操作)|先不|先别办|先别处理|尚未|nothing|no (?:review|return|request|exchange|action|application)|not (?:start|set|submit|arrange|been)|won['’]t (?:start|set|arrange|apply|submit|open|make|process|change|take)|(?:order|it) (?:alone|as (?:it is|is)|unchanged)|information only|just (?:asking|information)|don.t want",
    'retain':r"keep|holding on|hang on|留着|留下|暂不",
    'no_pickup':r"(?:未|不|无需|无须|没有).{0,12}(?:取件|取货|揽收)|(?:nothing|no |not |n.t ).{0,28}(?:pickup|collection)",
    'no_call':r"(?:no |won.t |not |don.t |would rather not |without |rather not |prefer not |avoid ).{0,26}(?:phone|calls?|ring)|(?:不|没有|未|不用|无需|避免|拒绝).{0,12}(?:电话|回电|致电|来电)",
    'no_stock':r"reserve|reservation|held|hold|(?:set|put) .{0,20}aside|留货|预留|没有.{0,4}留"
}.items()}
CONFIRM_CHOICE={
 'email_only':('我明白，您只希望通过邮件沟通。','I understand you’d like a reply by email only.'),
 'information':('明白，您这次只想咨询。','I understand you’re just asking for information at this stage.'),
 'defer_exchange':('我明白，您希望先不办理更换。','I understand you want to wait before making an exchange.'),
 'defer_purchase':('明白，您暂时不打算另买。','I understand you’re not looking to buy anything else right now.'),
 'no_purchase':('明白，您不需要安排下单或寄送。','I understand you don’t want an order or delivery arranged.'),
 'no_replacement_lookup':('明白，您不需要查询替代品。','I understand there’s no need to look for a replacement.'),
 'no_return':('明白，您暂时不需要申请退货。','I understand you don’t want to start a return.'),
 'decline_exchange':('明白，您不需要更换。','I understand you don’t want an exchange.'),
 'no_replacement':('我明白，这些商品都不需要更换。','I understand you don’t need any replacements.'),
 'channel':('明白，您只需要文字回复。','I understand you’d like a written reply here only.'),
 'no_case':('我明白，您希望这次不开单。','I understand you don’t want a case opened.'),
 'pause':('您希望暂不办理，我明白。','I understand you’d like to hold off for now.'),
 'retain':('明白，您打算先留着。','I understand you’re keeping it for now.'),
 'no_pickup':('明白，您不需要安排取件。','I understand you don’t need a pickup arranged.'),
 'no_call':('明白，您不需要电话回复。','I understand you don’t want a phone call.'),
 'no_stock':('明白，您暂时不需要留货。','I understand you don’t want a reservation right now.')
}


TEMPORARY_KEEP=re.compile(
    r'^\s*(?:(?:这|那)(?:一)?(?:套|件|只|双|条|个|把|款|台|张)[\u4e00-\u9fff]{0,5})?(?:我|我们)(?:这边|自己|打算|想|就|还是)*(?:先|暂时|暂且|现在先)(?:留着|拿着|自己留着|保留)(?:吧|了|哈|就行)?\s*[，,；;。.!！ ]*$',re.I)
POLICY_PREAMBLE=re.compile(
    r'^\s*(?:我|我们|只是|只|就|还|另外|想|要|先|麻烦|请|再|只想)*(?:问|知道|了解|确认|查|看看).{0,14}(?:如果|要是|假如)',re.I)


def limits_in(text):
    # A future policy condition must not erase an independent, current choice.
    sides=re.split('[，,；;]',text,maxsplit=1)
    if TEMPORARY_KEEP.fullmatch(sides[0]) and (len(sides)==1 or (
            POLICY_PREAMBLE.search(sides[1]) and not re.search('但是|改主意|还是帮|直接办|除非|否则',sides[1]))):
        return ['retain']
    if re.search(r"\b(?:if|unless|except|instead|said|says|told|wrote)\b|如果|要是|改主意|除非|他(?:说|让)|她(?:说|让)|[“”]|\bbut (?:please |do |i want)",text,re.I):
        return []
    if DELIBERATE.fullmatch(text):
        return ['pause']
    found=['no_call'] if CALL_LIMIT.search(text) else []
    for k,pattern in CHOICE.items():
        if re.search(r'(?:^|[。！？；，,;.!?]\s*)\s*(?:先|也|还)?(?:'+pattern+r')(?=$|[。？！；，,.!?; ]|了|哈|呀|吧)',text,re.I):
            found.append(k)
    if 'email_only' in found and 'channel' in found:
        found.remove('channel')
    if 'information' in found and 'pause' in found:
        found.remove('pause')
    if 'channel' in found and re.search(
            r'\brather than (?:a |any )?(?:phone )?calls?\b|\b(?:not|without) (?:a |any )?(?:phone )?calls?\b',text,re.I):
        found.append('no_call')
    # A named action is narrower than a generic pause. A temporary choice
    # must not become a permanent refusal, or imply unrelated authorizations.
    if 'defer_exchange' in found and 'decline_exchange' in found:
        found.remove('decline_exchange')
    if ('no_return' in found or 'no_case' in found) and 'pause' in found:
        found.remove('pause')
    return list(dict.fromkeys(found))


def bound_limits(spans, turns, subject):
    """Keep a verbatim, current-turn record. Evidence of a limit can never authorize an action."""
    unique=[]
    for span in spans:
        title=span.get('source')=='subject'
        text=(subject or '') if title else turns[-1]
        if ((not title and span.get('turn')!=len(turns))
                or not 0<=span['start']<span['end']<=len(text)
                or text[span['start']:span['end']]!=span['quote']):
            raise ValueError('limit does not belong to this customer turn')
        if span not in unique:
            unique.append(span)
    return unique


def limit_record(trace):
    """Only use the recorded decision. Neither a question nor a control constitutes consent."""
    if trace.get('profile')!='relay-v4' or trace.get('suppressed'):
        return
    decision=trace.get('decision') or {}
    state=decision.get('v4') or {}
    entry={key:state.get(key) for key in ('turn','texts','limits')}
    saved=(decision.get('read_boundary') or {}).get('exchange')
    if saved:
        from src.application.relay_v4_contract import exchange_sources
        try:
            if saved==exchange_sources(decision,trace['service_facts'],trace['object']):
                entry['exchange']=saved
        except (TypeError,KeyError,AttributeError):
            pass
    if entry['limits'] or entry.get('exchange'):
        return entry


def review_scope(states,texts,*,subject=None,visible=None):
    """Check the ticket prefix before disclosing original words. Keep customer limits separate from the UI offered."""
    result=[]
    controls=[]
    for state in states:
        if not state:
            continue
        n=state['turn']
        if type(n)!=int or not 0<n<=len(texts):
            continue
        prefix=texts[:n]
        if visible is not None:
            seen='\n'.join(prefix)
            if visible!=seen and not visible.startswith(seen+'\n'):
                continue
        try:
            if state['texts']!=prefix:
                raise ValueError('different conversation')
            for span in bound_limits(state['limits'],prefix,subject):
                row=dict(turn=n,source='subject' if span.get('source')=='subject' else 'body',
                         start=span['start'],end=span['end'],quote=span['quote'])
                if row not in result:
                    result.append(row)
            if state.get('exchange'):
                controls.append(dict(turn=n,quote=prefix[-1],reads=state['exchange']))
        except (KeyError,TypeError,ValueError):
            result.append(dict(turn=n,unverified=True))
    return dict(turn_limits=result,exchange_context=controls)


def turn_limits(states,texts,*,subject=None,visible=None):
    return review_scope(states,texts,subject=subject,visible=visible)['turn_limits']


def action_limits(spans):
    return [dict(action=k,evidence=s) for s in spans for k in limits_in(s['quote'])]


def disposition(text):
    return next(iter(limits_in(text)),None)


SENSATION=re.compile(r'(?:很|太|特别|有点)?(?:磨[脚手]|扎[脚手]|硌[脚手]|挤脚|夹脚|顶脚|发痒|刺痒|疼痛|脚疼|脚痛|很紧|太紧|太松|硌得慌|勒脚)(?:了|得很)?|(?:rub(?:s|bing)?|pinch(?:es|ing)?|hurt(?:s|ing)?|itch(?:y|ing)?|tight)(?: my (?:feet|heels?|toes?))?',re.I)
PROPORTION=re.compile(r'百分(?:百|比例|含量)|百分之|100\s*[%％]|占(?:比|多|几)|[含成]量|多少成|成分比例|含.{0,5}多少|\b(?:ratio|how much|percentage|percent|proportion)\b',re.I)
MATERIAL_TYPE=re.compile(r'面料|全棉|纯|材料|材质|成分|什么布|混纺|材[料質]|\b(?:material|fabric|blend|pure|made of|composition|cotton|linen)\b',re.I)
NEW_COMPONENT=re.compile(r'内胆|内衬|外层|表层|外壳|拉链|口袋|杯盖|袖口|领口|鞋底|鞋面|lining|outer|inner|pocket|strap|lid|sleeve|sole|cover',re.I)
ACCEPTS=re.compile(r'(?:我|本人).{0,12}(?:接受|知道).{0,10}(?:瑕疵|缺陷|破损|裂|问题|这点|这个|情况)|事先知道|挑的时候就知道|没什么意见|'
                   r'\b(?:agreed to take|chose|accepted|picked|wanted|bought)\b.{0,55}\b(?:in (?:this|that) condition|as is|as it was|as they were|this way|that way|on purpose|deliberately|offcuts|knowing)\b|no quarrel with',re.I)


GRADE=re.compile(r'牌号|等级|钢号|型号代码|材质编号|\b(?:grade|alloy number|steel type|material code)\b',re.I)


def refines_composition(item,prop,quote,turn):
    if item.turn>=turn or prop!='material' or item.event.get('property')!='material':
        return False
    prior=item.evidence
    if GRADE.search(quote) and MATERIAL_TYPE.search(prior) and not GRADE.search(prior) and not NEW_COMPONENT.search(quote):
        return True
    if MATERIAL_DETAIL.search(prior) and SPECIFIC_FIBRE.search(quote) and not NEW_COMPONENT.search(quote):
        return not SPECIFIC_FIBRE.search(prior)
    return (PROPORTION.search(quote) and MATERIAL_TYPE.search(prior) and not PROPORTION.search(prior)
            and not NEW_COMPONENT.search(quote))


def acceptance(items,spans,turn,clause):
    # Do not ascribe one person's acceptance of an observation to a different complaint.
    if sum(x.role in ('observation','complaint') for x in items)!=1:
        return None
    def approved(text):
        if re.search(r"没(?:有)?接受|不接受|不能接受|无法接受|还没决定|尚未接受|"
                     r"\b(?:never|not|refused|didn.t|wouldn.t|can.t|cannot|no longer|haven.t)\b.{0,22}\baccept",text,re.I):
            return False
        if re.search(r'如果|除非|要是|也许|可能|[“”"]|\b(?:if|unless|provided|conditional|maybe)\b',text,re.I):
            return False
        return (ACCEPTS.search(text) or re.search(
            r"(?:^|[，,；; ]|但是|这点)(?:我|本人|我们)(?:可以|能|当时就|已经)?接受(?:了|的)?(?=$|[。！；，,; ])|"
            r"\b(?:i|we) (?:already |had |have )?accepted (?:this|that|it|the (?:defect|mark|blemish))\b(?! (?:if|only if|provided|on condition))|"
            r"(?:这点|这样|这处|这种情况|这个瑕疵)(?:我|我们)(?:可以|能|当时就)?接受",text,re.I))
    candidates=[s for s in spans.values() if s['turn']==turn and s['start']>=clause['end'] and approved(s['quote'])]
    return candidates[0] if len(candidates)==1 else None


EXTRA_PHOTO=re.compile(r'^(?:(?:如果|要是|如|若|为了|方便)[^，。！？]{0,20}[，,]\s*)?(?:请|您|也|还|可以|能否|麻烦|建议|最好|再|另外|一并)*(?:补|提供|拍|上传|发|附).{0,26}(?:照片|图片|图像|相片)|'
    r'^(?:(?:if|when)\b[^.!?]{1,60},\s*)?(?:please |you (?:can|could) |could you |can you |also )+(?:also )?(?:provide|add|send|take|include|attach|upload).{0,40}(?:photo|picture|image)',re.I)
REDIRECT=re.compile(r"^(?:(?:if|when)\b[^.!?]{1,64},\s*)?(?:please |you can |you could |you should )*(?:talk to|contact|check with|call|ask) (?:the |your )?(?:delivery company|courier|carrier|driver|shipping company)\b|"
    r"^(?:如果[^，。]{0,24}，)?(?:请|您|建议|可以|直接|自行)*(?:联系|致电|咨询|询问)(?:一下)?(?:快递|物流|配送|承运商|司机)",re.I)
WHICH_ONE=re.compile(r'^(?:(?:如果|若|方便|如)[^，。！？]{0,20}[，,]\s*)?(?:请|您|能|可以|麻烦|否|方便|再|先)*(?:说明|告诉|提供|告知|确认|说一下|说说|补充).{0,26}(?:哪一?款|哪一?件|哪一?个商品|什么型号|什么款式|的型号|订单(?:信息|编号|号|详情))|'
    r"^(?:if [^.!?]{1,30}, )?(?:can you|please|would you|could you) (?:tell|provide|confirm|specify|share).{0,28}(?:which (?:product|item|model|one)|model name|model number|order (?:number|reference|details))",re.I)


def unnecessary(sentence,previous,selected,route,order):
    if len(selected)!=1 or not previous:
        return False
    item=selected[0]
    state=route.get('v4') or {}
    if state.get('actions') or not state.get('texts'):
        return False
    original=state['texts'][-1]
    text=sentence.strip()
    if re.search(r'不(?:要|用|必|建议)|无需|切勿|不要|不用再|danger|unsafe|don.t|do not|no need|avoid|never|not necessary',text,re.I):
        return False
    if route.get('route') not in ('general','direct','confirm'):
        return False
    if (item.get('scope')=='listed_composition' and re.search(r'\b(?:label|tag)\b',original,re.I)
        and not re.search(r'\b(?:other|else|another|part|portion|component|pure|percent|entirely|lining|blend)\b',original,re.I)
        and re.search(r'\b(?:listing|description|record|product page)\b',' '.join(previous),re.I)
        and re.search(r'\b(?:another|other|different) (?:part|component|section)\b',text,re.I)
        and re.search(r'\bif you (?:need|want|wish|would like)\b.{0,90}\b(?:label|tag)\b',text,re.I)
        and not re.search(r'\d|\b(?:order|exchange|return|photo|review|size|separate|shipping|delivery|colour|wash|staff)\b',text,re.I)):
        return True
    if item.get('kind')=='complaint':
        # Do not assign another trip or product modification when the customer
        # asked for neither, particularly in place of a live in-chat option.
        if item.get('subject')=='product' and not re.search(
                r'改衣|修补|裁缝|到店|找谁|联系谁|\b(?:tailor|repair|visit|alterations?|where|who)\b',original,re.I):
            repair=re.search(r'建议.{0,15}(?:找裁缝|找师傅|送去修|送去改)|\b(?:could|can|try|consider|recommend|suggest|take|bring)\b.{0,58}\b(?:tailor|seamstress|repair shop|alterations service)\b',text,re.I)
            redirect=(route['route']=='confirm' and re.match(r'^(?:(?:麻烦|请|建议|可以|您|先|尝试)+)(?:联系|咨询|找).{0,12}(?:店铺|商家|门店|客服)',text))
            if (repair or redirect) and not re.search(
                    r'\d|退[换货款]|期限|断电|停用|风险|危险|远离|照片|故障重现|不要|发货|已[经提]|预约|承诺|'
                    r'\b(?:danger|unplug|safety|hazard|avoid|exchange|refund|return|guarantee|payment|photo|will|submitted)\b',text,re.I):
                return True
        if (item.get('subject')=='shipping' and not re.search(
            r'地址在哪|地址改|补地址|查单|改派|怎么查|联系谁|怎么改|\b(?:reroute|redirect|re.?deliver|change|where is|how to|how can)\b',original,re.I)
            and re.search(r'单号|收货地址|电话号码|手机号|\b(?:address|tracking (?:number|code)|phone number)\b',text,re.I)
            and re.search(r'告诉|提供|发给|发来|方便|能否|\b(?:provide|give|send|share|tell)\b',text,re.I)):
            return True
        if (item.get('subject')=='shipping' and (REDIRECT.search(text) or re.search('建议您联系(?:送货服务方|配送服务方|物流服务方|承运方|承运公司|承运商)',text))
            and not re.search(r'联系|电话|怎么查|哪里查|谁处理|\b(?:contact|phone|reach|who|how|where)\b',CALL_LIMIT.sub('',original),re.I)):
            return True
        if (item.get('subject')=='product' and item.get('field')=='none' and
            not re.search(r'断电|关闭|远离|避免|插头|停用|安全|风险|勿|切勿|safety|unplug|turn off|stop using',text,re.I)
            and re.match(r'^(?:为了[^，。]{1,18}，)?(?:方便的话|可以的话|如果方便|麻烦您)?[，, ]*(?:请|能否|可以|您)*(?:告诉|说明|描述|说说).{0,36}(?:位置|具体哪里|哪个地方|哪个部位|哪一处|哪儿|哪里出现)',text)
            and not re.search(r'怎么查|怎么确认|核实一下|怎么描述|哪里看',original)):
            return True
        if (item.get('subject')=='product' and item.get('field')=='none' and WHICH_ONE.search(text)
            and len((order or {}).get('line_items',[]))==1 and item.get('object')==order['line_items'][0]['name']
            and not re.search(r'吊牌|标签|包装|序列号|所收到|实际收到|label|packaging|serial|actually received|tags?',text,re.I)
            and not re.search(r'发错|错款|不符|不一致|收到的不是|实际收到|wrong (?:product|item|model)|instead|mismatch',original,re.I)):
            return True
    if item.get('field')=='evidence' and item.get('hint') and route.get('route')!='confirm':
        # Only remove a new solicitation AFTER a substantive explanation, never the hint itself.
        if not EXTRA_PHOTO.search(text) or not re.search('照片|图片|标签|photo|picture|label',' '.join(previous),re.I):
            return False
        if re.search(r'还要|还需要|别的|其他|还用|另外|what else|additional|what other|other (?:photos|images)',original,re.I):
            return False
        held=re.search(r'(?:有|存|留|拍|拿着).{0,13}(?:照片|图片|相片|张)|\b(?:have|kept|took|taken|got|saved)\b.{0,32}\b(?:photo|picture|image)',original,re.I)
        return bool(held and re.search('参考|可以|有用|有帮助|足够|useful|help|guidance|sufficient',' '.join(previous),re.I))
    return False


def title_restriction(subject,body,actions,order_id=None):
    """Only literal opt-outs from a title, never a customer authorization or change of state."""
    if (not subject or actions or re.search(
            r'转发|回复[:：]|改主意|改成|还是请|请(?:现在|直接)?(?:帮我)?(?:登记|发起|提交)|[“”"]|'
            r'\b(?:fw|fwd|re):|\b(?:instead|actually|now please|changed my mind|go ahead)\b',subject+' '+body,re.I)):
        return
    for part in re.finditer(r'[^,，；;。.!?！？:：]+',subject):
        text=part[0].strip()
        # Only the order actually bound to this conversation can be routing
        # metadata. Retain the original subject offsets for every preference.
        if order_id and text.startswith(order_id+' '):
            text=text[len(order_id):].lstrip()
        if (re.fullmatch(CHOICE['no_purchase'],text,re.I) and not re.search(
                r'还是|改成|需要补发|请.{0,6}(?:补发|重发|寄送|下单)|\b(?:instead|changed my mind|please (?:send|order|ship))\b',body,re.I)):
            start=part.start()+part[0].index(text)
            return dict(source='subject',quote=text,start=start,end=start+len(text))
        if re.fullmatch(EMAIL_ONLY,text,re.I) and not re.search(
                r'改为|改用|也可以|请打|给我打|\b(?:phone me|call me|text me|either|instead|also contact)\b',body,re.I):
            start=part.start()+part[0].index(text)
            return dict(source='subject',quote=text,start=start,end=start+len(text))
        if re.fullmatch(r'(?:请|先|现在|目前|暂时|这次)*(?:别|不|不要|不用|无需|不必)(?:代我|为我|帮我|替我)?(?:登记|开单|建单|开工单|立案|提交申请)|'
                        r'(?:please )?(?:do not|don[’\x27]t|no need to) (?:register|open|file|submit) (?:anything|an? (?:ticket|case|claim|request))',text,re.I):
            start=part.start()+part[0].index(text)
            return dict(source='subject',quote=text,start=start,end=start+len(text))


def explicit_acceptance(d,clause,items,spans):
    """Preserve an adverse experience when its owner explicitly disclaims a complaint."""
    if (d.prior or d.change!='none' or d.role!='complaint' or d.subject!='product'
            or d.tone!='neutral' or d.feeling or d.read not in ('contents','none','spec')):
        return
    proof=acceptance(items,spans,clause['turn'],clause)
    if not proof or not (0<=proof['start']-clause['end']<=2):
        return
    rest=' '.join(s['quote'] for s in spans.values() if s['turn']==clause['turn'] and s['start']>=clause['start'])
    if re.search(r'[“”"]|不是不|仍要|还要投诉|但是|可是|并不|没接受|朋友|他说|她说|'
                 r'\b(?:but|however|yet|he|she|they|friend|still want|i do object)\b',rest,re.I):
        return
    if re.search(r'不是(?:要|来)?投诉|不(?:想|打算)?投诉|没有意见|没意见|'
                 r"\b(?:no complaint|not (?:a complaint|complaining)|not making a complaint)\b",proof['quote'],re.I):
        return proof
