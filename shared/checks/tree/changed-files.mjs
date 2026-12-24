#!/usr/bin/env node
// Do the files a change touches still parse, and does every name its Python uses exist?
//
//   node shared/checks/tree/changed-files.mjs --since <rev>
//
//   .py                      ruff: syntax errors, and F821, a name nothing defines. A file that already had
//                            undefined names fails only for a new one.
//   .js .mjs .cjs .ts .tsx   the TypeScript parser: syntax only, types are checked by gates.yml
//   .json                    JSON.parse (tsconfig files may hold comments and are left out)
//   .sh, or a sh shebang     bash -n
//   every text file          no conflict marker left from a merge
//
// ruff runs through uv at the version below; nothing is installed into the repository.
// Exit 0 clean, 1 on a finding, 2 when a file or a tool cannot be read.

import { execFileSync, spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { basename, dirname, extname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const RUFF = ["ruff@0.14.9", "check", "--isolated", "--no-cache", "--exit-zero", "--target-version", "py312", "--select", "E9,F821", "--output-format", "json"];
const SCRIPT = new Set([".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx"]);

const git = (args, cwd) => execFileSync("git", args, { cwd, encoding: "utf8", maxBuffer: Infinity, stdio: ["ignore", "pipe", "pipe"] });

/** Files added or changed since `rev`: [{ file, was }], `was` being the path before a rename, or null for a new file. */
export function changedFiles(rev, cwd) {
  const f = git(["diff", "--name-status", "-z", "-M", "--diff-filter=ACMRT", rev, "HEAD", "--"], cwd).split("\0");
  const out = [];
  for (let i = 0; i < f.length - 1;) {
    const status = f[i++];
    if (/^[RC]/.test(status)) out.push({ was: f[i++], file: f[i++] });
    else out.push({ file: f[i], was: status === "A" ? null : f[i] }), i++;
  }
  return out;
}

function ruff(args, cwd, input) {
  const r = spawnSync("uvx", [...RUFF, ...args], { cwd, input, encoding: "utf8", maxBuffer: Infinity });
  if (r.error || r.status !== 0) throw new Error(`ruff did not run: ${r.error?.message ?? r.stderr}`);
  return JSON.parse(r.stdout);
}

export function checkPython(changed, rev, cwd) {
  if (!changed.length) return [];
  const byFile = new Map(changed.map((c) => [join(cwd, c.file), c]));
  const found = ruff([...byFile.keys()], cwd);
  const before = new Map();
  const errors = [];
  for (const d of found) {
    const c = byFile.get(d.filename);
    if (d.code === "F821" && c.was) {
      if (!before.has(c.file)) {
        const old = ruff(["--stdin-filename", basename(c.was), "-"], cwd, git(["show", `${rev}:${c.was}`], cwd));
        before.set(c.file, new Set(old.map((o) => o.message)));
      }
      if (before.get(c.file).has(d.message)) continue;
    }
    errors.push({ file: c.file, line: d.location?.row ?? 1, message: d.message });
  }
  return errors;
}

export async function checkScripts(files, cwd) {
  if (!files.length) return [];
  const { default: ts } = await import("typescript");
  return files.flatMap((file) => {
    // Parsing alone: `parseDiagnostics` is what the compiler reports for the text by itself.
    const { parseDiagnostics } = ts.createSourceFile(file, readFileSync(join(cwd, file), "utf8"), ts.ScriptTarget.ESNext, false);
    return parseDiagnostics.map((d) => ({
      file,
      line: d.file.getLineAndCharacterOfPosition(d.start).line + 1,
      message: ts.flattenDiagnosticMessageText(d.messageText, " "),
    }));
  });
}

export function checkJson(file, cwd) {
  try { JSON.parse(readFileSync(join(cwd, file), "utf8")); return []; }
  catch (e) { return [{ file, line: Number(/line (\d+)/.exec(e.message)?.[1] ?? 1), message: e.message }]; }
}

export function checkShell(file, cwd) {
  const r = spawnSync("bash", ["-n", join(cwd, file)], { encoding: "utf8" });
  if (r.error) throw r.error;
  return r.status === 0 ? [] : [{ file, line: Number(/line (\d+)/.exec(r.stderr)?.[1] ?? 1), message: r.stderr.trim().split("\n")[0].replace(join(cwd, file), file) }];
}

// A marker stands at the start of its line and names a side after one space. The `=======` between the two sides also
// underlines headings, so it is not looked for: a conflict has all of them.
export function checkConflicts(file, cwd) {
  const text = readFileSync(join(cwd, file), "utf8");
  if (text.includes("\0")) return [];
  return text.split("\n").flatMap((l, i) => (/^(?:<{7}|>{7}|\|{7}) /.test(l) ? [{ file, line: i + 1, message: "a conflict marker left from a merge" }] : []));
}

const isShell = (file, cwd) => extname(file) === ".sh"
  || (extname(file) === "" && /^#!.*\b(?:ba)?sh\b/.test(readFileSync(join(cwd, file), "utf8").split("\n", 1)[0]));

export async function check(rev, cwd) {
  // A link or a submodule has no text of its own.
  const links = new Set(git(["ls-files", "-s", "-z"], cwd).split("\0").filter((l) => /^(120000|160000) /.test(l)).map((l) => l.split("\t")[1]));
  const changed = changedFiles(rev, cwd).filter((c) => !links.has(c.file));
  const files = changed.map((c) => c.file);
  const errors = [
    ...checkPython(changed.filter((c) => extname(c.file) === ".py"), rev, cwd),
    ...await checkScripts(files.filter((f) => SCRIPT.has(extname(f))), cwd),
    ...files.filter((f) => extname(f) === ".json" && !/^tsconfig.*\.json$/.test(basename(f))).flatMap((f) => checkJson(f, cwd)),
    ...files.flatMap((f) => checkConflicts(f, cwd)),
    ...files.filter((f) => isShell(f, cwd)).flatMap((f) => checkShell(f, cwd)),
  ];
  return { files, errors };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    if (process.argv[2] !== "--since" || !process.argv[3]) throw new Error("usage: changed-files.mjs --since <rev>");
    const { files, errors } = await check(process.argv[3], join(dirname(fileURLToPath(import.meta.url)), "..", "..", ".."));
    for (const e of errors) console.log(`${process.env.GITHUB_ACTIONS ? `::error file=${e.file},line=${e.line}::` : "✗ "}${e.file}:${e.line}: ${e.message}`);
    if (!errors.length) console.log(`✓ changed-files: ${files.length} changed files parse, hold no conflict marker, and every Python name is defined`);
    process.exitCode = errors.length ? 1 : 0;
  } catch (error) { console.error(String(error.stderr || error.message)); process.exitCode = 2; }
}
