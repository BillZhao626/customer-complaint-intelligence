"""Complaint-specific fields added to the existing single joint interpretation."""
from typing import Literal

from pydantic import Field

from src.application.relay_intelligence import LifecycleIssue
from src.application.relay_service_plan import ServicePlan

Topic = Literal["leak", "power", "comfort", "damage", "wrong_variant", "missing_part", "condition",
                "delivery", "counter_service", "instruction", "delay", "payment", "other"]


class ComplaintIssue(LifecycleIssue):
    topic: Topic = "other"
    outcome: Literal["none", "resolved", "withdrawn", "corrected"] = "none"
    outcome_quote: str = Field(default="", max_length=180)


class ComplaintPlan(ServicePlan):
    issues: list[ComplaintIssue] = Field(min_length=1, max_length=6)


def compact_schema(schema):
    """Drop UI titles from the wire representation, retaining every validation field."""
    if isinstance(schema, list):
        return [compact_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    result = {}
    for key, value in schema.items():
        if key == "title":
            continue
        if key in {"properties", "$defs"}:
            result[key] = {name: compact_schema(field) for name, field in value.items()}
        else:
            result[key] = compact_schema(value)
    return result


COMPLAINT_INSTRUCTIONS = """For each issue, choose a narrow topic. Product problems can be leak, power,
comfort, damage, wrong_variant, missing_part, or condition. Service problems can be delivery,
counter_service, instruction, delay, or payment. Use other when it is unclear. Never replace
two independent problems with a general label. Repetition about the same occurrence is one issue.
Use negative_experience for a plain adverse report without objection, but a durable defect that
prevents intended use can be an implicit complaint. On the current issue anchor include the object
and actual adverse outcome or challenged instruction. Take care across turns: an outcome for the
delivery or refund does not close the item defect. If a previous complaint explicitly ended,
retain that complaint with its original source and type, and set outcome plus a contiguous,
literal outcome_quote from the latest customer turn. A refusal of a proposed remedy alone does
not withdraw a complaint. A reply or plan alone does not resolve it. A store is the complaint
source only for a challenged store interaction. A named shopping location is not a complaint target.
Keep speaker and reported issue distinct, and do not infer actual responsibility."""

RESEARCH_SOURCE_INSTRUCTIONS = """First identify every material, independently actionable matter
with its own literal customer clause and order item. Keep a separate product question or praise
beside a complaint; ordinary questions, fit preferences and bare references are not complaints.
Then choose source from the event described by that clause:
- shipping: delivery, missing parcel, or a different ordered variant/item was picked and delivered;
  use topic wrong_variant for the latter even if the packaging label matched the order.
- product: malfunction, damage or the correctly ordered and labelled item allegedly does not meet
  its advertised specification; use topic wrong_variant for a disputed specification.
- store: a disputed action by a physical branch; exclude branch names explicitly corrected or negated.
- support: a disputed online support action or instruction, even when it involves a product or delivery.
- after_sales: an actual return, refund or exchange process issue, or a query about that process.
Source is a reported process, not established responsibility. Keep companion items on the bound
order when the customer or supplied order list identifies them. A condition, request to log feedback,
or proposal alone is not business execution. For a closure keep the original incident evidence and
the separate literal statement that resolves, withdraws or corrects it. For water pooling under
a machine during ordinary use, classify the symptom as leak without diagnosing the cause."""
