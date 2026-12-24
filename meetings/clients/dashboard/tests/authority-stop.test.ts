import { describe, expect, it } from "vitest";
import { getDetailedStatus, type MeetingData } from "../src/types/vexa";

const denied = { allow: false, enforced: true, stop_scope: "billable_service", reason: "insufficient_balance" };
const shown = (service_authority?: unknown) =>
  getDetailedStatus("completed", { completion_reason: "stopped", service_authority } as MeetingData);

describe("a stopped call", () => {
  it("says that the credit ran out, not that a person stopped it", () => {
    expect(shown(denied)).toMatchObject({
      label: "Stopped: out of credit",
      description: "The account ran out of credit during the call",
    });
    expect(shown({ ...denied, reason: "spend_cap_reached" }).label).toBe("Stopped: spend cap");
    expect(shown({ ...denied, reason: "payment_past_due" }).label).toBe("Stopped: payment due");
  });

  it("blames no person for a reason it does not know", () => {
    for (const reason of ["service_authority_unavailable", "toString", undefined]) {
      expect(shown({ ...denied, reason })).toMatchObject({
        label: "Stopped",
        description: "Stopped by the service, not by a person",
      });
    }
  });

  it("stays a person's stop when the service stopped nothing", () => {
    for (const decision of [
      undefined, null, { ...denied, allow: true }, { ...denied, enforced: false },
      { ...denied, stop_scope: "none" }, { ...denied, teardown_skipped: "meeting_not_live" },
    ]) {
      expect(shown(decision)).toMatchObject({ label: "Stopped", description: "Manually stopped by user" });
    }
  });
});
