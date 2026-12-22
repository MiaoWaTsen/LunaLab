"""Accounts and sessions."""

from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Request

from backend.deps import bearer_token, get_current_user_optional
from backend.schemas import AuthResponse, LoginRequest, RegisterRequest, UserProfile
from database.models import (authenticate_user, clear_login_failures, count_login_failures, create_session,
                             create_user, delete_session, record_login_failure)

router = APIRouter(prefix="/api/auth", tags=["auth"])

# Five wrong passwords for one account from one address within 15 minutes,
# and that address may not try that account again until they age out.
# Counted per address, not per account alone: otherwise anyone could lock
# an account's owner out by guessing wrong on purpose.
MAX_LOGIN_FAILURES = 5
LOGIN_FAILURE_WINDOW = timedelta(minutes=15)


def client_ip(request: Request) -> str:
    """The address the request came from.

    Behind Render's proxy every request arrives from the proxy, which appends
    the address it saw to X-Forwarded-For.  Only that last entry is trusted:
    the ones before it are whatever the client chose to send.
    """
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


@router.post("/register", response_model=AuthResponse)
def register(req: RegisterRequest):
    """Register a new user commander."""
    try:
        user = create_user(req.username, req.password)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    token = create_session(user["id"])
    return {"token": token, "user": user}


@router.post("/login", response_model=AuthResponse)
def login(req: LoginRequest, request: Request):
    """Authenticate commander and return session token."""
    username, ip = req.username.strip(), client_ip(request)
    since = datetime.now(timezone.utc) - LOGIN_FAILURE_WINDOW
    if count_login_failures(username, ip, since) >= MAX_LOGIN_FAILURES:
        # Refused before the password is checked: no answer, and no hashing work
        raise HTTPException(
            status_code=429,
            detail="Too many failed sign-ins. Try again in 15 minutes.",
            headers={"Retry-After": str(int(LOGIN_FAILURE_WINDOW.total_seconds()))},
        )
    user = authenticate_user(username, req.password)
    if not user:
        record_login_failure(username, ip)
        raise HTTPException(status_code=401, detail="Invalid username or password.")
    clear_login_failures(username, ip)
    token = create_session(user["id"])
    return {"token": token, "user": user}


@router.get("/me", response_model=UserProfile)
def get_me(authorization: Optional[str] = Header(None)):
    """Retrieve logged in user profile."""
    user = get_current_user_optional(authorization)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated.")
    return user


@router.post("/logout")
def logout(authorization: Optional[str] = Header(None)):
    """Invalidate current session token."""
    if authorization:
        delete_session(bearer_token(authorization))
    return {"detail": "Logged out successfully."}
