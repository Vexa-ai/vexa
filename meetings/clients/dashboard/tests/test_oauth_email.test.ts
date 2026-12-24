import { beforeEach, describe, expect, it, vi } from "vitest";

const { findUserByEmail, nextAuth } = vi.hoisted(() => ({ findUserByEmail: vi.fn(), nextAuth: vi.fn(() => vi.fn()) }));
vi.mock("next-auth", () => ({ default: nextAuth }));
vi.mock("next/headers", () => ({ cookies: vi.fn(async () => ({ set: vi.fn(), get: vi.fn() })) }));
vi.mock("@/lib/vexa-admin-api", () => ({
  findUserByEmail,
  createUser: vi.fn(),
  bindProviderSubject: vi.fn(async () => ({ success: true, data: { bound: "same" } })),
  createUserToken: vi.fn(async () => ({ success: true, data: { token: "t" } })),
}));

import { EMAIL_NOT_CONFIRMED, oauthEmailIsConfirmed, signInErrorMessage } from "@/lib/oauth-email";
import { authOptions } from "@/app/api/auth/[...nextauth]/route";

const ONE_TENANT = "0f0e0d0c-0000-0000-0000-000000000000";

describe("oauthEmailIsConfirmed", () => {
  it("needs Google's verified mark", () => {
    expect(oauthEmailIsConfirmed("google", { email_verified: true }, undefined)).toBe(true);
    expect(oauthEmailIsConfirmed("google", { email_verified: false }, undefined)).toBe(false);
    expect(oauthEmailIsConfirmed("google", undefined, undefined)).toBe(false);
  });

  it("trusts one named tenant, and needs xms_edov from a shared one", () => {
    expect(oauthEmailIsConfirmed("azure-ad", {}, ONE_TENANT)).toBe(true);
    for (const shared of ["common", "Organizations", "consumers", "", undefined]) {
      expect(oauthEmailIsConfirmed("azure-ad", {}, shared)).toBe(false);
      expect(oauthEmailIsConfirmed("azure-ad", { xms_edov: false }, shared)).toBe(false);
      expect(oauthEmailIsConfirmed("azure-ad", { xms_edov: true }, shared)).toBe(true);
    }
  });

  it("knows no other provider", () => {
    expect(oauthEmailIsConfirmed("github", { email_verified: true }, undefined)).toBe(false);
  });
});

describe("the OAuth sign-in", () => {
  const signIn = (provider: string, profile: object) =>
    authOptions.callbacks!.signIn!({
      user: { id: "1", email: "a@example.com" },
      account: { provider, type: "oauth", providerAccountId: "1" },
      profile,
    } as never);

  beforeEach(() => {
    findUserByEmail.mockReset().mockResolvedValue({ success: true, data: { id: 1, email: "a@example.com" } });
    vi.stubEnv("AZURE_AD_TENANT_ID", "common");
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

  it("sends an unconfirmed address back to the login page before any account is looked up", async () => {
    for (const provider of ["google", "azure-ad"]) {
      expect(await signIn(provider, {})).toBe(`/login?error=${EMAIL_NOT_CONFIRMED}`);
    }
    expect(findUserByEmail).not.toHaveBeenCalled();
  });

  it("signs a confirmed address in", async () => {
    expect(await signIn("google", { sub: "1001", email_verified: true })).toBe(true);
    expect(await signIn("azure-ad", { tid: "t", oid: "o", xms_edov: true })).toBe(true);
  });

  it.each([
    ["/meetings/7", "https://vexa.example.com/meetings/7"],
    ["https://vexa.example.com/meetings", "https://vexa.example.com/meetings"],
    ["https://vexa.example.com.example.net/", "https://vexa.example.com/"],
    ["//other.example.net/", "https://vexa.example.com/"],
    ["http://[", "https://vexa.example.com/"],
  ])("leads from %s to %s", async (url, target) => {
    expect(await authOptions.callbacks!.redirect!({ url, baseUrl: "https://vexa.example.com" })).toBe(target);
  });
});

describe("the login page's message", () => {
  it("says why the sign-in was refused, and only then", () => {
    expect(signInErrorMessage(EMAIL_NOT_CONFIRMED)).toContain("did not confirm");
    expect(signInErrorMessage("Callback")).toBeNull();
    expect(signInErrorMessage(null)).toBeNull();
  });
});
