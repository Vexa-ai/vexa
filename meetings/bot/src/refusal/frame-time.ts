/** How long a frame of captured sound lasts. Every capture gives the bot mono sound at this rate. */
const SAMPLES_PER_MS = 16;

export const lengthMs = (pcm: Float32Array): number => pcm.length / SAMPLES_PER_MS;
