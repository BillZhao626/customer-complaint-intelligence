"""SQLite order and service records for a single, isolated Relay Store instance."""

from collections.abc import Mapping
from contextlib import closing
from datetime import date
from hashlib import sha256
from pathlib import Path
import sqlite3
from uuid import uuid4

from src.domain.contracts import digest
from src.infrastructure.relay_store_seed import AS_OF, DEMO_CUSTOMER, RETURN_WINDOWS, seed, seed_return_demo

SCHEMA = Path(__file__).with_suffix(".sql")
SOURCE = "Relay Store 业务记录"
SHIPMENT_STATE = {
    "processing": "订单正在备货，尚未发出。",
    "shipped": "包裹已发出，尚未签收。",
    "delivered": "配送记录显示已签收。",
    "cancelled": "订单已取消。",
}
REQUEST_STATES = {"received": "已登记，等待客服核查", "under_review": "客服正在核查", "completed": "核查已办结"}


def availability(quantity):
    if quantity is None:
        return "unknown"
    return "available" if quantity > 0 else "unavailable"


class RelayStore(Mapping):
    """Expose only orders belonging to the local demo customer."""

    def __init__(self, path):
        self.path = Path(path)
        with closing(self.connect()) as db:
            db.executescript(SCHEMA.read_text(encoding="utf-8"))
            with db:
                db.execute("BEGIN IMMEDIATE")
                if not db.execute("SELECT 1 FROM store_metadata WHERE name='seed'").fetchone():
                    seed(db)
                    db.execute("INSERT INTO store_metadata VALUES ('seed','relay-store-1')")
                self.add_service_scope(db)

    @staticmethod
    def add_service_scope(db):
        policies = {row["name"] for row in db.execute("PRAGMA table_info(store_policies)")}
        if "return_days" not in policies:
            db.execute("ALTER TABLE store_policies ADD COLUMN return_days INTEGER CHECK(return_days > 0)")
            db.executemany("UPDATE store_policies SET return_days=? WHERE id=? AND terms=?",
                           RETURN_WINDOWS)
        requests = {row["name"] for row in db.execute("PRAGMA table_info(store_requests)")}
        if "service_kind" not in requests:
            db.execute("ALTER TABLE store_requests ADD COLUMN service_kind TEXT")
        if "line_id" not in requests:
            db.execute("ALTER TABLE store_requests ADD COLUMN line_id INTEGER")
        if "return_id" not in requests:
            db.execute("ALTER TABLE store_requests ADD COLUMN return_id TEXT REFERENCES store_return_authorizations(id)")
        refunds = {row["name"] for row in db.execute("PRAGMA table_info(store_refunds)")}
        if "return_id" not in refunds:
            db.execute("ALTER TABLE store_refunds ADD COLUMN return_id TEXT REFERENCES store_return_authorizations(id)")

    def install_return_demo(self):
        """Add independent demo records without changing any existing order or study fixture."""
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM store_metadata WHERE name='return-demo'").fetchone():
                seed_return_demo(db)
                db.execute("INSERT INTO store_metadata VALUES ('return-demo','1')")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=12)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def __iter__(self):
        with closing(self.connect()) as db:
            ids = db.execute("""SELECT id FROM store_orders WHERE customer_id=?
                              ORDER BY label IS NULL, id""", (DEMO_CUSTOMER,)).fetchall()
        return iter(row["id"] for row in ids)

    def __len__(self):
        with closing(self.connect()) as db:
            return db.execute("SELECT count(*) FROM store_orders WHERE customer_id=?",
                              (DEMO_CUSTOMER,)).fetchone()[0]

    def order_cards(self, granted):
        with closing(self.connect()) as db:
            rows = db.execute("""SELECT o.id, o.label, p.name FROM store_orders o
                JOIN store_order_items i ON i.order_id=o.id AND i.line_id=1
                JOIN store_skus s ON s.id=i.sku_id JOIN store_products p ON p.id=s.product_id
                WHERE o.customer_id=? ORDER BY o.label IS NULL, o.id""", (DEMO_CUSTOMER,)).fetchall()
        allowed = set(granted)
        return [dict(id=row["id"], label=row["label"] or f"{row['name']} · {row['id']}")
                for row in rows if row["id"] in allowed]

    def __getitem__(self, order_id):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN")
            row = db.execute("""SELECT o.*, l.name AS store_name FROM store_orders o
                JOIN store_locations l ON l.id=o.store_id WHERE o.id=? AND o.customer_id=?""",
                (order_id, DEMO_CUSTOMER)).fetchone()
            if not row:
                raise KeyError(order_id)
            line_items = [dict(item) for item in db.execute("""
                SELECT i.line_id,i.quantity,i.price_cents,s.id AS sku,s.variant,p.id AS product_id,
                       p.name,p.category,p.description
                FROM store_order_items i JOIN store_skus s ON s.id=i.sku_id
                JOIN store_products p ON p.id=s.product_id
                WHERE i.order_id=? ORDER BY i.line_id""", (order_id,))]
            primary = line_items[0]
            days = ((date.fromisoformat(AS_OF) - date.fromisoformat(row["delivered_at"])).days
                    if row["delivered_at"] else None)
            line_services = {}
            for line in line_items:
                rule = db.execute("""SELECT * FROM store_policies WHERE category=? AND effective_on <= ?
                    ORDER BY effective_on DESC,id LIMIT 1""", (line["category"], AS_OF)).fetchone()
                inventory = [dict(item) for item in db.execute("""
                    SELECT s.variant,s.id AS sku,i.quantity,i.checked_at FROM store_skus s LEFT JOIN store_inventory i
                    ON i.sku_id=s.id AND i.store_id=? WHERE s.product_id=? ORDER BY s.id""",
                    (row["store_id"], line["product_id"]))]
                line_services[line["line_id"]] = dict(availability_records=inventory,
                    policy=dict(rule) if rule else None, days_from_delivery=days)
            primary_service = line_services[primary["line_id"]]
            policy, inventory = primary_service["policy"], primary_service["availability_records"]
            shipments = [dict(item) for item in db.execute("""SELECT * FROM store_shipments
                WHERE order_id=? ORDER BY checked_at DESC,id""", (order_id,))]
            parcels = [dict(item) for item in db.execute("""SELECT shipment_id,line_id,quantity
                FROM store_shipment_items WHERE order_id=? ORDER BY shipment_id,line_id""", (order_id,))]
            refunds = [dict(item) for item in db.execute("""SELECT f.id,f.amount_cents,f.status,f.updated_at,f.return_id
                FROM store_refunds f WHERE f.order_id=? AND (f.return_id IS NULL OR EXISTS (
                    SELECT 1 FROM store_return_authorizations a WHERE a.id=f.return_id AND a.order_id=f.order_id
                )) ORDER BY f.updated_at DESC,f.id""", (order_id,))]
            returns = [dict(record) for record in db.execute("""SELECT *
                FROM store_return_authorizations WHERE order_id=? ORDER BY authorized_on DESC,id""", (order_id,))]
            for record in returns:
                record["events"] = [dict(event) for event in db.execute("""SELECT id,status,occurred_on
                    FROM store_return_events WHERE return_id=? ORDER BY occurred_on DESC,
                    CASE status WHEN 'warehouse_received' THEN 0 WHEN 'carrier_delivered' THEN 1 ELSE 2 END,id""",
                    (record["id"],))]
                record["postage"] = [dict(charge) for charge in db.execute("""SELECT id,amount_cents,posted_on
                    FROM store_return_postage WHERE return_id=? ORDER BY posted_on DESC,id""", (record["id"],))]
        order = dict(row)
        eligibility = "pending"
        if row["entry_open"] and days is not None and policy:
            eligibility = "eligible" if 0 <= days <= policy["exchange_days"] else "outside_window"
        shipment = shipments[0] if shipments else None
        if row["status"] == "pickup" and shipment and shipment["location"]:
            delivery = f"包裹已到{shipment['location']}，尚未签收。"
        elif row["status"] == "shipped" and shipment and shipment["location"]:
            delivery = f"包裹已发出，最后一条物流记录在{shipment['location']}，尚未签收。"
        else:
            delivery = SHIPMENT_STATE.get(row["status"], "目前没有已确认的配送进度。")
        return dict(order, label=row["label"] or f"{primary['name']} · {order_id}",
                    entry="open" if row["entry_open"] else "closed", delivery=delivery, preferred=None,
                    material=policy["evidence_hint"] if policy else None,
                    service=dict(source=SOURCE, as_of=AS_OF, eligibility=eligibility,
                                 inventory={r["variant"]: availability(r["quantity"]) for r in inventory},
                                 availability_records=inventory, policy=dict(policy) if policy else None),
                    line_items=line_items, line_services=line_services, shipments=shipments,
                    parcels=parcels, refunds=refunds, returns=returns)

    def claim_mail_input(self, operation, scope):
        fingerprint = digest(scope)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO store_mail_intake VALUES (?,?)", (operation, fingerprint))
            saved, = db.execute("SELECT scope_sha256 FROM store_mail_intake WHERE operation_id=?", (operation,)).fetchone()
            if saved != fingerprint:
                raise PermissionError("Mail operation already has a different scope")

    def register_check(self, db, *, session, operation, order_id, intent, revision, material, timestamp):
        # The caller holds the same BEGIN IMMEDIATE transaction as the confirmed chat operation.
        owner = db.execute("SELECT customer_id FROM store_orders WHERE id=?", (order_id,)).fetchone()
        if not owner or owner["customer_id"] != DEMO_CUSTOMER or revision < 1:
            raise KeyError(order_id)
        record = dict(order=order_id, revision=revision, intent=intent, material=material)
        prior = db.execute("""SELECT q.id,r.scope_sha256 FROM store_requests q
            JOIN store_receipts r ON r.request_id=q.id WHERE q.session_id=? AND q.operation_id=?""",
            (session, operation)).fetchone()
        identity = digest(record)
        if prior:
            if prior["scope_sha256"] != identity:
                raise ValueError("核查事项已经变更，请重新核对后提交。")
            return self.request_for_session(db, session, prior["id"])
        request_id = "SR-" + uuid4().hex[:16].upper()
        receipt_id = "RC-" + uuid4().hex[:16].upper()
        line_id = intent.get("line_id")
        if line_id is not None and not db.execute(
                "SELECT 1 FROM store_order_items WHERE order_id=? AND line_id=?", (order_id, line_id)
        ).fetchone():
            raise KeyError("order line")
        return_id = intent.get("return_id")
        if return_id and not db.execute("""SELECT 1 FROM store_return_authorizations
                   WHERE id=? AND order_id=? AND line_id=?""", (return_id, order_id, line_id)).fetchone():
            raise KeyError("return authorization scope")
        db.execute("""INSERT INTO store_requests
            (id,order_id,session_id,operation_id,goal,requested_variant,customer_condition,
             interaction_revision,status,created_at,updated_at,service_kind,line_id,return_id)
            VALUES (?,?,?,?,?,?,?,?,'received',?,?,?,?,?)""",
                   (request_id, order_id, session, operation, intent["goal"], intent.get("size"),
                    intent.get("condition"), revision, timestamp, timestamp, intent.get("service_kind"), line_id,
                    return_id))
        db.execute("INSERT INTO store_receipts VALUES (?,?,'register_review',?,?)",
                   (receipt_id, request_id, timestamp, identity))
        if material and material["status"] == "received":
            source = db.execute("SELECT bytes FROM chat_materials WHERE id=? AND session=? AND object=?",
                                (material["id"], session, order_id)).fetchone()
            if not source:
                raise KeyError("attachment scope")
            db.execute("INSERT INTO store_request_evidence VALUES (?,?,?)",
                       (request_id, material["id"], sha256(source["bytes"]).hexdigest()))
        return self.request_for_session(db, session, request_id)

    def request_for_session(self, db, session, request_id):
        row = db.execute("""SELECT q.id AS request_id,q.order_id,q.status,q.goal,q.requested_variant,
            q.customer_condition,q.updated_at,q.service_kind,q.line_id,q.return_id,r.id AS receipt_id,r.issued_at
            FROM store_requests q JOIN store_receipts r ON r.request_id=q.id
            WHERE q.session_id=? AND q.id=?""", (session, request_id)).fetchone()
        if row is None:
            raise KeyError(request_id)
        record = dict(row)
        if record["return_id"] is None:
            del record["return_id"]
        return dict(record, status_text=REQUEST_STATES[row["status"]])

    def latest_request(self, db, session, order_id):
        row = db.execute("""SELECT id FROM store_requests WHERE session_id=? AND order_id=?
                            ORDER BY created_at DESC,id LIMIT 1""", (session, order_id)).fetchone()
        return self.request_for_session(db, session, row["id"]) if row else None

    def mark_under_review(self, db, session, request_id, timestamp):
        db.execute("""UPDATE store_requests SET status='under_review',updated_at=?
                      WHERE id=? AND session_id=? AND status='received'""", (timestamp, request_id, session))
        return self.request_for_session(db, session, request_id)
