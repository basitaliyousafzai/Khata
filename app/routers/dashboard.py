from datetime import date, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import require_auth
from app.config import get_storage_status
from app.database import get_db
from app.models import KhataEntry, Transaction
from app.services.backup import needs_backup_warning
from app.services.balances import (
    get_all_account_balances,
    get_all_people_balances,
    get_overdue_summary,
)
from app.services.formatting import round_money

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"], dependencies=[Depends(require_auth)])


@router.get("")
def dashboard_overview(db: Session = Depends(get_db)):
    today = date.today()
    month_start = date(today.year, today.month, 1)

    acc_info = get_all_account_balances(db)
    ppl_info = get_all_people_balances(db)
    overdue_info = get_overdue_summary(db, days_ahead=7)

    # Today's transactions
    today_txs = (
        db.query(Transaction)
        .filter(Transaction.is_deleted == False, Transaction.date == today)  # noqa: E712
        .all()
    )
    today_expense = round_money(sum(t.amount for t in today_txs if t.type == "expense"))
    today_income = round_money(sum(t.amount for t in today_txs if t.type == "income"))

    # This month's transactions
    month_txs = (
        db.query(Transaction)
        .filter(
            Transaction.is_deleted == False,  # noqa: E712
            Transaction.date >= month_start,
            Transaction.date <= today,
        )
        .all()
    )
    month_expense = round_money(sum(t.amount for t in month_txs if t.type == "expense"))
    month_income = round_money(sum(t.amount for t in month_txs if t.type == "income"))

    # Expense by category (this month)
    cat_map = {}
    for t in month_txs:
        if t.type == "expense":
            cname = t.category.name if t.category else "Uncategorized"
            cat_map[cname] = round_money(cat_map.get(cname, 0.0) + t.amount)
    expense_by_category = sorted(
        [{"category": k, "amount": v} for k, v in cat_map.items()],
        key=lambda x: x["amount"],
        reverse=True,
    )

    # Last 6 months income vs expense
    six_months = []
    cur_y, cur_m = today.year, today.month
    months_list = []
    for _ in range(6):
        months_list.append((cur_y, cur_m))
        cur_m -= 1
        if cur_m == 0:
            cur_m = 12
            cur_y -= 1
    months_list.reverse()

    for y, m in months_list:
        s = date(y, m, 1)
        e = date(y + 1, 1, 1) - timedelta(days=1) if m == 12 else date(y, m + 1, 1) - timedelta(days=1)
        m_txs = (
            db.query(Transaction)
            .filter(
                Transaction.is_deleted == False,  # noqa: E712
                Transaction.date >= s,
                Transaction.date <= e,
            )
            .all()
        )
        six_months.append(
            {
                "label": s.strftime("%b %y"),
                "income": round_money(sum(t.amount for t in m_txs if t.type == "income")),
                "expense": round_money(sum(t.amount for t in m_txs if t.type == "expense")),
            }
        )

    # Recent 10 transactions
    recent_tx = (
        db.query(Transaction)
        .filter(Transaction.is_deleted == False)  # noqa: E712
        .order_by(Transaction.date.desc(), Transaction.id.desc())
        .limit(10)
        .all()
    )
    recent_transactions = [
        {
            "id": t.id,
            "date": t.date.isoformat(),
            "type": t.type,
            "amount": round_money(t.amount),
            "account_name": t.account.name if t.account else "",
            "to_account_name": t.to_account.name if t.to_account else "",
            "category_name": t.category.name if t.category else "",
            "description": t.description or "",
        }
        for t in recent_tx
    ]

    # Recent 10 khata entries
    recent_ke = (
        db.query(KhataEntry)
        .filter(KhataEntry.is_deleted == False)  # noqa: E712
        .order_by(KhataEntry.date.desc(), KhataEntry.id.desc())
        .limit(10)
        .all()
    )
    recent_khata = [
        {
            "id": k.id,
            "contact_id": k.contact_id,
            "contact_name": k.contact.name if k.contact else "",
            "date": k.date.isoformat(),
            "entry_type": k.entry_type,
            "amount": round_money(k.amount),
            "account_name": k.account.name if k.account else "",
            "description": k.description or "",
        }
        for k in recent_ke
    ]

    net_worth = round_money(acc_info["total_balance"] + ppl_info["total_to_get"] - ppl_info["total_to_give"])
    storage = get_storage_status()

    return {
        "total_balance": acc_info["total_balance"],
        "accounts": acc_info["accounts"],
        "today_expense": today_expense,
        "today_income": today_income,
        "month_expense": month_expense,
        "month_income": month_income,
        "month_savings": round_money(month_income - month_expense),
        "total_to_get": ppl_info["total_to_get"],
        "total_to_give": ppl_info["total_to_give"],
        "net_worth": net_worth,
        "overdue": overdue_info["overdue"],
        "due_today": overdue_info["due_today"],
        "due_soon": overdue_info["due_soon"],
        "recent_transactions": recent_transactions,
        "recent_khata": recent_khata,
        "expense_by_category": expense_by_category,
        "six_months": six_months,
        "backup_warning": needs_backup_warning(db, days=7),
        "storage_warning": storage["warning"],
    }
