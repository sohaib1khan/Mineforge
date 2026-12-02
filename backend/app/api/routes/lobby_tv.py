"""Public lobby TV status/media and admin configuration."""

from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import APIRouter, File, Request, UploadFile
from fastapi.responses import FileResponse

from app.api.deps import AdminCsrfDep, SessionDep, SettingsDep, get_client_ip
from app.core.errors import AppError
from app.schemas.lobby_tv import LobbyTvResponse, LobbyTvUpdateRequest
from app.services import lobby_tv as lobby_tv_service

router = APIRouter(prefix="/api/lobby-tv", tags=["lobby-tv"])


@router.get("", response_model=LobbyTvResponse)
def get_lobby_tv(session: SessionDep) -> LobbyTvResponse:
    """Public lobby monitor settings (no login required)."""

    return LobbyTvResponse.model_validate(lobby_tv_service.read_lobby_tv(session))


@router.put("", response_model=LobbyTvResponse)
def put_lobby_tv(
    body: LobbyTvUpdateRequest,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    admin: AdminCsrfDep,
) -> LobbyTvResponse:
    """Update lobby TV source (admin)."""

    result = lobby_tv_service.update_lobby_tv(
        session,
        settings,
        enabled=body.enabled,
        title=body.title,
        source_type=body.source_type,
        youtube_url=body.youtube_url,
        user_id=admin.user.id,
        ip=get_client_ip(request),
    )
    return LobbyTvResponse.model_validate(result)


@router.post("/upload", response_model=LobbyTvResponse)
async def upload_lobby_tv(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    admin: AdminCsrfDep,
    file: UploadFile = File(...),
) -> LobbyTvResponse:
    """Upload a video file for the lobby monitor (admin)."""

    suffix = Path(file.filename or "video.mp4").suffix.lower() or ".mp4"
    max_bytes = lobby_tv_service.upload_max_bytes(settings)
    with tempfile.NamedTemporaryFile(
        prefix="mf-lobby-tv-",
        suffix=suffix,
        dir=str(settings.app_data_dir),
        delete=False,
    ) as tmp:
        tmp_path = Path(tmp.name)
        total = 0
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                tmp_path.unlink(missing_ok=True)
                limit_mb = max_bytes // (1024 * 1024)
                raise AppError(f"Upload exceeds {limit_mb} MB limit")
            tmp.write(chunk)
    try:
        result = lobby_tv_service.save_upload(
            session,
            settings,
            upload_path=tmp_path,
            original_name=file.filename or tmp_path.name,
            user_id=admin.user.id,
            ip=get_client_ip(request),
        )
    finally:
        tmp_path.unlink(missing_ok=True)
    return LobbyTvResponse.model_validate(result)


@router.delete("/upload", response_model=LobbyTvResponse)
def delete_lobby_tv_upload(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    admin: AdminCsrfDep,
) -> LobbyTvResponse:
    """Remove the uploaded lobby video (admin)."""

    result = lobby_tv_service.clear_upload(
        session,
        settings,
        user_id=admin.user.id,
        ip=get_client_ip(request),
    )
    return LobbyTvResponse.model_validate(result)


@router.get("/media")
def get_lobby_tv_media(session: SessionDep, settings: SettingsDep) -> FileResponse:
    """Stream the uploaded lobby video for the public monitor."""

    path, content_type = lobby_tv_service.resolve_media_file(session, settings)
    return FileResponse(
        path,
        media_type=content_type,
        headers={"Content-Disposition": f'inline; filename="{path.name}"'},
    )
