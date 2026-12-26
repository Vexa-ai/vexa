/**
 * An old line never counts and a new one always does: by its own time where the page proves it, else by its place.
 */
import { check, finish } from '../../tests/fake-dom.js';
import { ADMITTED, line, mutate, page, pass, read, setClock, tick } from './page.js';

const fresh = (): void => setClock(ADMITTED);

{
  fresh();
  page([line('A', 'stop', { at: ADMITTED - 1000 }), line('A', 'stop', { at: ADMITTED - 7 * 86_400_000 }), line('B', 'bot, stop', { at: ADMITTED + 500 })]);
  const r = read();
  tick(3);
  check('proven time: only what was written after the bot was let in, though it stood there at the first look', r.texts() === 'bot, stop', r.texts());
}
{
  fresh();
  const p = page([line('A', 'one', { at: ADMITTED + 1000 })]);
  const r = read();
  tick(2);
  p.list.append(line('A', 'late stop', { at: ADMITTED - 5000 }));
  mutate();
  check('proven time: a line from before never counts, wherever it appears', r.texts() === 'one', r.texts());
  p.list.append(line('A', 'late', { at: ADMITTED - 4000 }));
  mutate();
  check('a list whose newest line is that old is not taken for a wrong clock', !r.logs.some((m) => /clocks/.test(m)), r.logs.join('\n'));
}
{
  fresh();
  const p = page([line('A', 'one', { at: ADMITTED - 9000 })]);
  const r = read();
  tick(2);
  p.list.append(line('A', 'two', { at: ADMITTED - 2000 }));
  mutate();
  check('a new line that says it is old is told in the log, in seconds', r.logs.some((m) => /written 2 s before.*clocks may disagree/.test(m)), r.logs.join('\n'));
}
{
  fresh();
  const p = page([line('A', 'stop')]);
  const r = read();
  tick(2);
  check('no proven time: what stands there at the first look does not count', r.texts() === '');
  p.list.append(line('B', 'hello'));
  mutate();
  check('no proven time: what appears below it does, at once and with no notice of the bot', r.texts() === 'hello', r.texts());
  p.list.append(line('A', 'stop'));
  mutate();
  check('the words of an old line, written again, count', r.texts() === 'hello|stop', r.texts());
}
{
  fresh();
  const p = page([line('A', 'c'), line('A', 'd')]);
  const r = read();
  tick(2);
  p.list.kids.unshift(line('A', 'stop'), line('A', 'b'));
  p.list.kids.forEach((k) => { k.parentElement = p.list; });
  mutate();
  check('virtualised list: an old line that scrolls into view above does not count', r.texts() === '', r.texts());
  p.list.append(line('A', 'e'));
  mutate();
  check('and a line below still does', r.texts() === 'e', r.texts());
}
{
  fresh();
  const p = page([line('A', 'c'), line('A', 'd')]);
  const r = read();
  tick(2);
  // Scrolled far up: nothing on screen is known, and the list does not show its end.
  Object.assign(p.list, { scrollHeight: 5000, clientHeight: 300, scrollTop: 200 });
  [...p.list.kids].forEach((k) => k.remove());
  p.list.append(line('A', 'stop'));
  p.list.append(line('A', 'w'));
  mutate();
  check('lines with nothing known among them do not count while the list is scrolled up', r.texts() === '', r.texts());
  Object.assign(p.list, { scrollTop: 4700 });
  [...p.list.kids].forEach((k) => k.remove());
  p.list.append(line('A', 'd'));
  p.list.append(line('A', 'new'));
  mutate();
  check('back at the end, what stands below the last known line counts', r.texts() === 'new', r.texts());
}
{
  fresh();
  page([line('A', 'x')], { closed: true });
  const looks: Array<[number, number]> = [];
  const r = read({ openPanel: true, onFirstLook: (lines) => looks.push([lines, Math.round((Date.now() - ADMITTED) / 1000)]) });
  pass(42_000);
  tick(4);
  const said = r.logs.find((m) => /first look/.test(m)) || '';
  check('the first look is told once, when it is taken', looks.length === 1 && looks[0][0] === 1 && looks[0][1] >= 42 && looks[0][1] <= 45, JSON.stringify(looks));
  check('and logged with the lines that do not count', /first look: 1 line\(s\) on screen, 1 with no proof/.test(said), said);
}
{
  fresh();
  const p = page([line('A', 'old')]);
  const r = read();
  tick(2);
  p.pane.remove();
  tick(2);
  p.list.append(line('B', 'stop'));
  p.body.append(p.pane);
  tick(3);
  check('what is written while the panel is closed counts when it opens again', r.texts() === 'stop', r.texts());
}
{
  fresh();
  const p = page([line('A', 'h1')]);
  const r = read();
  p.list.append(line('A', 'stop'));     // the list is still being drawn: no two looks agreed yet
  tick(3);
  check('no proven time: lines that come while the list is first drawn are old', r.texts() === '', r.texts());
}

finish('teams chat old lines');
