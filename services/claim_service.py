
from contextlib import contextmanager
import json
import secrets
from datetime import date
from decimal import Decimal, InvalidOperation
from services.sla_service import start_sla, complete_sla

from db import get_db_connection

from services.rules_service import (
    evaluate_claim_rules,
    save_rule_evaluations,
    save_fraud_flags,
)

def register_claim(
    customer_id,
    policy_id,
    incident_date,
    incident_description,
    claimed_amount,
):
    """Register a claim against an eligible customer policy."""

    # 1. Validate customer and policy IDs.
    if (
        not isinstance(customer_id, int)
        or isinstance(customer_id, bool)
        or customer_id <= 0
    ):
        raise ValueError("Invalid customer account.")

    if (
        not isinstance(policy_id, int)
        or isinstance(policy_id, bool)
        or policy_id <= 0
    ):
        raise ValueError("Please select a valid insurance policy.")

    # 2. Validate the incident description.
    if not isinstance(incident_description, str):
        raise ValueError("Incident description is required.")

    incident_description = incident_description.strip()

    if not incident_description:
        raise ValueError("Incident description is required.")

    if len(incident_description) > 5000:
        raise ValueError(
            "Incident description must be 5000 characters or fewer."
        )

    # 3. Validate the incident date.
    try:
        incident_date = date.fromisoformat(str(incident_date))
    except (TypeError, ValueError):
        raise ValueError(
            "Enter a valid incident date in YYYY-MM-DD format."
        )

    if incident_date > date.today():
        raise ValueError("Incident date cannot be in the future.")

    # 4. Validate the claimed amount.
    try:
        claimed_amount = Decimal(str(claimed_amount))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Claimed amount must be a valid number.")

    if not claimed_amount.is_finite() or claimed_amount <= 0:
        raise ValueError("Claimed amount must be greater than zero.")

    if claimed_amount.as_tuple().exponent < -2:
        raise ValueError(
            "Claimed amount can have at most two decimal places."
        )

    if claimed_amount >= Decimal("10000000000"):
        raise ValueError("Claimed amount is too large.")

    # 5. Generate a claim reference number.
    claim_number = f"CLM-{secrets.token_hex(6).upper()}"

    # 6. Verify policy eligibility and create the claim atomically.
    with get_db_connection() as connection:
        with connection.transaction():

            policy = connection.execute(
                """
                SELECT policy_id, start_date
                FROM policies
                WHERE policy_id = %s
                  AND customer_id = %s
                  AND status = 'ACTIVE'
                  AND start_date <= %s
                  AND expiry_date >= %s
                FOR UPDATE
                """,
                (
                    policy_id,
                    customer_id,
                    incident_date,
                    incident_date,
                ),
            ).fetchone()

            if policy is None:
                raise ValueError(
                    "The selected policy is not eligible for this claim. "
                    "Check policy ownership, status, and coverage dates."
                )

            # 7. Insert the claim.
            claim = connection.execute(
                """
                INSERT INTO claims (
                    claim_number,
                    policy_id,
                    incident_date,
                    incident_description,
                    claimed_amount,
                    status
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING
                    claim_id,
                    claim_number,
                    policy_id,
                    incident_date,
                    incident_description,
                    claimed_amount,
                    status,
                    created_at
                """,
                (
                    claim_number,
                    policy_id,
                    incident_date,
                    incident_description,
                    claimed_amount,
                    "SUBMITTED",
                ),
            ).fetchone()

            # Start the initial SLA within the claim transaction.
            start_sla(claim[0], "SUBMITTED", connection)

            # 8. Evaluate configurable claim rules.
            rule_evaluation = evaluate_claim_rules(
                customer_id=customer_id,
                claimed_amount=claimed_amount,
                policy_start_date=policy[1],
                incident_date=incident_date,
            )

            # Save rule evaluation results in the same transaction.
            save_rule_evaluations(
                connection,
                claim[0],
                rule_evaluation,
            )

            # Save detected fraud flags in the same transaction.
            save_fraud_flags(
                connection,
                claim[0],
                rule_evaluation,
            )

            # 9. Record the initial status in the history table.
            connection.execute(
                """
                INSERT INTO claim_status_history (
                    claim_id,
                    previous_status,
                    new_status,
                    changed_by,
                    change_reason
                )
                VALUES (%s, %s, %s, %s, %s)
                """,
                (
                    claim[0],
                    None,
                    "SUBMITTED",
                    None,
                    "Initial claim submission",
                ),
            )
            # 10. Save the event to the transactional outbox.
            connection.execute(
                """
                INSERT INTO event_outbox (
                    aggregate_type,
                    aggregate_id,
                    event_type,
                    payload
                )
                VALUES (%s, %s, %s, %s)
                """,
                (
                    "CLAIM",
                    claim[0],
                    "CLAIM_SUBMITTED",
                    json.dumps(
                    {
                        "event_type": "CLAIM_SUBMITTED",
                        "claim": {
                            "claim_id": claim[0],
                            "claim_number": claim[1],
                            "policy_id": claim[2],
                            "incident_date": str(claim[3]),
                            "claimed_amount": str(claim[5]),
                            "status": claim[6],
                        },
                    },
                ),
                ),
            )

    # 10. Publish the claim submission event after the database transaction succeeds.
    new_claim = {
        "claim_id": claim[0],
                    "claim_number": claim[1],
        "policy_id": claim[2],
        "incident_date": claim[3],
        "incident_description": claim[4],
        "claimed_amount": claim[5],
        "status": claim[6],
        "created_at": claim[7],
    }

    return new_claim

def get_customer_claims(customer_id):
    """Return claims belonging to a specific customer."""

    with get_db_connection() as connection:
        claims = connection.execute(
            """
            SELECT
                c.claim_id,
                c.claim_number,
                c.policy_id,
                p.policy_number,
                c.incident_date,
                c.incident_description,
                c.claimed_amount,
                c.status,
                c.created_at
            FROM claims AS c
            JOIN policies AS p
                ON c.policy_id = p.policy_id
            WHERE p.customer_id = %s
            ORDER BY c.created_at DESC
            """,
            (customer_id,),
        ).fetchall()

    return [
        {
            "claim_id": claim[0],
            "claim_number": claim[1],
            "policy_id": claim[2],
            "policy_number": claim[3],
            "incident_date": claim[4],
            "incident_description": claim[5],
            "claimed_amount": claim[6],
            "status": claim[7],
            "created_at": claim[8],
        }
        for claim in claims
    ]

def get_customer_claim_details(customer_id, claim_id):
    """Return one claim only if it belongs to the specified customer."""

    with get_db_connection() as connection:
        claim = connection.execute(
            """
            SELECT
                c.claim_id,
                c.claim_number,
                c.policy_id,
                p.policy_number,
                c.incident_date,
                c.incident_description,
                c.claimed_amount,
                c.status,
                c.fraud_risk_level,
                c.sla_deadline,
                c.created_at,
                c.updated_at
            FROM claims AS c
            JOIN policies AS p
                ON c.policy_id = p.policy_id
            WHERE p.customer_id = %s
              AND c.claim_id = %s
            """,
            (customer_id, claim_id),
        ).fetchone()

    if claim is None:
        return None

    return {
        "claim_id": claim[0],
        "claim_number": claim[1],
        "policy_id": claim[2],
        "policy_number": claim[3],
        "incident_date": claim[4],
        "incident_description": claim[5],
        "claimed_amount": claim[6],
        "status": claim[7],
        "fraud_risk_level": claim[8],
        "sla_deadline": claim[9],
        "created_at": claim[10],
        "updated_at": claim[11],
    }

def get_customer_claim_status_history(customer_id, claim_id):
    """
    Return chronological status history for a claim owned by a customer.

    Only customer-safe status fields are retrieved.
    """

    if (
        not isinstance(customer_id, int)
        or isinstance(customer_id, bool)
        or customer_id <= 0
    ):
        raise ValueError("Invalid customer ID.")

    if (
        not isinstance(claim_id, int)
        or isinstance(claim_id, bool)
        or claim_id <= 0
    ):
        raise ValueError("Invalid claim ID.")

    with get_db_connection() as connection:
        history = connection.execute(
            """
            SELECT
                h.previous_status,
                h.new_status,
                h.changed_at
            FROM claim_status_history AS h
            JOIN claims AS c
                ON h.claim_id = c.claim_id
            JOIN policies AS p
                ON c.policy_id = p.policy_id
            WHERE p.customer_id = %s
              AND c.claim_id = %s
            ORDER BY
                h.changed_at ASC,
                h.history_id ASC
            """,
            (customer_id, claim_id),
        ).fetchall()

    return [
        {
            "previous_status": row[0],
            "new_status": row[1],
            "changed_at": row[2],
        }
        for row in history
    ]


def get_staff_claim_queue():
    """Return claims for authorized staff to review."""

    with get_db_connection() as connection:
        claims = connection.execute(
            """
            SELECT
                c.claim_id,
                c.claim_number,
                p.policy_number,
                c.incident_date,
                c.claimed_amount,
                c.status,
                c.fraud_risk_level,
                c.created_at
            FROM claims AS c
            JOIN policies AS p
                ON p.policy_id = c.policy_id
            ORDER BY
                c.created_at ASC,
                c.claim_id ASC
            """
        ).fetchall()

    return [
        {
            "claim_id": claim[0],
            "claim_number": claim[1],
            "policy_number": claim[2],
            "incident_date": claim[3],
            "claimed_amount": claim[4],
            "status": claim[5],
            "fraud_risk_level": claim[6],
            "created_at": claim[7],
        }
        for claim in claims
    ]


def get_staff_claim_details(claim_id):
    """Return claim details, including settlement information, for staff."""
    if not isinstance(claim_id, int) or isinstance(claim_id, bool) or claim_id <= 0:
        return None

    query = """
        SELECT
            c.claim_id,
            c.claim_number,
            c.policy_id,
            p.policy_number,
            c.incident_date,
            c.incident_description,
            c.claimed_amount,
            c.status,
            c.fraud_risk_level,
            c.fraud_risk_score,
            c.sla_deadline,
            c.created_at,
            c.updated_at,
            s.settlement_id,
            s.approved_amount,
            s.payment_status,
            s.payment_reference,
            s.payment_method,
            s.created_at AS settlement_created_at,
            s.paid_at
        FROM claims c
        JOIN policies p
            ON p.policy_id = c.policy_id
        LEFT JOIN settlements s
            ON s.claim_id = c.claim_id
        WHERE c.claim_id = %s;
    """

    connection = get_db_connection()

    with connection.cursor() as cur:
        cur.execute(query, (claim_id,))
        row = cur.fetchone()

        if row is None:
            return None

        columns = [column.name for column in cur.description]
        return dict(zip(columns, row))


@contextmanager
def _assessment_connection(existing_connection=None):
    """Reuse a supplied connection or manage a new one."""
    if existing_connection is not None:
        yield existing_connection
    else:
        with get_db_connection() as new_connection:
            yield new_connection


def get_claim_supervisor_approvals(claim_id):
    """Return supervisor approvals for a claim in chronological order."""

    if (
        not isinstance(claim_id, int)
        or isinstance(claim_id, bool)
        or claim_id <= 0
    ):
        return []

    query = """
        SELECT
            supervisor_id,
            approved_amount,
            reason,
            approved_at
        FROM claim_supervisor_approvals
        WHERE claim_id = %s
        ORDER BY approved_at, approval_id;
    """

    connection = get_db_connection()

    with connection.cursor() as cur:
        cur.execute(query, (claim_id,))
        rows = cur.fetchall()
        columns = [column.name for column in cur.description]

        return [
            dict(zip(columns, row))
            for row in rows
        ]

def create_claim_assessment(
    claim_id,
    assessor_id,
    damage_description,
    estimated_repair_cost,
    recommendation,
    assessment_notes=None,
    conn=None,
):
    """Save an assessment for a claim."""
    allowed_recommendations = {
        "RECOMMEND_APPROVAL",
        "RECOMMEND_REJECTION",
        "MORE_INFORMATION_REQUIRED",
    }

    if isinstance(claim_id, bool) or not isinstance(claim_id, int) or claim_id <= 0:
        raise ValueError("Invalid claim ID.")

    if isinstance(assessor_id, bool) or not isinstance(assessor_id, int) or assessor_id <= 0:
        raise ValueError("Invalid assessor ID.")

    if not isinstance(damage_description, str) or not damage_description.strip():
        raise ValueError("Damage description is required.")

    if len(damage_description.strip()) > 5000:
        raise ValueError("Damage description is too long.")

    if recommendation not in allowed_recommendations:
        raise ValueError("Invalid assessment recommendation.")

    if assessment_notes is not None:
        if not isinstance(assessment_notes, str):
            raise ValueError("Assessment notes must be text.")
        if len(assessment_notes) > 5000:
            raise ValueError("Assessment notes are too long.")

    try:
        repair_cost = Decimal(str(estimated_repair_cost))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("Estimated repair cost must be a valid number.")

    if not repair_cost.is_finite() or repair_cost < 0:
        raise ValueError("Estimated repair cost cannot be negative.")

    if repair_cost.as_tuple().exponent < -2:
        raise ValueError("Estimated repair cost supports up to two decimal places.")

    if repair_cost >= Decimal("10000000000"):
        raise ValueError("Estimated repair cost is too large.")


    query = """
        SELECT
            c.claim_id,
            c.claim_number,
            c.policy_id,
            p.policy_number,
            c.incident_date,
            c.incident_description,
            c.claimed_amount,
            c.status,
            c.fraud_risk_level,
            c.fraud_risk_score,
            c.sla_deadline,
            c.created_at,
            c.updated_at,
            s.settlement_id,
            s.approved_amount,
            s.payment_status,
            s.payment_reference,
            s.payment_method,
            s.created_at AS settlement_created_at,
            s.paid_at
        FROM claims c
        JOIN policies p
            ON p.policy_id = c.policy_id
        LEFT JOIN settlements s
            ON s.claim_id = c.claim_id
        WHERE c.claim_id = %s;
    """


    with _assessment_connection(conn) as conn:
        with conn.cursor() as cur:
            # Lock the claim while the assessment is processed.
            cur.execute(
                """
                SELECT status, claimed_amount
                FROM claims
                WHERE claim_id = %s
                FOR UPDATE;
                """,
                (claim_id,),
            )
            claim = cur.fetchone()

            if claim is None:
                raise ValueError("Claim not found.")

            previous_status = claim[0]
            claimed_amount = Decimal(str(claim[1]))

            allowed_statuses = {
                "SUBMITTED",
                "UNDER_REVIEW",
                "ASSESSMENT_PENDING",
            }

            if previous_status not in allowed_statuses:
                raise ValueError(
                    "This claim is not currently eligible "
                    "for assessment."
                )

            # Save the assessment.
            cur.execute(
                """
                INSERT INTO assessments (
                    claim_id,
                    assessor_id,
                    damage_description,
                    estimated_repair_cost,
                    recommendation,
                    assessment_notes
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING assessment_id;
                """,
                (
                    claim_id,
                    assessor_id,
                    damage_description.strip(),
                    repair_cost,
                    recommendation,
                    assessment_notes.strip() if assessment_notes else None,
                ),
            )
            result = cur.fetchone()
            assessment_id = result[0]

            # Keep claims with unresolved fraud flags under review.
            cur.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM fraud_flags
                    WHERE claim_id = %s
                      AND review_status IN ('OPEN', 'UNDER_REVIEW')
                );
                """,
                (claim_id,),
            )

            has_unresolved_fraud_flags = cur.fetchone()[0]

            auto_approved = False
            system_approval_reason = (
                "Automatically approved by the system: the original "
                "claimed amount and estimated repair cost are within "
                "the saved AUTO_APPROVE_LIMIT; supervisor review is "
                "not required; and no unresolved fraud flags exist."
            )

            # Consider auto-approval only for an approval recommendation
            # when no unresolved fraud flags exist.
            if (
                recommendation == "RECOMMEND_APPROVAL"
                and not has_unresolved_fraud_flags
            ):
                cur.execute(
                    """
                    SELECT DISTINCT ON (r.rule_code)
                        r.rule_code,
                        re.triggered,
                        re.evaluated_value
                    FROM rule_evaluations AS re
                    JOIN rules AS r ON r.rule_id = re.rule_id
                    WHERE re.claim_id = %s
                      AND r.rule_code IN (
                          'AUTO_APPROVE_LIMIT',
                          'SUPERVISOR_REVIEW_LIMIT'
                      )
                    ORDER BY
                        r.rule_code,
                        re.evaluated_at DESC,
                        re.evaluation_id DESC;
                    """,
                    (claim_id,),
                )

                saved_evaluations = {
                    row[0]: (row[1], row[2])
                    for row in cur.fetchall()
                }
                auto_evaluation = saved_evaluations.get(
                    "AUTO_APPROVE_LIMIT"
                )
                supervisor_evaluation = saved_evaluations.get(
                    "SUPERVISOR_REVIEW_LIMIT"
                )

                if (
                    auto_evaluation is not None
                    and supervisor_evaluation is not None
                    and auto_evaluation[0] is True
                    and supervisor_evaluation[0] is False
                    and auto_evaluation[1] is not None
                ):
                    auto_limit = Decimal(str(auto_evaluation[1]))
                    financial_ceiling = Decimal("10000.00")
                    effective_auto_limit = min(
                        auto_limit,
                        financial_ceiling,
                    )

                    if (
                        claimed_amount <= effective_auto_limit
                        and repair_cost <= effective_auto_limit
                    ):
                        cur.execute(
                            """
                            SELECT EXISTS (
                                SELECT 1
                                FROM claim_decisions
                                WHERE claim_id = %s
                            );
                            """,
                            (claim_id,),
                        )

                        has_existing_decision = cur.fetchone()[0]

                        if not has_existing_decision:
                            cur.execute(
                                """
                                INSERT INTO claim_decisions (
                                    claim_id,
                                    approver_id,
                                    decision,
                                    reason,
                                    approved_amount
                                )
                                VALUES (%s, NULL, 'APPROVED', %s, %s);
                                """,
                                (
                                    claim_id,
                                    system_approval_reason,
                                    repair_cost,
                                ),
                            )
                            auto_approved = True

            # Fraud review takes priority over automatic approval.
            if has_unresolved_fraud_flags:
                new_status = "UNDER_REVIEW"
            elif auto_approved:
                new_status = "APPROVED"
            elif recommendation in {
                "RECOMMEND_APPROVAL",
                "RECOMMEND_REJECTION",
            }:
                new_status = "APPROVAL_PENDING"
            else:
                new_status = "UNDER_REVIEW"

            # Update the claim only when its status changes.
            if previous_status != new_status:
                cur.execute(
                    """
                    UPDATE claims
                    SET status = %s,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE claim_id = %s;
                    """,
                    (new_status, claim_id),
                )

                cur.execute(
                    """
                    INSERT INTO claim_status_history (
                        claim_id,
                        previous_status,
                        new_status,
                        changed_by,
                        change_reason
                    )
                    VALUES (%s, %s, %s, %s, %s);
                    """,
                    (
                        claim_id,
                        previous_status,
                        new_status,
                        None if auto_approved else assessor_id,
                        (
                            system_approval_reason
                            if auto_approved
                            else (
                                "Claim status updated after assessment: "
                                + recommendation
                            )
                        ),
                    ),
                )

                # Complete the SLA for the previous stage.
                complete_sla(claim_id, previous_status, conn)

                # Auto-approved claims skip the approval-pending stage.
                if not auto_approved:
                    start_sla(claim_id, new_status, conn)

    return assessment_id

def get_claim_assessments(claim_id):
    """Retrieve assessment history for a specific claim."""
    if not isinstance(claim_id, int) or claim_id <= 0:
        raise ValueError("Invalid claim ID.")

    query = """
        SELECT
            a.assessment_id,
            a.claim_id,
            a.damage_description,
            a.estimated_repair_cost,
            a.recommendation,
            a.assessment_notes,
            a.assessed_at,
            u.username AS assessor_username,
            u.full_name AS assessor_name
        FROM assessments AS a
        LEFT JOIN users AS u
            ON u.user_id = a.assessor_id
        WHERE a.claim_id = %s
        ORDER BY a.assessed_at DESC, a.assessment_id DESC;
    """

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (claim_id,))
            rows = cur.fetchall()

    column_names = [
        "assessment_id",
        "claim_id",
        "damage_description",
        "estimated_repair_cost",
        "recommendation",
        "assessment_notes",
        "assessed_at",
        "assessor_username",
        "assessor_name",
    ]

    return [
        dict(zip(column_names, row))
        for row in rows
    ]

def record_claim_decision(
    claim_id,
    approver_id,
    decision,
    reason,
    approved_amount=None,
    conn=None,
):
    """Record a claim decision with role-based financial approval controls."""

    allowed_decisions = {
        "APPROVED": "APPROVED",
        "REJECTED": "REJECTED",
        "MORE_INFORMATION_REQUIRED": "UNDER_REVIEW",
    }

    if (
        isinstance(claim_id, bool)
        or not isinstance(claim_id, int)
        or claim_id <= 0
    ):
        raise ValueError("Invalid claim ID.")

    if (
        isinstance(approver_id, bool)
        or not isinstance(approver_id, int)
        or approver_id <= 0
    ):
        raise ValueError("Invalid approver ID.")

    if decision not in allowed_decisions:
        raise ValueError("Invalid claim decision.")

    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("A decision reason is required.")

    reason = reason.strip()
    if len(reason) > 5000:
        raise ValueError("Decision reason is too long.")

    amount = None

    if decision == "APPROVED":
        try:
            amount = Decimal(str(approved_amount))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError(
                "A valid approval amount is required."
            ) from None

        if not amount.is_finite() or amount <= 0:
            raise ValueError(
                "The approval amount must be greater than zero."
            )

        if amount.as_tuple().exponent < -2:
            raise ValueError(
                "The approval amount cannot have more than "
                "two decimal places."
            )

        if amount >= Decimal("10000000000"):
            raise ValueError("The approval amount is too large.")

    elif approved_amount not in (None, ""):
        raise ValueError(
            "An approval amount is only allowed for an approval decision."
        )

    new_status = allowed_decisions[decision]

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            # Lock the claim to prevent concurrent decisions.
            cur.execute(
                """
                SELECT status, claimed_amount
                FROM claims
                WHERE claim_id = %s
                FOR UPDATE;
                """,
                (claim_id,),
            )
            claim = cur.fetchone()

            if claim is None:
                raise ValueError("Claim not found.")

            previous_status = claim[0]

            if previous_status != "APPROVAL_PENDING":
                raise ValueError(
                    "Claim must be in APPROVAL_PENDING status "
                    "before a decision can be recorded."
                )

            # Verify the approver's current active roles.
            cur.execute(
                """
                SELECT r.role_name
                FROM users u
                JOIN user_roles ur ON ur.user_id = u.user_id
                JOIN roles r ON r.role_id = ur.role_id
                WHERE u.user_id = %s
                  AND u.is_active = TRUE
                ORDER BY r.role_name;
                """,
                (approver_id,),
            )
            roles = {row[0] for row in cur.fetchall()}

            if not roles.intersection(
                {"Claims Adjuster", "Claims Supervisor"}
            ):
                raise ValueError(
                    "Only Claims Adjusters or Claims Supervisors "
                    "can record claim decisions."
                )

            is_supervisor = "Claims Supervisor" in roles
            if decision == "APPROVED":
                # Enforce the saved supervisor-review rule for this claim.
                cur.execute(
                    """
                    SELECT re.triggered
                    FROM rule_evaluations AS re
                    JOIN rules AS r ON r.rule_id = re.rule_id
                    WHERE re.claim_id = %s
                      AND r.rule_code = 'SUPERVISOR_REVIEW_LIMIT'
                    ORDER BY re.evaluated_at DESC, re.evaluation_id DESC
                    LIMIT 1;
                    """,
                    (claim_id,),
                )
                supervisor_rule = cur.fetchone()

                if supervisor_rule is None:
                    raise ValueError(
                        "Supervisor review rule evaluation is missing; "
                        "approval cannot proceed."
                    )

                if supervisor_rule[0] and not is_supervisor:
                    raise ValueError(
                        "The claim's business rules require a "
                        "Claims Supervisor to approve it."
                    )
            if decision == "APPROVED":
                if amount > Decimal("10000") and not is_supervisor:
                    raise ValueError(
                        "Claims Adjusters can approve up to 10000 only. "
                        "A Claims Supervisor is required for this amount."
                    )

                if amount > Decimal("100000") and not is_supervisor:
                    raise ValueError(
                        "A Claims Supervisor is required for "
                        "high-value claim approval."
                    )

            # An assessment must exist before any decision.
            cur.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM assessments
                    WHERE claim_id = %s
                );
                """,
                (claim_id,),
            )

            if not cur.fetchone()[0]:
                raise ValueError(
                    "An assessment is required before a decision."
                )

            # Approved settlement cannot exceed the claim or latest assessment.
            if decision == "APPROVED":
                claimed_amount = Decimal(str(claim[1]))

                cur.execute(
                    """
                    SELECT estimated_repair_cost
                    FROM assessments
                    WHERE claim_id = %s
                    ORDER BY assessed_at DESC, assessment_id DESC
                    LIMIT 1;
                    """,
                    (claim_id,),
                )
                latest_assessment = cur.fetchone()

                if latest_assessment is None:
                    raise ValueError(
                        "An assessment is required before approval."
                    )

                repair_cost = Decimal(str(latest_assessment[0]))

                if amount > claimed_amount:
                    raise ValueError(
                        "The approval amount cannot exceed the claimed amount."
                    )

                if amount > repair_cost:
                    raise ValueError(
                        "The approval amount cannot exceed the latest assessed repair cost."
                    )

            # Approval is blocked while fraud flags are unresolved.
            if decision == "APPROVED":
                cur.execute(
                    """
                    SELECT EXISTS (
                        SELECT 1
                        FROM fraud_flags
                        WHERE claim_id = %s
                          AND review_status IN ('OPEN', 'UNDER_REVIEW')
                    );
                    """,
                    (claim_id,),
                )

                if cur.fetchone()[0]:
                    raise ValueError(
                        "Claim approval is blocked because unresolved "
                        "fraud flags require review."
                    )

            # Claims above 100000 require two distinct supervisors.
            if decision == "APPROVED" and amount > Decimal("100000"):
                if not is_supervisor:
                    raise ValueError(
                        "Two Claims Supervisor approvals are required "
                        "for amounts above 100000."
                    )

                cur.execute(
                    """
                    SELECT supervisor_id, approved_amount
                    FROM claim_supervisor_approvals
                    WHERE claim_id = %s
                    ORDER BY approved_at, approval_id
                    FOR UPDATE;
                    """,
                    (claim_id,),
                )
                existing_approvals = cur.fetchall()

                if len(existing_approvals) >= 2:
                    raise ValueError(
                        "The required supervisor approvals "
                        "have already been recorded."
                    )

                if existing_approvals:
                    first_supervisor_id, first_amount = existing_approvals[0]

                    if first_supervisor_id == approver_id:
                        raise ValueError(
                            "A different Claims Supervisor must provide "
                            "the second approval."
                        )

                    if first_amount != amount:
                        raise ValueError(
                            "The second supervisor must approve "
                            "the exact same amount."
                        )

                cur.execute(
                    """
                    INSERT INTO claim_supervisor_approvals (
                        claim_id,
                        supervisor_id,
                        approved_amount,
                        reason
                    )
                    VALUES (%s, %s, %s, %s);
                    """,
                    (claim_id, approver_id, amount, reason),
                )

                if not existing_approvals:
                    return {
                        "status": "PENDING_SECOND_APPROVAL",
                        "decision_id": None,
                    }

            # Record the final decision, including the approved amount.
            cur.execute(
                """
                INSERT INTO claim_decisions (
                    claim_id,
                    approver_id,
                    decision,
                    reason,
                    approved_amount
                )
                VALUES (%s, %s, %s, %s, %s)
                RETURNING decision_id;
                """,
                (
                    claim_id,
                    approver_id,
                    decision,
                    reason,
                    amount,
                ),
            )
            decision_id = cur.fetchone()[0]

            # Update the claim's current status.
            cur.execute(
                """
                UPDATE claims
                SET status = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE claim_id = %s;
                """,
                (new_status, claim_id),
            )

            # Maintain the status audit trail.
            cur.execute(
                """
                INSERT INTO claim_status_history (
                    claim_id,
                    previous_status,
                    new_status,
                    changed_by,
                    change_reason
                )
                VALUES (%s, %s, %s, %s, %s);
                """,
                (
                    claim_id,
                    previous_status,
                    new_status,
                    approver_id,
                    reason,
                ),
            )


            # Queue a customer notification for final approval or rejection.
            if decision in ("APPROVED", "REJECTED"):
                notification_event_type = (
                    "CLAIM_APPROVED"
                    if decision == "APPROVED"
                    else "CLAIM_REJECTED"
                )

                notification_payload = {
                    "event_type": notification_event_type,
                    "claim": {
                        "claim_id": claim_id,
                        "status": new_status,
                    },
                }

                cur.execute(
                    """
                    INSERT INTO event_outbox (
                        aggregate_type,
                        aggregate_id,
                        event_type,
                        payload
                    )
                    VALUES (%s, %s, %s, %s);
                    """,
                    (
                        "CLAIM",
                        claim_id,
                        notification_event_type,
                        json.dumps(notification_payload),
                    ),
                )


    return decision_id
