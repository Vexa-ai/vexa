/**
 * Name a per-track channel from the participant tile whose <video> renders that very track.
 * Exact, not inferred: for a platform whose tiles carry each participant's own audio track
 * (Nextcloud Talk), there is nothing to vote on. A tile that is not rendered (paged grid) leaves
 * its channel unnamed until it is.
 */
export interface TileTrackNamerOptions {
  tileSelector: string;
  nameSelector: string;
  /** The audio track a channel taps. */
  trackOf: (channel: number) => MediaStreamTrack | undefined;
  onBind?: (channel: number, name: string) => void;
  root?: ParentNode;
}

export interface TileTrackNamer {
  resolve(channel: number): string | undefined;
}

export function createTileTrackNamer(opts: TileTrackNamerOptions): TileTrackNamer {
  const names = new Map<number, string>();
  return {
    resolve(channel) {
      const known = names.get(channel);
      if (known) return known;
      const track = opts.trackOf(channel);
      if (!track) return undefined;
      for (const tile of Array.from((opts.root ?? document).querySelectorAll(opts.tileSelector))) {
        const src = tile.querySelector('video')?.srcObject as MediaStream | null | undefined;
        if (!src?.getAudioTracks().includes(track)) continue;
        const name = tile.querySelector(opts.nameSelector)?.textContent?.trim();
        if (!name) return undefined;
        names.set(channel, name);
        opts.onBind?.(channel, name);
        return name;
      }
      return undefined;
    },
  };
}
