/** A chat message is read as sender and body, from Teams' own atoms or from its fallbacks. */
import { createTeamsChat } from '../index.js';
import { check, e, finish, installStillPage, setDoc, t, type FakeEl } from './fake-dom.js';

installStillPage();

function firstChatMessage(root: FakeEl): { sender: string; text: string } | undefined {
  setDoc(root);
  const out: { sender: string; text: string }[] = [];
  const lines: string[] = [];
  const chat = createTeamsChat({ onMessage: (m) => out.push(m), log: (l) => lines.push(l) });
  chat.destroy();
  check('chat: the log tells of the line, not who or what',
    lines.length > 0 && !lines.some((l) => out.some((m) => l.includes(m.sender) || l.includes(m.text))));
  return out[0];
}

{
  // Explicit author + body via data-tid selectors.
  const msg = e('div', { 'data-tid': 'chat-pane-message' }, [
    t('div', 'Priya Nair', { 'data-tid': 'message-author-name' }),
    t('div', 'See the deck I shared', { 'data-tid': 'messageBodyContent' }),
  ]);
  const got = firstChatMessage(e('body', {}, [ e('div', { 'data-tid': 'chat-pane-list' }, [ msg ]) ]));
  check('chat: author from [data-tid=message-author-name]', got?.sender === 'Priya Nair');
  check('chat: body from [data-tid=messageBodyContent]', got?.text === 'See the deck I shared');
}
{
  // No author node → aria-label "Name, 10:42 AM, …" fallback + largest-leaf body.
  const msg = e('div', { 'data-mid': 'm1', 'aria-label': 'Sven Olsen, 10:42 AM, hello there' }, [ t('span', 'a much longer body line here') ]);
  const got = firstChatMessage(e('body', {}, [ e('div', { role: 'log' }, [ msg ]) ]));
  check('chat: sender from aria-label "Name, 10:42 AM"', got?.sender === 'Sven Olsen');
  check('chat: body via largest-leaf fallback', got?.text === 'a much longer body line here');
}
{
  // Sender grouped on an ancestor wrapper; trailing timestamp stripped.
  const msg = e('div', { 'data-tid': 'chat-pane-message' }, [ t('div', 'the actual message text', { 'data-tid': 'messageBodyContent' }) ]);
  const wrapper = e('div', {}, [ t('div', 'Tariq B 10:42 AM', { class: 'author-name' }), msg ]);
  const got = firstChatMessage(e('body', {}, [ e('div', { 'data-tid': 'chat-pane-list' }, [ wrapper ]) ]));
  check('chat: sender climbed from the group wrapper', got?.sender === 'Tariq B');
  check('chat: text intact', got?.text === 'the actual message text');
}

{
  // The same words sent twice are two messages; a message drawn again is still one.
  const row = (mid: string, text = 'ok') => e('div', { 'data-mid': mid }, [
    t('div', 'Priya Nair', { 'data-tid': 'message-author-name' }),
    t('div', text, { 'data-tid': 'messageBodyContent' }),
  ]);
  setDoc(e('body', {}, [ e('div', { 'data-tid': 'chat-pane-list' }, [ row('m1'), row('m2'), row('m2'), row('m2', 'ok, edited') ]) ]));
  const out: { sender: string; text: string }[] = [];
  createTeamsChat({ onMessage: (m) => out.push(m) }).destroy();
  check('chat: a line sent twice is read twice, a message drawn again once, and its edit again',
    out.map((m) => m.text).join('|') === 'ok|ok|ok, edited', JSON.stringify(out));
}

finish('teams chat');
