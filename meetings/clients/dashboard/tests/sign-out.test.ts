/** A sign-out counts once the server has removed the cookie; until then the person is shown as signed in. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { elements, hooks, render, reset, settle, text } from "./fake-react";

const user = { id: "7", email: "user@example.com" };
const signedIn = { user, token: "key", isAuthenticated: true, didLogout: false };
const signedOut = { user: null, token: null, isAuthenticated: false, didLogout: true };
const savedEnv = { ...process.env };

beforeEach(() => vi.resetModules());
afterEach(() => {
  process.env = { ...savedEnv };
  vi.doUnmock("react");
  vi.doUnmock("@/stores/auth-store");
  vi.unstubAllGlobals();
});

describe("the store's sign-out", () => {
  const page = { location: { href: "https://dashboard.example.com/meetings" } };

  async function store(answer: () => Promise<Response>) {
    const kept = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      getItem: (k: string) => kept.get(k) ?? null,
      setItem: (k: string, v: string) => kept.set(k, v),
      removeItem: (k: string) => kept.delete(k),
    });
    page.location.href = "https://dashboard.example.com/meetings";
    vi.stubGlobal("window", page);
    const fetchMock = vi.fn((_url: string, _init?: RequestInit) => answer());
    vi.stubGlobal("fetch", fetchMock);
    const { useAuthStore } = await import("@/stores/auth-store");
    useAuthStore.setState(signedIn as never);
    return { useAuthStore, fetchMock };
  }

  it("keeps the person signed in until the server has answered", async () => {
    let done = (_: Response) => {};
    const { useAuthStore, fetchMock } = await store(() => new Promise((answered) => { done = answered; }));
    const ending = useAuthStore.getState().logout();
    expect(useAuthStore.getState()).toMatchObject(signedIn);
    done(Response.json({ success: true }));
    expect(await ending).toBe(true);
    expect(useAuthStore.getState()).toMatchObject(signedOut);
    expect(fetchMock.mock.calls[0]).toMatchObject(["/api/auth/logout", { method: "POST", keepalive: true }]);
    expect(fetchMock.mock.calls[0][1]?.signal).toBeInstanceOf(AbortSignal);
  });

  it.each([
    ["the network is down", async () => { throw new TypeError("fetch failed"); }],
    ["no answer comes in time", async () => { throw new DOMException("timed out", "TimeoutError"); }],
    ["the server is failing", async () => new Response("", { status: 502 })],
    ["the server refuses", async () => Response.json({}, { status: 403 })],
  ])("changes nothing and says so when %s", async (_when, answer) => {
    process.env.NEXT_PUBLIC_EXTERNAL_AUTH_URL = "https://web.example.com/account";
    const { useAuthStore } = await store(answer as () => Promise<Response>);
    expect(await useAuthStore.getState().logout()).toBe(false);
    expect(useAuthStore.getState()).toMatchObject(signedIn);
    expect(page.location.href).toBe("https://dashboard.example.com/meetings");
  });

  it("goes on to the web app's sign-out once the server has answered", async () => {
    process.env.NEXT_PUBLIC_EXTERNAL_AUTH_URL = "https://web.example.com/account";
    delete process.env.NEXT_PUBLIC_WEBAPP_URL;
    const { useAuthStore } = await store(async () => Response.json({ success: true }));
    await useAuthStore.getState().logout();
    expect(page.location.href).toMatch(/^https:\/\/web\.example\.com\/api\/auth\/signout\?/);
  });
});

describe("the header's Logout", () => {
  const push = vi.fn();
  const error = vi.fn();
  const logout = vi.fn(async () => true);

  beforeEach(() => {
    reset();
    for (const mock of [push, error, logout]) mock.mockReset();
    vi.doMock("react", async (actual) => ({ ...(await actual<typeof import("react")>()), ...hooks }));
    vi.doMock("sonner", () => ({ toast: { error } }));
    vi.doMock("next/navigation", () => ({ useRouter: () => ({ push }) }));
    vi.doMock("@/components/version-chip", () => ({ VersionChip: () => null }));
    vi.doMock("@/hooks/use-runtime-config", () => ({ useRuntimeConfig: () => ({ config: null }) }));
    vi.doMock("@/stores/auth-store", () => ({ useAuthStore: () => ({ user, logout }) }));
  });

  async function press() {
    const { Header } = await import("@/components/layout/header");
    const item = elements(render(() => Header({})))
      .find((el) => text(el.props.children as never).trim() === "Logout" && typeof el.props.onClick === "function");
    (item!.props.onClick as () => void)();
    await settle();
  }

  it("goes to the sign-in page when the sign-in has ended", async () => {
    logout.mockResolvedValue(true);
    await press();
    expect(push).toHaveBeenCalledWith("/login");
    expect(error).not.toHaveBeenCalled();
  });

  it("stays, says so and offers to try again when it has not", async () => {
    logout.mockResolvedValueOnce(false).mockResolvedValue(true);
    await press();
    expect(push).not.toHaveBeenCalled();
    expect(error).toHaveBeenCalledTimes(1);
    const [words, { action }] = error.mock.calls[0];
    expect(words).toContain("still signed in");
    action.onClick();
    await settle();
    expect(push).toHaveBeenCalledWith("/login");
  });
});
