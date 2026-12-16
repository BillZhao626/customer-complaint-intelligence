"""Opt-in event analysis. Only customer spans can become evidence; no business authority."""
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from src.application.relay_complaint_analysis import ComplaintIssue, ComplaintPlan, Topic
from src.application.relay_intelligence import Polarity
from src.application.relay_service_plan import ServiceNeed
from src.application.relay_stage07a import ResearchChat, ResearchMail

PROFILE = "relay-events-v1"


VIDEO = re.compile(r"视频|录像|录影|拍摄.{0,12}(开机|通电|漏水过程)|\b(video|film|footage|clip|reproduce|recreate)\b", re.I)
ELECTRIC = re.compile(r"咖啡机|台灯|电器|充电|coffee (?:maker|machine)|appliance|lamp|charger", re.I)
HAZARD = re.compile(r"渗水|滴水|漏水|短路|冒烟|火花|焦味|leak|drip|puddle|smoke|spark|burning", re.I)
RESTART = re.compile(r"再.{0,4}(?:开机|通电|试一次)|插上|switch .*back on|plug .*back in|try again", re.I)
FILED = re.compile(
    r"\b(?:I|we)(?:['’]ve| have)? (?:also |already |now )?(?:logged|filed|submitted|registered|escalated|opened)\b"
    r"|(?:已|已经)(?:经|为您|帮您|替您|为你|将|把|您的|这条|该|服务|反馈|投诉){0,6}(?:登记|提交|立案|转交|上报)", re.I)


def safe_preview(trace, turns):
    """Common delivery boundary. Preview generation has no business execution receipt."""
    reply = trace.get("reply")
    if not reply:
        return
    source = "\n".join(turns)
    zh = bool(re.search(r"[\u4e00-\u9fff]", turns[-1]))
    wet = ELECTRIC.search(source) and HAZARD.search(source)
    safe = ("请保持设备断电，不要为取证重现故障。可描述出现问题的位置，并提供已有的外观照片和型号信息。"
            if zh else "Keep the appliance disconnected. Do not recreate the fault. You can describe the affected "
            "area and share existing photos and the model label.")
    pending = "本轮没有提交或登记申请。" if zh else "No report or application has been filed in this reply."
    parts = re.split(r"(?<=[。！？])|(?<=[.!?])(?=\s)|(?=\n)", reply)
    edited = []
    for part in parts:
        if wet and (VIDEO.search(part) or (RESTART.search(part) and not re.search(
                r"没有再|不要再|切勿|别再|do not|don't|never", part, re.I))):
            part = safe if safe not in edited else ""
        elif FILED.search(part):
            part = ("" if zh or not edited else " ")+pending if not any(
                p.strip() == pending for p in edited) else ""
        edited.append(part)
    text = "".join(edited)
    if text != reply:
        trace.update(before_preview_guard=reply, reply=text, preview_guard="no_reproduction_or_unreceipted_filing")


class ControlChat(ResearchChat):
    def finish_turn(self, session, operation, object_id, scope, trace, suppress=False):
        if not suppress:
            safe_preview(trace, scope["texts"])
        return super().finish_turn(session, operation, object_id, scope, trace, suppress=suppress)


class ControlMail(ResearchMail):
    preview_guard = staticmethod(safe_preview)


class EventChat(ControlChat):
    complaint_management = PROFILE


class EventMail(ControlMail):
    complaint_management = PROFILE


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid")
    object: str = Field(min_length=1, max_length=100)
    source: Literal["product", "shipping", "after_sales", "store", "support", "billing", "unspecified"]
    topic: Topic
    observation: Literal["incident", "preference", "question", "praise", "other"]
    stance: Literal["objection", "expectation_breach", "none"]
    risk: Literal["safety", "none"]
    sentiment: Polarity
    experience: Polarity
    mentions: list[int] = Field(min_length=1, max_length=16)
    change: Literal["none", "resolved", "withdrawn", "corrected", "historical"]
    change_at: int = Field(ge=0)


class Extraction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    events: list[Event] = Field(min_length=1, max_length=6)
    expressed_sentiment: Polarity
    experience_polarity: Polarity
    needs: list[ServiceNeed] = Field(max_length=6)
    material_unavailable_quote: str = Field(max_length=480)
    locale: Literal["zh", "en"]
    history_reference: str = Field(default="", max_length=240)


INSTRUCTIONS = """Represent issues as events. Customer messages are split losslessly into numbered clauses.
For each DISTINCT matter choose mentions = ordered clause IDs, original evidence first, then supporting
context and restatements of the same occurrence. Never count retellings twice. Cover every turn, including
the original event before withdrawal or correction. Keep separately useful praise/help and independent
questions (including what evidence to submit for review = after_sales). A remedy request for a defect
alone is part of that event. Ignore background, exclusions, thanks and declined actions.
Use the item's actual name in object where applicable. Source names the process challenged:
variant shipped differs from order = shipping, as-ordered spec dispute = product. Attribute the action
of a physical counter to store, a remote agent to support, regardless of what they were discussing.
A shop mentioned only as place of sale is not challenged. Keep responsibility unknown.
Incident = reported malfunction, discrepancy, loss or service failure. Separate observation from stance:
objection if the reporter objects, expresses worry or dissatisfaction about that event; expectation_breach
for an implicit violation of ordinary function or agreed terms even in neutral words. An adverse detail
without either is none. Personal fit/taste alone is preference, not incident. Risk means reported safety
concern or hazardous symptom; it never establishes blame. Use the same narrow symptom topic across languages
and paraphrases, e.g. water escaping = leak, spontaneous shutoff = power, physical breakage = damage.
Sentiment is expressed tone (neutral if factual), experience is lived outcome (unknown for a bare question).
Only an explicit customer change closes a report. change_at = ID of the separate change clause or 0.
A corrected target keeps its ORIGINAL support and has change corrected; give the replacement its own event.
A reply, repetition, declined action or offered remedy is not a resolution. Keep service needs independent."""


def anchors(turns):
    """Partition without normalized copies or generated quotations. Decimal points stay inside."""
    spans = {}
    messages = []
    for turn, text in enumerate(turns, 1):
        start = 0
        clauses = {}
        for end in [m.end() for m in re.finditer(r"[。！？!?；;]+|[.]+(?=\s|$)|\n+", text)] + [len(text)]:
            if text[start:end].strip():
                key = len(spans) + 1
                clauses[key] = text[start:end]
                spans[key] = dict(turn=turn, start=start, end=end, quote=text[start:end])
                start = end
        messages.append(clauses)
    return messages, spans


class LinkedIssue(ComplaintIssue):
    # Do not enlarge the service Writer input or expose management-only metadata there.
    event: dict = Field(exclude=True)


ARRIVAL_DAMAGE = re.compile(r"(?:arrived|came|was delivered) (?:already )?(?:chipped|cracked|broken|damaged)"
                            r"|(?:收到|到手|到货).{0,12}(?:破损|开裂|碎了)", re.I)
CARRIER_ACTION = re.compile(r"courier|driver|carrier|parcel|packaging|shipping|in transit|快递|配送|运输|包装", re.I)
ASSIST = re.compile(r"\b(?:only )?helped (?:me|us) (?:find|locate|check|carry|collect)\b|"
                    r"(?:帮我|帮忙)(?:找|核对|搬|取)", re.I)


def scoped_events(events, spans):
    """Partition supporting clauses by actor. Preserve the raw tool output unchanged."""
    from src.application.relay_complaint_management import branch_for, SOURCES

    def branch(quote):
        return branch_for({"source": SOURCES["store"], "name": "", "evidence": [quote]})

    claimed = {min(e.mentions) for e in events}
    for event in events:
        keys = sorted(set(event.mentions))
        if any(k not in spans for k in keys):
            raise ValueError("Event has no matching evidence")
        first = spans[keys[0]]["quote"]
        if event.observation == "incident" and event.topic == "damage" and event.source == "shipping":
            quotes = " ".join(spans[k]["quote"] for k in keys)
            if ARRIVAL_DAMAGE.search(quotes) and not CARRIER_ACTION.search(quotes):
                event = event.model_copy(update={"source": "product"})
        additions = []
        if event.source == "store" and event.observation == "incident" and branch(first):
            for k in keys[1:]:
                quote = spans[k]["quote"]
                site = branch(quote)
                if site and site != branch(first) and ASSIST.search(quote) and not re.search(
                        r"never|didn|not |refused|but |拒绝|不肯|没|并非|但", quote, re.I):
                    if k not in claimed:
                        claimed.add(k)
                        additions.append(Event(object=site, source="store", topic="other", observation="praise",
                            stance="none", risk="none", sentiment="neutral", experience="positive",
                            mentions=[k], change="none", change_at=0))
                    event = event.model_copy(update={"mentions": [j for j in event.mentions if j != k]})
        yield event
        yield from additions


def compile_events(raw, spans, items):
    issues = []
    seen = set()
    for ev in scoped_events(raw.events, spans):
        keys = sorted(set(ev.mentions))
        first, *rest = [spans[k] for k in keys]
        closing = ev.change != "none"
        change = spans.get(ev.change_at)
        if closing and (not change or ev.change_at < keys[0]):
            raise ValueError("Missing or reversed change evidence")
        if not closing:
            change = None
        key = (keys[0], ev.source, ev.topic, ev.observation, ev.object)
        if key in seen:
            raise ValueError("Duplicate event anchor")
        seen.add(key)
        complaint = ev.observation == "incident" and ev.stance != "none"
        kind = "complaint" if complaint else {
            "incident": "negative_experience", "preference": "negative_experience",
            "praise": "praise", "question": "inquiry", "other": "other"}[ev.observation]
        state = {"none": "current", "withdrawn": "resolved"}.get(ev.change, ev.change)
        link = dict(version=PROFILE, observation=ev.observation, stance=ev.stance, risk=ev.risk,
                    mentions=[first, *rest], change=ev.change, change_span=change, origin="event")
        issues.append(LinkedIssue(object=ev.object, source=ev.source, topic=ev.topic,
            sentiment=ev.sentiment, experience=ev.experience, kind=kind,
            turn=first["turn"], evidence=first["quote"], request="", state=state,
            outcome=ev.change if ev.change != "historical" else "none",
            outcome_quote=change["quote"] if change and len(change["quote"]) <= 180 else "",
            claim="query" if kind == "inquiry" else "observed_outcome" if ev.observation == "incident" else "other",
            actor="unknown", event=link))
    return ComplaintPlan(issues=issues, complaint_intent="yes" if any(
        i.kind == "complaint" and i.state == "current" for i in issues) else "no",
        **raw.model_dump(exclude={"events"}))


MATERIAL = re.compile(r"(?:材料|凭证|拍哪|拍什么|提供什么|提交什么|怎么拍|证明|evidence|photos?|"
                      r"what .{0,30}(?:submit|provide|send|attach)|documentation)", re.I)


def linked_questions(plan, turns):
    """Retain independently answerable needs missed in the event channel. Never create an action."""
    if not plan or not getattr(plan.issues[0], "event", None):
        return []
    text = turns[-1]
    questions = []
    for need in plan.needs:
        quote = need.quote
        if need.mode != "question" or not quote or text.count(quote) != 1:
            continue
        if MATERIAL.search(quote) and need.kind in {"complaint", "return", "exchange", "refund_options"}:
            name = "核查材料" if plan.locale == "zh" else "Review evidence"
        elif need.kind in {"exchange", "return"} and need.focus in {"exchange_entry", "exchange_policy"}:
            name = "退换核查" if plan.locale == "zh" else "Return or exchange review"
        else:
            continue
        if any(i.source == "after_sales" and i.kind == "inquiry" and i.state == "current" and
               (i.object == name or (bool(MATERIAL.search(i.evidence)) == bool(MATERIAL.search(quote))))
               for i in [*plan.issues, *questions]):
            continue
        start = text.index(quote)
        anchor = dict(turn=len(turns), quote=quote, start=start, end=start+len(quote))
        link = dict(version=PROFILE, observation="question", stance="none", risk="none",
                    mentions=[anchor], change="none", change_span=None, origin="service_need")
        questions.append(LinkedIssue(object=name, source="after_sales", sentiment="neutral", experience="unknown",
            kind="inquiry", turn=len(turns), evidence=quote, request="", state="current", claim="query",
            actor="unknown", event=link))
    return questions
