# DuCheck — Invoice Duplicate Detection (Modernised)

Modern rewrite of the original Streamlit tool as a **React single-page app** served by a **FastAPI + SQLite** backend with authentication, logging, persistent state, and a full-featured data grid.

DuCheck keeps **one shared, historical database**. There are no sessions: every team adds its invoice files to the same place, and each new file is checked for duplicates against everything already stored. Data older than **16 months** is removed automatically.

The business rules (all 6 named rules — `Rule_1` .. `Rule_6`) and every existing detection behaviour (vendor exclusions, ERS-prefix exclusion, `Rule_6` under-$10,000 threshold) are preserved exactly from the original `Duplicate_detection.py`.

User and admin documentation: [docs/USER_GUIDE.md](docs/USER_GUIDE.md) and [docs/ADMIN_GUIDE.md](docs/ADMIN_GUIDE.md).

---

## Feature summary

Authentication & logging
- JWT-based login (bcrypt password hashing)
- Default admin seeded on first run (`admin / admin123` — change after install)
- Self-service password change for any logged-in user, from the Account page
- Admin-only Users page for creating and deleting accounts (with safeguards against deleting yourself or the last remaining admin)
- Append-only audit log of all user actions (uploads, file removals, retention purges, edits, exports), viewable in-app and stored in SQLite

Shared database & uploads
- One shared dataset for every team — no sessions to start, pick or lose
- Upload **many CSV files at once** (drag-and-drop or file picker; you can keep adding files to the selection before uploading)
- Preview before adding: rows, columns, size, invoice date range, and warnings for problems
- Each upload is checked for duplicates against **all stored data** plus the other files in the same upload
- Identical files (same content as a file already stored) are skipped automatically, so a file added twice by mistake does not double-count
- Optional team / note label on each upload

File history & removal
- **Files** page listing every stored file: who uploaded it, when, note, invoice date range, rows stored, duplicates, reviewed rows, size
- Remove one file or select several and remove them together; all of their rows are deleted and detection re-runs
- Users can remove files they uploaded; admins can remove any file
- Jump from a file straight to its duplicates, or export just that file's duplicates

Retention
- Rows whose Invoice Date is more than 16 months before today are removed automatically (at startup and every 6 hours), and rows already that old are skipped at upload
- Files left with no rows are removed; every purge is written to the audit log
- Admins can run the cleanup on demand from the Files page
- Window and check interval are configurable (`DUCHECK_RETENTION_MONTHS`, `DUCHECK_RETENTION_CHECK_HOURS`)

Dashboard
- Totals, duplicate %, clean records, per-rule triggers, data coverage (oldest/newest invoice, retention cutoff, last upload)
- Charts: records by invoice month, duplicate distribution by file, rule triggers, records by file, action breakdown
- Contributions by user, and a per-file breakdown table

Duplicate records (main feature)
- Columns: S No, Group ID, Record ID, Action, Role (editable), Comments (editable), Threshold Status, broken_rules, broken_rules_with_source, Business Unit, Unique Invoice ID/Ref, Invoice Number, Invoice Date, Invoice Amount, Vendor Number, Payment ID/Ref, Payment Date, Payment Amount, Source File, GIN_Num, File ID, Uploaded By, Uploaded At
- Per-column sort, per-column text filter, and global search
- Column reordering (drag & drop) + show/hide columns
- Same Group ID rows sorted together with a group divider
- Inline editing for Action / Role / Comments — **edited cells are highlighted in yellow**
- "Save" button opens a **review modal** showing every change before committing
- Review edits are tied to the stored row, so they **survive every re-detection** (new uploads, file removals, retention purges) as long as the row is still a duplicate
- Fullscreen view for the grid
- CSV export (all / active / below-threshold / false-positive, optionally for a single file)
- **Optimistic concurrency** (version field per row): simultaneous edits are detected and the user is prompted to refresh conflicting rows

Concurrency
- SQLite WAL mode for safe concurrent reads during writes
- Serialised transactions for writes via a process-level lock and `BEGIN IMMEDIATE`
- Uploads, file removals and retention purges are applied one at a time (each followed by a full re-detection), so two teams uploading at once never see a half-applied result
- Per-record `version` column for optimistic concurrency on edits

---

## How the shared database works

```
uploaded_files     one row per CSV: filename, note, uploaded_by, uploaded_at, row counts, content hash
  └─ records       every stored invoice row (file_id → uploaded_files, cascades on delete)
       └─ duplicate_records   rows flagged by the rules; id == records.id, holds action / role / comments
```

Whenever the set of stored rows changes (upload, file removal, retention purge), detection re-runs over **all** of `records` and `duplicate_records` is rebuilt. Group IDs are renumbered on each run, but the Record ID of a row never changes, and any row a user has edited keeps its Action / Role / Comments.

Upgrading from the old session-based version: on first start, the previously *active* session's files, rows and review edits are moved into the shared database automatically, and the old session tables are dropped (see the Admin Guide).

---

## Project layout

```
ducheck/
  backend/
    main.py                         # FastAPI entry (startup migration + retention worker)
    core/
      duplicate_detection.py        # Preserved detection logic (6 rules)
      dataset.py                    # Shared dataset: ingest, re-detect, delete, retention, migration
      database.py                   # SQLite schema, read/write helpers
      auth.py                       # JWT + bcrypt authentication
    routes/
      auth_routes.py                # /api/auth/*
      files_routes.py               # /api/files/* (preview, upload, list, delete, retention)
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
        Upload.jsx                  # homepage (multi-file upload + database summary)
        Files.jsx                   # every uploaded file, who/when, remove files
        Dashboard.jsx               # charts + stats
        DuplicateRecords.jsx        # advanced data grid (main tab)
        AuditLog.jsx
        Account.jsx
        Users.jsx                   # admin only
      context/AuthContext.jsx
      api/client.js
      utils/format.js
      styles.css
      App.jsx
      main.jsx
    package.json
    vite.config.js
    index.html
  docs/
    USER_GUIDE.md
    ADMIN_GUIDE.md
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
- `DUCHECK_RETENTION_MONTHS` — how many months of data to keep, default 16
- `DUCHECK_RETENTION_CHECK_HOURS` — how often the automatic cleanup runs, default 6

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

Visit `http://localhost:8000/`. Run a **single** uvicorn worker: uploads and re-detection are serialised with an in-process lock.

---

## Input files

CSV files must have a header row containing at least **Invoice Number**, **Invoice Date**, **Invoice Amount** and **Vendor Number** (matched case-insensitively). These columns are also stored when present: Business Unit, Currency, Unique Invoice ID/Reference, Payment ID/Reference, Payment Date, Payment Amount. Invoice Dates are read month-first when ambiguous (`03/04/2025` = 4 March 2025); rows whose date cannot be read are kept and age out based on their upload date.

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

Invoice amounts are compared as numbers, so `1,234.50` and `1234.5` in different files match.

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

POST   /api/files/preview   (multipart: files[])          -> per-file details, no changes
POST   /api/files/upload    (multipart: files[], note)    -> add files to the shared database
GET    /api/files                                         -> every stored file + totals
POST   /api/files/delete    { "ids": [1, 2] }             -> remove files (uploader or admin)
DELETE /api/files/{file_id}                               -> remove one file
GET    /api/files/retention                               -> { months, cutoff }
POST   /api/files/retention/run                (admin)    -> purge expired rows now

GET  /api/duplicates/summary          -> counts for the shared dataset
POST /api/duplicates/query            -> paginated / filtered / sorted grid rows
POST /api/duplicates/edits            -> bulk edit with version check
GET  /api/duplicates/export?scope=all | active | false_positive | below_threshold [&file_id=N]

GET  /api/dashboard/stats
GET  /api/dashboard/audit?limit=200
```
