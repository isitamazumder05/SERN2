import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Header, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings, validate_jwt_secret_value
from app.database.connection import get_db
from app.models.ambulance import Ambulance
from app.models.hospital import Hospital
from app.models.user import User
from app.services.rate_limiter import RateLimiterService, rate_limit_dependency
from app.utils.passwords import (
    hash_password as _argon2_hash_password,
    is_argon2id_hash,
    verify_and_check_rehash,
    verify_password as _argon2_verify_password,
)

router = APIRouter(prefix="/auth", tags=["Authentication & Personnel Management"])

_EPHEMERAL_DEV_SECRET = secrets.token_urlsafe(48)
_DUMMY_ARGON2_HASH = _argon2_hash_password("sern-dummy-constant-time-guard")
CITIZEN_ROLE = "Public Citizen"
STAFF_ROLES = ("Ambulance Staff", "Hospital Staff", "Administrator")


def get_jwt_secret() -> str:
    """Resolve JWT signing secret from environment configuration (no hardcoded secret fallback)."""
    configured = (settings.JWT_SECRET or "").strip()
    if settings.APP_ENV.lower() == "production" or settings.JWT_REQUIRE_CONFIGURED:
        if not configured:
            raise RuntimeError(
                "JWT_SECRET must be configured when APP_ENV=production or JWT_REQUIRE_CONFIGURED=True."
            )
        try:
            return validate_jwt_secret_value(configured)
        except ValueError as exc:
            raise RuntimeError(str(exc)) from exc
    if configured:
        return configured
    return _EPHEMERAL_DEV_SECRET


def _get_demo_staff_registry() -> dict:
    """
    Build the server-side demonstration staff credential registry from environment configuration.
    Disabled by default unless DEMO_STAFF_LOGIN_ENABLED is explicitly True and non-empty
    credentials are configured for each role.
    NOTE: Intended strictly for initial demonstration — never for production authentication.
    """
    if settings.DEMO_STAFF_LOGIN_ENABLED is not True:
        return {}

    candidates = {
        "Ambulance Staff": {
            "email": settings.DEMO_AMBULANCE_EMAIL,
            "password": settings.DEMO_AMBULANCE_PASSWORD,
            "credential_id": settings.DEMO_AMBULANCE_ID,
            "name": "Paramedic Demo Unit",
            "sub": "demo-ambulance-staff",
        },
        "Hospital Staff": {
            "email": settings.DEMO_HOSPITAL_EMAIL,
            "password": settings.DEMO_HOSPITAL_PASSWORD,
            "credential_id": settings.DEMO_HOSPITAL_ID,
            "name": "Trauma Desk Demo Staff",
            "sub": "demo-hospital-staff",
        },
        "Administrator": {
            "email": settings.DEMO_ADMIN_EMAIL,
            "password": settings.DEMO_ADMIN_PASSWORD,
            "credential_id": settings.DEMO_ADMIN_ID,
            "name": "SERN Command Demo Admin",
            "sub": "demo-administrator",
        },
    }

    registry = {}
    for role_name, entry in candidates.items():
        clean_email = (entry["email"] or "").strip().lower()
        raw_password = entry["password"] or ""
        clean_id = (entry["credential_id"] or "").strip()
        if clean_email and "@" in clean_email and raw_password.strip() and clean_id:
            registry[role_name] = {
                **entry,
                "email": clean_email,
                "password": raw_password,
                "credential_id": clean_id,
            }
    return registry


def _authenticate_demo_staff(
    role: str,
    email: str,
    password: str,
    credential_id: Optional[str],
    db: Session,
) -> dict:
    """Validate staff credentials, selected role, and staff identifier, binding to DB unit/hospital."""
    if role not in STAFF_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported staff role selected.",
        )

    clean_email = (email or "").strip().lower()
    clean_id = (credential_id or "").strip()

    if not clean_email or "@" not in clean_email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Valid staff email address is required.",
        )
    if not password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password is required.",
        )
    if role == "Administrator" and not clean_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Admin ID is required for Administrator login.",
        )

    demo_emails = (
        {
            (getattr(settings, attr, None) or "").strip().lower()
            for attr in ("DEMO_AMBULANCE_EMAIL", "DEMO_HOSPITAL_EMAIL", "DEMO_ADMIN_EMAIL")
        }
        - {""}
        if settings.DEMO_STAFF_LOGIN_ENABLED is True
        else set()
    )

    # Non-demo staff accounts created in database (e.g. by Administrator)
    db_user = db.query(User).filter(User.email == clean_email).first()
    if db_user and clean_email not in demo_emails and db_user.role in STAFF_ROLES:
        role_ok = hmac.compare_digest(role.encode(), db_user.role.encode())
        pass_ok, needs_rehash = verify_and_check_rehash(password, db_user.password_hash)
        stored_id = (db_user.credential_id or "").strip()
        if clean_id or role == "Administrator":
            id_ok = bool(stored_id) and hmac.compare_digest(clean_id.encode(), stored_id.encode())
        else:
            id_ok = True
        if not (role_ok and pass_ok and id_ok):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid staff credentials, selected role, or role identifier.",
            )
        if not db_user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This staff account has been deactivated by an administrator.",
            )
        if needs_rehash:
            db_user.password_hash = hash_password(password)
            db.add(db_user)
            db.commit()
            db.refresh(db_user)

        token = create_access_token({
            "sub": str(db_user.id),
            "email": db_user.email,
            "role": db_user.role,
            "name": db_user.name,
            "credential_id": db_user.credential_id,
            "ambulance_id": db_user.ambulance_id,
            "hospital_id": db_user.hospital_id,
            "tv": db_user.token_version or 0,
            "is_demo_account": False,
        })
        return {
            "success": True,
            "message": "Staff authentication successful.",
            "token": token,
            "demo_account": False,
            "user": {
                "id": db_user.id,
                "name": db_user.name,
                "email": db_user.email,
                "role": db_user.role,
                "credential_id": db_user.credential_id,
                "ambulance_id": db_user.ambulance_id,
                "hospital_id": db_user.hospital_id,
                "isVerified": True,
                "isDemoAccount": False,
            },
        }

    if settings.DEMO_STAFF_LOGIN_ENABLED is not True:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demonstration staff authentication is disabled on the server.",
        )

    registry = _get_demo_staff_registry()
    expected = registry.get(role)
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Demonstration staff authentication is not configured for this role.",
        )

    email_ok = hmac.compare_digest(clean_email.encode(), expected["email"].encode())
    pass_ok = hmac.compare_digest(password.encode(), expected["password"].encode())
    if clean_id or role == "Administrator":
        id_ok = hmac.compare_digest(clean_id.encode(), expected["credential_id"].encode())
    else:
        id_ok = True

    if not (email_ok and pass_ok and id_ok):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid staff credentials, selected role, or role identifier.",
        )

    matched_amb = None
    matched_hosp = None
    if role == "Ambulance Staff":
        matched_amb = (
            db.query(Ambulance)
            .filter(
                (Ambulance.registration_number == expected["credential_id"])
                | (Ambulance.ambulance_code == expected["credential_id"])
            )
            .first()
        )
    elif role == "Hospital Staff":
        matched_hosp = (
            db.query(Hospital)
            .filter(Hospital.hospital_code == expected["credential_id"])
            .first()
        )

    staff_user = db_user
    if not staff_user:
        staff_user = User(
            name=expected["name"],
            email=expected["email"],
            password_hash=hash_password(password),
            role=role,
            credential_id=expected["credential_id"],
            is_active=True,
            ambulance_id=matched_amb.id if matched_amb else None,
            hospital_id=matched_hosp.id if matched_hosp else None,
        )
        db.add(staff_user)
        db.commit()
        db.refresh(staff_user)
    else:
        if not staff_user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This staff account has been deactivated by an administrator.",
            )
        changed = False
        if staff_user.role != role:
            staff_user.role = role
            changed = True
        if staff_user.credential_id != expected["credential_id"]:
            staff_user.credential_id = expected["credential_id"]
            changed = True
        if matched_amb and staff_user.ambulance_id is None:
            staff_user.ambulance_id = matched_amb.id
            changed = True
        if matched_hosp and staff_user.hospital_id is None:
            staff_user.hospital_id = matched_hosp.id
            changed = True
        if not is_argon2id_hash(staff_user.password_hash):
            staff_user.password_hash = hash_password(password)
            changed = True
        if changed:
            db.commit()
            db.refresh(staff_user)

    if matched_amb and matched_amb.assigned_staff_user_id is None:
        matched_amb.assigned_staff_user_id = staff_user.id
        db.commit()

    token = create_access_token({
        "sub": str(staff_user.id),
        "email": expected["email"],
        "role": role,
        "name": expected["name"],
        "credential_id": expected["credential_id"],
        "ambulance_id": staff_user.ambulance_id,
        "hospital_id": staff_user.hospital_id,
        "tv": staff_user.token_version or 0,
        "is_demo_account": True,
    })

    return {
        "success": True,
        "message": "Demonstration staff login successful (demo mode — not production authentication).",
        "token": token,
        "demo_account": True,
        "user": {
            "id": staff_user.id,
            "name": expected["name"],
            "email": expected["email"],
            "role": role,
            "credential_id": expected["credential_id"],
            "ambulance_id": staff_user.ambulance_id,
            "hospital_id": staff_user.hospital_id,
            "isVerified": True,
            "isDemoAccount": True,
        },
    }


def hash_password(password: str) -> str:
    """Hash password using Argon2id with a unique per-password CSPRNG salt."""
    return _argon2_hash_password(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify plain password matches stored Argon2id or legacy SHA-256 hash."""
    return _argon2_verify_password(plain_password, hashed_password)


def create_access_token(payload: dict, expires_in_seconds: Optional[int] = None) -> str:
    """Creates a signed, URL-safe JWT access token using HMAC-SHA256."""
    ttl = expires_in_seconds if expires_in_seconds is not None else settings.JWT_EXPIRE_MINUTES * 60
    header = {"alg": "HS256", "typ": "JWT"}
    now = int(time.time())
    body = {**payload, "exp": now + ttl, "iat": now}
    h_b64 = base64.urlsafe_b64encode(json.dumps(header).encode()).decode().rstrip("=")
    b_b64 = base64.urlsafe_b64encode(json.dumps(body).encode()).decode().rstrip("=")
    signing_input = f"{h_b64}.{b_b64}".encode()
    signature = hmac.new(get_jwt_secret().encode(), signing_input, hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(signature).decode().rstrip("=")
    return f"{h_b64}.{b_b64}.{sig_b64}"


def decode_access_token(token: str) -> Optional[dict]:
    """Validates signature and expiration of JWT access token."""
    try:
        parts = token.strip().split(".")
        if len(parts) != 3:
            return None
        h_b64, b_b64, sig_b64 = parts
        signing_input = f"{h_b64}.{b_b64}".encode()
        expected_sig = hmac.new(get_jwt_secret().encode(), signing_input, hashlib.sha256).digest()
        pad = len(sig_b64) % 4
        sig_bytes = base64.urlsafe_b64decode(sig_b64 + ("=" * (4 - pad) if pad else ""))
        if not hmac.compare_digest(sig_bytes, expected_sig):
            return None
        pad_b = len(b_b64) % 4
        body_json = base64.urlsafe_b64decode(b_b64 + ("=" * (4 - pad_b) if pad_b else "")).decode()
        body = json.loads(body_json)
        if body.get("exp", 0) < time.time():
            return None
        return body
    except Exception:
        return None


def get_current_user(authorization: Optional[str] = Header(None)) -> Optional[dict]:
    """
    Extracts and validates JWT Bearer token from request Authorization header.
    Returns decoded user payload, or None if no valid token provided.
    """
    if not authorization:
        return None
    parts = authorization.strip().split()
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return decode_access_token(parts[1])
    return None


def _resolve_authenticated_user(
    authorization: Optional[str],
    db: Optional[Session] = None,
) -> dict:
    """Strictly validate Bearer JWT and enforce active account state in DB when applicable."""
    claims = get_current_user(authorization)
    if not claims:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided or are invalid.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    resolved = dict(claims)
    sub = resolved.get("sub")
    if db is not None and sub is not None:
        try:
            user_id = int(sub)
        except (TypeError, ValueError):
            user_id = None
        if user_id is not None:
            db_user = db.query(User).filter(User.id == user_id).first()
            if db_user is not None:
                if not db_user.is_active:
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="User account is inactive.",
                        headers={"WWW-Authenticate": "Bearer"},
                    )
                if resolved.get("tv", 0) != (db_user.token_version or 0):
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="Session has been revoked. Please sign in again.",
                        headers={"WWW-Authenticate": "Bearer"},
                    )
                resolved.setdefault("ambulance_id", db_user.ambulance_id)
                resolved.setdefault("hospital_id", db_user.hospital_id)
                resolved.setdefault("credential_id", db_user.credential_id)
    return resolved


def require_authenticated_user(
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
) -> dict:
    """Fail-closed authentication dependency allowing any active authenticated role."""
    return _resolve_authenticated_user(authorization, db)


def require_roles(*allowed_roles: str):
    """
    Fail-closed role-based access control dependency.
    Raises HTTP 401 when missing/invalid/expired/inactive, and HTTP 403 when role is unauthorized.
    """
    def checker(
        authorization: Optional[str] = Header(None),
        db: Session = Depends(get_db),
    ) -> dict:
        user = _resolve_authenticated_user(authorization, db)
        role = user.get("role")
        if not role or role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied: Role '{role}' is not authorized to perform this operational action.",
            )
        return user

    return checker


class RegisterRequest(BaseModel):
    name: str
    email: str
    password: str
    role: Optional[str] = CITIZEN_ROLE
    credential_id: Optional[str] = None


class LoginRequest(BaseModel):
    email: str
    password: str
    role: Optional[str] = None


class StaffLoginRequest(BaseModel):
    email: str
    password: str
    role: str
    credential_id: Optional[str] = None


class SendOtpRequest(BaseModel):
    phone: str
    email: str
    purpose: Optional[str] = "LOGIN"


class VerifyOtpRequest(BaseModel):
    identifier: str
    otp: str
    role: Optional[str] = "Administrator"
    name: Optional[str] = None


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register_user(
    payload: RegisterRequest,
    db: Session = Depends(get_db),
    _rate_limit: None = Depends(
        rate_limit_dependency(
            scope="auth_register",
            limit_attr="RATE_LIMIT_REGISTER_MAX",
            window_attr="RATE_LIMIT_REGISTER_WINDOW_SECONDS",
            key_by="ip",
        )
    ),
):
    """
    Registers a new Public Citizen account with email and password.
    Staff and Administrator registration through the public endpoint is prohibited.
    """
    clean_email = payload.email.strip().lower()
    if not clean_email or "@" not in clean_email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A valid email address is required."
        )

    if not payload.name or len(payload.name.strip()) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Full name is required (minimum 2 characters)."
        )

    if not payload.password or len(payload.password) < 6:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 6 characters."
        )

    requested_role = CITIZEN_ROLE if payload.role is None else payload.role.strip()
    if requested_role != CITIZEN_ROLE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Public registration is restricted to 'Public Citizen' accounts. Staff and Administrator registration is not permitted."
        )

    # Check if user already exists
    existing = db.query(User).filter(User.email == clean_email).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account is already registered with this email. Please log in directly."
        )

    new_user = User(
        name=payload.name.strip(),
        email=clean_email,
        password_hash=hash_password(payload.password),
        role=CITIZEN_ROLE,
        credential_id=None
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    token = create_access_token({
        "sub": str(new_user.id),
        "email": new_user.email,
        "role": new_user.role,
        "name": new_user.name
    })

    return {
        "success": True,
        "message": "Citizen account created successfully. You are now logged in.",
        "token": token,
        "user": {
            "id": new_user.id,
            "name": new_user.name,
            "email": new_user.email,
            "role": new_user.role,
            "credential_id": new_user.credential_id,
            "isVerified": True
        }
    }


@router.post("/login")
def login_user(
    payload: LoginRequest,
    db: Session = Depends(get_db),
    _rate_limit: None = Depends(
        rate_limit_dependency(
            scope="auth_login_ip",
            limit_attr="RATE_LIMIT_LOGIN_MAX",
            window_attr="RATE_LIMIT_LOGIN_WINDOW_SECONDS",
            key_by="ip",
        )
    ),
):
    """
    Authenticates a Public Citizen database account with email and password.
    Staff roles are isolated to POST /api/auth/staff-login and rejected here,
    even when role is omitted. Returns uniform auth failures to prevent account enumeration.
    """
    if payload.role is not None:
        requested_role = payload.role.strip()
        if requested_role in STAFF_ROLES:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Staff accounts must authenticate through the dedicated staff login endpoint."
            )
        if requested_role != CITIZEN_ROLE:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{requested_role}' is not permitted on citizen login."
            )

    clean_email = payload.email.strip().lower()
    if not clean_email or "@" not in clean_email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Valid email address is required."
        )

    if not payload.password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password is required."
        )

    if settings.RATE_LIMIT_ENABLED:
        acct_decision = RateLimiterService.check_and_increment(
            db=db,
            scope="auth_login_account",
            subject=clean_email,
            limit=settings.RATE_LIMIT_LOGIN_MAX,
            window_seconds=settings.RATE_LIMIT_LOGIN_WINDOW_SECONDS,
        )
        if not acct_decision.allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many authentication attempts. Please wait before retrying.",
                headers={
                    "Retry-After": str(acct_decision.retry_after_seconds),
                    "X-RateLimit-Limit": str(acct_decision.limit),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(acct_decision.reset_epoch),
                },
            )

    user = db.query(User).filter(User.email == clean_email).first()
    if not user:
        # Constant-work mitigation against timing-based account enumeration
        verify_password(payload.password, _DUMMY_ARGON2_HASH)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password."
        )

    verified, needs_rehash = verify_and_check_rehash(payload.password, user.password_hash)
    if not verified:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password."
        )

    if user.role != CITIZEN_ROLE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Non-citizen accounts cannot authenticate through citizen login."
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account has been deactivated."
        )

    if needs_rehash:
        user.password_hash = hash_password(payload.password)
        db.add(user)
        db.commit()
        db.refresh(user)

    token = create_access_token({
        "sub": str(user.id),
        "email": user.email,
        "role": user.role,
        "name": user.name,
        "tv": user.token_version or 0,
    })

    return {
        "success": True,
        "message": "Login successful.",
        "token": token,
        "user": {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "role": user.role,
            "credential_id": user.credential_id,
            "isVerified": True
        }
    }


@router.post("/staff-login")
def login_staff_demo(
    payload: StaffLoginRequest,
    db: Session = Depends(get_db),
    _rate_limit: None = Depends(
        rate_limit_dependency(
            scope="auth_staff_login_ip",
            limit_attr="RATE_LIMIT_STAFF_LOGIN_MAX",
            window_attr="RATE_LIMIT_STAFF_LOGIN_WINDOW_SECONDS",
            key_by="ip",
        )
    ),
):
    """
    Dedicated staff login endpoint for demonstration accounts and provisioned staff.
    Strictly validates email, password, selected staff role, and role-specific identifier.
    """
    clean_email = (payload.email or "").strip().lower()
    if settings.RATE_LIMIT_ENABLED and clean_email:
        acct_decision = RateLimiterService.check_and_increment(
            db=db,
            scope="auth_staff_login_account",
            subject=clean_email,
            limit=settings.RATE_LIMIT_STAFF_LOGIN_MAX,
            window_seconds=settings.RATE_LIMIT_STAFF_LOGIN_WINDOW_SECONDS,
        )
        if not acct_decision.allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many staff authentication attempts. Please wait before retrying.",
                headers={
                    "Retry-After": str(acct_decision.retry_after_seconds),
                    "X-RateLimit-Limit": str(acct_decision.limit),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(acct_decision.reset_epoch),
                },
            )
    return _authenticate_demo_staff(
        role=payload.role,
        email=payload.email,
        password=payload.password,
        credential_id=payload.credential_id,
        db=db,
    )


@router.get("/me")
def get_authenticated_session(
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    """Verify current Bearer JWT and return decoded session profile."""
    user = _resolve_authenticated_user(authorization, db)
    return {
        "authenticated": True,
        "user": {
            "id": user.get("sub"),
            "name": user.get("name"),
            "email": user.get("email"),
            "role": user.get("role"),
            "credential_id": user.get("credential_id"),
            "ambulance_id": user.get("ambulance_id"),
            "hospital_id": user.get("hospital_id"),
            "isDemoAccount": bool(user.get("is_demo_account", False)),
        },
    }


@router.post("/send-otp")
def send_two_factor_otp(payload: SendOtpRequest):
    """Retired legacy OTP endpoint (permanently disabled to prevent privilege escalation)."""
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Legacy OTP authentication endpoints have been permanently retired.",
    )


@router.post("/verify-otp")
def verify_two_factor_otp(payload: VerifyOtpRequest):
    """Retired legacy OTP verification endpoint (permanently disabled to prevent privilege escalation)."""
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Legacy OTP authentication endpoints have been permanently retired.",
    )
