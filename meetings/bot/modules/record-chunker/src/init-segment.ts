/**
 * Keeps the WebM header so that a recording still plays when its first chunk was lost.
 *
 * Only chunk 0 carries the header; every later chunk is audio clusters. If the host fails to take chunk 0,
 * a file joined from the rest has no header and no player opens it. So the header is kept, and put in front
 * of the next chunk until one that carries it has been accepted.
 */

/** The four bytes every WebM stream starts with. */
const EBML_MAGIC = [0x1a, 0x45, 0xdf, 0xa3];

const isWebmHeader = (bytes: Uint8Array): boolean => bytes.length >= 4 && EBML_MAGIC.every((b, i) => bytes[i] === b);

export class InitSegmentKeeper {
  /** Chunk 0 whole: its header cannot be told from its audio without parsing WebM. */
  private kept: Uint8Array | null = null;
  private delivered = false;

  /**
   * The bytes to send for a chunk: the chunk itself, or the kept header followed by the chunk when no
   * header has been delivered yet. A header counts as delivered from this moment, not from the host's
   * answer, so a chunk cut while chunk 0 is still being sent does not get a second one.
   */
  prepare(chunk: Uint8Array): { bytes: Uint8Array; carriesHeader: boolean; reattached: boolean } {
    const ownHeader = isWebmHeader(chunk);
    if (ownHeader) this.kept ??= chunk;
    const reattached = !ownHeader && !this.delivered && this.kept !== null;
    const carriesHeader = ownHeader || reattached;
    if (carriesHeader) this.delivered = true;
    return { bytes: reattached ? join(this.kept!, chunk) : chunk, carriesHeader, reattached };
  }

  /** The host did not take a chunk that carried the header: the next chunk must carry it again. */
  notDelivered(): void {
    this.delivered = false;
  }
}

function join(a: Uint8Array, b: Uint8Array): Uint8Array {
  const out = new Uint8Array(a.length + b.length);
  out.set(a, 0);
  out.set(b, a.length);
  return out;
}
