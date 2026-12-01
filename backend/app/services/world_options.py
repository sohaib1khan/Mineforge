"""Active-world experiments, cheats, and respawn radius.

Bedrock stores these in the loaded world's ``level.dat``, not in
``server.properties``. The dedicated server also reads ``allow-cheats`` for
operator commands, so the cheats toggle writes both.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from sqlmodel import Session, select

from app.core.config import Settings
from app.core.errors import AppError, ConflictError
from app.models.world import World
from app.services import bedrock_nbt, operations, server_props
from app.services.audit import record_audit
from app.services.bedrock_nbt import TAG_BYTE, TAG_INT
from app.services.docker_client import get_docker_client
from app.services.paths import resolve_under

logger = logging.getLogger(__name__)

_SPAWN_MIN = 0
_SPAWN_MAX = 128


@dataclass(frozen=True)
class ExperimentSpec:
    """One Bedrock experiment toggle stored under ``level.dat`` ``experiments``."""

    key: str
    group: str
    label: str
    description: str


# Keys match Bedrock 1.26.61 level.dat experiment ids (the in-game world screen).
EXPERIMENTS: tuple[ExperimentSpec, ...] = (
    ExperimentSpec(
        "villager_trades_rebalance",
        "experiments",
        "Villager Trade Rebalancing",
        "Contains updated trades for villagers for the purpose of rebalancing.",
    ),
    ExperimentSpec(
        "y_2026_drop_4",
        "experiments",
        "Drop 4 of 2026",
        "Venture into a frozen new cave and brave its icy hazards.",
    ),
    ExperimentSpec(
        "upcoming_creator_features",
        "creators",
        "Upcoming Creator Features",
        "Includes actor properties and adjustable fog parameters.",
    ),
    ExperimentSpec(
        "gametest",
        "creators",
        "Beta APIs",
        'Use "-beta" versions of API modules in add-on packs.',
    ),
    ExperimentSpec(
        "experimental_creator_cameras",
        "creators",
        "Experimental Creator Camera Features",
        "Enables the use of the latest custom camera features.",
    ),
    ExperimentSpec(
        "voxel_shapes",
        "creators",
        "Experimental Voxel Shape Features",
        "Enables the use of voxel shapes for some vanilla and custom blocks.",
    ),
    ExperimentSpec(
        "poi",
        "creators",
        "Points of Interest (POI)",
        "Adds poi to the locate command and the Script API.",
    ),
)

_EXPERIMENT_BY_KEY = {spec.key: spec for spec in EXPERIMENTS}


def _flag(value: object) -> bool:
    return value in (1, True)


def _active_level(settings: Settings) -> tuple[str, Any]:
    """Return the active level name and its ``level.dat`` path.

    Raises:
        AppError: properties or level.dat are missing, or the name is unsafe.
    """

    props = server_props.read_properties(settings)
    level_name = (props.get("level-name") or "").strip()
    if not level_name or "/" in level_name or "\\" in level_name:
        raise AppError("level-name is not set", status_code=404)
    path = resolve_under(settings.data_dir, "worlds", level_name, "level.dat")
    if not path.is_file():
        raise AppError("Active world has no level.dat", status_code=404)
    return level_name, path


def _experiment_flags(root: dict[str, Any]) -> dict[str, bool]:
    raw = root.get("experiments")
    compound = raw if isinstance(raw, dict) else {}
    return {spec.key: _flag(compound.get(spec.key)) for spec in EXPERIMENTS}


def read_world_options(settings: Settings) -> dict[str, Any]:
    """Read experiments, cheats, education mode, and respawn radius.

    Raises:
        AppError: the active world file is missing or unreadable.
    """

    level_name, path = _active_level(settings)
    root = bedrock_nbt.parse_bedrock_level_dat(path)
    radius = root.get("spawnradius")
    if not isinstance(radius, int):
        radius = 10
    return {
        "level_name": level_name,
        "spawn_radius": max(_SPAWN_MIN, min(_SPAWN_MAX, radius)),
        "cheats_enabled": _flag(root.get("cheatsEnabled")),
        "education_edition": _flag(root.get("educationFeaturesEnabled")),
        "experiments": [
            {
                "key": spec.key,
                "group": spec.group,
                "label": spec.label,
                "description": spec.description,
                "enabled": _experiment_flags(root)[spec.key],
            }
            for spec in EXPERIMENTS
        ],
        "restarted": False,
        "note": None,
    }


def update_world_options(
    session: Session,
    settings: Settings,
    *,
    spawn_radius: int,
    cheats_enabled: bool,
    education_edition: bool,
    experiments: dict[str, bool],
    user_id: int,
    ip: str | None,
) -> dict[str, Any]:
    """Write world options into the active ``level.dat`` and restart if needed.

    Stops Bedrock before the write so the dedicated server cannot flush the old
    file back over it. Cheats also set ``allow-cheats`` and ``commandsEnabled``.
    Enabling any experiment sets the world's experiment lock flags.

    Raises:
        AppError: invalid values, missing world, or NBT patch failure.
        ConflictError: another world operation already holds the lock.
    """

    unknown = sorted(set(experiments) - set(_EXPERIMENT_BY_KEY))
    if unknown:
        raise AppError("Unknown experiment: " + ", ".join(unknown))
    if not _SPAWN_MIN <= spawn_radius <= _SPAWN_MAX:
        raise AppError(f"Respawn radius must be {_SPAWN_MIN}–{_SPAWN_MAX}")

    current = read_world_options(settings)
    desired_flags = {
        spec.key: bool(experiments.get(spec.key, False)) for spec in EXPERIMENTS
    }
    current_flags = {
        item["key"]: bool(item["enabled"]) for item in current["experiments"]
    }
    changed_experiments = [
        key for key in desired_flags if desired_flags[key] != current_flags.get(key)
    ]
    cheats_changed = bool(cheats_enabled) != bool(current["cheats_enabled"])
    education_changed = bool(education_edition) != bool(current["education_edition"])
    radius_changed = int(spawn_radius) != int(current["spawn_radius"])
    if not (
        changed_experiments or cheats_changed or education_changed or radius_changed
    ):
        current["note"] = "No world option changes."
        return current

    if operations.is_busy():
        raise ConflictError("Another operation is already in progress")

    level_name, path = _active_level(settings)
    updates: dict[tuple[str, ...], tuple[int, int]] = {}
    if radius_changed:
        updates[("spawnradius",)] = (TAG_INT, int(spawn_radius))
    if cheats_changed:
        flag = 1 if cheats_enabled else 0
        updates[("cheatsEnabled",)] = (TAG_BYTE, flag)
        updates[("commandsEnabled",)] = (TAG_BYTE, flag)
    if education_changed:
        updates[("educationFeaturesEnabled",)] = (
            TAG_BYTE,
            1 if education_edition else 0,
        )
    for key in changed_experiments:
        updates[("experiments", key)] = (TAG_BYTE, 1 if desired_flags[key] else 0)
    if any(desired_flags.values()):
        updates[("experiments", "experiments_ever_used")] = (TAG_BYTE, 1)
        updates[("experiments", "saved_with_toggled_experiments")] = (TAG_BYTE, 1)

    docker = get_docker_client(settings)
    was_running = bool(docker.status().running)
    if was_running:
        docker.stop()
    restarted = False
    try:
        bedrock_nbt.apply_level_dat_tags(
            path,
            updates,
            uid=settings.bedrock_uid,
            gid=settings.bedrock_gid,
        )
        if cheats_changed:
            server_props.write_properties(
                settings, {"allow-cheats": "true" if cheats_enabled else "false"}
            )
        world = session.exec(
            select(World).where(World.folder_name == level_name)
        ).first()
        if world is not None:
            world.needs_experiments = any(desired_flags.values())
            session.add(world)
    finally:
        if was_running:
            docker.start()
            restarted = True

    notes = ["Saved world options on the active world."]
    if any(
        desired_flags[key] and not current_flags.get(key) for key in changed_experiments
    ):
        notes.append(
            "An experiment was turned on. Achievements stay off for this world, "
            "and the game will not offer to turn that experiment off."
        )
    if restarted:
        notes.append("Bedrock was restarted so the world file is loaded again.")
    note = " ".join(notes)
    record_audit(
        session,
        action="server.world_options_update",
        user_id=user_id,
        target=level_name,
        details={
            "experiments": changed_experiments,
            "cheats": cheats_changed,
            "education": education_changed,
            "spawn_radius": radius_changed,
            "restarted": restarted,
        },
        ip=ip,
    )
    session.commit()
    logger.info("World options update for %s: %s", level_name, note)
    fresh = read_world_options(settings)
    fresh["restarted"] = restarted
    fresh["note"] = note
    return fresh
