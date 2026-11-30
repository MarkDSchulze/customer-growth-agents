# ADR-011: Four business domains; paid media becomes part of Marketing

Status: implemented, 2026-11-30. Supersedes the five-domain model in ADR-008 and ADR-009 for the v2 enterprise core. **Breaking** for v2 API clients that send or read the `Advertising` domain; API version 2.0.0.

## Context

Growth OS modelled five domains: Marketing, Advertising, Sales, Commerce and Service. Business leaders don't run advertising as a separate customer-experience domain. Paid media is one set of Marketing channels, and positioning Growth OS for executives needs a simpler model. Splitting Marketing and Advertising also made Marketing's view of a customer incomplete: owned and paid channels were assessed by different agents.

## Decision

1. **Four domains:** Marketing, Sales, Commerce, Service (`Domain` in `growth.enterprise.contracts`). Marketing owns both owned channels (approved journeys) and paid media (approved audience membership).
2. **Tools per domain:** `DOMAIN_TOOLS` maps a domain to its governed tools. Marketing has `trigger_approved_journey` and `activate_approved_audience`. The execution-time gateway recheck accepts a tool only if it belongs to the action's domain (`TOOL_DENIED` otherwise).
3. **Approval by tool:** `TenantConfig.requireApprovalTools` (default `["activate_approved_audience"]`) keeps the existing rule that paid-media audience activation always waits for a person, without forcing approval on every Marketing journey. `requireApproval` (by domain) still works and now defaults to empty.
4. **One Marketing assessment:** the deterministic Marketing agent reads email consent and dedicated advertising consent, engagement and service suppression. It acts on `audience_requested` alongside its journey signals. Four agents assess each signal (Service and Commerce constraints, then Sales and Marketing).
5. **Unchanged:** advertising consent remains a separate, dedicated consent. Read-only paid-media reporting (`/v2/advertising/performance`) and descriptive budget drafts keep their paths and remain without spend authority. The connector category "Advertising and media intelligence" stays as a capability category. The v1 recovery contract (`growth.contracts`, `workflows/agent-policies.yaml`) is legacy and unchanged.
6. **Console:** the Advertising workspace is merged into Marketing (paid-media audience eligibility, media reporting and budget draft panels). The Overview shows four domains and the tagline "Rules you can trust · Reasoning that scales · People in control".

## Consequences

- OpenAPI `info.version` 2.0.0: the `Advertising` enum value is removed from `allowedDomains` and `requireApproval`, and `requireApprovalTools` is added. Clients sending `Advertising` receive 422.
- **Migration:** stored tenant configs are upgraded on read. `Advertising` is dropped from `allowedDomains` (Marketing is added if absent), and an `Advertising` entry in `requireApproval` becomes `activate_approved_audience` in `requireApprovalTools`, so no human-approval control is lost (`test_pre_0_6_tenant_config_upgrades_advertising_to_marketing`). Historical v2 actions with domain `Advertising` are synthetic demo data; run `make demo-reset`. A non-demo tenant would also run `UPDATE actions SET domain='Marketing' WHERE domain='Advertising'`.
- **Rollback:** redeploy 0.5.0 and run `make demo-reset`. No schema migration is involved (domain is a text column).
