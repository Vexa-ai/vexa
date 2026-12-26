/** A chat message is read as sender and body, from Teams' own atoms or from its fallbacks. */
import { readTeamsChatLines } from '../message.js';
import { check, e, finish, t, type FakeEl } from '../../tests/fake-dom.js';
import { line, notice } from './page.js';

const linesOf = (...kids: FakeEl[]) => readTeamsChatLines(e('div', { 'data-tid': 'chat-pane-list' }, kids) as unknown as Element);

{
  const [got] = linesOf(e('div', { 'data-tid': 'chat-pane-message' }, [
    t('div', 'Priya Nair', { 'data-tid': 'message-author-name' }),
    t('div', 'See the deck I shared', { 'data-tid': 'messageBodyContent' }),
  ]));
  check('author from [data-tid=message-author-name]', got?.sender === 'Priya Nair');
  check('body from [data-tid=messageBodyContent]', got?.text === 'See the deck I shared');
  check('no id and no time where the page gives none', got?.id === null && got?.time === null);
}
{
  const [got] = linesOf(e('div', { 'data-mid': 'm1', 'aria-label': 'Sven Olsen, 10:42 AM, hello there' }, [t('span', 'a much longer body line here')]));
  check('sender from aria-label "Name, 10:42 AM"', got?.sender === 'Sven Olsen');
  check('body where no part is known by name', got?.text === 'a much longer body line here');
}
{
  const [got] = linesOf(e('div', { 'data-tid': 'chat-pane-message' }, [t('span', 'Priya Nair'), t('span', '10:42 AM'), t('span', 'stop')]));
  check('a text shorter than the name is still the text', got?.sender === 'Priya Nair' && got?.text === 'stop', JSON.stringify([got?.sender, got?.text]));
}
{
  const msg = e('div', { 'data-tid': 'chat-pane-message' }, [t('div', 'the actual message text', { 'data-tid': 'messageBodyContent' })]);
  const [got] = linesOf(e('div', {}, [t('div', 'Tariq B 10:42 AM', { class: 'author-name' }), msg]));
  check('sender from the header above, without its time', got?.sender === 'Tariq B');
}
{
  const bare = e('div', { 'data-tid': 'chat-pane-message' }, [t('div', 'and another', { 'data-tid': 'messageBodyContent' })]);
  const got = linesOf(line('Tariq B', 'one'), bare);
  check('a run of messages has one author', got[1]?.sender === 'Tariq B');
}
{
  const quote = e('div', { 'data-tid': 'quoted-reply-card', 'data-mid': '1000000000000' }, [
    t('span', 'Notetaker', { 'data-tid': 'message-author-name' }), t('p', 'Write stop and I leave')]);
  const got = linesOf(line('Priya Nair', 'stop', { at: 1_773_151_200_000, quote }));
  check('a reply is its own words, not the quoted ones', got.length === 1 && got[0].text === 'stop', got[0]?.text);
  check('and has its own id and author', got[0]?.id === '1773151200000' && got[0]?.sender === 'Priya Nair');
}
{
  const body = e('div', { id: 'content-1' }, [t('p', 'st\u200bop'), e('img', { alt: '👍' }), t('p', 'now')]);
  const [got] = linesOf(e('div', { 'data-tid': 'chat-pane-message' }, [body]));
  check('invisible characters go, an emoji is its name, paragraphs stay apart', got?.text === 'stop 👍 now', got?.text);
}
{
  check('a notice of Teams\' own is no message', linesOf(notice('Priya Nair joined'), line('A', 'hi')).length === 1);
  const got = linesOf(line('Bot', 'x', { as: 'own' }), line('A', 'y', { as: 'others' }), line('B', 'z'));
  check('whose message it is drawn as', got.map((l) => l.drawnAs).join() === 'own,others,');
}

finish('teams chat message');
