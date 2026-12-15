"""Capped DeepSeek pilot transport with an independent, replay-safe SQLite ledger."""

from contextlib import closing, contextmanager
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from time import perf_counter
from uuid import uuid4

from dotenv import dotenv_values
import httpx
from langchain_openai import ChatOpenAI

MODEL = "deepseek-flash"
ENDPOINT = "https://api.deepseek.com"
REQUEST_CAP = 240
INPUT_BOUND = 14000
OUTPUT_CAP = 1000
# Yuan per million tokens, equivalent to microyuan per token.
PEAK_MISS, PEAK_HIT, PEAK_OUT = 2, Decimal("0.04"), 8
MAX_RESERVE = INPUT_BOUND * PEAK_MISS + OUTPUT_CAP * PEAK_OUT


def packed(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class BudgetStopped(PermissionError):
    pass


class RelayLedger:
    def __init__(self, path, env_path, *, request_cap=None):
        if request_cap is not None and (type(request_cap) is not int or not 1 <= request_cap <= REQUEST_CAP):
            raise ValueError(f"Request cap must be between 1 and {REQUEST_CAP}")
        config = dotenv_values(env_path, interpolate=False) if env_path else {}
        self.key = config.get("LLM_API_KEY")
        if not self.key or str(config.get("LLM_ENABLE_API")).lower() not in ("true", "1", "yes"):
            raise BudgetStopped("The pilot requires an enabled local DeepSeek key")
        for name in ("LANGSMITH_TRACING","LANGCHAIN_TRACING","LANGCHAIN_TRACING_V2"):
            os.environ[name] = "false"
        self.path = Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.db(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS relay_requests (
                identity TEXT PRIMARY KEY, wire_hash TEXT NOT NULL, stage TEXT NOT NULL, phase TEXT NOT NULL,
                request_id TEXT NOT NULL UNIQUE, state TEXT NOT NULL, reserved INTEGER NOT NULL,
                result_json TEXT, settled INTEGER, error TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            db.execute("""CREATE TABLE IF NOT EXISTS relay_control (
                name TEXT PRIMARY KEY, value TEXT NOT NULL)""")
            saved_cap = db.execute("SELECT value FROM relay_control WHERE name='request_cap'").fetchone()
            requested_cap = REQUEST_CAP if request_cap is None else request_cap
            if saved_cap:
                self.request_cap = int(saved_cap["value"])
                if request_cap is not None and self.request_cap != request_cap:
                    raise BudgetStopped("The request cap is already fixed for this ledger")
            elif db.execute("SELECT 1 FROM relay_requests LIMIT 1").fetchone():
                self.request_cap = REQUEST_CAP
                if requested_cap != self.request_cap:
                    raise BudgetStopped("Use a new ledger for an independent budget")
            else:
                self.request_cap = requested_cap
                db.execute("INSERT INTO relay_control VALUES ('request_cap', ?)", (str(self.request_cap),))
        self.fee_cap = (self.request_cap - 1) * MAX_RESERVE
        self.transport = httpx.Client(timeout=38, trust_env=False, follow_redirects=False,
                                      transport=httpx.HTTPTransport(retries=0, trust_env=False))
        self.chat = ChatOpenAI(model=MODEL, api_key=self.key, base_url=ENDPOINT, temperature=0,
                              max_tokens=OUTPUT_CAP, max_retries=0, timeout=38, stream_usage=True,
                              http_client=self.transport, http_socket_options=(), extra_body={"thinking": {"type": "disabled"}})

    @contextmanager
    def db(self, *, write=False):
        with closing(sqlite3.connect(self.path, timeout=15)) as db:
            db.row_factory=sqlite3.Row
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db

    def begin(self, identity, payload, stage, phase, reserve):
        wire_hash=sha256(packed(payload).encode()).hexdigest()
        with self.db(write=True) as db:
            row=db.execute("SELECT * FROM relay_requests WHERE identity=?", (identity,)).fetchone()
            if row:
                if row["wire_hash"] != wire_hash:
                    raise BudgetStopped("Pilot request identity has a different payload")
                if row["result_json"] and row["state"] == "completed":
                    return row["request_id"], json.loads(row["result_json"])
                raise BudgetStopped("Previously reserved request is unresolved or failed; no retry")
            if db.execute("SELECT 1 FROM relay_control WHERE name='sealed'").fetchone():
                raise BudgetStopped("This pilot ledger is sealed")
            used,spend=db.execute("""SELECT count(*),coalesce(sum(coalesce(settled,reserved)),0)
                                      FROM relay_requests""").fetchone()
            if used >= self.request_cap or spend + reserve > self.fee_cap:
                raise BudgetStopped("Pilot request or fee cap reached")
            if reserve:
                balance=db.execute("SELECT result_json FROM relay_requests WHERE identity='balance' AND state='completed'").fetchone()
                if not balance:
                    raise BudgetStopped("Balance must be confirmed before inference")
                info=json.loads(balance["result_json"])
                if not info["available"] or spend + reserve > int(Decimal(info["balance_cny"]) * 1000000):
                    raise BudgetStopped("Available balance is too low for the reserved maximum")
            request_id=uuid4().hex
            db.execute("""INSERT INTO relay_requests(identity,wire_hash,stage,phase,request_id,state,reserved)
                          VALUES (?,?,?,?,?,'unknown',?)""", (identity,wire_hash,stage,phase,request_id,reserve))
            return request_id,None

    def finish(self, request_id, result, settled):
        with self.db(write=True) as db:
            db.execute("UPDATE relay_requests SET state='completed',result_json=?,settled=? WHERE request_id=?",
                       (packed(result),settled,request_id))

    def fail(self, request_id, error):
        with self.db(write=True) as db:
            db.execute("UPDATE relay_requests SET error=? WHERE request_id=?",
                       (type(error).__name__,request_id))

    def balance(self):
        rid,cached=self.begin("balance",{"endpoint":ENDPOINT+"/user/balance"},"balance","preflight",0)
        if cached is not None:
            return cached
        try:
            response=self.transport.get(ENDPOINT+"/user/balance",headers={"Authorization":"Bearer "+self.key})
            response.raise_for_status()
            payload=response.json()
            cny=next((x["total_balance"] for x in payload["balance_infos"] if x["currency"]=="CNY"),"0")
            info=dict(available=payload.get("is_available") is True,balance_cny=cny,model=MODEL,request_id=rid)
            self.finish(rid,info,0)
            return info
        except Exception as error:
            self.fail(rid,error)
            raise

    def invoke(self, identity, stage, messages, *, phase, tool=None):
        binding={"tool":tool,"messages":messages,"model":MODEL,"output_cap":OUTPUT_CAP}
        reserve=self.reserve(binding)
        rid,cached=self.begin(identity,binding,stage,phase,reserve)
        if cached is not None:
            return cached
        start=perf_counter()
        try:
            usage={}
            provider_id=None
            actual_model=MODEL
            parts=[]
            first_ms=None
            tool_args=None
            native_tool_message=None
            if tool:
                result=self.chat.bind_tools([tool],tool_choice=tool["function"]["name"]).invoke(messages)
                if getattr(self, "preserve_tool_message", False):
                    native_tool_message = result.model_dump(mode="json")
                if len(result.tool_calls) == 1 and result.tool_calls[0]["name"] == tool["function"]["name"]:
                    tool_args=result.tool_calls[0]["args"]
                elif native_tool_message is None:
                    raise ValueError("Unrecognized analysis tool")
                usage=result.usage_metadata or {}
                provider_id=result.response_metadata.get("id") or result.id
                actual_model=result.response_metadata.get("model_name") or MODEL
            else:
                for chunk in self.chat.stream(messages):
                    if isinstance(chunk.content,str) and chunk.content:
                        if first_ms is None:
                            first_ms=round(1000*(perf_counter()-start),1)
                        parts.append(chunk.content)
                    if chunk.usage_metadata:
                        usage=chunk.usage_metadata
                    provider_id=chunk.response_metadata.get("id") or provider_id or chunk.id
                    actual_model=chunk.response_metadata.get("model_name") or actual_model
            result=dict(request_id=rid,provider_id=provider_id,model=actual_model,raw="".join(parts),
                        tool_args=tool_args,body_deltas=len(parts),first_delta_ms=first_ms,
                        elapsed_ms=round(1000*(perf_counter()-start),1),usage=usage)
            if native_tool_message is not None:
                result["native_tool_message"] = native_tool_message
            cost=None
            if "input_tokens" in usage and "output_tokens" in usage:
                inputs=usage["input_tokens"]
                hits=usage.get("input_token_details",{}).get("cache_read",0)
                cost=int((max(0,inputs-hits)*PEAK_MISS+hits*PEAK_HIT+usage["output_tokens"]*PEAK_OUT).quantize(
                         Decimal("1"),rounding="ROUND_CEILING"))
            self.finish(rid,result,cost)
            return result
        except Exception as error:
            self.fail(rid,error)
            raise

    def reserve(self, binding):
        bound = len(packed(binding).encode()) + 1000
        if bound > INPUT_BOUND:
            raise BudgetStopped("Pilot input exceeds its conservative token bound")
        return bound * PEAK_MISS + OUTPUT_CAP * PEAK_OUT

    def report(self):
        with self.db() as db:
            rows=db.execute("""SELECT phase,stage,state,count(*) AS requests,
                 coalesce(sum(settled),0) AS measured,coalesce(sum(coalesce(settled,reserved)),0) AS accounted
                 FROM relay_requests GROUP BY phase,stage,state ORDER BY phase,stage,state""").fetchall()
            sealed=db.execute("SELECT 1 FROM relay_control WHERE name='sealed'").fetchone() is not None
        return dict(request_cap=self.request_cap,requests=sum(r["requests"] for r in rows),
                    peak_settled_cny=sum(r["measured"] for r in rows)/1000000,
                    peak_accounted_cny=sum(r["accounted"] for r in rows)/1000000,
                    fee_cap_cny=self.fee_cap/1000000,rows=[dict(r) for r in rows],sealed=sealed)

    def seal(self):
        with self.db(write=True) as db:
            db.execute("INSERT OR IGNORE INTO relay_control VALUES ('sealed',CURRENT_TIMESTAMP)")
        return self.report()
