from unittest.mock import patch

from app import app as flask_app


flask_app.config["TESTING"] = True
flask_app.config["SECRET_KEY"] = "test-only-secret"


def test_management_reports_requires_login():
    with flask_app.test_client() as client:
        response = client.get("/staff/reports")

    assert response.status_code == 302


def test_management_reports_denies_unauthorized_staff():
    with flask_app.test_client() as client:
        with client.session_transaction() as session:
            session["staff_user_id"] = 1

        with patch(
            "app.get_current_staff_roles",
            return_value=["Policyholder"],
        ):
            response = client.get("/staff/reports")

    assert response.status_code == 403


@patch(
    "app.get_management_report",
    return_value={
        "summary": {
            "total_claims": 2,
            "claims_awaiting_review": 2,
            "open_fraud_flags": 1,
            "sla_breaches": 1,
            "total_settlements": 1,
            "total_settlement_amount": 5000,
        },
        "claims_by_status": [{"status": "SUBMITTED", "count": 2}],
        "sla_by_status": [{"status": "BREACHED", "count": 1}],
        "fraud_by_status": [{"status": "OPEN", "count": 1}],
        "fraud_by_type": [{"type": "EARLY_LOSS", "count": 1}],
        "settlements_by_status": [
            {"status": "PAID", "count": 1, "amount": 5000}
        ],
        "decisions_by_type": [{"decision": "APPROVED", "count": 1}],
    },
)
def test_finance_staff_can_view_management_reports(mock_report):
    with flask_app.test_client() as client:
        with client.session_transaction() as session:
            session["staff_user_id"] = 4
            session["staff_name"] = "Test Finance"
            session["staff_roles"] = ["Finance"]

        with patch(
            "app.get_current_staff_roles",
            return_value=["Finance"],
        ):
            response = client.get("/staff/reports")

    assert response.status_code == 200
    assert b"Management Reports" in response.data
    assert b"SUBMITTED" in response.data
    assert b"BREACHED" in response.data
    assert b"Total Claims" in response.data
    assert b"Claims Awaiting Action" in response.data
    assert b"Open Fraud Flags" in response.data
    assert b"Settlement Amount" in response.data
    assert b"$5,000.00" in response.data
    mock_report.assert_called_once()


@patch(
    "app.get_management_report",
    side_effect=RuntimeError("Sensitive database connection details"),
)
def test_management_reports_handles_reporting_failure(mock_report):
    with flask_app.test_client() as client:
        with client.session_transaction() as session:
            session["staff_user_id"] = 4
            session["staff_roles"] = ["Finance"]

        with patch(
            "app.get_current_staff_roles",
            return_value=["Finance"],
        ):
            response = client.get("/staff/reports")

    assert response.status_code == 500
    assert b"Management reports could not be loaded" in response.data
    assert b"Sensitive database connection details" not in response.data
    mock_report.assert_called_once()


@patch(
    "app.get_management_report",
    return_value={
        "summary": {
            "total_claims": 0,
            "claims_awaiting_review": 0,
            "open_fraud_flags": 0,
            "sla_breaches": 0,
            "total_settlements": 0,
            "total_settlement_amount": 0,
        },
        "claims_by_status": [],
        "sla_by_status": [],
        "fraud_by_status": [],
        "fraud_by_type": [],
        "settlements_by_status": [],
        "decisions_by_type": [],
    },
)
def test_management_reports_applies_date_filters(mock_report):
    with flask_app.test_client() as client:
        with client.session_transaction() as session:
            session["staff_user_id"] = 4
            session["staff_roles"] = ["Finance"]

        with patch(
            "app.get_current_staff_roles",
            return_value=["Finance"],
        ):
            response = client.get(
                "/staff/reports?start_date=2026-11-01&end_date=2026-11-30"
            )

    assert response.status_code == 200
    assert b'value="2026-11-01"' in response.data
    assert b'value="2026-11-30"' in response.data
    mock_report.assert_called_once_with(
        start_date="2026-11-01",
        end_date="2026-11-30",
    )


@patch("app.get_management_report")
def test_management_reports_rejects_invalid_date(mock_report):
    with flask_app.test_client() as client:
        with client.session_transaction() as session:
            session["staff_user_id"] = 4
            session["staff_roles"] = ["Finance"]

        with patch(
            "app.get_current_staff_roles",
            return_value=["Finance"],
        ):
            response = client.get(
                "/staff/reports?start_date=invalid-date"
            )

    assert response.status_code == 400
    assert b"Invalid date" in response.data
    mock_report.assert_not_called()


@patch("app.get_management_report")
def test_management_reports_rejects_reversed_date_range(mock_report):
    with flask_app.test_client() as client:
        with client.session_transaction() as session:
            session["staff_user_id"] = 4
            session["staff_roles"] = ["Finance"]

        with patch(
            "app.get_current_staff_roles",
            return_value=["Finance"],
        ):
            response = client.get(
                "/staff/reports?start_date=2026-11-30&end_date=2026-11-01"
            )

    assert response.status_code == 400
    assert b"Start date cannot be after end date" in response.data
    mock_report.assert_not_called()
