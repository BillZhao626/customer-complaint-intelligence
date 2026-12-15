"""Opt-in Relay analysis candidate using the existing retail and approval routes."""

from src.application.relay_exchange import ExchangeRelayChat
from src.application.relay_pilot import RelayPilotMail


class GroundedRelayChat(ExchangeRelayChat):
    grounded = True
    build = "relay-stage04a"


class GroundedRelayMail(RelayPilotMail):
    grounded = True


def make_candidate(folder, port, *, provider, eligible, phase):
    from relay import create_relay

    return create_relay(folder, port, provider=provider, eligible=eligible, phase=phase, return_demo=True,
                        chat_cls=GroundedRelayChat, mail_cls=GroundedRelayMail)
