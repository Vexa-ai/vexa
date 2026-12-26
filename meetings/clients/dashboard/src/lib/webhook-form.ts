// What of a stored webhook the page's form shows: its address and its events, never the secret.

export interface StoredWebhook {
  endpoint_url?: string | null;
  events?: Record<string, boolean> | null;
}

/**
 * The stored address and events as one comparable value, or null when nothing is stored.
 * The form takes them again only when this value changes, so an answer that changes only the
 * secret (a rotation) leaves what the person is typing as it is.
 */
export function storedDestinationKey(config: StoredWebhook | null | undefined): string | null {
  if (!config) return null;
  const events = config.events ?? {};
  const sorted = Object.keys(events).sort().map((k) => [k, events[k] === true]);
  return JSON.stringify([config.endpoint_url ?? "", sorted]);
}
