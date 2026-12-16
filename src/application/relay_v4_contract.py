"""One scoped read per question, with an optional fully evidenced, read-only answer.

The request holds both the purchased line and the option being asked about.
Text produced by the writer is never used to decide what was looked up.
"""
import re
from dataclasses import dataclass
from src.domain.contracts import digest
from src.application.relay_claim_verification import ABSENCE
from src.application import relay_v4_operations as operations


# Each field has a closed set of sources. A matching option alone does not prove the requested property.
SOURCES = {
    'ordered': {'get_order'},
    'spec': {'get_order', 'get_product'},
    'care': {'get_product'}, 'contents': {'get_product'}, 'material': {'get_product'},
    'price': {'check_size_exchange_policy'}, 'stock': {'check_exchange_inventory', 'check_inventory'},
    'dimensions': {'get_garment_measurements', 'get_order', 'get_product'},
    'postage': {'get_return_postage'}, 'evidence': {'get_policy'},
}


@dataclass(frozen=True)
class Request:
    order: str
    line: int | None
    purchased: str | None
    field: str
    target: str
    attribute: str | None = None

    @classmethod
    def for_event(cls, link, prior=None):
        attribute = None
        if link['property']=='dimensions' and link.get('target'):
            from src.application.relay_v4_context import measurement_attribute
            attribute = measurement_attribute(link['mentions'])
            if (attribute=='unspecified' and prior and prior.get('task_id')
                    and prior['task_id']==link.get('attribute_from')
                    and all(prior.get(k)==link.get(k) for k in ('order','line_id','sku','property'))
                    and prior['mentions'][-1]['turn']<link['mentions'][0]['turn']):
                attribute = measurement_attribute(prior['mentions'])
        return cls(link['order'], link.get('line_id'), link.get('sku'), link['property'],
                   link.get('target') or '', attribute)

    def accepts(self, record):
        if record.get('order_id') != self.order or record.get('line_id') != self.line:
            return False
        tool = record.get('tool')
        if self.field == 'statement_entry':
            return (tool == 'payment_record_scope' and record.get('value') == 'statement_entry_unverified'
                    and 'bank_debit' in record.get('unverified', []))
        if self.field in operations.ACTIONS:
            return tool == 'check_policy' and record.get('policy_action') == self.field
        if tool not in SOURCES.get(self.field, ()):
            return False
        if self.field=='price' and record.get('value')!='price_comparison':
            return False
        if tool=='get_garment_measurements' and (
                record.get('value')!='garment_size' or not record.get('sku')
                or self.attribute not in (None,'chest_cm')):
            return False
        if tool == 'get_order':
            return not record.get('sku') or record['sku'] == self.purchased
        if (tool in ('get_garment_measurements', 'check_exchange_inventory', 'check_size_exchange_policy')
                or tool == 'check_inventory' and self.target):
            return bool(self.target) and record.get('variant') == self.target
        return True

    def lookup(self, fetch, store, order, line, denied, available):
        if denied:
            return [], 'NOT_QUERIED'
        if self.field == 'statement_entry':
            if self.line is not None or self.order != (order or {}).get('id'):
                return [], 'NEEDS_OBJECT'
            from src.application.relay_service import statement_scope
            scope = statement_scope(order)
            return [scope], 'NOT_ACCESSIBLE'
        if (not line or not order or order.get('id') != self.order or line.get('line_id') != self.line
                or not self.purchased or line.get('sku') != self.purchased):
            return [], 'NEEDS_OBJECT'
        garment = self.field=='dimensions' and self.target and line.get('category')=='apparel'
        if garment and self.attribute not in (None,'chest_cm'):
            return [],'NOT_ACCESSIBLE'
        records, state = fetch(store, order, line, self.field, self.target)
        if garment and any(r.get('tool')!='get_garment_measurements' for r in records):
            return [],'UNKNOWN'
        if (garment or self.field=='price') and records:
            options=order.get('line_services',{}).get(self.line,{}).get('availability_records')
            if options is not None:
                matches=[o['sku'] for o in options if o['variant']==self.target]
                if len(matches)!=1 or any(r.get('sku')!=matches[0] for r in records):
                    return [],'UNKNOWN'
        if self.field == 'postage':
            records = [f for f in available if f.get('tool') == 'get_return_postage' and self.accepts(f)]
            if records:
                state = 'UNKNOWN' if 'postage_payer' in records[0].get('unverified', []) else 'FOUND'
        if not all(self.accepts(f) for f in records) or state == 'FOUND' and not records:
            return [], 'UNKNOWN'
        return records, state


def exchange_sources(decision,facts,order):
    """Keep customer context for inventory checks and cards even when no new issue or limit was extracted."""
    if not order or decision.get('bound_order')!=order:
        return []
    state=decision.get('v4') or {}
    plan=decision.get('service_plan') or {}
    copies=plan.get('active_action_copy',[])
    intent=decision.get('intent') or {}
    sources=[]
    for i,f in enumerate(facts):
        line=f.get('line_id')
        if not line or f.get('order_id')!=order:
            continue
        if f.get('tool') in ('check_inventory','check_exchange_inventory'):
            size=f.get('variant')
            if not size or not any(q.get('property')=='stock' and q.get('line')==line
                and q.get('target')==size and i in q.get('facts',[]) for q in decision.get('question_reads',[])):
                continue
            kind='stock'
        elif (f.get('tool')=='service_capability' and f['value'] in copies
              and 'exchange_entry' in state.get('actions',[]) and f.get('exchange_basis')):
            basis=f['exchange_basis']
            size=basis['target']
            if f['value']=='exchange_confirmation_available' and decision.get('route')=='confirm':
                if (not size or not basis.get('sku') or basis.get('difference_cents')!=0
                        or intent.get('service_kind')!='exchange' or intent.get('line_id')!=line
                        or intent.get('size')!=size or intent.get('reservation_offer',size)!=size
                        or intent!=plan.get('action_scope')):
                    continue
                kind='entry'
            elif f['value']=='exchange_confirmation_unavailable' and decision.get('route')=='direct':
                kind='unavailable'
            else:
                continue
        else:
            continue
        sources.append(dict(kind=kind,line=line,target=size,index=i,sha=digest(f)))
    return sources


def read_index(plan):
    """Bind the final revision, discard obsolete operations and avoid repeat lookups within a turn."""
    current = {}
    for row, line, need in plan._reads:
        link = row.event
        if row.state == 'current' or link.get('clarified_turn') == plan._delta['turn']:
            uid = link['task_id']
            prior=None
            if link.get('attribute_from'):
                prior=next((p.event for p in plan._records if p.event['task_id']==link['attribute_from']),None)
            request = Request.for_event(link,prior)
            if uid not in current or current[uid][0] != request or (line and line.get('line_id') != (current[uid][1] or {}).get('line_id')):
                current[uid] = (request, line, [])
            if need.quote not in current[uid][2]:
                current[uid][2].append(need.quote)
            for part in link.get('refinements', ()):
                span = part['evidence']
                if (span['turn'] == plan._delta['turn'] and span in link['mentions']
                        and request.field == part['property'] and request.target == part['target']
                        and span['quote'] not in current[uid][2]):
                    current[uid][2].append(span['quote'])
    return current


def false_absence(text, tasks):
    """An unrelated successful read cannot be used as evidence of absence on this task."""
    return (tasks and all(t.get('state') in ('NOT_QUERIED', 'NEEDS_OBJECT', 'NOT_ACCESSIBLE')
            and t.get('kind') == 'inquiry' for t in tasks) and ABSENCE.search(text))


def policy_group(state, facts, reads):
    """Only a complete, unqualified duration comparison can be answered without prose inference."""
    tasks = state['tasks']
    if (len(tasks) != 2 or len(reads) != len(tasks) or len(facts) != len(tasks)
            or state['actions'] or set(t['field'] for t in tasks) != set(operations.ACTIONS)
            or any(c['action'] != 'pause' for c in state['choices'])
            or any(s not in [c['evidence'] for c in state['choices']] for s in state['limits'])):
        return
    if not operations.simple_comparison(state['texts'][-1]):
        return
    return period_proof(tasks, facts, reads)


def period_proof(tasks,facts,reads,order=None):
    """Validate the two amounts independently of the renderer and claimed answer."""
    tasks=[t for t in tasks if t.get('field') in operations.ACTIONS]
    if len(tasks)!=2 or {t['field'] for t in tasks}!=set(operations.ACTIONS):
        return
    sources=[r for r in reads if r.get('property') in operations.ACTIONS]
    if len(sources)!=2 or any(not r.get('concern_id') for r in sources):
        return
    by_uid = {r['concern_id']: r for r in sources}
    anchors, values, proofs = set(), {}, []
    for task in tasks:
        read = by_uid.get(task.get('task'))
        w = task.get('window')
        if (not read or not w or task['kind'] != 'inquiry' or task['change'] != 'none'
                or task['target'] or task.get('customer_material') or task.get('condition_check')
                or task.get('update') or task.get('title') or w.get('month_end')
                or read['state'] != 'FOUND' or read['facts'] != task['facts'] or len(task['facts']) != 1
                or read['property'] != task['field'] or read['property'] != w['action']):
            return
        idx, = read['facts']
        if type(idx) is not int or not 0 <= idx < len(facts):
            return
        f = facts[idx]
        # When validating an old draft, the authorized order can supply missing
        # timing metadata. Never relax the direct-render proof or overwrite a mismatch.
        if order:
            lid=read['line']
            rule=((order.get('line_services') or {}).get(lid) or {}).get('policy') or {}
            if (f.get('order_id')!=order.get('id') or not rule or f.get('policy_id')!=rule.get('id')
                    or not any(l['line_id']==lid and l['sku']==read.get('sku') for l in order['line_items'])
                    or rule.get(task['field']+'_days')!=w.get('days')):
                return
            if 'basis' not in w and 'window_basis' not in f and 'policy_days' not in f and w.get('statement')==f.get('text'):
                from src.application.relay_v4_context import delivery_basis
                f=dict(f)
                delivery_basis(f,rule,task['field'])
                w=dict(w,basis=f.get('window_basis'))
        if (w.get('basis')!='delivery' or f.get('tool') != 'check_policy' or f.get('value') != 'within_window'
                or f.get('policy_action') != w['action'] or f.get('window_basis') != 'delivery'
                or f.get('policy_days') != w['days'] or type(w['days']) is not int or w['days'] <= 0
                or read['line'] != f.get('line_id')):
            return
        anchors.add((f.get('order_id'), f.get('line_id'), read.get('sku'), f.get('policy_id'), f.get('as_of')))
        values[w['action']] = w['days']
        proofs.append(dict(id=task['id'], task=task['task'], index=idx, sha=digest(f)))
    if len(anchors) != 1 or not all(next(iter(anchors))) or len(by_uid) != len(tasks):
        return
    return dict(kind='review_periods', days=values, proof=proofs, anchor=list(next(iter(anchors))))


def compose(group, locale):
    r, e = group['days']['return'], group['days']['exchange']
    if locale == 'zh':
        span = f'退货和换货的申请期限都是签收后 {r} 天' if r == e else f'从签收起，退货可在 {r} 天内申请，换货可在 {e} 天内申请'
        return span + '。目前两项都在期限内，能否办理还需核对商品情况。'
    def duration(n):
        return f"{n} day" if n == 1 else f"{n} days"
    span = (f'You have {duration(r)} from delivery to request either a return or an exchange.' if r == e else
            f'From delivery, you have {duration(r)} to request a return and {duration(e)} to request an exchange.')
    return span + ' You’re still within both windows. Approval depends on an item check.'


def answer_field(task, route, facts, order, locale):
    """Render one labelled read from its exact evidence. No inference from the writer's wording."""
    from src.application.relay_v4_bindings import price_text
    field, target = task.get('field'), task.get('target')
    if (field not in ('price', 'dimensions') or task.get('kind') != 'inquiry'
            or not target or not order or route.get('bound_order') != order.get('id')
            or task.get('qualifiers') or task.get('reason') or task.get('condition_check')
            or task.get('authority') or task.get('replaces') or task.get('update')
            or task.get('change') != 'none' or not task.get('task')):
        return
    matches = [r for r in route.get('question_reads', []) if r.get('concern_id') == task['task']]
    if len(matches) != 1:
        return
    read = matches[0]
    if (read.get('property') != field or any(task[k] != read.get(k) for k in ('facts', 'target', 'state'))
            or read.get('qualifiers')):
        return
    lines = [l for l in order['line_items'] if l['line_id'] == read.get('line') and l['sku'] == read.get('sku')]
    if len(lines) != 1 or lines[0].get('category') != 'apparel':
        return
    line = lines[0]
    if field == 'dimensions':
        if read.get('attribute') == 'unsupported' and task['state'] == 'NOT_ACCESSIBLE' and not task['facts']:
            from src.application.relay_v4_context import OTHER_MEASURE
            keys = set(OTHER_MEASURE.findall(read.get('question', '')))
            name = keys.pop() if len(keys) == 1 else ''
            if locale == 'zh':
                key = name if len(name) >= 2 and not name.isascii() else '这项尺寸'
                return f'我这边无法查询 {target} 码的{key}。您可以请店员帮忙实测一下。'
            key = name if name and name.isascii() else 'requested'
            return f'I can’t access the {key} measurement for size {target}. You could ask the shop to measure it for you.'
        state=route.get('v4') or {}
        if (read.get('attribute')!='chest_cm' or not read.get('record_sha')
                or not scalar_request(state,route,facts)
                or re.search(r'\d|比较|相比|比.{1,8}[大小]|合身|适合|能穿|合适|换成|'
                             r'\b(?:fit|suit|tighter|looser|more|less|than|between|in inches)\b',
                             state['texts'][0],re.I)):
            return
    if task['state'] != 'FOUND' or len(task['facts']) != 1:
        return
    idx, = task['facts']
    if type(idx) is not int or not 0 <= idx < len(facts):
        return
    record = facts[idx]
    request = Request(order['id'], line['line_id'], line['sku'], field, target)
    scope = record.get('evidence_scope', {})
    values = scope.get('fields', {})
    base, option = values.get('ordered_price_cents'), values.get('target_price_cents')
    options = order.get('line_services', {}).get(line['line_id'], {}).get('availability_records', [])
    refs = record.get('record_ids', [])
    if (not request.accepts(record) or record.get('ordered_variant') != line.get('variant') or not line.get('variant')
            or not record.get('sku') or [v['sku'] for v in options if v['variant'] == target] != [record['sku']]):
        return
    if field=='dimensions':
        if (record.get('tool')!='get_garment_measurements' or refs!=[record['sku']]
                or type(record.get('chest_cm')) is not int or record['chest_cm']<=0
                or read['record_sha']!=digest(record)):
            return
        from src.application.relay_exchange import garment_measurement
        verified=garment_measurement(order,line,target,dict(target_sku=record['sku'],chest_cm=record['chest_cm']))
        if all(verified[k]==record.get(k) for k in ('text','text_en')):
            return verified['text'] if locale=='zh' else verified['text_en']
        return
    if (scope.get('state') != 'SUPPORTED'
            or refs != scope.get('refs') or len(refs) != 3 or refs[1:] != [line['sku'], record['sku']]
            or type(base) is not int or type(option) is not int or min(base, option) < 0
            or base != line.get('price_cents') or values.get('same_item_price') is not (option == base)):
        return
    zh, en = price_text(line['variant'], target, option - base)
    if (zh, en) == (record.get('text'), record.get('text_en')):
        return zh if locale == 'zh' else en


def scalar_request(state,route,facts):
    return (len(state.get('tasks') or [])==1 and len(facts)==1 and not state.get('actions')
            and not state.get('limits') and not state.get('choices') and not state.get('changed')
            and state.get('turn')==1 and len(state.get('texts') or [])==1
            and route.get('route')=='direct' and not route.get('intent')
            and not (route.get('service_plan') or {}).get('active_action_copy'))


def single_option(route, facts, locale, order, fields=('price','dimensions')):
    state = route.get('v4') or {}
    if not scalar_request(state,route,facts):
        return
    task, = state['tasks']
    if (task.get('field') in fields and task.get('state')=='FOUND'
            and (answer:=answer_field(task,route,facts,order,locale))):
        return f"[{task['id']}] {answer}"


def comparison_only(route, facts, locale, order):
    return single_option(route,facts,locale,order,('price',))


# Display an ordered scalar only for a matching dimension, never infer a
# physical descriptor (e.g. shape, height, fit) from the customer's preference.
VARIANT_DIMENSIONS=(
    (re.compile(r'\b(?:capacity|volume)\b|容量|容积',re.I),re.compile(r'\d+(?:\.\d+)?\s*(?:ml|cl|l|毫升|升)',re.I)),
    (re.compile(r'\b(?:thickness|how thick)\b|多厚|厚度',re.I),re.compile(r'\d+(?:\.\d+)?\s*(?:mm|毫米)',re.I)),
)


def purchased_quantity(state,reads,facts):
    """A purchased amount is an observation about one order line, never a fit decision."""
    tasks=state['tasks']
    if (len(tasks)!=1 or len(reads)!=1 or state['actions'] or state.get('choices')
            or not state.get('texts') or state.get('changed') or not facts):
        return
    task,read=tasks[0],reads[0]
    if (task['kind']!='inquiry' or task['field'] not in ('spec','ordered','dimensions')
            or task.get('change')!='none' or task.get('target') or task.get('title')
            or task.get('reason') or task.get('qualifiers') or task.get('detail')
            or task['task']!=read.get('concern_id') or read.get('property')!=task['field']
            or task['state'] not in ('FOUND','RECORD_READ') or read.get('state')!=task['state']
            or task['facts']!=read['facts'] or set(task['facts'])!=set(range(len(facts)))):
        return
    evidence=[i for i,f in enumerate(facts) if f.get('tool')=='get_order']
    if len(evidence)!=1 or any(f.get('tool') not in ('get_order','get_product') for f in facts):
        return
    record=facts[evidence[0]]
    sku=read.get('sku')
    value=record.get('ordered_variant')
    if (not sku or not value or record.get('sku')!=sku or not read.get('line')
            or not record.get('order_id') or record.get('value')!='verified'
            or any(f.get('order_id')!=record['order_id'] or f.get('line_id')!=read['line'] for f in facts)):
        return
    # Only verbatim customer preferences may coexist with this simple read.
    if any(s not in state.get('product_preferences',()) for s in state.get('limits',())):
        return
    q=read['question']
    text=state['texts'][-1]
    if (q not in text or not any(p.search(q) and u.fullmatch(value) for p,u in VARIANT_DIMENSIONS)
            or not re.search(r'多少|多大|多厚|几|什么|哪|\b(?:what|which|how)\b',text,re.I)
            or len(re.findall('[？?]',text))!=1 or re.search(
                r'\d|单位|换算|比较|适合|是否|或者|如果|能否|多少升|英寸|比.{0,6}[厚薄大小]|'
                r'\b(?:and|but|or|if|inches|convert|fit|suitable|bigger|than|instead|confirm whether|in (?:milli)?lit\w+)\b',text,re.I)):
        return
    return dict(kind='purchased_quantity',anchor=[record['order_id'],read['line'],sku],
                value=value,sha=digest(record),task=task['task'],id=task['id'])


def quantity_reply(route,facts,locale,order):
    state=route.get('v4') or {}
    proof=state.get('purchased_quantity')
    if (not proof or not order or route.get('route')!='direct' or route.get('intent')
            or (route.get('service_plan') or {}).get('active_action_copy')
            or proof!=purchased_quantity(state,route['question_reads'],facts)):
        return
    oid,lid,sku=proof['anchor']
    value=proof['value']
    matches=[l for l in order['line_items'] if l['line_id']==lid]
    if (oid!=order.get('id') or oid!=route.get('bound_order') or len(matches)!=1
            or matches[0]['sku']!=sku or matches[0]['variant']!=value):
        return
    from src.application.relay_service import PRODUCT_EN
    line=matches[0]
    name=line.get('name') if locale=='zh' else PRODUCT_EN.get(line.get('product_id'))
    msg=(f"您订的{name or '这件商品'}是 {value}。" if locale=='zh' else
         f"The {name or 'item'} on your order is the {value} version.")
    return f"[{proof['id']}] "+msg


def review_with_limit(route, facts, locale, order):
    """If the only open question is about photos, respect declined reenactment without repeating it."""
    from src.application.relay_v4_grounding import REFUSED_STEP, PHOTO_SUBJECT
    from src.application.relay_events import VIDEO, RESTART
    from src.application.relay_v4_terms import MATERIAL
    state=route.get('v4') or {}
    if (not order or order.get('entry')=='closed' or route.get('bound_order')!=order['id']
            or route.get('route')!='direct' or route.get('intent') or state.get('actions')
            or (route.get('service_plan') or {}).get('active_action_copy')
            or len(state.get('tasks',[]))!=1 or len(state.get('limits',[]))!=1
            or not state.get('texts') or state.get('turn')!=len(state['texts']) or len(facts)!=1
            or len(route.get('question_reads',[]))!=1):
        return
    task,=state['tasks']
    r,=route['question_reads']
    bound,=state['limits']
    quote=bound.get('quote','')
    text=state['texts'][-1]
    if (bound.get('turn')!=state['turn'] or text[bound['start']:bound['end']]!=quote
            or not REFUSED_STEP.fullmatch(quote) or not (VIDEO.search(quote) or RESTART.search(quote))
            or task.get('field')!='evidence' or task.get('kind')!='inquiry'
            or task.get('customer_material') or task.get('change')!='none' or task.get('qualifiers')
            or task.get('task')!=r.get('concern_id') or r.get('property')!='evidence'
            or not (task.get('facts')==r.get('facts')==[0] and r.get('state')==task.get('state')=='FOUND')
            or not PHOTO_SUBJECT.search(r.get('question',''))):
        return
    f,=facts
    lid=r.get('line')
    line=next((l for l in order['line_items'] if l['line_id']==lid and l['sku']==r.get('sku')),None)
    policy=(order.get('line_services',{}).get(lid) or {}).get('policy') or {}
    hint=policy.get('evidence_hint')
    if (not line or not hint or hint not in MATERIAL or hint!=task.get('hint')
            or f.get('tool')!='get_policy' or f.get('order_id')!=order['id'] or f.get('line_id')!=lid
            or f.get('field')!='evidence_hint' or f.get('lookup_state')!='FOUND'
            or not policy.get('id') or f.get('policy_id')!=policy['id']):
        return
    answer=(f'请勿为了取证重现故障。核查{line["name"]}时可参考{hint}，材料是否足够仍需客服核实。'
            if locale=='zh' else f'Do not recreate the fault for a recording. For the review, the guidance suggests {MATERIAL[hint]}. Staff still need to assess whether that is sufficient.')
    return f"[{task['id']}] {answer}"


def planned_reply(route, facts, locale, order):
    state = route.get('v4') or {}
    proposal = state.get('verified_answer')
    if (not proposal or not order or route.get('route') != 'direct' or route.get('intent')
            or (route.get('service_plan') or {}).get('active_action_copy')
            or proposal != policy_group(state, facts, route['question_reads'])):
        return
    oid, lid, sku, policy, _ = proposal['anchor']
    if oid != order.get('id') or not any(x['line_id'] == lid and x['sku'] == sku for x in order['line_items']):
        return
    service = order['line_services'][lid]
    rule = service.get('policy') or {}
    if (rule.get('id') != policy or order.get('entry') == 'closed' or type(service['days_from_delivery']) is not int
            or any(rule.get(a + '_days') != days or not 0 <= service['days_from_delivery'] <= days
                   for a, days in proposal['days'].items())):
        return
    ids = ','.join(str(p['id']) for p in proposal['proof'])
    return f'[{ids}] ' + compose(proposal, locale)


def requested_detail(task, query):
    """The attribute is narrower than the tool's description. A verification source is not a lookup result."""
    if task['kind'] != 'inquiry' or task['state'] != 'RECORD_READ':
        return
    from src.application import relay_v4_scope as scope
    if task.get('document'):
        fields = {'print_size':'print size', 'edition':'large-print edition availability', 'illustrations':'illustrations'}
        gaps = [v for k,v in fields.items() if k in task['document']]
        if gaps:
            attribute = ' and '.join(gaps)
            check = ('inspect the enclosed guide' if gaps == ['illustrations'] else
                     'ask shop staff to check ' + attribute + (' on a physical copy of the guide' if 'print_size' in task['document'] else ''))
            return dict(attribute=attribute, state='UNKNOWN', check=check)
    if task.get('measurement_scope') or task.get('linear_dimensions'):
        return dict(attribute='requested measurements', state='UNKNOWN', check='ask staff to measure the requested item')
    if task.get('unverified_heat'):
        return dict(attribute='wash temperature', state='UNKNOWN', check='check the care label')
    if task['field'] == 'material':
        # Reuse the same distinction used when linking refinements across turns. No
        # "missing" claim follows from the query words or from a generic catalogue hit.
        if scope.GRADE.search(query):
            return dict(attribute='material grade', state='DESCRIPTION_ONLY', check='ask staff to verify the grade in the manufacturer specifications')
        if scope.PROPORTION.search(query) and task.get('scope') != 'explicit_blend':
            return dict(attribute='material proportion', state='DESCRIPTION_ONLY', check='check the percentage on the composition label')


def response_units(state, facts, route):
    """Share a reply to adjacent questions with identical scoped evidence. Never merge the underlying tasks."""
    tasks = state.get('tasks', ())
    if (route.get('route') != 'direct' or route.get('intent') or state.get('actions')
            or (route.get('service_plan') or {}).get('active_action_copy') or not facts
            or any(f.get('tool') not in ('get_product', 'get_order') for f in facts)):
        return
    units = []
    previous = None
    used = set()
    for t in tasks:
        if (t.get('replaces') or t.get('change') != 'none' or t.get('update') or t.get('customer_material')
                or t.get('condition_check') or t.get('authority') or t.get('reason')):
            return
        # The proof can answer a read even when the customer also objects.
        # An evidentiary boundary on an unasked field is not a missing answer.
        if (t.get('field') == 'ordered' and t.get('state') == 'FOUND'
                and t.get('purchase_check') and t.get('parcel') == 'NOT_QUERIED'):
            indices = t.get('facts', [])
            if len(indices) != 1 or type(indices[0]) is not int or not 0 <= indices[0] < len(facts):
                return
            record = facts[indices[0]]
            scope = record.get('evidence_scope', {})
            items = scope.get('fields', {}).get('items', [])
            if (not record.get('order_id') or record.get('order_id') != route.get('bound_order')
                    or record.get('tool') != 'get_order' or scope.get('state') != 'SUPPORTED'
                    or scope.get('limits', {}).get('actual_parcel_contents') != 'NOT_QUERIED'
                    or len(items) != 1 or not record.get('ordered_variant')
                    or items[0].get('variant') != record['ordered_variant']
                    or any(not record.get(k) or items[0].get(k) != record[k] for k in ('line_id','sku'))):
                return
            used.update(indices)
            units.append(dict(ids=[t['id']], purpose='answer from purchase', facts=list(indices)))
            previous = None
            continue
        if t['kind'] != 'inquiry':
            if t.get('facts') or t.get('state') != 'NOT_QUERIED':
                return
            units.append(dict(ids=[t['id']], purpose='acknowledge', facts=[]))
            previous = None
            continue
        indices = t['facts']
        if not indices or t['state'] not in ('FOUND', 'RECORD_READ'):
            return
        if any(not isinstance(i, int) or not 0 <= i < len(facts) for i in indices):
            return
        scope = {(facts[i].get('order_id'), facts[i].get('line_id')) for i in indices}
        if len(scope) != 1 or None in next(iter(scope)):
            return
        used.update(indices)
        key = (tuple(indices), t.get('object'), t.get('target'), t['state'])
        if key == previous:
            units[-1]['ids'].append(t['id'])
        else:
            units.append(dict(ids=[t['id']], purpose='answer', facts=list(indices)))
        previous = key
    if used == set(range(len(facts))):
        return units


def shared_reply(state):
    """Multiple questions need local evidence even if their records differ.
    A single read without a narrower verification keeps the original wording and checks.
    """
    if not state.get('response_units'):
        return False
    reads = [task for task in state['tasks'] if task.get('facts')]
    return len(reads) > 1 or any(task.get('detail') or task.get('parcel') for task in reads)


def writer_units(state, records):
    """Expose each source only beside its questions. Keep qualifiers and the original question on refinements."""
    by_id = {t['id']:t for t in state['tasks']}
    for unit in state['response_units']:
        needs, checks = [], []
        for i in unit['ids']:
            task = by_id[i]
            item = {k:v for k,v in task.items() if k not in ('task','id','facts','change','replaces','scope')}
            if unit['purpose']=='answer from purchase':
                item = {k:v for k,v in item.items() if k not in ('parcel','original','response')}
                item['scope'] = 'purchase only, no verification of delivery'
            detail = item.pop('detail', None)
            if detail:
                item['requested_attribute'] = detail['attribute']
                if detail['check'] not in checks:
                    checks.append(detail['check'])
            needs.append(item)
        part = dict(mark='['+','.join(map(str,unit['ids']))+']', purpose=unit['purpose'], requests=needs,
                    evidence=[records[str(j)] for j in unit['facts']])
        if unit['purpose']=='answer from purchase':
            part['evidence'] = [{k:v for k,v in row.items() if k in ('line_id','ordered_variant','units')}
                                for row in part['evidence']]
        if checks:
            part.update(purpose='answer and resolve any requested gaps',
                        required_if_unstated=dict(state_the_gap=True, actor='customer', agent_can_contact_staff=False,
                                                  offer_once_for_this_part=checks))
        yield part


def covers(units, parts):
    """Numbers are a delivery link only. They establish neither correctness nor resolution."""
    required = {n for unit in units for n in unit['ids']}
    marked = {n for ids, body in parts if body for n in ids if n}
    return required == marked
