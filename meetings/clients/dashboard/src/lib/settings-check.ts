/**
 * The settings this process cannot work with, found before it takes a request (`instrumentation.ts`).
 * A line names the setting and what to write there, and never quotes a value.
 */
import { MIN_SECRET_BYTES } from "@/lib/sign-in-link/mint.mjs";
import { smtpSettings } from "@/lib/smtp-settings";

/** The example key of the README and the settings page. admin-api refuses the other published ones itself. */
const EXAMPLE_ADMIN_KEYS = ["your_admin_api_key", "your_admin_api_key_here", "changeme"];

const isWebAddress = (value: string) => URL.canParse(value) && ["http:", "https:"].includes(new URL(value).protocol);
const isShort = (secret: string) => Buffer.byteLength(secret, "utf8") < MIN_SECRET_BYTES;

export function settingProblems(env: Record<string, string | undefined> = process.env): string[] {
  const problems: string[] = [];
  // Deployments pass a setting nobody wrote as an empty one.
  const value = (name: string) => (env[name] ?? "").trim();

  for (const name of ["VEXA_API_URL", "VEXA_ADMIN_API_URL"]) {
    if (!value(name)) problems.push(`${name} is not set`);
    else if (!isWebAddress(value(name))) problems.push(`${name} must be an address like http://gateway:8000`);
  }
  const adminKey = value("VEXA_ADMIN_API_KEY");
  if (!adminKey) problems.push("VEXA_ADMIN_API_KEY is not set: it is the ADMIN_API_TOKEN of admin-api");
  else if (EXAMPLE_ADMIN_KEYS.includes(adminKey)) {
    problems.push("VEXA_ADMIN_API_KEY is the example of the documentation: set the ADMIN_API_TOKEN of admin-api");
  }

  // Every value the repository ever published for these two is shorter than this.
  const secret = `at least ${MIN_SECRET_BYTES} bytes; make one with: openssl rand -hex 32`;
  if (!value("NEXTAUTH_SECRET")) problems.push(`NEXTAUTH_SECRET is not set: ${secret}`);
  else if (isShort(value("NEXTAUTH_SECRET"))) problems.push(`NEXTAUTH_SECRET is too short: ${secret}`);
  if (value("JWT_SECRET") && isShort(value("JWT_SECRET"))) problems.push(`JWT_SECRET is too short: ${secret}`);

  const port = value("SMTP_PORT");
  if (port && !(/^\d{1,5}$/.test(port) && Number(port) >= 1 && Number(port) <= 65535)) {
    problems.push("SMTP_PORT must be a whole number from 1 to 65535");
  }
  const mail = smtpSettings();
  if (mail.state === "faulty") problems.push(mail.reason);
  return problems;
}

/** Paths are joined to the API addresses as `${address}/path`: a slash at their end is dropped. */
export function trimAddressSlashes(env: Record<string, string | undefined> = process.env): void {
  for (const name of ["VEXA_API_URL", "VEXA_ADMIN_API_URL"]) {
    const address = env[name];
    if (address && /\/\s*$/.test(address)) env[name] = address.trim().replace(/\/+$/, "");
  }
}

/** Stop the process when a setting is wrong. All of them are named at once. */
export function refuseBadSettings(): void {
  trimAddressSlashes();
  const problems = settingProblems();
  if (!problems.length) return;
  console.error(["The dashboard does not start:", ...problems.map((problem) => `  - ${problem}`)].join("\n"));
  process.exit(1);
}
