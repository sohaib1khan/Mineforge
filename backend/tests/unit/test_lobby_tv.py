"""Lobby TV YouTube parsing and settings updates."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import get_engine
from app.services import lobby_tv as lobby_tv_service
from sqlmodel import Session


def test_extract_youtube_id_variants() -> None:
    assert (
        lobby_tv_service.extract_youtube_id(
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        )
        == "dQw4w9WgXcQ"
    )
    assert lobby_tv_service.extract_youtube_id("https://youtu.be/dQw4w9WgXcQ") == (
        "dQw4w9WgXcQ"
    )
    assert (
        lobby_tv_service.extract_youtube_id("https://www.youtube.com/embed/dQw4w9WgXcQ")
        == "dQw4w9WgXcQ"
    )
    assert (
        lobby_tv_service.extract_youtube_id("https://example.com/watch?v=nope") is None
    )


def test_update_lobby_tv_youtube(app_data_dir: Path) -> None:
    del app_data_dir
    settings = get_settings()
    with Session(get_engine()) as session:
        result = lobby_tv_service.update_lobby_tv(
            session,
            settings,
            enabled=True,
            title="Event screen",
            source_type="youtube",
            youtube_url="https://youtu.be/dQw4w9WgXcQ",
            user_id=1,
            ip=None,
        )
    assert result["enabled"] is True
    assert result["source_type"] == "youtube"
    assert result["youtube_embed_url"]
    assert "youtube-nocookie.com/embed/dQw4w9WgXcQ" in result["youtube_embed_url"]


def test_update_lobby_tv_rejects_bad_youtube(app_data_dir: Path) -> None:
    del app_data_dir
    settings = get_settings()
    with Session(get_engine()) as session:
        with pytest.raises(AppError, match="valid YouTube"):
            lobby_tv_service.update_lobby_tv(
                session,
                settings,
                enabled=True,
                title="Bad",
                source_type="youtube",
                youtube_url="https://example.com/not-youtube",
                user_id=1,
                ip=None,
            )


def test_save_upload_and_media(app_data_dir: Path) -> None:
    settings = get_settings()
    upload = settings.app_data_dir / "clip.mp4"
    upload.write_bytes(b"fake-video-bytes")
    with Session(get_engine()) as session:
        result = lobby_tv_service.save_upload(
            session,
            settings,
            upload_path=upload,
            original_name="clip.mp4",
            user_id=1,
            ip=None,
        )
        assert result["enabled"] is True
        assert result["source_type"] == "upload"
        assert result["media_url"] == "/api/lobby-tv/media"
        path, content_type = lobby_tv_service.resolve_media_file(session, settings)
    assert path.is_file()
    assert content_type == "video/mp4"
    assert (settings.app_data_dir / "lobby-tv" / "current.mp4").is_file()
