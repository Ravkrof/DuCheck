const TOKEN_KEY = 'ducheck_token';

export function getToken() {
  return sessionStorage.getItem(TOKEN_KEY);
}
export function setToken(t) {
  if (t) sessionStorage.setItem(TOKEN_KEY, t);
  else sessionStorage.removeItem(TOKEN_KEY);
}

async function request(path, { method = 'GET', body, headers = {}, isForm = false, raw = false } = {}) {
  const token = getToken();
  const opts = {
    method,
    headers: {
      ...(isForm ? {} : { 'Content-Type': 'application/json' }),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...headers,
    },
    body: isForm ? body : body ? JSON.stringify(body) : undefined,
  };
  const res = await fetch(path, opts);
  if (raw) return res;
  if (res.status === 401) {
    setToken(null);
    window.dispatchEvent(new Event('ducheck:logout'));
    throw new Error('Not authenticated');
  }
  const text = await res.text();
  const data = text ? safeJson(text) : null;
  if (!res.ok) {
    const msg = (data && (data.detail || data.message)) || `HTTP ${res.status}`;
    throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
  }
  return data;
}

function safeJson(s) { try { return JSON.parse(s); } catch { return s; } }

export const api = {
  login: (username, password) => request('/api/auth/login', { method: 'POST', body: { username, password } }),
  me: () => request('/api/auth/me'),
  logout: () => request('/api/auth/logout', { method: 'POST' }),
  registerUser: (body) => request('/api/auth/register', { method: 'POST', body }),
  changePassword: (current_password, new_password) =>
    request('/api/auth/change-password', { method: 'POST', body: { current_password, new_password } }),
  listUsers: () => request('/api/auth/users'),
  deleteUser: (id) => request(`/api/auth/users/${id}`, { method: 'DELETE' }),

  // --- Shared dataset files ---------------------------------------
  previewFiles: (formData) => request('/api/files/preview', { method: 'POST', body: formData, isForm: true }),
  uploadFiles:  (formData) => request('/api/files/upload',  { method: 'POST', body: formData, isForm: true }),
  listFiles: () => request('/api/files'),
  deleteFiles: (ids) => request('/api/files/delete', { method: 'POST', body: { ids } }),
  retention: () => request('/api/files/retention'),
  runRetention: () => request('/api/files/retention/run', { method: 'POST' }),

  // --- Duplicate records ------------------------------------------
  getSummary: () => request('/api/duplicates/summary'),
  /**
   * Paginated, filtered, sorted query against duplicate_records.
   *
   *   queryDuplicates({
   *     page: 1, page_size: 200,
   *     sort_by: 'group_id', sort_dir: 'asc',
   *     global_search: '',
   *     filters: { group_id: { values: ['2', '>100'] } },
   *   })
   */
  queryDuplicates: (body) => request('/api/duplicates/query', { method: 'POST', body }),
  applyEdits: (edits) => request('/api/duplicates/edits', { method: 'POST', body: { edits } }),

  /** Download duplicates as CSV; pass `fileId` to limit to one uploaded file. */
  downloadCSV: async (scope = 'all', fileId = null) => {
    const token = getToken();
    const qs = `scope=${encodeURIComponent(scope)}${fileId != null ? `&file_id=${encodeURIComponent(fileId)}` : ''}`;
    const res = await fetch(`/api/duplicates/export?${qs}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) throw new Error(`Export failed: ${res.status}`);
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `duplicates_${scope}${fileId != null ? `_file${fileId}` : ''}_${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  },

  dashboardStats: () => request('/api/dashboard/stats'),
  auditLog: (limit = 200) => request(`/api/dashboard/audit?limit=${limit}`),
  health: () => request('/api/health'),
};
