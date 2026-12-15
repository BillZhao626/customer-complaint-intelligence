"""Build management measures from persisted issue evidence and scoped commerce IDs."""
from contextlib import closing
from collections import Counter, defaultdict
import json
import re
import sqlite3

from src.application.p7_m2_chat_insights import project, relation_row
from src.application.relay_intelligence import SOURCES
from src.application.relay_task_context import mentions
from src.domain.contracts import digest

TOPICS = {
    "leak": r"渗|漏|leak|ring of water|drip",
    "power": r"断电|没电|熄灭|switches? (?:itself )?off|cuts? out|los(?:e|es|ing) power",
    "comfort": r"磨脖|磨得|磨颈|疼|rub|chaf",
    "damage": r"裂|破损|crack|broken",
    "wrong_variant": r"颜色.{0,5}(?:错|发错)|色差|wrong colou?r|外袋.{0,18}蓝色",
    "missing_part": r"缺件|缺少|missing part|did not include",
}
SOURCES_BY_LABEL = {label: key for key, label in SOURCES.items()}
LOCATION_LABELS = {"NORTH": "北站店", "WEST": "西门店", "RIVER": "滨河店"}
LOCATION_TERMS = {"NORTH": r"北站(?:店)?|\bnorth station\b", "WEST": r"西门(?:店)?|\bwest gate\b",
                  "RIVER": r"滨河(?:店)?|\briverside\b"}
STATUS_WORDS = {
    "resolved": r"已(?:经)?解决|确认收到|退款.{0,8}(?:已|刚).{0,4}到|\bis resolved\b|\bi (?:have|got|received) (?:the|it|my)\b",
    "withdrawn": r"撤回|撤销投诉|withdraw|take back",
    "corrected": r"说错|更正|纠正|actually|correction|not .+ but",
}
STILL_OPEN = re.compile(r"没(?:有)?解决|未解决|尚未解决|不能解决|希望.{0,7}解决|"
                        r"not (?:yet )?resolved|still (?:open|unresolved)|if .{0,40}resolved", re.I)
CONTINUATION = re.compile(r"还是|依旧|仍|又|同一个|没好|\bstill\b|\bsame\b|\bagain\b", re.I)
NEGATED_LOCATION = re.compile(r"(?:不是|并非|而非|\bnot(?:\s+at)?(?:\s+the)?)\s*$", re.I)
OPEN = ("open", "replied_unresolved")


def issue_topic(issue):
    quote = issue["evidence"][0]
    explicit = next((topic for topic, pattern in TOPICS.items() if re.search(pattern, quote, re.I)), None)
    topic = issue.get("topic", "other")
    # Keep model classifications visible for analysis, but require a matching observation for automatic
    # cross-order grouping of a product problem. Other product issues remain visible in their case.
    if explicit and topic in {"other", "condition", explicit}:
        return explicit
    return topic


def witnessed_topic(issue):
    topic = issue_topic(issue)
    return topic if topic in TOPICS and re.search(TOPICS[topic], issue["evidence"][0], re.I) else None


def bound_item(order, issue):
    if not order:
        return None
    items = order["line_items"]
    for span in (issue["evidence"][0], issue["name"]):
        hits = [line for line in items if mentions(span, line)]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            # A short name may disambiguate an evidence sentence that includes a comparison item.
            continue
    return None


def branch_for(issue):
    if issue["source"] != SOURCES["store"]:
        return None
    text = issue["evidence"][0]
    hits = [site for site, pattern in LOCATION_TERMS.items()
            if any(not NEGATED_LOCATION.search(text[:match.start()])
                   for match in re.finditer(pattern, text, re.I))]
    if len(hits) == 1:
        return hits[0]
    # Multiple physical stores in the same evidence span remain unassigned unless the clause
    # immediately qualifying the proposed branch itself states the challenged store behaviour.
    name_hits = [site for site in hits if re.search(LOCATION_TERMS[site], issue["name"], re.I)]
    if len(name_hits) != 1:
        return None
    site = name_hits[0]
    explicit = re.search(r"(?:" + LOCATION_TERMS[site] + r").{0,14}(?:拒绝|不肯|不给|"
                         r"refused|wouldn.t|turned me away)", text, re.I)
    return site if explicit else None


def outcome_for(case, issue):
    state = issue.get("outcome")
    quote = issue.get("outcome_quote")
    turn = issue.get("outcome_turn")
    if not (state and quote):
        state, turn, quote = issue.get("state"), issue.get("turn"), issue["evidence"][0]
    if (state in STATUS_WORDS and isinstance(turn, int) and 0 < turn <= len(case["texts"])
            and case["texts"][turn - 1].count(quote) == 1
            and re.search(STATUS_WORDS[state], quote, re.I) and not STILL_OPEN.search(quote)):
        return state, {"turn": turn, "quote": quote}
    if issue.get("state") in {"historical", "corrected"}:
        return "historical", None
    if case["status"] in {"replied", "simulated_sent"} or case.get("receipt"):
        return "replied_unresolved", None
    return "open", None


def reported_category(issue):
    source = SOURCES_BY_LABEL.get(issue["source"], "unspecified")
    if issue["topic"] == "wrong_variant":
        return {"product": "product_specification", "shipping": "order_fulfillment"}.get(source, source)
    return "product_quality" if source == "product" and issue["kind"] == "complaint" else source


def scoped_issue(case, order, issue):
    item = bound_item(order, issue)
    branch = branch_for(issue)
    state, outcome_evidence = outcome_for(case, issue)
    topic = issue_topic(issue)
    group_topic = witnessed_topic(issue)
    row = dict(**{k: v for k, v in issue.items() if k != "topic"},
        id=digest([case["id"], issue.get("turn"), issue.get("start"), issue["source"], issue["name"]])[:20],
        topic=topic, group_topic=group_topic, order_id=case.get("order_id"),
        product_id=item["product_id"] if item else None, product=item["name"] if item else None,
        line_id=item["line_id"] if item else None, branch_id=branch, branch=LOCATION_LABELS.get(branch),
        issue_status=state, outcome_evidence=outcome_evidence, previous_mentions=[])
    if "analysis_state" in case:
        if issue["kind"] != "complaint":
            row["issue_status"] = "historical" if issue.get("state") == "historical" else "non_complaint"
            row["outcome_evidence"] = None
        if topic == "leak" and re.search(r"\bpuddle\b.{0,25}\bunder\b|\bwater\b.{0,20}\bunder\b",
                                         issue["evidence"][0], re.I):
            row["group_topic"] = topic
        row.update(sku=item["sku"] if item else None,
                   variant=item["variant"] if item else None,
                   reported_category=reported_category(row), verified_responsibility=None)
    return row


def evidence_key(issue):
    if issue["source"] == SOURCES["product"]:
        scope = (issue["product_id"], issue["line_id"]) if issue["product_id"] and issue["line_id"] else None
    elif issue["source"] == SOURCES["store"]:
        scope = issue["branch_id"]
    else:
        scope = issue["product_id"] or re.sub(r"[^\w]+", "", issue["name"].casefold())
    return (issue["source"], scope, issue["topic"]) if scope and issue["topic"] != "other" else None


def followups(chat):
    history = defaultdict(list)
    with chat.connect() as db:
        for row in db.execute("SELECT session,trace FROM chat_turns ORDER BY rowid"):
            trace = json.loads(row["trace"])
            if trace.get("suppressed"):
                continue
            issues = (trace.get("analysis") or {}).get("complaint_relations", [])
            key = digest([row["session"], trace.get("object") or ""])[:24]
            history[key].extend(issue for issue in issues if issue["kind"] in {"complaint", "negative_experience"})
    return history


def project_complaints(chat):
    histories = followups(chat)
    cases = []
    for case in project(chat):
        order = chat.orders.get(case["order_id"]) if case["order_id"] else None
        earlier = [row for issue in histories.get(case["id"], []) if (row := relation_row(case["texts"], issue))]
        issues = [scoped_issue(case, order, issue) for issue in case["issues"] if issue.get("turn")]
        if case.get("analysis_state", "complete") != "complete":
            cases.append(dict(case, issues=[]))
            continue
        history = [scoped_issue(case, order, issue) for issue in earlier]
        current = []
        for issue in issues:
            key = evidence_key(issue)
            quote = issue["evidence"][0]
            if issue["kind"] == "complaint" and key and (CONTINUATION.search(quote) or issue["outcome_evidence"]):
                previous = [item for item in history if item["turn"] < issue["turn"] and evidence_key(item) == key]
                for item in [*previous, *current]:
                    if item["kind"] in {"complaint", "negative_experience"} and item["turn"] < issue["turn"] and evidence_key(item) == key:
                        evidence = {"turn": item["turn"], "quote": item["evidence"][0], "kind": item["kind"]}
                        if evidence not in issue["previous_mentions"]:
                            issue["previous_mentions"].append(evidence)
                current = [item for item in current if not (
                    item["kind"] == "complaint" and item["turn"] < issue["turn"] and evidence_key(item) == key)]
            current.append(issue)
        cases.append(dict(**{k: v for k, v in case.items() if k != "issues"}, issues=current))
    return cases


def dashboard(cases, *, show_coverage=False):
    """Aggregate a bounded relational view without mutating product or experiment databases."""
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE issues (
            id TEXT PRIMARY KEY, case_id TEXT NOT NULL, order_id TEXT, product_id TEXT, product TEXT,
            topic TEXT NOT NULL, group_topic TEXT, branch_id TEXT, branch TEXT, source TEXT NOT NULL,
            status TEXT NOT NULL, repeated_mentions INTEGER NOT NULL)""")
        items = [dict(**issue, case_id=case["id"]) for case in cases for issue in case["issues"]
                 if issue["kind"] == "complaint"]
        refs = {item["id"]: dict(id=item["id"], case_id=item["case_id"], name=item["name"],
            order_id=item["order_id"], product=item["product"], source=item["source"],
            topic=item["topic"], branch=item["branch"], status=item["issue_status"],
            mentions=len(item["previous_mentions"])) for item in items}
        for item in items:
            if "sku" in item:
                refs[item["id"]].update(product_id=item["product_id"], sku=item["sku"],
                                        branch_id=item["branch_id"], reported_category=item["reported_category"])
        db.executemany("""INSERT INTO issues VALUES
            (:id,:case_id,:order_id,:product_id,:product,:topic,:group_topic,:branch_id,:branch,:source,
             :issue_status,:repeated_mentions)""",
            [dict(**item, repeated_mentions=len(item["previous_mentions"])) for item in items])
        active = "status IN ('open','replied_unresolved')"
        areas = {
            "sources": ("source", "source", active),
            "branches": ("branch_id", "branch", active + " AND branch_id IS NOT NULL"),
            "states": ("status", "status", "1"),
            "products": ("product_id", "product", "product_id IS NOT NULL AND status NOT IN ('withdrawn','corrected','historical')"),
        }
        groups = {}
        for label, (key, name, where) in areas.items():
            groups[label] = [dict(key=row["key"], label=row["label"], count=row["n"], ids=row["refs"].split(","))
                for row in db.execute(f"""SELECT {key} AS key, MIN({name}) AS label, COUNT(*) AS n,
                    GROUP_CONCAT(id) AS refs FROM issues WHERE {where} GROUP BY {key} ORDER BY n DESC,key""")]
        repeats = [dict(product_id=row["product_id"], product=row["product"], topic=row["group_topic"],
                        orders=row["orders"], count=row["n"], ids=row["refs"].split(","))
                   for row in db.execute("""SELECT product_id, MIN(product) AS product, group_topic,
                       COUNT(DISTINCT order_id) AS orders, COUNT(*) AS n, GROUP_CONCAT(id) AS refs
                       FROM issues WHERE product_id IS NOT NULL AND group_topic IS NOT NULL
                       AND source=? AND status NOT IN ('withdrawn','corrected','historical')
                       GROUP BY product_id, group_topic HAVING COUNT(DISTINCT order_id) >= 2
                       ORDER BY orders DESC, product_id, group_topic""", (SOURCES["product"],))]
        repeated = db.execute("SELECT COALESCE(SUM(repeated_mentions),0) FROM issues").fetchone()[0]
        for group in repeats:
            if "sku" in refs[group["ids"][0]]:
                group["skus"] = sorted({refs[key]["sku"] for key in group["ids"] if refs[key]["sku"]})
    priority = list(dict.fromkeys(ref for group in repeats for ref in group["ids"] if refs[ref]["status"] in OPEN))
    fields = ("id", "channel", "label", "order_id", "status", "analysis_mode", "analysis_state", "analysis_issue")
    summary = dict(**groups, repeats=repeats, priority=priority, issues=refs, repeated_mentions=repeated,
                   cases=[{k: case[k] for k in fields if k in case} for case in cases])
    if show_coverage or any("analysis_state" in case for case in cases):
        overall = Counter(case.get("analysis_state", "unavailable") for case in cases)
        summary["coverage"] = dict(total=len(cases), **{key: overall[key] for key in
                                    ("complete", "failed", "incomplete", "unavailable")})
        summary["without_active_complaint"] = [case["id"] for case in cases
            if case.get("analysis_state") == "complete" and not any(
                i["kind"] == "complaint" and i["issue_status"] in OPEN for i in case["issues"])]
        summary["coverage"]["without_active_complaint"] = len(summary["without_active_complaint"])
    return summary
