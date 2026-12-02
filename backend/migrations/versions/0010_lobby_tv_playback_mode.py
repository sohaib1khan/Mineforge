"""Lobby TV playback mode (next / replay / manual).

Revision ID: 0010_lobby_tv_playback_mode
Revises: 0009_lobby_tv_playlist
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_lobby_tv_playback_mode"
down_revision: str | None = "0009_lobby_tv_playlist"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("lobby_tv_settings") as batch:
        batch.add_column(
            sa.Column(
                "playback_mode",
                sa.String(length=16),
                nullable=False,
                server_default="next",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("lobby_tv_settings") as batch:
        batch.drop_column("playback_mode")
