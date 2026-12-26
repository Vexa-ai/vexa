/**
 * The chat sender against an in-memory Meet page: a send counts only once the line shows in the list, and the
 * field it writes into is never a hidden one or reCAPTCHA's.
 */
import { sendGmeetChatMessage } from '../send.js';
import { openGmeetChatPanel, findGmeetChatComposer } from '../lookups.js';
import { composerArea, e, group, onClick, setDoc, toolbar } from './fake-dom.js';

let failed = 0;
const check = (name: string, cond: boolean, detail?: string) => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond || !detail ? '' : ` — ${detail}`}`);
  if (!cond) failed++;
};

// ── Sender: no_composer with none; ok once the line lands; not_landed when it never shows ──
{
  setDoc(e('body', {}, [e('div', {}, [])]));
  const none = await sendGmeetChatMessage('nobody hears this');
  check('send fails no_composer when there is no composer and no chat toggle', !none.ok && none.reason === 'no_composer', JSON.stringify(none));

  const bar = toolbar(true);
  const reaction = bar.querySelector('button[aria-label*="Send a reaction" i]')!;
  const { area, textarea, send } = composerArea();
  const list = e('div', { jsname: 'xySENc' }, []);
  setDoc(e('body', {}, [bar, e('aside', {}, [list, area])]));
  // Meet renders the composer's text into the list when its send button is clicked.
  onClick((el) => { if (el === send) list.append(group('You', [[`r${send.clicks}`, textarea.value]]).el); });
  const ok = await sendGmeetChatMessage('hello from the agent');
  check('send is ok once the sent line shows in the message list', ok.ok, JSON.stringify(ok));
  check('the composer value is set and focused', textarea.value === 'hello from the agent' && textarea.focused, `value=${textarea.value}`);
  check('an input event announces the value', textarea.events.some((ev) => ev.type === 'input'), JSON.stringify(textarea.events));
  check('the send button beside the composer is clicked', send.clicks === 1, `clicks=${send.clicks}`);
  check('the unrelated "Send a reaction" control is not clicked', reaction.clicks === 0, `clicks=${reaction.clicks}`);

  // The same words again: the earlier line is already on screen, so only a NEW one counts.
  onClick(null);
  const repeat = await sendGmeetChatMessage('hello from the agent', { landWaitMs: 50 });
  check('a send whose line never shows is not_landed — an earlier identical line does not count',
    !repeat.ok && repeat.reason === 'not_landed' && send.clicks === 2, JSON.stringify(repeat));

  const disabled = composerArea();
  disabled.send.setAttribute('disabled', '');
  setDoc(e('body', {}, [e('aside', {}, [disabled.area])]));
  await sendGmeetChatMessage('enter fallback', { landWaitMs: 10 });
  check('a disabled send button falls back to an Enter keydown on the composer',
    disabled.send.clicks === 0 && disabled.textarea.events.some((ev) => ev.type === 'keydown' && ev.key === 'Enter'),
    JSON.stringify(disabled.textarea.events));
}

// ── Meet's in-call page as seen live: reCAPTCHA's response textarea sits next to a "Send
//    feedback" control, and the chat panel is closed. It is never the composer: the toggle is
//    clicked, and a send that cannot reach a visible composer fails without touching it. ──
{
  const recaptcha = e('textarea', { id: 'g-recaptcha-response-100000', name: 'g-recaptcha-response', class: 'g-recaptcha-response' });
  const feedback = e('button', { 'aria-label': 'Send feedback to Google' });
  const bar = toolbar(false);
  const toggle = bar.querySelector('button[aria-label*="Chat with everyone" i]')!;
  setDoc(e('body', {}, [bar, e('div', {}, [e('div', {}, [e('div', {}, [recaptcha])]), feedback])]));
  check('closed panel: the reCAPTCHA textarea (the only text field) is not the composer', findGmeetChatComposer() === null,
    JSON.stringify(findGmeetChatComposer()?.via));
  check('closed panel: openGmeetChatPanel clicks the chat toggle', openGmeetChatPanel() && toggle.clicks === 1, `clicks=${toggle.clicks}`);
  const res = await sendGmeetChatMessage('into the void', { waitMs: 30 });
  check('closed panel that never opens: send fails no_composer, reCAPTCHA field and feedback button untouched',
    !res.ok && res.reason === 'no_composer' && recaptcha.value === '' && feedback.clicks === 0,
    `${JSON.stringify(res)} value=${recaptcha.value} feedback=${feedback.clicks}`);

  // Open panel: a hidden field (aria-hidden ancestor, `hidden`) beside the real composer is skipped.
  const shadow = e('textarea', {});
  const { area, textarea } = composerArea();
  setDoc(e('body', {}, [toolbar(true), e('div', { 'aria-hidden': 'true' }, [shadow]), e('textarea', { hidden: '' }),
    e('aside', {}, [e('div', { jsname: 'xySENc' }, []), area]), e('div', {}, [recaptcha])]));
  const hit = findGmeetChatComposer();
  check('open panel: the composer is the visible field of the panel, never a hidden one or reCAPTCHA', hit?.el === textarea, hit?.via);
}

console.log(failed ? `\n❌ ${failed} check(s) failed` : '\n✅ gmeet chat send: all checks passed');
process.exit(failed ? 1 : 0);
