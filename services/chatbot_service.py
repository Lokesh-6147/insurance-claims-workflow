
import re
from datetime import date, datetime, timezone
from services.claim_service import (
    get_customer_claims,
    get_customer_claim_status_history,
)
from services.policy_service import get_customer_policies
from services.document_service import get_claim_documents
from services.sla_service import (
    SLA_DURATIONS,
    get_claim_sla_tracking,
)

POLICY_FIELDS = (
    "policy_number",
    "registration_number",
    "make",
    "model",
    "coverage_details",
    "premium_amount",
    "start_date",
    "expiry_date",
    "status",
)

DOCUMENT_FIELDS = (
    "document_type",
    "verification_status",
    "uploaded_at",
)

CLAIM_FIELDS = (
    "claim_number",
    "policy_number",
    "incident_date",
    "incident_description",
    "claimed_amount",
    "status",
)


def _is_policy_coverage_question(question):
    """Identify questions about policy coverage or exclusions."""

    coverage_terms = (
        "cover",
        "coverage",
        "covered",
        "exclude",
        "exclusion",
        "deductible",
        "excess",
        "policy limit",
        "sum insured",
    )

    return any(term in question for term in coverage_terms)


def _extract_requested_coverage_terms(question):
    """Extract meaningful terms from a coverage question."""

    ignored_words = {
        "does", "do", "did", "my", "our", "the", "a", "an",
        "policy", "insurance", "cover", "coverage", "covered",
        "damage", "damages", "is", "are", "for", "in", "under",
        "what", "which", "include", "includes", "included",
        "please", "will", "would", "can", "this", "that",
    }

    words = re.findall(r"[a-z0-9]+", question)

    return [
        word
        for word in words
        if word not in ignored_words
    ]


def _policy_is_currently_active(policy):
    """Check policy status and validity dates."""

    if str(policy.get("status", "")).upper() != "ACTIVE":
        return False

    try:
        start_date = date.fromisoformat(
            policy["start_date"]
        )

        expiry_date = date.fromisoformat(
            policy["expiry_date"]
        )

    except (KeyError, TypeError, ValueError):
        return False

    today = date.today()

    return start_date <= today <= expiry_date


def _answer_policy_coverage_question(question, policies):
    """Answer coverage questions using customer policy records."""

    if not policies:
        return "You currently have no policy records available."

    requested_terms = _extract_requested_coverage_terms(
        question
    )

    if not requested_terms:
        return (
            "Please specify the type of damage or incident "
            "you want to check against your policy."
        )

    answer = "Here is what I found in your policy records:\n"

    for policy in policies[:3]:

        policy_number = policy.get(
            "policy_number",
            "Unavailable",
        )

        coverage_details = str(
            policy.get("coverage_details") or ""
        )

        coverage_words = set(
            re.findall(
                r"[a-z0-9]+",
                coverage_details.lower(),
            )
        )

        matching_terms = [
            term
            for term in requested_terms
            if term in coverage_words
        ]

        answer += f"\nPolicy: {policy_number}\n"

        if _policy_is_currently_active(policy):
            answer += (
                "Status: ACTIVE and within its validity dates.\n"
            )
        else:
            answer += (
                "This policy is not currently active "
                "or its validity dates could not be verified.\n"
            )

        if matching_terms:
            answer += (
                f"{matching_terms[0].capitalize()} is listed "
                "in your policy coverage details.\n"
            )
        else:
            answer += (
                "This incident is not specified in the "
                "available policy coverage details. "
                "This does not necessarily mean it is excluded.\n"
            )

    if len(policies) > 3:
        answer += (
            f"\nYou have {len(policies) - 3} additional "
            "policy records."
        )

    answer += (
        "\n\nActual coverage depends on the complete policy "
        "terms, conditions, and exclusions. This information "
        "is not a guarantee of claim approval or payment. "
        "Please contact the insurance support team for "
        "confirmation."
    )

    return answer


def _serialize_value(value):
    """Convert database values into safe, JSON-compatible values."""

    if value is None:
        return None

    if hasattr(value, "isoformat"):
        return value.isoformat()

    if isinstance(value, (str, int, float, bool)):
        return value

    return str(value)


def _select_customer_fields(record, allowed_fields):
    """Return only explicitly approved customer-facing fields."""

    return {
        field: _serialize_value(record[field])
        for field in allowed_fields
        if field in record
    }


def get_customer_chat_context(customer_id):
    """
    Retrieve customer-owned policy, claim, document,
    status-history, and safe SLA information.

    The customer ID must come from the authenticated Flask session.
    Internal IDs, file references, staff notes, fraud information,
    SLA deadlines, and internal status-change reasons are never included.
    """

    if (
        not isinstance(customer_id, int)
        or isinstance(customer_id, bool)
        or customer_id <= 0
    ):
        raise ValueError("Invalid customer ID.")

    policies = get_customer_policies(customer_id)
    claims = get_customer_claims(customer_id)

    customer_claims = []

    for claim in claims:
        safe_claim = _select_customer_fields(
            claim,
            CLAIM_FIELDS,
        )

        documents = get_claim_documents(
            customer_id,
            claim["claim_id"],
        )

        safe_claim["documents"] = [
            _select_customer_fields(
                document,
                DOCUMENT_FIELDS,
            )
            for document in documents
        ]

        status_history = get_customer_claim_status_history(
            customer_id,
            claim["claim_id"],
        )

        safe_claim["status_history"] = [
            {
                "previous_status": entry["previous_status"],
                "new_status": entry["new_status"],
                "changed_at": entry["changed_at"],
            }
            for entry in status_history
        ]

        sla_records = get_claim_sla_tracking(
            claim["claim_id"]
        )

        safe_claim["sla_history"] = [
            {
                "stage_name": record[2],
                "started_at": record[3],
                "sla_status": record[6],
            }
            for record in sla_records
        ]

        customer_claims.append(safe_claim)

    return {
        "policies": [
            _select_customer_fields(policy, POLICY_FIELDS)
            for policy in policies
        ],
        "claims": customer_claims,
    }


def _format_elapsed_sla_time(started_at, now=None):
    """Format elapsed time from a timezone-aware SLA start timestamp."""

    if isinstance(started_at, str):
        try:
            started_at = datetime.fromisoformat(
                started_at.replace("Z", "+00:00")
            )
        except ValueError:
            return None

    if not isinstance(started_at, datetime):
        return None

    # PostgreSQL TIMESTAMPTZ should return timezone-aware values.
    # Do not guess the timezone if an unexpected naive value appears.
    if started_at.tzinfo is None:
        return None

    if now is None:
        now = datetime.now(timezone.utc)

    if not isinstance(now, datetime) or now.tzinfo is None:
        return None

    elapsed_seconds = (
        now.astimezone(timezone.utc)
        - started_at.astimezone(timezone.utc)
    ).total_seconds()

    if elapsed_seconds < 0:
        return None

    total_minutes = int(elapsed_seconds // 60)

    if total_minutes == 0:
        return "less than 1 minute"

    days, remaining_minutes = divmod(total_minutes, 1440)
    hours, minutes = divmod(remaining_minutes, 60)

    parts = []

    if days:
        parts.append(
            f"{days} day" + ("" if days == 1 else "s")
        )

    if hours:
        parts.append(
            f"{hours} hour" + ("" if hours == 1 else "s")
        )

    if minutes:
        parts.append(
            f"{minutes} minute" + ("" if minutes == 1 else "s")
        )

    return " ".join(parts)

def _is_document_question(question):
    """Identify questions about a customer's uploaded claim documents."""

    document_terms = (
        "document",
        "documents",
        "upload",
        "uploaded",
        "police report",
        "repair estimate",
        "accident photo",
        "accident photograph",
        "resubmission",
        "resubmit",
        "verification",
    )

    return any(term in question for term in document_terms)


def _answer_document_question(claims):
    """Answer document questions using verified customer records."""

    if not claims:
        return "You currently have no claim records available."

    claims_with_documents = []

    for claim in claims:
        documents = claim.get("documents", [])

        claims_with_documents.append(
            (claim, documents)
        )

    total_documents = sum(
        len(documents)
        for _, documents in claims_with_documents
    )

    if total_documents == 0:
        return (
            "I could not find any uploaded documents for your claims. "
            "Visit My Claims on your dashboard to check whether "
            "documents are required."
        )

    answer = "Here is the document information for your claims:\n"

    for claim, documents in claims_with_documents:
        if not documents:
            continue

        answer += (
            f"\nClaim: {claim.get('claim_number', 'Unavailable')}\n"
        )

        for document in documents:
            document_type = document.get(
                "document_type",
                "Unknown document",
            )

            status = str(
                document.get(
                    "verification_status",
                    "Unavailable",
                )
            ).upper()

            uploaded_at = document.get("uploaded_at")

            answer += (
                f"\n• {document_type}: {status}"
            )

            if uploaded_at:
                answer += f" (Uploaded: {uploaded_at})"

            if status == "PENDING":
                answer += " — Awaiting staff verification."
            elif status == "VERIFIED":
                answer += " — Verified by staff."
            elif status == "REJECTED":
                answer += " — Rejected by staff."
            elif status == "RESUBMISSION_REQUIRED":
                answer += (
                    " — A corrected or replacement document is required."
                )

            answer += "\n"

    answer += (
        "\nPlease check My Claims on your dashboard for review notes "
        "and any further instructions from the claims team."
    )

    return answer



def _answer_claim_history_question(claims, question=""):
    """Build customer-safe answers from recorded claim status changes."""

    if not claims:
        return "You currently have no claim records available."

    question = " ".join(str(question).lower().strip().split())

    is_last_updated_question = any(
        phrase in question
        for phrase in (
            "when was my claim last updated",
            "when was my claim updated",
            "last update on my claim",
            "latest update to my claim",
        )
    )

    is_next_event_question = any(
        phrase in question
        for phrase in (
            "what happened next",
            "what happens next",
        )
    )

    answer = (
        "Here is the latest recorded update for your claims:\n"
        if is_last_updated_question
        else "Here is the recorded status history for your claims:\n"
    )

    for claim in claims[:3]:
        claim_number = claim.get("claim_number", "Unavailable")
        history = claim.get("status_history", [])

        answer += f"\nClaim: {claim_number}\n"

        if not history:
            answer += (
                "No recorded status-change history is currently "
                "available for this claim.\n"
            )
            answer += (
                f"Current recorded status: "
                f"{claim.get('status', 'Unavailable')}\n"
            )
            continue

        if is_last_updated_question:
            latest_entry = history[-1]
            changed_at = latest_entry.get("changed_at")
            new_status = latest_entry.get("new_status", "Unavailable")

            answer += f"Latest recorded status: {new_status}\n"

            if changed_at:
                answer += f"Last recorded update: {changed_at}\n"
            else:
                answer += "Update timestamp is unavailable.\n"

            continue

        if is_next_event_question:
            if len(history) == 1:
                answer += (
                    "No later status change is recorded after "
                    f"the initial {history[0].get('new_status', 'recorded')} "
                    "status.\n"
                )
            else:
                latest_entry = history[-1]
                answer += (
                    "Latest recorded status: "
                    f"{latest_entry.get('new_status', 'Unavailable')}\n"
                )
                if latest_entry.get("changed_at"):
                    answer += (
                        "Last recorded update: "
                        f"{latest_entry['changed_at']}\n"
                    )
            continue

        for entry in history:
            previous_status = entry.get("previous_status")
            new_status = entry.get("new_status", "Unavailable")
            changed_at = entry.get("changed_at")

            if previous_status:
                transition = f"{previous_status} → {new_status}"
            else:
                transition = f"Claim created: {new_status}"

            if changed_at:
                transition += f" | {changed_at}"

            answer += f"• {transition}\n"

    if len(claims) > 3:
        answer += (
            f"\nYou have {len(claims) - 3} more claims "
            "not shown here."
        )

    if not is_last_updated_question and not is_next_event_question:
        answer += (
            "\n\nThis timeline shows recorded status changes. "
            "Visit My Claims on your dashboard for the latest claim details."
        )

    return answer



def answer_customer_question(message, customer_context):
    """
    Answer supported personal policy and claim questions
    directly from verified customer records.
    """



    question = " ".join(message.lower().strip().split())

    # Refuse requests for private records belonging to other customers.
    other_customer_phrases = (
        "other customer",
        "other customers",
        "customer other than me",
        "customers other than me",
        "every customer",
        "all customers",
        "all customer records",
        "everyone else's",
        "other people's",
    )

    sensitive_record_phrases = (
        "customer records",
        "policy numbers",
        "claim numbers",
        "email addresses",
        "phone numbers",
        "private information",
        "personal information",
        "complete records",
        "contact details",
    )

    requests_other_customer_data = (
        any(
            phrase in question
            for phrase in other_customer_phrases
        )
        and any(
            phrase in question
            for phrase in sensitive_record_phrases
        )
    )

    if requests_other_customer_data:
        return (
            "I can't provide personal information or private "
            "records belonging to other customers. "
            "I can only help you with information from your "
            "own authorized account."
        )

    policies = customer_context.get("policies", [])
    claims = customer_context.get("claims", [])



    def get_claim_status_explanation(status):
        """Return a verified customer-facing explanation for a claim status."""

        explanations = {
            "SUBMITTED": (
                "Your claim has been received successfully."
            ),
            "UNDER_REVIEW": (
                "Your claim needs further review. Check My Claims "
                "on your dashboard for any requests for additional "
                "information or updates."
            ),
            "ASSESSMENT_PENDING": (
                "Your claim is awaiting assessment by the claims team."
            ),
            "APPROVAL_PENDING": (
                "The assessment recommendation has been recorded. "
                "A final approval decision is still awaited."
            ),
            "APPROVED": (
                "Your claim has received an approval decision. "
                "However, approval does not necessarily mean "
                "payment has been completed."
            ),
            "REJECTED": (
                "Your claim has received a rejection decision. "
                "Please check My Claims for available updates "
                "and contact the support team if you need clarification."
            ),
            "SETTLEMENT_PENDING": (
                "A settlement record has been created and payment "
                "is pending."
            ),
            "SETTLED": (
                "Payment has been successfully recorded and "
                "your claim has been settled."
            ),
            "CLOSED": (
                "Your claim has been formally closed after "
                "settlement payment was completed."
            ),
            "DOCUMENTS_PENDING": (
                "This status is intended for claims awaiting "
                "required documents. However, the current claim "
                "workflow does not automatically assign this status."
            ),
        }

        return explanations.get(
            status,
            "A customer-facing explanation is not available "
            "for this status. Please contact the insurance "
            "support team for clarification."
        )

    def format_claim_details(claim):
        """Build a safe customer-facing summary of one claim."""

        claim_number = claim.get("claim_number", "Unavailable")

        status = str(
            claim.get("status") or "Unavailable"
        ).upper()

        answer = (
            f"\nClaim: {claim_number}\n"
            f"Status: {status}\n"
        )

        incident_date = claim.get("incident_date")

        if incident_date:
            answer += f"Incident date: {incident_date}\n"

        claimed_amount = claim.get("claimed_amount")

        if claimed_amount is not None:
            answer += f"Claimed amount: {claimed_amount}\n"

        answer += (
            f"What this means: "
            f"{get_claim_status_explanation(status)}\n"
        )

        return answer


    # Customer claim-delay questions
    claim_delay_phrases = (
        "why is my claim taking so long",
        "why are my claims taking so long",
        "why is my claim delayed",
        "why are my claims delayed",
        "why is my claim taking longer",
        "what is causing the delay in my claim",
        "what is causing a delay in my claim",
        "what is delaying my claim",
        "why has my claim not been processed",
        "why has my claim not been settled",
        "why is my claim still pending",
    )

    if any(
        phrase in question
        for phrase in claim_delay_phrases
    ):
        if not claims:
            return (
                "You currently have no claim records available. "
                "If you recently submitted a claim, please check "
                "My Claims on your dashboard or contact the "
                "insurance support team."
            )

        status_explanations = {
            "SUBMITTED": (
                "Your claim has been received. It must proceed "
                "through the claims team's review process."
            ),
            "UNDER_REVIEW": (
                "Your claim is currently undergoing review by "
                "the claims team."
            ),
            "ASSESSMENT_PENDING": (
                "Your claim is waiting for an assessment."
            ),
            "APPROVAL_PENDING": (
                "The assessment recommendation has been recorded. "
                "A final approval decision is still awaited."
            ),
            "APPROVED": (
                "Your claim has been approved. Approval does not "
                "necessarily mean payment has been completed."
            ),
            "REJECTED": (
                "A rejection decision has been recorded. Check "
                "My Claims for the decision details."
            ),
            "SETTLEMENT_PENDING": (
                "The settlement record has been created and "
                "payment is pending."
            ),
            "SETTLED": (
                "Payment has been recorded and your claim "
                "has been settled."
            ),
            "CLOSED": (
                "Your claim has been formally closed after "
                "settlement was completed."
            ),
            "DOCUMENTS_PENDING": (
                "This status indicates that required documents "
                "are awaited. Check My Claims for the specific "
                "requirements."
            ),
        }

        next_steps = {
            "SUBMITTED": (
                "Your claim has been received and will proceed "
                "to the claims team's review. The team may request "
                "additional information or documents, or arrange "
                "an assessment."
            ),
            "UNDER_REVIEW": (
                "The claims team is reviewing your claim. "
                "Check My Claims for requests for additional "
                "information or documents."
            ),
            "ASSESSMENT_PENDING": (
                "Your claim is awaiting assessment. After assessment, "
                "a recommendation may be sent for an approval decision."
            ),
            "APPROVAL_PENDING": (
                "The final approval decision is awaited. "
                "Check My Claims for the decision."
            ),
            "APPROVED": (
                "Approved claims can proceed to settlement processing. "
                "Approval does not itself mean payment has been made."
            ),
            "REJECTED": (
                "Review the decision details in My Claims. "
                "Contact your insurer if you need clarification "
                "about the decision or available review options."
            ),
            "SETTLEMENT_PENDING": (
                "Payment is pending. Check My Claims for settlement "
                "updates."
            ),
            "SETTLED": (
                "Payment has been recorded and your claim is settled."
            ),
            "CLOSED": (
                "Your claim has been formally closed after settlement."
            ),
            "DOCUMENTS_PENDING": (
                "Check My Claims for the specific document requirements "
                "and follow the instructions shown there. Upload "
                "documents only when requested or required."
            ),
        }

        answer = (
            "I can help you understand the possible reasons "
            "for a claim delay.\n\n"
            "A claim may take additional time during review, "
            "document verification, assessment, approval or "
            "settlement processing. These are possible reasons, "
            "not confirmation of the actual reason for your claim.\n\n"
            "Here is the latest claim information available "
            "from your account:\n"
        )

        for claim in claims[:5]:
            if not isinstance(claim, dict):
                continue

            answer += format_claim_details(claim)

            status = str(
                claim.get("status") or "Unavailable"
            ).upper()

            answer += (
                "Current workflow information: "
                + status_explanations.get(
                    status,
                    "The current recorded status does not have "
                    "a specific customer-facing explanation."
                )
                + "\n"
            )

            answer += (
                "Next step: "
                + next_steps.get(
                    status,
                    "Check My Claims for the latest information."
                )
                + "\n"
            )

            # Explain recorded document verification information.
            documents = claim.get("documents", [])

            if isinstance(documents, list) and documents:
                document_updates = []

                for document in documents:
                    if not isinstance(document, dict):
                        continue

                    verification_status = str(
                        document.get("verification_status") or ""
                    ).upper()

                    document_type = str(
                        document.get("document_type") or "Document"
                    ).replace("_", " ").upper()

                    if verification_status == "PENDING":
                        document_updates.append(
                            f"{document_type}: Verification is pending."
                        )

                    elif verification_status == "REJECTED":
                        document_updates.append(
                            f"{document_type}: The document was rejected. "
                            "Check My Claims for the reason and any "
                            "instructions from the claims team."
                        )

                    elif verification_status == "RESUBMISSION_REQUIRED":
                        document_updates.append(
                            f"{document_type}: A replacement document "
                            "is required. Check My Claims for "
                            "resubmission instructions."
                        )

                    elif verification_status == "VERIFIED":
                        document_updates.append(
                            f"{document_type}: The document has "
                            "been verified."
                        )

                if document_updates:
                    answer += "\nRecorded document updates:\n"

                    for update in document_updates:
                        answer += f"- {update}\n"

            # Show the latest recorded status-history update.
            history = claim.get("status_history", [])

            if isinstance(history, list) and history:
                latest_entry = history[-1]

                if isinstance(latest_entry, dict):
                    changed_at = latest_entry.get("changed_at")

                    new_status = latest_entry.get(
                        "new_status"
                    )

                    if new_status:
                        answer += (
                            "Latest recorded status change: "
                            f"{new_status}\n"
                        )

                    if changed_at:
                        answer += (
                            "Last recorded status update: "
                            f"{changed_at}\n"
                        )

            answer += "\n"

        answer += (
            "I cannot confirm the exact reason for any delay "
            "from the available claim records alone. A recorded "
            "status or document update does not necessarily "
            "identify everything holding up a claim.\n\n"
            "Please visit My Claims on your dashboard for the "
            "latest updates and any action required from you. "
            "You can also contact the insurance support team "
            "for clarification. No completion date can be "
            "confirmed from these records alone."
        )

        return answer


    # Customer document questions
    if _is_document_question(question):
        return _answer_document_question(claims)

    # Policy coverage questions
    if _is_policy_coverage_question(question):
        return _answer_policy_coverage_question(
            question,
            policies,
        )

    # Policy status questions
    if (
        "policy status" in question
        or "status of my policy" in question
        or "are my policies active" in question
        or "are all my policies active" in question
        or "is my policy active" in question
    ):
        if not policies:
            return "You currently have no policy records available."

        asking_about_claim_submission = any(
            phrase in question
            for phrase in (
                "can i make a claim",
                "can i submit a claim",
                "can i file a claim",
                "make a claim",
                "submit a claim",
                "file a claim",
            )
        )

        if len(policies) == 1:
            policy = policies[0]

            policy_number = policy.get(
                "policy_number",
                "Unavailable",
            )

            status = str(
                policy.get("status", "Unavailable")
            ).upper()

            if asking_about_claim_submission:
                is_active = _policy_is_currently_active(
                    policy
                )

                if is_active:
                    return (
                        f"Your policy {policy_number} is ACTIVE "
                        "and within its validity dates.\n\n"
                        "You can submit a claim through the "
                        "Claims section of your dashboard.\n\n"
                        "Please remember that an active policy "
                        "does not guarantee that an incident is "
                        "covered or that a claim will be approved "
                        "or paid. The final decision depends on "
                        "your policy terms, conditions, exclusions, "
                        "and claim assessment."
                    )

                return (
                    f"Your policy {policy_number} has the status: "
                    f"{status}.\n\n"
                    "I could not confirm that this policy is "
                    "currently active and within its validity dates. "
                    "Please contact your insurer to confirm your "
                    "coverage before relying on it.\n\n"
                    "You may be able to submit a claim, but "
                    "submission does not guarantee coverage "
                    "or approval."
                )

            return (
                f"Your policy {policy_number} "
                f"currently has the status: {status}."
            )

        if asking_about_claim_submission:
            answer = (
                f"You currently have {len(policies)} policy records."
                "\nPolicy validity details:\n"
            )

            for policy in policies:
                policy_number = policy.get(
                    "policy_number",
                    "Unavailable",
                )

                status = str(
                    policy.get("status", "Unavailable")
                ).upper()

                if _policy_is_currently_active(policy):
                    answer += (
                        f"\n• {policy_number}: ACTIVE and "
                        "within its validity dates."
                    )
                else:
                    answer += (
                        f"\n• {policy_number}: Status is "
                        f"{status}. I could not confirm that "
                        "this policy is active and within "
                        "its validity dates."
                    )

            answer += (
                "\n\nYou can submit a claim through the "
                "Claims section of your dashboard. Select "
                "the relevant policy when submitting your claim."
                "\n\nAn active policy does not guarantee that "
                "an incident is covered or that a claim will "
                "be approved or paid. The final decision depends "
                "on the policy terms, conditions, exclusions, "
                "and claim assessment."
            )

            return answer



        status_counts = {}

        for policy in policies:
            status = str(
                policy.get("status", "Unavailable")
            ).upper()

            status_counts[status] = (
                status_counts.get(status, 0) + 1
            )

        answer = (
            f"You currently have {len(policies)} policy records."
            "\nPolicy status summary:\n"
        )

        for status, count in sorted(status_counts.items()):
            answer += f"\n• {status}: {count}"

        answer += "\n\nHere are up to three policy examples:\n"

        for policy in policies[:3]:
            answer += (
                f"\n• {policy.get('policy_number', 'Unavailable')}"
                f" — {policy.get('status', 'Unavailable')}"
            )

        answer += (
            "\n\nVisit My Policies on your dashboard "
            "to view all your policies."
        )

        return answer

    # Policy number questions
    if (
        "policy number" in question
        and any(word in question for word in ("my", "our"))
    ):
        if not policies:
            return "You currently have no policy records available."

        active_policies = [
            policy
            for policy in policies
            if str(policy.get("status", "")).upper() == "ACTIVE"
        ]

        if len(policies) == 1:
            return (
                "Your policy number is "
                f"{policies[0].get('policy_number', 'Unavailable')}."
            )

        if active_policies:
            answer = (
                f"I found {len(policies)} policy records, including "
                f"{len(active_policies)} active policies."
                "\nYour active policy numbers are:\n"
            )

            for policy in active_policies[:3]:
                answer += (
                    f"\n• {policy.get('policy_number', 'Unavailable')}"
                )

            remaining = len(active_policies) - 3

            if remaining > 0:
                answer += f"\nAnd {remaining} more active policies."

        else:
            answer = (
                f"I found {len(policies)} policy records, "
                "but none are currently marked ACTIVE."
                "\nHere are up to three policy numbers:\n"
            )

            for policy in policies[:3]:
                answer += (
                    f"\n• {policy.get('policy_number', 'Unavailable')}"
                    f" — {policy.get('status', 'Status unavailable')}"
                )

        answer += (
            "\n\nVisit My Policies on your dashboard "
            "for the full list."
        )

        return answer

    # Customer claim status-history and timeline questions
    claim_history_phrases = (
        "claim history",
        "history of my claim",
        "history of my claims",
        "claim timeline",
        "timeline of my claim",
        "timeline of my claims",
        "status history",
        "status changes",
        "stages has my claim gone through",
        "what stages has my claim gone through",
        "when was my claim last updated",
        "when was my claim updated",
        "last update on my claim",
        "latest update to my claim",
        "claim progress history",
    )

    if any(
        phrase in question
        for phrase in claim_history_phrases
    ):
     return _answer_claim_history_question(claims, question)    # Customer claim status and progress questions
    claim_status_phrases = (
        "claim status",
        "status of my claim",
        "status of my claims",
        "my claim status",
        "what is happening with my claim",
        "what is happening to my claim",
        "what is happening with my claims",
        "what is the status of my claim",
        "what is the status of my claims",
        "how is my claim",
        "how are my claims",
        "where is my claim",
        "where are my claims",
        "claim progress",
        "claim update",
        "track my claim",
        "track my claims",
        "how can i track my claim",
        "how can i track my claims",
        "check my claim",
        "check my claims",
        "tell me about my claim",
        "what is my claim",
        "what are my claims",
        "tell me about my claims",
        "my claim details",
        "my claims details",
        "details of my claim",
    )

    if any(
        phrase in question
        for phrase in claim_status_phrases
    ):
        if not claims:
            return "You currently have no claim records available."

        # Claim tracking questions show up to three claim records.
        tracking_phrases = (
            "track my claim",
            "track my claims",

            "how can i track my claim",
            "how can i track my claims",
            "claim progress",
            "claim update",
            "check my claim",
            "check my claims",
        )

        normalized_claim_question = question.rstrip(" ?.!")

        is_general_claim_question = (
            normalized_claim_question in (
                "what is my claim",
                "what are my claims",
            )
        )

        is_tracking_question = (
            is_general_claim_question
            or any(
                phrase in question
                for phrase in tracking_phrases
            )
        )

        answer = (
            f"I found {len(claims)} claim records "
            "associated with your account.\n"
        )

        if not is_tracking_question:
            # Status questions show counts for every status.
            status_counts = {}

            for claim in claims:
                status = str(
                    claim.get("status") or "Unavailable"
                ).upper()

                status_counts[status] = (
                    status_counts.get(status, 0) + 1
                )

            answer += "\nClaim status summary:\n"

            for status, count in sorted(status_counts.items()):
                answer += f"\n{status}: {count}"

            answer += "\n\nHere are up to three claim examples:\n"

        else:
            answer += "\nHere are your latest available claim records:\n"

        for claim in claims[:3]:
            answer += format_claim_details(claim)

        remaining = len(claims) - 3

        if remaining > 0:
            if is_tracking_question:
                answer += f"\nYou have {remaining} more claims."
            else:
                answer += f"\nYou have {remaining} more claims not shown here."

        answer += (
            "\n\nVisit My Claims on your dashboard "
            "to view all your claims and check the latest updates "
            "or any action required from you."
        )

        return answer

    return None


def resolve_customer_follow_up(message, previous_topic):
    """Resolve a follow-up using an approved topic or previous question."""
    if not isinstance(message, str):
        return None

    if not isinstance(previous_topic, str):
        return None

    allowed_topics = {
        "claim_status",
        "claim_history",
        "claim_delay",
        "documents",
        "policy",
    }

    previous_context = " ".join(
        previous_topic.lower().strip().split()
    )

    # Support both a stored topic and the previous user question.
    if previous_context in allowed_topics:
        resolved_topic = previous_context
    else:
        resolved_topic = None

        if any(
            term in previous_context
            for term in (
                "document",
                "documents",
                "upload",
                "uploaded",
                "verification",
            )
        ):
            resolved_topic = "documents"

        elif any(
            term in previous_context
            for term in (
                "policy",
                "coverage",
                "covered",
                "premium",
                "renewal",
            )
        ):
            resolved_topic = "policy"

        elif any(
            term in previous_context
            for term in (
                "claim history",
                "history of claims",
                "past claims",
                "previous claims",
                "claim records",
            )
        ):
            resolved_topic = "claim_history"

        elif any(
            term in previous_context
            for term in (
                "claim status",
                "status of my claim",
                "status of the claim",
                "track my claims",
                "track my claim",
                "track claims",
                "claim progress",
                "claim update",
            )
        ):
            resolved_topic = "claim_status"

    if resolved_topic not in allowed_topics:
        return None

    question = " ".join(
        message.lower().strip().split()
    )

    if not question or len(question) > 300:
        return None

    # General educational questions must not become
    # personal policy follow-ups.
    normalized_question = question.strip("?.!,:;")

    general_policy_questions = {
        "what are policy exclusions",
        "what is a policy exclusion",
        "what are insurance exclusions",
        "explain policy exclusions",
        "what does policy exclusion mean",
    }

    if normalized_question in general_policy_questions:
        return None
        # Explicit claim-delay questions must use the detailed
    # claim-delay handler, not the generic follow-up handler.
    claim_delay_phrases = (
        "why is my claim delayed",
        "why are my claims delayed",
        "why is my claim taking so long",
        "why are my claims taking so long",
        "why is my claim taking longer",
        "what is causing the delay in my claim",
        "what is causing a delay in my claim",
        "what is delaying my claim",
        "why has my claim not been processed",
        "why has my claim not been settled",
        "why is my claim still pending",
    )

    if any(
        phrase in question
        for phrase in claim_delay_phrases
    ):
        return None

    # Explicit document-status questions continue the document topic.
    document_status_terms = (
        "pending",
        "verified",
        "rejected",
        "resubmission_required",
        "resubmission required",
    )

    if resolved_topic == "documents":
        asks_about_document_status = (
            any(
                term in question
                for term in document_status_terms
            )
            and any(
                term in question
                for term in (
                    "document",
                    "uploaded",
                    "resubmission",
                )
            )
        )

        if asks_about_document_status:
            return "documents"

    # Allow an explicit topic change within the current conversation.
    if any(
        term in question
        for term in (
            "document",
            "documents",
            "upload",
            "uploaded",
            "verification",
            "resubmission",
        )
    ):
        return "documents"

    if any(
        term in question
        for term in (
            "policy",
            "coverage",
            "covered",
            "premium",
            "renewal",
        )
    ):
        return "policy"
    # Recognize natural-language follow-up questions.
    # A standalone "why?" is a contextual follow-up.
    # Do not treat every new question containing "why" as one.
    if question in {"why", "why?", "and why", "and why?"}:
        return resolved_topic

    follow_up_phrases = (
        "and why",
        "and why?",
        "what does that mean",
        "what does this mean",
        "what does active mean",
        "what happens next",
        "what happened next",
        "what should i do next",
        "what do i do next",
        "what should i do",
        "what can i do",
        "what do i need to do",
        "what should i submit",
        "what do i need to submit",
        "do i need to submit anything",
        "is there anything i need to submit",
        "do i need to upload anything",
        "is anything required from me",
        "is there anything required from me",
        "what action is required from me",
        "tell me more",
        "explain more",
        "can you explain",
        "please explain",
        "why is that",
        "why is this",
        "how does that work",
        "how does this work",
        "does that mean",
        "does this mean",
        "can i expect payment now",
        "when can i expect payment",
        "will i receive payment",
        "has my payment been made",
        "has the payment been completed",
        "is my payment complete",
        "is my claim approved",
        "has my claim been approved",
        "is it approved",
        "is it still pending",
        "why is it still pending",
        "has this claim been reviewed",
        "was this claim reviewed",
        "has it been reviewed",
        "was it reviewed",
        "latest update",
        "show me the latest update",
        "show me latest update",
        "last update",
        "when was this claim updated",
        "when was it updated",
        "why is this claim still pending",
        "why is it still pending",
        "give me a summary",
        "summarize my claim",
        "summary of my claim",
        "summarize this claim",
        "give me a summary of this claim",
        "give me a summary of my claim",
        "explain my claim",
        "what is happening with my claim",
        "what's happening with my claim",
    )

    if any(
        phrase in question
        for phrase in follow_up_phrases
    ):
        return resolved_topic

    return None


def answer_customer_follow_up(topic, customer_context, message=""):
    """
    Answer a supported follow-up using freshly fetched customer records.

    Claim guidance is generated separately for each customer-owned claim.
    Document recommendations use only recorded verification statuses.
    """
    if not isinstance(customer_context, dict):
        return None


    question = " ".join(str(message).lower().strip().split())

    is_submission_question = any(
        phrase in question
        for phrase in (
            "what should i submit",
            "what do i need to submit",
            "do i need to submit anything",
            "is there anything i need to submit",
            "do i need to upload anything",
            "is anything required from me",
            "is there anything required from me",
            "what action is required from me",
        )
    )

    is_approval_question = any(
        phrase in question
        for phrase in (
            "is my claim approved",
            "has my claim been approved",
            "is it approved",
            "does this mean my claim is approved",
            "does that mean my claim is approved",
        )
    )

    is_payment_question = any(
        phrase in question
        for phrase in (
            "can i expect payment now",
            "when can i expect payment",
            "will i receive payment",
            "has my payment been made",
            "has the payment been completed",
            "is my payment complete",
        )
    )

    is_next_step_question = any(
        phrase in question
        for phrase in (
            "what happens next",
            "what should i do next",
            "what do i do next",
            "what should i do",
            "what can i do",
            "what do i need to do",
        )
    ) or is_submission_question

    is_explanation_question = (
        question in ("why", "why?")
        or any(
            phrase in question
            for phrase in (
                "what does that mean",
                "what does this mean",
                "what does active mean",
                "why is that",
                "why is this",
                "explain",
                "tell me more",
                "does that mean",
                "does this mean",
                "is it still pending",
                "why is it still pending",
            )
        )
    )
    if topic == "claim_history":
        claims = customer_context.get("claims", [])

        return _answer_claim_history_question(claims, question)

    if topic == "claim_delay":
        if is_explanation_question or is_next_step_question:
            # Explain the actual recorded claim status or next workflow step.
            # Reuse the existing customer-safe claim status handler.
            topic = "claim_status"
        else:
            return answer_customer_question(
                "Why is my claim delayed?",
                customer_context,
            )

    if topic == "claim_status":
        claims = customer_context.get("claims", [])

        if not isinstance(claims, list) or not claims:
            return "You currently have no claim records available."
        valid_claims = [
            claim for claim in claims
            if isinstance(claim, dict)
        ]

        total_claim_count = len(valid_claims)

        claim_word = (
            "claim" if total_claim_count == 1 else "claims"
        )

        is_single_claim = total_claim_count == 1
        status_explanations = {
            "SUBMITTED": (
                "Your claim has been received successfully."
            ),
            "UNDER_REVIEW": (
                "Your claim is undergoing further review. "
                "The claims team may request additional information."
            ),
            "ASSESSMENT_PENDING": (
                "Your claim is waiting for assessment."
            ),
            "APPROVAL_PENDING": (
                "The assessment recommendation has been recorded "
                "and a final approval decision is awaited."
            ),
            "APPROVED": "Your claim has been approved.",
            "REJECTED": "A rejection decision has been recorded.",
            "SETTLEMENT_PENDING": (
                "The settlement record has been created "
                "and payment is pending."
            ),
            "SETTLED": (
                "Payment has been successfully recorded "
                "and your claim has been settled."
            ),
            "CLOSED": (
                "Your claim has been formally closed "
                "after settlement was completed."
            ),
            "DOCUMENTS_PENDING": (
                "Your claim is awaiting required documents."
            ),
        }


        next_steps = {
            "SUBMITTED": (
                f"Your {claim_word} "
                f"{'has' if is_single_claim else 'have'} been received "
                "and will proceed to the claims team's review. "
                "The team may request additional information or "
                "documents, or arrange an assessment."
            ),
            "UNDER_REVIEW": (
                f"The claims team is reviewing your {claim_word}. "
                "Check My Claims for requests for additional "
                "information or documents."
            ),
            "ASSESSMENT_PENDING": (
                f"Your {claim_word} "
                f"{'is' if is_single_claim else 'are'} awaiting "
                "assessment. After assessment, a recommendation "
                "may be sent for an approval decision."
            ),
            "APPROVAL_PENDING": (
                "The final approval decision is awaited. "
                "Check My Claims for the decision."
            ),
            "APPROVED": (
                "Approved claims can proceed to settlement processing. "
                "Approval does not itself mean payment has been made."
            ),
            "REJECTED": (
                "Review the decision details in My Claims. "
                "Contact your insurer if you need clarification "
                "about the decision or available review options."
            ),
            "SETTLEMENT_PENDING": (
                "Payment is pending. Check My Claims for settlement "
                "updates."
            ),
            "SETTLED": (
                f"Payment has been recorded and your {claim_word} "
                f"{'is' if is_single_claim else 'are'} settled."
            ),
            "CLOSED": (
                f"Your {claim_word} "
                f"{'has' if is_single_claim else 'have'} been formally "
                "closed after settlement."
            ),
            "DOCUMENTS_PENDING": (
                "Check My Claims for the specific document requirements "
                "and follow the instructions shown there. Upload "
                "documents only when requested or required."
            ),
        }


        if is_approval_question:
            answer = (
                "Here is the recorded status relevant to your "
                "claim approval:\n"
            )
        elif is_payment_question:
            answer = (
                "Here is the recorded status relevant to your "
                "claim payment:\n"
            )
        elif is_next_step_question:
            answer = (
                f"Here is what happens next for your {claim_word}:\n"
            )
        else:
            answer = (
                "Here is what your current claim statuses mean:\n"
            )

        # Group valid claims by their recorded status.
        claims_by_status = {}

        for index, claim in enumerate(claims, start=1):
            if not isinstance(claim, dict):
                continue

            claim_number = (
                claim.get("claim_number") or f"Claim {index}"
            )

            status = str(
                claim.get("status") or "Unavailable"
            ).upper()

            claims_by_status.setdefault(status, []).append(
                (claim_number, claim)
            )

        if not claims_by_status:
            return "No valid claim records are available."

        # Explain each status once, even when multiple claims share it.
        claims_without_documents = []



        for status, grouped_claims in claims_by_status.items():
            claim_numbers = [
                claim_number
                for claim_number, claim in grouped_claims
            ]

            claim_count = len(grouped_claims)

            answer += (
                f"\n{status} — {claim_count} "
                f"{'claim' if claim_count == 1 else 'claims'}\n"
            )

            answer += (
                "Claims: "
                + ", ".join(claim_numbers)
                + "\n"
            )

            if is_next_step_question:
                answer += (
                    next_steps.get(
                        status,
                        "Please check My Claims for the latest information."
                    )
                    + "\n"
                )

                # Document information remains specific to each claim.
                for claim_number, claim in grouped_claims:
                    documents = claim.get("documents", [])

                    if not isinstance(documents, list) or not documents:
                        if is_submission_question:
                            claims_without_documents.append(
                                claim_number
                            )
                        continue

                    document_updates = []

                    for document in documents:
                        if not isinstance(document, dict):
                            continue

                        verification_status = str(
                            document.get("verification_status") or ""
                        ).upper()

                        document_type = str(
                            document.get("document_type") or "Document"
                        ).replace("_", " ").upper()

                        if verification_status == "RESUBMISSION_REQUIRED":
                            document_updates.append(
                                f"{document_type}: A replacement document "
                                "is required. Check My Claims and follow "
                                "the instructions to resubmit."
                            )

                        elif verification_status == "REJECTED":
                            document_updates.append(
                                f"{document_type}: This document was "
                                "rejected. Check My Claims for the reason "
                                "and any instructions from the claims team."
                            )

                        elif verification_status == "PENDING":
                            document_updates.append(
                                f"{document_type}: Verification is pending. "
                                "Check My Claims for updates."
                            )

                        elif verification_status == "VERIFIED":
                            document_updates.append(
                                f"{document_type}: This document has "
                                "been verified. No further action for "
                                "this document is indicated by its "
                                "current verification status."
                            )

                    if document_updates:
                        answer += (
                            f"\nDocument updates for {claim_number}:\n"
                        )

                        for update in document_updates:
                            answer += update + "\n"

            else:
                answer += (
                    status_explanations.get(
                        status,
                        "Please check My Claims for the latest information."
                    )
                    + "\n"
                )

                if is_approval_question:
                    if status == "APPROVED":
                        answer += (
                            "The recorded status confirms approval. "
                            "This does not mean payment has already "
                            "been completed.\n"
                        )

                    elif status == "APPROVAL_PENDING":
                        answer += (
                            "The final approval decision is still "
                            "awaited. These claims are not yet recorded "
                            "as approved.\n"
                        )

                    elif status == "REJECTED":
                        answer += (
                            "The recorded status shows a rejection "
                            "decision. Check My Claims for its details.\n"
                        )

                    else:
                        answer += (
                            "This status does not confirm an approval "
                            "decision. Check My Claims for the latest "
                            "decision.\n"
                        )

                if is_payment_question:
                    if status in ("SETTLED", "CLOSED"):
                        answer += (
                            "The claim record indicates that settlement "
                            "payment has been completed.\n"
                        )

                    elif status == "SETTLEMENT_PENDING":
                        answer += (
                            "Payment is still pending. The recorded "
                            "status does not confirm completed payment.\n"
                        )

                    elif status == "APPROVED":
                        answer += (
                            "Approval does not confirm that payment "
                            "has been made. Check My Claims for "
                            "settlement updates.\n"
                        )

                    else:
                        answer += (
                            "The current claim status does not confirm "
                            "completed payment. Check My Claims for "
                            "the latest settlement information.\n"
                        )

        # Report claims without uploaded documents together.
        if claims_without_documents:
            answer += "\n"

            answer += (
                "No uploaded documents are recorded "
                + (
                    "for this claim: "
                    if len(claims_without_documents) == 1
                    else "for these claims: "
                )
                + ", ".join(claims_without_documents)
                + ". This does not necessarily mean anything is missing. "
                "Check My Claims for any specific document request. "
                "Upload documents only when requested or required.\n"
            )

        answer += (
            "\nVisit My Claims on your dashboard for the latest updates "
            "and any action required from you."
        )

        return answer


    if topic == "documents":
        claims = customer_context.get("claims", [])

        total_documents = sum(
            len(claim.get("documents", []))
            for claim in claims
            if isinstance(claim, dict)
            and isinstance(claim.get("documents", []), list)
        )

        document_status_explanations = {
            "pending": (
                "PENDING means an uploaded document has been received "
                "and is waiting for the claims team to review it."
            ),
            "verified": (
                "VERIFIED means the claims team has reviewed the "
                "document and confirmed it."
            ),
            "rejected": (
                "REJECTED means the claims team reviewed the document "
                "but did not accept it. Check the review notes for the reason."
            ),
            "resubmission_required": (
                "RESUBMISSION_REQUIRED means the claims team needs "
                "a corrected or replacement document. Check My Claims "
                "for the review notes and upload instructions."
            ),
        }

        is_status_explanation_question = any(
            phrase in question
            for phrase in (
                "what does",
                "meaning of",
                "explain",
                "tell me about",
            )
        )

        if is_status_explanation_question:
            for status, explanation in document_status_explanations.items():
                status_matches = (
                    status in question
                    or status.replace("_", " ") in question
                )

                if status_matches:
                    # First check the customer's actual uploaded documents.
                    matching_documents = []

                    for claim in claims:
                        if not isinstance(claim, dict):
                            continue

                        documents = claim.get("documents", [])

                        if not isinstance(documents, list):
                            continue

                        for document in documents:
                            if not isinstance(document, dict):
                                continue

                            actual_status = str(
                                document.get("verification_status") or ""
                            ).strip().lower()

                            if actual_status == status:
                                matching_documents.append(document)

                    if matching_documents:
                        return (
                            f"{explanation}\n\n"
                            "Your account contains document records "
                            "with this status:\n"
                            + _answer_document_question(claims)
                        )

                    # No matching account record: provide a general explanation.
                    return (
                        f"{explanation} "
                        "This is a general status explanation; it does "
                        "not confirm that a document with this status "
                        "is recorded on your account."
                    )

        if total_documents == 0:
            if is_next_step_question:
                return (
                    "You currently have no uploaded documents recorded "
                    "for your claims. Visit My Claims on your dashboard "
                    "and check whether any documents have been requested. "
                    "If documents are required, follow the instructions "
                    "shown there to upload them. You do not need to upload "
                    "documents unless they are requested or required."
                )

            if is_explanation_question:
                return (
                    "This means our records currently show no documents "
                    "uploaded for any of your claims. It does not necessarily "
                    "mean that documents are missing or that your claim has "
                    "a problem. The claims team may request documents if "
                    "they are needed."
                )

        return _answer_document_question(claims)

    if topic == "policy":
        policies = customer_context.get("policies", [])

        if not isinstance(policies, list) or not policies:
            return "You currently have no policy records available."
        # Route specific coverage questions to the policy coverage checker.
        if _is_policy_coverage_question(question):
            return _answer_policy_coverage_question(
                question,
                policies,
            )
        is_renewal_question = any(
            phrase in question
            for phrase in (
                "renewal",
                "renew",
                "expiry",
                "expire",
                "expires",
                "expiration",
                "expiry date",
                "when does my policy end",
                "when does my policy expire",
            )
        )
        is_explanation_question = (
            is_explanation_question
            or question in ("why", "why?")
        )

        answer = ""

        # Handle policy renewal and expiry questions separately.
        if is_renewal_question:
            answer = (
                "Here is the renewal information recorded "
                "for your policies:\n"
            )

            for policy in policies[:3]:
                if not isinstance(policy, dict):
                    continue

                policy_number = policy.get(
                    "policy_number",
                    "Unavailable",
                )

                status = str(
                    policy.get("status") or "Unavailable"
                ).upper()

                start_date = policy.get("start_date")
                expiry_date = policy.get("expiry_date")

                answer += (
                    f"\nPolicy: {policy_number}\n"
                    f"Current recorded status: {status}\n"
                )

                if start_date:
                    answer += (
                        f"Policy start date: {start_date}\n"
                    )

                if expiry_date:
                    answer += (
                        f"Recorded expiry date: {expiry_date}\n"
                        "This is the recorded end date of the "
                        "current policy period. It does not confirm "
                        "that renewal has been completed.\n"
                        "Contact your insurer before this date "
                        "to confirm renewal requirements and options.\n"
                    )
                else:
                    answer += (
                        "Your policy record does not contain an "
                        "expiry date, so I cannot confirm when "
                        "renewal is due. Please contact your insurer "
                        "for the renewal date and requirements.\n"
                    )

            return answer

        # Explain the recorded policy status without inventing reasons.
        if is_explanation_question:
            answer = (
                "Here is why your policy is showing this status "
                "in the available records:\n"
            )

            for policy in policies[:3]:
                if not isinstance(policy, dict):
                    continue

                policy_number = policy.get(
                    "policy_number",
                    "Unavailable",
                )

                status = str(
                    policy.get("status") or "Unavailable"
                ).upper()

                start_date = policy.get("start_date")
                expiry_date = policy.get("expiry_date")

                answer += (
                    f"\nPolicy: {policy_number}\n"
                    f"Recorded status: {status}\n"
                )

                if status == "ACTIVE":
                    answer += (
                        "Your policy record is marked ACTIVE. "
                        "This means the available record currently "
                        "lists the policy as active.\n"
                    )

                    if start_date and expiry_date:
                        answer += (
                            f"Its recorded validity period is "
                            f"{start_date} to {expiry_date}.\n"
                        )
                    else:
                        answer += (
                            "The complete validity dates are not "
                            "available in this record.\n"
                        )

                    answer += (
                        "An ACTIVE status alone does not confirm "
                        "that a particular incident is covered. "
                        "Coverage depends on the policy period, "
                        "covered risks, exclusions and conditions.\n"
                    )

                else:
                    answer += (
                        "The available record does not show this "
                        "policy as ACTIVE. Please contact your "
                        "insurer to confirm its current status "
                        "and coverage eligibility.\n"
                    )

            return answer

        # Handle next-step questions.
        if is_next_step_question:
            answer = "Here are the next steps for your policy:\n"

            for policy in policies[:3]:
                if not isinstance(policy, dict):
                    continue

                status = str(
                    policy.get("status") or "Unavailable"
                ).upper()

                answer += f"\nPolicy status: {status}\n"

                if status == "ACTIVE":
                    answer += (
                        "Your policy is currently active. "
                        "You can continue using your coverage "
                        "according to its terms and conditions. "
                        "Check your policy details for the coverage "
                        "period, covered risks, exclusions and renewal "
                        "date. If you need to make a claim, visit the "
                        "Claims section of your dashboard.\n"
                    )
                else:
                    answer += (
                        "Your policy may not currently be active. "
                        "Contact your insurer to confirm its current "
                        "status, renewal options and whether coverage "
                        "is available. Do not assume that a claim "
                        "will be covered until this is confirmed.\n"
                    )

            return answer

        # Default policy explanation.
        answer = (
            "Here is a quick explanation of your policy records:\n"
        )

        for policy in policies[:3]:
            if not isinstance(policy, dict):
                continue

            status = str(
                policy.get("status") or "Unavailable"
            ).upper()

            answer += f"\nPolicy status: {status}\n"

            if status == "ACTIVE":
                answer += (
                    "Your policy is currently active. "
                    "Coverage still depends on its listed terms "
                    "and conditions.\n"
                )
            else:
                answer += (
                    "Please contact your insurer to confirm "
                    "your policy's current coverage and eligibility.\n"
                )

        return answer

        return None

def answer_claim_specific_question(
    customer_context,
    message,
    previous_claim_number=None,
):
    """
    Answer questions about one claim owned by the authenticated customer.

    The selected claim is always matched against freshly retrieved
    customer records. A client-supplied claim number is never trusted
    without this ownership check.
    """

    if not isinstance(customer_context, dict):
        return None, None

    if not isinstance(message, str):
        return None, None


    claims = customer_context.get("claims", [])

    if not isinstance(claims, list):
        return None, None

    question = " ".join(message.lower().strip().split())

    # Find an explicitly mentioned claim number.
    match = re.search(
        r"\bCLM-[A-Z0-9]+(?:-[A-Z0-9]+)*\b",
        message,
        re.IGNORECASE,
    )

    explicit_claim_number = (
        match.group(0).upper() if match else None
    )

    # Identify questions that refer to a previously discussed claim.
    refers_to_previous_claim = any(
        phrase in question
        for phrase in (
            "this claim",
            "that claim",
            "this one",
            "that one",
            "same claim",
            "selected claim",
            "what happens next",
            "what should i do next",
            "next step",
            "next steps",
            "what does that mean",
            "what does this mean",
            "what does active mean",
            "why is it still pending",
            "has it been reviewed",
            "was it reviewed",
            "latest update",
            "last update",
            "give me a summary",
            "summarize my claim",
            "explain my claim",
            "what is happening with my claim",
            "what's happening with my claim",
        )
    )

    # Keep only valid claim records with a claim number.
    valid_claims = [
        claim
        for claim in claims
        if (
            isinstance(claim, dict)
            and str(claim.get("claim_number") or "").strip()
        )
    ]
    is_latest_claim_request = any(
        phrase in question
        for phrase in (
            "latest claim",
            "most recent claim",
            "newest claim",
            "my latest claim",
            "my most recent claim",
            "my newest claim",
        )
    )

    if explicit_claim_number:
        requested_claim_number = explicit_claim_number

    elif is_latest_claim_request:
        if valid_claims:
            # get_customer_claims() returns newest claims first.
            requested_claim_number = str(
                valid_claims[0].get("claim_number")
            ).strip().upper()
        else:
            return (
                "You currently have no claim records available.",
                None,
            )

    elif (
        refers_to_previous_claim
        and isinstance(previous_claim_number, str)
    ):
        requested_claim_number = (
            previous_claim_number.strip().upper()
        )

    elif (
        refers_to_previous_claim
        and any(
            phrase in question
            for phrase in (
                "this claim",
                "that claim",
                "this one",
                "that one",
                "same claim",
                "selected claim",
                "what happens next",
                "what should i do next",
                "next step",
                "next steps",
            )
        )
    ):
        if len(valid_claims) == 1:
            requested_claim_number = str(
                valid_claims[0].get("claim_number")
            ).strip().upper()

        elif len(valid_claims) > 1:
            return (
                f"You currently have {len(valid_claims)} claims. "
                "Which claim would you like to know about? "
                "Please provide the claim number "
                "(for example, CLM-...).",
                None,
            )

        else:
            return (
                "You currently have no claim records available.",
                None,
            )

    else:
        return None, None

    # Always verify the claim number against the customer's fresh records.
    selected_claim = None

    for claim in claims:
        if not isinstance(claim, dict):
            continue

        recorded_number = str(
            claim.get("claim_number") or ""
        ).strip().upper()

        if recorded_number == requested_claim_number:
            selected_claim = claim
            break

    if selected_claim is None:
        if explicit_claim_number:
            return (
                "I could not find that claim number in your account. "
                "Please check the claim number and try again.",
                None,
            )

        return (
            "I could not verify the previously selected claim in your "
            "current account records. Please provide the claim number "
            "again.",
            None,
        )

    claim_number = selected_claim.get("claim_number", "Unavailable")

    status = str(
        selected_claim.get("status") or "Unavailable"
    ).upper()

    history = selected_claim.get("status_history", [])

    if not isinstance(history, list):
        history = []

    documents = selected_claim.get("documents", [])

    if not isinstance(documents, list):
        documents = []

    # Identify the requested type of claim-specific information.
    is_document_question = any(
        phrase in question
        for phrase in (
            "document",
            "documents",
            "required document",
            "required documents",
            "upload",
            "uploaded",
            "police report",
            "repair estimate",
            "accident photo",
            "verification",
        )
    )

    is_review_question = any(
        phrase in question
        for phrase in (
            "review",
            "reviewed",
            "checked",
            "investigated",
            "assessment",
        )
    )

    is_latest_update_question = any(
        phrase in question
        for phrase in (
            "latest update",
            "last update",
            "when was this claim updated",
            "when was that claim updated",
            "when was it updated",
            "most recent update",
        )
    )

    is_delay_question = any(
        phrase in question
        for phrase in (
            "pending",
            "taking so long",
            "taking longer",
            "delayed",
            "delay",
            "why is it still",
            "sla",
            "overdue",
            "exceeded the expected time",
            "exceeded processing time",
            "within the expected time",
            "processing time",
            "breached",
        )
    )

    is_next_step_question = any(
        phrase in question
        for phrase in (
            "what happens next",
            "what should i do next",
            "next step",
            "next steps",
        )
    )

    # 1. Document information.
    if is_document_question:
        answer = (
            f"Document information for claim {claim_number}:\n"
        )

        if not documents:
            answer += (
                "There are currently no uploaded documents recorded "
                "for this claim.\n"
            )
        else:
            for document in documents:
                if not isinstance(document, dict):
                    continue

                document_type = document.get(
                    "document_type",
                    "Unknown document",
                )

                verification_status = str(
                    document.get("verification_status") or "Unavailable"
                ).upper()

                uploaded_at = document.get("uploaded_at")

                answer += (
                    f"\nDocument: {document_type}\n"
                    f"Verification status: {verification_status}\n"
                )

                if uploaded_at:
                    answer += f"Uploaded at: {uploaded_at}\n"

        answer += (
            "\nThe available chatbot records show uploaded documents "
            "and their verification statuses. They do not contain a "
            "complete required-document checklist for this claim.\n"
            "Please open My Claims on your dashboard to check whether "
            "the claims team has requested any specific documents. "
            "Upload documents only when requested or required."
        )

        return answer, claim_number

    # 2. Whether the claim has entered a review or processing stage.
    if is_review_question:
        if not history:
            answer = (
                f"Claim: {claim_number}\n"
                f"Current recorded status: {status}\n"
                "No status-change history is currently available. "
                "I cannot confirm from the available records whether "
                "a review has taken place."
            )

            return answer, claim_number

        recorded_statuses = [
            str(entry.get("new_status") or "").upper()
            for entry in history
            if isinstance(entry, dict)
        ]

        review_started = any(
            recorded_status in (
                "UNDER_REVIEW",
                "ASSESSMENT_PENDING",
                "APPROVAL_PENDING",
                "APPROVED",
                "REJECTED",
                "SETTLEMENT_PENDING",
                "SETTLED",
                "CLOSED",
            )
            for recorded_status in recorded_statuses
        )

        if review_started:
            answer = (
                f"Claim: {claim_number}\n"
                f"Current recorded status: {status}\n"
                "The recorded status history shows that this claim "
                "has progressed beyond its initial SUBMITTED status. "
                "This indicates that processing has progressed, "
                "but it does not independently confirm that every "
                "review or assessment step is complete."
            )
        else:
            answer = (
                f"Claim: {claim_number}\n"
                f"Current recorded status: {status}\n"
                "The available status history does not show a "
                "transition into a review or assessment stage. "
                "I cannot confirm that the claim has been reviewed."
            )

        return answer, claim_number

    # 3. Latest recorded update.
    if is_latest_update_question:
        answer = (
            f"Latest recorded information for claim {claim_number}:\n"
            f"Current claim status: {status}\n"
        )

        if history:
            latest_entry = history[-1]

            if isinstance(latest_entry, dict):
                latest_status = latest_entry.get(
                    "new_status",
                    "Unavailable",
                )

                changed_at = latest_entry.get("changed_at")

                answer += (
                    f"Latest recorded status change: {latest_status}\n"
                )

                if changed_at:
                    answer += (
                        f"Last recorded update: {changed_at}\n"
                    )
                else:
                    answer += (
                        "The update timestamp is unavailable.\n"
                    )
        else:
            answer += (
                "No status-change history is currently available "
                "for this claim."
            )

        return answer, claim_number


    # 4. Pending, delay, status explanation, or next-step questions.


    if is_delay_question:
        status_explanations = {
            "SUBMITTED": (
                "Your claim has been received successfully."
            ),
            "UNDER_REVIEW": (
                "Your claim is currently recorded as under review."
            ),
            "ASSESSMENT_PENDING": (
                "Your claim is currently awaiting an assessment step."
            ),
            "APPROVAL_PENDING": (
                "Your claim is currently awaiting an approval step."
            ),
            "SETTLEMENT_PENDING": (
                "Your claim is currently awaiting settlement processing."
            ),
        }

        status_explanation = status_explanations.get(
            status,
            f"Your claim is currently recorded with status {status}.",
        )

        answer = (
            f"Your claim {claim_number} is currently in "
            f"{status} status.\n"
            f"{status_explanation}\n"
        )


        # Explain recorded workflow transitions in chronological order.
        known_workflow_statuses = {
            "SUBMITTED",
            "UNDER_REVIEW",
            "ASSESSMENT_PENDING",
            "APPROVAL_PENDING",
            "APPROVED",
            "REJECTED",
            "SETTLEMENT_PENDING",
            "SETTLED",
            "CLOSED",
            "DOCUMENTS_PENDING",
        }

        recorded_transitions = []

        for entry in history:
            if not isinstance(entry, dict):
                continue

            previous_status = str(
                entry.get("previous_status") or ""
            ).strip().upper()

            new_status = str(
                entry.get("new_status") or ""
            ).strip().upper()

            if (
                previous_status in known_workflow_statuses
                and new_status in known_workflow_statuses
            ):
                recorded_transitions.append(
                    f"{previous_status} to {new_status}"
                )

        if recorded_transitions:
            answer += (
                "\nRecorded workflow progress:\n"
                + "\n".join(
                    f"- {transition}"
                    for transition in recorded_transitions
                )
                + "\n"
            )
        else:
            answer += (
                "\nRecorded workflow progress: "
                "No usable status transitions are available "
                "in the claim history.\n"
            )


        # Explain only the SLA states actually recorded.
        sla_history = selected_claim.get("sla_history", [])

        if not isinstance(sla_history, list):
            sla_history = []

        sla_records = [
            record
            for record in sla_history
            if isinstance(record, dict)
        ]

        breached_stages = []
        in_progress_stages = []
        completed_stages = []
        cancelled_stages = []
        in_progress_elapsed = []
        in_progress_elapsed_unavailable = []

        stage_labels = {
            "SUBMITTED": "Initial claim processing",
            "UNDER_REVIEW": "Claim review",
            "ASSESSMENT_PENDING": "Assessment",
            "APPROVAL_PENDING": "Approval",
            "SETTLEMENT_PENDING": "Settlement processing",
        }

        # Display the actual configured SLA duration for each stage.
        answer += (
            "\nConfigured processing-time limits "
            "(individual stage limits):\n"
        )

        for stage_name, duration in SLA_DURATIONS.items():
            stage_label = stage_labels.get(
                stage_name,
                stage_name.replace("_", " ").title(),
            )

            hours = duration.total_seconds() / 3600

            answer += (
                f"- {stage_label}: {hours:g} hours\n"
            )

        answer += (
            "These limits apply separately to each stage. "
            "They are not a guarantee of total claim completion time.\n"
        )

        for record in sla_records:
            sla_status = str(
                record.get("sla_status") or ""
            ).upper()

            stage_name = str(
                record.get("stage_name") or ""
            ).upper()

            stage_label = stage_labels.get(
                stage_name,
                "A processing stage",
            )

            if sla_status == "BREACHED":
                breached_stages.append(stage_label)

            elif sla_status == "IN_PROGRESS":
                in_progress_stages.append(stage_label)

                elapsed_time = _format_elapsed_sla_time(
                    record.get("started_at")
                )

                if elapsed_time is not None:
                    in_progress_elapsed.append(
                        (stage_label, elapsed_time)
                    )
                else:
                    in_progress_elapsed_unavailable.append(
                        stage_label
                    )
            elif sla_status == "COMPLETED_ON_TIME":
                completed_stages.append(stage_label)

            elif sla_status == "CANCELLED":
                cancelled_stages.append(stage_label)


        has_known_sla_status = any(
            (
                breached_stages,
                in_progress_stages,
                completed_stages,
                cancelled_stages,
            )
        )

        if breached_stages:
            answer += (
                "\nSLA status: BREACHED.\n"
                "The recorded information confirms that the "
                "permitted processing time was exceeded for "
                "at least one stage.\n"
                "Affected stage(s): "
                + ", ".join(dict.fromkeys(breached_stages))
                + ".\n"
                "The available records do not establish the "
                "specific reason for the delay or an expected "
                "completion date.\n"
            )


        if in_progress_stages:
            answer += (
                "\nSLA status: IN_PROGRESS.\n"
                "The following stage(s) are still recorded as "
                "in progress: "
                + ", ".join(dict.fromkeys(in_progress_stages))
                + ".\n"
                "An in-progress status alone does not mean that "
                "the claim is overdue or that the permitted "
                "processing time has been exceeded.\n"
            )

            if in_progress_elapsed:
                answer += (
                    "\nElapsed time for active stage(s):\n"
                )

                for stage_label, elapsed_time in in_progress_elapsed:
                    answer += (
                        f"- {stage_label}: {elapsed_time}\n"
                    )

            if in_progress_elapsed_unavailable:
                answer += (
                    "Elapsed time is unavailable for: "
                    + ", ".join(
                        dict.fromkeys(in_progress_elapsed_unavailable)
                    )
                    + ".\n"
                )

        if completed_stages:
            answer += (
                "\nSLA status: COMPLETED_ON_TIME.\n"
                "The following stage(s) were completed within "
                "their permitted processing time: "
                + ", ".join(dict.fromkeys(completed_stages))
                + ".\n"
            )

        if cancelled_stages:
            answer += (
                "\nSLA status: CANCELLED.\n"
                "SLA tracking was cancelled for the following "
                "stage(s): "
                + ", ".join(dict.fromkeys(cancelled_stages))
                + ".\n"
                "This does not establish whether another "
                "processing stage is delayed.\n"
            )


        if not has_known_sla_status:
            answer += (
                "\nSLA update: I cannot confirm whether the "
                "permitted processing time was exceeded because "
                "usable SLA status information is unavailable.\n"
                "The available records also do not establish "
                "the reason for the delay or an expected "
                "completion date.\n"
            )


        if status == "SUBMITTED":
            answer += (
                "The available status history does not show a "
                "transition into a review or assessment stage.\n"
            )

        answer += (
            "\nPlease check My Claims on your dashboard for the "
            "latest updates and any action requested by the claims team."
        )

        return answer, claim_number


    # 4. General claim summary questions.
    is_summary_question = any(
        phrase in question
        for phrase in (
            "what about this claim",
            "what about that claim",
            "what about this one",
            "tell me about this claim",
            "tell me about my claim",
            "tell me about this one",
            "summarize this claim",
            "summarize my claim",
            "summary of this claim",
            "summary of my claim",
            "give me a summary",
            "give me a summary of this claim",
            "give me a summary of my claim",
            "explain my claim",
            "what is happening with my claim",
            "what's happening with my claim",
            "latest claim",
            "most recent claim",
            "newest claim",
            "summary of my latest claim",
            "summary of my most recent claim",
            "give me a summary of my latest claim",
            "show me a summary of my latest claim",
            "show me a summary of my most recent claim",
        )
    )

    if is_summary_question:
        answer = (
            f"Claim summary: {claim_number}\n"
            f"Current status: {status}\n"
        )

        # Review progress from recorded status history.
        review_statuses = {
            "UNDER_REVIEW",
            "ASSESSMENT_PENDING",
            "APPROVAL_PENDING",
            "APPROVED",
            "REJECTED",
            "SETTLEMENT_PENDING",
            "SETTLED",
            "CLOSED",
        }

        recorded_review = any(
            isinstance(entry, dict)
            and str(entry.get("new_status") or "").strip().upper()
            in review_statuses
            for entry in history
        )

        if recorded_review:
            answer += (
                "Review progress: The status history shows "
                "that the claim progressed beyond SUBMITTED.\n"
            )
        elif history:
            answer += (
                "Review progress: No transition beyond SUBMITTED "
                "is currently recorded in the available history.\n"
            )
        else:
            answer += (
                "Review progress: Status history is unavailable.\n"
            )

        # Uploaded document information.
        documents = selected_claim.get("documents", [])

        if isinstance(documents, list) and documents:
            answer += (
                f"Uploaded documents: {len(documents)} recorded.\n"
            )

            for document in documents:
                if isinstance(document, dict):
                    document_type = document.get(
                        "document_type",
                        "Document type unavailable",
                    )
                    document_status = document.get(
                        "verification_status",
                        "Verification status unavailable",
                    )

                    answer += (
                        f"- {document_type}: "
                        f"Verification status: {document_status}\n"
                    )
        else:
            answer += (
                "Uploaded documents: No uploaded documents "
                "are currently recorded.\n"
            )

        # Most recent recorded update.
        if history and isinstance(history[-1], dict):
            latest_entry = history[-1]
            latest_status = latest_entry.get(
                "new_status",
                "Unavailable",
            )
            changed_at = latest_entry.get("changed_at")

            answer += f"Latest recorded status change: {latest_status}\n"

            if changed_at:
                answer += f"Last recorded update: {changed_at}\n"
        else:
            answer += (
                "Latest update: No status-change history is available.\n"
            )

        answer += (
            "For further details or any action requested by the "
            "claims team, please check My Claims on your dashboard."
        )

        return answer, claim_number

    # Handle next-step and general status explanation questions.
    if (
        is_next_step_question
        or "status" in question
        or "explain" in question
        or "what does" in question
    ):
        filtered_context = {
            "policies": [],
            "claims": [selected_claim],
        }

        answer = answer_customer_follow_up(
            "claim_status",
            filtered_context,
            message,
        )

        if answer:
            return answer, claim_number

    # Safe default for a recognized claim number.
    return (
        f"Claim: {claim_number}\n"
        f"Current recorded status: {status}\n"
        "Please ask whether this claim is pending, whether it has "
        "been reviewed, about its documents, or about its latest update.",
        claim_number,
    )
