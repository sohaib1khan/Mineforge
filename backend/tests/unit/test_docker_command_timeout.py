"""Console attach must not block the operation thread forever."""

from __future__ import annotations

import time

import pytest
from app.core.errors import AppError
from app.services.docker_client import call_with_timeout


def test_call_with_timeout_raises_when_call_blocks() -> None:
    def _hang() -> None:
        time.sleep(5)

    started = time.monotonic()
    with pytest.raises(AppError, match="Timed out sending"):
        call_with_timeout(_hang, 0.2, "Timed out sending console command")
    assert time.monotonic() - started < 2


def test_call_with_timeout_reraises_app_error() -> None:
    def _boom() -> None:
        raise AppError("Bedrock container is not running", status_code=409)

    with pytest.raises(AppError, match="not running") as caught:
        call_with_timeout(_boom, 2, "Timed out sending console command")
    assert caught.value.status_code == 409
