# DuCheck — Invoice Duplicate Detection (Modernised)

Modern rewrite of the original Streamlit tool as a **React single-page app** served by a **FastAPI + SQLite** backend with authentication, logging, persistent state, and a full-featured data grid.

The business rules (all 6 named rules — `Rule_1` .. `Rule_6`) and every existing detection behaviour (vendor exclusions, ERS-prefix exclusion, `Rule_6` under-$10,000 threshold) are preserved exactly from the original `Duplicate_detection.py`.

---

## Feature summary

Authentication & logging
- JWT-based login (bcrypt password hashing)
- Default admin seeded on first run (`admin / admin123` — change after install)
- Self-service password change for any logged-in user, from the Account page
- Admin-only Users page for creating and deleting accounts (with safeguards against deleting yourself or the last remaining admin)
- Append-only audit log of all user actions, viewable in-app and stored in SQLite

Upload & detection
- Drag-and-drop CSV upload with per-file details (records, columns, size) and totals
- Real preview before running detection
- Runs all 6 rules with identical logic to the original app
- Persistent active session in SQLite

Dashboard
- Totals, duplicate %, clean records, per-rule triggers
- Charts: duplicate distribution (pie), rule triggers (bar), records-by-source (stacked bar), action breakdown (pie)
- Detailed breakdown table per source file

Duplicate records (main feature)
- Columns: S No, Group ID, Row Index, Action, Role (editable), Comments (editable), Threshold Status, broken_rules, broken_rules_with_source, Business Unit, Unique Invoice ID/Ref, Invoice Number, Invoice Date, Invoice Amount, Vendor Number, Payment ID/Ref, Payment Date, Payment Amount, Source File, GIN_Num
- Per-column sort, per-column text filter, and global search
- Column reordering (drag & drop) + show/hide columns
- Same Group ID rows sorted together with a group divider
- Inline editing for Action / Role / Comments — **edited cells are highlighted in yellow**
- "Save" button opens a **review modal** showing every change before committing
- Fullscreen view for the grid
- CSV export (all / active / below-threshold / false-positive)
- **Optimistic concurrency** (version field per row): simultaneous edits are detected and the user is prompted to refresh conflicting rows

Add-a-file workflow
- Upload a single new CSV on the Upload page — the app creates a new session, re-runs detection over the existing + new rows, and **carries forward your edits** (role, comments, action) for matching Invoice Number + Source File

Concurrency
- SQLite WAL mode for safe concurrent reads during writes
- Serialised transactions for writes via a process-level lock and `BEGIN IMMEDIATE`
- Per-record `version` column for optimistic concurrency on edits

---

## Project layout

```
ducheck/
  backend/
    main.py                         # FastAPI entry
    core/
      duplicate_detection.py        # Preserved detection logic (6 rules)
      database.py                   # SQLite schema, read/write helpers
      auth.py                       # JWT + bcrypt authentication
    routes/
      auth_routes.py                # /api/auth/*
      files_routes.py               # /api/files/preview | /process | /append
      duplicates_routes.py          # /api/duplicates/*
      dashboard_routes.py           # /api/dashboard/*
    assets/
      ir-logo.svg                   # local brand asset (fallback)
    global_vendor_exclusions.csv    # preserved from original app
    requirements.txt
  frontend/
    src/
      pages/
        Login.jsx
        Upload.jsx                  # homepage (upload + file details)
        Dashboard.jsx               # charts + stats
        DuplicateRecords.jsx        # advanced data grid (main tab)
        AuditLog.jsx
      context/AuthContext.jsx
      api/client.js
      styles.css
      App.jsx
      main.jsx
    package.json
    vite.config.js
    index.html
  sample_data/                      # copy of the original /data CSVs for convenience
  README.md
```

---

## Running locally

### 1. Backend (Python 3.10+)

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

On first run the database (`ducheck.db`) is created and an `admin / admin123` account is seeded. Change the credentials immediately via the admin register endpoint or by editing the user record. The JWT secret is written to `backend/.jwt_secret` on first run — back it up or set `DUCHECK_JWT_SECRET` explicitly.

Environment overrides:
- `DUCHECK_DB_PATH` — location of the SQLite database file
- `DUCHECK_JWT_SECRET` — override the JWT signing key
- `DUCHECK_TOKEN_TTL_MIN` — token lifetime, default 720 min
- `DUCHECK_DEFAULT_USER`, `DUCHECK_DEFAULT_PASS`, `DUCHECK_DEFAULT_EMAIL` — seed credentials
- `DUCHECK_VENDOR_EXCL_FILE` — path to the vendor-exclusions CSV

### 2. Frontend

```bash
cd frontend
npm install
npm run dev                         # http://localhost:5173
```

OR 
```bash
Backend:
uvicorn main:app --reload

Frontend:
npm run dev -- --host localhost
```

The dev server proxies `/api` and `/assets` to `http://localhost:8000`.

### 3. Production single-service

Build the frontend, then run only the backend — it will serve the static bundle:

```bash
cd frontend
npm run build                       # produces frontend/dist
cd ../backend
uvicorn main:app --host 0.0.0.0 --port 8000
```

Visit `http://localhost:8000/`.

---

## Preserved detection behaviour

All six named rules are retained, each using the original column-position mapping:

| Rule | Columns | Meaning |
| --- | --- | --- |
| Rule_1 | 4,5,6,7 | Invoice Date + Amount + Vendor + Invoice No |
| Rule_2 | 12,5,6,7 | GIN_Num + Amount + Vendor + Invoice No |
| Rule_3 | 4,5,6 | Invoice Date + Amount + Vendor |
| Rule_4 | 4,6,7 | Invoice Date + Vendor + Invoice No |
| Rule_5 | 4,5,7 | Invoice Date + Amount + Invoice No |
| Rule_6 | 5,6,7 | Amount + Vendor + Invoice No |

Other preserved rules:
- Vendors in `global_vendor_exclusions.csv` are excluded from every rule
- Invoice numbers starting with `ERS` (case-insensitive) are excluded from every rule
- When Rule_6 fires and Invoice Amount is `< $10,000`, the row is auto-flagged **Below Threshold**

---

## API quick reference

```
POST /api/auth/login                  -> { access_token, user }
GET  /api/auth/me
POST /api/auth/logout
POST /api/auth/register               (admin only)
POST /api/auth/change-password        -> change your own password
GET  /api/auth/users                  (admin only) -> list all accounts
DELETE /api/auth/users/{user_id}      (admin only) -> delete an account

POST /api/files/preview   (multipart) -> file details
POST /api/files/process   (multipart) -> creates new active session
POST /api/files/append    (multipart) -> appends to active session

GET  /api/duplicates/active           -> session + sources + records
GET  /api/duplicates/sessions         -> list historical sessions
POST /api/duplicates/edits            -> bulk edit with version check
GET  /api/duplicates/export?scope=all | active | false_positive | below_threshold

GET  /api/dashboard/stats
GET  /api/dashboard/audit?limit=200
```
