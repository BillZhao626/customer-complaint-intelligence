# Relay V4 research branch

This branch is for source review and isolated, synthetic testing. The stable mail path and the original three workspaces keep their existing defaults. The P7 full-release decision remains on hold. No tag, production upgrade, or independent quality claim accompanies this branch.

## How the opt-in path works

The factory `src.application.relay_v4.product` accepts an isolated store directory, an injected provider, a list of eligible synthetic cases, a phase, an arm and a local port. Arm A selects `BoundChat` and `BoundMail`. Arm B selects `UnifiedChat` and `UnifiedMail`. Use a separate directory for each arm. Keep the application on loopback. The research runner, evaluation references, provider outputs, credentials and runtime databases are excluded.

* A recorded source span identifies the speaker, turn and revision. The analysis retains distinct customer requests and tracks a correction against its prior request.
* Each query binds an order, purchased line, option and requested field before selecting evidence. A catalog measurement is independent of permission to exchange. A unit-price comparison cannot establish a debit.
* A narrowly scoped price comparison or pair of review periods can be rendered directly from verified fields. Mixed requests retain per-request evidence and answer links. All drafts still pass delivery checks. An email requires staff review.
* A request to see an option cannot create a reservation. The existing confirmation transaction remains responsible for the receipt and inventory. Feedback records are separate from action receipts.
* The staff and management views can inspect source text and linked results. A linked response documents what was displayed or drafted. Resolution still depends on the case history.

## Offline checks

Use the repository's locked dependencies and the setup instructions in the root README. In the checkout root run

```sh
python -B -m unittest tests.test_relay_v4_contract tests.test_relay_v4_fit tests.test_relay_v4_exchange_scope
python -B tests/run_offline.py
python -B verify_review.py
```

In `web-client` run `npm ci`, `npm test` and `npm run build`. These tests need no model key. They check program behavior on constructed fixtures. They cannot establish model quality across new families, human preference or deployment readiness.

## Compatibility

Do not connect this branch to a production mailbox, payment service or fulfillment system. Use a fresh local store. To leave this experiment, stop its process and use the stable checkout with its own untouched data. Do not import experimental case history into the stable store. The release version and migration policy remain subject to a separate review.
