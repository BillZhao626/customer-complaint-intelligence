"""Start the local Relay portfolio and its persistent customer service sandbox."""

import argparse
from pathlib import Path

from review import ROOT, create_review
from src.app.p7_m2_chat_api import create
from src.infrastructure.relay_store import RelayStore
from src.application.relay_pilot import RelayPilotChat, RelayPilotMail, quality_with_verified_dates

def create_relay(folder, port=8792, *, provider=None, eligible=(), phase="relay_browser", sandbox_mail=False,
                 return_demo=False, chat_cls=RelayPilotChat, mail_cls=RelayPilotMail):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    retail = RelayStore(folder / "chat.sqlite3")
    if return_demo:
        retail.install_return_demo()
    for case in eligible:
        if case["order_id"] not in retail:
            raise ValueError(f"{case['id']} has no bound demo order")
    mail_driver = mail_cls(provider, retail, eligible, phase, sandbox_intake=sandbox_mail) if provider else None
    review = create_review(folder / "mail.sqlite3", port,live_driver=mail_driver)
    inspector=review.state.store.quality_inspector
    review.state.store.quality_inspector = lambda run,data,reply,accepted: quality_with_verified_dates(
        inspector,run,data,reply,accepted)
    allowed = {text for row in eligible if row["channel"]=="chat" for text in row["turns"]}
    return create(review, folder, ROOT / "web-client/dist", retail,
                  provider=provider if allowed else None, allowed=allowed, phase=phase, port=port, chat_cls=chat_cls)


def main():
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8792)
    parser.add_argument("--state", type=Path, default=ROOT / ".local/p4/relay-portfolio")
    parser.add_argument("--casebook", type=Path)
    parser.add_argument("--phase", choices=("development","confirmation","reserve","browser"),default="browser")
    parser.add_argument("--ledger", type=Path)
    parser.add_argument("--request-cap", type=int, help="Fix the request cap when creating a new live ledger")
    parser.add_argument("--sandbox-mail", action="store_true",
                        help="Allow staff-attested simulated mail for the local demo customer")
    parser.add_argument("--return-demo", action="store_true", help="Install independent simulated return records")
    parser.add_argument("--live-env", type=Path)
    options = parser.parse_args()
    eligible, provider = [], None
    if any((options.live_env, options.casebook, options.ledger, options.sandbox_mail,
            options.request_cap is not None)):
        if not (options.live_env and options.ledger and (options.casebook or options.sandbox_mail)):
            parser.error("--live-env and --ledger require --casebook or --sandbox-mail")
        from src.application.relay_corpus import load_casebook
        from src.infrastructure.relay_ledger import RelayLedger
        if options.casebook:
            casebook, _ = load_casebook(options.casebook)
            eligible = [row for row in casebook["cases"] if row["rights"]["provider"] is True
                        and (options.phase == "browser" or row["split"] == options.phase)]
        provider = RelayLedger(options.ledger, options.live_env, request_cap=options.request_cap)
        provider.balance()
    app = create_relay(options.state, options.port, provider=provider, eligible=eligible,
                       phase=options.phase, sandbox_mail=options.sandbox_mail, return_demo=options.return_demo)
    uvicorn.run(app,host="127.0.0.1",port=options.port)


if __name__ == "__main__":
    main()
