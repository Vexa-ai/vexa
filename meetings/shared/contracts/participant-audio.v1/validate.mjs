#!/usr/bin/env node
/** gate:schema for participant-audio.v1: every golden conforms, and the vector's signature, proof and frame recompute. */
import Ajv2020 from "ajv/dist/2020.js";
import { createHmac } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const schema = JSON.parse(readFileSync(join(HERE, "participant-audio.schema.json"), "utf8"));
const ajv = new Ajv2020({ strict: false, allErrors: true });
ajv.addSchema(schema);

const dir = join(HERE, "golden");
const files = readdirSync(dir).filter((n) => n.endsWith(".json"));
let failed = 0;
const report = (name, ok, detail = "") => {
  if (ok) console.log(`  ✓ ${name}`);
  else { console.error(`  ✗ ${name} ${detail}`); failed++; }
};
for (const f of files) {
  const shape = f.split(".")[0];
  const validate = ajv.compile({ $ref: `${schema.$id}#/$defs/${shape}` });
  report(`${f} ≡ ${shape}`, validate(JSON.parse(readFileSync(join(dir, f), "utf8"))), ajv.errorsText(validate.errors));
}

const v = JSON.parse(readFileSync(join(dir, "Vector.connection.json"), "utf8"));
const hmac = (text) => `sha256=${createHmac("sha256", v.secret).update(text).digest("hex")}`;
report("vector signature", v.signature === hmac(`${v.timestamp}.participant-audio.v1.${v.challenge}`));
report("vector proof", v.proof === hmac(`accept.${v.challenge}`));
const frame = Buffer.alloc(16 + v.frame.samples.length * 2);
frame.writeUInt8(1, 0); frame.writeUInt8(1, 1);
frame.writeUInt16BE(v.frame.stream, 2); frame.writeUInt32BE(v.frame.sequence, 4);
frame.writeBigUInt64BE(BigInt(v.frame.time_ms), 8);
v.frame.samples.forEach((s, i) => frame.writeInt16LE(Math.round(Math.max(-1, Math.min(1, s)) * 32767), 16 + i * 2));
report("vector frame", v.frame.hex === frame.toString("hex"));

console.log(failed ? `participant-audio.v1: ${failed} check(s) FAILED` : `participant-audio.v1: ${files.length} goldens conform`);
process.exit(failed ? 1 : 0);
