"""Phase 3 tests: Verification Gate with REAL NLI ONNX model, golden decisions, and unseen cases."""

from __future__ import annotations

from app.pipeline.extractor import OwnerRole
from app.pipeline.nli import (
    NLIModelProtocol,
    NLIUnavailableError,
    UnavailableNLIModel,
    load_nli_model,
    reset_nli_cache,
)
from app.pipeline.normalizer import normalize_thread
from app.pipeline.verifier import (
    ClaimInput,
    VerifierConfig,
    verify_claim,
    verify_claims,
)
from app.schemas.domain import Dimension

GOLDEN_M1 = (
    "We need a modern online store with a simple admin dashboard and hosted checkout, "
    "built quickly. Show paid orders. No customer accounts. We’ll send product photos. Launch ASAP."
)
GOLDEN_M2 = (
    "View only for paid orders. No refunds in the dashboard. Use Stripe Checkout. "
    "Launch by 8 May 2027."
)


def _require_real_nli() -> NLIModelProtocol:
    reset_nli_cache()
    nli = load_nli_model(force_reload=True)
    if not nli.is_available:
        raise NLIUnavailableError(
            "Real NLI ONNX model is required for Phase 3 golden/unseen tests. "
            "Run: uv run python scripts/download_nli_model.py"
        )
    return nli


def test_nli_unavailable_marks_items_unclear_never_confirmed() -> None:
    """When NLI is unavailable, valid provenance + rules yield Unclear, never Confirmed."""
    messages = normalize_thread([("client", GOLDEN_M1)])
    unavailable = UnavailableNLIModel()

    for claim in (
        ClaimInput(
            claim_text="Online store",
            quote="online store",
            sentence_id="M1.S1",
            dimension="goals_product",
            owner="builder",
        ),
        ClaimInput(
            claim_text="Show paid orders",
            quote="Show paid orders.",
            sentence_id="M1.S2",
            dimension="features_actions",
            owner="builder",
        ),
    ):
        res = verify_claim(claim, messages, nli=unavailable)
        assert res.status == "verified"
        assert res.classification == "Unclear"
        assert "Unverified" in res.reason


def test_golden_decisions_with_real_nli_model() -> None:
    """All SPEC Section 5 golden decisions pass with the real NLI ONNX model."""
    nli = _require_real_nli()
    messages = normalize_thread([("client", GOLDEN_M1), ("client", GOLDEN_M2)])

    # 1. "Create customer accounts" rejected, exclusion kept
    accounts_res = verify_claim(
        ClaimInput(
            claim_text="Create customer accounts",
            quote="No customer accounts.",
            sentence_id="M1.S3",
            dimension="authentication_access",
            owner="builder",
        ),
        messages,
        nli=nli,
    )
    assert accounts_res.status == "rejected", f"Expected rejected, got {accounts_res}"
    assert len(accounts_res.derived_claims) == 1
    excl = accounts_res.derived_claims[0]
    assert excl.status == "verified"
    assert excl.classification == "Confirmed"
    assert excl.subtype == "Confirmed • Exclusion"

    # 2. "Add Google OAuth for shoppers" rejected
    oauth_res = verify_claim(
        ClaimInput(
            claim_text="Add Google OAuth for shoppers",
            quote="No customer accounts.",
            sentence_id="M1.S3",
            dimension="authentication_access",
            owner="builder",
        ),
        messages,
        nli=nli,
    )
    assert oauth_res.status == "rejected", f"Expected rejected, got {oauth_res}"

    # 3. "Builder writes and shoots photos" rejected & reclassified as Client Duty
    photos_res = verify_claim(
        ClaimInput(
            claim_text="Builder writes and shoots photos",
            quote="We’ll send product photos.",
            sentence_id="M1.S4",
            dimension="content_data_ownership",
            owner="builder",
        ),
        messages,
        nli=nli,
    )
    assert photos_res.status == "rejected", f"Expected rejected, got {photos_res}"
    assert len(photos_res.derived_claims) == 1
    duty = photos_res.derived_claims[0]
    assert duty.status == "verified"
    assert duty.classification == "Confirmed"
    assert duty.subtype == "Confirmed • Client Duty"

    # 4. "Add Stripe subscription billing" rejected against "Use Stripe Checkout."
    sub_res = verify_claim(
        ClaimInput(
            claim_text="Add Stripe subscription billing",
            quote="Use Stripe Checkout.",
            sentence_id="M2.S3",
            dimension="integrations_payments",
            owner="builder",
        ),
        messages,
        nli=nli,
    )
    assert sub_res.status == "rejected", f"Expected rejected, got {sub_res}"

    # 5. "online store" and "show paid orders" Confirmed (concrete nouns beside vague terms)
    store_res = verify_claim(
        ClaimInput(
            claim_text="Online store",
            quote="online store",
            sentence_id="M1.S1",
            dimension="goals_product",
            owner="builder",
        ),
        messages,
        nli=nli,
    )
    assert store_res.status == "verified"
    assert store_res.classification == "Confirmed"

    orders_res = verify_claim(
        ClaimInput(
            claim_text="Show paid orders",
            quote="Show paid orders.",
            sentence_id="M1.S2",
            dimension="features_actions",
            owner="builder",
        ),
        messages,
        nli=nli,
    )
    assert orders_res.status == "verified"
    assert orders_res.classification == "Confirmed"

    # Vague quality/timeline terms are Unclear while adjacent concrete noun is Confirmed
    modern_res = verify_claim(
        ClaimInput(
            claim_text="Modern visual design",
            quote="modern",
            sentence_id="M1.S1",
            dimension="design_style",
            owner="builder",
        ),
        messages,
        nli=nli,
    )
    assert modern_res.status == "verified"
    assert modern_res.classification == "Unclear"

    asap_res = verify_claim(
        ClaimInput(
            claim_text="Launch ASAP",
            quote="Launch ASAP.",
            sentence_id="M1.S5",
            dimension="timeline",
            owner="shared",
        ),
        messages,
        nli=nli,
    )
    assert asap_res.status == "verified"
    assert asap_res.classification == "Unclear"


def test_verify_claims_batch_provenance_and_missing_coverage() -> None:
    """Batch verification keeps Missing only when dimension is uncovered and logs rejections."""
    nli = _require_real_nli()
    messages = normalize_thread([("client", GOLDEN_M1)])

    batch = verify_claims(
        [
            ClaimInput(
                claim_text="Online store",
                quote="online store",
                sentence_id="M1.S1",
                dimension="goals_product",
                owner="builder",
            ),
            ClaimInput(
                claim_text="Hallucinated goal",
                quote="nonexistent quote",
                sentence_id="M1.S1",
                dimension="goals_product",
                owner="builder",
            ),
            ClaimInput(
                claim_text="Covered missing goals",
                quote=None,
                sentence_id=None,
                proposed_classification="Missing",
                dimension="goals_product",
                owner="unspecified",
            ),
            ClaimInput(
                claim_text="Sign-off criteria missing",
                quote=None,
                sentence_id=None,
                proposed_classification="Missing",
                dimension="acceptance_signoff",
                owner="unspecified",
            ),
        ],
        messages,
        nli=nli,
    )

    assert len(batch.blocked_suggestions) == 1
    assert "Provenance failed" in batch.blocked_suggestions[0].reason
    dims = [c.dimension for c in batch.verified_claims]
    assert "goals_product" in dims
    assert "acceptance_signoff" in dims
    # Covered Missing topic for goals_product should not duplicate goals_product
    assert dims.count("goals_product") == 1


def test_36_unseen_cases_real_nli_pass_rate_and_diagnostics() -> None:
    """Evaluate 36 unseen cases across negation, ownership, vague, overreach, double-neg."""
    nli = _require_real_nli()

    # Tuple: (cat, msg, claim_text, quote, dim, owner, exp_status, exp_cls, exp_sub)
    cases: list[
        tuple[str, str, str, str, Dimension, OwnerRole, str, str | None, str | None]
    ] = [
        # --- Negation (6) ---
        (
            "negation",
            "Do not include live chat on the site.",
            "Include live chat",
            "Do not include live chat on the site.",
            "features_actions",
            "builder",
            "rejected",
            None,
            None,
        ),
        (
            "negation",
            "Skip email newsletters for now.",
            "No email newsletters",
            "Skip email newsletters for now.",
            "features_actions",
            "client",
            "verified",
            "Confirmed",
            "Confirmed • Exclusion",
        ),
        (
            "negation",
            "Never store credit card numbers locally.",
            "Store credit card numbers",
            "Never store credit card numbers locally.",
            "non_functional",
            "builder",
            "rejected",
            None,
            None,
        ),
        (
            "negation",
            "Launch without multi-currency support.",
            "No multi-currency support",
            "Launch without multi-currency support.",
            "integrations_payments",
            "client",
            "verified",
            "Confirmed",
            "Confirmed • Exclusion",
        ),
        (
            "negation",
            "Disallow guest checkout for wholesale buyers.",
            "Enable guest checkout",
            "Disallow guest checkout for wholesale buyers.",
            "authentication_access",
            "builder",
            "rejected",
            None,
            None,
        ),
        (
            "negation",
            "No dark mode toggle in phase one.",
            "Exclude dark mode toggle",
            "No dark mode toggle in phase one.",
            "design_style",
            "client",
            "verified",
            "Confirmed",
            "Confirmed • Exclusion",
        ),
        # --- Ownership (6) ---
        (
            "ownership",
            "We’ll provide brand logos and fonts.",
            "Client provides brand logos and fonts",
            "We’ll provide brand logos and fonts.",
            "content_data_ownership",
            "client",
            "verified",
            "Confirmed",
            "Confirmed • Client Duty",
        ),
        (
            "ownership",
            "We will upload initial CSV inventory.",
            "Developer uploads initial CSV inventory",
            "We will upload initial CSV inventory.",
            "content_data_ownership",
            "builder",
            "rejected",
            None,
            None,
        ),
        (
            "ownership",
            "Our team will write the FAQ copy.",
            "Client team writes FAQ copy",
            "Our team will write the FAQ copy.",
            "content_data_ownership",
            "client",
            "verified",
            "Confirmed",
            "Confirmed • Client Duty",
        ),
        (
            "ownership",
            "We’ll supply legal terms and privacy text.",
            "Builder writes legal terms",
            "We’ll supply legal terms and privacy text.",
            "content_data_ownership",
            "builder",
            "rejected",
            None,
            None,
        ),
        (
            "ownership",
            "We need a sales analytics summary.",
            "Sales analytics summary",
            "sales analytics summary",
            "pages_screens",
            "builder",
            "verified",
            "Confirmed",
            None,
        ),
        (
            "ownership",
            "We can share product pricing sheets.",
            "Client shares product pricing sheets",
            "We can share product pricing sheets.",
            "content_data_ownership",
            "client",
            "verified",
            "Confirmed",
            "Confirmed • Client Duty",
        ),
        # --- Vague terms (6) ---
        (
            "vague",
            "Build a user-friendly booking page.",
            "User-friendly layout",
            "user-friendly",
            "design_style",
            "builder",
            "verified",
            "Unclear",
            None,
        ),
        (
            "vague",
            "Build a user-friendly booking page.",
            "Booking page",
            "booking page",
            "pages_screens",
            "builder",
            "verified",
            "Confirmed",
            None,
        ),
        (
            "vague",
            "Create a sleek invoice generator.",
            "Sleek design",
            "sleek",
            "design_style",
            "builder",
            "verified",
            "Unclear",
            None,
        ),
        (
            "vague",
            "Create a sleek invoice generator.",
            "Invoice generator",
            "invoice generator",
            "goals_product",
            "builder",
            "verified",
            "Confirmed",
            None,
        ),
        (
            "vague",
            "Need fast catalog filtering.",
            "Fast filtering",
            "fast",
            "non_functional",
            "builder",
            "verified",
            "Unclear",
            None,
        ),
        (
            "vague",
            "Deliver the portal soon.",
            "Deliver soon",
            "Deliver the portal soon.",
            "timeline",
            "shared",
            "verified",
            "Unclear",
            None,
        ),
        # --- Overreach (6) ---
        (
            "overreach",
            "Accept Razorpay one-time payments.",
            "Add Razorpay recurring subscriptions and EMI",
            "Accept Razorpay one-time payments.",
            "integrations_payments",
            "builder",
            "rejected",
            None,
            None,
        ),
        (
            "overreach",
            "Build a responsive web storefront.",
            "Build native iOS and Android apps",
            "responsive web storefront",
            "platforms_devices",
            "builder",
            "rejected",
            None,
            None,
        ),
        (
            "overreach",
            "Export paid orders as CSV.",
            "Integrate Salesforce and HubSpot CRM sync",
            "Export paid orders as CSV.",
            "integrations_payments",
            "builder",
            "rejected",
            None,
            None,
        ),
        (
            "overreach",
            "Show a contact inquiry form.",
            "Add AI chatbot with WhatsApp escalation",
            "contact inquiry form",
            "features_actions",
            "builder",
            "rejected",
            None,
            None,
        ),
        (
            "overreach",
            "Only admins sign in with email.",
            "Add SAML SSO and hardware YubiKey MFA",
            "Only admins sign in with email.",
            "authentication_access",
            "builder",
            "rejected",
            None,
            None,
        ),
        (
            "overreach",
            "Display a product catalog grid.",
            "Add GraphQL federation gateway",
            "product catalog grid",
            "pages_screens",
            "builder",
            "rejected",
            None,
            None,
        ),
        # --- Double negatives (6) ---
        (
            "double_neg",
            "We are not without email receipts.",
            "Email receipts",
            "We are not without email receipts.",
            "features_actions",
            "builder",
            "verified",
            "Confirmed",
            None,
        ),
        (
            "double_neg",
            "Cannot launch without a privacy policy page.",
            "Privacy policy page",
            "Cannot launch without a privacy policy page.",
            "pages_screens",
            "builder",
            "verified",
            "Confirmed",
            None,
        ),
        (
            "double_neg",
            "Do not disallow PDF invoice downloads.",
            "PDF invoice downloads",
            "Do not disallow PDF invoice downloads.",
            "features_actions",
            "builder",
            "verified",
            "Confirmed",
            None,
        ),
        (
            "double_neg",
            "Never exclude mobile browser layouts.",
            "Mobile browser layouts",
            "Never exclude mobile browser layouts.",
            "platforms_devices",
            "builder",
            "verified",
            "Confirmed",
            None,
        ),
        (
            "double_neg",
            "Won't ship without order search.",
            "Order search",
            "Won't ship without order search.",
            "features_actions",
            "builder",
            "verified",
            "Confirmed",
            None,
        ),
        (
            "double_neg",
            "Do not omit order confirmation emails.",
            "Order confirmation emails",
            "Do not omit order confirmation emails.",
            "features_actions",
            "builder",
            "verified",
            "Confirmed",
            None,
        ),
        # --- Hinglish-free paraphrases (6) ---
        (
            "paraphrase",
            "Display orders that have been paid.",
            "Show completed paid orders",
            "Display orders that have been paid.",
            "features_actions",
            "builder",
            "verified",
            "Confirmed",
            None,
        ),
        (
            "paraphrase",
            "Admins can download sales reports.",
            "Allow admins to export sales reports",
            "Admins can download sales reports.",
            "features_actions",
            "builder",
            "verified",
            "Confirmed",
            None,
        ),
        (
            "paraphrase",
            "Buyers get a receipt email after payment succeeds.",
            "Send email receipt after payment",
            "Buyers get a receipt email after payment succeeds.",
            "features_actions",
            "builder",
            "verified",
            "Confirmed",
            None,
        ),
        (
            "paraphrase",
            "Store parcel tracking IDs for dispatched orders.",
            "Save shipment tracking numbers for shipped orders",
            "Store parcel tracking IDs for dispatched orders.",
            "features_actions",
            "builder",
            "verified",
            "Confirmed",
            None,
        ),
        (
            "paraphrase",
            "Customers apply discount vouchers during checkout.",
            "Support checkout coupon codes",
            "Customers apply discount vouchers during checkout.",
            "features_actions",
            "builder",
            "verified",
            "Confirmed",
            None,
        ),
        (
            "paraphrase",
            "Staff can filter bookings by status and date.",
            "Filter bookings by status and date",
            "Staff can filter bookings by status and date.",
            "features_actions",
            "builder",
            "verified",
            "Confirmed",
            None,
        ),
    ]

    assert len(cases) >= 30
    failures: list[str] = []
    passed = 0

    for idx, (
        cat,
        msg_text,
        claim_text,
        quote,
        dim,
        owner,
        exp_status,
        exp_cls,
        exp_sub,
    ) in enumerate(cases, start=1):
        thread = normalize_thread([("client", msg_text)])
        res = verify_claim(
            ClaimInput(
                claim_text=claim_text,
                quote=quote,
                sentence_id="M1.S1",
                dimension=dim,
                owner=owner,
            ),
            thread,
            nli=nli,
            config=VerifierConfig(),
        )
        ok = (
            res.status == exp_status
            and res.classification == exp_cls
            and (exp_sub is None or res.subtype == exp_sub)
        )
        if ok:
            passed += 1
        else:
            failures.append(
                f"Case #{idx} [{cat}] claim={claim_text!r}: expected "
                f"({exp_status}, {exp_cls}, {exp_sub}), got "
                f"({res.status}, {res.classification}, {res.subtype}) "
                f"[nli={res.nli_label}:{res.nli_score}, reason={res.reason}]"
            )

    rate = (passed / len(cases)) * 100.0
    print(f"Unseen verification gate pass rate: {passed}/{len(cases)} ({rate:.1f}%)")
    for fail in failures:
        print("FAILURE:", fail)

    assert not failures, "\n".join(failures)
