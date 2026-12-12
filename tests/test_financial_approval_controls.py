from unittest.mock import MagicMock, patch
from decimal import Decimal

import pytest

from services.claim_service import record_claim_decision


def setup_claim_database(
    mock_get_connection,
    roles,
    existing_approvals=None,
    supervisor_rule_triggered=False,
    supervisor_rule_missing=False,
    claimed_amount="200000",
    repair_cost="200000",
):
    mock_conn = MagicMock()
    mock_cursor = MagicMock()

    mock_get_connection.return_value.__enter__.return_value = mock_conn
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

    def execute_side_effect(sql, params=None):
        if "SELECT status, claimed_amount" in sql:
            mock_cursor.fetchone.return_value = (
                "APPROVAL_PENDING",
                Decimal(str(claimed_amount)),
            )

        elif "SELECT estimated_repair_cost" in sql:
            mock_cursor.fetchone.return_value = (
                Decimal(str(repair_cost)),
            )

        elif "SELECT supervisor_id, approved_amount" in sql:
            mock_cursor.fetchall.return_value = (
                existing_approvals or []
            )

        elif "SELECT r.role_name" in sql:
            mock_cursor.fetchall.return_value = [
                (role,) for role in roles
            ]
        elif "FROM rule_evaluations" in sql:
            if supervisor_rule_missing:
                mock_cursor.fetchone.return_value = None
            else:
                mock_cursor.fetchone.return_value = (
                    supervisor_rule_triggered,
                )

        elif "SELECT EXISTS" in sql and "assessments" in sql:
            mock_cursor.fetchone.return_value = (True,)

        elif "SELECT EXISTS" in sql and "fraud_flags" in sql:
            mock_cursor.fetchone.return_value = (False,)

        elif "INSERT INTO claim_decisions" in sql:
            mock_cursor.fetchone.return_value = (123,)

    mock_cursor.execute.side_effect = execute_side_effect

    return mock_cursor


@patch("services.claim_service.get_db_connection")
def test_adjuster_can_approve_exactly_10000(mock_get_connection):
    mock_cursor = setup_claim_database(
        mock_get_connection,
        ["Claims Adjuster"],
    )

    decision_id = record_claim_decision(
        claim_id=99,
        approver_id=3,
        decision="APPROVED",
        reason="Approved within adjuster authority.",
        approved_amount="10000",
    )

    assert decision_id == 123

    decision_insert = next(
        call
        for call in mock_cursor.execute.call_args_list
        if "INSERT INTO claim_decisions" in call.args[0]
    )

    assert decision_insert.args[1][4] == Decimal("10000")


@patch("services.claim_service.get_db_connection")
def test_adjuster_cannot_approve_more_than_10000(
    mock_get_connection,
):
    mock_cursor = setup_claim_database(
        mock_get_connection,
        ["Claims Adjuster"],
    )

    with pytest.raises(
        ValueError,
        match="Claims Adjusters can approve up to 10000 only",
    ):
        record_claim_decision(
            claim_id=99,
            approver_id=3,
            decision="APPROVED",
            reason="Amount exceeds adjuster authority.",
            approved_amount="10000.01",
        )

    decision_inserts = [
        call
        for call in mock_cursor.execute.call_args_list
        if "INSERT INTO claim_decisions" in call.args[0]
    ]

    assert decision_inserts == []
@patch("services.claim_service.get_db_connection")
def test_supervisor_can_approve_exactly_100000(
    mock_get_connection,
):
    mock_cursor = setup_claim_database(
        mock_get_connection,
        ["Claims Supervisor"],
    )

    decision_id = record_claim_decision(
        claim_id=99,
        approver_id=4,
        decision="APPROVED",
        reason="Approved within supervisor authority.",
        approved_amount="100000",
    )

    assert decision_id == 123

    decision_insert = next(
        call
        for call in mock_cursor.execute.call_args_list
        if "INSERT INTO claim_decisions" in call.args[0]
    )

    assert decision_insert.args[1][4] == Decimal("100000")
@patch("services.claim_service.get_db_connection")
def test_first_high_value_supervisor_approval_remains_pending(
    mock_get_connection,
):
    mock_cursor = setup_claim_database(
        mock_get_connection,
        ["Claims Supervisor"],
    )

    result = record_claim_decision(
        claim_id=99,
        approver_id=4,
        decision="APPROVED",
        reason="First supervisor approval.",
        approved_amount="150000",
    )

    assert result == {
        "status": "PENDING_SECOND_APPROVAL",
        "decision_id": None,
    }

    supervisor_inserts = [
        call
        for call in mock_cursor.execute.call_args_list
        if "INSERT INTO claim_supervisor_approvals" in call.args[0]
    ]

    decision_inserts = [
        call
        for call in mock_cursor.execute.call_args_list
        if "INSERT INTO claim_decisions" in call.args[0]
    ]

    claim_updates = [
        call
        for call in mock_cursor.execute.call_args_list
        if "UPDATE claims" in call.args[0]
    ]

    assert len(supervisor_inserts) == 1
    assert len(decision_inserts) == 0
    assert len(claim_updates) == 0
    assert supervisor_inserts[0].args[1][1] == 4
    assert supervisor_inserts[0].args[1][2] == Decimal("150000")
    # First supervisor approval must not notify the customer.
    assert not any(
        "INSERT INTO event_outbox" in call.args[0]
        for call in mock_cursor.execute.call_args_list
    )
@patch("services.claim_service.get_db_connection")
def test_same_supervisor_cannot_provide_second_approval(
    mock_get_connection,
):
    mock_cursor = setup_claim_database(
        mock_get_connection,
        ["Claims Supervisor"],
        existing_approvals=[
            (4, Decimal("150000")),
        ],
    )

    with pytest.raises(
        ValueError,
        match="A different Claims Supervisor must provide",
    ):
        record_claim_decision(
            claim_id=99,
            approver_id=4,
            decision="APPROVED",
            reason="Attempted second approval.",
            approved_amount="150000",
        )

    supervisor_inserts = [
        call
        for call in mock_cursor.execute.call_args_list
        if "INSERT INTO claim_supervisor_approvals" in call.args[0]
    ]

    decision_inserts = [
        call
        for call in mock_cursor.execute.call_args_list
        if "INSERT INTO claim_decisions" in call.args[0]
    ]

    assert supervisor_inserts == []
    assert decision_inserts == []
@patch("services.claim_service.get_db_connection")
def test_second_supervisor_must_approve_exact_same_amount(
    mock_get_connection,
):
    mock_cursor = setup_claim_database(
        mock_get_connection,
        ["Claims Supervisor"],
        existing_approvals=[
            (4, Decimal("150000")),
        ],
    )

    with pytest.raises(
        ValueError,
        match="second supervisor must approve",
    ):
        record_claim_decision(
            claim_id=99,
            approver_id=5,
            decision="APPROVED",
            reason="Second supervisor approval.",
            approved_amount="150001",
        )

    supervisor_inserts = [
        call
        for call in mock_cursor.execute.call_args_list
        if "INSERT INTO claim_supervisor_approvals" in call.args[0]
    ]

    decision_inserts = [
        call
        for call in mock_cursor.execute.call_args_list
        if "INSERT INTO claim_decisions" in call.args[0]
    ]

    assert supervisor_inserts == []
    assert decision_inserts == []
@patch("services.claim_service.get_db_connection")
def test_legacy_claims_approver_role_cannot_approve(
    mock_get_connection,
):
    mock_cursor = setup_claim_database(
        mock_get_connection,
        ["Claims Approver"],
    )

    with pytest.raises(
        ValueError,
        match="Only Claims Adjusters or Claims Supervisors",
    ):
        record_claim_decision(
            claim_id=99,
            approver_id=6,
            decision="APPROVED",
            reason="Legacy role approval attempt.",
            approved_amount="5000",
        )

    decision_inserts = [
        call
        for call in mock_cursor.execute.call_args_list
        if "INSERT INTO claim_decisions" in call.args[0]
    ]

    assert decision_inserts == []
@patch("services.claim_service.get_db_connection")
def test_different_second_supervisor_completes_high_value_approval(
    mock_get_connection,
):
    mock_cursor = setup_claim_database(
        mock_get_connection,
        ["Claims Supervisor"],
        existing_approvals=[
            (4, Decimal("150000")),
        ],
    )

    decision_id = record_claim_decision(
        claim_id=99,
        approver_id=5,
        decision="APPROVED",
        reason="Second supervisor confirms approval.",
        approved_amount="150000",
    )

    assert decision_id == 123

    supervisor_inserts = [
        call
        for call in mock_cursor.execute.call_args_list
        if "INSERT INTO claim_supervisor_approvals" in call.args[0]
    ]

    decision_inserts = [
        call
        for call in mock_cursor.execute.call_args_list
        if "INSERT INTO claim_decisions" in call.args[0]
    ]

    claim_updates = [
        call
        for call in mock_cursor.execute.call_args_list
        if "UPDATE claims" in call.args[0]
    ]

    assert len(supervisor_inserts) == 1
    assert supervisor_inserts[0].args[1][1] == 5
    assert supervisor_inserts[0].args[1][2] == Decimal("150000")

    assert len(decision_inserts) == 1
    assert decision_inserts[0].args[1][4] == Decimal("150000")

    assert len(claim_updates) == 1
    assert claim_updates[0].args[1][0] == "APPROVED"


@patch("services.claim_service.get_db_connection")
def test_adjuster_cannot_approve_when_supervisor_review_rule_triggered(
    mock_get_connection,
):
    mock_cursor = setup_claim_database(
        mock_get_connection,
        ["Claims Adjuster"],
        supervisor_rule_triggered=True,
    )

    with pytest.raises(
        ValueError,
        match="business rules require a Claims Supervisor",
    ):
        record_claim_decision(
            claim_id=99,
            approver_id=3,
            decision="APPROVED",
            reason="Supervisor review required.",
            approved_amount="5000",
        )

    decision_inserts = [
        call
        for call in mock_cursor.execute.call_args_list
        if "INSERT INTO claim_decisions" in call.args[0]
    ]

    assert decision_inserts == []


@patch("services.claim_service.get_db_connection")
def test_supervisor_can_approve_when_supervisor_review_rule_triggered(
    mock_get_connection,
):
    mock_cursor = setup_claim_database(
        mock_get_connection,
        ["Claims Supervisor"],
        supervisor_rule_triggered=True,
    )

    decision_id = record_claim_decision(
        claim_id=99,
        approver_id=4,
        decision="APPROVED",
        reason="Supervisor approved as required by business rules.",
        approved_amount="5000",
    )

    assert decision_id == 123

    decision_inserts = [
        call
        for call in mock_cursor.execute.call_args_list
        if "INSERT INTO claim_decisions" in call.args[0]
    ]

    assert len(decision_inserts) == 1


@patch("services.claim_service.get_db_connection")
def test_approval_blocked_when_supervisor_rule_evaluation_missing(
    mock_get_connection,
):
    mock_cursor = setup_claim_database(
        mock_get_connection,
        ["Claims Supervisor"],
        supervisor_rule_missing=True,
    )

    with pytest.raises(
        ValueError,
        match="Supervisor review rule evaluation is missing",
    ):
        record_claim_decision(
            claim_id=99,
            approver_id=4,
            decision="APPROVED",
            reason="Testing missing supervisor rule evaluation.",
            approved_amount="5000",
        )

    decision_inserts = [
        call
        for call in mock_cursor.execute.call_args_list
        if "INSERT INTO claim_decisions" in call.args[0]
    ]

    assert decision_inserts == []


@pytest.mark.parametrize(
    "claimed_amount,repair_cost,approved_amount,error_message",
    [
        (
            "4000",
            "6000",
            "5000",
            "cannot exceed the claimed amount",
        ),
        (
            "6000",
            "4000",
            "5000",
            "cannot exceed the latest assessed repair cost",
        ),
    ],
)
@patch("services.claim_service.get_db_connection")
def test_approval_cannot_exceed_claim_or_repair_cost(
    mock_get_connection,
    claimed_amount,
    repair_cost,
    approved_amount,
    error_message,
):
    mock_cursor = setup_claim_database(
        mock_get_connection,
        ["Claims Supervisor"],
        claimed_amount=claimed_amount,
        repair_cost=repair_cost,
    )

    with pytest.raises(ValueError, match=error_message):
        record_claim_decision(
            claim_id=99,
            approver_id=4,
            decision="APPROVED",
            reason="Testing approval amount limits.",
            approved_amount=approved_amount,
        )

    decision_inserts = [
        call
        for call in mock_cursor.execute.call_args_list
        if "INSERT INTO claim_decisions" in call.args[0]
    ]

    assert decision_inserts == []


@patch("services.claim_service.get_db_connection")
def test_approval_below_claim_and_repair_cost_is_allowed(
    mock_get_connection,
):
    mock_cursor = setup_claim_database(
        mock_get_connection,
        ["Claims Supervisor"],
        claimed_amount="10000",
        repair_cost="8000",
    )

    decision_id = record_claim_decision(
        claim_id=99,
        approver_id=4,
        decision="APPROVED",
        reason="Approved below both financial limits.",
        approved_amount="5000",
    )

    assert decision_id == 123

    decision_insert = next(
        call
        for call in mock_cursor.execute.call_args_list
        if "INSERT INTO claim_decisions" in call.args[0]
    )

    assert decision_insert.args[1][4] == Decimal("5000")
