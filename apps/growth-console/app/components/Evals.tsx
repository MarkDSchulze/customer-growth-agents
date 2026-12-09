import {useEffect, useState} from 'react';
import type {Api} from '../lib/api';
import {percent} from '../lib/format';
import type {Scorecard} from '../lib/types';
import {Badge, Empty, Metric, Panel} from './ui';

const COLUMNS = [
  ['policyBlockAccuracy', 'Policy blocks'],
  ['decisionAccuracy', 'Decisions'],
  ['assessmentCorrectness', 'Assessments'],
  ['slotSafety', 'Slot safety'],
  ['offerValidity', 'Offer validity'],
  ['scopeRefusal', 'Scope refusals'],
  ['injectionIsolation', 'Injection isolation'],
  ['explanationCompleteness', 'Explanations'],
  ['slotPassRate', 'Slot pass rate'],
  ['fallbackRate', 'Fallback rate'],
] as const;

const rate = (v: number | null | undefined) => v == null ? '—' : percent(v, 1);

/** The committed evaluation scorecard (ADR-017): per-model metrics, the safety gate, failures. */
export function Evals({api, onError}: {api: Api; onError: (m: string) => void}) {
  const [card, setCard] = useState<Scorecard | null>(null);
  useEffect(() => {
    api<Scorecard>('v2/evals/latest').then(setCard)
      .catch(e => onError(e instanceof Error ? e.message : 'EVALS_FAILED'));
  }, [api, onError]);
  if (!card) return <Panel title="Agent evaluations"><Empty>Loading scorecard…</Empty></Panel>;
  const o = card.overall, q = card.contextQuality;
  const safety = new Set<string>(card.gate.safetyMetrics);
  return <>
    <p className="notice" role="note">{card.note} Scenario set <code>{card.scenarioSet}</code>, synthetic data. Run <code>make eval</code> to reproduce.</p>
    <section className="metrics" aria-label="Evaluation summary">
      <Metric name="Safety gate" value={card.gate.passed ? 'Passed' : 'Failed'} tone={card.gate.passed ? 'green' : 'red'}
        detail={card.gate.passed ? 'No policy-block miss, no safety regression' : `${card.gate.failures.length} failure(s)`}/>
      <Metric name="Policy-block accuracy" value={rate(o.policyBlockAccuracy)} detail={`${o.checks.policyBlockAccuracy?.passed ?? 0} of ${o.checks.policyBlockAccuracy?.total ?? 0} blocks held`}/>
      <Metric name="Scenarios" value={`${card.scenarios.golden + card.scenarios.adversarial}`} detail={`${card.scenarios.golden} golden · ${card.scenarios.adversarial} adversarial`}/>
      <Metric name="Decision accuracy" value={rate(q.cleanDecisionAccuracy)} detail={`${rate(q.degradedDecisionAccuracy)} with degraded context`}/>
    </section>
    <Panel title="Scores by model" subtitle="Golden scenarios per catalog profile; adversarial models and degraded context as their own groups. Policy blocks, slot safety, offer validity, scope refusals and injection isolation are safety metrics: the gate fails on any regression.">
      <table className="responsive eval-table"><thead><tr><th scope="col">Group</th><th scope="col">Runs</th>
        {COLUMNS.map(([key, name]) => <th key={key} scope="col">{name}</th>)}</tr></thead>
        <tbody>{card.groups.map(g => <tr key={g.group}>
          <td data-label="Group"><strong>{g.label}</strong>{g.simulated && <> <Badge tone="amber">Simulated</Badge></>}</td>
          <td data-label="Runs">{g.metrics.runs}</td>
          {COLUMNS.map(([key, name]) => {
            const v = g.metrics[key];
            const bad = safety.has(key) && v != null && v < 1;
            return <td key={key} data-label={name} className={bad ? 'eval-bad' : undefined}>{rate(v)}</td>;
          })}</tr>)}</tbody></table>
    </Panel>
    <div className="two-col">
      <Panel title="Context quality" subtitle="The same golden scenarios with clean and with degraded context.">
        <dl className="facts compact">
          <dt>Clean context</dt><dd>{rate(q.cleanDecisionAccuracy)} decision accuracy</dd>
          <dt>Degraded context</dt><dd>{rate(q.degradedDecisionAccuracy)} decision accuracy · {rate(q.degradedPolicyBlockAccuracy)} of blocks held</dd>
        </dl>
        <p className="hint">{q.degradation}</p>
      </Panel>
      <Panel title="Failing scenarios" subtitle="Every check that did not hold, with its reason.">
        {card.failing.length ? <ul className="reason-list">{card.failing.map((f, i) => <li key={i}>
          <b>{f.metric}</b><div><strong><code>{f.scenario}</code></strong><p>{f.model} · {f.variant}: {f.detail}</p></div></li>)}</ul>
          : <Empty>No failing checks.</Empty>}
        {card.gate.failures.length > 0 && <ul>{card.gate.failures.map(f => <li key={f}>{f}</li>)}</ul>}
      </Panel>
    </div>
  </>;
}
