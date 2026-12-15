"""renumber the exercise catalog to the 13 AI exercises

Revision ID: a1d4e8c0b2f3
Revises: c3a91e0b5f17
Create Date: 2026-12-15 20:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1d4e8c0b2f3"
down_revision: Union[str, Sequence[str], None] = "c3a91e0b5f17"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

REMOVED = [
    {
        "exercise_id": 12,
        "name": "Альпинист",
        "description": "1. Примите упор лёжа, тело — прямая линия. 2. Поочерёдно подтягивайте колено к противоположному локтю, стопу не ставьте на пол. 3. Таз держите на одной высоте и не раскачивайте корпус.",
        "target_muscle_group": "core",
    },
    {
        "exercise_id": 15,
        "name": "Велосипед",
        "description": "1. Лягте на спину, поясницу прижмите, руки легко держите у головы. 2. Поднимите лопатки и поочерёдно тяните колено к противоположному локтю, другую ногу выпрямляйте над полом. 3. Двигайтесь медленно и не тяните себя за шею.",
        "target_muscle_group": "core",
    },
]


def upgrade() -> None:
    # 12 и 15 удаляются вместе с тренировками этих упражнений.
    # Затем 13 и 14 сдвигаются на свободные номера; ON UPDATE CASCADE
    # переписывает exercise_id в сохранённых тренировках.
    op.execute(sa.text("DELETE FROM exercises WHERE exercise_id IN (12, 15)"))
    op.execute(sa.text("UPDATE exercises SET exercise_id = 12 WHERE exercise_id = 13"))
    op.execute(sa.text("UPDATE exercises SET exercise_id = 13 WHERE exercise_id = 14"))
    op.execute(sa.text("UPDATE exercises SET name = '«Супермен»' WHERE exercise_id = 12"))


def downgrade() -> None:
    op.execute(sa.text("UPDATE exercises SET name = 'Супермен' WHERE exercise_id = 12"))
    op.execute(sa.text("UPDATE exercises SET exercise_id = 14 WHERE exercise_id = 13"))
    op.execute(sa.text("UPDATE exercises SET exercise_id = 13 WHERE exercise_id = 12"))
    exercises = sa.table(
        "exercises",
        sa.column("exercise_id", sa.Integer),
        sa.column("name", sa.String),
        sa.column("description", sa.String),
        sa.column("target_muscle_group", sa.String),
    )
    op.bulk_insert(exercises, REMOVED)
