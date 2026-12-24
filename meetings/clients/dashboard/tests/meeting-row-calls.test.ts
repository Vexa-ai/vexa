// A meeting page's edit, delete and chat read name the meeting on the page, not only its link:
// one link can hold several meetings, and the API takes the newest unless told which.
import { afterEach, describe, expect, it, vi } from "vitest";
import { vexaAPI } from "@/lib/api";
import { useMeetingsStore } from "@/stores/meetings-store";
import type { Meeting } from "@/types/vexa";

const PLAT = "google_meet" as const;
const NATIVE = "abc-defg-hij";

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function meeting(id: string, name: string): Meeting {
  return {
    id, platform: PLAT, platform_specific_id: NATIVE, status: "completed",
    start_time: "2026-08-02T00:00:00Z", end_time: "2026-08-02T01:00:00Z",
    bot_container_id: null, data: { name }, created_at: "2026-08-02T00:00:00Z",
  } as Meeting;
}

afterEach(() => vi.unstubAllGlobals());

describe("calls by meeting link name the meeting row", () => {
  it("edit, delete and chat read send meeting_id", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(json({ id: 11, platform: PLAT, native_meeting_id: NATIVE, status: "completed" }))
      .mockResolvedValueOnce(json({ message: "deleted" }))
      .mockResolvedValueOnce(json({ messages: [] }));
    vi.stubGlobal("fetch", fetchMock);

    await vexaAPI.updateMeetingData(PLAT, NATIVE, "11", { name: "renamed" });
    await vexaAPI.deleteMeeting(PLAT, NATIVE, "11");
    await vexaAPI.getChatMessages(PLAT, NATIVE, "11");

    expect(fetchMock.mock.calls.map((c) => [c[0], c[1]?.method ?? "GET"])).toEqual([
      [`/api/vexa/meetings/${PLAT}/${NATIVE}?meeting_id=11`, "PATCH"],
      [`/api/vexa/meetings/${PLAT}/${NATIVE}?meeting_id=11`, "DELETE"],
      [`/api/vexa/bots/${PLAT}/${NATIVE}/chat?meeting_id=11`, "GET"],
    ]);
  });

  it("an edit of the older meeting leaves the newer one on the same link as it was", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({
      id: 11, platform: PLAT, native_meeting_id: NATIVE, status: "completed",
      start_time: "2026-08-02T00:00:00Z", end_time: "2026-08-02T01:00:00Z",
      data: { name: "renamed" }, created_at: "2026-08-02T00:00:00Z",
    })));
    const older = meeting("11", "older");
    const newer = meeting("12", "newer");
    useMeetingsStore.setState({ meetings: [newer, older], currentMeeting: older });

    await useMeetingsStore.getState().updateMeetingData(PLAT, NATIVE, "11", { name: "renamed" });

    const { meetings, currentMeeting } = useMeetingsStore.getState();
    expect(meetings.map((m) => [m.id, m.data?.name])).toEqual([["12", "newer"], ["11", "renamed"]]);
    expect(currentMeeting?.id).toBe("11");
  });

  it("a delete of the older meeting names it and leaves the newer one listed", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json({ message: "deleted" }));
    vi.stubGlobal("fetch", fetchMock);
    useMeetingsStore.setState({ meetings: [meeting("12", "newer"), meeting("11", "older")], currentMeeting: null });

    await useMeetingsStore.getState().deleteMeeting(PLAT, NATIVE, "11");

    expect(fetchMock.mock.calls[0][0]).toBe(`/api/vexa/meetings/${PLAT}/${NATIVE}?meeting_id=11`);
    expect(useMeetingsStore.getState().meetings.map((m) => m.id)).toEqual(["12"]);
  });

  it("the chat read names the meeting and shows its answer on that meeting's page", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json({ messages: [
      { sender: "Alice", text: "in the older call", timestamp: 1, is_from_bot: false },
    ] }));
    vi.stubGlobal("fetch", fetchMock);
    useMeetingsStore.setState({ currentMeeting: meeting("11", "older"), chatMessages: [] });

    await useMeetingsStore.getState().fetchChatMessages(PLAT, NATIVE, "11");

    expect(fetchMock.mock.calls[0][0]).toBe(`/api/vexa/bots/${PLAT}/${NATIVE}/chat?meeting_id=11`);
    expect(useMeetingsStore.getState().chatMessages.map((m) => m.text)).toEqual(["in the older call"]);
  });

  it("a chat answer that arrives after the page moved to another meeting is not shown there", async () => {
    let answer: (r: Response) => void = () => {};
    vi.stubGlobal("fetch", vi.fn().mockReturnValue(new Promise<Response>((resolve) => { answer = resolve; })));
    useMeetingsStore.setState({ currentMeeting: meeting("11", "older"), chatMessages: [] });

    const pending = useMeetingsStore.getState().fetchChatMessages(PLAT, NATIVE, "11");
    useMeetingsStore.setState({ currentMeeting: meeting("12", "newer"), chatMessages: [] });
    answer(json({ messages: [{ sender: "Alice", text: "in the older call", timestamp: 1, is_from_bot: false }] }));
    await pending;

    expect(useMeetingsStore.getState().chatMessages).toEqual([]);
  });
});
