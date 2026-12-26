/**
 * Which stream a captured frame belongs to. No network and no clock: frames in, messages and stream numbers out.
 *
 * Zoom: a track is one person for the whole meeting, so a stream is a track, and its inferred name may come or change
 * later. Google Meet: a track changes speakers, so a stream is a displayed name. A frame that no single name can be
 * given goes to its track's unattributed stream, never to a guessed person. A source that gives each person a key of its
 * own needs none of this: the stream is the key.
 */
import type { Frame, RefusalGate } from '../refusal/gate.js';
import type { NameSource, StreamClosed, StreamNamed, StreamOpened } from './messages.js';

/** While a name's sound comes on one Meet track, a second track claiming that name is somebody else. */
const NAME_HELD_MS = 600;

/** What of a frame decides its stream. */
export type Placeable = Pick<Frame, 'channel' | 'name' | 'nameSource' | 'key' | 'tsMs'>;

interface Stream {
  /** The platform's own key of the person, when it gives one. */
  key?: string;
  opened: StreamOpened;
  channel: number;
  sequence: number;
  lastMs: number;
}

export interface Placed {
  stream: number;
  sequence: number;
  /** What the receiver must be told before this frame. */
  news: Array<StreamOpened | StreamNamed>;
}

export class ParticipantStreams {
  private readonly streams = new Map<string, Stream>();
  private numbers = 0;
  private people = 0;

  /** `rotating`: the platform's tracks change speakers (Google Meet). */
  constructor(private readonly rotating: boolean) {}

  place(frame: Placeable): Placed {
    if (frame.key !== undefined) return this.placeSteady(`key:${frame.key}`, frame);
    return this.rotating ? this.placeByName(frame) : this.placeSteady(`track:${frame.channel}`, frame);
  }

  /** The streams as they stand, to state again to a receiver that connects anew. */
  open(): StreamOpened[] {
    return [...this.streams.values()].map((s) => s.opened);
  }

  /** Somebody may not be sent any more: end every stream whose sound has to go. */
  closeOut(gate: Pick<RefusalGate, 'isOut' | 'closedFor'>, nowMs: number): StreamClosed[] {
    const closed: StreamClosed[] = [];
    // Where the notice could not be posted no sound ever passed, so there is no stream to close for that.
    const reason = gate.closedFor === 'permission_withdrawn' ? 'permission_withdrawn' : 'participant_refused';
    for (const [id, s] of this.streams) {
      const who = { key: s.key, name: s.opened.name ?? undefined };
      // On rotating tracks a named stream is the person, not the track that happened to carry them last.
      if (!gate.isOut(this.rotating && who.name ? who : { ...who, channel: s.channel })) continue;
      this.streams.delete(id);
      closed.push({ type: 'stream_closed', stream: s.opened.stream, reason, at_ms: nowMs });
    }
    return closed;
  }

  /** The key or the track is one person for the whole meeting; only the name may come or change. */
  private placeSteady(id: string, { channel, name, nameSource, key, tsMs }: Placeable): Placed {
    const { stream, isNew } = this.streamOf(id, channel, 'person', name, nameSource);
    stream.key = key;
    const news: Placed['news'] = isNew ? [stream.opened] : [];
    if (!isNew && name && name !== stream.opened.name) {
      const previous = stream.opened.name;
      stream.opened = { ...stream.opened, name, name_source: nameSource };
      news.push({ type: 'stream_named', stream: stream.opened.stream, name, name_source: nameSource, previous });
    }
    return this.next(stream, channel, tsMs, news);
  }

  private placeByName({ channel, name, nameSource, tsMs }: Placeable): Placed {
    const holder = name ? this.streams.get(`name:${name}`) : undefined;
    const heldElsewhere = !!holder && holder.channel !== channel && tsMs - holder.lastMs < NAME_HELD_MS;
    const { stream, isNew } = name && !heldElsewhere
      ? this.streamOf(`name:${name}`, channel, 'person', name, nameSource)
      : this.streamOf(`unknown:${channel}`, channel, 'unattributed', undefined, nameSource);
    return this.next(stream, channel, tsMs, isNew ? [stream.opened] : []);
  }

  private streamOf(
    id: string, channel: number, attribution: StreamOpened['attribution'], name: string | undefined, nameSource: NameSource,
  ) {
    const known = this.streams.get(id);
    if (known) return { stream: known, isNew: false };
    const stream: Stream = {
      opened: {
        type: 'stream_opened',
        stream: ++this.numbers,
        attribution,
        participant_id: attribution === 'person' ? `p${++this.people}` : null,
        name: name ?? null,
        name_source: name ? nameSource : null,
      },
      channel, sequence: 0, lastMs: 0,
    };
    this.streams.set(id, stream);
    return { stream, isNew: true };
  }

  private next(stream: Stream, channel: number, tsMs: number, news: Placed['news']): Placed {
    stream.channel = channel;
    stream.lastMs = tsMs;
    return { stream: stream.opened.stream, sequence: stream.sequence++, news };
  }
}
