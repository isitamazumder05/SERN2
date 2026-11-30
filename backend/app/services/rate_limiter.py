import logging
import math
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional, Tuple

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import DateTime, bindparam, text
from sqlalchemy.orm import Session

from app.config import settings
from app.database.connection import get_db

logger = logging.getLogger("sern.rate_limit")


class RateLimitDecision:
    __slots__ = ("allowed", "limit", "remaining", "retry_after_seconds", "reset_epoch")

    def __init__(
        self,
        *,
        allowed: bool,
        limit: int,
        remaining: int,
        retry_after_seconds: int,
        reset_epoch: int,
    ) -> None:
        self.allowed = allowed
        self.limit = limit
        self.remaining = remaining
        self.retry_after_seconds = retry_after_seconds
        self.reset_epoch = reset_epoch


class MemoryRateLimitBackend:
    """Thread-safe in-memory fixed-window limiter (fallback for single-process dev/tests)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: Dict[Tuple[str, int], Tuple[int, float]] = {}

    def clear(self) -> None:
        with self._lock:
            self._buckets.clear()

    def increment(self, *, key: str, window_seconds: int) -> Tuple[int, int, int]:
        now = time.time()
        window_start = int(now // window_seconds) * window_seconds
        reset_epoch = window_start + window_seconds
        retry_after = max(1, int(math.ceil(reset_epoch - now)))

        with self._lock:
            # Opportunistic expiry cleanup
            if len(self._buckets) > 2048:
                expired = [k for k, (_, exp) in self._buckets.items() if exp <= now]
                for k in expired:
                    self._buckets.pop(k, None)

            bucket = (key, window_start)
            count, _ = self._buckets.get(bucket, (0, float(reset_epoch)))
            count += 1
            self._buckets[bucket] = (count, float(reset_epoch))
            return count, retry_after, reset_epoch


class DatabaseRateLimitBackend:
    """
    SQL-backed shared fixed-window limiter supporting multi-worker API deployments
    on SQLite and PostgreSQL without requiring an external cache daemon.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_cleanup = 0.0

    def increment(self, *, db: Session, key: str, window_seconds: int) -> Tuple[int, int, int]:
        now_ts = time.time()
        window_start = int(now_ts // window_seconds) * window_seconds
        reset_epoch = window_start + window_seconds
        retry_after = max(1, int(math.ceil(reset_epoch - now_ts)))
        expires_at = datetime.fromtimestamp(reset_epoch + 5, tz=timezone.utc).replace(tzinfo=None)
        updated_at = datetime.now(timezone.utc).replace(tzinfo=None)

        dialect = (db.bind.dialect.name if db.bind is not None else "").lower()

        if dialect in {"sqlite", "postgresql"}:
            stmt = text(
                """
                INSERT INTO rate_limit_entries (bucket_key, window_start, hit_count, expires_at, updated_at)
                VALUES (:bucket_key, :window_start, 1, :expires_at, :updated_at)
                ON CONFLICT (bucket_key, window_start)
                DO UPDATE SET hit_count = rate_limit_entries.hit_count + 1,
                              updated_at = excluded.updated_at
                RETURNING hit_count
                """
            ).bindparams(
                bindparam("expires_at", type_=DateTime()),
                bindparam("updated_at", type_=DateTime()),
            )
            row = db.execute(
                stmt,
                {
                    "bucket_key": key[:255],
                    "window_start": window_start,
                    "expires_at": expires_at,
                    "updated_at": updated_at,
                },
            ).first()
            count = int(row[0]) if row else 1
        else:
            # Generic ORM fallback for unsupported dialects
            from app.models.rate_limit import RateLimitEntry

            entry = (
                db.query(RateLimitEntry)
                .filter(
                    RateLimitEntry.bucket_key == key[:255],
                    RateLimitEntry.window_start == window_start,
                )
                .first()
            )
            if entry is None:
                entry = RateLimitEntry(
                    bucket_key=key[:255],
                    window_start=window_start,
                    hit_count=1,
                    expires_at=expires_at,
                    updated_at=updated_at,
                )
                db.add(entry)
                count = 1
            else:
                entry.hit_count += 1
                entry.updated_at = updated_at
                count = entry.hit_count

        # Opportunistic periodic pruning of expired buckets
        if now_ts - self._last_cleanup > 300:
            self._last_cleanup = now_ts
            cleanup_stmt = text("DELETE FROM rate_limit_entries WHERE expires_at < :cutoff").bindparams(
                bindparam("cutoff", type_=DateTime())
            )
            db.execute(cleanup_stmt, {"cutoff": updated_at - timedelta(seconds=60)})

        db.commit()
        return count, retry_after, reset_epoch


class RateLimiterService:
    """Unified multi-worker-capable rate limiting service with HTTP 429 enforcement."""

    _memory_backend = MemoryRateLimitBackend()
    _db_backend = DatabaseRateLimitBackend()

    @classmethod
    def reset_memory(cls) -> None:
        cls._memory_backend.clear()

    @classmethod
    def check_and_increment(
        cls,
        *,
        db: Optional[Session],
        scope: str,
        subject: str,
        limit: int,
        window_seconds: int,
    ) -> RateLimitDecision:
        safe_limit = max(1, int(limit))
        safe_window = max(1, int(window_seconds))
        bucket_key = f"{scope}:{subject}"
        backend_mode = (settings.RATE_LIMIT_BACKEND or "database").strip().lower()

        count: Optional[int] = None
        retry_after = safe_window
        reset_epoch = int(time.time()) + safe_window

        if backend_mode == "redis" and settings.RATE_LIMIT_REDIS_URL:
            try:
                import redis  # type: ignore

                client = redis.Redis.from_url(settings.RATE_LIMIT_REDIS_URL, decode_responses=True)
                now = time.time()
                window_start = int(now // safe_window) * safe_window
                reset_epoch = window_start + safe_window
                retry_after = max(1, int(math.ceil(reset_epoch - now)))
                rkey = f"rl:{bucket_key}:{window_start}"
                pipe = client.pipeline()
                pipe.incr(rkey, 1)
                pipe.expire(rkey, safe_window + 5)
                count = int(pipe.execute()[0])
            except Exception as exc:
                logger.warning("Redis rate limiter unavailable (%s); falling back to database backend.", exc)
                count = None

        if count is None and backend_mode in {"database", "redis"} and db is not None:
            try:
                count, retry_after, reset_epoch = cls._db_backend.increment(
                    db=db,
                    key=bucket_key,
                    window_seconds=safe_window,
                )
            except Exception as exc:
                # Roll back any failed transaction state (e.g. table absent in isolated unit test)
                try:
                    db.rollback()
                except Exception:
                    pass
                logger.debug("Database rate limiter fallback to memory backend: %s", exc)
                count = None

        if count is None:
            count, retry_after, reset_epoch = cls._memory_backend.increment(
                key=bucket_key,
                window_seconds=safe_window,
            )

        remaining = max(0, safe_limit - count)
        return RateLimitDecision(
            allowed=(count <= safe_limit),
            limit=safe_limit,
            remaining=remaining,
            retry_after_seconds=retry_after,
            reset_epoch=reset_epoch,
        )


def extract_client_ip(request: Request) -> str:
    """Resolve client IP for rate limiting without blindly trusting arbitrary headers unless proxied."""
    if settings.TRUST_PROXY_HEADERS:
        forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        if forwarded:
            return forwarded
    return request.client.host if (request.client and request.client.host) else "unknown"


def rate_limit_dependency(
    *,
    scope: str,
    limit_attr: str,
    window_attr: str,
    key_by: str = "ip",
):
    """
    FastAPI dependency enforcing rate limiting and setting standard X-RateLimit headers.
    key_by: 'ip', 'user_or_ip', or 'ip_and_user'
    """

    def _dependency(
        request: Request,
        response: Response,
        db: Session = Depends(get_db),
    ) -> None:
        if not settings.RATE_LIMIT_ENABLED:
            return

        limit = int(getattr(settings, limit_attr))
        window_seconds = int(getattr(settings, window_attr))
        client_ip = extract_client_ip(request)

        subject = client_ip
        if key_by == "user_or_ip":
            # Avoid decoding unverified tokens; read sub only if auth header was already resolved or fallback to ip hash
            auth_header = request.headers.get("authorization") or ""
            if auth_header.startswith("Bearer "):
                import hashlib

                tok_digest = hashlib.sha256(auth_header.encode("utf-8")).hexdigest()[:16]
                subject = f"tok:{tok_digest}:{client_ip}"
        elif key_by == "ip_and_user":
            auth_header = request.headers.get("authorization") or ""
            if auth_header.startswith("Bearer "):
                import hashlib

                tok_digest = hashlib.sha256(auth_header.encode("utf-8")).hexdigest()[:16]
                subject = f"{client_ip}:{tok_digest}"

        decision = RateLimiterService.check_and_increment(
            db=db,
            scope=scope,
            subject=subject,
            limit=limit,
            window_seconds=window_seconds,
        )

        headers = {
            "X-RateLimit-Limit": str(decision.limit),
            "X-RateLimit-Remaining": str(decision.remaining),
            "X-RateLimit-Reset": str(decision.reset_epoch),
        }
        for k, v in headers.items():
            response.headers[k] = v

        if not decision.allowed:
            headers["Retry-After"] = str(decision.retry_after_seconds)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Please wait before retrying.",
                headers=headers,
            )

    return _dependency
