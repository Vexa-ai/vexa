/**
 * Admission escalation: it extends the wait once, reports it once, and opens no display.
 *
 * Run: npx tsx src/shared/tests/escalation.test.ts
 */
import childProcess from 'child_process';
import { setHooks } from '../../_host';
import { checkEscalation, getEscalationExtensionMs, resetEscalation, settleEscalationAtLobby, triggerEscalation } from '../escalation';

let failed = 0;
const check = (name: string, ok: boolean, detail = '') => {
  process.stdout.write(`  ${ok ? 'PASS' : 'FAIL'}  ${name}${ok || !detail ? '' : ` — ${detail}`}\n`);
  if (!ok) failed++;
};

async function main(): Promise<void> {
  const events: string[] = [], lines: string[] = [];
  let children = 0;
  (childProcess as { spawn: unknown }).spawn = () => { children++; throw new Error('unexpected child'); };
  // On Linux with a display, where a display server could be started.
  Object.defineProperty(process, 'platform', { value: 'linux' });
  process.env.DISPLAY = ':99';
  console.log = (...a: unknown[]) => { lines.push(String(a[0])); };
  setHooks({ onState: (state, detail) => { events.push(state + '/' + detail.reason); } });

  resetEscalation();
  check('no extension before an escalation', getEscalationExtensionMs() === 0);
  check('no escalation at 80 % of the wait', checkEscalation(240000, 300000, 0) === null);
  const reason = checkEscalation(240001, 300000, 0)!.reason;
  await triggerEscalation({}, reason);
  await triggerEscalation({}, reason);
  check('the wait is extended by five minutes', getEscalationExtensionMs() === 300000);
  check('help is asked once', events.join() === 'needs_human_help/waiting_room_timeout_approaching', events.join());
  await settleEscalationAtLobby({}, 'standing');
  check('a blocker that still stands at the lobby asks again', events.length === 2 && getEscalationExtensionMs() === 300000, events.join());
  check('no child process is started', children === 0 && !lines.some((l) => l.includes('[Debug]')), lines.join(' | '));
  resetEscalation();
  check('a reset ends the extension', getEscalationExtensionMs() === 0);

  if (failed) { process.stdout.write(`\n${failed} failed\n`); process.exit(1); }
  process.stdout.write('\nescalation: all checks passed\n');
}
main().catch((e) => { process.stderr.write(String(e) + '\n'); process.exit(1); });
