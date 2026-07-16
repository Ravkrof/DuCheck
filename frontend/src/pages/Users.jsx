import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../api/client.js';
import { useAuth } from '../context/AuthContext.jsx';

const ROLE_OPTIONS = ['user', 'admin'];

function ConfirmDeleteModal({ target, onCancel, onConfirm, busy, error }) {
  return (
    <div className="save-preview" onClick={onCancel}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <h3>Delete user "{target.username}"?</h3>
        {error && <div className="error-banner">{error}</div>}
        <p style={{ color: 'var(--text-muted)' }}>
          This permanently removes the account. Records they previously edited are not affected. This cannot be undone.
        </p>
        <div className="actions">
          <button className="btn" onClick={onCancel} disabled={busy}>Cancel</button>
          <button className="btn btn-danger" onClick={onConfirm} disabled={busy}>
            {busy ? <><span className="spinner" />Deleting…</> : 'Delete User'}
          </button>
        </div>
      </div>
    </div>
  );
}

export default function Users() {
  const { user: me } = useAuth();
  const [users, setUsers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState('');

  const [newUsername, setNewUsername] = useState('');
  const [newEmail, setNewEmail] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [newRole, setNewRole] = useState('user');
  const [createErr, setCreateErr] = useState('');
  const [creating, setCreating] = useState(false);

  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleteErr, setDeleteErr] = useState('');
  const [deleting, setDeleting] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setUsers(await api.listUsers());
      setErr('');
    } catch (e) {
      setErr(e.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const onCreate = async (e) => {
    e.preventDefault();
    setCreateErr('');
    setCreating(true);
    try {
      await api.registerUser({ username: newUsername.trim(), email: newEmail.trim() || null, password: newPassword, role: newRole });
      setNewUsername(''); setNewEmail(''); setNewPassword(''); setNewRole('user');
      await load();
    } catch (ex) {
      setCreateErr(ex.message || 'Failed to create user');
    } finally {
      setCreating(false);
    }
  };

  const onConfirmDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    setDeleteErr('');
    try {
      await api.deleteUser(deleteTarget.id);
      setDeleteTarget(null);
      await load();
    } catch (ex) {
      setDeleteErr(ex.message || 'Failed to delete user');
    } finally {
      setDeleting(false);
    }
  };

  return (
    <>
      <h1 className="page-title">Manage Users</h1>
      <p className="page-subtitle">Create new accounts and remove ones no longer needed. Only administrators can access this page.</p>

      {err && <div className="error-banner">{err}</div>}

      <div className="card" style={{ maxWidth: 560 }}>
        <div className="card-header">
          <h2 className="card-title">Add User</h2>
        </div>
        {createErr && <div className="error-banner">{createErr}</div>}
        <form onSubmit={onCreate}>
          <div className="form-row">
            <label>Username</label>
            <input className="input" value={newUsername} onChange={(e) => setNewUsername(e.target.value)} minLength={3} maxLength={40} required />
          </div>
          <div className="form-row">
            <label>Email (optional)</label>
            <input className="input" type="email" value={newEmail} onChange={(e) => setNewEmail(e.target.value)} />
          </div>
          <div className="form-row">
            <label>Password</label>
            <input className="input" type="password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} minLength={6} maxLength={128} required />
          </div>
          <div className="form-row">
            <label>Account role</label>
            <select className="select" value={newRole} onChange={(e) => setNewRole(e.target.value)}>
              {ROLE_OPTIONS.map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
          </div>
          <button className="btn btn-primary" style={{ marginTop: 8 }} disabled={creating}>
            {creating ? <><span className="spinner" /> Creating…</> : 'Create User'}
          </button>
        </form>
      </div>

      <div className="card">
        <div className="card-header">
          <h2 className="card-title">Existing Users ({users.length})</h2>
        </div>
        {loading ? (
          <div className="loading"><span className="spinner" />Loading…</div>
        ) : (
          <table className="simple-table">
            <thead>
              <tr>
                <th>Username</th><th>Email</th><th>Account Role</th><th>Created</th><th>Last Login</th><th></th>
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id}>
                  <td>{u.username}</td>
                  <td>{u.email || '—'}</td>
                  <td><span className="pill pill-role">{u.role}</span></td>
                  <td>{u.created_at?.replace('T', ' ').replace('Z', '')}</td>
                  <td>{u.last_login_at ? u.last_login_at.replace('T', ' ').replace('Z', '') : '—'}</td>
                  <td>
                    <button
                      className="btn btn-sm btn-danger"
                      disabled={u.id === me?.id}
                      title={u.id === me?.id ? 'You cannot delete your own account' : 'Delete user'}
                      onClick={() => { setDeleteErr(''); setDeleteTarget(u); }}
                    >
                      Delete
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {deleteTarget && (
        <ConfirmDeleteModal
          target={deleteTarget}
          busy={deleting}
          error={deleteErr}
          onCancel={() => setDeleteTarget(null)}
          onConfirm={onConfirmDelete}
        />
      )}
    </>
  );
}
