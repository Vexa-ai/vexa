/** Caption renderers as Teams draws them for a host and for a guest, and the real reader on a clock the test moves. */
import { e, installStillPage, setDoc, t, type FakeEl } from '../../tests/fake-dom.js';
import { createTeamsCaptions, type TeamsCaptionEvent, type TeamsCaptionObservation } from '../../index.js';

installStillPage();

// ── Caption DOM fixtures, from the 0.10 selectors (verified live 2026-03-19) ──
// HOST view interposes the items-renderer the GUEST view lacks; only the wrapper
// and the two leaf atoms are common, which is why pairing is by document order.
export const captionRow = (author: string, text: string) => e('div', { class: 'row' }, [
  t('span', author, { 'data-tid': 'author' }),
  t('span', text, { 'data-tid': 'closed-caption-text' }),
]);
export function hostWrapper(rows: FakeEl[]): FakeEl {
  return e('div', { 'data-tid': 'closed-caption-renderer-wrapper' }, [
    e('div', { 'data-tid': 'closed-caption-v2-virtual-list-content' }, [
      e('div', { 'data-tid': 'closed-captions-v2-items-renderer' }, rows),
    ]),
  ]);
}
export function guestWrapper(rows: FakeEl[]): FakeEl {
  return e('div', { 'data-tid': 'closed-caption-renderer-wrapper' }, [
    e('div', { 'data-tid': 'closed-caption-v2-virtual-list-content' }, rows),
  ]);
}

export interface Harness {
  captions: TeamsCaptionEvent[];
  observations: TeamsCaptionObservation[];
  logs: string[];
  tick(ms: number): void;
  scan(): void;
  destroy(): void;
}
export function harness(root: FakeEl, opts: { selfName?: string; stabilizeMs?: number; absentAfterMs?: number } = {}): Harness {
  setDoc(root);
  let clock = 1_000_000;              // an epoch-shaped fixed clock
  const captions: TeamsCaptionEvent[] = [];
  const observations: TeamsCaptionObservation[] = [];
  const logs: string[] = [];
  const cc = createTeamsCaptions({
    log: (l) => logs.push(l),
    onCaption: (c) => captions.push(c),
    onObservation: (o) => observations.push(o),
    now: () => clock,
    selfName: opts.selfName,
    stabilizeMs: opts.stabilizeMs ?? 900,
    absentAfterMs: opts.absentAfterMs ?? 30_000,
  });
  return {
    captions,
    observations,
    logs,
    tick(ms: number) { clock += ms; cc.scanNow(); },
    scan() { cc.scanNow(); },
    destroy() { cc.destroy(); },
  };
}
