# Khata App — Personal Ledger & Udhaar Manager

A local, password-protected **Khata (ledger)** web application built with **Python + FastAPI + SQLite + Tailwind CSS + Alpine.js + Chart.js**. Runs on your Windows computer at `http://localhost:8000` and supports both English and Urdu text in names, descriptions, and PDF statements.

---

## Quick Start

1. **Double-click `start_khata.bat`.**
   - Checks Python 3.11+ is installed.
   - Creates a virtual environment (`.venv`) and installs dependencies automatically on first run.
   - Starts the server and opens `http://localhost:8000` in your browser.
2. **First-time setup:** Create your username and password (minimum 6 characters).
   - **Save your Recovery Key!** It is shown **only once** and is required if you ever forget your password.
3. To stop the app safely (and trigger an automatic backup), either press `Ctrl+C` in the server window or double-click **`stop_khata.bat`**.

---

## Database & Backup Storage (D: Drive Rule)

On first run, `config.json` is automatically created:

```json
{
  "data_dir": "D:\\KhataData",
  "backup_dir": "D:\\KhataData\\backups",
  "second_backup_dir": "",
  "port": 8000,
  "currency": "PKR",
  "date_format": "DD-MM-YYYY",
  "auto_logout_minutes": 15
}
```

**Rule (in order):**
1. If the app folder is on `D:\`, the database is saved to `D:\KhataData\khata.db`.
2. Else if `D:\` exists on your computer, it still uses `D:\KhataData\khata.db`.
3. Else it falls back to `<app folder>\data\khata.db` and shows a yellow warning banner: *"D: drive not found. Using local folder."*

All folders (`data_dir`, `backup_dir`, `receipts`) and logs (`khata.log`) are created automatically.

### Default Accounts Created at Setup
- **Cash**
- **Bank**
- **JazzCash**
- **Easypaisa**

### Default Categories
- **Expense:** Food, Rent, Utilities, Transport, Fuel, Mobile/Internet, Medical, Education, Shopping, Family, Entertainment, Salary Paid, Business Expense, Other.
- **Income:** Salary, Business, Sale, Gift, Refund, Other.

---

## Features Overview

- **Security:** bcrypt password hashing, `HttpOnly` + `SameSite=Lax` session cookies, CSRF protection, configurable inactivity auto-logout, brute-force lockout (5 wrong attempts → 5-minute lock), recovery key reset, password re-check for sensitive actions (restore backup, change data folder, delete all data), optional AES password-protected ZIP backups.
- **Daily Expenses, Income & Transfers:** Fast entry bar, receipt attachment upload, recurring flag, advanced filters, daily totals, soft-delete with full audit log.
- **People Khata (Udhaar / Lena-Dena):** All 6 entry types (`GIVEN`, `RECEIVED`, `TAKEN`, `PAID`, `ADJUSTMENT_PLUS`, `ADJUSTMENT_MINUS`), optional settlement linking to specific old entries, part payments, over-payments (auto-flipping Dr/Cr direction), overdue & due-soon tracking, and exact ledger format (`Date | Particulars | Ref No | Debit | Credit | Running Balance Dr/Cr`) with automatic opening balance carry-forward.
- **Accounts & Reconciliation:** Live dynamically calculated balances (never manually stored), full account ledgers, reconciliation wizard that creates an adjustment entry, and Account Statement PDFs.
- **Personal Accounts & Budgets:** Personal vs Other tagging, Net Worth calculation (`Accounts + To Get − To Give`), and monthly category budgets with progress bars and 80% / 100% warnings.
- **Reports & Exports:** Daily, Weekly, Monthly (with previous-month comparison), Yearly, Custom Range, Category-Wise, Account-Wise, Person-Wise Khata, Receivable, Payable, Payments Received, Payments Given, Overdue, Day Book / Cash Book, and Trial Balance — exportable to **PDF, Excel (`.xlsx`), CSV (UTF-8 BOM), and Print**.
- **WhatsApp Sharing:** Automatic Pakistani phone conversion (`03XX-XXXXXXX` → `923XXXXXXXXX`), pre-filled `wa.me` links, editable templates in Settings, PDF download + WhatsApp flow on desktop, and native **Web Share API** on phones.

---

## Backup & Restore Guide

### Creating a Backup
- Go to **Backup & Restore → Create Backup Now**.
- Every backup uses SQLite's online backup API (safe even with WAL mode enabled) and runs `PRAGMA integrity_check` **before and after** copying.
- Set a **Second Backup Folder** in **Settings** (e.g., USB drive, `E:\KhataBackups`, or a Google Drive / OneDrive synced folder) to automatically mirror every backup.
- Optional: Enable **Encrypt backups as password-protected ZIP** in Settings and provide a ZIP password.
- You can also click **Export Everything to Excel** for a human-readable copy of all tables.

### Restoring a Backup
1. Go to **Backup & Restore**.
2. Click **Restore** next to a backup in history (or upload a `.db` / `.zip` file).
3. Enter your login password to confirm.
4. The app **automatically creates a `pre_restore` safety backup** of your current data, validates the incoming backup's integrity, restores it, and redirects you to log in again.

---

## Accessing from Your Phone (Same Wi-Fi)

1. Go to **Settings** and enable **"Allow access from phone on same Wi-Fi"**.
2. Click **Save All Settings**, then restart `start_khata.bat`.
3. Open `http://<your-computer-ip>:8000` on your phone (find your IP with `ipconfig` in Command Prompt).
4. **Warning:** Only enable this on a trusted home/private Wi-Fi network.

---

## Sample / Demo Data

Go to **Settings → Sample / Demo Data → Load Demo Data** to load:
- 3 accounts with opening balances (`Cash`, `Bank`, `JazzCash`)
- 5 people (including Urdu names, receivables, and payables)
- 30 transactions spanning 2 months
- Examples of part payment, over-payment, adjustment discount, overdue due date, due today, and due soon.

Click **Remove Demo Data** at any time to cleanly delete only the demo records.

---

## Running Automated Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```

Tests verify all 6 Khata entry types, part/full/over-payments, account balances, ledger running balance & opening carry-forward, login lockout after 5 attempts, backup & restore with integrity check and pre-restore safety copy, D: drive fallback logic, WhatsApp phone conversion, and Urdu PDF generation.

---

## Design Decisions & Notes

- **PDF Engine:** Uses **ReportLab** with Windows Unicode TrueType fonts (`Tahoma` / `Arial`) plus `arabic-reshaper` and `python-bidi` so Urdu and mixed English/Urdu text render accurately without requiring external GTK/WeasyPrint system binaries on Windows.
- **Database Integrity:** Uses SQLite **WAL mode** and `PRAGMA foreign_keys = ON`. Balances are never stored manually — they are always computed live from records.
- **Soft Deletes:** Deleting a transaction or khata entry marks `is_deleted = True` and records the before/after values in `audit_log`. Deleting a contact, account, or category with history deactivates it instead of breaking references.
- **Encrypted Backups:** Uses `pyzipper` (AES-256 ZIP encryption) when enabled in Settings.
- **Moving the Data Folder:** Changing `data_dir` in Settings safely copies the database via SQLite backup API and **never deletes the old database file automatically**.
