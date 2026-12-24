/**
 * The bot speaks: the meeting page's microphone button, and the player behind the microphone.
 */
import type { Page } from '@vexa/remote-browser';
import { micButtonSelectors } from '@vexa/join';
import type { Invocation } from '../config/index.js';
import { createTtsPlayback, setMicSourceMuted } from '../recording/tts-playback.js';
import { createSpeakQueue, micStateFromControl, type MicPort, type MicState, type SpeakController } from '../recording/speak-controller.js';
import { meetingFrame } from './meeting-frame.js';

/**
 * The SPEAK path — inject TTS audio into the bot's mic.  // L4 (O6/VM).
 *
 * A PulseAudio chain `tts_sink → virtual_mic` is what Chromium captures as its microphone
 * (entrypoint.sh, Lite's vexa-bot-launch). The queue and its rules — one utterance at a time, a
 * capped queue, stop clears it, the meeting-UI mic READ before it is clicked, ids on every line — are
 * speak-controller.ts (#1866 C3). This half supplies its two ports: the page's mic control (the join
 * module's per-platform selectors, read in the page, judged by `micStateFromControl`) and the TTS
 * player (tts-playback.ts). Speaking is gated on inv.voiceAgentEnabled.
 */
export function createSpeakController(page: Page, inv: Invocation): SpeakController {
  const selectors = micButtonSelectors(inv.platform);
  // Zoom hides its toolbar a few seconds after the pointer stops; the hidden button still says the mic's state.
  const hidden = inv.platform === 'zoom';
  // Runs IN THE BROWSER; reach the DOM via globalThis (no DOM types in this Node-typed file). Every
  // control the selectors match (only visible ones, but on Zoom), in a stable order, with what its label says.
  const controls = async () => (await meetingFrame(page, inv)).evaluate(({ sels, hidden }: { sels: string[]; hidden: boolean }) => {
    const doc = (globalThis as any).document;
    const seen = new Set<unknown>();
    const out: { label: string; pressed: string | null }[] = [];
    for (const sel of sels) {
      for (const el of Array.from(doc?.querySelectorAll(sel) ?? []) as any[]) {
        if (seen.has(el)) continue;
        seen.add(el);
        const r = el.getBoundingClientRect?.();
        if (!hidden && r && (r.width === 0 || r.height === 0)) continue;
        out.push({ label: el.getAttribute('aria-label') || el.getAttribute('data-tooltip') || '',
                   pressed: el.getAttribute('aria-pressed') });
      }
    }
    return out;
  }, { sels: selectors, hidden }).catch(() => [] as { label: string; pressed: string | null }[]);

  // The mic toggle is the first control whose label says on or off (Meet's device-settings button
  // also mentions the microphone and says neither).
  const mic: MicPort = {
    async read(): Promise<MicState> {
      for (const c of await controls()) {
        const state = micStateFromControl(c.label, c.pressed);
        if (state !== 'unknown') return state;
      }
      return 'unknown';
    },
    async toggle(): Promise<void> {
      const states = (await controls()).map((c) => micStateFromControl(c.label, c.pressed));
      const index = states.findIndex((s) => s !== 'unknown');
      if (index < 0) return;
      await (await meetingFrame(page, inv)).evaluate(({ sels, index, hidden }: { sels: string[]; index: number; hidden: boolean }) => {
        const doc = (globalThis as any).document;
        const seen = new Set<unknown>();
        const visible: any[] = [];
        for (const sel of sels) {
          for (const el of Array.from(doc?.querySelectorAll(sel) ?? []) as any[]) {
            if (seen.has(el)) continue;
            seen.add(el);
            const r = el.getBoundingClientRect?.();
            if (!hidden && r && (r.width === 0 || r.height === 0)) continue;
            visible.push(el);
          }
        }
        visible[index]?.click();
      }, { sels: selectors, index, hidden }).catch(() => { /* the next read decides */ });
    },
    // Every visible button that mentions the mic, audio or mute — wider than the selectors, so a
    // relabelled toggle still shows up in the log. On Zoom only the bot's own button, hidden or not: the
    // participants panel's buttons can carry people's names.
    describe: async () => hidden ? (await controls()).map((c) => c.label.slice(0, 80)) : (await meetingFrame(page, inv)).evaluate(() => {
      const doc = (globalThis as any).document;
      return (Array.from(doc?.querySelectorAll('button,[role="button"]') ?? []) as any[])
        .filter((el) => { const r = el.getBoundingClientRect?.(); return !r || (r.width > 0 && r.height > 0); })
        .map((el) => String(el.getAttribute('aria-label') || el.getAttribute('data-tooltip') || '').slice(0, 80))
        .filter((l) => /mic|audio|mute/i.test(l))
        .slice(0, 10);
    }).catch(() => [] as string[]),
  };

  return createSpeakQueue({
    enabled: !!inv.voiceAgentEnabled,
    platform: inv.platform,
    mic,
    muteSource: (muted) => setMicSourceMuted(muted, (m) => console.log(`[bot] ${m}`)),
    tts: createTtsPlayback((m) => console.log(`[bot] ${m}`)),
  });
}

export type { SpeakController } from '../recording/speak-controller.js';
