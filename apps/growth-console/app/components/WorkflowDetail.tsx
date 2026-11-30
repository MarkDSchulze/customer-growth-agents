import {useCallback, useEffect, useState} from 'react';
import {Check, RefreshCw, Users, X} from 'lucide-react';
import type {Api} from '../lib/api';
import type {DeliveryResult, TraceEvent, Workflow} from '../lib/types';
import {label, time} from '../lib/format';
import {Badge, DomainChip, StateBadge} from './ui';

const DECISION_TONE: Record<string, string> = {executed: 'green', suppressed: 'amber', withheld: 'blue', pending: 'violet', review: 'red'};

export function WorkflowDetail({id, api, close, changed, openCustomer, onError}: {
  id: string; api: Api; close: () => void; changed: () => void; openCustomer: (ref: string) => void;
  onError: (message: string) => void;
}) {
  const [w, setW] = useState<Workflow | null>(null);
  const [trace, setTrace] = useState<TraceEvent[]>([]);
  const [busy, setBusy] = useState(false);
  const [delivery, setDelivery] = useState<DeliveryResult | null>(null);
  const load = useCallback(async () => {
    const [workflow, events] = await Promise.all([
      api<Workflow>(`v2/workflows/${id}`),
      api<{events: TraceEvent[]}>(`v2/workflows/${id}/trace`).catch(() => ({events: []})),
    ]);
    setW(workflow); setTrace(events.events);
  }, [api, id]);
  useEffect(() => {
    let active = true;
    const tick = () => load().catch(e => { if (active) onError(e instanceof Error ? e.message : 'LOAD_FAILED'); });
    const first = setTimeout(tick, 0);
    const timer = setInterval(tick, 3000);
    return () => { active = false; clearTimeout(first); clearInterval(timer); };
  }, [load, onError]);

  async function command(operation: 'approve' | 'reject' | 'cancel' | 'replay') {
    if (!w) return;
    setBusy(true);
    try {
      const path = `v2/workflows/${w.workflowId}/`;
      if (operation === 'approve' || operation === 'reject')
        await api(path + 'approval', 'POST', {decision: operation === 'approve' ? 'approved' : 'rejected', planHash: w.planHash});
      else await api(path + operation, 'POST');
      // Execution rechecks eligibility; the workflow ID is the idempotency key.
      if (operation !== 'cancel') await api(path + 'execute', 'POST', undefined, w.workflowId);
      await load(); changed();
    } catch (e) { onError(e instanceof Error ? e.message : 'COMMAND_FAILED'); }
    finally { setBusy(false); }
  }

  async function checkDelivery() {
    try { setDelivery(await api<DeliveryResult>(`v2/workflows/${id}/delivery`)); changed(); }
    catch (e) { onError(e instanceof Error ? e.message : 'DELIVERY_CHECK_FAILED'); }
  }

  if (!w) return <section className="panel detail" aria-label="Workflow details"><p className="empty">Loading…</p></section>;
  const e = w.explanation;
  return <section className="panel detail" aria-label="Workflow details">
    <header className="panel-heading">
      <div><h2>{e.title} · {w.customerRef}</h2><p>{e.lifecycleStage} · originated in {e.originDomain}</p></div>
      <div className="panel-actions"><StateBadge state={w.state}/>
        <button className="icon-button" aria-label="Close workflow details" onClick={close}><X size={16}/></button></div>
    </header>
    <div className="panel-body">
      <p className="headline">{e.headline}</p>
      <dl className="story">
        <dt>Opportunity identified</dt><dd>{e.opportunity}</dd>
        <dt>Domains that participated</dt><dd className="chips">{e.assessments.map(a => <DomainChip key={a.domain} name={a.domain}/>)}</dd>
        <dt>Domains with a recommendation</dt><dd className="chips">{e.domainsEngaged.map(d => <DomainChip key={d} name={d}/>)}</dd>
        <dt>Human approval</dt><dd>{e.approvalRequired ? 'Required for this plan' : 'Not required by tenant policy'}</dd>
        <dt>Outcome measured</dt><dd>{e.measuredOutcome}{w.decision && <> · experiment arm: <b>{w.decision.arm}</b></>}</dd>
        <dt>Next step</dt><dd>{e.nextStep}</dd>
      </dl>
      <h3 className="subhead">Recommendations and decisions</h3>
      <ul className="action-list">{e.actions.map(a => <li key={a.domain} className="action-card">
        <div className="row"><DomainChip name={a.domain}/><Badge tone={DECISION_TONE[a.decision]}>{a.decision}</Badge></div>
        <strong>{a.action}</strong>
        <p className="hint">{a.status}</p>
        {a.why.map(r => <p key={r.code} className={`why ${r.category}`}><b>{label(r.code)}</b> — {r.explanation}</p>)}
        {a.rationale.length > 0 && <p className="hint">Evidence: {a.rationale.join(' · ')}</p>}
        {a.evidence && <p className="hint">Receipt: <code>{a.evidence}</code></p>}
        {a.approvedBy && <p className="hint">Approved by {a.approvedBy}</p>}
      </li>)}</ul>
      <h3 className="subhead">Domain assessments</h3>
      <div className="assessment-grid">{e.assessments.map(a => <article key={a.domain} className="assessment">
        <div className="row"><DomainChip name={a.domain}/><span className="hint">{a.role === 'constraint' ? 'Constraint' : 'Growth'} · priority {a.priority ?? '—'}</span></div>
        <ul>{a.findings.map(f => <li key={f}>{f}</li>)}</ul>
        {!a.actsOnSignal && <p className="hint">Context only for this signal</p>}
      </article>)}</div>
      <details className="checks"><summary>Policy gateway checks re-evaluated before execution</summary>
        <ul className="check-list">{e.gatewayChecks.map(c => <li key={c}>{c}</li>)}</ul>
        <p className="hint">{e.authority}</p></details>
      <div className="controls" aria-label="Workflow controls">
        {w.state === 'APPROVAL_PENDING' && <>
          <button className="button primary" disabled={busy} onClick={() => command('approve')}><Check size={14}/>Approve bound plan and recheck</button>
          <button className="button danger" disabled={busy} onClick={() => command('reject')}><X size={14}/>Reject plan</button></>}
        {w.state === 'FAILED_REVIEW' && <button className="button primary" disabled={busy} onClick={() => command('replay')}><RefreshCw size={14}/>Reconcile and replay</button>}
        {!['COMPLETED', 'SUPPRESSED', 'HOLDOUT', 'CANCELLED', 'EXPIRED', 'FAILED_REVIEW', 'DRY_RUN'].includes(w.state) &&
          <button className="button subtle" disabled={busy} onClick={() => command('cancel')}>Cancel workflow</button>}
        <button className="button subtle" onClick={() => openCustomer(w.customerRef)}><Users size={14}/>Customer journey</button>
        {w.actions.some(a => a.state === 'ACCEPTED' && ['trigger_approved_journey', 'activate_approved_audience'].includes(a.tool)) &&
          <button className="button subtle" onClick={checkDelivery}>Check delivery evidence</button>}
      </div>
      {delivery && <div className="delivery" aria-live="polite">
        <h3 className="subhead">Delivery evidence</h3>
        <p className="hint">Acceptance is a provider receipt; delivery is a separate fact reported only by an authoritative evidence source.</p>
        <ul className="reason-list">{delivery.evidence.map(e => <li key={e.actionId}>
          <Badge tone={e.state === 'delivered' ? 'green' : e.state === 'failed' ? 'red' : e.state === 'simulated' ? 'blue' : 'amber'}>{label(e.state)}</Badge>
          <div><strong>{e.domain} · {e.provider}</strong>
            <p>{e.detail ?? [e.channel, e.journeyRef].filter(Boolean).join(' · ')}</p></div></li>)}</ul>
      </div>}
      <details className="checks"><summary>Operator trace ({trace.length} audit events)</summary>
        <dl className="facts compact">
          <dt>Workflow</dt><dd><code>{w.workflowId.slice(0, 16)}…</code> · generation {w.generation}</dd>
          <dt>Correlation</dt><dd><code>{w.correlationId}</code></dd>
          <dt>Policy</dt><dd>{w.policyVersion} · {w.region} · purpose {label(w.purpose)}</dd>
          <dt>Plan hash</dt><dd><code>{w.planHash?.slice(0, 16) ?? '—'}…</code></dd>
        </dl>
        <ol className="trace">{trace.map(t => <li key={t.sequence}><span>{time(t.at)}</span><b>{t.operation}</b><span>{label(t.outcome)}</span><span className="hint">{t.actor}</span></li>)}</ol>
      </details>
    </div>
  </section>;
}
