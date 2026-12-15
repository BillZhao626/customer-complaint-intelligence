"""Compose Stage 05A on top of the inherited claim, task and transaction paths."""
from src.application.relay_service_plan import COMPLAINT_ID, deliver, finalize
from src.application.relay_stage04b_r1 import ClaimRelayChat, ClaimRelayMail


class PlanningRelayChat(ClaimRelayChat):
    build = "relay-stage05a"
    service_planning = True
    deliver = staticmethod(deliver)

    @staticmethod
    def order_references(current):
        return ClaimRelayChat.order_references(COMPLAINT_ID.sub("", current))

    @staticmethod
    def resolve_turn(store, order, task, current, *, plan, scope):
        facts, route = ClaimRelayChat.resolve_turn(store, order, task, current, plan=plan, scope=scope)
        return finalize(store, order, task, current, plan, facts, route)


class PlanningRelayMail(ClaimRelayMail):
    service_planning = True


def make_candidate(folder, port, *, provider, eligible, phase):
    from relay import create_relay

    return create_relay(folder, port, provider=provider, eligible=eligible, phase=phase, return_demo=True,
                        chat_cls=PlanningRelayChat, mail_cls=PlanningRelayMail)
