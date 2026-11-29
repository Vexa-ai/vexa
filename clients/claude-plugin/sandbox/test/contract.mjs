// The contract between vexa-sandbox and the brain's /mcp: what the sandbox relies on, checked against any /mcp.
// The tests run it against the double (test/double.mjs). Run it against a real brain with a sandbox file the main agent wrote:
//   VEXA_SANDBOX_CONTRACT_FILE=/abs/path/x.vexa-sandbox.json node test/contract.mjs
// It reads only that file's test bearer and makes no write: tools/list, whoami, one refused test_account_new, one bad bearer.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { isDeepStrictEqual } from "node:util";
import { rpc, UpstreamError } from "../src/upstream.mjs";
import { readSandbox } from "../src/sandboxfile.mjs";

const DECLARED = JSON.parse(readFileSync(new URL("../src/tools.json", import.meta.url), "utf8")).tools;
const same = (a, b) => isDeepStrictEqual(a, b);

export async function checkContract(sb, { fetchImpl = globalThis.fetch } = {}) {
  const fails = [];
  // C1: every tool the sandbox declares is offered by /mcp to the test person, with the same input schema
  const listed = await rpc(sb, "tools/list", {}, { fetchImpl });
  const by = new Map((listed && listed.tools || []).map((t) => [t.name, t]));
  for (const t of DECLARED) {
    const u = by.get(t.name);
    if (!u) fails.push(`C1 ${t.name}: not offered by /mcp`);
    else if (!same(u.inputSchema, t.inputSchema)) fails.push(`C1 ${t.name}: input schema differs from the sandbox's declaration`);
  }
  // C2: whoami answers the test person as caller, in structuredContent, with a text content
  const who = await rpc(sb, "tools/call", { name: "whoami", arguments: {} }, { fetchImpl });
  if (!who || who.isError || !who.structuredContent || who.structuredContent.caller !== sb.person) fails.push("C2 whoami: caller is not the sandbox's test person");
  if (!who || !Array.isArray(who.content) || !who.content[0] || who.content[0].type !== "text") fails.push("C2 whoami: no text content");
  // C3: a test bearer cannot mint (the core's wall, signin.owner_cred): test_account_new is refused as an isError result
  const mint = await rpc(sb, "tools/call", { name: "test_account_new", arguments: {} }, { fetchImpl });
  if (!mint || mint.isError !== true) fails.push("C3 test_account_new: a test bearer was not refused");
  // C4: a bearer /mcp does not know is answered 401 (the sandbox turns this into «make a new token»)
  try {
    await rpc({ ...sb, token: "vxa.not-a-token-of-this-brain-0000" }, "tools/list", {}, { fetchImpl });
    fails.push("C4 a bad bearer was not refused");
  } catch (e) {
    if (!(e instanceof UpstreamError) || e.status !== 401) fails.push(`C4 a bad bearer: expected 401, got ${e && e.status}`);
  }
  return fails;
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const path = process.env.VEXA_SANDBOX_CONTRACT_FILE;
  if (!path) { console.error("set VEXA_SANDBOX_CONTRACT_FILE to a sandbox file's absolute path"); process.exit(2); }
  const fails = await checkContract(readSandbox(path));
  for (const f of fails) console.error(`✗ ${f}`);
  console.log(fails.length ? `✗ contract: ${fails.length} failure(s)` : "✓ contract: C1-C4 hold");
  process.exit(fails.length ? 1 : 0);
}
