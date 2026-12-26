/**
 * audio-levels — how loud a call was rides the meeting's last event: numbers only, bounded, and absent when no
 * voiced audio was heard.
 *
 *   tsx src/transcription/tests/audio-levels.test.ts
 */
import { audioLevelsReport, MAX_LANES_PER_EVENT, mixedLevels } from '../audio-levels.js';
import { MAX_GAPS_PER_EVENT, mergeDegraded, transcriptGapsReport } from '../transcript-gaps.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

const lane = (n: number, activeSec = 12.5) => ({ lane: `ch-${n}`, activeSec, activeRmsP50: 0.021, activeRmsP10: 0.006, overSilenceSec: 1.5 });

check('no engine: no fragment', audioLevelsReport(undefined) === undefined);
check('no voiced audio: no fragment', audioLevelsReport({ activeRmsP50: 0, activeRmsP10: 0, overSilenceSec: 0, lanes: [lane(0, 0)].map((l) => ({ ...l, overSilenceSec: 0 })) }) === undefined);
{
  const r = audioLevelsReport({ activeRmsP50: 0.02, activeRmsP10: 0.005, overSilenceSec: 3, lanes: [lane(0), { ...lane(1), lane: 'participant-4711' }] });
  const want = {
    audio_levels: {
      active_rms_p50: 0.02, active_rms_p10: 0.005, over_silence_s: 3,
      lanes: ['ch-0', 'ch-?'].map((name) => ({ lane: name, active_s: 12.5, active_rms_p50: 0.021, active_rms_p10: 0.006, over_silence_s: 1.5 })),
    },
  };
  check('the call and each lane carry their three numbers, and a lane is never named by anything but its channel', JSON.stringify(r) === JSON.stringify(want), JSON.stringify(r));
  const values = JSON.stringify(r).match(/"[a-z_0-9]+":("[^"]*")/g) ?? [];
  check('the only text in it is each lane\'s channel', values.every((v) => /^"lane":"ch-(\d+|\?)"$/.test(v)), values.join(' '));
}
{
  const r = audioLevelsReport({ activeRmsP50: NaN, activeRmsP10: Infinity, overSilenceSec: 0, lanes: Array.from({ length: 100 }, (_, n) => lane(n)) }) as
    { audio_levels: { active_rms_p50: number; active_rms_p10: number; lanes: unknown[] } };
  check('a number that is not finite is written as 0', r.audio_levels.active_rms_p50 === 0 && r.audio_levels.active_rms_p10 === 0, JSON.stringify(r.audio_levels));
  check(`at most ${MAX_LANES_PER_EVENT} lanes`, r.audio_levels.lanes.length === MAX_LANES_PER_EVENT);
}
{
  const merged = mergeDegraded({ transcript_gaps: [] }, audioLevelsReport({ activeRmsP50: 0.02, activeRmsP10: 0.005, overSilenceSec: 0, lanes: [lane(0)] }));
  check('it merges beside the gaps', !!merged && 'transcript_gaps' in merged && 'audio_levels' in merged, JSON.stringify(merged));
}
{
  // Many stretches answered with no text early in a call, and one loss late: the loss stays in the report.
  const T0 = 1_760_000_000_000;
  const heard = Array.from({ length: 600 }, (_, i) => ({ speakerName: 'A', startMs: T0 + i * 3000, endMs: T0 + i * 3000 + 1500, reason: 'voice heard, no text kept' }));
  const lost = { speakerName: 'B', startMs: T0 + 3_000_000, endMs: T0 + 3_002_000, reason: 'held-audio bound' };
  const gaps = (transcriptGapsReport([...heard, lost]) as { transcript_gaps: { reason: string; start: number }[] }).transcript_gaps;
  check('the cap keeps a loss ahead of stretches answered with no text', gaps.length === MAX_GAPS_PER_EVENT && gaps.some((g) => g.reason === 'held-audio bound'), String(gaps.length));
  check('  …and the report stays in time order', gaps.every((g, i) => i === 0 || gaps[i - 1].start <= g.start));
}
{
  const r = audioLevelsReport(mixedLevels({ activeSec: 30, activeRmsP50: 0.02, activeRmsP10: 0.004, overSilenceSec: 2 })) as
    { audio_levels: { lanes: { lane: string; active_s: number }[] } };
  check('a call heard as one mixed stream has one lane, mixed', r.audio_levels.lanes.length === 1 && r.audio_levels.lanes[0].lane === 'mixed'
    && r.audio_levels.lanes[0].active_s === 30, JSON.stringify(r));
  check('no levels from the lane: no fragment', audioLevelsReport(mixedLevels(undefined)) === undefined);
}

console.log(failed === 0 ? '\n✅ audio-levels: all checks passed' : `\n❌ audio-levels: ${failed} check(s) failed`);
process.exit(failed === 0 ? 0 : 1);
