"""Read-only sandbox facts for the active order and requested service question."""

import re


STOCK = re.compile(r"库存|有货|缺货|断货|stock|available\s+in|sizes?\s+[xslm]+", re.I)
SIZE_QUERY = re.compile(r"有没有|还剩|还有吗|有没有剩|available", re.I)
ELIGIBILITY = re.compile(r"资格|能不能换|能否.{0,6}换|(?:能换|可以换|还能换)吗|是否.{0,6}换|eligib|can i exchange", re.I)
SIZE = re.compile(r"\b(XXXL|XXL|XL|XS|S|M|L)\b", re.I | re.ASCII)
DELIVERY = re.compile(r"物流|到哪了|到哪儿|签收|自提|运单|单号|到货时间|tracking|where.{0,22}(?:order|parcel)|delivery status|shipment", re.I)
REFUND = re.compile(r"退款|退的钱|钱.{0,8}退|refund|money back", re.I)
PRODUCT = re.compile(r"什么材质|是什么料|成分|怎么洗|能水洗|怎么清洁|材质说明|what.{0,18}made|material|wash|care instructions", re.I)
POLICY = re.compile(r"政策|几天.{0,6}(?:退|换)|退换期限|policy|return window|exchange window", re.I)
ORDER = re.compile(r"几件|买了几|订了几|分开.{0,6}发|漏发|少发|少收到|order details|only received|one.{0,10}missing", re.I)
REQUEST_STATUS = re.compile(r"(?:核查|售后申请|登记).{0,25}(?:进展|进度|到哪|结果|处理了吗)|(?:进展|进度).{0,12}(?:核查|售后申请)|review request.{0,26}(?:status|progress)", re.I)
READ_KEYS = frozenset(('delivery','refund','product','policy','order'))
STOCK_ONLY = re.compile(r"只(?:想|是|告诉我)?(?:查|问|确认|看)?(?:一下)?\s*(?:[A-Za-z]+\s*(?:的)?\s*)?(?:库存|有没有货)|仅核对库存|stock status.{0,40}(?:don.t|do not) start", re.I)


def questions(text, intent=None):
    intent = intent or {}
    sizes = SIZE.findall(text)
    size = sizes[-1].upper() if sizes else intent.get("size", "")
    stock = bool(STOCK.search(text) or (sizes and SIZE_QUERY.search(text)))
    eligibility = bool(ELIGIBILITY.search(text)) and not STOCK_ONLY.search(text)
    return eligibility, stock, size


def result(order, key, text, value):
    service = order["service"]
    # Only factual projections carry the order and the actual backing record.
    tool = {"delivery": "shipment_status", "refund": "refund_status", "product": "get_product",
            "policy": "get_policy", "order": "get_order", "eligibility": "check_policy",
            "inventory": "check_inventory"}[key]
    return dict(key=key, text=text, value=value, source=service["source"], as_of=service["as_of"],
                order=order["label"], order_id=order.get("id"), tool=tool, in_reply=key in READ_KEYS)


def eligibility_result(order, material):
    if order["entry"] == "closed":
        state = "pending"
        text = "常规售后入口已关闭。可以登记本地人工核查，当前换货资格仍待核实。"
    elif order["service"].get("eligibility") == "eligible":
        state = "eligible"
        text = "沙盒订单记录显示：这笔订单符合发起换货核查的条件。"
    else:
        state = "pending"
        text = "换货资格仍待核实。"
    if material and material["status"] == "received":
        text += "已收到这笔订单的照片，照片内容仍待核。"
    return result(order, "eligibility", text, state)


def inventory_result(order, size):
    items = order["service"].get("inventory", {})
    value = items.get(size, "unknown")
    if not size:
        text = "请告诉我想查哪个尺码，我可以按当前商品查询。"
    elif value == "available":
        text = f"当前沙盒库存记录显示 {size} 有货。库存未为你预留。"
    elif value == "unavailable":
        text = f"当前沙盒库存记录显示 {size} 无货。"
        available = [name for name, status in items.items() if status == "available"]
        sizes = ("XS", "S", "M", "L", "XL", "XXL", "XXXL")
        larger = sizes[sizes.index(size)+1:] if size in sizes else ()
        alternative = next((name for name in larger if name in available), next(iter(available), None))
        if alternative:
            text += f"可考虑有货的 {alternative}，由你决定是否接受。"
    else:
        text = f"当前库存记录无法确认 {size} 是否有货。"
    return result(order, "inventory", text, value)


def order_result(order):
    items = "、".join(f"{line['name']} {line['variant']} ×{line['quantity']}" for line in order["line_items"])
    pieces = sum(line["quantity"] for line in order["line_items"])
    shipped = sum(parcel["quantity"] for parcel in order["parcels"])
    count = f"当前发运记录关联 {shipped} 件。" if shipped != pieces else ""
    return result(order, "order", f"这笔订单购买了 {items}。{count}", "verified")


def refund_result(order):
    if not order["refunds"]:
        return result(order, "refund", "这笔订单暂时查不到退款记录。", "unknown")
    refund = order["refunds"][0]
    amount = f"¥{refund['amount_cents']/100:.2f}"
    status = refund["status"]
    descriptions = {"awaiting_return": "等待退回商品，退款尚未发起",
                    "processing": "已受理，款项仍在处理中",
                    "completed": "退款记录已完成"}
    return result(order, "refund", f"这笔 {amount} 的退款{descriptions[status]}。最近更新于 {refund['updated_at']}。", status)


def read_results(order, text, *, intent=None, material=None):
    """Each result is independently supported and can be published when read."""
    eligibility, stock, size = questions(text, intent)
    if not order or not order.get("service"):
        return
    if "line_items" in order:
        if DELIVERY.search(text):
            yield result(order, "delivery", order["delivery"], order["status"])
        if REFUND.search(text):
            yield refund_result(order)
        if PRODUCT.search(text):
            descriptions = " ".join(f"{line['name']}：{line['description']}" for line in order["line_items"])
            yield result(order, "product", descriptions, "verified")
        if POLICY.search(text) and (rule := order["service"]["policy"]):
            yield result(order, "policy", rule["terms"], rule["id"])
        if ORDER.search(text):
            yield order_result(order)
    closed_help = order["entry"] == "closed" and re.search(
        r"售后|入口|菜单|上传|人工|return|review|camera", text, re.I)
    if eligibility or closed_help:
        yield eligibility_result(order, material)
    if stock:
        yield inventory_result(order, size)


def verification_results(order, intent, material):
    if not order or not order.get("service"):
        return []
    rows = []
    if intent["goal"] != "仅核对库存":
        rows.append(eligibility_result(order, material))
    size = intent.get("size", "")
    if SIZE.fullmatch(size):
        rows.append(inventory_result(order, size))
    return rows
