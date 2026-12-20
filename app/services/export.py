"""CSV and Excel (.xlsx) export service, including full database export."""
import csv
import io
from typing import Any, Dict, List, Tuple

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

from app.models import Account, Category, Contact, KhataEntry, Settlement, Transaction


def _report_to_table(report: Dict[str, Any]) -> Tuple[List[str], List[List[Any]]]:
    rt = report["report_type"]
    if rt in ("daily", "day_book", "weekly", "monthly", "custom", "category"):
        headers = ["Date", "Source", "Type", "Account", "Category/Person", "Particulars", "Ref", "Money In", "Money Out"]
        rows = [
            [i["date"], i["source"], i["type"], i["account"], i["category_or_person"], i["particulars"], i["ref_no"], i["money_in"], i["money_out"]]
            for i in report.get("items", [])
        ]
        s = report.get("summary", {})
        rows.append(["Totals", "", "", "", "", "", "", s.get("total_cash_in", 0), s.get("total_cash_out", 0)])
        return headers, rows

    if rt == "yearly":
        headers = ["Month", "Income", "Expense", "Savings"]
        rows = [[m["month"], m["income"], m["expense"], m["savings"]] for m in report.get("months", [])]
        s = report.get("summary", {})
        rows.append(["Totals", s.get("total_income", 0), s.get("total_expense", 0), s.get("savings", 0)])
        return headers, rows

    if rt == "account" and "rows" in report:
        headers = ["Date", "Particulars", "Ref No", "Debit (Out)", "Credit (In)", "Running Balance"]
        rows = [[r["date"], r["particulars"], r["ref_no"], r["debit"], r["credit"], r["running_label"]] for r in report["rows"]]
        rows.append(["Totals", "", "", report["total_debit"], report["total_credit"], report["closing_label"]])
        return headers, rows

    if rt == "account":
        headers = ["Name", "Type", "Account Number", "Opening Balance", "Current Balance"]
        rows = [[a["name"], a["type"], a["account_number"], a["opening_balance"], a["balance"]] for a in report.get("accounts", [])]
        rows.append(["Totals", "", "", "", report.get("summary", {}).get("total_balance", 0)])
        return headers, rows

    if rt == "person_khata":
        headers = ["Name", "Phone", "Opening", "Given", "Received", "Taken", "Paid", "Adj+", "Adj-", "Closing", "Dr/Cr"]
        rows = [
            [r["name"], r["phone"], r["opening"], r["given"], r["received"], r["taken"], r["paid"], r["adj_plus"], r["adj_minus"], r["closing"], r["closing_label"]]
            for r in report.get("rows", [])
        ]
        s = report.get("summary", {})
        rows.append(["Totals", "", s.get("opening", 0), s.get("given", 0), s.get("received", 0), s.get("taken", 0), s.get("paid", 0), s.get("adj_plus", 0), s.get("adj_minus", 0), s.get("closing", 0), ""])
        return headers, rows

    if rt in ("receivable", "payable"):
        headers = ["Name", "Phone", "WhatsApp", "Address", "Balance"]
        rows = [[r["name"], r["phone"], r["whatsapp_number"], r["address"], r["abs_balance"]] for r in report.get("rows", [])]
        rows.append(["Totals", "", "", "", report.get("summary", {}).get("total", 0)])
        return headers, rows

    if rt in ("payments_received", "payments_given"):
        headers = ["Date", "Party", "Type", "Account", "Ref No", "Description", "Amount"]
        rows = [[r["date"], r["contact_name"], r["entry_type"], r["account_name"], r["ref_no"], r["description"], r["amount"]] for r in report.get("rows", [])]
        rows.append(["Totals", "", "", "", "", "", report.get("summary", {}).get("total", 0)])
        return headers, rows

    if rt == "overdue":
        headers = ["Party", "Phone", "Entry Date", "Due Date", "Days Overdue", "Original", "Pending Amount", "Description"]
        rows = [[r["contact_name"], r["phone"], r["entry_date"], r["due_date"], r["days_overdue"], r["original_amount"], r["pending_amount"], r["description"]] for r in report.get("rows", [])]
        rows.append(["Totals", "", "", "", "", "", report.get("summary", {}).get("total_overdue", 0), ""])
        return headers, rows

    if rt == "trial_balance":
        headers = ["Group", "Account / Person", "Debit (Dr)", "Credit (Cr)", "Status"]
        rows = [[r["group"], r["name"], r["debit"], r["credit"], r["closing_label"]] for r in report.get("rows", [])]
        s = report.get("summary", {})
        rows.append(["Totals", "", s.get("total_debit", 0), s.get("total_credit", 0), s.get("net_position", 0)])
        return headers, rows

    return ["Data"], [[str(report)]]


def export_table_csv(headers: List[str], rows: List[List[Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")  # BOM so Excel opens Urdu/Unicode correctly


def export_table_excel(title: str, headers: List[str], rows: List[List[Any]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = title[:31] if title else "Report"

    ws.append([title])
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max(1, len(headers)))
    title_cell = ws.cell(row=1, column=1)
    title_cell.font = Font(bold=True, size=14, color="0F766E")
    title_cell.alignment = Alignment(horizontal="left")

    ws.append(headers)
    hdr_fill = PatternFill(start_color="0F766E", end_color="0F766E", fill_type="solid")
    hdr_font = Font(bold=True, color="FFFFFF")
    for col_idx in range(1, len(headers) + 1):
        c = ws.cell(row=2, column=col_idx)
        c.fill = hdr_fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="left")

    for r in rows:
        ws.append(r)

    if rows:
        last_row = ws.max_row
        if str(rows[-1][0]).lower().startswith("total"):
            for col_idx in range(1, len(headers) + 1):
                c = ws.cell(row=last_row, column=col_idx)
                c.font = Font(bold=True)
                c.fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")

    for col_idx in range(1, len(headers) + 1):
        max_len = 10
        col_letter = get_column_letter(col_idx)
        for row_idx in range(2, ws.max_row + 1):
            try:
                val = ws.cell(row=row_idx, column=col_idx).value
                max_len = max(max_len, min(50, len(str(val or "")) + 2))
            except Exception:
                pass
        ws.column_dimensions[col_letter].width = max_len

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def export_report_csv(report: Dict[str, Any]) -> bytes:
    h, r = _report_to_table(report)
    return export_table_csv(h, r)


def export_report_excel(report: Dict[str, Any]) -> bytes:
    h, r = _report_to_table(report)
    return export_table_excel(report.get("title", "Khata Report"), h, r)


def export_full_database_excel(db: Session) -> bytes:
    """Export all core tables into one multi-sheet human-readable Excel workbook."""
    wb = Workbook()
    hdr_fill = PatternFill(start_color="0F766E", end_color="0F766E", fill_type="solid")
    hdr_font = Font(bold=True, color="FFFFFF")

    def _add_sheet(ws, headers, rows):
        ws.append(headers)
        for i in range(1, len(headers) + 1):
            c = ws.cell(row=1, column=i)
            c.fill = hdr_fill
            c.font = hdr_font
        for row in rows:
            ws.append(row)

    # Sheet 1: Accounts
    ws1 = wb.active
    ws1.title = "Accounts"
    accounts = db.query(Account).order_by(Account.id.asc()).all()
    _add_sheet(
        ws1,
        ["ID", "Name", "Type", "Account No", "Opening Balance", "Opening Date", "Active"],
        [[a.id, a.name, a.type, a.account_number, a.opening_balance, str(a.opening_date), a.is_active] for a in accounts],
    )

    # Sheet 2: Contacts
    ws2 = wb.create_sheet("Contacts")
    contacts = db.query(Contact).order_by(Contact.id.asc()).all()
    _add_sheet(
        ws2,
        ["ID", "Name", "Phone", "WhatsApp", "Address", "CNIC", "Opening Balance", "Opening Type", "Notes", "Active"],
        [[c.id, c.name, c.phone, c.whatsapp_number, c.address, c.cnic, c.opening_balance, c.opening_type, c.notes, c.is_active] for c in contacts],
    )

    # Sheet 3: Transactions
    ws3 = wb.create_sheet("Transactions")
    txs = db.query(Transaction).filter(Transaction.is_deleted == False).order_by(Transaction.date.asc(), Transaction.id.asc()).all()  # noqa: E712
    _add_sheet(
        ws3,
        ["ID", "Date", "Type", "Amount", "Account", "To Account", "Category", "Description", "Tag", "Recurring"],
        [
            [
                t.id,
                str(t.date),
                t.type,
                t.amount,
                t.account.name if t.account else "",
                t.to_account.name if t.to_account else "",
                t.category.name if t.category else "",
                t.description,
                t.ledger_tag,
                t.recurring_frequency if t.is_recurring else "",
            ]
            for t in txs
        ],
    )

    # Sheet 4: Khata Entries
    ws4 = wb.create_sheet("Khata Entries")
    kes = db.query(KhataEntry).filter(KhataEntry.is_deleted == False).order_by(KhataEntry.date.asc(), KhataEntry.id.asc()).all()  # noqa: E712
    _add_sheet(
        ws4,
        ["ID", "Date", "Due Date", "Contact", "Type", "Amount", "Account", "Ref No", "Description"],
        [
            [
                k.id,
                str(k.date),
                str(k.due_date) if k.due_date else "",
                k.contact.name if k.contact else "",
                k.entry_type,
                k.amount,
                k.account.name if k.account else "",
                k.reference_no,
                k.description,
            ]
            for k in kes
        ],
    )

    # Sheet 5: Categories
    ws5 = wb.create_sheet("Categories")
    cats = db.query(Category).order_by(Category.type.asc(), Category.name.asc()).all()
    _add_sheet(
        ws5,
        ["ID", "Name", "Type", "Monthly Budget", "Active"],
        [[c.id, c.name, c.type, c.monthly_budget or 0, c.is_active] for c in cats],
    )

    # Sheet 6: Settlements
    ws6 = wb.create_sheet("Settlements")
    sets = db.query(Settlement).order_by(Settlement.id.asc()).all()
    _add_sheet(
        ws6,
        ["ID", "Original Entry ID", "Payment Entry ID", "Amount", "Date", "Note"],
        [[s.id, s.khata_entry_id, s.payment_entry_id, s.amount, str(s.date), s.note] for s in sets],
    )

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
