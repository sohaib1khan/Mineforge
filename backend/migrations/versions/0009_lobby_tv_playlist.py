"""Lobby TV playlist items.

Revision ID: 0009_lobby_tv_playlist
Revises: 0008_lobby_tv
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_lobby_tv_playlist"
down_revision: str | None = "0008_lobby_tv"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "lobby_tv_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("label", sa.String(length=128), nullable=False),
        sa.Column("youtube_url", sa.String(length=512), nullable=False),
        sa.Column("media_filename", sa.String(length=255), nullable=True),
        sa.Column("media_content_type", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_lobby_tv_items_position", "lobby_tv_items", ["position"])


def downgrade() -> None:
    op.drop_index("ix_lobby_tv_items_position", table_name="lobby_tv_items")
    op.drop_table("lobby_tv_items")
