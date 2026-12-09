"""Start the local Relay portfolio and its persistent customer service sandbox."""

import argparse
from pathlib import Path

from review import ROOT, create_review
from src.app.p7_m2_chat_api import create
from src.infrastructure.relay_store import RelayStore

def create_relay(folder, port=8792, *, provider=None, allowed=(), phase="relay_browser"):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    review = create_review(folder / "mail.sqlite3", port)
    return create(review, folder, ROOT / "web-client/dist", RelayStore(folder / "chat.sqlite3"),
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
