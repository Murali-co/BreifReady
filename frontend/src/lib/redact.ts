/**
 * Client-side PII redaction helper (Phase 7).
 * Redacts emails, phone numbers, and user-specified names before network submission.
 */

const EMAIL_RE = /\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b/gi;
const PHONE_RE = /(?<!\w)(?:\+?\d[\d\s().-]{7,}\d)(?!\w)/g;

function escapeRegExp(literal: string): string {
  return literal.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

export interface RedactionSummary {
  redactedText: string;
  emailsReplaced: number;
  phonesReplaced: number;
  namesReplaced: number;
}

export function redactSensitiveText(text: string, customNamesRaw: string): RedactionSummary {
  let emailsReplaced = 0;
  let phonesReplaced = 0;
  let namesReplaced = 0;

  let out = text.replace(EMAIL_RE, () => {
    emailsReplaced += 1;
    return "[REDACTED_EMAIL]";
  });

  out = out.replace(PHONE_RE, (match) => {
    // Avoid redacting simple calendar dates like 2027-05-08
    if (/^\d{4}[-/]\d{2}[-/]\d{2}$/.test(match.trim())) {
      return match;
    }
    phonesReplaced += 1;
    return "[REDACTED_PHONE]";
  });

  const names = customNamesRaw
    .split(",")
    .map((n) => n.trim())
    .filter((n) => n.length >= 2)
    .sort((a, b) => b.length - a.length);

  for (const name of names) {
    const pattern = new RegExp(`\\b${escapeRegExp(name)}\\b`, "gi");
    out = out.replace(pattern, () => {
      namesReplaced += 1;
      return "[REDACTED_NAME]";
    });
  }

  return {
    redactedText: out,
    emailsReplaced,
    phonesReplaced,
    namesReplaced,
  };
}
