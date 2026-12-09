"""Project persisted, scoped customer events into read-only management evidence."""

from collections import Counter
import json
import re

from src.domain.contracts import digest


def normalized(text):
    return re.sub(r"[\W_]+", "", text.casefold())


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
            rows.append(dict(
                id=digest([session["id"], object_id])[:24], channel="chat",
                label=chat.orders[object_id]["label"] if object_id else "未绑定订单",
                message_count=len(texts), texts=texts, kind=category, status=status, analysis_mode=mode,
                sentiment=(analysis or {}).get("expressed_sentiment", "unknown"),
                analysis_version=scope.get("analysis_id"), service_result=scope.get("service_result"), response_outcome=scope.get("last_outcome", "unknown"),
                issues=list(issues.values()), linked_case=ticket["case_id"] if ticket else None,
                ticket=ticket["id"] if ticket else None,
                verification=record.get("verification", {}).get("text") if record.get("verification") else None,
                receipt=record.get("receipt"), resolved=False))
    return rows


def overview(rows):
    counts = Counter(row["kind"] for row in rows)
    states = Counter(row["status"] for row in rows)
    grouped = Counter()
    for row in rows:
        if row["status"] == "withdrawn":
            continue
        for issue in row["issues"]:
            if issue["kind"] == "complaint":
                grouped[issue["source"]] += 1
    return dict(
        events=len(rows), counts=dict(counts), states=dict(states), complaint_sources=dict(grouped),
        service_results=dict(Counter(row["service_result"] for row in rows if row["service_result"])),
        analyzed=sum(row["analysis_mode"] != "unknown" for row in rows),
        offline=sum(row["analysis_mode"] == "offline" for row in rows),
        reviewed=sum(bool(row["receipt"]) for row in rows),
        mirrors=sum(bool(row["linked_case"]) for row in rows),
        members=[{k: row[k] for k in ("id", "label", "message_count", "kind", "status", "analysis_mode")}
                 for row in rows])
