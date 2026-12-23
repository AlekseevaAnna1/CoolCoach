"""add nullable rep quality counts to workout sessions

Revision ID: b7c2d91e4a08
Revises: a1d4e8c0b2f3
Create Date: 2026-12-23 21:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7c2d91e4a08"
down_revision: Union[str, Sequence[str], None] = "a1d4e8c0b2f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Старые тренировки остаются с NULL: число неправильных повторений
    # нельзя восстановить из суммы ошибок техники.
    op.add_column(
        "workout_sessions",
        sa.Column(
            "correct_reps",
            sa.Integer(),
            nullable=True,
            comment="Correct repetitions, or good hold seconds for timed exercises.",
        ),
    )
    op.add_column(
        "workout_sessions",
        sa.Column(
            "incorrect_reps",
            sa.Integer(),
            nullable=True,
            comment="Incorrect repetitions, or bad hold seconds for timed exercises.",
        ),
    )
    op.add_column(
        "workout_sessions",
        sa.Column(
            "unassessed_reps",
            sa.Integer(),
            nullable=True,
            comment="Unassessed repetitions, or unassessed hold seconds for timed exercises.",
        ),
    )


def downgrade() -> None:
    op.drop_column("workout_sessions", "unassessed_reps")
    op.drop_column("workout_sessions", "incorrect_reps")
    op.drop_column("workout_sessions", "correct_reps")
