// A room recorded with a phone, through a real browser and a running stack: Chromium with a phone's
// screen and a fake microphone that plays a speech WAV signs in to the dashboard, opens "Record a room"
// from the menu, starts, loses the network in the middle, pauses, resumes, stops, and finds the text
// among the meetings. Then it starts once more, someone says no, and it deletes that recording.
//
//   SIGNIN_LINK_FILE=link.txt WAV=speech.wav WORDS=speech.txt TARGET=127.0.0.1:13000 node room.mjs
//
// The dashboard must take http://localhost:<the sign-in link's port> as its own address (NEXTAUTH_URL): the browser reaches
// it through a relay of this script, which cuts the network. The link is a credential: it is read from
// the file and never printed. Prints one JSON report; exits non-zero when a check fails.
import { chromium, devices } from "playwright";
import fs from "node:fs";
import net from "node:net";

const env = process.env;
const link = fs.readFileSync(env.SIGNIN_LINK_FILE || "link.txt", "utf8").match(/https?:\/\/\S+/)?.[0];
if (!link) { console.error("no sign-in link"); process.exit(2); }
const listen = Number(new URL(link).port);
const [targetHost, targetPort] = (env.TARGET || "127.0.0.1:13000").split(":");
const wav = fs.realpathSync(env.WAV || "speech.wav");
const sentences = fs.readFileSync(env.WORDS || "speech.txt", "utf8").split(/(?<=\.)\s+/).map((s) => s.trim()).filter(Boolean);
const outageSec = Number(env.OUTAGE_SEC || 25);
const shots = env.SHOTS || "";

let network = true;
const open = new Set();
const relay = net.createServer((near) => {
  if (!network) return near.destroy();
  const far = net.connect(Number(targetPort), targetHost);
  for (const [a, b] of [[near, far], [far, near]]) {
    open.add(a);
    a.pipe(b);
    a.on("error", () => {});
    a.on("close", () => { open.delete(a); b.destroy(); });
  }
});
await new Promise((done) => relay.listen(listen, "127.0.0.1", done));
const cut = () => { network = false; for (const socket of open) socket.destroy(); };

const wavSec = (fs.statSync(wav).size - 44) / 2 / 16000;
const browser = await chromium.launch({
  args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", `--use-file-for-fake-audio-capture=${wav}%noloop`, "--autoplay-policy=user-gesture-required"],
});
const context = await browser.newContext({ ...devices["Pixel 7"], permissions: ["microphone"] });
const page = await context.newPage();
const report = { wav_sec: wavSec, checks: {}, errors: [] };
const check = (name, ok, seen) => { report.checks[name] = ok ? "ok" : `FAILED: ${JSON.stringify(seen)}`; };
const shot = async (name) => { if (shots) { fs.mkdirSync(shots, { recursive: true }); await page.screenshot({ path: `${shots}/${name}.png` }); } };
const text = async () => (await page.getByLabel("Text", { exact: true }).innerText().catch(() => "")).replace(/\s+/g, " ");
const words = (s) => s.toLowerCase().replace(/[^a-z ]/g, " ").split(/\s+/).filter((w) => w.length > 3);
/** The share of a sentence's longer words that are in the text. */
const heard = (sentence, all) => { const w = words(sentence); return w.filter((x) => all.has(x)).length / w.length; };
const until = async (what, sec, test) => {
  for (const end = Date.now() + sec * 1000; Date.now() < end; await page.waitForTimeout(500)) if (await test()) return true;
  report.errors.push(`${what}: not within ${sec} s`);
  return false;
};
const keys = [];
page.on("websocket", (ws) => { if (ws.url().includes("/voice-notes/") && /key|token/i.test(ws.url())) keys.push("in an address"); });

try {
  await page.goto(link);
  await page.waitForURL((url) => !url.pathname.startsWith("/auth"), { timeout: 60_000 });
  await page.getByRole("button", { name: "Toggle menu" }).click();
  await page.getByRole("link", { name: "Record a room" }).click();
  // Off until the person switches it on and confirms.
  await page.getByText(/Switch on recording a room|Tell everyone first/).first().waitFor({ timeout: 60_000 });
  if (await page.getByText("Switch on recording a room").isVisible()) {
    await page.getByRole("checkbox").check();
    await page.getByRole("button", { name: "Switch on" }).click();
  }
  await page.getByText("Tell everyone first").waitFor();
  await shot("1-ready");

  // The whole speech, with the network gone in the middle of it.
  await page.getByRole("button", { name: "Start recording" }).click();
  await page.getByText("Recording this room").waitFor({ timeout: 60_000 });
  const started = Date.now();
  report.started_at = new Date(started).toISOString();
  const live = await until("live text", wavSec, async () => (await text()).length > 60);
  check("text comes while recording", live, await text());
  report.first_text_sec = (Date.now() - started) / 1000;
  await shot("2-recording");

  // Back to the page that signed in: it has no menu, and still says that the device records.
  const back = async () => { for (let i = 0; i < 4; i++) { if (new URL(page.url()).pathname.startsWith("/auth")) return true; await page.goBack(); await page.waitForTimeout(1_000); } return false; };
  const bar = page.getByText("This device is recording the room");
  check("a sign-in page says that it records", await back() && await bar.waitFor({ timeout: 5_000 }).then(() => true, () => false), page.url());
  await shot("2-sign-in-page");
  await page.getByRole("status").getByRole("link", { name: "Open" }).click();
  await page.getByText("Recording this room").waitFor();
  cut();
  await page.waitForTimeout(8_000);
  check("says that it is not connected", await page.getByText("Not connected to Vexa").isVisible(), await page.locator("main").innerText());
  await shot("3-offline");
  await page.waitForTimeout(outageSec * 1000 - 8_000);
  network = true;
  report.network_back_at = new Date().toISOString();
  await until("the connection back", 40, async () => !(await page.getByText("Not connected to Vexa").isVisible()));
  report.connected_at = new Date().toISOString();
  await page.waitForTimeout(Math.max(0, wavSec * 1000 + 3_000 - (Date.now() - started)));

  // Another page says that the device records; Pause closes the microphone, Resume opens it.
  await page.getByRole("button", { name: "Toggle menu" }).click();
  await page.getByRole("link", { name: "Meetings", exact: true }).click();
  check("another page says that it records", await page.getByText("This device is recording the room").waitFor({ timeout: 5_000 }).then(() => true, () => false), null);
  await shot("4-other-page");
  await page.getByRole("status").getByRole("link", { name: "Open" }).click();
  await page.getByRole("button", { name: "Pause" }).click();
  check("says that it is paused", await page.getByText("Paused", { exact: true }).isVisible(), null);
  await page.waitForTimeout(5_000);
  await page.getByRole("button", { name: "Resume" }).click();
  await page.getByText("Recording this room").waitFor();
  await page.waitForTimeout(8_000);

  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await page.getByText("Recording ended").waitFor({ timeout: 90_000 });
  await until("the whole text", 60, async () => { const all = new Set(words(await text())); return sentences.every((s) => heard(s, all) >= 0.6); });
  const page_text = await text();
  const all = new Set(words(page_text));
  report.sentences = sentences.map((s) => ({ share: Math.round(heard(s, all) * 100) / 100, sentence: s }));
  check("every sentence is in the text, the ones said without a network too", report.sentences.every((s) => s.share >= 0.6), page_text);
  const missed = await page.getByText("Not written down").count();
  check("nothing was missed", missed === 0, await page.locator("main").innerText());
  await shot("5-ended");

  // The text is among the meetings, under a name that says what it is.
  await page.getByRole("button", { name: "Toggle menu" }).click();
  await page.getByRole("link", { name: "Meetings", exact: true }).click();
  const row = page.getByText(/^Room recording \(beta\), /).locator("visible=true").first();
  await row.waitFor({ timeout: 20_000 });
  await shot("6-meetings");
  await row.click();
  await page.waitForURL(/\/meetings\/\d+/);
  const found = await until("the text on the meeting's page", 30, async () => heard(sentences[0], new Set(words(await page.locator("main").innerText()))) >= 0.6);
  check("the meeting's page has the text", found, null);
  await shot("7-meeting");

  // Someone says no: it ends at once for everybody, and what was written down can be deleted.
  await page.getByRole("button", { name: "Toggle menu" }).click();
  await page.getByRole("link", { name: "Record a room" }).click();
  await page.getByRole("button", { name: "New recording" }).click();
  await page.getByRole("button", { name: "Start recording" }).click();
  await page.getByText("Recording this room").waitFor({ timeout: 60_000 });
  await page.waitForTimeout(12_000);
  await page.getByRole("button", { name: "Someone said no" }).click();
  check("ends at once when someone says no", await page.getByText("Recording ended: someone said no").isVisible(), await page.locator("main").innerText());
  await page.getByRole("button", { name: "Delete what was written down" }).click();
  const erased = await until("the refused recording deleted", 120, () => page.getByText("What was written down is deleted.").isVisible());
  check("deletes what was written down", erased, await page.locator("main").innerText());
  await shot("8-refused");
  check("no key in an address of the sound", !keys.length, keys);
} catch (error) {
  report.errors.push(String(error).split("\n").slice(0, 3).join(" "));
  await shot("error");
} finally {
  await browser.close();
  relay.close();
}
console.log(JSON.stringify(report, null, 2));
process.exit(!report.errors.length && Object.values(report.checks).every((c) => c === "ok") ? 0 : 1);
