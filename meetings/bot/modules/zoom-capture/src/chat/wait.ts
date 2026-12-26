export const sleep = (ms: number): Promise<void> => new Promise((r) => { setTimeout(r, ms); });

/** Ask until the answer is yes, for at most `ms`. Resolves the last answer. */
export async function until(asked: () => boolean, ms: number): Promise<boolean> {
  const end = Date.now() + ms;
  for (;;) {
    if (asked()) return true;
    const left = end - Date.now();
    if (left <= 0) return false;
    await sleep(Math.min(100, left));
  }
}
