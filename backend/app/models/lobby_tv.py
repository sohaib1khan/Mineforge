"""Lobby TV / monitor settings and playlist items on the login page."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlmodel import Field, SQLModel


class LobbyTvSettings(SQLModel, table=True):
    """Singleton row (id=1) for the lobby monitor."""

    __tablename__ = "lobby_tv_settings"

    id: int | None = Field(default=None, primary_key=True)
    enabled: bool = Field(default=False)
    title: str = Field(default="Lobby TV", max_length=128)
    # When a clip ends: manual, next (rotate playlist), or replay (loop current).
    playback_mode: str = Field(default="next", max_length=16)
    splash_enabled: bool = Field(default=True)
    splash_message: str = Field(
        default="Welcome to MineForge.\nYour host welcomes you.",
        max_length=280,
    )
    # Legacy single-source fields kept so older DBs still load; playlist is authoritative.
    source_type: str = Field(default="none", max_length=16)
    youtube_url: str = Field(default="", max_length=512)
    media_filename: str | None = Field(default=None, max_length=255)
    media_content_type: str | None = Field(default=None, max_length=128)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class LobbyTvItem(SQLModel, table=True):
    """One YouTube link or uploaded clip in the lobby playlist."""

    __tablename__ = "lobby_tv_items"

    id: int | None = Field(default=None, primary_key=True)
    position: int = Field(default=0, index=True)
    kind: str = Field(max_length=16)
    label: str = Field(default="", max_length=128)
    youtube_url: str = Field(default="", max_length=512)
    media_filename: str | None = Field(default=None, max_length=255)
    media_content_type: str | None = Field(default=None, max_length=128)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
