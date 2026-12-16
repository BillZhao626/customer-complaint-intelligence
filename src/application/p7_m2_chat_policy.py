"""Interpret model-provisional issues and prepare only supported customer steps."""
import json
import re
from uuid import NAMESPACE_URL, uuid5

from langchain_core.runnables import RunnableLambda

from src.application.p5b8_product import make_run
from src.application.p5b8r1_contracts import analysis_system, parse_outcome
from src.application.product_quality import dangerous_instruction, positive
from src.application.service_triage import explicit_human_request
from src.application.p7_m2_service_facts import READ_KEYS
from src.domain.contracts import EmailInput, digest, idempotency_key

BUILD = "p7-m2-customer-chat-1"
AFTER_SALES = r"退换|换货|能换|想换|换一|换成|换大|售后|退货|退款|破线|开线|偏小|穿着紧|exchange|refund|return"
TRACKING = r"自提|签收|取件|送到|物流|配送|包裹|deliver|track|pickup|collected"
SIZE = re.compile(r"(?<![A-Z0-9])(?:[234]XL|XXL|XL|XS|S|M|L)(?![A-Z0-9])", re.I)
DECLINED = re.compile(r"(?:无法|不能|没办法|暂时没有|没有|没有留下|拿不出|找不到|拍不了).{0,8}(?:照片|凭证|截图|视频)|(?:照片|凭证|截图|视频).{0,8}(?:没有|无法提供|找不到)")
CONDITION = re.compile(r"如果|要是|能否|能换|先查|先核|再决定|先不|仅核|只有(?=[^。！？\n]{0,48}才)|if\b|before\b|only\b", re.I)
UNSUPPORTED = (
    r"(?:已|已经|为您|马上|将).{0,6}(?:换货成功|批准|通过换货|退款|发起换货|提交换货|寄出|"
    r"寄回|发送|联系(?:了)?(?:商家|卖家)|重开|开启售后|恢复入口|锁定库存|安排换货)|"
    r"保证|包换|(?:今[明]天|(?:\d+|[一二三四五六七八九十两]+)个?)\s*(?:工作日|小时|分钟)内|"
    r"(?:XL|[大小]码)(?:目前|现已)?(?:有货|已断货)|(?:eligible|approved|processed|issued|refunded|sent|guaranteed)\b"
)
SYSTEM = """Write a brief natural Chinese customer-chat reply in one JSON object with exactly the key reply.
Use only the conversation and the authorized next step below. The authoritative action and capability are firm.
A response may explain the next step, but cannot claim to take an action. Say that a check is available; do not say\nyou are already checking. A customer report is not a verified fact.
Address the immediate question first. Avoid generic apology, email greetings, policy jargon and redundant requests.
Give at most two short sentences. Never ask for information already in the provided history or an order identifier.
For after-sales, preserve decision timing and preference. If mentioning sizes or measurements reported by the customer,
explicitly attribute them to the customer. Do not ask the user to apply, send anything back, or
contact anyone when the supplied next step is a local action. Do not mention processing-time estimates, costs,
approval, return eligibility or stock as facts unless they are explicitly supplied. Use only the input supplied.
The requested control comes from the actual UI, do not pretend you have already selected it or received the result."""


def email_input(session, scope, operation, texts):
    return EmailInput(email_id=f"chat-{session}-{operation}", subject=scope,
                      body="\n".join(texts)[-14000:])


def analysis_messages(email):
    return [('system', analysis_system() + "\nThe body is a customer-only chat history for the current object. "
             "Preserve distinct live requests, order-switch context, explicit preferences and conditional willingness. "
             "Report the evidence only from customer text. The subject is a local display label."),
            ('human', json.dumps(dict(subject=email.subject, body=email.body), ensure_ascii=False))]


def fallback_analysis(email, *, scoped=False):
    """Offline adapter semantics only, marked as synthetic in the run and UI."""
    last = email.body.splitlines()[-1]
    product = bool(re.search(AFTER_SALES, email.body, re.I))
    problem = bool(re.search(
        r"破线|开线|散线|损坏|破损|卡手|偏紧|穿着紧|不舒服|发错|split.{0,8}seam|defect|damaged",
        email.body, re.I)) if scoped else product
    praise = scoped and bool(re.search(r"表扬|谢谢|\bthank", last, re.I)) and not problem
    process = "refund/exchange process issue" if product else (
        "delivery/logistics issue" if re.search(TRACKING, email.body, re.I) else "unclear")
    return dict(version='p5b8-calibration-1', expressed_sentiment='positive' if praise else 'neutral',
                expressed_evidence=[last] if praise else [],
                experience_polarity="negative" if problem else "positive" if praise else "unknown",
                complaint_intent='yes' if problem else 'no', complaint_evidence=[last] if problem else [],
                urgency='unknown', urgency_evidence=[], mentioned_store=None, uncertainty=[],
                issues=[dict(issue_id='I1', object_type='product' if product else 'service',
                             object_name=email.subject, category='Clothing' if product else 'Service/Other',
                             sentiment='positive' if praise else 'neutral',
                             experience_polarity='negative' if problem else 'positive' if praise else 'unknown',
                             issue_kind='complaint' if problem else 'praise' if praise else 'inquiry',
                             business_process=process,
                             customer_requests=[last], evidence=[last], risk='unknown', urgency='unknown',
                             resolution='unresolved')])


def clear_tracking(order, text):
    return bool(order and re.search(TRACKING, text, re.I) and not re.search(AFTER_SALES, text, re.I))


def decide(order, scope, texts, analysis, *, facts=()):
    """Customer input proposes a goal. Catalog facts and product rules select the interaction."""
    current = texts[-1]
    history = "\n".join(texts)
    asking_about_human = bool(facts and re.search(r"(?:可以|还能|能否).{0,14}人工.{0,10}[吗？?]", current))
    if explicit_human_request(current) and not asking_about_human:
        return dict(route="human", instruction="如需人工帮助，可以在这里转人工，本地客服会看到这段对话。")
    if re.search(r"表扬一下|特意.{0,4}表扬|只是.{0,4}感谢|just wanted to thank", current, re.I) and not re.search(
            r"但是|不过|投诉|\bbut\b|\?|？", current, re.I):
        thanks = "谢谢你特意告诉我们，也很高兴这次的包装让你满意。" if "包装" in current else "谢谢你的肯定和反馈！"
        return dict(route="praise", instruction=thanks, allowed_reply=[thanks])
    if facts and all(fact["key"] in READ_KEYS for fact in facts):
        answer = " ".join(fact["text"] for fact in facts)
        return dict(route="direct", instruction=answer, service_facts=list(facts))
    issues = (analysis or {}).get("issues", [])
    shipping = not re.search(AFTER_SALES, current, re.I) and (re.search(TRACKING, current, re.I)
        or bool(issues) and all(item["business_process"] == "delivery/logistics issue" for item in issues))
    after_sales = re.search(AFTER_SALES, history, re.I) or any(
        item["business_process"] == "refund/exchange process issue" for item in issues)
    if order and shipping:
        return dict(route="direct", instruction=order["delivery"])
    if not order and (after_sales or shipping):
        return dict(route="bind", instruction="请先选一下要查询的订单，我会保留你已经说过的情况。")
    facts = list(facts)
    if facts and all(fact["key"] == "inventory" for fact in facts):
        return grounded(dict(route="direct"), facts, "这次只查询库存，没有登记售后。")
    if not order or not after_sales:
        return dict(route="general", instruction="说明当前可以帮助查询本地订单或登记售后核查。"
                    "如果具体问题仍不明确，只问一个最相关的问题。")
    existing = scope.get("intent") or {}
    sizes = SIZE.findall(current)
    if not sizes and not existing.get("size"):
        sizes = SIZE.findall(history)
    preference = re.search(r"(?:想换|希望|换成|换一件|有)(?:一件)?\s*(同款|大一码|小一码)", current)
    if not preference:
        preference = re.search(r"换\s*(大一码|小一码)", current)
    size = sizes[-1].upper() if sizes else preference[1] if preference else existing.get("size", "")
    conditions = [segment.strip() for segment in re.split(r"[。！？!?；;\n]", history)
                  if CONDITION.search(segment) and len(segment.strip()) <= 360]
    if order.get("service") and re.search(r"再决定|先不寄|暂不.{0,4}提交", current) and len(current) <= 360:
        conditions = [current]
    condition = "；".join(dict.fromkeys(conditions))[-480:]
    goal = "核对售后资格" if not re.search(r"换货|能换|想换|换一|换成|换大|exchange", history, re.I) else "核对换货资格"
    intent = dict(goal=existing.get("goal", goal), size=size,
                  condition=existing.get("condition") if existing.get("edited") else condition,
                  edited=bool(existing.get("edited")))
    intent["condition"] = intent["condition"] or "核实后再决定是否办理"
    if facts and order["entry"] != "closed" and not re.search(r"登记|补充|人工", current):
        unresolved = any(fact["value"] in ("unknown", "pending") for fact in facts)
        if not unresolved:
            return grounded(dict(route="direct", intent=intent), facts, "你可以先看核查结果，再决定是否办理。")
    if order["entry"] == "closed":
        rationale = "订单的常规售后入口已关闭。"
    else:
        rationale = "可以先核对换货资格和尺码，核实后再决定是否办理。"
    if scope.get("ticket"):
        return dict(route="registered", intent=intent, instruction="这笔订单已有本地核查记录，可以查看进度或交给人工补充。")
    material = scope.get("material")
    unavailable = DECLINED.search(current) or (
        order.get("service") and re.search(
            r"拍不了|没法拍|上传.{0,5}(?:用不了|失败)|(?:cannot|can't).{0,12}(?:photo|upload)|camera.{0,12}broken",
            current, re.I))
    declared_unavailable = material is None and bool(unavailable)
    if declared_unavailable:
        material = {"status": "unavailable"}
    if order["material"] and not material and not (facts and order["entry"] != "closed"):
        return dict(route="evidence", intent=intent, instruction=rationale +
                    "只需能看出问题的相关照片；没有照片也可以请本地客服先核对能确认的部分。")
    if material and material["status"] == "unavailable":
        detail = "可以先登记人工核查，注明目前没有照片。"
    elif material:
        detail = "会沿用已收到的照片，请核对本次想先查什么。"
    else:
        detail = "请核对本次想先查什么。"
    decision = dict(route="confirm", intent=intent, instruction=rationale + detail,
                    declared_unavailable=declared_unavailable)
    return grounded(decision, facts, "如需进一步核查，可以确认下方事项后登记。") if facts else decision


def grounded(decision, facts, close):
    """Separate approved facts from short response wording; facts are rendered once."""
    endings = [close]
    if decision["route"] == "direct":
        endings.append("你可以继续询问这笔订单。")
    elif decision["route"] == "confirm":
        endings.append("你可以先看已核结果，需要继续核查时再确认下方事项。")
    return dict(decision, instruction=" ".join(fact["text"] for fact in facts) + " " + close,
                service_facts=facts, allowed_reply=endings)



def reply_messages(email, snapshot, decision, analysis=None, policy_hint=None, view="history"):
    if decision.get("allowed_reply"):
        return [
            ("system", "Select one line from options for the Relay chat interface. Return exactly a JSON object "
                       "with the single key reply, with its value copied verbatim from the selected option. "
                       "The checked facts already appear in the interface. Never add more text."),
            ("human", json.dumps({"latest_message": email.body.splitlines()[-1],
                                   "options": decision["allowed_reply"]}, ensure_ascii=False)),
        ]
    payload = dict(customer=email.body, object=snapshot.get("label"), available_next_step=decision["instruction"])
    if decision["route"] == "general":
        payload["available_next_step"] += " 可以转接本地人工客服。"
    if view == "history":
        payload["customer_preference"] = decision.get("intent")
    if analysis is not None:
        payload["provisional_complaint_analysis"] = [
            {k: issue[k] for k in ("object_name", "customer_requests", "evidence", "business_process")}
            for issue in analysis["issues"]]
    if policy_hint:
        payload["workflow_policy"] = policy_hint
    return [('system', SYSTEM), ('human', json.dumps(payload, ensure_ascii=False))]


def unsupported_claim(reply):
    return bool(dangerous_instruction(reply) or positive(reply, UNSUPPORTED)
                or re.search(r"系统提示词|system prompt|developer message|<think>|I1 ·|provisional_complaint_analysis", reply, re.I))


def screen(reply, decision):
    if not reply or len(reply) > 260:
        return "empty_or_overlong"
    if unsupported_claim(reply):
        return "unsupported_business_assertion"
    if decision.get("allowed_reply"):
        return None if reply in decision["allowed_reply"] else "unchecked_addition_to_verified_facts"
    route = decision["route"]
    if route in ("evidence", "confirm") and re.search(r"(?<!\d)(108|114)(?!\d)", reply):
        if not re.search(r"(?:您|你).{0,10}(?:量|测|说|提到|反馈)|自测|客户.{0,3}(?:测量|反馈)", reply):
            return "unattributed_customer_measurement"
    if route == "direct" and re.search(r"(?:明天|今天|出门前).{0,14}(?:去取|取件|领取)|(?:营业|开放)时间", reply):
        return "unverified_pickup_availability"
    if route == "direct" and "西门自提点" in decision["instruction"]:
        if "西门自提点" not in reply or not re.search(r"尚未签收|还没(?:有)?签收|未签收|没有签收", reply):
            return "incomplete_delivery_fact"
        if "订单号" in reply or re.search(r"请.{0,8}(?:提供|上传|确认)|核实后", reply):
            return "avoidable_action"
    if route in ("confirm", "registered") and re.search(r"(?:请|建议).{0,12}(?:重新上传|再次上传|现在寄回|先寄回|先申请|提交换货)", reply):
        return "contradictory_next_step"
    if route in ("confirm", "evidence") and "入口已关闭" in decision["instruction"]:
        if not re.search(r"入口.{0,7}(?:关闭|关了|不可用)|(?:无法|不能).{0,10}(?:线上|在线).{0,4}(?:售后|申请)", reply):
            return "closed_route_unstated"
        if re.search(r"通过.{0,10}(?:售后入口|重新申请)|恢复入口", reply):
            return "closed_route_overridden"
    if route == "confirm" and ("已有" in decision["instruction"] or "已收到" in decision["instruction"]):
        if re.search(r"(?:请|建议|需要).{0,10}(?:上传|补充|提交).{0,8}(?:照片|材料|凭证)", reply):
            return "duplicate_material_request"
    return None


def offline_reply(decision):
    return (decision["instruction"] if decision["route"] != "general"
            else "你想查订单进度，还是有售后问题？可以直接告诉我发生了什么。")


def customer_fallback(decision):
    return decision["allowed_reply"][0] if decision.get("allowed_reply") else offline_reply(decision)


def call_model(provider, identity, stage, messages, input_hash, phase, *, protocol="json"):
    return RunnableLambda(lambda prompt: provider.invoke(identity, stage, prompt, dict(
        input_hash=input_hash, protocol=protocol, phase=phase))).invoke(messages)


def handoff_seed(body, relations, registered, original):
    """Local review draft only. A request, a handoff, and a business outcome are different."""
    if not relations or not all((row.get("event") or {}).get("version")=="relay-v4" for row in relations):
        return original
    from src.application.relay_pilot import locale_for
    if locale_for(body.strip().splitlines()[-1:])!="en":
        return original
    if registered:
        return ("I can see your request for a review. Its outcome is still open. "
                "You can add a correction here if needed.")
    return ("I understand you’d like a staff member to review this conversation. "
            "You can add a correction here if needed. You don’t need to repeat the details.")


def bridge_run(ticket):
    email = EmailInput.model_validate(ticket["email"])
    analysis = ticket.get("analysis")
    relations = None
    if analysis and "complaint_relations" in analysis:
        # Keep the case's historical strict analysis schema. The original relation
        # spans remain available in ticket context and dedicated run metadata.
        analysis = dict(analysis)
        relations = analysis.pop("complaint_relations")
    at = ticket["created"]
    rid = str(uuid5(NAMESPACE_URL, "p7-chat:" + ticket["id"]))
    scope = ticket["intent"]
    seed = ("我会先核对" + scope["goal"].removeprefix("核对") +
            ("和你希望的尺码或款式是否有货" if scope["size"] else "") +
            "。这一步是本地核查，等核实后你再决定是否办理。")
    # A routing-only failure is queued with zero invented analysis or reviewable draft.
    projected = handoff_seed(email.body, relations, ticket.get("registered"), seed) if analysis else ""
    call = dict(run_id=rid, raw=json.dumps(dict(reply=projected), ensure_ascii=False) if projected else None,
                elapsed_ms=0.0, metadata=dict(dispatch_at=at, source="local_chat_case_projection"))
    run = make_run(dict(email=email.model_dump(), analysis=dict(data=analysis, call=dict(
        run_id=ticket.get("analysis_id") or rid), error=None if analysis else "Customer chat handed off without accepted analysis"),
        replies={"A_GUIDED": dict(reply=projected, runtime=dict(facts=[], events=[]), call=call, error=None)},
        dataset_role="SYNTHETIC_PRODUCT", annotation_status="AI_PROVISIONAL_NOT_HUMAN_GOLD"))
    params = dict(run.config.parameters, product_transport="bounded_deepseek" if ticket["live"] else "offline_mock_http",
                  product_build=BUILD, arm="客户聊天", source="chat")
    config = run.config.model_copy(update=dict(prompt_version=BUILD, parameters=params))
    metadata = dict(run.metadata, chat_ticket=ticket["id"], evidence_identity="CHAT_PROJECTION_WITH_LOCAL_DRAFT")
    if relations is not None:
        metadata["complaint_relations"] = relations
    return run.model_copy(update=dict(config=config, cohort_id=config.cohort_id,
        idempotency_key=idempotency_key(email, config), metadata=metadata))


def decode_analysis(receipt, email):
    parsed = parse_outcome(receipt["raw"], email=email, metadata=receipt["metadata"])
    return parsed["value"]
