"""Parse Bedrock save query file lists."""

from pathlib import Path

import pytest
from app.core.config import get_settings
from app.core.errors import AppError
from app.services.backups import (
    _file_map_covers_db,
    _poll_save_query_files,
    parse_save_query_files,
)
from app.services.docker_client import ContainerStatus, set_docker_client_override


def test_parse_save_query_paths_and_sizes() -> None:
    lines = [
        "Saving...",
        "Data saved. Files are now ready to be copied.",
        "worlds/TestWorld/db/000001.ldb:120",
        "worlds/TestWorld/level.dat:40",
        "File,worlds/TestWorld/db/MANIFEST-000002:55",
        "noise",
    ]
    result = parse_save_query_files(lines)
    assert result["worlds/TestWorld/db/000001.ldb"] == 120
    assert result["worlds/TestWorld/level.dat"] == 40
    assert result["worlds/TestWorld/db/MANIFEST-000002"] == 55


def test_parse_save_query_comma_separated_line() -> None:
    """Bedrock emits the full file list as one comma-separated line."""

    lines = [
        "Data saved. Files are now ready to be copied.",
        (
            "worlds/TestWorld/db/000001.ldb:120, worlds/TestWorld/level.dat:40, "
            "worlds/TestWorld/db/MANIFEST-000002:55, worlds/TestWorld/db/CURRENT:16"
        ),
    ]
    result = parse_save_query_files(lines)
    assert result == {
        "worlds/TestWorld/db/000001.ldb": 120,
        "worlds/TestWorld/level.dat": 40,
        "worlds/TestWorld/db/MANIFEST-000002": 55,
        "worlds/TestWorld/db/CURRENT": 16,
    }
    assert _file_map_covers_db(result, "TestWorld")


def test_parse_save_query_world_relative_paths() -> None:
    lines = [
        "Data saved. Files are now ready to be copied.",
        "TestWorld/db/000966.ldb:37747, TestWorld/db/CURRENT:16, TestWorld/level.dat:99",
    ]
    result = parse_save_query_files(lines)
    assert result["TestWorld/db/000966.ldb"] == 37747
    assert result["TestWorld/level.dat"] == 99
    assert _file_map_covers_db(result, "TestWorld")


def test_parse_save_query_paths_with_spaces() -> None:
    lines = [
        "Data saved. Files are now ready to be copied.",
        (
            "Helixx World/db/MANIFEST-001386:10694, Helixx World/db/CURRENT:16, "
            "Helixx World/level.dat:3054"
        ),
    ]
    result = parse_save_query_files(lines)
    assert result["Helixx World/db/MANIFEST-001386"] == 10694
    assert result["Helixx World/level.dat"] == 3054
    assert _file_map_covers_db(result, "Helixx World")


def test_poll_save_query_aborts_when_bedrock_stopped(
    app_data_dir: Path, tmp_path: Path
) -> None:
    world = tmp_path / "TestWorld"
    (world / "db").mkdir(parents=True)

    class _Stopped:
        def status(self) -> ContainerStatus:
            return ContainerStatus(
                name="bedrock",
                exists=True,
                running=False,
                status="exited",
                started_at=None,
                image=None,
                exit_code=0,
            )

        def send_command(self, command: str) -> None:
            raise AssertionError("should not send when Bedrock is stopped")

    set_docker_client_override(_Stopped())  # type: ignore[arg-type]
    with pytest.raises(AppError, match="Bedrock stopped"):
        _poll_save_query_files(get_settings(), world)
