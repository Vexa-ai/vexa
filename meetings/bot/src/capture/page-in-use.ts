/**
 * The meeting page the bot is seated on, for a meeting in which that page may change once.
 *
 * What was given `page` keeps working after `use(next)`: every call goes to the page in use at that moment. A listener
 * added with `page.on` stays on the page it was added to.
 */
import type { Page } from '@vexa/remote-browser';

export interface PageInUse {
  page: Page;
  current(): Page;
  use(next: Page): void;
}

export function pageInUse(first: Page): PageInUse {
  let current = first;
  const page = new Proxy({} as Page, {
    get(_none, name) {
      const value = Reflect.get(current, name, current) as unknown;
      return typeof value === 'function' ? value.bind(current) : value;
    },
    has: (_none, name) => Reflect.has(current, name),
  });
  return { page, current: () => current, use(next) { current = next; } };
}
