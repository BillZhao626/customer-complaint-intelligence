"""Stage 02B projection of the records already selected by R1."""
from decimal import Decimal
import re

from src.application import relay_service as service
from src.application.relay_intelligence import amounts
from src.application.relay_task_context import uses
from src.application.relay_task_r1 import R1RelayChat

MICROWAVE = r"\bmicrowav\w*\b|微波"
CLOSED_CARD = (r"(?:卡|账户).{0,10}(?:停用|注销|关闭|作废)|"
               r"\b(?:card|account)\b.{0,30}\b(?:closed|cancelled|canceled|deactivated)\b")


def project(order, current, fact):
    """Attach typed evidence at the original order/line/record scope."""
    fact = dict(fact)
    tool = fact["tool"]
    lines = {row["line_id"]: row for row in order["line_items"]}
    line = lines.get(fact.get("line_id"))
    record_ids = fact.get("record_ids", [])
    record = next((r for r in order["returns"] if r["id"] == fact.get("return_id")
                   and r["line_id"] == fact.get("line_id")), None)
    limits = dict.fromkeys(fact.get("unverified", ()), "UNKNOWN")
    data = {}
    state = None
    if tool == "get_order" and fact.get("line_counts"):
        items = []
        for count in fact["line_counts"]:
            row = lines[count["line_id"]]
            variant = service.VARIANT_EN.get(row["variant"], row["variant"])
            label = f"{count['ordered']} × {variant} {service.english_name(row)}"
            if fact["value"] == "packing_records":
                label += f" ({count['linked_to_shipments']} linked to recorded shipments)"
            items.append(label)
        fact["text_en"] = ("Order items: " + ", ".join(items) +
                           ". The order record does not verify what was inside the parcel.")
        if fact["value"] != "packing_records":
            fact["text"] += "订单记录无法核实包裹内实际收到的商品。"
        data["items"] = [dict(c, variant=lines[c["line_id"]]["variant"]) for c in fact["line_counts"]]
        limits["actual_parcel_contents"] = "NOT_QUERIED"
        state = "SUPPORTED"
    elif tool == "get_product" and line:
        record_ids = [line["product_id"]]
        data.update(sku=line["sku"], variant=line["variant"])
        if uses(current, MICROWAVE) and not uses(line["description"], MICROWAVE):
            fact.update(text="现有商品资料未说明所问部位能否放进微波炉，无法确认可以微波加热。",
                        text_en="The product information doesn't say whether the part you asked about "
                                "can go in a microwave.")
            limits["microwave_suitability"] = "UNKNOWN"
        # The selected catalog text is sufficient when it directly answers the question.
        state = "SUPPORTED" if not limits else "UNKNOWN"
    elif tool == "refund_status":
        rows = [r for r in order["refunds"] if r["id"] in record_ids and
                (record is None or r["return_id"] == record["id"])]
        if rows:
            data["refunds_cny"] = [{k: r[k] for k in ("id", "return_id", "amount_cents", "status", "updated_at")}
                                   for r in rows]
            state = "SUPPORTED"
        elif fact["value"] == "unknown" and (record or not order["refunds"]):
            state = "NOT_FOUND_IN_SCOPE"
        else:
            state = "UNKNOWN"
        limits.update(bank_credit="NOT_QUERIED", payment_channel="NOT_QUERIED")
        if record and state == "NOT_FOUND_IN_SCOPE":
            limits.update(return_page_state="NOT_QUERIED", open_status_cause="UNKNOWN")
        if uses(current, CLOSED_CARD):
            limits["closed_card_destination"] = "UNKNOWN"
        fact["as_of"] = max((r["updated_at"] for r in rows), default=None)
    elif tool == "check_inventory" and fact.get("variant"):
        quantity = fact.get("quantity")
        location = fact.get("stock_store_id") or fact.get("location") or order["store_id"]
        if "quantity" not in fact and line and location == order["store_id"]:
            matching = [r for r in order["line_services"][line["line_id"]]["availability_records"]
                        if r["variant"].casefold() == fact["variant"].casefold()
                        or service.VARIANT_EN.get(r["variant"], "").casefold() == fact["variant"].casefold()]
            if len(matching) == 1:
                row = matching[0]
                quantity = row["quantity"]
                fact.update(quantity=quantity, sku=row["sku"], as_of=row["checked_at"])
                if row["checked_at"] is not None:
                    record_ids = [f"{location}:{row['sku']}"]
            elif len(matching) > 1:
                # A requested option that maps to several SKU rows has no unique stock reading.
                quantity = None
                state = "CONFLICTING"
                fact.update(value="unknown", quantity=None, as_of=None,
                            text="该规格有多条商品记录，无法确认适用的库存数量。",
                            text_en="More than one item record matches that option, so I can't confirm the stock count.")
        data.update(location=location, sku=fact.get("sku"), variant=fact["variant"], quantity=quantity)
        if quantity is None:
            record_ids = []
        if state is None:
            state = "NOT_FOUND_IN_SCOPE" if quantity is None else "SUPPORTED"
        if quantity == 0:
            limits["positive_stock_at_observed_time"] = "CONTRADICTED"
        if fact.get("as_of") and fact["as_of"] < order["service"]["as_of"]:
            state = "STALE"
            fact["text"] = f"{fact['as_of']} 的库存记录为 {quantity} 件，无法确认当前库存。"
            fact["text_en"] = f"The stock record on {fact['as_of']} listed {quantity}; current stock is unconfirmed."
        limits["arrival_date"] = "NOT_QUERIED"
    elif tool == "return_shipment_status":
        state = ("SUPPORTED" if record_ids else "NOT_FOUND_IN_SCOPE" if record else "UNKNOWN")
        if record_ids and not fact.get("warehouse_receipt_confirmed"):
            limits["warehouse_intake_record"] = "NOT_FOUND_IN_SCOPE"
    elif tool == "shipment_status" and record_ids:
        state = "SUPPORTED"
        scan = next((s for s in order["shipments"] if s["id"] in record_ids), None)
        if scan:
            data.update(scan_location=scan["location"], scan_status=scan["status"], observed_on=scan["checked_at"])
        if fact["value"] == "shipped":
            limits.update(delivery_scan="NOT_FOUND_IN_SCOPE", actual_receipt="UNKNOWN")
    elif tool == "get_return_authorization" and record:
        state = "SUPPORTED"
        data.update(method=record["method"], postage_payer=record["postage_payer"])
    elif tool == "get_return_postage" and record:
        state = "SUPPORTED" if record_ids else "NOT_FOUND_IN_SCOPE"
        data.update(postage_cents=fact.get("postage_cents"), postage_payer=record["postage_payer"])
    elif tool == "check_policy" and line:
        policy = order["line_services"][line["line_id"]]["policy"]
        record_ids = [policy["id"]] if policy else []
        if policy:
            state = "SUPPORTED"
            key = "exchange_days" if fact["policy_action"] == "exchange" else "return_days"
            data.update(window_days=policy.get(key), effective_on=policy["effective_on"])
    elif tool == "service_record" and fact.get("record_kind") == "stock_history":
        state = "STALE"
    if state or limits:
        fact["record_ids"] = record_ids
        fact["evidence_scope"] = {key: val for key, val in dict(
            state=state, refs=record_ids, as_of=fact.get("as_of") if state != "NOT_FOUND_IN_SCOPE" else None,
            fields={k: v for k, v in data.items() if v is not None}, limits=limits,
        ).items() if val}
    return fact


class EvidenceRelayChat(R1RelayChat):
    build = "relay-stage02b-evidence"
    scoped_writer = True

    @staticmethod
    def complete_reply(reply, facts, task, locale, *, route):
        """Fill a missing amount only when a single scoped refund has a displayed status."""
        if route["route"] != "direct" or task["kind"] != "refund_status":
            return reply, None
        rows = [row for f in facts for row in f.get("evidence_scope", {}).get("fields", {}).get("refunds_cny", ())]
        if len(rows) != 1 or any(t.get("kind") == "refund_status" for t in task.get("other_tasks", ())):
            return reply, None
        row = rows[0]
        # Currency-less mentions are ambiguous; accept only an amount with explicit yuan units.
        amount = Decimal(row["amount_cents"]) / 100
        if ("¥", amount) in amounts(reply) or re.search(
                rf"(?<![\d.]){re.escape(format(amount, 'f'))}(?:\.0{{1,2}})?\s*(?:元|yuan\b|CNY\b)",
                reply, re.I):
            return reply, None
        status_pattern = {
            "processing": r"仍在处理|处理中|\b(?:still (?:in process|being processed)|processing|in progress)\b",
            "completed": r"退款.{0,12}(?:完成|完毕)|\b(?:marked complete|refund (?:is|was) complete)\b",
            "awaiting_return": r"等待.{0,8}退|awaiting the return",
        }.get(row["status"])
        if not status_pattern or not uses(reply, status_pattern):
            return reply, None
        sentence = (f"这笔退款的记录金额为 ¥{amount:.2f}。" if locale == "zh"
                    else f"The recorded refund amount is ¥{amount:.2f}.")
        return " ".join((reply, sentence)), dict(field="amount_cents", record=row["id"],
                                                return_id=row["return_id"], value=row["amount_cents"])

    @staticmethod
    def resolve_turn(store, order, task, current, *, plan, scope):
        facts, decision = R1RelayChat.resolve_turn(store, order, task, current, plan=plan, scope=scope)
        if order:
            facts = [project(order, current, fact) for fact in facts]
        return facts, decision
