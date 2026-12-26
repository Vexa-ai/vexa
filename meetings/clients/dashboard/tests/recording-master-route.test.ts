import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** A recording's master answer passes through the route as the gateway gave it: the route
 *  fetches no media itself, whatever the query says. */
const jar = new Map<string, string>([["vexa-token", "user-key"]]);
vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => (jar.has(name) ? { name, value: jar.get(name)! } : undefined),
    delete: (name: string) => void jar.delete(name),
  }),
}));

import { GET } from "@/app/api/vexa/[...path]/route";

const MASTER = { url: "/recordings/42/media/7/raw", duration_seconds: 12.5 };
const asked: string[] = [];

beforeEach(() => {
  asked.length = 0;
  vi.stubEnv("VEXA_API_URL", "http://gateway.test");
  vi.stubGlobal("fetch", vi.fn(async (input: string | URL | Request) => {
    const url = new URL(String(input instanceof Request ? input.url : input));
    asked.push(url.pathname);
    if (url.pathname === "/recordings/42/master") return Response.json(MASTER);
    return new Response(new Uint8Array(64), { headers: { "Content-Type": "audio/wav" } });
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("a recording's master", () => {
  it.each(["type=audio", "type=audio&proxy=1"])("asked with %s is the gateway's answer", async (query) => {
    const answer = await GET(new NextRequest(`http://localhost:3000/api/vexa/recordings/42/master?${query}`), {
      params: Promise.resolve({ path: ["recordings", "42", "master"] }),
    });
    expect(answer.status).toBe(200);
    expect(await answer.json()).toEqual(MASTER);
    expect(asked).toEqual(["/recordings/42/master"]);
  });
});
