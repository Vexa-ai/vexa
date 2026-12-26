/**
 * A streaming wrapper around the pyannote segmentation model: frames in, boundaries out.
 *
 * The model reads ten seconds of 16 kHz mono audio and labels each ~13 ms frame with the set of
 * local speakers. This class keeps the last ten seconds, runs the model every `inferIntervalMs`,
 * and reports where the speaker set changed. It only cuts; it does not say who anyone is, and
 * nothing here embeds or clusters voices.
 */

import { AutoModel, AutoProcessor, type PreTrainedModel, type Processor, type Tensor } from '@huggingface/transformers';
import { describeOnnxThreads, onnxSessionOptions, resolveOnnxThreads } from './onnx-threads.js';
import { boundariesIn, classifyFrames, type Edge } from './powerset-boundaries.js';
import type { BoundaryEvent } from './turn-source.js';


const SAMPLE_RATE = 16_000;
const PYANNOTE_MODEL_ID = 'onnx-community/pyannote-segmentation-3.0';
const WINDOW_SAMPLES = 10 * SAMPLE_RATE;
const DEFAULT_INFER_INTERVAL_MS = 500;
const DEFAULT_FRESH_WINDOW_MS = 1200;

const samplesOf = (ms: number): number => Math.floor((ms / 1000) * SAMPLE_RATE);

/** The thread count is logged once per process, not once per segmenter. */
let loggedOnnxThreads = false;

export interface PyannoteSegmenterConfig {
  /** How often to run the model. Default 500 ms. Lower is faster and costs more CPU. */
  inferIntervalMs?: number;
  /** How much audio must have come before the first run: over less, the model mostly sees padding.
   *  Default 1200 ms. */
  freshWindowMs?: number;
  /** Called for each boundary, in the audio time the caller fed. */
  onBoundary?: (ev: BoundaryEvent) => void;
}

export class PyannoteSegmenter {
  private model!: PreTrainedModel;
  private processor!: Processor;

  private readonly inferIntervalSamples: number;
  private readonly freshWindowSamples: number;

  /** The last ten seconds, written round and round. */
  private readonly ring = new Float32Array(WINDOW_SAMPLES);
  private samplesFed = 0;
  private samplesSinceRun = 0;
  private last: Edge | undefined;
  /** A model run is in flight: frames are still kept, but no second run starts beside it. */
  private running = false;

  private constructor(private readonly cfg: PyannoteSegmenterConfig) {
    this.inferIntervalSamples = samplesOf(cfg.inferIntervalMs ?? DEFAULT_INFER_INTERVAL_MS);
    this.freshWindowSamples = samplesOf(cfg.freshWindowMs ?? DEFAULT_FRESH_WINDOW_MS);
  }

  /** Load the model and its processor, with the thread pool capped to what the container may use. */
  static async create(cfg: PyannoteSegmenterConfig = {}): Promise<PyannoteSegmenter> {
    const segmenter = new PyannoteSegmenter(cfg);
    const threads = resolveOnnxThreads();
    if (!loggedOnnxThreads) {
      loggedOnnxThreads = true;
      console.log(describeOnnxThreads(threads));
    }
    segmenter.model = await AutoModel.from_pretrained(PYANNOTE_MODEL_ID, {
      device: 'cpu',
      session_options: onnxSessionOptions(threads),
    });
    segmenter.processor = await AutoProcessor.from_pretrained(PYANNOTE_MODEL_ID);
    return segmenter;
  }

  /** Add one frame. Runs the model when the interval has passed and no run is in flight, and returns the
   *  boundaries found. */
  async appendFrame(frame: Float32Array, tsMs: number): Promise<BoundaryEvent[]> {
    for (let i = 0; i < frame.length; i++) this.ring[(this.samplesFed + i) % WINDOW_SAMPLES] = frame[i];
    this.samplesFed += frame.length;
    this.samplesSinceRun += frame.length;
    if (this.samplesSinceRun < this.inferIntervalSamples || this.running) return [];
    this.samplesSinceRun = 0;
    if (this.samplesFed < this.freshWindowSamples) return [];
    this.running = true;
    try {
      return await this.runInference(tsMs);
    } finally {
      this.running = false;
    }
  }

  /** Forget all audio and all boundaries. */
  reset(): void {
    this.ring.fill(0);
    this.samplesFed = 0;
    this.samplesSinceRun = 0;
    this.last = undefined;
  }

  /** One model run over the last ten seconds. */
  private async runInference(latestTsMs: number): Promise<BoundaryEvent[]> {
    const heardMs = this.heardMs();
    const startMs = latestTsMs - heardMs;
    let logits: Tensor | undefined;
    try {
      const inputs = await this.processor(this.window(), { sampling_rate: SAMPLE_RATE });
      const outputs = (await this.model(inputs)) as { [name: string]: Tensor };
      logits = outputs.logits ?? Object.values(outputs)[0];
    } catch (err: any) {
      console.error(`[pyannote-segmenter] inference failed: ${err.message}`);
    }
    if (!logits) return [];

    const [, frames, width] = logits.dims as number[];
    const frameMs = (WINDOW_SAMPLES / SAMPLE_RATE) * 1000 / frames;
    // Counted from the window the model was given: what came in while it worked is not in it.
    const heardFrames = Math.min(frames, Math.ceil(heardMs / frameMs));
    const labels = classifyFrames(logits.data as Float32Array, frames, width);
    return boundariesIn(labels, startMs, frameMs, heardFrames, this.last).map((edge) => {
      this.last = edge;
      this.cfg.onBoundary?.(edge.event);
      return edge.event;
    });
  }

  /** How much of the ten seconds is audio, not padding (ms). */
  private heardMs(): number {
    return (Math.min(this.samplesFed, WINDOW_SAMPLES) / SAMPLE_RATE) * 1000;
  }

  /** The ring as one array, oldest sample first, with silence after what has been heard. */
  private window(): Float32Array {
    if (this.samplesFed < WINDOW_SAMPLES) return this.ring.slice();
    const oldest = this.samplesFed % WINDOW_SAMPLES;
    const out = new Float32Array(WINDOW_SAMPLES);
    out.set(this.ring.subarray(oldest));
    out.set(this.ring.subarray(0, oldest), WINDOW_SAMPLES - oldest);
    return out;
  }
}
