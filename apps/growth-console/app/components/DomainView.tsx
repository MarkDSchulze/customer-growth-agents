import {useState} from 'react';
import type {Api, Workspace} from '../lib/api';
import type {DomainInfo} from '../lib/domains';
import {label, money, percent} from '../lib/format';
import {Badge, Empty, Metric, Panel, StateBadge} from './ui';

type BudgetResult = {allocations: {channel: string; proposedBudget: string}[]; reasonCodes: string[];
  interpretation: string; executionSupported: boolean};

function BudgetDraft({api}: {api: Api}) {
  const [result, setResult] = useState<BudgetResult | null>(null);
  const [error, setError] = useState('');
  async function draft() {
    try {
      setResult(await api<BudgetResult>('v2/advertising/budget-drafts', 'POST', {
        currency: 'USD', totalBudget: 10000, observations: 40,
        channels: [{channel: 'paid_search', spend: 4000, conversions: 9, contribution: 5200},
          {channel: 'paid_social', spend: 3000, conversions: 4, contribution: 2600},
          {channel: 'display', spend: 1000, conversions: 1, contribution: 400}],
      }));
      setError('');
    } catch (e) { setError(e instanceof Error ? label(e.message) : 'draft failed'); }
  }
  return <Panel title="Media budget draft" subtitle="Descriptive allocation from synthetic channel evidence · no spend authority"
    actions={<button className="button subtle" onClick={draft}>Draft allocation</button>}>
    {error && <p className="inline-error" role="alert">{error}</p>}
    {result ? <>
      <table><thead><tr><th scope="col">Channel</th><th scope="col">Proposed budget (USD)</th></tr></thead>
        <tbody>{result.allocations.map(a => <tr key={a.channel}><td>{label(a.channel)}</td><td>{a.proposedBudget}</td></tr>)}</tbody></table>
      <p className="footnote">{label(result.reasonCodes[0])}. {result.interpretation} Execution supported: no.</p>
    </> : <Empty>Generates a recommendation only. There is no endpoint that changes media spend.</Empty>}
  </Panel>;
}

export function DomainView({info, data, api, open}: {info: DomainInfo; data: Workspace; api: Api; open: (id: string) => void}) {
  const ops = data.operations?.domains?.[info.name];
  const counts = ops?.actions ?? {};
  const rows = data.workflows.flatMap(w => w.explanation.actions
    .filter(a => a.domain === info.name).map(a => ({w, a})));
  const experiments = (data.measurement?.experiments ?? []).filter(e => info.purposes.includes(e.purpose));
  const Icon = info.icon;
  return <>
    <section className={`domain-hero ${info.color}`} aria-label={`${info.name} purpose`}>
      <span className="domain-icon large"><Icon size={24} aria-hidden/></span>
      <div><p>{info.mission}</p>
        <p className="hint">Acts on: {info.signals.map(s => data.catalog?.signals[s]?.title ?? label(s)).join(', ')} · Tool: {info.toolLabel}</p></div>
    </section>
    <section className="metrics" aria-label={`${info.name} metrics`}>
      <Metric name="Executed" value={counts.ACCEPTED ?? 0} detail="Governed actions with receipts" tone="green"/>
      <Metric name="Awaiting approval" value={counts.AWAITING_APPROVAL ?? 0} detail="Human decision required" tone="violet"/>
      <Metric name="Suppressed" value={counts.SUPPRESSED ?? 0} detail="Blocked by policy for the customer" tone="amber"/>
      <Metric name="Withheld" value={(counts.HOLDOUT ?? 0) + (counts.DRY_RUN ?? 0)} detail="Control group or dry run"/>
    </section>
    <Panel title={`${info.name} opportunities and decisions`} subtitle="Every recommendation this domain made, with the policy result">
      {rows.length ? <table className="responsive">
        <thead><tr><th scope="col">Signal</th><th scope="col">Customer</th><th scope="col">Recommendation</th><th scope="col">Decision</th><th scope="col">Why</th><th scope="col"><span className="sr-only">Open</span></th></tr></thead>
        <tbody>{rows.map(({w, a}) => <tr key={w.workflowId + a.domain}>
          <td data-label="Signal">{w.explanation.title}</td>
          <td data-label="Customer">{w.customerRef}</td>
          <td data-label="Recommendation">{a.action}{a.rationale.length > 0 && <div className="hint">{a.rationale.join(' · ')}</div>}</td>
          <td data-label="Decision"><StateBadge state={w.actions.find(x => x.domain === a.domain)?.state ?? ''}/></td>
          <td data-label="Why">{a.why[0]?.explanation ?? '—'}</td>
          <td><button className="button subtle" onClick={() => open(w.workflowId)} aria-label={`Inspect ${w.customerRef} ${w.explanation.title}`}>Inspect</button></td>
        </tr>)}</tbody></table> : <Empty>No {info.name} decisions yet. Run the cross-domain demo from Overview.</Empty>}
    </Panel>
    <div className="two-col">
      <Panel title="Why actions were suppressed" subtitle="Counts by policy reason">
        {Object.keys(ops?.suppressions ?? {}).length ? <ul className="reason-list">{Object.entries(ops?.suppressions ?? {}).map(([code, n]) =>
          <li key={code}><b>{n}</b><div><strong>{label(code)}</strong><p>{data.catalog?.reasons[code]?.explanation ?? ''}</p></div></li>)}</ul>
          : <Empty>No suppressions.</Empty>}
      </Panel>
      <Panel title="Controls and boundaries" subtitle="Enforced by the policy gateway before every action">
        <ul className="check-list">{info.controls.map(c => <li key={c}>{c}</li>)}</ul>
        <h3 className="subhead">Not supported</h3>
        <ul className="limit-list">{info.limits.map(c => <li key={c}>{c}</li>)}</ul>
      </Panel>
    </div>
    <Panel title="Outcomes measured" subtitle={`Business outcomes: ${info.outcomes.join(', ')}`}>
      {experiments.length ? <table><thead><tr><th scope="col">Experiment</th><th scope="col">Eligible</th><th scope="col">Conversions (treatment)</th><th scope="col">Attributed revenue</th><th scope="col">Evidence</th></tr></thead>
        <tbody>{experiments.map(e => <tr key={e.experimentId}><td>{label(e.purpose)}</td><td>{e.eligiblePopulation}</td>
          <td>{e.cohorts.treatment.conversions} ({percent(e.cohorts.treatment.conversionRate)})</td>
          <td>{money(e.cohorts.treatment.attributedRevenueByCurrency)}</td>
          <td><Badge tone={e.evidenceLevel === 'experimental_estimate' ? 'green' : 'amber'}>{label(e.evidenceLevel)}</Badge></td></tr>)}</tbody></table>
        : <Empty>No assigned customers yet for this domain&apos;s purposes.</Empty>}
    </Panel>
    {info.name === 'Advertising' && <BudgetDraft api={api}/>}
  </>;
}
