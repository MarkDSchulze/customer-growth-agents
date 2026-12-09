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

With `--mature-cohort`, it also seeds a larger, backdated synthetic holdout (600 customers per arm, closed 72-hour windows) so the Value view can demonstrate cost per incremental conversion. It is synthetic and labelled as such on every surface.

Customer references, names, products, cases, campaigns, decisions and the cohort are identical after every reset. The reset epoch only changes internal workflow IDs, so Temporal starts fresh workflows. Options: `--population 0` (stories only), `--reset-only`, `--mature-cohort`.

The **Run cross-domain demo** button on Overview seeds the same data without deleting anything; it is idempotent.

## The named stories

| Customer | Story | Decision you will see |
|---|---|---|
| Maya Chen | Service-aware abandoned-cart recovery (flagship) | Recovery journey + product recommendation execute; order placed |
| Daniel Okafor | Service recovery before promotion, then retention | Critical case → recovery task; cart promotion **suppressed**; resolution → retention journey; renewal |
| Priya Raman | Opted-out customer asks for a person | Email journey suppressed, on-site recommendation allowed; her request creates a Service handoff task and pauses automated contact for 72 hours |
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

## 2-minute script

Before the take: `make demo-reset` (add `--mature-cohort` so the Value view can show an incremental estimate; that cohort is synthetic and labelled so everywhere), connect with `make token`, start on **Overview**. Each beat names what to click and the line to say.

| Time | Beat | Click path | Say |
|---|---|---|---|
| 0:00 | **Signal** | Overview → *Scenario library* → Maya Chen → **Inspect** | "Maya left a cart. That signal goes to four agents at once: Marketing, Sales, Commerce and Service." |
| 0:12 | **Context** | Workflow detail → *Context used* | "Each agent sees only the data it's granted. Every field shows its source, its age, the consent basis and a definition. If a source is stale, the decision fails closed." |
| 0:27 | **Decision** | *Domain assessments* → *Recommendations and decisions* | "Service finds no open case; Commerce confirms stock and price. Marketing recommends a recovery journey, and AI adapts the approved message inside marked slots, with an AI disclosure that can't be edited." |
| 0:42 | **Policy** | Overview → Daniel Okafor → **Inspect** the abandoned cart | "Daniel has a critical service case, so the same promotion is suppressed at the policy gateway, with the reason. Rules decide, AI recommends." |
| 0:55 | **Approval** | Governance → *Human approvals* → Noah Williams → **Review** → **Approve bound plan and recheck** | "Audiences need a person. The approval binds to the exact plan, and the gateway rechecks everything again before it runs." |
| 1:07 | **Execution** | Same workflow → receipt and *Operator trace*, then **Agents** | "It executes through the simulation adapter with a receipt and an audit trail. Every agent has an owner, a scope, a limit and a kill switch, and its recent actions are listed here." |
| 1:22 | **Outcome** | Back to Maya's workflow → *Outcome: order placed*; Customers → Priya Raman → *Data used* | "Maya ordered. Priya asked for a person, so a Service task was created and automated contact paused. She can see in plain language what was used about her." |
| 1:37 | **Incremental value** | **Value** → *Incremental value* | "Did it work? Only a randomized holdout can say. Here's the lift with its interval, next to complaints and opt-outs, so efficiency never hides harm." |
| 1:50 | **Cost per outcome** | Value → cost tiles and *Cost by model*; then **Evals** | "And what it cost: AI cost per decision, per action and per incremental conversion. Every model is evaluated against golden and adversarial scenarios before it ships." |
| 2:00 | Close | Overview | "Growth OS: rules you can trust, reasoning that scales, people in control." |

Without `--mature-cohort` the Value view truthfully shows the incremental figures as *not estimable* (insufficient sample, open windows). Say so if you record that way: "With this sample, it won't claim a number."

## 30-second cut

| Time | Click path | Say |
|---|---|---|
| 0:00 | Maya Chen → **Inspect** → *Context used* | "One signal, four agents, and every fact with its source and consent." |
| 0:08 | Daniel Okafor → **Inspect** | "A critical service case blocks the promotion. Rules decide, AI recommends." |
| 0:15 | Governance → approve Noah Williams | "People approve what matters; the gateway rechecks before anything runs." |
| 0:22 | **Value**, then **Evals** | "Lift from a holdout, AI cost per outcome, and every model evaluated before it ships." |

## Full walkthrough (for longer sessions)

1. **Overview**: the proposition, *How Growth OS decides*, domain cards, lifecycle coverage, outcomes, scenario library.
2. **Domain views**: Marketing (segments, journeys, suppressions; paid media: Spring Prospecting audience, *Load reporting*, *Draft allocation* with no spend authority), Sales (lead board, routing), Commerce (the *Agent channel* stories, catalog eligibility, the recovery funnel), Service (case queue, recovery and retention).
3. **Cross-domain orchestration**: Daniel Okafor → *Journey*, then each workflow's decision flow, assessments and *Context used*.
4. **Governance**: approvals, approved offers, tenant policy, kill switch.
5. **Agents**: domain agents and model identities with their scope; recent actions link to workflows and audit.
6. **Measurement**: treatment versus control with a 95% interval and its evidence level; attributed revenue is never presented as incremental.
7. **Value**: AI cost, incremental value, manual-handling comparison, customer trust.
8. **Evals**: scores by model, context quality, failing scenarios (none at release).
9. **Integrations and Audit**: model choice, connector maturity, hash-chained audit.

## Disclosures for a public demonstration

- All data is synthetic, and Summit & Pine is fictional. Outcomes are generated by a seeded synthetic model, including a synthetic uplift in the cohort, so they are **not** evidence of real business impact.
- Actions execute only through the synthetic simulation adapter. No message is sent, no audience is activated, no spend, price or CRM pipeline is changed.
- The demo tenant uses a *simulated* model profile with synthetic prices so the Value view shows non-zero cost. Simulated profiles return the deterministic baseline's output; their token counts are estimates and their prices are not vendor quotes. Evaluation scores for simulated profiles are not benchmarks of any real model.
- Vendor connectors (Salesforce, Adobe, Shopify, Journey Optimizer, Google Ads, Meta, LinkedIn, Dynamics 365, Microsoft Foundry) are at most *sandbox integrated*: written to vendor APIs and contract-tested, not validated against real accounts.
- Measurement in the default demo is deliberately not causal (insufficient sample, open windows). The `--mature-cohort` holdout and its lift are synthetic and are not evidence of real impact.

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
