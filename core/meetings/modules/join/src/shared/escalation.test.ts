import assert from 'node:assert/strict';
import { test } from 'node:test';
import { setHooks } from '../_host';
import { checkEscalation, getEscalationExtensionMs, resetEscalation, triggerEscalation } from './escalation';
import childProcess from 'node:child_process';

test('admission escalation extends the wait once without opening a display', async t => {
  const events: string[] = [];
  const spawn = t.mock.method(childProcess, 'spawn', () => { throw new Error('unexpected child'); });
  const logs = t.mock.method(console, 'log', () => {});
  setHooks({ onState: (state, detail) => { events.push(state + '/' + detail.reason); } });
  t.after(() => { resetEscalation(); setHooks({}); });
  resetEscalation();
  assert.equal(getEscalationExtensionMs(), 0);
  assert.equal(checkEscalation(240000, 300000, 0), null);
  const reason = checkEscalation(240001, 300000, 0)!.reason;
  await triggerEscalation({}, reason);
  await triggerEscalation({}, reason);
  assert.equal(getEscalationExtensionMs(), 300000);
  assert.deepEqual(events, ['needs_human_help/waiting_room_timeout_approaching']);
  assert.equal(spawn.mock.callCount(), 0);
  assert.equal(logs.mock.calls.some(c => String(c.arguments[0]).includes('[Debug]')), false);
  resetEscalation();
  assert.equal(getEscalationExtensionMs(), 0);
});
