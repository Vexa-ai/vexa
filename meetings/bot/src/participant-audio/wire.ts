/** participant-audio.v1 on the wire: the bytes of a sound frame, the bot's signature and the receiver's proof. */
import { createHmac, timingSafeEqual } from 'node:crypto';

export const VERSION = 'participant-audio.v1';
const HEADER_BYTES = 16;

/** One sound frame: the 16-byte header, then the samples as 16-bit little-endian. */
export function soundFrame(stream: number, sequence: number, timeMs: number, pcm: Float32Array): Buffer {
  const out = Buffer.allocUnsafe(HEADER_BYTES + pcm.length * 2);
  out.writeUInt8(1, 0);
  out.writeUInt8(1, 1);
  out.writeUInt16BE(stream, 2);
  out.writeUInt32BE(sequence >>> 0, 4);
  out.writeBigUInt64BE(BigInt(Math.max(0, Math.round(timeMs))), 8);
  for (let i = 0; i < pcm.length; i++) {
    out.writeInt16LE(Math.round(Math.max(-1, Math.min(1, pcm[i])) * 32767), HEADER_BYTES + i * 2);
  }
  return out;
}

const hmac = (secret: string, text: string): string => `sha256=${createHmac('sha256', secret).update(text).digest('hex')}`;

export function connectHeaders(secret: string, challenge: string, timestamp: string): Record<string, string> {
  return {
    'X-Vexa-Timestamp': timestamp,
    'X-Vexa-Challenge': challenge,
    'X-Vexa-Signature': hmac(secret, `${timestamp}.${VERSION}.${challenge}`),
  };
}

/** Whether the receiver's first message proves that it holds the secret, for this connection's challenge. */
export function isProof(secret: string, challenge: string, message: string): boolean {
  let proof: unknown;
  try {
    const parsed = JSON.parse(message) as { type?: unknown; proof?: unknown } | null;
    if (parsed?.type !== 'accept') return false;
    proof = parsed.proof;
  } catch { return false; }
  if (typeof proof !== 'string') return false;
  const given = Buffer.from(proof);
  const expected = Buffer.from(hmac(secret, `accept.${challenge}`));
  return given.length === expected.length && timingSafeEqual(given, expected);
}
