-- Version 5: Growth OS 1.0 (ADR-018 AI unit economics; ADR-021 customer trust outcomes).
-- Additive. Rollback: application rollback leaves the new table unused; the widened outcome
-- check accepts every value the previous one did.
CREATE TABLE IF NOT EXISTS enterprise_model_usage (
  tenant VARCHAR(96) NOT NULL,
  id VARCHAR(64) NOT NULL,
  workflow VARCHAR(64) NOT NULL,
  purpose VARCHAR(32) NOT NULL,
  agent VARCHAR(96) NOT NULL,
  profile VARCHAR(96) NOT NULL,
  use VARCHAR(16) NOT NULL CHECK (use IN ('reasoning','content')),
  input_tokens INTEGER NOT NULL,
  output_tokens INTEGER NOT NULL,
  token_source VARCHAR(16) NOT NULL CHECK (token_source IN ('reported','estimated')),
  latency_ms INTEGER NOT NULL,
  cost_micros BIGINT,
  currency VARCHAR(3) NOT NULL,
  fallback BOOLEAN NOT NULL DEFAULT FALSE,
  created TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant, id),
  CHECK (input_tokens >= 0 AND output_tokens >= 0 AND latency_ms >= 0)
);
CREATE INDEX IF NOT EXISTS enterprise_model_usage_created ON enterprise_model_usage (tenant, created);
ALTER TABLE enterprise_model_usage ENABLE ROW LEVEL SECURITY;
ALTER TABLE enterprise_model_usage FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_scope ON enterprise_model_usage;
CREATE POLICY tenant_scope ON enterprise_model_usage
 USING (tenant=current_setting('app.tenant_id',true))
 WITH CHECK (tenant=current_setting('app.tenant_id',true));
-- ADR-021: trust outcomes (escalation requested, complaint, opt-out after contact).
ALTER TABLE enterprise_outcome DROP CONSTRAINT IF EXISTS enterprise_outcome_kind_check;
ALTER TABLE enterprise_outcome ADD CONSTRAINT enterprise_outcome_kind_check CHECK (kind IN (
  'order_placed','lead_converted','audience_converted','case_resolved','retention_renewed',
  'escalation_requested','complaint','opt_out'));
