// The import graph of the TypeScript and JavaScript sources, read as text: the quick answer a push gets.
//
// It is made to hold more edges than dependency-cruiser, never fewer: every tracked source file is a
// node, a package import reaches every entry its package.json names, and an import it cannot place
// counts as a finding. Anything found is settled by dependency-cruiser. It is still a reading of text,
// so the full suite does not use it: `gates.mjs graph` always runs dependency-cruiser.
import { execFileSync } from "node:child_process";
import { existsSync, lstatSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, posix } from "node:path";

export const TARGETS = ["core", "meetings", "brain", "integrations", "clients", "sdks", "schemas", "tools"];
// Relative to the repository root, where both readers run from.
export const DEPCRUISE_CONFIG = "shared/checks/settings/.dependency-cruiser.cjs";
const SOURCE = /\.(tsx?|mts|cts|jsx?|mjs|cjs)$/;
const EXT = ["", ".ts", ".tsx", ".d.ts", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".json", "/index.ts", "/index.tsx", "/index.js", "/index.mjs"];
// `import type … from` and `export type … from` never reach the running program.
const TYPE_ONLY = /\b(?:import|export)\s+type\s+(?:[\w$]+|\{[^}]*\}|\*(?:\s+as\s+[\w$]+)?)\s+from\s*(["'])[^"'\n]+\1/g;
const GAP = String.raw`(?:\s|\/\*[\s\S]*?\*\/|\/\/[^\n]*\n)*`;
const SPEC = new RegExp(String.raw`(?:\bfrom|\bimport|\brequire)${GAP}\(?${GAP}(["'` + "`" + String.raw`])([^"'` + "`" + String.raw`\n]+)\1`, "g");

// Tracked and new files, never what git ignores (installed packages, compiled output).
export function sourceFiles(root, dirs) {
  const present = dirs.filter((d) => existsSync(join(root, d)));
  if (!present.length) return [];
  const out = execFileSync("git", ["ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", ...present],
    { cwd: root, maxBuffer: 64 << 20 }).toString();
  return [...new Set(out.split("\0").filter(Boolean))];
}

const strings = (v) => typeof v === "string" ? [v] : v && typeof v === "object" ? Object.values(v).flatMap(strings) : [];

export function importGraph(root) {
  const files = sourceFiles(root, ["."]);
  const known = new Set(files), unplaced = [];
  const resolve = (base) => {
    for (const e of EXT) if (known.has(base + e)) return base + e;
    const m = /^(.*)\.(jsx?|mjs|cjs)$/.exec(base);     // "./x.js" names x.ts in an ES module
    if (m) for (const e of [".ts", ".tsx", ".mts", ".cts"]) if (known.has(m[1] + e)) return m[1] + e;
    return null;
  };
  // Every folder that carries a package name: two may share one, and a dependency may be installed
  // under another name (`file:`, `link:`, `npm:`).
  const packages = new Map(), aliases = [];
  const add = (name, pkg) => { if (!packages.has(name)) packages.set(name, new Set()); packages.get(name).add(pkg); };
  const byDir = new Map();
  for (const f of files) {
    if (posix.basename(f) !== "package.json") continue;
    let json; try { json = JSON.parse(readFileSync(join(root, f), "utf8")); } catch { unplaced.push(`${f}: not readable as JSON`); continue; }
    const pkg = { dir: posix.dirname(f), json }; byDir.set(pkg.dir, pkg);
    if (json.name) add(json.name, pkg);
    for (const k of ["dependencies", "devDependencies", "optionalDependencies", "peerDependencies"])
      for (const [name, v] of Object.entries(json[k] || {})) if (/^(file|link|npm):/.test(v)) aliases.push([name, v, pkg.dir]);
  }
  for (const [name, v, dir] of aliases) {
    if (v.startsWith("npm:")) { for (const pkg of packages.get(v.slice(4).replace(/(.)@.*$/, "$1")) || []) add(name, pkg); continue; }
    const pkg = byDir.get(posix.normalize(posix.join(dir, v.replace(/^\w+:/, ""))));
    if (pkg) add(name, pkg); else if (!/\.t(ar\.)?gz$/.test(v)) unplaced.push(`${dir}/package.json: ${name} → ${v}`);
  }
  // Compiled entries (dist/x.js) are not in the tree: they stand for the source they are made from.
  const entry = (dir, path) => {
    const p = posix.normalize(posix.join(dir, path)).replace(/\.d\.ts$/, ".js");
    return resolve(p) || resolve(p.replace(`${dir}/dist/`, `${dir}/src/`));
  };
  const reach = ({ dir, json }, sub) => {
    const exp = json.exports, table = exp && typeof exp === "object" && Object.keys(exp).some((k) => k.startsWith("."));
    const named = sub ? (table ? strings(exp[`./${sub}`]) : []) : [...strings(table ? exp["."] : exp), json.main, json.module].filter(Boolean);
    const hits = named.map((p) => entry(dir, p)).filter(Boolean);
    if (sub) hits.push(...[resolve(`${dir}/${sub}`), resolve(`${dir}/src/${sub}`)].filter(Boolean));
    else hits.push(...[resolve(`${dir}/src/index`), resolve(`${dir}/index`)].filter(Boolean));
    return hits;
  };
  const read = (f) => {
    const p = join(root, f), to = new Set();
    let src; try { if (!lstatSync(p).isFile()) return to; src = readFileSync(p, "utf8").replace(TYPE_ONLY, ""); } catch { return to; }
    for (const [, , spec] of src.matchAll(SPEC)) {
      if (spec.startsWith(".")) {
        const base = posix.normalize(posix.join(posix.dirname(f), spec)), hit = resolve(base);
        if (hit) to.add(hit);
        // On disk but not in git, and not compiled output: dependency-cruiser would follow it.
        else if (!/(^|\/)(dist|node_modules|\.next)\//.test(base) && existsSync(join(root, base)) && SOURCE.test(base)) unplaced.push(`${f}: ${spec} is not in git`);
        continue;
      }
      const parts = spec.split("/"), n = spec.startsWith("@") ? 2 : 1, own = packages.get(parts.slice(0, n).join("/"));
      if (!own) continue;
      const hits = [...own].flatMap((pkg) => reach(pkg, parts.slice(n).join("/")));
      if (!hits.length) unplaced.push(`${f}: ${spec} names a package of this repository, and no source file was found for it`);
      for (const h of hits) to.add(h);
    }
    return to;
  };
  // Start where dependency-cruiser starts and follow every import, wherever it leads.
  const graph = new Map(), queue = files.filter((f) => SOURCE.test(f) && TARGETS.includes(f.split("/")[0]));
  while (queue.length) {
    const f = queue.pop();
    if (graph.has(f) || !SOURCE.test(f)) continue;
    const to = read(f); graph.set(f, to); queue.push(...to);
  }
  return { graph, unplaced };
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
  const config = createRequire(import.meta.url)(join(root, DEPCRUISE_CONFIG));
  const { graph, unplaced } = importGraph(root), out = unplaced.map((u) => `cannot place: ${u}`);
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
