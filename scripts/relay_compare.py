"""Capture normal-product model replies and an equal-facts direct baseline."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

import httpx

from scripts.relay_casebook import run_case
from src.application.relay_corpus import SPLITS, load_casebook
from src.application.relay_intelligence import compose, stop_reason
from src.infrastructure.relay_ledger import RelayLedger


def mail_case(origin, folder, row):
    with httpx.Client(base_url=origin,headers={"Origin":origin},trust_env=False,timeout=120) as client:
        keys=json.loads((folder/"staff-access.json").read_text(encoding="utf-8"))
        client.post("/api/chat-access",json={"role":"staff","code":keys["staff"]}).raise_for_status()
        session=client.get("/api/session").raise_for_status().json()
        operation=uuid4().hex
        response=client.post("/api/p5b5r2/live",headers={"x-p5-token":session["token"]},json={
            "subject":row["subject"],"body":"\n".join(row["turns"]),"operation_id":operation,"synthetic_confirmed":True,
        })
        detail=response.raise_for_status().json()
        trace=detail["run_trace"]["metadata"]["relay_pilot"]
        body=detail["draft"]["body"]
        assert body==trace["reply"], "saved mail differs from the served output"
        return dict(case_id=detail["case_id"],body=body,state=detail["state"],trace=trace,
                    quality=detail["quality"]["status"], findings=detail["quality"]["findings"])


def chat_trace(db_path, session, operation):
    with closing(sqlite3.connect(db_path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        row=db.execute("SELECT trace FROM chat_turns WHERE session=? AND operation=?",(session,operation)).fetchone()
    return json.loads(row[0]) if row else {}


def case_pair(row, origin, folder, ledger):
    check=dict(id=row["id"],subject=row["subject"],channel=row["channel"],order_id=row["order_id"],
               family=row["family"],reference=row["reference"],turns=[])
    if row["channel"]=="email":
        result=mail_case(origin, folder, row)
        data=[dict(customer="\n".join(row["turns"]),reply=result["body"],source="mail_saved_draft",
                   trace=result["trace"],saved_case=result["case_id"],draft_state=result["state"],
                   review_gate=result["quality"], gate_findings=result["findings"])]
    else:
        result=run_case(origin,row)
        data=[dict(customer=item["text"],reply=item["reply"]["text"],source=item["reply"].get("source"),
                   trace=chat_trace(folder/"chat.sqlite3",result["session"],item["operation"]),
                   events=item["events"], route=item["route"], intent=item["intent"]) for item in result["turns"]]
    if any(fact.get("order_id") != row["order_id"]
           for item in data for fact in item["trace"].get("service_facts", [])):
        raise AssertionError("Candidate tool result left the bound order")
    if ledger is None:
        check["turns"] = data
        return check
    history=[]
    for index,item in enumerate(data,1):
        history.append(item["customer"])
        trace=item["trace"]
        facts=trace.get("service_facts",[])
        serial=f"paired:{row['split']}:{row['id']}:{index}"
        route=trace.get("decision",{"route":"general"})
        try:
            reference=compose(ledger,serial,history,facts,row["split"],route=route,
                              locale=trace.get("locale",row["locale"]),channel=row["channel"],
                              direct=True,plan=trace.get("plan"),
                              subject=row["subject"] if row["channel"]=="email" else None)
            reference["guard"]=stop_reason(reference["raw"],history,facts,route=route,channel=row["channel"])
        except Exception as error:
            reference=dict(error=type(error).__name__)
        check["turns"].append(dict(item,equal_facts_direct=reference))
    return check


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("casebook",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--split",choices=sorted(SPLITS),required=True)
    p.add_argument("--state",type=Path,required=True)
    p.add_argument("--ledger",type=Path,required=True)
    p.add_argument("--env",type=Path,required=True)
    p.add_argument("--port",type=int,required=True)
    p.add_argument("--only",nargs="*")
    p.add_argument("--omit",nargs="*",default=[])
    p.add_argument("--no-direct", action="store_true", help="Capture only saved product responses")
    o=p.parse_args()
    data,fingerprint=load_casebook(o.casebook)
    rows=[r for r in data["cases"] if r["split"]==o.split and r["rights"]["provider"] is True
          and (not o.only or r["id"] in o.only) and r["id"] not in o.omit]
    origin=f"http://127.0.0.1:{o.port}"
    provider=None if o.no_direct else RelayLedger(o.ledger,o.env)
    o.output.parent.mkdir(parents=True,exist_ok=True)
    with o.output.open("x",encoding="utf-8",newline="\n") as out, ThreadPoolExecutor(max_workers=2) as workers:
        out.write(json.dumps(dict(casebook_sha256=fingerprint,split=o.split,case_ids=[x["id"] for x in rows],
                                 design="candidate normal product first; equal facts, permissions, history and model for direct arm"))+"\n")
        jobs=[workers.submit(case_pair,row,origin,o.state,provider) for row in rows]
        for row,job in zip(rows,jobs):
            try:
                result=job.result()
            except Exception as error:
                result=dict(id=row["id"],error=type(error).__name__,detail=str(error)[:260])
            out.write(json.dumps(result,ensure_ascii=False)+"\n")
            out.flush()
            print(row["id"],result.get("error","captured"),len(result.get("turns",[])),flush=True)


if __name__=="__main__":
    main()
