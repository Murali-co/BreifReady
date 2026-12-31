import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { codePointLength, sliceCodePoints } from "./codepoints.ts";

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
});
