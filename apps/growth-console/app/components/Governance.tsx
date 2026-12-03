import {useState} from 'react';
import {Download, ShieldCheck} from 'lucide-react';
import type {Workspace} from '../lib/api';
import {label, percent} from '../lib/format';
import {Badge, Empty, Panel, StateBadge} from './ui';
import {nameOf} from '../lib/people';

export function Governance({data, open, toggleKill, exportAudit, busy}: {
  data: Workspace; open: (id: string) => void; toggleKill: () => Promise<void>; exportAudit: () => void; busy: boolean;
}) {
  const [confirm, setConfirm] = useState(false);
  const t = data.tenant;
  const killed = Boolean(t?.killSwitch || data.legacy?.killSwitch);
  const pending = data.workflows.filter(w => w.state === 'APPROVAL_PENDING');
  const denials = Object.entries(data.operations?.policyDenials ?? {}).sort((a, b) => b[1] - a[1]);
  return <>
    <div className="two-col">
      <Panel title="Emergency controls" subtitle="Tenant kill switch blocks execution in every domain at the gateway">
        <p className="status-line"><ShieldCheck size={16} aria-hidden/>{killed ? 'Outbound actions paused' : 'Policy controls active'}</p>
        <button className={killed ? 'button primary' : 'button danger'} disabled={busy} onClick={() => setConfirm(true)}>
          {killed ? 'Resume tenant actions' : 'Pause all tenant actions'}</button>
        <p className="footnote">The global switch requires a platform administrator. Both switches are rechecked immediately before every action.</p>
      </Panel>
      <Panel title="Tenant policy" subtitle={t ? `${t.tenantId} · ${t.region} · ${t.brand}` : ''}>
        {t ? <dl className="facts">
          <dt>Policy version</dt><dd>{t.policyVersion}</dd>
          <dt>Human approval required</dt><dd>{t.requireApproval.join(', ') || 'None'}</dd>
          <dt>Enabled domains</dt><dd>{t.allowedDomains.join(', ')}</dd>
          <dt>Holdout (control) fraction</dt><dd>{percent(t.holdoutFraction, 0)}</dd>
          <dt>Contact-frequency window</dt><dd>{t.contactHours} hours</dd>
          <dt>Quotas</dt><dd>{t.signalsPerMinute} signals/min · {t.actionsPerHour} actions/hour · {t.maxPending} active workflows</dd>
          <dt>Execution</dt><dd>{t.simulationEnabled ? 'Simulation adapter' : 'Dry run'} · live actions disabled</dd>
        </dl> : <Empty>Not provisioned.</Empty>}
      </Panel>
    </div>
    <Panel title="Approved offers" subtitle="Defined by the business; AI can choose one for an eligible customer but never create or change it">
      {t?.offers?.length ? <ul className="connector-list">{t.offers.map(o => <li key={o.id} className="connector-row">
        <div className="row"><strong>{o.name} <code>{o.id}</code></strong>
          <span className="chips">
            {(o.requiresApproval || Number(o.costRate) >= Number(t.offerApprovalCostRate ?? 1)) && <Badge tone="amber">Human approval</Badge>}
            <code>{o.journeys.join(', ')}</code>
          </span></div>
        <p>“{o.text}”</p>
        <p className="hint">Audience: {o.audiences.join(', ')} · cost {percent(Number(o.costRate), 0)} of order value · keeps at least {percent(Number(o.minMarginRate), 0)} margin · budget {o.maxGrants} customers · at most one offer per customer every {o.maxPerCustomerDays} days · {percent(o.holdoutFraction, 0)} held out to measure the effect{o.validUntil ? ` · until ${o.validUntil.slice(0, 10)}` : ''}</p>
      </li>)}</ul> : <Empty>No approved offers. Journeys go without offers.</Empty>}
      <p className="footnote">Rules check consent, open service cases, recent orders, audience, margin floor, budget, frequency and validity before an offer is considered, and again just before sending. Offers costing {percent(Number(t?.offerApprovalCostRate ?? 0.15), 0)} or more of order value wait for a person.</p>
    </Panel>
    <Panel title="Human approvals" subtitle="Approvals bind to the exact plan hash; requesters cannot approve their own plans">
      {pending.length ? <ul className="decision-list">{pending.map(w => <li key={w.workflowId}>
        <div><strong>{w.explanation.title}</strong> · {nameOf(data, w.customerRef)}</div><p>{w.explanation.actions.map(a => a.action).join('; ')}</p>
        <div className="row-end"><StateBadge state={w.state}/><button className="button subtle" onClick={() => open(w.workflowId)} aria-label={`Review ${nameOf(data, w.customerRef)}`}>Review</button></div>
      </li>)}</ul> : <Empty>No approvals waiting.</Empty>}
    </Panel>
    <div className="two-col">
      <Panel title="Consent and suppression" subtitle="Why customer-facing actions did not happen">
        {denials.length ? <ul className="reason-list">{denials.map(([code, n]) => <li key={code}><b>{n}</b><div>
          <strong>{label(code)} <Badge tone="gray">{data.catalog?.reasons[code]?.category ?? 'other'}</Badge></strong>
          <p>{data.catalog?.reasons[code]?.explanation}</p></div></li>)}</ul> : <Empty>No suppressions.</Empty>}
      </Panel>
      <Panel title="Policy gateway" subtitle="Deterministic checks before every consequential action" actions={
        <button className="button subtle" onClick={exportAudit}><Download size={14}/>Export audit</button>}>
        <ul className="check-list">{(data.catalog?.gatewayChecks ?? []).map(c => <li key={c}>{c}</li>)}</ul>
        <p className="footnote">Models receive minimized facts and return schema-validated advice. They never choose tools, recipients, prices or eligibility.</p>
      </Panel>
    </div>
    {confirm && <div className="modal-backdrop"><section className="modal" role="dialog" aria-modal="true" aria-labelledby="kill-title">
      <h2 id="kill-title">{killed ? 'Resume tenant execution?' : 'Pause tenant execution?'}</h2>
      <p>{killed ? 'Eligible actions will again pass through the policy gateway.' : 'No domain will execute any action for this tenant until resumed. Planning and audit continue.'}</p>
      <div className="controls">
        <button className="button subtle" autoFocus onClick={() => setConfirm(false)}>Keep current state</button>
        <button className={killed ? 'button primary' : 'button danger'} disabled={busy}
          onClick={async () => { await toggleKill(); setConfirm(false); }}>{killed ? 'Resume actions' : 'Pause actions'}</button>
      </div></section></div>}
  </>;
}
