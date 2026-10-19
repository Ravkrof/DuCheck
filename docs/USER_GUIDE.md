# DuCheck User Guide

This guide explains every feature available to a regular DuCheck user: logging in, adding invoice files to the shared database, managing the files you have uploaded, reviewing the dashboard, working the duplicate records grid, and reading the audit log.

Anyone with a valid username and password has access to all of the features in this guide. There is a separate Admin Guide for the extra tasks that only an administrator account can do (creating user accounts, removing other people's files, running the retention cleanup on demand).

---

## How DuCheck works: one shared database

DuCheck has **one shared, historical database** that every team adds to. There are no sessions to start or switch between:

- When you upload a file, its rows are added to the shared database and checked for duplicates against **everything already stored** — your team's earlier files and every other team's files — as well as against the other files you uploaded at the same time.
- Everyone sees the same files, the same duplicates and the same review notes.
- Data is kept for **16 months**. Rows whose Invoice Date is more than 16 months before today are removed automatically, so the database always covers roughly the last 16 months.
- If a file was added by mistake, or replaced by a corrected export, you can remove it from the **Files** page and every row it contributed disappears.

---

## 1. Logging In

1. Open the application in your browser at the address your administrator gave you (for example `http://<server-address>:8000` or `http://<server-address>:5173` in a development setup).
2. Enter your **username** and **password**.
3. Click **Sign in**.

If you do not have an account yet, ask your administrator to create one for you. There is no self-registration option in the app, only an administrator can create new accounts (see the Admin Guide). If you forget your password entirely and cannot log in at all, you will also need an administrator's help, but if you are logged in and just want to change your password, you can do that yourself from the Account page (see section 8 below).

Once logged in, your login stays valid for a set number of hours (12 hours by default) before you need to log in again.

---

## 2. Navigating the App

After logging in you will see a top bar with five tabs (a sixth, **Users**, only appears if you are an administrator, see the Admin Guide):

- **Upload**: add one or more files to the shared database
- **Files**: every file in the database, who added it and when; remove files here
- **Dashboard**: charts and summary numbers for the whole shared database
- **Duplicate Records**: the main working grid where duplicates are reviewed and actioned
- **Audit Log**: a read only history of everything anyone has done in the app

On the right side of the top bar you will see your username, your role, an **Account** button, and a **Sign out** button.

---

## 3. Upload Page

This is the homepage and where new data comes in.

### Adding files
1. Click **Choose files**, or drag and drop one or more CSV files onto the drop zone. You can select many files at once, and you can keep clicking **Add more files** (or dropping more files) to build up your selection from different folders before uploading. The app accepts SAP, R12, and 11i style invoice exports.
2. The app reads each file and lists it with its row count, column count, invoice date range, size, and a status:
   - **Ready**: the file will be added.
   - A yellow warning: the file will be added but something is worth knowing — for example some rows are older than 16 months and will be skipped, or the file is identical to one already in the database and will be skipped.
   - A red error: the file cannot be used (for example a required column is missing). It will not be uploaded.
3. Remove any file you do not want with the **✕** button on its row, or click **Clear selection** to start over.
4. Optionally type a **Team / note** (for example "AP Team EMEA — March export"). It is shown next to the file on the Files page so others know where it came from.
5. Click **Add N files to database**.

DuCheck adds the files and re-checks the whole database for duplicates. You then see an **Upload Result** table showing, for each file, whether it was **Added**, **Skipped** or **Failed**, how many rows were added, and how many of its rows were flagged as duplicates. Click **View duplicates in these files** to open the Duplicate Records grid filtered to just the files you uploaded.

### What gets skipped automatically
- **Identical files**: if a file has exactly the same content as a file already in the database (or as another file in the same upload), it is skipped, so uploading the same export twice does not create a wave of false duplicates.
- **Rows older than 16 months**: rows whose Invoice Date is more than 16 months before today are not stored. If every row in a file is that old, the whole file is skipped.

### Required columns
Each CSV needs a header row with at least **Invoice Number**, **Invoice Date**, **Invoice Amount** and **Vendor Number** (capitalisation does not matter). Business Unit, Currency, Unique Invoice ID/Reference, Payment ID/Reference, Payment Date and Payment Amount are stored too when present. Dates such as `03/04/2025` are read month first (4 March 2025).

### Shared Database panel
Below the uploader, the **Shared Database** panel shows how many files and rows are stored, how many rows are flagged as duplicates, the earliest date being kept, and the five most recent uploads with who added them. **See all files** opens the Files page.

---

## 4. Files Page

The Files page lists every file currently in the shared database, newest first. For each file you can see:

- **ID** and **File** name, with the team / note underneath if one was given
- **Uploaded by** and **Uploaded** (date and time, in your local time zone)
- **Invoice dates**: the earliest and latest Invoice Date among the file's stored rows
- **Rows stored**: how many of its rows are still in the database. If some rows were skipped at upload or have since aged out, it also shows how many were originally read (hover for the breakdown)
- **Duplicates**: how many of its rows are currently flagged. Click the number to open the grid filtered to this file
- **Reviewed**: how many of its duplicate rows have review edits (Action / Role / Comments)
- **Size**

Use the search box (file name, note, uploader or ID) and the **All uploaders** dropdown to narrow the list.

### Removing files
You can remove files **you uploaded**. (Administrators can remove anyone's files.) Files you cannot remove have their checkbox and **Remove** button greyed out.

- To remove one file, click **Remove** on its row.
- To remove several, tick their checkboxes (the header checkbox selects every file in the current list that you are allowed to remove) and click **Remove selected**.

A confirmation window lists the files and tells you how many rows will be deleted, how many of them are flagged duplicates, and how many review edits will be lost. Click **Remove** to confirm.

Removing a file deletes every row it contributed and re-runs duplicate detection on what is left. Rows in other files that were only flagged because they matched the removed file stop being flagged. This cannot be undone — to bring the data back, upload the file again.

### Other actions
- **Export** on a row downloads that file's duplicates as a CSV.
- With files selected, **View duplicates** opens the grid filtered to those files.

---

## 5. Dashboard Page

The Dashboard summarises the whole shared database:

- **Top metric tiles**: files stored, total records, duplicates found, clean records (with clean percentage), and duplicate percentage.
- **Data Coverage**: the retention window and cutoff date, the oldest and newest Invoice Date stored, how many people have contributed files, and the most recent upload.
- **Records by Invoice Month**: clean vs. duplicate rows for each month of invoice data.
- **Contributions by User**: how many files, records and duplicates each uploader has contributed, and when they last uploaded.
- **Duplicates by File** table: a per-file breakdown of total records, duplicates, clean records, and duplicate percentage, with a small progress bar.
- **Duplicate Distribution** pie chart and **Records by File** bar chart for the top 10 files by duplicates.
- **Rule Triggers** bar chart: how many duplicates each of the 6 rules caught. Hover a bar to see the rule's full description.
- **Actions Distribution** pie chart: how many records are currently marked Positive, False Positive, or Below Threshold.
- **Active Detection Rules table**: a reference list of all 6 rules, their description, and how many times each has been triggered.

If no files have been added yet, the Dashboard shows a banner prompting you to upload files first.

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

## 6. Duplicate Records Page (the main grid)

This is where the actual review work happens. It shows every duplicate found across the shared database.

### Reading the grid
Each row is one duplicate record. Rows that belong to the same **Group ID** (the same suspected duplicate cluster) are grouped together with a visual divider between groups. A group can contain rows from different files and different teams.

Key columns include: S No, Group ID, Record ID, Action, Role, Comments, Threshold Status, Broken Rules, Broken Rules With Source, Business Unit, Unique Invoice ID/Ref, Invoice Number, Invoice Date, Invoice Amount, Vendor Number, Payment ID/Ref, Payment Date, Payment Amount, Source File, GIN_Num, **File ID**, **Uploaded By** and **Uploaded At**.

- **Record ID** is the stored row's permanent ID. The numbers in **Broken Rules** are the Record IDs of the matching rows (for example `Rule_1:1204,5531`), and **Broken Rules With Source** adds the file each one came from.
- **Group ID** numbers are recalculated whenever files are added or removed, so the same group may get a different number later. Record IDs never change.
- **File ID**, **Uploaded By** and **Uploaded At** tell you which upload a row came from. Filter on File ID to focus on one file.

Long text values (like Broken Rules or Source File) can be clicked to open a full text viewer with a Copy button.

### Editing a record
Three fields are editable directly in the grid:
- **Action**: choose Positive, False Positive, or Below Threshold from the dropdown
- **Role**: choose Maker, Checker, or leave blank. This is a workflow tag for the record itself, it has nothing to do with your own login permissions
- **Comments**: free text notes

As you edit, changed cells turn **yellow** so you can see at a glance what you have touched but not yet saved.

Saved edits stay with the row. When anyone adds or removes files, detection re-runs, and every row that is still a duplicate keeps its Action, Role and Comments. If a row stops being a duplicate (for example the file it matched was removed) it leaves the grid, and its edits go with it.

### Saving your changes
1. Click **Save changes (N)** in the toolbar (the number shows how many unsaved edits you have).
2. A review window opens listing every change you are about to make: the record, its group and invoice number, and a "from -> to" line for each field you changed.
3. Click **Confirm & Save** to commit them, or **Cancel** to go back and keep editing.

If someone else edited the same row while you were working on it, or the row stopped being a duplicate in the meantime, the save reports a conflict for that row and refreshes the grid with the latest data. Review the row and save again. Nothing is silently overwritten.

### Searching and filtering
- **Global search** (top left of the toolbar) searches across all text and numeric columns at once, including Uploaded By.
- **Per column filters**: click into the small filter box under any column header and type a value, then press Enter (or type a comma to add multiple values at once). Each value you add appears as a removable chip. Multiple chips on the same column are combined with OR (matches any of them); different columns are combined with AND.
- Text columns do a "contains" match by default. Type `=exact value` for an exact match instead.
- Numeric columns (like Invoice Amount, Group ID or File ID) accept operators: `>100`, `>=100`, `<50`, `<=50`, `!=2`, or a range like `10-50`. A plain number matches that exact value.
- When you arrive from the Upload or Files page, the File ID filter is already filled in for you.
- Click **Clear filters** to remove every filter and the global search in one click.

### Highlighting rows
Click the star icon on the left of any row to mark it for your own attention. This is stored in your browser only (not shared with other users) and survives page refreshes. Turn on **Show only highlighted** to filter the grid down to just your starred rows. **Clear highlights** removes all your stars at once.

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
- **Export all**: every duplicate record in the shared database
- **Export active**: only records currently marked Positive

To export only one file's duplicates, use the **Export** button on that file's row on the Files page. The export always downloads as a plain CSV you can open in Excel, and includes the File ID, Uploaded By and Uploaded At columns.

---

## 7. Audit Log Page

This page shows an append only history of every action taken in the app: logins, file uploads (added, skipped or failed), file removals, automatic retention cleanups, edits, exports, and more. Each entry shows the timestamp, the user who performed it, the action, and any extra details. Automatic actions are listed under the user `system`.

Use the filter box at the top to search the log by user, action, or details text — for example search a file name to see who uploaded or removed it.

This log cannot be edited or deleted from the app, it exists so that any change to the data can always be traced back to who made it and when.

---

## 8. Account Page

Click **Account** in the top right, from any page, to manage your own login.

- The top card shows your username and account role (read only).
- The **Change Password** card lets you set a new password yourself:
  1. Enter your **current password**.
  2. Enter a **new password** (at least 6 characters) and confirm it.
  3. Click **Update Password**.

If your current password is entered incorrectly, or the new password and confirmation do not match, you will see an error message and nothing is changed. On success you will see a confirmation message, your new password takes effect immediately, you do not need to log out and back in, though you will need to use the new password the next time you do log in.

There is no option to change your own username, email, or account role, that requires an administrator.

---

## 9. Signing Out

Click **Sign out** in the top right at any time to log out. You will need to log in again to continue working.

---

## Quick Tips

- There is nothing to "start" or "switch": just upload. Every file you add is automatically checked against all the history other teams have uploaded.
- Uploaded the wrong file? Remove it from the **Files** page; all of its rows go with it and duplicates are recalculated.
- Re-uploading exactly the same file is harmless, it is detected and skipped. A *corrected* version of a file is a different file: remove the old one first, then upload the new one, otherwise both copies will flag each other as duplicates.
- Data older than 16 months disappears automatically. Export anything you need to keep longer.
- The **Role** column in the grid (Maker/Checker) is unrelated to your own account role (user/admin). It is just a label you can put on a record as part of your review workflow.
- You can change your own password any time from the Account page, you do not need to ask an administrator unless you are locked out entirely and cannot log in at all.
- Unsaved edits are kept even if you change filters, search, or pages, they are only lost if you leave the app entirely without saving.
- If nothing shows up on Dashboard or Duplicate Records, it usually means no files have been uploaded yet, start from the Upload page.
