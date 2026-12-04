"""Add safe recovery tracking for notification deliveries.

Revision ID: b9e7c4a21f63
Revises: d33e58e48a3c
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b9e7c4a21f63"
down_revision: Union[str, Sequence[str], None] = "d33e58e48a3c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "notification_deliveries",
        sa.Column("sending_started_at", sa.DateTime(timezone=True)),
    )
    op.add_column(
        "notification_deliveries",
        sa.Column("ses_message_id", sa.Text()),
    )

    op.drop_constraint(
        "chk_notification_delivery_status",
        "notification_deliveries",
        type_="check",
    )
    op.create_check_constraint(
        "chk_notification_delivery_status",
        "notification_deliveries",
        "delivery_status IN "
        "('PENDING', 'SENDING', 'SENT', 'FAILED', 'REVIEW_REQUIRED')",
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM notification_deliveries
                WHERE delivery_status = 'REVIEW_REQUIRED'
                   OR sending_started_at IS NOT NULL
                   OR ses_message_id IS NOT NULL
            ) THEN
                RAISE EXCEPTION
                    'Cannot downgrade while notification recovery data exists';
            END IF;
        END
        $$;
        """
    )

    op.drop_constraint(
        "chk_notification_delivery_status",
        "notification_deliveries",
        type_="check",
    )
    op.create_check_constraint(
        "chk_notification_delivery_status",
        "notification_deliveries",
        "delivery_status IN ('PENDING', 'SENDING', 'SENT', 'FAILED')",
    )

    op.drop_column("notification_deliveries", "ses_message_id")
    op.drop_column("notification_deliveries", "sending_started_at")
