
from unittest.mock import patch
from urllib import response

import pytest

from flask import session as flask_session
from flask_wtf.csrf import generate_csrf

from app import (
    app as flask_app,
    _customer_is_asking_about_own_records,
)

flask_app.config["TESTING"] = True






def post_chat_message(
    client,
    message,
    customer_id=None,
    extra_data=None,
):
    """Send a chatbot request with a valid CSRF token."""

    with flask_app.test_request_context():
        csrf_token = generate_csrf()
        raw_csrf_token = flask_session["csrf_token"]

    with client.session_transaction() as session:
        if customer_id is not None:
            session["customer_id"] = customer_id

        session["csrf_token"] = raw_csrf_token

    payload = {"message": message}

    if extra_data:
        payload.update(extra_data)

    return client.post(
        "/api/chatbot/message",
        json=payload,
        headers={"X-CSRFToken": csrf_token},
    )





    print("CSRF diagnostic:", response.status_code)
    print("Response body:", response.get_data(as_text=True))

    return response


def test_chatbot_rejects_unauthenticated_customer():
    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "What does FNOL mean?",
        )

    assert response.status_code == 401
    assert response.json["success"] is False


@patch("app.get_customer_chat_context")
@patch("app.generate_chat_response")
@patch("app.get_trusted_knowledge")
def test_unauthenticated_request_does_not_access_chatbot_services(
    mock_knowledge,
    mock_generate,
    mock_customer_context,
):
    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "What does FNOL mean?",
        )

    assert response.status_code == 401
    assert response.json["success"] is False

    mock_customer_context.assert_not_called()
    mock_generate.assert_not_called()
    mock_knowledge.assert_not_called()


@pytest.mark.parametrize(
    "message",
    [
        "",
        "   ",
        None,
        123,
    ],
)
def test_chatbot_rejects_invalid_messages(message):
    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            message,
            customer_id=10,
        )

    assert response.status_code == 400
    assert response.json["success"] is False

def test_chatbot_rejects_message_over_2000_characters():
    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "a" * 2001,
            customer_id=10,
        )

    assert response.status_code == 400
    assert "2000 characters" in response.json["error"]


def test_chatbot_rejects_invalid_json():
    with flask_app.test_client() as client:
            client.get("/")
            csrf_token = generate_csrf()

            response = client.post(
                "/api/chatbot/message",
                data="invalid json",
                content_type="application/json",
                headers={"X-CSRFToken": csrf_token},
            )

    assert response.status_code == 400


@patch("app.get_customer_chat_context")
@patch("app.generate_chat_response")
@patch("app.get_trusted_knowledge")
def test_general_question_does_not_fetch_customer_records(
    mock_knowledge,
    mock_generate,
    mock_customer_context,
):
    mock_knowledge.return_value = "Verified FNOL definition."
    mock_generate.return_value = "FNOL means First Notice of Loss."

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "What does FNOL mean?",
            customer_id=10,
        )

    assert response.status_code == 200
    assert response.json["success"] is True
    assert "First Notice of Loss" in response.json["answer"]

    mock_customer_context.assert_not_called()

    mock_generate.assert_called_once()
    mock_generate.assert_called_once_with(
        "What does FNOL mean?",
        trusted_knowledge="Verified FNOL definition.",
        customer_context=None,
    )

@pytest.mark.parametrize(
    "message",
    [
        "1. What happens after I submit my claim?",
        "2. What happens when my claim is submitted?",
        "1) What happens after I submit my claim?",
        "1. 1. What happens after I submit my claim?",
    ],
)
@patch("app.get_customer_chat_context")
@patch("app.generate_chat_response")
@patch("app.get_trusted_knowledge")
def test_numbered_general_claim_questions_do_not_fetch_customer_records(
    mock_knowledge,
    mock_generate,
    mock_customer_context,
    message,
):
    mock_knowledge.return_value = "Verified general claim process."
    mock_generate.return_value = "The claim will go through assessment and review."

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            message,
            customer_id=10,
        )

    assert response.status_code == 200
    assert response.json["success"] is True
    assert "assessment" in response.json["answer"].lower()

    mock_customer_context.assert_not_called()

    mock_generate.assert_called_once_with(
        message,
        trusted_knowledge="Verified general claim process.",
        customer_context=None,
    )



@pytest.mark.parametrize(
    "previous_topic",
    ["claim_status", "documents", "policy"],
)
@patch("app.get_customer_chat_context")
@patch("app.generate_chat_response")
@patch("app.get_trusted_knowledge")
def test_new_general_evidence_question_does_not_continue_previous_topic(
    mock_knowledge,
    mock_generate,
    mock_customer_context,
    previous_topic,
):
    mock_knowledge.return_value = "Verified accident evidence explanation."
    mock_generate.return_value = (
        "Evidence helps insurers understand what happened "
        "and assess the claim."
    )

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "Why do insurance companies ask for evidence after an accident?",
            customer_id=10,
            extra_data={"previous_topic": previous_topic},
        )

    assert response.status_code == 200
    assert response.json["success"] is True
    assert "evidence helps insurers" in response.json["answer"].lower()

    assert response.json["context_topic"] == "general_faq"
    mock_customer_context.assert_not_called()

    mock_knowledge.assert_called_once_with(
        "Why do insurance companies ask for evidence after an accident?"
    )
    mock_generate.assert_called_once_with(
        "Why do insurance companies ask for evidence after an accident?",
        trusted_knowledge="Verified accident evidence explanation.",
        customer_context=None,
    )


@patch("app.answer_customer_question")
@patch("app.get_customer_chat_context")
@patch("app.generate_chat_response")
@patch("app.get_trusted_knowledge")
def test_personal_question_uses_authenticated_customer_id(
    mock_knowledge,
    mock_generate,
    mock_customer_context,
    mock_answer,
):
    customer_context = {
        "claims": [
            {
                "claim_number": "CLM-2026-000001",
                "status": "SUBMITTED",
            }
        ],
        "policies": [],
    }

    mock_customer_context.return_value = customer_context
    mock_answer.return_value = (
        "Your claim CLM-2026-000001 currently has "
        "the status: SUBMITTED."
    )

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "What is my claim status?",
            customer_id=10,
        )

    assert response.status_code == 200
    assert response.json["success"] is True
    assert "SUBMITTED" in response.json["answer"]

    mock_customer_context.assert_called_once_with(10)

    mock_answer.assert_called_once_with(
        "What is my claim status?",
        customer_context,
    )

    mock_generate.assert_not_called()
    mock_knowledge.assert_not_called()


@patch("app.answer_customer_question")
@patch("app.get_customer_chat_context")
@patch("app.generate_chat_response")
@patch("app.get_trusted_knowledge")
def test_request_cannot_override_customer_id(
    mock_knowledge,
    mock_generate,
    mock_customer_context,
    mock_answer,
):
    customer_context = {
        "claims": [],
        "policies": [],
    }

    mock_customer_context.return_value = customer_context
    mock_answer.return_value = (
        "You currently have no claim records available."
    )

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "Show my claims",
            customer_id=10,
            extra_data={"customer_id": 999},
        )

    assert response.status_code == 200
    assert response.json["success"] is True

    mock_customer_context.assert_called_once_with(10)

    mock_answer.assert_called_once_with(
        "Show my claims",
        customer_context,
    )

    mock_generate.assert_not_called()
    mock_knowledge.assert_not_called()

@patch("app.generate_chat_response")
@patch("app.get_trusted_knowledge")
def test_chatbot_handles_ollama_failure_safely(
    mock_knowledge,
    mock_generate,
):
    mock_knowledge.return_value = "Verified information."
    mock_generate.side_effect = RuntimeError(
        "Ollama connection failed."
    )

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "What does FNOL mean?",
            customer_id=10,
        )

    assert response.status_code == 503
    assert response.json["success"] is False
    assert "temporarily unavailable" in response.json["error"]


def test_chatbot_requires_csrf_token():
    with flask_app.test_client() as client:
        with client.session_transaction() as session:
            session["customer_id"] = 10

        response = client.post(
            "/api/chatbot/message",
            json={"message": "What does FNOL mean?"},
        )

    assert response.status_code == 400



@patch("app.answer_customer_question")
@patch("app.get_customer_chat_context")
@patch("app.generate_chat_response")
@patch("app.get_trusted_knowledge")
def test_policy_coverage_question_uses_customer_database(
    mock_knowledge,
    mock_generate,
    mock_customer_context,
    mock_answer,
):
    customer_context = {
        "policies": [
            {
                "policy_number": "POL-2026-000001",
                "coverage_details": "Collision, Theft, Fire, Flood",
                "status": "ACTIVE",
            }
        ],
        "claims": [],
    }

    mock_customer_context.return_value = customer_context
    mock_answer.return_value = (
        "Flood is listed in your policy coverage details."
    )

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "Does my policy cover flood damage?",
            customer_id=10,
        )

    assert response.status_code == 200
    assert response.json["success"] is True
    assert "Flood is listed" in response.json["answer"]

    mock_customer_context.assert_called_once_with(10)

    mock_answer.assert_called_once_with(
        "Does my policy cover flood damage?",
        customer_context,
    )

    mock_generate.assert_not_called()
    mock_knowledge.assert_not_called()


@patch("app.get_customer_chat_context")
@patch("app.generate_chat_response")
@patch("app.get_trusted_knowledge")
def test_chatbot_rejects_invalid_csrf_token_without_processing(
    mock_knowledge,
    mock_generate,
    mock_customer_context,
):
    with flask_app.test_client() as client:
        with flask_app.test_request_context():
            valid_token = generate_csrf()
            raw_csrf_token = flask_session["csrf_token"]

        with client.session_transaction() as session:
            session["customer_id"] = 10
            session["csrf_token"] = raw_csrf_token

        response = client.post(
            "/api/chatbot/message",
            json={"message": "What does FNOL mean?"},
            headers={"X-CSRFToken": "invalid-csrf-token"},
        )

    assert response.status_code == 400

    mock_customer_context.assert_not_called()
    mock_generate.assert_not_called()
    mock_knowledge.assert_not_called()


@patch("app.answer_customer_follow_up")
@patch("app.get_customer_chat_context")
@patch("app.generate_chat_response")
def test_claim_status_follow_up_uses_authenticated_customer_records(
    mock_generate,
    mock_customer_context,
    mock_follow_up,
):
    customer_context = {
        "claims": [
            {
                "claim_number": "CLM-2026-000001",
                "status": "SUBMITTED",
            }
        ],
        "policies": [],
    }

    mock_customer_context.return_value = customer_context
    mock_follow_up.return_value = (
        "SUBMITTED means your claim has been received successfully."
    )

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "What does that mean?",
            customer_id=10,
            extra_data={"previous_topic": "claim_status"},
        )

    assert response.status_code == 200
    assert response.json["success"] is True
    assert response.json["context_topic"] == "claim_status"
    assert "received successfully" in response.json["answer"]

    mock_customer_context.assert_called_once_with(10)
    mock_follow_up.assert_called_once_with(
    "claim_status",
    customer_context,
    "What does that mean?",
)

    # Private customer records must never reach Ollama.
    mock_generate.assert_not_called()


@patch("app.answer_customer_follow_up")
@patch("app.get_customer_chat_context")
def test_document_follow_up_uses_authenticated_customer_records(
    mock_customer_context,
    mock_follow_up,
):
    customer_context = {
        "claims": [],
        "policies": [],
    }

    mock_customer_context.return_value = customer_context
    mock_follow_up.return_value = (
        "Your uploaded documents are currently awaiting verification."
    )

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "Tell me more",
            customer_id=25,
            extra_data={"previous_topic": "documents"},
        )

    assert response.status_code == 200
    assert response.json["context_topic"] == "documents"

    mock_customer_context.assert_called_once_with(25)
    mock_follow_up.assert_called_once_with(
    "documents",
    customer_context,
    "Tell me more",
)

@pytest.mark.parametrize(
    "previous_topic, message, expected_topic",
    [
        (
            "policy",
            "What documents do I need to submit?",
            "documents",
        ),
        (
            "documents",
            "Does my policy cover flood damage?",
            "policy",
        ),
    ],
)
@patch("app.answer_claim_specific_question")
@patch("app.answer_customer_follow_up")
@patch("app.get_customer_chat_context")
def test_explicit_personal_topic_change_uses_new_topic(
    mock_customer_context,
    mock_follow_up,
    mock_claim_answer,
    previous_topic,
    message,
    expected_topic,
):
    customer_context = {
        "claims": [],
        "policies": [],
    }

    mock_customer_context.return_value = customer_context
    mock_claim_answer.return_value = (None, None)
    mock_follow_up.return_value = "Verified customer-specific guidance."

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            message,
            customer_id=10,
            extra_data={"previous_topic": previous_topic},
        )

    assert response.status_code == 200
    assert response.json["success"] is True
    assert response.json["context_topic"] == expected_topic

    mock_customer_context.assert_called_once_with(10)

    mock_claim_answer.assert_called_once_with(
        customer_context,
        message,
        None,
    )

    mock_follow_up.assert_called_once_with(
        expected_topic,
        customer_context,
        message,
    )


@patch("app.get_customer_chat_context")
@patch("app.generate_chat_response")
@patch("app.get_trusted_knowledge")
def test_unapproved_previous_topic_does_not_fetch_customer_records(
    mock_knowledge,
    mock_generate,
    mock_customer_context,
):
    mock_knowledge.return_value = "Verified general insurance guidance."
    mock_generate.return_value = "Here is some general insurance guidance."

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "What does that mean?",
            customer_id=10,
            extra_data={
                "previous_topic": "What is my claim status?"
            },
        )

    assert response.status_code == 200
    assert response.json["success"] is True

    mock_customer_context.assert_not_called()
    mock_generate.assert_called_once()
    mock_generate.assert_called_once_with(
        "What does that mean?",
        trusted_knowledge="Verified general insurance guidance.",
        customer_context=None,
    )
@patch("app.generate_chat_response")
@patch("app.answer_customer_question")
@patch("app.get_customer_chat_context")
def test_claim_history_question_uses_authenticated_customer_records(
    mock_customer_context,
    mock_answer,
    mock_generate,
):
    customer_context = {
        "claims": [
            {
                "claim_number": "CLM-2026-000001",
                "status": "UNDER_REVIEW",
                "status_history": [],
            }
        ],
        "policies": [],
    }

    mock_customer_context.return_value = customer_context
    mock_answer.return_value = (
        "Here is the recorded status history for your claims."
    )

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "Show my claim timeline",
            customer_id=10,
            extra_data={"customer_id": 999},
        )

    assert response.status_code == 200
    assert response.json["success"] is True
    assert response.json["context_topic"] == "claim_history"
    assert "recorded status history" in response.json["answer"]

    # The authenticated customer ID must be used, not the submitted ID.
    mock_customer_context.assert_called_once_with(10)

    mock_answer.assert_called_once_with(
        "Show my claim timeline",
        customer_context,
    )

    # Private customer records must never reach Ollama.
    mock_generate.assert_not_called()


@patch("app.answer_customer_follow_up")
@patch("app.get_customer_chat_context")
def test_claim_history_follow_up_uses_authenticated_customer_records(
    mock_customer_context,
    mock_follow_up,
):
    customer_context = {
        "claims": [
            {
                "claim_number": "CLM-2026-000001",
                "status": "UNDER_REVIEW",
                "status_history": [],
            }
        ],
        "policies": [],
    }

    mock_customer_context.return_value = customer_context
    mock_follow_up.return_value = (
        "Your claim history shows the recorded status changes."
    )

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "What happened next?",
            customer_id=10,
            extra_data={"previous_topic": "claim_history"},
        )

    assert response.status_code == 200
    assert response.json["success"] is True
    assert response.json["context_topic"] == "claim_history"
    assert "recorded status changes" in response.json["answer"]

    mock_customer_context.assert_called_once_with(10)

    mock_follow_up.assert_called_once_with(
        "claim_history",
        customer_context,
        "What happened next?",
    )
@patch("app.answer_claim_specific_question")
@patch("app.get_customer_chat_context")
def test_claim_specific_question_uses_authenticated_customer_records(
    mock_customer_context,
    mock_claim_specific,
):
    customer_context = {
        "claims": [
            {
                "claim_number": "CLM-2026-000001",
                "status": "UNDER_REVIEW",
                "status_history": [],
                "documents": [],
            }
        ],
        "policies": [],
    }

    mock_customer_context.return_value = customer_context
    mock_claim_specific.return_value = (
        "Claim CLM-2026-000001 is currently under review.",
        "CLM-2026-000001",
    )

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "Has CLM-2026-000001 been reviewed?",
            customer_id=10,
            extra_data={"customer_id": 999},
        )

    assert response.status_code == 200
    assert response.json["success"] is True
    assert response.json["context_claim_number"] == "CLM-2026-000001"
    assert "under review" in response.json["answer"]

    mock_customer_context.assert_called_once_with(10)
    mock_claim_specific.assert_called_once_with(
        customer_context,
        "Has CLM-2026-000001 been reviewed?",
        None,
    )


@patch("app.answer_claim_specific_question")
@patch("app.get_customer_chat_context")
def test_claim_specific_follow_up_uses_previous_claim_number(
    mock_customer_context,
    mock_claim_specific,
):
    customer_context = {
        "claims": [
            {
                "claim_number": "CLM-2026-000001",
                "status": "SUBMITTED",
                "status_history": [],
                "documents": [],
            }
        ],
        "policies": [],
    }

    mock_customer_context.return_value = customer_context
    mock_claim_specific.return_value = (
        "Claim CLM-2026-000001 has been received successfully.",
        "CLM-2026-000001",
    )

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "What happens next for this claim?",
            customer_id=10,
            extra_data={
                "previous_topic": "claim_status",
                "previous_claim_number": "CLM-2026-000001",
            },
        )

    assert response.status_code == 200
    assert response.json["success"] is True
    assert response.json["context_claim_number"] == "CLM-2026-000001"

    mock_customer_context.assert_called_once_with(10)
    mock_claim_specific.assert_called_once_with(
        customer_context,
        "What happens next for this claim?",
        "CLM-2026-000001",
    )

@patch("app.resolve_customer_follow_up")
@patch("app.get_customer_chat_context")
def test_follow_up_cannot_access_another_customers_previous_claim(
    mock_customer_context,
    mock_resolve_follow_up,
):
    customer_b_context = {
        "claims": [
            {
                "claim_number": "CLM-CUSTOMER-B",
                "status": "APPROVED",
                "status_history": [],
                "documents": [],
            }
        ],
        "policies": [],
    }

    mock_customer_context.return_value = customer_b_context
    mock_resolve_follow_up.return_value = "claim_status"

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "What happens next for this claim?",
            customer_id=25,
            extra_data={
                "previous_topic": "claim_status",
                "previous_claim_number": "CLM-CUSTOMER-A",
            },
        )

    assert response.status_code == 200
    assert response.json["success"] is True

    mock_customer_context.assert_called_once_with(25)

    answer = response.json["answer"]

    assert "could not verify the previously selected claim" in answer.lower()
    assert "CLM-CUSTOMER-A" not in answer
    assert "CLM-CUSTOMER-B" not in answer
    assert "APPROVED" not in answer

    assert response.json["context_claim_number"] is None


@patch("app.resolve_customer_follow_up")
@patch("app.get_customer_chat_context")
def test_session_switch_rejects_previous_customers_claim_reference(
    mock_customer_context,
    mock_resolve_follow_up,
):
    customer_a_claim = "CLM-CUSTOMER-A"
    customer_b_claim = "CLM-CUSTOMER-B"

    customer_a_context = {
        "claims": [
            {
                "claim_number": customer_a_claim,
                "status": "SUBMITTED",
                "status_history": [],
                "documents": [],
            }
        ],
        "policies": [],
    }

    customer_b_context = {
        "claims": [
            {
                "claim_number": customer_b_claim,
                "status": "APPROVED",
                "status_history": [],
                "documents": [],
            }
        ],
        "policies": [],
    }

    mock_customer_context.side_effect = [
        customer_a_context,
        customer_b_context,
    ]

    mock_resolve_follow_up.return_value = "claim_status"

    with flask_app.test_client() as client:
        # Customer A asks about their own claim.
        response_a = post_chat_message(
            client,
            f"What is the status of {customer_a_claim}?",
            customer_id=10,
        )

        assert response_a.status_code == 200
        assert response_a.json["context_claim_number"] == customer_a_claim

        # The same browser client now uses Customer B's session.
        # It attempts to reuse Customer A's previous claim reference.
        response_b = post_chat_message(
            client,
            "What happens next for this claim?",
            customer_id=25,
            extra_data={
                "previous_topic": response_a.json["context_topic"],
                "previous_claim_number": (
                    response_a.json["context_claim_number"]
                ),
            },
        )

    assert response_b.status_code == 200
    assert response_b.json["success"] is True

    assert mock_customer_context.call_count == 2
    assert mock_customer_context.call_args_list[0].args == (10,)
    assert mock_customer_context.call_args_list[1].args == (25,)

    answer = response_b.json["answer"]

    assert "could not verify the previously selected claim" in answer.lower()
    assert customer_a_claim not in answer
    assert customer_b_claim not in answer
    assert "APPROVED" not in answer

    assert response_b.json["context_claim_number"] is None

@pytest.mark.parametrize(
    "invalid_claim_number",
    [
        123,
        ["CLM-2026-000001"],
        "X" * 65,
    ],
)
@patch("app.answer_claim_specific_question")
@patch("app.get_customer_chat_context")
def test_claim_specific_follow_up_rejects_invalid_previous_claim_number(
    mock_customer_context,
    mock_claim_specific,
    invalid_claim_number,
):
    customer_context = {
        "claims": [
            {
                "claim_number": "CLM-2026-000001",
                "status": "SUBMITTED",
                "status_history": [],
                "documents": [],
            }
        ],
        "policies": [],
    }

    mock_customer_context.return_value = customer_context
    mock_claim_specific.return_value = (
        "Please specify which claim you mean.",
        None,
    )

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "What happens next for this claim?",
            customer_id=10,
            extra_data={
                "previous_topic": "claim_status",
                "previous_claim_number": invalid_claim_number,
            },
        )

    assert response.status_code == 200
    assert response.json["success"] is True

    mock_customer_context.assert_called_once_with(10)
    mock_claim_specific.assert_called_once_with(
        customer_context,
        "What happens next for this claim?",
        None,
    )


@patch("app.answer_claim_specific_question")
@patch("app.get_customer_chat_context")
def test_claim_specific_route_switches_from_claim_a_to_claim_b(
    mock_customer_context,
    mock_claim_specific,
):
    claim_a = "CLM-2026-000001"
    claim_b = "CLM-2026-000002"

    customer_context = {
        "claims": [
            {
                "claim_number": claim_a,
                "status": "SUBMITTED",
                "status_history": [],
                "documents": [],
            },
            {
                "claim_number": claim_b,
                "status": "UNDER_REVIEW",
                "status_history": [],
                "documents": [],
            },
        ],
        "policies": [],
    }

    mock_customer_context.return_value = customer_context

    mock_claim_specific.side_effect = [
        ("Claim A is submitted.", claim_a),
        ("Claim B is under review.", claim_b),
        ("Claim B is still under review.", claim_b),
    ]

    with flask_app.test_client() as client:
        response_a = post_chat_message(
            client,
            f"What is the status of {claim_a}?",
            customer_id=10,
        )

        response_b = post_chat_message(
            client,
            f"What is the status of {claim_b}?",
            customer_id=10,
            extra_data={
                "previous_topic": "claim_status",
                "previous_claim_number": claim_a,
            },
        )

        response_follow_up = post_chat_message(
            client,
            "What happens next for this claim?",
            customer_id=10,
            extra_data={
                "previous_topic": "claim_status",
                "previous_claim_number": claim_b,
            },
        )

    assert response_a.status_code == 200
    assert response_a.json["context_claim_number"] == claim_a

    assert response_b.status_code == 200
    assert response_b.json["context_claim_number"] == claim_b

    assert response_follow_up.status_code == 200
    assert response_follow_up.json["context_claim_number"] == claim_b

    assert mock_customer_context.call_count == 3
    assert mock_claim_specific.call_count == 3

    assert mock_claim_specific.call_args_list[0][0][2] is None
    assert mock_claim_specific.call_args_list[1][0][2] == claim_a
    assert mock_claim_specific.call_args_list[2][0][2] == claim_b


@pytest.mark.parametrize(
    "invalid_topic",
    [
        [],
        {},
        123,
        None,
        "unsupported_topic",
    ],
)
@patch("app.get_customer_chat_context")
@patch("app.generate_chat_response")
@patch("app.get_trusted_knowledge")
def test_invalid_previous_topic_is_safely_ignored(
    mock_knowledge,
    mock_generate,
    mock_customer_context,
    invalid_topic,
):
    mock_knowledge.return_value = "Trusted FAQ."
    mock_generate.return_value = "Hello! How can I help?"

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "Hello",
            customer_id=10,
            extra_data={
                "previous_topic": invalid_topic,
            },
        )

    assert response.status_code == 200
    assert response.json["success"] is True
    assert response.json["answer"] == "Hello! How can I help?"
    assert response.json["context_topic"] == "general_faq"

    mock_knowledge.assert_called_once_with("Hello")
    mock_generate.assert_called_once_with(
        "Hello",
        trusted_knowledge="Trusted FAQ.",
        customer_context=None,
    )
    mock_customer_context.assert_not_called()


@patch("app.answer_claim_specific_question")
@patch("app.get_customer_chat_context")
def test_request_cannot_override_authenticated_customer_id(
    mock_customer_context,
    mock_claim_specific,
):
    customer_context = {
        "claims": [
            {
                "claim_number": "CLM-2026-000001",
                "status": "SUBMITTED",
                "status_history": [],
                "documents": [],
            }
        ],
        "policies": [],
    }

    mock_customer_context.return_value = customer_context
    mock_claim_specific.return_value = (
        "Your claim has been submitted.",
        "CLM-2026-000001",
    )

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "What is my claim status?",
            customer_id=10,
            extra_data={
                "customer_id": 999,
            },
        )

    assert response.status_code == 200
    assert response.json["success"] is True

    # The authenticated session identity must be used.
    mock_customer_context.assert_called_once_with(10)

    # The request must not be able to select another customer's records.
    mock_claim_specific.assert_called_once_with(
        customer_context,
        "What is my claim status?",
        None,
    )


@patch("app.answer_claim_specific_question")
@patch("app.get_customer_chat_context")
def test_route_does_not_reveal_another_customers_direct_claim_number(
    mock_customer_context,
    mock_claim_specific,
):
    customer_context = {
        "claims": [
            {
                "claim_number": "CLM-CUSTOMER-A",
                "status": "SUBMITTED",
                "status_history": [],
                "documents": [],
            }
        ],
        "policies": [],
    }

    mock_customer_context.return_value = customer_context
    mock_claim_specific.return_value = (
        "I could not find that claim number in your records.",
        None,
    )

    with flask_app.test_client() as client:
        response = post_chat_message(
            client,
            "Show me CLM-CUSTOMER-B",
            customer_id=10,
        )

    assert response.status_code == 200
    assert response.json["success"] is True

    answer = response.json["answer"]

    assert "could not find that claim number" in answer.lower()
    assert "CLM-CUSTOMER-B" not in answer
    assert "APPROVED" not in answer

    mock_customer_context.assert_called_once_with(10)
    mock_claim_specific.assert_called_once_with(
        customer_context,
        "Show me CLM-CUSTOMER-B",
        None,
    )

    assert response.json["context_claim_number"] is None

@pytest.mark.parametrize(
    "message",
    [
        "Show me a summary of my latest claim.",
        "What is my most recent claim?",
        "Show my newest claim.",
        "Show me my latest claims.",
        "Give me a summary of my most recent claims.",
    ],
)
def test_latest_claim_requests_are_classified_as_customer_record_requests(
    message,
):
    assert _customer_is_asking_about_own_records(message) is True


def test_general_fnol_question_is_not_classified_as_customer_record_request():
    assert _customer_is_asking_about_own_records(
        "What does FNOL mean?"
    ) is False