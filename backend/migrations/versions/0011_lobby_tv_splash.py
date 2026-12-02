"""Lobby TV welcome splash settings.

Revision ID: 0011_lobby_tv_splash
Revises: 0010_lobby_tv_playback_mode
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_lobby_tv_splash"
down_revision: str | None = "0010_lobby_tv_playback_mode"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DEFAULT_SPLASH = "Welcome to MineForge.\nYour host welcomes you."


def upgrade() -> None:
    with op.batch_alter_table("lobby_tv_settings") as batch:
        batch.add_column(
            sa.Column(
                "splash_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            )
        )
        batch.add_column(
            sa.Column(
                "splash_message",
                sa.String(length=280),
                nullable=False,
                server_default=_DEFAULT_SPLASH,
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("lobby_tv_settings") as batch:
        batch.drop_column("splash_message")
        batch.drop_column("splash_enabled")
