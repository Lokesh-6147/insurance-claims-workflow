"""Read-only management reporting queries."""

from datetime import date, timedelta

from db import get_db_connection


def _complete_counts(rows, field, known_values):
    """Include known categories even when their count is zero."""
    counts = {row[0]: row[1] for row in rows}
    values = set(known_values) | set(counts)

    return [
        {field: value, "count": counts.get(value, 0)}
        for value in sorted(values)
    ]


def get_management_report(start_date=None, end_date=None):
    """Return aggregate reports, optionally filtered by record date."""

    parsed_start = date.fromisoformat(start_date) if start_date else None
    parsed_end = date.fromisoformat(end_date) if end_date else None

    if parsed_start and parsed_end and parsed_start > parsed_end:
        raise ValueError("Start date cannot be after end date.")

    start_bound = parsed_start
    end_bound = parsed_end + timedelta(days=1) if parsed_end else None

    with get_db_connection() as connection:

        date_params = (start_bound, start_bound, end_bound, end_bound)

        claims = connection.execute(
            """
            SELECT status, COUNT(*)
            FROM claims
            WHERE (%s::date IS NULL OR created_at >= %s)
              AND (%s::date IS NULL OR created_at < %s)
            GROUP BY status
            ORDER BY status
            """,
            date_params,
        ).fetchall()

        sla = connection.execute(
            """
            SELECT sla_status, COUNT(*)
            FROM claim_sla_tracking
            WHERE (%s::date IS NULL OR started_at >= %s)
              AND (%s::date IS NULL OR started_at < %s)
            GROUP BY sla_status
            ORDER BY sla_status
            """,
            date_params,
        ).fetchall()

        fraud_status = connection.execute(
            """
            SELECT review_status, COUNT(*)
            FROM fraud_flags
            WHERE (%s::date IS NULL OR created_at >= %s)
              AND (%s::date IS NULL OR created_at < %s)
            GROUP BY review_status
            ORDER BY review_status
            """,
            date_params,
        ).fetchall()

        fraud_types = connection.execute(
            """
            SELECT flag_type, COUNT(*)
            FROM fraud_flags
            WHERE (%s::date IS NULL OR created_at >= %s)
              AND (%s::date IS NULL OR created_at < %s)
            GROUP BY flag_type
            ORDER BY flag_type
            """,
            date_params,
        ).fetchall()

        settlements = connection.execute(
            """
            SELECT
                payment_status,
                COUNT(*),
                COALESCE(SUM(approved_amount), 0)
            FROM settlements
            WHERE (%s::date IS NULL OR created_at >= %s)
              AND (%s::date IS NULL OR created_at < %s)
            GROUP BY payment_status
            ORDER BY payment_status
            """,
            date_params,
        ).fetchall()

        decisions = connection.execute(
            """
            SELECT decision, COUNT(*)
            FROM claim_decisions
            WHERE (%s::date IS NULL OR decided_at >= %s)
              AND (%s::date IS NULL OR decided_at < %s)
            GROUP BY decision
            ORDER BY decision
            """,
            date_params,
        ).fetchall()

    settlement_counts = {row[0]: row[1] for row in settlements}
    settlement_amounts = {row[0]: row[2] for row in settlements}
    settlement_statuses = {"PENDING", "PAID"} | set(settlement_counts)

    claims_awaiting_review = {
        "SUBMITTED",
        "UNDER_REVIEW",
        "ASSESSMENT_PENDING",
        "APPROVAL_PENDING",
    }

    summary = {
        "total_claims": sum(row[1] for row in claims),
        "claims_awaiting_review": sum(
            count for status, count in claims
            if status in claims_awaiting_review
        ),
        "open_fraud_flags": sum(
            count for status, count in fraud_status
            if status in {"OPEN", "UNDER_REVIEW"}
        ),
        "sla_breaches": sum(
            count for status, count in sla
            if status == "BREACHED"
        ),
        "total_settlements": sum(row[1] for row in settlements),
        "total_settlement_amount": sum(row[2] for row in settlements),
    }

    return {
        "summary": summary,
        "claims_by_status": _complete_counts(
            claims,
            "status",
            {
                "SUBMITTED",
                "UNDER_REVIEW",
                "ASSESSMENT_PENDING",
                "APPROVAL_PENDING",
                "APPROVED",
                "SETTLEMENT_PENDING",
                "REJECTED",
                "SETTLED",
                "CLOSED",
            },
        ),
        "sla_by_status": _complete_counts(
            sla,
            "status",
            {"IN_PROGRESS", "COMPLETED_ON_TIME", "BREACHED"},
        ),
        "fraud_by_status": _complete_counts(
            fraud_status,
            "status",
            {"OPEN", "UNDER_REVIEW", "RESOLVED"},
        ),
        "fraud_by_type": _complete_counts(
            fraud_types,
            "type",
            {"EARLY_LOSS", "HIGH_CLAIM_FREQUENCY"},
        ),
        "settlements_by_status": [
            {
                "status": status,
                "count": settlement_counts.get(status, 0),
                "amount": settlement_amounts.get(status, 0),
            }
            for status in sorted(settlement_statuses)
        ],
        "decisions_by_type": _complete_counts(
            decisions,
            "decision",
            {"APPROVED", "REJECTED", "MORE_INFORMATION_REQUIRED"},
        ),
    }
