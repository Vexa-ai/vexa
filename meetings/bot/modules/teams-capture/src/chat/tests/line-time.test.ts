/** What proves when a line was written, and what does not. */
import { timeOfDatetime, timeOfId, writtenWhen } from '../line-time.js';
import { check, finish } from '../../tests/fake-dom.js';
import { ADMITTED } from './page.js';

const iso = (ms: number): string => new Date(ms).toISOString();

check('an id of thirteen digits is a time', timeOfId(String(ADMITTED + 5))?.ms === ADMITTED + 5);
check('another id is none', [`m1`, '19:abc', '1234', '5000000000000000000'].every((id) => timeOfId(id) === null));
check('an id far in the past or the future is none', timeOfId('1000000000000') === null && timeOfId(String(ADMITTED + 3 * 86_400_000)) === null);
check('a datetime with a zone is a time', timeOfDatetime('2026-03-10T16:00:01.250+02:00')?.ms === ADMITTED + 1250);
check('a datetime with no zone proves nothing', timeOfDatetime('2026-03-10T14:00:01') === null);
check('a localised time proves nothing', timeOfDatetime('10.03.2026 14:05') === null && timeOfDatetime('') === null);

const letIn = ADMITTED + 30_000;
check('written after', writtenWhen(timeOfId(String(letIn)), letIn) === 'after');
check('written before', writtenWhen(timeOfId(String(letIn - 1)), letIn) === 'before');
check('a time given to the minute does not tell within the minute', writtenWhen(timeOfDatetime(iso(ADMITTED)), letIn) === null);
check('and tells outside it', writtenWhen(timeOfDatetime(iso(ADMITTED - 60_000)), letIn) === 'before'
  && writtenWhen(timeOfDatetime(iso(ADMITTED + 60_000)), letIn) === 'after');
check('no time, no answer', writtenWhen(null, letIn) === null);

finish('teams chat line time');
