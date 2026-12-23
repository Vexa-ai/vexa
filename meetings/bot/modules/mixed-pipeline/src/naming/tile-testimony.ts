/**
 * What the tiles said around one instant: the second opinion a caller asks for when two tracks
 * were audible together and the transport cannot say which of them spoke.
 *
 * It answers from tile EVENTS, not lit intervals. A lit interval is mostly the absence of an end
 * event: it is stretched by grace and survives silence. An event is positive evidence: a person
 * who is talking re-lights their tile every couple of seconds.
 *
 * None of these can introduce a name: callers pass the names they already trust.
 */
import { HINT_EVENT_LIMIT } from './thresholds.js';

export class TileTestimony {
  private readonly events: Array<{ name: string; tMs: number }> = [];

  /** `canonicalCase` makes "omar" and "Omar" one voter. */
  constructor(private readonly canonicalCase: (name: string) => string) {}

  /** A tile lit at `tMs` (already lag-corrected). Keeps the most recent `HINT_EVENT_LIMIT`. */
  record(name: string, tMs: number): void {
    this.events.push({ name, tMs });
    if (this.events.length > HINT_EVENT_LIMIT) this.events.splice(0, this.events.length - HINT_EVENT_LIMIT);
  }

  /**
   * The name whose tile was re-lit most often within ±`tolMs` of `tMs`, or null.
   *
   * With `candidates`, only those names are on the ballot: in a large room the busiest tile is
   * often somebody not in the mix at that moment, and the question is which of the audible ones
   * spoke. A tie decides nothing, so two people talking at once still resolve to nobody.
   */
  leaderAt(tMs: number, tolMs: number, candidates?: string[]): string | null {
    const ballot = candidates?.length ? new Set(candidates.map((c) => this.voter(c))) : null;
    const votes = new Map<string, number>();
    for (const ev of this.events) {
      if (ev.tMs < tMs - tolMs) continue;
      if (ev.tMs > tMs + tolMs) break;               // events come in order
      const name = this.canonicalCase(ev.name);
      if (ballot && !ballot.has(name.toLowerCase())) continue;
      votes.set(name, (votes.get(name) ?? 0) + 1);
    }
    const [first, second] = [...votes].sort((a, b) => b[1] - a[1]);
    return first && first[1] !== second?.[1] ? first[0] : null;
  }

  /** How many times this name's tile lit all meeting. Zero means the UI never testified about
   *  this person, so its silence cannot be read as "not the one speaking". */
  eventsFor(name: string): number {
    const voter = this.voter(name);
    return this.events.filter((ev) => this.voter(ev.name) === voter).length;
  }

  private voter(name: string): string { return this.canonicalCase(name).toLowerCase(); }
}
