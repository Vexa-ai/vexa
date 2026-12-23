#!/usr/bin/env node
/**
 * gate:schema for api.v1 — the PUBLIC surface.
 *
 * `api.schema.json` is the OpenAPI 3.1 document captured from main's api-gateway (title
 * "Vexa API Gateway", version 1.5.0) and extended additively since, each extension re-sealed in
 * `meetings/shared/checks/seals/contracts.json`. This validator pins that identity + the core paths every
 * consumer depends on, and checks each golden `<Shape>.<case>.json` against the sealed
 * `#/components/schemas/<Shape>`. A breaking change is api.v2, not an edit here.
 */
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import { readdirSync, readFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const oas = JSON.parse(readFileSync(join(HERE, "api.schema.json"), "utf8"));
let failed = 0;
const check = (name, cond) => { console.log(`  ${cond ? "✓" : "✗"} ${name}`); if (!cond) failed++; };

// ── 1) IDENTITY — this must be main's api-gateway, unchanged ──────────────────
check(`openapi 3.1.x (got ${oas.openapi})`, /^3\.1\./.test(oas.openapi || ""));
check(`info.title == "Vexa API Gateway" (got "${oas.info?.title}")`, oas.info?.title === "Vexa API Gateway");
check(`info.version == "1.5.0" (got "${oas.info?.version}")`, oas.info?.version === "1.5.0");

// ── 2) CORE PATHS — the surface the eval, dashboard, bot + meeting-api depend on ──
const CORE = [
  ["/bots", "get"], ["/bots", "post"], ["/bots/status", "get"],
  ["/bots/{platform}/{native_meeting_id}", "delete"],
  ["/bots/{platform}/{native_meeting_id}/config", "put"],
  ["/bots/{platform}/{native_meeting_id}/speak", "post"],
  ["/bots/{platform}/{native_meeting_id}/speak", "delete"],
  ["/transcripts/{platform}/{native_meeting_id}", "get"],
  ["/recordings", "get"], ["/recordings/{recording_id}", "get"],
  ["/recordings/{recording_id}", "delete"],
  ["/meetings", "get"],
];
for (const [p, m] of CORE) check(`${m.toUpperCase()} ${p}`, !!oas.paths?.[p]?.[m]);

// ── 3) SECURITY — every referenced scheme resolves to components.securitySchemes ──
{
  const defined = new Set(Object.keys(oas.components?.securitySchemes ?? {}));
  const dangling = [];
  let refs = 0;
  const scan = (reqs, where) => {
    for (const req of reqs ?? []) for (const scheme of Object.keys(req)) {
      refs++;
      if (!defined.has(scheme)) dangling.push(`${where} -> ${scheme}`);
    }
  };
  scan(oas.security, "(top-level)");
  for (const [p, item] of Object.entries(oas.paths ?? {}))
    for (const [m, op] of Object.entries(item ?? {}))
      if (op && typeof op === "object") scan(op.security, `${m.toUpperCase()} ${p}`);
  const first = dangling.slice(0, 5).join(", ");
  check(
    `security refs resolve (${refs} ref(s), defined: [${[...defined].join(", ")}])` +
    (dangling.length ? ` — ${dangling.length} dangling: ${first}${dangling.length > 5 ? ", …" : ""}` : ""),
    dangling.length === 0,
  );
}

// ── 4) GOLDENS — example messages conform to the frozen component schemas ─────
const ajv = new Ajv2020({ strict: false, allErrors: true });
addFormats(ajv);
const BASE = "https://vexa.ai/contracts/api.v1";
ajv.addSchema(oas, BASE);   // internal "#/components/schemas/X" refs resolve against BASE
const dir = join(HERE, "golden");
for (const f of readdirSync(dir).filter((n) => n.endsWith(".json"))) {
  const shape = f.split(".")[0];
  const validate = ajv.getSchema(`${BASE}#/components/schemas/${shape}`);
  if (!validate) { check(`golden ${f} → schema ${shape} exists`, false); continue; }
  const data = JSON.parse(readFileSync(join(dir, f), "utf8"));
  check(`golden ${f} ≡ ${shape}${validate(data) ? "" : " — " + ajv.errorsText(validate.errors)}`, validate(data));
}

// ── 5) THE DELETION STAMP — a reshape of data.artifact_deletion must fail here, not in a reader ──
// agent-api and the terminal both decide "this transcript was deleted" from this one field; they read
// it by the name and states written here (and their tests read these goldens).
{
  const meeting = ajv.getSchema(`${BASE}#/components/schemas/MeetingResponse`);
  const base = JSON.parse(readFileSync(join(dir, "MeetingResponse.deleted.json"), "utf8"));
  for (const [why, stamp] of [["an unknown state", { state: "gone" }], ["no state", { scope: "x" }],
                              ["a stamp that is not an object", true]]) {
    const body = { ...base, data: { ...base.data, artifact_deletion: stamp } };
    check(`MeetingResponse refuses data.artifact_deletion with ${why}`, !meeting(body));
  }
}

// ── 6) TRANSCRIBE — replacing and putting back are one or the other ──
{
  const request = ajv.getSchema(`${BASE}#/components/schemas/TranscribeRequest`);
  check("TranscribeRequest refuses replace together with restore", !request({ replace: true, restore: true }));
  check("TranscribeRequest accepts an empty body", request({}));
}

console.log(failed ? `\napi.v1: ${failed} check(s) FAILED` : `\napi.v1: all checks pass`);
process.exit(failed ? 1 : 0);
