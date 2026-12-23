/**
 * Google Meet: knock on a meeting, wait to be let in, notice being removed, leave.
 *
 * The one door of this folder. The join driver imports from here and nowhere deeper.
 */
export { joinGoogleMeeting } from "./join";
export { AuthSessionError } from "./signed-in-lobby";
export { knockUntilGoogleAccepts, googleKnockConfig, GoogleJoinRefusedError, GoogleKnockExpiredError, GOOGLE_JOIN_REFUSED, GOOGLE_GUEST_BLOCKED } from "./refusal";
export { waitForGoogleMeetingAdmission } from "./admission";
export { checkForGoogleAdmissionSilent } from "./admission-signals";
export { startGoogleRemovalMonitor } from "./removal";
export { prepareForRecording, leaveGoogleMeet } from "./leave";
