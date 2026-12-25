import { readFileSync } from "node:fs";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

let vexaAPI: typeof import("@/lib/api").vexaAPI;

beforeAll(async () => {
  // A dashboard served under a sub-path.
  vi.stubEnv("NEXT_PUBLIC_BASE_PATH", "/vexa");
  vi.resetModules();
  ({ vexaAPI } = await import("@/lib/api"));
});

afterEach(() => vi.unstubAllGlobals());

describe("the Speak card's requests", () => {
  it("speak under the dashboard's base path", async () => {
    const fetchMock = vi.fn(async () => new Response(null, { status: 202 }));
    vi.stubGlobal("fetch", fetchMock);
    await vexaAPI.speak("google_meet", "abc-defg-hij", "Hello", "alloy");
    expect(fetchMock).toHaveBeenCalledWith("/vexa/api/vexa/bots/google_meet/abc-defg-hij/speak", expect.objectContaining({ method: "POST" }));
  });

  it("report a refused stop", async () => {
    const fetchMock = vi.fn(async () => new Response("bot not found", { status: 500 }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(vexaAPI.stopSpeaking("google_meet", "abc-defg-hij")).rejects.toThrow("bot not found");
    expect(fetchMock).toHaveBeenCalledWith("/vexa/api/vexa/bots/google_meet/abc-defg-hij/speak", { method: "DELETE" });
  });

  it("say why a speak was refused", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "the bot is not in the meeting" }, { status: 409 })));
    await expect(vexaAPI.speak("google_meet", "abc-defg-hij", "Hello", "alloy")).rejects.toThrow("the bot is not in the meeting");
  });

  it("are the ones the meeting page sends", () => {
    const page = readFileSync(new URL("../src/app/meetings/[id]/page.tsx", import.meta.url), "utf8");
    expect(page).not.toMatch(/fetch\(`\/api\//);
    expect(page).toContain("vexaAPI.speak(");
    expect(page).toContain("vexaAPI.stopSpeaking(");
  });

  it("are offered only while the bot is in the meeting, as the speak route refuses any other status", () => {
    const page = readFileSync(new URL("../src/app/meetings/[id]/page.tsx", import.meta.url), "utf8");
    const card = page.slice(0, page.indexOf("<TtsSpeakCard"));
    const shownWhen = card.slice(card.lastIndexOf("{"));
    expect(shownWhen).toContain('currentMeeting.status === "active"');
    expect(shownWhen).not.toContain("joining");
  });
});
