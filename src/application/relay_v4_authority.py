"""Limit first-person claims to the capabilities and actor of a specific turn."""
import re
from src.application.relay_v4_context import LOOKUP, SOLICIT


# A change to the customer's report is part of the timeline, not evidence that
# an agent filed a form, contacted anyone or changed an external complaint.
SPEECH_CONTENT=re.compile(r'(?:我|我们|本人的?)(?:说的|讲的|的)?(?:话|留言|录音|信息|个人资料|语音|聊天记录).{0,8}(?:给|让|发|转|播|念|读|放).{0,16}(?:听|看|他人|同事|别人|其他人)|'
                          r'\b(?:shared|played|read|repeated|forwarded|sent) (?:out )?(?:my (?:recording|message|words|details)|what i said)\b',re.I)
CALL_TRANSFER=re.compile(r'转接|转(?:了|给|移).{0,4}(?:通话|电话)|(?:通话|来电|电话)转给|'
                         r'\b(?:transferred|redirected|forwarded|routed) (?:me|my call|the call)\b',re.I)


def bind(task,link,texts):
    if task.get('kind')!='complaint' or task.get('field')!='none':
        return
    observation=link.get('reported_observation')
    if (observation and observation['turn']==len(texts) and task.get('subject')=='product'
            and observation['quote']==texts[-1][observation['start']:observation['end']]):
        task.update(words=observation['quote'],authority=dict(actor='customer',cause='unverified',
                    evidence=observation['quote'],external_action=False),
                    response='Acknowledge only the observed symptom. Do not validate or rule out explanations.')
    change=link.get('change_span') or {}
    if (task.get('change')=='withdrawn' and change.get('turn')==len(texts)
            and change.get('quote') and texts[-1][change['start']:change['end']]==change['quote']):
        task['authority']={'actor':'customer','change':'retracted report','evidence':change['quote'],
                           'external_action':False}
    elif task.get('subject') in ('support','store','shipping') and not task.get('correction'):
        task['authority']={'actor':'customer','evidence':'customer report only',
                           'incident_records':'inaccessible','agent_lookup':False,'external_action':False}
        task['response']='Acknowledge this report. No ability to check external records or other interactions. No request for details.'
        spoken=next((s for s in link.get('mentions',[]) if s['turn']==len(texts)
                     and s['quote'] in texts[-1] and SPEECH_CONTENT.search(s['quote'])),None)
        if task.get('subject')=='support' and spoken and not CALL_TRANSFER.search(spoken['quote']):
            task['authority'].update(reported_object='content of communication',evidence=spoken['quote'],
                                     call_routing='unknown')
            task['response']='Acknowledge the reported sharing of the content only. Do not infer a call transfer or a complaint filing. No external records.'


DEED=re.compile(
    r'(?:已|已经|现已|成功|我|我们|这边|为您|帮您|替您|给您)(?:经|帮您|为您|替您|给您|按您(?:的)?(?:要求|意思)|已经|成功|将|把|这边|您(?:的)?|对|此|这次|该|相关|投诉|反馈|申诉|问题|记录|了)*(?:撤[回销]|取消|关闭|销案)|'
    r'(?:投诉|反馈|申诉|记录|工单)(?:已|已经|现已|成功)(?:被|按您(?:的)?(?:要求|意思)|成功|为您|帮您)*(?:撤[销回]|关闭|取消|结案)|'
    r"\b(?:i|we)(?:['’]ve| have| had)? (?:now |already |successfully )?(?:withdrawn|withdrew|cancelled|canceled|closed|removed|retracted)\b|"
    r"\b(?:complaint|ticket|case|claim|report) (?:is now|has been|was) (?:successfully |now )?(?:withdrawn|closed|cancelled|canceled|removed)\b",re.I)
REPORT=re.compile(r'投诉|反映|反馈|申诉|意见|记录|complaint|report|concern|claim',re.I)
NEGATION=re.compile(r'(?:并未|尚未|没|没有|无法|不能|不可|不代表|不等于|没有办法|不确定|不会).{0,16}$|'
                    r"\b(?:cannot|can['’]t|unable to|not|never|whether|if)\b.{0,26}$",re.I)
UNRELATED=re.compile(r'预留|发货|订单|收据|退款|取消订单|退货|扣款|转交|发送|上报|通知|换货|审核|申请|开单|登记|'
                     r'\b(?:order|reservation|payment|refund|exchange|shipment|return|sent|told|filed|submitted|forwarded|contacted)\b|[0-9]',re.I)


# Advising a customer whom to ask confers no agency to contact that party.
# A customer-triggered handoff is a separate control, never a Writer capability.
DELEGATION=re.compile(
    r"\b(?:i|we)(?: can| could| will|['’]ll| have|['’]ve| would be happy to| am able to| are able to)"
    r" (?:also |certainly |already |personally )?(?:ask|asked|contact|contacted|reach out to|have|get|tell|told|notify|notified)"
    r" (?:the |a |our |my |your )?(?:shop |store |sales |support |service )?(?:staff|team|agent|colleague|shop|store|seller|manufacturer|manager)\b|"
    r"(?:我们?|这边)(?:这边)?(?:已(?:经)?|可以|能|会|将|来|愿意)(?:再|帮您|帮你|为您|替您|给您|直接|去)*"
    r"(?:联系|请|让|找|询问|通知|问|安排)(?:了|一下|下|相关|门店的?|店里的?|我们(?:的)?)*(?:店员|客服|工作人员|同事|门店|厂家|商家|店铺|专员)", re.I)



# Delivery, not the Writer, owns the transaction controls. A policy read cannot support
# affirmative directions through an order page, even when it establishes a deadline.
NAVIGATION=re.compile(
    r"(?:点击|点开|点选|点按|进入|勾选|按下|再选)[^。；]{0,25}(?:提交|退货|换货|申请|入口|售后|订单页)|"
    r"(?:打开|转到|选择|选中|找到)[^，。；]{0,18}(?:提交|售后|订单页|确认卡|核查入口|换货入口)|"
    r"(?:入口|按钮|选项)(?:就|位)?在.{0,20}(?:订单|页面|菜单|应用|网站)|"
    r"\b(?:click|tap|press|select|open|go to|navigate to|use)\b.{0,42}\b(?:submit|exchange form|return form|"
    r"order(?:s| details)? (?:screen|page|tab)|(?:exchange|return|submit|refund|reservation) (?:button|tab|menu|portal))\b",re.I)
DENY_NAVIGATION=re.compile(
    r"(?:不|没|无|别|避免|无需|请勿|不能|不要|不必|无法|不用|未能|不会|未)(?:直接|再|自行|替您|确认|核实|建议|去)*$|"
    r"\b(?:cannot|can't|can’t|don't|don’t|do not|not to|never|won't|won’t|no need to|unable to|avoid) (?:yet |currently )?$",re.I)


MATERIAL_UPLOAD=re.compile(r"^(?: (?:your |the |a |some )?(?:photos?|pictures?|images?|attachments?)\b|(?:商品|包装|相关|所需|您的|补充)*(?:照片|图片|附件))",re.I)


def unverified_navigation(body,route):
    for clause in re.split(r"[。！？!?\n.;；]",body):
        for match in NAVIGATION.finditer(clause):
            if DENY_NAVIGATION.search(clause[:match.start()]):
                continue
            # The evidence route accepts supporting material. It never submits the service application.
            if (route.get('route')=='evidence' and match[0].lower().endswith(('submit','提交'))
                    and MATERIAL_UPLOAD.match(clause[match.end():])
                    and not re.search(r'\b(?:order|tab|menu|page|portal|website|form)\b|订单|页面|表单|菜单|网站',match[0],re.I)):
                continue
            return True
    return False


def agent_action(sentence):
    for m in DEED.finditer(sentence):
        left=sentence[:m.start()]
        if re.search('(?:您|你|客户|顾客|买家)(?:本人|自己)?$',left) or NEGATION.search(left):
            continue
        if REPORT.search(sentence):
            return True
    return False


def missing_access(tasks):
    return bool(tasks) and all(t.get('authority',{}).get('agent_lookup') is False for t in tasks)


def lookup_promise(sentence):
    return bool(any(not NEGATION.search(sentence[:m.start()]) for m in LOOKUP.finditer(sentence)))


def restrict(sentence,tasks,locale,previous):
    # Only replace a complete, isolated assertion. Other claims get full review.
    if len(tasks)!=1 or UNRELATED.search(sentence):
        return sentence
    policy=tasks[0].get('authority') or {}
    if policy.get('change')=='retracted report' and agent_action(sentence):
        if (not re.search(r'[;；:：?？]|[，,].+[，,]|抱歉|sorry|apolog|实在|遗憾|核实|询问|更正|修改',sentence,re.I)
                and len(sentence)<=100):
            return ('明白，您已撤回这次投诉。' if locale=='zh' else
                    'I understand you’ve withdrawn your complaint.')
    if (missing_access(tasks) and lookup_promise(sentence) and SOLICIT.search(sentence)
            and previous and not re.search(r'抱歉|理解|遗憾|投诉|沟通|对话|sorry|understand|complaint|conversation',sentence,re.I)):
        return ''
    return sentence


def diagnosis(body,tasks):
    """No inspection evidence in this flow. Do not settle a disputed cause either way."""
    if not any((t.get('authority') or {}).get('cause')=='unverified' for t in tasks):
        return False
    for clause in re.split(r'[，,。.!?！？；;\n]',body):
        if re.search(r'无法|不能|尚不|不确定|难以|未必|还需|不足以|是否|您(?:认为|说|提到)|'
                     r"\b(?:cannot|can['’]t|unable|unknown|unclear|whether|you said)\b",clause,re.I):
            continue
        if re.search(r'(?:是|由|排除|归因于|怪).{1,24}(?:的问题|原因|引起|造成|导致|不当|有误|的错)|'
                     r'(?:肯定|一定|确定|确实|显然|明显)(?:并非|不是|是由)|'
                     r"\b(?:caused by|due to|to blame|(?:your|their|user|operator) (?:fault|error)|rule[d]? out)\b",clause,re.I):
            return True
    return False


def violation(body,tasks):
    if (any(t.get('authority',{}).get('call_routing')=='unknown' for t in tasks)
            and CALL_TRANSFER.search(body) and len(tasks)==1):
        return True
    if any((t.get('authority') or {}).get('change')=='retracted report' for t in tasks) and agent_action(body):
        return True
    return missing_access(tasks) and lookup_promise(body)



# A verified description of the customer's existing recording can be
# restated as possession. Never remove an imperative or an adjacent clause.
POSSESSION=re.compile(r'^(?:您|你)(?:提到|说|说过|反馈|表示|提及)(?P<proof>(?:手机里|手机上|手头|手上|相机里|自己)?(?:已经|已|还)?有'
    r'(?:一[段个份]|当时|之前|先前|刚才|刚|开箱|打开|拆开|拆箱|收到|收货|签收|破损|发现|问题|商品|时|就|的|了|现场|当天|那天|那会儿)*'
    r'拍(?:摄|下来|好|过|了)*的(?:开箱|拆箱|现场|故障)?视频)(?=[，。；,]|$)')
PAUSE_ONLY=re.compile(r'^\s*(?:也|我|我也|这边)?(?:已|已经)?(?:收到|知道|了解|明白)(?:了)?您(?:说|提到|要求|表示)(?:的)?'
                      r'(?:先|暂时)?(?:不要|别|不)登记[，,](?:我|我们|这边)(?:暂时|现在)?不(?:会)?登记[。!！ ]*$')


def reported_state(sentence,current,limits):
    proof=POSSESSION.match(sentence)
    if proof and proof['proof'] in current and not re.search(
            r'假如|如果|要是|是不是|他|她|没|并不|没有|是否|想要|希望|[“”"]',current.split(proof['proof'])[0].split('。')[-1]):
        return '您提到自己已有视频'+sentence[proof.end():]
    if PAUSE_ONLY.fullmatch(sentence) and any(re.fullmatch(
            r'\s*(?:请|我)?(?:先|暂时)?(?:不要|别|不)登记[。！! ]*',s['quote'])
            and s['quote'] in current for s in limits):
        return '您希望先不登记。'
    return sentence


# Customer testimony and an upload receipt are distinct sources. Keep each
# cited span for the exact task turn. Avoid inferring a holder from a request
# for material, from the existence of a policy or from a third-party report.
MEDIA={'video':r'视频|录像|\b(?:video|clip|recording)s?\b',
       'photo':r'照片|相片|图片|截图|拍了[张个]照|\b(?:photo|picture|image|screenshot)s?\b'}
HELD=re.compile(r'(?:^|[，,。；;]\s*)\s*(?:我(?:们)?(?:自己|手机里|手机上|相机里|这里|这边|手头|手上)?|手头|手上|手机里)'
                r'(?:现在|已经|只|还|就|是|也|仍|刚|一直|有|留着|存着)*(?:有|保留了?|存着|拍了|拍过|照了|照过|拍好|保存了|留着).{0,22}|'
                r"^\s*(?:i|we)(?: (?:still |already |also |only )?(?:have|kept|took|saved|recorded)|['’](?:ve|d) (?:got|kept|taken|saved))\b.{0,65}",re.I)
LOCAL_COPY=re.compile(r"\b(?:photos?|pictures?|images?|screenshots?|clips?|videos?|recordings?) (?:are|is) (?:all |still |only )*"
                      r"(?:on|in) (?:my|our) (?:phone|camera|tablet|computer|laptop|device)\b|"
                      r"(?:照片|相片|图片|视频|录像)(?:都|还|只|仍|仍然)*在(?:我(?:们)?(?:的)?)?(?:手机|相机|电脑|平板|相册)(?:上|里)",re.I)
POSSIBLE=re.compile(r'如果|假如|要是|除非|能不能|是否有|比如|可不可以|[“”"]|朋友|家人|他说|她说|(?:没|不)(?:有|在|拍|留|保存)|'
                    r"\b(?:no|not|never|if|whether|example|someone|might|could|would|can|should|say|said|hasn['’]t)\b",re.I)
UNSENT=re.compile(r'(?:(?:我|目前|现在|暂时|也|还)*(?:未|没|没有|尚未)(?:上传|提交|传过|传东西|发过来|发给(?:你们|您|店里|商家|平台|客服)|发送|(?:往|向|给)(?:这里|这边|平台|你们|店里)(?:上?传|发)))|'
                  r"\b(?:i|we) (?:have not|haven['’]t|did not|didn['’]t) (?:yet )?(?:upload|send|submit|share|sent|shared|uploaded|submitted)\b",re.I)
CLAIMED_SEND=re.compile(r'已[经传]*上?传|已发|发送了|附上|提交了|发给|传好了|'
                        r"\b(?:attached|uploaded|submitted|sent|shared|forwarded)\b",re.I)


CAPTURED=re.compile(r"^\s*(?:我|我们)(?:已|已经|刚|也|还|自己)*(?:拍|照)(?:了|好)(?:点|些|一张|几张|一组|几幅|一两张)?(?:照片|相片|图)(?:片)?(?=$|[。！])|^\s*(?:i|we)(?:['’]ve| have)? (?:already |just )?photographed\b",re.I)
COORDINATED_RESTRAINT=re.compile(
    r"\b(?:but|and|though) (?:still |yet )?(?:have not|haven['’]t|did not|didn['’]t) "
    r"(?:yet )?(?:upload|send|submit|share|sent|shared|uploaded|submitted)\b",re.I)


def local_claim(part,s):
    """A coordinated predicate may borrow the subject of a capture, not of
    an intervening clause. Preserve 'not sent' only with that same speaker.
    """
    if re.search(r'[“”"]|如果|假如|朋友|家人|她的|他的|\b(?:her|his|their|your|friend|if|whether)\b',s['quote'],re.I):
        return [],None
    capture=CAPTURED.search(part)
    subject=HELD.search(part) or LOCAL_COPY.search(part)
    joined=COORDINATED_RESTRAINT.search(part)
    unsent=UNSENT.search(part)
    if (capture or subject) and joined and not re.search(
            r'[,:;?]|\b(?:they|he|she|you|said|claims?|told|that|maybe|would|never|didn.t|deleted|lost)\b',part[:joined.start()],re.I):
        unsent=joined
    positive=part[:unsent.start()] if unsent else part
    if POSSIBLE.search(positive) or re.search(r'删除|删掉|丢失|\b(?:lost|deleted|erased|removed)\b',positive,re.I):
        return [],unsent
    if capture and not re.search(r'\b(?:but|before) (?:deleted|lost|erased)\b',part,re.I):
        return ['photo'],unsent
    if not subject or not re.search(r'我|本人|手上|手头|^手机里|\b(?:i|we|my|our)\b',positive,re.I):
        return [],unsent
    return [kind for kind,pattern in MEDIA.items() if re.search(pattern,subject[0],re.I)],unsent


def attach_materials(rows,spans,order,turn):
    candidates=[i.event for i in rows if i.kind=='inquiry' and i.state=='current'
                and i.event.get('property')=='evidence' and i.event['mentions'][-1]['turn']==turn]
    if not candidates:
        # An explicit custody report may accompany a review deadline without asking
        # for evidence rules. Never manufacture a second question or upload.
        candidates=[i.event for i in rows if i.kind=='inquiry' and i.state=='current'
                    and i.event.get('property') in ('return','exchange','procedure')
                    and i.event['mentions'][-1]['turn']==turn]
    if len(candidates)!=1 or len((order or {}).get('line_items',[]))!=1 or not candidates[0].get('line_id'):
        return
    local=[s for s in spans.values() if s['turn']==turn]
    held=[]
    unsent=[]
    for s in local:
        for part in re.split('[，,；;]',s['quote']):
            kinds,negative=local_claim(part,s)
            remainder=part if not negative else part[:negative.start()]+part[negative.end():]
            if CLAIMED_SEND.search(remainder):
                return
            if negative and not re.search(r'如果|假如|他|她|[“”]|\bif\b',part,re.I):
                unsent.append(s)
            held.extend((kind,s) for kind in kinds)
    if len(held)!=1:
        return
    kind,proof=held[0]
    item=candidates[0]
    report=dict(turn=turn,holder='customer',medium=kind,proof=proof,receipt='not established')
    if len(unsent)==1:
        report.update(upload='customer says not uploaded',non_upload=unsent[0])
    item.setdefault('customer_materials',[]).append(report)
    for ref in [proof,*unsent[:1]]:
        if ref not in item['mentions']:
            item['mentions'].insert(1,ref)


def report_for(link,texts):
    for record in reversed(link.get('customer_materials',[])):
        if record['turn']!=len(texts):
            continue
        for anchor in [record['proof'],record.get('non_upload')]:
            if anchor and (anchor not in link['mentions'] or anchor['turn']!=len(texts)
                    or texts[-1][anchor['start']:anchor['end']]!=anchor['quote']):
                raise ValueError('Unverified customer material')
        return record


def include_holder(text,tasks,locale):
    reports=[t['customer_material'] for t in tasks if t.get('customer_material')]
    if len(reports)!=1 or not text:
        return text
    info=reports[0]
    if info.get('receipt')=='not established' and info.get('non_upload'):
        if locale=='en' and not re.search(
                r"\b(?:upload\w*|submi\w*|sen[dt]|shar\w*|receiv\w*|not yet|nothing sent)\b",text,re.I):
            if not re.search(r"\byou(?:['’]ve| have| already| took|r)\b.{0,30}(?:photo|video|picture|image|clip)",text,re.I):
                label='video' if info['medium']=='video' else 'photos'
                return f'You said you have the {label} and haven’t uploaded {"it" if label=="video" else "them"} yet. '+text
            return text+' You mentioned you haven’t uploaded '+('the video' if info['medium']=='video' else 'the photos')+' yet.'
        if locale=='zh' and not (UNSENT.search(text.replace('我们','你们')) or re.search(r'上?传|提交|发送|收到|发来|提供',text)):
            if not re.search(r'您说|您提到|您有|手头|手上|您拍|已有|相册',text):
                return '您说自己已有'+('视频' if info['medium']=='video' else '照片')+'，还没上传。'+text
            return text+'您说目前还没上传。'
    return possession_only(text,tasks,locale)


def possession_only(text,tasks,locale):
    reports=[t['customer_material'] for t in tasks if 'customer_material' in t]
    if len(reports)!=1 or not text:
        return text
    data=reports[0]
    medium=data['medium']
    if data.get('receipt')!='not established':
        return text
    if locale=='zh':
        label='视频' if medium=='video' else '照片'
        if re.search(r'(?:您|你)(?:提到|说|表示|的).{0,8}'+label+r'[^，。！？]{0,6}(?:在|存放在)(?:您|你|自己)?(?:的)?(?:手机|平板|电脑|相机)(?:上|里)',text):
            return text
        if not re.search(r'(?:您|你).{0,16}(?:手机|手上|保留|存|拍了|已有|有|手头|留着).{0,16}'+label,text):
            combined=re.sub(r'((?:您|你)(?:提到|说|表示))(?=(?:目前|现在|还|暂时)*(?:没有|没|未|尚未)(?:上传|提交))',
                          lambda m:m[1]+'自己已有'+label+'，',text,count=1)
            if combined!=text:
                return combined
            if data.get('non_upload'):
                described=re.sub(r'((?:您|你)(?:提到|说|表示))'+label+r'(?=(?:还|暂时|目前)*(?:没|未|尚未)(?:上传|提交|发送))',
                                 lambda m:m[1]+'自己已有'+label+'，',text,count=1)
                if described!=text:
                    return described
            if not re.search(label+r'[^，。；！？]{0,10}(?:在(?:您|你)|手头|手上|已有|现有|拍好|已拍)',text):
                return '您提到自己已有'+label+'。'+text
    elif not re.search(r"\b(?:you(?:['’]ve| have| took| kept| mentioned| saved| already| said)|your|on hand|existing|already (?:taken|have))\b"
                       r".{0,45}(?:"+MEDIA[medium]+r")|(?:photo|picture|video|clip|image)s? (?:that )?you\b",text,re.I):
        label='video' if medium=='video' else 'photos' if re.search(r'\b(?:photos|pictures|images|screenshots)\b',data['proof']['quote'],re.I) else 'a photo'
        return f'You mentioned you already have {label if label!="video" else "a video"}. '+text
    return text



REVIEW_SUBJECT=re.compile(r'(?:核查|核实|查验|审核|审查|复核|检查).{0,14}(?:看|需要|参考|提供|准备)(?:些)?(?:哪[几一类些种]|什么|啥)|'
                          r'\bwhat (?:will|would|do|does|should|can) .{0,15}(?:look at|need|review|check)\b',re.I)
OTHER_PROCESS=re.compile(r'人[员工]|是否批准|进度|地址|时间|几天|多久|到哪|订单号|取件|邮费|运费|谁负责|条件|资格|'
                         r'\b(?:time|status|cost|postage|timeline|eligibility|who|when|where|collection)\b',re.I)


def review_evidence(d,clause,spans,turn):
    if (d.subject!='after_sales' or not REVIEW_SUBJECT.search(clause['quote'])
            or OTHER_PROCESS.search(clause['quote'])):
        return False
    return any(s['turn']==turn and s['end']<=clause['start']
               and any(re.search(pattern,s['quote'],re.I) for pattern in MEDIA.values())
               and (HELD.search(s['quote']) or LOCAL_COPY.search(s['quote']))
               and not re.search(r'他|她|朋友|[“”"]|如果|假如|\b(?:her|his|their|friend|if|whether)\b',s['quote'],re.I)
               for s in spans.values())


ADDED_INSPECTION=re.compile(r'(?:核对|检查|核查|查看|审查|检验|看|评估).{0,36}(?:污渍|损坏|问题|瑕疵|破损).{0,18}(?:大小|形态|深度|面积|污损程度|原因)|'
                           r'(?:一般|通常|会|必须|需要).{0,14}(?:核对|检查|核查|查看|看|检验).{0,42}(?:包装|纸箱|小票|外盒|发票)|'
                           r'\b(?:we|staff|they) (?:normally |usually |will |always )?(?:check|inspect|assess|require)\b.{0,52}\b(?:packaging|box|receipts?|depth|stain size)\b',re.I)


def invented_requirement(body,task):
    if task.get('field') not in ('procedure','evidence'):
        return False
    if not ADDED_INSPECTION.search(body) or '包装' in task.get('hint',''):
        return False
    return not re.search(r'是否需要|不能确认是否|有没有要求|能否|请向|ask (?:the |shop )?staff (?:if|whether)',body,re.I)


# The order line is authoritative for the purchased variant. Even a parcel
# link is not an inspection of the variant that actually went into the box.
DISPATCH_QUERY=re.compile(
    r'(?:发|寄|送)(?:出|过来|来|给我|给我们|走|到|货|过|去)*(?:了|的|什么|哪)|收到的|实际到手|'
    r'\b(?:sent|shipped|dispatched|delivered|received|did you (?:ship|send)|did I receive)\b',re.I)


def order_basis(order,record,mentions,turn,*,disputed=False):
    if record.get('tool')!='get_order' or not record.get('line_counts'):
        return record
    # A disputed line always has two sources, even when the question asks only
    # about the purchase and does not itself mention a delivery verb.
    texts=[s['quote'] for s in mentions if s['turn']==turn and (disputed or DISPATCH_QUERY.search(s['quote']))]
    if not texts:
        return record
    from src.application.relay_evidence import project
    return project(order,texts[0],record)


def bind_review(item,link,rows):
    """The policy supplies the material type. The customer's incident supplies its subject."""
    if item['field']!='evidence' or not item.get('hint') or not link.get('line_id'):
        return
    peers=[r for r in rows if r.kind=='complaint' and r.state=='current' and r.source=='product'
           and r.event['order']==link['order'] and r.event['line_id']==link['line_id']]
    if len(peers)==1 and peers[0].event.get('missing_component'):
        reported=peers[0].event
        link['review_of']=reported['task_id']
        item['reported_issue']=dict(quote=reported['mentions'][0]['quote'],source='customer',
            photo_subject='the visible area where the part should be, never the absent part itself')


def asserts_parcel(text,tasks):
    """A purchase supports comparison to reported markings, never confirmation of delivery."""
    if not any(t.get('parcel')=='NOT_QUERIED' for t in tasks):
        return False
    for clause in re.split(r'[;；。!?！？\n]|\.\s+|,\s+(?:so|therefore)\s+',text,flags=re.I):
        if re.search(r'您(?:提到|说|反映|描述)|无法|不能确认|不能核实|可能|'
                     r'\b(?:cannot|can[’\x27]t|unable|may|might|seems?|appears?|you (?:said|described|report\w*)|as reported)\b',clause,re.I):
            continue
        if re.search(r'\b(?:we|the (?:shop|store)) (?:sent|delivered|shipped|dispatched)\b|'
                     r'\b(?:you (?:received|got)|delivered|shipped|sent to you)\b.{0,30}\b(?:wrong|different|mismatch\w*|doesn[’\x27]t match|does not match)\b|'
                     r'\byou (?:received|got) (?:the |a |an )?(?:wrong|different)\b|'
                     r'(?:我们|店里|商家)(?:确实|已经|给您|给你)*(?:发错|寄错|错发|发了)|'
                     r'(?:您|你)(?:实际)?收到的.{0,10}(?:不符|不对|不一致|错了|不同)',clause,re.I):
            return True
    return False


def distinguish_shipment(sentence,tasks,facts,locale):
    if len(tasks)!=1 or tasks[0].get('field')!='ordered':
        return sentence
    records=[facts[n] for n in tasks[0].get('facts',[]) if n<len(facts) and facts[n].get('ordered_variant')]
    if len(records)!=1:
        return sentence
    record=records[0]
    if record.get('evidence_scope',{}).get('limits',{}).get('actual_parcel_contents')!='NOT_QUERIED':
        return sentence
    variant=record['ordered_variant']
    if not re.fullmatch(r'[A-Za-z0-9.-]{1,12}',variant):
        return sentence
    v=re.escape(variant)
    if locale=='zh' and re.fullmatch(
            rf'(?:之前|上次|我们|当时|这次|给您|给你)*(?:发|寄|送)(?:给您|给你|出|去|来)*(?:的|的是|的是一件)\s*{v}\s*(?:码|号)?[。！]?',sentence.strip(),re.I):
        return f'订单上的规格是 {variant}。实际寄出的规格无法从订单核实，您可以对照实物标签。'
    if locale=='en' and re.fullmatch(
            rf'we (?:sent|shipped)(?: you)? (?:a |an )?(?:size )?{v}[.!]?',sentence.strip(),re.I):
        return f'The order shows {variant}. It cannot confirm what was shipped. You can check the label on the item.'
    return sentence
