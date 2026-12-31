import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  codePointLength,
  segmentOverlappingHighlights,
  sliceCodePoints,
} from "./codepoints.ts";

describe("codepoints", () => {
  it("slices around emoji without shifting offsets", () => {
    const text = "We 🚀 need a store";
    assert.equal(codePointLength(text), 17);
    assert.equal(sliceCodePoints(text, 3, 4), "🚀");
    assert.equal(sliceCodePoints(text, 5, 9), "need");
    assert.equal(sliceCodePoints(text, 12, 17), "store");
  });

  it("matches golden M1 curly apostrophe offset", () => {
    const m1 =
      "We need a modern online store with a simple admin dashboard and hosted checkout, built quickly. Show paid orders. No customer accounts. We’ll send product photos. Launch ASAP.";
    assert.equal(codePointLength(m1), 175);
    assert.equal(sliceCodePoints(m1, 10, 16), "modern");
    assert.equal(sliceCodePoints(m1, 136, 162), "We’ll send product photos.");
  });

  it("partitions overlapping spans preserving exact text and code-point boundaries", () => {
    const m1 =
      "We need a modern online store with a simple admin dashboard and hosted checkout, built quickly.";
    const segments = segmentOverlappingHighlights(m1, [
      {
        claimId: "c-simple",
        classification: "Unclear",
        subtype: null,
        label: "Simple admin dashboard",
        start: 37,
        end: 59,
      },
      {
        claimId: "c-admin",
        classification: "Confirmed",
        subtype: null,
        label: "Admin dashboard",
        start: 44,
        end: 59,
      },
    ]);

    assert.equal(segments.map((s) => s.text).join(""), m1);
    const simpleOnly = segments.find((s) => s.start === 37 && s.end === 44);
    assert.ok(simpleOnly);
    assert.equal(simpleOnly.text, "simple ");
    assert.deepEqual(
      simpleOnly.covering.map((c) => c.claimId),
      ["c-simple"],
    );

    const overlap = segments.find((s) => s.start === 44 && s.end === 59);
    assert.ok(overlap);
    assert.equal(overlap.text, "admin dashboard");
    assert.deepEqual(
      overlap.covering.map((c) => c.claimId),
      ["c-simple", "c-admin"],
    );
  });
});
