#!/usr/bin/env node
// The version this tree builds has ONE source: the VERSION file at the repository root.
// Every other surface that names the current version is derived from it:
//   node shared/checks/release/version.mjs              check every surface equals VERSION (exit 1 if not)
//   node shared/checks/release/version.mjs set 0.13.4   write that version to VERSION and every surface
// gate:docs-version and gate:product-version run the check, so a surface left behind at a release cut
// reds CI. gate:product-version (shared/checks/release/product-version.mjs) also fails a version written
// somewhere this list does not name.
//
// Not listed here on purpose: the "minimum version" statements in contracts and docs ("a bot older
// than v0.13.2 …") are facts about when something changed, and LEGACY_DUAL_PUSH_ENDS_AFTER in
// image-names.mjs names the one release that renames the images. Neither follows the line's version.
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { whereIs } from "../tree/service-layouts.mjs";

const ROOT_DEFAULT = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
export const VERSION_FILE = "VERSION";

// The Python projects. uv reads `version` from pyproject.toml only; reading another file is a build
// backend's feature, and these projects have none, but for the shared library. So each
// states the number, and its uv.lock repeats it in the project's own entry.
// brain/broker is not here: its files are sealed (brain/broker.seal.json), so a release
// must not rewrite them.
export const PYTHON_PROJECTS = [
  "meetings/clients/python",
  "core/agent",
  "core/agent/services/agent-api",
  "core/agent/services/credential-broker",
  "core/crm",
  "core/flows",
  "meetings/gateway/tests/conformance",
  "meetings/gateway",
  "meetings/clients/mcp",
  "meetings/discord-bot",
  "meetings/identity",
  "meetings/identity/identity-core",
  "meetings/meeting-api",
  "meetings/transcription",
  "meetings/runtime",
  "meetings/shared/library",
  "core/seam/meeting-status-ws",
  "core/seam/webhook-signing",
  "core/signals",
  "meetings/shared/deploy/compose/tests",
  "deploy/dogfood/rehearse",
  "meetings/shared/deploy/lite",
  "meetings/shared/deploy/storage",
];

// The module a service reads its reported version from. An image carries the service's own source and
// not the repository root, so each service has a copy, byte-identical to the others (shared/checks/parity.json).
export const SERVICE_MODULES = [
  "core/agent/shared/release_version.py",
  "core/crm/src/crm/release_version.py",
  "core/flows/src/flows_integrations/release_version.py",
  "meetings/meeting-api/vexa_meeting_api/release_version.py",
  "meetings/transcription/src/transcription/release_version.py",
  "meetings/runtime/src/runtime_kernel/release_version.py",
].map((file) => whereIs(file, ROOT_DEFAULT));

// Each surface: the file, and a pattern whose group 1 is the version. npm and pnpm read a package's
// version from package.json only, and Helm a chart's from Chart.yaml only, so those state it too.
export const SURFACES = [
  { file: "package.json", re: /^  "version": "([^"]+)",$/m },
  { file: "server.json", re: /^  "version": "([^"]+)",$/m },
  { file: "meetings/shared/deploy/compose/.env.example", re: /^IMAGE_TAG=v(\S+)$/m },
  { file: "meetings/shared/deploy/helm/charts/vexa/Chart.yaml", re: /^version:\s*(\S+)$/m },
  { file: "meetings/shared/deploy/helm/charts/vexa/Chart.yaml", re: /^appVersion:\s*"([^"]+)"$/m },
  { file: "shared/docs/docs/changelog.mdx", re: /docs-reflects:\s*([0-9A-Za-z.\-]+)/ },
  { file: "shared/docs/docs/changelog.mdx", re: /These docs reflect Vexa `v([^`]+)`/ },
  { file: "shared/docs/docs/configuration.mdx", re: /\| `IMAGE_TAG` \| the release, e\.g\. `v([^`]+)`/ },
  ...PYTHON_PROJECTS.flatMap((dir) => [
    { file: `${dir}/pyproject.toml`, re: /^version = "([^"]+)"$/m },
    { file: `${dir}/uv.lock`, re: /^version = "([^"]+)"\nsource = \{ (?:virtual|editable) = "\." \}$/m },
  ]),
  ...SERVICE_MODULES.map((file) => ({ file, re: /^VERSION = "([^"]+)"$/m })),
];

const SEMVER = /^\d+\.\d+\.\d+(-[0-9A-Za-z.\-]+)?$/;

export function sourceVersion(root = ROOT_DEFAULT) {
  const version = readFileSync(join(root, VERSION_FILE), "utf8").trim();
  if (!SEMVER.test(version)) throw new Error(`${VERSION_FILE} does not hold a version: ${version}`);
  return version;
}

// Returns [{file, found, want}] for every surface that disagrees with VERSION (empty = all agree).
export function checkVersions(root = ROOT_DEFAULT) {
  const want = sourceVersion(root);
  const bad = [];
  for (const s of SURFACES) {
    let text;
    try { text = readFileSync(join(root, s.file), "utf8"); } catch { bad.push({ file: s.file, found: "(file missing)", want }); continue; }
    const found = s.re.exec(text)?.[1];
    if (found !== want) bad.push({ file: s.file, found: found ?? "(pattern not found)", want });
  }
  return bad;
}

export function setVersion(version, root = ROOT_DEFAULT) {
  if (!SEMVER.test(version)) throw new Error(`not a version: ${version}`);
  for (const s of SURFACES) {
    const p = join(root, s.file);
    const text = readFileSync(p, "utf8");
    if (!s.re.test(text)) throw new Error(`${s.file}: version pattern not found`);
    writeFileSync(p, text.replace(s.re, (match, old) => match.replace(old, () => version)));
  }
  writeFileSync(join(root, VERSION_FILE), `${version}\n`);
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const [cmd, v] = process.argv.slice(2);
  if (cmd === "set") { setVersion(v); console.log(`version set to ${v} in ${VERSION_FILE} and on ${SURFACES.length} surfaces`); }
  const bad = checkVersions();
  for (const b of bad) console.error(`  ✗ ${b.file}: ${b.found} (${VERSION_FILE} says ${b.want})`);
  if (bad.length) process.exit(1);
  console.log(`  ✓ every version surface reads ${sourceVersion()} (${VERSION_FILE})`);
}
