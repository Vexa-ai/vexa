/** Captions that never come, go away, come back; a consumer that throws. */
import { createTeamsCaptions } from '../../index.js';
import { check, finish, e, setDoc } from '../../tests/fake-dom.js';
import { captionRow, harness, hostWrapper } from './page.js';

// ── No caption renderer at all → captions-absent, ONCE, and nothing else ──
{
  const h = harness(e('body', {}, [ e('div', { 'data-tid': 'meeting-controls' }) ]), { absentAfterMs: 5000 });
  check('absent: silent before the detection window elapses',
    h.observations.length === 0, JSON.stringify(h.observations));
  h.tick(6000);
  const absent = h.observations.filter((o) => o.type === 'captions-absent') as any[];
  check('absent: one captions-absent after the window', absent.length === 1, JSON.stringify(h.observations));
  check('absent: reason=renderer-missing with per-candidate counts',
    absent[0].reason === 'renderer-missing' && Array.isArray(absent[0].candidates)
    && absent[0].candidates.every((c: any) => c.count === 0), JSON.stringify(absent[0]));
  h.tick(6000); h.tick(6000);
  check('absent: not repeated on later scans (once per state change)',
    h.observations.filter((o) => o.type === 'captions-absent').length === 1);
  check('absent: no caption events, ever', h.captions.length === 0);
  h.destroy();
}

// ── Flake class: lost mid-meeting, then recovered ────────────────────────
{
  // Captions live, one entry settled, then the renderer vanishes (captions turned
  // off, or the panel re-mounted) — and later comes back.
  const rows = [captionRow('Priya Nair', 'before the outage')];
  const body = e('body', {}, [hostWrapper(rows)]);
  const wrapperNode = body.kids[0];
  const h = harness(body);
  h.tick(1000);
  check('flake: a caption emitted while captions were live', h.captions.length === 1, JSON.stringify(h.captions));

  body.kids.length = 0;                     // the renderer disappears mid-meeting
  h.tick(250);
  const lost = h.observations.filter((o) => o.type === 'captions-lost') as any[];
  check('flake: captions-lost on the drop-out', lost.length === 1, JSON.stringify(h.observations));
  check('flake: captions-lost says how much it had delivered (was-working vs never-did)',
    lost[0].emitted === 1 && lost[0].reason === 'renderer-lost', JSON.stringify(lost[0]));
  h.tick(250); h.tick(250);
  check('flake: the loss is reported once, not once per poll',
    h.observations.filter((o) => o.type === 'captions-lost').length === 1);

  body.append(wrapperNode);                 // …and comes back
  rows.length = 0;
  wrapperNode.kids[0].kids[0].kids.length = 0;
  wrapperNode.kids[0].kids[0].append(captionRow('Sven Olsen', 'after the outage'));
  h.tick(250);
  const rec = h.observations.filter((o) => o.type === 'captions-recovered') as any[];
  check('flake: captions-recovered when the renderer reappears (automatic rescan)',
    rec.length === 1 && rec[0].losses === 1, JSON.stringify(h.observations));
  h.tick(1000);
  check('flake: caption capture resumes after the outage',
    h.captions.length === 2 && h.captions[1].speaker === 'Sven Olsen', JSON.stringify(h.captions));
  h.destroy();
}

// ── A throwing consumer never breaks the watcher ─────────────────────────
{
  setDoc(e('body', {}, [hostWrapper([captionRow('Ana Ruiz', 'hello there')])]));
  let clock = 2_000_000;
  let threw = false;
  const cc = createTeamsCaptions({
    onCaption: () => { throw new Error('consumer blew up'); },
    onObservation: () => { throw new Error('observer blew up'); },
    now: () => clock,
  });
  try { clock += 2000; cc.scanNow(); cc.destroy(); } catch { threw = true; }
  check('a throwing onCaption/onObservation is swallowed (best-effort contract)', !threw);
}

finish('teams captions, presence');
