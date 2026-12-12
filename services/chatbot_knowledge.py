
import re


INSURANCE_FAQS = {
    "fnol": (
        "FNOL stands for First Notice of Loss. "
        "It is the first notification an insurance company receives "
        "about an incident that may lead to an insurance claim."
    ),
    "insurance_claim": (
        "An insurance claim is a formal request made by a policyholder "
        "to their insurance company for coverage or compensation "
        "following an incident covered by their policy."
    ),
    "claim_registration": (
        "To register a new insurance claim in this application, sign in "
        "to your customer account and open Register a New Claim from "
        "your dashboard. You can also open /claims/register after signing "
        "in. Select an eligible insurance policy associated with the "
        "incident. Enter the incident date (future dates are not allowed), "
        "describe what happened clearly (up to 5000 characters), and enter "
        "the claimed amount (greater than zero). Click Submit Claim. If "
        "registration succeeds, the application displays a claim success "
        "page. Only eligible policies are available for selection. If no "
        "eligible policy is listed or you encounter an error, contact the "
        "insurance support team. Submitting a claim does not guarantee "
        "approval or payment."
    ),
    "claim_process": (
        "The general claim process includes reporting the incident, "
        "submitting claim information and documents, claim assessment, "
        "review and approval where applicable, and settlement. "
        "The exact process depends on the policy and claim circumstances."
    ),
        "accident_evidence": (
        "Insurance companies investigate accidents and request evidence "
        "to understand what happened, verify the reported damage or loss, "
        "check whether the information is consistent, and assess the claim "
        "under the applicable policy terms and conditions. Evidence may "
        "include accident photographs, repair estimates, police reports, "
        "witness information, and other relevant records. The investigation "
        "may also help identify errors, inconsistencies, or suspected fraud. "
        "An investigation does not automatically mean that the customer has "
        "done something wrong. Negligence or responsibility for an accident "
        "does not automatically mean that a claim is excluded. The outcome "
        "depends on the actual policy terms, circumstances, and applicable "
        "law. Providing evidence does not guarantee claim approval or payment."
    ),
    "deductible": (
        "A deductible is the amount or portion of a covered loss that "
        "the policyholder may have to pay themselves under the insurance "
        "policy. The insurance company's payment is calculated according "
        "to the deductible and other applicable policy terms. The amount "
        "and how it applies depend on the specific policy. Check your "
        "policy documents or contact the insurance support team for "
        "the exact deductible that applies to your claim."
    ),
    "policy_exclusions": (
        "Policy exclusions are specific situations, events, losses, "
        "or types of damage that an insurance policy does not cover. "
        "Exclusions vary between policies. Some policies may also have "
        "conditions, limits, or exceptions that affect coverage. An "
        "exclusion should be checked against the complete policy wording "
        "and the circumstances of the incident. Do not assume that a "
        "specific loss is excluded just because it is not listed in a "
        "short summary of policy coverage."
    ),
    "claim_rejection": (
        "An insurance claim may be rejected for reasons such as the "
        "incident not being covered by the policy, an applicable "
        "exclusion, an inactive policy, failure to meet a policy "
        "condition, insufficient or inconsistent information, or "
        "misrepresentation. These are general examples, not a conclusion "
        "about any particular claim. The actual reason should be checked "
        "in the insurer's decision or rejection communication. If you "
        "do not understand the decision, contact the insurance support "
        "team and ask for the specific policy term and reason."
    ),
    "settlement_timeline": (
        "The time needed to settle an insurance claim depends on factors "
        "such as the type and complexity of the incident, the documents "
        "provided, the assessment required, any investigation, and the "
        "applicable approval process. Delays may occur when additional "
        "information or documents are needed. Processing-time limits "
        "for individual claim stages are not a guarantee of the total "
        "time needed for claim completion or payment. Check your claim "
        "status and contact the insurance support team if you need an "
        "update."
    ),
    "claim_status": (
        "A claim status indicates the current stage of claim processing. "
        "The statuses used in this application are: "
        "SUBMITTED means your claim has been received successfully. "
        "UNDER_REVIEW means your claim needs further review, which may "
        "include fraud review or a request for additional information. "
        "ASSESSMENT_PENDING means your claim is awaiting assessment. "
        "APPROVAL_PENDING means the assessment recommendation has been "
        "recorded and a final approval decision is awaited. "
        "APPROVED means your claim has received an approval decision. "
        "REJECTED means your claim has received a rejection decision. "
        "SETTLEMENT_PENDING means a settlement record has been created "
        "and payment is pending. "
        "SETTLED means payment has been successfully recorded and "
        "the claim has been settled. "
        "CLOSED means a staff member has formally closed a claim "
        "after settlement payment was completed. "
        "Only settled claims with completed payment can be closed. "
        "PAID is the payment status recorded for a completed settlement, "
        "not a separate claim status. "
        "An approved claim does not necessarily mean payment has "
        "already been completed. "
        "DOCUMENTS_PENDING is a supported claim status intended for "
        "claims awaiting required documents. However, the current "
        "claim workflow does not automatically assign this status."
    ),
    "claim_documents": (
        "The documents required depend on the incident, claim type, "
        "and policy. This application supports four document types: "
        "ACCIDENT_PHOTO (accident photographs), "
        "REPAIR_ESTIMATE (repair estimates), "
        "POLICE_REPORT (police reports), and OTHER. "
        "You can upload documents in PDF, JPG, JPEG, or PNG format. "
        "After upload, a document initially has PENDING verification "
        "status. Authorized staff can mark it VERIFIED, REJECTED, "
        "or RESUBMISSION_REQUIRED. If resubmission is required, "
        "follow the staff review notes and upload the requested "
        "document again. Uploading a document does not guarantee "
        "claim approval or payment."
    ),
    "document_status": (
        "PENDING means the uploaded document is awaiting staff review. "
        "VERIFIED means staff have verified the document. "
        "REJECTED means staff have rejected the document. "
        "RESUBMISSION_REQUIRED means staff require another document "
        "or a corrected replacement. Check the staff review notes "
        "for further instructions."
    ),
    "claim_tracking": (
        "Customers should sign in to their insurance account and open "
        "the My Claims section to check their submitted claims and "
        "available claim status information."
    ),
    "policy": (
        "An insurance policy is an agreement between the policyholder "
        "and the insurance company. It describes the coverage, terms, "
        "conditions, exclusions, premium, and policy period."
    ),
}


def _contains_phrase(question, phrase):
    """Match a complete phrase instead of an arbitrary substring."""

    pattern = r"(?<!\w)" + re.escape(phrase) + r"(?!\w)"
    return re.search(pattern, question) is not None


def get_trusted_knowledge(message):
    """Return relevant verified FAQ information for a customer question."""

    if not isinstance(message, str) or not message.strip():
        return ""

    question = message.lower().replace("_", " ").strip()

    status_answers = {
        "after_approval": (
            (
                "what happens after approval",
                "what happens after my claim is approved",
                "what is the next step after approval",
                "what happens once my claim is approved",
            ),
            (
                "After a claim is approved, a settlement record may be "
                "created. The claim then moves to SETTLEMENT_PENDING. "
                "Once payment is successfully recorded, the claim moves "
                "to SETTLED. Approval alone does not mean payment "
                "has been completed."
            ),
        ),
        "documents_pending": (
            (
                "documents pending",
                "pending documents",
                "why are documents pending",
                "what does documents pending mean",
            ),
            (
                "DOCUMENTS_PENDING is a supported claim status intended for "
                "claims awaiting required documents. However, the current "
                "claim workflow does not automatically assign this status."
            ),
        ),
        "under_review": (
            ("under review",),
            (
                "UNDER_REVIEW means your claim needs further review. "
                "This may include fraud review or a request for "
                "additional information."
            ),
        ),
        "approval_pending": (
            ("approval pending",),
            (
                "APPROVAL_PENDING means the assessment recommendation "
                "has been recorded and a final approval decision "
                "is awaited."
            ),
        ),
        "assessment_pending": (
            ("assessment pending",),
            (
                "ASSESSMENT_PENDING means your claim is awaiting "
                "assessment."
            ),
        ),
        "settlement_pending": (
            ("settlement pending",),
            (
                "SETTLEMENT_PENDING means a settlement record has "
                "been created and payment is pending."
            ),
        ),
        "submitted": (
            ("what does submitted mean", "submitted status"),
            (
                "SUBMITTED means your claim has been received "
                "successfully."
            ),
        ),
        "approved": (
            ("what does approved mean", "approved status"),
            (
                "APPROVED means your claim has received an approval "
                "decision. Payment may still be pending."
            ),
        ),
        "rejected": (
            ("what does rejected mean", "rejected status"),
            (
                "REJECTED means your claim has received a rejection "
                "decision."
            ),
        ),
        "paid": (
            (
                "what does paid mean",
                "payment paid",
                "settlement paid",
            ),
            (
                "PAID is the payment status recorded when settlement "
                "is completed. The corresponding claim status is "
                "SETTLED. PAID is not a separate claim status."
            ),
        ),
        "settled": (
            ("what does settled mean", "settled status"),
            (
                "SETTLED means payment has been successfully recorded "
                "and the claim has been settled."
            ),
        ),
        "closed": (
            (
                "what does closed mean",
                "closed status",
                "claim closed",
            ),
            (
                "CLOSED means a staff member has formally closed "
                "your claim after settlement payment was completed. "
                "Only settled claims with completed payment can "
                "be closed."
            ),
        ),
    }

    # Handle a status code entered by itself.
    exact_status_answers = {
        "submitted": status_answers["submitted"][1],
        "under review": status_answers["under_review"][1],
        "assessment pending": status_answers["assessment_pending"][1],
        "approval pending": status_answers["approval_pending"][1],
        "approved": status_answers["approved"][1],
        "rejected": status_answers["rejected"][1],
        "settlement pending": status_answers["settlement_pending"][1],
        "settled": status_answers["settled"][1],
        "closed": status_answers["closed"][1],
        "documents pending": status_answers["documents_pending"][1],
    }

    normalized_question = question.strip(" \t\r\n?.!,:")

    if normalized_question in exact_status_answers:
        return f"claim_status: {exact_status_answers[normalized_question]}"

    # Check specific questions before the general claim-status FAQ.
    for phrases, answer in status_answers.values():
        if any(_contains_phrase(question, phrase) for phrase in phrases):
            return f"claim_status: {answer}"

    keywords = {
        "deductible": (
            "what is an insurance deductible",
            "what is a deductible",
            "explain deductible",
            "how does a deductible work",
            "what do i pay as a deductible",
        ),
        "policy_exclusions": (
            "what are policy exclusions",
            "what are insurance exclusions",
            "what does policy exclusion mean",
            "what is excluded from insurance coverage",
            "what does my policy exclude",
            "insurance exclusions",
        ),
        "claim_rejection": (
            "why might an insurance claim be rejected",
            "why was my claim rejected",
            "why can an insurance claim be rejected",
            "common reasons for claim rejection",
            "reasons for rejecting an insurance claim",
            "what causes a claim to be rejected",
        ),
        "settlement_timeline": (
            "how long does insurance claim settlement take",
            "how long does claim settlement take",
            "how long will my insurance claim take",
            "when will my claim be settled",
            "how long does it take to settle a claim",
            "why is claim settlement taking so long",
        ),
        "fnol": (
            "fnol",
            "first notice of loss",
        ),
        "insurance_claim": (
            "what is an insurance claim",
            "define an insurance claim",
            "meaning of an insurance claim",
            "what is a claim",
       ),
        "claim_registration": (
            "register a new insurance claim",
            "register a new claim",
            "register claim",
            "claim registration",
            "how do i register",
            "how can i register",
            "how do i file",
            "how can i file",
            "how do i submit a claim",
            "how can i submit a claim",
            "how can i make a claim",
            "how do i make a claim",
            "start a new claim",
            "create a new claim",
            "new insurance claim",
        ),
        "document_status": (
            "document status",
            "document verification",
            "document verified",
            "document rejected",
            "document pending",
            "resubmission required",
            "document resubmission",
        ),
        "claim_process": (
            "claim process",
            "claim procedure",
            "claim stages",
            "how does a claim work",
            "what happens when my claim is submitted",
            "what happens after i submit my claim",
            "what happens after submitting a claim",
            "what happens after claim submission",
            "what happens when a claim is submitted",
            "what happens after i submit my claim",
            "what happens after submitting my claim",
            "what happens after i have submitted my claim",
            "what happens once i submit my claim",
            "what happens next after claim submission",
            "what happens after my claim is submitted",
        ),
                "accident_evidence": (
            "why do insurance companies investigate accidents",
            "why do insurers investigate accidents",
            "why is my accident being investigated",
            "why do insurance companies ask for evidence",
            "why do insurers ask for evidence",
            "why is evidence required after an accident",
            "why do i need to provide evidence",
            "purpose of accident investigation",
            "accident investigation",
            "investigate an accident",
            "investigating accidents",
            "evidence after an accident",
        ),
        "claim_status": (
            "claim status",
            "under review",
            "assessment pending",
            "approval pending",
            "settlement pending",
            "submitted status",
            "approved status",
            "rejected status",
            "settled status",
            "closed status",
            "what does closed mean",
            "claim closed",
            "what does submitted mean",
            "what does under review mean",
            "what does assessment pending mean",
            "what does approval pending mean",
            "what happens after approval",
            "what happens after my claim is approved",
            "what is the next step after approval",
            "what happens once my claim is approved",
            "what does approved mean",
            "what does rejected mean",
            "what does settled mean",
            "what does paid mean",
            "claim approved",
            "claim rejected",
            "claim settled",
            "payment pending",
            "payment completed",
            "payment paid",
            "settlement paid",
        ),
        "claim_documents": (
            "what documents",
            "which documents",
            "required documents",
            "documents required",
            "documents do i need",
            "document do i need",
            "what document",
            "which document",
            "document required",
            "documents should i upload",
            "document should i upload",
            "what can i upload",
            "supported document types",
            "accepted document types",
            "upload document",
            "upload documents",
            "document format",
            "file format",
            "repair estimate",
            "accident photo",
            "police report",
            "proof of loss",
            "supporting evidence",
            "evidence required",
        ),
        "claim_tracking": (
            "track claim",
            "check claim",
            "claim progress",
            "claim update",
        ),
        "policy": (
            "insurance policy",
            "policy meaning",
            "policy coverage",
            "what is a policy",
        ),
    }

    matched_faqs = []

    for faq_key, phrases in keywords.items():
        if any(_contains_phrase(question, phrase) for phrase in phrases):
            matched_faqs.append(
                f"{faq_key}: {INSURANCE_FAQS[faq_key]}"
            )

    return "\n".join(matched_faqs)
