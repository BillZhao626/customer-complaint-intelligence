"""Align customer assertions with exact text, co-references, and the limits of a returned field."""
import re
from src.application.relay_v4_operations import EXCHANGE_NOUN
from src.application.relay_v4_scope import disposition, ALREADY, CONFIRM_CHOICE, action_limits, no_speculation


def active_span(needle,spans,turn):
    candidates=[s for s in spans.values() if s['turn']==turn and needle and needle in s['quote']]
    return candidates[0] if len(candidates)==1 else None


def evidence(d,spans,turn):
    """A clause index may point at an adjacent feeling instead of the actual predicate."""
    primary=spans[d.clause]
    if primary['turn']!=turn:
        raise ValueError('historical evidence in current turn')
    asserted=active_span(d.words.strip(),spans,turn)
    affect=active_span(d.feeling.strip(),spans,turn)
    if asserted and asserted!=primary and (primary==affect or d.role=='question'
            or d.role in ('update','complaint') and d.change=='corrected' and d.subject=='store'):
        primary=asserted
    return primary,affect if affect!=primary else None


OTHER_OWNER=re.compile(r"^\s*(?:my|our|his|her|their|a|the)\s+(?:\w+\s+){1,3}(?:likes?|loves?|praises?|enjoys?|says?|said|thinks?|thought|finds?|found|is happy|is pleased)\b|^(?:我[的家]?)?(?:朋友|同事|邻居|家人|同学|姐姐|妹妹|弟弟|哥哥|室友|妈妈|爸爸|父母)(?:都|特别|很|也)?(?:说|觉得|喜欢|满意|夸)",re.I)
IMPACT=re.compile(r"^\s*(?:(?:and |so )?(?:i|we|it|that|they|there|this|which)\b.{0,22}\b(?:can['’]t|cannot|nothing|unusable|unable|won['’]t|no way|doesn['’]t)|(?:so |which )?(?:i['’]m|i am|really|very|so|that['’]s|it['’]s) (?:really |so |very )?(?:upset|annoyed|furious|angry|disappointed|frustrat\w*)|(?:我|这|现在|这样|所以|实在|真|根本|还是|完全).{0,12}(?:生气|不满|气愤|失望|不能|没法|用不了|无法|很气))",re.I)
PHYSICAL=re.compile(r"\b(?:chip(?:ped)?|tear|torn|crack(?:ed)?|split|rip(?:ped)?|miss(?:ing)?|broken|broke|damaged?|leak(?:s|ed|ing)?|unusable|can['’]t use|switch(?:es|ed)? off)\b|损坏|开裂|裂开|断了|坏了|缺少|漏水|丢失|不通电|掉了|没法用",re.I)
FEELING=re.compile(r"\b(?:disappoint\w*|fed up|angry|annoy\w*|irritat\w*|mad|frustrat\w*|object|unhappy|upset|unacceptable|furious|terrible|unfair|ridiculous|worried|not happy)\b|烦|气|不满|糟糕|差劲|失望|讨厌|恼|心寒|难过|担心|着急|不接受|窝火",re.I)
CHECK_METHOD=re.compile(r"^(?:(?:若|如果|要是)?(?:拿不准|不确定|不清楚|不知道|不放心)(?:的话)?[，, ]*)?(?:这个|那|要|该|我|可以|需要|应该|又|还|怎么)?(?:怎么|如何|怎样)(?:确认|核实|核对|查|知道)|^(?:and )?how (?:should|do|would|could|can) (?:i|we) (?:check|verify|find out|confirm|tell)",re.I)
REFINE=re.compile(r"\b(?:by that|when you say|what i mean|i mean|i meant|as in|i['’]m asking about|more precisely|to be clear|specifically)\b|我说的是|我的意思|具体点|就是想|指的是|就想知道|问的是|说准确",re.I)
PART_OF_SET=re.compile(r"(?:随|附|含|配|带|装|一起|包括)|\b(?:comes? with|included|part of|in the box|supplied)\b",re.I)


BASIS=re.compile(r'(?:签收|购买|发货|下单|到货|收货|送达).{0,8}(?:起|算|开始)|\b(?:start|count|from)\b.{0,18}\b(?:delivery|arrival|order|purchase)\b',re.I)
DURATION=re.compile(r'\s*(?:一共|总共|有|是|能有|最长|给我|可以有)*(?:多长|几天|多久|多少天)(?:时间|期限|啊|呢|呀|来着)*[?？。 ]*|'
                    r'\s*(?:and )?how (?:many days|long)(?: (?:do (?:we|i) have|is it|in total))?[? .]*',re.I)
REMOVAL=re.compile(r'\b(?:come out|remov(?:e|able)|take .{0,30} out|detach)\b|能.{0,4}(?:取下|拿出|拆下来)',re.I)
WASH_IN_PLACE=re.compile(r'\s*(?:or )?(?:do (?:i|we) (?:need|have) to|must (?:i|we)|should (?:i|we)) (?:wash|clean) (?:it|them) (?:in place|in situ|where (?:it is|they are))[?. ]*|'
                         r'\s*(?:还是|或者)?(?:直接|需要|得|要)*(?:在原处|放在里面|就地|在里面)(?:清洗|洗)(?:吗|呢)?[？。 ]*',re.I)
GENERAL_WASH=re.compile(r'(?:怎么|怎样|如何)(?:清洗|洗涤|洗)|\bhow (?:do|can|should|would) (?:i|we) (?:clean|wash)\b',re.I)
WASH_DETAIL=re.compile(r'\s*(?:那|也|还|可以|能|能不能|可不可以|需要|要|是否|应该|直接|用力|使劲|轻轻|轻柔|大力|反复)*(?:搓(?:洗|揉)?|揉(?:洗|搓)?|刷洗|手洗|机洗)(?:吗|么|不|吧|对吗)?[？?。 ]*|'
    r'\s*(?:can|could|should|must) (?:i|we) (?:rub|scrub|hand[- ]wash|machine[- ]wash) (?:it|this|them)(?: vigorously| hard| gently)?[? .]*',re.I)


def same_turn_question(row,prop,span,clause):
    """Keep unrelated properties separate even when a tool is shared."""
    prior=row.event['property']
    question=span['quote'].strip()
    if CHECK_METHOD.search(question) and prior in ('contents','spec','dimensions','material','care','ordered','stock'):
        return 'verification_step'
    if clause not in row.event['mentions']:
        return None
    if prior==prop and prior in ('return','exchange') and row.event.get('line_id'):
        # Starting event and duration jointly describe one interval.
        left,right=row.evidence,question
        if ((BASIS.search(left) and DURATION.fullmatch(right))
                or (BASIS.search(right) and DURATION.fullmatch(left))):
            return 'window_scope'
    if prior==prop=='care' and row.event.get('line_id') and (
            REMOVAL.search(row.evidence) and WASH_IN_PLACE.fullmatch(question)
            or REMOVAL.search(question) and WASH_IN_PLACE.fullmatch(row.evidence)):
        return 'care_method'
    if prior==prop=='care' and row.event.get('line_id') and (
            GENERAL_WASH.search(row.evidence) and WASH_DETAIL.fullmatch(question)
            or GENERAL_WASH.search(question) and WASH_DETAIL.fullmatch(row.evidence)):
        return 'care_method'
    if prior==prop=='evidence' and re.search(r'enough|suffic|够|可以吗|行吗',question,re.I):
        return 'evidence_sufficiency'
    if {prior,prop}=={'evidence','procedure'} and re.search(r'\bor\b|还是|或者|或是',clause['quote'],re.I):
        return 'evidence_alternatives'
    if prior==prop=='contents' and PART_OF_SET.search(question):
        # A container's inclusion and its use for storage refer to one bundled component.
        prior_text=row.evidence
        overlap=set(re.findall(r'[\u3400-\u9fff]{2}|[a-z]{4,}',prior_text.lower()))
        containers=set(re.findall(r'([盒包袋匣箱柜篮瓶罐套壳座])(?:子|里|内|中|上|外)',prior_text))
        shared=any(x in question.lower() for x in overlap) or any(question.lstrip('那这它').startswith(x) for x in containers)
        if shared and re.search(r'放|收纳|装进|\b(?:put|store|fit)\b',prior_text,re.I):
            return 'included_component'
    if prior==prop and row.evidence==question:
        return 'duplicate_mention'
    return None


def same_report(first,other,quote):
    """Same clause and same object are necessary but do not prove identity."""
    from src.application.relay_v4_bindings import surface_incident
    if other.change!='none' or other.read not in ('none',first.read):
        return False
    a,b=first.words.strip(),other.words.strip()
    if a and b and a!=b and a in quote and b in quote:
        if (PHYSICAL.search(b) or surface_incident(b)) and not IMPACT.search(b):
            return False
        if other.feeling and other.feeling in b and other.tone=='negative':
            return True
    return first.topic==other.topic or 'other' in (first.topic,other.topic)


def related_incident(d,span,rows,old,source,lid):
    # An external object affected by the incident is a consequence, not another
    # defect of the purchased item. Never merge a new item or an independent symptom.
    peers=[r for r in rows[old:] if r.kind=='complaint' and r.source==source
           and r.event['line_id']==lid and r.state=='current']
    impact=IMPACT_EXTERNAL.search(span['quote'])
    if impact and source=='product' and lid and d.read=='none':
        if len(peers)==1 and not PHYSICAL.search(span['quote'][impact.end():]):
            return peers[0]
        return None
    if d.role!='complaint':
        return None
    # A numbered continuation must refer to a unique issue on the same object.
    # An uncertain symptom label is insufficient to split a statement of impact.
    if old<d.prior<=len(rows) and rows[d.prior-1] in peers and d.read=='none':
        prior=rows[d.prior-1]
        if (prior.topic==d.topic or 'other' in (prior.topic,d.topic)) and not (
                d.topic!=prior.topic and PHYSICAL.search(span['quote']) and not IMPACT.search(span['quote'])):
            return prior
    if IMPACT.search(span['quote']):
        candidates=[p for p in peers if p.topic==d.topic or 'other' in (p.topic,d.topic)]
        if len(candidates)==1:
            return candidates[0]
    return None


def classify_claim(prop,words,facts):
    """A positive listing is not an exclusion, count of sizes, or exclusive composition."""
    description=' '.join(f['text'] for f in facts if f.get('tool')=='get_product')
    if not description:
        return None
    if prop in ('contents','dimensions','spec','ordered') and re.search(
          r'(?:几种|几[个款]|多少[个种款]?)[^？?，,。\s]{0,4}(?:尺寸|码数|尺码|大小|规格)|how many (?:different )?(?:sizes|dimensions|options)',words,re.I
          ) and not re.search(r'(?:尺寸|码数|尺码|规格|大小)',description):
        return 'assortment'
    if prop in ('contents','dimensions','spec','material'):
        bound=re.search(r'(\d+(?:\.\d+)?)\s*(?:英寸|寸|inches?)\s*(?:以内|以下|及以下)',description,re.I)
        request=re.search(r'(\d+(?:\.\d+)?)\s*[- ]?(?:英寸|寸|inche?s?\b|in\b|")',words,re.I)
        if bound and request and float(request[1])>float(bound[1]):
            return 'beyond_listed_fit'
    if re.search(r'混纺|\bblend\b',description,re.I) and re.search(
            r'纯|全棉|100\s*[%％]|\b(?:entirely|all|pure)\b',words,re.I):
        return 'explicit_blend'
    if prop=='material' or re.search(r'(?:纯|全棉|含量|占比|百分比|比例)|\b(?:pure|composition|contains?|percentage|percent|entirely|made of)\b',words,re.I):
        return 'listed_composition'
    return None


LIMITS={
 'explicit_blend':'A blend is not a pure fiber. Do not infer proportions or deny other components.',
 'assortment':'Give the listed pack count. Number or range of sizes is NOT established. Say this explicitly and suggest checking the size list.',
 'beyond_listed_fit':'Quote the listed supported range. Outside it, actual fit is UNKNOWN. Do not say it fits or does not fit. Suggest checking measurements.',
 'listed_composition':'Only the named material is established. No unlisted exclusions, proportions or claims of purity.'
}


def qualify(kind,body,words,locale,focus=None):
    """Conservative local edit. Revalidate the whole result, preserving all other facts and unknowns."""
    if not kind:
        return body
    zh=locale=='zh'
    if kind=='assortment':
        if not re.search(r'尺寸|大小|码数|规格|sizes?',body,re.I):
            body+=('资料未列出有几种尺寸，可请店员对照包装上的尺寸清单核实。' if zh else
                   ' The number of different sizes is not listed. Please ask the shop to check the size list on the package.')
    if kind=='beyond_listed_fit':
        body=re.sub(r'(?:肯定|一定|绝对|就)?(?:放不进|放不下|装不下|装不进|无法放入|不能放入|不能装下)(?:电脑|去|了)?(?:主仓|主隔层)?', '能否放入还不能确定',body)
        body=re.sub(r"\b(?:will not|won['’]t|cannot|can['’]t|does not|doesn['’]t) fit\b",'is outside the listed range and may not fit',body,flags=re.I)
        if not re.search(r'核对|实测|测量|量一下|measure|verify|check',body,re.I) and not CHECK_METHOD.search(words):
            body+=('请店员实测可用空间，再与物品尺寸对照。' if zh else ' Ask the shop to measure the usable space and compare it with the item.')
    if kind in ('listed_composition','explicit_blend'):
        body=re.sub(r'(?<=比例)(?:我(?:这里|这边)?|我们这边)(?:暂时|目前)?没有记录','在商品资料中未列出',body)
        if zh:
            # Attribute gaps must be scoped to a source. Do not normalize arbitrary
            # negative searches, denied service records or statements about transactions.
            body=re.sub(r'(^|[，。；])((?:具体|其余|其他|详细|各|每种|各种|材料|面料|纤维|棉|混纺|混合|成分|含量|占比|比例|和|的|、|及){1,12})'
                        r'(?:目前|暂时)?没有记录(?=[，。；]|$)',lambda m:m[1]+'商品说明未列出'+m[2] if re.search(
                            r'成分|比例|含量|占比',m[2]) else m[0],body)
        # Exclusions need their own record. A list of materials alone cannot establish one.
        exclusion=r"[,，]\s*(?:并?不(?:是|含有?)|非|(?:and )?not\b|(?:and )?(?:doesn['’]t|does not) contain\b)\s*([^,，。.!?！？；;\n]{1,36})(?=[。.!?！？；;]|$)"
        # Components are objects with their own material, not ingredients in
        # another object's composition. Preserve scope in the original answer.
        def excluded(m):
            from src.application.relay_v4_scope import NEW_COMPONENT
            term=m[1].strip()
            if NEW_COMPONENT.search(term):
                return m[0]
            if kind=='explicit_blend' and re.match(
            r'纯|全棉|100\s*[%％]|(?:pure|entirely|all)\b',term,re.I):
                return m[0]
            # A positive material identification answers an identity question.
            # A separate trace-ingredient enquiry still needs its own check.
            # A third party's guess before the actual question is context. Keep explicit
            # constituent, safety and trace enquiries in scope even in that same clause.
            asked = words
            if focus and focus in words and OTHER_OWNER.search(words):
                prefix, _, suffix = words.partition(focus)
                if '?' not in prefix and not suffix.strip(' ?.'):
                    asked = focus
            if (kind=='listed_composition' and not zh and re.fullmatch(r'[A-Za-z -]{2,24}',term)
                    and term.casefold() not in asked.casefold()
                    and re.search(r'\bwhat\b.{0,55}\b(?:is|made of|made from)\b',words,re.I)
                    and not re.search(r'\b(?:contain\w*|traces?|any|pure|free|allerg\w*|percentage|only|entirely|safe|mix\w*)\b',words,re.I)
                    and re.fullmatch(r',\s*(?:and )?not\s+[a-zA-Z -]+',m[0],re.I)
                    and re.search(r"\b(?:is|as|made of|made from)\s+[a-zA-Z -]{2,28}$",body[:m.start()],re.I)):
                return ''
            return ('，是否含有'+term+'还需核对成分标签' if zh else
                    '. To confirm whether it contains '+term+', ask the shop to check the composition label')
        body=re.sub(exclusion,excluded,body,flags=re.I)
    return body


# A feeling can precede its referent. Only fold a pure affect clause into one unambiguous
# incident, without inferring another negative event or moving an object across SKU lines.
AFFECT_ONLY=re.compile(r"^\s*(?:(?:i(?:['’]m| am| feel)?|we(?:['’]re| are| feel)?|this is|that's|it is|it's|how)\s+)?(?:(?:just|so|really|very|quite|incredibly|extremely|pretty|very much)\s+)*(?:disappoint\w*|angry|annoyed|upset(?:ting)?|unhappy|frustrat\w*|furious|terrible|ridiculous|unacceptable|disgusting|disgusted|infuriating|horrible|awful)\s*[.!?]*\s*$|^\s*(?:这|我|让我|真的|真是|特别|非常|太|挺|有点|很)*(?:生气|恼火|窝火|气愤|不满|失望|难过|无语|不高兴|糟糕|太差|烦)(?:极了|了)?[。！!]*\s*$",re.I)
ACK=re.compile(r"^\s*(?:yes\b|exactly\b|correct\b|right\b|that's (?:it|right)|that is (?:it|right)|precisely\b|对[，。了的 ]|没错|是的|就是[这个那])",re.I)
REVISE=re.compile(r"(?:\b(?:actually|instead|wrong|but|except|different|correction|rather|meant|mistake|misread|no|not|resolved|fixed|withdraw)\b|更正|说错|看错|不是|写错|改成|撤回|解决|取消|不过|但是)",re.I)


STANCE_TARGET=re.compile(r"^(.+?) (?:with|about|in|at) (?:this|that|my|our|the|these|those|your) "
                         r"([a-zA-Z-]+(?: [a-zA-Z-]+){0,3})[.! ]*$",re.I)
SEPARATE=re.compile(r"\b(?:and|or|but|because|when|that|who|which|was|is|being|not|failure|service|support|shipping|delivery|price|quality|delay|size|colour|color|design|packaging|finish|fit)\b",re.I)


def affect_statement(d,quote):
    if AFFECT_ONLY.fullmatch(quote):
        return True
    # A bare evaluative clause can name its object. Never discard a second
    # predicate, distinct attribute, intervention or failure in that clause.
    if d.subject!='product' or not d.sku or d.tone!='negative' or d.read!='none':
        return False
    named=STANCE_TARGET.fullmatch(quote.strip())
    return bool(named and AFFECT_ONLY.fullmatch(named[1]) and not PHYSICAL.search(quote)
                and not SEPARATE.search(named[2]) and d.feeling and d.feeling in named[1])


def affect_owner(d,items,spans,turn):
    if d.role not in ('complaint','context') or d.change!='none' or d.prior or not affect_statement(d,evidence(d,spans,turn)[0]['quote']):
        return None
    peers=[x for x in items if x.role=='complaint' and x.subject==d.subject and x.sku==d.sku
           and x.clause!=d.clause and spans[x.clause]['turn']==turn
           and not affect_statement(x,spans[x.clause]['quote']) and not IMPACT_EXTERNAL.search(spans[x.clause]['quote'])]
    if d.role=='context' or not AFFECT_ONLY.fullmatch(spans[d.clause]['quote']):
        peers=[x for x in peers if abs(x.clause-d.clause)==1]
    if d.topic!='other' and len(peers)>1:
        peers=[x for x in peers if x.topic==d.topic]
    if len(peers)==1:
        return peers[0]


def is_ack(text):
    return ACK.search(text) and not REVISE.search(text)


DECLINED=re.compile(r"\b(?:no|do not|don['’]t|not asking for|not requesting|hold off on|not looking for)\s+(?:a |an |any |want (?:a |an )?|arrange (?:a |an )?|start (?:a |an )?|issue (?:a |an )?)?(?:replacement|"+EXCHANGE_NOUN+r"|return|refund|reshipment|cancellation|call|phone call)s?\b|(?:别|不想|不要|不用|不需要|暂缓|不要求|不打算|无需|不申请)(?:先|给我|帮我|为我|替我|直接|马上|办|办理|安排|申请|发起|提交|处理)*(?:退货|退款|换货|补寄|重发|撤销|来电|回电|打电话|换码|退换)",re.I)
EMPTY=re.compile(r"\bempty (?:package|parcel|box|carton|bag|case)\b|空(?:盒|箱|包裹|袋)",re.I)


HOLD=re.compile(r'(?:^|[，,。；;])\s*(?:请|我|这次|目前|咱们)?(?:先|暂时|暂|现在|还)?(?:不|别|不用|不要)(?:替我|给我|帮我|再)?(?:申请|提交|开单|办理|操作|下单|处理)(?:了|吧|哈)?[。！!，,；; ]*$|'
                r"^\s*(?:(?:please |i )?(?:don't|don’t|do not|no need to) (?:start|submit|file|open|process|initiate)|just (?:asking|information)|information only)\b",re.I)


def constraints(spans,turn,chosen):
    return [s for n,s in spans.items() if s['turn']==turn and (
        n in chosen or REFUSED_STEP.match(s['quote']) or DECLINED.search(s['quote']) or HOLD.search(s['quote']) or disposition(s['quote'])
        or no_speculation(s['quote']))]


# Only a standalone opt-out can support a local acknowledgement. It says nothing about
# a prior execution. A missing delivery, condition or request for an option is different.
NEGATIVE_CHOICE=re.compile(
    r"^\s*(?:please\s+)?(?:no|i (?:don['’]t|do not) want|i(?: am|['’]m) not asking for)\s+(?:an? |any )?"
    r"(?P<en>replacement|"+EXCHANGE_NOUN+r"|return|refund|cancellation|phone call|call)"
    r"(?: yet| right now| for now| at this stage)?(?:,? (?:please|thanks|thank you))?[.! ]*\s*$"
    r"|^\s*(?:麻烦|请|我)?(?:暂时|先|目前)?(?:不要|不想|不需要|不用|别)(?:给我|帮我|为我|替我)?(?:直接|马上|先|办理|安排|申请|发起|提交)?"
    r"(?P<zh>换货|退款|退货|退换货|退换|补寄|重发|回电|打电话|换码)(?:了|哈|吧)?(?:，?谢谢)?[！。 ]*\s*$",re.I)


def refusal(clause):
    literal=NEGATIVE_CHOICE.fullmatch(clause)
    if literal:
        return literal
    # An independent final clause may express a preference. A condition, quotation
    # or contrast cannot safely establish a standalone unconditional limit.
    parts=re.split(r'[,，;；]',clause)
    if len(parts)<2 or re.search(
            r'\b(?:if|unless|except|provided|assuming|when|should|said|say|told|instead|otherwise|but|wrote)\b|'
            r'如果|要是|除非|不然|否则|说过|他说|她说|告诉我|[“”"]',clause,re.I):
        return None
    return NEGATIVE_CHOICE.fullmatch(parts[-1])


# A refusal involving an anaphoric "another" can refer to replacement,
# purchase or collection. It is safe to echo the customer's own choice
# without guessing a transaction only on one accepted product.
REFUSE_FURTHER=re.compile(r"^\s*(?:(?:i|we) (?:do not|don['’]t|wouldn['’]t) (?:want|need|like|wish for)|"
                          r"(?:i|we)(?:['’]m| am| are|['’]re) not (?:asking|looking) for|no need for) "
                          r"(?:an? (?:new|different|replacement|second|spare) one|another (?:one|of (?:those|these))|a replacement)"
                          r"(?: for now| at (?:this|the) (?:moment|stage)| right now)?[.! ]*$|"
                          r"^\s*(?:我|我们)?(?:暂时|先)?(?:不想|不用|无需|不要|不必|不需要)(?:再|另外|重新)"
                          r"(?:给我|给我们)?(?:拿|要|来|换|寄|补)(?:一)?[件个只条双把套份](?:新的|了)?[。！ ]*$",re.I)
EXTRA_NAMED=re.compile(r"\b(?:another|new one|different one|replacement|second one|spare one|replace\w*)\b|"
                        r"(?:另|再|重新|不再|不必|不用|不要|没有|不需要).{0,10}(?:补发|寄|送|拿|换|一[件个只条双把套份])",re.I)


def declined_additional(state,body,locale):
    items=state.get('tasks',[])
    observed=[t for t in items if t.get('kind')=='negative_experience' and t.get('accepted')]
    if (len(observed)!=1 or not observed[0].get('object') or EXTRA_NAMED.search(body)
            or any(t.get('object')!=observed[0]['object'] or t.get('subject')!='product' for t in items)):
        return
    clauses=re.split('[。！？.!?\\n]',state['texts'][-1])
    matches=[s for s in clauses if REFUSE_FURTHER.fullmatch(s)]
    if len(matches)!=1 or re.search(r"如果|假设|改主意|不过|后来|他说|她说|[“”]|"
                                    r"\b(?:if|unless|provided|actually|changed my mind|instead|said|told|but|except)\b",
                                    state['texts'][-1],re.I):
        return
    return '我明白您暂时不需要另一件。' if locale=='zh' else 'I understand you don’t want another one at this stage.'


def acknowledge(state,body,locale):
    if state.get('actions') or not body or not state.get('texts'):
        return None
    if (locale=='en' and len(state.get('limits',[]))==1 and
            re.fullmatch(r"\s*(?:please )?(?:do not|don['’]t) (?:start|arrange|open|request|initiate) (?:an? |any )?(exchange|return|replacement)[.! ]*",state['limits'][0]['quote'],re.I)):
        action=re.search(r'\b(exchange|return|replacement)\b',state['limits'][0]['quote'],re.I)[0]
        if re.search(r"\b(?:won['’]t|will not|haven['’]t|didn['’]t) (?:open|start|arrange|request|initiate)(?:ed)? (?:an? |any )?"+action+r'\b',body,re.I):
            return None
    if extra:=declined_additional(state,body,locale):
        return extra
    choices=state['choices'] if 'choices' in state else action_limits(state.get('limits',[]))
    restrictions={c['action'] for c in choices}
    restrictions.discard(None)
    if locale=='en' and 'no_return' in restrictions and not ALREADY['no_return'].search(body):
        limits=[refusal(s['quote']) for s in state.get('limits',[])]
        extra={v['en'].lower() for v in limits if v and v['en']} & {'exchange','replacement','refund'}
        if len(extra)==1 and not re.search(r'\b(?:instead|actually|changed my mind|on second thought|but please)\b',state['texts'][-1],re.I):
            item=next(iter(extra))
            if item not in body.lower():
                return 'I understand you don’t want a return or '+item+' at this stage.'
    # An explicit negative disposition outweighs a second template acknowledgement.
    if (locale=='zh' and restrictions and restrictions<={'defer_exchange','decline_exchange'}
            and re.search(r'(?:^|[，。；,])\s*(?:这次|暂时|先|暂|我们|本次|这里)*不(?:做|作|进行)(?:更换|换货|换码)(?:处理|操作)?[。！；; ]*$',body)):
        return None
    missing=[key for key in CONFIRM_CHOICE if key in restrictions and not ALREADY[key].search(body)]
    if 'no_case' in missing and any(c['evidence'].get('source')=='subject'
            for c in choices if c['action']=='no_case' and c.get('evidence')):
        return ('您只想先了解情况，暂不登记，我明白。' if locale=='zh'
                else 'I understand you don’t want to open a case now.')
    if missing:
        if set(missing)=={'email_only','pause'}:
            return ('您希望先考虑一下，只用邮件沟通，我明白。' if locale=='zh' else
                    'I understand you’d like a reply by email only while you decide.')
        if 'channel' in missing and 'no_call' in missing:
            if locale=='en' and re.search('prefer',state['texts'][-1],re.I):
                return 'I understand you’d prefer a written reply instead of a phone call.'
            return ('您希望只用文字回复，不接电话，我明白。' if locale=='zh' else
                    'I understand you’d like a written reply only, without a phone call.')
        return CONFIRM_CHOICE[missing[0]][int(locale=='en')]
    if locale=='en' and 'no_return' in restrictions and ALREADY['no_return'].search(body):
        if all(not v or not v['en'] or v['en'].lower() in body.lower()
               for v in (refusal(s['quote']) for s in state.get('limits',[]))):
            return None
    # Undecided is a separate state from an opt-out. Preserve it without claiming execution.
    current=state['texts'][-1]
    if (HOLD.search(current) or any(HOLD.search(s['quote']) for s in state.get('limits',[]))) and not any(ALREADY[k].search(body) for k in restrictions & {'pause','no_return','defer_exchange','no_case'}) and not re.search(
            r'暂不|先不|不再处理|不(?:会|用|做|要|提交|办理|申请|登记)|未(?:办|发起|申请|提交)|只是了解|决定|尚未|on hold|as requested|nothing|not (?:been |asking|requested|submitted|started)|no (?:return|action|request|exchange)|information only|just (?:asking|information)',body,re.I):
        return '明白，您现在只想了解情况，暂不办理。' if locale=='zh' else 'I understand you only want information for now.'
    undecided=re.search(r'(?:还|暂时)?(?:没有|没|未)(?:想好|决定|确定)(?:是否|要不要|要不|要|想不想)?(?:申请|办理|安排)?(退货|退款|换货|换码|补寄|补件|补发|重发)',current)
    if (locale=='zh' and undecided and undecided[1] not in body and
        not re.search(r'决定|考虑|想好|暂时不|先不|只是了解|再决定|未操作',body)):
        return '您可以先了解清楚，再决定是否需要'+undecided[1]+'。'
    if (locale=='en' and re.search(r"\b(?:haven['’]t|have not|had not) (?:yet )?(?:agreed|decided)\b",current,re.I)
        and not re.search(r'\b(?:decide|decided|agreed|as requested|arranged|started|submitted|set up|nothing)\b',body,re.I)):
        return 'You can decide how to proceed once you have that information.'
    declined=[refusal(s['quote']) for s in state.get('limits',[])]
    found=[v[locale] for v in declined if v and v[locale]]
    if re.search(r'不(?:必|用|要|需要)(?:再|给我)?(?:来电|回电|打电话)',state['texts'][-1]) and not re.search(r'来电|回电|电话|打扰',body):
        return '明白，您不需要电话回复。' if locale=='zh' else 'I understand you don’t want a call.'
    if not found and 'pause' in restrictions and ALREADY['pause'].search(body):
        return None
    if not found and not DECLINED.search(state['texts'][-1]) and not re.search(r'了解情况|不办理|未办理|不做处理|不会.{0,6}处理|不作处理|没有办理|只是|未提交|未操作|nothing|no action|without|only asking|information only|just checking|don.t want',body,re.I):
        return incidental_ack(state['texts'][-1],locale)
    if len(found)!=1:
        return None
    word=found[0].lower()
    if locale=='en' and re.fullmatch(EXCHANGE_NOUN,word) and re.search(
            r'\b(?:no|not|without|don.t|haven.t|won.t|didn.t)\b[^.!?]{0,30}\b'+EXCHANGE_NOUN+r'\b',body,re.I):
        return None
    if word in body.lower() or re.search(r"暂不|不会.{0,6}处理|不会办理|未安排|不做处理|不作处理|不发起|不操作|no action|nothing has been|on hold|as requested",body,re.I):
        return None
    # Do not infer the scope of a limit competing with another action or a later revision.
    current=state['texts'][-1].lower()
    if current.count(word)!=1 or re.search(r"改主意|还是帮我|改成|但是我想|actually|changed my mind|on second thought|instead",current,re.I):
        return None
    if locale=='zh':
        return '明白，您暂时不需要'+word+'。'
    article='an' if word[0] in 'aeiou' else 'a'
    return f'I understand you don’t want {article} {word} at this stage.'


PERSONAL=re.compile(r'\b(?:but |and |though )?(?:I|we) (?:also |both |really )?(?:like|love|agree|enjoy|find|appreciate)|\b(?:mine|ours|my own)\b|我(?:自己|也|觉得|用|穿|这|那|的|很|挺|更|倒|选|买|喜欢)|我俩',re.I)
WRAPPING=re.compile(r'\b(?:gift wrap|band|wrapp(?:er|ing)|sleeve|packaging|receipt|tag|carton|manual|box|instructions|label|leaflet)\b|包装|纸带|纸套|标签|吊牌|小票|收据|说明书|纸箱',re.I)
UNAVAILABLE=re.compile(r'\b(?:gone|lost|threw|discarded|recycled|removed|binned|thrown|tossed|no longer|misplaced)\b|拆了|没留|找不到|撕了|丢了|扔了|不在了|丢掉|扔掉',re.I)


def separate_view(d,clause,items):
    """Only narrow a mixed clause when the speaker's words and the background are disjoint."""
    words=d.words.strip()
    text=clause['quote']
    if not words or text.count(words)!=1 or not PERSONAL.search(words):
        return False
    start=text.index(words)
    return any(other.role=='context' and other.clause==d.clause and other.words
               and text.count(other.words)==1 and
               (other.words in text[:start] or other.words in text[start+len(words):])
               for other in items)


def reported_only(d,clause):
    text=clause['quote'].strip()
    if not OTHER_OWNER.search(text) and not REPORTER.search(text):
        return False
    # A speaker can contrast their own judgement with a reported one in the same sentence.
    words=d.words.strip()
    before=text.split(words)[0] if words and words in text else text
    speaker=REPORTER.search(before)
    if speaker:
        return not PERSONAL.search(before[speaker.end():]+' '+words)
    return not PERSONAL.search(OTHER_OWNER.sub('',before+' '+words))


def incidental(d,clause):
    text=clause['quote']
    # The absence of ancillary material at time of asking cannot establish defective delivery.
    if d.role in ('complaint','observation') and d.tone=='neutral' and WRAPPING.search(text):
        if SELF_LOSS.search(text) and not PHYSICAL.search(text) and not QUERY_EVIDENCE.search(text):
            return True
    return (d.role=='observation' and d.tone=='neutral' and d.read=='none'
        and WRAPPING.search(text) and UNAVAILABLE.search(text)
        and not PHYSICAL.search(text) and not re.search(
            r'到货|收到|发来|开箱|原本|印错|购买时|\b(?:arrived|delivery|delivered|came|received|when I bought)\b',text,re.I))


def incidental_ack(phrase,locale):
    """Acknowledge the user's direction, never claim a transaction."""
    if re.search(r"\b(?:no need to|please don['’]t|do not|don['’]t) (?:arrange|do|start|set up) anything\b|"
                 r"(?:请|先)?(?:不用|不需要|不要)(?:安排|办理|操作|处理)(?:什么|任何事)?[。！]?$|就先问问",phrase,re.I):
        return ('明白，您暂时不需要办理。' if locale=='zh' else
                'I understand you don’t want anything arranged at this stage.')
    return None


REPORTER=re.compile(r'(?:我(?:的|家)?)?(?:爸妈|父母|老爸|老妈|妈|爸|姐姐|哥哥|同事|朋友|家人|对象|爱人|孩子|顾客)(?:都|特别|也|挺|很|非常|蛮|尤其)?(?:说|喜欢|觉得|夸|认为)|\b(?:my|our) (?:\w+ ){0,2}\w+ (?:loves?|likes?|says?|said|thought|thinks?|finds?)\b',re.I)
OFFERS_MATERIAL=re.compile(r"^\s*(?:i|we)\s+(?:have|have got|took|can (?:show|provide|send)|still have|have taken)\b|^\s*(?:我|我们|家人).{0,8}(?:拍了|有一|存着|保留了|能提供)",re.I)
QUERY_EVIDENCE=re.compile(r'\?|？|能不能|是否|够吗|哪种|需要什么|多少|怎么|\b(?:ask|need|could|enough|sufficient|would|what|how|where|do you|are you)\b',re.I)
ONGOING=re.compile(r"\bkeep(?=\s+(?:\w{2,}ing|getting|being)\b)",re.I)
UNDECIDED=re.compile(r"\b(?:(?:haven['’]t|have not|hadn['’]t|had not) (?:yet )?(?:made up (?:my|our) minds?|decided)|"
                     r"(?:not sure|undecided|still (?:thinking|deciding))) (?:about |on |whether (?:to |i should )?)?keep(?:ing)?\b|"
                     r"(?:没|没有|还没|尚未)(?:想好|决定|确定)(?:是否|要不要|想不想)(?:想留|留着)",re.I)


# The exclusion parser predates scoped polarity. A negative or hypothetical
# choice of retention cannot grant an exclusion. Mask just the verb phrase.
NOT_KEEPING=re.compile(
    r"\b(?:(?:decid(?:e|ed|ing)|choose|chose|opt(?:ed)?|prefer) not to|"
    r"(?:don['’]t|do not|did not|didn['’]t|won['’]t|will not|cannot|can['’]t)(?: want to| plan to| intend to)?|"
    r"(?:i['’]m|i am|we['’]re|we are) not|(?:if|whether) (?:i|we)(?: decide to)?) keep(?:ing)?\b|"
    r"(?:不打算|没打算|不想|不准备|决定不|没决定要)留着",re.I)


def restriction_text(current):
    """Only disambiguate the legacy exclusion matcher. Input, actions and proof stay original."""
    return UNDECIDED.sub('undecided',ONGOING.sub('continue',NOT_KEEPING.sub('choice',current)))


PROOF=re.compile(r'照片|视频|拍了|截[图屏]|拍下|凭证|证据|拍照|图片|录下来')
REQUIREMENTS=re.compile(r'(?:核实|核查|审核|看|要|交|提供|备|发|补).{0,8}(?:什么|哪些|哪几|啥|哪种|哪样).{0,6}(?:材料|资料|证明|照片|证据)|(?:这些|这点|这份|这张|这段|这样)(?:材料|资料|照片)?.{0,4}够')
CONSTRUCTION=re.compile(r'材质|成分|比例|制[作成]|用.{0,5}做的|是什么材料|什么材料做|用什么材料')
DELIVERED=re.compile(r'(?:寄|送|发)[来到错]|收[到的]|实物|标[着签]|包裹|\b(?:deliver\w*|arriv\w*|receiv\w*|handed|driver|courier|label\w*|sticker)\b',re.I)


# A prohibition on a requested step is not a report of staff conduct.
REFUSED_STEP=re.compile(r"^\s*(?:(?:麻烦|请)?(?:别|不要|不用)(?:再)?(?:让|要求|叫)我|"
                        r"(?:please )?(?:do not|don['’]t) (?:ask|tell|make|require) me\b)[^，,;；。!！?？]{1,64}[.!！。 ]*$",re.I)
PHOTO_SUBJECT=re.compile(r'拍(?:摄)?(?:哪些|哪[一几]|什么|哪里|哪儿|啥)|(?:哪些|哪[一几]|什么|哪里|哪儿|啥).{0,6}(?:拍照|照片)|'
                         r'\b(?:what|which).{0,36}\b(?:photo(?:s|graph)?|picture(?:s)?)\b',re.I)


def evidence_question(d,clause):
    return (d.role=='question' and d.subject=='after_sales' and PHOTO_SUBJECT.search(clause)
            and not CONSTRUCTION.search(clause) and not re.search(
                r'上传|发[到给]|收到|看[见到]|(?:谁|哪家)拍|\b(?:upload|send|sent|received?|did you|already)\b',clause,re.I))


def proof_context(d,clause,texts):
    # A photo question and a deadline can share one sentence.
    words=d.words if d.words and clause.count(d.words)==1 else clause
    if evidence_question(d,words):
        return 'requested'
    if d.read=='evidence' and OFFERS_MATERIAL.search(clause) and not QUERY_EVIDENCE.search(clause):
        return 'offered'
    if d.read in ('material','spec','procedure','none') and REQUIREMENTS.search(clause) and not CONSTRUCTION.search(clause):
        if PROOF.search(texts[-1]) or len(texts)>1 and PROOF.search(texts[-2]):
            return 'requested'
    return None


def delivery_support(span,spans,now):
    """Only an immediately adjoining original delivery statement may corroborate the discrepancy."""
    if DELIVERED.search(span['quote']):
        return None
    previous=[s for s in spans.values() if s['turn']==now and s['end']<=span['start']]
    return previous[-1] if previous and DELIVERED.search(previous[-1]['quote']) else None


# In a new chat, reported damage may be the entire request. Help the customer continue
# in the same thread without choosing a remedy or initiating a staff interaction.
SYMPATHY=re.compile(r"着急|让人|生气|恼火|烦心|抱歉|对不起|不好意思|难受|添麻烦|理解|困扰|糟心|遗憾|不便|sorry|apolog|frustrat|understand|upset",re.I)
PROGRESS=re.compile(r"核[实查对]|检查|确认|判断|建议|需要|可以(?!理解)|如需|照片|请|能否|资料|材料|原因|售后|客服|记录|[?？]|check|confirm|verify|recommend|could|can (?!understand)|please|staff|photo|evidence|review|record|reason|cause",re.I)


def next_step(state,text,locale,removed=False):
    if state.get('turn')!=1 or state.get('actions') or state.get('limits') or len(state.get('tasks',()))!=1:
        return
    task=state['tasks'][0]
    if task.get('kind')!='complaint' or task.get('field')!='none' or task.get('change')!='none':
        return
    if task.get('subject') not in ('product','support','store','shipping'):
        return
    # An apology mentioning an agent is not itself a next step. Only the
    # existing local conversation review is available, never a remote lookup.
    if (task.get('authority') or {}).get('agent_lookup') is False:
        option=('如果您愿意，可以点下方的“转人工”，让客服查看这段对话。' if locale=='zh' else
                'If you’d like someone to review this conversation, select Ask staff below.')
        if re.search(r'转人工|ask staff|转接|[?？]|可以联系|您可|you (?:can|could|may)',text,re.I):
            return
        if re.search(r'(?:无法|没法|不能|无权).{0,8}(?:核实|查看|核查|查到|访问|确认|查询)|'
                     r"\b(?:can['’]t|cannot|unable to|no access to).{0,15}(?:verify|see|check|review|access|records?|logs?)",text,re.I):
            return option
        if not text or re.search(r'转人工|核实|核查|了解详情|复核|核对|告诉我|建议|请您|请联系|可以在这里|联系.{0,7}店|[？?]|'
                                 r'\b(?:review|verify|ask staff|contact|please|check)\b',text,re.I):
            return
    elif not text or not (removed or SYMPATHY.search(text)) or PROGRESS.search(text):
        return
    if task.get('subject')!='product':
        return ('我无法在这里核实当时的经过。如果需要核查，您可以通过下方的“转人工”让客服查看这段对话。' if locale=='zh' else
                'I can’t verify what happened from here. If you want the conversation reviewed, you can use Ask staff below.')
    return ('仅凭描述还不能判断原因。想了解核查需要哪些材料，可以直接在这里问。' if locale=='zh' else
            'The description alone doesn’t establish the cause. You can ask here what information would help with a review.')


def predicate(clause,words):
    """Verified comma-delimited assertion, including its local negation and qualifiers."""
    text=clause['quote']
    key=words.strip()
    if not key or text.count(key)!=1:
        return
    for m in re.finditer(r'[^，,；;]+',text):
        if key in m[0] and m[0]!=text:
            return dict(turn=clause['turn'],quote=m[0],start=clause['start']+m.start(),
                        end=clause['start']+m.end())


def reported_contrast(clause,words):
    """A third party's explanation is not the customer's observation, or a diagnosis."""
    text=clause['quote']
    owned=predicate(clause,words)
    if not owned or owned['end']!=clause['end']:
        return
    prefix=text[:owned['start']-clause['start']]
    if (re.search(r'如果|假设|除非|[“”"？?]|\b(if|unless|suppose)\b',text,re.I)
            or not re.search(r'说|认为|觉得|猜|怀疑|\b(?:says?|said|thinks?|thought|blames?|suspects?)\b',prefix,re.I)
            or not re.match(r'\s*(?:实际|其实|可是|但是|然而|但我|可我|but\b|yet\b|actually\b|in fact\b)',owned['quote'],re.I)):
        return
    return owned


def store_change(span,old,words=''):
    """Narrow the current predicate only when a competing location is explicitly cleared."""
    from src.application.relay_complaint_management import LOCATION_TERMS, NEGATED_LOCATION
    text=span['quote']
    sites=[(site,m) for site,pattern in LOCATION_TERMS.items() for m in re.finditer(pattern,text,re.I)]
    if len(sites)<2:
        return span
    cleared=set()
    for site,m in sites:
        tail=text[m.end():]
        if NEGATED_LOCATION.search(text[:m.start()]) or re.match(
                r'\s*(?:(?:那天|那次|当天|我|我们|根本|都|压根|其实|也|并|从来)*(?:没(?:有)?去(?:过)?|未去过|没到过|没去过|不曾去过))|'
                r'\s*(?:倒是|那边|这边|其实|并|本来|是|也)*(?:(?:这个名字|那个|这家)?(?:是)?我(?:刚才|之前|先前|上次)?(?:说|记|看|写|听|弄|认|报|搞)错(?:了|的)?|没(?:有)?(?:出)?(?:问题|错|事)|服务很好|无关|没有责任|无误|不涉及)|'
                r'\s+(?:(?:is|was|were|did)\s+)?(?:fine|innocent|helpful|not involved|nothing wrong|a mistake|the wrong (?:name|location|store))\b',tail,re.I):
            cleared.add(site)
    local=predicate(span,words)
    if not local and len(sites)==2:
        # An extracted span can cover both predicates. Use an asserted incident
        # location, never the first or last place mentioned.
        active=[m for _,m in sites if ACTIVE_LOCATION.search(text[:m.start()])]
        if len(active)==1:
            local=predicate(span,active[0][0])
    if (local and len(sites)==2 and not DISTINCT.search(text) and not re.search(
            r'如果|可能|听说|据说|[？?“”"]|\b(?:if|might|maybe|said)\b',text,re.I)
            and not re.search(r'不是|并非|不在|没去|\b(?:not|never)\b',local['quote'],re.I)):
        # A denial belongs to the old site, not to the new predicate.
        for site,m in sites:
            # A corrected report can contrast the time of the incident with
            # an earlier visit. A receipt alone cannot relocate an incident.
            tail=text[m.end():]
            if (re.search(LOCATION_TERMS[site],old,re.I)
                    and OTHER_VISIT.fullmatch(tail)
                    and any(ACTIVE_LOCATION.search(text[:n.start()]) for other,n in sites if other!=site)):
                cleared.add(site)
            if (CLEARED.match(text[m.end():]) and not re.search(LOCATION_TERMS[site],local['quote'],re.I)
                    and re.search(r'的是|发生在|才是|实际是|其实是|\b(?:it was|happened at)\b',local['quote'],re.I)):
                cleared.add(site)
    kept=[m for site,m in sites if site not in cleared]
    if len(kept)!=1 or not any(re.search(LOCATION_TERMS[k],old,re.I) for k in cleared):
        return span
    m=kept[0]
    left=max([pos.end() for pos in re.finditer('[，,；;]',text[:m.start()])]+[0])
    right=re.search('[，,；;]',text[m.end():])
    end=m.end()+right.start() if right else len(text)
    if any(start.start()>=left and start.end()<=end for site,start in sites if site in cleared):
        return span
    return dict(turn=span['turn'],start=span['start']+left,end=span['start']+end,quote=text[left:end])


def description_only(clause):
    """A failed attempt to find information is a reason for asking, not another attribute."""
    if re.search(r'[?？]|(?:多少|如何|怎么|能否|吗|请问|想知道)|\b(?:how|what|which|can you|is there|where|tell me)\b',clause,re.I):
        return False
    return re.search(r"^\s*(?:(?:i|we)\s+)?(?:can['’]t|cannot|couldn['’]t|don['’]t|didn['’]t)\s+(?:see|find|locate|read|spot)\b|"
                     r"^\s*(?:我|我们)?(?:在.{0,14})?(?:没(?:有)?(?:看|找|查)到|看不清|找不到|没写|看不见)",clause,re.I)


def item_for(text,lines):
    from src.application.relay_task_context import mentions
    # Use an explicit product noun before an ambiguous component term (lid, handle, ...).
    aliases={'MUG':r'\b(?:flasks?|tumblers?|thermos(?:es)?|mugs?)\b|保温[杯瓶]',
             'GLASS':r'\b(?:lunch\s*box(?:es)?|food containers?)\b|饭盒|玻璃[盒碗]',
             'CASE':r'\b(?:packing cubes?|travel pouches|travel pouch)\b|收纳袋',
             'PACK':r'\b(?:backpacks?|rucksacks?)\b|双肩包'}
    strong=[l for l in lines if l['product_id'] in aliases and re.search(aliases[l['product_id']],text,re.I)]
    found=strong or [l for l in lines if mentions(text,l)]
    if not found and re.search(r'\btowels?\b|浴巾',text,re.I):
        found=[l for l in lines if l['product_id']=='TOWEL']
    if not found and re.search(r'\bbags?\b',text,re.I):
        found=[l for l in lines if l['product_id'] in ('PACK','CASE','BAG')]
    return found[0] if len(found)==1 else None



IMPACT_EXTERNAL=re.compile(r"^\s*(?:so |and )?(?:it(?:'s| has)?|this|that|which|they(?:'ve)?|as a result,? it) (?:also |even |already )?(?:ruined|stained|scratched|marked|soaked|damaged|scuffed|tore|spoiled) (?:my|our|the) (?:\w+\s+){0,2}(?:floor\w*|walls?|desk|carpet|clothes|furniture|table|counter|sofa|seat|shelf)\b|^(?:结果|弄得|还把|害得|把)(?:我|家里|我的|我家).{0,8}(?:地[板面]|墙|桌|沙发|衣服).{0,5}(?:湿|坏|划|刮|脏)",re.I)
SELF_LOSS=re.compile(r"\b(?:I|we)(?:['’]ve| have| had)? (?:already |accidentally |since )?(?:lost|misplaced|discarded|binned|threw away|recycled)\b|(?:我|我们)(?:把|自己|不小心|后来|之前|已经).{0,12}(?:丢了|弄丢|扔了|扔掉|没留)",re.I)
POLITENESS=re.compile(r"^\s*(?:[好行对嗯][吧的啊啦哒嘞]?[，、 ]*)?(?:多谢|谢谢|谢了|谢啦|谢[谢了啦]您|感谢|辛苦了|thanks(?: a lot)?|thank you(?: very much)?)[您你啊呀哈啦了！!。,.，、 ]*(?:$|那|还|另外|顺便|再问|能|我想|and |how |what |is |do |can )",re.I)
EVALUATION=re.compile(r"贴心|周到|热心|仔细|耐心|细心|满意|清楚|帮忙|给力|好评|棒|喜欢|helpful|kind|amazing|love|patient|appreciate|great|pleased|excellent",re.I)


def courtesy(d,quote):
    """A conversational acknowledgement by itself makes no evaluation of a staff member."""
    return (d.subject in ('support','unspecified') and not d.sku and not EVALUATION.search(quote)
            and (POLITENESS.fullmatch(d.words.strip()) if d.words.strip() else POLITENESS.match(quote)))


# Multiple independent technical attributes can share a single record.
# Exclude alternatives, ranges, materials, dimensions of one measurement and compound product names.
ATTRIBUTE=re.compile(r'(?:[\u3400-\u9fff]{0,6}(?:度数|色温|亮度|功率|流量|电压|容量|频率|像素|分辨率|温度|重量|净重|承重|续航|时长|转速|流明|噪音|能耗|电流|厚度|强度|硬度|密度|等级|型号|尺寸|成分|材质|参数|数量|规格|重量|指数|比例|系数|含量|数)|'
                     r'(?:\w+ ){0,2}(?:weight|temperature|lumens|voltage|wattage|runtime|power|brightness|capacity|frequency|resolution|speed|rating|noise|lifespan|thickness|volume|dimensions|material|composition))',re.I)


def atomic_items(items,spans):
    for d in items:
        if d.role=='question' and not d.prior and d.read in ('spec','dimensions','material') and d.words:
            words=d.words.strip()
            tokens=re.split(r'(?:和|以及|、|与|\s+and\s+)',words,flags=re.I)
            if (len(tokens)>1 and len(set(tokens))==len(tokens) and words in spans[d.clause]['quote']
                and all(ATTRIBUTE.fullmatch(t) and words.count(t)==1 for t in tokens)):
                for token in tokens:
                    if not any(p is not d and p.role=='question' and p.clause==d.clause
                               and p.sku==d.sku and token==p.words.strip() for p in items):
                        yield d.model_copy(update={'words':token})
                continue
        yield d



# get_product exposes a listing. A customer mention or an included accessory
# never grants access to the print on that accessory.
MEDIA={
    'label': r'标签|洗标|洗唛|吊牌|\b(?:labels?|tags?|stickers?)\b',
    'manual': r'手册|说明书|\b(?:manuals?|instructions?|leaflets?|guides?)\b',
}


def source_limit(fields, conversation):
    """Keep the document boundary even when extraction selected only the predicate."""
    if not any(f.get('tool')=='get_product' and f.get('field')=='description' for f in fields):
        return
    unavailable=[k for k,name in MEDIA.items() if re.search(name,conversation,re.I)]
    if unavailable:
        return dict(source='product description', unread_documents=unavailable)


_SOURCE='(?:'+'|'.join(MEDIA.values())+')'
_CLAIM=re.compile(
    r'\b(?:according to|as (?:stated|printed|shown|specified) (?:in|on)) (?:the |our )?(?:\w+ ){0,2}'+_SOURCE+
    r'|(?:根据|按照|依据)(?:商品|产品|衣物|洗护|随附|包装|成分)*'+_SOURCE+
    r'|'+_SOURCE+
    r"(?:(?:上|里|中|并|也|明确|有|没|未|没有|都|并没有|均|并未|不)*(?:列出|列明|写着|写明|提到|记载|提及|注明|标注|说明了|建议|要求|显示)|"
    r"(?: for [^,;:!?.\n]{1,36}?)? (?:does(?:n['’]t| not)? |do(?:n['’]t| not)? |specifically |clearly )?"
    r"(?:says?|states?|lists?|mentions?|describes?|confirms?|recommends?|specif(?:ies|y)|shows?|indicates?)\b)", re.I)
_QUESTION=re.compile(r"(?:\b(?:what|whether|if|how) (?:the |your |its )?(?:\w+ ){0,2}|"
                     r"(?:核实|确认|核对|看看|查看|不清楚|不确定)(?:一下)?(?:商品|产品|洗护|随附|成分)*)$",re.I)


def unread_document(result,facts):
    """No current reader returns physical document text. Never borrow a grant from another line."""
    listing=[f.get('text','') for f in facts if f.get('tool')=='get_product']
    if listing:
        result=re.sub(r'(?:商品|产品|目录|面料|材质|规格)说明(?:里|中)', '已读商品描述中',result)
    # A bare 说明 may refer to the visible listing. Treat it as a document
    # when there is a separate instruction sheet, or no description was read.
    if not listing or re.search(r'说明书|手册|随箱|随附|附带',result+''.join(listing)):
        result=re.sub(r'说明(?=里|中)', '说明书',result)
    return any(not _QUESTION.search(result[:m.start()]) for m in _CLAIM.finditer(result))



# A search explanation may also contain an explicit request to locate or replace the document.
SEEK_RESOURCE=re.compile(r"\b(?:please|need|want|would like|tell|send|replace|link|copy|where|could you|will you|can i|looking for|how to)\b|能否|能不能|想要|麻烦|请|补发|要一|在哪|哪里|怎么|能.{0,8}给我",re.I)


# A competing location is a correction only when the original location is
# explicitly cleared in the same update. Different visits can both go wrong.
OTHER_VISIT=re.compile(r'\s*(?:是|我|我们)*(?:上(?:次|回|周|个月|星期)|以前|之前|去年|前天)(?:我|我们|才|曾经)*(?:去|到|逛)(?:过|的|了)*[。！ ]*|'
                       r'\s+was (?:on |from )?(?:my |our )?(?:previous visit|last (?:time|week|month|year))[.! ]*',re.I)
ACTIVE_LOCATION=re.compile(r'(?:那天|当时|这次|那次|出事|发生)(?:实际|其实|才)?(?:是|在|是在)\s*$|'
                           r'\b(?:that day|it happened|the incident was|that was) (?:was )?(?:at |in )?$',re.I)
CLEARED=re.compile(r'^\s*(?:was|is|were|are)(?: (?:yesterday|last (?:week|time|month)|earlier|before)(?: and (?:it|they|that) (?:was|were))?)? '
                   r'(?:perfectly |absolutely |completely )?(?:fine|not involved|not at fault|without problems?)\b|'
                   r'^\s*(?:那边|那里|之前|当时|那次|这边|其实|服务|并)*(?:没(?:有)?(?:出)?问题|没事|无关|没有责任|没出错|没(?:有)?(?:发生|遇到|出)?过?(?:这|那|此|这种|这样的|类似)(?:回|件|种|档子)?事)',re.I)
DISTINCT=re.compile(r'\b(?:also|too|again|another|both|either|but|except|until|this time|today|different issue)\b|也遇到|另一次|这次又|还有|除了|但|除非',re.I)


def revised_store(d,items,spans,prior):
    if d.role!='complaint' or d.subject!='store' or d.change!='none':
        return
    if len([v for v in items if v.subject=='store' and v.role in ('complaint','update')])!=1:
        return
    candidates=[(j,r) for j,r in enumerate(prior,1) if r.kind=='complaint' and r.source=='store' and r.state=='current']
    if len(candidates)!=1:
        return
    index,old=candidates[0]
    if d.prior not in (0,index):
        return
    from src.application.relay_complaint_management import LOCATION_TERMS
    def sites(quote):
        return {name for name,pat in LOCATION_TERMS.items() if re.search(pat,quote,re.I)}
    origin=sites(old.evidence)
    clause=spans[d.clause]
    new=sites(clause['quote'])
    if len(origin)!=1 or len(new)!=1 or new==origin or DISTINCT.search(clause['quote']):
        return
    for s in spans.values():
        text=s['quote']
        if s['turn']!=clause['turn'] or sites(text)!=origin or DISTINCT.search(text):
            continue
        m=re.search(LOCATION_TERMS[next(iter(origin))],text,re.I)
        if CLEARED.match(text[m.end():]) and not re.search(r'if |said |told |说|如果|[“”"]',text[:m.start()],re.I):
            return index,s



def correction_detail(preface,old,spans):
    """When a correction points at a preface, locate its actual replacement predicate.

    Only accept a unique adjacent replacement with the previous site
    explicitly cleared, or a restatement of the incident. No order/store
    metadata is evidence of where a reported event took place.
    """
    from src.application.relay_complaint_management import LOCATION_TERMS, NEGATED_LOCATION
    def locations(text):
        return {site for site,pat in LOCATION_TERMS.items() if re.search(pat,text,re.I)}
    origin=locations(old)
    if len(origin)!=1 or locations(preface['quote']):
        return
    if not re.search(r'更正|纠正|不对|记错|说错|写错|搞错|弄错|\b(?:wrong|mistake|correct\w*|meant|actually|mixed up)\b',
                     preface['quote'],re.I):
        return
    current=[s for s in spans.values() if s['turn']==preface['turn'] and s['start']>=preface['end']]
    if not current or len(set().union(*(locations(s['quote']) for s in current))-origin)!=1:
        return
    first=current[0]
    narrowed=store_change(first,old)
    t=narrowed['quote']
    target=locations(t)
    if (len(target)!=1 or target==origin or re.search(r'[?？“”"]|可能|如果|会不会|不确定|没去过|'
            r'\b(?:might|maybe|perhaps|possibly|apparently|unless|if|instead of|somebody said)\b',t,re.I)):
        return
    site=re.search(LOCATION_TERMS[next(iter(target))],t,re.I)
    if NEGATED_LOCATION.search(t[:site.start()]) or CLEARED.match(t[site.end():]):
        return
    old_site=next(iter(origin))
    clear=any(CLEARED.match(s['quote'][m.end():]) for s in current
              for m in re.finditer(LOCATION_TERMS[old_site],s['quote'],re.I))
    def content_terms(q):
        return {x for x in re.findall(r'(?=([\u4e00-\u9fff]{3}))',q.lower()) if x}
    common=content_terms(old)&content_terms(t)
    shared_words=(set(re.findall(r'\b[a-z]{5,}\b',old.lower()))&set(re.findall(r'\b[a-z]{5,}\b',t.lower())))
    # Naming a new site for a different purpose is not a correction.
    linked=re.search(r'的是|发生在|实际是|原来是|其实是|当时在|'
                     r'\b(?:it was|this happened at|at the|who|that)\b',t,re.I)
    if clear and linked or common-{'店店员','收银员','的店员','服务台','营业员'} or shared_words-{'staff','counter','clerk','store','there','branch','about','station','sorry'}:
        return narrowed


def correction_aliases(items,spans,previous,turn):
    """Resolve a second extraction of the same replacement before creating any rows.

    Compare evidence coordinates, prior identity, category and actual quoted
    predicate. Never collapse incidents on the strength of a common branch.
    """
    result={}
    for update in items:
        if (update.role!='update' or update.subject!='store' or update.change!='corrected'
                or not 1<=update.prior<=len(previous)):
            continue
        old=previous[update.prior-1]
        if old.source!='store' or old.kind!='complaint' or old.state!='current':
            continue
        original=evidence(update,spans,turn)[0]
        replacement=correction_detail(original,old.evidence,spans)
        if not replacement or DISTINCT.search(replacement['quote']):
            continue
        same=[]
        for other in items:
            if (other.subject!='store' or other.role!='complaint' or other.change!='none'
                    or other.topic!=old.topic or other.prior not in (0,update.prior)
                    or other.read!='none' or not other.words.strip()):
                continue
            source=evidence(other,spans,turn)[0]
            if (source['start']<=replacement['start']<replacement['end']<=source['end']
                    and replacement['quote'].count(other.words.strip())==1
                    and not DISTINCT.search(source['quote'])):
                same.append(other)
        if len(same)==1:
            result[id(same[0])]=dict(reason='same_correction',concern=old.event['task_id'],
                                     predicate=same[0].words,span=replacement)
    return result
