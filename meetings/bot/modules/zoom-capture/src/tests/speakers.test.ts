/**
 * The active-speaker watcher against an in-memory page: the name read from the lit tile in each layout, a
 * change reported only once it holds, and silence where the page names no one.
 */
import { createZoomSpeakers } from '../speakers.js';
import { e, setDoc, t, tickN } from './fake-dom.js';

let failed = 0;
const check = (name: string, cond: boolean) => { console.log(`  ${cond ? '✅' : '❌'} ${name}`); if (!cond) failed++; };

// ── createZoomSpeakers: active-speaker read + flicker confirmation ─────────────
const speakerTile = (name: string) =>
  e('div', { class: 'speaker-active-container__video-frame' }, [
    e('div', { class: 'video-avatar__avatar-footer' }, [ t('span', name) ]),
  ]);
{
  // Alice is the lit speaker; the heartbeat re-asserts. pollMs=10 so CONFIRM_POLLS
  // (2) is a couple of manual ticks.
  setDoc(e('body', {}, [ speakerTile('Alice') ]));
  const changes: (string | null)[] = [];
  const sp = createZoomSpeakers({ pollMs: 10, onSpeakerChange: (n) => changes.push(n) });
  // initial tick() already ran on create; Alice should commit after CONFIRM_POLLS.
  tickN(2);
  check('speaker: active speaker read from the lit tile', sp.getActiveSpeaker() === 'Alice');
  check('speaker: emitted the Alice change exactly once so far', changes.filter((c) => c === 'Alice').length === 1);
  sp.destroy();
}
{
  // A single-poll flicker to "Bob" must NOT emit (needs CONFIRM_POLLS=2 holds).
  const root = e('body', {}, [ speakerTile('Alice') ]);
  setDoc(root);
  const changes: (string | null)[] = [];
  const sp = createZoomSpeakers({ pollMs: 10, onSpeakerChange: (n) => changes.push(n) });
  tickN(2);                                  // commit Alice
  setDoc(e('body', {}, [ speakerTile('Bob') ]));
  tickN(1);                                  // one flicker poll on Bob
  setDoc(e('body', {}, [ speakerTile('Alice') ]));   // back to Alice before confirm
  tickN(1);
  check('speaker: a single flicker poll never emits Bob', !changes.includes('Bob'));
  check('speaker: still Alice after the flicker', sp.getActiveSpeaker() === 'Alice');
  sp.destroy();
}
{
  // selfName is never reported as the remote speaker.
  setDoc(e('body', {}, [ speakerTile('Me Myself') ]));
  const sp = createZoomSpeakers({ pollMs: 10, selfName: 'Me Myself', onSpeakerChange: () => {} });
  tickN(3);
  check('speaker: selfName tile is suppressed (no active speaker)', sp.getActiveSpeaker() === null);
  sp.destroy();
}

{
  // The log tells people apart by number and never carries a name, in the forensic dump included.
  setDoc(e('body', {}, [ speakerTile('Alice') ]));
  const lines: string[] = [];
  const sp = createZoomSpeakers({ pollMs: 10, log: (l) => lines.push(l), onName: () => {} });
  sp.reportTrackAudio(0);
  tickN(4);
  setDoc(e('body', {}, [ speakerTile('Bob') ]));
  tickN(2);
  setDoc(e('body', {}, [
    e('div', { class: 'gallery-tile' }, [
      e('div', { class: 'video-avatar__avatar-footer' }, [ t('span', 'Carol') ]),
    ]),
  ]));
  tickN(700);                                       // long enough without a speaker for the dump
  check('log: a start names its person by number', lines.includes('SPEAKER_START: person 1') && lines.includes('SPEAKER_START: person 2'));
  check('log: the forensic dump is written', lines.some((l) => l.startsWith('[DIAG]')));
  check('log: no name in any line', !lines.some((l) => /Alice|Bob|Carol/.test(l)));
  sp.destroy();
}

// ── The fixture range (view layouts + edges): the watcher's predicate per layout ──
{
  // Gallery/speaker-bar layout: the active tile is marked by the
  // `--active` modifier on the bar frame (the second known container selector).
  setDoc(e('body', {}, [
    e('div', { class: 'speaker-bar-container__video-frame' }, [
      e('div', { class: 'video-avatar__avatar-footer' }, [ t('span', 'Grace') ]),
    ]),
    e('div', { class: 'speaker-bar-container__video-frame speaker-bar-container__video-frame--active' }, [
      e('div', { class: 'video-avatar__avatar-footer' }, [ t('span', 'Harper') ]),
    ]),
  ]));
  const changes: (string | null)[] = [];
  const sp = createZoomSpeakers({ pollMs: 10, onSpeakerChange: (n) => changes.push(n) });
  tickN(2);
  check('range(gallery bar): the --active tile names the speaker', sp.getActiveSpeaker() === 'Harper');
  check('range(gallery bar): the unlit tile never emits', !changes.includes('Grace'));
  sp.destroy();
}
{
  // Screen-share layout: no active-speaker frame in the DOM at all →
  // NO hint is emitted, never a wrong one (the no-signal pin).
  setDoc(e('body', {}, [
    e('div', { class: 'sharee-container' }, [
      e('div', { class: 'video-avatar__avatar-footer' }, [ t('span', 'Presenter P.') ]),
    ]),
  ]));
  const changes: (string | null)[] = [];
  const sp = createZoomSpeakers({ pollMs: 10, onSpeakerChange: (n) => changes.push(n) });
  tickN(4);
  check('range(screen share): no active frame → no speaker, no emission', sp.getActiveSpeaker() === null && changes.length === 0);
  sp.destroy();
}
{
  // Active frame present but the name footer is empty → emit nothing (a
  // nameless hint would hijack downstream binding worse than silence).
  setDoc(e('body', {}, [
    e('div', { class: 'speaker-active-container__video-frame' }, [
      e('div', { class: 'video-avatar__avatar-footer' }, [ t('span', '') ]),
    ]),
  ]));
  const changes: (string | null)[] = [];
  const sp = createZoomSpeakers({ pollMs: 10, onSpeakerChange: (n) => changes.push(n) });
  tickN(4);
  check('range(empty footer): active frame with no name → no emission', sp.getActiveSpeaker() === null && changes.length === 0);
  sp.destroy();
}
{
  // A held handover (Alice → Bob for CONFIRM_POLLS) DOES emit — the debounce
  // drops flicker, never a real transition (the pair to the flicker pin above).
  setDoc(e('body', {}, [ speakerTile('Alice') ]));
  const changes: (string | null)[] = [];
  const sp = createZoomSpeakers({ pollMs: 10, onSpeakerChange: (n) => changes.push(n) });
  tickN(2);                                         // commit Alice
  setDoc(e('body', {}, [ speakerTile('Bob') ]));
  tickN(2);                                         // Bob holds for CONFIRM_POLLS
  check('range(handover): a held transition commits Bob', sp.getActiveSpeaker() === 'Bob');
  check('range(handover): both transitions emitted in order',
    changes.filter((c) => c === 'Alice').length === 1 && changes[changes.length - 1] === 'Bob');
  sp.destroy();
}

{
  // The roster is every tile, however many, lit or not; the bot's own tile is not on it.
  const footer = (name: string) => e('div', { class: 'video-avatar__avatar-footer' }, [ t('span', name) ]);
  const crowd = Array.from({ length: 40 }, (_, i) => `Person ${i}`);
  setDoc(e('body', {}, [ speakerTile('Person  0'), footer('vexa  notes'), ...crowd.map(footer), footer('') ]));
  const sp = createZoomSpeakers({ pollMs: 10, selfName: 'Vexa Notes' });
  check('roster: every tile once, silent people too, never the bot', sp.getRoster().join() === crowd.join());
  sp.destroy();
}

{
  // Every poll tells what the page shows now: unconfirmed, the large tile apart from the others, never the bot.
  const footer = (name: string) => e('div', { class: 'video-avatar__avatar-footer' }, [ t('span', name) ]);
  const scans: string[] = [];
  const last = () => scans.at(-1);
  setDoc(e('body', {}, [ speakerTile('Alice'), footer('Bob'), footer('Bob'), footer('vexa notes'), footer('') ]));
  const sp = createZoomSpeakers({ pollMs: 10, selfName: 'Vexa Notes', onScan: (lit, unnamed, tiles) => { scans.push(JSON.stringify([lit, unnamed, tiles])); throw new Error('consumer'); } });
  check('scan: told at the first poll, before a change is confirmed', last() === '[["Alice"],0,["Bob","Bob"]]' && sp.getActiveSpeaker() === null);
  tickN(3);
  check('scan: told at every poll, although nothing changed', scans.length === 4 && sp.getActiveSpeaker() === 'Alice');
  setDoc(e('body', {}, [ speakerTile('Vexa Notes'), footer('Bob') ]));
  tickN(1);
  check('scan: the bot as the active speaker is nobody', last() === '[[],0,["Bob"]]');
  setDoc(e('body', {}, [ speakerTile(''), e('div', { class: 'speaker-active-container__video-frame' }), footer('Bob') ]));
  tickN(1);
  check('scan: active tiles without a readable name are counted', last() === '[[],2,["Bob"]]');
  setDoc(e('body', {}, [
    speakerTile('Alice'), e('div', { class: 'speaker-bar-container__video-frame speaker-bar-container__video-frame--active' }, [ footer('Bob') ]), footer('Cy'),
  ]));
  tickN(1);
  check('scan: containers that name two people are both told', last() === '[["Alice","Bob"],0,["Cy"]]');
  setDoc(e('body', {}, [ e('div', { class: 'single-main-container__video-frame' }, [ e('div', { class: 'single-main-container__video-frame-inner' }, [ footer('Alice') ]), e('div', { class: 'single-x-container__video-frame' }) ]) ]));
  tickN(1);
  check('scan: a part of an active container is not another one', last() === '[["Alice"],0,[]]');
  const n = scans.length;
  (globalThis as any).document = { querySelector: () => null, querySelectorAll: () => { throw new Error('in flux'); } };
  tickN(1);
  check('scan: a page that could not be read is not told as an empty one', scans.length === n);
  sp.destroy();
}

if (failed) { console.error(`\n❌ zoom-capture: ${failed} checks FAILED.`); process.exit(1); }
console.log(`\n✅ zoom-capture: chat sender/body extraction + active-speaker flicker confirmation pass. (DOM capture is live-validated.)`);
