import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** Deleting the key the dashboard is signed in with ends that sign-in: the next answer clears the
 *  cookie, the app asks who is signed in, and a new sign-in works (#1145). */
const jar = new Map<string, string>();
vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => (jar.has(name) ? { name, value: jar.get(name)! } : undefined),
    set: (name: string, value: string) => void jar.set(name, value),
    delete: (name: string) => void jar.delete(name),
  }),
}));

import { GET as me } from "@/app/api/auth/me/route";
import { POST as signIn } from "@/app/api/auth/send-magic-link/route";
import { GET as proxy } from "@/app/api/vexa/[...path]/route";
import { vexaAPI } from "@/lib/api";
import { useAuthStore } from "@/stores/auth-store";

const USER = { id: 42, email: "ada@example.com", name: "Ada" };
let live: Set<string>;
let minted: number;

async function backend(input: string | URL | Request, init?: RequestInit): Promise<Response> {
  const url = new URL(String(input instanceof Request ? input.url : input));
  const key = new Headers(init?.headers).get("X-API-Key") ?? "";
  if (url.host === "admin.test") {
    if (init?.method === "POST") {
      const token = `key-${++minted}`;
      live.add(token);
      return Response.json({ id: minted, token, user_id: 42 }, { status: 201 });
    }
    return Response.json(USER);
  }
  if (!live.has(key)) return Response.json({ detail: "Invalid API key" }, { status: 401 });
  if (url.pathname === "/auth/me") return Response.json({ user_id: 42, email: USER.email });
  return Response.json({ meetings: [], has_more: false });
}

const meetings = () =>
  proxy(new NextRequest("http://localhost:3000/api/vexa/meetings"), { params: Promise.resolve({ path: ["meetings"] }) });
const login = () =>
  signIn(new NextRequest("http://localhost:3000/api/auth/send-magic-link", {
    method: "POST", headers: { "Content-Type": "application/json", "sec-fetch-site": "same-origin" }, body: JSON.stringify({ email: USER.email }),
  }));

beforeEach(() => {
  jar.clear();
  live = new Set();
  minted = 0;
  vi.stubGlobal("fetch", vi.fn(backend));
  vi.spyOn(console, "log").mockImplementation(() => undefined);
  vi.stubEnv("VEXA_ALLOW_DIRECT_LOGIN", "true");
  vi.stubEnv("VEXA_API_URL", "http://gateway.test");
  vi.stubEnv("VEXA_ADMIN_API_URL", "http://admin.test");
  vi.stubEnv("VEXA_ADMIN_API_KEY", "admin-key");
  vi.stubEnv("SMTP_HOST", "");
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("the key the dashboard signed in with is deleted", () => {
  it("clears the sign-in and a new one works", async () => {
    expect((await login()).status).toBe(200);
    expect((await meetings()).status).toBe(200);

    live.clear();
    const refused = await meetings();
    expect(refused.status).toBe(401);
    expect((await refused.json()).detail).toBe("Your session may have expired. Please log in again.");
    expect(jar.has("vexa-token")).toBe(false);
    expect((await me()).status).toBe(401);

    expect((await login()).status).toBe(200);
    expect((await me()).status).toBe(200);
    expect((await meetings()).status).toBe(200);
  });

  it.each([[429, 429], [500, 503], [503, 503]])("a gateway that answers %i leaves the sign-in alone", async (answer, seen) => {
    expect((await login()).status).toBe(200);
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "busy" }, { status: answer })));
    expect((await me()).status).toBe(seen);
    expect(jar.has("vexa-token")).toBe(true);

    useAuthStore.setState({ user: { ...USER, id: "42" } as never, token: "key-0", isAuthenticated: true, isLoading: false });
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ error: "busy" }, { status: seen })));
    await useAuthStore.getState().checkAuth();
    expect(useAuthStore.getState().isAuthenticated).toBe(true);
  });

  it("a refused call makes the app ask who is signed in, which sends the person to sign in", async () => {
    useAuthStore.setState({ user: { ...USER, id: "42" } as never, token: "key-0", isAuthenticated: true, isLoading: false });
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "expired" }, { status: 401 })));
    await expect(vexaAPI.getMeetings()).rejects.toThrow("expired");
    await vi.waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(false));
  });
});
