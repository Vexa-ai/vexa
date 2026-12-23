/**
 * Reads a captured tape and the files recorded beside it into plain records.
 *
 * Every file but the WAV and the turn windows is one JSON record per line; a line that does not parse is
 * skipped, since a capture that was cut off ends in half a line.
 */
import { existsSync, readFileSync } from 'node:fs';
import type { TransportEvent } from '../turns/turn-source.js';

/** One audio frame: epoch ms and base64 float32 samples at 16 kHz. */
export interface Frame { ts: number; pcm: string }
/** The platform lit (or unlit) a participant's tile. */
export interface Hint { t: number; name: string; isEnd: boolean }
/** The platform's own transcript. An entry that is not stable may still change its text and its author. */
export interface Caption { t: number; name: string; text: string; stable: boolean }
export interface RecordedTurn { turn: number; t0: number; t1: number }

/** The tape itself. It may hold more than one header when capture restarted mid-session; every other line
 *  is an audio frame or a hint. `language` is what the live bot was set to: a replay in another language
 *  would transcribe another meeting. */
export function loadTape(path: string): { frames: Frame[]; hints: Hint[]; language: string | null } {
  const frames: Frame[] = [];
  const hints: Hint[] = [];
  let language: string | null = null;
  for (const r of recordsOf(path)) {
    if (r.type === 'captured_signal_header') {
      if (typeof r.language === 'string' && r.language) language = r.language;
    } else if (r.type === 'hint') {
      if (r.name) hints.push({ t: r.t, name: r.name, isEnd: !!r.isEnd });
    } else if (typeof r.pcm === 'string' && typeof r.ts === 'number') {
      frames.push({ ts: r.ts, pcm: r.pcm });
    }
  }
  return { frames, hints, language };
}

/** Transport transitions. */
export function loadCsrc(path: string): TransportEvent[] {
  return recordsOf(path)
    .filter((r) => r.type === 'csrc' && typeof r.csrc === 'number' && typeof r.t === 'number')
    .map((r) => ({
      csrc: r.csrc, active: !!r.active, tMs: r.t, ...(typeof r.audioLevel === 'number' ? { audioLevel: r.audioLevel } : {}),
    }));
}

/** Names the roster showed, with when. A name says who was in the meeting, never who was speaking. */
export function loadRosterNames(path: string): { name: string; tMs: number }[] {
  return observationsOf(path, 'roster-name')
    .filter(({ seen }) => typeof seen.name === 'string' && seen.name)
    .map(({ seen, tMs }) => ({ name: seen.name, tMs }));
}

/** How much of the roster could be read at each observation. */
export function loadRosterCoverage(path: string): { named: number; participants: number; tMs: number }[] {
  return observationsOf(path, 'roster-coverage')
    .filter(({ seen }) => typeof seen.named === 'number' && typeof seen.participants === 'number')
    .map(({ seen, tMs }) => ({ named: seen.named, participants: seen.participants, tMs }));
}

/** The platform's own captions. */
export function loadCaptions(path: string): Caption[] {
  return recordsOf(path)
    .filter((r) => r.type === 'caption' && r.name && typeof r.t === 'number')
    .map((r) => ({ t: r.t, name: r.name, text: String(r.text ?? ''), stable: r.stable !== false }));
}

/** A live run's turn windows, one `turn|t0|t1` per line, in time order. */
export function loadTurns(path: string): RecordedTurn[] {
  return readFileSync(path, 'utf8').split('\n').filter(Boolean)
    .map((line) => line.split('|').map(Number))
    .map(([turn, t0, t1]) => ({ turn, t0, t1 }))
    .filter(({ t0, t1 }) => Number.isFinite(t0) && Number.isFinite(t1))
    .sort((a, b) => a.t0 - b.t0);
}

/** The file recorded beside the tape for `part` ('csrc', 'captions', 'observations'), or null. */
export function siblingSidecar(tape: string, part: string): string | null {
  const names = [
    tape.replace(/\.captured-signal\.jsonl$/, `.${part}.jsonl`),
    tape.replace(/\.jsonl$/, `.${part}.jsonl`),
    tape.replace(/[^/]+$/, `${part}.jsonl`),
  ];
  return names.find((name) => name !== tape && existsSync(name)) ?? null;
}

/** A frame's samples. */
export function pcmOf(f: Frame): Float32Array {
  const bytes = Buffer.from(f.pcm, 'base64');
  return new Float32Array(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength));
}

/** A 16 kHz mono 16-bit WAV as samples. Any other format is refused with what was found. */
export function readWav16kMono(path: string): Float32Array {
  const b = readFileSync(path);
  if (b.toString('ascii', 0, 4) !== 'RIFF' || b.toString('ascii', 8, 12) !== 'WAVE') throw new Error('not a RIFF/WAVE file');
  let format: { channels: number; rate: number; bits: number } | undefined;
  let data: Buffer | undefined;
  for (let at = 12; at + 8 <= b.length;) {
    const id = b.toString('ascii', at, at + 4);
    const size = b.readUInt32LE(at + 4);
    const chunk = b.subarray(at + 8, at + 8 + size);
    if (id === 'fmt ') format = { channels: chunk.readUInt16LE(2), rate: chunk.readUInt32LE(4), bits: chunk.readUInt16LE(14) };
    if (id === 'data') data = chunk;
    at += 8 + size + (size % 2);
  }
  if (!format || !data) throw new Error('missing fmt/data chunk');
  const { channels, rate, bits } = format;
  if (channels !== 1 || rate !== 16000 || bits !== 16) throw new Error(`expected 16kHz mono s16, got ${rate}Hz ${channels}ch ${bits}bit`);
  const samples = new Float32Array(Math.floor(data.length / 2));
  for (let i = 0; i < samples.length; i++) samples[i] = data.readInt16LE(i * 2) / 32768;
  return samples;
}

function recordsOf(path: string): any[] {
  return readFileSync(path, 'utf8').split('\n').filter(Boolean).flatMap((line) => {
    try { return [JSON.parse(line)]; } catch { return []; }
  });
}

/** What the capture observed in the meeting, of one type. */
function observationsOf(path: string, type: string): { seen: any; tMs: number }[] {
  return recordsOf(path)
    .filter((r) => r.type === 'observation' && r.observation?.type === type)
    .map((r) => ({ seen: r.observation, tMs: typeof r.t === 'number' ? r.t : 0 }));
}
