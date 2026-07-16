# DuCheck User Guide

This guide explains every feature available to a regular DuCheck user: logging in, uploading invoice files, reviewing the dashboard, working the duplicate records grid, and reading the audit log.

Anyone with a valid username and password has access to all of the features in this guide. There is a separate Admin Guide for the extra tasks that only an administrator account can do (mainly creating new user accounts).

---

## 1. Logging In

1. Open the application in your browser at the address your administrator gave you (for example `http://<server-address>:8000` or `http://<server-address>:5173` in a development setup).
2. Enter your **username** and **password**.
3. Click **Sign in**.

If you do not have an account yet, ask your administrator to create one for you. There is no self-registration option in the app, only an administrator can create new accounts (see the Admin Guide). If you forget your password entirely and cannot log in at all, you will also need an administrator's help, but if you are logged in and just want to change your password, you can do that yourself from the Account page (see section 6 below).

Once logged in, your session stays active for a set number of hours (12 hours by default) before you need to log in again.

---

## 2. Navigating the App

After logging in you will see a top bar with four tabs (a fifth, **Users**, only appears if you are an administrator, see the Admin Guide):

- **Upload**: start a new duplicate detection run or add a file to the current one
- **Dashboard**: charts and summary numbers for the active session
- **Duplicate Records**: the main working grid where duplicates are reviewed and actioned
- **Audit Log**: a read only history of everything anyone has done in the app

On the right side of the top bar you will see your username, your role, an **Account** button, and a **Sign out** button.

---

## 3. Upload Page

This is the homepage and the starting point for any new piece of work.

### Starting a new detection run
1. Click **Choose files**, or drag and drop one or more CSV files onto the drop zone. The app accepts SAP, R12, and 11i style invoice exports.
2. The app reads each file and shows a preview: total files, total records, average records per file, and a table listing each file's name, record count, column count, size, and status (Ready, or an error message if the file could not be read).
3. Review the preview, then click **Run Duplicate Detection**.
4. The app runs all 6 detection rules against the combined data and takes you to the **Duplicate Records** page with the results.

This creates a brand new working session. Any previous session is kept in history but is no longer the "active" one.

### Adding a file to the current session
If a session is already active, the Upload page also shows an **Active Persistent Dataset** panel with:
- The current totals (total records, duplicates, clean, duplicate percentage)
- A table of every source file that has been loaded into this session so far

To add another file without starting over:
1. Click **Append File & Re-detect**.
2. Choose a single CSV file.
3. The app combines it with everything already in the session and re-runs all 6 rules across the full, combined data set.

Any Action, Role, or Comments you had already entered on existing rows are carried forward automatically, matched by Invoice Number and Source File. You do not lose your prior review work by adding a file.

---

## 4. Dashboard Page

The Dashboard gives you an at-a-glance summary of the active session:

- **Top metric tiles**: files processed, total records, duplicates found, clean records (with clean percentage), and duplicate percentage.
- **Duplicates by Source File table**: a per-file breakdown of total records, duplicates, clean records, and duplicate percentage, with a small progress bar.
- **Duplicate Distribution** pie chart: how duplicates are split across source files.
- **Rule Triggers** bar chart: how many duplicates each of the 6 rules caught. Hover a bar to see the rule's full description.
- **Records by Source** stacked bar chart: clean vs. duplicate records per file.
- **Actions Distribution** pie chart: how many records are currently marked Positive, False Positive, or Below Threshold.
- **Active Detection Rules table**: a reference list of all 6 rules, their description, and how many times each has been triggered in this session.

If no files have been processed yet, the Dashboard shows a banner prompting you to upload files first.

### The 6 detection rules, in plain terms

| Rule | What it compares | Meaning |
| --- | --- | --- |
| Rule_1 | Invoice Date + Amount + Vendor + Invoice No | Same invoice details repeated |
| Rule_2 | GIN_Num + Amount + Vendor + Invoice No | Same goods receipt reference repeated |
| Rule_3 | Invoice Date + Amount + Vendor | Same date, amount, and vendor |
| Rule_4 | Invoice Date + Vendor + Invoice No | Same date, vendor, and invoice number |
| Rule_5 | Invoice Date + Amount + Invoice No | Same date, amount, and invoice number |
| Rule_6 | Amount + Vendor + Invoice No | Same amount, vendor, and invoice number |

Two things are always excluded from every rule automatically:
- Vendors on the internal exclusion list
- Invoice numbers that start with "ERS" (not case sensitive)

If Rule_6 fires and the invoice amount is under $10,000, the record is automatically tagged **Below Threshold** instead of a plain duplicate, since low value matches on those three fields alone are considered lower risk.

---

## 5. Duplicate Records Page (the main grid)

This is where the actual review work happens. It opens showing every duplicate record found in the active session.

### Reading the grid
Each row is one duplicate record. Rows that belong to the same **Group ID** (the same suspected duplicate cluster) are grouped together with a visual divider between groups.

Key columns include: S No, Group ID, Row Index, Action, Role, Comments, Threshold Status, Broken Rules, Broken Rules With Source, Business Unit, Unique Invoice ID/Ref, Invoice Number, Invoice Date, Invoice Amount, Vendor Number, Payment ID/Ref, Payment Date, Payment Amount, Source File, and GIN_Num.

Long text values (like Broken Rules or Source File) can be clicked to open a full text viewer with a Copy button.

### Editing a record
Three fields are editable directly in the grid:
- **Action**: choose Positive, False Positive, or Below Threshold from the dropdown
- **Role**: choose Maker, Checker, or leave blank. This is a workflow tag for the record itself, it has nothing to do with your own login permissions
- **Comments**: free text notes

As you edit, changed cells turn **yellow** so you can see at a glance what you have touched but not yet saved.

### Saving your changes
1. Click **Save changes (N)** in the toolbar (the number shows how many unsaved edits you have).
2. A review window opens listing every change you are about to make: the row, its group and invoice number, and a "from -> to" line for each field you changed.
3. Click **Confirm & Save** to commit them, or **Cancel** to go back and keep editing.

If someone else edited the same row while you were working on it, the save will report a conflict for that row, refresh it with the latest data, and let you redo your change on top of the current version. Nothing is silently overwritten.

### Searching and filtering
- **Global search** (top left of the toolbar) searches across all text and numeric columns at once.
- **Per column filters**: click into the small filter box under any column header and type a value, then press Enter (or type a comma to add multiple values at once). Each value you add appears as a removable chip. Multiple chips on the same column are combined with OR (matches any of them); different columns are combined with AND.
- Text columns do a "contains" match by default. Type `=exact value` for an exact match instead.
- Numeric columns (like Invoice Amount or Group ID) accept operators: `>100`, `>=100`, `<50`, `<=50`, `!=2`, or a range like `10-50`. A plain number matches that exact value.
- Click **Clear filters** to remove every filter and the global search in one click.

### Highlighting rows
Click the star icon on the left of any row to mark it for your own attention. This is stored in your browser only (not shared with other users) and survives page refreshes for that session. Turn on **Show only highlighted** to filter the grid down to just your starred rows. **Clear highlights** removes all your stars at once.

### Customizing the columns you see
Click **Columns (N/M)** to open the column panel:
- Tick or untick a column to show or hide it
- Drag the handle on the left of each row to reorder columns
- **Reset** returns to the default column set and order
- **Show all** re-enables every column without changing their order

### Sorting
Click a column header to sort by it (ascending first, click again for descending, a third click returns to the default sort by Group ID). Rows within the same group are always kept together even when sorting by another column.

### Fullscreen and paging
- Click **Fullscreen** to expand the grid to fill the whole window, useful when reviewing a lot of data. Click **Exit fullscreen** to return.
- Choose how many rows per page to show (100, 200, 500, or 1000) from the page size dropdown.
- Use the page navigation buttons («, ‹, ›, ») at the bottom to move between pages.

### Exporting to CSV
Two export buttons are available in the toolbar:
- **Export all**: every duplicate record in the session
- **Export active**: only records currently marked Positive

You can also get **False Positive** only or **Below Threshold** only exports through the same export mechanism if your administrator or a saved link provides that option; the file always downloads as a plain CSV you can open in Excel.

---

## 6. Audit Log Page

This page shows an append only history of every action taken in the app: logins, file uploads, edits, exports, and more. Each entry shows the timestamp, the user who performed it, the action, and any extra details.

Use the filter box at the top to search the log by user, action, or details text.

This log cannot be edited or deleted from the app, it exists so that any change to the data can always be traced back to who made it and when.

---

## 7. Account Page

Click **Account** in the top right, from any page, to manage your own login.

- The top card shows your username and account role (read only).
- The **Change Password** card lets you set a new password yourself:
  1. Enter your **current password**.
  2. Enter a **new password** (at least 6 characters) and confirm it.
  3. Click **Update Password**.

If your current password is entered incorrectly, or the new password and confirmation do not match, you will see an error message and nothing is changed. On success you will see a confirmation message, your new password takes effect immediately, you do not need to log out and back in, though you will need to use the new password the next time you do log in.

There is no option to change your own username, email, or account role, that requires an administrator.

---

## 8. Signing Out

Click **Sign out** in the top right at any time to end your session. You will need to log in again to continue working.

---

## Quick Tips

- The **Role** column in the grid (Maker/Checker) is unrelated to your own account role (user/admin). It is just a label you can put on a record as part of your review workflow.
- You can change your own password any time from the Account page, you do not need to ask an administrator unless you are locked out entirely and cannot log in at all.
- Unsaved edits are kept even if you change filters, search, or pages, they are only lost if you leave the app entirely without saving.
- If nothing shows up on Dashboard or Duplicate Records, it usually means no files have been uploaded yet, start from the Upload page.
