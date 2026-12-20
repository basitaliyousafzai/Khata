from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.auth import require_auth, verify_csrf, write_audit_log
from app.database import get_db
from app.models import Account, Category, KhataEntry, Setting, Transaction
from app.schemas import (
    AccountCreate,
    AccountReconcileRequest,
    AccountUpdate,
    CategoryCreate,
    CategoryUpdate,
)
from app.services.balances import get_account_balance, get_all_account_balances
from app.services.formatting import round_money
from app.services.ledger import get_account_ledger
from app.services.pdf import generate_account_ledger_pdf

router = APIRouter(prefix="/api", tags=["accounts_categories"], dependencies=[Depends(require_auth)])


def _num_style(db: Session) -> str:
    s = db.query(Setting).filter(Setting.key == "number_format").first()
    return s.value if s and s.value else "south_asian"


# ---- Accounts ----

@router.get("/accounts")
def list_accounts(include_inactive: bool = False, db: Session = Depends(get_db)):
    return get_all_account_balances(db, include_inactive=include_inactive)


@router.post("/accounts", dependencies=[Depends(verify_csrf)])
def create_account(payload: AccountCreate, db: Session = Depends(get_db)):
    existing = db.query(Account).filter(Account.name.ilike(payload.name.strip())).first()
    if existing:
        raise HTTPException(status_code=400, detail="An account with this name already exists.")
    acc = Account(
        name=payload.name.strip(),
        type=payload.type,
        account_number=(payload.account_number or "").strip(),
        opening_balance=round_money(payload.opening_balance),
        opening_date=payload.opening_date or date.today(),
        is_active=True,
    )
    db.add(acc)
    db.flush()
    write_audit_log(db, "CREATE", "accounts", acc.id, new_value={"name": acc.name, "opening_balance": acc.opening_balance})
    db.commit()
    db.refresh(acc)
    return {
        "id": acc.id,
        "name": acc.name,
        "type": acc.type,
        "account_number": acc.account_number,
        "opening_balance": acc.opening_balance,
        "opening_date": acc.opening_date.isoformat(),
        "balance": get_account_balance(db, acc.id),
        "is_active": acc.is_active,
    }


@router.put("/accounts/{account_id}", dependencies=[Depends(verify_csrf)])
def update_account(account_id: int, payload: AccountUpdate, db: Session = Depends(get_db)):
    acc = db.query(Account).filter(Account.id == account_id).first()
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found.")
    old = {"name": acc.name, "type": acc.type, "opening_balance": acc.opening_balance, "is_active": acc.is_active}
    if payload.name is not None:
        dup = db.query(Account).filter(Account.name.ilike(payload.name.strip()), Account.id != account_id).first()
        if dup:
            raise HTTPException(status_code=400, detail="Another account already has this name.")
        acc.name = payload.name.strip()
    if payload.type is not None:
        acc.type = payload.type
    if payload.account_number is not None:
        acc.account_number = payload.account_number.strip()
    if payload.opening_balance is not None:
        acc.opening_balance = round_money(payload.opening_balance)
    if payload.opening_date is not None:
        acc.opening_date = payload.opening_date
    if payload.is_active is not None:
        acc.is_active = payload.is_active

    write_audit_log(db, "UPDATE", "accounts", acc.id, old_value=old, new_value={"name": acc.name, "type": acc.type, "opening_balance": acc.opening_balance, "is_active": acc.is_active})
    db.commit()
    return {"ok": True, "id": acc.id, "balance": get_account_balance(db, acc.id)}


@router.delete("/accounts/{account_id}", dependencies=[Depends(verify_csrf)])
def delete_or_deactivate_account(account_id: int, db: Session = Depends(get_db)):
    acc = db.query(Account).filter(Account.id == account_id).first()
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found.")
    has_tx = (
        db.query(Transaction)
        .filter((Transaction.account_id == account_id) | (Transaction.to_account_id == account_id))
        .count()
        > 0
    )
    has_ke = db.query(KhataEntry).filter(KhataEntry.account_id == account_id).count() > 0
    if has_tx or has_ke:
        acc.is_active = False
        write_audit_log(db, "DEACTIVATE", "accounts", acc.id, old_value={"name": acc.name, "is_active": True}, new_value={"is_active": False})
        db.commit()
        return {"ok": True, "soft_deleted": True, "message": "Account has history, so it was deactivated instead of deleted."}
    write_audit_log(db, "DELETE", "accounts", acc.id, old_value={"name": acc.name})
    from app.services.supabase_sync import queue_remote_delete
    queue_remote_delete(db, "accounts", acc.sync_id)
    db.delete(acc)
    db.commit()
    return {"ok": True, "soft_deleted": False, "message": "Account deleted."}


@router.get("/accounts/{account_id}/ledger")
def account_ledger(
    account_id: int,
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    db: Session = Depends(get_db),
):
    try:
        return get_account_ledger(db, account_id, date_from=date_from, date_to=date_to, style=_num_style(db))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/accounts/{account_id}/pdf")
def account_ledger_pdf(
    account_id: int,
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    db: Session = Depends(get_db),
):
    try:
        data = get_account_ledger(db, account_id, date_from=date_from, date_to=date_to, style=_num_style(db))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    pdf_bytes = generate_account_ledger_pdf(db, data)
    raw_name = data["account"]["name"]
    safe_name = "".join(ch if ch.isascii() and (ch.isalnum() or ch in ("_", "-")) else "_" for ch in raw_name).strip("_")[:40] or "account"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="account_{safe_name}_statement.pdf"'},
    )


@router.post("/accounts/{account_id}/reconcile", dependencies=[Depends(verify_csrf)])
def reconcile_account(account_id: int, payload: AccountReconcileRequest, db: Session = Depends(get_db)):
    acc = db.query(Account).filter(Account.id == account_id).first()
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found.")
    current = get_account_balance(db, account_id)
    diff = round_money(payload.actual_balance - current)
    if abs(diff) < 0.005:
        return {"ok": True, "difference": 0.0, "message": "Account balance already matches actual balance!"}

    # Ensure an adjustment category exists
    ctype = "income" if diff > 0 else "expense"
    cat = db.query(Category).filter(Category.type == ctype, Category.name == "Other").first()
    tx = Transaction(
        date=payload.date or date.today(),
        type=ctype,
        amount=abs(diff),
        account_id=acc.id,
        category_id=cat.id if cat else None,
        description=payload.note or f"Reconciliation adjustment (book: {current}, actual: {payload.actual_balance})",
        ledger_tag="personal",
    )
    db.add(tx)
    db.flush()
    write_audit_log(
        db,
        "RECONCILE",
        "accounts",
        acc.id,
        old_value={"book_balance": current},
        new_value={"actual_balance": payload.actual_balance, "difference": diff, "transaction_id": tx.id},
    )
    db.commit()
    return {
        "ok": True,
        "book_balance": current,
        "actual_balance": round_money(payload.actual_balance),
        "difference": diff,
        "transaction_id": tx.id,
        "new_balance": get_account_balance(db, acc.id),
    }


# ---- Categories ----

@router.get("/categories")
def list_categories(type: Optional[str] = None, include_inactive: bool = False, db: Session = Depends(get_db)):
    q = db.query(Category)
    if type in ("expense", "income"):
        q = q.filter(Category.type == type)
    if not include_inactive:
        q = q.filter(Category.is_active == True)  # noqa: E712
    cats = q.order_by(Category.type.asc(), Category.name.asc()).all()
    return [
        {
            "id": c.id,
            "name": c.name,
            "type": c.type,
            "icon": c.icon or "tag",
            "monthly_budget": round_money(c.monthly_budget or 0),
            "is_active": c.is_active,
        }
        for c in cats
    ]


@router.post("/categories", dependencies=[Depends(verify_csrf)])
def create_category(payload: CategoryCreate, db: Session = Depends(get_db)):
    dup = (
        db.query(Category)
        .filter(Category.name.ilike(payload.name.strip()), Category.type == payload.type)
        .first()
    )
    if dup:
        raise HTTPException(status_code=400, detail="Category already exists.")
    cat = Category(
        name=payload.name.strip(),
        type=payload.type,
        icon=payload.icon or "tag",
        monthly_budget=round_money(payload.monthly_budget or 0),
        is_active=True,
    )
    db.add(cat)
    db.flush()
    write_audit_log(db, "CREATE", "categories", cat.id, new_value={"name": cat.name, "type": cat.type})
    db.commit()
    db.refresh(cat)
    return {"id": cat.id, "name": cat.name, "type": cat.type, "icon": cat.icon, "monthly_budget": cat.monthly_budget, "is_active": cat.is_active}


@router.put("/categories/{cat_id}", dependencies=[Depends(verify_csrf)])
def update_category(cat_id: int, payload: CategoryUpdate, db: Session = Depends(get_db)):
    cat = db.query(Category).filter(Category.id == cat_id).first()
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found.")
    old = {"name": cat.name, "monthly_budget": cat.monthly_budget, "is_active": cat.is_active}
    if payload.name is not None:
        cat.name = payload.name.strip()
    if payload.icon is not None:
        cat.icon = payload.icon
    if payload.monthly_budget is not None:
        cat.monthly_budget = round_money(payload.monthly_budget)
    if payload.is_active is not None:
        cat.is_active = payload.is_active
    write_audit_log(db, "UPDATE", "categories", cat.id, old_value=old, new_value={"name": cat.name, "monthly_budget": cat.monthly_budget, "is_active": cat.is_active})
    db.commit()
    return {"ok": True, "id": cat.id}


@router.delete("/categories/{cat_id}", dependencies=[Depends(verify_csrf)])
def delete_category(cat_id: int, db: Session = Depends(get_db)):
    cat = db.query(Category).filter(Category.id == cat_id).first()
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found.")
    used = db.query(Transaction).filter(Transaction.category_id == cat_id).count() > 0
    if used:
        cat.is_active = False
        write_audit_log(db, "DEACTIVATE", "categories", cat.id, new_value={"is_active": False})
        db.commit()
        return {"ok": True, "soft_deleted": True, "message": "Category has transactions, so it was deactivated."}
    write_audit_log(db, "DELETE", "categories", cat.id, old_value={"name": cat.name})
    from app.services.supabase_sync import queue_remote_delete
    queue_remote_delete(db, "categories", cat.sync_id)
    db.delete(cat)
    db.commit()
    return {"ok": True, "soft_deleted": False, "message": "Category deleted."}
