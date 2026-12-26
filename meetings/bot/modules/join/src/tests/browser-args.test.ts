// The join launch flags never turn Chromium's sandbox off: the bot's launch keeps the sandbox on
// wherever it can start (@vexa/remote-browser sandbox.ts). Pure unit check, no browser.
import { JOIN_BROWSER_ARGS, getJoinBrowserArgs } from "../browser-args";

let failed = 0;
for (const off of ["--no-sandbox", "--disable-setuid-sandbox", "--no-zygote"]) {
  for (const [name, args] of [["JOIN_BROWSER_ARGS", JOIN_BROWSER_ARGS], ["getJoinBrowserArgs()", getJoinBrowserArgs()]] as const) {
    if (args.includes(off)) { failed++; console.log(`  \x1b[31mFAIL\x1b[0m  ${name} turns the sandbox off (${off})`); }
  }
}
// A short CPU stall must not cut holes in the captured audio (Chrome's own buffer is 11.6 ms).
{
  const sizes = getJoinBrowserArgs().filter((a) => a.startsWith("--audio-buffer-size=")).map((a) => Number(a.split("=")[1]));
  if (sizes.length !== 1 || sizes[0] < 2048) { failed++; console.log(`  \x1b[31mFAIL\x1b[0m  the audio buffer rides out a short stall: ${JSON.stringify(sizes)}`); }
}
if (failed) process.exit(1);
console.log("  \x1b[32mPASS\x1b[0m  the join launch flags leave Chromium's sandbox on");
