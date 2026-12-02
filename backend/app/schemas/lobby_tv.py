"""Lobby TV API schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class LobbyTvItemResponse(BaseModel):
    id: int
    position: int
    kind: str
    label: str
    youtube_url: str = ""
    youtube_embed_url: str | None = None
    media_url: str | None = None
    media_content_type: str | None = None


class LobbyTvResponse(BaseModel):
    enabled: bool
    title: str
    playback_mode: str = "next"
    splash_enabled: bool = True
    splash_message: str = "Welcome to MineForge.\nYour host welcomes you."
    items: list[LobbyTvItemResponse] = Field(default_factory=list)
    item_count: int = 0
    updated_at: str | None = None
    note: str | None = None


class LobbyTvUpdateRequest(BaseModel):
    enabled: bool
    title: str = Field(default="Lobby TV", max_length=128)
    playback_mode: Literal["manual", "next", "replay"] = "next"
    splash_enabled: bool = True
    splash_message: str = Field(
        default="Welcome to MineForge.\nYour host welcomes you.",
        max_length=280,
    )


class LobbyTvYoutubeAddRequest(BaseModel):
    youtube_url: str = Field(min_length=1, max_length=512)
    label: str = Field(default="", max_length=128)
