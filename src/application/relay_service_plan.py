"""Resolve scoped service needs and validate the action the product can actually offer."""
from contextlib import closing
import re
from typing import Literal

from pydantic import Field

from src.application import relay_service as service
from src.application.p7_m2_chat_policy import SIZE
from src.application.relay_exchange import facts_for
from src.application.relay_intelligence import LifecyclePlan
from src.application.relay_response_fidelity import sentences
from src.application.relay_response_fidelity import APPOINTMENT, appointment_lookup
from src.application.relay_task_context import mentions
from src.application.relay_task_facts import context_facts
from src.application.relay_task_r1 import exclusions
from src.infrastructure.relay_exchange import quote


class ServiceNeed(service.Need):
    focus: Literal["standard", "appointment_status", "garment_measurement", "exchange_policy",
                   "exchange_entry", "complaint_status", "complaint_append", "complaint_create",
                   "complaint_change", "complaint_feedback", "staff_handoff"] = "standard"


class ServicePlan(LifecyclePlan):
    needs: list[ServiceNeed] = Field(max_length=6)


SERVICE_NEEDS = """Use the needs focus field to disambiguate tasks that use different business records or flows.
A store's request to teach, demonstrate or help with folding, a counter handover, and a question about the
person or time assigned to that visit are appointment_status when checking an existing arrangement.
Use garment_measurement for garment dimensions such as chest circumference, distinct from inventory.
List inventory separately when quantity/availability is also asked. Use exchange_policy for deadline,
eligibility or item condition questions. Use exchange_entry only when the latest customer asks to see or
start the actual exchange confirmation workflow. A request to preview that control before approval is a
question, never approval. A refusal to show the control is declined. Keep separately asked current facts.
For complaints distinguish reading an existing record (complaint_status), adding to the existing record
(complaint_append), starting a distinctly new record (complaint_create), changing/withdrawing an existing
record (complaint_change), and feedback without registration (complaint_feedback). Mentioning a fault
is not a request to create a complaint. Never map an append, status, or amendment request to new intake.
Use staff_handoff when the customer asks for a human route, including an optional fallback. A handoff
can never count as appending the original complaint. Each need must quote the exact current words and
retain the named item and variant. Use standard for all other needs. Keep needs separate from issues."""

NO_CARD = re.compile(r"(?:别|不要|不用|无需|不必).{0,12}(?:确认卡|确认入口)|"
                     r"(?:don['’]t|do not|no need to).{0,28}(?:show|send|offer).{0,32}(?:confirm|option|button)", re.I)
NO_NEW = re.compile(r"(?:不要|不用|不必|请别|别|不得|不).{0,9}(?:另[开起建]|新[开建]|再开|开投诉单|生成一条)|"
                    r"(?:don't|don’t|do not|no).{0,18}(?:open|create|file|start).{0,18}(?:new|another)", re.I)
EXISTING = re.compile(r"(?:原投诉|原案|原来的反馈|原记录|原来那条|已有.{0,5}登记)|"
                      r"(?:original|existing|same)\s+(?:complaint|case|record)", re.I)
HANDOFF = re.compile(r"人工方式|怎样.{0,8}人工|怎么.{0,8}人工|(?:how|way).{0,34}(?:human|support agent)", re.I)
NO_HOLD = re.compile(r"(?:别|不要|不用|不必).{0,8}(?:留货|预留)|"
                     r"(?:don't|don’t|do not|no need to).{0,20}(?:reserve|hold|put .+ aside)", re.I)
MEASURE = re.compile(r"胸围|胸口.{0,10}(?:一圈|厘米)|chest\s+(?:measurement|circumference)", re.I)
COMPLAINT_ID = re.compile(r"\bHX-[A-Z0-9]+\b", re.I)
SAME_RECORD = {"complaint_append", "complaint_change"}
EXCHANGE_TOOLS = {"get_garment_measurements", "check_size_exchange_policy", "check_exchange_inventory"}
DELIVERY_FACT = {
    "exchange_confirmation_available", "exchange_confirmation_unavailable",
    "existing_complaint_update_unavailable", "staff_handoff_available",
}


def focused_line(order, need, current, excluded, *, carried=None):
    if not order or (need and need.separate and not any(
            mentions(need.item, line) for line in order["line_items"])):
        return None
    permitted = [line for line in order["line_items"] if line["line_id"] not in excluded]
    for wording in ([need.item, need.quote, current] if need else [current]):
        matches = [line for line in order["line_items"] if mentions(wording, line)]
        if matches:
            return matches[0] if len(matches) == 1 and matches[0] in permitted else None
    if len(order["line_items"]) == 1:
        return permitted[0] if permitted else None
    return next((line for line in permitted if line["line_id"] == carried), None)


def action_fact(order, value, zh, en, *, line=None):
    return service.with_scope(order, "policy", value, zh, en, line=line, tool="service_capability")


def complaint_status(store, order, need, current, excluded, task):
    line = focused_line(order, need, current, excluded, carried=task.get("line_id"))
    if not line:
        return service.selected_line_fact(order, False)
    rows = context_facts(store, order, line, {"complaint_intake", "store_outbox"})
    refs = {ref.upper() for ref in COMPLAINT_ID.findall(current)}
    ids = {ref.upper() for row in rows for ref in COMPLAINT_ID.findall(row["text"])}
    if rows and (not refs or refs == ids):
        label = next(iter(ids)) if len(ids) == 1 else ""
        return service.with_scope(order, "policy", "existing_complaint", " ".join(row["text"] for row in rows),
            f"The complaint record {label} concerns store communication. The records do not confirm "
            "receipt by the store or closure." if any(row["value"] == "unconfirmed" for row in rows)
            else f"The store communication complaint {label} is on record.",
            line=line, tool="service_record", lookup_state="FOUND",
            record_ids=[ref for row in rows for ref in row["record_ids"]])
    return service.with_scope(order, "policy", "complaint_unverified",
        "本次核对未能确认与所问事项匹配的原投诉记录。", "This check could not verify a matching original complaint.",
        line=line, tool="service_record")


def exchange_check(store, order, task, current, needs, excluded, channel, facts, route, *, stated=None):
    request = {getattr(n, "focus", "standard"): n for n in needs if n.kind in {"exchange", "product"}}
    offers_entry = request.get("exchange_entry")
    policy = request.get("exchange_policy")
    measure = request.get("garment_measurement") or next(
        (n for n in needs if n.kind == "product" and MEASURE.search(n.quote)), None)
    inventory = [n for n in needs if n.kind == "inventory"]
    bound = [n for n in (offers_entry, policy, measure, *inventory) if n is not None]
    if not (bound or (order and MEASURE.search(current))) or not order:
        return facts, route, []
    lines = [focused_line(order, need, current, excluded, carried=task.get("line_id"))
             for need in (bound or [None])]
    if not lines[0] or any(line != lines[0] for line in lines[1:]):
        return facts, route, []
    line = lines[0]
    variants = {v.upper() for v in SIZE.findall(current)} if stated is None else set(stated)
    if not variants:
        variants = {v.upper() for n in bound for v in n.variants if SIZE.fullmatch(v)}
        if not variants and task.get("exchange_target") and task.get("line_id") == line["line_id"]:
            variants = {task["exchange_target"]}
    if len(variants) != 1:
        return facts, route, []
    variant, = variants
    with closing(store.connect()) as db:
        data = quote(db, order["id"], line["line_id"], variant)
    if not data:
        return facts, route, []
    need_tools = set()
    if measure or MEASURE.search(current):
        need_tools.add("get_garment_measurements")
    if policy or offers_entry or any(n.kind == "exchange" for n in needs):
        need_tools.add("check_size_exchange_policy")
    if inventory or offers_entry:
        need_tools.add("check_exchange_inventory")
    if not need_tools:
        return facts, route, []
    if task:
        task.update(line_id=line["line_id"], exchange_target=variant)
    # Only the opt-in V4 route supplies the bound sizes. Leave the original route untouched.
    basis = None
    if stated is not None and offers_entry:
        from src.application.relay_v4_bindings import exchange_quote
        data, basis = exchange_quote(order, line, variant, data)
    replacement = [f for f in facts_for(order, line, variant, data) if f["tool"] in need_tools]
    if "get_garment_measurements" in need_tools and data["chest_cm"] is None:
        replacement.append(service.with_scope(order, "product", "measurement_unverified",
            f"已核对这件同款 {variant} 的尺寸资料，成衣胸围没有可确认的数值。",
            f"The checked specifications do not establish the {variant} garment chest measurement.",
            line=line, variant=variant, tool="get_garment_measurements", lookup_state="UNKNOWN"))
    revised = [f for f in facts if f["tool"] not in EXCHANGE_TOOLS and not (
        f.get("line_id") == line["line_id"] and f["key"] in {"inventory", "eligibility"} and f.get("variant") in {None, variant})]
    if offers_entry and route["route"] not in {"human", "bind"}:
        route = dict(route, route="direct", intent=None)
        show = not NO_CARD.search(current)
        if data["submittable"] and channel == "chat" and show:
            intent = dict(goal="核对换货资格", size=variant, condition="核实后再决定是否办理",
                          service_kind="exchange", line_id=line["line_id"])
            if not NO_HOLD.search(current):
                intent["reservation_offer"] = variant
            route.update(route="confirm", intent=intent)
            replacement.append(action_fact(order, "exchange_confirmation_available",
                f"可以用下方「确认并登记核查」登记这件商品的 {variant} 换码核查。"
                "本轮未提交或预留。预留须由客户另行授权，且客服核实未穿洗、吊牌完整后才可办理。",
                f"Use the confirmation card below to register a review for this item in {variant}. "
                "Nothing has been submitted or reserved. A reservation requires your separate authorization "
                "and staff verification that the item is unworn, unwashed and tagged.", line=line))
        elif show:
            replacement.append(action_fact(order, "exchange_confirmation_unavailable",
                "当前条件下这里无法提供该商品的换码确认入口，本轮没有提交或预留。",
                "The exchange confirmation option is unavailable for this item in its current state. Nothing was submitted or reserved.",
                line=line))
        if basis and show:
            from src.application.relay_v4_terms import scope_control
            control, = (f for f in replacement if f["tool"] == "service_capability")
            scope_control(control, basis)
    if NO_CARD.search(current) and route["route"] in {"confirm", "evidence"}:
        route = dict(route, route="direct", intent=None)
    return revised + replacement, route, sorted(need_tools)


def finalize(store, order, task, current, plan, facts, route, *, channel="chat", subject=None):
    """Use the currently bound object and store capabilities before Writer or offer publication."""
    needs = [n for n in (plan.needs if plan else ()) if n.mode != "declined"]
    excluded = set(task.get("excluded_line_ids") or exclusions(current, order, {})[0]) if order else set()
    focus = {getattr(n, "focus", "standard"): n for n in needs}
    actions = []
    expected = []

    if "appointment_status" in focus or (plan is not None and APPOINTMENT.search(f"{subject or ''}\n{current}")):
        need = focus.get("appointment_status")
        line = focused_line(order, need, current, excluded, carried=task.get("line_id"))
        fact = appointment_lookup(store, order, current, subject=subject, planned=True,
                                  line_id=line["line_id"] if line else None)
        facts = [f for f in facts if not f["value"].startswith("appointment_")] + [fact]
        expected.append("service_record:appointment")
        if not line and order and not excluded:
            facts.append(service.selected_line_fact(order, False))
        if route["route"] == "general":
            route = dict(route, route="direct" if order else "bind", intent=None)

    status = focus.get("complaint_status")
    if status and order:
        fact = complaint_status(store, order, status, current, excluded, task)
        facts = [f for f in facts if f.get("record_kind") not in {"complaint_intake", "store_outbox"}
                 and f["value"] != "service_status_unverified"] + [fact]
        expected.append("service_record:complaint")

    existing = bool(SAME_RECORD & focus.keys()) or bool(
        not status and EXISTING.search(current) and any(n.kind == "complaint" and n.mode == "request" for n in needs))
    if existing:
        facts = [f for f in facts if f["value"] != "service_status_unverified"]
        facts.append(action_fact(order, "existing_complaint_update_unavailable",
            "此处不能追加或修改原投诉。本轮没有更改原投诉，也没有另建核查。",
            "This chat cannot add to or change the original complaint. Nothing was added or changed, and no new case was opened."))
        actions.append("existing_complaint_update_unavailable")

    existing_path = existing or status or "complaint_feedback" in focus or NO_NEW.search(current)
    if (route.get("intent") or {}).get("service_kind") == "complaint" and (
            existing_path or "complaint_create" not in focus or focus["complaint_create"].mode != "request"):
        route = dict(route, route="direct", intent=None)
    if existing and route["route"] in {"general", "confirm"} and not route.get("intent"):
        route = dict(route, route="direct", intent=None)

    stated = None
    if hasattr(plan, "_delta"):
        from src.application.relay_v4_bindings import stated_sizes
        stated = stated_sizes(current)
    facts, route, exchange_expected = exchange_check(store, order, task, current, needs, excluded, channel, facts,
                                                      route, stated=stated)
    expected.extend(exchange_expected)
    offer_human = "staff_handoff" in focus or bool(existing and HANDOFF.search(current))
    if channel == "chat" and offer_human and route["route"] != "confirm":
        route = dict(route, route="human", intent=None, evidence_control="请求人工接手")
        facts.append(action_fact(order, "staff_handoff_available",
            "点下方「请求人工接手」可把本会话交给本地客服。会创建独立交接记录，原投诉不会因此更新。目前未交接。",
            "The request-staff button sends this conversation to local support as a separate handoff. "
            "It does not update an original complaint. No handoff has been started."))
        actions.append("staff_handoff_available")

    if route["route"] == "general" and facts:
        route = dict(route, route="direct")
    action_copy = [f["value"] for f in facts if f["value"] in DELIVERY_FACT]
    if expected or actions or action_copy:
        route = dict(route, service_plan=dict(required_reads=expected,
            path=route["route"], action_scope=route.get("intent"), active_action_copy=action_copy))
    return facts, route


def deliver(facts, decision, text, locale):
    """Project validated action status with the same decision consumed by the offer event."""
    planned = (decision.get("service_plan") or {}).get("active_action_copy", ())
    copies = [f["text_en" if locale == "en" else "text"] for f in facts
              if f["value"] in planned
              and (f["value"] != "exchange_confirmation_available" or decision["route"] == "confirm")
              and (f["value"] != "staff_handoff_available" or decision["route"] == "human")]
    if not copies:
        return text
    lines = set(sentences(" ".join(copies)))
    body = " ".join(span for span in sentences(text) if span not in lines)
    return "\n\n".join(filter(None, [body, *copies]))
