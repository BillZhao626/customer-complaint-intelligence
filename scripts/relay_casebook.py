"""Replay frozen casebook turns through the normal loopback customer API."""

import argparse
import json
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import httpx

from src.application.relay_corpus import SPLITS, load_casebook


def send(client, revision, action, **fields):
    response = client.post("/api/customer/operations", json={
        "operation": uuid4().hex, "revision": revision, "action": action, **fields,
    })
    response.raise_for_status()
    return response.json()


def snapshot(client):
    response = client.get("/api/customer/session")
    response.raise_for_status()
    return response.json()


def run_case(origin, row):
    with httpx.Client(base_url=origin, headers={"Origin": origin}, trust_env=False, timeout=15) as client:
        response = client.post("/api/customer/session?new=true")
        response.raise_for_status()
        initial = response.json()
        if row["order_id"] not in {order["id"] for order in initial["state"]["orders"]}:
            raise ValueError(f"{row['id']} has no visible bound order")
        send(client, initial["state"]["revision"], "bind", object=row["order_id"])
        turns = []
        for message in row["turns"]:
            before = snapshot(client)
            receipt = send(client, before["state"]["revision"], "message", text=message)
            deadline = monotonic() + 105
            while monotonic() < deadline:
                current = snapshot(client)
                events = [event for event in current["events"] if event["seq"] > before["cursor"]]
                replies = [event for event in events if event.get("author") == "assistant"]
                if replies and not current["state"]["busy"]:
                    assert all(event.get("object") == row["order_id"] for event in replies), row["id"]
                    assert not any(event["kind"] == "business_request" for event in events), row["id"]
                    turns.append(dict(text=message, reply=replies[-1], events=events,
                                      route=current["state"]["route"], intent=current["state"]["intent"],
                                      operation=receipt["operation"]))
                    break
                sleep(0.12)
            else:
                raise TimeoutError(row["id"])
        return dict(id=row["id"], channel=row["channel"], subject=row["subject"], order_id=row["order_id"],
                    session=initial["session"], turns=turns)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("casebook", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--port", type=int, default=8792)
    parser.add_argument("--split", choices=sorted(SPLITS), default="development")
    options = parser.parse_args()
    data, fingerprint = load_casebook(options.casebook)
    origin = f"http://127.0.0.1:{options.port}"
    rows = [row for row in data["cases"] if row["split"] == options.split]
    options.out.parent.mkdir(parents=True,exist_ok=True)
    with options.out.open("x", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(dict(casebook_sha256=fingerprint, split=options.split, origin=origin))+"\n")
        for row in rows:
            try:
                result = run_case(origin,row)
                print(result["id"], len(result["turns"]), flush=True)
            except (httpx.HTTPError, TimeoutError, AssertionError, ValueError) as error:
                result=dict(id=row["id"], error=type(error).__name__)
                print(row["id"], result["error"], flush=True)
            out.write(json.dumps(result,ensure_ascii=False)+"\n")
            out.flush()


if __name__ == "__main__":
    main()
