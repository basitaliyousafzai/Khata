import shutil
import tempfile
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.auth import clear_all_sessions, require_auth, verify_csrf, verify_password, write_audit_log
from app.config import load_config
from app.database import get_current_db_path, get_db
from app.models import BackupLog, User
from app.schemas import PasswordConfirmRequest
from app.services.backup import (
    create_backup,
    needs_backup_warning,
    restore_from_backup,
    run_integrity_check,
)
from app.services.export import export_full_database_excel

router = APIRouter(prefix="/api/backup", tags=["backup"], dependencies=[Depends(require_auth)])


@router.get("/list")
def list_backups(db: Session = Depends(get_db)):
    cfg = load_config()
    logs = db.query(BackupLog).order_by(BackupLog.created_at.desc()).all()
    items = []
    for b in logs:
        exists = Path(b.file_path).exists()
        items.append(
            {
                "id": b.id,
                "file_name": b.file_name,
                "file_path": b.file_path,
                "type": b.type,
                "size_bytes": b.size_bytes,
                "integrity_ok": b.integrity_ok,
                "second_copy_path": b.second_copy_path or "",
                "exists": exists,
                "created_at": b.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            }
        )
    db_ok, db_msg = run_integrity_check(get_current_db_path())
    return {
        "backups": items,
        "backup_dir": cfg["backup_dir"],
        "second_backup_dir": cfg.get("second_backup_dir", ""),
        "needs_warning": needs_backup_warning(db, days=7),
        "live_db_integrity_ok": db_ok,
        "live_db_integrity_msg": db_msg,
    }


@router.post("/create", dependencies=[Depends(verify_csrf)])
def trigger_manual_backup(db: Session = Depends(get_db)):
    try:
        result = create_backup(db, backup_type="manual")
        write_audit_log(db, "BACKUP", "backups_log", result["id"], new_value={"file_name": result["file_name"], "integrity_ok": result["integrity_ok"]})
        db.commit()
        return {"ok": True, "backup": result}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Backup failed: {exc}")


@router.get("/{backup_id}/download")
def download_backup(backup_id: int, db: Session = Depends(get_db)):
    b = db.query(BackupLog).filter(BackupLog.id == backup_id).first()
    if not b or not Path(b.file_path).exists():
        raise HTTPException(status_code=404, detail="Backup file not found on disk.")
    return FileResponse(str(b.file_path), filename=b.file_name)


@router.delete("/{backup_id}", dependencies=[Depends(verify_csrf)])
def delete_backup(backup_id: int, db: Session = Depends(get_db)):
    b = db.query(BackupLog).filter(BackupLog.id == backup_id).first()
    if not b:
        raise HTTPException(status_code=404, detail="Backup record not found.")
    try:
        Path(b.file_path).unlink(missing_ok=True)
    except Exception:
        pass
    write_audit_log(db, "DELETE", "backups_log", b.id, old_value={"file_name": b.file_name})
    db.delete(b)
    db.commit()
    return {"ok": True}


@router.post("/{backup_id}/restore", dependencies=[Depends(verify_csrf)])
def restore_by_id(
    backup_id: int,
    payload: PasswordConfirmRequest,
    zip_password: str = "",
    user: User = Depends(require_auth),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=403, detail="Password verification failed.")
    b = db.query(BackupLog).filter(BackupLog.id == backup_id).first()
    if not b or not Path(b.file_path).exists():
        raise HTTPException(status_code=404, detail="Backup file not found.")
    try:
        res = restore_from_backup(db, b.file_path, zip_password=zip_password)
        clear_all_sessions()
        return {"ok": True, "result": res, "message": "Database restored safely! Please log in again."}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/restore-upload", dependencies=[Depends(verify_csrf)])
def restore_from_upload(
    password: str = Form(...),
    zip_password: str = Form(""),
    file: UploadFile = File(...),
    user: User = Depends(require_auth),
    db: Session = Depends(get_db),
):
    if not verify_password(password, user.password_hash):
        raise HTTPException(status_code=403, detail="Password verification failed.")
    suffix = Path(file.filename or "backup.db").suffix.lower()
    if suffix not in (".db", ".zip"):
        raise HTTPException(status_code=400, detail="Only .db or .zip backup files are accepted.")

    tmp_dir = Path(tempfile.mkdtemp(prefix="khata_upload_"))
    tmp_file = tmp_dir / f"uploaded{suffix}"
    try:
        with open(tmp_file, "wb") as out:
            shutil.copyfileobj(file.file, out)
        res = restore_from_backup(db, tmp_file, zip_password=zip_password)
        clear_all_sessions()
        return {"ok": True, "result": res, "message": "Database restored safely! Please log in again."}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        shutil.rmtree(str(tmp_dir), ignore_errors=True)


@router.get("/export-all-excel")
def export_all_excel(db: Session = Depends(get_db)):
    content = export_full_database_excel(db)
    fname = f"khata_full_export_{date.today().isoformat()}.xlsx"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
