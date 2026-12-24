/** A send is prepared for the host's own input, and counts once its line stands in the list. */
import { awaitTeamsChatLanded, prepareTeamsChatSend } from '../index.js';
import { check, e, finish, setDoc } from '../../tests/fake-dom.js';
import { ADMITTED, line, mutate, page, pass, read, setClock, tick } from './page.js';

// Waiting moves the test's clock instead of taking time.
(globalThis as any).setTimeout = (cb: () => void, ms = 0) => { queueMicrotask(() => { pass(ms); cb(); }); return 0; };
const TEXT = 'Vexa is recording. Write stop and I leave.';
const at = (n: number): number => ADMITTED + n;

{
  setClock(ADMITTED);
  const p = page([], { closed: true });
  const got = await prepareTeamsChatSend(TEXT);
  check('it opens the panel with one click', p.button.clicks === 1);
  check('and marks the composer and the send button', p.composer.getAttribute('data-vexa-chat-composer') === '1' && p.send.getAttribute('data-vexa-chat-send') === '1');
  check('and says what found them', got.composer === '[data-tid="ckeditor"]' && got.send === '[data-tid="newMessageCommands-send"]' && got.before === 0 && got.barrier === null, JSON.stringify(got));
  check('nothing is there: not landed', !(await awaitTeamsChatLanded(TEXT, got.before, 1000)));
  p.list.append(line('A', TEXT, { at: at(1), as: 'others' }));
  check('another person\'s line with the same words is not the bot\'s', !(await awaitTeamsChatLanded(TEXT, got.before, 1000)));
  p.list.append(line('Notetaker', TEXT, { at: at(2), as: 'own' }));
  check('the line stands in the list: landed', await awaitTeamsChatLanded(TEXT, got.before, 1000));

  const again = await prepareTeamsChatSend(TEXT);
  check('an earlier line with the same words is counted before', again.before === 1 && !(await awaitTeamsChatLanded(TEXT, 1, 1000)));
  p.list.kids[1].remove();
  p.list.append(line('Notetaker', TEXT, { at: at(9000), as: 'own' }));
  check('landed, though the list let the earlier line go', await awaitTeamsChatLanded(TEXT, 1, 1000));
}
{
  setClock(ADMITTED);
  const p = page([], { send: false });
  const got = await prepareTeamsChatSend('hello');
  check('no send button known by name: Enter', got.composer !== null && got.send === null);
  const failed = line('Notetaker', 'hello', { at: at(1), as: 'own' });
  failed.kids[0].append(e('div', { 'data-tid': 'message-failed-icon' }));
  p.list.append(failed);
  check('a line Teams could not send has not landed', !(await awaitTeamsChatLanded('hello', 0, 500)));
}
{
  setClock(ADMITTED);
  const search = e('div', { contenteditable: 'true', role: 'textbox' });
  page([line('A', 'x')], { composer: false }).body.append(search);
  const readOnly = await prepareTeamsChatSend('hello', { waitMs: 500 });
  check('a chat open to read only: no_composer, and no other field of the page is taken',
    readOnly.composer === null && readOnly.barrier === 'no_composer' && search.getAttribute('data-vexa-chat-composer') === null, JSON.stringify(readOnly));
  setDoc(e('body', {}));
  const start = Date.now();
  const none = await prepareTeamsChatSend('hello', { waitMs: 500 });
  check('no chat at all: no_button, within the wait', none.composer === null && none.barrier === 'no_button' && Date.now() - start <= 700, JSON.stringify(none));
}
{
  setClock(ADMITTED);
  const p = page([]);
  const logs: string[] = [];
  const r = read({ selfName: 'Notetaker' });
  tick(2);
  await prepareTeamsChatSend('unmarked notice', { log: (m) => logs.push(m) });
  p.list.append(line('Some other label', 'unmarked notice', { at: at(5000) }));
  mutate();
  check('a sent line the page does not mark is still the bot\'s own', r.texts() === '', r.texts());
  p.list.append(line('B', 'unmarked notice', { at: at(6000) }));
  mutate();
  check('and the next one with those words is a person\'s', r.texts() === 'unmarked notice', r.texts());
  check('the log holds no text', !/unmarked/.test(logs.join()), logs.join());
}

finish('teams chat send');
