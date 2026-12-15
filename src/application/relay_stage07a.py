"""Opt-in research profile, built on the 06A product and inherited service routes."""
import re

from src.application.relay_service import english_name, with_scope
from src.application.relay_service_plan import deliver
from src.application.relay_stage06a import IntelligenceChat, IntelligenceMail
from src.application.relay_task_context import mentions

ORDER_MEMBERSHIP = re.compile(r"(?:核对|确认|查一下).{0,24}是否.{0,16}(?:订单|同单)|"
                              r"(?:check|confirm).{0,60}(?:part of|on|in|belongs to) (?:this|the same) order", re.I)


class PairedResearchChat(IntelligenceChat):
    build = "relay-stage07a"
    complaint_management = "stage07a"

    @staticmethod
    def resolve_turn(store, order, task, current, *, plan, scope):
        facts, route = IntelligenceChat.resolve_turn(store, order, task, current, plan=plan, scope=scope)
        membership = ORDER_MEMBERSHIP.search(current)
        if not order or len(order["line_items"]) < 2 or not membership:
            return facts, route
        if not any(mentions(membership.group(), item) for item in order["line_items"]):
            return facts, route
        labels = "、".join(f"{item['name']} {item['variant']}" for item in order["line_items"])
        labels_en = ", ".join(f"{english_name(item)} ({item['variant']})" for item in order["line_items"])
        fact = with_scope(order, "order", "recorded_order_items",
                          f"订单 {order['id']} 的商品记录包括：{labels}。",
                          f"The items recorded on order {order['id']} are: {labels_en}.",
                          tool="get_order_items", line_ids=[item["line_id"] for item in order["line_items"]])
        service_plan = route.get("service_plan", {})
        route = dict(route, service_plan=dict(service_plan,
            active_action_copy=[*service_plan.get("active_action_copy", []), fact["value"]]))
        return [*facts, fact], route

    deliver = staticmethod(deliver)


class PairedResearchMail(IntelligenceMail):
    build = "relay-stage07a"
    complaint_management = "stage07a"


WET_APPLIANCE = re.compile(r"(?:咖啡机|coffee (?:maker|machine)|appliance).{0,52}"
                           r"(?:渗水|滴水|漏水|leak|puddle|water pool)", re.I | re.S)
HALTED_USE = re.compile(r"拔.{0,5}插头|断电|没有再开|不再使用|\bunplugged\b|\bstopped using\b", re.I)
REPRODUCTION = re.compile(r"(?:如果方便[，,]\s*)?(?:也可以\s*)?(?:再拍|也拍|拍摄|拍|录制|录).{0,25}"
                          r"(?:开机|通电|漏水过程|滴水过程).{0,20}(?:视频|录像)|"
                          r"能看出(?:漏水|滴水)过程的(?:短)?视频|"
                          r"(?:film|record|take).{0,28}(?:video|clip).{0,50}(?:leak|power|switch|turn on)",
                          re.I)


def preserve_appliance_shutdown(turns, reply, locale):
    source = "\n".join(turns)
    if not (WET_APPLIANCE.search(source) and HALTED_USE.search(source)):
        return reply
    safe, count = REPRODUCTION.subn(
        "已有的漏水视频可以一并提交，请保持设备断电"
        if locale == "zh" else "You can submit an existing video of the leak. Keep the appliance disconnected",
        reply)
    return safe if count else reply


class ResearchChat(PairedResearchChat):
    """Keep the 06A Analyzer and the scoped 07A product integration."""
    complaint_management = "stage07a-retained"

    def finish_turn(self, session, operation, object_id, scope, trace, suppress=False):
        if not suppress and trace.get("reply"):
            from src.application.relay_pilot import locale_for

            corrected = preserve_appliance_shutdown(scope["texts"], trace["reply"], locale_for(scope["texts"][-1:]))
            if corrected != trace["reply"]:
                trace.update(reply_before_safety_edit=trace["reply"], reply=corrected,
                             safety_edit="preserve_customer_appliance_shutdown")
        return super().finish_turn(session, operation, object_id, scope, trace, suppress=suppress)


class ResearchMail(PairedResearchMail):
    complaint_management = "stage07a-retained"
