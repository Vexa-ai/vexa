/**
 * What the page hands to the bot's log holds no name; the observation beside it does.
 *
 * Runs without a browser: the page's modules are stand-ins, and the page functions under test are the real ones.
 * Run: npx tsx src/capture/page/tests/log-names.test.ts
 */
import { startPerTrackCapture } from '../per-track.js';
import { startTeamsSignals } from '../teams-signals.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};

const NAME = 'Alice Example';
const page = globalThis as unknown as Record<string, any>;
const lines: string[] = [];
const observed: Array<Record<string, unknown>> = [];
page.logBot = (line: string) => { lines.push(line); };
page.__vexaObservation = (_source: string, o: Record<string, unknown>) => { observed.push(o); };

function run(name: string, start: () => void, expected: number): void {
  lines.length = 0;
  observed.length = 0;
  start();
  check(`${name}: logged`, lines.length >= expected, JSON.stringify(lines));
  check(`${name}: no name in the log`, !lines.some((l) => l.includes('Alice') || l.includes('Example')), JSON.stringify(lines));
  check(`${name}: the observation keeps the name`, observed.some((o) => o.name === NAME), JSON.stringify(observed));
}

page.VexaBrowserUtils = {
  createTeamsSpeakers: (opts: any) => {
    opts.onObservation({ type: 'roster-name', platform: 'teams', name: NAME, scan: 1, tMs: 1 });
    return {};
  },
};
run('Teams roster', () => startTeamsSignals({ botName: 'Vexa' }), 1);
clearInterval(page.__vexaTeamsHealthTimer);

page.VexaBrowserUtils = {
  createTrackNameResolver: (opts: any) => { opts.onBind(3, 'Alice Before', 1); opts.onBind(3, NAME, 2); return {}; },
};
run('Zoom track', () => startPerTrackCapture({ isTeams: false, isZoom: true, botName: 'Vexa', talkTiles: null }), 2);

page.__vexaTrackNamer = undefined;
page.VexaBrowserUtils = { createTileTrackNamer: (opts: any) => { opts.onBind(1, NAME); return {}; } };
run('Talk tile', () => startPerTrackCapture({
  isTeams: false, isZoom: false, botName: 'Vexa', talkTiles: { tileSelector: '.tile', nameSelector: '.name' },
}), 1);

console.log(failed ? `\n❌ ${failed} check(s) failed` : '\n✅ page log lines: all checks passed');
process.exit(failed ? 1 : 0);
