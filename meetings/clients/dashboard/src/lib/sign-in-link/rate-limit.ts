/**
 * How often a sign-in link may be asked for in 15 minutes: 20 times by one client, 5 times by one client
 * for one email address, and 25 times for one email address by all clients together, so that nobody's
 * mailbox is flooded. A client is one IPv4 address or one IPv6 network (/64).
 *
 * Whoever knows an address can use up the 25. So a browser that signed in to the address before has 5 of
 * its own, which no other client's requests touch.
 *
 * admin-api counts, so all replicas share one limit. While it cannot, this process counts by
 * itself: a store that is down does not close sign-in.
 */
import { createHash } from "node:crypto";
import { isIPv6 } from "node:net";
import { takeRate } from "@/lib/vexa-admin-api";

const WINDOW_SECONDS = 15 * 60;
const PER_CLIENT = 20;
const PER_CLIENT_AND_EMAIL = 5;
const PER_EMAIL = 25;
const PER_KNOWN_BROWSER = 5;
const MAX_KEYS = 50_000;

export type RateVerdict = "ok" | "client-limited" | "email-limited";

const counted = new Map<string, number[]>();

function takeHere(key: string, limit: number, now: number): boolean {
  const recent = (counted.get(key) ?? []).filter((at) => at > now - WINDOW_SECONDS * 1000);
  const allowed = recent.length < limit;
  if (allowed) recent.push(now);
  counted.delete(key); // put back at the end: the first key is the one not seen for longest
  counted.set(key, recent);
  if (counted.size > MAX_KEYS) counted.delete(counted.keys().next().value!);
  return allowed;
}

/** One limit's count. The key is reduced to the characters admin-api takes. */
async function take(bucket: string, subject: string, limit: number, now: number): Promise<boolean> {
  const key = `${bucket}:${subject.replace(/[^A-Za-z0-9._@:+-]/g, "_").slice(0, 200)}`;
  const { data } = await takeRate(key, limit, WINDOW_SECONDS);
  return typeof data?.allowed === "boolean" ? data.allowed : takeHere(key, limit, now);
}

/** One IPv6 client holds a whole /64, so its first four groups name it. */
function networkOf(client: string): string {
  if (!isIPv6(client)) return client;
  const [head, tail] = client.split("::").map((half) => (half ? half.split(":") : []));
  const groups = tail ? [...head, ...Array(8 - head.length - tail.length).fill("0"), ...tail] : head;
  return `${groups.slice(0, 4).join(":")}::`;
}

/** Count one request. `known`: this browser signed in to this address before (`token.ts`). A request over one
 *  limit does not count against the next. */
export async function takeLinkRequest(
  client: string,
  email: string,
  known = false,
  now = Date.now()
): Promise<RateVerdict> {
  if (known) return (await take("link-own", email, PER_KNOWN_BROWSER, now)) ? "ok" : "email-limited";
  const network = networkOf(client);
  if (!(await take("link-ip", network, PER_CLIENT, now))) return "client-limited";
  const pair = createHash("sha256").update(`${network} ${email}`, "utf8").digest("hex");
  if (!(await take("link-pair", pair, PER_CLIENT_AND_EMAIL, now))) return "email-limited";
  return (await take("link-to", email, PER_EMAIL, now)) ? "ok" : "email-limited";
}

/** For tests: forget every count of this process. */
export function _forgetCounts(): void {
  counted.clear();
}
