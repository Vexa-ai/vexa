import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const setCookie = vi.hoisted(() => vi.fn());
vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => undefined, set: setCookie }) }));

import { authOptions } from "@/app/api/auth/[...nextauth]/route";
import { signInErrorMessage } from "@/lib/oauth-email";
import { providerSubject } from "@/lib/provider-subject";

const TENANT = "11111111-2222-3333-4444-555555555555";
const OBJECT = "AAAAAAAA-bbbb-cccc-dddd-eeeeeeeeeeee";
const GOOGLE = { sub: "1001", email_verified: true };
const MICROSOFT = { tid: TENANT, oid: OBJECT };

type Bind = { status?: number; body?: unknown; down?: boolean };
let bound: Record<string, string>;
let asked: string[];

/** An admin-api that keeps one account's ids by its own rule, or answers `bind` instead. */
function adminApi(bind?: Bind) {
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const path = new URL(url).pathname;
    asked.push(path);
    const answer = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
    if (path.startsWith("/admin/users/email/")) return answer({ id: "7", email: "ana@example.com" });
    if (path === "/admin/users/7/provider-subject" && init?.method === "PUT") {
      if (bind?.down) throw new TypeError("fetch failed");
      if (bind) return answer(bind.body ?? {}, bind.status);
      const { subject } = JSON.parse(String(init.body));
      const provider = subject.split(":")[0];
      const before = bound[provider];
      if (before && before !== subject) return answer({ detail: "bound to another" }, 409);
      bound[provider] = subject;
      return answer({ bound: before ? "same" : "first" });
    }
    if (path === "/admin/users/7/tokens") return answer({ token: "a-token" });
    throw new Error(`unexpected ${path}`);
  }));
}

const signIn = (provider: string, profile: object) =>
  authOptions.callbacks!.signIn!({
    user: { id: "x", email: "ana@example.com" }, account: { provider }, profile,
  } as never);

const expectNothingGiven = () => {
  expect(asked).not.toContain("/admin/users/7/tokens");
  expect(setCookie).not.toHaveBeenCalled();
};

beforeEach(() => {
  bound = {};
  asked = [];
  setCookie.mockClear();
  vi.stubEnv("VEXA_ADMIN_API_URL", "http://admin.test");
  vi.stubEnv("VEXA_ADMIN_API_KEY", "an-admin-key");
  vi.stubEnv("AZURE_AD_TENANT_ID", TENANT);
  vi.spyOn(console, "error").mockImplementation(() => {});
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("a sign-in with a provider", () => {
  it("ties the account at the first sign-in and passes the same id afterwards", async () => {
    adminApi();
    for (const [provider, profile] of [["google", GOOGLE], ["azure-ad", MICROSOFT]] as const) {
      expect(await signIn(provider, profile)).toBe(true);
      expect(await signIn(provider, profile)).toBe(true);
    }
    expect(bound).toEqual({ google: "google:1001", microsoft: `microsoft:${TENANT}:${OBJECT.toLowerCase()}` });
    expect(setCookie).toHaveBeenCalledTimes(4);
  });

  it("passes an account that 0.14 tied", async () => {
    bound = { google: "google:1001", microsoft: `microsoft:${TENANT}:${OBJECT.toLowerCase()}` };
    const before = { ...bound };
    adminApi();
    expect(await signIn("google", GOOGLE)).toBe(true);
    expect(await signIn("azure-ad", MICROSOFT)).toBe(true);
    expect(bound).toEqual(before);
  });

  it.each([
    ["google", { ...GOOGLE, sub: "2002" }],
    ["azure-ad", { ...MICROSOFT, oid: TENANT }],
    ["azure-ad", { ...MICROSOFT, tid: OBJECT }],
  ])("refuses another %s id: no key, no cookie", async (provider, profile) => {
    bound = { google: "google:1001", microsoft: `microsoft:${TENANT}:${OBJECT.toLowerCase()}` };
    adminApi();
    expect(await signIn(provider, profile)).toBe("/login?error=ProviderAccountMismatch");
    expectNothingGiven();
  });

  it.each<Bind>([
    { down: true }, { status: 404 }, { status: 422 }, { status: 500 }, { status: 503 }, { body: {} }, { body: { bound: "maybe" } },
  ])("refuses as unavailable without a clear yes: %j", async (bind) => {
    adminApi(bind);
    expect(await signIn("google", GOOGLE)).toBe("/login?error=SigninUnavailable");
    expectNothingGiven();
  });

  it("refuses a provider that sent no id, before any account is looked up", async () => {
    adminApi();
    expect(await signIn("google", { email_verified: true })).toBe("/login?error=EmailNotConfirmed");
    expect(await signIn("azure-ad", { oid: OBJECT })).toBe("/login?error=EmailNotConfirmed");
    expect(asked).toEqual([]);
    expectNothingGiven();
  });
});

it("knows no id of another provider", () => {
  expect(providerSubject("github", { sub: "1" })).toBeNull();
});

it("says on the login page why", () => {
  expect(signInErrorMessage("ProviderAccountMismatch")).toContain("tied to another Google or Microsoft account");
  expect(signInErrorMessage("SigninUnavailable")).toContain("unavailable right now");
});
