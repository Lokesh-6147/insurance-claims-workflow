"""Publish pending outbox events and recover stale notification deliveries."""

import os
import time

from services.notification_service import (
    mark_stale_notification_deliveries_for_review,
)
from services.outbox_service import publish_pending_events


POLL_INTERVAL_SECONDS = 5
NOTIFICATION_RECOVERY_INTERVAL_SECONDS = 60


def positive_int_env(name, default):
    """Read a positive integer environment setting."""
    raw_value = os.getenv(name, str(default))

    try:
        value = int(raw_value)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"{name} must be a positive integer."
        ) from exc

    if value <= 0:
        raise ValueError(f"{name} must be a positive integer.")

    return value


NOTIFICATION_SENDING_TIMEOUT_MINUTES = positive_int_env(
    "NOTIFICATION_SENDING_TIMEOUT_MINUTES", 20
)


def recover_stale_notification_deliveries():
    """Move stale notification attempts to manual review without resending."""
    try:
        count = mark_stale_notification_deliveries_for_review(
            NOTIFICATION_SENDING_TIMEOUT_MINUTES
        )
        if count:
            print(
                f"Moved {count} stale notification delivery/deliveries "
                "to REVIEW_REQUIRED."
            )
        return count
    except Exception as exc:
        print(f"Notification recovery error: {exc}")
        return 0


def main():
    print("Outbox publisher started.")
    last_recovery = time.monotonic()

    while True:
        try:
            published_count = publish_pending_events()

            if published_count:
                print(f"Published {published_count} pending event(s).")

        except Exception as exc:
            print(f"Outbox publisher error: {exc}")

        now = time.monotonic()
        if now - last_recovery >= NOTIFICATION_RECOVERY_INTERVAL_SECONDS:
            recover_stale_notification_deliveries()
            last_recovery = now

        time.sleep(POLL_INTERVAL_SECONDS)


if __name__ == "__main__":
    main()
