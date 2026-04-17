import React, { useRef, useState, useEffect, useCallback } from 'react';
import { api } from '../api/client.js';
import { useNavigate } from 'react-router-dom';

function fmtBytes(n) {
  if (n == null || n < 0) return '—';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(2)} MB`;
}

export default function Upload() {
  const [files, setFiles] = useState([]);
  const [preview, setPreview] = useState(null);
  const [previewing, setPreviewing] = useState(false);
  const [processing, setProcessing] = useState(false);
  const [err, setErr] = useState('');
  const [activeInfo, setActiveInfo] = useState(null);
  const [appendBusy, setAppendBusy] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const inputRef = useRef(null);
  const appendInputRef = useRef(null);
  const nav = useNavigate();

  const loadActive = useCallback(async () => {
    try {
      const s = await api.dashboardStats();
      setActiveInfo(s.session ? s : null);
    } catch {
      setActiveInfo(null);
    }
  }, []);

  useEffect(() => { loadActive(); }, [loadActive]);

  const onPick = (f) => {
    const arr = Array.from(f || []).filter(Boolean);
    setFiles(arr);
    setPreview(null);
    setErr('');
    if (arr.length > 0) runPreview(arr);
  };

  const runPreview = async (arr) => {
    setPreviewing(true);
    try {
      const fd = new FormData();
      arr.forEach((f) => fd.append('files', f));
      const p = await api.previewFiles(fd);
      setPreview(p);
    } catch (e) {
      setErr(e.message);
    } finally {
      setPreviewing(false);
    }
  };

  const onDrop = (e) => {
    e.preventDefault();
    setDragOver(false);
    onPick(e.dataTransfer.files);
  };

  const onProcess = async () => {
    if (!files.length) return;
    setProcessing(true);
    setErr('');
    try {
      const fd = new FormData();
      files.forEach((f) => fd.append('files', f));
      fd.append('label', `Upload ${new Date().toLocaleString()}`);
      const res = await api.processFiles(fd);
      nav('/records', { state: { newSession: res.session_id } });
    } catch (e) {
      setErr(e.message);
    } finally {
      setProcessing(false);
    }
  };

  const onAppend = async (file) => {
    if (!file) return;
    setAppendBusy(true);
    setErr('');
    try {
      const fd = new FormData();
      fd.append('file', file);
      const res = await api.appendFile(fd);
      await loadActive();
      nav('/records', { state: { newSession: res.session_id } });
    } catch (e) {
      setErr(e.message);
    } finally {
      setAppendBusy(false);
      if (appendInputRef.current) appendInputRef.current.value = '';
    }
  };

  return (
    <>
      <h1 className="page-title">Upload Input Invoice Files</h1>
      <p className="page-subtitle">
        Start a new duplicate-detection run by uploading one or more CSV files. Each file is analysed with all 6 detection rules and the results are persisted in a new working session.
      </p>

      {err && <div className="error-banner" style={{ marginBottom: 16 }}>{err}</div>}

      <div className="card">
        <div className="card-header">
          <h2 className="card-title">New Detection Run</h2>
          <div className="btn-group">
            <button className="btn" onClick={() => inputRef.current?.click()}>Choose files</button>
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
          <div className="hint">or click to browse — supports multiple files (SAP / R12 / 11i invoice exports)</div>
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

        {preview && (
          <>
            <div className="metric-grid" style={{ marginTop: 20, marginBottom: 16 }}>
              <div className="metric accent">
                <div className="label">Total Files</div>
                <div className="value">{preview.total_files}</div>
              </div>
              <div className="metric">
                <div className="label">Total Records</div>
                <div className="value">{preview.total_records.toLocaleString()}</div>
              </div>
              <div className="metric success">
                <div className="label">Average Records / File</div>
                <div className="value">{Math.round(preview.avg_records).toLocaleString()}</div>
              </div>
            </div>

            <h3 style={{ margin: '8px 0' }}>Input File Details</h3>
            <table className="simple-table">
              <thead>
                <tr>
                  <th>File name</th>
                  <th>Records</th>
                  <th>Columns</th>
                  <th>Size</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {preview.files.map((f, i) => (
                  <tr key={i}>
                    <td>{f.filename}</td>
                    <td>{f.records.toLocaleString()}</td>
                    <td>{f.columns}</td>
                    <td>{fmtBytes(f.size_bytes)}</td>
                    <td>{f.error ? <span style={{ color: 'var(--danger)' }}>{f.error}</span> : <span style={{ color: 'var(--success)' }}>Ready</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>

            <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 20 }}>
              <button className="btn btn-primary" onClick={onProcess} disabled={processing}>
                {processing ? <><span className="spinner" /> Running detection…</> : 'Run Duplicate Detection'}
              </button>
            </div>
          </>
        )}
      </div>

      {activeInfo?.session && (
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Active Persistent Dataset</h2>
            <span className="session-chip">Session #{activeInfo.session.id}</span>
          </div>
          <p style={{ color: 'var(--text-muted)', marginTop: 0 }}>
            An active session exists. Any edits you have made to roles, comments, and actions are preserved in the
            database. You can append another file to the existing dataset and re-run detection across all rows.
          </p>
          <div className="metric-grid">
            <div className="metric"><div className="label">Total Records</div><div className="value">{activeInfo.totals.total_records.toLocaleString()}</div></div>
            <div className="metric warn"><div className="label">Duplicates</div><div className="value">{activeInfo.totals.duplicates.toLocaleString()}</div></div>
            <div className="metric success"><div className="label">Clean</div><div className="value">{activeInfo.totals.clean.toLocaleString()}</div></div>
            <div className="metric accent"><div className="label">Duplicate %</div><div className="value">{activeInfo.totals.duplicate_pct}%</div></div>
          </div>

          <h3 style={{ margin: '16px 0 8px' }}>Source Files in Active Session</h3>
          <table className="simple-table">
            <thead>
              <tr><th>File</th><th>Records</th><th>Columns</th><th>Size</th></tr>
            </thead>
            <tbody>
              {activeInfo.sources.map((s, i) => (
                <tr key={i}>
                  <td>{s.filename}</td>
                  <td>{(s.record_count || 0).toLocaleString()}</td>
                  <td>{s.column_count}</td>
                  <td>{fmtBytes(s.size_bytes)}</td>
                </tr>
              ))}
            </tbody>
          </table>

          <div style={{ marginTop: 20, padding: 16, background: 'var(--panel-2)', border: '1px solid var(--border)', borderRadius: 'var(--radius)' }}>
            <strong>Add a new file to check against the active dataset</strong>
            <div style={{ color: 'var(--text-muted)', fontSize: 13, marginBottom: 12 }}>
              A new session is created with the combined data; user edits to roles, comments, and actions are carried over
              where Invoice Number + Source File match.
            </div>
            <input
              ref={appendInputRef}
              type="file"
              accept=".csv,text/csv"
              style={{ display: 'none' }}
              onChange={(e) => onAppend(e.target.files?.[0])}
            />
            <button className="btn btn-primary" disabled={appendBusy} onClick={() => appendInputRef.current?.click()}>
              {appendBusy ? <><span className="spinner" /> Re-running detection…</> : 'Append File & Re-detect'}
            </button>
          </div>
        </div>
      )}
    </>
  );
}
