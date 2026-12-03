"""Backfill missing supervisor review evaluations.

Revision ID: d33e58e48a3c
Revises: 5fc842b96039
"""

from typing import Sequence, Union

from alembic import op


revision: str = "d33e58e48a3c"
down_revision: Union[str, Sequence[str], None] = "5fc842b96039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Backfill missing supervisor-review evaluations for existing claims."""

    op.execute(
        """
        DO $$
        BEGIN
            IF (
                SELECT COUNT(*)
                FROM rules
                WHERE rule_code = 'SUPERVISOR_REVIEW_LIMIT'
                  AND is_active = TRUE
            ) <> 1 THEN
                RAISE EXCEPTION
                    'Exactly one active SUPERVISOR_REVIEW_LIMIT rule is required';
            END IF;
        END
        $$;
        """
    )

    op.execute(
        """
        INSERT INTO rule_evaluations (
            claim_id,
            rule_id,
            triggered,
            evaluation_result,
            evaluated_value
        )
        SELECT
            c.claim_id,
            r.rule_id,
            c.claimed_amount > r.numeric_value,
            CASE
                WHEN c.claimed_amount > r.numeric_value
                    THEN 'Rule triggered'
                ELSE 'Rule not triggered'
            END,
            r.numeric_value
        FROM claims AS c
        CROSS JOIN rules AS r
        WHERE r.rule_code = 'SUPERVISOR_REVIEW_LIMIT'
          AND c.status IN (
              'SUBMITTED',
              'DOCUMENTS_PENDING',
              'UNDER_REVIEW',
              'ASSESSMENT_PENDING',
              'APPROVAL_PENDING'
          )
          AND r.is_active = TRUE
          AND NOT EXISTS (
              SELECT 1
              FROM rule_evaluations AS re
              WHERE re.claim_id = c.claim_id
                AND re.rule_id = r.rule_id
          );
        """
    )


def downgrade() -> None:
    """Retain backfilled audit evaluations when reverting this migration."""
    pass
