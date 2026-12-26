/**
 * Enter a Zoom meeting through the web client: open the page, wait until it offers the name field,
 * fill the form, and click Join. What happens after the click is admission.ts.
 *
 * The microphone permission is granted, not dismissed: without it Zoom gives the bot no audio from
 * the others. The bot then mutes itself in the preview.
 */
import { Page } from "playwright";
import { AdmissionError } from "../shared/admission";
import { log, callJoiningCallback, joinPolicy, BotConfig } from "../_host";
import { checkUiLocale } from "../shared/ui-locale";
import { redactMeetingUrl } from "../shared/url-redaction";
import { gotoMeetingPage } from "../shared/navigation";
import { personCanStepIn } from "../shared/debug-view";
import {
  zoomNameInputSelector, zoomJoinButtonSelector, zoomPreviewMuteSelector, zoomPreviewVideoSelector,
  zoomPermissionDismissSelector, zoomPasscodeInputSelector,
} from "./selectors";
import {
  readZoomPreJoinSnapshot, classifyZoomPreJoin, describeZoomPreJoin, isZoomSignInPage,
  readZoomJoinForm, describeZoomJoinForm, pressCloseOverZoomName,
} from "./prejoin-state";
import { ZOOM_BOT_WALL_MESSAGE } from "./admission";
import { buildZoomWebClientUrl } from "./url";

/** Reason codes that lead a typed pre-join failure's message (they ride into the run's last_error). */
export const ZOOM_PREJOIN_HELD = 'zoom_prejoin_held';
export const ZOOM_NAME_INPUT_MISSING = 'name_input_missing';
export const ZOOM_APP_ONLY = 'zoom_app_only';
/** Zoom showed its error page until the wait ran out, and its text did not say why. */
export const ZOOM_ERROR_PAGE = 'zoom_error_page';

/** How long after the click on Join to wait for Zoom's answer to a passcode; it came after 3 to 4 s. */
const PASSCODE_ANSWER_MS = 8000;

/** Zoom kept its Join button disabled, so the bot never asked to be let in. */
export const ZOOM_JOIN_DISABLED = 'join_disabled';

/** Drive the page from the invite link to the click on Join. Reports "joining" once the pre-join is up. */
export async function joinZoomMeeting(
  page: Page,
  meetingUrl: string,
  botName: string,
  botConfig: BotConfig,
): Promise<void> {
  if (!page) throw new Error('[Zoom Web] Page is required for web-based Zoom join');

  await openPreJoin(page, meetingUrl, botConfig);
  await callJoiningCallback(botConfig);
  await checkUiLocale(page, "zoom", "pre-join");

  await dismissCookieBanner(page);
  await grantAudioPermission(page);
  if (botConfig.authenticated) {
    // Signed-in pre-join uses the account identity — there may be no guest name field,
    // so don't block on it; just let the signed-in pre-join settle.
    log('[Zoom Web] Authenticated mode — signed-in pre-join; not waiting on a guest name field');
    await page.waitForTimeout(3000);
  } else {
    log('[Zoom Web] Pre-join name input present');
  }
  await fillPasscodeIfAsked(page, botConfig);
  await enterName(page, botName, botConfig);
  const enabled = await waitForJoinEnabled(page) || await fillFormAgain(page, botName, botConfig);
  await muteInPreview(page, botConfig);
  const pressed = await clickJoin(page);
  if (pressed) await endIfPasscodeRefused(page);
  else if (!enabled) await endIfFormStands(page);
}

/**
 * Open the web client and read the page until it shows the name field. Zoom's error page (a wrong link or a
 * host who has not started) and a hold page are waited out within join_policy zoom.hostNotStartedMaxWaitMs; a sign-in page
 * ends a guest's join at once. A signed-in bot does not need the name field.
 */
async function openPreJoin(page: Page, meetingUrl: string, botConfig: BotConfig): Promise<void> {
  // Authenticated mode: the caller hands in a persistent context already signed in to
  // Zoom (see @vexa/remote-browser). The signed-in web client uses the account identity
  // instead of a guest name, so we skip the guest name-entry flow below. THE EXPERIMENT:
  // does being a real signed-in user clear the "sign in to join / automated bots aren't
  // allowed / use Zoom RTMS" wall that blocks anonymous web joins?
  const authenticated = !!botConfig.authenticated;

  const webClientUrl = buildZoomWebClientUrl(meetingUrl, { passcode: botConfig.passcode });
  log(`[Zoom Web] Navigating to web client: ${redactMeetingUrl(webClientUrl)}`);

  // White-label / enterprise URLs (LFX, AWS Chime, Bloomberg-style portals) often render an extra
  // page in front of Zoom's pre-join: T&C consent, guest-name confirm, captcha, magic-link auth. The
  // bot can't automate those, but a human can VNC in and click through, so a non-canonical URL
  // (buildZoomWebClientUrl returned it as-is) gets portalNameInputTimeoutMs to reach the name field. Canonical zoom.us
  // URLs keep nameInputTimeoutMs — there is no portal layer to navigate.
  const isWhiteLabel = meetingUrl === webClientUrl && !meetingUrl.includes('/wc/');
  const nameInputTimeoutMs = isWhiteLabel ? joinPolicy().zoom.portalNameInputTimeoutMs : joinPolicy().zoom.nameInputTimeoutMs;
  if (!authenticated && isWhiteLabel) {
    log(`[Zoom Web] White-label URL — waiting up to ${nameInputTimeoutMs / 60000} min for pre-join name input ` +
        `(human can VNC in to click through any portal page).`);
  }

  // Read the page until it settles on the pre-join. Zoom replaces the first page client-side with
  // `…/join?wpk=…`, and what lives there may reload itself, so the page is read again on every poll
  // (prejoin-state.ts) — never once before the redirect.
  const startTime = Date.now();
  await gotoMeetingPage(page, webClientUrl, { waitUntil: 'domcontentloaded', timeout: 60000 });
  let navigatedAt = Date.now();
  let nameDeadline = navigatedAt + nameInputTimeoutMs;
  let lastHeadline: string | null = null;
  let appOnlySince: number | null = null;
  while (true) {
    await page.waitForTimeout(joinPolicy().zoom.prejoinPollMs);
    const snapshot = await readZoomPreJoinSnapshot(page);
    const state = classifyZoomPreJoin(snapshot);

    if (state.kind === 'name_field') break;

    // An organisation's own portal may offer the app next to its own steps, so there it is a page a
    // person can click through and not a verdict.
    if (state.kind === 'app_only' && !isWhiteLabel) {
      appOnlySince ??= Date.now();
      if (Date.now() - appOnlySince >= joinPolicy().zoom.appOnlySettleMs) {
        // PERMANENT: no web client may enter, so a re-spawn meets the same page.
        throw new AdmissionError('denial', `[Zoom Web] ${ZOOM_APP_ONLY}: Zoom lets only its own app into this meeting, which is what end-to-end encryption does; turn end-to-end encryption off for the meeting and send the bot again; ${describeZoomPreJoin(snapshot)}`);
      }
      continue;
    }
    appOnlySince = null;

    if (state.kind === 'bot_wall' && !authenticated) {
      throw new AdmissionError('denial', ZOOM_BOT_WALL_MESSAGE);
    }

    if (state.kind === 'auth_required' || state.kind === 'bot_wall') {
      if (!authenticated) {
        log('[Zoom Web] Sign-in page detected — meeting requires authenticated users');
        // PERMANENT: the host restricted entry to signed-in users and this bot has no session — a
        // re-spawn joins just as signed-out. Same sealed outcome the authenticated-mode dead-profile
        // path uses; the retry classifier already treats it as no-retry.
        throw new AdmissionError('auth_session_missing', '[Zoom Web] auth_required: meeting host has restricted entry to authenticated Zoom users; bot cannot join without a Zoom account session');
      }
      log('[Zoom Web] Authenticated mode: sign-in text present, proceeding (the persistent context should already carry a Zoom session)');
      break;
    }

    // Waited out: the error page may be a meeting that has not started yet. When the wait runs out, only what
    // the page said is reported.
    if (state.kind === 'error_page') {
      if (Date.now() - startTime >= joinPolicy().zoom.hostNotStartedMaxWaitMs) {
        throw new Error(`[Zoom Web] ${ZOOM_ERROR_PAGE}: Zoom showed its error page for the whole wait; it does not say whether the link is wrong or the meeting has not started; ${describeZoomPreJoin(snapshot)}`);
      }
      log(`[Zoom Web] Zoom shows its error page: a wrong link or a meeting not started yet (${describeZoomPreJoin(snapshot)}). Retrying in ${joinPolicy().zoom.hostNotStartedRetryMs / 1000}s...`);
      await page.waitForTimeout(joinPolicy().zoom.hostNotStartedRetryMs);
      await gotoMeetingPage(page, webClientUrl, { waitUntil: 'domcontentloaded', timeout: 60000 });
      navigatedAt = Date.now();
      nameDeadline = navigatedAt + nameInputTimeoutMs;
      continue;
    }

    if (state.kind === 'hold') {
      // The page reloads itself; waiting is the whole job. The name clock starts over once it leaves.
      if (state.headline !== lastHeadline) {
        log(`[Zoom Web] Zoom is holding the join on a self-refreshing page ("${state.headline}") — waiting for it to open (up to ${joinPolicy().zoom.hostNotStartedMaxWaitMs / 60000} min)`);
        lastHeadline = state.headline;
      }
      if (Date.now() - startTime >= joinPolicy().zoom.hostNotStartedMaxWaitMs) {
        // Host-side: the host's account stayed in another meeting for the whole wait. Same outcome as
        // a waiting room nobody answered (transient, a legitimate retry later).
        throw new AdmissionError('lobby_timeout', `[Zoom Web] ${ZOOM_PREJOIN_HELD}: Zoom held the join for ${joinPolicy().zoom.hostNotStartedMaxWaitMs / 60000} min on "${state.headline}"; ${describeZoomPreJoin(snapshot)}`);
      }
      nameDeadline = Date.now() + nameInputTimeoutMs;
      continue;
    }

    // pending: a redirect or a render is still in flight.
    if (authenticated && Date.now() - navigatedAt >= 2000 && isZoomSignInPage(snapshot)) {
      // The saved account is signed out. PERMANENT: the next bot restores the same session. A few
      // seconds are left for a sign-in that is only passing through.
      if (Date.now() - navigatedAt < joinPolicy().zoom.signedOutAfterMs) continue;
      throw new AdmissionError('auth_session_missing', `[Zoom Web] signed_out: Zoom sent the bot's saved account to its sign-in page; sign the account in again; ${describeZoomPreJoin(snapshot)}`);
    }
    if (authenticated && Date.now() - navigatedAt >= 2000) break; // signed-in pre-join may have no name field
    if (Date.now() >= nameDeadline) {
      throw new AdmissionError('join_failure', `[Zoom Web] ${ZOOM_NAME_INPUT_MISSING}: no pre-join name field ${Math.round(nameInputTimeoutMs / 1000)}s after the page loaded; ${describeZoomPreJoin(snapshot)}`);
    }
  }
}

/** Clear the cookie-consent banner of the classic client; left up, it covers the name field. */
async function dismissCookieBanner(page: Page): Promise<void> {
  // Dismiss the OneTrust cookie-consent banner if present.
  //
  // The CLASSIC web client (app.zoom.us/wc/join/<id>) renders a OneTrust
  // consent banner that overlays the pre-join card — verified via
  // document.elementFromPoint() over the name field returning
  // #onetrust-reject-all-handler. Left up, it intercepts pointer events so
  // the name input can't be focused and Join never enables. Accept (or fall
  // back to reject) to clear it. Harmless no-op on the React client, which
  // doesn't render this banner.
  for (const otSel of ['#onetrust-accept-btn-handler', '#onetrust-reject-all-handler']) {
    try {
      const otBtn = page.locator(otSel).first();
      if (await otBtn.isVisible({ timeout: 1500 })) {
        await otBtn.click();
        log(`[Zoom Web] Dismissed cookie-consent banner (${otSel})`);
        await page.waitForTimeout(400);
        break;
      }
    } catch { /* no banner — continue */ }
  }
}

/** Click "Allow" on the camera and microphone dialog, up to join_policy zoom.permissionDialogTries times. */
async function grantAudioPermission(page: Page): Promise<void> {
  // Handle the "Use microphone and camera" permission dialog(s).
  // Zoom shows this dialog up to twice (camera+mic, then mic-only).
  // ALL bots must click "Allow" to join the audio channel — without it, Zoom
  // never creates <audio> elements for other participants and an embedder's
  // capture pipeline gets no audio data. Recorder bots mute their mic in preview
  // (below) so they don't transmit, but they still need to join audio to RECEIVE.
  const permissionDialogTries = joinPolicy().zoom.permissionDialogTries;
  for (let attempt = 0; attempt < permissionDialogTries; attempt++) {
    try {
      // Click "Allow" to grant audio permission (needed to receive meeting audio)
      const allowBtn = page.locator('button:has-text("Allow")').first();
      const allowVisible = await allowBtn.isVisible({ timeout: 4000 });
      if (allowVisible) {
        await allowBtn.click();
        log(`[Zoom Web] Granted audio permission (attempt ${attempt + 1})`);
        await page.waitForTimeout(600);
        continue;
      }
      // Fallback: if "Allow" not found, check for dismiss button — but log a warning
      // since skipping audio permission means no audio capture
      const dismissBtn = page.locator(zoomPermissionDismissSelector).first();
      const visible = await dismissBtn.isVisible({ timeout: 1000 });
      if (visible) {
        log(`[Zoom Web] WARNING: No "Allow" button found, falling back to dismiss — audio capture may not work (attempt ${attempt + 1})`);
        await dismissBtn.click();
        await page.waitForTimeout(600);
      } else {
        break;
      }
    } catch {
      break;
    }
  }
}

/**
 * Fill the passcode field when the page shows one. Without a passcode the meeting can never be entered, so it ends
 * the join for good: a denial whose message leads with passcode_required.
 */
async function fillPasscodeIfAsked(page: Page, botConfig: BotConfig): Promise<void> {
  // Some meetings show a passcode-entry pre-join page that includes a
  // passcode input ABOVE the name input. If a passcode field is visible
  // and we have a passcode in botConfig, fill it. If a passcode field is
  // visible but we have NO passcode, fail fast with a structured reason —
  // the join button stays disabled forever and the bot would otherwise
  // sit on the pre-join page indefinitely.
  // A saved account that Zoom sent to its sign-in page sees that page's password field, which asks for no passcode.
  if (botConfig.authenticated && isZoomSignInPage(await readZoomPreJoinSnapshot(page))) return;
  const hasPasscodeField = await page.locator(zoomPasscodeInputSelector).first().isVisible({ timeout: 1000 }).catch(() => false);
  if (hasPasscodeField) {
    const passcode = botConfig.passcode || '';
    if (passcode) {
      await page.locator(zoomPasscodeInputSelector).first().fill(passcode);
      log(`[Zoom Web] Filled passcode field`);
    } else {
      throw new AdmissionError('denial', '[Zoom Web] passcode_required: meeting requires a passcode but botConfig.passcode is empty; pass passcode to the embedder or include ?pwd=... in the meeting URL');
    }
  }
}

/** Type the bot's name. A signed-in bot keeps the account's name and types only into an empty field. */
async function enterName(page: Page, botName: string, botConfig: BotConfig): Promise<void> {
  // Fill name using REAL keyboard events.
  //
  // Earlier versions used a "React-compatible native setter" trick that
  // synthetically dispatched input/change events. On the current Zoom Web
  // UI version (observed 2026-04-26 in meeting_id=29), that doesn't fully
  // satisfy Zoom's React form validation — the Join button stays disabled
  // (class="zm-btn preview-join-button disabled ..."), and Playwright's
  // 30s click retry loop times out with the failure mode:
  //   "<div class="preview-meeting-info">…</div> intercepts pointer events".
  //
  // Real keyboard events (focus + type) trigger Zoom's full input pipeline
  // including the validation that enables the Join button.
  if (botConfig.authenticated) {
    // Signed-in: keep the account identity. Leave any pre-filled name as-is; only type a
    // fallback if the field is unexpectedly empty (so the Join button can still enable).
    const nameField = page.locator(zoomNameInputSelector).first();
    if (await nameField.isVisible({ timeout: 1500 }).catch(() => false)) {
      const current = await nameField.inputValue().catch(() => '');
      if (current) {
        log(`[Zoom Web] Signed-in name pre-filled ("${current}") — using account identity`);
      } else {
        await nameField.click({ timeout: 5000 }).catch(() => {});
        await page.keyboard.type(botName, { delay: 30 });
        log(`[Zoom Web] Signed-in name field empty — typed fallback "${botName}"`);
      }
    } else {
      log('[Zoom Web] No name field — signed-in client uses the account name directly');
    }
  } else {
    await page.locator(zoomNameInputSelector).first().click({ timeout: 5000 }).catch(() => {});
    await page.locator(zoomNameInputSelector).first().fill('');
    await page.keyboard.type(botName, { delay: 30 });
    const held = (await readZoomJoinForm(page))?.nameLength;
    if (typeof held === 'number' && held < botName.length) log(`[Zoom Web] WARNING: the name field holds ${held} of ${botName.length} characters`);
    else log(`[Zoom Web] Name typed: "${botName}"`);
  }
}

/** Wait for Zoom to enable Join; where a person can act on the page, long enough for them to clear a captcha or a sign-in wall. Never throws; says whether Join is enabled. */
async function waitForJoinEnabled(page: Page): Promise<boolean> {
  // Wait for Zoom to enable the Join button. The CLASSIC web client gates
  // #joinBtn behind a Google reCAPTCHA ("I'm not a robot" + image challenge)
  // that an automated agent cannot clear — a human must solve it via noVNC.
  // When a reCAPTCHA frame is present in a debug session, which opens that view, the wait
  // is humanGateTimeoutMs. Any other bot has nobody to wait for, and admission.ts names the wall.
  // The React client (no captcha) enables the button within a second or two of typing.
  const captchaPresent = await page.locator('iframe[src*="recaptcha"]').first()
    .isVisible({ timeout: 500 }).catch(() => false);
  // Second human gate: some meetings hard-block anonymous bots with a "Sign in to
  // join / Automated bots aren't allowed … must use Zoom RTMS" modal. Join stays
  // disabled until a human signs in (e.g. as a real Zoom account) via noVNC.
  const signInWall = await page.locator(
    'text=/sign in to join|bots aren.?t allowed|must use Zoom RTMS/i'
  ).first().isVisible({ timeout: 500 }).catch(() => false);
  const humanGate = captchaPresent || signInWall;
  const waitForPerson = humanGate && personCanStepIn();
  const joinEnableTimeoutMs = waitForPerson ? joinPolicy().zoom.humanGateTimeoutMs : joinPolicy().zoom.joinEnableTimeoutMs;
  const which = signInWall ? 'sign-in / bots-not-allowed wall' : 'reCAPTCHA';
  if (humanGate && !waitForPerson) log(`[Zoom Web] ${which} is gating the Join button and nobody can reach this page to clear it — not waiting for a person`);
  if (waitForPerson) {
    log(`[Zoom Web] ⚠️ ${which} is gating the Join button — a HUMAN must clear it ` +
        `via noVNC (sign in as a Zoom account / solve the captcha). ` +
        `Holding the browser open up to ${joinEnableTimeoutMs / 60000} min for Join to become enabled...`);
  }
  return page.waitForFunction(
    (sel: string) => {
      const btn = document.querySelector(sel) as HTMLButtonElement | null;
      return !!btn && !btn.classList.contains('disabled') && !btn.disabled;
    },
    zoomJoinButtonSelector,
    { timeout: joinEnableTimeoutMs },
  ).then(() => { log('[Zoom Web] Join button enabled — proceeding to click'); return true; })
   .catch(() => { log('[Zoom Web] WARNING: Join button still disabled after wait'); return false; });
}

/**
 * Join stayed disabled. What the bot looked for only once may have come later: a cookie banner or a permission dialog over
 * the form, the passcode field, or the form drawn again, which empties it. Go through the form once more and wait again.
 * Says whether Join is enabled. On a page that refuses the bot (the wall for bots, a sign-in request, a captcha) nothing is
 * closed, typed or pressed here.
 */
async function fillFormAgain(page: Page, botName: string, botConfig: BotConfig): Promise<boolean> {
  const form = await readZoomJoinForm(page);
  if (!form || form.join === 'absent') return false;
  log(`[Zoom Web] The form with Join disabled: ${describeZoomJoinForm(form)}`);
  if (personCanStepIn()) return false;   // whoever watches this page may be typing in it
  if (form.join === 'ready') return true;
  if (form.refused || form.captcha) return false;
  await dismissCookieBanner(page);
  await grantAudioPermission(page);
  await closeCoverOverName(page);
  await fillPasscodeIfAsked(page, botConfig);
  if (form.nameLength !== null) await enterName(page, botName, botConfig);
  return waitForJoinEnabled(page);
}

/** Something over the name field takes the click and the keys. Close it once: by its own close button, else with Escape. */
async function closeCoverOverName(page: Page): Promise<void> {
  const form = await readZoomJoinForm(page);
  const cover = form?.coveredBy;
  if (!cover || form.refused || form.captcha) return;
  const closed = await page.evaluate(pressCloseOverZoomName, zoomNameInputSelector).catch(() => false);
  if (!closed) await page.keyboard.press('Escape').catch(() => {});
  await page.waitForTimeout(400);
  const left = (await readZoomJoinForm(page))?.coveredBy;
  log(`[Zoom Web] The name field was covered by ${cover}; ${closed ? 'pressed its close button' : 'pressed Escape'}; now covered by ${left ?? 'nothing'}`);
}

/**
 * After Join, a form that still shows its passcode field waits for Zoom's answer to the passcode. A wrong one brings the
 * form back with the field marked invalid; a right one takes the form away. A form without the field is not waited on.
 */
async function endIfPasscodeRefused(page: Page): Promise<void> {
  if (personCanStepIn() || (await readZoomJoinForm(page))?.passcode !== 'filled') return;
  const refused = await page.waitForFunction(
    (sel: string) => {
      const field = document.querySelector(sel);
      return !field ? 'gone' : field.getAttribute('aria-invalid') === 'true' ? 'refused' : null;
    },
    zoomPasscodeInputSelector,
    { timeout: PASSCODE_ANSWER_MS },
  ).then((answer) => answer.jsonValue()).then((answer) => answer === 'refused').catch(() => false);
  if (refused) throw new AdmissionError('denial', '[Zoom Web] password_wrong: Zoom did not accept the meeting passcode that the request or its link carried');
}

/**
 * After a click on a Join that was disabled: when the form still stands, the bot is not waiting for anybody, so the join
 * ends here, as a failed join and not as a refusal, and says what the form lacks. A wall or a sign-in request on the page is left to
 * admission.ts, which names it.
 */
async function endIfFormStands(page: Page): Promise<void> {
  if (personCanStepIn()) return;
  const form = await readZoomJoinForm(page);
  if (form?.join !== 'disabled' || form.refused) return;
  throw new AdmissionError('join_failure', `[Zoom Web] ${ZOOM_JOIN_DISABLED}: Zoom kept its Join button disabled, so the bot never asked to be let in; ${describeZoomJoinForm(form)}`);
}

/** Mute the microphone and stop the camera in the preview. A bot that speaks keeps its microphone on. */
async function muteInPreview(page: Page, botConfig: BotConfig): Promise<void> {
  // Ensure mic is muted in preview for recorder bots (they only need to receive audio).
  // Voice agent bots keep mic unmuted so Zoom grants audio access for TTS output.
  const isVoiceAgent = !!(botConfig as any).voiceAgentEnabled;
  if (!isVoiceAgent) {
    try {
      const muteBtn = page.locator(zoomPreviewMuteSelector);
      const muteAriaLabel = await muteBtn.getAttribute('aria-label');
      // "Mute" means currently unmuted → click to mute. "Unmute" means already muted → skip.
      if (muteAriaLabel === 'Mute') {
        await muteBtn.click();
        log('[Zoom Web] Muted microphone in preview (recorder bot — receive-only audio)');
      }
    } catch {
      log('[Zoom Web] Could not toggle preview mic (may already be muted)');
    }
  } else {
    log('[Zoom Web] Voice agent: keeping mic enabled in preview for TTS');
  }

  try {
    const videoBtn = page.locator(zoomPreviewVideoSelector);
    const videoAriaLabel = await videoBtn.getAttribute('aria-label');
    // "Stop Video" means video is on → click to stop. "Start Video" means already off → skip.
    if (videoAriaLabel === 'Stop Video') {
      await videoBtn.click();
      log('[Zoom Web] Stopped video in preview');
    }
  } catch {
    log('[Zoom Web] Could not toggle preview video (may already be off)');
  }
}

/** Click Join from inside the page: an overlay on the preview blocks an ordinary click. Says whether Join was enabled. */
async function clickJoin(page: Page): Promise<boolean> {
  // Click Join via DOM, bypassing Playwright's pointer-event interception
  // checks. Zoom's preview screen sometimes overlays a `.preview-meeting-info`
  // div on top of the Join button — Playwright's `.click()` waits for the
  // element to become hit-testable (no overlapping z-index intercepting
  // pointer events) and times out after 30s. Calling `.click()` programmatically
  // via the DOM bypasses that hit-test entirely; the underlying React handler
  // fires regardless of overlapping elements.
  log('[Zoom Web] Clicking Join (DOM-direct)...');
  const clicked = await page.evaluate((sel: string) => {
    const btn = document.querySelector(sel) as HTMLButtonElement | null;
    if (!btn) return false;
    if (btn.classList.contains('disabled') || btn.disabled) return false;
    btn.click();
    return true;
  }, zoomJoinButtonSelector);
  if (!clicked) {
    log('[Zoom Web] WARNING: Join button not clickable via DOM (still disabled?); falling back to Playwright click...');
    const joinBtn = page.locator(zoomJoinButtonSelector);
    await joinBtn.waitFor({ state: 'visible', timeout: 10000 });
    await joinBtn.click({ force: true, timeout: 10000 });
  }
  log('[Zoom Web] Join clicked — waiting for meeting to load...');

  // Wait a moment for page transition
  await page.waitForTimeout(3000);
  return clicked;
}
