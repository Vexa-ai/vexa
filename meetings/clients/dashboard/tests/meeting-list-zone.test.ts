import { describe, expect, it } from "vitest";

// A person three hours east of UTC. Set before any date is read.
process.env.TZ = "Etc/GMT-3";

import { prepareMeetingPage, type RawMeeting } from "../src/lib/meeting-list";

/** The server writes a meeting's start and creation time without a zone, meaning UTC; the list
 *  orders them as the server does, wherever the browser is. */
const raw = (id: number, fields: Partial<RawMeeting>): RawMeeting => ({
  id,
  platform: "google_meet",
  native_meeting_id: `abc-defg-${id}`,
  status: "completed",
  start_time: null,
  end_time: null,
  bot_container_id: null,
  data: {},
  created_at: "2026-08-14T00:00:00",
  ...fields,
});

describe("the list's order away from UTC", () => {
  it("runs in a zone three hours east of UTC", () => {
    expect(new Date(2026, 7, 14, 12).getTimezoneOffset()).toBe(-180);
  });

  it("reads a time without a zone as UTC beside one with a zone", () => {
    const page = prepareMeetingPage([
      raw(1, { data: { scheduled_at: "2026-08-14T08:00:00Z" } }), // a calendar meeting at 08:00 UTC
      raw(2, { start_time: "2026-08-14T10:00:00" }),               // an ad-hoc one that began at 10:00 UTC
      raw(3, { created_at: "2026-08-14T09:00:00.123456" }),         // one that never began, made at 09:00 UTC
    ], false);
    expect(page.meetings.map((m) => m.id)).toEqual(["2", "3", "1"]);
  });

  it("reads the other forms the server reads", () => {
    const page = prepareMeetingPage([
      raw(1, { data: { scheduled_at: "2026-08-14 08:30:00" } }),      // a space for T: 08:30 UTC
      raw(2, { data: { scheduled_at: "2026-08-14T12:00:00+03" } }),   // an offset in hours: 09:00 UTC
      raw(3, { data: { scheduled_at: "2026-08-14T11:15:00+0300" } }), // an offset without a colon: 08:15 UTC
      raw(4, { start_time: "2026-08-14T08:45:00", created_at: "2026-08-14T23:00:00" }),
    ], false);
    expect(page.meetings.map((m) => m.id)).toEqual(["2", "4", "1", "3"]);
  });

  it("reads a planned date without a time as that day in UTC", () => {
    const page = prepareMeetingPage([
      raw(1, { data: { scheduled_at: "2026-08-15" } }),
      raw(2, { start_time: "2026-08-14T23:30:00" }),
    ], false);
    expect(page.meetings.map((m) => m.id)).toEqual(["1", "2"]);
  });
});
