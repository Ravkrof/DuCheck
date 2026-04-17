import React, { useState, useEffect } from 'react';
import { useAuth } from '../context/AuthContext.jsx';
import { useNavigate } from 'react-router-dom';

export default function Login() {
  const { user, login } = useAuth();
  const nav = useNavigate();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => { if (user) nav('/'); }, [user, nav]);

  const onSubmit = async (e) => {
    e.preventDefault();
    setErr('');
    setBusy(true);
    try {
      await login(username.trim(), password);
      nav('/');
    } catch (ex) {
      setErr(ex.message || 'Login failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login-shell">
      <div className="login-card">
        <div className="brand-center">
          <img src="/assets/ir-logo.svg" alt="Ingersoll Rand" onError={(e) => { e.currentTarget.style.display = 'none'; }} />
          <div className="title">DuCheck</div>
          <div className="sub">Invoice Duplicate Detection</div>
        </div>
        {err && <div className="error-banner">{err}</div>}
        <form onSubmit={onSubmit}>
          <div className="form-row">
            <label>Username</label>
            <input className="input" value={username} onChange={(e) => setUsername(e.target.value)} autoFocus required />
          </div>
          <div className="form-row">
            <label>Password</label>
            <input className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
          </div>
          <button className="btn btn-primary" style={{ width: '100%', marginTop: 8 }} disabled={busy}>
            {busy ? <><span className="spinner" /> Signing in…</> : 'Sign in'}
          </button>
        </form>
        <div style={{ marginTop: 24, fontSize: 11, color: 'var(--text-muted)', textAlign: 'center' }}>
          Default credentials on first run: <b>admin / admin123</b><br/>
          Change them after installation.
        </div>
      </div>
    </div>
  );
}
