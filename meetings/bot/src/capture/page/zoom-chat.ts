/**
 * In the page, Zoom: open the chat panel and read the chat.
 *
 * Every line goes to the bot, whoever's name it stands under. One that stood there before the reader's first look, or that
 * this page sent itself, goes with a mark that it is not to be kept.
 * Runs in the browser: no imports, no closure. See README.md in this folder.
 */

/** Resolves `true` once the chat can be read and every line of the first look has reached the bot, `false` when it cannot
 *  be. When a chat that could be read no longer can, the page calls `__vexaChatLost`. */
export function startZoomChat(): Promise<boolean> {
  const w = (globalThis as any) as Record<string, any>;
  const heard = typeof w.__vexaChatMessage === 'function' && typeof w.__vexaChatLost === 'function';
  if (!heard || !w.VexaBrowserUtils?.createZoomChat || w.__vexaZoomChat) return Promise.resolve(false);
  return new Promise((resolve, reject) => {
    let crossing: Promise<unknown>[] | null = [];
    try {
      w.__vexaZoomChat = w.VexaBrowserUtils.createZoomChat({
        openPanel: true,
        log: (m: string) => w.logBot?.('[ZoomChat] ' + m),
        onFirstLook: (lines: number) => w.__vexaChatLooked?.(lines),
        onMessage: (m: { sender: string; text: string; standing?: true; own?: true }) => {
          const sent = w.__vexaChatMessage(m.sender, m.text, { standing: m.standing === true, unkept: !!(m.standing || m.own) });
          crossing?.push(sent);
        },
        onReadable: (readable: boolean) => {
          if (!crossing) { if (!readable) w.__vexaChatLost(); return; }
          const lines = crossing;
          crossing = null;
          Promise.all(lines).then(() => resolve(readable), reject);
        },
      });
    } catch (e) { reject(e); }
  });
}
