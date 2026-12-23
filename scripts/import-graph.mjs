// The import graph of the TypeScript and JavaScript sources, read as text.
//
// It holds every edge dependency-cruiser finds and some more: a plain import whose names turn out to
// be types only is an edge here, and dependency-cruiser drops it. So a tree with no cycle and no forbidden edge here has
// none there either, and gate:graph passes at once. When something is found here, gate:graph runs
// dependency-cruiser, whose answer is exact and counts.
import { execFileSync } from "node:child_process";
import { existsSync, lstatSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, posix } from "node:path";

export const TARGETS = ["core", "integrations", "clients", "sdks", "schemas", "tools"];
const SOURCE = /\.(tsx?|mts|cts|jsx?|mjs|cjs)$/;
const EXT = ["", ".ts", ".tsx", ".d.ts", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".json", "/index.ts", "/index.tsx", "/index.js", "/index.mjs"];
// `import type … from` and `export type … from` never reach the running program.
const TYPE_ONLY = /\b(?:import|export)\s+type\s+(?:[\w$]+|\{[^}]*\}|\*(?:\s+as\s+[\w$]+)?)\s+from\s*(["'])[^"'\n]+\1/g;
const SPEC = /(?:\bfrom|\bimport|\brequire)\s*\(?\s*(?:\/\*[\s\S]*?\*\/\s*)?(["'`])([^"'`\n]+)\1/g;

// Tracked and new files, never what git ignores (installed packages, compiled output).
export function sourceFiles(root, dirs) {
  const present = dirs.filter((d) => existsSync(join(root, d)));
  if (!present.length) return [];
  const out = execFileSync("git", ["ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", ...present],
    { cwd: root, maxBuffer: 64 << 20 }).toString();
  return [...new Set(out.split("\0").filter(Boolean))];
}

export function importGraph(root) {
  const files = sourceFiles(root, TARGETS);
  const known = new Set(files);
  // A workspace package is named in its package.json; importing it reaches its source entry.
  const packages = new Map();
  for (const f of files) {
    if (posix.basename(f) !== "package.json") continue;
    let j; try { j = JSON.parse(readFileSync(join(root, f), "utf8")); } catch { continue; }
    if (j.name) packages.set(j.name, posix.dirname(f));
  }
  const resolve = (base) => {
    for (const e of EXT) if (known.has(base + e)) return base + e;
    const m = /^(.*)\.(jsx?|mjs|cjs)$/.exec(base);     // "./x.js" names x.ts in an ES module
    if (m) for (const e of [".ts", ".tsx", ".mts", ".cts"]) if (known.has(m[1] + e)) return m[1] + e;
    return null;
  };
  const graph = new Map();
  for (const f of files) {
    if (!SOURCE.test(f)) continue;
    const p = join(root, f);
    let src; try { if (!lstatSync(p).isFile()) continue; src = readFileSync(p, "utf8").replace(TYPE_ONLY, ""); } catch { continue; }
    const to = new Set();
    for (const [, , spec] of src.matchAll(SPEC)) {
      let hit = null;
      if (spec.startsWith(".")) hit = resolve(posix.normalize(posix.join(posix.dirname(f), spec)));
      else {
        const parts = spec.split("/"), n = spec.startsWith("@") ? 2 : 1;
        const dir = packages.get(parts.slice(0, n).join("/"));
        if (dir) {
          const sub = parts.slice(n).join("/");
          hit = (sub ? resolve(`${dir}/${sub}`) || resolve(`${dir}/src/${sub}`) : null) || resolve(`${dir}/src/index`) || resolve(`${dir}/index`) || `${dir}/package.json`;
        }
      }
      if (hit) to.add(hit);
    }
    graph.set(f, to);
  }
  return graph;
}

// Strongly connected groups of more than one file, and files that import themselves.
export function cycles(graph) {
  const index = new Map(), low = new Map(), on = new Set(), stack = [], found = [];
  let n = 0;
  for (const start of graph.keys()) {
    if (index.has(start)) continue;
    const work = [[start, [...(graph.get(start) || [])], 0]];
    index.set(start, n); low.set(start, n++); stack.push(start); on.add(start);
    while (work.length) {
      const frame = work[work.length - 1], [v, next] = frame;
      if (frame[2] < next.length) {
        const w = next[frame[2]++];
        if (!index.has(w)) {
          index.set(w, n); low.set(w, n++); stack.push(w); on.add(w);
          work.push([w, [...(graph.get(w) || [])], 0]);
        } else if (on.has(w)) low.set(v, Math.min(low.get(v), index.get(w)));
        continue;
      }
      work.pop();
      if (work.length) { const u = work[work.length - 1][0]; low.set(u, Math.min(low.get(u), low.get(v))); }
      if (low.get(v) === index.get(v)) {
        const group = []; let w;
        do { w = stack.pop(); on.delete(w); group.push(w); } while (w !== v);
        if (group.length > 1 || (graph.get(v) || new Set()).has(v)) found.push(group);
      }
    }
  }
  return found;
}

// The rules of .dependency-cruiser.cjs, read from that file so there is one list. A rule this reader
// does not know makes the answer "suspect", which hands the decision to dependency-cruiser.
export function suspects(root) {
  const config = createRequire(import.meta.url)(join(root, ".dependency-cruiser.cjs"));
  const graph = importGraph(root), out = [];
  const excluded = config.options?.exclude?.path ? new RegExp(config.options.exclude.path) : null;
  if (excluded) for (const f of [...graph.keys()]) if (excluded.test(f)) graph.delete(f);
  for (const rule of config.forbidden || []) {
    const { circular, path, ...rest } = rule.to || {}, { path: from, ...restFrom } = rule.from || {};
    if (Object.keys(rest).length || Object.keys(restFrom).length || (circular && (path || from))) { out.push(`${rule.name}: a rule only dependency-cruiser reads`); continue; }
    if (circular) { for (const g of cycles(graph)) out.push(`${rule.name}: ${g.slice(0, 4).join(" → ")}${g.length > 4 ? ` (${g.length} files)` : ""}`); continue; }
    const a = new RegExp(from || ""), b = new RegExp(path || "");
    for (const [f, to] of graph) if (a.test(f)) for (const t of to) if (b.test(t)) out.push(`${rule.name}: ${f} → ${t}`);
  }
  for (const k of ["allowed", "required"]) if ((config[k] || []).length) out.push(`${k}: rules only dependency-cruiser reads`);
  return { files: graph.size, found: out };
}
