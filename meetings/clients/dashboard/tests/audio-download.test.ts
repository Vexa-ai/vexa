import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { audioDownloads } from "@/lib/audio-download";

describe("the meeting page's audio downloads", () => {
  it("offer every recorded part, in order", () => {
    const items = audioDownloads([{ src: "/api/vexa/a.wav" }, { src: "/api/vexa/b.wav" }], "Weekly sync");
    expect(items).toEqual([
      { label: "Download audio, part 1", href: "/api/vexa/a.wav", filename: "Weekly sync (part 1)" },
      { label: "Download audio, part 2", href: "/api/vexa/b.wav", filename: "Weekly sync (part 2)" },
    ]);
  });

  it("offer one item for a single part, with no extension forced on it", () => {
    expect(audioDownloads([{ src: "/api/vexa/a.wav" }], "Weekly sync")).toEqual([
      { label: "Download audio", href: "/api/vexa/a.wav", filename: "Weekly sync" },
    ]);
  });

  it("are what both export menus of the page list", () => {
    const page = readFileSync(new URL("../src/app/meetings/[id]/page.tsx", import.meta.url), "utf8");
    expect(page.match(/audioDownloads\(recordingFragments/g)?.length).toBe(2);
    expect(page).not.toContain("recordingFragments[0].src");
    expect(page).not.toMatch(/"recording"\}\.webm/);
  });
});
