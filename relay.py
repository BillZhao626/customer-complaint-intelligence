"""Start the local Relay portfolio and its persistent customer service sandbox."""

import argparse
from pathlib import Path

from review import ROOT, create_review
from src.app.p7_m2_chat_api import create

DEMO_ORDERS = {
    "BAG-1027": dict(label="轻便帆布包", entry="open",
                     delivery="包裹已到西门自提点，尚未签收。", preferred=None, material=None),
    "TOP-1158": dict(
        label="圆领上衣", entry="open", delivery="订单已收货。", preferred=None,
        material="可看到衣服和尺码/测量位置的照片",
        service=dict(source="Relay 沙盒订单快照", as_of="2026-12-08", eligibility="eligible",
                     inventory={"L": "unavailable", "XXL": "available"})),
    "KNIT-2064": dict(
        label="针织衫", entry="closed", delivery="订单已收货。", preferred=None,
        material="可看到袖口情况的照片",
        service=dict(source="Relay 沙盒订单快照", as_of="2026-12-08", eligibility="pending",
                     inventory={})),
}


def create_relay(folder, port=8792, *, provider=None, allowed=(), phase="relay_browser"):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    review = create_review(folder / "mail.sqlite3", port)
    return create(review, folder, ROOT / "web-client/dist", DEMO_ORDERS,
                  provider=provider, allowed=allowed, phase=phase, port=port)


def main():
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8792)
    parser.add_argument("--state", type=Path, default=ROOT / ".local/p4/relay-portfolio")
    options = parser.parse_args()
    uvicorn.run(create_relay(options.state, options.port), host="127.0.0.1", port=options.port)


if __name__ == "__main__":
    main()
