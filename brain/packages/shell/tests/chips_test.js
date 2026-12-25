// node brain/packages/shell/tests/chips_test.js · a turn's text: the names and figures it says are chips (compose.js said)
const fs = require("fs"), path = require("path"), src = fs.readFileSync(path.join(__dirname, "..", "ui", "compose.js"), "utf8");
const at = src.indexOf("  var FIGURE"), said = new Function(src.slice(at, src.indexOf("  function playAt(card")) + "; return said")();
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const R = (id, name) => ({ id, name });
const N = { "neural networks": R("n1", "Neural networks"), "priya nolan": R("p1", "Priya Nolan"), "neural": R("n2", "neural"), "c++ (x)": R("c", "C++ (x)"), "hazel": R("t", "Hazel"), "twice": null };
const is = (n, t, want) => { const x = said(t, N, true), g = x.filter((k) => k.t).map((k) => k.s).join(" | "); ok(n, g === want && x.map((k) => k.s).join("") === t, g) };
is("a name, whatever its case, the longest first", "Neural networks: Priya Nolan, neural", "Neural networks | Priya Nolan | neural");
is("a name inside a word is not one", "neural networkss and preneural", "neural");
is("a name with signs", "C++ (x) is fine", "C++ (x)");
is("two records of one name: neither", "twice", "");
is("figures with their unit", "1,000 inputs, 0.25 for size, $2,000, 40% of 120 million, 7 minutes, 2x", "1,000 | 0.25 | $2,000 | 40% | 120 million | 7 minutes | 2x");
is("no clock time, lone digit, version or part of a word", "at 6:27, 3 knobs, v1.65z, Rose4", "");
is("no year, date, phone or room", "11 December 2026, Dec 12, +1 415 555 0134, room 402, in 1999", "");
is("a count still", "402 rooms, 26 people", "402 | 26");
is("a word that starts like a month, or a number in brackets, counts", "26 marketers, 400 decision makers, 50 may join, (120 people), call (415) 555 0134", "26 | 400 | 50 | 120");
is("a capital name only with its capital, each once a turn", "no hazel in it; Hazel, then Hazel", "Hazel");
{ const x = said("40% of Hazel", N, false, { t: true }).filter((k) => k.t); ok("no figures where a press does nothing; a name linked already stays plain", x.length === 0, x) }
is("plain text stays whole", "no", "");
console.log(fails ? fails + " failed" : "chips all passed"); process.exit(fails ? 1 : 0);
