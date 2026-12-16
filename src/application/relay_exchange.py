"""Opt-in product service for an explicitly enrolled and scoped size exchange."""
from contextlib import closing
import json
import re

from src.application import relay_service as service
from src.application.p7_m2_chat import encode, now
from src.application.p7_m2_chat_policy import SIZE
from src.application.product_workflow import Conflict
from src.application.relay_evidence import EvidenceRelayChat
from src.infrastructure import relay_exchange as exchange

INTEREST = re.compile(r"换货|换成|想换|换同款|换码|有货|库存|保留一件|预留|exchange", re.I)
READ_ONLY = re.compile(r"不用登记|别(?:办)?登记|不要登记|先不办|不登记|只(?:想|是)?(?:查|问|告诉)|"
                       r"不办登记|暂不登记|别.{0,6}(?:留货|预留)|不要.{0,5}(?:留货|预留)|先看看")
REQUEST = re.compile(r"(?:帮我|给我|同意|请|先)?登记.{0,6}(?:换货|核查)|申请.{0,8}换货|提交.{0,5}换货")
FINALIZE = "reserve_exchange"


def garment_measurement(order, line, variant, data):
    size = data["chest_cm"]
    return service.with_scope(order, "product", "garment_size",
        f"同款 {variant} 成衣胸围为 {size} 厘米。", f"The same item in {variant} has a garment chest measurement of {size} cm.",
        line=line, variant=variant, sku=data["target_sku"], record_ids=[data["target_sku"]], tool="get_garment_measurements")


def facts_for(order, line, variant, data):
    window = data["window_days"]
    checked = {"within": ("仍在常规换货申请期内。", "is within the ordinary exchange window."),
               "outside": ("已超出常规换货申请期，当前不能按这条政策预留换货。", "is outside the ordinary window; this policy cannot reserve an exchange."),
               "unknown": ("当前没有可核实的签收日期或签收状态，无法确认是否在申请期内。", "has no verified delivery date or state, so the window is unconfirmed.")}[data["window"]]
    zh = f"同款尺码换货可在签收后 {window} 天内申请。本订单{checked[0]}客服须核实商品未穿洗、吊牌完整。"
    en = f"Same-item size exchanges can be requested within {window} days after delivery. This order {checked[1]} Staff must check condition and tags."
    if not data["entry_open"]:
        zh += "这笔订单的常规售后入口已关闭。"
        en += " This order's ordinary after-sales entry is closed."
    if data["same_price"]:
        zh += "所查同款尺码的商品差价为 ¥0.00。"
        en += " The matching size has a ¥0.00 item price difference."
    elif data["target_sku"] and data["same_price"] is not None:
        zh += "目标尺码与原订单单价不同，不能按同价规则预留。"
        en += " The target size differs in price and cannot use the even-exchange rule."
    if data["existing_after_sales"]:
        zh += "此商品已有退货或退款记录，需要人工先核对，不能重复预留。"
        en += " Staff need to check the existing return or refund before any new reservation."
    policy = service.with_scope(order, "eligibility", data["window"], zh, en, line=line,
        policy_action="exchange", record_ids=[data["terms_id"]], tool="check_size_exchange_policy",
        unverified=["eligibility_decision","return_shipping","dispatch"])
    policy["evidence_scope"] = dict(state="UNKNOWN" if data["window"]=="unknown" else "SUPPORTED",
        refs=[data["terms_id"]], fields=dict(window_days=window, window_state=data["window"],
        effective_on=data["effective_on"], same_item_price=data["same_price"]), limits=dict(final_condition="NOT_QUERIED"))
    facts = [policy]
    if data["chest_cm"] is not None:
        facts.append(garment_measurement(order, line, variant, data))
    stock = data["stock"]
    if stock is None:
        stock_zh, stock_en = f"目前无法确认同款 {variant} 的可用库存。", f"Available stock in {variant} is unconfirmed."
    else:
        stock_zh, stock_en = f"原购买渠道同款 {variant} 的可用库存为 {stock} 件。", f"The purchase channel has {stock} available in {variant}."
    trusted_stock = service.with_scope(order, "inventory", "unknown" if stock is None else "available" if stock else "out_of_stock",
        stock_zh+"本轮只查询，没有新增登记或预留。", stock_en+" This lookup made no new request or reservation.",
        line=line, tool="check_exchange_inventory", variant=variant, quantity=stock, as_of=data["checked_at"])
    facts.append(trusted_stock)
    return facts


class ExchangeRelayChat(EvidenceRelayChat):
    build = "relay-business-size-exchange"

    @staticmethod
    def infer(order, current, prior, sequence, plan=None):
        task = EvidenceRelayChat.infer(order, current, prior, sequence, plan)
        if (order and prior.get("order_id") == order["id"] and prior.get("exchange_target")
                and not task["kind"] and INTEREST.search(current)):
            # Prior enrollment has already been confirmed with SQLite. Keep this task
            # reachable in the offline preview when the new message uses shorter wording.
            task["kind"] = "exchange"
        return task

    @staticmethod
    def resolve_turn(store, order, task, current, *, plan, scope):
        if not order or len(order["line_items"]) != 1 or not INTEREST.search(current):
            return EvidenceRelayChat.resolve_turn(store, order, task, current, plan=plan, scope=scope)
        line = order["line_items"][0]
        sizes = {value.upper() for value in SIZE.findall(current)}
        if not sizes and task.get("variant"):
            sizes = {task["variant"].upper()}
        if not sizes and (scope.get("task_context") or {}).get("exchange_target"):
            sizes = {scope["task_context"]["exchange_target"]}
        if len(sizes) != 1 or task.get("excluded_line_ids"):
            return EvidenceRelayChat.resolve_turn(store, order, task, current, plan=plan, scope=scope)
        variant, = sizes
        with closing(store.connect()) as db:
            data = exchange.quote(db, order["id"], line["line_id"], variant)
        if data is None:
            return EvidenceRelayChat.resolve_turn(store, order, task, current, plan=plan, scope=scope)
        task.update(order_id=order["id"], line_id=line["line_id"], exchange_target=variant)
        facts = facts_for(order, line, variant, data)
        decision = dict(route="direct", bound_order=order["id"], intent=None)
        if data["submittable"] and REQUEST.search(current) and not READ_ONLY.search(current):
            decision.update(route="confirm", intent=dict(goal="核对换货资格", size=variant,
                            condition=current[:480], service_kind="exchange", line_id=line["line_id"],
                            reservation_offer=variant))
            facts[-1]["text"] += "只有客户确认登记并授权预留、客服核实品相后，才可预留一件。先不要寄回。"
            facts[-1]["text_en"] += " One unit can be reserved after customer confirmation and authorization and a staff condition check. Keep the original item for now."
        return facts, decision

    def confirm_intent(self, scope, payload):
        if not payload.get("exchange_hold"):
            return super().confirm_intent(scope, payload)
        intent = scope["intent"] or {}
        if (not intent.get("reservation_offer") or intent["reservation_offer"] != intent.get("size")
                or intent.get("service_kind") != "exchange" or READ_ONLY.search(intent.get("condition", ""))):
            raise Conflict("当前没有可授权预留的换码事项，请刷新后重新确认。")
        scope["intent"] = dict(intent, exchange_hold_authorized=True)

    def supplement_ticket(self, db, ticket):
        super().supplement_ticket(db, ticket)
        # A new substantive message can change the scope for which the customer consented.
        db.execute("""UPDATE chat_tickets SET record=json_set(record,'$.intent.exchange_hold_authorized',json('false'))
                      WHERE id=? AND json_extract(record,'$.intent.exchange_hold_authorized')=1
                      AND json_extract(record,'$.business.status')<>'completed'""", (ticket,))

    def request_progress(self, session, request_id):
        result = super().request_progress(session, request_id)
        with self.connect() as db:
            reservation = exchange.record_for(db, request_id)
        return self.with_reservation(result, reservation)

    @staticmethod
    def with_reservation(result, reservation):
        if not reservation:
            return result
        return dict(result, reservation_id=reservation["id"], status_text=exchange.notice(reservation))

    def staff_detail(self, id):
        detail = super().staff_detail(id)
        business = detail.get("business")
        if business and detail["intent"].get("exchange_hold_authorized"):
            with self.connect() as db:
                reservation = exchange.record_for(db, business["request_id"])
            detail["business"] = self.with_reservation(business, reservation)
            detail["business"]["can_reserve"] = bool(detail["verification"] and detail["taken"]
                                                    and business["status"]=="under_review" and not reservation)
        return detail

    def staff_action(self, id, action, revision, operation, body, actor, checks=None):
        if action != FINALIZE:
            return super().staff_action(id, action, revision, operation, body, actor, checks)
        with self.bridge_lock:
            row = self.record(id)
            case = self.product.get(row["case_id"])
            with self.connect(write=True) as db:
                record = json.loads(db.execute("SELECT record FROM chat_tickets WHERE id=?", (id,)).fetchone()[0])
                intent, business = record["intent"], record.get("business")
                if (not intent.get("exchange_hold_authorized") or not record["registered"]
                        or not record["verification"] or not business or not case
                        or not any(event["action"]=="take_over" for event in case["events"])
                        or not (checks or {}).get("exchange_condition_verified")):
                    raise Conflict("需要客户明确授权、客服核对订单和核实商品品相。")
                prior = exchange.record_for(db, business["request_id"])
                if not prior and case["revision"] != revision:
                    raise Conflict("工作台已有更新，请重新核对。")
                reservation, created = exchange.reserve(db, request_id=business["request_id"],
                    session=row["session"], order_id=row["object"], line_id=intent["line_id"], variant=intent["size"],
                    operation=operation, actor=actor, timestamp=now())
                if created:
                    updated = self.retail.request_for_session(db, row["session"], business["request_id"])
                    record["business"] = self.with_reservation(updated, reservation)
                    db.execute("UPDATE chat_tickets SET record=? WHERE id=?", (encode(record), id))
                    state = self.state(db, row["session"])
                    state["revision"] += 1
                    self.event(db, row["session"], "message", author="assistant", object=row["object"],
                               source="sandbox_record", text=exchange.notice(reservation), receipt=reservation["id"])
                    self.changed(db, row["session"], state)
            return self.staff_detail(id)
