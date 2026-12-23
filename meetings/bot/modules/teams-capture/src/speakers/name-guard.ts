/**
 * The rule for what text may become a display name, and what counts as the same person.
 *
 * Every name the module ever reports passes isTeamsDisplayNameCandidate, whichever part of the
 * page it was read from. A refused string yields no name; nothing falls back to a guess.
 */

const TEAMS_CONTROL_LABELS = new Set([
  'more_vert', 'mic_off', 'mic', 'videocam', 'videocam_off',
  'present_to_all', 'devices', 'speaker', 'speakers', 'microphone',
  'camera', 'camera_off', 'share', 'chat', 'participant', 'user',
  'mute', 'unmute',
].map(value => value.replace(/[_\s-]+/g, ' ')));
/** A call timer: 12:34 or 1:02:03. */
const TEAMS_TIMER_LABEL = /^(?:\d{1,2}:)?\d{1,2}:\d{2}$/;

/** Text that starts with a clock time is a timestamp line, not a name. */
const TEAMS_CLOCK_PREFIX = /^\d{1,2}:\d{2}/;

/** kebab-case, snake_case, camelCase, or digits only. */
const TEAMS_MACHINE_TOKEN =
  /^(?:[a-z0-9]+(?:[-_][a-z0-9]+)+|[a-z][a-z0-9]*(?:[A-Z][a-z0-9]*)+|\d+)$/;

/** One all-lowercase word: an icon name or a handle, unless the participants panel vouches for it. */
const TEAMS_UNCANONICAL_BARE_HANDLE = /^\p{Ll}[\p{Ll}\p{M}\p{Nd}]*$/u;

const TEAMS_PLACEHOLDER_NAMES = new Set([
  'unknown user', 'unknown', 'unknown participant', 'guest', 'guest user',
  'anonymous', 'anonymous user', 'participant', 'unidentified',
  'unbekannter benutzer', 'unbekannter teilnehmer', 'gast',
  'utilisateur inconnu', 'invite', 'invité',
  'usuario desconocido', 'invitado',
  'utente sconosciuto', 'ospite',
  'onbekende gebruiker', 'gebruiker',
  'okand anvandare', 'okänd användare',
  'nieznany uzytkownik', 'nieznany użytkownik',
  'неизвестный пользователь', 'гость', 'участник',
  'usuario desconhecido', 'convidado',
  'bilinmeyen kullanıcı', 'misafir',
]);

/**
 * The form two display names are compared in to decide "same participant".
 *
 * Teams appends qualifiers and collision suffixes ("Name (Guest) 2") depending on how someone
 * joined; they are peeled until nothing changes, then the rest is lowercased. Used for comparison
 * only: the name shown keeps its suffix exactly as Teams wrote it.
 */
export function normalizeDisplayNameForIdentity(value: string): string {
  let normalized = String(value || '').trimEnd();
  // Teams can stack a collision suffix after a qualifier ("Name (Guest) 2"). Peel until stable so
  // the order in which Teams appended the decorations cannot change identity equality.
  for (;;) {
    const previous = normalized;
    normalized = normalized
      .replace(/\s*\((?:unverified|guest|bot|external|extern|invit[ée]|gast|gość|гость|外部)\)\s*$/giu, '')
      .replace(/\s+\(\d+\)\s*$/, '')
      .replace(/\s+\d+$/, '')
      .trimEnd();
    if (normalized === previous) break;
  }
  return normalized.trim().toLowerCase();
}

/** Is this the name a bot gets when none was chosen (`VexaBot-` and six hex digits)? Exact on
 *  purpose: "bot" and "assistant" also occur in people's names and prove nothing. */
export function isGeneratedDefaultBotDisplayName(value: string): boolean {
  return /^vexabot-[0-9a-f]{6}$/iu.test(normalizeDisplayNameForIdentity(value));
}

/** Is `name` the local participant, whatever qualifier Teams added to it? */
export function isSelfDisplayName(name: string, selfName: string | undefined): boolean {
  const self = normalizeDisplayNameForIdentity(selfName || '');
  if (!self) return false;
  return normalizeDisplayNameForIdentity(name) === self;
}

/** What the caller knows about where a candidate string was read. Only the bare-lowercase rule
 *  consults it; every other refusal is a property of the string. */
export interface TeamsNameCandidateContext {
  /** The string was read from the participants panel, which lists participants and nothing else. */
  rosterAuthoritative?: boolean;
  /** Names the participants panel showed this scan; they vouch for the same string on a tile. */
  rosterNames?: Iterable<string>;
}

/** Does the participants panel show this same person? */
function isRosterCorroborated(value: string, ctx?: TeamsNameCandidateContext): boolean {
  if (!ctx) return false;
  if (ctx.rosterAuthoritative) return true;
  if (!ctx.rosterNames) return false;
  const wanted = normalizeDisplayNameForIdentity(value);
  if (!wanted) return false;
  for (const name of ctx.rosterNames) {
    if (normalizeDisplayNameForIdentity(name) === wanted) return true;
  }
  return false;
}

/**
 * May this text be shown as a participant's name?
 *
 * Refused, as whole normalized strings (never substrings, so Michael and Micah survive "mic"):
 * a control label, a call timer or clock, a placeholder such as "Unknown user" in any listed
 * language, a machine token (kebab, snake or camel case, digits only), the default generated bot
 * name, and a bare lowercase handle unless the participants panel shows the same name.
 */
export function isTeamsDisplayNameCandidate(value: string, ctx?: TeamsNameCandidateContext): boolean {
  const candidate = value.trim();
  if (candidate.length <= 1 || candidate.length >= 50) return false;
  const normalized = candidate.toLowerCase().replace(/[_\s-]+/g, ' ');
  // A placeholder is rejected with its qualifier stripped too, so "Unknown user (Guest)" cannot
  // walk through the door its bare form is refused at.
  if (TEAMS_PLACEHOLDER_NAMES.has(normalized)) return false;
  if (TEAMS_PLACEHOLDER_NAMES.has(normalizeDisplayNameForIdentity(candidate))) return false;
  if (isGeneratedDefaultBotDisplayName(candidate)) return false;
  if (TEAMS_UNCANONICAL_BARE_HANDLE.test(candidate) && !isRosterCorroborated(candidate, ctx)) return false;
  return !TEAMS_CONTROL_LABELS.has(normalized)
    && !TEAMS_TIMER_LABEL.test(normalized)
    && !TEAMS_CLOCK_PREFIX.test(normalized)
    && !TEAMS_MACHINE_TOKEN.test(candidate);
}
