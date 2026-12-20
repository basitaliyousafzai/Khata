import json
import os
import secrets
from pathlib import Path
from typing import Any, Dict, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config.json"

DEFAULT_CONFIG: Dict[str, Any] = {
    "data_dir": r"D:\KhataData",
    "backup_dir": r"D:\KhataData\backups",
    "second_backup_dir": "",
    "port": 8000,
    "host": "127.0.0.1",
    "allow_lan": False,
    "currency": "PKR",
    "date_format": "DD-MM-YYYY",
    "auto_logout_minutes": 15,
    "session_secret": "",
}


def resolve_default_data_dir(
    app_dir: Path | None = None,
    d_drive_exists: bool | None = None,
) -> Tuple[Path, bool, str]:
    """Resolve database data folder according to the D: drive rule.

    Returns (data_dir, using_fallback, warning_message).
    1. If the app folder is on D:\\, use D:\\KhataData.
    2. Else, if D:\\ exists on this computer, still use D:\\KhataData.
    3. Else, fall back to <app folder>\\data and warn user.
    """
    app_path = Path(app_dir) if app_dir is not None else BASE_DIR
    drive_str = str(app_path.drive).upper()

    if d_drive_exists is None:
        d_exists = Path("D:\\").exists()
    else:
        d_exists = d_drive_exists

    if drive_str == "D:" and d_exists:
        return Path(r"D:\KhataData"), False, ""
    if d_exists:
        return Path(r"D:\KhataData"), False, ""
    fallback = app_path / "data"
    return fallback, True, "D: drive not found. Using local folder."


def ensure_dirs(cfg: Dict[str, Any]) -> Tuple[bool, str]:
    """Create configured data, backup, and receipts folders if missing."""
    try:
        data_dir = Path(cfg["data_dir"])
        backup_dir = Path(cfg["backup_dir"])
        data_dir.mkdir(parents=True, exist_ok=True)
        backup_dir.mkdir(parents=True, exist_ok=True)
        (data_dir / "receipts").mkdir(parents=True, exist_ok=True)
        second = (cfg.get("second_backup_dir") or "").strip()
        if second:
            Path(second).mkdir(parents=True, exist_ok=True)
        return True, ""
    except Exception as exc:
        return False, str(exc)


def load_config() -> Dict[str, Any]:
    """Load config.json, creating it automatically on first run."""
    default_dir, using_fallback, _ = resolve_default_data_dir()
    cfg = dict(DEFAULT_CONFIG)
    cfg["data_dir"] = str(default_dir)
    cfg["backup_dir"] = str(default_dir / "backups")

    changed = False
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception:
            changed = True
    else:
        changed = True

    if not cfg.get("session_secret"):
        cfg["session_secret"] = secrets.token_hex(32)
        changed = True

    # If configured data_dir is on D: but D: no longer exists, fall back safely
    configured_drive = Path(cfg["data_dir"]).drive.upper()
    if configured_drive == "D:" and not Path("D:\\").exists():
        fallback = BASE_DIR / "data"
        cfg["data_dir"] = str(fallback)
        cfg["backup_dir"] = str(fallback / "backups")
        changed = True

    if changed:
        save_config(cfg)

    ensure_dirs(cfg)
    return cfg


def save_config(cfg: Dict[str, Any]) -> None:
    """Persist configuration to config.json."""
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


def get_storage_status() -> Dict[str, Any]:
    """Return current storage paths and whether D: fallback warning applies."""
    cfg = load_config()
    data_dir = Path(cfg["data_dir"])
    backup_dir = Path(cfg["backup_dir"])
    db_path = data_dir / "khata.db"
    d_exists = Path("D:\\").exists()
    using_fallback = not d_exists or (data_dir.drive.upper() != "D:" and not d_exists)
    warning = "D: drive not found. Using local folder." if not d_exists else ""
    return {
        "data_dir": str(data_dir),
        "backup_dir": str(backup_dir),
        "second_backup_dir": cfg.get("second_backup_dir", ""),
        "db_path": str(db_path),
        "receipts_dir": str(data_dir / "receipts"),
        "log_path": str(data_dir / "khata.log"),
        "d_drive_exists": d_exists,
        "using_fallback": using_fallback,
        "warning": warning,
    }


def get_db_path() -> Path:
    cfg = load_config()
    return Path(cfg["data_dir"]) / "khata.db"


def get_receipts_dir() -> Path:
    cfg = load_config()
    p = Path(cfg["data_dir"]) / "receipts"
    p.mkdir(parents=True, exist_ok=True)
    return p


def get_log_path() -> Path:
    cfg = load_config()
    p = Path(cfg["data_dir"])
    p.mkdir(parents=True, exist_ok=True)
    return p / "khata.log"


def get_env_override_db() -> str | None:
    """Optional env override used only by automated tests."""
    return os.environ.get("KHATA_TEST_DB_PATH")
