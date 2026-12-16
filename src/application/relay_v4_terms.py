"""Localize verified policy fields and reconcile them with the final whole message."""
import re
from src.application.relay_v4_context import ELIGIBILITY, include_basis
from src.application import relay_v4_operations as operations


WINDOW=operations.TIME
OTHER_TERMS=re.compile(r'邮费|运费|寄到|支付|发票|包装|盒子|吊牌|地址|费用|原价|几件|到账|收到货|审核耗时|过了|过期|逾期|寄出后|寄回后|\b(?:box|tag|postage|cost|pay|charge|address|receipt|packaging|process|processing|delivery time|receive|extension|extend|passed|elapsed|overdue)\b',re.I)
CONFLICT=re.compile(r"\b(?:time limit|window|deadline|number of days|period) (?:(?:isn['’]t|is not|isn['’]t currently|is currently not) (?:available|listed|shown|provided)|is (?:unknown|unavailable|unclear))\b(?! to apply)|" + r'(?:未列|未知|没有|未查到|不清楚|不确定|无法确认|无法核实|没(?:有)?查到).{0,12}(?:时间|期限|天数|几天|时限)|(?:期限|时限|几天|天数).{0,14}(?:无法确认|没有|未列|不清楚|未知)|\b(?:unsure|no|not|cannot|can[’\x27]t|don[’\x27]t)[^.!?\n]{0,36}(?:how long|number of days|time limit|deadline|window)\b',re.I)
EXTRAS=re.compile(r'^\s*(?:(?:至于|另外|关于)?(?:具体的?)?(?:退货|换货|退换货|退回|换码)?(?:的)?(?:邮费|运费|方式|地址|快递|手续|流程)|(?:The |Any )?(?:exact |specific )?(?:return |exchange )?(?:method|shipping|postage|procedure|address|extension))',re.I)
MATERIAL={
    '相关部位或尺码标签的照片':'a photo of the affected area or the size label',
    '商品问题及包装的照片':'photos of the issue with the item and its packaging',
    '问题部位的照片':'a photo of the affected area',
    '问题部位或型号标签的照片':'a photo of the affected area or the model label'
}


def alternative_window(task,link,records,turn):
    """Reuse a temporal qualifier, never the old answer, amount or authorization."""
    prop=task.get('field')
    if (turn<=1 or prop not in ('return','exchange') or not link.get('line_id')
        or not re.search(r'\b(?:what about|how about|instead|if (?:i|we) wanted|and if)\b|那.{0,10}呢|如果.{0,8}呢',task['words'],re.I)
        or OTHER_TERMS.search(task['words']) or operations.SECONDARY.search(task['words'])):
        return
    other='exchange' if prop=='return' else 'return'
    evidence=[s for r in records if r.kind=='inquiry' and r.state=='historical'
              and r.event.get('line_id')==link['line_id'] and r.event.get('property')==other
              for s in r.event['mentions'] if s['turn']==turn-1 and WINDOW.search(s['quote'])]
    if evidence:
        task['window_context']=evidence[-1]


def membership_only(quote,name,items):
    """Verify the two endpoints of an inclusion question before using a positive answer."""
    quote=re.split(r'[，,]',quote)[-1].strip()
    for part in items:
        if part not in quote:
            continue
        match=re.fullmatch(re.escape(part)+r'(?:是)?(?:跟|和|与|随)(.{2,12}?)(?:一同|一起|一并)?(?:附带|随附|送|给|配|带)(?:的)?(?:吗|么|吧|对吗)?[？?。]*',quote)
        if match and match[1] in name:
            return True
    return False


def bind(task,line,rule,fields):
    """Represent the distinction between a known application window and a review decision."""
    if task['kind']!='inquiry':
        return
    prop=task['field']
    text=' '.join([task['words'],task.get('original',''),*task.get('qualifiers',())])
    if prop in ('exchange','return') and (task.get('window_context') or WINDOW.search(text) or ELIGIBILITY.search(text)) and not OTHER_TERMS.search(text):
        policy=next((x for x in fields if x.get('tool')=='check_policy' and x.get('policy_action')==prop
                    and x['value']=='within_window'),None)
        if policy and rule and rule.get(prop+'_days') and policy['policy_id']==rule['id']:
            task['window']=dict(days=policy.get('policy_days',rule[prop+'_days']),action=prop,decision='requires review',
                                statement=policy['text'],statement_en=policy['text_en'],basis=policy.get('window_basis'))
    # Optionality is tied to one operation. Removing a part says nothing about
    # whether the customer has to hand wash it.
    if prop=='care' and any(re.search(r'可(?:以)?(?:单独|分开)(?:洗|清洗|洗涤)',f.get('text',''))
                           for f in fields) and re.search(r'单独|分开|separat|on (?:its|their) own|by (?:itself|themselves)',text,re.I):
        if re.search(r'需要|必须|一定|非得|must|have to|need (?:a|to)|required',task['words'],re.I):
            task['optional']='The care note permits this method. It does not say the method is required.'
    if prop=='care' and re.search(r'热水|hot water|hot wash',text,re.I):
        if any('冷水' in f.get('text','') and '热水' not in f['text'] for f in fields):
            task['unverified_heat']=True
    if (prop=='dimensions' or prop=='spec' and re.search(
            r'尺寸|测量|多长|多宽|多厚|直径|厚度|长宽|长度|高度|宽度|胸围|(?:[\d.一二两三四五六七八九十半]+)(?:厘|毫|分)?米|\b(?:length|width|height|diameter|dimensions?|measurements?|thick\w*)\b',text,re.I)) and any(f.get('tool')=='get_product' for f in fields) and not any(
            re.search(r'(?:长|宽|高)度|尺寸|直径|厚度|\d+[\s.]*\d*\s*(?:米|厘米|毫米|英寸|寸|m\b|cm|mm|inch)',f.get('text',''),re.I)
            for f in fields):
        task['measurement_scope']='No explicit length, width, height or diameter in the returned specifications.'
    # Capacity in device inches can be available while the requested lengths are not.
    if prop in ('dimensions','spec') and re.search(r'长和宽|长宽|宽和长|length and width|width and length',text,re.I):
        details=[f['text'] for f in fields if f.get('tool')=='get_product' and line and f.get('line_id')==line.get('line_id')]
        if len(details)==1 and not re.search(r'长|宽|直径|厚|尺寸|毫米|厘米|cm|mm|length|width',details[0],re.I):
            task['linear_dimensions']=dict(length='not listed',width='not listed',description=details[0])
    if prop=='price':
        for f in fields:
            if (f.get('tool')=='check_size_exchange_policy' and f.get('value')=='price_comparison'
                and f.get('variant')==task.get('target') and line and line['line_id']==f['line_id']
                and f.get('evidence_scope',{}).get('fields',{}).get('same_item_price') is False):
                amounts=f['evidence_scope']['fields']
                if (f.get('text') and f.get('text_en') and isinstance(amounts.get('ordered_price_cents'),int)
                        and isinstance(amounts.get('target_price_cents'),int)
                        and amounts['ordered_price_cents']!=amounts['target_price_cents']):
                    task['verified_comparison']={'zh':f['text'],'en':f['text_en']}
                task['exchange_limit']='A different item price rules out the even-exchange reservation option.'
    if prop=='evidence':
        if rule and rule.get('evidence_hint') and any(
                f.get('policy_id')==rule['id'] and f['field']=='evidence_hint' and f['lookup_state']=='FOUND' for f in fields):
            task['hint']=rule['evidence_hint']
            if task['hint'] in MATERIAL:
                task['alternatives']=MATERIAL[task['hint']].split(' or ')
    if prop=='contents' and line:
        # Catalog siblings share a package. One is not necessarily stored inside the other.
        for f in fields:
            if f.get('tool')!='get_product' or f.get('line_id')!=line.get('line_id'):
                continue
            found=re.fullmatch(r'(?:随附|含|内含|附带|配有|包括)([\u4e00-\u9fff]{1,10}(?:盒|袋|箱|包|套))'
                               r'(?:和|与|及|、)([\u4e00-\u9fff0-9]{2,18})[。.]?',f['text'])
            if found:
                task['listed_together']=list(found.groups())
                if re.search(r'在.{0,10}(?:里|内)|放在|装在|放进|放哪|装进|盒里|袋里|箱里|包装|分装|发货|收到|寄出|分开|'
                             r'\b(?:inside|packed|placed|shipped|arrived|delivered|separate|in (?:the|a|my) (?:case|box|bag))\b',text,re.I):
                    task['location']='The two accessories are listed separately. Their arrangement and actual delivery are unknown.'
                elif membership_only(task.get('original') or task['words'],line.get('name',''),found.groups()):
                    task['included']=dict(listing=f['text'],relation='both included with the product')
    if prop=='contents' and line and line.get('quantity') and re.search(
            r'\b(?:paid for|purchas\w*|bought|ordered|(?:my|the|this|that) order)\b|买的|买了|订单|下单|购入|付[款钱]',text,re.I):
        task['quantity_requested']=True


# A hint contains examples, never a decision to waive or require any of them.
# Only the evidence part can be substituted. A compound claim still has to
# pass the full guard and, if necessary, a new Writer pass.
MATERIAL_TERM=r'(?:[鞋纸原外内包餐]盒|[原外内]包装|包装(?:盒|箱)?|[纸原外]箱|吊牌|小票|发票|标签|照片|收据|凭证|配件)'
EN_DOC=r"(?:shoe ?box|box|carton|package|packaging|tag|receipt|label|photo|picture|originals?|invoice|wrapper)s?"
EXCEPTION=re.compile(
    MATERIAL_TERM+r'[^，。；！？]{0,14}(?:不影响|不要紧|没关系|无所谓|没有关系|无需提供|不需要|不用提供|不必提供|不用交|可以不交|不是必需)|'
    r'(?:无需|不必|不需要|不用|不要求|可以不|无需再)(?:补|另|额外|再|提供|出示|提交|带上|寄回|保留|拍摄|上传|拍|原来的|原装|寄|有|用|任何|其他)*'+MATERIAL_TERM+r'|'
    r"\b(?:no need to|do not need to|don['’]t need to|won['’]t (?:need|have to)|need not|needn['’]t) "
    r"(?:(?:send|supply|return|provide|include|keep|upload|show|have|use) )?(?:the |any |an? |your |original |other |outer |additional |more )*"+EN_DOC+r"\b|"
    r"\b"+EN_DOC+r" (?:is |are |isn['’]t |aren['’]t |will |won['’]t |doesn['’]t |does not |not |never )+(?:be |make a )?(?:necessary|required|matter|affect|needed|problem|difference)\b",re.I)
QUALIFIED=re.compile(r'不能确认|不确定|尚不|无法确认|未说明|是否|能否|可能|未提及|没有说明|'
                     r"\b(?:if|whether|may|might|cannot|can['’]t|unsure|unclear|does not say|doesn['’]t say)\b",re.I)


def unsupported_waiver(part):
    for sentence in re.split(r'[。！？.!?\n]',part):
        if EXCEPTION.search(sentence) and not QUALIFIED.search(sentence):
            return True
    return False


def guarantee_without_policy(text,tasks):
    return any(t.get('field')=='evidence' for t in tasks) and unsupported_waiver(text)


def apply_hint(task,body,zh):
    hint=task['hint']
    if not unsupported_waiver(body):
        return body
    if (FUTURE.search(body) or re.search(
        r'登记|申请|退款|预留|发货|赔偿|授权|换货|转交|补寄|已收|已提交|客服已|扣款|[0-9]|'
        r'\b(?:filed|submitted|refunded|received|shipped|forwarded|reserve|promised|charge|replacement|exchange|refund)\b',
        body,re.I)):
        return body
    if zh:
        return '核查时可参考'+hint+'。这些是材料提示，其他材料是否需要，请向客服核实。'
    if hint in MATERIAL:
        return ('For a review, the guidance suggests '+MATERIAL[hint]+
                '. Please ask staff to check whether any other evidence is needed.')
    return body


def unverified_location(task,body):
    if not task.get('listed_together'):
        return False
    container,part=task['listed_together']
    return bool(re.search(re.escape(container)+r'(?:里面?|内)(?:有|装有|配有|包含|放有|附有)?'+re.escape(part),body) or
        re.search(r'\b(?:inside|in) (?:a |the |your |its )?(?:charging |travel |carrying |protective )?(?:case|pouch|sleeve)\b',body,re.I)
        and not re.search(r"\b(?:whether|unknown|not specified|can['’]t tell|cannot tell)\b",body,re.I))


def acknowledge_acceptance(task,body,locale):
    # Match a single, attributable observation. Do not grant a waiver or
    # infer that the customer has withdrawn a complaint or settled a dispute.
    if not task.get('accepted') or task.get('kind')!='negative_experience' or not body.strip():
        return body
    if re.search(r'接受|知情|不介意|知道|了解过|没意见|不投诉|不追究|'
                 r'\b(?:accept\w*|aware|knew|chose|fine with|as is|knowingly|no (?:complaint|objection))\b',body,re.I):
        return body
    if locale=='zh' and re.search(r'(?:我|我们|本人)(?:能|可以|当时就|已经)?接受',task['accepted']):
        return body.rstrip('。')+'。我明白您能接受这一点。'
    if locale=='en' and re.search(r'\b(?:i|we) (?:already |had |have )?accepted\b',task['accepted'],re.I):
        return body.rstrip('.')+'. I understand you accepted that condition.'
    return body


def reconcile(task,body,locale,sole):
    window=task.get('window')
    zh=locale=='zh'
    if sole:
        body=acknowledge_acceptance(task,body,locale)
    if sole and zh and task.get('listed_together'):
        # A positive membership question is answered by the set listing.
        # Keep actual dispatch, position, condition or missing-item questions separate.
        if task.get('included') and re.search(r'(?:一起|同时|一并|随同|是否).{0,14}(?:交付|给|随附|配备|提供|附带|包含)',body) and re.search(
                r'(?:无法|不能|不确定|未(?:知|明确|提到|说明)|没有.{0,5}(?:信息|记录|说明))',body) and not re.search(
                r'实际|已发货|提交|处理|登记|授权|预留|承诺|联系您|上传|收到|照片|退款|换货|订单|编号|\d',body):
            body='是的，商品说明写明'+task['included']['listing']
        one,two=[re.escape(x) for x in task['listed_together']]
        body=re.sub(r'(?:随附|配备|附带|配有|包含|内含|含)(?:的)?'+one+r'(?:里面?|内)(?:有|装有|配有|包含|放有|附有)?'+two,
                    '随附'+one+'和'+two,body)
    if (sole and task.get('field')=='stock' and task.get('state')=='UNKNOWN'
        and re.fullmatch('[A-Za-z0-9-]{1,12}',task.get('target',''))
        and not FUTURE.search(body) and not re.search(r'预留|扣款|登记|发货|reserv|register|dispatch|charg',body,re.I)
        and (re.search(r'网页|页面|app\b|website|(?:product|stock) page',body,re.I)
             or not re.search(r'店员|客服|工作人员|staff|agent|shop|support',body,re.I))):
        size=task['target']
        online=bool(re.search('网上|线上|网店|online',task.get('original') or task['words'],re.I))
        scope=('线上' if online else '') if zh else ('online ' if online else '')
        return (f'暂时无法确认 {size} 的{scope}库存。您可请客服按这款商品的 {size} 码核对{scope}余量。' if zh else
                f'I can’t confirm {scope}stock in {size}. You can ask staff to check the current {scope}availability of this item in {size}.')
    if sole and task.get('verified_comparison') and re.search(
            r"\b(?:can['’]t|cannot|unable to|isn['’]t|not|no|don['’]t)\b.{0,55}"
            r"\b(?:price|cost|shown|listed|pay|tell|information|provided)\b|"
            r"(?:没有|无法|未).{0,18}(?:标明|显示|查到|提供|确认).{0,12}(?:价|贵|费|钱)",body,re.I):
        if not re.search(r'办理|留货|登记|退款|提交|预留|发货|其他|邮费|运费|'
                         r'\b(?:reservation|reserve|hold|submitted|application|postage|shipping|delivery|refund)\b',body,re.I):
            body=task['verified_comparison'][locale]
    if sole and zh and task.get('linear_dimensions'):
        body=re.sub(r'^(?:目前|现在|暂时)?(?:没有|查不到|没查到|找不到|无法查到)'
                    r'([^，,。！？\d]{0,20}(?:长和宽|长宽|宽和长)(?:的)?(?:具体)?(?:数据|信息|尺寸|数值))'
                    r'(?=[。；，,])',r'商品说明中未标出\1',body)
        body=re.sub(r'((?:长和宽|长宽|宽和长)(?:的)?(?:具体)?(?:尺寸|数据|数值|信息)?)(?:目前|暂时|现在)?(?:没有|查不到|无)记录',
                    r'\1在商品说明中未列出',body)
    if (sole and task.get('measurement_scope') and task.get('field') in ('spec','dimensions') and task.get('state')=='RECORD_READ' and zh
            and re.search(r'长|宽|高|尺寸|直径|厚度',task.get('words',''))):
        body=re.sub(r'((?:长|宽|高)度|尺寸|直径|厚度)(?:目前|暂时|现在)?没有记录',r'\1在商品说明中未标出',body)
    if task.get('exchange_limit') and sole and not re.search(
            r'(?:不适用|不能|没法|无法|不符合|不支持|不可).{0,18}(?:同价|等价|预留)|'
            r'(?:同价|等价).{0,12}(?:不适用|不能|无法|不符合|不可)|'
            r'\b(?:even|same.price|equal.price)[ -](?:exchange|swap|reservation)\b',body,re.I):
        body+=('因此不能按同价换码规则预留。' if zh else ' This rules out a reservation under the even-exchange policy.')
    if window and sole:
        found=re.search(r'(?<!\d)'+re.escape(str(window['days']))+r'[\s-]*(?:天|days?)',body,re.I)
        other='exchange' if window['action']=='return' else 'return'
        wrong=operations.ACTIONS[other].search(body) and not operations.ACTIONS[window['action']].search(body)
        if (not found or wrong or CONFLICT.search(body) or EXTRAS.search(body)):
            body=window['statement' if zh else 'statement_en']
        if not zh:
            # Confirmation of an outcome requires inspection. State that dependency
            # without claiming the inspection is scheduled or anyone will contact them.
            body=re.sub(r'\bwhether (?:the |your )?(return|exchange) is approved will be confirmed '
                        r'after (?:the |your )?item is checked\b',r'\1 approval depends on an item check',body,flags=re.I)
        body=include_basis(window,body,zh)
        body=operations.delay_warning(window,body,zh)
    if task.get('optional') and sole:
        if zh and re.search(r'可以|可单独|可拆',body):
            body=re.sub(r'^(?:是的|需要|必须的)[，, ]+', '',body)
            if not re.search('不要求|不强制|非必须|并未要求|没有要求|并非必须|未规定',body):
                body+='资料没有要求必须这样做。'
        if not zh and re.search(r'\b(?:can|may|optional)\b',body,re.I):
            body=re.sub(r'^yes[,， ]+([a-z])',lambda m:m[1].upper(),body,flags=re.I)
            if not re.search(r"not (?:required|compulsory|mandatory)|optional|(?:doesn.t|don.t|does not|do not).{0,30}(?:requir|must|mandatory)|not a requirement",body,re.I):
                body+=' The care notes don’t make this a requirement.'
    if sole and task.get('unverified_heat') and not re.search(r'没有|未(?:说|提|列|标|写)|不确定|不清楚|无法|doesn.t|don.t|cannot|can.t|not (?:shown|listed|specified)',body,re.I):
        body+=('现有说明没有写明能否用热水。' if zh else ' The care notes don’t say whether hot water is suitable.')
    hint=task.get('hint')
    if hint:
        if sole and unsupported_waiver(body):
            return apply_hint(task,body,zh)
        if sole and zh:
            body=re.sub(r'((?:核查|审核|查验)(?:时|材料|通常|一般)?(?:提示|建议|要求)?)(?:必须提供|需要提供|需要)(?=.{0,24}(?:照片|相片|图片))',r'\1可参考',body)
            body=body.replace('提示可参考','可参考')
        if len(task.get('alternatives',[]))==2:
            body=re.sub(r'((?:问题|相关|受损|故障|受影响的?)部位)(?:和|以及|、|及|与)(?=(?:型号|尺码)标签)',r'\1或',body)
            body=re.sub(r'\b((?:the )?(?:problem|affected|damaged) (?:area|part|section)) and (?=(?:of )?(?:the )?(?:model|size) label)',r'\1 or ',body,flags=re.I)
        if sole and not zh and hint in MATERIAL and re.search(r'\b(?:photos?|pictures?|images?)\b',body,re.I):
            if not re.search(r'\b(?:guid\w*|example\w*|suggest\w*|recommend\w*|usual\w*|typically|help\w*|might|may|could|sufficien\w*|enough|check\w*|assess\w*|outcome is separate)\b',body,re.I):
                body+=' Staff still need to assess whether that evidence is sufficient.'
        if sole and zh and re.search(r'照片|图片|相片',body) and not re.search(
                r'参考|建议|可以|核实|是否|通常|一般|例如|还需|仍需|齐全|充分|足够|可能|有助',body):
            body+='这些材料仅供参考，是否足够还需核实。'
        if zh and not re.search(r'相片|照片|图片|拍照|拍下|图像',body):
            return '通常核查时可参考'+hint+'，是否足够仍需核实。'+body
        if not zh and hint in MATERIAL and not re.search(r'\b(?:photos?|pictures?|images?)\b',body,re.I):
            return 'For a review, the usual guidance is '+MATERIAL[hint]+'. '+body
    return body


def cleanup(sentence,selected,tasks,locale):
    """Remove a separable promise to make a note. Keep actionable commitments subject to the guard."""
    if not selected:
        return sentence
    body=sentence
    if all(t.get('kind')=='negative_experience' and t.get('accepted') for t in selected):
        if re.fullmatch(r"(?:i|we)(?: have|['’]ve)? (?:noted|recorded|logged) (?:this|that|your|the) feedback "
                        r"(?:in|for|as|with|on) (?:our |the )?(?:product |quality |internal )*(?:notes?|feedback|records?)[.!]?",
                        body.strip(),re.I):
            # This path stores an observation. It has no onward reporting channel.
            return ''
    if all(t.get('kind')=='praise' for t in selected):
        # Only remove a self-contained pledge after a complete thank-you clause. Escalate
        # every other affirmative action through the normal full-message review.
        thanks=separate_thanks(body)
        if thanks:
            body=thanks
    if locale=='en' and len(selected)==1 and selected[0].get('field') in ('contents','care','spec','material'):
        body=re.sub(r'(?i)\b(?:you (?:can|could|may) )?check (?:the |your )?(?:care |operating |cleaning )?(?:guide|instructions|manual) (?:that came with|included with|supplied with) (?:the |your )?[\w-]+(?: [\w-]+){0,2}?,? or (?=ask (?:the |a )?(?:shop |store |support )?(?:staff|team|agent|retailer|seller)\b)',
                    'please ',body)
    if locale=='zh':
        if len(selected)==1 and selected[0].get('field')=='ordered' and selected[0].get('state')=='FOUND':
            subject=selected[0].get('object')
            if (subject and len({i.get('object') for i in tasks if i.get('subject')=='product'})>1 and
                    not re.search(r'[\s。！？,，]',subject) and len(subject)<=22 and subject not in body):
                body=re.sub(r'^((?:您|你)(?:当初|当时|原来)?(?:选|买|订)(?:购)?的)(?=是)',lambda m:m[1]+subject,body)
        if len(selected)==1 and selected[0].get('field')=='ordered' and selected[0].get('state')=='FOUND':
            # An order can establish the marked code but contains no translation table.
            body=re.sub(r'((?<![A-Z0-9])(?:X{0,4}[SL]|M)\s*码?)[，,]\s*(?:也就是|即|也叫|相当于)(?:中|加*大|加*小)号(?=[。！ ]|$)',r'\1',body)
        if re.fullmatch(r'(?:那|所以|明白[，,])?您(?:先|暂时)(?:别|不要|不用)(?:办|办理|申请|操作)[，,](?:等|在)?(?:之后|以后|有|您|需要|想好|决定|的时候|时|再|来|问|处理|办理|找我|也|就|即|可|行|了|好|以|都|不迟|随时|即可|可以|。)+',body):
            body='明白，这次暂不办理。'
        body=re.sub(r'，(?:您(?:的)?(?:这番话|的?意见|的?建议|的?反馈|的?表扬))?(?:我们|我)(?:都会|会|将)(?:认真|如实|好好)?(?:记下|记下来|记在心里|记录下来)(?:的)?[。！]$', '。',body)
        # Do not leave the customer as the grammatical subject of our opt-out.
        body=re.sub(r'((?:您|你)(?:已|也|刚才)?(?:说明|说过|提到|表示)[^。！？]{1,40}[，,])(?:也)?不会(?=(?:再)?(?:给您|给你|向您|向你)?(?:致电|打电话|回电))',r'\1我这边不会',body)
        if any(t.get('change')=='withdrawn' for t in selected):
            body=re.sub(r'投诉已(?:按您(?:的)?(?:意思|要求))?撤回', '您已撤回这次投诉',body)
    if len(selected)==1 and selected[0].get('window') and len([t for t in tasks if t['kind']=='inquiry'])==1:
        if EXTRAS.search(body) and not OTHER_TERMS.search(selected[0].get('original','')):
            return ''
    return body


def scope_control(record,basis):
    """Localize exactly the option used to construct this control, before mixing other task evidence."""
    record['exchange_basis']=basis
    if record['value']!='exchange_confirmation_unavailable':
        return
    target=basis['target']
    if target==basis['ordered']:
        zh=f'订单中原本就是 {target} 码。请核对想换的尺码。'
        en=f'The original size was already {target}. Please check which other size you want. '
    elif basis['price_status']=='NOT_FOUND_IN_SCOPE':
        zh=f'这笔订单的同款换码记录未列出 {target} 码。可以请店员核实该尺码是否供应。'
        en=f'The exchange options on this order do not list size {target}. You can ask staff whether this size is offered. '
    elif basis['stock']==0:
        zh=f'原购买渠道 {target} 码目前无货。'
        en=f'Size {target} is out of stock in the original purchase channel. '
    elif basis['price_status']=='FOUND' and basis['difference_cents']:
        zh=f'{target} 码与原订单单价不同，不能按同价规则预留。'
        en=f'Size {target} differs in price and cannot be reserved as an even exchange. '
    elif basis['price_status']=='UNKNOWN':
        zh=f'无法确认 {target} 码的差价，可以请店员核对两件商品的单价。'
        en=f'The price difference for size {target} is unconfirmed. You can ask staff to compare the item prices. '
    else:
        return
    record.update(text=zh+'这里暂时无法提供换码确认入口，尚未提交或预留。',
                  text_en=en+'The exchange confirmation option is unavailable here. Nothing has been submitted or reserved.')


# Future external work is not supported by an indication of intent or general policy.
FUTURE=re.compile(
    r'(?:(?:我|我们|本店|店员|客服|工作人员|同事|这边)(?:也|都|一定|马上|稍后|随后|届时)?|届时|之后|届时也|时也|后也)'
    r'(?:会|将)(?!不)[^。？！；\n]{0,32}(?:转[达告交送发]|传达|安排|告知|联系|回电|上报|通知|反馈给|跟进|回复|处理|核查|办理|寄出|提交|一并看)|'
    r"\b(?:we|i|the team|our team|staff|they|someone)(?:['’]ll| will)\s+(?!(?:not|never)\b)(?:\w+\s+){0,4}"
    r"(?:pass|forward|share|submit|send|relay|arrange|notify|phone|call|contact|report|investigate|escalate|follow up|deal with)\b",re.I)


def separate_thanks(text):
    if not FUTURE.search(text):
        return None
    # A closing promise can have the topic before the subject. Preserve only a
    # complete expression of gratitude. The caller limits this edit to praise.
    closing=re.fullmatch(
        r'(?P<thanks>[^。！？；]{2,85})[，,](?:这份|您的|您对[^，。]{1,14}的|这次的)?'
        r'(?:谢意|感谢|好评|夸奖|赞美|认可|心意|表扬|肯定|赞许)(?:我|我们|这边)(?:也|一定|会尽快)?'
        r'(?:会|将)(?:如实|及时|亲自|帮您)?(?:转达|转交|转告|传达)(?:给[^，。！？；]{1,16})?[。！]?',text.strip())
    if closing:
        opening=closing['thanks']
        if re.match(r'^(?:非常|很|十分)?(?:感谢|谢谢|很高兴|高兴)',opening) and not FUTURE.search(opening):
            return re.sub(r'很高兴[他她](?=帮|为|替)','很高兴店员',opening)+'。'
        if re.search(r'帮您|为您|替您|协助|找回|解决',opening) and not FUTURE.search(opening):
            return '很高兴'+opening+'，谢谢您对这份帮助的肯定。'
    zh=re.fullmatch(r'((?:非常|很|十分)?(?:感谢|谢谢)[^，。！；]{2,50})，'
                    r'(?:我们|我|这边)(?:会|将)(?:把|将)?[^，。！？；]{0,15}(?:感谢|赞扬|好评|表扬|心意|夸奖|赞美|认可|肯定|赞赏|反馈)'
                    r'(?:如实|及时|亲自)?(?:转达|转交|转告|传达)(?:给)?[^，。！？；]{0,20}[。！]?',text.strip())
    if zh:
        return zh[1]+'。'
    en=re.fullmatch(r"((?:thanks|thank you)[^!.,;]+)(?:,? and |, )(?:we|i)(?:['’]ll| will) "
                    r"(?:pass (?:on )?|relay |share |forward )(?:that|your (?:praise|thanks|compliment|kind words))[^!.,;]{0,35}[.!]?",text.strip(),re.I)
    return (en[1]+'.') if en else None


HANDOFF_LABEL=re.compile(r'转人工|\bask staff\b',re.I)
DIMENSION=re.compile(r'\b(?:measurements?|dimensions?|length|width|waist|sleeves?|inseam|chest|cm|inches|tall|bust|fit|hips?)\b|厘米|尺寸|胸围|腰围|衣长|袖长|多长|多宽|身高|肩宽',re.I)
SIZING=re.compile(r'\bsize\b|哪[个种]码|[多少大]码|尺码|码数',re.I)


def redundant(sentence,previous,selected,state,facts):
    """Drop only optional follow-up on an already answered part of a later turn."""
    if not previous or state.get('actions') or state.get('turn',0)<2:
        return False
    if len(selected)!=1 or any(x.get('id') is None for x in selected):
        return False
    task=selected[0]
    if task.get('kind')=='complaint' and any(t.get('change')=='corrected' for t in state['tasks']):
        if HANDOFF_LABEL.search(sentence) and HANDOFF_LABEL.search(state.get('last_reply') or ''):
            return bool(re.match(r'^(?:如果|如需|我无法|目前无法|您可以|若|if |you can |to have )',sentence,re.I)
                        and not re.search(r'更正|说错|不是|店员|店铺|纠正|correct|original|instead',sentence,re.I))
    if task.get('field') not in ('ordered','spec') or sum(t['kind']=='inquiry' for t in state['tasks'])!=1:
        return False
    ask=task.get('words','')
    if not SIZING.search(ask) or DIMENSION.search(ask) or not DIMENSION.search(sentence):
        return False
    if not re.match(r"^(?:it |(?:the |our )?(?:record|order)|I (?:don|can)|this (?:record|order)|目前|具体|至于|记录)",sentence,re.I):
        return False
    size=next((facts[i]['ordered_variant'] for i in task.get('facts',[]) if facts[i].get('ordered_variant')),None)
    return bool(size and re.fullmatch(r'(?:[XSML]{1,4}|\d{2})',size)
        and re.search(r'(?<![A-Za-z0-9])'+re.escape(size)+r'(?![A-Za-z0-9])',' '.join(previous),re.I)
        and re.search(r"not (?:shown|available|listed)|can['’]t|cannot|doesn['’]t|unavailable|没有|未列出|无法确认",sentence,re.I))



EXTRA_ASK=re.compile(
    r"^(?:(?:如果|若|如|要是|方便)[^，,。]{0,18}[，,]\s*)?(?:(?:您|你|请|能|可否|方便|可以|再|先|简单|简要|简短|麻烦|否|也|能不能|进一步|具体|详细)*"
    r"(?:说说|说一下|说下|说明|描述|告知|补充|告诉|提供|分享|讲一下|确认一下|讲讲))|"
    r"^(?:(?:if|when|to help|to better understand)\b[^.!?]{1,75},\s*)?(?:could you|can you|would you|you can|you could|please|feel free to) "
    r"(?:please )?(?:briefly )?(?:tell|share|describe|send|explain|say|give|provide|let (?:me|us) know)\b",re.I)
PRIVATE_CONTEXT=re.compile(r'当时|场合|说了什么|内容|情况|经过|隐私|留言|谈话|具体|对话|沟通|发了什么|'
    r'\b(?:what|where|when|who|details|events|message|attachment|picture|screenshots?|conversation|happened|incident|email|response)\b',re.I)
MORE_DAMAGE=re.compile(r'\b(?:whether|if|when|where|how|which|what)\b|(?:是否|是不是|哪里|哪一|具体|怎么|什么|情况|经过|还是)',re.I)


def additional_details(text,selected):
    if not EXTRA_ASK.match(text.strip()):
        return False
    if all(t.get('subject') in ('support','shipping','store') for t in selected):
        return PRIVATE_CONTEXT.search(text)
    if all(t.get('subject')=='product' and t.get('object') and not t.get('update') for t in selected):
        return MORE_DAMAGE.search(text) and not re.search(
            r'选择|希望|想要|需要哪|哪个商品|哪一款|哪一件|安全|冒烟|触电|明火|险情|'
            r'\bprefer|which (?:one|item|product)|how (?:you|we) (?:want|would|can|should)|would like|safety|smoke|danger|shock',text,re.I)
    return False


REINSPECT=re.compile(
    r"^(?:(?:if|when|to help|to better understand)\b[^.!?]{1,65},\s*)?"
    r"(?:could you|can you|would you|you can|you could|please|feel free to) (?:please )?"
    r"(?:examine|check|look at|inspect|take a closer look at)\b.{1,55}\band "
    r"(?:tell|describe|let (?:us|me) know|report|explain|share)\b.{0,50}\b(?:what|where|whether|how)\b|"
    r"^(?:如果方便|方便的话)?[，, ]*(?:您|可以|请|再|能否|麻烦)*(?:看一下|检查|看看|查看).{1,23}(?:再|并|然后)(?:告诉|描述|说一下|说明|告知)",re.I)


def repeat_inspection(text,previous,tasks):
    """Remove an extra request to repeat a surface description after acknowledgement."""
    if len(tasks)!=1 or not previous or not REINSPECT.search(text.strip()):
        return False
    item=tasks[0]
    if (item.get('kind')!='complaint' or item.get('subject')!='product'
            or item.get('field')!='none' or item.get('change')!='none' or item.get('update')):
        return False
    source=item.get('original') or item.get('words','')
    from src.application.relay_v4_bindings import surface_incident
    if not surface_incident(source) or not re.search(r'sorry|understand|抱歉|遗憾|理解', ' '.join(previous),re.I):
        return False
    return not re.search(
        r'[?？\d]|危险|标签|序列号|安全|开关|断电|电源|远离|勿|不要|火|烫|伤|烟|漏|过敏|接触|请问|如何|照片|'
        r"\b(?:do not|don['’]t|never|avoid|please tell me|hazard|risk|label|packaging|photo|serial|fire|"
        r"burn|damage|skin|allerg\w*|contact|safe\w*|injur\w*|danger\w*|smoke|shock|electric\w*|power|plug|"
        r"unplug|switch|turn|hot|leak|stop|keep|submit|claim|order|review|return|exchange|refund)\b",source+' '+text,re.I)


DENIED_WINDOW=re.compile(
    r"\b(?:return|exchange|review|time) (?:review )?(?:windows?|periods?|deadlines?|limits?) "
    r"(?:(?:is|are) (?:currently )?not|isn['’]t|aren['’]t) (?:listed|stated|provided|shown|available|specified|given)\b|"
    r"(?:退货|换货)(?:的|申请|核查|常规)*(?:期|期限|时限|时间|天数).{0,8}(?:未注明|未提供|未知|没写|不清楚|没列出)",re.I)


PERIOD_RELATION=re.compile(
    r"\b(?:deadlines?|windows?|time limits?|periods?) (?:are |is |aren['’]t |isn['’]t )?(?:not )?(?:the )?(same|equal|identical|different|differ)\b|"
    r"(?:时限|期限|天数|时间)(?:都|是|并|并非|不|没|完全|并不)*(一样|相同|不同|一致|有区别)",re.I)


def unsupported_comparison(body,tasks,facts,reads,order=None):
    """The relation itself needs two distinct, co-scoped observations."""
    claims=[m for m in PERIOD_RELATION.finditer(body) if not re.search(
        r"\b(?:if|whether|cannot confirm|can['’]t confirm)\b[^.!?]*$|(?:是否|能否|不确定|不能确认)[^。！？]*$",
        body[:m.start()],re.I)]
    if not claims or not any(t.get('field') in operations.ACTIONS for t in tasks):
        return False
    from src.application.relay_v4_contract import period_proof
    proof=period_proof(tasks,facts,reads,order)
    if not proof:
        return True
    equal=len(set(proof['days'].values()))==1
    for match in claims:
        word=match[1] or match[2]
        affirmative=word.lower() not in ('different','differ','不同','有区别')
        if re.search(r"\bnot\b|n['’]t\b|不|没|并非",match[0][:-len(word)],re.I):
            affirmative=not affirmative
        if affirmative!=equal:
            return True
    return False


def compared_windows(pieces,tasks,facts,locale,edits):
    """A combined answer is permitted only when both policies support it for that exact item."""
    if len(tasks)!=2 or {t.get('field') for t in tasks}!={'return','exchange'}:
        return pieces
    anchors=set()
    for t in tasks:
        w=t.get('window')
        if not w or w.get('basis')!='delivery' or w.get('month_end') or t['state']!='FOUND':
            return pieces
        records=[facts[i] for i in t['facts'] if facts[i].get('policy_action')==w['action']
                 and facts[i].get('tool')=='check_policy' and facts[i].get('value')=='within_window']
        if len(records)!=1 or records[0].get('text')!=w['statement']:
            return pieces
        anchors.add(tuple(records[0].get(k) for k in ('order_id','line_id','policy_id')))
    if len(anchors)!=1 or None in next(iter(anchors)):
        return pieces
    pair=[t['id'] for t in tasks]
    owners=[(ids,p) for ids,p in pieces if set(pair)&set(ids)]
    if not owners:
        return pieces
    text=' '.join(part for _,part in owners)
    if not DENIED_WINDOW.search(text):
        return pieces
    # Correct only an isolated denial. Keep customer context, unknown fees, conditions,
    # the other response and the explicit pause. All output passes the whole guard.
    from src.application.relay_response_fidelity import sentences
    out=[]
    for ids,part in pieces:
        if not set(pair)&set(ids) or not DENIED_WINDOW.search(part):
            out.append((ids,part))
            continue
        retained=[]
        statements=[]
        for segment in sentences(part):
            labels=[t for t in tasks if operations.ACTIONS[t['field']].search(segment)]
            if (len(labels)!=1 or not DENIED_WINDOW.search(segment) or re.search(
                    r'\d|退款|费用|金额|运费|登记|提交|批准|保证|承诺|已办理|截止日期|'
                    r'\b(?:will|promised|submitted|filed|guaranteed|approved|paid|cost|date|postage|shipping|charge|extended|eligible)\b',segment,re.I)):
                retained.append(segment)
                continue
            t=labels[0]
            window=t['window']
            response=window['statement' if locale=='zh' else 'statement_en']
            if locale=='en':
                response=re.sub(r'\b(bags|shoes|trousers|earbuds|towels) is within its\b',r'\1 are within their',response,flags=re.I)
            edits.append(dict(reason='denied_verified_window',removed=segment,replacement=response,task=t['id']))
            statements.append(([t['id']],response))
        if retained:
            out.append((ids,('' if locale=='zh' else ' ').join(s.strip() for s in retained)))
        out.extend(statements)
    return out
