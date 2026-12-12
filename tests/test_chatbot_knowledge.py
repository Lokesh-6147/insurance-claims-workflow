import pytest

from services.chatbot_knowledge import get_trusted_knowledge


def test_retrieves_fnol_definition():
    result = get_trusted_knowledge("What does FNOL mean?")

    assert "First Notice of Loss" in result


def test_retrieves_claim_status_information():
    result = get_trusted_knowledge("What is claim status?")

    assert "UNDER_REVIEW" in result
    assert "SETTLEMENT_PENDING" in result
    assert "APPROVAL_PENDING" in result
    assert "ASSESSMENT_PENDING" in result
    assert "APPROVED" in result
    assert "REJECTED" in result
    assert "SETTLED" in result


def test_retrieves_document_information():
    result = get_trusted_knowledge("What documents are required?")

    assert "photographs" in result
    assert "repair estimates" in result


def test_retrieves_claim_tracking_information():
    result = get_trusted_knowledge("How can I track claim progress?")

    assert "My Claims section" in result


def test_retrieves_multiple_relevant_faqs():
    result = get_trusted_knowledge(
        "What is FNOL and how can I track claim progress?"
    )

    assert "First Notice of Loss" in result
    assert "My Claims section" in result


def test_returns_empty_for_unrelated_question():
    result = get_trusted_knowledge("What is the weather today?")

    assert result == ""


@pytest.mark.parametrize("message", ["", "   ", None, 123])
def test_handles_empty_or_invalid_messages(message):
    result = get_trusted_knowledge(message)

    assert result == ""
@pytest.mark.parametrize(
    "question, expected_text",
    [
        ("What does under review mean?", "UNDER_REVIEW"),
        ("What does approval pending mean?", "APPROVAL_PENDING"),
        ("What does paid mean?", "PAID"),
        ("What does settled mean?", "SETTLED"),
        ("What happens after approval?", "SETTLEMENT_PENDING"),
    ],
)
def test_retrieves_detailed_claim_status_information(
    question,
    expected_text,
):
    result = get_trusted_knowledge(question)

    assert expected_text in result


def test_explains_paid_is_payment_status_not_claim_status():
    result = get_trusted_knowledge("What does paid mean?")

    assert "not a separate claim status" in result
    assert "SETTLED" in result


def test_explains_approval_does_not_guarantee_payment():
    result = get_trusted_knowledge("What is claim status?")

    assert "does not necessarily mean payment has" in result
@pytest.mark.parametrize(
    "question, expected_text, unexpected_text",
    [
        (
            "What does under review mean?",
            "UNDER_REVIEW means your claim needs further review",
            "ASSESSMENT_PENDING",
        ),
        (
            "What does approval pending mean?",
            "a final approval decision is awaited",
            "SETTLEMENT_PENDING",
        ),
                (
            "What does paid mean?",
            "The corresponding claim status is SETTLED",
            "UNDER_REVIEW",
        ),
        (
            "What does settled mean?",
            "payment has been successfully recorded",
            "UNDER_REVIEW",
        ),
        (
            "What happens after approval?",
            "The claim then moves to SETTLEMENT_PENDING",
            "APPROVED_PENDING",
        ),
    ],
)
def test_returns_concise_answer_for_specific_claim_status_questions(
    question,
    expected_text,
    unexpected_text,
):
    result = get_trusted_knowledge(question)

    assert expected_text in result
    assert unexpected_text not in result


def test_general_claim_status_question_returns_complete_faq():
    result = get_trusted_knowledge("What is claim status?")

    assert "SUBMITTED" in result
    assert "UNDER_REVIEW" in result
    assert "APPROVAL_PENDING" in result
    assert "SETTLEMENT_PENDING" in result
    assert "SETTLED" in result
def test_explains_closed_claim_status():
    result = get_trusted_knowledge(
        "What does closed mean?"
    )

    assert "CLOSED" in result
    assert "staff member" in result
    assert "settlement payment was completed" in result
    assert "Only settled claims" in result


def test_general_claim_status_includes_closed():
    result = get_trusted_knowledge(
        "What is claim status?"
    )

    assert "CLOSED" in result
    assert "Only settled claims with completed payment can be closed" in result


@pytest.mark.parametrize(
    "status",
    [
        "SUBMITTED",
        "UNDER_REVIEW",
        "ASSESSMENT_PENDING",
        "DOCUMENTS_PENDING",
        "APPROVAL_PENDING",
        "APPROVED",
        "REJECTED",
        "SETTLEMENT_PENDING",
        "SETTLED",
        "CLOSED",
    ],
)
def test_retrieves_claim_status_by_exact_status_code(status):
    result = get_trusted_knowledge(
        f"What does {status} mean?"
    )

    assert result.startswith("claim_status:")
    assert status in result
@pytest.mark.parametrize(
    "question",
    [
        "I paid my insurance premium yesterday.",
        "What is the weather today?",
        "Tell me a joke about documents.",
    ],
)
def test_unrelated_questions_do_not_match_claim_status_or_documents(
    question,
):
    result = get_trusted_knowledge(question)

    assert result == ""
