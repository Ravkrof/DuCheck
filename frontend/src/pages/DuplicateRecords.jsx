/**
 * DuplicateRecords — the main grid.
 *
 * Architectural notes:
 *   - Data fetching: server-side pagination, sorting, and filtering via
 *     `api.queryDuplicates`. The client never loads the entire dataset
 *     into memory, which is what used to make this page crawl.
 *   - Rendering: a virtualised tbody (via `@tanstack/react-virtual`) so
 *     even a large page size stays smooth when scrolling. Only rows near
 *     the viewport are mounted.
 *   - Filters: per-column chips with OR semantics. Numeric columns accept
 *     exact numbers and operators (`>10`, `>=10`, `<=50`, `!=2`, `10-20`);
 *     text columns do substring match or `=exact` when prefixed.
 *   - Unsaved edits persist across page/filter changes in a `dirty` map
 *     keyed by record id (independent of the currently-visible page).
 *   - Row highlighting is stored in localStorage keyed by record id (stable
 *     across re-detections because it is the stored row's id) and
 *     shown as a left accent + soft row tint — yellow edited cells still
 *     show through clearly.
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { api } from '../api/client.js';
import { fmtDateTime } from '../utils/format.js';
import {
  DndContext, closestCenter, PointerSensor, useSensor, useSensors,
} from '@dnd-kit/core';
import {
  SortableContext, arrayMove, verticalListSortingStrategy, useSortable,
} from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { useVirtualizer } from '@tanstack/react-virtual';

const ACTION_OPTIONS = ['Positive', 'False Positive', 'Below Threshold'];
const ROLE_OPTIONS = ['', 'Maker', 'Checker'];

// Master column config. `type` drives how filters are interpreted server-side.
// `editable` controls whether the cell is directly editable.
// `wide` indicates a text column whose values can be long — those get a
// click-to-expand viewer.
const COLUMNS = [
  { key: 'sno',                      label: 'S No',                     width: 64,  editable: false, type: 'number', synthetic: true },
  { key: 'group_id',                 label: 'Group ID',                 width: 100, editable: false, type: 'number' },
  { key: 'id',                       label: 'Record ID',                width: 100, editable: false, type: 'number' },
  { key: 'action',                   label: 'Action',                   width: 150, editable: true,  type: 'text', options: ACTION_OPTIONS, pill: true },
  { key: 'role',                     label: 'Role',                     width: 110, editable: true,  type: 'text', options: ROLE_OPTIONS },
  { key: 'comments',                 label: 'Comments',                 width: 220, editable: true,  type: 'text' },
  { key: 'threshold_status',         label: 'Threshold Status',         width: 180, editable: false, type: 'text' },
  { key: 'broken_rules',             label: 'Broken Rules',             width: 240, editable: false, type: 'text', wide: true },
  { key: 'broken_rules_with_source', label: 'Broken Rules With Source', width: 320, editable: false, type: 'text', wide: true },
  { key: 'business_unit',            label: 'Business Unit',            width: 130, editable: false, type: 'text' },
  { key: 'unique_invoice_id',        label: 'Unique Invoice ID/Ref',    width: 190, editable: false, type: 'text' },
  { key: 'invoice_number',           label: 'Invoice Number',           width: 170, editable: false, type: 'text' },
  { key: 'invoice_date',             label: 'Invoice Date',             width: 120, editable: false, type: 'text' },
  { key: 'invoice_amount',           label: 'Invoice Amount',           width: 130, editable: false, type: 'number' },
  { key: 'vendor_number',            label: 'Vendor Number',            width: 140, editable: false, type: 'text' },
  { key: 'payment_id',               label: 'Payment ID/Reference',     width: 180, editable: false, type: 'text' },
  { key: 'payment_date',             label: 'Payment Date',             width: 120, editable: false, type: 'text' },
  { key: 'payment_amount',           label: 'Payment Amount',           width: 130, editable: false, type: 'number' },
  { key: 'source_file_name',         label: 'Source File',              width: 220, editable: false, type: 'text', wide: true },
  { key: 'gin_num',                  label: 'GIN_Num',                  width: 150, editable: false, type: 'text' },
  { key: 'file_id',                  label: 'File ID',                  width: 90,  editable: false, type: 'number' },
  { key: 'uploaded_by_name',         label: 'Uploaded By',              width: 140, editable: false, type: 'text' },
  { key: 'uploaded_at',              label: 'Uploaded At',              width: 180, editable: false, type: 'text' },
];
const COL_BY_KEY = Object.fromEntries(COLUMNS.map((c) => [c.key, c]));
const DEFAULT_ORDER = COLUMNS.map((c) => c.key);

const PAGE_SIZE_CHOICES = [100, 200, 500, 1000];
const DEFAULT_PAGE_SIZE = 200;

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------
function fmtVal(v, type) {
  if (v == null || v === '') return '';
  if (type === 'number') {
    const n = Number(v);
    if (Number.isFinite(n)) return n.toLocaleString(undefined, { maximumFractionDigits: 2 });
  }
  return String(v);
}

function useDebouncedValue(value, delay = 300) {
  const [d, setD] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setD(value), delay);
    return () => clearTimeout(t);
  }, [value, delay]);
  return d;
}

function usePersistentHighlights() {
  const key = 'ducheck_highlights';
  const [ids, setIds] = useState(() => new Set());

  useEffect(() => {
    if (!key) { setIds(new Set()); return; }
    try {
      const raw = window.localStorage.getItem(key);
      const obj = raw ? JSON.parse(raw) : {};
      setIds(new Set(Object.keys(obj).filter((k) => obj[k]).map((k) => Number(k))));
    } catch {
      setIds(new Set());
    }
  }, [key]);

  const persist = useCallback((next) => {
    if (!key) return;
    try {
      const obj = {};
      next.forEach((id) => { obj[id] = true; });
      window.localStorage.setItem(key, JSON.stringify(obj));
    } catch { /* quota or disabled — tolerate silently */ }
  }, [key]);

  const toggle = useCallback((id) => {
    setIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      persist(next);
      return next;
    });
  }, [persist]);

  const clearAll = useCallback(() => {
    setIds(() => {
      persist(new Set());
      return new Set();
    });
  }, [persist]);

  return { ids, toggle, clearAll };
}

// ---------------------------------------------------------------------------
// Pill renderers
// ---------------------------------------------------------------------------
function ActionPill({ value }) {
  const cls = value === 'Positive' ? 'pill-positive'
           : value === 'False Positive' ? 'pill-false'
           : value === 'Below Threshold' ? 'pill-below'
           : '';
  return <span className={`pill ${cls}`}>{value || '—'}</span>;
}

// ---------------------------------------------------------------------------
// Filter input — chips with multi-value OR semantics
// ---------------------------------------------------------------------------
function FilterChipInput({ col, values, onChange }) {
  const [draft, setDraft] = useState('');

  const commit = () => {
    const raw = draft.trim();
    if (!raw) return;
    // Allow comma-separated bulk entry: "2, 3, >100"
    const parts = raw.split(',').map((s) => s.trim()).filter(Boolean);
    if (parts.length === 0) return;
    const merged = Array.from(new Set([...(values || []), ...parts]));
    onChange(merged);
    setDraft('');
  };

  const remove = (idx) => {
    const next = values.slice();
    next.splice(idx, 1);
    onChange(next);
  };

  const placeholder = col.type === 'number'
    ? 'e.g. 2, 3, >100'
    : col.options && col.options.length > 0
      ? `${col.options.filter(Boolean).slice(0, 2).join(', ')}…`
      : 'contains…';

  return (
    <div className="chip-filter">
      {values && values.length > 0 && (
        <div className="chip-list">
          {values.map((v, i) => (
            <span key={`${v}-${i}`} className="chip" title={v}>
              <span className="chip-text">{v}</span>
              <button
                type="button"
                className="chip-x"
                onClick={() => remove(i)}
                aria-label={`Remove filter ${v}`}
              >×</button>
            </span>
          ))}
        </div>
      )}
      <input
        className="chip-input"
        placeholder={placeholder}
        value={draft}
        onChange={(e) => {
          const v = e.target.value;
          // Auto-commit on trailing comma
          if (v.endsWith(',')) {
            setDraft(v.slice(0, -1));
            setTimeout(() => {
              const parts = v.slice(0, -1).split(',').map((s) => s.trim()).filter(Boolean);
              if (parts.length) onChange(Array.from(new Set([...(values || []), ...parts])));
              setDraft('');
            }, 0);
          } else {
            setDraft(v);
          }
        }}
        onKeyDown={(e) => {
          if (e.key === 'Enter') { e.preventDefault(); commit(); }
          else if (e.key === 'Backspace' && !draft && values && values.length > 0) {
            remove(values.length - 1);
          }
        }}
        onBlur={() => { if (draft.trim()) commit(); }}
      />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Column panel — show/hide + reorder (DnD)
// ---------------------------------------------------------------------------
function SortableRow({ id, children }) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id });
  const style = {
    transform: CSS.Transform.toString(transform),
    transition,
    opacity: isDragging ? 0.6 : 1,
  };
  return (
    <div ref={setNodeRef} style={style} {...attributes} className="column-row">
      <span className="col-handle" {...listeners} title="Drag to reorder">⋮⋮</span>
      {children}
    </div>
  );
}

function ColumnPanel({ order, setOrder, visibility, setVisibility, onClose }) {
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 4 } }));
  const onDragEnd = (e) => {
    const { active, over } = e;
    if (!over || active.id === over.id) return;
    const oldIdx = order.indexOf(active.id);
    const newIdx = order.indexOf(over.id);
    if (oldIdx < 0 || newIdx < 0) return;
    setOrder(arrayMove(order, oldIdx, newIdx));
  };

  const visibleCount = order.filter((k) => visibility[k] !== false).length;

  return (
    <div className="column-panel" onClick={(e) => e.stopPropagation()}>
      <div className="column-panel-header">
        <h4>Show &amp; reorder columns</h4>
        <span className="muted">{visibleCount}/{order.length} visible</span>
      </div>
      <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
        <SortableContext items={order} strategy={verticalListSortingStrategy}>
          <div className="column-list">
            {order.map((key) => {
              const col = COL_BY_KEY[key];
              if (!col) return null;
              const checked = visibility[key] !== false;
              return (
                <SortableRow key={key} id={key}>
                  <label className="col-label">
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={(e) => setVisibility({ ...visibility, [key]: e.target.checked })}
                    />
                    <span>{col.label}</span>
                  </label>
                </SortableRow>
              );
            })}
          </div>
        </SortableContext>
      </DndContext>
      <div className="column-panel-actions">
        <button className="btn btn-sm" onClick={() => {
          setOrder(DEFAULT_ORDER);
          setVisibility(Object.fromEntries(COLUMNS.map((c) => [c.key, true])));
        }}>Reset</button>
        <button className="btn btn-sm" onClick={() => setVisibility(Object.fromEntries(COLUMNS.map((c) => [c.key, true])))}>Show all</button>
        <button className="btn btn-sm btn-primary" onClick={onClose}>Done</button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Save-preview modal (diff)
// ---------------------------------------------------------------------------
function SavePreviewModal({ edits, onConfirm, onCancel, saving, error }) {
  return (
    <div className="save-preview" onClick={onCancel}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <h3>Review {edits.length} change{edits.length === 1 ? '' : 's'}</h3>
        {error && <div className="error-banner">{error}</div>}
        {edits.length === 0 ? (
          <div className="empty-state">No changes to save.</div>
        ) : (
          edits.map((e, i) => (
            <div className="diff-row" key={i}>
              <div className="meta">
                Record <strong>#{e.record.id}</strong> &nbsp;•&nbsp; Group {e.record.group_id ?? '—'} &nbsp;•&nbsp; Invoice <strong>{e.record.invoice_number || '—'}</strong>
              </div>
              {e.changes.map((c, j) => (
                <div key={j}>
                  <span className="field">{c.label}:</span>{' '}
                  <span className="from">"{c.from ?? ''}"</span>
                  {' → '}
                  <span className="to">"{c.to ?? ''}"</span>
                </div>
              ))}
            </div>
          ))
        )}
        <div className="actions">
          <button className="btn" onClick={onCancel} disabled={saving}>Cancel</button>
          <button className="btn btn-success" onClick={onConfirm} disabled={edits.length === 0 || saving}>
            {saving ? <><span className="spinner" />Saving…</> : 'Confirm & Save'}
          </button>
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Text-viewer modal (for long cell content)
// ---------------------------------------------------------------------------
function TextViewerModal({ title, value, onClose }) {
  if (value == null) return null;
  return (
    <div className="save-preview" onClick={onClose}>
      <div className="modal text-viewer" onClick={(e) => e.stopPropagation()}>
        <h3>{title}</h3>
        <pre className="viewer-body">{String(value)}</pre>
        <div className="actions">
          <button className="btn" onClick={() => {
            try { navigator.clipboard.writeText(String(value)); } catch { /* ignore */ }
          }}>Copy</button>
          <button className="btn btn-primary" onClick={onClose}>Close</button>
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main page
// ---------------------------------------------------------------------------
export default function DuplicateRecords() {
  const location = useLocation();

  // -------- Server-side state --------
  const [rows, setRows] = useState([]);           // current page of rows
  const [total, setTotal] = useState(0);
  const [totalFiltered, setTotalFiltered] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadedOnce, setLoadedOnce] = useState(false);
  const [err, setErr] = useState('');

  // -------- Grid state --------
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE);
  const [sort, setSort] = useState({ key: 'group_id', dir: 'asc' });
  // { col: [chip1, chip2] } — the Upload / Files pages can open the grid
  // pre-filtered (e.g. to one file's duplicates) via navigation state.
  const [columnFilters, setColumnFilters] = useState(() => location.state?.filters || {});
  const [globalSearch, setGlobalSearch] = useState('');
  const debouncedGlobal = useDebouncedValue(globalSearch, 300);
  const debouncedFilters = useDebouncedValue(columnFilters, 250);

  // -------- Column management --------
  const [order, setOrder] = useState(DEFAULT_ORDER);
  const [visibility, setVisibility] = useState(() => Object.fromEntries(COLUMNS.map((c) => [c.key, true])));
  const [showColumnPanel, setShowColumnPanel] = useState(false);

  // -------- Edit tracking --------
  const [dirty, setDirty] = useState({});           // id -> { field -> { from, to } }
  const [originals, setOriginals] = useState({});   // id -> snapshot (for diff meta + version)
  const [liveEdits, setLiveEdits] = useState({});   // id -> { field -> value }
  const [showSavePreview, setShowSavePreview] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');

  // -------- Misc UI --------
  const [fullscreen, setFullscreen] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [textView, setTextView] = useState(null);   // { title, value }
  const [highlightOnly, setHighlightOnly] = useState(false);

  const bodyRef = useRef(null);

  // -------- Highlights (client-side, persisted in this browser) --------
  const { ids: highlightIds, toggle: toggleHighlight, clearAll: clearHighlights } =
    usePersistentHighlights();

  // -------- Reload grid rows whenever query state changes --------
  const reloadRows = useCallback(async () => {
    setErr('');
    setLoading(true);
    try {
      const filterPayload = {};
      for (const [k, vals] of Object.entries(debouncedFilters)) {
        if (vals && vals.length > 0) filterPayload[k] = { values: vals };
      }
      const res = await api.queryDuplicates({
        page,
        page_size: pageSize,
        sort_by: sort.key,
        sort_dir: sort.dir,
        global_search: debouncedGlobal,
        filters: filterPayload,
      });
      setRows(res.rows || []);
      setTotal(res.total || 0);
      setTotalFiltered(res.total_filtered || 0);

      // Cache originals for rows we haven't seen before (needed for diff
      // headers in the save-preview even if a row scrolls off-page).
      setOriginals((prev) => {
        const next = { ...prev };
        for (const r of res.rows || []) {
          if (!next[r.id]) next[r.id] = r;
        }
        return next;
      });
    } catch (e) {
      setErr(e.message);
    } finally {
      setLoading(false);
      setLoadedOnce(true);
    }
  }, [page, pageSize, sort, debouncedGlobal, debouncedFilters]);

  useEffect(() => { reloadRows(); }, [reloadRows]);

  // Reset to page 1 when filters / search / sort / page size change
  useEffect(() => { setPage(1); /* reset */ }, [debouncedFilters, debouncedGlobal, pageSize, sort.key, sort.dir]);

  // -------- Derived rows: apply live (unsaved) edits + highlight filter --------
  const displayRows = useMemo(() => {
    let base = rows.map((r) => {
      const patch = liveEdits[r.id];
      return patch ? { ...r, ...patch } : r;
    });
    if (highlightOnly) base = base.filter((r) => highlightIds.has(r.id));
    // Client-side S No reflects the position within the current page.
    const pageStart = (page - 1) * pageSize;
    return base.map((r, i) => ({ ...r, sno: pageStart + i + 1 }));
  }, [rows, liveEdits, highlightOnly, highlightIds, page, pageSize]);

  // -------- Column sort toggle --------
  const toggleSort = (key) => {
    setSort((s) => {
      if (!s || s.key !== key) return { key, dir: 'asc' };
      if (s.dir === 'asc') return { key, dir: 'desc' };
      return { key: 'group_id', dir: 'asc' }; // 3rd click resets
    });
  };

  const visibleCols = useMemo(
    () => order.map((k) => COL_BY_KEY[k]).filter(Boolean).filter((c) => visibility[c.key] !== false),
    [order, visibility],
  );

  // -------- Row/cell edit handling --------
  const updateCell = (record, key, newValue) => {
    setLiveEdits((prev) => ({
      ...prev,
      [record.id]: { ...(prev[record.id] || {}), [key]: newValue },
    }));
    setDirty((d) => {
      const next = { ...d };
      const prev = next[record.id] || {};
      const orig = originals[record.id] || record;
      const fromValue = orig[key] ?? '';
      if (String(fromValue) === String(newValue)) {
        const { [key]: _, ...rest } = prev;
        if (Object.keys(rest).length === 0) {
          const { [record.id]: __, ...rest2 } = next;
          return rest2;
        }
        next[record.id] = rest;
      } else {
        next[record.id] = { ...prev, [key]: { from: fromValue, to: newValue } };
      }
      return next;
    });
  };

  const computedEdits = useMemo(() => {
    const out = [];
    for (const [idStr, fields] of Object.entries(dirty)) {
      const id = Number(idStr);
      const record = originals[id];
      if (!record) continue;
      const changes = Object.entries(fields).map(([field, { from, to }]) => {
        const col = COL_BY_KEY[field];
        return { field, label: col?.label || field, from, to };
      });
      out.push({ id, record, changes });
    }
    return out;
  }, [dirty, originals]);

  const totalDirty = computedEdits.reduce((s, e) => s + e.changes.length, 0);

  const onConfirmSave = async () => {
    setSaving(true);
    setSaveError('');
    try {
      const edits = computedEdits.map((e) => {
        const patch = { id: e.id, version: e.record.version };
        for (const c of e.changes) patch[c.field] = c.to ?? '';
        return patch;
      });
      const res = await api.applyEdits(edits);
      if (res.conflicts?.length > 0) {
        const conflictIds = new Set(res.conflicts);
        // Keep conflicting edits in the dirty buffer so the user can re-review;
        // drop the rest since they applied successfully.
        setDirty((prev) => {
          const next = {};
          for (const [idStr, fields] of Object.entries(prev)) {
            if (conflictIds.has(Number(idStr))) next[idStr] = fields;
          }
          return next;
        });
        setLiveEdits((prev) => {
          const next = {};
          for (const [idStr, patch] of Object.entries(prev)) {
            if (conflictIds.has(Number(idStr))) next[idStr] = patch;
          }
          return next;
        });
        setSaveError(`${res.conflicts.length} row(s) were updated by another user (or are no longer duplicates) and have been refreshed. Please review and retry.`);
        // Re-cache snapshots so a retry uses the latest version tokens.
        setOriginals({});
        await reloadRows();
        return;
      }
      setDirty({});
      setLiveEdits({});
      setOriginals({});
      await reloadRows();
      setShowSavePreview(false);
    } catch (e) {
      setSaveError(e.message);
    } finally {
      setSaving(false);
    }
  };

  const onExport = async (scope) => {
    setExporting(true);
    try { await api.downloadCSV(scope); }
    catch (e) { setErr(e.message); }
    finally { setExporting(false); }
  };

  // -------- Virtualization --------
  const rowVirtualizer = useVirtualizer({
    count: displayRows.length,
    getScrollElement: () => bodyRef.current,
    estimateSize: () => 34,
    overscan: 10,
  });

  // Column header sort + filter row
  const headerHeight = 68;
  const setFilterFor = (key, values) => {
    setColumnFilters((prev) => {
      const next = { ...prev };
      if (!values || values.length === 0) delete next[key];
      else next[key] = values;
      return next;
    });
  };

  const isCellEdited = (row, key) => !!dirty[row.id]?.[key];
  const activeFilterCount = Object.values(columnFilters).reduce((s, v) => s + (v?.length || 0), 0);

  // -------- Render helpers --------
  const renderCell = (row, c) => {
    const edited = isCellEdited(row, c.key);
    const classes = [];
    if (c.editable) classes.push('editable');
    if (edited) classes.push('edited');
    if (c.wide) classes.push('wide-cell');
    const val = row[c.key];
    const display = c.key === 'uploaded_at' ? fmtDateTime(val) : fmtVal(val, c.type);

    // Non-editable cells
    if (!c.editable) {
      if (c.key === 'action') {
        return <td key={c.key} className={classes.join(' ')}><ActionPill value={val} /></td>;
      }
      return (
        <td
          key={c.key}
          className={classes.join(' ')}
          title={val != null ? String(val) : ''}
          onClick={c.wide && val ? () => setTextView({ title: c.label, value: val }) : undefined}
          style={c.wide && val ? { cursor: 'zoom-in' } : undefined}
        >
          <div className="cell-text">{display}</div>
        </td>
      );
    }

    // Editable cells
    if (c.options && c.options.length > 0) {
      return (
        <td key={c.key} className={classes.join(' ')}>
          <select
            className="cell-select"
            value={val || ''}
            onChange={(e) => updateCell(row, c.key, e.target.value)}
          >
            {c.options.map((opt) => (
              <option key={opt} value={opt}>{opt || '—'}</option>
            ))}
          </select>
        </td>
      );
    }
    return (
      <td key={c.key} className={classes.join(' ')}>
        <input
          className="cell-input"
          value={val || ''}
          onChange={(e) => updateCell(row, c.key, e.target.value)}
          placeholder={c.key === 'comments' ? 'add note…' : ''}
          title={val != null ? String(val) : ''}
        />
      </td>
    );
  };

  // -------- Early exits --------
  if (!loadedOnce && loading) {
    return <div className="loading"><span className="spinner" />Loading duplicate records…</div>;
  }
  if (loadedOnce && total === 0 && !err) {
    return (
      <>
        <h1 className="page-title">Duplicate Records</h1>
        <div className="info-banner">
          No duplicates in the shared database yet. Add files on the <strong>Upload</strong> page — they are checked
          against all stored data automatically.
        </div>
      </>
    );
  }

  // -------- Render --------
  const totalPages = Math.max(1, Math.ceil(totalFiltered / pageSize));

  return (
    <div className={fullscreen ? 'fullscreen-host' : ''}>
      {!fullscreen && (
        <>
          <h1 className="page-title">Duplicate Records</h1>
          <p className="page-subtitle">
            Every duplicate found across the shared database — all teams' files, checked against each other.
            Edit <strong>Action</strong>, <strong>Role</strong>, and <strong>Comments</strong> directly; edits are kept when new files are added.
            Filter by <strong>File ID</strong> or <strong>Uploaded By</strong> to focus on one upload. Filters support multiple values per column (comma or Enter to add); numeric columns accept operators like <code>&gt;100</code> and <code>10-50</code>.
          </p>
        </>
      )}
      {err && <div className="error-banner">{err}</div>}

      <div className="grid-shell" style={fullscreen ? { flex: 1, display: 'flex', flexDirection: 'column' } : {}}>
        {/* --------- Toolbar --------- */}
        <div className="grid-toolbar">
          <input
            className="input"
            placeholder="Global search across all columns…"
            value={globalSearch}
            onChange={(e) => setGlobalSearch(e.target.value)}
            style={{ maxWidth: 280 }}
          />
          <button
            className="btn btn-sm"
            onClick={() => { setColumnFilters({}); setGlobalSearch(''); }}
            disabled={!globalSearch && activeFilterCount === 0}
            title={activeFilterCount === 0 && !globalSearch ? 'No filters to clear' : 'Clear all filters'}
          >
            Clear filters{activeFilterCount > 0 ? ` (${activeFilterCount})` : ''}
          </button>
          <label className="toolbar-toggle">
            <input
              type="checkbox"
              checked={highlightOnly}
              onChange={(e) => setHighlightOnly(e.target.checked)}
            />
            <span>Show only highlighted ({highlightIds.size})</span>
          </label>
          {highlightIds.size > 0 && (
            <button className="btn btn-sm" onClick={clearHighlights} title="Remove all row highlights">
              Clear highlights
            </button>
          )}
          <div className="spacer" />
          <div style={{ position: 'relative' }}>
            <button className="btn btn-sm" onClick={() => setShowColumnPanel((v) => !v)}>
              Columns ({visibleCols.length}/{COLUMNS.length})
            </button>
            {showColumnPanel && (
              <ColumnPanel
                order={order} setOrder={setOrder}
                visibility={visibility} setVisibility={setVisibility}
                onClose={() => setShowColumnPanel(false)}
              />
            )}
          </div>
          <select
            className="select select-sm"
            value={pageSize}
            onChange={(e) => setPageSize(Number(e.target.value))}
            title="Rows per page"
          >
            {PAGE_SIZE_CHOICES.map((n) => <option key={n} value={n}>{n} / page</option>)}
          </select>
          <button className="btn btn-sm" onClick={() => setFullscreen((v) => !v)}>
            {fullscreen ? 'Exit fullscreen' : 'Fullscreen'}
          </button>
          <button className="btn btn-sm" onClick={() => onExport('all')} disabled={exporting}>Export all</button>
          <button className="btn btn-sm" onClick={() => onExport('active')} disabled={exporting}>Export active</button>
          <button
            className="btn btn-sm btn-success"
            disabled={totalDirty === 0}
            onClick={() => { setSaveError(''); setShowSavePreview(true); }}
            title={totalDirty === 0 ? 'No unsaved changes' : `Save ${totalDirty} change(s)`}
          >
            Save changes {totalDirty > 0 && `(${totalDirty})`}
          </button>
        </div>

        {/* --------- Grid body --------- */}
        <div
          ref={bodyRef}
          className={`grid-body ${fullscreen ? 'fullscreen' : ''}`}
          style={fullscreen ? { flex: 1 } : {}}
        >
          <table className="grid-table">
            <thead>
              <tr>
                <th className="hl-col" style={{ minWidth: 36, width: 36 }}>
                  <div className="th-inner">
                    <span className="th-label" title="Highlight">★</span>
                  </div>
                  <div className="th-filter th-filter-empty" />
                </th>
                {visibleCols.map((c) => {
                  const isSorted = sort?.key === c.key;
                  const arrow = !isSorted ? '' : sort.dir === 'asc' ? '▲' : '▼';
                  const chips = columnFilters[c.key] || [];
                  return (
                    <th key={c.key} style={{ minWidth: c.width, width: c.width }}>
                      <div className="th-inner">
                        <span
                          className="th-label"
                          onClick={() => c.key !== 'sno' && toggleSort(c.key)}
                          title={c.key === 'sno' ? 'Row number (cannot sort)' : 'Click to sort'}
                        >
                          {c.label}
                        </span>
                        <span className="th-sort">{arrow}</span>
                      </div>
                      <div className="th-filter">
                        {c.synthetic ? (
                          <div className="th-filter-empty" />
                        ) : (
                          <FilterChipInput
                            col={c}
                            values={chips}
                            onChange={(v) => setFilterFor(c.key, v)}
                          />
                        )}
                      </div>
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {loading && displayRows.length === 0 && (
                <tr>
                  <td colSpan={visibleCols.length + 1}>
                    <div className="loading"><span className="spinner" />Loading…</div>
                  </td>
                </tr>
              )}
              {!loading && displayRows.length === 0 && (
                <tr>
                  <td colSpan={visibleCols.length + 1}>
                    <div className="empty-state">
                      <h3>No records match</h3>
                      <div>Adjust filters or global search to see rows.</div>
                    </div>
                  </td>
                </tr>
              )}
              {displayRows.length > 0 && (() => {
                const items = rowVirtualizer.getVirtualItems();
                if (items.length === 0) {
                  // initial render pass — show the first ~40 rows so the
                  // virtualiser can measure things without flashing empty.
                  return displayRows.slice(0, 40).map((row, idx) => {
                    const prev = idx > 0 ? displayRows[idx - 1] : null;
                    const newGroup = prev && prev.group_id !== row.group_id;
                    const highlighted = highlightIds.has(row.id);
                    const classes = [];
                    if (newGroup) classes.push('group-row');
                    if (highlighted) classes.push('row-highlighted');
                    return (
                      <tr key={row.id} className={classes.join(' ')}>
                        <td className="hl-col">
                          <button
                            className={`hl-btn ${highlighted ? 'on' : ''}`}
                            title={highlighted ? 'Remove highlight' : 'Highlight row'}
                            onClick={() => toggleHighlight(row.id)}
                          >★</button>
                        </td>
                        {visibleCols.map((c) => renderCell(row, c))}
                      </tr>
                    );
                  });
                }
                const totalHeight = rowVirtualizer.getTotalSize();
                const paddingTop = items[0].start;
                const paddingBottom = totalHeight - items[items.length - 1].end;
                return (
                  <>
                    {paddingTop > 0 && (
                      <tr aria-hidden="true" style={{ height: paddingTop }}>
                        <td colSpan={visibleCols.length + 1} style={{ padding: 0, border: 0 }} />
                      </tr>
                    )}
                    {items.map((vi) => {
                      const row = displayRows[vi.index];
                      const prev = vi.index > 0 ? displayRows[vi.index - 1] : null;
                      const newGroup = prev && prev.group_id !== row.group_id;
                      const highlighted = highlightIds.has(row.id);
                      const classes = [];
                      if (newGroup) classes.push('group-row');
                      if (highlighted) classes.push('row-highlighted');
                      return (
                        <tr
                          key={row.id}
                          className={classes.join(' ')}
                          data-index={vi.index}
                          ref={rowVirtualizer.measureElement}
                        >
                          <td className="hl-col">
                            <button
                              className={`hl-btn ${highlighted ? 'on' : ''}`}
                              title={highlighted ? 'Remove highlight' : 'Highlight row'}
                              onClick={() => toggleHighlight(row.id)}
                            >★</button>
                          </td>
                          {visibleCols.map((c) => renderCell(row, c))}
                        </tr>
                      );
                    })}
                    {paddingBottom > 0 && (
                      <tr aria-hidden="true" style={{ height: paddingBottom }}>
                        <td colSpan={visibleCols.length + 1} style={{ padding: 0, border: 0 }} />
                      </tr>
                    )}
                  </>
                );
              })()}
            </tbody>
          </table>
        </div>

        {/* --------- Footer + pagination --------- */}
        <div className="grid-footer">
          <div>
            Showing{' '}
            <strong>{((page - 1) * pageSize + (displayRows.length > 0 ? 1 : 0)).toLocaleString()}</strong>
            –
            <strong>{((page - 1) * pageSize + displayRows.length).toLocaleString()}</strong>
            {' '}of <strong>{totalFiltered.toLocaleString()}</strong>
            {totalFiltered !== total && (
              <span className="muted"> (filtered from {total.toLocaleString()})</span>
            )}
            {totalDirty > 0 && (
              <span style={{ marginLeft: 12, color: 'var(--warn)' }}>
                <strong>{totalDirty}</strong> unsaved change{totalDirty === 1 ? '' : 's'}
              </span>
            )}
          </div>
          <div className="pager">
            <button className="btn btn-sm" disabled={page === 1} onClick={() => setPage(1)}>«</button>
            <button className="btn btn-sm" disabled={page === 1} onClick={() => setPage((p) => Math.max(1, p - 1))}>‹</button>
            <span className="muted">Page {page} / {totalPages}</span>
            <button className="btn btn-sm" disabled={page >= totalPages} onClick={() => setPage((p) => Math.min(totalPages, p + 1))}>›</button>
            <button className="btn btn-sm" disabled={page >= totalPages} onClick={() => setPage(totalPages)}>»</button>
          </div>
        </div>
      </div>

      {showSavePreview && (
        <SavePreviewModal
          edits={computedEdits}
          onCancel={() => setShowSavePreview(false)}
          onConfirm={onConfirmSave}
          saving={saving}
          error={saveError}
        />
      )}

      {textView && (
        <TextViewerModal
          title={textView.title}
          value={textView.value}
          onClose={() => setTextView(null)}
        />
      )}
    </div>
  );
}
