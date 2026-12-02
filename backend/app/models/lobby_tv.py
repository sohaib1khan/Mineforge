"""Lobby TV / monitor settings shown on the public login page."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlmodel import Field, SQLModel


class LobbyTvSettings(SQLModel, table=True):
    """Singleton row (id=1) for the lobby monitor source."""

    __tablename__ = "lobby_tv_settings"

    id: int | None = Field(default=None, primary_key=True)
    enabled: bool = Field(default=False)
    title: str = Field(default="Lobby TV", max_length=128)
    source_type: str = Field(default="none", max_length=16)
    youtube_url: str = Field(default="", max_length=512)
    media_filename: str | None = Field(default=None, max_length=255)
    media_content_type: str | None = Field(default=None, max_length=128)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
