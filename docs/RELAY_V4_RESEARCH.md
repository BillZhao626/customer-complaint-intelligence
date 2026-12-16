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

## Scope of the current research update

The opt-in mail and chat paths bind each requested read to an order line and a source span. A duration comparison requires separate return and exchange records with the same order, line, policy and effective date. The direct reply path checks the amounts against the authorized store before rendering a response. A customer's preferred physical characteristics cannot establish a purchased measurement. An order answer uses the recorded variant and a matching unit.

The staff summary uses verifiable words from the conversation and the subject. An unsupported span causes a review notice. The current store and a corrected location remain distinct. An earlier incident can provide evidence for a corrected location without becoming a new incident. The summary cannot approve a draft or authorize a transaction.

Run the additional offline controls with `python -B -m unittest tests.test_relay_v4_scoped_facts tests.test_relay_v4_staff`. These use small constructed examples. This source update does not include the evaluation corpus, private model conversations, service data or a release decision.

## Source and action boundaries

An action control needs supporting text in the current request. A separate question about evidence can still be answered. Dropping an action also removes the associated instructions. The check for a pair of policy periods uses the shared question even when an individual excerpt mentions only one operation.

The new source information in a research trace distinguishes the product listing from unread physical labels and instruction sheets. The response check rejects unsupported attributions it can identify. This check is language dependent and can miss indirect claims. The optional document and event fields require no change to the SQLite schema. The material hint fallback links only the exact verified field visible in the response. This provides a trace of delivery without implying acceptance or resolution.

Run the constructed offline examples with `python -B -m unittest tests.test_relay_v4_sources tests.test_relay_v4_request_scope tests.test_relay_v4_review_proof`. These research changes do not alter the default service, approval requirements or release status.

## Compatibility

Do not connect this branch to a production mailbox, payment service or fulfillment system. Use a fresh local store. To leave this experiment, stop its process and use the stable checkout with its own untouched data. Do not import experimental case history into the stable store. The release version and migration policy remain subject to a separate review.
