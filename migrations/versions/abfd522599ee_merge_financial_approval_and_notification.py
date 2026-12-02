"""merge financial approval and notification migrations

Revision ID: abfd522599ee
Revises: 59ac6730dc9e, 8a2c6d1f4b90
"""

from typing import Sequence, Union

revision: str = "abfd522599ee"
down_revision: Union[str, Sequence[str], None] = (
    "59ac6730dc9e",
    "8a2c6d1f4b90",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
