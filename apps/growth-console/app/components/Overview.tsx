import {ArrowRight, Play, ShieldCheck} from 'lucide-react';
import type {Workspace} from '../lib/api';
import {DOMAINS} from '../lib/domains';
import {money, sum} from '../lib/format';
import {DomainChip, Empty, Metric, Panel, StateBadge} from './ui';

const STAGES = ['Awareness and acquisition', 'Consideration and engagement', 'Purchase and conversion',
  'Service and experience management', 'Retention, loyalty and expansion'];

export function Overview({data, busy, runDemo, open, navigate}: {
  data: Workspace; busy: boolean; runDemo: () => void; open: (id: string) => void; navigate: (view: string) => void;
}) {
  const ops = data.operations;
  const revenue: Record<string, number> = {};
  for (const e of data.measurement?.experiments ?? [])
    for (const [currency, amount] of Object.entries(e.cohorts.treatment.attributedRevenueByCurrency))
      revenue[currency] = (revenue[currency] ?? 0) + amount;
  const failed = ops?.workflows.FAILED_REVIEW ?? 0;
  return <>
    <section className="hero" aria-labelledby="hero-title">
      <div>
        <p className="eyebrow">Five domains · Coordinated intelligence · Governed execution</p>
        <h2 id="hero-title">One growth operating layer above your existing systems</h2>
        <p>Growth OS reads authorized context from CRM, CDP, commerce and service platforms, lets five domain
          agents assess each customer signal together, and executes only what the deterministic policy gateway
          allows. Systems of record stay authoritative; people approve what matters.</p>
      </div>
      <div className="hero-actions">
        <button className="button primary" disabled={busy} onClick={runDemo}><Play size={15}/>Run cross-domain demo</button>
        <span className="hint">Nine synthetic customer stories · simulation adapter only</span>
      </div>
    </section>
    {!data.workflows.length && <Panel title="Start here" subtitle="No signals yet in this synthetic workspace">
      <Empty>Run the cross-domain demo. It sends real signals through ingest, domain assessment, policy, approval and
        the simulation adapter, then records synthetic outcomes for measurement.</Empty>
    </Panel>}
    <section className="metrics" aria-label="Enterprise metrics">
      <Metric name="Signals processed" value={sum(ops?.signals)} detail={`${ops?.deduplicatedSignals ?? 0} duplicates absorbed`}/>
      <Metric name="Governed actions executed" value={ops?.actions.ACCEPTED ?? 0} detail="Receipts from the simulation adapter" tone="green"/>
      <Metric name="Awaiting approval" value={ops?.workflows.APPROVAL_PENDING ?? 0} detail="Human decision required" tone="violet"/>
      <Metric name="Customer protections" value={ops?.actions.SUPPRESSED ?? 0} detail="Actions suppressed by policy" tone="amber"/>
      <Metric name="Attributed revenue" value={money(revenue)} detail="Synthetic · attributed, not incremental"/>
    </section>
    <Panel title="Five domains, one decision" subtitle="Service and Commerce assess constraints first; growth domains propose within them">
      <div className="domain-grid">{DOMAINS.map(d => {
        const counts = ops?.domains?.[d.name]?.actions ?? {};
        const Icon = d.icon;
        return <button key={d.name} className={`domain-card ${d.color}`} onClick={() => navigate(d.name)}
          aria-label={`Open ${d.name} workspace`}>
          <span className="domain-icon"><Icon size={18} aria-hidden/></span>
          <strong>{d.name}</strong>
          <span className="domain-mission">{d.mission}</span>
          <span className="domain-stats">
            <span><b>{counts.ACCEPTED ?? 0}</b> executed</span>
            <span><b>{counts.SUPPRESSED ?? 0}</b> suppressed</span>
            <span><b>{counts.AWAITING_APPROVAL ?? 0}</b> approval</span>
          </span>
        </button>;
      })}</div>
    </Panel>
    <div className="two-col">
      <Panel title="Customer lifecycle coverage" subtitle="Signals by journey stage">
        <ol className="stage-list">{STAGES.map(stage => {
          const count = data.workflows.filter(w => w.explanation.lifecycleStage === stage).length;
          return <li key={stage}><span>{stage}</span><b>{count}</b></li>;
        })}</ol>
        <p className="footnote">Fulfillment and onboarding signals are roadmap; no synthetic signal exists for them yet.</p>
      </Panel>
      <Panel title="Policy and execution health" subtitle="Live controls for this tenant">
        <dl className="facts">
          <dt>Execution authority</dt><dd>Deterministic policy gateway</dd>
          <dt>Tenant execution</dt><dd>{data.tenant?.killSwitch ? <StateBadge state="SUPPRESSED"/> : 'Active'}</dd>
          <dt>Simulated execution</dt><dd>{data.tenant?.simulationEnabled ? 'Enabled (synthetic adapter)' : 'Off · dry run'}</dd>
          <dt>Live customer actions</dt><dd>Disabled</dd>
          <dt>Needs operator review</dt><dd>{failed ? <button className="link" onClick={() => navigate('Workflows')}>{failed} workflow(s)</button> : 'None'}</dd>
          <dt>Outbox pending</dt><dd>{data.tenant?.execution === 'inline' ? 'Not used by the inline developer runner' : ops?.outboxPending ?? 0}</dd>
        </dl>
      </Panel>
    </div>
    <Panel title="Recent decisions" subtitle="What happened, and why" actions={
      <button className="button subtle" onClick={() => navigate('Workflows')}>All workflows<ArrowRight size={14}/></button>}>
      {data.workflows.length ? <ul className="decision-list">{data.workflows.slice(0, 8).map(w =>
        <li key={w.workflowId}>
          <div><strong>{w.explanation.title}</strong> · {w.customerRef}
            <div className="chips">{w.explanation.domainsEngaged.map(d => <DomainChip key={d} name={d}/>)}</div></div>
          <p>{w.explanation.headline}</p>
          <div className="row-end"><StateBadge state={w.state}/>
            <button className="button subtle" onClick={() => open(w.workflowId)} aria-label={`Inspect ${w.customerRef} ${w.explanation.title}`}>Inspect</button></div>
        </li>)}</ul> : <Empty>No decisions yet.</Empty>}
    </Panel>
    <p className="footnote"><ShieldCheck size={13} aria-hidden/> All customers, context and outcomes in this workspace are synthetic.
      Nothing here is realized business performance.</p>
  </>;
}
