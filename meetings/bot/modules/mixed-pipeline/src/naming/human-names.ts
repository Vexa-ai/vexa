/**
 * Which display names can never be a person: the placeholders a platform shows when it does not
 * know someone, and our own bot.
 *
 * A placeholder that reaches the transcript looks attributed, so nothing downstream asks again;
 * that is worse than an honest blank. The capture side filters these too; they are checked again
 * here because elimination names a track by "nothing else it could be", and that argument only
 * holds if everything that remains is a person.
 */

/** What the platform shows for somebody it cannot identify, in the languages it ships. */
const PLACEHOLDER_NAMES: ReadonlySet<string> = new Set([
  'unknown user', 'unknown', 'unknown participant', 'guest', 'guest user', 'anonymous',
  'anonymous user', 'participant', 'unidentified', 'unbekannter benutzer', 'gast',
  'utilisateur inconnu', 'invite', 'invité', 'usuario desconocido', 'invitado',
  'utente sconosciuto', 'ospite', 'onbekende gebruiker', 'okänd användare',
  'nieznany użytkownik', 'неизвестный пользователь', 'гость', 'участник',
]);

/** Parenthesised suffixes that qualify an identity without changing who it is: "Ana (Guest)". */
const IDENTITY_QUALIFIERS: ReadonlySet<string> = new Set([
  'unverified', 'guest', 'bot', 'external', 'extern', 'invite', 'invité', 'gast', 'gość', 'гость', '外部',
]);

/** The exact name the API gives a bot when the caller supplies none. Only this reserved shape is
 *  recognised; role words such as "bot" or "assistant" are not, because people carry them. */
const GENERATED_DEFAULT_BOT_ID = /^vexabot-[0-9a-f]{6}$/iu;

/** Who we are in this meeting, so our own name is never mistaken for a participant's. */
export interface SelfIdentity {
  /** Our display name, normalized for identity. Empty when unknown. */
  name: string;
  /** Its first word. Every bot of one deployment derives its name from the same configured stem,
   *  so the stem recognises a second bot of ours that the full name would take for a person. */
  stem: string;
}

/** Build our identity from the configured display name. */
export function selfIdentity(selfName: string | undefined): SelfIdentity {
  const name = normalizeNameForIdentity(selfName ?? '');
  return { name, stem: name.split(' ')[0] };
}

/** A name reduced to who it identifies: trailing qualifiers, "(2)" and " 2" duplicates removed,
 *  lowercased. For comparison only, never for display. */
export function normalizeNameForIdentity(value: string): string {
  let name = String(value || '').trimEnd();
  for (;;) {
    const before = name;
    name = withoutParenthesis(name, (inside) => IDENTITY_QUALIFIERS.has(inside.toLowerCase()) || isDigits(inside));
    name = withoutTrailingNumber(name);
    if (name === before) return name.trim().toLowerCase();
  }
}

/** True when no human can be published under this name: empty, a placeholder, our own name, or
 *  (when `requireCanonicalDisplayName`) a bare all-lowercase handle. Applied on every naming path. */
export function unnameable(name: string, self: SelfIdentity, requireCanonicalDisplayName: boolean): boolean {
  const id = normalizeNameForIdentity(name);
  const shown = name.trim();
  return !id
    || (requireCanonicalDisplayName && /^\p{Ll}[\p{Ll}\p{M}\p{Nd}]*$/u.test(shown))
    || PLACEHOLDER_NAMES.has(id)
    || PLACEHOLDER_NAMES.has(shown.toLowerCase())
    || id === self.name;
}

/** True when this name is one of our own kind: the default bot id, or a name starting with our
 *  stem. Asked of roster names only; a person with that name can still be named by direct evidence. */
export function botFamily(name: string, self: SelfIdentity): boolean {
  const id = normalizeNameForIdentity(name);
  return GENERATED_DEFAULT_BOT_ID.test(id) || (self.stem !== '' && id.split(' ')[0] === self.stem);
}

// These scan by hand, not by regular expression: a name comes from a stranger, and a pattern for "a suffix
// after any amount of space" can be made to backtrack for a very long time.

const isDigits = (value: string): boolean => /^[0-9]+$/.test(value);

/** "Ana (Guest)" → "Ana", when `accepts` recognises what stands in the parentheses. */
function withoutParenthesis(value: string, accepts: (inside: string) => boolean): string {
  const name = value.trimEnd();
  if (!name.endsWith(')')) return name;
  const open = name.lastIndexOf('(');
  if (open <= 0 || !/\s/u.test(name[open - 1])) return name;
  return accepts(name.slice(open + 1, -1)) ? name.slice(0, open).trimEnd() : name;
}

/** "Ana 2" → "Ana". */
function withoutTrailingNumber(value: string): string {
  let start = value.length;
  while (start > 0 && isDigits(value[start - 1])) start--;
  if (start === value.length || start === 0 || !/\s/u.test(value[start - 1])) return value;
  return value.slice(0, start).trimEnd();
}
