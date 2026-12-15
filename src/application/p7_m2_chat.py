"""Durable chat timeline, local decision records and the existing product review bridge."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import logging
import re
import secrets
import sqlite3
from threading import RLock
from uuid import uuid4

from src.application import p7_m2_chat_policy as policy
from src.application import p7_m2_service_facts as service
from src.application.p5b8r1_contracts import parse_outcome
from src.application.p5b8r1_guard import assess
from src.application.product_workflow import Conflict
from src.domain.contracts import digest
from src.infrastructure.relay_store import RelayStore

LOGGER = logging.getLogger(__name__)
ERROR_COPY = "这次暂时没能生成回复。你已发出的内容会保留，可以继续补充，或转本地人工。"
CASE_COPY = {
    "registered": "已登记本地核查，等待客服处理。",
    "handoff": "已请求本地人工，等待接手。",
    "taken_over": "本地客服已接手，可以继续补充。",
    "verified": "本地记录核对完成。回复审核后会在这里显示。",
}
UNBOUND = ""
RECEIPT_FINDINGS = frozenset((
    "attachment receipt/view claim lacks scoped attachment manifest",
    "Customer-reported photos are not an attachment receipt or viewing event.",
    "No received attachment manifest exists in this pipeline",
))


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def encode(value):
    return json.dumps(value, ensure_ascii=False)


def blank_scope():
    return dict(texts=[], intent=None, material=None, analysis=None, analysis_id=None,
                route=None, ticket=None, handled=False)


def review_status(case):
    """The product's per-version review event is the approval source of truth."""
    version, draft = case["current_version"], case["draft"]
    approval = next((event for event in reversed(case["events"])
                     if event["action"] == "approve" and event["version"] == version), None)
    approved = bool(case["state"] in ("approved", "simulated_sent") and draft and approval
                    and approval["details"].get("body_hash") == draft["body_hash"])
    return dict(approved=approved, version=version, approved_revision=approval["revision"] if approved else None)


def review_gate(quality):
    return {key: value for key, value in quality.items() if key != "human_approved"}


def staff_draft(draft):
    return dict(draft, quality=review_gate(draft["quality"])) if draft else None


class Chat:
    def __init__(self, path, product, orders, provider=None, allowed=(), phase="chat_browser"):
        self.path = path
        self.product = product
        self.orders = orders
        self.retail = orders if isinstance(orders, RelayStore) else None
        self.progressive = self.retail is not None or any(order.get("service") for order in orders.values())
        self.provider = provider
        self.allowed = frozenset(allowed)
        self.phase = phase
        self.worker = ThreadPoolExecutor(max_workers=2, thread_name_prefix="customer-chat")
        self.bridge_lock = RLock()
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS chat_sessions (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL UNIQUE, state TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS chat_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT NOT NULL, time TEXT NOT NULL,
                    kind TEXT NOT NULL, payload TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS chat_timeline ON chat_events(session, seq);
                CREATE TABLE IF NOT EXISTS chat_operations (
                    session TEXT NOT NULL, id TEXT NOT NULL, hash TEXT NOT NULL,
                    result TEXT NOT NULL, PRIMARY KEY(session, id));
                CREATE TABLE IF NOT EXISTS chat_materials (
                    id TEXT PRIMARY KEY, session TEXT NOT NULL, object TEXT NOT NULL,
                    media_type TEXT NOT NULL, bytes BLOB NOT NULL);
                CREATE TABLE IF NOT EXISTS chat_tickets (
                    id TEXT PRIMARY KEY, session TEXT NOT NULL, object TEXT NOT NULL,
                    created TEXT NOT NULL, record TEXT NOT NULL, case_id TEXT UNIQUE);
                CREATE TABLE IF NOT EXISTS chat_turns (
                    session TEXT NOT NULL, operation TEXT NOT NULL, trace TEXT NOT NULL,
                    PRIMARY KEY(session, operation));
            """)

    @contextmanager
    def connect(self, *, write=False):
        db = sqlite3.connect(self.path, timeout=12)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def new(self):
        session, token = uuid4().hex, secrets.token_urlsafe(32)
        state = dict(object=UNBOUND, scopes={UNBOUND: blank_scope()}, pending=None, revision=0,
                     granted=list(self.orders))
        with self.connect(write=True) as db:
            db.execute("INSERT INTO chat_sessions VALUES (?,?,?)", (session, digest(token), encode(state)))
        return token

    def session(self, token):
        if not token:
            raise KeyError("missing conversation")
        with self.connect() as db:
            row = db.execute("SELECT id FROM chat_sessions WHERE owner=?", (digest(token),)).fetchone()
        if row is None:
            raise KeyError("unknown conversation")
        return row["id"]

    def state(self, db, session):
        row = db.execute("SELECT state FROM chat_sessions WHERE id=?", (session,)).fetchone()
        if row is None:
            raise KeyError(session)
        return json.loads(row["state"])

    def save(self, db, session, state):
        db.execute("UPDATE chat_sessions SET state=? WHERE id=?", (encode(state), session))

    def current(self, state):
        return state["scopes"][state["object"]]

    def public(self, state):
        current = self.current(state)
        material = current["material"]
        return dict(revision=state["revision"], object=state["object"] or None,
                    orders=self.retail.order_cards(state["granted"]) if self.retail is not None else
                    [dict(id=id, label=self.orders[id]["label"]) for id in state["granted"]],
                    busy=bool(state["pending"]), route=current["route"], intent=current["intent"],
                    material=material and dict(status=material["status"]),
                    status=current.get("status"), live=self.provider is not None)

    def event(self, db, session, kind, **payload):
        db.execute("INSERT INTO chat_events(session,time,kind,payload) VALUES (?,?,?,?)",
                   (session, now(), kind, encode(payload)))

    def changed(self, db, session, state):
        self.save(db, session, state)
        self.event(db, session, "state", **self.public(state))

    def events(self, session, after=0, limit=100):
        with self.connect() as db:
            return [dict(seq=row["seq"], time=row["time"], kind=row["kind"], **json.loads(row["payload"]))
                    for row in db.execute("SELECT * FROM chat_events WHERE session=? AND seq>? ORDER BY seq LIMIT ?",
                                          (session, after, limit))]

    def snapshot(self, session):
        with self.connect() as db:
            db.execute("BEGIN")
            state = self.state(db, session)
            rows = db.execute("SELECT * FROM chat_events WHERE session=? ORDER BY seq", (session,)).fetchall()
        events = [dict(seq=row["seq"], time=row["time"], kind=row["kind"], **json.loads(row["payload"]))
                  for row in rows]
        return dict(session=session, state=self.public(state), events=events, cursor=events[-1]["seq"] if events else 0)

    def command(self, session, operation, revision, action, payload, material=None):
        with self.bridge_lock:
            result = self.apply_command(session, operation, revision, action, payload, material)
            if result["ticket"]:
                try:
                    self.reconcile(result["ticket"])
                except (Conflict, KeyError, ValueError, sqlite3.Error) as exc:
                    LOGGER.warning("Chat review link pending (%s)", type(exc).__name__)
            return result

    def confirm_intent(self, scope, payload):
        if payload.get("exchange_hold"):
            raise Conflict("本工作台没有可授权的换码预留。")

    def supplement_ticket(self, db, ticket):
        db.execute("""UPDATE chat_tickets SET record=json_set(
            record, '$.verification', json('null'),
            '$.supplement_count', coalesce(json_extract(record,'$.supplement_count'),0)+1)
            WHERE id=?""", (ticket,))

    def apply_command(self, session, operation, revision, action, payload, material):
        hashed = digest([action, revision, payload])
        scheduled = None
        sync = None
        with self.connect(write=True) as db:
            prior = db.execute("SELECT * FROM chat_operations WHERE session=? AND id=?",
                               (session, operation)).fetchone()
            if prior:
                if prior["hash"] != hashed:
                    raise Conflict("operation payload changed")
                return json.loads(prior["result"])
            state = self.state(db, session)
            scope = self.current(state)
            if revision != state["revision"]:
                raise Conflict("conversation changed")
            if state["pending"] and action != "human" and not (self.progressive and action == "bind"):
                raise Conflict("a turn is in progress")
            state["revision"] += 1
            if action == "message":
                text = payload["text"]
                if self.provider is not None and text not in self.allowed:
                    raise ValueError("此实测实例只接收预先核准的测试消息。")
                if sum(len(s["texts"]) for s in state["scopes"].values()) >= 60:
                    raise Conflict("conversation capacity reached")
                scope["texts"].append(text)
                self.event(db, session, "message", author="customer", text=text, object=state["object"])
                store_request = None
                if self.retail is not None and state["object"] and service.REQUEST_STATUS.search(text):
                    store_request = self.retail.latest_request(db, session, state["object"])
                if store_request:
                    self.event(db, session, "message", author="assistant", object=state["object"],
                               source="sandbox_record", text=f"这笔核查申请{store_request['status_text']}。")
                else:
                    if scope.get("status") in ("replied", "withdrawn"):
                        scope.update(ticket=None, status=None, intent=None)
                    if scope["ticket"]:
                        scope["route"] = "registered"
                        sync = scope["ticket"]
                        self.supplement_ticket(db, sync)
                    else:
                        scheduled = self.queue_turn(db, session, state, operation)
            elif action == "bind":
                id = payload["object"]
                if id not in state["granted"]:
                    raise KeyError("object")
                if state["object"] == id:
                    raise Conflict("object already selected")
                if self.progressive:
                    state["pending"] = None
                target = state["scopes"].setdefault(id, blank_scope())
                if not state["object"] and scope["texts"]:
                    target["texts"] = scope["texts"] + target["texts"]
                    state["scopes"][UNBOUND] = blank_scope()
                    if not target["ticket"]:
                        scheduled = self.queue_turn(db, session, state, operation, object_id=id)
                state["object"] = id
                self.event(db, session, "object", object=id, label=self.orders[id]["label"])
                if not scheduled and target["route"] in ("evidence", "confirm", "human"):
                    self.event(db, session, "offer", object=id, route=target["route"], intent=target["intent"],
                               revision=state["revision"], material_label=self.orders[id]["material"])
            elif action in ("upload", "unavailable"):
                if scope["route"] != "evidence" or not state["object"] or scope["ticket"]:
                    raise Conflict("evidence card expired")
                id = uuid4().hex
                if material is not None:
                    db.execute("INSERT INTO chat_materials VALUES (?,?,?,?,?)",
                               (id, session, state["object"], payload["media_type"], material))
                scope["material"] = dict(id=id, status="received" if material is not None else "unavailable")
                scope["route"] = "confirm"
                self.event(db, session, "customer_action", object=state["object"], text=(
                    "已收到这笔订单的照片，等待核实。" if material is not None else "我暂时无法提供照片。"))
                if material is None:
                    self.event(db, session, "message", author="assistant", object=state["object"],
                               text="可以先登记本地人工核查，我会注明目前无法提供照片。")
                self.event(db, session, "offer", object=state["object"], route="confirm", revision=state["revision"])
            elif action == "edit":
                if scope["route"] != "confirm" or scope["ticket"]:
                    raise Conflict("confirmation expired")
                prior_intent = scope["intent"] or {}
                same_goal = payload["goal"] == prior_intent.get("goal")
                editable_goals = {"核对换货资格": "exchange", "核对售后资格": "return", "仅核对库存": "inventory"}
                kind = editable_goals.get(payload["goal"])
                if not same_goal and not kind:
                    raise Conflict("核查事项已变化，请先说明想核对的内容。")
                scope_fields = dict(prior_intent) if same_goal else {}
                if not same_goal and prior_intent.get("service_kind"):
                    if prior_intent.get("line_id") is None:
                        raise Conflict("请先选择要核对的商品。")
                    scope_fields.update(service_kind=kind, line_id=prior_intent["line_id"])
                size = payload["size"]
                if size and not (size.isascii() or size in ("同款", "大一码", "小一码")):
                    order = self.orders.get(state["object"])
                    line = (order or {}).get("line_services", {}).get(scope_fields.get("line_id"), {})
                    if not any(row["variant"] == size for row in line.get("availability_records", [])):
                        raise ValueError("请填写当前商品的规格。")
                scope["intent"] = dict(scope_fields, **payload, edited=True)
                self.event(db, session, "customer_action", object=state["object"], text="我已修改这次想先核对的事项。")
                self.event(db, session, "offer", object=state["object"], route="confirm", revision=state["revision"])
            elif action == "withdraw":
                if scope["ticket"] or scope["route"] not in ("confirm", "evidence"):
                    raise Conflict("当前没有可撤回的待确认诉求。")
                scope.update(route=None, intent=None, status="withdrawn")
                scope.pop("task_context", None)
                self.event(db, session, "result", object=state["object"], status="withdrawn",
                           text="已撤回待确认诉求，未创建本地核查登记。")
            elif action in ("confirm", "human"):
                if action == "confirm" and (scope["route"] != "confirm" or scope["ticket"]):
                    raise Conflict("confirmation expired")
                if action == "confirm":
                    self.confirm_intent(scope, payload)
                if scope["ticket"]:
                    sync = scope["ticket"]
                    db.execute("UPDATE chat_tickets SET record=json_set(record,'$.want_human',json('true')) WHERE id=?",
                               (sync,))
                else:
                    sync = self.create_ticket(db, session, operation, state, action)
                scope["route"] = "registered"
                scope["status"] = "confirmed" if action == "confirm" else "handoff_pending"
                if action == "confirm":
                    self.event(db, session, "customer_action", object=state["object"],
                               text="已确认诉求，同意登记本地核查。")
            else:
                raise ValueError("未知操作。")
            self.changed(db, session, state)
            result = dict(accepted=True, operation=operation, revision=state["revision"], ticket=sync)
            db.execute("INSERT INTO chat_operations VALUES (?,?,?,?)", (session, operation, hashed, encode(result)))
        if scheduled:
            self.worker.submit(self.run_turn, session, operation, *scheduled)
        return result

    def queue_turn(self, db, session, state, operation, object_id=None):
        object_id = state["object"] if object_id is None else object_id
        scope = state["scopes"][object_id]
        state["pending"] = dict(operation=operation, object=object_id)
        if scope["route"] != "registered":
            scope["route"] = None
        self.event(db, session, "progress", stage="received", text="正在理解你的问题…", object=object_id)
        return object_id, json.loads(encode(scope))

    def create_ticket(self, db, session, operation, state, action):
        scope = self.current(state)
        object_id = state["object"]
        label = self.orders[object_id]["label"] if object_id else "客户会话"
        source = scope["texts"] or ["希望由人工客服接手。"]
        email = policy.email_input(session, label, operation, source)
        ticket = dict(id=uuid4().hex, object=object_id, label=label, intent=scope["intent"] or dict(
            goal="核对客户问题", size="", condition="先了解情况，再决定是否办理"),
            email=email.model_dump(), material=scope["material"], analysis=scope["analysis"],
            analysis_id=scope["analysis_id"], live=self.provider is not None,
            registered=action == "confirm", want_human=True, confirmed_revision=state["revision"],
            created=now(), supplement_count=0, verification=None, receipt=None)
        if action == "confirm" and self.retail is not None:
            ticket["business"] = self.retail.register_check(
                db, session=session, operation=operation, order_id=object_id, intent=ticket["intent"],
                revision=state["revision"], material=ticket["material"], timestamp=ticket["created"])
            self.event(db, session, "business_request", object=object_id, business=ticket["business"])
        scope["ticket"] = ticket["id"]
        db.execute("INSERT INTO chat_tickets VALUES (?,?,?,?,?,NULL)",
                   (ticket["id"], session, object_id, ticket["created"], encode(ticket)))
        return ticket["id"]

    def stage(self, session, operation, object_id, stage, text):
        with self.connect(write=True) as db:
            state = self.state(db, session)
            if not state["pending"] or state["pending"]["operation"] != operation:
                return False
            if state["scopes"][object_id]["ticket"]:
                return False
            self.event(db, session, "progress", object=object_id, stage=stage, text=text)
        return True

    def publish_fact(self, session, operation, object_id, fact):
        with self.connect(write=True) as db:
            state = self.state(db, session)
            if ((state["pending"] or {}).get("operation") != operation
                    or state["scopes"][object_id]["ticket"]):
                return False
            self.event(db, session, "service_fact", object=object_id, operation=operation,
                       revision=state["revision"], fact=fact)
        return True

    def run_turn(self, session, operation, object_id, scope):
        order = self.orders.get(object_id)
        trace = dict(operation=operation, object=object_id, start=now(), live=self.provider is not None)
        decision = None
        protocol = "relay-stream" if self.progressive and getattr(self.provider, "streams_relay", False) else "json"
        email = policy.email_input(session, order["label"] if order else "客户会话", operation, scope["texts"])
        try:
            if not self.stage(session, operation, object_id, "analyzing", "正在查看这次的问题…"):
                return self.finish_turn(session, operation, object_id, scope, trace, suppress=True)
            current = scope["texts"][-1]
            checks = iter(service.read_results(order, current, intent=scope["intent"], material=scope["material"]))
            facts = []
            first = next(checks, None)
            if first:
                if not self.publish_fact(session, operation, object_id, first):
                    return self.finish_turn(session, operation, object_id, scope, trace, suppress=True)
                facts.append(first)
            trace["service_facts"] = facts
            if policy.clear_tracking(order, scope["texts"][-1]):
                analysis = None
                trace["read_only_fast_path"] = True
            elif self.provider:
                try:
                    received = policy.call_model(self.provider, email.email_id, "CHAT-ANALYSIS",
                                                 policy.analysis_messages(email), email.input_hash, self.phase, protocol=protocol)
                    trace["analysis_id"] = received["run_id"]
                    trace["analysis_raw"] = received["raw"]
                    analysis = policy.decode_analysis(received, email)
                    if received["metadata"]["state"] != "COMPLETED":
                        raise RuntimeError("Provider returned an unresolved analysis")
                except (OSError, RuntimeError) as exc:
                    if not self.progressive:
                        raise
                    trace["analysis_interrupted"] = trace.pop("analysis_id", None) or type(exc).__name__
                    analysis = policy.fallback_analysis(email, scoped=True)
                trace["analysis"] = analysis
            else:
                analysis = policy.fallback_analysis(email, scoped=self.progressive)
                trace["analysis"] = analysis
            if order and not re.search(policy.TRACKING, scope["texts"][-1], re.I) and not self.stage(
                    session, operation, object_id, "reading_record", "正在查看这笔订单的售后入口和材料…"):
                return self.finish_turn(session, operation, object_id, scope, trace, suppress=True)
            for fact in checks:
                if not self.publish_fact(session, operation, object_id, fact):
                    return self.finish_turn(session, operation, object_id, scope, trace, suppress=True)
                facts.append(fact)
            decision = policy.decide(order, scope, scope["texts"], analysis, facts=facts)
            trace["decision"] = decision
            if self.provider and not (self.progressive and trace.get("read_only_fast_path")):
                if not self.stage(session, operation, object_id, "generating", "正在整理答复…"):
                    return self.finish_turn(session, operation, object_id, scope, trace, suppress=True)
                messages = policy.reply_messages(email, order or {}, decision, analysis)
                received = policy.call_model(self.provider, email.email_id, "CHAT-REPLY", messages,
                                             email.input_hash, self.phase, protocol=protocol)
                trace["reply_id"] = received["run_id"]
                trace["reply_raw"] = received["raw"]
                if protocol == "relay-stream":
                    trace["reply_stream"] = {key: received["metadata"].get(key)
                                             for key in ("chunks", "first_delta_ms", "state", "response_id")}
                draft = parse_outcome(received["raw"], metadata=received["metadata"])["value"]
                reply = draft["reply"].strip() if draft else ""
                trace["output_issue"] = policy.screen(reply, decision)
                if received["metadata"]["state"] != "COMPLETED":
                    raise RuntimeError("Provider reply status unknown")
                if trace["output_issue"]:
                    reply = policy.customer_fallback(decision)
            else:
                reply = policy.customer_fallback(decision)
            trace["reply"] = reply
        except Exception as exc:
            LOGGER.info("Chat turn failed (%s)", type(exc).__name__)
            if self.progressive and decision and decision["route"] != "general":
                trace.update(output_issue="provider_interrupted", provider_error=type(exc).__name__,
                             reply=policy.customer_fallback(decision))
            else:
                trace.update(error=type(exc).__name__, reply=ERROR_COPY)
        self.finish_turn(session, operation, object_id, scope, trace)

    def finish_turn(self, session, operation, object_id, scope, trace, suppress=False):
        with self.connect(write=True) as db:
            state = self.state(db, session)
            if (state["pending"] or {}).get("operation") != operation:
                if self.progressive:
                    trace.update(end=now(), suppressed=True)
                    db.execute("INSERT OR IGNORE INTO chat_turns VALUES (?,?,?)", (session, operation, encode(trace)))
                return
            actual = state["scopes"][object_id]
            suppress = suppress or bool(actual["ticket"])
            trace.update(end=now(), suppressed=suppress)
            db.execute("INSERT INTO chat_turns VALUES (?,?,?)", (session, operation, encode(trace)))
            state["pending"] = None
            state["revision"] += 1
            if not suppress:
                actual["last_outcome"] = trace.get("error") or ("fallback" if trace.get("output_issue") else "completed")
                actual["last_operation"] = operation
                if "task_context" in trace:
                    actual["task_context"] = trace["task_context"]
                else:
                    actual.pop("task_context", None)
                if "service_result" in trace:
                    actual["service_result"] = trace["service_result"]
                actual["analysis"] = trace.get("analysis")
                actual["analysis_id"] = trace.get("analysis_id")
                if getattr(self, "build", None) == "relay-stage07a":
                    actual["analysis_message_count"] = len(scope["texts"])
                    actual["analysis_issue"] = trace.get("analysis_issue") or trace.get("error")
                result = trace.get("decision") or {}
                actual["route"] = result.get("route") if not trace.get("error") else None
                actual["intent"] = result.get("intent", scope["intent"])
                if result.get("declared_unavailable") and not actual["material"]:
                    actual["material"] = dict(id=None, status="unavailable")
                self.event(db, session, "message", author="assistant", object=object_id, text=trace["reply"],
                           source="recovery" if trace.get("error") or trace.get("output_issue") else
                           "sandbox_record" if self.progressive and trace.get("read_only_fast_path") else
                           "model" if self.provider is not None else "offline")
                if actual["route"] in ("bind", "evidence", "confirm", "human"):
                    self.event(db, session, "offer", object=object_id, route=actual["route"],
                               intent=actual["intent"], revision=state["revision"],
                               material_label=self.orders[object_id]["material"] if object_id else None)
            self.changed(db, session, state)

    def record(self, id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM chat_tickets WHERE id=?", (id,)).fetchone()
        if row is None:
            raise KeyError(id)
        return dict(row, record=json.loads(row["record"]))

    def list_tickets(self):
        with self.connect() as db:
            return [dict(id=row["id"], **json.loads(row["record"])["staff_summary"])
                    for row in db.execute("SELECT * FROM chat_tickets WHERE case_id IS NOT NULL ORDER BY created DESC")
                    if "staff_summary" in json.loads(row["record"])]

    def lock_for_case(self, case_id):
        with self.connect() as db:
            return db.execute("SELECT 1 FROM chat_tickets WHERE case_id=?", (case_id,)).fetchone() is not None

    def reconcile(self, id):
        """Resolve a durable local request and project the existing review state to chat."""
        with self.bridge_lock:
            row = self.record(id)
            ticket = row["record"]
            product_case = self.product.get(row["case_id"]) if row["case_id"] else None
            if product_case is None:
                product_case = self.product.create(policy.bridge_run(ticket), "customer chat local review",
                                                   origin="new_analysis")
            case_id = product_case["case_id"]
            if ticket["want_human"] and not any(e["action"] in ("request_handoff", "take_over") for e in product_case["events"]):
                product_case = self.product.act(case_id, "request_handoff", expected_revision=product_case["revision"],
                    actor="customer_chat", actor_type="demo_test", reason="客户会话已进入本地人工核查。",
                    operation_id="chat-request:" + id)
            if ticket.get("supplement_count") and not ticket["verification"] and product_case["state"] == "approved":
                product_case = self.product.act(case_id, "request_changes", expected_revision=product_case["revision"],
                    actor="customer_chat", actor_type="demo_test", reason="客户补充了信息，请按当前版本重新核查。",
                    operation_id=f"chat-supplement:{id}:{ticket['supplement_count']}")
            with self.connect(write=True) as db:
                state = self.state(db, row["session"])
                scope = state["scopes"][row["object"]]
                current = db.execute("SELECT record FROM chat_tickets WHERE id=?", (id,)).fetchone()
                ticket = json.loads(current["record"])
                status = "verified" if ticket["verification"] else (
                    "taken_over" if any(e["action"] == "take_over" for e in product_case["events"])
                    else "registered" if ticket["registered"] else "handoff")
                if product_case["receipt"]:
                    receipt = product_case["receipt"]
                    if receipt["receipt_id"] != ticket["receipt"]:
                        ticket["receipt"] = receipt["receipt_id"]
                        self.event(db, row["session"], "message", object=row["object"], author="staff",
                                   text=product_case["draft"]["body"], source="reviewed_local_reply",
                                   receipt=receipt["receipt_id"])
                        self.event(db, row["session"], "result", object=row["object"],
                                   text="已收到本地客服回复。", status="replied")
                    status = "replied"
                if scope["ticket"] == id and scope.get("status") != status:
                    scope["status"] = status
                    if status in CASE_COPY:
                        self.event(db, row["session"], "result", text=CASE_COPY[status], status=status, object=row["object"])
                self.save_staff_projection(db, id, case_id, ticket, status)
                self.changed(db, row["session"], state)

    def save_staff_projection(self, db, id, case_id, ticket, status):
        ticket["staff_summary"] = dict(label=ticket["label"], status=status, created=ticket["created"],
                                       preview=ticket["email"]["body"].splitlines()[-1][:100])
        db.execute("UPDATE chat_tickets SET case_id=?, record=? WHERE id=?", (case_id, encode(ticket), id))

    def staff_detail(self, id):
        row = self.record(id)
        record = row["record"]
        case = self.product.get(row["case_id"])
        if case is None:
            raise Conflict("工作台同步中，请刷新。")
        with self.connect() as db:
            scope = self.state(db, row["session"])["scopes"][row["object"]]
        count = record.get("supplement_count", 0)
        source_length = len(record["email"]["body"].splitlines())
        post_confirmation = scope["texts"][source_length:source_length + count]
        return dict(ticket=id, case_id=row["case_id"], status=record["staff_summary"]["status"], label=record["label"],
                    object=record["object"], original=record["email"]["body"], subsequent=post_confirmation,
                    intent=record["intent"], material=record["material"], analysis=record["analysis"],
                    verification=record["verification"], business=record.get("business"),
                    revision=case["revision"], version=case["current_version"],
                    workflow=case["state"], review=review_status(case),
                    quality=review_gate(case["quality"]), draft=staff_draft(case["draft"]), receipt=case["receipt"],
                    taken=any(e["action"] == "take_over" for e in case["events"]))

    def receipt_quality(self, inherited, run, data, reply, accepted):
        result = inherited(run, data, reply, accepted)
        ticket_id = run.metadata.get("chat_ticket")
        if not ticket_id or not reply or not accepted:
            return result
        try:
            row = self.record(ticket_id)
        except KeyError:
            return result
        ticket = row["record"]
        material = ticket.get("material")
        if not material or material["status"] != "received" or ticket["email"] != run.email.model_dump():
            return result
        try:
            self.staff_material(ticket_id)
        except KeyError:
            return result
        manifest = [dict(attachment_id=material["id"], input_hash=run.input_hash, status="received")]
        supported = {claim["quote"] for claim in assess(reply, dict(attachment_manifest=manifest), run.input_hash)["assessments"]
                     if claim["supported"] and material["id"] in claim["event_ids"]}
        exclusions = [finding for finding in result["findings"] if finding["code"] == "H04"
                      and finding["reason"] in RECEIPT_FINDINGS and finding["quote"] in supported]
        if not exclusions:
            return result
        remaining = [finding for finding in result["findings"] if finding not in exclusions]
        return dict(result, findings=remaining,
                    status="blocked" if any(finding["severity"] == "block" for finding in remaining) else "review_required",
                    verified_local_attachment=dict(attachment_id=material["id"], exclusions=exclusions))

    def staff_material(self, id):
        row = self.record(id)
        material = row["record"].get("material")
        if not material or material["status"] != "received":
            raise KeyError("material")
        with self.connect() as db:
            found = db.execute("SELECT bytes,media_type FROM chat_materials WHERE id=? AND session=? AND object=?",
                               (material["id"], row["session"], row["object"])).fetchone()
        if found is None:
            raise KeyError("material")
        return found["bytes"], found["media_type"]

    def staff_action(self, id, action, revision, operation, body, actor, checks=None):
        if action == "reserve_exchange":
            raise Conflict("本工作台没有启用换码预留。")
        with self.bridge_lock:
            row = self.record(id)
            ticket = row["record"]
            case = self.product.get(row["case_id"])
            if case is None:
                raise Conflict("case not yet synchronized")
            if action == "verify":
                self.verify(id, ticket, case, revision, operation, actor)
            else:
                if action in ("approve", "simulate_send"):
                    if not ticket["verification"]:
                        raise Conflict("local check not complete")
                    if case["draft"] and policy.unsupported_claim(case["draft"]["body"]):
                        raise Conflict("unsupported customer assertion")
                if action == "save_edit" and policy.unsupported_claim(body or ""):
                    raise ValueError("请删除缺少回执的执行承诺或业务断言。")
                self.product.act(case["case_id"], action, expected_revision=revision, actor=actor, actor_type="demo_test",
                                 reason="本地客服处理客户会话。", body=body, checks=checks,
                                 operation_id="chat-staff:" + id + ":" + operation)
            self.reconcile(id)
            return self.staff_detail(id)

    def verify(self, id, ticket, case, revision, operation, actor):
        if ticket["verification"]:
            if ticket["verification"]["operation"] != operation:
                raise Conflict("local check already recorded")
            return
        if case["revision"] != revision or not any(e["action"] == "take_over" for e in case["events"]):
            raise Conflict("take over the current case before checking")
        order = self.orders.get(ticket["object"])
        detail, facts = self.verification_summary(order, ticket)
        ticket["verification"] = dict(operation=operation, at=now(), actor=actor, text=detail,
                                      receipt_id=uuid4().hex, source="sandbox_order_and_material_record", facts=facts)
        with self.connect(write=True) as db:
            if self.retail is not None and ticket.get("business"):
                row = db.execute("SELECT session FROM chat_tickets WHERE id=?", (id,)).fetchone()
                ticket["business"] = self.retail.mark_under_review(
                    db, row["session"], ticket["business"]["request_id"], now())
            db.execute("UPDATE chat_tickets SET record=? WHERE id=?", (encode(ticket), id))

    def request_progress(self, session, request_id):
        if self.retail is None:
            raise KeyError(request_id)
        with self.connect() as db:
            return self.retail.request_for_session(db, session, request_id)

    def verification_summary(self, order, ticket):
        material = ticket["material"]
        facts = service.verification_results(order, ticket["intent"], material)
        if facts:
            detail = " ".join(fact["text"] for fact in facts)
            detail += " 这次已完成本地核查；后续办理仍由你确认。"
        elif material and material["status"] == "received":
            detail = "本地系统已收到这笔订单的照片。照片内容还需要业务人员核实，目前还不能确认换货资格或库存。"
        elif order and order["entry"] == "closed":
            detail = "这笔订单的常规售后入口已关闭。目前缺少凭证，暂时无法确认是否可以换货。"
        else:
            detail = "这一步只核对了本地记录，目前还不能确认换货资格或库存。"
        return detail, facts

    def restore(self):
        with self.connect(write=True) as db:
            for row in db.execute("SELECT * FROM chat_sessions").fetchall():
                state = json.loads(row["state"])
                pending = state["pending"]
                if pending:
                    state["pending"] = None
                    state["revision"] += 1
                    self.event(db, row["id"], "message", author="assistant", text=ERROR_COPY,
                               object=pending["object"], source="restart_recovery")
                    self.changed(db, row["id"], state)
            ids = [r["id"] for r in db.execute("SELECT id FROM chat_tickets")]
        for id in ids:
            try:
                self.reconcile(id)
            except (Conflict, KeyError, ValueError, sqlite3.Error) as exc:
                LOGGER.warning("Chat review restore pending (%s)", type(exc).__name__)
