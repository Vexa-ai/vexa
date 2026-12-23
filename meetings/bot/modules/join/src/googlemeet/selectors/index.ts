/**
 * Every Google Meet selector, by where the bot is when it reads it: the lobby, the admission wait,
 * the call. Constants only, no logic.
 *
 * Two selector dialects live here and must not be mixed. Lists read with `page.locator` may use
 * Playwright's engines (`text=`, `:has-text()`); quoted `text="x"` is an exact match, unquoted
 * `text=x` a case-insensitive substring, and `text*=` is no engine at all. Lists sent into the page
 * run through `document.querySelector`, which takes plain CSS only: a Playwright entry there throws
 * on every call. src/shared/tests/selector-validity.test.ts parses every list by its own dialect.
 */
export * from "./lobby";
export * from "./admission";
export * from "./in-call";
export type { BrowserContextButtonMatcher } from "../../shared/leave-click";

// EXECUTION-CONTEXT DECLARATION — consumed by src/shared/tests/selector-validity.test.ts.
// Arrays named here ship into page.evaluate and run through
// document.querySelector, so the gate additionally CSS-parses them: a
// Playwright parse alone would let `:has-text()` — invalid in that context —
// ship green as a dead selector. Entries may be plain CSS strings or
// BrowserContextButtonMatcher objects (`css` field parsed as CSS; `text`
// fields are raw strings, not selectors).
export const browserContextSelectorArrays: string[] = [
  'googleLeaveButtonMatchers',
  'googleLobbyIconGlyphSelectors',
  'googleMicButtonSelectors',
];
