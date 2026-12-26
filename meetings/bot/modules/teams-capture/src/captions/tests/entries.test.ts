/** One settled event per caption entry; an entry without a usable speaker is withheld and reported. */
import { teamsCaptionSelectors } from '../../index.js';
import { check, finish, e } from '../../tests/fake-dom.js';
import { captionRow, guestWrapper, harness, hostWrapper } from './page.js';

// ── Exported selector surface — the 0.10 atoms must stay first ────────────────
check('wrapper candidates lead with the 0.10 renderer wrapper',
  teamsCaptionSelectors.wrappers[0] === '[data-tid="closed-caption-renderer-wrapper"]');
check('author candidates lead with [data-tid="author"]',
  teamsCaptionSelectors.authors[0] === '[data-tid="author"]');
check('text candidates lead with [data-tid="closed-caption-text"]',
  teamsCaptionSelectors.texts[0] === '[data-tid="closed-caption-text"]');

// ── Host view: an entry emits ONCE, on stabilization ──────────────────────
{
  const rows = [captionRow('Priya Nair', 'we should')];
  const h = harness(e('body', {}, [hostWrapper(rows)]));
  check('host: captions-active emitted on first scan',
    h.observations.some((o) => o.type === 'captions-active'), JSON.stringify(h.observations));
  const found = h.observations.find((o) => o.type === 'captions-active') as any;
  check('host: captions-active names the matched wrapper + atoms',
    found?.wrapperSelector === '[data-tid="closed-caption-renderer-wrapper"]'
    && found?.authorSelector === '[data-tid="author"]'
    && found?.textSelector === '[data-tid="closed-caption-text"]', JSON.stringify(found));
  check('host: nothing emitted while the entry is still refining', h.captions.length === 0);

  // Teams refines the SAME entry in place — word growth then re-punctuation.
  rows[0].kids[1].text = 'we should ship';        h.tick(120);
  rows[0].kids[1].text = 'we should ship the';    h.tick(120);
  rows[0].kids[1].text = 'We should ship the CC lane.'; h.tick(120);
  check('host: still nothing — refinement is not an emission', h.captions.length === 0, JSON.stringify(h.captions));

  h.tick(1000);   // now it has stopped changing for > stabilizeMs
  check('host: exactly one caption after stabilization', h.captions.length === 1, JSON.stringify(h.captions));
  check('host: speaker + text + stable are the final values',
    h.captions[0]?.speaker === 'Priya Nair'
    && h.captions[0]?.text === 'We should ship the CC lane.'
    && h.captions[0]?.stable === true, JSON.stringify(h.captions[0]));
  check('host: tMs is the injected epoch clock', h.captions[0]?.tMs === 1_000_000 + 1360);

  h.tick(500);
  check('host: a settled entry is not re-emitted by later scans', h.captions.length === 1);
  h.destroy();
}

// ── Guest view (no items-renderer) + a new speaker finalizes the previous ──
{
  const rows = [captionRow('Priya Nair', 'first turn here')];
  const wrapper = guestWrapper(rows);
  const h = harness(e('body', {}, [wrapper]));
  h.scan();
  check('guest: nothing yet (still inside the stabilization window)', h.captions.length === 0);

  // A NEW entry appears at the tail: the previous one can never change again.
  const second = captionRow('Sven Olsen', 'second turn');
  wrapper.kids[0].append(second);
  h.tick(100);
  check('guest: the superseded entry is emitted immediately as stable',
    h.captions.length === 1 && h.captions[0].speaker === 'Priya Nair'
    && h.captions[0].text === 'first turn here' && h.captions[0].stable === true, JSON.stringify(h.captions));

  h.tick(1000);
  check('guest: the new speaker stabilizes as its own entry',
    h.captions.length === 2 && h.captions[1].speaker === 'Sven Olsen' && h.captions[1].text === 'second turn',
    JSON.stringify(h.captions));
  h.destroy();
}

// ── Author unresolved: WITHHELD, and it says so ───────────────────────────
{
  const rows = [captionRow('', 'somebody said something')];
  const h = harness(e('body', {}, [hostWrapper(rows)]));
  h.tick(1000);
  check('empty author: no caption event is emitted', h.captions.length === 0, JSON.stringify(h.captions));
  const un = h.observations.filter((o) => o.type === 'caption-speaker-unresolved') as any[];
  check('empty author: caption-speaker-unresolved reason=author-empty',
    un.length >= 1 && un[0].reason === 'author-empty', JSON.stringify(h.observations));
  check('empty author: the observation carries NO caption text',
    !JSON.stringify(un[0]).includes('somebody said'), JSON.stringify(un[0]));
  h.destroy();
}
{
  // A machine-shaped author is refused by the SAME guard the tile path uses —
  // a stable attribute is not evidence its value is a person.
  const rows = [captionRow('closed-caption-text', 'machine token as an author')];
  const h = harness(e('body', {}, [hostWrapper(rows)]));
  h.tick(1000);
  check('machine-shaped author: withheld', h.captions.length === 0);
  check('machine-shaped author: reason=author-not-name-shaped',
    h.observations.some((o) => o.type === 'caption-speaker-unresolved' && (o as any).reason === 'author-not-name-shaped'),
    JSON.stringify(h.observations));
  h.destroy();
}

// ── Self-name captions are dropped ────────────────────────────────────────
{
  const rows = [captionRow('Vexa Notetaker', 'the bot should never caption itself')];
  const h = harness(e('body', {}, [hostWrapper(rows)]), { selfName: 'Vexa Notetaker' });
  h.tick(1000); h.tick(1000);
  check('self: no caption event for the bot\'s own attributed speech', h.captions.length === 0, JSON.stringify(h.captions));
  check('self: no unresolved observation either (it resolved fine — it is us)',
    !h.observations.some((o) => o.type === 'caption-speaker-unresolved'));
  h.destroy();
}

// ── A human name containing the bot name is not the bot ─────────────────
{
  const rows = [captionRow('Vexa Petrova', 'a real human keeps her caption attribution')];
  const h = harness(e('body', {}, [hostWrapper(rows)]), { selfName: 'Vexa' });
  h.tick(1000); h.tick(1000);
  check('caption self filtering is exact and preserves Vexa Petrova',
    h.captions.length === 1 && h.captions[0]?.speaker === 'Vexa Petrova', JSON.stringify(h.captions));
  check('the log tells of the caption, not who or what',
    h.logs.some((l) => l.includes('CAPTION')) && !h.logs.some((l) => /Petrova|human/.test(l)), JSON.stringify(h.logs));
  h.destroy();
}

// ── destroy() flushes an entry still refining, marked stable:false ────────
{
  const rows = [captionRow('Tariq B', 'mid sentence when the meeting end')];
  const h = harness(e('body', {}, [hostWrapper(rows)]));
  h.tick(100);
  check('tail: nothing emitted yet', h.captions.length === 0);
  h.destroy();
  check('tail: destroy flushes the pending entry', h.captions.length === 1, JSON.stringify(h.captions));
  check('tail: the flushed entry is marked stable:false',
    h.captions[0]?.stable === false && h.captions[0]?.speaker === 'Tariq B', JSON.stringify(h.captions[0]));
}

// ── A caption in another script refines in place like any other ───────────
{
  const rows = [captionRow('Ivan', 'мы должны')];
  const h = harness(e('body', {}, [hostWrapper(rows)]));
  rows[0].kids[1].text = 'мы должны выпустить'; h.tick(120);
  rows[0].kids[1].text = 'Мы должны выпустить это.'; h.tick(120);
  h.tick(1000);
  check('cyrillic: a refined entry is one caption with its final text',
    h.captions.length === 1 && h.captions[0]?.text === 'Мы должны выпустить это.', JSON.stringify(h.captions));
  h.destroy();
}
{
  // Teams may change only an accent while refining, or send a letter composed once and decomposed once.
  const rows = [captionRow('Ana', 'send the resume')];
  const h = harness(e('body', {}, [hostWrapper(rows)]));
  rows[0].kids[1].text = 'send the re\u0301sume\u0301 today'; h.tick(120);
  rows[0].kids[1].text = 'Send the r\u00e9sum\u00e9 today.'; h.tick(120);
  h.tick(1000);
  check('accents: a refined entry is one caption with its final text',
    h.captions.length === 1 && h.captions[0]?.text === 'Send the r\u00e9sum\u00e9 today.', JSON.stringify(h.captions));
  h.destroy();
}

finish('teams captions, entries');
