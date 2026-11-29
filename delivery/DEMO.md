# Local demo guide

Everything in the demo is synthetic. The demo plays the role of the systems of record (it writes synthetic customer context and synthetic outcomes) and sends canonical signals. Every state you see is produced by the real ingest → domain assessment → policy → approval → execution path. Actions go only to the simulation adapter.

## Start

```bash
make setup
make dev        # full durable stack (Docker); or `make local` + `npm run dev --prefix apps/growth-console`
make token
```

Open http://localhost:3000, paste the token, and select **Run cross-domain demo** on Overview. Re-running is safe: stable aggregate and outcome IDs mean the second run is absorbed as duplicates (see "duplicates absorbed").

## The nine stories

| Story | Customer | Signals | What to look for |
|---|---|---|---|
| A. Service-aware cart recovery | cust-enterprise-000 | cart_abandoned, then a synthetic order | Marketing recovery journey and Commerce recommendation execute; order closes the observation and appears in Measurement as attributed revenue |
| B. Lead to sales conversion | cust-enterprise-001 | lead_submitted (strategic), then lead conversion | Sales task routed to the strategic account team (Priority A) plus nurture journey |
| C. Audience opportunity | cust-enterprise-002 | audience_requested | Waits for human approval; no spend authority. Approve it in Governance or Workflows |
| D. Product interest to purchase | cust-enterprise-003 | product_interest (strategic) | Commerce recommendation and Sales task |
| E. Service recovery to retention | cust-enterprise-004 | service_risk (critical) → cart_abandoned → case_resolved, then renewal | Recovery task; the cart promotion for the same customer is suppressed by the open critical case; after the service system confirms resolution, the retention journey executes |
| F. Opted-out customer | cust-enterprise-005 | cart_abandoned | Marketing suppressed (no email consent); Commerce recommendation still eligible |
| G. Completed order | cust-enterprise-006 | order first, then cart_abandoned | Recovery suppressed: the customer already ordered |
| H. Out-of-stock interest | cust-enterprise-007 | product_interest | Commerce: no eligible product; Sales: lead unqualified |
| I. Unqualified lead | cust-enterprise-008 | lead_submitted | Seller time protected; Marketing nurtures |

## Suggested walkthrough

1. **Overview**: metrics, domain cards and recent decisions with plain-language headlines.
2. **Inspect** "Abandoned cart · cust-enterprise-004": the headline explains the suppression; Service's assessment shows "Critical service case open"; each domain lists its findings.
3. **Customer journey** (from the detail panel): the whole story E timeline including the retention outcome.
4. **Governance**: approve story C (the approver must differ from the requester), pause and resume the tenant kill switch.
5. **Measurement**: evidence labels. The demo tenant has no holdout, so every experiment is "not randomized" and no incremental figure is shown. That is intentional.
6. **Sales / Advertising workspaces**: lead routing evidence; descriptive budget draft with no execution path.
7. **Audit**: hash-chained records including the approval decision.

## Fault drills (API)

Verified with the inline developer runner (`make local`), where regional actions use the synthetic adapter directly. Use the v1 vendor-fault endpoint (`PUT /v1/simulation/vendor-fault` with `unavailable`, `timeout_after_accept` or `unknown_status`) then send a new `service_risk` signal for `cust-enterprise-004` (a new `aggregateId`) and open that workflow: it reaches "Needs operator review" with an explanation, and **Reconcile and replay** completes it without a duplicate receipt.
