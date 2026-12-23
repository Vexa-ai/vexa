/**
 * Who may open the local microphone ("You", channel 1000) on a meeting tab.
 *
 * Google Meet captures it in-page with the participants. Zoom and Teams run on the tab's
 * audio, and the microphone is added only when the person has switched it on: opening it
 * records someone, so an unset or malformed setting means off. YouTube has no local speaker.
 */
export const MIC_SETTING = 'captureMic';

/** The microphone's channel, clear of the 0-based participant channels and the tab audio (999). */
export const MIC_INDEX = 1000;

const OPT_IN = new Set(['zoom', 'teams']);

export const hasOptInMic = (platform: string | null | undefined): boolean => !!platform && OPT_IN.has(platform);

/** `setting` is the raw stored value: only an explicit `true` opens the microphone. */
export const micAllowed = (platform: string | null | undefined, setting: unknown): boolean =>
  hasOptInMic(platform) && setting === true;
