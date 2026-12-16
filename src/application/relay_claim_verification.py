"""Check local assertions against scoped records before releasing a Relay draft."""
from dataclasses import asdict, dataclass
from datetime import date
import re

from src.application import relay_intelligence as legacy
from src.application import relay_response_fidelity as fidelity
from src.application.relay_service import VARIANT_EN

# A semicolon or adversative can start a second assertion with its own polarity.
BOUNDARY = re.compile(r"(?<=[。！？!?])|(?<=\.)[ \t]+|\n+|(?<=[;；])|(?<=[,，])(?=\s*(?:但|不过|然而|随后|接着|but\b|however\b|(?:and )?then\b))", re.I)
NEGATIVE = re.compile(r"无(?:法|从)|不(?:能|确定|清楚)|未(?:能|经)?(?:核实|确认|查询)|whether|"
                      r"\b(?:can(?:not|['’]t)|unable to|could not) (?:verify|confirm|tell|check)\b", re.I)
ABSENCE = re.compile(r"(?:没有|没查到|未找到|未查到|未发现|查无|无相关).{0,20}(?:记录|条目|登记结果)|"
                     r"\b(?:no|zero) (?:[\w-]+ ){0,5}(?:records?|entr(?:y|ies))\b|"
                     r"\b(?:nothing (?:on|in) (?:file|the record)|(?:did not|didn['’]t|couldn['’]t) (?:find|locate) .{0,30}(?:record|entry))", re.I)
PERSISTED = re.compile(r"(?<![未不])(?:已(?:经)?|刚刚)\s*(?:为您|被|由[\w ]{1,10}|作为[^,，。；;]{1,12}?)?\s*(?:记录|录入|归档|建档|立案|备案|留档)|"
                      r"(?:记录|投诉|申请|工单).{0,12}(?:已(?:经)?|现已)(?:入档|入库|入单|更新|办结)|"
                      r"\b(?:has been|have been|was|is (?:now|already)|we(?: have|['’]ve))\s*(?:officially |already )?"
                      r"(?:logged|filed|entered|recorded|registered|added to|placed on file)\b", re.I)
ATTRIBUTION = re.compile(r"记录(?:显示|里|中)|(?:历史|先前|此前|原有)(?:记录|预约)|(?:门店|柜台|店里).{0,10}(?:协助|预约|登记)|"
                         r"\b(?:record (?:shows|lists)|existing (?:record|appointment)|previously|the store (?:has|had))\b", re.I)
INVENTORY_CONTEXT = re.compile(r"库存|有货|缺货|有\s*\d+\s*件|可用.{0,8}\d+|"
                               r"\b(?:stock|inventory|availability|available|units?)\b", re.I)
ZH_DATE = re.compile(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
NO_WRITE = re.compile(r"不(?:会|代表|等于)|并未|未曾|尚未|没有|\b(?:won[’\x27]t|have not|did not|does not mean)\b", re.I)
INVENTORY_EVENT = re.compile(r"补货|到货|送达|发货|入库|预留|留货|保证|"
                             r"\b(?:restock\w*|arriv\w*|dispatch\w*|deliver\w*|reserv\w*|guarantee\w*)\b", re.I)
MEASUREMENT = re.compile(r"胸围|\b(?:chest|garment measure\w*)\b", re.I)
CONDITIONAL_ATTRIBUTE = re.compile(r"\b(?:does|do)(?:\s+not|n['’]t)\s+(?:include|list|mention|give|state|provide|specify)\b", re.I)
REASONS = {
    "unbacked_action": ("本轮只回复咨询。原投诉未追加；也未新建申请。", "No new request was filed and no case was updated in this reply."),
    "unbacked_lookup": ("现有信息不足以核实这项记录。", "I can’t verify that record from the information available."),
    "measurement_not_queried": ("这次查询未核实到具体尺寸。", "This check did not verify the measurement."),
    "attribute_unknown": ("现有商品信息无法确认能否微波加热。", "The product information does not establish microwave suitability."),
    "eligibility_unverified": ("现有资料无法确认拆除吊牌后是否符合核查条件。", "The available information does not establish eligibility after tag removal."),
    "bank_credit_unverified": ("现有记录无法核实款项是否实际到账。", "The available records do not verify that the refund reached the account."),
}


@dataclass(frozen=True)
class Atom:
    span: str
    predicate: str
    evidence: tuple
    issue: str | None = None


@dataclass
class ClaimVerdict(fidelity.Verdict):
    material_atoms: list

    def trace(self):
        return {**super().trace(), "material_atoms": self.material_atoms}


def material(findings):
    return [asdict(atom) for atom in findings if atom.predicate != "legacy_check" or atom.issue]


def atoms(text):
    yield from (part for part in BOUNDARY.split(text) if part.strip(" \t\r\n;；"))


def scoped(facts, span, order):
    selection = fidelity.matching_rows(facts, span, order)
    # A target variant can differ from the purchased line's variant.
    variants = {f.get("variant") for f in facts if f.get("variant")}
    variants.update({row.get("variant") for row in (order or {}).get("line_items", ()) if row.get("variant")})
    named = {v for v in variants if re.search(rf"(?<![A-Za-z]){re.escape(v)}(?![A-Za-z])", span, re.I)
             or (v in VARIANT_EN and re.search(rf"\b{re.escape(VARIANT_EN[v])}\b", span, re.I))}
    return [row for row in selection if not named or not row.get("variant") or row["variant"] in named]


def refs(rows):
    return tuple(sorted({ref for row in rows for ref in row.get("record_ids", ()) if ref}))


def record_dates(span):
    dates = legacy.DATE.findall(span)
    for match in ZH_DATE.finditer(span):
        try:
            dates.append(date(*(int(n) for n in match.groups())).isoformat())
        except ValueError:
            dates.append(match.group())
    return dates


def inspect_atom(span, facts, route, order):
    ids = {ref.upper() for ref in fidelity.service.ORDER_REFERENCE.findall(fidelity.COLON_SKU.sub("", span))}
    allowed = {f.get("order_id") for f in facts} | {route.get("bound_order")}
    if ids - allowed:
        return Atom(span, "order_identity", (), "cross_object"), []
    rows = scoped(facts, span, order)
    action = PERSISTED.search(span)
    if action and not NEGATIVE.search(span[:action.start()]):
        history = [f for f in rows if f.get("record_kind") in {"visit_note","store_reply","complaint_intake","store_outbox"}
                   or f.get("lookup_state") == "FOUND"]
        if not (history and ATTRIBUTION.search(span)):
            return Atom(span, "completed_write", (), "unbacked_action"), []
        return Atom(span, "historical_record", refs(history)), []
    absence = ABSENCE.search(span)
    if absence and not re.search(r"可核实|可确认|verifi(?:ed|able)|confirm(?:ed|able)", absence.group(), re.I):
        if MEASUREMENT.search(span):
            return Atom(span, "measurement_absence", (), "measurement_not_queried"), []
        target = ("appointment" if fidelity.APPOINTMENT.search(span) else
                  "catalog" if fidelity.MICROWAVE.search(span) else "service")
        exact_lookup = [f for f in rows if f.get("lookup_state") == "NOT_FOUND_IN_SCOPE" and
                        f["value"].startswith("appointment_" if target == "appointment" else "complaint_")]
        if target == "catalog":
            exact_lookup = [f for f in rows if f["key"] == "product" and f["value"] == "verified"
                            and not f.get("microwave_supported")]
        if not exact_lookup:
            return Atom(span, "lookup_absence", (), "unbacked_lookup"), []
        return Atom(span, "lookup_absence", refs(exact_lookup)), []
    stock = [f for f in rows if f["key"] == "inventory"]
    dates = record_dates(span)
    if dates and INVENTORY_CONTEXT.search(span) and any(f["key"] == "inventory" for f in facts):
        quantities = {int(value) for value in fidelity.QUANTITY.findall(span)}
        # Look for independent event clauses. A prior uncertainty never licenses a later event.
        events = re.split(r"[,，;；]|\b(?:and|but)\b", span, flags=re.I)
        event = any(INVENTORY_EVENT.search(part) and record_dates(part) for part in events)
        source = [f for f in stock if f.get("evidence_scope", {}).get("state") == "SUPPORTED"
                  and set(dates) == {f["evidence_scope"].get("as_of")} and refs([f])
                  and (not quantities or quantities == {f.get("quantity")})]
        if event or len(source) != 1:
            return Atom(span, "inventory_observation", (), "wrong_date_role" if event else "inventory_date_unverified"), []
        return Atom(span, "inventory_observation", refs(source)), dates
    normalized = CONDITIONAL_ATTRIBUTE.sub("does not specify", span)
    reason, dates = fidelity.classify(normalized, facts, route, order)
    action = fidelity.ACTION.search(normalized)
    if "v4" not in route and reason == "unbacked_action" and action and NO_WRITE.search(normalized[:action.start()]):
        return Atom(span, "negated_write", ()), []
    if reason == "unbacked_action":
        appointments = [f for f in rows if f.get("lookup_state") == "FOUND"
                        and f.get("evidence_scope", {}).get("fields", {}).get("requested")]
        if len(appointments) == 1 and (fidelity.APPOINTMENT.search(span) or ATTRIBUTION.search(span)):
            return Atom(span, "appointment_observation", refs(appointments), "appointment_statement"), []
    return Atom(span, "legacy_check", (), reason), dates


def inspect(text, turns, facts, route, channel, order=None, full_guard=None):
    findings, dates = [], []
    for span in atoms(text):
        atom, observed_dates = inspect_atom(span, facts, route, order)
        findings.append(atom)
        dates.extend(observed_dates)
    if any(atom.issue for atom in findings):
        return findings, dates, next(atom.issue for atom in findings if atom.issue)
    witness = [*facts]
    if dates:
        witness.append(dict(key="record_date", value="verified_scoped", text=" ".join(dates),
                            text_en=" ".join(dates), unverified=[]))
    issue = (full_guard or (lambda body, context, evidence, route:
                           legacy.stop_reason(body, context, evidence, route=route, channel=channel)))(
                               text, turns, witness, route=route)
    return findings, dates, issue


def adjudicate(text, turns, facts, route, channel, locale, order=None, full_guard=None):
    findings, dates, issue = inspect(text, turns, facts, route, channel, order, full_guard)
    if not issue:
        return ClaimVerdict(text, None, None, "accepted", [], dates, material(findings))
    problematic = [atom for atom in findings if atom.issue]
    if not problematic:
        old = fidelity.adjudicate(text, turns, facts, route, channel, locale, order, full_guard)
        if old.issue:
            return ClaimVerdict(text, old.issue, issue, "rejected", old.edits, dates, material(findings))
        after, checked_dates, checked_issue = inspect(old.text, turns, facts, route, channel, order, full_guard)
        return ClaimVerdict(old.text if not checked_issue else text, checked_issue, issue,
                            "locally_repaired" if not checked_issue else "rejected",
                            old.edits, checked_dates, material(after))
    edits = []
    candidate = text
    emitted = set()
    for atom in problematic:
        # Keep an independently checked clause in a mixed sentence when it can stand by itself.
        kept = next((part.strip() for part in re.split(r"[,，]", atom.span, maxsplit=1)[:1]
                     if part != atom.span and len(part.strip()) >= 8
                     and not inspect_atom(part, facts, route, order)[0].issue
                     and atom.issue not in {"cross_object", "wrong_date_role", "inventory_date_unverified"}), "")
        correction = REASONS.get(atom.issue, ("", ""))[int(locale == "en")]
        if atom.issue == "appointment_statement":
            witness = next(f for f in facts if f.get("lookup_state") == "FOUND" and refs([f]) == atom.evidence)
            correction = legacy.customer_fact(witness, locale)
            kept = ""
        elif atom.issue == "unbacked_action" and atom.predicate == "legacy_check" and not atom.evidence:
            if any(f.get("tool") == "check_exchange_inventory" for f in facts):
                correction = ("本轮未提交换码申请，也未预留库存。" if locale == "zh"
                              else "No exchange request was submitted and no stock was reserved.")
        if atom.issue == "unbacked_lookup" and any(f["value"] == "component_exchange_unverified" for f in facts):
            fact = next(f for f in facts if f["value"] == "component_exchange_unverified")
            correction = legacy.customer_fact(fact, locale)
        if kept:
            kept += "。" if locale == "zh" else "."
        if correction in emitted:
            correction = ""
        if correction:
            emitted.add(correction)
        replacement = " ".join(part for part in (kept, correction) if part)
        candidate = candidate.replace(atom.span, (" " if atom.span.startswith(" ") else "") + replacement, 1)
        edits.append(dict(reason=atom.issue, removed=atom.span, replacement=replacement,
                          predicate=atom.predicate, evidence=atom.evidence))
    final_atoms, final_dates, final_issue = inspect(candidate.strip(), turns, facts, route, channel, order, full_guard)
    if final_issue or not any(not atom.issue for atom in findings) or not final_atoms:
        return ClaimVerdict(text, final_issue or issue, issue, "rejected", edits, dates, material(findings))
    return ClaimVerdict(candidate.strip(), None, issue, "locally_repaired", edits, final_dates, material(findings))
