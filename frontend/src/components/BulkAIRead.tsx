import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, Loader2, Sparkles, Square, X } from 'lucide-react';
import { estimateRereadJob, fetchAIUsage, fetchCurrentRereadJob, startRereadJob, stopRereadJob } from '../api/client';
import type { ReceiptSelection, RereadJob } from '../api/client';

const ACTIVE = ['running', 'stopping'];
const DISMISSED_KEY = 'ynab-flow:dismissed-reread-job';

/** claude-haiku-5-5 -> Claude Haiku 5.5 */
function modelLabel(id: string) {
  const parts = id.split('-');
  return parts.length > 2 ? `Claude ${parts[1][0].toUpperCase()}${parts[1].slice(1)} ${parts.slice(2).join('.')}` : id;
}

function readDismissed(): string | null {
  try { return localStorage.getItem(DISMISSED_KEY); } catch { return null; }
}

interface Props {
  selection: ReceiptSelection | null;
  count: number;
  onStarted: () => void;
  onOpenReceipt: (id: string) => void;
}

/** "Read N with AI" for the selected receipts: estimate, start, progress (survives a reload), stop and summary. */
export default function BulkAIRead({ selection, count, onStarted, onOpenReceipt }: Props) {
  const queryClient = useQueryClient();
  const usage = useQuery({ queryKey: ['aiUsage'], queryFn: fetchAIUsage });
  const current = useQuery({
    queryKey: ['rereadJob'],
    queryFn: fetchCurrentRereadJob,
    refetchInterval: (q) => (q.state.data?.job && ACTIVE.includes(q.state.data.job.status) ? 2000 : false),
  });
  const job = current.data?.job ?? null;
  const running = !!job && ACTIVE.includes(job.status);
  const [dismissed, setDismissed] = useState<string | null>(readDismissed);

  // When a run finishes, the list, receipt details and usage are stale
  const previous = useRef<string | undefined>(undefined);
  useEffect(() => {
    const status = job?.status;
    if (previous.current && ACTIVE.includes(previous.current) && status && !ACTIVE.includes(status)) {
      for (const key of ['receipts', 'receipt', 'receiptStatus', 'aiUsage', 'aiSettings']) {
        queryClient.invalidateQueries({ queryKey: [key] });
      }
    }
    previous.current = status;
  }, [job?.status, queryClient]);

  const estimate = useMutation({ mutationFn: (s: ReceiptSelection) => estimateRereadJob(s) });
  const start = useMutation({
    mutationFn: (s: ReceiptSelection) => startRereadJob(s),
    onSuccess: (started) => {
      queryClient.setQueryData(['rereadJob'], { job: started });
      estimate.reset();
      onStarted();
    },
  });
  const stop = useMutation({
    mutationFn: (id: string) => stopRereadJob(id),
    onSuccess: (stopped) => queryClient.setQueryData(['rereadJob'], { job: stopped }),
  });

  const feature = usage.data?.feature;
  const aiOff = feature && !feature.enabled;
  const dismiss = (id: string) => {
    setDismissed(id);
    try { localStorage.setItem(DISMISSED_KEY, id); } catch { /* the summary just shows again after a reload */ }
  };

  return (
    <>
      {count > 0 && !running && (
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginBottom: 10 }}>
          <span style={{ fontSize: '0.85rem' }}><strong>{count}</strong> selected</span>
          <button className="btn btn-primary" disabled={!selection || !!aiOff || estimate.isPending}
            title={aiOff ? feature?.reason : undefined} onClick={() => selection && estimate.mutate(selection)}>
            {estimate.isPending ? <Loader2 size={14} className="loading-pulse" /> : <Sparkles size={14} />} Read {count} with AI
          </button>
          {aiOff && <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>{feature?.reason}</span>}
        </div>
      )}
      {estimate.isError && <p style={{ color: 'var(--danger)', fontSize: '0.85rem', marginBottom: 10 }}>{(estimate.error as Error).message}</p>}
      {estimate.data && selection && !running && (
        <div className="card" style={{ padding: 12, marginBottom: 10, background: 'var(--bg-surface)' }}>
          <p style={{ fontSize: '0.85rem', marginBottom: 8, lineHeight: 1.5 }}>
            Read <strong>{estimate.data.requests}</strong> receipt(s) with {modelLabel(estimate.data.model ?? '')}:
            {' '}about <strong>${estimate.data.estimate_usd.toFixed(3)}</strong>
            {estimate.data.price_known === false && ' (price unknown, cautious estimate)'}.
            {' '}${estimate.data.remaining_usd.toFixed(2)} left of ${estimate.data.budget_usd.toFixed(2)} this month.
            {estimate.data.left_out > 0 && <> {estimate.data.left_out} message(s) marked not a receipt are left out.</>}
          </p>
          <div style={{ display: 'flex', gap: 8 }}>
            <button className="btn btn-primary" disabled={start.isPending || estimate.data.requests === 0}
              onClick={() => start.mutate(selection)}>
              {start.isPending ? <Loader2 size={14} className="loading-pulse" /> : <Sparkles size={14} />} Start
            </button>
            <button className="btn btn-ghost" onClick={() => estimate.reset()}>Cancel</button>
          </div>
          {start.isError && <p style={{ color: 'var(--danger)', fontSize: '0.85rem', marginTop: 8 }}>{(start.error as Error).message}</p>}
        </div>
      )}
      {job && (running || job.id !== dismissed) && (
        <JobCard job={job} running={running} stopping={stop.isPending} onStop={() => stop.mutate(job.id)}
          onDismiss={() => dismiss(job.id)} onOpenReceipt={onOpenReceipt} />
      )}
      {stop.isError && <p style={{ color: 'var(--danger)', fontSize: '0.85rem', marginBottom: 10 }}>{(stop.error as Error).message}</p>}
    </>
  );
}

interface CardProps {
  job: RereadJob;
  running: boolean;
  stopping: boolean;
  onStop: () => void;
  onDismiss: () => void;
  onOpenReceipt: (id: string) => void;
}

function JobCard({ job, running, stopping, onStop, onDismiss, onOpenReceipt }: CardProps) {
  const share = job.total > 0 ? (job.done + job.failed) / job.total : 1;
  const color = job.status === 'error' || job.budget_reached ? 'var(--danger)' : running ? 'var(--text-secondary)' : 'var(--success)';
  return (
    <div className="card" style={{ padding: 12, marginBottom: 10, background: 'var(--bg-surface)' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6, flexWrap: 'wrap' }}>
        {running ? <Loader2 size={14} className="loading-pulse" /> : <Sparkles size={14} color="var(--accent)" />}
        <strong style={{ fontSize: '0.85rem' }}>
          {running ? (job.status === 'stopping' ? 'Stopping AI read…' : 'Reading receipts with AI') : 'AI read finished'}
        </strong>
        <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
          {job.done} read · {job.failed} failed · {job.remaining} {running ? 'remaining' : 'not read'}
          {job.left_out > 0 && ` · ${job.left_out} left out`} · {modelLabel(job.model)}
        </span>
        <span style={{ marginLeft: 'auto', display: 'flex', gap: 6 }}>
          {running && (
            <button className="btn btn-ghost" disabled={stopping || job.status === 'stopping'} onClick={onStop}>
              <Square size={12} /> Stop
            </button>
          )}
          {!running && <button className="btn btn-ghost" onClick={onDismiss} aria-label="Dismiss"><X size={14} /></button>}
        </span>
      </div>
      <div className="confidence-bar" style={{ width: '100%', height: 6, marginBottom: 6 }}>
        <div className={`confidence-bar-fill ${job.failed > 0 || job.budget_reached ? 'medium' : 'high'}`} style={{ width: `${share * 100}%` }} />
      </div>
      <p style={{ fontSize: '0.8rem', color }}>{job.message}</p>
      {job.errors.length > 0 && (
        <ul style={{ margin: '6px 0 0 16px', fontSize: '0.8rem', color: 'var(--text-secondary)' }}>
          {job.errors.map((e) => (
            <li key={e.receipt_id}>
              <AlertTriangle size={11} color="var(--danger)" />{' '}
              <button style={{ background: 'none', border: 0, padding: 0, color: 'var(--accent)', cursor: 'pointer' }}
                onClick={() => onOpenReceipt(e.receipt_id)}>{e.label || 'Receipt'}</button>: {e.reason}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
