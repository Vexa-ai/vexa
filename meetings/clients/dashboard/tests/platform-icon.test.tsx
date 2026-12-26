import { existsSync, readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { PlatformIcon } from "@/components/meetings/platform-icon";

const root = join(__dirname, "..");

describe("the icon of a platform", () => {
  it.each([
    ["google_meet", "Google Meet"], ["teams", "Microsoft Teams"], ["zoom", "Zoom"], ["voice_note", "Voice note"], ["other", "other"],
  ])("of %s is drawn and named %s", (platform, name) => {
    const drawn = renderToStaticMarkup(createElement(PlatformIcon, { platform }));
    expect(drawn).toMatch(/^<svg/);
    expect(drawn).toContain(`aria-label="${name}"`);
    expect(drawn).toContain(`<title>${name}</title>`);
  });
});

it("every picture a page names under /icons is in the app", () => {
  const src = join(root, "src");
  const named = readdirSync(src, { recursive: true, encoding: "utf8" })
    .filter((f) => /\.tsx?$/.test(f))
    .flatMap((f) => readFileSync(join(src, f), "utf8").match(/\/icons\/[^"'`]+/g) ?? []);
  expect(named.length).toBeGreaterThan(0);
  expect(named.filter((path) => !existsSync(join(root, "public", path)))).toEqual([]);
});
