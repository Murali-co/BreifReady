"""Tests for message normalization, segmentation, golden offsets, emoji, and edge cases."""

import pytest

from app.pipeline.normalizer import (
    MAX_MESSAGE_CHARS,
    NormalizationError,
    normalize_message,
    normalize_text,
    normalize_thread,
    resolve_quote_offsets,
)

GOLDEN_M1 = (
    "We need a modern online store with a simple admin dashboard and hosted checkout, "
    "built quickly. Show paid orders. No customer accounts. We’ll send product photos. Launch ASAP."
)
GOLDEN_M2 = (
    "View only for paid orders. No refunds in the dashboard. Use Stripe Checkout. "
    "Launch by 8 May 2027."
)
GOLDEN_M3 = "Actually, let’s let managers refund paid orders from the dashboard."


def test_golden_thread_offsets_exact() -> None:
    """Assert every golden offset in SPEC Section 2 (end exclusive)."""
    thread = normalize_thread(
        [
            ("client", GOLDEN_M1),
            ("client", GOLDEN_M2),
            ("client", GOLDEN_M3),
        ]
    )
    assert [m.message_id for m in thread] == ["M1", "M2", "M3"]

    m1, m2, m3 = thread
    assert m1.char_length == 175

    expected_m1 = [
        ("modern", 10, 16),
        ("online store", 17, 29),
        ("simple admin dashboard", 37, 59),
        ("admin dashboard", 44, 59),
        ("hosted checkout", 64, 79),
        ("quickly", 87, 94),
        ("Show paid orders.", 96, 113),
        ("No customer accounts.", 114, 135),
        ("customer accounts", 117, 134),
        ("We’ll send product photos.", 136, 162),
        ("Launch ASAP.", 163, 175),
    ]
    for quote, start, end in expected_m1:
        resolved = resolve_quote_offsets([m1], quote)
        assert resolved is not None, f"Failed to resolve M1 quote: {quote!r}"
        assert (resolved.start, resolved.end) == (start, end), (
            f"Mismatch for {quote!r}: got {(resolved.start, resolved.end)}, expected {(start, end)}"
        )
        assert m1.text[resolved.start : resolved.end] == quote

    resolved_m2 = resolve_quote_offsets([m1, m2, m3], "No refunds in the dashboard.", "M2.S2")
    assert resolved_m2 is not None
    assert resolved_m2.message_id == "M2"
    assert (resolved_m2.start, resolved_m2.end) == (27, 55)
    assert m2.text[27:55] == "No refunds in the dashboard."

    resolved_m3 = resolve_quote_offsets(
        [m1, m2, m3], "let managers refund paid orders from the dashboard.", "M3.S1"
    )
    assert resolved_m3 is not None
    assert resolved_m3.message_id == "M3"
    assert (resolved_m3.start, resolved_m3.end) == (16, 67)
    assert m3.text[16:67] == "let managers refund paid orders from the dashboard."


def test_emoji_and_unicode_nfc_offsets() -> None:
    """Offsets are Unicode code points; emoji and NFD->NFC normalization keep slices exact."""
    # NFD 'e' + combining acute accent normalizes to 1 NFC code point 'é'
    raw = "Café ☕ launch 🚀\r\nShow paid orders."
    msg = normalize_message(raw, turn_number=1, sender="client")
    assert "\r" not in msg.text
    assert msg.text.startswith("Café ☕ launch 🚀\n")

    resolved_launch = resolve_quote_offsets([msg], "launch", "M1.S1")
    assert resolved_launch is not None
    assert msg.text[resolved_launch.start : resolved_launch.end] == "launch"

    resolved_orders = resolve_quote_offsets([msg], "Show paid orders.", "M1.S2")
    assert resolved_orders is not None
    assert msg.text[resolved_orders.start : resolved_orders.end] == "Show paid orders."


def test_repeated_phrases_with_occurrence() -> None:
    """Repeated quotes resolve deterministically using 1-based occurrence."""
    text = "Show paid orders on home, and show paid orders in admin."
    msg = normalize_message(text, turn_number=1, sender="client")

    first = resolve_quote_offsets([msg], "paid orders", "M1.S1", occurrence=1)
    second = resolve_quote_offsets([msg], "paid orders", "M1.S1", occurrence=2)
    third = resolve_quote_offsets([msg], "paid orders", "M1.S1", occurrence=3)

    assert first is not None and second is not None
    assert first.start < second.start
    assert msg.text[first.start : first.end] == "paid orders"
    assert msg.text[second.start : second.end] == "paid orders"
    assert third is None


def test_abbreviations_dates_and_whatsapp_lists() -> None:
    """Abbreviations, dates, decimals, and WhatsApp lists do not cause false splits."""
    text = (
        "Needs e.g. Stripe v1.2, approx. 3.5s load, by Jan. 5, 2027.\n"
        "1. Show paid orders\n"
        "2. No customer accounts\n"
        "- Send product photos\n"
        "• Launch by 8 May 2027"
    )
    msg = normalize_message(text, turn_number=1, sender="client")
    assert [s.text for s in msg.sentences] == [
        "Needs e.g. Stripe v1.2, approx. 3.5s load, by Jan. 5, 2027.",
        "1. Show paid orders",
        "2. No customer accounts",
        "- Send product photos",
        "• Launch by 8 May 2027",
    ]
    for sent in msg.sentences:
        assert msg.text[sent.start : sent.end] == sent.text


def test_sentence_ref_without_message_prefix_searches_subsequent_messages() -> None:
    """Passing 'S1' without message prefix finds quote in M2 if not in M1."""
    thread = normalize_thread(
        [
            ("client", "Build an online store."),
            ("client", "Use Stripe Checkout."),
        ]
    )
    resolved = resolve_quote_offsets(thread, "Stripe Checkout", sentence_id="S1", occurrence=1)
    assert resolved is not None
    assert resolved.message_id == "M2"
    assert resolved.sentence_id == "M2.S1"


def test_rejects_empty_and_oversized_input() -> None:
    """Reject empty/whitespace-only messages and messages exceeding 8,000 code points."""
    with pytest.raises(NormalizationError):
        normalize_text("")
    with pytest.raises(NormalizationError):
        normalize_text("   \n\t  ")

    max_ok = "a" * MAX_MESSAGE_CHARS
    assert len(normalize_text(max_ok)) == MAX_MESSAGE_CHARS

    too_long = "🚀" * (MAX_MESSAGE_CHARS + 1)
    with pytest.raises(NormalizationError):
        normalize_text(too_long)
