import { describe, expect, it } from "vitest";
import { homeTarget } from "@/lib/home-target";

describe("the front page", () => {
  it("opens the meeting its link names", () => {
    expect(homeTarget("42")).toBe("/meetings/42");
  });

  it("opens the list without a meeting", () => {
    expect(homeTarget(undefined)).toBe("/meetings");
  });

  it.each(["", "0", "abc", "../admin", "42/../../admin", "//example.com", "42?x=1", "42\n"])(
    "takes no path or address for a meeting: %j",
    (value) => {
      expect(homeTarget(value)).toBe("/meetings");
    },
  );

  it("takes no repeated parameter", () => {
    expect(homeTarget(["1", "2"])).toBe("/meetings");
  });
});
