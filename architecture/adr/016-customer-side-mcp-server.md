# ADR-016: Customer-side MCP server for agentic commerce

Status: proposed, 2026-12-05. Additive; API 2.4.0. No schema change.

## Context

ADR-015 made customers' AI agents a governed sales channel through `/v2/agent/*`. Many agent hosts reach tools through the Model Context Protocol (MCP), and `mcp` is already an allowed agent platform. A shopping or procurement agent that speaks MCP should be able to use the same governed channel without a separate integration, and without a second way into the system.

## Decision

1. **Scope: customer-side commerce tools only.** The server exposes five tools to agents acting for a customer or account:

   | Tool | Service function | REST route |
   |---|---|---|
   | `present_mandate` | `agent_channel.register_mandate` | `POST /v2/agent/mandates` |
   | `get_catalog` | `agent_channel.catalog` | `GET /v2/agent/catalog` |
   | `request_quote_or_purchase` | `agent_channel.submit_and_dispatch` | `POST /v2/agent/requests` |
   | `get_request_status` | `agent_channel.request_status` | `GET /v2/agent/requests/{request_id}` (new) |
   | `revoke_mandate` | `agent_channel.revoke_mandate` | `POST /v2/agent/mandates/{mandate_id}/revoke` |

   There is no tool that changes a price, offer, budget or spend, sends a free-form message, or approves anything.

2. **A thin layer.** `src/growth/mcp/` holds no business rules. Each tool resolves the caller, applies the rate limit and the same role list as the REST route (`agent_channel.ROLES`), then calls the service function above. Mandate rules, idempotency, audit, the `agentCheckoutApprovalAbove` limit ($5,000 by default) and the gateway recheck apply unchanged. Two small service additions serve both REST and MCP:
   - `submit_and_dispatch` moves the inline plan-and-execute step out of the REST route, so both paths run it.
   - `request_status` returns one request for the agent holding its mandate. Requests under another mandate answer `AGENT_REQUEST_NOT_FOUND`. Internal seller and service tasks are not returned. The REST route `GET /v2/agent/requests/{request_id}?mandate=` exposes the same function.

3. **Schemas from the contract types.** Tool inputs are the existing Pydantic types (`AgentMandate`, `AgentPurchaseRequest`, and the `Ref` pattern for IDs). The SDK generates the JSON Schemas from them, and a test checks that they match `contracts/openapi.yaml`.

4. **Identity and channel.**
   - The tenant, region and role come from the verified bearer token only. No tool takes a tenant argument, and the contract types reject unknown fields.
   - Tokens are verified by the API's own `decode_principal`. For Streamable HTTP the server is an OAuth 2.0 resource server: it publishes Protected Resource Metadata (RFC 9728) and answers `401` with a `WWW-Authenticate` header that points to it. `GROWTH_MCP_AUDIENCE` sets the expected audience. If it is empty, the API audience is used, which is acceptable for local development only. A deployment should set a distinct audience so that API tokens are not accepted here.
   - For stdio (local development), the token comes from `GROWTH_MCP_TOKEN` and is re-verified on every call, so expiry applies.
   - A mandate is honoured only on the channel it names. Over MCP, a mandate whose `agentPlatform` is not `mcp` is refused with `AGENT_CHANNEL_MISMATCH`. Without this check, a mandate declaring an allowed platform could be used through a channel the tenant has not allowed.

5. **Idempotency.** `requestId` is the idempotency key, and it is required by `AgentPurchaseRequest`. A repeated request returns the first result with `duplicate: true`. The same `requestId` with a different body is refused with `AGENT_REQUEST_CONFLICT`.

6. **Facts as plain data.** Results are the service's structured data. Catalog and offer text are passed through word for word as data fields. Tool descriptions and server instructions are short, fixed strings, and nothing a caller or a catalog sends can change them.

7. **Rate limit and logging.** There is a per-process sliding one-minute window per (tenant, platform, subject), set by `GROWTH_MCP_RATE_LIMIT_PER_MINUTE` (default 60). A multi-replica deployment also limits at the ingress. Every call logs a JSON line to stderr with `correlationId`, `platform: mcp`, the tool, tenant, region, purpose and outcome reason.

8. **Versions.** The official Python SDK `mcp==2.3.0` is pinned. It implements MCP specification `2026-07-28` and still serves clients using the earlier initialize handshake. Transports are stdio for local development and Streamable HTTP when deployed.

## Out of scope

- **An internal staff server** for marketing or service assistants (for example `explain_decision`, `list_recommendations`, `get_audit_trail`, `get_measurement` or `submit_for_approval`). It needs staff identity and roles, and it must never offer an approve tool. It is a separate decision.
- **Growth OS consuming other systems' MCP servers.** That belongs in the connector layer (ADR-010), not here.
- Real agent identity verification (signatures, attestations), real payment and the OAuth authorization server itself. ADR-015's exclusions still apply.
- **Conformance claims.** The server has been exercised with MCP Inspector and SDK clients against a synthetic sandbox only. `delivery/CONNECTORS.md` keeps MCP agent access as *interface defined*.

## Running locally

```
uv run python scripts/mcp_sandbox.py work/mcp-sandbox > work/mcp-sandbox/env
set -a; . work/mcp-sandbox/env; set +a
uv run python -m growth.mcp                                   # stdio
GROWTH_MCP_RESOURCE_URL=http://127.0.0.1:8100/mcp \
  uv run python -m growth.mcp --transport streamable-http     # bearer token per request
```

The sandbox script seeds one synthetic tenant, one synthetic customer and two synthetic products, and prints a short-lived local producer token.

## Consequences

- API 2.4.0 adds `GET /v2/agent/requests/{request_id}`. Existing routes are unchanged, apart from the inline dispatch moving into `submit_and_dispatch`.
- New dependency: `mcp==2.3.0`.
- **Rollback:** remove `src/growth/mcp/` and stop the process. The REST API does not depend on it.
