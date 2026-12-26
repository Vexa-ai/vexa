/**
 * How many threads the segmentation model may use.
 *
 * The runtime sizes its thread pool from the host's cores and ignores the container's CPU limit.
 * On a large node with a small limit that starves the event loop, and speech-to-text calls time
 * out. So the pool is capped to what the container can run.
 */

import { readFileSync } from 'node:fs';
import { availableParallelism } from 'node:os';

export const MAX_DEFAULT_THREADS = 4;

const CGROUP_V2_CPU_MAX = '/sys/fs/cgroup/cpu.max';
const CGROUP_V1_QUOTA = '/sys/fs/cgroup/cpu/cpu.cfs_quota_us';
const CGROUP_V1_PERIOD = '/sys/fs/cgroup/cpu/cpu.cfs_period_us';

/**
 * Where the number comes from, first match wins:
 *
 *   env      BOT_ONNX_THREADS, a positive integer, used as given
 *   cgroup   cgroup v2 cpu.max, then cgroup v1 cfs quota / period → ceil(quota / period)
 *   cpus     the machine's CPU count
 *
 * 'cgroup' and 'cpus' are clamped to [1, MAX_DEFAULT_THREADS]: the model is small.
 */
export interface OnnxThreads {
  threads: number;
  source: 'env' | 'cgroup' | 'cpus';
  /** The container's CPU limit in CPUs, when one was found. */
  quotaCpus?: number;
}

/** Everything the decision reads, injectable for a test. */
export interface OnnxThreadsInputs {
  env?: Record<string, string | undefined>;
  readFile?: (path: string) => string;
  cpuCount?: () => number;
}

/** Decide the thread count. */
export function resolveOnnxThreads(inputs: OnnxThreadsInputs = {}): OnnxThreads {
  const env = inputs.env ?? process.env;
  const readFile = inputs.readFile ?? ((p: string) => readFileSync(p, 'utf8'));
  const cpuCount = inputs.cpuCount ?? availableParallelism;

  const override = (env.BOT_ONNX_THREADS ?? '').trim();
  if (/^\d+$/.test(override) && Number(override) > 0) {
    return { threads: Number(override), source: 'env' };
  }

  const clamp = (n: number): number => Math.max(1, Math.min(MAX_DEFAULT_THREADS, Math.floor(n) || 1));

  const quotaCpus = cgroupQuotaCpus(readFile);
  if (quotaCpus !== undefined) {
    return { threads: clamp(Math.ceil(quotaCpus)), source: 'cgroup', quotaCpus };
  }
  return { threads: clamp(cpuCount()), source: 'cpus' };
}

/** The container's CPU limit in CPUs, or undefined when there is none. */
export function cgroupQuotaCpus(readFile: (p: string) => string): number | undefined {
  const v2 = tryRead(readFile, CGROUP_V2_CPU_MAX);
  if (v2 !== undefined) {
    const [quota, period] = v2.split(/\s+/);
    const q = positiveNumber(quota);
    const p = positiveNumber(period);
    return q !== undefined && p !== undefined ? q / p : undefined;
  }
  const q = positiveNumber(tryRead(readFile, CGROUP_V1_QUOTA));
  const p = positiveNumber(tryRead(readFile, CGROUP_V1_PERIOD));
  return q !== undefined && p !== undefined ? q / p : undefined;
}

function tryRead(readFile: (p: string) => string, path: string): string | undefined {
  try {
    return readFile(path).trim();
  } catch {
    return undefined;
  }
}

function positiveNumber(s: string | undefined): number | undefined {
  if (s === undefined || !/^\d+(\.\d+)?$/.test(s)) return undefined;
  const n = Number(s);
  return n > 0 ? n : undefined;
}

/** The session options that apply the decision. */
export function onnxSessionOptions(t: OnnxThreads): { intraOpNumThreads: number; interOpNumThreads: number } {
  return { intraOpNumThreads: t.threads, interOpNumThreads: 1 };
}

/** One log line saying the count and where it came from. */
export function describeOnnxThreads(t: OnnxThreads): string {
  const why =
    t.source === 'env' ? 'BOT_ONNX_THREADS'
    : t.source === 'cgroup' ? `cgroup quota ${t.quotaCpus!.toFixed(1)} cpus`
    : 'cpu count';
  return `[mixed] onnx threads=${t.threads} (${why})`;
}
