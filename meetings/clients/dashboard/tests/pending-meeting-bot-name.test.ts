import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { hooks, render, reset, settle } from "./fake-react";

vi.mock("react", async (actual) => ({ ...(await actual<typeof import("react")>()), ...hooks }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("sonner", () => ({ toast: { promise: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/pending-meeting", () => ({ consumePendingMeetingUrl: () => "https://meet.google.com/abc-defg-hij" }));
vi.mock("@/stores/auth-store", () => ({ useAuthStore: (pick: (s: object) => unknown) => pick({ isAuthenticated: true }) }));
vi.mock("@/stores/live-store", () => ({ useLiveStore: (pick: (s: object) => unknown) => pick({ setActiveMeeting: vi.fn() }) }));
vi.mock("@/stores/meetings-store", () => ({ useMeetingsStore: (pick: (s: object) => unknown) => pick({ setCurrentMeeting: vi.fn() }) }));

const createBot = vi.fn(async (_request: object) => ({ id: 7 }));
vi.mock("@/lib/api", () => ({ vexaAPI: { createBot: (request: object) => createBot(request) } }));

let defaultBotName: string | null;

beforeEach(() => {
  reset();
  vi.resetModules();
  createBot.mockClear();
  vi.stubGlobal("fetch", async () => ({ ok: true, json: async () => ({ wsUrl: "", apiUrl: "", defaultBotName }) }));
});
afterEach(() => vi.unstubAllGlobals());

async function signIn() {
  const { usePendingMeeting } = await import("@/hooks/use-pending-meeting");
  render(() => usePendingMeeting());
  await settle();
  return createBot.mock.calls[0]?.[0] as { bot_name?: string; native_meeting_id?: string } | undefined;
}

describe("the bot sent to a meeting pasted before signing in", () => {
  it("has the name the deployment gives its bots", async () => {
    defaultBotName = "Acme Notetaker";
    expect(await signIn()).toMatchObject({ native_meeting_id: "abc-defg-hij", bot_name: "Acme Notetaker" });
  });

  it("is called Vexa where the deployment names none, as from the join form", async () => {
    defaultBotName = null;
    expect((await signIn())?.bot_name).toBe("Vexa");
  });
});
