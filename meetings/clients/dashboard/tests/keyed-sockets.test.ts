import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const ID = "0123456789abcdef0123456789abcdef";
const SOCKET = `/bot-accounts/sessions/${ID}/vnc`;
const NOTE = "/voice-notes/vn-0123456789ab/stream";
const OWN = "https://dashboard.example.com";
const savedEnv = { ...process.env };
const logged = vi.fn();
let proxy: (typeof import("@/proxy"))["proxy"];

beforeEach(async () => {
  process.env.VEXA_API_URL = "http://gateway.test";
  delete process.env.VEXA_AUTH_COOKIE_NAME;
  delete process.env.NEXTAUTH_URL;
  delete process.env.NEXT_PUBLIC_APP_URL;
  vi.stubGlobal("fetch", async (_url: string, init: { headers: Record<string, string> }) =>
    init.headers["X-API-Key"].startsWith("key-of-")
      ? Response.json({ user_id: 7, email: "user@example.com" })
      : Response.json({ detail: "Invalid API key" }, { status: 401 })
  );
  for (const level of ["log", "info", "warn", "error"] as const) vi.spyOn(console, level).mockImplementation(logged);
  vi.resetModules();
  ({ proxy } = await import("@/proxy"));
});

afterEach(() => {
  process.env = { ...savedEnv };
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  logged.mockReset();
});

const page = { cookie: "vexa-token=key-of-alice", origin: OWN, upgrade: "websocket", connection: "Upgrade", host: "dashboard.example.com", "x-forwarded-proto": "https" };

/** The upgrade a page of the dashboard sends, with `changed` headers; undefined leaves one out. */
function open(path: string, changed: Record<string, string | undefined> = {}) {
  const headers = Object.entries({ ...page, ...changed }).filter((h): h is [string, string] => h[1] !== undefined);
  return proxy(new NextRequest(`${OWN}${path}`, { headers }));
}
const target = (res: Response) => res.headers.get("x-middleware-rewrite");
const sentKey = (res: Response) => res.headers.get("x-middleware-request-x-api-key");

function expectRefused(res: Response) {
  expect(target(res)).toBe(`${OWN}/api/auth/me`);
  expect(JSON.stringify([...res.headers])).not.toContain("key-of-");
}

describe.each([["the live view's socket", SOCKET], ["a voice note's socket", NOTE]])("%s", (_name, SOCKET) => {
  it("goes to the gateway with the key of the person whose session it is", async () => {
    const res = await open(SOCKET);
    expect(target(res)).toBe(`http://gateway.test${SOCKET}`);
    expect(sentKey(res)).toBe("key-of-alice");
  });

  it("carries no key but the session's own, so another person's session stays the gateway's to refuse", async () => {
    const res = await open(SOCKET, { cookie: "vexa-token=key-of-bob", "x-api-key": "key-of-alice" });
    expect(sentKey(res)).toBe("key-of-bob");
    expect(JSON.stringify([...res.headers])).not.toContain("key-of-alice");
  });

  it("puts the key in no address and no log, and passes no cookie or query on", async () => {
    const res = await open(`${SOCKET}?api_key=x`);
    expect(target(res)).toBe(`http://gateway.test${SOCKET}`);
    expect(res.headers.get("x-middleware-override-headers")!.split(",")).not.toContain("cookie");
    expect(JSON.stringify(logged.mock.calls)).not.toContain("key-of-");
  });

  it("is refused without a session", async () => {
    expectRefused(await open(SOCKET, { cookie: undefined }));
    expectRefused(await open(SOCKET, { cookie: "vexa-token=ended" }));
  });

  it.each([
    "https://other.example.com",
    "http://dashboard.example.com",
    "https://dashboard.example.com:8443",
    "https://dashboard.example.com.evil.example",
    "https://dashboard.example.com/",
    "null",
  ])("is refused to a page of another origin: %s", async (origin) => {
    expectRefused(await open(SOCKET, { origin }));
  });

  it("is refused when no origin is named", async () => {
    expectRefused(await open(SOCKET, { origin: undefined }));
  });

  it.each([
    `/bot-accounts/sessions/${ID}`,
    `/bot-accounts/sessions/${ID}/view/vnc.html`,
    `/bot-accounts/sessions/${ID}/vnc/more`,
    `/bot-accounts/sessions/${ID.slice(1)}/vnc`,
    `/bot-accounts/sessions/${ID.toUpperCase()}/vnc`,
    `/BOT-ACCOUNTS/sessions/${ID}/vnc`,
    `/%62ot-accounts/sessions/${ID}/vnc`,
    "/voice-notes",
    "/voice-notes/recorder",
    "/voice-notes/vn-0123456789ab",
    "/voice-notes/vn-0123456789ab/stream/more",
    "/voice-notes/vn-0123456789AB/stream",
    "/Voice-notes/vn-0123456789ab/stream",
  ])("is the only one under its address: %s", async (path) => {
    expectRefused(await open(path));
  });

  it.each(["/ws", "/api/vexa/bots", "/meetings", "/bot-accounts"])("%s gets no key", async (path) => {
    const res = await open(path);
    expect(sentKey(res)).toBeNull();
    expect(JSON.stringify([...res.headers])).not.toContain("key-of-");
  });

  it("is no plain request", async () => {
    const res = await open(SOCKET, { upgrade: undefined, connection: undefined });
    expect(res.status).toBe(404);
    expect(sentKey(res)).toBeNull();
    expectRefused(await open(SOCKET, { upgrade: "h2c" }));
  });

  it("knows its origin behind a load balancer, and by its configured address", async () => {
    const behind = { host: "10.0.0.5:3000", "x-forwarded-host": "dashboard.example.com" };
    expect(sentKey(await open(SOCKET, { ...behind, "x-forwarded-proto": "wss" }))).toBe("key-of-alice");
    expectRefused(await open(SOCKET, { host: "10.0.0.5:3000", "x-forwarded-proto": undefined }));
    process.env.NEXTAUTH_URL = `${OWN}/`;
    expect(sentKey(await open(SOCKET, { host: "10.0.0.5:3000", "x-forwarded-proto": undefined }))).toBe("key-of-alice");
  });
});
