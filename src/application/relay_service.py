"""Bind interpreted service needs to verified order lines and authorized review paths."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from src.application import p7_m2_service_facts as facts

ServiceKind = Literal[
    "delivery", "return_tracking", "return_postage", "missing", "return", "exchange",
    "refund_status", "refund_options", "refund_only", "statement_entry",
    "inventory", "product", "order", "order_status", "complaint", "human",
]
REVIEW_NAMES = {
    "return_postage": "核查退货运费",
    "delivery": "核对物流异常", "return_tracking": "核对物流异常", "missing": "核查缺件", "return": "核对退货资格",
    "exchange": "核对换货资格", "refund_status": "核查退款进度",
    "refund_options": "核对售后资格", "refund_only": "核对售后资格", "complaint": "核查投诉",
}
REVIEW_EN = {
    "return_postage": "return postage review",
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
    "TOWEL": ("towel", "towels", "毛巾", "浴巾"), "LAMP": ("lamp", "light"), "COFFEE": ("coffee machine",),
}
LINE_SCOPED = frozenset(("return", "exchange", "refund_only", "inventory", "product"))
RETURN_SCOPED = frozenset(("return", "return_tracking", "return_postage", "refund_status"))
RETURN_REFERENCE = re.compile(r"(?<![A-Za-z0-9-])RA-[A-Z0-9]+(?![A-Za-z0-9-])", re.I | re.ASCII)
ORDER_REFERENCE = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2,5}-[0-9]{3,4}(?![A-Za-z0-9])", re.I | re.ASCII)
EXCLUDED_RETURN = re.compile(
    r"(?:\b(?:ignore|skip|do not check|don['’]t check)\s+(?:return\s+)?|(?:别|不用|不必|不要)(?:再)?(?:查|核查|核对|处理)\s*)"
    r"(RA-[A-Z0-9]+)(?![A-Z0-9-])", re.I,
)
VARIANT_EN = {"黑色": "black", "蓝色": "blue", "标准款": "standard"}
CATALOG_PACKAGING = re.compile(
    r"包装|包裝|盒|箱|纸袋|紙袋|封装|封裝|"
    r"\b(?:box\w*|pack\w*|carton\w*|wrap\w*|blister|clamshell|pouch\w*|crate\w*)\b", re.I,
)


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


def names_line(text, line):
    return line["name"].casefold() in text.casefold() or any(
        re.search(rf"(?<![A-Za-z]){re.escape(word)}(?![A-Za-z])", text, re.I)
        for word in (english_name(line), *ITEM_TERMS.get(line["product_id"], ()))
    )


def line_for(order, need, *, require_item_match=False):
    if need.separate:
        return None
    lines = order["line_items"]
    if len(lines) == 1 and not require_item_match:
        return lines[0]
    hint = need.item.strip().casefold()
    found = [line for line in lines if hint in line["name"].casefold() or names_line(hint, line)] if len(hint) >= 2 else []
    if len(found) != 1 and need.kind in LINE_SCOPED:
        # The need's source quote stays literal when the model's shortened item label does not.
        found = [line for line in lines if names_line(need.quote, line)]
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
    return order_status(order)


def order_status(order):
    state = order["status"]
    zh, en = {
        "cancelled": ("订单状态为已取消。取消记录无法核实是否实际扣款。",
                      "The order shows as cancelled. That record doesn't confirm whether a payment went through."),
        "processing": ("订单状态为备货中。", "The order is being prepared."),
        "shipped": ("订单状态为已发货。", "The order shows as dispatched."),
        "delivered": ("订单状态为已送达。", "The order is marked delivered."),
        "pickup": ("订单状态为待取件。", "The order shows as awaiting collection."),
    }.get(state, ("订单状态未确认。", "I couldn't confirm the order status."))
    return with_scope(order, "order", state, zh, en, tool="get_order_status",
                      record_ids=[order["id"]], unverified=["payment_capture", "arrival_date", "shipping_notification"])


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


def refund(order, *, line=None, return_record=None):
    rows = order["refunds"]
    confirmed_intake = bool(return_record and any(event["status"] == "warehouse_received"
                                                   for event in return_record["events"]))
    if return_record:
        rows = [row for row in rows if row.get("return_id") == return_record["id"]]
    elif line and len(order["line_items"]) > 1:
        return with_scope(order, "refund", "unknown", f"现有退款记录无法关联到{line['name']}这一订单行。",
                          f"I couldn't verify a refund for the {english_name(line)} on this order.",
                          line=line, record_ids=[])
    if not rows:
        if return_record:
            return with_scope(order, "refund", "unknown", "这笔退货暂时没有关联的退款记录。",
                              "I couldn't find a refund linked to this return.", line=line,
                              return_id=return_record["id"], record_ids=[],
                              warehouse_receipt_confirmed=confirmed_intake,
                              unverified=[] if confirmed_intake else ["reverse_receipt"])
        return with_scope(order, "refund", "unknown", "这笔订单暂时查不到退款记录。",
                          "I couldn't find a refund record for this order.", record_ids=[])
    zh_status = {"awaiting_return": "尚未发起，记录仍在等待退回商品",
                 "processing": "已受理，款项仍在处理中", "completed": "进度显示为完成"}
    en_status = {"awaiting_return": "has not been issued; the record is awaiting the return",
                 "processing": "is still being processed", "completed": "is marked complete in the refund record"}
    zh, en = [], []
    for row in rows:
        amount = f"¥{row['amount_cents']/100:.2f}"
        item_zh = f"{line['name']}退货的 " if return_record else ""
        item_en = f" for the {english_name(line)} return" if return_record else ""
        zh.append(f"{item_zh}{amount} 的退款{zh_status[row['status']]}，更新于 {row['updated_at']}。")
        en.append(f"The {amount} refund{item_en} {en_status[row['status']]}.")
    unknown = ["bank_credit", "payment_channel"]
    if return_record:
        zh.append("退款记录无法核实款项实际到账。")
        en.append("The refund record cannot verify a bank deposit.")
        if not confirmed_intake:
            unknown.append("reverse_receipt")
    else:
        zh.append("这条记录无法核实退件签收或支付渠道实际到账。")
        en.append("The refund record cannot verify return delivery or when funds appear in your account.")
        unknown.extend(("new_charge", "reverse_receipt"))
    return with_scope(order, "refund", rows[0]["status"] if len(rows) == 1 else "multiple",
                      " ".join(zh), " ".join(en), line=line if return_record else None,
                      return_id=return_record["id"] if return_record else None,
                      record_ids=[r["id"] for r in rows], refund_cents=[r["amount_cents"] for r in rows],
                      warehouse_receipt_confirmed=confirmed_intake, unverified=unknown)


def return_tracking(order, line, record):
    if not record or not record["events"]:
        zh = ("该退货已获批准，目前没有可核实的退件物流或仓库收件记录。"
              if record else "目前没有能核实退回包裹是否已收件的记录。")
        en = ("The return is authorized. There is no verified return scan or warehouse intake yet."
              if record else "The available records cannot confirm whether we received the return.")
        return with_scope(order, "delivery", "return_unverified", zh, en, line=line,
                          tool="return_shipment_status", reverse_scan="unverified",
                          return_id=record["id"] if record else None, unverified=["reverse_receipt"])
    events = record["events"]
    intake = next((event for event in events if event["status"] == "warehouse_received"), None)
    # Warehouse intake remains separate even when the carrier has a later scan.
    event = intake or events[0]
    stamp = event["occurred_on"]
    zh, en = {
        "warehouse_received": (f"仓库收件记录显示，{line['name']}的退件于 {stamp} 已登记入库。",
                               f"Warehouse intake on {stamp} confirms receipt of the {english_name(line)} return."),
        "carrier_delivered": (f"承运方记录显示退件于 {stamp} 送达。目前没有已核实的仓库收件记录。",
                              f"The carrier marked the return delivered on {stamp}. Warehouse intake is still unconfirmed."),
        "carrier_accepted": (f"承运方于 {stamp} 揽收退件，目前没有已核实的仓库收件记录。",
                             f"The carrier accepted the return on {stamp}. Warehouse intake is still unconfirmed."),
    }[event["status"]]
    return with_scope(order, "delivery", event["status"], zh, en, line=line, tool="return_shipment_status",
                      as_of=stamp, return_id=record["id"], record_ids=[event["id"]],
                      warehouse_receipt_confirmed=intake is not None,
                      unverified=[] if intake else ["reverse_receipt"])


def return_authorization(order, line, record):
    reference = record["label_reference"]
    prepaid = record["method"] == "prepaid_label"
    zh, en = ("可用现有的预付面单寄回。", "Use the existing prepaid return label.") if prepaid else (
        "该退货允许自行寄回。", "This return is authorized for self-posting.")
    if prepaid:
        zh += f"面单编号为 {reference}。"
        en += f" The label reference is {reference}."
    payer = record["postage_payer"]
    zh += "退货运费由商家承担。" if payer == "store" else "退货运费由买家承担。"
    en += " The store covers return postage." if payer == "store" else " The customer pays return postage."
    return with_scope(order, "policy", "return_authorized", zh, en, line=line, tool="get_return_authorization",
                      as_of=record["authorized_on"], record_ids=[record["id"]], return_id=record["id"],
                      unverified=["return_address", "extension"])


def return_postage(order, line, record):
    charges = record["postage"] if record else []
    responsibility = {"store": ("运费由商家承担。", "The store covers the return postage."),
                      "customer": ("运费由买家承担。", "The customer pays the return postage.")}
    zh_payer, en_payer = responsibility[record["postage_payer"]] if record else ("", "")
    if not charges:
        if record:
            zh, en = ("实际运费金额暂无入账记录。", "There is no recorded postage amount yet.")
        else:
            zh, en = ("没有可核实的寄回运费金额或承担方记录。",
                      "I can't confirm the return postage amount or who would pay it from the records available.")
        return with_scope(order, "refund", "postage_unverified", zh_payer + zh, f"{en_payer} {en}".strip(),
                          line=line, tool="get_return_postage",
                          return_id=record["id"] if record else None, record_ids=[],
                          unverified=["bank_debit", "postage_amount"] if record else
                          ["bank_debit", "postage_amount", "postage_payer"])
    amounts = [f"¥{row['amount_cents']/100:.2f}" for row in charges]
    return with_scope(order, "refund", "postage_posted",
                      f"退货费用记录列明的寄回运费：{'、'.join(amounts)}。{zh_payer}",
                      f"Store records show return postage of {', '.join(amounts)}. {en_payer}".strip(), line=line,
                      tool="get_return_postage", return_id=record["id"], record_ids=[row["id"] for row in charges],
                      postage_cents=[row["amount_cents"] for row in charges],
                      as_of=charges[0]["posted_on"], unverified=["bank_debit", "other_charges"])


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


def inventory(order, line, variants, *, purchased=False):
    records = order["line_services"][line["line_id"]]["availability_records"]
    availability = {name.casefold(): row for row in records
                    for name in (row["variant"], VARIANT_EN.get(row["variant"], row["variant"]))}
    for requested in variants or [""]:
        checked = (next((row for row in records if row["sku"] == line["sku"]), None)
                   if purchased else availability.get(requested.casefold()))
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
        stamp = checked["checked_at"] if checked else None
        scope = with_scope(order, "inventory", status, zh, en, line=line, variant=variant, as_of=stamp,
                           unverified=["order_entry", "restock_date"])
        if purchased:
            item = f"这笔订单里的{line['name']}（{variant}）"
            item_en = f"the {english_name(line)} on your order ({VARIANT_EN.get(variant, variant)})"
            if status == "unknown":
                scope.update(text=f"暂时查不到{item}在原购买渠道的库存。能否下单也无法核实。",
                             text_en=f"I couldn't verify stock for {item_en}. I can't verify checkout either.")
            else:
                stock = "有货" if status == "available" else "无货"
                stock_en = "in stock" if status == "available" else "out of stock"
                scope.update(text=f"原购买渠道 {stamp} 的库存记录显示，{item}{stock}。能否下单还无法核实。",
                             text_en=f"The {stamp} inventory record shows {item_en} is {stock_en} "
                                     "at the store you bought it from. "
                                     "I can't verify whether checkout is available.")
            scope.update(variant_source="purchased_order_line", sku=line["sku"], stock_store_id=order["store_id"])
        yield scope


def inventory_for_need(order, line, need, variants):
    """Distinguish item references from variants before looking up the stock row."""
    english = (english_name(line), *ITEM_TERMS.get(line["product_id"], ()))
    labels = {line["name"].casefold(), *(name.casefold() for name in english)}
    records = order["line_services"][line["line_id"]]["availability_records"]
    options_by_name = {name.casefold(): row["variant"] for row in records
                       for name in (row["variant"], VARIANT_EN.get(row["variant"], row["variant"]))}
    reference = re.compile(r"^(?:(?:the )?same\s+|同款\s*|同样的\s*)", re.I)
    supplied = [value.strip() for value in variants]
    explicit = [value for value in supplied if value and
                (value.casefold() in options_by_name or reference.sub("", value.casefold()) not in labels)]
    if explicit:
        return list(inventory(order, line, explicit))
    options = list(dict.fromkeys(
        option for name, option in options_by_name.items()
        if re.search(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", need.quote, re.I)
    ))
    if options:
        return list(inventory(order, line, options))

    # A repurchase reference can answer for the purchased SKU. A generic product
    # question still needs a variant, as might a customer considering another size.
    names_en = "|".join(re.escape(name) for name in english)
    purchase_again = (
        rf"\b(?:i(?:['’]d| would) (?:rather|like to)|i want to|(?:can|could) i)\s+(?:just\s+)?"
        rf"(?:order|buy|reorder|purchase)\s+the\s+same\s+(?:{names_en})\s+again(?=\s*(?:[.!?]|$)|,?\s+if\b)"
        rf"|(?:我(?:还)?想|请问能否|还能不能)再(?:买|订)(?:一[个件套])?\s*同款\s*{re.escape(line['name'])}"
        r"(?=\s*(?:[。！？?]|$|[，,]?\s*(?:还有货|有货|有没有货)))"
    )
    if (need.mode == "question" and not need.condition and not need.review_needed
            and re.search(purchase_again, need.quote, re.I)):
        return list(inventory(order, line, [line["variant"]], purchased=True))
    return list(inventory(order, line, []))


def asks_only_about_packaging(need, line):
    if need.mode != "question" or need.condition or need.review_needed:
        return False
    quote = need.quote.strip().rstrip("?？").strip()
    aliases = "|".join(re.escape(name) for name in (english_name(line), *ITEM_TERMS.get(line["product_id"], ())))
    item = rf"(?:it|(?:(?:the|this|my)\s+)?(?:{aliases}))"
    english = (
        rf"(?:does {item} (?:come|ship) (?:with|in)|is {item} (?:sold|supplied|packed|packaged) (?:with|in))\s+"
        r"(?:(?:its own|a|an|the)\s+(?:(?:own|retail|separate|original|cardboard)\s+)?(?:box|carton)"
        r"|(?:its own |retail )?packaging)"
    )
    chinese = (
        rf"(?:请问[，,]?\s*)?(?:(?:这[款台件个])?{re.escape(line['name'])}|它|这款)\s*"
        r"(?:自带|附带|配有|带|有|有没有)\s*(?:自己的|原装|单独的?|独立的?)?\s*"
        r"(?:包装[盒箱]?|纸盒|纸箱|盒子)(?:吗|么)?"
    )
    return bool(re.fullmatch(english, quote, re.I) or re.fullmatch(chinese, quote))


def product(order, line, need=None):
    variants = "、".join(r["variant"] for r in order["line_services"][line["line_id"]]["availability_records"])
    # The free-text catalog can contain details or qualifiers that this lookup cannot safely split.
    if (need and asks_only_about_packaging(need, line)
            and not CATALOG_PACKAGING.search(f"{line['description']} {variants}")):
        return with_scope(order, "product", "packaging_unverified",
                          f"商品资料无法确认{line['name']}是否有独立包装盒。",
                          f"The product details don't confirm whether the {english_name(line)} comes in its own box.",
                          line=line, record_ids=[line["product_id"]], unverified=["product_packaging"])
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


def select_return_fact(order, line):
    return with_scope(order, "order", "select_return",
        "请确认要核对的退货编号。",
        "Which return reference should I check?", line=line)


def statement_scope(order):
    return dict(key="billing", value="statement_entry_unverified",
                text="订单及售后记录无法核实客户看到的账单条目或实际扣款。",
                text_en="The order and return records can't identify the entry on your statement or confirm a debit.",
                source="Relay Store 可查询范围", as_of=None, line_id=None,
                order=order["label"] if order else None, order_id=order["id"] if order else None,
                tool="payment_record_scope", record_ids=[], in_reply=True,
                unverified=["statement_entry", "bank_debit", "payment_capture"])


def tools_for(order, kind, line, variants, *, material=None, return_record=None):
    if kind == "delivery":
        return [delivery(order)]
    if kind == "order_status":
        return [order_status(order)]
    if kind == "return_tracking":
        reverse = return_tracking(order, line, return_record)
        return [reverse, delivery(order)] if not return_record and any(
            s["status"] == "pickup" for s in order["shipments"]) else [reverse]
    if kind == "return_postage":
        charge = return_postage(order, line, return_record)
        if return_record and not return_record["events"]:
            return [return_authorization(order, line, return_record), charge]
        return [charge]
    if kind == "statement_entry":
        return [statement_scope(order)]
    if kind in ("refund_status", "refund_options"):
        checked = [refund(order, line=line, return_record=return_record)]
        if kind == "refund_options" and order["status"] == "cancelled":
            checked.insert(0, order_status(order))
        return checked
    if kind == "missing":
        return [order_contents(order, packing=True, line=line)]
    if kind == "order":
        contents = order_contents(order)
        return [order_status(order), contents] if order["status"] == "cancelled" else [contents]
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
        if return_record and kind == "return":
            # An in-flight or received return does not need fresh sending instructions.
            return [return_tracking(order, line, return_record) if return_record["events"] else
                    return_authorization(order, line, return_record)]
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
    excluded = {ref.upper() for need in needs if need.mode == "declined" and need.kind in RETURN_SCOPED
                for ref in RETURN_REFERENCE.findall(need.quote)}
    excluded.update(ref.upper() for ref in EXCLUDED_RETURN.findall(current_text or ""))
    route = dict(route="general", declared_unavailable=unavailable,
                 bound_order=order["id"] if order else None, intent=None)
    if human_requested:
        route["route"] = "human"
        if (edited and edited.get("edited") and all(n.kind in ("human", edited.get("service_kind")) for n in active)
                and not (edited.get("return_id") and any(n.kind in RETURN_SCOPED for n in active))):
            route["intent"] = edited
    if not order:
        if any(n.kind == "statement_entry" for n in active):
            findings.append(statement_scope(None))
        if route["route"] != "human":
            if any(n.kind not in ("human", "complaint", "statement_entry") for n in active):
                route["route"] = "bind"
            elif findings:
                route["route"] = "direct"
        return findings, route

    for need in active:
        line = line_for(order, need, require_item_match=need.kind == "complaint")
        service_complaint = need.kind == "complaint" and any(
            need.quote in q or q in need.quote for q in service_complaint_quotes)
        separate_item = need.separate and need.kind != "human" and not service_complaint
        records = order.get("returns", []) if need.kind in RETURN_SCOPED else []
        current = current_text or need.quote
        inactive_refs = excluded | {ref.upper() for ref in EXCLUDED_RETURN.findall(current)}
        competing_lines = False
        if records and len(order["line_items"]) > 1 and not separate_item:
            lines = order["line_items"]
            mentioned = [item for item in lines if names_line(need.quote, item)]
            if not mentioned:
                mentioned = [item for item in lines if names_line(current, item)]
            if len(mentioned) == 1:
                line = mentioned[0]
            competing_lines = len(mentioned) > 1 and line not in mentioned
        if separate_item:
            findings.append(selected_line_fact(order, separate_item))
            continue
        references = ({ref.upper() for ref in RETURN_REFERENCE.findall(need.quote)}
                      if need.kind in RETURN_SCOPED else set())
        if need.kind in RETURN_SCOPED:
            explicit = references - inactive_refs
            available = [row for row in records if row["id"].upper() not in inactive_refs]
            mentioned_refs = {ref.upper() for ref in RETURN_REFERENCE.findall(current)}
            matched = [row for row in available if row["id"].upper() in explicit]
            if (explicit - {row["id"].upper() for row in matched}
                    or (not explicit and mentioned_refs - inactive_refs)
                    or (references and not explicit)):
                findings.append(select_return_fact(order, line))
                continue
        else:
            matched, available = [], records
        if not line and len(matched) == 1:
            line = next(item for item in order["line_items"] if item["line_id"] == matched[0]["line_id"])
        if (competing_lines and not matched) or (not line and (need.kind in LINE_SCOPED or (records and need.item))):
            findings.append(selected_line_fact(order, False))
            continue
        scoped = [row for row in available if not line or row["line_id"] == line["line_id"]]
        prior = edited.get("return_id") if edited and edited.get("service_kind") == need.kind else None
        selected = matched or [row for row in scoped if row["id"] == prior] or scoped
        if any(row not in scoped for row in matched):
            findings.append(selected_line_fact(order, False))
            continue
        if len(selected) > 1:
            findings.append(select_return_fact(order, line))
            continue
        return_record = selected[0] if selected else None
        if return_record and not line:
            line = next(item for item in order["line_items"] if item["line_id"] == return_record["line_id"])
        edit_matches = bool(edited and edited.get("edited") and line and
                            edited.get("line_id") == line["line_id"] and edited.get("service_kind") == need.kind
                            and edited.get("return_id") == (return_record["id"] if return_record else None))
        if edit_matches:
            latest = current_text or need.quote
            current_variants = [v for v in need.variants if re.search(
                rf"(?<![A-Za-z0-9]){re.escape(v)}(?![A-Za-z0-9])", latest, re.I)]
            prior_size = [edited["size"]] if edited.get("size") else []
            condition = need.condition if need.condition and need.condition in latest else edited["condition"]
            need = need.model_copy(update=dict(variants=current_variants or prior_size, condition=condition))
            if human_requested:
                route["intent"] = dict(edited, condition=condition)
        variants = need.variants
        if edit_matches:
            entries = order["line_services"][line["line_id"]]["availability_records"]
            catalog = {row["variant"].casefold() for row in entries}
            variants = [v for v in variants if v.casefold() in catalog or
                        any(v.casefold() == label for label in VARIANT_EN.values())]
        if need.kind == "inventory":
            checked = inventory_for_need(order, line, need, variants)
        elif need.kind == "product":
            checked = [product(order, line, need)]
        else:
            checked = tools_for(order, need.kind, line, variants, material=material, return_record=return_record)
        findings.extend(checked)
        if need.kind not in REVIEW_NAMES:
            continue
        if return_record and need.kind == "return" and not need.review_needed:
            continue
        blocked = any(f["value"] in ("closed", "unknown_policy", "outside_window") for f in checked)
        if (need.review_needed or blocked or need.mode == "request"
                or need.kind in ("missing", "complaint") and need.mode == "problem"):
            offers.append((need, line, edit_matches, return_record["id"] if return_record else None))

    if route["route"] == "human":
        return findings, route
    unique = {(need.kind, line["line_id"] if line else None, return_id): (need, line, changed, return_id)
              for need, line, changed, return_id in offers}
    offers = list(unique.values())
    if len(offers) > 1:
        explicit = [offer for offer in offers if offer[0].mode == "request"]
        if len(explicit) == 1:
            # A reported service issue can explain the requested operation without becoming a second operation.
            offers = explicit
    if len(offers) == 1:
        need, line, edit_matches, return_id = offers[0]
        route.update(route="confirm", intent=dict(
            goal=REVIEW_NAMES[need.kind], service_kind=need.kind, line_id=line["line_id"] if line else None,
            size=need.variants[0] if len(need.variants) == 1 else "",
            condition=need.condition, edited=edit_matches))
        if return_id:
            route["intent"]["return_id"] = return_id
    elif findings:
        route["route"] = "direct"
    # Separate returns for the same item can have identical status text.
    unique_facts = {
        (fact["key"], fact["line_id"], fact.get("return_id"), fact["text"]): fact
        for fact in findings
    }
    results = list(unique_facts.values())
    references = {fact["return_id"] for fact in results if fact.get("return_id")}
    if len(references) > 1:
        for fact in results:
            reference = fact.get("return_id")
            if reference:
                fact["text"] = f"{reference} · {fact['text']}"
                fact["text_en"] = f"{reference} · {fact['text_en']}"
    return results, route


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
    records = [row for row in order.get("returns", []) if line and row["line_id"] == line["line_id"]]
    if intent.get("return_id"):
        records = [row for row in records if row["id"] == intent["return_id"]]
    if kind in RETURN_SCOPED and len(records) > 1:
        return [with_scope(order, "order", "select_return", "同一商品有多条退货记录，仍需核对具体退货编号。",
                           "This item has more than one return. The return reference still needs checking.", line=line)]
    return tools_for(order, kind, line, [size] if size else [], material=material,
                     return_record=records[0] if kind in RETURN_SCOPED and records else None)
