// An admin API refusal's details are always text, whatever shape its body has.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { findUserByEmail } from "@/lib/vexa-admin-api";

beforeEach(() => {
  vi.stubEnv("VEXA_ADMIN_API_URL", "http://admin.test");
  vi.stubEnv("VEXA_ADMIN_API_KEY", "admin-key");
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("an admin API refusal", () => {
  it("gives a list-form validation error as text", async () => {
    const detail = [{ loc: ["body", "email"], msg: "value is not a valid email address", type: "value_error" }];
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail }, { status: 422 })));

    const result = await findUserByEmail("not-an-address");

    expect(result.success).toBe(false);
    expect(typeof result.error?.details).toBe("string");
    expect(result.error?.details).toContain("value is not a valid email address");
  });

  it("keeps a text detail as it is", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "User not found" }, { status: 404 })));
    expect((await findUserByEmail("a@example.test")).error?.details).toBe("User not found");
  });
});
