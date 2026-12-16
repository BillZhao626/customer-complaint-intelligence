"""Scoped catalog, policy and inventory for the opt-in size exchange sandbox."""
from datetime import date
from uuid import uuid4

from src.application.product_workflow import Conflict
from src.infrastructure.relay_store_seed import AS_OF

SCHEMA = """
CREATE TABLE IF NOT EXISTS store_size_exchange_terms (
    id TEXT PRIMARY KEY, effective_on TEXT NOT NULL, window_days INTEGER NOT NULL CHECK (window_days > 0),
    inspection_required INTEGER NOT NULL CHECK (inspection_required = 1)
);
CREATE TABLE IF NOT EXISTS store_size_exchange_orders (
    order_id TEXT PRIMARY KEY REFERENCES store_orders(id),
    terms_id TEXT NOT NULL REFERENCES store_size_exchange_terms(id)
);
CREATE TABLE IF NOT EXISTS store_garment_measurements (
    sku_id TEXT PRIMARY KEY REFERENCES store_skus(id), chest_cm INTEGER NOT NULL CHECK(chest_cm > 0)
);
CREATE TABLE IF NOT EXISTS store_exchange_reservations (
    id TEXT PRIMARY KEY, request_id TEXT NOT NULL UNIQUE REFERENCES store_requests(id),
    order_id TEXT NOT NULL, line_id INTEGER NOT NULL, store_id TEXT NOT NULL,
    sku_id TEXT NOT NULL, terms_id TEXT NOT NULL REFERENCES store_size_exchange_terms(id),
    operation TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE(order_id,line_id),
    FOREIGN KEY (order_id,line_id) REFERENCES store_order_items(order_id,line_id),
    FOREIGN KEY (store_id,sku_id) REFERENCES store_inventory(store_id,sku_id)
);
"""


def garment_record(db, order_id, line_id, purchased, variant):
    """Read one same-product option, including the owned SKU. Never infer workflow eligibility."""
    rows = db.execute("""SELECT target.id AS target_sku, target.variant, g.chest_cm
        FROM store_order_items l JOIN store_skus original ON original.id=l.sku_id
        JOIN store_skus target ON target.product_id=original.product_id AND target.variant=?
        LEFT JOIN store_garment_measurements g ON g.sku_id=target.id
        WHERE l.order_id=? AND l.line_id=? AND l.sku_id=?""",
        (variant, order_id, line_id, purchased)).fetchmany(2)
    if len(rows)>1:
        return None, 'NEEDS_OBJECT'
    if not rows or rows[0]['chest_cm'] is None:
        return None, 'NOT_FOUND_IN_SCOPE'
    return dict(rows[0]), 'FOUND'


def quote(db, order_id, line_id, variant):
    """Read the transaction's current facts. Customer reports are not inspection evidence."""
    row = db.execute("""SELECT o.id AS order_id,o.store_id,o.status,o.delivered_at,o.entry_open,
        l.line_id,l.price_cents,s.id AS target_sku,s.price_cents AS target_price,
        s.variant,g.chest_cm,i.quantity,i.checked_at,p.id AS terms_id,p.window_days,p.effective_on,
        p.inspection_required,r.id AS existing_reservation,
        EXISTS(SELECT 1 FROM store_return_authorizations a WHERE a.order_id=o.id AND a.line_id=l.line_id)
          OR EXISTS(SELECT 1 FROM store_refunds f WHERE f.order_id=o.id
            AND (f.return_id IS NULL OR EXISTS(SELECT 1 FROM store_return_authorizations a
                 WHERE a.id=f.return_id AND a.order_id=o.id AND a.line_id=l.line_id))) AS existing_after_sales
        FROM store_orders o
        JOIN store_order_items l ON l.order_id=o.id AND l.line_id=?
        JOIN store_skus purchased ON purchased.id=l.sku_id
        JOIN store_size_exchange_orders e ON e.order_id=o.id
        JOIN store_size_exchange_terms p ON p.id=e.terms_id AND p.effective_on<=?
        LEFT JOIN store_skus s ON s.product_id=purchased.product_id AND s.variant=? AND s.id<>purchased.id
        LEFT JOIN store_garment_measurements g ON g.sku_id=s.id
        LEFT JOIN store_inventory i ON i.store_id=o.store_id AND i.sku_id=s.id
        LEFT JOIN store_exchange_reservations r ON r.order_id=o.id AND r.line_id=l.line_id
        WHERE o.id=?""", (line_id, AS_OF, variant, order_id)).fetchone()
    if row is None:
        return None
    data = dict(row)
    delivered = data["delivered_at"]
    elapsed = (date.fromisoformat(AS_OF) - date.fromisoformat(delivered)).days if delivered else None
    data["window"] = ("unknown" if elapsed is None or data["status"] != "delivered" else
                      "within" if 0 <= elapsed <= data["window_days"] else "outside")
    data["stock"] = (data["quantity"] if data["checked_at"] == AS_OF else None)
    data["same_price"] = data["target_price"] is not None and data["target_price"] == data["price_cents"]
    data["submittable"] = bool(data["window"] == "within" and data["entry_open"] and
        data["same_price"] and data["stock"] and not data["existing_after_sales"]
        and not data["existing_reservation"])
    return data


def record_for(db, request_id):
    row = db.execute("""SELECT r.id,r.request_id,r.order_id,r.line_id,r.store_id,r.sku_id,s.variant,
                               r.operation,r.created_at
                        FROM store_exchange_reservations r JOIN store_skus s ON s.id=r.sku_id
                        WHERE r.request_id=?""", (request_id,)).fetchone()
    return dict(row) if row else None


def reserve(db, *, request_id, session, order_id, line_id, variant, operation, actor, timestamp):
    """Commit stock and its durable receipt in the caller's single chat/Store transaction."""
    request = db.execute("""SELECT status,service_kind,goal,order_id,line_id,requested_variant
                            FROM store_requests WHERE id=? AND session_id=?""", (request_id, session)).fetchone()
    if not request or tuple(request)[1:] != ("exchange", "核对换货资格", order_id, line_id, variant):
        raise Conflict("当前核查申请与待预留商品不符。")
    prior = record_for(db, request_id)
    if prior:
        if prior["operation"] != operation:
            raise Conflict("这笔换码已经预留。")
        return prior, False
    data = quote(db, order_id, line_id, variant)
    if request["status"] != "under_review" or not data or not data["submittable"]:
        raise Conflict("换货期、订单状态、同价条件或库存已有变化，无法预留。")
    update = db.execute("""UPDATE store_inventory SET quantity=quantity-1
                          WHERE store_id=? AND sku_id=? AND quantity>0 AND checked_at=?""",
                        (data["store_id"], data["target_sku"], data["checked_at"]))
    if update.rowcount != 1:
        raise Conflict("这款商品已无可预留库存。")
    db.execute("""INSERT INTO store_exchange_reservations
                  (id,request_id,order_id,line_id,store_id,sku_id,terms_id,operation,actor,created_at)
                  VALUES (?,?,?,?,?,?,?,?,?,?)""",
               ("ER-" + uuid4().hex[:16].upper(), request_id, order_id, line_id,
                data["store_id"], data["target_sku"], data["terms_id"], operation, actor, timestamp))
    db.execute("UPDATE store_requests SET status='completed',updated_at=? WHERE id=?", (timestamp, request_id))
    return record_for(db, request_id), True


def notice(reservation):
    return (f"客服已核查并为这笔换码预留 {reservation['variant']} 1 件，预留回执 {reservation['id']}。"
            "目前还未寄出替换商品，请先保留原商品，退寄安排需另行确认。")
