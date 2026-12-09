"""Read-only sandbox facts for the active order and requested service question."""

import re


STOCK = re.compile(r"库存|有货|缺货|断货|stock|available\s+in|sizes?\s+[xslm]+", re.I)
SIZE_QUERY = re.compile(r"有没有|还剩|还有吗|有没有剩|available", re.I)
ELIGIBILITY = re.compile(r"资格|能不能换|能否.{0,6}换|(?:能换|可以换|还能换)吗|是否.{0,6}换|eligib|can i exchange", re.I)
SIZE = re.compile(r"\b(XXXL|XXL|XL|XS|S|M|L)\b", re.I | re.ASCII)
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
    return dict(key=key, text=text, value=value, source=service["source"],
                as_of=service["as_of"], order=order["label"])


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
        alternative = next((name for name, status in items.items() if status == "available"), None)
        if alternative:
            text += f"可考虑有货的 {alternative}，由你决定是否接受。"
    else:
        text = f"当前库存记录无法确认 {size} 是否有货。"
    return result(order, "inventory", text, value)


def read_results(order, text, *, intent=None, material=None):
    """Each result is independently supported and can be published when read."""
    eligibility, stock, size = questions(text, intent)
    if not order or not order.get("service"):
        return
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
