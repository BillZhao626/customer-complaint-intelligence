"""Project persisted, scoped customer events into read-only management evidence."""

from collections import Counter
import json
import re

from src.domain.contracts import digest


def normalized(text):
    return re.sub(r"[\W_]+", "", text.casefold())


def relation_row(texts, issue):
    turn = issue["turn"]
    if not 0 < turn <= len(texts):
        return None
    if texts[turn - 1][issue["start"]:issue["end"]] != issue["evidence"][0]:
        return None
    return issue


def stage04a_mail(product, *, management=False, coverage=False):
    for item in product.list_cases():
        run = item["run"]
        builds = {"relay-stage04a", "relay-stage04a-r1", "relay-stage04b", "relay-stage04b-r1"}
        if management:
            builds.update({"relay-stage05a", "relay-stage06a", "relay-stage07a"})
        if run.config.parameters.get("product_build") not in builds:
            continue
        trace = run.metadata.get("relay_pilot", {})
        # Stage 04A live dispatch admits exact single emails.
        texts = [run.email.body]
        rows = [row for issue in trace.get("complaint_relations", [])
                if (row := relation_row(texts, issue)) is not None]
        receipt = item.get("receipt") or {}
        analysis_state = ("failed" if trace.get("analysis_issue") else
                          "complete" if trace.get("plan") and trace.get("analysis_run") else "unavailable")
        if management == "relay-events-v1" and analysis_state == "complete" and (
                not rows or len(rows) != len(trace.get("complaint_relations", []))):
            analysis_state = "failed"
        extra={}
        if management=='relay-v4':
            from src.application.relay_v4_scope import limit_record, turn_limits
            extra['turn_limits']=turn_limits([limit_record(trace)],texts,subject=run.email.subject)
        yield dict(**extra,id=item["case_id"], channel="email", label=run.email.subject, order_id=trace.get("bound_order"),
                   message_count=1, texts=texts,
                   kind=feedback_kind(rows), status=item["state"], analysis_mode="model" if rows else "unknown",
                   sentiment=(trace.get("analysis") or {}).get("expressed_sentiment", "unknown"),
                   service_result=trace.get("service_result"), analysis_version=trace.get("analysis_run", {}).get("request_id")
                       if trace.get("analysis_run") else None,
                   issues=rows, linked_case=item["case_id"], ticket=None, verification=None,
                   **(dict(analysis_state=analysis_state, analysis_issue=trace.get("analysis_issue"))
                      if coverage else {}),
                   receipt=receipt.get("receipt_id"), resolved=False)


def feedback_kind(issues):
    active = [issue for issue in issues if issue.get("state", "current") == "current"]
    if any(i["kind"] == "complaint" for i in active):
        return "complaint"
    if any(i["experience"] == "negative" for i in active):
        return "negative_experience"
    if any(i["kind"] == "praise" for i in active) and not any(i["kind"] == "inquiry" for i in active):
        return "praise"
    return "inquiry" if active else "unknown"


def project(chat):
    with chat.connect() as db:
        db.execute("BEGIN")
        sessions = db.execute("SELECT id,state FROM chat_sessions ORDER BY rowid DESC").fetchall()
        tickets = {}
        for item in db.execute("SELECT id,session,object,case_id,record FROM chat_tickets ORDER BY rowid"):
            tickets[(item["session"], item["object"])] = dict(item, record=json.loads(item["record"]))
    rows = []
    for session in sessions:
        for object_id, scope in json.loads(session["state"])["scopes"].items():
            texts = scope.get("texts", [])
            if not texts:
                continue
            raw = "\n".join(texts)
            ticket = tickets.get((session["id"], object_id))
            record = ticket["record"] if ticket else {}
            analysis = scope.get("analysis")
            mode = ("offline" if not scope.get("analysis_id") else "model") if analysis else "unknown"
            status = scope.get("status") or record.get("staff_summary", {}).get("status") or "open"
            issues = {}
            for issue in (analysis or {}).get("issues", []):
                evidence = list(dict.fromkeys(q for q in issue.get("evidence", []) if q and q in raw))
                if not evidence:
                    continue
                name = issue.get("object_name") or "未明确对象"
                kind = issue.get("issue_kind", "unknown")
                process = issue.get("business_process", "unclear")
                signature = (normalized(name), kind, process)
                prior = issues.get(signature)
                if prior:
                    prior["evidence"] = list(dict.fromkeys(prior["evidence"] + evidence))
                    continue
                issues[signature] = dict(name=name, kind=kind, source=process, evidence=evidence,
                                         sentiment=issue.get("sentiment", "unknown"),
                                         responsibility="未核实", experience=issue.get("experience_polarity", "unknown"),
                                         requests=issue.get("customer_requests", []))
            complaint = any(issue["kind"] == "complaint" for issue in issues.values())
            adverse = any(i["experience"] == "negative" for i in issues.values())
            category = "complaint" if complaint else "negative_experience" if adverse else (
                "praise" if re.search(r"表扬|感谢|谢谢|\bthank", raw, re.I) and
                not re.search(r"但是|不过|投诉|破损|\bbut\b", raw, re.I)
                else "inquiry" if issues or scope.get("route") == "direct" else "unknown")
            shown = list(issues.values())
            if analysis and "complaint_relations" in analysis:
                shown = [row for issue in analysis["complaint_relations"]
                         if (row := relation_row(texts, issue)) is not None]
                category = feedback_kind(shown)
            coverage = {}
            if getattr(chat, "build", None) == "relay-stage07a":
                analyzed_messages = scope.get("analysis_message_count", len(texts) if mode == "model" else 0)
                state = ("incomplete" if analyzed_messages < len(texts) else "failed"
                         if scope.get("analysis_issue") else "complete" if mode == "model" else "unavailable")
                if (getattr(chat, "complaint_management", False) == "relay-events-v1" and state == "complete"
                        and (not shown or len(shown) != len(analysis.get("complaint_relations", [])))):
                    state = "failed"
                coverage = dict(analysis_state=state, analysis_issue=scope.get("analysis_issue"),
                                business_execution=record.get("business"))
            rows.append(dict(
                id=digest([session["id"], object_id])[:24], channel="chat",
                order_id=object_id or None,
                label=chat.orders[object_id]["label"] if object_id else "未绑定订单",
                message_count=len(texts), texts=texts, kind=category, status=status, analysis_mode=mode,
                sentiment=(analysis or {}).get("expressed_sentiment", "unknown"),
                analysis_version=scope.get("analysis_id"), service_result=scope.get("service_result"), response_outcome=scope.get("last_outcome", "unknown"),
                issues=shown, linked_case=ticket["case_id"] if ticket else None,
                ticket=ticket["id"] if ticket else None,
                verification=record.get("verification", {}).get("text") if record.get("verification") else None,
                receipt=record.get("receipt"), resolved=False, **coverage))
    if getattr(chat, "grounded", False):
        rows.extend(stage04a_mail(chat.product, management=getattr(chat, "complaint_management", False),
                                 coverage=getattr(chat, "build", None) == "relay-stage07a"))
    return rows


def overview(rows, *, grounded=False):
    counts = Counter(row["kind"] for row in rows)
    states = Counter(row["status"] for row in rows)
    grouped = Counter()
    members = {}
    for row in rows:
        if row["status"] == "withdrawn":
            continue
        for issue in row["issues"]:
            if issue["kind"] == "complaint" and issue.get("state", "current") == "current":
                source = issue["source"]
                grouped[source] += 1
                members.setdefault(source, set()).add(row["id"])
    return dict(
        grounded=grounded, events=len(rows), counts=dict(counts), states=dict(states), complaint_sources=dict(grouped),
        source_members={source: sorted(ids) for source, ids in members.items()},
        service_results=dict(Counter(row["service_result"] for row in rows if row["service_result"])),
        analyzed=sum(row["analysis_mode"] != "unknown" for row in rows),
        offline=sum(row["analysis_mode"] == "offline" for row in rows),
        reviewed=sum(bool(row["receipt"]) for row in rows),
        mirrors=sum(bool(row["linked_case"]) and row["channel"]=="chat" for row in rows),
        members=[{k: row[k] for k in ("id", "label", "message_count", "kind", "status", "analysis_mode", "channel")}
                 for row in rows])
