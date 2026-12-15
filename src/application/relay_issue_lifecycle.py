"""Reconcile the read-only stock question with a grounded complaint issue list."""

import re

from src.application.relay_service import english_name
from src.application.relay_task_context import LOCATIONS, location_in


OUTLET_NAMES = {
    "NORTH": ("北站店", "North Station"),
    "WEST": ("西门店", "West Gate"),
    "RIVER": ("滨河店", "Riverside"),
}


def reconcile_stock_question(issues, needs, turns, task_context, order, locale, issue_type):
    """Use a validated current request and bound retail item for the outlet inquiry."""
    if not task_context or not order:
        return issues
    task = task_context["current_binding"]
    location = task.get("location")
    if task.get("kind") != "inventory" or location not in OUTLET_NAMES:
        return issues
    line = next((row for row in order["line_items"] if row["line_id"] == task.get("line_id")), None)
    if line is None or line["line_id"] in task.get("excluded_line_ids", ()):
        return issues
    choices = [need for need in needs if need.kind == "inventory" and need.mode == "question"
               and not need.separate and not need.review_needed and location_in(need.quote) == location]
    if len(choices) != 1:
        return issues
    need = choices[0]
    latest = len(turns)
    if turns[-1].count(need.quote) != 1:
        return issues
    prior = task_context.get("prior_task", {})
    changes_outlet = (prior.get("kind") == "inventory" and prior.get("location") in OUTLET_NAMES
                      and prior.get("location") != location and prior.get("line_id") == line["line_id"])
    reconciled = []
    found_current = False
    for issue in issues:
        shop = location_in(issue.evidence) or location_in(issue.object)
        # A genuine complaint, praise or adverse episode is independent of a stock query.
        if issue.source == "store" and issue.kind == "inquiry" and issue.state == "current":
            if issue.turn == latest and shop == location:
                found_current = True
            if changes_outlet and issue.turn < latest and shop == prior["location"]:
                issue = issue.model_copy(update={"state": "historical"})
        reconciled.append(issue)
    if found_current or len(reconciled) >= 6:
        return reconciled
    district = OUTLET_NAMES[location][int(locale == "en")]
    product = english_name(line) if locale == "en" else line["name"]
    reconciled.append(issue_type(
        object=f"{district} · {product}", source="store", sentiment="neutral", experience="unknown",
        kind="inquiry", claim="query", actor="customer", evidence=need.quote,
        request=need.quote[:160], turn=latest, state="current"))
    return reconciled


REMOTE_SUPPORT_STATEMENT = re.compile(
    r"(?:客服|网店|售后人员)(?:那边|人员)?\s*(?:曾经|上次|当时|之前)?\s*(?:说|要求|让|告知)"
    r"|\b(?:customer support|the (?:support )?agent|the online shop)\s+(?:told|said|asked|required)\b",
    re.IGNORECASE,
)


def locate_reported_issue(issue, turns):
    """Repair an incorrect turn only when the entire unedited span uniquely identifies another turn."""
    if issue.turn <= len(turns) and turns[issue.turn - 1].count(issue.evidence) == 1:
        return issue
    matches = [i for i, text in enumerate(turns, 1) if text.count(issue.evidence) == 1]
    if len(matches) != 1 or sum(text.count(issue.evidence) for text in turns) != 1:
        return None
    return issue.model_copy(update={"turn": matches[0]})


def reconcile_reported_actor(issue):
    """Attribute reported guidance to a stated speaker and its adjacent reported speech verb."""
    actor = REMOTE_SUPPORT_STATEMENT.search(issue.evidence)
    if issue.claim == "instruction" and issue.actor == "remote_support" and actor and issue.source == "after_sales":
        return issue.model_copy(update={"source": "support"})
    return issue
