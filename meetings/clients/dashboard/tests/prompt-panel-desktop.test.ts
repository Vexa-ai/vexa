import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// The panel opens only from the export menu's Configure Prompt item, which both the desktop and the phone
// layouts show; the page cannot be rendered with that item pressed, so its markup is read.
const source = readFileSync(new URL("../src/app/meetings/[id]/page.tsx", import.meta.url), "utf8");

describe("the meeting page's AI prompt panel", () => {
  it("is not hidden on a wide screen", () => {
    const opened = source.indexOf("{isChatgptPromptExpanded && (");
    expect(opened).toBeGreaterThan(-1);
    const panel = source.slice(opened, source.indexOf("\n", source.indexOf("<div", opened)));
    expect(panel).toContain("className=");
    expect(panel).not.toContain("lg:hidden");
  });
});
