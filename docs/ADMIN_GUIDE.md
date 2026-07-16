# DuCheck Admin Guide

Administrators can do everything described in the [User Guide](USER_GUIDE.md) (upload files, review the grid, export CSVs, read the audit log) plus a set of admin only tasks: creating user accounts, resetting passwords, running and deploying the application, and general upkeep of the server it runs on.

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

Deleting a user does not touch anything they have already edited, records keep the change but the `updated_by` reference will point at an id that no longer resolves to a username.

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

## 3. Running the App Locally (for testing changes)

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

## 4. Deploying to a Server (production)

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
| `DUCHECK_JWT_SECRET` | Signs login tokens | Set a fixed value (`python -c "import secrets;print(secrets.token_hex(32))"`), otherwise a new one is generated on first run and can invalidate sessions if the app folder is ever rebuilt |
| `DUCHECK_DB_PATH` | Location of the SQLite database | Point it somewhere outside the app's install folder, so redeploying code never risks the data file |
| `DUCHECK_TOKEN_TTL_MIN` | How long a login stays valid (minutes) | Default 720 (12 hours), raise or lower to match your security needs |
| `DUCHECK_DEFAULT_USER`, `DUCHECK_DEFAULT_PASS`, `DUCHECK_DEFAULT_EMAIL` | Seed admin credentials on first run | Set these before the first ever run, or change the password immediately after |
| `DUCHECK_VENDOR_EXCL_FILE` | Path to the vendor exclusions CSV | Only needed if you keep this file outside the default location |

### Step 5: Start the app
```
uvicorn main:app --host 0.0.0.0 --port 8000
```
Note there is no `--reload` here, that flag is for development only and should never be used in production.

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

## 5. Security Checklist Before Going Live

- Change the default `admin / admin123` credentials immediately (see section 2.4, or set `DUCHECK_DEFAULT_USER`/`DUCHECK_DEFAULT_PASS` before the very first run).
- Set an explicit `DUCHECK_JWT_SECRET` rather than relying on the auto generated one.
- CORS is currently wide open (`allow_origins=["*"]` in `backend/main.py`). This is low risk when the frontend and backend are served from the same origin (the normal production setup), but tighten it if you ever split them across different hosts.
- Plain HTTP has no encryption, anything typed into the login form travels in clear text on the network. If this matters for your deployment, put a reverse proxy (IIS or nginx) in front of the app to terminate HTTPS, or run uvicorn directly with `--ssl-keyfile` and `--ssl-certfile`.
- Back up `ducheck.db` regularly (see section 7).

---

## 6. Audit Log, from an admin perspective

Every login, upload, edit, export, and user creation is written to the `audit_log` table and shown on the in app Audit Log page. This is your primary tool for answering "who changed this record" or "who exported this data and when". The log is append only, there is no way to edit or delete entries from within the app, which is intentional for traceability.

---

## 7. Backing Up the Database

The entire application's data (users, sessions, records, audit log) lives in one SQLite file, `ducheck.db` (or wherever `DUCHECK_DB_PATH` points). Because the app runs SQLite in WAL mode, you can safely back it up while the app is still running:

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

## 8. Logs and Troubleshooting

- Application logs are written to `backend/logs/ducheck.log`, and also printed to the console/service output.
- A simple health check endpoint exists at `GET /api/health`, it returns `{"ok": true, "name": "DuCheck", "version": "..."}` if the backend process is alive and responding.
- If users report they cannot log in after a server restart, check whether `DUCHECK_JWT_SECRET` is set as a fixed value. If it is not, every restart generates a new one and invalidates every existing session (users just need to log in again, no data is lost).
- If uploads fail with a file read error, the issue is almost always the CSV's column layout not matching what the detection rules expect, check the error message shown in the Upload page's file preview table first.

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
