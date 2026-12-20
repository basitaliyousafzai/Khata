import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.auth import require_auth, verify_csrf, verify_password, write_audit_log
from app.config import ensure_dirs, get_storage_status, load_config, save_config
from app.database import get_current_db_path, get_db, init_db
from app.models import (
    Account,
    AuditLog,
    Contact,
    KhataEntry,
    Reminder,
    Setting,
    Settlement,
    Transaction,
    User,
)
from app.schemas import MoveDataDirRequest, PasswordConfirmRequest, SettingsUpdateRequest
from app.services.demo_data import load_demo_data, remove_demo_data
from app.services.supabase_sync import get_supabase_config, sync_with_supabase, test_supabase_connection

router = APIRouter(prefix="/api/settings", tags=["settings"], dependencies=[Depends(require_auth)])


@router.get("")
def get_settings(db: Session = Depends(get_db)):
    cfg = load_config()
    db_settings = {s.key: s.value for s in db.query(Setting).all()}
    storage = get_storage_status()
    return {
        "settings": db_settings,
        "config": {
            "data_dir": cfg["data_dir"],
            "backup_dir": cfg["backup_dir"],
            "second_backup_dir": cfg.get("second_backup_dir", ""),
            "port": cfg.get("port", 8000),
            "host": cfg.get("host", "127.0.0.1"),
            "allow_lan": bool(cfg.get("allow_lan", False)),
            "currency": cfg.get("currency", "PKR"),
            "date_format": cfg.get("date_format", "DD-MM-YYYY"),
            "auto_logout_minutes": cfg.get("auto_logout_minutes", 15),
        },
        "storage": storage,
    }


@router.put("", dependencies=[Depends(verify_csrf)])
def update_settings(payload: SettingsUpdateRequest, db: Session = Depends(get_db)):
    cfg = load_config()
    cfg_changed = False

    db_fields = {
        "business_name": payload.business_name,
        "business_phone": payload.business_phone,
        "business_address": payload.business_address,
        "currency": payload.currency,
        "currency_symbol": payload.currency_symbol,
        "number_format": payload.number_format,
        "date_format": payload.date_format,
        "backup_time": payload.backup_time,
        "whatsapp_template_reminder": payload.whatsapp_template_reminder,
        "whatsapp_template_received": payload.whatsapp_template_received,
        "whatsapp_template_given": payload.whatsapp_template_given,
        "backup_zip_password": payload.backup_zip_password,
    }
    for k, v in db_fields.items():
        if v is not None:
            s = db.query(Setting).filter(Setting.key == k).first()
            if s:
                s.value = str(v)
            else:
                db.add(Setting(key=k, value=str(v)))

    if payload.auto_logout_minutes is not None:
        s = db.query(Setting).filter(Setting.key == "auto_logout_minutes").first()
        if s:
            s.value = str(payload.auto_logout_minutes)
        else:
            db.add(Setting(key="auto_logout_minutes", value=str(payload.auto_logout_minutes)))
        cfg["auto_logout_minutes"] = payload.auto_logout_minutes
        cfg_changed = True

    if payload.backup_keep_count is not None:
        s = db.query(Setting).filter(Setting.key == "backup_keep_count").first()
        if s:
            s.value = str(payload.backup_keep_count)
        else:
            db.add(Setting(key="backup_keep_count", value=str(payload.backup_keep_count)))

    if payload.backup_auto_enabled is not None:
        s = db.query(Setting).filter(Setting.key == "backup_auto_enabled").first()
        val = "1" if payload.backup_auto_enabled else "0"
        if s:
            s.value = val
        else:
            db.add(Setting(key="backup_auto_enabled", value=val))

    if payload.backup_encrypt_enabled is not None:
        s = db.query(Setting).filter(Setting.key == "backup_encrypt_enabled").first()
        val = "1" if payload.backup_encrypt_enabled else "0"
        if s:
            s.value = val
        else:
            db.add(Setting(key="backup_encrypt_enabled", value=val))

    if payload.allow_lan is not None:
        cfg["allow_lan"] = payload.allow_lan
        cfg["host"] = "0.0.0.0" if payload.allow_lan else "127.0.0.1"
        cfg_changed = True

    if payload.second_backup_dir is not None:
        sd = payload.second_backup_dir.strip()
        if sd:
            try:
                Path(sd).mkdir(parents=True, exist_ok=True)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Cannot create second backup folder: {exc}")
        cfg["second_backup_dir"] = sd
        cfg_changed = True

    if payload.backup_dir is not None and payload.backup_dir.strip():
        bd = payload.backup_dir.strip()
        try:
            Path(bd).mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Cannot create backup folder: {exc}")
        cfg["backup_dir"] = bd
        cfg_changed = True

    if payload.currency is not None:
        cfg["currency"] = payload.currency
        cfg_changed = True
    if payload.date_format is not None:
        cfg["date_format"] = payload.date_format
        cfg_changed = True

    if cfg_changed:
        save_config(cfg)
        ensure_dirs(cfg)

    write_audit_log(db, "UPDATE", "settings", None, new_value={"updated": True})
    db.commit()
    return {"ok": True, "message": "Settings saved."}


@router.post("/move-data-dir", dependencies=[Depends(verify_csrf)])
def move_data_dir(
    payload: MoveDataDirRequest,
    user: User = Depends(require_auth),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=403, detail="Password verification failed.")

    new_dir = Path(payload.new_data_dir.strip())
    new_backup_dir = Path(payload.new_backup_dir.strip()) if payload.new_backup_dir else (new_dir / "backups")
    try:
        new_dir.mkdir(parents=True, exist_ok=True)
        new_backup_dir.mkdir(parents=True, exist_ok=True)
        (new_dir / "receipts").mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Cannot create folder '{new_dir}': {exc}")

    old_db = get_current_db_path()
    new_db = new_dir / "khata.db"
    if payload.move_existing and old_db.exists() and old_db.resolve() != new_db.resolve():
        # Copy safely; never delete the old file automatically
        import sqlite3

        src = sqlite3.connect(str(old_db), timeout=15)
        dst = sqlite3.connect(str(new_db), timeout=15)
        try:
            src.backup(dst)
            dst.commit()
        finally:
            dst.close()
            src.close()

        # Copy receipts too
        old_rec = old_db.parent / "receipts"
        if old_rec.exists():
            shutil.copytree(str(old_rec), str(new_dir / "receipts"), dirs_exist_ok=True)

    cfg = load_config()
    cfg["data_dir"] = str(new_dir)
    cfg["backup_dir"] = str(new_backup_dir)
    save_config(cfg)

    db.close()
    init_db(new_db)
    return {
        "ok": True,
        "data_dir": str(new_dir),
        "db_path": str(new_db),
        "message": f"Data folder updated to {new_dir}. Original file was kept untouched for safety.",
    }


@router.get("/audit-log")
def get_audit_log(limit: int = Query(150, ge=1, le=1000), db: Session = Depends(get_db)):
    logs = db.query(AuditLog).order_by(AuditLog.timestamp.desc()).limit(limit).all()
    return [
        {
            "id": l.id,
            "action": l.action,
            "table_name": l.table_name,
            "record_id": l.record_id,
            "old_value": l.old_value or "",
            "new_value": l.new_value or "",
            "timestamp": l.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
        }
        for l in logs
    ]


@router.post("/demo/load", dependencies=[Depends(verify_csrf)])
def api_load_demo(db: Session = Depends(get_db)):
    res = load_demo_data(db)
    if res.get("already_loaded"):
        return {"ok": True, "message": "Demo data is already loaded.", "stats": res}
    write_audit_log(db, "CREATE", "demo_data", None, new_value=res)
    db.commit()
    return {"ok": True, "message": "Demo data loaded successfully!", "stats": res}


@router.post("/demo/remove", dependencies=[Depends(verify_csrf)])
def api_remove_demo(db: Session = Depends(get_db)):
    res = remove_demo_data(db)
    write_audit_log(db, "DELETE", "demo_data", None, new_value=res)
    db.commit()
    return {"ok": True, "message": "Demo data removed.", "stats": res}


@router.post("/delete-all-data", dependencies=[Depends(verify_csrf)])
def delete_all_data(
    payload: PasswordConfirmRequest,
    user: User = Depends(require_auth),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=403, detail="Password verification failed.")
    # Create a safety backup before clearing!
    from app.services.backup import create_backup

    safety = create_backup(db, backup_type="pre_restore")
    db.query(Settlement).delete(synchronize_session=False)
    db.query(Reminder).delete(synchronize_session=False)
    db.query(KhataEntry).delete(synchronize_session=False)
    db.query(Transaction).delete(synchronize_session=False)
    db.query(Contact).delete(synchronize_session=False)
    for acc in db.query(Account).all():
        acc.opening_balance = 0.0
    write_audit_log(db, "DELETE_ALL", "database", None, new_value={"safety_backup": safety["file_name"]})
    db.commit()
    return {"ok": True, "message": f"All ledger data cleared. Safety backup saved as {safety['file_name']}."}


@router.get("/supabase")
def get_supabase_info(db: Session = Depends(get_db)):
    return get_supabase_config(db)


@router.post("/supabase/test", dependencies=[Depends(verify_csrf)])
def test_supabase(db: Session = Depends(get_db)):
    cfg = get_supabase_config(db)
    ok, msg = test_supabase_connection(cfg["url"], cfg["key"])
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg}


@router.post("/supabase/sync", dependencies=[Depends(verify_csrf)])
def run_supabase_sync(db: Session = Depends(get_db)):
    try:
        res = sync_with_supabase(db)
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
