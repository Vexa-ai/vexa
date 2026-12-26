#!/usr/bin/env node
// A commit is released only when its own checks are green: gates.yml, security.yml and sign-off.yml.
//
//   node shared/checks/release/release-checks-gate.mjs --sha <commit> [--tag vX.Y.Z] [--wait <minutes>] [--only a.yml,b.yml]
//
// Those workflows do not hold a pull request, so this is where they bind. For each, the newest run on
// the commit counts; with --tag, only runs started for that tag, because sign-off reads a tag's whole
// range and gates.yml leaves nothing out there. With --only, the workflows named there count instead of the three. Pull request runs and cancelled runs count for nothing.
//
// Exit 0  every workflow is green
//      1  a workflow failed on this commit
//      3  no verdict: a run is missing or unfinished, or GitHub could not be read
//      2  usage
// Reads through `gh` (GH_TOKEN with actions: read) and GITHUB_REPOSITORY.

import { execFileSync } from "node:child_process";
import { pathToFileURL } from "node:url";

export const REQUIRED = ["gates.yml", "security.yml", "sign-off.yml"];

/** runs: the API's workflow_runs, newest first → "green" | "failed" | "waiting" | "missing", and the run */
export function verdict(runs, { sha, tag }) {
  const run = runs
    .filter((r) => r.head_sha === sha && r.event !== "pull_request" && (!tag || r.head_branch === tag) && r.conclusion !== "cancelled")
    .sort((a, b) => b.run_number - a.run_number)[0];
  if (!run) return { state: "missing" };
  if (run.status !== "completed") return { state: "waiting", run };
  return { state: run.conclusion === "success" ? "green" : "failed", run };
}

/** The exit code for a set of states. A failure is definite even while another workflow still runs. */
export function exitCode(states) {
  if (states.includes("failed")) return 1;
  return states.every((s) => s === "green") ? 0 : 3;
}

function parse(argv) {
  const out = { wait: 0 };
  for (let i = 0; i < argv.length; i += 2) {
    const value = argv[i + 1];
    if (argv[i] === "--sha" && /^[0-9a-f]{40}$/.test(value)) out.sha = value;
    else if (argv[i] === "--tag" && /^v[0-9A-Za-z.-]+$/.test(value)) out.tag = value;
    else if (argv[i] === "--wait" && /^\d+$/.test(value)) out.wait = Number(value);
    else if (argv[i] === "--only" && /^[a-z-]+\.yml(,[a-z-]+\.yml)*$/.test(value)) out.only = value.split(",");
    else return null;
  }
  return out.sha ? out : null;
}

function read(workflow, args) {
  const query = `head_sha=${args.sha}&per_page=100`;
  const out = execFileSync("gh", ["api", `repos/${process.env.GITHUB_REPOSITORY}/actions/workflows/${workflow}/runs?${query}`, "--jq",
    "[.workflow_runs[] | {head_sha, head_branch, event, status, conclusion, run_number, html_url}]"], { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], maxBuffer: 64 << 20 });
  return verdict(JSON.parse(out), args);
}

async function main() {
  const args = parse(process.argv.slice(2));
  if (!args || !process.env.GITHUB_REPOSITORY) {
    console.error("usage: release-checks-gate.mjs --sha <40 hex> [--tag <tag>] [--wait <minutes>] [--only <workflow files>]   (GITHUB_REPOSITORY set)");
    return 2;
  }
  const until = Date.now() + args.wait * 60_000;
  for (;;) {
    const results = (args.only ?? REQUIRED).map((workflow) => {
      try { return { workflow, ...read(workflow, args) }; }
      catch (e) { return { workflow, state: "unreadable", why: String(e.stderr || e.message).trim().split("\n")[0] }; }
    });
    const code = exitCode(results.map((r) => r.state));
    if (code !== 3 || Date.now() >= until) {
      for (const r of results) console.log(`${r.state === "green" ? "✅" : "❌"} ${r.workflow}: ${r.state}${r.run ? ` ${r.run.html_url}` : ""}${r.why ? ` (${r.why})` : ""}`);
      console.log(code === 0 ? `${args.sha.slice(0, 12)} may be released` : `${args.sha.slice(0, 12)} may not be released${code === 3 ? ": no verdict yet" : ""}`);
      return code;
    }
    await new Promise((resolve) => setTimeout(resolve, 30_000));
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) process.exitCode = await main();
