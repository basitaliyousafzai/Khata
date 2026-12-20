import sqlite3
from datetime import datetime, date
from pathlib import Path
from typing import Tuple, Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker, Session

from app.config import get_db_path, get_env_override_db

Base = declarative_base()

_engine = None
_SessionLocal = None
_current_db_path: str | None = None


def _configure_sqlite_pragmas(dbapi_conn, connection_record):
    cursor = dbapi_conn.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA busy_timeout=5000;")
    finally:
        cursor.close()


def _resolve_active_db_path() -> Path:
    override = get_env_override_db()
    if override:
        p = Path(override)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    p = get_db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def init_engine(db_path: Path | str | None = None):
    global _engine, _SessionLocal, _current_db_path
    target = Path(db_path) if db_path is not None else _resolve_active_db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    if _engine is not None:
        _engine.dispose()
    url = f"sqlite:///{target.as_posix()}"
    _engine = create_engine(
        url,
        connect_args={"check_same_thread": False},
        future=True,
    )
    event.listen(_engine, "connect", _configure_sqlite_pragmas)
    _SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=_engine)
    _current_db_path = str(target)
    return _engine


def get_engine():
    global _engine
    if _engine is None:
        init_engine()
    return _engine


def get_current_db_path() -> Path:
    if _current_db_path:
        return Path(_current_db_path)
    return _resolve_active_db_path()


def get_session_factory():
    global _SessionLocal
    if _SessionLocal is None:
        init_engine()
    return _SessionLocal


def get_db() -> Generator[Session, None, None]:
    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_db_accessible(db_path: Path | None = None) -> Tuple[bool, str]:
    """Verify the SQLite database file and directory are readable and writable."""
    target = Path(db_path) if db_path is not None else _resolve_active_db_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(target), timeout=5)
        cur = conn.cursor()
        cur.execute("CREATE TABLE IF NOT EXISTS _health_check (id INTEGER PRIMARY KEY);")
        cur.execute("INSERT OR REPLACE INTO _health_check (id) VALUES (1);")
        cur.execute("SELECT id FROM _health_check WHERE id = 1;")
        cur.fetchone()
        conn.commit()
        cur.execute("DROP TABLE IF EXISTS _health_check;")
        conn.commit()
        conn.close()
        return True, ""
    except Exception as exc:
        return (
            False,
            f"Cannot read or write database at '{target}'. "
            f"Check drive availability and folder permissions. Details: {exc}",
        )


DEFAULT_ACCOUNTS = [
    {"name": "Cash", "type": "cash", "account_number": "", "opening_balance": 0.0},
    {"name": "Bank", "type": "bank", "account_number": "", "opening_balance": 0.0},
    {"name": "JazzCash", "type": "wallet", "account_number": "", "opening_balance": 0.0},
    {"name": "Easypaisa", "type": "wallet", "account_number": "", "opening_balance": 0.0},
]

DEFAULT_EXPENSE_CATEGORIES = [
    ("Food", "utensils"),
    ("Rent", "home"),
    ("Utilities", "zap"),
    ("Transport", "car"),
    ("Fuel", "fuel"),
    ("Mobile/Internet", "wifi"),
    ("Medical", "heart-pulse"),
    ("Education", "book-open"),
    ("Shopping", "shopping-bag"),
    ("Family", "users"),
    ("Entertainment", "film"),
    ("Salary Paid", "wallet"),
    ("Business Expense", "briefcase"),
    ("Other", "tag"),
]

DEFAULT_INCOME_CATEGORIES = [
    ("Salary", "banknote"),
    ("Business", "briefcase"),
    ("Sale", "shopping-cart"),
    ("Gift", "gift"),
    ("Refund", "rotate-ccw"),
    ("Other", "tag"),
]

DEFAULT_SETTINGS = {
    "business_name": "My Khata",
    "business_phone": "",
    "business_address": "",
    "currency": "PKR",
    "currency_symbol": "Rs.",
    "number_format": "south_asian",  # south_asian (1,25,000) or standard (125,000)
    "date_format": "DD-MM-YYYY",
    "auto_logout_minutes": "15",
    "backup_time": "21:00",
    "backup_keep_count": "30",
    "backup_auto_enabled": "1",
    "backup_encrypt_enabled": "0",
    "backup_zip_password": "",
    "supabase_url": "https://cbkkhiqdevczditbyihm.supabase.co",
    "supabase_key": "sb_publishable_0iJYyBGKgHtEKIynmkFdPg_XWgs3EIX",
    "supabase_last_sync": "",
    "whatsapp_template_reminder": (
        "Assalam o Alaikum {name},\n"
        "Your pending balance with me as of {date} is Rs. {amount}.\n"
        "{due_text}\n"
        "Please arrange the payment. Statement is attached.\n"
        "Thank you."
    ),
    "whatsapp_template_received": (
        "Dear {name}, I received Rs. {amount} on {date} via {account}. "
        "Your remaining balance is Rs. {balance}. Thank you."
    ),
    "whatsapp_template_given": (
        "Dear {name}, I paid you Rs. {amount} on {date} via {account}. "
        "Remaining balance: Rs. {balance}."
    ),
}


def init_db(db_path: Path | str | None = None) -> None:
    """Create tables and seed default data idempotently."""
    from app import models  # noqa: F401

    engine = init_engine(db_path) if db_path is not None else get_engine()
    Base.metadata.create_all(bind=engine)

    # Safe schema migration: ensure sync_id column exists on older DBs
    with engine.begin() as conn:
        for tbl in ("accounts", "categories", "contacts", "transactions", "khata_entries"):
            cols = [r[1] for r in conn.exec_driver_sql(f"PRAGMA table_info({tbl})").fetchall()]
            if "sync_id" not in cols:
                conn.exec_driver_sql(f"ALTER TABLE {tbl} ADD COLUMN sync_id VARCHAR(80)")

    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        # Seed default accounts if none exist
        if db.query(models.Account).count() == 0:
            today = date.today()
            for acc in DEFAULT_ACCOUNTS:
                db.add(
                    models.Account(
                        name=acc["name"],
                        type=acc["type"],
                        account_number=acc["account_number"],
                        opening_balance=acc["opening_balance"],
                        opening_date=today,
                        is_active=True,
                        created_at=datetime.utcnow(),
                    )
                )

        # Seed default categories if none exist
        if db.query(models.Category).count() == 0:
            for name, icon in DEFAULT_EXPENSE_CATEGORIES:
                db.add(models.Category(name=name, type="expense", icon=icon, is_active=True))
            for name, icon in DEFAULT_INCOME_CATEGORIES:
                db.add(models.Category(name=name, type="income", icon=icon, is_active=True))

        # Seed default settings keys that are missing
        existing_keys = {s.key for s in db.query(models.Setting).all()}
        for k, v in DEFAULT_SETTINGS.items():
            if k not in existing_keys:
                db.add(models.Setting(key=k, value=v))

        db.commit()
    finally:
        db.close()
