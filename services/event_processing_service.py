"""Track claim-event processing and recover events abandoned by consumers."""

from db import get_db_connection


PROCESSING_LEASE_MINUTES = 15


def start_event_processing(event_id, consumer_name):
    """Claim an event and report whether it can be processed."""
    with get_db_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO event_processing (
                event_id,
                consumer_name,
                processing_status,
                processing_attempts,
                received_at,
                processed_at,
                last_error
            )
            VALUES (%s, %s, 'PROCESSING', 1, CURRENT_TIMESTAMP, NULL, NULL)
            ON CONFLICT (event_id, consumer_name)
            DO UPDATE SET
                processing_status = 'PROCESSING',
                processing_attempts =
                    event_processing.processing_attempts + 1,
                received_at = CURRENT_TIMESTAMP,
                processed_at = NULL,
                last_error = NULL
            WHERE event_processing.processing_status = 'FAILED'
               OR (
                    event_processing.processing_status = 'PROCESSING'
                    AND event_processing.received_at <=
                        CURRENT_TIMESTAMP - (%s * INTERVAL '1 minute')
               )
            RETURNING event_id
            """,
            (event_id, consumer_name, PROCESSING_LEASE_MINUTES),
        )

        if cursor.fetchone() is not None:
            return "STARTED"

        status_cursor = connection.execute(
            """
            SELECT processing_status
            FROM event_processing
            WHERE event_id = %s
              AND consumer_name = %s
            """,
            (event_id, consumer_name),
        )
        status_row = status_cursor.fetchone()

        if status_row is None:
            raise RuntimeError(
                "Unable to determine event processing status."
            )

        if status_row[0] == "COMPLETED":
            return "COMPLETED"

        return "IN_PROGRESS"


def complete_event_processing(event_id, consumer_name):
    """Mark an event as successfully processed."""
    with get_db_connection() as connection:
        connection.execute(
            """
            UPDATE event_processing
            SET processing_status = 'COMPLETED',
                processed_at = CURRENT_TIMESTAMP,
                last_error = NULL
            WHERE event_id = %s
              AND consumer_name = %s
            """,
            (event_id, consumer_name),
        )


def fail_event_processing(event_id, consumer_name, error):
    """Record an event-processing failure."""
    with get_db_connection() as connection:
        connection.execute(
            """
            UPDATE event_processing
            SET processing_status = 'FAILED',
                processed_at = NULL,
                last_error = %s
            WHERE event_id = %s
              AND consumer_name = %s
            """,
            (str(error)[:4000], event_id, consumer_name),
        )
