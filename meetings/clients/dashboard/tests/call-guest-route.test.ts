import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { POST } from "@/app/api/call/route";
import { callLink } from "@/lib/call/doors";

const ROOM = "call-0123456789ab";
const fetchMock = vi.fn();

beforeEach(() => {
  vi.stubEnv("VEXA_API_URL", "http://gateway.test");
  fetchMock.mockImplementation(async () => Response.json({ transcribed: true }));
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  fetchMock.mockReset();
});

const ask = (body: unknown, headers: Record<string, string> = { "sec-fetch-site": "same-origin" }) =>
  POST(new NextRequest("https://vexa.example.com/api/call", {
    method: "POST", headers, body: typeof body === "string" ? body : JSON.stringify(body),
  }));

describe("a guest's request", () => {
  it("reaches the call's own door, without the browser's cookie or a key", async () => {
    const response = await ask({ room: ROOM, door: "look", invite: "s3cret" },
      { "sec-fetch-site": "same-origin", cookie: "vexa-token=someone", "x-api-key": "key" });
    expect(response.status).toBe(200);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe(`http://gateway.test/calls/${ROOM}/look`);
    expect(init.headers).toEqual({ "Content-Type": "application/json" });
    expect(JSON.parse(init.body)).toEqual({ invite: "s3cret" });
  });

  it.each([
    [{ room: ROOM, door: "link" }], [{ room: ROOM, door: "../../bots" }], [{ room: "../bots", door: "look" }],
    [{ door: "look" }], ["not json"], ["null"],
  ])("goes nowhere else: %j", async (body) => {
    expect((await ask(body)).status).toBe(404);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("from another site's page is refused", async () => {
    expect((await ask({ room: ROOM, door: "look" }, { "sec-fetch-site": "cross-site" })).status).toBe(403);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("that is too large is refused", async () => {
    expect((await ask({ room: ROOM, door: "look", invite: "x".repeat(5000) })).status).toBe(413);
  });

  it("keeps the service's refusal, and says so when the service is away", async () => {
    fetchMock.mockResolvedValueOnce(Response.json({ detail: { error: "no_such_call" } }, { status: 404 }));
    expect((await ask({ room: ROOM, door: "guest", invite: "old" })).status).toBe(404);
    fetchMock.mockRejectedValueOnce(new Error("down"));
    expect((await ask({ room: ROOM, door: "guest" })).status).toBe(502);
  });
});

describe("the link to a call", () => {
  it("carries its secret after the #, which a browser never sends to a server", () => {
    const link = new URL(callLink("https://vexa.example.com", ROOM, "s3cret"));
    expect(link.pathname).toBe(`/call/${ROOM}`);
    expect(link.hash).toBe("#s3cret");
    expect(link.search).toBe("");
  });
});
