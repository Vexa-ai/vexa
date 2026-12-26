/**
 * The meeting-page navigation retry (shared/navigation.ts), driven with a fake page.
 *
 * Run: npx tsx src/shared/tests/navigation.test.ts
 */
import { gotoMeetingPage, networkErrorCode, NAVIGATION_NETWORK_ERROR } from "../navigation";
import { AdmissionError } from "../admission";

let passed = 0, failed = 0;
const check = (name: string, ok: boolean, detail = "") => {
  if (ok) { console.log(`  PASS  ${name}`); passed++; } else { console.log(`  FAIL  ${name} ${detail}`); failed++; }
};

const URL_ = "https://meet.google.com/aaa-bbbb-ccc?hl=en&pwd=fake-passcode";
const dns = () => new Error(`page.goto: net::ERR_NAME_NOT_RESOLVED at ${URL_}\nCall log:\n  - navigating to "${URL_}"`);

const run = async (errors: unknown[]) => {
  let calls = 0;
  const waits: number[] = [];
  const page: any = { goto: async () => { calls++; const e = errors.shift(); if (e !== undefined) throw e; return null; } };
  const err: any = await gotoMeetingPage(page, URL_, {}, [2000, 5000, 10000], async (ms) => { waits.push(ms); }).then(() => null, (e) => e);
  return { calls, waits, err };
};

(async () => {
  check("a refused connection is a network error", networkErrorCode(new Error("net::ERR_CONNECTION_REFUSED at x")) === "net::ERR_CONNECTION_REFUSED");
  check("a socket that lost its connection is a network error", networkErrorCode(new Error("page.goto: net::ERR_SOCKET_NOT_CONNECTED at x")) === "net::ERR_SOCKET_NOT_CONNECTED");
  check("a Playwright timeout is not", networkErrorCode(new Error("page.goto: Timeout 30000ms exceeded.")) === null);
  check("a navigation the bot's own policy blocked is not", networkErrorCode(new Error("net::ERR_BLOCKED_BY_CLIENT at x")) === null);

  const clean = await run([]);
  check("a page that loads is loaded once", clean.calls === 1 && clean.err === null);

  const second = await run([dns(), dns()]);
  check("two failed lookups, then the page", second.calls === 3 && second.err === null && second.waits.join() === "2000,5000", JSON.stringify(second));

  const socket = await run([new Error(`page.goto: net::ERR_SOCKET_NOT_CONNECTED at ${URL_}`)]);
  check("a socket that lost its connection, then the page", socket.calls === 2 && socket.err === null, JSON.stringify(socket));

  const all = await run([dns(), dns(), dns(), dns()]);
  check("every try fails: 4 navigations, then a typed join_failure",
    all.calls === 4 && all.err instanceof AdmissionError && all.err.outcome === "join_failure", String(all.err));
  check("its reason names the code and no URL",
    all.err.message.startsWith(`${NAVIGATION_NETWORK_ERROR}: net::ERR_NAME_NOT_RESOLVED on 4 of 4`) && !/meet\.google|fake-passcode/.test(all.err.message), all.err.message);

  const timeout = await run([new Error(`page.goto: Timeout 60000ms exceeded.\n  - navigating to "${URL_}"`)]);
  check("a timeout is not tried again and is rethrown redacted",
    timeout.calls === 1 && /Timeout/.test(timeout.err.message) && !/fake-passcode/.test(timeout.err.message), String(timeout.err));

  console.log(`\n=== summary: ${passed} passed, ${failed} failed ===`);
  if (failed) process.exit(1);
})();
