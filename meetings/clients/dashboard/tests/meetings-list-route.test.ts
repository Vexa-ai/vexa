import { NextRequest } from "next/server";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** The list of meetings comes from GET /bots alone: when it cannot answer, the page is told so,
 *  and is never handed the running bots as if they were the whole history. */
const jar = new Map<string, string>([["vexa-token", "user-key"]]);
vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => (jar.has(name) ? { name, value: jar.get(name)! } : undefined),
    delete: (name: string) => void jar.delete(name),
  }),
}));

import { GET } from "@/app/api/vexa/[...path]/route";
import { ErrorState } from "@/components/ui/error-state";

const asked: string[] = [];
const RUNNING = { running_bots: [{ platform: "google_meet", native_meeting_id: "abc-defg-hij", container_name: "c1" }] };

function backend(bots: () => Promise<Response>) {
  vi.stubGlobal("fetch", vi.fn(async (input: string | URL | Request) => {
    const url = new URL(String(input instanceof Request ? input.url : input));
    asked.push(url.pathname);
    if (url.pathname === "/bots/status") return Response.json(RUNNING);
    return bots();
  }));
}

const list = () =>
  GET(new NextRequest("http://localhost:3000/api/vexa/meetings?exclude_planned=true"), {
    params: Promise.resolve({ path: ["meetings"] }),
  });

beforeEach(() => {
  asked.length = 0;
  vi.stubEnv("VEXA_API_URL", "http://gateway.test");
  vi.spyOn(console, "error").mockImplementation(() => undefined);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("the list of meetings when GET /bots cannot answer", () => {
  it("is 503 when /bots fails", async () => {
    backend(async () => Response.json({ detail: "boom" }, { status: 500 }));
    const answer = await list();
    expect(answer.status).toBe(503);
    const { error } = await answer.json();
    expect(error).toBe("Your meetings could not be loaded: the meeting service is unavailable (503). Please try again.");
    // The page shows it as a server that is not there, not as an unexpected fault.
    const page = renderToStaticMarkup(createElement(ErrorState, { error, onRetry: () => undefined }));
    expect(page).toContain("Server Unavailable");
    expect(asked).toEqual(["/bots"]);
  });

  it("is 503 when /bots cannot be reached or is too slow", async () => {
    backend(async () => {
      throw new DOMException("The operation was aborted due to timeout", "TimeoutError");
    });
    const answer = await list();
    expect(answer.status).toBe(503);
    expect(asked).toEqual(["/bots"]);
  });

  it("passes a refusal on as it is", async () => {
    backend(async () => Response.json({ detail: "Subscription required" }, { status: 402 }));
    const answer = await list();
    expect(answer.status).toBe(402);
    expect(await answer.json()).toEqual({ detail: "Subscription required" });
  });

  it("is the person's meetings when /bots answers", async () => {
    backend(async () => Response.json({ meetings: [{ id: 7 }], has_more: true }));
    const answer = await list();
    expect(answer.status).toBe(200);
    expect(await answer.json()).toEqual({ meetings: [{ id: 7 }], has_more: true });
  });
});
