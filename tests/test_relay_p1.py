"""Regressions for the scoped mail intake and typed service path."""

from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from relay import create_relay
from src.application.relay_intelligence import (
    Plan, compose_messages, customer_fact, recover_statement_need, safe_reply, stop_reason,
)
from src.application.relay_pilot import RelayPilotMail, quality_with_verified_dates
from src.application.relay_service import Need, serve, staff_facts
from src.infrastructure.relay_ledger import BudgetStopped, RelayLedger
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
    def test_independent_ledger_cap_survives_reopening(self):
        with TemporaryDirectory() as folder, patch("src.infrastructure.relay_ledger.ChatOpenAI"):
            root = Path(folder)
            env = root / "pilot.env"
            env.write_text("LLM_ENABLE_API=true\nLLM_API_KEY=fixture\n", encoding="utf-8")
            path = root / "ledger.sqlite3"
            with self.assertRaises(ValueError):
                RelayLedger(path, env, request_cap=2.5)
            ledger = RelayLedger(path, env, request_cap=2)
            try:
                ledger.begin("one", {}, "fixture", "test", 0)
                reopened = RelayLedger(path, env)
                try:
                    reopened.begin("two", {}, "fixture", "test", 0)
                    with self.assertRaises(BudgetStopped):
                        reopened.begin("three", {}, "fixture", "test", 0)
                    self.assertEqual(reopened.report()["request_cap"], 2)
                finally:
                    reopened.transport.close()
                with self.assertRaises(BudgetStopped):
                    RelayLedger(path, env, request_cap=3)
            finally:
                ledger.transport.close()

    def test_payment_entry_cannot_be_inferred_from_related_return_records(self):
        with TemporaryDirectory() as folder:
            store = RelayStore(Path(folder) / "store.sqlite3")
            store.install_return_demo()
            facts, decision = serve(store["RTN-321"], [
                need("statement_entry", "账单上这笔费用是什么？", review=True),
                need("return_postage", "浴巾退货的运费是多少？", item="浴巾"),
                need("refund_status", "浴巾退款到哪一步了？", item="浴巾"),
            ])
            by_tool = {fact["tool"]: fact for fact in facts}
            self.assertEqual(by_tool["payment_record_scope"]["key"], "billing")
            self.assertEqual(by_tool["payment_record_scope"]["record_ids"], [])
            self.assertIn("bank_debit", by_tool["payment_record_scope"]["unverified"])
            self.assertEqual(by_tool["get_return_postage"]["postage_cents"], [950])
            self.assertEqual(by_tool["refund_status"]["refund_cents"], [6200])
            self.assertEqual(decision["route"], "direct")
            unbound, route = serve(None, [need("statement_entry", "What is this line on my card statement?")])
            self.assertEqual((unbound[0]["key"], unbound[0]["order_id"], route["route"]), ("billing", None, "direct"))
            _, route = serve(None, [need("statement_entry", "What is this charge?"),
                                    need("refund_status", "Has my refund been issued?")])
            self.assertEqual(route["route"], "bind")

    def test_billing_question_keeps_the_statement_scope_in_a_saved_mail_draft(self):
        postage = "Is the extra line on my card statement the towel return postage?"
        refund = "How far along is the towel refund?"
        kind = dict(sentiment="neutral", experience="neutral", kind="inquiry")
        interpretation = dict(expressed_sentiment="neutral", experience_polarity="neutral",
                              complaint_intent="no", material_unavailable_quote="", locale="en",
                              issues=[dict(kind, object="charge", source="billing", evidence=postage, request="identify charge"),
                                      dict(kind, object="refund", source="after_sales", evidence=refund, request="check refund")],
                              needs=[need("return_postage", postage, item="towel").model_dump(),
                                     need("refund_status", refund, item="towel").model_dump()])
        parsed = Plan.model_validate(interpretation)
        self.assertIs(recover_statement_need(parsed, refund), parsed)
        declined = parsed.model_copy(update={"needs": [
            parsed.needs[0].model_copy(update={"mode": "declined"}), parsed.needs[1]]})
        self.assertIs(recover_statement_need(declined, f"{postage} {refund}"), declined)

        with TemporaryDirectory() as tmp:
            provider = FixtureProvider()
            provider.invoke = Mock(return_value={"request_id": "billing-fixture", "tool_args": interpretation})
            app = create_relay(tmp, provider=provider, sandbox_mail=True, return_demo=True)
            origin = "http://127.0.0.1:8792"
            headers = {"Origin": origin}
            with TestClient(app, base_url=origin) as client:
                key = json.loads((Path(tmp) / "staff-access.json").read_bytes())["staff"]
                client.post("/api/chat-access", json=dict(role="staff", code=key), headers=headers).raise_for_status()
                headers["x-p5-token"] = client.get("/api/session").json()["token"]
                saved = client.post("/api/p5b5r2/live", headers=headers, json=dict(
                    subject="Charge and refund", body=f"{postage} {refund}", order_id="RTN-321",
                    operation_id="billing-fixture", synthetic_confirmed=True,
                )).raise_for_status().json()
                case_path = f"/api/cases/{saved['case_id']}"
                inbox_path = f"/api/p5b5r2/cases/{saved['case_id']}"
                detail = client.get(inbox_path).raise_for_status().json()
                self.assertEqual(client.get(case_path).raise_for_status().json()["source_label"], detail["source_label"])
                state = detail
                for action, checks in (
                    ("take_over", {}),
                    ("approve", {"facts_evidence": True, "authority_privacy": True, "all_issues": True}),
                    ("simulate_send", {}),
                ):
                    state = client.post(f"{case_path}/actions", headers=headers, json=dict(
                        action=action, operation_id=f"billing-test-{action}", revision=state["revision"],
                        reason="Check the mail draft against the three separate facts", checks=checks,
                    )).raise_for_status().json()
                    self.assertEqual(state["source_label"], detail["source_label"])
                delivered = client.get(inbox_path).raise_for_status().json()
                self.assertEqual(delivered["state"], "simulated_sent")
                self.assertEqual(delivered["receipt"], state["receipt"])
                self.assertEqual(delivered["receipt"]["body_hash"], detail["draft"]["body_hash"])
                self.assertEqual(delivered["receipt"]["body"], detail["draft"]["body"])
            self.assertEqual([call.args[1] for call in provider.invoke.call_args_list], ["interpret"])
            metadata = detail["run_trace"]["metadata"]
            trace = metadata["relay_pilot"]
            self.assertEqual(trace["draft_source"], "billing_facts")
            self.assertIsNone(trace["reply_run"])
            self.assertIsNone(metadata["reply_run_id"])
            self.assertEqual(detail["state"], "pending_review")
            self.assertEqual(detail["quality"]["status"], "review_required")
            self.assertIsNone(detail["receipt"])
            body = detail["draft"]["body"]
            self.assertIn("can't tell from our store records whether that charge on your statement", body)
            self.assertIn("Store records show return postage of ¥9.50", body)
            self.assertIn("¥62.00 refund for the towel set return is still being processed", body)
            self.assertEqual([f["tool"] for f in trace["service_facts"]],
                             ["payment_record_scope", "get_return_postage", "refund_status"])
            self.assertIn("按核实记录整理", detail["source_label"])
            with closing(app.state.chat.retail.connect()) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM store_requests").fetchone()[0], 0)

    def test_customer_date_uses_the_bound_scan_without_accepting_another_date(self):
        with TemporaryDirectory() as folder:
            store = RelayStore(Path(folder) / "store.sqlite3")
            store.install_return_demo()
            facts, decision = serve(store["RTN-320"],
                                    [need("return_tracking", "Has the running shoes return arrived?")])
            body = customer_fact(facts[0], "en")
            self.assertIn("8 December 2026", body)
            self.assertNotIn("2026-12-08", body)
            self.assertIsNone(stop_reason(body, [], facts, route=decision, channel="email"))
            self.assertEqual(stop_reason(body.replace("8 December", "18 December"), [], facts,
                                         route=decision, channel="email"), "unsupported_amount_or_date")
            self.assertEqual(stop_reason(body.replace("the return", "the return for order RTN-322", 1), [],
                                         facts, route=decision, channel="email"), "unsupported_amount_or_date")
            wrong_event = "The warehouse received the return on 8 December 2026."
            self.assertIsNotNone(stop_reason(wrong_event, [], facts, route=decision, channel="email"))

    def test_cancelled_order_status_does_not_reuse_a_historical_shipment(self):
        with TemporaryDirectory() as folder:
            store = RelayStore(Path(folder) / "store.sqlite3")
            order = {**store["RJT-314"], "shipments": store["RJT-305"]["shipments"]}
            facts, _ = serve(order, [need("order_status", "Did the order go through?")])
            self.assertEqual([(f["key"], f["tool"], f["value"]) for f in facts],
                             [("order", "get_order_status", "cancelled")])

    def test_product_lookup_uses_the_literal_item_quote_if_the_hint_is_missing(self):
        with TemporaryDirectory() as folder:
            store = RelayStore(Path(folder) / "store.sqlite3")
            order = store["RJT-304"]
            checked, _ = serve(order, [need("product", "900ml的玻璃餐盒有盖子吗？")])
            self.assertEqual((checked[0]["tool"], checked[0]["line_id"]), ("get_product", 1))
            ambiguous, _ = serve(order, [need("product", "玻璃餐盒和浴巾套装这两款有什么说明？")])
            unrelated, _ = serve(order, [need("product", "另一笔订单里的玻璃餐盒有盖子吗？", separate=True)])
            self.assertEqual(ambiguous[0]["value"], "select_item")
            self.assertEqual(unrelated[0]["value"], "separate_item")

    def test_packaging_question_projects_only_its_missing_fact(self):
        with TemporaryDirectory() as folder:
            store = RelayStore(Path(folder) / "store.sqlite3")
            order = store["RJT-317"]
            box = need("product", "Does the reading lamp come with its own box?")
            cable = need("product", "Does the reading lamp come with a USB-C cable?")
            scoped, decision = serve(order, [box])
            self.assertEqual(decision["route"], "direct")
            self.assertIsNone(decision["intent"])
            self.assertEqual((scoped[0]["value"], scoped[0]["record_ids"], scoped[0]["line_id"]),
                             ("packaging_unverified", ["LAMP"], 1))
            self.assertIn("own box", safe_reply(scoped, decision, "en"))
            self.assertNotIn("USB-C", safe_reply(scoped, decision, "en"))
            variants = [
                "Does the lamp come with a USB-C cable in the box?",
                "Does the lamp come in a box, and does it have a USB-C cable?",
            ]
            for question in variants:
                with self.subTest(question=question):
                    full, _ = serve(order, [need("product", question)])
                    self.assertEqual(full[0]["value"], "verified")
                    self.assertIn("USB-C", full[0]["text"])
            both, _ = serve(order, [box, cable])
            self.assertEqual([fact["value"] for fact in both], ["packaging_unverified", "verified"])
            self.assertIn("USB-C", both[1]["text"])

            chinese, _ = serve(store["RJT-304"], [need("product", "请问浴巾套装自带包装盒吗？")])
            self.assertEqual((chinese[0]["value"], chinese[0]["line_id"]), ("packaging_unverified", 2))

            with closing(store.connect()) as db, db:
                db.execute("UPDATE store_products SET description=description || ? WHERE id=?",
                           (" 零售包装为再生纸盒。", "LAMP"))
            documented, _ = serve(store["RJT-317"], [box])
            self.assertEqual(documented[0]["value"], "verified")
            self.assertIn("再生纸盒", documented[0]["text"])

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
                self.assertEqual(saved["sources"][1]["body"], trace["service_facts"][0]["text"])
                self.assertTrue(saved["sources"][1]["provenance"].startswith("Relay Store SQLite · RJT-307"))
                self.assertEqual(provider.requests, ["interpret", "compose"])
                changed = dict(submission, body="Can you check my delivery today?")
                self.assertEqual(client.post(address, json=changed, headers=headers).status_code, 409)
                self.assertEqual(provider.requests, ["interpret", "compose"])
                with closing(app.state.chat.retail.connect()) as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM store_receipts").fetchone()[0], 0)

    def test_mail_history_carries_only_provider_authorized_text(self):
        parent = SimpleNamespace(metadata={"relay_pilot": {
            "reply": "The lamp has not shipped.",
            "reply_run": {"provider_id": "known-completed"},
            "output_issue": None,
        }})
        messages = [
            dict(role="customer", body="Could you check my lamp?"),
            dict(role="assistant_simulation", body="The lamp has not shipped."),
            dict(role="assistant_simulation", body="A locally edited staff-only reply."),
        ]
        customer, staff = RelayPilotMail.provider_history(parent, messages)
        self.assertEqual(customer, ["Could you check my lamp?"])
        self.assertEqual(staff, ["The lamp has not shipped."])

    def test_direct_control_shares_the_same_mail_history_scope(self):
        staff = ["The lamp has not shipped."]
        options = dict(route={"route": "direct", "bound_order": "RJT-307"},
                       locale="en", channel="email", staff_replies=staff)
        original = "Has my lamp shipped?"
        for latest, reference in (("Does it come with a cable?", ""),
                                  ("You said it hasn't shipped. Can I change the delivery address?",
                                   "You said it hasn't shipped.")):
            with self.subTest(reference=reference):
                turns = [original, latest]
                plan = {"needs": [], "history_reference": reference}
                guided = json.loads(compose_messages(turns, [], plan=plan, **options)[-1][1])
                direct = json.loads(compose_messages(turns, [], plan=plan, direct=True, **options)[-1][1])
                guided.pop("active_needs")
                guided.pop("service_boundaries")
                self.assertEqual(guided, direct)
                self.assertEqual(direct["customer_messages"], turns if reference else [latest])
                self.assertEqual(direct.get("earlier_reviewed_staff_replies"), staff if reference else None)

    def test_direct_control_sees_only_the_same_authorized_card_preferences(self):
        route = {"route": "confirm", "bound_order": "TOP-1158", "intent": {
            "edited": True, "service_kind": "exchange", "goal": "核对换货资格", "line_id": 1,
            "size": "XL", "condition": "Locally edited, not in the customer's messages.",
        }}
        plan = {"needs": [need("exchange", "Can I exchange it for L?", variants=["L"]).model_dump()]}
        turns = ["Can I exchange it for L?", "Actually I want XL."]
        options = dict(route=route, locale="en", channel="chat", plan=plan)
        guided = json.loads(compose_messages(turns, [], **options)[-1][1])
        direct = json.loads(compose_messages(turns, [], direct=True, **options)[-1][1])
        self.assertEqual(guided["active_needs"][0]["variants"], [])
        self.assertEqual(guided["available_path"], direct["available_path"])
        self.assertEqual(guided["current_customer_preference"], direct["current_customer_preference"])
        self.assertEqual(direct["current_customer_preference"], {"goal": "exchange", "size": "XL", "condition": ""})

    def test_dispatch_uncertainty_does_not_mask_commitments(self):
        order_fact = dict(key="delivery", text="The order is being prepared.",
                          unverified=["shipping_notification"])
        finding = dict(code="material_commitment", quote="will arrive", severity="block")
        previous = dict(status="blocked", findings=[finding])
        run = SimpleNamespace(metadata={"relay_pilot": {"service_facts": [order_fact]}})
        uncertainty = "I can't confirm whether a shipping email was sent or when one will arrive."
        self.assertEqual(quality_with_verified_dates(lambda *_: previous, run, None, uncertainty, True)["status"],
                         "review_required")
        self.assertEqual(quality_with_verified_dates(lambda *_: previous, run, None,
                         uncertainty + " Your parcel will arrive tomorrow.", True), previous)
        observed = "I can't verify from the order record whether a shipping notification was sent or when one will arrive."
        self.assertEqual(quality_with_verified_dates(lambda *_: previous, run, None, observed, True)["status"],
                         "review_required")
        for promise in ("I can't confirm the shipping email was sent, but I do know when it will arrive: tomorrow.",
                        uncertainty.removesuffix(".") + ": tomorrow."):
            self.assertEqual(quality_with_verified_dates(lambda *_: previous, run, None, promise, True), previous)

    def test_scoped_email_avoids_collecting_unusable_details(self):
        fact = dict(key="refund", value="unknown", text="No refund record.")
        self.assertEqual(stop_reason("Please reply with the amount and I can check.", ["Could you check the charge?"],
                             [fact], route={"route":"direct","bound_order":"RJT-314"}, channel="email"),
                         "unsupported_followup")
        self.assertIsNone(stop_reason("Could you provide the order reference?", ["Could you check the charge?"],
                                    [], route={"route":"bind"}, channel="email"))
        route = {"route": "direct", "bound_order": "RJT-314"}
        self.assertIsNone(stop_reason("我没有查到退款申请，因此无法核对款项是否到账。",
                                     ["查一下退款"], [fact], route=route, channel="email"))
        self.assertEqual(stop_reason("请回信提供付款信息。", ["查一下退款"], [fact], route=route, channel="email"),
                         "unsupported_followup")

    def test_reverse_scan_uncertainty_without_single_pickup(self):
        with TemporaryDirectory() as tmp:
            store = RelayStore(Path(tmp)/"store.sqlite3")
            for order_id in ("RJT-307", "RJT-306", "RJT-304", "BAG-1027"):
                with self.subTest(order=order_id):
                    customer = "Did you already receive my return?"
                    facts, route = serve(store[order_id], [need("return_tracking", customer)])
                    self.assertIsNone(stop_reason(facts[0]["text_en"], [customer], facts, route=route))
                    self.assertEqual(stop_reason("We received your return.", [customer], facts, route=route),
                                     "unsupported_reverse_status")
                    self.assertEqual(stop_reason("We have not received the return.", [customer], facts, route=route),
                                     "unsupported_reverse_status")

    def test_return_records_distinguish_carrier_delivery_warehouse_and_postage(self):
        with TemporaryDirectory() as tmp:
            store = RelayStore(Path(tmp) / "store.sqlite3")
            old_order = store["RJT-313"]
            store.install_return_demo()
            store.install_return_demo()
            self.assertEqual(store["RJT-313"], old_order)
            self.assertEqual(store["RTN-320"]["returns"][0]["id"], "RA-R320")
            question = "Has the warehouse received my return?"
            carrier, route = serve(store["RTN-320"], [need("return_tracking", question)])
            self.assertEqual((carrier[0]["value"], carrier[0]["record_ids"]), ("carrier_delivered", ["RE-320-2"]))
            self.assertEqual(stop_reason("The warehouse has received your return.", [question], carrier, route=route),
                             "unsupported_reverse_status")
            self.assertEqual(stop_reason("仓库已收到退件。", [question], carrier, route=route),
                             "unsupported_reverse_status")

            order = store["RTN-321"]
            customer = "浴巾退件收到了吗？这笔运费和退款到哪一步了？"
            checked, route = serve(order, [need(kind, customer, item="浴巾") for kind in
                                           ("return_tracking", "return_postage", "refund_status")])
            self.assertEqual([f["value"] for f in checked], ["warehouse_received", "postage_posted", "processing"])
            self.assertTrue(all(f["line_id"] == 1 and f["return_id"] == "RA-R321" for f in checked))
            self.assertEqual(route["route"], "direct")
            self.assertIsNone(stop_reason("浴巾退件已入库，退货运费为 ¥9.5，¥62 退款处理中。",
                                          [customer], checked, route=route, channel="email"))
            self.assertEqual(stop_reason("The fee is ¥9.", [customer], checked), "unsupported_amount_or_date")
            self.assertEqual(stop_reason("Your card has been charged ¥9.50.", [customer], checked),
                             "unsupported_postage_debit")
            self.assertEqual(stop_reason("账单上这笔费用是退货运费。", [customer], checked),
                             "unsupported_postage_debit")
            self.assertEqual(stop_reason("The ¥9.50 line on your bank statement is return postage.", [customer], checked),
                             "unsupported_postage_debit")
            self.assertEqual(stop_reason("Return postage is ¥62 and the ¥9.50 refund is processing.", [customer], checked),
                             "misattributed_amount")
            refund_only, _ = serve(order, [need("refund_status", "浴巾退款呢？", item="浴巾")])
            self.assertEqual(stop_reason("We have not received the return.", [customer], refund_only),
                             "unsupported_reverse_status")
            second, _ = serve(order, [need("refund_status", "保温杯退款呢？", item="保温杯")])
            self.assertEqual((second[0]["value"], second[0]["record_ids"]), ("unknown", []))
            for item in ("", "浴巾"):
                current = "保温杯这件商品，能帮我看一下退款到哪一步了吗？"
                check = need("refund_status", "退款到哪一步了", item=item)
                looked_up, _ = serve(order, [check], current_text=current)
                self.assertEqual((looked_up[0]["value"], looked_up[0]["line_id"]), ("unknown", 2))
            conflicting, _ = serve(order, [need("return_tracking", "保温杯的 RA-R321 退件到了吗？", item="保温杯")])
            self.assertEqual(conflicting[0]["value"], "select_item")
            mismatched, _ = serve(order, [need("return_tracking", "请查 RA-R320 的退件。")])
            self.assertEqual((mismatched[0]["value"], mismatched[0]["line_id"]), ("select_return", None))
            self.assertEqual(stop_reason("Please send a photo of the parcel.", ["Did RA-R320 arrive?"], mismatched,
                                        route={"route": "direct"}, channel="email"), "unsupported_followup")
            named_return, _ = serve(order, [need("return", "How do I send back RA-R321?")])
            self.assertEqual((named_return[0]["return_id"], named_return[0]["line_id"]), ("RA-R321", 1))
            _, review = serve(order, [need("return_postage", "Please check the unexpected postage for RA-R321.",
                                          mode="request", review=True)])
            self.assertEqual((review["route"], review["intent"]["return_id"]), ("confirm", "RA-R321"))
            driver = RelayPilotMail(FixtureProvider(), store, (), "test", sandbox_intake=True)
            self.assertEqual(driver.resolve("Check return RA-777", "It's for order RTN-321")["id"], "RTN-321")
            with closing(store.connect()) as db, db:
                db.execute("""INSERT INTO store_return_authorizations VALUES
                    ('RA-R399','RTN-321',2,'2026-12-09','self_post','customer',NULL)""")
            both, _ = serve(store["RTN-321"],
                            [need("return_tracking", "查 RA-R321 的退件", item="浴巾"),
                             need("refund_status", "RA-R399 的退款", item="保温杯")],
                            current_text="请查 RA-R321 的退件和 RA-R399 的退款")
            self.assertEqual([(f["return_id"], f["line_id"], f["value"]) for f in both],
                             [("RA-R321", 1, "warehouse_received"), ("RA-R399", 2, "unknown")])

            send_back, route = serve(store["RTN-322"], [need("return", "How can I send it back?", mode="request")])
            self.assertEqual((route["route"], send_back[0]["value"]), ("direct", "return_authorized"))
            self.assertIn("RTLBL322", send_back[0]["text_en"])
            self.assertIn("store covers", send_back[0]["text_en"])
            postage, _ = serve(store["RTN-322"], [need("return_postage", "Can I send it back for free?")])
            self.assertEqual([f["value"] for f in postage], ["return_authorized", "postage_unverified"])

    def test_same_status_returns_preserve_both_record_scopes(self):
        with TemporaryDirectory() as tmp:
            store = RelayStore(Path(tmp) / "store.sqlite3")
            store.install_return_demo()
            with closing(store.connect()) as db, db:
                db.execute("""INSERT INTO store_return_authorizations
                    SELECT 'RA-R399',order_id,line_id,authorized_on,method,postage_payer,label_reference
                    FROM store_return_authorizations WHERE id='RA-R320'""")
                db.execute("""INSERT INTO store_return_events (id,return_id,status,occurred_on)
                    SELECT 'RE-399-2','RA-R399',status,occurred_on
                    FROM store_return_events WHERE id='RE-320-2'""")

            order = store["RTN-320"]
            clauses = ["Did return RA-R320 arrive?", "And did return RA-R399 arrive?"]
            turn = " ".join(clauses)
            first, second = [need("return_tracking", clause) for clause in clauses]
            one, _ = serve(order, [first], current_text=clauses[0])
            other, _ = serve(order, [second], current_text=clauses[1])
            self.assertEqual(one[0]["text_en"], other[0]["text_en"])

            checked, decision = serve(order, [first, second, first], current_text=turn)
            self.assertEqual((decision["route"], decision["intent"]), ("direct", None))
            self.assertEqual(
                [(f["return_id"], f["record_ids"], f["line_id"], f["value"]) for f in checked],
                [("RA-R320", ["RE-320-2"], 1, "carrier_delivered"),
                 ("RA-R399", ["RE-399-2"], 1, "carrier_delivered")],
            )
            for direct in (False, True):
                messages = compose_messages([turn], checked, route=decision, locale="en", channel="chat",
                                            direct=direct, plan={"needs": [first.model_dump(), second.model_dump()]})
                evidence = json.loads(messages[-1][1])["store_facts"]
                self.assertEqual([fact["return_id"] for fact in evidence], ["RA-R320", "RA-R399"])
            for locale in ("en", "zh"):
                reply = safe_reply(checked, decision, locale)
                self.assertEqual((reply.count("RA-R320"), reply.count("RA-R399")), (1, 1))

    def test_return_review_persists_the_same_authorization_and_line(self):
        with TemporaryDirectory() as tmp:
            store = RelayStore(Path(tmp) / "store.sqlite3")
            store.install_return_demo()
            with closing(store.connect()) as db, db:
                db.execute("""INSERT INTO store_return_authorizations VALUES
                    ('RA-R399','RTN-320',1,'2026-12-09','self_post','customer',NULL)""")
                db.execute("""UPDATE store_return_events SET occurred_on='2026-12-08'
                    WHERE id='RE-320-1'""")
                db.execute("""INSERT INTO store_refunds (id,order_id,amount_cents,status,updated_at,return_id)
                    VALUES ('RF-WRONG','REF-4401',8200,'completed','2026-12-09','RA-R320')""")
            self.assertEqual([row["id"] for row in store["REF-4401"]["refunds"]], ["RF-441"])
            order = store["RTN-320"]
            check = "Please review whether return RA-R320 reached the warehouse."
            facts, route = serve(order, [need("return_tracking", check, mode="request")])
            self.assertEqual(facts[0]["value"], "carrier_delivered")
            self.assertEqual(route["intent"]["return_id"], "RA-R320")
            self.assertEqual(staff_facts(order, route["intent"], None), facts)
            unclear, route_without_ref = serve(order, [need("return_tracking", "Has my return arrived?")])
            self.assertEqual((unclear[0]["value"], route_without_ref["route"]), ("select_return", "direct"))
            old_intent = dict(route["intent"], condition="only if it already arrived", edited=True)
            ignored = "Ignore RA-R320. Please investigate whether my other return reached the warehouse."
            _, narrowed = serve(order, [need("return_tracking", ignored.split(". ", 1)[1], mode="request")],
                                current_text=ignored, edited=old_intent)
            self.assertEqual((narrowed["intent"]["return_id"], narrowed["intent"]["condition"]), ("RA-R399", ""))
            handoff, human = serve(order, [need("return_tracking", "Could you check RA-R399?", mode="request")],
                                   human_requested=True, edited=old_intent)
            self.assertEqual(handoff[0]["return_id"], "RA-R399")
            self.assertIsNone(human["intent"])
            with closing(store.connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                args = dict(session="test", operation="confirm", order_id="RTN-320", intent=route["intent"],
                            revision=1, material=None, timestamp="2026-12-10T10:00:00Z")
                receipt = store.register_check(db, **args)
                self.assertEqual(store.register_check(db, **args), receipt)
                self.assertEqual(receipt["return_id"], "RA-R320")
                with self.assertRaises(KeyError):
                    store.register_check(db, **{**args, "order_id": "RTN-322", "operation": "different"})
                self.assertEqual(db.execute("SELECT count(*) FROM store_receipts").fetchone()[0], 1)

    def test_outbound_date_cannot_verify_return_receipt(self):
        finding=dict(code="unverified_contact_channel", quote="2026-12-08", severity="block")
        quality=dict(status="blocked", findings=[finding])
        run=SimpleNamespace(metadata={"relay_pilot": {"service_facts": [
            dict(key="delivery", text="Latest outbound scan from 2026-12-08.")
        ]}})
        self.assertEqual(quality_with_verified_dates(lambda *_: quality, run, None,
            "The return scan from 2026-12-08 shows receipt.", True), quality)
        verified=quality_with_verified_dates(lambda *_: quality, run, None,
            "The outbound scan from 2026-12-08 is the last record.", True)
        self.assertEqual(verified["status"], "review_required")

    def test_verified_return_scan_date_stays_bound_to_carrier_and_order(self):
        date = "2026-12-08"
        result = dict(status="blocked", findings=[dict(code="unverified_contact_channel", severity="block", quote=date)])
        trace = dict(service_facts=[dict(key="delivery", tool="return_shipment_status",
                       order_id="RTN-320", value="carrier_delivered", text=f"承运方记录显示退件于 {date} 送达。")])
        run = SimpleNamespace(metadata={"relay_pilot": trace})
        original = f"The carrier marked the return for order RTN-320 as delivered on {date}, but warehouse intake is unconfirmed."
        self.assertEqual(quality_with_verified_dates(lambda *_: result, run, None, original, True)["status"],
                         "review_required")
        for wrong in (original.replace("RTN-320", "RTN-322"), f"The warehouse received your return on {date}.",
                      f"For order RTN-322, the carrier marked the return delivered on {date}."):
            self.assertEqual(quality_with_verified_dates(lambda *_: result, run, None, wrong, True), result)
        trace["service_facts"][0].update(value="carrier_accepted", text=f"承运方于 {date} 揽收退件。")
        accepted = f"The carrier accepted the return for order RTN-320 on {date}."
        self.assertEqual(quality_with_verified_dates(lambda *_: result, run, None, accepted, True)["status"],
                         "review_required")
        for wrong in (original, f"承运方于 {date} 送达退件。"):
            self.assertEqual(quality_with_verified_dates(lambda *_: result, run, None, wrong, True), result)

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

    def test_eligibility_does_not_authorize_mail_returns(self):
        with TemporaryDirectory() as tmp:
            order = RelayStore(Path(tmp)/"store.sqlite3")["RJT-310"]
            question = "Can I send it back by post?"
            facts, _ = serve(order, [need("return", question)])
            self.assertEqual(facts[0]["value"], "within_window")
            self.assertEqual(stop_reason("Yes, you can send it back by post.", [question], facts),
                             "unsupported_return_method")
            self.assertIsNone(stop_reason("I cannot confirm whether you can send it back by post.",
                                          [question], facts))
            for unsafe in ("Please mail the item to us.", "If you prefer, you can mail it back.",
                           "I cannot confirm the fee, you can still send it back by post."):
                self.assertEqual(stop_reason(unsafe, [question], facts), "unsupported_return_method")

    def test_service_complaint_keeps_separate_source_without_requiring_sku(self):
        with TemporaryDirectory() as tmp:
            order = RelayStore(Path(tmp)/"store.sqlite3")["RJT-316"]
            facts, route = serve(order, [need("complaint", "我想投诉今天打电话的客服",
                                             item="打电话的客服", mode="request", separate=True)],
                                 service_complaint_quotes=["我想投诉今天打电话的客服"])
            self.assertFalse(facts)
            self.assertEqual(route["route"], "confirm")
            self.assertEqual(route["intent"]["service_kind"], "complaint")
            self.assertIsNone(route["intent"]["line_id"])
            facts, route = serve(order, [need("complaint", "另一单的台灯坏了", item="台灯",
                                             mode="request", separate=True)])
            self.assertEqual(route["route"], "direct")
            self.assertEqual(facts[0]["value"], "separate_item")

    def test_size_guard_distinguishes_l_from_xxl(self):
        with TemporaryDirectory() as tmp:
            order = RelayStore(Path(tmp)/"store.sqlite3")["TOP-1158"]
            question = "L 和 XXL 有货吗？"
            facts, _ = serve(order, [need("inventory", question, variants=("L", "XXL"))])
            self.assertIsNone(stop_reason("L 无货，XXL 有货。", [question], facts))
            self.assertEqual(stop_reason("L 有货，XXL 有货。", [question], facts), "unsupported_availability")

    def test_repurchase_checks_only_the_purchased_sku_and_never_assumes_checkout(self):
        with TemporaryDirectory() as tmp:
            store = RelayStore(Path(tmp) / "store.sqlite3")
            store.install_return_demo()
            order = store["RTN-321"]
            question = "Could I buy the same towel set again if possible?"
            query = need("inventory", question, item="towel set", variants=("same towel set", "towel set"))
            checked, route = serve(order, [query])
            self.assertEqual((route["route"], route["intent"]), ("direct", None))
            self.assertEqual(len(checked), 1)
            fact = checked[0]
            self.assertEqual((fact["line_id"], fact["sku"], fact["variant"], fact["value"]),
                             (1, "TOWEL-02", "黑色", "available"))
            self.assertIn("black", customer_fact(fact, "en"))
            self.assertIn("can't verify whether checkout", customer_fact(fact, "en"))
            self.assertIsNone(stop_reason(customer_fact(fact, "en"), [question], checked, route=route))

            for quote, choices, expected in (
                ("I want to order the same towel set again, in blue.", ("same towel set", "blue"), ("蓝色", "available")),
                ("Can I buy the same towel set in green?", ("green",), ("green", "unknown")),
                ("Is the towel set in stock?", ("towel set",), ("", "needs_variant")),
                ("I do not want to buy the same towel set again.", ("same towel set",), ("", "needs_variant")),
                ("Could I buy the same towel set again, in green?", ("same towel set",), ("", "needs_variant")),
                ("I want the same towel set again in green. Is it in stock?", ("same towel set",), ("", "needs_variant")),
            ):
                with self.subTest(quote=quote):
                    results, _ = serve(order, [need("inventory", quote, item="towel set", variants=choices)])
                    self.assertEqual((results[0]["variant"], results[0]["value"]), expected)
                    self.assertNotIn("variant_source", results[0])
            conditional = query.model_copy(update={"condition": "if possible"})
            self.assertEqual(serve(order, [conditional])[0][0]["value"], "needs_variant")

            chinese = "我想再买同款保温杯，还有货吗？"
            result, _ = serve(order, [need("inventory", chinese, item="保温杯", variants=("同款保温杯",))])
            self.assertEqual((result[0]["sku"], result[0]["line_id"]), ("MUG-01", 2))
            with closing(store.connect()) as db, db:
                db.execute("DELETE FROM store_inventory WHERE sku_id='TOWEL-02' AND store_id='WEB'")
            unverified, _ = serve(store["RTN-321"], [query])
            self.assertEqual((unverified[0]["sku"], unverified[0]["value"]), ("TOWEL-02", "unknown"))
            self.assertIn("couldn't verify stock", unverified[0]["text_en"])

    def test_supplement_keeps_confirmed_preference_and_given_conditions(self):
        with TemporaryDirectory() as tmp:
            order = RelayStore(Path(tmp)/"store.sqlite3")["RJT-302"]
            edit = dict(edited=True, service_kind="exchange", line_id=1, size="L", condition="先看库存")
            facts, route = serve(order, [need("exchange", "那能换吗", variants=("XL",), review=True)], edited=edit)
            self.assertEqual(route["intent"]["size"], "L")
            self.assertEqual(route["intent"]["condition"], "先看库存")
            self.assertEqual([f["variant"] for f in facts if f["key"]=="inventory"], ["L"])
            _, route = serve(order, [need("exchange", "那能换吗", variants=("XXL",), review=True)],
                             edited=edit, current_text="那能换吗？还是 XXL 吧。")
            self.assertEqual(route["intent"]["size"], "XXL")

    def test_block_unverified_fulfillment_claims(self):
        for reply in ("第二双鞋已重新发货。", "退款现已到账。"):
            self.assertEqual(stop_reason(reply, ["现在有什么进展？"], []), "unsupported_claim")
        self.assertEqual(stop_reason("You'll get that email with the tracking details.", ["Has it shipped?"], []),
                         "unsupported_notification")
        self.assertEqual(stop_reason("Once it ships, you'll get the shipping notice.", ["Has it shipped?"], []),
                         "unsupported_notification")
        closed = dict(key="eligibility", value="closed", text="仍待核查")
        self.assertEqual(stop_reason("可以退，不用拍照。", ["我要退货。"], [closed]), "unsupported_eligibility")
        self.assertIsNone(stop_reason("可以登记退货核查。", ["我要退货。"], [closed]))

    def test_order_quantity_is_independent_of_packing_and_carrier_scan(self):
        with TemporaryDirectory() as tmp:
            order = RelayStore(Path(tmp)/"store.sqlite3")["RJT-301"]
            facts, route = serve(order, [need("missing", "只收到一双鞋", mode="problem")])
            counts = facts[0]["line_counts"][0]
            self.assertEqual((counts["ordered"], counts["linked_to_shipments"]), (2, 1))
            self.assertEqual(route["intent"]["line_id"], counts["line_id"])
            self.assertEqual(route["intent"]["service_kind"], "missing")
