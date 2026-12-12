
"""Handle customer notifications for claim lifecycle events."""

from services.notification_service import (
    claim_notification_delivery,
    get_claim_notification_recipient,
    update_notification_delivery,
)
from services.ses_email_service import send_email


def _build_notification(event_type, claim_number):
    """Build a customer-safe email for a supported claim event."""

    templates = {
        "CLAIM_SUBMITTED": (
            f"Claim {claim_number} submitted successfully",
            (
                f"We have received your insurance claim {claim_number}.\n\n"
                "Our team will review your submission and update you as it "
                "progresses. You can contact your insurer if you need assistance."
            ),
        ),
        "CLAIM_APPROVED": (
            f"Update: Claim {claim_number} approved",
            (
                f"Your insurance claim {claim_number} has been approved.\n\n"
                "Please contact your insurer or check your claims dashboard "
                "for the next steps regarding settlement."
            ),
        ),
        "CLAIM_REJECTED": (
            f"Update: Claim {claim_number} decision recorded",
            (
                f"A decision has been recorded for your insurance claim "
                f"{claim_number}.\n\n"
                "Please check your claims dashboard for the decision details "
                "and any available information about the next steps."
            ),
        ),
        "PAYMENT_RELEASED": (
            f"Payment completed for claim {claim_number}",
            (
                f"The payment for your insurance claim {claim_number} "
                "has been successfully recorded.\n\n"
                "Please check your claims dashboard for the payment details."
            ),
        ),
    }

    return templates.get(event_type)


def handle_claim_notification(event):
    """Send a supported claim notification with retry-safe delivery tracking."""

    if not isinstance(event, dict):
        raise ValueError("A valid event is required.")

    event_type = event.get("event_type")
    template = _build_notification(event_type, "")

    if template is None:
        return False

    claim = event.get("claim")

    if not isinstance(claim, dict):
        raise ValueError(
            "Claim details are required for notification handling."
        )

    claim_id = claim.get("claim_id")

    recipient = get_claim_notification_recipient(claim_id)

    if recipient is None:
        raise ValueError(
            f"Could not find claim recipient for claim ID {claim_id!r}."
        )

    subject, body = _build_notification(
        event_type,
        recipient["claim_number"],
    )

    notification_id = claim_notification_delivery(
        event_id=event["event_id"],
        recipient_email=recipient["email"],
        notification_type=event_type,
    )

    # Do not send an email for an already tracked successful delivery.
    if notification_id is None:
        return True

    body = (
        f"Hello,\n\n"
        f"{body}\n\n"
        "Regards,\nInsurance Claims Team"
    )

    try:
        ses_message_id = send_email(recipient["email"], subject, body)
    except Exception as exc:
        update_notification_delivery(notification_id, "FAILED", exc)
        raise

    update_notification_delivery(
        notification_id,
        "SENT",
        ses_message_id=ses_message_id,
    )
    return True
