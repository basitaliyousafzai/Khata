"""Dynamic balance calculation service.

Never stores balances by hand; always derives from source records.
"""
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models import Account, Contact, KhataEntry, Settlement, Transaction
from app.services.formatting import round_money


def _signed_opening(contact: Contact) -> float:
    amt = float(contact.opening_balance or 0.0)
    return amt if contact.opening_type == "TO_GET" else -amt


def compute_entry_effect_on_person(entry_type: str, amount: float) -> float:
    """Return signed effect on person balance (+ means they owe me more)."""
    amt = float(amount or 0.0)
    if entry_type in ("GIVEN", "ADJUSTMENT_PLUS"):
        return amt
    if entry_type in ("RECEIVED", "ADJUSTMENT_MINUS", "TAKEN"):
        return -amt
    if entry_type == "PAID":
        return amt
    return 0.0


def compute_entry_effect_on_account(entry_type: str, amount: float) -> float:
    """Return signed effect on my payment account (+ money in, - money out)."""
    amt = float(amount or 0.0)
    if entry_type in ("RECEIVED", "TAKEN"):
        return amt
    if entry_type in ("GIVEN", "PAID"):
        return -amt
    return 0.0  # ADJUSTMENT_PLUS / ADJUSTMENT_MINUS have zero account effect


def get_person_balance(
    db: Session,
    contact_id: int,
    as_of_date: Optional[date] = None,
    before_date: Optional[date] = None,
) -> Dict[str, Any]:
    """Calculate exact net balance for a single person.

    Formula:
      opening_balance (signed)
      + GIVEN + ADJUSTMENT_PLUS
      - RECEIVED - ADJUSTMENT_MINUS
      - TAKEN + PAID
    Positive = You will GET (Dr). Negative = You will GIVE (Cr). Zero = Settled.
    """
    contact = db.query(Contact).filter(Contact.id == contact_id).first()
    if not contact:
        raise ValueError(f"Contact {contact_id} not found")

    opening = _signed_opening(contact)
    q = db.query(KhataEntry).filter(
        KhataEntry.contact_id == contact_id,
        KhataEntry.is_deleted == False,  # noqa: E712
    )
    if as_of_date is not None:
        q = q.filter(KhataEntry.date <= as_of_date)
    if before_date is not None:
        q = q.filter(KhataEntry.date < before_date)

    totals = {
        "GIVEN": 0.0,
        "RECEIVED": 0.0,
        "TAKEN": 0.0,
        "PAID": 0.0,
        "ADJUSTMENT_PLUS": 0.0,
        "ADJUSTMENT_MINUS": 0.0,
    }
    for e in q.all():
        if e.entry_type in totals:
            totals[e.entry_type] += float(e.amount or 0.0)

    net = round_money(
        opening
        + totals["GIVEN"]
        + totals["ADJUSTMENT_PLUS"]
        - totals["RECEIVED"]
        - totals["ADJUSTMENT_MINUS"]
        - totals["TAKEN"]
        + totals["PAID"]
    )
    if abs(net) < 0.005:
        net = 0.0
        status = "SETTLED"
        label = "Settled"
    elif net > 0:
        status = "TO_GET"
        label = "You will GET"
    else:
        status = "TO_GIVE"
        label = "You will GIVE"

    return {
        "contact_id": contact.id,
        "opening_signed": round_money(opening),
        "totals": {k: round_money(v) for k, v in totals.items()},
        "net_balance": net,
        "abs_balance": round_money(abs(net)),
        "status": status,
        "label": label,
    }


def get_all_people_balances(
    db: Session,
    include_inactive: bool = False,
) -> Dict[str, Any]:
    """Return balance data for all people plus aggregate TO_GET / TO_GIVE totals."""
    q = db.query(Contact)
    if not include_inactive:
        q = q.filter(Contact.is_active == True)  # noqa: E712
    contacts = q.order_by(Contact.name.asc()).all()

    items: List[Dict[str, Any]] = []
    total_to_get = 0.0
    total_to_give = 0.0

    # Pre-fetch all non-deleted khata entries in one query for performance
    entries = (
        db.query(KhataEntry)
        .filter(KhataEntry.is_deleted == False)  # noqa: E712
        .all()
    )
    by_contact: Dict[int, Dict[str, float]] = {}
    for e in entries:
        bucket = by_contact.setdefault(
            e.contact_id,
            {
                "GIVEN": 0.0,
                "RECEIVED": 0.0,
                "TAKEN": 0.0,
                "PAID": 0.0,
                "ADJUSTMENT_PLUS": 0.0,
                "ADJUSTMENT_MINUS": 0.0,
            },
        )
        if e.entry_type in bucket:
            bucket[e.entry_type] += float(e.amount or 0.0)

    # Identify overdue contacts
    overdue_info = get_overdue_summary(db)
    overdue_contact_ids = {item["contact_id"] for item in overdue_info["overdue"]}

    for c in contacts:
        opening = _signed_opening(c)
        t = by_contact.get(
            c.id,
            {
                "GIVEN": 0.0,
                "RECEIVED": 0.0,
                "TAKEN": 0.0,
                "PAID": 0.0,
                "ADJUSTMENT_PLUS": 0.0,
                "ADJUSTMENT_MINUS": 0.0,
            },
        )
        net = round_money(
            opening
            + t["GIVEN"]
            + t["ADJUSTMENT_PLUS"]
            - t["RECEIVED"]
            - t["ADJUSTMENT_MINUS"]
            - t["TAKEN"]
            + t["PAID"]
        )
        if abs(net) < 0.005:
            net = 0.0
            status = "SETTLED"
        elif net > 0:
            status = "TO_GET"
            total_to_get += net
        else:
            status = "TO_GIVE"
            total_to_give += abs(net)

        items.append(
            {
                "id": c.id,
                "name": c.name,
                "phone": c.phone or "",
                "whatsapp_number": c.whatsapp_number or c.phone or "",
                "address": c.address or "",
                "cnic": c.cnic or "",
                "notes": c.notes or "",
                "opening_balance": round_money(c.opening_balance),
                "opening_type": c.opening_type,
                "opening_signed": round_money(opening),
                "is_active": c.is_active,
                "totals": {k: round_money(v) for k, v in t.items()},
                "net_balance": net,
                "abs_balance": round_money(abs(net)),
                "status": status,
                "is_overdue": c.id in overdue_contact_ids,
            }
        )

    return {
        "people": items,
        "total_to_get": round_money(total_to_get),
        "total_to_give": round_money(total_to_give),
    }


def get_account_balance(
    db: Session,
    account_id: int,
    as_of_date: Optional[date] = None,
    before_date: Optional[date] = None,
) -> float:
    """Calculate exact live balance for an account.

    Formula:
      opening_balance + income - expense + transfers_in - transfers_out
      - GIVEN + RECEIVED + TAKEN - PAID
    """
    account = db.query(Account).filter(Account.id == account_id).first()
    if not account:
        raise ValueError(f"Account {account_id} not found")

    bal = float(account.opening_balance or 0.0)

    # Transactions where this account is source
    tx_out_q = db.query(Transaction).filter(
        Transaction.is_deleted == False,  # noqa: E712
        Transaction.account_id == account_id,
    )
    if as_of_date is not None:
        tx_out_q = tx_out_q.filter(Transaction.date <= as_of_date)
    if before_date is not None:
        tx_out_q = tx_out_q.filter(Transaction.date < before_date)

    for tx in tx_out_q.all():
        amt = float(tx.amount or 0.0)
        if tx.type == "income":
            bal += amt
        elif tx.type in ("expense", "transfer"):
            bal -= amt

    # Transfers where this account is destination
    tx_in_q = db.query(Transaction).filter(
        Transaction.is_deleted == False,  # noqa: E712
        Transaction.type == "transfer",
        Transaction.to_account_id == account_id,
    )
    if as_of_date is not None:
        tx_in_q = tx_in_q.filter(Transaction.date <= as_of_date)
    if before_date is not None:
        tx_in_q = tx_in_q.filter(Transaction.date < before_date)

    for tx in tx_in_q.all():
        bal += float(tx.amount or 0.0)

    # Khata entries impacting this account
    ke_q = db.query(KhataEntry).filter(
        KhataEntry.is_deleted == False,  # noqa: E712
        KhataEntry.account_id == account_id,
    )
    if as_of_date is not None:
        ke_q = ke_q.filter(KhataEntry.date <= as_of_date)
    if before_date is not None:
        ke_q = ke_q.filter(KhataEntry.date < before_date)

    for ke in ke_q.all():
        bal += compute_entry_effect_on_account(ke.entry_type, ke.amount)

    return round_money(bal)


def get_all_account_balances(
    db: Session,
    include_inactive: bool = False,
) -> Dict[str, Any]:
    q = db.query(Account)
    if not include_inactive:
        q = q.filter(Account.is_active == True)  # noqa: E712
    accounts = q.order_by(Account.id.asc()).all()

    result = []
    total_balance = 0.0
    for acc in accounts:
        bal = get_account_balance(db, acc.id)
        if acc.is_active:
            total_balance += bal
        result.append(
            {
                "id": acc.id,
                "name": acc.name,
                "type": acc.type,
                "account_number": acc.account_number or "",
                "opening_balance": round_money(acc.opening_balance),
                "opening_date": acc.opening_date.isoformat() if acc.opening_date else "",
                "balance": bal,
                "is_active": acc.is_active,
            }
        )

    return {
        "accounts": result,
        "total_balance": round_money(total_balance),
    }


def get_overdue_summary(db: Session, days_ahead: int = 7) -> Dict[str, Any]:
    """Find overdue and upcoming due khata entries with pending amounts."""
    today = date.today()
    upcoming_cutoff = today + timedelta(days=days_ahead)

    entries_with_due = (
        db.query(KhataEntry)
        .filter(
            KhataEntry.is_deleted == False,  # noqa: E712
            KhataEntry.due_date.isnot(None),
            KhataEntry.entry_type.in_(["GIVEN", "TAKEN"]),
        )
        .order_by(KhataEntry.due_date.asc())
        .all()
    )

    # Pre-fetch settlements
    settlement_map: Dict[int, float] = {}
    for s in db.query(Settlement).all():
        settlement_map[s.khata_entry_id] = settlement_map.get(s.khata_entry_id, 0.0) + float(s.amount or 0.0)

    # Cache contacts and current person balances
    contacts = {c.id: c for c in db.query(Contact).filter(Contact.is_active == True).all()}  # noqa: E712
    balance_cache: Dict[int, float] = {}

    overdue = []
    due_today = []
    due_soon = []

    for e in entries_with_due:
        c = contacts.get(e.contact_id)
        if not c:
            continue
        if e.contact_id not in balance_cache:
            balance_cache[e.contact_id] = get_person_balance(db, e.contact_id)["net_balance"]
        person_bal = balance_cache[e.contact_id]

        # If person's overall balance is settled or flipped opposite direction, skip
        if e.entry_type == "GIVEN" and person_bal <= 0.005:
            continue
        if e.entry_type == "TAKEN" and person_bal >= -0.005:
            continue

        settled = settlement_map.get(e.id, 0.0)
        remaining_entry = round_money(float(e.amount or 0.0) - settled)
        if remaining_entry <= 0.005:
            continue

        # Effective pending amount capped by person's actual balance in that direction
        effective_pending = round_money(min(remaining_entry, abs(person_bal)))
        days_diff = (today - e.due_date).days

        item = {
            "entry_id": e.id,
            "contact_id": c.id,
            "contact_name": c.name,
            "phone": c.whatsapp_number or c.phone or "",
            "entry_type": e.entry_type,
            "entry_date": e.date.isoformat(),
            "due_date": e.due_date.isoformat(),
            "original_amount": round_money(e.amount),
            "pending_amount": effective_pending,
            "person_balance": person_bal,
            "description": e.description or "",
            "days_overdue": max(0, days_diff),
            "days_until_due": max(0, -days_diff),
        }

        if e.due_date < today:
            overdue.append(item)
        elif e.due_date == today:
            due_today.append(item)
        elif e.due_date <= upcoming_cutoff:
            due_soon.append(item)

    return {
        "overdue": overdue,
        "due_today": due_today,
        "due_soon": due_soon,
    }
