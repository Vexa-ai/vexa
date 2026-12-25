import { describe, expect, it } from "vitest";

import { NEW_CALL, callToJoin } from "@/lib/call/doors";

describe("callToJoin", () => {
  it("keeps the started room when its link fails, and a second press asks the link for that room", async () => {
    let starts = 0;
    let links = 0;
    const doors = {
      start: async () => `call-00000000000${++starts}`,
      link: async (room: string) => {
        if (++links === 1) throw new Error("network");
        return `invite-of-${room}`;
      },
    };
    let opened = { room: NEW_CALL, invite: "" };
    const keep = (room: string, invite: string) => { opened = { room, invite }; };
    await expect(callToJoin(opened, keep, doors)).rejects.toThrow("network");
    expect(opened).toEqual({ room: "call-000000000001", invite: "" });
    expect(await callToJoin(opened, keep, doors)).toEqual({ room: "call-000000000001", invite: "invite-of-call-000000000001" });
    expect(starts).toBe(1);
  });

  it("leaves a call with its link as it is", async () => {
    const doors = { start: async () => { throw new Error("no start"); }, link: async () => { throw new Error("no link"); } };
    expect(await callToJoin({ room: "call-0123456789ab", invite: "i" }, () => {}, doors)).toEqual({ room: "call-0123456789ab", invite: "i" });
  });
});
