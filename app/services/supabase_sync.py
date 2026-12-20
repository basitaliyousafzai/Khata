"""Two-way Supabase sync service for the PC Web App (shares the exact same tables as Android Mobile)."""
from datetime import date, datetime, timezone
import json
from typing import Any, Dict, List, Tuple
import uuid

import httpx
from sqlalchemy.orm import Session

from app.models import Account, Category, Contact, KhataEntry, Setting, Transaction

DEFAULT_SUPABASE_URL = "https://cbkkhiqdevczditbyihm.supabase.co"
DEFAULT_SUPABASE_KEY = "sb_publishable_0iJYyBGKgHtEKIynmkFdPg_XWgs3EIX"


def get_supabase_config(db: Session) -> Dict[str, str]:
    s_map = {s.key: s.value for s in db.query(Setting).all()}
    return {
        "url": (s_map.get("supabase_url") or DEFAULT_SUPABASE_URL).strip().rstrip("/"),
        "key": (s_map.get("supabase_key") or DEFAULT_SUPABASE_KEY).strip(),
        "last_sync": (s_map.get("supabase_last_sync") or "").strip(),
    }


def _headers(key: str) -> Dict[str, str]:
    return {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }


def test_supabase_connection(url: str, key: str) -> Tuple[bool, str]:
    clean_url = url.strip().rstrip("/")
    try:
        r = httpx.get(
            f"{clean_url}/rest/v1/accounts?select=id&limit=1",
            headers=_headers(key.strip()),
            timeout=10.0,
        )
        if r.status_code in (200, 206):
            return True, "Connected to Supabase successfully!"
        return False, f"HTTP {r.status_code}: {r.text}"
    except Exception as exc:
        return False, str(exc)


def _ensure_sync_id(obj, prefix: str) -> str:
    if not obj.sync_id:
        obj.sync_id = f"{prefix}-{uuid.uuid4().hex[:12]}"
    return obj.sync_id


def queue_remote_delete(db: Session, table: str, sync_id: str | None) -> None:
    """Queue a hard-deleted record's sync_id so it is also deleted/marked deleted on Supabase."""
    if not sync_id:
        return
    s = db.query(Setting).filter(Setting.key == "supabase_pending_deletes").first()
    items = []
    if s and s.value:
        try:
            items = json.loads(s.value)
        except Exception:
            items = []
    items.append({"table": table, "id": sync_id})
    if s:
        s.value = json.dumps(items)
    else:
        db.add(Setting(key="supabase_pending_deletes", value=json.dumps(items)))


def _flush_pending_deletes(client: httpx.Client, url: str, key: str, db: Session) -> int:
    s = db.query(Setting).filter(Setting.key == "supabase_pending_deletes").first()
    if not s or not s.value:
        return 0
    try:
        items = json.loads(s.value)
    except Exception:
        items = []
    if not items:
        return 0
    count = 0
    for item in items:
        tbl = item.get("table")
        rid = item.get("id")
        if tbl and rid:
            client.delete(f"{url}/rest/v1/{tbl}?id=eq.{rid}", headers=_headers(key))
            count += 1
    s.value = "[]"
    return count


def _upsert_remote(client: httpx.Client, url: str, key: str, table: str, rows: List[Dict[str, Any]]) -> None:
    if not rows:
        return
    r = client.post(
        f"{url}/rest/v1/{table}?on_conflict=id",
        headers=_headers(key),
        json=rows,
    )
    if r.status_code not in (200, 201, 204):
        raise RuntimeError(f"Push {table} failed ({r.status_code}): {r.text}")


def _fetch_remote(client: httpx.Client, url: str, key: str, table: str) -> List[Dict[str, Any]]:
    r = client.get(
        f"{url}/rest/v1/{table}?select=*&order=updated_at.asc",
        headers=_headers(key),
    )
    if r.status_code not in (200, 206):
        raise RuntimeError(f"Pull {table} failed ({r.status_code}): {r.text}")
    return r.json()


def sync_with_supabase(db: Session) -> Dict[str, Any]:
    """Push all local records to Supabase and pull any remote records into local SQLite."""
    cfg = get_supabase_config(db)
    url, key = cfg["url"], cfg["key"]
    if not url or not key:
        return {"ok": False, "message": "Supabase URL & Key are not configured."}

    pushed = 0
    pulled = 0

    with httpx.Client(timeout=20.0) as client:
        # 0. Flush any hard-deletes queued from local
        _flush_pending_deletes(client, url, key, db)

        # 1. Accounts
        acc_rows = []
        acc_by_sync: Dict[str, Account] = {}
        for a in db.query(Account).all():
            sid = _ensure_sync_id(a, "acc")
            acc_by_sync[sid] = a
            acc_rows.append(
                {
                    "id": sid,
                    "name": a.name,
                    "type": a.type,
                    "account_number": a.account_number or "",
                    "opening_balance": float(a.opening_balance or 0),
                    "is_active": bool(a.is_active),
                    "is_deleted": False,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
            )
        db.flush()
        _upsert_remote(client, url, key, "accounts", acc_rows)
        pushed += len(acc_rows)

        for r in _fetch_remote(client, url, key, "accounts"):
            if r["id"] not in acc_by_sync:
                existing_name = db.query(Account).filter(Account.name == r["name"]).first()
                if existing_name:
                    existing_name.sync_id = r["id"]
                    acc_by_sync[r["id"]] = existing_name
                else:
                    na = Account(
                        name=r["name"],
                        type=r.get("type", "cash"),
                        account_number=r.get("account_number", ""),
                        opening_balance=float(r.get("opening_balance", 0)),
                        opening_date=date.today(),
                        is_active=bool(r.get("is_active", True)),
                        sync_id=r["id"],
                    )
                    db.add(na)
                    db.flush()
                    acc_by_sync[r["id"]] = na
                    pulled += 1

        # 2. Categories
        cat_rows = []
        cat_by_sync: Dict[str, Category] = {}
        for c in db.query(Category).all():
            sid = _ensure_sync_id(c, "cat")
            cat_by_sync[sid] = c
            cat_rows.append(
                {
                    "id": sid,
                    "name": c.name,
                    "type": c.type,
                    "is_active": bool(c.is_active),
                    "is_deleted": False,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
            )
        db.flush()
        _upsert_remote(client, url, key, "categories", cat_rows)
        pushed += len(cat_rows)

        for r in _fetch_remote(client, url, key, "categories"):
            if r["id"] not in cat_by_sync:
                existing_cat = db.query(Category).filter(Category.name == r["name"], Category.type == r["type"]).first()
                if existing_cat:
                    existing_cat.sync_id = r["id"]
                    cat_by_sync[r["id"]] = existing_cat
                else:
                    nc = Category(
                        name=r["name"],
                        type=r.get("type", "expense"),
                        is_active=bool(r.get("is_active", True)),
                        sync_id=r["id"],
                    )
                    db.add(nc)
                    db.flush()
                    cat_by_sync[r["id"]] = nc
                    pulled += 1

        # 3. Contacts
        con_rows = []
        con_by_sync: Dict[str, Contact] = {}
        for c in db.query(Contact).all():
            sid = _ensure_sync_id(c, "con")
            con_by_sync[sid] = c
            con_rows.append(
                {
                    "id": sid,
                    "name": c.name,
                    "phone": c.phone or "",
                    "whatsapp_number": c.whatsapp_number or "",
                    "address": c.address or "",
                    "notes": c.notes or "",
                    "opening_balance": float(c.opening_balance or 0),
                    "opening_type": c.opening_type or "TO_GET",
                    "is_active": bool(c.is_active),
                    "is_deleted": not bool(c.is_active),
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
            )
        db.flush()
        _upsert_remote(client, url, key, "contacts", con_rows)
        pushed += len(con_rows)

        for r in _fetch_remote(client, url, key, "contacts"):
            if r["id"] not in con_by_sync:
                nc = Contact(
                    name=r["name"],
                    phone=r.get("phone", ""),
                    whatsapp_number=r.get("whatsapp_number", ""),
                    address=r.get("address", ""),
                    notes=r.get("notes", ""),
                    opening_balance=float(r.get("opening_balance", 0)),
                    opening_type=r.get("opening_type", "TO_GET"),
                    is_active=not bool(r.get("is_deleted", False)),
                    sync_id=r["id"],
                )
                db.add(nc)
                db.flush()
                con_by_sync[r["id"]] = nc
                pulled += 1

        # 4. Transactions
        tx_rows = []
        tx_by_sync: Dict[str, Transaction] = {}
        for t in db.query(Transaction).all():
            sid = _ensure_sync_id(t, "tx")
            tx_by_sync[sid] = t
            acc_sid = t.account.sync_id if t.account else None
            to_acc_sid = t.to_account.sync_id if t.to_account else None
            cat_sid = t.category.sync_id if t.category else None
            if not acc_sid:
                continue
            tx_rows.append(
                {
                    "id": sid,
                    "date": t.date.isoformat(),
                    "type": t.type,
                    "amount": float(t.amount),
                    "account_id": acc_sid,
                    "to_account_id": to_acc_sid,
                    "category_id": cat_sid,
                    "description": t.description or "",
                    "ledger_tag": t.ledger_tag or "personal",
                    "is_deleted": bool(t.is_deleted),
                    "updated_at": (t.updated_at or datetime.utcnow()).replace(tzinfo=timezone.utc).isoformat(),
                }
            )
        db.flush()
        _upsert_remote(client, url, key, "transactions", tx_rows)
        pushed += len(tx_rows)

        for r in _fetch_remote(client, url, key, "transactions"):
            if r["id"] in tx_by_sync:
                if r.get("is_deleted") and not tx_by_sync[r["id"]].is_deleted:
                    tx_by_sync[r["id"]].is_deleted = True
                    pulled += 1
            else:
                acc = acc_by_sync.get(r.get("account_id"))
                if not acc:
                    continue
                to_acc = acc_by_sync.get(r.get("to_account_id")) if r.get("to_account_id") else None
                cat = cat_by_sync.get(r.get("category_id")) if r.get("category_id") else None
                nt = Transaction(
                    date=date.fromisoformat(str(r["date"])[:10]),
                    type=r["type"],
                    amount=float(r["amount"]),
                    account_id=acc.id,
                    to_account_id=to_acc.id if to_acc else None,
                    category_id=cat.id if cat else None,
                    description=r.get("description", ""),
                    ledger_tag=r.get("ledger_tag", "personal"),
                    is_deleted=bool(r.get("is_deleted", False)),
                    sync_id=r["id"],
                )
                db.add(nt)
                pulled += 1

        # 5. Khata Entries
        ke_rows = []
        ke_by_sync: Dict[str, KhataEntry] = {}
        for k in db.query(KhataEntry).all():
            sid = _ensure_sync_id(k, "ke")
            ke_by_sync[sid] = k
            con_sid = k.contact.sync_id if k.contact else None
            if not con_sid:
                continue
            acc_sid = k.account.sync_id if k.account else None
            ke_rows.append(
                {
                    "id": sid,
                    "contact_id": con_sid,
                    "date": k.date.isoformat(),
                    "due_date": k.due_date.isoformat() if k.due_date else None,
                    "entry_type": k.entry_type,
                    "amount": float(k.amount),
                    "account_id": acc_sid,
                    "reference_no": k.reference_no or "",
                    "description": k.description or "",
                    "is_deleted": bool(k.is_deleted),
                    "updated_at": (k.updated_at or datetime.utcnow()).replace(tzinfo=timezone.utc).isoformat(),
                }
            )
        db.flush()
        _upsert_remote(client, url, key, "khata_entries", ke_rows)
        pushed += len(ke_rows)

        for r in _fetch_remote(client, url, key, "khata_entries"):
            if r["id"] in ke_by_sync:
                if r.get("is_deleted") and not ke_by_sync[r["id"]].is_deleted:
                    ke_by_sync[r["id"]].is_deleted = True
                    pulled += 1
            else:
                con = con_by_sync.get(r.get("contact_id"))
                if not con:
                    continue
                acc = acc_by_sync.get(r.get("account_id")) if r.get("account_id") else None
                nk = KhataEntry(
                    contact_id=con.id,
                    date=date.fromisoformat(str(r["date"])[:10]),
                    due_date=date.fromisoformat(str(r["due_date"])[:10]) if r.get("due_date") else None,
                    entry_type=r["entry_type"],
                    amount=float(r["amount"]),
                    account_id=acc.id if acc else None,
                    reference_no=r.get("reference_no", ""),
                    description=r.get("description", ""),
                    is_deleted=bool(r.get("is_deleted", False)),
                    sync_id=r["id"],
                )
                db.add(nk)
                pulled += 1

    now_str = datetime.now(timezone.utc).isoformat()
    s = db.query(Setting).filter(Setting.key == "supabase_last_sync").first()
    if s:
        s.value = now_str
    else:
        db.add(Setting(key="supabase_last_sync", value=now_str))
    db.commit()

    return {
        "ok": True,
        "pushed": pushed,
        "pulled": pulled,
        "last_sync": now_str,
        "message": f"Synced with Supabase! Pushed {pushed}, pulled {pulled} new record(s).",
    }
