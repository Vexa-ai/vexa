// A meeting's title is saved through the route that stores it, in the body that route accepts.
import { afterEach, describe, expect, it, vi } from "vitest";
import { vexaAPI } from "../src/lib/api";

const row = { id: 42, platform: "google_meet", native_meeting_id: "abc-defg-hij", status: "completed", data: { title: "Weekly" } };

describe("saving a meeting's title", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("posts the title to the row's annotate route", async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => row });
    vi.stubGlobal("fetch", fetchMock);

    await vexaAPI.updateMeetingData("google_meet", "abc-defg-hij", "42", { name: "Weekly" });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/vexa/meetings/42/annotate");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body)).toEqual({ title: "Weekly" });
  });

  it("refuses notes without a request, since no route stores them", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      vexaAPI.updateMeetingData("google_meet", "abc-defg-hij", "42", { notes: "x" }),
    ).rejects.toThrow(/notes cannot be saved/);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
