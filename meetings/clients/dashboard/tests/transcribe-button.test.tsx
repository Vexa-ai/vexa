import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { TranscriptViewer } from "@/components/transcript/transcript-viewer";
import type { Meeting, TranscriptSegment } from "@/types/vexa";

vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => undefined }) }));

const meeting = (data: Record<string, unknown>) => ({
  id: "7", platform: "google_meet", platform_specific_id: "abc-defg-hij", status: "completed",
  data, created_at: "2026-01-01T10:00:00Z",
}) as unknown as Meeting;
const line = {
  id: "s1", segment_id: "s1", start_time: 0, end_time: 2, text: "Hello", speaker: "Alice",
  absolute_start_time: "2026-01-01T10:00:00Z", absolute_end_time: "2026-01-01T10:00:02Z",
} as unknown as TranscriptSegment;

const page = (segments: TranscriptSegment[], flags: { canTranscribe?: boolean; canRetranscribe?: boolean }, data = { transcribe_enabled: true }) =>
  renderToStaticMarkup(createElement(TranscriptViewer, {
    meeting: meeting(data), segments, isLoading: false, isLive: false, ...flags,
  }));

describe("the button that transcribes a finished meeting's recording", () => {
  it("is there when no line came and the deployment transcribes recordings", () => {
    expect(page([], { canTranscribe: true })).toContain("Transcribe the recording");
  });

  it("is the one button of a meeting recorded without live transcription", () => {
    const html = page([], { canTranscribe: true }, { transcribe_enabled: false } as never);
    expect(html.match(/Transcribe the recording/g)?.length).toBe(1);
    expect(html).not.toContain("Transcribe Recording");
  });

  it("is not there when the deployment does not transcribe recordings", () => {
    expect(page([], {}, { transcribe_enabled: false } as never)).not.toContain("Transcribe");
  });

  it("offers to transcribe again only where a second run is served", () => {
    expect(page([line], { canTranscribe: true, canRetranscribe: true })).toContain("Transcribe again");
    expect(page([line], { canTranscribe: true })).not.toContain("Transcribe");
  });
});

describe("the runtime config", () => {
  afterEach(() => vi.unstubAllEnvs());

  it("says whether recordings are transcribed, apart from a second run", async () => {
    vi.stubEnv("VEXA_API_URL", "http://gateway.test");
    const { GET } = await import("@/app/api/config/route");
    const config = async (features: string) => {
      vi.stubEnv("VEXA_FEATURES", features);
      return (await GET(new NextRequest("https://dashboard.example.com/api/config", { headers: { host: "dashboard.example.com" } }))).json();
    };
    expect(await config("recording_transcribe")).toMatchObject({ canTranscribe: true, canRetranscribe: false });
    expect(await config("recording_transcribe,recording_retranscribe")).toMatchObject({ canTranscribe: true, canRetranscribe: true });
    expect(await config("")).toMatchObject({ canTranscribe: false, canRetranscribe: false });
  });
});
