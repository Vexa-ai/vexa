/** A line that says no: the gate closes first, the bot stops, and the line is not kept. Run: npx tsx src/wiring/tests/meeting-chat.test.ts */
import type { ChatSender } from '../../capture/index.js';
import type { Invocation } from '../../config/index.js';
import type { TranscriptSink } from '../../orchestrator/ports.js';
import { createRefusalGate } from '../../refusal/gate.js';
import { wireMeetingChat } from '../meeting-chat.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`); if (!cond) failed++;
};
const inv = { platform: 'google_meet', chatStopWords: ['stop'] } as Invocation;

function harness() {
  const published: string[] = [], stops: string[] = [], gate = createRefusalGate();
  const transcript = { publish: async (s: { speaker: string; text: string }) => { published.push(`${s.speaker}: ${s.text}`); } } as unknown as TranscriptSink;
  const chat = wireMeetingChat(inv, transcript, {} as ChatSender, gate);
  return { chat, gate, published, stops, run: { stop: (_r?: string, why?: string) => { stops.push(`${why} ${gate.state}`); } } };
}
{
  const h = harness();
  h.chat.onReady(h.run);
  h.chat.onLine('Ada', "don't stop now");
  check('an ordinary line is published and changes nothing', h.published.join() === "Ada: don't stop now" && h.gate.state === 'open');
  h.chat.onLine('Bo', 'Stop!');
  check('a stop line closes the gate before the bot is told to leave', h.stops.join() === 'chat_stop:stop closed', h.stops.join());
  h.chat.onLine('Ada', 'why did it leave?');
  check('neither the stop line, its writer nor a later line is published', h.published.length === 1, h.published.join());
}
{
  const h = harness();
  h.chat.onLine('Bo', 'stop');
  check('a stop line read before the session is ready closes the gate at once', h.gate.state === 'closed');
  h.chat.onReady(h.run);
  check('and stops the bot when it is ready', h.stops.length === 1);
}
{
  const h = harness();
  h.gate.onRefusal(() => { throw new Error('listener'); });
  h.chat.onReady(h.run);
  h.chat.onLine('Bo', 'stop');
  check('a listener that fails does not keep the bot in the meeting', h.stops.length === 1);
}
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nmeeting chat: all passed');
