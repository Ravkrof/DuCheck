/**
 * Files — every CSV in the shared database: who uploaded it, when, and what
 * it contributed. Files can be removed one at a time or in bulk; removing a
 * file deletes all of its rows and re-runs duplicate detection.
 *
 * Users can remove files they uploaded; admins can remove any file.
 */
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api/client.js';
import { useAuth } from '../context/AuthContext.jsx';
import { fmtBytes, fmtDateTime, fmtDay, fmtNum } from '../utils/format.js';

function ConfirmRemoveModal({ files, onCancel, onConfirm, busy, error }) {
  const rows = files.reduce((s, f) => s + f.stored_count, 0);
  const dups = files.reduce((s, f) => s + f.duplicate_count, 0);
  const reviewed = files.reduce((s, f) => s + f.reviewed_count, 0);
  return (
    <div className="save-preview" onClick={busy ? undefined : onCancel}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <h3>Remove {files.length} file{files.length === 1 ? '' : 's'} from the database?</h3>
        {error && <div className="error-banner">{error}</div>}
        <p style={{ color: 'var(--text-muted)' }}>
          This deletes <strong>{fmtNum(rows)}</strong> stored row{rows === 1 ? '' : 's'}
          {dups > 0 && <> (including <strong>{fmtNum(dups)}</strong> flagged as duplicates)</>} and re-runs duplicate
          detection on the remaining data. Duplicates in other files that only matched these rows will no longer be flagged.
          This cannot be undone — you would need to upload the file again.
        </p>
        {reviewed > 0 && (
          <div className="error-banner">
            {fmtNum(reviewed)} duplicate row{reviewed === 1 ? ' has' : 's have'} review edits (action / role / comments) that will be lost.
          </div>
        )}
        <div style={{ maxHeight: 220, overflow: 'auto', margin: '12px 0' }}>
          <table className="simple-table">
            <thead><tr><th>File</th><th>Uploaded by</th><th>Uploaded</th><th>Rows</th></tr></thead>
            <tbody>
              {files.map((f) => (
                <tr key={f.id}>
                  <td>{f.filename}</td>
                  <td>{f.uploaded_by_name || '—'}</td>
                  <td>{fmtDateTime(f.uploaded_at)}</td>
                  <td>{fmtNum(f.stored_count)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="actions">
          <button className="btn" onClick={onCancel} disabled={busy}>Cancel</button>
          <button className="btn btn-danger" onClick={onConfirm} disabled={busy}>
            {busy ? <><span className="spinner" />Removing…</> : `Remove ${files.length} file${files.length === 1 ? '' : 's'}`}
          </button>
        </div>
      </div>
    </div>
  );
}

export default function Files() {
  const { user } = useAuth();
  const nav = useNavigate();
  const [data, setData] = useState(null);
  const [err, setErr] = useState('');
  const [notice, setNotice] = useState('');
  const [search, setSearch] = useState('');
  const [uploader, setUploader] = useState('');
  const [selected, setSelected] = useState(() => new Set());
  const [confirmFiles, setConfirmFiles] = useState(null);
  const [removing, setRemoving] = useState(false);
  const [removeErr, setRemoveErr] = useState('');
  const [purging, setPurging] = useState(false);

  const load = useCallback(async () => {
    try {
      const d = await api.listFiles();
      setData(d);
      setErr('');
      // Drop selections for files that no longer exist.
      const ids = new Set(d.files.map((f) => f.id));
      setSelected((prev) => new Set([...prev].filter((id) => ids.has(id))));
    } catch (e) {
      setErr(e.message);
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const files = data?.files || [];
  const uploaders = useMemo(
    () => Array.from(new Set(files.map((f) => f.uploaded_by_name || 'unknown'))).sort(),
    [files],
  );

  const shown = useMemo(() => {
    const q = search.trim().toLowerCase();
    return files.filter((f) => {
      if (uploader && (f.uploaded_by_name || 'unknown') !== uploader) return false;
      if (!q) return true;
      return `${f.id} ${f.filename} ${f.note || ''} ${f.uploaded_by_name || ''}`.toLowerCase().includes(q);
    });
  }, [files, search, uploader]);

  const selectable = shown.filter((f) => f.can_delete);
  const allSelected = selectable.length > 0 && selectable.every((f) => selected.has(f.id));
  const selectedFiles = files.filter((f) => selected.has(f.id));

  const toggle = (id) => setSelected((prev) => {
    const next = new Set(prev);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });
  const toggleAll = () => setSelected((prev) => {
    const next = new Set(prev);
    if (allSelected) selectable.forEach((f) => next.delete(f.id));
    else selectable.forEach((f) => next.add(f.id));
    return next;
  });

  const askRemove = (list) => { setRemoveErr(''); setConfirmFiles(list); };

  const onConfirmRemove = async () => {
    setRemoving(true);
    setRemoveErr('');
    try {
      const res = await api.deleteFiles(confirmFiles.map((f) => f.id));
      setNotice(`Removed ${res.removed_files} file(s) and ${fmtNum(res.removed_records)} row(s). Duplicate detection has been re-run.`);
      setConfirmFiles(null);
      setSelected(new Set());
      await load();
    } catch (e) {
      setRemoveErr(e.message);
    } finally {
      setRemoving(false);
    }
  };

  const onRunRetention = async () => {
    setPurging(true);
    setErr('');
    try {
      const res = await api.runRetention();
      setNotice(res.removed_records > 0
        ? `Retention cleanup removed ${fmtNum(res.removed_records)} row(s) dated before ${fmtDay(res.cutoff)} and ${res.removed_files} emptied file(s).`
        : `Nothing to clean up — no rows are dated before ${fmtDay(res.cutoff)}.`);
      await load();
    } catch (e) {
      setErr(e.message);
    } finally {
      setPurging(false);
    }
  };

  const viewDuplicates = (ids) => nav('/records', { state: { filters: { file_id: ids.map(String) } } });

  if (!data && !err) return <div className="loading"><span className="spinner" />Loading files…</div>;

  return (
    <>
      <h1 className="page-title">Uploaded Files</h1>
      <p className="page-subtitle">
        Every file in the shared database, with who added it and when. Remove a file to delete all of its rows — useful
        for files added by mistake or replaced by a corrected export. You can remove files you uploaded; admins can remove
        any file. Rows dated before <strong>{fmtDay(data?.retention?.cutoff)}</strong> (older
        than {data?.retention?.months ?? 16} months) are removed automatically.
      </p>

      {err && <div className="error-banner" style={{ marginBottom: 16 }}>{err}</div>}
      {notice && <div className="info-banner" style={{ marginBottom: 16 }}>{notice}</div>}

      {data && (
        <div className="metric-grid">
          <div className="metric accent"><div className="label">Files</div><div className="value">{fmtNum(data.total_files)}</div></div>
          <div className="metric"><div className="label">Rows Stored</div><div className="value">{fmtNum(data.total_records)}</div></div>
          <div className="metric warn"><div className="label">Flagged Duplicates</div><div className="value">{fmtNum(data.total_duplicates)}</div></div>
          <div className="metric"><div className="label">Contributors</div><div className="value">{uploaders.length}</div></div>
        </div>
      )}

      <div className="card">
        <div className="grid-toolbar" style={{ padding: 0, border: 0, marginBottom: 12 }}>
          <input
            className="input"
            placeholder="Search file name, note, uploader, ID…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            style={{ maxWidth: 300 }}
          />
          <select className="select select-sm" value={uploader} onChange={(e) => setUploader(e.target.value)}>
            <option value="">All uploaders</option>
            {uploaders.map((u) => <option key={u} value={u}>{u}</option>)}
          </select>
          <div className="spacer" />
          {selectedFiles.length > 0 && (
            <>
              <span className="muted">{selectedFiles.length} selected</span>
              <button className="btn btn-sm" onClick={() => viewDuplicates(selectedFiles.map((f) => f.id))}>View duplicates</button>
              <button className="btn btn-sm btn-danger" onClick={() => askRemove(selectedFiles)}>Remove selected</button>
            </>
          )}
          {user?.role === 'admin' && (
            <button className="btn btn-sm" onClick={onRunRetention} disabled={purging} title="Delete rows older than the retention window now">
              {purging ? <><span className="spinner" />Cleaning…</> : 'Run retention cleanup'}
            </button>
          )}
        </div>

        {shown.length === 0 ? (
          <div className="empty-state">
            <h3>{files.length === 0 ? 'No files yet' : 'No files match'}</h3>
            <div>{files.length === 0 ? 'Add files from the Upload page.' : 'Adjust the search or uploader filter.'}</div>
          </div>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table className="simple-table">
              <thead>
                <tr>
                  <th style={{ width: 32 }}>
                    <input type="checkbox" checked={allSelected} onChange={toggleAll} disabled={selectable.length === 0} title="Select all you can remove" />
                  </th>
                  <th>ID</th>
                  <th>File</th>
                  <th>Uploaded by</th>
                  <th>Uploaded</th>
                  <th>Invoice dates</th>
                  <th>Rows stored</th>
                  <th>Duplicates</th>
                  <th>Reviewed</th>
                  <th>Size</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {shown.map((f) => {
                  const lost = f.skipped_old + f.purged_count;
                  return (
                    <tr key={f.id}>
                      <td>
                        <input
                          type="checkbox"
                          checked={selected.has(f.id)}
                          disabled={!f.can_delete}
                          onChange={() => toggle(f.id)}
                          title={f.can_delete ? 'Select' : 'Only the uploader or an admin can remove this file'}
                        />
                      </td>
                      <td className="muted">#{f.id}</td>
                      <td>
                        <strong>{f.filename}</strong>
                        {f.note && <div className="muted" style={{ fontSize: 12 }}>{f.note}</div>}
                      </td>
                      <td>{f.uploaded_by_name || '—'}</td>
                      <td style={{ whiteSpace: 'nowrap' }}>{fmtDateTime(f.uploaded_at)}</td>
                      <td style={{ whiteSpace: 'nowrap' }}>
                        {f.min_invoice_date ? `${fmtDay(f.min_invoice_date)} – ${fmtDay(f.max_invoice_date)}` : '—'}
                      </td>
                      <td title={`Rows read: ${fmtNum(f.record_count)}\nSkipped at upload (too old): ${fmtNum(f.skipped_old)}\nRemoved later by retention: ${fmtNum(f.purged_count)}`}>
                        {fmtNum(f.stored_count)}
                        {lost > 0 && <div className="muted" style={{ fontSize: 11 }}>of {fmtNum(f.record_count)} read</div>}
                      </td>
                      <td>
                        {f.duplicate_count > 0
                          ? <button className="btn btn-sm btn-ghost" onClick={() => viewDuplicates([f.id])} title="View this file's duplicates">{fmtNum(f.duplicate_count)}</button>
                          : '0'}
                      </td>
                      <td>{fmtNum(f.reviewed_count)}</td>
                      <td>{fmtBytes(f.size_bytes)}</td>
                      <td style={{ whiteSpace: 'nowrap' }}>
                        <button
                          className="btn btn-sm"
                          onClick={() => api.downloadCSV('all', f.id).catch((e) => setErr(e.message))}
                          disabled={f.duplicate_count === 0}
                          title="Export this file's duplicates as CSV"
                        >Export</button>{' '}
                        <button
                          className="btn btn-sm btn-danger"
                          onClick={() => askRemove([f])}
                          disabled={!f.can_delete}
                          title={f.can_delete ? 'Remove this file and all its rows' : 'Only the uploader or an admin can remove this file'}
                        >Remove</button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {confirmFiles && (
        <ConfirmRemoveModal
          files={confirmFiles}
          busy={removing}
          error={removeErr}
          onCancel={() => setConfirmFiles(null)}
          onConfirm={onConfirmRemove}
        />
      )}
    </>
  );
}
