// A mailed link that is used up but signs nobody in leaves no earlier session behind.
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const jar = vi.hoisted(() => ({ set: vi.fn(), delete: vi.fn() }));
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: () => undefined, set: jar.set, delete: jar.delete }),
}));
const link = vi.hoisted(() => ({ answer: { ok: true, email: "member@example.test" } as Record<string, unknown> }));
vi.mock("@/lib/sign-in-link/token", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  spendLink: async () => link.answer,
}));

import { POST as verify } from "@/app/api/auth/verify/route";

const SITE = "https://dashboard.example.test";
let tokens: "ok" | "fails";

beforeEach(() => {
  tokens = "fails";
  link.answer = { ok: true, email: "member@example.test" };
  vi.stubEnv("VEXA_ADMIN_API_URL", "http://admin.test");
  vi.stubEnv("VEXA_ADMIN_API_KEY", "an-admin-key");
  vi.stubEnv("NEXTAUTH_URL", SITE);
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    const path = new URL(url).pathname;
    if (path.startsWith("/admin/users/email/")) return Response.json({ id: "2", email: "member@example.test" });
    if (path.endsWith("/tokens")) {
      return tokens === "ok" ? Response.json({ token: "a-token" }) : Response.json({ detail: "down" }, { status: 503 });
    }
    throw new Error(`unexpected ${path}`);
  }));
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  jar.set.mockReset();
  jar.delete.mockReset();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const open = () =>
  verify(new NextRequest(`${SITE}/api/auth/verify`, {
    method: "POST", body: JSON.stringify({ token: "t" }), headers: { origin: SITE },
  }));

describe("a used-up link whose sign-in fails", () => {
  it("ends the session the browser held before", async () => {
    const answer = await open();
    expect(answer.status).toBeGreaterThanOrEqual(400);
    expect(jar.set).not.toHaveBeenCalled();
    const ended = jar.delete.mock.calls.map(([name]) => name);
    expect(ended).toEqual(expect.arrayContaining(["vexa-token", "vexa-user-info"]));
  });

  it("is not reached by a link that was refused before it was used", async () => {
    link.answer = { ok: false, reason: "expired" };
    expect((await open()).status).toBe(401);
    expect(jar.delete).not.toHaveBeenCalled();
  });

  it("is not reached by a sign-in that succeeds", async () => {
    tokens = "ok";
    expect((await open()).status).toBe(200);
    expect(jar.delete).not.toHaveBeenCalledWith("vexa-token");
  });
});

describe("the answer to a used-up link whose sign-in fails", () => {
  it("offers no retry and asks for a new link, even for a passing fault", async () => {
    const answer = await open();
    expect(answer.status).toBe(503);
    const body = await answer.json();
    expect(body.canRetry).toBe(false);
    expect(body.error).toContain("request a new one");
    expect(body.error).not.toMatch(/try again later/i);
  });
});
