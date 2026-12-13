"""Cloud-pluggable Media Library endpoints (search, tags, folders, metadata, presigned preview)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse

from core.cloud_storage import StoragePathError
from core.contracts import new_id, utc_now
from core.os_contracts import (
    MediaFolderSummary,
    MediaLibraryCreateRequest,
    MediaLibraryItem,
    MediaLibraryUpdateRequest,
    MediaPreviewResponse,
    MediaType,
)

router = APIRouter(prefix="/api/v1/library", tags=["media-library"])

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_filename(raw: str | None, default_ext: str = ".bin") -> str:
    name = Path(raw or f"asset{default_ext}").name
    cleaned = _SAFE_FILENAME_RE.sub("_", name).strip("._")
    return cleaned or f"asset{default_ext}"


def _infer_media_type(mime_type: str) -> MediaType:
    low = mime_type.lower()
    if low.startswith("video/"):
        return MediaType.VIDEO
    if low.startswith("image/"):
        return MediaType.IMAGE
    if low.startswith("audio/"):
        return MediaType.AUDIO
    if "subrip" in low or "vtt" in low:
        return MediaType.SUBTITLE
    return MediaType.DOCUMENT


@router.get("/items", response_model=list[MediaLibraryItem])
async def list_library_items(
    request: Request,
    q: str | None = Query(default=None),
    folder: str | None = Query(default=None),
    media_type: MediaType | None = Query(default=None),
    tag: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[MediaLibraryItem]:
    """Search and filter Media Library items by query, folder, media_type, or tag."""
    repo = request.app.state.repository
    return repo.list_media_items(
        q=q,
        folder=folder,
        media_type=media_type.value if media_type else None,
        tag=tag,
        limit=limit,
        offset=offset,
    )


@router.get("/folders", response_model=list[MediaFolderSummary])
async def list_library_folders(request: Request) -> list[MediaFolderSummary]:
    """Return folder counts across Media Library."""
    return request.app.state.repository.list_media_folders()


@router.post("/items", response_model=MediaLibraryItem, status_code=201)
async def create_library_item(
    payload: MediaLibraryCreateRequest,
    request: Request,
) -> MediaLibraryItem:
    """Create a Media Library item and store inline content if provided."""
    repo = request.app.state.repository
    storage = request.app.state.cloud_storage
    asset_id = new_id("med")
    safe_name = _safe_filename(payload.filename or f"{payload.title}.txt", ".txt")
    key = f"{payload.folder.strip('/')}/{asset_id}_{safe_name}"
    raw_bytes = (payload.inline_text or "").encode("utf-8")

    try:
        stored = storage.put_bytes(key, raw_bytes, content_type=payload.mime_type)
    except StoragePathError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    now = utc_now()
    item = MediaLibraryItem(
        asset_id=asset_id,
        project_id=payload.project_id,
        title=payload.title,
        folder=payload.folder,
        tags=payload.tags,
        media_type=payload.media_type,
        mime_type=payload.mime_type,
        storage_provider=stored["storage_provider"],
        storage_key=stored["storage_key"],
        size_bytes=stored["size_bytes"],
        sha256_hash=stored["sha256_hash"],
        metadata=payload.metadata,
        created_at=now,
        updated_at=now,
    )
    return repo.save_media_item(item)


@router.post("/upload", response_model=MediaLibraryItem, status_code=201)
async def upload_library_file(
    request: Request,
    file: Annotated[UploadFile, File(...)],
    title: Annotated[str | None, Form()] = None,
    folder: Annotated[str, Form()] = "general",
    tags: Annotated[str, Form()] = "",
    project_id: Annotated[str | None, Form()] = None,
) -> MediaLibraryItem:
    """Upload binary media to S3/R2 (or local fallback) and index metadata."""
    repo = request.app.state.repository
    storage = request.app.state.cloud_storage
    asset_id = new_id("med")
    safe_name = _safe_filename(file.filename)
    content_type = file.content_type or "application/octet-stream"
    data = await file.read()
    key = f"{folder.strip('/')}/{asset_id}_{safe_name}"

    try:
        stored = storage.put_bytes(key, data, content_type=content_type)
    except StoragePathError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    now = utc_now()
    item = MediaLibraryItem(
        asset_id=asset_id,
        project_id=project_id,
        title=(title or safe_name)[:200],
        folder=folder,
        tags=tag_list,
        media_type=_infer_media_type(content_type),
        mime_type=content_type,
        storage_provider=stored["storage_provider"],
        storage_key=stored["storage_key"],
        size_bytes=stored["size_bytes"],
        sha256_hash=stored["sha256_hash"],
        metadata={"original_filename": safe_name},
        created_at=now,
        updated_at=now,
    )
    return repo.save_media_item(item)


@router.get("/items/{asset_id}", response_model=MediaLibraryItem)
async def get_library_item(asset_id: str, request: Request) -> MediaLibraryItem:
    item = request.app.state.repository.get_media_item(asset_id)
    if item is None:
        raise HTTPException(status_code=404, detail=f"Media item '{asset_id}' not found.")
    return item


@router.patch("/items/{asset_id}", response_model=MediaLibraryItem)
async def update_library_item(
    asset_id: str,
    payload: MediaLibraryUpdateRequest,
    request: Request,
) -> MediaLibraryItem:
    repo = request.app.state.repository
    item = repo.get_media_item(asset_id)
    if item is None:
        raise HTTPException(status_code=404, detail=f"Media item '{asset_id}' not found.")
    updated = item.model_copy(
        update={
            "title": payload.title if payload.title is not None else item.title,
            "folder": payload.folder if payload.folder is not None else item.folder,
            "tags": payload.tags if payload.tags is not None else item.tags,
            "metadata": payload.metadata if payload.metadata is not None else item.metadata,
            "updated_at": utc_now(),
        }
    )
    return repo.save_media_item(updated)


@router.delete("/items/{asset_id}")
async def delete_library_item(asset_id: str, request: Request) -> dict[str, object]:
    repo = request.app.state.repository
    storage = request.app.state.cloud_storage
    item = repo.get_media_item(asset_id)
    if item is None:
        raise HTTPException(status_code=404, detail=f"Media item '{asset_id}' not found.")
    try:
        storage.delete_object(item.storage_key)
    except StoragePathError:
        pass
    repo.delete_media_item(asset_id)
    return {"deleted": True, "asset_id": asset_id}


@router.get("/items/{asset_id}/preview", response_model=MediaPreviewResponse)
async def get_library_preview(
    asset_id: str,
    request: Request,
    expires_in_seconds: int = Query(default=3600, ge=60, le=86400),
) -> MediaPreviewResponse:
    """Return presigned S3/R2 URL or local streaming fallback URL."""
    repo = request.app.state.repository
    storage = request.app.state.cloud_storage
    item = repo.get_media_item(asset_id)
    if item is None:
        raise HTTPException(status_code=404, detail=f"Media item '{asset_id}' not found.")

    fallback = f"/api/v1/library/items/{asset_id}/content"
    preview_url, provider = storage.get_presigned_url(
        item.storage_key,
        fallback_url=fallback,
        expires_in_seconds=expires_in_seconds,
    )
    cloud_status = "LIVE" if storage.is_cloud_configured and provider in {"s3", "r2"} else "CREDENTIALS_REQUIRED"
    return MediaPreviewResponse(
        asset_id=asset_id,
        preview_url=preview_url,
        storage_provider=provider,
        cloud_status=cloud_status,
        expires_in_seconds=expires_in_seconds,
    )


@router.get("/items/{asset_id}/content")
async def stream_library_item_content(asset_id: str, request: Request) -> FileResponse:
    """Stream local fallback object bytes safely when S3/R2 presigned URLs are not configured."""
    repo = request.app.state.repository
    storage = request.app.state.cloud_storage
    item = repo.get_media_item(asset_id)
    if item is None:
        raise HTTPException(status_code=404, detail=f"Media item '{asset_id}' not found.")
    try:
        path = storage.get_local_path(item.storage_key)
    except StoragePathError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail=f"Media object missing locally for '{asset_id}'.")
    return FileResponse(path=path, media_type=item.mime_type, filename=path.name)
