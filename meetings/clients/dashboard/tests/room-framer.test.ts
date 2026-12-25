import { describe, expect, it } from "vitest";
import golden from "../../../bot/modules/capture-codec/src/contracts/golden/audio-unnamed.json";
import { createFramer, createResampler, encodeFrame, type Frame } from "@/lib/room/framer";

const T = 1_700_000_000_000;

function listen(rate = 16_000) {
  const frames: Frame[] = [];
  const gaps: [number, number][] = [];
  const framer = createFramer({ frame: (f) => frames.push(f), gap: (from, to) => gaps.push([Math.round(from - T), Math.round(to - T)]) });
  /** Sound from `from` to `to`, ms after T, as the microphone gives it: in chunks of 50 ms. */
  const hear = (from: number, to: number, level = 0.5) => {
    for (let at = from + 50; at <= to; at += 50) framer.push({ pcm: new Float32Array(rate / 20).fill(level), rate, at: T + at });
  };
  return { frames, gaps, framer, hear };
}

describe("the frames of a room's sound", () => {
  it.each([16_000, 44_100, 48_000])("are 100 ms each with the time they were heard, from %d Hz", (rate) => {
    const { frames, gaps, hear } = listen(rate);
    hear(0, 2_000);
    expect(frames.length).toBeGreaterThanOrEqual(19);
    frames.forEach((frame, i) => {
      expect(frame.pcm.length).toBe(1600);
      expect(Math.abs(frame.at - T - i * 100)).toBeLessThan(5);
    });
    expect(gaps).toEqual([]);
  });

  it("name the time in which the phone gave no sound, and go on with the right time after it", () => {
    const { frames, gaps, hear } = listen();
    hear(0, 1_050);
    hear(9_000, 10_000);
    expect(gaps).toEqual([[1_050, 9_000]]);
    expect(frames[10].at - T).toBeCloseTo(1_000, 0);
    expect(frames[11].at - T).toBeCloseTo(9_000, 0);
    // The half frame before the gap is kept, filled up with silence.
    expect(frames[10].pcm[0]).not.toBe(0);
    expect(frames[10].pcm[1599]).toBe(0);
  });

  it("name the time in which the microphone was muted", () => {
    const { gaps, framer, hear } = listen();
    hear(0, 1_000);
    hear(1_000, 8_000, 0);
    expect(framer.muted(T + 8_000)).toBe(true);
    hear(8_000, 9_000);
    expect(gaps).toEqual([[1_000, 8_000]]);
    expect(framer.muted(T + 9_000)).toBe(false);
  });

  it("do not call a short silence a muted microphone", () => {
    const { gaps, hear } = listen();
    hear(0, 1_000);
    hear(1_000, 4_000, 0);
    hear(4_000, 5_000);
    expect(gaps).toEqual([]);
  });

  it("follow a sound card that runs a little slow, without a gap", () => {
    const { frames, gaps, framer } = listen();
    for (let i = 1; i <= 72_000; i++) framer.push({ pcm: new Float32Array(800), rate: 16_000, at: T + i * 50.02 });
    expect(gaps).toEqual([]);
    expect(Math.abs(frames[frames.length - 1].at - (T + 72_000 * 50.02 - 100))).toBeLessThan(10);
  }, 30_000);

  it("have no gap for a pause, and one when the microphone was already gone at the end", () => {
    const paused = listen();
    paused.hear(0, 1_050);
    paused.framer.end(T + 1_100);
    paused.hear(60_000, 61_000);
    expect(paused.gaps).toEqual([]);
    expect(paused.frames[11].at - T).toBeCloseTo(60_000, 0);

    const gone = listen();
    gone.hear(0, 1_000);
    gone.framer.end(T + 5_000);
    expect(gone.gaps).toEqual([[1_000, 5_000]]);
  });

  it("are written as capture.v1 audio", () => {
    const view = new DataView(encodeFrame({ at: T, pcm: Int16Array.of(32767, -32767) }));
    expect([view.getInt32(0, true), view.getFloat64(4, true), view.getFloat32(12, true), view.getFloat32(16, true)]).toEqual([0, T, 1, -1]);
  });

  it("keep no tone that the lower rate cannot carry", () => {
    const run = createResampler(48_000);
    const high = Float32Array.from({ length: 4_800 }, (_, i) => Math.sin((2 * Math.PI * 16_000 * i) / 48_000));
    expect(Math.max(...run(high).map(Math.abs))).toBeLessThan(0.01);
  });

  it("are laid out as the contract's golden frame", () => {
    const want = new DataView(new Uint8Array(Buffer.from(golden.bytes_b64, "base64")).buffer);
    const got = new DataView(encodeFrame({ at: golden.ts, pcm: Int16Array.from(golden.samples, (sample) => sample * 32767) }));
    expect(got.byteLength).toBe(want.byteLength);
    // This page has one track, 0; the golden frame has another number there.
    expect(got.getInt32(0, true)).toBe(0);
    expect(got.getFloat64(4, true)).toBe(want.getFloat64(4, true));
    golden.samples.forEach((_, i) => expect(got.getFloat32(12 + i * 4, true)).toBeCloseTo(want.getFloat32(12 + i * 4, true), 3));
  });
});
