"""Regressions for the scoped mail intake and typed service path."""

from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient

from relay import create_relay
from src.application.relay_service import Need, serve
from src.infrastructure.relay_store import RelayStore


class FixtureProvider:
    def __init__(self):
        self.requests = []

    def report(self):
        return dict(sealed=False, requests=len(self.requests), request_cap=240,
                    fee_cap_cny=8.604, peak_accounted_cny=0.0)

    def invoke(self, identity, stage, messages, *, phase, tool=None):
        self.requests.append(stage)
        if tool:
            body = json.loads(messages[-1][1])["customer_messages"][-1]
            interpretation = dict(expressed_sentiment="neutral", experience_polarity="neutral", complaint_intent="no",
                material_unavailable_quote="", locale="en", issues=[
                    dict(object="lamp", source="shipping", sentiment="neutral", experience="neutral",
                         kind="inquiry", evidence=body, request="Check dispatch")],
                needs=[dict(kind="delivery", mode="question", quote=body, item="", separate=False,
                            variants=[], condition="", review_needed=False)])
            return dict(request_id="fixture-interpret", tool_args=interpretation)
        return dict(request_id="fixture-compose", raw="The lamp is being prepared and has not shipped.",
                    elapsed_ms=1.0, body_deltas=1)


def need(kind, quote, *, mode="question", item="", separate=False, variants=(), review=False):
    return Need(kind=kind, mode=mode, quote=quote, item=item, separate=separate,
                variants=list(variants), condition="", review_needed=review)


class RelayP1Test(unittest.TestCase):
    def test_new_mail_requires_staff_source_attestation_and_unique_operation_scope(self):
        with TemporaryDirectory() as tmp:
            provider = FixtureProvider()
            app = create_relay(tmp, provider=provider, sandbox_mail=True)
            address = "/api/p5b5r2/live"
            origin = {"Origin": "http://127.0.0.1:8792"}
            submission = dict(subject="Lamp shipping", body="Has my reading lamp shipped?",
                              order_id="RJT-307", operation_id="first-mail", synthetic_confirmed=True)
            with TestClient(app, base_url=origin["Origin"]) as client:
                self.assertEqual(client.post(address, json=submission, headers=origin).status_code, 403)
                key = json.loads((Path(tmp)/"staff-access.json").read_bytes())["staff"]
                client.post("/api/chat-access", json=dict(role="staff", code=key), headers=origin).raise_for_status()
                token = client.get("/api/session").json()["token"]
                headers = dict(origin, **{"x-p5-token": token})
                foreign = dict(submission, order_id="RS-0001")
                self.assertEqual(client.post(address, json=foreign, headers=headers).status_code, 409)
                unsafe = dict(submission, body="Contact someone@example.invalid about my order.")
                self.assertEqual(client.post(address, json=unsafe, headers=headers).status_code, 409)
                self.assertFalse(provider.requests)
                saved = client.post(address, json=submission, headers=headers).raise_for_status().json()
                self.assertEqual(saved["draft"]["body"], "The lamp is being prepared and has not shipped.")
                trace = saved["run_trace"]["metadata"]["relay_pilot"]
                self.assertEqual(trace["input_scope"], "staff_attested_sandbox")
                self.assertEqual(trace["service_facts"][0]["order_id"], "RJT-307")
                self.assertEqual(trace["service_facts"][0]["value"], "processing")
                self.assertEqual(provider.requests, ["interpret", "compose"])
                changed = dict(submission, body="Can you check my delivery today?")
                self.assertEqual(client.post(address, json=changed, headers=headers).status_code, 409)
                self.assertEqual(provider.requests, ["interpret", "compose"])
                with closing(app.state.chat.retail.connect()) as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM store_receipts").fetchone()[0], 0)

    def test_current_return_has_its_own_policy_and_precedes_secondary_service_issue(self):
        with TemporaryDirectory() as tmp:
            store = RelayStore(Path(tmp)/"store.sqlite3")
            order = store["KNIT-2064"]
            facts, route = serve(order, [
                need("exchange", "不是换", mode="declined"),
                need("return", "我要退", mode="request"),
                need("complaint", "店家不回", mode="problem", review=True),
                need("human", "还有别的办法吗", mode="request"),
            ], unavailable=True)
            self.assertEqual([f["policy_action"] for f in facts], ["return"])
            self.assertEqual(route["intent"]["service_kind"], "return")
            self.assertTrue(route["declared_unavailable"])
            self.assertEqual(route["route"], "confirm")
            facts, _ = serve(store["TOP-1158"], [need("return", "可以退吗")])
            self.assertEqual(facts[0]["value"], "unknown_policy")

    def test_multi_item_order_uses_matching_line_and_never_reuses_another_policy(self):
        with TemporaryDirectory() as tmp:
            order = RelayStore(Path(tmp)/"store.sqlite3")["RJT-304"]
            own, route = serve(order, [need("return", "浴巾能退吗", item="浴巾")])
            self.assertEqual(own[0]["line_id"], 2)
            self.assertEqual(own[0]["value"], "within_window")
            self.assertEqual(route["route"], "direct")
            separate, _ = serve(order, [need("return", "另买的毛衣能退吗", separate=True)])
            self.assertEqual(separate[0]["value"], "separate_item")
            self.assertIsNone(separate[0]["line_id"])

    def test_order_quantity_is_independent_of_packing_and_carrier_scan(self):
        with TemporaryDirectory() as tmp:
            order = RelayStore(Path(tmp)/"store.sqlite3")["RJT-301"]
            facts, route = serve(order, [need("missing", "只收到一双鞋", mode="problem")])
            counts = facts[0]["line_counts"][0]
            self.assertEqual((counts["ordered"], counts["linked_to_shipments"]), (2, 1))
            self.assertEqual(route["intent"]["line_id"], counts["line_id"])
            self.assertEqual(route["intent"]["service_kind"], "missing")
