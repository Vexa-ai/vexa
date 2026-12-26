/**
 * Where a meeting page's own notice of the end can stand: never inside the chat, and while the call's controls
 * are there only in a dialog over the call. Once they are gone it may be anywhere else on the page.
 */
const DIALOGS = '[role="dialog"], [role="alertdialog"]';

/** The elements that can be, or stand in, such a notice, as one CSS selector. */
export function noticeSelector(chatSelectors: string[], inCall: boolean): string {
  const chat = chatSelectors.join(', ');
  return `${inCall ? `:is(${DIALOGS}, :is(${DIALOGS}) *)` : '*'}:not(${chat}, :is(${chat}) *)`;
}
