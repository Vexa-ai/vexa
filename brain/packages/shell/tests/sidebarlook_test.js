// node brain/packages/shell/tests/sidebarlook_test.js · (1) the chat's mark (presence.js) has a class of its own, never
// shell-shown, which every shown sidebar entry has (sidebar.js: "shell-" + entry.pin); (2) a pinned page with no name, never opened on
// this device, says its kind and its day
const fs = require("fs"), path = require("path");
require("./compiled.js");
const { untitledOf } = require("../ui/sidebar.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const css = fs.readFileSync(path.join(__dirname, "../ui/shell.css"), "utf8"), pres = fs.readFileSync(path.join(__dirname, "../ui/presence.js"), "utf8");
ok("no style for .shell-shown (a sidebar entry's own class)", !/\.shell-shown[\s{,:]/.test(css));
ok("the chat's mark has a class of its own", /\.shell-chat-shown\s*\{/.test(css) && /shell-chat-shown/.test(pres) && !/"shell-shown"/.test(pres));
const VW = { untitled: { field: "platform", words: { teams: "Untitled Teams call" }, else: "Untitled call" } };
ok("untitled: the Type's own word and the day", untitledOf({ kind: "Meeting", platform: "teams", started_at: "2026-12-11T13:31:31Z" }, null, VW) === "Untitled Teams call \u00b7 11 Dec",
   untitledOf({ kind: "Meeting", platform: "teams", started_at: "2026-12-11T13:31:31Z" }, null, VW));
ok("untitled: the Type's else word", untitledOf({ kind: "Meeting", platform: "x" }, null, VW) === "Untitled call");
ok("untitled: a Type's plain word", untitledOf({ kind: "Note" }, { at: "2026-01-02T00:00:00Z" }, { untitled: "Untitled note" }) === "Untitled note \u00b7 2 Jan");
ok("untitled: no Type word, the kind as it is", untitledOf({ kind: "ActionPoint" }) === "ActionPoint");
ok("untitled: no kind, nothing", untitledOf({}) === null);
ok("no month list of its own in sidebar.js", !/MONTHS\s*=/.test(fs.readFileSync(path.join(__dirname, "../ui/sidebar.js"), "utf8")));
console.log(fails ? fails + " failed" : "all ok"); process.exitCode = fails ? 1 : 0;
