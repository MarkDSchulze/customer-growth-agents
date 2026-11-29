-- Version 3: analytical business outcomes. Additive; no existing data is changed.
-- Rollback: application rollback leaves this table unused; preserve it for audit evidence.
ALTER TABLE enterprise_outcome ENABLE ROW LEVEL SECURITY;
ALTER TABLE enterprise_outcome FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_scope ON enterprise_outcome
 USING (tenant=current_setting('app.tenant_id',true))
 WITH CHECK (tenant=current_setting('app.tenant_id',true));
