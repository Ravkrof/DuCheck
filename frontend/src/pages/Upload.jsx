import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../api/client.js';
import { fmtBytes, fmtDateTime, fmtDay, fmtNum } from '../utils/format.js';

const fileKey = (f) => `${f.name}|${f.size}|${f.lastModified}`;

function StatusCell({ p }) {
  if (p.error) return <span style={{ color: 'var(--danger)' }}>{p.error}</span>;
  if (p.warning) return <span style={{ color: 'var(--warn)' }}>{p.warning}</span>;
  return <span style={{ color: 'var(--success)' }}>Ready</span>;
}

const RESULT_STYLE = {
  added: { color: 'var(--success)', label: 'Added' },
  skipped: { color: 'var(--warn)', label: 'Skipped' },
  error: { color: 'var(--danger)', label: 'Failed' },
};

export default function Upload() {
  const [files, setFiles] = useState([]);           // File objects selected so far
  const [previews, setPreviews] = useState({});     // fileKey -> preview info
  const [retention, setRetention] = useState(null);
  const [previewing, setPreviewing] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [note, setNote] = useState('');
  const [err, setErr] = useState('');
  const [result, setResult] = useState(null);
  const [db, setDb] = useState(null);
  const [dragOver, setDragOver] = useState(false);
  const inputRef = useRef(null);
  const nav = useNavigate();

  const loadDb = useCallback(async () => {
    try { setDb(await api.listFiles()); } catch { setDb(null); }
  }, []);
  useEffect(() => { loadDb(); }, [loadDb]);

  // Picking files adds to the current selection, so files can be gathered
  // from several folders before uploading them together.
  const onPick = async (list) => {
    const incoming = Array.from(list || []).filter(Boolean);
    if (inputRef.current) inputRef.current.value = '';
    if (incoming.length === 0) return;
    setErr('');
    setResult(null);
    const known = new Set(files.map(fileKey));
    const fresh = incoming.filter((f) => !known.has(fileKey(f)));
    if (fresh.length === 0) return;
    setFiles((prev) => [...prev, ...fresh]);

    setPreviewing(true);
    try {
      const fd = new FormData();
      fresh.forEach((f) => fd.append('files', f));
      const p = await api.previewFiles(fd);
      setRetention(p.retention);
      setPreviews((prev) => {
        const next = { ...prev };
        fresh.forEach((f, i) => { next[fileKey(f)] = p.files[i]; });
        return next;
      });
    } catch (e) {
      setErr(e.message);
    } finally {
      setPreviewing(false);
    }
  };

  const removeFile = (f) => {
    const k = fileKey(f);
    setFiles((prev) => prev.filter((x) => fileKey(x) !== k));
    setPreviews((prev) => { const { [k]: _, ...rest } = prev; return rest; });
  };

  const clearSelection = () => { setFiles([]); setPreviews({}); };

  const onDrop = (e) => {
    e.preventDefault();
    setDragOver(false);
    onPick(e.dataTransfer.files);
  };

  const usable = files.filter((f) => previews[fileKey(f)] && !previews[fileKey(f)].error);
  const totalRecords = usable.reduce((s, f) => s + (previews[fileKey(f)]?.records || 0), 0);

  const onUpload = async () => {
    if (usable.length === 0) return;
    setUploading(true);
    setErr('');
    try {
      const fd = new FormData();
      usable.forEach((f) => fd.append('files', f));
      fd.append('note', note);
      const res = await api.uploadFiles(fd);
      setResult(res);
      clearSelection();
      setNote('');
      await loadDb();
    } catch (e) {
      setErr(e.message);
    } finally {
      setUploading(false);
    }
  };

  const addedIds = (result?.files || []).filter((f) => f.status === 'added').map((f) => f.file_id);
  const recent = (db?.files || []).slice(0, 5);
  const cutoff = retention?.cutoff || db?.retention?.cutoff;
  const months = retention?.months || db?.retention?.months || 16;

  return (
    <>
      <h1 className="page-title">Add Files to the Shared Database</h1>
      <p className="page-subtitle">
        Every team adds its invoice CSVs to one shared, historical database. Each new file is checked for duplicates
        against <strong>all</strong> data already stored (and against the other files uploaded with it). You can add
        several files at once. Rows dated more than {months} months ago{cutoff ? <> (before {fmtDay(cutoff)})</> : ''} are
        not kept.
      </p>

      {err && <div className="error-banner" style={{ marginBottom: 16 }}>{err}</div>}

      {result && (
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Upload Result</h2>
            <div className="btn-group">
              {addedIds.length > 0 && (
                <button
                  className="btn btn-primary"
                  onClick={() => nav('/records', { state: { filters: { file_id: addedIds.map(String) } } })}
                >
                  View duplicates in these files
                </button>
              )}
              <button className="btn" onClick={() => nav('/files')}>Manage files</button>
            </div>
          </div>
          <table className="simple-table">
            <thead>
              <tr><th>File</th><th>Result</th><th>Rows added</th><th>Flagged as duplicate</th><th>Details</th></tr>
            </thead>
            <tbody>
              {result.files.map((f, i) => {
                const st = RESULT_STYLE[f.status] || RESULT_STYLE.error;
                return (
                  <tr key={i}>
                    <td>{f.filename}</td>
                    <td><strong style={{ color: st.color }}>{st.label}</strong></td>
                    <td>{fmtNum(f.records_added)}</td>
                    <td>{f.status === 'added' ? <strong>{fmtNum(f.duplicates)}</strong> : '—'}</td>
                    <td style={{ color: 'var(--text-muted)' }}>{f.message || '—'}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="muted" style={{ marginBottom: 0 }}>
            Database now holds {fmtNum(result.total_records)} rows from {fmtNum(result.total_files)} files,
            with {fmtNum(result.total_duplicates)} rows flagged as duplicates.
          </p>
        </div>
      )}

      <div className="card">
        <div className="card-header">
          <h2 className="card-title">Select Files</h2>
          <div className="btn-group">
            {files.length > 0 && <button className="btn" onClick={clearSelection} disabled={uploading}>Clear selection</button>}
            <button className="btn" onClick={() => inputRef.current?.click()} disabled={uploading}>
              {files.length > 0 ? 'Add more files' : 'Choose files'}
            </button>
          </div>
        </div>

        <div
          className={`dropzone ${dragOver ? 'drag-over' : ''}`}
          onClick={() => inputRef.current?.click()}
          onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
          onDragLeave={() => setDragOver(false)}
          onDrop={onDrop}
        >
          <strong>Drag &amp; drop CSV files here</strong>
          <div className="hint">or click to browse — select as many files as you like (SAP / R12 / 11i invoice exports)</div>
          <input
            ref={inputRef}
            type="file"
            multiple
            accept=".csv,text/csv"
            style={{ display: 'none' }}
            onChange={(e) => onPick(e.target.files)}
          />
        </div>

        {previewing && <div className="loading"><span className="spinner" />Reading file information…</div>}

        {files.length > 0 && (
          <>
            <div className="metric-grid" style={{ marginTop: 20, marginBottom: 16 }}>
              <div className="metric accent"><div className="label">Files Selected</div><div className="value">{files.length}</div></div>
              <div className="metric"><div className="label">Ready to Add</div><div className="value">{usable.length}</div></div>
              <div className="metric success"><div className="label">Rows in Ready Files</div><div className="value">{fmtNum(totalRecords)}</div></div>
            </div>

            <table className="simple-table">
              <thead>
                <tr>
                  <th>File name</th><th>Rows</th><th>Columns</th><th>Invoice dates</th><th>Size</th><th>Status</th><th></th>
                </tr>
              </thead>
              <tbody>
                {files.map((f) => {
                  const p = previews[fileKey(f)];
                  return (
                    <tr key={fileKey(f)}>
                      <td>{f.name}</td>
                      <td>{p ? fmtNum(p.records) : '…'}</td>
                      <td>{p ? p.columns : '…'}</td>
                      <td>{p?.min_date ? `${fmtDay(p.min_date)} – ${fmtDay(p.max_date)}` : '—'}</td>
                      <td>{fmtBytes(f.size)}</td>
                      <td>{p ? <StatusCell p={p} /> : <span className="muted">Checking…</span>}</td>
                      <td>
                        <button className="btn btn-sm btn-ghost" onClick={() => removeFile(f)} disabled={uploading} title="Remove from selection">✕</button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>

            <div style={{ display: 'flex', gap: 12, alignItems: 'flex-end', justifyContent: 'flex-end', marginTop: 20, flexWrap: 'wrap' }}>
              <div className="form-row" style={{ margin: 0, minWidth: 280 }}>
                <label>Team / note (optional)</label>
                <input
                  className="input"
                  placeholder="e.g. AP Team EMEA — March export"
                  value={note}
                  maxLength={200}
                  onChange={(e) => setNote(e.target.value)}
                />
              </div>
              <button className="btn btn-primary" onClick={onUpload} disabled={uploading || previewing || usable.length === 0}>
                {uploading
                  ? <><span className="spinner" /> Adding &amp; checking for duplicates…</>
                  : `Add ${usable.length} file${usable.length === 1 ? '' : 's'} to database`}
              </button>
            </div>
          </>
        )}
      </div>

      {db && (
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Shared Database</h2>
            <div className="btn-group">
              <button className="btn" onClick={() => nav('/files')}>See all files</button>
              <button className="btn" onClick={() => nav('/records')}>Duplicate records</button>
            </div>
          </div>
          <div className="metric-grid">
            <div className="metric accent"><div className="label">Files Stored</div><div className="value">{fmtNum(db.total_files)}</div></div>
            <div className="metric"><div className="label">Rows Stored</div><div className="value">{fmtNum(db.total_records)}</div></div>
            <div className="metric warn"><div className="label">Flagged Duplicates</div><div className="value">{fmtNum(db.total_duplicates)}</div></div>
            <div className="metric"><div className="label">Keeping Data From</div><div className="value" style={{ fontSize: 20 }}>{fmtDay(db.retention?.cutoff)}</div></div>
          </div>

          <h3 style={{ margin: '16px 0 8px' }}>Recent uploads</h3>
          {recent.length === 0 ? (
            <div className="empty-state">No files yet — add the first ones above.</div>
          ) : (
            <table className="simple-table">
              <thead><tr><th>File</th><th>Uploaded by</th><th>Uploaded</th><th>Rows</th><th>Duplicates</th></tr></thead>
              <tbody>
                {recent.map((f) => (
                  <tr key={f.id}>
                    <td>{f.filename}{f.note && <div className="muted" style={{ fontSize: 12 }}>{f.note}</div>}</td>
                    <td>{f.uploaded_by_name || '—'}</td>
                    <td>{fmtDateTime(f.uploaded_at)}</td>
                    <td>{fmtNum(f.stored_count)}</td>
                    <td>{fmtNum(f.duplicate_count)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {db.files.length > recent.length && (
            <p style={{ marginBottom: 0 }}><Link to="/files">View all {db.files.length} files →</Link></p>
          )}
        </div>
      )}
    </>
  );
}
