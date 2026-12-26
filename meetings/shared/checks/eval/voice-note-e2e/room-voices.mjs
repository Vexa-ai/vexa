// The room page once through, with voices after the end: a phone's browser whose fake microphone plays a WAV switches
// recording a room on with its confirmation, records, sees the text come live, stops, sees the lines told apart as
// «Voice 1», «Voice 2», renames one, and then withdraws the voices as when someone says no. Screenshots of each step.
//
//   TOKEN_FILE=token.txt WAV=room.wav TARGET=dashboard:3000 LISTEN=13000 WIDTH=375 SCHEME=light SHOTS=dir node room-voices.mjs
//
// The dashboard must take http://localhost:<LISTEN> as its own address: the browser reaches it through a relay of this
// script, so the page has a secure context for its microphone. The key is read from the file and never printed.
// Prints one JSON report; exits non-zero when a check fails.
import { chromium } from "playwright";
import fs from "node:fs";
import net from "node:net";

const env = process.env;
const token = fs.readFileSync(env.TOKEN_FILE || "token.txt", "utf8").trim();
const listen = Number(env.LISTEN || 13000);
const [targetHost, targetPort] = (env.TARGET || "127.0.0.1:3000").split(":");
const wav = fs.realpathSync(env.WAV || "room.wav");
const width = Number(env.WIDTH || 375);
const scheme = env.SCHEME === "dark" ? "dark" : "light";
const shots = env.SHOTS || "";

const relay = net.createServer((near) => {
  const far = net.connect(Number(targetPort), targetHost);
  near.pipe(far); far.pipe(near);
  near.on("error", () => {}); far.on("error", () => {});
  near.on("close", () => far.destroy()); far.on("close", () => near.destroy());
});
await new Promise((done) => relay.listen(listen, "127.0.0.1", done));

const wavSec = (fs.statSync(wav).size - 44) / 2 / 16000;
const browser = await chromium.launch({
  executablePath: env.CHROME || undefined,
  args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", `--use-file-for-fake-audio-capture=${wav}%noloop`],
});
const context = await browser.newContext({
  viewport: { width, height: width === 375 ? 812 : 932 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true,
  colorScheme: scheme, permissions: ["microphone"],
  userAgent: "Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36",
});
await context.addCookies([{ name: "vexa-token", value: token, domain: "localhost", path: "/", httpOnly: true }]);
const page = await context.newPage();
const report = { width, scheme, wav_sec: wavSec, checks: {}, errors: [] };
const check = (name, ok, seen) => { report.checks[name] = ok ? "ok" : `FAILED: ${JSON.stringify(seen)?.slice(0, 400)}`; };
const shot = async (name, full = false) => {
  if (!shots) return;
  fs.mkdirSync(shots, { recursive: true });
  await page.screenshot({ path: `${shots}/${width}-${scheme}-${name}.png`, fullPage: full });
};
/** The written lines only: each starts with the time it was said. */
const text = async () => (await page.getByLabel("Text", { exact: true }).locator("p:has(time)").allInnerTexts().catch(() => [])).join(" ").replace(/\s+/g, " ");
const until = async (what, sec, test) => {
  for (const end = Date.now() + sec * 1000; Date.now() < end; await page.waitForTimeout(500)) if (await test().catch(() => false)) return true;
  report.errors.push(`${what}: not within ${sec} s`);
  return false;
};

try {
  await page.goto(`http://localhost:${listen}/room`);
  await page.getByText("Switch on recording a room").waitFor({ timeout: 60_000 });
  check("Beta is said at the top", await page.getByRole("heading", { name: /Record a room\s*Beta/ }).isVisible(), null);
  check("off until switched on: no Start", !(await page.getByRole("button", { name: "Start recording" }).isVisible()), null);
  check("the confirmation names Illinois, Texas and Colorado", await page.getByText(/Illinois, Texas or Colorado/).isVisible(), null);
  check("Switch on waits for the confirmation", await page.getByRole("button", { name: "Switch on" }).isDisabled(), null);
  await shot("1-switch", true);
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Switch on" }).click();

  await page.getByText("Tell everyone first").waitFor();
  check("says that words may be missing", await page.getByText(/Words may be missing, most of all when two people talk at once/).isVisible(), null);
  await shot("2-ready", true);

  await page.getByRole("button", { name: "Start recording" }).click();
  await page.getByText("Recording this room").waitFor({ timeout: 60_000 });
  const started = Date.now();
  const live = await until("live text", wavSec + 20, async () => (await text()).length > 80);
  report.first_text_sec = (Date.now() - started) / 1000;
  check("text comes while recording", live, await text());
  await shot("3-recording");
  await page.waitForTimeout(Math.max(0, wavSec * 1000 + 2_000 - (Date.now() - started)));
  report.live_text_chars = (await text()).length;

  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await page.getByText("Recording ended", { exact: true }).waitFor({ timeout: 90_000 });
  const told = await until("voices told apart", 60, () => page.getByRole("button", { name: "Voice 1" }).isVisible());
  check("after the end the lines are told apart as Voice 1, Voice 2", told && await page.getByText("Voice 2:").first().isVisible(), await text());
  await shot("4-voices", true);

  await page.getByRole("button", { name: "Voice 1" }).click();
  await page.getByLabel("Name for voice 1").fill("Anna");
  await shot("5-naming");
  await page.getByRole("button", { name: "Save" }).click();
  const renamed = await until("the new name on the lines", 10, () => page.getByText("Anna:").first().isVisible());
  check("a rename shows on the lines", renamed && !(await page.getByText("Voice 1:").first().isVisible().catch(() => false)), await text());
  await shot("6-renamed", true);

  await page.getByRole("button", { name: "Someone does not want voices told apart" }).click();
  const gone = await until("labels removed", 15, async () => (await page.getByText("Voices are no longer told apart").isVisible()));
  report.words_after_no = (await text()).length;
  check("one no removes the labels", gone && !(await page.getByText("Anna:").first().isVisible().catch(() => false)), await text());
  await shot("7-no-voices", true);
  report.text = await text();

  // The way back for one person: switched off, the page asks for the confirmation again before it records.
  await page.getByRole("button", { name: "New recording" }).click();
  await page.getByRole("button", { name: "Switch recording a room off" }).click();
  await page.getByText("Switched off.").waitFor();
  await page.reload();
  const off = await until("the switch screen again", 20, () => page.getByText("Switch on recording a room").isVisible());
  check("switched off, it asks again before recording", off && !(await page.getByRole("button", { name: "Start recording" }).isVisible()), null);
} catch (error) {
  report.errors.push(String(error).split("\n").slice(0, 3).join(" "));
  await shot("error", true).catch(() => {});
} finally {
  await browser.close();
  relay.close();
}
console.log(JSON.stringify(report, null, 2));
process.exit(!report.errors.length && Object.values(report.checks).every((c) => c === "ok") ? 0 : 1);
