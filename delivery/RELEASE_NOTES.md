# Release notes

## 0.3.0 — 2026-11-29 (recommended version: minor, additive)

A minor version is appropriate: all changes are additive. No existing v1 or v2 field, endpoint or event was removed or retyped; schema migration 003 only adds a table.

### Added
- **Domain assessments**: deterministic findings and domain-specific priorities for Marketing, Advertising, Sales, Commerce and Service (`deterministic-v3`), with conservative fallback for missing facts.
- **Sales qualification**: Priority A/B/C tiers and routing rationale (strategic account team vs inside sales). The CRM task payload is unchanged.
- **Decision explanations** on every workflow view (`explanation`), plus `GET /v2/catalog`.
- **Outcome capture**: `POST /v2/outcomes` (bound source, producer/admin), idempotent with conflict detection; order outcomes suppress recovery. `contracts/outcome-event.schema.json`.
- **Measurement**: `GET /v2/measurement` with evidence levels, intervals, attributed revenue, contribution margin and incremental margin per eligible customer for mature randomized samples only.
- **Investigation**: `GET /v2/customers/{ref}/journey`, `GET /v2/workflows/{id}/trace`; per-domain and per-signal operations metrics; deduplicated signal count.
- **Demo**: nine cross-domain synthetic stories (see [DEMO.md](DEMO.md)), idempotent on re-run.
- **Console**: rebuilt around an enterprise overview, five domain workspaces, workflows with explanations and operator trace, customer journeys, governance (approvals, kill switch, suppression reasons), measurement, integrations, audit and the preserved v1 recovery view. New accessible design system.
- 22 new scenario tests (out-of-order resolution, late signals, approval rejection, unauthorized approvers, vendor unavailable, unknown status, replay safety, global kill switch, lead routing, reason-code coverage, outcomes, measurement evidence levels).

### Changed
- Deterministic advice priorities are now domain-specific (previously every domain reported lead fit).
- Demo customer stories replace the seven isolated demo signals; customer references `cust-enterprise-000..008`.
- Console domain descriptions now match implemented tools (v0.2 cards said Sales/Commerce/Service were "recommendations only").

### Migration
Run `scripts/migrate.py` (records schema version 3; enables forced RLS on `enterprise_outcome`; grants the app role SELECT/INSERT only). Rollback is application rollback; keep the table.

### Verification executed for 0.3.0 (2026-11-29, this environment)

| Command | Result |
|---|---|
| `make lint` (contracts check, ruff, ruff format, mypy, tsc, eslint, AsyncAPI validation) | Pass |
| `make test` | 104 passed, 3 integration tests deselected |
| `make test-e2e` | 34 passed |
| `make security` (secret scan, Bandit, pip-audit, npm audit) | Pass; no known vulnerabilities |
| `npm run build` + Playwright (4 tests, axe WCAG 2.2 AA, 390px mobile) | 4 passed |
| `scripts/migrate.py` twice on PostgreSQL 16, demo + RLS check as app role | Pass; idempotent; zero cross-tenant outcome rows |
| Fault drill via HTTP (unknown status → review → replay) | Pass; single receipt |
| `make test-integration`, `scripts/smoke_stack.py`, `scripts/load_test.py`, `make dev` | Not run: no Docker daemon |
| `make infrastructure` | Not run: Terraform/Helm not installed |

### Known limitations
See [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md). The Kafka/Temporal durable stack was not re-run for 0.3.0 in this environment (no Docker daemon); PostgreSQL migration and RLS were verified directly.

## 0.2.0 — 2026-11-11
Regional five-domain core, connectors, AWS/Helm foundation. See ADR-008.
