/**
 * One line per Teams meeting that says whether the bot could hear: when a sound stream first came, how it was coded,
 * how many people the page showed, whether the bot entered a second time, and why it left.
 *
 * Counts, times and fixed words only: no name, no spoken word, no address.
 */
import type { CompletionReason } from '../config/index.js';
import type { RemoteAudioActivitySnapshot } from '../orchestrator/aloneness/activity-tap.js';
import { whyNotTriggered, type SecondEntryReport } from '../join/second-entry.js';

const VERDICTS = ['decoding', 'proprietary-codec', 'no-samples', 'no-inbound-audio'];
const count = (v: unknown): number | undefined => (typeof v === 'number' && Number.isFinite(v) ? v : undefined);

/** What the codec watch last said of one page. */
export interface CodecSeen { codec: string; configs_seen?: number; configs_rewritten?: number }

/** The codec watch's observation, or undefined for any other. */
export function codecSeen(source: string, observation: unknown): CodecSeen | undefined {
  const o = observation as { verdict?: unknown; guard?: { configsSeen?: unknown; configsRewritten?: unknown } } | null;
  if (source !== 'teams-codec' || typeof o !== 'object' || !VERDICTS.includes(String(o?.verdict))) return undefined;
  return { codec: String(o!.verdict), configs_seen: count(o!.guard?.configsSeen), configs_rewritten: count(o!.guard?.configsRewritten) };
}

/** Why the bot left; a leave for being alone is split by what it had heard. */
export function whyLeft(reason: CompletionReason | undefined, s: RemoteAudioActivitySnapshot): string {
  if (reason !== 'left_alone') return reason ?? 'unknown';
  if (s.firstTrackAt === undefined && s.streamsPresentAt === undefined) return 'alone, no stream';
  if (s.firstRemoteAudioAt === undefined) return 'alone, stream silent';
  return s.rosterEmptySince !== undefined ? 'alone, people gone' : 'alone, silence';
}

export function hearingLine(o: {
  snapshot: RemoteAudioActivitySnapshot;
  reason?: CompletionReason;
  image: string;
  /** One for each page the bot listened on. */
  pages: Array<CodecSeen | undefined>;
  secondEntry?: SecondEntryReport;
  /** The bot may enter a second time at all: not switched off, and a guest. */
  mayEnterAgain?: boolean;
}): string {
  const s = o.snapshot;
  const since = (at: number | undefined): number | 'never' =>
    (at === undefined ? 'never' : Math.max(0, at - (s.firstReadyAt ?? at)));
  return `teams-hearing ${JSON.stringify({
    first_stream_ms: since(s.firstTrackAt),
    first_sound_ms: since(s.firstRemoteAudioAt),
    pages: o.pages.map((p) => p ?? { codec: 'unknown' }),
    most_others: s.mostOthers ?? null,
    second_entry: o.secondEntry ?? (o.mayEnterAgain ? whyNotTriggered(s) : undefined) ?? null,
    left: whyLeft(o.reason, s),
    image: o.image,
  })}`;
}
