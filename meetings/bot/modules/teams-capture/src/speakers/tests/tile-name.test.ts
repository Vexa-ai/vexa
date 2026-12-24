/** The selectors that find a participant, and the name read off its tile. */
import {
  plausibleNameFromLeaves,
  teamsMeetingContainerSelectors,
  teamsNameFromStream,
  teamsNameSelectors,
  teamsParticipantIdSelectors,
  teamsParticipantSelectors,
} from '../../index.js';
import { check, e, finish, t } from '../../tests/fake-dom.js';

// ── Exported selector surface ──────
check('participant selectors are a non-empty string[]', teamsParticipantSelectors.length > 0 && teamsParticipantSelectors.every((s) => typeof s === 'string'));
check('participant discovery starts from the exact voice outline and stable stream wrapper',
  teamsParticipantSelectors[0] === '[data-tid="voice-level-stream-outline"]'
    && teamsParticipantSelectors[1] === '[data-stream-type][data-tid]');
check('name selectors non-empty', teamsNameSelectors.length > 0);
check('participant-id selectors include [data-tid]', teamsParticipantIdSelectors.includes('[data-tid]'));
check('container selectors fall back to body', teamsMeetingContainerSelectors.includes('body'));

// ── plausibleNameFromLeaves: the rot-proof name path ──────────────────────────
// Captured from a live Teams meeting (2026-08): the roster tile carries NO data-tid,
// title or aria-label, and the name div's only marker is an obfuscated build-specific
// class. The previously hardcoded `___2u340f0` had rotted to `___12zni01`, which
// suppressed every speaker hint and collapsed the transcript to a single 'Speaker'.
{
  const tile = e('div', { class: '___1504rl1 f1euv43f ftuwxu6 f4d9j23', role: 'menuitem' }, [
    e('div', { class: '___12zni01 f1cmbuwj fv6wr3j fz5stix f1p9o1ba' }, [
      t('div', 'Priya Nair', { class: '___12zni01 f1cmbuwj fv6wr3j fz5stix f1p9o1ba' }),
    ]),
  ]);
  check('name: live 2026-08 roster tile resolves despite the rotted class',
    plausibleNameFromLeaves(tile as never) === 'Priya Nair');

  // A future obfuscated class must not regress it — structure, not the hash, is the key.
  const rotated = e('div', { class: '___zzzzzz9 whatever', role: 'menuitem' }, [
    t('div', 'Tariq Baig', { class: '___future0 abc' }),
  ]);
  check('name: survives a further class rotation',
    plausibleNameFromLeaves(rotated as never) === 'Tariq Baig');

  // Control affordances share the tile and must never win.
  const noisy = e('div', {}, [
    t('span', 'mic_off', {}),
    t('span', '10:42 AM', {}),
    t('span', '2', {}),
    t('div', 'Priya Nair', {}),
  ]);
  check('name: skips control labels, timestamps and bare digits',
    plausibleNameFromLeaves(noisy as never) === 'Priya Nair');

  // No resolvable name → empty, so emit() still suppresses rather than inventing a GUID.
  const empty = e('div', {}, [t('span', 'mic_off', {}), t('span', '', {})]);
  check('name: unresolvable stays empty (no hint is better than a wrong hint)',
    plausibleNameFromLeaves(empty as never) === '');

  // A wrapper's concatenated text must never win over its leaves.
  const nested = e('div', {}, [
    e('div', {}, [t('span', 'Priya Nair', {}), t('span', 'Presenting', {})]),
  ]);
  check('name: leaf wins over concatenated wrapper text',
    plausibleNameFromLeaves(nested as never) === 'Priya Nair');
}

// ── Speaker name resolution: Teams' stable `data-tid` on the [data-stream-type] wrapper ──
// (the hashed-class name selectors rot every Teams release; this attribute pair is durable).
{
  const outline = () => e('div', { 'data-tid': 'voice-level-stream-outline' });
  // name sits on the [data-stream-type] wrapper that ancestors the voice outline
  const tile = e('div', { 'data-tid': 'video-tile' }, [
    e('div', { 'data-tid': 'Jane Doe', 'data-stream-type': 'Video' }, [ e('div', {}, [ outline() ]) ]),
  ]);
  check('teams name from data-tid on [data-stream-type]', teamsNameFromStream(tile as any) === 'Jane Doe');

  // anchors on the stream nearest the voice outline — NOT the first [data-stream-type] in DOM order
  const multi = e('div', {}, [
    e('div', { 'data-tid': 'Bob Stone', 'data-stream-type': 'Video' }, []),
    e('div', { 'data-tid': 'Jane Doe', 'data-stream-type': 'Video' }, [ outline() ]),
  ]);
  check('teams name anchors on the speaking stream, not DOM order', teamsNameFromStream(multi as any) === 'Jane Doe');

  // no stream wrapper → '' so the caller falls back to the legacy selectors
  check('teams name empty when no [data-stream-type] wrapper', teamsNameFromStream(e('div', {}, [ e('span', {}) ]) as any) === '');

  // A STABLE attribute is not evidence its value is a person. Control-label /
  // timer / machine-token shapes are refused on this path exactly as on every
  // other one: unknown beats a confident wrong name.
  for (const machine of ['video-stream-2', 'voice-level-stream-outline', 'videoTile', 'mic_off', '05:14', '12345']) {
    const rogue = e('div', {}, [
      e('div', { 'data-tid': machine, 'data-stream-type': 'Video' }, [ outline() ]),
    ]);
    check(`teams name rejects control-shaped data-tid "${machine}"`, teamsNameFromStream(rogue as any) === '');
  }
}

finish('teams tile name');
