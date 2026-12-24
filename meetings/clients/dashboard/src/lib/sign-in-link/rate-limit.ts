/**
 * How often a sign-in link may be asked for: 20 times per client address and 5 times per email
 * address in 15 minutes.
 *
 * admin-api counts, so all replicas share one limit. While it cannot, this process counts by
 * itself: a store that is down does not close sign-in.
 */
import { takeRate } from "@/lib/vexa-admin-api";

const WINDOW_SECONDS = 15 * 60;
const PER_CLIENT = 20;
const PER_EMAIL = 5;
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

/** Count one request. One over the client's limit does not count against the email address. */
export async function takeLinkRequest(client: string, email: string, now = Date.now()): Promise<RateVerdict> {
  if (!(await take("link-ip", client, PER_CLIENT, now))) return "client-limited";
  return (await take("link-to", email, PER_EMAIL, now)) ? "ok" : "email-limited";
}

/** For tests: forget every count of this process. */
export function _forgetCounts(): void {
  counted.clear();
}
