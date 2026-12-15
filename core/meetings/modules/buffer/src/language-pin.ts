/**
 * Each speaker's language, learned from the STT's own answers when nobody chose one.
 *
 * Two consecutive answers that agree pin the language: later requests for that speaker carry it as a
 * hint, which skips re-detection and lets the STT gateway pick a model by language. A pinned speaker
 * can still switch languages, so once every `recheckMs` one request goes out without the hint and the
 * STT detects again. One different answer sends the next request unhinted too; a second one in a row
 * moves the pin.
 */
export interface LanguageAnswer { text?: string; language?: string; language_probability?: number }
export interface LanguagePinOptions {
  /** How often a pinned speaker's language is detected again. 0 = never. Default 60 s. */
  recheckMs?: number;
  now?: () => number;
  onPinned?: (speaker: string, language: string, previous?: string) => void;
}

interface State { pinned?: string; last?: string; streak: number; checkedAt: number; unsure: boolean }

/** Enough text to trust a detection: three words, or six characters in a script written without spaces. */
function longEnough(text: string): boolean {
  const unspaced = text.match(/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Thai}]/gu)?.length ?? 0;
  return unspaced >= 6 || text.trim().split(/\s+/).filter(Boolean).length >= 3;
}

export class LanguagePin {
  private readonly speakers = new Map<string, State>();
  private readonly recheckMs: number;
  private readonly now: () => number;
  constructor(private readonly options: LanguagePinOptions = {}) {
    this.recheckMs = options.recheckMs ?? 60_000;
    this.now = options.now ?? Date.now;
  }

  /** The language to send with this speaker's next request; undefined = let the STT detect it. */
  hint(speaker: string): string | undefined {
    const st = this.speakers.get(speaker);
    if (!st?.pinned || st.unsure) return undefined;
    if (this.recheckMs > 0 && this.now() - st.checkedAt >= this.recheckMs) {
      st.checkedAt = this.now();   // one request detects; those beside it keep the hint
      return undefined;
    }
    return st.pinned;
  }

  /** Learn from an answer. `hinted` answers only echo the hint, so they are ignored. */
  observe(speaker: string, answer: LanguageAnswer | undefined, hinted: boolean): void {
    if (hinted || !answer) return;
    const language = answer.language && answer.language !== 'unknown' ? answer.language : undefined;
    const p = answer.language_probability;
    if (!language || !longEnough(answer.text ?? '') || (p !== undefined && p > 0 && p < 0.7)) return;
    const st = this.speakers.get(speaker) ?? { streak: 0, checkedAt: this.now(), unsure: false };
    this.speakers.set(speaker, st);
    st.checkedAt = this.now();
    st.streak = st.last === language ? st.streak + 1 : 1;
    st.last = language;
    if (st.pinned === language) { st.unsure = false; return; }
    if (st.streak < 2) { st.unsure = st.pinned !== undefined; return; }
    const previous = st.pinned;
    st.pinned = language;
    st.unsure = false;
    this.options.onPinned?.(speaker, language, previous);
  }
}
