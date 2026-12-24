import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mintLinkToken } from "@/lib/sign-in-link/mint.mjs";

const jar = new Map<string, string>();
vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => (jar.has(name) ? { name, value: jar.get(name)! } : undefined),
    set: (name: string, value: string, options?: { maxAge?: number }) =>
      void (options?.maxAge === 0 ? jar.delete(name) : jar.set(name, value)),
    getAll: () => [...jar.keys()].map((name) => ({ name })),
    delete: (cookie: string | { name: string; secure?: boolean }) => {
      const { name, secure } = typeof cookie === "string" ? { name: cookie, secure: false } : cookie;
      // As a browser does: a prefixed name goes only with Secure.
      if (secure || !name.startsWith("__")) jar.delete(name);
    },
  }),
}));

const USER = { id: 42, email: "user@example.test", name: "User" };
vi.mock("@/lib/vexa-admin-api", () => ({
  findUserByEmail: async () => ({ success: true, data: USER }),
  createUser: async () => ({ success: false }),
  createUserToken: async () => ({ success: true, data: { token: "user-token" } }),
  bindProviderSubject: async () => ({ success: true, data: { bound: "same" } }),
  redeemSigninLink: async () => ({ success: true, data: { first: true } }),
}));

beforeEach(() => {
  vi.stubEnv("VEXA_ADMIN_API_KEY", "admin-key");
  vi.stubEnv("JWT_SECRET", "a-secret-only-these-tests-use-0123456789");
  vi.stubEnv("VEXA_API_URL", "http://gateway.test");
  vi.stubEnv("VEXA_AUTH_COOKIE_NAME", "custom-token");
  vi.stubEnv("VEXA_USER_INFO_COOKIE_NAME", "custom-user-info");
});

afterEach(() => {
  jar.clear();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("configured auth cookie names", () => {
  it("a magic link signs in under the names the readers use", async () => {
    const { POST } = await import("@/app/api/auth/verify/route");
    const link = mintLinkToken(USER.email, "operator", process.env);
    const response = await POST(
      new NextRequest("http://dashboard.test/api/auth/verify", {
        method: "POST",
        headers: { "sec-fetch-site": "same-origin" },
        body: JSON.stringify({ token: link }),
      }),
    );
    expect(response.status).toBe(200);
    expect([...jar.keys()].sort()).toEqual(["custom-token", "custom-user-info", "vexa-signin-known"]);
  });

  it("an OAuth sign-in does too", async () => {
    const { authOptions } = await import("@/app/api/auth/[...nextauth]/route");
    const allowed = await authOptions.callbacks!.signIn!({
      user: { id: "g", email: USER.email },
      account: { provider: "google", type: "oauth", providerAccountId: "g" },
      profile: { sub: "1001", email: USER.email, email_verified: true },
    } as never);
    expect(allowed).toBe(true);
    expect([...jar.keys()]).toEqual(["custom-token"]);
  });

  it("logout clears the configured and the default names", async () => {
    for (const name of ["custom-token", "custom-user-info", "vexa-token", "vexa-user-info"]) jar.set(name, "x");
    jar.set("theme", "dark");
    const { POST } = await import("@/app/api/auth/logout/route");
    await POST(new NextRequest("http://dashboard.test/api/auth/logout", {
      method: "POST", headers: { "sec-fetch-site": "same-origin" },
    }));
    expect([...jar.keys()]).toEqual(["theme"]);
  });

  it("logout clears everything a sign-in with a provider left", async () => {
    for (const name of [
      "next-auth.session-token", "next-auth.state", "__Secure-next-auth.session-token.0",
      "__Secure-next-auth.pkce.code_verifier", "__Host-next-auth.csrf-token", "theme",
    ]) jar.set(name, "x");
    const { POST } = await import("@/app/api/auth/logout/route");
    await POST(new NextRequest("http://dashboard.test/api/auth/logout", {
      method: "POST", headers: { "sec-fetch-site": "same-origin" },
    }));
    expect([...jar.keys()]).toEqual(["theme"]);
  });
});
