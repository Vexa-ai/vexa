import { describe, expect, it } from "vitest";
import { bugReportUrl } from "@/components/layout/sidebar";

const issue = (isHosted: boolean | undefined) => new URL(bugReportUrl(isHosted)).searchParams;

describe("the Report a Bug link", () => {
  it("says self-hosted on a dashboard that is not the hosted one", () => {
    const asked = issue(false);
    expect(asked.get("title")).toBe("[Self-hosted] ");
    expect(asked.get("body")).toContain("## Environment\nSelf-hosted\n");
    expect(asked.get("body")).not.toContain("Hosted service");
    expect(asked.get("labels")).toBe("bug");
  });

  it("says hosted on the hosted dashboard", () => {
    const asked = issue(true);
    expect(asked.get("title")).toBe("[Hosted] ");
    expect(asked.get("body")).toContain("Hosted service (dashboard.vexa.ai)");
    expect(asked.get("labels")).toBe("bug,hosted");
  });

  it("names no environment before the dashboard knows which it is", () => {
    const asked = issue(undefined);
    expect(asked.get("title")).toBe("");
    expect(asked.get("body")).toContain("## Environment\n\n");
    expect(asked.get("body")).not.toMatch(/hosted/i);
    expect(asked.get("labels")).toBe("bug");
  });
});
