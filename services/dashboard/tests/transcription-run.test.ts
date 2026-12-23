import { describe, expect, it } from "vitest";
import { featureOn, transcriptionFailure, transcriptionRun } from "../src/lib/transcription-run";

const now = Date.parse("2026-01-01T10:00:00Z");
const run = { id: "a", state: "running", started_at: "2026-01-01T09:50:00Z" };

describe("transcriptionRun", () => {
  it("is absent for a meeting that never had one", () => {
    expect(transcriptionRun({}, now)).toBeNull();
    expect(transcriptionRun(undefined, now)).toBeNull();
  });

  it("shows a running run until its hold expires, then a failed one", () => {
    const at = (expires_at: string) => transcriptionRun({ transcription_run: { ...run, expires_at } }, now);
    expect(at("2026-01-01T10:02:00Z")?.state).toBe("running");
    expect(at("2026-01-01T09:59:00Z")).toMatchObject({ state: "failed", reason: "interrupted" });
  });

  it("words every failure", () => {
    const failed = { ...run, state: "failed" as const };
    expect(transcriptionFailure({ ...failed, reason: "no_recording" })).toContain("missing");
    expect(transcriptionFailure({ ...failed, reason: "not_kept" })).toContain("not replaced");
    expect(transcriptionFailure({ ...failed, reason: "something_new" })).toContain("could not process");
  });
});

describe("featureOn", () => {
  it("reads the list as the services do", () => {
    expect(featureOn("x", undefined)).toBe(false);
    expect(featureOn("x", "y, X")).toBe(true);
    expect(featureOn("x", "all")).toBe(true);
    expect(featureOn("x", "all,-x")).toBe(false);
  });
});
