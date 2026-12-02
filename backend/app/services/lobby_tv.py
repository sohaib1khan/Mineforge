"""Lobby TV monitor: playlist of YouTube links and uploaded clips.

Public viewers get the playlist payload and can stream upload media by item id.
Admins add/remove items and toggle the monitor from the login-page panel.
"""

from __future__ import annotations

import logging
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from sqlalchemy import text
from sqlmodel import Session, col, select

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.models.lobby_tv import LobbyTvItem, LobbyTvSettings
from app.services.audit import record_audit
from app.services.paths import resolve_under

logger = logging.getLogger(__name__)

KIND_YOUTUBE = "youtube"
KIND_UPLOAD = "upload"
ALLOWED_KINDS = frozenset({KIND_YOUTUBE, KIND_UPLOAD})

PLAYBACK_MANUAL = "manual"
PLAYBACK_NEXT = "next"
PLAYBACK_REPLAY = "replay"
ALLOWED_PLAYBACK = frozenset({PLAYBACK_MANUAL, PLAYBACK_NEXT, PLAYBACK_REPLAY})
DEFAULT_SPLASH_MESSAGE = "Welcome to MineForge.\nYour host welcomes you."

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
_MAX_PLAYLIST = 20


def _utcnow() -> datetime:
    return datetime.now(UTC)


def media_dir(settings: Settings) -> Path:
    path = resolve_under(settings.app_data_dir, "lobby-tv")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _ensure_settings_columns(session: Session) -> None:
    """Add newer lobby_tv_settings columns on DBs that only ran create_all."""

    bind = session.get_bind()
    if bind is None:
        return
    with bind.connect() as conn:
        rows = conn.execute(text("PRAGMA table_info(lobby_tv_settings)")).fetchall()
        columns = {str(row[1]) for row in rows}
        if not columns:
            return
        added: list[str] = []
        if "playback_mode" not in columns:
            conn.execute(
                text(
                    "ALTER TABLE lobby_tv_settings "
                    "ADD COLUMN playback_mode VARCHAR(16) NOT NULL DEFAULT 'next'"
                )
            )
            added.append("playback_mode")
        if "splash_enabled" not in columns:
            conn.execute(
                text(
                    "ALTER TABLE lobby_tv_settings "
                    "ADD COLUMN splash_enabled BOOLEAN NOT NULL DEFAULT 1"
                )
            )
            added.append("splash_enabled")
        if "splash_message" not in columns:
            conn.execute(
                text(
                    "ALTER TABLE lobby_tv_settings "
                    "ADD COLUMN splash_message VARCHAR(280) NOT NULL "
                    "DEFAULT 'Welcome to MineForge. Your host welcomes you.'"
                )
            )
            added.append("splash_message")
        if added:
            conn.commit()
            logger.info("Added lobby_tv_settings columns: %s", ", ".join(added))


def get_or_create_settings(session: Session) -> LobbyTvSettings:
    """Return the singleton lobby TV row, creating defaults if needed."""

    _ensure_settings_columns(session)
    row = session.get(LobbyTvSettings, 1)
    if row is not None:
        dirty = False
        mode = getattr(row, "playback_mode", None) or PLAYBACK_NEXT
        if mode not in ALLOWED_PLAYBACK:
            row.playback_mode = PLAYBACK_NEXT
            dirty = True
        if getattr(row, "splash_message", None) is None:
            row.splash_message = DEFAULT_SPLASH_MESSAGE
            dirty = True
        if dirty:
            session.add(row)
            session.commit()
            session.refresh(row)
        return row
    row = LobbyTvSettings(
        id=1,
        enabled=False,
        title="Lobby TV",
        playback_mode=PLAYBACK_NEXT,
        splash_enabled=True,
        splash_message=DEFAULT_SPLASH_MESSAGE,
        source_type="none",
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


def youtube_embed_url(url: str, *, playback_mode: str = PLAYBACK_NEXT) -> str | None:
    """Build a privacy-enhanced autoplay embed URL, or None if invalid.

    enablejsapi lets the lobby monitor detect clip end without loading the
    YouTube IFrame API script (blocked by CSP). Replay mode also sets loop.
    """

    video_id = extract_youtube_id(url)
    if not video_id:
        return None
    params = [
        "autoplay=1",
        "mute=1",
        "rel=0",
        "modestbranding=1",
        "playsinline=1",
        "enablejsapi=1",
    ]
    if playback_mode == PLAYBACK_REPLAY:
        # YouTube only honors loop when playlist includes the same video id.
        params.append("loop=1")
        params.append(f"playlist={video_id}")
    return "https://www.youtube-nocookie.com/embed/" f"{video_id}?{'&'.join(params)}"


def list_items(session: Session) -> list[LobbyTvItem]:
    """Return playlist items ordered by position then id."""

    return list(
        session.exec(
            select(LobbyTvItem).order_by(col(LobbyTvItem.position), col(LobbyTvItem.id))
        ).all()
    )


def _migrate_legacy_if_needed(session: Session, settings: Settings) -> None:
    """One-shot: move old singleton YouTube/upload into playlist rows."""

    if list_items(session):
        return
    row = get_or_create_settings(session)
    position = 0
    migrated = False

    if row.youtube_url and extract_youtube_id(row.youtube_url):
        session.add(
            LobbyTvItem(
                position=position,
                kind=KIND_YOUTUBE,
                label="YouTube",
                youtube_url=row.youtube_url.strip(),
                media_filename=None,
                media_content_type=None,
                created_at=_utcnow(),
            )
        )
        position += 1
        migrated = True

    if row.media_filename:
        old_path = media_dir(settings) / row.media_filename
        suffix = Path(row.media_filename).suffix.lower() or ".mp4"
        item = LobbyTvItem(
            position=position,
            kind=KIND_UPLOAD,
            label="Upload",
            youtube_url="",
            media_filename=None,
            media_content_type=row.media_content_type,
            created_at=_utcnow(),
        )
        session.add(item)
        session.flush()
        dest_name = f"item-{item.id}{suffix}"
        dest = media_dir(settings) / dest_name
        if old_path.is_file():
            try:
                if old_path.resolve() != dest.resolve():
                    shutil.copyfile(old_path, dest)
            except OSError:
                logger.warning("Could not copy legacy lobby TV file %s", old_path)
        item.media_filename = dest_name
        session.add(item)
        migrated = True

    if migrated:
        row.updated_at = _utcnow()
        session.add(row)
        session.commit()
        logger.info("Migrated legacy lobby TV source into playlist")


def _item_payload(item: LobbyTvItem, *, playback_mode: str) -> dict[str, Any]:
    embed = None
    media_url = None
    if item.kind == KIND_YOUTUBE:
        embed = youtube_embed_url(item.youtube_url, playback_mode=playback_mode)
    if item.kind == KIND_UPLOAD and item.media_filename and item.id is not None:
        media_url = f"/api/lobby-tv/media/{item.id}"
    return {
        "id": item.id,
        "position": item.position,
        "kind": item.kind,
        "label": item.label or "",
        "youtube_url": item.youtube_url or "",
        "youtube_embed_url": embed,
        "media_url": media_url,
        "media_content_type": item.media_content_type,
    }


def _public_payload(session: Session, row: LobbyTvSettings) -> dict[str, Any]:
    mode = getattr(row, "playback_mode", None) or PLAYBACK_NEXT
    if mode not in ALLOWED_PLAYBACK:
        mode = PLAYBACK_NEXT
    splash_message = (getattr(row, "splash_message", None) or "").strip()
    if not splash_message:
        splash_message = DEFAULT_SPLASH_MESSAGE
    items = [_item_payload(item, playback_mode=mode) for item in list_items(session)]
    return {
        "enabled": bool(row.enabled),
        "title": row.title or "Lobby TV",
        "playback_mode": mode,
        "splash_enabled": bool(getattr(row, "splash_enabled", True)),
        "splash_message": splash_message[:280],
        "items": items,
        "item_count": len(items),
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "note": None,
    }


def read_lobby_tv(session: Session, settings: Settings) -> dict[str, Any]:
    """Public status for the lobby monitor playlist."""

    _migrate_legacy_if_needed(session, settings)
    return _public_payload(session, get_or_create_settings(session))


def update_lobby_tv(
    session: Session,
    settings: Settings,
    *,
    enabled: bool,
    title: str,
    playback_mode: str,
    splash_enabled: bool,
    splash_message: str,
    user_id: int,
    ip: str | None,
) -> dict[str, Any]:
    """Save lobby TV title/enabled/playback/splash (admin).

    Raises:
        AppError: enabling with an empty playlist or invalid playback mode.
    """

    _migrate_legacy_if_needed(session, settings)
    cleaned_title = (title or "Lobby TV").strip()[:128] or "Lobby TV"
    mode = (playback_mode or PLAYBACK_NEXT).strip().lower()
    if mode not in ALLOWED_PLAYBACK:
        raise AppError("playback_mode must be manual, next, or replay")
    cleaned_splash = (splash_message or "").strip()[:280] or DEFAULT_SPLASH_MESSAGE
    row = get_or_create_settings(session)
    items = list_items(session)
    want_enabled = bool(enabled)
    if want_enabled and not items:
        raise AppError("Add at least one video before turning the lobby TV on")
    row.enabled = want_enabled
    row.title = cleaned_title
    row.playback_mode = mode
    row.splash_enabled = bool(splash_enabled)
    row.splash_message = cleaned_splash
    row.updated_at = _utcnow()
    session.add(row)
    record_audit(
        session,
        action="lobby_tv.update",
        user_id=user_id,
        details={
            "enabled": row.enabled,
            "playback_mode": row.playback_mode,
            "splash_enabled": row.splash_enabled,
            "item_count": len(items),
        },
        ip=ip,
    )
    session.commit()
    session.refresh(row)
    logger.info(
        "Lobby TV updated enabled=%s playback=%s splash=%s items=%s",
        row.enabled,
        row.playback_mode,
        row.splash_enabled,
        len(items),
    )
    payload = _public_payload(session, row)
    payload["note"] = "Lobby TV settings saved."
    return payload


def _next_position(session: Session) -> int:
    items = list_items(session)
    if not items:
        return 0
    return max(item.position for item in items) + 1


def _ensure_room(session: Session) -> None:
    if len(list_items(session)) >= _MAX_PLAYLIST:
        raise AppError(f"Playlist is full (max {_MAX_PLAYLIST} videos)")


def add_youtube(
    session: Session,
    settings: Settings,
    *,
    youtube_url: str,
    label: str,
    user_id: int,
    ip: str | None,
) -> dict[str, Any]:
    """Append a YouTube link to the playlist and turn the TV on.

    Raises:
        AppError: invalid URL or playlist full.
    """

    _migrate_legacy_if_needed(session, settings)
    cleaned_url = (youtube_url or "").strip()
    if not extract_youtube_id(cleaned_url):
        raise AppError("Enter a valid YouTube watch, share, or embed link")
    _ensure_room(session)
    cleaned_label = (label or "").strip()[:128] or "YouTube"

    item = LobbyTvItem(
        position=_next_position(session),
        kind=KIND_YOUTUBE,
        label=cleaned_label,
        youtube_url=cleaned_url,
        media_filename=None,
        media_content_type=None,
        created_at=_utcnow(),
    )
    session.add(item)

    row = get_or_create_settings(session)
    row.enabled = True
    row.updated_at = _utcnow()
    session.add(row)
    record_audit(
        session,
        action="lobby_tv.add_youtube",
        user_id=user_id,
        details={"label": cleaned_label},
        ip=ip,
    )
    session.commit()
    session.refresh(row)
    payload = _public_payload(session, row)
    payload["note"] = "YouTube video added to the playlist."
    return payload


def add_upload(
    session: Session,
    settings: Settings,
    *,
    upload_path: Path,
    original_name: str,
    user_id: int,
    ip: str | None,
) -> dict[str, Any]:
    """Append an uploaded clip to the playlist and turn the TV on.

    Raises:
        AppError: unsupported type, empty file, or playlist full.
    """

    _migrate_legacy_if_needed(session, settings)
    suffix = Path(original_name or upload_path.name).suffix.lower()
    content_type = _UPLOAD_TYPES.get(suffix)
    if content_type is None:
        raise AppError("Only .mp4, .webm, or .ogg video uploads are supported")
    if not upload_path.is_file() or upload_path.stat().st_size <= 0:
        raise AppError("Uploaded video is empty")
    _ensure_room(session)

    stem = Path(original_name or "clip").stem.strip()[:80] or "Upload"
    item = LobbyTvItem(
        position=_next_position(session),
        kind=KIND_UPLOAD,
        label=stem,
        youtube_url="",
        media_filename=None,
        media_content_type=content_type,
        created_at=_utcnow(),
    )
    session.add(item)
    session.flush()
    if item.id is None:
        raise AppError("Could not create playlist item")

    dest_name = f"item-{item.id}{suffix}"
    dest = media_dir(settings) / dest_name
    shutil.copyfile(upload_path, dest)
    item.media_filename = dest_name
    session.add(item)

    row = get_or_create_settings(session)
    row.enabled = True
    row.updated_at = _utcnow()
    session.add(row)
    record_audit(
        session,
        action="lobby_tv.add_upload",
        user_id=user_id,
        details={"filename": dest_name, "content_type": content_type},
        ip=ip,
    )
    session.commit()
    session.refresh(row)
    payload = _public_payload(session, row)
    payload["note"] = "Video uploaded and added to the playlist."
    return payload


def remove_item(
    session: Session,
    settings: Settings,
    *,
    item_id: int,
    user_id: int,
    ip: str | None,
) -> dict[str, Any]:
    """Remove one playlist item and its file if it was an upload.

    Raises:
        NotFoundError: unknown item id.
    """

    _migrate_legacy_if_needed(session, settings)
    items = list_items(session)
    item = next((row for row in items if row.id == item_id), None)
    if item is None:
        raise NotFoundError("Playlist item not found")

    if item.kind == KIND_UPLOAD and item.media_filename:
        path = media_dir(settings) / item.media_filename
        if path.is_file():
            try:
                path.unlink()
            except OSError:
                logger.warning("Could not delete lobby TV media %s", path)

    remaining = [row for row in items if row.id != item_id]
    session.delete(item)
    for index, left in enumerate(remaining):
        left.position = index
        session.add(left)

    row = get_or_create_settings(session)
    if not remaining:
        row.enabled = False
    row.updated_at = _utcnow()
    session.add(row)
    record_audit(
        session,
        action="lobby_tv.remove_item",
        user_id=user_id,
        details={"item_id": item_id, "remaining": len(remaining)},
        ip=ip,
    )
    session.commit()
    session.refresh(row)
    payload = _public_payload(session, row)
    payload["note"] = "Removed from playlist."
    return payload


def move_item(
    session: Session,
    settings: Settings,
    *,
    item_id: int,
    direction: str,
    user_id: int,
    ip: str | None,
) -> dict[str, Any]:
    """Swap an item one step up or down in the playlist.

    Raises:
        NotFoundError: unknown item.
        AppError: bad direction or already at edge.
    """

    _migrate_legacy_if_needed(session, settings)
    direction_clean = (direction or "").strip().lower()
    if direction_clean not in {"up", "down"}:
        raise AppError("direction must be up or down")

    items = list_items(session)
    index = next((i for i, item in enumerate(items) if item.id == item_id), None)
    if index is None:
        raise NotFoundError("Playlist item not found")
    swap_with = index - 1 if direction_clean == "up" else index + 1
    if swap_with < 0 or swap_with >= len(items):
        raise AppError("Item is already at the edge of the playlist")

    a, b = items[index], items[swap_with]
    a.position, b.position = b.position, a.position
    session.add(a)
    session.add(b)

    row = get_or_create_settings(session)
    row.updated_at = _utcnow()
    session.add(row)
    record_audit(
        session,
        action="lobby_tv.move_item",
        user_id=user_id,
        details={"item_id": item_id, "direction": direction_clean},
        ip=ip,
    )
    session.commit()
    session.refresh(row)
    payload = _public_payload(session, row)
    payload["note"] = "Playlist order updated."
    return payload


def resolve_media_file(
    session: Session, settings: Settings, item_id: int
) -> tuple[Path, str]:
    """Return the on-disk media path and content type for a playlist upload.

    Raises:
        NotFoundError: item missing, not an upload, or file gone.
    """

    _migrate_legacy_if_needed(session, settings)
    item = session.get(LobbyTvItem, item_id)
    if item is None or item.kind != KIND_UPLOAD or not item.media_filename:
        raise NotFoundError("No lobby TV video is available")
    path = resolve_under(settings.app_data_dir, "lobby-tv", item.media_filename)
    if not path.is_file():
        raise NotFoundError("Lobby TV video file is missing")
    content_type = item.media_content_type or "application/octet-stream"
    return path, content_type


def upload_max_bytes(settings: Settings) -> int:
    """Cap lobby uploads below the general upload limit when needed."""

    return min(settings.upload_max_mb, _DEFAULT_MAX_MB) * 1024 * 1024
