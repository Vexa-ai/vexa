#!/usr/bin/env node
/**
 * The BRAIN ↔ MEETINGS checker — the mechanism of gate:brain-meetings (P2, P4).
 *
 * brain and the meetings system deploy apart. The brain calls the meetings API as an ordinary
 * client and takes its webhooks as an ordinary hook, so each side holds its own statement of the
 * other: the credential broker's pin file names the paths, and the broker's contract examples carry
 * the hook and an event it kept. This check holds those statements to the contracts the meetings
 * system publishes. It reads committed files only and starts neither system.
 *
 * WHAT IT CHECKS
 *   1. CALLS. Every path that a pin of the meetings host names exists in what the gateway publishes:
 *      api.v1 with that method, or the one WebSocket address of ws.v1 (OpenAPI cannot declare it).
 *      Placeholder names are each side's own, so `{id}` and `{meeting_id}` are the same place.
 *   2. HOOK. The broker's example of a meetings hook fits its own schema, reads the signature and the
 *      timestamp from headers webhook.v1 requires, and takes the event id from a field every
 *      webhook.v1 envelope carries.
 *   3. KEPT EVENTS. Each event in the broker's example page is a webhook.v1 Envelope, event type included.
 *   4. DELIVERIES. Each webhook.v1 golden is one the broker takes: an Envelope as a kept HookEvent, under
 *      the id the hook's spec picks; a MeetingData inside a completed meeting's Envelope, taken the same
 *      way; a SignatureHeaders carrying both headers in the format's shape.
 *
 * WHAT IT DOES NOT SEE
 *   - A pinned `calls` entry is only the sha256 of its declaration. The declaration, with its method
 *     and path, belongs to the package that calls meetings, which is outside this repository. These
 *     calls are counted, less those whose path a `relay` entry repeats.
 *   - The hook the meetings Connection really declares. The pin's `hook` is only the sha256 of that
 *     block, which is outside this repository too. HOOK, KEPT EVENTS and DELIVERIES compare the
 *     broker contract's example, so the declared hook can differ from it while this check is green.
 *   - `LEGACY` in the broker's hook_specs.py: the spec that a hook stored with the scheme word `vexa`
 *     is read as. It is Python source, and this check reads only JSON.
 *   - A `relay` entry names a path and no method. It is held to GET: the relay doors pass a feed, a
 *     file or an answer on to its owner.
 *   - Whether the HMAC is computed over the same bytes. Both contracts say so in prose; the services'
 *     own tests compute it.
 */
import { readdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const DEFAULT_ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");

export const MEETINGS_HOST = "api.cloud.vexa.ai";
export const PINS = "brain/broker/vexa_broker/connection_pins.v1.json";
export const API = "meetings/shared/contracts/api.v1/api.schema.json";
export const WS = "meetings/shared/contracts/ws.v1/ws.schema.json";
export const BROKER = "brain/shared/contracts/credential-broker.v1";
export const WEBHOOK = "meetings/shared/contracts/webhook.v1";
export const HOOK_EXAMPLE = `${BROKER}/golden/HookCreateRequest.vexa-generated.json`;
export const COMPLETED_EXAMPLE = `${WEBHOOK}/golden/Envelope.meeting-completed.json`;
export const EVENTS_EXAMPLE = `${BROKER}/golden/HookEventsResponse.page.json`;

/** What the hook format `sha256-ts` puts in its two headers. */
const SHA256_TS = { signature_header: /^sha256=[0-9a-f]{64}$/, timestamp_header: /^[0-9]+$/ };

const readJson = (root, path) => JSON.parse(readFileSync(join(root, path), "utf8"));
const dotted = (o, path) => path.split(".").reduce((v, k) => v?.[k], o);
const samePlaces = (path) => path.replace(/\{[^}]*\}/g, "{}");
/** The value of a header, whatever its case. */
const header = (headers, name) =>
  Object.entries(headers).find(([k]) => k.toLowerCase() === String(name).toLowerCase())?.[1];

/** Every (method, path) the pin file names on the meetings host. */
export function meetingsCalls(pins) {
  const calls = [];
  for (const [name, pin] of Object.entries(pins.connections)) {
    if (pin.host !== MEETINGS_HOST) continue;
    for (const [call, path] of Object.entries(pin.relay || {})) calls.push({ from: `${name} relay ${call}`, method: "GET", path });
    for (const path of pin.public?.paths || [])
      for (const method of pin.public.methods) calls.push({ from: `${name} public`, method, path });
  }
  return calls;
}

/** How many pinned calls to the meetings host are a hash only: no relay entry gives their path here. */
export function hashedCalls(pins) {
  return Object.values(pins.connections).filter((p) => p.host === MEETINGS_HOST)
    .reduce((n, p) => n + Object.keys(p.calls || {}).filter((call) => !p.relay?.[call]).length, 0);
}

function checkCalls(root, errs) {
  const pins = readJson(root, PINS);
  const calls = meetingsCalls(pins);
  if (!calls.length) errs.push(`${PINS}: no pin names a path on ${MEETINGS_HOST}, so nothing was compared with ${API}`);
  const api = new Map(Object.entries(readJson(root, API).paths).map(([p, item]) => [samePlaces(p), item]));
  const socket = /\((\/[^\s)]*)\)/.exec(readJson(root, WS).title)?.[1];
  if (!socket) errs.push(`${WS}: its title no longer names the WebSocket address in brackets`);
  for (const { from, method, path } of calls) {
    if (method === "GET" && path === socket) continue;
    const item = api.get(samePlaces(path));
    if (!item) errs.push(`${PINS}: ${from} names ${path}, which ${API} does not have`);
    else if (!item[method.toLowerCase()]) errs.push(`${PINS}: ${from} needs ${method} ${path}, and ${API} has that path without ${method}`);
  }
  return { calls: calls.length, hashed: hashedCalls(pins) };
}

/** One `(shape, value) => "" | why not` per contract, by its `$defs`. */
function shapes(schema) {
  // Loaded here, not at the top: gates.mjs imports this file, and a worktree with no node_modules
  // must still be able to run the gates that need none.
  const require = createRequire(import.meta.url);
  const ajv = new (require("ajv/dist/2020.js").default)({ strict: false, allErrors: true });
  require("ajv-formats").default(ajv);
  ajv.addSchema(schema);
  return (shape, value) => {
    const validate = ajv.getSchema(`${schema.$id}#/$defs/${shape}`);
    return validate(value) ? "" : ajv.errorsText(validate.errors, { dataVar: shape });
  };
}

function checkWebhook(root, errs) {
  const webhook = readJson(root, `${WEBHOOK}/webhook.schema.json`);
  const sent = shapes(webhook);
  const taken = shapes(readJson(root, `${BROKER}/credential-broker.schema.json`));

  const hook = readJson(root, HOOK_EXAMPLE);
  const why = taken("HookCreateRequest", hook);
  if (why) { errs.push(`${HOOK_EXAMPLE} does not fit its own schema: ${why}`); return { goldens: 0, events: 0 }; }
  const { spec } = hook;
  if (hook.scheme !== "hmac" || spec.format !== "sha256-ts") {
    errs.push(`${HOOK_EXAMPLE}: scheme ${hook.scheme}, format ${spec.format}; webhook.v1 is signed as hmac, sha256-ts`);
    return { goldens: 0, events: 0 };
  }
  const { SignatureHeaders, Envelope } = webhook.$defs;
  for (const field of Object.keys(SHA256_TS))
    if (!SignatureHeaders.required.some((h) => h.toLowerCase() === spec[field]))
      errs.push(`${HOOK_EXAMPLE}: ${field} is ${spec[field]}, which is not a header webhook.v1 requires (${SignatureHeaders.required.join(", ")})`);
  if (!Envelope.required.includes(spec.id_field))
    errs.push(`${HOOK_EXAMPLE}: id_field is ${spec.id_field}, which is not a field webhook.v1 requires of an Envelope (${Envelope.required.join(", ")})`);

  const { items } = readJson(root, EVENTS_EXAMPLE);
  if (!items?.length) errs.push(`${EVENTS_EXAMPLE} holds no event, so nothing was compared with webhook.v1`);
  for (const item of items || []) {
    const bad = sent("Envelope", item.event);
    if (bad) errs.push(`${EVENTS_EXAMPLE}: event ${item.seq} is not a webhook.v1 Envelope: ${bad}`);
    if (dotted(item.event, spec.id_field) !== item.event_id)
      errs.push(`${EVENTS_EXAMPLE}: event ${item.seq} is kept as ${item.event_id}, which is not its ${spec.id_field}`);
  }

  const goldens = readdirSync(join(root, WEBHOOK, "golden")).filter((n) => n.endsWith(".json")).sort();
  for (const shape of ["Envelope", "SignatureHeaders"])
    if (!goldens.some((n) => n.startsWith(`${shape}.`))) errs.push(`${WEBHOOK}/golden has no ${shape} example`);
  const completed = readJson(root, COMPLETED_EXAMPLE);
  const kept = (event) => taken("HookEvent", { seq: 1, event_id: dotted(event, spec.id_field), received: 0, event });
  for (const name of goldens) {
    const at = `${WEBHOOK}/golden/${name}`;
    const golden = readJson(root, at);
    const shape = name.split(".")[0];
    if (shape === "Envelope") {
      const bad = kept(golden);
      if (bad) errs.push(`${at}: the broker's hook does not take it: ${bad}`);
    } else if (shape === "MeetingData") {
      // Never delivered alone: it is the `data.meeting.data` of a meeting's Envelope.
      const event = { ...completed, data: { ...completed.data, meeting: { ...completed.data?.meeting, data: golden } } };
      const bad = sent("MeetingData", golden) || sent("Envelope", event) || kept(event);
      if (bad) errs.push(`${at}: the broker's hook does not take a completed meeting that carries it: ${bad}`);
    } else if (shape === "SpeakerErasedData") {
      const event = { ...completed, event_type: "transcript.speaker_erased", data: golden };
      const bad = sent(shape, golden) || sent("Envelope", event) || kept(event);
      if (bad) errs.push(`${at}: the broker's hook does not take the event that carries it: ${bad}`);
    } else if (shape === "Waiting") {
      // Never delivered alone: it is the `data.waiting` of a bot.waiting_for_admission Envelope.
      const waiting = readJson(root, `${WEBHOOK}/golden/Envelope.bot-waiting-for-admission.json`);
      const event = { ...waiting, data: { ...waiting.data, waiting: golden } };
      const bad = sent(shape, golden) || sent("Envelope", event) || kept(event);
      if (bad) errs.push(`${at}: the broker's hook does not take the event that carries it: ${bad}`);
    } else if (shape === "SignatureHeaders") {
      for (const [field, format] of Object.entries(SHA256_TS))
        if (!format.test(header(golden, spec[field]) ?? ""))
          errs.push(`${at}: ${spec[field]} (the hook's ${field}) is missing or not in the shape of ${spec.format}`);
    } else if (shape === "MeetingData") {
      // Part of an Envelope's open `data`, which the hook takes as it is: held to the contract alone.
      const bad = sent(shape, golden);
      if (bad) errs.push(`${at}: not a webhook.v1 ${shape}: ${bad}`);
    } else errs.push(`${at}: ${shape} is a shape this check does not compare with the broker's hook`);
  }
  return { goldens: goldens.length, events: items?.length ?? 0 };
}

export function checkBrainMeetings(root = DEFAULT_ROOT) {
  const errs = [];
  return { errs, ...checkCalls(root, errs), ...checkWebhook(root, errs) };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const { errs, ...counts } = checkBrainMeetings();
  for (const e of errs) console.error(`  ✗ ${e}`);
  console.log(JSON.stringify(counts));
  process.exit(errs.length ? 1 : 0);
}
