import {useCallback, useEffect, useState} from 'react';
import type {Api} from '../lib/api';
import {label, percent} from '../lib/format';
import type {IncrementalValue, TrustExperiment, ValueReport} from '../lib/types';
import {Badge, DomainChip, Empty, Metric, Panel} from './ui';

const cash = (v: number | null | undefined, currency: string) => v == null ? '—'
  : new Intl.NumberFormat('en-US', {style: 'currency', currency, minimumFractionDigits: 2,
    maximumFractionDigits: Math.abs(v) < 1 ? 4 : 2}).format(v);
const ratio = (v: number | null | undefined) => v == null ? 'unbounded' : `${Math.round(v * 100)}%`;

/** A range bar on a shared axis with zero marked: where the interval sits, not a point estimate. */
function RangeBar({low, high, min, max, name}: {low: number; high: number; min: number; max: number; name: string}) {
  const x = (v: number) => `${((Math.min(Math.max(v, min), max) - min) / (max - min)) * 100}%`;
  return <div className="range-bar" role="img" aria-label={name}>
    <span className="range-zero" style={{left: x(0)}}/>
    <span className={low > 0 ? 'range-fill positive' : 'range-fill'} style={{left: x(low), width: `calc(${x(high)} - ${x(low)})`}}/>
  </div>;
}

function Incremental({e, currency}: {e: IncrementalValue; currency: string}) {
  const sample = e.experimentId.endsWith('mature-sample');
  return <article className="connector-row value-card">
    <div className="row"><strong>{label(e.purpose)}</strong>
      <span className="chips">{sample && <Badge tone="amber">Synthetic mature sample</Badge>}
        <Badge tone={e.estimable ? 'green' : 'gray'}>{e.estimable ? 'Experimental estimate' : 'Not estimable'}</Badge></span></div>
    <p className="hint"><code>{e.experimentId}</code></p>
    {!e.estimable ? <p>{e.reason}</p> : <>
      <dl className="facts compact">
        <dt>Lift (95% interval)</dt><dd>{percent(e.absoluteLift)} · {percent(e.liftInterval95![0])} to {percent(e.liftInterval95![1])}</dd>
        <dt>Incremental conversions</dt><dd>{e.incrementalConversions![0]} to {e.incrementalConversions![1]} of {e.treatedCustomers} treated</dd>
        <dt>AI cost of treatment</dt><dd>{cash(e.aiCostOfTreatment, currency)}<div className="hint">{e.aiCostBasis}</div></dd>
        <dt>Cost per incremental conversion</dt><dd>{cash(e.costPerIncrementalConversion![0], currency)} to {e.costPerIncrementalConversion![1] == null ? 'unbounded' : cash(e.costPerIncrementalConversion![1], currency)}</dd>
        <dt>Incremental margin</dt><dd>{cash(e.incrementalMargin![0], currency)} to {cash(e.incrementalMargin![1], currency)}</dd>
        <dt>Return on AI cost</dt><dd>{ratio(e.roi![0])} to {ratio(e.roi![1])}</dd>
      </dl>
      <RangeBar name={`Lift interval ${percent(e.liftInterval95![0])} to ${percent(e.liftInterval95![1])}, zero marked`}
        low={e.liftInterval95![0]} high={e.liftInterval95![1]} min={Math.min(-0.05, e.liftInterval95![0])} max={Math.max(0.15, e.liftInterval95![1])}/>
      <p className="hint">{e.liftDistinguishableFromZero ? 'The whole interval is above zero.' : 'The interval includes zero: the AI may have had no effect.'} Margin, not revenue, is used for return.</p>
    </>}
  </article>;
}

const TRUST_KINDS = [['escalation_requested', 'Asked for a person'], ['complaint', 'Complaints'], ['opt_out', 'Opt-outs']] as const;

function TrustCell({k}: {k: TrustExperiment['kinds'][keyof TrustExperiment['kinds']]}) {
  const r = (x: {rate: number | null; n: number}) => x.n ? percent(x.rate, 1) : '—';
  return <>
    <span>{r(k.treatment)} treated · {r(k.control)} holdout</span>
    {k.harmSignal && <> <Badge tone="red">Harm signal</Badge></>}
    <div className="hint">{k.treatment.customers} of {k.treatment.n} · {k.control.customers} of {k.control.n}</div>
  </>;
}

/** What AI decisions cost, and what that bought, from randomized holdouts only (ADR-018). */
export function Value({api, onError}: {api: Api; onError: (m: string) => void}) {
  const [report, setReport] = useState<ValueReport | null>(null);
  const load = useCallback(() => api<ValueReport>('v2/value').then(setReport)
    .catch(e => onError(e instanceof Error ? e.message : 'VALUE_FAILED')), [api, onError]);
  useEffect(() => { void load(); }, [load]);
  if (!report) return <Panel title="Value"><Empty>Loading value…</Empty></Panel>;
  const c = report.currency, u = report.unitCosts, t = report.totals, h = report.humanBaseline;
  return <>
    <p className="notice" role="note">{report.pricing.note} {report.pricing.tokenNote} {report.disclaimer}</p>
    <section className="metrics" aria-label="AI unit costs">
      <Metric name="AI cost" value={cash(t.aiCost, c)} detail={`${t.meteredModelCalls} metered model calls`}/>
      <Metric name="Cost per decision" value={cash(u.perDecision, c)} detail={`${t.decisions} decisions`}/>
      <Metric name="Cost per executed action" value={cash(u.perExecutedAction, c)} detail={`${t.executedActions} actions · ${t.approvedActions} approved by a person`}/>
      <Metric name="Cost per attributed conversion" value={cash(u.perAttributedConversion, c)} detail="Attributed, not causal" tone="amber"/>
    </section>
    <Panel title="Incremental value" subtitle="Cost per incremental conversion and return are shown only from randomized holdouts with closed windows, and only as ranges.">
      <div className="connector-grid">{[...report.incremental].sort((a, b) => Number(b.estimable) - Number(a.estimable)).map(e => <Incremental key={e.experimentId} e={e} currency={c}/>)}</div>
      <p className="hint">{u.attributedNote}</p>
    </Panel>
    <div className="two-col">
      <Panel title="Cost by model" subtitle="Metered tokens, latency and cost for each model profile in use.">
        {report.models.length ? <table className="responsive"><thead><tr><th>Model</th><th>Calls</th><th>Tokens in / out</th><th>Latency</th><th>Cost</th></tr></thead>
          <tbody>{report.models.map(m => <tr key={m.profileId}>
            <td data-label="Model">{m.label}{m.simulated && <> <Badge tone="amber">Simulated</Badge></>}<div className="hint">{m.uses.join(', ')}</div></td>
            <td data-label="Calls">{m.calls}{m.fallbacks ? <div className="hint">{m.fallbacks} fell back</div> : null}</td>
            <td data-label="Tokens">{m.inputTokens.toLocaleString()} / {m.outputTokens.toLocaleString()}
              <div className="hint">{m.estimatedTokenShare === 1 ? 'estimated' : m.estimatedTokenShare === 0 ? 'provider reported' : `${percent(m.estimatedTokenShare, 0)} estimated`}</div></td>
            <td data-label="Latency">{m.meanLatencyMs < 1 ? '<1' : m.meanLatencyMs} ms</td>
            <td data-label="Cost">{m.unpricedCalls === m.calls ? 'No price declared' : cash(m.cost, m.currency)}</td></tr>)}</tbody></table>
          : <Empty>No model calls metered yet. The built-in baseline has no model cost.</Empty>}
      </Panel>
      <Panel title="Manual-handling comparison" subtitle="Handling cost of the executed actions if a person did each one.">
        <table className="responsive"><thead><tr><th>Domain</th><th>Actions</th><th>Per action</th><th>Manual cost</th></tr></thead>
          <tbody>{Object.entries(h.byDomain).map(([d, v]) => <tr key={d}>
            <td data-label="Domain"><DomainChip name={d}/></td><td data-label="Actions">{v.actions}</td>
            <td data-label="Per action">{cash(v.unitCost, c)}</td><td data-label="Manual cost">{cash(v.cost, c)}</td></tr>)}</tbody></table>
        <dl className="facts compact"><dt>Manual handling</dt><dd>{cash(h.manualCost, c)}</dd><dt>AI cost</dt><dd>{cash(h.aiCost, c)}</dd></dl>
        <p className="hint">{h.note}</p>
      </Panel>
    </div>
    <Panel title="Customer trust" subtitle="Escalations, complaints and opt-outs after AI contact, against the holdout. Efficiency never offsets harm.">
      <p className="chips">{report.trust.harmSignals
        ? <Badge tone="red">{report.trust.harmSignals} experiment(s) with a harm signal</Badge>
        : <Badge tone="green">No harm signal</Badge>}</p>
      {report.trust.experiments.length ? <table className="responsive"><thead><tr><th scope="col">Experiment</th>
        {TRUST_KINDS.map(([, name]) => <th key={name} scope="col">{name}</th>)}</tr></thead>
        <tbody>{report.trust.experiments.map(e => <tr key={e.experimentId}>
          <td data-label="Experiment"><strong>{label(e.purpose)}</strong><div className="hint">{label(e.evidenceLevel)}</div></td>
          {TRUST_KINDS.map(([kind, name]) => <td key={kind} data-label={name}><TrustCell k={e.kinds[kind]}/></td>)}</tr>)}</tbody></table>
        : <Empty>No experiments yet.</Empty>}
      <p className="hint">{report.trust.note}</p>
    </Panel>
  </>;
}
