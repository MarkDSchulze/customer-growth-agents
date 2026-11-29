import {useEffect, useState} from 'react';
import {Download} from 'lucide-react';
import type {AuditRecord} from '../lib/types';
import {label, time} from '../lib/format';
import {Empty, Panel} from './ui';

export function Audit({token, exportAudit, updated}: {token: string; exportAudit: () => void; updated: string}) {
  const [records, setRecords] = useState<AuditRecord[]>([]);
  const [error, setError] = useState('');
  useEffect(() => {
    let live = true;
    fetch('/api/growth/v2/audit/export', {headers: {Authorization: `Bearer ${token}`}})
      .then(async r => {
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? 'AUDIT_DENIED');
        const lines = (await r.text()).split('\n').filter(Boolean).map(l => JSON.parse(l) as AuditRecord);
        if (live) { setRecords(lines.slice(-150).reverse()); setError(''); }
      })
      .catch(e => { if (live) setError(e instanceof Error ? e.message : 'AUDIT_DENIED'); });
    return () => { live = false; };
  }, [token, updated]);
  return <Panel title="Correlated audit trail" subtitle="Hash-chained, append-only operational metadata for this tenant (latest 150)"
    actions={<button className="button subtle" onClick={exportAudit}><Download size={14}/>Export NDJSON</button>}>
    {error && <p className="inline-error" role="alert">{label(error)}</p>}
    {records.length ? <table className="responsive"><thead><tr><th scope="col">#</th><th scope="col">Time</th><th scope="col">Operation</th>
      <th scope="col">Outcome</th><th scope="col">Purpose</th><th scope="col">Actor</th><th scope="col">Workflow</th></tr></thead>
      <tbody>{records.map(r => <tr key={r.sequence}><td data-label="#">{r.sequence}</td><td data-label="Time">{time(r.created)}</td>
        <td data-label="Operation">{r.operation}</td><td data-label="Outcome">{label(r.outcome)}</td><td data-label="Purpose">{label(r.purpose)}</td>
        <td data-label="Actor">{r.actor}</td><td data-label="Workflow"><code>{r.workflow.slice(0, 10)}</code></td></tr>)}</tbody></table>
      : !error && <Empty>No audit records yet.</Empty>}
  </Panel>;
}
