import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const findUserByEmail = vi.fn();
const redeemSigninLink = vi.fn();
const getAuthenticatedUserId = vi.fn();
const cookieValues = new Map<string, string>();

vi.mock("@/lib/vexa-admin-api", () => ({
  findUserByEmail: (...args: unknown[]) => findUserByEmail(...args),
  redeemSigninLink: (...args: unknown[]) => redeemSigninLink(...args),
}));
vi.mock("@/lib/auth-utils", () => ({
  getAuthenticatedUserId: () => getAuthenticatedUserId(),
}));
vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) =>
      cookieValues.has(name) ? { name, value: cookieValues.get(name)! } : undefined,
    delete: (name: string) => void cookieValues.delete(name),
  }),
}));

const ENV_KEYS = [
  "VEXA_API_URL",
  "VEXA_ADMIN_API_URL",
  "VEXA_ADMIN_API_KEY",
  "VEXA_API_KEY",
  "JWT_SECRET",
  "SMTP_HOST",
  "SMTP_USER",
  "SMTP_PASS",
  "NEXTAUTH_URL",
];
const savedEnv: Record<string, string | undefined> = {};

beforeEach(() => {
  for (const key of ENV_KEYS) savedEnv[key] = process.env[key];
  process.env.VEXA_API_URL = "http://gateway.test";
  process.env.VEXA_ADMIN_API_URL = "http://admin.test";
  process.env.VEXA_ADMIN_API_KEY = "admin-key";
  getAuthenticatedUserId.mockResolvedValue("42");
});

afterEach(() => {
  for (const key of ENV_KEYS) {
    if (savedEnv[key] === undefined) delete process.env[key];
    else process.env[key] = savedEnv[key];
  }
  cookieValues.clear();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

function jsonRequest(url: string, body: unknown, init: { cookie?: string } = {}) {
  return new NextRequest(url, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(init.cookie ? { cookie: init.cookie } : {}),
    },
    body: JSON.stringify(body),
  });
}

describe("POST /api/webhooks/test", () => {
  it.each([
    "http://169.254.169.254/latest/meta-data/",
    "http://localhost:8080/hook",
    "http://10.0.0.5/hook",
    "http://admin-api:8001/admin/users",
    "file:///etc/passwd",
  ])("refuses %s without sending anything", async (url) => {
    getAuthenticatedUserId.mockResolvedValue("42");
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    const { POST } = await import("@/app/api/webhooks/test/route");
    const res = await POST(jsonRequest("https://dashboard.example.com/api/webhooks/test", { url }));
    expect(res.status).toBe(400);
    expect((await res.json()).success).toBe(false);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("requires a signed-in user", async () => {
    getAuthenticatedUserId.mockResolvedValue(null);
    const { POST } = await import("@/app/api/webhooks/test/route");
    const res = await POST(
      jsonRequest("https://dashboard.example.com/api/webhooks/test", {
        url: "https://hooks.example.com/",
      })
    );
    expect(res.status).toBe(401);
  });
});

describe("GET /api/webhooks/deliveries", () => {
  it("reads test deliveries for the signed-in user, ignoring a userId parameter", async () => {
    cookieValues.set("vexa-token", "user-token");
    getAuthenticatedUserId.mockResolvedValue("42");
    const fetchSpy = vi.fn(async (url: string) => {
      if (url.endsWith("/meetings")) return new Response(JSON.stringify({ meetings: [] }));
      return new Response(JSON.stringify({ data: { webhook_deliveries: [] } }));
    });
    vi.stubGlobal("fetch", fetchSpy);

    const { GET } = await import("@/app/api/webhooks/deliveries/route");
    const res = await GET(
      new NextRequest("https://dashboard.example.com/api/webhooks/deliveries?userId=7&time_range=7d")
    );
    expect(res.status).toBe(200);
    const urls = fetchSpy.mock.calls.map((call) => String(call[0]));
    expect(urls).toContain("http://admin.test/admin/users/42");
    expect(urls.some((u) => u.includes("/admin/users/7"))).toBe(false);
  });

  it("skips user-data deliveries when the session does not resolve to a user", async () => {
    cookieValues.set("vexa-token", "user-token");
    getAuthenticatedUserId.mockResolvedValue(null);
    const fetchSpy = vi.fn(
      async (_url: string, _init?: RequestInit) => new Response(JSON.stringify({ deliveries: [] }))
    );
    vi.stubGlobal("fetch", fetchSpy);

    const { GET } = await import("@/app/api/webhooks/deliveries/route");
    const res = await GET(
      new NextRequest("https://dashboard.example.com/api/webhooks/deliveries?userId=..%2Fusers")
    );
    expect(res.status).toBe(200);
    // Only the owner-scoped ledger read, with the session's own token (#841): no user-data
    // fetch without a resolved user, and the userId parameter reaches no URL.
    expect(fetchSpy.mock.calls.map((call) => String(call[0]))).toEqual([
      "http://gateway.test/user/webhook/deliveries?limit=100",
    ]);
    const [, init] = fetchSpy.mock.calls[0];
    expect((init?.headers as Record<string, string>)["X-API-Key"]).toBe("user-token");
  });
});

describe("GET /api/webhooks/deliveries/:meetingId", () => {
  const params = (meetingId: string) => ({ params: Promise.resolve({ meetingId }) });

  it("refuses a request without a user session, even with a service key configured", async () => {
    process.env.VEXA_API_KEY = "service-key";
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    const { GET } = await import("@/app/api/webhooks/deliveries/[meetingId]/route");
    const res = await GET(
      new NextRequest("https://dashboard.example.com/api/webhooks/deliveries/5"),
      params("5")
    );
    expect(res.status).toBe(401);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("calls the gateway with the user's own token", async () => {
    process.env.VEXA_API_KEY = "service-key";
    cookieValues.set("vexa-token", "user-token");
    const fetchSpy = vi.fn(
      async (_url: string, _init?: RequestInit) => new Response(JSON.stringify({ attempts: [] }))
    );
    vi.stubGlobal("fetch", fetchSpy);
    const { GET } = await import("@/app/api/webhooks/deliveries/[meetingId]/route");
    const res = await GET(
      new NextRequest("https://dashboard.example.com/api/webhooks/deliveries/5"),
      params("5")
    );
    expect(res.status).toBe(200);
    const [url, init] = fetchSpy.mock.calls[0];
    expect(url).toBe("http://gateway.test/user/webhook/deliveries?limit=100");
    expect((init?.headers as Record<string, string>)["X-API-Key"]).toBe("user-token");
  });
});

describe("requests without a user session, with a service key configured", () => {
  const params = (...path: string[]) => ({ params: Promise.resolve({ path }) });
  const fetchSpy = vi.fn(
    async (_url: string, _init?: RequestInit) =>
      new Response(JSON.stringify({ meetings: [] }), {
        headers: { "Content-Type": "application/json" },
      })
  );

  beforeEach(() => {
    process.env.VEXA_API_KEY = "service-key";
    vi.stubGlobal("fetch", fetchSpy);
  });

  it.each([["meetings"], ["bots/status"], ["recordings/5"]])(
    "the API proxy refuses GET /%s",
    async (path) => {
      const { GET } = await import("@/app/api/vexa/[...path]/route");
      const res = await GET(
        new NextRequest(`https://dashboard.example.com/api/vexa/${path}`),
        params(...path.split("/"))
      );
      expect(res.status).toBe(401);
      expect(fetchSpy).not.toHaveBeenCalled();
    }
  );

  it.each([["meetings"], ["bots/status"]])(
    "the API proxy calls GET /%s with the user's own token",
    async (path) => {
      cookieValues.set("vexa-token", "user-token");
      const { GET } = await import("@/app/api/vexa/[...path]/route");
      const res = await GET(
        new NextRequest(`https://dashboard.example.com/api/vexa/${path}`),
        params(...path.split("/"))
      );
      expect(res.status).toBe(200);
      const [, init] = fetchSpy.mock.calls[0];
      expect((init?.headers as Record<string, string>)["X-API-Key"]).toBe("user-token");
    }
  );

  it("the runtime config carries only the user's own token", async () => {
    const { GET } = await import("@/app/api/config/route");
    const request = () =>
      new NextRequest("https://dashboard.example.com/api/config", {
        headers: { host: "dashboard.example.com" },
      });
    expect((await (await GET(request())).json()).authToken).toBeNull();
    cookieValues.set("vexa-token", "user-token");
    expect((await (await GET(request())).json()).authToken).toBe("user-token");
  });

  it("the meetings page loads nothing", async () => {
    const { loadInitialMeetingsPage } = await import("@/lib/meetings-page.server");
    expect(await loadInitialMeetingsPage()).toEqual({
      state: "fallback",
      meetings: [],
      hasMore: false,
    });
    expect(fetchSpy).not.toHaveBeenCalled();
  });
});

describe("magic-link signing secret", () => {
  function enableSmtp() {
    process.env.SMTP_HOST = "smtp.example.com";
    process.env.SMTP_USER = "u";
    process.env.SMTP_PASS = "p";
    process.env.NEXTAUTH_URL = "https://dashboard.example.com";
  }

  it.each([undefined, "", "default-secret-change-me"])(
    "refuses to send a link when JWT_SECRET is %j",
    async (value) => {
      enableSmtp();
      if (value === undefined) delete process.env.JWT_SECRET;
      else process.env.JWT_SECRET = value;
      const fetchSpy = vi.fn();
      vi.stubGlobal("fetch", fetchSpy);
      const { POST } = await import("@/app/api/auth/send-magic-link/route");
      const request = jsonRequest("https://dashboard.example.com/api/auth/send-magic-link", { email: "user@example.com" });
      request.headers.set("sec-fetch-site", "same-origin");
      const res = await POST(request);
      expect(res.status).toBe(503);
      expect((await res.json()).code).toBe("JWT_SECRET_NOT_CONFIGURED");
      expect(fetchSpy).not.toHaveBeenCalled();
    }
  );

  /** The verify route, asked by its own page. */
  async function open(token: string) {
    const { POST } = await import("@/app/api/auth/verify/route");
    const request = jsonRequest("https://dashboard.example.com/api/auth/verify", { token });
    request.headers.set("sec-fetch-site", "same-origin");
    return POST(request);
  }
  const mint = async (secret: string) =>
    (await import("@/lib/sign-in-link/mint.mjs")).mintLinkToken("user@example.com", "operator", { JWT_SECRET: secret })!;
  const SECRET = "a-secret-only-these-tests-use-0123456789";

  it.each([undefined, "default-secret-change-me"])("refuses to verify a link when JWT_SECRET is %j", async (value) => {
    if (value === undefined) delete process.env.JWT_SECRET;
    else process.env.JWT_SECRET = value;
    const res = await open("anything");
    expect(res.status).toBe(503);
    expect((await res.json()).code).toBe("JWT_SECRET_NOT_CONFIGURED");
  });

  it("rejects a link signed with another secret", async () => {
    process.env.JWT_SECRET = SECRET;
    const res = await open(await mint(`another-${SECRET}`));
    expect(res.status).toBe(401);
    expect(redeemSigninLink).not.toHaveBeenCalled();
    expect(findUserByEmail).not.toHaveBeenCalled();
  });

  it("accepts a link signed with JWT_SECRET", async () => {
    process.env.JWT_SECRET = SECRET;
    redeemSigninLink.mockResolvedValue({ success: true, data: { first: true } });
    findUserByEmail.mockResolvedValue({ success: false, error: { code: "SERVER_ERROR", message: "x" } });
    const res = await open(await mint(SECRET));
    // Past the signature check: the (stubbed) user lookup is what answers.
    expect(findUserByEmail).toHaveBeenCalledWith("user@example.com");
    expect(res.status).not.toBe(401);
  });
});
