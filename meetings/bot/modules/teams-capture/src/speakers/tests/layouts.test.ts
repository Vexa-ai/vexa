/** A tile known only by its outline or its stream wrapper is one participant; two people may share a name. */
import { check, FakeEl, finish } from '../../tests/fake-dom.js';
import { frame, settle, makeTile, start, ofType } from './page.js';

// ── The exact speaking atom is independently discoverable ────────────────
// The outline itself is the strongest layout-independent anchor. Its ancestor
// stream wrapper supplies the name even when no outer tile selector matches.
{
  const { tile, outline } = makeTile('outline-casey', 'Casey Example', { outline: true });
  const h = start([tile], { outlineAtomsOnly: true });
  await settle();

  const health = h.watcher.health();
  check('outline-only layout: canonical participant is found once',
    health.found === 1 && health.observable === 1 && health.named === 1,
    JSON.stringify(health));
  h.advance(250);
  outline!.setAttribute('style', 'height: 2px;');
  frame();
  await settle();
  h.advance(250);
  outline!.setAttribute('style', 'height: 14px; transform: scaleY(0.7);');
  frame();
  await settle();
  check('outline-only layout: speaking atom joins to the stream-wrapper name',
    h.hints.length === 1 && h.hints[0]?.name === 'Casey Example' && !h.hints[0]?.isEnd,
    JSON.stringify(h.hints));
  h.watcher.destroy();
}

// The outline can also survive a layout that omits the stream wrapper. In that
// shape, climb to a stable participant root and use the guarded visible-name
// leaf fallback; the speaking atom still must never become a nameless hint.
{
  const nameLeaf = new FakeEl('div', {}, [], 'Casey Example');
  const outline = new FakeEl('div', {
    'data-tid': 'voice-level-stream-outline', style: 'height: 0px;',
  });
  const stableRoot = new FakeEl('div', { 'data-participant-id': 'casey-no-stream' }, [
    nameLeaf, outline,
  ]);
  const h = start([stableRoot], { outlineAtomsOnly: true });
  await settle();

  check('outline-only fallback: stable root supplies the guarded visible name',
    h.watcher.health().found === 1 && h.watcher.health().named === 1,
    JSON.stringify(h.watcher.health()));
  h.advance(250);
  outline.setAttribute('style', 'height: 2px;');
  frame();
  await settle();
  h.advance(250);
  outline.setAttribute('style', 'height: 14px; transform: scaleY(0.7);');
  frame();
  await settle();
  check('outline-only fallback: speaking evidence emits the visible human name',
    h.hints.length === 1 && h.hints[0]?.name === 'Casey Example', JSON.stringify(h.hints));
  h.watcher.destroy();
}

// ── The stable stream wrapper is independently discoverable ──────────────
// Teams can render the visible name and active-speaker outline inside a stream
// wrapper while the surrounding participant tile no longer matches any of the
// broad layout selectors. The wrapper is sufficient evidence by itself.
{
  const { tile, outline } = makeTile('casey', 'Casey Example', { outline: true });
  const h = start([tile], { streamWrappersOnly: true });
  await settle();

  const health = h.watcher.health();
  check('stream-only layout: canonical wrapper is found once',
    health.found === 1 && health.observable === 1 && health.named === 1,
    JSON.stringify(health));
  const rosterNames = ofType(h.observations, 'roster-name') as any[];
  check('stream-only layout: stable data-tid yields the human name',
    rosterNames.some((o) => o.name === 'Casey Example'), JSON.stringify(rosterNames));

  h.advance(250);
  outline!.setAttribute('style', 'height: 2px;');
  frame();
  await settle();
  h.advance(250);
  outline!.setAttribute('style', 'height: 14px; transform: scaleY(0.7);');
  frame();
  await settle();
  check('stream-only layout: speaking evidence emits the resolved name',
    h.hints.length === 1 && h.hints[0]?.name === 'Casey Example' && !h.hints[0]?.isEnd,
    JSON.stringify(h.hints));
  h.watcher.destroy();
}

// Two stream wrappers may legitimately expose the same display name. Without a
// participant ID, their element identity remains distinct; the human-readable
// data-tid must never collapse their speaking state into one participant.
{
  const outlineA = new FakeEl('div', {
    'data-tid': 'voice-level-stream-outline', style: 'height: 0px;',
  });
  const outlineB = new FakeEl('div', {
    'data-tid': 'voice-level-stream-outline', style: 'height: 0px;',
  });
  const streamA = new FakeEl('div', {
    'data-tid': 'Alex Smith', 'data-stream-type': 'Video',
  }, [outlineA]);
  const streamB = new FakeEl('div', {
    'data-tid': 'Alex Smith', 'data-stream-type': 'Video',
  }, [outlineB]);
  const h = start([streamA, streamB], { streamWrappersOnly: true });
  await settle();

  check('same-name streams: both canonical participants are retained',
    h.watcher.health().found === 2 && h.watcher.health().observable === 2,
    JSON.stringify(h.watcher.health()));
  h.advance(250);
  outlineA.setAttribute('style', 'height: 2px;');
  frame();
  await settle();
  h.advance(250);
  outlineA.setAttribute('style', 'height: 14px; transform: scaleY(0.7);');
  frame();
  await settle();
  h.advance(250);
  outlineB.setAttribute('style', 'height: 2px;');
  frame();
  await settle();
  h.advance(250);
  outlineB.setAttribute('style', 'height: 14px; transform: scaleY(0.7);');
  frame();
  await settle();
  const starts = h.hints.filter((hint) => !hint.isEnd);
  check('same-name streams: speaking state uses two distinct IDs',
    starts.length === 2 && starts[0]?.name === 'Alex Smith' && starts[1]?.name === 'Alex Smith'
    && starts[0]?.id !== starts[1]?.id,
    JSON.stringify(starts));
  h.watcher.destroy();
}

finish('teams speakers, layouts');
