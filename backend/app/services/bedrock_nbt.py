"""Minimal little-endian NBT helpers for Bedrock ``level.dat``.

Reads compounds for world insight and can patch root-level TAG_INT fields
(e.g. GameType / Difficulty) in place without a full rewrite.
"""

from __future__ import annotations

import logging
import os
import struct
from pathlib import Path
from typing import Any

from app.core.errors import AppError

logger = logging.getLogger(__name__)

TAG_END = 0
TAG_BYTE = 1
TAG_SHORT = 2
TAG_INT = 3
TAG_LONG = 4
TAG_FLOAT = 5
TAG_DOUBLE = 6
TAG_BYTE_ARRAY = 7
TAG_STRING = 8
TAG_LIST = 9
TAG_COMPOUND = 10
TAG_INT_ARRAY = 11
TAG_LONG_ARRAY = 12


class _Reader:
    def __init__(self, data: bytes, offset: int = 0) -> None:
        self.data = data
        self.offset = offset

    def remaining(self) -> int:
        return len(self.data) - self.offset

    def read(self, n: int) -> bytes:
        if self.remaining() < n:
            raise AppError("Truncated NBT data")
        out = self.data[self.offset : self.offset + n]
        self.offset += n
        return out

    def u8(self) -> int:
        return self.read(1)[0]

    def i16(self) -> int:
        return struct.unpack("<h", self.read(2))[0]

    def i32(self) -> int:
        return struct.unpack("<i", self.read(4))[0]

    def i64(self) -> int:
        return struct.unpack("<q", self.read(8))[0]

    def f32(self) -> float:
        return struct.unpack("<f", self.read(4))[0]

    def f64(self) -> float:
        return struct.unpack("<d", self.read(8))[0]

    def string(self) -> str:
        length = struct.unpack("<H", self.read(2))[0]
        raw = self.read(length)
        return raw.decode("utf-8", errors="replace")


def _read_payload(reader: _Reader, tag_type: int) -> Any:
    if tag_type == TAG_BYTE:
        return reader.u8()
    if tag_type == TAG_SHORT:
        return reader.i16()
    if tag_type == TAG_INT:
        return reader.i32()
    if tag_type == TAG_LONG:
        return reader.i64()
    if tag_type == TAG_FLOAT:
        return reader.f32()
    if tag_type == TAG_DOUBLE:
        return reader.f64()
    if tag_type == TAG_BYTE_ARRAY:
        count = reader.i32()
        return list(reader.read(max(0, count)))
    if tag_type == TAG_STRING:
        return reader.string()
    if tag_type == TAG_LIST:
        item_type = reader.u8()
        count = reader.i32()
        if count < 0:
            raise AppError("Invalid NBT list length")
        return [_read_payload(reader, item_type) for _ in range(count)]
    if tag_type == TAG_COMPOUND:
        return _read_compound(reader)
    if tag_type == TAG_INT_ARRAY:
        count = reader.i32()
        return [struct.unpack("<i", reader.read(4))[0] for _ in range(max(0, count))]
    if tag_type == TAG_LONG_ARRAY:
        count = reader.i32()
        return [struct.unpack("<q", reader.read(8))[0] for _ in range(max(0, count))]
    raise AppError(f"Unsupported NBT tag type {tag_type}")


def _read_compound(reader: _Reader) -> dict[str, Any]:
    out: dict[str, Any] = {}
    while True:
        tag_type = reader.u8()
        if tag_type == TAG_END:
            return out
        name = reader.string()
        out[name] = _read_payload(reader, tag_type)


def parse_bedrock_level_dat(path: Path) -> dict[str, Any]:
    """Parse a Bedrock ``level.dat`` into a Python dict (root compound).

    Raises:
        AppError: missing file or corrupt NBT.
    """

    if not path.is_file():
        raise AppError("level.dat not found", status_code=404)
    data = path.read_bytes()
    if len(data) < 8:
        raise AppError("level.dat too small")
    # 4-byte storage version + 4-byte length, then little-endian NBT.
    reader = _Reader(data, offset=8)
    tag_type = reader.u8()
    if tag_type != TAG_COMPOUND:
        raise AppError("level.dat root is not a compound")
    _ = reader.string()  # root name (often empty)
    return _read_compound(reader)


def _collect_root_int_offsets(reader: _Reader, found: dict[str, int]) -> None:
    """Walk a compound and record payload offsets for root-level TAG_INT fields."""

    while True:
        tag_type = reader.u8()
        if tag_type == TAG_END:
            return
        name = reader.string()
        if tag_type == TAG_INT:
            found[name] = reader.offset
            _ = reader.i32()
            continue
        # Skip nested payloads without recording nested names (avoid collisions).
        _ = _read_payload(reader, tag_type)


def patch_level_dat_ints(
    path: Path,
    updates: dict[str, int],
    *,
    uid: int | None = None,
    gid: int | None = None,
    strict: bool = True,
) -> list[str]:
    """Patch root-level TAG_INT fields in a Bedrock ``level.dat`` in place.

    Payload size is unchanged, so the 8-byte length header stays valid. Callers
    must not write while Bedrock has the world loaded (stop the server first).

    Returns:
        Names of fields that were written.

    Raises:
        AppError: missing file, corrupt NBT, or (when ``strict``) a requested
        field is absent.
    """

    if not updates:
        return []
    if not path.is_file():
        raise AppError("level.dat not found", status_code=404)
    raw = path.read_bytes()
    if len(raw) < 8:
        raise AppError("level.dat too small")
    reader = _Reader(raw, offset=8)
    tag_type = reader.u8()
    if tag_type != TAG_COMPOUND:
        raise AppError("level.dat root is not a compound")
    _ = reader.string()
    found: dict[str, int] = {}
    _collect_root_int_offsets(reader, found)

    missing = [key for key in updates if key not in found]
    if missing and strict:
        raise AppError(
            "level.dat is missing required field(s): " + ", ".join(sorted(missing))
        )
    if missing:
        logger.warning("level.dat missing field(s) skipped: %s", ", ".join(missing))

    data = bytearray(raw)
    patched: list[str] = []
    for key, value in updates.items():
        offset = found.get(key)
        if offset is None:
            continue
        struct.pack_into("<i", data, offset, int(value))
        patched.append(key)
    if not patched:
        return []
    path.write_bytes(data)
    if uid is not None and gid is not None:
        try:
            os.chown(path, uid, gid)
        except OSError:
            logger.warning("Could not chown %s to %s:%s", path, uid, gid)
    return patched


class _TagLoc:
    """Where one named tag lives inside a parsed ``level.dat``."""

    def __init__(
        self,
        tag_type: int,
        payload_offset: int,
        end_tag_offset: int | None,
        children: dict[str, _TagLoc],
    ) -> None:
        self.tag_type = tag_type
        self.payload_offset = payload_offset
        self.end_tag_offset = end_tag_offset
        self.children = children


def _index_compound(reader: _Reader) -> tuple[dict[str, _TagLoc], int]:
    """Index a compound. Returns children and the offset of its TAG_END byte."""

    children: dict[str, _TagLoc] = {}
    while True:
        tag_type = reader.u8()
        if tag_type == TAG_END:
            return children, reader.offset - 1
        name = reader.string()
        payload_offset = reader.offset
        if tag_type == TAG_COMPOUND:
            nested, end_tag = _index_compound(reader)
            children[name] = _TagLoc(tag_type, payload_offset, end_tag, nested)
            continue
        _ = _read_payload(reader, tag_type)
        children[name] = _TagLoc(tag_type, payload_offset, None, {})


def _index_level_dat(raw: bytes) -> tuple[dict[str, _TagLoc], int]:
    """Index the root compound of a Bedrock ``level.dat`` payload."""

    if len(raw) < 8:
        raise AppError("level.dat too small")
    reader = _Reader(raw, offset=8)
    tag_type = reader.u8()
    if tag_type != TAG_COMPOUND:
        raise AppError("level.dat root is not a compound")
    _ = reader.string()
    return _index_compound(reader)


def _encode_named_tag(tag_type: int, name: str, value: int) -> bytes:
    """Encode one little-endian named byte or int tag."""

    raw_name = name.encode("utf-8")
    if len(raw_name) > 65535:
        raise AppError("NBT name is too long")
    head = bytes([tag_type]) + struct.pack("<H", len(raw_name)) + raw_name
    if tag_type == TAG_BYTE:
        if not 0 <= int(value) <= 255:
            raise AppError(f"{name} must be a byte")
        return head + bytes([int(value)])
    if tag_type == TAG_INT:
        return head + struct.pack("<i", int(value))
    raise AppError(f"Unsupported NBT patch type for {name}")


def _write_inplace(data: bytearray, loc: _TagLoc, value: int) -> None:
    if loc.tag_type == TAG_BYTE:
        if not 0 <= int(value) <= 255:
            raise AppError("NBT byte out of range")
        data[loc.payload_offset] = int(value)
        return
    if loc.tag_type == TAG_INT:
        struct.pack_into("<i", data, loc.payload_offset, int(value))
        return
    raise AppError("Cannot patch this NBT type in place")


def apply_level_dat_tags(
    path: Path,
    updates: dict[tuple[str, ...], tuple[int, int]],
    *,
    uid: int | None = None,
    gid: int | None = None,
) -> list[str]:
    """Set root or one-level-nested byte/int tags in a Bedrock ``level.dat``.

    Existing tags are overwritten in place. Missing tags are inserted, including
    a new ``experiments`` compound when that parent is absent. The 4-byte length
    header is rewritten to match the payload. Callers must not write while
    Bedrock has the world loaded.

    ``updates`` maps a tag path (``("cheatsEnabled",)`` or
    ``("experiments", "gametest")``) to ``(tag_type, value)``.

    Returns:
        Dotted names of tags that were written.

    Raises:
        AppError: missing file, corrupt NBT, a type mismatch, or a path deeper
        than one compound.
    """

    if not updates:
        return []
    if not path.is_file():
        raise AppError("level.dat not found", status_code=404)
    raw = path.read_bytes()
    children, root_end = _index_level_dat(raw)
    data = bytearray(raw)
    written: list[str] = []
    inserts: dict[int, list[bytes]] = {}

    def queue(at: int, blob: bytes, label: str) -> None:
        inserts.setdefault(at, []).append(blob)
        written.append(label)

    pending_experiments: list[tuple[str, int, int]] = []
    experiments = children.get("experiments")

    for tag_path, (tag_type, value) in updates.items():
        if len(tag_path) == 1:
            name = tag_path[0]
            loc = children.get(name)
            label = name
            if loc is None:
                queue(root_end, _encode_named_tag(tag_type, name, value), label)
                continue
            if loc.tag_type != tag_type:
                raise AppError(f"level.dat field {name} has an unexpected type")
            _write_inplace(data, loc, value)
            written.append(label)
            continue
        if len(tag_path) != 2 or tag_path[0] != "experiments":
            raise AppError("Unsupported level.dat path: " + ".".join(tag_path))
        name = tag_path[1]
        label = f"experiments.{name}"
        if experiments is None or experiments.tag_type != TAG_COMPOUND:
            pending_experiments.append((name, tag_type, value))
            written.append(label)
            continue
        loc = experiments.children.get(name)
        if loc is None:
            if experiments.end_tag_offset is None:
                raise AppError("experiments compound is missing its end tag")
            queue(
                experiments.end_tag_offset,
                _encode_named_tag(tag_type, name, value),
                label,
            )
            continue
        if loc.tag_type != tag_type:
            raise AppError(f"level.dat field {label} has an unexpected type")
        _write_inplace(data, loc, value)
        written.append(label)

    if pending_experiments:
        if experiments is not None and experiments.tag_type != TAG_COMPOUND:
            raise AppError("level.dat experiments field is not a compound")
        body = b"".join(
            _encode_named_tag(tag_type, name, value)
            for name, tag_type, value in pending_experiments
        )
        raw_name = b"experiments"
        blob = (
            bytes([TAG_COMPOUND])
            + struct.pack("<H", len(raw_name))
            + raw_name
            + body
            + bytes([TAG_END])
        )
        inserts.setdefault(root_end, []).append(blob)

    for offset in sorted(inserts, reverse=True):
        blob = b"".join(inserts[offset])
        data[offset:offset] = blob

    _children, new_root_end = _index_level_dat(bytes(data))
    struct.pack_into("<i", data, 4, new_root_end + 1 - 8)
    path.write_bytes(data)
    if uid is not None and gid is not None:
        try:
            os.chown(path, uid, gid)
        except OSError:
            logger.warning("Could not chown %s to %s:%s", path, uid, gid)
    return written


def level_dat_insight(path: Path) -> dict[str, Any]:
    """Extract dashboard-friendly fields from ``level.dat``."""

    root = parse_bedrock_level_dat(path)
    experiments = root.get("experiments")
    experiment_flags: list[str] = []
    if isinstance(experiments, dict):
        for key, value in experiments.items():
            if key in {"experiments_ever_used", "saved_with_toggled_experiments"}:
                continue
            if value in (1, True) or value == 1.0:
                experiment_flags.append(str(key))

    def _num(*keys: str) -> int | float | None:
        for key in keys:
            if key in root and isinstance(root[key], int | float):
                return root[key]
        return None

    seed = root.get("RandomSeed")
    return {
        "level_name": str(root.get("LevelName") or "") or None,
        "seed": str(seed) if seed is not None else None,
        "game_type": _num("GameType"),
        "generator": _num("Generator"),
        "spawn": {
            "x": _num("SpawnX"),
            "y": _num("SpawnY"),
            "z": _num("SpawnZ"),
        },
        "time": _num("Time"),
        "current_tick": _num("currentTick"),
        "rain_level": _num("rainLevel"),
        "lightning_level": _num("lightningLevel"),
        "has_been_loaded_in_creative": bool(root.get("hasBeenLoadedInCreative")),
        "bonus_chest": bool(root.get("bonusChestEnabled") or root.get("bonusChest")),
        "start_with_map": bool(root.get("startWithMapEnabled")),
        "experiments": sorted(experiment_flags),
        "multiplayer": bool(root.get("MultiplayerGame")),
        "commands_enabled": bool(root.get("commandsEnabled")),
        "world_start_count": _num("worldStartCount"),
    }
