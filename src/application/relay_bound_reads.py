"""One alternative evidence boundary. Business permissions, receipts and approval logic are unchanged."""
from contextlib import closing

from src.application import relay_service as service
from src.application.relay_exchange import facts_for
from src.infrastructure.relay_exchange import quote


def targets(n):
    values={v.upper() for v in n.variants if v and v.casefold() in n.quote.casefold()}
    if not values and len(n.variants)==1:
        values={n.variants[0].upper()}
    return values


def select(plan,store,order,facts,decision,channel):
    """Do not let an unrelated purchased variant stand for requested stock."""
    scope={}
    more=[]
    for q,line,n in plan._reads:
        if not line:
            continue
        mode=q.event["read"]
        line_id=line["line_id"]
        variants=targets(n)
        if len(variants)!=1 or mode not in {"inventory","catalog"}:
            continue
        variant,=variants
        if mode=="inventory":
            scope.setdefault(line_id,set()).add(variant)
        if store is None:
            continue
        with closing(store.connect()) as db:
            data=quote(db,order["id"],line_id,variant)
        if data and data.get("target_sku"):
            wanted="check_exchange_inventory" if mode=="inventory" else "get_garment_measurements"
            for fact in facts_for(order,line,variant,data):
                if fact["tool"]==wanted and fact not in facts+more:
                    more.append(fact)
        elif mode=="inventory" and not any(f.get("line_id")==line_id and f["key"]=="inventory"
                and (f.get("variant") or "").upper()==variant for f in facts):
            more.extend(service.inventory(order,line,[variant]))
    kept=[]
    for f in facts:
        lid=f.get("line_id")
        if f["key"]=="inventory" and lid in scope and (f.get("variant") or "").upper() not in scope[lid]:
            continue
        kept.append(f)
    # This is the supported scope of the reply, never a new service route.
    boundary=dict(channel=channel,non_executing=True,excluded_count=len(facts)-len(kept),
                  current_questions=[n.quote for n in plan.needs if n.mode not in ("declined","problem")])
    return kept+more,dict(decision,read_boundary=boundary)


def limit(n,line,mode,facts,indices,state):
    variants=targets(n)
    if mode=="inventory":
        if variants:
            indices=[j for j in indices if (facts[j].get("variant") or "").upper() in variants]
        if not indices:
            return [],"NOT_QUERIED"
        if any(facts[j].get("value") in {"unknown","needs_variant"} for j in indices):
            state="UNKNOWN"
    if mode=="catalog" and variants:
        indices=indices+[j for j,f in enumerate(facts) if f.get("line_id")==line["line_id"]
                         and f.get("tool")=="get_garment_measurements"
                         and (f.get("variant") or "").upper() in variants]
    return indices,state


def writer_view(payload,route):
    """Hide automatic control copy from free text, keeping the original in the trace and offer."""
    payload["scope_limits"]=route["read_boundary"]
    auto=(route.get("service_plan") or {}).get("active_action_copy",[])
    # A missing control is a substantive capability limit. Preserve it verbatim.
    if auto==["staff_handoff_available"] and route["route"]=="human" and payload["channel"]=="chat":
        payload["available_path"]={"next_step":"already_explained_by_interface"}
        payload.pop("checked_service_path",None)
        for i,f in enumerate(payload["store_facts"]):
            if f["value"] in auto:
                payload["store_facts"][i]={"reserved_for_interface":True}
    return """
The listed reads are scoped permissions to state facts. Answer every current question in its own scope.
For an unsupported procedure or a precondition, neither confirm nor deny it. Say what the reviewer needs
to check. A status record is not a policy, possession is not submission, and a local note cannot promise
future contact. Missing or inaccessible fields are not proof of nonexistence. A different variant cannot
answer a stock or measurement question. Use only the matching variant. Give a practical, specific
verification step when a fact is missing. If the interface already explains a control, do not explain
that action, button or its status at all. Leave those sentences to the interface. Still respond to the
underlying problem and facts. Do not imply that you ran a search without a matching record."""
