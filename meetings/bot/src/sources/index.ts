/**
 * The official sources this image can use: the one place that knows them all. Each has a folder of its own here.
 *
 * A launch that names a source gets that source or a plain failure. It never becomes a browser bot instead: whoever
 * asked for the official way must not find a guest in the meeting.
 */
import type { Invocation, OfficialSource } from '../config/index.js';
import { jitsiBridge } from './jitsi-bridge/index.js';
import type { MeetingBackend, SourceSound } from './port.js';
import { unavailableSource } from './unavailable.js';

/** An official source says how its sound comes. */
export type SourceBackend = MeetingBackend & { sound: SourceSound };

/** Makes the backend of one source. MUST NOT throw: a bad grant is a join failure (`unavailableSource`). */
export type SourceFactory = (inv: Invocation, source: OfficialSource) => SourceBackend;

export const SOURCES: Readonly<Record<string, SourceFactory>> = {
  jitsi_bridge: jitsiBridge,
};

export function sourceBackend(
  inv: Invocation, source: OfficialSource, sources: Readonly<Record<string, SourceFactory>> = SOURCES,
): SourceBackend {
  const make = Object.hasOwn(sources, source.kind) ? sources[source.kind] : undefined;
  return make ? make(inv, source) : unavailableSource(source.kind, 'source_not_in_this_image');
}
