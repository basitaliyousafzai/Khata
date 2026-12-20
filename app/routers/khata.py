from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.auth import require_auth, verify_csrf, write_audit_log
from app.database import get_db
from app.models import Account, Contact, KhataEntry, Reminder, Setting, Settlement
from app.schemas import KhataEntryCreate, KhataEntryUpdate, ReminderCreate
from app.services.balances import (
    compute_entry_effect_on_account,
    get_account_balance,
    get_overdue_summary,
    get_person_balance,
)
from app.services.formatting import round_money
from app.services.ledger import get_person_ledger
from app.services.pdf import generate_payment_receipt_pdf, generate_person_ledger_pdf
from app.services.whatsapp import (
    build_whatsapp_url,
    normalize_whatsapp_number,
    render_payment_message,
    render_reminder_message,
)

router = APIRouter(prefix="/api/khata", tags=["khata"], dependencies=[Depends(require_auth)])

MONEY_TYPES = ("GIVEN", "RECEIVED", "TAKEN", "PAID")
ADJ_TYPES = ("ADJUSTMENT_PLUS", "ADJUSTMENT_MINUS")


def _get_fmt(db: Session) -> tuple[str, str]:
    s_map = {s.key: s.value for s in db.query(Setting).all()}
    return s_map.get("number_format", "south_asian"), s_map.get("date_format", "DD-MM-YYYY")


def _entry_to_dict(e: KhataEntry) -> dict:
    return {
        "id": e.id,
        "contact_id": e.contact_id,
        "contact_name": e.contact.name if e.contact else "",
        "date": e.date.isoformat(),
        "due_date": e.due_date.isoformat() if e.due_date else "",
        "entry_type": e.entry_type,
        "amount": round_money(e.amount),
        "account_id": e.account_id,
        "account_name": e.account.name if e.account else "",
        "reference_no": e.reference_no or "",
        "description": e.description or "",
    }


@router.get("/person/{contact_id}/ledger")
def person_ledger(
    contact_id: int,
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    db: Session = Depends(get_db),
):
    style, _ = _get_fmt(db)
    try:
        return get_person_ledger(db, contact_id, date_from=date_from, date_to=date_to, style=style)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/person/{contact_id}/open-entries")
def person_open_entries(contact_id: int, db: Session = Depends(get_db)):
    """Return unsettled GIVEN/TAKEN entries for linking payments against a specific entry."""
    entries = (
        db.query(KhataEntry)
        .filter(
            KhataEntry.contact_id == contact_id,
            KhataEntry.is_deleted == False,  # noqa: E712
            KhataEntry.entry_type.in_(["GIVEN", "TAKEN"]),
        )
        .order_by(KhataEntry.date.asc())
        .all()
    )
    settlements = {}
    for s in db.query(Settlement).all():
        settlements[s.khata_entry_id] = settlements.get(s.khata_entry_id, 0.0) + float(s.amount or 0.0)
    out = []
    for e in entries:
        settled = settlements.get(e.id, 0.0)
        rem = round_money(e.amount - settled)
        if rem > 0.005:
            out.append(
                {
                    "id": e.id,
                    "date": e.date.isoformat(),
                    "entry_type": e.entry_type,
                    "amount": round_money(e.amount),
                    "settled": round_money(settled),
                    "remaining": rem,
                    "reference_no": e.reference_no or "",
                    "description": e.description or "",
                }
            )
    return {"entries": out}


@router.post("/entries", dependencies=[Depends(verify_csrf)])
def create_khata_entry(payload: KhataEntryCreate, db: Session = Depends(get_db)):
    contact = db.query(Contact).filter(Contact.id == payload.contact_id).first()
    if not contact:
        raise HTTPException(status_code=404, detail="Person not found.")

    acc = None
    warning = ""
    if payload.entry_type in MONEY_TYPES:
        if not payload.account_id:
            raise HTTPException(status_code=400, detail="Please select a payment account for this entry.")
        acc = db.query(Account).filter(Account.id == payload.account_id).first()
        if not acc:
            raise HTTPException(status_code=400, detail="Selected account does not exist.")
        eff = compute_entry_effect_on_account(payload.entry_type, payload.amount)
        if eff < 0:
            cur_bal = get_account_balance(db, acc.id)
            if cur_bal + eff < 0:
                warning = f"Warning: {acc.name} balance will go negative (Rs. {round_money(cur_bal + eff)})."
    else:
        # Pure adjustments never touch payment accounts
        payload.account_id = None

    entry = KhataEntry(
        contact_id=payload.contact_id,
        date=payload.date,
        due_date=payload.due_date,
        entry_type=payload.entry_type,
        amount=round_money(payload.amount),
        account_id=payload.account_id,
        reference_no=(payload.reference_no or "").strip(),
        description=(payload.description or "").strip(),
    )
    db.add(entry)
    db.flush()

    if not entry.reference_no:
        entry.reference_no = f"KH-{entry.id:04d}"

    # Optional settlement link
    if payload.apply_to_entry_id and payload.entry_type in ("RECEIVED", "PAID"):
        orig = (
            db.query(KhataEntry)
            .filter(
                KhataEntry.id == payload.apply_to_entry_id,
                KhataEntry.contact_id == payload.contact_id,
                KhataEntry.is_deleted == False,  # noqa: E712
            )
            .first()
        )
        if orig:
            settled_so_far = sum(
                s.amount for s in db.query(Settlement).filter(Settlement.khata_entry_id == orig.id).all()
            )
            link_amt = round_money(min(entry.amount, max(0.0, orig.amount - settled_so_far)))
            if link_amt > 0:
                db.add(
                    Settlement(
                        khata_entry_id=orig.id,
                        payment_entry_id=entry.id,
                        amount=link_amt,
                        date=entry.date,
                        note=entry.description or "",
                    )
                )

    write_audit_log(db, "CREATE", "khata_entries", entry.id, new_value=_entry_to_dict(entry))
    db.commit()
    db.refresh(entry)

    bal = get_person_balance(db, contact.id)
    style, dfmt = _get_fmt(db)
    wa_info = None
    if entry.entry_type in ("RECEIVED", "PAID"):
        msg = render_payment_message(
            db,
            entry.entry_type,
            contact.name,
            entry.amount,
            entry.date,
            acc.name if acc else "Cash",
            bal["net_balance"],
            style=style,
            date_fmt=dfmt,
        )
        wa_info = {
            "phone": contact.whatsapp_number or contact.phone or "",
            "wa_number": normalize_whatsapp_number(contact.whatsapp_number or contact.phone),
            "message": msg,
            "wa_url": build_whatsapp_url(contact.whatsapp_number or contact.phone, msg),
        }

    return {
        "ok": True,
        "entry": _entry_to_dict(entry),
        "balance": bal,
        "warning": warning,
        "whatsapp": wa_info,
    }


@router.put("/entries/{entry_id}", dependencies=[Depends(verify_csrf)])
def update_khata_entry(entry_id: int, payload: KhataEntryUpdate, db: Session = Depends(get_db)):
    entry = db.query(KhataEntry).filter(KhataEntry.id == entry_id, KhataEntry.is_deleted == False).first()  # noqa: E712
    if not entry:
        raise HTTPException(status_code=404, detail="Khata entry not found.")
    old = _entry_to_dict(entry)

    if payload.date is not None:
        entry.date = payload.date
    if payload.due_date is not None:
        entry.due_date = payload.due_date
    if payload.entry_type is not None:
        entry.entry_type = payload.entry_type
    if payload.amount is not None:
        entry.amount = round_money(payload.amount)
    if payload.account_id is not None:
        entry.account_id = payload.account_id
    if payload.reference_no is not None:
        entry.reference_no = payload.reference_no.strip()
    if payload.description is not None:
        entry.description = payload.description.strip()

    if entry.entry_type in ADJ_TYPES:
        entry.account_id = None
    elif not entry.account_id:
        raise HTTPException(status_code=400, detail="Account is required for money movement entries.")

    entry.updated_at = datetime.utcnow()
    write_audit_log(db, "UPDATE", "khata_entries", entry.id, old_value=old, new_value=_entry_to_dict(entry))
    db.commit()
    db.refresh(entry)
    return {"ok": True, "entry": _entry_to_dict(entry), "balance": get_person_balance(db, entry.contact_id)}


@router.delete("/entries/{entry_id}", dependencies=[Depends(verify_csrf)])
def delete_khata_entry(entry_id: int, db: Session = Depends(get_db)):
    entry = db.query(KhataEntry).filter(KhataEntry.id == entry_id, KhataEntry.is_deleted == False).first()  # noqa: E712
    if not entry:
        raise HTTPException(status_code=404, detail="Khata entry not found.")
    old = _entry_to_dict(entry)
    entry.is_deleted = True
    entry.updated_at = datetime.utcnow()
    # Clean linked settlements
    db.query(Settlement).filter(
        (Settlement.khata_entry_id == entry_id) | (Settlement.payment_entry_id == entry_id)
    ).delete(synchronize_session=False)
    write_audit_log(db, "DELETE", "khata_entries", entry.id, old_value=old, new_value={"is_deleted": True})
    db.commit()
    return {"ok": True, "message": "Entry deleted."}


@router.get("/person/{contact_id}/pdf")
def person_ledger_pdf(
    contact_id: int,
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    db: Session = Depends(get_db),
):
    style, _ = _get_fmt(db)
    try:
        data = get_person_ledger(db, contact_id, date_from=date_from, date_to=date_to, style=style)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    pdf_bytes = generate_person_ledger_pdf(db, data)
    from urllib.parse import quote
    raw_name = data["contact"]["name"]
    ascii_name = "".join(ch if ch.isascii() and (ch.isalnum() or ch in ("_", "-")) else "_" for ch in raw_name).strip("_")[:40] or "party"
    utf8_name = quote(f"khata_{raw_name}_statement.pdf")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="khata_{ascii_name}_statement.pdf"; filename*=UTF-8\'\'{utf8_name}'
        },
    )


@router.get("/entries/{entry_id}/receipt-pdf")
def payment_receipt_pdf(entry_id: int, db: Session = Depends(get_db)):
    e = db.query(KhataEntry).filter(KhataEntry.id == entry_id, KhataEntry.is_deleted == False).first()  # noqa: E712
    if not e:
        raise HTTPException(status_code=404, detail="Entry not found.")
    contact = e.contact
    bal = get_person_balance(db, contact.id)
    pdf_bytes = generate_payment_receipt_pdf(
        db,
        _entry_to_dict(e),
        contact.name,
        contact.phone or "",
        e.account.name if e.account else "",
        bal["net_balance"],
    )
    raw_ref = str(e.reference_no or e.id)
    ascii_ref = "".join(ch if ch.isascii() and (ch.isalnum() or ch in ("_", "-")) else "_" for ch in raw_ref)[:40] or str(e.id)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="receipt_{ascii_ref}.pdf"'},
    )


@router.get("/person/{contact_id}/whatsapp-share")
def person_whatsapp_share(
    contact_id: int,
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    db: Session = Depends(get_db),
):
    contact = db.query(Contact).filter(Contact.id == contact_id).first()
    if not contact:
        raise HTTPException(status_code=404, detail="Person not found.")
    bal = get_person_balance(db, contact_id)
    style, dfmt = _get_fmt(db)

    # Check earliest overdue due_date if any
    due_entry = (
        db.query(KhataEntry)
        .filter(
            KhataEntry.contact_id == contact_id,
            KhataEntry.is_deleted == False,  # noqa: E712
            KhataEntry.due_date.isnot(None),
        )
        .order_by(KhataEntry.due_date.asc())
        .first()
    )
    msg = render_reminder_message(
        db,
        name=contact.name,
        amount=bal["abs_balance"],
        due_date_val=due_entry.due_date if due_entry and bal["net_balance"] > 0 else None,
        style=style,
        date_fmt=dfmt,
    )
    if bal["net_balance"] < -0.005:
        msg = (
            f"Assalam o Alaikum {contact.name},\n"
            f"Your credit balance with me as of {date.today().strftime('%d-%m-%Y')} is Rs. {bal['abs_balance']:,.0f} (I will pay you).\n"
            f"Statement is attached. Thank you."
        )
    elif abs(bal["net_balance"]) < 0.005:
        msg = f"Assalam o Alaikum {contact.name},\nYour Khata balance with me is completely settled (Rs. 0). Statement is attached. Thank you."

    phone = contact.whatsapp_number or contact.phone or ""
    pdf_url = f"/api/khata/person/{contact_id}/pdf"
    qs = []
    if date_from:
        qs.append(f"date_from={date_from.isoformat()}")
    if date_to:
        qs.append(f"date_to={date_to.isoformat()}")
    if qs:
        pdf_url += "?" + "&".join(qs)

    return {
        "phone": phone,
        "wa_number": normalize_whatsapp_number(phone),
        "message": msg,
        "wa_url": build_whatsapp_url(phone, msg),
        "pdf_url": pdf_url,
    }


@router.get("/overdue")
def overdue_list(days_ahead: int = Query(7, ge=1, le=90), db: Session = Depends(get_db)):
    return get_overdue_summary(db, days_ahead=days_ahead)


@router.get("/reminders")
def list_reminders(include_done: bool = False, db: Session = Depends(get_db)):
    q = db.query(Reminder)
    if not include_done:
        q = q.filter(Reminder.is_done == False)  # noqa: E712
    items = q.order_by(Reminder.remind_date.asc()).all()
    return [
        {
            "id": r.id,
            "contact_id": r.contact_id,
            "contact_name": r.contact.name if r.contact else "",
            "phone": (r.contact.whatsapp_number or r.contact.phone or "") if r.contact else "",
            "remind_date": r.remind_date.isoformat(),
            "message": r.message or "",
            "is_done": r.is_done,
            "wa_url": build_whatsapp_url((r.contact.whatsapp_number or r.contact.phone) if r.contact else "", r.message or ""),
        }
        for r in items
    ]


@router.post("/reminders", dependencies=[Depends(verify_csrf)])
def create_reminder(payload: ReminderCreate, db: Session = Depends(get_db)):
    c = db.query(Contact).filter(Contact.id == payload.contact_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Person not found.")
    msg = payload.message or ""
    if not msg:
        bal = get_person_balance(db, c.id)
        style, dfmt = _get_fmt(db)
        msg = render_reminder_message(db, c.name, bal["abs_balance"], due_date_val=payload.remind_date, style=style, date_fmt=dfmt)
    r = Reminder(
        contact_id=payload.contact_id,
        khata_entry_id=payload.khata_entry_id,
        remind_date=payload.remind_date,
        message=msg,
        is_done=False,
    )
    db.add(r)
    db.commit()
    db.refresh(r)
    return {"ok": True, "id": r.id, "wa_url": build_whatsapp_url(c.whatsapp_number or c.phone, msg)}


@router.post("/reminders/{reminder_id}/done", dependencies=[Depends(verify_csrf)])
def mark_reminder_done(reminder_id: int, db: Session = Depends(get_db)):
    r = db.query(Reminder).filter(Reminder.id == reminder_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Reminder not found.")
    r.is_done = True
    db.commit()
    return {"ok": True}
