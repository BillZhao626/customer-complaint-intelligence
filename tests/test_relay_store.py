"""Regression checks for scope, idempotency and persisted store evidence."""

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient

from relay import create_relay
from src.application.p7_m2_service_facts import read_results
from src.infrastructure.relay_store import RelayStore


class RelayStoreTest(unittest.TestCase):
    def test_seed_and_tool_facts(self):
        with TemporaryDirectory() as folder:
            db_path = Path(folder) / "chat.sqlite3"
            store = RelayStore(db_path)
            with closing(store.connect()) as db:
                self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
                self.assertEqual(db.execute("SELECT count(*) FROM store_orders").fetchone()[0], 80)
            self.assertEqual(list(store), list(RelayStore(db_path)))
            self.assertIsNone(store.get("RS-0001"))
            refund = next(read_results(store["REF-4401"], "退款还没到吗？"))
            self.assertEqual((refund["tool"], refund["value"], refund["order_id"]),
                             ("refund_status", "processing", "REF-4401"))
            policy = next(read_results(store["TOP-1158"], "退换政策？"))
            self.assertEqual(policy["value"], "APPAREL-30")
            partial_shipment = next(read_results(store["RJT-301"], "是不是少发了一件？"))
            self.assertIn("发运记录关联 1 件", partial_shipment["text"])

    def test_no_write_without_confirmation_or_across_sessions(self):
        with TemporaryDirectory() as folder:
            app = create_relay(folder)
            origin = dict(Origin="http://testserver")
            with TestClient(app) as client:
                current = client.post("/api/customer/session", headers=origin).json()["state"]
                bound = client.post("/api/customer/operations", headers=origin, json={
                    "operation": "bind", "revision": current["revision"], "action": "bind", "object": "TOP-1158",
                })
                self.assertEqual(bound.status_code, 202)
                denied = client.post("/api/customer/operations", headers=origin, json={
                    "operation": "without_consent", "revision": bound.json()["revision"], "action": "confirm",
                })
                self.assertEqual(denied.status_code, 409)
                foreign = client.post("/api/customer/operations", headers=origin, json={
                    "operation": "foreign", "revision": bound.json()["revision"],
                    "action": "bind", "object": "RS-0001",
                })
                self.assertEqual(foreign.status_code, 404)
                with closing(app.state.chat.retail.connect()) as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM store_receipts").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
