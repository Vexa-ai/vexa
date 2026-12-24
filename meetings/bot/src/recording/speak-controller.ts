/**
 * The speak queue — turns acts.v1 `speak` / `speak_stop` into audible speech in the call (#1866 C3).
 *
 * Pure: the meeting-UI mic and the TTS player are injected ports, so every rule here is provable
 * without a browser or PulseAudio (speak-controller.test.ts). capture/speak.ts supplies the real
 * ports — the page's mic control and tts-playback.ts — and nothing else.
 *
 * The rules:
 *   • One utterance plays at a time, first in first out. At most MAX_PENDING wait behind it; one more
 *     is dropped and logged, never played late. Acts arrive fire-and-forget (adapters/acts-redis), so
 *     without this two `speak`s would talk over each other.
 *   • `stop()` clears the queue, then stops the playback — stopping always works.
 *   • The meeting-UI mic is READ before it is clicked, never toggled blind. If it cannot be confirmed
 *     on, nothing plays (`mic_unverified`): the audio would not be heard anyway. After every utterance
 *     the bot confirms it is off again, and says when it cannot (`mic_off_unverified`; the PulseAudio
 *     source is muted at rest regardless).
 *   • The PulseAudio source is open only from before the mic is read until it is off again: Meet can hide
 *     the mic control of a muted source, and brings it back a moment after the source opens.
 *   • Zoom: the join leaves the UI mic on for a voice bot (Zoom grants audio only then), and it stays on
 *     between lines; the PulseAudio mute keeps the bot silent. Before a line the mic is read: found off, it
 *     is clicked once, and nothing plays if it stays off. Zoom's button cannot always be read; the line then
 *     plays, and ends as `played` with what was read before and after it. `done` means read as on both times.
 *   • Every line names the utterance's id (the `request_id` meeting-api answered with); none carries
 *     the spoken text, which is meeting content.
 */

export type MicState = 'on' | 'off' | 'unknown';

/** The meeting-UI microphone control. */
export interface MicPort {
  read(): Promise<MicState>;
  /** Click the control once. The caller reads the state again to learn what the click did. */
  toggle(): Promise<void>;
  /** The labels of the mic-like controls the page shows, logged when the mic cannot be read. */
  describe?(): Promise<string[]>;
}

export type TtsFailure = 'tts_not_configured' | `tts_http_${number}` | 'tts_unreachable' | 'stopped' | 'playback_failed';
export type TtsOutcome = { ok: true; ms: number } | { ok: false; reason: TtsFailure };

/** Synthesizes and plays one utterance into the bot's mic (tts-playback.ts). */
export interface TtsPort {
  play(text: string, voice?: string): Promise<TtsOutcome>;
  /** Play a complete base64 WAV through the bot's virtual microphone. */
  playAudio(audioBase64: string): Promise<TtsOutcome>;
  /** Kill any playback in flight and mute the PulseAudio chain. */
  stop(): void;
}

export interface SpeakController {
  speak(text: string, voice?: string, id?: string): Promise<void>;
  /** Play caller-rendered WAV audio through the same virtual microphone. */
  speakAudio(audioBase64: string, id?: string): Promise<void>;
  stop(): Promise<void>;
}

/** Utterances that may wait behind the one playing. */
export const MAX_PENDING = 3;

export interface SpeakQueueOptions {
  /** `inv.voiceAgentEnabled`: a bot spawned without it never speaks (the second lock behind meeting-api's 409). */
  enabled: boolean;
  platform: string;
  mic: MicPort;
  /** Mute or open the PulseAudio source the browser captures. */
  muteSource(muted: boolean): void;
  tts: TtsPort;
  log?: (line: string) => void;
  /** How long a clicked mic control gets to show its new state before it is read again. */
  settleMs?: number;
}

interface Utterance {
  /** What the started line says about its length: never the words. */
  size: string;
  play: () => Promise<TtsOutcome>;
  id: string;
  done: () => void;
}

/** What a mic control's `aria-label` (or `aria-pressed`) says about the mic. The label names the
 *  ACTION the button performs: "Turn off microphone" / "Mute" is shown while the mic is on. */
export function micStateFromControl(label: string | null | undefined, pressed: string | null | undefined): MicState {
  const l = (label ?? '').toLowerCase();
  if (/\bunmute\b|turn on (the )?mic(rophone)?\b|turn on audio|start (my )?audio/.test(l)) return 'off';
  if (/\bmute\b|turn off (the )?mic(rophone)?\b|turn off audio/.test(l)) return 'on';
  void pressed; // `aria-pressed` means "muted" on some builds and "on" on others: never guessed from alone.
  return 'unknown';
}

let seq = 0;
const nextId = () => `local-${Date.now().toString(36)}-${(++seq).toString(36)}`;

export function createSpeakQueue(o: SpeakQueueOptions): SpeakController {
  const log = o.log ?? ((l: string) => console.log(l));
  const settle = () => new Promise<void>((r) => setTimeout(r, o.settleMs ?? 400));
  const leaveUiMic = o.platform === 'zoom';
  const pending: Utterance[] = [];
  let current: Utterance | null = null;
  // Bumped by stop(): an utterance started before the stop ends as `stopped`, whatever its playback said.
  let generation = 0;

  const readMic = (): Promise<MicState> => o.mic.read().catch((): MicState => 'unknown');
  const shown = (state: MicState): string => (state === 'unknown' ? 'unreadable' : state);

  /** What was read at first, and at the end: one click at most, and only on a control read as the other state. */
  const ensureMic = async (want: 'on' | 'off'): Promise<{ first: MicState; state: MicState }> => {
    const first = await readMic();
    let state = first;
    if (state === want || state === 'unknown') return { first, state };
    await o.mic.toggle().catch(() => { /* the reads below decide */ });
    // Meet sometimes relabels the toggle well after the click: re-read (never re-click) for ~2 s.
    for (let i = 0; i < 5 && state !== want; i++) {
      await settle();
      state = await readMic();
    }
    return { first, state };
  };

  /** Open the source and give the page up to ~4 s to show its mic control again. */
  const openSource = async (): Promise<void> => {
    o.muteSource(false);
    if (leaveUiMic) return;
    for (let i = 0; i < 10 && (await readMic()) === 'unknown'; i++) await settle();
  };

  const micOff = async (id: string): Promise<void> => {
    if (leaveUiMic) return;
    log((await ensureMic('off')).state === 'off' ? `[bot] speak id=${id} mic=off` : `[bot] speak id=${id} mic_off_unverified`);
  };

  const run = async (u: Utterance): Promise<void> => {
    const gen = generation;
    log(`[bot] speak id=${u.id} started ${u.size}`);
    await openSource();
    const { first, state: before } = await ensureMic('on');
    const plays = before === 'on' || (leaveUiMic && before === 'unknown');
    if (!plays) log(`[bot] speak id=${u.id} failed reason=mic_unverified`);
    if (before !== 'on') {
      const labels = await o.mic.describe?.().catch(() => [] as string[]);
      if (labels) log(`[bot] speak id=${u.id} mic_controls=${JSON.stringify(labels)}`);
    }
    if (!plays) {
      await micOff(u.id);
      return;
    }
    if (gen !== generation) {
      log(`[bot] speak id=${u.id} failed reason=stopped`);
      await micOff(u.id);
      return;
    }
    const outcome = await u.play().catch((): TtsOutcome => ({ ok: false, reason: 'playback_failed' }));
    if (gen !== generation && outcome.ok) log(`[bot] speak id=${u.id} failed reason=stopped`);
    else if (outcome.ok) {
      const after = leaveUiMic ? await readMic() : 'on';
      if (before === 'on' && after === 'on') log(`[bot] speak id=${u.id} done ms=${outcome.ms}`);
      else log(`[bot] speak id=${u.id} played ms=${outcome.ms} mic_before=${first === 'off' && before === 'unknown' ? 'off_then_unreadable' : shown(before)} mic_after=${shown(after)}`);
    }
    else log(`[bot] speak id=${u.id} failed reason=${outcome.reason}`);
    await micOff(u.id);
  };

  const drain = async (): Promise<void> => {
    while (pending.length) {
      const u = pending.shift()!;
      current = u;
      try { await run(u); } finally { current = null; o.muteSource(true); u.done(); }
    }
  };

  const enqueue = (size: string, play: () => Promise<TtsOutcome>, id?: string): Promise<void> => {
    const uid = id && id.trim() ? id : nextId();
    if (!o.enabled) {
      log('[bot] speak ignored: voiceAgentEnabled is false');
      log(`[bot] speak id=${uid} failed reason=disabled`);
      return Promise.resolve();
    }
    const busy = current !== null || pending.length > 0;
    if (busy && pending.length >= MAX_PENDING) {
      log(`[bot] speak dropped id=${uid} reason=queue_full`);
      return Promise.resolve();
    }
    return new Promise<void>((done) => {
      pending.push({ size, play, id: uid, done });
      if (!busy) void drain();
    });
  };

  return {
    speak: (text, voice, id) =>
      enqueue(`chars=${text.length}`, () => o.tts.play(text, voice && voice !== 'auto' ? voice : undefined), id),
    speakAudio: (audioBase64, id) =>
      enqueue(`audio_base64_chars=${audioBase64.length}`, () => o.tts.playAudio(audioBase64), id),
    async stop(): Promise<void> {
      if (!o.enabled) return;
      generation++;
      const cleared = pending.splice(0);
      for (const u of cleared) { log(`[bot] speak id=${u.id} failed reason=stopped`); u.done(); }
      log(`[bot] speak_stop cleared=${cleared.length}`);
      o.tts.stop();
      // Nothing playing: still leave the mic off. Something playing: its own run does that.
      // Zoom's mic control stays on between lines, so there the source stays shut.
      if (current === null) {
        if (!leaveUiMic) await openSource();
        if (current === null) await micOff('none');
        if (current === null) o.muteSource(true);       // a line that started meanwhile closes it itself
      }
    },
  };
}
