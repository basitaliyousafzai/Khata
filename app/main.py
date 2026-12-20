"""Main FastAPI application entry point for Khata App."""
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.auth import get_current_user_optional, is_setup_complete
from app.config import get_log_path, get_storage_status, load_config
from app.database import check_db_accessible, get_db, get_session_factory, init_db
from app.models import Setting
from app.routers import (
    accounts,
    auth as auth_router,
    backup as backup_router,
    contacts,
    dashboard,
    khata,
    reports,
    settings as settings_router,
    transactions,
)
from app.services.backup import create_backup

APP_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(APP_DIR / "templates"))
scheduler = BackgroundScheduler()
logger = logging.getLogger("khata")


def _setup_logging():
    try:
        log_path = get_log_path()
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            handlers=[
                logging.FileHandler(str(log_path), encoding="utf-8"),
                logging.StreamHandler(),
            ],
        )
    except Exception:
        logging.basicConfig(level=logging.INFO)


def _scheduled_auto_backup():
    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        enabled = db.query(Setting).filter(Setting.key == "backup_auto_enabled").first()
        if enabled and enabled.value == "0":
            return
        res = create_backup(db, backup_type="auto")
        logger.info("Scheduled auto backup complete: %s (integrity_ok=%s)", res["file_name"], res["integrity_ok"])
    except Exception as exc:
        logger.error("Scheduled auto backup failed: %s", exc)
    finally:
        db.close()


def _configure_scheduler():
    if not scheduler.running:
        scheduler.add_job(
            _scheduled_auto_backup,
            "cron",
            hour=21,
            minute=0,
            id="daily_backup",
            replace_existing=True,
        )
        scheduler.start()


@asynccontextmanager
async def lifespan(app: FastAPI):
    load_config()
    _setup_logging()
    ok, err = check_db_accessible()
    app.state.db_ok = ok
    app.state.db_error = err
    if ok:
        init_db()
        try:
            _configure_scheduler()
        except Exception as exc:
            logger.warning("Scheduler could not start: %s", exc)
    else:
        logger.error("Database accessibility check FAILED: %s", err)
    yield
    # Auto backup on graceful shutdown
    if getattr(app.state, "db_ok", False):
        try:
            _scheduled_auto_backup()
        except Exception as exc:
            logger.warning("Shutdown backup skipped: %s", exc)
    if scheduler.running:
        scheduler.shutdown(wait=False)


app = FastAPI(title="Khata App", version="1.0.0", lifespan=lifespan)

# Ensure static dir exists before mounting
static_dir = APP_DIR / "static"
static_dir.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

# Include API routers
app.include_router(auth_router.router)
app.include_router(dashboard.router)
app.include_router(accounts.router)
app.include_router(transactions.router)
app.include_router(contacts.router)
app.include_router(khata.router)
app.include_router(reports.router)
app.include_router(backup_router.router)
app.include_router(settings_router.router)


def _db_error_page(request: Request, error_msg: str):
    return templates.TemplateResponse(
        request,
        "db_error.html",
        {"error_message": error_msg},
        status_code=503,
    )


def _render_protected(request: Request, template_name: str, db: Session, extra: dict | None = None):
    if not getattr(request.app.state, "db_ok", True):
        return _db_error_page(request, getattr(request.app.state, "db_error", "Database unavailable."))
    if not is_setup_complete(db):
        return RedirectResponse("/setup", status_code=302)
    user = get_current_user_optional(request, db)
    if not user:
        return RedirectResponse("/login", status_code=302)

    s_map = {s.key: s.value for s in db.query(Setting).all()}
    storage = get_storage_status()
    ctx = {
        "user": user,
        "business_name": s_map.get("business_name", "My Khata"),
        "currency_symbol": s_map.get("currency_symbol", "Rs."),
        "number_format": s_map.get("number_format", "south_asian"),
        "date_format": s_map.get("date_format", "DD-MM-YYYY"),
        "storage_warning": storage["warning"],
        "active_page": template_name.replace(".html", ""),
    }
    if extra:
        ctx.update(extra)
    return templates.TemplateResponse(request, template_name, ctx)


# ---- Public Auth Pages ----

@app.get("/setup", response_class=HTMLResponse)
def page_setup(request: Request, db: Session = Depends(get_db)):
    if not getattr(request.app.state, "db_ok", True):
        return _db_error_page(request, getattr(request.app.state, "db_error", "Database unavailable."))
    if is_setup_complete(db):
        return RedirectResponse("/login", status_code=302)
    return templates.TemplateResponse(request, "setup.html", {"storage": get_storage_status()})


@app.get("/login", response_class=HTMLResponse)
def page_login(request: Request, db: Session = Depends(get_db)):
    if not getattr(request.app.state, "db_ok", True):
        return _db_error_page(request, getattr(request.app.state, "db_error", "Database unavailable."))
    if not is_setup_complete(db):
        return RedirectResponse("/setup", status_code=302)
    user = get_current_user_optional(request, db)
    if user:
        return RedirectResponse("/", status_code=302)
    return templates.TemplateResponse(request, "login.html", {"storage": get_storage_status()})


@app.get("/forgot-password", response_class=HTMLResponse)
def page_forgot_password(request: Request, db: Session = Depends(get_db)):
    if not getattr(request.app.state, "db_ok", True):
        return _db_error_page(request, getattr(request.app.state, "db_error", "Database unavailable."))
    if not is_setup_complete(db):
        return RedirectResponse("/setup", status_code=302)
    return templates.TemplateResponse(request, "forgot_password.html", {})


# ---- Protected App Pages ----

@app.get("/", response_class=HTMLResponse)
def page_dashboard(request: Request, db: Session = Depends(get_db)):
    return _render_protected(request, "dashboard.html", db, {"active_page": "dashboard"})


@app.get("/transactions", response_class=HTMLResponse)
def page_transactions(request: Request, db: Session = Depends(get_db)):
    return _render_protected(request, "transactions.html", db, {"active_page": "transactions"})


@app.get("/khata", response_class=HTMLResponse)
def page_khata(request: Request, db: Session = Depends(get_db)):
    return _render_protected(request, "khata.html", db, {"active_page": "khata"})


@app.get("/khata/{contact_id}", response_class=HTMLResponse)
def page_person_ledger(request: Request, contact_id: int, db: Session = Depends(get_db)):
    return _render_protected(
        request,
        "person_ledger.html",
        db,
        {"active_page": "khata", "contact_id": contact_id},
    )


@app.get("/accounts", response_class=HTMLResponse)
def page_accounts(request: Request, db: Session = Depends(get_db)):
    return _render_protected(request, "accounts.html", db, {"active_page": "accounts"})


@app.get("/personal", response_class=HTMLResponse)
def page_personal(request: Request, db: Session = Depends(get_db)):
    return _render_protected(request, "personal.html", db, {"active_page": "personal"})


@app.get("/reports", response_class=HTMLResponse)
def page_reports(request: Request, db: Session = Depends(get_db)):
    return _render_protected(request, "reports.html", db, {"active_page": "reports"})


@app.get("/backup", response_class=HTMLResponse)
def page_backup(request: Request, db: Session = Depends(get_db)):
    return _render_protected(request, "backup.html", db, {"active_page": "backup"})


@app.get("/settings", response_class=HTMLResponse)
def page_settings(request: Request, db: Session = Depends(get_db)):
    return _render_protected(request, "settings.html", db, {"active_page": "settings"})


@app.get("/health")
def health_check():
    return {"status": "ok"}
