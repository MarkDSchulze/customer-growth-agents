import {useCallback, useEffect, useState} from 'react';
import {Play} from 'lucide-react';
import type {Api} from '../lib/api';
import {label, percent} from '../lib/format';
import {Empty, Metric, Panel, StateBadge} from './ui';

type V1Workflow = {workflowId: string; cartId: string; customerRef: string; state: string; reasonCodes: string[]; policyVersion: string};
type V1Cohort = {n: number; conversions: number; conversionRate: number | null};
type V1Report = {exposures: number; absoluteLift: number | null; conservative95Interval: number[] | null;
  cohorts: {control: V1Cohort; treatment: V1Cohort}; interpretation: string};

/** The original /v1 service-aware cart recovery contract, preserved for compatibility. */
export function LegacyRecovery({api, tenantId, onError}: {api: Api; tenantId: string; onError: (m: string) => void}) {
  const [workflows, setWorkflows] = useState<V1Workflow[]>([]);
  const [report, setReport] = useState<V1Report | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    const [w, r] = await Promise.all([api<V1Workflow[]>('v1/workflows'), api<V1Report>('v1/experiments/report')]);
    setWorkflows(w); setReport(r);
  }, [api]);
  useEffect(() => { const t = setTimeout(() => void load().catch(e => onError(e.message)), 0); return () => clearTimeout(t); }, [load, onError]);
  async function runDemo() {
    setBusy(true);
    try {
      await api('v1/simulation/enable', 'POST');
      for (let i = 0; i < 8; i++) {
        const cartId = `cart-demo-${String(i).padStart(3, '0')}`, customerRef = `cust-demo-${String(i).padStart(3, '0')}`;
        await api('v1/simulation/context', 'PUT', {cartId, customerRef, consent: i !== 2, severeCase: i === 1, inStock: i !== 3});
        await api('v1/events', 'POST', {eventId: crypto.randomUUID(), eventType: 'commerce.cart_abandoned.v1', tenantId,
          aggregateId: cartId, occurredAt: new Date().toISOString(), correlationId: crypto.randomUUID(), source: 'growth-console-demo',
          data: {cartId, customerRef, cartValue: '120.00', currency: 'USD', itemIds: ['sku-demo-01']}});
      }
      await load();
    } catch (e) { onError(e instanceof Error ? e.message : 'DEMO_FAILED'); }
    finally { setBusy(false); }
  }
  return <>
    <Panel title="Service-aware cart recovery (v1 contract)" subtitle="Original single-journey API, retained for backward compatibility"
      actions={<button className="button subtle" disabled={busy} onClick={runDemo}><Play size={14}/>Run v1 recovery demo</button>}>
      <section className="metrics" aria-label="Recovery metrics">
        <Metric name="Journeys" value={workflows.length} detail="v1 cart workflows"/>
        <Metric name="Exposures" value={report?.exposures ?? 0} detail="Confirmed mock activations"/>
        <Metric name="Treatment conversion" value={percent(report?.cohorts.treatment.conversionRate)} detail={`n=${report?.cohorts.treatment.n ?? 0}`}/>
        <Metric name="Observed lift" value={percent(report?.absoluteLift)} detail="Descriptive only"/>
      </section>
      {report && <p className="footnote">{report.interpretation}</p>}
      {workflows.length ? <table><thead><tr><th scope="col">Cart</th><th scope="col">Customer</th><th scope="col">Status</th><th scope="col">Reasons</th></tr></thead>
        <tbody>{workflows.map(w => <tr key={w.workflowId}><td>{w.cartId}</td><td>{w.customerRef}</td><td><StateBadge state={w.state}/></td>
          <td>{w.reasonCodes.map(label).join(', ') || '—'}</td></tr>)}</tbody></table> : <Empty>No v1 journeys yet.</Empty>}
    </Panel>
  </>;
}
