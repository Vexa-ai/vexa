/**
 * The lane tuning read from the environment: every knob, its refusals, and the latency profile.
 *
 * Run: npx tsx src/config/tests/lane-tuning.test.ts
 */
import { speakerStreamConfigFromEnv, sttTimeoutMsFromEnv, withLatencyProfile, reconfirmSecFromEnv, sttBiasFromEnv } from '../lane-tuning.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

// ── speaker-stream env tuning ─────────────────────────────────────────────────
{
  const warnings: string[] = [];
  const config = speakerStreamConfigFromEnv({
    BOT_SPEAKER_MIN_AUDIO_SEC: '1',
    BOT_SPEAKER_SUBMIT_INTERVAL_SEC: '1.5',
    BOT_SPEAKER_CONFIRM_THRESHOLD: '1',
    BOT_SPEAKER_MAX_BUFFER_SEC: '30',
    BOT_SPEAKER_IDLE_TIMEOUT_SEC: '15',
  }, (message) => warnings.push(message));
  check('speaker-stream env values reach the config', config?.minAudioDuration === 1 && config.submitInterval === 1.5 && config.confirmThreshold === 1 && config.maxBufferDuration === 30 && config.idleTimeoutSec === 15);
  check('valid speaker-stream env emits no warnings', warnings.length === 0, warnings.join('; '));

  const invalidWarnings: string[] = [];
  const invalid = speakerStreamConfigFromEnv({
    BOT_SPEAKER_MIN_AUDIO_SEC: 'nope',
    BOT_SPEAKER_CONFIRM_THRESHOLD: '1.5',
  }, (message) => invalidWarnings.push(message));
  check('invalid speaker-stream values fall back loudly', invalid === undefined && invalidWarnings.length === 2, invalidWarnings.join('; '));

  const minFinal = speakerStreamConfigFromEnv({ BOT_SPEAKER_MIN_FINAL_AUDIO_SEC: '0.6' }, () => {});
  check('BOT_SPEAKER_MIN_FINAL_AUDIO_SEC reaches the config', minFinal?.minFinalAudioSec === 0.6, JSON.stringify(minFinal));
}

// ── STT request timeout from env (BOT_STT_TIMEOUT_SEC) ─────────────────────────
{
  const warnings: string[] = [];
  check('BOT_STT_TIMEOUT_SEC unset → client default', sttTimeoutMsFromEnv({}, (m) => warnings.push(m)) === undefined);
  check('BOT_STT_TIMEOUT_SEC=45 → 45000 ms', sttTimeoutMsFromEnv({ BOT_STT_TIMEOUT_SEC: '45' }) === 45_000);
  check('BOT_STT_TIMEOUT_SEC under 20 s is refused loudly (default kept)',
    sttTimeoutMsFromEnv({ BOT_STT_TIMEOUT_SEC: '5' }, (m) => warnings.push(m)) === undefined && warnings.length === 1, warnings.join('; '));
}

{
  const dflt = withLatencyProfile('google_meet', undefined, {});
  check('default (unset): ONE pipeline — fast drafts (pause finals, pipelined drafts) because reconfirmation is on',
    dflt?.pauseFinalMs === 500 && dflt?.confirmThreshold === 1 && dflt?.pipelineDrafts === true, JSON.stringify(dflt));
  check('BOT_TRANSCRIPTION_LATENCY=standard → config unchanged', withLatencyProfile('google_meet', undefined, { BOT_TRANSCRIPTION_LATENCY: 'standard' }) === undefined);
  check('reconfirmation off (BOT_TRANSCRIPT_RECONFIRM_SEC=0) → the confirm-on-agreement lane, never first versions as final',
    withLatencyProfile('google_meet', undefined, { BOT_TRANSCRIPT_RECONFIRM_SEC: '0' }) === undefined);
  check('reconfirm seconds: unset 10, 0 off, junk falls back to 10, capped at 30',
    reconfirmSecFromEnv({}) === 10 && reconfirmSecFromEnv({ BOT_TRANSCRIPT_RECONFIRM_SEC: '0' }) === 0
      && reconfirmSecFromEnv({ BOT_TRANSCRIPT_RECONFIRM_SEC: 'x' }) === 10 && reconfirmSecFromEnv({ BOT_TRANSCRIPT_RECONFIRM_SEC: '99' }) === 30);
  const meet = withLatencyProfile('google_meet', { maxBufferDuration: 12 }, { BOT_TRANSCRIPTION_LATENCY: 'low' });
  check('low on a per-participant track: pause finals, single-answer confirm, pipelined drafts; explicit knobs win',
    meet?.pauseFinalMs === 500 && meet?.confirmThreshold === 1 && meet?.pipelineDrafts === true && meet?.maxBufferDuration === 12, JSON.stringify(meet));
  const note = withLatencyProfile('voice_note', undefined, { BOT_TRANSCRIPTION_LATENCY: 'low' });
  check('low on a voice note: pause finals without pipelined drafts', note?.pauseFinalMs === 700 && !note?.pipelineDrafts, JSON.stringify(note));
}

// ── STT bias knobs: nothing is sent when unset ──
{
  check('BOT_STT_HOTWORDS / BOT_STT_PROMPT: passed when set, absent when unset or blank',
    JSON.stringify(sttBiasFromEnv({ BOT_STT_HOTWORDS: ' Robin, review queue ', BOT_STT_PROMPT: 'A meeting about the project.' }))
      === JSON.stringify({ hotwords: 'Robin, review queue', initialPrompt: 'A meeting about the project.' })
      && JSON.stringify(sttBiasFromEnv({ BOT_STT_HOTWORDS: '  ' })) === '{}' && JSON.stringify(sttBiasFromEnv({})) === '{}');
  check("a person's own endpoint never gets the deployment's words",
    JSON.stringify(sttBiasFromEnv({ BOT_STT_HOTWORDS: 'Robin', BOT_STT_PROMPT: 'A meeting.' }, 'customer')) === '{}');
}

if (failed) { console.error(`\n❌ config env tuning: ${failed} check(s) FAILED.`); process.exit(1); }
