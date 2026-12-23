import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, KeyRound, Loader2, Sparkles } from 'lucide-react';
import { fetchAISettings, removeAIKey, saveAIKey, saveAIModels } from '../api/client';
import type { AISettingsView, KnownModel } from '../api/client';

const OTHER = '__other__';
const SAME = 'same';   // item categorization only: use the suggestions model

const inputStyle: React.CSSProperties = {
  padding: '8px 12px', background: 'var(--bg-card)', border: '1px solid var(--border)',
  borderRadius: 'var(--radius-md)', color: 'var(--text-primary)', fontFamily: 'inherit', fontSize: '0.85rem',
};
const hint: React.CSSProperties = { fontSize: '0.8rem', color: 'var(--text-muted)' };
const usd = (value: number) => `$${value < 0.01 ? value.toFixed(4) : value.toFixed(3)}`;

/** A picker choice: '' (fall back), a known model ID, or OTHER with an entered ID. */
interface Choice { choice: string; custom: string }

function initialChoice(model: string, source: string, known: KnownModel[]): Choice {
  if (source === 'app-same') return { choice: SAME, custom: '' };
  if (source !== 'app') return { choice: '', custom: '' };
  return known.some((m) => m.id === model) ? { choice: model, custom: '' } : { choice: OTHER, custom: model };
}

const chosenId = (c: Choice) => (c.choice === OTHER ? c.custom.trim() : c.choice) || null;

/** AI key and models (saved in the app, over backend/.env), model prices, and this month's usage. */
export default function AISettings() {
  const queryClient = useQueryClient();
  const settings = useQuery({ queryKey: ['aiSettings'], queryFn: fetchAISettings });
  const data = settings.data;

  const refresh = (view: AISettingsView) => {
    queryClient.setQueryData(['aiSettings'], view);
    queryClient.invalidateQueries({ queryKey: ['aiUsage'] });
    queryClient.invalidateQueries({ queryKey: ['receiptStatus'] });
  };

  return (
    <div className="card" style={{ padding: 24 }}>
      <h3 style={{ marginBottom: 16, display: 'flex', alignItems: 'center', gap: 8 }}>
        <Sparkles size={18} color="var(--accent)" /> AI suggestions
      </h3>
      <p style={{ marginBottom: 12, fontSize: '0.85rem', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
        Claude suggests payees, categories and splits for rows that rules and history cannot settle, and reads
        receipts. It runs only when you ask, never overrides your edits, rules or confident history, and its
        suggestions always need review. A key or model saved here takes precedence over the server's environment
        variables (<code>backend/.env</code> when the app runs locally); the monthly budget is set there.
      </p>
      {settings.isError && <p style={{ color: 'var(--danger)', fontSize: '0.85rem' }}>{(settings.error as Error).message}</p>}
      {data && (
        <>
          <p style={{ fontSize: '0.85rem', color: data.feature.enabled ? 'var(--success)' : 'var(--text-muted)', marginBottom: 16 }}>
            {data.feature.enabled
              ? `On · suggestions with ${labelOf(data, data.ai_model)}, receipts read with ${labelOf(data, data.ai_extraction_model)}, items categorized with ${labelOf(data, data.ai_items_model)}`
              : data.feature.reason}
          </p>
          <KeyForm data={data} onSaved={refresh} />
          {/* remounted when the saved models change, so the pickers start from the saved values */}
          <ModelsForm key={[data.ai_model, data.model_source, data.ai_extraction_model, data.extraction_model_source,
            data.ai_items_model, data.items_model_source].join('|')}
            data={data} onSaved={refresh} />
          <Usage data={data} />
        </>
      )}
    </div>
  );
}

function labelOf(data: AISettingsView, id: string) {
  return data.known_models.find((m) => m.id === id)?.label ?? id;
}

function KeyForm({ data, onSaved }: { data: AISettingsView; onSaved: (view: AISettingsView) => void }) {
  const [key, setKey] = useState('');
  const save = useMutation({
    mutationFn: () => saveAIKey(key),
    onSuccess: (view) => { setKey(''); onSaved(view); },
  });
  const remove = useMutation({ mutationFn: removeAIKey, onSuccess: onSaved });
  const error = (save.error ?? remove.error) as Error | null;
  const busy = save.isPending || remove.isPending;
  const { key: status, encryption } = data;

  return (
    <div style={{ marginBottom: 16 }}>
      <div style={{ fontSize: '0.85rem', fontWeight: 600, marginBottom: 6, display: 'flex', alignItems: 'center', gap: 6 }}>
        <KeyRound size={14} /> API key
      </div>
      <p style={{ ...hint, marginBottom: 6 }}>
        {status.set
          ? <>Set · ends in …{status.last4} · from {status.source === 'app' ? 'this app' : "the server's settings"}</>
          : 'No key: AI is off.'}
      </p>
      {status.state === 'unreadable' && (
        <p style={{ color: 'var(--warning)', fontSize: '0.8rem', marginBottom: 6, display: 'flex', gap: 4, alignItems: 'center' }}>
          <AlertTriangle size={12} /> The key saved here can no longer be read (the server's encryption secret changed). Enter it again.
        </p>
      )}
      {!encryption.available && <p style={{ ...hint, marginBottom: 6 }}>{encryption.reason}</p>}
      <form
        style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}
        onSubmit={(e) => { e.preventDefault(); if (key.trim()) save.mutate(); }}
      >
        <input
          type="password" autoComplete="off" placeholder="sk-ant-…" value={key} onChange={(e) => setKey(e.target.value)}
          disabled={!encryption.available || busy} style={{ ...inputStyle, flex: '1 1 220px' }} aria-label="Claude API key"
        />
        <button type="submit" className="btn btn-primary" disabled={!encryption.available || busy || !key.trim()}>
          {save.isPending ? <><Loader2 size={14} className="loading-pulse" /> Checking…</> : status.source === 'app' ? 'Replace key' : 'Save key'}
        </button>
        {status.source === 'app' && (
          <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => remove.mutate()}>Remove</button>
        )}
      </form>
      <p style={{ ...hint, marginTop: 4 }}>The key is checked with Anthropic, stored encrypted, and never shown again.</p>
      {error && <p style={{ color: 'var(--danger)', fontSize: '0.85rem', marginTop: 6 }}>{error.message}</p>}
    </div>
  );
}

function ModelsForm({ data, onSaved }: { data: AISettingsView; onSaved: (view: AISettingsView) => void }) {
  const known = data.known_models;
  const [suggest, setSuggest] = useState<Choice>(() => initialChoice(data.ai_model, data.model_source, known));
  const [read, setRead] = useState<Choice>(() => initialChoice(data.ai_extraction_model, data.extraction_model_source, known));
  const [items, setItems] = useState<Choice>(() => initialChoice(data.ai_items_model, data.items_model_source, known));
  const save = useMutation({
    mutationFn: () => saveAIModels(chosenId(suggest), chosenId(read), chosenId(items)), onSuccess: onSaved,
  });

  const savedSuggest = data.model_source === 'app' ? data.ai_model : null;
  const savedRead = data.extraction_model_source === 'app' ? data.ai_extraction_model : null;
  const savedItems = data.items_model_source === 'app' ? data.ai_items_model : data.items_model_source === 'app-same' ? SAME : null;
  const changed = chosenId(suggest) !== savedSuggest || chosenId(read) !== savedRead || chosenId(items) !== savedItems;
  const fallback = data.fallback;
  const suggestDefault = `Default · ${labelOf(data, fallback.ai_model)} (${fallback.ai_model_source === 'env' ? 'server setting' : 'built in'})`;
  const readDefault = fallback.ai_extraction_model
    ? `Default · ${labelOf(data, fallback.ai_extraction_model)} (server setting)`
    : 'Same as suggestions';
  const itemsDefault = fallback.ai_items_model_source === 'env-same' ? 'Default · Same as suggestions (server setting)'
    : `Default · ${labelOf(data, fallback.ai_items_model)} (${fallback.ai_items_model_source === 'env' ? 'server setting' : 'built in'})`;

  return (
    <div style={{ marginBottom: 16 }}>
      <div style={{ fontSize: '0.85rem', fontWeight: 600, marginBottom: 6 }}>Models</div>
      <ModelPicker label="Suggestions" purpose="categorize" per="suggestion" value={suggest} onChange={setSuggest}
        defaultLabel={suggestDefault} known={known} />
      <ModelPicker label="Reading receipts" purpose="extract" per="receipt" value={read} onChange={setRead}
        defaultLabel={readDefault} known={known} />
      <ModelPicker label="Item categories" purpose="categorize_items" per="receipt" value={items} onChange={setItems}
        defaultLabel={itemsDefault} known={known} sameOption />
      <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
        <button className="btn btn-primary" disabled={!changed || save.isPending
          || [suggest, read, items].some((c) => c.choice === OTHER && !c.custom.trim())}
          onClick={() => save.mutate()}>
          {save.isPending ? <><Loader2 size={14} className="loading-pulse" /> Saving…</> : 'Save models'}
        </button>
      </div>
      {save.isError && <p style={{ color: 'var(--danger)', fontSize: '0.85rem', marginTop: 6 }}>{(save.error as Error).message}</p>}
    </div>
  );
}

interface PickerProps {
  label: string;
  purpose: 'categorize' | 'extract' | 'categorize_items';
  per: string;
  value: Choice;
  onChange: (value: Choice) => void;
  defaultLabel: string;
  known: KnownModel[];
  /** Offer "Same as suggestions" as an explicit choice (item categorization). */
  sameOption?: boolean;
}

function ModelPicker({ label, purpose, per, value, onChange, defaultLabel, known, sameOption }: PickerProps) {
  return (
    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', marginBottom: 8 }}>
      <label style={{ fontSize: '0.85rem', width: 130 }}>{label}</label>
      <select style={{ ...inputStyle, flex: '1 1 280px', minWidth: 0 }} value={value.choice} aria-label={`${label} model`}
        onChange={(e) => onChange({ ...value, choice: e.target.value })}>
        <option value="">{defaultLabel}</option>
        {sameOption && <option value={SAME}>Same as suggestions</option>}
        {known.map((m) => (
          <option key={m.id} value={m.id}>
            {m.label} · ${m.price_per_mtok.input} / ${m.price_per_mtok.output} per M tokens · ≈ {usd(m.estimate_usd[purpose])} per {per}
          </option>
        ))}
        <option value={OTHER}>Other model ID…</option>
      </select>
      {value.choice === OTHER && (
        <>
          <input style={{ ...inputStyle, flex: '1 1 180px' }} placeholder="claude-…" value={value.custom}
            onChange={(e) => onChange({ ...value, custom: e.target.value })} aria-label={`${label} model ID`} />
          <span style={hint}>Price unknown: estimated at a cautious price.</span>
        </>
      )}
    </div>
  );
}

function Usage({ data }: { data: AISettingsView }) {
  const usage = data.usage;
  const share = usage.budget_usd > 0 ? Math.min(1, usage.spent_usd / usage.budget_usd) : 0;
  const requests = Object.entries(usage.requests)
    .map(([k, v]) => `${v} ${k === 'extract' ? 'receipt readings' : k === 'categorize_items' ? 'item categorizations' : 'suggestions'}`)
    .join(', ');
  return (
    <>
      <div style={{ fontSize: '0.85rem', marginBottom: 6 }}>
        This month: <strong>${usage.spent_usd.toFixed(2)}</strong> of ${usage.budget_usd.toFixed(2)} ({requests || 'no requests'})
      </div>
      <div className="confidence-bar" style={{ width: '100%', height: 6 }}>
        <div className={`confidence-bar-fill ${share >= 1 ? 'low' : share >= 0.8 ? 'medium' : 'high'}`}
          style={{ width: `${share * 100}%` }} />
      </div>
      <p style={{ ...hint, marginTop: 6 }}>
        About {usd(usage.estimates_usd.categorize)} per suggestion, {usd(usage.estimates_usd.extract)} per receipt reading
        and {usd(usage.estimates_usd.categorize_items ?? 0)} per receipt's item categories
        {(!data.price_known.ai_model || !data.price_known.ai_extraction_model || !data.price_known.ai_items_model)
          && ' (cautious price for a model without a known price)'}.
        Requests stop when the budget is reached.
      </p>
    </>
  );
}
