/**
 * The ordered list of signs that a tile is speaking, and which one fired.
 *
 * Teams does not publish how it marks the active speaker, so several signs are tried in order and
 * the first to fire wins. The watcher reports which one it was, so a live meeting shows what the
 * page really does.
 */
import { voiceOutlineOf } from './selectors.js';

export type TeamsSpeakingIndicator =
  | 'vdi-occlusion'
  | 'inline-style-motion'
  | 'aria-state'
  | 'class-token-delta';

/** What one sample of one tile says. */
export interface Detection {
  isSpeaking: boolean;
  /** The tile carries the voice-level outline; without it nothing below is asked. */
  hasSignal: boolean;
  indicator?: TeamsSpeakingIndicator;
  /** For class-token-delta: the class that appeared, bounded and sanitized. */
  detail?: string;
}

export interface IndicatorDetector {
  /** Sample one tile: run the candidates in order against its outline. */
  detect(tile: HTMLElement): Detection;
  /** Does the tile carry the voice-level outline at all? */
  hasRequiredSignal(tile: HTMLElement): boolean;
  forget(tile: HTMLElement): void;
  clear(): void;
}

export function createIndicatorDetector(opts: { indicatorHoldMs: number; now: () => number }): IndicatorDetector {
  const memories = new Map<HTMLElement, TileSignalMemory>();

  function memoryOf(tile: HTMLElement): TileSignalMemory {
    let memory = memories.get(tile);
    if (!memory) {
      memory = {
        primed: false, style: '', styleSignatures: 0, classTokens: new Set(), edgeFiredAt: new Map(), edgeDetail: new Map(),
      };
      memories.set(tile, memory);
    }
    return memory;
  }

  return {
    detect(tile) {
      const outline = voiceOutlineOf(tile);
      if (!outline) return { isSpeaking: false, hasSignal: false };
      const memory = memoryOf(tile);
      const at = opts.now();
      let first: { indicator: TeamsSpeakingIndicator; detail?: string } | undefined;
      // Every candidate runs, also after one has fired: those with a memory must refresh it on every
      // sample, or they fire on the next one for a change that is already old.
      for (const candidate of indicatorCandidates) {
        const result = candidate.test({ tile, outline, memory });
        const held = candidate.kind === 'edge' ? holdEdge(candidate.name, result, memory, at, opts.indicatorHoldMs) : result;
        if (held.fired && !first) first = { indicator: candidate.name, detail: held.detail };
      }
      memory.primed = true;
      return { isSpeaking: Boolean(first), hasSignal: true, indicator: first?.indicator, detail: first?.detail };
    },
    hasRequiredSignal: (tile) => voiceOutlineOf(tile) !== null,
    forget(tile) { memories.delete(tile); },
    clear() { memories.clear(); },
  };
}

interface CandidateResult { fired: boolean; detail?: string }

/** Read an edge as a level: it counts as firing for `holdMs` after the sample that saw the change. */
function holdEdge(
  name: TeamsSpeakingIndicator, result: CandidateResult, memory: TileSignalMemory, at: number, holdMs: number,
): CandidateResult {
  if (result.fired) {
    memory.edgeFiredAt.set(name, at);
    if (result.detail) memory.edgeDetail.set(name, result.detail);
    else memory.edgeDetail.delete(name);
  }
  const firedAt = memory.edgeFiredAt.get(name);
  const fired = firedAt !== undefined && at - firedAt <= holdMs;
  return { fired, detail: fired ? memory.edgeDetail.get(name) : undefined };
}

interface IndicatorContext { tile: HTMLElement; outline: HTMLElement; memory: TileSignalMemory }

interface IndicatorCandidate {
  name: TeamsSpeakingIndicator;
  /** 'level' answers "speaking now". 'edge' answers "just changed" and is held for
   *  indicatorHoldMs, so that it too reads as a level. */
  kind: 'level' | 'edge';
  test: (ctx: IndicatorContext) => CandidateResult;
}

/** The order is the rule: the first candidate that fires names the transition. */
const indicatorCandidates: IndicatorCandidate[] = [
  {
    // A class on the outline or any ancestor up to the root.
    name: 'vdi-occlusion',
    kind: 'level',
    test: ({ outline }) => ({ fired: hasClassOnSelfOrAncestor(outline, 'vdi-frame-occlusion') }),
  },
  {
    // The voice bar rewrites the outline's inline style many times a second; a layout reflow
    // rewrites it once and holds. Three distinct signatures are required, so one resize does not
    // make every tile read as speaking at once.
    name: 'inline-style-motion',
    kind: 'edge',
    test: ({ outline, memory }) => {
      const signature = (outline.getAttribute('style') || '').replace(/\s+/g, ' ').trim();
      const changed = signature !== memory.style;
      memory.style = signature;
      if (!memory.primed) { memory.styleSignatures = 1; return { fired: false }; }
      if (changed) memory.styleSignatures++;
      return { fired: changed && memory.styleSignatures >= 3 };
    },
  },
  {
    name: 'aria-state',
    kind: 'level',
    test: ({ tile, outline }) => ({
      fired: ariaSaysSpeaking(outline, true) || ariaSaysSpeaking(tile, false),
    }),
  },
  {
    // Broad on purpose: any class appearing on the outline or a near ancestor. It reports which
    // class, so an indicator not listed here is named by the first meeting that shows it.
    name: 'class-token-delta',
    kind: 'edge',
    test: ({ outline, memory }) => {
      const tokens = classTokensOf(boundedChain(outline));
      const previous = memory.classTokens;
      memory.classTokens = tokens;
      if (!memory.primed) return { fired: false };
      for (const token of tokens) {
        if (!previous.has(token)) return { fired: true, detail: safeToken(token) };
      }
      return { fired: false };
    },
  },
];

/**
 * What is remembered about one tile between samples.
 *
 * An edge is true for one frame only. Read raw at 60 frames a second, a voice bar that updates
 * every 150 ms looks silent eight samples in nine, and every start is cancelled before it is
 * emitted. So an edge is remembered and read as "speaking" for indicatorHoldMs after it fired.
 */
interface TileSignalMemory {
  /** The first sample only records; it never fires. */
  primed: boolean;
  style: string;
  styleSignatures: number;
  classTokens: Set<string>;
  edgeFiredAt: Map<TeamsSpeakingIndicator, number>;
  edgeDetail: Map<TeamsSpeakingIndicator, string>;
}

const CLASS_DELTA_ANCESTOR_LIMIT = 8;
const CLASS_TOKEN_MAX_CHARS = 40;
const ARIA_SPEAKING = /\b(?:speaking|talking)\b/i;
const ARIA_NOT_SPEAKING = /\bnot\s+(?:speaking|talking)\b|\bmuted\b/i;

function hasClassOnSelfOrAncestor(element: HTMLElement, className: string): boolean {
  for (let current: HTMLElement | null = element; current; current = current.parentElement ?? null) {
    if (current.classList?.contains(className)) return true;
  }
  return false;
}

/** aria-label, aria-live or aria-description (and aria-pressed, when allowed) says speaking and does not say "not speaking" or muted. */
function ariaSaysSpeaking(element: HTMLElement | null, allowPressed: boolean): boolean {
  if (!element) return false;
  if (allowPressed && element.getAttribute('aria-pressed') === 'true') return true;
  for (const attr of ['aria-label', 'aria-live', 'aria-description']) {
    const value = element.getAttribute(attr);
    if (value && ARIA_SPEAKING.test(value) && !ARIA_NOT_SPEAKING.test(value)) return true;
  }
  return false;
}

/** The outline and at most CLASS_DELTA_ANCESTOR_LIMIT ancestors. */
function boundedChain(outline: HTMLElement): HTMLElement[] {
  const chain: HTMLElement[] = [outline];
  let current: HTMLElement | null = outline.parentElement ?? null;
  for (let i = 0; current && i < CLASS_DELTA_ANCESTOR_LIMIT; i++) {
    chain.push(current);
    current = current.parentElement ?? null;
  }
  return chain;
}

function classTokensOf(chain: HTMLElement[]): Set<string> {
  return new Set(chain.flatMap((element) => (element.getAttribute('class') || '').split(/\s+/).filter(Boolean)));
}

/** A class name cut to CLASS_TOKEN_MAX_CHARS and to characters safe in a log line. */
function safeToken(token: string): string {
  return token.replace(/[^A-Za-z0-9_-]/g, '').slice(0, CLASS_TOKEN_MAX_CHARS) || 'unnamed';
}
