from unittest.mock import MagicMock, patch

from services.reporting_service import get_management_report


@patch("services.reporting_service.get_db_connection")
def test_get_management_report_returns_all_aggregate_sections(mock_connection):
    db = MagicMock()
    mock_connection.return_value = db

    db.__enter__.return_value.execute.side_effect = [
        MagicMock(fetchall=MagicMock(return_value=[
            ("CLOSED", 3),
            ("SETTLED", 1),
            ("SUBMITTED", 1),
        ])),
        MagicMock(fetchall=MagicMock(return_value=[
            ("BREACHED", 4),
            ("COMPLETED_ON_TIME", 4),
        ])),
        MagicMock(fetchall=MagicMock(return_value=[
            ("OPEN", 1),
            ("RESOLVED", 3),
        ])),
        MagicMock(fetchall=MagicMock(return_value=[
            ("EARLY_LOSS", 2),
            ("HIGH_CLAIM_FREQUENCY", 2),
        ])),
        MagicMock(fetchall=MagicMock(return_value=[
            ("PAID", 4, 250000),
        ])),
        MagicMock(fetchall=MagicMock(return_value=[
            ("APPROVED", 4),
            ("MORE_INFORMATION_REQUIRED", 1),
        ])),
    ]

    result = get_management_report()

    assert result == {
        "summary": {
            "total_claims": 5,
            "claims_awaiting_review": 1,
            "open_fraud_flags": 1,
            "sla_breaches": 4,
            "total_settlements": 4,
            "total_settlement_amount": 250000,
        },
        "claims_by_status": [
            {"status": "APPROVAL_PENDING", "count": 0},
            {"status": "APPROVED", "count": 0},
            {"status": "ASSESSMENT_PENDING", "count": 0},
            {"status": "CLOSED", "count": 3},
            {"status": "REJECTED", "count": 0},
            {"status": "SETTLED", "count": 1},
            {"status": "SETTLEMENT_PENDING", "count": 0},
            {"status": "SUBMITTED", "count": 1},
            {"status": "UNDER_REVIEW", "count": 0},
        ],
        "sla_by_status": [
            {"status": "BREACHED", "count": 4},
            {"status": "COMPLETED_ON_TIME", "count": 4},
            {"status": "IN_PROGRESS", "count": 0},
        ],
        "fraud_by_status": [
            {"status": "OPEN", "count": 1},
            {"status": "RESOLVED", "count": 3},
            {"status": "UNDER_REVIEW", "count": 0},
        ],
        "fraud_by_type": [
            {"type": "EARLY_LOSS", "count": 2},
            {"type": "HIGH_CLAIM_FREQUENCY", "count": 2},
        ],
        "settlements_by_status": [
            {"status": "PAID", "count": 4, "amount": 250000},
            {"status": "PENDING", "count": 0, "amount": 0},
        ],
        "decisions_by_type": [
            {"decision": "APPROVED", "count": 4},
            {"decision": "MORE_INFORMATION_REQUIRED", "count": 1},
            {"decision": "REJECTED", "count": 0},
        ],
    }

    assert db.__enter__.return_value.execute.call_count == 6


@patch("services.reporting_service.get_db_connection")
def test_get_management_report_passes_date_bounds_to_all_queries(
    mock_connection,
):
    from datetime import date

    db = MagicMock()
    mock_connection.return_value = db

    db.__enter__.return_value.execute.side_effect = [
        MagicMock(fetchall=MagicMock(return_value=[]))
        for _ in range(6)
    ]

    get_management_report(
        start_date="2026-11-01",
        end_date="2026-11-30",
    )

    expected_params = (
        date(2026, 11, 1),
        date(2026, 11, 1),
        date(2026, 12, 1),
        date(2026, 12, 1),
    )

    execute_calls = db.__enter__.return_value.execute.call_args_list

    assert len(execute_calls) == 6
    assert all(call.args[1] == expected_params for call in execute_calls)


@patch("services.reporting_service.get_db_connection")
def test_get_management_report_rejects_reversed_date_range(
    mock_connection,
):
    import pytest

    with pytest.raises(
        ValueError,
        match="Start date cannot be after end date",
    ):
        get_management_report(
            start_date="2026-11-30",
            end_date="2026-11-01",
        )

    mock_connection.assert_not_called()
