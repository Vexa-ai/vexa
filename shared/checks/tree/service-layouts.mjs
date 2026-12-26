/**
 * Where a Python service of meetings keeps its package. Two layouts are read:
 *
 *   meetings/<service>/src/<package>/…     with the package's tests in meetings/<service>/tests
 *   meetings/<service>/vexa_<service>/…    with each part's tests beside it
 *
 * A check names a file by its path in the first; `whereIs` answers where that file stands in this
 * tree, so a service moves to the second without a change here.
 */
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const SKIP = new Set(["node_modules", "__pycache__", "dist"]);
// A file the second layout calls by another name.
const RENAMED = { "release_version.py": "version.py" };
const SERVICE = /^(meetings\/(?:clients\/)?[^/]+)\/(?:src|tests)\//;

const dirsOf = (dir) => {
  try { return readdirSync(dir, { withFileTypes: true }).filter((e) => e.isDirectory() && !e.name.startsWith(".") && !SKIP.has(e.name)); }
  catch { return []; }
};
function filesUnder(root, dir, acc = []) {
  let entries; try { entries = readdirSync(join(root, dir), { withFileTypes: true }); } catch { return acc; }
  for (const e of entries) {
    if (e.name.startsWith(".") || SKIP.has(e.name)) continue;
    if (e.isDirectory()) filesUnder(root, `${dir}/${e.name}`, acc);
    else acc.push(`${dir}/${e.name}`);
  }
  return acc;
}

/** The `vexa_*` packages that stand directly in a service's folder. */
export const packagesOf = (service, root) => dirsOf(join(root, service))
  .filter((e) => e.name.startsWith("vexa_")).map((e) => `${service}/${e.name}`);

/** The folders that hold a service's source: `src`, or its `vexa_*` packages. */
export const sourceOf = (service, root) =>
  existsSync(join(root, service, "src")) ? [`${service}/src`] : packagesOf(service, root);

/** Every file that may be the one `path` names: `path` itself, else the files of its name in the
 *  service's packages, those that share most of the path's tail first and alone. */
export function candidates(path, root) {
  if (existsSync(join(root, path))) return [path];
  const service = (path.match(SERVICE) || [])[1];
  const packages = service ? packagesOf(service, root) : [];
  if (!packages.length) return [];
  const files = [...packages, `${service}/tests`].flatMap((p) => filesUnder(root, p));
  const tail = (p) => p.split("/").reverse();
  const shared = (p) => { const a = tail(p), b = tail(path); let n = 0; while (n < a.length && a[n] === b[n]) n++; return n; };
  const name = tail(path)[0];
  let found = files.filter((f) => tail(f)[0] === name);
  if (!found.length && RENAMED[name]) return files.filter((f) => tail(f)[0] === RENAMED[name]);
  const best = Math.max(0, ...found.map(shared));
  return found.sort((a, b) => shared(b) - shared(a)).filter((f, i, all) => best < 2 || shared(f) === best);
}

/** The one file `path` names in this tree, or `path` itself when none or several could be it. */
export function whereIs(path, root) {
  const found = candidates(path, root);
  return found.length === 1 ? found[0] : path;
}

/** Whether the service that `path` belongs to imports `module` of the shared library. */
export function importsShared(path, module, root) {
  const service = (path.match(SERVICE) || [])[1];
  if (!service || !existsSync(join(root, "meetings/shared/library", ...module.split(".")))) return false;
  const re = new RegExp(`^\\s*(?:from|import)\\s+${module.replace(/\./g, "\\.")}\\b`, "m");
  return packagesOf(service, root).flatMap((p) => filesUnder(root, p))
    .some((f) => f.endsWith(".py") && !/(^|\/)tests\//.test(f) && re.test(readFileSync(join(root, f), "utf8")));
}
