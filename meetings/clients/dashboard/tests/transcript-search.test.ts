import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { TranscriptSegment } from "@/components/transcript/transcript-segment";
import type { SpeakerColor, TranscriptSegment as Segment } from "@/types/vexa";

const color = { bg: "", text: "", border: "", avatar: "" } as unknown as SpeakerColor;
const line = (text: string) => ({
  id: "s1", segment_id: "s1", start_time: 0, end_time: 2, text, speaker: "Alice",
}) as unknown as Segment;

const drawn = (text: string, searchQuery: string) =>
  renderToStaticMarkup(createElement(TranscriptSegment, { segment: line(text), speakerColor: color, searchQuery }));

describe("searching a meeting's text", () => {
  it.each(["?", "(", "[a", "c++", "a.b"])("for %s marks it as written, and does not throw", (query) => {
    expect(drawn(`is it ${query} or not`, query)).toContain(`<mark class="bg-yellow-200 dark:bg-yellow-800 rounded px-0.5">${query}</mark>`);
  });

  it("does not take a dot for any letter", () => {
    expect(drawn("abc", "a.c")).not.toContain("<mark");
  });
});
