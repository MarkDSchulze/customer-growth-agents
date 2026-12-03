import {useState} from 'react';
import type {Workspace} from '../lib/api';
import {DOMAINS} from '../lib/domains';
import {label, STATES} from '../lib/format';
import {nameOf} from '../lib/people';
import {DomainChip, Empty, Panel, StateBadge} from './ui';

export function Workflows({data, open, selected}: {data: Workspace; open: (id: string) => void; selected: string}) {
  const [state, setState] = useState('');
  const [domainFilter, setDomain] = useState('');
  const [query, setQuery] = useState('');
  const [cohort, setCohort] = useState(false);
  const rows = data.workflows.filter(w =>
    (!state || w.state === state) &&
    (cohort || !w.customerRef.startsWith('cohort-')) &&
    (!domainFilter || w.actions.some(a => a.domain === domainFilter)) &&
    (!query || `${w.customerRef} ${nameOf(data, w.customerRef)} ${w.explanation.title} ${w.explanation.headline}`.toLowerCase().includes(query.toLowerCase())));
  return <Panel title="Enterprise workflows" subtitle="Each signal, the domains it engaged and the governed result">
    <div className="filters">
      <div><label htmlFor="filter-state">Workflow status</label><select id="filter-state" value={state} onChange={e => setState(e.target.value)}>
        <option value="">All statuses</option>{STATES.map(s => <option key={s} value={s}>{label(s)}</option>)}</select></div>
      <div><label htmlFor="filter-domain">Domain</label><select id="filter-domain" value={domainFilter} onChange={e => setDomain(e.target.value)}>
        <option value="">All domains</option>{DOMAINS.map(d => <option key={d.name}>{d.name}</option>)}</select></div>
      <div className="checkbox"><input id="filter-cohort" type="checkbox" checked={cohort} onChange={e => setCohort(e.target.checked)}/>
        <label htmlFor="filter-cohort">Include experiment cohort</label></div>
      <div><label htmlFor="filter-search">Search</label><input id="filter-search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Customer or signal"/></div>
    </div>
    {rows.length ? <table className="responsive">
      <thead><tr><th scope="col">Signal</th><th scope="col">Customer</th><th scope="col">Domains</th><th scope="col">Result</th><th scope="col">Status</th><th scope="col"><span className="sr-only">Open</span></th></tr></thead>
      <tbody>{rows.map(w => <tr key={w.workflowId} className={selected === w.workflowId ? 'selected' : ''}>
        <td data-label="Signal"><strong>{w.explanation.title}</strong><div className="hint">{w.explanation.lifecycleStage}</div></td>
        <td data-label="Customer">{nameOf(data, w.customerRef)}</td>
        <td data-label="Domains"><span className="chips">{w.explanation.domainsEngaged.map(d => <DomainChip key={d} name={d}/>)}</span></td>
        <td data-label="Result">{w.explanation.headline}</td>
        <td data-label="Status"><StateBadge state={w.state}/></td>
        <td><button className="button subtle" onClick={() => open(w.workflowId)} aria-label={`Inspect ${nameOf(data, w.customerRef)} ${w.explanation.title}`}>Inspect</button></td>
      </tr>)}</tbody></table> : <Empty>No workflows match.</Empty>}
  </Panel>;
}
