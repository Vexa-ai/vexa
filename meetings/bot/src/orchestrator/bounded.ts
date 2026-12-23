/** Wait for `work` at most `ms`; a rejection is swallowed. For steps on the way out, which must never
 *  hold the bot or change why the meeting ended. */
export async function bounded(work: Promise<void>, ms: number): Promise<void> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  await Promise.race([
    work.catch(() => { /* best-effort */ }),
    new Promise<void>((resolve) => { timer = setTimeout(resolve, ms); }),
  ]);
  clearTimeout(timer);
}
