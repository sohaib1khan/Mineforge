"""Lobby TV YouTube parsing and playlist updates."""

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


def test_add_youtube_to_playlist(app_data_dir: Path) -> None:
    del app_data_dir
    settings = get_settings()
    with Session(get_engine()) as session:
        result = lobby_tv_service.add_youtube(
            session,
            settings,
            youtube_url="https://youtu.be/dQw4w9WgXcQ",
            label="Trailer",
            user_id=1,
            ip=None,
        )
        assert result["enabled"] is True
        assert result["item_count"] == 1
        assert result["items"][0]["kind"] == "youtube"
        assert result["items"][0]["label"] == "Trailer"
        assert result["items"][0]["youtube_embed_url"]
        assert "youtube-nocookie.com/embed/dQw4w9WgXcQ" in (
            result["items"][0]["youtube_embed_url"] or ""
        )


def test_add_youtube_rejects_bad_url(app_data_dir: Path) -> None:
    del app_data_dir
    settings = get_settings()
    with Session(get_engine()) as session:
        with pytest.raises(AppError, match="valid YouTube"):
            lobby_tv_service.add_youtube(
                session,
                settings,
                youtube_url="https://example.com/not-youtube",
                label="",
                user_id=1,
                ip=None,
            )


def test_add_upload_and_media(app_data_dir: Path) -> None:
    settings = get_settings()
    upload = settings.app_data_dir / "clip.mp4"
    upload.write_bytes(b"fake-video-bytes")
    with Session(get_engine()) as session:
        result = lobby_tv_service.add_upload(
            session,
            settings,
            upload_path=upload,
            original_name="clip.mp4",
            user_id=1,
            ip=None,
        )
        assert result["enabled"] is True
        assert result["item_count"] == 1
        item = result["items"][0]
        assert item["kind"] == "upload"
        assert item["media_url"] == f"/api/lobby-tv/media/{item['id']}"
        path, content_type = lobby_tv_service.resolve_media_file(
            session, settings, item["id"]
        )
    assert path.is_file()
    assert content_type == "video/mp4"
    assert path.name.startswith("item-")


def test_playlist_next_remove_and_toggle(app_data_dir: Path) -> None:
    settings = get_settings()
    upload = settings.app_data_dir / "a.mp4"
    upload.write_bytes(b"aaa")
    with Session(get_engine()) as session:
        lobby_tv_service.add_youtube(
            session,
            settings,
            youtube_url="https://youtu.be/dQw4w9WgXcQ",
            label="One",
            user_id=1,
            ip=None,
        )
        lobby_tv_service.add_upload(
            session,
            settings,
            upload_path=upload,
            original_name="a.mp4",
            user_id=1,
            ip=None,
        )
        status = lobby_tv_service.read_lobby_tv(session, settings)
        assert status["item_count"] == 2
        first_id = status["items"][0]["id"]
        second_id = status["items"][1]["id"]

        moved = lobby_tv_service.move_item(
            session,
            settings,
            item_id=second_id,
            direction="up",
            user_id=1,
            ip=None,
        )
        assert moved["items"][0]["id"] == second_id
        assert moved["items"][1]["id"] == first_id

        removed = lobby_tv_service.remove_item(
            session,
            settings,
            item_id=second_id,
            user_id=1,
            ip=None,
        )
        assert removed["item_count"] == 1
        assert removed["items"][0]["id"] == first_id

        off = lobby_tv_service.update_lobby_tv(
            session,
            settings,
            enabled=False,
            title="Lobby TV",
            playback_mode="replay",
            splash_enabled=True,
            splash_message="Welcome to MineForge.\nYour host welcomes you.",
            user_id=1,
            ip=None,
        )
        assert off["enabled"] is False
        assert off["playback_mode"] == "replay"
        assert off["splash_enabled"] is True
        assert "Welcome to MineForge" in off["splash_message"]
        assert "loop=1" in (off["items"][0]["youtube_embed_url"] or "")
