"""Universal Account Statement Importer (PDF, Excel .xlsx, CSV).

Auto-detects Account Name, Opening Balance, Categories, Debit (expense), and Credit (income).
"""
import csv
import io
import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import load_workbook
from pypdf import PdfReader
from sqlalchemy.orm import Session

from app.auth import write_audit_log
from app.models import Account, Category, Transaction
from app.services.formatting import round_money


def _parse_money(val: Any) -> float:
    if val is None:
        return 0.0
    s = str(val).strip()
    if not s or s == "-":
        return 0.0
    s = re.sub(r"(?i)rs\.?|pkr|,", "", s).strip()
    try:
        return round_money(float(s))
    except ValueError:
        return 0.0


def _parse_date(val: Any) -> Optional[date]:
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val or "").strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%m/%d/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None


def _get_or_create_account(db: Session, name: str, opening_balance: float = 0.0) -> Tuple[Account, bool]:
    clean = (name or "Imported Account").strip()
    acc = db.query(Account).filter(Account.name.ilike(clean)).first()
    if acc:
        return acc, False
    acc_type = "cash" if "cash" in clean.lower() else ("bank" if "bank" in clean.lower() else "other")
    acc = Account(
        name=clean,
        type=acc_type,
        opening_balance=round_money(opening_balance),
        opening_date=date.today(),
        is_active=True,
    )
    db.add(acc)
    db.flush()
    return acc, True


def _get_or_create_category(db: Session, name: str, ctype: str) -> Optional[Category]:
    clean = (name or "Other").strip()
    if not clean:
        clean = "Other"
    cat = db.query(Category).filter(Category.name.ilike(clean), Category.type == ctype).first()
    if cat:
        return cat
    cat = Category(name=clean, type=ctype, icon="tag", is_active=True)
    db.add(cat)
    db.flush()
    return cat


def _parse_kharcha_or_pdf_text(text: str) -> Tuple[str, float, List[Dict[str, Any]]]:
    account_name = "Imported Account"
    opening_bal = 0.0
    rows: List[Dict[str, Any]] = []

    m_acc = re.search(r"Account:\s*([^\n\r]+?)(?:\s+Period:|\s*$)", text, re.IGNORECASE | re.MULTILINE)
    if m_acc:
        account_name = m_acc.group(1).strip()

    m_op = re.search(r"Opening Balance:\s*(?:Rs\.?\s*)?(-?[\d,]+(?:\.\d+)?)", text, re.IGNORECASE)
    if m_op:
        opening_bal = _parse_money(m_op.group(1))

    # Match lines starting with a date: YYYY-MM-DD or DD-MM-YYYY
    line_re = re.compile(r"^(\d{4}-\d{2}-\d{2}|\d{2}[-/]\d{2}[-/]\d{4})\s+(.+)$")
    money_token_re = re.compile(r"Rs\.?\s*-?[\d,]+(?:\.\d+)?")

    for raw_line in text.splitlines():
        line = raw_line.strip()
        m = line_re.match(line)
        if not m:
            continue
        dt = _parse_date(m.group(1))
        if not dt:
            continue
        rest = m.group(2).strip()

        # Find all Rs. X amounts at the end of the line (Debit/Credit + Balance)
        amounts = list(money_token_re.finditer(rest))
        if len(amounts) < 2:
            continue
        tx_amt = _parse_money(amounts[-2].group(0))
        if tx_amt <= 0:
            continue

        left_part = rest[: amounts[-2].start()].strip()
        tokens = left_part.split()
        voucher = ""
        if tokens and re.match(r"^(INC|EXP|TX|TR|KH)-", tokens[0], re.IGNORECASE):
            voucher = tokens[0]
            left_part = " ".join(tokens[1:]).strip()

        is_income = voucher.upper().startswith("INC-")
        # Heuristic: if voucher is not INC-/EXP-, check balance delta if needed
        ttype = "income" if is_income else "expense"

        rows.append(
            {
                "date": dt,
                "voucher": voucher,
                "description": left_part if not voucher else f"{voucher} {left_part}".strip(),
                "category": left_part.split()[-1] if left_part else "Other",
                "type": ttype,
                "amount": tx_amt,
            }
        )

    return account_name, opening_bal, rows


def _parse_tabular_rows(raw_rows: List[List[Any]]) -> Tuple[str, float, List[Dict[str, Any]]]:
    account_name = "Imported Account"
    opening_bal = 0.0
    header_idx = -1
    col_map: Dict[str, int] = {}

    for idx, r in enumerate(raw_rows[:15]):
        joined = " ".join(str(c or "") for c in r)
        m_acc = re.search(r"Account:\s*([^\n\r|]+)", joined, re.IGNORECASE)
        if m_acc:
            account_name = m_acc.group(1).strip()
        m_op = re.search(r"Opening Balance:\s*(?:Rs\.?\s*)?(-?[\d,]+(?:\.\d+)?)", joined, re.IGNORECASE)
        if m_op:
            opening_bal = _parse_money(m_op.group(1))

        lower_cells = [str(c or "").strip().lower() for c in r]
        if "date" in lower_cells and ("debit" in lower_cells or "credit" in lower_cells or "amount" in lower_cells):
            header_idx = idx
            for ci, cname in enumerate(lower_cells):
                if cname in ("date", "voucher", "description", "particulars", "category", "debit", "credit", "amount", "type"):
                    col_map[cname] = ci
            break

    if header_idx == -1:
        return account_name, opening_bal, []

    rows: List[Dict[str, Any]] = []
    for r in raw_rows[header_idx + 1 :]:
        if not r or not any(r):
            continue
        dt = _parse_date(r[col_map["date"]] if "date" in col_map and col_map["date"] < len(r) else None)
        if not dt:
            continue
        desc_idx = col_map.get("description", col_map.get("particulars"))
        desc = str(r[desc_idx] or "").strip() if desc_idx is not None and desc_idx < len(r) else ""
        voucher = str(r[col_map["voucher"]] or "").strip() if "voucher" in col_map and col_map["voucher"] < len(r) else ""
        cat = str(r[col_map["category"]] or "").strip() if "category" in col_map and col_map["category"] < len(r) else "Other"

        debit = _parse_money(r[col_map["debit"]]) if "debit" in col_map and col_map["debit"] < len(r) else 0.0
        credit = _parse_money(r[col_map["credit"]]) if "credit" in col_map and col_map["credit"] < len(r) else 0.0
        amt = _parse_money(r[col_map["amount"]]) if "amount" in col_map and col_map["amount"] < len(r) else 0.0

        if credit > 0:
            ttype, final_amt = "income", credit
        elif debit > 0:
            ttype, final_amt = "expense", debit
        elif amt > 0:
            raw_type = str(r[col_map["type"]] or "").lower() if "type" in col_map and col_map["type"] < len(r) else "expense"
            ttype = "income" if "inc" in raw_type or "cr" in raw_type else "expense"
            final_amt = amt
        else:
            continue

        full_desc = f"{voucher} {desc}".strip() if voucher else desc
        rows.append(
            {
                "date": dt,
                "voucher": voucher,
                "description": full_desc,
                "category": cat or "Other",
                "type": ttype,
                "amount": final_amt,
            }
        )
    return account_name, opening_bal, rows


def import_statement_file(
    db: Session,
    filename: str,
    file_bytes: bytes,
    account_name_override: str = "",
) -> Dict[str, Any]:
    ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    if ext == ".pdf":
        reader = PdfReader(io.BytesIO(file_bytes))
        full_text = "\n".join(page.extract_text() or "" for page in reader.pages)
        acc_name, op_bal, rows = _parse_kharcha_or_pdf_text(full_text)
    elif ext in (".xlsx", ".xlsm"):
        wb = load_workbook(io.BytesIO(file_bytes), data_only=True)
        ws = wb.active
        raw_rows = [[cell.value for cell in row] for row in ws.iter_rows()]
        acc_name, op_bal, rows = _parse_tabular_rows(raw_rows)
    elif ext == ".csv":
        text = file_bytes.decode("utf-8-sig", errors="replace")
        raw_rows = list(csv.reader(io.StringIO(text)))
        acc_name, op_bal, rows = _parse_tabular_rows(raw_rows)
    else:
        raise ValueError("Unsupported file type. Please upload .pdf, .xlsx, or .csv.")

    if account_name_override.strip():
        acc_name = account_name_override.strip()

    if not rows:
        raise ValueError("No valid Debit/Credit rows found in this file.")

    account, created_acc = _get_or_create_account(db, acc_name, op_bal)
    imported_count = 0
    for item in rows:
        cat = _get_or_create_category(db, item["category"], item["type"])
        tx = Transaction(
            date=item["date"],
            type=item["type"],
            amount=item["amount"],
            account_id=account.id,
            category_id=cat.id if cat else None,
            description=item["description"],
            ledger_tag="personal",
        )
        db.add(tx)
        imported_count += 1

    db.flush()
    write_audit_log(
        db,
        "IMPORT",
        "transactions",
        account.id,
        new_value={"file": filename, "account": account.name, "imported": imported_count},
    )
    db.commit()
    return {
        "ok": True,
        "account_name": account.name,
        "account_created": created_acc,
        "imported_count": imported_count,
        "message": f"Imported {imported_count} entries into '{account.name}'!",
    }
