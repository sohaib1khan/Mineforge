"""World options read and write the active world's level.dat."""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pytest
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import get_engine
from app.models.world import World
from app.services import bedrock_nbt
from app.services import world_options as world_options_service
from app.services.docker_client import (
    ContainerStatsSample,
    ContainerStatus,
    set_docker_client_override,
)
from app.services.server_props import read_properties
from sqlmodel import Session, select

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "level.dat_min"


@dataclass
class FakeDocker:
    running: bool = True
    stops: int = 0
    starts: int = 0
    commands: list[str] = field(default_factory=list)

    def status(self) -> ContainerStatus:
        return ContainerStatus(
            name="bedrock",
            exists=True,
            running=self.running,
            status="running" if self.running else "exited",
            started_at=datetime.now(UTC) if self.running else None,
            image="itzg/minecraft-bedrock-server:test",
            exit_code=0,
        )

    def sample_stats(self) -> ContainerStatsSample:
        return ContainerStatsSample(
            cpu_pct=0.0,
            mem_bytes=0,
            mem_limit_bytes=0,
            net_rx_bytes=0,
            net_tx_bytes=0,
            running=self.running,
        )

    def start(self) -> None:
        self.starts += 1
        self.running = True

    def stop(self, timeout: int = 30) -> None:
        self.stops += 1
        self.running = False

    def restart(self, timeout: int = 30) -> None:
        self.stop()
        self.start()

    def send_command(self, command: str) -> None:
        self.commands.append(command)


def _prepare(app_data_dir: Path) -> Path:
    del app_data_dir
    settings = get_settings()
    world = settings.data_dir / "worlds" / "TestWorld"
    world.mkdir(parents=True)
    shutil.copy(FIXTURE, world / "level.dat")
    (settings.data_dir / "server.properties").write_text(
        "level-name=TestWorld\nallow-cheats=false\n",
        encoding="utf-8",
    )
    return world


def test_update_world_options_enables_beta_api_and_cheats(app_data_dir: Path) -> None:
    world = _prepare(app_data_dir)
    settings = get_settings()
    with Session(get_engine()) as session:
        session.add(
            World(
                display_name="TestWorld",
                folder_name="TestWorld",
                is_active=True,
                gamemode="survival",
                difficulty="easy",
            )
        )
        session.commit()

    fake = FakeDocker(running=True)
    set_docker_client_override(fake)
    try:
        with Session(get_engine()) as session:
            result = world_options_service.update_world_options(
                session,
                settings,
                spawn_radius=24,
                cheats_enabled=True,
                education_edition=True,
                experiments={"gametest": True, "poi": False},
                user_id=1,
                ip=None,
            )
        assert result["restarted"] is True
        assert result["cheats_enabled"] is True
        assert result["education_edition"] is True
        assert result["spawn_radius"] == 24
        enabled = {item["key"]: item["enabled"] for item in result["experiments"]}
        assert enabled["gametest"] is True
        assert enabled["poi"] is False
        assert enabled["voxel_shapes"] is False
        assert fake.stops == 1
        assert fake.starts == 1

        root = bedrock_nbt.parse_bedrock_level_dat(world / "level.dat")
        assert root["experiments"]["gametest"] == 1
        assert root["experiments"]["experiments_ever_used"] == 1
        assert root["experiments"]["saved_with_toggled_experiments"] == 1
        assert root["cheatsEnabled"] == 1
        assert root["commandsEnabled"] == 1
        assert root["educationFeaturesEnabled"] == 1
        assert root["spawnradius"] == 24
        assert root["LevelName"] == "TestWorld"
        assert read_properties(settings)["allow-cheats"] == "true"

        with Session(get_engine()) as session:
            row = session.exec(
                select(World).where(World.folder_name == "TestWorld")
            ).one()
            assert row.needs_experiments is True

        with Session(get_engine()) as session:
            again = world_options_service.update_world_options(
                session,
                settings,
                spawn_radius=24,
                cheats_enabled=True,
                education_edition=True,
                experiments={"gametest": True},
                user_id=1,
                ip=None,
            )
        assert again["restarted"] is False
        assert again["note"] == "No world option changes."
        assert fake.stops == 1
    finally:
        set_docker_client_override(None)


def test_update_world_options_rejects_unknown_experiment(app_data_dir: Path) -> None:
    _prepare(app_data_dir)
    settings = get_settings()
    fake = FakeDocker(running=True)
    set_docker_client_override(fake)
    try:
        with Session(get_engine()) as session:
            with pytest.raises(AppError, match="Unknown experiment"):
                world_options_service.update_world_options(
                    session,
                    settings,
                    spawn_radius=10,
                    cheats_enabled=False,
                    education_edition=False,
                    experiments={"not_a_real_toggle": True},
                    user_id=1,
                    ip=None,
                )
        assert fake.stops == 0
    finally:
        set_docker_client_override(None)
