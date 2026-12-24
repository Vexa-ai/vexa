/** How loud the mix was, moment by moment, for the last two minutes. */
import type { MixLoudness } from './doubled-words.js';

const BLOCK_MS = 50;
const KEPT_MS = 120_000;

interface Block { startMs: number; endMs: number; rms: number }

export class Loudness implements MixLoudness {
  private blocks: Block[] = [];

  constructor(private readonly sampleRate: number) {}

  note(pcm: Float32Array, tsMs: number): void {
    const size = Math.round(this.sampleRate * BLOCK_MS / 1000);
    for (let at = 0; at < pcm.length; at += size) {
      const block = pcm.subarray(at, at + size);
      let sum = 0;
      for (const sample of block) sum += sample * sample;
      const startMs = tsMs + at / this.sampleRate * 1000;
      this.blocks.push({ startMs, endMs: startMs + block.length / this.sampleRate * 1000, rms: Math.sqrt(sum / block.length) });
    }
    let old = 0;
    while (old < this.blocks.length && this.blocks[old].endMs < tsMs - KEPT_MS) old++;
    if (old > 200) this.blocks.splice(0, old);
  }

  /** The loudest block that touches [startMs, endMs]; undefined when that stretch is no longer kept. */
  loudest(startMs: number, endMs: number): number | undefined {
    return this.blocksIn(startMs, endMs)?.reduce((loudest, { rms }) => Math.max(loudest, rms), 0);
  }

  /** For how long, inside [startMs, endMs], the mix was louder than `rms`; undefined when that stretch is no longer kept. */
  audibleMs(startMs: number, endMs: number, rms: number): number | undefined {
    return this.blocksIn(startMs, endMs)?.filter((block) => block.rms >= rms)
      .reduce((ms, block) => ms + Math.min(endMs, block.endMs) - Math.max(startMs, block.startMs), 0);
  }

  private blocksIn(startMs: number, endMs: number): Block[] | undefined {
    if (!(this.blocks[0]?.startMs <= startMs) || !(this.blocks.at(-1)!.endMs >= endMs - BLOCK_MS)) return undefined;
    const found: Block[] = [];
    for (let i = this.blocks.length - 1; i >= 0 && this.blocks[i].endMs > startMs; i--) {
      if (this.blocks[i].startMs < endMs) found.push(this.blocks[i]);
    }
    return found;
  }
}
