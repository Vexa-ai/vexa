/**
 * Opus packets to the lane's 16 kHz mono, one decoder a stream: Opus keeps state between packets.
 *
 * `opus-decoder` is libopus as WebAssembly (MIT, libopus itself BSD-3-Clause): nothing native to compile or to load.
 */
import { OpusDecoder } from 'opus-decoder';

const SAMPLE_RATE = 16_000;
/** A guard on memory: past it the stream heard longest ago loses its decoder, and gets a new one when it speaks. */
const MAX_DECODERS = 64;

export interface OpusDecoders {
  /** Undefined for a packet that is not Opus. */
  decode(stream: string, packet: Uint8Array): Promise<Float32Array | undefined>;
  /** The stream begins again: what was heard before says nothing about it. */
  forget(stream: string): void;
  free(): void;
}

const newDecoder = () => new OpusDecoder({
  sampleRate: SAMPLE_RATE, channels: 1, streamCount: 1, coupledStreamCount: 0, channelMappingTable: [0],
});

export function createOpusDecoders(max = MAX_DECODERS): OpusDecoders {
  const live = new Map<string, ReturnType<typeof newDecoder>>();      // the one heard longest ago comes first
  const forget = (stream: string): void => { live.get(stream)?.free(); live.delete(stream); };
  return {
    async decode(stream, packet) {
      let decoder = live.get(stream);
      if (!decoder) {
        if (live.size >= max) forget(live.keys().next().value as string);
        decoder = newDecoder();
        await decoder.ready;
      }
      live.delete(stream);
      live.set(stream, decoder);
      const { channelData, samplesDecoded, errors } = decoder.decodeFrame(packet);
      if (errors.length || !samplesDecoded) return undefined;
      return Float32Array.from(channelData[0].subarray(0, samplesDecoded));
    },
    forget,
    free() { for (const stream of [...live.keys()]) forget(stream); },
  };
}
