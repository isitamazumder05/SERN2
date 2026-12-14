import io
import logging
import re
import uuid
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Optional, Tuple

import httpx
from PIL import Image, UnidentifiedImageError

from app.config import settings

logger = logging.getLogger("sern.upload_service")
_SAFE_STORAGE_KEY_RE = re.compile(r"^incidents/\d+/[A-Za-z0-9._-]+$")

BACKEND_ROOT = Path(__file__).resolve().parents[2]
MAX_ATTACHMENTS_PER_INCIDENT = 5

EXTENSION_TO_FORMAT = {
    ".jpg": ("JPEG", "image/jpeg"),
    ".jpeg": ("JPEG", "image/jpeg"),
    ".png": ("PNG", "image/png"),
    ".webp": ("WEBP", "image/webp"),
}

MIME_ALIASES = {
    "image/jpeg": "JPEG",
    "image/jpg": "JPEG",
    "image/png": "PNG",
    "image/webp": "WEBP",
}

Image.MAX_IMAGE_PIXELS = 40_000_000


class UploadValidationError(ValueError):
    """Raised when an uploaded evidence image fails security or format checks."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def get_upload_root() -> Path:
    configured = Path(settings.UPLOAD_DIR)
    root = configured if configured.is_absolute() else (BACKEND_ROOT / configured)
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _sanitize_filename(raw_name: str) -> Tuple[str, str]:
    if not raw_name or "\x00" in raw_name:
        raise UploadValidationError("Invalid upload filename.")
    # Strip both POSIX and Windows directory components
    base = PureWindowsPath(PurePosixPath(raw_name).name).name.strip()
    if not base or base in {".", ".."}:
        raise UploadValidationError("Invalid upload filename.")
    ext = Path(base).suffix.lower()
    if ext not in EXTENSION_TO_FORMAT:
        raise UploadValidationError(
            "Unsupported image extension. Allowed formats: .jpg, .jpeg, .png, .webp."
        )
    safe_stem = re.sub(r"[^A-Za-z0-9._-]", "_", Path(base).stem)[:80] or "evidence"
    return f"{safe_stem}{ext}", ext


def _detect_magic_format(data: bytes) -> str:
    if len(data) >= 3 and data[:3] == b"\xff\xd8\xff":
        return "JPEG"
    if len(data) >= 8 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return "PNG"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"
    raise UploadValidationError(
        "File content signature does not match an allowed JPEG, PNG, or WEBP image."
    )


class UploadService:
    """Secure file validation and local storage service for incident photo evidence."""

    @classmethod
    def validate_and_store_image(
        cls,
        *,
        incident_id: int,
        original_filename: str,
        content_type: str,
        data: bytes,
    ) -> dict:
        if not data:
            raise UploadValidationError("Uploaded image file cannot be empty.")
        if len(data) > settings.MAX_UPLOAD_BYTES:
            raise UploadValidationError(
                f"Uploaded image exceeds maximum allowed size of {settings.MAX_UPLOAD_BYTES} bytes.",
                status_code=413,
            )

        safe_filename, ext = _sanitize_filename(original_filename)
        expected_format, canonical_mime = EXTENSION_TO_FORMAT[ext]

        base_mime = (content_type or "").split(";")[0].strip().lower()
        declared_format = MIME_ALIASES.get(base_mime)
        if not declared_format:
            raise UploadValidationError(
                "Unsupported Content-Type. Allowed image MIME types: image/jpeg, image/png, image/webp."
            )
        if declared_format != expected_format:
            raise UploadValidationError(
                "File extension does not match declared Content-Type."
            )

        magic_format = _detect_magic_format(data)
        if magic_format != expected_format:
            raise UploadValidationError(
                "File content signature does not match the file extension."
            )

        try:
            with Image.open(io.BytesIO(data)) as img:
                img_format = (img.format or "").upper()
                if img_format == "JPG":
                    img_format = "JPEG"
                if img_format != expected_format:
                    raise UploadValidationError("Decoded image format mismatch.")
                width, height = img.size
                if width <= 0 or height <= 0 or max(width, height) > 12000:
                    raise UploadValidationError("Image dimensions are invalid or exceed limits.")
                img.verify()
        except UploadValidationError:
            raise
        except (UnidentifiedImageError, Image.DecompressionBombError, Exception) as exc:
            raise UploadValidationError(f"Uploaded file is not a valid image: {exc}") from exc

        stored_name = f"{uuid.uuid4().hex}{ext}"
        relative_storage = f"incidents/{incident_id}/{stored_name}"

        if cls.is_supabase_storage():
            cls._store_in_supabase(
                storage_path=relative_storage,
                content_type=canonical_mime,
                data=data,
            )
        else:
            upload_root = get_upload_root()
            target_dir = (upload_root / "incidents" / str(incident_id)).resolve()
            if not target_dir.is_relative_to(upload_root):
                raise UploadValidationError("Invalid upload target directory.")
            target_dir.mkdir(parents=True, exist_ok=True)

            target_path = (target_dir / stored_name).resolve()
            if not target_path.is_relative_to(target_dir):
                raise UploadValidationError("Invalid target file path.")

            target_path.write_bytes(data)

        return {
            "filename": safe_filename,
            "content_type": canonical_mime,
            "file_size": len(data),
            "storage_path": relative_storage,
        }

    @staticmethod
    def is_supabase_storage() -> bool:
        return (settings.STORAGE_BACKEND or "local").strip().lower() == "supabase"

    @staticmethod
    def _sanitize_storage_key(storage_path: str) -> str:
        if not storage_path or "\x00" in storage_path:
            raise UploadValidationError("Invalid media path.")
        normalized = storage_path.strip().lstrip("/")
        if ".." in PurePosixPath(normalized).parts or not _SAFE_STORAGE_KEY_RE.match(normalized):
            raise UploadValidationError("Access outside upload root is forbidden.", status_code=403)
        return normalized

    @staticmethod
    def _supabase_headers() -> dict:
        key = (settings.SUPABASE_SERVICE_ROLE_KEY or "").strip()
        if not key or not (settings.SUPABASE_URL or "").strip():
            raise UploadValidationError("Supabase Storage credentials are not configured.", status_code=500)
        return {
            "Authorization": f"Bearer {key}",
            "apikey": key,
        }

    @classmethod
    def _supabase_object_url(cls, storage_path: str) -> str:
        base_url = (settings.SUPABASE_URL or "").strip().rstrip("/")
        bucket = (settings.SUPABASE_STORAGE_BUCKET or "incident-evidence").strip().strip("/")
        clean_key = cls._sanitize_storage_key(storage_path)
        return f"{base_url}/storage/v1/object/{bucket}/{clean_key}"

    @classmethod
    def _store_in_supabase(cls, *, storage_path: str, content_type: str, data: bytes) -> None:
        url = cls._supabase_object_url(storage_path)
        headers = {
            **cls._supabase_headers(),
            "Content-Type": content_type,
            "x-upsert": "true",
        }
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(url, content=data, headers=headers)
        except httpx.HTTPError as exc:
            logger.error("Supabase Storage upload failed: %s", exc)
            raise UploadValidationError("Evidence storage service unavailable.", status_code=502) from exc

        if resp.status_code not in (200, 201):
            logger.error("Supabase Storage upload rejected with status %s", resp.status_code)
            raise UploadValidationError("Failed to persist incident evidence in object storage.", status_code=502)

    @classmethod
    def read_media_bytes(cls, storage_path: str) -> Optional[bytes]:
        if cls.is_supabase_storage():
            url = cls._supabase_object_url(storage_path)
            try:
                with httpx.Client(timeout=15.0) as client:
                    resp = client.get(url, headers=cls._supabase_headers())
            except httpx.HTTPError as exc:
                logger.error("Supabase Storage download failed: %s", exc)
                raise UploadValidationError("Evidence storage service unavailable.", status_code=502) from exc
            if resp.status_code in (400, 404):
                return None
            if resp.status_code != 200:
                logger.error("Supabase Storage download failed with status %s", resp.status_code)
                raise UploadValidationError("Failed to retrieve incident evidence from object storage.", status_code=502)
            return resp.content

        safe_path = cls.resolve_safe_media_path(storage_path)
        if not safe_path.exists():
            return None
        return safe_path.read_bytes()

    @classmethod
    def delete_media(cls, storage_path: str) -> None:
        if cls.is_supabase_storage():
            try:
                clean_key = cls._sanitize_storage_key(storage_path)
                base_url = (settings.SUPABASE_URL or "").strip().rstrip("/")
                bucket = (settings.SUPABASE_STORAGE_BUCKET or "incident-evidence").strip().strip("/")
                url = f"{base_url}/storage/v1/object/{bucket}"
                with httpx.Client(timeout=10.0) as client:
                    client.request("DELETE", url, json={"prefixes": [clean_key]}, headers=cls._supabase_headers())
            except Exception as exc:
                logger.warning("Best-effort Supabase Storage cleanup failed for %s: %s", storage_path, exc)
            return

        try:
            safe_path = cls.resolve_safe_media_path(storage_path)
            if safe_path.exists():
                safe_path.unlink()
        except Exception:
            pass

    @staticmethod
    def resolve_safe_media_path(storage_path: str) -> Path:
        if not storage_path or "\x00" in storage_path:
            raise UploadValidationError("Invalid media path.")
        upload_root = get_upload_root()
        candidate = (upload_root / storage_path).resolve()
        if not candidate.is_relative_to(upload_root):
            raise UploadValidationError("Access outside upload root is forbidden.", status_code=403)
        return candidate
