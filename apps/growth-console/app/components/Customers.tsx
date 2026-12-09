import {useEffect, useState} from 'react';
import type {Api, Workspace} from '../lib/api';
import type {DataUse, Journey} from '../lib/types';
import {label, money, time} from '../lib/format';
import {DomainChip, Empty, Panel, StateBadge} from './ui';
import {nameOf} from '../lib/people';

export function Customers({data, api, customer, setCustomer, open, onError}: {
  data: Workspace; api: Api; customer: string; setCustomer: (ref: string) => void; open: (id: string) => void;
  onError: (message: string) => void;
}) {
  const [journey, setJourney] = useState<Journey | null>(null);
  const [use, setUse] = useState<DataUse | null>(null);
  const known = Array.from(new Set(data.workflows.map(w => w.customerRef)))
    .filter(ref => !ref.startsWith('cohort-') || ref === customer)
    .sort((a, b) => nameOf(data, a).localeCompare(nameOf(data, b)));
  const active = customer || known[0] || '';
  useEffect(() => {
    if (!active) return;
    let live = true;
    api<Journey>(`v2/customers/${encodeURIComponent(active)}/journey`)
      .then(value => { if (live) setJourney(value); })
      .catch(e => { if (live) onError(e instanceof Error ? e.message : 'JOURNEY_FAILED'); });
    api<DataUse>(`v2/customers/${encodeURIComponent(active)}/data-use`)
      .then(value => { if (live) setUse(value); })
      .catch(e => { if (live) onError(e instanceof Error ? e.message : 'DATA_USE_FAILED'); });
    return () => { live = false; };
  }, [api, active, onError, data.updated]);
  return <>
    <Panel title="Customer journey" subtitle="Follow one customer across signals, domains, decisions and outcomes">
      <div className="filters"><div><label htmlFor="journey-customer">Customer</label><select id="journey-customer" value={active} onChange={e => setCustomer(e.target.value)}>
        {known.map(c => <option key={c} value={c}>{nameOf(data, c)}</option>)}</select></div></div>
      {!active && <Empty>No customers yet. Run the cross-domain demo.</Empty>}
      {journey && journey.customerRef === active && <>
        <p className="chips">Domains engaged: {journey.domainsEngaged.map(d => <DomainChip key={d} name={d}/>)}</p>
        <ol className="timeline">{journey.timeline.map((t, i) => <li key={i} className={t.kind}>
          <span className="hint">{time(t.at)}</span>
          <div><strong>{t.kind === 'outcome' ? `Outcome: ${label(t.title)}` : t.title}</strong><p>{t.headline}</p></div>
          {t.kind === 'signal' && t.workflowId ? <div className="row-end"><StateBadge state={t.state}/>
            <button className="button subtle" onClick={() => open(t.workflowId!)} aria-label={`Inspect ${nameOf(data, active)} ${t.title}`}>Inspect</button></div>
            : <span className="badge blue">observed</span>}
        </li>)}</ol>
      </>}
    </Panel>
    {journey && journey.customerRef === active && <div className="two-col">
      <Panel title="Outcomes from systems of record" subtitle="Synthetic outcomes; attributed, not incremental">
        {journey.outcomes.length ? <table><thead><tr><th scope="col">Outcome</th><th scope="col">Value</th><th scope="col">Margin</th><th scope="col">Source</th></tr></thead>
          <tbody>{journey.outcomes.map(o => <tr key={o.outcomeId}><td>{label(o.outcome)}</td>
            <td>{o.currency && o.amount != null ? money({[o.currency]: o.amount}) : '—'}</td>
            <td>{o.currency && o.contributionMargin != null ? money({[o.currency]: o.contributionMargin}) : '—'}</td><td>{o.source}</td></tr>)}</tbody></table>
          : <Empty>No outcomes observed.</Empty>}
      </Panel>
      <Panel title="Experiment assignments" subtitle="Stable per customer, purpose and policy version">
        {journey.assignments.length ? <ul className="reason-list">{journey.assignments.map(a =>
          <li key={a.experimentId}><b>{a.arm}</b><div><strong>{label(a.experimentId.split(':')[0])}</strong><p>{a.experimentId.split(':')[1]}</p></div></li>)}</ul>
          : <Empty>Not assigned yet.</Empty>}
      </Panel>
    </div>}
    {use && use.customerRef === active && <Panel title="Data used" subtitle="What decisions about this customer used, where it came from and on what basis, as the customer would read it.">
      {use.fieldsUsed.length ? <table className="responsive"><thead><tr><th scope="col">Data</th><th scope="col">In plain language</th><th scope="col">Source system</th><th scope="col">Used by</th></tr></thead>
        <tbody>{use.fieldsUsed.map(f => <tr key={f.field}>
          <td data-label="Data"><strong>{f.label}</strong><div className="hint">{f.meaning}</div></td>
          <td data-label="In plain language">{f.plain}</td>
          <td data-label="Source system"><code>{f.system}</code></td>
          <td data-label="Used by"><span className="chips">{f.usedBy.map(d => <DomainChip key={d} name={d}/>)}</span></td></tr>)}</tbody></table>
        : <Empty>No decisions about this customer yet.</Empty>}
      <p className="hint">{use.notUsed} {use.decisions.length} decision(s) covered.</p>
    </Panel>}
  </>;
}
