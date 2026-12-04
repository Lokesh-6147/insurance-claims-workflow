from unittest.mock import patch

import outbox_publisher


def test_notification_timeout_defaults_to_20_minutes():
    assert outbox_publisher.NOTIFICATION_SENDING_TIMEOUT_MINUTES == 20


@patch("outbox_publisher.mark_stale_notification_deliveries_for_review")
def test_recovery_marks_stale_deliveries_for_review(mock_recovery):
    mock_recovery.return_value = 3

    result = outbox_publisher.recover_stale_notification_deliveries()

    assert result == 3
    mock_recovery.assert_called_once_with(20)


@patch("outbox_publisher.mark_stale_notification_deliveries_for_review")
def test_recovery_handles_errors_without_crashing(mock_recovery, capsys):
    mock_recovery.side_effect = RuntimeError("Database unavailable")

    result = outbox_publisher.recover_stale_notification_deliveries()

    assert result == 0
    assert "Notification recovery error: Database unavailable" in (
        capsys.readouterr().out
    )



def test_recovery_interval_is_60_seconds():
    assert outbox_publisher.NOTIFICATION_RECOVERY_INTERVAL_SECONDS == 60


def test_positive_int_env_accepts_valid_value(monkeypatch):
    monkeypatch.setenv("TEST_NOTIFICATION_TIMEOUT", "25")

    assert outbox_publisher.positive_int_env(
        "TEST_NOTIFICATION_TIMEOUT", 20
    ) == 25


def test_positive_int_env_rejects_invalid_values(monkeypatch):
    for value in ("invalid", "0", "-5"):
        monkeypatch.setenv("TEST_NOTIFICATION_TIMEOUT", value)

        try:
            outbox_publisher.positive_int_env(
                "TEST_NOTIFICATION_TIMEOUT", 20
            )
        except ValueError:
            pass
        else:
            raise AssertionError(
                f"Expected ValueError for value={value!r}"
            )
