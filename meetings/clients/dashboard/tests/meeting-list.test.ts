import { describe, expect, it } from "vitest";
import { mapRawMeeting, meetingTitle, prepareMeetingPage, type RawMeeting } from "../src/lib/meeting-list";

describe("the name of a meeting", () => {
  const named = (raw: Partial<RawMeeting>) => meetingTitle(mapRawMeeting({
    id: 1, platform: "voice_note", native_meeting_id: "vn-0123456789ab", status: "completed", start_time: "2026-08-14T10:00:00Z",
    end_time: null, bot_container_id: null, data: {}, created_at: "2026-08-14T09:59:00Z", ...raw,
  }));
  it("is the given one, else the address, and for a voice note its time", () => {
    expect(named({ data: { title: "Plan" } })).toBe("Plan");
    expect(named({ platform: "teams", native_meeting_id: "abc" })).toBe("abc");
    expect(named({})).toMatch(/^Voice note, Aug 1[345], \d\d:\d\d$/);
    expect(named({ start_time: null })).toMatch(/^Voice note, /);
  });
});

describe("meeting list preparation", () => {
  it("maps, sorts, and suppresses deleted shells before server rendering", () => {
    const page = prepareMeetingPage(
      [
        {
          id: 1,
          platform: "teams",
          native_meeting_id: "older",
          status: "completed",
          start_time: null,
          end_time: null,
          bot_container_id: null,
          data: {},
          created_at: "2026-08-14T10:00:00Z",
        },
        {
          id: 2,
          platform: "google_meet",
          native_meeting_id: "newer",
          status: "completed",
          start_time: null,
          end_time: null,
          bot_container_id: null,
          data: {},
          created_at: "2026-08-14T11:00:00Z",
        },
        {
          id: 3,
          platform: "zoom",
          native_meeting_id: "",
          status: "completed",
          start_time: null,
          end_time: null,
          bot_container_id: null,
          data: { redacted: true },
          created_at: "2026-08-14T12:00:00Z",
        },
      ],
      true,
    );

    expect(page.hasMore).toBe(true);
    expect(page.meetings.map((meeting) => meeting.id)).toEqual(["2", "1"]);
  });
});
