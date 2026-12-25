import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { findUserByEmail } from "@/lib/vexa-admin-api";

/** How a call to admin-api ends when admin-api does not answer as it should. */
beforeEach(() => {
  vi.stubEnv("VEXA_ADMIN_API_URL", "http://admin.test");
  vi.stubEnv("VEXA_ADMIN_API_KEY", "admin-key");
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

/** Headers come at once; the body never ends, and stops only when the request is aborted. */
function stalledBody(status: number) {
  vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
    const body = new ReadableStream<Uint8Array>({
      start(stream) {
        stream.enqueue(new TextEncoder().encode('{"id": 4'));
        init?.signal?.addEventListener("abort", () =>
          stream.error(new DOMException("This operation was aborted", "AbortError")));
      },
    });
    return new Response(body, { status, headers: { "Content-Type": "application/json" } });
  }));
}

describe("a call to admin-api that cannot connect", () => {
  it.each(["ECONNREFUSED", "ENOTFOUND"])("(%s) tells the person no setting, and the log names the right one", async (code) => {
    const log = vi.spyOn(console, "error").mockImplementation(() => undefined);
    vi.stubGlobal("fetch", vi.fn(async () => {
      throw new TypeError("fetch failed", { cause: Object.assign(new Error(code), { code }) });
    }));

    const { error } = await findUserByEmail("ada@example.com");
    expect(error?.code).toBe("NETWORK_ERROR");
    expect(error?.message).toBe("The account service cannot be reached right now. Please try again later.");
    const said = log.mock.calls.flat().join(" ");
    expect(said).toContain(code);
    expect(said).toContain("VEXA_ADMIN_API_URL");
    expect(said).not.toMatch(/VEXA_API_URL|admin-key|ada@example\.com/);
  });
});

describe("a call to admin-api whose body stalls", () => {
  it("ends at its time limit", async () => {
    vi.useFakeTimers();
    stalledBody(200);
    let ended = false;
    const call = findUserByEmail("ada@example.com").finally(() => { ended = true; });
    await vi.advanceTimersByTimeAsync(15_001);
    expect(ended).toBe(true);
    expect((await call).error?.code).toBe("TIMEOUT");
  });

  it("ends at its time limit when it is an error answer, with that answer's code", async () => {
    vi.useFakeTimers();
    stalledBody(500);
    let ended = false;
    const call = findUserByEmail("ada@example.com").finally(() => { ended = true; });
    await vi.advanceTimersByTimeAsync(15_001);
    expect(ended).toBe(true);
    expect((await call).error).toMatchObject({ code: "SERVER_ERROR", details: "Could not read error response" });
  });
});
