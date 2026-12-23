import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/auth-utils", () => ({ getAuthenticatedUserId: async () => "7" }));

import { NextRequest } from "next/server";
import { GET as listKeys, POST as makeKey } from "@/app/api/profile/keys/route";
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

  it("is not in the person's key list, nor is any other client's sign-in", async () => {
    // The rows of admin-api's GET /admin/users/{id}/tokens (TokenInfo).
    const row = (id: number, name: string | null, sign_in?: boolean) => ({
      id, user_id: 7, scopes: ["bot"], name, created_at: "2026-01-01T00:00:00",
      last_used_at: null, expires_at: null, ...(sign_in === undefined ? {} : { sign_in }),
    });
    const fetchSpy = vi.fn(async (_url: string) => Response.json([
      row(1, "ci", false), row(2, "dashboard-login", true), row(3, null, false),
      row(4, "my-laptop", true),
      // an admin-api that does not mark them yet
      row(5, "Terminal-Login"), row(6, "webapp-login"), row(7, "company:42"), row(8, "deploy"),
    ]));
    vi.stubGlobal("fetch", fetchSpy);
    const { keys } = await (await listKeys(new NextRequest("http://localhost:3000/api/profile/keys"))).json();
    expect(fetchSpy.mock.calls[0][0]).toBe("http://admin.test/admin/users/7/tokens");
    expect(keys.map((k: { id: string }) => k.id)).toEqual(["1", "3", "8"]);
    expect(keys[0]).toEqual({
      id: "1", scopes: ["bot"], name: "ci", created_at: "2026-01-01T00:00:00",
      last_used_at: null, expires_at: null,
    });
  });

  const make = (name: unknown) => makeKey(new NextRequest("http://localhost:3000/api/profile/keys", {
    method: "POST", body: JSON.stringify({ name, scopes: "bot" }),
  }));

  it.each(["dashboard-login", " Terminal-Login ", "webapp-login", "company:2", 7])(
    "refuses a person's key named %s", async (name) => {
      const fetchSpy = vi.fn();
      vi.stubGlobal("fetch", fetchSpy);
      expect((await make(name)).status).toBe(400);
      expect(fetchSpy).not.toHaveBeenCalled();
    });

  it("makes a key with any other name", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ id: 9, token: "vxa_bot_y" }, { status: 201 })));
    expect((await make("ci")).status).toBe(200);
  });
});
