import shutil
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.auth import require_auth, verify_csrf, write_audit_log
from app.config import get_receipts_dir
from app.database import get_db
from app.models import Account, Category, Transaction
from app.schemas import TransactionCreate, TransactionUpdate
from app.services.balances import get_account_balance
from app.services.formatting import round_money

router = APIRouter(prefix="/api", tags=["transactions"], dependencies=[Depends(require_auth)])


def _tx_to_dict(tx: Transaction) -> dict:
    return {
        "id": tx.id,
        "date": tx.date.isoformat(),
        "type": tx.type,
        "amount": round_money(tx.amount),
        "account_id": tx.account_id,
        "account_name": tx.account.name if tx.account else "",
        "to_account_id": tx.to_account_id,
        "to_account_name": tx.to_account.name if tx.to_account else "",
        "category_id": tx.category_id,
        "category_name": tx.category.name if tx.category else "",
        "description": tx.description or "",
        "ledger_tag": tx.ledger_tag,
        "attachment_path": tx.attachment_path or "",
        "is_recurring": tx.is_recurring,
        "recurring_frequency": tx.recurring_frequency or "",
    }


@router.get("/transactions")
def list_transactions(
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    type: Optional[str] = Query(None),
    category_id: Optional[int] = Query(None),
    account_id: Optional[int] = Query(None),
    ledger_tag: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    min_amount: Optional[float] = Query(None),
    max_amount: Optional[float] = Query(None),
    limit: int = Query(500, ge=1, le=5000),
    db: Session = Depends(get_db),
):
    q = db.query(Transaction).filter(Transaction.is_deleted == False)  # noqa: E712
    if date_from:
        q = q.filter(Transaction.date >= date_from)
    if date_to:
        q = q.filter(Transaction.date <= date_to)
    if type in ("expense", "income", "transfer"):
        q = q.filter(Transaction.type == type)
    if category_id:
        q = q.filter(Transaction.category_id == category_id)
    if account_id:
        q = q.filter((Transaction.account_id == account_id) | (Transaction.to_account_id == account_id))
    if ledger_tag in ("personal", "other"):
        q = q.filter(Transaction.ledger_tag == ledger_tag)
    if min_amount is not None:
        q = q.filter(Transaction.amount >= min_amount)
    if max_amount is not None:
        q = q.filter(Transaction.amount <= max_amount)
    if search and search.strip():
        pat = f"%{search.strip()}%"
        q = q.filter(Transaction.description.ilike(pat))

    items = q.order_by(Transaction.date.desc(), Transaction.id.desc()).limit(limit).all()

    total_income = round_money(sum(t.amount for t in items if t.type == "income"))
    total_expense = round_money(sum(t.amount for t in items if t.type == "expense"))
    total_transfer = round_money(sum(t.amount for t in items if t.type == "transfer"))

    return {
        "transactions": [_tx_to_dict(t) for t in items],
        "summary": {
            "total_income": total_income,
            "total_expense": total_expense,
            "total_transfer": total_transfer,
            "net": round_money(total_income - total_expense),
            "count": len(items),
        },
    }


@router.post("/transactions", dependencies=[Depends(verify_csrf)])
def create_transaction(payload: TransactionCreate, db: Session = Depends(get_db)):
    acc = db.query(Account).filter(Account.id == payload.account_id).first()
    if not acc:
        raise HTTPException(status_code=400, detail="Selected account does not exist.")
    if payload.type == "transfer":
        if not payload.to_account_id:
            raise HTTPException(status_code=400, detail="Destination account is required for transfers.")
        if payload.to_account_id == payload.account_id:
            raise HTTPException(status_code=400, detail="Cannot transfer to the same account.")
        to_acc = db.query(Account).filter(Account.id == payload.to_account_id).first()
        if not to_acc:
            raise HTTPException(status_code=400, detail="Destination account does not exist.")
    else:
        if payload.category_id:
            cat = db.query(Category).filter(Category.id == payload.category_id).first()
            if not cat:
                raise HTTPException(status_code=400, detail="Selected category does not exist.")

    warning = ""
    if payload.type in ("expense", "transfer"):
        current_bal = get_account_balance(db, payload.account_id)
        if current_bal - payload.amount < 0:
            warning = f"Warning: {acc.name} balance will go negative (Rs. {round_money(current_bal - payload.amount)})."

    tx = Transaction(
        date=payload.date,
        type=payload.type,
        amount=round_money(payload.amount),
        account_id=payload.account_id,
        to_account_id=payload.to_account_id if payload.type == "transfer" else None,
        category_id=payload.category_id if payload.type != "transfer" else None,
        description=(payload.description or "").strip(),
        ledger_tag=payload.ledger_tag,
        is_recurring=payload.is_recurring,
        recurring_frequency=payload.recurring_frequency if payload.is_recurring else "",
    )
    db.add(tx)
    db.flush()
    write_audit_log(db, "CREATE", "transactions", tx.id, new_value=_tx_to_dict(tx))
    db.commit()
    db.refresh(tx)
    return {"ok": True, "transaction": _tx_to_dict(tx), "warning": warning}


@router.put("/transactions/{tx_id}", dependencies=[Depends(verify_csrf)])
def update_transaction(tx_id: int, payload: TransactionUpdate, db: Session = Depends(get_db)):
    tx = db.query(Transaction).filter(Transaction.id == tx_id, Transaction.is_deleted == False).first()  # noqa: E712
    if not tx:
        raise HTTPException(status_code=404, detail="Transaction not found.")
    old = _tx_to_dict(tx)

    if payload.date is not None:
        tx.date = payload.date
    if payload.type is not None:
        tx.type = payload.type
    if payload.amount is not None:
        tx.amount = round_money(payload.amount)
    if payload.account_id is not None:
        tx.account_id = payload.account_id
    if payload.to_account_id is not None:
        tx.to_account_id = payload.to_account_id
    if payload.category_id is not None:
        tx.category_id = payload.category_id
    if payload.description is not None:
        tx.description = payload.description.strip()
    if payload.ledger_tag is not None:
        tx.ledger_tag = payload.ledger_tag
    if payload.is_recurring is not None:
        tx.is_recurring = payload.is_recurring
    if payload.recurring_frequency is not None:
        tx.recurring_frequency = payload.recurring_frequency

    if tx.type == "transfer" and (not tx.to_account_id or tx.to_account_id == tx.account_id):
        raise HTTPException(status_code=400, detail="Valid destination account required for transfer.")

    tx.updated_at = datetime.utcnow()
    write_audit_log(db, "UPDATE", "transactions", tx.id, old_value=old, new_value=_tx_to_dict(tx))
    db.commit()
    db.refresh(tx)
    return {"ok": True, "transaction": _tx_to_dict(tx)}


@router.delete("/transactions/{tx_id}", dependencies=[Depends(verify_csrf)])
def delete_transaction(tx_id: int, db: Session = Depends(get_db)):
    tx = db.query(Transaction).filter(Transaction.id == tx_id, Transaction.is_deleted == False).first()  # noqa: E712
    if not tx:
        raise HTTPException(status_code=404, detail="Transaction not found.")
    old = _tx_to_dict(tx)
    tx.is_deleted = True
    tx.updated_at = datetime.utcnow()
    write_audit_log(db, "DELETE", "transactions", tx.id, old_value=old, new_value={"is_deleted": True})
    db.commit()
    return {"ok": True, "message": "Transaction deleted."}


@router.post("/transactions/{tx_id}/receipt", dependencies=[Depends(verify_csrf)])
def upload_receipt(tx_id: int, file: UploadFile = File(...), db: Session = Depends(get_db)):
    tx = db.query(Transaction).filter(Transaction.id == tx_id, Transaction.is_deleted == False).first()  # noqa: E712
    if not tx:
        raise HTTPException(status_code=404, detail="Transaction not found.")
    ext = Path(file.filename or "receipt.jpg").suffix.lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp", ".pdf"):
        raise HTTPException(status_code=400, detail="Only JPG, PNG, WEBP, or PDF files are allowed.")
    receipts_dir = get_receipts_dir()
    fname = f"tx_{tx.id}_{uuid.uuid4().hex[:8]}{ext}"
    dest = receipts_dir / fname
    with open(dest, "wb") as out:
        shutil.copyfileobj(file.file, out)
    tx.attachment_path = fname
    db.commit()
    return {"ok": True, "attachment_path": fname}


@router.get("/receipts/{filename}")
def get_receipt(filename: str):
    # Prevent path traversal
    safe_name = Path(filename).name
    p = get_receipts_dir() / safe_name
    if not p.exists():
        raise HTTPException(status_code=404, detail="Receipt not found.")
    return FileResponse(str(p))


@router.post("/transactions/import", dependencies=[Depends(verify_csrf)])
async def import_statement(
    file: UploadFile = File(...),
    account_name: str = Form(""),
    db: Session = Depends(get_db),
):
    from app.services.importer import import_statement_file

    content = await file.read()
    try:
        return import_statement_file(db, file.filename or "statement.pdf", content, account_name_override=account_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Import failed: {exc}")


@router.get("/personal/summary")
def personal_summary(
    year: Optional[int] = None,
    month: Optional[int] = None,
    db: Session = Depends(get_db),
):
    """Section 7F: Personal Accounts summary + monthly category budgets."""
    today = date.today()
    y = year or today.year
    m = month or today.month
    start = date(y, m, 1)
    end = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)

    txs = (
        db.query(Transaction)
        .filter(
            Transaction.is_deleted == False,  # noqa: E712
            Transaction.ledger_tag == "personal",
            Transaction.date >= start,
            Transaction.date < end,
        )
        .all()
    )
    inc = round_money(sum(t.amount for t in txs if t.type == "income"))
    exp = round_money(sum(t.amount for t in txs if t.type == "expense"))

    # All-time personal totals for savings summary
    all_personal = (
        db.query(Transaction)
        .filter(
            Transaction.is_deleted == False,  # noqa: E712
            Transaction.ledger_tag == "personal",
        )
        .all()
    )
    all_inc = round_money(sum(t.amount for t in all_personal if t.type == "income"))
    all_exp = round_money(sum(t.amount for t in all_personal if t.type == "expense"))

    # Monthly spend per expense category (all tags or personal)
    spend_by_cat = {}
    for t in txs:
        if t.type == "expense" and t.category_id:
            spend_by_cat[t.category_id] = round_money(spend_by_cat.get(t.category_id, 0.0) + t.amount)

    cats = (
        db.query(Category)
        .filter(Category.type == "expense", Category.is_active == True)  # noqa: E712
        .order_by(Category.name.asc())
        .all()
    )
    budgets = []
    for c in cats:
        b = round_money(c.monthly_budget or 0.0)
        spent = spend_by_cat.get(c.id, 0.0)
        pct = round((spent / b) * 100, 1) if b > 0 else 0.0
        alert = "over" if (b > 0 and pct >= 100) else ("warn" if (b > 0 and pct >= 80) else "ok")
        budgets.append(
            {
                "category_id": c.id,
                "category_name": c.name,
                "monthly_budget": b,
                "spent": spent,
                "percent": pct,
                "alert": alert,
            }
        )

    from app.services.balances import get_all_account_balances, get_all_people_balances

    acc_info = get_all_account_balances(db)
    ppl_info = get_all_people_balances(db)
    net_worth = round_money(acc_info["total_balance"] + ppl_info["total_to_get"] - ppl_info["total_to_give"])

    return {
        "month_label": start.strftime("%B %Y"),
        "year": y,
        "month": m,
        "month_income": inc,
        "month_expense": exp,
        "month_savings": round_money(inc - exp),
        "all_time_income": all_inc,
        "all_time_expense": all_exp,
        "all_time_savings": round_money(all_inc - all_exp),
        "net_worth": net_worth,
        "total_accounts": acc_info["total_balance"],
        "total_to_get": ppl_info["total_to_get"],
        "total_to_give": ppl_info["total_to_give"],
        "budgets": budgets,
    }
