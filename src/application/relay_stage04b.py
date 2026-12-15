"""Opt-in response-fidelity candidate sharing the existing Relay product paths."""
from src.application.relay_stage04a_r1 import LifecycleRelayChat, LifecycleRelayMail
from src.application.relay_response_fidelity import appointment_lookup


class FidelityRelayChat(LifecycleRelayChat):
    fidelity = True
    build = "relay-stage04b"

    @staticmethod
    def resolve_turn(store, order, task, current, *, plan, scope):
        facts, route = LifecycleRelayChat.resolve_turn(store, order, task, current, plan=plan, scope=scope)
        appointment = appointment_lookup(store, order, current) if task.get("kind") == "complaint_status" else None
        if appointment is not None:
            facts = [fact for fact in facts if fact.get("record_kind") not in {"visit_note", "store_reply"}
                     and fact["value"] != "service_status_unverified"]
            facts.append(appointment)
        return facts, route


class FidelityRelayMail(LifecycleRelayMail):
    fidelity = True


def make_candidate(folder, port, *, provider, eligible, phase):
    from relay import create_relay

    return create_relay(folder, port, provider=provider, eligible=eligible, phase=phase, return_demo=True,
                        chat_cls=FidelityRelayChat, mail_cls=FidelityRelayMail)
