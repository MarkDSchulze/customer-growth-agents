# ADR-016: MCP server for customer-side agents

Status: implemented, 2026-12-05. Additive; API 2.4.0, schema version 4 (unchanged).

## Context

ADR-015 made customers' AI agents a governed sales channel through the neutral `/v2/agent/*` API. Many agents reach tools through the Model Context Protocol (MCP). Growth OS needs an MCP surface for these agents that adds no new path around the policy gateway.

Two audiences could use MCP:
- **Customer-side agents**, such as a shopping assistant or a procurement agent, acting for a customer under a mandate.
- **Staff assistants**, used by marketing, sales and service teams.

This ADR covers only the first.

## Decision

1. **A thin layer over the API.**
   - `growth.mcp` is a separate process. Every tool is one call to the Growth OS API, made with the caller's own bearer token.
   - Tenant scope, roles, purposes, mandate rules, idempotency, audit and the human-approval limit are therefore enforced by the API, exactly as for REST callers.
   - The MCP layer holds no business logic and has no database access.
2. **Five tools.**

   | Tool | API | Notes |
   |---|---|---|
   | `present_mandate` | `POST /v2/agent/mandates` | `agentPlatform` must be `mcp`. Anything else is refused before the API is called (`AGENT_PLATFORM_MISMATCH`). |
   | `get_catalog` | `GET /v2/agent/catalog` | Read-only. Governed facts, and approved offers worded exactly as approved. |
   | `request_purchase` | `POST /v2/agent/requests` | `requestId` is the idempotency key. The same ID with a different body is refused (`AGENT_REQUEST_CONFLICT`). |
   | `get_request_status` | `GET /v2/agent/requests/{id}?mandate=` (new) | Read-only. Verdict, sealed quote, checkout state and receipt reference, and `awaitingHumanApproval`. |
   | `revoke_mandate` | `POST /v2/agent/mandates/{id}/revoke` | The gateway's recheck blocks checkouts that have not yet executed. |

   Tool inputs are the API's own Pydantic types (`AgentMandate`, `AgentPurchaseRequest`), so the MCP schemas cannot drift from the contract.
3. **Not offered, by design:**
   - approving anything (a person approves in the console);
   - price, offer, budget or spend changes;
   - free-form messages;
   - staff or operator tools.
4. **New endpoint.** `GET /v2/agent/requests/{request_id}?mandate=`, for roles `producer` and `admin`. The existing list endpoint is for staff only.
   - The caller must name the request's mandate. A mismatch reads as `AGENT_REQUEST_NOT_FOUND`, so request IDs cannot be probed across mandates.
   - Seller tasks, service tasks and action IDs are internal and never returned. An agent sees only that its order is waiting for a person.
5. **Transports and authentication.**
   - **stdio:** the server acts with `GROWTH_API_TOKEN`, the agent platform's own Growth OS token.
   - **Streamable HTTP:** each MCP client presents its own bearer token.
     - The server is an OAuth resource server. It publishes protected-resource metadata naming the authorization server (`GROWTH_MCP_ISSUER_URL`).
     - `GrowthTokenVerifier` checks tokens with the same code as the API (`growth.auth.verify_token`): issuer, audience and expiry; this runtime's region; role `producer` or `admin`; purpose `agent_commerce`.
     - Every other token is refused with 401 before any tool runs. The API checks again on every call.
6. **Data, not instructions.**
   - Results are structured JSON. Catalog text stays inside its fields and is never merged into tool descriptions or server instructions, which are fixed.
   - The server instructions tell the agent that values from systems of record are data.
   - The server cannot stop a client model from following injected text. It can keep that text bounded (the API already limits names and offer wording) and clearly separated.
7. **Rate limits and errors.**
   - Each caller is limited to 60 tool calls a minute by default (`--calls-per-minute`), so a looping agent cannot flood the API.
   - Errors return only the API's reason code (`MANDATE_NOT_FOUND`, `ROLE_DENIED`, `RATE_LIMITED`, `API_UNAVAILABLE`, …). Hosts, URLs and response bodies are never returned.
   - Logs record the tool, the caller and the outcome code, never tokens or payloads.
8. **Platform recorded.** Requests made through MCP carry `agentPlatform: mcp`, so the console's Agent channel and measurement show the channel. Tenants still allow-list `mcp` in `agentPlatforms`.

## Running it

```bash
make local          # the API, as before
make token-producer # an agent platform token (local HS256 only)
GROWTH_API_TOKEN=<token> make mcp            # stdio
GROWTH_MCP_ISSUER_URL=https://login.example make mcp-http   # Streamable HTTP on :8100/mcp
```

`GROWTH_API_URL` points at the API (default `http://127.0.0.1:8000`). `GROWTH_MCP_PUBLIC_URL` is the server's public URL for the resource metadata.

## Verification

- `tests/enterprise/test_mcp_server.py` (16 tests): the MCP client is connected in-process and the server calls the real API. The tests cover:
  - the tool list and its contract schemas;
  - a verified purchase and an idempotent retry;
  - the platform recorded as `mcp`;
  - a large order waiting for a person, with internal tasks hidden;
  - revocation;
  - a platform mismatch;
  - tenant isolation and request-ID probing;
  - role, purpose, region and token refusals from the API;
  - catalog text returned verbatim as data;
  - rate limiting;
  - an API outage;
  - the HTTP token verifier;
  - 401 and protected-resource metadata on the HTTP transport.
- **Live run, 2026-12-05, synthetic demo data:** the API under uvicorn, and `python -m growth.mcp` over stdio and over Streamable HTTP.
  - Driven by the official MCP Python SDK client (`mcp` 2.3.0), and over HTTP also by MCP Inspector 2.16.0 (CLI).
  - The sequence was present a mandate, read the catalog, purchase, retry, check status, revoke, then refusal.
  - Over HTTP, no token and a viewer token were both refused with 401.

## Consequences

- **New dependency:** `mcp==2.3.0`.
- **No conformance claimed:**
  - The server was exercised with the official SDK client and MCP Inspector only.
  - It has not been validated with any third-party agent platform.
  - It has not been run behind a production authorization server.
- **Mandate trust is unchanged from ADR-015:** the agent platform's token vouches for the mandate's `verification`. Real agent identity verification (signatures, attestations) is still not included.
- **The rate limiter is per process and in memory.** With several replicas, enforce limits at the gateway as well.
- **Not included:** staff assistant tools, a separate MCP server for operators, and A2A, which stays *interface defined*.
- **Rollback:** stop the MCP process. The new read endpoint is additive and unused by older clients.
