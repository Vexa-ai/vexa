#!/usr/bin/env node
/**
 * patch-playwright-bindings.mjs
 *
 * Ensures Playwright re-registers CDP `Runtime.addBinding({ name: '__playwright__binding__' })`
 * across cross-document / RenderDocument navigations in newer Chromium builds (e.g. CloakBrowser 158+).
 *
 * Why this exists:
 *   Vexa calls `context.exposeFunction('logBot', ...)` on `about:blank` BEFORE `page.goto(meetingUrl)`.
 *   Playwright's `exposePlaywrightBindingIfNeeded()` sends `Runtime.addBinding` only ONCE per
 *   BrowserContext. When Chromium 158 swaps documents/renderers (`RenderDocument`) on navigation,
 *   `globalThis.__playwright__binding__` disappears, breaking `page.exposeFunction(...)` in
 *   `capture-bridge.ts` with:
 *     `TypeError: this._global[this._globalBindingName] is not a function`
 *
 * Version-agnostic:
 *   Resolves `playwright-core` dynamically from `@vexa/remote-browser` (no hardcoded version path)
 *   and is idempotent via the `cloakbrowser-binding-fix` marker.
 */
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const MARKER = "/* cloakbrowser-binding-fix */";
const REMOTE_BROWSER_PKG =
  process.env.VEXA_REMOTE_BROWSER_PKG ||
  "/app/core/meetings/modules/remote-browser/package.json";

const remoteReq = createRequire(REMOTE_BROWSER_PKG);
const playwrightPkgPath = remoteReq.resolve("playwright/package.json");
const pwReq = createRequire(playwrightPkgPath);
const pwPkgPath = pwReq.resolve("playwright-core/package.json");
const pwPkg = JSON.parse(fs.readFileSync(pwPkgPath, "utf8"));
const pwRoot = path.dirname(pwPkgPath);

console.log(`[cloakbrowser] Resolving playwright-core@${pwPkg.version} at ${pwRoot}`);

// 1. Patch lib/server/chromium/crPage.js: re-send Runtime.addBinding on new main-world contexts.
const crPagePath = path.join(pwRoot, "lib/server/chromium/crPage.js");
let crPage = fs.readFileSync(crPagePath, "utf8");

if (crPage.includes(MARKER)) {
  console.log("[cloakbrowser] crPage.js already patched (skipping)");
} else {
  const crPattern =
    /(^[ \t]*)if\s*\(worldName\)\s*\n\1[ \t]*frame\._contextCreated\(worldName,\s*context\);/m;
  const match = crPage.match(crPattern);
  if (!match) {
    throw new Error(
      `[cloakbrowser] Could not locate _onExecutionContextCreated hook in ${crPagePath} ` +
        `(playwright-core@${pwPkg.version}). Inspect _onExecutionContextCreated() and ` +
        `update patch-playwright-bindings.mjs — see core/meetings/services/bot/cloakbrowser/README.md.`
    );
  }
  const indent = match[1];
  const injection =
    `${indent}${MARKER}\n` +
    `${indent}if (worldName === "main" && this._crPage._browserContext.needsPlaywrightBinding())\n` +
    `${indent}  this._client._sendMayFail("Runtime.addBinding", { name: import_page.PageBinding.kBindingName });\n` +
    match[0];
  crPage = crPage.replace(crPattern, injection);
  fs.writeFileSync(crPagePath, crPage);
  console.log(`[cloakbrowser] Patched ${crPagePath}`);
}

// 2. Patch lib/server/page.js: always call delegate.exposePlaywrightBinding() in exposeBinding().
const pagePath = path.join(pwRoot, "lib/server/page.js");
let pageJs = fs.readFileSync(pagePath, "utf8");

if (pageJs.includes(MARKER)) {
  console.log("[cloakbrowser] page.js already patched (skipping)");
} else {
  // Matches both `await progress.race(this.browserContext.exposePlaywrightBindingIfNeeded());`
  // and potential future non-progress-wrapped calls `await this.browserContext.exposePlaywrightBindingIfNeeded();`
  const pagePattern =
    /(^[ \t]*)await\s+(progress\.race\()?this\.browserContext\.exposePlaywrightBindingIfNeeded\(\)\)?;/m;
  const match = pageJs.match(pagePattern);
  if (!match) {
    throw new Error(
      `[cloakbrowser] Could not locate exposePlaywrightBindingIfNeeded() in ${pagePath} ` +
        `(playwright-core@${pwPkg.version}). Inspect Page.exposeBinding() and ` +
        `update patch-playwright-bindings.mjs — see core/meetings/services/bot/cloakbrowser/README.md.`
    );
  }
  const indent = match[1];
  const usesProgress = Boolean(match[2]);
  const call = usesProgress
    ? `await progress.race(this.delegate.exposePlaywrightBinding());`
    : `await this.delegate.exposePlaywrightBinding();`;
  const injection = `${match[0]}\n${indent}${MARKER}\n${indent}${call}`;
  pageJs = pageJs.replace(pagePattern, injection);
  fs.writeFileSync(pagePath, pageJs);
  console.log(`[cloakbrowser] Patched ${pagePath}`);
}
