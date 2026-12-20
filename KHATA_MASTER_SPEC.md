# KHATA APP — MASTER SPECIFICATION (FINAL)

> **Instruction for the AI agent (Antigravity):** Read this whole file first. Then build the complete application exactly as described, phase by phase. After each phase, run the app and test it. Do not skip any feature. If something is unclear, choose the simplest safe option and write it in `README.md`. At the end, give me a working `start_khata.bat`, sample data, and tests.

---

## 1. PROJECT SUMMARY

Build a **web-based Khata (ledger) application** that runs on my own Windows computer and opens in the browser at `http://localhost:8000`.

It must manage:
1. **My daily expenses and income** (personal accounts).
2. **Money given to people and money received from people** (udhaar / lena-dena), with their name, contact number and address.
3. **Adjustments and settlements** (part payments, full payments, write-offs, corrections).
4. **Payment accounts** (Cash, Bank, JazzCash, Easypaisa, etc.) with live balances.
5. **Proper ledger format** (Date, Particulars, Debit, Credit, Running Balance) for every person and every account.
6. **Date-wise reporting** (daily, weekly, monthly, yearly, custom range).
7. **PDF statements that I can share on WhatsApp.**
8. **Password protection.**
9. **Database stored on the D: drive** (location decided automatically from where the app runs, and editable).
10. **Backup, restore, and a second backup location.**

Currency default: **PKR (Rs.)**. Languages: **English UI** (with Urdu-friendly text support in names and notes).

---

## 2. TECH STACK (USE EXACTLY THIS)

| Part | Technology |
|---|---|
| Backend | Python 3.11+ with **FastAPI** |
| Database | **SQLite** (single file), using SQLAlchemy |
| Frontend | HTML + **Tailwind CSS** + **Alpine.js** (responsive, mobile friendly) |
| Charts | Chart.js |
| Auth | bcrypt password hashing + secure session cookie |
| PDF | ReportLab or WeasyPrint (must support Urdu/Unicode text) |
| Excel/CSV | openpyxl, csv |
| Scheduler | APScheduler (auto backups, reminders) |
| Launcher | `start_khata.bat` (installs requirements once, starts server, opens browser) |

Project structure:

```
khata/
├── app/
│   ├── main.py
│   ├── config.py
│   ├── database.py
│   ├── models.py
│   ├── schemas.py
│   ├── auth.py
│   ├── routers/ (auth, dashboard, transactions, accounts, contacts, khata, reports, backup, settings)
│   ├── services/ (balances, ledger, pdf, whatsapp, backup, export)
│   ├── templates/
│   └── static/
├── tests/
├── config.json
├── requirements.txt
├── start_khata.bat
├── stop_khata.bat
└── README.md
```

---

## 3. DATABASE LOCATION RULE (D: DRIVE)

The app must store the database on the **D: drive**, based on where the app is running from.

**config.json** (auto-created on first run):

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

**Logic (in order):**
1. If the app folder is on `D:\`, use `D:\KhataData\khata.db`.
2. Else, if `D:\` exists on this computer, still use `D:\KhataData\khata.db`.
3. Else, fall back to `<app folder>\data\khata.db` and show a visible warning banner: "D: drive not found. Using local folder."
4. Create all folders automatically if missing.
5. Settings page lets me change `data_dir`, `backup_dir`, `second_backup_dir`. When changed, the app asks: "Move existing database to the new location?" and copies it safely (never deletes the old one automatically).
6. On every startup, check that the database file is readable and writable. If not, show a clear error screen with instructions.

---

## 4. SECURITY (PASSWORD PROTECTED)

- **First run:** show "Create your password" screen (username + password + confirm). Minimum 6 characters.
- Passwords stored only as **bcrypt hash**. Never plain text.
- **Login page** is required before any page, API call, PDF, backup download, or export.
- **Session cookie:** HttpOnly, SameSite=Lax. Auto logout after inactivity (default 15 minutes, configurable).
- **Brute-force protection:** after 5 wrong attempts, lock login for 5 minutes.
- **Change password** page (requires old password).
- **Forgot password:** a local-only reset using a **recovery key** generated at first setup (shown once, user must save it).
- **Sensitive actions re-ask password:** restore backup, delete all data, change data folder.
- **Optional:** encrypted/password-protected backup ZIP.
- Server listens on `127.0.0.1` by default. Optional setting "Allow access from phone on same Wi-Fi" that switches to `0.0.0.0` with a warning.
- Add CSRF protection on forms and validate all inputs.

---

## 5. DATABASE TABLES

### users
id, username, password_hash, recovery_key_hash, failed_attempts, locked_until, created_at

### accounts (payment accounts)
id, name, type (`cash` / `bank` / `wallet` / `other`), account_number (optional), opening_balance, opening_date, is_active, created_at

Default accounts created at setup: **Cash, Bank, JazzCash, Easypaisa**.

### categories
id, name, type (`expense` / `income`), icon, is_active

Default expense categories: Food, Rent, Utilities, Transport, Fuel, Mobile/Internet, Medical, Education, Shopping, Family, Entertainment, Salary Paid, Business Expense, Other.
Default income categories: Salary, Business, Sale, Gift, Refund, Other.

### contacts (people)
id, name, phone, whatsapp_number, address, cnic (optional), notes, opening_balance, opening_type (`TO_GET` / `TO_GIVE`), is_active, created_at

### transactions (daily expense / income / transfer)
id, date, type (`expense` / `income` / `transfer`), amount, account_id, to_account_id (for transfers), category_id, description, ledger_tag (`personal` / `other`), attachment_path (optional receipt photo), created_at, updated_at

### khata_entries (every money movement with a person)
id, contact_id, date, due_date, entry_type, amount, account_id, reference_no, description, created_at, updated_at

**entry_type values (important):**
| entry_type | Meaning | Effect on person balance | Effect on my account |
|---|---|---|---|
| `GIVEN` | I gave money / goods on credit to the person | They owe me **more** | Account money **decreases** |
| `RECEIVED` | I received money back from the person (payment receiving) | They owe me **less** | Account money **increases** |
| `TAKEN` | I took money / borrowed from the person | I owe them **more** | Account money **increases** |
| `PAID` | I paid money back to the person (payment giving) | I owe them **less** | Account money **decreases** |
| `ADJUSTMENT_PLUS` | Manual correction increasing what they owe me | They owe me more | No account effect |
| `ADJUSTMENT_MINUS` | Manual correction / discount / write-off decreasing what they owe me | They owe me less | No account effect |

> Rule: Every entry that involves real money must select an **account** (Cash/Bank/JazzCash...). Pure adjustments (no money moved) have no account.

### settlements (link payments to a specific old entry, optional)
id, khata_entry_id (the original GIVEN/TAKEN), payment_entry_id (the RECEIVED/PAID entry), amount, date, note

### reminders
id, contact_id, khata_entry_id, remind_date, message, is_done

### backups_log
id, file_name, file_path, type (`auto` / `manual` / `pre_restore`), size_bytes, integrity_ok, created_at

### settings
key, value

### audit_log
id, action, table_name, record_id, old_value, new_value, timestamp (record every edit and delete for safety)

---

## 6. BALANCE AND LEDGER RULES (VERY IMPORTANT)

**Never store balances by hand. Always calculate from records.**

### Person balance
```
Net balance = opening_balance (signed)
            + GIVEN + ADJUSTMENT_PLUS
            − RECEIVED − ADJUSTMENT_MINUS
            − TAKEN + PAID
```
- Positive result = **"You will GET Rs. X"** (shown in green).
- Negative result = **"You will GIVE Rs. X"** (shown in red).
- Zero = **"Settled"**.

### Account balance
```
Balance = opening_balance
        + income
        − expense
        + transfers in − transfers out
        − GIVEN + RECEIVED + TAKEN − PAID
```

### Ledger format (use this in every statement)

Every person ledger and every account ledger must look like this:

| Date | Particulars / Description | Ref No | Debit (Gave / Out) | Credit (Received / In) | Running Balance |
|---|---|---|---|---|---|
| 01-01-2026 | Opening Balance | | | | 5,000 Dr |
| 05-01-2026 | Gave cash (Cash A/c) | 001 | 10,000 | | 15,000 Dr |
| 20-01-2026 | Received via JazzCash | 002 | | 6,000 | 9,000 Dr |

- Show **Dr** (they owe me) and **Cr** (I owe them) after the running balance.
- Totals row at the bottom: Total Debit, Total Credit, Closing Balance.
- Sorted by date, then by entry id.
- Must work for any date range (From – To) with **opening balance carried forward** automatically for the period before From date.

---

## 7. SCREENS AND MODULES

### A. Login / Setup
As in section 4.

### B. Dashboard
- Total balance across all accounts.
- Individual account balance cards.
- **Today's** expense and income; **this month's** expense and income.
- **Total You Will GET** and **Total You Will GIVE** (from all people).
- **Overdue list:** people whose due date has passed with amount pending.
- **Due today / due in next 7 days.**
- Recent 10 transactions and recent 10 khata entries.
- Chart: expense by category (pie), last 6 months income vs expense (bar).
- Quick buttons: **+ Expense, + Income, + I Gave, + I Received, + I Took, + I Paid.**

### C. Daily Expenses and Income
- Fast add form: date (default today), amount, category, account, note, tag (Personal / Other), optional receipt photo.
- List with filters: date range, category, account, tag, text search, amount range.
- Edit and delete with confirmation (soft delete + audit log).
- **Transfer** between accounts (Bank → Cash etc.).
- Daily total shown at the bottom of each date group.
- Repeat/recurring expense option (rent, internet bill, etc.).

### D. Khata: People Ledger
**People list page:** search by name or phone, shows each person's balance (GET / GIVE), filter: All / To Get / To Give / Settled / Overdue.

**Add / edit person:** name, phone number, WhatsApp number (default same as phone), address, CNIC (optional), notes, opening balance.

**Person page:**
- Header: name, phone (click to call), address, current balance in big text.
- Buttons: **I Gave | I Received | I Took | I Paid | Adjustment | Share Statement | Remind**.
- Full ledger table (section 6 format) with date filter.
- Each entry: date, due date, amount, account, description, reference no.
- Edit/delete entry with confirmation and audit log.

**Payment receiving (money coming in from a person):**
- Choose person, date, amount, **account it was received into**, note.
- Option: "Apply against specific entry" (link to an old GIVEN entry) or "Apply to overall balance".
- Handles part payments and over-payment (if they pay more than owed, balance flips to "You will give").

**Payment giving (money going out to a person):**
- Choose person, date, amount, **account it was paid from**, note.
- Reduces what I owe them (TAKEN balance).

**Adjustment:**
- Choose person, date, type (increase / decrease), amount, reason (discount, write-off, correction, goods returned).
- No account effect. Always recorded in the ledger with reason.

**Overdue reminders:**
- Due date per entry. Dashboard shows overdue and upcoming dues.
- Reminder generates a ready WhatsApp message (see section 8).

### E. Payment Accounts Management
- Add, edit, deactivate accounts (Cash, Bank, JazzCash, Easypaisa, etc.).
- Each account shows its current balance and a **full account ledger** (all income, expense, transfers, khata payments in/out) with date filter.
- **Reconcile:** enter actual balance → app shows the difference → option to create an adjustment entry.
- **Account statement PDF.**

### F. Personal Accounts
- Tag every transaction as **Personal** or **Other**.
- Separate summary for Personal: income, expense, savings.
- Monthly **budget per category**, with progress bar and warning when 80% and 100% used.
- Net worth view: total account balances + total to get − total to give.

### G. Reports (all with date range, all exportable)
1. **Daily report** (pick a date): all transactions + khata entries for that day, with totals.
2. **Weekly report.**
3. **Monthly report:** income, expense, savings, category breakdown, comparison with last month.
4. **Yearly report:** month-wise table and chart.
5. **Custom date range report** (From – To).
6. **Category-wise** expense/income report.
7. **Account-wise** report (ledger of each account).
8. **Person-wise khata report:** all people with opening, given, received, taken, paid, adjustments, closing.
9. **Receivable report (Who owes me)** and **Payable report (Whom I owe)**.
10. **Payments Received report** (all RECEIVED entries by date, person, account).
11. **Payments Given report** (all PAID and GIVEN entries by date, person, account).
12. **Overdue report** with days overdue.
13. **Day Book / Cash Book:** every movement of the day in one list.
14. **Trial balance style summary:** total debit, total credit, closing.

Export formats for every report: **PDF, Excel (.xlsx), CSV, and Print.**

### H. Backup and Restore
- **Manual backup** button → creates `khata_backup_YYYY-MM-DD_HH-MM.db` in backup folder.
- **Auto backup:** daily at a chosen time and also on app close; keep last 30 (configurable).
- **Second backup location:** copy every backup also to a second folder (USB, another drive, or a Google Drive / OneDrive synced folder).
- **Run integrity check** (`PRAGMA integrity_check`) before and after every backup. Show result.
- **Backup history** list: date, type, size, integrity status, buttons: Download, Restore, Delete.
- **Restore:** upload or choose a backup → asks password → **automatically creates a safety backup of current data first** → restores → restarts session.
- **Export everything to Excel** as an extra human-readable safety copy.
- Optional: password-protected ZIP backups.
- Warning banner if no backup was taken in the last 7 days.

### I. Settings
Data folder, backup folder, second backup folder, currency, date format, auto logout time, backup schedule, WhatsApp message templates, business/personal name and phone (printed on PDFs), change password, allow phone access on Wi-Fi.

---

## 8. PDF SHARING AND WHATSAPP

### PDF statements
Generate clean, printable PDFs for:
- Person ledger statement (with date range)
- Account statement
- Daily / monthly / yearly reports
- Receivable and payable lists
- Payment receipt (for each received/paid entry, with receipt number)

PDF layout: header with my name/phone, report title, date range, table in ledger format, totals, closing balance (**"Rs. X receivable"** or **"Rs. X payable"**), footer with generated date and page numbers. Must render Urdu/Unicode names correctly.

### WhatsApp sharing
A local web app cannot silently send WhatsApp messages, so implement these methods:

1. **WhatsApp link button (main method):** opens `https://wa.me/<number>?text=<message>` with a pre-filled message.
   - Convert Pakistani numbers automatically: `03XX-XXXXXXX` → `923XXXXXXXXX`.
2. **PDF flow:** click **"Share on WhatsApp"** → app generates the PDF → downloads it → opens WhatsApp chat of that person with the message prefilled → I just attach the PDF. Show a small tip: "Attach the downloaded PDF".
3. **Mobile share (Web Share API):** if opened on phone, use the native share sheet to send the PDF file directly to WhatsApp.
4. **Copy message** button for any text.
5. **Optional (future):** WhatsApp Cloud API integration, disabled by default.

**Message templates (editable in Settings):**

*Balance reminder:*
```
Assalam o Alaikum {name},
Your pending balance with me as of {date} is Rs. {amount}.
{due_text}
Please arrange the payment. Statement is attached.
Thank you.
```

*Payment received confirmation:*
```
Dear {name}, I received Rs. {amount} on {date} via {account}. Your remaining balance is Rs. {balance}. Thank you.
```

*Payment given confirmation:*
```
Dear {name}, I paid you Rs. {amount} on {date} via {account}. Remaining balance: Rs. {balance}.
```

---

## 9. USER INTERFACE REQUIREMENTS

- Clean, modern, mobile-friendly layout with sidebar (desktop) and bottom bar (mobile).
- Big, easy **"Add"** buttons; entry in 3 taps or less.
- Green for money to get / income, red for money to give / expense.
- Dark mode toggle.
- Number format with thousands separators (Rs. 1,25,000 style option).
- Dates shown as DD-MM-YYYY; date picker everywhere.
- Confirmation dialog before every delete.
- Success and error toast messages.
- Keyboard-friendly (Enter to save).
- Loading states and empty states with helpful text.

---

## 10. VALIDATION AND SAFETY

- Amount must be greater than 0. Date cannot be empty. Person and account required where applicable.
- Warn (not block) if an account balance would go negative.
- Phone number validation (digits, +, -, spaces).
- Duplicate person warning (same name or phone).
- Soft delete for people, accounts, categories that have history (deactivate instead of delete).
- Every create/edit/delete written to `audit_log`.
- Use database transactions so a failed save never leaves half data.
- Enable SQLite WAL mode and foreign keys.

---

## 11. BUILD PHASES (FOLLOW IN ORDER)

1. **Setup:** project structure, config.json, D: drive logic, SQLite, login, first-run password, recovery key.
2. **Accounts and categories:** CRUD, default data, balance service.
3. **Transactions:** expenses, income, transfers, filters, edit/delete.
4. **Khata:** contacts, all six entry types, settlements, person ledger, balances.
5. **Ledger service and reports:** ledger format, opening balance carry-forward, all reports in section 7G.
6. **PDF and WhatsApp:** statements, receipts, wa.me links, templates, Web Share API.
7. **Dashboard and charts:** all dashboard widgets, overdue and reminders.
8. **Backup and restore:** manual, auto, second location, integrity check, restore with safety copy, Excel export.
9. **Polish:** responsive UI, dark mode, validation, audit log, settings page.
10. **Launcher and docs:** `start_khata.bat`, `stop_khata.bat`, `README.md`.
11. **Testing:** automated tests and sample data (below).

---

## 12. START_KHATA.BAT REQUIREMENTS

- Check Python is installed; if not, show a clear message with download link.
- Create a virtual environment on first run and install `requirements.txt`.
- Start the FastAPI server on the configured port.
- Open `http://localhost:8000` in the default browser automatically.
- Keep a log file `khata.log` in the data folder.
- Run an auto backup when the app is closed (via `stop_khata.bat` or shutdown hook).

---

## 13. TESTING AND SAMPLE DATA

**Sample data (load with a "Load demo data" button in Settings, and make it removable):**
- 3 accounts with opening balances.
- 5 people (some owing me, some I owe).
- 30 expense/income entries across 2 months.
- Examples of part payments, over-payment, adjustment, and overdue entries.

**Automated tests must verify:**
1. Person balance after each of the six entry types.
2. Part payment then full payment → balance becomes zero.
3. Over-payment flips balance direction correctly.
4. Account balance after income, expense, transfer, GIVEN, RECEIVED, TAKEN, PAID.
5. Ledger running balance and opening balance carry-forward for date ranges.
6. Login lock after 5 failed attempts.
7. Backup creates a valid file and integrity check passes.
8. Restore returns exactly the same data and creates a safety copy first.
9. D: drive fallback logic.
10. Phone number conversion to WhatsApp format.
11. PDF generation does not fail with Urdu names.

---

## 14. ACCEPTANCE CHECKLIST (APP IS DONE ONLY WHEN ALL ARE TRUE)

- [ ] Double-click `start_khata.bat` opens the app in the browser.
- [ ] Password is required; wrong passwords lock after 5 attempts.
- [ ] Database file is created in `D:\KhataData\khata.db` (or fallback with warning).
- [ ] I can add expenses, income and transfers, and balances update correctly.
- [ ] I can add a person with name and phone number.
- [ ] I can record: I gave, I received, I took, I paid, and adjustments.
- [ ] Person ledger shows Date, Particulars, Debit, Credit, Running Balance with Dr/Cr.
- [ ] Payments received and payments given have their own reports.
- [ ] Reports work for daily, weekly, monthly, yearly and custom date ranges.
- [ ] I can download a PDF statement and share it on WhatsApp with a pre-filled message to the person's number.
- [ ] Dashboard shows totals, you will get, you will give, overdue and due dates.
- [ ] Manual backup, auto backup, second location backup, and restore all work.
- [ ] Excel, CSV and PDF exports work.
- [ ] All tests pass and `README.md` explains setup, backup and restore in simple steps.

---

## 15. FINAL NOTE TO THE AI AGENT

Build the real, working application, not a mockup. Run it, test every module, fix errors, and give me a short summary at the end listing: how to start the app, where the database and backups are stored, the default accounts created, and anything I should configure first (password, D: drive path, WhatsApp templates).
