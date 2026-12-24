/**
 * Open the live socket. A browser's WebSocket cannot set a header, so the key goes into the list of
 * subprotocols, where the gateway reads it (ws.v1 § Connect). It is never in the address, so no log of a
 * proxy holds it. The gateway answers "vexa.v1".
 */
export function openLiveSocket(url: string, key: string | null | undefined): WebSocket {
  return key ? new WebSocket(url, ["vexa.v1", `vexa.key.${key}`]) : new WebSocket(url);
}
