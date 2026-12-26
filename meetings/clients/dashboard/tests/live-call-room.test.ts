import { describe, expect, it } from "vitest";
import { liveCallRoom } from "@/lib/meeting-list";
import type { Meeting } from "@/types/vexa";

function meeting(partial: Partial<Meeting> & { id: string }): Meeting {
  return {
    platform: "google_meet",
    platform_specific_id: `native-${partial.id}`,
    status: "completed",
    start_time: null,
    end_time: null,
    bot_container_id: null,
    data: {},
    created_at: "2026-08-01T00:00:00Z",
    ...partial,
  };
}

describe("liveCallRoom", () => {
  it("names the room of a running call", () => {
    expect(liveCallRoom(meeting({ id: "1", platform: "vexa_call", status: "active", platform_specific_id: "call-0123456789ab" })))
      .toBe("call-0123456789ab");
  });

  it("is null for a planned row with no native id", () => {
    expect(liveCallRoom(meeting({ id: "2", status: "scheduled", platform_specific_id: null as unknown as string }))).toBeNull();
  });

  it("is null for a call that has ended and for another platform", () => {
    expect(liveCallRoom(meeting({ id: "3", platform: "vexa_call", status: "completed", platform_specific_id: "call-0123456789ab" }))).toBeNull();
    expect(liveCallRoom(meeting({ id: "4", status: "active", platform_specific_id: "call-0123456789ab" }))).toBeNull();
  });
});
