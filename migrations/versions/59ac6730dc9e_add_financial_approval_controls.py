"""add financial approval controls

Revision ID: 59ac6730dc9e
Revises: 596f37b7ecaa
Create Date: 2026-11-24 15:05:24.467447

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "59ac6730dc9e"
down_revision: Union[str, Sequence[str], None] = "596f37b7ecaa"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Store the final amount authorized by the approval decision.
    # Nullable so existing historical decisions remain valid.
    op.add_column(
        "claim_decisions",
        sa.Column("approved_amount", sa.Numeric(12, 2), nullable=True),
    )

    op.create_check_constraint(
        "ck_claim_decisions_approved_amount_positive",
        "claim_decisions",
        "approved_amount IS NULL OR approved_amount > 0",
    )

    # Record each supervisor's approval separately.
    # A supervisor cannot approve the same claim twice.
    op.create_table(
        "claim_supervisor_approvals",
        sa.Column(
            "approval_id",
            sa.BigInteger(),
            sa.Identity(always=True),
            primary_key=True,
        ),
        sa.Column("claim_id", sa.BigInteger(), nullable=False),
        sa.Column("supervisor_id", sa.BigInteger(), nullable=False),
        sa.Column("approved_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "approved_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["claim_id"],
            ["claims.claim_id"],
            name="fk_supervisor_approvals_claim",
        ),
        sa.ForeignKeyConstraint(
            ["supervisor_id"],
            ["users.user_id"],
            name="fk_supervisor_approvals_user",
        ),
        sa.UniqueConstraint(
            "claim_id",
            "supervisor_id",
            name="uq_claim_supervisor_approval",
        ),
        sa.CheckConstraint(
            "approved_amount > 0",
            name="ck_supervisor_approval_amount_positive",
        ),
    )

    op.create_index(
        "idx_claim_supervisor_approvals_claim",
        "claim_supervisor_approvals",
        ["claim_id"],
    )

    # Add the required roles without duplicating existing roles.
    op.execute(
        """
        INSERT INTO roles (role_name, description)
        SELECT 'Claims Adjuster',
               'Reviews and approves claims within adjuster authority.'
        WHERE NOT EXISTS (
            SELECT 1 FROM roles
            WHERE role_name = 'Claims Adjuster'
        )
        """
    )

    op.execute(
        """
        INSERT INTO roles (role_name, description)
        SELECT 'Claims Supervisor',
               'Reviews claims and provides supervisor approval.'
        WHERE NOT EXISTS (
            SELECT 1 FROM roles
            WHERE role_name = 'Claims Supervisor'
        )
        """
    )


def downgrade() -> None:
    op.drop_index(
        "idx_claim_supervisor_approvals_claim",
        table_name="claim_supervisor_approvals",
    )
    op.drop_table("claim_supervisor_approvals")

    op.drop_constraint(
        "ck_claim_decisions_approved_amount_positive",
        "claim_decisions",
        type_="check",
    )
    op.drop_column("claim_decisions", "approved_amount")

    # Remove these roles only when they have no assigned users.
    # This avoids cascading deletion of user-role assignments.
    op.execute(
        """
        DELETE FROM roles
        WHERE role_name IN ('Claims Adjuster', 'Claims Supervisor')
          AND NOT EXISTS (
              SELECT 1
              FROM user_roles
              WHERE user_roles.role_id = roles.role_id
          )
        """
    )
