import jwt from "jsonwebtoken";
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const jar = new Map<string, string>();
vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => (jar.has(name) ? { name, value: jar.get(name)! } : undefined),
    set: (name: string, value: string) => void jar.set(name, value),
    delete: (name: string) => void jar.delete(name),
  }),
}));

const USER = { id: 42, email: "user@example.test", name: "User" };
vi.mock("@/lib/vexa-admin-api", () => ({
  findUserByEmail: async () => ({ success: true, data: USER }),
  createUser: async () => ({ success: false }),
  createUserToken: async () => ({ success: true, data: { token: "user-token" } }),
}));

beforeEach(() => {
  vi.stubEnv("VEXA_ADMIN_API_KEY", "admin-key");
  vi.stubEnv("JWT_SECRET", "test-jwt-secret");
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
    const link = jwt.sign({ email: USER.email, type: "magic-link" }, "test-jwt-secret");
    const response = await POST(
      new NextRequest("http://dashboard.test/api/auth/verify", {
        method: "POST",
        body: JSON.stringify({ token: link }),
      }),
    );
    expect(response.status).toBe(200);
    expect([...jar.keys()].sort()).toEqual(["custom-token", "custom-user-info"]);
  });

  it("an OAuth sign-in does too", async () => {
    const { authOptions } = await import("@/app/api/auth/[...nextauth]/route");
    const allowed = await authOptions.callbacks!.signIn!({
      user: { id: "g", email: USER.email },
      account: { provider: "google", type: "oauth", providerAccountId: "g" },
      profile: { email: USER.email, email_verified: true },
    } as never);
    expect(allowed).toBe(true);
    expect([...jar.keys()]).toEqual(["custom-token"]);
  });

  it("the agent chat reads the session under the configured name", async () => {
    jar.set("custom-token", "user-token");
    const fetchSpy = vi.fn(async (url: string, _init?: RequestInit) =>
      Response.json(String(url).endsWith("/auth/me") ? { user_id: USER.id, email: USER.email } : {}));
    vi.stubGlobal("fetch", fetchSpy);
    const { POST } = await import("@/app/api/agent/[...path]/route");
    await POST(
      new NextRequest("http://dashboard.test/api/agent/chat", { method: "POST", body: "{}" }),
      { params: Promise.resolve({ path: ["chat"] }) },
    );
    const chat = fetchSpy.mock.calls.find(([url]) => String(url).includes("/api/chat"));
    expect(String(chat?.[1]?.body)).toContain("user-token");
  });

  it("logout clears the configured and the default names", async () => {
    for (const name of ["custom-token", "custom-user-info", "vexa-token", "vexa-user-info"]) jar.set(name, "x");
    jar.set("theme", "dark");
    const { POST } = await import("@/app/api/auth/logout/route");
    await POST();
    expect([...jar.keys()]).toEqual(["theme"]);
  });
});
