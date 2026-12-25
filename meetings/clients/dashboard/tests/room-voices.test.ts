import { afterEach, describe, expect, it, vi } from "vitest";
import {
  cleanName, CONFIRMATION, IN_PERSON, labelOf, readSwitch, renameVoice, setSwitch, tellVoicesApart, withdrawVoices,
} from "@/lib/room/voices";

const done = (names: Record<string, string> = {}) => ({ state: "done" as const, count: 2, names });
const part = { id: "17", nativeId: "ab c" };
const answer = (body: unknown, status = 200) =>
  vi.fn(async () => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
const refusal = (reason: string, status = 409) => answer({ detail: { reason, message: reason } }, status);
const noWait = async () => {};

describe("voices of a room recording", () => {
  it("shows a voice label, a two-at-once label and a name given here", () => {
    expect(labelOf({ speaker: "Voice 1" }, done())).toBe("Voice 1");
    expect(labelOf({ speaker: "Voice 1 and Voice 2" }, done())).toBe("Voice 1 and Voice 2");
    expect(labelOf({ speaker: "Anna" }, done({ "2": "Anna" }))).toBe("Anna");
  });

  it("shows nothing for another speaker, or before the voices are done", () => {
    expect(labelOf({ speaker: "Someone" }, done())).toBeNull();
    expect(labelOf({ speaker: null }, done())).toBeNull();
    expect(labelOf({ speaker: "Voice 1" }, { state: "working" })).toBeNull();
    expect(labelOf({ speaker: "Voice 1" }, { state: "none", why: "" })).toBeNull();
    expect(labelOf({ speaker: "Voice 1" }, null)).toBeNull();
  });

  it("trims a name, keeps it short, and takes blank as no name", () => {
    expect(cleanName("  Anna  ")).toBe("Anna");
    expect(cleanName("   ")).toBeNull();
    expect(cleanName(null)).toBeNull();
    expect(cleanName("x".repeat(100))).toHaveLength(64);
  });
});

describe("what the page sends", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("counts the switch on only for the text it shows now", async () => {
    vi.stubGlobal("fetch", answer({ settings: { in_person: IN_PERSON } }));
    expect(await readSwitch()).toBe(true);
    vi.stubGlobal("fetch", answer({ settings: { in_person: "in-person.v0" } }));
    expect(await readSwitch()).toBe(false);
    vi.stubGlobal("fetch", answer({ settings: {} }));
    expect(await readSwitch()).toBe(false);
  });

  it("switches on with the named text and off with nothing", async () => {
    const fetch = answer({ settings: { in_person: IN_PERSON } });
    vi.stubGlobal("fetch", fetch);
    await setSwitch(true);
    await setSwitch(false);
    const bodies = (fetch.mock.calls as unknown as [string, RequestInit][]).map(([, init]) => JSON.parse(String(init.body)));
    expect(bodies).toEqual([{ setting: "in_person", value: IN_PERSON }, { setting: "in_person", value: "" }]);
    expect(CONFIRMATION.join(" ")).toMatch(/Illinois, Texas or Colorado/);
  });

  it("asks once after the end and takes the count of voices", async () => {
    const fetch = answer({ meeting_id: 17, voices: 2, lines_labelled: 9, two_at_once: 1, beta: true });
    vi.stubGlobal("fetch", fetch);
    expect(await tellVoicesApart(part, noWait)).toEqual({ state: "done", count: 2, names: {} });
    const [[url, init]] = fetch.mock.calls as unknown as [string, RequestInit][];
    expect(url).toMatch(/\/api\/vexa\/meetings\/voice_note\/ab%20c\/voices\?meeting_id=17$/);
    expect(init.method).toBe("POST");
  });

  it("asks again while the part is still being finished or told apart", async () => {
    const fetch = vi.fn()
      .mockImplementationOnce(refusal("not_completed"))
      .mockImplementationOnce(refusal("already_running"))
      .mockImplementationOnce(answer({ voices: 3 }));
    vi.stubGlobal("fetch", fetch);
    expect(await tellVoicesApart(part, noWait)).toEqual({ state: "done", count: 3, names: {} });
    expect(fetch).toHaveBeenCalledTimes(3);
  });

  it("says Vexa is still at it when the part stays busy through every try", async () => {
    const fetch = vi.fn().mockImplementation(refusal("already_running"));
    vi.stubGlobal("fetch", fetch);
    expect(await tellVoicesApart(part, noWait)).toEqual({
      state: "none", why: "Vexa is still telling the voices apart: open this recording again in a minute." });
    expect(fetch).toHaveBeenCalledTimes(10);
  });

  it("says plainly why there are no voices, and says nothing where it is switched off", async () => {
    const cases: [ReturnType<typeof answer>, string][] = [
      [answer({ detail: "off" }, 403), ""],
      [refusal("switch_off"), ""],
      [refusal("no_segments"), ""],
      [refusal("not_one_microphone"), ""],
      [refusal("voices_off"), ""],
      [refusal("off_when_recorded"), "Voices are not told apart: this part was recorded while recording a room was off."],
      [refusal("withdrawn"), "Someone said no: voices are not told apart in this recording."],
      [refusal("not_kept"), "Voices could not be told apart: the sound of this part is not kept."],
      [refusal("voices_failed", 502), "The voices could not be told apart this time."],
    ];
    for (const [fetch, why] of cases) {
      vi.stubGlobal("fetch", fetch);
      expect(await tellVoicesApart(part, noWait)).toEqual({ state: "none", why });
    }
  });

  it("renames one voice of one meeting, and withdraws them all", async () => {
    const fetch = answer({ voices: { state: "done", names: { "1": "Anna" } } });
    vi.stubGlobal("fetch", fetch);
    await renameVoice(part, "1", " Anna ");
    await renameVoice(part, "1", "  ");
    await withdrawVoices(part);
    const calls = fetch.mock.calls as unknown as [string, RequestInit][];
    expect(calls[0][0]).toMatch(/\/api\/vexa\/meetings\/voice_note\/ab%20c\/voices\/1\?meeting_id=17$/);
    expect(calls[0][1].method).toBe("PUT");
    expect(JSON.parse(String(calls[0][1].body))).toEqual({ name: "Anna" });
    expect(JSON.parse(String(calls[1][1].body))).toEqual({ name: null });
    expect(calls[2][0]).toMatch(/\/api\/vexa\/meetings\/voice_note\/ab%20c\/voices\?meeting_id=17$/);
    expect(calls[2][1].method).toBe("DELETE");
  });

  it("says why a rename was refused", async () => {
    vi.stubGlobal("fetch", refusal("not_done"));
    await expect(renameVoice(part, "1", "Anna")).rejects.toMatchObject({ status: 409, reason: "not_done" });
  });
});
