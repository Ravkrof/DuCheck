import React, { useEffect, useState } from 'react';
import { api } from '../api/client.js';
import { fmtDateTime, fmtDay } from '../utils/format.js';
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer,
  PieChart, Pie, Cell,
} from 'recharts';

const COLORS = ['#0d4f9e', '#1775d6', '#3fa0f1', '#66b4f5', '#8bc7f7', '#b5dafa',
                '#c78500', '#1a8754', '#c03a2b', '#5c6b82'];

export default function Dashboard() {
  const [stats, setStats] = useState(null);
  const [err, setErr] = useState('');

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const s = await api.dashboardStats();
        if (alive) setStats(s);
      } catch (e) {
        if (alive) setErr(e.message);
      }
    })();
    return () => { alive = false; };
  }, []);

  if (err) return <div className="error-banner">{err}</div>;
  if (!stats) return <div className="loading"><span className="spinner" />Loading dashboard…</div>;

  const empty = stats.totals.files === 0;
  const topFiles = stats.by_source.slice(0, 10);
  const ret = stats.retention;

  return (
    <>
      <h1 className="page-title">Dashboard</h1>
      <p className="page-subtitle">
        Duplicate-detection statistics across the whole shared database — every team's files, keeping
        the last {ret.months} months of data (invoice dates from {fmtDay(ret.cutoff)} onward).
      </p>

      {empty && (
        <div className="info-banner" style={{ marginBottom: 20 }}>
          The shared database is empty. Add files from the <strong>Upload</strong> tab to begin.
        </div>
      )}

      <div className="metric-grid">
        <div className="metric accent"><div className="label">Files Stored</div><div className="value">{stats.totals.files}</div></div>
        <div className="metric"><div className="label">Total Records</div><div className="value">{stats.totals.total_records.toLocaleString()}</div></div>
        <div className="metric warn"><div className="label">Duplicates Found</div><div className="value">{stats.totals.duplicates.toLocaleString()}</div></div>
        <div className="metric success">
          <div className="label">Clean Records</div>
          <div className="value">{stats.totals.clean.toLocaleString()}</div>
          <div className="delta">{(100 - stats.totals.duplicate_pct).toFixed(2)}% clean</div>
        </div>
        <div className="metric danger">
          <div className="label">Duplicate %</div>
          <div className="value">{stats.totals.duplicate_pct}%</div>
        </div>
      </div>

      <div className="card">
        <div className="card-header"><h2 className="card-title">Data Coverage</h2></div>
        <table className="simple-table">
          <tbody>
            <tr><td>Retention window</td><td><strong>{ret.months} months</strong> — rows dated before {fmtDay(ret.cutoff)} are removed automatically</td></tr>
            <tr><td>Oldest invoice stored</td><td>{fmtDay(ret.oldest_invoice_date)}</td></tr>
            <tr><td>Newest invoice stored</td><td>{fmtDay(ret.newest_invoice_date)}</td></tr>
            <tr><td>Contributors</td><td>{stats.totals.contributors}</td></tr>
            <tr>
              <td>Last upload</td>
              <td>{stats.last_upload ? <>{stats.last_upload.filename} by <strong>{stats.last_upload.uploaded_by_name || 'unknown'}</strong>, {fmtDateTime(stats.last_upload.uploaded_at)}</> : '—'}</td>
            </tr>
          </tbody>
        </table>
      </div>

      {stats.by_month?.length > 0 && (
        <div className="card">
          <div className="card-header"><h2 className="card-title">Records by Invoice Month</h2></div>
          <ResponsiveContainer width="100%" height={300}>
            <BarChart data={stats.by_month}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e4e8f0" />
              <XAxis dataKey="month" tick={{ fontSize: 11 }} />
              <YAxis tick={{ fontSize: 12 }} />
              <Tooltip formatter={(v) => v.toLocaleString()} />
              <Legend wrapperStyle={{ fontSize: 12 }} />
              <Bar dataKey="clean" stackId="a" fill="#1a8754" name="Clean" />
              <Bar dataKey="duplicates" stackId="a" fill="#c78500" name="Duplicates" />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}

      {stats.by_uploader?.length > 0 && (
        <div className="card">
          <div className="card-header"><h2 className="card-title">Contributions by User</h2></div>
          <table className="simple-table">
            <thead><tr><th>Uploaded by</th><th>Files</th><th>Records</th><th>Duplicates</th><th>Last upload</th></tr></thead>
            <tbody>
              {stats.by_uploader.map((u) => (
                <tr key={u.name}>
                  <td><strong>{u.name}</strong></td>
                  <td>{u.files}</td>
                  <td>{u.records.toLocaleString()}</td>
                  <td>{u.duplicates.toLocaleString()}</td>
                  <td>{fmtDateTime(u.last_upload)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {stats.by_source?.length > 0 && (
        <div className="card">
          <div className="card-header"><h2 className="card-title">Duplicates by File</h2></div>
          <table className="simple-table">
            <thead>
              <tr>
                <th>File</th><th>Uploaded by</th><th>Total records</th><th>Duplicates</th>
                <th>Clean</th><th>Duplicate %</th>
              </tr>
            </thead>
            <tbody>
              {stats.by_source.map((s) => (
                <tr key={s.file_id}>
                  <td>{s.source} <span className="muted">#{s.file_id}</span></td>
                  <td>{s.uploaded_by || '—'}</td>
                  <td>{s.total.toLocaleString()}</td>
                  <td><strong>{s.duplicates.toLocaleString()}</strong></td>
                  <td>{s.clean.toLocaleString()}</td>
                  <td>
                    <span style={{ color: s.duplicate_pct > 10 ? 'var(--danger)' : s.duplicate_pct > 5 ? 'var(--warn)' : 'var(--success)' }}>
                      {s.duplicate_pct}%
                    </span>
                    <div className="progress-bar"><div className="fill" style={{ width: `${Math.min(s.duplicate_pct, 100)}%` }} /></div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="chart-grid">
        {stats.by_source?.length > 0 && (
          <div className="card">
            <div className="card-header"><h2 className="card-title">Duplicate Distribution (top 10 files)</h2></div>
            <ResponsiveContainer width="100%" height={320}>
              <PieChart>
                <Pie
                  data={topFiles}
                  dataKey="duplicates"
                  nameKey="source"
                  innerRadius={60}
                  outerRadius={100}
                  paddingAngle={2}
                >
                  {topFiles.map((_, i) => <Cell key={i} fill={COLORS[i % COLORS.length]} />)}
                </Pie>
                <Tooltip formatter={(v) => v.toLocaleString()} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
              </PieChart>
            </ResponsiveContainer>
          </div>
        )}

        {stats.by_rule?.length > 0 && (
          <div className="card">
            <div className="card-header"><h2 className="card-title">Rule Triggers</h2></div>
            <ResponsiveContainer width="100%" height={320}>
              <BarChart data={stats.by_rule}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e4e8f0" />
                <XAxis dataKey="name" tick={{ fontSize: 12 }} />
                <YAxis tick={{ fontSize: 12 }} />
                <Tooltip
                  formatter={(v) => v.toLocaleString()}
                  labelFormatter={(label) => {
                    const r = stats.by_rule.find((x) => x.name === label);
                    return r ? `${label} — ${r.description}` : label;
                  }}
                />
                <Bar dataKey="count" fill="#1775d6" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}

        {stats.by_source?.length > 0 && (
          <div className="card">
            <div className="card-header"><h2 className="card-title">Records by File (top 10)</h2></div>
            <ResponsiveContainer width="100%" height={320}>
              <BarChart data={topFiles} layout="vertical">
                <CartesianGrid strokeDasharray="3 3" stroke="#e4e8f0" />
                <XAxis type="number" tick={{ fontSize: 12 }} />
                <YAxis dataKey="source" type="category" width={200} tick={{ fontSize: 11 }} />
                <Tooltip formatter={(v) => v.toLocaleString()} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Bar dataKey="clean" stackId="a" fill="#1a8754" name="Clean" />
                <Bar dataKey="duplicates" stackId="a" fill="#c78500" name="Duplicates" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}

        {stats.by_action?.length > 0 && (
          <div className="card">
            <div className="card-header"><h2 className="card-title">Actions Distribution</h2></div>
            <ResponsiveContainer width="100%" height={320}>
              <PieChart>
                <Pie data={stats.by_action} dataKey="count" nameKey="action" outerRadius={110}>
                  {stats.by_action.map((a, i) => {
                    const color = a.action === 'Positive' ? '#1a8754'
                                : a.action === 'False Positive' ? '#c03a2b'
                                : a.action === 'Below Threshold' ? '#c78500' : COLORS[i % COLORS.length];
                    return <Cell key={i} fill={color} />;
                  })}
                </Pie>
                <Tooltip formatter={(v) => v.toLocaleString()} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
              </PieChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>

      <div className="card">
        <div className="card-header"><h2 className="card-title">Active Detection Rules</h2></div>
        <table className="simple-table">
          <thead><tr><th>Rule</th><th>Description</th><th>Triggered</th></tr></thead>
          <tbody>
            {stats.by_rule.map((r) => (
              <tr key={r.name}>
                <td><strong>{r.name}</strong></td>
                <td>{r.description}</td>
                <td>{r.count.toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
