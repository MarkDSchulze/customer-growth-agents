# ADR-013: Tenants choose the AI models that reason and write

Status: implemented, 2026-12-01. Additive; API 2.1.0 (adds `GET /v2/models`, `PUT /v2/models/selection` and two tenant-config fields).

## Context

Businesses want to pick the model that does Growth OS's reasoning and content creation, trading intelligence against price. Until now one model was configured per deployment (`GROWTH_MODEL_PROVIDER`) and used for every tenant and every task.

## Decision

1. **Operator-approved catalog.** The platform operator registers model profiles in `GROWTH_MODEL_PROFILES`, loaded from the secret store.
   - Each profile records the provider (OpenAI-compatible endpoint or Microsoft Foundry), the model or deployment, and the region.
   - It also records a declared capability tier (efficient, balanced or frontier), declared prices per million tokens, and which uses it is approved for (reasoning, content or both).
   - Profiles are validated at startup. Each must be bound to the runtime region, the same rule as before, and must have credentials and an endpoint.
   - The catalog always includes the built-in deterministic baseline and the existing deployment-level model (`platform-default`), so current deployments behave as before.
2. **Tenant choice per task.** `TenantConfig.reasoningModel` chooses the profile for domain advice; `contentModel` chooses the profile that writes message slots inside approved templates (ADR-012). Both default to `platform-default`.
   - A tenant admin changes them with `PUT /v2/models/selection`. Only profiles approved for that use are accepted; anything else returns `MODEL_NOT_APPROVED` (422).
   - Each change is written to the audit journal (`tenant.models`).
   - Model choice is advisory, so it doesn't require a new policy version.
3. **Routing.** `plan` resolves the tenant's two profiles through `ModelRegistry`. Each decision already records the model that advised (`agents[].modelVersion`) and the model that wrote the copy (`message.source`). A profile the operator later removes resolves to the deterministic baseline.
4. **No new authority.** Choosing a model changes who proposes advice and copy, nothing else.
   - Model output is still schema-validated and policy-checked, with deterministic fallback.
   - Eligibility, consent, frequency, service suppression, approval and the kill switch decide every action.
   - `GET /v2/models` never returns endpoints or credentials.
5. **Console.** Integrations → *AI models* lists the approved profiles (provider, model, region, tier, declared price, uses) and lets an admin choose the reasoning and content models.

## Consequences

- A business can run reasoning on a frontier model and high-volume copywriting on an efficient one, or keep everything on the baseline.
- Declared prices are shown as declared; Growth OS does not meter or bill model usage.
- Microsoft Foundry profiles in the catalog use API-key auth. Entra ID remains available for the deployment-level model.
- **Rollback:** redeploy the previous version. The extra tenant-config fields are ignored by older readers that allow extra fields. Otherwise, re-provision the tenant without them under a new policy version.
