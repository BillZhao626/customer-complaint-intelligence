"""Bind interpreted service needs to verified order lines and authorized review paths."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from src.application import p7_m2_service_facts as facts

ServiceKind = Literal[
    "delivery", "return_tracking", "missing", "return", "exchange", "refund_status", "refund_options", "refund_only",
    "inventory", "product", "order", "complaint", "human",
]
REVIEW_NAMES = {
    "delivery": "核对物流异常", "return_tracking": "核对物流异常", "missing": "核查缺件", "return": "核对退货资格",
    "exchange": "核对换货资格", "refund_status": "核查退款进度",
    "refund_options": "核对售后资格", "refund_only": "核对售后资格", "complaint": "核查投诉",
}
REVIEW_EN = {
    "delivery": "delivery review", "return_tracking": "return shipment review", "missing": "packing review", "return": "return review",
    "exchange": "exchange review", "refund_status": "refund status review",
    "refund_options": "after-sales review", "refund_only": "refund options review", "complaint": "complaint review",
}
PRODUCT_EN = {
    "BAG": "canvas bag", "TOP": "top", "KNIT": "cardigan", "SHOE": "running shoes",
    "PANT": "trousers", "SHIRT": "linen shirt", "MUG": "insulated cup", "MAT": "yoga mat",
    "LAMP": "reading lamp", "HEAD": "earbuds", "PACK": "backpack",
    "GLASS": "glass food container", "CHAIR": "folding chair", "COFFEE": "coffee maker",
    "TOWEL": "towel set", "CASE": "packing bags",
}
ITEM_TERMS = {
    "SHOE": ("shoe", "shoes", "trainer", "trainers", "sneaker", "sneakers"),
    "PANT": ("pants", "trousers"), "GLASS": ("container", "盒盖", "lid"),
    "HEAD": ("headphones", "earphones", "earbud", "earbuds"), "MUG": ("cup", "bottle", "tumbler", "mug"),
    "TOWEL": ("towel", "towels"), "LAMP": ("lamp", "light"), "COFFEE": ("coffee machine",),
}
LINE_SCOPED = frozenset(("return", "exchange", "refund_only", "inventory", "product"))
VARIANT_EN = {"黑色": "black", "蓝色": "blue", "标准款": "standard"}


class Need(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: ServiceKind
    mode: Literal["question", "problem", "request", "declined"]
    quote: str = Field(min_length=1, max_length=480)
    item: str = Field(max_length=100)
    separate: bool
    variants: list[str] = Field(max_length=4)
    condition: str = Field(max_length=480)
    review_needed: bool


def english_name(line):
    return PRODUCT_EN.get(line["product_id"], line["name"])


def line_for(order, need, *, require_item_match=False):
    if need.separate:
        return None
    lines = order["line_items"]
    if len(lines) == 1 and not require_item_match:
        return lines[0]
    hint = need.item.strip().casefold()
    if len(hint) < 2:
        return None

    def matches(line):
        name = line["name"].casefold()
        return (hint in name or name in hint or any(
            re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", hint)
            for word in (english_name(line), *ITEM_TERMS.get(line["product_id"], ()))
        ))

    found = [line for line in lines if matches(line)]
    return found[0] if len(found) == 1 else None


def with_scope(order, key, value, zh, en, *, line=None, **fields):
    return dict(facts.result(order, key, zh, value), text_en=en,
                line_id=line["line_id"] if line else None, **fields)


def delivery(order):
    scans = order["shipments"]
    descriptions = {
        "pickup": ("已到自提点，尚未签收。", "The parcel is at the pickup point, awaiting collection."),
        "shipped": ("已发出，尚未签收。", "The outbound parcel has shipped and has no delivery scan."),
        "delivered": ("该运单显示已签收。", "The carrier marked this outbound parcel delivered."),
    }
    if len(scans) == 1:
        scan = scans[0]
        zh, en = descriptions.get(scan["status"], (order["delivery"], "The outbound delivery record is incomplete."))
        if scan["status"] == "shipped" and scan["location"]:
            zh = f"包裹已发出，最新一条物流记录在{scan['location']}，尚未签收。"
            location = "the city sorting hub" if scan["location"] == "市内中转站" else scan["location"]
            en = f"The latest outbound scan is at {location}; there is no delivery scan."
        if scan["status"] == "pickup" and scan["location"]:
            zh = f"包裹已到{scan['location']}，尚未签收。"
            location = "West Gate" if scan["location"] == "西门自提点" else scan["location"]
            en = f"The parcel is awaiting collection at {location}."
        if scan["status"] == "pickup":
            zh = f"最近的出库物流记录（{scan['checked_at']}）：{zh}这条记录无法确认包裹目前是否仍在自提点或已经退回。"
            en = f"Latest outbound scan ({scan['checked_at']}): {en} The record cannot verify if it's still there or was sent back."
        return with_scope(order, "delivery", scan["status"], zh, en, as_of=scan["checked_at"],
                          record_ids=[scan["id"]], reverse_scan="unverified",
                          unverified=["reverse_receipt", "arrival_date", "shipping_notification"])
    if scans:
        status_rows = [descriptions.get(scan["status"], ("状态未知", "status unknown")) for scan in scans]
        return with_scope(order, "delivery", "multiple",
                          " ".join(f"包裹 {i}：{v[0]}" for i, v in enumerate(status_rows, 1)),
                          " ".join(f"Parcel {i}: {v[1]}" for i, v in enumerate(status_rows, 1)),
                          record_ids=[scan["id"] for scan in scans], reverse_scan="unverified",
                          unverified=["reverse_receipt", "arrival_date", "shipping_notification"])
    en = {"processing": "The order is being prepared and has not shipped.",
          "cancelled": "The order record shows it was cancelled."}
    return with_scope(order, "delivery", order["status"], order["delivery"],
                      en.get(order["status"], "There is no verified outbound scan."), record_ids=[],
                      unverified=["arrival_date", "shipping_notification"])


def order_contents(order, *, packing=False, line=None):
    lines = [line] if line else order["line_items"]
    zh, en, counts = [], [], []
    for row in lines:
        number = row["line_id"]
        ordered = row["quantity"]
        recorded = sum(p["quantity"] for p in order["parcels"] if p["line_id"] == number)
        zh.append(f"{row['name']} {row['variant']} ×{ordered}")
        en.append(f"{ordered} × {english_name(row)}")
        if packing:
            zh[-1] += f"，发运记录关联 {recorded} 件"
            en[-1] += f" ({recorded} linked to recorded shipments)"
        counts.append(dict(line_id=number, sku=row["sku"], ordered=ordered, linked_to_shipments=recorded))
    zh_text, en_text = "订单含 " + "、".join(zh) + "。", "Order items: " + ", ".join(en) + "."
    if packing:
        zh_text += "运单及关联件数无法证实包裹内实际收到几件。"
        en_text += "A shipment link does not verify what was inside the parcel."
    return with_scope(order, "order", "packing_records" if packing else "verified",
                      zh_text, en_text, line=line, line_counts=counts)


def refund(order):
    rows = order["refunds"]
    if not rows:
        return with_scope(order, "refund", "unknown", "这笔订单暂时查不到退款记录。",
                          "I couldn't find a refund record for this order.", record_ids=[])
    zh_status = {"awaiting_return": "尚未发起，记录仍在等待退回商品",
                 "processing": "已受理，款项仍在处理中", "completed": "进度显示为完成"}
    en_status = {"awaiting_return": "has not been issued; the record is awaiting the return",
                 "processing": "is still being processed", "completed": "is marked complete in the refund record"}
    zh, en = [], []
    for row in rows:
        amount = f"¥{row['amount_cents']/100:.2f}"
        zh.append(f"{amount} 的退款{zh_status[row['status']]}，更新于 {row['updated_at']}。")
        en.append(f"The {amount} refund {en_status[row['status']]}.")
    zh.append("这条记录无法核实退件签收或支付渠道实际到账。")
    en.append("The refund record cannot verify return delivery or when funds appear in your account.")
    return with_scope(order, "refund", rows[0]["status"] if len(rows) == 1 else "multiple",
                      " ".join(zh), " ".join(en), record_ids=[r["id"] for r in rows],
                      unverified=["bank_credit", "payment_channel", "new_charge", "reverse_receipt"])


def policy(order, line, kind):
    scoped = order["line_services"][line["line_id"]]
    rule = scoped["policy"]
    exchange = kind == "exchange"
    action, action_en = ("换货", "exchange") if exchange else ("退货", "return")
    days = rule.get("exchange_days" if exchange else "return_days") if rule else None
    name = line["name"]
    name_en = english_name(line)
    if order["entry"] == "closed":
        zh, en, state = (f"{name}的常规售后入口已关闭，{action}资格可由客服核查。",
                         f"The usual returns entry is closed for the {name_en}. Support can review {action_en} eligibility.",
                         "closed")
    elif days is None:
        zh, en, state = (f"这款{name}的记录没有明确列出{action}规则，可请客服查清。",
                         f"The records do not specify the {action_en} policy for this item. Support can check what applies.",
                         "unknown_policy")
    elif scoped["days_from_delivery"] is None:
        zh, en, state = (f"{name}的{action}核查期限为签收后 {days} 天，目前缺少可核实的签收日期。",
                         f"The {action_en} review window is {days} days after delivery; no delivery date is verified.",
                         "pending_delivery")
    elif not (0 <= scoped["days_from_delivery"] <= days):
        zh, en, state = (f"{name}已超出签收后 {days} 天的常规{action}期限。",
                         f"The {name_en} is outside the usual {days}-day {action_en} window.",
                         "outside_window")
    else:
        zh, en, state = (f"{name}仍在签收后 {days} 天的{action}核查期内。客服核对商品情况后确认处理结果。",
                         f"The {name_en} is within its {days}-day {action_en} review window, subject to an item check.",
                         "within_window")
    unknown = ["eligibility_decision"]
    if kind == "return":
        unknown.extend(["return_method", "postage", "return_address", "extension"])
    return with_scope(order, "eligibility", state, zh, en, line=line, policy_action=action_en,
                      policy_id=rule["id"] if rule else None, unverified=unknown)


def inventory(order, line, variants):
    records = order["line_services"][line["line_id"]]["availability_records"]
    availability = {name.casefold(): row for row in records
                    for name in (row["variant"], VARIANT_EN.get(row["variant"], row["variant"]))}
    for requested in variants or [""]:
        checked = availability.get(requested.casefold())
        quantity = checked["quantity"] if checked else None
        variant = checked["variant"] if checked else requested
        if not variant:
            zh, en, status = "请告诉我想查的规格。", "Which size or option would you like me to check?", "needs_variant"
        elif quantity is None:
            zh = f"目前查不到 {variant} 的库存数量。"
            en, status = f"I don't have a confirmed stock count for {variant}.", "unknown"
        elif quantity:
            zh, en, status = f"{variant} 当前有货。", f"{variant} is in stock.", "available"
        else:
            zh, en, status = f"{variant} 当前无货。", f"{variant} is out of stock.", "unavailable"
        yield with_scope(order, "inventory", status, zh, en, line=line, variant=variant,
                         as_of=checked["checked_at"] if checked else None,
                         unverified=["order_entry", "restock_date"])


def product(order, line):
    variants = "、".join(r["variant"] for r in order["line_services"][line["line_id"]]["availability_records"])
    zh = f"{line['name']}：{line['description']} 已记录规格：{variants}。"
    return with_scope(order, "product", "verified", zh, "", line=line)


def selected_line_fact(order, separate):
    if separate:
        return with_scope(order, "order", "separate_item",
                          "另一个商品未与当前订单关联，需要先确认其订单或商品。",
                          "The other item is not identified on this order. Its order or item details are needed.")
    names = "、".join(line["name"] for line in order["line_items"])
    en = ", ".join(english_name(line) for line in order["line_items"])
    return with_scope(order, "order", "select_item", f"这笔订单含 {names}，需确认要核对哪件。",
                      f"This order contains {en}. Which item should I check?")


def tools_for(order, kind, line, variants, *, material=None):
    if kind == "delivery":
        return [delivery(order)]
    if kind == "return_tracking":
        reverse = with_scope(order, "delivery", "return_unverified", "目前没有能核实退回包裹是否已收件的记录。",
                             "The available records cannot confirm whether we received the return.",
                             tool="return_shipment_status", reverse_scan="unverified", unverified=["reverse_receipt"])
        return [reverse, delivery(order)] if any(s["status"] == "pickup" for s in order["shipments"]) else [reverse]
    if kind in ("refund_status", "refund_options"):
        checked = [refund(order)]
        if kind == "refund_options" and order["status"] == "cancelled":
            checked.insert(0, delivery(order))
        return checked
    if kind in ("missing", "order"):
        return [order_contents(order, packing=kind == "missing", line=line if kind == "missing" else None)]
    if kind == "product":
        return [product(order, line)]
    if kind == "inventory":
        return list(inventory(order, line, variants))
    if kind == "refund_only":
        return [with_scope(order, "policy", "refund_options_unknown",
                           "现有规则没有说明这件商品是否可不退货直接退款。",
                           "The available policy doesn't say whether a refund without a return applies here.",
                           line=line)]
    if kind in ("return", "exchange"):
        checked = policy(order, line, kind)
        if material and material["status"] == "received":
            checked["text"] += "已收到这笔订单的照片，照片内容仍待核。"
            checked["text_en"] += " We have the photo; it is pending review."
        return [checked] + (list(inventory(order, line, variants)) if kind == "exchange" and variants else [])
    return []


def serve(order, needs, *, material=None, unavailable=False, human_requested=False, edited=None,
          current_text=None, service_complaint_quotes=()):
    findings, offers = [], []
    active = [need for need in needs if need.mode != "declined"]
    route = dict(route="general", declared_unavailable=unavailable,
                 bound_order=order["id"] if order else None, intent=None)
    if human_requested:
        route["route"] = "human"
        if edited and edited.get("edited") and all(n.kind in ("human", edited.get("service_kind")) for n in active):
            route["intent"] = edited
    if not order:
        if route["route"] != "human" and any(n.kind not in ("human", "complaint") for n in active):
            route["route"] = "bind"
        return findings, route

    for need in active:
        line = line_for(order, need, require_item_match=need.kind == "complaint")
        service_complaint = need.kind == "complaint" and any(
            need.quote in q or q in need.quote for q in service_complaint_quotes)
        separate_item = need.separate and need.kind != "human" and not service_complaint
        if separate_item or (need.kind in LINE_SCOPED and not line):
            findings.append(selected_line_fact(order, separate_item))
            continue
        edit_matches = bool(edited and edited.get("edited") and line and
                            edited.get("line_id") == line["line_id"] and edited.get("service_kind") == need.kind)
        if edit_matches:
            latest = current_text or need.quote
            current_variants = [v for v in need.variants if re.search(
                rf"(?<![A-Za-z0-9]){re.escape(v)}(?![A-Za-z0-9])", latest, re.I)]
            prior_size = [edited["size"]] if edited.get("size") else []
            condition = need.condition if need.condition and need.condition in latest else edited["condition"]
            need = need.model_copy(update=dict(variants=current_variants or prior_size, condition=condition))
        variants = need.variants
        if edit_matches:
            entries = order["line_services"][line["line_id"]]["availability_records"]
            catalog = {row["variant"].casefold() for row in entries}
            variants = [v for v in variants if v.casefold() in catalog or
                        any(v.casefold() == label for label in VARIANT_EN.values())]
        if need.kind == "inventory" and not variants:
            variants = [
                row["variant"] for row in order["line_services"][line["line_id"]]["availability_records"]
                if any(re.search(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", need.quote, re.I)
                       for name in (row["variant"], VARIANT_EN.get(row["variant"], row["variant"])))
            ]
        checked = tools_for(order, need.kind, line, variants, material=material)
        findings.extend(checked)
        if need.kind not in REVIEW_NAMES:
            continue
        blocked = any(f["value"] in ("closed", "unknown_policy", "outside_window") for f in checked)
        if (need.review_needed or blocked or need.mode == "request"
                or need.kind in ("missing", "complaint") and need.mode == "problem"):
            offers.append((need, line, edit_matches))

    if route["route"] == "human":
        return findings, route
    unique = {(n.kind, line["line_id"] if line else None): (n, line, changed) for n, line, changed in offers}
    offers = list(unique.values())
    if len(offers) > 1:
        explicit = [offer for offer in offers if offer[0].mode == "request"]
        if len(explicit) == 1:
            # A reported service issue can explain the requested operation without becoming a second operation.
            offers = explicit
    if len(offers) == 1:
        need, line, edit_matches = offers[0]
        route.update(route="confirm", intent=dict(
            goal=REVIEW_NAMES[need.kind], service_kind=need.kind, line_id=line["line_id"] if line else None,
            size=need.variants[0] if len(need.variants) == 1 else "",
            condition=need.condition, edited=edit_matches))
    elif findings:
        route["route"] = "direct"
    unique_facts = {(f["key"], f["text"], f["line_id"]): f for f in findings}
    return list(unique_facts.values()), route


def staff_facts(order, intent, material):
    kind = intent.get("service_kind")
    if not order or not kind:
        return None
    line = next((r for r in order["line_items"] if r["line_id"] == intent.get("line_id")), None)
    if kind in LINE_SCOPED and line is None:
        return [selected_line_fact(order, False)]
    size = intent.get("size")
    if kind == "complaint":
        return [order_contents(order, packing=True, line=line)] if line else []
    return tools_for(order, kind, line, [size] if size else [], material=material)
