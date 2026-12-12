import { useCallback, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Receipt, Link2, Unlink, X, ExternalLink, Tag, Sparkles, StickyNote } from 'lucide-react';
import type { AIEstimate, CategorySuggestion, ImportRowData, ReceiptView } from '../api/client';
import { categorizeReceipt, decideReceipt, estimateCategorizeReceipt } from '../api/client';
import { formatMilliunits } from '../lib/splits';
import { appendMemo } from '../lib/receipts';
import { useAnchoredPopover } from '../lib/useAnchoredPopover';

const POPOVER_WIDTH = 430;

const SIGNAL_LABELS: Record<string, string> = {
  amount: 'amount', partial_amount: 'items fit amount', date: 'date', merchant: 'merchant', card: 'card digits',
  reference: 'order reference',
};

const KIND_LABELS: Record<string, string> = {
  purchase: 'Purchase', refund: 'Refund', shipping: 'Shipping notice', payment: 'Payment notice',
};

interface Props {
  row: ImportRowData;
  onRowReplaced: (row: ImportRowData) => void;
  onOpenReceipt?: (receiptId: string) => void;
  /** Sets the receipt's single item category on the row; shown only when offered for the linked receipt. */
  onUseCategory?: (suggestion: CategorySuggestion) => Promise<void>;
  categorySuggestion?: CategorySuggestion | null;
  /** The row's current memo (edited or bank), and how to set the edited memo: offers the receipt's item text. */
  memo?: string;
  onUseMemo?: (memo: string) => void;
}

/** Receipt evidence for a row: a badge, and a popover with details and Link / Unlink / Reject. */
export default function ReceiptBadge({ row, onRowReplaced, onOpenReceipt, onUseCategory, categorySuggestion, memo, onUseMemo }: Props) {
  const receipts = row.receipts ?? [];
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [itemsEstimate, setItemsEstimate] = useState<{ receiptId: string; estimate: AIEstimate } | null>(null);
  const btnRef = useRef<HTMLButtonElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);
  const close = useCallback(() => setOpen(false), []);
  const placement = useAnchoredPopover(open, btnRef, popoverRef, POPOVER_WIDTH, close);

  if (receipts.length === 0) return null;
  const linked = receipts.some((r) => r.state === 'linked' && r.role === 'primary');

  const act = async (receipt: ReceiptView, action: 'link' | 'unlink' | 'reject') => {
    setBusy(true);
    setError(null);
    try {
      onRowReplaced(await decideReceipt(row.id, receipt.receipt_id, action));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  /** Estimate first, then categorize the receipt's items; the refreshed row brings the new receipt suggestions. */
  const step = async (task: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await task();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const askItemsEstimate = (receipt: ReceiptView) => step(async () => {
    setItemsEstimate({ receiptId: receipt.receipt_id, estimate: await estimateCategorizeReceipt(receipt.receipt_id, undefined, row.id) });
  });
  const categorizeItems = (receipt: ReceiptView) => step(async () => {
    setItemsEstimate(null);
    const out = await categorizeReceipt(receipt.receipt_id, undefined, row.id);
    if (out.row) onRowReplaced(out.row);
  });

  const applyCategory = async (suggestion: CategorySuggestion) => {
    if (!onUseCategory) return;
    setBusy(true);
    setError(null);
    try {
      await onUseCategory(suggestion);
      setOpen(false);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <button
        ref={btnRef}
        className={`badge ${linked ? 'badge-success' : 'badge-info'}`}
        style={{ border: 'none', cursor: 'pointer', marginLeft: 6 }}
        title={linked ? 'Receipt linked — click for details' : `${receipts.length} possible receipt(s) — click to choose`}
        onClick={(e) => { e.stopPropagation(); setOpen(!open); }}
      >
        <Receipt size={12} /> {linked ? 'Receipt' : `${receipts.length}?`}
      </button>
      {open && createPortal(
        <>
          {/* Portal events still bubble through React: keep them away from the row's cell editors */}
          <div style={{ position: 'fixed', inset: 0, zIndex: 9998 }} onMouseDown={() => setOpen(false)}
            onClick={(e) => e.stopPropagation()} />
          <div ref={popoverRef} onClick={(e) => e.stopPropagation()} style={{
            position: 'fixed', ...placement, zIndex: 9999, width: POPOVER_WIDTH, boxSizing: 'border-box',
            overflowY: 'auto', background: 'var(--bg-card)', border: '1px solid var(--border)',
            borderRadius: 'var(--radius-md)', padding: 12, boxShadow: 'var(--shadow-glow)', fontSize: '0.82rem',
          }}>
            <div>
            <div style={{ color: 'var(--text-muted)', marginBottom: 8 }}>
              Receipts add evidence only; the bank amount and date never change.
            </div>
            {receipts.map((r) => (
              <div key={r.receipt_id} style={{ borderTop: '1px solid var(--border)', padding: '8px 0' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                  <strong>{r.merchant || 'Unknown merchant'}</strong>
                  <span>{r.total_milliunits != null ? `${r.currency} ${formatMilliunits(r.total_milliunits)}` : ''}</span>
                </div>
                <div style={{ color: 'var(--text-secondary)' }}>
                  {KIND_LABELS[r.kind] ?? r.kind}{r.purchase_date ? ` · ${r.purchase_date}` : ''}
                  {r.reference ? ` · ${r.reference}` : ''}{r.mailboxes.length ? ` · from ${r.mailboxes.join(', ')}` : ''}
                  {r.status === 'needs_check' && <span style={{ color: 'var(--warning)' }}> · totals disagree, check it</span>}
                </div>
                {r.items.length > 0 && (
                  <ul style={{ margin: '4px 0', paddingLeft: 18, color: 'var(--text-secondary)' }}>
                    {r.items.slice(0, 8).map((item, i) => (
                      <li key={i}>{item.description} — {formatMilliunits(item.amount_milliunits)}</li>
                    ))}
                    {r.items.length > 8 && <li>… {r.items.length - 8} more</li>}
                  </ul>
                )}
                <div style={{ color: 'var(--text-muted)' }}>
                  {r.role === 'supporting' ? 'Supports the linked purchase' : `Match ${(r.score * 100).toFixed(0)}%: `}
                  {r.role === 'primary' && Object.keys(r.signals).map((k) => SIGNAL_LABELS[k] ?? k).join(', ')}
                  {r.state === 'linked' ? (r.origin === 'auto' ? ' · linked automatically' : ' · linked by you') : ''}
                </div>
                <div style={{ display: 'flex', gap: 6, marginTop: 6, flexWrap: 'wrap' }}>
                  {r.state === 'linked' && r.role === 'primary' && categorySuggestion && onUseCategory && (
                    <button className="btn btn-secondary" style={{ fontSize: '0.78rem', padding: '3px 10px' }}
                      disabled={busy} onClick={() => applyCategory(categorySuggestion)}
                      title="All receipt items have this category: set it on the row">
                      <Tag size={12} /> Use receipt category ({categorySuggestion.category_name})
                    </button>
                  )}
                  {r.state === 'linked' && r.role === 'primary' && onUseMemo && (() => {
                    const next = appendMemo(memo, r.memo_suggestion);
                    return next && (
                      <button className="btn btn-secondary" style={{ fontSize: '0.78rem', padding: '3px 10px' }}
                        disabled={busy} onClick={() => { onUseMemo(next); setOpen(false); }}
                        title={`Add "${r.memo_suggestion}" to the memo; the category is not changed`}>
                        <StickyNote size={12} /> {r.items.length === 1 ? 'Add item to memo' : 'Add items to memo'}
                      </button>
                    );
                  })()}
                  {r.state === 'linked' && r.role === 'primary' && r.can_categorize_items && (
                    <button className="btn btn-ghost" style={{ fontSize: '0.78rem', padding: '3px 10px' }}
                      disabled={busy} onClick={() => askItemsEstimate(r)}
                      title="Ask AI for the categories of this receipt's items, then use them for this transaction">
                      <Sparkles size={12} /> Categorize with AI
                    </button>
                  )}
                  {r.state !== 'linked' && (
                    <button className="btn btn-secondary" style={{ fontSize: '0.78rem', padding: '3px 10px' }}
                      disabled={busy} onClick={() => act(r, 'link')}>
                      <Link2 size={12} /> Link
                    </button>
                  )}
                  {r.state === 'linked' && (
                    <button className="btn btn-ghost" style={{ fontSize: '0.78rem', padding: '3px 10px' }}
                      disabled={busy} onClick={() => act(r, 'unlink')}>
                      <Unlink size={12} /> Unlink
                    </button>
                  )}
                  <button className="btn btn-ghost" style={{ fontSize: '0.78rem', padding: '3px 10px', color: 'var(--danger)' }}
                    disabled={busy} onClick={() => act(r, 'reject')}>
                    <X size={12} /> Not this purchase
                  </button>
                  {onOpenReceipt && (
                    <button className="btn btn-ghost" style={{ fontSize: '0.78rem', padding: '3px 10px' }}
                      onClick={() => { setOpen(false); onOpenReceipt(r.receipt_id); }} title="Open on the Receipts page">
                      <ExternalLink size={12} /> Details
                    </button>
                  )}
                </div>
                {itemsEstimate?.receiptId === r.receipt_id && (
                  <div style={{ background: 'var(--bg-surface)', borderRadius: 'var(--radius-sm)', padding: 8, marginTop: 6 }}>
                    {itemsEstimate.estimate.requests === 0
                      ? 'Every item already has a category you chose on the receipt.'
                      : <>One AI request{itemsEstimate.estimate.model ? ` with ${itemsEstimate.estimate.model}` : ''}, about
                        ${itemsEstimate.estimate.estimate_usd.toFixed(3)} (${itemsEstimate.estimate.remaining_usd.toFixed(2)} of
                        ${itemsEstimate.estimate.budget_usd.toFixed(2)} left this month). The transaction itself is not changed.</>}
                    <div style={{ display: 'flex', gap: 6, marginTop: 6 }}>
                      {itemsEstimate.estimate.requests > 0 && (
                        <button className="btn btn-primary" style={{ fontSize: '0.78rem', padding: '3px 10px' }}
                          disabled={busy} onClick={() => categorizeItems(r)}>Categorize</button>
                      )}
                      <button className="btn btn-ghost" style={{ fontSize: '0.78rem', padding: '3px 10px' }}
                        onClick={() => setItemsEstimate(null)}>Cancel</button>
                    </div>
                  </div>
                )}
              </div>
            ))}
            {error && <div style={{ color: 'var(--danger)' }}>{error}</div>}
            </div>
          </div>
        </>,
        document.body,
      )}
    </>
  );
}
