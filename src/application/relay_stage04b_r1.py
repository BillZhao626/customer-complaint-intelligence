"""Opt-in scoped claim verification using the existing writer and business routes."""
from contextlib import closing

from src.application.relay_claim_verification import adjudicate
from src.application.relay_exchange import facts_for
from src.application.relay_stage04b import FidelityRelayChat, FidelityRelayMail
from src.application.relay_task_facts import resolve
from src.application.p7_m2_chat_policy import SIZE
from src.infrastructure.relay_exchange import quote


class ClaimRelayChat(FidelityRelayChat):
    build = "relay-stage04b-r1"
    claim_guard = staticmethod(adjudicate)

    @staticmethod
    def resolve_turn(store, order, task, current, *, plan, scope):
        facts, route = FidelityRelayChat.resolve_turn(store, order, task, current, plan=plan, scope=scope)
        prior = scope.get("task_context") or {}
        if (route["route"] == "direct" and prior.get("kind") == "component_exchange"
                and order and prior.get("order_id") == order["id"] and prior.get("part")
                and prior["part"] in current and prior.get("line_id") not in task["excluded_line_ids"]
                and not any(f["value"] == "component_exchange_unverified" for f in facts)):
            # Preserve a still-mentioned read-only component check alongside the new status question.
            earlier, _ = resolve(store, order, dict(prior), current)
            facts.extend(f for f in earlier if f["value"] == "component_exchange_unverified")
        sizes = {m.upper() for m in SIZE.findall(current)}
        if (order and len(order["line_items"]) == 1 and not task["excluded_line_ids"]
                and len(sizes) == 1 and (task.get("kind") in {"product", "inventory", "exchange"})
                and not any(f.get("tool") == "get_garment_measurements" for f in facts)):
            line = order["line_items"][0]
            with closing(store.connect()) as db:
                variant, = sizes
                measured = quote(db, order["id"], line["line_id"], variant)
            if measured and measured["chest_cm"] is not None:
                facts.extend(f for f in facts_for(order, line, variant, measured)
                             if f["tool"] == "get_garment_measurements")
        return facts, route


class ClaimRelayMail(FidelityRelayMail):
    claim_guard = staticmethod(adjudicate)


def make_candidate(folder, port, *, provider, eligible, phase):
    from relay import create_relay

    return create_relay(folder, port, provider=provider, eligible=eligible, phase=phase, return_demo=True,
                        chat_cls=ClaimRelayChat, mail_cls=ClaimRelayMail)
