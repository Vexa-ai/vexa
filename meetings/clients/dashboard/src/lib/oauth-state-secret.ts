/**
 * The secret that signs what travels through a provider's sign-in page and back: the `state` of the
 * Google Calendar and Zoom connections, and the bot request sealed beside Zoom's.
 *
 * A connection's own secret comes first, then `NEXTAUTH_SECRET`. The admin key signs nothing: it opens
 * the admin API and is known to other services. Empty means the connection is not configured.
 */
export function googleStateSecret(): string {
  return process.env.GOOGLE_OAUTH_STATE_SECRET || process.env.NEXTAUTH_SECRET || "";
}

export function zoomStateSecret(): string {
  return process.env.ZOOM_OAUTH_STATE_SECRET || process.env.NEXTAUTH_SECRET || "";
}
