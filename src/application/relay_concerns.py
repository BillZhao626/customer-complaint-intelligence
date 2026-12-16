"""V3. One anchored question per distinct information need, with a separate read-only consumer."""
from typing import Literal

from pydantic import Field

from src.application import relay_service as service
from src.application.relay_events import EventChat, EventMail, Extraction, LinkedIssue, MATERIAL
from src.application.relay_service_plan import ServiceNeed
from src.application.relay_task_context import mentions
from src.domain.contracts import digest


class RecordChat(EventChat):
    complaint_management = "relay-concerns"


class RecordMail(EventMail):
    complaint_management = "relay-concerns"


class ConcernChat(RecordChat):
    complaint_management = "relay-concerns-service"


class ConcernMail(RecordMail):
    complaint_management = "relay-concerns-service"


class BoundChat(ConcernChat):
    bound_reads = True


class BoundMail(ConcernMail):
    bound_reads = True


class LinkedNeed(ServiceNeed):
    # These fields inform the relation compiler. The ordinary service planner never acquires authority.
    read: Literal["catalog", "ordered", "return_terms", "exchange_terms", "review_material",
                  "inventory", "procedure", "part_of_report", "none", "legacy"] = Field(default="legacy", exclude=True)
    continues: str = Field(default="", max_length=480, exclude=True)


class Joint(Extraction):
    needs: list[LinkedNeed] = Field(max_length=6)


INSTRUCTION = """
Use the need as the primary record for every current independently answerable question.
Fill read for each: catalog (specs/care/contents), ordered (purchased option), inventory, return_terms,
exchange_terms, review_material (proof for an item review, never complaint status), procedure (other
process), part_of_report (checking the very discrepancy reported or the remedy itself), or none
(actions, exclusions, handoffs and background). Use question mode for information, including polite
requests to check a fact. Separate two questions even for one product. Keep the exact narrow quote.
continues is the earlier literal question only for a refinement of that SAME question. Otherwise empty.
Order quantity counts purchased units. Contents per unit are a catalog property, never order quantity.
For a missing fact supplied later, quote this new detail and set continues to the earlier question.
Clarifying words about the same fact are one need. Do not count a disavowed hypothetical as an event.
Do not duplicate questions in events if another event exists. If all are questions include a question
event as an anchor. Keep praise, events, personal preferences and their changes independent. A reason
for retracting an objection is not another event. Never infer permission. Factual observations can
imply negative experience while their wording stays neutral. Use customer words for all evidence."""


def purpose(n, issues):
    if n.mode in {"problem", "declined"} or n.focus in {"staff_handoff", "exchange_entry"}:
        return None
    if n.read != "legacy":
        return n.read if n.read not in {"part_of_report","none"} and n.mode == "question" else None
    # Old wire format: use only the existing V2 material recognizer and typed, independent reads.
    if n.mode != "question":
        return None
    if n.kind in {"complaint", "return", "exchange", "refund_options"} and MATERIAL.search(n.quote):
        return "review_material"
    if n.kind == "order" and any(i.source == "shipping" and i.topic == "wrong_variant"
                                  and i.kind == "complaint" for i in issues):
        return None
    return {"product":"catalog", "order":"ordered", "return":"return_terms",
            "exchange":"exchange_terms", "inventory":"inventory"}.get(n.kind)


def line_for(order, n, carried):
    lines = (order or {}).get("line_items", [])
    selected = None
    for label in [n.item,n.quote]:
        hits = [line for line in lines if mentions(label,line)]
        if len(hits)==1:
            if selected is not None and hits[0]!=selected:
                return None
            selected=hits[0]
        elif len(hits)>1 and selected is None:
            return None
    if selected or n.separate:
        return selected
    if len(lines)==1:
        return lines[0]
    return next((line for line in lines if line["line_id"]==carried),None)


def question(span, line, mode, need, turns, order):
    name = line["name"] if line else (need.item or span["quote"])[:100]
    source = "product" if mode in {"ordered","catalog","inventory"} else "after_sales"
    key = digest([(order or {}).get("id"),span,mode,(line or {}).get("line_id")])[:20]
    link = dict(version="concern-v3", observation="question", stance="none", risk="none", mentions=[span],
                change="none", change_span=None, origin="service_need", concern_id=key, read=mode,
                line_id=(line or {}).get("line_id"), sku=(line or {}).get("sku"), lookup="NOT_QUERIED")
    return LinkedIssue(object=name, source=source, kind="inquiry", evidence=span["quote"], request="",
                       turn=span["turn"], state="current", claim="query", actor="unknown",
                       sentiment="neutral", experience="unknown", event=link)


def overlaps(a,b):
    return a["turn"]==b["turn"] and a["start"]<b["end"] and b["start"]<a["end"]


def carry_condition(extracted, previous, turns, order):
    """A prior question plus a literal new constraint can continue a read, never an action."""
    result=[]
    for n in extracted:
        if not (order and n.mode=="question" and n.read=="catalog" and n.quote not in turns[-1]
                and n.condition.strip() and turns[-1].count(n.condition)==1):
            continue
        prior=[r for r in (previous or {}).get("complaint_relations",[]) if r["kind"]=="inquiry"
               and r["state"]=="current" and r.get("event",{}).get("read")==n.read
               and r["evidence"]==[n.quote]]
        if len(prior)==1 and len(order["line_items"])==1:
            result.append(n.model_copy(update=dict(continues=n.quote,quote=n.condition,item="",variants=[],
                                                    kind="product",focus="standard",review_needed=False)))
    return result


def catalog_match(order,raw_name,quote):
    """Catalog labels may disambiguate a shortened customer reference, never become evidence."""
    lines=(order or {}).get("line_items",[])
    possible=[line for line in lines if raw_name in (line["name"],service.english_name(line))]
    if len(possible)==1:
        name=possible[0]["name"]
        if any(name[j:j+2] in quote and sum(name[j:j+2] in x["name"] for x in lines)==1
               for j in range(len(name)-1)):
            return possible[0]
    return None


def align(plan, turns, order, previous, task, service_enabled, rejected, extracted=()):
    """Never promote prior service intent. Carry forward only verified records on this conversation scope."""
    rows=list(plan.issues)
    prior=[]
    for rel in (previous or {}).get("complaint_relations",[]):
        link=rel.get("event") or {}
        if not link.get("concern_id") or rel.get("kind")!="inquiry":
            continue
        spans=link["mentions"]
        if not all(1<=s["turn"]<len(turns) and turns[s["turn"]-1][s["start"]:s["end"]]==s["quote"]
                   for s in spans):
            raise ValueError("Previous question lost literal support")
        prior.append(LinkedIssue(object=rel["name"],source="product" if link["read"] in {
            "ordered","catalog","inventory"} else "after_sales",kind="inquiry",evidence=spans[0]["quote"],
            request="",turn=spans[0]["turn"],state="historical",claim="query",actor="unknown",
            sentiment=rel["sentiment"],experience=rel["experience"],event=dict(link)))
    dispositions=list(rejected)
    reads=[]
    consumed=set()
    for n in plan.needs:
        mode=purpose(n,rows)
        if not mode:
            dispositions.append(dict(quote=n.quote,reason=n.read if n.read!="legacy" else n.mode))
            continue
        if turns[-1].count(n.quote)!=1:
            dispositions.append(dict(quote=n.quote,reason="ambiguous_or_subject_only"))
            continue
        start=turns[-1].index(n.quote)
        span=dict(turn=len(turns),start=start,end=start+len(n.quote),quote=n.quote)
        line=line_for(order,n,task.get("line_id"))
        names={x.item for x in extracted if x.quote==n.quote and x.item}
        if not line and not n.separate and len(names)==1:
            line=catalog_match(order,names.pop(),n.quote)
        if line and line["line_id"] in (task.get("excluded_line_ids") or []):
            dispositions.append(dict(quote=n.quote,reason="excluded_object"))
            continue
        q=question(span,line,mode,n,turns,order)
        same=[i for i,other,_ in reads if line and other==line and i.event["read"]==mode
              and n.continues and n.continues==i.evidence]
        if len(same)==1:
            same[0].event["mentions"].append(span)
            dispositions.append(dict(quote=n.quote,concern=same[0].event["concern_id"],read=mode))
            continue
        candidates=[i for i in prior if i.event["read"]==mode and i.event["line_id"]==q.event["line_id"]
                    and any((n.continues and n.continues in s["quote"]) or n.quote==s["quote"]
                            for s in i.event["mentions"])]
        if len(candidates)==1 and line:
            old=candidates[0]
            prior.remove(old)
            q=old.model_copy(update={"state":"current","event":dict(q.event,concern_id=old.event["concern_id"],
                                mentions=[*old.event["mentions"],span])})
        # Only suppress a duplicate question event, never a co-located incident or praise.
        for idx,i in enumerate(rows):
            if i.kind!="inquiry" or i.state!="current":
                continue
            if any(overlaps(s,span) for s in i.event["mentions"]):
                named=[x for x in (order or {}).get("line_items",[]) if mentions(i.object,x)]
                if not named or line in named:
                    consumed.add(idx)
        # Checking a reported mismatch is a read of that report, not a second management matter.
        if mode=="ordered" and line:
            linked=[i for i in rows if i.source=="shipping" and i.topic=="wrong_variant"
                    and i.kind=="complaint" and i.state=="current" and
                    (len(order["line_items"])==1 or mentions(i.object,line))]
            if len(linked)==1:
                linked[0].event.setdefault("related_reads",[]).append(q.event)
                q._embedded=True
        reads.append((q,line,n))
        dispositions.append(dict(quote=n.quote,concern=q.event["concern_id"],read=mode))
    for i in prior:
        i.event["change"]="historical"
        for idx,r in enumerate(rows):
            if r.kind=="inquiry" and any(overlaps(s,i.event["mentions"][0]) for s in r.event["mentions"]):
                consumed.add(idx)
    records=[r for idx,r in enumerate(rows) if idx not in consumed]+prior+[
        q for q,_,_ in reads if not getattr(q,"_embedded",False)]
    plan._records=records
    plan._reads=reads
    plan._use_reads=service_enabled
    plan._dispositions=dispositions
    return plan


def reconcile_continuation(plan,task):
    """Old payloads have no explicit predecessor. Require the prior quote AND a scoped continuation."""
    if task.get("transition")!="continue" or len(plan._reads)!=1:
        return
    q,line,n=plan._reads[0]
    if not line or n.read!="legacy":
        return
    cited={d.get("previous_quote") for d in plan._dispositions}
    prior=[i for i in plan._records if i.kind=="inquiry" and i.state=="historical"
           and i.evidence in cited and i.event.get("read")==q.event["read"]
           and i.event.get("line_id")==line["line_id"]]
    if len(prior)==1:
        base=prior[0]
        plan._records.remove(base)
        q.event.update(mentions=[*base.event["mentions"],*q.event["mentions"]],
                       concern_id=base.event["concern_id"])
        q.turn,q.evidence=base.turn,base.evidence
        for d in plan._dispositions:
            if "concern" in d:
                d.update(concern=q.event["concern_id"])


def evidence_hint(order,line):
    rule=order["line_services"][line["line_id"]]["policy"] or {}
    hint=rule.get("evidence_hint")
    body=(f'{line["name"]}的核查材料提示为{hint}。仅作参考，不能据此判断是否齐全。'
          if hint else "所查商品政策中没有明确的材料提示。")
    return service.with_scope(order,"policy","review_hint" if hint else "hint_unknown",body,"",
                              line=line,tool="get_policy",policy_id=rule.get("id"),field="evidence_hint",
                              lookup_state="FOUND" if hint else "NOT_FOUND_IN_SCOPE")


def resolve(plan,order,facts,decision,channel,store=None,bound=False):
    """Add only applicable Store reads. The presence of a record is not proof of the property asked."""
    if hasattr(plan, '_delta'):
        from src.application.relay_v4 import resolve as resolve_delta
        return resolve_delta(plan,order,facts,decision,channel,store)
    if not getattr(plan,"_use_reads",False):
        return facts,decision
    facts=list(facts)
    if bound:
        from src.application.relay_bound_reads import select
        facts,decision=select(plan,store,order,facts,decision,channel)
    coverage=[]
    for q,line,n in plan._reads:
        link=q.event
        mode=link["read"]
        fetch={"catalog":lambda: service.product(order,line,n),
               "ordered":lambda:service.order_contents(order,line=line),
               "review_material":lambda:evidence_hint(order,line),
               "return_terms":lambda:service.policy(order,line,"return"),
               "exchange_terms":lambda:service.policy(order,line,"exchange")}
        matched=[]
        state="NEEDS_OBJECT" if not line else "NOT_QUERIED"
        if line and mode in fetch:
            fact=fetch[mode]()
            matched=[idx for idx,f in enumerate(facts) if f==fact or (
                f.get("order_id")==order["id"] and f.get("line_id")==line["line_id"]
                and f["tool"]==fact["tool"] and f["text"]==fact["text"]) or (
                mode in {"catalog","ordered"} and f["tool"]==fact["tool"] and f.get("value")==fact["value"]
                and f.get("order_id")==order["id"] and f.get("line_id")==line["line_id"]
                and (mode=="ordered" or line["description"] in f["text"]))]
            if not matched:
                matched=[len(facts)]
                facts.append(fact)
            state=("UNKNOWN" if fact["value"] in {"pending_delivery","unknown_policy","packaging_unverified"}
                   else fact.get("lookup_state","RECORD_READ"))
        elif line and mode=="inventory":
            matched=[j for j,f in enumerate(facts) if f.get("line_id")==line["line_id"] and f["key"]=="inventory"]
            state="RECORD_READ" if matched else "NOT_QUERIED"
        elif line and mode=="procedure":
            state="NOT_ACCESSIBLE"
        if bound and line:
            from src.application.relay_bound_reads import limit
            matched,state=limit(n,line,mode,facts,matched,state)
        link.update(lookup=state,fact_indices=matched)
        record=dict(question=n.quote,item=q.object,read=mode,state=state,facts=matched)
        if n.continues and any(s["quote"]==n.continues for s in link["mentions"]):
            record["original_question"]=n.continues
        if matched and mode=="ordered":
            record.update(ordered_variant=line["variant"],units_ordered=line["quantity"])
            # Identify what one sale unit means from the actual catalog of this same line.
            catalog=service.product(order,line)
            if catalog not in facts:
                facts.append(catalog)
            record["unit_description_fact"]=facts.index(catalog)
            link["unit_description_fact"]=facts.index(catalog)
        coverage.append(record)
    decision=dict(decision,question_reads=coverage)
    if coverage and decision["route"]=="general" and facts:
        decision.update(route="direct")
    return facts,decision


WRITER = """
The question_reads records give the exact requested properties. Include the ordered_variant where
relevant, even if the English summary is abbreviated. units_ordered is the number of sale units,
never the number of pieces INSIDE one set. Use the unit description for contents. When a new constraint
refines an earlier question, answer the original question under that constraint.
Address each independent question using its indexed store facts (zero based). An available record proves
only fields it actually contains. Never report absence based on another lookup. Return and exchange
terms differ. An evidence hint is useful guidance, not an exhaustive requirement. Use what was already
provided. For missing evidence, say exactly what cannot be confirmed and give one feasible next step:
ask staff to verify that specific point, without inventing contact details, procedures or commitments.
Do not assert whether a separate process is required without a matching policy. Where controls are
automatically explained below, omit button instructions and their status. Distinguish taking note in
this conversation from a filed report. Never promise to pass on feedback or initiate a review.
When there is no store fact, do not suggest that a record search failed. Respond to the reported problem.
Answer naturally, do not expose these field names or echo the story."""
