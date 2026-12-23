import { createHmac } from "crypto";
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const getAuthenticatedUserId = vi.fn();
const getUserById = vi.fn();
const updateUser = vi.fn();

vi.mock("@/lib/auth-utils", () => ({ getAuthenticatedUserId: () => getAuthenticatedUserId() }));
vi.mock("@/lib/vexa-admin-api", () => ({
  getUserById: (...args: unknown[]) => getUserById(...args),
  updateUser: (...args: unknown[]) => updateUser(...args),
}));
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: () => ({ value: "session-token" }) }),
}));

const fetchMock = vi.fn();
const savedEnv = { ...process.env };

beforeEach(() => {
  process.env.AGENT_API_URL = "http://agent.test";
  process.env.GOOGLE_CLIENT_ID = process.env.ZOOM_OAUTH_CLIENT_ID = "client";
  process.env.GOOGLE_CLIENT_SECRET = process.env.ZOOM_OAUTH_CLIENT_SECRET = "client-secret";
  process.env.GOOGLE_OAUTH_STATE_SECRET = process.env.ZOOM_OAUTH_STATE_SECRET = "state-secret";
  getAuthenticatedUserId.mockResolvedValue("42");
  fetchMock.mockImplementation(async () => Response.json({ ok: true }));
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  process.env = { ...savedEnv };
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

type Method = "GET" | "POST" | "PUT" | "DELETE";

async function agent(method: Method, path: string[], { query = "", body }: { query?: string; body?: unknown } = {}) {
  const route = await import("@/app/api/agent/[...path]/route");
  const req = new NextRequest(`https://dashboard.example.com/api/agent/x${query}`, {
    method,
    body: body === undefined ? undefined : typeof body === "string" ? body : JSON.stringify(body),
  });
  return route[method](req, { params: Promise.resolve({ path }) });
}

function sent() {
  expect(fetchMock).toHaveBeenCalledTimes(1);
  const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
  return { url: new URL(url), method: init.method, body: init.body ? JSON.parse(String(init.body)) : undefined };
}

describe("/api/agent", () => {
  const methods: Method[] = ["GET", "POST", "PUT", "DELETE"];

  it.each(methods)("%s sends the session's user when the request names none", async (method) => {
    const body = method === "GET" ? undefined : { name: "Notes" };
    expect((await agent(method, ["sessions", "s 1"], { query: "?name=a%26b", body })).status).toBe(200);
    const call = sent();
    expect(call.method).toBe(method);
    expect(call.url.pathname).toBe("/api/sessions/s%201");
    expect([...call.url.searchParams]).toEqual([["name", "a&b"], ["user_id", "42"]]);
    expect(call.body).toEqual(body && { name: "Notes", user_id: "42" });
  });

  it.each(["42", 42])("accepts the session's own user id (%j)", async (userId) => {
    await agent("PUT", ["workspace", "file"], { query: "?user_id=42", body: { user_id: userId, path: "a" } });
    const call = sent();
    expect(call.url.searchParams.getAll("user_id")).toEqual(["42"]);
    expect(call.body).toEqual({ user_id: "42", path: "a" });
  });

  it.each(methods)("%s refuses another user in the query", async (method) => {
    for (const query of ["?user_id=7", "?user_id=42&user_id=7", "?user_id="]) {
      expect((await agent(method, ["sessions"], { query })).status).toBe(403);
    }
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each(["POST", "PUT", "DELETE"] as const)("%s refuses another user in the body", async (method) => {
    for (const userId of ["7", 7, "default", "", ["42"], { id: "42" }]) {
      expect((await agent(method, ["chat"], { body: { user_id: userId } })).status).toBe(403);
    }
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("refuses a body that is not a JSON object", async () => {
    for (const body of ["user_id=7", "[]", "null", '{"user_id": NaN}']) {
      expect((await agent("POST", ["sessions"], { body })).status).toBe(400);
    }
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("keeps the path under the agent API", async () => {
    for (const path of [["..", "x"], ["."], ["a/b"], ["a\\b"]]) {
      expect((await agent("GET", path)).status).toBe(400);
    }
    expect(fetchMock).not.toHaveBeenCalled();
    await agent("GET", ["sessions?user_id=7"]);
    expect(sent().url.searchParams.getAll("user_id")).toEqual(["42"]);
  });

  it("streams a chat answer and sends the session's token with it", async () => {
    const res = await agent("POST", ["chat"], { body: { message: "hi", bot_token: "other" } });
    expect(res.headers.get("content-type")).toBe("text/event-stream");
    expect(sent().body).toEqual({ message: "hi", user_id: "42", bot_token: "session-token" });
  });

  it.each(methods)("%s refuses a request without a session", async (method) => {
    getAuthenticatedUserId.mockResolvedValue(null);
    expect((await agent(method, ["sessions"])).status).toBe(401);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe.each([
  ["zoom", () => import("@/app/api/zoom/oauth/complete/route")],
  ["calendar", () => import("@/app/api/calendar/oauth/complete/route")],
])("/api/%s/oauth/complete", (_name, load) => {
  async function complete() {
    const data = Buffer.from(
      JSON.stringify({ userId: "42", email: "user@example.com", exp: Math.floor(Date.now() / 1000) + 60 })
    ).toString("base64url");
    const signature = createHmac("sha256", "state-secret").update(data).digest("base64url");
    const { POST } = await load();
    return POST(
      new NextRequest("https://dashboard.example.com/api/x", {
        method: "POST",
        body: JSON.stringify({ code: "code", state: `${data}.${signature}` }),
      })
    );
  }

  it("connects the account for the user who started it", async () => {
    fetchMock.mockImplementation(async () => Response.json({ access_token: "a", refresh_token: "r" }));
    getUserById.mockResolvedValue({ success: true, data: { data: {} } });
    updateUser.mockResolvedValue({ success: true });
    expect((await complete()).status).toBe(200);
    expect(updateUser).toHaveBeenCalledWith("42", expect.anything());
  });

  it.each([
    ["another user", "7", 403],
    ["no user", null, 401],
  ])("refuses a session of %s", async (_case, sessionUser, status) => {
    getAuthenticatedUserId.mockResolvedValue(sessionUser);
    expect((await complete()).status).toBe(status);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(updateUser).not.toHaveBeenCalled();
  });
});
