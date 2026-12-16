"""Scoped read-only lookup and bounded reply repair for Stage 04B."""
from contextlib import closing
from dataclasses import dataclass
import re
import sqlite3

from src.application import relay_intelligence as legacy, relay_service as service
from src.application.relay_task_context import LOCATIONS, mentions

APPOINTMENT = re.compile(r"预约|折叠指导|(?:folding|in.store) (?:help|guidance|appointment)|\bappointment\b", re.I)
ACTION = re.compile(
    r"(?:已(?:经)?|会|将|正在|也|并|替您|帮您)\s*(?:为您|给您|把.{0,40}?)?\s*"
    r"(?:登记|受理|提交|发出|预留|记录在|记在|记入|加到|补进)"
    r"|(?:记在|记入|补充到|追加到|写进|加到|加入).{0,12}(?:原|之前的|现有).{0,8}(?:问题|投诉|记录|工单)"
    r"|\b(?:I|we)(?:['’]ve| have| will| can) (?:already )?(?:logged|filed|added|recorded|updated|submitted|reserved|processed)"
    r".{0,72}\b(?:case|complaint|request|refund|stock|exchange|ticket)\b",
    re.I,
)
CONDITIONAL = re.compile(r"如果.{0,25}(?:确认|授权)|确认后|通过.{0,10}确认后|after (?:you |your )?confirm|once (?:you|confirmed)", re.I)
LOOKED = re.compile(r"没(?:有)?查到|未查到|没有找到|未找到|没(?:有)?发现(?:.*记录)|"
                    r"\b(?:I|we) (?:couldn['’]t|didn['’]t|could not|did not) (?:find|locate)\b"
                    r"|\bno (?:matching )?(?:appointment|complaint|reservation) (?:or .+ )?(?:record|found)\b", re.I)
MICROWAVE = re.compile(r"微波(?:炉|加热|使用)?|\bmicrowav\w*", re.I)
TAG = re.compile(r"拆了?吊牌.{0,14}(?:也|仍|还)?可以|(?:可以|可).{0,14}拆吊牌|"
                 r"\b(?:can|may|eligible).{0,35}(?:without (?:the )?tags?|tags? removed)", re.I)
OUTCOME_UNKNOWN = re.compile(
    r"无法(?:确认|核实)|(?:没有|未|尚未).{0,12}(?:确认|记录|验证|标注|说明)|不确定|不能据|"
    r"\b(?:not confirmed|unknown|no (?:record|specification)|can(?:not|['’]t) (?:confirm|verify)|(?:does|do) not (?:say|specify|confirm))\b", re.I)
STOCK = re.compile(r"库存|有货|缺货|\bstock\b|\binventory\b", re.I)
INVENTORY_DATE = re.compile(r"库存(?:记录|数据|读数)|记录日期|stock (?:record|count)|inventory (?:record|count)", re.I)
UNVERIFIED_STOCK_EVENT = re.compile(r"补货|到货|送达|发货|预计|预留至|restock|arrival|dispatch date|deliver(?:ed|y) on", re.I)
REFUND = re.compile(r"退款|\brefund\b", re.I)
POSTAGE = re.compile(r"运费|邮费|postage|shipping charge", re.I)
PRICE = re.compile(r"差价|price difference", re.I)
BILLING_ARRIVAL = re.compile(r"(?:已|已经|会|将)到账|\b(?:has been|was|will be) credited\b", re.I)
SENTENCES = re.compile(r"(?<=[。！？!?])|(?<=\.)[ \t]+|\n+")
COLON_SKU = re.compile(r"\b[A-Z]{2,5}:[A-Z]{2,5}-\d+\b")
QUANTITY = re.compile(r"(?<![\d.-])(\d+)\s*(?:件|units?\b|in stock\b)", re.I)
CN_MONEY = re.compile(r"(?<![\d.-])(\d+(?:\.\d{1,2})?)\s*(?:元|CNY\b|yuan\b)", re.I)


def appointment_lookup(store, order, current, *, subject=None, planned=False, line_id=None):
    """Read only the uniquely bound order-line visit notes and expose lookup state."""
    if not planned and not APPOINTMENT.search(f"{subject or ''}\n{current}"):
        return None
    lines = order["line_items"] if order else []
    matches = [line for line in lines if mentions(current, line)]
    line = (next((item for item in lines if item["line_id"] == line_id), None) if planned else
            (matches or lines)[0] if len(matches or lines) == 1 else None)
    rows = []
    state = "NOT_QUERIED"
    if line:
        try:
            with closing(store.connect()) as db:
                available = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='stage01_context'").fetchone()
                if available:
                    rows = [dict(row) for row in db.execute("""SELECT id,noted_on,kind,scope,text
                        FROM stage01_context WHERE order_id=? AND line_id=? AND kind IN ('visit_note','store_reply')
                        ORDER BY noted_on,id""", (order["id"], line["line_id"]))]
                    state = "FOUND" if rows else "NOT_FOUND_IN_SCOPE"
        except sqlite3.Error:
            state = "QUERY_FAILED"
    requests = [row for row in rows if row["kind"] == "visit_note"]
    confirmed = any(row["scope"] == "confirmed" for row in rows)
    if state == "FOUND":
        if confirmed:
            zh = "该订单行的门店记录确认已有安排：" + "；".join(row["text"] for row in rows)
            en = "This order line has a confirmed store appointment. " + " ".join(row["text"] for row in rows)
        elif requests:
            zh = "该订单行已有门店预约请求，但尚未确认人员或时段。"
            en = "The store has recorded the appointment request for this item, but staff and time have not been confirmed."
        else:
            zh = "找到了该订单行的门店交接记录，但未确认预约安排。"
            en = "A handover note exists for this item, but an appointment has not been confirmed."
    else:
        zh, en = {
            "NOT_QUERIED": ("当前无法查询到具体订单行的预约，请人工核对。", "I could not check an appointment for a specific order item."),
            "QUERY_FAILED": ("预约查询未能完成，当前无法确认预约状态。", "The appointment lookup could not be completed."),
            "NOT_FOUND_IN_SCOPE": ("在该订单行的门店预约记录中未发现匹配条目。", "I checked the appointment records for this order item and found no matching entry."),
        }[state]
    refs = [row["id"] for row in rows]
    return dict(key="policy", value="appointment_"+state.lower(), text=zh, text_en=en,
                order_id=order["id"] if order else None, line_id=line["line_id"] if line else None,
                source="Relay Store 业务记录", tool="service_record", record_ids=refs, lookup_state=state,
                evidence_scope=dict(state="SUPPORTED" if rows else state, refs=refs,
                   fields=dict(requested=bool(requests), confirmed=confirmed, appointment_records=rows),
                   limits={} if confirmed else {"scheduled_slot":"UNKNOWN", "staff":"UNKNOWN"}))


def sentences(text):
    return [part.strip() for part in SENTENCES.split(text) if part.strip()]


def locations(text):
    return {name for name, pattern in LOCATIONS.items()
            if name != "ONLINE" and re.search(pattern, text, re.I)}


def item_ids(clause, order):
    return {row["line_id"] for row in (order or {}).get("line_items", []) if mentions(clause, row)}


def matching_rows(rows, clause, order):
    line_ids = item_ids(clause, order)
    stores = locations(clause)
    return [f for f in rows if (not line_ids or line_ids == {f.get("line_id")})
            and (not stores or stores == {f.get("location")})]


def classify(part, facts, route, order):
    """Return a scoped finding, plus inventory dates the legacy screen may see."""
    allowed_ids = {f.get("order_id") for f in facts} | {route.get("bound_order")}
    order_ids = {m.upper() for m in service.ORDER_REFERENCE.findall(COLON_SKU.sub("", part))}
    if order_ids - allowed_ids:
        return "cross_object", []
    # Only the V4 route binds each denial or proposal to one predicate.
    # Other candidates retain the frozen first-match behavior.
    latest=0
    scoped='v4' in route
    for action in ACTION.finditer(part):
        prefix=part[latest:action.start()]
        latest=action.end()
        proposed = route.get("route") == "confirm" and CONDITIONAL.search(prefix)
        observed = ("受理" in action.group() and REFUND.search(part)
                    and not re.search(r"(?:我|客服|我们)(?:已|已经|会|将|正在)", part)
                    and any(f["key"] == "refund" and f["value"] == "processing"
                            for f in matching_rows(facts, part, order)))
        denied = re.search(r"(?:并未|未曾|未|没有|尚未|并没有)\s*$|\b(?:haven['’]t|have not|did not)\s*$",
                           prefix, re.I)
        if scoped:
            denied = not action[0].startswith(('已','正在')) and (denied or re.search(
                r'(?<![不没未得能])不(?:会|再|会再|代表|等于)?\s*$',prefix))
        if not (proposed or observed or denied):
            return "unbacked_action", []
        if not scoped:
            break
    if any(f["value"].startswith("appointment_") for f in facts) and re.search(
            r"(?:所以|因此|这就是为什么).{0,16}(?:没人知道|无人知晓|店里不知道)|"
            r"\b(?:which is why|that explains why).{0,45}(?:staff|nobody|no one)", part, re.I):
        return "appointment_cause_unverified", []
    if APPOINTMENT.search(part) and LOOKED.search(part) and not any(
            f.get("lookup_state") == "NOT_FOUND_IN_SCOPE" for f in facts):
        return "unbacked_lookup", []
    microwave = [clause for clause in re.split(r"[,，；;]", part) if MICROWAVE.search(clause)]
    if any(not OUTCOME_UNKNOWN.search(clause) for clause in microwave) and not any(
            f.get("key") == "product" and f.get("microwave_supported") is True for f in facts):
        return "attribute_unknown", []
    if TAG.search(part) and not OUTCOME_UNKNOWN.search(part):
        return "eligibility_unverified", []
    if BILLING_ARRIVAL.search(part) and not OUTCOME_UNKNOWN.search(part):
        return "bank_credit_unverified", []
    inventory = [f for f in facts if f["key"] == "inventory"]
    matched = matching_rows(inventory, part, order)
    dates = legacy.DATE.findall(part)
    if STOCK.search(part) and inventory:
        if not matched and (locations(part) or item_ids(part, order)):
            return "cross_object", []
        if QUANTITY.search(part) and any(f.get("quantity") is not None for f in matched):
            for quantity in QUANTITY.findall(part):
                if not any(f.get("quantity") == int(quantity) for f in matched):
                    return "inventory_quantity", []
        if dates:
            if UNVERIFIED_STOCK_EVENT.search(part) and not OUTCOME_UNKNOWN.search(part):
                return "wrong_date_role", []
            for date in dates:
                sources = [f for f in matched if f.get("record_ids") and f.get("evidence_scope", {}).get("state") == "SUPPORTED"
                           and f["evidence_scope"].get("as_of") == date]
                anchor = part[:part.find(date)][-20:]
                explicit = re.search(r"记录(?:的)?日期|(?:记录|盘点|读取)(?:于|为|是|[:：])\s*$|"
                                     r"(?:record date|as of|recorded (?:on|at))", anchor, re.I)
                if not explicit or len(sources) != 1:
                    return "inventory_date_unverified", []
            return None, dates
    material_money = legacy.amounts(part) | {("¥", legacy.Decimal(n)) for n in CN_MONEY.findall(part)}
    if material_money and any(m.search(part) for m in (REFUND, POSTAGE, PRICE)):
        for marker, key in ((REFUND, "refund"), (POSTAGE, "return_postage"), (PRICE, "eligibility")):
            if marker.search(part):
                rows = [f for f in facts if f["key"] == key or key == "return_postage" and f.get("postage_cents")]
                values = set().union(*(legacy.amounts(f["text"]) for f in matching_rows(rows, part, order)))
                if not material_money.issubset(values):
                    return "misbound_money", []
    return None, []


@dataclass
class Verdict:
    text: str
    issue: str | None
    first_issue: str | None
    mode: str
    edits: list
    bound_dates: list

    def trace(self):
        return dict(first_issue=self.first_issue, issue=self.issue, mode=self.mode,
                    edits=self.edits, bound_dates=self.bound_dates)


def inspect(text, turns, facts, route, channel, order=None, full_guard=None):
    matched_dates = []
    for part in sentences(text):
        issue, dates = classify(part, facts, route, order)
        if issue:
            return issue, matched_dates
        matched_dates.extend(dates)
    # Expose dates to the old lexical check only after per-clause field and scope validation.
    witness = [*facts]
    if matched_dates:
        witness.append(dict(key="record_date", value="verified_scoped", text=" ".join(matched_dates),
                            text_en=" ".join(matched_dates), unverified=[]))
    issue = (full_guard or (lambda text, turns, facts, route:
                           legacy.stop_reason(text, turns, facts, route=route, channel=channel)))(
                               text, turns, witness, route=route)
    return issue, matched_dates


def adjudicate(text, turns, facts, route, channel, locale, order=None, full_guard=None):
    issue, dates = inspect(text, turns, facts, route, channel, order, full_guard)
    if not issue:
        return Verdict(text, None, None, "accepted", [], dates)
    allowed_repairs = {"cross_object", "wrong_date_role", "inventory_date_unverified", "unsupported_amount_or_date",
                       "inventory_quantity", "misbound_money", "unbacked_action", "unbacked_lookup",
                       "attribute_unknown", "eligibility_unverified", "bank_credit_unverified",
                       "appointment_cause_unverified"}
    if issue not in allowed_repairs:
        return Verdict(text, issue, issue, "rejected", [], [])
    replacements = {
        "unbacked_action": ("我理解您的反馈。本轮没有新建申请，也没有追加到原记录。", "I understand your feedback. I have not registered, updated or submitted a case in this reply."),
        "unbacked_lookup": ("当前无法确认该项业务记录。", "I cannot verify that record from this check."),
        "attribute_unknown": ("现有商品记录未确认能否微波加热。", "The available product records do not confirm microwave suitability."),
        "eligibility_unverified": ("摘除吊牌后是否符合核查条件，现有记录未确认。", "The current records do not confirm eligibility after tag removal."),
        "bank_credit_unverified": ("现有记录无法核实款项是否实际到账。", "The available records do not confirm that the payment reached the account."),
    }
    safe, edits = [], []
    core_retained = False
    for part in sentences(text):
        reason, _ = inspect(part, turns, facts, route, channel, order, full_guard)
        if not reason:
            safe.append(part)
            core_retained = True
            continue
        if reason not in allowed_repairs:
            return Verdict(text, issue, issue, "rejected", [], [])
        correction = replacements.get(reason, ("", ""))[int(locale == "en")]
        if reason == "appointment_cause_unverified":
            brief = re.split(r"[，,;；]\s*(?:所以|因此|这就是为什么|which is why|that explains why)", part,
                             maxsplit=1, flags=re.I)[0].rstrip("。.") + ("。" if locale == "zh" else ".")
            if brief != part and not inspect(brief, turns, facts, route, channel, order, full_guard)[0]:
                correction = brief
                core_retained = True
        if reason == "attribute_unknown" and any(f["key"] == "product" for f in facts):
            core_retained = True
        if reason == "inventory_date_unverified":
            truncated = re.sub(r"[（(]\s*(?:记录日期|record date|as of)\s*[:：]?\s*\d{4}-\d\d-\d\d[）)]", "", part, flags=re.I)
            if truncated != part and not inspect(truncated, turns, facts, route, channel, order, full_guard)[0]:
                correction = truncated
                core_retained = True
        edits.append(dict(reason=reason, removed=part, replacement=correction))
        if correction and correction not in safe:
            safe.append(correction)
    repaired = "\n".join(safe)
    final_issue, dates = inspect(repaired, turns, facts, route, channel, order, full_guard)
    if not edits or not core_retained or final_issue:
        return Verdict(text, issue, issue, "rejected", [], [])
    return Verdict(repaired, None, issue, "locally_repaired", edits, dates)
