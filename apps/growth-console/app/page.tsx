'use client';
import {useCallback, useMemo, useState} from 'react';
import {Activity, BarChart3, Bot, ClipboardCheck, GitBranch, Layers3, LayoutDashboard, Link2, LockKeyhole, RefreshCw,
  ShieldCheck, ShoppingCart, TrendingUp, Users, X} from 'lucide-react';
import {createApi, useWorkspace} from './lib/api';
import {DOMAINS, domain} from './lib/domains';
import {label} from './lib/format';
import {nameOf} from './lib/people';
import {Overview} from './components/Overview';
import {DomainView} from './components/DomainView';
import {Workflows} from './components/Workflows';
import {WorkflowDetail} from './components/WorkflowDetail';
import {Customers} from './components/Customers';
import {Governance} from './components/Governance';
import {Measurement} from './components/Measurement';
import {Integrations} from './components/Integrations';
import {Audit} from './components/Audit';
import {LegacyRecovery} from './components/LegacyRecovery';
import {AgentRegistry} from './components/AgentRegistry';
import {Value} from './components/Value';
import {Evals} from './components/Evals';

const PLATFORM = [
  {name: 'Overview', icon: LayoutDashboard, title: 'Enterprise overview'},
  {name: 'Workflows', icon: GitBranch, title: 'Enterprise workflows'},
  {name: 'Customers', icon: Users, title: 'Customer journeys'},
  {name: 'Governance', icon: ShieldCheck, title: 'Governance'},
  {name: 'Agents', icon: Bot, title: 'Agent registry'},
  {name: 'Measurement', icon: BarChart3, title: 'Measurement'},
  {name: 'Value', icon: TrendingUp, title: 'Value and AI cost'},
  {name: 'Evals', icon: ClipboardCheck, title: 'Agent evaluations'},
  {name: 'Integrations', icon: Link2, title: 'Integrations'},
  {name: 'Audit', icon: Activity, title: 'Audit'},
  {name: 'Recovery v1', icon: ShoppingCart, title: 'Cart recovery (v1)'},
];
const SUBTITLE: Record<string, string> = {
  Overview: 'Customer intelligence connected to governed execution across the front office.',
  Workflows: 'Follow each signal from origin through domain assessment, policy, approval and execution.',
  Customers: 'One customer, every domain, every decision and observed outcome.',
  Governance: 'Consent, suppression, approvals, kill switches and audit.',
  Agents: 'Who each agent and model is, who owns it, and the most it may do.',
  Measurement: 'Operational success and business outcomes, kept separate and honestly labelled.',
  Value: 'What AI decisions cost, and what they bought, measured against a holdout.',
  Evals: 'Golden and adversarial scenarios run through the real pipeline, scored per model, with a safety gate.',
  Integrations: 'Connector capabilities, sandbox boundaries and execution mode.',
  Audit: 'Tamper-evident record of every decision and action.',
  'Recovery v1': 'Backward-compatible v1 cart recovery contract.',
};

export default function Home() {
  const [token, setToken] = useState('');
  const [draft, setDraft] = useState('');
  const [view, setView] = useState('Overview');
  const [selected, setSelected] = useState('');
  const [customer, setCustomer] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const onError = useCallback((message: string) => setError(message), []);
  const {data, refresh} = useWorkspace(token, onError);
  const api = useMemo(() => createApi(token), [token]);

  async function connect() {
    setConnecting(true); setError('');
    try {
      const response = await fetch('/api/growth/v1/status', {headers: {Authorization: `Bearer ${draft.trim()}`}});
      const value = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(value.detail ?? 'CONNECTION_FAILED');
      setToken(draft.trim()); setDraft('');
    } catch (e) { setError(e instanceof Error ? e.message : 'CONNECTION_FAILED'); }
    finally { setConnecting(false); }
  }
  async function runDemo() {
    setBusy(true); setError('');
    try { await api('v2/simulation/demo?population=240', 'POST'); await refresh(); }
    catch (e) { setError(e instanceof Error ? e.message : 'DEMO_FAILED'); }
    finally { setBusy(false); }
  }
  async function toggleKill() {
    setBusy(true);
    try { await api('v1/control/kill-switch', 'PUT', {enabled: !(data.tenant?.killSwitch || data.legacy?.killSwitch)}); await refresh(); }
    catch (e) { setError(e instanceof Error ? e.message : 'CONTROL_FAILED'); }
    finally { setBusy(false); }
  }
  async function exportAudit() {
    try {
      const response = await fetch('/api/growth/v2/audit/export', {headers: {Authorization: `Bearer ${token}`}});
      if (!response.ok) throw new Error('AUDIT_EXPORT_DENIED');
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      link.href = url; link.download = 'growth-audit.ndjson'; link.click(); URL.revokeObjectURL(url);
    } catch (e) { setError(e instanceof Error ? e.message : 'AUDIT_EXPORT_DENIED'); }
  }
  const open = (id: string) => setSelected(id);
  const openCustomer = (ref: string) => { setCustomer(ref); setView('Customers'); };
  const navigate = (name: string) => { setView(name); };
  const isDomain = DOMAINS.some(d => d.name === view);
  const title = isDomain ? `${view} workspace` : PLATFORM.find(p => p.name === view)?.title ?? view;
  const killed = Boolean(data.tenant?.killSwitch || data.legacy?.killSwitch);
  const pendingApprovals = data.operations?.workflows.APPROVAL_PENDING ?? 0;

  return <div className="shell">
    <a className="skip" href="#main">Skip to content</a>
    <aside className="sidebar">
      <div className="brand"><Layers3 size={22} aria-hidden/>growth<span>os</span></div>
      <nav aria-label="Main navigation">
        <p className="nav-label">Platform</p>
        {PLATFORM.slice(0, 2).map(p => <NavItem key={p.name} name={p.name} icon={p.icon} current={view} go={navigate}/>)}
        <p className="nav-label">Domains</p>
        {DOMAINS.map(d => <NavItem key={d.name} name={d.name} icon={d.icon} current={view} go={navigate}/>)}
        <p className="nav-label">Operate</p>
        {PLATFORM.slice(2).map(p => <NavItem key={p.name} name={p.name} icon={p.icon} current={view} go={navigate}
          count={p.name === 'Governance' && pendingApprovals ? pendingApprovals : undefined}/>)}
      </nav>
      <div className="safety-card"><ShieldCheck size={18} aria-hidden/><strong>Governed by design</strong>
        <p>Deterministic policy authorizes every action. Synthetic data only.</p></div>
    </aside>
    <div className="main-wrap">
      <header className="topbar">
        <div className="breadcrumb">{data.tenant ? `${data.tenant.tenantId} · ${data.tenant.region} · ${data.tenant.policyVersion}` : 'Growth OS'}</div>
        <div className="top-actions">
          <span className="env-pill">Synthetic</span>
          {token && <button className="button subtle" onClick={() => void refresh()}><RefreshCw size={14}/>Refresh</button>}
        </div>
      </header>
      <main id="main">
        <div className="page-heading">
          <div><p className="eyebrow">Growth OS · Enterprise AI Growth &amp; Customer Experience Platform</p>
            <h1>{title}</h1><p>{isDomain ? domain(view).mission : SUBTITLE[view]}</p></div>
        </div>
        {error && <div className="error" role="alert">{label(error)}
          <button aria-label="Dismiss error" className="icon-button" onClick={() => setError('')}><X size={16}/></button></div>}
        {!token ? <section className="connection" aria-labelledby="connect-title">
          <LockKeyhole size={22} aria-hidden/>
          <div><h2 id="connect-title">Connect your local workspace</h2>
            <p>Run <code>make token</code> and paste the short-lived development token. It stays in memory for this tab only.</p>
            <form onSubmit={e => { e.preventDefault(); void connect(); }}>
              <label htmlFor="token">Local access token</label>
              <input id="token" type="password" autoComplete="off" value={draft} onChange={e => setDraft(e.target.value)}/>
              <button className="button primary" disabled={connecting || !draft.trim()}>Connect workspace</button>
            </form></div>
        </section> : <>
          <div className={killed ? 'live-strip paused' : 'live-strip'}><span className="dot"/>{killed ? 'Outbound actions paused' : 'Policy controls active'}
            <small>Updated {data.updated || '—'}</small></div>
          {!data.provisioned && <section className="panel"><div className="panel-body">
            <p>This tenant has no regional workspace yet. The cross-domain demo provisions a synthetic one.</p>
            <button className="button primary" disabled={busy} onClick={runDemo}>Run cross-domain demo</button></div></section>}
          {selected && <WorkflowDetail key={selected} id={selected} api={api} close={() => setSelected('')}
            changed={() => void refresh()} openCustomer={openCustomer} onError={onError} who={ref => nameOf(data, ref)}/>}
          {view === 'Overview' && <Overview data={data} busy={busy} runDemo={runDemo} open={open} navigate={navigate} openCustomer={openCustomer}/>}
          {isDomain && <DomainView info={domain(view)} data={data} api={api} open={open}/>}
          {view === 'Workflows' && <Workflows data={data} open={open} selected={selected}/>}
          {view === 'Customers' && <Customers data={data} api={api} customer={customer} setCustomer={setCustomer} open={open} onError={onError}/>}
          {view === 'Governance' && <Governance data={data} open={open} toggleKill={toggleKill} exportAudit={exportAudit} busy={busy}/>}
          {view === 'Agents' && <AgentRegistry api={api} open={open} onError={onError}/>}
          {view === 'Measurement' && <Measurement data={data}/>}
          {view === 'Value' && <Value api={api} onError={onError}/>}
          {view === 'Evals' && <Evals api={api} onError={onError}/>}
          {view === 'Integrations' && <Integrations data={data} api={api} onError={onError}/>}
          {view === 'Audit' && <Audit token={token} exportAudit={exportAudit} updated={data.updated}/>}
          {view === 'Recovery v1' && <LegacyRecovery api={api} tenantId={data.legacy?.tenantId ?? 'tenant-demo'} onError={onError}/>}
        </>}
        <footer className="page-footer"><span>Synthetic reference implementation · No live customer contact, spend or pricing changes</span>
          <span>Growth OS v0.6.0</span></footer>
      </main>
    </div>
  </div>;
}

function NavItem({name, icon: Icon, current, go, count}: {name: string; icon: typeof Layers3; current: string;
  go: (name: string) => void; count?: number}) {
  return <button className={current === name ? 'nav-item current' : 'nav-item'} aria-current={current === name ? 'page' : undefined}
    onClick={() => go(name)}><Icon size={17} aria-hidden/><span>{name}</span>{count ? <span className="nav-count">{count}</span> : null}</button>;
}
