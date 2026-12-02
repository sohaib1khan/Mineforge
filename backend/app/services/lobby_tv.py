"""Lobby TV monitor: YouTube link or uploaded video for the login page.

Public viewers only need the status payload and media bytes. Admins set the
source from the login-page config panel.
"""

from __future__ import annotations

import logging
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from sqlmodel import Session

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.models.lobby_tv import LobbyTvSettings
from app.services.audit import record_audit
from app.services.paths import resolve_under

logger = logging.getLogger(__name__)

SOURCE_NONE = "none"
SOURCE_YOUTUBE = "youtube"
SOURCE_UPLOAD = "upload"
ALLOWED_SOURCES = frozenset({SOURCE_NONE, SOURCE_YOUTUBE, SOURCE_UPLOAD})

_YOUTUBE_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "youtu.be",
        "www.youtu.be",
        "youtube-nocookie.com",
        "www.youtube-nocookie.com",
    }
)
_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,32}$")
_UPLOAD_TYPES = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".ogg": "video/ogg",
    ".ogv": "video/ogg",
}
_DEFAULT_MAX_MB = 256


def _utcnow() -> datetime:
    return datetime.now(UTC)


def media_dir(settings: Settings) -> Path:
    path = resolve_under(settings.app_data_dir, "lobby-tv")
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_or_create_settings(session: Session) -> LobbyTvSettings:
    """Return the singleton lobby TV row, creating defaults if needed."""

    row = session.get(LobbyTvSettings, 1)
    if row is not None:
        return row
    row = LobbyTvSettings(
        id=1,
        enabled=False,
        title="Lobby TV",
        source_type=SOURCE_NONE,
        youtube_url="",
        media_filename=None,
        media_content_type=None,
        updated_at=_utcnow(),
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def extract_youtube_id(url: str) -> str | None:
    """Parse a watch / share / embed YouTube URL into a video id."""

    raw = (url or "").strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parsed = urlparse(raw)
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    if host not in _YOUTUBE_HOSTS:
        return None
    path = parsed.path or ""
    query = parse_qs(parsed.query)

    if host in {"youtu.be", "www.youtu.be"}:
        candidate = path.strip("/").split("/", 1)[0]
    elif "/embed/" in path or "/live/" in path or "/shorts/" in path:
        candidate = path.rstrip("/").rsplit("/", 1)[-1]
    elif "v" in query and query["v"]:
        candidate = query["v"][0]
    else:
        candidate = path.strip("/").split("/", 1)[0] if path.strip("/") else ""

    if candidate and _VIDEO_ID_RE.fullmatch(candidate):
        return candidate
    return None


def youtube_embed_url(url: str) -> str | None:
    """Build a privacy-enhanced autoplay embed URL, or None if invalid."""

    video_id = extract_youtube_id(url)
    if not video_id:
        return None
    return (
        "https://www.youtube-nocookie.com/embed/"
        f"{video_id}?autoplay=1&mute=1&rel=0&modestbranding=1&playsinline=1"
    )


def _public_payload(row: LobbyTvSettings) -> dict[str, Any]:
    embed = None
    media_url = None
    if row.enabled and row.source_type == SOURCE_YOUTUBE:
        embed = youtube_embed_url(row.youtube_url)
    if row.enabled and row.source_type == SOURCE_UPLOAD and row.media_filename:
        media_url = "/api/lobby-tv/media"
    return {
        "enabled": bool(row.enabled),
        "title": row.title or "Lobby TV",
        "source_type": row.source_type,
        "youtube_url": row.youtube_url or "",
        "youtube_embed_url": embed,
        "has_upload": bool(row.media_filename),
        "media_url": media_url,
        "media_content_type": row.media_content_type,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "note": None,
    }


def read_lobby_tv(session: Session) -> dict[str, Any]:
    """Public status for the lobby monitor."""

    return _public_payload(get_or_create_settings(session))


def update_lobby_tv(
    session: Session,
    settings: Settings,
    *,
    enabled: bool,
    title: str,
    source_type: str,
    youtube_url: str,
    user_id: int,
    ip: str | None,
) -> dict[str, Any]:
    """Save lobby TV source settings (admin).

    Raises:
        AppError: invalid source or YouTube URL.
    """

    source = (source_type or SOURCE_NONE).strip().lower()
    if source not in ALLOWED_SOURCES:
        raise AppError("source_type must be none, youtube, or upload")
    cleaned_title = (title or "Lobby TV").strip()[:128] or "Lobby TV"
    cleaned_url = (youtube_url or "").strip()
    if source == SOURCE_YOUTUBE:
        if not extract_youtube_id(cleaned_url):
            raise AppError("Enter a valid YouTube watch, share, or embed link")
    if source == SOURCE_UPLOAD:
        row = get_or_create_settings(session)
        if not row.media_filename:
            raise AppError("Upload a video before selecting the upload source")

    row = get_or_create_settings(session)
    row.enabled = bool(enabled)
    row.title = cleaned_title
    row.source_type = source
    row.youtube_url = cleaned_url if source == SOURCE_YOUTUBE else row.youtube_url
    if source == SOURCE_NONE:
        row.enabled = False
    row.updated_at = _utcnow()
    session.add(row)
    record_audit(
        session,
        action="lobby_tv.update",
        user_id=user_id,
        details={
            "enabled": row.enabled,
            "source_type": row.source_type,
            "has_upload": bool(row.media_filename),
        },
        ip=ip,
    )
    session.commit()
    session.refresh(row)
    logger.info("Lobby TV updated source=%s enabled=%s", row.source_type, row.enabled)
    payload = _public_payload(row)
    payload["note"] = "Lobby TV settings saved."
    return payload


def save_upload(
    session: Session,
    settings: Settings,
    *,
    upload_path: Path,
    original_name: str,
    user_id: int,
    ip: str | None,
) -> dict[str, Any]:
    """Store an uploaded lobby video and switch the source to upload.

    Raises:
        AppError: unsupported type or empty file.
    """

    suffix = Path(original_name or upload_path.name).suffix.lower()
    content_type = _UPLOAD_TYPES.get(suffix)
    if content_type is None:
        raise AppError("Only .mp4, .webm, or .ogg video uploads are supported")
    if not upload_path.is_file() or upload_path.stat().st_size <= 0:
        raise AppError("Uploaded video is empty")

    dest_name = f"current{suffix}"
    dest = media_dir(settings) / dest_name
    for old in media_dir(settings).glob("current.*"):
        if old != dest:
            try:
                old.unlink()
            except OSError:
                logger.warning("Could not remove old lobby TV file %s", old)
    shutil.copyfile(upload_path, dest)

    row = get_or_create_settings(session)
    row.media_filename = dest_name
    row.media_content_type = content_type
    row.source_type = SOURCE_UPLOAD
    row.enabled = True
    row.updated_at = _utcnow()
    session.add(row)
    record_audit(
        session,
        action="lobby_tv.upload",
        user_id=user_id,
        details={"filename": dest_name, "content_type": content_type},
        ip=ip,
    )
    session.commit()
    session.refresh(row)
    payload = _public_payload(row)
    payload["note"] = "Video uploaded. Lobby TV is on."
    return payload


def clear_upload(
    session: Session,
    settings: Settings,
    *,
    user_id: int,
    ip: str | None,
) -> dict[str, Any]:
    """Remove the uploaded file and fall back to none/youtube."""

    row = get_or_create_settings(session)
    if row.media_filename:
        path = media_dir(settings) / row.media_filename
        if path.is_file():
            try:
                path.unlink()
            except OSError:
                logger.warning("Could not delete lobby TV media %s", path)
    row.media_filename = None
    row.media_content_type = None
    if row.source_type == SOURCE_UPLOAD:
        row.source_type = SOURCE_NONE
        row.enabled = False
    row.updated_at = _utcnow()
    session.add(row)
    record_audit(
        session,
        action="lobby_tv.clear_upload",
        user_id=user_id,
        ip=ip,
    )
    session.commit()
    session.refresh(row)
    payload = _public_payload(row)
    payload["note"] = "Uploaded lobby video removed."
    return payload


def resolve_media_file(session: Session, settings: Settings) -> tuple[Path, str]:
    """Return the on-disk media path and content type for public streaming.

    Raises:
        NotFoundError: no uploaded file is configured or the file is missing.
        AppError: lobby TV is not set to play an upload.
    """

    row = get_or_create_settings(session)
    if not row.enabled or row.source_type != SOURCE_UPLOAD or not row.media_filename:
        raise NotFoundError("No lobby TV video is available")
    path = resolve_under(settings.app_data_dir, "lobby-tv", row.media_filename)
    if not path.is_file():
        raise NotFoundError("Lobby TV video file is missing")
    content_type = row.media_content_type or "application/octet-stream"
    return path, content_type


def upload_max_bytes(settings: Settings) -> int:
    """Cap lobby uploads below the general upload limit when needed."""

    return min(settings.upload_max_mb, _DEFAULT_MAX_MB) * 1024 * 1024
