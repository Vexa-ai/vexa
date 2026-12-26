/**
 * Mailing a sign-in link, after the request for it has been answered.
 *
 * The answer is the same for every address, and it does not wait for this work, so neither its
 * words nor its time say whether the address may sign in. What happened is only in the log.
 */
import { sendMagicLinkEmail } from "@/lib/email";
import { registrationRefusal } from "@/lib/registration";
import { findUserByEmail } from "@/lib/vexa-admin-api";

const running = new Set<Promise<void>>();

async function deliver(email: string, link: string): Promise<void> {
  const account = await findUserByEmail(email);
  if (!account.success && account.error?.code !== "NOT_FOUND") {
    console.error("Sign-in link not sent, admin-api cannot say who may sign in:", account.error?.message);
    return;
  }
  const refusal = account.success ? null : await registrationRefusal(email);
  if (refusal) {
    console.warn(`Sign-in link not sent: ${refusal.message}`);
    return;
  }
  await sendMagicLinkEmail(email, link);
}

/** Start one delivery and return at once. */
export function startDelivery(email: string, link: string): void {
  const work = deliver(email, link)
    // A relay's refusal can quote the recipient, so its words are not logged: only its code.
    .catch((error: Error & { code?: string; responseCode?: number }) =>
      console.error("Sign-in link not sent:", error.code ?? error.name, error.responseCode ?? ""))
    .finally(() => running.delete(work));
  running.add(work);
}

/** For tests: wait until every delivery that was started has ended. */
export async function _deliveriesDone(): Promise<void> {
  while (running.size) await Promise.all(running);
}
