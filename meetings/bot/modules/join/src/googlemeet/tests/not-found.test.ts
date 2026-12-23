/**
 * A dead Google Meet link is a typed `meeting_not_found`, read from Meet's own codes.
 *
 * Run: tsx src/googlemeet/not-found.test.ts
 */
import { JSDOM } from "jsdom";
import { checkForGoogleMeetingNotFound, throwIfGoogleMeetingNotFound, googleMeetingNotFoundSelector } from "../not-found";
import { AdmissionError } from "../../shared/admission";

let failed = 0, passed = 0;
const check = (name: string, ok: boolean, detail = "") => {
  if (ok) { passed++; console.log(`  PASS  ${name}`); } else { failed++; console.log(`  FAIL  ${name} ${detail}`); }
};

// Meet's error screen as it renders for a code with no meeting behind it, cut to its structure.
const screen = (code: string) => `<div data-companion-mode="false" data-startup-code="${code}" data-timeout="60000">
  <h1>Check your meeting code</h1>
  <span>Make sure you entered the correct meeting code in the URL</span>
  <div data-call-ended="true"><button><span>Return to home screen</span></button></div></div>`;

const pageOf = (html: string, url = "https://meet.google.com/aaa-bbbb-ccc?hl=en", visible = true) => {
  const doc = new JSDOM(`<body>${html}</body>`).window.document;
  return {
    url: () => url,
    locator: (sel: string) => ({ first: () => ({ isVisible: async () => visible && !!doc.querySelector(sel) }) }),
  } as any;
};

(async () => {
  check("the not-found screen is recognised", !!(await checkForGoogleMeetingNotFound(pageOf(screen("217")))));
  check("… in any language (structure only)", !!(await checkForGoogleMeetingNotFound(pageOf('<div data-startup-code="217"><h1>Vérifiez le code</h1></div>'))));
  check("another start-up code is not a dead link", (await checkForGoogleMeetingNotFound(pageOf(screen("200")))) === null);
  check("a hidden not-found screen is not evidence", (await checkForGoogleMeetingNotFound(pageOf(screen("217"), undefined, false))) === null);
  check("a normal lobby is not a dead link", (await checkForGoogleMeetingNotFound(pageOf('<input aria-label="Your name"><button>Ask to join</button>'))) === null);
  check("a malformed code's redirect is recognised", !!(await checkForGoogleMeetingNotFound(pageOf("", "https://meet.google.com/_meet/whoops?sc=232&alias=abc"))));
  check("the error page with another code is not", (await checkForGoogleMeetingNotFound(pageOf("", "https://meet.google.com/_meet/whoops?sc=100"))) === null);
  check("the same path on another host is not", (await checkForGoogleMeetingNotFound(pageOf("", "https://meet.google.com.example.com/_meet/whoops?sc=232"))) === null);
  check("an unreadable page is not evidence", (await checkForGoogleMeetingNotFound({ url: () => { throw new Error("closed"); }, locator: () => { throw new Error("closed"); } } as any)) === null);

  const err = await throwIfGoogleMeetingNotFound(pageOf(screen("217")), "https://meet.google.com/aaa-bbbb-ccc?authuser=someone%40example.com", "test").catch((e) => e);
  check("typed: AdmissionError(meeting_not_found)", err instanceof AdmissionError && err.outcome === "meeting_not_found", String(err));
  check("the message names the meeting and no account", /aaa-bbbb-ccc/.test(err.message) && !/someone/.test(err.message), err.message);
  check("the selector keys on Meet's code, not on its wording", googleMeetingNotFoundSelector === '[data-startup-code="217"]');

  console.log(`\n=== summary: ${passed} passed, ${failed} failed ===`);
  if (failed) process.exit(1);
})();
