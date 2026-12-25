import { afterEach, describe, expect, it, vi } from "vitest";
import {
  cleanName, CONFIRMATION, IN_PERSON, labelOf, readSwitch, renameVoice, setSwitch, voiceNumbers, voiceOf, voicesOf,
  withdrawVoices,
} from "@/lib/room/voices";

const line = (speaker_key: string | null) => ({ speaker_key });

describe("voices of a room recording", () => {
  it("reads only the states the contract names", () => {
    expect(voicesOf({})).toBeNull();
    expect(voicesOf({ voices: { state: "guessing" } })).toBeNull();
    expect(voicesOf({ voices: { state: "done", names: { "1": " Anna ", "2": "  ", "3": 7 } } })).toEqual({ state: "done", names: { "1": "Anna" } });
    expect(voicesOf({ voices: { state: "withdrawn" } })).toEqual({ state: "withdrawn", names: {} });
  });

  it("labels a line by its voice, a given name first", () => {
    const voices = { state: "done" as const, names: { "2": "Anna" } };
    expect(labelOf(line("voice:1"), voices)).toBe("Voice 1");
    expect(labelOf(line("voice:2"), voices)).toBe("Anna");
    expect(labelOf(line("voice:both"), voices)).toBe("Two at once");
    expect(labelOf(line("csrc:4"), voices)).toBeNull();
    expect(labelOf(line(null), voices)).toBeNull();
  });

  it("shows no label unless the voices are done", () => {
    for (const state of ["working", "failed", "withdrawn"] as const) expect(labelOf(line("voice:1"), { state, names: {} })).toBeNull();
    expect(labelOf(line("voice:1"), null)).toBeNull();
  });

  it("lists voices in the order they first speak, without the overlap", () => {
    expect(voiceNumbers([line("voice:2"), line("voice:both"), line("voice:1"), line("voice:2"), line(null)])).toEqual(["2", "1"]);
    expect(voiceOf(line("voice:10"))).toBe("10");
    expect(voiceOf(line("voice:x"))).toBeNull();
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

  const answer = (body: unknown, status = 200) =>
    vi.fn(async () => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));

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
    const bodies = fetch.mock.calls.map((call) => JSON.parse(String((call as unknown[])[1] && ((call as unknown[])[1] as RequestInit).body)));
    expect(bodies).toEqual([{ setting: "in_person", value: IN_PERSON }, { setting: "in_person", value: "" }]);
    expect(CONFIRMATION.join(" ")).toMatch(/Illinois, Texas or Colorado/);
  });

  it("renames one voice of one meeting, and withdraws them all", async () => {
    const fetch = answer({ voices: { state: "done", names: { "1": "Anna" } } });
    vi.stubGlobal("fetch", fetch);
    expect(await renameVoice("ab c", "17", "1", " Anna ")).toEqual({ state: "done", names: { "1": "Anna" } });
    await withdrawVoices("ab c", "17");
    const [[renameUrl, rename], [withdrawUrl, withdraw]] = fetch.mock.calls as unknown as [string, RequestInit][];
    expect(renameUrl).toMatch(/\/api\/vexa\/meetings\/voice_note\/ab%20c\/voices\/1\?meeting_id=17$/);
    expect(rename.method).toBe("PUT");
    expect(JSON.parse(String(rename.body))).toEqual({ name: "Anna" });
    expect(withdrawUrl).toMatch(/\/api\/vexa\/meetings\/voice_note\/ab%20c\/voices\?meeting_id=17$/);
    expect(withdraw.method).toBe("DELETE");
  });

  it("says why a rename was refused", async () => {
    vi.stubGlobal("fetch", answer({ detail: "voices are not done" }, 409));
    await expect(renameVoice("n", "1", "1", "Anna")).rejects.toMatchObject({ status: 409, message: "voices are not done" });
  });
});
