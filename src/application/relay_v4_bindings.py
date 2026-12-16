"""Scope product comparisons, reported symptoms and refusals to their own evidence."""
import re


SURFACE=re.compile(r'污[渍迹垢点斑损]|水垢|积垢|茶垢|残垢|油[渍污斑印迹]|脏[斑点]|色斑|(?:[黑白黄褐茶灰棕深浅]色?|油腻|擦不掉|洗不掉)(?:的)?(?:渍|渍痕|印子|印迹|痕迹|斑点|斑块|斑)|'
                   r'\b(?:dark|black|brown|white|grey|greasy|oily|dirty|grimy|sticky|discolou?red|yellow) (?:marks?|spots?|patches?|smears?|residue|streaks?)\b|\b(?:stains?|stained|smudges?|grime|discolou?ration|dirty)\b',re.I)
DENIED=re.compile(r'(?:没有|没发现|不见|未见|并非|并无|不是|无|防).{0,8}$|'
                  r"\b(?:free of|no|neither|without|not|never|isn.t|wasn.t|resistant to|won.t)\b.{0,18}$",re.I)


# A witnessed deposit is a surface condition whether it is described as an
# appearance, foreign material or tackiness. Shape and location alone cannot
# establish it. Retain the actual attesting span for a management drilldown.
DEPOSIT=re.compile(r'(?:黏|粘)(?:手|糊|乎|腻|答答|唧唧)|发[黏粘]|沾[满上着了](?:粉|泥|灰|油|胶|污|渍|霉)|'
                   r'(?:黑|绿|黄|灰|棕|褐|红|白|灰白|蓝)(?:色|色的)?(?:粉末|粉尘|粉状物|残留物|印(?!字|花|刷|标)|积垢)|'
                   r'泥[渍巴土点]|霉(?:点|斑|迹)|胶(?:渍|痕|印)|'
                   r'\b(?:mud(?:dy)?|grease|soiled|mould|mold|mildew|limescale|powdery|tacky|sticky|filthy|'
                   r'(?:powder|ink|dust|glue|paint|dirt|grease|wax|chalk|oily|greasy|yellowish|crusty) (?:spots?|streaks?|marks?|patch(?:es)?|residue|deposits?|flakes?))\b|'
                   r'\b(?:covered in|coated in|smeared with|full of|layer of|patch of) (?:[a-z]+ ){0,2}(?:powder|dust|glue|dirt|paint)\b',re.I)
EXCLUSION=re.compile(r'(?:(?:如果|会不会|担心|避免|防止|如何|怎么|别人说|朋友说).{0,14}|'
                     r"\b(?:if|prevent|avoid|might|could|how to|worried about|friend said)\b.{0,28})$",re.I)
NON_DEFECT=re.compile(r'\s*(?:没有|不存在|都没|防护|free\b|resistant\b|[- ]?proof\b|label\b|tape\b|'
                      r'(?:sticker|note|remover|repellent|guard|flap|bag|mask|cleaner)s?\b)',re.I)


# A material or visible layer spread across a named physical surface is
# another form of surface evidence. Exclude sensory and performance complaints.
LAYER=re.compile(
    r"\b(?:there (?:is|are|was|were)|there['’]s|found|noticed|saw|has|had|with) "
    r"(?:(?:a|an|some|this|these|small|fine|dried|thick|thin|strange|odd|hard|white|dark|blue|yellow|green|red|black|brown|dry|clear) ){0,5}"
    r"(?:coating|crust|film|powder|dust|build-?up|deposit|specks?|flakes?|scum|slime|residue|sludge|substance|smears?|paint|dried liquid|debris|mould|mold|particles?|dirt|soot|paste|streaks?)\b"
    r"(?: (?:all )?(?:over|across|on|under|around|inside|along|at|in)| (?:covering|stuck to))\b|"
    r"(?:粘着|附着|铺满|布满|沾着|有)(?:很多|一片|一层|一圈|一块|不少|几处|几块|厚厚的|薄薄的)*(?:粉尘|粉末|结晶|残渣|油膜|斑点|粉屑|碎屑|粉状物|黑点|灰尘|污物|胶状物|污垢|附着物|锈斑)",re.I)


def surface_evidence(span):
    quote=span['quote']
    for pattern in (SURFACE,DEPOSIT,LAYER):
        for m in pattern.finditer(quote):
            left=re.split(r'[，。！？,?!.;]|但|而是|\bbut\b',quote[:m.start()],flags=re.I)[-1]
            if not (DENIED.search(left) or EXCLUSION.search(left) or NON_DEFECT.match(quote[m.end():])):
                return dict(turn=span['turn'],start=span['start']+m.start(),end=span['start']+m.end(),quote=m[0])


def surface_incident(quote):
    return bool(surface_evidence(dict(turn=1,start=0,quote=quote)))


PRICE=re.compile(r'同价|一样(?:的)?价|差价|价(?:格|钱|位)?(?:还|也|会|是否|是|都)?(?:跟原来|和以前|跟原价|和原价)?(?:一[样致]|相同|有区别|有差别)|'
                 r'\b(?:cost(?:s|ing)? (?:me |us |any |anything )?(?:extra|more|less)|extra (?:charge|cost)|pay (?:any |anything )?(?:extra|more|less)|price difference|same price|same cost|cost the same|difference in price|even exchange)\b',re.I)
UNRELATED=re.compile(r'运费|邮费|退[款差]|折扣|优惠|优惠券|打折|退款|coupon|refund|postage|shipping|discount|delivery|resend|return fee|membership',re.I)
DEICTIC=re.compile(r'(?:这|那)(?:一?个|一)?(?:尺?码|尺寸|规格)|\b(?:that|this) (?:size|option|variant)\b',re.I)
SIZE=re.compile(r'(?<![a-zA-Z0-9])(?:XXS|XS|S|M|L|X{1,3}L)(?![a-zA-Z0-9])')
EXPLICIT=re.compile(r'换成|换到|换为|想要|如果是|还有|有货|库存|换大|换小|同价|价(?:格|钱)|差价|胸围|有吗|有没|'
                    r'\b(?:switch to|swap to|exchange for|same price|in stock|available|chest)\b',re.I)
AMBIGUOUS=re.compile(r'我买的(?:是|为)|买了|我穿|原来是|原订单是|不是|不考虑|不想要|不要|'
                     r'\b(?:i (?:ordered|bought|wear)|not|neither|instead of)\b',re.I)


def comparison(prop,words):
    return (prop in ('spec','stock','dimensions','ordered','exchange','procedure','none')
            and PRICE.search(words) and not UNRELATED.search(words))


REBASE=re.compile(r'另(?:一|外)|别的|之前买|原来|原先|原码|原单|原款|订单里|买的|下单|身上|我穿|大一号|小一号|改成|换成|不同|其他|其它|不考虑|'
                  r"\b(?:another|different|original|ordered|bought|purchased|previous|smaller|larger|bigger|other|instead|switched|changed|new size)\b",re.I)


# A display synonym is admissible for a measurement read only. Keep checkout,
# reservation, stock and price on their existing exact option contracts.
LABELS={'small':'S','medium':'M','large':'L','extrasmall':'XS','extralarge':'XL',
        'extraextralarge':'XXL','小码':'S','中码':'M','大码':'L','加大码':'XL','加加大码':'XXL'}
LABEL=re.compile(r'\b(?:extra[- ]extra[- ]large|extra[- ](?:small|large)|small|medium|large)\b|加{0,2}大码|[中小]码',re.I)


def measurement_option(clause,line):
    """Resolve a single size label modifying the garment. Do not bind a body or component."""
    from src.application.relay_v4_context import WEARER, measurement_attribute
    text=clause['quote']
    labels=list(LABEL.finditer(text))
    if (line.get('category')!='apparel' or len(labels)!=1 or SIZE.search(text)
            or AMBIGUOUS.search(text) or WEARER.search(text)
            or measurement_attribute([clause])!='chest_cm'):
        return
    match,=labels
    before,after=text[:match.start()],text[match.end():]
    if not match[0].isascii() and re.search(r'换|改|更|偏|比较|最|大一|小一|穿|选|再',before):
        return
    if match[0].isascii() and not (
            re.search(r'\bsize\s*$',before,re.I)
            or re.match(r'\s+(?:one|size|crew[ -]?neck|t[ -]?shirt|top|shirt|cardigan|jumper|sweater|jacket|hoodie)\b',after,re.I)
            or re.search(r'\b(?:in|for)\s+(?:a |the )?$',before,re.I) and re.fullmatch(r'[?.! ]*',after)):
        return
    key=re.sub('[- ]','',match[0].lower())
    if key in LABELS:
        return LABELS[key],dict(quote=match[0],turn=clause['turn'],start=clause['start']+match.start(),
                                end=clause['start']+match.end())


def variant(prop,clause,rows,order,line,*,turn=None,current=''):
    if not line or prop not in ('stock','dimensions','price'):
        return '',None
    matches=set(SIZE.findall(clause))
    if matches:
        if len(matches)==1 and (EXPLICIT.search(clause) or prop=='price' and PRICE.search(clause)) and not AMBIGUOUS.search(clause):
            return matches.pop(),None
        return '',None
    implied=not DEICTIC.search(clause)
    if implied:
        # A different property can refer to the same target. Keep the two
        # questions separate and require an explicit anchor in the preceding
        # turn for this order, line and SKU. Do not default to purchased size.
        from src.application.relay_v4_context import GARMENT, WEARER
        if (not turn or prop!='dimensions' or not GARMENT.search(clause) or WEARER.search(clause)
                or REBASE.search(current) or SIZE.search(current)):
            return '',None
    options=[r.event for r in rows if r.kind=='inquiry' and r.state=='current'
             and r.event.get('target') and r.event['order']==order and r.event['line_id']==line['line_id']
             and r.event.get('sku')==line['sku'] and r.event['change']=='none']
    if implied:
        options=[e for e in options if e.get('property') in ('stock','price','exchange') and
                 any(m['turn']==turn-1 and e['target'] in SIZE.findall(m['quote']) for m in e['mentions'])]
    if len({e['target'] for e in options})==1:
        return options[-1]['target'],options[-1]
    return '',None


def difference(order,line,size,data):
    """A false submittability or equality flag cannot distinguish a missing SKU from a different price."""
    if not data or not data.get('target_sku'):
        return None,'NOT_FOUND_IN_SCOPE'
    if (data['order_id']!=order['id'] or data['line_id']!=line['line_id'] or data['variant']!=size
            or data['price_cents'] is None or data['target_price'] is None):
        return None,'UNKNOWN'
    diff=data['target_price']-data['price_cents']
    if data['same_price'] != (diff==0):
        return None,'UNKNOWN'
    return diff,'FOUND'


def exchange_quote(order,line,size,data):
    """Project a single SQLite quote to the V4 policy and control. Never turn an unknown into a grant."""
    if (data['order_id']!=order['id'] or data['line_id']!=line['line_id']
            or data.get('target_sku') and data['variant']!=size):
        raise ValueError('different exchange quote')
    delta,status=difference(order,line,size,data)
    equal=delta==0 if status=='FOUND' else None
    basis=dict(target=size,ordered=line['variant'],sku=data.get('target_sku'),price_status=status,
               difference_cents=delta,stock=data['stock'],terms=data['terms_id'])
    return dict(data,same_price=equal,submittable=bool(data['submittable'] and equal)),basis


def price_text(old,size,diff):
    zh=f'同款 {size} 与订单中的 {old} 同价。'
    en=f'The same item in {size} costs the same as the {old} on this order.'
    if diff:
        zh=f'同款 {size} 比订单中的 {old} 每件{"贵" if diff>0 else "便宜"} ¥{abs(diff)/100:.2f}，不适用同价换码预留规则。'
        en=f'The same item in {size} costs ¥{abs(diff)/100:.2f} {"more" if diff>0 else "less"} than the {old} on your order, so I can’t reserve it as an even exchange.'
    return zh,en


def price(order,line,size,data):
    from src.application.relay_service import with_scope
    diff,status=difference(order,line,size,data)
    if status!='FOUND':
        return [],status
    old=line['variant']
    zh,en=price_text(old,size,diff)
    rec=with_scope(order,'product','price_comparison',zh,en,line=line,sku=data['target_sku'],
        variant=size,ordered_variant=old,record_ids=[data['terms_id'],line['sku'],data['target_sku']],
        tool='check_size_exchange_policy',unverified=['eligibility_decision','dispatch','return_shipping'])
    rec['evidence_scope']=dict(state='SUPPORTED',refs=rec['record_ids'],fields=dict(
        ordered_price_cents=data['price_cents'],target_price_cents=data['target_price'],
        same_item_price=not diff),limits=dict(reservation='NOT_QUERIED'))
    return [rec],'FOUND'


NO_DELIVERY=re.compile(r"\b(?:(?:don['’]t|do not|please never|no need to) (?:arrange|schedule|book) (?:any |a |the )?delivery|no (?:new |extra )?delivery)\b",re.I)
NEGATIVE_PASSIVE=re.compile(r'^\s*(?:(?:understood|of course|ok(?:ay)?|as requested|sure)[\s,.—–:-]+)?no (?:new |extra )?delivery will be (?:arranged|booked|scheduled)[.!]?\s*$',re.I)


def respect_limit(sentence,current):
    if NEGATIVE_PASSIVE.fullmatch(sentence) and NO_DELIVERY.search(current):
        return 'I understand you don’t want me to arrange a delivery.'
    return sentence



# A price condition modifies a reservation choice. It does not imply that
# the customer asked a separate question or gave permission to reserve.
PRICE_BOUND=re.compile(r'如果|只要|要是|凡是|除非|前提|就不要|就别|才(?:能|要)|\b(?:if|unless|provided|as long as)\b',re.I)
RESERVE=re.compile(r'预留|留货|留一[下件个]|留着|锁定库存|\b(?:hold|reserve|reservation|set aside|put aside)\b',re.I)
REPRICE=re.compile(r'价钱|价差|差价|同价|价格|更贵|便宜|加钱|补钱|\b(?:price|extra|costs?|more expensive|cheaper)\b',re.I)
DENY_PRICE=re.compile(r'价(?:格|钱|位|差|是否)?.{0,20}(?:(?:无法|不能|没法|未能)(?:确认|核实|确定|查询)|不清楚|不知道|查不到)|'
                      r'(?:(?:无法|不能|没法|未能)(?:确认|核实|确定|查询)|不清楚|不知道|查不到).{0,16}(?:价格|价钱|同价|价差|差价)|'
                      r"\b(?:cannot|can['’]t|unable to|don['’]t know|no information).{0,36}(?:cost|price|more|extra)\b|"
                      r"\b(?:price|cost).{0,18}(?:not available|isn['’]t shown|is unclear)\b",re.I)


def price_condition(limits,target):
    if not target or not SIZE.fullmatch(target):
        return
    candidates=[]
    for s in limits:
        v=s['quote']
        if (PRICE_BOUND.search(v) and RESERVE.search(v) and REPRICE.search(v)
                and not UNRELATED.search(v) and not set(SIZE.findall(v))-{target}
                and not re.search(r'不(?:要|用|想).{0,4}(?:查|核对).{0,5}价|\b(?:do not|don.t) (?:check|look up)\b',v,re.I)):
            candidates.append(s)
    if len(candidates)==1:
        return candidates[0]


def condition_conflict(text,tasks):
    for task in tasks:
        condition=task.get('condition_check')
        if not condition or condition['state']!='FOUND':
            continue
        if DENY_PRICE.search(text):
            return True
        if not condition['same_price'] and re.search(
                r'确实同价|价格(?:是|都|完全)?一样|无差价|不需要补差价|'
                r'\b(?:there is no price difference|costs the same|are the same price)\b',text,re.I):
            return True
    return False


def stated_sizes(text):
    """Tokenize English possessives and contractions as words, including it's and I'm.

    This filters only a clitic attached to a word, preserving a standalone
    quoted size, multiple candidates and sizes following Chinese text.
    """
    from src.application.p7_m2_chat_policy import SIZE as valid
    return {m[0].upper() for m in valid.finditer(text)
            if not re.search(r"[a-zA-Z]['’]$",text[:m.start()])}
