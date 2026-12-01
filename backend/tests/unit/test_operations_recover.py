"""Orphaned operation recovery and admin cancel."""

from __future__ import annotations

import threading

import pytest
from app.core.errors import AppError, ConflictError
from app.db.session import get_engine
from app.models.operation import Operation, OperationStatus, OperationType
from app.services import operations as ops
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlmodel import Session

from tests.conftest import login


def test_recover_orphaned_operations(db_session: Session) -> None:
    running = Operation(
        type=OperationType.ADDON_BACKUP,
        status=OperationStatus.RUNNING,
        log="[started]",
    )
    queued = Operation(
        type=OperationType.SWITCH,
        status=OperationStatus.QUEUED,
        log="",
    )
    done = Operation(
        type=OperationType.BACKUP,
        status=OperationStatus.SUCCEEDED,
        log="ok",
    )
    db_session.add(running)
    db_session.add(queued)
    db_session.add(done)
    db_session.commit()
    db_session.refresh(running)
    db_session.refresh(queued)
    db_session.refresh(done)

    count = ops.recover_orphaned_operations(db_session)
    assert count == 2
    db_session.refresh(running)
    db_session.refresh(queued)
    db_session.refresh(done)
    assert running.status == OperationStatus.FAILED
    assert queued.status == OperationStatus.FAILED
    assert done.status == OperationStatus.SUCCEEDED
    assert "Recovered after process restart" in (running.log or "")
    assert ops.get_running_operation(db_session) is None


def test_append_log_releases_sqlite_write_lock(db_session: Session) -> None:
    op = Operation(
        type=OperationType.SWITCH,
        status=OperationStatus.RUNNING,
        log="",
    )
    db_session.add(op)
    db_session.commit()
    db_session.refresh(op)
    assert op.id is not None
    ops.append_log(db_session, op.id, "Polling save query until files ready")

    other = Session(get_engine())
    try:
        other.connection().exec_driver_sql("PRAGMA busy_timeout=300")
        row = other.get(Operation, op.id)
        assert row is not None
        row.log = (row.log or "") + " extra"
        other.add(row)
        try:
            other.commit()
        except OperationalError as exc:
            pytest.fail(f"append_log left the sqlite write lock held: {exc}")
    finally:
        other.close()


def test_cancel_running_operation_releases_lock(db_session: Session) -> None:
    stuck = ops.create_operation(
        db_session, op_type=OperationType.SWITCH, params=None, started_by=None
    )
    db_session.commit()
    assert stuck.id is not None
    ops.set_status(db_session, stuck.id, OperationStatus.RUNNING)
    ops.acquire_lock(db_session, stuck.id)
    assert ops.is_busy()

    cancelled = ops.cancel_operation(
        db_session, stuck.id, user_id=None, actor="admin_one", ip=None
    )
    assert cancelled.status == OperationStatus.FAILED
    assert "Cancelled by admin_one" in (cancelled.log or "")
    assert not ops.is_busy()
    assert ops.get_running_operation(db_session) is None

    nxt = ops.create_operation(
        db_session, op_type=OperationType.BACKUP, params=None, started_by=None
    )
    db_session.commit()
    assert nxt.id is not None
    ops.acquire_lock(db_session, nxt.id)
    try:
        assert ops.is_busy()
        assert ops.get_active_operation_id() == nxt.id
    finally:
        ops.release_lock(nxt.id)


def test_cancelled_worker_does_not_unlock_the_next_job(db_session: Session) -> None:
    stuck = ops.create_operation(
        db_session, op_type=OperationType.SWITCH, params=None, started_by=None
    )
    db_session.commit()
    assert stuck.id is not None
    ops.set_status(db_session, stuck.id, OperationStatus.RUNNING)
    ops.acquire_lock(db_session, stuck.id)
    ops.cancel_operation(db_session, stuck.id, user_id=None, actor="admin_one", ip=None)

    nxt = ops.create_operation(
        db_session, op_type=OperationType.BACKUP, params=None, started_by=None
    )
    db_session.commit()
    assert nxt.id is not None
    ops.set_status(db_session, nxt.id, OperationStatus.RUNNING)
    ops.acquire_lock(db_session, nxt.id)
    ops.release_lock(stuck.id)
    assert ops.is_busy()
    assert ops.get_active_operation_id() == nxt.id
    ops.release_lock(nxt.id)
    assert not ops.is_busy()


def test_cancel_finished_operation_conflicts(db_session: Session) -> None:
    done = ops.create_operation(
        db_session, op_type=OperationType.BACKUP, params=None, started_by=None
    )
    db_session.commit()
    assert done.id is not None
    ops.set_status(db_session, done.id, OperationStatus.SUCCEEDED)
    with pytest.raises(ConflictError, match="already"):
        ops.cancel_operation(
            db_session, done.id, user_id=None, actor="admin_one", ip=None
        )


def test_cancel_stops_worker_from_marking_success(db_session: Session) -> None:
    op = ops.create_operation(
        db_session, op_type=OperationType.SWITCH, params=None, started_by=None
    )
    db_session.commit()
    assert op.id is not None
    started = threading.Event()
    release = threading.Event()

    def work(session: Session, operation_id: int) -> None:
        started.set()
        assert release.wait(5)
        ops.checkpoint(operation_id)

    ops.run_in_background(op.id, work)
    assert started.wait(5)
    ops.cancel_operation(db_session, op.id, user_id=None, actor="admin_one", ip=None)
    release.set()
    latest = ops.get_operation(db_session, op.id)
    for _ in range(50):
        db_session.expire_all()
        latest = ops.get_operation(db_session, op.id)
        if latest.status == OperationStatus.FAILED and not ops.is_busy():
            break
        threading.Event().wait(0.05)
    assert latest.status == OperationStatus.FAILED
    assert not ops.is_busy()


def test_checkpoint_raises_after_cancel(db_session: Session) -> None:
    op = ops.create_operation(
        db_session, op_type=OperationType.SWITCH, params=None, started_by=None
    )
    db_session.commit()
    assert op.id is not None
    ops.request_cancel(op.id)
    with pytest.raises(AppError, match="Cancelled by admin"):
        ops.checkpoint(op.id)


def test_admin_can_cancel_from_the_api(
    client: TestClient, admin_user, player_user
) -> None:
    with Session(get_engine()) as session:
        op = ops.create_operation(
            session, op_type=OperationType.SWITCH, params=None, started_by=None
        )
        session.commit()
        assert op.id is not None
        ops.set_status(session, op.id, OperationStatus.RUNNING)
        op_id = op.id

    player = login(client, "player_one", "player-password-12")
    denied = client.post(
        f"/api/operations/{op_id}/cancel",
        headers={"X-CSRF-Token": player["csrf_token"]},
    )
    assert denied.status_code == 403

    admin = login(client, "admin_one", "admin-password-12")
    stopped = client.post(
        f"/api/operations/{op_id}/cancel",
        headers={"X-CSRF-Token": admin["csrf_token"]},
    )
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["status"] == "failed"
    assert "Cancelled by admin_one" in stopped.json()["log"]

    again = client.post(
        f"/api/operations/{op_id}/cancel",
        headers={"X-CSRF-Token": admin["csrf_token"]},
    )
    assert again.status_code == 409
