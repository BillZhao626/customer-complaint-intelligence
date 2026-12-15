"""Opt-in Stage 04A-R1 product, sharing the production-shaped Relay routes."""

from src.application.relay_stage04a import GroundedRelayChat, GroundedRelayMail


class LifecycleRelayChat(GroundedRelayChat):
    lifecycle = True
    build = "relay-stage04a-r1"


class LifecycleRelayMail(GroundedRelayMail):
    lifecycle = True


def make_candidate(folder, port, *, provider, eligible, phase):
    from relay import create_relay

    return create_relay(folder, port, provider=provider, eligible=eligible, phase=phase, return_demo=True,
                        chat_cls=LifecycleRelayChat, mail_cls=LifecycleRelayMail)
