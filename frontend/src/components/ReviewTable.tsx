import { Fragment, useState, useMemo, useCallback, useRef } from 'react';
import { createPortal } from 'react-dom';
import type { ImportRowData, CategoryGroup, CategorySuggestion, PayeeItem } from '../api/client';
import { clearSplits } from '../api/client';
import { CategoryPicker, PayeePicker } from './SearchablePicker';
import SplitEditor, { type SplitSuggestion } from './SplitEditor';
import ReceiptBadge from './ReceiptBadge';
import {
  CheckCircle, AlertTriangle, HelpCircle, Zap, Clock, Brain,
  Check, X, Eye, EyeOff, Filter, CheckCheck, Search,
  ArrowUp, ArrowDown, ArrowUpDown, Flag, Split, Sparkles,
} from 'lucide-react';

/* ---- Review state per row ---- */
export type ReviewStatus = 'pending' | 'accepted' | 'ignored';

export type FlagColor = '' | 'red' | 'orange' | 'yellow' | 'green' | 'blue' | 'purple';

export interface ReviewedRow extends Omit<ImportRowData, "status"> {
  id: string;
  status: ReviewStatus;
  editedPayee: string;
  editedCategory: string;
  editedCategoryId: string | null;
  editedMemo: string;
  flagColor: FlagColor;
}

/** "Use receipt split" from the linked receipt's items that fit this row. */
function receiptSplitSuggestions(row: ImportRowData): SplitSuggestion[] {
  const linked = (row.receipts ?? []).find((r) => r.state === 'linked' && r.role === 'primary');
  return linked && linked.split_suggestion.length >= 2
    ? [{ label: 'Use receipt split', lines: linked.split_suggestion }]
    : [];
}

/** The linked receipt's single item category, unless the row already has exactly that category and no split. */
function receiptCategorySuggestion(row: ReviewedRow): CategorySuggestion | null {
  const linked = (row.receipts ?? []).find((r) => r.state === 'linked' && r.role === 'primary');
  const suggestion = linked?.category_suggestion ?? null;
  const current = row.editedCategoryId ?? row.category_id;
  return suggestion && (suggestion.category_id !== current || (row.splits?.length ?? 0) > 0) ? suggestion : null;
}

const AI_PROBLEMS: Record<string, string> = {
  invalid: 'AI invalid', refused: 'AI declined', error: 'AI failed', skipped_budget: 'AI budget reached',
};

/** Tooltip text: the AI's reasons and evidence, plus suggestions that lost to higher-ranked sources. */
function evidenceTooltip(row: ImportRowData): string {
  const parts = [row.explanation];
  if (row.ai?.status === 'suggested') {
    parts.push(`AI (${row.ai.uncertainty} uncertainty): ${row.ai.explanation ?? ''}`);
    if (row.ai.evidence.length) parts.push(`AI evidence: ${row.ai.evidence.map((e) => `${e.kind}: ${e.ref}`).join('; ')}`);
  }
  for (const target of ['payee', 'category'] as const) {
    const alts = row.alternatives?.[target] ?? [];
    if (alts.length) {
      parts.push(`Other ${target} suggestions: ${alts.map((a) => `${a.value} (${a.source.replace('_', ' ')} ${(a.confidence * 100).toFixed(0)}%)`).join(', ')}`);
    }
  }
  return parts.filter(Boolean).join('\n');
}

function aiSplitSuggestions(row: ImportRowData): SplitSuggestion[] {
  return row.ai?.status === 'suggested' && row.ai.splits.length >= 2
    ? [{ label: 'Use AI split', lines: row.ai.splits }]
    : [];
}

/* ---- Filter options ---- */
type FilterKey = 'all' | 'pending' | 'accepted' | 'ignored';

const sourceIcon = (source: string) => {
  switch (source) {
    case 'rule': return <Zap size={14} />;
    case 'exact_history': return <CheckCircle size={14} />;
    case 'fuzzy_history': return <Clock size={14} />;
    case 'ml': return <Brain size={14} />;
    case 'ai': return <Sparkles size={14} />;
    default: return <HelpCircle size={14} />;
  }
};

const sourceBadge = (source: string) => {
  const map: Record<string, string> = {
    rule: 'badge-accent',
    exact_history: 'badge-success',
    fuzzy_history: 'badge-info',
    ml: 'badge-warning',
    ai: 'badge-accent',
    unclassified: 'badge-danger',
  };
  return map[source] || 'badge-danger';
};

const sourceTooltip = (source: string) => {
  const tips: Record<string, string> = {
    rule: 'Matched by a user-defined deterministic rule (confidence 1.0)',
    exact_history: 'Exact match found in historical YNAB transactions',
    fuzzy_history: 'Similar match found in historical transactions using fuzzy text matching',
    ml: 'Predicted by the machine-learning classifier (TF-IDF + Logistic Regression)',
    ai: 'Suggested by AI. AI suggestions always need your review',
    unclassified: 'No match found — requires manual classification',
  };
  return tips[source] || 'Unknown classification source';
};

const confLevel = (c: number) =>
  c >= 0.95 ? 'high' : c >= 0.75 ? 'medium' : 'low';

function formatAmount(amount: number) {
  const abs = Math.abs(amount).toFixed(2);
  return amount >= 0 ? `+${abs}` : `-${abs}`;
}

/* ---- Flag colors ---- */
const FLAG_COLORS: { value: FlagColor; color: string; label: string }[] = [
  { value: '', color: 'transparent', label: 'No flag' },
  { value: 'red', color: '#e54545', label: 'Red' },
  { value: 'orange', color: '#e5a545', label: 'Orange' },
  { value: 'yellow', color: '#e5d545', label: 'Yellow' },
  { value: 'green', color: '#45b545', label: 'Green' },
  { value: 'blue', color: '#4595e5', label: 'Blue' },
  { value: 'purple', color: '#9545e5', label: 'Purple' },
];

function FlagPicker({ value, onChange }: { value: FlagColor; onChange: (c: FlagColor) => void }) {
  const [open, setOpen] = useState(false);
  const btnRef = useRef<HTMLButtonElement>(null);
  const [pos, setPos] = useState<{ top: number; left: number }>({ top: 0, left: 0 });
  const current = FLAG_COLORS.find((f) => f.value === value) || FLAG_COLORS[0];

  const handleOpen = useCallback(() => {
    setOpen((prev) => {
      if (!prev && btnRef.current) {
        const rect = btnRef.current.getBoundingClientRect();
        setPos({ top: rect.bottom + 4, left: rect.left });
      }
      return !prev;
    });
  }, []);

  return (
    <>
      <button
        ref={btnRef}
        className="btn btn-ghost"
        style={{ padding: '2px 4px', lineHeight: 1 }}
        onClick={handleOpen}
        title={current.label}
      >
        <Flag size={14} fill={value ? current.color : 'none'} color={value ? current.color : 'var(--text-muted)'} />
      </button>
      {open && createPortal(
        <>
          <div
            style={{ position: 'fixed', inset: 0, zIndex: 9998 }}
            onMouseDown={(e) => { e.preventDefault(); e.stopPropagation(); setOpen(false); }}
          />
          <div style={{
            position: 'fixed', top: pos.top, left: pos.left, zIndex: 9999,
            background: 'var(--bg-card)', border: '1px solid var(--border)',
            borderRadius: 'var(--radius-md)', padding: 4,
            display: 'flex', gap: 2, boxShadow: 'var(--shadow-glow)',
          }}>
            {FLAG_COLORS.map((f) => (
              <button
                key={f.value || 'none'}
                className="btn btn-ghost"
                style={{
                  padding: 4, lineHeight: 1, borderRadius: 'var(--radius-sm)',
                  outline: value === f.value ? '2px solid var(--accent)' : 'none',
                }}
                title={f.label}
                onClick={() => { onChange(f.value); setOpen(false); }}
              >
                {f.value ? (
                  <div style={{ width: 14, height: 14, borderRadius: '50%', background: f.color }} />
                ) : (
                  <X size={14} color="var(--text-muted)" />
                )}
              </button>
            ))}
          </div>
        </>,
        document.body,
      )}
    </>
  );
}

/* ---- Props ---- */
interface Props {
  rows: ReviewedRow[];
  categoryGroups: CategoryGroup[];
  payees: PayeeItem[];
  onUpdateRow: (index: number, update: Partial<ReviewedRow>) => void;
  onBulkAction: (indices: number[], status: ReviewStatus) => void;
  onCreateRule?: (row: ReviewedRow) => void;
  changedRows?: Set<number>;
  onRowReplaced?: (row: ImportRowData) => void;
  onOpenReceipt?: (receiptId: string) => void;
  splitSuggestions?: (row: ReviewedRow) => SplitSuggestion[];
}

type SortKey = 'date' | 'memo' | 'amount' | 'payee' | 'category' | 'source_category' | 'source' | 'confidence' | 'status';
type SortDir = 'asc' | 'desc';
type EditableField = 'memo' | 'payee' | 'category';

export default function ReviewTable({ rows, categoryGroups, payees, onUpdateRow, onBulkAction, onCreateRule, changedRows, onRowReplaced, onOpenReceipt, splitSuggestions }: Props) {
  const [filter, setFilter] = useState<FilterKey>('all');
  const [search, setSearch] = useState('');
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [selectedRow, setSelectedRow] = useState<number | null>(null);
  const [editingCell, setEditingCell] = useState<{ row: number; field: EditableField } | null>(null);
  const [sortKey, setSortKey] = useState<SortKey | null>(null);
  const [sortDir, setSortDir] = useState<SortDir>('asc');
  const [splitRowId, setSplitRowId] = useState<string | null>(null);

  /** Set the receipt's category on the row (clearing saved split lines first); the status is unchanged. */
  const applyReceiptCategory = useCallback(async (row: ReviewedRow, index: number, suggestion: CategorySuggestion) => {
    if ((row.splits?.length ?? 0) > 0 && onRowReplaced) onRowReplaced(await clearSplits(row.id));
    onUpdateRow(index, { editedCategory: suggestion.category_name, editedCategoryId: suggestion.category_id });
    setSplitRowId(null);
  }, [onRowReplaced, onUpdateRow]);
  const categoryNames = useMemo(
    () => new Map(categoryGroups.flatMap((g) => g.categories.map((c) => [c.id, c.name] as const))),
    [categoryGroups],
  );

  const toggleSort = useCallback((key: SortKey) => {
    if (sortKey === key) {
      setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortKey(key);
      setSortDir('asc');
    }
  }, [sortKey]);

  /* ---- Filtering + Sorting ---- */
  const filtered = useMemo(() => {
    const result = rows
      .map((r, i) => ({ row: r, originalIndex: i }))
      .filter(({ row }) => {
        if (filter !== 'all' && row.status !== filter) return false;
        if (search) {
          const q = search.toLowerCase();
          return (
            row.original_memo.toLowerCase().includes(q) ||
            row.merchant_stem.toLowerCase().includes(q) ||
            (row.editedPayee || '').toLowerCase().includes(q) ||
            (row.editedCategory || '').toLowerCase().includes(q) ||
            row.source_category.toLowerCase().includes(q)
          );
        }
        return true;
      });

    if (sortKey) {
      const dir = sortDir === 'asc' ? 1 : -1;
      result.sort((a, b) => {
        let va: string | number, vb: string | number;
        switch (sortKey) {
          case 'date': va = a.row.date; vb = b.row.date; break;
          case 'memo': va = (a.row.merchant_stem || a.row.cleaned_memo).toLowerCase(); vb = (b.row.merchant_stem || b.row.cleaned_memo).toLowerCase(); break;
          case 'amount': va = a.row.amount; vb = b.row.amount; break;
          case 'payee': va = (a.row.editedPayee || '').toLowerCase(); vb = (b.row.editedPayee || '').toLowerCase(); break;
          case 'category': va = (a.row.editedCategory || '').toLowerCase(); vb = (b.row.editedCategory || '').toLowerCase(); break;
          case 'source_category': va = (a.row.source_category || '').toLowerCase(); vb = (b.row.source_category || '').toLowerCase(); break;
          case 'source': va = a.row.source; vb = b.row.source; break;
          case 'confidence': va = a.row.confidence; vb = b.row.confidence; break;
          case 'status': va = a.row.status; vb = b.row.status; break;
          default: return 0;
        }
        if (va < vb) return -1 * dir;
        if (va > vb) return 1 * dir;
        return 0;
      });
    }

    return result;
  }, [rows, filter, search, sortKey, sortDir]);

  /* ---- Selection ---- */
  const toggleSelect = (idx: number) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(idx)) next.delete(idx);
      else next.add(idx);
      return next;
    });
  };

  const selectAll = () => {
    if (selected.size === filtered.length) {
      setSelected(new Set());
    } else {
      setSelected(new Set(filtered.map((f) => f.originalIndex)));
    }
  };

  const pendingCount = rows.filter((r) => r.status === 'pending').length;
  const acceptedCount = rows.filter((r) => r.status === 'accepted').length;
  const ignoredCount = rows.filter((r) => r.status === 'ignored').length;

  if (rows.length === 0) return null;

  return (
    <div>
      {/* ---- Toolbar ---- */}
      <div style={{
        display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 12,
        marginBottom: 16,
      }}>
        {/* Filter buttons */}
        <div style={{ display: 'flex', gap: 4 }}>
          <button
            className={`btn btn-ghost ${filter === 'all' ? 'btn-secondary' : ''}`}
            onClick={() => setFilter('all')}
            style={{ fontSize: '0.8rem', padding: '6px 12px' }}
          >
            <Filter size={14} /> All ({rows.length})
          </button>
          <button
            className={`btn btn-ghost ${filter === 'pending' ? 'btn-secondary' : ''}`}
            onClick={() => setFilter('pending')}
            style={{ fontSize: '0.8rem', padding: '6px 12px' }}
          >
            <AlertTriangle size={14} /> Pending ({pendingCount})
          </button>
          <button
            className={`btn btn-ghost ${filter === 'accepted' ? 'btn-secondary' : ''}`}
            onClick={() => setFilter('accepted')}
            style={{ fontSize: '0.8rem', padding: '6px 12px' }}
          >
            <Check size={14} /> Accepted ({acceptedCount})
          </button>
          <button
            className={`btn btn-ghost ${filter === 'ignored' ? 'btn-secondary' : ''}`}
            onClick={() => setFilter('ignored')}
            style={{ fontSize: '0.8rem', padding: '6px 12px' }}
          >
            <EyeOff size={14} /> Ignored ({ignoredCount})
          </button>
        </div>

        {/* Search */}
        <div style={{ flex: 1, minWidth: 200, position: 'relative' }}>
          <Search size={16} style={{
            position: 'absolute', left: 10, top: '50%', transform: 'translateY(-50%)',
            color: 'var(--text-muted)',
          }} />
          <input
            type="text"
            placeholder="Search memo, payee, category…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            style={{
              width: '100%', padding: '8px 12px 8px 34px',
              background: 'var(--bg-card)', border: '1px solid var(--border)',
              borderRadius: 'var(--radius-md)', color: 'var(--text-primary)',
              fontFamily: 'inherit', fontSize: '0.85rem',
              outline: 'none',
            }}
          />
        </div>

        {/* Bulk actions */}
        {selected.size > 0 && (
          <div style={{ display: 'flex', gap: 8 }}>
            <button
              className="btn btn-primary"
              style={{ fontSize: '0.8rem', padding: '6px 14px' }}
              onClick={() => {
                onBulkAction(Array.from(selected), 'accepted');
                setSelected(new Set());
              }}
            >
              <CheckCheck size={14} /> Accept {selected.size}
            </button>
            <button
              className="btn btn-ghost"
              style={{ fontSize: '0.8rem', padding: '6px 14px', color: 'var(--danger)' }}
              onClick={() => {
                onBulkAction(Array.from(selected), 'ignored');
                setSelected(new Set());
              }}
            >
              <X size={14} /> Ignore {selected.size}
            </button>
          </div>
        )}
      </div>

      {/* ---- Table ---- */}
      <div className="card" style={{ overflowY: 'auto', maxHeight: '65vh' }}>
        <table className="results-table">
          <colgroup>{/* Checkbox */}<col style={{ width: 36 }} />{/* Flag */}<col style={{ width: 36 }} />{/* Date */}<col style={{ width: 95 }} />{/* Memo */}<col />{/* Amount */}<col style={{ width: 95 }} />{/* Payee */}<col style={{ width: 140 }} />{/* Category */}<col style={{ width: 140 }} />{/* Source Cat. */}<col style={{ width: 110 }} />{/* Source */}<col style={{ width: 140 }} />{/* Conf. */}<col style={{ width: 95 }} />{/* Status */}<col style={{ width: 110 }} />{/* Actions */}<col style={{ width: 110 }} /></colgroup>
          <thead>
            <tr>
              <th>
                <input
                  type="checkbox"
                  checked={selected.size === filtered.length && filtered.length > 0}
                  onChange={selectAll}
                  style={{ accentColor: 'var(--accent)' }}
                />
              </th>
              <th><Flag size={14} /></th>
              {([
                ['date', 'Date'],
                ['memo', 'Memo'],
                ['amount', 'Amount'],
                ['payee', 'Payee'],
                ['category', 'Category'],
                ['source_category', 'Source Cat.'],
                ['source', 'Source'],
                ['confidence', 'Conf.'],
                ['status', 'Status'],
              ] as [SortKey, string][]).map(([key, label]) => (
                <th
                  key={key}
                  onClick={() => toggleSort(key)}
                  style={{ cursor: 'pointer', userSelect: 'none' }}
                >
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                    {label}
                    {sortKey === key
                      ? (sortDir === 'asc' ? <ArrowUp size={12} /> : <ArrowDown size={12} />)
                      : <ArrowUpDown size={12} style={{ opacity: 0.3 }} />}
                  </span>
                </th>
              ))}
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map(({ row, originalIndex }) => {
              const isSelected = selectedRow === originalIndex;
              const isEditingField = (field: EditableField) =>
                editingCell?.row === originalIndex && editingCell?.field === field;

              const handleRowClick = (e: React.MouseEvent) => {
                // Don't select row when clicking on interactive elements
                const target = e.target as HTMLElement;
                if (target.closest('input, button, select, [role="listbox"]')) return;
                if (selectedRow !== originalIndex) {
                  setSelectedRow(originalIndex);
                  setEditingCell(null);
                }
              };

              const handleCellClick = (field: EditableField, e: React.MouseEvent) => {
                e.stopPropagation();
                if (isSelected) {
                  setEditingCell({ row: originalIndex, field });
                } else {
                  setSelectedRow(originalIndex);
                  setEditingCell(null);
                }
              };

              const displayMemo = row.editedMemo || row.original_memo;

              const splitCount = row.splits?.length ?? 0;

              return (
                <Fragment key={row.id}>
                <tr
                  className={`animate-in${changedRows?.has(row.row_index) ? ' row-changed' : ''}${isSelected ? ' row-selected' : ''}`}
                  style={{
                    opacity: row.status === 'ignored' ? 0.4 : 1,
                    animationDelay: `${(originalIndex % 30) * 15}ms`,
                    cursor: 'pointer',
                  }}
                  onClick={handleRowClick}
                >
                  {/* Checkbox */}
                  <td>
                    <input
                      type="checkbox"
                      checked={selected.has(originalIndex)}
                      onChange={() => toggleSelect(originalIndex)}
                      style={{ accentColor: 'var(--accent)' }}
                    />
                  </td>

                  {/* Flag */}
                  <td style={{ textAlign: 'center', overflow: 'visible', textOverflow: 'clip' }}>
                    <FlagPicker
                      value={row.flagColor}
                      onChange={(c) => onUpdateRow(originalIndex, { flagColor: c })}
                    />
                  </td>

                  {/* Date */}
                  <td style={{ whiteSpace: 'nowrap', textOverflow: 'clip' }}>{row.date}</td>

                  {/* Memo — editable */}
                  <td
                    className={`no-truncate${isSelected && !isEditingField('memo') ? ' cell-editable' : ''}`}
                    title={row.original_memo}
                    onClick={(e) => handleCellClick('memo', e)}
                  >
                    {isEditingField('memo') ? (
                      <input
                        type="text"
                        autoFocus
                        defaultValue={displayMemo}
                        onBlur={(e) => {
                          onUpdateRow(originalIndex, { editedMemo: e.target.value });
                          setEditingCell(null);
                        }}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') (e.target as HTMLInputElement).blur();
                          if (e.key === 'Escape') { setEditingCell(null); }
                        }}
                        style={{
                          width: '100%', padding: '2px 4px',
                          background: 'var(--bg-surface)', border: '1px solid var(--accent)',
                          borderRadius: 'var(--radius-sm)', color: 'var(--text-primary)',
                          fontFamily: 'inherit', fontSize: 'inherit', outline: 'none',
                        }}
                      />
                    ) : (
                      <span>
                        {displayMemo}
                        {onRowReplaced && (
                          <ReceiptBadge row={row} onRowReplaced={onRowReplaced} onOpenReceipt={onOpenReceipt}
                            categorySuggestion={receiptCategorySuggestion(row)}
                            onUseCategory={(s) => applyReceiptCategory(row, originalIndex, s)}
                            memo={displayMemo}
                            onUseMemo={(m) => onUpdateRow(originalIndex, { editedMemo: m })} />
                        )}
                      </span>
                    )}
                  </td>

                  {/* Amount */}
                  <td className={`amount ${row.amount >= 0 ? 'positive' : 'negative'}`} style={{ whiteSpace: 'nowrap', textOverflow: 'clip', textAlign: 'right' }}>
                    {formatAmount(row.amount)}
                  </td>

                  {/* Payee — editable */}
                  <td
                    className={`no-truncate${isSelected && !isEditingField('payee') ? ' cell-editable' : ''}`}
                    onClick={(e) => handleCellClick('payee', e)}
                  >
                    {isEditingField('payee') ? (
                      <PayeePicker
                        value={row.editedPayee}
                        items={payees}
                        onChange={(name) => { onUpdateRow(originalIndex, { editedPayee: name }); setEditingCell(null); }}
                      />
                    ) : (
                      <span style={{ color: row.editedPayee ? 'var(--text-primary)' : 'var(--text-muted)' }}>
                        {row.editedPayee || '—'}
                      </span>
                    )}
                  </td>

                  {/* Category — editable */}
                  <td
                    className={`no-truncate${isSelected && !isEditingField('category') ? ' cell-editable' : ''}`}
                    onClick={(e) => handleCellClick('category', e)}
                  >
                    {splitCount > 0 && !isEditingField('category') ? (
                      <span className="badge badge-info" title={row.splits?.map((l) => `${categoryNames.get(l.category_id) ?? 'Unknown category'} ${(Math.abs(l.amount_milliunits) / 1000).toFixed(2)}`).join(' · ')}>
                        <Split size={12} /> Split ({splitCount})
                      </span>
                    ) : isEditingField('category') ? (
                      <CategoryPicker
                        value={row.editedCategory}
                        groups={categoryGroups}
                        onChange={(name, id) => { onUpdateRow(originalIndex, { editedCategory: name, editedCategoryId: id ?? null }); setEditingCell(null); }}
                      />
                    ) : (
                      <span style={{ color: row.editedCategory ? 'var(--text-primary)' : 'var(--text-muted)' }}>
                        {row.editedCategory || '—'}
                      </span>
                    )}
                  </td>

                  {/* Source category */}
                  <td style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                    {row.source_category || '—'}
                  </td>

                  {/* Source badge */}
                  <td style={{ whiteSpace: 'nowrap', textOverflow: 'clip' }}>
                    <span className={`badge ${sourceBadge(row.source)}`} title={`${sourceTooltip(row.source)}\n${evidenceTooltip(row)}`}>
                      {sourceIcon(row.source)} {row.source.replace('_', ' ')}
                    </span>
                    {row.ai && AI_PROBLEMS[row.ai.status] && (
                      <span className="badge badge-danger" style={{ marginLeft: 4 }} title={row.ai.explanation ?? ''}>
                        {AI_PROBLEMS[row.ai.status]}
                      </span>
                    )}
                  </td>

                  {/* Confidence */}
                  <td style={{ whiteSpace: 'nowrap', textOverflow: 'clip' }}>
                    <div
                      style={{ display: 'flex', alignItems: 'center', gap: 6 }}
                      title={`Payee ${((row.payee_confidence ?? 0) * 100).toFixed(0)}% (${row.payee_source ?? 'n/a'}) · Category ${((row.category_confidence ?? 0) * 100).toFixed(0)}% (${row.category_source ?? 'n/a'}). Confidence is an operational score, not measured accuracy.\n${evidenceTooltip(row)}`}
                    >
                      <div className="confidence-bar">
                        <div
                          className={`confidence-bar-fill ${confLevel(row.confidence)}`}
                          style={{ width: `${row.confidence * 100}%` }}
                        />
                      </div>
                      <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>
                        {(row.confidence * 100).toFixed(0)}%
                      </span>
                    </div>
                  </td>

                  {/* Status */}
                  <td style={{ whiteSpace: 'nowrap', textOverflow: 'clip' }}>
                    {row.write_state && ['error', 'unresolved'].includes(row.write_state) && (
                      <span className="badge badge-danger" title={row.write_error || ''} style={{ marginRight: 4 }}>
                        <AlertTriangle size={12} /> {row.write_state}
                      </span>
                    )}
                    {row.transfer_state && row.transfer_state !== 'none' && (
                      <span className="badge badge-info" title={row.reconciliation_note || ''} style={{ marginRight: 4 }}>
                        transfer: {row.transfer_state}
                      </span>
                    )}
                    {row.status === 'accepted' && (
                      <span className="badge badge-success"><Check size={12} /> Accepted</span>
                    )}
                    {row.status === 'pending' && (
                      <span className="badge badge-warning"><Eye size={12} /> Pending</span>
                    )}
                    {row.status === 'ignored' && (
                      <span className="badge badge-danger"><EyeOff size={12} /> Ignored</span>
                    )}
                  </td>

                  {/* Actions */}
                  <td>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 2 }}>
                      {onCreateRule && row.editedPayee && (
                        <button
                          className="btn btn-ghost"
                          style={{ padding: '4px 8px' }}
                          onClick={() => onCreateRule(row)}
                          title="Create rule from this correction"
                        >
                          <Zap size={14} color="var(--accent-light)" />
                        </button>
                      )}
                      {onRowReplaced && (
                        <button
                          className={`btn btn-ghost${splitRowId === row.id ? ' btn-secondary' : ''}`}
                          style={{ padding: '4px 8px' }}
                          onClick={() => setSplitRowId(splitRowId === row.id ? null : row.id)}
                          title="Split across categories"
                        >
                          <Split size={14} />
                        </button>
                      )}
                      {row.status !== 'accepted' && (
                        <button
                          className="btn btn-ghost"
                          style={{ padding: '4px 8px' }}
                          onClick={() => onUpdateRow(originalIndex, { status: 'accepted' })}
                          title="Accept"
                        >
                          <Check size={14} color="var(--success)" />
                        </button>
                      )}
                      {row.status !== 'ignored' && (
                        <button
                          className="btn btn-ghost"
                          style={{ padding: '4px 8px' }}
                          onClick={() => onUpdateRow(originalIndex, { status: 'ignored' })}
                          title="Ignore"
                        >
                          <X size={14} color="var(--danger)" />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
                {splitRowId === row.id && onRowReplaced && (
                  <tr className="row-selected">
                    <td colSpan={12}>
                      <SplitEditor
                        row={row}
                        categoryGroups={categoryGroups}
                        suggestions={[...receiptSplitSuggestions(row), ...aiSplitSuggestions(row), ...(splitSuggestions?.(row) ?? [])]}
                        categorySuggestion={receiptCategorySuggestion(row)}
                        onUseCategory={(s) => applyReceiptCategory(row, originalIndex, s)}
                        onSaved={onRowReplaced}
                      />
                    </td>
                  </tr>
                )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
