/** A sine wave as the SDK delivers audio: 16-bit little-endian mono. */
export function pcm(rate: number, hz: number, seconds = 0.2): Uint8Array {
  const bytes = new Uint8Array(Math.round(rate * seconds) * 2);
  const view = new DataView(bytes.buffer);
  for (let i = 0; i < bytes.length / 2; i++) {
    view.setInt16(i * 2, Math.round(20000 * Math.sin((2 * Math.PI * hz * i) / rate)), true);
  }
  return bytes;
}
