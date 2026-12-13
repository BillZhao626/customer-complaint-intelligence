"""Select a thread-local retail task from current customer evidence and its prior binding."""
import re

from src.application import relay_service as service

RETURN_TASKS = {"refund_status", "return_status", "return_method"}
PATTERNS = {
    "refund_status": r"退款|退的钱|退到哪|\brefund\b|money back",
    "complaint_status": r"投诉|预约|\bcomplaint\b|\bappointment\b",
    "return_method": r"面单|取件地址|return label|prepaid label|\bpickup\b|\bcollect (?:it|the parcel)\b",
    "return_status": r"退货进度|退件.{0,8}(?:到了|收到)|(?:my|the) return.{0,30}(?:shows open|what.s happened)|what.s happened with",
    "order": r"实际.{0,6}(?:买|选)|what I (?:actually )?ordered|order lists|which colou?r did I",
    "inventory": r"库存|有货|还有吗|\b(?:stock|in stock)\b",
    "product": r"怎么洗|清洁|分开洗|洗碗机|洗衣机|滤篮|电源线|filter basket|unplug|USB-C|dishwasher|wash separately",
    "delivery": r"物流进度|运单|发到哪|where.{0,14}(?:scan|parcel)|last (?:update|scan)|another parcel|scan says.{0,25}delivered",
}
CONTINUE = re.compile(
    r"那家|那条|那笔|这个|还是|接着|改帮|先知道|还会|盖子|另外|原问题|"
    r"\b(?:still|their|that one|instead|it|there|the same|one correction)\b", re.I)
PART = re.compile(r"杯盖|盒盖|盖子|filter basket|USB-C (?:power )?lead|lid", re.I)
COMPONENT_EXCHANGE = re.compile(r"(?:杯盖|盒盖|filter basket).{0,20}(?:能不能换|能否换|换一个|单换)|"
                               r"(?:换|核查?).{0,10}(?:杯盖|盒盖)|can.{0,15}replace.{0,12}(?:lid|basket)", re.I)
ACTION = r"退|换|改|动|另开|开单|处理|留货|重寄|查|接电话|return|exchange|change|open|replace|send|hold|call|check"
EXCLUSION = re.compile(
    rf"(?:别|不要|不用|先别|没要|不方便|接不了).{{0,32}}(?:{ACTION})"
    rf"|(?:don't|don’t|do not|let.s not|can.t|no need to).{{0,35}}(?:{ACTION})"
    r"|(?:只(?:问|查|核|想知道|想问)|仅(?:核对|查询)).{0,44}"
    r"|(?:回这边|回这里|回邮件)|(?:我想留着|我会留着|I.ll keep|I.m keeping)[^。.!?]{0,42}"
    r"|(?:not (?:the|a) |rather than |before (?:I|you) |if (?:I|you) )[^。.!?]{2,48}", re.I)
CLAUSES = re.compile(r"[^。！？.!?；;，,\n]+")
WITHDRAW_DELIVERY = re.compile(r"物流.{0,8}(?:不用|别)再?查|(?:don.t|do not) open (?:a |the )?delivery case", re.I)
OUTCOME_ONLY = re.compile(r"先(?:只)?(?:看看|知道|问)|只想知道|只核|别.{0,12}(?:改|处理|另开)|"
                          r"don.t|do not|before I|let.s not|I.ll keep|I.m keeping", re.I)
LOCATIONS = {
    "NORTH": r"北站(?:店)?|\bnorth station\b",
    "WEST": r"西门店|\bwest(?: gate)? (?:shop|store|counter)\b",
    "RIVER": r"滨河店|\briverside (?:shop|store|counter)\b",
    "ONLINE": r"网店|线上|\bonline\b",
}
ITEM_WORDS = {"背包": "PACK", "杯盖": "MUG", "杯身": "MUG", "餐盒": "GLASS", "玻璃盒": "GLASS",
              "椅子": "CHAIR", "台灯": "LAMP", "瑜伽垫": "MAT", "tote": "BAG", "lamp": "LAMP", "mat": "MAT"}


def mentions(text, line):
    return service.names_line(text, line) or any(
        product == line["product_id"] and re.search(rf"(?<![A-Za-z]){word}(?![A-Za-z])", text, re.I)
        for word, product in ITEM_WORDS.items()
    )


def uses(text, pattern):
    return re.search(pattern, text, re.I) is not None


def identify_kind(current, prior, location):
    if COMPONENT_EXCHANGE.search(current):
        return "component_exchange"
    for kind, pattern in PATTERNS.items():
        if kind == "inventory" and location and (uses(current, r"改帮|查|看|\bdo you have\b") or uses(current, r"还有")):
            return kind
        if uses(current, pattern) and not (kind == "delivery" and WITHDRAW_DELIVERY.search(current)):
            return kind
    if prior and (CONTINUE.search(current) or location):
        if prior == "delivery" and WITHDRAW_DELIVERY.search(current):
            return None
        return prior
    return None


def location_in(text):
    sites = [(m.start(), site) for site, pattern in LOCATIONS.items() if site != "ONLINE"
             for m in re.finditer(pattern, text, re.I)]
    if sites:
        return max(sites)[1]
    return "ONLINE" if uses(text, LOCATIONS["ONLINE"]) else None


def line_in(current, order, prior_id, retain):
    if not order:
        return None
    lines = order["line_items"]
    component = COMPONENT_EXCHANGE.search(current)
    focused = re.split(r"\b(?:but|though|only)\b|不过|但是|只(?:查|核|问|等)", current, flags=re.I)[-1]
    parts = (component.group(), focused, current) if component else (focused, current)
    for text in dict.fromkeys(parts):
        found = [
            line for line in lines
            if any(mentions(clause.strip(), line) and not uses(clause, r"不用|没要|好好的|想留|keeping|don.t send|came yesterday|turned up")
                   for clause in CLAUSES.findall(text))
        ]
        if len(found) == 1:
            return found[0]
        if len(found) > 1:
            return None
    if retain and prior_id is not None:
        return next((line for line in lines if line["line_id"] == prior_id), None)
    return lines[0] if len(lines) == 1 else None


def infer_task(order, current, prior, sequence, plan=None, *, line_selector=line_in, kind_hint=None):
    if not prior or prior["order_id"] != (order["id"] if order else None):
        prior = {}
    location = location_in(current)
    # An online order mentioned beside branch stock is background.
    if location == "ONLINE" and prior.get("location") and not uses(current, r"网店.{0,8}(?:有货|库存)|online stock"):
        location = None
    kind = kind_hint or identify_kind(current, prior.get("kind"), location)
    needs = [n for n in plan.needs if n.mode != "declined"] if plan else []
    # Carry a same-kind elliptical task only while there is customer evidence for it.
    if not kind_hint and needs and (kind is None or (kind == prior.get("kind") and not uses(current, PATTERNS.get(kind, r"(?!x)x"))
                                   and not CONTINUE.search(current))):
        kind = needs[0].kind if len({n.kind for n in needs}) == 1 else kind
    retain = bool(prior and kind and (kind == prior["kind"] or CONTINUE.search(current)))
    line = line_selector(current, order, prior.get("line_id"), retain)
    if line is None and order:
        candidates = {l["line_id"] for n in needs if n.kind == kind and n.item
                      for l in order["line_items"] if not n.separate and mentions(n.item, l)}
        if len(candidates) == 1:
            line = next(l for l in order["line_items"] if l["line_id"] in candidates)
    line_id = line["line_id"] if line else None
    same = bool(kind and kind == prior.get("kind") and line_id == prior.get("line_id"))
    prior_binding = (same and retain) or (kind in RETURN_TASKS and prior.get("kind") in RETURN_TASKS
                                        and line_id == prior.get("line_id"))
    restrictions = [part.strip() for part in CLAUSES.findall(current) if EXCLUSION.search(part)]
    if prior_binding and not uses(current, r"撤回(?:刚才|之前)的(?:限制|条件)|不再有(?:任何)?(?:限制|条件)|"
                                              r"ignore (?:my|the) (?:earlier|previous) (?:restriction|condition)"):
        restrictions = list(dict.fromkeys([*prior.get("restrictions", []), *restrictions]))
    reversals = ((r"可以(?:给我)?(?:打电话|回电)|you can call me", r"电话|回电|call"),
                 (r"现在可以.{0,8}(?:改|换).{0,6}(?:卡|收款)|go ahead and change the payment", r"收款|支付|payment"),
                 (r"现在可以.{0,8}改.{0,6}地址|go ahead and change the address", r"地址|address"))
    for permission, topic in reversals:
        if uses(current, permission):
            restrictions = [phrase for phrase in restrictions if phrase in current or not uses(phrase, topic)]
    conditions = [part.strip() for part in CLAUSES.findall(current)
                  if uses(part, r"如果|只要|前提|除非|\b(?:if|unless|before)\b")]
    if prior_binding and not conditions:
        conditions = prior.get("conditions", [])
    evidence = (prior.get("evidence", [])[-1:] if prior_binding else []) + [
        dict(turn=sequence, quote=current)]
    variant = ""
    if kind == "inventory" and line:
        variants = order["line_services"][line_id]["availability_records"]
        for item in variants:
            value = item["variant"]
            alias = service.VARIANT_EN.get(value, value)
            if uses(current, rf"(?<![A-Za-z0-9])(?:{re.escape(value)}|{re.escape(alias)})(?![A-Za-z0-9])"):
                variant = value
                break
    part = PART.search(current)
    transition = "start"
    if prior:
        transition = "continue" if same else ("switch" if kind else "unset")
        if same and (restrictions or conditions or location):
            transition = "update"
        if prior.get("kind") == "delivery" and WITHDRAW_DELIVERY.search(current):
            transition = "withdraw_and_switch" if kind else "withdraw"
            if line_id is None:
                line_id = prior["line_id"]
    return dict(order_id=order["id"] if order else None, line_id=line_id, kind=kind,
                return_id=prior.get("return_id") if prior_binding else None,
                location=location or (prior.get("location") if same else None),
                variant=variant or (prior.get("variant", "") if same else ""),
                part=part.group() if part else (prior.get("part", "") if same else ""),
                restrictions=restrictions[-6:], conditions=conditions[-4:], evidence=evidence,
                transition=transition, authorization="read_only")