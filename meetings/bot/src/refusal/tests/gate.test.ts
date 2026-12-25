/** The gate alone. Run: npx tsx src/refusal/tests/gate.test.ts */
import { createRefusalGate, type Frame } from '../gate.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => { console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`); if (!cond) failed++; };
const frame = (tsMs: number): Frame => ({ channel: 1, name: 'Ada', nameSource: 'inferred', pcm: new Float32Array(4), tsMs });

{
  const gate = createRefusalGate(), order: string[] = [], f = frame(1);
  let same = false;
  gate.onPass((got) => { order.push('first'); same = got === f; });
  const stop = gate.onPass(() => order.push('second'));
  gate.offer(f);
  check('a frame passes at once, unchanged, to every reader in order', same && order.join() === 'first,second');
  stop();
  gate.offer(frame(2));
  check('a reader that unsubscribed hears nothing more', order.join() === 'first,second,first');
  check('nobody is out while the gate is open', gate.state === 'open' && !gate.isOut({ name: 'Ada' }));
}
{
  const gate = createRefusalGate(), heard: number[] = [];
  let told = 0, stateSeen = '';
  gate.onPass((f) => heard.push(f.tsMs));
  gate.onRefusal(() => { told++; stateSeen = gate.state; gate.offer(frame(2)); });
  gate.offer(frame(1));
  gate.closeAll('participant_refused');
  gate.closeAll('permission_withdrawn');
  gate.offer(frame(3));
  check('after closing nothing passes, not even a frame offered while the listeners run', heard.join() === '1');
  check('listeners hear of it once, when the gate is already closed', told === 1 && stateSeen === 'closed');
  check('everyone is out, and the first reason stands', gate.isOut({}) && gate.closedFor === 'participant_refused');
}
{
  const gate = createRefusalGate();
  let reached = 0, thrown = '';
  gate.onPass(() => { throw new Error('tape'); });
  gate.onPass(() => { reached++; });
  try { gate.offer(frame(1)); } catch (e) { thrown = (e as Error).message; }
  check('a reader that throws does not keep the frame from the others, and the error is not hidden', reached === 1 && thrown === 'tape');
  gate.onRefusal(() => { throw new Error('listener'); });
  gate.onRefusal(() => { reached++; });
  try { gate.closeAll('participant_refused'); } catch { /* shown above */ }
  gate.offer(frame(2));
  check('a listener that throws neither keeps the others from hearing nor leaves the gate open', reached === 2 && gate.state === 'closed');
}
{
  const gate = createRefusalGate({ waiting: true });
  const got: number[] = [];
  gate.onPass((f) => got.push(f.channel));
  const frame = (channel: number) => ({ channel, pcm: new Float32Array(160), tsMs: 1000, nameSource: 'platform' as const });
  gate.offer(frame(1));
  gate.open(1000);
  gate.offer({ ...frame(8), tsMs: 999 });
  gate.offer(frame(2));
  check('waiting: what is offered is dropped, not kept for later, nor what began then', got.join() === '2' && gate.state === 'open', got.join());
  gate.closeAll('participant_refused');
  gate.open();
  gate.offer(frame(3));
  let late = 0;
  gate.onRefusal(() => { late++; });
  check('who asks to be told after the gate closed is told at once', late === 1);
  check('a closed gate does not open again', got.join() === '2' && gate.state === 'closed');
}
{
  const gate = createRefusalGate();
  const got: string[] = [];
  let told = 0;
  gate.onPass((f) => got.push(f.key ?? '?'));
  gate.onRefusal(() => { told++; });
  const from = (key?: string) => gate.offer({ channel: 1, key, pcm: new Float32Array(1), tsMs: 1, nameSource: 'platform' as const });
  from('ada'); from('lin'); from();
  gate.leaveOut('ada'); gate.leaveOut('ada');
  from('ada'); from('lin'); from();
  check('one person left out: the others pass, and sound that does not say whose it is no longer does', got.join() === 'ada,lin,?,lin', got.join());
  check('it is told once, and names who has to go', told === 1 && gate.isOut({ key: 'ada' }) && !gate.isOut({ key: 'lin' }) && gate.isOut({ channel: 1 }) && gate.state === 'open');
  gate.letBackIn('ada');
  from('ada'); from();
  check('back in, they pass again', got.join() === 'ada,lin,?,lin,ada,?', got.join());
  gate.closeAll('participant_refused');
  gate.letBackIn('ada'); from('ada');
  check('nobody comes back through a closed gate', got.length === 6 && gate.isOut({ key: 'lin' }));
}
{
  // The Google Meet page stamps a frame when it is full: 4096 samples are 256 ms, taken before the stamp.
  const gate = createRefusalGate({ waiting: true, stampedWhenFull: true }), got: number[] = [];
  gate.onPass((f) => got.push(f.tsMs));
  gate.open(1000);
  for (const tsMs of [1000, 1255, 1256, 1512]) gate.offer({ ...frame(tsMs), pcm: new Float32Array(4096) });
  check('a frame full after the opening, but begun before it, is dropped', got.join() === '1256,1512', got.join());
  gate.open(5000);
  gate.offer({ ...frame(1768), pcm: new Float32Array(4096) });
  check('opening twice moves nothing', got.length === 3);
}
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nrefusal gate: all passed');
