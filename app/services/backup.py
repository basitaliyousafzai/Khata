"""Backup, integrity check, second-location sync, encrypted ZIP, and restore service."""
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.config import load_config
from app.database import get_current_db_path, init_db
from app.models import BackupLog, Setting

try:
    import pyzipper

    HAS_PYZIPPER = True
except Exception:
    HAS_PYZIPPER = False


def run_integrity_check(db_path: Path | str) -> Tuple[bool, str]:
    """Run SQLite PRAGMA integrity_check on the specified DB file."""
    p = Path(db_path)
    if not p.exists():
        return False, "File does not exist"
    try:
        conn = sqlite3.connect(str(p), timeout=10)
        cur = conn.cursor()
        cur.execute("PRAGMA integrity_check;")
        result = cur.fetchone()
        conn.close()
        ok = bool(result and str(result[0]).lower() == "ok")
        return ok, str(result[0]) if result else "empty result"
    except Exception as exc:
        return False, str(exc)


def _sqlite_online_backup(src: Path, dest: Path) -> None:
    """Safely back up a live WAL-mode SQLite database using SQLite backup API."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect(str(src), timeout=15)
    dest_conn = sqlite3.connect(str(dest), timeout=15)
    try:
        src_conn.backup(dest_conn)
        dest_conn.commit()
    finally:
        dest_conn.close()
        src_conn.close()


def _create_encrypted_zip(db_file: Path, zip_path: Path, password: str) -> None:
    if not HAS_PYZIPPER:
        raise RuntimeError("pyzipper is not installed; cannot create encrypted backup ZIP.")
    with pyzipper.AESZipFile(
        str(zip_path),
        "w",
        compression=pyzipper.ZIP_LZMA,
        encryption=pyzipper.WZ_AES,
    ) as zf:
        zf.setpassword(password.encode("utf-8"))
        zf.write(str(db_file), arcname=db_file.name)


def _extract_db_from_zip(zip_path: Path, target_dir: Path, password: str = "") -> Path:
    if HAS_PYZIPPER:
        zf_cls = pyzipper.AESZipFile
    else:
        import zipfile

        zf_cls = zipfile.ZipFile
    with zf_cls(str(zip_path), "r") as zf:
        if password:
            zf.setpassword(password.encode("utf-8"))
        names = [n for n in zf.namelist() if n.endswith(".db")]
        if not names:
            raise ValueError("ZIP file does not contain a .db database file.")
        extracted = zf.extract(names[0], path=str(target_dir))
        return Path(extracted)


def create_backup(
    db: Session | None,
    backup_type: str = "manual",
    backup_dir_override: Path | None = None,
    second_dir_override: Path | None = None,
    encrypt: bool | None = None,
    zip_password: str | None = None,
) -> Dict[str, Any]:
    """Create a verified SQLite backup and optionally mirror to a second location."""
    cfg = load_config()
    src_db = get_current_db_path()
    backup_dir = Path(backup_dir_override) if backup_dir_override else Path(cfg["backup_dir"])
    backup_dir.mkdir(parents=True, exist_ok=True)

    # Check setting overrides from DB
    keep_count = 30
    use_encrypt = bool(encrypt) if encrypt is not None else False
    enc_pw = zip_password or ""
    if db is not None:
        s_map = {s.key: s.value for s in db.query(Setting).all()}
        try:
            keep_count = max(1, int(s_map.get("backup_keep_count", "30")))
        except ValueError:
            keep_count = 30
        if encrypt is None and s_map.get("backup_encrypt_enabled") == "1":
            use_encrypt = True
            enc_pw = enc_pw or s_map.get("backup_zip_password", "")

    # Pre-backup integrity check
    pre_ok, pre_msg = run_integrity_check(src_db)

    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    prefix = "khata_pre_restore_" if backup_type == "pre_restore" else "khata_backup_"
    db_file_name = f"{prefix}{stamp}.db"
    dest_db = backup_dir / db_file_name

    _sqlite_online_backup(src_db, dest_db)
    post_ok, post_msg = run_integrity_check(dest_db)

    final_path = dest_db
    final_name = db_file_name
    if use_encrypt and enc_pw and backup_type != "pre_restore":
        zip_name = f"{prefix}{stamp}.zip"
        zip_path = backup_dir / zip_name
        _create_encrypted_zip(dest_db, zip_path, enc_pw)
        dest_db.unlink(missing_ok=True)
        final_path = zip_path
        final_name = zip_name

    # Second backup location mirror
    second_copy = ""
    second_dir_str = str(second_dir_override) if second_dir_override else (cfg.get("second_backup_dir") or "").strip()
    if second_dir_str:
        try:
            sd = Path(second_dir_str)
            sd.mkdir(parents=True, exist_ok=True)
            second_dest = sd / final_name
            shutil.copy2(str(final_path), str(second_dest))
            second_copy = str(second_dest)
        except Exception as exc:
            second_copy = f"ERROR: {exc}"

    size_bytes = final_path.stat().st_size if final_path.exists() else 0
    integrity_ok = bool(pre_ok and post_ok)

    log_id = None
    if db is not None:
        entry = BackupLog(
            file_name=final_name,
            file_path=str(final_path),
            type=backup_type,
            size_bytes=size_bytes,
            integrity_ok=integrity_ok,
            second_copy_path=second_copy,
            created_at=datetime.utcnow(),
        )
        db.add(entry)
        db.commit()
        db.refresh(entry)
        log_id = entry.id

        # Keep only the most recent N auto/manual backups (keep pre_restore briefly too)
        if backup_type == "auto":
            prune_old_backups(db, keep_count)

    return {
        "id": log_id,
        "file_name": final_name,
        "file_path": str(final_path),
        "type": backup_type,
        "size_bytes": size_bytes,
        "pre_integrity_ok": pre_ok,
        "pre_integrity_msg": pre_msg,
        "post_integrity_ok": post_ok,
        "post_integrity_msg": post_msg,
        "integrity_ok": integrity_ok,
        "second_copy_path": second_copy,
    }


def prune_old_backups(db: Session, keep_count: int = 30) -> int:
    logs = (
        db.query(BackupLog)
        .filter(BackupLog.type == "auto")
        .order_by(BackupLog.created_at.desc())
        .all()
    )
    removed = 0
    for old in logs[keep_count:]:
        try:
            Path(old.file_path).unlink(missing_ok=True)
        except Exception:
            pass
        db.delete(old)
        removed += 1
    if removed:
        db.commit()
    return removed


def restore_from_backup(
    db: Session,
    backup_file: Path | str,
    zip_password: str = "",
) -> Dict[str, Any]:
    """Safely restore SQLite DB from a backup file (.db or .zip).

    1. Creates a pre_restore safety backup of current database.
    2. Extracts if ZIP and runs PRAGMA integrity_check on the backup.
    3. Replaces the live DB file (removing stale WAL/SHM files).
    4. Reinitializes SQLAlchemy engine and ensures schema exists.
    """
    bpath = Path(backup_file)
    if not bpath.exists():
        raise FileNotFoundError(f"Backup file not found: {bpath}")

    temp_dir = None
    try:
        candidate_db = bpath
        if bpath.suffix.lower() == ".zip":
            temp_dir = Path(tempfile.mkdtemp(prefix="khata_restore_"))
            candidate_db = _extract_db_from_zip(bpath, temp_dir, password=zip_password)

        ok, msg = run_integrity_check(candidate_db)
        if not ok:
            raise ValueError(f"Backup file failed integrity check: {msg}")

        # Safety backup of current database BEFORE touching it
        safety = create_backup(db, backup_type="pre_restore")

        # Close active SQLAlchemy session & dispose engine
        live_db = get_current_db_path()
        db.close()

        from app.database import _engine

        if _engine is not None:
            _engine.dispose()

        # Remove WAL/SHM sidecar files before replacing DB
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(live_db) + suffix)
            if sidecar.exists():
                sidecar.unlink(missing_ok=True)

        shutil.copy2(str(candidate_db), str(live_db))

        post_ok, post_msg = run_integrity_check(live_db)
        if not post_ok:
            # Roll back from safety backup!
            shutil.copy2(safety["file_path"], str(live_db))
            init_db(live_db)
            raise RuntimeError(f"Restored DB failed integrity check ({post_msg}). Rolled back safely.")

        init_db(live_db)
        return {
            "restored": True,
            "live_db": str(live_db),
            "safety_backup": safety["file_name"],
            "safety_backup_path": safety["file_path"],
            "integrity_ok": True,
        }
    finally:
        if temp_dir and temp_dir.exists():
            shutil.rmtree(str(temp_dir), ignore_errors=True)


def needs_backup_warning(db: Session, days: int = 7) -> bool:
    last = (
        db.query(BackupLog)
        .filter(BackupLog.integrity_ok == True)  # noqa: E712
        .order_by(BackupLog.created_at.desc())
        .first()
    )
    if not last:
        return True
    return (datetime.utcnow() - last.created_at) > timedelta(days=days)
