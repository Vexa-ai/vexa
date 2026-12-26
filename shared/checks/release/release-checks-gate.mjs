#!/usr/bin/env node
// A commit is released only when its own checks are green: the full run, security.yml and sign-off.yml.
//
//   node shared/checks/release/release-checks-gate.mjs --sha <commit> [--tag vX.Y.Z] [--wait <minutes>] [--only a.yml,b.yml]
//
// The full run is every suite and the product run from the tree. It runs outside GitHub, and whoever may write to
// the repository leaves its result on the commit as a commit status named `full-run`; the newest one counts.
//
// Those workflows do not hold a pull request, so this is where they bind. For each, the newest run on
// the commit counts; with --tag, only runs started for that tag, because sign-off reads a tag's whole
// range; the full run belongs to the commit, whatever its tag. With --only, the workflows named there count instead of
// the three. Pull request runs and cancelled runs count for nothing.
//
// Exit 0  every one is green
//      1  one of them failed on this commit
//      3  no verdict: one is missing or unfinished, or GitHub could not be read
//      2  usage
// Reads through `gh` (GH_TOKEN with actions: read and statuses: read) and GITHUB_REPOSITORY.

import { execFileSync } from "node:child_process";
import { pathToFileURL } from "node:url";

export const FULL_RUN = "full-run";
export const REQUIRED = [FULL_RUN, "security.yml", "sign-off.yml"];

/** runs: the API's workflow_runs, newest first → "green" | "failed" | "waiting" | "missing", and the run */
export function verdict(runs, { sha, tag }) {
  const run = runs
    .filter((r) => r.head_sha === sha && r.event !== "pull_request" && (!tag || r.head_branch === tag) && r.conclusion !== "cancelled")
    .sort((a, b) => b.run_number - a.run_number)[0];
  if (!run) return { state: "missing" };
  if (run.status !== "completed") return { state: "waiting", run };
  return { state: run.conclusion === "success" ? "green" : "failed", run };
}

/** statuses: the commit's statuses from the API → the same states, for the newest one named `full-run` */
export function fullRunVerdict(statuses) {
  const last = statuses.filter((s) => s.context === FULL_RUN).sort((a, b) => b.id - a.id)[0];
  if (!last) return { state: "missing" };
  const why = `${last.description ?? "no counts given"}, set by ${last.creator ?? "nobody known"}`;
  if (last.state === "pending") return { state: "waiting", why };
  return { state: last.state === "success" ? "green" : "failed", why };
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

function gh(path, jq) {
  return JSON.parse(execFileSync("gh", ["api", `repos/${process.env.GITHUB_REPOSITORY}/${path}`, "--jq", jq],
    { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], maxBuffer: 64 << 20 }));
}

function read(check, args) {
  if (check === FULL_RUN) return fullRunVerdict(gh(`commits/${args.sha}/statuses?per_page=100`, "[.[] | {id, context, state, description, creator: .creator.login}]"));
  return verdict(gh(`actions/workflows/${check}/runs?head_sha=${args.sha}&per_page=100`,
    "[.workflow_runs[] | {head_sha, head_branch, event, status, conclusion, run_number, html_url}]"), args);
}

async function main() {
  const args = parse(process.argv.slice(2));
  if (!args || !process.env.GITHUB_REPOSITORY) {
    console.error("usage: release-checks-gate.mjs --sha <40 hex> [--tag <tag>] [--wait <minutes>] [--only <workflow files>]   (GITHUB_REPOSITORY set)");
    return 2;
  }
  const until = Date.now() + args.wait * 60_000;
  for (;;) {
    const results = (args.only ?? REQUIRED).map((check) => {
      try { return { check, ...read(check, args) }; }
      catch (e) { return { check, state: "unreadable", why: String(e.stderr || e.message).trim().split("\n")[0] }; }
    });
    const code = exitCode(results.map((r) => r.state));
    if (code !== 3 || Date.now() >= until) {
      for (const r of results) console.log(`${r.state === "green" ? "✅" : "❌"} ${r.check}: ${r.state}${r.run ? ` ${r.run.html_url}` : ""}${r.why ? ` (${r.why})` : ""}`);
      console.log(code === 0 ? `${args.sha.slice(0, 12)} may be released` : `${args.sha.slice(0, 12)} may not be released${code === 3 ? ": no verdict yet" : ""}`);
      return code;
    }
    await new Promise((resolve) => setTimeout(resolve, 30_000));
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) process.exitCode = await main();
