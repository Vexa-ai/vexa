import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => undefined, set: () => {} }) }));
const mail = vi.hoisted(() => ({ sent: vi.fn() }));
vi.mock("@/lib/email", () => ({ sendMagicLinkEmail: mail.sent }));

import { authOptions } from "@/app/api/auth/[...nextauth]/route";
import { POST as ask } from "@/app/api/auth/send-magic-link/route";
import { _deliveriesDone, startDelivery } from "@/lib/sign-in-link/delivery";

const SITE = "https://vexa.example.com";
const ADDRESS = "ana.person@example.com";

/** admin-api's answers for one case; an error answer names the address, as an upstream message may. */
type Case = { find?: number; admitted?: boolean; create?: number; token?: number };

function adminApi(c: Case) {
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const path = new URL(url).pathname;
    const answer = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
    const failed = (status: number) => answer({ detail: `failed for ${ADDRESS}` }, status);
    if (path.startsWith("/admin/users/email/")) {
      if (c.find === 404) return answer({ detail: "not found" }, 404);
      return c.find ? failed(c.find) : answer({ id: "7", email: ADDRESS });
    }
    if (path === "/admin/signin-admission") return answer({ list_set: true, admitted: c.admitted ?? false });
    if (path === "/admin/users" && init?.method === "POST") {
      return c.create ? failed(c.create) : answer({ id: "7", email: ADDRESS });
    }
    if (path === "/admin/users/7/provider-subject") return answer({ bound: "first" });
    if (path === "/admin/users/7/tokens") return c.token ? failed(c.token) : answer({ token: "a-token" });
    throw new Error(`unexpected ${path}`);
  }));
}

const signIn = () =>
  authOptions.callbacks!.signIn!({
    user: { id: "x", email: ADDRESS },
    account: { provider: "google" },
    profile: { sub: "1001", email_verified: true },
  } as never);

let written: unknown[][];

const logged = () => JSON.stringify(written);

beforeEach(() => {
  written = [];
  vi.stubEnv("VEXA_ADMIN_API_URL", "http://admin.test");
  vi.stubEnv("VEXA_ADMIN_API_KEY", "an-admin-key");
  vi.stubEnv("NEXTAUTH_URL", SITE);
  vi.stubEnv("JWT_SECRET", "a-secret-only-these-tests-use-0123456789");
  for (const level of ["log", "info", "warn", "error"] as const) {
    vi.spyOn(console, level).mockImplementation((...args: unknown[]) => { written.push(args); });
  }
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("the sign-in logs", () => {
  it.each([
    ["a refused registration", { find: 404, admitted: false }],
    ["an account that cannot be looked up", { find: 500 }],
    ["an account that cannot be made", { find: 404, admitted: true, create: 500 }],
    ["a key that cannot be made", { token: 500 }],
  ] as const)("name no address on %s through a provider", async (_, c) => {
    adminApi(c);
    expect(await signIn()).toBe(false);
    expect(written.length).toBeGreaterThan(0);
    expect(logged()).not.toContain(ADDRESS);
  });

  it("name no address on a direct sign-in", async () => {
    adminApi({});
    vi.stubEnv("VEXA_ALLOW_DIRECT_LOGIN", "true");
    vi.stubEnv("SMTP_HOST", "");
    const asked = new NextRequest(`${SITE}/api/auth/send-magic-link`, {
      method: "POST", body: JSON.stringify({ email: ADDRESS }), headers: { origin: SITE },
    });
    expect((await ask(asked)).status).toBe(200);
    expect(written.length).toBeGreaterThan(0);
    expect(logged()).not.toContain(ADDRESS);
  });

  it("name no address when the mail relay refuses the recipient", async () => {
    adminApi({});
    mail.sent.mockRejectedValueOnce(Object.assign(
      new Error(`Can't send mail - all recipients were rejected: 550 5.1.1 <${ADDRESS}>: Recipient address rejected`),
      { code: "EENVELOPE", responseCode: 550 }));
    startDelivery(ADDRESS, `${SITE}/link`);
    await _deliveriesDone();
    expect(logged()).toContain("EENVELOPE");
    expect(logged()).not.toContain(ADDRESS);
  });

  it("say why an account could not be looked up, without the upstream's words", async () => {
    adminApi({ find: 500 });
    expect(await signIn()).toBe(false);
    expect(logged()).toContain("SERVER_ERROR");
    expect(logged()).toContain("Vexa API server error");
    expect(logged()).not.toContain(ADDRESS);
  });

  it("name no address when a mailed link is refused", async () => {
    adminApi({ find: 404, admitted: false });
    startDelivery(ADDRESS, `${SITE}/link`);
    await _deliveriesDone();
    expect(written.length).toBeGreaterThan(0);
    expect(logged()).not.toContain(ADDRESS);
  });
});
