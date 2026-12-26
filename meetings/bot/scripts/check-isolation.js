#!/usr/bin/env node
// gate:isolation: every import in src/ (TypeScript) and side_processes/ (the native meeting process,
// .mjs/.cjs) is inside this package, a Node builtin, or a dependency package.json declares; never a
// relative path out of the package. Run as `node scripts/check-isolation.js`.
import { readFileSync, readdirSync } from "node:fs";
import { join, relative, dirname, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { builtinModules } from "node:module";

const here = dirname(fileURLToPath(import.meta.url));
const PKG = join(here, "..");
const TREES = [[join(PKG, "src"), /\.ts$/], [join(PKG, "side_processes"), /\.(mjs|cjs|js)$/]];
const pkg = JSON.parse(readFileSync(join(here, "..", "package.json"), "utf8"));
const deps = new Set([...Object.keys(pkg.dependencies || {}), ...Object.keys(pkg.devDependencies || {})]);
const builtins = new Set(builtinModules);
let files = 0;
const violations = [];
const walk = (d, pattern) => {
  for (const e of readdirSync(d, { withFileTypes: true })) {
    const p = join(d, e.name);
    if (e.isDirectory()) { if (e.name !== "node_modules" && e.name !== "native") walk(p, pattern); }
    else if (pattern.test(e.name)) {
      files++;
      const src = readFileSync(p, "utf8");
      for (const m of src.matchAll(/(?:from|import)\s+['"]([^'"]+)['"]|(?:require|import)\(\s*['"]([^'"]+)['"]\s*\)/g)) {
        const spec = m[1] || m[2];
        if (spec.startsWith(".")) {                         // intra-package, unless it climbs out
          if (!(resolve(dirname(p), spec) + sep).startsWith(PKG + sep)) violations.push(`${relative(PKG, p)} → ${spec} (outside the package)`);
          continue;
        }
        const bare = spec.startsWith("node:") ? spec.slice(5) : spec;   // node:fs ≡ fs
        const scoped = bare.startsWith("@") ? bare.split("/").slice(0, 2).join("/") : bare.split("/")[0];
        if (spec.startsWith("node:") || builtins.has(bare) || builtins.has(scoped)) continue;  // a Node builtin, with or without node: (node:test exists only with it)
        if (deps.has(spec) || deps.has(bare) || deps.has(scoped)) continue;  // declared dep
        violations.push(`${relative(PKG, p)} → ${spec}`);
      }
    }
  }
};
for (const [tree, pattern] of TREES) walk(tree, pattern);
if (violations.length) { console.error("❌ ISOLATION VIOLATION:\n  " + violations.join("\n  ")); process.exit(1); }
console.log(`✅ ISOLATION VERIFIED — scanned ${files} files in src/ and side_processes/; every import intra-package, builtin, or declared dep.`);
