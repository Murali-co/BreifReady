/**
 * Slice a string by Unicode code point offsets (end exclusive).
 * Per Spec Invariant 2: never use String.prototype.slice on UTF-16 code units,
 * so surrogate pairs (emoji) never shift evidence highlights.
 */
export function sliceCodePoints(text: string, start: number, end: number): string {
  const codePoints = Array.from(text);
  return codePoints.slice(start, end).join("");
}

export function codePointLength(text: string): number {
  return Array.from(text).length;
}
