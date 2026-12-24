/** The source `jitsi_bridge`: a self-hosted Jitsi's own videobridge sends each participant's sound. README beside it. */
import { createRedisAudioStreamReader, redisStreamClientFrom } from '../../adapters/voice-note-redis.js';
import type { Invocation, OfficialSource } from '../../config/index.js';
import type { MeetingBackend, SourceSound } from '../port.js';
import { unavailableSource } from '../unavailable.js';
import { createJitsiBridge } from './bridge.js';
import { createOpusDecoders } from './opus.js';

/** How long to wait for the bridge when the launch does not say. */
const DEFAULT_WAIT_MS = 600_000;

export function jitsiBridge(inv: Invocation, source: OfficialSource): MeetingBackend & { sound: SourceSound } {
  const stream = source.grant?.stream;
  if (typeof stream !== 'string' || !stream || !inv.redisUrl) return unavailableSource(source.kind, 'grant_missing');
  const client = redisStreamClientFrom(inv.redisUrl);
  return createJitsiBridge({
    name: source.kind,
    reader: createRedisAudioStreamReader({ client, key: stream }),
    close: () => client.quit(),
    decoders: createOpusDecoders(),
    waitMs: inv.automaticLeave?.waitingRoomTimeout ?? DEFAULT_WAIT_MS,
  });
}
