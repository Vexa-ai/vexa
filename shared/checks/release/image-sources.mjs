#!/usr/bin/env node
/**
 * gate:image-sources — every path a Dockerfile copies from its context exists. A COPY of a folder that was
 * moved or removed fails only when the image is made, which no fast check does.
 *
 * It reads files and runs no docker. A Dockerfile does not name its context, so the context is looked
 * for: the Dockerfile's own folder or one above it, up to the repository root, that holds every source.
 * When none does, the sources missing from the closest candidate are named.
 *
 * A source exists when git tracks it or a file under it. Not read: `COPY --from` (another stage or image),
 * URLs, here-documents, a source with a build argument in it, and .dockerignore. A `dist` folder is written before the image is
 * made, so the folder that holds it is looked for instead. A pattern (`*`, `?`, `[`) may match nothing
 * when the same line names another source, as Docker allows.
 *
 *   node shared/checks/release/image-sources.mjs      list what is missing; exit 1 if anything is
 */
import { readFileSync } from "node:fs";
import { dirname, join, posix } from "node:path";
import { fileURLToPath } from "node:url";
import { isDockerfile, trackedFiles } from "./pinned-images.mjs";

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");

/** The COPY and ADD sources a Dockerfile takes from its context: [{ line, sources: [...] }]. */
export function copySources(text) {
  const out = [];
  const lines = text.split("\n");
  for (let i = 0; i < lines.length; i++) {
    const line = i + 1;
    if (!/^\s*(COPY|ADD)\s/i.test(lines[i])) continue;
    let whole = lines[i];
    while (/\\\s*$/.test(whole) && i + 1 < lines.length) {
      const next = lines[++i];
      whole = whole.replace(/\\\s*$/, " ") + (/^\s*#/.test(next) ? "\\" : next);
    }
    let rest = whole.replace(/^\s*\S+\s+/, "").trim();
    let fromStage = false;
    for (let m; (m = /^--([\w-]+)(?:=\S+)?\s+/.exec(rest)); rest = rest.slice(m[0].length)) fromStage ||= m[1] === "from";
    if (fromStage || rest.startsWith("<<")) continue;
    const words = rest.startsWith("[") ? JSON.parse(rest) : rest.split(/\s+/);
    const sources = words.slice(0, -1).filter((s) => !/^[a-z]+:\/\//i.test(s) && !s.includes("$"));
    if (sources.length) out.push({ line, sources });
  }
  return out;
}

const toRegExp = (glob) => new RegExp(`^${glob.replace(/[.+^${}()|\\]/g, "\\$&").replace(/\*/g, "[^/]*").replace(/\?/g, "[^/]")}$`);

export function checkImageSources(root = REPO) {
  const files = trackedFiles(root, { all: true });
  const known = new Set(["."]);
  for (const f of files) for (let p = f; p !== "."; p = posix.dirname(p)) known.add(p);
  const all = [...known];

  const missingIn = (context, copies) => copies.flatMap(({ line, sources }) => sources.filter((source) => {
    let path = posix.join(context, source.replace(/^\/+/, "")).replace(/\/$/, "");
    if (/[*?[]/.test(path)) return sources.length === 1 && !all.some((p) => toRegExp(path).test(p));
    if (/(^|\/)dist(\/|$)/.test(path)) path = posix.dirname(path.replace(/((?:^|\/)dist)(\/.*)?$/, "$1"));
    return !known.has(path);
  }).map((source) => ({ line, source })));

  const dockerfiles = files.filter(isDockerfile);
  const missing = [];
  let sources = 0;
  for (const file of dockerfiles) {
    const copies = copySources(readFileSync(join(root, file), "utf8"));
    sources += copies.reduce((n, c) => n + c.sources.length, 0);
    let closest = null;
    for (let context = posix.dirname(file); ; context = posix.dirname(context)) {
      const lacks = missingIn(context, copies);
      if (!closest || lacks.length < closest.lacks.length) closest = { context, lacks };
      if (context === "." || !lacks.length) break;
    }
    for (const { line, source } of closest.lacks) missing.push({ file, line, source, context: closest.context });
  }
  return { missing, images: dockerfiles.length, sources };
}

export const describe = ({ file, line, source, context }) =>
  `${file}:${line} copies ${source}, which is not in ${context === "." ? "the repository" : context}`;

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const { missing, images, sources } = checkImageSources();
  for (const m of missing) console.error(`✗ ${describe(m)}`);
  console.log(`${sources} copied source(s) in ${images} Dockerfile(s), ${missing.length} missing`);
  process.exit(missing.length ? 1 : 0);
}
