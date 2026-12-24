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

const fetchMock = vi.fn();
const savedEnv = { ...process.env };

beforeEach(() => {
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
