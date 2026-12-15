"""Opt-in Relay 06A using the existing reply, tools and transaction handlers."""
from src.application.relay_stage05a import PlanningRelayChat, PlanningRelayMail


class IntelligenceChat(PlanningRelayChat):
    build = "relay-stage06a"
    complaint_management = True


class IntelligenceMail(PlanningRelayMail):
    complaint_management = True
