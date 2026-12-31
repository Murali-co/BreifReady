"""Text normalization, sentence/clause segmentation, and exact code-point offset resolution."""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from app.schemas.domain import SenderRole

MAX_MESSAGE_CHARS = 8000

_ABBREVIATIONS: frozenset[str] = frozenset(
    {
        "approx.",
        "apr.",
        "aug.",
        "ave.",
        "co.",
        "corp.",
        "dec.",
        "dept.",
        "dr.",
        "e.g.",
        "est.",
        "etc.",
        "feb.",
        "fig.",
        "fri.",
        "i.e.",
        "inc.",
        "jan.",
        "jul.",
        "jun.",
        "ltd.",
        "mar.",
        "max.",
        "min.",
        "mon.",
        "mr.",
        "mrs.",
        "ms.",
        "no.",
        "nov.",
        "oct.",
        "prof.",
        "rd.",
        "sat.",
        "sep.",
        "sept.",
        "st.",
        "sun.",
        "thu.",
        "tue.",
        "u.k.",
        "u.s.",
        "vs.",
        "wed.",
    }
)

_CLOSING_CHARS = frozenset({'"', "'", "”", "’", ")", "]", "}"})
_WHATSAPP_LIST_PREFIX_RE = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")


class NormalizationError(ValueError):
    """Raised when input text is empty or exceeds the character limit."""


@dataclass(frozen=True)
class ClauseSpan:
    """Clause span within a normalized message using Unicode code point offsets."""

    clause_id: str
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class SentenceSpan:
    """Sentence span within a normalized message using Unicode code point offsets."""

    sentence_id: str
    global_id: str
    text: str
    start: int
    end: int
    clauses: tuple[ClauseSpan, ...]


@dataclass(frozen=True)
class NormalizedMessage:
    """Normalized immutable message with M-prefixed ID and segmented sentences/clauses."""

    message_id: str
    turn_number: int
    sender: SenderRole
    text: str
    char_length: int
    sentences: tuple[SentenceSpan, ...]


@dataclass(frozen=True)
class ResolvedEvidenceSpan:
    """Server-computed exact code-point span and enclosing clause for a quote."""

    message_id: str
    sentence_id: str
    start: int
    end: int
    full_clause: str


def normalize_text(raw_text: str) -> str:
    """Normalize line endings to \\n and Unicode to NFC, enforcing non-empty <= 8,000 chars."""
    normalized = unicodedata.normalize("NFC", raw_text.replace("\r\n", "\n").replace("\r", "\n"))
    if not normalized.strip():
        raise NormalizationError("Message text cannot be empty or whitespace-only.")
    if len(normalized) > MAX_MESSAGE_CHARS:
        raise NormalizationError(
            f"Message exceeds maximum allowed length of {MAX_MESSAGE_CHARS} characters "
            f"(got {len(normalized)})."
        )
    return normalized


def _is_sentence_boundary(text: str, dot_idx: int, line_start: int) -> bool:
    """Determine if a '.', '!', or '?' at dot_idx ends a sentence."""
    ch = text[dot_idx]
    if ch in {"!", "?"}:
        return True

    # Ignore ellipsis ("..." or "..")
    if (dot_idx + 1 < len(text) and text[dot_idx + 1] == ".") or (
        dot_idx > line_start and text[dot_idx - 1] == "."
    ):
        return False

    # Ignore decimals / version numbers like 3.5 or v1.2
    if (
        dot_idx > line_start
        and dot_idx + 1 < len(text)
        and text[dot_idx - 1].isdigit()
        and text[dot_idx + 1].isdigit()
    ):
        return False

    # Ignore domain/email dots like example.com (followed directly by alnum without space)
    if dot_idx + 1 < len(text) and text[dot_idx + 1].isalnum():
        return False

    # Ignore WhatsApp numbered list prefix like "1. First item"
    prefix_slice = text[line_start : dot_idx + 1]
    if re.fullmatch(r"\s*\d+\.", prefix_slice):
        return False

    # Extract token ending at dot_idx (including dots inside e.g. / i.e. / U.S.)
    token_start = dot_idx
    while token_start > line_start and not text[token_start - 1].isspace():
        token_start -= 1
    token = text[token_start : dot_idx + 1].lstrip("\"'“‘([").lower()
    if token in _ABBREVIATIONS:
        return False

    # Single capital initial like "J." followed by space + capitalized word
    return not (len(token) == 2 and token[0].isalpha() and token[1] == ".")


def _split_clauses(
    sentence_text: str, sentence_start: int, sentence_id: str
) -> tuple[ClauseSpan, ...]:
    """Split a sentence into clause spans on strong punctuation while keeping exact offsets."""
    clauses: list[ClauseSpan] = []
    n = len(sentence_text)
    clause_start = 0
    idx = 0

    while idx < n:
        ch = sentence_text[idx]
        split_after: int | None = None

        if ch in {";", "—"}:
            split_after = idx + 1
        elif ch == "," and idx + 1 < n and sentence_text[idx + 1] == " ":
            # Avoid splitting inside dates like "May 8, 2027" or numbers like "1,000"
            left = sentence_text[clause_start:idx].strip()
            right = sentence_text[idx + 1 :].strip()
            is_date_comma = bool(re.search(r"\b\d{1,2}$", left) and re.match(r"^\d{4}\b", right))
            if not is_date_comma and len(left.split()) >= 2 and len(right.split()) >= 2:
                split_after = idx + 1

        if split_after is not None:
            raw_segment = sentence_text[clause_start:split_after]
            stripped_leading = len(raw_segment) - len(raw_segment.lstrip())
            stripped_trailing = len(raw_segment) - len(raw_segment.rstrip())
            seg_start = clause_start + stripped_leading
            seg_end = split_after - stripped_trailing
            if seg_end > seg_start:
                clauses.append(
                    ClauseSpan(
                        clause_id=f"{sentence_id}.C{len(clauses) + 1}",
                        text=sentence_text[seg_start:seg_end],
                        start=sentence_start + seg_start,
                        end=sentence_start + seg_end,
                    )
                )
            clause_start = split_after
        idx += 1

    # Remainder
    raw_tail = sentence_text[clause_start:]
    if raw_tail.strip():
        stripped_leading = len(raw_tail) - len(raw_tail.lstrip())
        stripped_trailing = len(raw_tail) - len(raw_tail.rstrip())
        seg_start = clause_start + stripped_leading
        seg_end = n - stripped_trailing
        clauses.append(
            ClauseSpan(
                clause_id=f"{sentence_id}.C{len(clauses) + 1}",
                text=sentence_text[seg_start:seg_end],
                start=sentence_start + seg_start,
                end=sentence_start + seg_end,
            )
        )

    if not clauses:
        clauses.append(
            ClauseSpan(
                clause_id=f"{sentence_id}.C1",
                text=sentence_text,
                start=sentence_start,
                end=sentence_start + len(sentence_text),
            )
        )
    return tuple(clauses)


def segment_sentences(text: str, message_id: str) -> tuple[SentenceSpan, ...]:
    """Segment normalized message text into sentences and clauses with code point offsets."""
    sentences: list[SentenceSpan] = []
    n = len(text)
    line_start = 0

    while line_start < n:
        line_end = text.find("\n", line_start)
        if line_end == -1:
            line_end = n

        line_slice = text[line_start:line_end]
        if line_slice.strip():
            # Trim outer whitespace for the line while keeping exact message offsets
            lead_ws = len(line_slice) - len(line_slice.lstrip())
            trail_ws = len(line_slice) - len(line_slice.rstrip())
            eff_start = line_start + lead_ws
            eff_end = line_end - trail_ws

            # If WhatsApp bullet/numbered line, keep list item prefix with first sentence
            sent_start = eff_start
            pos = eff_start
            while pos < eff_end:
                ch = text[pos]
                if ch in {".", "!", "?"} and _is_sentence_boundary(text, pos, eff_start):
                    end_pos = pos + 1
                    while end_pos < eff_end and text[end_pos] in _CLOSING_CHARS:
                        end_pos += 1
                    # Boundary if at end of line OR followed by whitespace
                    if end_pos == eff_end or text[end_pos].isspace():
                        seg_text = text[sent_start:end_pos]
                        s_idx = len(sentences) + 1
                        s_id = f"S{s_idx}"
                        g_id = f"{message_id}.{s_id}"
                        sentences.append(
                            SentenceSpan(
                                sentence_id=s_id,
                                global_id=g_id,
                                text=seg_text,
                                start=sent_start,
                                end=end_pos,
                                clauses=_split_clauses(seg_text, sent_start, g_id),
                            )
                        )
                        next_pos = end_pos
                        while next_pos < eff_end and text[next_pos].isspace():
                            next_pos += 1
                        sent_start = next_pos
                        pos = next_pos
                        continue
                pos += 1

            if sent_start < eff_end:
                seg_text = text[sent_start:eff_end]
                s_idx = len(sentences) + 1
                s_id = f"S{s_idx}"
                g_id = f"{message_id}.{s_id}"
                sentences.append(
                    SentenceSpan(
                        sentence_id=s_id,
                        global_id=g_id,
                        text=seg_text,
                        start=sent_start,
                        end=eff_end,
                        clauses=_split_clauses(seg_text, sent_start, g_id),
                    )
                )

        line_start = line_end + 1

    return tuple(sentences)


def normalize_message(raw_text: str, turn_number: int, sender: SenderRole) -> NormalizedMessage:
    """Normalize a single message and segment it into sentences and clauses."""
    if turn_number < 1:
        raise NormalizationError("turn_number must be >= 1.")
    normalized = normalize_text(raw_text)
    message_id = f"M{turn_number}"
    sentences = segment_sentences(normalized, message_id)
    return NormalizedMessage(
        message_id=message_id,
        turn_number=turn_number,
        sender=sender,
        text=normalized,
        char_length=len(normalized),
        sentences=sentences,
    )


def normalize_thread(
    messages: Sequence[tuple[SenderRole, str]],
) -> list[NormalizedMessage]:
    """Normalize a sequence of (sender, raw_text) messages into M1..Mn turns."""
    return [
        normalize_message(raw_text=raw_text, turn_number=idx, sender=sender)
        for idx, (sender, raw_text) in enumerate(messages, start=1)
    ]


def _find_nth_occurrence(haystack: str, needle: str, occurrence: int) -> int | None:
    """Return 0-based index of the Nth (1-based) non-overlapping occurrence of needle."""
    if not needle or occurrence < 1:
        return None
    search_from = 0
    found_idx = -1
    for _ in range(occurrence):
        found_idx = haystack.find(needle, search_from)
        if found_idx == -1:
            return None
        search_from = found_idx + len(needle)
    return found_idx


def _parse_sentence_ref(sentence_id: str | None) -> tuple[str | None, str | None]:
    """Parse 'M1.S2' or 'S2' into (message_id, sentence_id)."""
    if not sentence_id:
        return None, None
    cleaned = sentence_id.strip()
    if "." in cleaned:
        msg_part, sent_part = cleaned.split(".", 1)
        return msg_part, sent_part
    return None, cleaned


def resolve_quote_offsets(
    messages: Sequence[NormalizedMessage],
    quote: str,
    sentence_id: str | None = None,
    occurrence: int = 1,
) -> ResolvedEvidenceSpan | None:
    """Locate exact code point offsets and enclosing clause for a verbatim LLM quote.

    Invariant 3: Server computes offsets from exact quote + sentence_id + occurrence.
    No exact match returns None (no evidence).
    """
    if not quote or occurrence < 1:
        return None

    target_msg_id, target_sent_id = _parse_sentence_ref(sentence_id)

    for msg in messages:
        if target_msg_id is not None and msg.message_id != target_msg_id:
            continue

        if target_sent_id is not None:
            for sent in msg.sentences:
                if sent.sentence_id != target_sent_id and sent.global_id != sentence_id:
                    continue
                local_idx = _find_nth_occurrence(sent.text, quote, occurrence)
                if local_idx is None:
                    if target_msg_id is not None:
                        return None
                    continue
                abs_start = sent.start + local_idx
                abs_end = abs_start + len(quote)
                full_clause = sent.text
                for clause in sent.clauses:
                    if clause.start <= abs_start and abs_end <= clause.end:
                        full_clause = clause.text
                        break
                return ResolvedEvidenceSpan(
                    message_id=msg.message_id,
                    sentence_id=sent.global_id,
                    start=abs_start,
                    end=abs_end,
                    full_clause=full_clause,
                )
        else:
            local_idx = _find_nth_occurrence(msg.text, quote, occurrence)
            if local_idx is None:
                continue
            abs_start = local_idx
            abs_end = abs_start + len(quote)
            enclosing_sent_id = f"{msg.message_id}.S1"
            full_clause = quote
            for sent in msg.sentences:
                if sent.start <= abs_start and abs_end <= sent.end:
                    enclosing_sent_id = sent.global_id
                    full_clause = sent.text
                    for clause in sent.clauses:
                        if clause.start <= abs_start and abs_end <= clause.end:
                            full_clause = clause.text
                            break
                    break
            return ResolvedEvidenceSpan(
                message_id=msg.message_id,
                sentence_id=enclosing_sent_id,
                start=abs_start,
                end=abs_end,
                full_clause=full_clause,
            )

    return None
