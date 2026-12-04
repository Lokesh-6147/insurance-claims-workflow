from unittest.mock import MagicMock, patch

import pytest

from services.claim_service import create_claim_assessment


@patch("services.claim_service.start_sla")
@patch("services.claim_service.complete_sla")
@patch("services.claim_service.get_db_connection")
def test_assessment_recommendation_moves_claim_to_approval_pending(
    mock_get_connection,
    mock_complete_sla,
    mock_start_sla,
):
    connection = MagicMock()
    cursor = MagicMock()

    mock_get_connection.return_value.__enter__.return_value = connection
    connection.cursor.return_value.__enter__.return_value = cursor

    # Existing claim is eligible for assessment.
    cursor.fetchone.side_effect = [
        ("SUBMITTED", 5000.00),
        (456,),
	(False,),
    ]

    assessment_id = create_claim_assessment(
        claim_id=99,
        assessor_id=3,
        damage_description="Front bumper damage",
        estimated_repair_cost="1500.00",
        recommendation="RECOMMEND_APPROVAL",
        assessment_notes="Damage reviewed",
    )

    assert assessment_id == 456

    # Confirm that the claim status was updated.
    status_updates = [
        call
        for call in cursor.execute.call_args_list
        if "UPDATE claims" in call.args[0]
    ]
    assert len(status_updates) == 1
    assert status_updates[0].args[1] == ("APPROVAL_PENDING", 99)

    # Confirm that the previous and next SLA stages were handled.
    mock_complete_sla.assert_called_once_with(
        99, "SUBMITTED", connection
    )
    mock_start_sla.assert_called_once_with(
        99, "APPROVAL_PENDING", connection
    )


@patch("services.claim_service.get_db_connection")
def test_assessment_rejects_claim_in_ineligible_status(mock_get_connection):
    connection = MagicMock()
    cursor = MagicMock()

    mock_get_connection.return_value.__enter__.return_value = connection
    connection.cursor.return_value.__enter__.return_value = cursor
    cursor.fetchone.return_value = ("SETTLED", 5000.00)

    with pytest.raises(ValueError, match="not currently eligible"):
        create_claim_assessment(
            claim_id=99,
            assessor_id=3,
            damage_description="Front bumper damage",
            estimated_repair_cost="1500.00",
            recommendation="RECOMMEND_APPROVAL",
        )

    # No assessment should be inserted for an ineligible claim.
    assessment_inserts = [
        call
        for call in cursor.execute.call_args_list
        if "INSERT INTO assessments" in call.args[0]
    ]
    assert assessment_inserts == []


@patch("services.claim_service.start_sla")
@patch("services.claim_service.complete_sla")
@patch("services.claim_service.get_db_connection")
def test_assessment_reuses_supplied_connection(
    mock_get_connection,
    mock_complete_sla,
    mock_start_sla,
):
    connection = MagicMock()
    cursor = MagicMock()

    connection.cursor.return_value.__enter__.return_value = cursor
    cursor.fetchone.side_effect = [
        ("SUBMITTED", 5000.00),
        (789,),
	(False,),
    ]

    assessment_id = create_claim_assessment(
        claim_id=101,
        assessor_id=4,
        damage_description="Rear bumper damage",
        estimated_repair_cost="800.00",
        recommendation="RECOMMEND_APPROVAL",
        conn=connection,
    )

    assert assessment_id == 789
    mock_get_connection.assert_not_called()
    connection.cursor.assert_called_once()
    mock_complete_sla.assert_called_once_with(
        101, "SUBMITTED", connection
    )
    mock_start_sla.assert_called_once_with(
        101, "APPROVAL_PENDING", connection
    )
@patch("services.claim_service.start_sla")
@patch("services.claim_service.complete_sla")
@patch("services.claim_service.get_db_connection")
def test_assessment_with_open_fraud_flag_stays_under_review(
    mock_get_connection,
    mock_complete_sla,
    mock_start_sla,
):
    connection = MagicMock()
    cursor = MagicMock()

    mock_get_connection.return_value.__enter__.return_value = connection
    connection.cursor.return_value.__enter__.return_value = cursor

    # Claim status, assessment ID, and unresolved fraud flag.
    cursor.fetchone.side_effect = [
        ("SUBMITTED", 5000.00),
        (456,),
        (True,),
    ]

    assessment_id = create_claim_assessment(
        claim_id=99,
        assessor_id=3,
        damage_description="Front bumper damage",
        estimated_repair_cost="1500.00",
        recommendation="RECOMMEND_APPROVAL",
        assessment_notes="Fraud review required",
    )

    assert assessment_id == 456

    status_updates = [
        call
        for call in cursor.execute.call_args_list
        if "UPDATE claims" in call.args[0]
    ]

    assert len(status_updates) == 1
    assert status_updates[0].args[1] == ("UNDER_REVIEW", 99)

    mock_complete_sla.assert_called_once_with(
        99, "SUBMITTED", connection
    )
    mock_start_sla.assert_called_once_with(
        99, "UNDER_REVIEW", connection
    )


@patch("services.claim_service.start_sla")
@patch("services.claim_service.complete_sla")
@patch("services.claim_service.get_db_connection")
def test_assessment_auto_approves_when_all_rules_allow_it(
    mock_get_connection,
    mock_complete_sla,
    mock_start_sla,
):
    connection = MagicMock()
    cursor = MagicMock()

    mock_get_connection.return_value.__enter__.return_value = connection
    connection.cursor.return_value.__enter__.return_value = cursor

    cursor.fetchone.side_effect = [
        ("SUBMITTED", 5000.00),
        (456,),
        (False,),
        (False,),
    ]
    cursor.fetchall.return_value = [
        ("AUTO_APPROVE_LIMIT", True, 10000.00),
        ("SUPERVISOR_REVIEW_LIMIT", False, 100000.00),
    ]

    assessment_id = create_claim_assessment(
        claim_id=99,
        assessor_id=3,
        damage_description="Front bumper damage",
        estimated_repair_cost="1500.00",
        recommendation="RECOMMEND_APPROVAL",
        assessment_notes="Assessment qualifies for automatic approval",
    )

    assert assessment_id == 456

    decision_inserts = [
        call
        for call in cursor.execute.call_args_list
        if "INSERT INTO claim_decisions" in call.args[0]
    ]
    assert len(decision_inserts) == 1
    assert decision_inserts[0].args[1] == (
        99,
        (
            "Automatically approved by the system: the original "
            "claimed amount and estimated repair cost are within "
            "the saved AUTO_APPROVE_LIMIT; supervisor review is "
            "not required; and no unresolved fraud flags exist."
        ),
        pytest.approx(1500.00),
    )

    status_updates = [
        call
        for call in cursor.execute.call_args_list
        if "UPDATE claims" in call.args[0]
    ]
    assert len(status_updates) == 1
    assert status_updates[0].args[1] == ("APPROVED", 99)

    history_inserts = [
        call
        for call in cursor.execute.call_args_list
        if "INSERT INTO claim_status_history" in call.args[0]
    ]
    assert len(history_inserts) == 1
    assert history_inserts[0].args[1][3] is None

    mock_complete_sla.assert_called_once_with(
        99, "SUBMITTED", connection
    )
    mock_start_sla.assert_not_called()


@patch("services.claim_service.start_sla")
@patch("services.claim_service.complete_sla")
@patch("services.claim_service.get_db_connection")
def test_assessment_does_not_auto_approve_when_supervisor_review_is_required(
    mock_get_connection,
    mock_complete_sla,
    mock_start_sla,
):
    connection = MagicMock()
    cursor = MagicMock()

    mock_get_connection.return_value.__enter__.return_value = connection
    connection.cursor.return_value.__enter__.return_value = cursor

    cursor.fetchone.side_effect = [
        ("SUBMITTED", 5000.00),
        (457,),
        (False,),
    ]
    cursor.fetchall.return_value = [
        ("AUTO_APPROVE_LIMIT", True, 10000.00),
        ("SUPERVISOR_REVIEW_LIMIT", True, 100000.00),
    ]

    assessment_id = create_claim_assessment(
        claim_id=100,
        assessor_id=3,
        damage_description="Vehicle damage",
        estimated_repair_cost="1500.00",
        recommendation="RECOMMEND_APPROVAL",
        assessment_notes="Supervisor review is required",
    )

    assert assessment_id == 457

    decision_inserts = [
        call
        for call in cursor.execute.call_args_list
        if "INSERT INTO claim_decisions" in call.args[0]
    ]
    assert decision_inserts == []

    status_updates = [
        call
        for call in cursor.execute.call_args_list
        if "UPDATE claims" in call.args[0]
    ]
    assert len(status_updates) == 1
    assert status_updates[0].args[1] == ("APPROVAL_PENDING", 100)

    mock_complete_sla.assert_called_once_with(
        100, "SUBMITTED", connection
    )
    mock_start_sla.assert_called_once_with(
        100, "APPROVAL_PENDING", connection
    )


@patch("services.claim_service.start_sla")
@patch("services.claim_service.complete_sla")
@patch("services.claim_service.get_db_connection")
def test_assessment_does_not_auto_approve_when_claimed_amount_exceeds_limit(
    mock_get_connection,
    mock_complete_sla,
    mock_start_sla,
):
    connection = MagicMock()
    cursor = MagicMock()

    mock_get_connection.return_value.__enter__.return_value = connection
    connection.cursor.return_value.__enter__.return_value = cursor

    cursor.fetchone.side_effect = [
        ("SUBMITTED", 15000.00),
        (458,),
        (False,),
    ]
    cursor.fetchall.return_value = [
        ("AUTO_APPROVE_LIMIT", True, 10000.00),
        ("SUPERVISOR_REVIEW_LIMIT", False, 100000.00),
    ]

    assessment_id = create_claim_assessment(
        claim_id=101,
        assessor_id=3,
        damage_description="Vehicle damage",
        estimated_repair_cost="1500.00",
        recommendation="RECOMMEND_APPROVAL",
        assessment_notes="Original claim exceeds auto-approval limit",
    )

    assert assessment_id == 458

    decision_inserts = [
        call
        for call in cursor.execute.call_args_list
        if "INSERT INTO claim_decisions" in call.args[0]
    ]
    assert decision_inserts == []

    status_updates = [
        call
        for call in cursor.execute.call_args_list
        if "UPDATE claims" in call.args[0]
    ]
    assert len(status_updates) == 1
    assert status_updates[0].args[1] == ("APPROVAL_PENDING", 101)

    mock_complete_sla.assert_called_once_with(
        101, "SUBMITTED", connection
    )
    mock_start_sla.assert_called_once_with(
        101, "APPROVAL_PENDING", connection
    )


@patch("services.claim_service.start_sla")
@patch("services.claim_service.complete_sla")
@patch("services.claim_service.get_db_connection")
def test_assessment_does_not_auto_approve_when_repair_estimate_exceeds_limit(
    mock_get_connection,
    mock_complete_sla,
    mock_start_sla,
):
    connection = MagicMock()
    cursor = MagicMock()

    mock_get_connection.return_value.__enter__.return_value = connection
    connection.cursor.return_value.__enter__.return_value = cursor

    cursor.fetchone.side_effect = [
        ("SUBMITTED", 5000.00),
        (459,),
        (False,),
    ]
    cursor.fetchall.return_value = [
        ("AUTO_APPROVE_LIMIT", True, 10000.00),
        ("SUPERVISOR_REVIEW_LIMIT", False, 100000.00),
    ]

    assessment_id = create_claim_assessment(
        claim_id=102,
        assessor_id=3,
        damage_description="Major vehicle damage",
        estimated_repair_cost="12000.00",
        recommendation="RECOMMEND_APPROVAL",
        assessment_notes="Repair estimate exceeds auto-approval limit",
    )

    assert assessment_id == 459

    decision_inserts = [
        call
        for call in cursor.execute.call_args_list
        if "INSERT INTO claim_decisions" in call.args[0]
    ]
    assert decision_inserts == []

    status_updates = [
        call
        for call in cursor.execute.call_args_list
        if "UPDATE claims" in call.args[0]
    ]
    assert len(status_updates) == 1
    assert status_updates[0].args[1] == ("APPROVAL_PENDING", 102)

    mock_complete_sla.assert_called_once_with(
        102, "SUBMITTED", connection
    )
    mock_start_sla.assert_called_once_with(
        102, "APPROVAL_PENDING", connection
    )


@patch("services.claim_service.start_sla")
@patch("services.claim_service.complete_sla")
@patch("services.claim_service.get_db_connection")
def test_assessment_does_not_auto_approve_when_decision_already_exists(
    mock_get_connection,
    mock_complete_sla,
    mock_start_sla,
):
    connection = MagicMock()
    cursor = MagicMock()
    mock_get_connection.return_value.__enter__.return_value = connection
    connection.cursor.return_value.__enter__.return_value = cursor

    cursor.fetchone.side_effect = [
        ("SUBMITTED", 5000.00),
        (460,),
        (False,),
        (True,),
    ]
    cursor.fetchall.return_value = [
        ("AUTO_APPROVE_LIMIT", True, 10000.00),
        ("SUPERVISOR_REVIEW_LIMIT", False, 100000.00),
    ]

    create_claim_assessment(
        claim_id=103,
        assessor_id=3,
        damage_description="Vehicle damage",
        estimated_repair_cost="1500.00",
        recommendation="RECOMMEND_APPROVAL",
        assessment_notes="Existing decision must be preserved",
    )

    assert not any(
        "INSERT INTO claim_decisions" in call.args[0]
        for call in cursor.execute.call_args_list
    )
    assert any(
        "UPDATE claims" in call.args[0]
        and call.args[1] == ("APPROVAL_PENDING", 103)
        for call in cursor.execute.call_args_list
    )
    mock_complete_sla.assert_called_once_with(
        103, "SUBMITTED", connection
    )
    mock_start_sla.assert_called_once_with(
        103, "APPROVAL_PENDING", connection
    )


@patch("services.claim_service.start_sla")
@patch("services.claim_service.complete_sla")
@patch("services.claim_service.get_db_connection")
def test_assessment_does_not_auto_approve_when_rule_evaluations_are_missing(
    mock_get_connection,
    mock_complete_sla,
    mock_start_sla,
):
    connection = MagicMock()
    cursor = MagicMock()
    mock_get_connection.return_value.__enter__.return_value = connection
    connection.cursor.return_value.__enter__.return_value = cursor

    cursor.fetchone.side_effect = [
        ("SUBMITTED", 5000.00),
        (461,),
        (False,),
    ]
    cursor.fetchall.return_value = []

    create_claim_assessment(
        claim_id=104,
        assessor_id=3,
        damage_description="Vehicle damage",
        estimated_repair_cost="1500.00",
        recommendation="RECOMMEND_APPROVAL",
        assessment_notes="Saved rule evaluations are missing",
    )

    assert not any(
        "INSERT INTO claim_decisions" in call.args[0]
        for call in cursor.execute.call_args_list
    )
    assert any(
        "UPDATE claims" in call.args[0]
        and call.args[1] == ("APPROVAL_PENDING", 104)
        for call in cursor.execute.call_args_list
    )
    mock_complete_sla.assert_called_once_with(
        104, "SUBMITTED", connection
    )
    mock_start_sla.assert_called_once_with(
        104, "APPROVAL_PENDING", connection
    )
