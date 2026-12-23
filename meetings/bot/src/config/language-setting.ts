/**
 * The transcription-language setting as a rule: which values are valid, and which mode a valid one names
 * (transcription-language.v1).
 *
 * The invocation carries a setting at start and a `reconfigure` act may replace it while the bot runs. Both are
 * held to the rule here, so what is refused at start is refused later too.
 */

/** A language code as transcription-language.v1 states it. */
export const LANGUAGE_CODE = /^[a-z]{2,3}$/;

export interface LanguageSetting {
  readonly language: string | null;
  readonly allowedLanguages: readonly string[];
}

export type LanguageMode = 'auto' | 'forced' | 'restricted';

export function modeOf(s: LanguageSetting): LanguageMode {
  if (s.allowedLanguages.length > 0) return 'restricted';
  return s.language ? 'forced' : 'auto';
}

/** Why a setting is off-contract, or null when it is valid. */
export function settingProblem(s: { language?: unknown; allowedLanguages?: unknown }): string | null {
  const { language, allowedLanguages } = s;
  if (language !== undefined && language !== null) {
    if (typeof language !== 'string' || !LANGUAGE_CODE.test(language)) {
      return `language ${JSON.stringify(language)} is not a language code (${LANGUAGE_CODE.source})`;
    }
  }
  if (allowedLanguages !== undefined) {
    if (!Array.isArray(allowedLanguages)) return `allowedLanguages ${JSON.stringify(allowedLanguages)} is not an array`;
    for (const code of allowedLanguages) {
      if (typeof code !== 'string' || !LANGUAGE_CODE.test(code)) {
        return `allowedLanguages entry ${JSON.stringify(code)} is not a language code (${LANGUAGE_CODE.source})`;
      }
    }
    if (typeof language === 'string' && allowedLanguages.length > 0 && !allowedLanguages.includes(language)) {
      return `language "${language}" is not in allowedLanguages [${allowedLanguages.join(',')}]`;
    }
  }
  return null;
}
