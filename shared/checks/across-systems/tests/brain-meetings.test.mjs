// Tests OF the brain ↔ meetings checker — the instrument gate:brain-meetings trusts.
//
// Each case copies the files the checker reads out of this repository into a temporary tree and
// changes one of them, so it asserts that a change on either side goes red and names both. The
// first case runs against THIS repository: the two sides agree on the tip.
import { test } from "node:test";
import assert from "node:assert/strict";
import { cpSync, mkdtempSync, readFileSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import {
  API, BROKER, COMPLETED_EXAMPLE, EVENTS_EXAMPLE, HOOK_EXAMPLE, PINS, WEBHOOK, WS, checkBrainMeetings, hashedCalls,
  meetingsCalls,
} from "../brain-meetings.mjs";
import { REPO, guardTree } from "../../tests/test-tree.mjs";

guardTree();

const WEBHOOK_SCHEMA = `${WEBHOOK}/webhook.schema.json`;
const MEETING_DATA = `${WEBHOOK}/golden/MeetingData.calendar-meeting.json`;
const SIGNED = `${WEBHOOK}/golden/SignatureHeaders.signed.json`;

/** The checker's errors over a copy of its files in which `edit` changed the JSON at `path`, or wrote it
 *  beside it under the name `as`. */
function errsAfter(path, edit, as) {
  const root = mkdtempSync(join(tmpdir(), "brain-meetings-"));
  try {
    for (const p of [PINS, API, WS, BROKER, WEBHOOK]) cpSync(join(REPO, p), join(root, p), { recursive: true });
    const doc = JSON.parse(readFileSync(join(root, path), "utf8"));
    edit(doc);
    writeFileSync(join(root, as ? join(dirname(path), as) : path), JSON.stringify(doc));
    return checkBrainMeetings(root).errs;
  } finally { rmSync(root, { recursive: true, force: true }); }
}
const relay = (doc) => doc.connections["vexa-meetings"].relay;

test("the tip: the brain's calls and hook agree with the meetings contracts", () => {
  const res = checkBrainMeetings(REPO);
  assert.deepEqual(res.errs, []);
  assert.ok(res.calls > 0 && res.events > 0 && res.goldens > 0, JSON.stringify(res));
});

test("only pins of the meetings host are read, with the methods a public pin lists", () => {
  const pins = { connections: {
    other: { host: "api.example.com", relay: { x: "/x" } },
    meet: { host: "api.cloud.vexa.ai", relay: { live: "/ws" }, public: { methods: ["GET", "HEAD"], paths: ["/meetings"] } },
  } };
  assert.deepEqual(meetingsCalls(pins).map((c) => `${c.method} ${c.path}`), ["GET /ws", "GET /meetings", "HEAD /meetings"]);
});

test("a call pinned by its hash alone is counted, unless a relay entry gives its path", () => {
  const calls = { "transcript.live": "00", "bot.start": "11" };
  assert.equal(hashedCalls({ connections: { meet: { host: "api.cloud.vexa.ai", relay: { "transcript.live": "/ws" }, calls } } }), 1);
  assert.equal(hashedCalls({ connections: { other: { host: "api.example.com", calls } } }), 0);
});

test("a pinned path the API does not have is red", () => {
  const errs = errsAfter(PINS, (d) => { relay(d)["transcript.get"] = "/transcript/{platform}/{native_meeting_id}"; });
  assert.equal(errs.length, 1);
  assert.match(errs[0], /transcript\.get names \/transcript\/.*does not have/);
});

test("a path the API drops, or keeps without the method, is red", () => {
  const path = "/recordings/{recording_id}/media/{media_file_id}/raw";
  assert.match(errsAfter(API, (d) => { delete d.paths[path]; }).join("\n"), /recording\.media names .*does not have/);
  assert.match(errsAfter(API, (d) => { d.paths[path] = { post: d.paths[path].get }; }).join("\n"), /recording\.media needs GET .*without GET/);
});

test("a renamed placeholder is the same path", () => {
  assert.deepEqual(errsAfter(PINS, (d) => { relay(d)["transcript.get"] = "/transcripts/{platform}/{id}"; }), []);
});

test("the live feed is held to the address of ws.v1", () => {
  assert.match(errsAfter(WS, (d) => { d.title = d.title.replace("(/ws)", "(/live)"); }).join("\n"), /transcript\.live names \/ws/);
  assert.match(errsAfter(WS, (d) => { d.title = "ws.v1"; }).join("\n"), /no longer names the WebSocket address/);
});

test("a pin file that names no meetings path is red, not a pass over nothing", () => {
  assert.match(errsAfter(PINS, (d) => { delete d.connections["vexa-meetings"]; }).join("\n"), /nothing was compared/);
});

test("a hook that reads another header, or another id field, is red", () => {
  const signature = errsAfter(HOOK_EXAMPLE, (d) => { d.spec.signature_header = "x-signature"; }).join("\n");
  assert.match(signature, /signature_header is x-signature, which is not a header webhook\.v1 requires/);
  assert.match(signature, /SignatureHeaders\.signed\.json: x-signature .*missing/);
  assert.match(errsAfter(HOOK_EXAMPLE, (d) => { d.spec.id_field = "id"; }).join("\n"), /id_field is id, which is not a field webhook\.v1 requires/);
});

test("signature and timestamp headers swapped are red though both exist", () => {
  const errs = errsAfter(HOOK_EXAMPLE, ({ spec }) => {
    [spec.signature_header, spec.timestamp_header] = [spec.timestamp_header, spec.signature_header];
  });
  assert.equal(errs.length, 2);
  assert.match(errs.join("\n"), /not in the shape of sha256-ts/);
});

test("a hook of another format, or one its own schema refuses, is red", () => {
  assert.match(errsAfter(HOOK_EXAMPLE, (d) => { d.spec.format = "t-v1"; }).join("\n"), /webhook\.v1 is signed as hmac, sha256-ts/);
  assert.match(errsAfter(HOOK_EXAMPLE, (d) => { delete d.label; }).join("\n"), /does not fit its own schema/);
});

test("a kept event with an unknown type, or a field missing from the envelope, is red", () => {
  assert.match(errsAfter(EVENTS_EXAMPLE, (d) => { d.items[0].event.event_type = "meeting.ended"; }).join("\n"), /not a webhook\.v1 Envelope.*event_type/);
  assert.match(errsAfter(EVENTS_EXAMPLE, (d) => { delete d.items[0].event.api_version; }).join("\n"), /not a webhook\.v1 Envelope.*api_version/);
  assert.match(errsAfter(EVENTS_EXAMPLE, (d) => { d.items[0].event_id = "evt_other"; }).join("\n"), /kept as evt_other/);
  assert.match(errsAfter(EVENTS_EXAMPLE, (d) => { d.items = []; }).join("\n"), /holds no event/);
});

test("an event type or a header that webhook.v1 renames is red on the brain's side", () => {
  assert.match(errsAfter(WEBHOOK_SCHEMA, (d) => {
    d.$defs.EventType.enum = d.$defs.EventType.enum.filter((t) => t !== "meeting.completed");
  }).join("\n"), /HookEventsResponse\.page\.json: event 8 is not a webhook\.v1 Envelope/);
  assert.match(errsAfter(WEBHOOK_SCHEMA, (d) => {
    d.$defs.SignatureHeaders.required = ["X-Vexa-Signature", "X-Webhook-Timestamp", "Content-Type"];
  }).join("\n"), /signature_header is x-webhook-signature, which is not a header/);
});

test("a delivery the broker cannot keep is red", () => {
  assert.match(errsAfter(COMPLETED_EXAMPLE, (d) => { delete d.event_id; }).join("\n"), /meeting-completed\.json: the broker's hook does not take it.*event_id/);
  assert.match(errsAfter(COMPLETED_EXAMPLE, (d) => { d.event_id = "e".repeat(256); }).join("\n"), /the broker's hook does not take it/);
  assert.match(errsAfter(SIGNED, (d) => { d["X-Webhook-Signature"] = d["X-Webhook-Signature"].slice(7); }).join("\n"), /x-webhook-signature .*not in the shape/);
});

test("the detail of a meeting is compared inside the delivery that carries it", () => {
  assert.match(errsAfter(MEETING_DATA, (d) => { d.webhook_secret = "x"; }).join("\n"), /calendar-meeting\.json: the broker's hook does not take a completed meeting that carries it/);
  assert.match(errsAfter(COMPLETED_EXAMPLE, (d) => { delete d.event_id; }).join("\n"), /calendar-meeting\.json: the broker's hook does not take a completed meeting/);
});

test("an example of a shape the check does not know is red", () => {
  assert.match(errsAfter(`${WEBHOOK}/golden/Envelope.bot-failed.json`, () => {}, "Other.case.json").join("\n"), /Other is a shape this check does not compare/);
});
