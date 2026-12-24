import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PUBLIC_ROUTES, SERVICE_REWRITES, requiredAccess } from "@/lib/access";
import { ADMIN_COOKIE_NAME, createAdminSessionValue } from "@/lib/admin-session";

const APP_DIR = path.resolve(__dirname, "../src/app");
const METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"];

/** Every route handler of the app, read from the tree: its path and a request path that reaches it. */
const routes = (readdirSync(APP_DIR, { recursive: true }) as string[])
  .filter((file) => /(^|\/)route\.(ts|tsx|js|jsx)$/.test(file))
  .map((file) => {
    const route = `/${path.posix.dirname(file)}`;
    const sample = route.replace(/\[\.\.\.\w+\]/g, "some/path").replace(/\[\w+\]/g, "1");
    return { route, sample };
  });
const isPublic = (route: string) => Object.hasOwn(PUBLIC_ROUTES, route);
const guarded = [
  ...routes.filter(({ route }) => !isPublic(route)),
  { route: "/ws", sample: "/ws" },
];

const fetchMock = vi.fn();
const savedEnv = { ...process.env };
let proxy: (typeof import("@/proxy"))["proxy"];

beforeEach(async () => {
  process.env.VEXA_API_URL = "http://gateway.test";
  process.env.JWT_SECRET = "a-secret-only-these-tests-use-0123456789";
  delete process.env.VEXA_AUTH_COOKIE_NAME;
  fetchMock.mockImplementation(async (_url: string, init: { headers: Record<string, string> }) =>
    init.headers["X-API-Key"] === "good"
      ? Response.json({ user_id: 7, email: "user@example.com" })
      : Response.json({ detail: "Invalid API key" }, { status: 401 })
  );
  vi.stubGlobal("fetch", fetchMock);
  vi.resetModules();
  ({ proxy } = await import("@/proxy"));
});

afterEach(() => {
  process.env = { ...savedEnv };
  vi.unstubAllGlobals();
  vi.useRealTimers();
  fetchMock.mockReset();
});

function call(pathname: string, { method = "GET", cookie = "", headers = {} } = {}) {
  return proxy(
    new NextRequest(`https://dashboard.example.com${pathname}`, {
      method,
      headers: { ...headers, ...(cookie ? { cookie } : {}) },
    })
  );
}
const passed = (res: Response) => res.headers.get("x-middleware-next") === "1";

describe("route list", () => {
  it("has every route handler under /api", () => {
    expect(routes.length).toBeGreaterThan(20);
    expect(routes.filter(({ route }) => !route.startsWith("/api/"))).toEqual([]);
  });

  it("names only existing routes as public", () => {
    const known = routes.map(({ route }) => route);
    expect(Object.keys(PUBLIC_ROUTES).filter((route) => !known.includes(route))).toEqual([]);
  });

  it("guards every rewrite in next.config.ts", async () => {
    const { default: config } = await import("../next.config");
    const rewrites = (await config.rewrites!()) as Array<{ source: string }>;
    expect(rewrites.map(({ source }) => source.replace(/\/:path\*$/, ""))).toEqual([...SERVICE_REWRITES]);
  });

  it("runs on every request: the guard sets no matcher", () => {
    const source = readFileSync(path.resolve(__dirname, "../src/proxy.ts"), "utf8");
    expect(source).not.toMatch(/export\s+(const\s+config|\{[^}]*config)/);
  });
});

describe.each(guarded)("$route", ({ sample }) => {
  const admin = sample.startsWith("/api/admin/");

  it.each(METHODS)("refuses %s without a session and calls nothing", async (method) => {
    const res = await call(sample, { method });
    expect(res.status).toBe(401);
    expect(passed(res)).toBe(false);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("refuses a session that is not valid", async () => {
    const res = await call(sample, { cookie: `vexa-token=bad; ${ADMIN_COOKIE_NAME}=bad` });
    expect(res.status).toBe(401);
    expect(passed(res)).toBe(false);
  });

  it.each(METHODS)("lets %s through with a session", async (method) => {
    const cookie = admin ? `${ADMIN_COOKIE_NAME}=${createAdminSessionValue()}` : "vexa-token=good";
    expect(passed(await call(sample, { method, cookie }))).toBe(true);
  });
});

describe("public paths", () => {
  it.each([
    ...Object.keys(PUBLIC_ROUTES),
    "/api/auth/providers",
    "/api/auth/session",
    "/api/auth/csrf",
    "/api/auth/signout",
    "/api/auth/signin",
    "/api/auth/signin/google",
    "/api/auth/callback/azure-ad",
    "/",
    "/login",
    "/meetings/12",
    "/webhooks",
    "/workspace",
    "/icons/vexadark.svg",
    "/_next/static/chunk.js",
  ])("%s needs no session", async (pathname) => {
    expect(passed(await call(pathname))).toBe(true);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("lets no cache keep what a sign-in route answers", async () => {
    expect((await call("/api/auth/me")).headers.get("cache-control")).toBe("no-store");
  });

  it.each([
    "/api",
    "/api/new-route",
    "/api/auth/new-route",
    "/api/health/more",
    "/API/vexa/x",
    "/%61pi/vexa/x",
    "/api/%68ealth",
    "/api%2fvexa/x",
    "/%2561pi/vexa/x",
    "/api/%",
    "/WS/x",
    "/%77s",
  ])("%s needs a session", (pathname) => {
    expect(requiredAccess(pathname)).toBe("user");
  });
});

describe("session check", () => {
  it("uses the configured cookie name", async () => {
    process.env.VEXA_AUTH_COOKIE_NAME = "shared-token";
    expect(passed(await call("/api/vexa/bots", { cookie: "shared-token=good" }))).toBe(true);
    expect((await call("/api/vexa/bots", { cookie: "vexa-token=good" })).status).toBe(401);
  });

  it("clears the cookies of a rejected session", async () => {
    const res = await call("/api/vexa/bots", { cookie: "vexa-token=bad" });
    expect(await res.json()).toMatchObject({ error: "Authentication failed" });
    expect(res.headers.getSetCookie().map((c) => c.split("=")[0])).toEqual(["vexa-token", "vexa-user-info"]);
  });

  it("answers 503 and keeps the cookies when the gateway cannot answer", async () => {
    for (const failure of [
      async () => Response.json({}, { status: 503 }),
      async () => Response.json({}, { status: 429 }),
      async () => Promise.reject(new Error("connect ECONNREFUSED")),
    ]) {
      fetchMock.mockImplementation(failure);
      const res = await call("/api/vexa/bots", { cookie: "vexa-token=good" });
      expect(res.status).toBe(503);
      expect(passed(res)).toBe(false);
      expect(res.headers.getSetCookie()).toEqual([]);
    }
  });

  it("asks about an accepted token once in 10 seconds, and about a rejected one every time", async () => {
    vi.useFakeTimers();
    const good = { cookie: "vexa-token=good" };
    await Promise.all([call("/api/vexa/bots", good), call("/api/vexa/meetings", good)]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(10_001);
    await call("/api/vexa/bots", good);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    await call("/api/vexa/bots", { cookie: "vexa-token=bad" });
    await call("/api/vexa/bots", { cookie: "vexa-token=bad" });
    expect(fetchMock).toHaveBeenCalledTimes(4);
  });

  it("does not take a user session for the admin API, or the reverse", async () => {
    expect((await call("/api/admin/users", { cookie: "vexa-token=good" })).status).toBe(401);
    const admin = `${ADMIN_COOKIE_NAME}=${createAdminSessionValue()}`;
    expect((await call("/api/vexa/bots", { cookie: admin })).status).toBe(401);
  });

  it("sends a refused WebSocket upgrade to a route of the app, not to the service", async () => {
    const res = await call("/ws?x=1", { headers: { upgrade: "websocket", connection: "Upgrade" } });
    expect(passed(res)).toBe(false);
    expect(res.headers.get("x-middleware-rewrite")).toBe("https://dashboard.example.com/api/auth/me");
  });
});
