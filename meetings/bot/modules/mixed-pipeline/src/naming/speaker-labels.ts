/**
 * The label of a track nobody has named: "Speaker A", "Speaker B", by first-heard order.
 *
 * Letters run over the unnamed tracks only. When a track earns a name it gives its letter back
 * and the rest close up, so a transcript never shows a Speaker B with no Speaker A in it.
 */

/** A, B, … Z, AA, AB, …: stable, and never a name. */
export function speakerLabel(index: number): string {
  const LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';
  let n = index, out = '';
  do { out = LETTERS[n % 26] + out; n = Math.floor(n / 26) - 1; } while (n >= 0);
  return `Speaker ${out}`;
}

export class SpeakerLabels {
  private readonly heard: string[] = [];
  /** The label each unnamed track was last given, so that a shift can be told. */
  private readonly given = new Map<string, string>();

  /** `isNamed` says which tracks have left the unnamed pool. */
  constructor(private readonly isNamed: (trackId: string) => boolean) {}

  /** Register a track in first-heard order. True when it is new. */
  noteHeard(trackId: string): boolean {
    if (this.heard.includes(trackId)) return false;
    this.heard.push(trackId);
    return true;
  }

  /** The letter label this unnamed track carries right now. */
  labelFor(trackId: string): string {
    const unnamed = this.unnamed();
    const i = unnamed.indexOf(trackId);
    return speakerLabel(i < 0 ? unnamed.length : i);
  }

  /** The host has been told another label for this track: forget its letter. */
  release(trackId: string): void { this.given.delete(trackId); }

  /** After a track was named or lost its name: the tracks whose letter shifted, with their new
   *  label, so the host can repaint them. */
  relabel(): Array<{ trackId: string; label: string }> {
    const shifted = this.unnamed()
      .map((trackId, i) => ({ trackId, label: speakerLabel(i) }))
      .filter(({ trackId, label }) => this.given.get(trackId) !== label);
    for (const { trackId, label } of shifted) this.given.set(trackId, label);
    return shifted;
  }

  /** Tracks still unnamed, in first-heard order. */
  unnamed(): string[] { return this.heard.filter((t) => !this.isNamed(t)); }

  /** How many tracks were heard. */
  count(): number { return this.heard.length; }
}
