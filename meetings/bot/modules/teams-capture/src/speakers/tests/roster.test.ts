/** Roster names and how complete the roster is: duplicates, unnamed rows, the bot itself. */
import { check, FakeEl, finish } from '../../tests/fake-dom.js';
import { participantSurfacesIn } from '../scan.js';
import { frame, g, settle, makeTile, start, ofType } from './page.js';

// ── ROSTER COMPLETENESS — a false 1/1 is forbidden ─────────
{
  // Teams can render one participant on more than one DOM surface. Every surface resolves a name,
  // so four elements representing two people are complete 2/2 rather than the old broken 2/4.
  const tiles = [
    makeTile('alpha-tile', 'Alpha Example', { outline: true }).tile,
    makeTile('alpha-row', 'Alpha Example', { outline: false }).tile,
    makeTile('beta-tile', 'Beta Example', { outline: true }).tile,
    makeTile('beta-row', 'Beta Example', { outline: false }).tile,
  ];
  const h = start(tiles, { selfName: 'Vexa' });
  await settle();
  const rosterCoverage = ofType(h.observations, 'roster-coverage') as any[];
  const last = rosterCoverage[rosterCoverage.length - 1];
  check('coverage dedupes named duplicate surfaces into two complete participants',
    last?.named === 2 && last?.participants === 2, JSON.stringify(rosterCoverage));
  h.watcher.destroy();
}
{
  const panelRows = [
    new FakeEl('div', { role: 'treeitem' }, [new FakeEl('span', {}, [], 'Casey Example')]),
    new FakeEl('div', { role: 'treeitem' }, [new FakeEl('span', {}, [], 'mic_off')]),
  ];
  const h = start([], { selfName: 'Vexa', panelRows });
  await settle();
  const rosterCoverage = ofType(h.observations, 'roster-coverage') as any[];
  const last = rosterCoverage[rosterCoverage.length - 1];
  check('an unresolved roster-panel row keeps one readable name at incomplete 1/2',
    last?.named === 1 && last?.participants === 2, JSON.stringify(rosterCoverage));
  h.watcher.destroy();
}
{
  const tiles = [
    makeTile('p1', 'Casey Example', { outline: true }).tile,
    makeTile('p2', 'video-stream-2', { outline: false }).tile,
    makeTile('p3', 'participant-tile-3', { outline: false }).tile,
    makeTile('p4', 'voice-level-stream-outline', { outline: false }).tile,
  ];
  const h = start(tiles, { selfName: 'Vexa' });
  await settle();
  const rosterCoverage = ofType(h.observations, 'roster-coverage') as any[];
  const last = rosterCoverage[rosterCoverage.length - 1];
  check('m26218 coverage: one resolved name across four matched participants is 1/4, never 1/1',
    last?.named === 1 && last?.participants === 4, JSON.stringify(rosterCoverage));
  h.watcher.destroy();
}
{
  const tiles = [
    makeTile('p1', 'VexaBot-8f264c (Unverified)', { outline: true }).tile,
    makeTile('p2', 'video-stream-2', { outline: false }).tile,
    makeTile('p3', 'participant-tile-3', { outline: false }).tile,
    makeTile('p4', 'voice-level-stream-outline', { outline: false }).tile,
  ];
  const h = start(tiles, { selfName: 'Vexa' });
  await settle();
  const rosterCoverage = ofType(h.observations, 'roster-coverage') as any[];
  const rosterNames = ofType(h.observations, 'roster-name') as any[];
  const last = rosterCoverage[rosterCoverage.length - 1];
  check('m26218 generated bot: it never enters the roster-name stream',
    rosterNames.every((o) => o.name !== 'VexaBot-8f264c (Unverified)'), JSON.stringify(rosterNames));
  check('m26218 generated bot: unresolved four-surface scan reports 0/4 and cannot eliminate',
    last?.named === 0 && last?.participants === 4, JSON.stringify(rosterCoverage));
  h.watcher.destroy();
}
{
  // WHEN THE BOT NAME IS THE GENERATED ONE, THE BOT IS STILL THE BOT. `VexaBot-<hex>` is what
  // meeting-api mints when the caller omits bot_name, and the candidate guard refuses that shape by
  // design — so self must be decided before the guard runs. Decided after it, our own tile resolves
  // to no name, counts as one unresolved participant, and holds the room at named < participants
  // forever, which is exactly the condition that switches elimination off for the humans.
  const tiles = [
    makeTile('self', 'VexaBot-a1b2c3 (Unverified)', { outline: true }).tile,
    makeTile('p1', 'Casey Example', { outline: true }).tile,
    makeTile('p2', 'Priya Nair', { outline: false }).tile,
  ];
  const h = start(tiles, { selfName: 'VexaBot-a1b2c3' });
  await settle();
  const rosterCoverage = ofType(h.observations, 'roster-coverage') as any[];
  const rosterNames = ofType(h.observations, 'roster-name') as any[];
  const last = rosterCoverage[rosterCoverage.length - 1];
  check('generated self name: our own tile never enters the roster-name stream',
    rosterNames.every((o) => !String(o.name).toLowerCase().startsWith('vexabot')),
    JSON.stringify(rosterNames));
  check('generated self name: our own tile is excluded from named AND from unresolved — 2/2 eliminates',
    last?.named === 2 && last?.participants === 2, JSON.stringify(rosterCoverage));
  h.watcher.destroy();
}
{
  // The same bot, seen on the ROSTER PANEL rather than a tile: a self row is not a participant on
  // either surface, and the row that cannot be resolved must not be counted as somebody unnamed.
  const panelRows = [
    new FakeEl('div', { role: 'treeitem' }, [new FakeEl('span', {}, [], 'VexaBot-a1b2c3 (Unverified)')]),
    new FakeEl('div', { role: 'treeitem' }, [new FakeEl('span', {}, [], 'Casey Example')]),
  ];
  const h = start([], { selfName: 'VexaBot-a1b2c3', panelRows });
  await settle();
  const rosterCoverage = ofType(h.observations, 'roster-coverage') as any[];
  const last = rosterCoverage[rosterCoverage.length - 1];
  check('generated self name: our own roster-panel row is neither named nor counted — 1/1',
    last?.named === 1 && last?.participants === 1, JSON.stringify(rosterCoverage));
  h.watcher.destroy();
}
{
  // The per-scan head count says whether the bot itself was recognised — on a tile or on the panel —
  // because a lone unnamed surface means "the bot" only when it was not.
  const scansOf = async (tiles: FakeEl[], panelRows?: FakeEl[]): Promise<any[]> => {
    const scans: any[] = [];
    const h = start(tiles, { selfName: 'Vexa', panelRows, onRosterScan: (s: any) => scans.push(s) } as any);
    await settle();
    h.watcher.destroy();
    return scans;
  };
  const same = (scans: any[], want: object): boolean => JSON.stringify(scans[0]) === JSON.stringify(want);
  const withSelf = await scansOf([
    makeTile('self', 'Vexa (Unverified)', { outline: true }).tile, makeTile('p1', 'Alpha Example', { outline: true }).tile]);
  check('roster scan: own tile recognised beside a participant', same(withSelf, { participants: 1, named: 1, selfSeen: true, observable: 1 }), JSON.stringify(withSelf));
  const lone = await scansOf([makeTile('p1', 'mic_off', { outline: false }).tile]);
  check('roster scan: a lone unnamed surface is 1/0 with the bot unrecognised', same(lone, { participants: 1, named: 0, selfSeen: false, observable: 0 }), JSON.stringify(lone));
  const panel = await scansOf([], [new FakeEl('div', { role: 'treeitem' }, [new FakeEl('span', {}, [], 'Vexa (Guest)')])]);
  check('roster scan: own panel row counts as recognised', same(panel, { participants: 0, named: 0, selfSeen: true, observable: 0 }), JSON.stringify(panel));
}
{
  // Roster corroboration end-to-end: a participant whose display name is genuinely bare lowercase
  // enters the roster because the PANEL lists them, while a bare label present only on a tile does
  // not. Both surfaces are read in one scan, and only one of them is name-authoritative.
  const tiles = [
    makeTile('p1', 'kai', { outline: true }).tile,
    makeTile('p2', 'datenanalyse', { outline: false }).tile,
  ];
  const panelRows = [new FakeEl('div', { role: 'treeitem' }, [new FakeEl('span', {}, [], 'kai')])];
  const h = start(tiles, { selfName: 'Vexa', panelRows });
  await settle();
  const rosterNames = ofType(h.observations, 'roster-name') as any[];
  check('roster corroboration: a roster-listed bare lowercase name reaches the roster stream',
    rosterNames.some((o) => o.name === 'kai'), JSON.stringify(rosterNames));
  check('roster corroboration: a bare label seen only on a tile is still refused',
    rosterNames.every((o) => o.name !== 'datenanalyse'), JSON.stringify(rosterNames));
  h.watcher.destroy();
}
{
  // Who is in the room is told for as long as they stay, while the roster-name observation, which the
  // naming of voices reads, stays at its first few scans.
  const scans: Array<() => void> = [];
  const realSetInterval = g.setInterval;
  g.setInterval = (cb: () => void) => { scans.push(cb); return 0; };
  const present: string[] = [];
  const silent = makeTile('p1', 'Silent Sam', { outline: true }).tile;
  const brief = makeTile('p2', 'Brief Bo', { outline: true }).tile;
  const self = makeTile('p3', 'Vexa (Unverified)', { outline: true }).tile;
  const h = start([silent, brief, self], { selfName: 'Vexa', onParticipant: (name: string) => { present.push(name); throw new Error('consumer'); } });
  g.setInterval = realSetInterval;
  for (let i = 0; i < 9; i++) scans[0]!();
  check('participants: a silent person is told on every scan',
    present.filter((n) => n === 'Silent Sam').length === 10, JSON.stringify(present));
  check('participants: the roster-name observation keeps its bound',
    ofType(h.observations, 'roster-name').filter((o: any) => o.name === 'Silent Sam').length === 3);
  present.length = 0;
  brief.isConnected = false; self.isConnected = false;
  frame();
  check('participants: a tile that leaves tells its name once more, the bot\'s does not', present.join() === 'Brief Bo', JSON.stringify(present));
  h.watcher.destroy();
}

// ── The chat's list ──
{
  const row = (name: string) => new FakeEl('div', { role: 'listitem' }, [new FakeEl('span', {}, [], name)]);
  const inChat = row('Dana Example'), onStage = row('Casey Example');
  const page = new FakeEl('div', {}, [onStage, new FakeEl('div', { id: 'chat-pane-list' }, [inChat])]);
  const found = participantSurfacesIn(page as never) as unknown[];
  check('a line of the chat is no participant, a list item elsewhere is', found.length === 1 && found[0] === onStage, String(found.length));
  check('nor is it one when it is added alone', participantSurfacesIn(inChat as never).length === 0);
}

finish('teams speakers, roster');
