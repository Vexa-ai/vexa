// Nextcloud Talk selectors. Class names only: the UI follows the bot account's language.
// src/shared/tests/selector-validity.test.ts gates the `*Selectors` arrays.

// "Join call" on a running call. The idle-room "Start call" is deliberately absent: the bot never
// starts a call.
export const talkJoinCallSelectors: string[] = [
  'button.join-call',
];

// The join button of the device-check dialog Talk shows before joining.
export const talkDialogJoinSelectors: string[] = [
  '.modal-mask button.join-call',
  '.modal-mask .join-call button',
];

// The device dialog's mic and camera toggles.
export const talkDialogToggleSelector = '.media-settings__toggles button';

// In-call local media controls; the ON state shows the plain icon, OFF a crossed-out one.
export const talkAudioControlSelector = '.audio-control-button';
export const talkVideoControlSelector = '.video-control-button';
export const talkMicOnIconSelector = '.microphone-icon';
export const talkCameraOnIconSelector = '.video-icon';

// Renders only inside the call view.
export const talkLeaveCallSelectors: string[] = [
  'button.leave-call',
];

// A remote participant's tile: its <video> holds that participant's audio track, also with the
// camera off. Read by the capture bridge to name per-track channels.
export const talkTileSelector = '.video-container';
export const talkTileNameSelector = '.participant-name';
