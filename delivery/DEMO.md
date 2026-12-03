# Demonstration guide: Summit & Pine

Growth OS ships with a deterministic synthetic enterprise, **Summit & Pine**, a fictional outdoor retailer with a direct-to-consumer store and a corporate outfitting (B2B) line. Every person, company, product, campaign, case and outcome is synthetic. The demo seed plays the role of the systems of record (CRM, CDP, commerce, order system, service desk, ad platforms). Every state you see is produced by the real pipeline: ingest → domain assessment → deterministic policy → approval → execution through the simulation adapter → audit → outcome measurement. No external credentials are needed and nothing leaves the simulation adapter.

## Launch

Recommended for recording: the full durable stack (PostgreSQL, Kafka, Temporal, workers, sandbox, console).

```bash
make setup
```

```bash
make dev
```

```bash
make demo-reset
```

Open http://localhost:3000, run `make token` and paste the token. In environments with only the Docker binaries installed, run `make docker-start` first. Behind an inspecting HTTPS proxy, build with `BUILD_CA_BUNDLE=/path/to/ca.pem make dev-proxy`.

Lightweight alternative (SQLite, inline execution): `make local` in one terminal and `npm run dev --prefix apps/growth-console` in another, then `uv run python scripts/demo_reset.py --target local` (auto-detection picks the Docker database whenever it is running).

## Reset before every take

`make demo-reset` (about 20 seconds on the durable stack):

1. deletes only the synthetic demo tenant's workflows, actions, receipts, assignments, outcomes, fixtures and simulated vendor receipts (database-owner credentials from your private `.env`);
2. keeps the hash-chained audit log, which is immutable by design, and appends a `simulation.reset` record;
3. reseeds the 14 named stories and a 240-customer cart-recovery experiment cohort through the API.

Customer references, names, products, cases, campaigns, decisions and the cohort are identical after every reset. The reset epoch only changes internal workflow IDs, so Temporal starts fresh workflows. Options: `--population 0` (stories only), `--reset-only`.

The **Run cross-domain demo** button on Overview seeds the same data without deleting anything; it is idempotent.

## The named stories

| Customer | Story | Decision you will see |
|---|---|---|
| Maya Chen | Service-aware abandoned-cart recovery (flagship) | Recovery journey + product recommendation execute; order placed |
| Daniel Okafor | Service recovery before promotion, then retention | Critical case → recovery task; cart promotion **suppressed**; resolution → retention journey; renewal |
| Priya Raman | Opted-out customer | Email journey suppressed, on-site recommendation allowed |
| Lucas Martin | Completed purchase | Recovery suppressed: already ordered |
| Sofia Rossi | Out-of-stock interest | No recommendation; low-fit lead protected from seller time |
| Elena Garcia (Granite Peak Engineering) | High-quality B2B lead | Priority A, routed to strategic account team + nurture; CRM conversion |
| Tom Becker (Bluefin Studio) | Unqualified lead | Nurture only, no seller task |
| Aisha Khan (Northline Logistics) | Product interest, strategic account | Tent recommended + seller task; order placed |
| Noah Williams / Chloe Dubois / Ben Carter | Audience build "Spring Prospecting" | 1 eligible (needs approval), 1 no ad consent, 1 open critical case |
| Grace Liu | Fulfillment delayed | Proactive service task; onboarding promotion waits |
| Omar Haddad | Fulfillment on time | Onboarding journey |
| Hannah Schmidt | Retention risk after a resolved issue | Retention risk flagged; retention journey |

**Agent channel stories (ADR-015)**, in Commerce → *Agent channel*:

| Story | Agent | Decision you will see |
|---|---|---|
| AG1 Maya Chen | Shopping assistant (ACP-style) asks for trail running shoes delivered before Saturday | Mandate verified; stock and delivery promise check out; quote and checkout execute with a receipt |
| AG2 Daniel Okafor | Personal shopper (UCP-style), after his case is resolved, buys the Ridgeline E-Mountain Bike | Mandate allows offers, so the approved offer RIDE5 applies within the 20% margin floor; checkout executes |
| AG3 Aisha Khan (Northline Logistics) | Procurement agent (A2A) asks for 40 Basecamp tents | $21,960 is above the $5,000 threshold: seller task for the account team; checkout waits for a person, then the gateway rechecks and executes |
| AG4 Priya Raman | An agent that cannot prove who it acts for | Refused with `AGENT_UNVERIFIED`; nothing executes |

`make demo-reset` recreates all four identically (fixed IDs per demo epoch).

## Suggested recording sequence

1. **Enterprise overview**: the proposition, *How Growth OS decides* (rules, AI reasoning, orchestration, people, all counted from the data), domain cards, lifecycle coverage, outcomes, scenario library.
2. **Marketing**: segments with consent and engagement, executed journeys by template, suppressions (consent, critical case, delayed fulfillment).
3. **Marketing · paid media** (same view, lower panels): Spring Prospecting audience eligibility (1 of 3); *Load reporting* → ROAS by campaign with the broad retargeting campaign flagged below target; *Draft allocation* (descriptive, no spend authority).
4. **Sales**: lead and account board: scores, Priority A/B/C, routing, seller tasks, conversion.
5. **Commerce**: the *Agent channel* (verified mandates, governed quotes, Daniel's approved offer, Northline waiting for approval, the refused agent), catalog eligibility (the out-of-stock jacket is never recommended), cart recovery funnel for the cohort, named carts.
6. **Service**: case queue: Daniel's critical case, promotions suppressed, recovery and retention.
7. **Cross-domain orchestration**: Scenario library → Daniel Okafor → *Journey*; then *Inspect* the abandoned cart: the decision flow stops at *Policy gateway: Suppressed: open critical case*, and all five agent assessments are visible. Compare with Maya Chen's cart, which runs to *Outcome: order placed*.
8. **Governance and approval**: Governance → *Review* Noah Williams → *Approve bound plan and recheck*; optionally pause and resume the tenant kill switch.
9. **Receipts and audit**: in the approved workflow, *Check delivery evidence* (honestly labelled simulated) and *Operator trace*; then Audit.
10. **Measurement**: cart recovery treatment versus control with a 95% interval, labelled *Insufficient sample* (control under 100 customers, 72-hour windows still open); attributed revenue is never presented as incremental.

Integrations (optional): the connector catalog by category, with maturity levels and prohibited operations.

## Disclosures for a public demonstration

- All data is synthetic, and Summit & Pine is fictional. Outcomes are generated by a seeded synthetic model, including a synthetic uplift in the cohort, so they are **not** evidence of real business impact.
- Actions execute only through the synthetic simulation adapter. No message is sent, no audience is activated, no spend, price or CRM pipeline is changed.
- Agent advice comes from the deterministic baseline unless a model provider is configured. The Overview names the advice source.
- Vendor connectors (Salesforce, Adobe, Shopify, Journey Optimizer, Google Ads, Meta, LinkedIn, Dynamics 365, Microsoft Foundry) are at most *sandbox integrated*: written to vendor APIs and contract-tested, not validated against real accounts.
- Measurement in the demo is deliberately not causal (insufficient sample, open windows).

## Troubleshooting

| Symptom | Fix |
|---|---|
| Console shows "This tenant has no regional workspace yet" | Run `make demo-reset` (or press the button) |
| `make demo-reset`: "API not reachable" | Start the stack (`make dev` or `make local`); the reset already ran, so rerun to seed |
| `RESET_ONLY_FOR_SYNTHETIC_DEMO_TENANT` | The tenant is configured with a non-demo brand; reset refuses by design |
| Approval button missing | Noah Williams was already approved in this take; reset |
| Workflows stay "planned" on the durable stack | Check `docker compose ps` and `docker compose logs --tail 100 enterprise-worker`; the Temporal UI is at http://localhost:8233 |
| Docker not running in a cloud container | `make docker-start` |
| Port 3000/8000 already in use (e.g. running browser tests) | `docker compose stop console api`, then `docker compose start api console` afterwards |
| Invalid token | Tokens last 2 hours; run `make token` again |
