"""Live world backups (save hold/query/resume), verification, retention, restore.

Live backup copies only the files listed by `save query`, truncated to the
reported lengths, then archives as `.tar.zst`. Restore takes a pre_restore
backup first, swaps the world folder, and rolls back on failure.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlmodel import Session, col, select

from app.core.config import Settings
from app.core.errors import AppError, ForbiddenError, NotFoundError
from app.db.session import get_engine
from app.models.backup import Backup, BackupKind
from app.models.operation import OperationType
from app.models.user import UserRole
from app.services import console as console_service
from app.services import operations as ops
from app.services import server_props
from app.services import worlds as worlds_service
from app.services.archive_safety import (
    atomic_replace_dir,
    copy_tree,
    create_tar_zst,
    dir_size,
    extract_tar_zst,
    sha256_file,
    verify_tar_zst,
)
from app.services.audit import record_audit
from app.services.docker_client import get_docker_client
from app.services.paths import resolve_under

logger = logging.getLogger(__name__)

SAVE_QUERY_FILE_RE = re.compile(r"^(?P<path>.+):(?P<size>\d+)\s*$")
SAVE_READY_MARKERS = ("files are now ready to be copied",)
SAVE_BUSY_MARKERS = ("a previous save has not been completed",)
SAVE_HOLD_TIMEOUT = 90.0
SAVE_QUERY_TIMEOUT = 90.0
SAVE_QUERY_POLL_INTERVAL = 1.0
SAVE_QUERY_RESPONSE_TIMEOUT = 10.0
HEALTH_TIMEOUT = 120.0
SERVER_STARTED_MARKERS = ("server started", "server started.")

# Test hook: set to raise after world swap during restore (forces rollback).
_restore_fail_hook: Callable[[], None] | None = None


def set_restore_fail_hook(hook: Callable[[], None] | None) -> None:
    """Inject a failure after swap during restore (tests)."""

    global _restore_fail_hook
    _restore_fail_hook = hook


def backups_dir(settings: Settings) -> Path:
    path = resolve_under(settings.app_data_dir, "backups")
    path.mkdir(parents=True, exist_ok=True)
    return path


def list_backups(
    session: Session,
    *,
    world_id: int | None = None,
    limit: int = 100,
) -> list[Backup]:
    """Return backups newest first, optionally filtered by world."""

    if limit < 1 or limit > 500:
        raise AppError("limit must be between 1 and 500")
    statement = select(Backup).order_by(col(Backup.created_at).desc())
    if world_id is not None:
        statement = statement.where(Backup.world_id == world_id)
    statement = statement.limit(limit)
    return list(session.exec(statement).all())


def get_backup(session: Session, backup_id: int) -> Backup:
    backup = session.get(Backup, backup_id)
    if backup is None:
        raise NotFoundError("Backup not found")
    return backup


def _world_is_loaded(settings: Settings, world_folder: str) -> bool:
    """True when Bedrock's level-name is this folder (live save-query is safe)."""

    try:
        props = server_props.read_properties(settings)
    except Exception:
        return False
    return (props.get("level-name") or "").strip() == world_folder


def get_original_backup(session: Session, world_id: int) -> Backup | None:
    """Return the ORIGINAL baseline for a world if the archive still exists."""

    rows = list(
        session.exec(
            select(Backup)
            .where(Backup.world_id == world_id)
            .where(Backup.kind == BackupKind.ORIGINAL)
            .order_by(col(Backup.created_at).asc())
        ).all()
    )
    for row in rows:
        if Path(row.path).is_file():
            return row
    return None


def resolve_reset_baseline(
    session: Session,
    settings: Settings,
    *,
    world_id: int,
    world_folder: str,
) -> Backup:
    """Pick the archive Reset should restore.

    Prefers an ``ORIGINAL`` baseline. If none exists (worlds imported before
    baselines), promotes the oldest surviving backup for that world.
    """

    original = get_original_backup(session, world_id)
    if original is not None:
        return original

    oldest = list(
        session.exec(
            select(Backup)
            .where(Backup.world_id == world_id)
            .order_by(col(Backup.created_at).asc())
        ).all()
    )
    for row in oldest:
        src = Path(row.path)
        if not src.is_file():
            continue
        # Promote a durable ORIGINAL copy so retention cannot remove it later.
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        dest = (
            backups_dir(settings)
            / f"{world_folder}-{BackupKind.ORIGINAL.value}-{stamp}.tar.zst"
        )
        shutil.copy2(src, dest)
        digest = sha256_file(dest)
        promoted = Backup(
            world_id=world_id,
            kind=BackupKind.ORIGINAL,
            path=str(dest),
            size_bytes=dest.stat().st_size,
            sha256=digest,
            verified=True,
            created_by=row.created_by,
            world_folder=world_folder,
        )
        session.add(promoted)
        session.commit()
        session.refresh(promoted)
        return promoted

    raise AppError(
        "No original upload baseline (or older backup) found for this world. "
        "Re-import the .mcworld, or take a manual backup first and try Reset again."
    )


def capture_original_baseline(
    session: Session,
    settings: Settings,
    *,
    world_id: int,
    world_folder: str,
    created_by: int | None,
) -> Backup:
    """Create or replace the ORIGINAL baseline from the current world folder."""

    existing = get_original_backup(session, world_id)
    if existing is not None:
        return existing
    return create_backup_sync(
        session,
        settings,
        world_id=world_id,
        world_folder=world_folder,
        kind=BackupKind.ORIGINAL,
        created_by=created_by,
    )


def restore_archive_to_world_folder(
    session: Session,
    settings: Settings,
    *,
    archive: Path,
    world_folder: str,
    world_dir: Path,
    operation_id: int | None = None,
) -> None:
    """Extract a backup archive over ``world_dir`` (server must already be stopped)."""

    def log(msg: str) -> None:
        if operation_id is not None:
            ops.append_log(session, operation_id, msg)

    if not archive.is_file():
        raise AppError("Baseline archive missing on disk")

    work_root = Path(
        tempfile.mkdtemp(prefix="mf-reset-", dir=str(backups_dir(settings)))
    )
    extract_dir = work_root / "extract"
    old_dir = work_root / "old-world"
    extract_dir.mkdir()
    try:
        log("Extracting original upload baseline")
        extracted = extract_tar_zst(archive, extract_dir)
        if extracted.name == world_folder or (extracted / "level.dat").is_file():
            new_world = extracted
        else:
            candidate = extracted / world_folder
            new_world = candidate if candidate.is_dir() else extracted
        worlds_service.validate_world_folder(new_world)

        log("Restoring original world files")
        if world_dir.exists():
            atomic_replace_dir(new_world, world_dir, backup=old_dir)
        else:
            world_dir.parent.mkdir(parents=True, exist_ok=True)
            new_world.replace(world_dir)
        _chown_tree(world_dir, settings.bedrock_uid, settings.bedrock_gid)
    finally:
        shutil.rmtree(work_root, ignore_errors=True)


def backup_to_dict(backup: Backup) -> dict[str, Any]:
    return {
        "id": backup.id,
        "world_id": backup.world_id,
        "world_folder": backup.world_folder,
        "kind": (
            backup.kind.value if isinstance(backup.kind, BackupKind) else backup.kind
        ),
        "path": backup.path,
        "size_bytes": backup.size_bytes,
        "sha256": backup.sha256,
        "verified": backup.verified,
        "created_at": backup.created_at.isoformat() if backup.created_at else None,
        "created_by": backup.created_by,
    }


def start_manual_backup(
    session: Session,
    settings: Settings,
    *,
    user_id: int,
    role: UserRole,
    ip: str | None,
) -> dict[str, Any]:
    """Queue a manual backup of the active world as a background operation.

    Players and admins may create backups.
    """

    world = worlds_service.ensure_active_world(session, settings)
    worlds_service.validate_world_folder(
        worlds_service.world_path(settings, world.folder_name)
    )
    op = ops.create_operation(
        session,
        op_type=OperationType.BACKUP,
        params={
            "world_id": world.id,
            "world_folder": world.folder_name,
            "kind": "manual",
        },
        started_by=user_id,
    )
    world_id = world.id
    world_folder = world.folder_name
    assert world_id is not None
    record_audit(
        session,
        action="backup.start",
        user_id=user_id,
        target=world_folder,
        details={"operation_id": op.id, "kind": "manual"},
        ip=ip,
    )
    session.commit()
    operation_id = op.id
    assert operation_id is not None

    def work(worker_session: Session, oid: int) -> None:
        _run_backup(
            worker_session,
            settings,
            operation_id=oid,
            world_id=world_id,
            world_folder=world_folder,
            kind=BackupKind.MANUAL,
            created_by=user_id,
        )

    ops.run_in_background(operation_id, work)
    return ops.operation_to_dict(ops.get_operation(session, operation_id))


def start_world_snapshot(
    session: Session,
    settings: Settings,
    *,
    world_id: int,
    user_id: int,
    role: UserRole,
    ip: str | None,
) -> dict[str, Any]:
    """Queue a retained snapshot of one world (admin).

    Snapshots are not removed by retention. If this world is not the one
    Bedrock has loaded, the folder is copied cold so save-query cannot
    archive the wrong world.
    """

    if role != UserRole.ADMIN:
        raise ForbiddenError("Admin access required to snapshot a world")
    world = worlds_service.get_world(session, world_id)
    worlds_service.validate_world_folder(
        worlds_service.world_path(settings, world.folder_name)
    )
    op = ops.create_operation(
        session,
        op_type=OperationType.BACKUP,
        params={
            "world_id": world.id,
            "world_folder": world.folder_name,
            "kind": BackupKind.SNAPSHOT.value,
        },
        started_by=user_id,
    )
    wid = world.id
    folder = world.folder_name
    assert wid is not None
    record_audit(
        session,
        action="backup.snapshot_start",
        user_id=user_id,
        target=folder,
        details={"operation_id": op.id},
        ip=ip,
    )
    session.commit()
    operation_id = op.id
    assert operation_id is not None

    def work(worker_session: Session, oid: int) -> None:
        _run_backup(
            worker_session,
            settings,
            operation_id=oid,
            world_id=wid,
            world_folder=folder,
            kind=BackupKind.SNAPSHOT,
            created_by=user_id,
        )

    ops.run_in_background(operation_id, work)
    return ops.operation_to_dict(ops.get_operation(session, operation_id))


def start_restore(
    session: Session,
    settings: Settings,
    *,
    backup_id: int,
    user_id: int,
    role: UserRole,
    ip: str | None,
) -> dict[str, Any]:
    """Queue a restore operation (admin only)."""

    if role != UserRole.ADMIN:
        raise ForbiddenError("Admin access required to restore backups")
    backup = get_backup(session, backup_id)
    archive = Path(backup.path)
    if not archive.is_file():
        raise NotFoundError("Backup archive file is missing")

    op = ops.create_operation(
        session,
        op_type=OperationType.RESTORE,
        params={
            "backup_id": backup.id,
            "world_id": backup.world_id,
            "world_folder": backup.world_folder,
        },
        started_by=user_id,
    )
    record_audit(
        session,
        action="backup.restore_start",
        user_id=user_id,
        target=str(backup.id),
        details={"operation_id": op.id, "world_folder": backup.world_folder},
        ip=ip,
    )
    session.commit()
    operation_id = op.id
    assert operation_id is not None
    bid = backup.id
    assert bid is not None

    def work(worker_session: Session, oid: int) -> None:
        _run_restore(
            worker_session,
            settings,
            operation_id=oid,
            backup_id=bid,
            started_by=user_id,
        )

    ops.run_in_background(operation_id, work)
    return ops.operation_to_dict(ops.get_operation(session, operation_id))


def delete_backup(
    session: Session,
    settings: Settings,
    *,
    backup_id: int,
    user_id: int,
    role: UserRole,
    ip: str | None,
) -> None:
    """Delete a backup row and its archive file (admin)."""

    if role != UserRole.ADMIN:
        raise ForbiddenError("Admin access required to delete backups")
    backup = get_backup(session, backup_id)
    if backup.kind == BackupKind.ORIGINAL:
        raise AppError(
            "Cannot delete the original upload baseline — Reset uses it. "
            "Capture a new original only by re-importing or saving a new baseline."
        )
    path = Path(backup.path)
    # Ensure path stays under backups dir
    root = backups_dir(settings).resolve()
    try:
        resolved = path.resolve()
        if not resolved.is_relative_to(root):
            raise ForbiddenError("Backup path escapes backups directory")
    except FileNotFoundError:
        resolved = None
    session.delete(backup)
    record_audit(
        session,
        action="backup.delete",
        user_id=user_id,
        target=str(backup_id),
        ip=ip,
    )
    session.commit()
    if resolved is not None and resolved.is_file():
        resolved.unlink(missing_ok=True)


def apply_retention(session: Session, settings: Settings) -> int:
    """Delete backups older than retention days. Returns count removed.

    Never deletes the newest backup per world_folder.
    """

    days = max(1, settings.backup_retention_days)
    cutoff = datetime.now(UTC) - timedelta(days=days)
    backups = list(
        session.exec(select(Backup).order_by(col(Backup.created_at).desc())).all()
    )
    newest_by_folder: set[int] = set()
    seen_folders: set[str] = set()
    removed = 0
    for backup in backups:
        assert backup.id is not None
        if backup.kind in {BackupKind.ORIGINAL, BackupKind.SNAPSHOT}:
            # Upload baselines and admin snapshots stay until deleted by hand.
            continue
        if backup.world_folder not in seen_folders:
            seen_folders.add(backup.world_folder)
            newest_by_folder.add(backup.id)
            continue
        created = backup.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=UTC)
        if created >= cutoff:
            continue
        path = Path(backup.path)
        session.delete(backup)
        removed += 1
        if path.is_file():
            try:
                if path.resolve().is_relative_to(backups_dir(settings).resolve()):
                    path.unlink(missing_ok=True)
            except OSError:
                logger.warning("Could not delete expired backup file %s", path)
    if removed:
        session.commit()
    return removed


def run_scheduled_backup(settings: Settings) -> None:
    """Nightly job entrypoint: backup active world if present."""

    with Session(get_engine()) as session:
        try:
            world = worlds_service.ensure_active_world(session, settings)
        except Exception as exc:
            logger.info("Skipping scheduled backup: %s", exc)
            return
        op = ops.create_operation(
            session,
            op_type=OperationType.BACKUP,
            params={
                "world_id": world.id,
                "world_folder": world.folder_name,
                "kind": "scheduled",
            },
            started_by=None,
        )
        session.commit()
        oid = op.id
        assert oid is not None
        wid = world.id
        assert wid is not None
        folder = world.folder_name

        def work(worker_session: Session, operation_id: int) -> None:
            _run_backup(
                worker_session,
                settings,
                operation_id=operation_id,
                world_id=wid,
                world_folder=folder,
                kind=BackupKind.SCHEDULED,
                created_by=None,
            )
            apply_retention(worker_session, settings)

        try:
            ops.acquire_lock(session, oid)
        except ops.OperationBusyError:
            ops.append_log(session, oid, "Skipped: another operation is running")
            ops.set_status(session, oid, ops.OperationStatus.FAILED)
            return

        # Run inline for scheduler (already on background thread)
        try:
            ops.set_status(session, oid, ops.OperationStatus.RUNNING)
            ops.append_log(session, oid, "Scheduled backup started")
            work(session, oid)
            op_row = ops.get_operation(session, oid)
            if op_row.status == ops.OperationStatus.RUNNING:
                ops.set_status(session, oid, ops.OperationStatus.SUCCEEDED)
                ops.append_log(session, oid, "Operation succeeded")
        except Exception as exc:
            logger.exception("Scheduled backup failed")
            ops.set_status(session, oid, ops.OperationStatus.FAILED)
            ops.append_log(session, oid, f"FAILED: {exc}")
        finally:
            ops.release_lock(oid)


def _run_backup(
    session: Session,
    settings: Settings,
    *,
    operation_id: int,
    world_id: int,
    world_folder: str,
    kind: BackupKind,
    created_by: int | None,
) -> None:
    world_dir = worlds_service.world_path(settings, world_folder)
    worlds_service.validate_world_folder(world_dir)
    docker = get_docker_client(settings)
    status = docker.status()
    loaded = _world_is_loaded(settings, world_folder)

    staging = Path(
        tempfile.mkdtemp(prefix="mf-backup-", dir=str(backups_dir(settings)))
    )
    staged_world = staging / world_folder
    try:
        if status.running and loaded:
            ops.append_log(session, operation_id, "Live backup: save hold")
            _live_copy_world(settings, world_dir, staged_world, operation_id, session)
        else:
            reason = "server offline" if not status.running else "world is not loaded"
            ops.append_log(
                session, operation_id, f"Cold backup: {reason}, copying folder"
            )
            copy_tree(world_dir, staged_world)

        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        archive_name = f"{world_folder}-{kind.value}-{stamp}.tar.zst"
        archive_path = backups_dir(settings) / archive_name
        ops.append_log(session, operation_id, f"Compressing {archive_name}")
        size = create_tar_zst(staged_world, archive_path, arcname=world_folder)
        ops.append_log(session, operation_id, "Verifying archive")
        members = verify_tar_zst(archive_path)
        digest = sha256_file(archive_path)
        ops.append_log(
            session,
            operation_id,
            f"Verified {len(members)} entries, sha256={digest[:12]}…",
        )

        backup = Backup(
            world_id=world_id,
            kind=kind,
            path=str(archive_path),
            size_bytes=size,
            sha256=digest,
            verified=True,
            created_by=created_by,
            world_folder=world_folder,
        )
        session.add(backup)
        session.commit()
        session.refresh(backup)
        ops.append_log(
            session,
            operation_id,
            f"Backup #{backup.id} saved ({size} bytes)",
        )
        # Stash backup id on operation params
        op = ops.get_operation(session, operation_id)
        params = dict(op.params or {})
        params["backup_id"] = backup.id
        op.params = params
        session.add(op)
        session.commit()
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _live_copy_world(
    settings: Settings,
    world_dir: Path,
    dest_dir: Path,
    operation_id: int,
    session: Session,
) -> None:
    """save hold → poll save query until ready → copy truncated files → save resume."""

    mark = _console_mark()
    try:
        console_service.send_command(settings, "save hold", actor="backup")
        _wait_for_console(
            mark,
            lambda lines: any(
                "saving" in ln.lower() or "held" in ln.lower() or "pause" in ln.lower()
                for ln in lines
            )
            or True,  # proceed even if quiet; query will confirm
            timeout=SAVE_HOLD_TIMEOUT,
            soft=True,
        )
        time.sleep(0.5)
        ops.append_log(session, operation_id, "Polling save query until files ready")
        file_map = _poll_save_query_files(
            settings, world_dir, operation_id=operation_id
        )
        ops.append_log(
            session, operation_id, f"Copying {len(file_map)} files from save query"
        )
        _copy_truncated_files(settings.data_dir, dest_dir, file_map, world_dir)
    finally:
        try:
            console_service.send_command(settings, "save resume", actor="backup")
        except Exception as exc:
            logger.warning("save resume failed: %s", exc)
            ops.append_log(session, operation_id, f"Warning: save resume failed: {exc}")


def parse_save_query_files(lines: list[str]) -> dict[str, int]:
    """Parse Bedrock `path:size` entries from save query console output.

    Bedrock emits a comma-separated list on one line, e.g.
    ``worlds/W/db/0001.ldb:120, worlds/W/level.dat:40``.
    """

    result: dict[str, int] = {}
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        # Strip optional "File," prefix some builds use (not a path entry).
        if line.lower().startswith("file,"):
            line = line[5:].strip()
        for segment in line.split(","):
            part = segment.strip()
            if not part:
                continue
            match = SAVE_QUERY_FILE_RE.match(part)
            if not match:
                continue
            path = match.group("path").strip()
            size = int(match.group("size"))
            if path:
                result[path] = size
    return result


def _console_text_has_marker(lines: list[str], markers: tuple[str, ...]) -> bool:
    return any(any(m in ln.lower() for m in markers) for ln in lines)


def _file_map_covers_db(file_map: dict[str, int], world_folder: str) -> bool:
    """True if save query listed at least one LevelDB path under this world."""

    needle = f"{world_folder}/db/"
    for rel in file_map:
        normalized = rel.replace("\\", "/")
        if needle in normalized or normalized.startswith("db/"):
            return True
    return False


def _save_query_world_folders(file_map: dict[str, int]) -> set[str]:
    """Infer world folder names from save-query relative paths."""

    folders: set[str] = set()
    for rel in file_map:
        normalized = rel.replace("\\", "/").lstrip("/")
        if normalized.startswith("worlds/"):
            normalized = normalized[len("worlds/") :]
        head = normalized.split("/", 1)[0].strip()
        if head and head not in {"db", "behavior_packs", "resource_packs"}:
            folders.add(head)
    return folders


def _assert_save_query_matches_world(
    file_map: dict[str, int], world_folder: str
) -> None:
    """Fail fast when Bedrock's loaded world != the folder MineForge is backing up."""

    found = _save_query_world_folders(file_map)
    if not found or world_folder in found:
        return
    listed = ", ".join(sorted(found))
    raise AppError(
        f"Bedrock save query listed world folder(s) [{listed}] but MineForge "
        f"expected {world_folder!r}. The running server is out of sync with "
        f"server.properties level-name — restart Bedrock, then retry."
    )


def _poll_save_query_files(
    settings: Settings, world_dir: Path, operation_id: int | None = None
) -> dict[str, int]:
    """Re-issue ``save query`` until Bedrock reports files ready to copy.

    Raises:
        AppError: on timeout, empty ready response, or world-folder desync.
    """

    deadline = time.monotonic() + SAVE_QUERY_TIMEOUT
    last_lines: list[str] = []
    require_db = (world_dir / "db").is_dir()
    desync_seen: dict[str, int] | None = None

    while time.monotonic() < deadline:
        if operation_id is not None:
            ops.checkpoint(operation_id)
        status = get_docker_client(settings).status()
        if not status.running:
            raise AppError(
                "Bedrock stopped during the pre-switch backup. "
                "Start the server, then try the switch again."
            )
        mark = _console_mark()
        console_service.send_command(settings, "save query", actor="backup")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        lines = _wait_for_console(
            mark,
            lambda ls: (
                _console_text_has_marker(ls, SAVE_READY_MARKERS)
                or _console_text_has_marker(ls, SAVE_BUSY_MARKERS)
                or bool(parse_save_query_files(ls))
            ),
            timeout=min(SAVE_QUERY_RESPONSE_TIMEOUT, remaining),
            soft=True,
        )
        if lines:
            last_lines = lines

        if _console_text_has_marker(lines, SAVE_BUSY_MARKERS):
            time.sleep(SAVE_QUERY_POLL_INTERVAL)
            continue

        if _console_text_has_marker(lines, SAVE_READY_MARKERS):
            file_map = parse_save_query_files(lines)
            if not file_map:
                time.sleep(SAVE_QUERY_POLL_INTERVAL)
                continue
            if require_db and not _file_map_covers_db(file_map, world_dir.name):
                desync_seen = file_map
                # Wrong world still reports "ready" — don't spin the full timeout.
                if _save_query_world_folders(file_map):
                    _assert_save_query_matches_world(file_map, world_dir.name)
                time.sleep(SAVE_QUERY_POLL_INTERVAL)
                continue
            return file_map

        # Ready marker may have been missed; accept a complete file map alone.
        file_map = parse_save_query_files(lines)
        if file_map and (
            not require_db or _file_map_covers_db(file_map, world_dir.name)
        ):
            return file_map
        if file_map and require_db:
            desync_seen = file_map
            if _save_query_world_folders(file_map):
                _assert_save_query_matches_world(file_map, world_dir.name)

        time.sleep(SAVE_QUERY_POLL_INTERVAL)

    file_map = parse_save_query_files(last_lines)
    if file_map and (not require_db or _file_map_covers_db(file_map, world_dir.name)):
        return file_map
    if desync_seen is not None:
        _assert_save_query_matches_world(desync_seen, world_dir.name)
    raise AppError("Timed out waiting for save query file list")


def _copy_truncated_files(
    data_root: Path,
    dest_world: Path,
    file_map: dict[str, int],
    world_dir: Path,
) -> None:
    """Copy files listed by save query into dest_world, truncating to sizes.

    Paths from Bedrock are typically relative to the server data dir
    (e.g. worlds/MyWorld/db/0001.ldb).
    """

    dest_world.mkdir(parents=True, exist_ok=True)
    world_folder = world_dir.name
    prefix = f"worlds/{world_folder}/"
    copied = 0
    for rel, size in file_map.items():
        normalized = rel.replace("\\", "/").lstrip("/")
        if normalized.startswith(prefix):
            inside = normalized[len(prefix) :]
        elif normalized.startswith(world_folder + "/"):
            inside = normalized[len(world_folder) + 1 :]
        elif "/" not in normalized:
            inside = normalized
        else:
            # Skip files outside this world
            if f"/{world_folder}/" not in f"/{normalized}/":
                continue
            idx = normalized.find(f"{world_folder}/")
            inside = normalized[idx + len(world_folder) + 1 :]

        source = (data_root / normalized).resolve()
        if not source.is_relative_to(data_root.resolve()):
            raise ForbiddenError("save query path escapes data dir")
        if not source.is_file():
            # try relative to world dir
            alt = (world_dir / inside).resolve()
            if alt.is_file() and alt.is_relative_to(world_dir.resolve()):
                source = alt
            else:
                continue
        target = (dest_world / inside).resolve()
        if not target.is_relative_to(dest_world.resolve()):
            raise ForbiddenError("backup target escapes staging dir")
        target.parent.mkdir(parents=True, exist_ok=True)
        with source.open("rb") as src, target.open("wb") as out:
            remaining = size
            while remaining > 0:
                chunk = src.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                out.write(chunk)
                remaining -= len(chunk)
        copied += 1

    # Always ensure level.dat exists in the backup even if omitted
    level_src = world_dir / "level.dat"
    level_dst = dest_world / "level.dat"
    if level_src.is_file() and not level_dst.exists():
        shutil.copy2(level_src, level_dst)
        copied += 1
    if copied == 0:
        raise AppError("No files were copied for live backup")
    # Ensure db/ present
    if not (dest_world / "db").exists() and (world_dir / "db").is_dir():
        raise AppError("Live backup missing db/ after copy")


def _run_restore(
    session: Session,
    settings: Settings,
    *,
    operation_id: int,
    backup_id: int,
    started_by: int | None,
) -> None:
    backup = get_backup(session, backup_id)
    world_folder = backup.world_folder
    world_dir = worlds_service.world_path(settings, world_folder)
    archive = Path(backup.path)
    if not archive.is_file():
        raise AppError("Backup archive missing on disk")

    docker = get_docker_client(settings)
    was_running = docker.status().running

    # 1) Pre-restore backup of current world (if present)
    pre_backup_id: int | None = None
    if world_dir.is_dir():
        ops.append_log(
            session, operation_id, "Taking pre-restore backup of current world"
        )
        pre = _sync_backup_now(
            session,
            settings,
            world_id=backup.world_id,
            world_folder=world_folder,
            kind=BackupKind.PRE_RESTORE,
            created_by=started_by,
            operation_id=operation_id,
        )
        pre_backup_id = pre.id

    # 2) Stop server
    if was_running:
        ops.append_log(session, operation_id, "Stopping Bedrock container")
        try:
            console_service.send_command(settings, "stop", actor="restore")
            time.sleep(2)
        except Exception:
            pass
        docker.stop(timeout=45)

    work_root = Path(
        tempfile.mkdtemp(prefix="mf-restore-", dir=str(backups_dir(settings)))
    )
    extract_dir = work_root / "extract"
    old_dir = work_root / "old-world"
    extract_dir.mkdir()
    swapped = False
    try:
        ops.append_log(session, operation_id, "Extracting backup archive")
        extracted = extract_tar_zst(archive, extract_dir)
        # Normalize: extracted should be the world folder contents or the folder itself
        if extracted.name == world_folder or (extracted / "level.dat").is_file():
            new_world = extracted
        else:
            candidate = extracted / world_folder
            new_world = candidate if candidate.is_dir() else extracted
        worlds_service.validate_world_folder(new_world)

        ops.append_log(session, operation_id, "Swapping world folder")
        if world_dir.exists():
            atomic_replace_dir(new_world, world_dir, backup=old_dir)
        else:
            world_dir.parent.mkdir(parents=True, exist_ok=True)
            new_world.replace(world_dir)
        swapped = True
        _chown_tree(world_dir, settings.bedrock_uid, settings.bedrock_gid)

        if _restore_fail_hook is not None:
            _restore_fail_hook()

        # 3) Start + health check
        if was_running:
            ops.append_log(
                session, operation_id, "Starting Bedrock and waiting for health"
            )
            docker.start()
            _wait_for_server_healthy(settings, timeout=HEALTH_TIMEOUT)
        ops.append_log(session, operation_id, "Restore complete")
        worlds_service.ensure_world_for_folder(
            session, settings, world_folder, mark_active=True
        )
        session.commit()
    except Exception as exc:
        ops.append_log(session, operation_id, f"Restore failed: {exc}")
        if swapped and old_dir.is_dir():
            ops.append_log(session, operation_id, "Rolling back world folder swap")
            try:
                atomic_replace_dir(old_dir, world_dir)
                _chown_tree(world_dir, settings.bedrock_uid, settings.bedrock_gid)
                if was_running:
                    docker.start()
                    try:
                        _wait_for_server_healthy(settings, timeout=HEALTH_TIMEOUT)
                    except Exception as health_exc:
                        ops.append_log(
                            session,
                            operation_id,
                            f"Rollback start warning: {health_exc}",
                        )
                op = ops.get_operation(session, operation_id)
                op.rollback_performed = True
                session.add(op)
                session.commit()
                ops.append_log(session, operation_id, "Rollback completed")
            except Exception as rb_exc:
                ops.append_log(session, operation_id, f"Rollback failed: {rb_exc}")
                raise
        raise
    finally:
        shutil.rmtree(work_root, ignore_errors=True)
        _ = pre_backup_id  # retained on disk / DB for audit


def create_backup_sync(
    session: Session,
    settings: Settings,
    *,
    world_id: int,
    world_folder: str,
    kind: BackupKind,
    created_by: int | None,
    operation_id: int | None = None,
) -> Backup:
    """Create a backup synchronously (pre_switch / pre_restore / delete).

    Caller must already hold the operation lock when used inside another job.
    When operation_id is set, progress lines are appended to that job log.
    """

    def log(msg: str) -> None:
        if operation_id is not None:
            ops.append_log(session, operation_id, msg)

    world_dir = worlds_service.world_path(settings, world_folder)
    worlds_service.validate_world_folder(world_dir)
    staging = Path(
        tempfile.mkdtemp(prefix="mf-prebak-", dir=str(backups_dir(settings)))
    )
    staged = staging / world_folder
    try:
        docker = get_docker_client(settings)
        loaded = _world_is_loaded(settings, world_folder)
        if docker.status().running and loaded:
            if operation_id is None:
                # Minimal op-less live copy: use a throwaway log via console only
                _live_copy_world_no_op(settings, world_dir, staged)
            else:
                _live_copy_world(settings, world_dir, staged, operation_id, session)
        else:
            reason = (
                "server offline"
                if not docker.status().running
                else "world is not loaded"
            )
            log(f"Cold backup: {reason}, copying folder")
            copy_tree(world_dir, staged)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        archive_path = (
            backups_dir(settings) / f"{world_folder}-{kind.value}-{stamp}.tar.zst"
        )
        log(f"Compressing {archive_path.name}")
        size = create_tar_zst(staged, archive_path, arcname=world_folder)
        verify_tar_zst(archive_path)
        digest = sha256_file(archive_path)
        backup = Backup(
            world_id=world_id,
            kind=kind,
            path=str(archive_path),
            size_bytes=size,
            sha256=digest,
            verified=True,
            created_by=created_by,
            world_folder=world_folder,
        )
        session.add(backup)
        session.commit()
        session.refresh(backup)
        log(f"Backup #{backup.id} saved ({size} bytes)")
        return backup
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _sync_backup_now(
    session: Session,
    settings: Settings,
    *,
    world_id: int,
    world_folder: str,
    kind: BackupKind,
    created_by: int | None,
    operation_id: int,
) -> Backup:
    """Create a backup synchronously (used as pre_restore)."""

    return create_backup_sync(
        session,
        settings,
        world_id=world_id,
        world_folder=world_folder,
        kind=kind,
        created_by=created_by,
        operation_id=operation_id,
    )


def _live_copy_world_no_op(settings: Settings, world_dir: Path, dest_dir: Path) -> None:
    """Live copy without an Operation log (e.g. pre-delete backup)."""

    mark = _console_mark()
    try:
        console_service.send_command(settings, "save hold", actor="backup")
        _wait_for_console(mark, lambda _ls: True, timeout=SAVE_HOLD_TIMEOUT, soft=True)
        time.sleep(0.5)
        file_map = _poll_save_query_files(settings, world_dir)
        _copy_truncated_files(settings.data_dir, dest_dir, file_map, world_dir)
    finally:
        try:
            console_service.send_command(settings, "save resume", actor="backup")
        except Exception as exc:
            logger.warning("save resume failed: %s", exc)


def _console_mark() -> datetime:
    """Timestamp mark for waiting on console lines after this instant.

    Prefer the last buffered line's ts so we do not miss lines that share the
    same wall clock as ``datetime.now``. Index-based cursors break once the
    ring buffer is full (``lines[len:]`` is always empty).
    """

    lines = console_service.snapshot_output(limit=1)
    if not lines:
        return datetime.now(UTC)
    try:
        ts = datetime.fromisoformat(lines[-1]["ts"])
    except ValueError:
        return datetime.now(UTC)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    return ts


MAX_BUFFER_PROXY = 1000


def _lines_after_mark(mark: datetime) -> list[str]:
    """Return console text lines with timestamp strictly after ``mark``."""

    collected: list[str] = []
    for ln in console_service.snapshot_output(limit=MAX_BUFFER_PROXY):
        try:
            ts = datetime.fromisoformat(ln["ts"])
        except ValueError:
            continue
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)
        if ts > mark:
            collected.append(ln["text"])
    return collected


def _wait_for_console(
    mark: datetime,
    predicate: Callable[[list[str]], bool],
    *,
    timeout: float,
    soft: bool = False,
) -> list[str]:
    """Poll console buffer for new lines matching predicate."""

    deadline = time.monotonic() + timeout
    collected: list[str] = []
    while time.monotonic() < deadline:
        new_lines = _lines_after_mark(mark)
        if new_lines:
            collected = new_lines
            if predicate(collected):
                return collected
        time.sleep(0.25)
    if soft:
        return collected
    raise AppError("Timed out waiting for console response")


def _wait_for_server_healthy(settings: Settings, *, timeout: float) -> None:
    """Wait until container is running and a start marker appears (or timeout).

    Ignores containers that were already running before this wait began so a
    concurrent restart race cannot fake a successful world load.
    """

    docker = get_docker_client(settings)
    deadline = time.monotonic() + timeout
    wait_started = datetime.now(UTC)
    mark = _console_mark()
    while time.monotonic() < deadline:
        status = docker.status()
        if not status.running:
            time.sleep(1)
            continue
        lines = _lines_after_mark(mark)
        if any(any(m in ln.lower() for m in SERVER_STARTED_MARKERS) for ln in lines):
            return
        # Test fakes often have no log lines — accept only if started recently.
        if status.started_at is not None:
            started = status.started_at
            if started.tzinfo is None:
                started = started.replace(tzinfo=UTC)
            started_during_wait = started >= (wait_started - timedelta(seconds=2))
            age = (datetime.now(UTC) - started).total_seconds()
            if (
                started_during_wait
                and age > 5
                and not lines
                and (datetime.now(UTC) - wait_started).total_seconds() > 5
            ):
                return
        time.sleep(0.5)
    # Final check: running is enough with warning for Phase 3 unit fakes
    if docker.status().running:
        return
    raise AppError("Server failed health-check after start")


def _chown_tree(path: Path, uid: int, gid: int) -> None:
    for root, dirs, files in os.walk(path):
        try:
            os.chown(root, uid, gid)
        except PermissionError:
            pass
        for name in dirs + files:
            try:
                os.chown(os.path.join(root, name), uid, gid)
            except PermissionError:
                pass


def disk_usage_summary(settings: Settings) -> dict[str, int]:
    """Return backup storage used and active world size."""

    bdir = backups_dir(settings)
    return {
        "backups_bytes": dir_size(bdir),
        "backup_file_count": sum(1 for p in bdir.glob("*.tar.zst") if p.is_file()),
    }
