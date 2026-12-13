"""Keep one conversational focus and the other evidence-bound checks for this turn."""
import re

from src.application import p7_m2_chat_policy as chat_policy
from src.application import p7_m2_service_facts as legacy_facts
from src.application import relay_intelligence as intelligence
from src.application import relay_service as service
from src.application.relay_task_chat import TaskAwareRelayChat, render_record_reply
from src.application.relay_task_context import (
    CLAUSES, PATTERNS, WITHDRAW_DELIVERY, infer_task, line_in, mentions, uses,
)
from src.application.relay_task_facts import binding_facts, branch_stock

RETURN_ID = re.compile(r"(?<![A-Z0-9-])RA-[A-Z0-9]+(?:-[A-Z0-9]+)*(?![A-Z0-9-])", re.I | re.ASCII)
EXCLUDE = re.compile(
    r"\b(?:leave\b.{0,55}\b(?:out|off|alone)|(?:i(?:['’]m| will|['’]ll)\s+)?keep(?:ing)?\b|"
    r"(?:ignore|skip|exclude|don['’]t check|do not check|no need to check)\b|not (?:the|that)\b)"
    r"|(?:别|不要|不用|不必|无需).{0,16}(?:查|核对|处理|动)|(?:想留|留着|保持原样|排除)", re.I)
TURN_CORRECTION = r"\b(?:actually|correction|instead|after all)\b|改查|改成|更正|改一下|还是查"
EXCHANGE = r"换货资格|(?:想|希望|打算|能否|能不能|是否能|可以)换(?!卡|地址|收款)|换货.{0,8}[吗？?]|\b(?:exchange eligibility|can i exchange|want to exchange)\b"
EXCHANGE_WITHDRAWN = r"只查库存|仅.{0,6}库存|(?:不想|不再|不考虑|取消|撤回|先不|暂不)换货|(?:don.t|do not|no longer) want to exchange|stock only"
SECONDARY_KINDS = {"return_tracking": "return_status", "return_postage": "return_method",
                   "refund_status": "refund_status", "inventory": "inventory"}


def exclusions(current, order, prior):
    """Resolve the object of a restriction within its own clause."""
    excluded_lines = set(prior.get("excluded_line_ids", ()))
    excluded_returns = set(prior.get("excluded_return_ids", ()))
    if uses(current, TURN_CORRECTION):
        excluded_lines.difference_update(line["line_id"] for line in order["line_items"]
                                         if mentions(current, line))
        excluded_returns.difference_update(ref.upper() for ref in RETURN_ID.findall(current))
    last_lines, last_returns = set(), set()
    for sentence in re.split(r"[。！？.!?；;\n]", current):
        last_lines.clear()
        last_returns.clear()
        for text in re.split(r"[，,]|\b(?:but|however)\b|不过|但是", sentence, flags=re.I):
            lines = {line["line_id"] for line in order["line_items"] if mentions(text, line)}
            returns = {ref.upper() for ref in RETURN_ID.findall(text)}
            if EXCLUDE.search(text):
                # “The bag is sorted, no need to check” can refer to the preceding clause.
                scoped_lines = lines or last_lines
                scoped_returns = returns or last_returns
                if len(scoped_lines) == 1:
                    excluded_lines.update(scoped_lines)
                if len(scoped_returns) == 1:
                    excluded_returns.update(scoped_returns)
            last_lines, last_returns = lines, returns
    return excluded_lines, excluded_returns


def infer(order, current, prior, sequence, plan=None):
    if not order:
        return infer_task(order, current, prior, sequence, plan)
    if prior.get("order_id") != order["id"]:
        prior = {}
    previous = {prior.get("kind"): prior}
    previous.update((t["kind"], t) for t in prior.get("other_tasks", ()))
    excluded_lines, excluded_returns = exclusions(current, order, prior)
    permitted = [line for line in order["line_items"] if line["line_id"] not in excluded_lines]
    explicit_refs = {ref.upper() for ref in RETURN_ID.findall(current)} - excluded_returns
    explicit_lines = [line for line in permitted if mentions(current, line)]

    def select(text, _, prior_line, retain):
        candidates = dict(order, line_items=permitted)
        chosen = line_in(text, candidates, prior_line, retain)
        if chosen and (len(order["line_items"]) == 1 or mentions(text, chosen)
                       or (retain and chosen["line_id"] == prior_line and not explicit_lines)):
            return chosen
        if len(explicit_lines) == 1 and not explicit_refs:
            return explicit_lines[0]
        return None

    def scoped_task(kind=None, quote=current, chosen=None, needs=None):
        source = previous.get(kind, prior)
        task = infer_task(order, current, source, sequence, needs, line_selector=select, kind_hint=kind)
        if chosen is not None:
            task["line_id"] = chosen
        if task["line_id"] in excluded_lines:
            task.update(line_id=None, return_id=None)
        if task["return_id"] in excluded_returns:
            task["return_id"] = None
        scoped_refs = {ref.upper() for ref in RETURN_ID.findall(quote)} - excluded_returns
        task.update(excluded_line_ids=sorted(excluded_lines), excluded_return_ids=sorted(excluded_returns),
                    return_references=sorted(scoped_refs or explicit_refs),
                    unique_return=(not explicit_lines and not excluded_lines and not excluded_returns))
        if task["kind"] == "inventory" and task["location"] is None:
            if uses(current, r"\bonline\b|网店|线上"):
                task["location"] = "ONLINE"
        return task

    exchange = (len(permitted) == 1 and uses(current, EXCHANGE) and not uses(current, EXCHANGE_WITHDRAWN))
    primary = scoped_task("exchange" if exchange else None, needs=plan)
    if uses(current, EXCHANGE_WITHDRAWN) and primary["kind"] == "exchange":
        primary.update(kind=None, transition="withdraw")
    if any(EXCLUDE.search(clause) for clause in CLAUSES.findall(current)):
        primary["restrictions"] = list(dict.fromkeys(
            primary["restrictions"] + [c.strip() for c in CLAUSES.findall(current) if EXCLUDE.search(c)]))[-6:]
    others = {}
    primary_key = (primary["kind"], primary["line_id"], tuple(primary["return_references"]))

    def add(task):
        key = (task["kind"], task["line_id"], tuple(task["return_references"]))
        if key != primary_key and len(others) < 3:
            others.setdefault(key, task)

    if exchange and uses(current, PATTERNS["inventory"]):
        add(scoped_task("inventory", chosen=permitted[0]["line_id"]))

    # A returned parcel can have independent shipment, label/postage and refund questions.
    for need in (plan.needs if plan else ()):
        kind = SECONDARY_KINDS.get(need.kind)
        if (not kind or need.mode == "declined" or need.separate
                or (kind == "return_status" and WITHDRAW_DELIVERY.search(current))):
            continue
        named = [line for line in permitted if mentions(need.item or need.quote, line)]
        # A plan limited to an excluded item cannot start a check for a different item.
        if not named and any(mentions(need.item or need.quote, line) for line in order["line_items"]
                             if line["line_id"] in excluded_lines):
            continue
        chosen = named[0]["line_id"] if len(named) == 1 else None
        if kind != primary["kind"] or (chosen and chosen != primary["line_id"]):
            add(scoped_task(kind, quote=need.quote, chosen=chosen))
    if primary["kind"] == "refund_status" and len(explicit_lines) > 1 and uses(
            current, r"\bboth\b|\beach\b|\bseparately\b|分别|两件都|两笔都"):
        for line in explicit_lines[:3]:
            add(scoped_task("refund_status", chosen=line["line_id"]))
    if primary["kind"] == "refund_status" and primary["line_id"] is None and len(others) > 1:
        primary = others.pop(next(iter(others)))
    primary["other_tasks"] = list(others.values()) if primary["kind"] and primary["transition"] != "withdraw" else []
    return primary


def check(store, order, task, current, plan, scope):
    if not order or task["kind"] is None:
        return TaskAwareRelayChat.resolve_turn(store, order, task, current, plan=plan, scope=scope)
    line, record, clarification = binding_facts(order, task)
    route = dict(route="direct", bound_order=order["id"], intent=None)
    if line and line["line_id"] in task["excluded_line_ids"]:
        clarification = [service.selected_line_fact(order, False)]
        line, record = None, None
    if clarification:
        return clarification, route
    if task["kind"] == "exchange" and line:
        # The existing flow still owns the evidence and confirmation controls.
        legacy = [f for f in legacy_facts.read_results(order, current, intent=scope["intent"],
                                                      material=scope["material"])
                  if f["key"] in ("eligibility", "inventory")]
        decision = chat_policy.decide(order, scope, scope["texts"], None, facts=legacy)
        decision.update(bound_order=order["id"])
        if decision.get("intent"):
            decision["intent"].update(service_kind="exchange", line_id=line["line_id"])
        if decision["route"] == "evidence":
            decision["evidence_control"] = "上传照片／无法提供"
        return [service.policy(order, line, "exchange")], decision
    if task["kind"] == "inventory" and line:
        location = task["location"]
        if location == "ONLINE" or not location and task["variant"]:
            store_id = "WEB" if location == "ONLINE" else order["store_id"]
            checked = branch_stock(store, order, line, dict(task, location=location or store_id), store_id=store_id)
            if checked:
                return checked, route
    if task["kind"] == "return_method" and record and uses(current, r"邮费|运费|postage|(?:shipping (?:fee|charge)|who pays)"):
        task.update(line_id=line["line_id"], return_id=record["id"])
        return [service.return_authorization(order, line, record) if record["postage_payer"] else
                service.return_postage(order, line, record)], route
    facts, decision = TaskAwareRelayChat.resolve_turn(store, order, task, current, plan=plan, scope=scope)
    if task["kind"] == "return_status" and uses(current, r"still (?:shows|says|marked) open|仍显示.{0,6}(?:开放|进行中)"):
        for fact in facts:
            if fact.get("tool") == "refund_status" and fact["value"] == "unknown":
                fact["unverified"] = [*fact.get("unverified", ()), "open_status_cause"]
                fact["text"] += "现有记录不能解释页面为何仍显示进行中。"
                fact["text_en"] += " The records don't establish why the page still shows the return as open."
    if task["kind"] == "delivery":
        for fact in facts:
            if fact.get("tool") == "shipment_status" and fact["value"] == "shipped":
                fact["unverified"] = [*fact.get("unverified", ()), "delivery_receipt"]
    return facts, decision


class R1RelayChat(TaskAwareRelayChat):
    build = "relay-stage02a-r1-bound-checks"
    infer = staticmethod(infer)

    @staticmethod
    def order_references(current):
        return TaskAwareRelayChat.order_references(RETURN_ID.sub("", current))

    @staticmethod
    def resolve_turn(store, order, task, current, *, plan, scope):
        facts, decision = check(store, order, task, current, plan, scope)
        for extra in task.get("other_tasks", ()):
            checked, _ = check(store, order, extra, current, None, scope)
            facts.extend(checked)
        if task.get("other_tasks") and decision["route"] == "general" and facts:
            decision["route"] = "direct"
        return list({(f["tool"], f.get("line_id"), f.get("return_id"), f.get("variant"),
                     f.get("location"), f["value"], f["text"]): f for f in facts}.values()), decision

    @staticmethod
    def render_reply(facts, decision, task, current, locale):
        if decision["route"] == "evidence":
            detail = ("可上传能显示问题的照片。暂时没有照片也可选相应入口继续核查。"
                      if locale == "zh" else
                      "You can attach a photo of the issue or choose the option to continue without one.")
            return " ".join([*(intelligence.customer_fact(f, locale) for f in facts), detail])
        return render_record_reply(facts, decision, task, current, locale)

    @staticmethod
    def reply_issue(reply, turns, facts, *, route):
        issue = intelligence.stop_reason(reply, turns, facts, route=route)
        if issue:
            return issue
        if any("open_status_cause" in f.get("unverified", ()) for f in facts) and uses(reply,
                r"\b(?:open(?: status)?|still open)\b.{0,18}(?:reflects|means|is because|because)\b"
                r"|\b(?:explains why|reason why|that's why|that.s why)\b.{0,38}\bopen\b"
                r"|(?:显示|状态).{0,12}(?:是因为|说明|意味着).{0,18}退款"):
            return "return_open_cause_unverified"
        if any("delivery_receipt" in f.get("unverified", ()) for f in facts):
            if intelligence.asserts_capability(reply,
                    r"\b(?:they|it|the shoes|the parcel|your parcel)\s+(?:haven['’]t|hasn['’]t|have not|"
                    r"has not)\s+(?:reached|arrived|been delivered)|\b(?:you|the customer)\s+"
                    r"(?:haven['’]t|hasn['’]t|have not|has not)\s+received|确实没收到|尚未送到你|你还没收到"):
                return "delivery_receipt_unverified"
            if uses(reply, r"\b(?:no|won['’]t send|will not send).{0,34}(?:another|replacement|further).{0,30}"
                           r"(?:will be sent|chair|parcel)|不会.{0,12}(?:补发|重寄)"):
                return "replacement_assurance_unverified"
        return None
