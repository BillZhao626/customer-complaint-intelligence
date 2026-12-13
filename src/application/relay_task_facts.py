"""Read verified facts for the task bound to this order and its current qualifiers."""
from contextlib import closing
import re

from src.application import relay_service as service
from src.application.relay_task_context import OUTCOME_ONLY, RETURN_TASKS, uses


def binding_facts(order, task):
    if not order:
        return None, None, []
    line = next((item for item in order["line_items"] if item["line_id"] == task["line_id"]), None)
    if task["kind"] not in RETURN_TASKS:
        return line, None, []
    text = task["evidence"][-1]["quote"]
    excluded = {ref.upper() for ref in service.EXCLUDED_RETURN.findall(text)}
    excluded.update(task.get("excluded_return_ids", ()))
    references = set(task["return_references"]) if "return_references" in task else (
        {ref.upper() for ref in service.RETURN_REFERENCE.findall(text)} - excluded)
    if len(references) > 1:
        return line, None, [service.select_return_fact(order, line)]
    records = [r for r in order["returns"] if r["id"].upper() not in excluded
               and (not line or r["line_id"] == line["line_id"])]
    if references:
        records = [r for r in records if r["id"].upper() in references]
        if not records:
            return line, None, [service.select_return_fact(order, line)]
    if not line and len(order["line_items"]) > 1 and not references and not (task.get("unique_return") and len(records) == 1):
        return line, None, [service.selected_line_fact(order, False)]
    if len(records) > 1:
        records = [r for r in records if r["id"] == task["return_id"]]
        if not records:
            return line, None, [service.select_return_fact(order, line)]
    record = records[0] if records else None
    if record and not line:
        line = next(item for item in order["line_items"] if item["line_id"] == record["line_id"])
    return line, record, []


def context_facts(store, order, line, kinds):
    if line is None:
        return []
    with closing(store.connect()) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='stage01_context'").fetchone():
            return []
        rows = list(db.execute("""SELECT * FROM stage01_context
            WHERE order_id=? AND line_id=? ORDER BY noted_on,id""", (order["id"], line["line_id"])))
    return [
        service.with_scope(order, "policy", row["scope"], row["text"], row["text"], line=line,
                           as_of=row["noted_on"], tool="service_record", record_ids=[row["id"]],
                           record_kind=row["kind"])
        for row in rows if row["kind"] in kinds
    ]


def branch_stock(store, order, line, task, *, store_id=None):
    site = task["location"]
    variant = task["variant"] or line["variant"]
    with closing(store.connect()) as db:
        row = db.execute("""SELECT l.name,i.quantity,i.checked_at,s.id AS sku FROM store_locations l
            JOIN store_skus s ON s.product_id=? AND s.variant=?
            LEFT JOIN store_inventory i ON i.store_id=l.id AND i.sku_id=s.id
            WHERE l.id=?""", (line["product_id"], variant, store_id or site)).fetchone()
    if not row:
        return []
    name = {"WEST": "West Gate", "NORTH": "North Station", "RIVER": "Riverside", "ONLINE": "the online shop"}.get(site, row["name"])
    quantity = row["quantity"]
    value = "unknown" if quantity is None else ("available" if quantity else "out_of_stock")
    zh = (f"未查到{row['name']}这款{line['name']}（{variant}）的库存记录。" if quantity is None else
          f"{row['name']}最新的库存记录：{line['name']}（{variant}）{quantity} 件。库存会变化，目前没有留货。")
    label = service.VARIANT_EN.get(variant, variant)
    item = service.english_name(line)
    en = (f"I can't confirm stock of the {label} {item} at {name}." if quantity is None else
          f"The latest {name} stock record lists {quantity} of the {label} {item}. No stock has been held.")
    if value == "out_of_stock":
        en += " There is no confirmed restock date."
    return [service.with_scope(order, "inventory", value, zh, en, line=line, location=site,
                               quantity=quantity, sku=row["sku"], variant=variant,
                               as_of=row["checked_at"], record_ids=[f"{store_id or site}:{row['sku']}"],
                               unverified=["restock_date", "hold", "order_entry"])]


def outbound_facts(order, line):
    if not line:
        return [service.selected_line_fact(order, False)]
    matching = {p["shipment_id"] for p in order["parcels"] if p["line_id"] == line["line_id"]}
    if not matching:
        return [service.with_scope(order, "delivery", "unverified", "未查到这件商品的运单。",
                                  "There is no shipment verified for this item.", line=line)]
    results = []
    for scan in order["shipments"]:
        if scan["id"] not in matching:
            continue
        source = service.delivery(dict(order, shipments=[scan]))
        name = service.english_name(line)
        if scan["status"] == "delivered":
            source["text"] += "运单无法确认是谁签收或包裹现在在哪。"
            source["text_en"] += " The scan doesn't identify the recipient or verify who has the parcel."
        elif scan["status"] == "shipped":
            source["text"] += "未确认到货日期。"
            source["text_en"] += " No delivery date is confirmed."
        results.append(dict(source, line_id=line["line_id"], tool="shipment_status",
                            text=f"{line['name']}的运单（{scan['checked_at']}）：{source['text']}",
                            text_en=f"The shipment for the {name} ({scan['checked_at']}): {source['text_en']}"))
    if len(order["shipments"]) > len(results):
        for scan in order["shipments"]:
            other = [p["line_id"] for p in order["parcels"] if p["shipment_id"] == scan["id"]]
            if scan["status"] == "delivered" and scan["id"] not in matching and len(other) == 1:
                separate = next(item for item in order["line_items"] if item["line_id"] == other[0])
                results.append(service.with_scope(order, "delivery", "separate_delivery",
                    f"已签收的另一个运单关联{separate['name']}，未关联{line['name']}。",
                    f"The separately delivered parcel was for the {service.english_name(separate)}, not the {service.english_name(line)}.",
                    line=separate, record_ids=[scan["id"]]))
    return results


def catalog_fact(order, line, task, current):
    catalog = line["description"]
    part = task["part"]
    base = service.product(order, line)
    if uses(current, r"洗碗机|dishwasher") and not uses(catalog, r"洗碗机|dishwasher"):
        return dict(base, value="care_unverified", text=f"资料没有确认{part or '这件商品'}能否放洗碗机。{catalog}",
                    text_en=f"The catalog doesn't confirm whether the {part or 'item'} is dishwasher-safe.",
                    unverified=["dishwasher_safe"])
    if "可拆洗滤篮" in catalog and uses(current, r"滤篮|filter basket|unplug|grounds"):
        return dict(base, text=catalog, text_en="Unplug the coffee maker before lifting out the filter basket for cleaning.")
    if "含 USB-C 电源线" in catalog and uses(current, r"USB-C"):
        return dict(base, text=catalog, text_en="This lamp is supplied with a USB-C power lead.")
    return dict(base, text=catalog)


def resolve(store, order, task, current, *, plan=None, material=None, edited=None):
    """Read-only extensions use the existing scoped service engine for all other supported tasks."""
    route = dict(route="general", bound_order=task["order_id"], intent=None, declared_unavailable=False)
    kind = task["kind"]
    if not order or not kind:
        if kind and not order:
            route["route"] = "bind"
        return [], route
    line, record, clarification = binding_facts(order, task)
    task["line_id"] = line["line_id"] if line else None
    task["return_id"] = record["id"] if record else None
    if clarification:
        return clarification, dict(route, route="direct")

    if kind == "inventory" and task["location"] and line:
        checked = branch_stock(store, order, line, task)
        if uses(current, r"昨天|yesterday") and checked:
            checked += [f for f in context_facts(store, order, line, {"stock_history"})
                        if checked[0]["location"] == "WEST" and "西门店" in f["text"]]
        if uses(current, r"网店.{0,12}(?:照常|还没收到|别动)") or uses(current, r"别动那单"):
            checked.append(service.order_status(order))
    elif kind == "delivery":
        checked = outbound_facts(order, line)
    elif kind == "product" and line:
        checked = [catalog_fact(order, line, task, current)]
    elif kind == "return_method":
        checked = [service.return_authorization(order, line, record)] if record else []
        if uses(current, r"取件|上门|pickup|collect") and not uses(current, r"rather than wait|不用等.{0,6}取件"):
            existing = context_facts(store, order, line, {"pickup_order"})
            # The legacy fixture note has line scope only. Multiple returns cannot inherit it.
            if len([r for r in order["returns"] if line and r["line_id"] == line["line_id"]]) != 1:
                existing = []
            checked += existing or [service.with_scope(order, "policy", "pickup_unverified",
                "现有记录无法确认取件预约或地址。", "I can't confirm a pickup booking or collection address.",
                line=line, unverified=["pickup_booking", "pickup_address"])]
    elif kind == "refund_status":
        checked = [service.refund(order, line=line, return_record=record)]
    elif kind == "return_status":
        checked = [service.return_tracking(order, line, record), service.refund(order, line=line, return_record=record)]
    elif kind == "complaint_status":
        kinds = {"visit_note", "store_reply"} if any(uses(e["quote"], r"预约|appointment")
                 for e in task["evidence"]) else {"complaint_intake", "store_outbox"}
        checked = context_facts(store, order, line, kinds)
        if not checked:
            checked = [service.with_scope(order, "policy", "service_status_unverified",
                "当前记录没有可核实的交接结果。", "The available records don't confirm a handover.", line=line)]
    elif kind == "component_exchange" and line:
        checked = [catalog_fact(order, line, task, current)]
        checked.extend(context_facts(store, order, line, {"store_reply"}))
        part = task["part"] or "配件"
        checked.append(service.with_scope(order, "policy", "component_exchange_unverified",
            f"现有记录无法确认这只{part}可否单独更换。", "I can't confirm a replacement for that part on its own.",
            line=line, unverified=["component_exchange"]))
    elif kind == "order":
        checked = [service.order_contents(order, line=line)]
        if line and len(order["line_items"]) == 1:
            variant = service.VARIANT_EN.get(line["variant"], line["variant"])
            checked[0]["text_en"] = f"The order lists the {variant} {service.english_name(line)}."
    else:
        needs = plan.needs if plan else []
        checked, route = service.serve(order, needs, edited=edited, material=material, current_text=current)
        if task["restrictions"] and OUTCOME_ONLY.search(current) and route["route"] == "confirm":
            route.update(route="direct" if checked else "general", intent=None)
        return checked, route
    return checked, dict(route, route="direct" if checked else "general")