/**
 * The door of aloneness/: deciding, from what the bot hears and what the page shows, that nobody is left in the
 * meeting, and telling an empty room from a bot that has stopped hearing.
 */
export { createRemoteAudioActivityTap, type RemoteAudioActivitySource, type RemoteAudioActivityTap } from './activity-tap.js';
export type { RosterScan } from './roster.js';
export { captureFaultLeaveFault, createSilenceAlonenessSource, type CaptureFaultIncident } from './monitor.js';
export { createDeafLaneMonitor, deafLaneFault, type DeafLaneIncident, type DeafLaneMonitor } from './deaf-lane-monitor.js';
export { NEVER_HEARD_WINDOW_MS, resolveNeverHeardWindowMs } from './never-heard.js';
export { PEOPLE_STILL_HERE_WINDOW_MS, resolvePeopleStillHereWindowMs } from './people-still-here.js';
export { resolveAloneSilenceWindowMs } from './silence-window.js';
