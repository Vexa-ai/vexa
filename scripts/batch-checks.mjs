// Runs several small check scripts in one process and prints each one's result as JSON.
//
// Every validator and isolation check is a script that prints its findings and exits non-zero when
// something is wrong. Started one by one they spend most of their time starting node and loading the
// same schema library again. Here they are imported one after another, so that is paid once.
//   input (stdin):  [{ "script": "/abs/path.mjs", "args": ["--check"] }, …]
//   output:         [{ "code": 0, "out": "…" }, …]
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const jobs = JSON.parse(readFileSync(0, "utf8"));
const print = process.stdout.write.bind(process.stdout);
const realExit = process.exit.bind(process);
class Exit extends Error {}
const results = [];
for (const [i, job] of jobs.entries()) {
  let out = "", code = null;
  const take = (chunk) => { out += chunk; return true; };
  process.stdout.write = take; process.stderr.write = take;
  process.argv = [process.argv[0], job.script, ...(job.args || [])];
  process.exitCode = undefined;
  // The first exit counts, as it would in a process of its own, even if a script catches the throw.
  process.exit = (c) => { code ??= Number(c ?? process.exitCode ?? 0); throw new Exit(); };
  try { await import(`${pathToFileURL(job.script).href}?job=${i}`); }
  catch (e) { if (!(e instanceof Exit)) { code ??= 1; out += `${e?.stack || e}\n`; } }
  results.push({ code: code ?? Number(process.exitCode ?? 0), out });
}
print(JSON.stringify(results), () => realExit(0));
