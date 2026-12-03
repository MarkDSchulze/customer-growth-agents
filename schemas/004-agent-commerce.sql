-- Version 4: agentic commerce (ADR-015). Additive; no existing data is changed.
-- Rollback: application rollback leaves these tables and the nullable column unused.
ALTER TABLE enterprise_outcome ADD COLUMN IF NOT EXISTS channel VARCHAR(16);
ALTER TABLE enterprise_agent_mandate ENABLE ROW LEVEL SECURITY;
ALTER TABLE enterprise_agent_mandate FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_scope ON enterprise_agent_mandate
 USING (tenant=current_setting('app.tenant_id',true))
 WITH CHECK (tenant=current_setting('app.tenant_id',true));
ALTER TABLE enterprise_agent_request ENABLE ROW LEVEL SECURITY;
ALTER TABLE enterprise_agent_request FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_scope ON enterprise_agent_request
 USING (tenant=current_setting('app.tenant_id',true))
 WITH CHECK (tenant=current_setting('app.tenant_id',true));
