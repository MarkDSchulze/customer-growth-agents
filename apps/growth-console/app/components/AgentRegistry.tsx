import {useCallback, useEffect, useState} from 'react';
import type {Api} from '../lib/api';
import {label} from '../lib/format';
import type {AgentIdentity, AgentRegistry as Registry} from '../lib/types';
import {Badge, DomainChip, Empty, Panel} from './ui';

const money = (v: string) => Number(v) === 0 ? 'No monetary commitments'
  : `Orders above ${Number(v).toLocaleString(undefined, {style: 'currency', currency: 'USD', maximumFractionDigits: 0})} wait for a person`;
const list = (items: string[], empty: string) => items.length ? items.map(label).join(', ') : empty;

/** Agent identities: owner, scope, approval limit, kill switch and recent attributable actions (ADR-019). */
export function AgentRegistry({api, open, onError}: {api: Api; open: (id: string) => void; onError: (m: string) => void}) {
  const [registry, setRegistry] = useState<Registry | null>(null);
  const [status, setStatus] = useState('');
  const load = useCallback(() => api<Registry>('v2/agents').then(setRegistry)
    .catch(e => onError(e instanceof Error ? e.message : 'AGENTS_FAILED')), [api, onError]);
  useEffect(() => { void load(); }, [load]);
  const toggle = async (agent: AgentIdentity) => {
    const rest = {...(agent.override ?? {})};
    delete rest.enabled;
    try {
      await api(`v2/agents/${encodeURIComponent(agent.agentId)}`, 'PUT', agent.enabled ? {...rest, enabled: false} : rest);
      setStatus(`${agent.label} ${agent.enabled ? 'switched off' : 'switched back on'}. The change is in the audit log.`);
      await load();
    } catch (e) { onError(e instanceof Error ? e.message : 'AGENT_UPDATE_FAILED'); }
  };
  if (!registry) return <Panel title="Agent registry"><Empty>Loading agents…</Empty></Panel>;
  const agents = registry.items.filter(a => a.kind === 'domain_agent');
  const models = registry.items.filter(a => a.kind === 'model');
  return <>
    <Panel title="Domain agents" subtitle="Each agent has an owner and may only use its own tools, purposes, data and regions. Scope is set in code; your admins can only narrow it.">
      {status && <p className="hint" role="status">{status}</p>}
      <ul className="connector-grid agent-grid">{agents.map(agent => <li key={agent.agentId} className="connector-row" data-testid={`agent-${agent.agentId}`}>
        <div className="row"><strong>{agent.label}</strong>
          <span className="chips">{agent.domain && <DomainChip name={agent.domain}/>}
            <Badge tone={agent.enabled ? 'green' : 'red'}>{agent.enabled ? 'Active' : 'Switched off'}</Badge>
            {agent.override && <Badge tone="amber">Narrowed by tenant</Badge>}</span></div>
        <dl className="facts compact">
          <dt>Owner</dt><dd>{agent.owner}</dd>
          <dt>Agent ID</dt><dd><code>{agent.agentId}</code></dd>
          <dt>Tools</dt><dd>{list(agent.tools, 'None')}</dd>
          <dt>Purposes</dt><dd>{list(agent.purposes, 'None')}</dd>
          <dt>Data it may read</dt><dd>{list(agent.dataClasses, 'None')}</dd>
          <dt>Regions</dt><dd>{agent.regions.join(', ') || 'None'}</dd>
          <dt>Approval limit</dt><dd>{money(agent.approvalLimit)}</dd>
        </dl>
        <button className={agent.enabled ? 'button danger' : 'button'} onClick={() => void toggle(agent)}
          aria-label={`${agent.enabled ? 'Switch off' : 'Switch on'} ${agent.label}`}>{agent.enabled ? 'Switch off' : 'Switch on'}</button>
        <details><summary>Recent actions ({agent.recentActions.length})</summary>
          {agent.recentActions.length ? <ul className="agent-actions" aria-label={`Recent actions by ${agent.label}`}>
            {agent.recentActions.map(r => <li key={r.sequence}>
              <span className="hint">#{r.sequence}</span>
              <span>{label(r.operation.replace(/\./g, '_'))} · {label(r.outcome)}</span>
              <button className="link" onClick={() => open(r.workflowId)}>Open workflow</button></li>)}</ul>
            : <p className="hint">No actions yet.</p>}
        </details>
      </li>)}</ul>
    </Panel>
    <Panel title="Model identities" subtitle="Models advise and write copy only. They call no tools and never see contact data.">
      <table className="responsive"><thead><tr><th>Model</th><th>Used for</th><th>Data it may read</th><th>Status</th></tr></thead>
        <tbody>{models.map(m => <tr key={m.agentId}>
          <td data-label="Model">{m.label}<br/><code>{m.agentId}</code></td>
          <td data-label="Used for">{m.selectedFor.length ? m.selectedFor.map(label).join(', ') : 'Not selected'}</td>
          <td data-label="Data">{list(m.dataClasses, 'None')}</td>
          <td data-label="Status"><Badge tone={m.enabled ? 'green' : 'red'}>{m.enabled ? 'Active' : 'Switched off'}</Badge></td></tr>)}</tbody></table>
      <p className="hint">Registry {registry.version} · runtime region {registry.runtimeRegion}. Every agent is checked when an action is planned and again just before it runs; a switched-off agent or model falls back to the deterministic baseline and takes no action.</p>
    </Panel>
  </>;
}
