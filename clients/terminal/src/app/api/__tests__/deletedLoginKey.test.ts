import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** A person can delete the very credential their browser is signed in with. The tab must then learn
 *  that its session ended (not show "Invalid API key" on every screen), and signing in again must
 *  work, without leaving a growing pile of sign-in credentials behind (#1145).
 *
 *  One stateful admin-api double carries the whole path: sign in, delete, ask, sign in again. */
let cookieJar: Record<string, string> = {};

vi.mock("next/headers", () => ({
  headers: async () => new Headers(),
  cookies: async () => ({
    get: (name: string) => (cookieJar[name] !== undefined ? { name, value: cookieJar[name] } : undefined),
    set: (name: string, value: string) => { cookieJar[name] = value; },
    delete: (name: string) => { delete cookieJar[name]; },
  }),
}));

import { findOrCreateUserToken } from "../auth/adminApi";
import { GET as me } from "../auth/me/route";
import { GET as listKeys } from "../tokens/route";
import { DELETE as deleteKey } from "../tokens/[id]/route";

interface Row { id: number; token: string; name: string; at: string }
let rows: Row[];
let nextId: number;

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

async function adminApi(url: string, init?: RequestInit): Promise<Response> {
  const { pathname, searchParams } = new URL(url);
  const method = init?.method ?? "GET";
  const body = init?.body ? JSON.parse(String(init.body)) : {};
  const mint = (name: string) => {
    const row = { id: nextId++, token: `tok-${nextId}`, name, at: new Date().toISOString() };
    rows.push(row);
    return row;
  };
  if (pathname === "/internal/validate") {
    return rows.some((r) => r.token === body.token)
      ? json({ user_id: 42, email: "ada@example.com" })
      : json({ detail: "Invalid API key" }, 401);
  }
  if (pathname === "/internal/signin-admission") return json({ admitted: true, why: "allow-list" });
  if (pathname === "/internal/sessions") {
    return json({ ...mint(body.name), user_id: 42, credential_class: "session" }, 201);
  }
  if (pathname.startsWith("/admin/users/email/")) return json({ id: 42, email: "ada@example.com" });
  if (pathname === "/admin/users/42/tokens" && method === "GET") {
    return json(rows.map((r) => ({ id: r.id, user_id: 42, scopes: ["bot"], name: r.name, created_at: r.at, last_used_at: r.at })));
  }
  if (pathname === "/admin/users/42/tokens" && method === "POST") return json(mint(searchParams.get("name") ?? ""), 201);
  const gone = pathname.match(/^\/admin\/tokens\/(\d+)$/);
  if (gone && method === "DELETE") {
    rows = rows.filter((r) => r.id !== Number(gone[1]));
    return new Response(null, { status: 204 });
  }
  return json({}, 404);
}

async function signIn() {
  const signedIn = await findOrCreateUserToken("ada@example.com");
  if (!signedIn.ok) throw new Error(`sign-in failed: ${JSON.stringify(signedIn)}`);
  cookieJar["vexa-token"] = (signedIn as unknown as { token: string }).token;
}

beforeEach(() => {
  cookieJar = {};
  rows = [];
  nextId = 1;
  vi.stubGlobal("fetch", vi.fn(adminApi));
  for (const level of ["warn", "info"] as const) vi.spyOn(console, level).mockImplementation(() => undefined);
  vi.stubEnv("VEXA_ADMIN_API_URL", "http://admin.test");
  vi.stubEnv("VEXA_ADMIN_API_KEY", "admin-secret");
  vi.stubEnv("VEXA_INTERNAL_API_SECRET", "internal-secret");
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe.each([["session", "terminal-session-secret"], ["login key", ""]])(
  "the %s this browser is signed in with is deleted", (_kind, sessionSecret) => {
    beforeEach(() => vi.stubEnv("VEXA_TERMINAL_SESSION_SECRET", sessionSecret));

    it("the tab is told its session ended, and signing in again restores it", async () => {
      await signIn();
      expect((await me()).status).toBe(200);
      const own = rows[0].id;

      await deleteKey(new Request("http://t.test"), { params: Promise.resolve({ id: String(own) }) });
      rows = rows.filter((r) => r.id !== own);
      const ended = await me();
      expect(ended.status).toBe(401);
      expect(await ended.json()).toMatchObject({ authenticated: false, reason: "session_ended" });
      expect((await listKeys()).status).toBe(401);

      await signIn();
      expect((await me()).status).toBe(200);
      expect((await listKeys()).status).toBe(200);
    });

    it("signing in again and again leaves a bounded number of sign-in credentials", async () => {
      for (let i = 0; i < 40; i += 1) await signIn();
      expect(rows.length).toBeLessThanOrEqual(15);
      expect((await me()).status).toBe(200);
    });
  });
