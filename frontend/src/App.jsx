import React from 'react';
import { Routes, Route, Navigate, NavLink, useNavigate } from 'react-router-dom';
import { useAuth } from './context/AuthContext.jsx';
import Login from './pages/Login.jsx';
import Upload from './pages/Upload.jsx';
import Files from './pages/Files.jsx';
import Dashboard from './pages/Dashboard.jsx';
import DuplicateRecords from './pages/DuplicateRecords.jsx';
import AuditLog from './pages/AuditLog.jsx';
import Account from './pages/Account.jsx';
import Users from './pages/Users.jsx';

function AppShell({ children }) {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const initials = (user?.username || '?').slice(0, 2).toUpperCase();
  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <img src="/assets/ir-logo.svg" alt="Ingersoll Rand" onError={(e) => { e.currentTarget.style.display = 'none'; }} />
          <div className="product-name">
            <span className="title">DuCheck</span>
            <span className="subtitle">Invoice Duplicate Detection</span>
          </div>
        </div>
        <nav>
          <NavLink to="/" end className={({ isActive }) => (isActive ? 'active' : '')}>Upload</NavLink>
          <NavLink to="/files" className={({ isActive }) => (isActive ? 'active' : '')}>Files</NavLink>
          <NavLink to="/dashboard" className={({ isActive }) => (isActive ? 'active' : '')}>Dashboard</NavLink>
          <NavLink to="/records" className={({ isActive }) => (isActive ? 'active' : '')}>Duplicate Records</NavLink>
          <NavLink to="/audit" className={({ isActive }) => (isActive ? 'active' : '')}>Audit Log</NavLink>
          {user?.role === 'admin' && (
            <NavLink to="/users" className={({ isActive }) => (isActive ? 'active' : '')}>Users</NavLink>
          )}
        </nav>
        <div className="spacer" />
        <div className="user-menu">
          <div className="user-avatar" title={`${user?.username} (${user?.role})`}>{initials}</div>
          <div className="user-meta" style={{ display: 'flex', flexDirection: 'column', lineHeight: 1.1 }}>
            <span style={{ fontSize: 13, fontWeight: 600 }}>{user?.username}</span>
            <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>{user?.role}</span>
          </div>
          <button className="btn btn-ghost btn-sm" onClick={() => nav('/account')}>Account</button>
          <button className="btn btn-ghost btn-sm" onClick={async () => { await logout(); nav('/login'); }}>Sign out</button>
        </div>
      </header>
      <main className="main">{children}</main>
      <footer className="footer-bar">
        DuCheck — Ingersoll Rand Invoice Duplicate Detection System
        &nbsp;•&nbsp; Developed by Tata Consultancy Services (TCS) &nbsp;•&nbsp; © 2026 Tata Consultancy Services. All rights reserved.
      </footer>
    </div>
  );
}

function PrivateRoute({ children }) {
  const { user, loading } = useAuth();
  if (loading) return <div className="loading"><span className="spinner" />Loading…</div>;
  if (!user) return <Navigate to="/login" replace />;
  return <AppShell>{children}</AppShell>;
}

function AdminRoute({ children }) {
  const { user, loading } = useAuth();
  if (loading) return <div className="loading"><span className="spinner" />Loading…</div>;
  if (!user) return <Navigate to="/login" replace />;
  if (user.role !== 'admin') return <Navigate to="/" replace />;
  return <AppShell>{children}</AppShell>;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/" element={<PrivateRoute><Upload /></PrivateRoute>} />
      <Route path="/files" element={<PrivateRoute><Files /></PrivateRoute>} />
      <Route path="/dashboard" element={<PrivateRoute><Dashboard /></PrivateRoute>} />
      <Route path="/records" element={<PrivateRoute><DuplicateRecords /></PrivateRoute>} />
      <Route path="/audit" element={<PrivateRoute><AuditLog /></PrivateRoute>} />
      <Route path="/account" element={<PrivateRoute><Account /></PrivateRoute>} />
      <Route path="/users" element={<AdminRoute><Users /></AdminRoute>} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
