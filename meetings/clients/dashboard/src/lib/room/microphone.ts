/** The browser's microphone, as chunks of sound with the time each was heard. */
import type { Chunk } from "@/lib/room/framer";
import { SAMPLE_RATE } from "@/lib/room/framer";

/** Runs beside the page, so a busy page delays the sound but loses none, and the time is the time it was heard. */
const WORKLET = `
class Listener extends AudioWorkletProcessor {
  constructor() { super(); this.parts = []; this.length = 0; }
  process([[channel]]) {
    if (channel) { this.parts.push(channel.slice()); this.length += channel.length; }
    if (this.length >= sampleRate / 20) {
      const pcm = new Float32Array(this.length);
      let at = 0;
      for (const part of this.parts) { pcm.set(part, at); at += part.length; }
      this.port.postMessage({ pcm, rate: sampleRate, at: Date.now() }, [pcm.buffer]);
      this.parts = []; this.length = 0;
    }
    return true;
  }
}
registerProcessor("listener", Listener);`;

/**
 * Must be called from a tap: a phone starts sound for nothing else. Rejects when the microphone is refused.
 * `closed` closes it at any moment, also while it is still opening.
 */
export async function openMicrophone(onChunk: (chunk: Chunk) => void, closed: AbortSignal): Promise<void> {
  // Sound from the whole table: what cleans up one near voice takes the far ones for noise.
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: true },
  });
  let context: AudioContext | null = null;
  const close = () => {
    stream.getTracks().forEach((track) => track.stop());
    void context?.close().catch(() => {});
  };
  if (closed.aborted) return close();
  closed.addEventListener("abort", close, { once: true });
  try {
    let source: MediaStreamAudioSourceNode;
    try {
      context = new AudioContext({ sampleRate: SAMPLE_RATE });
      source = context.createMediaStreamSource(stream);
    } catch {
      // Some browsers take the microphone only at its own rate.
      void context?.close().catch(() => {});
      context = new AudioContext();
      source = context.createMediaStreamSource(stream);
    }
    const url = URL.createObjectURL(new Blob([WORKLET], { type: "application/javascript" }));
    await context.audioWorklet.addModule(url).finally(() => URL.revokeObjectURL(url));
    const listener = new AudioWorkletNode(context, "listener", { numberOfOutputs: 1 });
    listener.port.onmessage = (event: MessageEvent<Chunk>) => onChunk(event.data);
    source.connect(listener);
    // Some browsers run only nodes that lead to the speaker: it leads there, silent.
    const silent = context.createGain();
    silent.gain.value = 0;
    listener.connect(silent).connect(context.destination);
    if (context.state !== "running") await context.resume();
  } catch (error) {
    close();
    // Closing it breaks off what was still opening.
    if (closed.aborted) return;
    throw error;
  }
}
