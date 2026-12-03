import {useEffect, useState} from 'react';
import type {Api, Workspace} from '../lib/api';
import type {ConnectorCatalog, ConnectorInfo} from '../lib/types';
import {label} from '../lib/format';
import {Badge, Empty, Panel} from './ui';
import {Models} from './Models';

const MATURITY_TONE: Record<string, string> = {
  interface_defined: 'gray', mock_implemented: 'blue', sandbox_integrated: 'violet',
  sandbox_validated: 'green', production_capable_pending_approval: 'green', production_validated: 'green',
};

function Connector({c}: {c: ConnectorInfo}) {
  return <li className="connector-row">
    <div className="row">
      <strong>{c.provider}</strong>
      <span className="chips">
        <Badge tone={MATURITY_TONE[c.maturity]}>{label(c.maturity)}</Badge>
        <Badge tone={c.configured ? 'green' : 'gray'}>{c.configured ? 'Configured' : 'Not configured'}</Badge>
      </span>
    </div>
    <p className="hint">{c.description}</p>
    <details>
      <summary>Contract details</summary>
      <dl className="facts compact">
        <dt>Authentication</dt><dd>{label(c.auth)}</dd>
        <dt>Objects</dt><dd>{c.objects.join(', ') || '—'}</dd>
        <dt>Read operations</dt><dd>{c.read_operations.join('; ') || 'None implemented'}</dd>
        <dt>Write operations</dt><dd>{c.write_operations.join('; ') || 'None (read-only)'}</dd>
        {c.consent_requirements.length > 0 && <><dt>Consent and purpose</dt><dd>{c.consent_requirements.join('; ')}</dd></>}
        <dt>Rate limits</dt><dd>{c.rate_limits.description}</dd>
        <dt>Freshness</dt><dd>{c.freshness}</dd>
        <dt>Pagination</dt><dd>{c.pagination}</dd>
        <dt>Retry</dt><dd>{c.retry}</dd>
        <dt>Idempotency</dt><dd>{c.idempotency}</dd>
        <dt>Audit events</dt><dd>{c.audit_events.join(', ') || '—'}</dd>
        <dt>Sandbox</dt><dd>{c.sandbox}</dd>
        <dt>Evidence</dt><dd>{c.evidence.join(', ') || 'No vendor-account evidence recorded'}</dd>
      </dl>
      {c.prohibited.length > 0 && <><h3 className="subhead">Prohibited (refused by the operation allow-list or configuration validation)</h3>
        <ul className="limit-list">{c.prohibited.map(p => <li key={p}>{p}</li>)}</ul></>}
    </details>
  </li>;
}

export function Integrations({data, api, onError}: {data: Workspace; api: Api; onError: (m: string) => void}) {
  const [catalog, setCatalog] = useState<ConnectorCatalog | null>(null);
  const [category, setCategory] = useState('');
  useEffect(() => {
    let live = true;
    api<ConnectorCatalog>('v2/connectors/catalog').then(v => { if (live) setCatalog(v); })
      .catch(e => { if (live) onError(e instanceof Error ? e.message : 'CATALOG_FAILED'); });
    return () => { live = false; };
  }, [api, onError]);
  const categories = Object.entries(catalog?.categories ?? {}).filter(([key]) => !category || key === category);
  return <>
    <Models api={api} onError={onError}/>
    <Panel title="Execution mode" subtitle="Where governed actions go">
      <dl className="facts">
        <dt>Live customer actions</dt><dd>Disabled</dd>
        <dt>Adapter</dt><dd>{data.tenant?.simulationEnabled ? 'Configured connectors, else the synthetic simulation adapter' : 'Dry run: actions are recorded, not executed'}</dd>
        <dt>Workflow runtime</dt><dd>{data.tenant?.execution === 'inline' ? 'Inline (developer runner)' : 'Durable Temporal workflows with transactional outbox'}</dd>
        <dt>Paid media (Marketing)</dt><dd>Read-only reporting; no spend, bid, budget or targeting endpoint exists</dd>
        <dt>With every provider disabled</dt><dd>The core product runs on synthetic fixtures and adapters</dd>
      </dl>
    </Panel>
    <Panel title="Connector catalog" subtitle="Typed contracts across eight integration categories. Maturity is never promoted without evidence.">
      <div className="filters"><div><label htmlFor="connector-category">Category</label>
        <select id="connector-category" value={category} onChange={e => setCategory(e.target.value)}>
          <option value="">All categories</option>
          {Object.entries(catalog?.categories ?? {}).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select></div></div>
      {!catalog ? <Empty>Loading catalog…</Empty> : categories.map(([key, title]) =>
        <section key={key} className="connector-category" aria-labelledby={`cat-${key}`}>
          <h3 id={`cat-${key}`} className="subhead">{title}</h3>
          <ul className="connector-list">{catalog.connectors.filter(c => c.category === key).map(c => <Connector key={c.key} c={c}/>)}</ul>
        </section>)}
    </Panel>
    <Panel title="Maturity levels" subtitle="How integration status is defined">
      <dl className="facts">{Object.entries(catalog?.maturityLevels ?? {}).map(([k, v]) =>
        <div key={k} className="contents"><dt>{label(k)}</dt><dd>{v}</dd></div>)}</dl>
    </Panel>
  </>;
}
