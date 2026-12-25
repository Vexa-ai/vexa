/* Shell · words.js: where the panel keeps the Shell's words and icons once they are loaded. It holds none itself: they are
   declared in views/words.py (Words) and ui/icons, and compiled to contracts/words.json and contracts/icons.json, which the panel reads
   once and hands to shellFrame.mount({words, icons}), or setWords() before anything draws. Every other ui file reads them here. */
var SHELL_WORDS = null, SHELL_ICONS = null;
function setWords(words, icons) { SHELL_WORDS = words || SHELL_WORDS; SHELL_ICONS = icons || SHELL_ICONS }
function shellWords() {
  if (!SHELL_WORDS) throw new Error("words.json is not loaded");
  return { LABELS: SHELL_WORDS.labels, MISSING: SHELL_WORDS.missing, TIMES: SHELL_WORDS.times, ARROWS: SHELL_WORDS.arrows, DATES: SHELL_WORDS.dates, SENTENCES: SHELL_WORDS.sentences || {} };
}
function shellIcons() { return SHELL_ICONS || {} }
if (typeof module !== "undefined") module.exports = { setWords, shellWords, shellIcons };
