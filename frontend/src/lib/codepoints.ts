/**
 * Unicode code point utilities (Spec Invariant 2).
 * Always slice with Array.from(text), never String.prototype.slice,
 * so surrogate-pair emoji never shift evidence highlight offsets.
 */

export interface HighlightSpanInput {
  claimId: string;
  classification: "Confirmed" | "Unclear" | "Missing";
  subtype: string | null;
  label: string;
  start: number;
  end: number;
}

export interface HighlightSegment {
  start: number;
  end: number;
  text: string;
  covering: HighlightSpanInput[];
}

export function sliceCodePoints(text: string, start: number, end: number): string {
  const codePoints = Array.from(text);
  return codePoints.slice(start, end).join("");
}

export function codePointLength(text: string): number {
  return Array.from(text).length;
}

/**
 * Partition text into non-overlapping code-point segments supporting arbitrary overlapping spans.
 */
export function segmentOverlappingHighlights(
  text: string,
  spans: readonly HighlightSpanInput[],
): HighlightSegment[] {
  const cps = Array.from(text);
  const len = cps.length;
  if (len === 0) {
    return [];
  }

  const validSpans = spans.filter((s) => s.start >= 0 && s.end > s.start && s.start < len);
  if (validSpans.length === 0) {
    return [{ start: 0, end: len, text, covering: [] }];
  }

  const boundaries = new Set<number>([0, len]);
  for (const span of validSpans) {
    boundaries.add(Math.max(0, Math.min(len, span.start)));
    boundaries.add(Math.max(0, Math.min(len, span.end)));
  }

  const sorted = Array.from(boundaries).sort((a, b) => a - b);
  const segments: HighlightSegment[] = [];

  for (let i = 0; i < sorted.length - 1; i++) {
    const start = sorted[i]!;
    const end = sorted[i + 1]!;
    if (end <= start) continue;
    const covering = validSpans.filter((s) => s.start <= start && s.end >= end);
    segments.push({
      start,
      end,
      text: cps.slice(start, end).join(""),
      covering,
    });
  }

  return segments;
}
