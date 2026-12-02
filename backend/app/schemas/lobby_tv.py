"""Lobby TV API schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field


class LobbyTvResponse(BaseModel):
    enabled: bool
    title: str
    source_type: str
    youtube_url: str = ""
    youtube_embed_url: str | None = None
    has_upload: bool = False
    media_url: str | None = None
    media_content_type: str | None = None
    updated_at: str | None = None
    note: str | None = None


class LobbyTvUpdateRequest(BaseModel):
    enabled: bool
    title: str = Field(default="Lobby TV", max_length=128)
    source_type: str = Field(default="none", max_length=16)
    youtube_url: str = Field(default="", max_length=512)
