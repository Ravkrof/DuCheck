import React, { useEffect, useState } from 'react';
import { api } from '../api/client.js';

export default function AuditLog() {
  const [rows, setRows] = useState([]);
  const [err, setErr] = useState('');
  const [filter, setFilter] = useState('');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    (async () => {
      try { setRows(await api.auditLog(500)); }
      catch (e) { setErr(e.message); }
      finally { setLoading(false); }
    })();
  }, []);

  const shown = rows.filter((r) => {
    const s = `${r.username || ''} ${r.action} ${r.entity || ''} ${r.entity_id || ''} ${r.details || ''}`.toLowerCase();
    return s.includes(filter.toLowerCase());
  });

  return (
    <>
      <h1 className="page-title">Audit Log</h1>
      <p className="page-subtitle">Append-only record of every user action across the application.</p>

      {err && <div className="error-banner">{err}</div>}

      <div className="card">
        <div className="card-header">
          <h2 className="card-title">Activity</h2>
          <input className="input" style={{ maxWidth: 260 }} placeholder="filter…" value={filter} onChange={(e) => setFilter(e.target.value)} />
        </div>
        {loading ? <div className="loading"><span className="spinner" />Loading…</div> : (
          <div>
            <div className="audit-row header">
              <div>Timestamp</div><div>User</div><div>Action</div><div>Details</div>
            </div>
            {shown.length === 0 && <div className="empty-state">No entries.</div>}
            {shown.map((r) => (
              <div className="audit-row" key={r.id}>
                <div title={r.ts}>{r.ts?.replace('T', ' ').replace('Z', '')}</div>
                <div><strong>{r.username || '—'}</strong></div>
                <div>
                  <span className="pill pill-role" style={{ textTransform: 'none' }}>{r.action}</span>
                  {r.entity && <span style={{ color: 'var(--text-muted)', marginLeft: 6 }}>{r.entity}{r.entity_id ? `#${r.entity_id}` : ''}</span>}
                </div>
                <div style={{ color: 'var(--text-muted)' }}>{r.details || ''}</div>
              </div>
            ))}
          </div>
        )}
      </div>
    </>
  );
}
