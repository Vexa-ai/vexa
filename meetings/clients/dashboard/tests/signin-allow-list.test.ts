import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => undefined, set: vi.fn(), delete: vi.fn() }) }));
const mail = vi.hoisted(() => ({ sent: vi.fn() }));
vi.mock("@/lib/email", () => ({ sendMagicLinkEmail: mail.sent }));

import { authOptions } from "@/app/api/auth/[...nextauth]/route";
import { POST as sendLink } from "@/app/api/auth/send-magic-link/route";
import { POST as verify } from "@/app/api/auth/verify/route";
import { _deliveriesDone } from "@/lib/sign-in-link/delivery";
import { mintLinkToken } from "@/lib/sign-in-link/mint.mjs";

const SECRET = "a-secret-only-these-tests-use-0123456789";
type Answer = { status?: number; body?: unknown; down?: boolean };
let made: string[];

/** An admin-api that knows member@example.com and gives `admission` at the sign-in door. */
function adminApi(admission: Answer) {
  made = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const path = new URL(url).pathname;
    const answer = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
    if (path === "/admin/signin-admission") {
      if (admission.down) throw new TypeError("fetch failed");
      return answer(admission.body, admission.status);
    }
    if (path.startsWith("/admin/users/email/")) {
      return path.endsWith(encodeURIComponent("member@example.com"))
        ? answer({ id: "1", email: "member@example.com" })
        : answer({ detail: "User not found" }, 404);
    }
    if (path === "/admin/signin-links/redeem") return answer({ first: true });
    if (path === "/admin/rate/take") return answer({ allowed: true, count: 1 });
    if (path.endsWith("/provider-subject")) return answer({ bound: "first" });
    if (path.endsWith("/tokens")) return answer({ token: "a-token" });
    if (path === "/admin/users" && init?.method === "POST") {
      made.push(JSON.parse(String(init.body)).email);
      return answer({ id: "2", email: made[0] });
    }
    throw new Error(`unexpected ${path}`);
  }));
}

const post = (body: unknown) =>
  new NextRequest("http://dashboard.test/api/auth", {
    method: "POST", headers: { "sec-fetch-site": "same-origin" }, body: JSON.stringify(body),
  });
const DOORS: Record<string, (email: string) => Promise<boolean>> = {
  "the opened link": async (email) =>
    (await verify(post({ token: mintLinkToken(email, "operator", process.env) }))).status === 200,
  "the mailed link": async (email) => {
    mail.sent.mockClear();
    // The answer is the same for every address: only the mail tells.
    expect((await sendLink(post({ email }))).status).toBe(200);
    await _deliveriesDone();
    return mail.sent.mock.calls.length === 1;
  },
  "a provider": async (email) =>
    (await authOptions.callbacks!.signIn!({
      user: { id: "g", email }, account: { provider: "google" }, profile: { sub: "1001", email, email_verified: true },
    } as never)) === true,
};

const OFF = { body: { admitted: false, list_set: false } };
const LISTED = { body: { admitted: true, list_set: true } };
const NOT_LISTED = { body: { admitted: false, list_set: true } };

beforeEach(() => {
  vi.stubEnv("VEXA_ADMIN_API_URL", "http://admin.test");
  vi.stubEnv("VEXA_ADMIN_API_KEY", "an-admin-key");
  vi.stubEnv("JWT_SECRET", SECRET);
  vi.stubEnv("NEXTAUTH_SECRET", SECRET);
  vi.stubEnv("NEXTAUTH_URL", "https://dashboard.example.com");
  for (const name of ["SMTP_HOST", "SMTP_USER", "SMTP_PASS"]) vi.stubEnv(name, "x");
  vi.stubEnv("ALLOWED_EMAIL_DOMAINS", "");
  vi.spyOn(console, "error").mockImplementation(() => {});
  vi.spyOn(console, "warn").mockImplementation(() => {});
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe.each(Object.entries(DOORS))("sign-in through %s", (_name, admits) => {
  it("turns away an address that the list does not hold, open registration or not", async () => {
    vi.stubEnv("ALLOW_REGISTRATIONS", "true");
    adminApi(NOT_LISTED);
    expect(await admits("stranger@example.net")).toBe(false);
    expect(made).toEqual([]);
  });

  it("lets in an address that the list holds", async () => {
    vi.stubEnv("ALLOW_REGISTRATIONS", "false");
    adminApi(LISTED);
    expect(await admits("new@example.com")).toBe(true);
  });

  it.each([["true", true], ["false", false], ["", false], [undefined, false]])(
    "without a list ALLOW_REGISTRATIONS=%s decides: %s",
    async (value, expected) => {
      vi.stubEnv("ALLOW_REGISTRATIONS", value);
      adminApi(OFF);
      expect(await admits("new@example.com")).toBe(expected);
    },
  );

  it("always lets in an address that has an account", async () => {
    vi.stubEnv("ALLOW_REGISTRATIONS", "false");
    adminApi(NOT_LISTED);
    expect(await admits("member@example.com")).toBe(true);
  });

  it.each([
    { down: true },
    { status: 404, body: { detail: "Not Found" } },
    { status: 503, body: {} },
    { body: {} },
    { body: { admitted: "yes", list_set: true } },
  ])("makes no account when the list cannot be read: %j", async (admission) => {
    vi.stubEnv("ALLOW_REGISTRATIONS", "true");
    adminApi(admission);
    expect(await admits("new@example.com")).toBe(false);
    expect(made).toEqual([]);
  });
});
