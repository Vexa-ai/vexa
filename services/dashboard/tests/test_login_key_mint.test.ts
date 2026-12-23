import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/auth-utils", () => ({ getAuthenticatedUserId: async () => "7" }));

import { NextRequest } from "next/server";
import { GET as listKeys } from "@/app/api/profile/keys/route";
import { createUserToken } from "@/lib/vexa-admin-api";

/** Every sign-in mints the key its cookie carries. It has a name and an end, and the person's key
 *  list leaves it out (#1868). */
beforeEach(() => {
  vi.stubEnv("VEXA_ADMIN_API_URL", "http://admin.test");
  vi.stubEnv("VEXA_ADMIN_API_KEY", "admin-key");
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("the key a sign-in mints", () => {
  it("is named and ends with its 30-day cookie", async () => {
    const fetchSpy = vi.fn(async (_url: string, _init?: RequestInit) =>
      Response.json({ id: 1, token: "vxa_bot_x", user_id: 7, scopes: ["bot"] }, { status: 201 }));
    vi.stubGlobal("fetch", fetchSpy);

    expect((await createUserToken("7")).success).toBe(true);
    const url = new URL(fetchSpy.mock.calls[0][0]);
    expect(url.pathname).toBe("/admin/users/7/tokens");
    expect(Object.fromEntries(url.searchParams)).toEqual({
      scopes: "bot,tx,browser", name: "dashboard-login", expires_in: String(60 * 60 * 24 * 30),
    });
  });

  it("is not in the person's key list", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ api_tokens: [
      { id: 1, token: "a", name: "ci", created_at: "2026-01-01" },
      { id: 2, token: "b", name: "dashboard-login", created_at: "2026-01-02" },
      { id: 3, token: "c", created_at: "2026-01-03" },
    ] })));
    const { keys } = await (await listKeys(new NextRequest("http://localhost:3000/api/profile/keys"))).json();
    expect(keys.map((k: { id: string }) => k.id)).toEqual(["1", "3"]);
  });
});
