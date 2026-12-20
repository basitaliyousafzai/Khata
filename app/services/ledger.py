"""Ledger and reporting service.

Produces standard ledger format:
Date | Particulars / Description | Ref No | Debit | Credit | Running Balance (Dr/Cr)
with automatic opening balance carry-forward for any From–To date range.
"""
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models import Account, Category, Contact, KhataEntry, Transaction
from app.services.balances import (
    compute_entry_effect_on_account,
    compute_entry_effect_on_person,
    get_account_balance,
    get_all_account_balances,
    get_all_people_balances,
    get_overdue_summary,
    get_person_balance,
)
from app.services.formatting import balance_dr_cr, round_money


def _person_entry_label(entry_type: str, account_name: str, description: str) -> str:
    acc_part = f" ({account_name})" if account_name else ""
    defaults = {
        "GIVEN": f"Gave money/goods{acc_part}",
        "RECEIVED": f"Received payment{acc_part}",
        "TAKEN": f"Took / borrowed{acc_part}",
        "PAID": f"Paid back{acc_part}",
        "ADJUSTMENT_PLUS": "Adjustment (+ Debit)",
        "ADJUSTMENT_MINUS": "Adjustment / Write-off (- Credit)",
    }
    base = defaults.get(entry_type, entry_type)
    if description:
        return f"{description}{acc_part if acc_part and account_name not in description else ''}"
    return base


def get_person_ledger(
    db: Session,
    contact_id: int,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    style: str = "south_asian",
) -> Dict[str, Any]:
    contact = db.query(Contact).filter(Contact.id == contact_id).first()
    if not contact:
        raise ValueError(f"Contact {contact_id} not found")

    if date_from is not None:
        prior = get_person_balance(db, contact_id, before_date=date_from)
        opening_bal = prior["net_balance"]
    else:
        opening_bal = float(contact.opening_balance or 0.0)
        if contact.opening_type != "TO_GET":
            opening_bal = -opening_bal
        opening_bal = round_money(opening_bal)

    q = db.query(KhataEntry).filter(
        KhataEntry.contact_id == contact_id,
        KhataEntry.is_deleted == False,  # noqa: E712
    )
    if date_from is not None:
        q = q.filter(KhataEntry.date >= date_from)
    if date_to is not None:
        q = q.filter(KhataEntry.date <= date_to)

    entries = q.order_by(KhataEntry.date.asc(), KhataEntry.id.asc()).all()

    running = opening_bal
    total_debit = 0.0
    total_credit = 0.0
    rows: List[Dict[str, Any]] = []

    rows.append(
        {
            "id": None,
            "is_opening": True,
            "date": date_from.isoformat() if date_from else "",
            "due_date": "",
            "entry_type": "OPENING",
            "particulars": "Opening Balance" + (" (b/f)" if date_from else ""),
            "ref_no": "",
            "account_name": "",
            "debit": 0.0,
            "credit": 0.0,
            "running_balance": round_money(running),
            "running_label": balance_dr_cr(running, style=style),
        }
    )

    for e in entries:
        eff = compute_entry_effect_on_person(e.entry_type, e.amount)
        debit = round_money(eff) if eff > 0 else 0.0
        credit = round_money(abs(eff)) if eff < 0 else 0.0
        total_debit = round_money(total_debit + debit)
        total_credit = round_money(total_credit + credit)
        running = round_money(running + eff)
        acc_name = e.account.name if e.account else ""
        rows.append(
            {
                "id": e.id,
                "is_opening": False,
                "date": e.date.isoformat(),
                "due_date": e.due_date.isoformat() if e.due_date else "",
                "entry_type": e.entry_type,
                "amount": round_money(e.amount),
                "account_id": e.account_id,
                "account_name": acc_name,
                "particulars": _person_entry_label(e.entry_type, acc_name, e.description or ""),
                "description": e.description or "",
                "ref_no": e.reference_no or "",
                "debit": debit,
                "credit": credit,
                "running_balance": running,
                "running_label": balance_dr_cr(running, style=style),
            }
        )

    return {
        "contact": {
            "id": contact.id,
            "name": contact.name,
            "phone": contact.phone or "",
            "whatsapp_number": contact.whatsapp_number or contact.phone or "",
            "address": contact.address or "",
            "cnic": contact.cnic or "",
            "notes": contact.notes or "",
            "opening_balance": round_money(contact.opening_balance),
            "opening_type": contact.opening_type,
            "is_active": contact.is_active,
        },
        "date_from": date_from.isoformat() if date_from else "",
        "date_to": date_to.isoformat() if date_to else "",
        "opening_balance": opening_bal,
        "opening_label": balance_dr_cr(opening_bal, style=style),
        "total_debit": total_debit,
        "total_credit": total_credit,
        "closing_balance": running,
        "closing_label": balance_dr_cr(running, style=style),
        "closing_status": (
            "SETTLED" if abs(running) < 0.005 else ("TO_GET" if running > 0 else "TO_GIVE")
        ),
        "rows": rows,
    }


def get_account_ledger(
    db: Session,
    account_id: int,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    style: str = "south_asian",
) -> Dict[str, Any]:
    account = db.query(Account).filter(Account.id == account_id).first()
    if not account:
        raise ValueError(f"Account {account_id} not found")

    if date_from is not None:
        opening_bal = get_account_balance(db, account_id, before_date=date_from)
    else:
        opening_bal = round_money(account.opening_balance)

    events: List[Dict[str, Any]] = []

    # Transactions as source account
    tx_q = db.query(Transaction).filter(
        Transaction.is_deleted == False,  # noqa: E712
        Transaction.account_id == account_id,
    )
    if date_from is not None:
        tx_q = tx_q.filter(Transaction.date >= date_from)
    if date_to is not None:
        tx_q = tx_q.filter(Transaction.date <= date_to)

    for tx in tx_q.all():
        cat_name = tx.category.name if tx.category else ""
        if tx.type == "income":
            events.append(
                {
                    "date": tx.date,
                    "sort_id": tx.id,
                    "source": "transaction",
                    "record_id": tx.id,
                    "particulars": f"Income: {cat_name}" + (f" - {tx.description}" if tx.description else ""),
                    "ref_no": f"TX-{tx.id}",
                    "debit": 0.0,
                    "credit": round_money(tx.amount),
                    "effect": round_money(tx.amount),
                }
            )
        elif tx.type == "expense":
            events.append(
                {
                    "date": tx.date,
                    "sort_id": tx.id,
                    "source": "transaction",
                    "record_id": tx.id,
                    "particulars": f"Expense: {cat_name}" + (f" - {tx.description}" if tx.description else ""),
                    "ref_no": f"TX-{tx.id}",
                    "debit": round_money(tx.amount),
                    "credit": 0.0,
                    "effect": -round_money(tx.amount),
                }
            )
        elif tx.type == "transfer":
            to_name = tx.to_account.name if tx.to_account else "Account"
            events.append(
                {
                    "date": tx.date,
                    "sort_id": tx.id,
                    "source": "transaction",
                    "record_id": tx.id,
                    "particulars": f"Transfer to {to_name}" + (f" - {tx.description}" if tx.description else ""),
                    "ref_no": f"TR-{tx.id}",
                    "debit": round_money(tx.amount),
                    "credit": 0.0,
                    "effect": -round_money(tx.amount),
                }
            )

    # Transfers in
    tx_in_q = db.query(Transaction).filter(
        Transaction.is_deleted == False,  # noqa: E712
        Transaction.type == "transfer",
        Transaction.to_account_id == account_id,
    )
    if date_from is not None:
        tx_in_q = tx_in_q.filter(Transaction.date >= date_from)
    if date_to is not None:
        tx_in_q = tx_in_q.filter(Transaction.date <= date_to)

    for tx in tx_in_q.all():
        from_name = tx.account.name if tx.account else "Account"
        events.append(
            {
                "date": tx.date,
                "sort_id": tx.id,
                "source": "transaction",
                "record_id": tx.id,
                "particulars": f"Transfer from {from_name}" + (f" - {tx.description}" if tx.description else ""),
                "ref_no": f"TR-{tx.id}",
                "debit": 0.0,
                "credit": round_money(tx.amount),
                "effect": round_money(tx.amount),
            }
        )

    # Khata entries impacting this account
    ke_q = db.query(KhataEntry).filter(
        KhataEntry.is_deleted == False,  # noqa: E712
        KhataEntry.account_id == account_id,
    )
    if date_from is not None:
        ke_q = ke_q.filter(KhataEntry.date >= date_from)
    if date_to is not None:
        ke_q = ke_q.filter(KhataEntry.date <= date_to)

    for ke in ke_q.all():
        eff = compute_entry_effect_on_account(ke.entry_type, ke.amount)
        if eff == 0.0:
            continue
        cname = ke.contact.name if ke.contact else "Contact"
        label_map = {
            "GIVEN": f"Khata Given to {cname}",
            "RECEIVED": f"Khata Received from {cname}",
            "TAKEN": f"Khata Taken from {cname}",
            "PAID": f"Khata Paid to {cname}",
        }
        part = label_map.get(ke.entry_type, ke.entry_type)
        if ke.description:
            part += f" - {ke.description}"
        events.append(
            {
                "date": ke.date,
                "sort_id": 1_000_000 + ke.id,
                "source": "khata",
                "record_id": ke.id,
                "particulars": part,
                "ref_no": ke.reference_no or f"KH-{ke.id}",
                "debit": round_money(abs(eff)) if eff < 0 else 0.0,
                "credit": round_money(eff) if eff > 0 else 0.0,
                "effect": round_money(eff),
            }
        )

    events.sort(key=lambda x: (x["date"], x["sort_id"]))

    running = opening_bal
    total_debit = 0.0
    total_credit = 0.0
    rows = [
        {
            "is_opening": True,
            "date": date_from.isoformat() if date_from else "",
            "particulars": "Opening Balance" + (" (b/f)" if date_from else ""),
            "ref_no": "",
            "debit": 0.0,
            "credit": 0.0,
            "running_balance": round_money(running),
            "running_label": balance_dr_cr(running, style=style),
        }
    ]
    for ev in events:
        total_debit = round_money(total_debit + ev["debit"])
        total_credit = round_money(total_credit + ev["credit"])
        running = round_money(running + ev["effect"])
        rows.append(
            {
                "is_opening": False,
                "date": ev["date"].isoformat(),
                "source": ev["source"],
                "record_id": ev["record_id"],
                "particulars": ev["particulars"],
                "ref_no": ev["ref_no"],
                "debit": ev["debit"],
                "credit": ev["credit"],
                "running_balance": running,
                "running_label": balance_dr_cr(running, style=style),
            }
        )

    return {
        "account": {
            "id": account.id,
            "name": account.name,
            "type": account.type,
            "account_number": account.account_number or "",
            "opening_balance": round_money(account.opening_balance),
            "is_active": account.is_active,
        },
        "date_from": date_from.isoformat() if date_from else "",
        "date_to": date_to.isoformat() if date_to else "",
        "opening_balance": opening_bal,
        "total_debit": total_debit,
        "total_credit": total_credit,
        "closing_balance": running,
        "closing_label": balance_dr_cr(running, style=style),
        "rows": rows,
    }


def _collect_period_movements(db: Session, date_from: date, date_to: date) -> Dict[str, Any]:
    txs = (
        db.query(Transaction)
        .filter(
            Transaction.is_deleted == False,  # noqa: E712
            Transaction.date >= date_from,
            Transaction.date <= date_to,
        )
        .order_by(Transaction.date.asc(), Transaction.id.asc())
        .all()
    )
    kes = (
        db.query(KhataEntry)
        .filter(
            KhataEntry.is_deleted == False,  # noqa: E712
            KhataEntry.date >= date_from,
            KhataEntry.date <= date_to,
        )
        .order_by(KhataEntry.date.asc(), KhataEntry.id.asc())
        .all()
    )

    total_income = round_money(sum(t.amount for t in txs if t.type == "income"))
    total_expense = round_money(sum(t.amount for t in txs if t.type == "expense"))
    total_transfers = round_money(sum(t.amount for t in txs if t.type == "transfer"))

    khata_given = round_money(sum(k.amount for k in kes if k.entry_type == "GIVEN"))
    khata_received = round_money(sum(k.amount for k in kes if k.entry_type == "RECEIVED"))
    khata_taken = round_money(sum(k.amount for k in kes if k.entry_type == "TAKEN"))
    khata_paid = round_money(sum(k.amount for k in kes if k.entry_type == "PAID"))
    khata_adj_plus = round_money(sum(k.amount for k in kes if k.entry_type == "ADJUSTMENT_PLUS"))
    khata_adj_minus = round_money(sum(k.amount for k in kes if k.entry_type == "ADJUSTMENT_MINUS"))

    cat_expense: Dict[str, float] = {}
    cat_income: Dict[str, float] = {}
    for t in txs:
        cname = t.category.name if t.category else "Uncategorized"
        if t.type == "expense":
            cat_expense[cname] = round_money(cat_expense.get(cname, 0.0) + t.amount)
        elif t.type == "income":
            cat_income[cname] = round_money(cat_income.get(cname, 0.0) + t.amount)

    combined = []
    for t in txs:
        cname = t.category.name if t.category else ""
        aname = t.account.name if t.account else ""
        to_name = t.to_account.name if t.to_account else ""
        if t.type == "transfer":
            part = f"Transfer: {aname} → {to_name}"
        else:
            part = f"{t.type.title()}: {cname}"
        if t.description:
            part += f" - {t.description}"
        combined.append(
            {
                "date": t.date.isoformat(),
                "source": "transaction",
                "type": t.type,
                "account": aname,
                "category_or_person": cname or to_name,
                "particulars": part,
                "money_in": round_money(t.amount) if t.type == "income" else 0.0,
                "money_out": round_money(t.amount) if t.type == "expense" else 0.0,
                "amount": round_money(t.amount),
                "ref_no": f"TX-{t.id}",
            }
        )
    for k in kes:
        cname = k.contact.name if k.contact else ""
        aname = k.account.name if k.account else "No Account"
        eff_acc = compute_entry_effect_on_account(k.entry_type, k.amount)
        combined.append(
            {
                "date": k.date.isoformat(),
                "source": "khata",
                "type": k.entry_type,
                "account": aname,
                "category_or_person": cname,
                "particulars": f"Khata {k.entry_type}: {cname}" + (f" - {k.description}" if k.description else ""),
                "money_in": round_money(eff_acc) if eff_acc > 0 else 0.0,
                "money_out": round_money(abs(eff_acc)) if eff_acc < 0 else 0.0,
                "amount": round_money(k.amount),
                "ref_no": k.reference_no or f"KH-{k.id}",
            }
        )
    combined.sort(key=lambda x: (x["date"], x["ref_no"]))

    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "summary": {
            "total_income": total_income,
            "total_expense": total_expense,
            "savings": round_money(total_income - total_expense),
            "total_transfers": total_transfers,
            "khata_given": khata_given,
            "khata_received": khata_received,
            "khata_taken": khata_taken,
            "khata_paid": khata_paid,
            "khata_adj_plus": khata_adj_plus,
            "khata_adj_minus": khata_adj_minus,
            "total_cash_in": round_money(total_income + khata_received + khata_taken),
            "total_cash_out": round_money(total_expense + khata_given + khata_paid),
        },
        "category_expense": sorted(
            [{"category": k, "amount": v} for k, v in cat_expense.items()],
            key=lambda x: x["amount"],
            reverse=True,
        ),
        "category_income": sorted(
            [{"category": k, "amount": v} for k, v in cat_income.items()],
            key=lambda x: x["amount"],
            reverse=True,
        ),
        "items": combined,
    }


def generate_report(
    db: Session,
    report_type: str,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    target_date: Optional[date] = None,
    year: Optional[int] = None,
    month: Optional[int] = None,
    account_id: Optional[int] = None,
    contact_id: Optional[int] = None,
    style: str = "south_asian",
) -> Dict[str, Any]:
    """Generate any of the 14 reports defined in Section 7G."""
    today = date.today()
    rt = report_type.lower().strip()

    if rt in ("daily", "day_book"):
        d = target_date or date_from or today
        data = _collect_period_movements(db, d, d)
        data["report_type"] = rt
        data["title"] = "Day Book / Cash Book" if rt == "day_book" else "Daily Report"
        return data

    if rt == "weekly":
        end = date_to or today
        start = date_from or (end - timedelta(days=6))
        data = _collect_period_movements(db, start, end)
        data["report_type"] = "weekly"
        data["title"] = "Weekly Report"
        return data

    if rt == "monthly":
        y = year or (date_from.year if date_from else today.year)
        m = month or (date_from.month if date_from else today.month)
        start = date(y, m, 1)
        if m == 12:
            end = date(y + 1, 1, 1) - timedelta(days=1)
        else:
            end = date(y, m + 1, 1) - timedelta(days=1)
        data = _collect_period_movements(db, start, end)

        # Previous month comparison
        prev_end = start - timedelta(days=1)
        prev_start = date(prev_end.year, prev_end.month, 1)
        prev = _collect_period_movements(db, prev_start, prev_end)
        data["comparison"] = {
            "prev_month": prev_start.strftime("%B %Y"),
            "prev_income": prev["summary"]["total_income"],
            "prev_expense": prev["summary"]["total_expense"],
            "prev_savings": prev["summary"]["savings"],
            "income_diff": round_money(data["summary"]["total_income"] - prev["summary"]["total_income"]),
            "expense_diff": round_money(data["summary"]["total_expense"] - prev["summary"]["total_expense"]),
        }
        data["report_type"] = "monthly"
        data["title"] = f"Monthly Report - {start.strftime('%B %Y')}"
        return data

    if rt == "yearly":
        y = year or (date_from.year if date_from else today.year)
        months_data = []
        tot_inc = 0.0
        tot_exp = 0.0
        for m in range(1, 13):
            s = date(y, m, 1)
            e = date(y + 1, 1, 1) - timedelta(days=1) if m == 12 else date(y, m + 1, 1) - timedelta(days=1)
            txs = (
                db.query(Transaction)
                .filter(
                    Transaction.is_deleted == False,  # noqa: E712
                    Transaction.date >= s,
                    Transaction.date <= e,
                )
                .all()
            )
            inc = round_money(sum(t.amount for t in txs if t.type == "income"))
            exp = round_money(sum(t.amount for t in txs if t.type == "expense"))
            tot_inc = round_money(tot_inc + inc)
            tot_exp = round_money(tot_exp + exp)
            months_data.append(
                {
                    "month_num": m,
                    "month": s.strftime("%b %Y"),
                    "income": inc,
                    "expense": exp,
                    "savings": round_money(inc - exp),
                }
            )
        return {
            "report_type": "yearly",
            "title": f"Yearly Report - {y}",
            "date_from": f"{y}-01-01",
            "date_to": f"{y}-12-31",
            "year": y,
            "months": months_data,
            "summary": {
                "total_income": tot_inc,
                "total_expense": tot_exp,
                "savings": round_money(tot_inc - tot_exp),
            },
        }

    if rt == "custom":
        start = date_from or date(today.year, today.month, 1)
        end = date_to or today
        data = _collect_period_movements(db, start, end)
        data["report_type"] = "custom"
        data["title"] = "Custom Date Range Report"
        return data

    if rt == "category":
        start = date_from or date(today.year, today.month, 1)
        end = date_to or today
        data = _collect_period_movements(db, start, end)
        data["report_type"] = "category"
        data["title"] = "Category-Wise Report"
        return data

    if rt == "account":
        if account_id:
            led = get_account_ledger(db, account_id, date_from, date_to, style=style)
            led["report_type"] = "account"
            led["title"] = f"Account Statement - {led['account']['name']}"
            return led
        all_acc = get_all_account_balances(db)
        return {
            "report_type": "account",
            "title": "All Accounts Summary Report",
            "date_from": date_from.isoformat() if date_from else "",
            "date_to": date_to.isoformat() if date_to else "",
            "accounts": all_acc["accounts"],
            "summary": {"total_balance": all_acc["total_balance"]},
        }

    if rt == "person_khata":
        contacts = db.query(Contact).filter(Contact.is_active == True).order_by(Contact.name.asc()).all()  # noqa: E712
        rows = []
        totals = {
            "opening": 0.0,
            "given": 0.0,
            "received": 0.0,
            "taken": 0.0,
            "paid": 0.0,
            "adj_plus": 0.0,
            "adj_minus": 0.0,
            "closing": 0.0,
        }
        for c in contacts:
            if date_from:
                op = get_person_balance(db, c.id, before_date=date_from)["net_balance"]
            else:
                op = float(c.opening_balance or 0.0) * (1 if c.opening_type == "TO_GET" else -1)
            q = db.query(KhataEntry).filter(
                KhataEntry.contact_id == c.id,
                KhataEntry.is_deleted == False,  # noqa: E712
            )
            if date_from:
                q = q.filter(KhataEntry.date >= date_from)
            if date_to:
                q = q.filter(KhataEntry.date <= date_to)
            b = {"GIVEN": 0.0, "RECEIVED": 0.0, "TAKEN": 0.0, "PAID": 0.0, "ADJUSTMENT_PLUS": 0.0, "ADJUSTMENT_MINUS": 0.0}
            for e in q.all():
                b[e.entry_type] = b.get(e.entry_type, 0.0) + float(e.amount or 0.0)
            cl = round_money(
                op + b["GIVEN"] + b["ADJUSTMENT_PLUS"] - b["RECEIVED"] - b["ADJUSTMENT_MINUS"] - b["TAKEN"] + b["PAID"]
            )
            rows.append(
                {
                    "contact_id": c.id,
                    "name": c.name,
                    "phone": c.phone or "",
                    "opening": round_money(op),
                    "given": round_money(b["GIVEN"]),
                    "received": round_money(b["RECEIVED"]),
                    "taken": round_money(b["TAKEN"]),
                    "paid": round_money(b["PAID"]),
                    "adj_plus": round_money(b["ADJUSTMENT_PLUS"]),
                    "adj_minus": round_money(b["ADJUSTMENT_MINUS"]),
                    "closing": cl,
                    "closing_label": balance_dr_cr(cl, style=style),
                }
            )
            totals["opening"] = round_money(totals["opening"] + op)
            totals["given"] = round_money(totals["given"] + b["GIVEN"])
            totals["received"] = round_money(totals["received"] + b["RECEIVED"])
            totals["taken"] = round_money(totals["taken"] + b["TAKEN"])
            totals["paid"] = round_money(totals["paid"] + b["PAID"])
            totals["adj_plus"] = round_money(totals["adj_plus"] + b["ADJUSTMENT_PLUS"])
            totals["adj_minus"] = round_money(totals["adj_minus"] + b["ADJUSTMENT_MINUS"])
            totals["closing"] = round_money(totals["closing"] + cl)
        return {
            "report_type": "person_khata",
            "title": "Person-Wise Khata Report",
            "date_from": date_from.isoformat() if date_from else "",
            "date_to": date_to.isoformat() if date_to else "",
            "rows": rows,
            "summary": totals,
        }

    if rt in ("receivable", "payable"):
        all_p = get_all_people_balances(db)
        target_status = "TO_GET" if rt == "receivable" else "TO_GIVE"
        filtered = [p for p in all_p["people"] if p["status"] == target_status]
        total_amt = round_money(sum(p["abs_balance"] for p in filtered))
        return {
            "report_type": rt,
            "title": "Receivable Report (Who Owes Me)" if rt == "receivable" else "Payable Report (Whom I Owe)",
            "date_from": "",
            "date_to": today.isoformat(),
            "rows": filtered,
            "summary": {"total": total_amt, "count": len(filtered)},
        }

    if rt in ("payments_received", "payments_given"):
        types = ["RECEIVED"] if rt == "payments_received" else ["PAID", "GIVEN"]
        q = db.query(KhataEntry).filter(
            KhataEntry.is_deleted == False,  # noqa: E712
            KhataEntry.entry_type.in_(types),
        )
        if date_from:
            q = q.filter(KhataEntry.date >= date_from)
        if date_to:
            q = q.filter(KhataEntry.date <= date_to)
        if contact_id:
            q = q.filter(KhataEntry.contact_id == contact_id)
        if account_id:
            q = q.filter(KhataEntry.account_id == account_id)
        entries = q.order_by(KhataEntry.date.desc(), KhataEntry.id.desc()).all()
        rows = [
            {
                "id": e.id,
                "date": e.date.isoformat(),
                "contact_name": e.contact.name if e.contact else "",
                "entry_type": e.entry_type,
                "account_name": e.account.name if e.account else "",
                "amount": round_money(e.amount),
                "ref_no": e.reference_no or f"KH-{e.id}",
                "description": e.description or "",
            }
            for e in entries
        ]
        return {
            "report_type": rt,
            "title": "Payments Received Report" if rt == "payments_received" else "Payments Given Report",
            "date_from": date_from.isoformat() if date_from else "",
            "date_to": date_to.isoformat() if date_to else "",
            "rows": rows,
            "summary": {"total": round_money(sum(r["amount"] for r in rows)), "count": len(rows)},
        }

    if rt == "overdue":
        od = get_overdue_summary(db)
        rows = od["overdue"]
        return {
            "report_type": "overdue",
            "title": "Overdue Report",
            "date_from": "",
            "date_to": today.isoformat(),
            "rows": rows,
            "summary": {
                "total_overdue": round_money(sum(r["pending_amount"] for r in rows)),
                "count": len(rows),
            },
        }

    if rt == "trial_balance":
        acc_all = get_all_account_balances(db)
        ppl_all = get_all_people_balances(db)
        rows = []
        tot_dr = 0.0
        tot_cr = 0.0

        for a in acc_all["accounts"]:
            bal = a["balance"]
            dr = bal if bal > 0 else 0.0
            cr = abs(bal) if bal < 0 else 0.0
            tot_dr = round_money(tot_dr + dr)
            tot_cr = round_money(tot_cr + cr)
            rows.append(
                {
                    "group": "Payment Accounts",
                    "name": a["name"],
                    "debit": round_money(dr),
                    "credit": round_money(cr),
                    "closing_label": balance_dr_cr(bal, style=style),
                }
            )
        for p in ppl_all["people"]:
            bal = p["net_balance"]
            if abs(bal) < 0.005:
                continue
            dr = bal if bal > 0 else 0.0
            cr = abs(bal) if bal < 0 else 0.0
            tot_dr = round_money(tot_dr + dr)
            tot_cr = round_money(tot_cr + cr)
            rows.append(
                {
                    "group": "People Khata",
                    "name": p["name"],
                    "debit": round_money(dr),
                    "credit": round_money(cr),
                    "closing_label": balance_dr_cr(bal, style=style),
                }
            )

        return {
            "report_type": "trial_balance",
            "title": "Trial Balance Summary",
            "date_from": "",
            "date_to": today.isoformat(),
            "rows": rows,
            "summary": {
                "total_debit": tot_dr,
                "total_credit": tot_cr,
                "net_position": round_money(tot_dr - tot_cr),
            },
        }

    raise ValueError(f"Unknown report type: {report_type}")
