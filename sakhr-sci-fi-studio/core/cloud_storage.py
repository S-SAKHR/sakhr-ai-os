"""Pluggable Cloud Object Storage service (S3 / Cloudflare R2 via boto3 + local dev fallback)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from core.config import StudioSettings


class StoragePathError(ValueError):
    """Raised when an object key attempts path traversal outside the storage root."""


class CloudStorageService:
    """Unified object storage abstraction supporting S3/Cloudflare R2 and local fallback."""

    def __init__(self, settings: StudioSettings) -> None:
        self.bucket = (settings.s3_bucket or "").strip() or None
        self.endpoint_url = (settings.s3_endpoint_url or "").strip() or None
        self.access_key_id = (settings.s3_access_key_id or "").strip() or None
        self.secret_access_key = (settings.s3_secret_access_key or "").strip() or None
        self.region = (settings.s3_region or "auto").strip()
        self.local_root = (Path(settings.storage_dir) / "media_objects").resolve()
        self.local_root.mkdir(parents=True, exist_ok=True)
        self._s3_client: Any = None

        if self.is_cloud_configured:
            try:
                import boto3  # type: ignore[import-not-found]
                from botocore.config import Config  # type: ignore[import-not-found]

                self._s3_client = boto3.client(
                    "s3",
                    endpoint_url=self.endpoint_url,
                    aws_access_key_id=self.access_key_id,
                    aws_secret_access_key=self.secret_access_key,
                    region_name=self.region,
                    config=Config(signature_version="s3v4"),
                )
            except ImportError:
                self._s3_client = None

    @property
    def is_cloud_configured(self) -> bool:
        """True when S3/R2 bucket and credentials are configured."""
        return bool(self.bucket and self.access_key_id and self.secret_access_key)

    @property
    def provider_name(self) -> str:
        """Return active storage provider label ('r2', 's3', or 'local')."""
        if not self.is_cloud_configured or self._s3_client is None:
            return "local"
        if self.endpoint_url and "r2.cloudflarestorage.com" in self.endpoint_url.lower():
            return "r2"
        return "s3"

    def _sanitize_key(self, key: str) -> str:
        clean = key.strip().lstrip("/")
        if not clean or ".." in clean.split("/") or "\\" in clean:
            raise StoragePathError(f"Unsafe object storage key '{key}'.")
        return clean

    def get_local_path(self, key: str) -> Path:
        """Resolve a local fallback path with strict canonical containment."""
        clean = self._sanitize_key(key)
        resolved = (self.local_root / clean).resolve()
        try:
            resolved.relative_to(self.local_root)
        except ValueError as exc:
            raise StoragePathError(f"Resolved storage path escapes local root for '{key}'.") from exc
        return resolved

    def put_bytes(self, key: str, data: bytes, *, content_type: str = "application/octet-stream") -> dict[str, Any]:
        """Store object bytes in S3/R2 when active, otherwise in local fallback directory."""
        clean = self._sanitize_key(key)
        sha256_hex = hashlib.sha256(data).hexdigest()

        if self._s3_client is not None and self.bucket:
            self._s3_client.put_object(
                Bucket=self.bucket,
                Key=clean,
                Body=data,
                ContentType=content_type,
            )
            return {
                "storage_provider": self.provider_name,
                "storage_key": clean,
                "size_bytes": len(data),
                "sha256_hash": sha256_hex,
            }

        target = self.get_local_path(clean)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return {
            "storage_provider": "local",
            "storage_key": clean,
            "size_bytes": len(data),
            "sha256_hash": sha256_hex,
        }

    def get_presigned_url(
        self,
        key: str,
        *,
        fallback_url: str,
        expires_in_seconds: int = 3600,
    ) -> tuple[str, str]:
        """Return (preview_url, storage_provider) using S3/R2 presigned URL or local endpoint."""
        clean = self._sanitize_key(key)
        if self._s3_client is not None and self.bucket:
            url = self._s3_client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket, "Key": clean},
                ExpiresIn=expires_in_seconds,
            )
            return str(url), self.provider_name
        return fallback_url, "local"

    def delete_object(self, key: str) -> None:
        """Delete object from configured cloud bucket and/or local fallback store."""
        clean = self._sanitize_key(key)
        if self._s3_client is not None and self.bucket:
            self._s3_client.delete_object(Bucket=self.bucket, Key=clean)
        local_path = self.get_local_path(clean)
        if local_path.exists() and local_path.is_file():
            local_path.unlink()
