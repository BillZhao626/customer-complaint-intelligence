PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS store_metadata (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS store_locations (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, channel TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS store_customers (
    id TEXT PRIMARY KEY, name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS store_products (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL, description TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS store_skus (
    id TEXT PRIMARY KEY, product_id TEXT NOT NULL REFERENCES store_products(id),
    variant TEXT NOT NULL, price_cents INTEGER NOT NULL CHECK(price_cents >= 0),
    UNIQUE(product_id, variant)
);
CREATE TABLE IF NOT EXISTS store_inventory (
    store_id TEXT NOT NULL REFERENCES store_locations(id), sku_id TEXT NOT NULL REFERENCES store_skus(id),
    quantity INTEGER NOT NULL CHECK(quantity >= 0), checked_at TEXT NOT NULL,
    PRIMARY KEY(store_id, sku_id)
);
CREATE TABLE IF NOT EXISTS store_policies (
    id TEXT PRIMARY KEY, category TEXT NOT NULL, exchange_days INTEGER NOT NULL CHECK(exchange_days > 0),
    evidence_hint TEXT, terms TEXT NOT NULL, effective_on TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS store_orders (
    id TEXT PRIMARY KEY, customer_id TEXT NOT NULL REFERENCES store_customers(id),
    store_id TEXT NOT NULL REFERENCES store_locations(id), label TEXT,
    status TEXT NOT NULL CHECK(status IN ('processing','shipped','pickup','delivered','cancelled')),
    placed_at TEXT NOT NULL, delivered_at TEXT,
    entry_open INTEGER NOT NULL CHECK(entry_open IN (0,1))
);
CREATE INDEX IF NOT EXISTS store_customer_orders ON store_orders(customer_id, placed_at);
CREATE TABLE IF NOT EXISTS store_order_items (
    order_id TEXT NOT NULL REFERENCES store_orders(id), line_id INTEGER NOT NULL,
    sku_id TEXT NOT NULL REFERENCES store_skus(id), quantity INTEGER NOT NULL CHECK(quantity > 0),
    price_cents INTEGER NOT NULL CHECK(price_cents >= 0), PRIMARY KEY(order_id, line_id)
);
CREATE TABLE IF NOT EXISTS store_shipments (
    id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES store_orders(id),
    carrier TEXT NOT NULL, status TEXT NOT NULL, location TEXT, checked_at TEXT NOT NULL,
    UNIQUE(id, order_id)
);
CREATE INDEX IF NOT EXISTS store_order_shipments ON store_shipments(order_id);
CREATE TABLE IF NOT EXISTS store_shipment_items (
    shipment_id TEXT NOT NULL, order_id TEXT NOT NULL,
    line_id INTEGER NOT NULL, quantity INTEGER NOT NULL CHECK(quantity > 0),
    FOREIGN KEY(shipment_id, order_id) REFERENCES store_shipments(id, order_id),
    FOREIGN KEY(order_id, line_id) REFERENCES store_order_items(order_id, line_id),
    PRIMARY KEY(shipment_id, order_id, line_id)
);
CREATE TABLE IF NOT EXISTS store_refunds (
    id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES store_orders(id),
    amount_cents INTEGER NOT NULL CHECK(amount_cents >= 0),
    status TEXT NOT NULL CHECK(status IN ('awaiting_return','processing','completed')),
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS store_return_authorizations (
    id TEXT PRIMARY KEY, order_id TEXT NOT NULL, line_id INTEGER NOT NULL,
    authorized_on TEXT NOT NULL,
    method TEXT NOT NULL CHECK(method IN ('prepaid_label','self_post')),
    postage_payer TEXT NOT NULL CHECK(postage_payer IN ('store','customer')),
    label_reference TEXT CHECK(label_reference IS NULL OR length(trim(label_reference)) > 0),
    CHECK(method = 'self_post' OR label_reference IS NOT NULL),
    FOREIGN KEY(order_id, line_id) REFERENCES store_order_items(order_id, line_id)
);
CREATE INDEX IF NOT EXISTS store_order_returns ON store_return_authorizations(order_id, line_id);
CREATE TABLE IF NOT EXISTS store_return_events (
    id TEXT PRIMARY KEY, return_id TEXT NOT NULL REFERENCES store_return_authorizations(id),
    status TEXT NOT NULL CHECK(status IN ('carrier_accepted','carrier_delivered','warehouse_received')),
    occurred_on TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS store_return_scan ON store_return_events(return_id, occurred_on);
CREATE TABLE IF NOT EXISTS store_return_postage (
    id TEXT PRIMARY KEY, return_id TEXT NOT NULL REFERENCES store_return_authorizations(id),
    amount_cents INTEGER NOT NULL CHECK(amount_cents > 0), posted_on TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS store_return_postage_lookup ON store_return_postage(return_id);
CREATE TABLE IF NOT EXISTS store_mail_intake (
    operation_id TEXT PRIMARY KEY, scope_sha256 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS store_requests (
    id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES store_orders(id),
    session_id TEXT, operation_id TEXT NOT NULL, goal TEXT NOT NULL, requested_variant TEXT,
    customer_condition TEXT, interaction_revision INTEGER,
    status TEXT NOT NULL CHECK(status IN ('received','under_review','completed')),
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    UNIQUE(session_id, operation_id)
);
CREATE INDEX IF NOT EXISTS store_order_requests ON store_requests(order_id, session_id, created_at);
CREATE TABLE IF NOT EXISTS store_receipts (
    id TEXT PRIMARY KEY, request_id TEXT NOT NULL UNIQUE REFERENCES store_requests(id),
    kind TEXT NOT NULL CHECK(kind = 'register_review'), issued_at TEXT NOT NULL,
    scope_sha256 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS store_request_evidence (
    request_id TEXT NOT NULL REFERENCES store_requests(id), material_id TEXT NOT NULL,
    content_sha256 TEXT NOT NULL, PRIMARY KEY(request_id, material_id)
);
