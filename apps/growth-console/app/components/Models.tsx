import {useCallback, useEffect, useState} from 'react';
import type {Api} from '../lib/api';
import type {ModelCatalog, ModelProfile} from '../lib/types';
import {Badge, Empty, Panel} from './ui';

const PROVIDER: Record<ModelProfile['provider'], string> = {
  builtin: 'Built in', openai_compatible: 'OpenAI-compatible endpoint', azure_foundry: 'Microsoft Foundry',
};
const TIER_TONE: Record<ModelProfile['tier'], string> = {baseline: 'gray', efficient: 'blue', balanced: 'teal', frontier: 'violet'};

function price(p: ModelProfile): string {
  if (p.inputPricePerMTok === null || p.outputPricePerMTok === null) return 'Not declared';
  if (Number(p.inputPricePerMTok) === 0 && Number(p.outputPricePerMTok) === 0) return 'No model cost';
  return `${p.currency} ${p.inputPricePerMTok} in / ${p.outputPricePerMTok} out per 1M tokens`;
}

/** Tenant choice of approved models for reasoning and message content (ADR-013). */
export function Models({api, onError}: {api: Api; onError: (m: string) => void}) {
  const [catalog, setCatalog] = useState<ModelCatalog | null>(null);
  const [choice, setChoice] = useState({reasoningModel: '', contentModel: ''});
  const [saved, setSaved] = useState('');
  const load = useCallback(() => api<ModelCatalog>('v2/models').then(v => { setCatalog(v); setChoice(v.selection); })
    .catch(e => onError(e instanceof Error ? e.message : 'MODELS_FAILED')), [api, onError]);
  useEffect(() => { void load(); }, [load]);
  const save = async () => {
    try {
      await api('v2/models/selection', 'PUT', choice);
      setSaved('Model selection saved and recorded in the audit log.');
      await load();
    } catch (e) { onError(e instanceof Error ? e.message : 'MODEL_SELECTION_FAILED'); }
  };
  const options = (use: 'reasoning' | 'content') => catalog?.profiles.filter(p => p.uses.includes(use)) ?? [];
  const changed = catalog && (choice.reasoningModel !== catalog.selection.reasoningModel || choice.contentModel !== catalog.selection.contentModel);
  return <Panel title="AI models" subtitle="Choose the approved model that reasons and the one that writes message copy, for the intelligence and price you want">
    {!catalog ? <Empty>Loading models…</Empty> : <>
      <div className="filters">
        <div><label htmlFor="reasoning-model">Reasoning (next best action)</label>
          <select id="reasoning-model" value={choice.reasoningModel} onChange={e => { setSaved(''); setChoice({...choice, reasoningModel: e.target.value}); }}>
            {options('reasoning').map(p => <option key={p.id} value={p.id}>{p.label}</option>)}
          </select></div>
        <div><label htmlFor="content-model">Content (message copy in approved templates)</label>
          <select id="content-model" value={choice.contentModel} onChange={e => { setSaved(''); setChoice({...choice, contentModel: e.target.value}); }}>
            {options('content').map(p => <option key={p.id} value={p.id}>{p.label}</option>)}
          </select></div>
        <div className="filter-action"><button className="button" disabled={!changed} onClick={() => void save()}>Save selection</button></div>
      </div>
      {saved && <p className="hint" role="status">{saved}</p>}
      <ul className="connector-list">{catalog.profiles.map(p => <li key={p.id} className="connector-row">
        <div className="row"><strong>{p.label}</strong>
          <span className="chips">
            <Badge tone={TIER_TONE[p.tier]}>{p.tier === 'baseline' ? 'Baseline' : `${p.tier[0].toUpperCase()}${p.tier.slice(1)} tier`}</Badge>
            {catalog.selection.reasoningModel === p.id && <Badge tone="green">Reasoning</Badge>}
            {catalog.selection.contentModel === p.id && <Badge tone="green">Content</Badge>}
          </span></div>
        <p className="hint">{PROVIDER[p.provider]}{p.model && <> · <code>{p.model}</code></>}{p.region && <> · {p.region}</>} · {price(p)} · used for {p.uses.join(' and ')}</p>
        {p.description && <p className="hint">{p.description}</p>}
      </li>)}</ul>
      <p className="hint">Your platform operator approves which models appear here. Credentials stay in the secret store, and models stay in your region. Whichever model you choose, it only advises and writes inside approved templates: rules, consent and approvals still decide every action, and the deterministic baseline takes over if a model fails.</p>
    </>}
  </Panel>;
}
