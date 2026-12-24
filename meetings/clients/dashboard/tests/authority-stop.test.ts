import { describe, expect, it } from "vitest";
import { mapRawMeeting, type RawMeeting } from "../src/lib/meeting-list";
import { getDetailedStatus, type MeetingData } from "../src/types/vexa";

const shown = (stopped_by_authority?: string, shared?: boolean) =>
  getDetailedStatus("completed", { completion_reason: "stopped", stopped_by_authority } as MeetingData, shared);

describe("a stopped call", () => {
  it("says to the owner why the service stopped it, and what to do next", () => {
    expect(shown("insufficient_balance")).toMatchObject({
      label: "Stopped: out of credit",
      description: "The account ran out of credit during the call. Add credit, then send the bot again.",
    });
    expect(shown("spend_cap_reached").label).toBe("Stopped: spend cap");
    expect(shown("payment_past_due").label).toBe("Stopped: payment due");
  });

  it("blames no person for a reason it does not know", () => {
    for (const code of ["service_authority_unavailable", "toString"]) {
      expect(shown(code)).toMatchObject({ label: "Stopped", description: "Stopped by the service, not by a person" });
    }
  });

  it("stays a person's stop when no reason was stored", () => {
    expect(shown()).toMatchObject({ label: "Stopped", description: "Manually stopped by user" });
  });

  it("reads the same to everybody it is shared with, whoever stopped it", () => {
    const neutral = { label: "Stopped", description: "Stopped before the meeting ended" };
    expect(shown(undefined, true)).toMatchObject(neutral);
    expect(shown("insufficient_balance", true)).toMatchObject(neutral);
    expect(mapRawMeeting({ id: 1, shared: true } as RawMeeting).shared).toBe(true);
    expect(mapRawMeeting({ id: 1 } as RawMeeting).shared).toBe(false);
  });
});
