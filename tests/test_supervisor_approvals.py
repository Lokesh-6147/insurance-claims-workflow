from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from services.claim_service import get_claim_supervisor_approvals


@patch("services.claim_service.get_db_connection")
def test_returns_supervisor_approvals_in_chronological_order(
    mock_get_connection,
):
    mock_connection = MagicMock()
    mock_cursor = MagicMock()

    mock_get_connection.return_value = mock_connection
    mock_connection.cursor.return_value.__enter__.return_value = mock_cursor

    mock_cursor.description = [
    SimpleNamespace(name="supervisor_id"),
    SimpleNamespace(name="approved_amount"),
    SimpleNamespace(name="reason"),
    SimpleNamespace(name="approved_at"),
    ]

    mock_cursor.fetchall.return_value = [
        (10, 150000, "First approval", "2026-11-24 10:00:00"),
        (20, 150000, "Second approval", "2026-11-24 11:00:00"),
    ]

    result = get_claim_supervisor_approvals(1)

    assert len(result) == 2
    assert result[0]["supervisor_id"] == 10
    assert result[1]["supervisor_id"] == 20
    assert result[0]["approved_amount"] == 150000


@patch("services.claim_service.get_db_connection")
def test_returns_empty_list_when_no_approvals_exist(
    mock_get_connection,
):
    mock_connection = MagicMock()
    mock_cursor = MagicMock()

    mock_get_connection.return_value = mock_connection
    mock_connection.cursor.return_value.__enter__.return_value = mock_cursor

    mock_cursor.description = [
    SimpleNamespace(name="supervisor_id"),
    SimpleNamespace(name="approved_amount"),
    SimpleNamespace(name="reason"),
    SimpleNamespace(name="approved_at"),
    ]

    mock_cursor.fetchall.return_value = []

    result = get_claim_supervisor_approvals(1)

    assert result == []


def test_invalid_claim_id_returns_empty_list():
    assert get_claim_supervisor_approvals(0) == []
    assert get_claim_supervisor_approvals(-1) == []
    assert get_claim_supervisor_approvals(True) == []
    assert get_claim_supervisor_approvals("1") == []