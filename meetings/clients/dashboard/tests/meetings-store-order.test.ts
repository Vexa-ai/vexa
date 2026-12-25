import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Meeting } from "@/types/vexa";

/** The list shows the answer to the newest request, and a next page that comes late neither
 *  replaces a newer list nor undoes a delete or a status change made while it loaded. */
type Page = { meetings: Meeting[]; has_more: boolean };
const pending: Array<{ params: Record<string, unknown>; answer: (page: Page) => void }> = [];

vi.mock("@/lib/api", () => ({
  VexaAPIError: class VexaAPIError extends Error {
    status = 0;
  },
  vexaAPI: {
    getMeetings: (params: Record<string, unknown>) =>
      new Promise<Page>((answer) => pending.push({ params, answer })),
    deleteMeeting: async () => undefined,
  },
}));

import { useMeetingsStore } from "@/stores/meetings-store";

const row = (id: number, status: Meeting["status"] = "completed"): Meeting => ({
  id: String(id),
  platform: "google_meet",
  platform_specific_id: `abc-defg-${id}`,
  status,
  start_time: `2026-01-01T${String(10 + (id % 10)).padStart(2, "0")}:00:00Z`,
  end_time: null,
  bot_container_id: null,
  data: {},
  created_at: "2026-01-01T00:00:00Z",
});
const ids = () => useMeetingsStore.getState().meetings.map((m) => m.id);
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

beforeEach(() => {
  pending.length = 0;
  useMeetingsStore.setState({
    meetings: [row(9), row(8)],
    hasMore: true,
    isLoadingMore: false,
    isLoadingMeetings: false,
    _filters: { exclude_planned: true },
    _offset: 50,
  });
});

describe("answers to the list that come out of order", () => {
  it("show the newest search, not the one typed before it", async () => {
    const first = useMeetingsStore.getState().fetchMeetings({ search: "a", exclude_planned: true });
    const second = useMeetingsStore.getState().fetchMeetings({ search: "ab", exclude_planned: true });
    pending[1].answer({ meetings: [row(2)], has_more: false });
    await second;
    pending[0].answer({ meetings: [row(1), row(3)], has_more: true });
    await first;
    expect(ids()).toEqual(["2"]);
    expect(useMeetingsStore.getState().hasMore).toBe(false);
  });

  it("do not let a late next page join a newer filtered list", async () => {
    const more = useMeetingsStore.getState().fetchMoreMeetings();
    const filtered = useMeetingsStore.getState().fetchMeetings({ status: "failed", exclude_planned: true });
    pending[1].answer({ meetings: [row(5, "failed")], has_more: false });
    await filtered;
    pending[0].answer({ meetings: [row(7), row(6)], has_more: true });
    await more;
    expect(ids()).toEqual(["5"]);
    expect(useMeetingsStore.getState().hasMore).toBe(false);
    expect(useMeetingsStore.getState().isLoadingMore).toBe(false);
  });

  it("do not replace the first page loaded with the page", async () => {
    const search = useMeetingsStore.getState().fetchMeetings({ search: "a", exclude_planned: true });
    const more = useMeetingsStore.getState().fetchMoreMeetings();
    useMeetingsStore.getState().hydrateMeetings({ state: "ready", meetings: [row(4), row(3)], hasMore: true });
    pending[0].answer({ meetings: [row(1)], has_more: false });
    pending[1].answer({ meetings: [row(7)], has_more: false });
    await Promise.all([search, more]);
    expect(ids()).toEqual(["4", "3"]);
    expect(useMeetingsStore.getState().hasMore).toBe(true);
    expect(useMeetingsStore.getState().isLoadingMore).toBe(false);
  });

  it("keep a delete and a status change made while the next page loaded", async () => {
    useMeetingsStore.setState({ meetings: [row(9, "active"), row(8)] });
    const more = useMeetingsStore.getState().fetchMoreMeetings();
    await useMeetingsStore.getState().deleteMeeting("google_meet", "abc-defg-8", "8");
    useMeetingsStore.getState().updateMeetingStatus("9", "completed");
    pending[0].answer({ meetings: [row(7)], has_more: false });
    await more;
    await settle();
    expect(ids()).toEqual(["9", "7"]);
    expect(useMeetingsStore.getState().meetings[0].status).toBe("completed");
  });
});
