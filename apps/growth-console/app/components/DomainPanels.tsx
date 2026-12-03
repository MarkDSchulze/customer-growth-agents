/**
 * Domain-specific panels. Each joins real workflow decisions (backend state) to the synthetic
 * source records that stand in for the CRM, CDP, commerce, order and service systems.
 */
import {useEffect, useState} from 'react';
import type {Api, Workspace} from '../lib/api';
import type {Journey, Workflow} from '../lib/types';
import {label, money, percent} from '../lib/format';
import {nameOf, person, productName} from '../lib/people';
import {BarList} from './charts';
import {Badge, Empty, Panel, StateBadge} from './ui';

type Open = (id: string) => void;

const stateOf = (w: Workflow, domain: string) => w.actions.find(a => a.domain === domain);
const named = (data: Workspace) => data.workflows.filter(w => !w.customerRef.startsWith('cohort-'));
const outcomesFor = (data: Workspace, purpose: string) =>
  data.measurement?.experiments.find(e => e.purpose === purpose);

function Inspect({data, w, open}: {data: Workspace; w: Workflow; open: Open}) {
  return <button className="button subtle" onClick={() => open(w.workflowId)}
    aria-label={`Inspect ${nameOf(data, w.customerRef)} ${w.explanation.title}`}>Inspect</button>;
}

export function MarketingFocus({data}: {data: Workspace}) {
  const people = data.directory?.customers ?? [];
  const segments = Array.from(new Set(people.map(p => p.segment)));
  const journeys = data.workflows.flatMap(w => w.actions.filter(a => a.domain === 'Marketing')
    .map(a => ({w, a, p: person(data, w.customerRef)})));
  const rows = segments.map(segment => {
    const members = people.filter(p => p.segment === segment);
    const mine = journeys.filter(j => j.p?.segment === segment);
    return {
      segment, members: members.length,
      consent: members.filter(m => m.emailConsent).length / Math.max(1, members.length),
      engagement: members.reduce((n, m) => n + m.engagement, 0) / Math.max(1, members.length),
      executed: mine.filter(j => j.a.state === 'ACCEPTED').length,
      suppressed: mine.filter(j => j.a.state === 'SUPPRESSED').length,
      withheld: mine.filter(j => j.a.state === 'HOLDOUT').length,
    };
  });
  const byJourney = ['cart-recovery-v1', 'lead-nurture-v1', 'service-retention-v1', 'onboarding-v1'].map(id => ({
    name: label(id.replace('-v1', '')), value: journeys.filter(j => j.a.parameters.journeyId === id && j.a.state === 'ACCEPTED').length}));
  return <>
    <Panel title="Segments and lifecycle engagement" subtitle="Consent, engagement and journey decisions by segment">
      {rows.length ? <table className="responsive"><thead><tr><th scope="col">Segment</th><th scope="col">Customers</th>
        <th scope="col">Email consent</th><th scope="col">Avg engagement</th><th scope="col">Journeys executed</th>
        <th scope="col">Suppressed</th><th scope="col">Control group</th></tr></thead>
        <tbody>{rows.map(r => <tr key={r.segment}><td data-label="Segment"><strong>{r.segment}</strong></td>
          <td data-label="Customers">{r.members}</td><td data-label="Email consent">{percent(r.consent, 0)}</td>
          <td data-label="Avg engagement">{r.engagement.toFixed(0)}</td><td data-label="Journeys executed">{r.executed}</td>
          <td data-label="Suppressed">{r.suppressed}</td><td data-label="Control group">{r.withheld}</td></tr>)}</tbody></table>
        : <Empty>Segment data appears after the demo is seeded.</Empty>}
    </Panel>
    <Panel title="Approved journeys executed" subtitle="Marketing triggers only pre-approved journey templates">
      <BarList label="Executed journeys by template" rows={byJourney}/>
      <p className="footnote">Frequency caps, consent and open service cases are rechecked immediately before every trigger.</p>
    </Panel>
  </>;
}

export function PaidMediaFocus({data, open}: {data: Workspace; open: Open}) {
  const members = named(data).filter(w => w.signal === 'audience_requested');
  const eligible = members.filter(w => stateOf(w, 'Marketing')?.state !== 'SUPPRESSED').length;
  return <Panel title="Paid media audience eligibility: Spring Prospecting" subtitle="Every member is checked for dedicated advertising consent and open service cases before activation">
    {members.length ? <>
      <p className="headline">{eligible} of {members.length} members eligible · {members.length - eligible} excluded by policy</p>
      <table className="responsive"><thead><tr><th scope="col">Member</th><th scope="col">Segment</th><th scope="col">Decision</th>
        <th scope="col">Why</th><th scope="col"><span className="sr-only">Open</span></th></tr></thead>
        <tbody>{members.map(w => { const a = w.explanation.actions[0]; return <tr key={w.workflowId}>
          <td data-label="Member">{nameOf(data, w.customerRef)}</td><td data-label="Segment">{person(data, w.customerRef)?.segment ?? '—'}</td>
          <td data-label="Decision"><StateBadge state={stateOf(w, 'Marketing')?.state ?? ''}/></td>
          <td data-label="Why">{a?.why[0]?.explanation ?? '—'}</td><td><Inspect data={data} w={w} open={open}/></td></tr>; })}</tbody></table>
    </> : <Empty>No audience requests yet.</Empty>}
  </Panel>;
}

export function SalesFocus({data, api, open}: {data: Workspace; api: Api; open: Open}) {
  const leads = named(data).filter(w => w.actions.some(a => a.domain === 'Sales'));
  const refs = Array.from(new Set(leads.map(w => w.customerRef))).sort().join(',');
  const [outcomes, setOutcomes] = useState<Record<string, string[]>>({});
  useEffect(() => {
    let live = true;
    // Each lead's outcome comes from that customer's own recorded outcomes (CRM conversion, orders).
    Promise.all(refs.split(',').filter(Boolean).map(ref => api<Journey>(`v2/customers/${ref}/journey`)
      .then(j => [ref, j.outcomes.map(o => o.outcome)] as const).catch(() => [ref, []] as const)))
      .then(pairs => { if (live) setOutcomes(Object.fromEntries(pairs)); });
    return () => { live = false; };
  }, [api, refs, data.updated]);
  return <Panel title="Lead and account board" subtitle="Qualification, priority and routing; the CRM remains the system of record">
    {leads.length ? <table className="responsive"><thead><tr><th scope="col">Lead</th><th scope="col">Account</th>
      <th scope="col">Score</th><th scope="col">Priority and routing</th><th scope="col">Seller task</th>
      <th scope="col">Outcome</th><th scope="col"><span className="sr-only">Open</span></th></tr></thead>
      <tbody>{leads.map(w => {
        const p = person(data, w.customerRef);
        const account = data.directory?.accounts.find(a => a.ref === p?.account);
        const candidate = w.decision?.candidates.find(c => c.domain === 'Sales');
        const sales = w.explanation.actions.find(a => a.domain === 'Sales');
        return <tr key={w.workflowId}>
          <td data-label="Lead"><strong>{nameOf(data, w.customerRef)}</strong><div className="hint">{p?.role ?? w.explanation.title}</div></td>
          <td data-label="Account">{account?.name ?? '—'}<div className="hint">{account ? `${label(account.tier)}${account.openOpportunity ? ` · open: ${account.openOpportunity}` : ''}` : ''}</div></td>
          <td data-label="Score">{candidate?.score ?? '—'}</td>
          <td data-label="Priority and routing">{candidate?.rationale.slice(0, 2).map(r => data.catalog?.findings[r] ?? label(r)).join(' · ') || '—'}</td>
          <td data-label="Seller task"><StateBadge state={stateOf(w, 'Sales')?.state ?? ''}/>
            {sales?.decision === 'suppressed' && <div className="hint">{sales.why[0]?.explanation}</div>}</td>
          <td data-label="Outcome">{(outcomes[w.customerRef] ?? []).map(o => <Badge key={o} tone="green">{label(o)}</Badge>)}
            {!(outcomes[w.customerRef] ?? []).length && '—'}</td>
          <td><Inspect data={data} w={w} open={open}/></td></tr>;
      })}</tbody></table> : <Empty>No leads yet.</Empty>}
    <p className="footnote">Growth OS creates internal follow-up tasks only. It never changes opportunity stages, amounts or forecasts.</p>
  </Panel>;
}

function reasonText(data: Workspace, code: string): string {
  return data.catalog?.reasons[code]?.explanation ?? label(code);
}

/** Agent channel (ADR-015): customers' AI agents buying within verified mandates. */
export function AgentChannel({data, open}: {data: Workspace; open: Open}) {
  const rows = data.agentRequests;
  return <Panel title="Agent channel" subtitle="Customers' AI agents: mandate check, governed quote, checkout and approvals">
    {rows.length ? <table className="responsive"><thead><tr><th scope="col">Customer</th><th scope="col">Agent</th>
      <th scope="col">Mandate check</th><th scope="col">Request</th><th scope="col">Quote</th><th scope="col">Checkout</th>
      <th scope="col"><span className="sr-only">Open</span></th></tr></thead>
      <tbody>{rows.map(r => <tr key={r.requestId}>
        <td data-label="Customer">{nameOf(data, r.customerRef)}</td>
        <td data-label="Agent"><code>{r.agentId}</code> · {r.agentPlatform.toUpperCase()}</td>
        <td data-label="Mandate check">{r.status === 'VERIFIED'
          ? <><Badge tone="green">Verified</Badge><span className="hint"> {r.mandate.scope} up to {money({[r.mandate.currency]: Number(r.mandate.maxAmount)})}{r.mandate.offersAllowed ? ' · offers allowed' : ''}</span></>
          : <><Badge tone="red">Refused</Badge><span className="hint"> {r.reasons.map(c => reasonText(data, c)).join(' ')}</span></>}</td>
        <td data-label="Request">{r.lines.map(l => `${l.quantity} × ${productName(data, l.productRef)}`).join(', ')}
          {r.deliverBy && <span className="hint"> · by {r.deliverBy.slice(0, 10)}</span>}</td>
        <td data-label="Quote">{r.quote ? <>{money({[r.quote.currency]: Number(r.quote.total)})}
          {r.quote.offerId && <span className="hint"> · offer {r.quote.offerId}</span>}
          {r.quote.deliveryPromise && <span className="hint"> · delivery {r.quote.deliveryPromise.slice(0, 10)}</span>}</> : '—'}</td>
        <td data-label="Checkout">{r.checkoutAction ? <StateBadge state={r.checkoutAction.state}/> : r.status === 'REFUSED' ? 'Nothing executed' : '—'}
          {r.sellerTask && <span className="hint"> · seller task created</span>}
          {r.serviceTask && <span className="hint"> · service alerted</span>}</td>
        <td>{r.workflowId && <button className="button subtle" onClick={() => open(r.workflowId!)}
          aria-label={`Inspect agent request ${nameOf(data, r.customerRef)}`}>Inspect</button>}</td>
      </tr>)}</tbody></table>
      : <Empty>No agent requests yet. Seed the demo or connect an agent platform.</Empty>}
    <p className="footnote">Mandates are verified by deterministic rules only. Agents see structured facts (price, stock, delivery promise, return policy) and approved offers verbatim; orders above the tenant threshold wait for a person. Payment tokens are simulated.</p>
  </Panel>;
}

export function CommerceFocus({data, open}: {data: Workspace; open: Open}) {
  const products = data.directory?.products ?? [];
  const carts = named(data).filter(w => w.signal !== 'agent_purchase_request' && w.actions.some(a => a.domain === 'Commerce'));
  const cohort = data.workflows.filter(w => w.customerRef.startsWith('cohort-'));
  const recovery = outcomesFor(data, 'cart_recovery');
  const orders = (recovery?.cohorts.treatment.conversions ?? 0) + (recovery?.cohorts.control.conversions ?? 0);
  const value = Object.values(recovery?.cohorts.treatment.attributedRevenueByCurrency ?? {})[0] ?? 0;
  return <>
    <AgentChannel data={data} open={open}/>
    <div className="two-col">
      <Panel title="Product and inventory eligibility" subtitle="Authoritative stock, entitlement and price from the order system">
        {products.length ? <table className="responsive"><thead><tr><th scope="col">Product</th><th scope="col">Category</th>
          <th scope="col">Price</th><th scope="col">Stock</th></tr></thead>
          <tbody>{products.map(p => <tr key={p.sku}><td data-label="Product">{p.name}</td><td data-label="Category">{p.category}</td>
            <td data-label="Price">{money({USD: Number(p.price)})}</td>
            <td data-label="Stock">{p.inStock ? `${p.stock} in stock` : <Badge tone="amber">out of stock · never recommended</Badge>}</td></tr>)}</tbody></table>
          : <Empty>Catalog appears after the demo is seeded.</Empty>}
      </Panel>
      <Panel title="Cart recovery funnel" subtitle={`${cohort.length} abandoned carts in the experiment cohort`}>
        <BarList label="Cart recovery funnel" rows={[
          {name: 'Abandoned carts', value: cohort.length},
          {name: 'Eligible for recovery', value: cohort.filter(w => w.actions.some(a => a.domain === 'Marketing' && a.state !== 'SUPPRESSED')).length},
          {name: 'Recovery journey sent', value: cohort.filter(w => stateOf(w, 'Marketing')?.state === 'ACCEPTED').length},
          {name: 'Orders observed', value: orders},
        ]}/>
        <p className="footnote">{money({USD: value})} attributed order value in the treatment group (synthetic, attributed, not incremental).
          Average treated order {orders ? money({USD: value / Math.max(1, recovery?.cohorts.treatment.conversions ?? 1)}) : '—'}.</p>
      </Panel>
    </div>
    <Panel title="Carts and product interest" subtitle="Named customers: what Commerce saw and decided">
      <table className="responsive"><thead><tr><th scope="col">Customer</th><th scope="col">Signal</th><th scope="col">Products</th>
        <th scope="col">Commerce decision</th><th scope="col">Why</th><th scope="col"><span className="sr-only">Open</span></th></tr></thead>
        <tbody>{carts.map(w => { const p = person(data, w.customerRef); const c = w.explanation.actions.find(a => a.domain === 'Commerce');
          return <tr key={w.workflowId}><td data-label="Customer">{nameOf(data, w.customerRef)}</td><td data-label="Signal">{w.explanation.title}</td>
            <td data-label="Products">{(p?.cart.length ? p.cart : w.actions.filter(a => a.parameters.productRef).map(a => a.parameters.productRef)).map(s => productName(data, s)).join(', ') || '—'}</td>
            <td data-label="Commerce decision"><StateBadge state={stateOf(w, 'Commerce')?.state ?? ''}/></td>
            <td data-label="Why">{c?.why[0]?.explanation ?? '—'}</td><td><Inspect data={data} w={w} open={open}/></td></tr>; })}</tbody></table>
    </Panel>
  </>;
}

export function ServiceFocus({data, open}: {data: Workspace; open: Open}) {
  const cases = data.directory?.cases ?? [];
  return <Panel title="Service case queue" subtitle="Severity from the service desk drives recovery and suppresses promotion everywhere">
    {cases.length ? <table className="responsive"><thead><tr><th scope="col">Case</th><th scope="col">Customer</th>
      <th scope="col">Severity</th><th scope="col">Recovery task</th><th scope="col">Promotions suppressed</th>
      <th scope="col">Retention</th><th scope="col"><span className="sr-only">Open</span></th></tr></thead>
      <tbody>{cases.map(c => {
        const flows = data.workflows.filter(w => w.customerRef === c.customerRef);
        const task = flows.find(w => stateOf(w, 'Service')?.state === 'ACCEPTED');
        const suppressedPromos = flows.flatMap(w => w.actions).filter(a => a.reasonCode === 'OPEN_CRITICAL_CASE').length;
        const retention = flows.find(w => w.signal === 'case_resolved');
        return <tr key={c.ref}>
          <td data-label="Case"><strong>{c.ref}</strong><div className="hint">{c.subject}</div></td>
          <td data-label="Customer">{c.name}</td>
          <td data-label="Severity"><Badge tone={c.severity === 'critical' ? 'red' : 'amber'}>{c.severity}</Badge> <span className="hint">{c.status}</span></td>
          <td data-label="Recovery task">{task ? <StateBadge state="ACCEPTED"/> : '—'}</td>
          <td data-label="Promotions suppressed">{suppressedPromos}</td>
          <td data-label="Retention">{retention ? <StateBadge state={stateOf(retention, 'Marketing')?.state ?? retention.state}/> : '—'}</td>
          <td>{(retention ?? task ?? flows[0]) && <Inspect data={data} w={(retention ?? task ?? flows[0])!} open={open}/>}</td></tr>;
      })}</tbody></table> : <Empty>Cases appear after the demo is seeded.</Empty>}
    <p className="footnote">The best growth decision is not always a marketing action: while a critical case is open, every promotional action for that customer is suppressed.</p>
  </Panel>;
}
