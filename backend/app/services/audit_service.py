from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog


def _json_safe(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    return value


class AuditService:
    """Append-only operational audit service."""

    @staticmethod
    def record(
        db: Session,
        *,
        action: str,
        entity_type: str,
        entity_id: Any,
        actor: Optional[Dict[str, Any]] = None,
        before_state: Optional[Dict[str, Any]] = None,
        after_state: Optional[Dict[str, Any]] = None,
        reason: Optional[str] = None,
        commit: bool = False,
    ) -> AuditLog:
        actor_id = None
        actor_email = None
        actor_role = None
        if actor:
            raw_id = actor.get("sub") or actor.get("id")
            actor_id = str(raw_id)[:80] if raw_id is not None else None
            actor_email = str(actor.get("email"))[:255] if actor.get("email") else None
            actor_role = str(actor.get("role"))[:50] if actor.get("role") else None

        entry = AuditLog(
            actor_id=actor_id,
            actor_email=actor_email,
            actor_role=actor_role,
            action=action[:100],
            entity_type=entity_type[:60],
            entity_id=str(entity_id)[:80],
            before_state=_json_safe(before_state) if before_state is not None else None,
            after_state=_json_safe(after_state) if after_state is not None else None,
            reason=reason,
        )
        db.add(entry)
        if commit:
            db.commit()
            db.refresh(entry)
        else:
            db.flush()
        return entry

    @staticmethod
    def query_logs(
        db: Session,
        *,
        action: Optional[str] = None,
        entity_type: Optional[str] = None,
        entity_id: Optional[str] = None,
        actor_id: Optional[str] = None,
        actor_role: Optional[str] = None,
        search: Optional[str] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> Tuple[List[AuditLog], int]:
        query = db.query(AuditLog)
        if action:
            query = query.filter(AuditLog.action == action)
        if entity_type:
            query = query.filter(AuditLog.entity_type == entity_type)
        if entity_id:
            query = query.filter(AuditLog.entity_id == str(entity_id))
        if actor_id:
            query = query.filter(AuditLog.actor_id == str(actor_id))
        if actor_role:
            query = query.filter(AuditLog.actor_role == actor_role)
        if search:
            term = f"%{search.strip()}%"
            query = query.filter(
                (AuditLog.action.ilike(term))
                | (AuditLog.entity_type.ilike(term))
                | (AuditLog.actor_email.ilike(term))
                | (AuditLog.reason.ilike(term))
            )
        if start_date:
            query = query.filter(AuditLog.created_at >= start_date)
        if end_date:
            query = query.filter(AuditLog.created_at <= end_date)

        total = query.count()
        safe_limit = max(1, min(limit, 500))
        safe_offset = max(0, offset)
        rows = (
            query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .offset(safe_offset)
            .limit(safe_limit)
            .all()
        )
        return rows, total
