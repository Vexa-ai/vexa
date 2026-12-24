/** The reader opens the panel, reads each line once, says whether the chat can be read, and logs no name and no text. */
import { createTeamsChat } from '../index.js';
import { check, e, finish, setDoc, t } from '../../tests/fake-dom.js';
import { ADMITTED, line, mutate, notice, page, read, setClock, tick } from './page.js';

const now = (n: number): number => ADMITTED + n;
const fresh = (): void => setClock(ADMITTED);

{
  fresh();
  const p = page([], {});
  const r = read({ selfName: 'Notetaker' });
  p.list.append(line('Priya Nair', 'stop', { at: now(10) }));
  p.list.append(line('Priya Nair', 'stop', { at: now(20) }));
  tick(2);
  check('the same words written twice are two lines', r.texts() === 'stop|stop', r.texts());
  const texts = [line('Priya Nair', 'stop', { at: now(10) }), line('Priya Nair', 'stop', { at: now(20) })];
  [...p.list.kids].forEach((k) => k.remove());
  mutate();
  texts.forEach((l) => p.list.append(l));
  mutate();
  check('a line drawn again is not a new one', r.texts() === 'stop|stop', r.texts());
  p.list.kids[1].querySelector('p')!.text = 'stop it';
  mutate();
  check('an edited line is read with its new words', r.texts() === 'stop|stop|stop it', r.texts());
  const said = JSON.stringify([r.logs, r.chat.getState()]);
  check('no name and no text in the log or the state', !/priya|nair|stop/i.test(said), said);
  r.chat.destroy();
  p.list.append(line('A', 'after', { at: now(30) }));
  tick();
  check('a destroyed reader reads nothing', !r.texts().includes('after'));
}
{
  fresh();
  const p = page([line('A', 'x'), line('A', 'x')]);
  const r = read();
  tick(2);
  p.list.append(line('A', 'x'));
  mutate();
  p.list.append(line('A', 'x'));
  mutate();
  check('without ids too, the same words are as many lines as were written', r.got.length === 2, r.texts());
  [...p.list.kids].forEach((k) => k.remove());
  [1, 2, 3, 4].forEach(() => p.list.append(line('A', 'x')));
  mutate();
  check('and none is new when the list is drawn again', r.got.length === 2, r.texts());
}
{
  fresh();
  const p = page([]);
  const r = read();
  tick(2);
  const drawn = line('A', 'stop');
  p.list.append(drawn);
  mutate();
  drawn.kids[0].setAttribute('data-mid', String(now(2000)));
  mutate();
  check('a line that gets its id later is the same line', r.texts() === 'stop', r.texts());
}
{
  fresh();
  const p = page([line('A', 'hi', { at: now(5) })], { closed: true });
  const r = read({ openPanel: true });
  tick(3);
  check('asked to, it opens the panel with one click', p.button.clicks === 1);
  check('and says the chat is readable after the lines on screen', r.answers.length === 1 && r.answers[0][0] && r.texts() === 'hi', JSON.stringify(r.answers));
  p.pane.remove();
  p.button.setAttribute('aria-pressed', 'false');
  tick(12);
  check('it opens a panel that was closed', p.button.clicks === 2, String(p.button.clicks));
}
{
  fresh();
  const p = page([], { closed: true });
  const r = read();
  tick(31);
  check('not asked to, it leaves the panel alone', p.button.clicks === 0);
  check('and says why it cannot read', JSON.stringify(r.answers) === '[[false,"panel_closed"]]', JSON.stringify(r.answers));
}

/** The answer after `patienceMs`, for a page that stays as it is. */
function answerFor(make: () => void): string {
  fresh();
  make();
  const r = read({ openPanel: true });
  tick(60);
  return JSON.stringify(r.answers);
}
check('no chat button: no_button, said once', answerFor(() => setDoc(e('body', {}))) === '[[false,"no_button"]]');
check('a chat switched off: button_disabled', answerFor(() => page([], { closed: true }).button.setAttribute('aria-disabled', 'true')) === '[[false,"button_disabled"]]');
check('a panel that shows no chat: nothing_shown', answerFor(() => {
  const p = page([], { closed: true });
  p.button.onClick = () => { p.button.setAttribute('aria-pressed', 'true'); p.body.append(t('aside', 'Chat is off')); };
}) === '[[false,"nothing_shown"]]');
check('a list closed to guests, empty and with nothing to write in: no_access', answerFor(() => page([], { composer: false })) === '[[false,"no_access"]]');
check('a composer and no list: no_list', answerFor(() => page([]).list.parentElement!.remove()) === '[[false,"no_list"]]');
check('a breakout room\'s chat: other_chat', answerFor(() => page([line('A', 'stop', { at: now(5) })]).pane.setAttribute('data-tid', 'breakout-room-chat')) === '[[false,"other_chat"]]');
check('two chats on the page: several_lists', answerFor(() => {
  page([line('A', 'x')]).body.append(e('div', { id: 'chat-pane-list' }, [line('B', 'y')]));
}) === '[[false,"several_lists"]]');
{
  fresh();
  const p = page([line('A', 'hi', { at: now(1) })], { composer: false });
  const r = read();
  tick(2);
  check('a chat open to read only is readable, and has no composer', r.answers[0]?.[0] === true && r.chat.getState().matchedComposer === null);
  p.list.append(notice('B joined'));
  tick(40);
  check('and stays so', r.answers.length === 1);
}
{
  fresh();
  const p = page([notice('Meeting started')]);
  const r = read();
  tick(3);
  p.list.append(notice('Priya Nair joined'));
  tick(40);
  check('a notice of Teams\' own is no sign of an unread line', JSON.stringify(r.answers) === '[[true,null]]', JSON.stringify(r.answers));
  p.list.append(t('div', 'words in markup the reader does not know'));
  tick(40);
  check('text with no message recognised in it is', JSON.stringify(r.answers[1]) === '[false,"unrecognised"]', JSON.stringify(r.answers));
}
{
  fresh();
  const p = page([]);
  const r = read({ selfName: 'Notetaker' });
  tick(2);
  p.list.append(line('Notetaker', 'a notice', { at: now(3000), as: 'own' }));
  p.list.append(line('Notetaker (Guest)', 'unmarked', { at: now(3001) }));
  mutate();
  check('the bot\'s own lines are not handed over', r.texts() === '', r.texts());
  p.list.append(line('Notetaker', 'stop', { at: now(3002), as: 'others' }));
  mutate();
  check('a person under the bot\'s name is heard where the page marks whose line it is', r.texts() === 'stop', r.texts());
}
{
  fresh();
  page([line('A', 'one', { at: now(1) }), line('A', 'two', { at: now(2) })]);
  let calls = 0;
  const chat = createTeamsChat({ admittedAt: ADMITTED, onMessage: () => { calls++; throw new Error('consumer'); } });
  check('a consumer that throws does not stop the reader', calls === 2, String(calls));
  chat.destroy();
}
{
  // Last: the page remembers which chat is the meeting's.
  fresh();
  const p = page([line('A', 'hi', { at: now(1) })]);
  p.pane.setAttribute('data-thread-id', '19:meeting_abc@thread.v2');
  const r = read();
  tick(2);
  check('the meeting\'s chat is the first one read', r.texts() === 'hi');
  for (const other of ['19:other@thread.v2', '19:a_b@unq.gbl.spaces']) {
    p.pane.setAttribute('data-thread-id', other);
    p.list.append(line('A', 'elsewhere', { at: now(9) }));
    tick(2);
  }
  check('another chat, a private one too, is not read in its place', r.texts() === 'hi' && r.chat.getState().barrier === 'other_chat', r.texts());
}

finish('teams chat reader');
