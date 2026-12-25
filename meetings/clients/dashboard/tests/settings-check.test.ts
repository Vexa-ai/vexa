import { readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { register } from "@/instrumentation";
import { refuseBadSettings, settingProblems } from "@/lib/settings-check";

const SECRET = "0123456789abcdef".repeat(4);
/** What Compose, Helm and Lite pass when their operator wrote nothing: a made secret, and empty lines. */
const INSTALLED = {
  VEXA_API_URL: "http://gateway:8000", VEXA_ADMIN_API_URL: "http://admin-api:8001", VEXA_ADMIN_API_KEY: "a-made-key",
  NEXTAUTH_SECRET: SECRET, JWT_SECRET: SECRET, NEXTAUTH_URL: "http://localhost:13000",
  SMTP_HOST: "", SMTP_PORT: "", SMTP_FROM: "", SMTP_USER: "", SMTP_PASS: "", SMTP_SECURE: "",
};

function set(changed: Record<string, string> = {}) {
  for (const [name, value] of Object.entries({ ...INSTALLED, ...changed })) vi.stubEnv(name, value);
}

beforeEach(() => set());
afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("the settings at the start", () => {
  it("of an installation with its own secret are taken", () => {
    expect(settingProblems()).toEqual([]);
    set({ JWT_SECRET: "" }); // sign-in by a provider alone
    expect(settingProblems()).toEqual([]);
    set({ SMTP_HOST: "relay.example.com", SMTP_FROM: "vexa@example.com", SMTP_PORT: "2525" });
    expect(settingProblems()).toEqual([]);
  });

  it("take an API address that ends in a slash, without the slash", () => {
    set({ VEXA_API_URL: "http://gateway:9999/", VEXA_ADMIN_API_URL: "http://admin-api:9999/api//" });
    const exit = vi.spyOn(process, "exit").mockImplementation((() => undefined) as never);
    refuseBadSettings();
    expect(exit).not.toHaveBeenCalled();
    expect(process.env.VEXA_API_URL).toBe("http://gateway:9999");
    expect(process.env.VEXA_ADMIN_API_URL).toBe("http://admin-api:9999/api");
  });

  it.each([
    ["VEXA_API_URL", ""],
    ["VEXA_API_URL", "gateway:9999"],
    ["VEXA_ADMIN_API_URL", ""],
    ["VEXA_ADMIN_API_KEY", ""],
    ["VEXA_ADMIN_API_KEY", "changeme"],
    ["VEXA_ADMIN_API_KEY", "your_admin_api_key_here"],
    ["NEXTAUTH_SECRET", ""],
    ["NEXTAUTH_SECRET", " ".repeat(40)],
    ["NEXTAUTH_SECRET", "dev-nextauth-secret"],
    ["NEXTAUTH_SECRET", "vexa-dev-nextauth-secret"],
    ["NEXTAUTH_SECRET", "vexa-dev-secret"],
    ["NEXTAUTH_SECRET", "x".repeat(31)],
    ["JWT_SECRET", "x".repeat(31)],
    ["SMTP_PORT", "smtp"],
    ["SMTP_PORT", "70000"],
  ])("%s that is %j is named, and its value is not", (name, value) => {
    set({ [name]: value });
    const [problem, ...more] = settingProblems();
    expect(more).toEqual([]);
    expect(problem).toMatch(new RegExp(`^${name} `));
    if (value.trim()) expect(problem).not.toContain(value);
  });

  it("name what a mail login lacks", () => {
    set({ SMTP_HOST: "relay.example.com", SMTP_USER: "vexa@example.com" });
    expect(settingProblems()).toEqual([expect.stringMatching(/^SMTP_PASS is not set/)]);
  });

  it("name the public address that was read for sign-in mail", () => {
    const relay = { SMTP_HOST: "relay.example.com", SMTP_FROM: "vexa@example.com" };
    set({ ...relay, NEXT_PUBLIC_APP_URL: "dashboard.example.com" });
    const [problem, ...more] = settingProblems();
    expect(more).toEqual([]);
    expect(problem).toMatch(/^NEXT_PUBLIC_APP_URL is not a web address/);
    // Compose fills it from NEXTAUTH_URL, the one its operator writes.
    expect(problem).toContain("(Compose: NEXTAUTH_URL, Lite: DASHBOARD_PUBLIC_URL, Helm: dashboard.publicUrl)");
    expect(problem).not.toContain("dashboard.example.com");

    set({ ...relay, NEXT_PUBLIC_APP_URL: "   " }); // written blank: NEXTAUTH_URL is the address
    expect(settingProblems()).toEqual([]);
  });

  it("stop the process when wrong, with all of them at once", async () => {
    vi.stubEnv("NEXT_RUNTIME", "nodejs");
    set({ NEXTAUTH_SECRET: "vexa-dev-secret", SMTP_PORT: "smtp" });
    const said = vi.spyOn(console, "error").mockImplementation(() => {});
    vi.spyOn(process, "exit").mockImplementation(((code: number) => {
      throw new Error(`exit ${code}`);
    }) as never);
    await expect(register()).rejects.toThrow("exit 1");
    expect(said.mock.calls[0][0]).toMatch(/NEXTAUTH_SECRET[^]*SMTP_PORT/);
    expect(said.mock.calls[0][0]).not.toContain("vexa-dev-secret");
  });

  it("have no usable secret in the example file", () => {
    const example = readFileSync(path.resolve(__dirname, "../.env.example"), "utf8");
    for (const name of ["VEXA_ADMIN_API_KEY", "NEXTAUTH_SECRET", "JWT_SECRET"]) {
      expect(example).toMatch(new RegExp(`^${name}=$`, "m"));
    }
  });
});
