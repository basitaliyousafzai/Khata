from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.auth import (
    attempt_login,
    clear_all_sessions,
    clear_auth_cookies,
    generate_recovery_key,
    hash_password,
    invalidate_session,
    is_setup_complete,
    normalize_recovery_key,
    require_auth,
    set_auth_cookies,
    verify_csrf,
    verify_password,
    write_audit_log,
)
from app.database import get_db
from app.models import User
from app.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    ResetPasswordRequest,
    SetupRequest,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.get("/status")
def auth_status(db: Session = Depends(get_db)):
    return {"setup_complete": is_setup_complete(db)}


@router.post("/setup")
def setup_first_user(payload: SetupRequest, db: Session = Depends(get_db)):
    if is_setup_complete(db):
        raise HTTPException(status_code=400, detail="Setup is already complete.")
    if payload.password != payload.confirm_password:
        raise HTTPException(status_code=400, detail="Passwords do not match.")

    recovery_key = generate_recovery_key()
    user = User(
        username=payload.username.strip(),
        password_hash=hash_password(payload.password),
        recovery_key_hash=hash_password(normalize_recovery_key(recovery_key)),
        failed_attempts=0,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    write_audit_log(db, "CREATE", "users", user.id, new_value={"username": user.username, "event": "first_setup"})
    db.commit()

    resp = JSONResponse(
        {
            "ok": True,
            "username": user.username,
            "recovery_key": recovery_key,
            "message": "Account created. Save your recovery key in a safe place — it will only be shown once!",
        }
    )
    set_auth_cookies(resp, user)
    return resp


@router.post("/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    if not is_setup_complete(db):
        raise HTTPException(status_code=400, detail="Initial setup not completed yet.")
    ok, user, error_msg = attempt_login(db, payload.username, payload.password)
    if not ok or not user:
        status_code = 429 if "locked" in error_msg.lower() else 401
        raise HTTPException(status_code=status_code, detail=error_msg)

    resp = JSONResponse({"ok": True, "username": user.username})
    set_auth_cookies(resp, user)
    return resp


@router.post("/logout")
def logout(request: Request):
    invalidate_session(request)
    resp = JSONResponse({"ok": True})
    clear_auth_cookies(resp)
    return resp


@router.get("/me")
def me(user: User = Depends(require_auth)):
    return {"id": user.id, "username": user.username}


@router.post("/change-password", dependencies=[Depends(verify_csrf)])
def change_password(
    payload: ChangePasswordRequest,
    user: User = Depends(require_auth),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.old_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    if payload.new_password != payload.confirm_password:
        raise HTTPException(status_code=400, detail="New passwords do not match.")

    user.password_hash = hash_password(payload.new_password)
    write_audit_log(db, "UPDATE", "users", user.id, new_value={"event": "password_changed"})
    db.commit()
    return {"ok": True, "message": "Password changed successfully."}


@router.post("/reset-password")
def reset_password(payload: ResetPasswordRequest, db: Session = Depends(get_db)):
    if payload.new_password != payload.confirm_password:
        raise HTTPException(status_code=400, detail="Passwords do not match.")
    user = db.query(User).filter(User.username == payload.username.strip()).first()
    if not user:
        raise HTTPException(status_code=400, detail="Invalid username or recovery key.")

    norm_key = normalize_recovery_key(payload.recovery_key)
    if not verify_password(norm_key, user.recovery_key_hash):
        raise HTTPException(status_code=400, detail="Invalid username or recovery key.")

    new_recovery_key = generate_recovery_key()
    user.password_hash = hash_password(payload.new_password)
    user.recovery_key_hash = hash_password(normalize_recovery_key(new_recovery_key))
    user.failed_attempts = 0
    user.locked_until = None
    write_audit_log(db, "UPDATE", "users", user.id, new_value={"event": "password_reset_via_recovery_key"})
    db.commit()
    clear_all_sessions()
    return {
        "ok": True,
        "new_recovery_key": new_recovery_key,
        "message": "Password reset successfully. Save your NEW recovery key below!",
    }
