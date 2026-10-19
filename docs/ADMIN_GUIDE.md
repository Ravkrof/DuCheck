# DuCheck Admin Guide

Administrators can do everything described in the [User Guide](USER_GUIDE.md) (upload files, review the grid, export CSVs, read the audit log) plus a set of admin only tasks: creating user accounts, resetting passwords, removing any team's files from the shared database, running the 16-month retention cleanup on demand, running and deploying the application, and general upkeep of the server it runs on.

This guide focuses on the admin specific parts. Read the User Guide first if you have not already, it covers the everyday screens in detail.

---

## 1. Two different kinds of "role", do not mix them up

DuCheck has two completely separate ideas that are both called "role":

1. **Account role** (`admin` or `user`): controls whether someone can create new accounts. Stored on the user's login account.
2. **Record role** (`Maker` or `Checker`, blank allowed): a label you can put on any duplicate record in the grid as part of your review workflow. Any logged in user, admin or not, can set this.

Everything in this guide about "admin only" refers to the **account role**, not the record field.

---

## 2. Managing User Accounts

There is now a **Users** page in the app itself, it only appears in the top nav when you are logged in as an admin. This is the normal, day to day way to manage accounts. The API commands further down are still useful for scripting or for the one situation the UI cannot help with (a user who is fully locked out and cannot log in at all).

### 2.1 Creating a user (in the app)

1. Click **Users** in the top nav.
2. Fill in the **Add User** form: username (3 to 40 characters), an optional email, a password (6 to 128 characters), and the account role (`user` or `admin`).
3. Click **Create User**. The new account appears immediately in the **Existing Users** table below.

### 2.2 Deleting a user (in the app)

1. On the **Users** page, find the account in the table and click **Delete**.
2. Confirm in the dialog that appears. Deletion is immediate and permanent.

Two safety rules are enforced automatically:
- You cannot delete your own account, the **Delete** button is disabled for the row matching whoever you are logged in as.
- You cannot delete the last remaining admin account, the app will refuse with an error so you can never lock everyone out of user management.

Deleting a user does not touch anything they have already edited, records keep the change but the `updated_by` reference will point at an id that no longer resolves to a username. Files they uploaded stay in the shared database and still show their username; only an admin can remove those files afterwards.

### 2.3 Password changes (in the app)

Any logged in user, including admins, can change their own password from the **Account** page (top right, **Account** button) without needing you at all: current password, new password, confirm, done. You only need to get involved if someone is locked out and cannot log in in the first place, see section 2.6 below for that case.

### 2.4 Doing the same things via the API

Everything above is backed by real endpoints, useful if you want to script account creation (for example, bulk-loading a team roster) instead of clicking through the form one at a time.

Log in and get a token:
```
curl -X POST http://localhost:8000/api/auth/login -H "Content-Type: application/json" -d "{\"username\":\"admin\",\"password\":\"YOUR_PASSWORD\"}"
```
The response contains an `access_token` field. Copy that value, you will need it for every command below. Tokens expire after 12 hours by default (`DUCHECK_TOKEN_TTL_MIN`).

Create a user:
```
curl -X POST http://localhost:8000/api/auth/register -H "Content-Type: application/json" -H "Authorization: Bearer YOUR_TOKEN" -d "{\"username\":\"jsmith\",\"password\":\"a-strong-password\",\"email\":\"jsmith@company.com\",\"role\":\"user\"}"
```
`role` accepts `"user"` or `"admin"`, anything else is silently treated as `"user"`. Only an admin token can call this endpoint, a regular user token gets a 403 Forbidden response.

List users:
```
curl http://localhost:8000/api/auth/users -H "Authorization: Bearer YOUR_TOKEN"
```

Delete a user (by id, from the list above):
```
curl -X DELETE http://localhost:8000/api/auth/users/USER_ID -H "Authorization: Bearer YOUR_TOKEN"
```
Same two safety rules apply here as in the UI: you cannot delete yourself, and you cannot delete the last remaining admin.

### 2.5 Changing your own password via the API

```
curl -X POST http://localhost:8000/api/auth/change-password -H "Content-Type: application/json" -H "Authorization: Bearer YOUR_TOKEN" -d "{\"current_password\":\"old-password\",\"new_password\":\"new-password\"}"
```
This only works for your own account and requires knowing your current password, it is not a way to reset someone else's password. For that, see the next section.

### 2.6 Break glass: a user is locked out and cannot log in at all

If someone has genuinely forgotten their password and cannot log in to use the Account page themselves, there is still no self-service "forgot password" flow. The fix is a direct, one time update to the database using the app's own password hashing function so the stored hash stays compatible:

```
cd backend
.venv\Scripts\activate
python -c "
from core.auth import hash_password
from core.database import db_write
new_hash = hash_password('the-new-password')
with db_write() as conn:
    conn.execute('UPDATE users SET password_hash = ? WHERE username = ?', (new_hash, 'jsmith'))
print('done')
"
```

Run this from the `backend` folder so the `core` package resolves correctly, and only while you have shell access to the server. Give the user the temporary password out of band and have them change it themselves from the Account page afterward.

---

## 3. Managing the Shared Database

DuCheck keeps one shared, historical database for every team; there are no sessions. Each uploaded file adds its rows, and duplicate detection re-runs across all stored rows whenever files are added or removed or old data ages out. See the User Guide's "How DuCheck works" section for the everyday view.

### 3.1 Removing files

Regular users can only remove files they uploaded themselves. As an admin you can remove **any** file from the **Files** page: tick one or more files and click **Remove selected**, or use **Remove** on a single row. This is how you clean up a file a user added by mistake, a duplicate export, or a file from someone who has left.

Removing a file deletes all of its rows, including any review edits (Action / Role / Comments) on them, and re-runs detection. The confirmation window shows exactly how many rows and review edits will be lost. Every removal is recorded in the audit log with the file name, who originally uploaded it, and how many rows were removed.

Via the API:
```
curl -X POST http://localhost:8000/api/files/delete -H "Content-Type: application/json" -H "Authorization: Bearer YOUR_TOKEN" -d "{\"ids\":[12,13]}"
```
File ids are shown in the **ID** column of the Files page, or returned by `GET /api/files`.

### 3.2 Data retention (16 months)

Rows whose **Invoice Date** is more than 16 months before today are deleted automatically:

- at server startup, and then every 6 hours while the server runs;
- rows that are already that old are skipped when a file is uploaded (the Upload page warns about them first);
- a file whose rows have all aged out is removed from the Files list;
- if a row's Invoice Date could not be read, its file's upload date is used instead.

Every cleanup that removes something is written to the audit log as `retention_purge` by user `system`, with the cutoff date and the files that were emptied.

To run the cleanup immediately, click **Run retention cleanup** on the Files page (admins only), or:
```
curl -X POST http://localhost:8000/api/files/retention/run -H "Authorization: Bearer YOUR_TOKEN"
```

The window and the check frequency are set with environment variables (see section 5, step 4): `DUCHECK_RETENTION_MONTHS` (default `16`) and `DUCHECK_RETENTION_CHECK_HOURS` (default `6`). Shortening the window deletes data permanently at the next check, so take a backup first (section 8).

### 3.3 Upgrading from the session-based version

Earlier versions of DuCheck stored each upload as a "session". The first time the new version starts against an old database it automatically:

1. moves the files and rows of the session that was **active** into the shared database (each file gets the note "Migrated from session #N" and is credited to the user who created that session);
2. keeps the Action / Role / Comments that had been entered on those rows;
3. drops the old session tables (older, inactive sessions were earlier snapshots of the same data and are not kept);
4. applies the 16-month retention, so migrated rows older than that are removed straight away.

The migration is logged in the audit log as `migrate_sessions`. **Back up `ducheck.db` before the first start of the new version** (section 8) in case you need to look at the old sessions again.

### 3.4 Re-running detection

Detection runs automatically after every upload, file removal and retention cleanup, and once at every server start. If you change the vendor exclusions file (`global_vendor_exclusions.csv`), restart the server so the new list is loaded and applied to all stored data.

---

## 4. Running the App Locally (for testing changes)

### Backend
```
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

### Frontend (development only, with hot reload)
```
cd frontend
npm install
npm run dev
```
Visit `http://localhost:5173`. The dev server proxies `/api` and `/assets` requests through to the backend on port 8000, so both need to be running.

The Windows shortcuts `run_backend.bat` and `run_frontend.bat` in the project root do the same two things automatically, including creating the virtual environment and installing packages on first run.

---

## 5. Deploying to a Server (production)

In production you do not run the frontend dev server at all. You build the React app once into static files and let the backend serve everything from a single process on a single port.

### Step 1: Build the frontend
```
cd frontend
npm run build
```
This produces `frontend/dist`. This step needs Node.js, but only at build time, the server that runs the app afterward does not need Node installed at all.

### Step 2: Copy files to the server
Copy the `backend` folder and the `frontend/dist` folder to the server, keeping them in the same relative layout as in the repository (`backend/` next to `frontend/dist/`).

### Step 3: Set up Python on the server
```
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### Step 4: Set persistent environment variables
Set these as real system environment variables on the server (not just in a terminal session), so they survive reboots:

| Variable | Purpose | Recommendation |
| --- | --- | --- |
| `DUCHECK_JWT_SECRET` | Signs login tokens | Set a fixed value (`python -c "import secrets;print(secrets.token_hex(32))"`), otherwise a new one is generated on first run and can log everyone out if the app folder is ever rebuilt |
| `DUCHECK_DB_PATH` | Location of the SQLite database | Point it somewhere outside the app's install folder, so redeploying code never risks the data file |
| `DUCHECK_TOKEN_TTL_MIN` | How long a login stays valid (minutes) | Default 720 (12 hours), raise or lower to match your security needs |
| `DUCHECK_DEFAULT_USER`, `DUCHECK_DEFAULT_PASS`, `DUCHECK_DEFAULT_EMAIL` | Seed admin credentials on first run | Set these before the first ever run, or change the password immediately after |
| `DUCHECK_VENDOR_EXCL_FILE` | Path to the vendor exclusions CSV | Only needed if you keep this file outside the default location |
| `DUCHECK_RETENTION_MONTHS` | How many months of invoice data to keep | Default 16. Rows with an older Invoice Date are deleted automatically |
| `DUCHECK_RETENTION_CHECK_HOURS` | How often the automatic retention cleanup runs | Default 6 (it also runs at every startup) |

### Step 5: Start the app
```
uvicorn main:app --host 0.0.0.0 --port 8000
```
Note there is no `--reload` here, that flag is for development only and should never be used in production. Run a single process (do not add `--workers`): uploads, file removals and re-detection are coordinated inside one process.

### Step 6: Keep it running (Windows service)
Running `uvicorn` directly in a terminal stops the app the moment that terminal closes. Use a service manager such as [NSSM](https://nssm.cc/) so the app starts on boot and restarts automatically if it crashes:

```
nssm install DuCheck "C:\path\to\backend\.venv\Scripts\python.exe" "-m uvicorn main:app --host 0.0.0.0 --port 8000"
nssm set DuCheck AppDirectory "C:\path\to\backend"
nssm set DuCheck AppEnvironmentExtra DUCHECK_JWT_SECRET=<your-value> DUCHECK_DB_PATH=C:\path\to\data\ducheck.db
nssm start DuCheck
```

Useful follow up commands:
```
nssm status DuCheck
nssm restart DuCheck
nssm stop DuCheck
```

### Step 7: Open the firewall port
```
New-NetFirewallRule -DisplayName "DuCheck" -Direction Inbound -LocalPort 8000 -Protocol TCP -Action Allow
```

### Step 8: Tell users where to go
Users open `http://<server-ip-or-hostname>:8000/` in their browser. There is no separate frontend address in production, the backend serves the built UI directly.

---

## 6. Security Checklist Before Going Live

- Change the default `admin / admin123` credentials immediately (see section 2.4, or set `DUCHECK_DEFAULT_USER`/`DUCHECK_DEFAULT_PASS` before the very first run).
- Set an explicit `DUCHECK_JWT_SECRET` rather than relying on the auto generated one.
- CORS is currently wide open (`allow_origins=["*"]` in `backend/main.py`). This is low risk when the frontend and backend are served from the same origin (the normal production setup), but tighten it if you ever split them across different hosts.
- Plain HTTP has no encryption, anything typed into the login form travels in clear text on the network. If this matters for your deployment, put a reverse proxy (IIS or nginx) in front of the app to terminate HTTPS, or run uvicorn directly with `--ssl-keyfile` and `--ssl-certfile`.
- Back up `ducheck.db` regularly (see section 8).

---

## 7. Audit Log, from an admin perspective

Every login, upload (added, skipped or failed), file removal, retention cleanup, edit, export, and user creation is written to the `audit_log` table and shown on the in app Audit Log page. This is your primary tool for answering "who changed this record", "who uploaded or removed this file" or "who exported this data and when". The log is append only, there is no way to edit or delete entries from within the app, which is intentional for traceability.

---

## 8. Backing Up the Database

The entire application's data (users, uploaded files, records, review edits, audit log) lives in one SQLite file, `ducheck.db` (or wherever `DUCHECK_DB_PATH` points). Because the app runs SQLite in WAL mode, you can safely back it up while the app is still running:

```
sqlite3 ducheck.db ".backup 'ducheck_backup.db'"
```

If you do not have the `sqlite3` command line tool available, the same thing can be done in Python:
```
python -c "
import sqlite3
src = sqlite3.connect('ducheck.db')
dst = sqlite3.connect('ducheck_backup.db')
src.backup(dst)
print('done')
"
```

Schedule this on a recurring basis (daily is reasonable for most teams) and keep backups somewhere other than the same disk as the live database.

---

## 9. Logs and Troubleshooting

- Application logs are written to `backend/logs/ducheck.log`, and also printed to the console/service output.
- A simple health check endpoint exists at `GET /api/health`, it returns `{"ok": true, "name": "DuCheck", "version": "..."}` if the backend process is alive and responding.
- If users report they cannot log in after a server restart, check whether `DUCHECK_JWT_SECRET` is set as a fixed value. If it is not, every restart generates a new one and logs everyone out (users just need to log in again, no data is lost).
- If an upload is rejected, check the Status column in the Upload page preview first. The usual cause is a missing required column (Invoice Number, Invoice Date, Invoice Amount, Vendor Number); the message lists the columns that were found. A file reported as "Identical file already in the database" was skipped on purpose.
- If rows seem to be missing, check the Files page "Rows stored" column (hover for how many were skipped as too old or removed by retention) and the audit log for `retention_purge` and `delete_file` entries.

---

## Quick Reference: Common Admin Commands

| Task | How |
| --- | --- |
| Create or delete a user | **Users** page in the app (admin only) |
| Change your own password | **Account** page in the app (any user) |
| Reset a locked-out user's password | Direct DB update, see section 2.6 |
| Get an admin token (for scripting) | `curl -X POST http://localhost:8000/api/auth/login -H "Content-Type: application/json" -d "{\"username\":\"admin\",\"password\":\"...\"}"` |
| Create a user via API | `curl -X POST http://localhost:8000/api/auth/register -H "Authorization: Bearer TOKEN" -H "Content-Type: application/json" -d "{\"username\":\"...\",\"password\":\"...\",\"role\":\"user\"}"` |
| Check the app is alive | `curl http://localhost:8000/api/health` |
| Back up the database | `sqlite3 ducheck.db ".backup 'backup.db'"` |
| Restart the Windows service | `nssm restart DuCheck` |
| View recent logs | Open `backend/logs/ducheck.log` |
| Remove any team's file | **Files** page (admins can remove any file) |
| Purge data older than 16 months now | **Run retention cleanup** on the Files page, or `curl -X POST http://localhost:8000/api/files/retention/run -H "Authorization: Bearer TOKEN"` |
