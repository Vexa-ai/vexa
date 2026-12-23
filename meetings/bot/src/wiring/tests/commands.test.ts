/**
 * Every command on every platform is either carried out or answered: none ends in silence. The chat
 * sender is the real one; the voice and the page are fakes. A platform without a page takes
 * `pagelessControllers`, as the composition root gives it.
 * Run: npx tsx src/wiring/tests/commands.test.ts
 */
import { createActDispatch } from '../../orchestrator/act-dispatch.js';
import { createChatSender } from '../../capture/bridge.js';
import { ACT_ACTIONS, type Act } from '../../config/contracts.js';
import type { Invocation, Platform } from '../../config/config.js';
import { pagelessControllers } from '../meeting-backend.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond || !detail ? '' : ` — ${detail}`}`);
  if (!cond) failed++;
};
console.error = () => { /* the refusals log */ };

const ACTS: Record<string, Act> = {
  speak: { action: 'speak', text: 'hello' }, speak_stop: { action: 'speak_stop' },
  speak_audio: { action: 'speak_audio', audioBase64: 'AAAA' }, chat_send: { action: 'chat_send', text: 'hello' },
  chat_read: { action: 'chat_read' }, screen_show: { action: 'screen_show', text: 'x' },
  screen_stop: { action: 'screen_stop' }, avatar_set: { action: 'avatar_set', url: 'https://example.test/a.png' },
  avatar_reset: { action: 'avatar_reset' }, reconfigure: { action: 'reconfigure', language: 'en' },
};
const NEVER = ['chat_read', 'screen_show', 'screen_stop', 'avatar_set', 'avatar_reset'];
const REFUSED: Record<Platform | 'backend', string[]> = {
  google_meet: NEVER, jitsi: NEVER,
  zoom: [...NEVER, 'chat_send'], teams: [...NEVER, 'chat_send'],
  telemost: [...NEVER, 'chat_send'], nextcloud_talk: [...NEVER, 'chat_send'],
  backend: [...NEVER, 'speak', 'speak_audio', 'chat_send'],
  voice_note: [...NEVER, 'speak', 'speak_audio', 'chat_send', 'reconfigure'],
  vexa_call: [...NEVER, 'speak', 'speak_audio', 'chat_send', 'reconfigure'],
};

function bot(platform: string) {
  const done: string[] = [], answered: string[] = [], reported: string[] = [];
  const to = {
    answer: async (r: { action: string; outcome: string }) => { answered.push(`${r.action}:${r.outcome}`); },
    report: async (r: { posted: boolean; reason?: string }) => { reported.push(`${r.posted}:${r.reason ?? ''}`); },
  };
  const real = createChatSender({} as never, { platform } as Invocation);
  const chat = ['google_meet', 'jitsi'].includes(platform)
    ? { async send() { done.push('chat_send'); return { sent: true as const, via: 'test' }; } } : real;
  const controllers = platform === 'backend' ? pagelessControllers(platform, to)
    : ['voice_note', 'vexa_call'].includes(platform) ? pagelessControllers(platform, to, ['reconfigure'])
      : { speak: { async speak() { done.push('speak'); }, async speakAudio() { done.push('speak_audio'); }, async stop() { done.push('speak_stop'); } }, chat, ...to };
  return { dispatch: createActDispatch(controllers), done, answered, reported };
}

const commands = ACT_ACTIONS.filter((a) => a !== 'leave');
check('the table names every command', commands.every((a) => ACTS[a]), commands.join());
for (const [platform, refused] of Object.entries(REFUSED)) {
  for (const action of commands) {
    const b = bot(platform);
    await b.dispatch(ACTS[action]!);
    const want = refused.includes(action) ? [`${action}:not_supported`] : [];
    // speak_stop where nothing can play is already done; reconfigure is the language handler's.
    const performed = want.length ? 0 : ['speak', 'speak_audio', 'chat_send'].includes(action) ? 1 : b.done.length;
    check(`${platform}: ${action} is ${want.length ? 'answered not_supported, once' : 'carried out, not refused'}`,
      b.answered.join() === want.join() && b.done.length === performed, JSON.stringify({ done: b.done, answered: b.answered }));
  }
  const b = bot(platform);
  await b.dispatch({ action: 'chat_send', text: 'hello', id: 'c1' });
  check(`${platform}: a chat_send with an id gets one outcome, its own`, b.answered.length === 0
    && b.reported.join() === (refused.includes('chat_send') ? 'false:unsupported_platform' : 'true:'), b.reported.join());
}

console.log(failed ? `\n❌ ${failed} check(s) failed` : '\n✅ commands: all checks passed');
process.exit(failed ? 1 : 0);
