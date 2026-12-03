"""merge financial approval and notification migrations

Revision ID: 5fc842b96039
Revises: 59ac6730dc9e, 8a2c6d1f4b90
"""

from typing import Sequence, Union

revision: str = "5fc842b96039"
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
