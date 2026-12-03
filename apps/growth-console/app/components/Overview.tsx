import {ArrowRight, Play, ShieldCheck} from 'lucide-react';
import type {Workspace} from '../lib/api';
import {DOMAINS} from '../lib/domains';
import {label, money, sum} from '../lib/format';
import {nameOf} from '../lib/people';
import {BarList} from './charts';
import {DomainChip, Empty, Metric, Panel, StateBadge} from './ui';

const STAGES = ['Awareness and acquisition', 'Consideration and engagement', 'Purchase and conversion',
  'Fulfillment and onboarding', 'Service and experience management', 'Retention, loyalty and expansion'];
const PROGRAMME: Record<string, string> = {
  cart_recovery: 'Cart recovery', commerce_personalization: 'Product interest & onboarding',
  lead_qualification: 'Lead qualification', service_recovery: 'Service recovery & retention',
  audience_activation: 'Audience activation',
};
const PEOPLE_TOOLS = new Set(['create_seller_task', 'create_service_recovery_task']);

export function Overview({data, busy, runDemo, open, navigate, openCustomer}: {
  data: Workspace; busy: boolean; runDemo: () => void; open: (id: string) => void;
  navigate: (view: string) => void; openCustomer: (ref: string) => void;
}) {
  const ops = data.operations;
  const flows = data.workflows;
  const actions = flows.flatMap(w => w.actions);
  const assessments = flows.reduce((n, w) => n + (w.decision?.agents.length ?? 0), 0);
  const modelVersion = flows.find(w => w.decision?.agents.length)?.decision?.agents[0]?.modelVersion ?? '';
  const advisor = modelVersion.startsWith('foundry') ? 'Microsoft Foundry model deployment'
    : modelVersion.startsWith('deterministic') ? 'Deterministic baseline (no model configured)' : 'Configured model gateway';
  const crossDomain = flows.filter(w => w.explanation.domainsEngaged.length >= 2).length;
  const needsHuman = flows.filter(w => w.explanation.approvalRequired).length;
  const routed = actions.filter(a => a.state === 'ACCEPTED' && PEOPLE_TOOLS.has(a.tool)).length;
  const suppressed = actions.filter(a => a.state === 'SUPPRESSED').length;
  const revenue: Record<string, number> = {};
  for (const e of data.measurement?.experiments ?? [])
    for (const [currency, amount] of Object.entries(e.cohorts.treatment.attributedRevenueByCurrency))
      revenue[currency] = (revenue[currency] ?? 0) + amount;
  const stories = Array.from(new Map((data.directory?.customers ?? []).filter(c => c.story !== 'cohort')
    .map(c => [c.story, c])).values());
  return <>
    <section className="hero" aria-labelledby="hero-title">
      <div>
        <p className="eyebrow">Rules you can trust · Reasoning that scales · People in control</p>
        <h2 id="hero-title">One growth operating layer above your existing systems</h2>
        <p>Growth OS reads authorized context from CRM, CDP, commerce and service platforms, lets four domain agents
          assess each customer signal together, and executes only what deterministic policy allows. Systems of record
          stay authoritative; people approve what matters.</p>
      </div>
      <div className="hero-actions">
        <button className="button primary" disabled={busy} onClick={runDemo}><Play size={15}/>
          {busy ? 'Seeding synthetic enterprise…' : 'Run cross-domain demo'}</button>
        <span className="hint">{data.directory ? data.directory.company : 'Synthetic data'} · simulation adapter only</span>
      </div>
    </section>
    {!flows.length && <Panel title="Start here" subtitle="No signals yet in this synthetic workspace">
      <Empty>Run the cross-domain demo. It sends real signals for fourteen customer stories and a 240-customer
        experiment cohort through domain assessment, policy, approval and execution, then records synthetic outcomes.</Empty>
    </Panel>}
    <Panel title="How Growth OS decides" subtitle="Rules, AI reasoning, orchestration and people, counted from this workspace">
      <div className="pillars">
        <article className="pillar rules"><span className="kicker">Deterministic rules</span>
          <strong>{actions.length}</strong><h3>actions checked against 12 policy controls</h3>
          <p>Consent, purpose, service severity, order, inventory, price, frequency, approval and kill switches.
            {' '}{suppressed} actions were suppressed to protect customers or the business.</p></article>
        <article className="pillar ai"><span className="kicker">AI agent reasoning</span>
          <strong>{assessments}</strong><h3>domain assessments</h3>
          <p>Four specialist agents interpret each signal. Advice source: {advisor}. Advice is validated and can
            never authorize an action.</p></article>
        <article className="pillar orchestration"><span className="kicker">Orchestration</span>
          <strong>{crossDomain}</strong><h3>of {flows.length} signals coordinated across domains</h3>
          <p>Service and Commerce constraints shape Marketing and Sales decisions in one durable workflow.</p></article>
        <article className="pillar people"><span className="kicker">People</span>
          <strong>{needsHuman + routed}</strong><h3>decisions and tasks for people</h3>
          <p>{needsHuman} required a human approval; {routed} seller and service tasks were routed with context attached.</p></article>
      </div>
      {flows.length > 0 && <p className="capacity">Policy settled {flows.length - needsHuman} of {flows.length} signals
        automatically (executed, suppressed or withheld for measurement). Only {needsHuman} needed a human decision, so
        teams spend their time on judgment, relationships and recovery rather than triage.</p>}
    </Panel>
    <section className="metrics" aria-label="Enterprise metrics">
      <Metric name="Signals processed" value={sum(ops?.signals)} detail={`${ops?.deduplicatedSignals ?? 0} duplicates absorbed`}/>
      <Metric name="Governed actions executed" value={ops?.actions.ACCEPTED ?? 0} detail="Receipts from the simulation adapter" tone="green"/>
      <Metric name="Awaiting approval" value={ops?.workflows.APPROVAL_PENDING ?? 0} detail="Human decision required" tone="violet"/>
      <Metric name="Customer protections" value={ops?.actions.SUPPRESSED ?? 0} detail="Actions suppressed by policy" tone="amber"/>
      <Metric name="Attributed revenue" value={money(revenue)} detail="Synthetic · attributed, not incremental"/>
    </section>
    <Panel title="Four domains, one decision" subtitle="Each domain has its own job; they decide together">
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
            {d.name === 'Commerce' && <span><b>{data.agentRequests.length}</b> agent requests</span>}
          </span>
        </button>;
      })}</div>
    </Panel>
    <div className="two-col">
      <Panel title="Customer lifecycle coverage" subtitle="Signals by journey stage">
        <BarList label="Signals by lifecycle stage" rows={STAGES.map(stage =>
          ({name: stage, value: flows.filter(w => w.explanation.lifecycleStage === stage).length}))}/>
      </Panel>
      <Panel title="Outcomes by programme" subtitle="Customers with an observed outcome (synthetic, attributed)">
        <BarList label="Converted customers by programme" rows={(data.measurement?.experiments ?? []).map(e => ({
          name: PROGRAMME[e.purpose] ?? label(e.purpose), value: e.cohorts.treatment.conversions + e.cohorts.control.conversions,
          detail: `${e.cohorts.treatment.conversions} treatment and ${e.cohorts.control.conversions} control customers converted; ${money(e.cohorts.treatment.attributedRevenueByCurrency)} attributed (treatment)`}))}/>
        <p className="footnote"><button className="link" onClick={() => navigate('Measurement')}>Measurement</button> explains which results are experimental and which are only attributed.</p>
      </Panel>
    </div>
    {stories.length > 0 && <Panel title="Scenario library" subtitle={`${stories.length} named customer stories in ${data.directory?.company}`}>
      <div className="story-grid">{stories.map(s => {
        const latest = flows.find(w => w.customerRef === s.customerRef);
        return <article key={s.story} className="story-card">
          <div className="row"><strong>{s.storyTitle}</strong>{latest && <StateBadge state={latest.state}/>}</div>
          <span className="hint">{s.name}{s.role ? ` · ${s.role}` : ''} · {s.lifecycle}</span>
          <p>{s.demonstrates}</p>
          <div className="row-end">
            <button className="button subtle" onClick={() => openCustomer(s.customerRef)} aria-label={`Journey for ${s.name}`}>Journey</button>
            {latest && <button className="button subtle" onClick={() => open(latest.workflowId)} aria-label={`Inspect ${s.name} ${latest.explanation.title}`}>Inspect</button>}
          </div>
        </article>;
      })}</div>
    </Panel>}
    <Panel title="Recent decisions" subtitle="What happened, and why" actions={
      <button className="button subtle" onClick={() => navigate('Workflows')}>All workflows<ArrowRight size={14}/></button>}>
      {flows.length ? <ul className="decision-list">{flows.filter(w => !w.customerRef.startsWith('cohort-')).slice(0, 8).map(w =>
        <li key={w.workflowId}>
          <div><strong>{w.explanation.title}</strong> · {nameOf(data, w.customerRef)}
            <div className="chips">{w.explanation.domainsEngaged.map(d => <DomainChip key={d} name={d}/>)}</div></div>
          <p>{w.explanation.headline}</p>
          <div className="row-end"><StateBadge state={w.state}/>
            <button className="button subtle" onClick={() => open(w.workflowId)} aria-label={`Inspect ${nameOf(data, w.customerRef)} ${w.explanation.title}`}>Inspect</button></div>
        </li>)}</ul> : <Empty>No decisions yet.</Empty>}
    </Panel>
    <p className="footnote"><ShieldCheck size={13} aria-hidden/> All customers, companies, products, context and outcomes in this
      workspace are synthetic. Nothing here is realized business performance.</p>
  </>;
}
