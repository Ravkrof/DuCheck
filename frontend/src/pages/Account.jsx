import React, { useState } from 'react';
import { api } from '../api/client.js';
import { useAuth } from '../context/AuthContext.jsx';

export default function Account() {
  const { user } = useAuth();
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [err, setErr] = useState('');
  const [ok, setOk] = useState('');
  const [busy, setBusy] = useState(false);

  const onSubmit = async (e) => {
    e.preventDefault();
    setErr('');
    setOk('');
    if (newPassword.length < 6) {
      setErr('New password must be at least 6 characters.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setErr('New password and confirmation do not match.');
      return;
    }
    setBusy(true);
    try {
      await api.changePassword(currentPassword, newPassword);
      setOk('Password updated successfully.');
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
    } catch (ex) {
      setErr(ex.message || 'Failed to update password');
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <h1 className="page-title">Account</h1>
      <p className="page-subtitle">Manage your own login details.</p>

      <div className="card" style={{ maxWidth: 480 }}>
        <div className="card-header">
          <h2 className="card-title">Signed in as</h2>
        </div>
        <div className="form-row">
          <label>Username</label>
          <input className="input" value={user?.username || ''} disabled />
        </div>
        <div className="form-row">
          <label>Account role</label>
          <input className="input" value={user?.role || ''} disabled />
        </div>
      </div>

      <div className="card" style={{ maxWidth: 480 }}>
        <div className="card-header">
          <h2 className="card-title">Change Password</h2>
        </div>
        {err && <div className="error-banner">{err}</div>}
        {ok && <div className="info-banner">{ok}</div>}
        <form onSubmit={onSubmit}>
          <div className="form-row">
            <label>Current password</label>
            <input
              className="input"
              type="password"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              required
            />
          </div>
          <div className="form-row">
            <label>New password</label>
            <input
              className="input"
              type="password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              minLength={6}
              required
            />
          </div>
          <div className="form-row">
            <label>Confirm new password</label>
            <input
              className="input"
              type="password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              minLength={6}
              required
            />
          </div>
          <button className="btn btn-primary" style={{ marginTop: 8 }} disabled={busy}>
            {busy ? <><span className="spinner" /> Updating…</> : 'Update Password'}
          </button>
        </form>
      </div>
    </>
  );
}
