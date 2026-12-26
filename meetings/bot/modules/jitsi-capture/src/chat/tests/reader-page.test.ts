/**
 * The chat read from the page, where the app's own state is not reachable: a line repeated word for word
 * is read each time, a message drawn again is read once, and the bot's own lines are not read.
 */
import { createJitsiChat } from "../index.js";

let failed = 0;
const check = (name: string, cond: boolean, detail = "") => {
  console.log(`  ${cond ? "✅" : "❌"} ${name}${cond ? "" : "  — " + detail}`);
  if (!cond) failed++;
};

/** Just enough of a page: elements with classes, an id, text and children; selectors `.class` and `#id`. */
class El {
  parentElement: El | null = null;
  constructor(public cls: string[], public id = "", public kids: El[] = [], public text = "") {
    for (const k of kids) k.parentElement = this;
  }
  get classList() { return { contains: (c: string) => this.cls.includes(c) }; }
  get textContent(): string { return this.text + this.kids.map((k) => k.textContent).join(""); }
  private all(): El[] { return this.kids.flatMap((k) => [k, ...k.all()]); }
  private static match(sel: string): (e: El) => boolean {
    if (sel.startsWith(".")) return (e) => e.cls.includes(sel.slice(1));
    if (sel.startsWith("#")) return (e) => e.id === sel.slice(1);
    return () => false;
  }
  querySelectorAll(sel: string): El[] { return this.all().filter(El.match(sel)); }
  querySelector(sel: string): El | null { return this.querySelectorAll(sel)[0] ?? null; }
  set(kids: El[]): void { this.kids = kids; for (const k of kids) k.parentElement = this; }
}
/** A line under a name, or, as the panel draws the bot's own, with none. */
const line = (sender: string | null, text: string) => new El(["chatmessage-wrapper"], "", [
  ...(sender === null ? [] : [new El(["display-name"], "", [], sender)]),
  new El(["usermessage"], "", [], text),
]);
const group = (kind: "local" | "remote", lines: El[]) => new El(["chat-message-group", kind], "", lines);

const list = new El([], "chatconversation");
const body = new El([], "", [list]);
(globalThis as any).document = { querySelector: (s: string) => body.querySelector(s) };

const got: Array<{ sender: string; text: string }> = [];
const chat = createJitsiChat({ pollMs: 5, onMessage: (m) => got.push(m) });
const wait = () => new Promise((r) => setTimeout(r, 30));
list.set([group("remote", [line("Alice", "ok")]), group("local", [line(null, "noted")])]);
await wait();
list.set([group("remote", [line("Alice", "ok")]), group("local", [line(null, "noted")]), group("remote", [line("Alice", "ok"), line("Vexa", "me too")])]);
await wait();
list.set([group("remote", [line("Alice", "ok")]), group("local", [line(null, "noted")]), group("remote", [line("Alice", "ok"), line("Vexa", "me too")])]);
await wait();
chat.destroy();

check("a line sent twice is read twice", got.filter((m) => m.text === "ok").length === 2, JSON.stringify(got));
check("the bot's own line, shown without a name, is not read", !got.some((m) => m.text === "noted"), JSON.stringify(got));
check("a person with the bot's name is read", got.filter((m) => m.text === "me too").length === 1, JSON.stringify(got));
check("the page read", chat.getState().mode === "dom", String(chat.getState().mode));

if (failed) { console.error(`\n❌ jitsi chat page: ${failed} check(s) FAILED.`); process.exit(1); }
console.log("\n✅ jitsi chat page: repeats read, redraws and own lines not");
