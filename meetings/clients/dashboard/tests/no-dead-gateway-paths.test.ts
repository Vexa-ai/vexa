import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const src = join(__dirname, "..", "src");
const files = readdirSync(src, { recursive: true, encoding: "utf8" }).filter((f) => /\.tsx?$/.test(f));

describe("a bot's browser", () => {
  it("has no address in the app: the gateway serves nothing under /b/", () => {
    const naming = files.filter((f) => /["'`]\/b\/|connectOverCDP/.test(readFileSync(join(src, f), "utf8")));
    expect(files.length).toBeGreaterThan(100);
    expect(naming).toEqual([]);
  });

  it("is rewritten to no service, and /ws still is", async () => {
    process.env.VEXA_API_URL = "http://gateway.test";
    const { default: config } = await import("../next.config");
    const rewrites = (await config.rewrites!()) as { source: string; destination: string }[];
    expect(rewrites).toEqual([{ source: "/ws", destination: "http://gateway.test/ws" }]);
  });
});

describe("the Git workspace", () => {
  it("is asked for nowhere: no service answers under /user/workspace-git", () => {
    expect(files.filter((f) => readFileSync(join(src, f), "utf8").includes("workspace-git"))).toEqual([]);
  });
});
