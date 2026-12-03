import type {Workspace} from '../lib/api';
import type {Cohort} from '../lib/types';
import {label, money, percent, sum} from '../lib/format';
import {Badge, Empty, Metric, Panel} from './ui';

const EVIDENCE: Record<string, [string, string]> = {
  experimental_estimate: ['green', 'Experimental estimate'],
  insufficient_sample: ['amber', 'Insufficient sample'],
  not_randomized: ['gray', 'Not randomized'],
};

const interval = (c: Cohort) => c.interval95 ? `${percent(c.interval95[0])} – ${percent(c.interval95[1])}` : '—';

export function Measurement({data}: {data: Workspace}) {
  const m = data.measurement;
  const ops = data.operations;
  return <>
    <section className="metrics" aria-label="Operational metrics">
      <Metric name="Signals processed" value={sum(ops?.signals)} detail="Distinct workflows"/>
      <Metric name="Duplicates absorbed" value={ops?.deduplicatedSignals ?? 0} detail="No duplicate actions created"/>
      <Metric name="Workflows completed" value={ops?.workflows.COMPLETED ?? 0} detail="At least one action executed" tone="green"/>
      <Metric name="Failures needing review" value={ops?.workflows.FAILED_REVIEW ?? 0} detail="Reconcile then replay" tone="red"/>
    </section>
    <Panel title="Business outcome measurement" subtitle={`North star: ${m?.northStar ?? 'Incremental contribution margin per eligible customer'}`}>
      <p className="notice">{m?.disclaimer}</p>
      {m?.experiments.length ? <table className="responsive">
        <thead><tr><th scope="col">Experiment</th><th scope="col">Eligible</th><th scope="col">Treatment</th><th scope="col">Control</th>
          <th scope="col">Lift (95% interval)</th><th scope="col">Attributed revenue</th><th scope="col">Incremental margin / customer</th><th scope="col">Evidence</th></tr></thead>
        <tbody>{m.experiments.map(e => {
          const [tone, text] = EVIDENCE[e.evidenceLevel];
          const t = e.cohorts.treatment, c = e.cohorts.control;
          return <tr key={e.experimentId}>
            <td data-label="Experiment"><strong>{label(e.purpose)}</strong><div className="hint">{e.policyVersion} · outcomes: {e.outcomeKinds.map(label).join(', ')}</div></td>
            <td data-label="Eligible">{e.eligiblePopulation}<div className="hint">{e.exposures} exposures</div></td>
            <td data-label="Treatment">{t.conversions}/{t.n} · {percent(t.conversionRate)}<div className="hint">{interval(t)}</div></td>
            <td data-label="Control">{c.n ? `${c.conversions}/${c.n} · ${percent(c.conversionRate)}` : 'none'}<div className="hint">{c.n ? interval(c) : ''}</div></td>
            <td data-label="Lift">{e.absoluteLift == null ? '—' : percent(e.absoluteLift)}
              <div className="hint">{e.conservative95Interval ? `${percent(e.conservative95Interval[0])} to ${percent(e.conservative95Interval[1])}` : ''}</div></td>
            <td data-label="Attributed revenue">{money(t.attributedRevenueByCurrency)}</td>
            <td data-label="Incremental margin">{e.incrementalMarginPerEligibleCustomer ? money(e.incrementalMarginPerEligibleCustomer) : 'Not estimable'}</td>
            <td data-label="Evidence"><Badge tone={tone}>{text}</Badge><div className="hint">{e.interpretation}</div></td>
          </tr>;
        })}</tbody></table> : <Empty>No experiment assignments yet.</Empty>}
      <p className="footnote">Incremental figures require randomized control groups of at least {m?.minimumArmSize ?? 100} customers per arm
        and complete observation windows. The demo tenant uses a zero holdout, so it shows attributed outcomes only.</p>
    </Panel>
    <div className="two-col">
      <Panel title="Action outcomes" subtitle="Operational result of every governed action">
        <ul className="reason-list">{Object.entries(ops?.actions ?? {}).map(([state, n]) => <li key={state}><b>{n}</b><div><strong>{label(state)}</strong></div></li>)}</ul>
      </Panel>
      <Panel title="Signals by type" subtitle="Inbound commercial and customer signals">
        <ul className="reason-list">{Object.entries(ops?.signals ?? {}).map(([signal, n]) => <li key={signal}><b>{n}</b><div>
          <strong>{data.catalog?.signals[signal]?.title ?? label(signal)}</strong><p>{data.catalog?.signals[signal]?.outcome}</p></div></li>)}</ul>
      </Panel>
    </div>
  </>;
}
