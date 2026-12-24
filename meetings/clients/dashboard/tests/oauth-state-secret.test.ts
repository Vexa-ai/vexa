import { createHmac } from "crypto";
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { googleStateSecret, zoomStateSecret } from "@/lib/oauth-state-secret";

const user = vi.hoisted(() => ({ getAuthenticatedUser: vi.fn() }));
vi.mock("@/lib/auth-utils", () => user);

const NAMES = [
  "GOOGLE_OAUTH_STATE_SECRET", "ZOOM_OAUTH_STATE_SECRET", "NEXTAUTH_SECRET", "VEXA_ADMIN_API_KEY",
  "GOOGLE_CLIENT_ID", "ZOOM_OAUTH_CLIENT_ID",
];
const VALUE = "the-value-a-deployment-signs-with-today";
const saved = Object.fromEntries(NAMES.map((name) => [name, process.env[name]]));

beforeEach(() => {
  for (const name of NAMES) delete process.env[name];
  process.env.GOOGLE_CLIENT_ID = process.env.ZOOM_OAUTH_CLIENT_ID = "client";
  user.getAuthenticatedUser.mockResolvedValue({ id: "42", email: "person@example.test" });
});
afterEach(() => {
  for (const name of NAMES) {
    if (saved[name] === undefined) delete process.env[name];
    else process.env[name] = saved[name];
  }
});

async function start(provider: "calendar" | "zoom", body: object = {}) {
  const { POST } =
    provider === "zoom"
      ? await import("@/app/api/zoom/oauth/start/route")
      : await import("@/app/api/calendar/oauth/start/route");
  return POST(
    new NextRequest(`https://dash.example.test/api/${provider}/oauth/start`, {
      method: "POST",
      body: JSON.stringify(body),
    })
  );
}

describe("the secret of the provider round trip", () => {
  it("is the connection's own, then NEXTAUTH_SECRET", () => {
    process.env.NEXTAUTH_SECRET = "shared";
    expect([googleStateSecret(), zoomStateSecret()]).toEqual(["shared", "shared"]);
    process.env.GOOGLE_OAUTH_STATE_SECRET = "google";
    process.env.ZOOM_OAUTH_STATE_SECRET = "zoom";
    expect([googleStateSecret(), zoomStateSecret()]).toEqual(["google", "zoom"]);
  });

  it.each(["calendar", "zoom"] as const)(
    "signs the %s state with the given value as it is, so an earlier version reads it",
    async (provider) => {
      // The value may be the one the admin key holds: nothing compares them.
      process.env.NEXTAUTH_SECRET = process.env.VEXA_ADMIN_API_KEY = VALUE;
      const { authUrl } = await (await start(provider)).json();
      const [data, signature] = new URL(authUrl).searchParams.get("state")!.split(".");
      expect(signature).toBe(createHmac("sha256", VALUE).update(data).digest("base64url"));
    }
  );

  it.each(["calendar", "zoom"] as const)(
    "is never the admin key: %s answers that it is not configured",
    async (provider) => {
      process.env.VEXA_ADMIN_API_KEY = VALUE;
      expect((await start(provider)).status).toBe(500);
    }
  );
});

describe.each(["calendar", "zoom"] as const)("the way back from %s", (provider) => {
  const wayBack = async (returnTo: unknown) => {
    process.env.NEXTAUTH_SECRET = VALUE;
    const { authUrl } = await (await start(provider, { returnTo })).json();
    const [data] = new URL(authUrl).searchParams.get("state")!.split(".");
    return JSON.parse(Buffer.from(data, "base64url").toString()).returnTo;
  };

  it.each(["/join", "/meetings/7?tab=notes#end"])("may be %s", async (path) => {
    expect(await wayBack(path)).toBe(path);
  });

  it.each([
    "//other.example.net", "/\\other.example.net", "/\t/other.example.net", "/\n\\other.example.net", "/.//other.example.net",
    "https://other.example.net", "javascript:alert(1)", "", undefined, 7,
  ])("is never %j", async (elsewhere) => {
    expect(await wayBack(elsewhere)).toBe("/meetings");
  });
});
