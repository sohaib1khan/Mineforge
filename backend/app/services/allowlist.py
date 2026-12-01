"""Allowlist and operator (permissions.json) management."""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.core.errors import AppError, ConflictError, NotFoundError
from app.services import console as console_service
from app.services.docker_client import get_docker_client
from app.services.paths import resolve_under

logger = logging.getLogger(__name__)

# Quotes and newlines would break the Bedrock console command.
_UNSAFE_GAMERTAG = re.compile(r'[\r\n"\\;]')


@dataclass(frozen=True)
class AllowlistUpdate:
    """Allowlist file contents plus a short note for the panel."""

    entries: list[dict[str, Any]]
    note: str


def allowlist_path(settings: Settings) -> Path:
    return resolve_under(settings.data_dir, "allowlist.json")


def permissions_path(settings: Settings) -> Path:
    return resolve_under(settings.data_dir, "permissions.json")


def _read_json_list(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AppError(f"Invalid JSON in {path.name}", status_code=500) from exc
    if not isinstance(data, list):
        raise AppError(f"{path.name} must be a JSON array", status_code=500)
    return [item for item in data if isinstance(item, dict)]


def _atomic_write_json(
    path: Path, payload: list[dict[str, Any]], *, uid: int, gid: int
) -> None:
    """Atomically rewrite a JSON list file under /data.

    Raises:
        AppError: if the data directory is not writable (common when the app
            UID does not match the Bedrock data owner).
    """

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(payload, indent=2) + "\n"
        fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.")
        tmp_path = Path(tmp_name)
    except OSError as exc:
        raise AppError(
            f"Cannot write {path.name}: {exc}. "
            "MineForge must run as the same UID/GID that owns the Bedrock data "
            "directory (set BEDROCK_UID/BEDROCK_GID or MINEFORGE_RUNTIME_UID/GID).",
            status_code=500,
        ) from exc
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chown(tmp_path, uid, gid)
        except PermissionError:
            logger.warning("Could not chown %s", tmp_path)
        tmp_path.replace(path)
        try:
            os.chown(path, uid, gid)
        except PermissionError:
            logger.warning("Could not chown %s", path)
    except OSError as exc:
        tmp_path.unlink(missing_ok=True)
        raise AppError(
            f"Failed to update {path.name}: {exc}. "
            "Check that /data is writable by the MineForge runtime user.",
            status_code=500,
        ) from exc
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _console_gamertag(name: str) -> str:
    """Return a gamertag safe to place in one console command.

    Raises:
        AppError: if the name could change the command.
    """

    cleaned = name.strip()
    if not cleaned or _UNSAFE_GAMERTAG.search(cleaned):
        raise AppError("Gamertag contains characters the console cannot accept")
    return cleaned


def _bedrock_running(settings: Settings) -> bool:
    """True when the Bedrock container is up. False if Docker is unreachable."""

    try:
        return bool(get_docker_client(settings).status().running)
    except Exception as exc:
        logger.info("Allowlist live sync skipped: %s", exc)
        return False


def _push_allowlist_live(
    settings: Settings, *, removed: list[str], added: list[str]
) -> str:
    """Tell a running Bedrock to drop its in-memory allowlist and reload the file.

    Bedrock rewrites allowlist.json from memory, so a file-only delete comes back.
    """

    if not _bedrock_running(settings):
        return "Saved allowlist.json. It applies when Bedrock is running."
    try:
        for name in removed:
            console_service.send_command(
                settings,
                f'allowlist remove "{_console_gamertag(name)}"',
                actor="allowlist",
            )
        for name in added:
            console_service.send_command(
                settings,
                f'allowlist add "{_console_gamertag(name)}"',
                actor="allowlist",
            )
        console_service.send_command(settings, "allowlist reload", actor="allowlist")
    except AppError as exc:
        logger.warning("Allowlist console sync failed: %s", exc)
        return (
            "Saved allowlist.json, but Bedrock did not reload it. "
            "Restart Bedrock if the name comes back."
        )
    return "Allowlist updated on the running server."


def list_allowlist(settings: Settings) -> list[dict[str, Any]]:
    """Return allowlist entries."""

    return _read_json_list(allowlist_path(settings))


def add_allowlist_entry(
    settings: Settings, *, name: str, xuid: str | None = None
) -> AllowlistUpdate:
    """Add a gamertag to the allowlist and reload it on a running server.

    Raises:
        ConflictError: if the name already exists.
        AppError: if the gamertag cannot be sent to the console.
    """

    name = _console_gamertag(name)
    entries = list_allowlist(settings)
    if any(str(e.get("name", "")).lower() == name.lower() for e in entries):
        raise ConflictError("Gamertag already on allowlist")
    entry: dict[str, Any] = {"name": name, "ignoresPlayerLimit": False}
    if xuid:
        entry["xuid"] = xuid.strip()
    entries.append(entry)
    _atomic_write_json(
        allowlist_path(settings),
        entries,
        uid=settings.bedrock_uid,
        gid=settings.bedrock_gid,
    )
    note = _push_allowlist_live(settings, removed=[], added=[name])
    return AllowlistUpdate(entries=entries, note=note)


def remove_allowlist_entry(settings: Settings, name: str) -> AllowlistUpdate:
    """Remove a gamertag from the allowlist and reload it on a running server.

    Raises:
        NotFoundError: if missing.
        AppError: if the stored gamertag cannot be sent to the console.
    """

    name = name.strip()
    entries = list_allowlist(settings)
    removed = [
        str(e.get("name"))
        for e in entries
        if str(e.get("name", "")).lower() == name.lower() and e.get("name")
    ]
    next_entries = [
        e for e in entries if str(e.get("name", "")).lower() != name.lower()
    ]
    if len(next_entries) == len(entries):
        raise NotFoundError("Gamertag not on allowlist")
    for stored in removed:
        _console_gamertag(stored)
    _atomic_write_json(
        allowlist_path(settings),
        next_entries,
        uid=settings.bedrock_uid,
        gid=settings.bedrock_gid,
    )
    note = _push_allowlist_live(settings, removed=removed, added=[])
    return AllowlistUpdate(entries=next_entries, note=note)


def list_ops(settings: Settings) -> list[dict[str, Any]]:
    """Return permissions.json operator/member entries."""

    return _read_json_list(permissions_path(settings))


def set_permission(
    settings: Settings,
    *,
    xuid: str,
    permission: str,
    name: str | None = None,
) -> list[dict[str, Any]]:
    """Upsert a permissions.json entry by XUID.

    Raises:
        AppError: invalid permission level.
    """

    permission = permission.strip().lower()
    if permission not in {"visitor", "member", "operator"}:
        raise AppError("permission must be visitor, member, or operator")
    xuid = xuid.strip()
    if not xuid:
        raise AppError("xuid is required")

    entries = list_ops(settings)
    found = False
    for entry in entries:
        if str(entry.get("xuid", "")) == xuid:
            entry["permission"] = permission
            if name:
                entry["name"] = name
            found = True
            break
    if not found:
        item: dict[str, Any] = {"xuid": xuid, "permission": permission}
        if name:
            item["name"] = name
        entries.append(item)

    _atomic_write_json(
        permissions_path(settings),
        entries,
        uid=settings.bedrock_uid,
        gid=settings.bedrock_gid,
    )
    return entries


def remove_permission(settings: Settings, xuid: str) -> list[dict[str, Any]]:
    """Remove a permissions entry by XUID."""

    xuid = xuid.strip()
    entries = list_ops(settings)
    next_entries = [e for e in entries if str(e.get("xuid", "")) != xuid]
    if len(next_entries) == len(entries):
        raise NotFoundError("Permission entry not found")
    _atomic_write_json(
        permissions_path(settings),
        next_entries,
        uid=settings.bedrock_uid,
        gid=settings.bedrock_gid,
    )
    return next_entries
