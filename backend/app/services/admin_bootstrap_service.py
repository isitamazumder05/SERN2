from sqlalchemy.orm import Session

from app.models.user import User
from app.services.audit_service import AuditService
from app.utils.passwords import hash_password


class AdminBootstrapConflictError(ValueError):
    """Raised when an Administrator account already exists."""


class AdminBootstrapValidationError(ValueError):
    """Raised when bootstrap inputs fail production security requirements."""


def validate_bootstrap_password(password: str) -> str:
    if not password or len(password) < 12:
        raise AdminBootstrapValidationError("Bootstrap administrator password must be at least 12 characters.")
    if not any(ch.isalpha() for ch in password) or not any(ch.isdigit() or not ch.isalnum() for ch in password):
        raise AdminBootstrapValidationError(
            "Bootstrap administrator password must include at least one letter and one number or symbol."
        )
    return password


def bootstrap_initial_administrator(
    db: Session,
    *,
    name: str,
    email: str,
    credential_id: str,
    password: str,
) -> User:
    """
    One-time creation of the initial Administrator account.
    Fails closed if any Administrator account already exists in the database.
    """
    existing_admin = db.query(User).filter(User.role == "Administrator").first()
    if existing_admin is not None:
        raise AdminBootstrapConflictError(
            "An Administrator account already exists. One-time bootstrap cannot run again."
        )

    clean_name = (name or "").strip()
    clean_email = (email or "").strip().lower()
    clean_cred = (credential_id or "").strip()

    if len(clean_name) < 2:
        raise AdminBootstrapValidationError("Administrator name must be at least 2 characters.")
    if "@" not in clean_email or "." not in clean_email.split("@")[-1]:
        raise AdminBootstrapValidationError("A valid administrator email address is required.")
    if len(clean_cred) < 3:
        raise AdminBootstrapValidationError("Administrator credential_id must be at least 3 characters.")

    if db.query(User).filter(User.email == clean_email).first():
        raise AdminBootstrapConflictError(f"An account with email '{clean_email}' already exists.")

    validate_bootstrap_password(password)

    admin_user = User(
        name=clean_name,
        email=clean_email,
        password_hash=hash_password(password),
        role="Administrator",
        credential_id=clean_cred,
        is_active=True,
        token_version=0,
    )
    db.add(admin_user)
    db.flush()

    AuditService.record(
        db,
        action="ADMIN_BOOTSTRAP_CREATED",
        entity_type="user",
        entity_id=admin_user.id,
        actor={"sub": str(admin_user.id), "email": admin_user.email, "role": "Administrator"},
        after_state={
            "email": admin_user.email,
            "role": admin_user.role,
            "credential_id": admin_user.credential_id,
            "is_active": True,
        },
        commit=False,
    )
    db.commit()
    db.refresh(admin_user)
    return admin_user
