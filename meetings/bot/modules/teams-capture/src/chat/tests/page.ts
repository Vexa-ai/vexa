/**
 * A Teams meeting page for the chat tests: the toolbar's chat button, the chat panel, its lines, and a clock, a poll
 * and a mutation observer that move only when a test moves them.
 */
import { createTeamsChat, type TeamsChatMessage, type TeamsChatOptions } from '../index.js';
import { e, installStillPage, setDoc, t, type FakeEl } from '../../tests/fake-dom.js';

installStillPage();

export const ADMITTED = Date.UTC(2026, 2, 10, 14, 0, 0);
const g = globalThis as any;
let clock = ADMITTED;
let steady = 0;     // never goes back, as performance.now()
Date.now = () => clock;
Object.defineProperty(performance, 'now', { value: () => steady, configurable: true });
export const pass = (ms: number): void => { clock += ms; steady += ms; };
export const setClock = (ms: number): void => { clock = ms; steady += 60_000; };

const polls = new Map<number, () => void>();
let nextPoll = 1;
g.window.setInterval = (cb: () => void) => { polls.set(nextPoll, cb); return nextPoll++; };
g.window.clearInterval = (id: number) => { polls.delete(id); };
const watching = new Set<() => void>();
g.MutationObserver = class {
  constructor(private cb: () => void) {}
  observe(): void { watching.add(this.cb); }
  disconnect(): void { watching.delete(this.cb); }
};
export const tick = (times = 1): void => { for (let i = 0; i < times; i++) { pass(1000); [...polls.values()].forEach((cb) => cb()); } };
export const mutate = (): void => [...watching].forEach((cb) => cb());

/** A message as Teams draws it. `at`: its id is that time; `mid`: its id is that; neither: it has none. */
export function line(sender: string, text: string, o: { at?: number; mid?: string; datetime?: string; as?: 'own' | 'others'; quote?: FakeEl } = {}): FakeEl {
  const id = o.mid ?? (o.at === undefined ? null : String(o.at));
  const kind = o.as === 'own' ? 'fui-ChatMyMessage' : o.as === 'others' ? 'fui-ChatMessage' : 'x';
  return e('div', { 'data-tid': 'chat-pane-item' }, [
    e('div', { 'data-tid': 'chat-pane-message', class: `${kind}__body`, ...(id ? { 'data-mid': id } : {}) }, [
      t('span', sender, { 'data-tid': 'message-author-name' }),
      t('time', '2:05 PM', o.datetime ? { datetime: o.datetime } : {}),
      e('div', { id: `content-${id ?? 'x'}` }, [...(o.quote ? [o.quote] : []), t('p', text)]),
    ]),
  ]);
}
export const notice = (text: string): FakeEl =>
  e('div', { 'data-tid': 'chat-pane-item' }, [t('div', text, { 'data-tid': 'control-message-renderer' })]);

export interface Page { body: FakeEl; button: FakeEl; list: FakeEl; composer: FakeEl; send: FakeEl; pane: FakeEl }

/** A page with the chat open, unless `closed`: then a click on the button opens it. */
export function page(lines: FakeEl[] = [], o: { closed?: boolean; composer?: boolean; send?: boolean } = {}): Page {
  const button = e('button', { id: 'chat-button', 'aria-pressed': String(!o.closed) });
  const list = e('div', { id: 'chat-pane-list' }, lines);
  const composer = e('div', { 'data-tid': 'ckeditor', role: 'textbox', contenteditable: 'true' });
  const send = e('button', { 'data-tid': 'newMessageCommands-send' });
  const row = e('div', {}, [e('button', { 'aria-label': 'Emoji' }), ...(o.send === false ? [] : [send])]);
  const pane = e('aside', {}, [e('div', {}, [list]), ...(o.composer === false ? [] : [e('div', {}, [composer, row])])]);
  const body = e('body', {}, [e('div', { role: 'toolbar' }, [button]), ...(o.closed ? [] : [pane])]);
  button.onClick = () => { button.setAttribute('aria-pressed', 'true'); body.append(pane); };
  setDoc(body);
  return { body, button, list, composer, send, pane };
}

let last: { destroy(): void } | null = null;

/** A reader made as the bot was let in, with everything it reported and logged. The one before it ends. */
export function read(o: Partial<TeamsChatOptions> = {}) {
  last?.destroy();
  const got: TeamsChatMessage[] = [];
  const logs: string[] = [];
  const answers: Array<[boolean, string | null]> = [];
  const chat = createTeamsChat({
    admittedAt: ADMITTED, log: (m) => logs.push(m), onMessage: (m) => got.push(m),
    onReadable: (r, b) => answers.push([r, b]), ...o,
  });
  last = chat;
  return { chat, got, logs, answers, texts: () => got.map((m) => m.text).join('|') };
}
