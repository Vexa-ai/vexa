// node brain/packages/shell/tests/enforcestate_test.js · the Settings “Write rules” card's switches: each kind shows its state as the
// core holds it, “On” or “Off” alone, with a separate press beside it; after every press, saved or refused, the setting is read
// again and only that is drawn. Test data only.
const fs = require("fs"), path = require("path");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const src = fs.readFileSync(path.join(__dirname, "../ui/sidebar.js"), "utf8");
const card = src.slice(src.indexOf("function enforceCard("), src.indexOf("function settingsNow("));
const click = card.slice(card.indexOf('b.addEventListener("click"'));
const paint = card.slice(card.indexOf("function paint()"), card.indexOf("paint();"));
ok("a state beside each press", /el\("span", "shell-setting-sub shell-enforce-state"\)/.test(card));
ok("the state is On or Off alone, the press Turn on or Turn off", /LABELS\.state_on : LABELS\.state_off/.test(paint) && /LABELS\.turn_off : LABELS\.turn_on/.test(paint));
ok("no state and press in one line any more", !/enforce_on|enforce_off|turn off"|turn on"/.test(card));
ok("a press never sets what it asked as the state", !/on = next/.test(click));
ok("saved or refused, the setting is read again", /\}, function \(err\) \{[\s\S]*?\}\)\.then\(function \(\) \{ return brain\.setting\(ENFORCE_KEY\) \}\)/.test(click));
ok("what the core holds is what is drawn", /on = now\.value\.map\(String\);[^\n]*paint\(\)/.test(click));
ok("unread: no state drawn, the presses stay off", /\.catch\(function \(\) \{[\s\S]*?previousSibling\.textContent = ""/.test(click) && !/\.catch\(function \(\) \{[\s\S]*?disabled = false/.test(click.slice(click.indexOf(".catch("))));
const words = require("./source.js").source;
[["state_on", "On"], ["state_off", "Off"], ["turn_on", "Turn on"], ["turn_off", "Turn off"]].forEach(function (w) {
  ok("ShellWords " + w[0] + " = " + w[1], new RegExp("\\n    " + w[0] + ' = "' + w[1] + '"').test(words));
});
console.log(fails ? fails + " failed" : "enforcestate all passed"); process.exit(fails ? 1 : 0);
