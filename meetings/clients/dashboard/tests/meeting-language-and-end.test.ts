import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { languageSettingLabel } from "@/lib/languages";
import { botLanguage, getDetailedStatus, recordingGapNotice, type MeetingData, type RecordingData } from "@/types/vexa";

const page = readFileSync(new URL("../src/app/meetings/[id]/page.tsx", import.meta.url), "utf8");

const recording = (fields: Partial<RecordingData>) => ({
  id: 1, meeting_id: 7, user_id: 3, session_uid: "s", source: "bot", status: "completed",
  created_at: "2026-01-01T10:00:00Z", completed_at: null, media_files: [], ...fields,
}) as RecordingData;

describe("the language of a running bot", () => {
  it("is switched back to automatic detection with a null language, which meeting-api reads as auto", () => {
    expect(page).toContain('language: newLanguage === "auto" ? null : newLanguage');
  });

  it("is written only by the config route, and read back from the meeting after a change", () => {
    const handler = page.slice(page.indexOf("const handleLanguageChange"), page.indexOf("const handleDeleteMeeting"));
    expect(handler).not.toContain("updateMeetingData");
    expect(handler).toContain("refreshMeeting(meetingId)");
    expect(handler).not.toContain("fetchMeeting(");
  });

  it("is read from the setting meeting-api keeps on the meeting", () => {
    const data = (setting: MeetingData["transcription_language"]) => ({ transcription_language: setting }) as MeetingData;
    expect(botLanguage(data({ language: "de", allowed_languages: [], source: "meeting" }))).toBe("de");
    expect(botLanguage(data({ language: null, allowed_languages: [], source: "auto" }))).toBe("auto");
    expect(botLanguage(data({ language: null, allowed_languages: ["de", "en"], source: "user" }))).toBe("auto");
    expect(botLanguage({} as MeetingData)).toBeUndefined();
  });

  it("names the list a bot detects among, rather than calling it Auto", () => {
    const data = (setting: MeetingData["transcription_language"]) => ({ transcription_language: setting }) as MeetingData;
    expect(languageSettingLabel(data({ language: null, allowed_languages: ["ru", "en"], source: "history" }))).toBe("Auto-detect: Russian, English");
    expect(languageSettingLabel(data({ language: null, allowed_languages: [], source: "auto" }))).toBe("Auto-detect");
    expect(languageSettingLabel(data({ language: "de", allowed_languages: [], source: "meeting" }))).toBe("German");
    expect(languageSettingLabel({} as MeetingData)).toBeUndefined();
    expect(page).toContain("label={currentLanguage === botLanguage(currentMeeting.data) ? languageSettingLabel(currentMeeting.data) : undefined}");
    expect(page).not.toContain("data?.languages");
  });
});

describe("a meeting whose bot was put out", () => {
  it("says the bot left, without claiming somebody removed it", () => {
    const status = getDetailedStatus("completed", { completion_reason: "evicted" });
    expect(status.label).toBe("Left Meeting");
    expect(status.description).toBe("The bot was removed from the meeting, or lost its access to it");
  });
});

describe("a meeting whose bot was kept out", () => {
  const failed = (data: MeetingData) => getDetailedStatus("failed", data).description;

  it("names the platform when the platform refused, though the completion reason is the same", () => {
    const refused = "The platform refused the bot; nobody in the meeting was asked to let it in";
    expect(failed({ completion_reason: "awaiting_admission_rejected", join_evidence: { reason: "platform_join_refused" } })).toBe(refused);
    expect(failed({ completion_reason: "platform_join_refused" })).toBe(refused);
  });

  it("says no more than that it was not admitted when a person or nobody known refused", () => {
    expect(failed({ completion_reason: "awaiting_admission_rejected" })).toBe("Bot was not admitted to meeting");
    expect(failed({ completion_reason: "join_failure" })).toBe("Transcription failed");
  });
});

describe("a recording with parts missing", () => {
  it("says how many parts are missing and for how long", () => {
    const gaps = [{ start_ms: 1000, end_ms: 4000, reason: "upload_failed" }, { start_ms: 9000, end_ms: 11000, reason: "unknown" }];
    expect(recordingGapNotice([recording({ incomplete: true, gaps })])).toBe("2 parts of this meeting's recordings are missing, about 5 s in all.");
    expect(recordingGapNotice([recording({ incomplete: true, gaps: [gaps[0]] })])).toBe("1 part of this meeting's recordings is missing, about 3 s.");
    expect(recordingGapNotice([recording({ incomplete: true })])).toBe("Parts of this meeting's recordings are missing.");
  });

  it("says nothing of a whole recording", () => {
    expect(recordingGapNotice([recording({})])).toBeNull();
    expect(recordingGapNotice([])).toBeNull();
  });

  it("is told under the player", () => {
    expect(page).toContain("recordingGapNotice(recordings)");
  });
});
