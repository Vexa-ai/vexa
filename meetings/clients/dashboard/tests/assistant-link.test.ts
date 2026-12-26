import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { DEFAULT_ASSISTANT_PROMPT, assistantLink } from "@/lib/assistant-link";

describe("assistantLink", () => {
  it.each(["chatgpt", "perplexity"] as const)("asks %s to read what the person pastes", (provider) => {
    const asked = new URL(assistantLink(provider, DEFAULT_ASSISTANT_PROMPT)).searchParams.get("q");
    expect(asked).toBe("Read from the meeting transcript I paste next so I can ask questions about it.");
  });

  it("keeps a prompt of the person's own, signs and all", () => {
    const asked = new URL(assistantLink("chatgpt", "A & B? {url} / {url}")).searchParams.get("q");
    expect(asked).toBe("A & B? the meeting transcript I paste next / the meeting transcript I paste next");
  });
});

describe("the pages that open an assistant", () => {
  it.each(["app/meetings/[id]/page.tsx", "components/transcript/transcript-viewer.tsx"])(
    "%s shares nothing and names no address that is not served",
    (file) => {
      const source = readFileSync(new URL(`../src/${file}`, import.meta.url), "utf8");
      expect(source).toContain("assistantLink(provider, chatgptPrompt)");
      expect(source).not.toMatch(/public\/transcripts|createTranscriptShare|\/share\?/);
    },
  );
});
