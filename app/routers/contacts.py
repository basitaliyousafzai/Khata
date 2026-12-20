from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.auth import require_auth, verify_csrf, write_audit_log
from app.database import get_db
from app.models import Contact, KhataEntry
from app.schemas import ContactCreate, ContactUpdate
from app.services.balances import get_all_people_balances, get_person_balance
from app.services.formatting import round_money

router = APIRouter(prefix="/api/contacts", tags=["contacts"], dependencies=[Depends(require_auth)])


@router.get("")
def list_contacts(
    search: Optional[str] = Query(None),
    filter: Optional[str] = Query("all"),  # all / to_get / to_give / settled / overdue
    include_inactive: bool = False,
    db: Session = Depends(get_db),
):
    data = get_all_people_balances(db, include_inactive=include_inactive)
    people = data["people"]

    if search and search.strip():
        q = search.strip().lower()
        people = [
            p
            for p in people
            if q in p["name"].lower() or q in p["phone"].lower() or q in p["whatsapp_number"].lower()
        ]

    f = (filter or "all").lower()
    if f == "to_get":
        people = [p for p in people if p["status"] == "TO_GET"]
    elif f == "to_give":
        people = [p for p in people if p["status"] == "TO_GIVE"]
    elif f == "settled":
        people = [p for p in people if p["status"] == "SETTLED"]
    elif f == "overdue":
        people = [p for p in people if p["is_overdue"]]

    return {
        "people": people,
        "total_to_get": data["total_to_get"],
        "total_to_give": data["total_to_give"],
    }


@router.get("/{contact_id}")
def get_contact(contact_id: int, db: Session = Depends(get_db)):
    c = db.query(Contact).filter(Contact.id == contact_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Person not found.")
    bal = get_person_balance(db, contact_id)
    return {
        "id": c.id,
        "name": c.name,
        "phone": c.phone or "",
        "whatsapp_number": c.whatsapp_number or c.phone or "",
        "address": c.address or "",
        "cnic": c.cnic or "",
        "notes": c.notes or "",
        "opening_balance": round_money(c.opening_balance),
        "opening_type": c.opening_type,
        "is_active": c.is_active,
        "balance": bal,
    }


@router.post("", dependencies=[Depends(verify_csrf)])
def create_contact(payload: ContactCreate, db: Session = Depends(get_db)):
    name_clean = payload.name.strip()
    phone_clean = (payload.phone or "").strip()
    wa_clean = (payload.whatsapp_number or "").strip() or phone_clean

    # Duplicate check warning
    if not payload.force_duplicate:
        dup_q = db.query(Contact).filter(Contact.is_active == True)  # noqa: E712
        dup_name = dup_q.filter(Contact.name.ilike(name_clean)).first()
        dup_phone = dup_q.filter(Contact.phone == phone_clean).first() if phone_clean else None
        if dup_name or dup_phone:
            reason = f"'{dup_name.name}'" if dup_name else f"phone '{phone_clean}' ({dup_phone.name})"
            return {
                "ok": False,
                "duplicate_warning": True,
                "message": f"A person with similar {reason} already exists. Save anyway?",
            }

    c = Contact(
        name=name_clean,
        phone=phone_clean,
        whatsapp_number=wa_clean,
        address=(payload.address or "").strip(),
        cnic=(payload.cnic or "").strip(),
        notes=(payload.notes or "").strip(),
        opening_balance=round_money(payload.opening_balance),
        opening_type=payload.opening_type,
        is_active=True,
    )
    db.add(c)
    db.flush()
    write_audit_log(
        db,
        "CREATE",
        "contacts",
        c.id,
        new_value={"name": c.name, "phone": c.phone, "opening_balance": c.opening_balance, "opening_type": c.opening_type},
    )
    db.commit()
    db.refresh(c)
    return {"ok": True, "id": c.id, "name": c.name}


@router.put("/{contact_id}", dependencies=[Depends(verify_csrf)])
def update_contact(contact_id: int, payload: ContactUpdate, db: Session = Depends(get_db)):
    c = db.query(Contact).filter(Contact.id == contact_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Person not found.")
    old = {
        "name": c.name,
        "phone": c.phone,
        "address": c.address,
        "opening_balance": c.opening_balance,
        "opening_type": c.opening_type,
        "is_active": c.is_active,
    }
    if payload.name is not None:
        c.name = payload.name.strip()
    if payload.phone is not None:
        c.phone = payload.phone.strip()
    if payload.whatsapp_number is not None:
        c.whatsapp_number = payload.whatsapp_number.strip()
    if payload.address is not None:
        c.address = payload.address.strip()
    if payload.cnic is not None:
        c.cnic = payload.cnic.strip()
    if payload.notes is not None:
        c.notes = payload.notes.strip()
    if payload.opening_balance is not None:
        c.opening_balance = round_money(payload.opening_balance)
    if payload.opening_type is not None:
        c.opening_type = payload.opening_type
    if payload.is_active is not None:
        c.is_active = payload.is_active

    write_audit_log(
        db,
        "UPDATE",
        "contacts",
        c.id,
        old_value=old,
        new_value={"name": c.name, "phone": c.phone, "opening_balance": c.opening_balance, "opening_type": c.opening_type, "is_active": c.is_active},
    )
    db.commit()
    return {"ok": True, "id": c.id}


@router.delete("/{contact_id}", dependencies=[Depends(verify_csrf)])
def delete_contact(contact_id: int, db: Session = Depends(get_db)):
    c = db.query(Contact).filter(Contact.id == contact_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Person not found.")
    has_entries = db.query(KhataEntry).filter(KhataEntry.contact_id == contact_id).count() > 0
    if has_entries:
        c.is_active = False
        write_audit_log(db, "DEACTIVATE", "contacts", c.id, old_value={"name": c.name, "is_active": True}, new_value={"is_active": False})
        db.commit()
        return {"ok": True, "soft_deleted": True, "message": "Person has ledger history, so they were deactivated."}
    write_audit_log(db, "DELETE", "contacts", c.id, old_value={"name": c.name})
    from app.services.supabase_sync import queue_remote_delete
    queue_remote_delete(db, "contacts", c.sync_id)
    db.delete(c)
    db.commit()
    return {"ok": True, "soft_deleted": False, "message": "Person deleted."}
