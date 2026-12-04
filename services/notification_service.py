"""Database-backed notification delivery tracking."""

from db import get_db_connection


def get_claim_notification_recipient(claim_id):
    """Return the claim owner's email and claim number, or None."""
    if (
        not isinstance(claim_id, int)
        or isinstance(claim_id, bool)
        or claim_id <= 0
    ):
        return None

    with get_db_connection() as connection:
        row = connection.execute(
            """
            SELECT cu.email, c.claim_number
            FROM claims AS c
            JOIN policies AS p
                ON p.policy_id = c.policy_id
            JOIN customers AS cu
                ON cu.customer_id = p.customer_id
            WHERE c.claim_id = %s
            """,
            (claim_id,),
        ).fetchone()

    if row is None:
        return None

    return {"email": row[0], "claim_number": row[1]}


def create_notification_delivery(event_id, recipient_email, notification_type):
    """Create a pending delivery record once per event, recipient, and type."""
    if (
        not isinstance(event_id, int)
        or isinstance(event_id, bool)
        or event_id <= 0
    ):
        raise ValueError("Event ID must be a positive integer.")

    recipient_email = recipient_email.strip().lower()
    notification_type = notification_type.strip()

    if not recipient_email or len(recipient_email) > 254:
        raise ValueError("A valid recipient email is required.")

    if not notification_type or len(notification_type) > 100:
        raise ValueError("A notification type of 1–100 characters is required.")

    with get_db_connection() as connection:
        row = connection.execute(
            """
            INSERT INTO notification_deliveries
                (event_id, recipient_email, notification_type)
            VALUES (%s, %s, %s)
            ON CONFLICT
                (event_id, recipient_email, notification_type)
            DO NOTHING
            RETURNING notification_id
            """,
            (event_id, recipient_email, notification_type),
        ).fetchone()

    return row[0] if row else None


def update_notification_delivery(
    notification_id, status, error=None, ses_message_id=None
):
    """Update delivery status, attempt count, error details, and sent time."""
    if (
        not isinstance(notification_id, int)
        or isinstance(notification_id, bool)
        or notification_id <= 0
    ):
        raise ValueError("Notification ID must be a positive integer.")

    if status not in {"SENDING", "SENT", "FAILED"}:
        raise ValueError("Unsupported notification delivery status.")

    if error is not None:
        error = str(error)[:4000]

    if ses_message_id is not None:
        ses_message_id = str(ses_message_id)[:1000]
        if status != "SENT":
            raise ValueError("SES MessageId can only be stored for SENT deliveries.")

    with get_db_connection() as connection:
        row = connection.execute(
            """
            UPDATE notification_deliveries
            SET delivery_status = %s,
                attempt_count = attempt_count
                    + CASE WHEN %s = 'SENDING' THEN 1 ELSE 0 END,
                last_error = CASE
                    WHEN %s = 'SENT' THEN NULL
                    WHEN %s = 'FAILED' THEN %s
                    ELSE last_error
                END,
                sending_started_at = CASE
                    WHEN %s = 'SENDING' THEN CURRENT_TIMESTAMP
                    WHEN %s IN ('SENT', 'FAILED') THEN NULL
                    ELSE sending_started_at
                END,
                ses_message_id = CASE
                    WHEN %s = 'SENT' THEN %s
                    ELSE ses_message_id
                END,
                sent_at = CASE
                    WHEN %s = 'SENT' THEN CURRENT_TIMESTAMP
                    ELSE sent_at
                END
            WHERE notification_id = %s
              AND (
                  delivery_status = 'SENDING'
                  OR (
                      delivery_status = 'REVIEW_REQUIRED'
                      AND %s = 'SENT'
                      AND %s IS NOT NULL
                  )
              )
            RETURNING notification_id
            """,
            (
                status,
                status,
                status,
                status,
                error,
                status,
                status,
                status,
                ses_message_id,
                status,
                notification_id,
                status,
                ses_message_id,
            ),
        ).fetchone()

    return row[0] if row else None


def claim_notification_delivery(event_id, recipient_email, notification_type):
    """Claim a new delivery or reclaim a failed delivery for retry."""
    if (
        not isinstance(event_id, int)
        or isinstance(event_id, bool)
        or event_id <= 0
    ):
        raise ValueError("Event ID must be a positive integer.")

    recipient_email = recipient_email.strip().lower()
    notification_type = notification_type.strip()

    if not recipient_email or len(recipient_email) > 254:
        raise ValueError("A valid recipient email is required.")

    if not notification_type or len(notification_type) > 100:
        raise ValueError("A notification type of 1–100 characters is required.")

    with get_db_connection() as connection:
        row = connection.execute(
            """
            INSERT INTO notification_deliveries
                (
                    event_id,
                    recipient_email,
                    notification_type,
                    delivery_status,
                    attempt_count,
                    sending_started_at
                )
            VALUES (%s, %s, %s, 'SENDING', 1, CURRENT_TIMESTAMP)
            ON CONFLICT
                (event_id, recipient_email, notification_type)
            DO UPDATE SET
                delivery_status = 'SENDING',
                attempt_count = notification_deliveries.attempt_count + 1,
                sending_started_at = CURRENT_TIMESTAMP,
                last_error = NULL,
                ses_message_id = NULL
            WHERE notification_deliveries.delivery_status = 'FAILED'
            RETURNING notification_id
            """,
            (event_id, recipient_email, notification_type),
        ).fetchone()

    return row[0] if row else None


def mark_stale_notification_deliveries_for_review(timeout_minutes):
    """Move stale SENDING deliveries to manual review without resending."""
    if (
        not isinstance(timeout_minutes, int)
        or isinstance(timeout_minutes, bool)
        or timeout_minutes <= 0
    ):
        raise ValueError("Notification timeout must be a positive integer.")

    with get_db_connection() as connection:
        rows = connection.execute(
            """
            UPDATE notification_deliveries
            SET delivery_status = 'REVIEW_REQUIRED',
                last_error = COALESCE(
                    last_error,
                    'Delivery outcome is unknown; manual review required.'
                )
            WHERE delivery_status = 'SENDING'
              AND sending_started_at IS NOT NULL
              AND sending_started_at < (
                  CURRENT_TIMESTAMP - (%s * INTERVAL '1 minute')
              )
            RETURNING notification_id
            """,
            (timeout_minutes,),
        ).fetchall()

    return len(rows)
