import { describe, expect, it, vi } from "vitest";
import { plannedMeetingsOrNone } from "../src/lib/calendar-view";

/** The calendar page asks for the calendars and the planned meetings together; when the planned
 *  meetings cannot be read, the calendars still show, and the page says what is missing. */
describe("the planned meetings of the calendar page", () => {
  it("are none, and said so, when the list cannot be read", async () => {
    const said = vi.fn();
    const failed = Promise.reject(new Error("Your meetings could not be loaded"));
    const [calendars, planned] = await Promise.all([
      Promise.resolve(["work"]),
      plannedMeetingsOrNone(failed, said),
    ]);
    expect(calendars).toEqual(["work"]);
    expect(planned).toEqual({ meetings: [] });
    expect(said).toHaveBeenCalledWith(expect.objectContaining({ message: "Your meetings could not be loaded" }));
  });

  it("are the list when it is read", async () => {
    const said = vi.fn();
    const meetings = [{ id: "7" }] as never;
    expect(await plannedMeetingsOrNone(Promise.resolve({ meetings, has_more: false }), said)).toMatchObject({ meetings });
    expect(said).not.toHaveBeenCalled();
  });
});
