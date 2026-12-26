import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { GET } from "@/app/api/health/route";

/** The health page counts identity as reachable only when identity answered its admin probe as a
 *  working service: 200, or 401/403 for a key it refused. Any other answer, or none, is not reachable. */
const asked: { url: string; key: string | null }[] = [];

function identityAnswers(answer: () => Promise<Response>) {
  vi.stubGlobal("fetch", vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
    asked.push({ url: String(input), key: new Headers(init?.headers).get("X-Admin-API-Key") });
    return answer();
  }));
}

async function adminApi() {
  const body = await (await GET()).json();
  return body.checks.adminApi as { configured: boolean; reachable: boolean; error?: string };
}

beforeEach(() => {
  asked.length = 0;
  vi.stubEnv("VEXA_ADMIN_API_URL", "http://identity.test");
  vi.stubEnv("VEXA_ADMIN_API_KEY", "invented-admin-key");
  vi.stubEnv("VEXA_API_URL", "");
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("the identity probe of /api/health", () => {
  it("asks a GET route identity serves, with the admin key", async () => {
    identityAnswers(async () => Response.json({ admin_exists: true }));
    await adminApi();
    expect(asked).toEqual([{ url: "http://identity.test/admin/instance", key: "invented-admin-key" }]);
  });

  it("200 is reachable with no error", async () => {
    identityAnswers(async () => Response.json({ admin_exists: true }));
    expect(await adminApi()).toEqual({ configured: true, reachable: true });
  });

  it.each([
    [401, "Invalid admin API key"],
    [403, "Access forbidden"],
  ])("%i is reachable, with the refused key named", async (code, error) => {
    identityAnswers(async () => new Response(null, { status: code }));
    expect(await adminApi()).toEqual({ configured: true, reachable: true, error });
  });

  it.each([404, 405, 500])("%i is not reachable, with an error", async (code) => {
    identityAnswers(async () => new Response(null, { status: code }));
    const check = await adminApi();
    expect(check.reachable).toBe(false);
    expect(check.error).toBeTruthy();
  });

  it("a status the table does not name is not reachable, and the error gives it", async () => {
    identityAnswers(async () => new Response(null, { status: 405 }));
    expect((await adminApi()).error).toContain("405");
  });

  it("no answer within 5 s is a timeout", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn((_input: string, init?: RequestInit) => new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
    })));
    const pending = adminApi();
    await vi.advanceTimersByTimeAsync(5000);
    expect(await pending).toEqual({ configured: true, reachable: false, error: "Connection timeout" });
  });
});
