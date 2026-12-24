/**
 * TTS playback (tts-playback.ts) — L2, a fake HTTP client and a fake player: no network, no PulseAudio.
 *
 * Pins #1866 C3: an unset URL is `tts_not_configured`, an HTTP error is `tts_http_<status>` and never
 * plays, an unreachable server is `tts_unreachable`; the token goes as both `Authorization: Bearer`
 * and `X-API-Key`; the voice falls back to TTS_VOICE, then `alloy`; the PulseAudio chain is unmuted
 * only while audio plays; `stop()` kills the player at once; one player at a time.
 * Run: npx tsx src/recording/tests/tts-playback.test.ts
 */
import '../../../scripts/test-clock.mjs';
import { PassThrough, Writable } from 'node:stream';
import { EventEmitter } from 'node:events';
import { createTtsPlayback, pactlMuteCommand, type TtsHttp, type TtsPlayer } from '../tts-playback.js';

let failed = 0;
const check = (name: string, cond: boolean, detail?: string) => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond || !detail ? '' : ` — ${detail}`}`);
  if (!cond) failed++;
};
const tick = () => new Promise<void>((r) => setTimeout(r, 0));

interface Sent { url: string; headers: Record<string, string>; body: any }

function fakeHttp(status: number, opts: { fail?: boolean } = {}) {
  const sent: Sent[] = [];
  let audio: PassThrough | null = null;
  const http: TtsHttp = async (url, init) => {
    sent.push({ url: url.toString(), headers: init.headers, body: JSON.parse(init.body) });
    if (opts.fail) throw new Error('ECONNREFUSED');
    audio = new PassThrough();
    return { status, body: audio };
  };
  return { http, sent, audio: () => audio };
}

function fakePlayers() {
  const made: { proc: TtsPlayer & EventEmitter; got: Buffer[]; killed: boolean }[] = [];
  const player = (): TtsPlayer => {
    const ee = new EventEmitter() as TtsPlayer & EventEmitter;
    const rec = { proc: ee, got: [] as Buffer[], killed: false };
    (ee as any).stdin = new Writable({ write(c, _e, cb) { rec.got.push(c); cb(); } });
    (ee as any).kill = () => { rec.killed = true; setTimeout(() => ee.emit('exit', null), 0); };
    made.push(rec);
    return ee;
  };
  return { player, made };
}

function harness(env: Record<string, string>, status = 200, opts: { fail?: boolean; idleMs?: number } = {}) {
  const h = fakeHttp(status, opts);
  const p = fakePlayers();
  const mutes: boolean[] = [];
  const lines: string[] = [];
  const tts = createTtsPlayback((l) => lines.push(l), {
    request: h.http, player: p.player, setMute: (m) => mutes.push(m), env, idleMs: opts.idleMs, now: (() => { let t = 0; return () => (t += 500); })(),
  });
  return { tts, h, p, mutes, lines };
}

{
  // #1866 live: a muted virtual_mic shows in Meet as "Microphone problem" in place of the mic toggle,
  // so the bot can never read (or switch on) its mic. Silence comes from muting tts_sink alone.
  check('muting touches tts_sink only, never the virtual_mic source',
    pactlMuteCommand(true) === 'pactl set-sink-mute tts_sink 1' && pactlMuteCommand(false) === 'pactl set-sink-mute tts_sink 0',
    pactlMuteCommand(true));
}

const URL_ENV = { TTS_SERVICE_URL: 'http://tts.local:8880/', TTS_API_TOKEN: 'tok-123' };

{
  const { tts, h } = harness({});
  const o = await tts.play('hi');
  check('an unset TTS_SERVICE_URL is tts_not_configured', !o.ok && o.reason === 'tts_not_configured', JSON.stringify(o));
  check('…and nothing is requested', h.sent.length === 0);
}
{
  const { tts } = harness({ TTS_SERVICE_URL: 'not a url' });
  const o = await tts.play('hi');
  check('a malformed TTS_SERVICE_URL is tts_not_configured', !o.ok && o.reason === 'tts_not_configured', JSON.stringify(o));
}
{
  const { tts, p, mutes } = harness(URL_ENV, 401);
  const o = await tts.play('hi');
  check('a TTS 401 is tts_http_401', !o.ok && o.reason === 'tts_http_401', JSON.stringify(o));
  check('…and nothing plays, the chain stays muted', p.made.length === 0 && !mutes.includes(false), JSON.stringify(mutes));
}
{
  const { tts } = harness(URL_ENV, 200, { fail: true });
  const o = await tts.play('hi');
  check('an unreachable TTS server is tts_unreachable', !o.ok && o.reason === 'tts_unreachable', JSON.stringify(o));
}
{
  const { tts, h, p, mutes } = harness({ ...URL_ENV, TTS_VOICE: 'af_bella' });
  const playing = tts.play('hello there');
  await tick(); await tick();
  const sent = h.sent[0];
  check('it posts to {TTS_SERVICE_URL}/v1/audio/speech', sent?.url === 'http://tts.local:8880/v1/audio/speech', sent?.url);
  check('the token goes as Authorization: Bearer', sent?.headers['Authorization'] === 'Bearer tok-123');
  check('…and as X-API-Key', sent?.headers['X-API-Key'] === 'tok-123');
  check('it asks for 24 kHz PCM', sent?.body.response_format === 'pcm' && sent?.body.input === 'hello there');
  check('no voice named → TTS_VOICE', sent?.body.voice === 'af_bella', sent?.body.voice);
  check('the chain is unmuted while audio plays', mutes.includes(false));
  h.audio()!.end(Buffer.from([1, 2, 3, 4]));
  await tick(); await tick();
  p.made[0].proc.emit('exit', 0);
  const o = await playing;
  check('a played utterance is ok with its duration', o.ok && o.ms > 0, JSON.stringify(o));
  check('the PCM reached the player', Buffer.concat(p.made[0].got).length === 4);
  check('the chain is muted again after', mutes[mutes.length - 1] === true, JSON.stringify(mutes));
}
{
  const { tts, h } = harness(URL_ENV);
  void tts.play('x', 'auto'); await tick(); await tick();
  check('"auto" with no TTS_VOICE → alloy', h.sent[0]?.body.voice === 'alloy', h.sent[0]?.body.voice);
  tts.stop();
}
{
  const { tts, h } = harness({ ...URL_ENV, TTS_VOICE: 'af_bella' });
  void tts.play('x', 'am_puck'); await tick(); await tick();
  check('a named voice wins over TTS_VOICE', h.sent[0]?.body.voice === 'am_puck', h.sent[0]?.body.voice);
  tts.stop();
}
{
  const { tts, h } = harness({ TTS_SERVICE_URL: 'http://tts.local:8880' });
  void tts.play('x'); await tick(); await tick();
  check('no token → no auth headers', !('Authorization' in (h.sent[0]?.headers ?? {})) && !('X-API-Key' in (h.sent[0]?.headers ?? {})));
  tts.stop();
}
{
  const { tts, p, mutes } = harness(URL_ENV);
  const playing = tts.play('a long paragraph');
  await tick(); await tick();
  tts.stop();
  const o = await playing;
  check('stop kills the player', p.made[0]?.killed === true);
  check('…the utterance ends as stopped', !o.ok && o.reason === 'stopped', JSON.stringify(o));
  check('…and the chain is muted', mutes[mutes.length - 1] === true);
}
{
  // #1866 live: a CPU TTS kept synthesizing a stopped paragraph while the answer stayed open, and every
  // later line waited behind it. Stop must close the answer, so the server can drop the work.
  const { tts, h } = harness(URL_ENV);
  const playing = tts.play('a long paragraph');
  await tick(); await tick();
  tts.stop();
  await playing;
  check('stop during playback closes the TTS answer', h.audio()?.destroyed === true);
}
{
  const { tts, h } = harness(URL_ENV);
  const playing = tts.play('a long paragraph');
  tts.stop();                                    // before the server has answered
  await playing; await tick(); await tick();
  check('stop before the answer closes it when it arrives (never drained)', h.audio()?.destroyed === true);
}
{
  const { tts, p } = harness(URL_ENV);
  void tts.play('one'); await tick(); await tick();
  void tts.play('two'); await tick(); await tick();
  check('a second play never runs beside the first: the first player is killed', p.made.length === 2 && p.made[0].killed && !p.made[1].killed, JSON.stringify(p.made.map((m) => m.killed)));
  tts.stop();
}
{
  const { tts, lines } = harness({ ...URL_ENV }, 500);
  await tts.play('the merger closes on Friday');
  check('no log line carries the spoken text or the token', !lines.some((l) => l.includes('merger') || l.includes('tok-123')), lines.join(' | '));
}
{
  // The killed player's exit arrives late; it must not close the mic on the line that replaced it.
  const { tts, p, mutes } = harness(URL_ENV);
  void tts.play('one'); await tick(); await tick();
  const second = tts.play('two'); await tick(); await tick(); await tick();
  check('the exit of a killed player leaves the mic open for the next line', p.made.length === 2 && mutes[mutes.length - 1] === false, JSON.stringify(mutes));
  p.made[1].proc.emit('exit', 0);
  check('…and that line ends as played', (await second).ok && mutes[mutes.length - 1] === true, JSON.stringify(mutes));
}
{
  const { tts, h, p, mutes } = harness(URL_ENV);
  const playing = tts.play('x'); await tick(); await tick();
  h.audio()!.emit('error', new Error('ECONNRESET'));
  const o = await playing;
  check('an answer that breaks off is tts_unreachable, not a crash', !o.ok && o.reason === 'tts_unreachable', JSON.stringify(o));
  check('…the player is stopped and the mic closed', p.made[0].killed && mutes[mutes.length - 1] === true, JSON.stringify(mutes));
}
{
  const { tts, p } = harness(URL_ENV);
  const playing = tts.play('x'); await tick(); await tick();
  p.made[0].proc.stdin!.emit('error', new Error('EPIPE'));
  p.made[0].proc.emit('exit', 1);
  const o = await playing;
  check('a player that dies mid-line is playback_failed, not a crash', !o.ok && o.reason === 'playback_failed', JSON.stringify(o));
}
{
  const { tts, mutes } = harness(URL_ENV, 200, { idleMs: 20 });
  const o = await tts.play('x');
  check('a server that goes silent ends the line as tts_unreachable', !o.ok && o.reason === 'tts_unreachable', JSON.stringify(o));
  check('…with the mic closed', mutes[mutes.length - 1] === true, JSON.stringify(mutes));
}

{
  const never: TtsHttp = () => new Promise(() => { /* never answers */ });
  const tts = createTtsPlayback(() => { /* */ }, { request: never, setMute: () => { /* */ }, env: { TTS_SERVICE_URL: 'http://tts' }, deadlineMs: 20 });
  const keep = setTimeout(() => { /* the deadline does not hold the process */ }, 1000);
  const o = await tts.play('hello');
  clearTimeout(keep);
  check('a server that never answers does not hold the queue', !o.ok && o.reason === 'playback_failed', JSON.stringify(o));
}

const WAV = Buffer.concat([Buffer.from('RIFF\0\0\0\0WAVE'), Buffer.alloc(16, 7)]);
{
  const { tts, h, p, mutes } = harness({});
  const line = tts.playAudio(WAV.toString('base64'));
  await tick();
  check('supplied audio reaches the player as it is, with no speech service', Buffer.concat(p.made[0].got).equals(WAV) && h.sent.length === 0);
  check('…with the chain open while it plays', mutes[mutes.length - 1] === false);
  p.made[0].proc.emit('exit', 0);
  const o = await line;
  check('…and muted after', o.ok && mutes[mutes.length - 1] === true, JSON.stringify(o));
}
{
  const { tts, p } = harness({});
  const o = await tts.playAudio(Buffer.from('not audio, not audio').toString('base64'));
  check('a payload that is no WAV is not played', !o.ok && p.made.length === 0, JSON.stringify(o));
}
{
  const { tts, p, mutes } = harness({});
  const line = tts.playAudio(WAV.toString('base64'));
  await tick();
  tts.stop();
  const o = await line;
  check('stop cuts supplied audio', !o.ok && o.reason === 'stopped' && p.made[0].killed && mutes[mutes.length - 1] === true, JSON.stringify(o));
}
{
  const p = fakePlayers();
  const tts = createTtsPlayback(() => { /* */ }, { player: p.player, setMute: () => { /* */ }, env: {}, deadlineMs: 20 });
  const keep = setTimeout(() => { /* the deadline does not hold the process */ }, 1000);
  const o = await tts.playAudio(WAV.toString('base64'));
  clearTimeout(keep);
  check('a player that hangs does not hold the queue', !o.ok && o.reason === 'playback_failed' && p.made[0].killed, JSON.stringify(o));
}

if (failed) { console.error(`\n❌ tts-playback: ${failed} check(s) failed`); process.exit(1); }
console.log('\n✅ tts-playback (L2): typed outcomes, both auth headers, the voice fallback, the chain open only while playing, stop kills at once, one player at a time.');
