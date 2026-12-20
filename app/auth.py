import json
import re
import secrets
import time
from datetime import datetime, timedelta
from typing import Optional

import bcrypt
from fastapi import Depends, HTTPException, Request, status
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy.orm import Session

from app.config import load_config
from app.database import get_db
from app.models import AuditLog, Setting, User

SESSION_COOKIE_NAME = "khata_session"
CSRF_COOKIE_NAME = "khata_csrf"
MAX_FAILED_ATTEMPTS = 5
LOCK_MINUTES = 5

# Active session activity timestamps (in-memory for instant inactivity logout)
_session_activity: dict[str, float] = {}


def _get_serializer() -> URLSafeTimedSerializer:
    cfg = load_config()
    return URLSafeTimedSerializer(cfg["session_secret"], salt="khata-auth-v1")


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def generate_recovery_key() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    groups = ["".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(4)]
    return "-".join(groups)


def normalize_recovery_key(key: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", key or "").upper()


def get_auto_logout_minutes(db: Session) -> int:
    s = db.query(Setting).filter(Setting.key == "auto_logout_minutes").first()
    if s and s.value:
        try:
            return max(1, int(s.value))
        except ValueError:
            pass
    cfg = load_config()
    return max(1, int(cfg.get("auto_logout_minutes", 15)))


def create_session_token(user_id: int, username: str) -> tuple[str, str]:
    sid = secrets.token_urlsafe(24)
    _session_activity[sid] = time.time()
    payload = {"uid": user_id, "usr": username, "sid": sid, "iat": int(time.time())}
    token = _get_serializer().dumps(payload)
    return token, sid


def create_csrf_token() -> str:
    return secrets.token_urlsafe(24)


def invalidate_session(request: Request) -> None:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        return
    try:
        data = _get_serializer().loads(token)
        sid = data.get("sid")
        if sid:
            _session_activity.pop(sid, None)
    except Exception:
        pass


def clear_all_sessions() -> None:
    _session_activity.clear()


def set_auth_cookies(response, user: User) -> str:
    token, _ = create_session_token(user.id, user.username)
    csrf = create_csrf_token()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=False,  # localhost HTTP
        path="/",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf,
        httponly=False,  # readable by frontend JS to echo in X-CSRF-Token
        samesite="lax",
        secure=False,
        path="/",
    )
    return csrf


def clear_auth_cookies(response) -> None:
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    response.delete_cookie(CSRF_COOKIE_NAME, path="/")


def get_current_user_optional(request: Request, db: Session = Depends(get_db)) -> Optional[User]:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        return None
    timeout_minutes = get_auto_logout_minutes(db)
    timeout_seconds = timeout_minutes * 60
    try:
        # Allow token max age generous; enforce inactivity timeout strictly
        data = _get_serializer().loads(token, max_age=86400 * 7)
    except (BadSignature, SignatureExpired):
        return None

    sid = data.get("sid")
    uid = data.get("uid")
    if not sid or not uid:
        return None

    now = time.time()
    last = _session_activity.get(sid)
    if last is not None and (now - last) > timeout_seconds:
        _session_activity.pop(sid, None)
        return None
    if last is None:
        # Server restarted; check token iat
        iat = data.get("iat", 0)
        if (now - iat) > timeout_seconds:
            return None

    user = db.query(User).filter(User.id == uid).first()
    if not user:
        return None

    # Update last active timestamp on valid request
    _session_activity[sid] = now
    return user


def require_auth(request: Request, db: Session = Depends(get_db)) -> User:
    user = get_current_user_optional(request, db)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return user


def verify_csrf(request: Request) -> None:
    """Validate CSRF token for state-changing requests."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    cookie_token = request.cookies.get(CSRF_COOKIE_NAME)
    if not cookie_token:
        # Allow API calls during setup/login/reset where user has no session cookie yet
        path = request.url.path
        if path in (
            "/api/auth/setup",
            "/api/auth/login",
            "/api/auth/reset-password",
            "/api/auth/logout",
            "/setup",
            "/login",
            "/forgot-password",
        ):
            return
        raise HTTPException(status_code=403, detail="Missing CSRF token")
    header_token = request.headers.get("X-CSRF-Token")
    if not header_token or not secrets.compare_digest(cookie_token, header_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")


def is_setup_complete(db: Session) -> bool:
    return db.query(User).count() > 0


def attempt_login(db: Session, username: str, password: str) -> tuple[bool, Optional[User], str]:
    user = db.query(User).filter(User.username == username.strip()).first()
    now = datetime.utcnow()

    if not user:
        # Generic message to avoid leaking usernames, still safe on local app
        return False, None, "Invalid username or password."

    if user.locked_until and user.locked_until > now:
        remaining = int((user.locked_until - now).total_seconds())
        mins = max(1, (remaining + 59) // 60)
        return False, None, f"Account locked due to too many failed attempts. Try again in {mins} minute(s)."

    if user.locked_until and user.locked_until <= now:
        user.locked_until = None
        user.failed_attempts = 0

    if not verify_password(password, user.password_hash):
        user.failed_attempts = (user.failed_attempts or 0) + 1
        if user.failed_attempts >= MAX_FAILED_ATTEMPTS:
            user.locked_until = now + timedelta(minutes=LOCK_MINUTES)
            db.commit()
            return (
                False,
                None,
                f"Account locked for {LOCK_MINUTES} minutes after {MAX_FAILED_ATTEMPTS} failed attempts.",
            )
        left = MAX_FAILED_ATTEMPTS - user.failed_attempts
        db.commit()
        return False, None, f"Invalid username or password. {left} attempt(s) remaining before lock."

    user.failed_attempts = 0
    user.locked_until = None
    db.commit()
    return True, user, ""


def write_audit_log(
    db: Session,
    action: str,
    table_name: str,
    record_id: int | None = None,
    old_value=None,
    new_value=None,
) -> None:
    def _dump(v):
        if v is None:
            return ""
        if isinstance(v, str):
            return v
        return json.dumps(v, default=str, ensure_ascii=False)

    entry = AuditLog(
        action=action,
        table_name=table_name,
        record_id=record_id,
        old_value=_dump(old_value),
        new_value=_dump(new_value),
        timestamp=datetime.utcnow(),
    )
    db.add(entry)
