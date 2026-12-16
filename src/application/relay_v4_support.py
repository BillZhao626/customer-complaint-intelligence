"""Bind a reported predicate to its supporting text, separate metadata and document content."""
import re


def neighbor(span,spans,after=False):
    """One adjoining sentence by coordinates within this turn, never another turn or title."""
    for other in spans.values():
        if other is span or other['turn']!=span['turn']:
            continue
        left,right=(span,other) if after else (other,span)
        if 0<=right['start']-left['end']<=2:
            return other


def location_restatement(span,previous,spans):
    """A newly named place in a receipt is a lead, not evidence the event took place there."""
    from src.application.relay_complaint_management import LOCATION_TERMS
    def places(text):
        return {k for k,p in LOCATION_TERMS.items() if re.search(p,text,re.I)}
    old,new=places(previous),places(span['quote'])
    if (len(old)!=1 or len(new)!=1 or old==new or re.search(
            r"\b(?:not|never|no|if|isn['’]t|maybe|perhaps|wrong|incorrect|elsewhere|another)\b|"
            r"不是|并非|不对|可能|如果|有误|写错|[?？]",span['quote'],re.I)):
        return
    follow=neighbor(span,spans,True)
    if not follow or places(follow['quote'])-old:
        return
    text=follow['quote']
    if re.search(r"\b(?:that(?:['’]s| is| was) where|there (?:was|is) where|that (?:was|is) the (?:store|branch|place))\b|"
                 r'(?:就是|发生在|事发地是|那才是|当时在)(?:这|那)(?:家|儿|边|里)',text,re.I):
        if (not re.search(r"\b(?:if|whether|isn['’]t|wasn['’]t|maybe|possibly|might)\b|是否|可能|也许|不确定|未必|[?？]",text,re.I)
                and (not places(text) or re.search(r'不是|不在|而非|\bnot\b',text,re.I))):
            return follow


def location_pair(span,clause,previous,spans):
    """Pair a unique referent with its predicate, regardless of which half was extracted."""
    for first in (span,clause,neighbor(clause,spans)):
        if not first:
            continue
        second=location_restatement(first,previous,spans)
        if second and (first in (span,clause) or second==clause):
            return first,second
    return span,None


def change_wording(span,spans,change):
    if change!='resolved':
        return span
    closing=re.compile(
        r"解决了|解决啦|已解决|没问题了|恢复正常|处理好了|修好了|搞定|弄好了|好了[。！]|"
        r"\b(?:solved|resolved|fixed|sorted out|works (?:now|again)|no longer (?:a problem|an issue)|working now)\b",re.I)
    other=neighbor(span,spans,True)
    if (other and not closing.search(span['quote']) and closing.search(other['quote'])
            and not re.search(r"\b(?:not|if|whether|isn['’]t|hasn['’]t|other|also|another|maybe)\b|"
                              r"没解决|未解决|没修好|还没|另外|如果|可能|其他|还有|[?？]",other['quote'],re.I)):
        return other
    return span


def process_lead(prop,clause,spans):
    from src.application.relay_v4_operations import ACTIONS, SECONDARY
    if prop not in ACTIONS or any(p.search(clause['quote']) for p in ACTIONS.values()):
        return
    lead=neighbor(clause,spans)
    if not lead or not re.search(
        r"\b(?:it|this|that|that one|this request)\b|这(?:个|事|项)|那(?:个|项)|它|申请|核查",clause['quote'],re.I):
        return
    text=lead['quote']
    choices={k for k,p in ACTIONS.items() if p.search(text)}
    if (choices=={prop} and not SECONDARY.search(text)
            and not re.search(r"不|别|没|他|她|同事|朋友|[?？“”]|\b(?:they|he|she|not|never|no|don.t|didn.t|friend|cannot)\b",text,re.I)):
        return lead


def limit_only(d,clause,limits):
    from src.application.relay_v4_scope import CHOICE, limits_in, no_speculation
    text=clause['quote'].strip().strip('，,;；.。！!').strip()
    if not any(s==clause for s in limits):
        return False
    if d.role=='question' and not d.prior and not d.target and no_speculation(text):
        return True
    keys=limits_in(text)
    return (d.role=='question' and not d.prior and d.read in ('none','procedure','spec')
            and not d.target and any(k in keys and re.fullmatch(CHOICE[k],text,re.I)
                                       for k in ('no_call','channel','pause','no_case') if k in CHOICE))


def claimed_purchase(d,clause):
    """A known short set accepted when bought is a signal with no demand for service."""
    if d.role not in ('context','observation') or d.tone!='neutral' or d.prior:
        return False
    text=clause['quote']
    if re.search(r'不接受|没同意|未同意|假如|如果|他说|她说|朋友|[?“”？]|\b(?:if|unless|friend|disagree|unacceptable)\b',text,re.I):
        return False
    absent=re.search(r'(?:缺|少)(?:了|掉|有|着)?[一二两三四五\d]+[个颗只条件副双对套枚片块]|'
                     r'\b(?:missing|short of|without) (?:one|two|a|an|the)\b',text,re.I)
    consent=re.search(r'(?:我|我们)(?:当时|本来|已经|就|也|是|自愿)*(?:接受|同意|按(?:少|缺).{1,12}买|明知.{1,20}还买)|'
                      r'\b(?:i|we) (?:accepted|chose|agreed to|bought .{0,34}knowing)\b',text,re.I)
    return bool(absent and consent and re.search(
        r'不是(?:来|要)?投诉|不投诉|没意见|自愿|我接受|no complaint|not (?:a complaint|complaining)|accepted',text,re.I))


# A personal price expectation can explain a comparison. It cannot establish
# an account discrepancy. Preserve independent payment reports and objections.
PRICE_EXPECTATION=re.compile(
    r"\b(?:(?:more|higher|pricier|less|lower|cheaper)\b.{0,44}\bthan (?:i |we )?(?:expected|anticipated|budgeted)"
    r"|(?:above|over|under|below) (?:my |our )?budget)\b|(?:比|超[出过]?|高于|低于).{0,8}(?:预[期算想]|想[象的])",re.I)
SETTLEMENT=re.compile(
    r"\b(?:bank|statement|debit\w*|transaction\w*|charg(?:e|ed|es|ing)|overcharg\w*|billed|paid twice)\b|"
    r"账单|银行卡|扣款|扣[过了]|被扣|多扣|流水|重复支付",re.I)
DISPUTE=re.compile(
    r"\b(?:receipt|twice|double|duplicate\w*|incorrect\w*|error|mistake|wrong|overpaid|advertised|quoted|agreed|"
    r"promised|refund\w*|dispute\w*)\b|小票|收据|多[付收]|[两二]次|重复|错误|不对|标价|说好|约定|退款|投诉|异议",re.I)


def payment_links(items,spans,previous,lines,excluded):
    """Use the reported transaction or its prior evidence, never a taxonomy label, to open a statement check."""
    from src.application.relay_v4_bindings import comparison, stated_sizes
    from src.application.relay_v4_grounding import FEELING, OTHER_OWNER
    payments=set()
    contexts={}
    for d in items:
        if d.subject!='billing':
            continue
        span=spans[d.clause]
        quote=span['quote']
        prior=previous[d.prior-1] if 0<d.prior<=len(previous) else None
        if SETTLEMENT.search(quote) or (prior and prior.state=='current' and d.change=='none'
                and prior.source=='billing' and prior.event.get('property')=='statement_entry'):
            payments.add(id(d))
            continue
        if (d.role not in ('complaint','observation','context') or d.prior or d.change!='none' or d.read!='none'
                or (d.words and quote.count(d.words)!=1) or not PRICE_EXPECTATION.search(d.words or quote)
                or sum(l['sku']==d.sku and k not in excluded for k,l in lines.items())!=1):
            continue
        # Relate only one exact option comparison to this price impression.
        # Never suppress a second claim, a disputed commercial fact or a quoted objection.
        if (DISPUTE.search(quote) or FEELING.search(quote) or OTHER_OWNER.search(quote)
                or (d.feeling and any(d.feeling in s['quote'] for s in spans.values() if s['turn']==span['turn']))
                or re.search(r'[?？]',quote)):
            continue
        owners=[q for q in items if q.role=='question' and q.subject in ('product','after_sales')
                and q.sku==d.sku and q.target and q.clause==d.clause+1 and spans[q.clause]['turn']==span['turn']
                and q.words and q.words in spans[q.clause]['quote'] and comparison(q.read,q.words)
                and stated_sizes(q.words)=={q.target.upper()}]
        if len(owners)==1:
            contexts[id(d)]=owners[0]
    return payments,contexts


def past_question(d,clause,items):
    """A past question embedded in a service incident can have a different addressee.

    Only demote a literal complement of a past request to that third party.
    A renewed request or ambiguous question stays answerable.
    """
    if (d.role!='question' or d.subject!='product' or d.change!='none' or d.prior or
            not d.words or clause['quote'].count(d.words)!=1):
        return
    text=clause['quote']
    staff=[p for p in items if p.clause==d.clause and p.role=='complaint' and p.subject in ('support','store')
           and p.words and text.count(p.words)==1 and p.words not in d.words]
    if len(staff)!=1 or re.search(r'[？?]|请问|请你|麻烦|现在|再问|还想|\b(?:now|again|you|please)\b',text,re.I):
        return
    lead,_,tail=text.partition(d.words)
    if staff[0].words not in tail:
        return
    if re.search(r'(?:昨天|上次|当时|之前|前天|那天).*(?:店|客服|柜台|员工|店员|师傅)(?:那边|那里)?问(?:了|过)?$'
                 r'|\b(?:I|we) asked (?:at )?(?:the )?(?:store|staff|clerk|assistant|agent|support|counter)\s*$',lead,re.I):
        return staff[0]


def order_reports(items,spans,order,excluded,turn):
    """Join a split observation, objection and explicit order read. No new read or authority.

    Options disambiguate quoted values, never prove what was ordered or sent.
    Require the same single order line and the customer's own account on both sides.
    """
    from src.application import relay_v4_grounding as g, relay_v4_scope as scope
    result={}
    for q in items:
        if q.role!='question' or q.read!='ordered' or not q.sku or q.target:
            continue
        peers=sorted([p for p in items if p.sku==q.sku],key=lambda p:p.clause)
        if len(peers)!=3 or peers[-1] is not q:
            continue
        actual,expected,_=peers
        if (actual.role not in ('observation','context') or expected.role!='context'
                or actual.tone!='neutral'
                or expected.tone!='negative' or not expected.feeling.strip()
                or not actual.clause<expected.clause<q.clause or q.clause-actual.clause!=2
                or any(p.prior or p.change!='none' or p.subject!='product' or spans[p.clause]['turn']!=turn
                       for p in peers)):
            continue
        lines=[l for l in (order or {}).get('line_items',()) if l['sku']==q.sku]
        if len(lines)!=1 or lines[0]['line_id'] in excluded:
            continue
        options=order.get('line_services',{}).get(lines[0]['line_id'],{}).get('availability_records',())
        def values(s):
            return {r['variant'] for r in options if r['variant'] and
                    re.search(r'(?<![a-zA-Z0-9.])'+re.escape(r['variant'])+r'(?![a-zA-Z0-9]|\.\d)',s)}
        a,b=(spans[p.clause]['quote'] for p in peers[:2])
        if (not actual.words or actual.words not in a or not expected.words or expected.words not in b
                or expected.feeling not in b or not g.FEELING.search(expected.feeling)
                or not (g.DELIVERED.search(a) or re.search(r'\b(?:reads?|says?)\b|写[的着]|显示',a,re.I))
                or not re.search(r'\b(?:I|we) (?:ordered|chose|picked|selected|bought)\b|我.{0,6}(?:选|下单|买|订)',b,re.I)
                or re.search(r"\b(?:if|unless|not|never|friend|their|his|her|accept\w*|didn['’]t)\b|"
                             r'假如|如果|要是|朋友|他[的说]|她[的说]|接受|没[有选买]|不[是生]|[“”"]',a+b,re.I)
                or scope.acceptance(items,spans,turn,spans[actual.clause])):
            continue
        left,right=values(actual.words),values(expected.words)
        if len(left)==len(right)==1 and left!=right and values(a)==left and values(b)==right:
            result[id(actual)]=expected
    return result


def verify_order(d,clause,items,spans,field):
    """A discrepancy is about the order line. A delivery problem by itself requests no order comparison."""
    from src.application.relay_v4_grounding import DELIVERED
    from src.application.relay_v4_context import DISCREPANCY
    if field=='ordered':
        return d.subject=='shipping' or bool(DELIVERED.search(clause['quote']))
    if field!='none' or not DELIVERED.search(clause['quote']):
        return False
    # An unrelated delivery complaint and a later purchase question are two tasks.
    if not re.search(r'订[了的]|买[了的]|下单|订单|\b(?:ordered|bought|purchased)\b',clause['quote'],re.I):
        return False
    return any(q.role=='question' and q.sku==d.sku and q.clause==d.clause+1
               and (q.read=='ordered' or q.read=='spec' and DISCREPANCY.search(spans[q.clause]['quote']))
               for q in items)


def packing_report(d,clause,field):
    """A symptom category alone grants neither a packing lookup nor a control."""
    from src.application.relay_v4_bindings import surface_incident
    from src.application.relay_v4_grounding import ATTRIBUTE
    quote=clause['quote']
    claim=d.words if d.words and d.words in quote else quote
    if surface_incident(claim) or re.search(
            r'没有缺|不缺|不少|\b(?:nothing|not|no \w+ (?:is|was)) missing\b',quote,re.I):
        return False
    # Missing attributes describe performance, not evidence of missing physical parts.
    absent=re.search(r'\b(?:no|without) ([\w -]+)',claim,re.I)
    if absent and ATTRIBUTE.fullmatch(absent[1].strip()):
        return False
    if re.search(r'缺[少了]|少了|没(?:有)?装|\bmissing\b',claim,re.I):
        return True
    if absent:
        return field=='contents' or (claim==absent[0] and d.words and quote.count(d.words)==1)
    return field=='contents' and bool(d.words and d.words in quote)


def listed_components(line):
    """A report alone warrants a supporting catalog read only for an actual set listing.
    A separate customer question always keeps its own read, even for an empty catalog.
    """
    from src.application.relay_v4_grounding import PART_OF_SET
    desc=(line or {}).get('description','')
    catalog=re.sub(r'[^，。；,;.]*(?:说明|手册|说明书|instructions?|manual)[^，。；,;.]*','',desc,flags=re.I)
    return bool(PART_OF_SET.search(catalog))


def introduced_incident(d,clause,items,spans):
    """One addressee, one complaint request and the account explaining that request."""
    if (d.role!='observation' or d.subject not in ('support','shipping','store') or d.prior
            or d.change!='none' or d.tone!='neutral' or d.feeling):
        return
    leads=[p for p in items if p.role=='complaint' and p.subject==d.subject and not p.prior
           and p.change=='none' and p.clause+1==d.clause and spans[p.clause]['turn']==clause['turn']
           and (not p.sku or p.sku==d.sku)]
    if len(leads)!=1:
        return
    lead,=leads
    text=spans[lead.clause]['quote']
    # The extractor must have located the complaint's affect on this specific
    # observation. Do not collapse neighboring incidents on temporal proximity.
    if not (lead.feeling and lead.feeling in clause['quote'] and lead.feeling not in text
            and re.search(r'\bcomplain(?:t|ing)?\b|投诉',text,re.I)):
        return
    if re.search(r'[,，;；]|还|同时|因为|\b(?:and|because|who|after|also)\b',text,re.I):
        return
    return lead


def store_intro(d,clause,items,spans,text):
    """A location given as the topic of a complaint can qualify the immediately following event."""
    if d.role!='complaint' or d.subject!='store' or d.prior or d.change!='none':
        return
    from src.application.relay_complaint_management import branch_for,SOURCES,LOCATION_TERMS
    previous=neighbor(clause,spans)
    if not previous or any(re.search(p,clause['quote'],re.I) for p in LOCATION_TERMS.values()):
        return
    lead=previous['quote']
    if not any(x.role=='context' and x.subject=='store' and spans[x.clause]==previous for x in items):
        return
    if not re.search(r'\bcomplain(?:t|ing)?\b|投诉',lead,re.I) or re.search(
            r'\b(?:not|if|never|said|rather|instead|might|previously)\b|并非|不是|不想|不要|如果|别|以前|[?？“”"]',lead,re.I):
        return
    if not branch_for(dict(source=SOURCES['store'],name='',evidence=[lead])):
        return
    return dict(turn=clause['turn'],start=previous['start'],end=clause['end'],
                quote=text[previous['start']:clause['end']])


def shared_quantity(premise,shortage):
    """The unit of the missing amount must be present in the actual count."""
    match=re.fullmatch(r"\s*(?:one|two|three|\d+)\s+([a-z]+) (?:is|are|was|were) missing[.! ]*",shortage,re.I)
    if not match:
        return False
    unit=re.escape(match[1].lower().removesuffix('s'))
    return bool(re.search(r'\b(?:one|two|three|\d+) '+unit+r's?\b',premise,re.I))


def question_purpose(d,clause,items,spans):
    """An expressed reason for asking is linked only to a unique, explicit request for the same read."""
    if (d.role!='question' or not d.sku or d.read=='none' or d.prior or d.change!='none'
            or d.feeling or d.tone!='neutral' or not re.match(
                r'^\s*(?:I|We) (?:need|have|want) to (?:plan|budget|prepare|save)\b|^\s*我(?:们)?(?:得|需要|想|要)(?:计划|做预算|安排|准备)',clause['quote'],re.I)
            or re.search(r'[?？,，;；]|\b(?:how|what|when|check|whether|which|tell|confirm|and)\b|多少|多久|哪|是否|能否',clause['quote'],re.I)):
        return
    later=[x for x in items if x.role=='question' and x.subject==d.subject and x.read==d.read
           and x.sku==d.sku and x.clause==d.clause+1 and spans[x.clause]['turn']==clause['turn']
           and re.search(r'[?？]',spans[x.clause]['quote'])]
    if len(later)==1:
        return later[0]


def observation_link(d,clause,items,spans,single_line):
    """A premise is retained against the question or incident it supports."""
    if (d.role!='observation' or d.subject!='product' or d.tone!='neutral' or d.prior or
            d.feeling or not (single_line or d.sku)):
        return
    text=clause['quote']
    if re.search(r'接受|同意|不投诉|无所谓|没关系|另外|而且|同时|不对|错发|寄错|发错|'
                 r'\b(?:accept\w*|agreed|another|also|different|other|ordered|wrong|instead|supposed|damaged|delivered)\b',text,re.I):
        return
    if re.search(
            r'\b(?:only|just) (?:the )?(?:one|two|\d+)\b|只(?:收到|有|剩|找到)(?:了)?[一两二\d]',text,re.I):
        owners=[p for p in items if p.role=='complaint' and p.subject=='product'
                and p.clause==d.clause+1 and spans[p.clause]['turn']==clause['turn']
                and (not p.sku or not d.sku or d.sku==p.sku)
                and (shared_quantity(text,spans[p.clause]['quote']) or re.fullmatch(
                    r"\s*(?:(?:one|two|it|the other|one of them)(?:['’]s| is| are| was)? missing|"
                    r"(?:还有|好像|就|也|所以)?(?:缺|少)了?[一二两\d][个只颗条件副双对枚片套])[.!。！ ]*",spans[p.clause]['quote'],re.I))]
    elif re.search(
            r'\b(?:label|sticker|tag|writing|marking)\b|标[签牌]|贴纸',text,re.I):
        owners=[p for p in items if p.role=='question' and p.read=='ordered' and p.subject=='product'
                and (single_line or p.sku==d.sku) and 0<p.clause-d.clause<=2
                and spans[p.clause]['turn']==clause['turn']
                and re.search(r'\b(?:it|this|that)\b|这|那|上面',spans[p.clause]['quote'],re.I)]
    else:
        return
    return owners[0] if len(owners)==1 else None


def changed_target(prev,prop,sku,size):
    """Keep the old answer against its old option even if the model suggests merging."""
    if (prev and prev.kind=='inquiry' and size and sku and prev.event.get('sku')==sku
            and prop in ('dimensions','stock','price') and prev.event.get('property')==prop):
        prior=prev.event.get('target')
        return bool(prior and prior.casefold()!=size.casefold())
    return False


DOCUMENT=re.compile(r'说明书|说明(?!材料|原因)|使用指南|手册|\b(?:directions|instructions?|manual|guide|leaflet)\b',re.I)
ILLUSTRATION=re.compile(r'附图|图[解示片表文]|插图|示意图|\b(?:illustrat\w+|pictures?|drawings?|diagrams?|visual guide|images?)\b',re.I)
LIMIT=re.compile(r"无法|不能|不确定|不清楚|不代表|未提|没(?:有)?(?:注明|标明|提|说|写|列|说明)|是否|有无|有没有|"
                 r"\b(?:cannot|can['’]t|unknown|unclear|unconfirmed|whether|doesn['’]t|not (?:say|specif\w*|list\w*|known|shown|stated))\b",re.I)
FORM_CLAIM=re.compile(r"附图|(?:有|附|提供|带|含|放|配|带有|无|是)(?:了|有|上|的|一份|一张|相关|折叠|安装|纸质|步骤|详细)*"
                      r"(?:图[解示片表文]|插图|示意图)|(?:图解|插图|图片|示意图)(?:也有|在|随|已|包含|附)|"
                      r"\b(?:contains?|includes?|with|has|comes? with|no|are|is|without) (?:an? |the )?(?:illustrat\w+|diagram\w*|pictures?|drawings?|images?)\b",re.I)


PRINT_SIZE=re.compile(r'字号|字体(?:大小|尺寸|多大)|字多大|\b(?:font size|type size|print size)\b',re.I)
EDITION=re.compile(r'大字版|大号字版本|\blarge[ -]print\b',re.I)
DOCUMENT_FIELDS={'print_size':PRINT_SIZE,'edition':EDITION,'illustrations':ILLUSTRATION}


def print_qualification(text,selected):
    """A specific absent property on a read description does not imply missing store records."""
    if len(selected)!=1 or (selected[0].get('document') or {}).get('print_size')!='not stated':
        return text
    return re.sub(r'((?:具体)?(?:字号|字体大小))(?:目前|暂时|这边|这里|还)*'
                  r'(?:没有|没查到|暂无|无)(?:相关|具体|明确)?记录(?=，|。|$)',r'\1在商品资料中未注明',text)

def document_scope(task,fields):
    """Only a description explicitly listing a manual can ground its inclusion.
    No assumption about format or content follows from a title or inclusion.
    """
    if task.get('kind')!='inquiry' or task.get('field') not in ('contents','care','spec'):
        return
    query=' '.join([task.get('original') or task['words'],*task.get('qualifiers',())])
    records=[f for f in fields if f.get('tool')=='get_product' and DOCUMENT.search(f.get('text',''))]
    if len(records)!=1:
        return
    record=records[0]['text']
    if (not re.search(r'(?:随箱|随附|内含|包含|附带|附有|附赠|includes?|comes with)',record,re.I)
            or re.search(r'不含|不附|不带|不提供|没有|不包含|未|无|\b(?:no|not|without)\b',record,re.I)):
        return
    missing={k:'not stated' for k,p in DOCUMENT_FIELDS.items() if p.search(query) and not p.search(record)}
    if missing:
        task['document']=dict(included=record,instructions='text not available',**missing)


def unresolved_document(text,tasks):
    if not any('illustrations' in (t.get('document') or {}) for t in tasks):
        return False
    for s in re.split(r'[。.!?！？\n;,，；]|\b(?:however|but|though|yet|whereas)\b|但是|然而|不过',text,flags=re.I):
        if ILLUSTRATION.search(s) and FORM_CLAIM.search(s) and not LIMIT.search(s):
            return True
    return False


def qualify_document(part,selected,tasks,locale):
    """Edit only a separate statement about the manual. Revalidate the whole reply afterward."""
    if len(selected)!=1 or not selected[0].get('document') or len([t for t in tasks if t.get('document')])!=1:
        return part
    if (re.search(r'\d|保证|承诺|提交|发货|登记|预留|退款|换货|请勿|不要|危险|电源|'
                 r'\b(?:danger|warning|never|must|only|guarantee|submit|sent|booked|order|review|reserve|refund|exchange|will)\b',part,re.I)
            or not ILLUSTRATION.search(part)):
        return part
    from src.application.relay_response_fidelity import sentences
    segments=sentences(part)
    if any(re.search(r'步骤|先|然后|放下|按住|拉|推|松开|用力|开关|'
                     r'\b(?:first|then|pull|push|latch|press|lift|step)\b',s,re.I) for s in segments):
        return part
    if not unresolved_document(part,selected):
        return part
    if len(segments)>1 or len(part)>120:
        return part
    return ('随箱有说明，但资料未注明是否附图，您可以查看随箱说明确认。' if locale=='zh'
            else 'Instructions are included. The listing doesn’t say whether they’re illustrated. You can check the enclosed guide.')


def duplicate_control(ids,part,route,facts):
    """An isolated unavailable-control explanation is already displayed by the transaction."""
    if ids!=[0] or (route.get('service_plan') or {}).get('active_action_copy')!=['exchange_confirmation_unavailable']:
        return False
    if not route.get('v4',{}).get('tasks') or route['v4'].get('actions')!=['exchange_entry']:
        return False
    checked=[f for f in facts if f.get('value')=='exchange_confirmation_unavailable']
    if len(checked)!=1 or not re.search(r'单价不同|无货|differs in price|out of stock',checked[0].get('text',''),re.I):
        return False
    if re.search(r'\d|电话|联系|申请|退货|寄送|运费|发货|扣款|支付|胸围|测量|材料|没有货|'
                 r'\b(?:call|email|shipping|return|postage|measurement|chest|stock|charge|payment|refund|request|staff|can confirm)\b',part,re.I):
        return False
    parts=[s.strip() for s in re.split(r'[。.！!\n]',part) if s.strip()]
    from src.application.relay_v4_bindings import stated_sizes
    if not stated_sizes(part)<=stated_sizes(checked[0]['text']):
        return False
    # Limit de-duplication to complete control sentences. A customer's issue,
    # unrelated limit, partly approved action or unknown wording must survive.
    size=r"(?: (?:for|in) (?:size )?[XSML]{1,4})?"
    card=r"(?:an? |the |that |this )?(?:size )?(?:exchange )?confirmation(?: option| card)?"
    wish=r"(?:i |we )?understand you(?:['’]d like| want) to see "+card+size+r"(?: without reserving anything)?"
    option=r"(?:(?:the )?(?:size )?[XSML]{1,4}|it)"
    variance=rf"(?:{option} (?:differs in price|has a different price)|(?:{option} |the )?price (?:differs|is different))"
    consequence=r"(?: and (?:it )?(?:can['’]t|cannot) be reserved as an even exchange)?"
    reason=rf"(?:,? (?:because|as|since) {variance}{consequence})?" if re.search(
        r'单价不同|differs in price',checked[0]['text'],re.I) else ''
    refusal=r"(?:i |we )?(?:can['’]t|cannot|unable to) (?:show|provide|offer|display|open)(?: you)? "+card+size+reason
    unavailable=card+r" (?:isn['’]t available|is (?:not available|unavailable))(?: here)?"
    pending=r"nothing (?:was|has been) (?:submitted|reserved)(?: or reserved)?"
    refusal=rf"(?:{refusal}|{unavailable})(?:,? and {pending})?"
    return (any(re.fullmatch(refusal,s,re.I) for s in parts)
            and all(re.fullmatch(rf"{wish}|{refusal}|{pending}",s,re.I) for s in parts))
