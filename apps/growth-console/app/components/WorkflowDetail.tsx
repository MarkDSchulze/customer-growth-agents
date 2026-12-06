import {useCallback, useEffect, useState} from 'react';
import {Check, RefreshCw, Users, X} from 'lucide-react';
import type {Api} from '../lib/api';
import type {AgentQuote, ContextUsed, DeliveryResult, Journey, PersonalizedMessage, TraceEvent, Workflow} from '../lib/types';
import {label, time} from '../lib/format';
import {Badge, DomainChip, StateBadge} from './ui';

const DECISION_TONE: Record<string, string> = {executed: 'green', suppressed: 'amber', withheld: 'blue', pending: 'violet', review: 'red'};

const CONTEXT_CODES = new Set(['SOURCE_UNAVAILABLE', 'IDENTITY_UNKNOWN', 'IDENTITY_CHANGED', 'PURPOSE_DENIED', 'CONTEXT_STALE']);

// Mirrors PURPOSE_OUTCOMES in src/growth/enterprise/contracts.py.
const PURPOSE_OUTCOMES: Record<string, string[]> = {
  cart_recovery: ['order_placed'], commerce_personalization: ['order_placed'],
  lead_qualification: ['lead_converted'], audience_activation: ['audience_converted', 'order_placed'],
  service_recovery: ['retention_renewed', 'order_placed'], agent_commerce: ['order_placed'],
};

const MANDATE_CODES = /^(AGENT_|MANDATE_)/;

type Step = {name: string; status: 'done' | 'blocked' | 'waiting' | 'idle'; detail: string};

function flow(w: Workflow, outcomes: Journey['outcomes']): Step[] {
  const e = w.explanation;
  const codes = e.actions.flatMap(a => a.why.map(r => r.code));
  const contextBlock = codes.find(c => CONTEXT_CODES.has(c));
  const eligible = e.actions.some(a => a.decision !== 'suppressed');
  const firstBlock = e.actions.find(a => a.decision === 'suppressed')?.why[0];
  const executed = e.actions.filter(a => a.decision === 'executed').length;
  const approved = e.actions.some(a => a.approvedBy);
  const kinds = PURPOSE_OUTCOMES[w.purpose] ?? [];
  const after = outcomes.filter(o => o.occurredAt >= w.createdAt && kinds.includes(o.outcome));
  const mandateBlock = codes.find(c => MANDATE_CODES.test(c));
  const agentStep: Step[] = w.signal === 'agent_purchase_request' ? [{name: 'Agent mandate verified',
    status: mandateBlock ? 'blocked' : 'done',
    detail: mandateBlock ? label(mandateBlock) : 'Identity, scope, limit and merchant checked'}] : [];
  return [
    {name: 'Signal', status: 'done', detail: `${e.title} from ${e.originDomain}`},
    ...agentStep,
    {name: 'Customer context', status: contextBlock ? 'blocked' : 'done',
      detail: contextBlock ? label(contextBlock) : 'Identity, purpose and consent resolved'},
    {name: 'Agent assessments', status: w.decision ? 'done' : 'idle', detail: `${e.assessments.length} domains assessed`},
    {name: 'Policy gateway', status: !w.decision ? 'idle' : eligible ? 'done' : 'blocked',
      detail: eligible ? `${e.actions.filter(a => a.decision !== 'suppressed').length} of ${e.actions.length} actions allowed` : `Suppressed: ${label(firstBlock?.code)}`},
    {name: 'Human approval', status: w.state === 'APPROVAL_PENDING' ? 'waiting' : approved ? 'done' : 'idle',
      detail: w.state === 'APPROVAL_PENDING' ? 'Waiting for an administrator' : approved ? 'Approved' : 'Not required'},
    {name: 'Execution', status: executed ? 'done' : w.state === 'FAILED_REVIEW' ? 'blocked' : 'idle',
      detail: executed ? `${executed} receipt(s) recorded` : w.state === 'HOLDOUT' ? 'Withheld: control group' : w.state === 'FAILED_REVIEW' ? 'Needs operator review' : 'Nothing executed'},
    {name: 'Outcome', status: after.length ? 'done' : 'idle',
      detail: after.length ? label(after[0].outcome) : 'Observing (72 h window)'},
  ];
}

export function WorkflowDetail({id, api, close, changed, openCustomer, onError, who}: {
  id: string; api: Api; close: () => void; changed: () => void; openCustomer: (ref: string) => void;
  onError: (message: string) => void; who: (ref: string) => string;
}) {
  const [w, setW] = useState<Workflow | null>(null);
  const [trace, setTrace] = useState<TraceEvent[]>([]);
  const [busy, setBusy] = useState(false);
  const [delivery, setDelivery] = useState<DeliveryResult | null>(null);
  const [outcomes, setOutcomes] = useState<Journey['outcomes']>([]);
  const load = useCallback(async () => {
    const [workflow, events] = await Promise.all([
      api<Workflow>(`v2/workflows/${id}`),
      api<{events: TraceEvent[]}>(`v2/workflows/${id}/trace`).catch(() => ({events: []})),
    ]);
    setW(workflow); setTrace(events.events);
    const journey = await api<Journey>(`v2/customers/${workflow.customerRef}/journey`).catch(() => null);
    setOutcomes(journey?.outcomes ?? []);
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
      <div><h2>{e.title} · {who(w.customerRef)}</h2><p>{e.lifecycleStage} · originated in {e.originDomain}</p></div>
      <div className="panel-actions"><StateBadge state={w.state}/>
        <button className="icon-button" aria-label="Close workflow details" onClick={close}><X size={16}/></button></div>
    </header>
    <div className="panel-body">
      <ol className="flow" aria-label="Decision flow">{flow(w, outcomes).map(step =>
        <li key={step.name} className={step.status}><b>{step.name}</b><span>{step.detail}</span></li>)}</ol>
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
        {a.message && <MessagePreview m={a.message}/>}
        {a.quote && <QuotePreview q={a.quote}/>}
      </li>)}</ul>
      <h3 className="subhead">Domain assessments</h3>
      <div className="assessment-grid">{e.assessments.map(a => <article key={a.domain} className="assessment">
        <div className="row"><DomainChip name={a.domain}/><span className="hint">{a.role === 'constraint' ? 'Constraint' : 'Growth'} · priority {a.priority ?? '—'}</span></div>
        <ul>{a.findings.map(f => <li key={f}>{f}</li>)}</ul>
        {!a.actsOnSignal && <p className="hint">Context only for this signal</p>}
      </article>)}</div>
      {e.context && e.context.length > 0 && <ContextPanel bundles={e.context}/>}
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

const SOURCE: Record<string, string> = {
  baseline: 'Written by the deterministic baseline from customer context',
  default: 'Approved default copy',
};

function MessagePreview({m}: {m: PersonalizedMessage}) {
  const written = new Set(m.personalizedSlots.map(name => m.slots[name]).filter(Boolean));
  const source = SOURCE[m.source] ?? `Written by ${m.source.replace(/^model:/, '')}`;
  return <figure className="message-preview" aria-label="Personalized message">
    <figcaption className="hint">
      Personalized message · template <code>{m.templateId}</code> · {source} · {m.checks.length} policy checks passed
      {m.rejected.length > 0 && <> · {m.rejected.length} slot(s) reverted to approved copy</>}
    </figcaption>
    <p className="message-subject"><b>Subject:</b> <Copy text={m.subject} ai={written.has(m.subject)}/></p>
    {m.body.split('\n\n').map((para, i) => para === m.offerText
      ? <p key={i} className="message-offer"><span className="offer-tag">Approved offer · {m.offerId}</span> {para}</p>
      : para === m.disclosure
        ? <p key={i} className="message-disclosure"><span className="offer-tag">{m.aiInvolvement === 'ai_assisted' ? 'AI disclosure' : 'Automation disclosure'} · fixed wording</span> {para}</p>
        : <p key={i}><Copy text={para} ai={written.has(para)}/></p>)}
    {m.offerArm === 'holdout' && <p className="hint">Approved offer {m.offerConsidered} was eligible; this customer is in the offer holdout, so the same message goes without it to measure the offer&apos;s effect.</p>}
    <p className="hint"><mark>Highlighted</mark> text was adapted to this customer; everything else is fixed template copy. Merge fields such as <code>{'{{firstName}}'}</code> are filled by the delivery system. The disclosure is fixed and checked again before sending; the person link opens a handoff to the service team.</p>
  </figure>;
}

function Copy({text, ai}: {text: string; ai: boolean}) {
  return ai ? <mark>{text}</mark> : <>{text}</>;
}

function QuotePreview({q}: {q: AgentQuote}) {
  const fmt = (v: string) => `${q.currency} ${Number(v).toLocaleString('en-US', {minimumFractionDigits: 2})}`;
  return <figure className="message-preview" aria-label="Governed quote">
    <figcaption className="hint">Governed quote <code>{q.quoteId}</code> · valid until {q.validUntil.slice(11, 16)} UTC · structured facts only</figcaption>
    {q.lines.map(l => <p key={l.productRef}>{l.quantity} × {l.name} at {fmt(l.unitPrice)} = <b>{fmt(l.lineTotal)}</b></p>)}
    {q.offerId && <p className="message-offer"><span className="offer-tag">Approved offer · {q.offerId}</span> {q.offerText} (−{fmt(q.discount)})</p>}
    <p><b>Total {fmt(q.total)}</b>{q.deliveryPromise && <> · delivery by {q.deliveryPromise.slice(0, 10)}</>}</p>
    <p className="hint">{q.returnPolicy}</p>
  </figure>;
}

const age = (seconds: number) => seconds < 90 ? `${seconds}s` : seconds < 5400 ? `${Math.round(seconds / 60)} min`
  : seconds < 172800 ? `${Math.round(seconds / 3600)} h` : `${Math.round(seconds / 86400)} d`;
const shown = (v: boolean | number) => typeof v === 'boolean' ? (v ? 'Yes' : 'No') : String(v);

/** The minimized, typed context each domain decided with, with provenance (ADR-020). */
function ContextPanel({bundles}: {bundles: ContextUsed[]}) {
  return <section aria-labelledby="context-title">
    <h3 className="subhead" id="context-title">Context used</h3>
    <p className="hint">Each domain saw only the facts its agent may read. Every fact names its source, age and consent basis; a stale or missing source blocks the domain.</p>
    {bundles.map(b => <details key={b.domain} className="context-bundle">
      <summary><DomainChip name={b.domain}/> {b.fields.length} facts from {Array.from(new Set(b.fields.map(f => f.source))).join(', ') || 'no sources'}
        {b.blocked.length ? <Badge tone="amber">Blocked: {b.blocked.map(x => label(x.code)).join(', ')}</Badge>
          : <Badge tone="green">All sources fresh</Badge>}</summary>
      <table className="responsive" aria-label={`${b.domain} context`}><thead><tr><th>Fact</th><th>Value</th><th>Source</th><th>Age</th><th>Basis</th></tr></thead>
        <tbody>{b.fields.map(f => <tr key={f.name}>
          <td data-label="Fact"><strong>{f.label}</strong><br/><span className="hint">{f.definition}</span></td>
          <td data-label="Value">{shown(f.value)}</td>
          <td data-label="Source">{f.source}<br/><code>{f.system}</code></td>
          <td data-label="Age">{age(f.ageSeconds)}{!f.fresh && <> <Badge tone="amber">Stale</Badge></>}</td>
          <td data-label="Basis">{label(f.consentBasis)}</td></tr>)}</tbody></table>
      <p className="hint">Glossary {b.glossaryVersion} · bundle <code>{b.hash.slice(0, 12)}</code></p>
    </details>)}
  </section>;
}
