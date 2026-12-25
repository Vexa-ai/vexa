#!/usr/bin/env node
// The side panel's label for each deployment preset is true of it: it names the port the preset
// connects to, and the `custom` preset, a fixed local port that no deployment serves, does not
// claim to reach the cloud or a self-hosted deployment.
import { readFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const endpoints = readFileSync(join(SRC, "endpoints.ts"), "utf8");
const html = readFileSync(join(SRC, "sidepanel.html"), "utf8");

const presets = [...endpoints.matchAll(/^\s*(\w+):\s*\{\s*ingestUrl:\s*'ws:\/\/localhost:(\d+)\//gm)];
const label = (value) => html.match(new RegExp(`<option value="${value}">([^<]*)</option>`))?.[1] ?? "";

let failed = 0;
const check = (name, cond, detail = "") => {
  console.log(`  ${cond ? "✅" : "❌"} ${name}${cond ? "" : "  — " + detail}`);
  if (!cond) failed++;
};
check("endpoints.ts: both presets read", presets.length === 2, String(presets.length));
for (const [, name, port] of presets) {
  check(`side panel: the ${name} label names localhost:${port}`, label(name).includes(`localhost:${port}`), label(name));
}
check("side panel: the custom label claims no deployment it does not reach",
  label("custom") !== "" && !/cloud|self-hosted|compose|helm|lite/i.test(label("custom")), label("custom"));

if (failed) { console.error(`\n❌ preset labels: ${failed} check(s) FAILED.`); process.exit(1); }
console.log("\n✅ preset labels: each says where it connects.");
