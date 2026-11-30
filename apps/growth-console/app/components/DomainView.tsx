import {useEffect, useState} from 'react';
import type {Api, Workspace} from '../lib/api';
import type {AdPerformance} from '../lib/types';
import type {DomainInfo} from '../lib/domains';
import {label, money, percent} from '../lib/format';
import {Badge, Empty, Metric, Panel, StateBadge} from './ui';
import {AdvertisingFocus, CommerceFocus, MarketingFocus, SalesFocus, ServiceFocus} from './DomainPanels';
import {BarList} from './charts';
import {nameOf} from '../lib/people';

const TARGET_ROAS = 1.5;

const PROVIDER_LABEL: Record<string, string> = {google_ads: 'Google Ads', meta: 'Meta', linkedin: 'LinkedIn',
  synthetic: 'Synthetic reporting'};

function MediaPerformance({api, onEvidence}: {api: Api; onEvidence: (p: AdPerformance) => void}) {
  const [providers, setProviders] = useState<string[]>([]);
  const [provider, setProvider] = useState('');
  const [report, setReport] = useState<AdPerformance | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let live = true;
    api<{reportingProviders: string[]}>('v2/connectors').then(v => {
      if (!live) return;
      setProviders(v.reportingProviders); setProvider(p => p || v.reportingProviders[0] || '');
    }).catch(() => { if (live) setProviders([]); });
    return () => { live = false; };
  }, [api]);
  async function load() {
    const day = (offset: number) => new Date(Date.now() - offset * 86400000).toISOString().slice(0, 10);
    try {
      const value = await api<AdPerformance>(`v2/advertising/performance?provider=${provider}&level=campaign&since=${day(14)}&until=${day(1)}`);
      setReport(value); onEvidence(value); setError('');
    } catch (e) { setError(e instanceof Error ? label(e.message) : 'report failed'); }
  }
  const byEntity = new Map<string, {name: string; currency: string; spend: number; clicks: number; impressions: number; conversions: number; value: number}>();
  for (const r of report?.rows ?? []) {
    const k = `${r.entityRef}|${r.currency}`;
    const e = byEntity.get(k) ?? {name: r.entityName ?? r.entityRef, currency: r.currency, spend: 0, clicks: 0, impressions: 0, conversions: 0, value: 0};
    e.spend += Number(r.spend); e.clicks += r.clicks; e.impressions += r.impressions;
    e.conversions += Number(r.conversions); e.value += Number(r.conversionValue ?? 0);
    byEntity.set(k, e);
  }
  return <Panel title="Media performance (read-only)" subtitle="Normalized provider reporting, last 14 days. No mutation endpoint exists."
    actions={<>
      {providers.length > 0 && <><label htmlFor="report-provider" className="sr-only">Reporting provider</label>
        <select id="report-provider" value={provider} onChange={e => setProvider(e.target.value)}>
          {providers.map(p => <option key={p} value={p}>{PROVIDER_LABEL[p] ?? p}</option>)}</select></>}
      <button className="button subtle" disabled={!provider} onClick={load}>Load reporting</button></>}>
    {error && <p className="inline-error" role="alert">{error}</p>}
    {!providers.length && <Empty>No reporting provider is configured for this tenant.</Empty>}
    {report ? <>
      {report.dataClassification === 'synthetic' && <p className="notice">Synthetic reporting for development. Not real media performance.</p>}
      <table className="responsive"><thead><tr><th scope="col">Campaign</th><th scope="col">Spend</th><th scope="col">Clicks</th>
        <th scope="col">CTR</th><th scope="col">Conversions</th><th scope="col">Cost / conversion</th><th scope="col">Conversion value</th><th scope="col">ROAS</th></tr></thead>
        <tbody>{[...byEntity.values()].map(e => <tr key={e.name + e.currency}>
          <td data-label="Campaign">{e.name}</td>
          <td data-label="Spend">{money({[e.currency]: e.spend})}</td>
          <td data-label="Clicks">{e.clicks}</td>
          <td data-label="CTR">{percent(e.impressions ? e.clicks / e.impressions : null, 2)}</td>
          <td data-label="Conversions">{e.conversions.toFixed(1)}</td>
          <td data-label="Cost / conversion">{e.conversions ? money({[e.currency]: e.spend / e.conversions}) : '—'}</td>
          <td data-label="Conversion value">{money({[e.currency]: e.value})}</td>
          <td data-label="ROAS">{e.spend ? `${(e.value / e.spend).toFixed(2)}x` : '—'}
            {e.spend && e.value / e.spend < TARGET_ROAS ? <div><Badge tone="amber">below {TARGET_ROAS}x target · review spend</Badge></div> : null}</td></tr>)}</tbody></table>
      <BarList label="Return on ad spend by campaign" format={v => `${v.toFixed(2)}x`} rows={[...byEntity.values()].map(e =>
        ({name: e.name, value: e.spend ? e.value / e.spend : 0, detail: `${e.name}: ${money({[e.currency]: e.value})} conversion value on ${money({[e.currency]: e.spend})} spend`}))}/>
      <p className="footnote">Efficiency flags are descriptive recommendations for a person to review. Growth OS has no endpoint that changes budgets, bids or targeting.</p>
      <p className="footnote">{report.rowCount} daily rows · attribution: {Object.entries(report.rows[0]?.attribution ?? {}).map(([k, v]) => `${k} ${v}`).join(' · ') || '—'}.
        Provider conversions use provider attribution and are not incremental.</p>
    </> : providers.length > 0 && <Empty>Load reporting to see normalized spend, clicks, conversions and value.</Empty>}
  </Panel>;
}

type BudgetResult = {allocations: {channel: string; proposedBudget: string}[]; reasonCodes: string[];
  interpretation: string; executionSupported: boolean};

const SAMPLE_CHANNELS = [{channel: 'paid_search', spend: 4000, conversions: 9, contribution: 5200},
  {channel: 'paid_social', spend: 3000, conversions: 4, contribution: 2600},
  {channel: 'display', spend: 1000, conversions: 1, contribution: 400}];

function BudgetDraft({api, evidence}: {api: Api; evidence: AdPerformance | null}) {
  const [result, setResult] = useState<BudgetResult | null>(null);
  const [error, setError] = useState('');
  const fromReport = evidence?.channelEvidence;
  async function draft() {
    try {
      setResult(await api<BudgetResult>('v2/advertising/budget-drafts', 'POST', {
        currency: fromReport?.currency ?? 'USD', totalBudget: 10000,
        // Observations are reported clicks (sessions observed), not report rows.
        observations: evidence?.channels.reduce((n, c) => n + c.clicks, 0) ?? 40,
        channels: fromReport && evidence?.channels.length ? evidence.channels.map(c => ({channel: c.channel,
          spend: c.spend, conversions: c.conversions, contribution: c.contribution})) : SAMPLE_CHANNELS,
      }));
      setError('');
    } catch (e) { setError(e instanceof Error ? label(e.message) : 'draft failed'); }
  }
  return <Panel title="Media budget draft" subtitle={fromReport ? `Descriptive allocation from loaded ${PROVIDER_LABEL[evidence?.provider ?? ''] ?? ''} evidence · no spend authority`
    : 'Descriptive allocation from sample channel evidence · no spend authority'}
    actions={<button className="button subtle" onClick={draft}>Draft allocation</button>}>
    {error && <p className="inline-error" role="alert">{error}</p>}
    {result ? <>
      <table><thead><tr><th scope="col">Channel</th><th scope="col">Proposed budget</th></tr></thead>
        <tbody>{result.allocations.map(a => <tr key={a.channel}><td>{label(a.channel)}</td><td>{a.proposedBudget}</td></tr>)}</tbody></table>
      <p className="footnote">{label(result.reasonCodes[0])}. {result.interpretation} Execution supported: no.
        {fromReport && ' Contribution is approximated by reported conversion value; no margin model is applied.'}</p>
    </> : <Empty>Generates a recommendation only. There is no endpoint that changes media spend.</Empty>}
  </Panel>;
}

export function DomainView({info, data, api, open}: {info: DomainInfo; data: Workspace; api: Api; open: (id: string) => void}) {
  const [evidence, setEvidence] = useState<AdPerformance | null>(null);
  const ops = data.operations?.domains?.[info.name];
  const counts = ops?.actions ?? {};
  const all = data.workflows.flatMap(w => w.explanation.actions
    .filter(a => a.domain === info.name).map(a => ({w, a})));
  const rows = all.filter(r => !r.w.customerRef.startsWith('cohort-'));
  const cohortRows = all.length - rows.length;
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
    {info.name === 'Marketing' && <MarketingFocus data={data}/>}
    {info.name === 'Advertising' && <AdvertisingFocus data={data} open={open}/>}
    {info.name === 'Sales' && <SalesFocus data={data} api={api} open={open}/>}
    {info.name === 'Commerce' && <CommerceFocus data={data} open={open}/>}
    {info.name === 'Service' && <ServiceFocus data={data} open={open}/>}
    <Panel title={`${info.name} opportunities and decisions`} subtitle={`Every recommendation this domain made for named customers, with the policy result${cohortRows ? ` (plus ${cohortRows} experiment cohort decisions)` : ''}`}>
      {rows.length ? <table className="responsive">
        <thead><tr><th scope="col">Signal</th><th scope="col">Customer</th><th scope="col">Recommendation</th><th scope="col">Decision</th><th scope="col">Why</th><th scope="col"><span className="sr-only">Open</span></th></tr></thead>
        <tbody>{rows.map(({w, a}) => <tr key={w.workflowId + a.domain}>
          <td data-label="Signal">{w.explanation.title}</td>
          <td data-label="Customer">{nameOf(data, w.customerRef)}</td>
          <td data-label="Recommendation">{a.action}{a.rationale.length > 0 && <div className="hint">{a.rationale.join(' · ')}</div>}</td>
          <td data-label="Decision"><StateBadge state={w.actions.find(x => x.domain === a.domain)?.state ?? ''}/></td>
          <td data-label="Why">{a.why[0]?.explanation ?? '—'}</td>
          <td><button className="button subtle" onClick={() => open(w.workflowId)} aria-label={`Inspect ${nameOf(data, w.customerRef)} ${w.explanation.title}`}>Inspect</button></td>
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
    {info.name === 'Advertising' && <><MediaPerformance api={api} onEvidence={setEvidence}/><BudgetDraft api={api} evidence={evidence}/></>}
  </>;
}
