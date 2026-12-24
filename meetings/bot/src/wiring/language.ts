/**
 * The live transcription language: seeded from the invocation, then replaced field by field by `reconfigure`. Every
 * lane's next speech-to-text call reads it. Each setting is logged, and observed when the session is recorded.
 */
import type { Act, Invocation } from '../config/index.js';
import {
  languageActHandler, languageControlFrom, observationOf, summarize, type LanguageControl, type LanguageObservation,
} from '../transcription/index.js';
import type { Telemetry } from './telemetry.js';

export interface WiredLanguage {
  control: LanguageControl;
  /** Applies a `reconfigure`; every other act passes by. */
  onAct: (act: Act) => void | Promise<void>;
}

export function wireLanguage(inv: Invocation, telemetry: Telemetry): WiredLanguage {
  const control = languageControlFrom(inv);
  const observe = (o: LanguageObservation): void => telemetry.observe('transcription-language', { ...o });
  console.log(`[bot] transcription language: ${summarize(control.get())} (invocation)`);
  observe(observationOf(control.get(), 'invocation'));
  return { control, onAct: languageActHandler(control, { observe }) };
}
