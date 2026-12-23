import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { TranscriptViewer } from "@/components/transcript/transcript-viewer";
import type { Meeting, TranscriptSegment } from "@/types/vexa";

const meeting = {
  id: "7", platform: "google_meet", platform_specific_id: "abc-defg-hij", status: "completed",
  data: { transcribe_enabled: true }, created_at: "2026-01-01T10:00:00Z",
} as unknown as Meeting;
const line = {
  id: "s1", segment_id: "s1", start_time: 0, end_time: 2, text: "Hello", speaker: "Alice",
  absolute_start_time: "2026-01-01T10:00:00Z", absolute_end_time: "2026-01-01T10:00:02Z",
} as unknown as TranscriptSegment;

const page = (segments: TranscriptSegment[], canRetranscribe: boolean) =>
  renderToStaticMarkup(createElement(TranscriptViewer, {
    meeting, segments, isLoading: false, isLive: false, canRetranscribe,
  }));

describe("the button that transcribes a finished meeting's recording", () => {
  it("is there when no line came", () => {
    expect(page([], true)).toContain("Transcribe the recording");
  });

  it("offers to transcribe again when there is a text", () => {
    expect(page([line], true)).toContain("Transcribe again");
  });

  it("is not there without a recording to transcribe", () => {
    expect(page([], false)).not.toContain("Transcribe");
  });
});
