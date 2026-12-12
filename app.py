import os

from datetime import date
from functools import wraps

from flask import (
    Flask,
    render_template,
    request,
    session,
    redirect,
    url_for,
    g,
    jsonify,
)

from flask_wtf.csrf import CSRFProtect
from dotenv import load_dotenv
from uuid import uuid4

from services.customer_service import (
    register_customer,
)

from services.auth_service import (
    authenticate_customer,
    authenticate_staff,
    get_current_staff_roles,
)

from services.document_service import (
    upload_claim_document,
    get_claim_documents,

    get_staff_claim_documents,
    review_claim_document,
)

from services.vehicle_service import (
    register_vehicle,
    get_customer_vehicles,
)

from services.policy_service import (
    create_policy,
    get_customer_policies,
    get_customer_claimable_policies,
    get_pending_policies,
    get_policy_by_id,
    approve_policy,
    reject_policy,
)

from services.claim_service import (
    register_claim,
    get_customer_claims,
    get_customer_claim_details,
    get_staff_claim_queue,
    get_staff_claim_details,
    get_claim_supervisor_approvals,
    create_claim_assessment,
    get_claim_assessments,
    record_claim_decision,
)

from services.rules_service import (
    get_claim_fraud_flags,
    resolve_fraud_flag,
)

from db import (
    get_db_connection,
)

from services.settlement_service import (
    create_settlement,
    process_payment,
    close_settled_claim,
)

from services.reporting_service import (
    get_management_report,
)

from services.chatbot_service import (
    get_customer_chat_context,
    answer_customer_question,
    resolve_customer_follow_up,
    answer_customer_follow_up,
    answer_claim_specific_question,
)
from services.chatbot_knowledge import get_trusted_knowledge
from services.ollama_service import generate_chat_response

# ============================================================
# APPLICATION CONFIGURATION
# ============================================================

load_dotenv()


app = Flask(__name__)
# ============================================================
# REQUEST CORRELATION ID
# ============================================================

@app.before_request
def assign_correlation_id():
    """Assign a unique ID to each incoming request."""

    g.correlation_id = str(uuid4())

    app.logger.info(
        "request_started correlation_id=%s method=%s path=%s",
        g.correlation_id,
        request.method,
        request.path,
    )


@app.after_request
def add_correlation_id(response):
    """Return the request ID in the response headers."""

    response.headers["X-Correlation-ID"] = (
        g.correlation_id
    )

    return response

# ------------------------------------------------------------
# Flask secret key
# ------------------------------------------------------------

app.config["SECRET_KEY"] = os.getenv(
    "FLASK_SECRET_KEY"
)

if not app.config["SECRET_KEY"]:
    raise RuntimeError(
        "FLASK_SECRET_KEY is missing from the environment."
    )


# ------------------------------------------------------------
# Session configuration
# ------------------------------------------------------------

app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

app.config["SESSION_COOKIE_SECURE"] = (
    os.getenv("SESSION_COOKIE_SECURE", "False").strip().lower()
    in ("true", "1", "yes")
)


# ------------------------------------------------------------
# File upload configuration
# ------------------------------------------------------------

app.config["CLAIM_UPLOAD_FOLDER"] = os.path.join(
    app.root_path,
    "private_uploads",
    "claims",
)

app.config["MAX_CONTENT_LENGTH"] = (
    5 * 1024 * 1024
)


# ------------------------------------------------------------
# CSRF protection
# ------------------------------------------------------------

csrf = CSRFProtect(app)


# ============================================================
# STAFF ROLE PROTECTION
# ============================================================

def staff_required(*allowed_roles):
    """Require an active staff account with an assigned role."""

    def decorator(view_function):

        @wraps(view_function)
        def wrapped_view(*args, **kwargs):

            user_id = session.get(
                "staff_user_id"
            )

            if not isinstance(user_id, int):

                return redirect(
                    url_for(
                        "staff_login_page"
                    )
                )

            try:

                current_roles = (
                    get_current_staff_roles(
                        user_id
                    )
                )

            except Exception:

                app.logger.exception(
                    "Failed to verify current staff permissions"
                )

                return (
                    "Staff permissions could not "
                    "be verified.",
                    503,
                )

            if not current_roles:

                session.pop(
                    "staff_user_id",
                    None,
                )

                session.pop(
                    "staff_username",
                    None,
                )

                session.pop(
                    "staff_name",
                    None,
                )

                session.pop(
                    "staff_roles",
                    None,
                )

                return redirect(
                    url_for(
                        "staff_login_page"
                    )
                )

            if not any(
                role in current_roles
                for role in allowed_roles
            ):

                return (
                    "You do not have permission "
                    "to access this page.",
                    403,
                )

            return view_function(
                *args,
                **kwargs,
            )

        return wrapped_view

    return decorator


# ============================================================
# CUSTOMER REGISTRATION
# ============================================================

@app.route(
    "/register",
    methods=["GET", "POST"],
)
def register_page():

    if request.method == "POST":

        try:

            register_customer(
                full_name=request.form.get(
                    "full_name",
                    "",
                ),
                email=request.form.get(
                    "email",
                    "",
                ),
                phone=request.form.get(
                    "phone",
                    "",
                ),
                password=request.form.get(
                    "password",
                    "",
                ),
            )

            return render_template(
                "registration_success.html"
            ), 201

        except ValueError as error:

            return render_template(
                "register.html",
                error_message=str(error),
            ), 400

        except Exception:

            app.logger.exception(
                "Customer registration failed"
            )

            return (
                "Registration could not be completed. "
                "Please try again.",
                500,
            )

    return render_template(
        "register.html"
    )


# ============================================================
# CUSTOMER LOGIN
# ============================================================

@app.route(
    "/login",
    methods=["GET", "POST"],
)
def login_page():

    if request.method == "POST":

        email = request.form.get(
            "email",
            "",
        )

        password = request.form.get(
            "password",
            "",
        )

        try:

            customer = authenticate_customer(
                email,
                password,
            )

            if customer is None:

                return render_template(
                    "login.html",
                    error_message=(
                        "Invalid email or password."
                    ),
                ), 401

            session.clear()

            session["customer_id"] = (
                customer["customer_id"]
            )

            session["customer_name"] = (
                customer["full_name"]
            )

            session["customer_email"] = (
                customer["email"]
            )

            return redirect(
                url_for(
                    "customer_dashboard"
                )
            )

        except Exception:

            app.logger.exception(
                "Customer login failed"
            )

            return (
                "Login could not be completed. "
                "Please try again.",
                500,
            )

    return render_template(
        "login.html"
    )


# ============================================================
# STAFF LOGIN
# ============================================================

@app.route(
    "/staff/login",
    methods=["GET", "POST"],
)
def staff_login_page():

    if request.method == "POST":

        username = request.form.get(
            "username",
            "",
        )

        password = request.form.get(
            "password",
            "",
        )

        try:

            staff = authenticate_staff(
                username,
                password,
            )

            if staff is None:

                return render_template(
                    "staff_login.html",
                    error_message=(
                        "Invalid username or password."
                    ),
                ), 401

            # Clear old customer/staff session data
            # only after successful authentication.
            session.clear()

            session["staff_user_id"] = (
                staff["user_id"]
            )

            session["staff_username"] = (
                staff["username"]
            )

            session["staff_name"] = (
                staff["full_name"]
            )

            session["staff_roles"] = (
                staff["roles"]
            )

            return redirect(
                url_for(
                    "staff_dashboard"
                )
            )

        except Exception:

            app.logger.exception(
                "Staff login failed"
            )

            return (
                "Login could not be completed. "
                "Please try again.",
                500,
            )

    return render_template(
        "staff_login.html"
    )


# ============================================================
# STAFF DASHBOARD
# ============================================================

@app.route(
    "/staff/dashboard"
)
@staff_required(
    "Claims Officer",
    "Claims Assessor",
    "Claims Approver",
    "System Administrator",
    "Finance",
)
def staff_dashboard():

    try:

        claims = get_staff_claim_queue()

        pending_policies = (
            get_pending_policies()
        )

        return render_template(
            "staff_dashboard.html",
            staff_name=session.get(
                "staff_name",
                "Staff Member",
            ),
            staff_roles=session.get(
                "staff_roles",
                [],
            ),
            claims=claims,
            pending_policies=pending_policies,
        )

    except Exception:

        app.logger.exception(
            "Failed to load staff dashboard"
        )

        return (
            "Staff dashboard could not be loaded. "
            "Please try again.",
            500,
        )


# ============================================================
# MANAGEMENT REPORTS
# ============================================================

@app.route("/staff/reports", methods=["GET"])
@staff_required(
    "Claims Officer",
    "Claims Assessor",
    "Claims Approver",
    "System Administrator",
    "Finance",
)
def management_reports_page():
    """Display aggregate, read-only management reports."""

    start_date = request.args.get("start_date", "").strip() or None
    end_date = request.args.get("end_date", "").strip() or None

    try:
        parsed_start = date.fromisoformat(start_date) if start_date else None
        parsed_end = date.fromisoformat(end_date) if end_date else None

        if (
            (start_date and parsed_start.isoformat() != start_date)
            or (end_date and parsed_end.isoformat() != end_date)
        ):
            raise ValueError("Date must use YYYY-MM-DD format.")

    except ValueError:
        return "Invalid date. Use YYYY-MM-DD format.", 400

    if parsed_start and parsed_end and parsed_start > parsed_end:
        return "Start date cannot be after end date.", 400

    try:
        report = get_management_report(
            start_date=start_date,
            end_date=end_date,
        )

        return render_template(
            "management_reports.html",
            staff_name=session.get("staff_name", "Staff Member"),
            staff_roles=session.get("staff_roles", []),
            report=report,
            start_date=start_date or "",
            end_date=end_date or "",
        )

    except Exception:
        app.logger.exception("Failed to load management reports")
        return (
            "Management reports could not be loaded. Please try again.",
            500,
        )


# ============================================================
# POLICY DETAILS
# ============================================================

@app.route(
    "/staff/policies/<int:policy_id>",
    methods=["GET"],
)
@staff_required(
    "Claims Approver"
)
def staff_policy_details_page(
    policy_id
):

    try:

        policy = get_policy_by_id(
            policy_id
        )

        if policy is None:

            return (
                "Policy not found.",
                404,
            )

        return render_template(
            "staff_policy_details.html",
            policy=policy,
            staff_name=session.get(
                "staff_name",
                "Staff Member",
            ),
            staff_roles=session.get(
                "staff_roles",
                [],
            ),
        )

    except Exception:

        app.logger.exception(
            "Failed to load staff policy details"
        )

        return (
            "Policy details could not be loaded. "
            "Please try again.",
            500,
        )


# ============================================================
# POLICY DECISION
#
# ONE ENDPOINT FOR BOTH APPROVE AND REJECT
# ============================================================

@app.route(
    "/staff/policies/<int:policy_id>/decision",
    methods=["POST"],
)
@staff_required(
    "Claims Approver"
)
def policy_decision_route(
    policy_id
):

    decision = request.form.get(
        "decision",
        "",
    ).strip().lower()

    if decision not in {
        "approve",
        "reject",
    }:

        return (
            "Invalid policy decision.",
            400,
        )

    try:

        if decision == "approve":

            policy = approve_policy(
                policy_id
            )

            app.logger.info(
                "Policy %s approved by staff user %s",
                policy["policy_number"],
                session["staff_user_id"],
            )

        else:

            policy = reject_policy(
                policy_id
            )

            app.logger.info(
                "Policy %s rejected by staff user %s",
                policy["policy_number"],
                session["staff_user_id"],
            )

        return redirect(
            url_for(
                "staff_dashboard"
            )
        )

    except ValueError as exc:

        return (
            str(exc),
            400,
        )

    except Exception:

        app.logger.exception(
            "Failed to process policy decision "
            "for policy %s",
            policy_id,
        )

        return (
            "Policy decision could not be completed. "
            "Please try again.",
            500,
        )


# ============================================================
# STAFF CLAIM DETAILS
# ============================================================

@app.route(
    "/staff/claims/<int:claim_id>"
)
@staff_required(
    "Claims Officer",
    "Claims Assessor",
    "Claims Approver",
    "System Administrator",
    "Finance",
)
def staff_claim_details_page(
    claim_id
):

    try:

        claim = get_staff_claim_details(
            claim_id
        )

        if claim is None:

            return (
                "Claim not found.",
                404,
            )

        documents = (
            get_staff_claim_documents(
                claim_id
            )
        )

        assessments = (
            get_claim_assessments(
                claim_id
            )
        )

        fraud_flags = (
            get_claim_fraud_flags(
                claim_id
            )
        )
        supervisor_approvals = (
            get_claim_supervisor_approvals(claim_id)
        )

        return render_template(
            "staff_claim_details.html",
            claim=claim,
            documents=documents,
            assessments=assessments,
            fraud_flags=fraud_flags,
            staff_name=session.get(
                "staff_name",
                "Staff Member",
            ),
            staff_roles=get_current_staff_roles(
    session["staff_user_id"]
),
        )

    except Exception:

        app.logger.exception(
            "Failed to load staff claim details"
        )

        return (
            "Claim details could not be loaded. "
            "Please try again.",
            500,
        )

# ============================================================
# FRAUD FLAG REVIEW
# ============================================================

@app.route(
    "/staff/claims/<int:claim_id>/fraud-flags/<int:fraud_flag_id>/review",
    methods=["POST"],
)
@staff_required("Claims Approver")
def review_fraud_flag_page(
    claim_id,
    fraud_flag_id,
):

    review_notes = request.form.get(
        "review_notes",
        "",
    ).strip()

    if not review_notes:
        return (
            "Review notes are required.",
            400,
        )

    try:

        claim = get_staff_claim_details(
            claim_id
        )

        if claim is None:
            return (
                "Claim not found.",
                404,
            )

        fraud_flags = get_claim_fraud_flags(
            claim_id
        )

        fraud_flag_exists = any(
            flag["fraud_flag_id"] == fraud_flag_id
            for flag in fraud_flags
        )

        if not fraud_flag_exists:
            return (
                "Fraud flag not found for this claim.",
                404,
            )

        resolve_fraud_flag(
            fraud_flag_id=fraud_flag_id,
            reviewer_id=session["staff_user_id"],
            review_notes=review_notes,
        )

        app.logger.info(
            "Fraud flag %s resolved for claim %s by staff user %s",
            fraud_flag_id,
            claim_id,
            session["staff_user_id"],
        )

        return redirect(
            url_for(
                "staff_claim_details_page",
                claim_id=claim_id,
            )
        )

    except ValueError as exc:

        return (
            str(exc),
            400,
        )

    except Exception:

        app.logger.exception(
            "Failed to review fraud flag %s for claim %s",
            fraud_flag_id,
            claim_id,
        )

        return (
            "Fraud flag review could not be completed. "
            "Please try again.",
            500,
        )
# ============================================================
# CLAIM ASSESSMENT
# ============================================================

@app.route(
    "/staff/claims/<int:claim_id>/assessment",
    methods=["POST"],
)
@staff_required(
    "Claims Assessor"
)
def submit_claim_assessment(
    claim_id
):

    damage_description = request.form.get(
        "damage_description",
        "",
    ).strip()

    estimated_repair_cost = request.form.get(
        "estimated_repair_cost",
        "",
    ).strip()

    recommendation = request.form.get(
        "recommendation",
        "",
    ).strip()

    assessment_notes = request.form.get(
        "assessment_notes",
        "",
    ).strip()

    if not damage_description:

        return (
            "Damage description is required.",
            400,
        )

    if not estimated_repair_cost:

        return (
            "Estimated repair cost is required.",
            400,
        )

    try:

        assessment_id = (
            create_claim_assessment(
                claim_id=claim_id,
                assessor_id=session[
                    "staff_user_id"
                ],
                damage_description=(
                    damage_description
                ),
                estimated_repair_cost=(
                    estimated_repair_cost
                ),
                recommendation=recommendation,
                assessment_notes=(
                    assessment_notes or None
                ),
            )
        )

    except ValueError as exc:

        return (
            str(exc),
            400,
        )

    except Exception:

        app.logger.exception(
            "Failed to save assessment "
            "for claim %s",
            claim_id,
        )

        return (
            "Unable to save the assessment. "
            "Please try again.",
            500,
        )

    app.logger.info(
        "Assessment %s created for claim %s",
        assessment_id,
        claim_id,
    )

    return redirect(
        url_for(
            "staff_claim_details_page",
            claim_id=claim_id,
        )
    )


# ============================================================
# CLAIM DECISION
# ============================================================

@app.route(
    "/staff/claims/<int:claim_id>/decision",
    methods=["POST"],
)
@staff_required(
    "Claims Adjuster",
    "Claims Supervisor",
)
def submit_claim_decision(claim_id):

    decision = request.form.get(
        "decision",
        "",
    ).strip()

    reason = request.form.get(
        "reason",
        "",
    ).strip()

    approved_amount = request.form.get(
        "approved_amount",
        "",
    ).strip()

    if not decision:
        return (
            "A claim decision is required.",
            400,
        )

    if not reason:
        return (
            "A decision reason is required.",
            400,
        )

    try:
        result = record_claim_decision(
            claim_id=claim_id,
            approver_id=session["staff_user_id"],
            decision=decision,
            reason=reason,
            approved_amount=(
                approved_amount
                if decision == "APPROVED"
                else None
            ),
        )

    except ValueError as exc:
        return (
            str(exc),
            400,
        )

    except Exception:
        app.logger.exception(
            "Failed to record decision "
            "for claim %s",
            claim_id,
        )

        return (
            "Unable to record the claim decision. "
            "Please try again.",
            500,
        )

    if (
        isinstance(result, dict)
        and result.get("status")
        == "PENDING_SECOND_APPROVAL"
    ):
        app.logger.info(
            "First supervisor approval recorded "
            "for claim %s; awaiting second approval",
            claim_id,
        )

        return redirect(
            url_for(
                "staff_claim_details_page",
                claim_id=claim_id,
            )
        )

    app.logger.info(
        "Decision %s recorded for claim %s",
        result,
        claim_id,
    )

    return redirect(
        url_for(
            "staff_claim_details_page",
            claim_id=claim_id,
        )
    )


# ============================================================
# SETTLEMENT
# ============================================================

@app.route(
    "/staff/claims/<int:claim_id>/settlement",
    methods=["POST"],
)
@staff_required(
    "Finance"
)
def create_claim_settlement_page(
    claim_id
):

    amount_text = request.form.get(
        "approved_amount",
        "",
    ).strip()

    if not amount_text:

        return (
            "An approved settlement amount "
            "is required.",
            400,
        )

    try:

        settlement_id = (
            create_settlement(
                claim_id=claim_id,
                approved_amount=amount_text,
                created_by=session[
                    "staff_user_id"
                ],
            )
        )

    except ValueError as exc:

        return (
            str(exc),
            400,
        )

    except Exception:

        app.logger.exception(
            "Failed to create settlement "
            "for claim %s",
            claim_id,
        )

        return (
            "Unable to create the settlement. "
            "Please try again.",
            500,
        )

    app.logger.info(
        "Settlement %s created for claim %s",
        settlement_id,
        claim_id,
    )

    return redirect(
        url_for(
            "staff_claim_details_page",
            claim_id=claim_id,
        )
    )


# ============================================================
# SETTLEMENT PAYMENT
# ============================================================

@app.route(
    "/staff/settlements/<int:settlement_id>/payment",
    methods=["POST"],
)
@staff_required(
    "Finance"
)
def process_settlement_payment_page(
    settlement_id
):

    payment_reference = request.form.get(
        "payment_reference",
        "",
    ).strip()

    payment_method = request.form.get(
        "payment_method",
        "",
    ).strip()

    if (
        not payment_reference
        or not payment_method
    ):

        return (
            "Payment reference and payment method "
            "are required.",
            400,
        )

    try:

        with get_db_connection() as conn:

            with conn.cursor() as cur:

                cur.execute(
                    """
                    SELECT claim_id
                    FROM settlements
                    WHERE settlement_id = %s
                    """,
                    (
                        settlement_id,
                    ),
                )

                row = cur.fetchone()

        if row is None:

            return (
                "Settlement not found.",
                404,
            )

        claim_id = row[0]

        process_payment(
            settlement_id=settlement_id,
            payment_reference=(
                payment_reference
            ),
            payment_method=payment_method,
            processed_by=session[
                "staff_user_id"
            ],
        )

    except ValueError as exc:

        return (
            str(exc),
            400,
        )

    except Exception:

        app.logger.exception(
            "Failed to process payment "
            "for settlement %s",
            settlement_id,
        )

        return (
            "Unable to record the payment. "
            "Please try again.",
            500,
        )

    app.logger.info(
        "Payment recorded for settlement %s",
        settlement_id,
    )

    return redirect(
        url_for(
            "staff_claim_details_page",
            claim_id=claim_id,
        )
    )

# ============================================================
# CLOSE SETTLED CLAIM
# ============================================================

@app.route(
    "/staff/claims/<int:claim_id>/close",
    methods=["POST"],
)
@staff_required(
    "Finance"
)
def close_settled_claim_page(
    claim_id
):

    try:

        close_settled_claim(
            claim_id=claim_id,
            closed_by=session[
                "staff_user_id"
            ],
        )

    except ValueError as exc:

        return (
            str(exc),
            400,
        )

    except Exception:

        app.logger.exception(
            "Failed to close claim %s",
            claim_id,
        )

        return (
            "Unable to close the claim. "
            "Please try again.",
            500,
        )

    app.logger.info(
        "Claim %s closed by staff user %s",
        claim_id,
        session["staff_user_id"],
    )

    return redirect(
        url_for(
            "staff_claim_details_page",
            claim_id=claim_id,
        )
    )
# ============================================================
# CLAIM DOCUMENT REVIEW
# ============================================================

@app.route(
    "/staff/claims/<int:claim_id>/documents/"
    "<int:document_id>/review",
    methods=["POST"],
)
@staff_required(
    "Claims Officer",
    "Claims Assessor",
)
def review_claim_document_page(
    claim_id,
    document_id,
):

    verification_status = request.form.get(
        "verification_status",
        "",
    ).strip()

    review_notes = request.form.get(
        "review_notes",
        "",
    ).strip()

    if verification_status not in {
        "VERIFIED",
        "REJECTED",
        "RESUBMISSION_REQUIRED",
    }:

        return (
            "Invalid document verification status.",
            400,
        )

    if len(review_notes) > 2000:

        return (
            "Review notes must be 2000 characters "
            "or fewer.",
            400,
        )

    try:

        claim = get_staff_claim_details(
            claim_id
        )

        if claim is None:

            return (
                "Claim not found.",
                404,
            )

        documents = (
            get_staff_claim_documents(
                claim_id
            )
        )

        document_exists = any(
            document["document_id"]
            == document_id
            for document in documents
        )

        if not document_exists:

            return (
                "Document not found for this claim.",
                404,
            )

        review_claim_document(
            document_id=document_id,
            reviewer_id=session[
                "staff_user_id"
            ],
            verification_status=(
                verification_status
            ),
            review_notes=(
                review_notes or None
            ),
        )

        return redirect(
            url_for(
                "staff_claim_details_page",
                claim_id=claim_id,
            )
        )

    except ValueError as exc:

        return (
            str(exc),
            400,
        )

    except Exception:

        app.logger.exception(
            "Failed to review claim document"
        )

        return (
            "Document review could not be completed.",
            500,
        )


# ============================================================
# STAFF LOGOUT
# ============================================================

@app.route(
    "/staff/logout"
)
def staff_logout_page():

    session.pop(
        "staff_user_id",
        None,
    )

    session.pop(
        "staff_username",
        None,
    )

    session.pop(
        "staff_name",
        None,
    )

    session.pop(
        "staff_roles",
        None,
    )

    return redirect(
        url_for(
            "staff_login_page"
        )
    )


# ============================================================
# CUSTOMER DASHBOARD
# ============================================================

@app.route(
    "/dashboard"
)
def customer_dashboard():

    if "customer_id" not in session:

        return redirect(
            url_for("login_page")
        )

    try:

        customer_id = session[
            "customer_id"
        ]

        vehicles = get_customer_vehicles(
            customer_id
        )

        policies = get_customer_policies(
            customer_id
        )

        claims = get_customer_claims(
            customer_id
        )

        return render_template(
            "dashboard.html",
            customer_name=session[
                "customer_name"
            ],
            customer_email=session[
                "customer_email"
            ],
            vehicles=vehicles,
            policies=policies,
            claims=claims,
        )

    except Exception:

        app.logger.exception(
            "Failed to load customer dashboard"
        )

        return (
            "Dashboard could not be loaded. "
            "Please try again.",
            500,
        )


# ============================================================
# CUSTOMER SUPPORT CHATBOT
# ============================================================



def _customer_is_asking_about_own_records(message):
    """Identify questions that may require customer-specific data."""

    if not isinstance(message, str):
        return False

    question = message.lower()

    normalized_question = " ".join(question.split()).strip(
        " \t\r\n?.!,;:"
    )

    # Ignore numbering added by chatbot example lists or copied questions.
    first_token, separator, remaining = normalized_question.partition(" ")


    while (
        separator
        and first_token[-1:] in {".", ")"}
        and first_token.rstrip(".)").isdigit()
    ):
        normalized_question = remaining
        first_token, separator, remaining = normalized_question.partition(" ")

    general_claim_process_questions = {
        "what happens when my claim is submitted",
        "what happens after i submit my claim",
        "what happens after submitting a claim",
        "what happens after claim submission",
        "what happens when a claim is submitted",
    }

    if normalized_question in general_claim_process_questions:
        return False

    personal_record_phrases = (
        "my claim",
        "my claims",
        "my policy",
        "my policies",
        "my claim status",
        "my policy status",
        "my claim number",
        "my policy number",
        "my settlement",
        "my payment",
        "my insurance",
        "my vehicle",
        "my vehicles",
        "claim status",
        "claim number",
        "policy number",
        "claim progress",
        "claim update",
        "claim history",
        "history of my claim",
        "history of my claims",
        "claim timeline",
        "timeline of my claim",
        "timeline of my claims",
        "status history",
        "status changes",
        "stages has my claim gone through",
        "when was my claim last updated",
        "when was my claim updated",
        "last update on my claim",
        "latest update to my claim",
        "claim progress history",
        "my document",
        "my documents",
        "my uploaded",
        "my police report",
        "my repair estimate",
        "my accident photo",
        "document verification",
        "documents pending",
        "resubmission",
        "resubmit",
        "which documents",
        "documents are pending",
        "pending verification",
        "uploaded documents",
        "have i uploaded",
        "police report verified",
        "document resubmission",
        "documents need resubmission",
        "this claim",
        "that claim",
        "this one",
        "that one",
        "same claim",
        "selected claim",
    )

    # A claim-number question must also retrieve customer records.
    contains_claim_number = "clm-" in question

    # Recognize requests for the customer's latest claims.
    latest_claim_phrases = (
        "latest claim",
        "latest claims",
        "most recent claim",
        "most recent claims",
        "newest claim",
        "newest claims",
    )

    contains_latest_claim_request = (
        any(
            phrase in question
            for phrase in latest_claim_phrases
        )
        and (
            "my " in question
            or " me " in f" {question} "
        )
    )

    return (
        contains_claim_number
        or contains_latest_claim_request
        or any(
            phrase in question
            for phrase in personal_record_phrases
        )
    )




@app.route(
    "/api/chatbot/message",
    methods=["POST"],
)
def chatbot_message():

    # Only authenticated customers can use this endpoint.
    customer_id = session.get("customer_id")

    if not customer_id:
        return jsonify({
            "success": False,
            "error": "Please sign in to use customer support.",
        }), 401

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "success": False,
            "error": "Invalid request. Please send a valid message.",
        }), 400

    message = data.get("message")

    if not isinstance(message, str) or not message.strip():
        return jsonify({
            "success": False,
            "error": "Please enter a message.",
        }), 400

    message = message.strip()

    if len(message) > 2000:
        return jsonify({
            "success": False,
            "error": (
                "Your message must be 2000 characters or fewer."
            ),
        }), 400

    # Accept only server-issued topic values from the previous response.
    allowed_topics = {
        "claim_status",
        "claim_history",
        "claim_delay",
        "documents",
        "policy",
        "general_faq",
    }

    previous_topic = data.get("previous_topic")

    if (
       not isinstance(previous_topic, str)
       or previous_topic not in allowed_topics
    ):
       previous_topic = None
    previous_claim_number = data.get("previous_claim_number")

    if (
       not isinstance(previous_claim_number, str)
       or len(previous_claim_number) > 64
    ):
       previous_claim_number = None

    response_claim_number = None
    try:
        # Check whether this message is a follow-up.
        follow_up_topic = None

        if previous_topic:
            follow_up_topic = resolve_customer_follow_up(
                message,
                previous_topic,
            )

        if follow_up_topic in {
            "claim_status",
            "claim_history",
            "claim_delay",
            "documents",
            "policy",
        }:
            # Always retrieve fresh records for the authenticated customer.
            customer_context = get_customer_chat_context(
                customer_id
            )

            claim_answer, selected_claim_number = (
                answer_claim_specific_question(
                    customer_context,
                    message,
                    previous_claim_number,
                )
            )

            if claim_answer is not None:
                answer = claim_answer
                response_claim_number = selected_claim_number
            else:
                answer = answer_customer_follow_up(
                    follow_up_topic,
                    customer_context,
                    message,
                )
                response_claim_number = None

            if answer is None:
                answer = (
                    "I could not resolve that follow-up. "
                    "Please ask your question with a little more detail."
                )

            response_topic = follow_up_topic

        elif _customer_is_asking_about_own_records(message):

            customer_context = get_customer_chat_context(
                customer_id
            )


            claim_answer, selected_claim_number = (
                answer_claim_specific_question(
                    customer_context,
                    message,
                    previous_claim_number,
                )
            )

            if claim_answer is not None:
                answer = claim_answer
                response_claim_number = selected_claim_number
            else:
                answer = answer_customer_question(
                    message,
                    customer_context,
                )
                response_claim_number = None


            if answer is None:
                answer = (
                    "I can help with your policy and claim information. "
                    "Please ask a more specific question, such as "
                    "'What is my policy number?' or "
                    "'What is my claim status?'"
                )


            # Identify the topic so the next follow-up can use it.
            normalized_message = " ".join(message.lower().split())

            if (
                (
                    "clm-" in normalized_message
                    and any(
                        term in normalized_message
                        for term in (
                            "pending",
                            "delay",
                            "delayed",
                            "taking so long",
                            "taking longer",
                            "not been processed",
                            "not been settled",
                        )
                    )
                )
                or any(
                    phrase in normalized_message
                    for phrase in (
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
                )
            ):
                response_topic = "claim_delay"

            elif any(
                phrase in normalized_message
                for phrase in (
                    "document",
                    "police report",
                    "repair estimate",
                    "accident photo",
                    "resubmission",
                    "uploaded",
                )
            ):
                response_topic = "documents"

            elif any(
                phrase in normalized_message
                for phrase in (
                    "policy",
                    "premium",
                    "coverage",
                )
            ):
                response_topic = "policy"

            elif any(
                phrase in normalized_message
                for phrase in (
                    "claim history",
                    "history of my claim",
                    "history of my claims",
                    "claim timeline",
                    "timeline of my claim",
                    "timeline of my claims",
                    "status history",
                    "status changes",
                    "stages has my claim gone through",
                    "when was my claim last updated",
                    "when was my claim updated",
                    "last update on my claim",
                    "latest update to my claim",
                    "claim progress history",
                )
            ):
                response_topic = "claim_history"

            elif any(
                phrase in normalized_message
                for phrase in (
                    "claim",
                    "claims",
                )
            ):
                response_topic = "claim_status"


            else:
                response_topic = "general_faq"

        else:
            # General insurance questions use trusted FAQs and Ollama.
            trusted_knowledge = get_trusted_knowledge(message)

            answer = generate_chat_response(
                message,
                trusted_knowledge=trusted_knowledge,
                customer_context=None,
            )

            response_topic = "general_faq"


        return jsonify({
            "success": True,
            "answer": answer,
            "context_topic": response_topic,
            "context_claim_number": response_claim_number,
        }), 200


    except RuntimeError:
        app.logger.exception(
            "Chatbot AI service unavailable"
        )

        return jsonify({
            "success": False,
            "error": (
                "Customer support is temporarily unavailable. "
                "Please try again later."
            ),
        }), 503

    except Exception:
        app.logger.exception(
            "Unexpected chatbot request failure"
        )

        return jsonify({
            "success": False,
            "error": (
                "Something went wrong. "
                "Please try again later."
            ),
        }), 500


# ============================================================
# VEHICLE REGISTRATION
# ============================================================

@app.route(
    "/vehicles/register",
    methods=["GET", "POST"],
)
def vehicle_registration_page():

    if "customer_id" not in session:

        return redirect(
            url_for("login_page")
        )

    if request.method == "POST":

        try:

            year_input = request.form.get(
                "manufacturing_year",
                "",
            ).strip()

            vehicle = register_vehicle(
                customer_id=session[
                    "customer_id"
                ],
                registration_number=request.form.get(
                    "registration_number",
                    "",
                ),
                make=request.form.get(
                    "make",
                    "",
                ),
                model=request.form.get(
                    "model",
                    "",
                ),
                manufacturing_year=(
                    year_input or None
                ),
            )

            return (
                "Vehicle registered successfully! "
                f"Registration number: "
                f"{vehicle['registration_number']}"
            ), 201

        except ValueError as error:

            return render_template(
                "vehicle_register.html",
                error_message=str(error),
            ), 400

        except Exception:

            app.logger.exception(
                "Vehicle registration failed"
            )

            return (
                "Vehicle registration could not "
                "be completed. Please try again.",
                500,
            )

    return render_template(
        "vehicle_register.html"
    )


# ============================================================
# POLICY CREATION
# ============================================================

@app.route(
    "/policies/create",
    methods=["GET", "POST"],
)
def policy_creation_page():

    if "customer_id" not in session:

        return redirect(
            url_for("login_page")
        )

    customer_id = session[
        "customer_id"
    ]

    try:

        vehicles = get_customer_vehicles(
            customer_id
        )

        if request.method == "POST":

            try:

                vehicle_id = int(
                    request.form.get(
                        "vehicle_id",
                        "",
                    )
                )

                policy = create_policy(
                    customer_id=customer_id,
                    vehicle_id=vehicle_id,
                    coverage_details=request.form.get(
                        "coverage_details",
                        "",
                    ),
                    premium_amount=request.form.get(
                        "premium_amount",
                        "",
                    ),
                    start_date=request.form.get(
                        "start_date",
                        "",
                    ),
                    expiry_date=request.form.get(
                        "expiry_date",
                        "",
                    ),
                )

                return (
                    "Policy created successfully! "
                    f"Policy number: "
                    f"{policy['policy_number']} "
                    f"Status: "
                    f"{policy['status']}"
                ), 201

            except ValueError as error:

                return render_template(
                    "policy_create.html",
                    vehicles=vehicles,
                    error_message=str(error),
                ), 400

        return render_template(
            "policy_create.html",
            vehicles=vehicles,
        )

    except Exception:

        app.logger.exception(
            "Policy creation failed"
        )

        return (
            "Policy creation could not be completed. "
            "Please try again.",
            500,
        )


# ============================================================
# CLAIM REGISTRATION
# ============================================================

@app.route(
    "/claims/register",
    methods=["GET", "POST"],
)
def claim_registration_page():

    if "customer_id" not in session:

        return redirect(
            url_for("login_page")
        )

    customer_id = session[
        "customer_id"
    ]

    try:

        policies = (
            get_customer_claimable_policies(
                customer_id
            )
        )

        if request.method == "POST":

            try:

                policy_id = int(
                    request.form.get(
                        "policy_id",
                        "",
                    )
                )

                claim = register_claim(
                    customer_id=customer_id,
                    policy_id=policy_id,
                    incident_date=request.form.get(
                        "incident_date",
                        "",
                    ),
                    incident_description=request.form.get(
                        "incident_description",
                        "",
                    ),
                    claimed_amount=request.form.get(
                        "claimed_amount",
                        "",
                    ),
                )

                return render_template(
                    "claim_success.html",
                    claim=claim,
                ), 201

            except (
                ValueError,
                TypeError,
            ) as error:

                return render_template(
                    "claim_register.html",
                    policies=policies,
                    error_message=str(error),
                    now_date=(
                        date.today().isoformat()
                    ),
                ), 400

        return render_template(
            "claim_register.html",
            policies=policies,
            now_date=(
                date.today().isoformat()
            ),
        )

    except Exception:

        app.logger.exception(
            "Claim registration failed"
        )

        return (
            "Claim registration could not be completed. "
            "Please try again.",
            500,
        )


# ============================================================
# CUSTOMER CLAIM DETAILS
# ============================================================

@app.route(
    "/claims/<int:claim_id>"
)
def claim_details_page(
    claim_id
):

    if "customer_id" not in session:

        return redirect(
            url_for("login_page")
        )

    try:

        customer_id = session[
            "customer_id"
        ]

        claim = get_customer_claim_details(
            customer_id=customer_id,
            claim_id=claim_id,
        )

        documents = get_claim_documents(
            customer_id=customer_id,
            claim_id=claim_id,
        )

        if claim is None:

            return (
                "Claim not found.",
                404,
            )

        return render_template(
            "claim_details.html",
            claim=claim,
            customer_name=session[
                "customer_name"
            ],
            documents=documents,
        )

    except Exception:

        app.logger.exception(
            "Failed to load claim details"
        )

        return (
            "Claim details could not be loaded. "
            "Please try again.",
            500,
        )


# ============================================================
# CLAIM DOCUMENT UPLOAD
# ============================================================

@app.route(
    "/claims/<int:claim_id>/documents/upload",
    methods=["POST"],
)
def upload_claim_document_page(
    claim_id
):

    if "customer_id" not in session:

        return redirect(
            url_for("login_page")
        )

    uploaded_file = request.files.get(
        "document"
    )

    document_type = request.form.get(
        "document_type",
        "",
    )

    try:

        upload_claim_document(
            customer_id=session[
                "customer_id"
            ],
            claim_id=claim_id,
            document_type=document_type,
            uploaded_file=uploaded_file,
            upload_folder=app.config[
                "CLAIM_UPLOAD_FOLDER"
            ],
        )

        return redirect(
            url_for(
                "claim_details_page",
                claim_id=claim_id,
            )
        )

    except ValueError as error:

        app.logger.warning(
            "Document upload rejected: %s",
            error,
        )

        return (
            str(error),
            400,
        )

    except Exception:

        app.logger.exception(
            "Document upload failed"
        )

        return (
            "Document upload failed. "
            "Please try again.",
            500,
        )


# ============================================================
# CUSTOMER LOGOUT
# ============================================================

@app.route(
    "/logout",
    methods=["GET", "POST"],
)
def logout_page():

    session.clear()

    return redirect(
        url_for("login_page")
    )


# ============================================================
# HOME
# ============================================================

@app.route("/")
def home():

    return render_template(
        "home.html"
    )


# ============================================================
# DATABASE HEALTH
# ============================================================

@app.route(
    "/health/db"
)
def database_health():

    try:

        with get_db_connection() as connection:

            connection.execute(
                "SELECT 1"
            )

        return {
            "database": "connected"
        }, 200

    except Exception:

        app.logger.exception(
            "Database health check failed"
        )

        return {
            "database": "unavailable"
        }, 503


# ============================================================
# APPLICATION START
# ============================================================

if __name__ == "__main__":

    app.run(
        host="0.0.0.0",
        port=5000,
        debug=False,
    )
