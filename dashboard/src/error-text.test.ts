import { describe, expect, it } from "vitest";

import { HttpError } from "./api/client";
import { describeError, isNotFound } from "./error-text";

describe("describeError", () => {
  it("prefers a hint for the status", () => {
    expect(describeError(new HttpError("busy", 429), { 429: "Slow down." })).toBe("Slow down.");
  });

  it("explains a 401 without a hint", () => {
    expect(describeError(new HttpError("nope", 401))).toMatch(/credentials \(401\)/);
  });

  it("falls back to the collector's message, then a generic one", () => {
    expect(describeError(new HttpError("no such alert", 404))).toBe("no such alert");
    expect(describeError(new Error(""))).toBe("Something went wrong.");
    expect(describeError("weird")).toBe("Something went wrong.");
  });
});

describe("isNotFound", () => {
  it("is true only for a 404 from the collector", () => {
    expect(isNotFound(new HttpError("x", 404))).toBe(true);
    expect(isNotFound(new HttpError("x", 500))).toBe(false);
    expect(isNotFound(new Error("404"))).toBe(false);
  });
});
