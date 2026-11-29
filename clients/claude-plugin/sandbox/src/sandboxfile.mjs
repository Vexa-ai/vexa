// The sandbox file: the one credential vexa-sandbox reads (contract sandbox-file.v1, README.md).
//
// The main agent writes it after test_account_new; the subagent is given its PATH, never its value.
// Every rule below is checked on every read, so a file that breaks one is refused, not repaired:
//   - an absolute path whose name ends in ".vexa-sandbox.json";
//   - not inside a git work tree, and not inside the working folder this server was started in;
//   - a regular file (never a symlink), owned by this user, mode 600 (no group or other bits);
//   - its folder not writable by group or others;
//   - at most 16 KiB of JSON: {v: 1, mcp, person, token, expires}.
// A value read here is never written to a log, an error text or an answer.
import { openSync, fstatSync, readSync, closeSync, lstatSync, existsSync, constants } from "node:fs";
import { dirname, isAbsolute, join, normalize, sep } from "node:path";
import { homedir } from "node:os";

export const SUFFIX = ".vexa-sandbox.json";
export const MAX_BYTES = 16 * 1024;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const TOKEN = /^vxa\.[A-Za-z0-9._~+/=-]{16,4096}$/;
const LOCAL = new Set(["localhost", "127.0.0.1", "[::1]", "::1"]);

export class SandboxError extends Error {
  constructor(code, message) { super(message); this.code = code; }
}
const no = (code, message) => { throw new SandboxError(code, message); };

function inside(child, parent) {
  const p = parent.endsWith(sep) ? parent : parent + sep;
  return child === parent || child.startsWith(p);
}

function inGitTree(path) {
  for (let d = dirname(path); ; d = dirname(d)) {
    if (existsSync(join(d, ".git"))) return d;
    if (dirname(d) === d) return null;
  }
}

// the working folder this server runs in counts only when it is a project, not the home folder or the root
function workingFolder(cwd) {
  const c = normalize(cwd || process.cwd());
  return c === normalize(homedir()) || c === sep ? null : c;
}

export function checkPath(path, { cwd } = {}) {
  if (typeof path !== "string" || !path) no("no-sandbox", "No sandbox: pass sandbox, the path of the sandbox file the main agent wrote.");
  if (!isAbsolute(path) || normalize(path) !== path) no("bad-path", "The sandbox path must be absolute and normalized.");
  if (!path.endsWith(SUFFIX)) no("bad-path", `The sandbox file's name must end in ${SUFFIX}.`);
  const repo = inGitTree(path);
  if (repo) no("in-repo", "The sandbox file is inside a git repository. Keep it in a per-session scratch folder, never in a repository.");
  const wf = workingFolder(cwd);
  if (wf && inside(path, wf)) no("in-working-folder", "The sandbox file is inside the working folder. Keep it in a per-session scratch folder.");
  let ps;
  try { ps = lstatSync(dirname(path)); } catch { no("missing", "The sandbox file's folder does not exist: ask the main agent for a new sandbox."); }
  if (!ps.isDirectory() || (ps.mode & 0o022) !== 0) no("bad-folder", "The sandbox file's folder must not be writable by group or others (chmod 700).");
  return path;
}

export function readSandbox(path, opts = {}) {
  checkPath(path, opts);
  let fd;
  try { fd = openSync(path, constants.O_RDONLY | (constants.O_NOFOLLOW || 0)); }
  catch (e) {
    if (e.code === "ENOENT") no("missing", "The sandbox file is gone (cleaned up). Ask the main agent for a new sandbox.");
    if (e.code === "ELOOP") no("bad-file", "The sandbox file is a symlink: it must be a regular file.");
    no("bad-file", "The sandbox file can't be opened.");
  }
  let raw;
  try {
    const st = fstatSync(fd);
    if (!st.isFile()) no("bad-file", "The sandbox file must be a regular file.");
    if (typeof process.getuid === "function" && st.uid !== process.getuid()) no("bad-file", "The sandbox file must belong to you.");
    if ((st.mode & 0o077) !== 0) no("bad-mode", "The sandbox file must be mode 600 (chmod 600 it).");
    if (st.size > MAX_BYTES) no("bad-file", "The sandbox file is too large.");
    const buf = Buffer.alloc(st.size);
    let off = 0;
    while (off < st.size) { const n = readSync(fd, buf, off, st.size - off, off); if (!n) break; off += n; }
    raw = buf.subarray(0, off).toString("utf8");
  } finally { closeSync(fd); }
  let d;
  try { d = JSON.parse(raw); } catch { no("bad-content", "The sandbox file is not JSON: {v, mcp, person, token, expires}."); }
  if (!d || typeof d !== "object" || d.v !== 1) no("bad-content", "The sandbox file must say v: 1.");
  if (typeof d.person !== "string" || !UUID.test(d.person)) no("bad-content", "The sandbox file's person must be a test person's id.");
  if (typeof d.token !== "string" || !TOKEN.test(d.token)) no("bad-content", "The sandbox file's token is not a Vexa test token.");
  if (!Number.isInteger(d.expires)) no("bad-content", "The sandbox file's expires must be the token's expiry (seconds since 1970).");
  return { mcp: checkEndpoint(d.mcp), person: d.person, token: d.token, expires: d.expires };
}

// where the test token may go: the brain's /mcp, over https (plain http only to this machine, for a local double)
export function checkEndpoint(v) {
  let u;
  try { u = new URL(v); } catch { no("bad-content", "The sandbox file's mcp must be the brain's /mcp address."); }
  const local = LOCAL.has(u.hostname);
  if (u.protocol !== "https:" && !(u.protocol === "http:" && local)) no("bad-content", "The sandbox file's mcp must be https (http only to this machine).");
  if (u.username || u.password || u.hash || !u.pathname.endsWith("/mcp")) no("bad-content", "The sandbox file's mcp must be the brain's /mcp address.");
  return u.toString();
}
