import {Link2} from 'lucide-react';
import type {Workspace} from '../lib/api';
import {Badge, Panel} from './ui';

// Accurate to delivery/CONNECTORS.md; the API supplies live configuration state.
const LIMITS: Record<string, {supports: string[]; excludes: string[]}> = {
  Salesforce: {supports: ['Sandbox Contact, Case and Task context', 'Optional idempotent internal Task upsert (verified external ID)'],
    excludes: ['Opportunity stage, forecast or pipeline mutation', 'Production writes']},
  'Adobe Experience Platform': {supports: ['Non-production profile context', 'Explicit purpose and consent mappings'],
    excludes: ['Native audience activation (requires an approved bridge with delivery evidence)', 'Profile reads as proof of delivery']},
  Shopify: {supports: ['Read-only customer, order, product and inventory context', 'HMAC-authenticated order webhook'],
    excludes: ['Price, discount or order mutation']},
};

export function Integrations({data}: {data: Workspace}) {
  return <>
    <Panel title="Execution mode" subtitle="Where governed actions go">
      <dl className="facts">
        <dt>Live customer actions</dt><dd>Disabled</dd>
        <dt>Adapter</dt><dd>{data.tenant?.simulationEnabled ? 'Synthetic simulation adapter with idempotent receipts' : 'Dry run: actions are recorded, not executed'}</dd>
        <dt>Workflow runtime</dt><dd>{data.tenant?.execution === 'inline' ? 'Inline (developer runner)' : 'Durable Temporal workflows with transactional outbox'}</dd>
        <dt>Advertising spend</dt><dd>No execution endpoint</dd>
      </dl>
    </Panel>
    <div className="connector-grid">{data.providers.map(p => {
      const limits = LIMITS[p.provider];
      return <section className="panel connector-card" key={p.provider} aria-labelledby={`connector-${p.provider}`}>
        <div className="panel-body">
          <span className="domain-icon teal"><Link2 size={18} aria-hidden/></span>
          <h2 id={`connector-${p.provider}`}>{p.provider}</h2>
          <Badge tone={p.configuredProfiles ? 'green' : 'gray'}>{p.configuredProfiles ? 'Sandbox configured' : 'Pluggable · not connected'}</Badge>
          {limits && <><h3 className="subhead">Implemented</h3><ul className="check-list">{limits.supports.map(s => <li key={s}>{s}</li>)}</ul>
            <h3 className="subhead">Not supported</h3><ul className="limit-list">{limits.excludes.map(s => <li key={s}>{s}</li>)}</ul></>}
          <p className="footnote">Production writes: {p.productionWrites ? 'yes' : 'no'}. Credentials are tenant-bound and held server-side.</p>
        </div>
      </section>;
    })}</div>
  </>;
}
