/**
 * Somebody who joins after the notice may not see it, so all sound waits from then until a new notice stands in the
 * chat. It waits for everybody: whose sound a track carries is only guessed, and a guess must not decide who was told.
 *
 * People who come close together get one notice. No network and no page: what the page saw goes in, whether sound may go
 * out comes out.
 */
import type { SoundOff } from './messages.js';

/** What the meeting page tells: joinings seen so far, and whether it can see them at all. */
export interface People { arrivals: number; readable: boolean }

export interface JoiningTimes {
  /** How long nobody may have come before the notice is posted. The page shows somebody a few seconds before they are in and
   *  their chat takes lines; and whoever comes together gets one notice. */
  quietMs?: number;
  /** The same when a notice was posted a moment ago, since people are still coming in. */
  busyQuietMs?: number;
  /** The shortest time between two notices for people who came. While they keep coming faster than `busyQuietMs`, none is posted. */
  apartMs?: number;
  /** How long to wait before a notice that did not show in the chat is tried again. */
  retryMs?: number;
  tickMs?: number;
}

/** After this many notices in a row that did not show in the chat, no more are written into it. */
const TRIES = 3;

export class Joinings {
  /** Why no sound goes out; null while it may. */
  off: Extract<SoundOff, 'somebody_joined' | 'joinings_unseen' | 'notice_not_posted'> | null = 'joinings_unseen';
  private people: People = { arrivals: 0, readable: false };
  /** The page's own count at its last look. */
  private counted = 0;
  /** Whoever was counted up to here was told. */
  private toldUpTo = -1;
  /** Counted when the notice now on its way was begun. */
  private telling = -1;
  private cameAtMs = -Infinity;
  /** Since when somebody waits to be told. */
  private waitingSinceMs = -Infinity;
  /** When the last notice for people who came was posted. */
  private postedAtMs = -Infinity;
  private posting = false;
  private failures = 0;
  private readonly timer: NodeJS.Timeout;
  private readonly times: Required<Omit<JoiningTimes, 'tickMs'>>;

  constructor(
    /** Post the notice once more; true once it stands in the chat. */
    private readonly post: () => Promise<boolean>,
    /** Whether a line in the chat can be read, so that the notice is worth posting. */
    private readonly canTell: () => boolean,
    private readonly onChange: () => void,
    private readonly now: () => number = Date.now,
    { quietMs = 8_000, busyQuietMs = 10_000, apartMs = 60_000, retryMs = 20_000, tickMs = 250 }: JoiningTimes = {},
  ) {
    this.times = { quietMs, busyQuietMs, apartMs, retryMs };
    this.timer = setInterval(() => void this.tell(), tickMs);
    this.timer.unref?.();
  }

  /** The page looked again. */
  saw(people: People): void {
    // A page that counts from the start again saw all of these after the last look.
    const more = people.arrivals < this.counted ? people.arrivals : people.arrivals - this.counted;
    this.counted = people.arrivals;
    if (more) this.cameAtMs = this.now();
    this.people = { arrivals: this.people.arrivals + more, readable: people.readable };
    this.settle();
  }

  /** The first notice is about to be posted: it tells whoever is here now. */
  firstNoticeBegins(): void { this.telling = this.people.readable ? this.people.arrivals : -1; }

  /** The first notice stands in the chat. It does not count as one for people who came: most come in the first minute. */
  firstNoticeStands(): void {
    this.toldUpTo = this.telling;
    this.settle();
  }

  end(): void { clearInterval(this.timer); }

  private async tell(): Promise<void> {
    if (this.posting || this.off !== 'somebody_joined' || !this.canTell()) return;
    const now = this.now();
    const { quietMs, busyQuietMs, apartMs, retryMs } = this.times;
    const busy = this.waitingSinceMs - this.postedAtMs < apartMs;
    const due = this.failures ? this.postedAtMs + retryMs
      : busy ? Math.max(this.postedAtMs + apartMs, this.cameAtMs + busyQuietMs) : this.cameAtMs + quietMs;
    if (now < due) return;
    this.posting = true;
    this.telling = this.people.arrivals;
    const stands = await this.post().catch(() => false);
    this.posting = false;
    this.postedAtMs = this.now();
    if (stands) { this.failures = 0; this.toldUpTo = this.telling; this.waitingSinceMs = this.postedAtMs; } else this.failures++;
    this.settle();
  }

  private settle(): void {
    const off = this.failures >= TRIES ? 'notice_not_posted'
      : !this.people.readable ? 'joinings_unseen'
        : this.people.arrivals > this.toldUpTo ? 'somebody_joined' : null;
    if (off === this.off) return;
    if (off === 'somebody_joined') this.waitingSinceMs = this.now();
    this.off = off;
    this.onChange();
  }
}
